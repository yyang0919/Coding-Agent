from __future__ import annotations

import json
import os
import shutil
import sys
import threading
import traceback
import uuid
import webbrowser
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from minimascoder.core.llm import LLMClient
from minimascoder.workflow.orchestrator import Orchestrator
from minimascoder.workflow.session_manager import SessionManager


ROOT = Path.cwd().resolve()
RUNS_ROOT = (ROOT / "runs").resolve()
SESSIONS_ROOT = (ROOT / "sessions").resolve()
STATIC_ROOT = (Path(__file__).resolve().parent / "static").resolve()

MAX_TEXT_SIZE = 300_000
MAX_FILE_LIST = 300
APPLY_SKIP_SUFFIXES = {".exe", ".out", ".o", ".obj", ".pyc", ".pyo", ".log"}


@dataclass
class WebJob:
    """网页端的一次后台任务状态。"""

    id: str
    task: str
    repo: str
    kind: str = "run"
    status: str = "running"
    success: bool | None = None
    run_dir: str = ""
    session_dir: str = ""
    turn_dir: str = ""
    error: str = ""
    logs: list[str] = field(default_factory=list)


JOBS: dict[str, WebJob] = {}
JOBS_LOCK = threading.Lock()


def serve(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = False) -> None:
    """启动本地网页端。"""
    RUNS_ROOT.mkdir(parents=True, exist_ok=True)
    SESSIONS_ROOT.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer((host, port), WebHandler)
    url = f"http://{host}:{port}"
    print("MiniMAS Coder Web 控制台已启动：")
    print(url)
    print("PID:", os.getpid())
    print("Python:", sys.executable)
    print("按 Ctrl+C 停止服务。")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nWeb 服务已停止。")
    finally:
        server.server_close()


