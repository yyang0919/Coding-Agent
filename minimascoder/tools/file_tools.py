from __future__ import annotations

import ast
import hashlib
import re
import shutil
from datetime import datetime
from pathlib import Path

from minimascoder.safety.path_guard import safe_path
from minimascoder.core.state import ToolResult
from minimascoder.tools.shell_tools import run_command


READ_FILE_LIMIT = 12000
WRITE_EXISTING_LIMIT = 5000
CHECKPOINT_DIR_NAME = ".minimascoder_checkpoints"
SEARCH_IGNORE_NAMES = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", "node_modules", CHECKPOINT_DIR_NAME}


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

        raw = target.read_bytes()
        lines = raw.decode("utf-8", errors="replace").splitlines()
        text = _line_text(lines, start, min(end, len(lines)))
        header = f"文件：{path}，总行数：{len(lines)}，当前窗口：{start}-{min(end, len(lines))}"
        return ToolResult(
            True,
            "read_file_window",
            output=header + "\n" + text,
            data={
                "path": path,
                "start": start,
                "end": end,
                "line_count": len(lines),
                "file_hash": _file_hash(raw),
            },
        )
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
            if any(part in SEARCH_IGNORE_NAMES for part in file_path.parts):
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


def search_symbol(root: str, symbol: str, path: str = ".") -> ToolResult:
    """搜索符号名称，优先返回定义，其次返回相关引用。"""
    return _search_symbol_impl(root, symbol, path, mode="all")


def find_definition(root: str, symbol: str, path: str = ".") -> ToolResult:
    """查找符号定义位置。"""
    return _search_symbol_impl(root, symbol, path, mode="definition")


def find_references(root: str, symbol: str, path: str = ".") -> ToolResult:
    """查找符号引用位置。"""
    return _search_symbol_impl(root, symbol, path, mode="reference")


def run_tests(root: str, command: str = "", stdin: str = "", timeout: int = 30) -> ToolResult:
    """运行常见测试命令。

    如果用户没有显式给命令，就自动挑一个尽量安全、尽量常见的测试命令。
    """
    try:
        selected = command.strip() or _guess_test_command(root)
        if not selected:
            return ToolResult(False, "run_tests", error="无法自动判断测试命令，请显式提供 command")
        result = run_command(root, selected, stdin=stdin, timeout=timeout)
        return ToolResult(
            result.ok,
            "run_tests",
            output=result.stdout,
            error=result.error or result.stderr or (None if result.ok else "测试命令执行失败"),
            data={
                "command": result.command,
                "args": result.args,
                "returncode": result.returncode,
                "stdout": result.stdout,
                "stderr": result.stderr,
                "risk_level": result.risk_level,
                "approval_required": result.approval_required,
                "stdin": stdin,
            },
        )
    except Exception as exc:
        return ToolResult(False, "run_tests", error=f"{type(exc).__name__}: {exc}")


def restore_checkpoint(root: str, checkpoint: str = "") -> ToolResult:
    """把 workdir 恢复到最近一次 checkpoint 或指定 checkpoint。"""
    try:
        root_path = Path(safe_path(root, ".")).resolve()
        checkpoint_root = _checkpoint_root(root_path)
        if not checkpoint_root.exists():
            return ToolResult(False, "restore_checkpoint", error="没有可恢复的 checkpoint")

        snapshot = _select_checkpoint(checkpoint_root, checkpoint)
        if not snapshot:
            return ToolResult(False, "restore_checkpoint", error="没有找到匹配的 checkpoint")

        _clear_directory(root_path)
        shutil.copytree(snapshot, root_path, dirs_exist_ok=True)
        return ToolResult(
            True,
            "restore_checkpoint",
            output=f"restored {snapshot.name}",
            data={"checkpoint": snapshot.name, "restored": True},
        )
    except Exception as exc:
        return ToolResult(False, "restore_checkpoint", error=f"{type(exc).__name__}: {exc}")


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

        snapshot = _save_checkpoint(root, f"patch_{_safe_name(path)}")
        if snapshot is None:
            return ToolResult(False, "apply_patch", error="无法创建 checkpoint，已取消修改")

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

        snapshot = _save_checkpoint(root, f"write_{_safe_name(path)}")
        if snapshot is None:
            return ToolResult(False, "write_file", error="无法创建 checkpoint，已取消修改")

        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return ToolResult(True, "write_file", output=f"wrote {path}", data={"changed_file": path})
    except Exception as exc:
        return ToolResult(False, "write_file", error=f"{type(exc).__name__}: {exc}")


def _search_symbol_impl(root: str, symbol: str, path: str, mode: str) -> ToolResult:
    try:
        base = safe_path(root, path)
        if not base.exists():
            return ToolResult(False, "search_symbol", error=f"路径不存在：{path}")

        symbol = symbol.strip()
        if not symbol:
            return ToolResult(False, "search_symbol", error="symbol 不能为空")

        files = [base] if base.is_file() else list(base.rglob("*"))
        results = []
        for file_path in files:
            if not file_path.is_file():
                continue
            if any(part in SEARCH_IGNORE_NAMES for part in file_path.parts):
                continue
            rel = file_path.relative_to(Path(root).resolve()).as_posix()
            results.extend(_symbol_hits_in_file(file_path, rel, symbol, mode))
            if len(results) >= 80:
                break

        if not results:
            return ToolResult(True, "search_symbol", output="没有找到匹配的符号")
        title = {
            "definition": "定义",
            "reference": "引用",
            "all": "定义和引用",
        }.get(mode, "定义和引用")
        return ToolResult(True, "search_symbol", output=f"{symbol} 的{title}：\n" + "\n".join(results[:80]))
    except Exception as exc:
        return ToolResult(False, "search_symbol", error=f"{type(exc).__name__}: {exc}")


