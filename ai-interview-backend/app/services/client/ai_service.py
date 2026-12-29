import ast
import hashlib
import json
import logging
import re
from typing import Any, Dict, List, Optional, Sequence
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    AuthenticationError as OpenAIAuthenticationError,
    BadRequestError,
    PermissionDeniedError,
    RateLimitError,
)
from app.core.config import settings
from app.exceptions.http_exceptions import RateLimitExceededError, ValidationError
from app.services.client.llm.payloads import PayloadNormalizerMixin
from app.services.client.llm.text import TextCompactionMixin
from app.services.client.llm.blueprint import ResumeEvidenceBlueprintMixin
from app.services.client.llm.prompt_context import PromptContextMixin
from app.services.client.llm.resume import ResumeAnalysisMixin
from app.services.client.llm.interview import InterviewLLMMixin
from app.services.common.ai_rate_limiter import platform_ai_rate_limiter
from app.services.common.deepseek_config_service import DeepSeekConfigService
from app.services.client.llm.constants import (
    PANEL_OUTPUT_VERSION,
    DEEPSEEK_V4_MODELS,
)

__all__ = ['AIService', 'PANEL_OUTPUT_VERSION']

logger = logging.getLogger(__name__)


class AIService(
    PayloadNormalizerMixin,
    TextCompactionMixin,
    ResumeEvidenceBlueprintMixin,
    PromptContextMixin,
    ResumeAnalysisMixin,
    InterviewLLMMixin,
):
    """LLM runtime (client, chat, JSON repair) plus the topic mixins in ``app.services.client.llm``.

    Every method is a classmethod and calls siblings through ``cls`` so tests can patch the class.
    """

    @classmethod
    def _runtime_http_timeout_seconds(cls) -> float:
        try:
            value = float(getattr(settings, "USER_LLM_HTTP_TIMEOUT_SECONDS", 60.0) or 60.0)
        except (TypeError, ValueError):
            value = 60.0
        return max(10.0, value)

    @classmethod
    async def test_runtime_connection(cls, ai_config: Optional[Dict] = None) -> Dict[str, Any]:
        client, model, source, provider_label, request_kwargs = cls._resolve_runtime(ai_config)
        if source == "platform_deepseek":
            await platform_ai_rate_limiter.enforce(user_id=(ai_config or {}).get("user_id"))
        try:
            response = await client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": "Reply with OK only."},
                    {"role": "user", "content": "Connectivity check."},
                ],
                temperature=0,
                max_tokens=8,
                **request_kwargs,
            )
            content = (response.choices[0].message.content or "").strip()
            return {
                "provider": ai_config.get("provider") if ai_config else None,
                "provider_label": provider_label,
                "model": model,
                "base_url": ai_config.get("base_url") if ai_config else None,
                "source": source,
                "message": f"{provider_label} API 连接测试成功",
                "response_preview": content[:32],
            }
        except Exception as exc:
            logger.exception("AI provider connectivity test failed (%s): %s", source, exc)
            translated = cls._translate_runtime_error(
                exc,
                source=source,
                provider_label=provider_label,
            )
            if translated is exc:
                raise
            raise translated from exc

    @classmethod
    def _resolve_runtime(cls, ai_config: Optional[Dict] = None):
        if ai_config and ai_config.get("api_key"):
            provider = (ai_config.get("provider") or "deepseek").strip().lower()
            default_base_url = (
                settings.OPENAI_BASE_URL if provider == "openai" else settings.DEEPSEEK_BASE_URL
            )
            default_model = (
                settings.OPENAI_MODEL if provider == "openai" else settings.DEEPSEEK_MODEL
            )
            model, request_kwargs = cls._normalize_model_request(
                provider=provider,
                model=ai_config.get("model") or default_model,
                ai_config=ai_config,
            )
            return (
                AsyncOpenAI(
                    api_key=ai_config["api_key"],
                    base_url=ai_config.get("base_url") or default_base_url,
                    timeout=cls._runtime_http_timeout_seconds(),
                ),
                model,
                ai_config.get("source") or "user",
                ai_config.get("provider_label") or ("ChatGPT / OpenAI" if provider == "openai" else "DeepSeek"),
                request_kwargs,
            )
        raise ValidationError(message="请先在个人中心保存可用的 AI API Key")

    @classmethod
    def _normalize_model_request(
        cls,
        provider: str,
        model: str,
        ai_config: Optional[Dict] = None,
    ) -> tuple[str, Dict[str, Any]]:
        normalized_provider = (provider or "deepseek").strip().lower()
        normalized_model = (model or "").strip()
        if normalized_provider != "deepseek":
            return normalized_model, {}

        normalized_model = DeepSeekConfigService.DEEPSEEK_MODEL_ALIASES.get(
            normalized_model, normalized_model
        )
        if normalized_model not in DEEPSEEK_V4_MODELS:
            configured = DeepSeekConfigService.DEEPSEEK_MODEL_ALIASES.get(
                (settings.DEEPSEEK_MODEL or "").strip(),
                (settings.DEEPSEEK_MODEL or "").strip(),
            )
            normalized_model = (
                configured
                if configured in DEEPSEEK_V4_MODELS
                else "deepseek-v4-pro"
            )

        configured_thinking = (
            (ai_config or {}).get("thinking")
            or settings.DEEPSEEK_THINKING
            or "disabled"
        )
        thinking = str(configured_thinking).strip().lower()
        if thinking in {"enable", "enabled", "true", "1", "yes", "on"}:
            effort = str(
                (ai_config or {}).get("reasoning_effort")
                or settings.DEEPSEEK_REASONING_EFFORT
                or "high"
            ).strip().lower()
            if effort in {"low", "medium"}:
                effort = "high"
            elif effort in {"xhigh"}:
                effort = "max"
            elif effort not in {"high", "max"}:
                effort = "high"
            return normalized_model, {
                "reasoning_effort": effort,
                "extra_body": {"thinking": {"type": "enabled"}},
            }

        return normalized_model, {"extra_body": {"thinking": {"type": "disabled"}}}

    @classmethod
    def _translate_runtime_error(
        cls,
        exc: Exception,
        source: str = "user",
        provider_label: str = "AI",
    ) -> ValidationError:
        if isinstance(exc, (ValidationError, RateLimitExceededError)):
            return exc
        is_platform = source == "platform_deepseek"
        if isinstance(exc, (OpenAIAuthenticationError, PermissionDeniedError)):
            if is_platform:
                return ValidationError(message="平台默认 AI 服务鉴权异常，请在个人中心绑定你自己的 API Key 或联系管理员")
            return ValidationError(message=f"{provider_label} API Token 无效或已失效，请检查后重试")
        if isinstance(exc, RateLimitError):
            if is_platform:
                return ValidationError(message="平台默认 AI 服务当前繁忙或额度不足，请稍后重试或在个人中心绑定你自己的 API Key")
            return ValidationError(message=f"{provider_label} API Token 额度不足或请求过于频繁，请检查后重试")
        if isinstance(exc, (APIConnectionError, APITimeoutError)):
            return ValidationError(message=f"连接 {provider_label} 失败，请检查网络或 Base URL 后重试")
        if isinstance(exc, BadRequestError):
            return ValidationError(message=f"{provider_label} 请求参数错误，请检查模型名或 Base URL 配置")
        if isinstance(exc, APIStatusError):
            status_code = getattr(exc, "status_code", None)
            if status_code in {401, 403}:
                if is_platform:
                    return ValidationError(message="平台默认 AI 服务鉴权异常，请在个人中心绑定你自己的 API Key 或联系管理员")
                return ValidationError(message=f"{provider_label} API Token 无效或已失效，请检查后重试")
            if status_code in {402, 429}:
                if is_platform:
                    return ValidationError(message="平台默认 AI 服务当前额度不足或请求繁忙，请在个人中心绑定你自己的 API Key 或稍后重试")
                return ValidationError(message=f"{provider_label} API Token 额度不足或请求过于频繁，请检查后重试")
            if status_code in {502, 503, 504}:
                return ValidationError(message=f"连接 {provider_label} 失败，请稍后重试")
        if is_platform:
            return ValidationError(message="调用平台默认 AI 服务失败，请稍后重试或在个人中心绑定你自己的 API Key")
        return ValidationError(
            message=(
                f"调用你的 {provider_label} API 失败，请检查 API Token、Base URL 配置，"
                "或稍后再试"
            )
        )

    @classmethod
    async def _chat(
        cls,
        messages: list,
        temperature: float = 0.7,
        ai_config: Optional[Dict] = None,
    ) -> str:
        client, model, source, provider_label, request_kwargs = cls._resolve_runtime(ai_config)
        if source == "platform_deepseek":
            await platform_ai_rate_limiter.enforce(user_id=(ai_config or {}).get("user_id"))
        try:
            response = await client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=2000,
                **request_kwargs,
            )
            return (response.choices[0].message.content or "").strip()
        except Exception as exc:
            logger.exception("AI provider chat call failed (%s): %s", source, exc)
            translated = cls._translate_runtime_error(
                exc,
                source=source,
                provider_label=provider_label,
            )
            if translated is exc:
                raise
            raise translated from exc

    @classmethod
    async def _chat_json(
        cls,
        messages: list,
        temperature: float = 0.2,
        ai_config: Optional[Dict] = None,
        max_tokens: int = 2200,
    ) -> tuple[str, str]:
        client, model, source, provider_label, request_kwargs = cls._resolve_runtime(ai_config)
        if source == "platform_deepseek":
            await platform_ai_rate_limiter.enforce(user_id=(ai_config or {}).get("user_id"))
        json_kwargs = dict(request_kwargs or {})
        json_kwargs["response_format"] = {"type": "json_object"}
        try:
            response = await client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                **json_kwargs,
            )
            return (response.choices[0].message.content or "").strip(), "json_mode"
        except BadRequestError as exc:
            message = str(exc).lower()
            if "response_format" not in message and "json" not in message:
                translated = cls._translate_runtime_error(
                    exc,
                    source=source,
                    provider_label=provider_label,
                )
                if translated is exc:
                    raise
                raise translated from exc
            logger.warning("AI JSON mode unsupported, retrying without response_format (%s): %s", source, exc)
            try:
                response = await client.chat.completions.create(
                    model=model,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    **(request_kwargs or {}),
                )
                return (response.choices[0].message.content or "").strip(), "json_mode_unsupported"
            except Exception as retry_exc:
                logger.exception("AI provider JSON retry failed (%s): %s", source, retry_exc)
                translated = cls._translate_runtime_error(
                    retry_exc,
                    source=source,
                    provider_label=provider_label,
                )
                if translated is retry_exc:
                    raise
                raise translated from retry_exc
        except Exception as exc:
            logger.exception("AI provider JSON call failed (%s): %s", source, exc)
            translated = cls._translate_runtime_error(
                exc,
                source=source,
                provider_label=provider_label,
            )
            if translated is exc:
                raise
            raise translated from exc

    @classmethod
    async def _chat_stream(
        cls,
        messages: list,
        temperature: float = 0.7,
        ai_config: Optional[Dict] = None,
    ):
        client, model, source, provider_label, request_kwargs = cls._resolve_runtime(ai_config)
        if source == "platform_deepseek":
            await platform_ai_rate_limiter.enforce(user_id=(ai_config or {}).get("user_id"))
        try:
            stream = await client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=2000,
                stream=True,
                **request_kwargs,
            )
            async for chunk in stream:
                content = chunk.choices[0].delta.content
                if content:
                    yield content
        except Exception as exc:
            logger.exception("AI provider stream call failed (%s): %s", source, exc)
            translated = cls._translate_runtime_error(
                exc,
                source=source,
                provider_label=provider_label,
            )
            if translated is exc:
                raise
            raise translated from exc

    @classmethod
    def _strip_code_fence(cls, text: str) -> str:
        payload = (text or "").strip()
        if payload.startswith("```"):
            payload = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", payload)
            payload = re.sub(r"\s*```$", "", payload)
        return payload.strip()

    @classmethod
    def _clean_json_candidate(cls, text: str, *, replace_smart_quotes: bool = False) -> str:
        cleaned = (text or "").strip()
        replacements = {
            "\ufeff": "",
            "\u200b": "",
            "\u00a0": " ",
        }
        if replace_smart_quotes:
            replacements.update(
                {
                    "“": '"',
                    "”": '"',
                    "‘": "'",
                    "’": "'",
                }
            )
        for source, target in replacements.items():
            cleaned = cleaned.replace(source, target)
        cleaned = re.sub(r",\s*([}\]])", r"\1", cleaned)
        return cleaned.strip()

    @classmethod
    def _find_balanced_json_block(cls, text: str) -> Optional[str]:
        payload = text or ""
        for opener, closer in (("{", "}"), ("[", "]")):
            start_index = payload.find(opener)
            if start_index == -1:
                continue
            depth = 0
            in_string = False
            escape = False
            for index in range(start_index, len(payload)):
                char = payload[index]
                if escape:
                    escape = False
                    continue
                if char == "\\" and in_string:
                    escape = True
                    continue
                if char == '"':
                    in_string = not in_string
                    continue
                if in_string:
                    continue
                if char == opener:
                    depth += 1
                elif char == closer:
                    depth -= 1
                    if depth == 0:
                        return payload[start_index : index + 1]
        return None

    @classmethod
    def _parse_json_candidate(cls, candidate: str) -> Any:
        # Preserve Chinese curly quotes inside JSON string values first; only try replacing
        # smart quotes as a fallback if strict parsing fails.
        cleaned = cls._clean_json_candidate(candidate, replace_smart_quotes=False)
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError as first_error:
            smart_cleaned = cls._clean_json_candidate(candidate, replace_smart_quotes=True)
            if smart_cleaned != cleaned:
                try:
                    return json.loads(smart_cleaned)
                except json.JSONDecodeError:
                    pass
            python_like = re.sub(r"\btrue\b", "True", cleaned, flags=re.IGNORECASE)
            python_like = re.sub(r"\bfalse\b", "False", python_like, flags=re.IGNORECASE)
            python_like = re.sub(r"\bnull\b", "None", python_like, flags=re.IGNORECASE)
            try:
                parsed = ast.literal_eval(python_like)
            except (SyntaxError, ValueError):
                raise first_error
            if isinstance(parsed, (dict, list)):
                return parsed
            raise first_error

    @classmethod
    def _extract_json(cls, text: str) -> Any:
        payload = cls._strip_code_fence(text)
        candidates: List[str] = []
        for candidate in (payload, cls._find_balanced_json_block(payload)):
            if candidate and candidate not in candidates:
                candidates.append(candidate)
        regex_match = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", payload)
        if regex_match:
            candidate = regex_match.group(1)
            if candidate not in candidates:
                candidates.append(candidate)
        last_error: Optional[Exception] = None
        for candidate in candidates:
            try:
                return cls._parse_json_candidate(candidate)
            except (json.JSONDecodeError, SyntaxError, ValueError) as exc:
                last_error = exc
        payload_hash = hashlib.sha256(payload.encode("utf-8", errors="ignore")).hexdigest()[:12]
        logger.warning("AI JSON extraction failed. length=%s sha256_12=%s", len(payload), payload_hash)
        if isinstance(last_error, json.JSONDecodeError):
            raise last_error
        raise json.JSONDecodeError("Unable to decode JSON response", payload, 0)

    @classmethod
    def _json_contract_error(cls, message: str, parser_label: str = "structured_output") -> json.JSONDecodeError:
        return json.JSONDecodeError(f"{parser_label}: {message}", "", 0)

    @classmethod
    def _validate_structured_json_payload(
        cls,
        payload: Any,
        expected_type: Optional[Any] = None,
        required_keys: Optional[Sequence[str]] = None,
        parser_label: str = "structured_output",
    ) -> Any:
        if expected_type:
            if isinstance(expected_type, str):
                expected_types = {expected_type}
            else:
                expected_types = {str(item) for item in expected_type}
            matches_type = (
                ("object" in expected_types and isinstance(payload, dict))
                or ("array" in expected_types and isinstance(payload, list))
                or ("list" in expected_types and isinstance(payload, list))
            )
            if not matches_type:
                actual = type(payload).__name__
                expected = "/".join(sorted(expected_types))
                raise cls._json_contract_error(
                    f"expected {expected}, got {actual}",
                    parser_label,
                )

        if required_keys:
            if not isinstance(payload, dict):
                raise cls._json_contract_error(
                    "required keys need JSON object payload",
                    parser_label,
                )
            missing = [key for key in required_keys if key not in payload]
            if missing:
                raise cls._json_contract_error(
                    "missing required keys: " + ", ".join(missing),
                    parser_label,
                )
        return payload

    @classmethod
    async def _extract_or_repair_json(
        cls,
        raw_text: str,
        schema_hint: str,
        ai_config: Optional[Dict] = None,
        allow_repair: bool = True,
        expected_type: Optional[Any] = None,
        required_keys: Optional[Sequence[str]] = None,
        max_repair_rounds: int = 1,
        parser_label: str = "structured_output",
        return_status: bool = False,
    ) -> Any:
        last_error: Optional[json.JSONDecodeError] = None
        current_text = raw_text
        try:
            payload = cls._extract_json(current_text)
            validated = cls._validate_structured_json_payload(
                payload,
                expected_type=expected_type,
                required_keys=required_keys,
                parser_label=parser_label,
            )
            return (validated, "parsed") if return_status else validated
        except json.JSONDecodeError as exc:
            last_error = exc
            if not allow_repair or max_repair_rounds <= 0:
                raise

        repair_rounds = max(0, min(int(max_repair_rounds or 0), 3))
        for round_index in range(repair_rounds):
            logger.warning(
                "AI JSON malformed or contract-invalid, attempting repair round %s/%s parser=%s error=%s",
                round_index + 1,
                repair_rounds,
                parser_label,
                last_error,
            )
            current_text = await cls._chat(
                [
                    {
                        "role": "system",
                        "content": (
                            "You repair malformed structured output. "
                            "Return valid JSON only. "
                            "Do not add commentary or markdown fences. "
                            "Only repair JSON syntax and shape. Preserve the original meaning. "
                            "Do not invent candidate experience, metrics, project facts, company names, dates, or outcomes. "
                            "If a required field is missing and cannot be inferred from the original content, use an empty string, empty array, null, or false as appropriate."
                        ),
                    },
                    {
                        "role": "user",
                        "content": (
                            f"Repair the following content into valid JSON.\n"
                            f"Required schema hint: {schema_hint}\n"
                            f"Expected type: {expected_type or '-'}\n"
                            f"Required keys: {', '.join(required_keys or []) or '-'}\n"
                            f"Original content:\n{current_text}"
                        ),
                    },
                ],
                temperature=0,
                ai_config=ai_config,
            )
            try:
                payload = cls._extract_json(current_text)
                validated = cls._validate_structured_json_payload(
                    payload,
                    expected_type=expected_type,
                    required_keys=required_keys,
                    parser_label=parser_label,
                )
                return (validated, "repaired") if return_status else validated
            except json.JSONDecodeError as exc:
                last_error = exc
                continue
        if last_error:
            raise last_error
        raise cls._json_contract_error("unable to repair JSON", parser_label)
