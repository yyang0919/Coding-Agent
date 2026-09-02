from __future__ import annotations

import os
import shlex
from dataclasses import dataclass
from pathlib import Path


class CommandSafetyError(ValueError):
    pass


@dataclass
class CommandCheck:
    """命令安全检查结果。"""

    args: list[str]
    risk_level: str
    reason: str
    approval_required: bool = False


SHELL_TOKENS = ["&&", "||", ";", "|", ">", "<", "`", "$(", "\n", "\r"]
DANGEROUS_PROGRAMS = {"rm", "del", "erase", "format", "shutdown", "reboot", "mkfs", "diskpart"}
DANGEROUS_WORDS = {"--force", "-rf", "/s", "/q"}
FILE_WRITER_PROGRAMS = {"echo", "printf", "type", "copy", "xcopy", "powershell", "pwsh"}

PYTHON_NAMES = {"python", "python3", "py"}
TEST_PROGRAMS = {"pytest"}
COMPILERS = {"g++", "gcc", "clang++", "clang"}
LOCAL_EXECUTABLES = {"main", "main.exe", "a.exe", "a.out"}
MEDIUM_PROGRAMS = {"pip", "npm", "pnpm", "yarn", "cargo", "go", "make", "cmake"}

READ_ONLY_GIT = {"status", "diff", "log", "show"}


def split_command(command: str) -> list[str]:
    """兼容旧测试和旧调用：只返回参数列表，默认不允许中高风险命令。"""
    return check_command(command).args


def check_command(command: str, allow_medium: bool = False, allow_high: bool = False) -> CommandCheck:
    """把命令分成低/中/高风险，再根据用户授权决定是否放行。"""
    if not command.strip():
        raise CommandSafetyError("命令为空")

    shell_token = _find_shell_token(command)
    if shell_token:
        return _decide(
            args=[],
            risk_level="high",
            reason=f"命令包含 shell 控制符：{shell_token}。请优先拆成多条 run_command",
            allow_medium=allow_medium,
            allow_high=allow_high,
        )

    args = shlex.split(command, posix=(os.name != "nt"))
    if not args:
        raise CommandSafetyError("命令解析后为空")

    program = _program_name(args[0])
    if _has_unsafe_path_args(args):
        return _decide(
            args=args,
            risk_level="high",
            reason="命令包含绝对路径或 .. 路径，可能逃逸 sandbox",
            allow_medium=allow_medium,
            allow_high=allow_high,
        )

    if program in DANGEROUS_PROGRAMS or _has_dangerous_word(args):
        return _decide(
            args=args,
            risk_level="high",
            reason="命令包含删除、格式化、关机或强制操作等高风险行为",
            allow_medium=allow_medium,
            allow_high=allow_high,
        )

    if program in FILE_WRITER_PROGRAMS:
        return _decide(
            args=args,
            risk_level="high",
            reason="命令可能绕过受控文件工具写入文件，请使用 write_file 或 apply_patch",
            allow_medium=allow_medium,
            allow_high=allow_high,
        )

    if program in PYTHON_NAMES:
        return _check_python_command(args, allow_medium, allow_high)
    if program in TEST_PROGRAMS:
        return CommandCheck(args=args, risk_level="low", reason="运行测试命令")
    if program == "git":
        return _check_git_command(args, allow_medium, allow_high)
    if program in COMPILERS:
        return CommandCheck(args=args, risk_level="low", reason="编译当前 sandbox 中的代码")
    if program in LOCAL_EXECUTABLES:
        return CommandCheck(args=args, risk_level="low", reason="运行当前 sandbox 中的本地程序")
    if program in MEDIUM_PROGRAMS:
        return _decide(
            args=args,
            risk_level="medium",
            reason="可能安装依赖、联网、构建项目或改动工作区，需要用户确认",
            allow_medium=allow_medium,
            allow_high=allow_high,
        )

    return _decide(
        args=args,
        risk_level="medium",
        reason=f"未知命令：{args[0]}，需要用户确认后执行",
        allow_medium=allow_medium,
        allow_high=allow_high,
    )


