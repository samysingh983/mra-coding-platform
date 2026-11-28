"""Admin work stream: user access control, provider-to-coder mapping and the PHI access log."""

import pytest
from sqlalchemy import select

from app.deps import provider_scope_filter, visible_provider_ids
from app.models import AccessLog, Opportunity, Role, User
from conftest import auth_headers

ADMIN_ENDPOINTS = [
    ("get", "/api/admin/users", None),
    ("post", "/api/admin/users", {"email": "x@test.local", "full_name": "X", "role": "coder", "password": "Passw0rd!"}),
    ("patch", "/api/admin/users/1", {"is_active": False}),
    ("put", "/api/admin/users/1/providers", {"provider_ids": []}),
    ("get", "/api/admin/providers", None),
    ("get", "/api/admin/access-log", None),
    ("get", "/api/admin/access-log/actions", None),
]


@pytest.mark.parametrize(("method", "path", "body"), ADMIN_ENDPOINTS)
def test_coder_is_forbidden_from_every_admin_endpoint(client, factory, method, path, body):
    """Only admins manage users, provider mapping and the access log."""
    coder = factory.user(Role.CODER)
    kwargs = {"json": body} if body is not None else {}

    res = client.request(method.upper(), path, headers=auth_headers(coder), **kwargs)

    assert res.status_code == 403


def test_admin_creates_coder_who_can_log_in_and_sees_assigned_providers(client, factory, admin_user):
    """A new coder works immediately with exactly the providers the admin assigned; hashes never leak."""
    garcia = factory.provider("Dr. Garcia", "Palm Medical Group")
    factory.provider("Dr. Lee", "Sunshine Health")

    res = client.post(
        "/api/admin/users",
        headers=auth_headers(admin_user),
        json={
            "email": "  New.Coder@Test.local",
            "full_name": "New Coder",
            "role": "coder",
            "password": "Temp1234!",
            "provider_ids": [garcia.id],
        },
    )
    assert res.status_code == 201
    assert res.json()["email"] == "new.coder@test.local"
    listing = client.get("/api/admin/users", headers=auth_headers(admin_user))
    for response in (res, listing):
        assert "password" not in response.text and "$2b$" not in response.text

    login = client.post("/api/auth/login", json={"email": "new.coder@test.local", "password": "Temp1234!"})
    assert login.status_code == 200
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {login.json()['access_token']}"})
    assert [p["name"] for p in me.json()["providers"]] == ["Dr. Garcia"]

    duplicate = client.post(
        "/api/admin/users",
        headers=auth_headers(admin_user),
        json={"email": "new.coder@test.local", "full_name": "Again", "role": "coder", "password": "Temp1234!"},
    )
    assert duplicate.status_code == 409


def test_remapping_providers_changes_coder_scope_on_next_request(client, factory, db, admin_user):
    """Provider scoping reads the mapping per request, so reassignment needs no re-login."""
    garcia = factory.provider("Dr. Garcia", "Palm Medical Group")
    lee = factory.provider("Dr. Lee", "Sunshine Health")
    payer, batch = factory.payer(), factory.batch(admin_user)
    garcia_opp = factory.opportunity(factory.member("MEM001"), garcia, payer, batch)
    lee_opp = factory.opportunity(factory.member("MEM002"), lee, payer, batch, policy_number="W000000002")
    coder = factory.user(Role.CODER, providers=[garcia])

    def visible_opportunity_ids() -> set[int]:
        db.expire_all()  # read fresh state, as a new request would
        user = db.get(User, coder.id)
        return set(db.scalars(select(Opportunity.id).where(provider_scope_filter(db, user, Opportunity.provider_id))))

    assert visible_opportunity_ids() == {garcia_opp.id}

    res = client.put(
        f"/api/admin/users/{coder.id}/providers", headers=auth_headers(admin_user), json={"provider_ids": [lee.id]}
    )
    assert res.status_code == 200
    assert visible_opportunity_ids() == {lee_opp.id}
    assert visible_provider_ids(db, db.get(User, coder.id)) == [lee.id]

    unknown = client.put(
        f"/api/admin/users/{coder.id}/providers", headers=auth_headers(admin_user), json={"provider_ids": [9999]}
    )
    assert unknown.status_code == 422
    assert visible_opportunity_ids() == {lee_opp.id}  # rejected request changed nothing


def test_deactivated_user_is_locked_out_immediately(client, factory, admin_user):
    """Deactivation blocks both new logins and the token the user already holds."""
    coder = factory.user(Role.CODER, email="leaver@test.local", password="Passw0rd!")
    token_headers = auth_headers(coder)
    assert client.get("/api/auth/me", headers=token_headers).status_code == 200

    res = client.patch(f"/api/admin/users/{coder.id}", headers=auth_headers(admin_user), json={"is_active": False})

    assert res.status_code == 200 and res.json()["is_active"] is False
    assert client.get("/api/auth/me", headers=token_headers).status_code == 401
    login = client.post("/api/auth/login", json={"email": "leaver@test.local", "password": "Passw0rd!"})
    assert login.status_code == 401


def test_admin_cannot_lock_themself_out(client, admin_user):
    """An admin can neither deactivate nor demote their own account (prevents losing all admin access)."""
    headers = auth_headers(admin_user)

    deactivate = client.patch(f"/api/admin/users/{admin_user.id}", headers=headers, json={"is_active": False})
    demote = client.patch(f"/api/admin/users/{admin_user.id}", headers=headers, json={"role": "coder"})

    assert deactivate.status_code == demote.status_code == 400
    assert "own account" in deactivate.json()["detail"]
    assert client.get("/api/admin/users", headers=headers).status_code == 200  # still an active admin


def test_admin_actions_are_recorded_in_access_log(client, factory, db, admin_user):
    """Every admin mutation is audited with who/what, but never the password itself."""
    garcia = factory.provider()
    headers = auth_headers(admin_user)
    created = client.post(
        "/api/admin/users",
        headers=headers,
        json={"email": "c@test.local", "full_name": "C", "role": "coder", "password": "Secret999!"},
    ).json()
    client.put(f"/api/admin/users/{created['id']}/providers", headers=headers, json={"provider_ids": [garcia.id]})
    client.patch(f"/api/admin/users/{created['id']}", headers=headers, json={"password": "NewSecret999!"})

    page = client.get("/api/admin/access-log", headers=headers, params={"user_id": admin_user.id, "limit": 2})

    assert page.status_code == 200
    body = page.json()
    assert [e["action"] for e in body["items"]] == ["admin_update_user", "admin_set_user_providers"]  # newest first
    assert body["items"][0]["details"] == {"password_reset": True}
    assert body["items"][0]["user_email"] == "admin@test.local"
    older = client.get(
        "/api/admin/access-log", headers=headers, params={"user_id": admin_user.id, "cursor": body["next_cursor"]}
    ).json()
    assert [e["action"] for e in older["items"]] == ["admin_create_user"]
    assert older["next_cursor"] is None

    actions = client.get("/api/admin/access-log/actions", headers=headers).json()
    assert "admin_view_access_log" in actions  # reading the log is itself audited

    all_details = " ".join(str(row.details) for row in db.scalars(select(AccessLog)))
    assert "Secret999" not in all_details
