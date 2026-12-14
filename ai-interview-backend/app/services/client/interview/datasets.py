"""Evaluation and fine-tuning dataset bundles."""

from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import io
import json
import logging
import zipfile
from typing import Any, Dict, List, Optional, Sequence

from app.services.client.interview.constants import (
    EVALUATION_DATASET_SCHEMA_VERSION,
    FINE_TUNING_SAMPLE_SCHEMA_VERSION,
    FINE_TUNING_READINESS_REPORT_VERSION,
    EVALUATION_DATASET_DEFINITIONS,
)

logger = logging.getLogger(__name__)


class DatasetExportMixin:
    """Evaluation and fine-tuning dataset bundles. Mixed into InterviewService; call siblings through ``cls``."""

    @classmethod
    def _match_evaluation_datasets(cls, sample: Dict[str, Any]) -> Dict[str, List[str]]:
        interview = sample.get("interview") or {}
        review = sample.get("training_sample_review") or {}
        export_notes = sample.get("export_notes") or {}
        sample_boundary = cls._sample_boundary_from_sample(sample)
        try:
            overall_score = float(interview.get("overall_score") or 0)
        except (TypeError, ValueError):
            overall_score = 0.0
        base_rules = [
            "status=completed",
            "data_contribution_consent=true",
            "sample_boundary.sample_origin=real_authorized",
            "sample_boundary.candidate_answer_source=human",
            "sample_boundary.for_real_sft=true",
            "training_sample_review.review_status=reviewed",
        ]
        if not (interview.get("data_contribution_consent") or export_notes.get("data_contribution_consent")):
            return {}
        if not cls._is_real_sft_boundary(sample_boundary):
            return {}
        if interview.get("status") != "completed" or review.get("review_status") != "reviewed":
            return {}

        matched: Dict[str, List[str]] = {}
        if review.get("is_high_quality") and not review.get("has_hallucination") and overall_score >= 7.5:
            matched["golden_cases"] = [
                *base_rules,
                "training_sample_review.is_high_quality=true",
                "training_sample_review.has_hallucination=false",
                "overall_score>=7.5",
            ]
        if review.get("has_hallucination"):
            matched["hallucination_cases"] = [
                *base_rules,
                "training_sample_review.has_hallucination=true",
            ]
        if (
            review.get("followup_worthy")
            and not review.get("has_hallucination")
            and overall_score >= 6.0
            and cls._sample_has_followup_signal(sample)
        ):
            matched["followup_quality_cases"] = [
                *base_rules,
                "training_sample_review.followup_worthy=true",
                "training_sample_review.has_hallucination=false",
                "overall_score>=6.0",
                "followup_signal_present=true",
            ]
        if (
            review.get("report_actionable")
            and not review.get("has_hallucination")
            and overall_score >= 6.0
            and cls._sample_has_report_signal(sample)
        ):
            matched["report_quality_cases"] = [
                *base_rules,
                "training_sample_review.report_actionable=true",
                "training_sample_review.has_hallucination=false",
                "overall_score>=6.0",
                "report_signal_present=true",
            ]
        return matched

    @classmethod
    def _select_fine_tuning_round(cls, sample: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        rounds = sample.get("rounds") or []
        for round_item in rounds:
            evaluation = round_item.get("evaluation") or {}
            next_followup = evaluation.get("next_best_followup")
            if isinstance(next_followup, dict) and str(next_followup.get("question") or "").strip():
                return round_item
        for round_item in rounds:
            if str(round_item.get("question") or "").strip():
                return round_item
        return None

    @classmethod
    def _build_fine_tuning_record(cls, sample: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        interview = sample.get("interview") or {}
        review = sample.get("training_sample_review") or {}
        export_notes = sample.get("export_notes") or {}
        sample_boundary = cls._sample_boundary_from_sample(sample)
        if interview.get("status") != "completed":
            return None
        if review.get("review_status") != "reviewed":
            return None
        if not (interview.get("data_contribution_consent") or export_notes.get("data_contribution_consent")):
            return None
        if not cls._is_real_sft_boundary(sample_boundary):
            return None
        if not (
            review.get("is_high_quality")
            or review.get("followup_worthy")
            or review.get("report_actionable")
            or review.get("has_hallucination")
        ):
            return None

        round_item = cls._select_fine_tuning_round(sample)
        if not round_item:
            return None

        evaluation = round_item.get("evaluation") or {}
        next_followup = evaluation.get("next_best_followup")
        report_summary = sample.get("report_summary") or {}
        evidence_context = sample.get("evidence_context") or {}
        task_type = "followup_generation"
        output_question = None
        verification_target = round_item.get("question_target_gap") or next(
            iter(report_summary.get("common_gaps") or []),
            "",
        )
        if isinstance(next_followup, dict):
            output_question = str(next_followup.get("question") or "").strip()
            verification_target = next_followup.get("target_gap") or verification_target
        if not output_question:
            task_type = "interview_question_generation"
            output_question = str(round_item.get("question") or "").strip()
        if not output_question:
            return None

        input_payload = {
            "target_position": interview.get("target_position"),
            "ability_gap": round_item.get("question_target_gap") or next(
                iter(report_summary.get("common_gaps") or []),
                "",
            ),
            "evidence_status": round_item.get("blueprint_requirement_status"),
            "question_reason": round_item.get("question_reason"),
            "evidence_summary": (round_item.get("evidence_summary") or [])[:5],
            "rag_context": (evidence_context.get("blueprint_evidence_summary") or [])[:5],
            "report_gaps": (report_summary.get("common_gaps") or [])[:5],
            "report_training_priorities": (report_summary.get("training_priorities") or [])[:5],
        }
        if task_type == "followup_generation":
            input_payload["previous_question"] = round_item.get("question")
            input_payload["candidate_answer"] = round_item.get("answer")
            input_payload["feedback"] = round_item.get("feedback")

        reviewer_email = str(review.get("reviewer_email") or "").strip()
        reviewer_hash = sha256(reviewer_email.lower().encode("utf-8")).hexdigest() if reviewer_email else ""
        record = {
            "schema_version": FINE_TUNING_SAMPLE_SCHEMA_VERSION,
            "task_type": task_type,
            "instruction": (
                "你是就业能力诊断平台的面试追问模型。请根据岗位画像、简历证据状态、"
                "候选人回答和人工评分信号，生成能验证能力缺口且不编造经历的追问。"
            ),
            "input": input_payload,
            "output": {
                "question": output_question,
                "verification_target": verification_target,
                "expected_constraints": [
                    "不得把岗位知识库写成候选人真实经历",
                    "必须围绕证据不足或待验证能力追问",
                    "优先要求候选人给出具体场景、行动和结果",
                ],
            },
            "metadata": {
                "interview_id": interview.get("id"),
                "case_id": review.get("case_id"),
                "target_position": interview.get("target_position"),
                "quality_tier": review.get("quality_tier"),
                "review_status": review.get("review_status"),
                "reviewed_at": review.get("reviewed_at"),
                "reviewer_present": bool(review.get("reviewer_email")),
                "reviewer_hash": reviewer_hash,
                "is_high_quality": bool(review.get("is_high_quality")),
                "has_hallucination": bool(review.get("has_hallucination")),
                "followup_worthy": bool(review.get("followup_worthy")),
                "report_actionable": bool(review.get("report_actionable")),
                "human_overall_score": review.get("human_overall_score"),
                "dataset_split": review.get("dataset_split"),
                "data_contribution_consent": True,
                "sample_origin": "real_authorized",
                "candidate_answer_source": "human",
                "for_real_sft": True,
            },
        }
        return json.loads(json.dumps(record, ensure_ascii=False, default=cls._json_safe))

    @classmethod
    def build_fine_tuning_dataset_bundle(cls, samples: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
        records: List[Dict[str, Any]] = []
        counterexamples: List[Dict[str, Any]] = []
        reviewed_samples = 0
        authorized_samples = 0
        high_quality_samples = 0

        for sample in samples:
            interview = sample.get("interview") or {}
            export_notes = sample.get("export_notes") or {}
            review = sample.get("training_sample_review") or {}
            is_completed = interview.get("status") == "completed"
            if is_completed and (
                interview.get("data_contribution_consent") or export_notes.get("data_contribution_consent")
            ) and cls._is_real_sft_boundary(cls._sample_boundary_from_sample(sample)):
                authorized_samples += 1
            if is_completed and review.get("review_status") == "reviewed":
                reviewed_samples += 1
            if is_completed and review.get("is_high_quality") and not review.get("has_hallucination"):
                high_quality_samples += 1

            record = cls._build_fine_tuning_record(sample)
            if not record:
                continue
            if (record.get("metadata") or {}).get("has_hallucination"):
                counterexamples.append(record)
            else:
                records.append(record)

        files = {
            "fine_tuning_sft.jsonl": "\n".join(
                json.dumps(item, ensure_ascii=False) for item in records
            ),
            "fine_tuning_counterexamples.jsonl": "\n".join(
                json.dumps(item, ensure_ascii=False) for item in counterexamples
            ),
        }
        files = cls._sanitize_export_files(files)
        preview = {
            "schema_version": FINE_TUNING_SAMPLE_SCHEMA_VERSION,
            "stats": {
                "authorized_samples": authorized_samples,
                "reviewed_samples": reviewed_samples,
                "high_quality_samples": high_quality_samples,
                "sft_ready_samples": len(records),
                "hallucination_counterexamples": len(counterexamples),
            },
            "files": [
                {
                    "filename": "fine_tuning_sft.jsonl",
                    "label": "SFT 正向样本",
                    "count": len(records),
                    "description": "已授权、已人工标注、无幻觉且具备追问/报告/高质量信号的微调准备样本。",
                },
                {
                    "filename": "fine_tuning_counterexamples.jsonl",
                    "label": "幻觉反例样本",
                    "count": len(counterexamples),
                    "description": "已授权、已人工标注且被标记为幻觉或无依据强答的反例样本，用于后续约束优化。",
                },
            ],
            "base_requirements": [
                "status=completed",
                "data_contribution_consent=true",
                "sample_boundary.sample_origin=real_authorized",
                "sample_boundary.candidate_answer_source=human",
                "sample_boundary.for_real_sft=true",
                "training_sample_review.review_status=reviewed",
                "positive_sft_requires_has_hallucination=false",
                "requires_quality_or_followup_or_report_signal=true",
            ],
            "jsonl_fields": ["instruction", "input", "output", "metadata"],
        }
        return {
            "preview": preview,
            "files": files,
        }

    @classmethod
    def build_fine_tuning_readiness_report(cls, samples: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
        generated_at = datetime.now(timezone.utc).isoformat()
        fine_tuning_bundle = cls.build_fine_tuning_dataset_bundle(samples)
        stats = fine_tuning_bundle["preview"]["stats"]
        position_counter: Counter[str] = Counter()
        reviewed_authorized_count = 0
        for sample in samples:
            interview = sample.get("interview") or {}
            if cls._is_export_ready_training_sample(sample):
                reviewed_authorized_count += 1
                position = str(interview.get("target_position") or "未填写岗位").strip()
                position_counter[position or "未填写岗位"] += 1

        top_positions = [
            {"target_position": position, "count": count}
            for position, count in position_counter.most_common(5)
        ]
        files = fine_tuning_bundle["preview"]["files"]
        positive_file = next(
            (item for item in files if item["filename"] == "fine_tuning_sft.jsonl"),
            {"count": 0},
        )
        counterexample_file = next(
            (item for item in files if item["filename"] == "fine_tuning_counterexamples.jsonl"),
            {"count": 0},
        )
        position_lines = (
            "\n".join(
                f"| {item['target_position']} | {item['count']} |"
                for item in top_positions
            )
            if top_positions
            else "| 暂无 | 0 |"
        )
        markdown = f"""# 职启智评微调准备报告

生成时间 UTC：`{generated_at}`
报告版本：`{FINE_TUNING_READINESS_REPORT_VERSION}`

## 1. 当前结论

- 当前完成的是微调准备数据链路，不代表已经完成真实 SFT/LoRA 训练。
- 可用于 SFT 的正向样本：`{positive_file.get('count', 0)}` 条。
- 幻觉或无依据强答反例：`{counterexample_file.get('count', 0)}` 条。
- 已授权样本：`{stats.get('authorized_samples', 0)}` 条；已人工复核样本：`{stats.get('reviewed_samples', 0)}` 条。
- 已授权且已人工复核样本：`{reviewed_authorized_count}` 条。

## 2. 数据来源与准入规则

| 规则 | 说明 |
|---|---|
| 用户授权 | 仅使用 `data_contribution_consent=true` 的本次案例 |
| 人工复核 | 仅使用 `training_sample_review.review_status=reviewed` 的样本 |
| 正向样本 | 要求 `has_hallucination=false`，并具备高质量、追问价值或报告可执行性信号 |
| 反例样本 | 带幻觉或无依据强答标记的样本单独沉淀，不混入正向训练目标 |

## 3. 去标识化与保留字段

- 删除或遮挡：姓名、手机号、邮箱、证件号、学号、详细住址、文件名中的个人标识。
- 为保证岗位诊断和训练质量，可能保留：学校、专业、教育经历、实习/项目经历、技能、目标岗位、面试问答、报告摘要和人工评分。
- 当前口径是去标识化/脱敏，不写“完全匿名化”。

## 4. 样本分层

| 样本层 | 数量 | 用途 |
|---|---:|---|
| 正向 SFT 样本 | {positive_file.get('count', 0)} | 训练后续追问生成、证据对齐表达和面试问题组织 |
| 幻觉反例样本 | {counterexample_file.get('count', 0)} | 约束模型不要把岗位知识写成候选人真实经历 |
| 高质量候选样本 | {stats.get('high_quality_samples', 0)} | 用于后续黄金样本筛选和评测基准 |

## 5. 岗位覆盖

| 目标岗位 | 已授权且已人工复核样本数 |
|---|---:|
{position_lines}

## 6. 可训练任务

1. 面试追问生成：围绕能力缺口、证据状态和候选人回答生成下一问。
2. 评分理由生成：学习人工评分中对证据对齐、问题质量和报告可执行性的判断。
3. 报告建议生成：把面试暴露的短板转化为可执行提升建议。
4. 学习任务生成：生成包含材料、练习、验收方式和预计耗时的学习任务。

## 7. 风险控制

- 未授权样本不导出、不进入微调准备数据。
- 岗位知识库只作为岗位要求、追问方向和表达参考，不能写成候选人真实经历。
- AI 自动评分不能冒充人工评分。
- C1/C2/C3 真实闭环仍需后续服务器跑测和 CSV 回填，本报告不能替代真实验收。

## 8. 下一步

1. 继续收集用户授权且人工复核的真实样本。
2. 当正向样本达到 30-50 条时，先做 JSONL 格式验证和小样本提示词/RAG 对照。
3. 当样本达到 100-300 条时，再进入轻量 SFT 或 LoRA/QLoRA 实验。
4. 用证据对齐率、幻觉率、追问质量、报告可执行性和 AI/人工评分差异做对照评估。
"""
        preview = {
            "schema_version": FINE_TUNING_READINESS_REPORT_VERSION,
            "generated_at": generated_at,
            "stats": {
                **stats,
                "reviewed_authorized_samples": reviewed_authorized_count,
            },
            "top_positions": top_positions,
            "sections": [
                "当前结论",
                "数据来源与准入规则",
                "去标识化与保留字段",
                "样本分层",
                "岗位覆盖",
                "可训练任务",
                "风险控制",
                "下一步",
            ],
        }
        preview, _ = cls._sanitize_export_payload(preview)
        clean_markdown, _ = cls._redact_direct_identifiers(markdown)
        _, remaining = cls._redact_direct_identifiers(clean_markdown)
        if remaining:
            raise ValueError("Fine-tuning readiness report still contains direct personal identifiers")
        cls._assert_no_direct_identifier(preview)
        cls._assert_no_direct_identifier(clean_markdown)
        return {
            "preview": preview,
            "markdown": clean_markdown,
        }

    @classmethod
    def build_evaluation_dataset_bundle(
        cls,
        samples: Sequence[Dict[str, Any]],
        include_user_email: bool = False,
    ) -> Dict[str, Any]:
        exported_at = datetime.now(timezone.utc).isoformat()
        dataset_entries: Dict[str, List[Dict[str, Any]]] = {
            item["dataset_type"]: [] for item in EVALUATION_DATASET_DEFINITIONS
        }
        example_ids: Dict[str, List[int]] = {
            item["dataset_type"]: [] for item in EVALUATION_DATASET_DEFINITIONS
        }
        reviewed_samples = 0

        for sample in samples:
            review = sample.get("training_sample_review") or {}
            if review.get("review_status") == "reviewed":
                reviewed_samples += 1

            membership = cls._match_evaluation_datasets(sample)
            interview_id = int((sample.get("interview") or {}).get("id") or 0)
            for dataset_type, matched_rules in membership.items():
                dataset_sample = json.loads(
                    json.dumps(sample, ensure_ascii=False, default=cls._json_safe)
                )
                dataset_sample["dataset_membership"] = {
                    "dataset_type": dataset_type,
                    "matched_rules": matched_rules,
                }
                dataset_entries[dataset_type].append(dataset_sample)
                if interview_id and interview_id not in example_ids[dataset_type] and len(example_ids[dataset_type]) < 5:
                    example_ids[dataset_type].append(interview_id)

        preview_datasets = []
        manifest_datasets = []
        files: Dict[str, str] = {}
        for definition in EVALUATION_DATASET_DEFINITIONS:
            dataset_type = definition["dataset_type"]
            filename = definition["filename"]
            items = dataset_entries[dataset_type]
            files[filename] = "\n".join(
                json.dumps(item, ensure_ascii=False) for item in items
            )
            dataset_preview = {
                "dataset_type": dataset_type,
                "filename": filename,
                "label": definition["label"],
                "description": definition["description"],
                "count": len(items),
                "example_interview_ids": example_ids[dataset_type],
                "rules": definition["rules"],
            }
            preview_datasets.append(dataset_preview)
            manifest_datasets.append(dataset_preview)

        filters = {
            "base_requirements": [
                "status=completed",
                "data_contribution_consent=true",
                "sample_boundary.sample_origin=real_authorized",
                "sample_boundary.candidate_answer_source=human",
                "sample_boundary.for_real_sft=true",
                "training_sample_review.review_status=reviewed",
            ],
            "thresholds": {
                "golden_cases_min_score": 7.5,
                "followup_quality_cases_min_score": 6.0,
                "report_quality_cases_min_score": 6.0,
            },
            "overlap_allowed": True,
            "pii_included": include_user_email,
        }

        preview = {
            "schema_version": EVALUATION_DATASET_SCHEMA_VERSION,
            "generated_at": exported_at,
            "filters": filters,
            "stats": {
                "completed_samples": len(samples),
                "reviewed_samples": reviewed_samples,
                "dataset_assignments": sum(len(items) for items in dataset_entries.values()),
            },
            "datasets": preview_datasets,
        }
        fine_tuning_bundle = cls.build_fine_tuning_dataset_bundle(samples)
        preview["fine_tuning"] = fine_tuning_bundle["preview"]
        manifest = {
            "schema_version": EVALUATION_DATASET_SCHEMA_VERSION,
            "exported_at": exported_at,
            "filters": filters,
            "datasets": manifest_datasets,
            "fine_tuning": fine_tuning_bundle["preview"],
            "counts": {
                definition["filename"]: len(dataset_entries[definition["dataset_type"]])
                for definition in EVALUATION_DATASET_DEFINITIONS
            },
            "pii_included": include_user_email,
        }
        files.update(fine_tuning_bundle["files"])
        files = cls._sanitize_export_files(files)
        return {
            "preview": preview,
            "manifest": manifest,
            "files": files,
        }

    @classmethod
    def build_evaluation_dataset_zip(cls, bundle: Dict[str, Any]) -> bytes:
        manifest, _ = cls._sanitize_export_payload(bundle.get("manifest") or {})
        cls._assert_no_direct_identifier(manifest)
        files = cls._sanitize_export_files(bundle.get("files") or {})
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(
                "manifest.json",
                json.dumps(manifest, ensure_ascii=False, indent=2),
            )
            for filename, content in files.items():
                archive.writestr(filename, content or "")
        return buffer.getvalue()
