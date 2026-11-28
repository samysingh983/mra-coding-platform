"""Work queue (C2): member grouping, counts, filters, keyset pagination and provider scoping."""

import pytest

from app.models import Role
from app.services import queue as queue_service
from conftest import auth_headers


@pytest.fixture()
def world(factory):
    """Two providers, two payers, an admin and a coder mapped to Dr. Garcia only."""
    garcia = factory.provider("Dr. Garcia", "Palm Medical Group")
    patel = factory.provider("Dr. Patel", "Sunshine Health Center")
    aetna, devoted = factory.payer("Aetna"), factory.payer("Devoted")
    admin = factory.user(Role.ADMIN, email="admin@test.local")
    coder = factory.user(Role.CODER, email="coder@test.local", providers=[garcia])
    batch = factory.batch(admin)
    return {
        "garcia": garcia, "patel": patel, "aetna": aetna, "devoted": devoted,
        "admin": admin, "coder": coder, "batch": batch,
    }


def _opp(factory, w, member_id, provider="garcia", payer="aetna", **kwargs):
    member = factory.member(member_id, name=f"Name {member_id}")
    return factory.opportunity(
        member, w[provider], w[payer], w["batch"], policy_number=f"P-{member_id}-{payer}", **kwargs
    )


def _members(client, user, **params) -> dict:
    res = client.get("/api/queue/members", params=params, headers=auth_headers(user))
    assert res.status_code == 200, res.text
    return res.json()


def _ids(page: dict) -> list[str]:
    return [item["member_id"] for item in page["items"]]


def test_keyset_pagination_returns_every_member_once_in_order(client, factory, world, monkeypatch):
    """Walking the queue page by page never skips or repeats a member; large totals are reported as capped."""
    expected = [f"MEM{i:03d}" for i in range(1, 24)]
    for i, member_id in enumerate(expected):
        for icd in ["E119", "I509", "N1830"][: 1 + i % 3]:  # 1-3 opportunities per member
            _opp(factory, world, member_id, icd_10=icd)

    seen, cursor, pages = [], None, 0
    while True:
        page = _members(client, world["admin"], limit=5, **({"cursor": cursor} if cursor else {}))
        assert page["total_members"] == len(expected)
        assert page["total_is_capped"] is False
        seen += _ids(page)
        pages += 1
        cursor = page["next_cursor"]
        if cursor is None:
            break

    assert seen == expected
    assert pages == 5  # 23 members / 5 per page; no trailing empty page
    assert client.get("/api/queue/members", params={"cursor": "%%%"},
                      headers=auth_headers(world["admin"])).status_code == 400

    monkeypatch.setattr(queue_service, "TOTAL_MEMBERS_CAP", 10)
    capped = _members(client, world["admin"], limit=5)
    assert (capped["total_members"], capped["total_is_capped"]) == (10, True)


def test_open_count_counts_open_statuses_and_excludes_non_hcc_by_default(client, factory, world):
    """Pending Chart / Referred still count as open work; Confirmed/Denied and Non-HCC don't (unless asked)."""
    for icd, status in [("E119", "open"), ("I509", "pending_chart"), ("N1830", "referred_to_provider"),
                        ("J449", "confirmed"), ("F321", "denied")]:
        _opp(factory, world, "MEM001", icd_10=icd, status=status)
    _opp(factory, world, "MEM001", icd_10="E785", hcc_code=None)  # open Non-HCC

    default = _members(client, world["admin"])["items"][0]
    everything = _members(client, world["admin"], status="all", include_non_hcc=True)["items"][0]

    assert (default["open_count"], default["total_count"]) == (3, 3)
    assert (everything["open_count"], everything["total_count"]) == (4, 6)


