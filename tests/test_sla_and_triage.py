import uuid
from collections.abc import Generator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal, get_db
from app.main import app
from app.models.enums import TicketPriority, TicketStatus, UserRole
from app.models.team import Team
from app.models.ticket import Ticket
from app.models.user import User
from app.schemas.ticket import TicketAssign
from app.services.ticket_service import TicketConflictError, assign_ticket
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

    created_ids = {overdue_open.id, overdue_resolved.id, on_time.id}

    # overdue=true returns ONLY non-terminal past-due ticket among our fixtures
    resp_true = client.get("/api/v1/tickets?overdue=true&limit=100", headers=_hdr(mgr))
    assert resp_true.status_code == 200
    true_ids = [i["id"] for i in resp_true.json()["items"] if i["id"] in created_ids]
    assert true_ids == [overdue_open.id]
    matched_open = next(i for i in resp_true.json()["items"] if i["id"] == overdue_open.id)
    assert matched_open["is_overdue"] is True

    # overdue=false excludes overdue_open and includes resolved + on_time
    # (unassigned intake tickets from a seeded DB may also appear for managers)
    resp_false = client.get("/api/v1/tickets?overdue=false&limit=100", headers=_hdr(mgr))
    assert resp_false.status_code == 200
    false_ids = {i["id"] for i in resp_false.json()["items"] if i["id"] in created_ids}
    assert false_ids == {overdue_resolved.id, on_time.id}

    # sort_by=due_at ascending puts earliest deadline first
    resp_sorted = client.get(
        "/api/v1/tickets?sort_by=due_at&sort_order=asc&limit=100",
        headers=_hdr(mgr),
    )
    assert resp_sorted.status_code == 200
    sorted_ids = [i["id"] for i in resp_sorted.json()["items"] if i["id"] in created_ids]
    assert sorted_ids == [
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


def test_concurrent_managers_claiming_unassigned_ticket_two_sessions() -> None:
    suffix = uuid.uuid4().hex[:8]
    team_ids: list[int] = []
    user_ids: list[int] = []
    ticket_id: int | None = None

    setup_session = SessionLocal()
    try:
        team_a = Team(name=f"RaceTeamA-{suffix}")
        team_b = Team(name=f"RaceTeamB-{suffix}")
        setup_session.add_all([team_a, team_b])
        setup_session.flush()
        team_ids.extend([team_a.id, team_b.id])

        pw = hash_password("Password123")
        customer = User(
            email=f"race-cust-{suffix}@example.com",
            full_name="Race Customer",
            password_hash=pw,
            role=UserRole.CUSTOMER,
            team_id=None,
        )
        mgr_a = User(
            email=f"race-ma-{suffix}@example.com",
            full_name="Race Manager A",
            password_hash=pw,
            role=UserRole.MANAGER,
            team_id=team_a.id,
        )
        mgr_b = User(
            email=f"race-mb-{suffix}@example.com",
            full_name="Race Manager B",
            password_hash=pw,
            role=UserRole.MANAGER,
            team_id=team_b.id,
        )
        agent_a = User(
            email=f"race-aa-{suffix}@example.com",
            full_name="Race Agent A",
            password_hash=pw,
            role=UserRole.AGENT,
            team_id=team_a.id,
        )
        agent_b = User(
            email=f"race-ab-{suffix}@example.com",
            full_name="Race Agent B",
            password_hash=pw,
            role=UserRole.AGENT,
            team_id=team_b.id,
        )
        setup_session.add_all([customer, mgr_a, mgr_b, agent_a, agent_b])
        setup_session.flush()
        user_ids.extend([customer.id, mgr_a.id, mgr_b.id, agent_a.id, agent_b.id])

        ticket = Ticket(
            title="Unassigned race ticket",
            description="Two managers try to claim concurrently without expected_version.",
            created_by_id=customer.id,
            team_id=None,
            status=TicketStatus.OPEN,
            priority=TicketPriority.HIGH,
            version=1,
        )
        setup_session.add(ticket)
        setup_session.commit()
        ticket_id = ticket.id

        # Simulate Manager B having already read the unassigned ticket at version 1
        # in an independent session before Manager A commits their claim.
        session_a = SessionLocal()
        session_b = SessionLocal()
        try:
            ma_obj = session_a.get(User, mgr_a.id)
            mb_obj = session_b.get(User, mgr_b.id)
            assert ma_obj is not None and mb_obj is not None

            # Both sessions observe the unassigned ticket at version 1.
            t_a = session_a.get(Ticket, ticket_id)
            t_b = session_b.get(Ticket, ticket_id)
            assert t_a is not None and t_b is not None
            assert t_a.team_id is None and t_b.team_id is None
            assert t_a.version == 1 and t_b.version == 1

            # Manager A claims it first without passing expected_version.
            claimed = assign_ticket(session_a, ticket_id, ma_obj, TicketAssign(agent_id=agent_a.id))
            assert claimed.team_id == team_a.id
            assert claimed.assigned_to_id == agent_a.id
            assert claimed.status == TicketStatus.ASSIGNED
            assert claimed.version == 2

            # Manager B already has the stale ticket cached in session_b's identity map
            # (team_id=None, status=OPEN, version=1) and omits expected_version.
            # SQL guards must reject the second claim with TicketConflictError (409).
            with pytest.raises(TicketConflictError):
                assign_ticket(session_b, ticket_id, mb_obj, TicketAssign(agent_id=agent_b.id))

            verify_session = SessionLocal()
            try:
                final_ticket = verify_session.get(Ticket, ticket_id)
                assert final_ticket is not None
                assert final_ticket.team_id == team_a.id
                assert final_ticket.assigned_to_id == agent_a.id
                assert final_ticket.version == 2
                history_count = verify_session.execute(
                    text("SELECT COUNT(*) FROM ticket_history WHERE ticket_id = :id"),
                    {"id": ticket_id},
                ).scalar_one()
                assert history_count == 2  # assigned + status_changed only from Manager A
            finally:
                verify_session.close()
        finally:
            session_a.close()
            session_b.close()
    finally:
        if ticket_id is not None:
            setup_session.execute(
                text("DELETE FROM ticket_history WHERE ticket_id = :id"),
                {"id": ticket_id},
            )
            setup_session.execute(
                text("DELETE FROM tickets WHERE id = :id"),
                {"id": ticket_id},
            )
        if user_ids:
            setup_session.execute(
                text("DELETE FROM users WHERE id = ANY(:ids)"),
                {"ids": user_ids},
            )
        if team_ids:
            setup_session.execute(
                text("DELETE FROM teams WHERE id = ANY(:ids)"),
                {"ids": team_ids},
            )
        setup_session.commit()
        setup_session.close()
