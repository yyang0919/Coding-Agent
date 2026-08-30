from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import sys
from pathlib import Path

from minimascoder.llm import LLMClient, LLMError
from minimascoder.orchestrator import Orchestrator


def main() -> None:
    parser = argparse.ArgumentParser(prog="minimascoder", description="MiniMAS Coder 轻量级编程智能体")
    sub = parser.add_subparsers(dest="command")

    run_parser = sub.add_parser("run", help="运行一个 coding agent 任务")
    run_parser.add_argument("task", help="用户任务")
    run_parser.add_argument("--repo", default="examples/todo_app", help="目标项目目录")
    run_parser.add_argument("--max-steps", type=int, default=20)
    run_parser.add_argument("--max-retries", type=int, default=3)

    apply_parser = sub.add_parser("apply-run", help="把某次 run 的 workdir 文件复制回原项目")
    apply_parser.add_argument("run_dir", help="runs/run_xxx 目录")
    apply_parser.add_argument("--yes", action="store_true", help="确认应用修改")

    sub.add_parser("doctor", help="检查基本环境")
    sub.add_parser("llm-smoke", help="只测试模型接口是否能返回内容，不发送仓库代码")

    web_parser = sub.add_parser("web", help="启动本地网页控制台")
    web_parser.add_argument("--host", default="127.0.0.1")
    web_parser.add_argument("--port", type=int, default=8765)
    web_parser.add_argument("--open", action="store_true", help="启动后自动打开浏览器")

    args = parser.parse_args()
    if args.command == "run":
        run_task(args.task, args.repo, args.max_steps, args.max_retries)
    elif args.command == "apply-run":
        apply_run(args.run_dir, args.yes)
    elif args.command == "doctor":
        doctor()
    elif args.command == "llm-smoke":
        llm_smoke()
    elif args.command == "web":
        from minimascoder.web_server import serve

        serve(host=args.host, port=args.port, open_browser=args.open)
    else:
        parser.print_help()


def run_task(task: str, repo: str, max_steps: int, max_retries: int) -> None:
    task = _repair_mojibake(task)
    agent = Orchestrator(max_steps=max_steps, max_retries=max_retries)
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
