"""Normalising LLM payloads for panel questions and evaluations."""

import logging
from typing import Any, Dict, List, Optional, Sequence
from app.services.client.output_safety_service import output_safety_service
from app.services.client.llm.constants import (
    PANEL_OUTPUT_VERSION,
    PANEL_ROLE_ALIAS,
    DEFAULT_PANEL_ROLES,
)

logger = logging.getLogger(__name__)


class PayloadNormalizerMixin:
    """Normalising LLM payloads for panel questions and evaluations. Mixed into AIService; call siblings through ``cls``."""

    @classmethod
    def _normalize_panel_roles(cls, panel_snapshot: Optional[Dict]) -> List[Dict]:
        raw_roles = (panel_snapshot or {}).get("roles") or []
        normalized = []
        for raw in raw_roles:
            role_key = raw.get("key") or raw.get("role_key") or raw.get("role")
            if not role_key:
                continue
            normalized.append(
                {
                    "role_key": role_key,
                    "role": PANEL_ROLE_ALIAS.get(role_key, role_key),
                    "name": raw.get("name") or role_key,
                    "focus": raw.get("focus") or raw.get("name") or role_key,
                }
            )
        return normalized or list(DEFAULT_PANEL_ROLES)

    @classmethod
    def _string_or_empty(cls, value: Any) -> str:
        if value is None:
            return ""
        return str(value).strip()

    @classmethod
    def _string_list(cls, value: Any, limit: int = 6) -> List[str]:
        if value is None:
            return []
        if isinstance(value, str):
            items = [value]
        elif isinstance(value, Sequence):
            items = list(value)
        else:
            items = [value]
        normalized = []
        for item in items:
            text = cls._string_or_empty(item)
            if text:
                normalized.append(text)
        return normalized[:limit]

    @classmethod
    def _public_string(cls, value: Any, fallback: str) -> str:
        return output_safety_service.sanitize_public_text(value, fallback=fallback)

    @classmethod
    def _public_string_list(cls, value: Any, limit: int = 6) -> List[str]:
        return [
            item
            for item in (
                output_safety_service.sanitize_public_text(text)
                for text in cls._string_list(value, limit=limit)
            )
            if item
        ][:limit]

    @classmethod
    def _safe_float(cls, value: Any, default: float = 0.0) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    @classmethod
    def _safe_bool(cls, value: Any, default: bool = False) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in {"true", "1", "yes", "y"}:
                return True
            if lowered in {"false", "0", "no", "n"}:
                return False
        return default

    @classmethod
    def _collect_retrieved_slice_ids(
        cls,
        knowledge_base: Optional[Dict] = None,
        question_plan: Optional[Sequence[Dict]] = None,
        question_meta: Optional[Dict] = None,
    ) -> List[int]:
        ordered_ids: List[int] = []
        def add_id(value: Any):
            try:
                slice_id = int(value)
            except (TypeError, ValueError):
                return
            if slice_id not in ordered_ids:
                ordered_ids.append(slice_id)
        for item in question_plan or []:
            for slice_item in item.get("selected_slices") or []:
                add_id(slice_item.get("slice_id"))
        for slice_item in (question_meta or {}).get("selected_slices") or []:
            add_id(slice_item.get("slice_id"))
        for slice_item in (knowledge_base or {}).get("slices") or []:
            add_id(slice_item.get("slice_id"))
        return ordered_ids

    @classmethod
    def _build_panel_metadata(
        cls,
        payload: Optional[Dict] = None,
        knowledge_base: Optional[Dict] = None,
        question_plan: Optional[Sequence[Dict]] = None,
        question_meta: Optional[Dict] = None,
    ) -> Dict:
        raw_metadata = (payload or {}).get("metadata") or {}
        return {
            "mode": raw_metadata.get("mode") or "panel",
            "version": raw_metadata.get("version") or PANEL_OUTPUT_VERSION,
            "retrieved_slice_ids": raw_metadata.get("retrieved_slice_ids")
            or cls._collect_retrieved_slice_ids(
                knowledge_base=knowledge_base,
                question_plan=question_plan,
                question_meta=question_meta,
            ),
            "fallback_allowed": cls._safe_bool(
                raw_metadata.get("fallback_allowed"),
                default=True,
            ),
        }

    @classmethod
    def _build_single_evaluation_metadata(
        cls,
        payload: Optional[Dict] = None,
        knowledge_base: Optional[Dict] = None,
        question_meta: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        retrieved_slice_ids = cls._normalize_id_list(
            (payload or {}).get("retrieved_slice_ids")
            or (payload or {}).get("used_slice_ids")
            or (question_meta or {}).get("used_slice_ids")
        )
        if not retrieved_slice_ids:
            retrieved_slice_ids = cls._collect_retrieved_slice_ids(
                knowledge_base=knowledge_base,
                question_meta=question_meta,
            )
        return {
            "mode": "single",
            "version": "single_evaluation_v1",
            "retrieved_slice_ids": retrieved_slice_ids,
            "fallback_allowed": True,
        }

    @classmethod
    def _question_target_evidence_summary(cls, question_meta: Optional[Dict]) -> List[str]:
        return cls._string_list(
            (question_meta or {}).get("question_target_evidence")
            or (question_meta or {}).get("blueprint_evidence_summary"),
            limit=4,
        )

    @classmethod
    def _question_target_evidence_ids(cls, question_meta: Optional[Dict]) -> List[int]:
        return cls._normalize_id_list(
            (question_meta or {}).get("question_target_evidence_ids")
            or (question_meta or {}).get("blueprint_evidence_ids"),
            limit=8,
        )

    @classmethod
    def _normalize_evidence_strength_delta(
        cls,
        items: Any,
        question_meta: Optional[Dict],
        strengths: Sequence[str],
        gaps: Sequence[str],
    ) -> List[Dict[str, Any]]:
        normalized: List[Dict[str, Any]] = []
        raw_items = items or []
        if isinstance(raw_items, (str, dict)):
            raw_items = [raw_items]

        default_summary = cls._question_target_evidence_summary(question_meta)
        default_ids = cls._question_target_evidence_ids(question_meta)
        fallback_evidence = default_summary[:1] or cls._string_list(
            [
                (question_meta or {}).get("question_target_gap"),
                *((question_meta or {}).get("evaluation_focus") or []),
            ],
            limit=1,
        )

        for item in raw_items:
            if isinstance(item, dict):
                evidence = cls._string_or_empty(
                    item.get("evidence")
                    or item.get("target")
                    or item.get("focus")
                    or item.get("claim")
                )
                delta = cls._string_or_empty(item.get("delta") or item.get("change")) or "unchanged"
                reason = cls._string_or_empty(item.get("reason") or item.get("summary"))
                raw_source_ids = cls._normalize_id_list(
                    item.get("source_ids") or item.get("evidence_source_ids"),
                    limit=8,
                )
                if raw_source_ids:
                    allowed_source_ids = set(default_ids)
                    source_ids = [source_id for source_id in raw_source_ids if source_id in allowed_source_ids]
                else:
                    source_ids = default_ids
                raw_source_summary = cls._string_list(
                    item.get("source_summary") or item.get("evidence_source_summary"),
                    limit=4,
                )
                source_summary = (
                    raw_source_summary
                    if raw_source_ids and len(source_ids) == len(raw_source_ids)
                    else default_summary
                )
            else:
                evidence = cls._string_or_empty(item)
                delta = "unchanged"
                reason = ""
                source_ids = default_ids
                source_summary = default_summary
            if not evidence:
                continue
            normalized.append(
                {
                    "evidence": evidence,
                    "delta": delta,
                    "reason": reason,
                    "source_ids": source_ids,
                    "source_summary": source_summary,
                }
            )
            if len(normalized) >= 4:
                break

        if normalized:
            return normalized

        if not fallback_evidence:
            return []

        if strengths:
            delta = "strengthened"
            reason = strengths[0]
        elif gaps:
            delta = "insufficient"
            reason = gaps[0]
        else:
            delta = "unchanged"
            reason = "This round did not add enough new evidence."

        return [
            {
                "evidence": fallback_evidence[0],
                "delta": delta,
                "reason": reason,
                "source_ids": default_ids,
                "source_summary": default_summary,
            }
        ]

    @classmethod
    def _normalize_claim_confidence_change(
        cls,
        items: Any,
        question_meta: Optional[Dict],
        strengths: Sequence[str],
        unresolved_gaps: Sequence[str],
    ) -> List[Dict[str, Any]]:
        normalized: List[Dict[str, Any]] = []
        raw_items = items or []
        if isinstance(raw_items, (str, dict)):
            raw_items = [raw_items]

        for item in raw_items:
            if isinstance(item, dict):
                claim = cls._string_or_empty(
                    item.get("claim")
                    or item.get("target")
                    or item.get("statement")
                )
                from_level = cls._string_or_empty(item.get("from_level") or item.get("before"))
                to_level = cls._string_or_empty(item.get("to_level") or item.get("after"))
                change = cls._string_or_empty(item.get("change") or item.get("delta"))
                reason = cls._string_or_empty(item.get("reason") or item.get("summary"))
                source = cls._string_or_empty(item.get("source"))
                role_only = (
                    cls._is_role_reference_text(source, claim, reason)
                    or (
                        bool(item.get("role_requirement_source_ids"))
                        and not bool(item.get("evidence_ids"))
                    )
                )
            else:
                claim = cls._string_or_empty(item)
                from_level = ""
                to_level = ""
                change = ""
                reason = ""
                role_only = cls._is_role_reference_text(claim)
            if not claim:
                continue
            if role_only:
                continue
            normalized.append(
                {
                    "claim": claim,
                    "from_level": from_level or "weak",
                    "to_level": to_level or from_level or "weak",
                    "change": change or "unchanged",
                    "reason": reason,
                }
            )
            if len(normalized) >= 4:
                break

        if normalized:
            return normalized

        high_risk_claims = cls._string_list(
            (question_meta or {}).get("blueprint_high_risk_claims"),
            limit=2,
        )
        if not high_risk_claims:
            return []

        weak_status = cls._string_or_empty((question_meta or {}).get("blueprint_requirement_status"))
        from_level = "weak" if weak_status in {"weak", "unsupported"} else "moderate"
        if strengths and not unresolved_gaps:
            to_level = "moderate" if from_level == "weak" else "strong"
            change = "increased"
            reason = strengths[0]
        elif unresolved_gaps:
            to_level = from_level
            change = "unchanged"
            reason = unresolved_gaps[0]
        else:
            to_level = from_level
            change = "unchanged"
            reason = "No strong new evidence was added in this round."

        return [
            {
                "claim": high_risk_claims[0],
                "from_level": from_level,
                "to_level": to_level,
                "change": change,
                "reason": reason,
            }
        ]

    @classmethod
    def _normalize_next_best_followup(
        cls,
        payload: Any,
        question_meta: Optional[Dict],
        selected_followups: Sequence[str],
        unresolved_gaps: Sequence[str],
    ) -> Optional[Dict[str, Any]]:
        raw = payload or {}
        if isinstance(raw, str):
            raw = {"question": raw}
        if not isinstance(raw, dict):
            raw = {}

        question = cls._string_or_empty(
            raw.get("question")
            or raw.get("followup")
            or raw.get("selected_question")
        )
        if not question and selected_followups:
            question = cls._string_or_empty(selected_followups[0])
        if not question:
            return None

        target_gap = cls._string_or_empty(raw.get("target_gap")) or (
            unresolved_gaps[0]
            if unresolved_gaps
            else cls._string_or_empty((question_meta or {}).get("question_target_gap"))
        )
        target_evidence = cls._string_list(raw.get("target_evidence"), limit=4) or cls._question_target_evidence_summary(question_meta)
        allowed_candidate_ids = set(cls._question_target_evidence_ids(question_meta))
        raw_evidence_source_ids = cls._normalize_id_list(
            raw.get("evidence_source_ids")
            or raw.get("source_ids")
            or raw.get("slice_ids"),
            limit=8,
        )
        evidence_source_ids = [
            item for item in raw_evidence_source_ids if item in allowed_candidate_ids
        ] or cls._question_target_evidence_ids(question_meta)
        evidence_source_summary = cls._string_list(
            raw.get("evidence_source_summary") or raw.get("source_summary"),
            limit=4,
        ) or target_evidence
        reason = cls._string_or_empty(raw.get("reason"))
        if not reason:
            if evidence_source_summary:
                reason = (
                    f"继续围绕“{target_gap or '当前缺口'}”验证，当前主要证据来自："
                    + "；".join(evidence_source_summary[:2])
                )
            else:
                reason = (
                    f"继续围绕“{target_gap or '当前缺口'}”追问，当前证据仍不足，需要更具体的事实支持。"
                )

        return {
            "question": question,
            "reason": reason,
            "target_gap": target_gap or None,
            "target_evidence": target_evidence,
            "evidence_source_ids": evidence_source_ids,
            "evidence_source_summary": evidence_source_summary,
        }

    @classmethod
    def _normalize_evidence_followup_fields(
        cls,
        payload: Dict[str, Any],
        question_meta: Optional[Dict],
        selected_followups: Sequence[str],
        strengths: Sequence[str],
        gaps: Sequence[str],
        next_focus: str,
    ) -> Dict[str, Any]:
        unresolved_gaps = cls._string_list(
            payload.get("unresolved_gaps") or gaps or ([next_focus] if next_focus else []),
            limit=4,
        )
        evidence_strength_delta = cls._normalize_evidence_strength_delta(
            payload.get("evidence_strength_delta"),
            question_meta=question_meta,
            strengths=strengths,
            gaps=unresolved_gaps or gaps,
        )
        claim_confidence_change = cls._normalize_claim_confidence_change(
            payload.get("claim_confidence_change"),
            question_meta=question_meta,
            strengths=strengths,
            unresolved_gaps=unresolved_gaps,
        )
        next_best_followup = cls._normalize_next_best_followup(
            payload.get("next_best_followup")
            or (payload.get("moderator") or {}).get("next_best_followup"),
            question_meta=question_meta,
            selected_followups=selected_followups,
            unresolved_gaps=unresolved_gaps,
        )
        return {
            "evidence_strength_delta": evidence_strength_delta,
            "claim_confidence_change": claim_confidence_change,
            "unresolved_gaps": unresolved_gaps,
            "next_best_followup": next_best_followup,
            **cls._normalize_atomic_rubric_fields(
                payload=payload,
                strengths=strengths,
                gaps=gaps,
                unresolved_gaps=unresolved_gaps,
                next_best_followup=next_best_followup,
            ),
        }

    @classmethod
    def _normalize_atomic_rubric_fields(
        cls,
        *,
        payload: Dict[str, Any],
        strengths: Sequence[str],
        gaps: Sequence[str],
        unresolved_gaps: Sequence[str],
        next_best_followup: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        raw_checklist = payload.get("rubric_checklist")
        if not isinstance(raw_checklist, list):
            raw_checklist = (payload.get("moderator") or {}).get("rubric_checklist")
        checklist: List[Dict[str, str]] = []
        valid_statuses = {"covered", "partial", "missed"}
        if isinstance(raw_checklist, list):
            for entry in raw_checklist:
                if not isinstance(entry, dict):
                    continue
                criterion = cls._string_or_empty(
                    entry.get("criterion") or entry.get("point") or entry.get("item")
                )
                if not criterion:
                    continue
                raw_status = cls._string_or_empty(entry.get("status")).lower()
                if raw_status in {"pass", "met", "yes", "true", "done"}:
                    status = "covered"
                elif raw_status in {"missing", "fail", "no", "false", "gap"}:
                    status = "missed"
                elif raw_status in valid_statuses:
                    status = raw_status
                else:
                    status = "partial"
                evidence = cls._string_or_empty(
                    entry.get("evidence") or entry.get("reason") or entry.get("detail")
                )
                checklist.append(
                    {
                        "criterion": criterion[:140],
                        "status": status,
                        "evidence": evidence[:240],
                    }
                )
                if len(checklist) >= 6:
                    break

        covered_points = cls._string_list(
            payload.get("covered_points")
            or (payload.get("moderator") or {}).get("covered_points")
            or [item["criterion"] for item in checklist if item["status"] == "covered"]
            or list(strengths),
            limit=5,
        )
        missed_points = cls._string_list(
            payload.get("missed_points")
            or (payload.get("moderator") or {}).get("missed_points")
            or [item["criterion"] for item in checklist if item["status"] in {"missed", "partial"}]
            or list(unresolved_gaps)
            or list(gaps),
            limit=5,
        )
        if not checklist:
            for item in covered_points[:3]:
                checklist.append({"criterion": item[:140], "status": "covered", "evidence": "回答中已体现该要点。"})
            for item in missed_points[:3]:
                checklist.append({"criterion": item[:140], "status": "missed", "evidence": "本轮回答尚未给出足够具体的事实或量化依据。"})

        actionable_tip = cls._string_or_empty(
            payload.get("actionable_tip")
            or (payload.get("moderator") or {}).get("actionable_tip")
        )
        if not actionable_tip:
            if missed_points:
                actionable_tip = f"重练建议：优先补齐“{missed_points[0]}”，按背景-你的决策-量化结果三步展开。"
            elif isinstance(next_best_followup, dict) and next_best_followup.get("question"):
                actionable_tip = f"重练建议：尝试提前回应追问“{next_best_followup['question']}”。"
            else:
                actionable_tip = "重练建议：补充一组可验证的量化指标与关键技术/业务取舍。"

        return {
            "rubric_checklist": checklist[:6],
            "covered_points": covered_points,
            "missed_points": missed_points,
            "actionable_tip": actionable_tip[:300],
        }

    @classmethod
    def _normalize_single_evaluation_payload(
        cls,
        payload: Dict,
        question_meta: Optional[Dict] = None,
        knowledge_base: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("Evaluation payload is not an object")
        feedback = cls._string_or_empty(payload.get("feedback"))
        if not feedback:
            raise ValueError("Evaluation payload is missing feedback")
        strengths = cls._string_list(payload.get("strengths"))
        gaps = cls._string_list(payload.get("gaps"))
        selected_followups = cls._string_list(
            payload.get("selected_followups")
            or payload.get("followup_candidates")
            or (question_meta or {}).get("selected_followups")
        )
        next_focus = cls._string_or_empty(payload.get("next_focus"))
        loop_fields = cls._normalize_evidence_followup_fields(
            payload=payload,
            question_meta=question_meta,
            selected_followups=selected_followups,
            strengths=strengths,
            gaps=gaps,
            next_focus=next_focus,
        )
        return {
            "score": cls._safe_float(payload.get("score"), default=5.0),
            "feedback": feedback,
            "follow_up": cls._safe_bool(payload.get("follow_up"), default=bool(selected_followups)),
            "strengths": strengths,
            "gaps": gaps,
            "next_focus": next_focus,
            "selected_followups": selected_followups,
            "metadata": cls._build_single_evaluation_metadata(
                payload=payload,
                knowledge_base=knowledge_base,
                question_meta=question_meta,
            ),
            **loop_fields,
        }

    @classmethod
    def _build_panel_role_views(
        cls,
        payload: Optional[Dict],
        panel_roles: Sequence[Dict],
        default_question_candidates: Optional[Sequence[str]] = None,
        default_followups: Optional[Sequence[str]] = None,
        default_evaluation_points: Optional[Sequence[str]] = None,
    ) -> List[Dict]:
        raw_items = []
        if isinstance(payload, dict):
            if isinstance(payload.get("panel"), list):
                raw_items = payload.get("panel") or []
            elif isinstance(payload.get("panel_views"), list):
                raw_items = payload.get("panel_views") or []
        role_map = {}
        for raw in raw_items:
            if not isinstance(raw, dict):
                continue
            candidates = {
                raw.get("role"),
                raw.get("role_key"),
                PANEL_ROLE_ALIAS.get(raw.get("role"), raw.get("role")),
                PANEL_ROLE_ALIAS.get(raw.get("role_key"), raw.get("role_key")),
            }
            for candidate in candidates:
                if candidate:
                    role_map[str(candidate)] = raw
        normalized = []
        for role in panel_roles:
            raw = role_map.get(role["role_key"]) or role_map.get(role["role"]) or {}
            normalized.append(
                {
                    "role": role["role"],
                    "role_key": role["role_key"],
                    "focus": cls._string_or_empty(raw.get("focus")) or role["focus"],
                    "question_candidates": cls._string_list(
                        raw.get("question_candidates") or default_question_candidates
                    ),
                    "followup_candidates": cls._string_list(
                        raw.get("followup_candidates") or default_followups
                    ),
                    "evaluation_points": cls._string_list(
                        raw.get("evaluation_points") or default_evaluation_points
                    ),
                }
            )
        return normalized

    @classmethod
    def _normalize_panel_question_payload(
        cls,
        payload: Dict,
        question_plan: Sequence[Dict],
        knowledge_base: Optional[Dict] = None,
        panel_snapshot: Optional[Dict] = None,
    ) -> Dict:
        if not isinstance(payload, dict):
            raise ValueError("Panel payload is not an object")
        panel_roles = cls._normalize_panel_roles(panel_snapshot)
        raw_moderator = payload.get("moderator") or {}
        raw_decisions = raw_moderator.get("selected_questions")
        if not isinstance(raw_decisions, list):
            raw_decisions = payload.get("questions") or []
        if not isinstance(raw_decisions, list):
            raise ValueError("Panel selected questions payload is not a list")
        base_panel = cls._build_panel_role_views(
            payload=payload,
            panel_roles=panel_roles,
        )
        moderator_feedback_style = (
            cls._string_or_empty(raw_moderator.get("feedback_style"))
            or cls._string_or_empty(payload.get("moderator_style"))
        )
        moderator_difficulty_hint = cls._string_or_empty(raw_moderator.get("difficulty_hint"))
        moderator_summary = cls._string_or_empty(raw_moderator.get("reasoning_summary"))
        metadata = cls._build_panel_metadata(
            payload=payload,
            knowledge_base=knowledge_base,
            question_plan=question_plan,
        )
        questions = []
        moderator_questions = []
        for index, plan in enumerate(question_plan):
            raw = raw_decisions[index] if index < len(raw_decisions) else {}
            if isinstance(raw, str):
                raw = {"selected_question": raw}
            if not isinstance(raw, dict):
                raise ValueError(f"Panel question decision #{index} is invalid")
            question_text = cls._public_string(
                raw.get("selected_question") or raw.get("question"),
                fallback="题目生成异常：系统已拦截内部调试信息，请重新生成。",
            )
            if not question_text:
                raise ValueError(f"Panel question decision #{index} is missing selected_question")
            selected_followups = cls._public_string_list(
                raw.get("selected_followups") or raw.get("followup_candidates")
            )
            evaluation_points = cls._public_string_list(
                raw.get("evaluation_points") or plan.get("evaluation_focus")
            )
            reasoning_summary = cls._public_string(
                raw.get("reasoning_summary")
                or raw.get("panel_reasoning_summary")
                or moderator_summary,
                fallback="系统已隐藏内部评估说明。",
            )
            used_slice_ids = raw.get("used_slice_ids") or raw.get("retrieved_slice_ids") or [
                item.get("slice_id") for item in (plan.get("selected_slices") or []) if item.get("slice_id")
            ]
            panel_views = cls._build_panel_role_views(
                payload=payload,
                panel_roles=panel_roles,
                default_question_candidates=[question_text],
                default_followups=selected_followups,
                default_evaluation_points=evaluation_points,
            )
            panel_context = {
                "panel": panel_views,
                "moderator": {
                    "selected_question": question_text,
                    "selected_followups": selected_followups,
                    "reasoning_summary": reasoning_summary,
                    "feedback_style": moderator_feedback_style,
                    "difficulty_hint": cls._string_or_empty(
                        raw.get("difficulty_hint") or moderator_difficulty_hint
                    ),
                },
                "metadata": {
                    **metadata,
                    "retrieved_slice_ids": used_slice_ids or metadata["retrieved_slice_ids"],
                },
            }
            question_item = {
                "index": index,
                "question": question_text,
                "category": raw.get("category") or plan.get("category"),
                "stage": raw.get("stage") or plan.get("stage"),
                "lead_role": raw.get("lead_role") or plan.get("lead_role"),
                "support_roles": raw.get("support_roles") or plan.get("support_roles") or [],
                "intent": raw.get("intent") or plan.get("intent"),
                "evaluation_focus": evaluation_points or plan.get("evaluation_focus") or [],
                "used_slice_ids": used_slice_ids or [],
                "selected_followups": selected_followups,
                "panel_reasoning_summary": reasoning_summary,
                "difficulty_hint": panel_context["moderator"]["difficulty_hint"],
                "panel_context": panel_context,
            }
            questions.append(question_item)
            moderator_questions.append(
                {
                    "index": index,
                    "selected_question": question_text,
                    "selected_followups": selected_followups,
                    "reasoning_summary": reasoning_summary,
                    "difficulty_hint": panel_context["moderator"]["difficulty_hint"],
                    "used_slice_ids": used_slice_ids or [],
                }
            )
        return {
            "panel": base_panel,
            "moderator": {
                "selected_questions": moderator_questions,
                "reasoning_summary": moderator_summary,
                "feedback_style": moderator_feedback_style,
                "difficulty_hint": moderator_difficulty_hint,
            },
            "metadata": metadata,
            "questions": questions,
            "moderator_style": moderator_feedback_style,
        }

    @classmethod
    def _normalize_panel_evaluation_payload(
        cls,
        payload: Dict,
        question_meta: Optional[Dict] = None,
        knowledge_base: Optional[Dict] = None,
        panel_snapshot: Optional[Dict] = None,
    ) -> Dict:
        if not isinstance(payload, dict):
            raise ValueError("Panel evaluation payload is not an object")
        panel_roles = cls._normalize_panel_roles(panel_snapshot)
        raw_moderator = payload.get("moderator") or {}
        moderator_feedback = cls._string_or_empty(
            raw_moderator.get("feedback") or payload.get("feedback")
        )
        if not moderator_feedback:
            raise ValueError("Panel evaluation payload is missing feedback")
        metadata = cls._build_panel_metadata(
            payload=payload,
            knowledge_base=knowledge_base,
            question_meta=question_meta,
        )
        selected_followups = cls._string_list(
            raw_moderator.get("selected_followups")
            or payload.get("selected_followups")
            or (question_meta or {}).get("selected_followups")
        )
        evaluation_points = cls._string_list(
            payload.get("evaluation_points")
            or raw_moderator.get("evaluation_points")
            or (question_meta or {}).get("evaluation_focus")
        )
        reasoning_summary = cls._string_or_empty(raw_moderator.get("reasoning_summary"))
        panel = cls._build_panel_role_views(
            payload=payload,
            panel_roles=panel_roles,
            default_question_candidates=[(question_meta or {}).get("question")] if (question_meta or {}).get("question") else [],
            default_followups=selected_followups,
            default_evaluation_points=evaluation_points,
        )
        score = cls._safe_float(raw_moderator.get("score") or payload.get("score"), default=5.0)
        strengths = cls._string_list(payload.get("strengths"))
        gaps = cls._string_list(payload.get("gaps"))
        moderator = {
            "selected_question": cls._string_or_empty((question_meta or {}).get("question")),
            "selected_followups": selected_followups,
            "reasoning_summary": reasoning_summary,
            "feedback_style": cls._string_or_empty(raw_moderator.get("feedback_style")),
            "difficulty_hint": cls._string_or_empty(
                raw_moderator.get("difficulty_hint") or (question_meta or {}).get("difficulty_hint")
            ),
            "score": score,
            "feedback": moderator_feedback,
            "follow_up": cls._safe_bool(
                raw_moderator.get("follow_up") if "follow_up" in raw_moderator else payload.get("follow_up"),
                default=False,
            ),
            "next_focus": cls._string_or_empty(
                raw_moderator.get("next_focus") or payload.get("next_focus")
            ),
        }
        loop_fields = cls._normalize_evidence_followup_fields(
            payload=payload,
            question_meta=question_meta,
            selected_followups=selected_followups,
            strengths=strengths,
            gaps=gaps,
            next_focus=moderator["next_focus"],
        )
        moderator["next_best_followup"] = loop_fields.get("next_best_followup")
        moderator["shared_evidence_ids"] = metadata.get("retrieved_slice_ids") or []
        moderator["shared_evidence_summary"] = cls._question_target_evidence_summary(question_meta)
        return {
            "score": score,
            "feedback": moderator_feedback,
            "follow_up": moderator["follow_up"],
            "strengths": strengths,
            "gaps": gaps,
            "next_focus": moderator["next_focus"],
            "panel_views": [
                {
                    "role": item["role_key"],
                    "title": item.get("name") or item.get("role_key") or item.get("role"),
                    "summary": "; ".join(item["evaluation_points"] or item["followup_candidates"] or [item["focus"]]),
                    "shared_evidence_ids": metadata.get("retrieved_slice_ids") or [],
                    "shared_evidence_summary": cls._question_target_evidence_summary(question_meta),
                }
                for item in panel
            ],
            "panel": panel,
            "moderator": moderator,
            "metadata": metadata,
            **loop_fields,
        }