class WebHandler(BaseHTTPRequestHandler):
    """很小的 HTTP Handler：静态页面 + JSON API。"""

    server_version = "MiniMASCoderWeb/0.1"

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self._send_static("index.html")
            return
        if parsed.path.startswith("/static/"):
            self._send_static(parsed.path.removeprefix("/static/"))
            return
        if parsed.path == "/api/health":
            self._api_health()
            return
        if parsed.path == "/api/runs":
            self._api_runs()
            return
        if parsed.path == "/api/run":
            self._api_run(parse_qs(parsed.query))
            return
        if parsed.path == "/api/job":
            self._api_job(parse_qs(parsed.query))
            return
        if parsed.path == "/api/sessions":
            self._api_sessions()
            return
        if parsed.path == "/api/session":
            self._api_session(parse_qs(parsed.query))
            return
        if parsed.path == "/api/session/file":
            self._api_session_file(parse_qs(parsed.query))
            return
        if parsed.path == "/api/file":
            self._api_file(parse_qs(parsed.query))
            return
        self._send_json({"ok": False, "error": "未知路径"}, status=404)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        body = self._read_json_body()
        if parsed.path == "/api/run":
            self._api_start_run(body)
            return
        if parsed.path == "/api/apply":
            self._api_apply(body)
            return
        if parsed.path == "/api/session":
            self._api_create_session(body)
            return
        if parsed.path == "/api/session/message":
            self._api_session_message(body)
            return
        if parsed.path == "/api/session/apply":
            self._api_session_apply(body)
            return
        self._send_json({"ok": False, "error": "未知路径"}, status=404)

    def log_message(self, _format: str, *_args: Any) -> None:
        """减少终端噪声，网页端自己已经有日志。"""
        return

    def _send_static(self, name: str) -> None:
        path = (STATIC_ROOT / name).resolve()
        if not _is_inside(path, STATIC_ROOT) or not path.exists() or not path.is_file():
            self._send_json({"ok": False, "error": "静态文件不存在"}, status=404)
            return

        suffix = path.suffix.lower()
        content_type = "text/plain; charset=utf-8"
        if suffix == ".html":
            content_type = "text/html; charset=utf-8"
        elif suffix == ".css":
            content_type = "text/css; charset=utf-8"
        elif suffix == ".js":
            content_type = "application/javascript; charset=utf-8"

        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, data: dict[str, Any], status: int = 200) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            return {}
        return data if isinstance(data, dict) else {}

    def _api_health(self) -> None:
        client = LLMClient()
        cxx = shutil.which("g++") or shutil.which("clang++")
        code_file = Path(__file__).resolve()
        self._send_json(
            {
                "ok": True,
                "model": client.model,
                "base_url": client.base_url,
                "chat_url": client.chat_url,
                "has_api_key": bool(client.api_key),
                "cxx": cxx or "",
                "pid": os.getpid(),
                "python": sys.executable,
                "server_file": str(code_file),
                "server_mtime": code_file.stat().st_mtime,
            }
        )

    def _api_runs(self) -> None:
        RUNS_ROOT.mkdir(parents=True, exist_ok=True)
        runs = []
        for path in sorted(RUNS_ROOT.glob("run_*"), reverse=True):
            if not path.is_dir():
                continue
            runs.append(_read_run_summary(path))
        self._send_json({"ok": True, "runs": runs[:80]})

    def _api_run(self, query: dict[str, list[str]]) -> None:
        run_dir = _safe_run_dir(_first(query, "run_dir"))
        if not run_dir:
            self._send_json({"ok": False, "error": "run_dir 不合法"}, status=400)
            return

        data = _read_run_detail(run_dir)
        self._send_json({"ok": True, **data})

    def _api_job(self, query: dict[str, list[str]]) -> None:
        job_id = _first(query, "id")
        with JOBS_LOCK:
            job = JOBS.get(job_id)
            data = job.__dict__.copy() if job else None
        if not data:
            self._send_json({"ok": False, "error": "任务不存在"}, status=404)
            return
        self._send_json({"ok": True, "job": data})

    def _api_file(self, query: dict[str, list[str]]) -> None:
        run_dir = _safe_run_dir(_first(query, "run_dir"))
        rel = _first(query, "path")
        if not run_dir:
            self._send_json({"ok": False, "error": "run_dir 不合法"}, status=400)
            return

        workdir = (run_dir / "workdir").resolve()
        file_path = (workdir / rel).resolve()
        if not _is_inside(file_path, workdir) or not file_path.exists() or not file_path.is_file():
            self._send_json({"ok": False, "error": "文件不存在"}, status=404)
            return

        try:
            text = _read_text(file_path)
        except Exception as exc:
            text = "文件无法作为文本预览：" + str(exc)
        self._send_json({"ok": True, "path": rel, "content": text})

    def _api_sessions(self) -> None:
        manager = SessionManager()
        self._send_json({"ok": True, "sessions": manager.list_sessions()[:100]})

    def _api_session(self, query: dict[str, list[str]]) -> None:
        session_dir = _first(query, "session_dir")
        try:
            detail = SessionManager().get_detail(session_dir)
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, status=400)
            return
        self._send_json({"ok": True, **detail})

    def _api_session_file(self, query: dict[str, list[str]]) -> None:
        session_dir = _first(query, "session_dir")
        rel = _first(query, "path")
        try:
            detail = SessionManager().get_detail(session_dir)
            workdir = Path(str(detail["meta"].get("workdir", ""))).resolve()
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        file_path = (workdir / rel).resolve()
        if not _is_inside(file_path, workdir) or not file_path.exists() or not file_path.is_file():
            self._send_json({"ok": False, "error": "文件不存在"}, status=404)
            return

        try:
            text = _read_text(file_path)
        except Exception as exc:
            text = "文件无法作为文本预览：" + str(exc)
        self._send_json({"ok": True, "path": rel, "content": text})

    def _api_start_run(self, body: dict[str, Any]) -> None:
        task = str(body.get("task", "")).strip()
        repo = str(body.get("repo", "")).strip()
        max_steps = _to_int(body.get("max_steps"), 20)
        max_retries = _to_int(body.get("max_retries"), 3)
        allow_medium = bool(body.get("allow_medium_commands", False))
        allow_high = bool(body.get("allow_high_risk_commands", False))

        if not task:
            self._send_json({"ok": False, "error": "请先输入任务"}, status=400)
            return
        if not repo:
            self._send_json({"ok": False, "error": "请先输入项目路径"}, status=400)
            return

        job = WebJob(id=uuid.uuid4().hex[:12], task=task, repo=repo)
        with JOBS_LOCK:
            JOBS[job.id] = job

        thread = threading.Thread(
            target=_run_agent_job,
            args=(job.id, task, repo, max_steps, max_retries, allow_medium, allow_high),
            daemon=True,
        )
        thread.start()
        self._send_json({"ok": True, "job": job.__dict__})

    def _api_create_session(self, body: dict[str, Any]) -> None:
        repo = str(body.get("repo", "")).strip()
        first_message = str(body.get("first_message", "")).strip()
        if not repo:
            self._send_json({"ok": False, "error": "请先输入项目路径"}, status=400)
            return
        try:
            session_dir = SessionManager().create_session(repo, first_message=first_message)
            detail = SessionManager().get_detail(session_dir)
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, status=400)
            return
        self._send_json({"ok": True, **detail})

    def _api_session_message(self, body: dict[str, Any]) -> None:
        session_dir = str(body.get("session_dir", "")).strip()
        message = str(body.get("message", "")).strip()
        max_steps = _to_int(body.get("max_steps"), 20)
        max_retries = _to_int(body.get("max_retries"), 3)
        allow_medium = bool(body.get("allow_medium_commands", False))
        allow_high = bool(body.get("allow_high_risk_commands", False))

        if not session_dir:
            self._send_json({"ok": False, "error": "请先选择或创建 session"}, status=400)
            return
        if not message:
            self._send_json({"ok": False, "error": "请输入消息"}, status=400)
            return

        job = WebJob(id=uuid.uuid4().hex[:12], task=message, repo="", kind="session", session_dir=session_dir)
        with JOBS_LOCK:
            JOBS[job.id] = job

        thread = threading.Thread(
            target=_run_session_message_job,
            args=(job.id, session_dir, message, max_steps, max_retries, allow_medium, allow_high),
            daemon=True,
        )
        thread.start()
        self._send_json({"ok": True, "job": job.__dict__})

    def _api_apply(self, body: dict[str, Any]) -> None:
        run_dir = _safe_run_dir(str(body.get("run_dir", "")))
        if not run_dir:
            self._send_json({"ok": False, "error": "run_dir 不合法"}, status=400)
            return
        try:
            source = _apply_run(run_dir)
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, status=400)
            return
        self._send_json({"ok": True, "message": "已写回原项目", "source": str(source)})

    def _api_session_apply(self, body: dict[str, Any]) -> None:
        session_dir = str(body.get("session_dir", "")).strip()
        try:
            source = SessionManager().apply_session(session_dir)
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, status=400)
            return
        self._send_json({"ok": True, "message": "已写回原项目", "source": str(source)})


