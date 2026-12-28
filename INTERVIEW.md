# ResolveHQ — Engineering Walkthrough & Interview Guide

A concise, code-grounded guide to how ResolveHQ handles requests, authorization, transactions, optimistic locking, SLA tracking, and caching — plus **20 likely backend interview questions**.

---

## 1. Request Flow (End to End)

```mermaid
flowchart LR
    UI["React + TS UI\n(frontend/src/api.ts)"] -->|Bearer JWT| MW["RequestLoggingMiddleware\n(app/core/middleware.py)"]
    MW --> CORS["CORSMiddleware\n(app/main.py)"]
    CORS --> Route["FastAPI Router\n(app/api/v1/*.py)"]
    Route --> Schema["Pydantic v2 Schema\n(app/schemas/*.py)"]
    Route --> Deps["AuthN / AuthZ Deps\n(app/api/deps.py)"]
    Route --> Svc["Service Layer\n(app/services/*.py)"]
    Svc --> DB["PostgreSQL 16\n(SQLAlchemy 2.x)"]
    Svc --> RD["Redis 7\n(cache & rate limit)"]
    Route -.error.-> Err["Exception Handlers\n(app/core/exceptions.py)"]
```

Step-by-step for `PATCH /api/v1/tickets/{ticket_id}`:
1. **`app/core/middleware.py`** validates or generates `X-Request-ID`, stores it in `request_id_var` (`ContextVar`), times the request, and logs structured JSON (`method`, `path`, `status_code`, `duration_ms`, `request_id`) — never headers, bodies, or tokens.
2. **`app/api/deps.py`** (`get_current_user`) extracts the Bearer token via `HTTPBearer(auto_error=False)`, verifies signature/claims/expiry in **`app/core/security.py`** (`decode_access_token`), and loads the active `User` row from PostgreSQL.
3. **`app/schemas/ticket.py`** (`TicketUpdate`) validates field lengths/enums, requires `expected_version`, and rejects protected fields (`version`, `created_by_id`, `assigned_to_id`, `team_id`) with `422` via `ConfigDict(extra="forbid")`.
4. **`app/services/ticket_service.py`** (`update_ticket`) enforces object-level visibility, checks customer-open edit rule, validates status transitions via **`app/services/ticket_workflow.py`**, recalculates SLA `due_at` via **`app/services/ticket_sla.py`** if priority changed, executes a conditional `UPDATE ... WHERE version = :expected_version`, inserts `TicketHistory` rows in the **same transaction**, commits, and invalidates the team's Redis workload cache namespace.
5. **`app/core/exceptions.py`** converts any HTTP, validation, or unhandled exception into `{"error": {"code", "message", "request_id"}}` without leaking SQL, raw validation `input` values, or stack traces.

---

## 2. Permissions & Authorization

Two distinct layers prevent both vertical and horizontal privilege escalation:

- **Role-level (RBAC)** — `app/api/deps.py`:
  - `require_customer`, `require_agent`, `require_manager`, `require_staff`, and generic `require_roles(*allowed)`.
  - Public signup (`app/services/auth_service.py`) always sets `role = UserRole.CUSTOMER`, and `UserRegister` forbids extra fields (`extra="forbid"`).
- **Object-level (SQL scoping)** — `app/services/ticket_service.py::_apply_visibility_scope`:
  - `customer`: `Ticket.created_by_id == current_user.id`
  - `agent`: `Ticket.assigned_to_id == current_user.id`
  - `manager`: `Ticket.team_id == current_user.team_id OR Ticket.team_id IS NULL` (sees own team **plus** unassigned intake tickets for triage!)
  - Inaccessible tickets return **`404 Not Found`** (not `403`) to prevent IDOR ID enumeration.
- **Comments** (`app/services/comment_service.py`) reuse `get_ticket_for_user()`, automatically blocking unauthorized users and archived tickets (`deleted_at IS NOT NULL`).
- **Workload reports** (`app/services/report_service.py`) run role and team checks **before** any Redis cache lookup.

---

## 3. Transactions & Audit History

- Every ticket mutation and its corresponding `TicketHistory` rows execute before a **single `db.commit()`** (`app/services/ticket_service.py`, `app/services/comment_service.py`).
- On any exception, `db.rollback()` reverts both the ticket mutation and the history rows atomically — tested explicitly in `tests/test_tickets.py::test_assignment_rolls_back_if_history_insert_fails`.
- `TicketHistory` (`app/models/ticket_history.py`) is **append-only** (has `created_at`, no `updated_at`). `TicketHistoryResponse` exposes both `actor_id` and computed `changed_by`.
- Ticket deletion (`DELETE /api/v1/tickets/{ticket_id}`) is a **soft delete** (`tickets.deleted_at`) so `comments` and `ticket_history` are never cascade-wiped.
- Category deletion (`DELETE /api/v1/categories/{category_id}`) sets `is_active = false`, rejecting inactive categories on new tickets (`409`) while keeping historical tickets readable.
- Redis cache invalidation (`invalidate_team_workload`) runs **after** `db.commit()` so DB locks are never held waiting on network I/O.

