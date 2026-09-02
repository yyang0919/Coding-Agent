from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from minimascoder.runtime.logger import now_text
from minimascoder.core.state import AgentState, CommandResult, Event, Plan, Verification, WorkingMemory


CHECKPOINT_DIR_NAME = "checkpoints"


def save_run_checkpoint(state: AgentState, reason: str = "", stage: str = "") -> Path:
    """保存一次可恢复的运行快照。"""
    run_dir = Path(state.run_dir).resolve()
    checkpoint_dir = run_dir / CHECKPOINT_DIR_NAME
    checkpoint_dir.mkdir(parents=True, exist_ok=True)

    index = _next_checkpoint_index(checkpoint_dir)
    payload = {
        "checkpoint_id": f"checkpoint_{index:04d}",
        "saved_at": now_text(),
        "reason": reason,
        "stage": stage,
        "state": state.to_dict(),
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    path = checkpoint_dir / f"checkpoint_{index:04d}.json"
    path.write_text(text + "\n", encoding="utf-8")
    (checkpoint_dir / "latest.json").write_text(text + "\n", encoding="utf-8")
    return path


def load_latest_run_checkpoint(run_dir: str | Path) -> dict[str, Any]:
    """读取最近一次运行快照。"""
    checkpoint_dir = Path(run_dir).resolve() / CHECKPOINT_DIR_NAME
    latest = checkpoint_dir / "latest.json"
    if latest.exists():
        return _read_json(latest)

    items = sorted(checkpoint_dir.glob("checkpoint_*.json"))
    if not items:
        return {}
    return _read_json(items[-1])


def restore_agent_state(state: AgentState, payload: dict[str, Any]) -> None:
    """把 checkpoint 内容恢复到现有 AgentState 中。"""
    snapshot = payload.get("state", {})
    if not isinstance(snapshot, dict):
        return

    state.task = str(snapshot.get("task", state.task))
    state.source_repo = str(snapshot.get("source_repo", state.source_repo))
    state.run_dir = str(snapshot.get("run_dir", state.run_dir))
    state.workdir = str(snapshot.get("workdir", state.workdir))
    state.repo_tree = str(snapshot.get("repo_tree", state.repo_tree))
    state.repo_map = dict(snapshot.get("repo_map", state.repo_map))
    state.plan = _load_plan(snapshot.get("plan", {}))
    state.target_files = [str(item) for item in snapshot.get("target_files", [])]
    state.acceptance_criteria = [str(item) for item in snapshot.get("acceptance_criteria", [])]
    state.test_policy = str(snapshot.get("test_policy", state.test_policy))
    state.changed_files = [str(item) for item in snapshot.get("changed_files", [])]
    state.dirty_files = [str(item) for item in snapshot.get("dirty_files", [])]
    state.read_windows = dict(snapshot.get("read_windows", {}))
    state.tool_results = list(snapshot.get("tool_results", []))
    state.command_results = _load_command_results(snapshot.get("command_results", []))
    state.verification = _load_verification(snapshot.get("verification", {}))
    state.latest_error = str(snapshot.get("latest_error", state.latest_error))
    state.retry_count = int(snapshot.get("retry_count", state.retry_count))
    state.replan_count = int(snapshot.get("replan_count", state.replan_count))
    state.step_count = int(snapshot.get("step_count", state.step_count))
    state.max_steps = int(snapshot.get("max_steps", state.max_steps))
    state.max_retries = int(snapshot.get("max_retries", state.max_retries))
    state.finished = bool(snapshot.get("finished", state.finished))
    state.success = bool(snapshot.get("success", state.success))
    state.working_memory = _load_working_memory(snapshot.get("working_memory", {}))
    state.event_memory = _load_events(snapshot.get("event_memory", []))
    state.lessons_memory = list(snapshot.get("lessons_memory", state.lessons_memory))


def _next_checkpoint_index(checkpoint_dir: Path) -> int:
    count = 0
    for path in checkpoint_dir.glob("checkpoint_*.json"):
        count += 1
    return count + 1


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _load_plan(data: Any) -> Plan:
    if not isinstance(data, dict):
        return Plan()
    return Plan(
        goal=str(data.get("goal", "")),
        steps=[str(item) for item in data.get("steps", [])],
        target_files=[str(item) for item in data.get("target_files", [])],
        verification_command=str(data.get("verification_command", "python -m pytest -q")),
        test_policy=str(data.get("test_policy", "protect_tests")),
        acceptance_criteria=[str(item) for item in data.get("acceptance_criteria", [])],
    )


def _load_verification(data: Any) -> Verification:
    if not isinstance(data, dict):
        return Verification()
    return Verification(
        passed=bool(data.get("passed", False)),
        status=str(data.get("status", "not_verified")),
        should_retry=bool(data.get("should_retry", True)),
        reasons=[str(item) for item in data.get("reasons", [])],
        judge_status=str(data.get("judge_status", "")),
        judge_reason=str(data.get("judge_reason", "")),
        suggested_next_action=str(data.get("suggested_next_action", "")),
    )


def _load_working_memory(data: Any) -> WorkingMemory:
    if not isinstance(data, dict):
        return WorkingMemory()
    return WorkingMemory(
        current_phase=str(data.get("current_phase", "init")),
        active_goal=str(data.get("active_goal", "")),
        active_plan_step=str(data.get("active_plan_step", "")),
        changed_files=[str(item) for item in data.get("changed_files", [])],
        latest_error=str(data.get("latest_error", "")),
        verification_status=str(data.get("verification_status", "not_verified")),
        retry_count=int(data.get("retry_count", 0)),
        facts=[str(item) for item in data.get("facts", [])],
    )


def _load_events(items: Any) -> list[Event]:
    if not isinstance(items, list):
        return []
    result = []
    for item in items:
        if not isinstance(item, dict):
            continue
        result.append(
            Event(
                step=int(item.get("step", 0)),
                type=str(item.get("type", "")),
                message=str(item.get("message", "")),
                data=dict(item.get("data", {})),
            )
        )
    return result


def _load_command_results(items: Any) -> list[CommandResult]:
    if not isinstance(items, list):
        return []
    result = []
    for item in items:
        if not isinstance(item, dict):
            continue
        result.append(
            CommandResult(
                command=str(item.get("command", "")),
                args=[str(arg) for arg in item.get("args", [])],
                stdin=str(item.get("stdin", "")),
                risk_level=str(item.get("risk_level", "unknown")),
                safety_reason=str(item.get("safety_reason", "")),
                approval_required=bool(item.get("approval_required", False)),
                returncode=item.get("returncode"),
                stdout=str(item.get("stdout", "")),
                stderr=str(item.get("stderr", "")),
                timed_out=bool(item.get("timed_out", False)),
                error=item.get("error"),
            )
        )
    return result
