"""C1 ingestion: CSV validation, identity resolution, merge/dedup and year-over-year rollover."""

import csv
import io

from sqlalchemy import func, select

from app.models import Member, MemberCoverage, Opportunity, OpportunitySource, Role
from app.services.ingestion import REQUIRED_COLUMNS
from conftest import auth_headers


def _upload(client, user, content: bytes, filename: str = "test.csv"):
    return client.post(
        "/api/uploads", headers=auth_headers(user), files={"file": (filename, content, "text/csv")}
    )


def _csv(rows: list[dict], columns=REQUIRED_COLUMNS) -> bytes:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(columns), extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8")


def _row(**overrides) -> dict:
    row = {
        "member_id": "MEM001",
        "policy_number": "W000000001",
        "member_name": "John Smith",
        "date_of_birth": "3/15/1945",
        "payer_name": "Aetna",
        "provider_group": "Palm Medical Group",
        "provider_name": "Dr. Garcia",
        "icd_10": "E11.9",
        "icd_10_description": "Type 2 diabetes without complications",
        "hcc_code": "37",
        "hcc_description": "Diabetes without Complication",
        "initiative": "HCC Gap",
        "evidence": "Gap report, A1c 8.2",
        "last_dos": "",
        "source_file": "aetna_hcc_gaps_202501.csv",
    }
    return {**row, **overrides}


def _count(db, column) -> int:
    return db.scalar(select(func.count(column)))


def test_sample_file_loads_with_expected_counts(client, db, admin_user, sample_csv_path):
    """The provided sample lands exactly as the data analysis predicts (merges, conflicts, rollover)."""
    with open(sample_csv_path, "rb") as f:
        res = _upload(client, admin_user, f.read(), "sample_mra_data.csv")
    assert res.status_code == 200, res.text
    body = res.json()

    assert body["total_rows"] == 128, "every data row counted"
    assert body["rejected_rows"] == 0, f"no rejects expected: {body['row_errors'][:3]}"
    assert body["duplicate_rows"] == 0
    assert body["new_opportunities"] == 116
    assert body["merged_rows"] == 12, "10 multi-source rows + 2 cross-payer I2510 rows merge"

    assert _count(db, Member.member_id) == 32
    assert _count(db, MemberCoverage.id) == 34, "MEM015 and MEM020 are dual-payer (2 coverages each)"
    for dual in ("MEM015", "MEM020"):
        n = db.scalar(select(func.count()).where(MemberCoverage.member_id == dual))
        assert n == 2, f"{dual} should have two coverages"
    assert _count(db, Opportunity.id) == 116
    assert _count(db, OpportunitySource.id) == 128, "every row kept as evidence"

    conflicts = db.execute(
        select(Opportunity.member_id, Opportunity.icd_10, Opportunity.hcc_code).where(Opportunity.hcc_conflict)
    ).all()
    assert sorted(conflicts) == [("MEM015", "I2510", "222"), ("MEM020", "I2510", "222")]
    conflict_codes = set(
        db.scalars(
            select(OpportunitySource.reported_hcc_code)
            .join(Opportunity)
            .where(Opportunity.member_id == "MEM015", Opportunity.icd_10 == "I2510")
        )
    )
    assert conflict_codes == {"222", "226"}, "all reported HCCs stay on the sources"

    dropped = db.execute(
        select(Opportunity.member_id, Opportunity.icd_10, Opportunity.payment_year).where(
            Opportunity.rollover_state == "dropped"
        )
    ).all()
    assert sorted(dropped) == [
        ("MEM002", "I509", 2024),
        ("MEM005", "E1165", 2024),
        ("MEM007", "I4891", 2024),
        ("MEM013", "J449", 2024),
        ("MEM019", "G309", 2024),
        ("MEM027", "I509", 2024),
    ]
    assert db.scalar(select(func.count()).where(Opportunity.rollover_state == "recaptured")) == 8

    non_hcc = db.scalar(select(func.count()).where(Opportunity.hcc_code.is_(None)))
    assert non_hcc > 0 and db.scalar(
        select(func.count()).where(Opportunity.hcc_code.is_(None), Opportunity.is_hcc)
    ) == 0, "Non-HCC rows stored with is_hcc false"
    assert db.scalar(
        select(func.count()).where(OpportunitySource.evidence == "Chart review confirms HFrEF, EF 35%")
    ) == 1, "quoted field with embedded comma preserved intact"

    warnings = " ".join(body["warnings"])
    assert "2 HCC conflict(s)" in warnings and "6 prior-year" in warnings


