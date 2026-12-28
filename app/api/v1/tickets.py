from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_customer, require_manager
from app.db.session import get_db
from app.models.enums import TicketPriority, TicketStatus
from app.models.user import User
from app.schemas.ticket import (
    TicketAssign,
    TicketCreate,
    TicketHistoryResponse,
    TicketListResponse,
    TicketResponse,
    TicketUpdate,
)
from app.services.ticket_service import (
    AgentNotFoundError,
    CategoryNotFoundError,
    TicketBadRequestError,
    TicketConflictError,
    TicketNotFoundError,
    TicketPermissionError,
    archive_ticket,
    assign_ticket,
    create_ticket,
    get_ticket_for_user,
    list_ticket_history,
    list_tickets,
    update_ticket,
)
from app.services.ticket_workflow import (
    InvalidStatusTransitionError,
    TransitionNotPermittedError,
)

router = APIRouter(prefix="/tickets", tags=["tickets"])


@router.post(
    "",
    response_model=TicketResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Only customers can create tickets"},
        404: {"description": "Category not found"},
        409: {"description": "Category is inactive"},
        422: {"description": "Validation error or forbidden extra field"},
    },
)
def create_ticket_endpoint(
    payload: TicketCreate,
    current_user: User = Depends(require_customer),
    db: Session = Depends(get_db),
):
    try:
        return create_ticket(db, current_user, payload)
    except CategoryNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except TicketConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.get(
    "",
    response_model=TicketListResponse,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Unauthorized filter parameter"},
    },
)
def list_tickets_endpoint(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    status_filter: TicketStatus | None = Query(default=None, alias="status"),
    priority: TicketPriority | None = Query(default=None),
    category_id: int | None = Query(default=None, gt=0),
    assigned_to_id: int | None = Query(default=None, gt=0),
    overdue: bool | None = Query(default=None),
    search: str | None = Query(default=None, max_length=200),
    sort_by: Literal["created_at", "due_at"] = Query(default="created_at"),
    sort_order: Literal["asc", "desc"] = Query(default="desc"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TicketListResponse:
    try:
        items, total = list_tickets(
            db,
            current_user,
            limit=limit,
            offset=offset,
            status=status_filter,
            priority=priority,
            category_id=category_id,
            assigned_to_id=assigned_to_id,
            overdue=overdue,
            search=search,
            sort_by=sort_by,
            sort_order=sort_order,
        )
    except TicketPermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc

    return TicketListResponse(items=items, total=total, limit=limit, offset=offset)


@router.get(
    "/{ticket_id}",
    response_model=TicketResponse,
    responses={
        401: {"description": "Not authenticated"},
        404: {"description": "Ticket not found"},
    },
)
def get_ticket_endpoint(
    ticket_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return get_ticket_for_user(db, ticket_id, current_user)
    except TicketNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.get(
    "/{ticket_id}/history",
    response_model=list[TicketHistoryResponse],
    responses={
        401: {"description": "Not authenticated"},
        404: {"description": "Ticket not found"},
    },
)
def get_ticket_history_endpoint(
    ticket_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return list_ticket_history(db, ticket_id, current_user)
    except TicketNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.patch(
    "/{ticket_id}/assign",
    response_model=TicketResponse,
    responses={
        400: {"description": "Target user is not an agent"},
        401: {"description": "Not authenticated"},
        403: {"description": "Only managers can assign within their own team"},
        404: {"description": "Ticket or target agent not found"},
        409: {"description": "Invalid ticket status or stale version"},
    },
)
def assign_ticket_endpoint(
    ticket_id: int,
    payload: TicketAssign,
    manager: User = Depends(require_manager),
    db: Session = Depends(get_db),
):
    try:
        return assign_ticket(db, ticket_id, manager, payload)
    except (TicketNotFoundError, AgentNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except TicketBadRequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except TicketPermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    except TicketConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.patch(
    "/{ticket_id}",
    response_model=TicketResponse,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Role not permitted for requested transition"},
        404: {"description": "Ticket or category not found"},
        409: {"description": "Stale version, invalid transition, or non-open customer edit"},
        422: {"description": "Validation error or forbidden extra field"},
    },
)
def update_ticket_endpoint(
    ticket_id: int,
    payload: TicketUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return update_ticket(db, ticket_id, current_user, payload)
    except (TicketNotFoundError, CategoryNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except TransitionNotPermittedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    except (TicketConflictError, InvalidStatusTransitionError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.delete(
    "/{ticket_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Only managers can archive tickets in their team"},
        404: {"description": "Ticket not found"},
    },
)
def delete_ticket_endpoint(
    ticket_id: int,
    manager: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> Response:
    try:
        archive_ticket(db, ticket_id, manager)
    except TicketNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except TicketPermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
