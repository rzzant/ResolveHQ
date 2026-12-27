from collections.abc import Generator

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


@pytest.fixture
def world(db_session: Session) -> dict:
    ta = Team(name="Comments Team A")
    tb = Team(name="Comments Team B")
    db_session.add_all([ta, tb])
    db_session.flush()

    pw = hash_password("Password123")
    c1 = User(email="cc1@example.com", full_name="C1", password_hash=pw, role=UserRole.CUSTOMER, team_id=ta.id)
    c2 = User(email="cc2@example.com", full_name="C2", password_hash=pw, role=UserRole.CUSTOMER, team_id=ta.id)
    a1 = User(email="ca1@example.com", full_name="A1", password_hash=pw, role=UserRole.AGENT, team_id=ta.id)
    a2 = User(email="ca2@example.com", full_name="A2", password_hash=pw, role=UserRole.AGENT, team_id=ta.id)
    ma = User(email="cma@example.com", full_name="MA", password_hash=pw, role=UserRole.MANAGER, team_id=ta.id)
    mb = User(email="cmb@example.com", full_name="MB", password_hash=pw, role=UserRole.MANAGER, team_id=tb.id)
    db_session.add_all([c1, c2, a1, a2, ma, mb])
    db_session.flush()

    ticket = Ticket(
        title="Commentable ticket",
        description="Needs discussion",
        created_by_id=c1.id,
        assigned_to_id=a1.id,
        team_id=ta.id,
        status=TicketStatus.ASSIGNED,
        version=1,
    )
    db_session.add(ticket)
    db_session.commit()
    return {"c1": c1, "c2": c2, "a1": a1, "a2": a2, "ma": ma, "mb": mb, "ticket": ticket}


def test_create_list_and_get_comments_chronological_pagination(
    client: TestClient,
    world: dict,
) -> None:
    c1, a1, ma, ticket = world["c1"], world["a1"], world["ma"], world["ticket"]

    r1 = client.post(
        f"/api/v1/tickets/{ticket.id}/comments",
        json={"body": "First message from customer"},
        headers=_hdr(c1),
    )
    r2 = client.post(
        f"/api/v1/tickets/{ticket.id}/comments",
        json={"body": "Second message from agent"},
        headers=_hdr(a1),
    )
    r3 = client.post(
        f"/api/v1/tickets/{ticket.id}/comments",
        json={"body": "Third message from manager"},
        headers=_hdr(ma),
    )
    assert r1.status_code == 201
    assert r2.status_code == 201
    assert r3.status_code == 201
    assert r1.json()["author"]["id"] == c1.id
    assert "email" not in r1.json()["author"]
    assert "password_hash" not in r1.json()["author"]

    page1 = client.get(
        f"/api/v1/tickets/{ticket.id}/comments?limit=2&offset=0",
        headers=_hdr(c1),
    )
    assert page1.status_code == 200
    assert page1.json()["total"] == 3
    assert [i["body"] for i in page1.json()["items"]] == [
        "First message from customer",
        "Second message from agent",
    ]

    page2 = client.get(
        f"/api/v1/tickets/{ticket.id}/comments?limit=2&offset=2",
        headers=_hdr(c1),
    )
    assert [i["body"] for i in page2.json()["items"]] == ["Third message from manager"]

    single = client.get(
        f"/api/v1/tickets/{ticket.id}/comments/{r2.json()['id']}",
        headers=_hdr(a1),
    )
    assert single.status_code == 200
    assert single.json()["author"]["id"] == a1.id

    hist = client.get(f"/api/v1/tickets/{ticket.id}/history", headers=_hdr(ma)).json()
    assert sum(1 for h in hist if h["action"] == "comment_added") == 3


def test_comment_authorization_validation_and_archived_ticket(
    client: TestClient,
    world: dict,
) -> None:
    c1, c2, a2, ma, mb, ticket = (
        world["c1"],
        world["c2"],
        world["a2"],
        world["ma"],
        world["mb"],
        world["ticket"],
    )

    # Unauthorized customer, unassigned agent, wrong-team manager -> 404
    for user in (c2, a2, mb):
        assert (
            client.post(
                f"/api/v1/tickets/{ticket.id}/comments",
                json={"body": "Unauthorized"},
                headers=_hdr(user),
            ).status_code
            == 404
        )
        assert (
            client.get(
                f"/api/v1/tickets/{ticket.id}/comments",
                headers=_hdr(user),
            ).status_code
            == 404
        )

    # Invalid ticket -> 404
    assert (
        client.post(
            "/api/v1/tickets/999999/comments",
            json={"body": "Missing ticket"},
            headers=_hdr(c1),
        ).status_code
        == 404
    )

    # Blank / whitespace comment rejected -> 422
    assert (
        client.post(
            f"/api/v1/tickets/{ticket.id}/comments",
            json={"body": "   "},
            headers=_hdr(c1),
        ).status_code
        == 422
    )

    # Author impersonation rejected -> 422
    assert (
        client.post(
            f"/api/v1/tickets/{ticket.id}/comments",
            json={"body": "Spoofed", "author_id": ma.id},
            headers=_hdr(c1),
        ).status_code
        == 422
    )

    # Archive ticket -> new comments rejected (404)
    assert client.delete(f"/api/v1/tickets/{ticket.id}", headers=_hdr(ma)).status_code == 204
    assert (
        client.post(
            f"/api/v1/tickets/{ticket.id}/comments",
            json={"body": "After archive"},
            headers=_hdr(c1),
        ).status_code
        == 404
    )
