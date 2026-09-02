from __future__ import annotations

from minimascoder.core.llm import LLMClient
from minimascoder.core.prompts import PLANNER_SYSTEM_PROMPT
from minimascoder.core.protocol import parse_json_object
from minimascoder.core.state import AgentState, Plan


class PlannerAgent:
    """负责生成计划。"""

    def __init__(self, llm: LLMClient):
        self.llm = llm

    def plan(self, state: AgentState, context: str) -> Plan:
        prompt = (
            "请根据下面的 Context Packet 制定计划。\n"
            "必须输出 JSON：goal, steps, target_files, verification_command, test_policy, acceptance_criteria。\n\n"
            + context
        )
        text = self.llm.chat(PLANNER_SYSTEM_PROMPT, prompt)
        data = parse_json_object(text)

        return Plan(
            goal=str(data.get("goal", state.task)),
            steps=[str(item) for item in data.get("steps", [])],
            target_files=[str(item) for item in data.get("target_files", [])],
            verification_command=str(data.get("verification_command", "python -m pytest -q")),
            test_policy=str(data.get("test_policy", "protect_tests")),
            acceptance_criteria=[str(item) for item in data.get("acceptance_criteria", [])],
        )
