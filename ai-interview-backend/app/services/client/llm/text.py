"""Text trimming and compaction before content is sent to the model."""

import json
import logging
import re
from typing import Any, Dict, List, Optional
from app.services.client.llm.constants import (
    LLM_CURRENT_ANSWER_BUDGET,
    LLM_RESUME_FIELD_BUDGET,
    LLM_KEY_SENTENCE_TERMS,
)

logger = logging.getLogger(__name__)


class TextCompactionMixin:
    """Text trimming and compaction before content is sent to the model. Mixed into AIService; call siblings through ``cls``."""

    @classmethod
    def _trim_text(cls, value: Optional[str], limit: int) -> str:
        text = (value or "").strip()
        if len(text) <= limit:
            return text
        if limit <= 80:
            return text[:limit].rstrip() + "..."
        marker = f"\n...[已压缩，原文 {len(text)} 字，保留开头和结尾]...\n"
        head_len = max(40, int((limit - len(marker)) * 0.58))
        tail_len = max(30, limit - len(marker) - head_len)
        return f"{text[:head_len].rstrip()}{marker}{text[-tail_len:].lstrip()}"

    @classmethod
    def _split_sentences(cls, text: str) -> List[str]:
        normalized = re.sub(r"\s+", " ", str(text or "").strip())
        if not normalized:
            return []
        parts = re.split(r"(?<=[。！？!?；;])\s*|\n+", normalized)
        return [part.strip() for part in parts if part and part.strip()]

    @classmethod
    def _extract_key_answer_sentences(cls, answer: str, limit: int = 6) -> List[str]:
        selected: List[str] = []
        seen = set()
        for sentence in cls._split_sentences(answer):
            if len(sentence) < 12:
                continue
            if not any(term in sentence for term in LLM_KEY_SENTENCE_TERMS):
                continue
            key = sentence[:120]
            if key in seen:
                continue
            seen.add(key)
            selected.append(cls._trim_text(sentence, 240))
            if len(selected) >= limit:
                break
        return selected

    @classmethod
    def _compact_answer_for_llm(cls, answer: str, limit: int = LLM_CURRENT_ANSWER_BUDGET) -> str:
        text = str(answer or "").strip()
        if len(text) <= limit:
            return text
        head_budget = max(500, int(limit * 0.38))
        tail_budget = max(420, int(limit * 0.28))
        key_sentence_budget = max(420, limit - head_budget - tail_budget - 240)
        key_sentences: List[str] = []
        used = 0
        for sentence in cls._extract_key_answer_sentences(text):
            next_used = used + len(sentence) + 2
            if next_used > key_sentence_budget:
                break
            key_sentences.append(sentence)
            used = next_used
        key_block = "\n".join(f"- {sentence}" for sentence in key_sentences) or "- 未提取到明显行动/结果句，请结合首尾内容保守评分。"
        return (
            f"[长回答已为 LLM 评分做保真压缩；原始回答已完整保存，原文字数 {len(text)}。"
            "不得因为压缩或回答较长本身扣分，也不得根据压缩说明补造事实。]\n"
            f"[回答开头]\n{cls._trim_text(text[: max(head_budget * 2, head_budget)], head_budget)}\n"
            f"[关键行动/结果句，均摘自原回答]\n{key_block}\n"
            f"[回答结尾]\n{cls._trim_text(text[-max(tail_budget * 2, tail_budget):], tail_budget)}"
        )

    @classmethod
    def _compact_json_value(cls, value: Any, limit: int = LLM_RESUME_FIELD_BUDGET, depth: int = 0) -> Any:
        if depth > 3:
            return cls._trim_text(str(value), min(limit, 240))
        if isinstance(value, str):
            return cls._trim_text(value, limit)
        if isinstance(value, list):
            return [cls._compact_json_value(item, max(160, limit // 2), depth + 1) for item in value[:8]]
        if isinstance(value, dict):
            compact: Dict[str, Any] = {}
            for index, (key, item) in enumerate(value.items()):
                if index >= 12:
                    break
                compact[key] = cls._compact_json_value(item, max(160, limit // 2), depth + 1)
            return compact
        return value

    @classmethod
    def _resume_snapshot(cls, parsed_resume: dict) -> str:
        compact = {
            "name": parsed_resume.get("name"),
            "education": parsed_resume.get("education"),
            "skills": parsed_resume.get("skills", [])[:12],
            "experience": parsed_resume.get("experience", [])[:4],
            "projects": parsed_resume.get("projects", [])[:4],
            "summary": parsed_resume.get("summary"),
        }
        return json.dumps(cls._compact_json_value(compact), ensure_ascii=False)

    @classmethod
    def _resume_text_chunks(cls, parsed_resume: Optional[dict]) -> List[str]:
        resume = parsed_resume or {}
        chunks: List[str] = []
        for key in ("summary", "education"):
            text = cls._string_or_empty(resume.get(key))
            if text:
                chunks.append(text)
        for key in ("skills", "experience", "projects"):
            for item in resume.get(key) or []:
                if isinstance(item, dict):
                    text = " ".join(
                        cls._string_or_empty(value)
                        for value in item.values()
                        if cls._string_or_empty(value)
                    ).strip()
                else:
                    text = cls._string_or_empty(item)
                if text:
                    chunks.append(text)
        return chunks
