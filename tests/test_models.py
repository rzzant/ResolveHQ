import uuid

import pytest
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from alembic import command
from app.db.session import engine
from app.models import (
    Category,
    Comment,
    Team,
    Ticket,
    TicketHistory,
    TicketPriority,
    TicketStatus,
    User,
    UserRole,
)

EXPECTED_TABLES = {
    "users",
    "teams",
    "categories",
    "tickets",
    "comments",
    "ticket_history",
}


def _create_user(
    db_session: Session,
    *,
    email: str,
    full_name: str = "Test User",
    role: UserRole = UserRole.CUSTOMER,
    team: Team | None = None,
) -> User:
    user = User(
        email=email,
        full_name=full_name,
        password_hash="hashed_password_placeholder",
        role=role,
        team=team,
    )
    db_session.add(user)
    db_session.flush()
    return user


def test_create_full_ticket_graph_and_relationships(db_session: Session) -> None:
    team = Team(name="Billing Support", description="Handles invoices and refunds")
    category = Category(name="Payments", description="Payment failures and billing")
    db_session.add_all([team, category])
    db_session.flush()

    customer = _create_user(
        db_session,
        email="customer@example.com",
        full_name="Alice Customer",
        role=UserRole.CUSTOMER,
    )
    agent = _create_user(
        db_session,
        email="agent@example.com",
        full_name="Bob Agent",
        role=UserRole.AGENT,
        team=team,
    )

    ticket = Ticket(
        title="Double charged on invoice #1042",
        description="I was billed twice for my monthly subscription.",
        created_by=customer,
        assigned_to=agent,
        team=team,
        category=category,
        priority=TicketPriority.HIGH,
    )
    db_session.add(ticket)
    db_session.flush()

    comment = Comment(
        ticket=ticket,
        author=agent,
        body="Checking the payment gateway logs now.",
    )
    history = TicketHistory(
        ticket=ticket,
        actor=agent,
        action="status_changed",
        field_name="status",
        old_value=TicketStatus.OPEN.value,
        new_value=TicketStatus.ASSIGNED.value,
    )
    db_session.add_all([comment, history])
    db_session.commit()
    db_session.refresh(ticket)

    assert ticket.status == TicketStatus.OPEN
    assert ticket.priority == TicketPriority.HIGH
    assert ticket.version == 1
    assert ticket.created_at is not None
    assert ticket.updated_at is not None

    assert ticket.created_by.id == customer.id
    assert ticket.assigned_to is not None and ticket.assigned_to.id == agent.id
    assert ticket.team is not None and ticket.team.id == team.id
    assert ticket.category is not None and ticket.category.id == category.id

    assert [u.id for u in team.users] == [agent.id]
    assert [t.id for t in team.tickets] == [ticket.id]
    assert [t.id for t in category.tickets] == [ticket.id]
    assert [t.id for t in customer.created_tickets] == [ticket.id]
    assert [t.id for t in agent.assigned_tickets] == [ticket.id]
    assert [c.body for c in ticket.comments] == [
        "Checking the payment gateway logs now."
    ]
    assert ticket.comments[0].author.id == agent.id
    assert [h.action for h in ticket.history] == ["status_changed"]
    assert ticket.history[0].actor.id == agent.id


def test_unique_team_name_enforced(db_session: Session) -> None:
    db_session.add(Team(name="Tier 1"))
    db_session.flush()

    db_session.add(Team(name="Tier 1"))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_unique_category_name_enforced(db_session: Session) -> None:
    db_session.add(Category(name="Bug"))
    db_session.flush()

    db_session.add(Category(name="Bug"))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_unique_user_email_enforced(db_session: Session) -> None:
    _create_user(db_session, email="dup@example.com")
    with pytest.raises(IntegrityError):
        _create_user(db_session, email="dup@example.com")
    db_session.rollback()


def test_ticket_requires_title_not_null(db_session: Session) -> None:
    customer = _create_user(db_session, email="req-ticket@example.com")
    bad_ticket = Ticket(
        title=None,  # type: ignore[arg-type]
        description="missing title",
        created_by=customer,
    )
    db_session.add(bad_ticket)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_comment_requires_body_not_null(db_session: Session) -> None:
    customer = _create_user(db_session, email="req-comment@example.com")
    ticket = Ticket(title="Valid", description="Valid desc", created_by=customer)
    db_session.add(ticket)
    db_session.flush()

    bad_comment = Comment(
        ticket=ticket,
        author=customer,
        body=None,  # type: ignore[arg-type]
    )
    db_session.add(bad_comment)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_foreign_key_constraint_rejects_missing_parent(db_session: Session) -> None:
    orphan_ticket = Ticket(
        title="Orphan ticket",
        description="References nonexistent creator",
        created_by_id=999_999_999,
    )
    db_session.add(orphan_ticket)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_ticket_version_check_constraint(db_session: Session) -> None:
    customer = _create_user(db_session, email="ver@example.com")
    bad_version_ticket = Ticket(
        title="Bad version",
        description="Version must be >= 1",
        created_by=customer,
        version=0,
    )
    db_session.add(bad_version_ticket)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_deleting_ticket_cascades_comments_and_history(db_session: Session) -> None:
    customer = _create_user(db_session, email="cascade@example.com")
    ticket = Ticket(
        title="To delete",
        description="Should cascade child rows",
        created_by=customer,
    )
    db_session.add(ticket)
    db_session.flush()

    comment = Comment(ticket=ticket, author=customer, body="First comment")
    history = TicketHistory(
        ticket=ticket,
        actor=customer,
        action="created",
        new_value=TicketStatus.OPEN.value,
    )
    db_session.add_all([comment, history])
    db_session.flush()

    comment_id = comment.id
    history_id = history.id

    db_session.delete(ticket)
    db_session.flush()

    assert db_session.get(Comment, comment_id) is None
    assert db_session.get(TicketHistory, history_id) is None


def test_deleting_user_with_created_tickets_is_restricted(db_session: Session) -> None:
    customer = _create_user(db_session, email="restrict@example.com")
    ticket = Ticket(
        title="Keep audit trail",
        description="Creator cannot be hard deleted",
        created_by=customer,
    )
    db_session.add(ticket)
    db_session.flush()

    customer_id = customer.id
    with pytest.raises(IntegrityError):
        db_session.execute(text("DELETE FROM users WHERE id = :id"), {"id": customer_id})
    db_session.rollback()


def test_alembic_migration_upgrade_and_downgrade_in_isolated_schema() -> None:
    schema_name = f"test_mig_{uuid.uuid4().hex[:8]}"
    alembic_cfg = Config("alembic.ini")

    with engine.begin() as admin_conn:
        admin_conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))

    try:
        with engine.connect() as test_conn:
            try:
                test_conn.execute(text(f'SET search_path TO "{schema_name}"'))
                test_conn.commit()
                alembic_cfg.attributes["connection"] = test_conn

                command.upgrade(alembic_cfg, "head")
                tables_after_upgrade = set(
                    inspect(test_conn).get_table_names(schema=schema_name)
                )
                assert EXPECTED_TABLES.issubset(tables_after_upgrade)
                assert "alembic_version" in tables_after_upgrade

                command.downgrade(alembic_cfg, "base")
                tables_after_downgrade = set(
                    inspect(test_conn).get_table_names(schema=schema_name)
                )
                assert EXPECTED_TABLES.isdisjoint(tables_after_downgrade)
            finally:
                # Always restore session search_path before returning pooled connection.
                test_conn.rollback()
                test_conn.execute(text("SET search_path TO public"))
                test_conn.commit()
    finally:
        with engine.begin() as admin_conn:
            admin_conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