def _run_agent_job(
    job_id: str,
    task: str,
    repo: str,
    max_steps: int,
    max_retries: int,
    allow_medium: bool,
    allow_high: bool,
) -> None:
    _job_log(job_id, "开始运行 agent")
    try:
        agent = Orchestrator(
            max_steps=max_steps,
            max_retries=max_retries,
            allow_medium_commands=allow_medium,
            allow_high_risk_commands=allow_high,
        )
        state = agent.run(task, repo)
        with JOBS_LOCK:
            job = JOBS[job_id]
            job.status = "finished"
            job.success = state.success
            job.run_dir = state.run_dir
            job.logs.append("运行结束，success=" + str(state.success))
    except Exception as exc:
        with JOBS_LOCK:
            job = JOBS[job_id]
            job.status = "failed"
            job.success = False
            job.error = str(exc)
            job.logs.append(traceback.format_exc())


def _run_session_message_job(
    job_id: str,
    session_dir: str,
    message: str,
    max_steps: int,
    max_retries: int,
    allow_medium: bool,
    allow_high: bool,
) -> None:
    _job_log(job_id, "开始处理 session 消息")
    try:
        manager = SessionManager(
            max_steps=max_steps,
            max_retries=max_retries,
            allow_medium_commands=allow_medium,
            allow_high_risk_commands=allow_high,
        )
        reply = manager.handle_message(session_dir, message)
        with JOBS_LOCK:
            job = JOBS[job_id]
            job.status = "finished"
            job.success = reply.success if reply.success is not None else reply.ok
            job.session_dir = reply.session_dir
            job.turn_dir = reply.turn_dir
            job.logs.append(reply.message)
    except Exception as exc:
        with JOBS_LOCK:
            job = JOBS[job_id]
            job.status = "failed"
            job.success = False
            job.error = str(exc)
            job.logs.append(traceback.format_exc())


