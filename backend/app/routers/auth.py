from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import User
from app.schemas.auth import LoginRequest, LoginResponse, ProviderRef, UserMe
from app.security import create_access_token, verify_password
from app.services.audit import log_access

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _to_me(user: User) -> UserMe:
    return UserMe(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        providers=[ProviderRef(id=p.id, name=p.name, provider_group=p.provider_group) for p in user.providers],
    )


@router.post("/login", response_model=LoginResponse)
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)) -> LoginResponse:
    email = body.email.strip().lower()
    user = db.scalar(select(User).where(func.lower(User.email) == email))
    if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
        log_access(db, None, "login_failed", "user", email[:128], request)
        db.commit()
        # One message for unknown email / wrong password / inactive user, so we don't reveal which.
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    log_access(db, user, "login", "user", str(user.id), request)
    db.commit()
    return LoginResponse(access_token=create_access_token(user.id, user.role), user=_to_me(user))


@router.get("/me", response_model=UserMe)
def me(user: User = Depends(get_current_user)) -> UserMe:
    return _to_me(user)
