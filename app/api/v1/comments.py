from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.comment import CommentCreate, CommentListResponse, CommentResponse
from app.services.comment_service import (
    CommentNotFoundError,
    create_comment,
    get_comment,
    list_comments,
)
from app.services.ticket_service import TicketNotFoundError

router = APIRouter(prefix="/tickets/{ticket_id}/comments", tags=["comments"])


@router.post(
    "",
    response_model=CommentResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"description": "Not authenticated"},
        404: {"description": "Ticket not found, archived, or inaccessible"},
        422: {"description": "Validation error or forbidden extra field"},
    },
)
def create_comment_endpoint(
    ticket_id: int,
    payload: CommentCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return create_comment(db, ticket_id, current_user, payload)
    except TicketNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.get(
    "",
    response_model=CommentListResponse,
    responses={
        401: {"description": "Not authenticated"},
        404: {"description": "Ticket not found, archived, or inaccessible"},
    },
)
def list_comments_endpoint(
    ticket_id: int,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CommentListResponse:
    try:
        items, total = list_comments(
            db,
            ticket_id,
            current_user,
            limit=limit,
            offset=offset,
        )
    except TicketNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    return CommentListResponse(items=items, total=total, limit=limit, offset=offset)


@router.get(
    "/{comment_id}",
    response_model=CommentResponse,
    responses={
        401: {"description": "Not authenticated"},
        404: {"description": "Ticket or comment not found"},
    },
)
def get_comment_endpoint(
    ticket_id: int,
    comment_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return get_comment(db, ticket_id, comment_id, current_user)
    except (TicketNotFoundError, CommentNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
