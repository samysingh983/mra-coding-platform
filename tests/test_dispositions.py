"""Disposition workflow (C3) + audit trail (NF2): status changes are scoped, validated, versioned and logged."""

import pytest
from sqlalchemy import func, select

from app.models import DispositionEvent, Opportunity, Role
from conftest import auth_headers

NOTE = "Documented in DOS 03/12 progress note; MEAT criteria met."


@pytest.fixture()
def world(factory):
    """One opportunity under Dr. Garcia, a coder mapped to Garcia, and an unrelated coder."""
    garcia = factory.provider()
    other = factory.provider("Dr. Lee", "Sunrise Clinic")
    admin = factory.user(Role.ADMIN, email="admin@test.local")
    coder = factory.user(Role.CODER, email="coder@test.local", providers=[garcia])
    outsider = factory.user(Role.CODER, email="outsider@test.local", providers=[other])
    opp = factory.opportunity(factory.member(), garcia, factory.payer(), factory.batch(admin))
    return {"opp": opp, "coder": coder, "outsider": outsider, "admin": admin}


def _post(client, opp_id, user, status="confirmed", note=NOTE, expected_version=1):
    return client.post(
        f"/api/opportunities/{opp_id}/disposition",
        json={"status": status, "note": note, "expected_version": expected_version},
        headers=auth_headers(user),
    )


def _event_count(db) -> int:
    return db.scalar(select(func.count()).select_from(DispositionEvent))


def test_disposition_updates_opportunity_and_writes_audit_event(client, db, world):
    """A disposition sets the current status/version/who/when and appends an event with the previous value."""
    opp, coder = world["opp"], world["coder"]

    res = _post(client, opp.id, coder, note=f"  {NOTE}  ")

    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "confirmed"
    assert body["version"] == 2
    assert body["last_dispositioned_by"] == "coder"
    assert body["last_dispositioned_at"] is not None
    event = db.scalars(select(DispositionEvent)).one()
    assert (event.previous_status, event.new_status) == ("open", "confirmed")
    assert event.user_id == coder.id
    assert event.note == NOTE  # trimmed
    assert event.created_at is not None


def test_history_lists_every_change_newest_first_with_previous_values(client, world):
    """Each change records the correct previous status; history returns all of them, newest first."""
    opp, coder = world["opp"], world["coder"]
    assert _post(client, opp.id, coder, "pending_chart", "Requested chart from provider office on 3/1").status_code == 200
    assert _post(client, opp.id, coder, "confirmed", NOTE, expected_version=2).status_code == 200
    # Same status again with a new note = re-affirmation, still recorded.
    assert _post(client, opp.id, coder, "confirmed", "Re-reviewed after audit; still supported.", 3).status_code == 200

    res = client.get(f"/api/opportunities/{opp.id}/history", headers=auth_headers(coder))

    assert res.status_code == 200
    transitions = [(e["previous_status"], e["new_status"]) for e in res.json()]
    assert transitions == [("confirmed", "confirmed"), ("pending_chart", "confirmed"), ("open", "pending_chart")]
    assert all(e["user_email"] == "coder@test.local" for e in res.json())
    # Admins can read the trail (read-only role).
    assert len(client.get(f"/api/opportunities/{opp.id}/history", headers=auth_headers(world["admin"])).json()) == 3


@pytest.mark.parametrize("payload", [
    {"status": "confirmed", "expected_version": 1},  # note missing
    {"status": "confirmed", "note": "   ok    ", "expected_version": 1},  # too short once trimmed
    {"status": "open", "note": NOTE, "expected_version": 1},  # coders cannot reset to "open"
])
def test_invalid_requests_rejected_and_nothing_written(client, db, world, payload):
    """A justification note is mandatory and only coder-settable statuses are accepted."""
    opp = world["opp"]

    res = client.post(f"/api/opportunities/{opp.id}/disposition", json=payload, headers=auth_headers(world["coder"]))

    assert res.status_code == 422
    assert _event_count(db) == 0
    db.refresh(opp)
    assert (opp.status, opp.version) == ("open", 1)


def test_stale_version_returns_409_with_latest_state_and_writes_nothing(client, db, world, factory):
    """Optimistic locking: a save based on an old version must not overwrite a colleague's disposition."""
    opp, coder = world["opp"], world["coder"]
    garcia = db.get(Opportunity, opp.id).provider
    colleague = factory.user(Role.CODER, email="colleague@test.local", providers=[garcia])
    assert _post(client, opp.id, colleague, "denied", "No supporting documentation in chart for E11.9").status_code == 200

    res = _post(client, opp.id, coder, "confirmed", NOTE, expected_version=1)

    assert res.status_code == 409
    detail = res.json()["detail"]
    assert "colleague" in detail["message"]
    assert detail["current"]["status"] == "denied"
    assert detail["current"]["version"] == 2
    assert _event_count(db) == 1  # only the colleague's event
    db.refresh(opp)
    assert opp.status == "denied"


def test_role_and_provider_scope_enforced(client, db, world):
    """Admins cannot set dispositions (403); coders outside the provider scope get 404 for POST and history."""
    opp = world["opp"]

    assert _post(client, opp.id, world["admin"]).status_code == 403
    assert _post(client, opp.id, world["outsider"]).status_code == 404
    assert client.get(f"/api/opportunities/{opp.id}/history", headers=auth_headers(world["outsider"])).status_code == 404
    assert _event_count(db) == 0


def test_new_disposition_clears_new_evidence_flag(client, db, world):
    """Re-dispositioning after new evidence arrived marks the evidence as reviewed."""
    opp = world["opp"]
    opp.has_new_evidence = True
    db.commit()

    res = _post(client, opp.id, world["coder"])

    assert res.status_code == 200
    assert res.json()["has_new_evidence"] is False
