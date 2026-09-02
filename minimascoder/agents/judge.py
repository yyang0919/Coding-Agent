from __future__ import annotations

import json
from dataclasses import dataclass

from minimascoder.core.llm import LLMClient
from minimascoder.core.prompts import JUDGE_SYSTEM_PROMPT
from minimascoder.core.protocol import parse_json_object


VALID_JUDGE_STATUS = {
    "code_bug",
    "test_bug",
    "environment_missing",
    "insufficient_evidence",
    "passed_by_evidence",
}


@dataclass
class JudgeDecision:
    """JudgeAgent 对验证失败原因的语义判断。"""

    status: str
    confidence: float
    reason: str
    suggested_next_action: str


class JudgeAgent:
    """LLM 辅助验证者：只解释失败原因，不直接决定最终成功。"""

    def __init__(self, llm: LLMClient):
        self.llm = llm

    def judge(self, context: dict) -> JudgeDecision:
        prompt = (
            "请根据下面的验证证据判断失败类型。\n"
            "必须只输出 JSON。\n\n"
            + json.dumps(context, ensure_ascii=False, indent=2)
        )
        text = self.llm.chat(JUDGE_SYSTEM_PROMPT, prompt)
        data = parse_json_object(text)

        status = str(data.get("status", "")).strip()
        if status not in VALID_JUDGE_STATUS:
            status = "insufficient_evidence"

        try:
            confidence = float(data.get("confidence", 0.5))
        except Exception:
            confidence = 0.5

        return JudgeDecision(
            status=status,
            confidence=max(0.0, min(confidence, 1.0)),
            reason=str(data.get("reason", "")).strip(),
            suggested_next_action=str(data.get("suggested_next_action", "")).strip(),
        )
