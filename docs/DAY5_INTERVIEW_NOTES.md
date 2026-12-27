# ResolveHQ — Day 5 Interview Notes (25 Questions)

25 interview-ready Q&As based on ResolveHQ's comments, teams, categories, and workload reporting implementation.

---

### 1. Why model comments as a nested REST resource (`/api/v1/tickets/{ticket_id}/comments`)?
A comment only exists inside a parent ticket. Nesting expresses that ownership hierarchy clearly, makes authorization checks natural (load and authorize `{ticket_id}` first), and keeps URLs self-documenting.

### 2. When reading `GET /api/v1/tickets/{ticket_id}/comments/{comment_id}`, why check BOTH `comment_id` and `ticket_id`?
To prevent cross-ticket access bugs. If a caller passes their own `ticket_id` with another ticket's `comment_id`, querying only by `comment_id` would leak a private comment. Filtering by `Comment.id == comment_id AND Comment.ticket_id == ticket_id` prevents that IDOR bug.

### 3. How does `comment_service.py` avoid duplicating ticket authorization logic?
Every comment operation calls `get_ticket_for_user(db, ticket_id, current_user)` from `ticket_service.py`. That single helper enforces role scoping, object-level ownership, and `deleted_at IS NULL` (blocking archived tickets automatically).

### 4. What is an IDOR vulnerability in nested endpoints, and how does ResolveHQ block it?
An attacker guesses another user's `ticket_id` or `comment_id` to read or post private messages. ResolveHQ scopes the parent ticket lookup in SQL and returns **`404 Not Found`** for unauthorized or archived tickets, while `CommentCreate` uses `extra="forbid"` to block `author_id` spoofing.

### 5. Why order comments oldest-first (`created_at ASC, id ASC`)?
Discussion threads read chronologically from initial report to latest reply. Adding `id ASC` as a deterministic tie-breaker guarantees stable pagination if two comments share the same timestamp.

