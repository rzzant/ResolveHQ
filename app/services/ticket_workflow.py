from app.models.enums import TicketStatus, UserRole

# Explicit state machine: {current_status: {next_status: permitted_roles}}
ALLOWED_TRANSITIONS: dict[TicketStatus, dict[TicketStatus, frozenset[UserRole]]] = {
    TicketStatus.OPEN: {
        TicketStatus.ASSIGNED: frozenset({UserRole.MANAGER}),
    },
    TicketStatus.ASSIGNED: {
        TicketStatus.IN_PROGRESS: frozenset({UserRole.AGENT, UserRole.MANAGER}),
        TicketStatus.ASSIGNED: frozenset({UserRole.MANAGER}),  # reassignment
    },
    TicketStatus.IN_PROGRESS: {
        TicketStatus.RESOLVED: frozenset({UserRole.AGENT, UserRole.MANAGER}),
    },
    TicketStatus.RESOLVED: {
        TicketStatus.CLOSED: frozenset({UserRole.MANAGER}),
        TicketStatus.REOPENED: frozenset({UserRole.CUSTOMER, UserRole.MANAGER}),
    },
    TicketStatus.CLOSED: {
        TicketStatus.REOPENED: frozenset({UserRole.CUSTOMER, UserRole.MANAGER}),
    },
    TicketStatus.REOPENED: {
        TicketStatus.ASSIGNED: frozenset({UserRole.MANAGER}),
    },
}

ASSIGNABLE_STATUSES: frozenset[TicketStatus] = frozenset(
    {TicketStatus.OPEN, TicketStatus.ASSIGNED, TicketStatus.REOPENED}
)


class InvalidStatusTransitionError(Exception):
    """Raised when a status transition violates the ticket state machine (HTTP 409)."""


class TransitionNotPermittedError(Exception):
    """Raised when a role is not allowed to perform an otherwise valid transition (HTTP 403)."""


def validate_status_transition(
    current_status: TicketStatus,
    target_status: TicketStatus,
    actor_role: UserRole,
) -> None:
    if target_status == current_status:
        return

    allowed_next = ALLOWED_TRANSITIONS.get(current_status, {})
    permitted_roles = allowed_next.get(target_status)

    if permitted_roles is None:
        raise InvalidStatusTransitionError(
            f"Invalid status transition from '{current_status.value}' "
            f"to '{target_status.value}'."
        )

    if actor_role not in permitted_roles:
        raise TransitionNotPermittedError(
            f"Role '{actor_role.value}' cannot transition ticket from "
            f"'{current_status.value}' to '{target_status.value}'."
        )
