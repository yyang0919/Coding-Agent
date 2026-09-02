from __future__ import annotations

import shlex
from pathlib import Path

from minimascoder.runtime.sandbox import make_diff
from minimascoder.safety.path_guard import is_secret_path
from minimascoder.core.state import AgentState, Verification


CPP_SUFFIXES = {".c", ".cc", ".cpp", ".cxx", ".h", ".hpp"}
CPP_COMPILERS = {"g++", "gcc", "clang++", "clang"}
LOCAL_EXECUTABLES = {"main", "./main", "main.exe", "./main.exe", "a.out", "./a.out", "a.exe", "./a.exe"}


def is_test_file(path: str) -> bool:
    p = Path(path.replace("\\", "/"))
    name = p.name.lower()
    parts = {part.lower() for part in p.parts}
    return "tests" in parts or name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py"


class Verifier:
    """用硬证据判断任务是否完成。"""

    def verify(self, state: AgentState) -> Verification:
        reasons: list[str] = []
        passed = True

        diff_text = make_diff(state.source_repo, state.workdir)
        if not state.changed_files:
            passed = False
            reasons.append("没有记录到文件修改")
        if not diff_text.strip():
            passed = False
            reasons.append("workdir 与 source_repo 没有非空 diff")

        if any(is_secret_path(path) for path in state.changed_files):
            passed = False
            reasons.append("修改了敏感文件")

        test_problem = self._check_test_policy(state, diff_text)
        if test_problem:
            passed = False
            reasons.append(test_problem)

        if not state.command_results:
            passed = False
            reasons.append("没有运行验证命令")
        else:
            last = state.command_results[-1]
            if not last.ok:
                passed = False
                reasons.append(f"最近验证命令失败：returncode={last.returncode}, error={last.error or ''}")
            else:
                reasons.append("最近验证命令 returncode=0")

            if self._task_requires_sample_run(state) and not (
                self._has_successful_sample_run(state) or self._has_successful_python_script_run(state)
            ):
                passed = False
                reasons.append("任务包含输入输出样例，但没有成功运行 Python 脚本或带 stdin 的样例命令")

            if self._task_requires_pytest(state) and "pytest" not in last.command.lower():
                passed = False
                reasons.append("任务要求测试，但最近命令不是 pytest")

            if self._task_requires_pytest(state) and not self._looks_like_full_pytest(last.command):
                passed = False
                reasons.append("验证命令不像全量 pytest，可能只运行了局部测试")

            cpp_problem = self._check_cpp_evidence(state)
            if cpp_problem:
                passed = False
                reasons.append(cpp_problem)

        status = "passed" if passed else "failed"
        return Verification(
            passed=passed,
            status=status,
            should_retry=not passed,
            reasons=reasons,
        )

    def _task_requires_pytest(self, state: AgentState) -> bool:
        text = (state.task + " " + state.plan.verification_command).lower()
        if "pytest" in text:
            return True
        return any(is_test_file(path) for path in state.changed_files)

    def _task_requires_sample_run(self, state: AgentState) -> bool:
        if self._task_requires_pytest(state):
            return False
        text = self._combined_task_text(state)
        indicators = ["stdin", "input", "output", "输入", "输出", "样例", "示例", "算法题"]
        return any(word in text for word in indicators)

    def _has_successful_sample_run(self, state: AgentState) -> bool:
        for result in state.command_results:
            if result.ok and result.stdin.strip() and result.stdout.strip():
                return True
        return False

    def _has_successful_python_script_run(self, state: AgentState) -> bool:
        for result in state.command_results:
            if not result.ok:
                continue
            args = result.args or self._split_command(result.command)
            if not args:
                continue
            program = _program_name(args[0])
            if program not in {"python", "python3", "py"}:
                continue
            if len(args) < 2:
                return True
            if args[1] == "-c":
                continue
            if args[1] == "-m" and len(args) >= 3:
                module = args[2].lower()
                if module in {"pytest", "compileall", "py_compile"}:
                    continue
            return True
        return False

    def _looks_like_full_pytest(self, command: str) -> bool:
        normalized = " ".join(command.lower().split())
        return normalized in {"pytest", "pytest -q", "python -m pytest", "python -m pytest -q"}

    def _check_cpp_evidence(self, state: AgentState) -> str:
        """C/C++ 修改必须用 C/C++ 命令验证，不能只靠 pytest 混过去。"""
        if not self._requires_cpp_compile(state):
            return ""

        if not self._has_successful_cpp_compile(state):
            return "修改了 C/C++ 文件，但没有成功的 g++/clang++ 编译证据"

        if self._requires_cpp_run(state) and not self._has_successful_cpp_run(state):
            return "C/C++ 任务包含输入输出样例，但没有成功运行可执行文件的证据"

        return ""

    def _requires_cpp_compile(self, state: AgentState) -> bool:
        for path in state.changed_files:
            if Path(path).suffix.lower() in CPP_SUFFIXES:
                return True

        text = self._combined_task_text(state)
        return any(word in text for word in ["c++", "cpp", "g++", "clang++"])

    def _requires_cpp_run(self, state: AgentState) -> bool:
        text = self._combined_task_text(state)
        indicators = [
            "sample_tests",
            "expected_output",
            "stdin",
            "printf",
            "./main",
            "main.exe",
            "输入",
            "输出",
            "样例",
        ]
        return any(word in text for word in indicators)

    def _has_successful_cpp_compile(self, state: AgentState) -> bool:
        for result in state.command_results:
            if not result.ok:
                continue
            if _program_name(result.command) in CPP_COMPILERS:
                return True
        return False

    def _has_successful_cpp_run(self, state: AgentState) -> bool:
        for result in state.command_results:
            if not result.ok:
                continue
            if _program_name(result.command) in LOCAL_EXECUTABLES:
                return True
        return False

    def _combined_task_text(self, state: AgentState) -> str:
        parts = [
            state.task,
            state.plan.goal,
            state.plan.verification_command,
            state.test_policy,
            " ".join(state.acceptance_criteria),
        ]
        return " ".join(parts).lower()

    def _split_command(self, command: str) -> list[str]:
        try:
            return shlex.split(command)
        except Exception:
            return []

    def _check_test_policy(self, state: AgentState, diff_text: str) -> str:
        changed_tests = [path for path in state.changed_files if is_test_file(path)]
        if not changed_tests:
            return ""

        if state.test_policy == "protect_tests":
            return "默认策略禁止修改已有测试文件"

        deleted_test_lines = []
        for line in diff_text.splitlines():
            if line.startswith("---") or line.startswith("+++"):
                continue
            if line.startswith("-") and ("assert" in line or "def test_" in line):
                deleted_test_lines.append(line)

        if deleted_test_lines:
            return "测试文件 diff 中出现测试删除或断言删除，可能弱化测试"

        return ""


def _program_name(command: str) -> str:
    """取命令的第一个词，用来判断它属于哪类验证命令。"""
    parts = command.strip().split()
    if not parts:
        return ""
    name = parts[0].replace("\\", "/").lower()
    if name.endswith(".exe") and name not in {"main.exe", "./main.exe", "a.exe", "./a.exe"}:
        name = name[:-4]
    return name
