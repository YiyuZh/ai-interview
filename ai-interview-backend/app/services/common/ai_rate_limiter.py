"""Redis-backed (with in-memory fallback) rate limiter & budget guardrail for platform-funded AI calls.

Personal API keys (`source="user_*"`) are never throttled by this limiter.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Optional

from app.core.config import settings
from app.exceptions.http_exceptions import RateLimitExceededError
from app.services.common.redis import redis_client

logger = logging.getLogger(__name__)


class PlatformAIRateLimiter:
    """Enforces per-user hourly, per-user daily, and global daily caps on platform-funded AI calls."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._memory_counts: dict[str, tuple[int, float]] = {}

    @staticmethod
    def _window_keys(user_id: Optional[int | str]) -> tuple[str, str, str, int, int]:
        now = datetime.now(timezone.utc)
        hour_bucket = now.strftime("%Y%m%d%H")
        day_bucket = now.strftime("%Y%m%d")
        uid = str(user_id) if user_id is not None else "anonymous"
        seconds_to_next_hour = max(60, 3600 - (now.minute * 60 + now.second))
        seconds_to_next_day = max(300, 86400 - (now.hour * 3600 + now.minute * 60 + now.second))
        return (
            f"ai_platform_quota:hour:{uid}:{hour_bucket}",
            f"ai_platform_quota:day:{uid}:{day_bucket}",
            f"ai_platform_quota:global:{day_bucket}",
            seconds_to_next_hour,
            seconds_to_next_day,
        )

    @staticmethod
    def _limits() -> tuple[int, int, int]:
        hourly = max(1, int(getattr(settings, "PLATFORM_AI_HOURLY_LIMIT", 20) or 20))
        daily = max(hourly, int(getattr(settings, "PLATFORM_AI_DAILY_LIMIT", 60) or 60))
        global_daily = max(daily, int(getattr(settings, "PLATFORM_AI_GLOBAL_DAILY_LIMIT", 400) or 400))
        return hourly, daily, global_daily

    def _mem_get(self, key: str) -> int:
        now = time.monotonic()
        with self._lock:
            entry = self._memory_counts.get(key)
            if not entry:
                return 0
            count, expires_at = entry
            if now >= expires_at:
                self._memory_counts.pop(key, None)
                return 0
            return count

    def _mem_incr(self, key: str, ttl_seconds: int) -> int:
        now = time.monotonic()
        with self._lock:
            entry = self._memory_counts.get(key)
            if not entry or now >= entry[1]:
                self._memory_counts[key] = (1, now + ttl_seconds)
                return 1
            new_count = entry[0] + 1
            self._memory_counts[key] = (new_count, entry[1])
            return new_count

    async def _read_counts(self, hour_key: str, day_key: str, global_key: str) -> tuple[int, int, int, bool]:
        try:
            pipe = redis_client.pipeline()
            pipe.get(hour_key)
            pipe.get(day_key)
            pipe.get(global_key)
            values = await asyncio.wait_for(pipe.execute(), timeout=1.5)
            return (
                int(values[0] or 0),
                int(values[1] or 0),
                int(values[2] or 0),
                True,
            )
        except Exception as exc:
            logger.debug("Platform AI limiter Redis read failed, using in-memory fallback: %s", exc)
            return (
                self._mem_get(hour_key),
                self._mem_get(day_key),
                self._mem_get(global_key),
                False,
            )

    async def _increment_counts(
        self,
        hour_key: str,
        day_key: str,
        global_key: str,
        use_redis: bool,
    ) -> tuple[int, int, int]:
        if use_redis:
            try:
                pipe = redis_client.pipeline()
                pipe.incr(hour_key)
                pipe.expire(hour_key, 3700)
                pipe.incr(day_key)
                pipe.expire(day_key, 90000)
                pipe.incr(global_key)
                pipe.expire(global_key, 90000)
                res = await asyncio.wait_for(pipe.execute(), timeout=1.5)
                return int(res[0]), int(res[2]), int(res[4])
            except Exception as exc:
                logger.debug("Platform AI limiter Redis incr failed, using in-memory fallback: %s", exc)
        return (
            self._mem_incr(hour_key, 3700),
            self._mem_incr(day_key, 90000),
            self._mem_incr(global_key, 90000),
        )

    async def enforce(self, user_id: Optional[int | str] = None) -> dict[str, int]:
        """Check and consume one platform-funded AI call, or raise RateLimitExceededError (HTTP 429)."""
        hourly_limit, daily_limit, global_daily_limit = self._limits()
        hour_key, day_key, global_key, retry_hour, retry_day = self._window_keys(user_id)
        hour_used, day_used, global_used, use_redis = await self._read_counts(hour_key, day_key, global_key)

        if global_used >= global_daily_limit:
            raise RateLimitExceededError(
                message=(
                    "今日平台免费体验总额度已用完，请明日再试，或在右上角「个人设置」中绑定自己的 DeepSeek / OpenAI API Key 后继续使用。"
                ),
                data={
                    "scope": "global_daily",
                    "limit": global_daily_limit,
                    "retry_after_seconds": retry_day,
                    "hourly_remaining": 0,
                    "daily_remaining": 0,
                },
            )
        if hour_used >= hourly_limit:
            wait_min = max(1, (retry_hour + 59) // 60)
            raise RateLimitExceededError(
                message=(
                    f"当前账号本小时平台免费 AI 调用已达上限（{hourly_limit} 次/小时），"
                    f"请约 {wait_min} 分钟后再试，或在「个人设置」中绑定自己的 API Key 解除限制。"
                ),
                data={
                    "scope": "user_hourly",
                    "limit": hourly_limit,
                    "retry_after_seconds": retry_hour,
                    "hourly_remaining": 0,
                    "daily_remaining": max(0, daily_limit - day_used),
                },
            )
        if day_used >= daily_limit:
            raise RateLimitExceededError(
                message=(
                    f"当前账号今日平台免费 AI 调用已达上限（{daily_limit} 次/日），"
                    "请明日再试，或在「个人设置」中绑定自己的 API Key 解除限制。"
                ),
                data={
                    "scope": "user_daily",
                    "limit": daily_limit,
                    "retry_after_seconds": retry_day,
                    "hourly_remaining": 0,
                    "daily_remaining": 0,
                },
            )

        new_hour, new_day, new_global = await self._increment_counts(
            hour_key, day_key, global_key, use_redis=use_redis
        )
        return {
            "hourly_limit": hourly_limit,
            "hourly_remaining": max(0, hourly_limit - new_hour),
            "daily_limit": daily_limit,
            "daily_remaining": max(0, daily_limit - new_day),
            "global_daily_limit": global_daily_limit,
            "global_daily_remaining": max(0, global_daily_limit - new_global),
        }

    async def get_status(self, user_id: Optional[int | str] = None) -> dict[str, Any]:
        hourly_limit, daily_limit, global_daily_limit = self._limits()
        hour_key, day_key, global_key, _, _ = self._window_keys(user_id)
        hour_used, day_used, global_used, _ = await self._read_counts(hour_key, day_key, global_key)
        return {
            "hourly_limit": hourly_limit,
            "hourly_remaining": max(0, hourly_limit - hour_used),
            "daily_limit": daily_limit,
            "daily_remaining": max(0, daily_limit - day_used),
            "global_daily_limit": global_daily_limit,
            "global_daily_remaining": max(0, global_daily_limit - global_used),
        }

    def reset_local(self) -> None:
        with self._lock:
            self._memory_counts.clear()


platform_ai_rate_limiter = PlatformAIRateLimiter()
