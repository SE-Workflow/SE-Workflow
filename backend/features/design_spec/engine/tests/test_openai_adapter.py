import asyncio
import json

import httpx
import pytest

from idea2req import model
from idea2req.config import ModelSettings
from idea2req.schemas import GateAssessment, NonfunctionalRequirementContent, SpecPoints


@pytest.mark.parametrize(("model_name", "base_url", "thinking_budget", "use_budget", "json_mode", "compact"), [
    ("local-fixture", "https://fixture.invalid/v1", 768, False, True, False),
    ("deepseek-ai/DeepSeek-V4.1-Flash", "https://api.siliconflow.cn/v1", None, False, False, False),
    ("deepseek-ai/DeepSeek-V4.1-Flash", "https://api.siliconflow.cn/v1", 768, True, False, False),
    ("deepseek-ai/DeepSeek-V4.1-Flash", "https://api.siliconflow.cn/v1", 768, True, True, False),
    ("local-fixture", "https://fixture.invalid/v1", 768, False, True, True),
    ("deepseek-ai/DeepSeek-V4.1-Flash", "https://api.siliconflow.cn/v1", 768, True, True, True),
])
def test_openai_compatible_adapter_uses_autogen_against_http_fixture(
    monkeypatch, model_name, base_url, thinking_budget, use_budget, json_mode, compact,
):
    monkeypatch.setenv("MODEL_API_KEY", "test-adapter")
    factory = model.OpenAIChatCompletionClient
    requests = []
    events = []
    truncated_reply = '{"errors":["fixture-incomplete-answer'
    data = {"sample": "test"}
    if compact:
        data = {"checks": [{"check_id": "DEC-003/A#1", "kind": "decision", "decision_id": "DEC-003"}],
                "section_evidence": {"A.goals": [{"E001": "面向学生"}]}}

    def local_fixture(request):
        body = json.loads(request.content)
        requests.append(body)
        truncated = json_mode and len(requests) == 1
        return httpx.Response(200, json={
            "id": "chatcmpl-fixture", "object": "chat.completion", "created": 0, "model": body["model"],
            "choices": [{"index": 0, "message": {"role": "assistant",
                                               "content": truncated_reply if truncated else '{"errors":[]}',
                                               "reasoning_content": "核对对应章节"},
                         "finish_reason": "length" if truncated else "stop"}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 5, "total_tokens": 25},
        })

    async def run():
        def load_client(**options):
            transport = httpx.MockTransport(local_fixture)
            return factory(**options, http_client=httpx.AsyncClient(transport=transport))  # type: ignore[call-arg]

        monkeypatch.setattr(model, "OpenAIChatCompletionClient", load_client)
        config = ModelSettings(name=model_name, base_url=base_url, retries=1, retry_delay_seconds=0)
        client = model.make_openai_client(config)
        try:
            output = await model.ModelGateway(client, config).ask(
                "technical_expert", "solution_mapping", data,
                GateAssessment, on_call=events.append, thinking_budget=thinking_budget, json_mode=json_mode)
            assert output.errors == [] and events[0]["prompt_tokens"] == 20
        finally:
            await client.close()

    asyncio.run(run())
    assert requests[0]["model"] == model_name
    assert json.loads(requests[0]["messages"][-1]["content"])["data"] == data
    if use_budget:
        assert requests[0]["enable_thinking"] is True
        assert requests[0]["thinking_budget"] == 768
    else:
        assert "enable_thinking" not in requests[0]
        assert "thinking_budget" not in requests[0]
    if use_budget or compact:
        assert requests[0]["max_tokens"] == 1024
    else:
        assert "max_tokens" not in requests[0]
    if compact:
        assert events[0]["check_id"] == "DEC-003/A#1"
    if json_mode and use_budget:
        assert all(request["response_format"] == {"type": "json_object"} for request in requests)
    else:
        assert all("response_format" not in request for request in requests)
    if json_mode:
        retry = json.loads(requests[1]["messages"][-1]["content"])
        assert events[0]["outcome"] == "invalid" and events[0]["finish_reason"] == "length"
        assert "输出上限" in events[0]["error"] and retry["correction"] == events[0]["error"]
        assert "fixture-incomplete-answer" not in str(events)
        assert events[1]["finish_reason"] == "stop"


