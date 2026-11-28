"""Work-queue queries (C2): member-centric list, member drill-down and filter options.

Performance notes (see docs/performance.md):
- The member list is ONE aggregate statement over `opportunities` (GROUP BY member_id ORDER BY member_id
  LIMIT n+1). Member names / payers are fetched afterwards for the page's members only.
- Pagination is keyset ("seek"): the cursor is the last member_id of the previous page and the next page
  starts with `member_id > cursor`. Cost stays flat however deep the coder pages, unlike OFFSET which
  re-reads and discards every earlier row.
- Every query is restricted by `provider_scope_filter`, so coders only ever see their providers' work.
"""

from __future__ import annotations

import base64
import binascii

from sqlalchemy import ColumnElement, Select, distinct, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.deps import provider_scope_filter, visible_provider_ids
from app.models import (
    OPEN_STATUSES,
    Member,
    MemberCoverage,
    Opportunity,
    OpportunitySource,
    Payer,
    Provider,
    RolloverState,
    User,
)
from app.schemas.common import opportunity_to_out
from app.schemas.queue import (
    CoverageOut,
    FilterOptions,
    MemberDetail,
    MemberQueueItem,
    MemberQueuePage,
    PayerOption,
    ProviderOption,
    QueueFilters,
)


# Above this many members the list shows "1,000+": an exact number isn't actionable for a coder and
# counting it would cost more than the page itself.
TOTAL_MEMBERS_CAP = 1000


class InvalidCursor(ValueError):
    """The client sent a cursor we did not issue (or tampered with it)."""


# ---------------------------------------------------------------------------
# Cursor encoding: opaque to clients, so we can change the keyset later without breaking them.
# ---------------------------------------------------------------------------
def encode_cursor(member_id: str) -> str:
    return base64.urlsafe_b64encode(member_id.encode()).decode()


def decode_cursor(cursor: str) -> str:
    try:
        member_id = base64.b64decode(cursor, altchars=b"-_", validate=True).decode()
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise InvalidCursor("Invalid cursor") from exc
    if not member_id:
        raise InvalidCursor("Invalid cursor")
    return member_id


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# ---------------------------------------------------------------------------
# Member list
# ---------------------------------------------------------------------------
def queue_conditions(db: Session, user: User, filters: QueueFilters) -> list[ColumnElement[bool]]:
    """WHERE clauses selecting the opportunities that belong in the queue for these filters."""
    opp = Opportunity
    conditions: list[ColumnElement[bool]] = [
        provider_scope_filter(db, user, opp.provider_id),
        # A recaptured prior-year opportunity is superseded by the same condition in the later year.
        opp.rollover_state != RolloverState.RECAPTURED.value,
    ]
    if filters.status == "open_work":
        conditions.append(opp.status.in_(OPEN_STATUSES))
    elif filters.status != "all":
        conditions.append(opp.status == filters.status)
    if not filters.include_non_hcc:
        conditions.append(opp.is_hcc.is_(True))
    if filters.provider_id is not None:
        conditions.append(opp.provider_id == filters.provider_id)
    if filters.payer_id is not None:
        conditions.append(opp.payer_ids.contains([filters.payer_id]))  # @> uses the GIN index
    if filters.initiative:
        conditions.append(opp.initiatives.contains([filters.initiative]))
    if filters.drop_off_only:
        conditions.append(opp.rollover_state == RolloverState.DROPPED.value)
    if filters.conflict_only:
        conditions.append(opp.hcc_conflict.is_(True))
    if filters.payment_year is not None:
        conditions.append(opp.payment_year == filters.payment_year)
    if filters.search and filters.search.strip():
        term = _escape_like(filters.search.strip())
        matching_members = select(Member.member_id).where(
            or_(Member.member_id.ilike(f"{term}%"), Member.full_name.ilike(f"%{term}%"))
        )
        conditions.append(opp.member_id.in_(matching_members))
    return conditions


def member_page_query(conditions: list[ColumnElement[bool]], after_member_id: str | None, limit: int) -> Select:
    """One page of per-member aggregates: GROUP BY member_id ORDER BY member_id LIMIT limit+1."""
    opp = Opportunity
    if after_member_id is not None:
        conditions = [*conditions, opp.member_id > after_member_id]
    return (
        select(
            opp.member_id,
            func.count().filter(opp.status.in_(OPEN_STATUSES)).label("open_count"),
            func.count().label("total_count"),
            func.bool_or(opp.rollover_state == RolloverState.DROPPED.value).label("has_drop_off"),
            func.bool_or(opp.hcc_conflict).label("has_conflict"),
            func.bool_or(opp.has_new_evidence).label("has_new_evidence"),
            func.array_agg(distinct(opp.provider_id)).label("provider_ids"),
        )
        .where(*conditions)
        .group_by(opp.member_id)
        .order_by(opp.member_id)
        .limit(limit + 1)  # one extra row tells us whether another page exists
    )


def member_count_query(conditions: list[ColumnElement[bool]]) -> Select:
    """Number of matching members, counted only up to TOTAL_MEMBERS_CAP + 1.

    An exact COUNT(DISTINCT member_id) has to visit every matching row (≈150-550 ms at 200k rows and
    linear in table size), while the page itself costs a few ms. Counting the same GROUP BY/ORDER BY
    shape with a LIMIT lets Postgres stop early, so the cost is bounded. See docs/performance.md.
    """
    capped = (
        select(Opportunity.member_id)
        .where(*conditions)
        .group_by(Opportunity.member_id)
        .order_by(Opportunity.member_id)
        .limit(TOTAL_MEMBERS_CAP + 1)
        .subquery()
    )
    return select(func.count()).select_from(capped)


