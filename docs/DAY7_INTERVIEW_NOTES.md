# ResolveHQ — Day 7 Interview Notes (30 Questions)

30 interview-ready DevOps, deployment, and release-engineering Q&As tied directly to ResolveHQ.

---

### 1. What is the difference between a Docker image and a Docker container?
An **image** is an immutable, layered blueprint (OS userland, Python, packages, `app/` code — e.g., `resolvehq-api:prod`). A **container** is a running instance of that image with its own writable layer, PID namespace, memory/CPU limits, and network interface.

### 2. What is a multi-stage Docker build, and why use one in ResolveHQ?
A multi-stage build uses one stage (`prod-builder`) to install packages into `/install`, then copies only the needed artifacts into a clean final stage (`production`). It keeps build caches, dev tools (`pytest`, `ruff`, `httpx`), and unnecessary layers out of the runtime image, reducing size and attack surface.

### 3. How do Docker layers and caching speed up rebuilds?
Each Dockerfile instruction creates a cached layer. By copying `requirements-prod.txt` and running `pip install` **before** `COPY app ./app`, editing Python code only invalidates the final copy layer — Docker reuses the slow dependency installation layer from cache.

### 4. Why run ResolveHQ as a non-root user (`USER appuser`) inside Docker?
If an attacker exploits an application vulnerability and gains shell execution inside the container, running as `root` dramatically increases the risk of tampering with system files or exploiting container-escape bugs. `appuser` limits blast radius to least privilege.

### 5. Why keep separate `docker-compose.yml` (dev) and `docker-compose.prod.yml` (prod) files?
Dev optimizes for fast iteration (`target: dev`, `--reload`, bind-mounted `.:/app`, local Postgres & Redis containers on host ports `5433`/`6380`). Prod optimizes for safety (`target: production`, no bind mount, `read_only: true`, localhost-only `127.0.0.1:8000`, external managed DB/Redis).

### 6. Why does `docker-compose.prod.yml` NOT define Postgres or Redis containers?
In production, databases and Redis are typically managed services with automated backups, failover, TLS, and private networking. Leaving `db`/`redis` out of `docker-compose.prod.yml` also prevents accidentally starting an empty ephemeral DB instead of connecting to real production data.

### 7. Why bind `127.0.0.1:8000:8000` instead of `0.0.0.0:8000:8000` in `docker-compose.prod.yml`?
Binding to `127.0.0.1` ensures only the reverse proxy (like Nginx) on the same host can reach Uvicorn directly — external traffic cannot bypass TLS termination, rate limiting, or security headers.

### 8. What does `read_only: true` + `tmpfs: [/tmp]` do in container security?
It mounts the container's root filesystem read-only so attackers cannot drop persistent binaries or alter Python code on disk, while still giving apps a small writable `/tmp` scratch area in memory.

### 9. How does container networking keep Postgres and Redis private?
Services share an isolated bridge/private network with DNS discovery (`db:5432`, `redis:6379`). Only the reverse proxy / edge accepts public HTTPS traffic; DB and Redis ports are never published to the public internet.

### 10. Why normalize `postgres://` and `postgresql://` to `postgresql+psycopg://` in `app/core/config.py`?
Managed hosts like Render inject connection strings using `postgres://` or `postgresql://`, whereas SQLAlchemy 2.x with `psycopg` v3 expects `postgresql+psycopg://`. Normalizing inside `Settings` avoids manual string hacking on every deploy.

### 11. Why fail fast at startup if `APP_ENV=production` has weak secrets or `DEBUG=true`?
Misconfigurations discovered at startup stop the bad release immediately (before receiving user traffic or overwriting the healthy previous version), rather than exposing stack traces or forgeable JWTs in production.

### 12. How do you rotate `JWT_SECRET_KEY` safely?
Generate a new 32+ byte secret with `secrets.token_urlsafe(32)` and update the platform secret manager. With single-key HS256, rotation immediately invalidates old tokens (users re-login); for zero-logout rotation, apps accept an ordered keyring (`[new_key, old_key]`) during a transition window.

### 13. Why choose Render over AWS ECS for an interview-ready backend deployment?
Render supports native Dockerfiles, managed PostgreSQL 16, managed Redis/Key Value, automatic HTTPS, health checks, and blueprint-as-code (`render.yaml`) with minimal operational overhead — letting you focus on backend engineering concepts while keeping setup simple and low-cost.

### 14. What are the main benefits of managed PostgreSQL vs. self-hosted Postgres in Docker?
Automated backups/point-in-time recovery, managed minor-version patching, built-in TLS, high-availability options, disk monitoring, and private networking — offloading risky database-admin work from a small team.

### 15. How do you calculate SQLAlchemy connection pool sizing with multiple Uvicorn workers?
Each worker process owns its own SQLAlchemy pool. With `--workers 2`, `DB_POOL_SIZE=5`, and `DB_MAX_OVERFLOW=10`, one container can open up to `2 × (5 + 10) = 30` DB connections. Multiply by replica count to stay safely under PostgreSQL's `max_connections` limit.

