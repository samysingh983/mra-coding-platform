"""Request/response shapes for the disposition workflow (C3)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

NOTE_MIN_LENGTH = 10
NOTE_MAX_LENGTH = 2000

# "open" is deliberately absent: it is the initial state, a coder cannot move an opportunity back to it.
# Must match models.CODER_SETTABLE_STATUSES (Literal needs the values spelled out for OpenAPI/validation).
SettableStatus = Literal["confirmed", "denied", "pending_chart", "referred_to_provider"]


class DispositionRequest(BaseModel):
    status: SettableStatus
    note: str
    # The Opportunity.version the coder was looking at; a mismatch means someone else changed it (409).
    expected_version: int = Field(ge=1)

    @field_validator("note")
    @classmethod
    def note_is_a_real_justification(cls, value: str) -> str:
        note = value.strip()
        if len(note) < NOTE_MIN_LENGTH:
            raise ValueError(
                f"Justification note is required (at least {NOTE_MIN_LENGTH} characters) — "
                "explain why this disposition fits this opportunity"
            )
        if len(note) > NOTE_MAX_LENGTH:
            raise ValueError(f"Justification note must be at most {NOTE_MAX_LENGTH} characters")
        return note


class DispositionEventOut(BaseModel):
    id: int
    previous_status: str
    new_status: str
    note: str
    user_full_name: str
    user_email: str
    created_at: datetime
