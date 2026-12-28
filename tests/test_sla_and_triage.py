from collections.abc import Generator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.db.session import get_db
from app.main import app
from app.models.enums import TicketPriority, TicketStatus, UserRole
from app.models.team import Team
from app.models.ticket import Ticket
from app.models.user import User
from app.services.ticket_sla import SLA_HOURS_BY_PRIORITY


@pytest.fixture
def client(db_session: Session) -> Generator[TestClient, None, None]:
    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


def _hdr(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id=user.id, role=user.role)}"}


def test_sla_deadline_set_on_create_and_recalculated_on_priority_change(
    client: TestClient,
    db_session: Session,
) -> None:
    pw = hash_password("Password123")
    customer = User(email="slacust@example.com", full_name="SLA Cust", password_hash=pw, role=UserRole.CUSTOMER)
    db_session.add(customer)
    db_session.commit()

    created = client.post(
        "/api/v1/tickets",
        json={
            "title": "Billing outage",
            "description": "Invoices failing across region.",
            "priority": "low",
        },
        headers=_hdr(customer),
    )
    assert created.status_code == 201
    t = created.json()
    assert t["due_at"] is not None
    assert t["is_overdue"] is False

    created_at = datetime.fromisoformat(t["created_at"])
    due_at = datetime.fromisoformat(t["due_at"])
    assert abs((due_at - created_at).total_seconds() - SLA_HOURS_BY_PRIORITY[TicketPriority.LOW] * 3600) < 5

    # Upgrade priority from low (72h) -> urgent (4h) -> due_at recalculates from created_at
    updated = client.patch(
        f"/api/v1/tickets/{t['id']}",
        json={"priority": "urgent", "expected_version": 1},
        headers=_hdr(customer),
    )
    assert updated.status_code == 200
    u = updated.json()
    new_due_at = datetime.fromisoformat(u["due_at"])
    assert abs((new_due_at - created_at).total_seconds() - SLA_HOURS_BY_PRIORITY[TicketPriority.URGENT] * 3600) < 5

    hist = client.get(f"/api/v1/tickets/{t['id']}/history", headers=_hdr(customer))
    assert hist.status_code == 200
    rows = hist.json()
    assert any(h["action"] == "sla_updated" and h["field_name"] == "due_at" for h in rows)
    assert all(h["changed_by"] == h["actor_id"] == customer.id for h in rows)


def test_overdue_filter_and_sort_by_due_at(
    client: TestClient,
    db_session: Session,
) -> None:
    team = Team(name="SLA Team")
    db_session.add(team)
    db_session.flush()

    pw = hash_password("Password123")
    cust = User(email="odcust@example.com", full_name="OD Cust", password_hash=pw, role=UserRole.CUSTOMER, team_id=team.id)
    mgr = User(email="odmgr@example.com", full_name="OD Mgr", password_hash=pw, role=UserRole.MANAGER, team_id=team.id)
    db_session.add_all([cust, mgr])
    db_session.flush()

    now = datetime.now(timezone.utc)
    overdue_open = Ticket(
        title="Overdue Open",
        description="Missed SLA",
        created_by_id=cust.id,
        team_id=team.id,
        status=TicketStatus.OPEN,
        priority=TicketPriority.URGENT,
        due_at=now - timedelta(hours=2),
    )
    overdue_resolved = Ticket(
        title="Resolved Past Due",
        description="Resolved stops SLA clock",
        created_by_id=cust.id,
        team_id=team.id,
        status=TicketStatus.RESOLVED,
        priority=TicketPriority.HIGH,
        due_at=now - timedelta(hours=5),
    )
    on_time = Ticket(
        title="On Time",
        description="Still within SLA",
        created_by_id=cust.id,
        team_id=team.id,
        status=TicketStatus.OPEN,
        priority=TicketPriority.MEDIUM,
        due_at=now + timedelta(hours=12),
    )
    db_session.add_all([overdue_open, overdue_resolved, on_time])
    db_session.commit()

    # overdue=true returns ONLY non-terminal past-due ticket
    resp_true = client.get("/api/v1/tickets?overdue=true", headers=_hdr(mgr))
    assert resp_true.status_code == 200
    assert [i["id"] for i in resp_true.json()["items"]] == [overdue_open.id]
    assert resp_true.json()["items"][0]["is_overdue"] is True

    # overdue=false excludes overdue_open and includes resolved + on_time
    resp_false = client.get("/api/v1/tickets?overdue=false", headers=_hdr(mgr))
    assert resp_false.status_code == 200
    assert {i["id"] for i in resp_false.json()["items"]} == {overdue_resolved.id, on_time.id}

    # sort_by=due_at ascending puts earliest deadline first
    resp_sorted = client.get(
        "/api/v1/tickets?sort_by=due_at&sort_order=asc",
        headers=_hdr(mgr),
    )
    assert resp_sorted.status_code == 200
    assert [i["id"] for i in resp_sorted.json()["items"]] == [
        overdue_resolved.id,
        overdue_open.id,
        on_time.id,
    ]


def test_manager_can_view_and_triage_unassigned_intake_tickets(
    client: TestClient,
    db_session: Session,
) -> None:
    team_a = Team(name="Triage A")
    team_b = Team(name="Triage B")
    db_session.add_all([team_a, team_b])
    db_session.flush()

    pw = hash_password("Password123")
    # Registered public customer starts with team_id=None
    intake_cust = User(email="intake@example.com", full_name="Intake Cust", password_hash=pw, role=UserRole.CUSTOMER, team_id=None)
    agent_a = User(email="triageag@example.com", full_name="Triage Agent", password_hash=pw, role=UserRole.AGENT, team_id=team_a.id)
    mgr_a = User(email="triagema@example.com", full_name="Triage Mgr A", password_hash=pw, role=UserRole.MANAGER, team_id=team_a.id)
    mgr_b = User(email="triagemb@example.com", full_name="Triage Mgr B", password_hash=pw, role=UserRole.MANAGER, team_id=team_b.id)
    db_session.add_all([intake_cust, agent_a, mgr_a, mgr_b])
    db_session.commit()

    created = client.post(
        "/api/v1/tickets",
        json={"title": "Public signup ticket", "description": "Needs manager triage"},
        headers=_hdr(intake_cust),
    )
    assert created.status_code == 201
    tid = created.json()["id"]
    assert created.json()["team"] is None

    # Both team managers see unassigned intake ticket; agent does not
    assert tid in [i["id"] for i in client.get("/api/v1/tickets", headers=_hdr(mgr_a)).json()["items"]]
    assert tid in [i["id"] for i in client.get("/api/v1/tickets", headers=_hdr(mgr_b)).json()["items"]]
    assert client.get(f"/api/v1/tickets/{tid}", headers=_hdr(agent_a)).status_code == 404

    # Manager A triages it into Team A & assigns Agent A
    assigned = client.patch(
        f"/api/v1/tickets/{tid}/assign",
        json={"agent_id": agent_a.id},
        headers=_hdr(mgr_a),
    )
    assert assigned.status_code == 200
    assert assigned.json()["team"]["id"] == team_a.id

    # Once claimed by Team A, Manager B can no longer see or reassign it
    assert client.get(f"/api/v1/tickets/{tid}", headers=_hdr(mgr_b)).status_code == 404
    assert tid not in [i["id"] for i in client.get("/api/v1/tickets", headers=_hdr(mgr_b)).json()["items"]]
