import uuid
from collections.abc import Generator
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal, get_db
from app.main import app
from app.models.category import Category
from app.models.comment import Comment
from app.models.enums import TicketPriority, TicketStatus, UserRole
from app.models.team import Team
from app.models.ticket import Ticket
from app.models.ticket_history import TicketHistory
from app.models.user import User
from app.schemas.ticket import TicketAssign, TicketUpdate
from app.services.ticket_service import TicketConflictError, assign_ticket, update_ticket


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


def _auth_header(user: User) -> dict[str, str]:
    token = create_access_token(user_id=user.id, role=user.role)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def ticket_world(db_session: Session) -> dict[str, object]:
    suffix = uuid.uuid4().hex[:8]
    team_a = Team(name=f"Team Alpha {suffix}", description="Primary support")
    team_b = Team(name=f"Team Beta {suffix}", description="Secondary support")
    cat_billing = Category(name=f"Billing {suffix}")
    cat_tech = Category(name=f"Technical {suffix}")
    db_session.add_all([team_a, team_b, cat_billing, cat_tech])
    db_session.flush()

    pw = hash_password("Password123")
    customer_1 = User(
        email=f"cust1-{suffix}@example.com",
        full_name="Customer One",
        password_hash=pw,
        role=UserRole.CUSTOMER,
        team_id=team_a.id,
    )
    customer_2 = User(
        email=f"cust2-{suffix}@example.com",
        full_name="Customer Two",
        password_hash=pw,
        role=UserRole.CUSTOMER,
        team_id=team_a.id,
    )
    agent_a1 = User(
        email=f"agenta1-{suffix}@example.com",
        full_name="Agent Alpha One",
        password_hash=pw,
        role=UserRole.AGENT,
        team_id=team_a.id,
    )
    agent_b1 = User(
        email=f"agentb1-{suffix}@example.com",
        full_name="Agent Beta One",
        password_hash=pw,
        role=UserRole.AGENT,
        team_id=team_b.id,
    )
    manager_a = User(
        email=f"managera-{suffix}@example.com",
        full_name="Manager Alpha",
        password_hash=pw,
        role=UserRole.MANAGER,
        team_id=team_a.id,
    )
    manager_b = User(
        email=f"managerb-{suffix}@example.com",
        full_name="Manager Beta",
        password_hash=pw,
        role=UserRole.MANAGER,
        team_id=team_b.id,
    )
    db_session.add_all(
        [customer_1, customer_2, agent_a1, agent_b1, manager_a, manager_b]
    )
    db_session.commit()

    return {
        "team_a": team_a,
        "team_b": team_b,
        "cat_billing": cat_billing,
        "cat_tech": cat_tech,
        "customer_1": customer_1,
        "customer_2": customer_2,
        "agent_a1": agent_a1,
        "agent_b1": agent_b1,
        "manager_a": manager_a,
        "manager_b": manager_b,
    }


def _create_ticket_api(
    client: TestClient,
    customer: User,
    *,
    title: str = "Cannot download invoice",
    description: str = "PDF export returns a 500 error.",
    category_id: int | None = None,
    priority: str = "medium",
) -> dict:
    payload: dict[str, object] = {
        "title": title,
        "description": description,
        "priority": priority,
    }
    if category_id is not None:
        payload["category_id"] = category_id
    resp = client.post("/api/v1/tickets", json=payload, headers=_auth_header(customer))
    assert resp.status_code == 201, resp.text
    return resp.json()


# --- Creation ---


def test_customer_creates_ticket_and_records_history(
    client: TestClient,
    db_session: Session,
    ticket_world: dict,
) -> None:
    customer: User = ticket_world["customer_1"]
    category: Category = ticket_world["cat_billing"]
    team: Team = ticket_world["team_a"]

    created = _create_ticket_api(
        client,
        customer,
        title="Refund missing",
        description="Expected refund did not arrive after 7 days.",
        category_id=category.id,
        priority="high",
    )

    assert created["status"] == "open"
    assert created["priority"] == "high"
    assert created["version"] == 1
    assert created["created_by"]["id"] == customer.id
    assert created["assigned_to"] is None
    assert created["team"]["id"] == team.id
    assert created["category"]["id"] == category.id

    hist = client.get(
        f"/api/v1/tickets/{created['id']}/history",
        headers=_auth_header(customer),
    )
    assert hist.status_code == 200
    assert [h["action"] for h in hist.json()] == ["created"]


