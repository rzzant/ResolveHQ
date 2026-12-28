# ResolveHQ

ResolveHQ is a full-stack customer support ticket desk built with **FastAPI, PostgreSQL 16, SQLAlchemy 2.x, Alembic, Pydantic v2, Redis 7**, and a compact **React + TypeScript + Tailwind CSS** UI for all three roles (`customer`, `agent`, `manager`).

It focuses on clean layered architecture, real object-level authorization, transactional audit history, optimistic locking (`409 Conflict`), SLA deadlines, SQL workload reporting, Dockerized dev/prod builds, and CI.

---

## Quick Start (Fresh Clone)

### 1. Configure environment
```bash
cp .env.example .env
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
# Set JWT_SECRET_KEY in .env (and keep CORS_ORIGINS=http://localhost:5173 for local UI)
```

### 2. Start PostgreSQL, Redis & FastAPI
```bash
docker compose up --build -d
docker compose exec -T api alembic upgrade head
```

### 3. Load safe demo seed data (optional, idempotent)
```bash
docker compose exec -T api python -m scripts.seed
```
Demo accounts created (default local password `DemoPass123`, overridable via `DEMO_SEED_PASSWORD`; script refuses to run when `APP_ENV=production`):
- **Manager:** `manager@resolvehq.demo`
- **Agents:** `agent1@resolvehq.demo`, `agent2@resolvehq.demo`
- **Customers:** `customer1@resolvehq.demo`, `customer2@resolvehq.demo`

### 4. Start the React UI
```bash
cd frontend
npm install
npm run dev
```
Open **http://localhost:5173** (API docs at **http://localhost:8001/docs**).

| Service | Host URL | Internal Docker Address |
| --- | --- | --- |
| React UI (Vite) | `http://localhost:5173` | — |
| FastAPI API | `http://localhost:8001` | `api:8000` |
| PostgreSQL 16 | `localhost:5433` | `db:5432` |
| Redis 7 | `localhost:6380` | `redis:6379` |

---

## ER Diagram

```mermaid
erDiagram
    TEAMS ||--o{ USERS : "has members"
    TEAMS ||--o{ TICKETS : "owns"
    CATEGORIES ||--o{ TICKETS : "classifies"
    USERS ||--o{ TICKETS : "creates (created_by_id)"
    USERS o|--o{ TICKETS : "assigned (assigned_to_id)"
    TICKETS ||--o{ COMMENTS : "has"
    USERS ||--o{ COMMENTS : "authors"
    TICKETS ||--o{ TICKET_HISTORY : "tracks"
    USERS ||--o{ TICKET_HISTORY : "acts (actor_id / changed_by)"

    TEAMS { int id PK; varchar name UK; varchar description }
    USERS { int id PK; varchar email UK; varchar full_name; varchar password_hash; varchar role; bool is_active; int team_id FK }
    CATEGORIES { int id PK; varchar name UK; varchar description; bool is_active }
    TICKETS { int id PK; varchar title; text description; varchar status; varchar priority; int version; timestamptz due_at; timestamptz deleted_at; int created_by_id FK; int assigned_to_id FK; int team_id FK; int category_id FK }
    COMMENTS { int id PK; int ticket_id FK; int author_id FK; text body }
    TICKET_HISTORY { int id PK; int ticket_id FK; int actor_id FK; varchar action; varchar field_name; varchar old_value; varchar new_value; timestamptz created_at }
```

---

## Ticket Status Flow & Role Permissions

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

- Illegal transitions return **`409 Conflict`**.
- Valid edges attempted by an unauthorized role return **`403 Forbidden`**.
- **Who triages unassigned tickets:** Any `manager` assigned to a team sees unassigned intake tickets (`team_id IS NULL`) alongside their own team's tickets, and can claim/assign them into their team via `PATCH /api/v1/tickets/{id}/assign`. Once assigned to a team, other teams' managers can no longer see or modify them (`404` / `403`).

---

## SLA Policy by Priority

| Priority | SLA Window (from `created_at`) |
| --- | --- |
| `urgent` | 4 hours |
| `high` | 8 hours |
| `medium` | 24 hours |
| `low` | 72 hours |

