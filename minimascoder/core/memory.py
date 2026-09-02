from __future__ import annotations

import json
from pathlib import Path


def load_lessons(path: str | Path = "memory/lessons.json") -> list[dict]:
    """读取跨任务经验。没有文件时返回空列表。"""
    file_path = Path(path)
    if not file_path.exists():
        return []
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except Exception:
        return []
    if isinstance(data, list):
        return data
    return []


def save_lesson(lesson: dict, path: str | Path = "memory/lessons.json") -> None:
    """保存成功经验。这个功能不影响主流程，只是加分项。"""
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    lessons = load_lessons(file_path)
    lessons.append(lesson)
    file_path.write_text(json.dumps(lessons[-50:], ensure_ascii=False, indent=2), encoding="utf-8")