def test_create_ticket_rejects_non_customer_unauth_bad_category_and_protected_fields(
    client: TestClient,
    ticket_world: dict,
) -> None:
    agent: User = ticket_world["agent_a1"]
    customer: User = ticket_world["customer_1"]

    unauth = client.post(
        "/api/v1/tickets",
        json={"title": "Help me", "description": "Valid description"},
    )
    assert unauth.status_code == 401

    as_agent = client.post(
        "/api/v1/tickets",
        json={"title": "Help me", "description": "Valid description"},
        headers=_auth_header(agent),
    )
    assert as_agent.status_code == 403

    bad_cat = client.post(
        "/api/v1/tickets",
        json={
            "title": "Bad category",
            "description": "Valid description",
            "category_id": 999999,
        },
        headers=_auth_header(customer),
    )
    assert bad_cat.status_code == 404

    override_creator = client.post(
        "/api/v1/tickets",
        json={
            "title": "Spoof creator",
            "description": "Trying to spoof creator_id",
            "created_by_id": 1,
        },
        headers=_auth_header(customer),
    )
    assert override_creator.status_code == 422


# --- Retrieval & IDOR protection ---


def test_ticket_retrieval_enforces_object_level_permissions(
    client: TestClient,
    ticket_world: dict,
) -> None:
    c1: User = ticket_world["customer_1"]
    c2: User = ticket_world["customer_2"]
    a1: User = ticket_world["agent_a1"]
    a2: User = ticket_world["agent_b1"]
    ma: User = ticket_world["manager_a"]
    mb: User = ticket_world["manager_b"]

    ticket = _create_ticket_api(client, c1)
    tid = ticket["id"]

    # Owner sees it; other customer gets 404 (no IDOR leak)
    assert client.get(f"/api/v1/tickets/{tid}", headers=_auth_header(c1)).status_code == 200
    assert client.get(f"/api/v1/tickets/{tid}", headers=_auth_header(c2)).status_code == 404

    # Before assignment, agent cannot see it; team manager can; other manager cannot
    assert client.get(f"/api/v1/tickets/{tid}", headers=_auth_header(a1)).status_code == 404
    assert client.get(f"/api/v1/tickets/{tid}", headers=_auth_header(ma)).status_code == 200
    assert client.get(f"/api/v1/tickets/{tid}", headers=_auth_header(mb)).status_code == 404

    # Assign to agent a1 -> a1 sees it, a2 still gets 404
    assign_resp = client.patch(
        f"/api/v1/tickets/{tid}/assign",
        json={"agent_id": a1.id},
        headers=_auth_header(ma),
    )
    assert assign_resp.status_code == 200
    assert client.get(f"/api/v1/tickets/{tid}", headers=_auth_header(a1)).status_code == 200
    assert client.get(f"/api/v1/tickets/{tid}", headers=_auth_header(a2)).status_code == 404

    # Nonexistent ticket returns 404
    assert client.get("/api/v1/tickets/999999", headers=_auth_header(ma)).status_code == 404


# --- Listing, filtering, pagination, sorting, search ---


