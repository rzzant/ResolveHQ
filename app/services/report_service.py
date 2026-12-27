from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app.core.cache import (
    agent_workload_cache_key,
    cache_get_json,
    cache_set_json,
    get_team_workload_version,
    team_workload_cache_key,
)
from app.models.enums import TicketStatus, UserRole
from app.models.ticket import Ticket
from app.models.user import User
from app.schemas.report import AgentWorkloadResponse, TeamWorkloadResponse


class ReportPermissionError(Exception):
    """Raised when a caller is not authorized to view the requested workload report."""


class ReportAgentNotFoundError(Exception):
    """Raised when the requested agent does not exist or is not an active agent."""


def _workload_aggregate_columns():
    # Conditional SQL aggregation counts every status in one query per report.
    return (
        User.id.label("agent_id"),
        User.full_name.label("agent_name"),
        User.team_id.label("team_id"),
        func.coalesce(
            func.sum(
                case(
                    (
                        Ticket.status.in_(
                            (TicketStatus.OPEN, TicketStatus.REOPENED)
                        ),
                        1,
                    ),
                    else_=0,
                )
            ),
            0,
        ).label("open_count"),
        func.coalesce(
            func.sum(case((Ticket.status == TicketStatus.ASSIGNED, 1), else_=0)),
            0,
        ).label("assigned_count"),
        func.coalesce(
            func.sum(case((Ticket.status == TicketStatus.IN_PROGRESS, 1), else_=0)),
            0,
        ).label("in_progress_count"),
        func.coalesce(
            func.sum(case((Ticket.status == TicketStatus.RESOLVED, 1), else_=0)),
            0,
        ).label("resolved_count"),
        func.coalesce(
            func.sum(
                case(
                    (
                        and_(
                            Ticket.id.is_not(None),
                            Ticket.status != TicketStatus.CLOSED,
                        ),
                        1,
                    ),
                    else_=0,
                )
            ),
            0,
        ).label("total_active_count"),
    )


def _row_to_workload(row) -> AgentWorkloadResponse:
    return AgentWorkloadResponse(
        agent_id=row.agent_id,
        agent_name=row.agent_name,
        team_id=row.team_id,
        open_count=int(row.open_count),
        assigned_count=int(row.assigned_count),
        in_progress_count=int(row.in_progress_count),
        resolved_count=int(row.resolved_count),
        total_active_count=int(row.total_active_count),
    )


def get_team_workload(db: Session, manager: User) -> TeamWorkloadResponse:
    # Authorization always runs BEFORE reading from Redis cache.
    if manager.team_id is None:
        raise ReportPermissionError("Manager is not assigned to a team.")

    version = get_team_workload_version(manager.team_id)
    cache_key = (
        team_workload_cache_key(manager.team_id, version)
        if version is not None
        else None
    )
    if cache_key is not None:
        cached = cache_get_json(cache_key)
        if cached is not None:
            return TeamWorkloadResponse.model_validate(cached)

    # Put deleted_at IS NULL in the LEFT OUTER JOIN ON clause (not WHERE) so
    # agents with zero tickets or only archived tickets still appear with 0 counts.
    stmt = (
        select(*_workload_aggregate_columns())
        .select_from(User)
        .outerjoin(
            Ticket,
            and_(
                Ticket.assigned_to_id == User.id,
                Ticket.deleted_at.is_(None),
            ),
        )
        .where(
            User.role == UserRole.AGENT,
            User.is_active.is_(True),
            User.team_id == manager.team_id,
        )
        .group_by(User.id, User.full_name, User.team_id)
        .order_by(User.id)
    )
    rows = db.execute(stmt).all()
    response = TeamWorkloadResponse(
        team_id=manager.team_id,
        items=[_row_to_workload(r) for r in rows],
    )
    if cache_key is not None:
        cache_set_json(cache_key, response.model_dump())
    return response


def get_agent_workload(
    db: Session,
    agent_id: int,
    current_user: User,
) -> AgentWorkloadResponse:
    # Authorization always runs BEFORE reading from Redis cache.
    if current_user.role == UserRole.CUSTOMER:
        raise ReportPermissionError("Customers cannot access workload reports.")

    if current_user.role == UserRole.AGENT and current_user.id != agent_id:
        raise ReportPermissionError("Agents can only view their own workload report.")

    # Verify target agent & team scope from DB first so unauthorized callers
    # never touch or infer another team's cached workload.
    target_agent = db.execute(
        select(User.id, User.full_name, User.team_id).where(
            User.id == agent_id,
            User.role == UserRole.AGENT,
            User.is_active.is_(True),
        )
    ).one_or_none()
    if target_agent is None:
        raise ReportAgentNotFoundError("Agent not found.")

    if current_user.role == UserRole.MANAGER:
        if current_user.team_id is None or target_agent.team_id != current_user.team_id:
            raise ReportPermissionError(
                "Managers can only view workload for agents in their own team."
            )

    version = (
        get_team_workload_version(target_agent.team_id)
        if target_agent.team_id is not None
        else 0
    )
    cache_key = (
        agent_workload_cache_key(target_agent.team_id, target_agent.id, version)
        if version is not None
        else None
    )
    if cache_key is not None:
        cached = cache_get_json(cache_key)
        if cached is not None:
            return AgentWorkloadResponse.model_validate(cached)

    stmt = (
        select(*_workload_aggregate_columns())
        .select_from(User)
        .outerjoin(
            Ticket,
            and_(
                Ticket.assigned_to_id == User.id,
                Ticket.deleted_at.is_(None),
            ),
        )
        .where(
            User.id == agent_id,
            User.role == UserRole.AGENT,
            User.is_active.is_(True),
        )
        .group_by(User.id, User.full_name, User.team_id)
    )
    row = db.execute(stmt).one()
    response = _row_to_workload(row)
    if cache_key is not None:
        cache_set_json(cache_key, response.model_dump())
    return response
