# ResolveHQ

ResolveHQ is a customer support ticket management backend built with FastAPI, PostgreSQL, and SQLAlchemy 2.x. It is being developed incrementally with a focus on clean architecture, transactional integrity, role-based access control, and interview-ready engineering fundamentals.

> **Current Status:** Day 7 complete (Multi-stage production Dockerfile, `docker-compose.prod.yml`, Render blueprint `render.yaml`, Nginx TLS reference config, GitHub Actions release workflow, production smoke-test script, Day 7 deployment guide & interview notes).

## Technology Stack

- **API Framework:** FastAPI, Uvicorn
- **Database:** PostgreSQL 16 (`postgres:16-alpine`)
- **ORM & Driver:** SQLAlchemy 2.x (sync), `psycopg[binary]` v3
- **Migrations (upcoming):** Alembic
- **Validation & Settings:** Pydantic v2, `pydantic-settings`
- **Testing:** Pytest, `httpx` (via FastAPI `TestClient`)
- **Containers:** Docker, Docker Compose
- **Planned:** JWT auth, GitHub Actions CI, small React + TypeScript + Tailwind UI

## Prerequisites

- Docker Desktop (or Docker Engine with `docker compose` v2)
- Git
- *(Optional, for running tools outside Docker)* Python 3.13+ and a local virtual environment

## Environment Configuration

Copy the example file to create your local `.env`:

```bash
cp .env.example .env
```

Generate a strong local `JWT_SECRET_KEY`:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

Update `.env` with your local `POSTGRES_PASSWORD`, matching `DATABASE_URL`, and `JWT_SECRET_KEY`.

**Required environment variables:**
- `DATABASE_URL` — SQLAlchemy URL (use host `db` and port `5432` inside Docker Compose)
- `JWT_SECRET_KEY` — signing key for JWT tokens

**Optional environment variables (defaults in `app/core/config.py`):**
- `APP_NAME` (default: `ResolveHQ`)
- `APP_ENV` (default: `development`)
- `DEBUG` (default: `false`)
- `JWT_ALGORITHM` (default: `HS256`)
- `ACCESS_TOKEN_EXPIRE_MINUTES` (default: `30`)

> **Never commit `.env`.** It is ignored by both `.gitignore` and `.dockerignore`.

## Starting with Docker Compose

Validate the Compose configuration:

```bash
docker compose config --quiet
```

Build and start PostgreSQL and the FastAPI server:

```bash
docker compose up --build -d
```

Check container status (wait until `resolvehq-db-1` shows `(healthy)`):

```bash
docker compose ps
```

Stop containers without deleting database data (do **not** add `-v` unless you intend to wipe the volume):

```bash
docker compose stop
```

## API Endpoints

### Health & Readiness
- `GET /health` — liveness/basic DB check (`{"status":"ok","database":"connected"}` or `503`).
- `GET /ready` — readiness check verifying PostgreSQL and Redis (`200` when DB is up and Redis is optional/up; `503` if DB is down or `REDIS_REQUIRED=true` and Redis is down).

### Authentication (`/api/v1/auth`)
- `POST /api/v1/auth/register` — registers a new `customer` account (`201 Created`, `409` duplicate email, `422` validation or forbidden extra fields like `role`).
- `POST /api/v1/auth/login` — verifies credentials with Argon2id and returns a Bearer JWT (`200 OK`, `401` generic invalid credentials).
- `GET /api/v1/auth/me` — returns the authenticated user's safe profile (`200 OK`, `401` missing/invalid/expired token).

