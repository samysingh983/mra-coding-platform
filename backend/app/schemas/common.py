"""Response shapes shared by several modules (queue member detail + disposition responses)."""

from datetime import date, datetime

from pydantic import BaseModel


class OpportunitySourceOut(BaseModel):
    id: int
    source_file: str | None
    initiative: str
    evidence: str | None
    last_dos: date | None
    payer_name: str
    policy_number: str
    provider_name: str
    reported_hcc_code: str | None
    reported_hcc_description: str | None
    batch_id: int
    loaded_at: datetime


class OpportunityOut(BaseModel):
    id: int
    member_id: str
    payment_year: int
    icd_10: str
    icd_10_description: str | None
    hcc_code: str | None
    hcc_description: str | None
    is_hcc: bool
    hcc_conflict: bool
    conflicting_hcc_codes: list[str]  # distinct reported HCCs when hcc_conflict is true
    initiatives: list[str]
    payer_names: list[str]
    provider_name: str
    provider_group: str
    last_dos: date | None
    status: str
    version: int
    rollover_state: str
    has_new_evidence: bool
    last_dispositioned_at: datetime | None
    last_dispositioned_by: str | None  # user's full name
    sources: list[OpportunitySourceOut]


def opportunity_to_out(opp) -> OpportunityOut:
    """Build OpportunityOut from an Opportunity ORM object.

    Needs relationships: sources (+ payer, provider), provider, last_dispositioned_by_user.
    Callers should eager-load them (selectinload) to avoid N+1 queries.
    """
    sources = [
        OpportunitySourceOut(
            id=s.id,
            source_file=s.source_file,
            initiative=s.initiative,
            evidence=s.evidence,
            last_dos=s.last_dos,
            payer_name=s.payer.name,
            policy_number=s.policy_number,
            provider_name=s.provider.name,
            reported_hcc_code=s.reported_hcc_code,
            reported_hcc_description=s.reported_hcc_description,
            batch_id=s.batch_id,
            loaded_at=s.created_at,
        )
        for s in opp.sources
    ]
    reported = sorted({s.reported_hcc_code for s in opp.sources if s.reported_hcc_code})
    return OpportunityOut(
        id=opp.id,
        member_id=opp.member_id,
        payment_year=opp.payment_year,
        icd_10=opp.icd_10,
        icd_10_description=opp.icd_10_description,
        hcc_code=opp.hcc_code,
        hcc_description=opp.hcc_description,
        is_hcc=opp.is_hcc,
        hcc_conflict=opp.hcc_conflict,
        conflicting_hcc_codes=reported if opp.hcc_conflict else [],
        initiatives=list(opp.initiatives or []),
        payer_names=sorted({s.payer_name for s in sources}),
        provider_name=opp.provider.name,
        provider_group=opp.provider.provider_group,
        last_dos=opp.last_dos,
        status=opp.status,
        version=opp.version,
        rollover_state=opp.rollover_state,
        has_new_evidence=opp.has_new_evidence,
        last_dispositioned_at=opp.last_dispositioned_at,
        last_dispositioned_by=(
            opp.last_dispositioned_by_user.full_name if opp.last_dispositioned_by_user else None
        ),
        sources=sources,
    )
