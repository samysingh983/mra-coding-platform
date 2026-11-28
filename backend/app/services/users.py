"""User administration: accounts, provider-to-coder mapping, and access-log queries.

Functions here change the session but never commit: the router adds the access-log entry and
commits once, so an admin action and its audit record are persisted together or not at all.
"""

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.models import OPEN_STATUSES, AccessLog, Opportunity, Provider, Role, User
from app.schemas.admin import (
    AccessLogEntry,
    AdminProviderOut,
    CoderRef,
    UserCreate,
    UserUpdate,
)
from app.security import hash_password


# ---------------------------------------------------------------------------
# Domain errors (mapped to HTTP status codes by the router)
# ---------------------------------------------------------------------------
class UserNotFoundError(Exception):
    pass


class EmailTakenError(Exception):
    pass


class UnknownProvidersError(Exception):
    def __init__(self, missing: list[int]):
        super().__init__(f"Unknown provider id(s): {', '.join(map(str, missing))}")
        self.missing = missing


class NotACoderError(Exception):
    def __init__(self) -> None:
        super().__init__("Providers can only be assigned to coders (admins already see every provider)")


class SelfLockoutError(Exception):
    """An admin tried to deactivate or demote their own account."""


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------
def list_users(db: Session) -> list[User]:
    return list(
        db.scalars(select(User).options(selectinload(User.providers)).order_by(User.role, User.full_name))
    )


def get_user(db: Session, user_id: int) -> User:
    user = db.scalar(select(User).options(selectinload(User.providers)).where(User.id == user_id))
    if user is None:
        raise UserNotFoundError(f"User {user_id} not found")
    return user


def create_user(db: Session, data: UserCreate) -> User:
    if data.provider_ids and data.role != Role.CODER:
        raise NotACoderError()
    if db.scalar(select(User.id).where(func.lower(User.email) == data.email)) is not None:
        raise EmailTakenError(f"A user with email {data.email} already exists")

    user = User(
        email=data.email,
        full_name=data.full_name,
        role=data.role.value,
        password_hash=hash_password(data.password),
        is_active=True,
    )
    user.providers = _load_providers(db, data.provider_ids)
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:  # concurrent create with the same email
        db.rollback()
        raise EmailTakenError(f"A user with email {data.email} already exists") from exc
    return user


def update_user(db: Session, actor: User, user_id: int, data: UserUpdate) -> tuple[User, dict]:
    """Applies a partial update. Returns the user and a description of what changed (for the
    access log; password values are never included)."""
    user = get_user(db, user_id)

    # Guard against an admin locking themself (and possibly everyone) out of administration.
    if user.id == actor.id:
        if data.is_active is False:
            raise SelfLockoutError("You cannot deactivate your own account")
        if data.role is not None and data.role != Role.ADMIN:
            raise SelfLockoutError("You cannot remove your own admin role")

    changes: dict = {}
    if data.full_name is not None and data.full_name != user.full_name:
        changes["full_name"] = {"from": user.full_name, "to": data.full_name}
        user.full_name = data.full_name
    if data.is_active is not None and data.is_active != user.is_active:
        changes["is_active"] = {"from": user.is_active, "to": data.is_active}
        user.is_active = data.is_active
    if data.role is not None and data.role.value != user.role:
        changes["role"] = {"from": user.role, "to": data.role.value}
        user.role = data.role.value
        if data.role == Role.ADMIN and user.providers:
            # Admins are unscoped; a stale mapping would only confuse a later demotion.
            changes["providers_cleared"] = [p.id for p in user.providers]
            user.providers = []
    if data.password is not None:
        user.password_hash = hash_password(data.password)
        changes["password_reset"] = True
    db.flush()
    return user, changes


def set_user_providers(db: Session, user_id: int, provider_ids: list[int]) -> tuple[User, dict]:
    """Replaces a coder's provider mapping. Scoping reads the mapping on every request, so the
    coder's very next request reflects the change; no token refresh is needed."""
    user = get_user(db, user_id)
    if user.role != Role.CODER.value:
        raise NotACoderError()

    before = {p.id for p in user.providers}
    user.providers = _load_providers(db, provider_ids)
    after = {p.id for p in user.providers}
    db.flush()
    return user, {"added": sorted(after - before), "removed": sorted(before - after)}


def _load_providers(db: Session, provider_ids: list[int]) -> list[Provider]:
    wanted = set(provider_ids)
    if not wanted:
        return []
    providers = list(db.scalars(select(Provider).where(Provider.id.in_(wanted))))
    missing = sorted(wanted - {p.id for p in providers})
    if missing:
        raise UnknownProvidersError(missing)
    return providers


# ---------------------------------------------------------------------------
# Providers overview
# ---------------------------------------------------------------------------
def provider_overview(db: Session) -> list[AdminProviderOut]:
    """Every provider with its coders and open workload, flagging open work no active coder can see."""
    open_counts = dict(
        db.execute(
            select(Opportunity.provider_id, func.count())
            .where(Opportunity.status.in_(OPEN_STATUSES))
            .group_by(Opportunity.provider_id)
        ).all()
    )
    providers = db.scalars(
        select(Provider).options(selectinload(Provider.coders)).order_by(Provider.provider_group, Provider.name)
    )

    result = []
    for p in providers:
        coders = sorted(p.coders, key=lambda u: u.full_name)
        open_count = open_counts.get(p.id, 0)
        result.append(
            AdminProviderOut(
                id=p.id,
                name=p.name,
                provider_group=p.provider_group,
                coders=[CoderRef(id=c.id, full_name=c.full_name, email=c.email, is_active=c.is_active) for c in coders],
                open_opportunities=open_count,
                unassigned_work=open_count > 0 and not any(c.is_active for c in coders),
            )
        )
    return result


# ---------------------------------------------------------------------------
# Access log
# ---------------------------------------------------------------------------
def list_access_log(
    db: Session, user_id: int | None, action: str | None, cursor: int | None, limit: int
) -> tuple[list[AccessLogEntry], int | None]:
    """Newest first, keyset-paginated on id (stable while new rows keep arriving, unlike OFFSET)."""
    query = (
        select(AccessLog, User.email, User.full_name)
        .outerjoin(User, AccessLog.user_id == User.id)
        .order_by(AccessLog.id.desc())
        .limit(limit + 1)  # one extra row tells us whether another page exists
    )
    if user_id is not None:
        query = query.where(AccessLog.user_id == user_id)
    if action:
        query = query.where(AccessLog.action == action)
    if cursor is not None:
        query = query.where(AccessLog.id < cursor)

    rows = db.execute(query).all()
    page = rows[:limit]
    items = [
        AccessLogEntry(
            id=log.id,
            created_at=log.created_at,
            user_id=log.user_id,
            user_email=email,
            user_name=name,
            action=log.action,
            resource_type=log.resource_type,
            resource_id=log.resource_id,
            ip_address=log.ip_address,
            details=log.details,
        )
        for log, email, name in page
    ]
    next_cursor = page[-1][0].id if len(rows) > limit else None
    return items, next_cursor


def access_log_actions(db: Session) -> list[str]:
    return list(db.scalars(select(AccessLog.action).distinct().order_by(AccessLog.action)))
