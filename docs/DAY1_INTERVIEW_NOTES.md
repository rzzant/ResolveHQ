# ResolveHQ — Day 1 Interview Notes

Practical backend concepts from Day 1, grounded in the actual ResolveHQ setup.

---

## 1. Docker Compose Networking

Docker Compose automatically creates an isolated **bridge network** for the project. Every service declared in `docker-compose.yml` joins that network and is reachable by its **service name** via Docker's embedded DNS server.

```mermaid
flowchart LR
    Host["Host Machine (Mac)\nlocalhost:8001 / localhost:5433"]
    subgraph Net["Docker Compose Bridge Network"]
        API["api container\nuvicorn :8000"]
        DB["db container\npostgres :5432"]
    end
    Host -->|"8001 -> 8000"| API
    Host -->|"5433 -> 5432"| DB
    API -->|"DATABASE_URL: db:5432"| DB
```

In ResolveHQ:
- Inside `api`, `localhost` means the **`api` container itself**, NOT your Mac and NOT the `db` container.
- Therefore `.env` uses `postgresql+psycopg://...@db:5432/...`.
- Docker DNS resolves `db` to `resolvehq-db-1`'s internal container IP automatically.

---

## 2. Host Ports vs. Container Ports

Port mappings follow the format `"HOST:CONTAINER"`.

| Service | Mapping in `docker-compose.yml` | Host machine uses | Other containers use |
| --- | --- | --- | --- |
| `db` | `"5433:5432"` | `localhost:5433` | `db:5432` |
| `api` | `"8001:8000"` | `localhost:8001` | `api:8000` |

Why we remapped only the **left (host)** side:
- Ports `5432` and `8000` were already occupied on the host by other running Docker projects (`resumeroast-db-1` and `scam_sathi-api-1`).
- Changing the host port avoids collisions on the host machine **without** changing how PostgreSQL listens internally (`5432`) or how `api` connects (`db:5432`).

---

## 3. PostgreSQL Health Checks & Service Dependencies

A container showing `Up` only means its main process started — PostgreSQL may still be initializing its data directory or recovering WAL logs and rejecting connections.

From `docker-compose.yml`:

```yaml
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U $${POSTGRES_USER} -d $${POSTGRES_DB}"]
      interval: 5s
      timeout: 5s
      retries: 5
```

- `pg_isready` actively checks whether PostgreSQL is accepting connections for that user/database.
- Double dollar sign `$${POSTGRES_USER}` escapes Compose host interpolation so the shell **inside** the container expands the env var.
- On the `api` service:

```yaml
    depends_on:
      db:
        condition: service_healthy
```

Plain `depends_on: [db]` only waits for the container to start, not for Postgres to be ready. Adding `condition: service_healthy` prevents startup race conditions.

---

## 4. Database Connectivity (SQLAlchemy 2.x)

From `app/db/session.py`:

```python
engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    echo=settings.debug,
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)

def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
```

Key interview points:
- **`pool_pre_ping=True`:** Tests a pooled connection before handing it out so dropped/stale connections don't cause random request failures.
- **`autoflush=False` / `autocommit=False`:** Gives explicit control over transaction boundaries (critical when we commit a ticket update and its `ticket_history` row atomically).
- **`expire_on_commit=False`:** Keeps loaded attributes readable after `commit()` without firing extra `SELECT` queries.
- **`yield` + `finally: db.close()`:** FastAPI executes code after `yield` even when the endpoint raises `HTTPException` or another error, returning the connection to the pool and preventing leaks.
- **Sync `def` route:** Because SQLAlchemy here is synchronous, `GET /health` uses `def` (not `async def`). FastAPI runs sync routes in a thread pool so blocking I/O does not freeze the event loop.

---

## 5. FastAPI Health Endpoints

Two distinct kinds of health checks:
- **Liveness check:** "Is the Python process running?" (e.g., returning `{"status": "ok"}` with no dependency calls).
- **Readiness check:** "Can this instance actually serve traffic right now?"

ResolveHQ's `GET /health` (`app/main.py`) is a **readiness check**:

```python
@app.get("/health")
def health_check(db: Session = Depends(get_db)) -> dict[str, str]:
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise HTTPException(
            status_code=503,
            detail="Database unavailable",
        )
    return {"status": "ok", "database": "connected"}
```

