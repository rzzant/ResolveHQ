from datetime import datetime, timezone
from typing import Literal

from sqlalchemy import Select, asc, desc, false, func, or_, select, update
from sqlalchemy.orm import Session, joinedload

from app.core.cache import invalidate_team_workload
from app.models.category import Category
from app.models.enums import TicketPriority, TicketStatus, UserRole
from app.models.ticket import Ticket
from app.models.ticket_history import TicketHistory
from app.models.user import User
from app.schemas.ticket import TicketAssign, TicketCreate, TicketUpdate
from app.services.ticket_sla import TERMINAL_SLA_STATUSES, calculate_due_at
from app.services.ticket_workflow import (
    ASSIGNABLE_STATUSES,
    validate_status_transition,
)


class TicketNotFoundError(Exception):
    """Raised when a ticket does not exist, is archived, or is not visible to the caller."""


class CategoryNotFoundError(Exception):
    """Raised when a referenced category does not exist."""


class AgentNotFoundError(Exception):
    """Raised when a referenced target user does not exist or is inactive."""


class TicketBadRequestError(Exception):
    """Raised for invalid business inputs (e.g., assigning a non-agent user)."""


class TicketPermissionError(Exception):
    """Raised when an action violates role or team authorization rules."""


class TicketConflictError(Exception):
    """Raised on stale optimistic-lock version or invalid workflow state."""


def _ticket_load_options() -> tuple:
    # Eager-load related records to prevent N+1 queries during serialization.
    return (
        joinedload(Ticket.created_by),
        joinedload(Ticket.assigned_to),
        joinedload(Ticket.team),
        joinedload(Ticket.category),
    )


def _apply_visibility_scope(stmt: Select, current_user: User) -> Select:
    if current_user.role == UserRole.CUSTOMER:
        return stmt.where(Ticket.created_by_id == current_user.id)
    if current_user.role == UserRole.AGENT:
        return stmt.where(Ticket.assigned_to_id == current_user.id)
    if current_user.role == UserRole.MANAGER:
        if current_user.team_id is None:
            return stmt.where(false())
        # Managers see their own team's tickets plus unassigned intake tickets
        # (team_id IS NULL) so they can triage incoming requests into their team.
        return stmt.where(
            or_(Ticket.team_id == current_user.team_id, Ticket.team_id.is_(None))
        )
    return stmt.where(false())


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _ensure_category_exists(db: Session, category_id: int) -> None:
    category = db.get(Category, category_id)
    if category is None:
        raise CategoryNotFoundError("Category not found.")
    if not category.is_active:
        raise TicketConflictError(
            "Category is inactive and cannot be assigned to tickets."
        )


def _fetch_loaded_ticket(db: Session, ticket_id: int) -> Ticket:
    stmt = (
        select(Ticket)
        .options(*_ticket_load_options())
        .where(Ticket.id == ticket_id, Ticket.deleted_at.is_(None))
    )
    ticket = db.execute(stmt).scalar_one_or_none()
    if ticket is None:
        raise TicketNotFoundError("Ticket not found.")
    return ticket


