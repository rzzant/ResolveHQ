from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

from app.models.enums import TicketPriority, TicketStatus
from app.schemas.user import UserPublicResponse
from app.services.ticket_sla import is_ticket_overdue


class TeamSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class CategorySummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class TicketCreate(BaseModel):
    # Forbid extra fields so clients cannot supply created_by_id, assigned_to_id,
    # team_id, status, or version during creation.
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=5, max_length=5000)
    category_id: int | None = Field(default=None, gt=0)
    priority: TicketPriority = TicketPriority.MEDIUM

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 3:
            raise ValueError("Title must contain at least 3 non-space characters.")
        return stripped

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 5:
            raise ValueError(
                "Description must contain at least 5 non-space characters."
            )
        return stripped


class TicketUpdate(BaseModel):
    # expected_version is the client's concurrency token; protected fields like
    # version, created_by_id, assigned_to_id, and team_id are strictly forbidden.
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    title: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, min_length=5, max_length=5000)
    priority: TicketPriority | None = None
    category_id: int | None = Field(default=None, gt=0)
    status: TicketStatus | None = None

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if len(stripped) < 3:
            raise ValueError("Title must contain at least 3 non-space characters.")
        return stripped

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if len(stripped) < 5:
            raise ValueError(
                "Description must contain at least 5 non-space characters."
            )
        return stripped


class TicketAssign(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: int = Field(gt=0)
    expected_version: int | None = Field(default=None, ge=1)


class TicketHistoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ticket_id: int
    actor_id: int
    action: str
    field_name: str | None
    old_value: str | None
    new_value: str | None
    created_at: datetime

    @computed_field
    @property
    def changed_by(self) -> int:
        return self.actor_id


class TicketResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    description: str
    status: TicketStatus
    priority: TicketPriority
    version: int
    due_at: datetime | None
    created_by: UserPublicResponse
    assigned_to: UserPublicResponse | None
    team: TeamSummary | None
    category: CategorySummary | None
    created_at: datetime
    updated_at: datetime

    @computed_field
    @property
    def is_overdue(self) -> bool:
        return is_ticket_overdue(self.due_at, self.status)


class TicketListResponse(BaseModel):
    items: list[TicketResponse]
    total: int
    limit: int
    offset: int
