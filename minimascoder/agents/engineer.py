from __future__ import annotations

from minimascoder.core.llm import LLMClient
from minimascoder.core.prompts import ENGINEER_SYSTEM_PROMPT
from minimascoder.core.protocol import Action, parse_action


class EngineerAgent:
    """负责输出下一步动作。"""

    def __init__(self, llm: LLMClient):
        self.llm = llm

    def next_action(self, context: str) -> Action:
        prompt = (
            "请根据下面的 Context Packet 输出下一步动作。\n"
            "你只能输出一个 JSON 对象。\n\n"
            + context
        )
        text = self.llm.chat(ENGINEER_SYSTEM_PROMPT, prompt)
        return parse_action(text)
