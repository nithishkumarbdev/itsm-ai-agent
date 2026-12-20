"""A completed processing run hands the ticket to a person: `awaiting_human`, never `processing`
(which would look like a stuck job) and never `resolved` (the AI only suggests)."""

from sqlalchemy import select

from app.models import AuditEvent


def _create(client, title="VPN keeps disconnecting", description="My VPN connects but disconnects every few minutes."):
    response = client.post("/tickets", json={"source": "web", "requester": "user@example.com", "title": title, "description": description})
    assert response.status_code == 201, response.text
    return response.json()


def _process(client, ticket_id):
    response = client.post(f"/tickets/{ticket_id}/process")
    assert response.status_code == 200, response.text
    return response.json()


def test_a_completed_run_is_handed_to_a_person_and_the_hand_over_is_audited(client, indexed_kb, db):
    ticket = _create(client)

    body = _process(client, ticket["id"])

    assert body["status"] == "awaiting_human"
    assert body["guardrail_status"] == "passed" and body["suggested_resolution"]  # a real suggestion exists...
    changes = [e for e in db.scalars(select(AuditEvent).where(AuditEvent.ticket_id == ticket["id"]).order_by(AuditEvent.id))
               if e.event_type == "status_changed"]
    assert [(e.details["from_status"], e.details["to_status"]) for e in changes] == [
        ("new", "processing"), ("processing", "awaiting_human"),
    ]  # ...and the only status moves are the two expected ones; nothing marks it resolved


def test_no_evidence_still_ends_with_a_person_not_in_processing(client, indexed_kb):
    body = _process(client, _create(client, "Vacation planning", "I need help planning a vacation.")["id"])

    assert body["status"] == "awaiting_human" and body["guardrail_status"] == "ungrounded"
    assert body["suggested_resolution"] is None  # no evidence: nothing was invented


def test_a_security_ticket_is_handed_over_and_flagged_for_review_never_resolved(client, indexed_kb, llm):
    llm.returns(category="security")

    body = _process(client, _create(client, "Phishing email", "I clicked a link in a suspicious email.")["id"])

    assert body["status"] == "awaiting_human"
    assert body["guardrail_status"] == "requires_human_review" and body["assigned_team"] == "Security"


def test_a_handed_over_ticket_can_be_processed_again(client, indexed_kb):
    ticket = _create(client)
    _process(client, ticket["id"])

    again = _process(client, ticket["id"])  # awaiting_human -> processing -> awaiting_human

    assert again["status"] == "awaiting_human"
    moves = [(e["details"]["from_status"], e["details"]["to_status"]) for e in client.get(f"/tickets/{ticket['id']}/events").json()
             if e["event_type"] == "status_changed"]
    assert moves == [("new", "processing"), ("processing", "awaiting_human"),
                     ("awaiting_human", "processing"), ("processing", "awaiting_human")]
