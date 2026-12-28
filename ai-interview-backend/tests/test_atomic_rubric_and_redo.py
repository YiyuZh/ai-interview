import asyncio
import json
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.celery_app import celery_app
from app.exceptions.http_exceptions import ValidationError
from app.services.client.ai_service import AIService
from app.services.client.interview_service import InterviewService
from app.services.common.deepseek_config_service import DeepSeekConfigService


class _FakeScalarResult:
    def __init__(self, item):
        self._item = item

    def scalar_one_or_none(self):
        return self._item


class _FakeScalarsResult:
    def __init__(self, items):
        self._items = items

    def scalars(self):
        return SimpleNamespace(all=lambda: self._items)


class _FakeRedoSession:
    def __init__(self, interview, messages, resume):
        self._interview = interview
        self._messages = messages
        self._resume = resume
        self._step = 0
        self.committed = False
        self.rolled_back = False

    async def execute(self, _query):
        step = self._step
        self._step += 1
        if step in (0, 3):
            return _FakeScalarResult(self._interview)
        if step in (1, 4):
            return _FakeScalarsResult(self._messages)
        if step == 2:
            return _FakeScalarResult(self._resume)
        raise AssertionError(f"Unexpected execute call #{step}")

    async def rollback(self):
        self.rolled_back = True

    async def commit(self):
        self.committed = True


@pytest.mark.unit
def test_celery_beat_has_no_demo_every_minute_spam():
    assert "demo-every-minute" not in (celery_app.conf.beat_schedule or {})


@pytest.mark.unit
def test_deepseek_model_normalization_matches_live_api(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "DEEPSEEK_MODEL", "deepseek-v4-pro")
    assert DeepSeekConfigService.normalize_model("deepseek", "deepseek-v4-pro") == "deepseek-v4-pro"
    assert DeepSeekConfigService.normalize_model("deepseek", "deepseek-flash") == "deepseek-flash"
    assert DeepSeekConfigService.normalize_model("deepseek", "deepseek-v4-flash") == "deepseek-flash"
    assert DeepSeekConfigService.normalize_model("deepseek", "deepseek-reasoner") == "deepseek-v4-pro"


@pytest.mark.unit
def test_single_evaluation_normalizes_atomic_rubric_checklist():
    payload = {
        "score": 7.8,
        "feedback": "回答覆盖了核心方案，但缺少量化对比。",
        "strengths": ["清晰说明了异步队列架构"],
        "gaps": ["未说明延迟与吞吐量化结果"],
        "rubric_checklist": [
            {"criterion": "说清个人架构决策", "status": "covered", "evidence": "提到使用 Redis 队列削峰"},
            {"criterion": "给出上线前后量化指标", "status": "missed", "evidence": "未提供 P95 或吞吐数据"},
        ],
        "actionable_tip": "补充上线前后的 P95 耗时变化与降级策略。",
    }
    normalized = AIService._normalize_single_evaluation_payload(payload=payload)
    assert len(normalized["rubric_checklist"]) == 2
    assert normalized["rubric_checklist"][0]["status"] == "covered"
    assert normalized["rubric_checklist"][1]["status"] == "missed"
    assert normalized["covered_points"] == ["说清个人架构决策"]
    assert normalized["missed_points"] == ["给出上线前后量化指标"]
    assert "P95" in normalized["actionable_tip"]


@pytest.mark.unit
def test_single_evaluation_derives_atomic_rubric_when_omitted():
    payload = {
        "score": 6.0,
        "feedback": "整体较泛，缺少细节。",
        "strengths": ["提到了缓存优化"],
        "gaps": ["缺少缓存穿透处理说明"],
    }
    normalized = AIService._normalize_single_evaluation_payload(payload=payload)
    assert normalized["covered_points"] == ["提到了缓存优化"]
    assert normalized["missed_points"] == ["缺少缓存穿透处理说明"]
    assert len(normalized["rubric_checklist"]) == 2
    assert normalized["actionable_tip"]


