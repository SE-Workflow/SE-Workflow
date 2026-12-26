"""平台页面控制台门禁：用真实 Edge 渲染页面，页面级未捕获异常或资源加载失败直接判失败。

只监听本服务 origin 的控制台输出；浏览器扩展/系统噪声一律忽略。
思路借鉴 Harnessless 的 e2e 控制台错误门禁（仅借鉴设计，无代码拷贝）。
"""
import subprocess
import threading
from pathlib import Path

import pytest
from werkzeug.serving import make_server

from backend.app.main import app

EDGE_CANDIDATES = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)
PAGES = ("/", "/requirements", "/testing")
ERROR_MARKERS = ("Uncaught", "Failed to load resource", "ERROR:CONSOLE")


def _edge_path() -> str | None:
    for candidate in EDGE_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    return None


@pytest.fixture(scope="module")
def base_url():
    edge = _edge_path()
    if edge is None:
        pytest.skip("未找到 Edge，跳过真实渲染门禁")
    server = make_server("127.0.0.1", 0, app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join(timeout=5)


@pytest.mark.parametrize("path", PAGES)
def test_page_has_no_console_errors(base_url, path, tmp_path):
    url = base_url + path
    cmd = [
        _edge_path(),
        "--headless",
        "--disable-gpu",
        "--no-first-run",
        "--disable-extensions",
        f"--user-data-dir={tmp_path / 'edge-profile'}",
        "--enable-logging=stderr",
        "--v=0",
        "--virtual-time-budget=3000",
        "--dump-dom",
        url,
    ]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120
    )
    dom = proc.stdout
    assert "<body" in dom.lower() and len(dom) > 1000, f"{path} 未渲染出页面结构"

    host = base_url.split("//", 1)[1]
    offenders = [
        line.strip()
        for line in proc.stderr.splitlines()
        if "CONSOLE" in line
        and host in line
        and any(marker in line for marker in ERROR_MARKERS)
    ]
    assert not offenders, f"{path} 出现页面级控制台错误：\n" + "\n".join(offenders)