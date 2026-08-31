from __future__ import annotations

import json
import re
import shutil
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from minimascoder.agents.answerer import AnswerAgent
from minimascoder.agents.intent import IntentAgent, IntentDecision, fallback_intent
from minimascoder.llm import LLMClient
from minimascoder.orchestrator import Orchestrator
from minimascoder.runtime.logger import RunLogger, now_text
from minimascoder.runtime.sandbox import _ignore_names, create_sandbox, make_diff
from minimascoder.state import AgentState, CommandResult, Plan
from minimascoder.tools.repo_tools import inspect_project
from minimascoder.tools.shell_tools import run_command
from minimascoder.verifier import Verifier


APPLY_SKIP_SUFFIXES = {".exe", ".out", ".o", ".obj", ".pyc", ".pyo", ".log"}
ANSWER_FILE_LIMIT = 12_000
ANSWER_REPORT_LIMIT = 4_000
ANSWER_DIFF_LIMIT = 8_000
ANSWER_MAX_FILES = 6
TEXT_FILE_SUFFIXES = {
    ".py",
    ".cpp",
    ".c",
    ".h",
    ".hpp",
    ".java",
    ".js",
    ".ts",
    ".html",
    ".css",
    ".md",
    ".txt",
    ".json",
    ".toml",
    ".yaml",
    ".yml",
}


@dataclass
class SessionMeta:
    """一个历史会话的基础信息。"""

    session_id: str
    title: str
    source_repo: str
    workdir: str
    created_at: str
    updated_at: str
    turn_count: int = 0
    status: str = "active"
    has_unapplied_changes: bool = False
    last_verification_status: str = "not_verified"
    last_verification_command: str = "python -m pytest -q"
    changed_files: list[str] = field(default_factory=list)
    summary: str = ""


@dataclass
class SessionReply:
    """处理一轮用户消息后的返回结果。"""

    ok: bool
    message: str
    session_dir: str
    turn_dir: str = ""
    intent: str = ""
    success: bool | None = None
    verification_status: str = "not_verified"
    error: str = ""


