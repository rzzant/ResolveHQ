# ResolveHQ — Day 6 Interview Notes (30 Questions)

30 interview-ready Q&As tied directly to ResolveHQ's production-readiness implementation.

---

### 1. What is structured logging, and why prefer JSON logs over `print()`?
Structured logging emits machine-readable key-value records (`timestamp`, `level`, `request_id`, `method`, `path`, `status_code`, `duration_ms`). Log aggregators (ELK, Loki, CloudWatch) can filter by `status_code=500` or trace every line for a single `request_id`, unlike unstructured `print()` strings.

### 2. Why configure Python's `logging` module centrally in `app/core/logging.py`?
Centralization guarantees one consistent formatter, level, and output stream (`stdout` for containers) across all modules, avoids duplicate handlers, and lets us quiet noisy third-party loggers (`uvicorn.access`).

### 3. How does `RequestLoggingMiddleware` work in FastAPI/Starlette?
It wraps every incoming request before it reaches a route handler, records `time.perf_counter()`, awaits `call_next(request)`, measures elapsed milliseconds, attaches `X-Request-ID`, and logs metadata after the response (or exception) finishes.

### 4. What is a request ID (`X-Request-ID`), and why validate incoming ones?
A request ID links every log line and error response for one HTTP call so debugging a user's error report takes seconds. Validating with `^[A-Za-z0-9._-]{1,64}$` prevents attackers from injecting newlines (log forging) or huge header strings.

### 5. How does `contextvars.ContextVar` help with distributed tracing basics?
`request_id_var` stores the current request's trace ID safely per async task/thread. Any service or cache logger called deeper in the request automatically includes `request_id` in its JSON output without passing `request_id` into every function signature.

### 6. Why implement centralized exception handlers in `app/core/exceptions.py`?
Without them, FastAPI returns `{"detail": ...}` for HTTP errors, list payloads for `422`, and plain-text/HTML or framework defaults for `500`. Central handlers enforce one predictable contract (`{"error": {"code", "message", "request_id"}}`) and keep stack traces/SQL out of client responses.

### 7. Why omit raw `input` values from `422` validation error responses?
If a client submits an invalid password, API key, or email payload, echoing `err["input"]` back in JSON responses can accidentally leak secrets into client logs or proxy caches. Returning only `loc`, `message`, and `type` is safer.

### 8. Why does ResolveHQ preserve `400/401/403/404/409/422/429/503` instead of returning `500` everywhere?
Each status code communicates distinct actionable meaning to clients, retry logic, and monitoring alerts (`429` = back off; `409` = refresh & retry; `401` = re-authenticate; `404` = bad ID; `500` = server bug worth paging on-call).

### 9. What is Redis, and why is it well-suited for workload caching?
Redis is an in-memory key-value data store with sub-millisecond reads, native TTL expiration (`SETEX`), and atomic counters (`INCR`). It reduces repeated PostgreSQL `GROUP BY` aggregations for read-heavy manager dashboards.

### 10. Explain the cache-aside pattern using ResolveHQ's `get_team_workload()`.
1. Authorize the caller.
2. Check Redis for `workload:team:{team_id}:v{ver}:summary`.
3. On **hit**: return cached JSON immediately.
4. On **miss**: run the PostgreSQL aggregate query, write the result to Redis with a 60s TTL, and return it.

### 11. Why set a TTL (60 seconds) even when you also have explicit invalidation?
TTL acts as a **safety net**. If a future code path forgets to call `invalidate_team_workload()` or a Redis invalidation call transiently fails, stale data automatically self-heals within 60 seconds instead of staying wrong forever.

### 12. How does ResolveHQ's versioned namespace key strategy invalidate cache in O(1)?
Instead of running expensive/blocking `KEYS workload:team:5:*` + `DEL`, each team has an integer version key (`workload:team:5:ver`). Invalidation just runs `INCR workload:team:5:ver` in O(1). New reads immediately miss on `v1` and repopulate fresh data, while old `v0` keys expire via TTL.

### 13. What is a cache stampede (thundering herd), and how do teams mitigate it?
When a popular cache key expires under high traffic, hundreds of simultaneous requests all miss and hit PostgreSQL at once. Mitigations include short randomized jitter on TTLs, single-flight/mutex locking while repopulating, or background refresh-ahead.

### 14. How do you reason about cache consistency vs. latency?
Caching trades strict immediate freshness for lower DB load and faster reads. In ResolveHQ, bumping the team namespace version after successful DB `commit()` gives near-real-time invalidation while keeping reads fast.

### 15. Why must authorization ALWAYS run before cache retrieval?
If you check Redis before verifying `current_user.role` and `team_id`, a cached team workload entry could be served to an unauthorized user or wrong-team manager (cross-tenant data leak). ResolveHQ verifies role and DB `team_id` before any Redis `GET`.

### 16. How does ResolveHQ handle a Redis outage gracefully?
`app/core/cache.py` configures short timeouts (`1.0s`), catches `(RedisError, OSError)`, logs a warning, and returns `None`/`False`. Workload reports fall back seamlessly to PostgreSQL, and auth rate limiting fails open so users can still log in.

