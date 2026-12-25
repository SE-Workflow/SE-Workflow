"""Local model-service settings with encrypted API keys.

The workspace follows the same shape used by mature agent workbenches:
multiple OpenAI-compatible providers can be registered, each with its own
base URL, model name, JSON-mode preference and timeout. API keys are encrypted
with AES-256-GCM before touching disk; the encryption key is a separate
32-byte local file. Keys are never returned by the API or written to logs.

Environment fallback (``LLM_BASE_URL`` / ``LLM_MODEL`` / ``LLM_API_KEY``) is
supported so CI and headless deployments can work without a settings file.
"""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .client import MAX_OUTPUT_TOKENS, LLMError, chat_completion, output_token_limit

# 兼容旧版本地设置文件和已加密 API Key 的 AAD；不是产品名，改名会导致旧密文无法解密。
FORMAT = "specflow-model-settings-v1"
MAX_PROVIDERS = 20
DEFAULT_PROVIDER_MAX_TOKENS = 16384
DEFAULT_PROVIDER_TIMEOUT_SECONDS = 300
PROVIDER_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
RESERVED_PROVIDER_IDS = {"deterministic", "env"}
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}

MODEL_PRESETS: list[dict[str, Any]] = [
    {
        "id": "deepseek",
        "vendor": "DeepSeek",
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "models": ["deepseek-chat", "deepseek-reasoner"],
        "local": False,
    },
    {
        "id": "openai",
        "vendor": "OpenAI GPT",
        "name": "OpenAI GPT",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4.1",
        "models": ["gpt-4.1", "gpt-4.1-mini", "gpt-4o", "o3-mini"],
        "local": False,
    },
    {
        "id": "qwen",
        "vendor": "通义千问 Qwen",
        "name": "通义千问 Qwen",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-max",
        "models": ["qwen-max", "qwen-plus", "qwen3-coder-plus"],
        "local": False,
    },
    {
        "id": "kimi",
        "vendor": "Moonshot Kimi",
        "name": "Moonshot Kimi",
        "base_url": "https://api.moonshot.cn/v1",
        "model": "kimi-k2-0711-preview",
        "models": ["kimi-k2-0711-preview", "moonshot-v1-128k"],
        "local": False,
    },
    {
        "id": "zhipu",
        "vendor": "智谱 GLM",
        "name": "智谱 GLM",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "model": "glm-4-plus",
        "models": ["glm-4-plus", "glm-4.5", "glm-4-flash"],
        "local": False,
    },
    {
        "id": "openrouter",
        "vendor": "OpenRouter",
        "name": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "anthropic/claude-sonnet-4",
        "models": [
            "anthropic/claude-sonnet-4",
            "openai/gpt-4.1",
            "google/gemini-2.5-pro",
            "deepseek/deepseek-chat-v3-0324",
        ],
        "local": False,
    },
    {
        "id": "ollama",
        "vendor": "本地 Ollama",
        "name": "本地 Ollama",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5-coder:32b",
        "models": ["qwen2.5-coder:32b", "deepseek-r1:14b", "llama3.3:70b"],
        "local": True,
    },
]


class ModelSettingsError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def default_settings_dir() -> Path:
    configured = (
        os.environ.get("SPEC2PLAN_SETTINGS_DIR")
        or os.environ.get("SPECFLOW_SETTINGS_DIR")
        or ""
    ).strip()
    if configured:
        return Path(configured).expanduser()
    preferred = Path.home() / ".spec2plan"
    legacy = Path.home() / ".specflow"
    if preferred.exists() or not legacy.exists():
        return preferred
    return legacy


def _is_local(base_url: str) -> bool:
    host = urlsplit(base_url).hostname or ""
    return host.lower() in LOCAL_HOSTS


def _clean_text(
    value: Any,
    field: str,
    *,
    maximum: int,
    required: bool = True,
    allow_newlines: bool = False,
) -> str:
    if not isinstance(value, str):
        raise ModelSettingsError(400, "invalid_field_type", f"{field} 必须是字符串。")
    if len(value) > maximum:
        raise ModelSettingsError(400, "field_too_long", f"{field} 超过 {maximum} 字符。")
    if not allow_newlines and any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ModelSettingsError(400, "invalid_field", f"{field} 包含控制字符。")
    result = value.strip()
    if required and not result:
        raise ModelSettingsError(400, "empty_field", f"{field} 不能为空。")
    return result