- `due_at` is set on ticket creation and recalculated from `created_at` when priority changes (logging `sla_updated` in `ticket_history`).
- `is_overdue` is `true` when `due_at < now()` and status is not `resolved`/`closed`.
- Filter via `GET /api/v1/tickets?overdue=true|false` and sort via `sort_by=created_at|due_at&sort_order=asc|desc`.

---

## API Overview

- **Health:** `GET /health`, `GET /ready`
- **Auth (`/api/v1/auth`):** `POST /register` (always creates `customer`), `POST /login` (rate-limited, Argon2id + JWT), `GET /me`
- **Tickets (`/api/v1/tickets`):** `POST /`, `GET /` (search, filter, overdue, sort, pagination), `GET /{id}`, `GET /{id}/history` (`actor_id` & `changed_by`), `PATCH /{id}/assign`, `PATCH /{id}` (optimistic lock `expected_version`), `DELETE /{id}` (soft-delete archival)
- **Comments (`/api/v1/tickets/{id}/comments`):** `POST /`, `GET /`, `GET /{comment_id}`
- **Teams (`/api/v1/teams`):** `POST /`, `GET /`, `GET /{id}`, `PATCH /{id}`, `POST /{id}/members`, `DELETE /{id}/members/{user_id}`
- **Categories (`/api/v1/categories`):** `POST /`, `GET /` (active only), `GET /{id}`, `PATCH /{id}`, `DELETE /{id}` (sets `is_active=false`)
- **Reports (`/api/v1/reports`):** `GET /workload` (manager team), `GET /workload/{agent_id}` (manager own team / agent self)

---

## Testing, Linting & Smoke Checks

```bash
# Backend lint & tests (real PostgreSQL with rolled-back transactions)
docker compose exec -T api ruff check app tests scripts
docker compose exec -T api pytest -v

# Check migrations & drift
docker compose exec -T api alembic current
docker compose exec -T api alembic check

# Frontend type-check & production build
cd frontend && npm run build

# Non-destructive smoke test
SMOKE_BASE_URL=http://localhost:8001 python3 scripts/smoke_test.py
```

---

## Key Decisions

- **Sync SQLAlchemy 2.x + `psycopg` v3:** Straightforward sessions, migrations, and debugging.
- **Transactional append-only history:** Every ticket/comment change writes `ticket_history` before a single `commit()`; rollback keeps both atomic.
- **Soft delete & deactivation:** `tickets.deleted_at` and `categories.is_active` preserve comments, history, and historical references.
- **Optimistic locking:** `tickets.version` + conditional `UPDATE ... WHERE version = :expected_version` returns `409 Conflict` on stale writes.
- **Versioned Redis workload cache:** O(1) namespace version `INCR` after `commit()`, authz checked **before** cache read, graceful PostgreSQL fallback when Redis is down.
- **Standardized errors:** `{"error": {"code", "message", "request_id"}}` with `X-Request-ID` tracing and secret-free JSON logs.
- **Restricted CORS:** Disabled unless explicit `CORS_ORIGINS` are set; `*` is rejected in `APP_ENV=production`.
- **Multi-stage Dockerfile:** `production` is the default final stage (`334MB`, non-root `appuser`, no dev tools, dynamic `${PORT:-8000}`, `exec` for `SIGTERM`).

---

## Limitations

- Single-team-per-user (`User.team_id`): no multi-team managers or separate super-admin role.
- Refresh tokens / JWT revocation denylist not implemented (short 30-min expiry + live `is_active` check).
- Offset pagination degrades at very deep offsets (vs. cursor pagination).
- Fixed-window rate limiting allows brief boundary bursts (fails open if Redis is down).
- Free-tier Render PostgreSQL expires after 30 days, free Redis is volatile (25 MB), and free web service sleeps after 15 minutes idle.
- UI stores JWT in `localStorage` for simplicity in this local demo (production SPAs with stricter threat models prefer `HttpOnly` `SameSite` cookies).
- No formal penetration test, load benchmark, or automated UI E2E test suite (Playwright/Cypress) yet.

---

## Documentation

- Interview guide (request flow, permissions, transactions, locking, 20 Q&As): [INTERVIEW.md](INTERVIEW.md)
- Progress tracker: [PROGRESS.md](PROGRESS.md)
- Detailed day-by-day design & interview notes: [docs/](docs/)