### 17. Why rate-limit `POST /auth/register` and `POST /auth/login` first?
Auth endpoints are prime targets for brute-force password guessing, credential stuffing, and spam account creation — plus Argon2id is intentionally CPU/memory-heavy, so flooding `/login` can exhaust server resources (DoS).

### 18. Fixed-window vs. sliding-window vs. token-bucket rate limiting?
- **Fixed window (ResolveHQ):** Simple `INCR` + `EXPIRE` counter per window. Fast and easy to understand; trade-off is potential 2× burst across window edges.
- **Sliding window:** Tracks exact timestamps (e.g., Redis sorted set) to eliminate boundary bursts at higher memory cost.
- **Token bucket:** Refills tokens steadily, allowing controlled bursts while enforcing an average sustained rate.

### 19. What does HTTP `429 Too Many Requests` with `Retry-After` tell clients?
It tells well-behaved clients and browsers that they exceeded the allowed request rate and exactly how many seconds to wait (`Retry-After: 42`) before retrying instead of hammering the server continuously.

### 20. Why not blindly trust `X-Forwarded-For` for rate limiting?
Any client can send a fake header like `X-Forwarded-For: 1.2.3.4` on every request to bypass per-IP rate limits. ResolveHQ uses `request.client.host` by default and only reads `X-Forwarded-For` when `TRUST_PROXY_HEADERS=true` (behind a trusted reverse proxy) and after validating IP syntax.

### 21. Why fail fast at startup if `APP_ENV=production` has a weak or placeholder `JWT_SECRET_KEY`?
A weak/placeholder signing key lets attackers forge admin/manager JWTs. Rejecting it inside `Settings.validate_production_security()` prevents deploying a dangerously misconfigured container to production.

### 22. Why must `.env` never be committed or copied into Docker images?
Git commits persist secrets permanently in history even after deletion, and Docker `COPY . .` bakes secrets into shared image layers. Using `.gitignore` + `.dockerignore` keeps local secrets out of both, while `.env.example` documents required keys safely.

### 23. What is the difference between liveness (`/health`) and readiness (`/ready`)?
- **Liveness:** "Is the app process alive and able to respond?" (If dead, orchestrators restart the container.)
- **Readiness:** "Are required dependencies healthy so this container should receive traffic?" (If DB is down, stop routing traffic without pointlessly thrashing restarts.)
In ResolveHQ, `/ready` treats Redis as optional when `REDIS_REQUIRED=false` so a cache blip doesn't take the entire API out of rotation.

### 24. What does `pool_pre_ping=True` in SQLAlchemy's `create_engine()` do?
Before handing a pooled DB connection to a request, SQLAlchemy runs a lightweight liveness ping. If PostgreSQL restarted or closed an idle socket, SQLAlchemy transparently discards the dead socket and opens a fresh one instead of crashing the user's request.

### 25. Why did our Day 6 audit find zero N+1 queries in active list endpoints?
`ticket_service.py` eager-loads `created_by`, `assigned_to`, `team`, and `category` via `joinedload()`. `comment_service.py` eager-loads `author`. `report_service.py` aggregates all ticket counts in a single `LEFT OUTER JOIN ... GROUP BY` query.

### 26. Why avoid adding extra SQL indexes speculatively?
Every index speeds up matching reads *at the cost of* extra disk space and slower `INSERT`/`UPDATE`/`DELETE` writes. ResolveHQ already indexes its FKs, status/priority filters, `deleted_at`, and composite workload patterns — new indexes should wait for real `EXPLAIN ANALYZE` evidence.

### 27. Why keep database transactions short?
Holding a transaction open during slow operations (like calling an external HTTP API or waiting on a cache timeout) holds row locks and ties up pooled connections, degrading concurrency. Notice ResolveHQ calls `invalidate_team_workload()` **after** `db.commit()`, never inside the DB transaction!

### 28. How do Pytest fixtures (`conftest.py`) keep tests fast and isolated?
Each test receives a `db_session` wrapped in an outer transaction with `join_transaction_mode="create_savepoint"`. Real PostgreSQL constraints run, `session.commit()` releases only the savepoint, and teardown rolls back the entire transaction so tests leave `0` rows behind.

### 29. Why mock Redis (`_FakeRedis`) in unit/integration tests while also verifying real Redis in Docker?
Using `_FakeRedis` makes the test suite fast, deterministic, and runnable without manual setup — and lets us simulate Redis outages (`RedisConnectionError`) deterministically. Separately verifying live Redis in Docker Compose proves real wire-level connectivity.

### 30. What does ResolveHQ's GitHub Actions CI workflow verify on every PR?
`.github/workflows/ci.yml` spins up clean `postgres:16-alpine` and `redis:7-alpine` service containers, installs dependencies, runs `ruff check app tests`, applies `alembic upgrade head`, verifies zero drift with `alembic check`, and runs the full `pytest -v` suite.
