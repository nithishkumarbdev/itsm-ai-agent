"""Running a tool over HTTP: POST /tickets/{id}/tools/{name}.

The caller's identity comes from the SESSION. A client cannot choose the actor or claim a role, a refusal or a failure is never
a 200, and every call leaves exactly one audit event naming the person. (The tools themselves are tested in test_tools.py;
the processing workflow does not run tools, only a signed-in person does.)"""

import pytest

from app.security import users

PASSWORD = "correct horse battery staple"
GOOD_ARGUMENTS = {"add_ticket_note": {"note": "Called the user back."}, "get_ticket": {}}


def _create(client, title="VPN keeps disconnecting", description="My VPN connects but disconnects every few minutes."):
    response = client.post("/tickets", json={"source": "web", "requester": "person@example.com", "title": title, "description": description})
    assert response.status_code == 201, response.text
    return response.json()


def _tool(client, ticket_id, name, body=None, headers=None):
    return client.post(f"/tickets/{ticket_id}/tools/{name}", json={} if body is None else body, headers=headers)


def _tool_events(client, ticket_id):
    return [e for e in client.get(f"/tickets/{ticket_id}/events").json() if e["event_type"].startswith("tool_")]


# ------------------------------------------------------------------ a signed-in person runs a tool
def test_a_read_only_tool_returns_its_data_and_is_audited(client):
    ticket = _create(client)

    response = _tool(client, ticket["id"], "get_ticket")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok" and body["tool"] == "get_ticket" and body["data"]["id"] == ticket["id"]
    assert [e["event_type"] for e in _tool_events(client, ticket["id"])] == ["tool_executed"]


def test_the_audit_names_the_signed_in_person_and_the_operator_role(client):
    ticket = _create(client)

    assert _tool(client, ticket["id"], "add_ticket_note", {"note": "Called the user back."}).status_code == 200

    (event,) = [e for e in _tool_events(client, ticket["id"]) if e["event_type"] == "tool_executed"]
    assert event["details"]["user"] == "test-admin" and event["details"]["actor"] == "operator"


def test_an_operator_tool_changes_the_ticket_when_a_signed_in_person_runs_it(client):
    ticket = _create(client)
    assert client.post(f"/tickets/{ticket['id']}/process").status_code == 200

    response = _tool(client, ticket["id"], "assign_ticket", {"team": "Hardware / IT Support"})

    assert response.status_code == 200 and response.json()["data"]["changed"] is True
    assert client.get(f"/tickets/{ticket['id']}").json()["assigned_team"] == "Hardware / IT Support"


# ------------------------------------------------------------------ a client cannot pick who it is
@pytest.mark.parametrize("smuggled", [{"actor": "agent"}, {"actor": "operator"}, {"role": "admin"}, {"user": "someone-else"}, {"is_admin": True}])
def test_an_actor_or_role_in_the_request_body_is_rejected_not_obeyed(client, smuggled):
    ticket = _create(client)

    response = _tool(client, ticket["id"], "add_ticket_note", {"note": "x", **smuggled})

    assert response.status_code == 422 and response.json()["reason"] == "invalid_arguments"
    assert all(e["event_type"] != "tool_executed" for e in _tool_events(client, ticket["id"]))  # nothing ran
    (denied,) = _tool_events(client, ticket["id"])
    assert denied["event_type"] == "tool_denied" and denied["details"]["actor"] == "operator" and denied["details"]["user"] == "test-admin"


def test_the_arguments_must_be_a_json_object(client):
    ticket = _create(client)

    assert client.post(f"/tickets/{ticket['id']}/tools/get_ticket", json=["not", "an", "object"]).status_code == 422


# ------------------------------------------------------------------ refusals and failures are never a 200
def test_an_unknown_tool_is_refused_and_audited(client):
    ticket = _create(client)

    for name in ("execute_sql", "run_shell", "delete_ticket", "GET_TICKET"):  # not on the allow-list (names are exact)
        response = _tool(client, ticket["id"], name)
        assert response.status_code == 404 and response.json()["status"] == "denied" and response.json()["reason"] == "unknown_tool"

    assert len(_tool_events(client, ticket["id"])) == 4  # one audit event per attempt


def test_an_unknown_ticket_is_a_404(client):
    response = _tool(client, "00000000-0000-0000-0000-000000000000", "get_ticket")

    assert response.status_code == 404 and response.json()["status"] == "ticket_not_found"


def test_a_policy_refusal_is_a_409_with_a_reason_and_changes_nothing(client, llm, indexed_kb):
    llm.returns(category="security")
    ticket = _create(client, "Phishing email", "I clicked a link in a suspicious email.")
    assert client.post(f"/tickets/{ticket['id']}/process").status_code == 200

    response = _tool(client, ticket["id"], "assign_ticket", {"team": "Hardware / IT Support"})

    assert response.status_code == 409
    assert response.json() == {"status": "denied", "tool": "assign_ticket", "reason": "security_tickets_stay_with_security", "data": None}
    assert client.get(f"/tickets/{ticket['id']}").json()["assigned_team"] == "Security"
    assert [e["event_type"] for e in _tool_events(client, ticket["id"])] == ["tool_denied"]


def test_a_tool_error_is_reported_as_an_error_never_as_success(client, monkeypatch):
    ticket = _create(client)

    def broken(ctx, args):
        raise RuntimeError("secret internal detail")

    import dataclasses

    from app.tools.definitions import TOOLS
    monkeypatch.setitem(TOOLS, "get_ticket", dataclasses.replace(TOOLS["get_ticket"], handler=broken))

    response = _tool(client, ticket["id"], "get_ticket")

    assert response.status_code == 500 and response.json()["status"] == "failed" and response.json()["reason"] == "tool_error"
    assert "secret internal detail" not in response.text
    assert [e["event_type"] for e in _tool_events(client, ticket["id"])] == ["tool_failed"]


# ------------------------------------------------------------------ through the REAL authentication
@pytest.fixture()
def operator(db):
    users.create_user(db, "olga", PASSWORD, "operator")
    db.commit()


def test_an_anonymous_caller_cannot_run_a_tool(raw_client):
    assert raw_client.post("/tickets/00000000-0000-0000-0000-000000000000/tools/get_ticket", json={}).status_code == 401


def test_a_signed_in_operator_needs_the_csrf_token_and_is_named_in_the_audit(raw_client, operator):
    login = raw_client.post("/auth/login", json={"username": "olga", "password": PASSWORD})
    headers = {"X-CSRF-Token": login.json()["csrf_token"]}
    ticket = raw_client.post("/tickets", json={"source": "web", "requester": "p@example.com", "title": "VPN down", "description": "It is down."}, headers=headers).json()

    assert _tool(raw_client, ticket["id"], "add_ticket_note", {"note": "hello"}).status_code == 403  # no CSRF token
    assert _tool(raw_client, ticket["id"], "add_ticket_note", {"note": "hello"}, headers=headers).status_code == 200

    (event,) = [e for e in _tool_events(raw_client, ticket["id"]) if e["event_type"] == "tool_executed"]
    assert event["details"]["user"] == "olga" and event["details"]["actor"] == "operator"
