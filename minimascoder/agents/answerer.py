from __future__ import annotations

import json

from minimascoder.llm import LLMClient
from minimascoder.prompts import ANSWER_SYSTEM_PROMPT


class AnswerAgent:
    """回答解释类问题，不负责修改文件。"""

    def __init__(self, llm: LLMClient):
        self.llm = llm

    def answer(self, context: dict) -> str:
        prompt = (
            "请根据当前会话上下文回答用户问题。\n"
            "如果 context.relevant_files 中有代码，请优先基于这些真实文件回答，并指出文件名、函数名或关键变量。\n"
            "如果用户问“刚才的代码”“上一轮修改”，请结合 latest_turn_evidence、session_diff 和 relevant_files 说明。\n"
            "不要编造没有依据的文件内容；只有在 relevant_files 为空或证据确实不足时，才说明看不到具体代码。\n\n"
            + json.dumps(context, ensure_ascii=False, indent=2)
        )
        return self.llm.chat(ANSWER_SYSTEM_PROMPT, prompt).strip()
