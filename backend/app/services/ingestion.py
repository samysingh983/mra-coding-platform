"""CSV ingestion: validate an MRA opportunity file and merge it into the relational model.

One upload = one database transaction (the batch row, every loaded row, the row errors and the
rollover recompute commit together, or nothing does).

1. File checks -> `FileRejected`, nothing is loaded (the router records a *failed* batch):
   not a .csv, not UTF-8, empty / header only, unparseable CSV, missing any required column.
   Unknown extra columns are ignored with a warning.
2. Row validation -> each row is checked on its own. A bad row is stored in upload_row_errors with
   every reason and its raw values; the remaining rows still load.
   - values are stripped; "" becomes NULL
   - required values: member_id, policy_number, member_name, payer_name, provider_group,
     provider_name, icd_10, initiative
   - dates: M/D/YYYY or YYYY-MM-DD (an invalid date_of_birth / last_dos rejects the row;
     an empty last_dos is normal for gap/suspect rows)
   - icd_10: upper-cased, dot removed, must look like an ICD-10-CM code
   - empty hcc_code = Non-HCC condition (is_hcc false, hcc_code NULL)
3. Payment year (first rule that matches wins):
   a. "PY2024" in evidence (MAO-004 rows state it explicitly)
   b. YYYYMM suffix of source_file, e.g. aetna_hcc_gaps_202501.csv -> 2025
   c. last_dos year + 1 (risk adjustment pays next year for this year's dates of service)
   d. the year of the upload
4. Exact duplicates: row_hash = sha256 of the normalised 15 values. A hash already in the
   database (or earlier in this file) is counted as a duplicate and skipped, so re-uploading a
   file changes nothing.
5. Identity resolution:
   - Member by member_id (the canonical identity). A different name/DOB for a known member_id
     never overwrites: existing values are kept, the member gets identity_warning, and the batch
     gets a warning.
   - Coverage by (payer, policy_number): dual-payer members simply have two coverages. A policy
     number that already belongs to a DIFFERENT member is a data error -> row rejected.
   - Payers by name, providers by (provider_group, name): get-or-create.
6. Opportunity merge: one opportunity per (member_id, icd_10, payment_year). A row for an existing
   opportunity (MAO-004 + gap + audit files reporting the same condition, or two payers) is merged:
   initiatives/payers are unioned, last_dos = max, the provider of the latest row is attributed,
   and a differing HCC for the same ICD sets hcc_conflict (the first HCC is kept; every reported
   HCC stays on its source row). If the opportunity was already dispositioned, has_new_evidence is
   set -- ingestion never changes status, because every status change must have a user behind it.
   Every accepted row is kept as an OpportunitySource (evidence + lineage).
7. Rollover (current / recaptured / dropped) is recomputed for all opportunities (services/rollover).

Performance: every lookup the rows need is preloaded with a few IN-queries into dicts, new
objects are flushed every FLUSH_EVERY rows, and sources/errors are bulk-inserted.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, timezone

from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from app.models import (
    DispositionStatus,
    Member,
    MemberCoverage,
    Opportunity,
    OpportunitySource,
    Payer,
    Provider,
    RolloverState,
    UploadBatch,
    UploadRowError,
    User,
)
from app.services.rollover import recompute_rollover

REQUIRED_COLUMNS = (
    "member_id",
    "policy_number",
    "member_name",
    "date_of_birth",
    "payer_name",
    "provider_group",
    "provider_name",
    "icd_10",
    "icd_10_description",
    "hcc_code",
    "hcc_description",
    "initiative",
    "evidence",
    "last_dos",
    "source_file",
)
REQUIRED_VALUES = (
    "member_id",
    "policy_number",
    "member_name",
    "payer_name",
    "provider_group",
    "provider_name",
    "icd_10",
    "initiative",
)
# Column sizes from models.py: an oversized value rejects the row instead of failing the upload.
MAX_LENGTHS = {
    "member_id": 64,
    "policy_number": 64,
    "member_name": 255,
    "payer_name": 255,
    "provider_group": 255,
    "provider_name": 255,
    "hcc_code": 16,
    "initiative": 64,
    "source_file": 512,
}

ICD10_RE = re.compile(r"^[A-Z][0-9][0-9A-Z]{1,5}$")
EVIDENCE_YEAR_RE = re.compile(r"PY(\d{4})")
SOURCE_FILE_YEAR_RE = re.compile(r"_(\d{4})\d{2}\.csv$", re.IGNORECASE)
DATE_FORMATS = ("%m/%d/%Y", "%Y-%m-%d")

FLUSH_EVERY = 1000  # rows between flushes: bounded memory for pending inserts, few round trips
IN_CHUNK = 5000  # max values per IN (...) when preloading
# Uploads are serialised with a transaction-level advisory lock, so the per-batch caches can
# never go stale because of a concurrent upload. The key is an arbitrary app-wide constant.
UPLOAD_LOCK_KEY = 7_310_001


class FileRejected(Exception):
    """The whole file is unusable; nothing was loaded."""


@dataclass
class RowError:
    row_number: int  # 1-based data row (header excluded)
    error: str
    raw_row: dict


@dataclass
class CleanRow:
    row_number: int
    raw: dict
    member_id: str
    policy_number: str
    member_name: str
    date_of_birth: date | None
    payer_name: str
    provider_group: str
    provider_name: str
    icd_10: str
    icd_10_description: str | None
    hcc_code: str | None
    hcc_description: str | None
    initiative: str
    evidence: str | None
    last_dos: date | None
    source_file: str | None
    payment_year: int
    row_hash: str


@dataclass
class IngestResult:
    batch: UploadBatch
    row_errors: list[RowError]  # sorted by row number
    warnings: list[str]


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------
def ingest_csv(db: Session, user: User, filename: str, content: bytes) -> IngestResult:
    """Loads one file into the session. The caller commits (after adding its access-log entry).

    Raises FileRejected before touching the database if the file as a whole is unusable.
    """
    if not filename.lower().endswith(".csv"):
        raise FileRejected("Only .csv files are accepted.")
    header, raw_rows = _read_csv(content)
    missing = [c for c in REQUIRED_COLUMNS if c not in header]
    if missing:
        raise FileRejected(
            f"Missing required column(s): {', '.join(missing)}. "
            f"Expected columns: {', '.join(REQUIRED_COLUMNS)}."
        )

    db.execute(select(func.pg_advisory_xact_lock(UPLOAD_LOCK_KEY)))
    sha = hashlib.sha256(content).hexdigest()
    warnings: list[str] = []
    previous = _previous_upload(db, sha)
    if previous is not None:
        warnings.append(
            f"This exact file was already uploaded on "
            f"{previous.uploaded_at.astimezone(timezone.utc):%Y-%m-%d %H:%M} UTC by "
            f"{previous.uploader.full_name} ({previous.uploader.email}), upload #{previous.id}. "
            "Rows already loaded were skipped as duplicates."
        )
    ignored = [h for h in header if h not in REQUIRED_COLUMNS]
    if ignored:
        warnings.append(f"Ignored unknown column(s): {', '.join(ignored)}.")

    upload_year = datetime.now(timezone.utc).year
    clean_rows: list[CleanRow] = []
    row_errors: list[RowError] = []
    for row_number, raw in enumerate(raw_rows, start=1):
        parsed = clean_row(raw, row_number, upload_year)
        (row_errors if isinstance(parsed, RowError) else clean_rows).append(parsed)

    batch = UploadBatch(
        filename=filename, file_sha256=sha, uploaded_by=user.id, status="completed", total_rows=len(raw_rows)
    )
    db.add(batch)
    db.flush()

    loader = _BatchLoader(db, batch, clean_rows)
    for row in clean_rows:
        loader.load(row)
    loader.flush()
    row_errors.extend(loader.row_errors)
    row_errors.sort(key=lambda e: e.row_number)
    if row_errors:
        db.execute(
            insert(UploadRowError),
            [{"batch_id": batch.id, "row_number": e.row_number, "error": e.error, "raw_row": e.raw_row} for e in row_errors],
        )

    batch.new_opportunities = loader.new_opportunities
    batch.merged_rows = loader.merged_rows
    batch.duplicate_rows = loader.duplicate_rows
    batch.rejected_rows = len(row_errors)

    moved = recompute_rollover(db)
    warnings.extend(loader.warnings())
    if moved[RolloverState.DROPPED.value]:
        warnings.append(
            f"{moved[RolloverState.DROPPED.value]} prior-year condition(s) are now drop-offs "
            "(not found in a later payment year); they are flagged as Dropped in the queue."
        )
    batch.warnings = warnings  # persisted so upload history shows them later, not just the upload response
    db.flush()
    return IngestResult(batch=batch, row_errors=row_errors, warnings=warnings)


def record_failed_batch(db: Session, user: User, filename: str, content: bytes, message: str) -> UploadBatch:
    """Upload history must show failed attempts too (who tried to load what, and why it failed)."""
    batch = UploadBatch(
        filename=filename,
        file_sha256=hashlib.sha256(content).hexdigest(),
        uploaded_by=user.id,
        status="failed",
        error_message=message,
    )
    db.add(batch)
    db.flush()
    return batch


# ---------------------------------------------------------------------------
# File + row parsing (pure functions, no database)
# ---------------------------------------------------------------------------
def _read_csv(content: bytes) -> tuple[list[str], list[dict]]:
    try:
        text = content.decode("utf-8-sig")  # -sig: tolerate the BOM Excel writes
    except UnicodeDecodeError:
        raise FileRejected("The file is not valid UTF-8 text. Save it as 'CSV UTF-8' and try again.")
    if not text.strip():
        raise FileRejected("The file is empty.")

    reader = csv.DictReader(io.StringIO(text, newline=""))
    try:
        header = [(h or "").strip().lower() for h in (reader.fieldnames or [])]
        duplicated = sorted({h for h in header if h and header.count(h) > 1})
        if duplicated:
            raise FileRejected(f"Duplicate column(s) in header: {', '.join(duplicated)}.")
        reader.fieldnames = header
        rows = list(reader)
    except csv.Error as exc:
        raise FileRejected(f"The file could not be parsed as CSV (line {reader.line_num}): {exc}.")
    if not rows:
        raise FileRejected("The file has a header but no data rows.")
    return header, rows


def clean_row(raw: dict, row_number: int, upload_year: int) -> CleanRow | RowError:
    """Validates and normalises one CSV row. Collects every problem so the admin can fix them in one pass."""
    values = {col: _blank_to_none(raw.get(col)) for col in REQUIRED_COLUMNS}
    problems: list[str] = []

    if raw.get(None):  # DictReader puts values beyond the header under the None key
        problems.append(f"row has {len(raw[None])} more value(s) than the header (unquoted comma?)")
    problems += [f"{col} is required" for col in REQUIRED_VALUES if values[col] is None]
    problems += [
        f"{col} is longer than {limit} characters"
        for col, limit in MAX_LENGTHS.items()
        if values[col] is not None and len(values[col]) > limit
    ]

    icd_10 = values["icd_10"]
    if icd_10 is not None:
        icd_10 = icd_10.upper().replace(".", "")
        if not ICD10_RE.match(icd_10):
            problems.append(f"icd_10 '{values['icd_10']}' is not a valid ICD-10 code")

    dates: dict[str, date | None] = {}
    for col in ("date_of_birth", "last_dos"):
        try:
            dates[col] = _parse_date(values[col])
        except ValueError:
            problems.append(f"{col} '{values[col]}' is not a valid date (expected M/D/YYYY or YYYY-MM-DD)")

    raw_row = _raw_for_storage(raw)
    if problems:
        return RowError(row_number=row_number, error="; ".join(problems), raw_row=raw_row)

    normalised = {**values, "icd_10": icd_10, **dates}
    return CleanRow(
        row_number=row_number,
        raw=raw_row,
        payment_year=payment_year_for(values["evidence"], values["source_file"], dates["last_dos"], upload_year),
        row_hash=_row_hash(normalised),
        **normalised,
    )


def payment_year_for(evidence: str | None, source_file: str | None, last_dos: date | None, upload_year: int) -> int:
    """See rule 3 in the module docstring."""
    if evidence and (m := EVIDENCE_YEAR_RE.search(evidence)):
        return int(m.group(1))
    if source_file and (m := SOURCE_FILE_YEAR_RE.search(source_file)):
        return int(m.group(1))
    if last_dos is not None:
        return last_dos.year + 1
    return upload_year


def _blank_to_none(value: str | None) -> str | None:
    value = (value or "").strip()
    return value or None


def _parse_date(value: str | None) -> date | None:
    if value is None:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise ValueError(value)


def _row_hash(values: dict) -> str:
    parts = []
    for col in REQUIRED_COLUMNS:
        v = values[col]
        parts.append(v.isoformat() if isinstance(v, date) else (v or ""))
    # Unit separator: cannot occur in CSV text, so ("a,b", "c") and ("a", "b,c") never collide.
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def _raw_for_storage(raw: dict) -> dict:
    stored = {k: v for k, v in raw.items() if k is not None}
    if raw.get(None):
        stored["_extra_values"] = raw[None]
    return stored


# ---------------------------------------------------------------------------
# Database side
# ---------------------------------------------------------------------------
def _previous_upload(db: Session, sha: str) -> UploadBatch | None:
    return db.scalar(
        select(UploadBatch)
        .where(UploadBatch.file_sha256 == sha, UploadBatch.status == "completed")
        .order_by(UploadBatch.uploaded_at.desc())
        .limit(1)
    )


def _chunks(values: Iterable, size: int = IN_CHUNK) -> Iterator[list]:
    values = list(values)
    for i in range(0, len(values), size):
        yield values[i : i + size]


def _select_in(db: Session, what, column, values: Iterable) -> list:
    """SELECT `what` WHERE column IN values, chunked so huge files don't build giant statements."""
    found = []
    for chunk in _chunks(set(values)):
        found.extend(db.scalars(select(what).where(column.in_(chunk))))
    return found


