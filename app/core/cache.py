import json
import logging
from typing import Any

import redis
from redis.exceptions import RedisError

from app.core.config import get_settings

logger = logging.getLogger("resolvehq.cache")

_redis_client: redis.Redis | None = None


def get_redis_client() -> redis.Redis:
    global _redis_client
    if _redis_client is None:
        settings = get_settings()
        _redis_client = redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
        )
    return _redis_client


def reset_redis_client() -> None:
    """Clear the cached Redis client singleton (useful in tests)."""
    global _redis_client
    _redis_client = None


def ping_redis() -> bool:
    try:
        return bool(get_redis_client().ping())
    except (RedisError, OSError):
        logger.warning("redis_ping_failed")
        return False


def _team_version_key(team_id: int) -> str:
    return f"workload:team:{team_id}:ver"


def get_team_workload_version(team_id: int) -> int | None:
    try:
        raw = get_redis_client().get(_team_version_key(team_id))
        return int(raw) if raw is not None else 0
    except (RedisError, OSError, ValueError):
        logger.warning("redis_version_get_failed", extra={"team_id": team_id})
        return None


def team_workload_cache_key(team_id: int, version: int) -> str:
    return f"workload:team:{team_id}:v{version}:summary"


def agent_workload_cache_key(team_id: int | None, agent_id: int, version: int) -> str:
    team_scope = team_id if team_id is not None else "none"
    return f"workload:team:{team_scope}:v{version}:agent:{agent_id}"


def cache_get_json(key: str) -> dict[str, Any] | None:
    try:
        raw = get_redis_client().get(key)
        if raw is None:
            return None
        return json.loads(raw)
    except (RedisError, OSError, json.JSONDecodeError):
        logger.warning("redis_get_failed", extra={"cache_key": key})
        return None


def cache_set_json(key: str, value: dict[str, Any], ttl_seconds: int | None = None) -> bool:
    ttl = (
        ttl_seconds
        if ttl_seconds is not None
        else get_settings().workload_cache_ttl_seconds
    )
    try:
        get_redis_client().setex(key, ttl, json.dumps(value))
        return True
    except (RedisError, OSError, TypeError):
        logger.warning("redis_set_failed", extra={"cache_key": key})
        return False


def invalidate_team_workload(team_id: int | None) -> bool:
    """Bump the team's workload namespace version in O(1); old keys expire via TTL."""
    if team_id is None:
        return False
    try:
        get_redis_client().incr(_team_version_key(team_id))
        return True
    except (RedisError, OSError):
        logger.warning("redis_invalidate_failed", extra={"team_id": team_id})
        return False