def _job_log(job_id: str, message: str) -> None:
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if job:
            job.logs.append(message)


def _read_run_summary(path: Path) -> dict[str, Any]:
    metrics = _read_json_file(path / "metrics.json")
    report = _read_text_if_small(path / "final_report.md")
    title = path.name
    task = _read_text_if_small(path / "task.txt").strip()
    return {
        "name": title,
        "run_dir": str(path.relative_to(ROOT)),
        "success": metrics.get("success"),
        "verification_status": metrics.get("verification_status", ""),
        "changed_files": metrics.get("changed_files", []),
        "command_count": metrics.get("command_count", 0),
        "task": task or _extract_report_task(report),
    }


def _read_run_detail(run_dir: Path) -> dict[str, Any]:
    return {
        "summary": _read_run_summary(run_dir),
        "report": _read_text_if_small(run_dir / "final_report.md"),
        "diff": _read_text_if_small(run_dir / "diff.patch"),
        "events": _read_jsonl_file(run_dir / "events.jsonl"),
        "commands": _read_jsonl_file(run_dir / "command_results.jsonl"),
        "plan": _read_json_file(run_dir / "plan.json"),
        "verification": _read_json_file(run_dir / "verification.json"),
        "files": _list_workdir_files(run_dir / "workdir"),
    }


def _apply_run(run_dir: Path) -> Path:
    repo_info = run_dir / "repo_info.json"
    workdir = run_dir / "workdir"
    if not repo_info.exists() or not workdir.exists():
        raise ValueError("run_dir 不完整，缺少 repo_info.json 或 workdir")

    info = _read_json_file(repo_info)
    source = Path(str(info.get("source_repo", ""))).resolve()
    if not source.exists() or not source.is_dir():
        raise ValueError("原项目目录不存在：" + str(source))

    for item in workdir.rglob("*"):
        if item.is_dir():
            continue
        if item.suffix.lower() in APPLY_SKIP_SUFFIXES:
            continue
        rel = item.relative_to(workdir)
        target = source / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target)
    return source


def _safe_run_dir(value: str) -> Path | None:
    if not value:
        return None
    raw = value.replace("\\", "/")
    candidate = Path(raw)
    if candidate.is_absolute():
        path = candidate.resolve()
    elif raw.startswith("runs/"):
        path = (ROOT / raw).resolve()
    else:
        path = (RUNS_ROOT / raw).resolve()
    if not _is_inside(path, RUNS_ROOT) or not path.exists() or not path.is_dir():
        return None
    return path


def _is_inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _first(query: dict[str, list[str]], key: str) -> str:
    values = query.get(key, [""])
    return values[0] if values else ""


def _to_int(value: Any, default: int) -> int:
    try:
        number = int(value)
    except Exception:
        return default
    return max(1, min(number, 80))


def _read_json_file(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _read_jsonl_file(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    items = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            data = json.loads(line)
        except Exception:
            continue
        if isinstance(data, dict):
            items.append(data)
    return items


def _read_text_if_small(path: Path) -> str:
    if not path.exists() or not path.is_file():
        return ""
    if path.stat().st_size > MAX_TEXT_SIZE:
        return "文件较大，网页端已省略预览。"
    return _read_text(path)


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _list_workdir_files(workdir: Path) -> list[str]:
    if not workdir.exists():
        return []
    files = []
    ignored = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", "node_modules"}
    for path in workdir.rglob("*"):
        if len(files) >= MAX_FILE_LIST:
            break
        rel = path.relative_to(workdir)
        if any(part in ignored for part in rel.parts):
            continue
        if path.is_file():
            files.append(rel.as_posix())
    return sorted(files)


def _extract_report_task(report: str) -> str:
    marker = "## 任务"
    if marker not in report:
        return ""
    rest = report.split(marker, 1)[1].strip()
    return rest.split("##", 1)[0].strip()
