"""Question normalisation, deterministic fallbacks and follow-up routing."""

import json
import logging
from typing import Any, Dict, List, Optional, Sequence


from app.exceptions.http_exceptions import ValidationError
from app.services.client.position_knowledge_base_slice_service import (
    position_knowledge_base_slice_service,
)


logger = logging.getLogger(__name__)


class QuestionBuilderMixin:
    """Question normalisation, deterministic fallbacks and follow-up routing. Mixed into InterviewService; call siblings through ``cls``."""

    @classmethod
    def _safe_question_text_for_plan(
        cls,
        *,
        index: int,
        plan: Dict,
        position_label: str,
        evidence_hint: Optional[str] = None,
    ) -> tuple[str, str]:
        safe_position = position_label or "目标岗位"
        safe_evidence = evidence_hint or "简历中最相关的一段经历"
        stage = str((plan or {}).get("stage") or "").strip().lower()
        category = str((plan or {}).get("category") or "").strip().lower()
        difficulty = cls._normalize_difficulty((plan or {}).get("difficulty_level"))
        template_key = str((plan or {}).get("template_key") or "").strip()
        company_archetype = str((plan or {}).get("company_archetype") or "").strip()
        key = stage or category

        if index == 0 or key == "opening" or category == "self-intro":
            return (
                "self-intro",
                f"请先做一个简短自我介绍，说明你为什么匹配{safe_position}，并指出简历里最能支撑这个岗位的一段经历。",
            )
        if template_key == "basic_knowledge":
            return (
                "technical",
                f"按{company_archetype or '基础执行岗'}标准，请说明{safe_position}日常最常用的基础知识或框架能力，并结合一个你实际用过的例子说明。",
            )
        if template_key == "system_design_depth":
            return (
                "system-design",
                f"如果把你做过的“{safe_evidence}”扩展到更高并发或更多用户场景，你会如何设计接口、数据存储、缓存/队列和故障兜底？请说明关键取舍。",
            )
        if template_key == "rag_optimization":
            return (
                "system-design",
                "如果这个岗位中的 RAG/知识库能力要上线到真实业务，你会如何优化召回、切片、重排、答案可信度和评估监控？请结合项目或岗位场景说明。",
            )
        if index == 1 or key == "project" or "project" in category:
            if difficulty == "hard":
                return (
                    "project",
                    f"请围绕“{safe_evidence}”做一次项目深挖：你负责的边界是什么，最难的技术/业务取舍是什么，如果流量或数据规模扩大 10 倍会怎么改？",
                )
            return (
                "project",
                f"请围绕“{safe_evidence}”展开说明：当时的场景是什么，你具体做了什么，最后形成了什么结果？",
            )
        if key == "gap":
            return (
                "gap",
                f"结合{safe_position}的要求，你认为自己当前最需要补强的能力是什么？接下来会如何学习和验证？",
            )
        if key == "technical" or "technical" in category:
            if difficulty == "easy":
                return (
                    "technical",
                    f"请说明{safe_position}常用的一项基础技术你是怎么理解和使用的，并结合一个项目例子说明遇到问题时如何排查。",
                )
            if difficulty == "hard":
                return (
                    "technical",
                    "请结合一个具体项目说明你如何处理性能、并发、稳定性或故障恢复问题，重点说明约束、方案取舍和验证结果。",
                )
            return (
                "technical",
                "请结合一个具体项目说明你如何拆解技术问题、选择方案并验证结果，重点说明你自己的判断依据。",
            )
        if key == "scenario" or "scenario" in category:
            if difficulty == "hard":
                return (
                    "scenario",
                    f"假设你负责的{safe_position}相关系统在高峰期出现超时、数据不一致或成本上升，你会如何定位、降级、恢复并复盘？",
                )
            return (
                "scenario",
                f"假设你在{safe_position}工作中遇到需求变化或资源受限，请结合一个具体经历说明你会如何做取舍。",
            )
        if key == "behavior" or "behavior" in category:
            return (
                "behavior",
                "请举一个你与他人协作或独立推进任务的例子，说明你如何沟通、推进和复盘。",
            )
        if key == "closing":
            return (
                "closing",
                f"如果入职{safe_position}，你前三个月会如何补齐短板并证明自己能胜任？",
            )
        return (
            "followup",
            f"请补充一个与{safe_position}相关的具体例子，说明你的行动、判断依据和复盘改进。",
        )

    @classmethod
    def _build_deterministic_question_fallback(
        cls,
        *,
        question_plan: Sequence[Dict],
        parsed_resume: Dict,
        target_position: str,
        total_questions: int,
        fallback_reason: str = "question_generation_failed",
    ) -> List[Dict]:
        count = max(len(question_plan), int(total_questions or 0), 3)
        project_label = cls._first_resume_label(
            parsed_resume.get("projects") or parsed_resume.get("project_experience"),
            ("title", "name", "project_name", "project", "description"),
        )
        experience_label = cls._first_resume_label(
            parsed_resume.get("experience") or parsed_resume.get("work_experience"),
            ("company", "role", "position", "title", "description"),
        )
        skill_label = cls._first_resume_label(
            parsed_resume.get("skills"),
            ("skill", "name", "label", "description"),
        )
        evidence_hint = project_label or experience_label or skill_label or "简历中最相关的一段经历"
        position_label = target_position or "目标岗位"
        fallback_profile = cls._public_difficulty_profile(
            (question_plan[0] or {}).get("difficulty_level") if question_plan else None
        )

        templates = [
            (
                "self-intro",
                f"请先做一个简短自我介绍，说明你为什么匹配{position_label}，并指出简历里最能支撑这个岗位的一段经历。",
            ),
            (
                "project",
                f"请围绕“{evidence_hint}”展开说明：当时的场景是什么，你具体做了什么，最后形成了什么结果？",
            ),
            (
                "gap",
                f"结合{position_label}的要求，你认为自己当前最需要补强的能力是什么？接下来会如何学习和验证？",
            ),
        ]

        templates = []
        while len(templates) < count:
            extra_index = len(templates)
            extra_plan = dict(question_plan[extra_index]) if extra_index < len(question_plan) else {}
            templates.append(
                cls._safe_question_text_for_plan(
                    index=extra_index,
                    plan=extra_plan,
                    position_label=position_label,
                    evidence_hint=evidence_hint,
                )
            )

        questions: List[Dict] = []
        for index in range(count):
            plan = dict(question_plan[index]) if index < len(question_plan) else {}
            if index < len(templates):
                category, text = templates[index]
            else:
                intent = str(plan.get("intent") or plan.get("category") or "岗位能力验证").strip()
                category = str(plan.get("category") or "followup")
                text = (
                    f"围绕{position_label}的“{intent}”，请补充一个具体例子，说明你的行动、判断依据和复盘改进。"
                )
            questions.append(
                {
                    "index": index,
                    "question": text,
                    "category": category,
                    "stage": plan.get("stage"),
                    "lead_role": plan.get("lead_role"),
                    "support_roles": plan.get("support_roles") or [],
                    "intent": plan.get("intent") or category,
                    "evaluation_focus": plan.get("evaluation_focus") or [],
                    "difficulty_level": plan.get("difficulty_level"),
                    "difficulty_guidance": plan.get("difficulty_guidance"),
                    "company_archetype": plan.get("company_archetype"),
                    "question_strategy_summary": plan.get("question_strategy_summary"),
                    "rubric_summary": plan.get("rubric_summary"),
                    "routing_difficulty": plan.get("routing_difficulty"),
                    "routing_top_k": plan.get("routing_top_k"),
                    "followup_depth": plan.get("followup_depth"),
                    "evidence_strictness": plan.get("evidence_strictness"),
                    "panel_context": {
                        "metadata": {
                            "fallback_generated": True,
                            "fallback_reason": fallback_reason,
                            "difficulty_profile": fallback_profile,
                        }
                    },
                }
            )
        return questions

    @classmethod
    def _is_question_generation_validation_error(cls, exc: ValidationError) -> bool:
        detail = str(getattr(exc, "detail", "") or getattr(exc, "message", "") or "")
        return "题目生成" in detail or "Question payload" in detail

    @classmethod
    def _normalize_questions(
        cls,
        raw_questions: List[Dict],
        question_plan: List[Dict],
        interview_mode: str,
    ) -> List[Dict]:
        if len(raw_questions) < len(question_plan):
            raise ValidationError(message="AI 题目生成数量不足，请稍后重试")

        normalized = []
        for index, plan in enumerate(question_plan):
            raw = raw_questions[index] or {}
            if isinstance(raw, str):
                raw = {"question": raw}
            question_text = (raw.get("question") or "").strip()
            if not question_text:
                raise ValidationError(message="AI 题目生成失败，请稍后重试")

            support_roles = raw.get("support_roles") or plan.get("support_roles") or []
            if isinstance(support_roles, str):
                support_roles = [support_roles]

            evaluation_focus = raw.get("evaluation_focus") or plan.get("evaluation_focus") or []
            if isinstance(evaluation_focus, str):
                evaluation_focus = [evaluation_focus]

            selected_slices = plan.get("selected_slices") or []
            requested_ids = raw.get("used_slice_ids") or raw.get("selected_slice_ids") or []
            if requested_ids:
                matched = [
                    item for item in selected_slices if item.get("slice_id") in set(requested_ids)
                ]
                if matched:
                    selected_slices = matched
            panel_context = dict(raw.get("panel_context") or {})
            metadata = dict(panel_context.get("metadata") or {})
            sanitized_category = None
            if selected_slices:
                metadata["grounding_confidence_summary"] = cls._grounding_confidence_summary(
                    selected_slices
                )
                if requested_ids:
                    metadata["retrieved_slice_ids"] = requested_ids
                panel_context["metadata"] = metadata
            if cls._question_has_internal_prompt_leak(question_text):
                sanitized_category, fallback_question = cls._safe_question_text_for_plan(
                    index=index,
                    plan=plan,
                    position_label="目标岗位",
                )
                question_text = fallback_question
                metadata["question_sanitized_reason"] = "internal_prompt_leak"
                metadata["original_question_redacted"] = True
                panel_context["metadata"] = metadata

            raw_followups = raw.get("selected_followups") or []
            if isinstance(raw_followups, str):
                raw_followups = [raw_followups]
            selected_followups = []
            for item in raw_followups:
                followup = str(item or "").strip()
                if not followup:
                    continue
                if cls._question_has_internal_prompt_leak(followup):
                    metadata["question_sanitized_reason"] = "internal_prompt_leak"
                    metadata["original_question_redacted"] = True
                    metadata["selected_followups_redacted"] = True
                    panel_context["metadata"] = metadata
                    continue
                selected_followups.append(followup)

            question_target_gap = raw.get("question_target_gap") or plan.get("question_target_gap")
            if cls._question_has_internal_prompt_leak(question_target_gap):
                question_target_gap = None
                metadata["question_sanitized_reason"] = "internal_prompt_leak"
                metadata["question_target_gap_redacted"] = True
                panel_context["metadata"] = metadata

            question_reason = raw.get("question_reason") or plan.get("question_reason")
            if cls._question_has_internal_prompt_leak(question_reason):
                question_reason = None
                metadata["question_sanitized_reason"] = "internal_prompt_leak"
                metadata["question_reason_redacted"] = True
                panel_context["metadata"] = metadata

            question_item = {
                "index": index,
                "question": question_text,
                "category": raw.get("category") or plan.get("category") or sanitized_category,
                "stage": raw.get("stage") or plan.get("stage"),
                "lead_role": raw.get("lead_role") or plan.get("lead_role"),
                "support_roles": support_roles,
                "intent": raw.get("intent") or plan.get("intent"),
                "evaluation_focus": evaluation_focus,
                "difficulty_level": raw.get("difficulty_level") or plan.get("difficulty_level"),
                "difficulty_guidance": raw.get("difficulty_guidance") or plan.get("difficulty_guidance"),
                "company_archetype": raw.get("company_archetype") or plan.get("company_archetype"),
                "question_strategy_summary": raw.get("question_strategy_summary") or plan.get("question_strategy_summary"),
                "rubric_summary": raw.get("rubric_summary") or plan.get("rubric_summary"),
                "feedback_style": raw.get("feedback_style") or plan.get("feedback_style"),
                "routing_difficulty": raw.get("routing_difficulty") or plan.get("routing_difficulty"),
                "routing_top_k": raw.get("routing_top_k") or plan.get("routing_top_k"),
                "followup_depth": raw.get("followup_depth") or plan.get("followup_depth"),
                "evidence_strictness": raw.get("evidence_strictness") or plan.get("evidence_strictness"),
                "rag_signal_present": raw.get("rag_signal_present") if raw.get("rag_signal_present") is not None else plan.get("rag_signal_present"),
                "selected_slices": selected_slices,
                "used_slice_ids": requested_ids or [],
                "evidence_trace": cls._build_evidence_trace(
                    selected_slices,
                    used_slice_ids=requested_ids or [],
                ),
                "evidence_summary": cls._build_evidence_summary(
                    selected_slices,
                    used_slice_ids=requested_ids or [],
                ),
                "blueprint_track": raw.get("blueprint_track") or plan.get("blueprint_track"),
                "blueprint_requirement_status": raw.get("blueprint_requirement_status")
                or plan.get("blueprint_requirement_status"),
                "blueprint_evidence_ids": raw.get("blueprint_evidence_ids")
                or plan.get("blueprint_evidence_ids")
                or [],
                "blueprint_evidence_summary": raw.get("blueprint_evidence_summary")
                or plan.get("blueprint_evidence_summary")
                or [],
                "blueprint_role_calibration_ids": raw.get("blueprint_role_calibration_ids")
                or plan.get("blueprint_role_calibration_ids")
                or [],
                "blueprint_role_calibration_summary": raw.get("blueprint_role_calibration_summary")
                or plan.get("blueprint_role_calibration_summary")
                or [],
                "blueprint_high_risk_claims": raw.get("blueprint_high_risk_claims")
                or plan.get("blueprint_high_risk_claims")
                or [],
                "selected_followups": selected_followups,
                "difficulty_hint": raw.get("difficulty_hint"),
                "panel_context": panel_context,
                "panel_reasoning_summary": raw.get("panel_reasoning_summary"),
                "verification_target": raw.get("verification_target") or plan.get("verification_target"),
                "question_target_gap": question_target_gap,
                "question_target_evidence": raw.get("question_target_evidence") or [],
                "question_target_evidence_ids": raw.get("question_target_evidence_ids") or [],
                "question_reason": question_reason,
                "interview_mode": interview_mode,
                "answer": None,
                "score": None,
                "feedback": None,
                "evaluation": None,
            }
            question_item.update(cls._derive_question_target_fields(question_item))
            question_item = cls._sanitize_question_public_fields(question_item)
            normalized.append(question_item)
        return normalized

    @classmethod
    def _serialize_questions(cls, questions: Any) -> List[Dict]:
        if not questions:
            return []
        parsed = questions
        if isinstance(parsed, str):
            try:
                parsed = json.loads(parsed)
            except json.JSONDecodeError:
                logger.warning("Interview questions_data is not valid JSON text")
                return []
        if isinstance(parsed, dict):
            for key in ("questions", "items", "data"):
                value = parsed.get(key)
                if isinstance(value, list):
                    parsed = value
                    break
            else:
                parsed = [parsed]
        if not isinstance(parsed, list):
            logger.warning("Interview questions_data is not a list: %s", type(parsed).__name__)
            return []
        cleaned = [item for item in parsed if isinstance(item, dict)]
        return json.loads(json.dumps(cleaned, ensure_ascii=False, default=cls._json_safe))

    @classmethod
    def _build_question_scores(cls, questions: List[Dict]) -> List[Dict]:
        items = []
        for idx, question in enumerate(questions):
            safe_question = cls._sanitize_question_public_fields(question)
            evaluation = safe_question.get("evaluation") if isinstance(safe_question.get("evaluation"), dict) else {}
            redo_history = safe_question.get("redo_history") if isinstance(safe_question.get("redo_history"), list) else []
            items.append(
                {
                    "question_index": int(safe_question.get("index")) if safe_question.get("index") is not None else idx,
                    "question": safe_question.get("question"),
                    "answer": safe_question.get("answer") or "",
                    "score": float(safe_question.get("score") or 0),
                    "feedback": safe_question.get("feedback") or "",
                    "category": safe_question.get("category"),
                    "lead_role": safe_question.get("lead_role"),
                    "difficulty_level": safe_question.get("difficulty_level"),
                    "difficulty_guidance": safe_question.get("difficulty_guidance"),
                    "rubric_summary": safe_question.get("rubric_summary"),
                    "rubric_checklist": evaluation.get("rubric_checklist") or [],
                    "covered_points": evaluation.get("covered_points") or [],
                    "missed_points": evaluation.get("missed_points") or [],
                    "actionable_tip": evaluation.get("actionable_tip") or "",
                    "redo_count": len(redo_history),
                    "previous_score": redo_history[-1].get("previous_score") if redo_history else None,
                }
            )
        return items

    @classmethod
    def _build_qa_data(cls, questions: List[Dict]) -> List[Dict]:
        qa_data = []
        for question in questions:
            qa_data.append(
                {
                    "question": question.get("question"),
                    "answer": question.get("answer") or "未回答",
                    "score": float(question.get("score") or 0),
                    "feedback": question.get("feedback") or "",
                    "category": question.get("category"),
                    "stage": question.get("stage"),
                    "lead_role": question.get("lead_role"),
                    "support_roles": question.get("support_roles") or [],
                    "intent": question.get("intent"),
                    "difficulty_level": question.get("difficulty_level"),
                    "company_archetype": question.get("company_archetype"),
                    "question_strategy_summary": question.get("question_strategy_summary"),
                    "rubric_summary": question.get("rubric_summary"),
                    "evaluation_focus": question.get("evaluation_focus") or [],
                    "selected_slices": question.get("selected_slices") or [],
                    "used_slice_ids": question.get("used_slice_ids") or [],
                    "evidence_trace": question.get("evidence_trace") or [],
                    "evidence_summary": question.get("evidence_summary") or [],
                    "question_target_gap": question.get("question_target_gap"),
                    "verification_target": question.get("verification_target"),
                    "question_target_evidence": question.get("question_target_evidence") or [],
                    "question_target_evidence_ids": question.get("question_target_evidence_ids") or [],
                    "question_reason": question.get("question_reason"),
                    "blueprint_track": question.get("blueprint_track"),
                    "blueprint_requirement_status": question.get("blueprint_requirement_status"),
                    "blueprint_evidence_ids": question.get("blueprint_evidence_ids") or [],
                    "blueprint_evidence_summary": question.get("blueprint_evidence_summary") or [],
                    "blueprint_high_risk_claims": question.get("blueprint_high_risk_claims") or [],
                    "selected_followups": question.get("selected_followups") or [],
                    "panel_context": question.get("panel_context") or {},
                    "evaluation": question.get("evaluation") or {},
                }
            )
        return qa_data

    @classmethod
    def _unique_strings(cls, values: Sequence[Any], limit: int = 8) -> List[str]:
        ordered: List[str] = []
        for value in values or []:
            if value is None:
                continue
            text = str(value).strip()
            if text and text not in ordered:
                ordered.append(text)
            if len(ordered) >= limit:
                break
        return ordered

    @classmethod
    def _question_slice_ids(cls, question_meta: Optional[Dict]) -> List[int]:
        ordered: List[int] = []
        for item in (question_meta or {}).get("selected_slices") or []:
            try:
                slice_id = int(item.get("slice_id"))
            except (TypeError, ValueError):
                continue
            if slice_id not in ordered:
                ordered.append(slice_id)
        for value in (question_meta or {}).get("used_slice_ids") or []:
            try:
                slice_id = int(value)
            except (TypeError, ValueError):
                continue
            if slice_id not in ordered:
                ordered.append(slice_id)
        return ordered

    @classmethod
    def _extract_weakness_terms(
        cls,
        current_question_meta: Dict,
        evaluation: Optional[Dict],
    ) -> List[str]:
        terms: List[str] = []
        if current_question_meta.get("evaluation_focus"):
            terms.extend(current_question_meta.get("evaluation_focus") or [])
        if current_question_meta.get("selected_followups"):
            terms.extend(current_question_meta.get("selected_followups") or [])
        if evaluation:
            terms.extend(evaluation.get("gaps") or [])
            terms.extend(evaluation.get("unresolved_gaps") or [])
            if evaluation.get("next_focus"):
                terms.append(evaluation.get("next_focus"))
            next_best_followup = evaluation.get("next_best_followup") or {}
            if isinstance(next_best_followup, dict):
                if next_best_followup.get("target_gap"):
                    terms.append(next_best_followup.get("target_gap"))
                terms.extend(next_best_followup.get("target_evidence") or [])
            for item in evaluation.get("panel_views") or []:
                if isinstance(item, dict) and item.get("summary"):
                    terms.append(item.get("summary"))
        return cls._unique_strings(terms, limit=10)

    @classmethod
    def _extract_followup_candidates(
        cls,
        current_question_meta: Dict,
        evaluation: Optional[Dict],
    ) -> List[str]:
        ordered: List[str] = []

        def add_many(values):
            for value in values or []:
                if value is None:
                    continue
                text = str(value).strip()
                if text and text not in ordered:
                    ordered.append(text)

        moderator_evaluation = (evaluation or {}).get("moderator") or {}
        next_best_followup = (
            (evaluation or {}).get("next_best_followup")
            or moderator_evaluation.get("next_best_followup")
            or {}
        )
        if isinstance(next_best_followup, dict):
            add_many([next_best_followup.get("question")])
        add_many(moderator_evaluation.get("selected_followups") or [])
        add_many((evaluation or {}).get("selected_followups") or [])
        for item in (evaluation or {}).get("panel") or []:
            if isinstance(item, dict):
                add_many(item.get("followup_candidates") or [])
        add_many(current_question_meta.get("selected_followups") or [])
        return ordered[:5]

    @classmethod
    def _apply_followup_to_next_question(
        cls,
        current_question_meta: Dict,
        next_question_meta: Dict,
        evaluation: Optional[Dict],
    ) -> Dict:
        moderator_evaluation = (evaluation or {}).get("moderator") or {}
        next_best_followup = (
            (evaluation or {}).get("next_best_followup")
            or moderator_evaluation.get("next_best_followup")
            or {}
        )
        followups = cls._extract_followup_candidates(current_question_meta, evaluation)
        if not followups:
            return next_question_meta

        followups_sanitized = False
        safe_followups = []
        for item in followups:
            followup = str(item or "").strip()
            if not followup:
                continue
            if cls._question_has_internal_prompt_leak(followup):
                followups_sanitized = True
                continue
            safe_followups.append(followup)

        fallback_category = None
        if not safe_followups:
            try:
                fallback_index = int(
                    next_question_meta.get("index")
                    if next_question_meta.get("index") is not None
                    else (current_question_meta.get("index") or 0) + 1
                )
            except (TypeError, ValueError):
                fallback_index = 0
            fallback_category, fallback_question = cls._safe_question_text_for_plan(
                index=fallback_index,
                plan=next_question_meta,
                position_label="目标岗位",
            )
            safe_followups = [fallback_question]
            followups_sanitized = True

        next_meta = dict(next_question_meta)
        next_meta["question"] = safe_followups[0]
        next_meta["stage"] = current_question_meta.get("stage") or next_meta.get("stage")
        next_meta["category"] = (
            current_question_meta.get("category") or next_meta.get("category") or fallback_category
        )
        next_meta["lead_role"] = current_question_meta.get("lead_role") or next_meta.get("lead_role")
        next_meta["support_roles"] = (
            current_question_meta.get("support_roles") or next_meta.get("support_roles") or []
        )
        next_meta["intent"] = (
            (evaluation or {}).get("next_focus")
            or current_question_meta.get("intent")
            or next_meta.get("intent")
        )
        next_meta["evaluation_focus"] = (
            (evaluation or {}).get("gaps")
            or current_question_meta.get("evaluation_focus")
            or next_meta.get("evaluation_focus")
            or []
        )
        next_meta["selected_followups"] = safe_followups[1:]
        next_meta["followup_source_question_index"] = current_question_meta.get("index")
        next_meta["is_dynamic_followup"] = True
        next_meta["blueprint_track"] = (
            current_question_meta.get("blueprint_track") or next_meta.get("blueprint_track")
        )
        next_meta["blueprint_requirement_status"] = (
            current_question_meta.get("blueprint_requirement_status")
            or next_meta.get("blueprint_requirement_status")
        )
        next_meta["blueprint_evidence_ids"] = (
            current_question_meta.get("blueprint_evidence_ids")
            or next_meta.get("blueprint_evidence_ids")
            or []
        )
        next_meta["blueprint_evidence_summary"] = cls._unique_strings(
            [
                *(current_question_meta.get("blueprint_evidence_summary") or []),
                *(next_meta.get("blueprint_evidence_summary") or []),
            ],
            limit=4,
        )
        next_meta["blueprint_high_risk_claims"] = cls._unique_strings(
            [
                *(current_question_meta.get("blueprint_high_risk_claims") or []),
                *(next_meta.get("blueprint_high_risk_claims") or []),
            ],
            limit=4,
        )
        if isinstance(next_best_followup, dict):
            allowed_evidence_ids = set(
                cls._question_target_evidence_ids(current_question_meta)
                + cls._question_target_evidence_ids(next_meta)
            )
            raw_followup_evidence_ids = []
            for value in next_best_followup.get("evidence_source_ids") or []:
                try:
                    evidence_id = int(value)
                except (TypeError, ValueError):
                    continue
                if evidence_id in allowed_evidence_ids:
                    raw_followup_evidence_ids.append(evidence_id)
            next_meta["question_target_gap"] = (
                str(next_best_followup.get("target_gap") or "").strip()
                or current_question_meta.get("question_target_gap")
                or next_meta.get("question_target_gap")
            )
            next_meta["question_target_evidence"] = cls._unique_strings(
                [
                    *(next_best_followup.get("target_evidence") or []),
                    *(current_question_meta.get("question_target_evidence") or []),
                ],
                limit=4,
            )
            next_meta["question_target_evidence_ids"] = cls._question_target_evidence_ids(
                {
                    **next_meta,
                    "question_target_evidence_ids": [
                        *raw_followup_evidence_ids,
                        *(current_question_meta.get("question_target_evidence_ids") or []),
                    ],
                }
            )
            next_meta["question_reason"] = (
                str(next_best_followup.get("reason") or "").strip()
                or current_question_meta.get("question_reason")
                or next_meta.get("question_reason")
            )

        panel_context = dict(current_question_meta.get("panel_context") or {})
        metadata = dict(panel_context.get("metadata") or {})
        if cls._question_has_internal_prompt_leak(next_meta.get("question_target_gap")):
            next_meta["question_target_gap"] = None
            metadata["question_sanitized_reason"] = "internal_prompt_leak"
            metadata["question_target_gap_redacted"] = True
        if cls._question_has_internal_prompt_leak(next_meta.get("question_reason")):
            next_meta["question_reason"] = None
            metadata["question_sanitized_reason"] = "internal_prompt_leak"
            metadata["question_reason_redacted"] = True
        if followups_sanitized:
            metadata["question_sanitized_reason"] = "internal_prompt_leak"
            metadata["original_question_redacted"] = True
            metadata["selected_followups_redacted"] = True
        if metadata:
            panel_context["metadata"] = metadata

        moderator = dict(panel_context.get("moderator") or {})
        moderator["selected_question"] = safe_followups[0]
        moderator["selected_followups"] = safe_followups[1:]
        if isinstance(next_best_followup, dict) and next_best_followup:
            safe_next_best_followup = dict(next_best_followup)
            if cls._question_has_internal_prompt_leak(
                safe_next_best_followup.get("question")
            ):
                safe_next_best_followup["question"] = safe_followups[0]
                metadata["question_sanitized_reason"] = "internal_prompt_leak"
                metadata["original_question_redacted"] = True
                panel_context["metadata"] = metadata
            moderator["next_best_followup"] = safe_next_best_followup
        if (evaluation or {}).get("moderator", {}).get("reasoning_summary"):
            moderator["reasoning_summary"] = evaluation["moderator"]["reasoning_summary"]
        if (evaluation or {}).get("moderator", {}).get("difficulty_hint"):
            moderator["difficulty_hint"] = evaluation["moderator"]["difficulty_hint"]
        if moderator:
            panel_context["moderator"] = moderator
            next_meta["panel_context"] = panel_context

        next_meta.update(cls._derive_question_target_fields(next_meta))
        next_meta = cls._sanitize_question_public_fields(next_meta)
        return next_meta

    @classmethod
    def _reroute_question_slices(
        cls,
        question_meta: Dict,
        knowledge_base: Optional[Dict],
        parsed_resume: Dict,
        target_position: str,
        difficulty: str,
        context_terms: Optional[Sequence[str]] = None,
    ) -> Dict:
        if not knowledge_base or not (knowledge_base.get("slices") or []):
            return question_meta

        resume_text = cls._resume_route_text(parsed_resume)
        resume_skills = cls._route_values_to_texts(parsed_resume.get("skills"), 12)
        resume_projects = cls._route_values_to_texts(parsed_resume.get("projects"), 6)
        routing_difficulty = (
            question_meta.get("routing_difficulty")
            or cls._difficulty_profile(difficulty)["routing_difficulty"]
        )
        try:
            routing_top_k = int(question_meta.get("routing_top_k") or 2)
        except (TypeError, ValueError):
            routing_top_k = 2
        query_parts = [
            target_position,
            resume_text,
            question_meta.get("question") or "",
            question_meta.get("intent") or "",
            question_meta.get("difficulty_guidance") or "",
            " ".join(question_meta.get("evaluation_focus") or []),
            " ".join(context_terms or []),
        ]
        try:
            selected = position_knowledge_base_slice_service.rank_slices(
                slices=knowledge_base.get("slices") or [],
                query_text="\n".join(part for part in query_parts if part),
                stage=question_meta.get("stage"),
                role=question_meta.get("lead_role"),
                scene=question_meta.get("category") or question_meta.get("stage"),
                difficulty=routing_difficulty,
                skills=resume_skills[:8],
                topics=[target_position, *(resume_projects[:2])],
                weakness_terms=context_terms or [],
                top_k=max(2, min(routing_top_k, 4)),
            )
        except Exception as exc:
            logger.warning("Question slice reroute failed for question index=%s: %s", question_meta.get("index"), exc)
            return question_meta

        if not selected:
            return question_meta

        next_meta = dict(question_meta)
        next_meta["selected_slices"] = [
            cls._compact_slice(slice_item) for slice_item in selected
        ]
        next_meta["used_slice_ids"] = [
            item.get("slice_id") for item in next_meta["selected_slices"] if item.get("slice_id")
        ]
        next_meta["evidence_trace"] = cls._build_evidence_trace(
            next_meta["selected_slices"],
            used_slice_ids=next_meta["used_slice_ids"],
        )
        next_meta["evidence_summary"] = cls._build_evidence_summary(
            next_meta["selected_slices"],
            used_slice_ids=next_meta["used_slice_ids"],
        )
        panel_context = dict(next_meta.get("panel_context") or {})
        metadata = dict(panel_context.get("metadata") or {})
        metadata["retrieved_slice_ids"] = next_meta["used_slice_ids"]
        metadata["grounding_confidence_summary"] = cls._grounding_confidence_summary(
            next_meta["selected_slices"]
        )
        if metadata:
            panel_context["metadata"] = metadata
            next_meta["panel_context"] = panel_context
        next_meta.update(cls._derive_question_target_fields(next_meta))
        return cls._sanitize_question_public_fields(next_meta)
