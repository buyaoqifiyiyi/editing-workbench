# 团队版「视频工作台」插件使用与维护指南

本仓库将 **OpenEdit 视频工作台** 打包为 Antigravity 核心本体插件（默认仅装轻量插件本体与 MCP 桥接，~20 MB 秒装），打开工作台面板后会自动体检电脑配置并推荐最合适组合，一键自动下载核心剪辑环境、离线 AI 与可选云端扩展。

---

## 一、团队成员首次安装（傻瓜式 3 步）

### 第 1 步：秒装工作台插件本体

#### Windows 成员
- **方式 A（一行命令）**：在 PowerShell 运行：
  ```powershell
  irm https://raw.githubusercontent.com/buyaoqifiyiyi/editing-workbench/main/bootstrap/install.ps1 | iex
  ```
- **方式 B（下载压缩包双击）**：下载仓库 ZIP 解压后，双击根目录的 `Install.cmd`。

#### macOS 成员
- **方式 A（一行命令）**：在终端运行：
  ```bash
  curl -fsSL https://raw.githubusercontent.com/buyaoqifiyiyi/editing-workbench/main/bootstrap/install.sh | bash
  ```
- **方式 B（双击运行）**：下载仓库解压后双击 `Install-macOS.command`。

### 第 2 步：自动体检配置并一键下载推荐组合

安装完成后打开（或重启）Antigravity，在左侧栏打开 **「视频工作台」**：
1. 检测到本机尚未下载核心剪辑引擎时，面板会自动打开配置页并显示探测到的显卡/显存、Apple Silicon、内存与剩余磁盘空间，给出最优组合推荐（N 卡自动开启 CUDA 加速）。
2. 直接点击 **「一键采用推荐组合」**，即自动补齐 FFmpeg、FilmCraft/EffectCraft 与对应档位的离线 AI；不想连云端也可全程纯本地使用。

### 第 3 步：按需连接云端与扩展（可选引导）

面板内的 **「云端算力与扩展连接引导」** 提供分步状态检测与一键复制命令：
- **Colab Cloud GPU (`colab`)**：按面板引导安装扩展，并分别在终端复制运行 `colab usage` 与 `rclone config create gdrive drive scope=drive` 弹出浏览器完成授权（注：Colab 点数绑定个人账号、不能家庭组共享，可按需买 Pay-As-You-Go 点数包或先用免费额度）。
- **Google Flow (`gflow`)**：安装后复制 `gflow auth login --browser chrome` 在终端弹 Chrome 完成登录。
- **OpenMotion (`motion`)** / **可选离线 AI 模型**：在面板内直接一键安装，国内网络可在右上角齿轮「设置」中开启 `hf-mirror`。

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
