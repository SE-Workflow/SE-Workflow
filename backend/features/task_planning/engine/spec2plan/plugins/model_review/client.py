"""OpenAI-compatible Chat Completions adapter.

Only the capabilities this workspace needs are implemented: a bounded JSON
request, bounded response, explicit timeouts and no redirect following. The
adapter never logs request bodies or API keys. It is deliberately independent
of FastAPI/requests so the local server keeps its small dependency surface.
"""

from __future__ import annotations

import http.client
import json
import socket
import ssl
import threading
import time
from typing import Any
from urllib.parse import urlsplit

MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_OUTPUT_TOKENS = 65536


def output_token_limit(value: int) -> int:
    """Use the same bounded output budget for planning and HTTP requests."""
    return min(max(int(value), 1), MAX_OUTPUT_TOKENS)


class LLMError(Exception):
    """A model-service failure with a stable, UI-safe error code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _abort_connection(conn: http.client.HTTPConnection) -> None:
    """Force-close an active socket so a blocked read/response returns immediately."""
    sock = getattr(conn, "sock", None)
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass
    try:
        conn.close()
    except OSError:
        pass


def _open_connection(
    parts: Any, timeout: float
) -> http.client.HTTPConnection:
    host = parts.hostname or ""
    if parts.scheme == "https":
        port = parts.port or 443
        return http.client.HTTPSConnection(
            host, port, timeout=timeout, context=ssl.create_default_context()
        )
    port = parts.port or 80
    return http.client.HTTPConnection(host, port, timeout=timeout)


def _send_once(
    endpoint: str,
    body: bytes,
    headers: dict[str, str],
    timeout: float,
    cancel_event: threading.Event | None,
) -> tuple[int, str, bytes]:
    if cancel_event is not None and cancel_event.is_set():
        raise LLMError("model_cancelled", "模型请求已取消。")

    parts = urlsplit(endpoint)
    target_path = parts.path or "/"
    conn = _open_connection(parts, timeout)
    done = threading.Event()
    watcher: threading.Thread | None = None

    if cancel_event is not None:
        def _watch() -> None:
            while not done.is_set():
                if cancel_event.wait(0.1):
                    _abort_connection(conn)
                    return

        watcher = threading.Thread(target=_watch, name="m5-http-cancel", daemon=True)
        watcher.start()

    try:
        conn.request("POST", target_path, body=body, headers=headers)
        response = conn.getresponse()
        status = int(response.status)
        request_id = str(response.getheader("x-request-id") or "")
        raw_bytes = response.read(MAX_RESPONSE_BYTES + 1)
        return status, request_id, raw_bytes
    finally:
        done.set()
        try:
            conn.close()
        except OSError:
            pass
        if watcher is not None:
            watcher.join(timeout=0.5)


def model_endpoint(base_url: str) -> str:
    raw = str(base_url or "").strip().rstrip("/")
    if not raw:
        raise LLMError("model_configuration", "模型服务地址为空。")
    try:
        parts = urlsplit(raw)
    except ValueError as exc:
        raise LLMError("model_configuration", "模型服务地址无效。") from exc
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise LLMError("model_configuration", "模型服务地址必须是 HTTP(S) 绝对地址。")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise LLMError("model_configuration", "模型服务地址不能包含凭据、查询参数或片段。")
    if parts.path.rstrip("/").endswith("/chat/completions"):
        raise LLMError("model_configuration", "请填写基础地址，不要直接填写 /chat/completions。")
    return raw + "/chat/completions"


def _safe_error(text: str, api_key: str) -> str:
    value = str(text or "").strip()
    if api_key and api_key in value:
        value = value.replace(api_key, "[已隐藏密钥]")
    return value[:500] or "模型服务未返回可读错误。"


def chat_completion(
    provider: dict[str, Any],
    messages: list[dict[str, str]],
    *,
    max_tokens: int = 4096,
    temperature: float = 0.2,
    json_mode: bool | None = None,
    timeout_seconds: float | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """Call a Chat Completions endpoint and return a normalized response.

    ``provider`` is the resolved internal provider dictionary, containing
    ``base_url``, ``model`` and an optional ``api_key``. Secret values are
    never included in returned metadata or exception text.
    """
    base_url = str(provider.get("base_url") or "").strip()
    model = str(provider.get("model") or "").strip()
    api_key = str(provider.get("api_key") or "").strip()
    if not model:
        raise LLMError("model_configuration", "模型名称不能为空。")
    endpoint = model_endpoint(base_url)
    use_json = bool(provider.get("json_mode", True)) if json_mode is None else bool(json_mode)
    timeout = float(timeout_seconds if timeout_seconds is not None else provider.get("timeout_seconds", 300))
    timeout = min(max(timeout, 5.0), 600.0)

    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": output_token_limit(max_tokens),
        "temperature": min(max(float(temperature), 0.0), 2.0),
    }
    if use_json:
        payload["response_format"] = {"type": "json_object"}
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        **({"Authorization": f"Bearer {api_key}"} if api_key else {}),
    }
    started = time.monotonic()
    transient_http = {429, 500, 502, 503, 504}
    attempts = 3
    envelope = None
    response_id = ""
    raw = ""

    def _sleep_or_cancel(seconds: float) -> None:
        if cancel_event is not None:
            if cancel_event.wait(seconds):
                raise LLMError("model_cancelled", "模型请求已取消。")
        else:
            time.sleep(seconds)

    for attempt in range(attempts):
        if cancel_event is not None and cancel_event.is_set():
            raise LLMError("model_cancelled", "模型请求已取消。")
        try:
            status, response_id, raw_bytes = _send_once(
                endpoint, body, headers, timeout, cancel_event
            )
        except LLMError:
            raise
        except (TimeoutError, socket.timeout) as exc:
            if cancel_event is not None and cancel_event.is_set():
                raise LLMError("model_cancelled", "模型请求已取消。") from exc
            raise LLMError("model_timeout", "模型请求超时，请检查超时设置或重试。") from exc
        except (http.client.HTTPException, OSError) as exc:
            if cancel_event is not None and cancel_event.is_set():
                raise LLMError("model_cancelled", "模型请求已取消。") from exc
            if attempt + 1 < attempts:
                _sleep_or_cancel(0.8 * (attempt + 1))
                continue
            raise LLMError("model_network", _safe_error(f"模型服务连接失败：{exc}", api_key)) from exc

        if cancel_event is not None and cancel_event.is_set():
            raise LLMError("model_cancelled", "模型请求已取消。")
        if status >= 300:
            detail = raw_bytes[:MAX_RESPONSE_BYTES].decode("utf-8", errors="replace")
            if status in transient_http and attempt + 1 < attempts:
                _sleep_or_cancel(0.8 * (attempt + 1))
                continue
            raise LLMError(
                "model_http",
                _safe_error(f"模型服务返回 HTTP {status}：{detail}", api_key),
            )
        if len(raw_bytes) > MAX_RESPONSE_BYTES:
            raise LLMError("model_response_too_large", "模型响应超过 2 MiB 限制。")
        raw = raw_bytes.decode("utf-8", errors="replace")
        break

    try:
        envelope = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LLMError("invalid_model_response", "模型服务未返回有效 JSON。") from exc
    choices = envelope.get("choices") if isinstance(envelope, dict) else None
    if not isinstance(choices, list) or not choices:
        raise LLMError("invalid_model_response", "模型响应缺少 choices。")
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    if not isinstance(message, dict):
        raise LLMError("invalid_model_response", "模型响应缺少 message。")
    content = message.get("content")
    if isinstance(content, list):
        content = "".join(
            str(item.get("text", "")) for item in content if isinstance(item, dict)
        )
    if not isinstance(content, str) or not content.strip():
        raise LLMError("invalid_model_response", "模型响应正文为空。")
    raw_usage = envelope.get("usage")
    usage = raw_usage if isinstance(raw_usage, dict) else {}
    prompt_tokens = usage.get("prompt_tokens")
    completion_tokens = usage.get("completion_tokens")
    return {
        "request_id": str(response_id or envelope.get("id") or "")[:128],
        "content": content,
        "model": str(envelope.get("model") or model),
        "finish_reason": str((choices[0].get("finish_reason") if isinstance(choices[0], dict) else "") or ""),
        "usage": {
            "input_tokens": prompt_tokens if isinstance(prompt_tokens, int) else None,
            "output_tokens": completion_tokens if isinstance(completion_tokens, int) else None,
            "known": isinstance(prompt_tokens, int) and isinstance(completion_tokens, int),
        },
        "latency_ms": round((time.monotonic() - started) * 1000, 1),
    }


def parse_json_object(content: str) -> dict[str, Any]:
    """Extract a JSON object from a model reply, including fenced replies."""
    text = str(content or "").strip()
    candidates = [text]
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 3 and lines[-1].strip().startswith("```"):
            candidates.insert(0, "\n".join(lines[1:-1]).strip())
    for candidate in candidates:
        try:
            value = json.loads(candidate)
            if isinstance(value, dict):
                return value
        except json.JSONDecodeError:
            pass
    first, last = text.find("{"), text.rfind("}")
    if first >= 0 and last > first:
        try:
            value = json.loads(text[first : last + 1])
            if isinstance(value, dict):
                return value
        except json.JSONDecodeError:
            pass
    raise LLMError("invalid_model_json", "模型返回内容不是有效的 JSON 对象。")
