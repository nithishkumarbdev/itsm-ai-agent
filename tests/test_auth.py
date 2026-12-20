"""Sign-in, sessions, CSRF and roles, through the REAL authentication (`raw_client`: nobody is signed in
until a test logs in). Needs PostgreSQL like the rest of the suite.

The shared `client` fixture is signed in as an administrator on purpose, so the other test files are
about tickets and the pipeline, not about authentication."""

from datetime import timedelta

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.core.config import settings
from app.models import Ticket
from app.models.ticket import utcnow
from app.models.user import User, UserSession
from app.security import users

PASSWORD = "correct horse battery staple"
TICKET = {"source": "web", "requester": "user@example.com", "title": "VPN keeps disconnecting", "description": "It disconnects every few minutes."}
DOCUMENT = {"title": "Reconnect the VPN", "category": "vpn", "content": "# Reconnect\n\nOpen the VPN client, choose the company profile and sign in again."}


@pytest.fixture()
def accounts(db):
    """One administrator and one operator (and an inactive account), created the way the CLI does."""
    users.create_user(db, "ada", PASSWORD, "admin")
    users.create_user(db, "olga", PASSWORD, "operator")
    users.create_user(db, "gone", PASSWORD, "operator")
    users.set_active(db, "gone", False)
    db.commit()


def login(client, username, password=PASSWORD):
    return client.post("/auth/login", json={"username": username, "password": password})


def sign_in(client, username):
    """Log in and return the headers a state-changing request needs."""
    response = login(client, username)
    assert response.status_code == 200, response.text
    return {"X-CSRF-Token": response.json()["csrf_token"]}


# ------------------------------------------------------------------ nobody signed in
PROTECTED = [
    ("GET", "/tickets"), ("GET", "/tickets/stats"), ("GET", "/tickets/00000000-0000-0000-0000-000000000000"),
    ("GET", "/tickets/00000000-0000-0000-0000-000000000000/events"), ("POST", "/tickets"),
    ("POST", "/tickets/00000000-0000-0000-0000-000000000000/process"),
    ("POST", "/tickets/00000000-0000-0000-0000-000000000000/status"),
    ("GET", "/knowledge"), ("POST", "/knowledge"), ("POST", "/knowledge/search"),
    ("GET", "/evaluation/latest"), ("GET", "/auth/me"), ("POST", "/auth/logout"),
]


@pytest.mark.parametrize("method,path", PROTECTED)
def test_every_protected_endpoint_refuses_an_anonymous_request(raw_client, method, path):
    response = raw_client.request(method, path, json={} if method == "POST" else None)

    assert response.status_code == 401, f"{method} {path} answered {response.status_code} without a session"


def test_the_health_check_and_login_stay_public(raw_client, accounts):
    assert raw_client.get("/health").status_code == 200
    assert login(raw_client, "ada").status_code == 200


# ------------------------------------------------------------------ logging in
@pytest.mark.parametrize("username,password", [("ada", "wrong password!"), ("nobody", PASSWORD), ("gone", PASSWORD), ("", "x")])
def test_every_kind_of_failed_login_looks_the_same(raw_client, accounts, username, password):
    response = login(raw_client, username, password)

    assert response.status_code in (401, 422)
    if response.status_code == 401:
        assert response.json() == {"detail": "Invalid username or password."}  # no hint which part was wrong
    assert "set-cookie" not in response.headers


def test_a_successful_login_sets_a_hardened_cookie_and_leaks_no_secret(raw_client, accounts):
    response = login(raw_client, "Ada")  # the username is case-insensitive

    assert response.status_code == 200
    body = response.json()
    assert body["username"] == "ada" and body["role"] == "admin" and len(body["csrf_token"]) >= 40
    assert PASSWORD not in response.text and "password_hash" not in response.text and "scrypt" not in response.text
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "path=/" in cookie and "itsm_session=" in cookie
    assert "max-age=28800" in cookie  # 8 hours by default


def test_the_cookie_is_marked_secure_when_the_dashboard_is_served_over_https(raw_client, accounts, monkeypatch):
    monkeypatch.setattr(settings, "session_cookie_secure", True)

    assert "secure" in login(raw_client, "ada").headers["set-cookie"].lower().split("; ")


def test_only_hashes_are_stored_never_the_password_or_the_session_token(raw_client, accounts, db):
    response = login(raw_client, "ada")
    token = response.cookies["itsm_session"]

    user = db.scalar(select(User).where(User.username == "ada"))
    session = db.scalar(select(UserSession))
    assert user.password_hash.startswith("scrypt$") and PASSWORD not in user.password_hash
    assert token != session.token_hash and token not in session.token_hash and len(session.token_hash) == 64


def test_repeated_failures_lock_the_account_even_against_the_right_password(raw_client, accounts, db):
    for _ in range(5):
        assert login(raw_client, "ada", "wrong password!").status_code == 401

    assert login(raw_client, "ada").status_code == 401  # locked: the correct password no longer works
    user = db.scalar(select(User).where(User.username == "ada"))
    user.locked_until = utcnow() - timedelta(seconds=1)  # the lock runs out
    db.commit()
    assert login(raw_client, "ada").status_code == 200


# ------------------------------------------------------------------ using the session
def test_a_signed_in_user_can_read_and_me_reports_who_they_are(raw_client, accounts):
    headers = sign_in(raw_client, "olga")

    me = raw_client.get("/auth/me")
    assert me.status_code == 200 and me.json() == {"username": "olga", "role": "operator", "csrf_token": headers["X-CSRF-Token"]}
    assert raw_client.get("/tickets").status_code == 200


