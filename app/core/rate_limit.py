import ipaddress
import logging
from collections.abc import Callable

from fastapi import HTTPException, Request, status
from redis.exceptions import RedisError

from app.core.cache import get_redis_client
from app.core.config import get_settings

logger = logging.getLogger("resolvehq.ratelimit")


def _is_valid_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def get_client_ip(request: Request) -> str:
    """Resolve client IP safely without trusting spoofed forwarding headers."""
    settings = get_settings()
    if settings.trust_proxy_headers:
        forwarded_for = request.headers.get("x-forwarded-for")
        if forwarded_for:
            candidate = forwarded_for.split(",")[0].strip()
            if _is_valid_ip(candidate):
                return candidate
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def check_rate_limit(bucket: str, client_ip: str, limit: int, window_seconds: int) -> None:
    """Fixed-window Redis counter. Fails open gracefully if Redis is unavailable."""
    key = f"ratelimit:{bucket}:{client_ip}"
    try:
        client = get_redis_client()
        count = int(client.incr(key))
        if count == 1:
            client.expire(key, window_seconds)
        ttl = int(client.ttl(key))
        if ttl < 0:
            client.expire(key, window_seconds)
            ttl = window_seconds
    except (RedisError, OSError):
        logger.warning("rate_limit_redis_unavailable", extra={"bucket": bucket})
        return

    if count > limit:
        retry_after = max(1, ttl)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )


def rate_limit_dependency(bucket: str) -> Callable[[Request], None]:
    def _limiter(request: Request) -> None:
        settings = get_settings()
        if not settings.rate_limit_enabled:
            return
        limit = (
            settings.rate_limit_register_max
            if bucket == "register"
            else settings.rate_limit_login_max
        )
        check_rate_limit(
            bucket=bucket,
            client_ip=get_client_ip(request),
            limit=limit,
            window_seconds=settings.rate_limit_window_seconds,
        )

    return _limiter


limit_register = rate_limit_dependency("register")
limit_login = rate_limit_dependency("login")
