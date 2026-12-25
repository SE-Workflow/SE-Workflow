"""NFR-001 技术栈约束测试（TC-18 的完整版）。

需求原文：系统必须使用 Flask、SQLite 和原生 HTML、CSS、JavaScript，
不依赖外部服务；不包含账号登录、多人协作、重复提醒、优先级、搜索或排序。

本文件把 NFR-001 拆成 6 组可执行断言，逐条对应验收标准：

| 组 | 断言 | 对应验收口径 |
|---|---|---|
| A | 后端只用 Flask + 标准库 sqlite3，无 ORM / 无扩展 | 「仅使用 Flask、SQLite」 |
| B | 前端只用原生 HTML/CSS/JS，无框架、无构建、无 CDN | 「原生 HTML、CSS、JavaScript」 |
| C | 不依赖外部服务（无出网调用、无第三方域名、无遥测） | 「不依赖外部服务」 |
| D | 不要求登录（无鉴权、无会话、无用户表、无 401/403） | 「不要求登录」 |
| E | 不包含重复提醒、优先级、搜索、排序 | 「不包含…」 |
| F | 不包含多人协作（无用户/成员/共享/分配概念） | 「不包含多人协作」 |

设计原则：**只读工作区源码做静态分析**，不联网、不安装依赖、不修改被测代码。
"""

from __future__ import annotations

import ast
import os
import re
import sys
import unittest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 项目自有源码（不含 tests/ 与 docs/）
APP_PY_FILES = ["app.py", "todo/__init__.py", "todo/db.py", "todo/service.py"]
FRONTEND_FILES = ["templates/index.html", "static/app.js", "static/app.css"]
ALL_SOURCE_FILES = APP_PY_FILES + FRONTEND_FILES

# 允许的第三方顶层模块：只有 Flask（其余必须是标准库或项目自身模块）。
# werkzeug 是 Flask 自身的传递依赖（Flask 的 WSGI/异常基类），不是额外引入的库：
# 它随 Flask 一起安装，requirements.txt 仍只声明 Flask 一行。
ALLOWED_THIRD_PARTY = {"flask", "werkzeug"}
PROJECT_MODULES = {"todo", "app"}

# 明确禁止的依赖（ORM / 鉴权 / 调度 / 外部服务客户端 / 前端框架）
FORBIDDEN_MODULES = {
    "sqlalchemy", "flask_sqlalchemy", "peewee", "pymongo", "redis", "psycopg2",
    "pymysql", "flask_login", "flask_cors", "flask_restful", "flask_httpauth",
    "apscheduler", "celery", "rq", "requests", "httpx", "urllib3", "boto3",
    "smtplib", "flask_mail", "jwt", "itsdangerous",
}

# 明确禁止的前端框架 / 构建产物
FORBIDDEN_FRONTEND = [
    "react", "vue", "angular", "svelte", "jquery", "bootstrap", "tailwind",
    "webpack", "vite", "node_modules", "package.json", "npm ", "yarn ",
]


def read(rel_path: str) -> str:
    with open(os.path.join(BASE_DIR, rel_path), encoding="utf-8") as fh:
        return fh.read()


def strip_js_comments(source: str) -> str:
    """去掉 JS 注释，避免注释里的说明文字被误判为功能实现。"""
    source = re.sub(r"/\*.*?\*/", " ", source, flags=re.S)
    source = re.sub(r"(?m)^\s*//.*$", " ", source)
    return source


def strip_py_comments(source: str) -> str:
    """去掉 Python 注释与文档字符串，只保留可执行代码。"""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                node.body = body[1:] or [ast.Pass()]
    return ast.unparse(tree)


def strip_html_comments(source: str) -> str:
    return re.sub(r"<!--.*?-->", " ", source, flags=re.S)


def strip_css_comments(source: str) -> str:
    return re.sub(r"/\*.*?\*/", " ", source, flags=re.S)


def code_only(rel_path: str) -> str:
    """返回去掉注释/文档字符串后的可执行代码文本。"""
    source = read(rel_path)
    if rel_path.endswith(".py"):
        return strip_py_comments(source)
    if rel_path.endswith(".js"):
        return strip_js_comments(source)
    if rel_path.endswith(".html"):
        return strip_html_comments(source)
    if rel_path.endswith(".css"):
        return strip_css_comments(source)
    return source


