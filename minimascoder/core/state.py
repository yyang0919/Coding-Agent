from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Plan:
    """Planner 生成的任务计划。"""

    goal: str = ""
    steps: list[str] = field(default_factory=list)
    target_files: list[str] = field(default_factory=list)
    verification_command: str = "python -m pytest -q"
    test_policy: str = "protect_tests"
    acceptance_criteria: list[str] = field(default_factory=list)


@dataclass
class WorkingMemory:
    """当前状态快照：每轮都会给 Engineer 看。"""

    current_phase: str = "init"
    active_goal: str = ""
    active_plan_step: str = ""
    changed_files: list[str] = field(default_factory=list)
    latest_error: str = ""
    verification_status: str = "not_verified"
    retry_count: int = 0
    facts: list[str] = field(default_factory=list)


@dataclass
class Event:
    """运行事件：用于日志、回放和报告。"""

    step: int
    type: str
    message: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolResult:
    """所有工具统一返回这个结构，方便模型理解和程序记录。"""

    ok: bool
    tool: str
    output: str = ""
    error: str | None = None
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class CommandResult:
    """命令执行结果。"""

    command: str
    args: list[str] = field(default_factory=list)
    stdin: str = ""
    risk_level: str = "unknown"
    safety_reason: str = ""
    approval_required: bool = False
    returncode: int | None = None
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out and not self.error


@dataclass
class Verification:
    """Verifier 的判断结果。"""

    passed: bool = False
    status: str = "not_verified"
    should_retry: bool = True
    reasons: list[str] = field(default_factory=list)
    judge_status: str = ""
    judge_reason: str = ""
    suggested_next_action: str = ""


@dataclass
class AgentState:
    """所有角色共享的状态，也就是系统的黑板。"""

    task: str
    source_repo: str
    run_dir: str = ""
    workdir: str = ""

    repo_tree: str = ""
    repo_map: dict[str, Any] = field(default_factory=dict)

    plan: Plan = field(default_factory=Plan)
    target_files: list[str] = field(default_factory=list)
    acceptance_criteria: list[str] = field(default_factory=list)
    test_policy: str = "protect_tests"

    changed_files: list[str] = field(default_factory=list)
    dirty_files: list[str] = field(default_factory=list)
    read_windows: dict[str, Any] = field(default_factory=dict)

    tool_results: list[dict[str, Any]] = field(default_factory=list)
    command_results: list[CommandResult] = field(default_factory=list)
    verification: Verification = field(default_factory=Verification)

    latest_error: str = ""
    retry_count: int = 0
    replan_count: int = 0
    step_count: int = 0
    max_steps: int = 20
    max_retries: int = 3
    finished: bool = False
    success: bool = False

    working_memory: WorkingMemory = field(default_factory=WorkingMemory)
    event_memory: list[Event] = field(default_factory=list)
    lessons_memory: list[dict[str, Any]] = field(default_factory=list)

    def add_event(self, event_type: str, message: str, data: dict[str, Any] | None = None) -> None:
        """追加事件，同时递增全局步骤。"""
        self.step_count += 1
        self.event_memory.append(
            Event(
                step=self.step_count,
                type=event_type,
                message=message,
                data=data or {},
            )
        )

    def mark_changed(self, path: str) -> None:
        """记录被修改的文件，并标记缓存失效。"""
        if path not in self.changed_files:
            self.changed_files.append(path)
        if path not in self.dirty_files:
            self.dirty_files.append(path)
        self.invalidate_read_windows(path)
        self.working_memory.changed_files = list(self.changed_files)

    def record_read_window(
        self,
        path: str,
        start: int,
        end: int,
        content: str,
        file_hash: str = "",
    ) -> None:
        """记录一次读窗口，保留文件快照信息，方便后续判断是否失效。"""
        key = f"{path}:{start}-{end}"
        if file_hash:
            key += f":{file_hash}"
        self.read_windows[key] = {
            "path": path,
            "start": start,
            "end": end,
            "file_hash": file_hash,
            "content": content,
            "dirty": False,
        }

    def invalidate_read_windows(self, path: str) -> None:
        """当文件被写入时，让相关读窗口失效，但保留历史痕迹。"""
        clean = path.replace("\\", "/").strip()
        for key, window in self.read_windows.items():
            if isinstance(window, dict):
                window_path = str(window.get("path", "")).replace("\\", "/")
                if window_path == clean:
                    window["dirty"] = True
                    window["invalidated_by"] = "file_changed"
                continue

            if key.split(":", 1)[0].replace("\\", "/") == clean:
                self.read_windows[key] = {
                    "path": clean,
                    "content": window,
                    "dirty": True,
                    "invalidated_by": "file_changed",
                }

    def update_working_memory(self, phase: str | None = None) -> None:
        """从 AgentState 中刷新 Working Memory。"""
        if phase:
            self.working_memory.current_phase = phase
        self.working_memory.active_goal = self.plan.goal or self.task
        self.working_memory.changed_files = list(self.changed_files)
        self.working_memory.latest_error = self.latest_error
        self.working_memory.verification_status = self.verification.status
        self.working_memory.retry_count = self.retry_count

        if self.plan.steps:
            index = min(self.retry_count, len(self.plan.steps) - 1)
            self.working_memory.active_plan_step = self.plan.steps[index]

    def to_dict(self) -> dict[str, Any]:
        """转换成普通字典，便于保存 JSON。"""
        return asdict(self)

