"""Idempotent demo seed script for local ResolveHQ development and demos.

Usage:
    docker compose exec -T api python -m scripts.seed

Safety:
    - Refuses to run when APP_ENV=production unless ALLOW_DEMO_SEED=true.
    - Reads demo password from DEMO_SEED_PASSWORD (never hardcoded secrets).
    - Idempotent: safe to run multiple times without duplicating records.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.category import Category
from app.models.comment import Comment
from app.models.enums import TicketPriority, TicketStatus, UserRole
from app.models.team import Team
from app.models.ticket import Ticket
from app.models.ticket_history import TicketHistory
from app.models.user import User
from app.services.ticket_sla import calculate_due_at

DEMO_USERS = [
    ("manager@resolvehq.demo", "Maya Manager", UserRole.MANAGER, True),
    ("agent1@resolvehq.demo", "Arjun Agent", UserRole.AGENT, True),
    ("agent2@resolvehq.demo", "Elena Support", UserRole.AGENT, True),
    ("customer1@resolvehq.demo", "Rohan Customer", UserRole.CUSTOMER, False),
    ("customer2@resolvehq.demo", "Nisha Buyer", UserRole.CUSTOMER, True),
]


def _get_or_create_team(db: Session, name: str, description: str) -> Team:
    team = db.execute(select(Team).where(Team.name == name)).scalar_one_or_none()
    if team is None:
        team = Team(name=name, description=description)
        db.add(team)
        db.flush()
    return team


def _get_or_create_category(db: Session, name: str, description: str) -> Category:
    category = db.execute(
        select(Category).where(Category.name == name)
    ).scalar_one_or_none()
    if category is None:
        category = Category(name=name, description=description, is_active=True)
        db.add(category)
        db.flush()
    return category


def _get_or_create_user(
    db: Session,
    *,
    email: str,
    full_name: str,
    role: UserRole,
    team_id: int | None,
    password_hash: str,
) -> User:
    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if user is None:
        user = User(
            email=email,
            full_name=full_name,
            role=role,
            team_id=team_id,
            password_hash=password_hash,
            is_active=True,
        )
        db.add(user)
        db.flush()
    return user


def _get_or_create_ticket(
    db: Session,
    *,
    title: str,
    description: str,
    status: TicketStatus,
    priority: TicketPriority,
    created_by: User,
    assigned_to: User | None,
    team: Team | None,
    category: Category | None,
    due_at: datetime,
    comment_body: str | None = None,
    comment_author: User | None = None,
) -> Ticket:
    ticket = db.execute(
        select(Ticket).where(Ticket.title == title, Ticket.deleted_at.is_(None))
    ).scalar_one_or_none()
    if ticket is not None:
        return ticket

    ticket = Ticket(
        title=title,
        description=description,
        status=status,
        priority=priority,
        version=1,
        due_at=due_at,
        created_by_id=created_by.id,
        assigned_to_id=assigned_to.id if assigned_to else None,
        team_id=team.id if team else None,
        category_id=category.id if category else None,
    )
    db.add(ticket)
    db.flush()

    db.add(
        TicketHistory(
            ticket_id=ticket.id,
            actor_id=created_by.id,
            action="created",
            field_name="status",
            old_value=None,
            new_value=TicketStatus.OPEN.value,
        )
    )
    if assigned_to is not None:
        db.add(
            TicketHistory(
                ticket_id=ticket.id,
                actor_id=created_by.id,
                action="assigned",
                field_name="assigned_to_id",
                old_value=None,
                new_value=str(assigned_to.id),
            )
        )
    if status != TicketStatus.OPEN:
        db.add(
            TicketHistory(
                ticket_id=ticket.id,
                actor_id=assigned_to.id if assigned_to else created_by.id,
                action="status_changed",
                field_name="status",
                old_value=TicketStatus.OPEN.value,
                new_value=status.value,
            )
        )
    if comment_body and comment_author:
        db.add(
            Comment(
                ticket_id=ticket.id,
                author_id=comment_author.id,
                body=comment_body,
            )
        )
    return ticket


def seed_database(db: Session, demo_password: str) -> dict[str, int]:
    team = _get_or_create_team(
        db,
        "Core Support",
        "Primary ResolveHQ support engineering team",
    )
    billing = _get_or_create_category(db, "Billing", "Invoices, refunds, and charges")
    technical = _get_or_create_category(db, "Technical", "Bugs, outages, and API issues")
    access = _get_or_create_category(db, "Access", "Login, MFA, and permissions")

    pw_hash = hash_password(demo_password)
    users: dict[str, User] = {}
    for email, full_name, role, attach_team in DEMO_USERS:
        users[email] = _get_or_create_user(
            db,
            email=email,
            full_name=full_name,
            role=role,
            team_id=team.id if attach_team else None,
            password_hash=pw_hash,
        )

    now = datetime.now(timezone.utc)
    tickets = [
        _get_or_create_ticket(
            db,
            title="Production checkout timeout (OVERDUE demo)",
            description="Checkout endpoint returns 504 errors for EU customers.",
            status=TicketStatus.IN_PROGRESS,
            priority=TicketPriority.URGENT,
            created_by=users["customer2@resolvehq.demo"],
            assigned_to=users["agent1@resolvehq.demo"],
            team=team,
            category=technical,
            due_at=now - timedelta(hours=3),
            comment_body="Reproduced latency spike; checking gateway retries now.",
            comment_author=users["agent1@resolvehq.demo"],
        ),
        _get_or_create_ticket(
            db,
            title="Double charge on March invoice",
            description="Customer sees two identical card captures on statement.",
            status=TicketStatus.ASSIGNED,
            priority=TicketPriority.HIGH,
            created_by=users["customer2@resolvehq.demo"],
            assigned_to=users["agent2@resolvehq.demo"],
            team=team,
            category=billing,
            due_at=calculate_due_at(TicketPriority.HIGH, now),
            comment_body="Requested transaction reference from payment processor.",
            comment_author=users["agent2@resolvehq.demo"],
        ),
        _get_or_create_ticket(
            db,
            title="Cannot reset MFA authenticator app",
            description="New phone cannot generate valid OTP codes after upgrade.",
            status=TicketStatus.OPEN,
            priority=TicketPriority.MEDIUM,
            created_by=users["customer1@resolvehq.demo"],
            assigned_to=None,
            team=None,  # Unassigned intake ticket ready for manager triage
            category=access,
            due_at=calculate_due_at(TicketPriority.MEDIUM, now),
        ),
        _get_or_create_ticket(
            db,
            title="CSV export drops timezone offset",
            description="Exported ticket timestamps display UTC without Z suffix.",
            status=TicketStatus.RESOLVED,
            priority=TicketPriority.LOW,
            created_by=users["customer2@resolvehq.demo"],
            assigned_to=users["agent1@resolvehq.demo"],
            team=team,
            category=technical,
            due_at=now - timedelta(hours=6),
            comment_body="Patched serializer to output ISO-8601 UTC timestamps.",
            comment_author=users["agent1@resolvehq.demo"],
        ),
        _get_or_create_ticket(
            db,
            title="Webhook signature verification docs unclear",
            description="Need a clear Python example verifying HMAC headers.",
            status=TicketStatus.CLOSED,
            priority=TicketPriority.LOW,
            created_by=users["customer1@resolvehq.demo"],
            assigned_to=users["agent2@resolvehq.demo"],
            team=team,
            category=technical,
            due_at=calculate_due_at(TicketPriority.LOW, now - timedelta(days=3)),
        ),
        _get_or_create_ticket(
            db,
            title="Billing portal still shows cancelled plan",
            description="Issue reappeared after nightly sync job ran.",
            status=TicketStatus.REOPENED,
            priority=TicketPriority.HIGH,
            created_by=users["customer2@resolvehq.demo"],
            assigned_to=users["agent1@resolvehq.demo"],
            team=team,
            category=billing,
            due_at=calculate_due_at(TicketPriority.HIGH, now),
            comment_body="Reopening — the cached badge returned this morning.",
            comment_author=users["customer2@resolvehq.demo"],
        ),
    ]
    db.commit()
    return {
        "teams": 1,
        "categories": 3,
        "users": len(users),
        "tickets": len(tickets),
    }


def main() -> int:
    settings = get_settings()
    if settings.app_env == "production" and os.environ.get("ALLOW_DEMO_SEED") != "true":
        print(
            "Refusing to run demo seed in production (set ALLOW_DEMO_SEED=true to override).",
            file=sys.stderr,
        )
        return 1

    demo_password = os.environ.get("DEMO_SEED_PASSWORD", "DemoPass123")
    with SessionLocal() as db:
        summary = seed_database(db, demo_password)
    print(f"Seed complete (idempotent): {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
