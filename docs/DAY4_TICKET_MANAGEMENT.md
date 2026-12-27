# ResolveHQ — Day 4 Ticket Management

Architecture, access control, workflow, optimistic locking, and audit history for ResolveHQ's ticket management APIs.

---

## 1. Architecture

```mermaid
flowchart LR
    Client["Client / Swagger UI"] --> Router["app/api/v1/tickets.py\n(HTTP layer, status codes)"]
    Router --> Deps["app/api/deps.py\n(JWT AuthN & Role AuthZ)"]
    Router --> Schemas["app/schemas/ticket.py\n(Pydantic v2 validation & safe output)"]
    Router --> Service["app/services/ticket_service.py\n(DB queries, ownership, transactions, locking)"]
    Service --> Workflow["app/services/ticket_workflow.py\n(Explicit status state machine)"]
    Service --> DB["PostgreSQL 16\n(tickets, ticket_history, users, teams, categories)"]
```

Additive database migration applied: **`75394c782ad7`** (`add ticket deleted_at for soft delete`), preserving Day 2's applied migration `f976e33c2d6e` untouched.

---

## 2. Endpoint Reference (`/api/v1/tickets`)

| Method | Path | Permitted Roles | Purpose | Status Codes |
| --- | --- | --- | --- | --- |
| `POST` | `/api/v1/tickets` | `customer` | Create a new ticket (status `open`, version `1`, history `created`) | `201`, `401`, `403`, `404`, `422` |
| `GET` | `/api/v1/tickets` | All authenticated (scoped) | Paginated list with filter, title search, and `created_at` sort | `200`, `401`, `403`, `422` |
| `GET` | `/api/v1/tickets/{ticket_id}` | Scoped owner / assignee / team manager | Retrieve a single active ticket | `200`, `401`, `404` |
| `GET` | `/api/v1/tickets/{ticket_id}/history` | Same as retrieve | Retrieve ordered audit history rows | `200`, `401`, `404` |
| `PATCH` | `/api/v1/tickets/{ticket_id}/assign` | `manager` | Assign ticket to an active agent in the manager's team | `200`, `400`, `401`, `403`, `404`, `409` |
| `PATCH` | `/api/v1/tickets/{ticket_id}` | Scoped owner / assignee / team manager | Update fields and/or status with optimistic locking (`expected_version`) | `200`, `401`, `403`, `404`, `409`, `422` |
| `DELETE` | `/api/v1/tickets/{ticket_id}` | `manager` (same team) | Soft-delete (archive) ticket while preserving comments and history | `204`, `401`, `403`, `404` |

---

## 3. Role-Based & Object-Level Access Matrix

| Action | Customer | Agent | Manager |
| --- | --- | --- | --- |
| Create ticket | Own only (`201`) | Denied (`403`) | Denied (`403`) |
| List tickets | Own created tickets | Assigned to self | Tickets in own team |
| Filter by `assigned_to_id` | Denied (`403`) | Own ID only (`403` for others) | Allowed within own team |
| View ticket / history | Own created (`404` for others) | Assigned to self (`404` for others) | Own team (`404` for other teams) |
| Assign ticket | Denied (`403`) | Denied (`403`) | Same-team active `agent` only |
| Edit title/desc/priority/category | Own ticket **only while `open`** | Assigned ticket | Own team ticket |
| Transition status | `resolved|closed -> reopened` only | `assigned -> in_progress -> resolved` | All valid state-machine edges in own team |
| Archive (`DELETE`) | Denied (`403`) | Denied (`403`) | Own team ticket (`204`) |

Returning **`404 Not Found`** on inaccessible tickets prevents IDOR resource-existence enumeration.

---

## 4. Ticket Status State Machine

```mermaid
stateDiagram-v2
    [*] --> open
    open --> assigned : manager (assign)
    assigned --> in_progress : agent / manager
    assigned --> assigned : manager (reassign)
    in_progress --> resolved : agent / manager
    resolved --> closed : manager
    resolved --> reopened : customer / manager
    closed --> reopened : customer / manager
    reopened --> assigned : manager (assign)
```

Error distinction implemented in `app/services/ticket_workflow.py`:
- Edge does **not** exist in the graph → **`409 Conflict`** (`Invalid status transition...`).
- Edge exists, but caller's role is **not** permitted → **`403 Forbidden`** (`Role '...' cannot transition...`).

---

## 5. Assignment, Soft-Delete & Atomic Audit History

Every ticket mutation writes its `TicketHistory` record(s) in the **exact same database transaction**:
- `create_ticket`: `action="created"`, `field_name="status"`, `new_value="open"`
- `assign_ticket`: `action="assigned"`, `field_name="assigned_to_id"`, plus `action="status_changed"` when transitioning into `assigned`
- `update_ticket`: `priority_changed`, `status_changed`, `category_changed`, `updated` (for `title` / `description`)
- `archive_ticket`: `action="archived"`, `field_name="deleted_at"`

If inserting history fails, `db.rollback()` reverts the ticket update and `version` bump atomically (verified in `test_assignment_rolls_back_if_history_insert_fails`).

**Why soft delete instead of hard delete?**
`comments.ticket_id` and `ticket_history.ticket_id` use `ON DELETE CASCADE`. A hard `DELETE FROM tickets` would destroy audit trails and customer discussion history. Setting `deleted_at` removes the ticket from active API queries while keeping all rows intact in PostgreSQL.

---

## 6. Pagination, Filtering & Query Optimization

- Query parameters: `limit` (`1..100`, default `20`), `offset` (`>= 0`, default `0`), `status`, `priority`, `category_id`, `assigned_to_id`, `search` (case-insensitive substring on `title`, escaping `%`, `_`, `\`), `sort_order` (`asc` | `desc` on `created_at` with `id` tie-breaker).
- All visibility rules and filters execute in **PostgreSQL SQL** (never fetching all tickets into Python).
- `joinedload(Ticket.created_by)`, `joinedload(Ticket.assigned_to)`, `joinedload(Ticket.team)`, and `joinedload(Ticket.category)` prevent **N+1 queries** when serializing `TicketListResponse`.

---

## 7. Optimistic Locking

`TicketUpdate` requires `expected_version: int` (while forbidding clients from directly setting `version`). Updates execute a single conditional SQL statement:

```sql
UPDATE tickets
SET ..., version = version + 1, updated_at = now()
WHERE id = :ticket_id
  AND deleted_at IS NULL
  AND version = :expected_version
RETURNING id;
```

- If **1 row** is updated: `TicketHistory` rows are inserted and committed together.
- If **0 rows** match: the transaction rolls back and the API returns **`409 Conflict`**.
- Verified with two **independent** PostgreSQL sessions (`test_optimistic_locking_rejects_stale_concurrent_updates_two_sessions`).

---

## 8. Known Limitations

- Offset pagination can slow down at very deep offsets (documented tradeoff vs. cursor pagination in Day 4 interview notes).
- Unassigned intake tickets (`team_id IS NULL`) can be assigned by any manager with a team; a future enhancement can add an admin triage role or team-routing rules.
- Comments endpoints, workload reporting endpoints, and team/category management APIs are intentionally deferred to later days.
