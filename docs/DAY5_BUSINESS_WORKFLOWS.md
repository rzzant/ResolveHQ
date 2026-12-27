# ResolveHQ — Day 5 Business Workflows

Architecture, authorization rules, SQL aggregation design, and endpoint reference for Comments, Team Management, Category Management, and Workload Reporting.

---

## 1. Comments Management (`/api/v1/tickets/{ticket_id}/comments`)

Nested under tickets because comments exist strictly within a ticket context.

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| `POST` | `/api/v1/tickets/{ticket_id}/comments` | Ticket owner, assigned agent, or ticket's team manager | Create comment + append `comment_added` history row atomically |
| `GET` | `/api/v1/tickets/{ticket_id}/comments` | Same | Chronological paginated list (`created_at ASC, id ASC`, `limit` 1–100 default `20`) |
| `GET` | `/api/v1/tickets/{ticket_id}/comments/{comment_id}` | Same | Retrieve a single comment belonging to the ticket |

Key rules:
- Reuses `get_ticket_for_user()` from `app/services/ticket_service.py` — zero duplicated visibility logic.
- Archived tickets (`deleted_at IS NOT NULL`) return `404 Not Found` and reject new comments.
- `CommentCreate` uses `ConfigDict(extra="forbid")` to reject author impersonation (`author_id`, `ticket_id`) with `422`.
- Blank/whitespace-only comments rejected with `422`.
- `CommentResponse` serializes `author` via `UserPublicResponse` (`id`, `full_name`, `role`, `team_id` — no `email`, no `password_hash`).
- `joinedload(Comment.author)` avoids N+1 queries when listing comments.

---

## 2. Team Management (`/api/v1/teams`)

**Database assumption preserved:** `User.team_id` remains a single nullable FK to `teams.id` (one-team-per-user). We did not introduce an unrequested many-to-many join table.

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| `POST` | `/api/v1/teams` | `manager` without a team (`team_id IS NULL`) | Create team and attach creating manager atomically (`201`, `403`, `409`) |
| `GET` | `/api/v1/teams` | Any authenticated user | List teams visible to caller (their own team, or `[]`) |
| `GET` | `/api/v1/teams/{team_id}` | Members of `team_id` only | Retrieve team details + active member list (`404` otherwise) |
| `PATCH` | `/api/v1/teams/{team_id}` | Manager of `team_id` only | Update `name` / `description` (`403`, `404`, `409`) |
| `POST` | `/api/v1/teams/{team_id}/members` | Manager of `team_id` only | Add unassigned active user (`403`, `404`, `409` duplicate / already in another team) |
| `DELETE` | `/api/v1/teams/{team_id}/members/{user_id}` | Manager of `team_id` only | Clear `user.team_id = NULL` (`204`, `400` if manager tries to remove self) |

Removing a member never deletes the user account or any historical tickets, comments, or audit entries.

---

## 3. Category Management (`/api/v1/categories`)

Additive migration applied: **`512ba0d11578`** (`add category is_active flag`), adding `categories.is_active` (`BOOLEAN NOT NULL DEFAULT true`, indexed).

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| `POST` | `/api/v1/categories` | `manager` | Create active category (`201`, `403`, `409` duplicate name) |
| `GET` | `/api/v1/categories` | Any authenticated user | List **active** categories ordered by name |
| `GET` | `/api/v1/categories/{category_id}` | Any authenticated user | Retrieve category by ID (includes `is_active`) |
| `PATCH` | `/api/v1/categories/{category_id}` | `manager` | Update `name` / `description` (`409` duplicate name) |
| `DELETE` | `/api/v1/categories/{category_id}` | `manager` | Soft-deactivate (`is_active = false`, `204`) |

Lifecycle guarantees:
- Deactivating a category never deletes or nulls out historical `tickets.category_id` references.
- `create_ticket()` and `update_ticket()` reject assigning an **inactive** category with **`409 Conflict`**.
- Historical tickets pointing to an inactive category remain fully readable via `GET /api/v1/tickets/{id}`.

---

## 4. Workload Reporting (`/api/v1/reports`)

Read-only SQL aggregation over non-archived assigned tickets.

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| `GET` | `/api/v1/reports/workload` | `manager` (must belong to a team) | Aggregated workload for all active agents in manager's team (including zero-ticket agents) |
| `GET` | `/api/v1/reports/workload/{agent_id}` | `manager` (same team) or `agent` (self only) | Aggregated workload for one active agent (`403` for customers / cross-team / other agents) |

Metric definitions:
- `open_count`: tickets in status `open` or `reopened`
- `assigned_count`: tickets in status `assigned`
- `in_progress_count`: tickets in status `in_progress`
- `resolved_count`: tickets in status `resolved`
- `total_active_count`: all non-archived assigned tickets excluding `closed`

### SQL Aggregation Pattern (`app/services/report_service.py`)

```sql
SELECT
  users.id AS agent_id,
  users.full_name AS agent_name,
  users.team_id,
  COALESCE(SUM(CASE WHEN tickets.status IN ('open', 'reopened') THEN 1 ELSE 0 END), 0) AS open_count,
  COALESCE(SUM(CASE WHEN tickets.status = 'assigned' THEN 1 ELSE 0 END), 0) AS assigned_count,
  COALESCE(SUM(CASE WHEN tickets.status = 'in_progress' THEN 1 ELSE 0 END), 0) AS in_progress_count,
  COALESCE(SUM(CASE WHEN tickets.status = 'resolved' THEN 1 ELSE 0 END), 0) AS resolved_count,
  COALESCE(SUM(CASE WHEN tickets.id IS NOT NULL AND tickets.status != 'closed' THEN 1 ELSE 0 END), 0) AS total_active_count
FROM users
LEFT OUTER JOIN tickets
  ON tickets.assigned_to_id = users.id
 AND tickets.deleted_at IS NULL
WHERE users.role = 'agent'
  AND users.is_active IS TRUE
  AND users.team_id = :manager_team_id
GROUP BY users.id, users.full_name, users.team_id
ORDER BY users.id;
```

**Why `tickets.deleted_at IS NULL` is in the `ON` clause (not `WHERE`):**
If it were placed in `WHERE`, rows where an agent has zero active tickets (producing `NULL` columns from the `LEFT JOIN`) would be filtered out, effectively turning the `LEFT OUTER JOIN` into an `INNER JOIN` and hiding idle agents.

**Index support:** Reuses Day 2's `ix_tickets_assigned_status (assigned_to_id, status)` and `ix_users_team_id` / `ix_users_role`. No speculative extra indexes were added without query-plan benchmarks.

---

## 5. Known Limitations

- One-team-per-user (`User.team_id`) means a manager cannot oversee multiple teams without introducing a separate `admin` role or join table.
- Comments are immutable (no edit/delete endpoints) to keep audit history simple and intact.
- Workload reports reflect live database state (no materialized views or caching layer yet).
- No benchmarks have been run yet on large datasets (query design relies on SQL aggregation and existing indexes).
