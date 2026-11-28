"""Foundation auth tests: login works, bad credentials and deactivated users are rejected."""

from app.models import Role
from conftest import auth_headers


def test_login_returns_token_and_profile(client, factory):
    garcia = factory.provider()
    factory.user(Role.CODER, email="coder@test.local", providers=[garcia], password="Secret123!")

    res = client.post("/api/auth/login", json={"email": "Coder@Test.local ", "password": "Secret123!"})

    assert res.status_code == 200
    body = res.json()
    assert body["access_token"]
    assert body["user"]["role"] == "coder"
    assert [p["name"] for p in body["user"]["providers"]] == ["Dr. Garcia"]


def test_wrong_password_and_inactive_user_rejected_with_same_message(client, factory):
    factory.user(Role.CODER, email="a@test.local", password="Right123!")
    factory.user(Role.CODER, email="b@test.local", password="Right123!", active=False)

    wrong = client.post("/api/auth/login", json={"email": "a@test.local", "password": "nope"})
    inactive = client.post("/api/auth/login", json={"email": "b@test.local", "password": "Right123!"})

    assert wrong.status_code == inactive.status_code == 401
    assert wrong.json() == inactive.json()  # don't reveal which accounts exist / are disabled


def test_deactivated_user_token_stops_working_immediately(client, factory, db):
    user = factory.user(Role.CODER)
    headers = auth_headers(user)
    assert client.get("/api/auth/me", headers=headers).status_code == 200

    user.is_active = False
    db.commit()

    assert client.get("/api/auth/me", headers=headers).status_code == 401
