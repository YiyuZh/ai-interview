"""Static configuration shared by the interview service mixins."""

import re
from typing import Any, Dict


TRAINING_SAMPLE_QUALITY_TIERS = {"needs_review", "low", "medium", "high"}

TRAINING_SAMPLE_DATASET_SPLITS = {"", "train", "validation", "test", "holdout", "demo"}

EVALUATION_DATASET_SCHEMA_VERSION = "ai-interview.evaluation-dataset.v1"

FINE_TUNING_SAMPLE_SCHEMA_VERSION = "ai-interview.fine-tuning-sample.v1"

FINE_TUNING_READINESS_REPORT_VERSION = "ai-interview.fine-tuning-readiness-report.v1"

USER_DELETED_COMPLETED_INTERVIEW_REASON = "user_deleted_completed_interview_retained_for_review"

START_PANEL_QUESTION_TIMEOUT_SECONDS = 25

ANSWER_EVALUATION_TIMEOUT_SECONDS = 45

ANSWER_REPORT_TIMEOUT_SECONDS = 45

ANSWER_STREAM_TOTAL_TIMEOUT_SECONDS = 140

ANSWER_STREAM_HEARTBEAT_SECONDS = 8

DIRECT_IDENTIFIER_REPLACEMENTS = (
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[REDACTED_EMAIL]"),
    (re.compile(r"(?<!\d)(?:\+?86[-\s]?)?1[3-9]\d[-\s]?\d{4}[-\s]?\d{4}(?!\d)"), "[REDACTED_PHONE]"),
    (re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), "[REDACTED_PHONE]"),
    (re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"), "[REDACTED_ID]"),
    (
        re.compile(
            r"(姓名|手机号|手机|电话|邮箱|电子邮箱|学号|证件号|身份证|详细住址|家庭住址|住址|文件名|name|phone|email|id|student_id|student id)\s*[:：=]\s*[^,，;；\n]{2,}",
            re.IGNORECASE,
        ),
        r"\1：[REDACTED]",
    ),
    (re.compile(r"[\w\u4e00-\u9fff-]{2,}\.(?:pdf|doc|docx)", re.IGNORECASE), "[REDACTED_FILE]"),
    (re.compile(r"\d{6,}[\u4e00-\u9fff]{2,6}[^,，;；\n\s]{0,12}"), "[REDACTED_IDENTIFIER]"),
)

EVALUATION_DATASET_DEFINITIONS = (
    {
        "dataset_type": "golden_cases",
        "filename": "golden_cases.jsonl",
        "label": "黄金样本集",
        "description": "高质量、无幻觉且高分的稳定训练样本。",
        "rules": [
            "status=completed",
            "training_sample_review.review_status=reviewed",
            "training_sample_review.is_high_quality=true",
            "training_sample_review.has_hallucination=false",
            "overall_score>=7.5",
        ],
    },
    {
        "dataset_type": "hallucination_cases",
        "filename": "hallucination_cases.jsonl",
        "label": "幻觉问题集",
        "description": "人工判定存在幻觉或无依据强答的案例。",
        "rules": [
            "status=completed",
            "training_sample_review.review_status=reviewed",
            "training_sample_review.has_hallucination=true",
        ],
    },
    {
        "dataset_type": "followup_quality_cases",
        "filename": "followup_quality_cases.jsonl",
        "label": "追问质量集",
        "description": "追问值得保留，且本轮存在可复用的 evidence-driven follow-up 信号。",
        "rules": [
            "status=completed",
            "training_sample_review.review_status=reviewed",
            "training_sample_review.followup_worthy=true",
            "training_sample_review.has_hallucination=false",
            "overall_score>=6.0",
            "followup_signal_present=true",
        ],
    },
    {
        "dataset_type": "report_quality_cases",
        "filename": "report_quality_cases.jsonl",
        "label": "报告质量集",
        "description": "报告建议具有可执行性，且报告聚合信号完整。",
        "rules": [
            "status=completed",
            "training_sample_review.review_status=reviewed",
            "training_sample_review.report_actionable=true",
            "training_sample_review.has_hallucination=false",
            "overall_score>=6.0",
            "report_signal_present=true",
        ],
    },
)

START_INTERVIEW_DB_ERROR_MESSAGE = (
    "开始面试失败：数据库写入异常，可能是服务器数据库迁移未完成。"
    "请管理员执行 alembic upgrade head，并查看后端日志中的第一条数据库异常。"
)