class _BatchLoader:
    """Applies clean rows to the database for one batch, using in-memory caches.

    Everything a row can touch (members, coverages, opportunities, known row hashes) is preloaded
    once, so loading a row costs no SELECTs.
    """

    def __init__(self, db: Session, batch: UploadBatch, rows: list[CleanRow]):
        self.db = db
        self.batch = batch
        member_ids = {r.member_id for r in rows}

        # Small dimension tables: load whole.
        self.payers = {p.name: p for p in db.scalars(select(Payer))}
        self.providers = {(p.provider_group, p.name): p for p in db.scalars(select(Provider))}
        self.members = {m.member_id: m for m in _select_in(db, Member, Member.member_id, member_ids)}
        self.coverages = {
            (c.payer_id, c.policy_number): c
            for c in _select_in(db, MemberCoverage, MemberCoverage.policy_number, {r.policy_number for r in rows})
        }
        self.opportunities = {
            (o.member_id, o.icd_10, o.payment_year): o
            for o in _select_in(db, Opportunity, Opportunity.member_id, member_ids)
        }
        self.seen_hashes = set(
            _select_in(db, OpportunitySource.row_hash, OpportunitySource.row_hash, {r.row_hash for r in rows})
        )

        self.pending_sources: list[tuple[Opportunity, dict]] = []
        self.row_errors: list[RowError] = []
        self.new_opportunities = 0
        self.merged_rows = 0
        self.duplicate_rows = 0
        self.identity_mismatches: list[str] = []  # member_ids, in order of first mismatch
        self.hcc_conflicts: dict[tuple, set[str]] = {}  # opportunity key -> reported HCCs

    # -- per row -----------------------------------------------------------
    def load(self, row: CleanRow) -> None:
        if row.row_hash in self.seen_hashes:
            self.duplicate_rows += 1
            return

        payer = self._payer(row.payer_name)
        coverage = self.coverages.get((payer.id, row.policy_number))
        if coverage is not None and coverage.member_id != row.member_id:
            self.row_errors.append(
                RowError(
                    row.row_number,
                    f"policy_number {row.policy_number} at {payer.name} already belongs to member "
                    f"{coverage.member_id}, not {row.member_id}",
                    row.raw,
                )
            )
            return

        self._resolve_member(row)
        if coverage is None:
            coverage = MemberCoverage(member_id=row.member_id, payer_id=payer.id, policy_number=row.policy_number)
            self.db.add(coverage)
            self.coverages[(payer.id, row.policy_number)] = coverage
        provider = self._provider(row.provider_group, row.provider_name)

        key = (row.member_id, row.icd_10, row.payment_year)
        opp = self.opportunities.get(key)
        if opp is None:
            opp = Opportunity(
                member_id=row.member_id,
                provider_id=provider.id,
                payment_year=row.payment_year,
                icd_10=row.icd_10,
                icd_10_description=row.icd_10_description,
                hcc_code=row.hcc_code,
                hcc_description=row.hcc_description,
                is_hcc=row.hcc_code is not None,
                hcc_conflict=False,
                initiatives=[row.initiative],
                payer_ids=[payer.id],
                last_dos=row.last_dos,
                status=DispositionStatus.OPEN.value,
                rollover_state=RolloverState.CURRENT.value,
                has_new_evidence=False,
            )
            self.db.add(opp)
            self.opportunities[key] = opp
            self.new_opportunities += 1
        else:
            self._merge(opp, row, payer, provider)
            self.merged_rows += 1

        self.pending_sources.append(
            (
                opp,
                {
                    "batch_id": self.batch.id,
                    "row_number": row.row_number,
                    "source_file": row.source_file,
                    "initiative": row.initiative,
                    "evidence": row.evidence,
                    "last_dos": row.last_dos,
                    "payer_id": payer.id,
                    "policy_number": row.policy_number,
                    "provider_id": provider.id,
                    "reported_hcc_code": row.hcc_code,
                    "reported_hcc_description": row.hcc_description,
                    "row_hash": row.row_hash,
                },
            )
        )
        self.seen_hashes.add(row.row_hash)
        if len(self.pending_sources) >= FLUSH_EVERY:
            self.flush()

    def _merge(self, opp: Opportunity, row: CleanRow, payer: Payer, provider: Provider) -> None:
        # Arrays are reassigned, not mutated in place, so SQLAlchemy sees the change.
        if row.initiative not in opp.initiatives:
            opp.initiatives = [*opp.initiatives, row.initiative]
        if payer.id not in opp.payer_ids:
            opp.payer_ids = [*opp.payer_ids, payer.id]
        if row.last_dos and (opp.last_dos is None or row.last_dos > opp.last_dos):
            opp.last_dos = row.last_dos
        opp.provider_id = provider.id  # attribution follows the most recently loaded evidence
        opp.icd_10_description = opp.icd_10_description or row.icd_10_description

        if row.hcc_code is not None:
            if opp.hcc_code is None:  # first HCC-bearing source for a so-far Non-HCC condition
                opp.hcc_code = row.hcc_code
                opp.hcc_description = row.hcc_description
                opp.is_hcc = True
            elif opp.hcc_code != row.hcc_code:
                opp.hcc_conflict = True
                key = (opp.member_id, opp.icd_10, opp.payment_year)
                self.hcc_conflicts.setdefault(key, {opp.hcc_code}).add(row.hcc_code)

        if opp.status != DispositionStatus.OPEN.value:
            opp.has_new_evidence = True  # status itself only ever changes through a coder

    def _resolve_member(self, row: CleanRow) -> None:
        member = self.members.get(row.member_id)
        if member is None:
            member = Member(member_id=row.member_id, full_name=row.member_name, date_of_birth=row.date_of_birth)
            self.db.add(member)
            self.members[row.member_id] = member
            return

        if member.date_of_birth is None and row.date_of_birth is not None:
            member.date_of_birth = row.date_of_birth  # filling a gap is not an overwrite
        differences = []
        if member.full_name.casefold() != row.member_name.casefold():
            differences.append(f"name '{row.member_name}' (on file: '{member.full_name}')")
        if row.date_of_birth is not None and row.date_of_birth != member.date_of_birth:
            differences.append(f"DOB {row.date_of_birth.isoformat()} (on file: {member.date_of_birth.isoformat()})")
        if differences and row.member_id not in self.identity_mismatches:
            self.identity_mismatches.append(row.member_id)
            member.identity_warning = (
                f"Upload #{self.batch.id} ({self.batch.filename}) row {row.row_number} reported "
                f"{' and '.join(differences)}; existing values kept."
            )

    def _payer(self, name: str) -> Payer:
        payer = self.payers.get(name)
        if payer is None:
            payer = Payer(name=name)
            self.db.add(payer)
            self.db.flush()  # need the id now (rare: new payers are few)
            self.payers[name] = payer
        return payer

    def _provider(self, group: str, name: str) -> Provider:
        provider = self.providers.get((group, name))
        if provider is None:
            provider = Provider(provider_group=group, name=name)
            self.db.add(provider)
            self.db.flush()
            self.providers[(group, name)] = provider
        return provider

    # -- batch-level -------------------------------------------------------
    def flush(self) -> None:
        """Writes pending members/coverages/opportunities, then bulk-inserts their sources."""
        self.db.flush()  # assigns ids to new opportunities
        if self.pending_sources:
            self.db.execute(
                insert(OpportunitySource),
                [{**fields, "opportunity_id": opp.id} for opp, fields in self.pending_sources],
            )
            self.pending_sources.clear()

    def warnings(self) -> list[str]:
        out = []
        if self.identity_mismatches:
            out.append(
                f"{len(self.identity_mismatches)} member(s) appeared with a different name/DOB than the "
                f"existing record ({_preview(self.identity_mismatches)}); existing values were kept and "
                "the members are flagged for review."
            )
        if self.hcc_conflicts:
            examples = [
                f"{member_id} {icd} PY{year}: {' vs '.join(sorted(codes))}"
                for (member_id, icd, year), codes in self.hcc_conflicts.items()
            ]
            out.append(
                f"{len(self.hcc_conflicts)} HCC conflict(s) detected (same ICD-10 mapped to different HCCs "
                f"across sources): {_preview(examples)}. The first HCC is kept; all reported codes are on the sources."
            )
        return out


def _preview(items: list[str], limit: int = 5) -> str:
    shown = ", ".join(items[:limit])
    return f"{shown} and {len(items) - limit} more" if len(items) > limit else shown
