"""真实任务执行器适配层。

默认是模拟执行；当 ``EXECUTION_BACKEND=http`` 时，``HttpTaskExecutor`` 会把
单个任务 POST 给外部 Agent 执行服务，并把响应规范化为执行运行时认识的
``summary / output / checks / artifacts / error / needs_human`` 结构。

外部服务契约（建议）：

请求::

    {
      "run_id": "…",
      "plan_id": "…",
      "requirement": "…",
      "task": {
        "id": "T01", "name": "…", "description": "…",
        "acceptance": "…", "agent": "pm", "agent_name": "PM Agent"
      },
      "context": {
        "upstream_results": {"T00": {...}},
        "m5": {...}  # 可选：M5 发布任务的任务输入、交付物、需求/验收引文与交接
      }
    }

响应::

    {
      "summary": "…",
      "output": "…",
      "artifacts": ["outputs/T01.md"],
      "checks": [{"item": "…", "passed": true}],
      "error": null,
      "needs_human": false,
      "duration_ms": 1234
    }
"""

from __future__ import annotations

from typing import Any, Protocol

import requests

# 只把这些字段发给执行服务，避免把页面内部状态/大字段带出去。
_TASK_FIELDS = (
    "id",
    "name",
    "description",
    "acceptance",
    "agent",
    "agent_name",
    "priority",
    "module",
    "effort",
)


class ExecutorError(RuntimeError):
    """执行器调用失败，消息应可直接展示给用户。"""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status

    def __str__(self) -> str:
        return self.message


class TaskExecutor(Protocol):
    def execute(self, task: dict, context: dict) -> dict:
        """执行一个任务，返回规范化结果。"""
        ...


def normalize_result(data: Any) -> dict:
    """把外部服务响应收敛成运行时使用的结构。"""
    if not isinstance(data, dict):
        raise ExecutorError("执行服务返回的不是 JSON 对象")

    raw_checks = data.get("checks")
    checks: list[dict] = []
    if isinstance(raw_checks, list):
        for item in raw_checks:
            if isinstance(item, dict):
                checks.append(
                    {
                        "item": str(item.get("item") or item.get("name") or "验收项"),
                        "passed": bool(item.get("passed")),
                        "error": str(item.get("error") or ""),
                    }
                )
            elif item:
                checks.append({"item": str(item), "passed": True, "error": ""})

    raw_artifacts = data.get("artifacts")
    artifacts = [str(item) for item in raw_artifacts] if isinstance(raw_artifacts, list) else []

    error = data.get("error")
    return {
        "summary": str(data.get("summary") or ""),
        "output": str(data.get("output") or ""),
        "artifacts": artifacts,
        "checks": checks,
        "error": str(error) if error else "",
        "needs_human": bool(data.get("needs_human")),
        "agent": str(data.get("agent") or ""),
        "duration_ms": int(data.get("duration_ms") or 0),
    }


class HttpTaskExecutor:
    """把单个任务交给外部 HTTP Agent 执行服务。"""

    def __init__(
        self,
        endpoint: str,
        *,
        api_key: str = "",
        timeout: float = 300.0,
    ) -> None:
        self.endpoint = (endpoint or "").strip().rstrip("/")
        self.api_key = (api_key or "").strip()
        self.timeout = timeout

    def execute(self, task: dict, context: dict) -> dict:
        if not self.endpoint:
            raise ExecutorError("未配置 EXECUTION_ENDPOINT，无法调用真实执行服务")

        request_context = {"upstream_results": context.get("upstream_results", {})}
        m5_context = context.get("m5")
        if not isinstance(m5_context, dict):
            m5_context = task.get("m5")
        if isinstance(m5_context, dict) and m5_context:
            request_context["m5"] = m5_context
        payload = {
            "run_id": context.get("run_id", ""),
            "plan_id": context.get("plan_id", ""),
            "requirement": context.get("requirement", ""),
            "task": {key: task.get(key) for key in _TASK_FIELDS if key in task},
            "context": request_context,
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        try:
            response = requests.post(
                self.endpoint,
                json=payload,
                headers=headers,
                timeout=self.timeout,
            )
        except requests.Timeout as exc:
            raise ExecutorError(f"执行服务超时（{self.timeout:g} 秒）") from exc
        except requests.RequestException as exc:
            raise ExecutorError(f"无法连接执行服务：{exc}") from exc

        if response.status_code >= 400:
            body = (response.text or "").strip().replace("\n", " ")[:240]
            raise ExecutorError(
                f"执行服务返回 HTTP {response.status_code}" + (f"：{body}" if body else ""),
                status=response.status_code,
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise ExecutorError("执行服务返回的不是合法 JSON") from exc
        return normalize_result(data)
