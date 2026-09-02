from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path
import urllib.request

from minimascoder.core.llm import LLMClient, LLMError
from minimascoder.core.context import ContextManager
from minimascoder.core.prompts import PLANNER_SYSTEM_PROMPT
from minimascoder.core.state import AgentState
from minimascoder.workflow.orchestrator import Orchestrator
from minimascoder.workflow.session_manager import SessionManager
from minimascoder.tools.repo_tools import inspect_project


def main() -> None:
    parser = argparse.ArgumentParser(prog="minimascoder", description="MiniMAS Coder 轻量级编程智能体")
    sub = parser.add_subparsers(dest="command")

    run_parser = sub.add_parser("run", help="运行一个 coding agent 任务")
    run_parser.add_argument("task", help="用户任务")
    run_parser.add_argument("--repo", default="examples/todo_app", help="目标项目目录")
    run_parser.add_argument("--max-steps", type=int, default=20)
    run_parser.add_argument("--max-retries", type=int, default=3)
    run_parser.add_argument("--allow-medium-commands", action="store_true", help="允许 pip/npm/cargo 等中风险命令")
    run_parser.add_argument(
        "--dangerously-allow-high-risk-commands",
        action="store_true",
        help="允许删除、非只读 git 等高风险命令，只应在可信 sandbox 中临时使用",
    )

    apply_parser = sub.add_parser("apply-run", help="把某次 run 的 workdir 文件复制回原项目")
    apply_parser.add_argument("run_dir", help="runs/run_xxx 目录")
    apply_parser.add_argument("--yes", action="store_true", help="确认应用修改")

    chat_parser = sub.add_parser("chat", help="进入多轮会话模式")
    chat_parser.add_argument("--repo", default="", help="目标项目目录；用于创建新 session")
    chat_parser.add_argument("--session", default="", help="已有 sessions/session_xxx 目录；用于恢复历史会话")
    chat_parser.add_argument("--max-steps", type=int, default=20)
    chat_parser.add_argument("--max-retries", type=int, default=3)
    chat_parser.add_argument("--allow-medium-commands", action="store_true", help="允许 pip/npm/cargo 等中风险命令")
    chat_parser.add_argument(
        "--dangerously-allow-high-risk-commands",
        action="store_true",
        help="允许删除、非只读 git 等高风险命令，只应在可信 sandbox 中临时使用",
    )

    sub.add_parser("sessions", help="列出本地保存的历史会话")

    apply_session_parser = sub.add_parser("apply-session", help="把某个 session 的 workdir 文件复制回原项目")
    apply_session_parser.add_argument("session_dir", help="sessions/session_xxx 目录")
    apply_session_parser.add_argument("--yes", action="store_true", help="确认应用修改")

    sub.add_parser("doctor", help="检查基本环境")
    sub.add_parser("version", help="显示当前使用的代码路径和进程信息")
    sub.add_parser("llm-smoke", help="只测试模型接口是否能返回内容，不发送仓库代码")

    task_smoke_parser = sub.add_parser("llm-task-smoke", help="发送接近真实 Planner 的 prompt，排查任务级模型调用")
    task_smoke_parser.add_argument("--repo", default="examples/todo_app", help="目标项目目录")
    task_smoke_parser.add_argument(
        "--task",
        default="请为 examples/todo_app 添加 search_tasks(keyword) 功能，要求支持大小写不敏感搜索；补充 pytest 测试，并运行测试直到全部通过。",
        help="用于测试的任务",
    )

    web_parser = sub.add_parser("web", help="启动本地网页控制台")
    web_parser.add_argument("--host", default="127.0.0.1")
    web_parser.add_argument("--port", type=int, default=8765)
    web_parser.add_argument("--open", action="store_true", help="启动后自动打开浏览器")

    args = parser.parse_args()
    if args.command == "run":
        run_task(
            args.task,
            args.repo,
            args.max_steps,
            args.max_retries,
            args.allow_medium_commands,
            args.dangerously_allow_high_risk_commands,
        )
    elif args.command == "apply-run":
        apply_run(args.run_dir, args.yes)
    elif args.command == "chat":
        chat_session(
            repo=args.repo,
            session=args.session,
            max_steps=args.max_steps,
            max_retries=args.max_retries,
            allow_medium_commands=args.allow_medium_commands,
            allow_high_risk_commands=args.dangerously_allow_high_risk_commands,
        )
    elif args.command == "sessions":
        list_sessions()
    elif args.command == "apply-session":
        apply_session(args.session_dir, args.yes)
    elif args.command == "doctor":
        doctor()
    elif args.command == "version":
        version()
    elif args.command == "llm-smoke":
        llm_smoke()
    elif args.command == "llm-task-smoke":
        llm_task_smoke(args.repo, args.task)
    elif args.command == "web":
        from minimascoder.app.web_server import serve

        serve(host=args.host, port=args.port, open_browser=args.open)
    else:
        parser.print_help()


