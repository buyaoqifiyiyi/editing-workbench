---
name: hyperframes-workbench
description: HyperFrames HTML-to-video and GSAP overlay extension for OpenEdit Video Workbench. Use for data visualizations, kinetic UI sequences, and official 448+ component blocks.
---

# HyperFrames 动态网页视频按需扩展

本扩展用于通过 `openedit-engine` 的 `hyperframes-catalog`、`render-overlay` 与 `build`（`backend: "hyperframes"`）制作 HTML/GSAP 动态视频与 ProRes 4444 透明叠加层。

## 1. 环境要求

- 本机需安装 **Node.js >= 22.19** 与 **Chrome 或 Edge** 浏览器，并在工作台面板安装 `hyperframes` 扩展（会自动安装 `hyperframes` + `gsap` 到 `OpenEditTools/hyperframes`）。

## 2. 常用工作流

- **查官方组件库（448+ 模块）**：调用 `openedit hyperframes-catalog --query "<关键词>"` 检索可用图表、转场、HUD、字幕块；安装到独立项目目录后即可被 `overlays[].html` 引用。
- **使用内置纯离线配方**：在 `edit-plan.json` 的 `overlays[]` 设置 `backend: "hyperframes"`，可直接选用 `kpi_bar_chart`、`kpi_counter_banner`、`ui_flow_stage`、`kinetic_ui_title`、`candlestick_chart` 等 14 套内置配方。
- **导出锁定格式**：所有透明叠加层统一输出为 `ProRes 4444 RGBA (.mov, yuva444p12le)`，并经 `ffprobe` 与 `preview` 抽帧核查后再合入主轨。