def test_list_tickets_pagination_filters_search_sort_and_rbac(
    client: TestClient,
    ticket_world: dict,
) -> None:
    c1: User = ticket_world["customer_1"]
    c2: User = ticket_world["customer_2"]
    a1: User = ticket_world["agent_a1"]
    ma: User = ticket_world["manager_a"]
    billing: Category = ticket_world["cat_billing"]
    tech: Category = ticket_world["cat_tech"]

    tag = f"FilterTest-{uuid.uuid4().hex[:6]}"
    t1 = _create_ticket_api(
        client, c1, title=f"{tag} Billing error one", category_id=billing.id, priority="high"
    )
    t2 = _create_ticket_api(
        client, c1, title=f"{tag} Login crash", category_id=tech.id, priority="urgent"
    )
    t3 = _create_ticket_api(
        client, c2, title=f"{tag} Billing error two", category_id=billing.id, priority="low"
    )

    # Assign t2 to agent a1
    client.patch(
        f"/api/v1/tickets/{t2['id']}/assign",
        json={"agent_id": a1.id},
        headers=_auth_header(ma),
    )

    # Pagination (scoped via search tag so seeded intake tickets don't affect totals)
    page = client.get(
        f"/api/v1/tickets?limit=1&offset=0&sort_order=asc&search={tag}",
        headers=_auth_header(ma),
    )
    assert page.status_code == 200
    assert page.json()["total"] == 3
    assert page.json()["limit"] == 1
    assert page.json()["offset"] == 0
    assert page.json()["items"][0]["id"] == t1["id"]

    # Max limit enforced (limit > 100 -> 422)
    assert (
        client.get("/api/v1/tickets?limit=101", headers=_auth_header(ma)).status_code
        == 422
    )

    # Filters: priority, status, category, search
    filtered = client.get(
        f"/api/v1/tickets?category_id={billing.id}&priority=high&search=Billing",
        headers=_auth_header(ma),
    )
    assert filtered.status_code == 200
    assert [i["id"] for i in filtered.json()["items"]] == [t1["id"]]

    # Role-based scoping
    c1_list = client.get("/api/v1/tickets", headers=_auth_header(c1)).json()
    assert {i["id"] for i in c1_list["items"]} == {t1["id"], t2["id"]}
    assert t3["id"] not in {i["id"] for i in c1_list["items"]}

    a1_list = client.get("/api/v1/tickets", headers=_auth_header(a1)).json()
    assert [i["id"] for i in a1_list["items"]] == [t2["id"]]

    # Unauthorized assigned_to_id filters
    assert (
        client.get(
            f"/api/v1/tickets?assigned_to_id={a1.id}",
            headers=_auth_header(c1),
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/tickets?assigned_to_id={ticket_world['agent_b1'].id}",
            headers=_auth_header(a1),
        ).status_code
        == 403
    )


# --- Assignment & transaction rollback ---


def test_assignment_rules_and_audit_history(
    client: TestClient,
    ticket_world: dict,
) -> None:
    c1: User = ticket_world["customer_1"]
    a1: User = ticket_world["agent_a1"]
    ab: User = ticket_world["agent_b1"]
    ma: User = ticket_world["manager_a"]
    ticket = _create_ticket_api(client, c1)
    tid = ticket["id"]

    # Customer & agent cannot assign
    assert (
        client.patch(
            f"/api/v1/tickets/{tid}/assign",
            json={"agent_id": a1.id},
            headers=_auth_header(c1),
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/tickets/{tid}/assign",
            json={"agent_id": a1.id},
            headers=_auth_header(a1),
        ).status_code
        == 403
    )

    # Nonexistent target user -> 404
    assert (
        client.patch(
            f"/api/v1/tickets/{tid}/assign",
            json={"agent_id": 999999},
            headers=_auth_header(ma),
        ).status_code
        == 404
    )

    # Assigning a customer -> 400
    assert (
        client.patch(
            f"/api/v1/tickets/{tid}/assign",
            json={"agent_id": c1.id},
            headers=_auth_header(ma),
        ).status_code
        == 400
    )

    # Cross-team assignment -> 403
    assert (
        client.patch(
            f"/api/v1/tickets/{tid}/assign",
            json={"agent_id": ab.id},
            headers=_auth_header(ma),
        ).status_code
        == 403
    )

    # Valid assignment succeeds and writes history
    ok = client.patch(
        f"/api/v1/tickets/{tid}/assign",
        json={"agent_id": a1.id},
        headers=_auth_header(ma),
    )
    assert ok.status_code == 200
    assert ok.json()["status"] == "assigned"
    assert ok.json()["assigned_to"]["id"] == a1.id
    assert ok.json()["version"] == 2

    hist = client.get(
        f"/api/v1/tickets/{tid}/history",
        headers=_auth_header(ma),
    ).json()
    actions = [h["action"] for h in hist]
    assert actions == ["created", "assigned", "status_changed"]


def test_assignment_rolls_back_if_history_insert_fails(
    db_session: Session,
    ticket_world: dict,
) -> None:
    c1: User = ticket_world["customer_1"]
    a1: User = ticket_world["agent_a1"]
    ma: User = ticket_world["manager_a"]
    team_a: Team = ticket_world["team_a"]

    ticket = Ticket(
        title="Atomic rollback check",
        description="Should stay open if history fails",
        created_by_id=c1.id,
        team_id=team_a.id,
        status=TicketStatus.OPEN,
        version=1,
    )
    db_session.add(ticket)
    db_session.commit()
    tid = ticket.id

    with patch(
        "app.services.ticket_service.TicketHistory",
        side_effect=RuntimeError("simulated history failure"),
    ):
        with pytest.raises(RuntimeError, match="simulated history failure"):
            assign_ticket(db_session, tid, ma, TicketAssign(agent_id=a1.id))

    db_session.expire_all()
    reloaded = db_session.get(Ticket, tid)
    assert reloaded is not None
    assert reloaded.status == TicketStatus.OPEN
    assert reloaded.assigned_to_id is None
    assert reloaded.version == 1


