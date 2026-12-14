"""Static configuration shared by the AI service mixins."""

from app.services.common.deepseek_config_service import DeepSeekConfigService


PANEL_OUTPUT_VERSION = "panel_structured_v1"

LLM_CURRENT_ANSWER_BUDGET = 2200

LLM_HISTORY_MESSAGE_BUDGET = 900

LLM_RESUME_FIELD_BUDGET = 700

LLM_REPORT_ANSWER_BUDGET = 1400

LLM_REPORT_FIELD_BUDGET = 500

LLM_KEY_SENTENCE_TERMS = (
    "主导",
    "负责",
    "设计",
    "实现",
    "优化",
    "排查",
    "上线",
    "复盘",
    "结果",
    "指标",
    "提升",
    "降低",
    "用户",
    "性能",
    "并发",
    "缓存",
    "数据库",
    "接口",
    "部署",
    "取舍",
    "风险",
)

PANEL_ROLE_ALIAS = {
    "technical_deep_dive": "technical",
    "project_follow_up": "project",
    "business_scenario": "business",
    "behavior_expression": "communication",
    "pressure_challenge": "pressure",
}

DEFAULT_PANEL_ROLES = [
    {
        "role_key": "technical_deep_dive",
        "role": "technical",
        "name": "Technical Deep Dive",
        "focus": "Probe core principles, engineering trade-offs, and technical depth.",
    },
    {
        "role_key": "project_follow_up",
        "role": "project",
        "name": "Project Follow-up",
        "focus": "Verify ownership, decisions, delivery quality, and retrospection.",
    },
    {
        "role_key": "business_scenario",
        "role": "business",
        "name": "Business Scenario",
        "focus": "Test business grounding, scenario reasoning, and practical trade-offs.",
    },
    {
        "role_key": "behavior_expression",
        "role": "communication",
        "name": "Behavior & Communication",
        "focus": "Observe structure, collaboration, clarity, and expression quality.",
    },
    {
        "role_key": "pressure_challenge",
        "role": "pressure",
        "name": "Pressure Challenge",
        "focus": "Test stress handling, risk awareness, and difficult trade-offs.",
    },
]

DEEPSEEK_V4_MODELS = DeepSeekConfigService.DEEPSEEK_CHAT_MODELS

RESUME_EVIDENCE_DOMAIN_TERMS = [
    "电商", "支付", "金融", "风控", "营销", "广告", "SaaS", "CRM", "ERP",
    "物流", "供应链", "教育", "医疗", "零售", "客服", "中台", "平台", "数据中台",
    "推荐", "搜索", "内容", "社交", "游戏", "直播", "IoT", "物联网", "制造",
]

RESUME_EVIDENCE_AMBIGUITY_TERMS = [
    "参与", "协助", "支持", "了解", "熟悉", "接触", "配合", "相关", "负责部分", "等",
]
