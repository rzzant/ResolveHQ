# ResolveHQ — Day 7 Deployment Guide

Production deployment architecture, platform selection, container hardening, CI/CD release pipeline, smoke testing, and operational procedures.

---

## 1. Deployment Architecture

```mermaid
flowchart LR
    Client["Client (HTTPS)"] --> Edge["Platform Edge / Nginx\n(TLS termination, proxy headers)"]
    Edge --> API["resolvehq-api:prod\n(uvicorn --workers 2, non-root appuser)"]
    API --> PG["Managed PostgreSQL 16\n(TLS ?sslmode=require, private network)"]
    API --> RD["Managed Redis 7 / Key Value\n(private network, optional cache)"]
```

- External traffic terminates TLS at the platform edge (Render) or reference Nginx reverse proxy (`deploy/nginx.conf`).
- PostgreSQL and Redis are **never** exposed publicly.
- The API runs as non-root `appuser` with no `--reload`, no test/lint packages, and exec-form `CMD` for graceful `SIGTERM` shutdown.

---

## 2. Cloud Platform Assessment & Primary Recommendation

| Platform | Docker | Managed PG 16 | Managed Redis | Auto HTTPS | Interview Demo Ease | Low-Cost / Free Tier |
| --- | --- | --- | --- | --- | --- | --- |
| **Render (Recommended)** | Native | Yes | Yes (Key Value) | Yes | Very easy (`render.yaml`) | Free tier available |
| Railway | Native | Yes | Yes | Yes | Easy | Usage-based trial/paid |
| Fly.io | Native | Managed/unmanaged PG | Upstash Redis | Yes | Medium (CLI heavy) | Small paid/trial |
| Cloud Run (GCP) | Native | Cloud SQL (paid) | Memorystore (paid) | Yes | Medium | Generous API tier, DB costs extra |
| AWS ECS/Fargate | Native | RDS | ElastiCache | ALB + ACM | Complex | Higher cost & setup |

**Selected Primary Target: Render** (`render.yaml` blueprint included).
- Zero IAM/VPC boilerplate for an entry-level portfolio project while still modeling real production practices (managed PG 16, internal Redis, auto HTTPS, healthCheckPath `/ready`, auto-generated `JWT_SECRET_KEY`).
- Note: No cloud credentials are configured in this workspace, so **no paid resources were created and no live cloud URL is claimed**.

---

## 3. Multi-Stage Production Dockerfile

- **`prod-builder` stage:** installs only `requirements-prod.txt` (excludes `ruff`, `pytest`, `httpx`) into `/install`.
- **`production` stage (default final stage):** copies `/install`, `app/`, `alembic/`, and `alembic.ini` only. Excludes `tests/`, `docs/`, `.git/`, `.env*`, `scripts/`, and `.github/` via `.dockerignore`. Runs as `appuser`, binds `0.0.0.0:8000`, runs `--workers 2 --proxy-headers`, defines `HEALTHCHECK` against `/health`.
- **`dev` stage:** extends `production` with `requirements.txt` and `--reload` (used by `docker-compose.yml` via `target: dev`).

---

## 4. Production Docker Compose (`docker-compose.prod.yml`)

- Runs **only** the `api` service connecting to external/managed PostgreSQL and Redis (prevents accidentally booting an empty database container in production).
- Binds `127.0.0.1:8000:8000` (localhost only — behind Nginx/TLS proxy).
- Hardened with `read_only: true`, `tmpfs: [/tmp]`, `security_opt: [no-new-privileges:true]`, `stop_grace_period: 15s`, and healthcheck against `/ready`.
- Reads `.env.prod` (gitignored and dockerignored).

---

## 5. Production Environment Variables & Secrets

| Variable | Example / Rule | Notes |
| --- | --- | --- |
| `APP_ENV` | `production` | Enables strict startup validation |
| `DEBUG` | `false` | Startup **fails** if `true` in production |
| `ENABLE_DOCS` | `true` or `false` | Optional toggle for `/docs`, `/redoc`, `/openapi.json` |
| `CORS_ORIGINS` | `https://app.example.com` | Comma-separated explicit origins; `*` is **rejected** in production |
| `JWT_SECRET_KEY` | 32+ char random string | Required, no fallback; rejects placeholders |
| `JWT_ALGORITHM` | `HS256` | Explicitly pinned on decode |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | Short-lived access tokens |
| `DATABASE_URL` | `postgresql+psycopg://.../?sslmode=require` | `postgres://` and `postgresql://` are auto-normalized to `postgresql+psycopg://` |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` / `DB_POOL_TIMEOUT` | `5` / `10` / `30` | Per-worker SQLAlchemy pool settings |
| `REDIS_URL` | `rediss://...` (TLS) or internal `redis://...` | Environment-driven |
| `REDIS_REQUIRED` | `false` | Optional cache dependency by default |
| `WORKLOAD_CACHE_TTL_SECONDS` | `60` | Namespace TTL safety net |
| `LOG_LEVEL` / `LOG_FORMAT` | `INFO` / `json` | Structured container logs |
| `RATE_LIMIT_ENABLED` | `true` | Guards `/auth/register` and `/auth/login` |
| `RATE_LIMIT_REGISTER_MAX` / `RATE_LIMIT_LOGIN_MAX` / `RATE_LIMIT_WINDOW_SECONDS` | `10` / `20` / `60` | Tune per traffic |
| `TRUST_PROXY_HEADERS` | `true` (only behind trusted proxy!) | `false` locally to block spoofed `X-Forwarded-For` |

