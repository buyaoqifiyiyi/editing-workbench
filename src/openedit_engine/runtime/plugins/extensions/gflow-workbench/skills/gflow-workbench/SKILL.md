---
name: gflow-workbench
description: Google Flow extension for OpenEdit Video Workbench. Use ego-browser (ego lite) at https://flow.google.com/ as the primary path for full-featured Nano Banana 3 generation, layers, SVG, 2K/4K upscaling, and Veo/Omni video, while retaining gflow CLI for 0-credit multi-account balance queries and batch fallback.
---

# Google Flow（`ego lite` 网页版为主 + `gflow CLI` 查积分）

本扩展配合 `editing-workbench`、`ego-browser` 与 `openedit-engine` 的 `gflow` / `read_guide("reference/gflow")` 使用。

## 1. 主力网页版（`ego lite`）与查积分双轨规范

- **常规单图**：优先使用宿主内置生图能力。
- **满血 Google Flow（主通道：`ego-browser` + `https://flow.google.com/`）**：
  - 安装 `ego lite`（`https://lite.ego.app/`），从工作台「在 ego 登录」直接打开 `flow.google.com`，或运行 `ego-browser import --browser chrome` 一键导入 Chrome 登录态。
  - 需要多参考图融图、思考深度、原生拆层、分层 SVG、2K/4K 放大与 Veo/Omni 视频时，直接用 `ego-browser` 现场读取 `snapshot` 操作网页版（付款/验证码/账号登录通过 `handOff()` 交用户）。
- **多账号积分查询（0 积分，保留 `gflow CLI`）**：
  - 运行 `gflow credits list --json` / `openedit_engine extensions accounts --refresh flow` 查询多账号实时可用积分。
  - 若尚未绑定 `gflow CLI`，在工作台点击「装查积分 CLI」并运行 `gflow auth login --browser chrome` 完成绑定；代理需保持 `HTTPS_PROXY` 与 `GFLOW_CLI_BROWSER_PROXY` 一致。

## 2. 备选 CLI 批跑命令与入轨红线

- **批量命令（仅显式要求 CLI 批跑时使用）**：`gflow image t2i "<prompt>" --model nano3 --aspect 16:9 --out <dir> --json`、`gflow video gen ...`；同一 `profile` 严禁并发提交（防止 `ProfileLockedError`）。
- **成片入轨规范化**：AI 生成的视频片段先经过 `openedit normalize-media` 转为 30fps 8-bit `yuv420p` CFR 后再入剪辑工程，并保留 `.provenance.json`。
- **扣费下载失败补救**：若 `gflow CLI` 已扣费但下载中断，使用 `gflow data download --out <dir> --json <media_id>` 免费拉回，严禁重复提交生成。
- 详细参数与实战守卫通过 `openedit-engine` 调用 `read_guide("reference/gflow")` 获取。
