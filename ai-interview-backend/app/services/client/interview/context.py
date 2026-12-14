"""Difficulty profiles, resume payload loading and panel/runtime metadata."""

import json
import logging
from typing import Any, Dict, List, Optional


from app.exceptions.http_exceptions import ValidationError
from app.models.position_knowledge_base import PositionKnowledgeBase
from app.models.resume import Resume
from app.services.client.resume_normalizer import normalize_parsed_resume
from app.services.client.interview.constants import (
    PANEL_ROLE_SPECS,
    RAG_SIGNAL_RE,
    INTERVIEW_DIFFICULTY_PROFILES,
)

logger = logging.getLogger(__name__)


class InterviewContextMixin:
    """Difficulty profiles, resume payload loading and panel/runtime metadata. Mixed into InterviewService; call siblings through ``cls``."""

    @classmethod
    def _normalize_difficulty(cls, difficulty: Optional[str]) -> str:
        value = str(difficulty or "").strip().lower()
        return value if value in INTERVIEW_DIFFICULTY_PROFILES else "medium"

    @classmethod
    def _difficulty_profile(cls, difficulty: Optional[str]) -> Dict[str, Any]:
        normalized = cls._normalize_difficulty(difficulty)
        return dict(INTERVIEW_DIFFICULTY_PROFILES[normalized])

    @classmethod
    def _public_difficulty_profile(cls, difficulty: Optional[str]) -> Dict[str, Any]:
        normalized = cls._normalize_difficulty(difficulty)
        profile = cls._difficulty_profile(difficulty)
        neutral_public_profiles = {
            "easy": {
                "public_label": "简单",
                "company_archetype": "基础执行型面试",
                "question_strategy_summary": "基础知识、常见框架使用、项目复述和日常问题处理。",
                "rubric_summary": "能讲清基础概念、自己做过什么、常见错误如何处理，就能获得较好评价。",
                "feedback_style": "训练导向，指出基础表达和项目复述的具体补强点。",
            },
            "medium": {
                "public_label": "中等",
                "company_archetype": "标准岗位能力面试",
                "question_strategy_summary": "项目职责、技术取舍、证据验证、能力短板和复盘。",
                "rubric_summary": "需要证明自己真实参与、能解释方案选择，并能说明不足与改进。",
                "feedback_style": "岗位能力导向，明确证据是否充分、职责边界是否清楚。",
            },
            "hard": {
                "public_label": "困难",
                "company_archetype": "高强度综合面试",
                "question_strategy_summary": "项目深挖、系统设计、高并发、稳定性、性能、成本和复杂工程取舍。",
                "rubric_summary": "不仅要讲做了什么，还要讲边界、失败模式、扩展性、成本和可验证结果。",
                "feedback_style": "高标准评估导向，直接指出系统化思考、深度证据和风险控制不足。",
            },
        }
        public_profile = neutral_public_profiles.get(normalized, {})
        return {
            "level": normalized,
            "public_label": public_profile.get("public_label", profile["public_label"]),
            "company_archetype": public_profile.get("company_archetype", profile["company_archetype"]),
            "question_strategy_summary": public_profile.get(
                "question_strategy_summary",
                profile["question_strategy_summary"],
            ),
            "rubric_summary": public_profile.get("rubric_summary", profile["rubric_summary"]),
            "feedback_style": public_profile.get("feedback_style", profile["feedback_style"]),
        }

    @classmethod
    def _difficulty_profile_summary(cls, difficulty: Optional[str]) -> str:
        profile = cls._difficulty_profile(difficulty)
        return (
            f"{profile['public_label']}｜{profile['company_archetype']}："
            f"{profile['question_strategy_summary']} 评分标尺：{profile['rubric_summary']}"
        )

    @classmethod
    def _has_rag_signal(cls, *values: Any) -> bool:
        chunks: List[str] = []

        def collect(value: Any) -> None:
            if value is None:
                return
            if isinstance(value, str):
                chunks.append(value)
                return
            if isinstance(value, dict):
                for nested in value.values():
                    collect(nested)
                return
            if isinstance(value, (list, tuple, set)):
                for nested in value:
                    collect(nested)
                return
            chunks.append(str(value))

        for value in values:
            collect(value)
        return bool(RAG_SIGNAL_RE.search("\n".join(chunks)))

    @classmethod
    def _safe_routing_top_k(cls, value: Any, fallback: Any = 3) -> int:
        try:
            top_k = int(value)
        except (TypeError, ValueError):
            try:
                top_k = int(fallback)
            except (TypeError, ValueError):
                top_k = 3
        return max(1, min(top_k, 6))

    @classmethod
    def _load_resume_analysis_payload(cls, resume: Resume) -> Dict[str, Any]:
        payload = (resume.analysis or "").strip()
        if not payload:
            return {}
        try:
            parsed = json.loads(payload)
        except json.JSONDecodeError:
            logger.warning("Resume analysis payload is not valid JSON: resume_id=%s", resume.id)
            return {}
        return parsed if isinstance(parsed, dict) else {}

    @classmethod
    def _load_resume_evidence(cls, resume: Resume) -> Dict[str, Any]:
        analysis_payload = cls._load_resume_analysis_payload(resume)
        evidence = analysis_payload.get("resume_evidence") or {}
        return evidence if isinstance(evidence, dict) else {}

    @classmethod
    def _load_resume_payload(cls, resume: Resume) -> Dict[str, Any]:
        payload = (resume.parsed_content or "").strip()
        if not payload:
            raise ValidationError(message="开始面试失败：简历解析结果为空，请重新解析后再试")
        try:
            parsed_resume = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise ValidationError(
                message="开始面试失败：简历解析结果异常，请重新上传简历或重新解析"
            ) from exc
        if not isinstance(parsed_resume, dict):
            raise ValidationError(
                message="开始面试失败：简历解析结果异常，请重新上传简历或重新解析"
            )
        if not isinstance(parsed_resume.get("normalized_resume"), dict):
            parsed_resume = normalize_parsed_resume(parsed_resume)
        completeness = (parsed_resume.get("normalized_resume") or {}).get("completeness") or {}
        has_skill = bool(completeness.get("has_skills") or parsed_resume.get("skills"))
        has_project_signal = bool(
            completeness.get("has_projects")
            or completeness.get("has_experience")
            or parsed_resume.get("projects")
            or parsed_resume.get("experience")
            or parsed_resume.get("campus_experience")
        )
        if not has_skill and not has_project_signal:
            raise ValidationError(
                message=(
                    "开始面试失败：当前简历解析结果缺少技能、项目或经历信息，"
                    "无法稳定生成面试问题。请重新上传文字版 PDF，或在简历中补充项目/技能后再试。"
                )
            )
        return parsed_resume

    @classmethod
    def _format_start_interview_error(cls, detail: Optional[str]) -> str:
        message = (detail or "").strip()
        if not message:
            return "开始面试失败：题目生成服务异常，请稍后重试"
        if message.startswith("开始面试失败："):
            return message
        if "题目生成数量不足" in message:
            return "开始面试失败：当前模型返回的题目数量不足，请切换模型或稍后重试"
        if "题目生成失败" in message:
            return "开始面试失败：AI 题目生成失败，请更换模型或稍后重试"
        if (
            "API Key" in message
            or "API Token" in message
            or "Base URL" in message
            or "模型名" in message
            or "连接 " in message
            or "请求参数错误" in message
        ):
            return f"开始面试失败：{message}"
        if "岗位知识库" in message or "简历" in message:
            return message if message.startswith("开始面试失败：") else f"开始面试失败：{message}"
        return f"开始面试失败：{message}"

    @classmethod
    def _serialize_knowledge_base(cls, knowledge_base: Optional[PositionKnowledgeBase]) -> Optional[Dict]:
        if not knowledge_base:
            return None
        scope = knowledge_base.scope or "private"
        return {
            "id": knowledge_base.id,
            "title": knowledge_base.title,
            "target_position": knowledge_base.target_position,
            "knowledge_content": knowledge_base.knowledge_content,
            "focus_points": knowledge_base.focus_points,
            "interviewer_prompt": knowledge_base.interviewer_prompt,
            "is_active": knowledge_base.is_active,
            "scope": scope,
            "source_label": "后台公共知识库" if scope == "public" else "我的知识库",
        }

    @classmethod
    def _build_panel_snapshot(
        cls,
        mode: str,
        requested_panel: bool = False,
        fallback_reason: Optional[str] = None,
    ) -> Dict:
        snapshot = {
            "mode": mode,
            "requested_panel": requested_panel or mode == "panel",
            "display_name": "内部多面试官协同" if mode == "panel" else "单面试官模式",
            "moderator_name": "主持人面试官",
        }
        if mode == "panel":
            snapshot["roles"] = PANEL_ROLE_SPECS
        if fallback_reason:
            snapshot["fallback_reason"] = fallback_reason
        return snapshot

    @classmethod
    def _set_panel_generation_metadata(
        cls,
        panel_snapshot: Dict[str, Any],
        *,
        generation_strategy: str,
        panel_status: str,
        fallback_reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        metadata = dict(panel_snapshot.get("metadata") or {})
        metadata["generation_strategy"] = generation_strategy
        metadata["panel_status"] = panel_status
        if fallback_reason:
            metadata["fallback_reason"] = fallback_reason
            panel_snapshot["fallback_reason"] = fallback_reason
        panel_snapshot["metadata"] = metadata
        panel_snapshot["panel_status"] = panel_status
        return panel_snapshot

    @classmethod
    def _sanitize_ai_runtime_config(cls, ai_config: Optional[Dict]) -> Dict:
        if not isinstance(ai_config, dict):
            return {}
        allowed_keys = ("provider", "provider_label", "base_url", "model", "source", "thinking", "reasoning_effort")
        return {
            key: ai_config.get(key)
            for key in allowed_keys
            if ai_config.get(key) not in (None, "")
        }
