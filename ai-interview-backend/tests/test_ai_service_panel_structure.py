import asyncio
import json

import pytest

from app.core.config import settings
from app.services.common.deepseek_config_service import DeepSeekConfigService
from app.services.client.ai_service import AIService, PANEL_OUTPUT_VERSION


def _panel_snapshot():
    return {
        "mode": "panel",
        "roles": [
            {
                "key": "technical_deep_dive",
                "name": "Technical Deep Dive",
                "focus": "Probe engineering trade-offs.",
            },
            {
                "key": "project_follow_up",
                "name": "Project Follow-up",
                "focus": "Verify ownership and delivery.",
            },
            {
                "key": "behavior_expression",
                "name": "Behavior & Communication",
                "focus": "Evaluate clarity and communication.",
            },
        ],
    }


@pytest.mark.unit
def test_normalize_panel_question_payload_keeps_structured_contract():
    payload = {
        "panel": [
            {
                "role": "technical",
                "role_key": "technical_deep_dive",
                "focus": "Probe engineering trade-offs.",
                "question_candidates": ["How did you design the cache strategy?"],
                "followup_candidates": ["What broke under pressure?"],
                "evaluation_points": ["technical depth", "trade-offs"],
            }
        ],
        "moderator": {
            "selected_questions": [
                {
                    "index": 0,
                    "selected_question": "Please walk through the cache strategy you designed.",
                    "selected_followups": ["What trade-offs did you accept?"],
                    "reasoning_summary": "Best opening for technical depth.",
                    "lead_role": "technical_deep_dive",
                    "support_roles": ["project_follow_up"],
                    "evaluation_points": ["technical depth", "trade-offs"],
                    "used_slice_ids": [11, 12],
                }
            ],
            "feedback_style": "firm but constructive",
            "difficulty_hint": "medium",
            "reasoning_summary": "Start with the strongest technical thread.",
        },
        "metadata": {
            "mode": "panel",
            "version": PANEL_OUTPUT_VERSION,
            "retrieved_slice_ids": [11, 12],
            "fallback_allowed": True,
        },
    }
    question_plan = [
        {
            "index": 0,
            "stage": "technical",
            "category": "technical",
            "lead_role": "technical_deep_dive",
            "support_roles": ["project_follow_up"],
            "intent": "Validate technical depth.",
            "evaluation_focus": ["technical depth"],
            "selected_slices": [{"slice_id": 11}, {"slice_id": 12}],
        }
    ]

    normalized = AIService._normalize_panel_question_payload(
        payload=payload,
        question_plan=question_plan,
        knowledge_base={"slices": [{"slice_id": 11}, {"slice_id": 12}]},
        panel_snapshot=_panel_snapshot(),
    )

    assert normalized["metadata"]["version"] == PANEL_OUTPUT_VERSION
    assert normalized["questions"][0]["question"] == "Please walk through the cache strategy you designed."
    assert normalized["questions"][0]["selected_followups"] == ["What trade-offs did you accept?"]
    assert normalized["questions"][0]["panel_context"]["metadata"]["retrieved_slice_ids"] == [11, 12]


@pytest.mark.unit
def test_normalize_panel_evaluation_payload_keeps_single_moderator_output():
    payload = {
        "panel": [
            {
                "role": "technical",
                "role_key": "technical_deep_dive",
                "focus": "Probe engineering trade-offs.",
                "followup_candidates": ["What would you optimize next?"],
                "evaluation_points": ["root cause depth", "trade-off clarity"],
            }
        ],
        "moderator": {
            "score": 8.2,
            "feedback": "Good depth, but quantify the trade-offs more clearly.",
            "follow_up": True,
            "next_focus": "Explain capacity planning.",
            "selected_followups": ["How did you estimate capacity?"],
            "next_best_followup": {
                "question": "How did you estimate capacity?",
                "target_gap": "Trade-off quantification",
                "target_evidence": ["Cache failure investigation evidence"],
                "evidence_source_ids": [21],
                "evidence_source_summary": ["Architecture slice matched cache failure recovery"],
                "reason": "Need one more concrete number to verify the trade-off decision.",
            },
            "reasoning_summary": "Strong answer with one missing trade-off detail.",
            "difficulty_hint": "medium",
        },
        "metadata": {
            "mode": "panel",
            "version": PANEL_OUTPUT_VERSION,
            "retrieved_slice_ids": [21],
            "fallback_allowed": True,
        },
        "strengths": ["Clear root cause analysis"],
        "gaps": ["Trade-off quantification"],
    }
    question_meta = {
        "question": "How did you debug the cache failure?",
        "lead_role": "technical_deep_dive",
        "evaluation_focus": ["root cause depth"],
        "selected_slices": [{"slice_id": 21}],
    }

    normalized = AIService._normalize_panel_evaluation_payload(
        payload=payload,
        question_meta=question_meta,
        knowledge_base={"slices": [{"slice_id": 21}]},
        panel_snapshot=_panel_snapshot(),
    )

    assert normalized["score"] == 8.2
    assert normalized["feedback"] == "Good depth, but quantify the trade-offs more clearly."
    assert normalized["moderator"]["selected_followups"] == ["How did you estimate capacity?"]
    assert normalized["moderator"]["next_best_followup"]["target_gap"] == "Trade-off quantification"
    assert normalized["moderator"]["next_best_followup"]["evidence_source_ids"] == []
    assert normalized["moderator"]["shared_evidence_ids"] == [21]
    assert normalized["metadata"]["retrieved_slice_ids"] == [21]
    assert normalized["next_best_followup"]["question"] == "How did you estimate capacity?"


