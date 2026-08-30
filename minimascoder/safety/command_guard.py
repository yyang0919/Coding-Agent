from __future__ import annotations

import os
import shlex
from pathlib import Path


class CommandSafetyError(ValueError):
    pass


SHELL_TOKENS = ["&&", "||", ";", "|", ">", "<", "`", "$(", "\n", "\r"]
DANGEROUS_WORDS = ["rm", "del", "format", "shutdown", "reboot", "mkfs", "diskpart"]
ALLOWED_PROGRAMS = {
    "python",
    "python3",
    "py",
    "pytest",
    "git",
    "g++",
    "gcc",
    "clang++",
    "clang",
    "main",
    "main.exe",
    "a.exe",
    "a.out",
}
READ_ONLY_GIT = {"status", "diff", "log", "show"}
COMPILERS = {"g++", "gcc", "clang++", "clang"}
LOCAL_EXECUTABLES = {"main", "main.exe", "a.exe", "a.out"}


def split_command(command: str) -> list[str]:
    """把命令拆成参数列表，后续用 shell=False 执行。"""
    if not command.strip():
        raise CommandSafetyError("命令为空")

    lower = command.lower()
    for token in SHELL_TOKENS:
        if token in command:
            raise CommandSafetyError(f"命令包含不允许的 shell 控制符：{token}")

    args = shlex.split(command, posix=(os.name != "nt"))
    if not args:
        raise CommandSafetyError("命令解析后为空")

    program = Path(args[0]).name.lower()
    if program.endswith(".exe"):
        program = program[:-4]

    if program not in ALLOWED_PROGRAMS:
        raise CommandSafetyError(f"不允许执行命令：{args[0]}")

    for word in DANGEROUS_WORDS:
        if program == word or f" {word} " in f" {lower} ":
            raise CommandSafetyError(f"命令包含危险关键字：{word}")

    if program in {"python", "python3", "py"}:
        return _check_python_command(args)
    if program == "pytest":
        return args
    if program == "git":
        return _check_git_command(args)
    if program in COMPILERS:
        return _check_compiler_command(args)
    if program in LOCAL_EXECUTABLES:
        return _check_local_executable(args)
    return args


def _check_python_command(args: list[str]) -> list[str]:
    if len(args) == 1:
        raise CommandSafetyError("禁止启动交互式 Python")

    if args[1] == "-c":
        raise CommandSafetyError("禁止 python -c 动态执行代码")

    if args[1] == "-m":
        if len(args) < 3:
            raise CommandSafetyError("python -m 缺少模块名")
        module = args[2].lower()
        if module not in {"pytest", "unittest", "compileall"}:
            raise CommandSafetyError(f"不允许执行 Python 模块：{module}")
        return args

    script = Path(args[1])
    if script.suffix.lower() != ".py":
        raise CommandSafetyError("只允许执行 .py 脚本")
    return args


def _check_git_command(args: list[str]) -> list[str]:
    sub = args[1].lower() if len(args) > 1 else "status"
    if sub not in READ_ONLY_GIT:
        raise CommandSafetyError(f"只允许只读 git 命令，不允许 git {sub}")
    return args


def _check_compiler_command(args: list[str]) -> list[str]:
    """允许 C/C++ 编译，但禁止路径逃逸到 sandbox 外面。"""
    for item in args[1:]:
        if _has_unsafe_path(item):
            raise CommandSafetyError(f"编译命令包含不安全路径：{item}")
    return args


def _check_local_executable(args: list[str]) -> list[str]:
    """只允许运行当前目录下常见的竞赛题可执行文件。"""
    for item in args:
        if _has_unsafe_path(item):
            raise CommandSafetyError(f"运行命令包含不安全路径：{item}")
    return args


def _has_unsafe_path(value: str) -> bool:
    normalized = value.replace("\\", "/")
    if normalized.startswith("/") or ":" in normalized:
        return True
    parts = [part for part in normalized.split("/") if part]
    return ".." in parts
