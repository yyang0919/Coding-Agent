from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

from minimascoder.safety.path_guard import safe_path
from minimascoder.core.state import ToolResult


IGNORED_DIRS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", "node_modules", "runs"}


def list_tree(root: str, path: str = ".", max_depth: int = 3) -> ToolResult:
    """生成简洁文件树。"""
    try:
        base = safe_path(root, path)
        if not base.exists():
            return ToolResult(False, "list_tree", error=f"路径不存在：{path}")
        if not base.is_dir():
            return ToolResult(False, "list_tree", error=f"目标不是目录：{path}")

        root_path = Path(root).resolve()
        base_depth = len(base.relative_to(root_path).parts) if base != root_path else 0
        lines = []
        for item in sorted(base.rglob("*"), key=lambda p: p.as_posix()):
            rel = item.relative_to(root_path)
            if any(part in IGNORED_DIRS for part in rel.parts):
                continue
            depth = len(rel.parts) - base_depth
            if depth > max_depth:
                continue
            prefix = "[D]" if item.is_dir() else "[F]"
            lines.append(f"{prefix} {rel.as_posix()}")
            if len(lines) >= 300:
                lines.append("... 文件较多，已省略")
                break

        return ToolResult(True, "list_tree", output="\n".join(lines) or "(空目录)")
    except Exception as exc:
        return ToolResult(False, "list_tree", error=f"{type(exc).__name__}: {exc}")


def build_repo_map(root: str) -> dict[str, Any]:
    """构建简单 repo map，Python 文件用 ast 提取函数和类。"""
    root_path = Path(root).resolve()
    result: dict[str, Any] = {"files": {}}

    for path in sorted(root_path.rglob("*"), key=lambda p: p.as_posix()):
        if not path.is_file():
            continue
        rel = path.relative_to(root_path)
        if any(part in IGNORED_DIRS for part in rel.parts):
            continue
        rel_text = rel.as_posix()
        info: dict[str, Any] = {"path": rel_text, "kind": path.suffix.lower() or "text"}

        if path.suffix.lower() == ".py":
            info.update(_python_symbols(path))
        elif path.name.lower().startswith("readme"):
            info["summary"] = _first_lines(path, 8)
        elif path.suffix.lower() in {".txt", ".md", ".toml", ".json", ".yaml", ".yml"}:
            info["summary"] = _first_lines(path, 5)

        result["files"][rel_text] = info

    return result


def inspect_project(root: str) -> ToolResult:
    """返回项目结构和 repo map 摘要。"""
    try:
        tree = list_tree(root, ".", 4)
        repo_map = build_repo_map(root)
        summary = format_repo_map(repo_map, limit=80)
        return ToolResult(
            True,
            "inspect_project",
            output="文件树：\n" + tree.output + "\n\n代码索引：\n" + summary,
            data={"repo_tree": tree.output, "repo_map": repo_map},
        )
    except Exception as exc:
        return ToolResult(False, "inspect_project", error=f"{type(exc).__name__}: {exc}")


def format_repo_map(repo_map: dict[str, Any], limit: int = 120) -> str:
    lines = []
    files = repo_map.get("files", {})
    for index, (path, info) in enumerate(files.items(), start=1):
        if index > limit:
            lines.append("... repo map 较长，已省略")
            break
        lines.append(path)
        classes = info.get("classes", [])
        functions = info.get("functions", [])
        tests = info.get("tests", [])
        if classes:
            lines.append("  classes: " + ", ".join(classes))
        if functions:
            lines.append("  functions: " + ", ".join(functions))
        if tests:
            lines.append("  tests: " + ", ".join(tests))
        if info.get("summary"):
            lines.append("  summary: " + str(info["summary"]).replace("\n", " ")[:180])
    return "\n".join(lines)


def _python_symbols(path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {"classes": [], "functions": [], "tests": [], "imports": []}
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except Exception as exc:
        info["summary"] = f"Python 解析失败：{type(exc).__name__}"
        return info

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            info["classes"].append(node.name)
            for item in node.body:
                if isinstance(item, ast.FunctionDef):
                    info["functions"].append(f"{node.name}.{item.name}")
        elif isinstance(node, ast.FunctionDef):
            info["functions"].append(node.name)
            if node.name.startswith("test_"):
                info["tests"].append(node.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                info["imports"].append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                info["imports"].append(node.module)
    return info


def _first_lines(path: Path, count: int) -> str:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return ""
    return "\n".join(line.strip() for line in lines[:count] if line.strip())
