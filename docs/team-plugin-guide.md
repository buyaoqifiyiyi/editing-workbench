# 团队版「视频工作台」插件使用与维护指南

本仓库将 **OpenEdit 视频工作台** 打包为 Antigravity 核心本体插件（默认仅装 `core` 核心剪辑环境：`Python 3.12 + openedit-engine + FFmpeg + FilmCraft + EffectCraft`），其余重型工具与云端能力通过工作台内嵌可视化面板按需下载安装。

---

## 一、团队成员首次安装（仅需一次）

### Windows 成员
- **方式 A（一行命令）**：在 PowerShell 运行：
  ```powershell
  irm https://raw.githubusercontent.com/buyaoqifiyiyi/editing-workbench/main/bootstrap/install.ps1 | iex
  ```
- **方式 B（下载压缩包双击）**：下载仓库 ZIP 解压后，双击根目录的 `Install.cmd`。

### macOS 成员
- **方式 A（一行命令）**：在终端运行：
  ```bash
  curl -fsSL https://raw.githubusercontent.com/buyaoqifiyiyi/editing-workbench/main/bootstrap/install.sh | bash
  ```
- **方式 B（双击运行）**：下载仓库解压后双击 `Install-macOS.command`（需已安装 Homebrew 或提前安装 Python 3.12 与 FFmpeg）。

安装完成后打开 Antigravity：
1. 在左侧栏或对话框右上角打开 **「视频工作台」**（无需在聊天里消耗模型额度）。
2. 在 **「按需插件」** 页签按需要点选安装：
   - **Google Flow (`gflow`)**：AI 生图（Nano Banana 3）、透明拆层、Veo/Omni 生视频；安装后在终端运行一次 `gflow auth login --browser chrome`。
   - **Colab Cloud GPU (`colab`)**：云端 Hunyuan3D / Blender Cycles / 超分；安装后在终端运行一次 `colab usage` 完成授权。
   - **HyperFrames (`hyperframes`)**：HTML/GSAP 动态图表与透明叠加层。
   - **OpenMotion (`motion`)**：OpenMotion 交互动效 MCP（自动绑定本机 FFmpeg 与代理）。
3. 在 **「可选离线 AI 模型」** 页签按需拉取 RIFE、抠像、Whisper、SAM2、ACE-Step 等权重；国内网络可在顶部「网络与镜像设置」中一键开启 `hf-mirror`。

---

## 二、维护者开发与发版流程

1. 修改 `adapters/skills/editing-workbench/` 后，同步更新 `src/openedit_engine/runtime/plugins/editing-workbench/skills/editing-workbench/`。
2. 如修改了内嵌面板源码 `ui/workbench-panel/src/`，重新打包单文件 HTML：
   ```bash
   cd ui/workbench-panel && npm run build
   ```
3. 运行全量关键测试（确保全部通过后再提交/打 tag）：
   ```bash
   python -m unittest tests.test_api tests.test_extensions tests.test_mcp tests.test_bootstrap tests.test_workbench_release -v
   ```
4. 推送 `v*` 版本 tag 后，GitHub Actions（`.github/workflows/release-workbench.yml`）会自动运行校验并附带发布 `extensions_registry.json`。
