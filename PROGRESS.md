# ResolveHQ Progress

## Timeline
- **Day 1 / 21** — **COMPLETE** (Dev skeleton: Git, Docker, PostgreSQL 16, FastAPI `/health` verified)
- **Day 2 / 21** — **COMPLETE** (Database schema design, 6 SQLAlchemy 2.x models, Alembic initial migration, isolated tests, docs)
- **Day 3 / 21** — **COMPLETE** (Argon2id hashing, PyJWT auth, Pydantic v2 schemas, `/api/v1/auth`, RBAC dependencies, 34 passing tests, docs)
- **Day 4 / 21** — **COMPLETE** (Ticket CRUD, RBAC + object-level ownership, workflow state machine, soft-delete archival, atomic audit history, optimistic locking, 43 passing tests, docs)
- **Day 5 / 21** — **COMPLETE** (Comments API, Team & Member Management, Category Management with `is_active`, SQL Workload Reports, 48 passing tests, docs)
- **Day 6 / 21** — **COMPLETE** (Structured JSON logging, `X-Request-ID`, standardized error envelope, Redis workload caching + O(1) versioned invalidation, auth rate limiting, production secret validation, `/ready`, Ruff, GitHub Actions CI, 59 passing tests, docs)
- **Day 7 / 21** — **COMPLETE (Artifacts & Local Prod Verified; Cloud Deploy Pending Approval/Credentials)** (Multi-stage Dockerfile `389MB → 334MB`, `docker-compose.prod.yml`, `render.yaml`, `deploy/nginx.conf`, `.github/workflows/deploy.yml`, `scripts/smoke_test.py`, docs)
- **Completion Milestone** — **COMPLETE (Local)** (SLA deadlines & overdue filter, unassigned intake triage visibility, `changed_by` history field, idempotent demo seed, React + TypeScript + Tailwind UI, `ci.yml` frontend job, updated `README.md`, `INTERVIEW.md`, 63 passing tests)

