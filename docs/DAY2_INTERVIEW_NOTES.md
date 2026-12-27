# ResolveHQ — Day 2 Interview Notes (15 Questions)

15 interview-ready Q&As grounded in ResolveHQ's PostgreSQL + SQLAlchemy 2.x + Alembic implementation.

---

### 1. Why normalize into 6 tables (`users`, `teams`, `categories`, `tickets`, `comments`, `ticket_history`) instead of putting everything in one table?
Normalization avoids duplicate data and update anomalies. If a team is renamed, we update one row in `teams` instead of thousands of rows in `tickets` and `users`. Putting comments or history as repeated columns or JSON blobs also makes indexing, filtering, foreign-key integrity, and author attribution much harder.

### 2. What is the difference between a primary key and a foreign key?
A **primary key (PK)** uniquely identifies each row within its own table (`NOT NULL` + `UNIQUE`, automatically indexed in PostgreSQL — e.g., `tickets.id`). A **foreign key (FK)** references a PK (or unique key) in another table (e.g., `tickets.team_id -> teams.id`), enforcing referential integrity so you cannot insert an orphan ticket referencing a nonexistent team.

### 3. How does a one-to-many relationship map to database tables?
The "many" side always stores the foreign key pointing to the "one" side. For example, one team has many users, so `users` holds `team_id -> teams.id`; one ticket has many comments, so `comments` holds `ticket_id -> tickets.id`. In SQLAlchemy, both models expose `relationship(..., back_populates=...)` so you can navigate both directions in Python.

### 4. Why do `tickets.created_by_id` and `tickets.assigned_to_id` need `foreign_keys=...` in SQLAlchemy `relationship()`?
Both columns reference the same target table (`users.id`). Without explicitly specifying `foreign_keys=[created_by_id]` and `foreign_keys=[assigned_to_id]`, SQLAlchemy raises `AmbiguousForeignKeysError` because it cannot tell which column joins `created_tickets` vs. `assigned_tickets`.

### 5. Explain the difference between `ON DELETE CASCADE`, `SET NULL`, and `RESTRICT` using ResolveHQ examples.
- **`CASCADE`:** Deleting a parent deletes its children (`comments.ticket_id`, `ticket_history.ticket_id` — neither makes sense without its ticket).
- **`SET NULL`:** Deleting a parent clears the FK column (`tickets.assigned_to_id`, `tickets.team_id`, `tickets.category_id`, `users.team_id` — tickets and users remain intact).
- **`RESTRICT`:** Blocks deleting a parent while child rows exist (`tickets.created_by_id`, `comments.author_id`, `ticket_history.actor_id` — protects audit history; we deactivate users with `is_active = false` instead).

### 6. Why did we index foreign-key columns explicitly in PostgreSQL?
PostgreSQL automatically creates indexes for `PRIMARY KEY` and `UNIQUE` constraints, **not** for `FOREIGN KEY` columns. Without explicit indexes on columns like `tickets.team_id`, `tickets.assigned_to_id`, and `comments.ticket_id`, joins, filters, and parent `DELETE` checks can degrade into sequential scans as tables grow.

### 7. What is a composite index, and why does column order matter?
A composite index covers multiple columns together, such as `ix_tickets_team_status (team_id, status)` for manager workload reports. Because B-tree indexes follow the **leftmost-prefix rule**, `(team_id, status)` efficiently accelerates queries filtering by `team_id` alone or `team_id + status`, but is far less helpful for queries filtering by `status` alone (which is why we also keep `ix_tickets_status`).

### 8. What is the difference between `UNIQUE`, `NOT NULL`, and `CHECK` constraints?
- **`NOT NULL`:** Column must always have a value (e.g., `tickets.title`).
- **`UNIQUE`:** No two rows may share the same value (e.g., `users.email`, `teams.name`).
- **`CHECK`:** Row value must satisfy a boolean expression (e.g., `version >= 1`, or valid `status`/`priority`/`role` values).
Enforcing constraints in PostgreSQL protects data integrity even if bugs or external scripts bypass the FastAPI app.

### 9. What is the difference between `default` and `server_default` in SQLAlchemy?
- `default=...` runs in **Python** when SQLAlchemy constructs/flushes an `INSERT`.
- `server_default=...` is defined in the **database DDL** (`DEFAULT 'open'`, `DEFAULT now()`), so even raw SQL inserts outside the app get the default.
Using both (e.g., on `status`, `priority`, `version`, `is_active`) gives consistent behavior from both ORM code and direct SQL.

### 10. What changed in SQLAlchemy 2.x compared to 1.x model definitions?
SQLAlchemy 2.x replaces untyped `Column(...)` + `declarative_base()` with `DeclarativeBase`, `Mapped[T]`, and `mapped_column(...)`. Python type annotations (like `str | None` vs. `str`) drive both IDE/mypy type checking and column nullability, and queries use unified `select(...)` statements instead of the legacy `session.query(...)` API.

### 11. What is lazy loading vs. eager loading, and what is the N+1 query problem?
- **Lazy loading (default):** Accessing `ticket.comments` triggers a separate `SELECT` query *only when accessed*.
- **N+1 problem:** Fetching 50 tickets takes **1** query; looping over them and reading `ticket.comments` or `ticket.created_by` with lazy loading fires **50 extra queries** (total 51).
- **Eager loading (fix):** Use `selectinload()` (great for one-to-many collections like `comments`, emits 1 extra `WHERE ticket_id IN (...)` query) or `joinedload()` (great for many-to-one objects like `created_by`, uses a SQL `JOIN`).

### 12. Why did we use `Enum(native_enum=False, create_constraint=True)` instead of a PostgreSQL native `ENUM`?
Native PostgreSQL `ENUM` types require special `ALTER TYPE` DDL and make dropping/renaming values painful in Alembic migrations. Using `VARCHAR` with a `CHECK` constraint enforces the exact same allowed set at the DB level while remaining far easier to evolve safely. The trade-off is that SQLAlchemy sizes the `VARCHAR` to the longest current member (e.g., `11` for `in_progress`), so longer new values require widening the column.

### 13. Why does `tickets` have a `version` column?
For **optimistic locking**. When two agents fetch ticket #5 (`version = 1`) and both submit edits, the first update runs `UPDATE tickets SET ..., version = 2 WHERE id = 5 AND version = 1` (succeeds, 1 row updated). The second update checks `WHERE id = 5 AND version = 1` (0 rows updated) and returns **`409 Conflict`**, preventing silent lost updates without holding long database row locks.

### 14. Why use Alembic instead of `Base.metadata.create_all()`?
`create_all()` only creates missing tables — it never alters columns, adds constraints/indexes, drops obsolete fields, or tracks migration history across environments. Alembic versions every schema change as Python scripts (`upgrade()` / `downgrade()`), records the current version in `alembic_version`, supports autogeneration with manual review, and lets every teammate and CI/prod DB apply the exact same ordered changes.

### 15. How do ResolveHQ's Day 2 tests verify real PostgreSQL constraints without polluting development data?
In `tests/conftest.py`, each test opens a DB connection, begins an outer transaction, and binds a `Session` with `join_transaction_mode="create_savepoint"`. Even when a test calls `session.commit()`, SQLAlchemy only releases an inner savepoint; at teardown, the outer transaction rolls back cleanly. For the migration test, we create a temporary uniquely named PostgreSQL schema, run `alembic upgrade head` and `downgrade base` inside it, and drop that temporary schema in `finally`.