def create_ticket(
    db: Session,
    current_user: User,
    payload: TicketCreate,
) -> Ticket:
    if payload.category_id is not None:
        _ensure_category_exists(db, payload.category_id)

    ticket = Ticket(
        title=payload.title,
        description=payload.description,
        priority=payload.priority,
        category_id=payload.category_id,
        status=TicketStatus.OPEN,
        version=1,
        due_at=calculate_due_at(payload.priority),
        created_by_id=current_user.id,
        assigned_to_id=None,
        team_id=current_user.team_id,
    )
    db.add(ticket)
    try:
        db.flush()
        db.add(
            TicketHistory(
                ticket_id=ticket.id,
                actor_id=current_user.id,
                action="created",
                field_name="status",
                old_value=None,
                new_value=TicketStatus.OPEN.value,
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    invalidate_team_workload(ticket.team_id)
    return _fetch_loaded_ticket(db, ticket.id)


def get_ticket_for_user(
    db: Session,
    ticket_id: int,
    current_user: User,
) -> Ticket:
    stmt = (
        select(Ticket)
        .options(*_ticket_load_options())
        .where(Ticket.id == ticket_id, Ticket.deleted_at.is_(None))
    )
    stmt = _apply_visibility_scope(stmt, current_user)
    ticket = db.execute(stmt).scalar_one_or_none()
    if ticket is None:
        raise TicketNotFoundError("Ticket not found.")
    return ticket


def list_tickets(
    db: Session,
    current_user: User,
    *,
    limit: int = 20,
    offset: int = 0,
    status: TicketStatus | None = None,
    priority: TicketPriority | None = None,
    category_id: int | None = None,
    assigned_to_id: int | None = None,
    overdue: bool | None = None,
    search: str | None = None,
    sort_by: Literal["created_at", "due_at"] = "created_at",
    sort_order: Literal["asc", "desc"] = "desc",
) -> tuple[list[Ticket], int]:
    if assigned_to_id is not None:
        if current_user.role == UserRole.CUSTOMER:
            raise TicketPermissionError(
                "Customers cannot filter tickets by assigned agent."
            )
        if (
            current_user.role == UserRole.AGENT
            and assigned_to_id != current_user.id
        ):
            raise TicketPermissionError(
                "Agents can only filter tickets assigned to themselves."
            )

    base_stmt = select(Ticket).where(Ticket.deleted_at.is_(None))
    base_stmt = _apply_visibility_scope(base_stmt, current_user)

    if status is not None:
        base_stmt = base_stmt.where(Ticket.status == status)
    if priority is not None:
        base_stmt = base_stmt.where(Ticket.priority == priority)
    if category_id is not None:
        base_stmt = base_stmt.where(Ticket.category_id == category_id)
    if assigned_to_id is not None:
        base_stmt = base_stmt.where(Ticket.assigned_to_id == assigned_to_id)
    if overdue is True:
        base_stmt = base_stmt.where(
            Ticket.due_at.is_not(None),
            Ticket.due_at < func.now(),
            Ticket.status.notin_(TERMINAL_SLA_STATUSES),
        )
    elif overdue is False:
        base_stmt = base_stmt.where(
            or_(
                Ticket.due_at.is_(None),
                Ticket.due_at >= func.now(),
                Ticket.status.in_(TERMINAL_SLA_STATUSES),
            )
        )
    if search is not None and search.strip():
        pattern = f"%{_escape_like(search.strip())}%"
        base_stmt = base_stmt.where(Ticket.title.ilike(pattern, escape="\\"))

    count_stmt = select(func.count()).select_from(base_stmt.subquery())
    total = int(db.execute(count_stmt).scalar_one())

    sort_col = Ticket.due_at if sort_by == "due_at" else Ticket.created_at
    order_expr = (
        asc(sort_col).nulls_last()
        if sort_order == "asc"
        else desc(sort_col).nulls_last()
    )
    tie_breaker = asc(Ticket.id) if sort_order == "asc" else desc(Ticket.id)

    items_stmt = (
        base_stmt.options(*_ticket_load_options())
        .order_by(order_expr, tie_breaker)
        .limit(limit)
        .offset(offset)
    )
    items = list(db.execute(items_stmt).scalars().all())
    return items, total


def assign_ticket(
    db: Session,
    ticket_id: int,
    manager: User,
    payload: TicketAssign,
) -> Ticket:
    if manager.team_id is None:
        raise TicketPermissionError("Manager is not assigned to a team.")

    ticket = db.execute(
        select(Ticket).where(Ticket.id == ticket_id, Ticket.deleted_at.is_(None))
    ).scalar_one_or_none()
    if ticket is None:
        raise TicketNotFoundError("Ticket not found.")

    if ticket.team_id is not None and ticket.team_id != manager.team_id:
        raise TicketPermissionError(
            "Managers cannot assign tickets belonging to another team."
        )

    agent = db.get(User, payload.agent_id)
    if agent is None or not agent.is_active:
        raise AgentNotFoundError("Target agent not found.")

    if agent.role != UserRole.AGENT:
        raise TicketBadRequestError("Target user must have the agent role.")

    if agent.team_id != manager.team_id:
        raise TicketPermissionError(
            "Cannot assign a ticket to an agent outside your team."
        )

    if ticket.status not in ASSIGNABLE_STATUSES:
        raise TicketConflictError(
            f"Cannot assign a ticket in status '{ticket.status.value}'."
        )

    old_agent_id = ticket.assigned_to_id
    old_status = ticket.status
    old_team_id = ticket.team_id
    expected_version = (
        payload.expected_version
        if payload.expected_version is not None
        else ticket.version
    )

    where_clauses = [
        Ticket.id == ticket_id,
        Ticket.deleted_at.is_(None),
        Ticket.version == expected_version,
        or_(Ticket.team_id.is_(None), Ticket.team_id == manager.team_id),
        Ticket.status.in_(ASSIGNABLE_STATUSES),
    ]

    update_stmt = (
        update(Ticket)
        .where(*where_clauses)
        .values(
            assigned_to_id=agent.id,
            team_id=agent.team_id,
            status=TicketStatus.ASSIGNED,
            version=Ticket.version + 1,
            updated_at=func.now(),
        )
        .returning(Ticket.id)
    )

    try:
        updated_id = db.execute(update_stmt).scalar_one_or_none()
        if updated_id is None:
            db.rollback()
            raise TicketConflictError(
                "Ticket was modified by another request. Please refresh and retry."
            )

        db.add(
            TicketHistory(
                ticket_id=ticket_id,
                actor_id=manager.id,
                action="assigned",
                field_name="assigned_to_id",
                old_value=str(old_agent_id) if old_agent_id is not None else None,
                new_value=str(agent.id),
            )
        )
        if old_status != TicketStatus.ASSIGNED:
            db.add(
                TicketHistory(
                    ticket_id=ticket_id,
                    actor_id=manager.id,
                    action="status_changed",
                    field_name="status",
                    old_value=old_status.value,
                    new_value=TicketStatus.ASSIGNED.value,
                )
            )
        db.commit()
    except Exception:
        db.rollback()
        raise

    invalidate_team_workload(old_team_id)
    if agent.team_id != old_team_id:
        invalidate_team_workload(agent.team_id)
    db.expire_all()
    return _fetch_loaded_ticket(db, ticket_id)


def update_ticket(
    db: Session,
    ticket_id: int,
    current_user: User,
    payload: TicketUpdate,
) -> Ticket:
    # Enforce object-level visibility before inspecting/modifying fields.
    ticket = get_ticket_for_user(db, ticket_id, current_user)
    provided = payload.model_fields_set

    non_status_fields = provided & {"title", "description", "priority", "category_id"}
    if (
        current_user.role == UserRole.CUSTOMER
        and non_status_fields
        and ticket.status != TicketStatus.OPEN
    ):
        raise TicketConflictError(
            "Customers can only edit ticket details while status is open."
        )

    changes: dict[str, object] = {}
    history_entries: list[TicketHistory] = []

    if "title" in provided and payload.title is not None and payload.title != ticket.title:
        changes["title"] = payload.title
        history_entries.append(
            TicketHistory(
                ticket_id=ticket.id,
                actor_id=current_user.id,
                action="updated",
                field_name="title",
                old_value=ticket.title,
                new_value=payload.title,
            )
        )

    if (
        "description" in provided
        and payload.description is not None
        and payload.description != ticket.description
    ):
        changes["description"] = payload.description
        history_entries.append(
            TicketHistory(
                ticket_id=ticket.id,
                actor_id=current_user.id,
                action="updated",
                field_name="description",
                old_value=None,
                new_value="updated",
            )
        )

    if (
        "priority" in provided
        and payload.priority is not None
        and payload.priority != ticket.priority
    ):
        changes["priority"] = payload.priority
        new_due_at = calculate_due_at(payload.priority, ticket.created_at)
        old_due_at = ticket.due_at
        changes["due_at"] = new_due_at
        history_entries.append(
            TicketHistory(
                ticket_id=ticket.id,
                actor_id=current_user.id,
                action="priority_changed",
                field_name="priority",
                old_value=ticket.priority.value,
                new_value=payload.priority.value,
            )
        )
        history_entries.append(
            TicketHistory(
                ticket_id=ticket.id,
                actor_id=current_user.id,
                action="sla_updated",
                field_name="due_at",
                old_value=old_due_at.isoformat() if old_due_at is not None else None,
                new_value=new_due_at.isoformat(),
            )
        )

    if "category_id" in provided and payload.category_id != ticket.category_id:
        if payload.category_id is not None:
            _ensure_category_exists(db, payload.category_id)
        changes["category_id"] = payload.category_id
        history_entries.append(
            TicketHistory(
                ticket_id=ticket.id,
                actor_id=current_user.id,
                action="category_changed",
                field_name="category_id",
                old_value=str(ticket.category_id)
                if ticket.category_id is not None
                else None,
                new_value=str(payload.category_id)
                if payload.category_id is not None
                else None,
            )
        )

    if "status" in provided and payload.status is not None and payload.status != ticket.status:
        validate_status_transition(
            ticket.status,
            payload.status,
            current_user.role,
        )
        changes["status"] = payload.status
        history_entries.append(
            TicketHistory(
                ticket_id=ticket.id,
                actor_id=current_user.id,
                action="status_changed",
                field_name="status",
                old_value=ticket.status.value,
                new_value=payload.status.value,
            )
        )

    if not changes:
        if ticket.version != payload.expected_version:
            raise TicketConflictError(
                "Ticket was modified by another request. Please refresh and retry."
            )
        return ticket

    update_stmt = (
        update(Ticket)
        .where(
            Ticket.id == ticket_id,
            Ticket.deleted_at.is_(None),
            Ticket.version == payload.expected_version,
        )
        .values(
            **changes,
            version=Ticket.version + 1,
            updated_at=func.now(),
        )
        .returning(Ticket.id)
    )

    try:
        updated_id = db.execute(update_stmt).scalar_one_or_none()
        if updated_id is None:
            db.rollback()
            raise TicketConflictError(
                "Ticket was modified by another request. Please refresh and retry."
            )

        db.add_all(history_entries)
        db.commit()
    except Exception:
        db.rollback()
        raise

    if "status" in changes:
        invalidate_team_workload(ticket.team_id)
    db.expire_all()
    return _fetch_loaded_ticket(db, ticket_id)


def archive_ticket(
    db: Session,
    ticket_id: int,
    manager: User,
) -> None:
    if manager.team_id is None:
        raise TicketPermissionError("Manager is not assigned to a team.")

    ticket = db.execute(
        select(Ticket).where(Ticket.id == ticket_id, Ticket.deleted_at.is_(None))
    ).scalar_one_or_none()
    if ticket is None:
        raise TicketNotFoundError("Ticket not found.")

    if ticket.team_id != manager.team_id:
        raise TicketPermissionError(
            "Managers can only archive tickets belonging to their team."
        )

    archived_at = datetime.now(timezone.utc)
    update_stmt = (
        update(Ticket)
        .where(Ticket.id == ticket_id, Ticket.deleted_at.is_(None))
        .values(
            deleted_at=archived_at,
            version=Ticket.version + 1,
            updated_at=func.now(),
        )
        .returning(Ticket.id)
    )

    try:
        updated_id = db.execute(update_stmt).scalar_one_or_none()
        if updated_id is None:
            db.rollback()
            raise TicketNotFoundError("Ticket not found.")

        db.add(
            TicketHistory(
                ticket_id=ticket_id,
                actor_id=manager.id,
                action="archived",
                field_name="deleted_at",
                old_value=None,
                new_value=archived_at.isoformat(),
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    invalidate_team_workload(ticket.team_id)


def list_ticket_history(
    db: Session,
    ticket_id: int,
    current_user: User,
) -> list[TicketHistory]:
    # Reuse object-level visibility so users cannot read another ticket's history.
    get_ticket_for_user(db, ticket_id, current_user)
    stmt = (
        select(TicketHistory)
        .where(TicketHistory.ticket_id == ticket_id)
        .order_by(asc(TicketHistory.created_at), asc(TicketHistory.id))
    )
    return list(db.execute(stmt).scalars().all())
