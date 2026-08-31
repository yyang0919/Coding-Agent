from __future__ import annotations

import json
import re
import shutil
import importlib.util
from dataclasses import asdict
from typing import Any

from minimascoder.runtime.sandbox import make_diff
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
            "environment": self._environment(),
            "lessons": self._select_lessons(state),
            "constraints": [
                "只制定计划，不读写文件，不运行命令",
                "输出 JSON，包含 goal、steps、target_files、verification_command、test_policy、acceptance_criteria",
                "verification_command 必须是一条简单命令，不能包含 &&、|、>、< 等 shell 控制符",
                "如果是 C/C++ 任务，优先使用 g++ 或 clang++ 编译；如果 environment.cxx_available=false，需要在计划中说明本机无法验证 C++ 编译",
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
            "recent_command_results": self._recent_command_results(state),
            "latest_error": state.latest_error,
            "environment": self._environment(),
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
                "如果 environment.cxx_available=false，不要反复尝试 g++/clang++，也不要用 pytest 验证纯 C++ 程序；应说明代码已生成但本机缺少 C++ 编译器，无法完成本地编译验证",
            ],
        }
        return json.dumps(packet, ensure_ascii=False, indent=2)

    def build_for_judge(self, state: AgentState) -> dict[str, Any]:
        """给 JudgeAgent 的证据包：包含任务、diff、命令输出和硬规则结论。"""
        return {
            "task": state.task,
            "plan": asdict(state.plan),
            "changed_files": state.changed_files,
            "hard_verifier": {
                "passed": state.verification.passed,
                "status": state.verification.status,
                "reasons": state.verification.reasons,
            },
            "command_results": self._recent_command_results(state, limit=5),
            "diff": _limit(make_diff(state.source_repo, state.workdir), 12000),
            "environment": self._environment(),
            "instruction": [
                "请判断失败更可能是代码问题、测试问题、环境问题，还是证据不足。",
                "不要仅凭模型自述判断成功。",
            ],
        }

    def _environment(self) -> dict[str, Any]:
        """给模型看的本地能力摘要，避免模型请求不存在的命令。"""
        cxx = shutil.which("g++") or shutil.which("clang++")
        return {
            "cxx_available": bool(cxx),
            "cxx_path": cxx or "",
            "pytest_available": bool(importlib.util.find_spec("pytest")),
        }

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

    def _recent_command_results(self, state: AgentState, limit: int = 3) -> list[dict[str, Any]]:
        """压缩命令输出，避免上下文过长。"""
        results = []
        for item in state.command_results[-limit:]:
            data = asdict(item)
            data["stdout"] = _limit(data.get("stdout", ""), 4000)
            data["stderr"] = _limit(data.get("stderr", ""), 4000)
            results.append(data)
        return results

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


def _limit(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "\n... 内容较长，已截断"
