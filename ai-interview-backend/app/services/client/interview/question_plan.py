"""Interview blueprint, evidence trace and question routing plan."""

import logging
from typing import Any, Dict, List, Optional, Sequence


from app.services.client.ai_service import AIService
from app.services.client.position_knowledge_base_slice_service import (
    position_knowledge_base_slice_service,
)
from app.services.client.interview.constants import (
    QUESTION_TEMPLATES,
    QUESTION_ORDERS,
)

logger = logging.getLogger(__name__)


class QuestionPlanMixin:
    """Interview blueprint, evidence trace and question routing plan. Mixed into InterviewService; call siblings through ``cls``."""

    @classmethod
    def _blueprint_claim_strings(cls, interview_blueprint: Optional[Dict], limit: int = 4) -> List[str]:
        claims: List[str] = []
        for item in (interview_blueprint or {}).get("high_risk_claims") or []:
            text = ""
            if isinstance(item, dict):
                text = str(item.get("claim") or "").strip()
                role_only = (
                    AIService._is_role_reference_text(
                        item.get("source"),
                        item.get("claim"),
                        item.get("risk_reason"),
                        item.get("evidence"),
                    )
                    or (
                        bool(item.get("role_requirement_source_ids"))
                        and not bool(item.get("evidence_ids"))
                    )
                )
                if role_only:
                    continue
            else:
                text = str(item).strip()
                if AIService._is_role_reference_text(text):
                    continue
            if text and text not in claims:
                claims.append(text)
            if len(claims) >= limit:
                break
        return claims

    @classmethod
    def _question_target_evidence_ids(cls, question_meta: Optional[Dict]) -> List[int]:
        ordered: List[int] = []
        for source in (
            (question_meta or {}).get("question_target_evidence_ids") or [],
            (question_meta or {}).get("blueprint_evidence_ids") or [],
        ):
            for value in source:
                try:
                    slice_id = int(value)
                except (TypeError, ValueError):
                    continue
                if slice_id not in ordered:
                    ordered.append(slice_id)
        return ordered[:8]

    @classmethod
    def _question_target_evidence_summary(cls, question_meta: Optional[Dict]) -> List[str]:
        summary = cls._unique_strings(
            [
                *((question_meta or {}).get("question_target_evidence") or []),
                *((question_meta or {}).get("blueprint_evidence_summary") or []),
            ],
            limit=4,
        )
        return summary

    @classmethod
    def _derive_question_target_fields(cls, question_meta: Optional[Dict]) -> Dict[str, Any]:
        meta = dict(question_meta or {})
        target_gap = (
            str(meta.get("question_target_gap") or "").strip()
            or str(meta.get("blueprint_track") or "").strip()
            or next(
                (
                    str(item).strip()
                    for item in (meta.get("evaluation_focus") or [])
                    if str(item).strip()
                ),
                "",
            )
            or str(meta.get("intent") or "").strip()
            or str(meta.get("category") or "").strip()
        )
        target_evidence = cls._question_target_evidence_summary(meta)
        target_evidence_ids = cls._question_target_evidence_ids(meta)
        reason = str(meta.get("question_reason") or "").strip()
        requirement_status = str(meta.get("blueprint_requirement_status") or "").strip()
        if not reason:
            if meta.get("is_dynamic_followup"):
                reason = (
                    f"继续验证上一轮暴露的薄弱证据：{target_gap}"
                    if target_gap
                    else "继续验证上一轮回答里尚未被补强的关键证据。"
                )
            elif requirement_status == "unsupported":
                reason = (
                    f"当前几乎没有直接证据支持“{target_gap}”，需要先做保守验证。"
                    if target_gap
                    else "当前直接证据很弱，需要先做保守验证。"
                )
            elif requirement_status == "weak":
                reason = (
                    f"当前只有弱证据支持“{target_gap}”，需要通过本题继续核实。"
                    if target_gap
                    else "当前只有弱证据支持这一能力，需要通过本题继续核实。"
                )
            elif target_evidence:
                reason = (
                    f"围绕已命中的简历证据与岗位知识库追问依据继续核实“{target_gap}”是否真实成立。"
                    if target_gap
                    else "围绕已命中的简历证据与岗位知识库追问依据继续核实候选人的真实能力边界。"
                )
            else:
                reason = (
                    f"围绕“{target_gap}”补齐更具体的事实和证据。"
                    if target_gap
                    else "补齐更具体的事实和证据，避免只停留在泛化表述。"
                )

        return {
            "question_target_gap": target_gap or None,
            "question_target_evidence": target_evidence,
            "question_target_evidence_ids": target_evidence_ids,
            "question_reason": reason,
        }

    @classmethod
    def _slice_ids_for_blueprint(cls, question_plan: Sequence[Dict]) -> List[int]:
        ordered: List[int] = []
        for item in question_plan or []:
            for slice_item in item.get("selected_slices") or []:
                try:
                    slice_id = int(slice_item.get("slice_id"))
                except (TypeError, ValueError):
                    continue
                if slice_id not in ordered:
                    ordered.append(slice_id)
        return ordered

    @classmethod
    def _apply_blueprint_to_question_plan(
        cls,
        question_plan: Sequence[Dict],
        interview_blueprint: Optional[Dict],
    ) -> List[Dict]:
        if not interview_blueprint:
            return [dict(item) for item in question_plan]

        tracks = list((interview_blueprint or {}).get("priority_question_tracks") or [])
        training_focus = cls._unique_strings(
            (interview_blueprint or {}).get("training_focus") or [],
            limit=4,
        )
        high_risk_claims = cls._blueprint_claim_strings(interview_blueprint, limit=4)
        blueprint_evidence = (interview_blueprint or {}).get("blueprint_evidence") or {}
        global_evidence_ids = []
        for value in blueprint_evidence.get("slice_ids") or []:
            try:
                slice_id = int(value)
            except (TypeError, ValueError):
                continue
            if slice_id not in global_evidence_ids:
                global_evidence_ids.append(slice_id)
        global_candidate_evidence_summary = cls._unique_strings(
            [
                *(blueprint_evidence.get("resume_evidence_summary") or []),
            ],
            limit=4,
        )
        global_role_calibration_summary = cls._unique_strings(
            blueprint_evidence.get("slice_summaries") or [],
            limit=4,
        )

        enriched_plan: List[Dict] = []
        for index, item in enumerate(question_plan or []):
            next_item = dict(item)
            track_item = tracks[min(index, len(tracks) - 1)] if tracks else None
            if isinstance(track_item, dict):
                track_name = str(track_item.get("track") or "").strip()
                track_status = str(track_item.get("requirement_status") or "weak").strip() or "weak"
                track_reason = str(track_item.get("reason") or "").strip()
                track_ids = []
                for value in track_item.get("evidence_ids") or []:
                    try:
                        slice_id = int(value)
                    except (TypeError, ValueError):
                        continue
                    if slice_id not in track_ids:
                        track_ids.append(slice_id)
                track_role_ids = []
                for value in track_item.get("role_requirement_source_ids") or []:
                    try:
                        slice_id = int(value)
                    except (TypeError, ValueError):
                        continue
                    if slice_id not in track_role_ids:
                        track_role_ids.append(slice_id)
            else:
                track_name = ""
                track_status = "weak"
                track_reason = ""
                track_ids = []
                track_role_ids = []

            if not track_name and training_focus:
                track_name = training_focus[min(index, len(training_focus) - 1)]
            if track_name:
                candidate_summary_seed = [track_reason] if track_reason and track_ids else []
                role_summary_seed = [track_reason] if track_reason and not track_ids else []
                next_item["blueprint_track"] = track_name
                next_item["blueprint_requirement_status"] = track_status
                next_item["blueprint_evidence_ids"] = track_ids[:4]
                next_item["blueprint_role_calibration_ids"] = track_role_ids[:4] or global_evidence_ids[:4]
                next_item["blueprint_evidence_summary"] = cls._unique_strings(
                    [*candidate_summary_seed, *global_candidate_evidence_summary],
                    limit=3,
                )
                next_item["blueprint_role_calibration_summary"] = cls._unique_strings(
                    [*role_summary_seed, *global_role_calibration_summary],
                    limit=3,
                )
                next_item["evaluation_focus"] = cls._unique_strings(
                    [
                        *(next_item.get("evaluation_focus") or []),
                        track_name,
                        *training_focus[:1],
                    ],
                    limit=6,
                )

            if high_risk_claims and index < 2:
                high_risk_claim = high_risk_claims[min(index, len(high_risk_claims) - 1)]
                next_item["blueprint_high_risk_claims"] = high_risk_claims[:3]
                next_item["selected_followups"] = cls._unique_strings(
                    [*(next_item.get("selected_followups") or []), high_risk_claim],
                    limit=3,
                )

            enriched_plan.append(next_item)
        return enriched_plan

    @classmethod
    def _compact_slice(cls, item: Dict) -> Dict:
        return {
            "slice_id": item.get("slice_id"),
            "title": item.get("title"),
            "content": item.get("content"),
            "slice_type": item.get("slice_type"),
            "source_section": item.get("source_section"),
            "source_scope": item.get("source_scope"),
            "difficulty": item.get("difficulty"),
            "priority": item.get("priority"),
            "stage_tags": item.get("stage_tags") or [],
            "role_tags": item.get("role_tags") or [],
            "topic_tags": item.get("topic_tags") or [],
            "skill_tags": item.get("skill_tags") or [],
            "scene_tags": item.get("scene_tags") or [],
            "keywords": item.get("keywords") or [],
            "routing_score": item.get("routing_score"),
            "routing_reasons": item.get("routing_reasons") or [],
            "routing_heads": item.get("routing_heads") or {},
            "grounding_confidence": item.get("grounding_confidence"),
            "grounding_warnings": item.get("grounding_warnings") or [],
        }

    @classmethod
    def _grounding_confidence_summary(cls, selected_slices: Sequence[Dict]) -> Dict:
        counts = {"high": 0, "medium": 0, "low": 0, "unknown": 0}
        warnings: List[str] = []
        low_confidence_slice_ids: List[int] = []
        for item in selected_slices or []:
            confidence = str(item.get("grounding_confidence") or "unknown").lower()
            if confidence not in counts:
                confidence = "unknown"
            counts[confidence] += 1
            if confidence == "low":
                try:
                    low_confidence_slice_ids.append(int(item.get("slice_id")))
                except (TypeError, ValueError):
                    pass
            for warning in item.get("grounding_warnings") or []:
                warning_text = str(warning).strip()
                if warning_text and warning_text not in warnings:
                    warnings.append(warning_text)
        ordered = ["low", "medium", "high", "unknown"]
        lowest_confidence = next((key for key in ordered if counts.get(key)), "unknown")
        return {
            "counts": counts,
            "lowest_confidence": lowest_confidence,
            "warnings": warnings[:6],
            "low_confidence_slice_ids": low_confidence_slice_ids[:6],
        }

    @classmethod
    def _slice_label(cls, item: Dict) -> str:
        title = str(item.get("title") or "").strip()
        if title:
            return title
        slice_id = item.get("slice_id")
        if slice_id:
            return f"切片 #{slice_id}"
        return "知识切片"

    @classmethod
    def _build_evidence_trace(cls, selected_slices: Sequence[Dict], used_slice_ids: Optional[Sequence[int]] = None) -> List[Dict]:
        selected_ids = set()
        for value in used_slice_ids or []:
            try:
                selected_ids.add(int(value))
            except (TypeError, ValueError):
                continue

        trace = []
        for item in selected_slices or []:
            try:
                slice_id = int(item.get("slice_id"))
            except (TypeError, ValueError):
                slice_id = None
            reasons = [str(reason).strip() for reason in (item.get("routing_reasons") or []) if str(reason).strip()]
            trace.append(
                {
                    "slice_id": slice_id,
                    "title": cls._slice_label(item),
                    "source_section": item.get("source_section") or item.get("slice_type"),
                    "reason_summary": "；".join(reasons[:3]),
                    "reasons": reasons[:4],
                    "routing_heads": item.get("routing_heads") or {},
                    "grounding_confidence": item.get("grounding_confidence"),
                    "grounding_warnings": item.get("grounding_warnings") or [],
                    "quote": str(item.get("content") or "").strip()[:120],
                    "is_selected": bool(slice_id and slice_id in selected_ids) if selected_ids else True,
                }
            )
        return trace

    @classmethod
    def _build_evidence_summary(cls, selected_slices: Sequence[Dict], used_slice_ids: Optional[Sequence[int]] = None) -> List[str]:
        trace = cls._build_evidence_trace(selected_slices, used_slice_ids=used_slice_ids)
        summary = []
        for item in trace[:3]:
            label = item.get("title") or "知识切片"
            reason = item.get("reason_summary") or "已命中相关岗位证据"
            summary.append(f"{label}：{reason}")
        return summary

    @classmethod
    def _route_item_to_text(cls, value) -> str:
        if value is None:
            return ""
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, (int, float, bool)):
            return str(value)
        if isinstance(value, dict):
            preferred_keys = (
                "title",
                "name",
                "project",
                "role",
                "company",
                "position",
                "skill",
                "evidence",
                "description",
                "summary",
                "content",
                "details",
                "result",
                "technologies",
            )
            parts = [
                cls._route_item_to_text(value.get(key))
                for key in preferred_keys
                if value.get(key) is not None
            ]
            if not parts:
                parts = [cls._route_item_to_text(item) for item in list(value.values())[:6]]
            return " ".join(part for part in parts if part)
        if isinstance(value, (list, tuple, set)):
            return " ".join(
                part
                for part in (cls._route_item_to_text(item) for item in value)
                if part
            )
        return str(value).strip()

    @classmethod
    def _route_values_to_texts(cls, values, limit: int) -> List[str]:
        if values is None:
            return []
        if isinstance(values, (str, dict)):
            values = [values]
        cleaned = []
        for item in values:
            text = cls._route_item_to_text(item)
            if text:
                cleaned.append(text)
            if len(cleaned) >= limit:
                break
        return cleaned

    @classmethod
    def _resume_route_text(cls, parsed_resume: Dict) -> str:
        parts = []
        normalized = parsed_resume.get("normalized_resume") if isinstance(parsed_resume, dict) else None
        if isinstance(normalized, dict):
            profile = normalized.get("profile") or {}
            if profile:
                parts.append(cls._route_item_to_text(profile))
            for key in (
                "education",
                "skills",
                "projects",
                "experience",
                "awards",
                "campus_experience",
            ):
                value = normalized.get(key)
                if value:
                    parts.append(cls._route_item_to_text(value))
        if parsed_resume.get("summary"):
            parts.append(cls._route_item_to_text(parsed_resume["summary"]))
        if parsed_resume.get("education"):
            parts.append(cls._route_item_to_text(parsed_resume["education"]))
        if parsed_resume.get("skills"):
            parts.append(" ".join(cls._route_values_to_texts(parsed_resume.get("skills"), 12)))
        if parsed_resume.get("projects"):
            parts.append(" ".join(cls._route_values_to_texts(parsed_resume.get("projects"), 4)))
        if parsed_resume.get("experience"):
            parts.append(" ".join(cls._route_values_to_texts(parsed_resume.get("experience"), 4)))
        return "\n".join(part for part in parts if part)

    @classmethod
    def _ability_verification_targets(cls, matching_metrics: Optional[Dict]) -> List[Dict]:
        snapshot = (matching_metrics or {}).get("resume_evaluation_snapshot") or {}
        profile = snapshot.get("ability_profile") or (matching_metrics or {}).get("ability_gap_profile") or {}
        snapshot_targets = snapshot.get("verification_targets") or []
        if isinstance(snapshot_targets, list) and snapshot_targets:
            return snapshot_targets[:8]
        raw_items = profile.get("top_gaps") or profile.get("items") or []
        if not isinstance(raw_items, list):
            return []
        priority_rank = {"high": 0, "medium": 1, "low": 2}
        targets: List[Dict] = []
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            evidence_status = item.get("evidence_status") or "needs_verification"
            verification_keywords = item.get("verification_keywords") or []
            related_matches = item.get("related_matches") or []
            missing_keywords = item.get("missing_keywords") or []
            should_verify = (
                evidence_status in {"claimed_only", "indirect", "missing", "needs_verification"}
                or verification_keywords
                or related_matches
                or missing_keywords
            )
            if not should_verify:
                continue
            keywords = [
                str(value).strip()
                for value in [*verification_keywords, *related_matches, *missing_keywords]
                if str(value).strip()
            ]
            targets.append(
                {
                    "ability_id": item.get("ability_id"),
                    "ability_name": item.get("name") or item.get("ability_name") or "岗位关键能力",
                    "evidence_status": evidence_status,
                    "verification_priority": item.get("verification_priority") or "medium",
                    "priority_score": item.get("priority_score") or 0,
                    "reason": item.get("interview_probe_reason") or item.get("evidence_basis") or "",
                    "keywords": keywords[:8],
                }
            )
        return sorted(
            targets,
            key=lambda item: (
                priority_rank.get(str(item.get("verification_priority") or "medium"), 1),
                -float(item.get("priority_score") or 0),
            ),
        )[:8]

    @classmethod
    def _build_question_plan(cls, total_questions: int, difficulty: str) -> List[Dict]:
        normalized_difficulty = cls._normalize_difficulty(difficulty)
        profile = cls._difficulty_profile(normalized_difficulty)
        order = QUESTION_ORDERS.get(normalized_difficulty, QUESTION_ORDERS["medium"])
        plan = []
        for index, key in enumerate(order[:total_questions]):
            item = QUESTION_TEMPLATES[key].copy()
            item["index"] = index
            item["template_key"] = key
            item["difficulty_level"] = normalized_difficulty
            item["difficulty_guidance"] = profile["difficulty_guidance"]
            item["company_archetype"] = profile["company_archetype"]
            item["question_strategy_summary"] = profile["question_strategy_summary"]
            item["rubric_summary"] = profile["rubric_summary"]
            item["feedback_style"] = profile["feedback_style"]
            item["routing_difficulty"] = profile["routing_difficulty"]
            item["routing_top_k"] = profile["routing_top_k"]
            item["followup_depth"] = profile["followup_depth"]
            item["evidence_strictness"] = profile["evidence_strictness"]
            plan.append(item)
        return plan

    @classmethod
    def _route_question_plan(
        cls,
        question_plan: List[Dict],
        knowledge_base: Optional[Dict],
        parsed_resume: Dict,
        target_position: str,
        difficulty: str,
        matching_metrics: Optional[Dict] = None,
    ) -> List[Dict]:
        normalized_difficulty = cls._normalize_difficulty(difficulty)
        profile = cls._difficulty_profile(normalized_difficulty)
        verification_targets = cls._ability_verification_targets(matching_metrics)
        has_rag_signal = cls._has_rag_signal(
            target_position,
            parsed_resume.get("skills"),
            parsed_resume.get("projects"),
            parsed_resume.get("experience"),
            parsed_resume.get("work_experience"),
            parsed_resume.get("project_experience"),
        )

        def apply_rag_gate(item: Dict) -> Dict:
            effective_item = dict(item or {})
            if effective_item.get("template_key") != "rag_optimization" or has_rag_signal:
                return effective_item
            replacement = QUESTION_TEMPLATES["system_design_depth"].copy()
            replacement.update(
                {
                    key: value
                    for key, value in effective_item.items()
                    if key
                    in {
                        "index",
                        "difficulty_level",
                        "difficulty_guidance",
                        "company_archetype",
                        "question_strategy_summary",
                        "rubric_summary",
                        "feedback_style",
                        "routing_difficulty",
                        "routing_top_k",
                        "followup_depth",
                        "evidence_strictness",
                    }
                }
            )
            replacement["template_key"] = "system_design_depth"
            replacement["rag_gate_replaced"] = True
            return replacement

        def target_for(index: int) -> Optional[Dict]:
            if not verification_targets:
                return None
            return verification_targets[index % len(verification_targets)]

        def enrich_item(item: Dict, index: int, selected: Optional[List[Dict]] = None) -> Dict:
            verification_target = target_for(index)
            evaluation_focus = list(item.get("evaluation_focus") or [])
            if verification_target:
                ability_name = verification_target.get("ability_name") or "岗位关键能力"
                focus_text = f"验证{ability_name}掌握程度"
                if focus_text not in evaluation_focus:
                    evaluation_focus.append(focus_text)
            routing_difficulty = item.get("routing_difficulty") or profile["routing_difficulty"]
            routing_top_k = cls._safe_routing_top_k(
                item.get("routing_top_k"),
                profile["routing_top_k"],
            )
            return {
                **item,
                "evaluation_focus": evaluation_focus,
                "verification_target": verification_target,
                "question_target_gap": (verification_target or {}).get("reason") or item.get("question_target_gap"),
                "question_reason": (verification_target or {}).get("reason") or item.get("question_reason"),
                "selected_slices": selected or [],
                "difficulty_level": item.get("difficulty_level") or normalized_difficulty,
                "difficulty_guidance": item.get("difficulty_guidance") or profile["difficulty_guidance"],
                "company_archetype": item.get("company_archetype") or profile["company_archetype"],
                "question_strategy_summary": item.get("question_strategy_summary") or profile["question_strategy_summary"],
                "rubric_summary": item.get("rubric_summary") or profile["rubric_summary"],
                "feedback_style": item.get("feedback_style") or profile["feedback_style"],
                "routing_difficulty": routing_difficulty,
                "routing_top_k": routing_top_k,
                "followup_depth": item.get("followup_depth") or profile["followup_depth"],
                "evidence_strictness": item.get("evidence_strictness") or profile["evidence_strictness"],
                "rag_signal_present": has_rag_signal,
            }

        if not knowledge_base:
            return [
                enrich_item(apply_rag_gate(item), index)
                for index, item in enumerate(question_plan)
            ]

        slices = knowledge_base.get("slices") or []
        if not slices:
            return [
                enrich_item(apply_rag_gate(item), index)
                for index, item in enumerate(question_plan)
            ]

        routed = []
        top_k = 2 if len(question_plan) >= 7 else 3
        resume_text = cls._resume_route_text(parsed_resume)
        resume_skills = cls._route_values_to_texts(parsed_resume.get("skills"), 12)
        resume_projects = cls._route_values_to_texts(parsed_resume.get("projects"), 6)
        for index, item in enumerate(question_plan):
            effective_item = apply_rag_gate(item)
            verification_target = target_for(index)
            verification_text = ""
            weakness_terms: List[str] = []
            if verification_target:
                weakness_terms = [
                    str(value)
                    for value in [
                        verification_target.get("ability_name"),
                        *(verification_target.get("keywords") or []),
                    ]
                    if str(value or "").strip()
                ][:8]
                verification_text = "\n".join(
                    [
                        str(verification_target.get("ability_name") or ""),
                        str(verification_target.get("evidence_status") or ""),
                        str(verification_target.get("reason") or ""),
                        " ".join(verification_target.get("keywords") or []),
                    ]
                )
            query_text = "\n".join(
                [
                    target_position,
                    resume_text,
                    verification_text,
                    effective_item.get("intent") or "",
                    effective_item.get("difficulty_guidance") or "",
                    " ".join(effective_item.get("evaluation_focus") or []),
                ]
            )
            try:
                selected = position_knowledge_base_slice_service.rank_slices(
                    slices=slices,
                    query_text=query_text,
                    stage=effective_item.get("stage"),
                    role=effective_item.get("lead_role"),
                    scene=effective_item.get("category") or effective_item.get("stage"),
                    difficulty=effective_item.get("routing_difficulty") or normalized_difficulty,
                    skills=resume_skills[:8],
                    topics=[target_position, *(resume_projects[:2])],
                    weakness_terms=weakness_terms,
                    top_k=cls._safe_routing_top_k(
                        effective_item.get("routing_top_k"),
                        top_k,
                    ),
                )
                if not selected:
                    selected = position_knowledge_base_slice_service.rank_slices(
                        slices=slices,
                        query_text=query_text,
                        difficulty=effective_item.get("routing_difficulty") or normalized_difficulty,
                        skills=resume_skills[:6],
                        topics=[target_position],
                        weakness_terms=weakness_terms,
                        top_k=2,
                    )
            except Exception as exc:
                logger.warning("Knowledge slice routing failed for stage=%s: %s", effective_item.get("stage"), exc)
                knowledge_base["slices"] = []
                knowledge_base["slice_count"] = 0
                knowledge_base["routing_strategy"] = "full_text_fallback"
                selected = []
            routed.append(
                enrich_item(
                    effective_item,
                    index,
                    [cls._compact_slice(slice_item) for slice_item in selected],
                )
            )
        return routed

    @classmethod
    def _first_resume_label(cls, values: Any, keys: Sequence[str]) -> str:
        if not isinstance(values, list):
            values = [values] if values else []
        for item in values:
            if isinstance(item, dict):
                for key in keys:
                    value = str(item.get(key) or "").strip()
                    if value:
                        return value
            else:
                value = str(item or "").strip()
                if value:
                    return value
        return ""
