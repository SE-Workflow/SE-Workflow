# deliverables（正常交付物）

这里存放正常任务执行后生成的交付物。

Agent 真实执行通过最终交付验收后，系统会自动把最终工作区复制到这里，目录名为
`<项目名>-<运行时间>-<短标识>/`，每次正常运行一个独立子目录。

## 手动接管交付

- [`campus-lab-platform/`](campus-lab-platform/README.md)：校园实验室设备预约与安全管理平台。内置 Agent 在 T-AUTH-01 连续失败后，经授权人工接管完成；包含 M1/M5 案例证据、R1–R9 裁决、失败与接管经过、可运行目标平台和答辩脚本。Windows 下可双击 `campus-lab-platform/打开案例演示.bat` 一键启动；本平台与 SE-Workflow Studio 工作流为两个独立进程，答辩时分别启动，运行方式见项目 README。