# --- Updates, status workflow, optimistic locking ---


def test_full_status_workflow_and_role_restrictions(
    client: TestClient,
    ticket_world: dict,
) -> None:
    c1: User = ticket_world["customer_1"]
    c2: User = ticket_world["customer_2"]
    a1: User = ticket_world["agent_a1"]
    ma: User = ticket_world["manager_a"]

    t = _create_ticket_api(client, c1)
    tid = t["id"]

    # Customer edits own open ticket
    edited = client.patch(
        f"/api/v1/tickets/{tid}",
        json={"title": "Updated invoice bug", "expected_version": 1},
        headers=_auth_header(c1),
    )
    assert edited.status_code == 200
    assert edited.json()["title"] == "Updated invoice bug"
    assert edited.json()["version"] == 2

    # Other customer cannot edit
    assert (
        client.patch(
            f"/api/v1/tickets/{tid}",
            json={"title": "Hijack", "expected_version": 2},
            headers=_auth_header(c2),
        ).status_code
        == 404
    )

    # Protected field rejected (version / created_by_id)
    assert (
        client.patch(
            f"/api/v1/tickets/{tid}",
            json={"version": 99, "expected_version": 2},
            headers=_auth_header(c1),
        ).status_code
        == 422
    )

    # Invalid transition open -> resolved rejected with 409
    assert (
        client.patch(
            f"/api/v1/tickets/{tid}",
            json={"status": "resolved", "expected_version": 2},
            headers=_auth_header(c1),
        ).status_code
        == 409
    )

    # Assign (v2 -> v3)
    assigned = client.patch(
        f"/api/v1/tickets/{tid}/assign",
        json={"agent_id": a1.id},
        headers=_auth_header(ma),
    )
    assert assigned.status_code == 200
    assert assigned.json()["version"] == 3

    # Customer cannot edit non-open ticket details (409)
    assert (
        client.patch(
            f"/api/v1/tickets/{tid}",
            json={"title": "Late edit", "expected_version": 3},
            headers=_auth_header(c1),
        ).status_code
        == 409
    )

    # Agent moves assigned -> in_progress (v3 -> v4)
    in_prog = client.patch(
        f"/api/v1/tickets/{tid}",
        json={"status": "in_progress", "expected_version": 3},
        headers=_auth_header(a1),
    )
    assert in_prog.status_code == 200
    assert in_prog.json()["status"] == "in_progress"
    assert in_prog.json()["version"] == 4

    # Customer cannot resolve in_progress ticket (403)
    assert (
        client.patch(
            f"/api/v1/tickets/{tid}",
            json={"status": "resolved", "expected_version": 4},
            headers=_auth_header(c1),
        ).status_code
        == 403
    )

    # Agent resolves (v4 -> v5)
    resolved = client.patch(
        f"/api/v1/tickets/{tid}",
        json={"status": "resolved", "expected_version": 4},
        headers=_auth_header(a1),
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "resolved"
    assert resolved.json()["version"] == 5

    # Agent cannot close resolved ticket (403)
    assert (
        client.patch(
            f"/api/v1/tickets/{tid}",
            json={"status": "closed", "expected_version": 5},
            headers=_auth_header(a1),
        ).status_code
        == 403
    )

    # Manager closes resolved ticket (v5 -> v6)
    closed = client.patch(
        f"/api/v1/tickets/{tid}",
        json={"status": "closed", "expected_version": 5},
        headers=_auth_header(ma),
    )
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"
    assert closed.json()["version"] == 6

    # Customer reopens closed ticket (v6 -> v7)
    reopened = client.patch(
        f"/api/v1/tickets/{tid}",
        json={"status": "reopened", "expected_version": 6},
        headers=_auth_header(c1),
    )
    assert reopened.status_code == 200
    assert reopened.json()["status"] == "reopened"
    assert reopened.json()["version"] == 7

    # Manager re-assigns reopened ticket (v7 -> v8)
    reassigned = client.patch(
        f"/api/v1/tickets/{tid}/assign",
        json={"agent_id": a1.id},
        headers=_auth_header(ma),
    )
    assert reassigned.status_code == 200
    assert reassigned.json()["status"] == "assigned"
    assert reassigned.json()["version"] == 8


def test_optimistic_locking_rejects_stale_concurrent_updates_two_sessions() -> None:
    suffix = uuid.uuid4().hex[:8]
    team_id = None
    user_id = None
    ticket_id = None

    setup_session = SessionLocal()
    try:
        team = Team(name=f"ConcTeam-{suffix}")
        setup_session.add(team)
        setup_session.flush()
        team_id = team.id

        user = User(
            email=f"conc-{suffix}@example.com",
            full_name="Concurrent User",
            password_hash=hash_password("Password123"),
            role=UserRole.CUSTOMER,
            team_id=team_id,
        )
        setup_session.add(user)
        setup_session.flush()
        user_id = user.id

        ticket = Ticket(
            title="Initial title",
            description="Testing two independent sessions",
            created_by_id=user_id,
            team_id=team_id,
            status=TicketStatus.OPEN,
            priority=TicketPriority.LOW,
            version=1,
        )
        setup_session.add(ticket)
        setup_session.commit()
        ticket_id = ticket.id

        session_1 = SessionLocal()
        session_2 = SessionLocal()
        try:
            u1 = session_1.get(User, user_id)
            u2 = session_2.get(User, user_id)
            assert u1 is not None and u2 is not None

            # Both callers read version=1
            updated = update_ticket(
                session_1,
                ticket_id,
                u1,
                TicketUpdate(expected_version=1, priority=TicketPriority.HIGH),
            )
            assert updated.version == 2
            assert updated.priority == TicketPriority.HIGH

            # Second caller attempts stale update with expected_version=1 -> 409 conflict
            with pytest.raises(TicketConflictError):
                update_ticket(
                    session_2,
                    ticket_id,
                    u2,
                    TicketUpdate(expected_version=1, priority=TicketPriority.URGENT),
                )

            check_session = SessionLocal()
            try:
                final_ticket = check_session.get(Ticket, ticket_id)
                assert final_ticket is not None
                assert final_ticket.version == 2
                assert final_ticket.priority == TicketPriority.HIGH
            finally:
                check_session.close()
        finally:
            session_1.close()
            session_2.close()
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
        if user_id is not None:
            setup_session.execute(
                text("DELETE FROM users WHERE id = :id"),
                {"id": user_id},
            )
        if team_id is not None:
            setup_session.execute(
                text("DELETE FROM teams WHERE id = :id"),
                {"id": team_id},
            )
        setup_session.commit()
        setup_session.close()


# --- Soft deletion / archival preserves audit history ---


def test_delete_archives_ticket_and_preserves_comments_and_history(
    client: TestClient,
    db_session: Session,
    ticket_world: dict,
) -> None:
    c1: User = ticket_world["customer_1"]
    a1: User = ticket_world["agent_a1"]
    ma: User = ticket_world["manager_a"]
    mb: User = ticket_world["manager_b"]

    ticket = _create_ticket_api(client, c1)
    tid = ticket["id"]

    # Attach a comment to verify it is NOT cascaded away
    db_session.add(Comment(ticket_id=tid, author_id=c1.id, body="Keep this comment"))
    db_session.commit()

    # Unauthorized roles rejected
    assert client.delete(f"/api/v1/tickets/{tid}", headers=_auth_header(c1)).status_code == 403
    assert client.delete(f"/api/v1/tickets/{tid}", headers=_auth_header(a1)).status_code == 403
    assert client.delete(f"/api/v1/tickets/{tid}", headers=_auth_header(mb)).status_code == 403

    # Authorized manager archives ticket (204)
    deleted = client.delete(f"/api/v1/tickets/{tid}", headers=_auth_header(ma))
    assert deleted.status_code == 204

    # Hidden from normal API reads
    assert client.get(f"/api/v1/tickets/{tid}", headers=_auth_header(ma)).status_code == 404
    listed = client.get("/api/v1/tickets", headers=_auth_header(ma)).json()
    assert tid not in {i["id"] for i in listed["items"]}

    # Preserved in DB with deleted_at set, comments intact, and archived history entry
    db_session.expire_all()
    row = db_session.get(Ticket, tid)
    assert row is not None and row.deleted_at is not None

    comments = db_session.execute(
        select(Comment).where(Comment.ticket_id == tid)
    ).scalars().all()
    assert len(comments) == 1

    history = db_session.execute(
        select(TicketHistory).where(TicketHistory.ticket_id == tid)
    ).scalars().all()
    assert any(h.action == "archived" for h in history)