def test_filters_narrow_by_provider_payer_initiative_and_status(client, factory, world):
    """Each filter keeps only members with at least one opportunity matching it."""
    _opp(factory, world, "MEM001", provider="garcia", payer="aetna", initiative="HCC Recapture")
    _opp(factory, world, "MEM002", provider="patel", payer="devoted", initiative="HCC Gap")
    _opp(factory, world, "MEM003", provider="patel", payer="aetna", initiative="Audit", status="pending_chart")
    _opp(factory, world, "MEM004", provider="garcia", payer="devoted", status="confirmed")
    admin = world["admin"]

    assert _ids(_members(client, admin, provider_id=world["patel"].id)) == ["MEM002", "MEM003"]
    assert _ids(_members(client, admin, payer_id=world["devoted"].id)) == ["MEM002"]
    assert _ids(_members(client, admin, payer_id=world["aetna"].id, initiative="Audit")) == ["MEM003"]
    assert _ids(_members(client, admin, status="pending_chart")) == ["MEM003"]
    assert _ids(_members(client, admin, status="confirmed")) == ["MEM004"]
    assert _ids(_members(client, admin, status="all")) == ["MEM001", "MEM002", "MEM003", "MEM004"]
    assert _ids(_members(client, admin, search="name mem00")) == ["MEM001", "MEM002", "MEM003"]


def test_coder_sees_only_their_providers_members_and_gets_404_elsewhere(client, factory, world):
    """Provider scoping: a coder never sees another provider's member, in the list or the drill-down."""
    _opp(factory, world, "MEM001", provider="garcia")
    _opp(factory, world, "MEM002", provider="patel")
    # Shared member: the coder sees only Dr. Garcia's opportunity for them.
    _opp(factory, world, "MEM003", provider="garcia", icd_10="E119")
    _opp(factory, world, "MEM003", provider="patel", icd_10="I509")
    coder = world["coder"]

    page = _members(client, coder)
    assert _ids(page) == ["MEM001", "MEM003"]
    assert page["total_members"] == 2
    assert page["items"][1]["open_count"] == 1

    assert client.get("/api/queue/members/MEM002", headers=auth_headers(coder)).status_code == 404
    shared = client.get("/api/queue/members/MEM003", headers=auth_headers(coder)).json()
    assert [o["icd_10"] for o in shared["opportunities"]] == ["E119"]
    assert [p["name"] for p in client.get("/api/queue/filter-options",
                                          headers=auth_headers(coder)).json()["providers"]] == ["Dr. Garcia"]


def test_recaptured_hidden_from_queue_but_shown_in_detail(client, factory, world):
    """A recaptured prior-year opportunity is superseded work: not counted in the queue, still in the history."""
    _opp(factory, world, "MEM001", icd_10="E119", payment_year=2025)
    _opp(factory, world, "MEM001", icd_10="E119", payment_year=2024, rollover_state="recaptured")
    _opp(factory, world, "MEM002", icd_10="I509", payment_year=2024, rollover_state="recaptured")

    page = _members(client, world["admin"], status="all")
    assert _ids(page) == ["MEM001"]
    assert page["items"][0]["total_count"] == 1

    res = client.get("/api/queue/members/MEM001", headers=auth_headers(world["admin"]))
    assert res.status_code == 200
    assert [(o["payment_year"], o["rollover_state"]) for o in res.json()["opportunities"]] == [
        (2025, "current"), (2024, "recaptured")
    ]


def test_drop_off_only_shows_members_with_dropped_conditions(client, factory, world):
    """Drop-offs (revenue at risk) can be isolated with a filter and are flagged on the member row."""
    _opp(factory, world, "MEM001", icd_10="E119", payment_year=2025)
    _opp(factory, world, "MEM002", icd_10="I509", payment_year=2024, rollover_state="dropped")
    _opp(factory, world, "MEM002", icd_10="E119", payment_year=2025)

    page = _members(client, world["admin"], drop_off_only=True)

    assert _ids(page) == ["MEM002"]
    assert page["items"][0]["has_drop_off"] is True
    assert page["items"][0]["total_count"] == 1  # only the dropped opportunity matches the filter