def run_task(
    task: str,
    repo: str,
    max_steps: int,
    max_retries: int,
    allow_medium_commands: bool = False,
    allow_high_risk_commands: bool = False,
) -> None:
    task = _repair_mojibake(task)
    agent = Orchestrator(
        max_steps=max_steps,
        max_retries=max_retries,
        allow_medium_commands=allow_medium_commands,
        allow_high_risk_commands=allow_high_risk_commands,
    )
    state = agent.run(task, repo)
    print("\n=== MiniMAS Coder 运行结束 ===")
    print("success:", state.success)
    print("verification:", state.verification.status)
    print("run_dir:", state.run_dir)
    print("workdir:", state.workdir)
    print("report:", str(Path(state.run_dir) / "final_report.md"))
    print("diff:", str(Path(state.run_dir) / "diff.patch"))


def apply_run(run_dir: str, yes: bool) -> None:
    """把 workdir 的结果复制回 source_repo。这个命令需要用户显式 --yes。"""
    path = Path(run_dir).resolve()
    repo_info = path / "repo_info.json"
    workdir = path / "workdir"
    if not repo_info.exists() or not workdir.exists():
        raise SystemExit("run_dir 不完整，缺少 repo_info.json 或 workdir")
    if not yes:
        raise SystemExit("这是写回原项目的操作，请加 --yes 确认")

    info = json.loads(repo_info.read_text(encoding="utf-8"))
    source = Path(info["source_repo"]).resolve()
    if not source.exists():
        raise SystemExit(f"原项目不存在：{source}")

    for item in workdir.rglob("*"):
        if item.is_dir():
            continue
        rel = item.relative_to(workdir)
        target = source / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target)
    print("已将 workdir 文件复制回原项目：", source)


def chat_session(
    repo: str,
    session: str,
    max_steps: int,
    max_retries: int,
    allow_medium_commands: bool = False,
    allow_high_risk_commands: bool = False,
) -> None:
    """多轮会话入口。每个 session 都有独立 workdir。"""
    manager = SessionManager(
        max_steps=max_steps,
        max_retries=max_retries,
        allow_medium_commands=allow_medium_commands,
        allow_high_risk_commands=allow_high_risk_commands,
    )

    if session:
        session_dir = manager.resolve_session_dir(session)
        print("已恢复历史会话：", session_dir)
    else:
        if not repo:
            raise SystemExit("创建新会话需要提供 --repo，恢复旧会话需要提供 --session")
        session_dir = manager.create_session(repo)
        print("已创建新会话：", session_dir)

    print("输入 /exit 退出，/status 查看状态，/apply 应用修改到原项目。")

    while True:
        try:
            text = input("MiniMAS> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n会话已退出。")
            break

        text = _repair_mojibake(text)
        if not text:
            continue
        if text == "/exit":
            print("会话已退出。")
            break
        if text == "/apply":
            confirm = input("确认把该 session 的 workdir 写回原项目？请输入 yes：").strip().lower()
            if confirm == "yes":
                source = manager.apply_session(session_dir)
                print("已应用到原项目：", source)
            else:
                print("已取消应用。")
            continue

        if text == "/status":
            text = "查看当前会话状态"

        reply = manager.handle_message(session_dir, text)
        print("\n" + reply.message)
        if reply.turn_dir:
            print("turn_dir:", reply.turn_dir)
        print()


def list_sessions() -> None:
    """列出历史会话。"""
    manager = SessionManager()
    sessions = manager.list_sessions()
    if not sessions:
        print("暂无历史会话。")
        return

    for item in sessions:
        flag = "有未应用修改" if item.get("has_unapplied_changes") else "无未应用修改"
        print(
            item.get("session_dir", ""),
            "|",
            item.get("title", ""),
            "|",
            item.get("last_verification_status", ""),
            "|",
            flag,
        )


def apply_session(session_dir: str, yes: bool) -> None:
    """把 session 的结果复制回原项目。这个命令需要用户显式 --yes。"""
    if not yes:
        raise SystemExit("这是写回原项目的操作，请加 --yes 确认")
    manager = SessionManager()
    source = manager.apply_session(session_dir)
    print("已将 session workdir 文件复制回原项目：", source)


