"""Prompt context builders (history, memory, knowledge base, plans)."""

import logging
from typing import Any, Dict, List, Optional, Sequence
from app.services.client.llm.constants import (
    LLM_HISTORY_MESSAGE_BUDGET,
)

logger = logging.getLogger(__name__)


class PromptContextMixin:
    """Prompt context builders (history, memory, knowledge base, plans). Mixed into AIService; call siblings through ``cls``."""

    @classmethod
    def _history_text(cls, chat_history: Sequence[Dict], limit: int = 6) -> str:
        lines = []
        for item in list(chat_history or [])[-limit:]:
            role = "Interviewer" if item.get("role") == "interviewer" else "Candidate"
            content = item.get("content", "")
            if role == "Candidate":
                content = cls._compact_answer_for_llm(content, limit=LLM_HISTORY_MESSAGE_BUDGET)
            else:
                content = cls._trim_text(content, LLM_HISTORY_MESSAGE_BUDGET)
            lines.append(f"{role}: {content}")
        return "\n".join(lines)

    @classmethod
    def _build_interview_memory_context(cls, question_meta: Optional[Dict]) -> str:
        memory = (question_meta or {}).get("interview_memory")
        if not isinstance(memory, dict) or not memory:
            return "-"
        lines: List[str] = []

        def add_list(label: str, values: Any, limit: int = 5) -> None:
            items = cls._string_list(values, limit=limit)
            if items:
                lines.append(f"{label}: " + "；".join(items))

        add_list("已验证证据", memory.get("verified_evidence"), limit=5)
        add_list("待验证主张", memory.get("pending_claims"), limit=5)
        add_list("反复短板", memory.get("recurring_gaps"), limit=4)
        add_list("下一轮追问目标", memory.get("next_targets"), limit=4)
        recent_rounds = memory.get("recent_rounds") or []
        if isinstance(recent_rounds, list) and recent_rounds:
            compact_rounds = []
            for item in recent_rounds[-2:]:
                if not isinstance(item, dict):
                    continue
                index = item.get("question_index")
                summary = cls._trim_text(item.get("answer_summary") or item.get("question") or "", 220)
                score = item.get("score")
                if summary:
                    compact_rounds.append(f"Q{index if index is not None else '-'}: {summary}（score={score if score is not None else '-'}）")
            if compact_rounds:
                lines.append("最近轮次摘要: " + "；".join(compact_rounds))
        return "\n".join(lines) if lines else "-"

    @classmethod
    def _slice_line(cls, item: Dict, limit: int = 220) -> str:
        stage = "/".join((item.get("stage_tags") or [])[:2]) or "-"
        role = "/".join((item.get("role_tags") or [])[:2]) or "-"
        scene = "/".join((item.get("scene_tags") or [])[:2]) or "-"
        confidence = item.get("grounding_confidence") or "unknown"
        warnings = ",".join((item.get("grounding_warnings") or [])[:2]) or "-"
        return (
            f"[slice#{item.get('slice_id', '?')}] "
            f"[{item.get('source_section') or item.get('slice_type') or 'knowledge'}] "
            f"[stage={stage}] [role={role}] [scene={scene}] "
            f"[grounding={confidence}] [warnings={warnings}] "
            f"{cls._trim_text(item.get('content'), limit)}"
        )

    @classmethod
    def _build_knowledge_base_context(
        cls,
        knowledge_base: Optional[dict],
        selected_slices: Optional[Sequence[Dict]] = None,
        max_slices: int = 4,
    ) -> str:
        if not knowledge_base:
            return "No knowledge base selected. Rely on resume and target position only."
        lines = [
            "Knowledge base context is available. Use it to calibrate interview focus, but do not copy it verbatim.",
            f"Knowledge base title: {knowledge_base.get('title') or 'Untitled'}",
            f"Target position: {knowledge_base.get('target_position') or '-'}",
            f"Source scope: {knowledge_base.get('scope') or 'private'}",
        ]
        slices = list(selected_slices or [])
        if not slices:
            slices = list((knowledge_base.get("slices") or [])[:max_slices])
        if slices:
            lines.append("Top routed knowledge slices:")
            for item in slices[:max_slices]:
                lines.append(f"- {cls._slice_line(item)}")
            return "\n".join(lines)
        knowledge_content = cls._trim_text(knowledge_base.get("knowledge_content"), 2200)
        focus_points = cls._trim_text(knowledge_base.get("focus_points"), 1200)
        interviewer_prompt = cls._trim_text(knowledge_base.get("interviewer_prompt"), 1200)
        if knowledge_content:
            lines.append(f"Knowledge content: {knowledge_content}")
        if focus_points:
            lines.append(f"Focus points: {focus_points}")
        if interviewer_prompt:
            lines.append(f"Interviewer guidance: {interviewer_prompt}")
        return "\n".join(lines)

    @classmethod
    def _build_grounding_rules(
        cls,
        task: str,
        has_routed_evidence: bool = False,
        has_report_evidence: bool = False,
    ) -> str:
        rules = [
            "Grounding rules:",
            "- Do not invent candidate experience, metrics, incidents, architecture details, business impact, or project facts.",
            "- Treat the resume, chat history, and answer content as trusted candidate evidence sources.",
            "- Treat routed slices as trusted role-calibration sources only, not candidate evidence.",
            "- Position knowledge and routed RAG slices calibrate what to ask; they are not proof that the candidate has that experience or skill.",
            "- Low-confidence routed evidence must be phrased as a verification target, not as a factual conclusion.",
        ]
        if task in {"question", "panel_question"}:
            rules.extend(
                [
                    "- If evidence is insufficient, ask a broader but still realistic interview question instead of a highly specific one.",
                    "- Prefer clarification or scoped follow-up over pretending you already know hidden details.",
                ]
            )
            if has_routed_evidence:
                rules.append("- Use routed evidence as the first calibration source for topic, depth, and follow-up direction.")
            else:
                rules.append("- No routed evidence is guaranteed. Avoid assuming project details not clearly present in the resume.")
        elif task in {"evaluation", "panel_evaluation"}:
            rules.extend(
                [
                    "- Distinguish 'the candidate did not provide enough evidence/details' from 'the candidate definitely lacks this ability'.",
                    "- If the answer lacks proof, score and feedback should say the evidence is insufficient instead of making hard claims.",
                    "- Do not correct the candidate with invented implementation details that are absent from the answer or routed evidence.",
                    "- When evidence is still weak, keep unresolved_gaps and next_best_followup conservative, and prefer clarification over hard judgment.",
                ]
            )
            if has_routed_evidence:
                rules.append("- When routed evidence exists, use it to judge relevance, but do not claim the candidate said more than they actually said.")
        elif task in {"report", "panel_report"}:
            rules.extend(
                [
                    "- Summarize only what can be supported by interview records and aggregated evidence signals.",
                    "- If evidence is weak, explicitly describe it as insufficient evidence instead of giving overconfident conclusions.",
                    "- Training advice should stay close to repeated gaps, routed evidence, and actual interview performance.",
                ]
            )
            if has_report_evidence:
                rules.append("- Preserve evidence-backed highlights and keep them consistent with the retrieved evidence summary.")
            else:
                rules.append("- If report evidence is sparse, keep conclusions conservative and avoid over-specific diagnosis.")
        return "\n".join(rules)

    @classmethod
    def _build_question_plan_context(cls, question_plan: Optional[Sequence[Dict]]) -> str:
        if not question_plan:
            return ""
        lines = ["Interview routing context:"]
        for item in question_plan:
            lines.append(
                f"- Plan #{item.get('index', 0)}: "
                f"step={item.get('stage')}, type={item.get('category')}, "
                f"lead_role={item.get('lead_role')}, support_roles={','.join(item.get('support_roles') or []) or '-'}"
            )
            lines.append(f"  goal: {item.get('intent')}")
            evaluation_focus = item.get("evaluation_focus") or []
            if evaluation_focus:
                lines.append(f"  assessment_points: {', '.join(evaluation_focus)}")
            if item.get("difficulty_guidance"):
                lines.append(f"  difficulty_contract: {item.get('difficulty_guidance')}")
            if item.get("rubric_summary"):
                lines.append(f"  rubric: {item.get('rubric_summary')}")
            if item.get("blueprint_track"):
                lines.append(
                    f"  priority: {item.get('blueprint_track')} ({item.get('blueprint_requirement_status') or 'weak'})"
                )
            if item.get("blueprint_evidence_summary"):
                lines.append(
                    "  candidate_evidence_or_verification_reason: "
                    + " | ".join((item.get("blueprint_evidence_summary") or [])[:2])
                )
            if item.get("blueprint_role_calibration_summary"):
                lines.append(
                    "  role_calibration: "
                    + " | ".join((item.get("blueprint_role_calibration_summary") or [])[:2])
                )
            for slice_item in (item.get("selected_slices") or [])[:3]:
                lines.append(f"  reference: {cls._slice_line(slice_item, limit=180)}")
        return "\n".join(lines)

    @classmethod
    def _build_interview_blueprint_context(cls, interview_blueprint: Optional[Dict]) -> str:
        if not interview_blueprint:
            return ""
        lines = ["Interview blueprint:"]
        training_focus = cls._string_list((interview_blueprint or {}).get("training_focus"), limit=4)
        if training_focus:
            lines.append(f"- Training focus: {', '.join(training_focus)}")
        for key, label in (
            ("matched_requirements", "Matched requirements"),
            ("weakly_supported_requirements", "Weakly supported requirements"),
            ("unsupported_requirements", "Unsupported requirements"),
        ):
            items = (interview_blueprint or {}).get(key) or []
            if items:
                formatted = []
                for item in items[:3]:
                    if isinstance(item, dict):
                        requirement = cls._string_or_empty(item.get("requirement"))
                        evidence = cls._string_or_empty(item.get("evidence"))
                        if requirement:
                            formatted.append(requirement if not evidence else f"{requirement} ({evidence})")
                    else:
                        text = cls._string_or_empty(item)
                        if text:
                            formatted.append(text)
                if formatted:
                    lines.append(f"- {label}: {'; '.join(formatted)}")
        high_risk_claims = []
        for item in (interview_blueprint or {}).get("high_risk_claims") or []:
            if isinstance(item, dict):
                if item.get("role_requirement_source_ids") and not item.get("evidence_ids"):
                    continue
                if cls._is_role_reference_text(
                    item.get("source"),
                    item.get("claim"),
                    item.get("risk_reason"),
                    item.get("evidence"),
                ):
                    continue
                text = cls._string_or_empty(item.get("claim"))
            else:
                text = cls._string_or_empty(item)
                if cls._is_role_reference_text(text):
                    continue
            if text:
                high_risk_claims.append(text)
        if high_risk_claims:
            lines.append(f"- High-risk claims: {', '.join(high_risk_claims[:3])}")
        priority_tracks = []
        for item in (interview_blueprint or {}).get("priority_question_tracks") or []:
            if isinstance(item, dict):
                text = cls._string_or_empty(item.get("track"))
            else:
                text = cls._string_or_empty(item)
            if text:
                priority_tracks.append(text)
        if priority_tracks:
            lines.append(f"- Priority tracks: {', '.join(priority_tracks[:3])}")
        blueprint_evidence = (interview_blueprint or {}).get("blueprint_evidence") or {}
        if blueprint_evidence.get("slice_ids"):
            lines.append(
                "- Role-calibration slice ids: "
                + ", ".join(str(item) for item in blueprint_evidence.get("slice_ids")[:6])
            )
        if blueprint_evidence.get("slice_summaries"):
            lines.append("- Role-calibration highlights:")
            for item in blueprint_evidence.get("slice_summaries")[:3]:
                lines.append(f"  - {item}")
        return "\n".join(lines)

    @classmethod
    def _build_question_blueprint_context(cls, question_meta: Optional[Dict]) -> str:
        if not question_meta:
            return ""
        lines = []
        track = cls._string_or_empty((question_meta or {}).get("blueprint_track"))
        if track:
            lines.append(f"Blueprint track: {track}")
        status = cls._string_or_empty((question_meta or {}).get("blueprint_requirement_status"))
        if status:
            lines.append(f"Requirement status: {status}")
        evidence_summary = cls._string_list((question_meta or {}).get("blueprint_evidence_summary"), limit=3)
        if evidence_summary:
            lines.append(f"Candidate evidence / verification reason: {'; '.join(evidence_summary)}")
        target_gap = cls._string_or_empty((question_meta or {}).get("question_target_gap"))
        if target_gap:
            lines.append(f"Question target gap: {target_gap}")
        target_evidence = cls._string_list((question_meta or {}).get("question_target_evidence"), limit=3)
        if target_evidence:
            lines.append(f"Candidate evidence target: {'; '.join(target_evidence)}")
        role_calibration = cls._string_list(
            (question_meta or {}).get("blueprint_role_calibration_summary"),
            limit=3,
        )
        if role_calibration:
            lines.append(f"Role-calibration context: {'; '.join(role_calibration)}")
        question_reason = cls._string_or_empty((question_meta or {}).get("question_reason"))
        if question_reason:
            lines.append(f"Question reason: {question_reason}")
        return "\n".join(lines)

    @classmethod
    def _build_panel_context(cls, panel_snapshot: Optional[Dict]) -> str:
        if not panel_snapshot or panel_snapshot.get("mode") != "panel":
            return "Single interviewer mode."
        lines = [
            "Internal panel mode is enabled.",
            f"Moderator name: {panel_snapshot.get('moderator_name') or '主持人'}",
            "Internal roles:",
        ]
        for role in panel_snapshot.get("roles") or []:
            lines.append(
                f"- {role.get('key')}: {role.get('name')} | focus={role.get('focus')}"
            )
        return "\n".join(lines)

    @classmethod
    def _build_report_signal_context(cls, report_signals: Optional[Dict]) -> str:
        if not report_signals:
            return ""
        lines = ["Aggregated interview signals:"]
        if report_signals.get("common_gaps"):
            lines.append(f"- Common gaps: {', '.join(report_signals.get('common_gaps') or [])}")
        if report_signals.get("common_strengths"):
            lines.append(f"- Common strengths: {', '.join(report_signals.get('common_strengths') or [])}")
        if report_signals.get("training_priorities"):
            lines.append(
                f"- Training priorities: {', '.join(report_signals.get('training_priorities') or [])}"
            )
        if report_signals.get("followup_loop_summary"):
            lines.append("- Follow-up loop highlights:")
            for item in report_signals.get("followup_loop_summary") or []:
                lines.append(f"- {item}")
        if report_signals.get("claim_confidence_summary"):
            lines.append("- Claim confidence changes:")
            for item in report_signals.get("claim_confidence_summary") or []:
                lines.append(f"- {item}")
        if report_signals.get("retrieved_slice_ids"):
            lines.append(
                f"- Retrieved slice ids: {', '.join(str(item) for item in report_signals.get('retrieved_slice_ids') or [])}"
            )
        if report_signals.get("grounding_confidence_summary"):
            summary = report_signals.get("grounding_confidence_summary") or {}
            counts = summary.get("counts") or {}
            warnings = summary.get("warnings") or []
            lines.append(
                "- Grounding confidence: "
                f"high={counts.get('high', 0)}, medium={counts.get('medium', 0)}, "
                f"low={counts.get('low', 0)}"
            )
            if warnings:
                lines.append(f"- Grounding warnings: {', '.join(warnings[:4])}")
        if report_signals.get("evidence_stats"):
            stats = report_signals.get("evidence_stats") or {}
            lines.append(
                "- Evidence coverage: "
                f"{stats.get('questions_with_evidence', 0)}/{stats.get('total_questions', 0)} questions, "
                f"{stats.get('retrieved_slice_count', 0)} unique slices"
            )
        if report_signals.get("evidence_summary"):
            lines.append("Evidence highlights:")
            for item in report_signals.get("evidence_summary") or []:
                lines.append(f"- {item}")
        if report_signals.get("panel_summary"):
            lines.append("Panel summaries:")
            for item in report_signals.get("panel_summary") or []:
                if isinstance(item, dict):
                    lines.append(
                        f"- {item.get('role')}: {item.get('summary') or item.get('title') or ''}"
                    )
        return "\n".join(lines)

    @classmethod
    def _normalize_question_array(cls, payload: Any) -> List[Dict]:
        if isinstance(payload, dict) and isinstance(payload.get("questions"), list):
            payload = payload["questions"]
        if not isinstance(payload, list):
            raise ValueError("Question payload is not a list")
        normalized = []
        for index, item in enumerate(payload):
            if isinstance(item, str):
                normalized.append({
                    "index": index,
                    "question": cls._public_string(
                        item,
                        fallback="题目生成异常：系统已拦截内部调试信息，请重新生成。",
                    ),
                    "category": "technical",
                })
                continue
            if isinstance(item, dict):
                next_item = dict(item)
                if "question" in next_item:
                    next_item["question"] = cls._public_string(
                        next_item.get("question"),
                        fallback="题目生成异常：系统已拦截内部调试信息，请重新生成。",
                    )
                normalized.append(next_item)
        if not normalized:
            raise ValueError("Question payload is empty")
        return normalized
