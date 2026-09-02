from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any


class ProtocolError(ValueError):
    pass


@dataclass
class Action:
    """Engineer 输出的结构化动作。"""

    type: str
    tool: str = ""
    args: dict[str, Any] = field(default_factory=dict)
    calls: list[dict[str, Any]] = field(default_factory=list)
    command: str = ""
    stdin: str = ""
    message: str = ""
    reason: str = ""


def parse_json_object(text: str) -> dict[str, Any]:
    """解析模型输出。允许模型外层带 ```json 代码块。"""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        match = re.search(r"```(?:json)?\s*(.*?)```", cleaned, re.S)
        if match:
            cleaned = match.group(1).strip()
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ProtocolError(f"输出不是合法 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise ProtocolError("模型必须输出 JSON 对象")
    return data


def parse_action(text: str) -> Action:
    data = parse_json_object(text)
    action_type = str(data.get("type", "")).strip()
    if not action_type:
        raise ProtocolError("缺少 type 字段")

    if action_type == "tool_call":
        tool = str(data.get("tool", "")).strip()
        args = data.get("args", {})
        if not tool or not isinstance(args, dict):
            raise ProtocolError("tool_call 需要 tool 和 args")
        return Action(type=action_type, tool=tool, args=args)

    if action_type == "tool_calls":
        calls = data.get("calls", [])
        if not isinstance(calls, list):
            raise ProtocolError("tool_calls 需要 calls 数组")
        return Action(type=action_type, calls=calls)

    if action_type == "run_command":
        command = str(data.get("command", "")).strip()
        if not command:
            raise ProtocolError("run_command 需要 command")
        return Action(type=action_type, command=command, stdin=str(data.get("stdin", "")))

    if action_type == "replan_request":
        return Action(type=action_type, reason=str(data.get("reason", "")))

    if action_type == "final":
        return Action(type=action_type, message=str(data.get("message", "")))

    raise ProtocolError(f"未知动作类型：{action_type}")