**Secret rotation:** Generate a new `JWT_SECRET_KEY` with `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`. Rotating immediately invalidates existing HS256 tokens (plan user re-login or short maintenance notice).

---

## 6. Database & Redis Production Readiness

- **Managed PostgreSQL 16:** Always use TLS (`?sslmode=require`) for remote connections. Note total DB connections ≈ `workers × (DB_POOL_SIZE + DB_MAX_OVERFLOW)` (e.g., `2 × (5 + 10) = 30` max per container).
- **Safe Migration Procedure (never auto-run blindly on startup):**
  1. Confirm target database URL and take a snapshot/backup.
  2. Run `alembic current`.
  3. Review migration SQL (`alembic upgrade head --sql`).
  4. Apply `alembic upgrade head`.
  5. Verify `alembic check` reports zero drift.
- **Backups & Restore (runbook — not executed against a cloud DB yet):**
  - Enable automated daily snapshots on Render PostgreSQL.
  - Logical backup: `pg_dump --format=custom --no-owner "$DATABASE_URL" > backup.dump`.
  - Restore into a **staging/fresh** DB first: `pg_restore --no-owner --dbname="$TARGET_DB_URL" backup.dump`.
- **Managed Redis 7:** Use internal network URL or `rediss://` TLS URL, private IP allow-list (`ipAllowList: []` in `render.yaml`), and keep `REDIS_REQUIRED=false` so cache outages degrade gracefully.

---

## 7. HTTPS & Reverse Proxy

- On **Render**, TLS certificates, renewal, and HTTP→HTTPS redirection are automatic.
- On self-hosted VPS deployments, use **`deploy/nginx.conf`** with Let's Encrypt / Certbot certificates, `TLSv1.2 TLSv1.3`, HSTS, `server_tokens off`, `client_max_body_size 1m`, timeouts, and `X-Request-ID` / `X-Forwarded-For` forwarding.

---

## 8. CI/CD Release Pipeline

- **CI (`.github/workflows/ci.yml`):** Runs on push/PR to `main` (Postgres 16 + Redis 7, Ruff, Alembic upgrade/check, Pytest).
- **CD (`.github/workflows/deploy.yml`):** Triggered only on `release: [published]` or manual `workflow_dispatch`. Re-runs Ruff, migrations, Pytest, builds `target: production`, verifies `whoami == appuser`, pushes to GHCR on published releases, and triggers `RENDER_DEPLOY_HOOK_URL` if configured in GitHub Secrets.

---

## 9. Remaining Steps to Deploy to Render (When You Approve)

1. Push the repository to GitHub (after reviewing files & committing).
2. In Render Dashboard → **New → Blueprint** → select the repo (reads `render.yaml`).
3. Confirm plan/billing (free tiers have sleep/expiration limits on Render).
4. Run `alembic upgrade head` once against the provisioned Render database (from Render Shell or local machine with `DATABASE_URL`).
5. Copy Render's Deploy Hook URL into GitHub repo secret `RENDER_DEPLOY_HOOK_URL` (optional, for release automation).
6. Run smoke tests:
   ```bash
   SMOKE_BASE_URL=https://<your-render-service>.onrender.com python3 scripts/smoke_test.py
   ```

---

## 10. Rollback Strategy

- **Application rollback:** Re-deploy the previous image tag (`ghcr.io/<owner>/<repo>:<prev-sha>`) or use Render's **Rollback** button on a prior deploy.
- **Database rollback:** Prefer **forward-fix** additive migrations; only run `alembic downgrade -1` after verifying the downgrade won't drop production data and taking a snapshot.

---

## 11. Known Limitations

- No live cloud deployment executed yet (no credentials/billing approval).
- No formal penetration test, Prometheus/Grafana metrics, or OpenTelemetry tracing backend yet.
- HS256 JWT rotation signs out active users immediately.
- `uvicorn --workers 2` runs without Gunicorn process supervision (suitable for single-container PaaS; Kubernetes/ECS can scale replicas horizontally).