### 6. Why did we keep `User.team_id` as a one-to-many FK instead of adding a many-to-many join table?
YAGNI (You Aren't Gonna Need It). ResolveHQ's existing schema models each user in at most one team (`team_id`). Preserving that model avoids unrequested schema churn, simplifies SQL scoping (`Ticket.team_id == manager.team_id`), and stays easy to explain.

### 7. What happens to historical tickets if a user is removed from a team?
`remove_team_member()` only sets `user.team_id = None`. The `users` row stays intact, so `tickets.created_by_id`, `comments.author_id`, and `ticket_history.actor_id` keep valid foreign keys and full audit history.

### 8. Why prevent a manager from removing themselves from their own team?
In a single-team-per-user design without a separate super-admin role, a manager removing themselves would leave the team with no manager able to administer it or assign its tickets. We reject it with `400 Bad Request`.

### 9. Why deactivate categories (`is_active = false`) instead of deleting them?
Deleting a category would either fail (`RESTRICT`), wipe historical context (`SET NULL`), or destroy tickets (`CASCADE` — unacceptable!). Soft-deactivation hides the category from new-ticket dropdowns while keeping every historical ticket readable with its original category name.

### 10. How does ResolveHQ enforce that inactive categories cannot be used on new tickets?
`_ensure_category_exists()` in `ticket_service.py` checks both existence (`404` if missing) and `category.is_active` (`409 Conflict` if inactive). Because both `create_ticket()` and `update_ticket()` call it, neither new tickets nor edits can select a deactivated category.

### 11. Why return `items`, `total`, `limit`, and `offset` in paginated comment lists?
Clients need `items` to render the current page, `total` to show "Showing 1–20 of 53" or know when to stop paginating, and `limit`/`offset` to confirm the exact slice returned.

### 12. Why run workload aggregation in PostgreSQL instead of Python?
Loading all tickets into Python wastes network bandwidth, RAM, and CPU as the table grows. PostgreSQL executes `COUNT`/`SUM`/`CASE`/`GROUP BY` close to the data, returning just one small summary row per agent.

### 13. What is the difference between `COUNT(*)` and `COUNT(column)` in SQL?
`COUNT(*)` counts every row in the group (including `NULL` rows produced by a `LEFT OUTER JOIN`). `COUNT(column)` skips `NULL` values. On a `LEFT JOIN` for a zero-ticket agent, `COUNT(*)` would mistakenly return `1` instead of `0`!

### 14. How does conditional aggregation (`SUM(CASE WHEN ... THEN 1 ELSE 0 END)`) work?
It computes multiple filtered counts inside a **single** table scan and `GROUP BY` query. ResolveHQ computes `open_count`, `assigned_count`, `in_progress_count`, `resolved_count`, and `total_active_count` in one SQL round-trip instead of five separate queries per agent.

### 15. Why must `tickets.deleted_at IS NULL` go in the `LEFT JOIN ... ON` clause rather than `WHERE`?
Putting a filter on the right-hand table (`tickets`) inside `WHERE` discards rows where `tickets` columns are `NULL` — turning a `LEFT OUTER JOIN` into an `INNER JOIN` and hiding agents who have zero tickets (or only archived tickets). Putting it in `ON` excludes archived tickets *before* matching while keeping every agent row with `0` counts.

### 16. Why use `COALESCE(..., 0)` around `SUM(...)` in SQL reports?
In SQL, `SUM` over zero matching rows (or all `NULL`s) returns `NULL`. Wrapping with `COALESCE(..., 0)` guarantees clean integer `0` values in the database result and Pydantic JSON response.

### 17. Why use SQLAlchemy 2.x `select()` instead of legacy `session.query()`?
`select()` is unified across Core and ORM, supports modern Python type inference, works identically with sync and async sessions, and makes `outerjoin()`, `subquery()`, and `group_by()` explicit and composable.

### 18. How does `create_team()` stay atomic?
Creating the team and setting `manager.team_id = team.id` happen in the **same transaction** (`db.flush()` gets `team.id`, assign `manager.team_id`, single `db.commit()`). If either step fails, `db.rollback()` prevents orphan teams with no manager.

### 19. How does `create_comment()` keep audit history consistent?
`comment_service.create_comment()` inserts both the `Comment` and `TicketHistory(action="comment_added")` before a single `db.commit()`. If the history insert fails, the comment is rolled back too.

### 20. What causes N+1 queries when listing comments, and how did ResolveHQ prevent it?
If each serialized `CommentResponse` accesses `comment.author` under lazy loading, listing 20 comments triggers `1 + 20 = 21` SQL queries. Using `joinedload(Comment.author)` fetches the comment and author data in one query.

### 21. Why does `CommentResponse` expose `UserPublicResponse` instead of `UserResponse`?
**Data minimization / privacy:** Other participants on a ticket only need to know the author's `id`, `full_name`, `role`, and `team_id` — not their personal `email`, `is_active` flag, or account timestamps (and never `password_hash`).

### 22. Which indexes help ResolveHQ's Day 5 queries?
- `ix_comments_ticket_id` (comment list lookups)
- `ix_categories_is_active` (active category dropdowns)
- `ix_users_role`, `ix_users_team_id` (selecting active agents in a manager's team)
- `ix_tickets_assigned_status` (joining tickets by `assigned_to_id` and aggregating by `status`)

### 23. Why check both role and object ownership on `GET /api/v1/reports/workload/{agent_id}`?
An `agent` has the right role to access that route, *but* only for their **own** `agent_id`. A `manager` has the right role, *but* only for agents in their **own** team. Checking both stops horizontal privilege escalation (`403 Forbidden`).

### 24. Why keep `UniqueConstraint` on `teams.name` and `categories.name` even though the service checks for duplicates first?
Two concurrent requests can both pass the initial `SELECT` check before either commits (TOCTOU race condition). The database `UNIQUE` constraint is the final atomic guard, and catching `IntegrityError` + `db.rollback()` turns it into a clean `409 Conflict`.

### 25. Why should you avoid claiming performance gains without benchmarks?
Adding indexes or rewriting queries can have surprising trade-offs (e.g., extra write overhead or PostgreSQL choosing a sequential scan on tiny tables). Good engineering means designing sound SQL (`GROUP BY`, `joinedload`, proper indexes) and measuring with `EXPLAIN ANALYZE` or realistic datasets before citing speedup numbers.