### Tickets (`/api/v1/tickets`)
- `POST /api/v1/tickets` — customer creates a ticket (`201 Created`, status `open`, version `1`).
- `GET /api/v1/tickets` — role-scoped list with `limit` (default `20`, max `100`), `offset`, `status`, `priority`, `category_id`, `assigned_to_id`, `search`, and `sort_order` (`asc`/`desc`).
- `GET /api/v1/tickets/{ticket_id}` — retrieves an active ticket (`404` if missing, archived, or unauthorized).
- `GET /api/v1/tickets/{ticket_id}/history` — retrieves ordered audit history rows.
- `PATCH /api/v1/tickets/{ticket_id}/assign` — manager assigns an active same-team agent (`assigned`, writes audit history atomically).
- `PATCH /api/v1/tickets/{ticket_id}` — updates permitted fields and/or status with optimistic locking (`expected_version`, `409` on stale version or invalid transition).
- `DELETE /api/v1/tickets/{ticket_id}` — manager soft-deletes (archives) a team ticket (`204 No Content`), preserving comments and audit history.

### Comments (`/api/v1/tickets/{ticket_id}/comments`)
- `POST /api/v1/tickets/{ticket_id}/comments` — add comment on visible active ticket (`201 Created`, atomic `comment_added` history).
- `GET /api/v1/tickets/{ticket_id}/comments` — chronological paginated comments (`limit` 1–100, `offset`).
- `GET /api/v1/tickets/{ticket_id}/comments/{comment_id}` — fetch one comment on visible active ticket.

### Teams (`/api/v1/teams`)
- `POST /api/v1/teams`, `GET /api/v1/teams`, `GET /api/v1/teams/{team_id}`, `PATCH /api/v1/teams/{team_id}`, `POST /api/v1/teams/{team_id}/members`, `DELETE /api/v1/teams/{team_id}/members/{user_id}`

### Categories (`/api/v1/categories`)
- `POST /api/v1/categories`, `GET /api/v1/categories` (active only), `GET /api/v1/categories/{category_id}`, `PATCH /api/v1/categories/{category_id}`, `DELETE /api/v1/categories/{category_id}` (deactivates via `is_active = false`).

### Workload Reports (`/api/v1/reports`)
- `GET /api/v1/reports/workload` — manager's team agent workload (SQL conditional aggregation, includes zero-ticket agents).
- `GET /api/v1/reports/workload/{agent_id}` — single agent workload (manager for own team, agent for self only).

```bash
curl -i http://localhost:8001/health
```

**Health success response (`200 OK`):**

```json
{"status":"ok","database":"connected"}
```

**Health unavailable response (`503 Service Unavailable`):**

```json
{"detail":"Database unavailable"}
```

Interactive OpenAPI docs (including Bearer authentication support) are available while the API is running at:
- Swagger UI: http://localhost:8001/docs
- ReDoc: http://localhost:8001/redoc

## Local Service Ports (Docker Compose)

| Service | Host | Container | Purpose |
| --- | --- | --- | --- |
| `api` | `localhost:8001` | `api:8000` | FastAPI HTTP server |
| `db` | `localhost:5433` | `db:5432` | PostgreSQL 16 (`DATABASE_URL`) |
| `redis` | `localhost:6380` | `redis:6379` | Redis 7 cache & rate limiter (`REDIS_URL`) |

## Database Connection Details

Docker Compose remaps host ports to avoid colliding with common local services on `5432` and `8000`:

| Context | Host | Port | Purpose |
| --- | --- | --- | --- |
| Inside Docker network (`api` container) | `db` | `5432` | Used by `DATABASE_URL` |
| From host machine (`psql`, DBeaver, GUI) | `localhost` | `5433` | Host-published Postgres port |

Verify PostgreSQL readiness inside Compose:

```bash
docker compose exec -T db pg_isready -U resolvehq -d resolvehq
```

## Database Migrations (Alembic)

Alembic reads `DATABASE_URL` dynamically from `app.core.config.get_settings()` (no credentials stored in `alembic.ini`).

Apply migrations:

```bash
docker compose exec -T api alembic upgrade head
```

Check current revision and verify zero drift between models and DB:

```bash
docker compose exec -T api alembic current
docker compose exec -T api alembic check
```

List tables in PostgreSQL:

```bash
docker compose exec -T db psql -U resolvehq -d resolvehq -c "\dt"
```

## Testing Instructions

Run the Pytest suite inside the running `api` container (uses live PostgreSQL with outer-transaction rollback for model tests and a disposable temporary schema for the migration test — never modifies development data):

