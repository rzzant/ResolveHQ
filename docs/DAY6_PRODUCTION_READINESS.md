# ResolveHQ — Day 6 Production Readiness

Operational hardening added to ResolveHQ on top of the Days 1–5 backend: structured logging, request IDs, standardized errors, Redis caching, auth rate limiting, production secret validation, readiness checks, Ruff linting, and GitHub Actions CI.

---

## 1. Structured Logging & Request IDs

- **`app/core/logging.py`:** Configures stdlib `logging` with `JsonLogFormatter` (`timestamp`, `level`, `logger`, `message`, `request_id`, plus safe structured extras). Supports `LOG_FORMAT=json|text` and `LOG_LEVEL`.
- **`app/core/middleware.py`:** `RequestLoggingMiddleware` assigns a trace ID to every request:
  - Accepts incoming `X-Request-ID` only if it matches `^[A-Za-z0-9._-]{1,64}$` (prevents log injection / header abuse).
  - Otherwise generates a 32-char UUID4 hex ID.
  - Stores it in `request_id_var` (`contextvars.ContextVar`) and `request.state.request_id`.
  - Sets `X-Request-ID` on every response.
  - Logs `method`, `path`, `status_code`, and `duration_ms` — **never** logs request bodies, headers, passwords, hashes, JWTs, or secret keys.

---

## 2. Centralized Error Handling (`app/core/exceptions.py`)

Every error response uses a single consistent envelope:

```json
{
  "error": {
    "code": "RESOURCE_NOT_FOUND",
    "message": "Ticket not found.",
    "request_id": "trace-abc_123.ok"
  }
}
```

- `StarletteHTTPException`: preserves exact status codes (`400`, `401`, `403`, `404`, `409`, `429`, `503`) and headers (e.g., `WWW-Authenticate`, `Retry-After`).
- `RequestValidationError`: returns `422 VALIDATION_ERROR` with sanitized field locations/messages (**omits raw `input` values** so invalid passwords aren't echoed back).
- Unhandled `Exception`: logs full traceback server-side and returns generic `500 INTERNAL_SERVER_ERROR` with `request_id` (no SQL, secrets, or stack traces leaked).

---

## 3. Redis Workload Caching (`app/core/cache.py` & `app/services/report_service.py`)

Scoped intentionally to **workload reporting only**:
- `GET /api/v1/reports/workload`
- `GET /api/v1/reports/workload/{agent_id}`

### Versioned Namespace Key Design (O(1) Invalidation)

```text
workload:team:{team_id}:ver                -> integer namespace version
workload:team:{team_id}:v{ver}:summary     -> TeamWorkloadResponse JSON (TTL 60s)
workload:team:{team_id}:v{ver}:agent:{id}  -> AgentWorkloadResponse JSON (TTL 60s)
```

- **Authorization runs BEFORE cache lookup:** callers are verified against role and DB `team_id` before any Redis `GET` runs, preventing cross-team cache leakage.
- **Invalidation:** `invalidate_team_workload(team_id)` runs `INCR workload:team:{team_id}:ver` after successful `commit()` on ticket creation, assignment/reassignment (both old and new `team_id`), status change, and archival. Old keys expire automatically via TTL — zero `KEYS *` scans!
- **Graceful degradation:** Redis errors or connection timeouts (`1.0s`) log a warning and fall back cleanly to PostgreSQL.

---

## 4. Rate Limiting (`app/core/rate_limit.py`)

Applied to sensitive auth endpoints only:
- `POST /api/v1/auth/register` (`RATE_LIMIT_REGISTER_MAX=10` / `60s`)
- `POST /api/v1/auth/login` (`RATE_LIMIT_LOGIN_MAX=20` / `60s`)

Behavior:
- Uses Redis fixed-window counter (`INCR` + `EXPIRE`).
- Exceeding the limit returns **`429 Too Many Requests`** with `Retry-After` header and the standard error envelope.
- **Safe client IP resolution:** uses `request.client.host` by default; only reads `X-Forwarded-For` when `TRUST_PROXY_HEADERS=true` and validates IP syntax via `ipaddress.ip_address()`.
- **Fails open** if Redis is unavailable so authentication never goes down due to cache downtime.

In production, tune limits based on expected traffic and place a reverse proxy / WAF in front with `TRUST_PROXY_HEADERS=true` only when the proxy strips spoofed incoming `X-Forwarded-For` headers.

---

## 5. Configuration & Secret Management (`app/core/config.py`)

- `JWT_SECRET_KEY` has **no default or fallback**.
- When `APP_ENV=production`, startup validation rejects:
  - `DEBUG=true`
  - `JWT_SECRET_KEY` shorter than 32 characters
  - placeholder substrings (`replace_with`, `change_me`, `changeme`, `your_secret`, `secret_key`, `dev_secret`)
- All Redis, logging, and rate-limit settings are typed, bounded (`Field(ge=..., le=...)`), and documented with safe placeholders in `.env.example`.

---

## 6. Health vs. Readiness Endpoints (`app/main.py`)

- `GET /health` — preserved Day 1 check verifying API process + `SELECT 1` on PostgreSQL (`200 OK` / `503`).
- `GET /ready` — readiness check verifying both PostgreSQL and Redis:
  - Returns `200 {"status":"ready","checks":{"database":"ok","redis":"ok"}}` when both are up.
  - When `REDIS_REQUIRED=false` (default) and Redis is down, stays `200` with `"redis": "unavailable"` (optional cache dependency).
  - Returns `503 {"status":"not_ready",...}` if PostgreSQL is down, or if Redis is down with `REDIS_REQUIRED=true`.
- Docker Compose adds a `redis:7-alpine` service (`6380:6379` host, `redis:6379` internal) and health checks on `db`, `redis`, and `api`.

---

## 7. Database Performance Review

- **Zero N+1 queries** found in active list/detail endpoints:
  - `ticket_service.py` uses `joinedload()` for `created_by`, `assigned_to`, `team`, `category`.
  - `comment_service.py` uses `joinedload(Comment.author)`.
  - `report_service.py` uses a single `LEFT OUTER JOIN` conditional-aggregation query.
- **Connection pooling:** `pool_pre_ping=True`, `autoflush=False`, `autocommit=False`, `expire_on_commit=False`, request-scoped `try/yield/finally: db.close()`.
- **Indexes:** Existing Day 2–5 indexes already cover all active FKs, filters, soft-delete flags, and composite workload lookups; no speculative extra indexes were added.
- **No schema migration needed** for Day 6 (`512ba0d11578` remains head).

---

## 8. Linting & GitHub Actions CI

- **`pyproject.toml`:** Ruff (`select = ["E", "F", "I", "W"]`, `ignore = ["E501"]`) and Pytest defaults.
- **`.github/workflows/ci.yml`:** Runs on push/PR to `main` with `postgres:16-alpine` and `redis:7-alpine` service containers: installs dependencies → `ruff check app tests` → `alembic upgrade head` → `alembic check` → `pytest -v`.

---

## 9. Known Limitations

- Fixed-window rate limiting allows brief boundary bursts (up to 2× limit across window edges); sliding-window Lua scripts can replace it if stricter throttling is needed later.
- Versioned cache keys leave old entries in Redis until their 60s TTL expires (fine at small/medium scale).
- `tests/test_day6.py` uses in-memory Redis stubs so CI/dev runs never depend on manual Redis state; live Redis behavior is verified via Docker Compose smoke checks.
- No formal load testing, tracing backend (OpenTelemetry), TLS termination, or refresh-token rotation yet.