---

## 4. Optimistic Locking

- `tickets.version` (`INTEGER NOT NULL DEFAULT 1`, `CHECK (version >= 1)`) in `app/models/ticket.py`.
- `TicketUpdate` accepts `expected_version: int` (clients cannot set `version` directly).
- `update_ticket()` executes an atomic conditional statement:
  ```sql
  UPDATE tickets
  SET ..., version = version + 1, updated_at = now()
  WHERE id = :ticket_id
    AND deleted_at IS NULL
    AND version = :expected_version
  RETURNING id;
  ```
- If `0` rows match, the transaction rolls back and returns **`409 Conflict`**.
- Proven against two independent PostgreSQL sessions in `tests/test_tickets.py::test_optimistic_locking_rejects_stale_concurrent_updates_two_sessions`.

---

## 5. Key Supporting Files

| Concern | File(s) |
| --- | --- |
| Config & prod secret validation | `app/core/config.py` |
| Argon2id & PyJWT | `app/core/security.py` |
| Structured logs & request ID | `app/core/logging.py`, `app/core/middleware.py` |
| Unified error envelope | `app/core/exceptions.py` |
| Redis cache & invalidation | `app/core/cache.py`, `app/services/report_service.py` |
| Auth rate limiting | `app/core/rate_limit.py` |
| DB base, naming, sessions | `app/db/base.py`, `app/db/session.py` |
| State machine | `app/services/ticket_workflow.py` |
| SLA rules | `app/services/ticket_sla.py` |
| Demo seed | `scripts/seed.py` |
| Smoke test | `scripts/smoke_test.py` |
| React UI | `frontend/src/App.tsx`, `frontend/src/components/` |
| Migrations | `alembic/versions/` (`f976e33c2d6e` → `75394c782ad7` → `512ba0d11578` → `484f15c09087`) |

---

## 6. 20 Likely Interview Questions & Crisp Answers

1. **Walk me through what happens when a customer logs in and creates a ticket.**
   `POST /api/v1/auth/login` verifies the password with Argon2id (`app/core/security.py`), returns a signed HS256 JWT (`sub`, `role`, `type="access"`, `iat`, `exp`). On `POST /api/v1/tickets`, `get_current_user` validates the JWT and checks `user.is_active` in PostgreSQL, `require_customer` enforces role, `TicketCreate` rejects extra fields (`created_by_id`, `status`), and `create_ticket` sets `due_at` from priority SLA hours and inserts both `tickets` and `ticket_history` in one transaction.

2. **How do you prevent a customer from reading or editing another customer's ticket?**
   Every read/update applies `_apply_visibility_scope()` in SQL (`created_by_id == current_user.id` for customers, `assigned_to_id == current_user.id` for agents). Returning `404` instead of `403` prevents IDOR enumeration.

3. **Who triages unassigned tickets, and how does the query prevent cross-team leaks?**
   Managers with a team see `Ticket.team_id == manager.team_id OR Ticket.team_id IS NULL`. Once a manager assigns the ticket into their team, `team_id` is set to that team's ID, so other teams' managers immediately lose visibility (`404`) and assignment rights (`403`).

4. **Why is optimistic locking better than pessimistic row locks for a ticket desk?**
   Users spend seconds or minutes reading a ticket before saving. Holding `SELECT ... FOR UPDATE` across HTTP requests would exhaust DB connections and stall other users. Optimistic locking (`WHERE version = :expected_version`) holds no lock while users think and catches conflicts reliably with `409 Conflict`.

5. **How do you guarantee a ticket update and its history row never get out of sync?**
   Both the conditional `UPDATE tickets` and `db.add_all(history_entries)` run before a single `db.commit()`, with `db.rollback()` in the `except` block. If history insertion fails, the ticket change and version bump roll back together.

6. **How does your ticket state machine reject invalid transitions vs. unauthorized roles?**
   `ALLOWED_TRANSITIONS` in `app/services/ticket_workflow.py` maps `{current_status: {next_status: frozenset(roles)}}`. If an edge doesn't exist (e.g., `open -> resolved`), it raises `InvalidStatusTransitionError` (`409`). If the edge exists but the caller's role isn't in `permitted_roles` (e.g., agent closing a ticket), it raises `TransitionNotPermittedError` (`403`).

