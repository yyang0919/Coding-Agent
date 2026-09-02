from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
import shutil

from minimascoder.core.checkpoint import save_run_checkpoint
from minimascoder.agents.engineer import EngineerAgent
from minimascoder.agents.judge import JudgeAgent
from minimascoder.agents.planner import PlannerAgent
from minimascoder.core.context import ContextManager
from minimascoder.core.llm import LLMClient
from minimascoder.core.memory import load_lessons
from minimascoder.core.protocol import Action, ProtocolError
from minimascoder.runtime.logger import RunLogger
from minimascoder.runtime.reporter import Reporter
from minimascoder.runtime.sandbox import create_sandbox, make_run_dir
from minimascoder.core.state import AgentState, Plan, ToolResult, Verification
from minimascoder.tools.registry import WRITE_TOOLS, ToolRegistry
from minimascoder.tools.repo_tools import inspect_project
from minimascoder.tools.shell_tools import run_command
from minimascoder.core.verifier import Verifier


class Orchestrator:
    """主控循环：把模型动作变成安全、可验证的本地执行。"""

    def __init__(
        self,
        max_steps: int = 20,
        max_retries: int = 3,
        allow_medium_commands: bool = False,
        allow_high_risk_commands: bool = False,
    ):
        self.max_steps = max_steps
        self.max_retries = max_retries
        self.allow_medium_commands = allow_medium_commands
        self.allow_high_risk_commands = allow_high_risk_commands
        self.llm = LLMClient()
        self.context = ContextManager()
        self.planner = PlannerAgent(self.llm)
        self.engineer = EngineerAgent(self.llm)
        self.judge = JudgeAgent(self.llm)
        self.verifier = Verifier()
        self.reporter = Reporter()

    def run(
        self,
        task: str,
        repo: str,
        run_dir: str | Path | None = None,
        workdir: str | Path | None = None,
        copy_repo: bool = True,
    ) -> AgentState:
        """运行一次 agent 任务。

        单次 run：不传 run_dir/workdir，系统会新建 run 并复制项目。
        多轮 session：传入已有 workdir，并设置 copy_repo=False，继续在会话沙箱中工作。
        """
        if run_dir is None:
            run_path = make_run_dir()
        else:
            run_path = Path(run_dir)
            run_path.mkdir(parents=True, exist_ok=True)

        if workdir is None or copy_repo:
            work_path = create_sandbox(repo, run_path)
        else:
            work_path = Path(workdir).resolve()
            if not work_path.exists() or not work_path.is_dir():
                raise FileNotFoundError(f"workdir 不存在：{work_path}")

        run_dir = run_path
        workdir = work_path
        state = AgentState(task=task, source_repo=repo, run_dir=str(run_dir), workdir=str(workdir))
        state.max_steps = self.max_steps
        state.max_retries = self.max_retries
        state.lessons_memory = load_lessons()

        logger = RunLogger(run_dir)
        logger.write_text("task.txt", task)
        logger.write_json("repo_info.json", {"source_repo": repo, "workdir": str(workdir)})
        logger.event("start", "创建 sandbox", source_repo=repo, workdir=str(workdir))
        state.add_event("start", "创建 sandbox", {"workdir": str(workdir)})

        self._inspect(state, logger)
        self._save_checkpoint(state, "inspect", "inspect")
        self._plan(state, logger)
        self._save_checkpoint(state, "plan", "planning")
        if state.latest_error.startswith("LLMError") and state.plan.goal == state.task:
            state.finished = True
            state.success = False
            state.add_event("stop", "Planner 调用模型失败，停止本轮任务，避免继续产生误导性动作")
            logger.event("stop", "Planner 调用模型失败，停止本轮任务")

        tools = ToolRegistry(state.workdir)
        while not state.finished and state.step_count < state.max_steps:
            state.update_working_memory("engineer")
            logger.write_json("working_memory.json", asdict(state.working_memory))

            try:
                packet = self.context.build_for_engineer(
                    state,
                    tools.catalog(stage=state.working_memory.current_phase, task=state.task, limit=8),
                )
                logger.write_text("latest_context_packet.json", packet)
                action = self.engineer.next_action(packet)
            except ProtocolError as exc:
                self._record_error(state, logger, "parse_error", str(exc))
                continue
            except Exception as exc:
                self._record_error(state, logger, "llm_error", f"{type(exc).__name__}: {exc}")
                state.finished = True
                break

            self._handle_action(state, logger, tools, action)
            self._save_checkpoint(state, f"action:{action.type}", "engineer")

        if not state.finished:
            state.finished = True
            state.success = False
            state.latest_error = "达到最大步骤数，任务停止"
            state.add_event("stop", state.latest_error)
            logger.event("stop", state.latest_error)

        self._save_checkpoint(state, "run_end", state.working_memory.current_phase or "done")
        self.reporter.write_outputs(state)
        logger.write_json("state.json", state.to_dict())
        return state

    def _inspect(self, state: AgentState, logger: RunLogger) -> None:
        result = inspect_project(state.workdir)
        if result.ok:
            state.repo_tree = result.data.get("repo_tree", "")
            state.repo_map = result.data.get("repo_map", {})
            logger.write_text("repo_tree.txt", state.repo_tree)
            logger.write_json("repo_map.json", state.repo_map)
            state.add_event("inspect", "项目扫描完成")
            logger.event("inspect", "项目扫描完成")
        else:
            self._record_error(state, logger, "inspect_error", result.error or "项目扫描失败")

    def _plan(self, state: AgentState, logger: RunLogger) -> None:
        state.update_working_memory("planning")
        try:
            packet = self.context.build_for_planner(state)
            logger.write_text("planner_context_packet.json", packet)
            plan = self.planner.plan(state, packet)
        except Exception as exc:
            # Planner 失败时使用保守计划，让系统仍然有机会运行。
            plan = Plan(
                goal=state.task,
                steps=["查看项目结构", "读取相关文件", "修改代码", "运行验证命令"],
                target_files=[],
                verification_command="python -m pytest -q",
                test_policy=_guess_test_policy(state.task),
                acceptance_criteria=["完成用户任务", "验证命令通过"],
            )
            self._record_error(state, logger, "planner_error", f"{type(exc).__name__}: {exc}")

        state.plan = plan
        state.target_files = list(plan.target_files)
        state.acceptance_criteria = list(plan.acceptance_criteria)
        state.test_policy = plan.test_policy or _guess_test_policy(state.task)
        if _guess_test_policy(state.task) == "allow_add_tests":
            state.test_policy = "allow_add_tests"

        logger.write_json("plan.json", asdict(state.plan))
        state.add_event("plan", "计划生成完成", asdict(state.plan))
        logger.event("plan", "计划生成完成", plan=asdict(state.plan))

    def _handle_action(self, state: AgentState, logger: RunLogger, tools: ToolRegistry, action: Action) -> None:
        logger.event("action", "Engineer 输出动作", action=asdict(action))
        state.add_event("action", "Engineer 输出动作", asdict(action))

        if action.type == "tool_call":
            self._run_tool(state, logger, tools, action.tool, action.args)
            return

        if action.type == "tool_calls":
            self._run_tool_batch(state, logger, tools, action.calls)
            return

        if action.type == "run_command":
            self._run_command_and_verify(state, logger, action.command, action.stdin)
            return

        if action.type == "replan_request":
            self._maybe_replan(state, logger, action.reason)
            return

        if action.type == "final":
            self._handle_final(state, logger, action.message)
            return

    def _run_tool(self, state: AgentState, logger: RunLogger, tools: ToolRegistry, name: str, args: dict) -> ToolResult:
        if name in WRITE_TOOLS and not self._write_allowed(state, name, args):
            result = ToolResult(False, name, error="写操作被策略拒绝")
        else:
            result = tools.execute(name, args)

        self._record_tool_result(state, logger, name, args, result)
        return result

    def _run_tool_batch(self, state: AgentState, logger: RunLogger, tools: ToolRegistry, calls: list[dict]) -> None:
        for call in calls:
            name = str(call.get("tool", ""))
            args = call.get("args", {})
            if not tools.is_read_only(name):
                result = ToolResult(False, name, error="批量 tool_calls 只允许只读工具")
                self._record_tool_result(state, logger, name, args if isinstance(args, dict) else {}, result)
                continue
            if not isinstance(args, dict):
                args = {}
            self._run_tool(state, logger, tools, name, args)

    def _record_tool_result(self, state: AgentState, logger: RunLogger, name: str, args: dict, result: ToolResult) -> None:
        record = asdict(result)
        record["args"] = args
        state.tool_results.append(record)
        logger.append_jsonl("tool_calls.jsonl", record)

        if result.ok:
            state.add_event("tool", f"{name} 成功", record)
        else:
            state.latest_error = result.error or f"{name} 失败"
            state.add_event("tool_error", f"{name} 失败", record)

        if name == "read_file_window" and result.ok:
            path = str(args.get("path", ""))
            start = int(args.get("start", 1) or 1)
            end = int(args.get("end", 120) or 120)
            state.record_read_window(
                path=path,
                start=start,
                end=end,
                content=result.output,
                file_hash=str(result.data.get("file_hash", "")),
            )
            if path in state.dirty_files:
                state.dirty_files.remove(path)

        changed = result.data.get("changed_file")
        if result.ok and changed:
            state.mark_changed(str(changed))

    def _run_command_and_verify(self, state: AgentState, logger: RunLogger, command: str, stdin: str = "") -> None:
        result = run_command(
            state.workdir,
            command,
            stdin=stdin,
            allow_medium=self.allow_medium_commands,
            allow_high=self.allow_high_risk_commands,
        )
        state.command_results.append(result)
        logger.append_jsonl("command_results.jsonl", asdict(result))
        state.add_event("command", "命令执行完成", asdict(result))
        logger.event("command", "命令执行完成", command=command, returncode=result.returncode, ok=result.ok)

        if _missing_cpp_compiler(command, result.error):
            message = "本机没有找到 g++ 或 clang++，C/C++ 代码已生成但无法在当前环境完成编译验证"
            state.verification = Verification(
                passed=False,
                status="environment_missing",
                should_retry=False,
                reasons=[message],
            )
            state.latest_error = message
            state.finished = True
            state.success = False
            state.add_event("environment_missing", message)
            logger.write_json("verification.json", asdict(state.verification))
            logger.event("environment_missing", message)
            return

        state.verification = self.verifier.verify(state)
        logger.write_json("verification.json", asdict(state.verification))
        state.update_working_memory("verify")
        self._save_checkpoint(state, "verification", "verify")

        if state.verification.passed:
            state.success = True
            state.finished = True
            state.add_event("verified", "Verifier 判断任务完成", asdict(state.verification))
            logger.event("verified", "Verifier 判断任务完成")
            self._save_checkpoint(state, "verified", "verify")
        else:
            self._judge_failed_verification(state, logger)
            logger.write_json("verification.json", asdict(state.verification))
            state.retry_count += 1
            state.latest_error = "; ".join(state.verification.reasons)
            if state.verification.judge_reason:
                state.latest_error += "; Judge 判断：" + state.verification.judge_reason
            if state.verification.suggested_next_action:
                state.latest_error += "; 建议：" + state.verification.suggested_next_action
            state.working_memory.facts.append("Verifier 失败原因：" + state.latest_error)
            state.add_event("verify_failed", "Verifier 判断需要返工", asdict(state.verification))
            logger.event("verify_failed", "Verifier 判断需要返工", reasons=state.verification.reasons)
            if not state.verification.should_retry:
                state.finished = True
                state.success = False
                logger.event("stop", "Judge 判断不适合继续自动返工")
                self._save_checkpoint(state, "verification_stop", "verify")
                return
            if state.retry_count >= state.max_retries:
                state.finished = True
                state.success = False
                logger.event("stop", "达到最大重试次数")
                self._save_checkpoint(state, "max_retries", "verify")

    def _handle_final(self, state: AgentState, logger: RunLogger, message: str) -> None:
        state.add_event("final_request", message)
        logger.event("final_request", message)
        state.verification = self.verifier.verify(state)
        if state.verification.passed:
            state.success = True
            state.finished = True
            self._save_checkpoint(state, "final_passed", "verify")
        else:
            self._judge_failed_verification(state, logger)
            logger.write_json("verification.json", asdict(state.verification))
            if state.verification.should_retry:
                # 如果模型想结束但还没验证，就强制跑计划里的验证命令。
                command = state.plan.verification_command or "python -m pytest -q"
                self._run_command_and_verify(state, logger, command)
            self._save_checkpoint(state, "final_failed", "verify")

    def _judge_failed_verification(self, state: AgentState, logger: RunLogger) -> None:
        """硬规则失败后，让 LLM Judge 判断失败类型和下一步建议。"""
        if state.verification.passed:
            return
        try:
            context = self.context.build_for_judge(state)
            logger.write_json("judge_context.json", context)
            decision = self.judge.judge(context)
        except Exception as exc:
            state.verification.judge_status = "judge_error"
            state.verification.judge_reason = f"{type(exc).__name__}: {exc}"
            return

        state.verification.judge_status = decision.status
        state.verification.judge_reason = decision.reason
        state.verification.suggested_next_action = decision.suggested_next_action
        logger.write_json("judge.json", asdict(decision))
        state.add_event("judge", "JudgeAgent 完成失败原因判断", asdict(decision))
        logger.event("judge", "JudgeAgent 完成失败原因判断", decision=asdict(decision))

        # LLM 不能单独把失败判成成功，但可以调整失败类型，让下一轮返工更精准。
        if decision.status in {"test_bug", "code_bug", "insufficient_evidence"}:
            state.verification.status = decision.status
            state.verification.should_retry = True
            state.verification.reasons.append("Judge 判断：" + decision.reason)
            if decision.suggested_next_action:
                state.verification.reasons.append("Judge 建议：" + decision.suggested_next_action)
        elif decision.status == "environment_missing":
            state.verification.status = "environment_missing"
            state.verification.should_retry = False
            state.verification.reasons.append("Judge 判断：" + decision.reason)
        elif decision.status == "passed_by_evidence":
            state.verification.status = "insufficient_evidence"
            state.verification.should_retry = True
            state.verification.reasons.append("Judge 认为可能已满足要求，但硬证据未完全通过：" + decision.reason)

    def _maybe_replan(self, state: AgentState, logger: RunLogger, reason: str) -> None:
        if state.replan_count >= 1:
            self._record_error(state, logger, "replan_denied", "已达到最大重规划次数")
            return
        state.replan_count += 1
        state.add_event("replan", reason)
        logger.event("replan", reason)
        self._inspect(state, logger)
        self._plan(state, logger)

    def _write_allowed(self, state: AgentState, tool_name: str, args: dict) -> bool:
        path = str(args.get("path", ""))
        if _looks_like_test_file(path) and state.test_policy == "protect_tests":
            return False
        if tool_name == "write_file" and path in state.changed_files:
            return False
        return True

    def _record_error(self, state: AgentState, logger: RunLogger, error_type: str, message: str) -> None:
        state.latest_error = message
        state.working_memory.latest_error = message
        state.working_memory.facts.append(message)
        state.add_event(error_type, message)
        logger.event(error_type, message)

    def _save_checkpoint(self, state: AgentState, reason: str, stage: str) -> None:
        if not state.run_dir:
            return
        try:
            save_run_checkpoint(state, reason=reason, stage=stage)
        except Exception:
            return


def _guess_test_policy(task: str) -> str:
    lower = task.lower()
    if "补充测试" in task or "新增测试" in task or "添加测试" in task:
        return "allow_add_tests"
    if "补充 pytest" in lower or "新增 pytest" in lower or "添加 pytest" in lower:
        return "allow_add_tests"
    if "add test" in lower or "add tests" in lower or "new test" in lower:
        return "allow_add_tests"
    return "protect_tests"


def _looks_like_test_file(path: str) -> bool:
    lower = path.replace("\\", "/").lower()
    return "/tests/" in lower or lower.startswith("tests/") or lower.startswith("test_") or lower.endswith("_test.py")


def _missing_cpp_compiler(command: str, error: str | None) -> bool:
    if not error or "FileNotFoundError" not in error:
        return False
    first = command.strip().split(maxsplit=1)[0].lower() if command.strip() else ""
    if first not in {"g++", "clang++", "gcc", "clang"}:
        return False
    return not (shutil.which("g++") or shutil.which("clang++"))
