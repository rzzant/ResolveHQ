# ResolveHQ — Day 4 Interview Notes (25 Questions)

25 interview-ready Q&As grounded in ResolveHQ's ticket management implementation.

---

### 1. Why separate routers, schemas, services, and models in a CRUD architecture?
Each layer has a single responsibility: **routers** handle HTTP parsing/status codes, **schemas** validate inputs and filter outputs, **services** hold business rules/transactions/locking, and **models** map tables. This makes business rules testable without HTTP, keeps endpoints concise, and prevents duplicated checks across routes.

### 2. What makes a REST API well-designed?
Resource-oriented plural nouns (`/api/v1/tickets`), proper HTTP methods (`POST`, `GET`, `PATCH`, `DELETE`), accurate status codes (`201`, `200`, `204`, `400`, `401`, `403`, `404`, `409`, `422`), consistent response envelopes (`TicketListResponse`), and versioned prefixes (`/api/v1`).

### 3. Why use `PATCH` instead of `PUT` for ticket updates and assignment?
`PUT` implies replacing the *entire* resource representation. `PATCH` applies a **partial** update — such as changing only `priority` or assigning an `agent_id` — which fits ResolveHQ's field-level update rules and avoids accidentally clearing omitted fields.

### 4. Give ResolveHQ examples of `400`, `401`, `403`, `404`, `409`, and `422`.
- **`400`:** Assigning a ticket to a user whose role is `customer` instead of `agent`.
- **`401`:** Calling `/api/v1/tickets` without a valid JWT.
- **`403`:** A `customer` trying to create an assignment or resolve an `in_progress` ticket.
- **`404`:** Fetching a nonexistent, archived, or another customer's private ticket.
- **`409`:** Stale `expected_version`, invalid state transition (`open -> resolved`), or editing a closed ticket as a customer.
- **`422`:** Missing required field, `limit=101`, or sending forbidden extra fields (`created_by_id`, `version`).

### 5. How does Pydantic's `model_fields_set` prevent subtle `PATCH` bugs?
When updating `category_id`, omitting the key means "don't change it," while passing `{"category_id": null}` means "clear it." Checking `"category_id" in payload.model_fields_set` distinguishes those two cases cleanly.

### 6. Why are `created_by_id`, `assigned_to_id`, `team_id`, and `version` forbidden in `TicketCreate`/`TicketUpdate`?
To prevent **mass assignment** and spoofing. A customer must never create a ticket claiming another user is the creator, reassign a ticket to another team, or overwrite the optimistic-lock `version` counter. `ConfigDict(extra="forbid")` rejects those fields with `422`.

### 7. Why enforce pagination (`limit=20`, max `100`) on `GET /api/v1/tickets`?
Returning an unbounded list can exhaust memory, blow up DB I/O, slow down serialization, and make clients time out as the `tickets` table grows. Capping `limit <= 100` bounds per-request cost.

### 8. Offset pagination vs. cursor (keyset) pagination — what's the trade-off?
- **Offset (`LIMIT 20 OFFSET 40`):** Simple to implement and supports jumping to page N, **but** PostgreSQL still scans and discards the skipped rows (slow at high offsets) and concurrent inserts can shift rows between pages.
- **Cursor (`WHERE (created_at, id) < (:ts, :id) LIMIT 20`):** Fast at any depth using an index and stable under concurrent inserts, **but** cannot easily jump to arbitrary page numbers.
ResolveHQ uses offset pagination now for simplicity and clarity, with deterministic `id` tie-breaking.

### 9. Why apply role-based visibility inside SQL instead of filtering in Python?
Loading every ticket into Python wastes memory, leaks performance as data grows, and makes `total` pagination counts wrong. Pushing `WHERE created_by_id = ...` / `assigned_to_id = ...` / `team_id = ...` into SQL lets PostgreSQL use indexes and compute exact `COUNT(*)` totals efficiently.

### 10. How did ResolveHQ avoid the N+1 query problem on `GET /api/v1/tickets`?
Serializing `TicketResponse` reads `created_by`, `assigned_to`, `team`, and `category`. With default lazy loading, fetching 20 tickets would fire up to `1 + 20 * 4 = 81` queries. Using `joinedload(...)` loads all four relationships in the same SQL query.

### 11. When should you prefer `joinedload()` vs. `selectinload()`?
- **`joinedload()`:** Best for **many-to-one / one-to-one** relations (`Ticket.created_by`, `Ticket.team`, `Ticket.category`) because a SQL `LEFT OUTER JOIN` doesn't duplicate parent rows.
- **`selectinload()`:** Best for **one-to-many** collections (`Ticket.comments`, `Ticket.history`) to avoid Cartesian row explosion from joining large collections.

### 12. What is the difference between RBAC and object-level authorization?
- **RBAC (role-level):** Checks *can this role call this endpoint?* (e.g., only `manager` can call `PATCH /tickets/{id}/assign`).
- **Object-level authorization:** Checks *can this specific user access THIS specific record?* (e.g., a `customer` can call `GET /tickets/{id}`, but only for tickets where `created_by_id == current_user.id`).

