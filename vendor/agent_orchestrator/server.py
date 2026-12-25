"""零第三方依赖的编排计划 HTTP 服务（标准库 http.server 实现）。

提供计划的 REST 风格 CRUD 与健康检查，仓储可在内存 / 文件之间切换：

    GET    /health                 健康检查
    GET    /plans                  列出全部计划 ID
    POST   /plans                  体为 {"plan_id": "...", "plan": {...}}
    GET    /plans/{plan_id}        读取单个计划
    PUT    /plans/{plan_id}        体为完整 plan dict，创建或覆盖
    DELETE /plans/{plan_id}        删除计划

仅依赖标准库，可直接 ``python -m agent_orchestrator.server`` 启动，
也可作为库嵌入：调用 :func:`create_server` 获得 ``ThreadingHTTPServer``。

可选 API Key 鉴权
-----------------
设置环境变量 ``AGENT_ORCHESTRATOR_API_KEY`` 后，除 ``GET /health`` 外的
所有接口都需要携带凭证，请求头支持 ``X-API-Key: <key>`` 或
``Authorization: Bearer <key>``。未设置该环境变量时保持匿名访问，
完全向后兼容。
"""

from __future__ import annotations

import argparse
import hmac
import json
import logging
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Optional
from urllib.parse import unquote, urlparse

from .exceptions import (
    PlanNotFoundError,
    RepositoryError,
    ValidationError,
)
from .models import OrchestrationPlan
from .repository import (
    FilePlanRepository,
    InMemoryPlanRepository,
    PlanRepository,
    validate_plan_id,
)

LOGGER = logging.getLogger(__name__)

# 防止一个超大 Content-Length 把服务拖进无界读取。
MAX_REQUEST_BYTES = 5 * 1024 * 1024


