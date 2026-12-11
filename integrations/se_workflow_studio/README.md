# SE Workflow Studio 接入

Studio 通过 `install(app, save_plan=…, get_plan=…)` 注册序图任务工具，传入现有计划存取方法。工作台沿用 `task_decomposition_panel.html` 展示任务树、依赖图和来源。

在宿主项目运行 `python app.py`，打开工作台的「02 任务分解」。后端默认复用本机 8010 端口，并在需要时从本项目启动。可用 `TASK_DECOMPOSITION_API_URL` 指向已经部署的序图后端，用 `STUDIO_REQUIREMENTS_SOURCE_URL` 指定其能读取的 Studio 地址。

六阶段运行使用 `/tools/planner?run=<id>&version=<SRS>&design=<SDD>` 加载设计与需求。开始生成时才同步字节指纹、版本号和批准记录，分解服务通过现有来源连接读取 `design_handoff`。任务的设计编号由审批追踪矩阵和 `requirement_ids` 推导。历史任务计划保持原来源引用，同时在工作台显示来源过期状态。

旧运行继续使用原冻结 SRS 契约。若旧规格缺少可校验的审批指纹，可发起修订后重新确认。Mock 新运行使用本次批准的设计构造离线任务预览，`course-demo` 仍是单独的历史课程样例。用户也可选择手动输入任务需求。

仅提供标准化 `approved` 标记的外部快照可查询。正式生成要求来源提供完整的冻结 SRS 与内容审批绑定。
