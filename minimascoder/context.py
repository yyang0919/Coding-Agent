from __future__ import annotations

import json
import re
from dataclasses import asdict
from typing import Any

from minimascoder.state import AgentState
from minimascoder.tools.repo_tools import format_repo_map


def keywords(text: str) -> set[str]:
    """提取简单关键词，用于轻量检索。"""
    return set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*|[\u4e00-\u9fff]{2,}", text.lower()))


class ContextManager:
    """负责把状态整理成给模型看的 Context Packet。"""

    def build_for_planner(self, state: AgentState) -> str:
        packet = {
            "role": "planner",
            "task": state.task,
            "repo_tree": state.repo_tree,
            "repo_map": format_repo_map(state.repo_map, limit=80),
            "lessons": self._select_lessons(state),
            "constraints": [
                "只制定计划，不读写文件，不运行命令",
                "输出 JSON，包含 goal、steps、target_files、verification_command、test_policy、acceptance_criteria",
            ],
        }
        return json.dumps(packet, ensure_ascii=False, indent=2)

    def build_for_engineer(self, state: AgentState) -> str:
        state.update_working_memory()
        packet = {
            "role": "engineer",
            "task": state.task,
            "plan": asdict(state.plan),
            "working_memory": asdict(state.working_memory),
            "repo_map": self._select_repo_map(state),
            "read_windows": self._active_read_windows(state),
            "recent_events": self._recent_events(state),
            "latest_error": state.latest_error,
            "lessons": self._select_lessons(state),
            "tools": [
                "list_tree",
                "inspect_project",
                "read_file_window",
                "read_file",
                "search_text",
                "apply_patch",
                "write_file",
            ],
            "constraints": [
                "所有路径相对 workdir",
                "修改前必须读取相关窗口",
                "首选 apply_patch",
                "修改后应请求 run_command 执行验证命令",
            ],
        }
        return json.dumps(packet, ensure_ascii=False, indent=2)

    def _active_read_windows(self, state: AgentState) -> dict[str, str]:
        """排除 dirty 文件的旧窗口。"""
        result = {}
        for key, text in state.read_windows.items():
            path = key.split(":", 1)[0]
            if path in state.dirty_files:
                continue
            result[key] = text
        return result

    def _recent_events(self, state: AgentState) -> list[dict[str, Any]]:
        events = state.event_memory[-8:]
        return [asdict(event) for event in events]

    def _select_repo_map(self, state: AgentState) -> str:
        """当前实现先返回压缩 repo map，后续可按关键词打分裁剪。"""
        return format_repo_map(state.repo_map, limit=100)

    def _select_lessons(self, state: AgentState) -> list[dict[str, Any]]:
        query = keywords(state.task + " " + state.latest_error)
        scored = []
        for item in state.lessons_memory:
            text = json.dumps(item, ensure_ascii=False)
            score = len(query & keywords(text))
            if score > 0:
                scored.append((score, item))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [item for _score, item in scored[:2]]