### 16. Why should production migrations NOT run automatically inside every container's startup `CMD`?
When multiple workers or replicas boot simultaneously, they race to run `alembic upgrade head`, risking lock contention or half-applied DDL. Running migrations once as a controlled release step (after backup and SQL review) is far safer.

### 17. What is TLS termination at a reverse proxy or platform edge?
The client establishes an encrypted HTTPS connection to Nginx/Render. The edge decrypts the request, validates the TLS certificate, and forwards plain HTTP over a trusted local/private link to `uvicorn` — simplifying certificate renewal and offloading TLS CPU work.

### 18. Why enforce HTTP → HTTPS redirection and HSTS (`Strict-Transport-Security`)?
Redirecting port `80` to `443` prevents accidental plaintext traffic. HSTS tells browsers to remember to use **only** HTTPS for future visits, defending against SSL-stripping downgrade attacks.

### 19. Why enable `TRUST_PROXY_HEADERS=true` ONLY behind a trusted proxy?
Behind a real proxy (Render/Nginx), `request.client.host` is the proxy's IP, so `X-Forwarded-For` is needed for per-user rate limiting. Without a trusted proxy stripping spoofed headers, any client could forge `X-Forwarded-For` to bypass rate limits.

### 20. What is the difference between CI (`.github/workflows/ci.yml`) and CD (`.github/workflows/deploy.yml`)?
- **CI (Continuous Integration):** Automatically lints, migrates, and tests every push/PR to `main` to catch broken code early.
- **CD (Continuous Delivery/Deployment):** Packages a verified release artifact (production Docker image), pushes it to a registry (GHCR), and triggers deployment only on approved releases or manual dispatch.

### 21. Why tag Docker images with `${{ github.sha }}` instead of only `:latest`?
`:latest` is mutable and hides which exact commit is running. Tagging with the immutable Git commit SHA guarantees reproducibility and makes rollbacks to a known-good build trivial.

### 22. Why must `deploy.yml` run `whoami` inside the built production image?
It acts as a lightweight container-policy smoke check verifying that no accidental Dockerfile refactor reverted the runtime container back to `root`.

### 23. Why does `Dockerfile` use exec-form `CMD ["uvicorn", ...]` instead of shell form `CMD uvicorn ...`?
Shell form wraps the process in `/bin/sh -c`, which often fails to forward `SIGTERM` cleanly to Uvicorn — causing Docker to wait for timeout and forcefully `SIGKILL` active requests. Exec form makes `uvicorn` PID 1 so it receives `SIGTERM` and shuts down gracefully.

### 24. What is graceful shutdown during a rolling deployment?
When Docker/Render stops the old container, it sends `SIGTERM`. Uvicorn stops accepting new connections, finishes in-flight requests within `stop_grace_period` (`15s`), closes cleanly, and exits `0` — preventing dropped user requests during deploys.

### 25. How does `/ready` differ from `/health` in `docker-compose.prod.yml` and Render?
`/health` verifies the Python app and DB respond cleanly. `/ready` reports both `database` and `redis` statuses, returning `503` when PostgreSQL is down (or Redis is down with `REDIS_REQUIRED=true`) so traffic stops routing to unhealthy instances.

### 26. What is a non-destructive production smoke test (`scripts/smoke_test.py`)?
A fast automated check run right after deployment against the live URL: `/health`, `/ready`, `/docs`, `/openapi.json`, `X-Request-ID` propagation/sanitization, standardized `404` envelope, and unauthenticated `401` on `/api/v1/auth/me` — without mutating real production data.

### 27. How do you roll back a bad release safely?
App code: redeploy the previous immutable SHA image tag (or click Rollback on Render). Database schema: prefer forward-fix additive migrations; only downgrade if you have a verified snapshot and confirmed the downgrade won't drop live customer data.

### 28. Why keep `LOG_FORMAT=json` and `PYTHONUNBUFFERED=1` in production containers?
`PYTHONUNBUFFERED=1` ensures logs flush immediately to `stdout` instead of getting stuck in Python's buffer before a crash. `LOG_FORMAT=json` makes every line searchable by `request_id`, `status_code`, and `duration_ms` in cloud log systems.

### 29. What should you monitor first in production for ResolveHQ?
- **Availability:** `/health` and `/ready` uptime.
- **Error rate:** fraction of `5xx` responses and `409` optimistic-lock spikes.
- **Latency:** `duration_ms` p50/p95/p99 from structured HTTP logs.
- **Auth abuse:** spikes in `401` and `429` responses.
- **Dependencies:** DB pool saturation, query latency, Redis hit/miss ratio and fallback warnings.

### 30. Why is a backup untested until you perform a restore?
Corrupt dumps, missing extensions, wrong permissions, or incompatible Postgres versions often stay invisible until an outage. Best practice is automated daily snapshots plus periodic restore drills into a fresh staging database.
