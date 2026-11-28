"""PHI access logging (HIPAA). Call log_access() from any endpoint that reads or changes PHI."""

from fastapi import Request
from sqlalchemy.orm import Session

from app.models import AccessLog, User


def log_access(
    db: Session,
    user: User | None,
    action: str,
    resource_type: str | None = None,
    resource_id: str | None = None,
    request: Request | None = None,
    details: dict | None = None,
) -> None:
    """Adds an access-log row to the current session. The caller's commit persists it, so the
    log entry and the action it describes succeed or fail together."""
    db.add(
        AccessLog(
            user_id=user.id if user else None,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            ip_address=request.client.host if request and request.client else None,
            details=details,
        )
    )