PANEL_ROLE_SPECS = [
    {
        "key": "technical_deep_dive",
        "name": "Technical Deep Dive",
        "focus": "Probe core principles, technical trade-offs, and hard engineering details.",
    },
    {
        "key": "project_follow_up",
        "name": "Project Follow-up",
        "focus": "Verify ownership, real contribution, trade-offs, and project retrospection.",
    },
    {
        "key": "business_scenario",
        "name": "Business Scenario",
        "focus": "Test whether technical thinking can be grounded in realistic business context.",
    },
    {
        "key": "behavior_expression",
        "name": "Behavior & Communication",
        "focus": "Observe structure, collaboration, growth mindset, and communication quality.",
    },
    {
        "key": "pressure_challenge",
        "name": "Pressure Challenge",
        "focus": "Test boundary handling, risk awareness, pressure response, and decision trade-offs.",
    },
]

QUESTION_TEMPLATES = {
    "opening_intro": {
        "stage": "opening",
        "category": "self-intro",
        "lead_role": "behavior_expression",
        "support_roles": ["project_follow_up"],
        "intent": "Use the self-introduction to quickly assess background fit, clarity, and motivation.",
        "evaluation_focus": ["structured expression", "role motivation", "background highlights"],
    },
    "project_core": {
        "stage": "project",
        "category": "project",
        "lead_role": "project_follow_up",
        "support_roles": ["technical_deep_dive"],
        "intent": "Deep-dive the most important project to verify ownership, trade-offs, and retrospection quality.",
        "evaluation_focus": ["ownership", "solution trade-offs", "project retrospection"],
    },
    "technical_core": {
        "stage": "technical",
        "category": "technical",
        "lead_role": "technical_deep_dive",
        "support_roles": ["project_follow_up"],
        "intent": "Validate mastery of core knowledge and depth of understanding.",
        "evaluation_focus": ["core principles", "accuracy", "technical depth"],
    },
    "business_scenario": {
        "stage": "scenario",
        "category": "system-design",
        "lead_role": "business_scenario",
        "support_roles": ["technical_deep_dive"],
        "intent": "Place the candidate in a realistic business scenario to test execution quality.",
        "evaluation_focus": ["business understanding", "solution landing", "stability awareness"],
    },
    "behavior_growth": {
        "stage": "behavior",
        "category": "behavior",
        "lead_role": "behavior_expression",
        "support_roles": ["project_follow_up"],
        "intent": "Evaluate collaboration, communication, reflection, and growth potential.",
        "evaluation_focus": ["communication", "collaboration reflection", "growth potential"],
    },
    "pressure_tradeoff": {
        "stage": "scenario",
        "category": "system-design",
        "lead_role": "pressure_challenge",
        "support_roles": ["technical_deep_dive", "business_scenario"],
        "intent": "Assess boundary awareness and trade-offs under pressure.",
        "evaluation_focus": ["risk trade-offs", "stability", "pressure response"],
    },
    "technical_debug": {
        "stage": "technical",
        "category": "technical",
        "lead_role": "technical_deep_dive",
        "support_roles": ["pressure_challenge"],
        "intent": "Use debugging or optimization questions to verify diagnosis and engineering experience.",
        "evaluation_focus": ["debugging approach", "engineering experience", "optimization ability"],
    },
    "basic_knowledge": {
        "stage": "technical",
        "category": "technical",
        "lead_role": "technical_deep_dive",
        "support_roles": ["project_follow_up"],
        "intent": "Check basic role knowledge, common framework usage, and daily execution readiness.",
        "evaluation_focus": ["basic knowledge", "framework usage", "execution readiness"],
    },
    "system_design_depth": {
        "stage": "scenario",
        "category": "system-design",
        "lead_role": "pressure_challenge",
        "support_roles": ["technical_deep_dive", "business_scenario"],
        "intent": "Probe scalable system design, concurrency, reliability, performance, and trade-offs.",
        "evaluation_focus": ["system design", "concurrency", "reliability", "trade-offs"],
    },
    "rag_optimization": {
        "stage": "scenario",
        "category": "system-design",
        "lead_role": "technical_deep_dive",
        "support_roles": ["pressure_challenge", "business_scenario"],
        "intent": "Probe RAG or LLM engineering optimization only when the role or evidence is relevant.",
        "evaluation_focus": ["RAG retrieval quality", "reranking", "groundedness", "evaluation"],
    },
    "project_ownership": {
        "stage": "project",
        "category": "project",
        "lead_role": "project_follow_up",
        "support_roles": ["behavior_expression"],
        "intent": "Further verify role boundaries, leadership level, and delivery outcomes in projects.",
        "evaluation_focus": ["role boundary", "result orientation", "retrospective quality"],
    },
    "scenario_tradeoff": {
        "stage": "scenario",
        "category": "system-design",
        "lead_role": "business_scenario",
        "support_roles": ["pressure_challenge"],
        "intent": "Use business changes and resource limits to validate solution trade-offs.",
        "evaluation_focus": ["scenario fit", "priority judgment", "resource trade-offs"],
    },
    "closing_reflection": {
        "stage": "closing",
        "category": "behavior",
        "lead_role": "behavior_expression",
        "support_roles": ["pressure_challenge"],
        "intent": "Close the interview by checking self-awareness and most urgent training priorities.",
        "evaluation_focus": ["self-awareness", "summary ability", "training direction"],
    },
}

