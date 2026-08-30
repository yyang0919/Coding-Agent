from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from minimascoder.memory import save_lesson
from minimascoder.runtime.sandbox import make_diff
from minimascoder.state import AgentState


class Reporter:
    """生成最终报告和 diff。"""

    def write_outputs(self, state: AgentState) -> None:
        run_dir = Path(state.run_dir)
        run_dir.mkdir(parents=True, exist_ok=True)

        diff_text = make_diff(state.source_repo, state.workdir)
        (run_dir / "diff.patch").write_text(diff_text or "# No changes\n", encoding="utf-8")
        (run_dir / "final_report.md").write_text(self._report_text(state, diff_text), encoding="utf-8")
        (run_dir / "metrics.json").write_text(
            json.dumps(self._metrics(state), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        if state.success:
            self._save_lesson(state)

    def _report_text(self, state: AgentState, diff_text: str) -> str:
        commands = "\n".join(f"- `{item.command}` -> ok={item.ok}, returncode={item.returncode}" for item in state.command_results)
        changed = "\n".join(f"- `{path}`" for path in state.changed_files) or "- 无"
        reasons = "\n".join(f"- {item}" for item in state.verification.reasons) or "- 无"

        return f"""# MiniMAS Coder 运行报告

## 任务

{state.task}

## 结果

- success: `{state.success}`
- verification: `{state.verification.status}`
- run_dir: `{state.run_dir}`
- workdir: `{state.workdir}`

## 计划

- goal: {state.plan.goal}
- verification_command: `{state.plan.verification_command}`
- test_policy: `{state.test_policy}`

## 修改文件

{changed}

## 命令结果

{commands or "- 未运行命令"}

## Verifier 证据

{reasons}

## Diff 摘要

```diff
{_limit(diff_text, 12000)}
```
"""

    def _metrics(self, state: AgentState) -> dict:
        return {
            "success": state.success,
            "finished": state.finished,
            "step_count": state.step_count,
            "retry_count": state.retry_count,
            "replan_count": state.replan_count,
            "changed_files": state.changed_files,
            "command_count": len(state.command_results),
            "verification_status": state.verification.status,
        }

    def _save_lesson(self, state: AgentState) -> None:
        lesson = {
            "category": "coding_task",
            "strategy": "先读相关代码和测试，使用 apply_patch 做最小修改，再运行全量验证命令",
            "commands": [item.command for item in state.command_results],
            "file_patterns": sorted({Path(path).suffix or Path(path).name for path in state.changed_files}),
            "success_count": 1,
        }
        save_lesson(lesson)


def _limit(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "\n... diff 较长，已截断"
