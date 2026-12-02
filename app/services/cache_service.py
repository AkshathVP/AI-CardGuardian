import json
import logging
from typing import Any, Optional
import redis
from app.core.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

RULES_CACHE_KEY = "cardguardian:active_benefit_rules"
STREAM_KEY = "cardguardian:transaction_stream"


class CacheService:
    def __init__(self) -> None:
        try:
            self.client = redis.Redis.from_url(
                settings.REDIS_URL,
                decode_responses=True,
                socket_connect_timeout=2,
            )
            self.client.ping()
            self.available = True
        except Exception as exc:
            logger.warning("Redis unavailable, running without cache: %s", exc)
            self.client = None
            self.available = False

    def get_json(self, key: str) -> Optional[Any]:
        if not self.available or not self.client:
            return None
        try:
            raw = self.client.get(key)
            return json.loads(raw) if raw else None
        except Exception as exc:
            logger.warning("Redis GET failed for %s: %s", key, exc)
            return None

    def set_json(self, key: str, value: Any, ttl_seconds: int = 300) -> None:
        if not self.available or not self.client:
            return
        try:
            self.client.setex(key, ttl_seconds, json.dumps(value, default=str))
        except Exception as exc:
            logger.warning("Redis SET failed for %s: %s", key, exc)

    def invalidate_rules_cache(self) -> None:
        if not self.available or not self.client:
            return
        try:
            self.client.delete(RULES_CACHE_KEY)
        except Exception as exc:
            logger.warning("Redis DEL failed: %s", exc)

    def publish_transaction_event(self, event_payload: dict) -> Optional[str]:
        """Layer 1: Append incoming transaction event to Redis Stream."""
        if not self.available or not self.client:
            return None
        try:
            return self.client.xadd(
                STREAM_KEY,
                {"payload": json.dumps(event_payload, default=str)},
                maxlen=10000,
            )
        except Exception as exc:
            logger.warning("Redis XADD failed: %s", exc)
            return None


cache_service = CacheService()
