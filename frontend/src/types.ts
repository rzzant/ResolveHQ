export type UserRole = "customer" | "agent" | "manager";
export type TicketStatus =
  | "open"
  | "assigned"
  | "in_progress"
  | "resolved"
  | "closed"
  | "reopened";
export type TicketPriority = "low" | "medium" | "high" | "urgent";

export interface User {
  id: number;
  email: string;
  full_name: string;
  role: UserRole;
  is_active: boolean;
  team_id: number | null;
  created_at: string;
  updated_at: string;
}

export interface UserPublic {
  id: number;
  full_name: string;
  role: UserRole;
  team_id: number | null;
}

export interface Category {
  id: number;
  name: string;
  description: string | null;
  is_active: boolean;
}

export interface Team {
  id: number;
  name: string;
  description: string | null;
}

export interface TeamDetail extends Team {
  members: UserPublic[];
}

export interface Ticket {
  id: number;
  title: string;
  description: string;
  status: TicketStatus;
  priority: TicketPriority;
  version: number;
  due_at: string | null;
  is_overdue: boolean;
  created_by: UserPublic;
  assigned_to: UserPublic | null;
  team: { id: number; name: string } | null;
  category: { id: number; name: string } | null;
  created_at: string;
  updated_at: string;
}

export interface TicketListResponse {
  items: Ticket[];
  total: number;
  limit: number;
  offset: number;
}

export interface Comment {
  id: number;
  ticket_id: number;
  author: UserPublic;
  body: string;
  created_at: string;
}

export interface CommentListResponse {
  items: Comment[];
  total: number;
  limit: number;
  offset: number;
}

export interface TicketHistory {
  id: number;
  ticket_id: number;
  actor_id: number;
  changed_by: number;
  action: string;
  field_name: string | null;
  old_value: string | null;
  new_value: string | null;
  created_at: string;
}

export interface AgentWorkload {
  agent_id: number;
  agent_name: string;
  team_id: number | null;
  open_count: number;
  assigned_count: number;
  in_progress_count: number;
  resolved_count: number;
  total_active_count: number;
}

export interface TeamWorkload {
  team_id: number;
  items: AgentWorkload[];
}