def test_missing_required_column_rejects_file_and_is_recorded(client, admin_user):
    """A file missing a required column loads nothing, says which column, and still shows up in history."""
    columns = [c for c in REQUIRED_COLUMNS if c != "icd_10"]
    res = _upload(client, admin_user, _csv([_row()], columns), "broken.csv")

    assert res.status_code == 400
    assert "icd_10" in res.json()["detail"]

    history = client.get("/api/uploads", headers=auth_headers(admin_user)).json()
    assert history["total"] == 1
    entry = history["items"][0]
    assert entry["filename"] == "broken.csv" and entry["status"] == "failed"
    assert "icd_10" in entry["error_message"]
    assert entry["uploaded_by"]["email"] == "admin@test.local"


def test_reupload_of_same_file_is_all_duplicates(client, db, admin_user, sample_csv_path):
    """Loading the same file twice creates nothing new and warns about the earlier upload."""
    with open(sample_csv_path, "rb") as f:
        content = f.read()
    assert _upload(client, admin_user, content, "sample_mra_data.csv").status_code == 200

    res = _upload(client, admin_user, content, "sample_mra_data.csv")

    assert res.status_code == 200
    body = res.json()
    assert body["duplicate_rows"] == 128
    assert body["new_opportunities"] == body["merged_rows"] == body["rejected_rows"] == 0
    assert _count(db, Opportunity.id) == 116
    assert any("already uploaded" in w and "admin@test.local" in w for w in body["warnings"])
    # Warnings are stored on the batch, so they are still visible later in upload history.
    history = client.get("/api/uploads", headers=auth_headers(admin_user)).json()["items"]
    assert history[0]["id"] == body["id"] and history[0]["warnings"] == body["warnings"]


def test_bad_rows_rejected_with_reason_good_rows_load(client, db, admin_user):
    """Row-level problems reject only that row, with a reason the admin can act on."""
    content = _csv(
        [
            _row(),
            _row(icd_10="NOT-A-CODE"),
            _row(member_id="", icd_10="I509"),
            _row(icd_10="I10", hcc_code="", hcc_description="Non-HCC", last_dos="13/45/2024"),
            # Same policy number claimed by another member: identity conflict, not a new member.
            _row(member_id="MEM999", member_name="Someone Else", icd_10="J449"),
        ]
    )

    body = _upload(client, admin_user, content).json()

    assert body["total_rows"] == 5
    assert body["new_opportunities"] == 1 and body["rejected_rows"] == 4
    reasons = {e["row_number"]: e["error"] for e in body["row_errors"]}
    assert "icd_10 'NOT-A-CODE' is not a valid ICD-10 code" in reasons[2]
    assert "member_id is required" in reasons[3]
    assert "last_dos '13/45/2024' is not a valid date" in reasons[4]
    assert "already belongs to member MEM001" in reasons[5]
    assert body["row_errors"][0]["raw_row"]["icd_10"] == "NOT-A-CODE"
    assert db.get(Member, "MEM999") is None

    detail = client.get(f"/api/uploads/{body['id']}", headers=auth_headers(admin_user)).json()
    assert [e["row_number"] for e in detail["row_errors"]] == [2, 3, 4, 5]


def test_coder_cannot_upload(client, factory):
    """Only admins load files: a CSV spans all providers, coders are provider-scoped."""
    coder = factory.user(Role.CODER)
    assert _upload(client, coder, _csv([_row()])).status_code == 403
    assert client.get("/api/uploads", headers=auth_headers(coder)).status_code == 403


def test_new_evidence_on_confirmed_opportunity_flags_but_keeps_status(client, db, factory, admin_user):
    """Ingestion never changes a coder's disposition; it flags has_new_evidence for a second look."""
    member = factory.member("MEM001")
    payer = factory.payer("Aetna")
    provider = factory.provider("Dr. Garcia", "Palm Medical Group")
    batch = factory.batch(admin_user)
    opp = factory.opportunity(member, provider, payer, batch, icd_10="E119", payment_year=2025, status="confirmed")

    body = _upload(client, admin_user, _csv([_row(initiative="Audit", evidence="Chart audit PY2025")])).json()

    assert body["merged_rows"] == 1 and body["new_opportunities"] == 0
    db.refresh(opp)
    assert opp.status == "confirmed"
    assert opp.has_new_evidence is True
    assert opp.initiatives == ["HCC Recapture", "Audit"]