def imported_top_level_modules(rel_path: str) -> set[str]:
    """解析 Python 文件的顶层 import 模块名（含函数内 import）。"""
    tree = ast.parse(read(rel_path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:  # 相对导入（项目内部）
                continue
            if node.module:
                names.add(node.module.split(".")[0])
    return names


# ==========================================================================
# A. 后端技术栈：Flask + 标准库 sqlite3，无 ORM、无扩展
# ==========================================================================
class BackendStackTests(unittest.TestCase):
    """NFR-001：后端仅使用 Flask 与 SQLite（Python 标准库 sqlite3）。"""

    def test_requirements_txt_only_lists_flask(self):
        lines = [
            line.strip()
            for line in read("requirements.txt").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        self.assertEqual(len(lines), 1, f"requirements.txt 只应声明 Flask，实际：{lines}")
        self.assertTrue(lines[0].lower().startswith("flask"), lines[0])

    def test_no_forbidden_third_party_imports(self):
        for rel in APP_PY_FILES:
            mods = imported_top_level_modules(rel)
            bad = sorted(mods & FORBIDDEN_MODULES)
            self.assertEqual(bad, [], f"{rel} 引入了被禁止的依赖：{bad}")

    def test_all_imports_are_flask_stdlib_or_project(self):
        stdlib = set(sys.stdlib_module_names)
        for rel in APP_PY_FILES:
            mods = imported_top_level_modules(rel)
            unknown = sorted(
                m for m in mods
                if m not in stdlib and m not in ALLOWED_THIRD_PARTY and m not in PROJECT_MODULES
            )
            self.assertEqual(unknown, [], f"{rel} 引入了非 Flask 的第三方依赖：{unknown}")

    def test_sqlite_is_used_via_stdlib(self):
        """SQLite 通过标准库 sqlite3 使用，不引入 ORM。"""
        self.assertIn("sqlite3", imported_top_level_modules("todo/db.py"))
        self.assertIn("sqlite3", imported_top_level_modules("todo/service.py"))
        for rel in APP_PY_FILES:
            code = code_only(rel)
            for orm in ["sqlalchemy", "SQLAlchemy", "peewee", "Model.objects"]:
                self.assertNotIn(orm, code, f"{rel} 不应使用 ORM：{orm}")

    def test_flask_is_the_only_web_framework(self):
        code = code_only("app.py")
        self.assertIn("from flask import", code)
        for other in ["fastapi", "django", "bottle", "tornado", "aiohttp", "starlette"]:
            self.assertNotIn(other, code, f"app.py 不应使用其他 Web 框架：{other}")

    def test_no_orm_or_migration_tooling_files(self):
        for name in ["alembic.ini", "migrations", "models.py", "package.json", "webpack.config.js"]:
            self.assertFalse(
                os.path.exists(os.path.join(BASE_DIR, name)),
                f"不应存在 {name}（NFR-001 要求零构建、无 ORM）",
            )


# ==========================================================================
# B. 前端技术栈：原生 HTML / CSS / JavaScript
# ==========================================================================
class FrontendStackTests(unittest.TestCase):
    """NFR-001：前端为原生 HTML、CSS、JavaScript，无框架、无构建步骤。"""

    def test_html_uses_native_doctype_and_no_framework_markup(self):
        html = code_only("templates/index.html")
        self.assertIn("<!DOCTYPE html>", read("templates/index.html"))
        for token in ["ng-app", "v-if", "v-for", "data-reactroot", "jsx", "{{#each"]:
            self.assertNotIn(token, html, f"index.html 不应包含框架语法：{token}")

    def test_html_loads_only_local_static_assets(self):
        html = read("templates/index.html")
        refs = re.findall(r'(?:src|href)="([^"]+)"', html)
        self.assertTrue(refs, "页面应引用本地静态资源")
        for ref in refs:
            self.assertTrue(
                ref.startswith("/static/"),
                f"页面资源必须来自本地 /static/，实际：{ref}",
            )

    def test_js_is_plain_script_without_modules_or_frameworks(self):
        js = code_only("static/app.js")
        self.assertNotIn("import ", js, "app.js 不应使用 ES module 导入")
        self.assertNotIn("require(", js, "app.js 不应使用 CommonJS require")
        for fw in FORBIDDEN_FRONTEND:
            self.assertNotIn(fw, js.lower(), f"app.js 不应使用前端框架/构建工具：{fw}")

    def test_js_uses_native_dom_and_fetch_apis(self):
        js = code_only("static/app.js")
        for api in ["document.createElement", "addEventListener", "fetch(", "JSON.stringify"]:
            self.assertIn(api, js, f"app.js 应使用原生 API：{api}")

    def test_css_is_plain_without_preprocessors(self):
        css = code_only("static/app.css")
        for token in ["@import", "scss", "less", "$", "@tailwind", "@apply"]:
            self.assertNotIn(token, css, f"app.css 不应使用预处理器/外部样式：{token}")

    def test_no_frontend_build_tooling_in_repo(self):
        for name in ["package.json", "package-lock.json", "node_modules", "yarn.lock",
                     "vite.config.js", "webpack.config.js", "tsconfig.json"]:
            self.assertFalse(
                os.path.exists(os.path.join(BASE_DIR, name)),
                f"不应存在前端构建产物/配置：{name}",
            )

    def test_page_served_by_flask_without_build_step(self):
        """页面由 Flask 直接渲染，静态资源由 Flask 直接提供（无构建步骤）。"""
        from tests.support import AppTestCase

        case = AppTestCase("run")
        case.setUp()
        try:
            res = case.client.get("/")
            self.assertEqual(res.status_code, 200)
            html = res.get_data(as_text=True)
            res.close()
            self.assertIn("/static/app.js", html)
            self.assertIn("/static/app.css", html)
            for path in ["/static/app.js", "/static/app.css"]:
                asset = case.client.get(path)
                self.assertEqual(asset.status_code, 200, path)
                asset.close()
        finally:
            case.tearDown()


# ==========================================================================
# C. 不依赖外部服务
# ==========================================================================
class NoExternalServiceTests(unittest.TestCase):
    """NFR-001：不依赖外部服务（无出网调用、无第三方域名、无遥测）。"""

    def test_no_external_urls_in_source(self):
        """源码中不得出现指向外部主机的 URL。

        允许本机回环地址（``127.0.0.1`` / ``localhost`` / ``[::1]``）——那是应用
        自身的固定访问地址（FR-004），不是外部服务依赖。
        """
        pattern = re.compile(r"https?://(?!(?:127\.0\.0\.1|localhost|\[::1\]))", re.I)
        for rel in ALL_SOURCE_FILES:
            match = pattern.search(read(rel))
            self.assertIsNone(
                match,
                f"{rel} 不应出现外部 URL（NFR-001 / TC-18）：{match.group(0) if match else ''}",
            )

    def test_no_outbound_network_calls_in_backend(self):
        for rel in APP_PY_FILES:
            code = code_only(rel)
            for call in ["requests.", "httpx.", "urllib.request", "urlopen", "socket.",
                         "smtplib", "boto3", "redis."]:
                self.assertNotIn(call, code, f"{rel} 不应发起外部调用：{call}")

    def test_no_outbound_network_calls_in_frontend(self):
        js = code_only("static/app.js")
        for call in ["XMLHttpRequest", "WebSocket", "EventSource", "navigator.sendBeacon"]:
            self.assertNotIn(call, js, f"app.js 不应使用外部通道：{call}")
        # 所有 fetch 目标必须是同源相对路径
        targets = re.findall(r"fetch\(\s*([^,)]+)", js)
        self.assertTrue(targets, "app.js 应通过 fetch 访问同源接口")
        for target in targets:
            self.assertNotIn("http", target, f"fetch 目标必须同源：{target}")

    def test_no_telemetry_or_analytics(self):
        for rel in ALL_SOURCE_FILES:
            code = code_only(rel).lower()
            for token in ["google-analytics", "gtag(", "sentry", "mixpanel", "segment.io"]:
                self.assertNotIn(token, code, f"{rel} 不应包含遥测：{token}")

    def test_no_external_service_dependency_at_runtime(self):
        """运行期不依赖外部服务：应用可在无网络环境下完成一次完整读写。"""
        from tests.support import AppTestCase

        case = AppTestCase("run")
        case.setUp()
        try:
            task = case.create_task_ok(title="离线可用", note="本地 SQLite")
            res = case.client.patch(
                f"/api/tasks/{task['id']}/completion", json={"completed": True}
            )
            self.assertEqual(res.status_code, 200)
            res.close()
            listed = case.client.get("/api/tasks").get_json()["data"]
            self.assertEqual(listed[0]["completed"], True)
        finally:
            case.tearDown()

    def test_no_external_service_configuration(self):
        """不存在指向外部服务的配置项（数据库连接串、邮件、推送网关等）。"""
        for rel in APP_PY_FILES:
            code = code_only(rel)
            for token in ["SMTP", "MAIL_SERVER", "DATABASE_URL", "REDIS_URL", "PUSH_URL"]:
                self.assertNotIn(token, code, f"{rel} 不应包含外部服务配置：{token}")

    def test_only_loopback_host_is_used(self):
        """服务只绑定回环地址，不对外暴露（无外部服务依赖，ADR-07）。

        断言口径（行为优先，不依赖源码字面量）：
        1. 模块默认值锁定回环地址与 5050 端口；
        2. ``resolve_host()`` 在无环境变量时返回回环地址；
        3. 任何非回环的 ``TODO_HOST`` 取值都被拒绝（抛 ValueError），
           即无法通过环境变量把服务暴露到对外网卡；
        4. 源码中不出现对外绑定地址 ``0.0.0.0``。
        """
        import app as app_module

        self.assertEqual(app_module.DEFAULT_HOST, "127.0.0.1")
        self.assertEqual(app_module.DEFAULT_PORT, 5050)

        old = os.environ.pop("TODO_HOST", None)
        try:
            self.assertEqual(app_module.resolve_host(), "127.0.0.1")
            for bad_host in ["0.0.0.0", "192.168.1.10", "example.local", "::"]:
                os.environ["TODO_HOST"] = bad_host
                with self.assertRaises(ValueError, msg=f"TODO_HOST={bad_host} 应被拒绝"):
                    app_module.resolve_host()
            # 回环取值允许（仅测试/排障用）
            os.environ["TODO_HOST"] = "127.0.0.1"
            self.assertEqual(app_module.resolve_host(), "127.0.0.1")
        finally:
            if old is None:
                os.environ.pop("TODO_HOST", None)
            else:
                os.environ["TODO_HOST"] = old

        code = code_only("app.py")
        self.assertNotIn("0.0.0.0", code, "不得绑定 0.0.0.0")


# ==========================================================================
# D. 不要求登录（无鉴权、无会话、无用户）
# ==========================================================================
class NoLoginTests(unittest.TestCase):
    """NFR-001：不包含账号登录（无鉴权、无会话、无用户表）。"""

    def test_no_auth_related_imports(self):
        for rel in APP_PY_FILES:
            mods = imported_top_level_modules(rel)
            for mod in ["flask_login", "flask_httpauth", "jwt", "werkzeug.security"]:
                self.assertNotIn(mod, mods, f"{rel} 不应引入鉴权模块：{mod}")

    def test_no_session_or_login_routes(self):
        code = code_only("app.py")
        for token in ["session", "login", "logout", "signin", "signup", "register",
                      "password", "authenticate", "current_user"]:
            self.assertNotIn(token, code.lower(), f"app.py 不应包含登录/会话逻辑：{token}")

    def test_no_auth_status_codes_or_headers(self):
        code = code_only("app.py")
        for token in ["401", "403", "WWW-Authenticate", "Authorization", "Set-Cookie"]:
            self.assertNotIn(token, code, f"app.py 不应返回鉴权相关状态/头：{token}")

    def test_no_auth_related_error_codes(self):
        """错误码表中不存在鉴权类错误码（UNAUTHORIZED / FORBIDDEN）。"""
        code = code_only("app.py") + code_only("todo/service.py")
        for token in ["UNAUTHORIZED", "FORBIDDEN", "AUTH_REQUIRED", "LOGIN_REQUIRED"]:
            self.assertNotIn(token, code, f"不应存在鉴权错误码：{token}")

    def test_no_auth_related_error_codes_in_contract(self):
        """契约文档的错误码表同样不含鉴权类错误码（与实现一致）。"""
        contract = read("docs/design/02-api-contract.md")
        for token in ["UNAUTHORIZED", "FORBIDDEN"]:
            self.assertNotIn(token, contract, f"契约不应定义鉴权错误码：{token}")

    def test_no_user_table_in_schema(self):
        schema = read("todo/schema.sql").lower()
        for token in ["user", "account", "session", "token", "password", "role"]:
            self.assertNotIn(token, schema, f"schema.sql 不应包含用户/会话表或字段：{token}")

    def test_no_login_ui_in_page(self):
        html = code_only("templates/index.html").lower()
        for token in ["登录", "注册", "密码", "账号", "logout", "login"]:
            self.assertNotIn(token, html, f"页面不应出现登录相关界面：{token}")

    def test_no_login_ui_in_script(self):
        js = code_only("static/app.js").lower()
        for token in ["登录", "注册", "密码", "账号", "logout", "login"]:
            self.assertNotIn(token, js, f"app.js 不应出现登录相关逻辑：{token}")

    def test_api_is_reachable_without_credentials(self):
        """接口无需任何凭据即可访问（无 401/403）。"""
        from tests.support import AppTestCase  # 延迟导入，避免循环依赖

        case = AppTestCase("run")
        case.setUp()
        try:
            res = case.client.get("/api/tasks")
            self.assertEqual(res.status_code, 200)
            res.close()
            res = case.client.post("/api/tasks", json={"title": "无需登录"})
            self.assertEqual(res.status_code, 201)
            res.close()
        finally:
            case.tearDown()

    def test_no_authorization_header_required(self):
        """不带任何 Authorization 头也能完成写操作（无鉴权）。"""
        from tests.support import AppTestCase

        case = AppTestCase("run")
        case.setUp()
        try:
            res = case.client.post(
                "/api/tasks",
                json={"title": "匿名可写"},
                headers={"Authorization": ""},
            )
            self.assertEqual(res.status_code, 201)
            res.close()
        finally:
            case.tearDown()

    def test_no_cookie_or_session_issued(self):
        """响应不设置会话 Cookie（无登录态）。"""
        from tests.support import AppTestCase

        case = AppTestCase("run")
        case.setUp()
        try:
            res = case.client.get("/")
            self.assertNotIn("Set-Cookie", res.headers)
            res.close()
            res = case.client.get("/api/tasks")
            self.assertNotIn("Set-Cookie", res.headers)
            res.close()
        finally:
            case.tearDown()


# ==========================================================================
# E. 不包含重复提醒、优先级、搜索、排序
# ==========================================================================
class ExcludedFeatureTests(unittest.TestCase):
    """NFR-001：不包含重复提醒、优先级、搜索、排序。"""

    def test_no_recurring_reminder_fields_or_logic(self):
        schema = read("todo/schema.sql").lower()
        for token in ["repeat", "recur", "cron", "interval", "rrule", "every"]:
            self.assertNotIn(token, schema, f"schema.sql 不应包含重复提醒字段：{token}")
        for rel in APP_PY_FILES:
            code = code_only(rel).lower()
            for token in ["repeat", "recurring", "cron", "rrule", "scheduler"]:
                self.assertNotIn(token, code, f"{rel} 不应包含重复提醒逻辑：{token}")

    def test_reminder_is_one_shot_only(self):
        """提醒为一次性：ack 后不再返回，不存在「下一次触发时间」概念。"""
        from tests.support import AppTestCase

        case = AppTestCase("run")
        case.setUp()
        try:
            task = case.create_task_ok(title="一次性提醒", remind_at="2020-01-01T09:00")
            due = case.client.get("/api/reminders/due").get_json()["data"]
            self.assertEqual([d["id"] for d in due], [task["id"]])
            acked = case.client.post(f"/api/tasks/{task['id']}/remind-ack", json={})
            self.assertEqual(acked.status_code, 200)
            acked.close()
            due_after = case.client.get("/api/reminders/due").get_json()["data"]
            self.assertEqual(due_after, [], "ack 后同一次提醒不得再次返回（一次性）")
            # 任务对象中不存在「下次提醒时间」字段
            detail = case.client.get(f"/api/tasks/{task['id']}").get_json()["data"]
            for forbidden in ["next_remind_at", "repeat", "recurrence", "interval"]:
                self.assertNotIn(forbidden, detail)
        finally:
            case.tearDown()

    def test_no_priority_field(self):
        schema = read("todo/schema.sql").lower()
        for token in ["priority", "urgent", "level", "weight"]:
            self.assertNotIn(token, schema, f"schema.sql 不应包含优先级字段：{token}")
        for rel in APP_PY_FILES + ["static/app.js", "templates/index.html"]:
            code = code_only(rel).lower()
            for token in ["priority", "优先级"]:
                self.assertNotIn(token, code, f"{rel} 不应包含优先级：{token}")

    def test_priority_field_is_not_accepted_by_api(self):
        """提交 priority 字段不会生效，也不会出现在返回的任务对象中。"""
        from tests.support import AppTestCase

        case = AppTestCase("run")
        case.setUp()
        try:
            status, body = case.create_task(title="带优先级字段", priority="high")
            self.assertEqual(status, 201)
            self.assertNotIn("priority", body["data"], "返回对象不应包含 priority")
            listed = case.client.get("/api/tasks").get_json()["data"]
            self.assertNotIn("priority", listed[0])
        finally:
            case.tearDown()

    def test_no_search_endpoint_or_ui(self):
        code = code_only("app.py")
        self.assertNotIn("search", code.lower(), "app.py 不应提供搜索接口")
        html = code_only("templates/index.html")
        self.assertNotIn('type="search"', html, "页面不应提供搜索框")
        self.assertNotIn("搜索", html, "页面不应出现搜索入口")
        js = code_only("static/app.js")
        self.assertNotIn("search", js.lower(), "app.js 不应实现搜索")

    def test_no_search_route_registered(self):
        """路由表中不存在任何搜索类路径。"""
        import tempfile

        from app import create_app

        tmpdir = tempfile.mkdtemp(prefix="todo_nfr001_")
        try:
            app = create_app({"db_path": os.path.join(tmpdir, "probe.db")})
            paths = [rule.rule for rule in app.url_map.iter_rules()]
        finally:
            import shutil

            shutil.rmtree(tmpdir, ignore_errors=True)
        for path in paths:
            self.assertNotIn("search", path.lower(), f"不应存在搜索路由：{path}")
            self.assertNotIn("sort", path.lower(), f"不应存在排序路由：{path}")

    def test_no_user_controlled_sorting(self):
        """排序固定为服务端契约（completed ASC, id DESC），不提供用户排序入口。"""
        code = code_only("app.py")
        self.assertNotIn("sort", code.lower(), "app.py 不应接受排序参数")
        self.assertNotIn("order_by", code.lower(), "app.py 不应接受排序参数")
        html = code_only("templates/index.html")
        for token in ["排序", "sort"]:
            self.assertNotIn(token, html, f"页面不应提供排序入口：{token}")
        js = code_only("static/app.js")
        self.assertNotIn(".sort(", js, "app.js 不应在前端重排任务")
        self.assertNotIn("排序", js, "app.js 不应提供排序交互")

    def test_list_order_is_fixed_by_server(self):
        """列表顺序由服务端固定（未完成在前、id 倒序），前端不做二次排序。"""
        from tests.support import AppTestCase

        case = AppTestCase("run")
        case.setUp()
        try:
            first = case.create_task_ok(title="第一条")
            second = case.create_task_ok(title="第二条")
            third = case.create_task_ok(title="第三条")
            case.client.patch(f"/api/tasks/{second['id']}/completion", json={"completed": True})
            ids = [t["id"] for t in case.client.get("/api/tasks").get_json()["data"]]
            self.assertEqual(ids, [third["id"], first["id"], second["id"]],
                             "排序应固定为 completed ASC, id DESC")
        finally:
            case.tearDown()

    def test_list_endpoint_ignores_query_parameters(self):
        """GET /api/tasks 不接受搜索/排序查询参数（传了也不改变结果）。"""
        from tests.support import AppTestCase

        case = AppTestCase("run")
        case.setUp()
        try:
            case.create_task_ok(title="甲")
            case.create_task_ok(title="乙")
            plain = case.client.get("/api/tasks").get_json()["data"]
            queried = case.client.get(
                "/api/tasks?q=甲&search=甲&sort=title&order=asc&priority=high"
            ).get_json()["data"]
            self.assertEqual(plain, queried, "查询参数不应影响列表结果（无搜索/排序）")
        finally:
            case.tearDown()

    def test_task_payload_has_no_priority_or_repeat_fields(self):
        """任务 JSON 只含契约定义的 8 个字段，无优先级/重复提醒字段。"""
        from tests.support import AppTestCase

        case = AppTestCase("run")
        case.setUp()
        try:
            task = case.create_task_ok(title="字段检查", note="备注")
            self.assertEqual(
                set(task.keys()),
                {"id", "title", "note", "remind_at", "completed",
                 "reminded_at", "created_at", "updated_at"},
                f"任务字段应严格等于契约定义，实际：{sorted(task.keys())}",
            )
            for forbidden in ["priority", "repeat", "recurrence", "owner", "assignee"]:
                self.assertNotIn(forbidden, task)
        finally:
            case.tearDown()


# ==========================================================================
# F. 不包含多人协作
# ==========================================================================
class NoCollaborationTests(unittest.TestCase):
    """NFR-001：不包含多人协作（无用户/成员/共享/分配概念）。"""

    def test_no_collaboration_fields_in_schema(self):
        schema = read("todo/schema.sql").lower()
        for token in ["owner", "assignee", "member", "shared", "collaborator", "team"]:
            self.assertNotIn(token, schema, f"schema.sql 不应包含协作字段：{token}")

    def test_no_collaboration_logic_in_backend(self):
        for rel in APP_PY_FILES:
            code = code_only(rel).lower()
            for token in ["owner", "assignee", "collaborat", "share", "member"]:
                self.assertNotIn(token, code, f"{rel} 不应包含协作逻辑：{token}")

    def test_single_shared_task_list_no_ownership(self):
        """所有任务属于同一个本地列表，无归属人字段（无多人协作）。"""
        from tests.support import AppTestCase

        case = AppTestCase("run")
        case.setUp()
        try:
            case.create_task_ok(title="任务甲")
            case.create_task_ok(title="任务乙")
            tasks = case.client.get("/api/tasks").get_json()["data"]
            self.assertEqual(len(tasks), 2)
            for task in tasks:
                for forbidden in ["owner", "owner_id", "assignee", "members", "shared_with"]:
                    self.assertNotIn(forbidden, task)
        finally:
            case.tearDown()

    def test_no_collaboration_ui(self):
        for rel in ["templates/index.html", "static/app.js"]:
            code = code_only(rel)
            for token in ["协作", "共享", "分配", "成员"]:
                self.assertNotIn(token, code, f"{rel} 不应出现协作界面：{token}")

    def test_no_collaboration_endpoints(self):
        """不存在协作类接口（成员/共享/分配）。"""
        code = code_only("app.py").lower()
        for token in ["/members", "/share", "/collaborators", "/assign"]:
            self.assertNotIn(token, code, f"app.py 不应提供协作接口：{token}")

    def test_route_table_matches_frozen_contract(self):
        """路由表严格等于契约定义的接口集合，无多余接口（无登录/协作/搜索/排序）。"""
        import tempfile

        from app import create_app

        tmpdir = tempfile.mkdtemp(prefix="todo_nfr001_")
        try:
            app = create_app({"db_path": os.path.join(tmpdir, "probe.db")})
            rules = {
                (rule.rule, method)
                for rule in app.url_map.iter_rules()
                for method in (rule.methods or ())
                if method not in {"HEAD", "OPTIONS"}
            }
        finally:
            import shutil

            shutil.rmtree(tmpdir, ignore_errors=True)

        expected = {
            ("/", "GET"),
            ("/api/tasks", "GET"),
            ("/api/tasks", "POST"),
            ("/api/tasks/<int:task_id>", "GET"),
            ("/api/tasks/<int:task_id>", "PUT"),
            ("/api/tasks/<int:task_id>", "DELETE"),
            ("/api/tasks/<int:task_id>/completion", "PATCH"),
            ("/api/reminders/due", "GET"),
            ("/api/tasks/<int:task_id>/remind-ack", "POST"),
            ("/api/reminders/consume-expired", "POST"),
            ("/static/<path:filename>", "GET"),
        }
        self.assertEqual(rules, expected, f"路由表与契约不一致：{sorted(rules ^ expected)}")


if __name__ == "__main__":
    unittest.main()