class SessionManager:
    """管理多轮会话：历史、沙箱、对话、turn 和累计 diff。"""

    def __init__(
        self,
        sessions_root: str | Path = "sessions",
        max_steps: int = 20,
        max_retries: int = 3,
        allow_medium_commands: bool = False,
        allow_high_risk_commands: bool = False,
    ):
        self.sessions_root = Path(sessions_root).resolve()
        self.sessions_root.mkdir(parents=True, exist_ok=True)
        self.max_steps = max_steps
        self.max_retries = max_retries
        self.allow_medium_commands = allow_medium_commands
        self.allow_high_risk_commands = allow_high_risk_commands
        self.llm = LLMClient()
        self.intent_agent = IntentAgent(self.llm)
        self.answer_agent = AnswerAgent(self.llm)
        self.verifier = Verifier()

    def create_session(self, repo: str, first_message: str = "") -> Path:
        """为一个项目创建独立会话沙箱。"""
        source = Path(repo).resolve()
        if not source.exists() or not source.is_dir():
            raise FileNotFoundError(f"项目目录不存在：{source}")

        session_dir = self._new_session_dir()
        workdir = create_sandbox(source, session_dir)
        title = _make_title(first_message, source.name)
        created_at = now_text()

        meta = SessionMeta(
            session_id=session_dir.name,
            title=title,
            source_repo=str(source),
            workdir=str(workdir),
            created_at=created_at,
            updated_at=created_at,
            summary="新建会话，尚未执行任务。",
        )
        self._write_meta(session_dir, meta)
        self._write_session_diff(session_dir, meta)
        return session_dir

    def list_sessions(self) -> list[dict[str, Any]]:
        """列出历史会话，供 CLI 和网页端展示。"""
        items = []
        for path in sorted(self.sessions_root.glob("session_*"), reverse=True):
            if not path.is_dir():
                continue
            meta = self._read_meta(path)
            if not meta:
                continue
            item = asdict(meta)
            item["session_dir"] = _display_path(path)
            items.append(item)
        return items

    def get_detail(self, session_dir: str | Path) -> dict[str, Any]:
        """读取一个会话的完整展示信息。"""
        path = self.resolve_session_dir(session_dir)
        meta = self._require_meta(path)
        turns = self._read_turns(path)
        conversation = self._conversation_with_turn_reports(path, turns)
        return {
            "meta": asdict(meta),
            "session_dir": _display_path(path),
            "conversation": conversation,
            "turns": turns,
            "diff": _read_text(path / "session_diff.patch"),
            "files": self._list_workdir_files(Path(meta.workdir)),
        }

    def handle_message(self, session_dir: str | Path, user_input: str) -> SessionReply:
        """处理一轮用户消息。根据 IntentAgent 的判断分发到不同逻辑。"""
        path = self.resolve_session_dir(session_dir)
        meta = self._require_meta(path)
        text = user_input.strip()
        if not text:
            return SessionReply(False, "用户输入为空", _display_path(path), error="empty_input")

        turn_number = meta.turn_count + 1
        turn_dir = self._create_turn_dir(path, turn_number)
        logger = RunLogger(turn_dir)
        logger.write_text("input.txt", text)
        self._append_conversation(path, turn_number, "user", text)

        # 显式斜杠命令和非常明确的状态查询属于本地控制指令，
        # 不需要为了它们调用 LLM。自然语言复杂意图仍交给 IntentAgent。
        decision = self._local_control_intent(text)
        if not decision:
            decision = self._classify_intent(path, meta, text)
        logger.write_json("intent.json", asdict(decision))

        try:
            if decision.intent == "coding_task":
                reply = self._handle_coding_task(path, turn_dir, meta, decision)
            elif decision.intent == "question":
                reply = self._handle_question(path, turn_dir, meta, decision)
            elif decision.intent == "verification":
                reply = self._handle_verification(path, turn_dir, meta, decision)
            elif decision.intent == "status_request":
                reply = self._handle_status(path, turn_dir, meta, decision)
            elif decision.intent == "apply_request":
                reply = SessionReply(
                    ok=True,
                    message="这是写回原项目的操作，请使用 /apply、apply-session 命令或网页端“应用会话修改”按钮确认。",
                    session_dir=_display_path(path),
                    turn_dir=_display_path(turn_dir),
                    intent=decision.intent,
                )
            elif decision.intent == "exit":
                meta.status = "closed"
                reply = SessionReply(
                    ok=True,
                    message="会话已标记为 closed。后续仍可通过 --session 恢复。",
                    session_dir=_display_path(path),
                    turn_dir=_display_path(turn_dir),
                    intent=decision.intent,
                )
            else:
                reply = SessionReply(False, "未知意图：" + decision.intent, _display_path(path), _display_path(turn_dir))
        except Exception as exc:
            message = f"本轮处理异常：{type(exc).__name__}: {exc}"
            (turn_dir / "final_report.md").write_text(message + "\n", encoding="utf-8")
            logger.event("session_error", message)
            reply = SessionReply(
                ok=False,
                message=message,
                session_dir=_display_path(path),
                turn_dir=_display_path(turn_dir),
                intent=decision.intent,
                error=message,
            )

        self._append_conversation(path, turn_number, "agent", reply.message, intent=decision.intent)
        meta = self._refresh_meta(path, meta, reply)
        self._write_meta(path, meta)
        return reply

    def apply_session(self, session_dir: str | Path) -> Path:
        """把会话 workdir 中的结果复制回原项目。调用方必须让用户先确认。"""
        path = self.resolve_session_dir(session_dir)
        meta = self._require_meta(path)
        source = Path(meta.source_repo).resolve()
        workdir = Path(meta.workdir).resolve()

        if not source.exists() or not source.is_dir():
            raise FileNotFoundError("原项目目录不存在：" + str(source))
        if not workdir.exists() or not workdir.is_dir():
            raise FileNotFoundError("会话 workdir 不存在：" + str(workdir))

        for item in workdir.rglob("*"):
            if item.is_dir() or item.suffix.lower() in APPLY_SKIP_SUFFIXES:
                continue
            rel = item.relative_to(workdir)
            target = source / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)

        meta.status = "applied"
        meta.turn_count = max(meta.turn_count, self._count_turns(path))
        meta.has_unapplied_changes = False
        meta.updated_at = now_text()
        self._write_session_diff(path, meta)
        self._write_meta(path, meta)
        return source

    def resolve_session_dir(self, value: str | Path) -> Path:
        """把用户传入的 session 路径限制在 sessions_root 里。"""
        raw = str(value).strip()
        if not raw:
            raise ValueError("session 目录不能为空")

        candidate = Path(raw)
        if candidate.is_absolute():
            path = candidate.resolve()
        elif raw.replace("\\", "/").startswith("sessions/"):
            path = (Path.cwd() / raw).resolve()
        else:
            path = (self.sessions_root / raw).resolve()

        if not _is_inside(path, self.sessions_root):
            raise ValueError("禁止访问 sessions 目录之外的会话：" + raw)
        if not path.exists() or not path.is_dir():
            raise FileNotFoundError("session 不存在：" + str(path))
        return path

    def _classify_intent(self, session_dir: Path, meta: SessionMeta, user_input: str) -> IntentDecision:
        context = {
            "current_user_input": user_input,
            "session_summary": meta.summary,
            "recent_turns": self._recent_conversation(session_dir, limit=8),
            "changed_files": meta.changed_files,
            "verification_status": meta.last_verification_status,
            "has_unapplied_changes": meta.has_unapplied_changes,
        }
        try:
            return self.intent_agent.classify(context)
        except Exception as exc:
            decision = fallback_intent(user_input)
            decision.reason += "；IntentAgent 调用失败：" + str(exc)
            return decision

    def _local_control_intent(self, user_input: str) -> IntentDecision | None:
        """处理明确的本地控制命令，避免无意义消耗模型调用。"""
        text = user_input.strip()
        lower = text.lower()

        if lower in {"/status", "status"} or text in {"查看状态", "查看当前会话状态", "当前会话状态"}:
            return IntentDecision("status_request", 1.0, "查看当前会话状态", "本地控制命令，不需要调用 LLM")

        if lower in {"/test", "/verify"}:
            return IntentDecision("verification", 1.0, "运行当前会话的验证命令", "本地控制命令，不需要调用 LLM")

        if lower in {"/apply", "apply"}:
            return IntentDecision("apply_request", 1.0, text, "本地控制命令，不需要调用 LLM")

        if lower in {"/exit", "exit", "quit"} or text in {"退出", "结束会话"}:
            return IntentDecision("exit", 1.0, text, "本地控制命令，不需要调用 LLM")

        return None

    def _handle_coding_task(
        self,
        session_dir: Path,
        turn_dir: Path,
        meta: SessionMeta,
        decision: IntentDecision,
    ) -> SessionReply:
        before_dir = turn_dir / "_before_workdir"
        shutil.copytree(meta.workdir, before_dir, ignore=_ignore_names)

        task = self._build_turn_task(session_dir, meta, decision.normalized_task)
        agent = Orchestrator(
            max_steps=self.max_steps,
            max_retries=self.max_retries,
            allow_medium_commands=self.allow_medium_commands,
            allow_high_risk_commands=self.allow_high_risk_commands,
        )
        state = agent.run(
            task,
            meta.source_repo,
            run_dir=str(turn_dir),
            workdir=meta.workdir,
            copy_repo=False,
        )

        turn_diff = make_diff(before_dir, meta.workdir)
        (turn_dir / "turn_diff.patch").write_text(turn_diff or "# No changes\n", encoding="utf-8")
        shutil.rmtree(before_dir, ignore_errors=True)

        self._write_session_diff(session_dir, meta)
        message = _coding_message(state)
        return SessionReply(
            ok=True,
            message=message,
            session_dir=_display_path(session_dir),
            turn_dir=_display_path(turn_dir),
            intent=decision.intent,
            success=state.success,
            verification_status=state.verification.status,
        )

    def _handle_question(
        self,
        session_dir: Path,
        turn_dir: Path,
        meta: SessionMeta,
        decision: IntentDecision,
    ) -> SessionReply:
        context = self._answer_context(session_dir, meta, decision.normalized_task)
        try:
            answer = self.answer_agent.answer(context)
        except Exception as exc:
            answer = self._status_text(meta, turn_offset=1) + "\n\nAnswerAgent 调用失败，以上是本地会话状态摘要。错误：" + str(exc)
        (turn_dir / "final_report.md").write_text(answer + "\n", encoding="utf-8")
        return SessionReply(True, answer, _display_path(session_dir), _display_path(turn_dir), decision.intent)

    def _handle_status(
        self,
        session_dir: Path,
        turn_dir: Path,
        meta: SessionMeta,
        decision: IntentDecision,
    ) -> SessionReply:
        text = self._status_text(meta, turn_offset=1)
        (turn_dir / "final_report.md").write_text(text + "\n", encoding="utf-8")
        return SessionReply(True, text, _display_path(session_dir), _display_path(turn_dir), decision.intent)

    def _handle_verification(
        self,
        session_dir: Path,
        turn_dir: Path,
        meta: SessionMeta,
        decision: IntentDecision,
    ) -> SessionReply:
        command = meta.last_verification_command or "python -m pytest -q"
        result = run_command(
            meta.workdir,
            command,
            allow_medium=self.allow_medium_commands,
            allow_high=self.allow_high_risk_commands,
        )
        logger = RunLogger(turn_dir)
        logger.append_jsonl("command_results.jsonl", asdict(result))

        state = AgentState(
            task=decision.normalized_task,
            source_repo=meta.source_repo,
            run_dir=str(turn_dir),
            workdir=meta.workdir,
        )
        state.changed_files = list(meta.changed_files)
        state.plan = Plan(verification_command=command)
        state.command_results = [result]
        state.verification = self.verifier.verify(state)

        report = _verification_report(command, result, state.verification.status, state.verification.reasons)
        (turn_dir / "final_report.md").write_text(report, encoding="utf-8")
        logger.write_json("verification.json", asdict(state.verification))

        return SessionReply(
            ok=True,
            message=report.strip(),
            session_dir=_display_path(session_dir),
            turn_dir=_display_path(turn_dir),
            intent=decision.intent,
            success=state.verification.passed,
            verification_status=state.verification.status,
        )

    def _refresh_meta(self, session_dir: Path, meta: SessionMeta, reply: SessionReply) -> SessionMeta:
        meta.turn_count = max(meta.turn_count + 1, self._count_turns(session_dir))
        meta.updated_at = now_text()
        if reply.verification_status:
            meta.last_verification_status = reply.verification_status

        diff_text = self._write_session_diff(session_dir, meta)
        meta.has_unapplied_changes = bool(diff_text.strip())
        meta.changed_files = _changed_files_from_diff(diff_text)

        if reply.intent == "coding_task":
            meta.summary = _limit_line(reply.message, 220)
        elif not meta.summary or meta.summary.startswith("新建会话"):
            meta.summary = _limit_line(reply.message, 220)
        return meta

    def _write_session_diff(self, session_dir: Path, meta: SessionMeta) -> str:
        diff_text = make_diff(meta.source_repo, meta.workdir)
        (session_dir / "session_diff.patch").write_text(diff_text or "# No changes\n", encoding="utf-8")
        return diff_text

    def _build_turn_task(self, session_dir: Path, meta: SessionMeta, task: str) -> str:
        """把会话摘要拼进任务，帮助 Planner/Engineer 理解“继续、它、刚才”。"""
        recent = self._recent_conversation(session_dir, limit=6)
        context = {
            "本轮明确任务": task,
            "会话摘要": meta.summary,
            "最近对话": recent,
            "已修改文件": meta.changed_files,
            "最近验证状态": meta.last_verification_status,
        }
        return "这是一个多轮 coding agent 会话中的新一轮任务。\n" + json.dumps(context, ensure_ascii=False, indent=2)

    def _answer_context(self, session_dir: Path, meta: SessionMeta, question: str) -> dict[str, Any]:
        """构造 AnswerAgent 的上下文包。

        普通聊天历史只能说明“用户说过什么”，但解释代码时还需要真实代码、
        最近 diff 和运行报告。所以这里会主动从当前会话沙箱里取证据。
        """
        repo = inspect_project(meta.workdir)
        turns = self._read_turns(session_dir)
        conversation = self._conversation_with_turn_reports(session_dir, turns)
        workdir = Path(meta.workdir)
        relevant_paths = self._select_relevant_files(workdir, question, meta.changed_files, turns)
        return {
            "question": question,
            "session": {
                "summary": meta.summary,
                "changed_files": meta.changed_files,
                "verification_status": meta.last_verification_status,
                "has_unapplied_changes": meta.has_unapplied_changes,
            },
            "recent_conversation": conversation[-12:],
            "latest_turn_evidence": self._latest_turn_evidence(turns, limit=3),
            "session_diff": _clip_text(_read_text(session_dir / "session_diff.patch"), ANSWER_DIFF_LIMIT),
            "relevant_files": self._read_relevant_files(workdir, relevant_paths),
            "repo_summary": repo.output if repo.ok else repo.error,
        }

    def _select_relevant_files(
        self,
        workdir: Path,
        question: str,
        changed_files: list[str],
        turns: list[dict[str, Any]],
    ) -> list[str]:
        """为解释类回答选择最相关的文件。

        选择顺序很朴素：用户点名的文件最优先，其次是本会话修改过的文件，
        再其次是最近 diff 里出现的文件。如果都没有，就选常见入口文件。
        """
        files = self._list_workdir_files(workdir)
        selected: list[str] = []

        def add(path: str) -> None:
            clean = path.replace("\\", "/").strip()
            if clean and clean in files and clean not in selected and _is_answer_text_file(clean):
                selected.append(clean)

        # 1. 用户问题里直接提到的文件名或路径。
        lower_question = question.lower()
        for path in files:
            name = Path(path).name.lower()
            if path.lower() in lower_question or name in lower_question:
                add(path)

        # 2. 用户问题里如果提到函数名/变量名，就找包含这些名字的文件。
        tokens = _question_code_tokens(question)
        for path in files:
            if not tokens or len(selected) >= ANSWER_MAX_FILES:
                break
            if path in selected or not _is_answer_text_file(path):
                continue
            file_path = workdir / path
            if not file_path.exists() or file_path.stat().st_size > 80_000:
                continue
            content = _read_text(file_path).lower()
            if any(token.lower() in content for token in tokens):
                add(path)

        # 3. 本会话累计修改过的文件。
        for path in changed_files:
            add(path)

        # 4. 最近几轮 diff 中出现的文件。
        for turn in turns[:3]:
            for path in _paths_from_diff(str(turn.get("diff", ""))):
                add(path)

        # 5. 如果用户没有点名，且 changed_files 为空，就补几个常见入口/测试文件。
        if not selected:
            for preferred in ["main.py", "app.py", "todo.py", "test_main.py", "test_todo.py", "README.md"]:
                add(preferred)

        if not selected:
            for path in files:
                add(path)
                if len(selected) >= ANSWER_MAX_FILES:
                    break

        return selected[:ANSWER_MAX_FILES]

    def _read_relevant_files(self, workdir: Path, paths: list[str]) -> list[dict[str, Any]]:
        """读取候选文件内容，并控制单个文件长度，避免上下文过大。"""
        result = []
        root = workdir.resolve()
        for rel in paths:
            path = (root / rel).resolve()
            if not _is_inside(path, root) or not path.exists() or not path.is_file():
                continue
            if not _is_answer_text_file(rel):
                continue

            text = _read_text(path)
            result.append(
                {
                    "path": rel,
                    "size": path.stat().st_size,
                    "content": _clip_text(text, ANSWER_FILE_LIMIT),
                }
            )
        return result

    def _latest_turn_evidence(self, turns: list[dict[str, Any]], limit: int = 3) -> list[dict[str, Any]]:
        """提取最近几轮的报告、diff、命令结果，帮助回答“刚才做了什么”。"""
        evidence = []
        for turn in turns[:limit]:
            commands = []
            for command in turn.get("commands", [])[:5]:
                if not isinstance(command, dict):
                    continue
                commands.append(
                    {
                        "command": command.get("command", ""),
                        "returncode": command.get("returncode"),
                        "error": command.get("error", ""),
                        "stdout_preview": _clip_text(str(command.get("stdout", "")), 1000),
                        "stderr_preview": _clip_text(str(command.get("stderr", "")), 1000),
                    }
                )

            evidence.append(
                {
                    "turn": turn.get("turn"),
                    "intent": _turn_intent(turn),
                    "report_preview": _clip_text(str(turn.get("report", "")), ANSWER_REPORT_LIMIT),
                    "diff_preview": _clip_text(str(turn.get("diff", "")), ANSWER_DIFF_LIMIT),
                    "commands": commands,
                    "verification": turn.get("verification", {}),
                    "metrics": turn.get("metrics", {}),
                }
            )
        return evidence

    def _status_text(self, meta: SessionMeta, turn_offset: int = 0) -> str:
        changed = "\n".join("- `" + item + "`" for item in meta.changed_files) or "- 无"
        return f"""# 当前会话状态

- session: `{meta.session_id}`
- title: {meta.title}
- source_repo: `{meta.source_repo}`
- workdir: `{meta.workdir}`
- turn_count: `{meta.turn_count + turn_offset}`
- status: `{meta.status}`
- verification: `{meta.last_verification_status}`
- has_unapplied_changes: `{meta.has_unapplied_changes}`

## 修改文件

{changed}

## 摘要

{meta.summary}
"""

    def _new_session_dir(self) -> Path:
        stamp = datetime.now().strftime("session_%Y%m%d_%H%M%S")
        path = self.sessions_root / stamp
        index = 1
        while path.exists():
            index += 1
            path = self.sessions_root / f"{stamp}_{index}"
        path.mkdir(parents=True)
        return path

    def _create_turn_dir(self, session_dir: Path, turn_number: int) -> Path:
        turn_dir = session_dir / "turns" / f"turn_{turn_number:03d}"
        turn_dir.mkdir(parents=True, exist_ok=True)
        return turn_dir

    def _read_meta(self, session_dir: Path) -> SessionMeta | None:
        path = session_dir / "session.json"
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
            return SessionMeta(
                session_id=str(data.get("session_id", session_dir.name)),
                title=str(data.get("title", session_dir.name)),
                source_repo=str(data.get("source_repo", "")),
                workdir=str(data.get("workdir", session_dir / "workdir")),
                created_at=str(data.get("created_at", "")),
                updated_at=str(data.get("updated_at", "")),
                turn_count=int(data.get("turn_count", 0)),
                status=str(data.get("status", "active")),
                has_unapplied_changes=bool(data.get("has_unapplied_changes", False)),
                last_verification_status=str(data.get("last_verification_status", "not_verified")),
                last_verification_command=str(data.get("last_verification_command", "python -m pytest -q")),
                changed_files=[str(item) for item in data.get("changed_files", [])],
                summary=str(data.get("summary", "")),
            )
        except Exception:
            return None

    def _require_meta(self, session_dir: Path) -> SessionMeta:
        meta = self._read_meta(session_dir)
        if not meta:
            raise FileNotFoundError("session.json 不存在或无法读取：" + str(session_dir / "session.json"))
        return meta

    def _write_meta(self, session_dir: Path, meta: SessionMeta) -> None:
        text = json.dumps(asdict(meta), ensure_ascii=False, indent=2)
        (session_dir / "session.json").write_text(text + "\n", encoding="utf-8")

    def _append_conversation(
        self,
        session_dir: Path,
        turn: int,
        role: str,
        content: str,
        intent: str = "",
    ) -> None:
        record = {
            "time": now_text(),
            "turn": turn,
            "role": role,
            "content": content,
        }
        if intent:
            record["intent"] = intent
        path = session_dir / "conversation.jsonl"
        with path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")

    def _recent_conversation(self, session_dir: Path, limit: int = 8) -> list[dict[str, Any]]:
        return self._read_jsonl(session_dir / "conversation.jsonl")[-limit:]

    def _read_jsonl(self, path: Path) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        result = []
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                item = json.loads(line)
            except Exception:
                continue
            if isinstance(item, dict):
                result.append(item)
        return result

    def _read_turns(self, session_dir: Path) -> list[dict[str, Any]]:
        turns_root = session_dir / "turns"
        if not turns_root.exists():
            return []
        turns = []
        for turn_dir in sorted(turns_root.glob("turn_*"), reverse=True):
            if not turn_dir.is_dir():
                continue
            turns.append(
                {
                    "name": turn_dir.name,
                    "turn": _turn_number(turn_dir.name),
                    "turn_dir": _display_path(turn_dir),
                    "intent": _read_json(turn_dir / "intent.json"),
                    "report": _read_text(turn_dir / "final_report.md"),
                    "diff": _read_text(turn_dir / "turn_diff.patch"),
                    "commands": self._read_jsonl(turn_dir / "command_results.jsonl"),
                    "verification": _read_json(turn_dir / "verification.json"),
                    "metrics": _read_json(turn_dir / "metrics.json"),
                }
            )
        return turns

    def _conversation_with_turn_reports(self, session_dir: Path, turns: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """读取对话历史；旧会话缺 agent 消息时，从 turn 报告补一个展示气泡。"""
        conversation = self._read_jsonl(session_dir / "conversation.jsonl")
        agent_turns = {
            int(item.get("turn", 0))
            for item in conversation
            if item.get("role") == "agent"
        }

        for turn in sorted(turns, key=lambda item: int(item.get("turn", 0))):
            turn_number = int(turn.get("turn", 0))
            if turn_number <= 0 or turn_number in agent_turns:
                continue
            report = str(turn.get("report", "")).strip()
            if not report:
                continue
            conversation.append(
                {
                    "time": "restored",
                    "turn": turn_number,
                    "role": "agent",
                    "intent": _turn_intent(turn),
                    "content": _agent_message_from_turn(turn),
                    "restored": True,
                }
            )

        return sorted(
            conversation,
            key=lambda item: (int(item.get("turn", 0)), 0 if item.get("role") == "user" else 1),
        )

    def _count_turns(self, session_dir: Path) -> int:
        turns_root = session_dir / "turns"
        if not turns_root.exists():
            return 0
        return len([path for path in turns_root.glob("turn_*") if path.is_dir()])

    def _list_workdir_files(self, workdir: Path) -> list[str]:
        if not workdir.exists():
            return []
        files = []
        ignored = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", "node_modules"}
        for path in workdir.rglob("*"):
            if len(files) >= 300:
                break
            rel = path.relative_to(workdir)
            if any(part in ignored for part in rel.parts):
                continue
            if path.is_file():
                files.append(rel.as_posix())
        return sorted(files)


def _coding_message(state: AgentState) -> str:
    changed = ", ".join(state.changed_files) if state.changed_files else "无"
    return (
        "本轮 coding task 已结束。\n"
        f"- success: {state.success}\n"
        f"- verification: {state.verification.status}\n"
        f"- changed_files: {changed}\n"
        f"- report: {Path(state.run_dir) / 'final_report.md'}"
    )


def _verification_report(command: str, result: CommandResult, status: str, reasons: list[str]) -> str:
    reason_text = "\n".join("- " + item for item in reasons) or "- 无"
    return f"""# 验证结果

- command: `{command}`
- returncode: `{result.returncode}`
- ok: `{result.ok}`
- verification: `{status}`

## 原因

{reason_text}

## stdout

```text
{result.stdout}
```

## stderr

```text
{result.stderr or result.error or ""}
```
"""


def _turn_number(name: str) -> int:
    try:
        return int(name.rsplit("_", 1)[1])
    except Exception:
        return 0


def _turn_intent(turn: dict[str, Any]) -> str:
    intent = turn.get("intent", {})
    if isinstance(intent, dict):
        return str(intent.get("intent", "coding_task"))
    return "coding_task"


def _agent_message_from_turn(turn: dict[str, Any]) -> str:
    """把 turn 详情变成聊天气泡里适合阅读的简短回复。"""
    metrics = turn.get("metrics", {})
    verification = turn.get("verification", {})
    changed = metrics.get("changed_files", []) if isinstance(metrics, dict) else []
    command_count = metrics.get("command_count", 0) if isinstance(metrics, dict) else 0
    status = verification.get("status", "") if isinstance(verification, dict) else ""
    reasons = verification.get("reasons", []) if isinstance(verification, dict) else []

    if not status and isinstance(metrics, dict):
        status = str(metrics.get("verification_status", "not_verified"))

    lines = ["本轮任务已处理完成。"]
    if status:
        lines.append(f"- verification: {status}")
    if changed:
        lines.append("- changed_files: " + ", ".join(str(item) for item in changed))
    if command_count:
        lines.append(f"- commands: {command_count}")

    if reasons:
        lines.append("- reason: " + str(reasons[0]))
    elif turn.get("report"):
        lines.append("- report: " + _extract_report_result(str(turn.get("report", ""))))

    return "\n".join(lines)


def _extract_report_result(report: str) -> str:
    marker = "## 结果"
    if marker in report:
        rest = report.split(marker, 1)[1].strip()
        text = rest.split("##", 1)[0].strip()
        return _limit_line(text, 180)
    return _limit_line(report, 180)


def _paths_from_diff(diff_text: str) -> list[str]:
    """从 unified diff 中提取相对文件路径。"""
    paths = []
    for line in diff_text.splitlines():
        if line.startswith("+++ b/") or line.startswith("--- a/"):
            path = line[6:].strip()
            if path != "/dev/null" and path not in paths:
                paths.append(path)
    return paths


def _is_answer_text_file(path: str) -> bool:
    """判断文件是否适合放进 AnswerAgent 的上下文。"""
    name = Path(path).name
    suffix = Path(path).suffix.lower()
    if name in {"README", "Makefile", "Dockerfile"}:
        return True
    return suffix in TEXT_FILE_SUFFIXES


def _clip_text(text: str, limit: int) -> str:
    """限制上下文长度，保留开头内容并说明发生了截断。"""
    if len(text) <= limit:
        return text
    omitted = len(text) - limit
    return text[:limit] + f"\n\n...（后面还有 {omitted} 个字符，已为控制上下文长度省略）"


def _question_code_tokens(question: str) -> list[str]:
    """从问题中提取像函数名、类名、变量名这样的代码标识符。"""
    tokens = []
    for token in re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", question):
        if token.lower() in {"the", "and", "for", "with", "this", "that", "python"}:
            continue
        if token not in tokens:
            tokens.append(token)
    return tokens[:8]


def _changed_files_from_diff(diff_text: str) -> list[str]:
    files = []
    for line in diff_text.splitlines():
        if not line.startswith("+++ b/"):
            continue
        path = line.removeprefix("+++ b/")
        if path not in files:
            files.append(path)
    return files


def _make_title(first_message: str, repo_name: str) -> str:
    text = " ".join(first_message.strip().split())
    if not text:
        return repo_name + " 开发会话"
    return _limit_line(text, 30)


def _limit_line(text: str, limit: int) -> str:
    clean = " ".join(text.strip().split())
    if len(clean) <= limit:
        return clean
    return clean[:limit] + "..."


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _read_text(path: Path) -> str:
    if not path.exists() or not path.is_file():
        return ""
    if path.stat().st_size > 300_000:
        return "文件较大，已省略预览。"
    return path.read_text(encoding="utf-8", errors="replace")


def _display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return str(path.resolve())


def _is_inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False
