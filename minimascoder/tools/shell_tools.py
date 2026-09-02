from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from minimascoder.safety.command_guard import check_command
from minimascoder.core.state import CommandResult


OUTPUT_LIMIT = 8000


def run_command(
    workdir: str,
    command: str,
    stdin: str = "",
    timeout: int = 30,
    allow_medium: bool = False,
    allow_high: bool = False,
) -> CommandResult:
    """在 workdir 中执行命令。命令已被安全检查，并且 shell=False。"""
    try:
        check = check_command(command, allow_medium=allow_medium, allow_high=allow_high)
        args = check.args
        if not args:
            raise ValueError("命令无法在 shell=False 模式下执行，请拆成多条简单命令")
        args = _normalize_python(args)
        args = _normalize_local_executable(workdir, args)
    except Exception as exc:
        return CommandResult(command=command, stdin=stdin, error=f"{type(exc).__name__}: {exc}")

    try:
        result = subprocess.run(
            args,
            cwd=workdir,
            shell=False,
            input=stdin if stdin else None,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return CommandResult(
            command=command,
            args=args,
            stdin=stdin,
            risk_level=check.risk_level,
            safety_reason=check.reason,
            approval_required=check.approval_required,
            returncode=result.returncode,
            stdout=_limit(result.stdout),
            stderr=_limit(result.stderr),
        )
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout if isinstance(exc.stdout, str) else ""
        stderr = exc.stderr if isinstance(exc.stderr, str) else ""
        return CommandResult(
            command=command,
            args=args,
            stdin=stdin,
            risk_level=check.risk_level,
            safety_reason=check.reason,
            approval_required=check.approval_required,
            stdout=_limit(stdout),
            stderr=_limit(stderr),
            timed_out=True,
            error="命令执行超时",
        )
    except Exception as exc:
        return CommandResult(
            command=command,
            args=args,
            stdin=stdin,
            risk_level=check.risk_level,
            safety_reason=check.reason,
            approval_required=check.approval_required,
            error=f"{type(exc).__name__}: {exc}",
        )


def _normalize_python(args: list[str]) -> list[str]:
    """统一使用当前解释器，避免 Windows 上跑到别的 Python。"""
    if not args:
        return args
    name = Path(args[0]).name.lower()
    if name.endswith(".exe"):
        name = name[:-4]
    if name in {"python", "python3", "py"}:
        return [sys.executable, *args[1:]]
    if name == "pytest":
        return [sys.executable, "-m", "pytest", *args[1:]]
    return args


def _normalize_local_executable(workdir: str, args: list[str]) -> list[str]:
    """Windows 下 g++ -o main 通常会生成 main.exe，这里帮模型做一点兼容。"""
    if not args:
        return args

    if sys.platform != "win32":
        return args

    first = args[0].replace("\\", "/")
    if first in {"main", "./main", "main.exe", "./main.exe"}:
        exe = Path(workdir) / "main.exe"
        if exe.exists():
            return [str(exe), *args[1:]]

    if first in {"a.exe", "./a.exe"}:
        exe = Path(workdir) / "a.exe"
        if exe.exists():
            return [str(exe), *args[1:]]

    return args


def _limit(text: str) -> str:
    if len(text) <= OUTPUT_LIMIT:
        return text
    return text[:OUTPUT_LIMIT] + "\n... 输出过长，已截断"