@pytest.mark.unit
def test_redo_answer_computes_delta_and_syncs_completed_report(monkeypatch):
    interview = SimpleNamespace(
        id=42,
        user_id=7,
        resume_id=9,
        target_position="Python后端开发工程师",
        difficulty="medium",
        interview_mode="single",
        status="completed",
        overall_score=Decimal("6.0"),
        knowledge_base_snapshot=None,
        panel_snapshot={},
        questions_data=[
            {
                "index": 0,
                "question": "请讲一下你如何排查高并发下的接口超时问题？",
                "answer": "我加了缓存然后变快了。",
                "score": 6.0,
                "feedback": "缺少排障步骤和量化数据。",
                "evaluation": {
                    "score": 6.0,
                    "covered_points": ["提到了加缓存"],
                    "missed_points": ["缺少指标与定位过程"],
                },
            }
        ],
        report=json.dumps({"overall_score": 6.0, "summary": "旧报告"}, ensure_ascii=False),
    )
    candidate_msg = SimpleNamespace(
        id=10,
        role="candidate",
        content="我加了缓存然后变快了。",
        question_index=0,
        score=Decimal("6.0"),
        feedback="缺少排障步骤和量化数据。",
    )
    resume = SimpleNamespace(
        id=9,
        user_id=7,
        parsed_content=json.dumps({"skills": ["Python", "Redis"]}, ensure_ascii=False),
    )
    db = _FakeRedoSession(interview, [candidate_msg], resume)

    fake_eval = {
        "score": 8.4,
        "feedback": "这次补齐了慢查询定位与 P95 对比数据，说服力大幅增强。",
        "strengths": ["清晰定位慢 SQL", "给出 P95 下降 62% 数据"],
        "gaps": ["可再补充回滚方案"],
        "unresolved_gaps": ["回滚方案"],
        "rubric_checklist": [
            {"criterion": "定位根因过程", "status": "covered", "evidence": "通过 EXPLAIN 定位全表扫描"},
            {"criterion": "量化优化收益", "status": "covered", "evidence": "P95 从 980ms 降至 370ms"},
            {"criterion": "回滚与降级兜底", "status": "missed", "evidence": "尚未说明降级开关"},
        ],
        "covered_points": ["定位根因过程", "量化优化收益"],
        "missed_points": ["回滚与降级兜底"],
        "actionable_tip": "补一句缓存失效时的回滚/限流预案即可满分。",
        "metadata": {},
    }
    monkeypatch.setattr(
        InterviewService,
        "_evaluate_round",
        AsyncMock(return_value=("single", fake_eval)),
    )

    result = asyncio.run(
        InterviewService.redo_answer(
            db=db,
            user_id=7,
            interview_id=42,
            question_index=0,
            answer="我先用 APM 和 EXPLAIN 定位到订单表全表扫描，补了联合索引并加 Redis 缓存，P95 从 980ms 降到 370ms。",
            ai_config={"provider": "deepseek", "model": "deepseek-v4-pro", "api_key": "test"},
        )
    )

    assert db.committed is True
    assert result["previous_score"] == 6.0
    assert result["score"] == 8.4
    assert result["score_delta"] == 2.4
    assert result["redo_count"] == 1
    assert "量化优化收益" in result["newly_covered_points"]
    assert result["overall_score"] == 8.4
    assert float(interview.overall_score) == 8.4
    assert float(candidate_msg.score) == 8.4
    report_payload = json.loads(interview.report)
    assert report_payload["overall_score"] == 8.4
    assert report_payload["question_scores"][0]["redo_count"] == 1
    assert len(report_payload["question_scores"][0]["rubric_checklist"]) == 3


@pytest.mark.unit
def test_redo_answer_rejects_unanswered_question():
    interview = SimpleNamespace(
        id=43,
        user_id=7,
        resume_id=9,
        status="in_progress",
        questions_data=[{"index": 0, "question": "自我介绍", "answer": ""}],
    )
    db = _FakeRedoSession(interview, [], None)
    with pytest.raises(ValidationError):
        asyncio.run(
            InterviewService.redo_answer(
                db=db,
                user_id=7,
                interview_id=43,
                question_index=0,
                answer="新的回答",
            )
        )
