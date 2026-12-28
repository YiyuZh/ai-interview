"""Answer evaluation, interview memory and report signals."""

from collections import Counter
import asyncio
from hashlib import sha256
import json
import logging
import re
from decimal import Decimal
from typing import Any, Dict, List, Optional


from app.exceptions.http_exceptions import ValidationError
from app.models.interview import Interview
from app.services.client.ai_service import AIService
from app.services.client.interview.constants import (
    ANSWER_EVALUATION_TIMEOUT_SECONDS,
    PANEL_ROLE_TITLES,
)

logger = logging.getLogger(__name__)


class AnswerEvaluationMixin:
    """Answer evaluation, interview memory and report signals. Mixed into InterviewService; call siblings through ``cls``."""

    @classmethod
    def _is_recoverable_evaluation_error(cls, exc: Exception) -> bool:
        return isinstance(exc, (json.JSONDecodeError, ValueError, asyncio.TimeoutError)) and not isinstance(exc, ValidationError)

    @classmethod
    async def _await_answer_evaluation(cls, coro):
        return await asyncio.wait_for(coro, timeout=ANSWER_EVALUATION_TIMEOUT_SECONDS)

    @classmethod
    def _evaluation_fallback_reason(cls, exc: Exception, default: str = "answer_evaluation_json_malformed") -> str:
        if isinstance(exc, asyncio.TimeoutError):
            return "answer_evaluation_timeout"
        return default

    @classmethod
    def _round_evaluation_quality(cls, evaluation_mode: str, evaluation: Optional[Dict[str, Any]]) -> str:
        metadata = (evaluation or {}).get("metadata") or {}
        if evaluation_mode == "deterministic_fallback" or metadata.get("evaluation_fallback"):
            return "degraded"
        if metadata.get("llm_output_status") == "json_repaired":
            return "repaired"
        return "high"

    @classmethod
    def _build_answer_memory(
        cls,
        *,
        question_index: int,
        question: str,
        answer: str,
        question_meta: Optional[Dict[str, Any]],
        evaluation: Optional[Dict[str, Any]] = None,
        evaluation_mode: str = "",
        evaluation_quality: str = "",
    ) -> Dict[str, Any]:
        answer_text = str(answer or "").strip()
        key_sentences = AIService._extract_key_answer_sentences(answer_text, limit=5)
        if not key_sentences and answer_text:
            key_sentences = [AIService._trim_text(answer_text, 260)]

        role_sentences = [
            item for item in key_sentences
            if re.search(r"(主导|负责|独立|设计|实现|排查|优化|复盘|上线|搭建)", item)
        ][:4]
        metric_sentences = [
            item for item in key_sentences
            if re.search(r"(\d+|%|百分比|提升|降低|耗时|并发|用户|准确率|效率|成本)", item)
        ][:4]
        tech_terms = cls._unique_strings(
            re.findall(
                r"\b(?:Python|FastAPI|Flask|Django|SQL|MySQL|PostgreSQL|Redis|Celery|Docker|OCR|RAG|LLM|API|JSON|PDF|DOCX|pypdf|pytesseract|pdf2image|Pillow|Streamlit)\b",
                answer_text,
                flags=re.IGNORECASE,
            ),
            limit=10,
        )
        evaluation = evaluation or {}
        unresolved_gaps = cls._unique_strings(
            [
                *((evaluation or {}).get("unresolved_gaps") or []),
                *((evaluation or {}).get("gaps") or []),
                (question_meta or {}).get("question_target_gap"),
            ],
            limit=5,
        )
        return {
            "question_index": question_index,
            "question": cls._safe_visible_text(AIService._trim_text(question, 220)) or "",
            "answer_char_count": len(answer_text),
            "answer_summary": AIService._compact_answer_for_llm(answer_text, limit=900),
            "key_sentences": key_sentences,
            "candidate_role_claims": role_sentences,
            "tech_terms": tech_terms,
            "result_or_metric_claims": metric_sentences,
            "pending_verification": unresolved_gaps,
            "score": evaluation.get("score"),
            "evaluation_mode": evaluation_mode,
            "evaluation_quality": evaluation_quality,
        }

    @classmethod
    def _update_interview_memory(
        cls,
        panel_snapshot: Optional[Dict[str, Any]],
        answer_memory: Dict[str, Any],
        evaluation: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        snapshot = dict(panel_snapshot or {})
        previous = snapshot.get("interview_memory") if isinstance(snapshot.get("interview_memory"), dict) else {}
        evaluation = evaluation or {}

        verified = [
            *(previous.get("verified_evidence") or []),
            *(answer_memory.get("candidate_role_claims") or []),
            *(answer_memory.get("result_or_metric_claims") or []),
        ]
        pending = [
            *(previous.get("pending_claims") or []),
            *(answer_memory.get("pending_verification") or []),
            *((evaluation.get("unresolved_gaps") or [])),
        ]
        recurring = [
            *(previous.get("recurring_gaps") or []),
            *((evaluation.get("gaps") or [])),
        ]
        next_targets = [
            *(previous.get("next_targets") or []),
            (evaluation.get("next_best_followup") or {}).get("target_gap")
            if isinstance(evaluation.get("next_best_followup"), dict)
            else None,
            evaluation.get("next_focus"),
        ]
        recent_rounds = [*(previous.get("recent_rounds") or []), answer_memory][-2:]
        memory = {
            "version": "interview_memory_v1",
            "verified_evidence": cls._unique_strings(verified, limit=8),
            "pending_claims": cls._unique_strings(pending, limit=8),
            "recurring_gaps": cls._unique_strings(recurring, limit=6),
            "next_targets": cls._unique_strings(next_targets, limit=5),
            "recent_rounds": recent_rounds,
        }
        snapshot["interview_memory"] = memory
        return snapshot

    @classmethod
    def _rebuild_interview_memory_from_questions(
        cls,
        panel_snapshot: Optional[Dict[str, Any]],
        questions: List[Dict[str, Any]],
        *,
        before_index: Optional[int] = None,
    ) -> Dict[str, Any]:
        snapshot = dict(panel_snapshot or {})
        snapshot.pop("interview_memory", None)
        for index, item in enumerate(questions or []):
            if before_index is not None and index >= before_index:
                break
            if not isinstance(item, dict):
                continue
            answer_memory = item.get("answer_memory")
            if not isinstance(answer_memory, dict):
                continue
            evaluation = item.get("evaluation") if isinstance(item.get("evaluation"), dict) else {}
            snapshot = cls._update_interview_memory(snapshot, answer_memory, evaluation)
        return snapshot

    @classmethod
    def _sync_completed_report_scores(cls, interview: Interview, questions: List[Dict[str, Any]]) -> None:
        scored_values = [
            float(item.get("score"))
            for item in questions
            if isinstance(item, dict) and item.get("score") is not None
        ]
        overall = round(sum(scored_values) / len(scored_values), 1) if scored_values else 0
        interview.overall_score = Decimal(str(overall))
        report_signals = cls._build_report_signals(questions)
        report: Dict[str, Any] = {}
        if interview.report:
            try:
                report = json.loads(interview.report)
            except json.JSONDecodeError:
                report = cls._fallback_report_from_signals(
                    report_signals=report_signals,
                    reason="stored_report_invalid_after_reevaluation",
                    detail="重评后发现历史报告 JSON 损坏，已基于最新题目分数返回基础报告。",
                )
        report = cls._merge_report_defaults(
            report=report,
            report_signals=report_signals,
            interview_mode=interview.interview_mode,
        )
        report["question_scores"] = cls._build_question_scores(questions)
        report["overall_score"] = overall
        report["report_status"] = "score_updated_after_reevaluation"
        report["report_refresh_status"] = "score_updated_after_reevaluation"
        report["report_diagnostics"] = [
            *(report.get("report_diagnostics") or []),
            {
                "reason": "score_updated_after_reevaluation",
                "detail": "本报告的题目分数和总分已按重评结果同步；文本总结可按需重新生成。",
            },
        ]
        interview.report = json.dumps(report, ensure_ascii=False)

    @classmethod
    def _build_deterministic_answer_evaluation_fallback(
        cls,
        *,
        question: str,
        answer: str,
        question_meta: Optional[Dict[str, Any]],
        reason: str,
        exc: Exception,
    ) -> Dict[str, Any]:
        answer_text = str(answer or "").strip()
        target_gap = str((question_meta or {}).get("question_target_gap") or "").strip()
        target_evidence = cls._unique_strings(
            (question_meta or {}).get("question_target_evidence") or [],
            limit=4,
        )
        base_score = 5.0
        if len(answer_text) >= 260:
            base_score += 0.8
        elif len(answer_text) >= 100:
            base_score += 0.4
        elif len(answer_text) < 30:
            base_score -= 0.6
        if re.search(r"(我|本人|主导|负责|设计|实现|优化|排查|上线|复盘|指标|结果|用户|性能)", answer_text):
            base_score += 0.4
        score = round(max(4.0, min(base_score, 6.5)), 1)
        followup_question = "请继续补充一个具体例子，按背景、你的职责、采取的行动、最终结果和复盘改进展开。"
        if target_gap:
            followup_question = f"围绕“{target_gap}”，请补充一个具体例子，说明你的职责、行动、结果和复盘。"
        if reason == "answer_evaluation_timeout":
            feedback = (
                "本轮回答已完整记录。高质量评分超过时间预算，系统先给出保守兜底评分；"
                "你可以继续答题，也可以稍后在评分记录中重试本轮高质量评分。"
            )
        else:
            feedback = (
                "本轮回答已完整记录。模型结构化评分结果暂未通过校验，系统先给出保守兜底评分；"
                "你可以继续答题，也可以稍后在评分记录中重试本轮高质量评分。"
            )
        return {
            "score": score,
            "feedback": feedback,
            "follow_up": True,
            "strengths": ["回答已完成记录，可继续进入下一题。"],
            "gaps": [target_gap or "仍需补充更具体的职责、行动和结果证据。"],
            "unresolved_gaps": [target_gap or "具体职责、行动过程、结果指标仍需进一步验证。"],
            "rubric_checklist": [
                {
                    "criterion": "完整提交本轮回答并围绕题目作答",
                    "status": "covered" if len(answer_text) >= 30 else "partial",
                    "evidence": f"已记录 {len(answer_text)} 字回答。",
                },
                {
                    "criterion": target_gap or "补充个人主导职责、关键取舍与量化结果",
                    "status": "missed",
                    "evidence": "高质量评分暂由保守兜底接管，建议稍后重试评分或针对本题重练。",
                },
            ],
            "covered_points": ["回答已完成记录，可继续或针对本题重练。"],
            "missed_points": [target_gap or "仍需补充更具体的职责、行动和量化结果证据。"],
            "actionable_tip": f"重练建议：围绕“{target_gap or '核心经历'}”补全你的个人角色、关键决策与可验证指标。",
            "next_focus": target_gap or "补充可验证项目证据",
            "selected_followups": [followup_question],
            "evidence_strength_delta": [],
            "claim_confidence_change": [],
            "next_best_followup": {
                "question": followup_question,
                "reason": "结构化评分兜底后，优先追问可验证事实链。",
                "target_gap": target_gap or "可验证项目证据",
                "target_evidence": target_evidence,
                "evidence_source_ids": (question_meta or {}).get("question_target_evidence_ids") or [],
                "evidence_source_summary": target_evidence,
            },
            "metadata": {
                "evaluation_fallback": True,
                "fallback_reason": reason,
                "parser_error_class": exc.__class__.__name__,
                "question_preview_hash": sha256(str(question or "").encode("utf-8")).hexdigest()[:12],
            },
        }

    @classmethod
    async def _evaluate_round(
        cls,
        interview_mode: str,
        question: str,
        answer: str,
        resume_context: Dict[str, Any],
        chat_history: List[Dict[str, Any]],
        knowledge_base: Optional[Dict[str, Any]],
        question_meta: Dict[str, Any],
        panel_snapshot: Optional[Dict[str, Any]],
        ai_config: Optional[Dict[str, Any]],
    ) -> tuple[str, Dict[str, Any]]:
        evaluation_mode = interview_mode
        try:
            if interview_mode == "panel":
                evaluation = await cls._await_answer_evaluation(
                    AIService.evaluate_answer_with_panel(
                        question=question,
                        answer=answer,
                        resume_context=resume_context,
                        chat_history=chat_history,
                        knowledge_base=knowledge_base,
                        question_meta=question_meta,
                        panel_snapshot=panel_snapshot,
                        ai_config=ai_config,
                    )
                )
            else:
                evaluation = await cls._await_answer_evaluation(
                    AIService.evaluate_answer(
                        question=question,
                        answer=answer,
                        resume_context=resume_context,
                        chat_history=chat_history,
                        knowledge_base=knowledge_base,
                        question_meta=question_meta,
                        ai_config=ai_config,
                    )
                )
        except Exception as exc:
            if not cls._is_recoverable_evaluation_error(exc):
                raise
            if interview_mode != "panel":
                logger.warning("Single evaluation JSON failed, using deterministic fallback: %s", exc)
                return "deterministic_fallback", cls._build_deterministic_answer_evaluation_fallback(
                    question=question,
                    answer=answer,
                    question_meta=question_meta,
                    reason=cls._evaluation_fallback_reason(exc),
                    exc=exc,
                )
            logger.warning("Panel evaluation JSON failed, fallback to single mode: %s", exc)
            try:
                evaluation_mode = "single_fallback"
                evaluation = await cls._await_answer_evaluation(
                    AIService.evaluate_answer(
                        question=question,
                        answer=answer,
                        resume_context=resume_context,
                        chat_history=chat_history,
                        knowledge_base=knowledge_base,
                        question_meta=question_meta,
                        ai_config=ai_config,
                    )
                )
            except Exception as single_exc:
                if not cls._is_recoverable_evaluation_error(single_exc):
                    raise
                logger.warning("Single fallback evaluation JSON failed, using deterministic fallback: %s", single_exc)
                evaluation_mode = "deterministic_fallback"
                evaluation = cls._build_deterministic_answer_evaluation_fallback(
                    question=question,
                    answer=answer,
                    question_meta=question_meta,
                    reason=cls._evaluation_fallback_reason(
                        single_exc,
                        default="panel_and_single_evaluation_json_malformed",
                    ),
                    exc=single_exc,
                )
        return evaluation_mode, evaluation

    @classmethod
    def _build_report_signals(cls, questions: List[Dict]) -> Dict:
        gap_counter: Counter = Counter()
        strength_counter: Counter = Counter()
        slice_ids: List[int] = []
        training_priorities: List[str] = []
        panel_notes: Dict[str, List[str]] = {}
        evidence_summary: List[str] = []
        followup_loop_summary: List[str] = []
        claim_confidence_summary: List[str] = []
        grounding_counts: Counter = Counter()
        grounding_warnings: List[str] = []
        low_confidence_slice_ids: List[int] = []
        evidence_question_count = 0

        for question in questions:
            evaluation = question.get("evaluation") or {}
            unresolved_gaps = cls._unique_strings(
                [
                    *(evaluation.get("unresolved_gaps") or []),
                    *(evaluation.get("gaps") or []),
                ],
                limit=5,
            )
            for item in unresolved_gaps:
                text = str(item).strip()
                if text:
                    gap_counter[text] += 1
            for item in evaluation.get("strengths") or []:
                text = str(item).strip()
                if text:
                    strength_counter[text] += 1
            for item in evaluation.get("evidence_strength_delta") or []:
                if not isinstance(item, dict):
                    continue
                evidence_text = str(item.get("evidence") or "").strip()
                delta = str(item.get("delta") or "").strip()
                reason = str(item.get("reason") or "").strip()
                if evidence_text and delta in {"strengthened", "increased"}:
                    strength_counter[evidence_text] += 1
                elif evidence_text and delta in {"weakened", "insufficient"}:
                    gap_counter[evidence_text] += 1
                if evidence_text:
                    summary_text = f"{evidence_text}：{delta or 'unchanged'}"
                    if reason:
                        summary_text = f"{summary_text}（{reason}）"
                    if summary_text not in followup_loop_summary:
                        followup_loop_summary.append(summary_text)
            for item in evaluation.get("claim_confidence_change") or []:
                if not isinstance(item, dict):
                    continue
                claim = str(item.get("claim") or "").strip()
                if not claim:
                    continue
                if (
                    AIService._is_role_reference_text(
                        item.get("source"),
                        claim,
                        item.get("reason"),
                    )
                    or (
                        bool(item.get("role_requirement_source_ids"))
                        and not bool(item.get("evidence_ids"))
                    )
                ):
                    continue
                before_level = str(item.get("from_level") or "").strip()
                after_level = str(item.get("to_level") or "").strip()
                reason = str(item.get("reason") or "").strip()
                summary_text = f"“{claim}”置信度 {before_level or '-'} -> {after_level or '-'}"
                if reason:
                    summary_text = f"{summary_text}（{reason}）"
                if summary_text not in claim_confidence_summary:
                    claim_confidence_summary.append(summary_text)
            next_focus = str(evaluation.get("next_focus") or "").strip()
            if next_focus:
                training_priorities.append(next_focus)
            next_best_followup = evaluation.get("next_best_followup") or {}
            if isinstance(next_best_followup, dict):
                if next_best_followup.get("target_gap"):
                    training_priorities.append(str(next_best_followup.get("target_gap")).strip())
                followup_reason = str(next_best_followup.get("reason") or "").strip()
                followup_question = str(next_best_followup.get("question") or "").strip()
                if followup_question:
                    summary_text = f"建议继续追问：{followup_question}"
                    if followup_reason:
                        summary_text = f"{summary_text}（{followup_reason}）"
                    if summary_text not in followup_loop_summary:
                        followup_loop_summary.append(summary_text)

            for value in question.get("used_slice_ids") or []:
                try:
                    slice_id = int(value)
                except (TypeError, ValueError):
                    continue
                if slice_id not in slice_ids:
                    slice_ids.append(slice_id)

            question_evidence_summary = cls._unique_strings(
                question.get("evidence_summary") or [],
                limit=3,
            )
            if question_evidence_summary:
                evidence_question_count += 1
                for item in question_evidence_summary:
                    if item not in evidence_summary:
                        evidence_summary.append(item)
            grounding_summary = cls._grounding_confidence_summary(
                question.get("selected_slices") or []
            )
            for level, count in (grounding_summary.get("counts") or {}).items():
                if count:
                    grounding_counts[level] += count
            for warning in grounding_summary.get("warnings") or []:
                if warning not in grounding_warnings:
                    grounding_warnings.append(warning)
            for slice_id in grounding_summary.get("low_confidence_slice_ids") or []:
                if slice_id not in low_confidence_slice_ids:
                    low_confidence_slice_ids.append(slice_id)

            for item in evaluation.get("panel_views") or []:
                if not isinstance(item, dict):
                    continue
                role = str(item.get("role") or "").strip()
                summary = str(item.get("summary") or "").strip()
                if role and summary:
                    panel_notes.setdefault(role, []).append(summary)

        panel_summary = []
        for role, summaries in panel_notes.items():
            panel_summary.append(
                {
                    "role": role,
                    "title": PANEL_ROLE_TITLES.get(role, role),
                    "summary": " ".join(cls._unique_strings(summaries, limit=3)),
                }
            )

        return {
            "common_gaps": [item for item, _ in gap_counter.most_common(5)],
            "common_strengths": [item for item, _ in strength_counter.most_common(5)],
            "training_priorities": cls._unique_strings(
                [*training_priorities, *[item for item, _ in gap_counter.most_common(3)]],
                limit=5,
            ),
            "panel_summary": panel_summary,
            "retrieved_slice_ids": slice_ids,
            "evidence_summary": evidence_summary[:6],
            "followup_loop_summary": followup_loop_summary[:6],
            "claim_confidence_summary": claim_confidence_summary[:6],
            "grounding_confidence_summary": {
                "counts": dict(grounding_counts),
                "warnings": grounding_warnings[:6],
                "low_confidence_slice_ids": low_confidence_slice_ids[:6],
            },
            "evidence_stats": {
                "questions_with_evidence": evidence_question_count,
                "total_questions": len(questions),
                "retrieved_slice_count": len(slice_ids),
            },
        }

    @classmethod
    def _merge_report_defaults(
        cls,
        report: Dict,
        report_signals: Dict,
        interview_mode: str,
    ) -> Dict:
        diagnostics: List[Dict[str, Any]] = []
        if isinstance(report, dict):
            merged = dict(report or {})
        else:
            logger.warning("Report payload is not an object: %s", type(report).__name__)
            merged = cls._fallback_report_from_signals(
                report_signals=report_signals,
                reason="invalid_report_payload_type",
                detail=f"报告生成返回 {type(report).__name__}，已使用面试记录生成基础报告。",
            )
            diagnostics.extend(merged.pop("report_diagnostics", []))
        if not merged.get("weaknesses") and report_signals.get("common_gaps"):
            merged["weaknesses"] = report_signals["common_gaps"]
        if not merged.get("strengths") and report_signals.get("common_strengths"):
            merged["strengths"] = report_signals["common_strengths"]
        if not merged.get("training_priorities") and report_signals.get("training_priorities"):
            merged["training_priorities"] = report_signals["training_priorities"]
        if not merged.get("common_gaps") and report_signals.get("common_gaps"):
            merged["common_gaps"] = report_signals["common_gaps"]
        if not merged.get("common_strengths") and report_signals.get("common_strengths"):
            merged["common_strengths"] = report_signals["common_strengths"]
        if interview_mode == "panel" and not merged.get("panel_summary") and report_signals.get("panel_summary"):
            merged["panel_summary"] = report_signals["panel_summary"]
        if not merged.get("evidence_summary") and report_signals.get("evidence_summary"):
            merged["evidence_summary"] = report_signals["evidence_summary"]
        if not merged.get("followup_loop_summary") and report_signals.get("followup_loop_summary"):
            merged["followup_loop_summary"] = report_signals["followup_loop_summary"]
        if not merged.get("claim_confidence_summary") and report_signals.get("claim_confidence_summary"):
            merged["claim_confidence_summary"] = report_signals["claim_confidence_summary"]
        if not merged.get("grounding_confidence_summary") and report_signals.get("grounding_confidence_summary"):
            merged["grounding_confidence_summary"] = report_signals["grounding_confidence_summary"]
        if not merged.get("evidence_stats") and report_signals.get("evidence_stats"):
            merged["evidence_stats"] = report_signals["evidence_stats"]
        if diagnostics:
            merged["report_diagnostics"] = [
                *(merged.get("report_diagnostics") or []),
                *diagnostics,
            ]
        return merged

    @classmethod
    def _fallback_report_from_signals(
        cls,
        report_signals: Optional[Dict],
        reason: str,
        detail: str = "",
    ) -> Dict[str, Any]:
        signals = report_signals or {}
        common_gaps = signals.get("common_gaps") or []
        common_strengths = signals.get("common_strengths") or []
        training_priorities = signals.get("training_priorities") or []
        evidence_summary = signals.get("evidence_summary") or []
        return {
            "summary": "报告生成服务返回异常，系统已基于本次面试记录、评分和证据信号生成基础报告。",
            "strengths": common_strengths[:6],
            "weaknesses": common_gaps[:6],
            "suggestions": (training_priorities or common_gaps or ["围绕本次面试暴露的薄弱点继续补充可验证案例。"])[:6],
            "hire_recommendation": "建议结合人工复核和后续训练结果再判断。",
            "training_priorities": training_priorities[:6],
            "common_gaps": common_gaps[:6],
            "common_strengths": common_strengths[:6],
            "evidence_summary": evidence_summary[:6],
            "followup_loop_summary": signals.get("followup_loop_summary") or [],
            "claim_confidence_summary": signals.get("claim_confidence_summary") or [],
            "grounding_confidence_summary": signals.get("grounding_confidence_summary") or {},
            "evidence_stats": signals.get("evidence_stats") or {},
            "report_diagnostics": [
                {
                    "reason": reason,
                    "detail": detail or "报告生成异常，已启用基础报告兜底。",
                }
            ],
        }
