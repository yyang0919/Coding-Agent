from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import shutil
from dataclasses import asdict
from pathlib import Path
from typing import Any

from minimascoder.runtime.sandbox import make_diff
from minimascoder.core.state import AgentState
from minimascoder.tools.repo_tools import format_repo_map


def keywords(text: str) -> set[str]:
    """提取简单关键词，用于轻量检索。"""
    return set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*|[\u4e00-\u9fff]{2,}", text.lower()))


class ContextManager:
    """把状态整理成给模型看的 Context Packet。"""

    def build_for_planner(self, state: AgentState) -> str:
        state.update_working_memory("planning")
        packet = {
            "role": "planner",
            "task": state.task,
            "session_state": self._session_state(state),
            "working_memory": asdict(state.working_memory),
            "repo_tree": state.repo_tree,
            "repo_map": format_repo_map(state.repo_map, limit=80),
            "environment": self._environment(),
            "lessons": self._select_lessons(state),
            "constraints": [
                "只制定计划，不读写文件，不运行命令",
                "输出 JSON，包含 goal、steps、target_files、verification_command、test_policy、acceptance_criteria",
                "verification_command 必须是单条简单命令，不能包含 &&、||、;、| 等 shell 控制符",
                "如果是 C/C++ 任务，优先使用 g++ 或 clang++ 编译；如果 environment.cxx_available=false，需要在计划中说明本机无法完成 C++ 编译验证",
            ],
        }
        return json.dumps(packet, ensure_ascii=False, indent=2)

    def build_for_engineer(self, state: AgentState, tool_catalog: list[dict[str, Any]] | None = None) -> str:
        state.update_working_memory("engineer")
        active_windows, stale_windows = self._split_read_windows(state)
        packet = {
            "role": "engineer",
            "task": state.task,
            "plan": asdict(state.plan),
            "working_memory": asdict(state.working_memory),
            "session_state": self._session_state(state),
            "repo_map": self._select_repo_map(state),
            "read_windows": active_windows,
            "stale_read_windows": stale_windows,
            "recent_events": self._recent_events(state),
            "recent_command_results": self._recent_command_results(state),
            "latest_error": state.latest_error,
            "environment": self._environment(),
            "lessons": self._select_lessons(state),
            "tools": tool_catalog or self._default_tools(state.working_memory.current_phase),
            "constraints": [
                "所有路径相对 workdir",
                "修改前必须读取相关窗口",
                "定位符号时优先使用 search_symbol、find_definition、find_references",
                "默认 apply_patch",
                "运行测试时优先使用 run_tests",
                "修改后应请求 run_command 执行验证命令",
                "如果 environment.cxx_available=false，不要反复尝试 g++/clang++，也不要用 pytest 验证纯 C++ 程序；应说明代码已生成但本机缺少 C++ 编译器，无法完成本地编译验证",
            ],
        }
        return json.dumps(packet, ensure_ascii=False, indent=2)

    def build_for_judge(self, state: AgentState) -> dict[str, Any]:
        """给 JudgeAgent 的证据包。"""
        return {
            "task": state.task,
            "plan": asdict(state.plan),
            "session_state": self._session_state(state),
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
        """给模型看的本地能力摘要。"""
        cxx = shutil.which("g++") or shutil.which("clang++")
        return {
            "cxx_available": bool(cxx),
            "cxx_path": cxx or "",
            "pytest_available": bool(importlib.util.find_spec("pytest")),
        }

    def _default_tools(self, stage: str) -> list[dict[str, Any]]:
        stage = (stage or "").strip().lower()
        defaults = {
            "planning": ["inspect_project", "list_tree", "search_text", "search_symbol", "read_file_window"],
            "inspect": ["inspect_project", "list_tree", "read_file_window", "search_text", "search_symbol"],
            "engineer": [
                "inspect_project",
                "list_tree",
                "read_file",
                "read_file_window",
                "search_text",
                "search_symbol",
                "find_definition",
                "find_references",
                "apply_patch",
                "write_file",
                "run_tests",
                "restore_checkpoint",
            ],
            "verify": ["run_tests", "read_file_window", "search_text", "search_symbol", "restore_checkpoint"],
            "answer": ["read_file_window", "read_file", "search_text", "search_symbol", "find_definition", "find_references"],
        }
        names = defaults.get(
            stage,
            [
                "inspect_project",
                "read_file_window",
                "search_text",
                "search_symbol",
                "find_definition",
                "find_references",
                "run_tests",
                "apply_patch",
                "write_file",
                "restore_checkpoint",
            ],
        )
        return [{"name": name} for name in names]

    def _split_read_windows(self, state: AgentState) -> tuple[dict[str, Any], dict[str, Any]]:
        """把当前读窗口分成可继续使用和已经失效两类。"""
        active: dict[str, Any] = {}
        stale: dict[str, Any] = {}
        for key, value in state.read_windows.items():
            record = self._normalize_window(key, value)
            if not record:
                continue
            if self._window_is_active(state, record):
                active[key] = record
            else:
                stale[key] = record
        return active, stale

    def _normalize_window(self, key: str, value: Any) -> dict[str, Any] | None:
        if isinstance(value, dict):
            record = dict(value)
            record.setdefault("key", key)
            return record
        if isinstance(value, str):
            path, start, end = self._parse_window_key(key)
            return {
                "key": key,
                "path": path,
                "start": start,
                "end": end,
                "content": value,
                "dirty": False,
            }
        return None

    def _parse_window_key(self, key: str) -> tuple[str, int, int]:
        path = key
        start = 1
        end = 1
        if ":" in key:
            path, rest = key.rsplit(":", 1)
            if "-" in rest:
                left, right = rest.split("-", 1)
                try:
                    start = int(left)
                    end = int(right)
                except Exception:
                    start = 1
                    end = 1
        return path, start, end

    def _window_is_active(self, state: AgentState, window: dict[str, Any]) -> bool:
        path = str(window.get("path", "")).replace("\\", "/")
        if not path:
            return False
        if window.get("dirty"):
            return False
        dirty_files = {item.replace("\\", "/") for item in state.dirty_files}
        if path in dirty_files:
            return False

        expected_hash = str(window.get("file_hash", ""))
        if not expected_hash:
            return True

        file_path = Path(state.workdir).resolve() / path
        if not file_path.exists() or not file_path.is_file():
            return False

        try:
            current_hash = hashlib.sha256(file_path.read_bytes()).hexdigest()[:16]
        except Exception:
            return False
        return current_hash == expected_hash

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
        """当前先返回压缩 repo map，后续可按关键词切分。"""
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

    def _session_state(self, state: AgentState) -> dict[str, Any]:
        """给 Planner、Engineer、Judge 共享的简化状态快照。"""
        return {
            "task": state.task,
            "goal": state.plan.goal or state.task,
            "current_phase": state.working_memory.current_phase,
            "changed_files": state.changed_files,
            "dirty_files": state.dirty_files,
            "latest_error": state.latest_error,
            "verification_status": state.verification.status,
            "retry_count": state.retry_count,
            "replan_count": state.replan_count,
            "step_count": state.step_count,
            "recent_event_types": [event.type for event in state.event_memory[-5:]],
        }


def _limit(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "\n... 内容较长，已截断"
