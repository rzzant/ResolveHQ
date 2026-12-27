# ResolveHQ — Day 3 Authentication & Authorization

Design and implementation notes for ResolveHQ's password security, JWT authentication, Pydantic v2 schemas, and role-based access control (RBAC).

---

## 1. Architecture Overview

ResolveHQ separates authentication into clean, testable layers:

```mermaid
flowchart LR
    Client["Client / Swagger UI"] --> Route["app/api/v1/auth.py\n(HTTP status, routing)"]
    Route --> Schema["app/schemas/\n(Pydantic v2 validation & safe output)"]
    Route --> Deps["app/api/deps.py\n(Bearer extraction, get_current_user, require_roles)"]
    Route --> Service["app/services/auth_service.py\n(register, authenticate, issue token)"]
    Deps --> Security["app/core/security.py\n(Argon2id & PyJWT)"]
    Service --> Security
    Service --> DB["PostgreSQL 16 (users table)"]
    Deps --> DB
```

- **Routes** stay thin: parse input, call service/deps, map domain exceptions to HTTP responses (`401`, `409`).
- **Schemas** separate input (`UserRegister`, `UserLogin`) from output (`UserResponse`, `UserPublicResponse`) so `password_hash` can never leak.
- **Services** own business rules (email normalization, duplicate checks, server-side default role assignment, generic login errors).
- **Security module** isolates cryptographic primitives (Argon2id hashing and PyJWT encode/decode).
- **Dependencies** enforce authentication (`get_current_user`) and role authorization (`require_roles`).

No database migration was needed for Day 3: the Day 2 `users` table already includes `password_hash` (`VARCHAR(255) NOT NULL`), `role` (`user_role`, default `'customer'`), `is_active` (`BOOLEAN NOT NULL DEFAULT true`), and unique indexed `email`.

---

## 2. Password Hashing (Argon2id)

- Library: **`argon2-cffi`** (`PasswordHasher()` uses **Argon2id** by default, OWASP's recommended memory-hard password-hashing algorithm).
- Plaintext passwords are never stored, returned, or logged.
- `verify_password()` catches `VerifyMismatchError`, `VerificationError`, and `InvalidHashError` and returns `False`.
- **Enumeration timing mitigation:** When `POST /login` receives an email that does not exist, `verify_dummy_password()` still runs an Argon2id verification against a pre-hashed dummy string so failed login latency is more consistent.

---

## 3. JWT Lifecycle & Configuration

Library: **`PyJWT`** (actively maintained; avoids legacy unmaintained JWT libraries).

Configuration comes from `.env` via `app.core.config.Settings`:
- `JWT_SECRET_KEY` (required; never hardcoded or committed)
- `JWT_ALGORITHM` (default: `HS256`)
- `ACCESS_TOKEN_EXPIRE_MINUTES` (default: `30`)

Claims issued by `create_access_token()`:

| Claim | Value | Purpose |
| --- | --- | --- |
| `sub` | `str(user.id)` | Subject identifying the user |
| `role` | `user.role.value` | User's role at issuance |
| `type` | `"access"` | Distinguishes access tokens from future token types |
| `iat` | UTC timestamp | Issued-at time |
| `exp` | `iat + expire_minutes` | Hard expiration time |

Validation rules in `decode_access_token()`:
- Verifies signature using `settings.jwt_secret_key`.
- Pins `algorithms=[settings.jwt_algorithm]` (prevents algorithm-confusion and `alg: none` attacks).
- Requires claims `["sub", "role", "type", "iat", "exp"]`.
- Rejects any token where `type != "access"`, `sub` isn't a valid integer, or `role` isn't a valid `UserRole`.
- Checks `is_active` against the database inside `get_current_user()` so deactivated users cannot keep using old tokens.

---

## 4. Authentication vs. Authorization & RBAC

- **Authentication (`401 Unauthorized`):** "Who are you?" Handled by `get_current_user` using `HTTPBearer(auto_error=False)`.
- **Authorization (`403 Forbidden`):** "Are you allowed to do this?" Handled by `require_roles(*allowed_roles)`.

Reusable dependencies exported from `app/api/deps.py`:
- `get_current_user` — any authenticated active user
- `require_customer` — `customer` only
- `require_agent` — `agent` only
- `require_manager` — `manager` only
- `require_staff` — `agent` or `manager`
- `require_roles(...)` — custom role combinations

**Why `HTTPBearer` instead of `OAuth2PasswordBearer`?**
`POST /api/v1/auth/login` accepts a JSON body (`email` + `password`). `OAuth2PasswordBearer` expects form-encoded `username`/`password` in Swagger UI's Authorize modal, whereas `HTTPBearer` provides a clean Bearer-token paste box that matches our JSON login contract.

**Privilege-escalation protection:**
- `UserRegister` sets `model_config = ConfigDict(extra="forbid")`, rejecting requests containing `role`, `is_active`, or `team_id` with `422 Unprocessable Entity`.
- `register_user()` also hardcodes `role=UserRole.CUSTOMER`, `is_active=True`, `team_id=None` server-side (defense in depth).

---

## 5. API Endpoints (`/api/v1/auth`)

| Method | Path | Auth | Success | Errors |
| --- | --- | --- | --- | --- |
| `POST` | `/api/v1/auth/register` | Public | `201 Created` (`UserResponse`) | `409 Conflict` (duplicate email), `422` (validation / forbidden extra field) |
| `POST` | `/api/v1/auth/login` | Public | `200 OK` (`Token`: `access_token`, `token_type: "bearer"`) | `401 Unauthorized` (`Invalid email or password.`), `422` |
| `GET` | `/api/v1/auth/me` | Bearer JWT | `200 OK` (`UserResponse`) | `401 Unauthorized` (missing, malformed, invalid, or expired token) |

---

## 6. Security Decisions & Known Limitations

Implemented controls:
- Argon2id password hashing with per-password random salt
- Signed, expiring JWTs with strict claim & algorithm checking
- Generic login error responses (`Invalid email or password.`)
- Dummy Argon2id check on missing emails
- Active-user DB lookup on authenticated requests
- Role-escalation blocked at both schema (`extra="forbid"`) and service layers
- Safe serialization (`UserResponse` / `UserPublicResponse` never include `password_hash`)
- Secrets read strictly from environment variables (`.env` gitignored and dockerignored)

Known limitations (not production-audited):
- **No refresh tokens or token revocation list:** Short-lived access tokens (`30 min`) are used; revoking an active user works immediately because `get_current_user` checks `user.is_active` in PostgreSQL, but full session logout/refresh-token rotation is left as a future enhancement.
- **No rate limiting / brute-force lockout** on `/login` or `/register` yet.
- **No email verification or password reset flow.**
- **No HTTPS/TLS termination** in local Docker dev (must sit behind TLS in deployment).
- **HS256 symmetric signing** is simple for a single API service; microservices that verify tokens independently would typically prefer asymmetric keys (e.g., RS256/EdDSA).
- Not yet subjected to a formal security audit or penetration test.
