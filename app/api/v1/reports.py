from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_manager
from app.db.session import get_db
from app.models.user import User
from app.schemas.report import AgentWorkloadResponse, TeamWorkloadResponse
from app.services.report_service import (
    ReportAgentNotFoundError,
    ReportPermissionError,
    get_agent_workload,
    get_team_workload,
)

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get(
    "/workload",
    response_model=TeamWorkloadResponse,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Only managers with a team can view team workload"},
    },
)
def get_team_workload_endpoint(
    manager: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> TeamWorkloadResponse:
    try:
        return get_team_workload(db, manager)
    except ReportPermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc


@router.get(
    "/workload/{agent_id}",
    response_model=AgentWorkloadResponse,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Unauthorized workload report access"},
        404: {"description": "Agent not found"},
    },
)
def get_agent_workload_endpoint(
    agent_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentWorkloadResponse:
    try:
        return get_agent_workload(db, agent_id, current_user)
    except ReportPermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    except ReportAgentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
