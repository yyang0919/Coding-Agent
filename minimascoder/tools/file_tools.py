from __future__ import annotations

from pathlib import Path

from minimascoder.safety.path_guard import safe_path
from minimascoder.state import ToolResult


READ_FILE_LIMIT = 12000
WRITE_EXISTING_LIMIT = 5000


def _line_text(lines: list[str], start: int, end: int) -> str:
    """给文件片段加行号，方便模型定位。"""
    result = []
    for number in range(start, end + 1):
        if 1 <= number <= len(lines):
            result.append(f"{number:4}: {lines[number - 1].rstrip()}")
    return "\n".join(result)


def read_file_window(root: str, path: str, start: int = 1, end: int = 120) -> ToolResult:
    """读取文件的一段，而不是一次性读取大文件。"""
    try:
        target = safe_path(root, path)
        if not target.exists():
            return ToolResult(False, "read_file_window", error=f"文件不存在：{path}")
        if not target.is_file():
            return ToolResult(False, "read_file_window", error=f"目标不是文件：{path}")

        start = max(1, int(start))
        end = max(start, int(end))
        end = min(end, start + 220)

        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        text = _line_text(lines, start, min(end, len(lines)))
        header = f"文件：{path}，总行数：{len(lines)}，当前窗口：{start}-{min(end, len(lines))}"
        return ToolResult(True, "read_file_window", output=header + "\n" + text)
    except Exception as exc:
        return ToolResult(False, "read_file_window", error=f"{type(exc).__name__}: {exc}")


def read_file(root: str, path: str) -> ToolResult:
    """读取小文件。大文件会提示使用 read_file_window。"""
    try:
        target = safe_path(root, path)
        if not target.exists():
            return ToolResult(False, "read_file", error=f"文件不存在：{path}")
        if not target.is_file():
            return ToolResult(False, "read_file", error=f"目标不是文件：{path}")

        text = target.read_text(encoding="utf-8", errors="replace")
        if len(text) > READ_FILE_LIMIT:
            return ToolResult(
                False,
                "read_file",
                error=f"文件较大，请改用 read_file_window：{path}",
            )
        return ToolResult(True, "read_file", output=text)
    except Exception as exc:
        return ToolResult(False, "read_file", error=f"{type(exc).__name__}: {exc}")


def search_text(root: str, pattern: str, path: str = ".") -> ToolResult:
    """在项目中搜索文本，返回路径和行号。"""
    try:
        base = safe_path(root, path)
        if not base.exists():
            return ToolResult(False, "search_text", error=f"路径不存在：{path}")

        files = [base] if base.is_file() else list(base.rglob("*"))
        pattern_lower = pattern.lower()
        matches = []

        for file_path in files:
            if not file_path.is_file():
                continue
            if any(part in {".git", ".venv", "__pycache__", "node_modules"} for part in file_path.parts):
                continue
            try:
                lines = file_path.read_text(encoding="utf-8", errors="replace").splitlines()
            except Exception:
                continue
            for index, line in enumerate(lines, start=1):
                if pattern_lower in line.lower():
                    rel = file_path.relative_to(Path(root).resolve()).as_posix()
                    matches.append(f"{rel}:{index}: {line.strip()}")
                    if len(matches) >= 80:
                        break
            if len(matches) >= 80:
                break

        if not matches:
            return ToolResult(True, "search_text", output="没有找到匹配内容")
        return ToolResult(True, "search_text", output="\n".join(matches))
    except Exception as exc:
        return ToolResult(False, "search_text", error=f"{type(exc).__name__}: {exc}")


def apply_patch(root: str, path: str, old_text: str, new_text: str) -> ToolResult:
    """用 old_text -> new_text 做局部替换。"""
    try:
        target = safe_path(root, path)
        if not target.exists():
            return ToolResult(False, "apply_patch", error=f"文件不存在：{path}")
        if not target.is_file():
            return ToolResult(False, "apply_patch", error=f"目标不是文件：{path}")
        if not old_text:
            return ToolResult(False, "apply_patch", error="old_text 不能为空")

        content = target.read_text(encoding="utf-8", errors="replace")
        count = content.count(old_text)
        if count == 0:
            return ToolResult(False, "apply_patch", error="old_text not found")
        if count > 1:
            return ToolResult(False, "apply_patch", error="old_text 出现多次，请提供更精确的上下文")

        target.write_text(content.replace(old_text, new_text, 1), encoding="utf-8")
        return ToolResult(True, "apply_patch", output=f"patched {path}", data={"changed_file": path})
    except Exception as exc:
        return ToolResult(False, "apply_patch", error=f"{type(exc).__name__}: {exc}")


def write_file(root: str, path: str, content: str) -> ToolResult:
    """创建新文件，或覆盖很小的已有文件。大型源码建议使用 apply_patch。"""
    try:
        target = safe_path(root, path)
        if target.exists() and target.is_file():
            old = target.read_text(encoding="utf-8", errors="replace")
            if len(old) > WRITE_EXISTING_LIMIT:
                return ToolResult(False, "write_file", error="已有文件较大，请使用 apply_patch")

        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return ToolResult(True, "write_file", output=f"wrote {path}", data={"changed_file": path})
    except Exception as exc:
        return ToolResult(False, "write_file", error=f"{type(exc).__name__}: {exc}")