def doctor() -> None:
    client = LLMClient()
    print("Python 环境正常。")
    print("PYTHON_EXECUTABLE=" + sys.executable)
    print("当前模型配置：")
    if client.api_key:
        print(f"OPENAI_API_KEY=SET(length={len(client.api_key)})")
    else:
        print("OPENAI_API_KEY=NOT SET")
    print("OPENAI_BASE_URL=" + (client.base_url or "NOT SET"))
    print("CHAT_COMPLETIONS_URL=" + client.chat_url)
    print("OPENAI_MODEL=" + (client.model or "NOT SET"))
    proxies = urllib.request.getproxies()
    if proxies:
        print("SYSTEM_PROXY=DETECTED(" + ", ".join(sorted(proxies.keys())) + ")")
    else:
        print("SYSTEM_PROXY=NONE")
    if importlib.util.find_spec("pytest"):
        print("PYTEST=OK")
    else:
        print("PYTEST=NOT INSTALLED，请运行：python -m pip install -r requirements.txt")
    cxx = shutil.which("g++") or shutil.which("clang++")
    if cxx:
        print("CXX=OK(" + cxx + ")")
    else:
        print("CXX=NOT FOUND，运行 C++ 任务前请安装 MinGW-w64/MSYS2，或把 g++ 加入 PATH")
    print(".env 文件：" + ("存在" if Path(".env").exists() else "不存在"))
    print("提示：可以复制 .env.example 为 .env，然后填入真实配置。")


def version() -> None:
    """显示当前命令实际加载的代码位置，排查旧进程/旧代码问题。"""
    import minimascoder
    import minimascoder.app.web_server
    import minimascoder.core.llm
    import minimascoder.workflow.orchestrator

    files = [
        Path(minimascoder.__file__).resolve(),
        Path(minimascoder.core.llm.__file__).resolve(),
        Path(minimascoder.workflow.orchestrator.__file__).resolve(),
        Path(minimascoder.app.web_server.__file__).resolve(),
    ]

    print("PID=" + str(os.getpid()))
    print("PYTHON_EXECUTABLE=" + sys.executable)
    for path in files:
        print(str(path) + " | mtime=" + str(path.stat().st_mtime))


def llm_smoke() -> None:
    """最小模型连通性测试：不读取仓库，也不发送代码。"""
    client = LLMClient()
    print("CHAT_COMPLETIONS_URL=" + client.chat_url)
    print("OPENAI_MODEL=" + (client.model or "NOT SET"))

    try:
        content = client.chat(
            "你是一个接口测试助手。请严格输出 JSON，不要输出解释。",
            '请只输出这个 JSON：{"ok": true}',
        )
    except LLMError as exc:
        raise SystemExit("模型连通性测试失败：" + str(exc)) from exc

    print("模型返回预览：")
    print(content[:500])


def llm_task_smoke(repo: str, task: str) -> None:
    """发送接近真实 Planner 的 prompt，用来排查 smoke 成功但 agent 失败的问题。"""
    client = LLMClient()
    print("CHAT_COMPLETIONS_URL=" + client.chat_url)
    print("OPENAI_MODEL=" + (client.model or "NOT SET"))
    proxies = urllib.request.getproxies()
    print("SYSTEM_PROXY=" + ("DETECTED(" + ", ".join(sorted(proxies.keys())) + ")" if proxies else "NONE"))
    print("测试类型：真实任务级 Planner prompt")

    state = AgentState(task=_repair_mojibake(task), source_repo=repo, workdir=repo)
    result = inspect_project(repo)
    if not result.ok:
        raise SystemExit("项目扫描失败：" + (result.error or "未知错误"))
    state.repo_tree = result.data.get("repo_tree", "")
    state.repo_map = result.data.get("repo_map", {})
    packet = ContextManager().build_for_planner(state)
    prompt = (
        "请根据下面的 Context Packet 制定计划。\n"
        "必须输出 JSON：goal, steps, target_files, verification_command, test_policy, acceptance_criteria。\n\n"
        + packet
    )

    print("prompt_chars=" + str(len(prompt)))
    try:
        content = client.chat(PLANNER_SYSTEM_PROMPT, prompt)
    except LLMError as exc:
        raise SystemExit("任务级模型调用失败：" + str(exc)) from exc

    print("模型返回预览：")
    print(content[:1200])


def _repair_mojibake(text: str) -> str:
    """修复少数 Windows 终端里 UTF-8 中文被当作 GBK 读取的问题。"""
    markers = ["璇", "鎴", "涓", "鍔", "鐨", "鏄"]
    if not any(marker in text for marker in markers):
        return text
    try:
        repaired = text.encode("gbk").decode("utf-8")
    except Exception:
        return text
    return repaired


if __name__ == "__main__":
    main()