### 13. What is an IDOR vulnerability, and how does ResolveHQ prevent it?
**IDOR (Insecure Direct Object Reference)** happens when a user guesses another user's resource ID (like `GET /api/v1/tickets/42`) and accesses it because the server only checked authentication, not ownership. ResolveHQ scopes every lookup by role + ownership/assignment/team in SQL and returns **`404 Not Found`** so callers cannot even confirm whether ticket #42 exists.

### 14. Why must ticket assignment and its `TicketHistory` insert happen in one transaction?
If the ticket update committed and the history insert failed afterward, the DB would be in an inconsistent state (ticket assigned with no audit record). Putting both writes in one transaction before `db.commit()` guarantees **all-or-nothing** consistency via `db.rollback()`.

### 15. Define atomicity (the "A" in ACID) with a ResolveHQ example.
Atomicity means a group of database operations behaves as a single indivisible unit: either every step succeeds and commits, or every step is rolled back. In `test_assignment_rolls_back_if_history_insert_fails`, forcing `TicketHistory(...)` to raise leaves `status='open'`, `assigned_to_id=NULL`, and `version=1`.

### 16. Why keep `ticket_history` append-only?
Audit logs exist to prove what happened, when, and by whom. Editing or deleting history rows destroys accountability and breaks incident investigations. Each change appends a new row recording `actor_id`, `action`, `field_name`, `old_value`, `new_value`, and `created_at`.

### 17. Why use an explicit state machine for ticket statuses instead of free-form string updates?
An explicit dictionary (`ALLOWED_TRANSITIONS`) makes legal paths and role permissions visible in one place, prevents impossible states (like jumping from `open` directly to `closed`), eliminates scattered `if/elif` checks, and cleanly separates `409 Conflict` (illegal edge) from `403 Forbidden` (unauthorized role).

### 18. What is optimistic locking, and how does ResolveHQ implement it?
Instead of locking rows while a user thinks (pessimistic locking), every row carries a `version` integer. The client sends back `expected_version`, and our `UPDATE` checks `WHERE id = :id AND version = :expected_version` while setting `version = version + 1`. If `0` rows match, someone else modified the ticket first and we return `409 Conflict`.

### 19. What is the "lost update" problem?
Agent A reads ticket #1 (`priority=low, version=1`). Agent B reads ticket #1 (`priority=low, version=1`). Agent A saves `priority=high`. Without locking, Agent B then saves `priority=urgent`, silently overwriting Agent A's change without ever seeing it. Optimistic locking rejects Agent B's stale `expected_version=1` with `409 Conflict`.

### 20. Which indexes speed up ResolveHQ's ticket listing and workload queries?
- Single-column FK/filter indexes: `created_by_id`, `assigned_to_id`, `team_id`, `category_id`, `status`, `priority`, `deleted_at`.
- Composite indexes: `(status, priority)`, `(team_id, status)`, `(assigned_to_id, status)`, and `ticket_history(ticket_id, created_at)`.

### 21. How does ResolveHQ prevent SQL injection in title search (`?search=...`)?
All queries use SQLAlchemy parameterized statements (`ilike(pattern, escape="\\")`), so user input is passed as a bound parameter, never concatenated into raw SQL. In addition, `_escape_like()` escapes `%`, `_`, and `\` so users cannot inject unexpected wildcard patterns.

### 22. Why did we choose soft deletion (`deleted_at`) instead of hard `DELETE FROM tickets`?
Because `comments` and `ticket_history` have `ON DELETE CASCADE` FKs to `tickets`. Hard-deleting a ticket would silently erase its discussion thread and audit log. Setting `deleted_at` hides the ticket from normal API queries while preserving complete history for compliance and debugging.

### 23. Why return `404` instead of `403` when a customer requests another customer's ticket?
Returning `403` leaks the fact that ticket #42 *exists* (enumeration). Returning `404 Not Found` gives the exact same response whether the ticket is nonexistent, archived, or owned by someone else.

### 24. How should services communicate errors to FastAPI routers?
Services should raise meaningful **domain exceptions** (`TicketNotFoundError`, `TicketConflictError`, `TicketPermissionError`) instead of `HTTPException`. That keeps services reusable outside HTTP (e.g., background workers, CLI scripts) while letting routers map exceptions consistently to HTTP status codes.

### 25. Why test optimistic locking with two independent database sessions?
Using a single session with a mock or sequential fixture wouldn't prove real database-level visibility and conditional `UPDATE` behavior across transactions. Opening two separate `SessionLocal()` connections in `test_optimistic_locking_rejects_stale_concurrent_updates_two_sessions` verifies that PostgreSQL commits `version=2` from Session 1 and rejects Session 2's stale `expected_version=1`.