QUESTION_ORDERS = {
    "easy": [
        "opening_intro",
        "basic_knowledge",
        "project_core",
        "technical_debug",
        "behavior_growth",
        "project_ownership",
        "technical_core",
        "business_scenario",
        "closing_reflection",
        "closing_reflection",
    ],
    "medium": [
        "opening_intro",
        "project_core",
        "technical_core",
        "business_scenario",
        "behavior_growth",
        "pressure_tradeoff",
        "technical_debug",
        "project_ownership",
        "scenario_tradeoff",
        "closing_reflection",
    ],
    "hard": [
        "opening_intro",
        "project_core",
        "system_design_depth",
        "pressure_tradeoff",
        "rag_optimization",
        "business_scenario",
        "technical_debug",
        "project_ownership",
        "scenario_tradeoff",
        "technical_core",
        "closing_reflection",
    ],
}

RAG_SIGNAL_RE = re.compile(
    r"rag|llm|大模型|检索增强|向量|向量库|embedding|embeddings|rerank|reranker|重排|召回|"
    r"grounded|grounding|幻觉|问答系统|retrieval|chunk|chunking",
    re.IGNORECASE,
)

INTERVIEW_DIFFICULTY_PROFILES: Dict[str, Dict[str, Any]] = {
    "easy": {
        "public_label": "简单",
        "company_archetype": "基础执行型面试",
        "question_strategy_summary": "基础知识、常见框架使用、项目复述和日常问题处理。",
        "rubric_summary": "能讲清基础概念、自己做过什么、常见错误如何处理，就能获得较好评价。",
        "feedback_style": "训练导向，指出基础表达和项目复述的具体补强点。",
        "difficulty_guidance": "按基础执行型岗位标准出题，先确认基础知识和可执行性，不提前进行高强度系统设计追问。",
        "routing_difficulty": "easy",
        "routing_top_k": 2,
        "adjacent_difficulties": ["medium"],
        "followup_depth": "basic",
        "evidence_strictness": "normal",
    },
    "medium": {
        "public_label": "中等",
        "company_archetype": "常规岗位能力验证",
        "question_strategy_summary": "项目职责、技术取舍、证据验证、能力短板和复盘。",
        "rubric_summary": "需要证明自己真实参与、能解释方案选择，并能说明不足与改进。",
        "feedback_style": "岗位能力导向，明确证据是否充分、职责边界是否清楚。",
        "difficulty_guidance": "按常规岗位面试标准出题，围绕项目证据、职责边界和技术取舍追问。",
        "routing_difficulty": "medium",
        "routing_top_k": 3,
        "adjacent_difficulties": ["easy", "hard"],
        "followup_depth": "evidence",
        "evidence_strictness": "strict",
    },
    "hard": {
        "public_label": "困难",
        "company_archetype": "高强度综合面试",
        "question_strategy_summary": "项目深挖、系统设计、高并发、稳定性、性能、成本和复杂工程取舍。",
        "rubric_summary": "不仅要讲做了什么，还要讲边界、失败模式、扩展性、成本和可验证结果。",
        "feedback_style": "高标准评估导向，直接指出系统化思考、深度证据和风险控制不足。",
        "difficulty_guidance": "按高强度综合面试标准出题，优先深挖项目、系统设计、并发、可靠性和取舍；RAG 只在岗位相关时出现。",
        "routing_difficulty": "hard",
        "routing_top_k": 4,
        "adjacent_difficulties": ["medium"],
        "followup_depth": "pressure",
        "evidence_strictness": "high",
    },
}

PANEL_ROLE_TITLES = {
    "technical_deep_dive": "Technical Deep Dive",
    "project_follow_up": "Project Follow-up",
    "business_scenario": "Business Scenario",
    "behavior_expression": "Behavior & Communication",
    "pressure_challenge": "Pressure Challenge",
}
