"""Resume evidence extraction and interview blueprint building."""

import json
import logging
import re
from typing import Any, Dict, List, Optional, Sequence
from app.services.client.llm.constants import (
    RESUME_EVIDENCE_DOMAIN_TERMS,
    RESUME_EVIDENCE_AMBIGUITY_TERMS,
)

logger = logging.getLogger(__name__)


class ResumeEvidenceBlueprintMixin:
    """Resume evidence extraction and interview blueprint building. Mixed into AIService; call siblings through ``cls``."""

    @classmethod
    def _normalize_named_evidence_list(
        cls,
        items: Any,
        name_key: str,
        evidence_key: str,
        limit: int = 8,
    ) -> List[Dict[str, str]]:
        normalized: List[Dict[str, str]] = []
        seen = set()
        raw_items = items or []
        if isinstance(raw_items, (str, dict)):
            raw_items = [raw_items]
        for item in raw_items:
            if isinstance(item, dict):
                name = cls._string_or_empty(
                    item.get(name_key)
                    or item.get("title")
                    or item.get("name")
                    or item.get("skill")
                    or item.get("metric")
                    or item.get("value")
                )
                evidence = cls._string_or_empty(
                    item.get(evidence_key)
                    or item.get("evidence")
                    or item.get("description")
                    or item.get("detail")
                    or item.get("summary")
                    or item.get("claim")
                )
            else:
                name = cls._string_or_empty(item)
                evidence = ""
            if not name:
                continue
            signature = (name, evidence)
            if signature in seen:
                continue
            seen.add(signature)
            normalized.append({name_key: name, evidence_key: evidence or name})
            if len(normalized) >= limit:
                break
        return normalized

    @classmethod
    def _build_resume_evidence_summary(cls, evidence: Dict[str, Any]) -> List[str]:
        summary: List[str] = []
        if evidence.get("projects"):
            summary.append(f"识别到 {len(evidence['projects'])} 个可追问项目证据点")
        if evidence.get("skills"):
            top_skills = "、".join(item.get("skill", "") for item in evidence["skills"][:3] if item.get("skill"))
            if top_skills:
                summary.append(f"核心技能证据集中在：{top_skills}")
        if evidence.get("metrics"):
            summary.append(f"发现 {len(evidence['metrics'])} 条量化结果或指标证据")
        if evidence.get("business_domain_terms"):
            summary.append("业务领域关键词：" + "、".join((evidence.get("business_domain_terms") or [])[:4]))
        if evidence.get("ambiguity_flags"):
            summary.append(f"存在 {len(evidence['ambiguity_flags'])} 处表述偏模糊，值得重点追问")
        if evidence.get("missing_evidence_flags"):
            summary.append(f"存在 {len(evidence['missing_evidence_flags'])} 个缺证据点，面试时需要重点核实")
        return summary[:6]

    @classmethod
    def _normalize_resume_evidence(cls, payload: Any) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("Resume evidence payload is not an object")
        normalized = {
            "projects": cls._normalize_named_evidence_list(payload.get("projects"), "title", "evidence", limit=6),
            "skills": cls._normalize_named_evidence_list(payload.get("skills"), "skill", "evidence", limit=10),
            "metrics": cls._normalize_named_evidence_list(payload.get("metrics"), "metric", "evidence", limit=8),
            "timeline_signals": cls._string_list(payload.get("timeline_signals"), limit=8),
            "role_scope": cls._string_list(payload.get("role_scope"), limit=8),
            "business_domain_terms": cls._string_list(payload.get("business_domain_terms"), limit=10),
            "ambiguity_flags": cls._string_list(payload.get("ambiguity_flags"), limit=8),
            "missing_evidence_flags": cls._string_list(payload.get("missing_evidence_flags"), limit=8),
            "followup_candidates": cls._string_list(payload.get("followup_candidates"), limit=10),
        }
        normalized["evidence_summary"] = cls._string_list(payload.get("evidence_summary"), limit=6)
        if not normalized["evidence_summary"]:
            normalized["evidence_summary"] = cls._build_resume_evidence_summary(normalized)
        return normalized

    @classmethod
    def _normalize_id_list(cls, values: Any, limit: int = 12) -> List[int]:
        ordered: List[int] = []
        for item in values or []:
            try:
                value = int(item)
            except (TypeError, ValueError):
                continue
            if value not in ordered:
                ordered.append(value)
            if len(ordered) >= limit:
                break
        return ordered

    @classmethod
    def _is_role_reference_text(cls, *values: Any) -> bool:
        tokens = (
            "kb",
            "knowledge",
            "knowledge_base",
            "rag",
            "slice",
            "position",
            "role profile",
            "岗位知识库",
            "知识库",
            "岗位画像",
            "岗位要求",
        )
        text = " ".join(cls._string_or_empty(value).lower() for value in values)
        return any(token in text for token in tokens)

    @classmethod
    def _is_candidate_evidence_source_text(cls, *values: Any) -> bool:
        tokens = (
            "resume",
            "resume_evidence",
            "candidate",
            "candidate_evidence",
            "interview",
            "interview_answer",
            "answer",
        )
        text = " ".join(cls._string_or_empty(value).lower() for value in values)
        return any(token in text for token in tokens)

    @classmethod
    def _split_candidate_and_role_ids(
        cls,
        *,
        evidence_ids: List[int],
        role_requirement_source_ids: List[int],
        role_reference: bool,
    ) -> tuple[List[int], List[int]]:
        if not role_reference:
            return evidence_ids, role_requirement_source_ids
        role_ids = cls._normalize_id_list([*role_requirement_source_ids, *evidence_ids])
        return [], role_ids

    @classmethod
    def _normalize_blueprint_requirement_list(
        cls,
        items: Any,
        support_level: str,
        limit: int = 8,
    ) -> List[Dict[str, Any]]:
        normalized: List[Dict[str, Any]] = []
        raw_items = items or []
        if isinstance(raw_items, (str, dict)):
            raw_items = [raw_items]
        for item in raw_items:
            if isinstance(item, dict):
                requirement = cls._string_or_empty(
                    item.get("requirement")
                    or item.get("title")
                    or item.get("focus")
                    or item.get("track")
                    or item.get("claim")
                )
                evidence = cls._string_or_empty(
                    item.get("evidence")
                    or item.get("reason")
                    or item.get("summary")
                    or item.get("support")
                )
                raw_source = cls._string_or_empty(item.get("source"))
                raw_evidence_ids = cls._normalize_id_list(item.get("evidence_ids"))
                role_requirement_source_ids = cls._normalize_id_list(
                    item.get("role_requirement_source_ids")
                    or item.get("calibration_slice_ids")
                    or item.get("slice_ids")
                    or item.get("used_slice_ids")
                )
                role_only_source = cls._is_role_reference_text(raw_source)
                role_reference_evidence = cls._is_role_reference_text(evidence, requirement)
                implicit_slice_reference = (
                    not raw_source
                    and bool(role_requirement_source_ids or raw_evidence_ids)
                    and role_reference_evidence
                )
                if role_reference_evidence or implicit_slice_reference:
                    role_only_source = True
                if role_only_source:
                    evidence_ids, role_requirement_source_ids = cls._split_candidate_and_role_ids(
                        evidence_ids=raw_evidence_ids,
                        role_requirement_source_ids=role_requirement_source_ids,
                        role_reference=True,
                    )
                    source = "role_calibration"
                else:
                    evidence_ids = raw_evidence_ids
                    source = raw_source or ("resume_gap" if support_level == "unsupported" else "resume_evidence")
                effective_level = cls._string_or_empty(item.get("support_level")) or support_level
                if role_only_source and effective_level == "strong":
                    effective_level = "weak"
            else:
                requirement = cls._string_or_empty(item)
                evidence = ""
                evidence_ids = []
                role_requirement_source_ids = []
                source = "resume_gap" if support_level == "unsupported" else "resume_evidence"
                effective_level = support_level
            if not requirement:
                continue
            normalized.append(
                {
                    "requirement": requirement,
                    "evidence": evidence,
                    "support_level": effective_level,
                    "source": source,
                    "candidate_evidence_source": source,
                    "evidence_ids": evidence_ids,
                    "role_requirement_source_ids": role_requirement_source_ids,
                }
            )
            if len(normalized) >= limit:
                break
        return normalized

    @classmethod
    def _normalize_high_risk_claim_groups(cls, items: Any, limit: int = 8) -> Dict[str, List[Dict[str, Any]]]:
        candidate_claims: List[Dict[str, Any]] = []
        role_calibration_claims: List[Dict[str, Any]] = []
        raw_items = items or []
        if isinstance(raw_items, (str, dict)):
            raw_items = [raw_items]
        for item in raw_items:
            if isinstance(item, dict):
                claim = cls._string_or_empty(
                    item.get("claim")
                    or item.get("title")
                    or item.get("requirement")
                    or item.get("summary")
                )
                risk_reason = cls._string_or_empty(
                    item.get("risk_reason")
                    or item.get("reason")
                    or item.get("why")
                    or item.get("evidence")
                )
                evidence = cls._string_or_empty(
                    item.get("evidence")
                    or item.get("support")
                    or item.get("quote")
                )
                raw_source = cls._string_or_empty(item.get("source"))
                evidence_ids = cls._normalize_id_list(item.get("evidence_ids"))
                role_requirement_source_ids = cls._normalize_id_list(
                    item.get("role_requirement_source_ids")
                    or item.get("calibration_slice_ids")
                    or item.get("slice_ids")
                    or item.get("used_slice_ids")
                )
                role_reference = cls._is_role_reference_text(raw_source, claim, evidence, risk_reason) or (
                    bool(role_requirement_source_ids) and not bool(evidence_ids)
                )
                if evidence_ids and not evidence and not cls._is_candidate_evidence_source_text(raw_source):
                    role_reference = True
                evidence_ids, role_requirement_source_ids = cls._split_candidate_and_role_ids(
                    evidence_ids=evidence_ids,
                    role_requirement_source_ids=role_requirement_source_ids,
                    role_reference=role_reference,
                )
            else:
                claim = cls._string_or_empty(item)
                risk_reason = ""
                evidence = ""
                evidence_ids = []
                role_requirement_source_ids = []
                role_reference = cls._is_role_reference_text(claim)
            if not claim:
                continue
            normalized_item = {
                "claim": claim,
                "risk_reason": risk_reason,
                "evidence": evidence,
                "evidence_ids": evidence_ids,
                "role_requirement_source_ids": role_requirement_source_ids,
            }
            if role_reference and not evidence_ids:
                role_calibration_claims.append(normalized_item)
            else:
                candidate_claims.append(normalized_item)
            if len(candidate_claims) >= limit:
                break
        return {
            "candidate_claims": candidate_claims[:limit],
            "role_calibration_claims": role_calibration_claims[:limit],
        }

    @classmethod
    def _normalize_high_risk_claims(cls, items: Any, limit: int = 8) -> List[Dict[str, Any]]:
        return cls._normalize_high_risk_claim_groups(items, limit=limit)["candidate_claims"]

    @classmethod
    def _normalize_blueprint_track_list(cls, items: Any, limit: int = 6) -> List[Dict[str, Any]]:
        normalized: List[Dict[str, Any]] = []
        raw_items = items or []
        if isinstance(raw_items, (str, dict)):
            raw_items = [raw_items]
        for item in raw_items:
            if isinstance(item, dict):
                track = cls._string_or_empty(
                    item.get("track")
                    or item.get("title")
                    or item.get("requirement")
                    or item.get("focus")
                )
                reason = cls._string_or_empty(
                    item.get("reason")
                    or item.get("why")
                    or item.get("evidence")
                    or item.get("summary")
                )
                requirement_status = cls._string_or_empty(
                    item.get("requirement_status") or item.get("status")
                ) or "weak"
                raw_source = cls._string_or_empty(item.get("source"))
                evidence_ids = cls._normalize_id_list(item.get("evidence_ids"))
                role_requirement_source_ids = cls._normalize_id_list(
                    item.get("role_requirement_source_ids")
                    or item.get("calibration_slice_ids")
                    or item.get("slice_ids")
                    or item.get("used_slice_ids")
                )
                evidence_ids, role_requirement_source_ids = cls._split_candidate_and_role_ids(
                    evidence_ids=evidence_ids,
                    role_requirement_source_ids=role_requirement_source_ids,
                    role_reference=cls._is_role_reference_text(raw_source, reason, track),
                )
            else:
                track = cls._string_or_empty(item)
                reason = ""
                requirement_status = "weak"
                evidence_ids = []
                role_requirement_source_ids = []
            if not track:
                continue
            normalized.append(
                {
                    "track": track,
                    "reason": reason,
                    "requirement_status": requirement_status,
                    "evidence_ids": evidence_ids,
                    "role_requirement_source_ids": role_requirement_source_ids,
                }
            )
            if len(normalized) >= limit:
                break
        return normalized

    @classmethod
    def _build_interview_blueprint_summary(cls, blueprint: Dict[str, Any]) -> List[str]:
        summary: List[str] = []
        if blueprint.get("matched_requirements"):
            summary.append(
                f"Matched requirements: {len(blueprint.get('matched_requirements') or [])}"
            )
        if blueprint.get("weakly_supported_requirements"):
            summary.append(
                f"Weak requirements: {len(blueprint.get('weakly_supported_requirements') or [])}"
            )
        if blueprint.get("unsupported_requirements"):
            summary.append(
                f"Unsupported requirements: {len(blueprint.get('unsupported_requirements') or [])}"
            )
        if blueprint.get("high_risk_claims"):
            summary.append(
                f"High-risk claims: {len(blueprint.get('high_risk_claims') or [])}"
            )
        if blueprint.get("training_focus"):
            summary.append(
                "Training focus: " + "; ".join((blueprint.get("training_focus") or [])[:3])
            )
        if blueprint.get("priority_question_tracks"):
            summary.append(
                "Priority tracks: "
                + "; ".join(
                    item.get("track", "")
                    for item in (blueprint.get("priority_question_tracks") or [])[:3]
                    if item.get("track")
                )
            )
        return summary[:6]

    @classmethod
    def _normalize_interview_blueprint(cls, payload: Any) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("Interview blueprint payload is not an object")
        blueprint_evidence = payload.get("blueprint_evidence") or {}
        if not isinstance(blueprint_evidence, dict):
            blueprint_evidence = {}
        high_risk_claim_groups = cls._normalize_high_risk_claim_groups(
            payload.get("high_risk_claims"),
            limit=8,
        )
        normalized = {
            "matched_requirements": cls._normalize_blueprint_requirement_list(
                payload.get("matched_requirements"),
                support_level="strong",
                limit=8,
            ),
            "weakly_supported_requirements": cls._normalize_blueprint_requirement_list(
                payload.get("weakly_supported_requirements"),
                support_level="weak",
                limit=8,
            ),
            "unsupported_requirements": cls._normalize_blueprint_requirement_list(
                payload.get("unsupported_requirements"),
                support_level="unsupported",
                limit=8,
            ),
            "high_risk_claims": high_risk_claim_groups["candidate_claims"],
            "role_calibration_claims": high_risk_claim_groups["role_calibration_claims"],
            "priority_question_tracks": cls._normalize_blueprint_track_list(
                payload.get("priority_question_tracks"),
                limit=6,
            ),
            "training_focus": cls._string_list(payload.get("training_focus"), limit=6),
            "blueprint_evidence": {
                "resume_evidence_summary": cls._string_list(
                    blueprint_evidence.get("resume_evidence_summary") or blueprint_evidence.get("resume_summary"),
                    limit=6,
                ),
                "resume_followup_candidates": cls._string_list(
                    blueprint_evidence.get("resume_followup_candidates")
                    or blueprint_evidence.get("followup_candidates"),
                    limit=6,
                ),
                "slice_ids": cls._normalize_id_list(
                    blueprint_evidence.get("slice_ids") or blueprint_evidence.get("retrieved_slice_ids")
                ),
                "slice_summaries": cls._string_list(
                    blueprint_evidence.get("slice_summaries") or blueprint_evidence.get("evidence_summary"),
                    limit=6,
                ),
                "knowledge_base_title": cls._string_or_empty(blueprint_evidence.get("knowledge_base_title")),
                "target_position": cls._string_or_empty(blueprint_evidence.get("target_position")),
            },
        }
        normalized["evidence_summary"] = cls._string_list(payload.get("evidence_summary"), limit=6)
        if not normalized["evidence_summary"]:
            normalized["evidence_summary"] = cls._build_interview_blueprint_summary(normalized)
        return normalized

    @classmethod
    def build_resume_evidence_fallback(cls, parsed_resume: Optional[dict]) -> Dict[str, Any]:
        resume = parsed_resume or {}
        text_chunks = cls._resume_text_chunks(resume)
        projects = cls._normalize_named_evidence_list(resume.get("projects"), "title", "evidence", limit=6)
        skills = cls._normalize_named_evidence_list(resume.get("skills"), "skill", "evidence", limit=10)
        metrics: List[Dict[str, str]] = []
        seen_metrics = set()
        for chunk in text_chunks:
            for match in re.findall(r"\d+(?:\.\d+)?\s*(?:%|ms|秒|分钟|小时|天|周|月|年|万|千|百万|亿|k|K|w|W)", chunk):
                value = match.strip()
                if value in seen_metrics:
                    continue
                seen_metrics.add(value)
                metrics.append({"metric": value, "evidence": cls._trim_text(chunk, 120)})
                if len(metrics) >= 8:
                    break
            if len(metrics) >= 8:
                break
        timeline_signals: List[str] = []
        role_scope: List[str] = []
        ambiguity_flags: List[str] = []
        seen_domains = set()
        business_domain_terms: List[str] = []
        for chunk in text_chunks:
            years = re.findall(r"(20\d{2}(?:\s*[-/~至到]\s*20\d{2}|年)?)", chunk)
            for year in years:
                text = year.strip()
                if text and text not in timeline_signals:
                    timeline_signals.append(text)
                    if len(timeline_signals) >= 8:
                        break
            lowered = chunk.lower()
            for term in RESUME_EVIDENCE_DOMAIN_TERMS:
                if term.lower() in lowered and term not in seen_domains:
                    seen_domains.add(term)
                    business_domain_terms.append(term)
            for term in RESUME_EVIDENCE_AMBIGUITY_TERMS:
                if term in chunk:
                    flag = cls._trim_text(chunk, 120)
                    if flag and flag not in ambiguity_flags:
                        ambiguity_flags.append(flag)
                        if len(ambiguity_flags) >= 8:
                            break
            if any(keyword in chunk for keyword in ("负责", "主导", "带领", "设计", "推进", "落地", "优化")):
                scope = cls._trim_text(chunk, 120)
                if scope and scope not in role_scope:
                    role_scope.append(scope)
        missing_evidence_flags: List[str] = []
        if not metrics:
            missing_evidence_flags.append("简历中缺少明确的量化结果或指标数据")
        if not projects:
            missing_evidence_flags.append("简历中缺少足够明确的项目证据")
        if not timeline_signals:
            missing_evidence_flags.append("简历中的时间线信号较弱，经历起止时间不够清晰")
        followup_candidates: List[str] = []
        for item in projects[:3]:
            followup_candidates.append(f"追问项目“{item['title']}”中的真实职责、技术决策与交付结果")
        for item in metrics[:2]:
            followup_candidates.append(f"追问指标“{item['metric']}”的口径、基线和候选人实际贡献")
        if ambiguity_flags:
            followup_candidates.append("追问表述模糊的经历，确认候选人是主导、负责还是参与支持")
        evidence = {
            "projects": projects,
            "skills": skills,
            "metrics": metrics,
            "timeline_signals": timeline_signals[:8],
            "role_scope": role_scope[:8],
            "business_domain_terms": business_domain_terms[:10],
            "ambiguity_flags": ambiguity_flags[:8],
            "missing_evidence_flags": missing_evidence_flags[:8],
            "followup_candidates": followup_candidates[:10],
        }
        evidence["evidence_summary"] = cls._build_resume_evidence_summary(evidence)
        return evidence

    @classmethod
    async def extract_resume_evidence(
        cls,
        parsed_resume: dict,
        target_position: str,
        ai_config: Optional[Dict] = None,
    ) -> dict:
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a resume evidence extractor. Return pure JSON only. "
                    "Work strictly from the parsed resume JSON provided by the user. "
                    "Do not invent candidate experience, business context, metrics, project responsibilities, or timeline details. "
                    "If evidence is weak or missing, put the uncertainty into ambiguity_flags or missing_evidence_flags instead of filling fake details. "
                    "Schema: "
                    '{"projects":[{"title":"","evidence":""}],"skills":[{"skill":"","evidence":""}],'
                    '"metrics":[{"metric":"","evidence":""}],"timeline_signals":[""],"role_scope":[""],'
                    '"business_domain_terms":[""],"ambiguity_flags":[""],"missing_evidence_flags":[""],'
                    '"followup_candidates":[""],"evidence_summary":[""]}. '
                    "Reply in Simplified Chinese."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Target position: {target_position}\n"
                    f"Parsed resume JSON: {cls._resume_snapshot(parsed_resume)}"
                ),
            },
        ]
        result = await cls._chat(messages, temperature=0.2, ai_config=ai_config)
        payload = await cls._extract_or_repair_json(
            result,
            'JSON object with keys: projects, skills, metrics, timeline_signals, role_scope, business_domain_terms, ambiguity_flags, missing_evidence_flags, followup_candidates, evidence_summary',
            ai_config=ai_config,
            expected_type="object",
            required_keys=["projects", "skills", "metrics", "evidence_summary"],
            parser_label="resume_evidence",
        )
        return cls._normalize_resume_evidence(payload)

    @classmethod
    def build_interview_blueprint_fallback(
        cls,
        parsed_resume: Optional[dict],
        target_position: str,
        resume_evidence: Optional[dict] = None,
        knowledge_base: Optional[dict] = None,
        question_plan: Optional[Sequence[Dict]] = None,
    ) -> Dict[str, Any]:
        evidence = resume_evidence or {}
        matched_requirements: List[Dict[str, Any]] = []
        weak_requirements: List[Dict[str, Any]] = []
        unsupported_requirements: List[Dict[str, Any]] = []
        high_risk_claims: List[Dict[str, Any]] = []
        priority_question_tracks: List[Dict[str, Any]] = []

        slice_ids: List[int] = []
        slice_summaries: List[str] = []
        for item in question_plan or []:
            for slice_item in (item.get("selected_slices") or [])[:2]:
                try:
                    slice_id = int(slice_item.get("slice_id"))
                except (TypeError, ValueError):
                    slice_id = None
                if slice_id and slice_id not in slice_ids:
                    slice_ids.append(slice_id)
                title = cls._string_or_empty(slice_item.get("title"))
                reason = cls._string_list(slice_item.get("routing_reasons"), limit=2)
                if title:
                    summary = title if not reason else f"{title}: {'; '.join(reason)}"
                    if summary not in slice_summaries:
                        slice_summaries.append(summary)

        for item in (evidence.get("skills") or [])[:3]:
            matched_requirements.append(
                {
                    "requirement": f"Demonstrate {item.get('skill')} in role-relevant scenarios",
                    "evidence": item.get("evidence") or item.get("skill"),
                    "support_level": "strong",
                    "source": "resume_evidence",
                    "evidence_ids": [],
                    "role_requirement_source_ids": slice_ids[:2],
                }
            )
        for item in (evidence.get("projects") or [])[:2]:
            matched_requirements.append(
                {
                    "requirement": f"Explain project delivery around {item.get('title')}",
                    "evidence": item.get("evidence") or item.get("title"),
                    "support_level": "strong",
                    "source": "resume_evidence",
                    "evidence_ids": [],
                    "role_requirement_source_ids": slice_ids[:2],
                }
            )
        for item in (evidence.get("ambiguity_flags") or [])[:3]:
            weak_requirements.append(
                {
                    "requirement": item,
                    "evidence": "Resume evidence exists but is ambiguous and needs verification.",
                    "support_level": "weak",
                    "source": "resume_evidence",
                    "evidence_ids": [],
                    "role_requirement_source_ids": slice_ids[:2],
                }
            )
            high_risk_claims.append(
                {
                    "claim": item,
                    "risk_reason": "The resume wording is ambiguous and can be challenged in follow-up questions.",
                    "evidence": item,
                    "evidence_ids": [],
                    "role_requirement_source_ids": slice_ids[:2],
                }
            )
        for item in (evidence.get("missing_evidence_flags") or [])[:4]:
            unsupported_requirements.append(
                {
                    "requirement": item,
                    "evidence": "",
                    "support_level": "unsupported",
                    "source": "resume_gap",
                    "evidence_ids": [],
                    "role_requirement_source_ids": slice_ids[:2],
                }
            )
        for item in (evidence.get("followup_candidates") or [])[:4]:
            priority_question_tracks.append(
                {
                    "track": item,
                    "reason": "Resume evidence suggests this is worth probing early.",
                    "requirement_status": "weak",
                    "evidence_ids": [],
                    "role_requirement_source_ids": slice_ids[:2],
                }
            )

        training_focus = cls._string_list(
            [
                *(item.get("track") for item in priority_question_tracks if item.get("track")),
                *(item.get("requirement") for item in unsupported_requirements if item.get("requirement")),
                *(item.get("claim") for item in high_risk_claims if item.get("claim")),
            ],
            limit=6,
        )
        blueprint = {
            "matched_requirements": matched_requirements[:6],
            "weakly_supported_requirements": weak_requirements[:6],
            "unsupported_requirements": unsupported_requirements[:6],
            "high_risk_claims": high_risk_claims[:6],
            "priority_question_tracks": priority_question_tracks[:5],
            "training_focus": training_focus,
            "blueprint_evidence": {
                "resume_evidence_summary": cls._string_list(
                    evidence.get("evidence_summary"),
                    limit=6,
                ),
                "resume_followup_candidates": cls._string_list(
                    evidence.get("followup_candidates"),
                    limit=6,
                ),
                "slice_ids": slice_ids[:8],
                "slice_summaries": slice_summaries[:6],
                "knowledge_base_title": cls._string_or_empty((knowledge_base or {}).get("title")),
                "target_position": target_position,
            },
        }
        blueprint["evidence_summary"] = cls._build_interview_blueprint_summary(blueprint)
        return cls._normalize_interview_blueprint(blueprint)

    @classmethod
    async def extract_interview_blueprint(
        cls,
        parsed_resume: dict,
        target_position: str,
        resume_evidence: Optional[dict] = None,
        knowledge_base: Optional[dict] = None,
        question_plan: Optional[Sequence[Dict]] = None,
        ai_config: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        messages = [
            {
                "role": "system",
                "content": (
                    "You are an interview blueprint planner for a mock interview system. "
                    "Return pure JSON only. "
                    "Stay grounded in the parsed resume, resume evidence, routed knowledge slices, and target position. "
                    "Do not invent candidate experience, ownership, metrics, or JD requirements that are unsupported. "
                    "Candidate evidence can only come from the resume or interview answers; routed knowledge slices are role-calibration sources only. "
                    "Never use a knowledge-base slice as proof that the candidate has real experience. "
                    "If evidence is weak, put it into weakly_supported_requirements or unsupported_requirements. "
                    "Schema: "
                    '{"matched_requirements":[{"requirement":"","evidence":"","support_level":"strong","source":"resume_evidence","candidate_evidence_source":"resume_evidence","evidence_ids":[1],"role_requirement_source_ids":[101]}],'
                    '"weakly_supported_requirements":[{"requirement":"","evidence":"","support_level":"weak","source":"resume_evidence","candidate_evidence_source":"resume_evidence","evidence_ids":[1],"role_requirement_source_ids":[101]}],'
                    '"unsupported_requirements":[{"requirement":"","evidence":"","support_level":"unsupported","source":"resume_gap","candidate_evidence_source":"resume_gap","evidence_ids":[],"role_requirement_source_ids":[101]}],'
                    '"high_risk_claims":[{"claim":"","risk_reason":"","evidence":"","evidence_ids":[1]}],'
                    '"role_calibration_claims":[{"claim":"","risk_reason":"","evidence":"","role_requirement_source_ids":[101]}],'
                    '"priority_question_tracks":[{"track":"","reason":"","requirement_status":"weak","evidence_ids":[1],"role_requirement_source_ids":[101]}],'
                    '"training_focus":[""],'
                    '"blueprint_evidence":{"resume_evidence_summary":[""],"resume_followup_candidates":[""],"slice_ids":[1],"slice_summaries":[""],"knowledge_base_title":"","target_position":""},'
                    '"evidence_summary":[""]}. '
                    "Reply in Simplified Chinese."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Target position: {target_position}\n"
                    f"Resume JSON: {cls._resume_snapshot(parsed_resume)}\n"
                    f"Resume evidence JSON: {json.dumps(resume_evidence or {}, ensure_ascii=False)}\n"
                    f"{cls._build_knowledge_base_context(knowledge_base)}\n"
                    f"{cls._build_question_plan_context(question_plan)}"
                ),
            },
        ]
        result = await cls._chat(messages, temperature=0.25, ai_config=ai_config)
        payload = await cls._extract_or_repair_json(
            result,
            "JSON object with matched_requirements, weakly_supported_requirements, unsupported_requirements, high_risk_claims, role_calibration_claims, priority_question_tracks, training_focus, blueprint_evidence, evidence_summary",
            ai_config=ai_config,
            expected_type="object",
            required_keys=["matched_requirements", "high_risk_claims", "role_calibration_claims", "evidence_summary"],
            parser_label="interview_blueprint",
        )
        return cls._normalize_interview_blueprint(payload)
