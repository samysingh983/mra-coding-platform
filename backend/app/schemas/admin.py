"""Admin API schemas: user management, provider-to-coder mapping, PHI access log."""

import re
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.models import Role
from app.schemas.auth import ProviderRef

PASSWORD_MIN_LENGTH = 8
# Deliberately simple: staff accounts may use internal domains (e.g. mra.local) that strict
# validators such as EmailStr reject as "special-use".
EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------
class AdminUserOut(BaseModel):
    """A user as admins see it. Deliberately has no password field of any kind."""

    id: int
    email: str
    full_name: str
    role: Role
    is_active: bool
    created_at: datetime
    providers: list[ProviderRef]


class UserCreate(BaseModel):
    email: str
    full_name: str = Field(min_length=1, max_length=255)
    role: Role
    password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=128)
    provider_ids: list[int] = Field(default_factory=list, description="Only allowed for coders.")

    @field_validator("email")
    @classmethod
    def normalise_email(cls, value: str) -> str:
        email = value.strip().lower()
        if len(email) > 255 or not EMAIL_PATTERN.match(email):
            raise ValueError("Enter a valid email address")
        return email

    @field_validator("full_name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Name must not be blank")
        return value.strip()


class UserUpdate(BaseModel):
    """Partial update: only the fields that are sent are changed."""

    full_name: str | None = Field(default=None, min_length=1, max_length=255)
    role: Role | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=PASSWORD_MIN_LENGTH, max_length=128)

    @field_validator("full_name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Name must not be blank")
        return value.strip() if value is not None else None


class ProviderAssignment(BaseModel):
    provider_ids: list[int]


# ---------------------------------------------------------------------------
# Providers overview
# ---------------------------------------------------------------------------
class CoderRef(BaseModel):
    id: int
    full_name: str
    email: str
    is_active: bool


class AdminProviderOut(BaseModel):
    id: int
    name: str
    provider_group: str
    coders: list[CoderRef]
    open_opportunities: int
    # Open work exists but no active coder can see it: nobody will ever work these opportunities.
    unassigned_work: bool


# ---------------------------------------------------------------------------
# Access log
# ---------------------------------------------------------------------------
class AccessLogEntry(BaseModel):
    id: int
    created_at: datetime
    user_id: int | None
    user_email: str | None  # None for failed logins (no authenticated user)
    user_name: str | None
    action: str
    resource_type: str | None
    resource_id: str | None
    ip_address: str | None
    details: dict | None


class AccessLogPage(BaseModel):
    items: list[AccessLogEntry]
    next_cursor: int | None  # pass as `cursor` to get the next (older) page; None = no more rows