class _PlanRequestHandler(BaseHTTPRequestHandler):
    # 由工厂在实例化时注入 repository 与可选 API Key。
    repository: PlanRepository
    api_key: Optional[str]

    def __init__(
        self,
        repository: PlanRepository,
        api_key: Optional[str] = None,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        self.repository = repository
        self.api_key = api_key or None
        super().__init__(*args, **kwargs)

    # 抑制默认的 stderr 访问日志，改走统一 logger（debug 级别）。
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        LOGGER.debug("%s - %s", self.address_string(), format % args)

    # ------------------------------------------------------------------
    # 响应辅助
    # ------------------------------------------------------------------
    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_no_content(self) -> None:
        self.send_response(204)
        self.end_headers()

    def _send_error(self, status: int, message: str) -> None:
        self._send_json(status, {"error": message})

    def _read_body(self) -> bytes:
        try:
            length = int(self.headers.get("Content-Length", 0) or 0)
        except (TypeError, ValueError) as exc:
            raise ValidationError("Content-Length 不是合法整数") from exc
        if length < 0:
            raise ValidationError("Content-Length 不能为负数")
        if length == 0:
            return b""
        if length > MAX_REQUEST_BYTES:
            raise ValidationError(
                f"请求体过大（{length} 字节，上限 {MAX_REQUEST_BYTES} 字节）"
            )
        return self.rfile.read(length)

    def _parse_plan(self, raw: bytes) -> OrchestrationPlan:
        if not raw:
            raise ValidationError("请求体为空")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValidationError(f"请求体不是合法 JSON：{exc}") from exc
        if not isinstance(data, dict):
            raise ValidationError("计划必须是 JSON 对象")
        return OrchestrationPlan.from_dict(data)

    def _split_path(self) -> list[str]:
        path = urlparse(self.path).path
        return [unquote(segment) for segment in path.split("/") if segment]

    # ------------------------------------------------------------------
    # 鉴权
    # ------------------------------------------------------------------
    def _provided_key(self) -> Optional[str]:
        key = self.headers.get("X-API-Key")
        if key:
            return key
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            return auth[len("Bearer "):].strip()
        return None

    def _is_authorized(self) -> bool:
        # 未配置密钥：匿名模式，直接放行。
        if not self.api_key:
            return True
        provided = self._provided_key()
        if not provided:
            return False
        # 恒定时间比较，避免计时侧信道。
        return hmac.compare_digest(provided, self.api_key)

    def _send_unauthorized(self) -> None:
        body = json.dumps(
            {"error": "未授权：缺少或无效的 API Key"}, ensure_ascii=False
        ).encode("utf-8")
        self.send_response(401)
        self.send_header("WWW-Authenticate", "ApiKey")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ------------------------------------------------------------------
    # 各 HTTP 方法
    # ------------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        segments = self._split_path()
        if segments == ["health"]:
            from . import __version__  # 延迟导入，避免循环依赖

            self._send_json(200, {"status": "ok", "version": __version__})
            return
        if not self._is_authorized():
            self._send_unauthorized()
            return
        if segments == ["plans"]:
            self._send_json(200, {"plans": self.repository.list_ids()})
            return
        if len(segments) == 2 and segments[0] == "plans":
            self._get_plan(segments[1])
            return
        self._send_error(404, "路径不存在")

    def do_POST(self) -> None:  # noqa: N802
        segments = self._split_path()
        if not self._is_authorized():
            self._send_unauthorized()
            return
        if segments != ["plans"]:
            self._send_error(404, "路径不存在")
            return
        try:
            raw = self._read_body()
            envelope = json.loads(raw.decode("utf-8"))
            if not isinstance(envelope, dict):
                raise ValidationError("请求体必须是 JSON 对象")
            if not isinstance(envelope.get("plan"), dict):
                raise ValidationError("plan 必须是 JSON 对象")
            plan_id = str(envelope["plan_id"])
            plan = OrchestrationPlan.from_dict(envelope["plan"])
        except (json.JSONDecodeError, UnicodeDecodeError, KeyError, TypeError,
                ValidationError, ValueError) as exc:
            self._send_error(400, f"无效的请求：{exc}")
            return
        self._save(plan_id, plan)

    def do_PUT(self) -> None:  # noqa: N802
        segments = self._split_path()
        if not self._is_authorized():
            self._send_unauthorized()
            return
        if len(segments) != 2 or segments[0] != "plans":
            self._send_error(404, "路径不存在")
            return
        try:
            plan = self._parse_plan(self._read_body())
        except ValidationError as exc:
            self._send_error(400, exc.message)
            return
        except ValueError as exc:
            self._send_error(400, f"无效的请求：{exc}")
            return
        self._save(segments[1], plan)

    def do_DELETE(self) -> None:  # noqa: N802
        segments = self._split_path()
        if not self._is_authorized():
            self._send_unauthorized()
            return
        if len(segments) != 2 or segments[0] != "plans":
            self._send_error(404, "路径不存在")
            return
        try:
            removed = self.repository.delete(segments[1])
        except RepositoryError as exc:
            self._send_error(400, exc.message)
            return
        if not removed:
            self._send_error(404, f"计划 {segments[1]} 不存在")
            return
        self._send_no_content()

    # ------------------------------------------------------------------
    # 业务分支
    # ------------------------------------------------------------------
    def _get_plan(self, plan_id: str) -> None:
        try:
            validate_plan_id(plan_id)
            plan = self.repository.get(plan_id)
        except PlanNotFoundError:
            self._send_error(404, f"计划 {plan_id} 不存在")
            return
        except RepositoryError as exc:
            self._send_error(400, exc.message)
            return
        self._send_json(200, plan.to_dict())

    def _save(self, plan_id: str, plan: OrchestrationPlan) -> None:
        try:
            self.repository.save(plan, plan_id)
        except RepositoryError as exc:
            self._send_error(400, exc.message)
            return
        self._send_json(200, {"plan_id": plan_id, "saved": True})


def create_server(
    host: str,
    port: int,
    repository: PlanRepository,
    api_key: Optional[str] = None,
) -> ThreadingHTTPServer:
    """构造并绑定一个 HTTP 服务（尚未开始监听）。

    传入非空 ``api_key`` 即开启鉴权；为 ``None`` 时匿名访问。
    """

    def handler_factory(*args: Any, **kwargs: Any) -> _PlanRequestHandler:
        return _PlanRequestHandler(repository, api_key, *args, **kwargs)

    return ThreadingHTTPServer((host, port), handler_factory)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent-orchestrator",
        description="启动编排计划 HTTP 服务（零第三方依赖）。",
    )
    parser.add_argument("--host", default="127.0.0.1", help="监听地址，默认 127.0.0.1")
    parser.add_argument("--port", type=int, default=8000, help="监听端口，默认 8000")
    parser.add_argument(
        "--data-dir", default="data/plans",
        help="文件仓储目录，默认 data/plans",
    )
    parser.add_argument(
        "--in-memory", action="store_true",
        help="使用内存仓储（进程退出即丢失，仅用于演示/测试）",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)
    repository: PlanRepository = (
        InMemoryPlanRepository()
        if args.in_memory
        else FilePlanRepository(args.data_dir)
    )
    api_key = os.environ.get("AGENT_ORCHESTRATOR_API_KEY") or None
    server = create_server(args.host, args.port, repository, api_key=api_key)
    kind = "内存" if args.in_memory else f"文件目录 {args.data_dir}"
    print(f"Agent Orchestrator HTTP 服务已启动（{kind}）")
    print(f"监听地址：http://{args.host}:{args.port}")
    print(
        "已开启 API Key 鉴权（/health 豁免）"
        if api_key
        else "匿名访问（未设置 AGENT_ORCHESTRATOR_API_KEY）"
    )
    print("健康检查：GET /health；计划列表：GET /plans")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在关闭服务……")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