@pytest.mark.unit
def test_normalize_single_evaluation_payload_keeps_conservative_followup_fields():
    payload = {
        "score": 6.8,
        "feedback": "The answer is directionally correct, but still lacks enough evidence to prove ownership.",
        "strengths": ["Explained the migration sequence clearly"],
        "gaps": ["Ownership boundaries are still vague"],
        "unresolved_gaps": ["Ownership boundaries are still vague"],
        "next_focus": "Clarify what decisions were personally owned.",
        "selected_followups": ["Which migration decisions were made by you personally?"],
        "next_best_followup": {
            "question": "Which migration decisions were made by you personally?",
            "target_gap": "Ownership boundaries are still vague",
            "target_evidence": ["Resume project ownership wording"],
            "reason": "Need direct evidence before concluding the candidate led the migration.",
        },
    }
    question_meta = {
        "question": "Tell me about the migration project.",
        "question_target_gap": "Ownership boundaries are still vague",
        "question_target_evidence": ["Resume project ownership wording"],
        "question_target_evidence_ids": [31],
        "blueprint_high_risk_claims": ["Led the migration"],
        "selected_slices": [{"slice_id": 31}],
    }

    normalized = AIService._normalize_single_evaluation_payload(
        payload=payload,
        question_meta=question_meta,
        knowledge_base={"slices": [{"slice_id": 31}]},
    )

    assert normalized["unresolved_gaps"] == ["Ownership boundaries are still vague"]
    assert normalized["next_best_followup"]["question"] == "Which migration decisions were made by you personally?"
    assert normalized["next_best_followup"]["evidence_source_ids"] == [31]
    assert normalized["next_best_followup"]["target_evidence"] == ["Resume project ownership wording"]
    assert normalized["next_best_followup"]["reason"].startswith("Need direct evidence")


@pytest.mark.unit
def test_grounding_rules_require_conservative_output_without_evidence():
    rules = AIService._build_grounding_rules("evaluation", has_routed_evidence=False)

    assert "did not provide enough evidence/details" in rules
    assert "Do not invent candidate experience" in rules
    assert "Position knowledge and routed RAG slices calibrate what to ask" in rules
    assert "not proof that the candidate has that experience or skill" in rules

    report_rules = AIService._build_grounding_rules("report", has_report_evidence=False)
    assert "insufficient evidence" in report_rules
    assert "Low-confidence routed evidence must be phrased as a verification target" in report_rules


@pytest.mark.unit
def test_extract_json_accepts_code_fence_and_trailing_commas():
    payload = """```json
    {
      "name": "张三",
      "skills": ["Python", "FastAPI",],
      "projects": []
    }
    ```"""

    parsed = AIService._extract_json(payload)

    assert parsed["name"] == "张三"
    assert parsed["skills"] == ["Python", "FastAPI"]


@pytest.mark.unit
def test_extract_json_accepts_python_style_dict_output():
    payload = """分析如下：
    {'overall_score': 7.5, 'strengths': ['基础扎实'], 'weaknesses': ['项目细节不足'], 'suggestions': ['补充量化结果']}"""

    parsed = AIService._extract_json(payload)

    assert parsed["overall_score"] == 7.5
    assert parsed["strengths"] == ["基础扎实"]


