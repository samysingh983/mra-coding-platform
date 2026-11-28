"""Shared FastAPI dependencies: authentication, role checks and provider scoping.

Provider scoping is the core access-control rule: a coder only ever sees opportunities whose
provider is mapped to them. Every query that returns PHI must go through `provider_scope_filter`.
Admins are unrestricted (but read-only on dispositions).
"""

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import ColumnElement, select, true
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Role, User, UserProvider
from app.security import decode_access_token

_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if creds is None:
        raise unauthorized
    try:
        payload = decode_access_token(creds.credentials)
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise unauthorized
    user = db.get(User, user_id)
    # Checked on every request, so deactivating a user takes effect immediately.
    if user is None or not user.is_active:
        raise unauthorized
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != Role.ADMIN.value:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")
    return user


def require_coder(user: User = Depends(get_current_user)) -> User:
    if user.role != Role.CODER.value:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Coder role required")
    return user


def visible_provider_ids(db: Session, user: User) -> list[int] | None:
    """None = unrestricted (admin). A coder with no mappings gets [] and therefore sees nothing."""
    if user.role == Role.ADMIN.value:
        return None
    return list(db.scalars(select(UserProvider.provider_id).where(UserProvider.user_id == user.id)))


def provider_scope_filter(db: Session, user: User, provider_column) -> ColumnElement[bool]:
    """WHERE-clause fragment restricting `provider_column` to the user's providers."""
    ids = visible_provider_ids(db, user)
    if ids is None:
        return true()
    return provider_column.in_(ids)