7. **How do SLA deadlines and the overdue filter work?**
   `SLA_HOURS_BY_PRIORITY` maps `urgent: 4h`, `high: 8h`, `medium: 24h`, `low: 72h`. `due_at` is stored on creation and recalculated from `created_at` whenever priority changes (logging `sla_updated` in history). `overdue=true` filters in SQL for `due_at < now() AND status NOT IN ('resolved', 'closed')` so resolved/closed tickets stop flagging as overdue.

8. **Why Argon2id instead of bcrypt or SHA-256?**
   SHA-256 is too fast and GPU-crackable. Argon2id (via `argon2-cffi`, OWASP-recommended) is memory-hard, resists GPU/ASIC brute force, and salts every password automatically.

9. **How do you stop privilege escalation on public registration?**
   Two layers: `UserRegister` uses `ConfigDict(extra="forbid")` (rejecting `"role": "manager"` with `422`), and `register_user()` hardcodes `role = UserRole.CUSTOMER` server-side.

10. **Why return `401` vs. `403`?**
    `401 Unauthorized` means missing, invalid, or expired authentication (who are you?). `403 Forbidden` means authenticated, but role/permissions disallow the action (not allowed).

11. **Why do you still query PostgreSQL in `get_current_user()` if the JWT signature is valid?**
    JWT signatures only prove authenticity at issuance time. Checking PostgreSQL ensures deactivated users (`is_active = false`) are blocked immediately and reads the user's current role/team instead of trusting stale claims.

12. **How do you avoid N+1 queries on ticket and comment listings?**
    `ticket_service.py` uses `joinedload()` for `created_by`, `assigned_to`, `team`, and `category`; `comment_service.py` uses `joinedload(Comment.author)`.

13. **Explain the SQL query behind the workload report — especially how zero-ticket agents stay visible.**
    `report_service.py` uses `LEFT OUTER JOIN tickets ON tickets.assigned_to_id = users.id AND tickets.deleted_at IS NULL` plus `SUM(CASE WHEN ... THEN 1 ELSE 0 END)` and `GROUP BY`. Putting `deleted_at IS NULL` in the `ON` clause (not `WHERE`) preserves idle agents with `0` counts.

14. **How does Redis cache invalidation avoid slow `KEYS *` scans?**
    Versioned namespace keys: `workload:team:{team_id}:ver`. Every team workload key embeds `v{ver}`. On ticket create/assign/status/archive, `invalidate_team_workload()` runs `INCR` in O(1). New reads miss on the new version and repopulate; old keys expire via their 60s TTL.

15. **What happens if Redis goes down in production?**
    With `REDIS_REQUIRED=false`, cache calls catch `(RedisError, OSError)` with 1s timeouts and fall back cleanly to PostgreSQL; auth rate limiting fails open so logins keep working; `/ready` stays `200` reporting `"redis": "unavailable"`.

16. **How does your rate limiter handle spoofed `X-Forwarded-For` headers?**
    It uses `request.client.host` by default and only reads `X-Forwarded-For` when `TRUST_PROXY_HEADERS=true` (behind a trusted proxy like Render/Nginx) and after validating IP syntax via `ipaddress.ip_address()`.

17. **Why soft-delete tickets and deactivate categories instead of hard-deleting them?**
    Hard-deleting a ticket would cascade-wipe `comments` and `ticket_history` audit rows. Hard-deleting a category would break historical tickets. Setting `tickets.deleted_at` and `categories.is_active = false` hides them from active workflows while preserving full auditability.

18. **Why use `VARCHAR + CHECK` constraints instead of PostgreSQL native `ENUM`s?**
    Native PG enums make dropping/renaming values painful in Alembic migrations. `VARCHAR + CHECK` (`native_enum=False, create_constraint=True`) enforces the exact same values at the DB level while staying easy to evolve.

19. **Why did Render fail on the first Docker build, and how did you fix it?**
    Docker builds the **last stage** when no `--target` is passed. `dev` had been placed after `production` and only copied `requirements.txt` (which referenced missing `requirements-prod.txt`). Moving `dev` before `production` and introducing a shared `runtime-base` stage made `production` the default stage (`334MB`, `appuser`, no dev tools) while keeping `target: dev` working for local Compose.

20. **How do your tests run real PostgreSQL constraints without polluting dev data?**
    `tests/conftest.py` wraps each test in an outer transaction with `join_transaction_mode="create_savepoint"` so `session.commit()` releases only a savepoint and teardown rolls everything back. The Alembic migration test runs `upgrade head` / `downgrade base` in a disposable schema and restores `SET search_path TO public` inside `try/finally` before returning the pooled connection.