## Done
- [x] **Day 1:** Project layout, `.gitignore`, `.env.example`, `.env` (gitignored), `.dockerignore`, `requirements.txt`, `Dockerfile`, `docker-compose.yml`, `app/core/config.py`, `app/db/session.py`, `app/main.py`, `tests/test_health.py`, `README.md`, `docs/DAY1_INTERVIEW_NOTES.md`
- [x] **Day 1:** Runtime verification passed (`resolvehq-db-1` healthy, `resolvehq-api-1` running on `8001`, `GET /health` → `200 OK {"status":"ok","database":"connected"}`)
- [x] **Day 2:** Extracted `Base` with deterministic `MetaData(naming_convention=...)` and `TimestampMixin` into `app/db/base.py` (re-exported `Base` from `app/db/session.py` for compatibility)
- [x] **Day 2:** Added `app/models/` package with `enums.py` (`UserRole`, `TicketStatus`, `TicketPriority`) and 6 SQLAlchemy 2.x models (`Team`, `User`, `Category`, `Ticket`, `Comment`, `TicketHistory`)
- [x] **Day 2:** Initialized and configured Alembic (`alembic.ini`, `alembic/env.py` wired to `get_settings().database_url` and `Base.metadata`, plus `config.attributes.get("connection")` hook for isolated migration testing)
- [x] **Day 2:** Generated, manually reviewed, and applied initial migration `f976e33c2d6e_initial_schema.py` (`alembic upgrade head` → `f976e33c2d6e (head)`)
- [x] **Day 2:** Verified all 6 domain tables + `alembic_version` exist in PostgreSQL and `alembic check` → `No new upgrade operations detected.`
- [x] **Day 2:** Added `tests/conftest.py` (outer-transaction rollback fixture using `join_transaction_mode="create_savepoint"`) and `tests/test_models.py` (relationships, `UNIQUE`, `NOT NULL`, `FK`, `CHECK version >= 1`, `CASCADE`, `RESTRICT`, and isolated-schema `upgrade`/`downgrade`)
- [x] **Day 2:** Created `docs/DAY2_DATABASE_DESIGN.md` (with Mermaid ER diagram) and `docs/DAY2_INTERVIEW_NOTES.md` (15 Q&As)
- [x] **Day 3:** Added minimal auth dependencies (`email-validator`, `argon2-cffi`, `PyJWT`) to `requirements.txt` and rebuilt `api` container only (DB & volume untouched)
- [x] **Day 3:** Implemented `app/core/security.py` (Argon2id `PasswordHasher`, dummy timing-equalizer check, PyJWT encode/decode with strict claim & algorithm checks)
- [x] **Day 3:** Implemented Pydantic v2 schemas in `app/schemas/auth.py` (`UserRegister` with `extra="forbid"`, `UserLogin`, `Token`, `TokenData`) and `app/schemas/user.py` (`UserResponse`, `UserPublicResponse`)
- [x] **Day 3:** Implemented `app/services/auth_service.py` (email normalization, duplicate check + `IntegrityError` handling, server-side `customer` role default, generic invalid-login errors, token issuance)
- [x] **Day 3:** Implemented `app/api/deps.py` (`HTTPBearer`, `get_current_user`, `require_roles`, `require_customer`, `require_agent`, `require_manager`, `require_staff`)
- [x] **Day 3:** Mounted `/api/v1/auth` (`POST /register`, `POST /login`, `GET /me`) in `app/api/v1/auth.py`, `app/api/v1/__init__.py`, and `app/main.py`
- [x] **Day 3:** Added `tests/test_auth.py` (21 auth/JWT/RBAC tests); full suite `docker compose exec -T api pytest -v` → `34 passed, 1 warning in 4.70s`
- [x] **Day 3:** Verified live `/health`, `/docs` (`200`), `/openapi.json` (`HTTPBearer` + all 4 paths), live register (`201`), duplicate (`409`), role escalation (`422`), login (`200`), `/me` unauth (`401`), `/me` auth (`200`); smoke-test user deleted (`users_remaining = 0`)
- [x] **Day 3:** Created `docs/DAY3_AUTHENTICATION.md` and `docs/DAY3_INTERVIEW_NOTES.md` (20 Q&As); updated `README.md` and `PROGRESS.md`
- [x] **Day 4:** Added nullable indexed `deleted_at` column on `tickets` via additive migration `75394c782ad7_add_ticket_deleted_at_for_soft_delete.py` (Day 2 migration untouched)
- [x] **Day 4:** Implemented `app/schemas/ticket.py`, `app/services/ticket_workflow.py` (explicit state machine), `app/services/ticket_service.py` (eager loading, SQL scoping, atomic history, optimistic locking, soft delete), and `app/api/v1/tickets.py` mounted under `/api/v1/tickets`
- [x] **Day 4:** Fixed pooled-connection `search_path` leak in `tests/test_models.py` (`SET search_path TO public` inside `try/finally`)
- [x] **Day 4:** Added `tests/test_tickets.py` (9 comprehensive integration tests including rollback atomicity and two-session optimistic locking); full suite → `43 passed, 1 warning in 5.26s`
- [x] **Day 4:** Created `docs/DAY4_TICKET_MANAGEMENT.md` and `docs/DAY4_INTERVIEW_NOTES.md` (25 Q&As); updated `README.md` and `PROGRESS.md`
- [x] **Day 5:** Added `categories.is_active` (`BOOLEAN NOT NULL DEFAULT true`, indexed) via additive migration `512ba0d11578_add_category_is_active_flag.py` (prior migrations untouched)
- [x] **Day 5:** Updated `ticket_service._ensure_category_exists()` to reject inactive categories with `409 Conflict` while keeping historical tickets readable
- [x] **Day 5:** Implemented schemas (`comment.py`, `team.py`, `category.py`, `report.py`), services (`comment_service.py`, `team_service.py`, `category_service.py`, `report_service.py`), and routers (`comments.py`, `teams.py`, `categories.py`, `reports.py`) mounted under `/api/v1`
- [x] **Day 5:** Added `tests/test_comments.py`, `tests/test_teams.py`, `tests/test_categories.py`, `tests/test_reports.py`; full suite → `48 passed, 1 warning in 6.13s`
- [x] **Day 5:** Created `docs/DAY5_BUSINESS_WORKFLOWS.md` and `docs/DAY5_INTERVIEW_NOTES.md` (25 Q&As); updated `README.md` and `PROGRESS.md`
- [x] **Day 6:** Added `redis` and `ruff` to `requirements.txt`, `pyproject.toml`, and `redis:7-alpine` (`6380:6379`) + API `healthcheck` to `docker-compose.yml` (`resolvehq_postgres_data` preserved)
- [x] **Day 6:** Implemented structured JSON logging (`app/core/logging.py`), `X-Request-ID` middleware (`app/core/middleware.py`), standardized error envelope (`app/core/exceptions.py`), versioned Redis workload cache (`app/core/cache.py`), and fail-open auth rate limiting (`app/core/rate_limit.py`)
- [x] **Day 6:** Hardened `app/core/config.py` with production `JWT_SECRET_KEY` and `DEBUG` validation; updated `.env.example` and local `.env`
- [x] **Day 6:** Preserved `GET /health` and added `GET /ready` (PostgreSQL + optional/required Redis)
- [x] **Day 6:** Added `.github/workflows/ci.yml` (Postgres 16 + Redis 7 services, Ruff, Alembic upgrade/check, Pytest)
- [x] **Day 6:** Added `tests/test_day6.py` (11 tests), updated error-envelope assertions in `test_auth.py`/`test_health.py`, isolated rate-limiter state in `conftest.py`, fixed 3 Ruff import-sort findings → `ruff check` passed (`All checks passed!`), `pytest -v` passed (`59 passed, 1 warning in 15.32s`)
- [x] **Day 6:** Verified live `/health` (`200`), `/ready` (`200`, `database: ok`, `redis: ok`), `/docs` (`200`), `X-Request-ID`, standardized `404` envelope, Redis `PING` (`PONG`), and all 3 containers `(healthy)`
- [x] **Day 6:** Created `docs/DAY6_PRODUCTION_READINESS.md` and `docs/DAY6_INTERVIEW_NOTES.md` (30 Q&As); updated `README.md` and `PROGRESS.md`
- [x] **Day 7:** Split `requirements-prod.txt` and `requirements.txt`; upgraded `Dockerfile` to multi-stage (`prod-builder`, `production`, `dev`); measured image size reduction `389MB` (`resolvehq-api:latest`) → `334MB` (`resolvehq-api:prod`) with `build context` `253.91kB` → `16.23kB`
- [x] **Day 7:** Added `docker-compose.prod.yml`, `render.yaml` (recommended platform: Render), `deploy/nginx.conf`, `.github/workflows/deploy.yml`, and `scripts/smoke_test.py`
- [x] **Day 7:** Added `DATABASE_URL` normalization (`postgres://`/`postgresql://` → `postgresql+psycopg://`), `CORS_ORIGINS` allow-list validation (no `*` in prod), `ENABLE_DOCS` toggle, and configurable SQLAlchemy pool settings in `app/core/config.py` / `app/db/session.py` / `app/main.py`
- [x] **Day 7:** Verified `resolvehq-api:prod` locally in `APP_ENV=production` (`--read-only`, `--tmpfs /tmp`, `no-new-privileges`, `appuser`, `pytest`/`ruff`/`httpx` absent); `scripts/smoke_test.py` passed `8/8` checks and graceful `SIGTERM` stop exited `0`
- [x] **Day 7:** Verified `ruff check app tests scripts` (`All checks passed!`), `pytest -v` (`59 passed, 1 warning in 6.86s`), `alembic current` (`512ba0d11578`), `alembic check` clean, and `resolvehq_postgres_data` intact
- [x] **Day 7:** Created `docs/DAY7_DEPLOYMENT_GUIDE.md` and `docs/DAY7_INTERVIEW_NOTES.md` (30 Q&As); updated `README.md`, `.env.example`, `.gitignore`, `.dockerignore`, and `PROGRESS.md`
- [x] **Completion Milestone:** Fixed `Dockerfile` stage order so `production` is default final stage (and `dev` copies both requirements files); updated `render.yaml` (`type: keyvalue`, `UVICORN_WORKERS=1`)
- [x] **Completion Milestone:** Added SLA deadlines (`app/services/ticket_sla.py`, additive migration `484f15c09087`), `is_overdue`, `?overdue=true|false`, `sort_by=due_at`, priority→SLA recalculation + `sla_updated` history row, `changed_by` on `TicketHistoryResponse`, and manager triage visibility for `team_id IS NULL` intake tickets
- [x] **Completion Milestone:** Added idempotent demo seed (`scripts/seed.py` + `tests/test_seed.py`), React + TypeScript + Tailwind UI (`frontend/`), `frontend-build` job in `.github/workflows/ci.yml`, updated `README.md`, and wrote `INTERVIEW.md` (request flow, permissions, transactions, locking, 20 questions)
- [x] **Completion Milestone:** Verified `ruff check app tests scripts` (`All checks passed!`), `pytest -v` (`63 passed, 1 warning in 16.30s`), `alembic current` (`484f15c09087`), `alembic check` clean, `scripts/smoke_test.py` (8/8 passed), `docker build -t resolvehq-default .` (`appuser`), and `npm --prefix frontend run build` (passed in 901ms)

