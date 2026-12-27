# ResolveHQ — Day 3 Interview Notes (20 Questions)

20 beginner-friendly, interview-ready Q&As based on ResolveHQ's authentication and authorization implementation.

---

### 1. What is the difference between authentication and authorization?
- **Authentication (AuthN)** verifies *who you are* (e.g., checking email + password at `POST /api/v1/auth/login` or validating a Bearer JWT at `GET /api/v1/auth/me`). Failure returns **`401 Unauthorized`**.
- **Authorization (AuthZ)** verifies *what you are allowed to do* (e.g., `require_manager` checking whether a user has `role == manager`). Failure returns **`403 Forbidden`**.

### 2. What is the difference between password hashing and encryption?
- **Encryption** is two-way: anyone with the decryption key can recover the original plaintext. You should **never** encrypt passwords because a leaked key exposes every user's password.
- **Hashing** is one-way: you cannot reverse a hash back into the plaintext. At login, we hash the submitted password with the stored salt/parameters and compare against `users.password_hash`.

### 3. Why did ResolveHQ choose Argon2id over SHA-256 or MD5?
Fast hashes like MD5 and SHA-256 can be brute-forced at billions of guesses per second on GPUs. **Argon2id** (from `argon2-cffi`, recommended by OWASP) is intentionally slow and **memory-hard**, making GPU/ASIC cracking dramatically more expensive, and it automatically generates a unique random salt per password to defeat rainbow tables.

### 4. What is the structure of a JWT?
A JWT has three Base64URL-encoded parts separated by dots: `header.payload.signature`.
- **Header:** metadata such as `alg` (`HS256`) and `typ` (`JWT`).
- **Payload:** claims like `sub` (user ID), `role`, `type`, `iat`, `exp`.
- **Signature:** cryptographic tag computed over `header.payload` using the secret key.
Note: Base64URL is **encoding, not encryption** — anyone can decode the payload, so never put passwords or secrets inside a JWT.

### 5. What does the JWT signature protect against?
It protects **integrity and authenticity**, not confidentiality. If an attacker decodes a ResolveHQ token, changes `"role": "customer"` to `"role": "manager"`, and sends it back, the signature check in `jwt.decode()` fails immediately because they don't have `JWT_SECRET_KEY`, and our API returns `401 Unauthorized`.

### 6. Why do access tokens need an expiration (`exp`) claim?
If a token is ever stolen (e.g., leaked in browser logs or network capture), an expiration limits the damage window. ResolveHQ sets `ACCESS_TOKEN_EXPIRE_MINUTES=30` and rejects expired tokens with `401`. Without `exp`, a leaked token would grant access forever.

### 7. What is Bearer authentication?
It is an HTTP header convention: `Authorization: Bearer <token>`. Whoever *bears* (presents) a valid token is treated as the authenticated caller. Because tokens act like cash, Bearer tokens must always be sent over HTTPS in production and never placed in URL query strings (where logs store them).

### 8. When should an API return HTTP `401` vs. `403`?
- **`401 Unauthorized`:** Missing, malformed, invalid, or expired token — the server doesn't know who you are (e.g., `GET /api/v1/auth/me` with no token or an expired token).
- **`403 Forbidden`:** You *are* authenticated with a valid token, but your role/permissions forbid the action (e.g., a `customer` hitting a route guarded by `require_manager`).

### 9. Why did ResolveHQ use `HTTPBearer` instead of `OAuth2PasswordBearer`?
`OAuth2PasswordBearer(tokenUrl=...)` expects form-encoded `username` and `password` fields, which works poorly with JSON login APIs in Swagger UI's Authorize button. ResolveHQ's `POST /api/v1/auth/login` accepts JSON (`email`, `password`), so `HTTPBearer(auto_error=False)` gives Swagger a clean Bearer-token paste box and lets our dependency return uniform `401` + `WWW-Authenticate: Bearer` responses.

### 10. How do FastAPI dependencies (`Depends`) help keep auth clean?
Dependencies are reusable, composable functions that FastAPI runs per request. `require_manager` depends on `get_current_user`, which depends on `bearer_scheme` and `get_db`. Routes just declare `current_user: User = Depends(get_current_user)` instead of repeating token parsing and DB lookups everywhere — and tests can cleanly swap `get_db` using `app.dependency_overrides`.

