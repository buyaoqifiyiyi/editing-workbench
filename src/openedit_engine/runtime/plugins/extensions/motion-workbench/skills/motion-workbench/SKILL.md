---
name: motion-workbench
description: OpenMotion Studio MCP extension for OpenEdit Video Workbench. Use for template-based motion graphics projects, asset import, live preview, and video export.
---

# OpenMotion 动效引擎按需扩展

本扩展将 OpenMotion MCP 服务以独立子插件形式挂载到 Antigravity，并在安装时自动复用本机探测到的 `FFMPEG_PATH`、`FFPROBE_PATH` 与 `config.env` 代理配置。

## 使用说明

- 启用本插件后，`motion`（实际名称为 `motion-workbench_motion`）MCP 工具会自动可用，包括模板列表（`motion_list_templates`）、新建与编辑工程（`motion_create_project` / `motion_edit_project`）、预览与导出（`motion_open_preview` / `motion_export_request`）。
- 若安装时尚未安装 OpenMotion 运行目录，可通过环境变量 `OPENEDIT_OPENMOTION_DIR` 指定 `openmotion-app` 路径后在工作台面板重新点击安装即可自动写入跨平台 `mcp_config.json`。
