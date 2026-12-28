import asyncio
from datetime import datetime, timezone
import json
import logging
import re
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import delete as sql_delete
from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.privacy import DATA_CONTRIBUTION_CONSENT_VERSION
from app.exceptions.http_exceptions import NotFoundError, ValidationError
from app.models.interview import Interview
from app.models.interview_message import InterviewMessage
from app.models.position_knowledge_base import PositionKnowledgeBase
from app.models.resume import Resume
from app.models.user import User
from app.services.client.ai_service import AIService
from app.services.client.position_knowledge_base_slice_service import (
    position_knowledge_base_slice_service,
)
from app.services.client.resume_evaluation_snapshot import (
    ensure_resume_evaluation_snapshot,
    matching_metrics_from_payload,
)
from app.services.client.privacy_consent_service import privacy_consent_service
from app.services.client.interview.context import InterviewContextMixin
from app.services.client.interview.question_plan import QuestionPlanMixin
from app.services.client.interview.public_text import PublicTextMixin
from app.services.client.interview.questions import QuestionBuilderMixin
from app.services.client.interview.evaluation import AnswerEvaluationMixin
from app.services.client.interview.training_samples import TrainingSampleMixin
from app.services.client.interview.datasets import DatasetExportMixin
from app.services.client.interview.constants import (
    USER_DELETED_COMPLETED_INTERVIEW_REASON,
    START_PANEL_QUESTION_TIMEOUT_SECONDS,
    ANSWER_REPORT_TIMEOUT_SECONDS,
    ANSWER_STREAM_TOTAL_TIMEOUT_SECONDS,
    ANSWER_STREAM_HEARTBEAT_SECONDS,
    START_INTERVIEW_DB_ERROR_MESSAGE,
    QUESTION_TEMPLATES,
)

__all__ = ['InterviewService', 'interview_service', 'QUESTION_TEMPLATES']

logger = logging.getLogger(__name__)


