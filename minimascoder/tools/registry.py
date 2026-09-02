from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Callable

from minimascoder.core.state import ToolResult
from minimascoder.tools import file_tools, repo_tools


@dataclass(frozen=True)
class ToolSpec:
    """单个工具的元数据。"""

    name: str
    description: str
    category: str
    risk_level: str = "low"
    read_only: bool = True
    approval_required: bool = False
    stages: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["stages"] = list(self.stages)
        data["keywords"] = list(self.keywords)
        return data


def _spec(
    name: str,
    description: str,
    category: str,
    *,
    risk_level: str = "low",
    read_only: bool = True,
    approval_required: bool = False,
    stages: tuple[str, ...] = (),
    keywords: tuple[str, ...] = (),
) -> ToolSpec:
    return ToolSpec(
        name=name,
        description=description,
        category=category,
        risk_level=risk_level,
        read_only=read_only,
        approval_required=approval_required,
        stages=stages,
        keywords=keywords,
    )


TOOL_SPECS: dict[str, ToolSpec] = {
    "list_tree": _spec(
        "list_tree",
        "列出目录树，适合先看项目结构",
        "repo_read",
        stages=("planning", "inspect", "engineer", "answer", "verify"),
        keywords=("tree", "directory", "structure", "项目结构"),
    ),
    "inspect_project": _spec(
        "inspect_project",
        "扫描项目并提取文件树、模块、函数、类等摘要",
        "repo_read",
        stages=("planning", "inspect", "engineer", "answer", "verify"),
        keywords=("inspect", "scan", "repo_map", "project"),
    ),
    "read_file_window": _spec(
        "read_file_window",
        "按行号读取文件窗口",
        "file_read",
        stages=("planning", "inspect", "engineer", "verify", "answer"),
        keywords=("read", "window", "line", "snippet"),
    ),
    "read_file": _spec(
        "read_file",
        "读取较小的文本文件全文",
        "file_read",
        stages=("planning", "inspect", "engineer", "verify", "answer"),
        keywords=("read", "full", "text"),
    ),
    "search_text": _spec(
        "search_text",
        "在项目中搜索文本",
        "search",
        stages=("planning", "inspect", "engineer", "verify", "answer"),
        keywords=("search", "grep", "text"),
    ),
    "search_symbol": _spec(
        "search_symbol",
        "搜索函数、类、方法或引用",
        "search",
        stages=("planning", "inspect", "engineer", "verify", "answer"),
        keywords=("symbol", "function", "class", "reference"),
    ),
    "find_definition": _spec(
        "find_definition",
        "查找符号定义位置",
        "search",
        stages=("engineer", "answer", "verify"),
        keywords=("definition", "symbol", "function", "class"),
    ),
    "find_references": _spec(
        "find_references",
        "查找符号引用位置",
        "search",
        stages=("engineer", "answer", "verify"),
        keywords=("reference", "symbol", "call"),
    ),
    "run_tests": _spec(
        "run_tests",
        "运行测试或验证命令",
        "execute",
        stages=("engineer", "verify"),
        keywords=("test", "verify", "pytest", "compile"),
    ),
    "apply_patch": _spec(
        "apply_patch",
        "用 old_text -> new_text 做局部替换",
        "edit",
        read_only=False,
        approval_required=True,
        stages=("engineer",),
        keywords=("patch", "edit", "modify"),
    ),
    "write_file": _spec(
        "write_file",
        "创建新文件或覆盖小文件",
        "edit",
        read_only=False,
        approval_required=True,
        stages=("engineer",),
        keywords=("write", "create", "file"),
    ),
    "restore_checkpoint": _spec(
        "restore_checkpoint",
        "恢复到最近一次或指定 checkpoint",
        "recovery",
        read_only=False,
        approval_required=True,
        stages=("engineer", "verify"),
        keywords=("restore", "checkpoint", "recovery"),
    ),
}