def normalize_base_url(value: Any) -> str:
    raw = _clean_text(value, "base_url", maximum=2000, allow_newlines=False)
    try:
        parts = urlsplit(raw)
    except ValueError as exc:
        raise ModelSettingsError(400, "invalid_base_url", "API 基础地址无效。") from exc
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ModelSettingsError(400, "invalid_base_url", "API 基础地址必须是 HTTP(S) 绝对地址。")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ModelSettingsError(400, "invalid_base_url", "API 基础地址不能包含凭据、查询参数或片段。")
    if parts.path.rstrip("/").endswith("/chat/completions"):
        raise ModelSettingsError(
            400,
            "invalid_base_url",
            "请填写基础地址，不要填写 /chat/completions 路径。",
        )
    return raw.rstrip("/")


def _fields(
    value: Any,
    allowed: set[str],
    required: set[str] | frozenset[str] = frozenset(),
) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ModelSettingsError(400, "invalid_object", "请求必须是普通 JSON 对象。")
    unknown = set(value) - allowed
    missing = required - set(value)
    if unknown:
        raise ModelSettingsError(400, "unknown_field", "存在未知字段：" + "、".join(sorted(unknown)))
    if missing:
        raise ModelSettingsError(400, "missing_field", "缺少字段：" + "、".join(sorted(missing)))
    return value


