"""Disposition workflow endpoints (C3). Thin HTTP layer over app.services.dispositions."""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user, require_coder
from app.models import User
from app.schemas.common import OpportunityOut
from app.schemas.dispositions import DispositionEventOut, DispositionRequest
from app.services import dispositions as service

router = APIRouter(prefix="/api/opportunities", tags=["dispositions"])

_NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Opportunity not found")


@router.post("/{opportunity_id}/disposition", response_model=OpportunityOut)
def set_disposition(
    opportunity_id: int,
    body: DispositionRequest,
    request: Request,
    user: User = Depends(require_coder),  # admins are read-only on dispositions
    db: Session = Depends(get_db),
) -> OpportunityOut:
    try:
        return service.set_disposition(
            db, user, opportunity_id, body.status, body.note, body.expected_version, request
        )
    except service.OpportunityNotFound:
        raise _NOT_FOUND
    except service.StaleVersion as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": exc.message, "current": exc.current.model_dump(mode="json")},
        )


@router.get("/{opportunity_id}/history", response_model=list[DispositionEventOut])
def get_history(
    opportunity_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[DispositionEventOut]:
    try:
        return service.get_history(db, user, opportunity_id, request)
    except service.OpportunityNotFound:
        raise _NOT_FOUND
