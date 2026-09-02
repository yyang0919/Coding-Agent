from __future__ import annotations

import json
from dataclasses import dataclass

from minimascoder.core.llm import LLMClient
from minimascoder.core.prompts import INTENT_SYSTEM_PROMPT
from minimascoder.core.protocol import parse_json_object


VALID_INTENTS = {
    "coding_task",
    "question",
    "verification",
    "status_request",
    "apply_request",
    "exit",
}


@dataclass
class IntentDecision:
    """IntentAgent 对用户本轮输入的判断。"""

    intent: str
    confidence: float
    normalized_task: str
    reason: str = ""


class IntentAgent:
    """用 LLM 判断用户意图，避免简单关键词误判。"""

    def __init__(self, llm: LLMClient):
        self.llm = llm

    def classify(self, context: dict) -> IntentDecision:
        """返回结构化意图；如果模型输出异常，交给调用方兜底。"""
        prompt = (
            "请判断下面这轮用户输入的意图。\n"
            "必须只输出 JSON。\n\n"
            + json.dumps(context, ensure_ascii=False, indent=2)
        )
        text = self.llm.chat(INTENT_SYSTEM_PROMPT, prompt)
        data = parse_json_object(text)

        intent = str(data.get("intent", "")).strip()
        if intent not in VALID_INTENTS:
            intent = "coding_task"

        try:
            confidence = float(data.get("confidence", 0.5))
        except Exception:
            confidence = 0.5

        normalized_task = str(data.get("normalized_task", "")).strip()
        if not normalized_task:
            normalized_task = str(context.get("current_user_input", "")).strip()

        return IntentDecision(
            intent=intent,
            confidence=max(0.0, min(confidence, 1.0)),
            normalized_task=normalized_task,
            reason=str(data.get("reason", "")).strip(),
        )


def fallback_intent(user_input: str) -> IntentDecision:
    """LLM 不可用时的保守兜底。主逻辑仍然优先使用 LLM。"""
    text = user_input.strip()
    lower = text.lower()

    if lower in {"exit", "quit", "/exit"} or text in {"退出", "结束会话"}:
        return IntentDecision("exit", 0.4, text, "LLM 不可用，使用退出兜底规则")

    if lower in {"/apply", "apply"} or "应用回原项目" in text or "写回原项目" in text:
        return IntentDecision("apply_request", 0.4, text, "LLM 不可用，使用应用兜底规则")

    if lower in {"/status", "status"} or "状态" in text or "改了哪些" in text:
        return IntentDecision("status_request", 0.35, text, "LLM 不可用，使用状态兜底规则")

    if lower in {"/test", "test", "pytest"} or "运行测试" in text or "跑测试" in text or "编译" in text:
        return IntentDecision("verification", 0.35, text, "LLM 不可用，使用验证兜底规则")

    question_markers = ["为什么", "解释", "说明", "怎么设计", "是否合理", "先别改", "不要改"]
    if "?" in text or "？" in text or any(marker in text for marker in question_markers):
        return IntentDecision("question", 0.35, text, "LLM 不可用，使用提问兜底规则")

    return IntentDecision("coding_task", 0.35, text, "LLM 不可用，默认按编程任务处理")