```bash
docker compose exec -T api pytest -v
```

Current test files:
- `tests/test_health.py` — `GET /health` `200 OK` (live DB) and `503 Service Unavailable` (mocked `OperationalError`)
- `tests/test_models.py` — full ticket graph & relationships, `UNIQUE` constraints, `NOT NULL` constraints, `FOREIGN KEY` enforcement, `version >= 1` `CHECK` constraint, `CASCADE`/`RESTRICT` delete rules, and Alembic `upgrade head` / `downgrade base` in an isolated schema
- `tests/test_auth.py` — Argon2id hashing/verification, registration (success, duplicate `409`, invalid email/weak password `422`, role escalation rejected `422`), login (success, wrong password/missing user/inactive generic `401`), JWT validation (valid, expired, wrong signature, malformed, wrong type), `GET /me` (`200` & `401`), and RBAC role dependencies (`200` & `403`)
- `tests/test_tickets.py` — creation, retrieval/IDOR, pagination/filtering/search/sort/RBAC, assignment & rollback atomicity, status workflow & role rules, two-session optimistic locking, and soft-delete history preservation
- `tests/test_comments.py` — chronological pagination, history logging, IDOR/authz checks, author impersonation rejection, and archived-ticket blocking
- `tests/test_teams.py` — team lifecycle, member add/remove, duplicate/cross-team conflict checks, self-removal guard, and user preservation
- `tests/test_categories.py` — CRUD, duplicates, deactivation, inactive rejection on new tickets, and historical ticket preservation
- `tests/test_reports.py` — SQL aggregation accuracy, zero-ticket agents, archived ticket exclusion, and RBAC/cross-team isolation
- `tests/test_day6.py` — request IDs/logging without secrets, error envelopes (`401`/`404`/`422`/`500`), Redis cache miss/hit/TTL/invalidation/isolation/fallback, rate limiting (`429`, `Retry-After`, spoofed headers, fail-open), production secret validation, and `/ready`

Run Ruff linting:

```bash
docker compose exec -T api ruff check app tests
```

*(If running tests directly on the host instead of Docker, create a `.venv` and install from `requirements.txt` first; the host Python environment may not match the pinned versions.)*

## Project Structure

```text
resolveHQ/
├── alembic/
│   ├── env.py               # Connects Alembic to app settings & Base.metadata
│   ├── script.py.mako
│   └── versions/
│       └── f976e33c2d6e_initial_schema.py
├── app/
│   ├── __init__.py
│   ├── main.py              # FastAPI app instance, GET /health, mounts /api/v1
│   ├── api/
│   │   ├── __init__.py
│   │   ├── deps.py          # HTTPBearer, get_current_user, require_roles RBAC
│   │   └── v1/
│   │       ├── __init__.py  # /api/v1 router
│   │       ├── auth.py      # /register, /login, /me
│   │       ├── categories.py# Category CRUD & soft deactivation
│   │       ├── comments.py  # Nested ticket comments
│   │       ├── reports.py   # Workload aggregation reports
│   │       ├── teams.py     # Team & member management
│   │       └── tickets.py   # Ticket CRUD, assign, history, soft-delete
│   ├── core/
│   │   ├── __init__.py
│   │   ├── config.py        # Pydantic v2 BaseSettings & get_settings()
│   │   └── security.py      # Argon2id password hashing & PyJWT encode/decode
│   ├── db/
│   │   ├── __init__.py
│   │   ├── base.py          # DeclarativeBase, naming conventions, TimestampMixin
│   │   └── session.py       # SQLAlchemy 2.x engine, SessionLocal, get_db()
│   ├── models/
│   │   ├── __init__.py      # Exports all models & enums
│   │   ├── enums.py         # UserRole, TicketStatus, TicketPriority
│   │   ├── team.py          # Team model
│   │   ├── user.py          # User model
│   │   ├── category.py      # Category model
│   │   ├── ticket.py        # Ticket model (with version & deleted_at)
│   │   ├── comment.py       # Comment model
│   │   └── ticket_history.py# TicketHistory audit model
│   ├── schemas/
│   │   ├── __init__.py
│   │   ├── auth.py          # UserRegister, UserLogin, Token, TokenData
│   │   ├── ticket.py        # TicketCreate, TicketUpdate, TicketAssign, responses
│   │   └── user.py          # UserResponse, UserPublicResponse
│   └── services/
│       ├── __init__.py
│       ├── auth_service.py  # Registration, authentication, token issuance
│       ├── ticket_service.py# Ticket business logic, locking, audit history
│       └── ticket_workflow.py# Explicit status transition state machine
├── docs/
│   ├── DAY1_INTERVIEW_NOTES.md
│   ├── DAY2_DATABASE_DESIGN.md
│   ├── DAY2_INTERVIEW_NOTES.md
│   ├── DAY3_AUTHENTICATION.md
│   ├── DAY3_INTERVIEW_NOTES.md
│   ├── DAY4_TICKET_MANAGEMENT.md
│   └── DAY4_INTERVIEW_NOTES.md
├── tests/
│   ├── __init__.py
│   ├── conftest.py          # Rolled-back transactional DB session fixture
│   ├── test_auth.py         # Auth, JWT, /me & RBAC tests
│   ├── test_health.py       # Health endpoint tests (200 OK & 503 paths)
│   ├── test_models.py       # Schema, constraint, relationship & migration tests
│   └── test_tickets.py      # Ticket CRUD, workflow, RBAC, locking & archival tests
├── alembic.ini
├── .dockerignore
├── .env.example
├── .gitignore
├── Dockerfile
├── docker-compose.yml
├── PROGRESS.md
├── README.md
└── requirements.txt
```

