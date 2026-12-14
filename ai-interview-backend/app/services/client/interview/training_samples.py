"""Export redaction and reviewed training-sample building."""

from datetime import datetime, timezone
import json
import logging
import re
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.http_exceptions import NotFoundError, ValidationError
from app.models.interview import Interview
from app.models.interview_message import InterviewMessage
from app.models.user import User
from app.services.client.interview.constants import (
    TRAINING_SAMPLE_QUALITY_TIERS,
    TRAINING_SAMPLE_DATASET_SPLITS,
    DIRECT_IDENTIFIER_REPLACEMENTS,
)

logger = logging.getLogger(__name__)


class TrainingSampleMixin:
    """Export redaction and reviewed training-sample building. Mixed into InterviewService; call siblings through ``cls``."""

    @classmethod
    def _json_dict_from_text(cls, value: Optional[str]) -> Dict[str, Any]:
        if not value:
            return {}
        try:
            parsed = json.loads(value)
        except (TypeError, json.JSONDecodeError):
            return {}
        return parsed if isinstance(parsed, dict) else {}

    @classmethod
    def _json_safe(cls, value: Any) -> Any:
        if isinstance(value, Decimal):
            return float(value)
        try:
            json.dumps(value, ensure_ascii=False)
            return value
        except TypeError:
            return str(value)

    @classmethod
    def _redact_direct_identifiers(cls, text: str) -> tuple[str, int]:
        redacted = text
        total = 0
        for pattern, replacement in DIRECT_IDENTIFIER_REPLACEMENTS:
            redacted, count = pattern.subn(replacement, redacted)
            total += count
        return redacted, total

    @classmethod
    def _sanitize_export_payload(
        cls,
        value: Any,
        *,
        preserve_user_email: bool = False,
        path: tuple[str, ...] = (),
    ) -> tuple[Any, int]:
        if isinstance(value, dict):
            clean: Dict[str, Any] = {}
            total = 0
            for key, item in value.items():
                next_path = (*path, str(key))
                if preserve_user_email and next_path == ("interview", "user_email"):
                    clean[key] = item
                    continue
                clean_item, count = cls._sanitize_export_payload(
                    item,
                    preserve_user_email=preserve_user_email,
                    path=next_path,
                )
                clean[key] = clean_item
                total += count
            return clean, total
        if isinstance(value, list):
            clean_items = []
            total = 0
            for index, item in enumerate(value):
                clean_item, count = cls._sanitize_export_payload(
                    item,
                    preserve_user_email=preserve_user_email,
                    path=(*path, str(index)),
                )
                clean_items.append(clean_item)
                total += count
            return clean_items, total
        if isinstance(value, str):
            return cls._redact_direct_identifiers(value)
        return value, 0

    @classmethod
    def _assert_no_direct_identifier(
        cls,
        value: Any,
        *,
        preserve_user_email: bool = False,
        path: tuple[str, ...] = (),
    ) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                cls._assert_no_direct_identifier(
                    item,
                    preserve_user_email=preserve_user_email,
                    path=(*path, str(key)),
                )
            return
        if isinstance(value, list):
            for index, item in enumerate(value):
                cls._assert_no_direct_identifier(
                    item,
                    preserve_user_email=preserve_user_email,
                    path=(*path, str(index)),
                )
            return
        if not isinstance(value, str):
            return
        if preserve_user_email and path == ("interview", "user_email"):
            return
        scan_value = re.sub(r"\[REDACTED(?:_[A-Z]+)?\]", "", value)
        _, redaction_count = cls._redact_direct_identifiers(scan_value)
        if redaction_count:
            location = ".".join(path) or "<root>"
            raise ValueError(f"Export payload contains direct personal identifier at {location}")

    @classmethod
    def _sanitize_export_files(cls, files: Dict[str, str]) -> Dict[str, str]:
        sanitized_files: Dict[str, str] = {}
        for filename, content in (files or {}).items():
            clean_content, _ = cls._redact_direct_identifiers(content or "")
            _, remaining = cls._redact_direct_identifiers(clean_content)
            if remaining:
                raise ValueError(f"Export file still contains direct personal identifier: {filename}")
            sanitized_files[filename] = clean_content
        return sanitized_files

    @classmethod
    def _is_reviewed_training_sample(cls, sample: Dict[str, Any]) -> bool:
        review = sample.get("training_sample_review") or {}
        return review.get("review_status") == "reviewed"

    @classmethod
    def _sample_boundary_from_snapshot(
        cls,
        snapshot: Any,
        *,
        data_contribution_consent: bool = False,
    ) -> Dict[str, Any]:
        raw = snapshot if isinstance(snapshot, dict) else {}
        sample_origin = str(raw.get("sample_origin") or "").strip()
        candidate_answer_source = str(raw.get("candidate_answer_source") or "").strip()
        for_real_sft = raw.get("for_real_sft")
        is_admin_override = bool(raw.get("admin_override")) and raw.get("source") == "admin_case_consent_override"

        if (
            (sample_origin and sample_origin != "real_authorized")
            or (candidate_answer_source and candidate_answer_source != "human")
            or for_real_sft is False
        ):
            return {
                "sample_origin": sample_origin or "not_real_authorized",
                "candidate_answer_source": candidate_answer_source or "unknown",
                "for_real_sft": False,
                "for_training": False,
                "for_competition_demo": bool(raw.get("for_competition_demo", True)),
                "claim_boundary": raw.get("claim_boundary")
                or "半合成样本只用于流程压测、演示和 SFT Preview，不能进入真实 SFT。",
            }

        if data_contribution_consent or is_admin_override:
            return {
                "sample_origin": "real_authorized",
                "candidate_answer_source": candidate_answer_source or "human",
                "for_real_sft": True,
                "for_training": True,
                "for_competition_demo": bool(raw.get("for_competition_demo", False)),
                "claim_boundary": raw.get("claim_boundary") or "真实授权样本，仍需人工复核和 PII 扫描后才能进入 SFT。",
            }

        return {
            "sample_origin": sample_origin or "not_authorized",
            "candidate_answer_source": candidate_answer_source or "unknown",
            "for_real_sft": False,
            "for_training": False,
            "for_competition_demo": bool(raw.get("for_competition_demo", False)),
            "claim_boundary": raw.get("claim_boundary") or "未获得数据贡献授权，不能进入训练/评测样本。",
        }

    @classmethod
    def _is_real_sft_boundary(cls, boundary: Any) -> bool:
        item = boundary if isinstance(boundary, dict) else {}
        return bool(
            item.get("sample_origin") == "real_authorized"
            and item.get("candidate_answer_source") == "human"
            and item.get("for_real_sft") is True
            and item.get("for_training") is True
        )

    @classmethod
    def _sample_boundary_from_sample(cls, sample: Dict[str, Any]) -> Dict[str, Any]:
        interview = sample.get("interview") or {}
        export_notes = sample.get("export_notes") or {}
        existing = sample.get("sample_boundary") or export_notes.get("sample_boundary")
        if isinstance(existing, dict) and existing:
            return existing
        return cls._sample_boundary_from_snapshot(
            export_notes.get("privacy_consent_snapshot"),
            data_contribution_consent=bool(
                interview.get("data_contribution_consent")
                or export_notes.get("data_contribution_consent")
            ),
        )

    @classmethod
    def _is_export_ready_training_sample(cls, sample: Dict[str, Any]) -> bool:
        interview = sample.get("interview") or {}
        export_notes = sample.get("export_notes") or {}
        sample_boundary = cls._sample_boundary_from_sample(sample)
        return bool(
            interview.get("status") == "completed"
            and (
                interview.get("data_contribution_consent")
                or export_notes.get("data_contribution_consent")
            )
            and cls._is_real_sft_boundary(sample_boundary)
            and cls._is_reviewed_training_sample(sample)
        )

    @classmethod
    def is_export_ready_training_sample(cls, sample: Dict[str, Any]) -> bool:
        return cls._is_export_ready_training_sample(sample)

    @classmethod
    def _normalize_training_sample_review(cls, review: Any) -> Dict[str, Any]:
        raw = review if isinstance(review, dict) else {}
        quality_tier = str(raw.get("quality_tier") or "needs_review").strip().lower()
        if quality_tier not in TRAINING_SAMPLE_QUALITY_TIERS:
            quality_tier = "needs_review"

        notes = str(raw.get("notes") or "").strip()
        if len(notes) > 2000:
            notes = notes[:2000]
        human_score_notes = str(raw.get("human_score_notes") or "").strip()
        if len(human_score_notes) > 2000:
            human_score_notes = human_score_notes[:2000]

        dataset_split = str(raw.get("dataset_split") or "").strip().lower()
        if dataset_split not in TRAINING_SAMPLE_DATASET_SPLITS:
            dataset_split = ""

        def clean_text(key: str, limit: int) -> str:
            value = str(raw.get(key) or "").strip()
            return value[:limit] if len(value) > limit else value

        def clean_score(key: str) -> Optional[float]:
            value = raw.get(key)
            if value in (None, ""):
                return None
            try:
                score = float(value)
            except (TypeError, ValueError):
                return None
            return max(0.0, min(10.0, round(score, 1)))

        normalized = {
            "quality_tier": quality_tier,
            "is_high_quality": bool(raw.get("is_high_quality")),
            "has_hallucination": bool(raw.get("has_hallucination")),
            "followup_worthy": bool(raw.get("followup_worthy")),
            "report_actionable": bool(raw.get("report_actionable")),
            "notes": notes,
            "case_id": clean_text("case_id", 64),
            "resume_source": clean_text("resume_source", 255),
            "human_overall_score": clean_score("human_overall_score"),
            "evidence_alignment_score": clean_score("evidence_alignment_score"),
            "question_quality_score": clean_score("question_quality_score"),
            "report_actionability_score": clean_score("report_actionability_score"),
            "learning_task_actionability_score": clean_score("learning_task_actionability_score"),
            "human_score_notes": human_score_notes,
            "dataset_split": dataset_split,
            "reviewed_at": raw.get("reviewed_at"),
            "reviewer_email": raw.get("reviewer_email"),
        }
        normalized["review_status"] = "reviewed" if normalized.get("reviewed_at") else "pending"
        normalized["export_recommended"] = bool(
            normalized["is_high_quality"] and not normalized["has_hallucination"]
        )
        return normalized

    @classmethod
    def get_training_sample_review(cls, panel_snapshot: Any) -> Dict[str, Any]:
        snapshot = panel_snapshot if isinstance(panel_snapshot, dict) else {}
        return cls._normalize_training_sample_review(snapshot.get("training_sample_review") or {})

    @classmethod
    async def update_training_sample_review(
        cls,
        db: AsyncSession,
        interview_id: int,
        review_data: Dict[str, Any],
        reviewer_email: Optional[str] = None,
    ) -> Dict[str, Any]:
        interview = await db.get(Interview, interview_id)
        if not interview:
            raise NotFoundError(message="面试记录不存在")
        if not getattr(interview, "data_contribution_consent", False):
            raise ValidationError(message="该面试未获得去标识化数据贡献授权，不能进入人工评分沉淀流程")
        sample_boundary = cls._sample_boundary_from_snapshot(
            getattr(interview, "privacy_consent_snapshot", None),
            data_contribution_consent=bool(getattr(interview, "data_contribution_consent", False)),
        )
        if not cls._is_real_sft_boundary(sample_boundary):
            raise ValidationError(message="该案例不是真实授权训练样本，不能进入人工评分沉淀流程")
        if getattr(interview, "status", None) != "completed":
            raise ValidationError(message="该面试尚未完成，不能保存人工评分")

        panel_snapshot = interview.panel_snapshot if isinstance(interview.panel_snapshot, dict) else {}
        next_review = cls._normalize_training_sample_review(review_data)
        next_review["reviewed_at"] = datetime.now(timezone.utc).isoformat()
        next_review["reviewer_email"] = reviewer_email or next_review.get("reviewer_email")
        next_review["review_status"] = "reviewed"
        next_review["export_recommended"] = bool(
            next_review["is_high_quality"] and not next_review["has_hallucination"]
        )

        interview.panel_snapshot = {
            **panel_snapshot,
            "training_sample_review": next_review,
        }
        await db.commit()
        await db.refresh(interview)
        return next_review

    @classmethod
    def build_training_sample(
        cls,
        interview: Interview,
        messages: Optional[Sequence[InterviewMessage]] = None,
        user_email: Optional[str] = None,
        include_user_email: bool = False,
    ) -> Dict[str, Any]:
        questions = cls._serialize_questions(interview.questions_data or [])
        report = cls._json_dict_from_text(interview.report)
        panel_snapshot = interview.panel_snapshot if isinstance(interview.panel_snapshot, dict) else {}
        knowledge_base_snapshot = (
            interview.knowledge_base_snapshot
            if isinstance(interview.knowledge_base_snapshot, dict)
            else {}
        )
        interview_blueprint = panel_snapshot.get("interview_blueprint") or {}
        training_sample_review = cls.get_training_sample_review(panel_snapshot)
        answer_by_index: Dict[int, InterviewMessage] = {}
        for item in messages or []:
            if item.role == "candidate" and item.question_index is not None:
                answer_by_index[int(item.question_index)] = item

        rounds = []
        retrieved_slice_ids: List[int] = []
        for index, question in enumerate(questions):
            question_index = int(question.get("index") if question.get("index") is not None else index)
            message = answer_by_index.get(question_index)
            evaluation = question.get("evaluation") or {}
            used_slice_ids = []
            for value in question.get("used_slice_ids") or []:
                try:
                    slice_id = int(value)
                except (TypeError, ValueError):
                    continue
                used_slice_ids.append(slice_id)
                if slice_id not in retrieved_slice_ids:
                    retrieved_slice_ids.append(slice_id)
            round_score = question.get("score")
            if round_score is None and message and message.score is not None:
                round_score = float(message.score)

            answer = question.get("answer") or (message.content if message else "")
            feedback = question.get("feedback") or (message.feedback if message else "")
            round_item = {
                "question_index": question_index,
                "question": question.get("question"),
                "answer": answer,
                "score": float(round_score) if round_score is not None else None,
                "feedback": feedback or "",
                "category": question.get("category"),
                "stage": question.get("stage"),
                "lead_role": question.get("lead_role"),
                "interview_mode": question.get("interview_mode") or interview.interview_mode,
                "question_target_gap": question.get("question_target_gap"),
                "question_target_evidence": question.get("question_target_evidence") or [],
                "question_target_evidence_ids": question.get("question_target_evidence_ids") or [],
                "question_reason": question.get("question_reason"),
                "used_slice_ids": used_slice_ids,
                "evidence_trace": question.get("evidence_trace") or [],
                "evidence_summary": question.get("evidence_summary") or [],
                "blueprint_track": question.get("blueprint_track"),
                "blueprint_requirement_status": question.get("blueprint_requirement_status"),
                "selected_followups": question.get("selected_followups") or [],
                "evaluation": {
                    "strengths": evaluation.get("strengths") or [],
                    "gaps": evaluation.get("gaps") or [],
                    "unresolved_gaps": evaluation.get("unresolved_gaps") or [],
                    "evidence_strength_delta": evaluation.get("evidence_strength_delta") or [],
                    "claim_confidence_change": evaluation.get("claim_confidence_change") or [],
                    "next_best_followup": evaluation.get("next_best_followup"),
                    "panel_views": evaluation.get("panel_views") or [],
                    "evaluation_mode": evaluation.get("evaluation_mode"),
                },
                "sample_flags": {
                    "has_answer": bool((answer or "").strip()),
                    "has_evidence": bool(question.get("evidence_trace") or question.get("evidence_summary")),
                    "has_followup_loop": bool(
                        evaluation.get("next_best_followup")
                        or evaluation.get("evidence_strength_delta")
                        or evaluation.get("claim_confidence_change")
                    ),
                    "high_score_candidate": bool(round_score is not None and float(round_score) >= 8),
                },
            }
            rounds.append(round_item)

        report_summary = {
            "overall_score": float(interview.overall_score) if interview.overall_score is not None else None,
            "common_gaps": report.get("common_gaps") or [],
            "common_strengths": report.get("common_strengths") or [],
            "training_priorities": report.get("training_priorities") or [],
            "followup_loop_summary": report.get("followup_loop_summary") or [],
            "claim_confidence_summary": report.get("claim_confidence_summary") or [],
            "evidence_summary": report.get("evidence_summary") or [],
        }
        interview_meta = {
            "id": interview.id,
            "target_position": interview.target_position,
            "difficulty": interview.difficulty,
            "interview_mode": interview.interview_mode,
            "status": interview.status,
            "total_questions": interview.total_questions,
            "overall_score": float(interview.overall_score) if interview.overall_score is not None else None,
            "data_contribution_consent": bool(
                getattr(interview, "data_contribution_consent", False)
            ),
            "created_at": interview.created_at.isoformat() if interview.created_at else None,
        }
        sample_boundary = cls._sample_boundary_from_snapshot(
            getattr(interview, "privacy_consent_snapshot", None),
            data_contribution_consent=bool(getattr(interview, "data_contribution_consent", False)),
        )
        if include_user_email and user_email:
            interview_meta["user_email"] = user_email

        sample = {
            "sample_version": "ai-interview.training-sample.v1",
            "sample_boundary": sample_boundary,
            "interview": interview_meta,
            "evidence_context": {
                "knowledge_base_id": interview.knowledge_base_id,
                "knowledge_base_title": knowledge_base_snapshot.get("title"),
                "interview_blueprint": interview_blueprint,
                "retrieved_slice_ids": retrieved_slice_ids,
                "blueprint_evidence_summary": (interview_blueprint.get("evidence_summary") or [])[:6]
                if isinstance(interview_blueprint, dict)
                else [],
            },
            "rounds": rounds,
            "report_summary": report_summary,
            "training_sample_review": training_sample_review,
            "export_notes": {
                "pii_included": bool(include_user_email and user_email),
                "data_contribution_consent": bool(
                    getattr(interview, "data_contribution_consent", False)
                ),
                "privacy_consent_snapshot": getattr(
                    interview,
                    "privacy_consent_snapshot",
                    None,
                ),
                "sample_boundary": sample_boundary,
                "review_status": training_sample_review.get("review_status"),
                "export_recommended": training_sample_review.get("export_recommended"),
                "intended_use": "offline review, hallucination analysis, follow-up quality review, and future fine-tuning preparation",
            },
        }
        safe_sample = json.loads(json.dumps(sample, ensure_ascii=False, default=cls._json_safe))
        safe_sample, redaction_count = cls._sanitize_export_payload(
            safe_sample,
            preserve_user_email=bool(include_user_email and user_email),
        )
        safe_sample["export_notes"]["pii_redaction"] = {
            "applied": True,
            "redacted": redaction_count > 0,
            "redaction_count": redaction_count,
        }
        cls._assert_no_direct_identifier(
            safe_sample,
            preserve_user_email=bool(include_user_email and user_email),
        )
        return safe_sample

    @classmethod
    async def get_completed_training_samples(
        cls,
        db: AsyncSession,
        include_user_email: bool = False,
        min_score: Optional[float] = None,
        limit: Optional[int] = None,
        require_reviewed: bool = True,
    ) -> List[Dict[str, Any]]:
        query = (
            select(Interview, User.email)
            .join(User, Interview.user_id == User.id)
            .where(Interview.status == "completed")
            .where(Interview.data_contribution_consent.is_(True))
            .order_by(Interview.created_at.desc())
        )
        if min_score is not None:
            query = query.where(Interview.overall_score >= min_score)
        result = await db.execute(query)
        rows = result.all()
        interview_ids = [interview.id for interview, _ in rows]
        messages_by_interview = {interview_id: [] for interview_id in interview_ids}

        if interview_ids:
            msg_result = await db.execute(
                select(InterviewMessage)
                .where(InterviewMessage.interview_id.in_(interview_ids))
                .order_by(InterviewMessage.interview_id, InterviewMessage.id)
            )
            for message in msg_result.scalars().all():
                messages_by_interview.setdefault(message.interview_id, []).append(message)

        samples: List[Dict[str, Any]] = []
        for interview, email in rows:
            try:
                sample = cls.build_training_sample(
                    interview=interview,
                    messages=messages_by_interview.get(interview.id, []),
                    user_email=email,
                    include_user_email=include_user_email,
                )
                if require_reviewed and not cls._is_reviewed_training_sample(sample):
                    continue
                if not cls._is_export_ready_training_sample(sample):
                    continue
                samples.append(sample)
                if limit is not None and len(samples) >= limit:
                    break
            except Exception as exc:
                logger.warning("Skip malformed training sample interview_id=%s: %s", interview.id, exc)
        return samples

    @classmethod
    def _sample_has_followup_signal(cls, sample: Dict[str, Any]) -> bool:
        for round_item in sample.get("rounds") or []:
            evaluation = round_item.get("evaluation") or {}
            if (
                evaluation.get("next_best_followup")
                or evaluation.get("evidence_strength_delta")
                or evaluation.get("claim_confidence_change")
            ):
                return True
        return False

    @classmethod
    def _sample_has_report_signal(cls, sample: Dict[str, Any]) -> bool:
        report = sample.get("report_summary") or {}
        return bool(
            report.get("common_gaps")
            or report.get("common_strengths")
            or report.get("training_priorities")
        )
