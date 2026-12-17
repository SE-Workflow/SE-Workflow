# 前端目录

这是 SE-Workflow 当前正式前端的源码目录，技术栈是 Jinja 模板 + 原生 JavaScript/CSS。当前阶段不引入前端框架。

## 目录

```text
frontend/
├─ templates/
│  ├─ app/                         # 全局页面壳和跨功能页面
│  └─ features/                    # 按功能归属的页面
└─ static/
   ├─ css/                         # 当前通用样式
   ├─ js/app/                      # 全局交互和跨功能页面逻辑
   ├─ js/features/                 # 按功能归属的 JS
   └─ vendor/                      # 浏览器端第三方资源
```

## 页面归属

- `templates/app/`：基础布局、首页、工作台、设置、提示页，以及当前的 `result.html`。
- `templates/features/design_spec/`：需求与设计规格页面。
- `templates/features/task_planning/`：任务生成与空状态页面。
- `templates/features/quality/`：测试与质量页面。

`result.html` 与 `static/js/app/result.js` 目前同时承载任务分解、编排和执行等多个功能区域。这是现有页面的实际情况，本次目录迁移不拆开它们；以后进行前端重构时再按功能拆分。

## 静态文件

Flask 在 `app.py` 中将模板目录指向 `frontend/templates`，静态目录指向 `frontend/static`。页面中的 `/static/...` URL 保持不变。

## 后续前端重构

以后如果引入前端框架，将直接替换这一层；后端目录和 API 不需要跟着重排。当前阶段不要往这里加入 React、Vue、TypeScript、Vite 或 `package.json`。