READ_ONLY_TOOLS = {name for name, spec in TOOL_SPECS.items() if spec.read_only}
WRITE_TOOLS = {name for name, spec in TOOL_SPECS.items() if not spec.read_only}


class ToolRegistry:
    """工具注册表：保存元数据，并把工具映射到本地函数。"""

    def __init__(self, workdir: str):
        self.workdir = workdir
        self.tools: dict[str, Callable[..., ToolResult]] = {
            "list_tree": self._list_tree,
            "inspect_project": self._inspect_project,
            "read_file_window": self._read_file_window,
            "read_file": self._read_file,
            "search_text": self._search_text,
            "search_symbol": self._search_symbol,
            "find_definition": self._find_definition,
            "find_references": self._find_references,
            "run_tests": self._run_tests,
            "apply_patch": self._apply_patch,
            "write_file": self._write_file,
            "restore_checkpoint": self._restore_checkpoint,
        }

    def execute(self, name: str, args: dict) -> ToolResult:
        if name not in self.tools:
            return ToolResult(False, name, error=f"未知工具：{name}")
        try:
            return self.tools[name](**args)
        except TypeError as exc:
            return ToolResult(False, name, error=f"工具参数错误：{exc}")

    def spec(self, name: str) -> ToolSpec | None:
        return TOOL_SPECS.get(name)

    def is_read_only(self, name: str) -> bool:
        spec = self.spec(name)
        return True if spec is None else spec.read_only

    def catalog(self, stage: str = "", task: str = "", limit: int = 8) -> list[dict[str, Any]]:
        """按阶段和任务给出候选工具，而不是把全部工具一次性暴露。"""
        candidates = self.select(stage, task, limit=limit)
        return [item.to_dict() for item in candidates]

    def select(self, stage: str = "", task: str = "", limit: int = 8) -> list[ToolSpec]:
        stage = (stage or "").strip().lower()
        task_text = (task or "").lower()
        scored: list[tuple[int, int, ToolSpec]] = []

        for index, spec in enumerate(TOOL_SPECS.values()):
            if stage and spec.stages and stage not in spec.stages:
                continue

            score = 0
            if stage and stage in spec.stages:
                score += 5
            if spec.read_only:
                score += 1

            for keyword in spec.keywords:
                if keyword.lower() and keyword.lower() in task_text:
                    score += 2

            if stage == "verify" and spec.name == "run_tests":
                score += 3
            if stage in {"engineer", "edit"} and spec.name in {"apply_patch", "read_file_window", "find_definition", "find_references"}:
                score += 2
            if stage in {"planning", "inspect"} and spec.name in {"inspect_project", "list_tree", "search_text", "search_symbol"}:
                score += 2

            scored.append((score, index, spec))

        if not scored:
            scored = [(0, index, spec) for index, spec in enumerate(TOOL_SPECS.values())]

        scored.sort(key=lambda item: (-item[0], item[1]))
        return [spec for _score, _index, spec in scored[:limit]]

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

    def _search_symbol(self, symbol: str, path: str = ".") -> ToolResult:
        return file_tools.search_symbol(self.workdir, symbol, path)

    def _find_definition(self, symbol: str, path: str = ".") -> ToolResult:
        return file_tools.find_definition(self.workdir, symbol, path)

    def _find_references(self, symbol: str, path: str = ".") -> ToolResult:
        return file_tools.find_references(self.workdir, symbol, path)

    def _run_tests(self, command: str = "", stdin: str = "", timeout: int = 30) -> ToolResult:
        return file_tools.run_tests(self.workdir, command, stdin, timeout)

    def _apply_patch(self, path: str, old_text: str, new_text: str) -> ToolResult:
        return file_tools.apply_patch(self.workdir, path, old_text, new_text)

    def _write_file(self, path: str, content: str) -> ToolResult:
        return file_tools.write_file(self.workdir, path, content)

    def _restore_checkpoint(self, checkpoint: str = "") -> ToolResult:
        return file_tools.restore_checkpoint(self.workdir, checkpoint)
