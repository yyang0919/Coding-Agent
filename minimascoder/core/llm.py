from __future__ import annotations

import json
import os
from pathlib import Path
import time
import urllib.error
import urllib.request


class LLMError(RuntimeError):
    pass


class LLMClient:
    """一个很薄的 OpenAI-compatible Chat Completions 客户端。"""

    def __init__(self) -> None:
        _load_dotenv()
        self.api_key = os.getenv("OPENAI_API_KEY", "")
        self.base_url = _normalize_base_url(os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"))
        self.model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        self.temperature = float(os.getenv("OPENAI_TEMPERATURE", "0"))

    @property
    def chat_url(self) -> str:
        return self.base_url + "/chat/completions"

    def chat(self, system_prompt: str, user_prompt: str) -> str:
        if not self.api_key:
            raise LLMError("缺少环境变量 OPENAI_API_KEY")

        payload = {
            "model": self.model,
            "temperature": self.temperature,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }

        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.chat_url,
            data=data,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + self.api_key,
            },
        )

        body = self._post_with_retry(request)

        try:
            parsed = json.loads(body)
        except Exception as exc:
            preview = body[:1200].replace("\n", "\\n")
            hint = ""
            if body.lstrip().lower().startswith("<!doctype html") or body.lstrip().lower().startswith("<html"):
                hint = "。接口返回的是 HTML 页面，请检查 OPENAI_BASE_URL 是否应写成以 /v1 结尾"
            raise LLMError("模型返回不是合法 JSON" + hint + "，响应预览：" + preview) from exc

        content = _extract_content(parsed)
        if content:
            return content

        preview = json.dumps(parsed, ensure_ascii=False)[:1200]
        raise LLMError("模型返回格式无法解析，响应预览：" + preview)

    def _post_with_retry(self, request: urllib.request.Request) -> str:
        """发送请求。网络类错误短暂重试，HTTP 配置错误不重试。"""
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=60) as response:
                    return response.read().decode("utf-8")
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")
                raise LLMError(f"模型 HTTP 错误：{exc.code} {detail}") from exc
            except Exception as exc:
                last_error = exc
                if attempt < 2:
                    time.sleep(0.8 * (attempt + 1))

        assert last_error is not None
        hint = _network_error_hint(last_error)
        raise LLMError(f"模型调用失败：{type(last_error).__name__}: {last_error}{hint}") from last_error


def _extract_content(parsed: dict) -> str:
    """兼容常见 OpenAI-compatible 返回格式。"""
    if not isinstance(parsed, dict):
        return ""

    if parsed.get("error"):
        return ""

    if isinstance(parsed.get("output_text"), str):
        return parsed["output_text"]

    choices = parsed.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if not isinstance(first, dict):
            return ""

        if isinstance(first.get("text"), str):
            return first["text"]

        message = first.get("message")
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                parts = []
                for item in content:
                    if isinstance(item, dict) and isinstance(item.get("text"), str):
                        parts.append(item["text"])
                return "\n".join(parts)

    output = parsed.get("output")
    if isinstance(output, list):
        parts = []
        for item in output:
            if not isinstance(item, dict):
                continue
            for content_item in item.get("content", []):
                if isinstance(content_item, dict) and isinstance(content_item.get("text"), str):
                    parts.append(content_item["text"])
        return "\n".join(parts)

    return ""


def _load_dotenv(path: str | Path = ".env") -> None:
    """读取简单 .env 文件。只在环境变量尚未设置时填充。"""
    file_path = Path(path)
    if not file_path.exists():
        return

    for line in file_path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _normalize_base_url(value: str) -> str:
    """大多数 OpenAI-compatible 网关使用 /v1 作为 API 根路径。"""
    url = value.strip().rstrip("/")
    if not url:
        return "https://api.openai.com/v1"
    if url.endswith("/v1"):
        return url
    if os.getenv("OPENAI_BASE_URL_EXACT", "").strip().lower() in {"1", "true", "yes"}:
        return url
    return url + "/v1"


def _network_error_hint(exc: Exception) -> str:
    """给常见 Windows 网络权限错误补充更可读的提示。"""
    text = str(exc)
    if "WinError 10013" not in text:
        return ""
    return (
        "。这通常表示当前 python.exe 进程被 Windows 防火墙、代理/VPN、"
        "安全软件或旧的受限网页服务进程拦截。请确认网页服务是从你自己的 PowerShell "
        "重新启动的，并允许该 Python 访问网络"
    )