def _symbol_hits_in_file(path: Path, rel: str, symbol: str, mode: str) -> list[str]:
    hits = []
    suffix = path.suffix.lower()
    if suffix == ".py":
        hits.extend(_python_symbol_hits(path, rel, symbol, mode))
        if mode != "definition":
            hits.extend(_text_reference_hits(path, rel, symbol))
        return hits

    if mode == "definition":
        return _text_definition_hits(path, rel, symbol)
    if mode == "reference":
        return _text_reference_hits(path, rel, symbol)
    return _text_definition_hits(path, rel, symbol) + _text_reference_hits(path, rel, symbol)


def _python_symbol_hits(path: Path, rel: str, symbol: str, mode: str) -> list[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return []

    hits = []

    class Visitor(ast.NodeVisitor):
        def __init__(self) -> None:
            self.class_stack: list[str] = []

        def visit_ClassDef(self, node: ast.ClassDef) -> None:
            if _symbol_match(node.name, symbol) and mode in {"definition", "all"}:
                hits.append(f"[def] {rel}:{node.lineno}: class {node.name}")
            self.class_stack.append(node.name)
            self.generic_visit(node)
            self.class_stack.pop()

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            qualified = ".".join([*self.class_stack, node.name]) if self.class_stack else node.name
            if mode in {"definition", "all"} and (_symbol_match(node.name, symbol) or _symbol_match(qualified, symbol)):
                kind = "method" if self.class_stack else "def"
                hits.append(f"[{kind}] {rel}:{node.lineno}: {qualified}")
            self.generic_visit(node)

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            qualified = ".".join([*self.class_stack, node.name]) if self.class_stack else node.name
            if mode in {"definition", "all"} and (_symbol_match(node.name, symbol) or _symbol_match(qualified, symbol)):
                kind = "method" if self.class_stack else "def"
                hits.append(f"[{kind}] {rel}:{node.lineno}: {qualified}")
            self.generic_visit(node)

    Visitor().visit(tree)
    return hits


def _text_definition_hits(path: Path, rel: str, symbol: str) -> list[str]:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    hits = []
    for index, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped.startswith("class ") and _symbol_match(_extract_decl_name(stripped, "class"), symbol):
            hits.append(f"[def] {rel}:{index}: {stripped}")
        if stripped.startswith("def ") and _symbol_match(_extract_decl_name(stripped, "def"), symbol):
            hits.append(f"[def] {rel}:{index}: {stripped}")
        if len(hits) >= 20:
            break
    return hits


def _text_reference_hits(path: Path, rel: str, symbol: str) -> list[str]:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    hits = []
    symbol_lower = symbol.lower()
    for index, line in enumerate(lines, start=1):
        if symbol_lower in line.lower():
            hits.append(f"[ref] {rel}:{index}: {line.strip()}")
        if len(hits) >= 20:
            break
    return hits


def _extract_decl_name(line: str, prefix: str) -> str:
    text = line[len(prefix):].strip()
    if prefix == "def" and "(" in text:
        return text.split("(", 1)[0].strip()
    if prefix == "class" and "(" in text:
        return text.split("(", 1)[0].strip()
    return text.split(":", 1)[0].strip()


def _symbol_match(candidate: str, symbol: str) -> bool:
    c = candidate.lower().strip()
    s = symbol.lower().strip()
    return c == s or c.endswith("." + s) or s in c


def _guess_test_command(root: str) -> str:
    root_path = Path(root).resolve()
    if (root_path / "pytest.ini").exists() or (root_path / "pyproject.toml").exists():
        return "python -m pytest -q"

    py_tests = list(root_path.rglob("test_*.py"))
    if py_tests:
        return "python -m pytest -q"

    py_files = [path for path in root_path.rglob("*.py") if path.is_file() and "checkpoints" not in path.parts]
    if py_files:
        main_py = root_path / "main.py"
        if main_py.exists():
            return "python -m compileall main.py"
        return "python -m compileall ."

    cpp_files = [path for path in root_path.rglob("*.cpp") if path.is_file()]
    if cpp_files:
        first = cpp_files[0].relative_to(root_path).as_posix()
        return f"g++ -std=c++17 -O2 -Wall -Wextra {first} -o main"

    return ""


def _checkpoint_root(root: Path) -> Path:
    return root.resolve().parent / CHECKPOINT_DIR_NAME


def _save_checkpoint(root: str, reason: str) -> Path | None:
    try:
        root_path = Path(root).resolve()
        checkpoint_root = _checkpoint_root(root_path)
        checkpoint_root.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        snapshot = checkpoint_root / f"checkpoint_{stamp}_{_safe_name(reason)}"
        shutil.copytree(root_path, snapshot, ignore=_checkpoint_ignore)
        return snapshot
    except Exception:
        return None


def _select_checkpoint(checkpoint_root: Path, checkpoint: str) -> Path | None:
    items = sorted([path for path in checkpoint_root.iterdir() if path.is_dir()], key=lambda p: p.name)
    if not items:
        return None
    if not checkpoint.strip():
        return items[-1]
    target = checkpoint.strip().lower()
    for item in reversed(items):
        if target == item.name.lower() or target in item.name.lower():
            return item
    return None


def _checkpoint_ignore(_dir: str, names: list[str]) -> set[str]:
    ignored = set()
    for name in names:
        if name in SEARCH_IGNORE_NAMES:
            ignored.add(name)
    return ignored


def _clear_directory(root: Path) -> None:
    for item in root.iterdir():
        if item.is_dir():
            shutil.rmtree(item)
        else:
            item.unlink()


def _safe_name(value: str) -> str:
    text = re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip())
    return text[:32] or "item"


def _file_hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()[:16]