@pytest.mark.unit
def test_extract_or_repair_json_repairs_missing_required_keys(monkeypatch):
    calls = []

    async def fake_chat(_messages, temperature=0, ai_config=None):
        calls.append({"messages": _messages, "temperature": temperature, "ai_config": ai_config})
        return json.dumps(
            {
                "overall_score": 6.5,
                "strengths": ["有项目经验"],
                "weaknesses": [],
                "suggestions": ["补充指标"],
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(AIService, "_chat", fake_chat)

    async def _run():
        payload = await AIService._extract_or_repair_json(
            '{"overall_score": 6.5, "strengths": ["有项目经验"]}',
            "JSON object with overall_score, strengths, weaknesses, suggestions",
            expected_type="object",
            required_keys=["overall_score", "strengths", "weaknesses", "suggestions"],
            parser_label="unit_payload",
        )
        assert payload["overall_score"] == 6.5
        assert payload["suggestions"] == ["补充指标"]
        assert len(calls) == 1
        assert "Required keys: overall_score, strengths, weaknesses, suggestions" in calls[0]["messages"][1]["content"]

    asyncio.run(_run())


@pytest.mark.unit
def test_extract_or_repair_json_rejects_wrong_type_after_repair(monkeypatch):
    async def fake_chat(_messages, temperature=0, ai_config=None):
        return '["still", "wrong"]'

    monkeypatch.setattr(AIService, "_chat", fake_chat)

    async def _run():
        with pytest.raises(json.JSONDecodeError) as exc_info:
            await AIService._extract_or_repair_json(
                '["wrong"]',
                "JSON object",
                expected_type="object",
                max_repair_rounds=1,
                parser_label="unit_object",
            )
        assert "unit_object" in str(exc_info.value)
        assert "expected object" in str(exc_info.value)

    asyncio.run(_run())


@pytest.mark.unit
def test_build_resume_parse_fallback_extracts_grounded_resume_fields():
    resume_text = """
詹已誉
产品经理实习生
中国劳动关系学院 工商管理
教育经历
中国劳动关系学院 (本科) 工商管理 ｜2025.09 - 2029.06
项目经历
HireMate AI 招聘审核 独立设计与实现 ｜2026.03 - 2026.04
面向 HR / 招聘经理设计 AI 招聘初筛工作台，支持岗位配置、简历批量审核、候选池分流与人工审核留痕。
使用 Python、Streamlit、JSON、pypdf、python-docx、pytesseract、pdf2image、Pillow 完成原型搭建。
技能
产品与业务：需求拆解、流程梳理、规则设计
数据与工具：Python；Excel 基础函数、数据整理
"""

    parsed = AIService.build_resume_parse_fallback(resume_text)

    assert parsed["name"] == "詹已誉"
    assert "中国劳动关系学院" in parsed["education"]
    assert "Python" in parsed["skills"]
    assert "Streamlit" in parsed["skills"]
    assert "HireMate AI" in parsed["projects"][0]
    assert parsed["summary"]


@pytest.mark.unit
def test_parse_resume_falls_back_when_ai_json_remains_malformed(monkeypatch):
    async def _bad_chat(*args, **kwargs):
        return '{"name": "詹已誉", "skills": ["Python",}'

    monkeypatch.setattr(AIService, "_chat", staticmethod(_bad_chat))

    parsed = asyncio.run(
        AIService.parse_resume(
            "詹已誉\n教育经历\n中国劳动关系学院 工商管理\n项目经历\nHireMate AI 招聘审核\n技能\nPython Streamlit OCR"
        )
    )

    assert parsed["name"] == "詹已誉"
    assert "Python" in parsed["skills"]
    assert parsed["projects"]


@pytest.mark.unit
def test_analyze_resume_falls_back_when_ai_json_remains_malformed(monkeypatch):
    async def _bad_chat(*args, **kwargs):
        return '{"overall_score": 6.5, "strengths": ["项目里提到"FastAPI"但引号坏掉"]}'

    monkeypatch.setattr(AIService, "_chat", staticmethod(_bad_chat))

    analysis = asyncio.run(
        AIService.analyze_resume(
            {
                "skills": ["Python", "FastAPI", "Redis", "Docker", "SQL"],
                "projects": [{"name": "HireMate", "description": "使用 Python 完成简历解析和规则评分"}],
            },
            "Python后端开发工程师",
            resume_evidence={
                "skills": [{"skill": "FastAPI", "evidence": "技能栏声明"}],
                "projects": [{"title": "HireMate", "evidence": "Python 简历解析项目"}],
                "missing_evidence_flags": ["缺少量化结果"],
            },
        )
    )

    assert analysis["analysis_source"] == "deterministic_fallback"
    assert analysis["fallback_reason"] == "analysis_json_malformed"
    assert analysis["llm_analysis_status"] == "json_malformed_after_repair"
    assert isinstance(analysis["overall_score"], float)
    assert analysis["strengths"]
    assert analysis["suggestions"]
    assert "FastAPI" in analysis["keyword_match"]
    assert "FastAPI 的可验证项目/生产场景证据" in analysis["verification_needed_keywords"]
    assert "FastAPI" not in analysis["missing_keywords"]
    assert not any("缺少 FastAPI" in item for item in analysis["weaknesses"])


@pytest.mark.unit
def test_analyze_resume_normalizes_non_object_json_payload(monkeypatch):
    async def _array_chat(*args, **kwargs):
        return '["not", "an", "analysis", "object"]'

    monkeypatch.setattr(AIService, "_chat", staticmethod(_array_chat))

    analysis = asyncio.run(
        AIService.analyze_resume(
            {"skills": ["Python"], "projects": []},
            "Python后端开发工程师",
            resume_evidence={"skills": [{"skill": "Python", "evidence": "技能栏声明"}]},
        )
    )

    assert analysis["analysis_source"] == "deterministic_fallback"
    assert analysis["fallback_reason"] == "analysis_json_malformed"
    assert analysis["llm_analysis_status"] == "json_malformed_after_repair"
    assert analysis["summary"]
    assert analysis["missing_keywords"] == []


@pytest.mark.unit
def test_normalize_resume_evidence_keeps_required_contract():
    payload = {
        "projects": [{"title": "支付平台重构", "evidence": "负责核心链路重构"}],
        "skills": ["Python", {"skill": "FastAPI", "evidence": "简历技能栏明确提及"}],
        "metrics": [{"metric": "30%", "evidence": "性能提升 30%"}],
        "timeline_signals": ["2023-2024"],
        "role_scope": ["负责核心服务设计与上线"],
        "business_domain_terms": ["支付", "风控"],
        "ambiguity_flags": ["参与多个系统优化"],
        "missing_evidence_flags": [],
        "followup_candidates": ["追问支付平台重构中的技术取舍"],
    }

    normalized = AIService._normalize_resume_evidence(payload)

    assert normalized["projects"][0]["title"] == "支付平台重构"
    assert normalized["skills"][0]["skill"] == "Python"
    assert "evidence_summary" in normalized
    assert normalized["evidence_summary"]


@pytest.mark.unit
def test_build_resume_evidence_fallback_returns_grounded_structure():
    parsed_resume = {
        "summary": "负责电商平台订单链路优化，接口耗时下降 35%",
        "skills": ["Python", "FastAPI"],
        "projects": [
            {
                "name": "订单平台升级",
                "description": "主导订单系统改造，支持高峰期稳定运行，性能提升 35%",
            }
        ],
        "experience": ["2023-2024 负责电商订单平台后端开发与优化"],
    }

    evidence = AIService.build_resume_evidence_fallback(parsed_resume)

    assert set(evidence.keys()) == {
        "projects",
        "skills",
        "metrics",
        "timeline_signals",
        "role_scope",
        "business_domain_terms",
        "ambiguity_flags",
        "missing_evidence_flags",
        "followup_candidates",
        "evidence_summary",
    }
    assert evidence["projects"]
    assert evidence["skills"]
    assert evidence["evidence_summary"]


@pytest.mark.unit
def test_normalize_interview_blueprint_keeps_required_contract():
    payload = {
        "matched_requirements": [
            {"requirement": "Python async service delivery", "evidence": "Resume lists FastAPI and Celery", "evidence_ids": [11]}
        ],
        "weakly_supported_requirements": [
            {"requirement": "Architecture trade-offs", "reason": "Resume mentions optimization but not design details"}
        ],
        "unsupported_requirements": ["Large-scale capacity planning"],
        "high_risk_claims": [
            {"claim": "Led a platform rebuild", "risk_reason": "Ownership is not quantified", "evidence": "Resume wording is broad"}
        ],
        "priority_question_tracks": [
            {"track": "Project ownership verification", "reason": "Need to verify rebuild ownership", "requirement_status": "weak"}
        ],
        "training_focus": ["Clarify ownership boundaries", "Quantify impact"],
        "blueprint_evidence": {
            "resume_evidence_summary": ["Found 2 project evidence points"],
            "slice_ids": [11, 12],
            "slice_summaries": ["Architecture slice matched technical depth"],
            "knowledge_base_title": "Python Backend Engineer",
            "target_position": "Python Backend Engineer",
        },
    }

    normalized = AIService._normalize_interview_blueprint(payload)

    assert normalized["matched_requirements"][0]["support_level"] == "strong"
    assert normalized["weakly_supported_requirements"][0]["support_level"] == "weak"
    assert normalized["unsupported_requirements"][0]["support_level"] == "unsupported"
    assert normalized["high_risk_claims"][0]["claim"] == "Led a platform rebuild"
    assert normalized["priority_question_tracks"][0]["track"] == "Project ownership verification"
    assert normalized["blueprint_evidence"]["slice_ids"] == [11, 12]
    assert normalized["evidence_summary"]


@pytest.mark.unit
def test_normalize_interview_blueprint_keeps_kb_as_role_calibration_only():
    payload = {
        "matched_requirements": [
            {
                "requirement": "大型系统容量规划",
                "evidence": "岗位知识库要求候选人理解容量规划",
                "support_level": "strong",
                "source": "knowledge_base",
                "evidence_ids": [91],
            }
        ],
        "priority_question_tracks": [
            {
                "track": "容量规划追问",
                "reason": "岗位知识库要求覆盖该能力",
                "slice_ids": [91],
            }
        ],
        "blueprint_evidence": {
            "slice_ids": [91],
            "slice_summaries": ["岗位知识库切片：容量规划"],
        },
    }

    normalized = AIService._normalize_interview_blueprint(payload)

    requirement = normalized["matched_requirements"][0]
    assert requirement["source"] == "role_calibration"
    assert requirement["support_level"] == "weak"
    assert requirement["evidence_ids"] == []
    assert requirement["role_requirement_source_ids"] == [91]
    assert normalized["priority_question_tracks"][0]["role_requirement_source_ids"] == [91]


@pytest.mark.unit
def test_normalize_interview_blueprint_treats_implicit_slice_evidence_as_role_reference():
    payload = {
        "matched_requirements": [
            {
                "requirement": "Capacity planning",
                "evidence": "Knowledge base slice says this role requires capacity planning",
                "support_level": "strong",
                "slice_ids": [92],
            }
        ],
        "weakly_supported_requirements": [
            {
                "requirement": "Redis operations",
                "evidence": "Knowledge base requirement expects Redis troubleshooting",
                "support_level": "weak",
                "evidence_ids": [93],
            }
        ],
        "priority_question_tracks": [
            {
                "track": "Redis operations follow-up",
                "reason": "Knowledge base slice asks for Redis failure handling",
                "evidence_ids": [94],
            }
        ],
    }

    normalized = AIService._normalize_interview_blueprint(payload)

    requirement = normalized["matched_requirements"][0]
    assert requirement["source"] == "role_calibration"
    assert requirement["candidate_evidence_source"] == "role_calibration"
    assert requirement["support_level"] == "weak"
    assert requirement["evidence_ids"] == []
    assert requirement["role_requirement_source_ids"] == [92]
    weak_requirement = normalized["weakly_supported_requirements"][0]
    assert weak_requirement["source"] == "role_calibration"
    assert weak_requirement["evidence_ids"] == []
    assert weak_requirement["role_requirement_source_ids"] == [93]
    track = normalized["priority_question_tracks"][0]
    assert track["evidence_ids"] == []
    assert track["role_requirement_source_ids"] == [94]


@pytest.mark.unit
def test_normalize_interview_blueprint_keeps_kb_high_risk_claims_out_of_candidate_claims():
    payload = {
        "high_risk_claims": [
            {
                "claim": "Knowledge base requires Redis incident handling",
                "risk_reason": "Knowledge base slice says this role needs Redis failure recovery",
                "source": "knowledge_base",
                "evidence_ids": [95],
            },
            {
                "claim": "Candidate says they led a payment migration",
                "risk_reason": "Resume wording is broad and needs ownership verification",
                "source": "resume",
                "evidence_ids": [12],
            },
        ],
    }

    normalized = AIService._normalize_interview_blueprint(payload)

    assert [item["claim"] for item in normalized["high_risk_claims"]] == [
        "Candidate says they led a payment migration"
    ]
    assert normalized["high_risk_claims"][0]["evidence_ids"] == [12]
    assert [item["claim"] for item in normalized["role_calibration_claims"]] == [
        "Knowledge base requires Redis incident handling"
    ]
    assert normalized["role_calibration_claims"][0]["evidence_ids"] == []
    assert normalized["role_calibration_claims"][0]["role_requirement_source_ids"] == [95]


@pytest.mark.unit
def test_role_source_only_high_risk_claim_is_not_candidate_claim_or_prompt_context():
    payload = {
        "high_risk_claims": [
            {
                "claim": "Redis incident handling needs verification",
                "risk_reason": "Role profile requires production Redis failure handling",
                "role_requirement_source_ids": [95],
            }
        ],
    }

    normalized = AIService._normalize_interview_blueprint(payload)
    context = AIService._build_interview_blueprint_context(normalized)

    assert normalized["high_risk_claims"] == []
    assert normalized["role_calibration_claims"][0]["claim"] == "Redis incident handling needs verification"
    assert "High-risk claims" not in context


@pytest.mark.unit
def test_rag_slice_ids_do_not_default_to_candidate_evidence_strength_sources():
    question_meta = {
        "question_target_gap": "Redis failure handling",
        "selected_slices": [{"slice_id": 101, "summary": "Role profile asks for Redis failover"}],
        "used_slice_ids": [101],
        "evidence_summary": ["Role profile asks for Redis failover"],
    }

    delta = AIService._normalize_evidence_strength_delta(
        [],
        question_meta,
        strengths=[],
        gaps=["缺少候选人真实故障处理证据"],
    )

    assert delta[0]["source_ids"] == []
    assert delta[0]["source_summary"] == []


@pytest.mark.unit
def test_evidence_strength_delta_filters_explicit_rag_source_ids():
    delta = AIService._normalize_evidence_strength_delta(
        [
            {
                "evidence": "Redis failure handling",
                "delta": "insufficient",
                "source_ids": [101, 12],
                "source_summary": ["Role profile slice", "Resume project evidence"],
            }
        ],
        {
            "question_target_evidence_ids": [12],
            "used_slice_ids": [101],
            "selected_slices": [{"slice_id": 101}],
            "question_target_evidence": ["Resume project evidence"],
        },
        strengths=[],
        gaps=[],
    )

    assert delta[0]["source_ids"] == [12]
    assert delta[0]["source_summary"] == ["Resume project evidence"]


@pytest.mark.unit
def test_next_best_followup_filters_rag_slice_ids_from_candidate_sources():
    followup = AIService._normalize_next_best_followup(
        {
            "question": "请说明 Redis 故障处理真实经历。",
            "target_gap": "Redis failure handling",
            "evidence_source_ids": [101, 12],
            "source_summary": ["Role profile slice", "Resume project evidence"],
        },
        {
            "question_target_evidence_ids": [12],
            "used_slice_ids": [101],
            "selected_slices": [{"slice_id": 101}],
        },
        selected_followups=[],
        unresolved_gaps=[],
    )

    assert followup["evidence_source_ids"] == [12]


@pytest.mark.unit
def test_claim_confidence_change_filters_role_reference_claims():
    changes = AIService._normalize_claim_confidence_change(
        [
            {
                "claim": "Redis incident handling needs verification",
                "reason": "Knowledge base slice requires this role capability",
                "source": "knowledge_base",
                "role_requirement_source_ids": [101],
            },
            {
                "claim": "Candidate led API integration",
                "reason": "Resume says they owned API integration",
                "source": "resume",
            },
        ],
        question_meta={},
        strengths=[],
        unresolved_gaps=[],
    )

    assert [item["claim"] for item in changes] == ["Candidate led API integration"]


@pytest.mark.unit
def test_build_interview_blueprint_fallback_returns_grounded_structure():
    parsed_resume = {
        "summary": "Built backend services for an e-commerce order system and improved latency by 35%",
        "skills": ["Python", "FastAPI", "Redis"],
        "projects": [{"name": "Order platform rebuild", "description": "Improved order throughput and degraded gracefully under pressure"}],
    }
    resume_evidence = {
        "projects": [{"title": "Order platform rebuild", "evidence": "Candidate claims rebuild ownership"}],
        "skills": [{"skill": "Python", "evidence": "Explicitly listed in resume"}],
        "ambiguity_flags": ["Participated in multiple system optimizations"],
        "missing_evidence_flags": ["No clear capacity planning evidence"],
        "followup_candidates": ["Ask about rebuild ownership and rollout metrics"],
        "evidence_summary": ["Found one high-value project evidence point"],
    }
    question_plan = [
        {
            "selected_slices": [
                {"slice_id": 21, "title": "Backend architecture", "routing_reasons": ["matched stage", "matched skill tags"]},
                {"slice_id": 22, "title": "Pressure scenario", "routing_reasons": ["matched scene"]},
            ]
        }
    ]

    blueprint = AIService.build_interview_blueprint_fallback(
        parsed_resume=parsed_resume,
        target_position="Python Backend Engineer",
        resume_evidence=resume_evidence,
        knowledge_base={"title": "Python Backend Engineer"},
        question_plan=question_plan,
    )

    assert set(blueprint.keys()) == {
        "matched_requirements",
        "weakly_supported_requirements",
        "unsupported_requirements",
        "high_risk_claims",
        "role_calibration_claims",
        "priority_question_tracks",
        "training_focus",
        "blueprint_evidence",
        "evidence_summary",
    }
    assert blueprint["matched_requirements"]
    assert blueprint["priority_question_tracks"]
    assert blueprint["blueprint_evidence"]["slice_ids"] == [21, 22]
    assert blueprint["matched_requirements"][0]["evidence_ids"] == []
    assert blueprint["matched_requirements"][0]["role_requirement_source_ids"] == [21, 22]
    assert blueprint["evidence_summary"]


@pytest.mark.unit
def test_deepseek_v4_model_request_defaults_to_non_thinking_mode():
    model, kwargs = AIService._normalize_model_request(
        provider="deepseek",
        model="deepseek-v4-pro",
        ai_config={},
    )

    assert model == "deepseek-v4-pro"
    assert kwargs == {"extra_body": {"thinking": {"type": "disabled"}}}


@pytest.mark.unit
def test_deepseek_v4_flash_uses_non_thinking_mode():
    model, kwargs = AIService._normalize_model_request(
        provider="deepseek",
        model="deepseek-v4-flash",
        ai_config={},
    )

    assert model == "deepseek-flash"
    assert kwargs == {"extra_body": {"thinking": {"type": "disabled"}}}


@pytest.mark.unit
def test_deepseek_unknown_model_falls_back_to_v4_pro(monkeypatch):
    monkeypatch.setattr(settings, "DEEPSEEK_MODEL", "deepseek-v4-pro")
    model, kwargs = AIService._normalize_model_request(
        provider="deepseek",
        model="deepseek-reasoner",
        ai_config={},
    )

    assert model == "deepseek-v4-pro"
    assert kwargs == {"extra_body": {"thinking": {"type": "disabled"}}}


@pytest.mark.unit
def test_deepseek_config_default_model_rejects_legacy_env_value(monkeypatch):
    monkeypatch.setattr(settings, "DEEPSEEK_MODEL", "deepseek-reasoner")

    assert DeepSeekConfigService.default_model("deepseek") == "deepseek-v4-pro"
    assert DeepSeekConfigService.normalize_model("deepseek", None) == "deepseek-v4-pro"
    assert DeepSeekConfigService.normalize_model("deepseek", "deepseek-chat") == "deepseek-v4-pro"


@pytest.mark.unit
def test_resume_analysis_sanitizer_keeps_declared_skill_as_verification_need():
    payload = {
        "summary": "缺少 FastAPI 和 Docker，后端经验不足",
        "strengths": ["掌握 Python，但没有 Redis"],
        "weaknesses": ["缺少 FastAPI", "缺少 Redis 项目证据"],
        "suggestions": ["不会 Docker"],
        "keyword_match": [{"label": "FastAPI", "comment": "FastAPI 是短板"}],
        "missing_keywords": ["FastAPI", "Redis项目经验不足", "Celery"],
    }

    cleaned = AIService._sanitize_resume_analysis_skill_claims(
        payload,
        declared_skills=["FastAPI", "Redis", "Docker"],
    )

    assert cleaned["summary"] == "FastAPI 已在技能栏声明；当前缺少能证明使用深度的项目、职责边界、生产场景或结果证据。"
    assert cleaned["strengths"][0] == "Redis 已在技能栏声明；当前缺少能证明使用深度的项目、职责边界、生产场景或结果证据。"
    assert cleaned["weaknesses"][0] == "FastAPI 已在技能栏声明；当前缺少能证明使用深度的项目、职责边界、生产场景或结果证据。"
    assert cleaned["weaknesses"][1] == "缺少 Redis 项目证据"
    assert cleaned["suggestions"][0] == "Docker 已在技能栏声明；当前缺少能证明使用深度的项目、职责边界、生产场景或结果证据。"
    assert cleaned["keyword_match"][0]["comment"] == "FastAPI 已在技能栏声明；当前缺少能证明使用深度的项目、职责边界、生产场景或结果证据。"
    assert cleaned["missing_keywords"] == ["Celery"]
    assert cleaned["verification_needed_keywords"] == [
        "FastAPI 的可验证项目/生产场景证据",
        "Redis 的可验证项目/生产场景证据",
    ]


@pytest.mark.unit
def test_declared_resume_skill_terms_splits_compound_skill_lines():
    terms = AIService._declared_resume_skill_terms(
        parsed_resume={
            "skills": [
                "Python / FastAPI / Redis / Docker",
                {"skill": "SQL、PostgreSQL、MySQL"},
                "熟悉 Celery",
            ]
        },
        resume_evidence={"skills": ["Vue，TypeScript"]},
    )

    for expected in ["Python", "FastAPI", "Redis", "Docker", "SQL", "PostgreSQL", "MySQL", "Celery", "Vue", "TypeScript"]:
        assert expected in terms


@pytest.mark.unit
def test_evaluate_answer_uses_json_repair_contract(monkeypatch):
    calls = []

    async def fake_chat_json(_messages, temperature=0.3, ai_config=None, max_tokens=2200):
        calls.append(
            {
                "kind": "json",
                "temperature": temperature,
                "ai_config": ai_config,
                "max_tokens": max_tokens,
            }
        )
        return '{"score": 8.0, "feedback": "回答包含"未转义引号"}', "json_mode"

    async def fake_chat(_messages, temperature=0.3, ai_config=None):
        calls.append({"kind": "repair", "temperature": temperature, "ai_config": ai_config})
        return json.dumps(
            {
                "score": 8.0,
                "feedback": "回答具体，继续补充量化结果。",
                "strengths": ["有项目证据"],
                "gaps": ["量化结果不足"],
                "unresolved_gaps": [],
                "evidence_strength_delta": [],
                "claim_confidence_change": [],
                "next_best_followup": {
                    "question": "你如何验证效果？",
                    "reason": "补充指标",
                    "target_gap": "量化结果",
                    "target_evidence": [],
                    "evidence_source_ids": [],
                    "evidence_source_summary": [],
                },
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(AIService, "_chat_json", fake_chat_json)
    monkeypatch.setattr(AIService, "_chat", fake_chat)

    async def _run():
        result = await AIService.evaluate_answer(
            question="介绍项目。",
            answer="我负责需求拆解和上线。",
            resume_context={"projects": [{"name": "demo"}]},
            chat_history=[],
            question_meta={},
        )
        assert result["score"] == 8.0
        assert "量化" in result["feedback"]
        assert len(calls) == 2
        assert calls[1]["temperature"] == 0
        assert calls[1]["kind"] == "repair"

    asyncio.run(_run())


@pytest.mark.unit
def test_generate_panel_questions_uses_json_repair_contract(monkeypatch):
    calls = []

    async def fake_chat(_messages, temperature=0.5, ai_config=None):
        calls.append({"messages": _messages, "temperature": temperature, "ai_config": ai_config})
        if len(calls) == 1:
            return '{"panel":[{"role":"technical","focus":"坏 JSON "引号"}],"moderator":{}'
        return json.dumps(
            {
                "panel": [
                    {
                        "role": "technical",
                        "role_key": "technical_deep_dive",
                        "focus": "技术深挖",
                        "question_candidates": ["请介绍项目架构。"],
                        "followup_candidates": ["为什么这么设计？"],
                        "evaluation_points": ["技术权衡"],
                    }
                ],
                "moderator": {
                    "selected_questions": [
                        {
                            "index": 0,
                            "selected_question": "请介绍你最有代表性的项目，以及你具体负责的部分。",
                            "selected_followups": ["如何验证效果？"],
                            "reasoning_summary": "先确认职责边界。",
                            "lead_role": "project_follow_up",
                            "support_roles": ["technical_deep_dive"],
                            "evaluation_points": ["职责边界"],
                            "used_slice_ids": [],
                        }
                    ],
                    "reasoning_summary": "ok",
                    "feedback_style": "direct",
                    "difficulty_hint": "medium",
                },
                "metadata": {"mode": "panel", "version": "panel_structured_v1"},
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(AIService, "_chat", fake_chat)

    async def _run():
        result = await AIService.generate_panel_questions(
            parsed_resume={"projects": [{"name": "demo"}]},
            target_position="产品助理",
            difficulty="medium",
            count=1,
            question_plan=[{}],
            panel_snapshot=_panel_snapshot(),
        )
        assert result["questions"][0]["question"].startswith("请介绍")
        assert len(calls) == 2
        assert calls[1]["temperature"] == 0
        assert "moderator.selected_questions" in calls[1]["messages"][1]["content"]

    asyncio.run(_run())


@pytest.mark.unit
def test_generate_panel_questions_can_disable_json_repair(monkeypatch):
    calls = []

    async def fake_chat(_messages, temperature=0.5, ai_config=None):
        calls.append({"messages": _messages, "temperature": temperature, "ai_config": ai_config})
        return '{"panel":[{"role":"technical","focus":"bad "quote"}],"moderator":{}'

    monkeypatch.setattr(AIService, "_chat", fake_chat)

    async def _run():
        with pytest.raises(json.JSONDecodeError):
            await AIService.generate_panel_questions(
                parsed_resume={"projects": [{"name": "demo"}]},
                target_position="Python backend engineer",
                difficulty="medium",
                count=1,
                question_plan=[{}],
                panel_snapshot=_panel_snapshot(),
                allow_json_repair=False,
            )
        assert len(calls) == 1

    asyncio.run(_run())
