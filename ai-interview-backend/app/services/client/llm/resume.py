"""Resume parsing, analysis and polishing."""

import json
import logging
import re
from typing import Any, Dict, List, Optional, Sequence
from app.services.client.resume_evaluation_snapshot import snapshot_from_payload


logger = logging.getLogger(__name__)


class ResumeAnalysisMixin:
    """Resume parsing, analysis and polishing. Mixed into AIService; call siblings through ``cls``."""

    @classmethod
    async def parse_resume(cls, resume_text: str, ai_config: Optional[Dict] = None) -> dict:
        messages = [
            {
                "role": "system",
                "content": (
                    "You are an expert resume parser. Return pure JSON only. "
                    "Extract: name, education, skills, experience, projects, summary. "
                    "Keep skills/experience/projects as arrays. "
                    "Do not invent candidate experience, metrics, project details, or business context that are absent from the resume text. "
                    "If the source text is ambiguous, preserve the ambiguity instead of making it more specific. "
                    "Reply in Simplified Chinese when text needs summarization."
                ),
            },
            {
                "role": "user",
                "content": f"Resume text:\n{resume_text}",
            },
        ]
        result = await cls._chat(messages, temperature=0.2, ai_config=ai_config)
        try:
            payload = await cls._extract_or_repair_json(
                result,
                'JSON object with keys: name, education, skills, experience, projects, summary',
                ai_config=ai_config,
                expected_type="object",
                required_keys=["name", "education", "skills", "experience", "projects", "summary"],
                parser_label="resume_parse",
            )
        except json.JSONDecodeError as exc:
            logger.warning("Resume parse JSON malformed after repair, using deterministic fallback: %s", exc)
            return cls.build_resume_parse_fallback(resume_text)
        return cls._normalize_parsed_resume(payload, source_text=resume_text)

    @classmethod
    def _resume_value_to_text(cls, value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, str):
            return re.sub(r"\s+", " ", value).strip()
        if isinstance(value, (int, float, bool)):
            return str(value)
        if isinstance(value, dict):
            preferred_keys = (
                "title",
                "name",
                "school",
                "major",
                "degree",
                "company",
                "role",
                "position",
                "skill",
                "evidence",
                "description",
                "summary",
                "content",
                "details",
                "technologies",
                "result",
            )
            parts = [
                cls._resume_value_to_text(value.get(key))
                for key in preferred_keys
                if value.get(key) is not None
            ]
            if not parts:
                parts = [cls._resume_value_to_text(item) for item in list(value.values())[:8]]
            return re.sub(r"\s+", " ", " ".join(part for part in parts if part)).strip()
        if isinstance(value, (list, tuple, set)):
            return re.sub(
                r"\s+",
                " ",
                " ".join(
                    part
                    for part in (cls._resume_value_to_text(item) for item in value)
                    if part
                ),
            ).strip()
        return str(value).strip()

    @classmethod
    def _normalize_resume_list(cls, value: Any, limit: int = 8) -> List[str]:
        if value is None:
            return []
        raw_items = value if isinstance(value, list) else [value]
        normalized: List[str] = []
        seen = set()
        for item in raw_items:
            text = cls._resume_value_to_text(item)
            if not text or text in seen:
                continue
            seen.add(text)
            normalized.append(text)
            if len(normalized) >= limit:
                break
        return normalized

    @classmethod
    def _normalize_parsed_resume(cls, payload: Any, source_text: str = "") -> Dict[str, Any]:
        if not isinstance(payload, dict):
            fallback = cls.build_resume_parse_fallback(source_text)
            fallback["summary"] = fallback.get("summary") or "AI 返回的简历解析结果不是对象结构，已使用文本兜底解析。"
            return fallback

        fallback = cls.build_resume_parse_fallback(source_text) if source_text else {}
        normalized = {
            "name": cls._resume_value_to_text(payload.get("name")) or fallback.get("name", ""),
            "education": cls._resume_value_to_text(payload.get("education")) or fallback.get("education", ""),
            "skills": cls._normalize_resume_list(payload.get("skills"), limit=16) or fallback.get("skills", []),
            "experience": cls._normalize_resume_list(payload.get("experience"), limit=8)
            or fallback.get("experience", []),
            "projects": cls._normalize_resume_list(payload.get("projects"), limit=8)
            or fallback.get("projects", []),
            "summary": cls._resume_value_to_text(payload.get("summary")) or fallback.get("summary", ""),
        }
        if not normalized["summary"]:
            evidence_parts = [normalized["education"], *normalized["skills"][:5], *normalized["projects"][:2]]
            normalized["summary"] = cls._trim_text("；".join(part for part in evidence_parts if part), 260)
        return normalized

    @classmethod
    def _extract_resume_section(cls, text: str, start_markers: Sequence[str], end_markers: Sequence[str]) -> str:
        start_index = -1
        for marker in start_markers:
            index = text.find(marker)
            if index >= 0 and (start_index < 0 or index < start_index):
                start_index = index + len(marker)
        if start_index < 0:
            return ""
        end_index = len(text)
        for marker in end_markers:
            index = text.find(marker, start_index)
            if index >= 0:
                end_index = min(end_index, index)
        return text[start_index:end_index].strip()

    @classmethod
    def _split_resume_section_items(cls, section: str, limit: int = 6) -> List[str]:
        if not section:
            return []
        lines = [line.strip(" ｜|/-\t") for line in section.splitlines() if line.strip(" ｜|/-\t")]
        items: List[str] = []
        current: List[str] = []
        date_pattern = re.compile(r"(?:19|20)\d{2}\.\d{1,2}\s*[-~至到]\s*(?:19|20)\d{2}\.\d{1,2}|(?:19|20)\d{2}")
        for line in lines:
            starts_new = bool(date_pattern.search(line)) and current
            if starts_new:
                items.append(cls._trim_text(" ".join(current), 360))
                current = [line]
            else:
                current.append(line)
        if current:
            items.append(cls._trim_text(" ".join(current), 360))
        if not items:
            compact = re.sub(r"\s+", " ", section).strip()
            return [cls._trim_text(compact, 360)] if compact else []
        return [item for item in items if item][:limit]

    @classmethod
    def build_resume_parse_fallback(cls, resume_text: str) -> Dict[str, Any]:
        text = (resume_text or "").replace("\r", "\n")
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        compact = re.sub(r"\s+", " ", text).strip()

        name = ""
        for line in lines[:8]:
            if "@" in line or re.search(r"\d{5,}", line):
                continue
            if 1 < len(line) <= 24:
                name = line
                break

        education_section = cls._extract_resume_section(
            text,
            ("教育经历", "教育背景"),
            ("项目经历", "工作经历", "实习经历", "获奖经历", "技能", "校园经历"),
        )
        project_section = cls._extract_resume_section(
            text,
            ("项目经历", "项目经验"),
            ("获奖经历", "工作经历", "实习经历", "技能", "校园经历", "教育经历"),
        )
        experience_section = cls._extract_resume_section(
            text,
            ("工作经历", "实习经历", "校园经历"),
            ("项目经历", "获奖经历", "技能", "教育经历"),
        )

        skill_terms = [
            "Python",
            "Java",
            "JavaScript",
            "TypeScript",
            "SQL",
            "MySQL",
            "PostgreSQL",
            "Redis",
            "Docker",
            "FastAPI",
            "Django",
            "Flask",
            "Streamlit",
            "JSON",
            "OCR",
            "pypdf",
            "python-docx",
            "pytesseract",
            "pdf2image",
            "Pillow",
            "Excel",
            "产品",
            "需求拆解",
            "流程梳理",
            "规则设计",
            "数据整理",
        ]
        lowered = compact.lower()
        skills = []
        for term in skill_terms:
            if term.lower() in lowered and term not in skills:
                skills.append(term)

        projects = cls._split_resume_section_items(project_section, limit=6)
        experience = cls._split_resume_section_items(experience_section, limit=6)
        education = cls._trim_text(re.sub(r"\s+", " ", education_section).strip(), 260)

        summary_parts = []
        if education:
            summary_parts.append(education)
        if skills:
            summary_parts.append("技能线索：" + "、".join(skills[:8]))
        if projects:
            summary_parts.append("项目线索：" + projects[0])

        return {
            "name": name,
            "education": education,
            "skills": skills[:16],
            "experience": experience,
            "projects": projects,
            "summary": cls._trim_text("；".join(summary_parts) or compact, 360),
        }

    @classmethod
    def _declared_resume_skill_terms(
        cls,
        parsed_resume: Optional[dict],
        resume_evidence: Optional[dict] = None,
    ) -> List[str]:
        terms: List[str] = []

        def add_term(text: str) -> None:
            text = str(text or "").strip().strip("：:，,、；;|｜/()（）[]【】")
            text = re.sub(r"^(熟练使用|使用过|有一定|熟悉|掌握|了解|精通|具备|会)\s*", "", text).strip()
            if not text or len(text) > 50:
                return
            if text not in terms:
                terms.append(text)

        def add(value: Any) -> None:
            text = ""
            if isinstance(value, dict):
                text = str(value.get("skill") or value.get("name") or value.get("title") or "")
            else:
                text = str(value or "")
            text = text.strip()
            if not text:
                return
            add_term(text)
            for part in re.split(r"[、,，/；;|｜\n\t]+", text):
                add_term(part)

        for value in (parsed_resume or {}).get("skills") or []:
            add(value)
        for value in (resume_evidence or {}).get("skills") or []:
            add(value)
        return terms[:24]

    @classmethod
    def _sanitize_resume_analysis_skill_claims(
        cls,
        analysis: Dict[str, Any],
        declared_skills: List[str],
    ) -> Dict[str, Any]:
        if not isinstance(analysis, dict) or not declared_skills:
            return analysis
        normalized_terms = [
            (skill, re.sub(r"\s+", "", skill).lower())
            for skill in declared_skills
            if skill and re.sub(r"\s+", "", skill)
        ]
        negative_markers = (
            "缺少",
            "缺乏",
            "缺失",
            "没有",
            "未体现",
            "未提供",
            "未展示",
            "未掌握",
            "不会",
            "不具备",
            "欠缺",
            "薄弱",
            "短板",
            "不足",
            "掌握不足",
            "经验不足",
        )

        def mentions_skill(text: str, skill_normalized: str) -> bool:
            return bool(skill_normalized and skill_normalized in re.sub(r"\s+", "", text or "").lower())

        def rewrite(text: Any) -> str:
            original = str(text or "").strip()
            if not original:
                return original
            for skill, skill_normalized in normalized_terms:
                if mentions_skill(original, skill_normalized) and any(marker in original for marker in negative_markers):
                    if "证据" in original or "场景" in original or "项目" in original:
                        return original
                    return f"{skill} 已在技能栏声明；当前缺少能证明使用深度的项目、职责边界、生产场景或结果证据。"
            return original

        def sanitize_visible(value: Any) -> Any:
            if isinstance(value, str):
                return rewrite(value)
            if isinstance(value, list):
                return [sanitize_visible(item) for item in value]
            if isinstance(value, dict):
                return {key: sanitize_visible(item) for key, item in value.items()}
            return value

        for key, value in list(analysis.items()):
            if key == "missing_keywords":
                continue
            analysis[key] = sanitize_visible(value)

        missing = analysis.get("missing_keywords")
        if isinstance(missing, list):
            filtered = []
            verification_needed = cls._string_list(analysis.get("verification_needed_keywords"), limit=12)
            for value in missing:
                text = str(value or "").strip()
                if not text:
                    continue
                normalized = re.sub(r"\s+", "", text).lower()
                matched_skill = next(
                    (
                        skill
                        for skill, skill_normalized in normalized_terms
                        if normalized == skill_normalized or mentions_skill(text, skill_normalized)
                    ),
                    "",
                )
                if matched_skill:
                    rewritten = f"{matched_skill} 的可验证项目/生产场景证据"
                    if rewritten not in verification_needed:
                        verification_needed.append(rewritten)
                    continue
                filtered.append(text)
            analysis["missing_keywords"] = filtered
            if verification_needed:
                analysis["verification_needed_keywords"] = verification_needed[:12]
        return analysis

    @classmethod
    def build_resume_analysis_fallback(
        cls,
        parsed_resume: Optional[dict],
        target_position: str = "",
        resume_evidence: Optional[dict] = None,
    ) -> Dict[str, Any]:
        resume = parsed_resume or {}
        evidence = resume_evidence if isinstance(resume_evidence, dict) else {}
        declared_skills = cls._declared_resume_skill_terms(resume, evidence)
        evidence_projects = cls._normalize_named_evidence_list(
            evidence.get("projects") or resume.get("projects"),
            "title",
            "evidence",
            limit=5,
        )
        evidence_metrics = cls._normalize_named_evidence_list(
            evidence.get("metrics"),
            "metric",
            "evidence",
            limit=5,
        )
        evidence_summary = cls._string_list(evidence.get("evidence_summary"), limit=4)
        missing_evidence_flags = cls._string_list(evidence.get("missing_evidence_flags"), limit=4)

        score = 5.5
        if declared_skills:
            score += 0.6
        if evidence_projects:
            score += 0.7
        if evidence_metrics:
            score += 0.3
        if missing_evidence_flags:
            score -= min(0.4, len(missing_evidence_flags) * 0.1)
        score = round(max(4.5, min(score, 7.2)), 1)

        strengths: List[str] = []
        if declared_skills:
            strengths.append("技能栏已声明：" + "、".join(declared_skills[:8]))
        if evidence_projects:
            project_titles = "、".join(item.get("title", "") for item in evidence_projects[:3] if item.get("title"))
            if project_titles:
                strengths.append("简历包含可追问项目经历：" + project_titles)
        strengths.extend(evidence_summary[:2])
        if not strengths:
            strengths.append("已提供可解析的简历基础信息，可进入保守规则分析。")

        weaknesses: List[str] = []
        if declared_skills:
            weaknesses.append(
                "已声明的核心技能仍需要结合项目职责、生产场景、交付结果或指标进一步验证使用深度。"
            )
        if not evidence_projects:
            weaknesses.append("项目经历证据不足，需要补充具体职责边界、技术动作和交付结果。")
        if not evidence_metrics:
            weaknesses.append("缺少量化结果或可核验指标，当前难以判断项目实际效果。")
        weaknesses.extend(missing_evidence_flags[:2])

        suggestions = [
            "为每个核心技能补充一个对应项目场景，说明使用方式、负责范围、问题处理和结果。",
            "面试前准备项目追问材料，重点说明自己主导、负责或参与支持的边界。",
            "补充可核验的交付结果、性能指标、用户反馈或上线情况，提升证据深度。",
        ]
        if target_position:
            suggestions.append(f"围绕{target_position}整理岗位相关项目证据，避免只停留在技能罗列。")

        verification_needed = [
            f"{skill} 的可验证项目/生产场景证据"
            for skill in declared_skills[:12]
        ]

        return {
            "overall_score": score,
            "strengths": strengths[:6],
            "weaknesses": weaknesses[:6],
            "suggestions": suggestions[:6],
            "keyword_match": declared_skills[:12],
            "missing_keywords": [],
            "verification_needed_keywords": verification_needed,
            "summary": "AI 简历分析结构化输出异常，已使用保守规则兜底；结论仅基于已解析简历与候选人证据。",
            "analysis_source": "deterministic_fallback",
            "fallback_reason": "analysis_json_malformed",
            "llm_analysis_status": "json_malformed_after_repair",
        }

    @classmethod
    def _normalize_resume_analysis_payload(
        cls,
        payload: Any,
        parsed_resume: Optional[dict],
        target_position: str,
        resume_evidence: Optional[dict],
    ) -> Dict[str, Any]:
        fallback = cls.build_resume_analysis_fallback(
            parsed_resume,
            target_position,
            resume_evidence,
        )
        if not isinstance(payload, dict):
            fallback["fallback_reason"] = "analysis_payload_not_object"
            fallback["llm_analysis_status"] = "payload_not_object"
            return fallback

        normalized = dict(fallback)
        normalized["analysis_source"] = payload.get("analysis_source") or "llm"
        normalized.pop("fallback_reason", None)
        normalized["llm_analysis_status"] = payload.get("llm_analysis_status") or "ok"

        try:
            normalized["overall_score"] = round(
                max(0.0, min(float(payload.get("overall_score", fallback["overall_score"])), 10.0)),
                1,
            )
        except (TypeError, ValueError):
            normalized["overall_score"] = fallback["overall_score"]
            normalized["llm_analysis_status"] = "score_normalized"

        for key in ("strengths", "weaknesses", "suggestions", "keyword_match", "missing_keywords"):
            values = cls._string_list(payload.get(key), limit=12)
            normalized[key] = values if values else fallback.get(key, [])

        verification_needed = cls._string_list(payload.get("verification_needed_keywords"), limit=12)
        if verification_needed:
            normalized["verification_needed_keywords"] = verification_needed

        summary = cls._string_or_empty(payload.get("summary"))
        normalized["summary"] = summary or fallback["summary"]

        for key, value in payload.items():
            if key not in normalized:
                normalized[key] = value
        return normalized

    @classmethod
    async def analyze_resume(
        cls,
        parsed_resume: dict,
        target_position: str,
        resume_evidence: Optional[dict] = None,
        ai_config: Optional[Dict] = None,
    ) -> dict:
        declared_skills = cls._declared_resume_skill_terms(parsed_resume, resume_evidence)
        evidence_snapshot = json.dumps(
            {
                "projects": (resume_evidence or {}).get("projects", []),
                "skills": (resume_evidence or {}).get("skills", []),
                "metrics": (resume_evidence or {}).get("metrics", []),
                "evidence_summary": (resume_evidence or {}).get("evidence_summary", []),
                "ambiguity_flags": (resume_evidence or {}).get("ambiguity_flags", []),
                "missing_evidence_flags": (resume_evidence or {}).get("missing_evidence_flags", []),
                "followup_candidates": (resume_evidence or {}).get("followup_candidates", []),
            },
            ensure_ascii=False,
        )
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a senior recruiter and interview coach. "
                    "Analyze the resume for the target role and return pure JSON only. "
                    "Stay grounded in the parsed resume and resume evidence only. "
                    "Do not invent candidate experience, project ownership, metrics, or business outcomes. "
                    "If evidence is weak, describe it as insufficient or ambiguous instead of making hard claims. "
                    "Treat skills listed in the resume skills section as a declared baseline: count them as basic role fit, "
                    "but mark depth as needing verification when project, responsibility, production scenario, or outcome evidence is absent. "
                    "Never say the candidate lacks a skill that is explicitly declared; say they lack verifiable project/production evidence for that skill. "
                    "Schema: "
                    '{"overall_score":7.5,"strengths":[""],"weaknesses":[""],'
                    '"suggestions":[""],"keyword_match":[""],"missing_keywords":[""],"summary":""}. '
                    "Reply in Simplified Chinese."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Target position: {target_position}\n"
                    f"Parsed resume JSON: {json.dumps(parsed_resume, ensure_ascii=False)}\n"
                    f"Resume evidence JSON: {evidence_snapshot}"
                ),
            },
        ]
        result = await cls._chat(messages, temperature=0.4, ai_config=ai_config)
        try:
            parsed = await cls._extract_or_repair_json(
                result,
                'JSON object with keys: overall_score, strengths, weaknesses, suggestions, keyword_match, missing_keywords, summary',
                ai_config=ai_config,
                expected_type="object",
                required_keys=["overall_score", "strengths", "weaknesses", "suggestions", "keyword_match", "missing_keywords", "summary"],
                max_repair_rounds=2,
                parser_label="resume_analysis",
            )
        except json.JSONDecodeError as exc:
            logger.warning(
                "Resume analysis JSON malformed after repair, using deterministic fallback: %s",
                exc,
            )
            parsed = cls.build_resume_analysis_fallback(
                parsed_resume,
                target_position,
                resume_evidence,
            )
        normalized = cls._normalize_resume_analysis_payload(
            parsed,
            parsed_resume,
            target_position,
            resume_evidence,
        )
        return cls._sanitize_resume_analysis_skill_claims(normalized, declared_skills)

    @classmethod
    def _normalize_resume_polish_payload(
        cls,
        payload: Any,
        target_position: str,
        analysis: Optional[Dict],
        polish_mode: str,
        knowledge_context: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        data = payload if isinstance(payload, dict) else {}
        analysis = analysis or {}
        knowledge_context = knowledge_context if isinstance(knowledge_context, dict) else {}
        knowledge_sources = []
        for source in knowledge_context.get("sources") or []:
            if not isinstance(source, dict):
                continue
            knowledge_sources.append(
                {
                    "title": cls._string_or_empty(source.get("title")),
                    "target_position": cls._string_or_empty(source.get("target_position")),
                    "scope": cls._string_or_empty(source.get("scope")),
                    "is_member_submission": bool(source.get("is_member_submission")),
                }
            )
            if len(knowledge_sources) >= 3:
                break
        evaluation_snapshot = snapshot_from_payload(analysis)
        metrics = analysis.get("matching_metrics") or {}
        ability_profile = evaluation_snapshot.get("ability_profile") or analysis.get("ability_gap_profile") or metrics.get("ability_gap_profile") or {}
        top_gaps = ability_profile.get("top_gaps") or ability_profile.get("items") or []
        if not isinstance(top_gaps, list):
            top_gaps = []

        baseline = data.get("baseline") if isinstance(data.get("baseline"), dict) else {}
        baseline.update(
            {
                "target_position": target_position,
                "final_score": (evaluation_snapshot.get("scores") or {}).get("final_score", metrics.get("final_score", analysis.get("final_score"))),
                "keyword_coverage": (evaluation_snapshot.get("scores") or {}).get("keyword_coverage", metrics.get("keyword_coverage", analysis.get("keyword_coverage"))),
                "semantic_score": (evaluation_snapshot.get("scores") or {}).get("semantic_score", metrics.get("semantic_score", analysis.get("semantic_score"))),
                "rule_score": (evaluation_snapshot.get("scores") or {}).get("rule_score", metrics.get("rule_score", analysis.get("rule_score"))),
            }
        )

        suggestions: List[Dict[str, Any]] = []
        raw_suggestions = (
            data.get("section_suggestions")
            or data.get("suggestions")
            or data.get("polish_suggestions")
            or []
        )
        if isinstance(raw_suggestions, dict):
            raw_suggestions = [raw_suggestions]
        if isinstance(raw_suggestions, str):
            raw_suggestions = [{"section": "整体表达", "issue": raw_suggestions}]

        for item in raw_suggestions or []:
            if isinstance(item, str):
                item = {"section": "整体表达", "issue": item}
            if not isinstance(item, dict):
                continue
            section = cls._string_or_empty(item.get("section") or item.get("title")) or "简历表达"
            issue = cls._string_or_empty(item.get("issue") or item.get("problem") or item.get("reason"))
            rewritten = cls._string_or_empty(
                item.get("rewritten_text")
                or item.get("rewrite")
                or item.get("polished_text")
                or item.get("suggestion")
            )
            if not issue and not rewritten:
                continue
            suggestions.append(
                {
                    "section": section,
                    "issue": issue,
                    "evidence_basis": cls._string_or_empty(
                        item.get("evidence_basis") or item.get("evidence") or item.get("basis")
                    ),
                    "rewrite_strategy": cls._string_or_empty(
                        item.get("rewrite_strategy") or item.get("strategy")
                    ),
                    "rewritten_text": rewritten,
                    "risk_level": cls._string_or_empty(item.get("risk_level")) or "medium",
                    "risk_note": cls._string_or_empty(item.get("risk_note") or item.get("warning")),
                }
            )
            if len(suggestions) >= 8:
                break

        if not suggestions:
            for gap in top_gaps[:5]:
                if not isinstance(gap, dict):
                    continue
                ability_name = cls._string_or_empty(gap.get("name") or gap.get("ability_name")) or "岗位能力"
                evidence_status = cls._string_or_empty(gap.get("evidence_status")) or "missing"
                action_type = cls._string_or_empty(gap.get("action_type"))
                if evidence_status == "claimed_only" or action_type == "interview_verification":
                    issue = "该能力已在简历中声明，但缺少可验证的项目、职责边界或结果证据。"
                    rewrite_strategy = "保留已声明技能，但改成“使用场景 + 个人动作 + 结果/待补证据”的表达；没有真实案例时使用占位提示。"
                    rewritten_text = f"- {ability_name}：[补充一次真实使用场景、个人负责内容、技术/业务取舍和结果，用于验证技能声明深度]"
                    risk_level = "medium"
                    risk_note = "该能力不是缺失技能，而是需要通过面试或补充项目细节验证使用深度。"
                else:
                    issue = "当前简历对该岗位能力的证据不足。"
                    rewrite_strategy = "补充可验证项目、职责边界、产出和指标；没有真实经历时只能写待补充证据。"
                    rewritten_text = f"- {ability_name}：[补充真实项目/课程/实习中的具体做法、工具、结果或数据，不能虚构经历]"
                    risk_level = "high" if evidence_status == "missing" else "medium"
                    risk_note = "该能力需要进一步补充真实证据或通过面试验证。"
                suggestions.append(
                    {
                        "section": ability_name,
                        "issue": issue,
                        "evidence_basis": cls._string_or_empty(gap.get("evidence_basis")),
                        "rewrite_strategy": rewrite_strategy,
                        "rewritten_text": rewritten_text,
                        "risk_level": risk_level,
                        "risk_note": risk_note,
                    }
                )

        warnings = cls._string_list(
            data.get("risk_warnings") or data.get("warnings") or data.get("do_not_add_claims"),
            limit=8,
        )
        default_warning = "不得新增原简历中不存在的公司、项目、时间、技术栈、指标或职责。"
        if default_warning not in warnings:
            warnings.insert(0, default_warning)
        knowledge_warning = (
            "岗位知识库只用于岗位要求和表达方向，不能写成候选人的真实经历。"
        )
        if knowledge_sources and knowledge_warning not in warnings:
            warnings.insert(1, knowledge_warning)

        keyword_alignment = data.get("keyword_alignment")
        if not isinstance(keyword_alignment, list):
            keyword_alignment = []

        polished_markdown = cls._string_or_empty(
            data.get("polished_resume_markdown")
            or data.get("final_resume_markdown")
            or data.get("markdown")
        )
        if not polished_markdown:
            lines = [
                f"# 面向「{target_position}」的简历润色稿",
                "",
                "> 说明：以下内容只基于原简历和岗位要求改写；方括号内容需要用户补充真实证据后才能使用。",
                "",
            ]
            for item in suggestions:
                lines.append(f"## {item['section']}")
                if item.get("rewritten_text"):
                    lines.append(item["rewritten_text"])
                if item.get("risk_note"):
                    lines.append(f"> 风险提示：{item['risk_note']}")
                lines.append("")
            polished_markdown = "\n".join(lines).strip()

        return {
            "version": "resume_polish_v1",
            "polish_mode": polish_mode or "job_aligned",
            "target_position": target_position,
            "baseline": baseline,
            "overall_strategy": cls._string_or_empty(data.get("overall_strategy"))
            or "围绕岗位评分逻辑强化证据表达，并保留待验证能力的边界。",
            "section_suggestions": suggestions,
            "keyword_alignment": keyword_alignment[:12],
            "knowledge_context_summary": {
                "source_count": len(knowledge_sources),
                "source_titles": [item.get("title") for item in knowledge_sources if item.get("title")],
                "member_submission_used": any(item.get("is_member_submission") for item in knowledge_sources),
                "usage_rule": knowledge_context.get("usage_rule")
                or "岗位知识库只用于岗位要求和表达方向，不能写成候选人真实经历。",
            },
            "knowledge_sources": knowledge_sources,
            "risk_warnings": warnings[:8],
            "missing_evidence_to_prepare": cls._string_list(
                data.get("missing_evidence_to_prepare") or data.get("missing_evidence"),
                limit=8,
            ),
            "polished_resume_markdown": polished_markdown,
        }

    @classmethod
    async def polish_resume(
        cls,
        parsed_resume: dict,
        analysis: dict,
        target_position: str,
        resume_evidence: Optional[dict] = None,
        knowledge_context: Optional[dict] = None,
        polish_mode: str = "job_aligned",
        user_notes: Optional[str] = None,
        ai_config: Optional[Dict] = None,
    ) -> dict:
        evaluation_snapshot = snapshot_from_payload(analysis or {})
        metrics = (analysis or {}).get("matching_metrics") or {}
        ability_profile = evaluation_snapshot.get("ability_profile") or (analysis or {}).get("ability_gap_profile") or metrics.get("ability_gap_profile") or {}
        keyword_evidence = evaluation_snapshot.get("keyword_evidence") or {}
        scores = evaluation_snapshot.get("scores") or {}
        compact_context = {
            "analysis_summary": {
                "final_score": scores.get("final_score", metrics.get("final_score", (analysis or {}).get("final_score"))),
                "keyword_coverage": scores.get("keyword_coverage", metrics.get("keyword_coverage", (analysis or {}).get("keyword_coverage"))),
                "semantic_score": scores.get("semantic_score", metrics.get("semantic_score", (analysis or {}).get("semantic_score"))),
                "strengths": (analysis or {}).get("strengths") or [],
                "weaknesses": (analysis or {}).get("weaknesses") or [],
                "suggestions": (analysis or {}).get("suggestions") or [],
            },
            "ability_gap_profile": {
                "overall_match_score": ability_profile.get("overall_match_score"),
                "top_gaps": (ability_profile.get("top_gaps") or ability_profile.get("items") or [])[:6],
            },
            "matching_evidence": {
                "direct_matches": keyword_evidence.get("direct_matches") or [],
                "related_matches": keyword_evidence.get("related_matches") or [],
                "verification_needed": keyword_evidence.get("verification_needed") or [],
                "missing_keywords": keyword_evidence.get("missing") or [],
                "evidence_statuses": keyword_evidence.get("evidence_statuses") or [],
            },
            "resume_evaluation_snapshot": evaluation_snapshot,
            "resume_evidence": {
                "evidence_summary": (resume_evidence or {}).get("evidence_summary") or [],
                "ambiguity_flags": (resume_evidence or {}).get("ambiguity_flags") or [],
                "missing_evidence_flags": (resume_evidence or {}).get("missing_evidence_flags") or [],
            },
            "knowledge_context": knowledge_context or {},
        }
        messages = [
            {
                "role": "system",
                "content": (
                    "你是严格证据约束的中文简历教练。请基于岗位评分逻辑润色简历，返回纯 JSON。"
                    "只能改写表达、重排重点、提示需要补充的真实证据；不得编造公司、项目、职责、指标、技术栈、证书或时间。"
                    "如果简历只有声明型能力，必须标记为待验证，不能写成已经熟练掌握。"
                    "如果需要用户补充信息，用 [补充真实数据/项目细节] 这样的占位符。"
                    "JSON Schema: {"
                    '"overall_strategy":"","section_suggestions":[{"section":"","issue":"","evidence_basis":"","rewrite_strategy":"","rewritten_text":"","risk_level":"low|medium|high","risk_note":""}],'
                    '"keyword_alignment":[{"keyword":"","status":"direct|indirect|claimed_only|missing","action":""}],'
                    '"risk_warnings":[""],"missing_evidence_to_prepare":[""],"polished_resume_markdown":""'
                    "}"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"目标岗位：{target_position}\n"
                    f"润色模式：{polish_mode}\n"
                    f"用户补充说明：{cls._trim_text(user_notes or '', 1200)}\n"
                    f"原简历结构化 JSON：{cls._resume_snapshot(parsed_resume or {})}\n"
                    f"评分与证据上下文：{json.dumps(compact_context, ensure_ascii=False)}"
                ),
            },
        ]
        result = await cls._chat(messages, temperature=0.25, ai_config=ai_config)
        try:
            payload = await cls._extract_or_repair_json(
                result,
                "JSON object with resume polish fields",
                ai_config=ai_config,
                expected_type="object",
                required_keys=[
                    "overall_strategy",
                    "section_suggestions",
                    "keyword_alignment",
                    "risk_warnings",
                    "missing_evidence_to_prepare",
                    "polished_resume_markdown",
                ],
                parser_label="resume_polish",
            )
        except json.JSONDecodeError as exc:
            logger.warning(
                "Resume polish JSON malformed after repair, using deterministic fallback: %s",
                exc,
            )
            payload = {}
        return cls._normalize_resume_polish_payload(
            payload=payload,
            target_position=target_position,
            analysis=analysis,
            polish_mode=polish_mode,
            knowledge_context=knowledge_context,
        )
