"""Question generation, answer evaluation and report generation."""

import logging
from typing import Dict, Optional, Sequence
from app.services.client.llm.constants import (
    LLM_REPORT_ANSWER_BUDGET,
    LLM_REPORT_FIELD_BUDGET,
)

logger = logging.getLogger(__name__)


class InterviewLLMMixin:
    """Question generation, answer evaluation and report generation. Mixed into AIService; call siblings through ``cls``."""

    @classmethod
    async def generate_questions(
        cls,
        parsed_resume: dict,
        target_position: str,
        difficulty: str,
        count: int,
        knowledge_base: Optional[dict] = None,
        question_plan: Optional[Sequence[Dict]] = None,
        interview_blueprint: Optional[Dict] = None,
        ai_config: Optional[Dict] = None,
    ) -> list:
        first_plan = next((item for item in question_plan or [] if isinstance(item, dict)), {})
        difficulty_desc = {
            "easy": "junior-friendly, focus on fundamentals and clear project narration",
            "medium": "balanced, cover project depth and practical engineering decisions",
            "hard": "senior-level, include architecture trade-offs, performance and risk handling",
        }.get(difficulty, "balanced")
        difficulty_contract = cls._string_or_empty(first_plan.get("difficulty_guidance"))
        rubric_summary = cls._string_or_empty(first_plan.get("rubric_summary"))
        company_archetype = cls._string_or_empty(first_plan.get("company_archetype"))
        strategy_summary = cls._string_or_empty(first_plan.get("question_strategy_summary"))
        knowledge_context = cls._build_knowledge_base_context(knowledge_base)
        plan_context = cls._build_question_plan_context(question_plan)
        blueprint_context = cls._build_interview_blueprint_context(interview_blueprint)
        has_routed_evidence = any((item.get("selected_slices") or []) for item in question_plan or [])
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a senior interviewer designing a realistic mock interview. "
                    "Reply in Simplified Chinese. "
                    f"Target role: {target_position}. Difficulty: {difficulty_desc}. "
                    f"Public difficulty profile: {company_archetype or '-'}; strategy: {strategy_summary or difficulty_contract or '-'}; rubric: {rubric_summary or '-'}. "
                    f"Generate exactly {count} interview questions. "
                    "The first question must be self-introduction. "
                    "If interview routing context is provided, strictly follow the provided order and goal. "
                    "Use the routed knowledge slices as the primary calibration source. "
                    "Candidate-visible question text must be natural Chinese only. "
                    "Never expose internal field names or planning text such as question plan, blueprint, evaluation_focus, selected_followups, moderator, schema, stage/category/intent, or chain-of-thought. "
                    "Return pure JSON array only with schema: "
                    '[{"index":0,"question":"...","category":"self-intro|project|technical|system-design|behavior"}].\n'
                    f"{cls._build_grounding_rules('question', has_routed_evidence=has_routed_evidence)}\n"
                    f"{knowledge_context}\n{blueprint_context}\n{plan_context}"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Candidate resume JSON: {cls._resume_snapshot(parsed_resume)}\n"
                    f"Target position: {target_position}"
                ),
            },
        ]
        result = await cls._chat(messages, temperature=0.65, ai_config=ai_config)
        payload = await cls._extract_or_repair_json(
            result,
            'JSON array of question objects or JSON object {"questions":[...]}',
            ai_config=ai_config,
            expected_type=("array", "object"),
            max_repair_rounds=2,
            parser_label="single_questions",
        )
        return cls._normalize_question_array(payload)

    @classmethod
    async def generate_panel_questions(
        cls,
        parsed_resume: dict,
        target_position: str,
        difficulty: str,
        count: int,
        question_plan: Sequence[Dict],
        knowledge_base: Optional[dict] = None,
        panel_snapshot: Optional[Dict] = None,
        interview_blueprint: Optional[Dict] = None,
        ai_config: Optional[Dict] = None,
        allow_json_repair: bool = True,
    ) -> dict:
        first_plan = next((item for item in question_plan or [] if isinstance(item, dict)), {})
        difficulty_desc = {
            "easy": "keep the bar realistic and training-oriented",
            "medium": "balance challenge and coaching value",
            "hard": "challenge the candidate with depth and pressure, but stay fair",
        }.get(difficulty, "balance challenge and coaching value")
        difficulty_contract = cls._string_or_empty(first_plan.get("difficulty_guidance"))
        rubric_summary = cls._string_or_empty(first_plan.get("rubric_summary"))
        company_archetype = cls._string_or_empty(first_plan.get("company_archetype"))
        strategy_summary = cls._string_or_empty(first_plan.get("question_strategy_summary"))
        has_routed_evidence = any((item.get("selected_slices") or []) for item in question_plan or [])
        blueprint_context = cls._build_interview_blueprint_context(interview_blueprint)
        messages = [
            {
                "role": "system",
                "content": (
                    "You are simulating one internal interview panel with multiple roles, but only one moderator speaks outwardly. "
                    "Use a single model call and return strict JSON only. "
                    "Do not output chain-of-thought. Keep reasoning summaries brief. "
                    "Every panel role must think from its own focus, propose candidates, then the moderator selects the final question. "
                    "Candidate-visible selected_question text must be natural Chinese only. "
                    "Never expose internal field names or planning text such as question plan, blueprint, evaluation_focus, selected_followups, moderator, schema, stage/category/intent, or chain-of-thought. "
                    "Return an object with this schema: "
                    '{"panel":[{"role":"technical","role_key":"technical_deep_dive","focus":"",'
                    '"question_candidates":[""],"followup_candidates":[""],"evaluation_points":[""]}],'
                    '"moderator":{"selected_questions":[{"index":0,"selected_question":"",'
                    '"selected_followups":[""],"reasoning_summary":"",'
                    '"lead_role":"technical_deep_dive","support_roles":["project_follow_up"],'
                    '"evaluation_points":[""],"used_slice_ids":[1,2]}],'
                    '"reasoning_summary":"","feedback_style":"","difficulty_hint":""},'
                    '"metadata":{"mode":"panel","version":"panel_structured_v1",'
                    '"retrieved_slice_ids":[1,2],"fallback_allowed":true}}. '
                    f"Generate exactly {count} selected questions. "
                    "Strictly follow the provided question_plan order and stage: if index 0 is self-intro or opening, selected_questions[0] must be a natural Chinese self-introduction question tailored to the target role. "
                    "Keep each internal panel role's arrays concise (1-2 brief items per role) to keep generation fast and crisp. "
                    f"Target role: {target_position}. Difficulty guidance: {difficulty_desc}. "
                    f"Public difficulty profile: {company_archetype or '-'}; strategy: {strategy_summary or difficulty_contract or '-'}; rubric: {rubric_summary or '-'}. "
                    "If routed slices exist, prefer them and reference the used slice ids in moderator.selected_questions[].used_slice_ids.\n"
                    f"{cls._build_grounding_rules('panel_question', has_routed_evidence=has_routed_evidence)}\n"
                    f"{cls._build_panel_context(panel_snapshot)}\n"
                    f"{blueprint_context}\n"
                    f"{cls._build_knowledge_base_context(knowledge_base)}\n"
                    f"{cls._build_question_plan_context(question_plan)}"
                ),
            },
            {
                "role": "user",
                "content": f"Candidate resume JSON: {cls._resume_snapshot(parsed_resume)}",
            },
        ]
        result = await cls._chat(messages, temperature=0.5, ai_config=ai_config)
        payload = await cls._extract_or_repair_json(
            result,
            "JSON object with panel array, moderator.selected_questions array, moderator.reasoning_summary, metadata object",
            ai_config=ai_config,
            allow_repair=allow_json_repair,
            expected_type="object",
            required_keys=["panel", "moderator", "metadata"],
            parser_label="panel_questions",
        )
        normalized = cls._normalize_panel_question_payload(
            payload=payload,
            question_plan=question_plan,
            knowledge_base=knowledge_base,
            panel_snapshot=panel_snapshot,
        )
        logger.info(
            "Panel structured question generation succeeded: roles=%s questions=%s",
            len(normalized.get("panel") or []),
            len(normalized.get("questions") or []),
        )
        return normalized

    @classmethod
    async def evaluate_answer(
        cls,
        question: str,
        answer: str,
        resume_context: dict,
        chat_history: list,
        next_question: Optional[str] = None,
        knowledge_base: Optional[dict] = None,
        question_meta: Optional[Dict] = None,
        ai_config: Optional[Dict] = None,
    ) -> dict:
        selected_slices = (question_meta or {}).get("selected_slices") or None
        compact_answer = cls._compact_answer_for_llm(answer)
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a senior interviewer and interview coach. "
                    "Evaluate the candidate answer and return pure JSON only. "
                    "Reply in Simplified Chinese. "
                    'Schema: {"score":7.5,"feedback":"","follow_up":false,"strengths":[""],"gaps":[""],'
                    '"unresolved_gaps":[""],"next_focus":"","selected_followups":[""],'
                    '"rubric_checklist":[{"criterion":"明确说明个人职责与技术/业务取舍","status":"covered|partial|missed","evidence":"引用回答原话或指出具体缺失"}],'
                    '"covered_points":[""],"missed_points":[""],"actionable_tip":"下一轮或重练时可直接落地的具体改写建议",'
                    '"evidence_strength_delta":[{"evidence":"","delta":"strengthened|unchanged|weakened|insufficient","reason":"","source_ids":[1],"source_summary":[""]}],'
                    '"claim_confidence_change":[{"claim":"","from_level":"weak","to_level":"moderate","change":"increased|unchanged|decreased","reason":""}],'
                    '"next_best_followup":{"question":"","reason":"","target_gap":"","target_evidence":[""],"evidence_source_ids":[1],"evidence_source_summary":[""]}}. '
                    "Score range is 1-10. Avoid generic praise; anchor rubric_checklist (3-5 concrete atomic criteria), covered_points, missed_points, and actionable_tip to what the candidate actually said or omitted. "
                    "Score calibration: empty/buzzword/evasive answers score <= 3.5; vague answers without process or metrics score 4.5-6.2; concrete answers with personal ownership, trade-offs, and quantified metrics score 7.5-9.5. "
                    "When difficulty guidance or rubric is provided, explain the score against that bar without exposing internal field names."
                    f"\n{cls._build_grounding_rules('evaluation', has_routed_evidence=bool(selected_slices))}"
                    f"\n{cls._build_knowledge_base_context(knowledge_base, selected_slices=selected_slices)}"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Resume JSON: {cls._resume_snapshot(resume_context)}\n"
                    f"Interview rolling memory:\n{cls._build_interview_memory_context(question_meta)}\n"
                    f"Recent chat excerpt:\n{cls._history_text(chat_history, limit=2)}\n"
                    f"Question: {question}\n"
                    f"Candidate answer for evaluation: {compact_answer}\n"
                    f"Question intent: {(question_meta or {}).get('intent') or '-'}\n"
                    f"Evaluation focus: {', '.join((question_meta or {}).get('evaluation_focus') or []) or '-'}\n"
                    f"Difficulty bar: {(question_meta or {}).get('company_archetype') or '-'} / {(question_meta or {}).get('rubric_summary') or '-'}\n"
                    f"{cls._build_question_blueprint_context(question_meta)}\n"
                    f"Next question: {next_question or '-'}"
                ),
            },
        ]
        result, json_mode_status = await cls._chat_json(
            messages,
            temperature=0.25,
            ai_config=ai_config,
            max_tokens=2200,
        )
        payload, parse_status = await cls._extract_or_repair_json(
            result,
            "JSON object with score, feedback, strengths, gaps, evidence_strength_delta, claim_confidence_change, next_best_followup",
            ai_config=ai_config,
            expected_type="object",
            required_keys=["score", "feedback"],
            parser_label="single_answer_evaluation",
            return_status=True,
        )
        normalized = cls._normalize_single_evaluation_payload(
            payload=payload,
            question_meta=question_meta,
            knowledge_base=knowledge_base,
        )
        normalized.setdefault("metadata", {})
        normalized["metadata"].update(
            {
                "llm_output_status": "json_repaired" if parse_status == "repaired" else "json_valid",
                "json_mode_status": json_mode_status,
            }
        )
        return normalized

    @classmethod
    async def evaluate_answer_with_panel(
        cls,
        question: str,
        answer: str,
        resume_context: dict,
        chat_history: list,
        knowledge_base: Optional[dict] = None,
        question_meta: Optional[Dict] = None,
        panel_snapshot: Optional[Dict] = None,
        ai_config: Optional[Dict] = None,
    ) -> dict:
        selected_slices = (question_meta or {}).get("selected_slices") or None
        compact_answer = cls._compact_answer_for_llm(answer)
        messages = [
            {
                "role": "system",
                "content": (
                    "You are simulating one internal collaborative interview panel. "
                    "Only the moderator speaks outwardly to the candidate. "
                    "Return strict JSON only and reply in Simplified Chinese. "
                    "Each panel role should assess the answer from its own focus, suggest follow-ups, and list evaluation points. "
                    "All panel roles must share the same routed evidence pool. "
                    "The moderator must link the next_best_followup to explicit evidence_source_ids or evidence_source_summary. "
                    'Return schema: {"panel":[{"role":"technical","role_key":"technical_deep_dive","focus":"",'
                    '"question_candidates":[""],"followup_candidates":[""],"evaluation_points":[""]}],'
                    '"moderator":{"score":7.8,"feedback":"","follow_up":false,"next_focus":"",'
                    '"selected_followups":[""],"reasoning_summary":"","feedback_style":"","difficulty_hint":"",'
                    '"next_best_followup":{"question":"","reason":"","target_gap":"","target_evidence":[""],"evidence_source_ids":[1],"evidence_source_summary":[""]}},'
                    '"metadata":{"mode":"panel","version":"panel_structured_v1",'
                    '"retrieved_slice_ids":[1,2],"fallback_allowed":true},'
                    '"strengths":[""],"gaps":[""],"unresolved_gaps":[""],'
                    '"rubric_checklist":[{"criterion":"明确说明个人职责与技术/业务取舍","status":"covered|partial|missed","evidence":"引用回答原话或指出具体缺失"}],'
                    '"covered_points":[""],"missed_points":[""],"actionable_tip":"下一轮或重练时可直接落地的具体改写建议",'
                    '"evidence_strength_delta":[{"evidence":"","delta":"strengthened|unchanged|weakened|insufficient","reason":"","source_ids":[1],"source_summary":[""]}],'
                    '"claim_confidence_change":[{"claim":"","from_level":"weak","to_level":"moderate","change":"increased|unchanged|decreased","reason":""}],'
                    '"next_best_followup":{"question":"","reason":"","target_gap":"","target_evidence":[""],"evidence_source_ids":[1],"evidence_source_summary":[""]}}. '
                    "The outward feedback must remain one moderator voice, concise, and free of generic praise; provide 3-5 concrete atomic criteria in rubric_checklist plus covered_points, missed_points, and actionable_tip. "
                    "Keep each internal panel role's arrays concise (1-2 short items each) so latency stays low while putting full coaching specificity into moderator.feedback, rubric_checklist, and next_best_followup. "
                    "Score calibration: empty/buzzword/evasive answers score <= 3.5; vague answers without process or metrics score 4.5-6.2; concrete answers with personal ownership, trade-offs, and quantified metrics score 7.5-9.5. "
                    "When difficulty guidance or rubric is provided, explain the score against that bar without exposing internal field names."
                    f"\n{cls._build_grounding_rules('panel_evaluation', has_routed_evidence=bool(selected_slices))}"
                    f"\n{cls._build_panel_context(panel_snapshot)}\n"
                    f"{cls._build_knowledge_base_context(knowledge_base, selected_slices=selected_slices)}"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Resume JSON: {cls._resume_snapshot(resume_context)}\n"
                    f"Interview rolling memory:\n{cls._build_interview_memory_context(question_meta)}\n"
                    f"Recent chat excerpt:\n{cls._history_text(chat_history, limit=2)}\n"
                    f"Current question: {question}\n"
                    f"Candidate answer for evaluation: {compact_answer}\n"
                    f"Lead role: {(question_meta or {}).get('lead_role') or '-'}\n"
                    f"Support roles: {', '.join((question_meta or {}).get('support_roles') or []) or '-'}\n"
                    f"Intent: {(question_meta or {}).get('intent') or '-'}\n"
                    f"Evaluation focus: {', '.join((question_meta or {}).get('evaluation_focus') or []) or '-'}\n"
                    f"Difficulty bar: {(question_meta or {}).get('company_archetype') or '-'} / {(question_meta or {}).get('rubric_summary') or '-'}\n"
                    f"{cls._build_question_blueprint_context(question_meta)}\n"
                    f"Suggested followups: {', '.join((question_meta or {}).get('selected_followups') or []) or '-'}"
                ),
            },
        ]
        result, json_mode_status = await cls._chat_json(
            messages,
            temperature=0.2,
            ai_config=ai_config,
            max_tokens=2600,
        )
        payload, parse_status = await cls._extract_or_repair_json(
            result,
            "JSON object with panel, moderator, metadata, strengths, gaps, evidence_strength_delta, claim_confidence_change, next_best_followup",
            ai_config=ai_config,
            expected_type="object",
            required_keys=["panel", "moderator", "metadata"],
            parser_label="panel_answer_evaluation",
            return_status=True,
        )
        normalized = cls._normalize_panel_evaluation_payload(
            payload=payload,
            question_meta=question_meta,
            knowledge_base=knowledge_base,
            panel_snapshot=panel_snapshot,
        )
        normalized.setdefault("metadata", {})
        normalized["metadata"].update(
            {
                "llm_output_status": "json_repaired" if parse_status == "repaired" else "json_valid",
                "json_mode_status": json_mode_status,
            }
        )
        logger.info(
            "Panel structured evaluation succeeded: lead_role=%s",
            (question_meta or {}).get("lead_role") or "-",
        )
        return normalized

    @classmethod
    async def evaluate_answer_stream(
        cls,
        question: str,
        answer: str,
        resume_context: dict,
        chat_history: list,
        knowledge_base: Optional[dict] = None,
        question_meta: Optional[Dict] = None,
        ai_config: Optional[Dict] = None,
    ):
        result = await cls.evaluate_answer(
            question=question,
            answer=answer,
            resume_context=resume_context,
            chat_history=chat_history,
            knowledge_base=knowledge_base,
            question_meta=question_meta,
            ai_config=ai_config,
        )
        feedback = result.get("feedback", "")
        if feedback:
            yield feedback
        yield f'\n```json\n{{"score": {result.get("score", 5.0)}}}\n```'

    @classmethod
    def _qa_text(cls, questions_and_scores: Sequence[Dict]) -> str:
        lines = []
        for item in questions_and_scores:
            lines.append(f"Question: {cls._trim_text(item.get('question'), LLM_REPORT_FIELD_BUDGET)}")
            lines.append(f"Answer: {item.get('answer') or '未回答'}")
            lines.append(f"Score: {item.get('score')}")
            lines[-2] = (
                "Answer: "
                + cls._compact_answer_for_llm(
                    item.get("answer") or "未回答",
                    limit=LLM_REPORT_ANSWER_BUDGET,
                )
            )
            if item.get("category"):
                lines.append(f"Category: {item.get('category')}")
            if item.get("lead_role"):
                lines.append(f"Lead role: {item.get('lead_role')}")
            if item.get("evaluation_focus"):
                lines.append(f"Evaluation focus: {', '.join(item.get('evaluation_focus') or [])}")
            if item.get("selected_followups"):
                lines.append(
                    "Selected followups: "
                    + cls._trim_text(", ".join(item.get("selected_followups") or []), LLM_REPORT_FIELD_BUDGET)
                )
            if item.get("used_slice_ids"):
                lines.append(
                    f"Retrieved slice ids: {', '.join(str(v) for v in item.get('used_slice_ids') or [])}"
                )
            if item.get("question_target_gap"):
                lines.append(f"Question target gap: {cls._trim_text(item.get('question_target_gap'), LLM_REPORT_FIELD_BUDGET)}")
            if item.get("question_target_evidence"):
                lines.append(
                    "Question target evidence: "
                    + cls._trim_text(", ".join(item.get("question_target_evidence") or []), LLM_REPORT_FIELD_BUDGET)
                )
            if item.get("question_reason"):
                lines.append(f"Question reason: {cls._trim_text(item.get('question_reason'), LLM_REPORT_FIELD_BUDGET)}")
            evaluation = item.get("evaluation") or {}
            if evaluation.get("strengths"):
                lines.append(f"Strengths: {', '.join(evaluation.get('strengths') or [])}")
            if evaluation.get("gaps"):
                lines.append(f"Gaps: {', '.join(evaluation.get('gaps') or [])}")
            if evaluation.get("unresolved_gaps"):
                lines.append(f"Unresolved gaps: {', '.join(evaluation.get('unresolved_gaps') or [])}")
            if evaluation.get("next_focus"):
                lines.append(f"Next focus: {evaluation.get('next_focus')}")
            for delta in evaluation.get("evidence_strength_delta") or []:
                if isinstance(delta, dict) and delta.get("evidence"):
                    line = f"Evidence delta: {delta.get('evidence')} -> {delta.get('delta') or 'unchanged'}"
                    if delta.get("reason"):
                        line = f"{line} ({delta.get('reason')})"
                    lines.append(line)
            for change in evaluation.get("claim_confidence_change") or []:
                if isinstance(change, dict) and change.get("claim"):
                    line = (
                        f"Claim confidence: {change.get('claim')} "
                        f"{change.get('from_level') or '-'} -> {change.get('to_level') or '-'}"
                    )
                    if change.get("reason"):
                        line = f"{line} ({change.get('reason')})"
                    lines.append(line)
            next_best_followup = evaluation.get("next_best_followup") or {}
            if isinstance(next_best_followup, dict) and next_best_followup.get("question"):
                lines.append(f"Next best follow-up: {next_best_followup.get('question')}")
                if next_best_followup.get("reason"):
                    lines.append(f"Follow-up reason: {next_best_followup.get('reason')}")
            for panel_view in evaluation.get("panel_views") or []:
                if isinstance(panel_view, dict):
                    lines.append(
                        f"Panel view [{panel_view.get('role') or '-'}]: {panel_view.get('summary') or ''}"
                    )
            lines.append("")
        return "\n".join(lines)

    @classmethod
    async def generate_report(
        cls,
        parsed_resume: dict,
        target_position: str,
        questions_and_scores: list,
        knowledge_base: Optional[dict] = None,
        panel_snapshot: Optional[Dict] = None,
        report_signals: Optional[Dict] = None,
        ai_config: Optional[Dict] = None,
    ) -> dict:
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a senior interviewer writing a final mock-interview report. "
                    "Reply in Simplified Chinese and return pure JSON only. "
                    'Schema: {"summary":"","strengths":[""],"weaknesses":[""],'
                    '"suggestions":[""],"hire_recommendation":"","training_priorities":[""],'
                    '"common_gaps":[""],"common_strengths":[""],"evidence_summary":[""],'
                    '"followup_loop_summary":[""],"claim_confidence_summary":[""]}. '
                    f"\n{cls._build_grounding_rules('report', has_report_evidence=bool((report_signals or {}).get('evidence_summary') or (report_signals or {}).get('retrieved_slice_ids')))}"
                    f"\n{cls._build_interview_blueprint_context((panel_snapshot or {}).get('interview_blueprint'))}\n"
                    f"\n{cls._build_knowledge_base_context(knowledge_base)}\n"
                    f"{cls._build_report_signal_context(report_signals)}"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Target position: {target_position}\n"
                    f"Resume JSON: {cls._resume_snapshot(parsed_resume)}\n"
                    f"Interview records:\n{cls._qa_text(questions_and_scores)}"
                ),
            },
        ]
        result, json_mode_status = await cls._chat_json(
            messages,
            temperature=0.25,
            ai_config=ai_config,
            max_tokens=2600,
        )
        report = await cls._extract_or_repair_json(
            result,
            "JSON object with summary, strengths, weaknesses, suggestions, hire_recommendation, training_priorities, common_gaps, common_strengths, evidence_summary",
            ai_config=ai_config,
            expected_type="object",
            required_keys=["summary", "strengths", "weaknesses", "suggestions"],
            parser_label="interview_report",
            max_repair_rounds=1,
        )
        if isinstance(report, dict):
            report["json_mode_status"] = json_mode_status
        return report

    @classmethod
    async def generate_panel_report(
        cls,
        parsed_resume: dict,
        target_position: str,
        questions_and_scores: list,
        knowledge_base: Optional[dict] = None,
        panel_snapshot: Optional[Dict] = None,
        report_signals: Optional[Dict] = None,
        ai_config: Optional[Dict] = None,
    ) -> dict:
        messages = [
            {
                "role": "system",
                "content": (
                    "You are summarizing a collaborative internal interview panel while keeping one unified outward report. "
                    "Reply in Simplified Chinese and return pure JSON only. "
                    'Schema: {"summary":"","strengths":[""],"weaknesses":[""],"suggestions":[""],'
                    '"hire_recommendation":"","training_priorities":[""],'
                    '"common_gaps":[""],"common_strengths":[""],'
                    '"evidence_summary":[""],'
                    '"followup_loop_summary":[""],"claim_confidence_summary":[""],'
                    '"panel_summary":[{"role":"technical_deep_dive","title":"技术深挖","summary":""}]}. '
                    f"\n{cls._build_grounding_rules('panel_report', has_report_evidence=bool((report_signals or {}).get('evidence_summary') or (report_signals or {}).get('retrieved_slice_ids')))}"
                    f"\n{cls._build_panel_context(panel_snapshot)}\n"
                    f"{cls._build_interview_blueprint_context((panel_snapshot or {}).get('interview_blueprint'))}\n"
                    f"{cls._build_knowledge_base_context(knowledge_base)}\n"
                    f"{cls._build_report_signal_context(report_signals)}"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Target position: {target_position}\n"
                    f"Resume JSON: {cls._resume_snapshot(parsed_resume)}\n"
                    f"Interview records:\n{cls._qa_text(questions_and_scores)}"
                ),
            },
        ]
        result, json_mode_status = await cls._chat_json(
            messages,
            temperature=0.2,
            ai_config=ai_config,
            max_tokens=2800,
        )
        report = await cls._extract_or_repair_json(
            result,
            "JSON object with summary, strengths, weaknesses, suggestions, hire_recommendation, training_priorities, common_gaps, common_strengths, evidence_summary, panel_summary",
            ai_config=ai_config,
            expected_type="object",
            required_keys=["summary", "strengths", "weaknesses", "suggestions"],
            parser_label="panel_interview_report",
            max_repair_rounds=1,
        )
        if isinstance(report, dict):
            report["json_mode_status"] = json_mode_status
        return report
