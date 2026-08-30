from __future__ import annotations

from dataclasses import asdict
from typing import Callable

from minimascoder.state import ToolResult
from minimascoder.tools import file_tools, repo_tools


READ_ONLY_TOOLS = {"list_tree", "inspect_project", "read_file_window", "read_file", "search_text"}
WRITE_TOOLS = {"apply_patch", "write_file"}


class ToolRegistry:
    """工具注册表：把模型请求的工具名映射到本地函数。"""

    def __init__(self, workdir: str):
        self.workdir = workdir
        self.tools: dict[str, Callable[..., ToolResult]] = {
            "list_tree": self._list_tree,
            "inspect_project": self._inspect_project,
            "read_file_window": self._read_file_window,
            "read_file": self._read_file,
            "search_text": self._search_text,
            "apply_patch": self._apply_patch,
            "write_file": self._write_file,
        }

    def execute(self, name: str, args: dict) -> ToolResult:
        if name not in self.tools:
            return ToolResult(False, name, error=f"未知工具：{name}")
        try:
            return self.tools[name](**args)
        except TypeError as exc:
            return ToolResult(False, name, error=f"工具参数错误：{exc}")

    def to_dict(self, result: ToolResult) -> dict:
        return asdict(result)

    def _list_tree(self, path: str = ".", max_depth: int = 3) -> ToolResult:
        return repo_tools.list_tree(self.workdir, path, max_depth)

    def _inspect_project(self) -> ToolResult:
        return repo_tools.inspect_project(self.workdir)

    def _read_file_window(self, path: str, start: int = 1, end: int = 120) -> ToolResult:
        return file_tools.read_file_window(self.workdir, path, start, end)

    def _read_file(self, path: str) -> ToolResult:
        return file_tools.read_file(self.workdir, path)

    def _search_text(self, pattern: str, path: str = ".") -> ToolResult:
        return file_tools.search_text(self.workdir, pattern, path)

    def _apply_patch(self, path: str, old_text: str, new_text: str) -> ToolResult:
        return file_tools.apply_patch(self.workdir, path, old_text, new_text)

    def _write_file(self, path: str, content: str) -> ToolResult:
        return file_tools.write_file(self.workdir, path, content)
