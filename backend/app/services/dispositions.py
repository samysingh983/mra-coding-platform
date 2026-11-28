"""Disposition workflow: coders set a status + justification on an opportunity; every change is audited.

Two tables are involved:
- opportunities.status / version / last_dispositioned_*: the *current* disposition.
- disposition_events: the append-only history (who, when, previous -> new, note). Rows are only
  ever INSERTed here — never updated or deleted — so the trail is a faithful audit record (NF2).

Concurrency: two coders may have the same opportunity open. We use optimistic locking on
Opportunity.version with an atomic compare-and-set UPDATE (... WHERE version = :expected), so the
second save is rejected with the latest state instead of silently overwriting the first.
"""

from __future__ import annotations

from datetime import timezone

from fastapi import Request
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, selectinload

from app.deps import provider_scope_filter
from app.models import DispositionEvent, Opportunity, OpportunitySource, User
from app.schemas.common import OpportunityOut, opportunity_to_out
from app.schemas.dispositions import DispositionEventOut
from app.services.audit import log_access


class OpportunityNotFound(Exception):
    """Opportunity does not exist or is outside the user's provider scope (both map to 404)."""


class StaleVersion(Exception):
    """The opportunity changed since the coder loaded it; carries the latest state for the client."""

    def __init__(self, message: str, current: OpportunityOut):
        super().__init__(message)
        self.message = message
        self.current = current


def _get_in_scope(db: Session, user: User, opportunity_id: int, *, with_details: bool = False) -> Opportunity:
    stmt = select(Opportunity).where(
        Opportunity.id == opportunity_id,
        provider_scope_filter(db, user, Opportunity.provider_id),
    )
    if with_details:
        # Everything opportunity_to_out() touches, loaded up front (no N+1).
        stmt = stmt.options(
            selectinload(Opportunity.sources).selectinload(OpportunitySource.payer),
            selectinload(Opportunity.sources).selectinload(OpportunitySource.provider),
            selectinload(Opportunity.provider),
            selectinload(Opportunity.last_dispositioned_by_user),
        ).execution_options(populate_existing=True)
    opp = db.scalar(stmt)
    if opp is None:
        raise OpportunityNotFound()
    return opp


def _conflict_message(opp: Opportunity) -> str:
    if opp.last_dispositioned_by_user and opp.last_dispositioned_at:
        when = opp.last_dispositioned_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        return (
            f"This opportunity was updated by {opp.last_dispositioned_by_user.full_name} at {when} "
            "— review and resubmit"
        )
    return "This opportunity has changed since you loaded it — review and resubmit"


def set_disposition(
    db: Session,
    user: User,
    opportunity_id: int,
    new_status: str,
    note: str,
    expected_version: int,
    request: Request | None = None,
) -> OpportunityOut:
    """Set the current disposition and append a history event, in one transaction.

    Re-submitting the same status with a new note is allowed: it is recorded as a re-affirmation.
    Raises OpportunityNotFound (out of scope) or StaleVersion (someone else saved first).
    """
    opp = _get_in_scope(db, user, opportunity_id)
    # Status only ever changes through this function, which always bumps the version. So if the
    # compare-and-set below succeeds at `expected_version`, the status we just read is exactly the
    # value we are replacing — i.e. the correct `previous_status` for the audit event.
    previous_status = opp.status

    updated_id = None
    if opp.version == expected_version:
        updated_id = db.execute(
            update(Opportunity)
            .where(Opportunity.id == opportunity_id, Opportunity.version == expected_version)
            .values(
                status=new_status,
                version=Opportunity.version + 1,
                last_dispositioned_at=func.now(),
                last_dispositioned_by=user.id,
                has_new_evidence=False,  # the coder has now reviewed the latest evidence
            )
            .returning(Opportunity.id)
            .execution_options(synchronize_session=False)
        ).scalar_one_or_none()

    if updated_id is None:
        # Lost the race (or the client was already stale): nothing was written.
        db.rollback()
        current = _get_in_scope(db, user, opportunity_id, with_details=True)
        log_access(db, user, "disposition_conflict", "opportunity", str(opportunity_id), request,
                   details={"expected_version": expected_version, "current_version": current.version})
        db.commit()
        raise StaleVersion(_conflict_message(current), opportunity_to_out(current))

    db.add(
        DispositionEvent(
            opportunity_id=opportunity_id,
            previous_status=previous_status,
            new_status=new_status,
            note=note,
            user_id=user.id,
        )
    )
    log_access(db, user, "set_disposition", "opportunity", str(opportunity_id), request,
               details={"from": previous_status, "to": new_status})
    db.commit()

    return opportunity_to_out(_get_in_scope(db, user, opportunity_id, with_details=True))


def get_history(
    db: Session, user: User, opportunity_id: int, request: Request | None = None
) -> list[DispositionEventOut]:
    """Full disposition history for one opportunity, newest first."""
    _get_in_scope(db, user, opportunity_id)
    events = db.scalars(
        select(DispositionEvent)
        .where(DispositionEvent.opportunity_id == opportunity_id)
        .options(selectinload(DispositionEvent.user))
        # id breaks ties between events created in the same instant.
        .order_by(DispositionEvent.created_at.desc(), DispositionEvent.id.desc())
    ).all()
    log_access(db, user, "view_history", "opportunity", str(opportunity_id), request)
    db.commit()
    return [
        DispositionEventOut(
            id=e.id,
            previous_status=e.previous_status,
            new_status=e.new_status,
            note=e.note,
            user_full_name=e.user.full_name,
            user_email=e.user.email,
            created_at=e.created_at,
        )
        for e in events
    ]
