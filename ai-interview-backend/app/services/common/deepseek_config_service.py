import base64
import hashlib
import ipaddress
import socket
from typing import Dict, Optional
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings
from app.exceptions.http_exceptions import ValidationError
from app.models.user import User


class DeepSeekConfigService:
    SUPPORTED_PROVIDERS = {"deepseek", "openai"}
    DEEPSEEK_CHAT_MODELS = {"deepseek-v4-pro", "deepseek-flash"}
    DEEPSEEK_MODEL_ALIASES = {"deepseek-v4-flash": "deepseek-flash"}
    OFFICIAL_HOSTS = {
        "deepseek": {"api.deepseek.com"},
        "openai": {"api.openai.com"},
    }
    BLOCKED_HOSTS = {"localhost", "metadata.google.internal"}

    @staticmethod
    def _normalized_secret() -> str:
        secret = (settings.USER_LLM_CREDENTIAL_SECRET or "").strip()
        return secret or settings.SECRET_KEY

    @staticmethod
    def _cipher() -> Fernet:
        digest = hashlib.sha256(
            DeepSeekConfigService._normalized_secret().encode("utf-8")
        ).digest()
        return Fernet(base64.urlsafe_b64encode(digest))

    @staticmethod
    def encrypt_api_key(api_key: str) -> str:
        cleaned = (api_key or "").strip()
        if not cleaned:
            raise ValidationError(message="DeepSeek API Key 不能为空")
        return DeepSeekConfigService._cipher().encrypt(cleaned.encode("utf-8")).decode("utf-8")

    @staticmethod
    def decrypt_api_key(payload: Optional[str]) -> Optional[str]:
        if not payload:
            return None
        try:
            return DeepSeekConfigService._cipher().decrypt(payload.encode("utf-8")).decode("utf-8")
        except (InvalidToken, ValueError, TypeError):
            return None

    @staticmethod
    def normalize_provider(provider: Optional[str]) -> str:
        normalized = (provider or "").strip().lower() or "deepseek"
        if normalized not in DeepSeekConfigService.SUPPORTED_PROVIDERS:
            raise ValidationError(message="暂不支持所选 AI 服务商")
        return normalized

    @staticmethod
    def provider_label(provider: Optional[str]) -> str:
        normalized = DeepSeekConfigService.normalize_provider(provider)
        return "ChatGPT / OpenAI" if normalized == "openai" else "DeepSeek"

    @staticmethod
    def _provider_field_names(provider: str) -> Dict[str, str]:
        normalized = DeepSeekConfigService.normalize_provider(provider)
        if normalized == "openai":
            return {
                "key": "openai_api_key_encrypted",
                "base_url": "openai_base_url",
                "model": "openai_model",
            }
        return {
            "key": "deepseek_api_key_encrypted",
            "base_url": "deepseek_base_url",
            "model": "deepseek_model",
        }

    @staticmethod
    def default_base_url(provider: Optional[str]) -> str:
        normalized = DeepSeekConfigService.normalize_provider(provider)
        if normalized == "openai":
            return settings.OPENAI_BASE_URL
        return settings.DEEPSEEK_BASE_URL

    @staticmethod
    def _allowed_custom_hosts() -> set[str]:
        hosts: set[str] = set()
        for raw_item in (settings.USER_LLM_ALLOWED_BASE_URLS or "").split(","):
            item = raw_item.strip()
            if not item:
                continue
            parsed = urlparse(item if "://" in item else f"https://{item}")
            host = (parsed.hostname or item).strip().lower().rstrip(".")
            if host:
                hosts.add(host)
        return hosts

    @staticmethod
    def _is_private_or_reserved_host(host: str) -> bool:
        normalized_host = (host or "").strip().lower().rstrip(".")
        if not normalized_host:
            return True
        if normalized_host in DeepSeekConfigService.BLOCKED_HOSTS:
            return True
        if normalized_host.endswith(".local"):
            return True

        try:
            addresses = [ipaddress.ip_address(normalized_host)]
        except ValueError:
            try:
                infos = socket.getaddrinfo(normalized_host, None)
                addresses = [
                    ipaddress.ip_address(info[4][0])
                    for info in infos
                    if info and info[4] and info[4][0]
                ]
            except OSError:
                return True

        if not addresses:
            return True
        return any(
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_multicast
            or address.is_reserved
            or address.is_unspecified
            for address in addresses
        )

    @staticmethod
    def normalize_base_url(provider: Optional[str], base_url: Optional[str]) -> str:
        normalized_provider = DeepSeekConfigService.normalize_provider(provider)
        default_url = DeepSeekConfigService.default_base_url(normalized_provider)
        cleaned = (base_url or default_url or "").strip().rstrip("/")
        parsed = urlparse(cleaned)
        host = (parsed.hostname or "").strip().lower().rstrip(".")
        if parsed.scheme != "https" or not host:
            raise ValidationError(message="AI 服务 Base URL 必须使用 HTTPS 域名")

        official_hosts = DeepSeekConfigService.OFFICIAL_HOSTS.get(normalized_provider, set())
        allowed_hosts = official_hosts | DeepSeekConfigService._allowed_custom_hosts()
        if host not in allowed_hosts:
            raise ValidationError(message="AI 服务 Base URL 不在允许列表中")
        if host not in official_hosts and DeepSeekConfigService._is_private_or_reserved_host(host):
            raise ValidationError(message="AI 服务 Base URL 不能指向内网、回环或云元数据地址")
        return cleaned

    @staticmethod
    def _profile_base_url(provider: str, value: Optional[str]) -> str:
        try:
            return DeepSeekConfigService.normalize_base_url(provider, value)
        except ValidationError:
            return DeepSeekConfigService.normalize_base_url(
                provider,
                DeepSeekConfigService.default_base_url(provider),
            )

    @staticmethod
    def _runtime_base_url_or_none(provider: str, value: Optional[str]) -> Optional[str]:
        try:
            return DeepSeekConfigService.normalize_base_url(provider, value)
        except ValidationError:
            return None

    @staticmethod
    def default_model(provider: Optional[str]) -> str:
        normalized = DeepSeekConfigService.normalize_provider(provider)
        if normalized == "openai":
            return settings.OPENAI_MODEL
        return DeepSeekConfigService.default_deepseek_model()

    @staticmethod
    def default_deepseek_model() -> str:
        configured = (settings.DEEPSEEK_MODEL or "").strip()
        configured = DeepSeekConfigService.DEEPSEEK_MODEL_ALIASES.get(configured, configured)
        if configured in DeepSeekConfigService.DEEPSEEK_CHAT_MODELS:
            return configured
        return "deepseek-v4-pro"

    @staticmethod
    def normalize_model(provider: Optional[str], model: Optional[str]) -> str:
        normalized = DeepSeekConfigService.normalize_provider(provider)
        cleaned = (model or "").strip()
        if normalized == "openai":
            return cleaned or settings.OPENAI_MODEL
        if not cleaned:
            return DeepSeekConfigService.default_deepseek_model()
        cleaned = DeepSeekConfigService.DEEPSEEK_MODEL_ALIASES.get(cleaned, cleaned)
        if cleaned not in DeepSeekConfigService.DEEPSEEK_CHAT_MODELS:
            return DeepSeekConfigService.default_deepseek_model()
        return cleaned

    @staticmethod
    def platform_fallback_available(provider: Optional[str] = "deepseek") -> bool:
        normalized = DeepSeekConfigService.normalize_provider(provider)
        if normalized != "deepseek":
            return False
        if not bool(getattr(settings, "ENABLE_PLATFORM_DEEPSEEK_FALLBACK", True)):
            return False
        raw_key = (getattr(settings, "DEEPSEEK_API_KEY", "") or "").strip()
        return bool(raw_key) and not settings._is_placeholder(raw_key)

    @staticmethod
    def summarize_for_profile(user: User) -> Dict:
        selected_provider = DeepSeekConfigService.normalize_provider(
            getattr(user, "ai_provider", None)
        )
        has_deepseek_key = bool(getattr(user, "deepseek_api_key_encrypted", None))
        has_openai_key = bool(getattr(user, "openai_api_key_encrypted", None))
        platform_available = DeepSeekConfigService.platform_fallback_available("deepseek")
        return {
            "ai_provider": selected_provider,
            "deepseek_use_personal_api": selected_provider == "deepseek" and has_deepseek_key,
            "deepseek_has_personal_api_key": has_deepseek_key,
            "platform_deepseek_available": platform_available,
            "using_platform_deepseek": (
                selected_provider == "deepseek" and not has_deepseek_key and platform_available
            ),
            "deepseek_base_url": DeepSeekConfigService._profile_base_url(
                "deepseek",
                getattr(user, "deepseek_base_url", None),
            ),
            "deepseek_model": DeepSeekConfigService.normalize_model(
                "deepseek",
                getattr(user, "deepseek_model", None),
            ),
            "openai_has_personal_api_key": has_openai_key,
            "openai_base_url": DeepSeekConfigService._profile_base_url(
                "openai",
                getattr(user, "openai_base_url", None),
            ),
            "openai_model": DeepSeekConfigService.normalize_model(
                "openai",
                getattr(user, "openai_model", None),
            ),
        }

    @staticmethod
    def build_runtime_config(
        user: Optional[User],
        require_personal_key: bool = False,
        provider: Optional[str] = None,
        allow_platform_fallback: bool = True,
    ) -> Optional[Dict]:
        if not user:
            if require_personal_key:
                raise ValidationError(message="请先登录后再使用 AI 功能")
            return None

        provider = DeepSeekConfigService.normalize_provider(
            provider or getattr(user, "ai_provider", None)
        )
        field_names = DeepSeekConfigService._provider_field_names(provider)
        provider_label = DeepSeekConfigService.provider_label(provider)
        encrypted_key = getattr(user, field_names["key"], None)
        if not encrypted_key:
            if allow_platform_fallback and DeepSeekConfigService.platform_fallback_available(provider):
                return {
                    "provider": "deepseek",
                    "provider_label": "DeepSeek（平台默认体验）",
                    "source": "platform_deepseek",
                    "is_platform_default": True,
                    "user_id": getattr(user, "id", None),
                    "api_key": settings.DEEPSEEK_API_KEY.strip(),
                    "base_url": DeepSeekConfigService.normalize_base_url(
                        "deepseek",
                        settings.DEEPSEEK_BASE_URL,
                    ),
                    "model": DeepSeekConfigService.normalize_model(
                        "deepseek",
                        getattr(user, field_names["model"], None),
                    ),
                    "thinking": settings.DEEPSEEK_THINKING,
                    "reasoning_effort": settings.DEEPSEEK_REASONING_EFFORT,
                }
            if require_personal_key:
                raise ValidationError(
                    message=f"请先在个人中心保存你的 {provider_label} API Key"
                )
            return None

        api_key = DeepSeekConfigService.decrypt_api_key(encrypted_key)
        if not api_key:
            raise ValidationError(
                message=f"你的 {provider_label} API Key 无法读取，请在个人中心重新保存"
            )

        return {
            "provider": provider,
            "provider_label": provider_label,
            "source": f"user_{provider}",
            "is_platform_default": False,
            "user_id": getattr(user, "id", None),
            "api_key": api_key,
            "base_url": DeepSeekConfigService.normalize_base_url(
                provider,
                getattr(user, field_names["base_url"], None)
                or DeepSeekConfigService.default_base_url(provider),
            ),
            "model": DeepSeekConfigService.normalize_model(
                provider,
                getattr(user, field_names["model"], None),
            ),
            "thinking": settings.DEEPSEEK_THINKING if provider == "deepseek" else None,
            "reasoning_effort": settings.DEEPSEEK_REASONING_EFFORT if provider == "deepseek" else None,
        }

    @staticmethod
    def build_embedding_candidates(user: Optional[User]) -> list[Dict]:
        if not user:
            return []

        candidates: list[Dict] = []
        deepseek_key = DeepSeekConfigService.decrypt_api_key(
            getattr(user, "deepseek_api_key_encrypted", None)
        )
        if deepseek_key:
            deepseek_base_url = DeepSeekConfigService._runtime_base_url_or_none(
                "deepseek",
                getattr(user, "deepseek_base_url", None) or settings.DEEPSEEK_BASE_URL,
            )
        if deepseek_key and deepseek_base_url:
            candidates.append(
                {
                    "provider": "deepseek",
                    "provider_label": "DeepSeek",
                    "api_key": deepseek_key,
                    "base_url": deepseek_base_url,
                    "model": settings.DEEPSEEK_EMBEDDING_MODEL,
                }
            )

        openai_key = DeepSeekConfigService.decrypt_api_key(
            getattr(user, "openai_api_key_encrypted", None)
        )
        if openai_key:
            openai_base_url = DeepSeekConfigService._runtime_base_url_or_none(
                "openai",
                getattr(user, "openai_base_url", None) or settings.OPENAI_BASE_URL,
            )
        if openai_key and openai_base_url:
            candidates.append(
                {
                    "provider": "openai",
                    "provider_label": "OpenAI",
                    "api_key": openai_key,
                    "base_url": openai_base_url,
                    "model": settings.OPENAI_EMBEDDING_MODEL,
                }
            )
        return candidates


deepseek_config_service = DeepSeekConfigService()
