"""Per-attempt metering shared by coding, verification and final delivery."""
import json
import os
import re

from .coding_agent import AgentError


def add_usage(target, usage):
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        target[key] = target.get(key, 0) + int(usage.get(key) or 0)
    if usage.get("estimated"):
        target["estimated"] = True


def _limit(name, default):
    try:
        value = int(os.getenv(name, ""))
    except ValueError:
        return default
    return value if value > 0 else default


class MeteredModel:
    def __init__(self, client, task_used, run_used):
        self.client = client
        self.settings = client.settings
        self.usage = {}
        self.task_used = task_used
        self.run_used = run_used
        self.task_limit = _limit("AGENT_TASK_TOKEN_BUDGET", 250000)
        self.run_limit = _limit("AGENT_RUN_TOKEN_BUDGET", 1500000)
        self.blocked = ""
        self.ratio = 0.0

    def chat(self, messages, **kwargs):
        spent = self.usage.get("total_tokens", 0)
        remaining = min(self.task_limit - self.task_used, self.run_limit - self.run_used) - spent
        content = json.dumps([messages, kwargs.get("tools")], ensure_ascii=False)
        ascii_size = len(re.findall(r"[\x00-\x7f]", content))
        # Conservative first estimate, then use the largest observed density.
        reserve = int(max(len(content) * self.ratio, len(content) - ascii_size + ascii_size / 3) * 1.15) + 32
        if remaining <= reserve:
            self.blocked = "任务或运行 Token 预算已用尽，请核对累计用量后调整预算。"
            raise AgentError(self.blocked)
        kwargs["max_tokens"] = min(kwargs["max_tokens"], remaining - reserve)
        result = self.client.chat(messages, **kwargs)
        usage = dict(result.usage or {})
        self.ratio = max(self.ratio, (usage.get("prompt_tokens") or 0) / len(content))
        if not usage.get("total_tokens"):
            usage["total_tokens"] = sum(usage.get(k, 0) for k in ("prompt_tokens", "completion_tokens"))
        if not usage["total_tokens"]:
            usage["estimated"] = True
            usage["total_tokens"] = len(json.dumps(
                [messages, kwargs.get("tools"), result.content, result.tool_calls], ensure_ascii=False
            ))
        add_usage(self.usage, usage)
        return result