## Progress & Notes

- Day-by-day status and architectural decisions: [PROGRESS.md](PROGRESS.md)
- Day 1 interview study notes: [docs/DAY1_INTERVIEW_NOTES.md](docs/DAY1_INTERVIEW_NOTES.md)
- Day 2 database design & ER diagram: [docs/DAY2_DATABASE_DESIGN.md](docs/DAY2_DATABASE_DESIGN.md)
- Day 2 interview study notes (15 Q&As): [docs/DAY2_INTERVIEW_NOTES.md](docs/DAY2_INTERVIEW_NOTES.md)
- Day 3 auth & RBAC design: [docs/DAY3_AUTHENTICATION.md](docs/DAY3_AUTHENTICATION.md)
- Day 3 interview study notes (20 Q&As): [docs/DAY3_INTERVIEW_NOTES.md](docs/DAY3_INTERVIEW_NOTES.md)
- Day 4 ticket management design: [docs/DAY4_TICKET_MANAGEMENT.md](docs/DAY4_TICKET_MANAGEMENT.md)
- Day 4 interview study notes (25 Q&As): [docs/DAY4_INTERVIEW_NOTES.md](docs/DAY4_INTERVIEW_NOTES.md)
- Day 5 business workflows design: [docs/DAY5_BUSINESS_WORKFLOWS.md](docs/DAY5_BUSINESS_WORKFLOWS.md)
- Day 5 interview study notes (25 Q&As): [docs/DAY5_INTERVIEW_NOTES.md](docs/DAY5_INTERVIEW_NOTES.md)
- Day 6 production readiness: [docs/DAY6_PRODUCTION_READINESS.md](docs/DAY6_PRODUCTION_READINESS.md)
- Day 6 interview study notes (30 Q&As): [docs/DAY6_INTERVIEW_NOTES.md](docs/DAY6_INTERVIEW_NOTES.md)
- Day 7 deployment guide: [docs/DAY7_DEPLOYMENT_GUIDE.md](docs/DAY7_DEPLOYMENT_GUIDE.md)
- Day 7 interview study notes (30 Q&As): [docs/DAY7_INTERVIEW_NOTES.md](docs/DAY7_INTERVIEW_NOTES.md)

## Production Smoke Test

Run non-destructive checks against local dev or a deployed HTTPS URL:

```bash
SMOKE_BASE_URL=http://localhost:8001 python3 scripts/smoke_test.py
```
