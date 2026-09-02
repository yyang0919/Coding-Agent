import pytest

from minimascoder.safety.command_guard import CommandSafetyError, check_command, split_command
from minimascoder.safety.path_guard import PathSafetyError, safe_path
from minimascoder.tools.shell_tools import run_command


def test_path_guard_blocks_escape(tmp_path):
    with pytest.raises(PathSafetyError):
        safe_path(tmp_path, "../secret.txt")


def test_command_guard_allows_pytest():
    args = split_command("python -m pytest -q")
    assert args[:3] == ["python", "-m", "pytest"]


def test_command_guard_blocks_shell_pipe():
    with pytest.raises(CommandSafetyError):
        split_command("python -m pytest -q | cat")


def test_command_guard_blocks_python_inline_file_write():
    command = 'python -c "import sys, pathlib; pathlib.Path(\'graph.py\').write_text(sys.stdin.read(), encoding=\'utf-8\')"'

    with pytest.raises(CommandSafetyError, match="write_file 或 apply_patch"):
        check_command(command, allow_medium=True)


def test_command_guard_allows_python_inline_read_after_confirmation():
    command = 'python -c "print(1); print(2)"'

    check = check_command(command, allow_medium=True)

    assert check.risk_level == "medium"
    assert check.approval_required


def test_command_guard_allows_cpp_compile():
    args = split_command("g++ -std=c++17 -O2 -pipe -o main main.cpp")
    assert args[0] == "g++"


def test_medium_command_requires_confirmation():
    with pytest.raises(CommandSafetyError):
        check_command("python -m pip install pytest")

    check = check_command("python -m pip install pytest", allow_medium=True)
    assert check.risk_level == "medium"
    assert check.approval_required


def test_high_risk_command_requires_dangerous_mode():
    with pytest.raises(CommandSafetyError):
        check_command("rm temp.txt")

    check = check_command("rm temp.txt", allow_high=True)
    assert check.risk_level == "high"
    assert check.approval_required


def test_run_command_supports_stdin(tmp_path):
    script = tmp_path / "echo_input.py"
    script.write_text("import sys\nprint(sys.stdin.read().strip())\n", encoding="utf-8")

    result = run_command(str(tmp_path), "python echo_input.py", stdin="hello\n")

    assert result.ok
    assert result.stdout.strip() == "hello"
