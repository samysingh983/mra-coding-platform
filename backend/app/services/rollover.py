"""Year-over-year rollover: classify every opportunity as current / recaptured / dropped.

Rule (recomputed for ALL opportunities after each upload, because a file for a new payment year
can change the state of everything loaded before it):

- latest_year = max(payment_year) over all opportunities.
- payment_year == latest_year                                    -> current
- earlier year AND the same member has an opportunity in a later
  year for the same condition                                     -> recaptured (superseded)
- otherwise                                                       -> dropped (revenue at risk)

"Same condition" means the same HCC code, because payment is per HCC: E1165 in PY2024 is
recaptured by E1140 in PY2025 (both HCC 38). Non-HCC rows have no HCC, so they match on icd_10.

This is a single set-based UPDATE (no Python loop), so it stays fast on large tables; the EXISTS
probe is served by the (member_id) index on opportunities.
"""

from collections import Counter

from sqlalchemy import and_, case, exists, func, or_, select, update
from sqlalchemy.orm import Session, aliased

from app.models import Opportunity, RolloverState


def recompute_rollover(db: Session) -> Counter[str]:
    """Updates rollover_state in place; returns how many opportunities moved INTO each state."""
    # Aliases so these subqueries scan the table independently of the row being updated
    # (otherwise SQLAlchemy would correlate them to the UPDATE target).
    newest = aliased(Opportunity)
    later = aliased(Opportunity)

    latest_year = select(func.max(newest.payment_year)).scalar_subquery()
    same_condition = or_(
        and_(Opportunity.hcc_code.is_not(None), later.hcc_code == Opportunity.hcc_code),
        and_(Opportunity.hcc_code.is_(None), later.icd_10 == Opportunity.icd_10),
    )
    present_in_later_year = exists().where(
        later.member_id == Opportunity.member_id,
        later.payment_year > Opportunity.payment_year,
        same_condition,
    )
    new_state = case(
        (Opportunity.payment_year == latest_year, RolloverState.CURRENT.value),
        (present_in_later_year, RolloverState.RECAPTURED.value),
        else_=RolloverState.DROPPED.value,
    )

    # Only touch rows whose state actually changes (keeps updated_at meaningful).
    stmt = (
        update(Opportunity)
        .where(Opportunity.rollover_state != new_state)
        .values(rollover_state=new_state)
        .returning(Opportunity.rollover_state)
    )
    changed = db.execute(stmt, execution_options={"synchronize_session": False}).scalars().all()
    return Counter(changed)