def _check_python_command(args: list[str], allow_medium: bool, allow_high: bool) -> CommandCheck:
    if len(args) == 1:
        return _decide(args, "medium", "交互式 Python 可能阻塞运行，需要用户确认", allow_medium, allow_high)

    if args[1] == "-c":
        code = _strip_outer_quotes(args[2]) if len(args) > 2 else ""
        if _python_inline_writes_file(code):
            return _decide(
                args,
                "high",
                "python -c 试图写入文件，请使用 write_file 或 apply_patch",
                allow_medium,
                allow_high,
            )
        return _decide(args, "medium", "python -c 会动态执行代码，需要用户确认", allow_medium, allow_high)

    if args[1] == "-m":
        if len(args) < 3:
            raise CommandSafetyError("python -m 缺少模块名")
        module = args[2].lower()
        if module in {"pytest", "unittest", "compileall"}:
            return CommandCheck(args=args, risk_level="low", reason=f"运行安全的 Python 模块：{module}")
        if module == "pip":
            return _decide(args, "medium", "pip 可能安装依赖或访问网络，需要用户确认", allow_medium, allow_high)
        return _decide(args, "medium", f"Python 模块 {module} 不在低风险列表，需要用户确认", allow_medium, allow_high)

    script = Path(args[1])
    if script.suffix.lower() == ".py":
        return CommandCheck(args=args, risk_level="low", reason="运行当前项目中的 Python 脚本")

    return _decide(args, "medium", "Python 命令形式不常见，需要用户确认", allow_medium, allow_high)


def _check_git_command(args: list[str], allow_medium: bool, allow_high: bool) -> CommandCheck:
    sub = args[1].lower() if len(args) > 1 else "status"
    if sub in READ_ONLY_GIT:
        return CommandCheck(args=args, risk_level="low", reason=f"只读 git 命令：git {sub}")
    if sub in {"add", "commit", "branch", "checkout", "switch", "merge", "pull", "push", "restore"}:
        return _decide(args, "medium", f"git {sub} 会改变仓库或访问远程，需要用户确认", allow_medium, allow_high)
    return _decide(args, "high", f"git {sub} 风险较高或不常见", allow_medium, allow_high)


def _decide(
    args: list[str],
    risk_level: str,
    reason: str,
    allow_medium: bool,
    allow_high: bool,
) -> CommandCheck:
    if risk_level == "low":
        return CommandCheck(args=args, risk_level=risk_level, reason=reason)

    if risk_level == "medium":
        if allow_medium or allow_high:
            return CommandCheck(args=args, risk_level=risk_level, reason=reason, approval_required=True)
        raise CommandSafetyError("中风险命令需要用户确认：" + reason)

    if allow_high:
        return CommandCheck(args=args, risk_level=risk_level, reason=reason, approval_required=True)
    raise CommandSafetyError("高风险命令已拒绝：" + reason)


def _find_shell_token(command: str) -> str:
    outside = _outside_quotes(command)
    for token in SHELL_TOKENS:
        if token in outside:
            return token
    return ""


def _outside_quotes(command: str) -> str:
    result = []
    quote = ""
    escaped = False
    for char in command:
        if escaped:
            escaped = False
            if not quote:
                result.append(" ")
            continue
        if char == "\\":
            escaped = True
            if not quote:
                result.append(char)
            continue
        if quote:
            if char == quote:
                quote = ""
            continue
        if char in {"'", '"'}:
            quote = char
            continue
        result.append(char)
    return "".join(result)


def _program_name(value: str) -> str:
    program = Path(value).name.lower()
    if program.endswith(".exe"):
        program = program[:-4]
    return program


def _has_dangerous_word(args: list[str]) -> bool:
    lower_args = {item.lower() for item in args}
    return bool(lower_args & DANGEROUS_WORDS)


def _has_unsafe_path_args(args: list[str]) -> bool:
    for item in args:
        if _looks_like_option(item):
            continue
        if _has_unsafe_path(item):
            return True
    return False


def _looks_like_option(value: str) -> bool:
    return value.startswith("-") and not value.startswith("./")


def _has_unsafe_path(value: str) -> bool:
    normalized = value.replace("\\", "/")
    if normalized.startswith("/") or ":" in normalized:
        return True
    parts = [part for part in normalized.split("/") if part]
    return ".." in parts


def _strip_outer_quotes(value: str) -> str:
    text = value.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {"'", '"'}:
        return text[1:-1]
    return text


def _python_inline_writes_file(code: str) -> bool:
    lower = code.lower()
    patterns = [
        ".write_text(",
        ".write_bytes(",
        ".write(",
        "open(",
        "pathlib.path(",
        "shutil.copy",
        "shutil.move",
        "os.remove(",
        "os.unlink(",
        "os.rename(",
        "os.replace(",
    ]
    if not any(pattern in lower for pattern in patterns):
        return False

    write_indicators = [
        ".write_text(",
        ".write_bytes(",
        ".write(",
        ",'w'",
        ', "w"',
        ",'a'",
        ', "a"',
        "mode='w'",
        'mode="w"',
        "mode='a'",
        'mode="a"',
        "shutil.copy",
        "shutil.move",
        "os.remove(",
        "os.unlink(",
        "os.rename(",
        "os.replace(",
    ]
    return any(item in lower for item in write_indicators)
