"""Prompt-leak detection and sanitising of user-visible payloads."""

import logging
import re
from typing import Any, Dict, List, Optional


logger = logging.getLogger(__name__)


class PublicTextMixin:
    """Prompt-leak detection and sanitising of user-visible payloads. Mixed into InterviewService; call siblings through ``cls``."""

    @classmethod
    def _question_has_internal_prompt_leak(cls, text: Any) -> bool:
        value = str(text or "")
        if not value.strip():
            return False
        patterns = (
            r"Blueprint\s+priority",
            r"blueprint[_\s-]*track",
            r"blueprint[_\s-]*priority",
            r"role[_\s-]*calibration",
            r"Assess\s+boundary",
            r"Place\s+the\s+candidate",
            r"Question\s+plan",
            r"Question\s+reason",
            r"Question\s+target\s+gap",
            r"Evaluation\s+focus",
            r"Interview\s+routing\s+context",
            r"Interview\s+blueprint",
            r"Internal\s+panel",
            r"Internal\s+roles",
            r"Moderator\s+name",
            r"Plan\s*#",
            r"Lead\s+role",
            r"Support\s+roles",
            r"Requirement\s+status",
            r"Candidate\s+evidence",
            r"Suggested\s+followups",
            r"question_plan",
            r"candidate_evidence",
            r"verification_reason",
            r"stage/category/intent",
            r"lead_role",
            r"support_roles",
            r"assessment_points",
            r"selected_questions",
            r"used_slice_ids",
            r"routed[_\s-]*slice",
            r"routed\s+slices",
            r"evaluation_focus",
            r"selected_followups",
            r"chain[-\s]?of[-\s]?thought",
            r"Use\s+the\s+self[-\s]?introduction",
            r"Deep[-\s]?dive\s+the\s+most\s+important\s+project",
            r"Validate\s+mastery\s+of\s+core\s+knowledge",
            r"Evaluate\s+collaboration",
            r"Use\s+debugging\s+or\s+optimization",
            r"Further\s+verify\s+role\s+boundaries",
            r"Use\s+business\s+changes",
            r"Close\s+the\s+interview",
            r"Probe\s+technical\s+depth",
            r"Check\s+basic\s+role\s+knowledge",
            r"Probe\s+scalable\s+system\s+design",
            r"Probe\s+RAG\s+or\s+LLM\s+engineering",
            r"题目计划",
            r"评估重点",
            r"主持人推理",
            r"内部面板",
            r"内部字段",
            r"候选人证据",
            r"蓝图优先级",
            r"链式思考",
            r"\b(stage|category|intent|moderator|schema|step|type|goal|priority|focus|blueprint)\b\s*[:=]",
        )
        return any(re.search(pattern, value, flags=re.IGNORECASE) for pattern in patterns)

    @classmethod
    def _safe_visible_text(cls, text: Any, fallback: Optional[str] = None) -> Optional[str]:
        if text is None:
            return None
        value = str(text).strip()
        if not value:
            return ""
        if cls._question_has_internal_prompt_leak(value):
            return fallback
        return value

    @classmethod
    def _sanitize_public_payload(
        cls,
        payload: Any,
        fallback_question: Optional[str] = None,
        key_name: Optional[str] = None,
    ) -> Any:
        if isinstance(payload, dict):
            cleaned = {}
            for key, value in payload.items():
                cleaned_value = cls._sanitize_public_payload(
                    value,
                    fallback_question=fallback_question,
                    key_name=str(key),
                )
                if cleaned_value is None:
                    continue
                cleaned[key] = cleaned_value
            return cleaned
        if isinstance(payload, list):
            cleaned_items = []
            for item in payload:
                cleaned_item = cls._sanitize_public_payload(
                    item,
                    fallback_question=fallback_question,
                    key_name=key_name,
                )
                if cleaned_item is None:
                    continue
                if isinstance(cleaned_item, str) and not cleaned_item.strip():
                    continue
                cleaned_items.append(cleaned_item)
            return cleaned_items
        if isinstance(payload, str):
            if cls._question_has_internal_prompt_leak(payload):
                if key_name in {"question", "selected_question"} and fallback_question:
                    return fallback_question
                return None
            return payload
        return payload

    @classmethod
    def _safe_visible_list(cls, items: Any) -> List[str]:
        if not items:
            return []
        if isinstance(items, str):
            items = [items]
        result = []
        for item in items or []:
            value = cls._safe_visible_text(item)
            if value:
                result.append(value)
        return result

    @classmethod
    def _sanitize_followup_payload(cls, payload: Any, fallback_question: str) -> Optional[Dict[str, Any]]:
        if not isinstance(payload, dict):
            return None
        cleaned = dict(payload)
        if cls._question_has_internal_prompt_leak(cleaned.get("question")):
            cleaned["question"] = fallback_question
        for key in ("reason", "target_gap", "next_focus"):
            if cls._question_has_internal_prompt_leak(cleaned.get(key)):
                cleaned[key] = None
        for key in ("target_evidence", "evidence_source_summary", "selected_followups"):
            if key in cleaned:
                cleaned[key] = cls._safe_visible_list(cleaned.get(key))
        return cleaned

    @classmethod
    def _sanitize_panel_context(
        cls,
        panel_context: Any,
        fallback_question: str,
    ) -> tuple[Dict[str, Any], bool]:
        if not isinstance(panel_context, dict):
            return {}, False
        sanitized = False
        context = dict(panel_context)
        moderator = dict(context.get("moderator") or {})
        if moderator:
            if cls._question_has_internal_prompt_leak(moderator.get("selected_question")):
                moderator["selected_question"] = fallback_question
                sanitized = True
            raw_followups = moderator.get("selected_followups") or []
            safe_followups = cls._safe_visible_list(raw_followups)
            if safe_followups != (raw_followups if isinstance(raw_followups, list) else [raw_followups]):
                sanitized = True
            moderator["selected_followups"] = safe_followups
            if isinstance(moderator.get("next_best_followup"), dict):
                cleaned_followup = cls._sanitize_followup_payload(
                    moderator.get("next_best_followup"),
                    fallback_question=fallback_question,
                )
                if cleaned_followup != moderator.get("next_best_followup"):
                    sanitized = True
                moderator["next_best_followup"] = cleaned_followup
            context["moderator"] = moderator

        panel_items = []
        for item in context.get("panel") or []:
            if not isinstance(item, dict):
                continue
            panel_item = dict(item)
            for key in ("question_candidates", "followup_candidates"):
                if key in panel_item:
                    safe_values = cls._safe_visible_list(panel_item.get(key))
                    if safe_values != panel_item.get(key):
                        sanitized = True
                    panel_item[key] = safe_values
            panel_items.append(panel_item)
        if panel_items:
            context["panel"] = panel_items

        if sanitized:
            metadata = dict(context.get("metadata") or {})
            metadata["question_sanitized_reason"] = "internal_prompt_leak"
            metadata["original_question_redacted"] = True
            context["metadata"] = metadata
        context = cls._sanitize_public_payload(
            context,
            fallback_question=fallback_question,
        )
        return context, sanitized

    @classmethod
    def _sanitize_question_public_fields(cls, question_meta: Dict) -> Dict:
        meta = dict(question_meta or {})
        sanitized = False
        question_text = str(meta.get("question") or "").strip()
        if cls._question_has_internal_prompt_leak(question_text):
            category, fallback_question = cls._safe_question_text_for_plan(
                index=int(meta.get("index") or 0),
                plan=meta,
                position_label="目标岗位",
            )
            meta["question"] = fallback_question
            meta["category"] = meta.get("category") or category
            question_text = fallback_question
            sanitized = True

        for key in ("question_target_gap", "question_reason", "panel_reasoning_summary"):
            if cls._question_has_internal_prompt_leak(meta.get(key)):
                meta[key] = None
                sanitized = True
        if cls._question_has_internal_prompt_leak(meta.get("feedback")):
            meta["feedback"] = ""
            sanitized = True

        for key in ("selected_followups", "question_target_evidence", "evidence_summary"):
            if key in meta:
                safe_values = cls._safe_visible_list(meta.get(key))
                if safe_values != meta.get(key):
                    sanitized = True
                meta[key] = safe_values

        if isinstance(meta.get("evaluation"), dict):
            meta["evaluation"] = cls._sanitize_round_evaluation_public_fields(
                meta.get("evaluation") or {},
                fallback_question=question_text or "请继续补充一个具体例子。",
            )

        panel_context, panel_sanitized = cls._sanitize_panel_context(
            meta.get("panel_context") or {},
            fallback_question=question_text or "请继续补充一个具体例子。",
        )
        if panel_context:
            meta["panel_context"] = panel_context
        sanitized = sanitized or panel_sanitized
        if sanitized:
            panel_context = dict(meta.get("panel_context") or {})
            metadata = dict(panel_context.get("metadata") or {})
            metadata["question_sanitized_reason"] = "internal_prompt_leak"
            metadata["original_question_redacted"] = True
            panel_context["metadata"] = metadata
            meta["panel_context"] = panel_context
        return meta

    @classmethod
    def _sanitize_round_evaluation_public_fields(
        cls,
        evaluation: Dict,
        fallback_question: str,
    ) -> Dict:
        cleaned = dict(evaluation or {})
        cleaned["selected_followups"] = cls._safe_visible_list(
            cleaned.get("selected_followups") or []
        )
        cleaned["feedback"] = cls._safe_visible_text(cleaned.get("feedback"))
        cleaned["strengths"] = cls._safe_visible_list(cleaned.get("strengths") or [])
        cleaned["gaps"] = cls._safe_visible_list(cleaned.get("gaps") or [])
        cleaned["next_focus"] = cls._safe_visible_text(cleaned.get("next_focus"))
        if isinstance(cleaned.get("moderator"), dict):
            moderator = dict(cleaned.get("moderator") or {})
            moderator["selected_followups"] = cls._safe_visible_list(
                moderator.get("selected_followups") or []
            )
            moderator["reasoning_summary"] = cls._safe_visible_text(
                moderator.get("reasoning_summary")
            )
            moderator["difficulty_hint"] = cls._safe_visible_text(
                moderator.get("difficulty_hint")
            )
            if isinstance(moderator.get("next_best_followup"), dict):
                moderator["next_best_followup"] = cls._sanitize_followup_payload(
                    moderator.get("next_best_followup"),
                    fallback_question=fallback_question,
                )
            cleaned["moderator"] = moderator
        if isinstance(cleaned.get("next_best_followup"), dict):
            cleaned["next_best_followup"] = cls._sanitize_followup_payload(
                cleaned.get("next_best_followup"),
                fallback_question=fallback_question,
            )
        for key in ("unresolved_gaps", "covered_points", "missed_points"):
            cleaned[key] = cls._safe_visible_list(cleaned.get(key) or [])
        if "actionable_tip" in cleaned:
            cleaned["actionable_tip"] = cls._safe_visible_text(cleaned.get("actionable_tip")) or ""
        if isinstance(cleaned.get("rubric_checklist"), list):
            safe_checklist = []
            for item in cleaned.get("rubric_checklist") or []:
                if not isinstance(item, dict):
                    continue
                criterion = cls._safe_visible_text(item.get("criterion"))
                if not criterion:
                    continue
                safe_checklist.append(
                    {
                        "criterion": criterion,
                        "status": str(item.get("status") or "partial"),
                        "evidence": cls._safe_visible_text(item.get("evidence")) or "",
                    }
                )
            cleaned["rubric_checklist"] = safe_checklist
        for key in ("evidence_strength_delta", "claim_confidence_change"):
            safe_items = []
            for item in cleaned.get(key) or []:
                if not isinstance(item, dict):
                    continue
                safe_item = dict(item)
                for text_key in ("evidence", "reason", "claim"):
                    if text_key in safe_item:
                        safe_item[text_key] = cls._safe_visible_text(safe_item.get(text_key))
                safe_items.append(safe_item)
            cleaned[key] = safe_items
        cleaned = cls._sanitize_public_payload(
            cleaned,
            fallback_question=fallback_question,
        )
        return cleaned
