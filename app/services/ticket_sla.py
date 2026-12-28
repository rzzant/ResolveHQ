from datetime import datetime, timedelta, timezone

from app.models.enums import TicketPriority, TicketStatus

# SLA resolution target hours measured from ticket creation time.
SLA_HOURS_BY_PRIORITY: dict[TicketPriority, int] = {
    TicketPriority.URGENT: 4,
    TicketPriority.HIGH: 8,
    TicketPriority.MEDIUM: 24,
    TicketPriority.LOW: 72,
}

# Once a ticket is resolved or closed, the SLA clock stops counting as overdue.
TERMINAL_SLA_STATUSES: frozenset[TicketStatus] = frozenset(
    {TicketStatus.RESOLVED, TicketStatus.CLOSED}
)


def calculate_due_at(
    priority: TicketPriority,
    base_time: datetime | None = None,
) -> datetime:
    start = base_time if base_time is not None else datetime.now(timezone.utc)
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    return start + timedelta(hours=SLA_HOURS_BY_PRIORITY[priority])


def is_ticket_overdue(
    due_at: datetime | None,
    status: TicketStatus,
    now: datetime | None = None,
) -> bool:
    if due_at is None or status in TERMINAL_SLA_STATUSES:
        return False
    current = now if now is not None else datetime.now(timezone.utc)
    deadline = due_at if due_at.tzinfo is not None else due_at.replace(tzinfo=timezone.utc)
    return deadline < current