def test_state_changing_requests_need_the_csrf_token(raw_client, accounts):
    headers = sign_in(raw_client, "olga")

    assert raw_client.post("/tickets", json=TICKET).status_code == 403  # cookie alone is not enough
    assert raw_client.post("/tickets", json=TICKET, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    assert raw_client.post("/tickets", json=TICKET, headers=headers).status_code == 201
    assert raw_client.get("/tickets").status_code == 200  # reads need no token


def test_a_forged_request_creates_nothing(raw_client, accounts, db):
    sign_in(raw_client, "olga")  # the browser has the cookie...

    raw_client.post("/tickets", json=TICKET)  # ...but a forged cross-site request has no token

    assert db.scalar(select(Ticket)) is None


def test_logout_ends_the_session_even_if_the_cookie_was_copied(raw_client, accounts):
    headers = sign_in(raw_client, "olga")
    copied = raw_client.cookies.get("itsm_session")

    assert raw_client.post("/auth/logout").status_code == 403  # logout is state-changing: it needs the token too
    assert raw_client.post("/auth/logout", headers=headers).status_code == 204

    raw_client.cookies.clear()
    raw_client.cookies.set("itsm_session", copied)
    assert raw_client.get("/auth/me").status_code == 401


def test_an_expired_session_stops_working(raw_client, accounts, db):
    sign_in(raw_client, "olga")
    session = db.scalar(select(UserSession))
    session.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()

    assert raw_client.get("/tickets").status_code == 401


def test_deactivating_a_user_ends_their_existing_session_at_once(raw_client, accounts, db):
    sign_in(raw_client, "olga")
    users.set_active(db, "olga", False)
    db.commit()

    assert raw_client.get("/tickets").status_code == 401


def test_changing_a_password_ends_every_login_of_that_user(raw_client, accounts, db):
    sign_in(raw_client, "olga")
    users.set_password(db, "olga", "a brand new passphrase")
    db.commit()

    assert raw_client.get("/tickets").status_code == 401
    assert login(raw_client, "olga").status_code == 401 and login(raw_client, "olga", "a brand new passphrase").status_code == 200


def test_a_made_up_or_tampered_cookie_is_refused(raw_client, accounts):
    sign_in(raw_client, "olga")
    raw_client.cookies.clear()
    raw_client.cookies.set("itsm_session", "x" * 43)  # well-formed, but not a token we issued

    assert raw_client.get("/tickets").status_code == 401


# ------------------------------------------------------------------ roles
def test_an_operator_works_tickets_but_cannot_manage_the_knowledge_base(raw_client, accounts):
    headers = sign_in(raw_client, "olga")

    created = raw_client.post("/tickets", json=TICKET, headers=headers)
    assert created.status_code == 201
    assert raw_client.post(f"/tickets/{created.json()['id']}/process", headers=headers).status_code == 200
    assert raw_client.get("/knowledge").status_code == 200  # may read
    assert raw_client.post("/knowledge/search", json={"query": "vpn"}, headers=headers).status_code == 200  # a read, though POST
    assert raw_client.post("/knowledge", json=DOCUMENT, headers=headers).status_code == 403
    fake_id = "00000000-0000-0000-0000-000000000000"
    assert raw_client.patch(f"/knowledge/{fake_id}", json={"is_active": False}, headers=headers).status_code == 403
    assert raw_client.post(f"/knowledge/{fake_id}/index", headers=headers).status_code == 403


def test_an_administrator_can_manage_the_knowledge_base(raw_client, accounts):
    headers = sign_in(raw_client, "ada")

    assert raw_client.post("/knowledge", json=DOCUMENT, headers=headers).status_code == 201


# ------------------------------------------------------------------ the integration key is a separate credential
def test_the_integration_key_does_not_open_the_dashboard_api(raw_client, monkeypatch):
    monkeypatch.setattr(settings, "integration_api_key", SecretStr("key-for-n8n-only"))
    headers = {"X-Integration-Key": "key-for-n8n-only"}

    assert raw_client.get("/tickets", headers=headers).status_code == 401
    assert raw_client.post("/tickets", json=TICKET, headers=headers).status_code == 401
    assert raw_client.post("/knowledge", json=DOCUMENT, headers=headers).status_code == 401


def test_a_user_session_does_not_open_the_integration_endpoints(raw_client, accounts, monkeypatch):
    monkeypatch.setattr(settings, "integration_api_key", SecretStr("key-for-n8n-only"))
    headers = sign_in(raw_client, "ada")
    body = {"event_id": "e1", "source": "web", "requester": "u@example.com", "title": "t", "description": "d"}

    assert raw_client.post("/integrations/tickets", json=body, headers=headers).status_code == 401


def test_the_integration_key_still_creates_tickets_for_n8n(raw_client, monkeypatch):
    monkeypatch.setattr(settings, "integration_api_key", SecretStr("key-for-n8n-only"))
    body = {"event_id": "e1", "source": "web", "requester": "u@example.com", "title": "VPN down", "description": "It is down."}

    assert raw_client.post("/integrations/tickets", json=body, headers={"X-Integration-Key": "key-for-n8n-only"}).status_code == 201


# ------------------------------------------------------------------ browser access
def test_only_the_dashboard_origin_may_use_credentials(raw_client):
    allowed = raw_client.options("/tickets", headers={
        "Origin": settings.frontend_origin, "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type,x-csrf-token"})
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-credentials"] == "true"
    assert "x-csrf-token" in allowed.headers["access-control-allow-headers"].lower()
    assert allowed.headers["access-control-allow-origin"] == settings.frontend_origin

    other = raw_client.options("/tickets", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in other.headers