class ModelSettingsStore:
    def __init__(self, directory: Path | str | None = None):
        self.directory = Path(directory) if directory else default_settings_dir()
        self.path = self.directory / "model-settings.json"
        self.key_path = self.directory / "model-settings.key"
        self._lock = threading.RLock()
        self._state: dict[str, Any] | None = None

    # ------------------------------------------------------------------ storage
    def _ensure_directory(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.directory, 0o700)
        except OSError:
            pass

    def _key(self) -> bytes:
        self._ensure_directory()
        if self.key_path.is_file():
            data = self.key_path.read_bytes()
            if len(data) != 32:
                raise ModelSettingsError(500, "settings_key_invalid", "模型配置密钥文件损坏。")
            return data
        if self.path.exists():
            raise ModelSettingsError(
                500,
                "settings_key_missing",
                "模型配置密钥文件缺失，已保存的 API Key 无法解密。",
            )
        key = secrets.token_bytes(32)
        self.key_path.write_bytes(key)
        try:
            os.chmod(self.key_path, 0o600)
        except OSError:
            pass
        return key

    def _encrypt(self, plaintext: str) -> str:
        key = self._key()
        nonce = secrets.token_bytes(12)
        encrypted = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), FORMAT.encode("utf-8"))
        return base64.b64encode(nonce + encrypted).decode("ascii")

    def _decrypt(self, value: str) -> str:
        try:
            raw = base64.b64decode(value.encode("ascii"))
            if len(raw) <= 12:
                raise ValueError("short ciphertext")
            key = self._key()
            return AESGCM(key).decrypt(raw[:12], raw[12:], FORMAT.encode("utf-8")).decode("utf-8")
        except Exception as exc:
            raise ModelSettingsError(
                500,
                "settings_decrypt_failed",
                "已保存的 API Key 无法解密；请重新填写密钥。",
            ) from exc

    # ------------------------------------------------------------------ providers
    def _provider_view(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "base_url": row["base_url"],
            "model": row["model"],
            "json_mode": row["json_mode"],
            "temperature": row["temperature"],
            "max_tokens": row["max_tokens"],
            "timeout_seconds": row["timeout_seconds"],
            "has_key": bool(row.get("api_key")),
            "local": _is_local(row["base_url"]),
        }

    def _provider_record(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "base_url": row["base_url"],
            "model": row["model"],
            "api_key_enc": self._encrypt(row["api_key"]) if row.get("api_key") else "",
            "json_mode": bool(row.get("json_mode", True)),
            "temperature": float(row.get("temperature", 0.2)),
            "max_tokens": int(row.get("max_tokens", DEFAULT_PROVIDER_MAX_TOKENS)),
            "timeout_seconds": int(row.get("timeout_seconds", DEFAULT_PROVIDER_TIMEOUT_SECONDS)),
        }

    def _decode_record(self, row: Any) -> dict[str, Any]:
        row = _fields(
            row,
            {
                "id",
                "name",
                "base_url",
                "model",
                "api_key_enc",
                "json_mode",
                "temperature",
                "max_tokens",
                "timeout_seconds",
            },
            {"id", "name", "base_url", "model", "api_key_enc"},
        )
        api_key = ""
        encrypted = row.get("api_key_enc", "")
        if encrypted:
            api_key = self._decrypt(str(encrypted))
        return {
            "id": str(row["id"]),
            "name": str(row["name"]),
            "base_url": str(row["base_url"]),
            "model": str(row["model"]),
            "api_key": api_key,
            "json_mode": bool(row.get("json_mode", True)),
            "temperature": float(row.get("temperature", 0.2)),
            "max_tokens": int(row.get("max_tokens", DEFAULT_PROVIDER_MAX_TOKENS)),
            "timeout_seconds": int(row.get("timeout_seconds", DEFAULT_PROVIDER_TIMEOUT_SECONDS)),
        }

    # ------------------------------------------------------------------ state
    def _default_state(self) -> dict[str, Any]:
        return {"revision": 0, "active_provider": "deterministic", "providers": []}

    def _load(self) -> dict[str, Any]:
        if self._state is not None:
            return self._state
        if not self.path.is_file():
            self._state = self._default_state()
            return self._state
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ModelSettingsError(
                500,
                "settings_unreadable",
                f"模型配置无法读取：{exc}",
            ) from exc
        envelope = _fields(raw, {"format", "revision", "active_provider", "providers"}, {"format", "revision", "providers"})
        if envelope.get("format") != FORMAT:
            raise ModelSettingsError(500, "settings_format", "模型配置格式不受支持。")
        revision = envelope.get("revision")
        if not isinstance(revision, int) or revision < 0:
            raise ModelSettingsError(500, "settings_revision", "模型配置版本无效。")
        rows = envelope.get("providers")
        if not isinstance(rows, list) or len(rows) > MAX_PROVIDERS:
            raise ModelSettingsError(500, "settings_providers", "模型服务列表无效。")
        providers = [self._decode_record(row) for row in rows]
        self._validate_provider_set(providers)
        active = str(envelope.get("active_provider") or "deterministic")
        self._validate_active(active, providers)
        self._state = {"revision": revision, "active_provider": active, "providers": providers}
        return self._state

    def reload(self) -> None:
        with self._lock:
            self._state = None

    def _validate_provider_set(self, providers: list[dict[str, Any]]) -> None:
        ids: set[str] = set()
        names: set[str] = set()
        for row in providers:
            provider_id = str(row.get("id") or "")
            if not PROVIDER_ID_RE.fullmatch(provider_id) or provider_id in RESERVED_PROVIDER_IDS:
                raise ModelSettingsError(400, "invalid_provider_id", f"模型服务 ID 无效：{provider_id}")
            if provider_id in ids:
                raise ModelSettingsError(400, "duplicate_provider_id", f"模型服务 ID 重复：{provider_id}")
            ids.add(provider_id)
            name = str(row.get("name") or "").strip()
            if not name or len(name) > 80:
                raise ModelSettingsError(400, "invalid_provider_name", "模型服务名称必须为 1-80 字符。")
            if name in names:
                raise ModelSettingsError(400, "duplicate_provider_name", f"模型服务名称重复：{name}")
            names.add(name)

    def _validate_active(self, active: str, providers: list[dict[str, Any]]) -> None:
        if active in {"deterministic", "env"}:
            return
        if not any(row["id"] == active for row in providers):
            raise ModelSettingsError(400, "invalid_active_provider", "选择的默认模型服务不存在。")

    def environment_provider(self) -> dict[str, Any] | None:
        base_url = (
            os.environ.get("SPEC2PLAN_LLM_BASE_URL")
            or os.environ.get("SPECFLOW_LLM_BASE_URL")
            or os.environ.get("LLM_BASE_URL")
            or ""
        )
        model = (
            os.environ.get("SPEC2PLAN_LLM_MODEL")
            or os.environ.get("SPECFLOW_LLM_MODEL")
            or os.environ.get("LLM_MODEL")
            or ""
        )
        api_key = (
            os.environ.get("SPEC2PLAN_LLM_API_KEY")
            or os.environ.get("SPECFLOW_LLM_API_KEY")
            or os.environ.get("LLM_API_KEY")
            or ""
        )
        if not base_url.strip() and not model.strip() and not api_key.strip():
            return None
        try:
            normalized = normalize_base_url(base_url)
        except ModelSettingsError:
            return None
        model = model.strip()
        if not model:
            return None
        api_key = api_key.strip()
        if not api_key and not _is_local(normalized):
            return None
        return {
            "id": "env",
            "name": "环境默认",
            "base_url": normalized,
            "model": model,
            "api_key": api_key,
            "json_mode": os.environ.get("LLM_JSON_MODE", "1").strip() not in {"0", "false", "False"},
            "temperature": float(os.environ.get("LLM_TEMPERATURE", "0.2") or 0.2),
            "max_tokens": output_token_limit(int(os.environ.get("LLM_MAX_TOKENS") or 65536)),
            "timeout_seconds": int(os.environ.get("LLM_TIMEOUT", "600") or 600),
        }

    def view(self) -> dict[str, Any]:
        with self._lock:
            state = self._load()
            env = self.environment_provider()
            return {
                "revision": state["revision"],
                "active_provider": state["active_provider"],
                "providers": [self._provider_view(row) for row in state["providers"]],
                "environment": {
                    "configured": env is not None,
                    "model": env["model"] if env else "",
                    "base_url": env["base_url"] if env else "",
                },
                "presets": MODEL_PRESETS,
                "settings_path": str(self.path),
                "key_storage": "AES-256-GCM",
            }

    def resolve(self, provider_id: str | None = None) -> dict[str, Any] | None:
        with self._lock:
            state = self._load()
            target = provider_id if provider_id is not None else state["active_provider"]
            if target in {"", "deterministic"}:
                return None
            if target == "env":
                env = self.environment_provider()
                if env is None:
                    raise ModelSettingsError(
                        409,
                        "model_not_configured",
                        "环境变量 LLM_BASE_URL/LLM_MODEL/LLM_API_KEY 未配置完整。",
                    )
                return env
            row = next((item for item in state["providers"] if item["id"] == target), None)
            if row is None:
                raise ModelSettingsError(409, "model_not_found", f"模型服务 {target} 不存在。")
            return dict(row)

    def save(self, payload: Any) -> dict[str, Any]:
        with self._lock:
            body = _fields(
                payload,
                {"revision", "active_provider", "providers"},
                {"revision", "providers"},
            )
            if not isinstance(body["revision"], int) or body["revision"] < 0:
                raise ModelSettingsError(400, "invalid_revision", "revision 必须是非负整数。")
            state = self._load()
            if body["revision"] != state["revision"]:
                raise ModelSettingsError(
                    409,
                    "settings_conflict",
                    "模型配置已被其他页面修改，请刷新后重试。",
                )
            rows = body["providers"]
            if not isinstance(rows, list) or len(rows) > MAX_PROVIDERS:
                raise ModelSettingsError(400, "invalid_providers", f"最多配置 {MAX_PROVIDERS} 个模型服务。")
            previous = {row["id"]: row for row in state["providers"]}
            providers: list[dict[str, Any]] = []
            for raw in rows:
                row = _fields(
                    raw,
                    {
                        "id",
                        "name",
                        "base_url",
                        "model",
                        "api_key",
                        "clear_key",
                        "json_mode",
                        "temperature",
                        "max_tokens",
                        "timeout_seconds",
                    },
                    {"id", "name", "base_url", "model"},
                )
                provider_id = _clean_text(row["id"], "id", maximum=64)
                if not PROVIDER_ID_RE.fullmatch(provider_id) or provider_id in RESERVED_PROVIDER_IDS:
                    raise ModelSettingsError(400, "invalid_provider_id", f"模型服务 ID 无效：{provider_id}")
                name = _clean_text(row["name"], "name", maximum=80)
                base_url = normalize_base_url(row["base_url"])
                model = _clean_text(row["model"], "model", maximum=200)
                json_mode = bool(row.get("json_mode", True))
                try:
                    temperature = float(row.get("temperature", 0.2))
                    max_tokens = int(row.get("max_tokens", DEFAULT_PROVIDER_MAX_TOKENS))
                    timeout_seconds = int(row.get("timeout_seconds", DEFAULT_PROVIDER_TIMEOUT_SECONDS))
                except (TypeError, ValueError) as exc:
                    raise ModelSettingsError(400, "invalid_model_options", "模型参数必须是数字。") from exc
                if not 0.0 <= temperature <= 2.0 or not 1 <= max_tokens <= MAX_OUTPUT_TOKENS:
                    raise ModelSettingsError(400, "invalid_model_options", "temperature 或 max_tokens 超出范围。")
                if not 5 <= timeout_seconds <= 600:
                    raise ModelSettingsError(400, "invalid_model_options", "timeout_seconds 必须在 5-600 之间。")
                old = previous.get(provider_id)
                api_key = ""
                if row.get("clear_key"):
                    api_key = ""
                else:
                    supplied = row.get("api_key")
                    if supplied is not None and not isinstance(supplied, str):
                        raise ModelSettingsError(400, "invalid_api_key", "api_key 必须是字符串。")
                    supplied = (supplied or "").strip()
                    if len(supplied) > 4096:
                        raise ModelSettingsError(400, "api_key_too_long", "API Key 超过 4096 字符。")
                    api_key = supplied or (old["api_key"] if old else "")
                if not api_key and not _is_local(base_url):
                    raise ModelSettingsError(400, "missing_api_key", f"远程模型服务 {name} 必须填写 API Key。")
                providers.append(
                    {
                        "id": provider_id,
                        "name": name,
                        "base_url": base_url,
                        "model": model,
                        "api_key": api_key,
                        "json_mode": json_mode,
                        "temperature": temperature,
                        "max_tokens": max_tokens,
                        "timeout_seconds": timeout_seconds,
                    }
                )
            self._validate_provider_set(providers)
            active = str(body.get("active_provider") or state["active_provider"] or "deterministic")
            self._validate_active(active, providers)
            next_state = {
                "revision": state["revision"] + 1,
                "active_provider": active,
                "providers": providers,
            }
            records = [self._provider_record(row) for row in providers]
            envelope = {
                "format": FORMAT,
                "revision": next_state["revision"],
                "active_provider": active,
                "providers": records,
            }
            self._ensure_directory()
            temp = self.path.with_name(f".model-settings-{secrets.token_hex(8)}.tmp")
            try:
                temp.write_text(json.dumps(envelope, ensure_ascii=False, indent=2), encoding="utf-8")
                os.chmod(temp, 0o600)
                os.replace(temp, self.path)
            except OSError as exc:
                temp.unlink(missing_ok=True)
                raise ModelSettingsError(500, "settings_write_failed", f"模型配置写入失败：{exc}") from exc
            self._state = next_state
            return self.view()

    def test_connection(self, payload: Any) -> dict[str, Any]:
        with self._lock:
            body = payload if isinstance(payload, dict) else {}
            provider_id = str(body.get("provider_id") or "").strip()
            if provider_id and not body.get("base_url") and not body.get("model"):
                provider = self.resolve(provider_id)
            else:
                existing = None
                if provider_id:
                    try:
                        existing = self.resolve(provider_id)
                    except ModelSettingsError:
                        existing = None
                base_url = body.get("base_url") or (existing or {}).get("base_url") or ""
                model = body.get("model") or (existing or {}).get("model") or ""
                supplied = body.get("api_key")
                if supplied is not None and not isinstance(supplied, str):
                    raise ModelSettingsError(400, "invalid_api_key", "api_key 必须是字符串。")
                api_key = (supplied or "").strip() or (existing or {}).get("api_key", "")
                if body.get("clear_key"):
                    api_key = ""
                provider = {
                    "base_url": normalize_base_url(base_url),
                    "model": _clean_text(model, "model", maximum=200),
                    "api_key": api_key,
                    "json_mode": bool(body.get("json_mode", (existing or {}).get("json_mode", True))),
                    "timeout_seconds": 30,
                }
                if not provider["api_key"] and not _is_local(provider["base_url"]):
                    raise ModelSettingsError(400, "missing_api_key", "远程模型服务必须填写 API Key。")
            if provider is None:
                raise ModelSettingsError(
                    409,
                    "model_not_configured",
                    "未选择可用的模型服务；请先在 /api/v1/model-providers 配置模型服务。",
                )
            try:
                response = chat_completion(
                    provider,
                    [{"role": "user", "content": "Reply with exactly OK. Do not explain."}],
                    max_tokens=16,
                    temperature=0,
                    json_mode=False,
                    timeout_seconds=30,
                )
                reply = response["content"].strip().replace("\n", " ")[:60] or "OK"
                return {
                    "ok": True,
                    "model": provider["model"],
                    "latency_ms": response["latency_ms"],
                    "reply_preview": reply,
                    "usage": response["usage"],
                }
            except LLMError as exc:
                return {
                    "ok": False,
                    "model": provider["model"],
                    "latency_ms": None,
                    "error": exc.message,
                }
