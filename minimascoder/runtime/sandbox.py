from __future__ import annotations

import difflib
import shutil
from datetime import datetime
from pathlib import Path


IGNORED_NAMES = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    "node_modules",
    ".env",
}

IGNORED_SUFFIXES = {".pyc", ".pyo", ".log", ".exe", ".out", ".o", ".obj"}
TEXT_SUFFIXES = {
    "",
    ".py",
    ".md",
    ".txt",
    ".json",
    ".toml",
    ".yaml",
    ".yml",
    ".ini",
    ".cfg",
    ".c",
    ".cc",
    ".cpp",
    ".h",
    ".hpp",
}


def make_run_dir(base_dir: str | Path = "runs") -> Path:
    """创建本次运行目录。"""
    root = Path(base_dir)
    root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("run_%Y%m%d_%H%M%S")
    run_dir = root / stamp
    index = 1
    while run_dir.exists():
        index += 1
        run_dir = root / f"{stamp}_{index}"
    run_dir.mkdir(parents=True)
    return run_dir


def _ignore_names(_dir: str, names: list[str]) -> set[str]:
    ignored = set()
    for name in names:
        path = Path(name)
        if name in IGNORED_NAMES or path.suffix in IGNORED_SUFFIXES:
            ignored.add(name)
    return ignored


def create_sandbox(source_repo: str | Path, run_dir: str | Path) -> Path:
    """把原项目复制到 run_dir/workdir，所有修改只发生在副本里。"""
    source = Path(source_repo).resolve()
    if not source.exists():
        raise FileNotFoundError(f"项目目录不存在：{source}")
    if not source.is_dir():
        raise NotADirectoryError(f"不是目录：{source}")

    workdir = Path(run_dir).resolve() / "workdir"
    if workdir.exists():
        shutil.rmtree(workdir)
    shutil.copytree(source, workdir, ignore=_ignore_names)
    return workdir


def _is_text_file(path: Path) -> bool:
    return path.suffix.lower() in TEXT_SUFFIXES


def _iter_files(root: Path) -> list[Path]:
    files = []
    for path in root.rglob("*"):
        rel = path.relative_to(root)
        if any(part in IGNORED_NAMES for part in rel.parts):
            continue
        if path.is_file() and path.suffix.lower() not in IGNORED_SUFFIXES:
            files.append(rel)
    return sorted(files, key=lambda item: item.as_posix())


def _read_lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    if not _is_text_file(path):
        return ["[binary file omitted]\n"]
    return path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)


def make_diff(source_repo: str | Path, workdir: str | Path) -> str:
    """生成原项目和 workdir 之间的 unified diff。"""
    source = Path(source_repo).resolve()
    target = Path(workdir).resolve()
    source_files = set(_iter_files(source))
    target_files = set(_iter_files(target))

    chunks = []
    for rel in sorted(source_files | target_files, key=lambda item: item.as_posix()):
        old_path = source / rel
        new_path = target / rel
        old_lines = _read_lines(old_path)
        new_lines = _read_lines(new_path)
        if old_lines == new_lines:
            continue

        from_file = f"a/{rel.as_posix()}" if old_path.exists() else "/dev/null"
        to_file = f"b/{rel.as_posix()}" if new_path.exists() else "/dev/null"
        diff = difflib.unified_diff(old_lines, new_lines, fromfile=from_file, tofile=to_file)
        chunks.extend(diff)

    return "".join(chunks)
