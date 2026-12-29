"""Unit tests for Chinese curly-quote JSON parsing, platform DeepSeek fallback, and AI rate limiting."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.config import settings
from app.exceptions.http_exceptions import RateLimitExceededError, ValidationError
from app.services.client.ai_service import AIService
from app.services.common.ai_rate_limiter import PlatformAIRateLimiter, platform_ai_rate_limiter
from app.services.common.deepseek_config_service import DeepSeekConfigService


@pytest.mark.unit
def test_extract_json_preserves_chinese_curly_quotes_inside_strings():
    raw = (
        '{"score": 5.5, '
        '"feedback": "回答提到“加了缓存”，但缺少‘慢查询定位’与量化数据。", '
        '"rubric_checklist": [{"criterion": "排障过程", "status": "missed", '
        '"evidence": "只说“看了一下数据库慢查询”，未说明具体工具"}]}'
    )
    parsed = AIService._extract_json(raw)
    assert parsed["score"] == 5.5
    assert "“加了缓存”" in parsed["feedback"]
    assert "“看了一下数据库慢查询”" in parsed["rubric_checklist"][0]["evidence"]


@pytest.mark.unit
def test_build_runtime_config_falls_back_to_platform_deepseek_when_enabled(monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_PLATFORM_DEEPSEEK_FALLBACK", True)
    monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", "sk-platform-test-key")
    monkeypatch.setattr(settings, "DEEPSEEK_MODEL", "deepseek-v4-pro")

    user_without_key = SimpleNamespace(
        id=101,
        ai_provider="deepseek",
        deepseek_api_key_encrypted=None,
        deepseek_base_url=None,
        deepseek_model=None,
        openai_api_key_encrypted=None,
        openai_base_url=None,
        openai_model=None,
    )
    cfg = DeepSeekConfigService.build_runtime_config(user_without_key, require_personal_key=True)
    assert cfg["source"] == "platform_deepseek"
    assert cfg["is_platform_default"] is True
    assert cfg["user_id"] == 101
    assert cfg["model"] == "deepseek-v4-pro"

    summary = DeepSeekConfigService.summarize_for_profile(user_without_key)
    assert summary["platform_deepseek_available"] is True
    assert summary["using_platform_deepseek"] is True

    # OpenAI still requires personal key (platform fallback is DeepSeek-only)
    with pytest.raises(ValidationError):
        DeepSeekConfigService.build_runtime_config(
            user_without_key, require_personal_key=True, provider="openai"
        )

    # Personal key takes priority over platform key
    enc = DeepSeekConfigService.encrypt_api_key("sk-personal-own-key")
    user_with_key = SimpleNamespace(**{**user_without_key.__dict__, "deepseek_api_key_encrypted": enc})
    personal_cfg = DeepSeekConfigService.build_runtime_config(user_with_key, require_personal_key=True)
    assert personal_cfg["source"] == "user_deepseek"
    assert personal_cfg["is_platform_default"] is False
    assert personal_cfg["api_key"] == "sk-personal-own-key"


@pytest.mark.unit
def test_platform_rate_limiter_enforces_hourly_daily_and_global_caps(monkeypatch):
    limiter = PlatformAIRateLimiter()
    limiter.reset_local()
    # Force in-memory fallback (simulate offline Redis in unit tests)
    monkeypatch.setattr(
        limiter,
        "_read_counts",
        AsyncMock(
            side_effect=lambda hk, dk, gk: (
                limiter._mem_get(hk),
                limiter._mem_get(dk),
                limiter._mem_get(gk),
                False,
            )
        ),
    )
    monkeypatch.setattr(settings, "PLATFORM_AI_HOURLY_LIMIT", 2)
    monkeypatch.setattr(settings, "PLATFORM_AI_DAILY_LIMIT", 3)
    monkeypatch.setattr(settings, "PLATFORM_AI_GLOBAL_DAILY_LIMIT", 4)

    async def scenario():
        r1 = await limiter.enforce(user_id=1)
        assert r1["hourly_remaining"] == 1
        r2 = await limiter.enforce(user_id=1)
        assert r2["hourly_remaining"] == 0
        # 3rd call for user 1 hits per-user hourly limit (429)
        with pytest.raises(RateLimitExceededError) as exc_info:
            await limiter.enforce(user_id=1)
        assert exc_info.value.status_code == 429
        assert exc_info.value.data["scope"] == "user_hourly"

        # User 2 can still use 2 calls up to global daily cap=4
        await limiter.enforce(user_id=2)
        await limiter.enforce(user_id=2)

        # User 3 hits global daily limit (4 calls already consumed globally)
        with pytest.raises(RateLimitExceededError) as global_exc:
            await limiter.enforce(user_id=3)
        assert global_exc.value.status_code == 429
        assert global_exc.value.data["scope"] == "global_daily"

    asyncio.run(scenario())


@pytest.mark.unit
def test_ai_service_enforces_limiter_only_for_platform_source(monkeypatch):
    enforced_users = []

    async def fake_enforce(user_id=None):
        enforced_users.append(user_id)
        return {"hourly_remaining": 19}

    monkeypatch.setattr(platform_ai_rate_limiter, "enforce", fake_enforce)

    fake_resp = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))]
    )
    fake_client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(create=AsyncMock(return_value=fake_resp))
        )
    )
    monkeypatch.setattr(
        AIService,
        "_resolve_runtime",
        classmethod(
            lambda cls, cfg: (
                fake_client,
                "deepseek-v4-pro",
                (cfg or {}).get("source", "user_deepseek"),
                "DeepSeek",
                {},
            )
        ),
    )

    async def scenario():
        # Personal key must NOT invoke platform rate limiter
        await AIService._chat(
            [{"role": "user", "content": "hi"}],
            ai_config={"source": "user_deepseek", "user_id": 7},
        )
        assert enforced_users == []

        # Platform key MUST invoke platform rate limiter
        await AIService._chat(
            [{"role": "user", "content": "hi"}],
            ai_config={"source": "platform_deepseek", "user_id": 8},
        )
        assert enforced_users == [8]

        await AIService._chat_json(
            [{"role": "user", "content": "hi"}],
            ai_config={"source": "platform_deepseek", "user_id": 9},
        )
        assert enforced_users == [8, 9]

    asyncio.run(scenario())
