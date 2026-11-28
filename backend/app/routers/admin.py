"""Admin API: user access control, provider-to-coder mapping, PHI access log.

Every route is admin-only (router-level dependency). Business rules live in services/users.py;
this module maps domain errors to HTTP codes and records each mutation in the access log.
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import require_admin
from app.models import User
from app.schemas.admin import (
    AccessLogPage,
    AdminProviderOut,
    AdminUserOut,
    ProviderAssignment,
    UserCreate,
    UserUpdate,
)
from app.schemas.auth import ProviderRef
from app.services import users as svc
from app.services.audit import log_access

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


def _to_out(user: User) -> AdminUserOut:
    return AdminUserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        is_active=user.is_active,
        created_at=user.created_at,
        providers=[
            ProviderRef(id=p.id, name=p.name, provider_group=p.provider_group)
            for p in sorted(user.providers, key=lambda p: (p.provider_group, p.name))
        ],
    )


# Domain error -> HTTP status. 404 for unknown users; 422 for bad provider ids, like other input errors.
_ERROR_STATUS: dict[type[Exception], int] = {
    svc.UserNotFoundError: status.HTTP_404_NOT_FOUND,
    svc.EmailTakenError: status.HTTP_409_CONFLICT,
    svc.UnknownProvidersError: status.HTTP_422_UNPROCESSABLE_ENTITY,
    svc.NotACoderError: status.HTTP_400_BAD_REQUEST,
    svc.SelfLockoutError: status.HTTP_400_BAD_REQUEST,
}
_DOMAIN_ERRORS = tuple(_ERROR_STATUS)


def _http_error(exc: Exception) -> HTTPException:
    return HTTPException(status_code=_ERROR_STATUS[type(exc)], detail=str(exc))


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------
@router.get("/users", response_model=list[AdminUserOut])
def list_users(db: Session = Depends(get_db)) -> list[AdminUserOut]:
    return [_to_out(u) for u in svc.list_users(db)]


@router.post("/users", response_model=AdminUserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    body: UserCreate,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminUserOut:
    try:
        user = svc.create_user(db, body)
    except _DOMAIN_ERRORS as exc:
        raise _http_error(exc)
    log_access(
        db, admin, "admin_create_user", "user", str(user.id), request,
        details={"email": user.email, "role": user.role, "provider_ids": sorted(p.id for p in user.providers)},
    )
    db.commit()
    return _to_out(user)


@router.patch("/users/{user_id}", response_model=AdminUserOut)
def update_user(
    user_id: int,
    body: UserUpdate,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminUserOut:
    try:
        user, changes = svc.update_user(db, admin, user_id, body)
    except _DOMAIN_ERRORS as exc:
        raise _http_error(exc)
    if changes:
        log_access(db, admin, "admin_update_user", "user", str(user.id), request, details=changes)
    db.commit()
    return _to_out(user)


@router.put("/users/{user_id}/providers", response_model=AdminUserOut)
def set_user_providers(
    user_id: int,
    body: ProviderAssignment,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminUserOut:
    try:
        user, diff = svc.set_user_providers(db, user_id, body.provider_ids)
    except _DOMAIN_ERRORS as exc:
        raise _http_error(exc)
    log_access(db, admin, "admin_set_user_providers", "user", str(user.id), request, details=diff)
    db.commit()
    return _to_out(user)


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------
@router.get("/providers", response_model=list[AdminProviderOut])
def list_providers(db: Session = Depends(get_db)) -> list[AdminProviderOut]:
    return svc.provider_overview(db)


# ---------------------------------------------------------------------------
# Access log
# ---------------------------------------------------------------------------
@router.get("/access-log", response_model=AccessLogPage)
def access_log(
    request: Request,
    user_id: int | None = None,
    action: str | None = None,
    cursor: int | None = Query(default=None, description="id of the last row of the previous page"),
    limit: int = Query(default=50, ge=1, le=200),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AccessLogPage:
    items, next_cursor = svc.list_access_log(db, user_id, action, cursor, limit)
    # The log itself references PHI (member ids), so reading it is audited too: once per search,
    # not per "Load more" page.
    if cursor is None:
        log_access(
            db, admin, "admin_view_access_log", "access_log", None, request,
            details={"user_id": user_id, "action": action},
        )
        db.commit()
    return AccessLogPage(items=items, next_cursor=next_cursor)


@router.get("/access-log/actions", response_model=list[str])
def access_log_actions(db: Session = Depends(get_db)) -> list[str]:
    """Distinct action names, for the filter dropdown."""
    return svc.access_log_actions(db)