Why each detail matters:
- `text("SELECT 1")`: SQLAlchemy 2.x requires raw SQL strings to be wrapped in `text()`. `SELECT 1` is the cheapest query that proves a real DB round-trip works.
- Catching `SQLAlchemyError` specifically avoids swallowing unrelated bugs (like `AttributeError` or `KeyError`).
- Returning **`503 Service Unavailable`** (instead of `200` or `500`) tells load balancers, Docker, or Kubernetes that a required dependency is temporarily down.
- Returning a static message `"Database unavailable"` prevents leaking hostnames, passwords, or SQL internals to clients.

---

## 6. Containerization & Deployment Basics

From `Dockerfile` and `.dockerignore`:
- **Layer caching:** `COPY requirements.txt .` and `RUN pip install ...` happen *before* `COPY . .`. When only application code changes, Docker reuses the cached dependency layer and rebuilds quickly.
- **Non-root user (`USER appuser`):** Limits blast radius if the app process is ever compromised.
- **`PYTHONUNBUFFERED=1`:** Ensures logs appear immediately in `docker compose logs` instead of sitting in a buffer.
- **`PYTHONDONTWRITEBYTECODE=1`:** Avoids cluttering the container with `.pyc` files.
- **`.dockerignore`:** Keeps `.env`, `.git`, virtualenvs, caches, and local DB folders out of the build context and image layers (faster builds + no leaked secrets).
- **`--host 0.0.0.0`:** Inside a container, binding to `127.0.0.1` would reject forwarded traffic from the host; `0.0.0.0` binds to all container interfaces.
- **Named volume (`postgres_data`):** Persists PostgreSQL data across container restarts and rebuilds.

---

## 7. Three Interview Questions & Detailed Answers

### Q1. Why does `DATABASE_URL` use `db:5432` when the host port is mapped as `"5433:5432"`?
**Answer:**
Docker Compose places all services in a shared bridge network with built-in DNS, where each service name resolves to that container's private IP. Inside the `api` container, `localhost` refers to the `api` container itself, not the host machine or the `db` container, so `localhost:5433` fails. In the port mapping `"5433:5432"`, `5433` is only the **host-side** port used by tools running on my machine (like `psql` or DBeaver via `localhost:5433`). Inside the Compose network, containers talk directly over their **container** port, so `api` continues connecting to `db:5432`.

---

### Q2. What is the difference between `depends_on: [db]` and `depends_on: db: condition: service_healthy`, and how does `pg_isready` help?
**Answer:**
Plain `depends_on: [db]` only controls container **start order** — Docker starts `api` right after the `db` container process launches, even if PostgreSQL is still initializing or replaying WAL logs and refusing connections. That causes race conditions and startup errors. With a `healthcheck` running `pg_isready -U $POSTGRES_USER -d $POSTGRES_DB`, Docker actively checks whether PostgreSQL is ready to accept connections for that user and database. Setting `condition: service_healthy` tells Compose to wait until that check passes before starting `api`. Note that even after startup, the DB can still go down later, which is why we also keep `pool_pre_ping=True` and a readiness check at `GET /health`.

---

### Q3. Walk through what happens in ResolveHQ when a client calls `GET /health` and the database is down — why is `db.close()` still called, why `def` instead of `async def`, and why HTTP `503`?
**Answer:**
1. FastAPI calls `get_db()`, which opens a `SessionLocal()` session and `yield`s it into `health_check`.
2. `health_check` runs `db.execute(text("SELECT 1"))`. When PostgreSQL is unreachable, SQLAlchemy raises a subclass of `SQLAlchemyError` (such as `OperationalError`).
3. We catch `SQLAlchemyError` specifically and raise `HTTPException(status_code=503, detail="Database unavailable")`. We return `503` because the service is temporarily unable to handle requests due to a down dependency (whereas `200` lies to orchestrators and `500` implies an unhandled bug). We never put `str(exc)` in the response body to avoid leaking internal credentials or topology.
4. FastAPI resumes the generator in `get_db()` after the request finishes (even on exceptions), so the `finally: db.close()` block always runs and returns the connection to the pool.
5. `health_check` is declared as a normal `def` because our SQLAlchemy session is synchronous — FastAPI dispatches sync routes to a worker thread pool so blocking DB I/O doesn't stall the ASGI event loop.