class InterviewService(
    InterviewContextMixin,
    QuestionPlanMixin,
    PublicTextMixin,
    QuestionBuilderMixin,
    AnswerEvaluationMixin,
    TrainingSampleMixin,
    DatasetExportMixin,
):
    """Interview orchestration: start, answer (sync and streaming), report and deletion.

    Helpers live in the mixins under ``app.services.client.interview``; every method
    is a classmethod and calls siblings through ``cls`` so tests can patch the class.
    """

    @classmethod
    def _chunk_text(cls, text: str, chunk_size: int = 28) -> List[str]:
        content = text or ""
        if not content:
            return [""]
        return [content[i:i + chunk_size] for i in range(0, len(content), chunk_size)]

    @classmethod
    async def _resolve_knowledge_base(
        cls,
        db: AsyncSession,
        user_id: int,
        target_position: str,
        knowledge_base_id: Optional[int] = None,
    ) -> Optional[Dict]:
        if knowledge_base_id:
            result = await db.execute(
                select(PositionKnowledgeBase).where(
                    PositionKnowledgeBase.id == knowledge_base_id,
                    or_(
                        PositionKnowledgeBase.user_id == user_id,
                        PositionKnowledgeBase.scope == "public",
                    ),
                )
            )
            knowledge_base = result.scalar_one_or_none()
            if not knowledge_base:
                raise NotFoundError(message="岗位知识库不存在")
            if not knowledge_base.is_active:
                raise ValidationError(message="所选岗位知识库已停用，请重新选择")
        else:
            normalized_target = (target_position or "").strip()
            if not normalized_target:
                return None
            result = await db.execute(
                select(PositionKnowledgeBase)
                .where(
                    PositionKnowledgeBase.user_id == user_id,
                    PositionKnowledgeBase.scope == "private",
                    PositionKnowledgeBase.is_active.is_(True),
                    PositionKnowledgeBase.target_position.ilike(f"%{normalized_target}%"),
                )
                .order_by(PositionKnowledgeBase.updated_at.desc())
            )
            knowledge_base = result.scalars().first()
            if not knowledge_base:
                result = await db.execute(
                    select(PositionKnowledgeBase)
                    .where(
                        PositionKnowledgeBase.scope == "public",
                        PositionKnowledgeBase.is_active.is_(True),
                        PositionKnowledgeBase.target_position.ilike(f"%{normalized_target}%"),
                    )
                    .order_by(PositionKnowledgeBase.updated_at.desc())
                )
                knowledge_base = result.scalars().first()

        payload = cls._serialize_knowledge_base(knowledge_base)
        if not payload:
            return None
        try:
            slices = await position_knowledge_base_slice_service.list_for_knowledge_base(db, knowledge_base.id)
            payload["slices"] = [cls._compact_slice(item) for item in slices]
            payload["slice_count"] = len(payload["slices"])
            payload["routing_strategy"] = (
                "structured_slice_routing_v1" if payload["slices"] else "full_text_fallback"
            )
        except Exception as exc:
            logger.warning("Knowledge slice loading failed for knowledge_base=%s: %s", knowledge_base.id, exc)
            payload["slices"] = []
            payload["slice_count"] = 0
            payload["routing_strategy"] = "full_text_fallback"
        return payload

    @classmethod
    async def start_interview(
        cls,
        db: AsyncSession,
        user_id: int,
        resume_id: int,
        target_position: str,
        knowledge_base_id: Optional[int],
        difficulty: str,
        total_questions: int,
        multi_interviewer_enabled: bool = False,
        ai_config: Optional[Dict] = None,
        data_contribution_consent: Optional[bool] = None,
        privacy_consent_snapshot: Optional[Dict[str, Any]] = None,
    ) -> Dict:
        difficulty = cls._normalize_difficulty(difficulty)
        difficulty_profile = cls._public_difficulty_profile(difficulty)
        result = await db.execute(
            select(Resume).where(
                Resume.id == resume_id,
                Resume.user_id == user_id,
            )
        )
        resume = result.scalar_one_or_none()
        if not resume:
            raise NotFoundError(message="简历不存在")
        if resume.status != "completed":
            raise ValidationError(message="简历尚未解析完成")

        effective_data_consent = (
            bool(data_contribution_consent)
            if data_contribution_consent is not None
            else False
        )
        privacy_snapshot = (
            dict(privacy_consent_snapshot)
            if isinstance(privacy_consent_snapshot, dict)
            else {}
        )
        privacy_snapshot.update(
            {
                "source": "interview_start",
                "data_contribution_consent": effective_data_consent,
                "captured_at": datetime.now(timezone.utc).isoformat(),
            }
        )

        parsed_resume = cls._load_resume_payload(resume)
        resume_analysis = ensure_resume_evaluation_snapshot(
            cls._load_resume_analysis_payload(resume),
            target_position=target_position or resume.target_position,
        )
        matching_metrics = matching_metrics_from_payload(resume_analysis)
        knowledge_base_context = await cls._resolve_knowledge_base(
            db=db,
            user_id=user_id,
            target_position=target_position,
            knowledge_base_id=knowledge_base_id,
        )
        question_plan = cls._route_question_plan(
            question_plan=cls._build_question_plan(total_questions, difficulty),
            knowledge_base=knowledge_base_context,
            parsed_resume=parsed_resume,
            target_position=target_position,
            difficulty=difficulty,
            matching_metrics=matching_metrics,
        )
        resume_evidence = cls._load_resume_evidence(resume)
        interview_mode = "panel" if multi_interviewer_enabled else "single"
        if interview_mode == "panel":
            interview_blueprint = AIService.build_interview_blueprint_fallback(
                parsed_resume=parsed_resume,
                target_position=target_position,
                resume_evidence=resume_evidence,
                knowledge_base=knowledge_base_context,
                question_plan=question_plan,
            )
        else:
            try:
                interview_blueprint = await AIService.extract_interview_blueprint(
                    parsed_resume=parsed_resume,
                    target_position=target_position,
                    resume_evidence=resume_evidence,
                    knowledge_base=knowledge_base_context,
                    question_plan=question_plan,
                    ai_config=ai_config,
                )
            except ValidationError as exc:
                raise ValidationError(
                    message=cls._format_start_interview_error(exc.detail)
                ) from exc
            except Exception as exc:
                logger.warning("Interview blueprint generation failed, using fallback: %s", exc)
                interview_blueprint = AIService.build_interview_blueprint_fallback(
                    parsed_resume=parsed_resume,
                    target_position=target_position,
                    resume_evidence=resume_evidence,
                    knowledge_base=knowledge_base_context,
                    question_plan=question_plan,
                )
        question_plan = cls._apply_blueprint_to_question_plan(
            question_plan=question_plan,
            interview_blueprint=interview_blueprint,
        )

        panel_snapshot = cls._build_panel_snapshot(interview_mode)
        if interview_blueprint:
            panel_snapshot["interview_blueprint"] = interview_blueprint

        if interview_mode == "panel":
            try:
                panel_payload = await asyncio.wait_for(
                    AIService.generate_panel_questions(
                        parsed_resume=parsed_resume,
                        target_position=target_position,
                        difficulty=difficulty,
                        count=total_questions,
                        question_plan=question_plan,
                        knowledge_base=knowledge_base_context,
                        panel_snapshot=panel_snapshot,
                        interview_blueprint=interview_blueprint,
                        ai_config=ai_config,
                        allow_json_repair=False,
                    ),
                    timeout=START_PANEL_QUESTION_TIMEOUT_SECONDS,
                )
                if panel_payload.get("moderator_style"):
                    panel_snapshot["moderator_style"] = panel_payload["moderator_style"]
                if panel_payload.get("metadata"):
                    panel_snapshot["structured_output"] = {
                        "version": panel_payload["metadata"].get("version"),
                        "retrieved_slice_ids": panel_payload["metadata"].get("retrieved_slice_ids") or [],
                    }
                if panel_payload.get("moderator", {}).get("reasoning_summary"):
                    panel_snapshot["moderator_reasoning_summary"] = panel_payload["moderator"]["reasoning_summary"]
                questions = cls._normalize_questions(
                    raw_questions=panel_payload.get("questions") or [],
                    question_plan=question_plan,
                    interview_mode="panel",
                )
                cls._set_panel_generation_metadata(
                    panel_snapshot,
                    generation_strategy="llm_panel_start",
                    panel_status="active",
                )
            except ValidationError as exc:
                if not cls._is_question_generation_validation_error(exc):
                    raise ValidationError(
                        message=cls._format_start_interview_error(exc.detail)
                    ) from exc
                logger.warning("Panel question generation returned invalid payload, using deterministic fallback: %s", exc)
                raw_questions = cls._build_deterministic_question_fallback(
                    question_plan=question_plan,
                    parsed_resume=parsed_resume,
                    target_position=target_position,
                    total_questions=total_questions,
                    fallback_reason="panel_question_generation_invalid",
                )
                questions = cls._normalize_questions(
                    raw_questions=raw_questions,
                    question_plan=question_plan,
                    interview_mode="panel",
                )
                cls._set_panel_generation_metadata(
                    panel_snapshot,
                    generation_strategy="deterministic_start_fallback",
                    panel_status="active_fallback",
                    fallback_reason="panel_question_generation_invalid",
                )
            except asyncio.TimeoutError:
                logger.warning("Panel question generation timed out, using deterministic fallback")
                raw_questions = cls._build_deterministic_question_fallback(
                    question_plan=question_plan,
                    parsed_resume=parsed_resume,
                    target_position=target_position,
                    total_questions=total_questions,
                    fallback_reason="panel_question_generation_timeout",
                )
                questions = cls._normalize_questions(
                    raw_questions=raw_questions,
                    question_plan=question_plan,
                    interview_mode="panel",
                )
                cls._set_panel_generation_metadata(
                    panel_snapshot,
                    generation_strategy="deterministic_start_fallback",
                    panel_status="active_fallback",
                    fallback_reason="panel_question_generation_timeout",
                )
            except Exception as exc:
                logger.warning("Panel question generation failed, using deterministic fallback: %s", exc)
                raw_questions = cls._build_deterministic_question_fallback(
                    question_plan=question_plan,
                    parsed_resume=parsed_resume,
                    target_position=target_position,
                    total_questions=total_questions,
                    fallback_reason="panel_question_generation_failed",
                )
                questions = cls._normalize_questions(
                    raw_questions=raw_questions,
                    question_plan=question_plan,
                    interview_mode="panel",
                )
                cls._set_panel_generation_metadata(
                    panel_snapshot,
                    generation_strategy="deterministic_start_fallback",
                    panel_status="active_fallback",
                    fallback_reason="panel_question_generation_failed",
                )
        else:
            try:
                raw_questions = await AIService.generate_questions(
                    parsed_resume=parsed_resume,
                    target_position=target_position,
                    difficulty=difficulty,
                    count=total_questions,
                    knowledge_base=knowledge_base_context,
                    question_plan=question_plan,
                    interview_blueprint=interview_blueprint,
                    ai_config=ai_config,
                )
                questions = cls._normalize_questions(
                    raw_questions=raw_questions,
                    question_plan=question_plan,
                    interview_mode="single",
                )
                cls._set_panel_generation_metadata(
                    panel_snapshot,
                    generation_strategy="llm_single_start",
                    panel_status="single_active",
                )
            except ValidationError as exc:
                if not cls._is_question_generation_validation_error(exc):
                    raise ValidationError(
                        message=cls._format_start_interview_error(exc.detail)
                    ) from exc
                logger.warning("Question generation returned invalid payload, using deterministic fallback: %s", exc)
                raw_questions = cls._build_deterministic_question_fallback(
                    question_plan=question_plan,
                    parsed_resume=parsed_resume,
                    target_position=target_position,
                    total_questions=total_questions,
                )
                questions = cls._normalize_questions(
                    raw_questions=raw_questions,
                    question_plan=question_plan,
                    interview_mode="single",
                )
                cls._set_panel_generation_metadata(
                    panel_snapshot,
                    generation_strategy="deterministic_start_fallback",
                    panel_status="single_fallback",
                    fallback_reason="question_generation_failed",
                )
            except Exception as exc:
                logger.exception("Question generation failed, using deterministic fallback: %s", exc)
                raw_questions = cls._build_deterministic_question_fallback(
                    question_plan=question_plan,
                    parsed_resume=parsed_resume,
                    target_position=target_position,
                    total_questions=total_questions,
                )
                questions = cls._normalize_questions(
                    raw_questions=raw_questions,
                    question_plan=question_plan,
                    interview_mode="single",
                )
                panel_snapshot = cls._build_panel_snapshot(
                    mode="single",
                    requested_panel=False,
                    fallback_reason="question_generation_failed",
                )
                if interview_blueprint:
                    panel_snapshot["interview_blueprint"] = interview_blueprint
                cls._set_panel_generation_metadata(
                    panel_snapshot,
                    generation_strategy="deterministic_start_fallback",
                    panel_status="single_fallback",
                    fallback_reason="question_generation_failed",
                )

        runtime_snapshot = cls._sanitize_ai_runtime_config(ai_config)
        if runtime_snapshot:
            panel_snapshot["ai_runtime"] = runtime_snapshot

        questions = cls._serialize_questions(questions)
        interview = Interview(
            user_id=user_id,
            resume_id=resume_id,
            knowledge_base_id=knowledge_base_context["id"] if knowledge_base_context else None,
            target_position=target_position,
            difficulty=difficulty,
            total_questions=total_questions,
            current_question_index=0,
            interview_mode=interview_mode,
            questions_data=questions,
            knowledge_base_snapshot=knowledge_base_context,
            panel_snapshot=panel_snapshot,
            status="in_progress",
            data_contribution_consent=effective_data_consent,
            privacy_consent_snapshot=privacy_snapshot,
        )
        db.add(interview)
        try:
            await db.commit()
            await db.refresh(interview)
        except SQLAlchemyError as exc:
            await db.rollback()
            logger.exception("Start interview record creation failed: %s", exc)
            raise ValidationError(message=START_INTERVIEW_DB_ERROR_MESSAGE) from exc

        first_question = questions[0]["question"]
        db.add(
            InterviewMessage(
                interview_id=interview.id,
                role="interviewer",
                content=first_question,
                question_index=0,
            )
        )
        try:
            await db.commit()
        except SQLAlchemyError as exc:
            await db.rollback()
            logger.exception("Start interview first message creation failed: %s", exc)
            try:
                await db.execute(sql_delete(Interview).where(Interview.id == interview.id))
                await db.commit()
            except SQLAlchemyError as cleanup_exc:
                await db.rollback()
                logger.warning(
                    "Failed to clean incomplete interview after first message error: interview_id=%s error=%s",
                    interview.id,
                    cleanup_exc,
                )
            raise ValidationError(message=START_INTERVIEW_DB_ERROR_MESSAGE) from exc

        return {
            "interview_id": interview.id,
            "first_question": first_question,
            "question_index": 0,
            "total_questions": total_questions,
            "knowledge_base_title": knowledge_base_context["title"] if knowledge_base_context else None,
            "interview_mode": interview_mode,
            "difficulty_profile": difficulty_profile,
            "company_archetype": difficulty_profile["company_archetype"],
            "question_strategy_summary": difficulty_profile["question_strategy_summary"],
            "rubric_summary": difficulty_profile["rubric_summary"],
            "requested_interview_mode": "panel" if multi_interviewer_enabled else "single",
            "effective_interview_mode": interview_mode,
            "panel_status": panel_snapshot.get("panel_status")
            or (panel_snapshot.get("metadata") or {}).get("panel_status"),
            "fallback_reason": panel_snapshot.get("fallback_reason")
            or (panel_snapshot.get("metadata") or {}).get("fallback_reason"),
            "generation_strategy": (panel_snapshot.get("metadata") or {}).get("generation_strategy"),
            "training_focus": interview_blueprint.get("training_focus") or [],
            "high_risk_claims": cls._blueprint_claim_strings(interview_blueprint),
            "blueprint_evidence_summary": (
                (interview_blueprint.get("blueprint_evidence") or {}).get("resume_evidence_summary")
                or interview_blueprint.get("evidence_summary")
                or []
            ),
            "interview_blueprint": interview_blueprint,
            "data_contribution_consent": bool(interview.data_contribution_consent),
        }

    @classmethod
    async def submit_answer(
        cls,
        db: AsyncSession,
        user_id: int,
        interview_id: int,
        answer: str,
        question_index: Optional[int] = None,
        ai_config: Optional[Dict] = None,
    ) -> Dict:
        answer = str(answer or "").strip()
        if not answer:
            raise ValidationError(message="回答内容不能为空")

        if question_index is None:
            raise ValidationError(message="question_index is required to prevent stale answer submission")

        result = await db.execute(
            select(Interview).where(
                Interview.id == interview_id,
                Interview.user_id == user_id,
                Interview.user_deleted_at.is_(None),
            ).with_for_update()
        )
        interview = result.scalar_one_or_none()
        if not interview:
            raise NotFoundError(message="面试记录不存在")
        if interview.status == "completed":
            raise ValidationError(message="面试已结束")

        resume_result = await db.execute(select(Resume).where(Resume.id == interview.resume_id))
        resume = resume_result.scalar_one_or_none()
        if not resume:
            raise ValidationError(message="答题失败：关联简历不存在，请重新开始面试")
        try:
            parsed_resume = cls._load_resume_payload(resume)
        except ValidationError as exc:
            message = str(getattr(exc, "detail", "") or "关联简历解析结果异常，请重新上传简历或重新开始面试")
            message = message.replace("开始面试失败：", "答题失败：")
            raise ValidationError(message=message) from exc
        knowledge_base_context = interview.knowledge_base_snapshot or None

        messages_result = await db.execute(
            select(InterviewMessage)
            .where(InterviewMessage.interview_id == interview_id)
            .order_by(InterviewMessage.id)
        )
        messages = messages_result.scalars().all()
        chat_history = [{"role": item.role, "content": item.content} for item in messages]

        current_index = int(interview.current_question_index or 0)
        questions = cls._serialize_questions(getattr(interview, "questions_data", None) or [])
        if not questions:
            logger.warning("Submit answer failed: empty questions_data interview_id=%s", interview_id)
            raise ValidationError(message="面试题目状态异常，请重新开始面试")
        effective_total_questions = min(int(interview.total_questions or len(questions)), len(questions))
        if effective_total_questions <= 0:
            logger.warning("Submit answer failed: invalid total_questions interview_id=%s", interview_id)
            raise ValidationError(message="Interview question state is invalid; please restart the interview")
        if int(interview.total_questions or 0) != len(questions):
            logger.warning(
                "Submit answer using effective question count: interview_id=%s total_questions=%s questions_len=%s",
                interview_id,
                interview.total_questions,
                len(questions),
            )
        if current_index < 0 or current_index >= len(questions):
            logger.warning(
                "Submit answer failed: invalid current_question_index interview_id=%s index=%s total=%s",
                interview_id,
                current_index,
                len(questions),
            )
            raise ValidationError(message="面试进度状态异常，请刷新页面或重新开始面试")
        if int(question_index) != current_index:
            raise ValidationError(message="当前题目已更新，请刷新页面后继续作答")
        current_question_meta = dict(questions[current_index])
        current_question = str(current_question_meta.get("question") or "").strip()
        if not current_question:
            logger.warning("Submit answer failed: blank question interview_id=%s index=%s", interview_id, current_index)
            raise ValidationError(message="当前题目内容异常，请重新开始面试")
        panel_snapshot = interview.panel_snapshot if isinstance(interview.panel_snapshot, dict) else {}
        if isinstance(panel_snapshot.get("interview_memory"), dict):
            current_question_meta["interview_memory"] = panel_snapshot["interview_memory"]

        candidate_msg = InterviewMessage(
            interview_id=interview_id,
            role="candidate",
            content=answer,
            question_index=current_index,
        )
        db.add(candidate_msg)

        evaluation_mode, evaluation = await cls._evaluate_round(
            interview_mode=interview.interview_mode,
            question=current_question,
            answer=answer,
            resume_context=parsed_resume,
            chat_history=chat_history,
            knowledge_base=knowledge_base_context,
            question_meta=current_question_meta,
            panel_snapshot=interview.panel_snapshot,
            ai_config=ai_config,
        )
        evaluation = cls._sanitize_round_evaluation_public_fields(
            evaluation,
            fallback_question=current_question,
        )
        evaluation_metadata = evaluation.get("metadata") or {}

        score = float(evaluation.get("score", 5.0))
        feedback = (evaluation.get("feedback") or "").strip()
        if not feedback:
            feedback = "本轮回答已记录，建议进一步补充关键细节和落地场景。"

        candidate_msg.score = Decimal(str(score))
        candidate_msg.feedback = feedback[:500]
        evaluation_quality = cls._round_evaluation_quality(evaluation_mode, evaluation)
        evaluation_metadata["evaluation_quality"] = evaluation_quality
        evaluation["metadata"] = evaluation_metadata

        current_question_meta["used_slice_ids"] = (
            (evaluation.get("metadata") or {}).get("retrieved_slice_ids")
            or current_question_meta.get("used_slice_ids")
            or cls._question_slice_ids(current_question_meta)
        )
        current_question_meta["evidence_trace"] = cls._build_evidence_trace(
            current_question_meta.get("selected_slices") or [],
            used_slice_ids=current_question_meta.get("used_slice_ids") or [],
        )
        current_question_meta["evidence_summary"] = cls._build_evidence_summary(
            current_question_meta.get("selected_slices") or [],
            used_slice_ids=current_question_meta.get("used_slice_ids") or [],
        )
        current_question_meta.update(cls._derive_question_target_fields(current_question_meta))
        current_question_meta["selected_followups"] = (
            (evaluation.get("moderator") or {}).get("selected_followups")
            or evaluation.get("selected_followups")
            or current_question_meta.get("selected_followups")
            or []
        )
        if (evaluation.get("moderator") or {}).get("difficulty_hint"):
            current_question_meta["difficulty_hint"] = evaluation["moderator"]["difficulty_hint"]
        current_question_meta["answer"] = answer
        current_question_meta["score"] = score
        current_question_meta["feedback"] = feedback
        current_question_meta["evaluation"] = {
            **evaluation,
            "evaluation_mode": evaluation_mode,
            "evaluation_quality": evaluation_quality,
        }
        answer_memory = cls._build_answer_memory(
            question_index=current_index,
            question=current_question,
            answer=answer,
            question_meta=current_question_meta,
            evaluation=evaluation,
            evaluation_mode=evaluation_mode,
            evaluation_quality=evaluation_quality,
        )
        current_question_meta["answer_memory"] = answer_memory
        interview.panel_snapshot = cls._update_interview_memory(
            panel_snapshot,
            answer_memory,
            evaluation,
        )
        current_question_meta = cls._sanitize_question_public_fields(current_question_meta)
        questions[current_index] = current_question_meta

        next_index = current_index + 1
        is_finished = next_index >= effective_total_questions or next_index >= len(questions)
        response = {
            "score": score,
            "feedback": feedback,
            "question_index": current_index,
            "is_finished": is_finished,
            "next_question": None,
            "evidence_summary": current_question_meta.get("evidence_summary") or [],
            "used_slice_ids": current_question_meta.get("used_slice_ids") or [],
            "question_target_gap": current_question_meta.get("question_target_gap"),
            "question_target_evidence": current_question_meta.get("question_target_evidence") or [],
            "question_reason": current_question_meta.get("question_reason"),
            "evidence_strength_delta": evaluation.get("evidence_strength_delta") or [],
            "claim_confidence_change": evaluation.get("claim_confidence_change") or [],
            "unresolved_gaps": evaluation.get("unresolved_gaps") or [],
            "next_best_followup": evaluation.get("next_best_followup"),
            "evaluation_mode": evaluation_mode,
            "evaluation_quality": evaluation_quality,
            "fallback_reason": evaluation_metadata.get("fallback_reason"),
            "answer_memory_summary": answer_memory.get("answer_summary"),
            "interview_memory_version": (
                (interview.panel_snapshot or {}).get("interview_memory") or {}
            ).get("version"),
            "question_text": current_question,
            "rubric_checklist": evaluation.get("rubric_checklist") or [],
            "covered_points": evaluation.get("covered_points") or [],
            "missed_points": evaluation.get("missed_points") or [],
            "actionable_tip": evaluation.get("actionable_tip") or "",
            "redo_count": len(current_question_meta.get("redo_history") or []),
            "report_status": None,
        }

        if is_finished:
            completed_questions = questions[:effective_total_questions]
            interview.questions_data = cls._serialize_questions(completed_questions)
            interview.status = "completed"
            interview.current_question_index = next_index
            scored_values = [
                float(item.get("score"))
                for item in completed_questions
                if item.get("score") is not None
            ]
            overall = round(sum(scored_values) / len(scored_values), 1) if scored_values else 0
            interview.overall_score = Decimal(str(overall))

            qa_data = cls._build_qa_data(completed_questions)
            report_signals = cls._build_report_signals(completed_questions)
            report_diagnostics: List[Dict[str, Any]] = []
            report_status = "pending"
            report = cls._fallback_report_from_signals(
                report_signals=report_signals,
                reason="report_generation_pending",
                detail="面试已完成，报告正在生成；如生成超时，系统会保留基础报告供查看。",
            )
            interview.report = json.dumps(
                {
                    **cls._merge_report_defaults(
                        report=report,
                        report_signals=report_signals,
                        interview_mode=interview.interview_mode,
                    ),
                    "report_status": report_status,
                },
                ensure_ascii=False,
            )
            response["report_status"] = report_status
            await db.commit()
            try:
                if interview.interview_mode == "panel":
                    report = await asyncio.wait_for(
                        AIService.generate_panel_report(
                            parsed_resume=parsed_resume,
                            target_position=interview.target_position,
                            questions_and_scores=qa_data,
                            knowledge_base=knowledge_base_context,
                            panel_snapshot=interview.panel_snapshot,
                            report_signals=report_signals,
                            ai_config=ai_config,
                        ),
                        timeout=ANSWER_REPORT_TIMEOUT_SECONDS,
                    )
                else:
                    report = await asyncio.wait_for(
                        AIService.generate_report(
                            parsed_resume=parsed_resume,
                            target_position=interview.target_position,
                            questions_and_scores=qa_data,
                            knowledge_base=knowledge_base_context,
                            panel_snapshot=interview.panel_snapshot,
                            report_signals=report_signals,
                            ai_config=ai_config,
                        ),
                        timeout=ANSWER_REPORT_TIMEOUT_SECONDS,
                    )
                report_status = "ready"
            except Exception as exc:
                if isinstance(exc, asyncio.TimeoutError):
                    logger.warning("Primary report generation timed out, using diagnostic report")
                    report_status = "degraded_timeout"
                    report_diagnostics.append(
                        {
                            "reason": "primary_report_generation_timeout",
                            "detail": "报告生成超过时间预算，已使用面试记录生成基础报告。",
                        }
                    )
                    report = cls._fallback_report_from_signals(
                        report_signals=report_signals,
                        reason="report_generation_timeout",
                        detail="报告生成超过时间预算，已使用面试记录生成基础报告。",
                    )
                else:
                    logger.warning("Primary report generation failed, fallback to single report: %s", exc)
                    report_diagnostics.append(
                        {
                            "reason": "primary_report_generation_failed",
                            "detail": str(exc),
                        }
                    )
                    try:
                        report = await asyncio.wait_for(
                            AIService.generate_report(
                                parsed_resume=parsed_resume,
                                target_position=interview.target_position,
                                questions_and_scores=qa_data,
                                knowledge_base=knowledge_base_context,
                                panel_snapshot=interview.panel_snapshot,
                                report_signals=report_signals,
                                ai_config=ai_config,
                            ),
                            timeout=ANSWER_REPORT_TIMEOUT_SECONDS,
                        )
                        report_status = "single_report_fallback"
                        if isinstance(report, dict):
                            report["fallback_mode"] = "single_report_fallback"
                    except Exception as fallback_exc:
                        logger.warning("Fallback report generation failed, using diagnostic report: %s", fallback_exc)
                        report_status = "degraded_timeout" if isinstance(fallback_exc, asyncio.TimeoutError) else "degraded_error"
                        report_diagnostics.append(
                            {
                                "reason": "fallback_report_generation_failed",
                                "detail": str(fallback_exc),
                            }
                        )
                        report = cls._fallback_report_from_signals(
                            report_signals=report_signals,
                            reason="report_generation_unavailable",
                            detail="主报告和备用报告生成均失败，已使用面试记录生成基础报告。",
                        )

            report = cls._merge_report_defaults(
                report=report,
                report_signals=report_signals,
                interview_mode=interview.interview_mode,
            )
            if report_diagnostics:
                report["report_diagnostics"] = [
                    *(report.get("report_diagnostics") or []),
                    *report_diagnostics,
                ]
            resume_analysis = ensure_resume_evaluation_snapshot(
                cls._load_resume_analysis_payload(resume) if resume else {},
                target_position=interview.target_position,
            )
            if resume_analysis.get("matching_metrics") and not report.get("matching_metrics"):
                report["matching_metrics"] = resume_analysis["matching_metrics"]
            if resume_analysis.get("resume_evaluation_snapshot") and not report.get("resume_evaluation_snapshot"):
                report["resume_evaluation_snapshot"] = resume_analysis["resume_evaluation_snapshot"]
            if resume_analysis.get("ability_gap_profile") and not report.get("ability_gap_profile"):
                report["ability_gap_profile"] = resume_analysis["ability_gap_profile"]
            if resume_analysis.get("learning_plan") and not report.get("learning_plan"):
                report["learning_plan"] = resume_analysis["learning_plan"]
            report["question_scores"] = cls._build_question_scores(completed_questions)
            report["mode_label"] = (
                "内部多面试官协同 + 单主持人输出"
                if interview.interview_mode == "panel"
                else "单面试官模式"
            )
            report["report_status"] = report_status
            response["report_status"] = report_status
            interview.report = json.dumps(report, ensure_ascii=False)
        else:
            next_question_meta = dict(questions[next_index])
            if interview.interview_mode == "panel":
                next_question_meta = cls._apply_followup_to_next_question(
                    current_question_meta=current_question_meta,
                    next_question_meta=next_question_meta,
                    evaluation=evaluation,
                )
            next_question_meta = cls._reroute_question_slices(
                question_meta=next_question_meta,
                knowledge_base=knowledge_base_context,
                parsed_resume=parsed_resume,
                target_position=interview.target_position,
                difficulty=interview.difficulty,
                context_terms=cls._extract_weakness_terms(current_question_meta, evaluation),
            )
            questions[next_index] = next_question_meta
            interview.questions_data = cls._serialize_questions(questions)
            interview.current_question_index = next_index
            next_question = next_question_meta["question"]
            response["next_question"] = next_question
            response["next_question_target_gap"] = next_question_meta.get("question_target_gap")
            response["next_question_reason"] = next_question_meta.get("question_reason")
            db.add(
                InterviewMessage(
                    interview_id=interview_id,
                    role="interviewer",
                    content=next_question,
                    question_index=next_index,
                )
            )

        await db.commit()
        return response

    @classmethod
    async def reevaluate_answer(
        cls,
        db: AsyncSession,
        user_id: int,
        interview_id: int,
        question_index: int,
        ai_config: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        result = await db.execute(
            select(Interview).where(
                Interview.id == interview_id,
                Interview.user_id == user_id,
                Interview.user_deleted_at.is_(None),
            )
        )
        interview = result.scalar_one_or_none()
        if not interview:
            raise NotFoundError(message="面试记录不存在")

        questions = cls._serialize_questions(getattr(interview, "questions_data", None) or [])
        if question_index < 0 or question_index >= len(questions):
            raise ValidationError(message="题目序号不存在")
        question_meta = dict(questions[question_index])
        question = str(question_meta.get("question") or "").strip()
        if not question:
            raise ValidationError(message="题目内容异常，不能重新评分")

        messages_result = await db.execute(
            select(InterviewMessage)
            .where(InterviewMessage.interview_id == interview_id)
            .order_by(InterviewMessage.id)
        )
        messages = messages_result.scalars().all()
        candidate_msg = next(
            (
                item
                for item in reversed(messages)
                if item.role == "candidate"
                and item.question_index is not None
                and int(item.question_index) == int(question_index)
            ),
            None,
        )
        answer = str(question_meta.get("answer") or (candidate_msg.content if candidate_msg else "") or "").strip()
        if not answer:
            raise ValidationError(message="该题尚未保存候选人回答，不能重新评分")

        resume_result = await db.execute(
            select(Resume).where(Resume.id == interview.resume_id, Resume.user_id == user_id)
        )
        resume = resume_result.scalar_one_or_none()
        if not resume:
            raise ValidationError(message="关联简历不存在，不能重新评分")
        parsed_resume = cls._load_resume_payload(resume)
        knowledge_base_context = interview.knowledge_base_snapshot or None
        interview_mode = interview.interview_mode
        chat_history = [
            {"role": item.role, "content": item.content}
            for item in messages
            if item.id <= (candidate_msg.id if candidate_msg else 10**18)
        ]
        panel_snapshot = interview.panel_snapshot if isinstance(interview.panel_snapshot, dict) else {}
        prompt_snapshot = cls._rebuild_interview_memory_from_questions(
            panel_snapshot,
            questions,
            before_index=question_index,
        )
        if isinstance(prompt_snapshot.get("interview_memory"), dict):
            question_meta["interview_memory"] = prompt_snapshot["interview_memory"]
        await db.rollback()

        evaluation_mode, evaluation = await cls._evaluate_round(
            interview_mode=interview_mode,
            question=question,
            answer=answer,
            resume_context=parsed_resume,
            chat_history=chat_history,
            knowledge_base=knowledge_base_context,
            question_meta=question_meta,
            panel_snapshot=panel_snapshot,
            ai_config=ai_config,
        )
        evaluation = cls._sanitize_round_evaluation_public_fields(
            evaluation,
            fallback_question=question,
        )
        evaluation_metadata = evaluation.get("metadata") or {}
        score = float(evaluation.get("score", 5.0))
        feedback = (evaluation.get("feedback") or "").strip() or "本轮回答已重新评分。"
        evaluation_quality = cls._round_evaluation_quality(evaluation_mode, evaluation)
        evaluation_metadata["evaluation_quality"] = evaluation_quality
        evaluation["metadata"] = evaluation_metadata

        answer_memory = cls._build_answer_memory(
            question_index=question_index,
            question=question,
            answer=answer,
            question_meta=question_meta,
            evaluation=evaluation,
            evaluation_mode=evaluation_mode,
            evaluation_quality=evaluation_quality,
        )

        locked_result = await db.execute(
            select(Interview).where(
                Interview.id == interview_id,
                Interview.user_id == user_id,
                Interview.user_deleted_at.is_(None),
            ).with_for_update()
        )
        locked_interview = locked_result.scalar_one_or_none()
        if not locked_interview:
            raise NotFoundError(message="面试记录不存在")
        locked_questions = cls._serialize_questions(
            getattr(locked_interview, "questions_data", None) or []
        )
        if question_index < 0 or question_index >= len(locked_questions):
            raise ValidationError(message="题目序号已变化，请刷新后重试")
        locked_question_meta = dict(locked_questions[question_index])
        locked_messages_result = await db.execute(
            select(InterviewMessage)
            .where(InterviewMessage.interview_id == interview_id)
            .order_by(InterviewMessage.id)
        )
        locked_messages = locked_messages_result.scalars().all()
        locked_candidate_msg = next(
            (
                item
                for item in reversed(locked_messages)
                if item.role == "candidate"
                and item.question_index is not None
                and int(item.question_index) == int(question_index)
            ),
            None,
        )
        locked_answer = str(
            locked_question_meta.get("answer")
            or (locked_candidate_msg.content if locked_candidate_msg else "")
            or ""
        ).strip()
        if locked_answer != answer:
            raise ValidationError(message="该题回答已变化，请刷新面试记录后重新评分")

        if locked_candidate_msg:
            locked_candidate_msg.score = Decimal(str(score))
            locked_candidate_msg.feedback = feedback[:500]

        locked_question_meta["score"] = score
        locked_question_meta["feedback"] = feedback
        locked_question_meta["evaluation"] = {
            **evaluation,
            "evaluation_mode": evaluation_mode,
            "evaluation_quality": evaluation_quality,
        }
        locked_question_meta["answer_memory"] = answer_memory
        locked_questions[question_index] = cls._sanitize_question_public_fields(locked_question_meta)
        locked_interview.panel_snapshot = cls._rebuild_interview_memory_from_questions(
            locked_interview.panel_snapshot if isinstance(locked_interview.panel_snapshot, dict) else {},
            locked_questions,
        )
        locked_interview.questions_data = cls._serialize_questions(locked_questions)
        if locked_interview.status == "completed":
            cls._sync_completed_report_scores(locked_interview, locked_questions)
        await db.commit()

        return {
            "score": score,
            "feedback": feedback,
            "question_index": question_index,
            "evaluation_mode": evaluation_mode,
            "evaluation_quality": evaluation_quality,
            "fallback_reason": evaluation_metadata.get("fallback_reason"),
            "answer_memory_summary": answer_memory.get("answer_summary"),
            "interview_memory_version": (
                (locked_interview.panel_snapshot or {}).get("interview_memory") or {}
            ).get("version"),
            "evidence_strength_delta": evaluation.get("evidence_strength_delta") or [],
            "claim_confidence_change": evaluation.get("claim_confidence_change") or [],
            "unresolved_gaps": evaluation.get("unresolved_gaps") or [],
            "next_best_followup": evaluation.get("next_best_followup"),
            "question_text": question,
            "rubric_checklist": evaluation.get("rubric_checklist") or [],
            "covered_points": evaluation.get("covered_points") or [],
            "missed_points": evaluation.get("missed_points") or [],
            "actionable_tip": evaluation.get("actionable_tip") or "",
            "redo_count": len(locked_question_meta.get("redo_history") or []),
            "report_status": (
                "score_updated_after_reevaluation"
                if locked_interview.status == "completed"
                else None
            ),
        }

    @classmethod
    async def redo_answer(
        cls,
        db: AsyncSession,
        user_id: int,
        interview_id: int,
        question_index: int,
        answer: str,
        ai_config: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        new_answer = str(answer or "").strip()
        if not new_answer:
            raise ValidationError(message="重练回答内容不能为空")

        result = await db.execute(
            select(Interview).where(
                Interview.id == interview_id,
                Interview.user_id == user_id,
                Interview.user_deleted_at.is_(None),
            )
        )
        interview = result.scalar_one_or_none()
        if not interview:
            raise NotFoundError(message="面试记录不存在")

        questions = cls._serialize_questions(getattr(interview, "questions_data", None) or [])
        if question_index < 0 or question_index >= len(questions):
            raise ValidationError(message="题目序号不存在")
        question_meta = dict(questions[question_index])
        question = str(question_meta.get("question") or "").strip()
        if not question:
            raise ValidationError(message="题目内容异常，不能重练")

        messages_result = await db.execute(
            select(InterviewMessage)
            .where(InterviewMessage.interview_id == interview_id)
            .order_by(InterviewMessage.id)
        )
        messages = messages_result.scalars().all()
        candidate_msg = next(
            (
                item
                for item in reversed(messages)
                if item.role == "candidate"
                and item.question_index is not None
                and int(item.question_index) == int(question_index)
            ),
            None,
        )
        previous_answer = str(
            question_meta.get("answer") or (candidate_msg.content if candidate_msg else "") or ""
        ).strip()
        if not previous_answer:
            raise ValidationError(message="该题尚未作答，请先完成首轮作答再进行单题重练")

        previous_score = (
            float(question_meta["score"])
            if question_meta.get("score") is not None
            else (float(candidate_msg.score) if candidate_msg and candidate_msg.score is not None else 0.0)
        )
        previous_eval = question_meta.get("evaluation") if isinstance(question_meta.get("evaluation"), dict) else {}
        previous_covered = list(previous_eval.get("covered_points") or [])
        previous_missed = list(previous_eval.get("missed_points") or previous_eval.get("unresolved_gaps") or [])

        resume_result = await db.execute(
            select(Resume).where(Resume.id == interview.resume_id, Resume.user_id == user_id)
        )
        resume = resume_result.scalar_one_or_none()
        if not resume:
            raise ValidationError(message="关联简历不存在，不能重练")
        parsed_resume = cls._load_resume_payload(resume)
        knowledge_base_context = interview.knowledge_base_snapshot or None
        interview_mode = interview.interview_mode
        chat_history = [
            {"role": item.role, "content": item.content}
            for item in messages
            if item.id < (candidate_msg.id if candidate_msg else 10**18)
        ]
        panel_snapshot = interview.panel_snapshot if isinstance(interview.panel_snapshot, dict) else {}
        prompt_snapshot = cls._rebuild_interview_memory_from_questions(
            panel_snapshot,
            questions,
            before_index=question_index,
        )
        if isinstance(prompt_snapshot.get("interview_memory"), dict):
            question_meta["interview_memory"] = prompt_snapshot["interview_memory"]
        await db.rollback()

        evaluation_mode, evaluation = await cls._evaluate_round(
            interview_mode=interview_mode,
            question=question,
            answer=new_answer,
            resume_context=parsed_resume,
            chat_history=chat_history,
            knowledge_base=knowledge_base_context,
            question_meta=question_meta,
            panel_snapshot=panel_snapshot,
            ai_config=ai_config,
        )
        evaluation = cls._sanitize_round_evaluation_public_fields(
            evaluation,
            fallback_question=question,
        )
        evaluation_metadata = evaluation.get("metadata") or {}
        score = float(evaluation.get("score", 5.0))
        feedback = (evaluation.get("feedback") or "").strip() or "单题重练已完成评估。"
        evaluation_quality = cls._round_evaluation_quality(evaluation_mode, evaluation)
        evaluation_metadata["evaluation_quality"] = evaluation_quality
        evaluation["metadata"] = evaluation_metadata

        new_covered = list(evaluation.get("covered_points") or [])
        new_missed = list(evaluation.get("missed_points") or [])
        prev_covered_set = {item.strip() for item in previous_covered if str(item).strip()}
        newly_covered = [item for item in new_covered if item.strip() and item.strip() not in prev_covered_set][:5]
        score_delta = round(score - previous_score, 1)

        answer_memory = cls._build_answer_memory(
            question_index=question_index,
            question=question,
            answer=new_answer,
            question_meta=question_meta,
            evaluation=evaluation,
            evaluation_mode=evaluation_mode,
            evaluation_quality=evaluation_quality,
        )

        locked_result = await db.execute(
            select(Interview).where(
                Interview.id == interview_id,
                Interview.user_id == user_id,
                Interview.user_deleted_at.is_(None),
            ).with_for_update()
        )
        locked_interview = locked_result.scalar_one_or_none()
        if not locked_interview:
            raise NotFoundError(message="面试记录不存在")
        locked_questions = cls._serialize_questions(
            getattr(locked_interview, "questions_data", None) or []
        )
        if question_index < 0 or question_index >= len(locked_questions):
            raise ValidationError(message="题目序号已变化，请刷新后重试")
        locked_question_meta = dict(locked_questions[question_index])

        locked_messages_result = await db.execute(
            select(InterviewMessage)
            .where(InterviewMessage.interview_id == interview_id)
            .order_by(InterviewMessage.id)
        )
        locked_messages = locked_messages_result.scalars().all()
        locked_candidate_msg = next(
            (
                item
                for item in reversed(locked_messages)
                if item.role == "candidate"
                and item.question_index is not None
                and int(item.question_index) == int(question_index)
            ),
            None,
        )
        if locked_candidate_msg:
            locked_candidate_msg.content = new_answer
            locked_candidate_msg.score = Decimal(str(score))
            locked_candidate_msg.feedback = feedback[:500]

        redo_history = list(locked_question_meta.get("redo_history") or [])
        redo_history.append(
            {
                "attempt": len(redo_history) + 1,
                "previous_score": previous_score,
                "new_score": score,
                "score_delta": score_delta,
                "previous_answer": previous_answer[:2000],
                "previous_missed_points": previous_missed[:5],
                "newly_covered_points": newly_covered,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        locked_question_meta["redo_history"] = redo_history[-5:]
        locked_question_meta["answer"] = new_answer
        locked_question_meta["score"] = score
        locked_question_meta["feedback"] = feedback
        locked_question_meta["evaluation"] = {
            **evaluation,
            "evaluation_mode": evaluation_mode,
            "evaluation_quality": evaluation_quality,
        }
        locked_question_meta["answer_memory"] = answer_memory
        locked_questions[question_index] = cls._sanitize_question_public_fields(locked_question_meta)
        locked_interview.panel_snapshot = cls._rebuild_interview_memory_from_questions(
            locked_interview.panel_snapshot if isinstance(locked_interview.panel_snapshot, dict) else {},
            locked_questions,
        )
        locked_interview.questions_data = cls._serialize_questions(locked_questions)
        if locked_interview.status == "completed":
            cls._sync_completed_report_scores(locked_interview, locked_questions)
        await db.commit()

        return {
            "question_index": question_index,
            "question_text": question,
            "answer": new_answer,
            "previous_score": previous_score,
            "score": score,
            "score_delta": score_delta,
            "feedback": feedback,
            "rubric_checklist": evaluation.get("rubric_checklist") or [],
            "covered_points": new_covered,
            "missed_points": new_missed,
            "actionable_tip": evaluation.get("actionable_tip") or "",
            "newly_covered_points": newly_covered,
            "remaining_missed_points": new_missed,
            "redo_count": len(locked_question_meta["redo_history"]),
            "evaluation_mode": evaluation_mode,
            "evaluation_quality": evaluation_quality,
            "fallback_reason": evaluation_metadata.get("fallback_reason"),
            "unresolved_gaps": evaluation.get("unresolved_gaps") or [],
            "evidence_strength_delta": evaluation.get("evidence_strength_delta") or [],
            "claim_confidence_change": evaluation.get("claim_confidence_change") or [],
            "next_best_followup": evaluation.get("next_best_followup"),
            "overall_score": float(locked_interview.overall_score) if locked_interview.overall_score else None,
            "report_status": (
                "score_updated_after_reevaluation"
                if locked_interview.status == "completed"
                else None
            ),
        }

    @classmethod
    def _format_answer_stream_error(cls, exc: Exception) -> str:
        if isinstance(exc, asyncio.TimeoutError):
            return "本轮评估耗时较长，系统已停止等待。请刷新查看记录；如果回答未保存，可直接重试。"
        if cls._is_recoverable_evaluation_error(exc):
            return "本轮评分生成异常，请刷新查看记录或稍后重试。"
        if isinstance(exc, ValidationError):
            return str(getattr(exc, "detail", "") or "答题失败，请稍后重试")
        message = str(exc or "").strip()
        if re.search(r"Expecting .* delimiter|JSONDecodeError|json parser|JSON\.parse|unterminated string", message, re.I):
            return "本轮评分生成异常，请刷新查看记录或稍后重试。"
        return message or "答题失败，请稍后重试"

    @classmethod
    async def submit_answer_stream(
        cls,
        db: AsyncSession,
        user_id: int,
        interview_id: int,
        answer: str,
        question_index: Optional[int] = None,
        ai_config: Optional[Dict] = None,
    ):
        def _event(payload: Dict[str, Any]) -> str:
            return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

        is_final_round = False
        try:
            precheck = await db.execute(
                select(
                    Interview.current_question_index,
                    Interview.total_questions,
                    Interview.questions_data,
                ).where(
                    Interview.id == interview_id,
                    Interview.user_id == user_id,
                    Interview.user_deleted_at.is_(None),
                )
            )
            row = precheck.first()
            if row:
                current = int(row.current_question_index or 0)
                total = int(row.total_questions or 0)
                questions_len = len(row.questions_data or [])
                effective_total = min(total or questions_len, questions_len or total)
                is_final_round = effective_total > 0 and int(question_index or current) >= effective_total - 1
        except Exception as precheck_exc:
            logger.warning("Submit answer stream precheck failed: %s", precheck_exc)

        model_name = (ai_config or {}).get("model") or "deepseek-v4-pro"
        started_at = asyncio.get_running_loop().time()

        yield _event({"type": "stream_version", "version": "answer_stream_v2"})
        yield _event(
            {
                "type": "status",
                "stage": "received",
                "stage_index": 1,
                "model": model_name,
                "elapsed_seconds": 0,
                "content": f"已收到回答，正在调用 {model_name} 整理本轮记忆。",
            }
        )
        yield _event(
            {
                "type": "status",
                "stage": "evaluating",
                "stage_index": 2,
                "model": model_name,
                "elapsed_seconds": 0,
                "content": "正在对照简历证据与原子评分清单逐项核验...",
            }
        )

        task = asyncio.create_task(
            cls.submit_answer(
                db=db,
                user_id=user_id,
                interview_id=interview_id,
                answer=answer,
                question_index=question_index,
                ai_config=ai_config,
            )
        )
        try:
            deadline = started_at + ANSWER_STREAM_TOTAL_TIMEOUT_SECONDS
            while not task.done():
                now = asyncio.get_running_loop().time()
                remaining = deadline - now
                if remaining <= 0:
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
                    raise asyncio.TimeoutError()
                done, _ = await asyncio.wait(
                    {task},
                    timeout=min(ANSWER_STREAM_HEARTBEAT_SECONDS, remaining),
                )
                if not done:
                    elapsed = max(1, int(asyncio.get_running_loop().time() - started_at))
                    if is_final_round and elapsed >= 12:
                        stage = "generating_report"
                        stage_index = 4
                        content = f"正在生成整场结构化评估报告（已等待 {elapsed}s）..."
                    elif elapsed >= 18:
                        stage = "finalizing_followup"
                        stage_index = 3
                        content = f"深度模型仍在精修追问与改进建议（已等待 {elapsed}s），超时会自动保留回答。"
                    elif elapsed >= 7:
                        stage = "checking_rubric"
                        stage_index = 3
                        content = f"正在拆解命中要点、遗漏缺口与针对性追问（已等待 {elapsed}s）..."
                    else:
                        stage = "evaluating"
                        stage_index = 2
                        content = f"正在对照简历证据与岗位标尺深度评估（已等待 {elapsed}s）..."
                    yield _event(
                        {
                            "type": "heartbeat",
                            "stage": stage,
                            "stage_index": stage_index,
                            "model": model_name,
                            "elapsed_seconds": elapsed,
                            "content": content,
                            "remaining_seconds": max(0, int(remaining)),
                        }
                    )
            result = task.result()
        except Exception as exc:
            try:
                await db.rollback()
            except Exception as rollback_exc:
                logger.warning("Submit answer stream rollback failed: %s", rollback_exc)
            error_message = cls._format_answer_stream_error(exc)
            yield _event({"type": "error", "content": error_message})
            return

        for chunk in cls._chunk_text(result.get("feedback", "")):
            yield _event({"type": "chunk", "content": chunk})
        yield _event({"type": "done", **result})

    @classmethod
    async def get_report(
        cls,
        db: AsyncSession,
        user_id: int,
        interview_id: int,
    ) -> Dict:
        result = await db.execute(
            select(Interview).where(
                Interview.id == interview_id,
                Interview.user_id == user_id,
                Interview.user_deleted_at.is_(None),
            )
        )
        interview = result.scalar_one_or_none()
        if not interview:
            raise NotFoundError(message="面试记录不存在")
        if interview.status != "completed":
            raise ValidationError(message="面试尚未完成")

        questions = cls._serialize_questions(interview.questions_data or [])
        report_signals = cls._build_report_signals(questions)
        report: Dict[str, Any] = {}
        if interview.report:
            try:
                report = json.loads(interview.report)
            except json.JSONDecodeError as exc:
                logger.warning("Stored interview report JSON is invalid: interview_id=%s error=%s", interview_id, exc)
                report = cls._fallback_report_from_signals(
                    report_signals=report_signals,
                    reason="stored_report_invalid_json",
                    detail="历史报告 JSON 损坏，已基于面试记录返回基础报告。",
                )
        report = cls._merge_report_defaults(
            report=report,
            report_signals=report_signals,
            interview_mode=interview.interview_mode,
        )
        difficulty = cls._normalize_difficulty(getattr(interview, "difficulty", None))
        difficulty_profile = cls._public_difficulty_profile(difficulty)
        report["difficulty"] = difficulty
        report["difficulty_profile"] = difficulty_profile
        if interview.resume_id and not report.get("resume_evaluation_snapshot"):
            resume = await db.get(Resume, interview.resume_id)
            if resume:
                resume_analysis = ensure_resume_evaluation_snapshot(
                    cls._load_resume_analysis_payload(resume),
                    target_position=interview.target_position,
                )
                if resume_analysis.get("resume_evaluation_snapshot"):
                    report["resume_evaluation_snapshot"] = resume_analysis["resume_evaluation_snapshot"]
                if resume_analysis.get("matching_metrics") and not report.get("matching_metrics"):
                    report["matching_metrics"] = resume_analysis["matching_metrics"]
                if resume_analysis.get("ability_gap_profile") and not report.get("ability_gap_profile"):
                    report["ability_gap_profile"] = resume_analysis["ability_gap_profile"]
                if resume_analysis.get("learning_plan") and not report.get("learning_plan"):
                    report["learning_plan"] = resume_analysis["learning_plan"]

        return {
            "interview_id": interview.id,
            "resume_id": interview.resume_id,
            "target_position": interview.target_position,
            "overall_score": float(interview.overall_score) if interview.overall_score else 0,
            "total_questions": interview.total_questions,
            "interview_mode": interview.interview_mode,
            "difficulty": difficulty,
            "difficulty_profile": difficulty_profile,
            "company_archetype": difficulty_profile["company_archetype"],
            "question_strategy_summary": difficulty_profile["question_strategy_summary"],
            "rubric_summary": difficulty_profile["rubric_summary"],
            "data_contribution_consent": bool(getattr(interview, "data_contribution_consent", False)),
            "privacy_consent_snapshot": getattr(interview, "privacy_consent_snapshot", None),
            "knowledge_base": interview.knowledge_base_snapshot,
            "panel_snapshot": interview.panel_snapshot,
            "report": report,
        }

    @classmethod
    async def set_case_data_contribution_consent(
        cls,
        db: AsyncSession,
        current_user: User,
        interview_id: int,
        data_contribution_consent: bool,
    ) -> Dict[str, Any]:
        result = await db.execute(
            select(Interview).where(
                Interview.id == interview_id,
                Interview.user_id == current_user.id,
                Interview.user_deleted_at.is_(None),
            )
        )
        interview = result.scalar_one_or_none()
        if not interview:
            raise NotFoundError(message="面试记录不存在")

        consent = bool(data_contribution_consent)
        proposed_boundary = cls._sample_boundary_from_snapshot(
            getattr(interview, "privacy_consent_snapshot", None),
            data_contribution_consent=True,
        )
        if consent and not cls._is_real_sft_boundary(proposed_boundary):
            raise ValidationError(message="该案例不是真实授权训练样本，不能开启数据贡献授权")
        snapshot = privacy_consent_service.build_snapshot(
            current_user,
            data_contribution_consent=consent,
            source="case_data_contribution",
        )
        snapshot.update(
            {
                "interview_id": interview.id,
                "resume_id": interview.resume_id,
                "target_position": interview.target_position,
            }
        )
        interview.data_contribution_consent = consent
        interview.privacy_consent_snapshot = snapshot
        try:
            await db.commit()
            await db.refresh(interview)
        except SQLAlchemyError as exc:
            await db.rollback()
            logger.exception("Update case data contribution consent failed: %s", exc)
            raise ValidationError(message="更新本次案例数据贡献授权失败，请稍后重试") from exc

        return {
            "interview_id": interview.id,
            "data_contribution_consent": bool(interview.data_contribution_consent),
            "privacy_consent_snapshot": interview.privacy_consent_snapshot,
        }

    @classmethod
    async def set_case_data_contribution_consent_admin(
        cls,
        db: AsyncSession,
        interview_id: int,
        data_contribution_consent: bool,
        reason: str,
        admin_email: str,
    ) -> Dict[str, Any]:
        interview = await db.get(Interview, interview_id)
        if not interview:
            raise NotFoundError(message="面试记录不存在")

        consent = bool(data_contribution_consent)
        if consent and interview.status != "completed":
            raise ValidationError(message="只有已完成面试才能由后台补录数据贡献授权")
        cleaned_reason = (reason or "").strip()
        if consent and not cleaned_reason:
            raise ValidationError(message="管理员补授权必须填写原因")

        now = datetime.now(timezone.utc)
        existing_snapshot = interview.privacy_consent_snapshot if isinstance(interview.privacy_consent_snapshot, dict) else {}
        snapshot = {
            **existing_snapshot,
            "source": "admin_case_consent_override",
            "admin_override": True,
            "admin_email": admin_email,
            "admin_override_at": now.isoformat(),
            "admin_override_reason": cleaned_reason or "后台案例标注授权撤回",
            "interview_id": interview.id,
            "resume_id": interview.resume_id,
            "target_position": interview.target_position,
            "data_contribution_consent": consent,
            "data_contribution_consent_version": DATA_CONTRIBUTION_CONSENT_VERSION if consent else None,
            "sample_origin": "real_authorized" if consent else "not_authorized",
            "candidate_answer_source": "human" if consent else "unknown",
            "for_real_sft": consent,
            "for_training": consent,
            "for_competition_demo": False,
            "claim_boundary": (
                "管理员补录授权的已完成案例；可进入人工复核沉淀流程，但必须保留补授权审计来源。"
                if consent
                else "后台已撤回本案例数据贡献授权，不能进入训练/评测样本。"
            ),
        }
        interview.data_contribution_consent = consent
        interview.privacy_consent_snapshot = snapshot
        try:
            await db.commit()
            await db.refresh(interview)
        except SQLAlchemyError as exc:
            await db.rollback()
            logger.exception("Admin update case data contribution consent failed: %s", exc)
            raise ValidationError(message="后台更新案例授权状态失败，请稍后重试") from exc

        return {
            "interview_id": interview.id,
            "data_contribution_consent": bool(interview.data_contribution_consent),
            "privacy_consent_snapshot": interview.privacy_consent_snapshot,
            "consent_source": "admin_case_consent_override",
            "admin_override": True,
            "admin_override_at": snapshot["admin_override_at"],
            "admin_override_reason": snapshot["admin_override_reason"],
        }

    @classmethod
    async def get_interviews(
        cls,
        db: AsyncSession,
        user_id: int,
    ) -> Dict:
        result = await db.execute(
            select(Interview)
            .where(
                Interview.user_id == user_id,
                Interview.user_deleted_at.is_(None),
            )
            .order_by(Interview.created_at.desc())
        )
        interviews = result.scalars().all()
        items = [
            {
                "interview_id": item.id,
                "resume_id": item.resume_id,
                "target_position": item.target_position,
                "difficulty": item.difficulty,
                "interview_mode": item.interview_mode or "single",
                "overall_score": float(item.overall_score) if item.overall_score else None,
                "total_questions": item.total_questions,
                "status": item.status,
                "data_contribution_consent": bool(getattr(item, "data_contribution_consent", False)),
                "created_at": item.created_at.isoformat() if item.created_at else None,
            }
            for item in interviews
        ]
        return {"total": len(items), "items": items}

    @classmethod
    async def get_interview_messages(
        cls,
        db: AsyncSession,
        user_id: int,
        interview_id: int,
    ) -> List[Dict]:
        interview_result = await db.execute(
            select(Interview).where(
                Interview.id == interview_id,
                Interview.user_id == user_id,
                Interview.user_deleted_at.is_(None),
            )
        )
        interview = interview_result.scalar_one_or_none()
        if not interview:
            raise NotFoundError(message="面试记录不存在")

        result = await db.execute(
            select(InterviewMessage)
            .where(InterviewMessage.interview_id == interview_id)
            .order_by(InterviewMessage.id)
        )
        messages = result.scalars().all()
        questions = cls._serialize_questions(getattr(interview, "questions_data", None) or [])
        question_by_index = {
            int(item.get("index") if item.get("index") is not None else index): item
            for index, item in enumerate(questions)
            if isinstance(item, dict)
        }
        items = [
            {
                "id": item.id,
                "role": item.role,
                "content": item.content,
                "question_index": item.question_index,
                "score": float(item.score) if item.score else None,
                "feedback": item.feedback,
                "evaluation_mode": (
                    (question_by_index.get(int(item.question_index)) or {}).get("evaluation") or {}
                ).get("evaluation_mode")
                if item.question_index is not None and item.role == "candidate"
                else None,
                "evaluation_quality": (
                    (question_by_index.get(int(item.question_index)) or {}).get("evaluation") or {}
                ).get("evaluation_quality")
                if item.question_index is not None and item.role == "candidate"
                else None,
                "fallback_reason": (
                    (
                        ((question_by_index.get(int(item.question_index)) or {}).get("evaluation") or {}).get("metadata")
                        or {}
                    ).get("fallback_reason")
                )
                if item.question_index is not None and item.role == "candidate"
                else None,
                "answer_memory_summary": (
                    ((question_by_index.get(int(item.question_index)) or {}).get("answer_memory") or {}).get("answer_summary")
                )
                if item.question_index is not None and item.role == "candidate"
                else None,
                "question_text": (
                    (question_by_index.get(int(item.question_index)) or {}).get("question")
                )
                if item.question_index is not None and item.role == "candidate"
                else None,
                "rubric_checklist": (
                    ((question_by_index.get(int(item.question_index)) or {}).get("evaluation") or {}).get("rubric_checklist")
                    or []
                )
                if item.question_index is not None and item.role == "candidate"
                else [],
                "covered_points": (
                    ((question_by_index.get(int(item.question_index)) or {}).get("evaluation") or {}).get("covered_points")
                    or []
                )
                if item.question_index is not None and item.role == "candidate"
                else [],
                "missed_points": (
                    ((question_by_index.get(int(item.question_index)) or {}).get("evaluation") or {}).get("missed_points")
                    or []
                )
                if item.question_index is not None and item.role == "candidate"
                else [],
                "actionable_tip": (
                    ((question_by_index.get(int(item.question_index)) or {}).get("evaluation") or {}).get("actionable_tip")
                    or ""
                )
                if item.question_index is not None and item.role == "candidate"
                else "",
                "redo_count": len((question_by_index.get(int(item.question_index)) or {}).get("redo_history") or [])
                if item.question_index is not None and item.role == "candidate"
                else 0,
                "created_at": item.created_at.isoformat() if item.created_at else None,
            }
            for item in messages
        ]
        difficulty = cls._normalize_difficulty(getattr(interview, "difficulty", None))
        difficulty_profile = cls._public_difficulty_profile(difficulty)
        return {
            "items": items,
            "status": interview.status,
            "current_question_index": interview.current_question_index,
            "total_questions": interview.total_questions,
            "interview_mode": interview.interview_mode,
            "difficulty": difficulty,
            "difficulty_profile": difficulty_profile,
            "company_archetype": difficulty_profile["company_archetype"],
            "question_strategy_summary": difficulty_profile["question_strategy_summary"],
            "rubric_summary": difficulty_profile["rubric_summary"],
        }

    @classmethod
    async def delete_interview(
        cls,
        db: AsyncSession,
        user_id: int,
        interview_id: int,
    ) -> Dict:
        result = await db.execute(
            select(Interview).where(
                Interview.id == interview_id,
                Interview.user_id == user_id,
                Interview.user_deleted_at.is_(None),
            )
        )
        interview = result.scalar_one_or_none()
        if not interview:
            raise NotFoundError(message="面试记录不存在")

        if interview.status == "completed":
            interview.user_deleted_at = datetime.now(timezone.utc)
            interview.user_deleted_reason = USER_DELETED_COMPLETED_INTERVIEW_REASON
            await db.commit()
            return {
                "message": "面试记录已从用户端删除，后台保留用于人工复核",
                "retained_for_review": True,
            }

        await db.execute(
            sql_delete(InterviewMessage).where(InterviewMessage.interview_id == interview_id)
        )
        await db.delete(interview)
        await db.commit()
        return {"message": "面试记录已删除"}

    @classmethod
    async def delete_interview_admin(
        cls,
        db: AsyncSession,
        interview_id: int,
    ) -> Dict:
        interview = await db.get(Interview, interview_id)
        if not interview:
            raise NotFoundError(message="面试记录不存在")

        await db.execute(
            sql_delete(InterviewMessage).where(InterviewMessage.interview_id == interview_id)
        )
        await db.delete(interview)
        await db.commit()
        return {"message": "面试记录已删除"}


interview_service = InterviewService()