## Next
- [ ] User review & approval to push local commits to `origin/main`
- [ ] Manual Render Dashboard Blueprint deploy + `alembic upgrade head` against Render Postgres + live cloud smoke test (user-approved)

## Key Decisions
- **Synchronous SQLAlchemy 2.x + `psycopg` v3:** Simpler session handling, Alembic migrations, and debugging — strong clarity for backend interviews.
- **Fail-fast config (`pydantic-settings`):** Missing required env vars (`DATABASE_URL`, `JWT_SECRET_KEY`) crash at startup instead of failing later at request time.
- **Docker `service_healthy` dependency:** `api` waits until `pg_isready` passes on `db`, avoiding startup race conditions.
- **Host port remapping (avoid collisions):** Mapped PostgreSQL to `5433:5432` and API to `8001:8000` so ResolveHQ coexists cleanly with existing local containers (`5432` and `8000` already in use). Internal container-to-container `DATABASE_URL` remains `db:5432`.
- **`.dockerignore` added:** Excludes `.env`, `.env.*`, `.git`, `.venv`, `venv`, `__pycache__`, `**/__pycache__`, `.pytest_cache`, `*.pyc`, and `postgres_data` from the Docker build context and image layers.
- **`VARCHAR + CHECK` enums (`native_enum=False`):** Easier to evolve via Alembic than PostgreSQL native `ENUM` types while keeping DB-level validation. Note: SQLAlchemy sizes columns to longest current label (`varchar(11)` for `status`, `varchar(6)` for `priority`), so longer future values need column widening.
- **Optimistic locking ready:** `tickets.version` (`NOT NULL DEFAULT 1`, `CHECK (version >= 1)`) included in initial schema; enforcement (`409 Conflict`) comes in the ticket update service layer.
- **Delete safety:** `RESTRICT` protects auditability for `created_by_id`, `author_id`, `actor_id`; `CASCADE` cleans up `comments` and `ticket_history` when a ticket is deleted; `SET NULL` preserves tickets/users if a team, category, or assignee is removed.
- **Append-only `ticket_history`:** Records `created_at` only (no `updated_at`) because audit entries are immutable.
- **Deterministic naming conventions:** `MetaData(naming_convention=...)` ensures stable PK, FK, UQ, IX, and CHECK names across Alembic migrations.
- **Dynamic Alembic DB URL:** `alembic.ini` stores no credentials; `alembic/env.py` injects `get_settings().database_url` (escaping `%`).
- **No `expire_on_commit=True`:** Set `expire_on_commit=False` so returning ORM attributes after `commit()` doesn't trigger surprise extra SELECT queries.
- **Secrets management:** `.env` is ignored by Git and Docker build context; only `.env.example` with placeholders is committed.
- **Argon2id + PyJWT (no `passlib` / `python-jose`):** Chosen for active maintenance and OWASP-recommended memory-hard password hashing.
- **No migration needed for Day 3:** Reused Day 2's `users.password_hash`, `users.role`, `users.is_active`, and unique indexed `users.email`.
- **`HTTPBearer` over `OAuth2PasswordBearer`:** Matches JSON `POST /api/v1/auth/login` and provides a clean Bearer token input in Swagger UI.
- **Defense-in-depth against privilege escalation:** `UserRegister` forbids extra fields (`extra="forbid"`) AND `register_user()` hardcodes `role=UserRole.CUSTOMER`.
- **Refresh tokens omitted for now:** Short-lived access tokens (`30 min`) + live `is_active` DB check in `get_current_user`; refresh tokens/denylist documented as a future enhancement.
- **Soft-delete archival for tickets:** Added `tickets.deleted_at` via additive migration `75394c782ad7` instead of hard `DELETE` because `comments` and `ticket_history` cascade-delete on ticket removal.
- **Explicit workflow error split:** Illegal state-machine edges return `409 Conflict`; valid edges attempted by an unauthorized role return `403 Forbidden`.
- **Optimistic locking with `expected_version`:** Clients pass `expected_version` (while `version` itself is forbidden in `TicketUpdate`). Conditional `UPDATE ... WHERE id = :id AND deleted_at IS NULL AND version = :expected_version` atomically increments `version` or returns `409 Conflict`.
- **IDOR mitigation:** Inaccessible tickets return `404 Not Found` (same as nonexistent/archived tickets) so callers cannot enumerate ticket IDs.
- **One-team-per-user preserved:** Kept `User.team_id` single nullable FK; managers without a team can create one and are attached atomically, and removing a member sets `team_id = NULL` without deleting history.
- **Category soft deactivation:** Added `categories.is_active` via additive migration `512ba0d11578` instead of deleting categories; inactive categories are blocked on new/updated tickets (`409`) while historical tickets remain readable.
- **SQL conditional aggregation for workload:** `report_service.py` uses `LEFT OUTER JOIN` with `tickets.deleted_at IS NULL` in the `ON` clause (not `WHERE`) so zero-ticket agents still appear with `0` counts.
- **Versioned Redis namespace invalidation:** Team workload caches use `workload:team:{team_id}:v{ver}:*`; mutations bump `:ver` via `INCR` after `db.commit()` in O(1) with 60s TTL fallback (zero `KEYS *` scans). Authorization always runs before Redis `GET`.
- **Standardized error envelope:** All HTTP/validation/unhandled errors return `{"error": {"code", "message", "request_id"}}` (plus sanitized `details` without raw `input` on `422`).
- **Fail-open auth rate limiting:** Fixed-window Redis limiter guards `/auth/register` and `/auth/login` (`429` + `Retry-After`), ignores spoofed `X-Forwarded-For` unless `TRUST_PROXY_HEADERS=true`, and fails open if Redis is down.
- **Redis optional by default (`REDIS_REQUIRED=false`):** `/ready` stays `200` with `"redis": "unavailable"` if Redis has a blip, returning `503` only when PostgreSQL is down or `REDIS_REQUIRED=true`.
- **Cloud deployment target — Render:** Recommended for native Docker, managed Postgres 16 & Redis, automatic HTTPS, and simple Blueprint config (`render.yaml`). No cloud resources created without user credentials/approval.
- **Multi-stage Docker image:** Runtime image (`resolvehq-api:prod`, `334MB`) excludes dev/test/lint packages, runs as non-root `appuser`, binds `--workers 2`, and uses exec-form `CMD` for graceful `SIGTERM` shutdown.
- **Cloud `DATABASE_URL` normalization:** `postgres://` and `postgresql://` URLs auto-normalize to `postgresql+psycopg://` inside `Settings`.

## Open Notes
- Host Python lacks `fastapi` and has `sqlalchemy 2.1.6` vs. `<2.1.0` in `requirements.txt`; run tests inside Docker or a local `.venv`.
- `pytest` emitted 1 upstream warning (`StarletteDeprecationWarning` regarding `httpx` with `starlette.testclient`). Non-blocking.
- UI E2E browser testing (Playwright/Cypress) and live Render cloud deployment remain unverified locally.
