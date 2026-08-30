from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any


SENSITIVE_KEYS = {"api_key", "token", "secret", "password", "authorization"}


def now_text() -> str:
    return datetime.now().isoformat(timespec="seconds")


def safe_data(value: Any) -> Any:
    """保存日志前简单脱敏，避免把 key 写进文件。"""
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if str(key).lower() in SENSITIVE_KEYS:
                result[key] = "[REDACTED]"
            else:
                result[key] = safe_data(item)
        return result
    if isinstance(value, list):
        return [safe_data(item) for item in value]
    return value


class RunLogger:
    """每次 run 的日志写入器。"""

    def __init__(self, run_dir: str | Path):
        self.run_dir = Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)

    def write_text(self, name: str, content: str) -> None:
        path = self.run_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def write_json(self, name: str, data: Any) -> None:
        text = json.dumps(safe_data(data), ensure_ascii=False, indent=2)
        self.write_text(name, text + "\n")

    def append_jsonl(self, name: str, data: dict[str, Any]) -> None:
        path = self.run_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {"time": now_text(), **safe_data(data)}
        with path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")

    def event(self, event_type: str, message: str, **data: Any) -> None:
        self.append_jsonl(
            "events.jsonl",
            {"type": event_type, "message": message, "data": data},
        )