@pytest.mark.parametrize("finish_reason", ["stop", "length"])
def test_requirement_format_failure_retries_as_validated_fields(monkeypatch, finish_reason):
    monkeypatch.setenv("MODEL_API_KEY", "test-adapter")
    factory = model.OpenAIChatCompletionClient
    requests = []
    events = []
    replies = [
        (finish_reason, "{description: 'fixture-incomplete-answer'"),
        ("stop", "description: 离线保存检查结果\npriority: P0\ncategory: reliability"),
        ("stop", "description: 离线保存检查结果\npriority: P0\ncategory: reliability\n"
                 "acceptance: 在离线时提交检查记录\nacceptance：重启后核对已提交记录"),
    ]

    def local_fixture(request):
        body = json.loads(request.content)
        reason, content = replies[len(requests)]
        requests.append(body)
        return httpx.Response(200, json={
            "id": "chatcmpl-fixture", "object": "chat.completion", "created": 0, "model": body["model"],
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": reason}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 5, "total_tokens": 25},
        })

    def load_client(**options):
        return factory(**options, http_client=httpx.AsyncClient(transport=httpx.MockTransport(local_fixture)))  # type: ignore[call-arg]

    monkeypatch.setattr(model, "OpenAIChatCompletionClient", load_client)
    settings = ModelSettings(name="deepseek-ai/DeepSeek-V4.1-Flash", base_url="https://api.siliconflow.cn/v1",
                             retries=2, retry_delay_seconds=0)

    async def run():
        client = model.make_openai_client(settings)
        try:
            return await model.ModelGateway(client, settings).ask(
                "requirements_engineer", "requirements", {"item": {"name": "离线记录"}},
                NonfunctionalRequirementContent, on_call=events.append, thinking_budget=768, max_tokens=3072,
                json_mode=True, ignore_extra_fields=True, retry_as_fields=True,
            )
        finally:
            await client.close()

    result = asyncio.run(run())
    assert result.acceptance == ["在离线时提交检查记录", "重启后核对已提交记录"]
    assert [call["outcome"] for call in events] == ["invalid", "invalid", "ok"]
    assert [call["response_format"] for call in events] == ["json", "fields", "fields"]
    assert requests[0]["response_format"] == {"type": "json_object"} and requests[0]["thinking_budget"] == 768
    assert all(request["response_format"] == {"type": "text"} and request["enable_thinking"] is False
               for request in requests[1:])
    last_task = json.loads(requests[2]["messages"][-1]["content"])
    assert "acceptance" in last_task["correction"] and "fixture-incomplete-answer" not in str(events)


def test_point_list_chapter_uses_text_format_and_preserves_schema_validation(monkeypatch):
    monkeypatch.setenv("MODEL_API_KEY", "test-adapter")
    factory = model.OpenAIChatCompletionClient
    requests = []
    events = []
    points = ["仅面向单所高校部署", "日志字段以校方书面确认为准"]

    def endpoint(request):
        body = json.loads(request.content)
        requests.append(body)
        content = "items：" if len(requests) == 1 else f"items: {points[0]}\nitems：{points[1]}"
        return httpx.Response(200, json={
            "id": "fixture-points", "object": "chat.completion", "created": 0, "model": body["model"],
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 5, "total_tokens": 25},
        })

    def load_client(**options):
        return factory(**options, http_client=httpx.AsyncClient(transport=httpx.MockTransport(endpoint)))  # type: ignore[call-arg]

    monkeypatch.setattr(model, "OpenAIChatCompletionClient", load_client)
    settings = ModelSettings(name="deepseek-ai/DeepSeek-V4.1-Flash", base_url="https://api.siliconflow.cn/v1",
                             retries=1, retry_delay_seconds=0)

    async def run():
        client = model.make_openai_client(settings)
        try:
            return await model.ModelGateway(client, settings).ask(
                "requirements_engineer", "requirements_chapter", {"part": "constraints"}, SpecPoints,
                on_call=events.append, thinking_budget=512, max_tokens=3072, json_mode=True, fields_first=True,
            )
        finally:
            await client.close()

    assert asyncio.run(run()).items == points
    assert [event["outcome"] for event in events] == ["invalid", "ok"]
    assert all(event["part"] == "constraints" and event["response_format"] == "fields" for event in events)
    for request in requests:
        assert request["response_format"] == {"type": "text"} and request["enable_thinking"] is False
        assert "items: 一项内容" in request["messages"][0]["content"]