def list_members(
    db: Session, user: User, filters: QueueFilters, cursor: str | None, limit: int
) -> MemberQueuePage:
    conditions = queue_conditions(db, user, filters)
    after_member_id = decode_cursor(cursor) if cursor else None
    rows = db.execute(member_page_query(conditions, after_member_id, limit)).all()

    has_more = len(rows) > limit
    rows = rows[:limit]
    total = db.scalar(member_count_query(conditions)) or 0
    return MemberQueuePage(
        items=_build_items(db, rows),
        next_cursor=encode_cursor(rows[-1].member_id) if has_more else None,
        total_members=min(total, TOTAL_MEMBERS_CAP),
        total_is_capped=total > TOTAL_MEMBERS_CAP,
    )


def _build_items(db: Session, rows) -> list[MemberQueueItem]:
    """Joins member details, payers and provider names for one page of aggregate rows (small IN lists)."""
    if not rows:
        return []
    member_ids = [r.member_id for r in rows]

    members = {
        m.member_id: m
        for m in db.execute(
            select(Member.member_id, Member.full_name, Member.date_of_birth).where(
                Member.member_id.in_(member_ids)
            )
        )
    }
    payers_by_member: dict[str, set[str]] = {}
    for member_id, payer_name in db.execute(
        select(MemberCoverage.member_id, Payer.name)
        .join(Payer, Payer.id == MemberCoverage.payer_id)
        .where(MemberCoverage.member_id.in_(member_ids))
    ):
        payers_by_member.setdefault(member_id, set()).add(payer_name)

    provider_ids = {pid for r in rows for pid in r.provider_ids}
    provider_names = dict(db.execute(select(Provider.id, Provider.name).where(Provider.id.in_(provider_ids))).all())

    return [
        MemberQueueItem(
            member_id=r.member_id,
            full_name=members[r.member_id].full_name,
            date_of_birth=members[r.member_id].date_of_birth,
            payer_names=sorted(payers_by_member.get(r.member_id, ())),
            provider_names=sorted(provider_names[pid] for pid in r.provider_ids),
            open_count=r.open_count,
            total_count=r.total_count,
            has_drop_off=r.has_drop_off,
            has_conflict=r.has_conflict,
            has_new_evidence=r.has_new_evidence,
        )
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Member drill-down
# ---------------------------------------------------------------------------
def _detail_sort_key(opp: Opportunity) -> tuple:
    """Open work first, then latest payment year first, then HCC code (numerically), Non-HCC last."""
    is_open_work = opp.status in OPEN_STATUSES and opp.rollover_state != RolloverState.RECAPTURED.value
    hcc = opp.hcc_code or ""
    return (
        not is_open_work,
        -opp.payment_year,
        not opp.is_hcc,
        int(hcc) if hcc.isdigit() else 0,
        hcc,
        opp.icd_10,
    )


def get_member_detail(db: Session, user: User, member_id: str) -> MemberDetail | None:
    """All of the member's opportunities in the user's scope, including Non-HCC and recaptured ones,
    so the drill-down tells the full story. None if nothing is visible (caller returns 404)."""
    opportunities = db.scalars(
        select(Opportunity)
        .where(Opportunity.member_id == member_id, provider_scope_filter(db, user, Opportunity.provider_id))
        .options(
            selectinload(Opportunity.sources).selectinload(OpportunitySource.payer),
            selectinload(Opportunity.sources).selectinload(OpportunitySource.provider),
            selectinload(Opportunity.provider),
            selectinload(Opportunity.last_dispositioned_by_user),
        )
    ).all()
    if not opportunities:
        return None

    member = db.scalar(
        select(Member)
        .where(Member.member_id == member_id)
        .options(selectinload(Member.coverages).selectinload(MemberCoverage.payer))
    )
    coverages = sorted(member.coverages, key=lambda c: (c.payer.name, c.policy_number))
    return MemberDetail(
        member_id=member.member_id,
        full_name=member.full_name,
        date_of_birth=member.date_of_birth,
        identity_warning=member.identity_warning,
        coverages=[CoverageOut(payer_name=c.payer.name, policy_number=c.policy_number) for c in coverages],
        opportunities=[opportunity_to_out(o) for o in sorted(opportunities, key=_detail_sort_key)],
    )


# ---------------------------------------------------------------------------
# Filter options
# ---------------------------------------------------------------------------
def get_filter_options(db: Session, user: User) -> FilterOptions:
    provider_query = select(Provider).order_by(Provider.provider_group, Provider.name)
    scoped_ids = visible_provider_ids(db, user)
    if scoped_ids is not None:
        provider_query = provider_query.where(Provider.id.in_(scoped_ids))
    providers = db.scalars(provider_query).all()

    payers = db.scalars(select(Payer).order_by(Payer.name)).all()

    in_scope = provider_scope_filter(db, user, Opportunity.provider_id)
    initiatives = db.scalars(
        select(func.unnest(Opportunity.initiatives)).where(in_scope).distinct()
    ).all()
    payment_years = db.scalars(
        select(Opportunity.payment_year).where(in_scope).distinct().order_by(Opportunity.payment_year.desc())
    ).all()

    return FilterOptions(
        providers=[ProviderOption(id=p.id, name=p.name, provider_group=p.provider_group) for p in providers],
        payers=[PayerOption(id=p.id, name=p.name) for p in payers],
        initiatives=sorted(initiatives),
        payment_years=list(payment_years),
    )