### 11. How does Pydantic v2 help prevent security bugs in ResolveHQ?
1. **Input validation:** `UserRegister` validates `EmailStr`, name length, and password strength before business logic runs.
2. **Blocking extra fields:** `ConfigDict(extra="forbid")` rejects unexpected fields like `"role": "manager"` with `422`.
3. **Output filtering:** `UserResponse` (`from_attributes=True`) acts as an explicit allow-list so `password_hash` is physically excluded from API JSON even though the SQLAlchemy `User` model holds it.

### 12. How does SQLAlchemy handle the duplicate-email race condition during registration?
Checking `SELECT` before `INSERT` catches normal duplicates, *but* two simultaneous requests with the same email can both pass the `SELECT` before either commits. That's why `users.email` has a database `UNIQUE` constraint and `register_user()` wraps `db.commit()` in `try ... except IntegrityError:`, calls `db.rollback()`, and translates it into HTTP `409 Conflict`.

### 13. Why return `"Invalid email or password."` for both nonexistent emails and wrong passwords?
Returning `"Email not found"` vs. `"Wrong password"` enables **user enumeration** — attackers can probe which emails have accounts. ResolveHQ returns the exact same generic `401` message for both cases (and for inactive accounts), and even runs a dummy Argon2id verification on missing emails to reduce timing clues.

### 14. How does Role-Based Access Control (RBAC) work in ResolveHQ?
Permissions are tied to roles (`customer`, `agent`, `manager`) rather than individual users. `require_roles(*allowed_roles)` in `app/api/deps.py` builds a dependency checking `current_user.role in allowed`. Convenience aliases (`require_customer`, `require_agent`, `require_manager`, `require_staff`) make route declarations readable and consistent.

### 15. What is privilege escalation, and how does ResolveHQ block it at registration?
Privilege escalation happens when a user gains higher permissions than intended — for example, sending `{"role": "manager"}` in a signup JSON body (**mass assignment**). ResolveHQ prevents this with two layers:
1. `UserRegister` uses `ConfigDict(extra="forbid")`, rejecting extra fields with `422`.
2. `register_user()` hardcodes `role=UserRole.CUSTOMER` server-side instead of copying fields from client input.

### 16. Why must `JWT_SECRET_KEY` live in environment variables rather than source code?
Hardcoded secrets end up in Git history, forks, logs, and Docker layers — rotating them requires code edits, and anyone with repo access can forge valid tokens for any user/role. Loading `JWT_SECRET_KEY` via `pydantic-settings` from `.env` (gitignored and dockerignored) keeps secrets out of code and lets each environment (dev, CI, prod) use its own key.

### 17. Why does `get_current_user()` still query the database if the JWT is valid?
JWT signatures prove the token was valid *when issued*, not that the user still exists or is still active. Querying `get_user_by_id(db, token_data.user_id)` and checking `user.is_active` lets us block deactivated accounts immediately and always read the user's current role from PostgreSQL instead of trusting a potentially stale `role` claim.

### 18. What are the pros and cons of stateless JWT auth vs. server-side sessions?
- **Stateless JWT (ResolveHQ):** API servers don't need a shared session store (like Redis) just to validate token signatures; scales easily across instances. Trade-off: harder to revoke individual tokens before `exp` without adding a denylist or short expiry + refresh tokens.
- **Server-side sessions:** Instant logout/revocation by deleting the DB/Redis row, smaller cookie payload. Trade-off: requires shared session lookup on every request.

### 19. How do we test auth thoroughly without polluting the development database?
In `tests/test_auth.py`, we override FastAPI's `get_db` dependency with `db_session` (which runs inside an outer PostgreSQL transaction rolled back after every test using `join_transaction_mode="create_savepoint"`). We test happy paths, `409` duplicate email, `422` validation & role-escalation rejection, `401` login & token errors (missing, malformed, wrong signature, expired, wrong type), and `403` RBAC rules using an isolated test-only FastAPI app.

### 20. Name 3 common JWT vulnerabilities and how ResolveHQ mitigates them.
1. **Algorithm confusion / `alg: none`:** Mitigated by passing `algorithms=[settings.jwt_algorithm]` explicitly to `jwt.decode()`.
2. **Weak/hardcoded secret:** Mitigated by generating a 32-byte random secret with `secrets.token_urlsafe(32)` in `.env` (never committed).
3. **Missing expiration or wrong token type accepted:** Mitigated by requiring `["sub", "role", "type", "iat", "exp"]` in `jwt.decode()` and verifying `payload.get("type") == "access"`.
