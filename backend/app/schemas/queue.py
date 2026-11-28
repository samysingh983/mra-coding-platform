"""Request/response shapes for the member-centric work queue (C2)."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from app.models import DispositionStatus
from app.schemas.common import OpportunityOut

# "open_work" = every status in OPEN_STATUSES (the default view); "all" = no status filter.
StatusFilter = Literal[
    "open_work",
    "all",
    "open",
    "confirmed",
    "denied",
    "pending_chart",
    "referred_to_provider",
]


class QueueFilters(BaseModel):
    """Work-queue filters. They apply per opportunity; the list then groups matches by member."""

    provider_id: int | None = None
    payer_id: int | None = None
    initiative: str | None = None
    status: StatusFilter = "open_work"
    include_non_hcc: bool = False
    drop_off_only: bool = False
    conflict_only: bool = False
    payment_year: int | None = None
    search: str | None = Field(default=None, max_length=100)  # member_id prefix or name fragment


class MemberListQuery(QueueFilters):
    """Query string of GET /members: the filters plus keyset paging."""

    cursor: str | None = None  # opaque next_cursor from the previous page
    limit: int = Field(default=50, ge=1, le=200)


# ---------------------------------------------------------------------------
# Filter options
# ---------------------------------------------------------------------------
class ProviderOption(BaseModel):
    id: int
    name: str
    provider_group: str


class PayerOption(BaseModel):
    id: int
    name: str


class FilterOptions(BaseModel):
    providers: list[ProviderOption]
    payers: list[PayerOption]
    initiatives: list[str]
    statuses: list[str] = [s.value for s in DispositionStatus]
    payment_years: list[int]


# ---------------------------------------------------------------------------
# Member list
# ---------------------------------------------------------------------------
class MemberQueueItem(BaseModel):
    member_id: str
    full_name: str
    date_of_birth: date | None
    payer_names: list[str]
    provider_names: list[str]
    open_count: int  # matching opportunities still in OPEN_STATUSES
    total_count: int  # all matching opportunities
    has_drop_off: bool
    has_conflict: bool
    has_new_evidence: bool


class MemberQueuePage(BaseModel):
    items: list[MemberQueueItem]
    next_cursor: str | None  # opaque; pass back as ?cursor= to get the next page
    total_members: int  # exact up to the cap (services.queue.TOTAL_MEMBERS_CAP)
    total_is_capped: bool  # true -> there are more than total_members ("1,000+")


# ---------------------------------------------------------------------------
# Member drill-down
# ---------------------------------------------------------------------------
class CoverageOut(BaseModel):
    payer_name: str
    policy_number: str


class MemberDetail(BaseModel):
    member_id: str
    full_name: str
    date_of_birth: date | None
    identity_warning: str | None
    coverages: list[CoverageOut]
    opportunities: list[OpportunityOut]
