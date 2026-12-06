# SE Workflow Studio 接入

Studio 通过 `install(app)` 启用序图任务工具。宿主项目登记模块并在原工作台引入 `task_decomposition_panel.html`。任务树、依赖图、任务文档、样例和来源适配均维护在本目录。

在宿主项目运行 `python app.py`，打开工作台的「02 任务分解」。后端默认复用本机 8010 端口，并在需要时从本项目启动。可用 `TASK_DECOMPOSITION_API_URL` 指向已经部署的序图后端，用 `STUDIO_REQUIREMENTS_SOURCE_URL` 指定其能读取的 Studio 地址。

正式计划采用审批冻结的真实规格。内置课程案例用于验证展示和下载。在线文档呈现实施步骤、输入输出、交付物、验收和风险，Markdown 下载取自同一计划的修订版本。
