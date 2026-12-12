---
name: gflow-workbench
description: Google Flow (gflow-cli) extension for OpenEdit Video Workbench. Use for AI image generation (Nano Banana 3), transparent layer extraction, SVG vectorization, and Veo/Omni video clips.
---

# Google Flow (`gflow`) 按需扩展

本扩展配合 `editing-workbench` 与 `openedit-engine` 的 `gflow` / `read_guide("reference/gflow")` 使用。

## 1. 环境与授权检查（0 积分）

- 先确认安装与代理对称性：`openedit gflow status --live`（或直接运行 `gflow doctor`）。
- 若未登录，请用户在终端手动执行一次 `gflow auth login --browser chrome`（禁止由 Agent 强拉登录窗口）。
- 代理必须一致：`HTTPS_PROXY` 与 `GFLOW_CLI_BROWSER_PROXY` 指向同一地址（可在工作台面板「网络与镜像设置」中一键同步保存）。
- 任何生成或放大前，先查余额：`gflow credits user` / `openedit gflow credits`。

## 2. 高频命令与红线

- **图片生成**：`gflow image t2i "<prompt>" --model nano3 --aspect 16:9 --out <dir> --json`（支持 `--ref` 图生图、`gflow image layers` 透明拆层、`gflow image svg` 分层 SVG）。
- **视频生成与入轨**：优先通过 `openedit gflow video ... --normalize` 或 `gflow video gen` 生成后转 30fps 8-bit `yuv420p` CFR 并记录 `.provenance.json`。
- **严禁并发**：同一 `profile` 同一时间只能跑一个 `gflow` 进程，禁止并发提交以免触发 `ProfileLockedError`。
- **扣费下载失败补救**：若云端已扣费但下载中断，使用 `gflow data download --out <dir> --json <media_id>` 免费拉回，严禁重复提交生成。
- 详细参数与实战守卫通过 `openedit-engine` 调用 `read_guide("reference/gflow")` 获取。
