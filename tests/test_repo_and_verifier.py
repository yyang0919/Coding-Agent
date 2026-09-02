from pathlib import Path

from minimascoder.runtime.sandbox import create_sandbox, make_diff
from minimascoder.core.state import AgentState, CommandResult, Plan
from minimascoder.tools.repo_tools import build_repo_map
from minimascoder.core.verifier import Verifier


def test_repo_map_extracts_symbols(tmp_path):
    (tmp_path / "todo.py").write_text("class TodoList:\n    def add_task(self):\n        pass\n", encoding="utf-8")
    repo_map = build_repo_map(str(tmp_path))
    info = repo_map["files"]["todo.py"]
    assert "TodoList" in info["classes"]
    assert "TodoList.add_task" in info["functions"]


def test_verifier_passes_with_diff_and_command(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_text("x = 1\n", encoding="utf-8")
    run_dir = tmp_path / "run"
    workdir = create_sandbox(source, run_dir)
    (workdir / "app.py").write_text("x = 2\n", encoding="utf-8")

    state = AgentState(task="修改 app.py", source_repo=str(source), run_dir=str(run_dir), workdir=str(workdir))
    state.changed_files = ["app.py"]
    state.command_results = [CommandResult(command="python -m pytest -q", returncode=0)]

    verification = Verifier().verify(state)
    assert verification.passed


def test_python_algorithm_task_accepts_successful_sample_run(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    run_dir = tmp_path / "run"
    workdir = create_sandbox(source, run_dir)
    (workdir / "main.py").write_text("print(62)\n", encoding="utf-8")

    state = AgentState(
        task="用 Python 实现输入输出样例算法题",
        source_repo=str(source),
        run_dir=str(run_dir),
        workdir=str(workdir),
    )
    state.changed_files = ["main.py"]
    state.plan = Plan(verification_command="python main.py", acceptance_criteria=["样例输入输出正确"])
    state.command_results = [
        CommandResult(command="python -m py_compile main.py", returncode=0),
        CommandResult(command="python main.py", stdin="4 2\n1231\n", stdout="62\n", returncode=0),
    ]

    verification = Verifier().verify(state)

    assert verification.passed


def test_python_algorithm_task_rejects_only_py_compile(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    run_dir = tmp_path / "run"
    workdir = create_sandbox(source, run_dir)
    (workdir / "main.py").write_text("print(62)\n", encoding="utf-8")

    state = AgentState(
        task="用 Python 实现输入输出样例算法题",
        source_repo=str(source),
        run_dir=str(run_dir),
        workdir=str(workdir),
    )
    state.changed_files = ["main.py"]
    state.plan = Plan(verification_command="python -m py_compile main.py", acceptance_criteria=["样例输入输出正确"])
    state.command_results = [CommandResult(command="python -m py_compile main.py", returncode=0)]

    verification = Verifier().verify(state)

    assert not verification.passed
    assert any("stdin" in reason for reason in verification.reasons)


def test_python_script_task_accepts_script_run_without_stdin(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    run_dir = tmp_path / "run"
    workdir = create_sandbox(source, run_dir)
    (workdir / "graph.py").write_text("print('ok')\n", encoding="utf-8")

    state = AgentState(
        task="请为 graph.py 实现 BFS 岛屿问题的 Python 脚本版本",
        source_repo=str(source),
        run_dir=str(run_dir),
        workdir=str(workdir),
    )
    state.changed_files = ["graph.py"]
    state.plan = Plan(verification_command="python graph.py", acceptance_criteria=["graph.py 可直接运行"])
    state.command_results = [CommandResult(command="python graph.py", returncode=0, stdout="ok\n")]

    verification = Verifier().verify(state)

    assert verification.passed


def test_cpp_file_is_text_in_diff(tmp_path):
    source = tmp_path / "source"
    workdir = tmp_path / "workdir"
    source.mkdir()
    workdir.mkdir()
    (workdir / "main.cpp").write_text("int main() { return 0; }\n", encoding="utf-8")

    diff = make_diff(source, workdir)

    assert "[binary file omitted]" not in diff
    assert "+int main() { return 0; }" in diff


def test_verifier_rejects_cpp_change_with_only_pytest(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "C++").mkdir()
    run_dir = tmp_path / "run"
    workdir = create_sandbox(source, run_dir)
    (workdir / "C++" / "main.cpp").write_text("int main() { return 0; }\n", encoding="utf-8")

    state = AgentState(task="用 C++ 完成输入输出样例题", source_repo=str(source), run_dir=str(run_dir), workdir=str(workdir))
    state.changed_files = ["C++/main.cpp"]
    state.plan = Plan(test_policy="sample_tests", verification_command="g++ C++/main.cpp -o main")
    state.test_policy = "sample_tests"
    state.command_results = [
        CommandResult(command="g++ C++/main.cpp -o main", error="FileNotFoundError"),
        CommandResult(command="python -m pytest -q", returncode=0),
    ]

    verification = Verifier().verify(state)

    assert not verification.passed
    assert any("C/C++" in reason for reason in verification.reasons)


def test_verifier_accepts_cpp_compile_and_run(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "main.cpp").write_text("// old\n", encoding="utf-8")
    run_dir = tmp_path / "run"
    workdir = create_sandbox(source, run_dir)
    (workdir / "main.cpp").write_text("int main() { return 0; }\n", encoding="utf-8")

    state = AgentState(task="用 C++ 完成输入输出样例题", source_repo=str(source), run_dir=str(run_dir), workdir=str(workdir))
    state.changed_files = ["main.cpp"]
    state.plan = Plan(test_policy="sample_tests", verification_command="g++ main.cpp -o main")
    state.test_policy = "sample_tests"
    state.command_results = [
        CommandResult(command="g++ main.cpp -o main", returncode=0),
        CommandResult(command="./main", stdin="4 2\n1231\n", stdout="62\n", returncode=0),
    ]

    verification = Verifier().verify(state)

    assert verification.passed
