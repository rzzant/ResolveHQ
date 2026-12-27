from collections.abc import Generator
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.db.session import get_db
from app.main import app
from app.models.enums import TicketStatus, UserRole
from app.models.team import Team
from app.models.ticket import Ticket
from app.models.user import User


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


def test_workload_reports_aggregation_zero_tickets_archived_excluded_and_rbac(
    client: TestClient,
    db_session: Session,
) -> None:
    ta = Team(name="Report Team A")
    tb = Team(name="Report Team B")
    db_session.add_all([ta, tb])
    db_session.flush()

    pw = hash_password("Password123")
    cust = User(email="rcust@example.com", full_name="Cust", password_hash=pw, role=UserRole.CUSTOMER, team_id=ta.id)
    a1 = User(email="ra1@example.com", full_name="Agent Busy", password_hash=pw, role=UserRole.AGENT, team_id=ta.id)
    a_zero = User(email="ra0@example.com", full_name="Agent Zero", password_hash=pw, role=UserRole.AGENT, team_id=ta.id)
    ab = User(email="rab@example.com", full_name="Agent Beta", password_hash=pw, role=UserRole.AGENT, team_id=tb.id)
    ma = User(email="rma@example.com", full_name="Mgr A", password_hash=pw, role=UserRole.MANAGER, team_id=ta.id)
    db_session.add_all([cust, a1, a_zero, ab, ma])
    db_session.flush()

    tickets = [
        Ticket(title="T1", description="d1", created_by_id=cust.id, assigned_to_id=a1.id, team_id=ta.id, status=TicketStatus.ASSIGNED),
        Ticket(title="T2", description="d2", created_by_id=cust.id, assigned_to_id=a1.id, team_id=ta.id, status=TicketStatus.IN_PROGRESS),
        Ticket(title="T3", description="d3", created_by_id=cust.id, assigned_to_id=a1.id, team_id=ta.id, status=TicketStatus.IN_PROGRESS),
        Ticket(title="T4", description="d4", created_by_id=cust.id, assigned_to_id=a1.id, team_id=ta.id, status=TicketStatus.RESOLVED),
        Ticket(title="T5", description="d5", created_by_id=cust.id, assigned_to_id=a1.id, team_id=ta.id, status=TicketStatus.REOPENED),
        Ticket(title="T6", description="d6", created_by_id=cust.id, assigned_to_id=a1.id, team_id=ta.id, status=TicketStatus.CLOSED),
        # Archived ticket on a_zero must be excluded while keeping a_zero in report with zeros!
        Ticket(
            title="Archived",
            description="old",
            created_by_id=cust.id,
            assigned_to_id=a_zero.id,
            team_id=ta.id,
            status=TicketStatus.IN_PROGRESS,
            deleted_at=datetime.now(timezone.utc),
        ),
        Ticket(title="Beta T", description="other team", created_by_id=cust.id, assigned_to_id=ab.id, team_id=tb.id, status=TicketStatus.ASSIGNED),
    ]
    db_session.add_all(tickets)
    db_session.commit()

    # Team report for manager A
    resp = client.get("/api/v1/reports/workload", headers=_hdr(ma))
    assert resp.status_code == 200
    body = resp.json()
    assert body["team_id"] == ta.id
    by_id = {item["agent_id"]: item for item in body["items"]}
    assert set(by_id.keys()) == {a1.id, a_zero.id}

    assert by_id[a1.id] == {
        "agent_id": a1.id,
        "agent_name": "Agent Busy",
        "team_id": ta.id,
        "open_count": 1,        # reopened
        "assigned_count": 1,
        "in_progress_count": 2,
        "resolved_count": 1,
        "total_active_count": 5, # excludes closed
    }
    assert by_id[a_zero.id] == {
        "agent_id": a_zero.id,
        "agent_name": "Agent Zero",
        "team_id": ta.id,
        "open_count": 0,
        "assigned_count": 0,
        "in_progress_count": 0,
        "resolved_count": 0,
        "total_active_count": 0,
    }

    # Individual workload: agent sees self, denied on others
    assert client.get(f"/api/v1/reports/workload/{a1.id}", headers=_hdr(a1)).status_code == 200
    assert client.get(f"/api/v1/reports/workload/{a_zero.id}", headers=_hdr(a1)).status_code == 403

    # Customer denied everywhere
    assert client.get("/api/v1/reports/workload", headers=_hdr(cust)).status_code == 403
    assert client.get(f"/api/v1/reports/workload/{a1.id}", headers=_hdr(cust)).status_code == 403

    # Agent denied team report
    assert client.get("/api/v1/reports/workload", headers=_hdr(a1)).status_code == 403

    # Manager denied cross-team agent report (403); nonexistent agent -> 404
    assert client.get(f"/api/v1/reports/workload/{ab.id}", headers=_hdr(ma)).status_code == 403
    assert client.get("/api/v1/reports/workload/999999", headers=_hdr(ma)).status_code == 404
