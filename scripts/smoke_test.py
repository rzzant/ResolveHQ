"""Reusable non-destructive smoke test for ResolveHQ deployments.

Usage:
    SMOKE_BASE_URL=http://localhost:8001 python3 scripts/smoke_test.py
    SMOKE_BASE_URL=https://your-service.onrender.com python3 scripts/smoke_test.py

No users, tickets, or comments are created, and no secrets are printed.
"""

from __future__ import annotations

import json
import os
import ssl
import sys
import urllib.error
import urllib.request

BASE_URL = os.environ.get("SMOKE_BASE_URL", "http://localhost:8001").rstrip("/")
TIMEOUT_SECONDS = float(os.environ.get("SMOKE_TIMEOUT_SECONDS", "10"))


def _request(
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
) -> tuple[int, str, dict[str, str]]:
    url = f"{BASE_URL}{path}"
    req = urllib.request.Request(url, headers=headers or {}, method=method)
    context = ssl.create_default_context() if url.startswith("https://") else None
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS, context=context) as resp:
            return resp.status, resp.read().decode("utf-8"), dict(resp.headers)
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode("utf-8"), dict(err.headers)


def _header(headers: dict[str, str], name: str) -> str | None:
    target = name.lower()
    for key, value in headers.items():
        if key.lower() == target:
            return value
    return None


def main() -> int:
    failures: list[str] = []

    def check(label: str, ok: bool, detail: str = "") -> None:
        status = "PASS" if ok else "FAIL"
        suffix = f" ({detail})" if detail else ""
        print(f"[{status}] {label}{suffix}")
        if not ok:
            failures.append(f"{label}{suffix}")

    print(f"Running ResolveHQ smoke tests against: {BASE_URL}")

    # 1. GET /health
    code, body, headers = _request("GET", "/health", headers={"X-Request-ID": "smoke-health"})
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        payload = {}
    check("GET /health -> 200", code == 200 and payload.get("status") == "ok", f"status={code}")
    check("X-Request-ID propagated", _header(headers, "X-Request-ID") == "smoke-health")

    # 2. GET /ready
    code, body, _ = _request("GET", "/ready")
    try:
        ready = json.loads(body)
    except json.JSONDecodeError:
        ready = {}
    check("GET /ready -> 200", code == 200 and ready.get("status") == "ready", f"status={code}")

    # 3. GET /docs & /openapi.json
    code, _, _ = _request("GET", "/docs")
    check("GET /docs -> 200", code == 200, f"status={code}")

    code, body, _ = _request("GET", "/openapi.json")
    try:
        oapi = json.loads(body)
    except json.JSONDecodeError:
        oapi = {}
    paths = oapi.get("paths", {})
    check(
        "GET /openapi.json -> 200 with auth & tickets paths",
        code == 200 and "/api/v1/auth/login" in paths and "/api/v1/tickets" in paths,
        f"status={code}, path_count={len(paths)}",
    )

    # 4. Invalid request ID sanitized
    _, _, bad_headers = _request("GET", "/health", headers={"X-Request-ID": "bad value!"})
    returned_id = _header(bad_headers, "X-Request-ID")
    check("Invalid X-Request-ID sanitized", bool(returned_id) and returned_id != "bad value!")

    # 5. Standardized 404 envelope
    code, body, _ = _request("GET", "/api/v1/__smoke_missing__", headers={"X-Request-ID": "smoke-404"})
    try:
        err = json.loads(body).get("error", {})
    except json.JSONDecodeError:
        err = {}
    check(
        "GET nonexistent -> 404 standard error envelope",
        code == 404 and err.get("code") == "RESOURCE_NOT_FOUND" and err.get("request_id") == "smoke-404",
        f"status={code}",
    )

    # 6. Auth endpoint availability without token -> 401
    code, body, _ = _request("GET", "/api/v1/auth/me")
    try:
        err = json.loads(body).get("error", {})
    except json.JSONDecodeError:
        err = {}
    check(
        "GET /api/v1/auth/me unauthenticated -> 401",
        code == 401 and err.get("code") == "UNAUTHORIZED",
        f"status={code}",
    )

    if failures:
        print(f"\nSmoke test FAILED ({len(failures)} check(s) failed).")
        return 1

    print("\nAll smoke tests PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
