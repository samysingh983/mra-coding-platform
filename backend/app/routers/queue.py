"""Work queue (C2): member-centric list, member drill-down and filter options.

Any authenticated user; coders are provider-scoped inside the service layer.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import User
from app.schemas.queue import FilterOptions, MemberDetail, MemberListQuery, MemberQueuePage
from app.services import queue as queue_service
from app.services.audit import log_access

router = APIRouter(prefix="/api/queue", tags=["queue"])


@router.get("/filter-options", response_model=FilterOptions)
def filter_options(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> FilterOptions:
    # No PHI here (provider/payer names, initiatives, years), so no access-log entry.
    return queue_service.get_filter_options(db, user)


@router.get("/members", response_model=MemberQueuePage)
def list_members(
    request: Request,
    params: Annotated[MemberListQuery, Query()],
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MemberQueuePage:
    try:
        # MemberListQuery is a QueueFilters (plus paging), so it is passed as the filters directly.
        page = queue_service.list_members(db, user, params, params.cursor, params.limit)
    except queue_service.InvalidCursor:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid cursor")
    # The list shows member names and DOBs (PHI), so the view is logged with the filters used.
    log_access(
        db, user, "view_queue", "member_list", None, request,
        details={
            "filters": params.model_dump(exclude_defaults=True, exclude={"cursor", "limit"}),
            "returned": len(page.items),
        },
    )
    db.commit()
    return page


@router.get("/members/{member_id}", response_model=MemberDetail)
def member_detail(
    member_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MemberDetail:
    detail = queue_service.get_member_detail(db, user, member_id)
    if detail is None:
        # 404 (not 403) for members outside the coder's scope, so existence isn't leaked.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")
    log_access(db, user, "view_member", "member", member_id, request)
    db.commit()
    return detail
