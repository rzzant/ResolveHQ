from sqlalchemy import asc, func, select
from sqlalchemy.orm import Session, joinedload

from app.models.comment import Comment
from app.models.ticket_history import TicketHistory
from app.models.user import User
from app.schemas.comment import CommentCreate
from app.services.ticket_service import get_ticket_for_user


class CommentNotFoundError(Exception):
    """Raised when a comment does not exist on the requested visible ticket."""


def create_comment(
    db: Session,
    ticket_id: int,
    current_user: User,
    payload: CommentCreate,
) -> Comment:
    # Reuses object-level visibility AND excludes soft-deleted/archived tickets.
    ticket = get_ticket_for_user(db, ticket_id, current_user)

    comment = Comment(
        ticket_id=ticket.id,
        author_id=current_user.id,
        body=payload.body,
    )
    db.add(comment)
    try:
        db.flush()
        db.add(
            TicketHistory(
                ticket_id=ticket.id,
                actor_id=current_user.id,
                action="comment_added",
                field_name="comment_id",
                old_value=None,
                new_value=str(comment.id),
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    stmt = (
        select(Comment)
        .options(joinedload(Comment.author))
        .where(Comment.id == comment.id)
    )
    return db.execute(stmt).scalar_one()


def list_comments(
    db: Session,
    ticket_id: int,
    current_user: User,
    *,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[Comment], int]:
    get_ticket_for_user(db, ticket_id, current_user)

    base_stmt = select(Comment).where(Comment.ticket_id == ticket_id)
    count_stmt = select(func.count()).select_from(base_stmt.subquery())
    total = int(db.execute(count_stmt).scalar_one())

    items_stmt = (
        base_stmt.options(joinedload(Comment.author))
        .order_by(asc(Comment.created_at), asc(Comment.id))
        .limit(limit)
        .offset(offset)
    )
    items = list(db.execute(items_stmt).scalars().all())
    return items, total


def get_comment(
    db: Session,
    ticket_id: int,
    comment_id: int,
    current_user: User,
) -> Comment:
    get_ticket_for_user(db, ticket_id, current_user)

    stmt = (
        select(Comment)
        .options(joinedload(Comment.author))
        .where(Comment.id == comment_id, Comment.ticket_id == ticket_id)
    )
    comment = db.execute(stmt).scalar_one_or_none()
    if comment is None:
        raise CommentNotFoundError("Comment not found.")
    return comment
