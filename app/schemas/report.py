from pydantic import BaseModel


class AgentWorkloadResponse(BaseModel):
    agent_id: int
    agent_name: str
    team_id: int | None
    open_count: int
    assigned_count: int
    in_progress_count: int
    resolved_count: int
    total_active_count: int


class TeamWorkloadResponse(BaseModel):
    team_id: int
    items: list[AgentWorkloadResponse]
