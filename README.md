# OpenEdit Engine（纯开源 Agent 剪辑引擎 v1.7.4）

**OpenEdit Engine** 是一个面向 AI Agent（Codex、Antigravity、DSH、OpenCode 等）与命令行的**纯开源视频剪辑、动效合成与媒体处理引擎**，由 **ArtCraft FilmCraft**、**ArtCraft EffectCraft**、**FFmpeg / FFprobe** 以及可插拔本地开源 AI 音频/视觉工具组成，支持 **Windows x64 与 macOS（Apple Silicon / Intel）双平台一键部署**。

> **架构声明**：自 `1.0.0` 起，引擎已全面移除商业剪辑宿主（剪映、DaVinci Resolve、Adobe Premiere / After Effects）依赖与历史独立桌面/Web 工作台（商业闭源适配基线已冻结并保存在 Git 标签 `archive/commercial-v0.6.3`）。

## AI 制片平台

在 [Codex 侧栏](docs/mcp.md#codex-侧栏)打开「制片画布」，可查看素材关联、跟踪生成进度和费用，或在「API 渠道」管理密钥、模型与报价。图片和试看片直接发到当前对话，用户在对话里提意见，Agent 负责修改和交付。

[制片操作指南](src/openedit_engine/runtime/references/production-canvas.md)包含可复制的分镜示例、跨集复用、预算、故障恢复和增量导出步骤。当前正式版本为 1.7.4。剪辑阶段支持按观众意图与素材证据自主选择 [FilmCraft 六类 36 套剪法](src/openedit_engine/runtime/references/fc-editorial.md) 做可回退试剪，动效阶段提供 [EffectCraft 0.27.0 视效技法目录](src/openedit_engine/runtime/references/ec-ae-vfx-catalog.md)（44 套可执行透明叠层配方）协同，并内置 [制片 SOP](adapters/skills/editing-workbench/modules/production/SOP.md) 预检、资产变更反查、七轮返工审片与[计划终验门禁](src/openedit_engine/runtime/references/plan-format.md)。

## 新用户与 AI Agent 一键接入（傻瓜式 3 步）

把本仓库链接交给 AI Agent 或按下面 3 步操作，**先秒装轻量插件本体，再按本机配置一键下载推荐组合**，避免首次安装就盲目拉取几 GB 模型：

1. **第 1 步 · 只装工作台插件本体（~20 MB 秒装）**：
   - **Windows（PowerShell 一行命令，或下载仓库 ZIP 解压后直接双击 `Install.cmd`）**：
     ```powershell
     irm https://raw.githubusercontent.com/buyaoqifiyiyi/editing-workbench/main/bootstrap/install.ps1 | iex
     ```
   - **macOS（终端一行命令，或下载解压后双击 `Install-macOS.command`）**：
     ```bash
     curl -fsSL https://raw.githubusercontent.com/buyaoqifiyiyi/editing-workbench/main/bootstrap/install.sh | bash
     ```
   > 上述入口默认以 `-PluginOnly` / `--plugin-only` 安装工作台插件本体与轻量虚拟环境；如需跳过面板直接在命令行整套安装，可追加 `-Tier full`（Win）或 `--tier full`（Mac）。
2. **第 2 步 · 自动体检配置 → 面板一键下载推荐组合**：
   - 打开或重启 Antigravity，在左侧边栏打开 **「视频工作台」**（检测到核心引擎尚未下载时会自动停在配置推荐页）。
   - 面板会自动展示探测到的显卡/显存、Apple Silicon、内存、可用磁盘空间及最匹配的推荐组合，直接点击 **「一键采用推荐组合」** 即可自动下载安装 FFmpeg、核心剪辑引擎与对应档位离线 AI（检测到 NVIDIA 独显会自动开启 CUDA 加速）。
   - 若由 AI Agent 协助，可运行 `$enginePython -m openedit_engine extensions list --no-release` 读取 `hardware` 与 `recommendation` 并告知用户结果。
3. **第 3 步 · 可选：按引导连接 Colab / Google Flow**：
   - 不连云端也可全程纯本地剪辑与运行对应档位离线 AI；如希望将 24G/80G 超重型 AI（如高精抠像、云端 3D、4K 超分）交给 Google Colab，或启用 Google Flow 生图/生视频，按面板内 **「云端算力与扩展连接引导」** 一键安装扩展并复制 `colab usage` / `rclone config create gdrive drive scope=drive` / `gflow auth login --browser chrome` 在终端弹浏览器授权即可（Colab 点数绑定个人账号、不支持家庭组共享）。

## 纯开源核心能力

| 组件 | 开源协议 | 负责职责 | 核心产出的工程/产物 |
|---|---|---|---|
| **ArtCraft FilmCraft** (`filmcraft-cli`) | MIT OR Apache-2.0 | 多轨 V/A 时间轴、硬切/转场、变速倒放、Lumetri 曲线/色轮/HSL/LUT 调色、26 种混合模式、CJK 图形文字/多色重点词高亮、Subtitle 字幕轨、OTIO/FCPXML 互操作与成片导出 | 明文 `.fcproj`、`.otio`、`.fcpxml`、PNG 预览帧、H.264/HEVC/ProRes/NVENC 成片 |
| **ArtCraft EffectCraft** (`effectcraft-cli`) | MIT OR Apache-2.0 | 308 种特效、9 种图层样式、形状/纯色/文字/素材层、文字动画器、蒙版、表达式、3D 相机/灯光、时间重映射/运动模糊、AE 风格 JSX 脚本 | 明文 `.ecproj`、RGBA 预览 PNG、锁定 **`ProRes 4444 RGBA (.mov)`** 透明叠层 |
| **HyperFrames**（可选数据动画叠层） | HyperFrames 为 Apache-2.0，GSAP 采用其 Standard License | 纯离线无头 HTML/CSS/SVG/GSAP 数据动画（20 套内置离线配方 + 448+ 官方组件库 + 自定义离线 HTML）与布局/WCAG 对比度质检 | 透明 RGBA 预览 PNG、锁定 **`ProRes 4444 RGBA (.mov)`** 直通 FilmCraft 叠层 |
| **本地开源配乐引擎（`ACE-Step 1.5`）** | MIT（代码与权重均商用友好） | `music-gen` / `music-gen score` 原创配乐生成（12 套预设：6 商业宣传 + 6 短剧/国风/古战/悬疑/催泪/冷场收尾）；支持按 `emotion_curve` 自动分幕编曲与谷底留白，6GB+ 独显可本机零费用出曲（亦支持 `--backend colab`） | `48kHz` 立体声 `music.wav`、EBU R128 母带、分幕配乐规划 JSON 与 `.provenance.json` MIT 溯源卡 |
| **本地 3D 渲染与技能栈（可选）** | Blender GPL-3.0-or-later；`EL4CTEO/blender-skills` MIT | 无头驱动本机 **Blender 5.2 LTS+** 与隔离安装的 **28 套 `blender-skills`**（`openedit blender`、`overlays[].backend: "blender"`），接管 `.glb`/`.blend` 做 Poly Haven CC0 棚拍布光/转盘渲染与资产 QA | 锁定 **`ProRes 4444 RGBA (.mov)`** 3D 透明叠层、单帧预览 PNG 与 `.provenance.json` |
| **FFmpeg / FFprobe** | LGPL / GPL | 媒体流探测、手机 VFR 可变帧率转码标准化（`normalize-media`）、参考抽帧与导出后严格全解码核验 | 标准 CFR 中间件、严格全解码回执（`ffmpeg -v error -xerror`） |
| **可选离线 AI 工具与模型** | 按组件和权重分别授权，见[兼容记录](docs/component-compatibility.md) | 神经人声降噪（`denoise-audio`，DeepFilterNet）、节拍乐段结构（`music-structure`，Beat This! ONNX + allin1 CUDA）、本地零样本音效搜索（`sfx-search`，CLAP ONNX + Freesound CC0）、Vulkan 补帧慢放（`interpolate`，`rife-ncnn-vulkan`）、时域深度景深与 2.5D 视差（`depth`，Video Depth Anything / Depth Anything V2）、双语自然语言搜镜（`shot-search`，SigLIP 2 ONNX）、无头 GPU Shader 转场/特效（`shader-fx`，ModernGL GL-Transitions & ISF）、竖屏跟拍（`auto-reframe`）、一键粗剪（`rough-cut`）、EBU R128 母带 + `afir` 混响/侧链（`audio-master`）、非绿幕抠像（`matting`，MatAnyone 2 / BiRefNet / RVM）、程序化音效（`sfx`）、NeuFlow v2 光流 & OpenColorIO 2.6 AgX/ACES 3D LUT（`motion-analyze`）、`auto-cut`、`faster-whisper`、Demucs ONNX、`librosa`、CSRT 跟踪 | `edit-plan.json` 增补轨迹/关键帧/字幕、`ProRes 4444` 透明通道、深度视差层、3D LUT 及母带音频 |
| **创作知识库、提示词净化与短剧门禁** | — | BM25 节级知识检索引擎（`search_knowledge`）；导演视听二次加工（`Director's Pass`）；`openedit gflow lint`（**`prompt_guard`**：粉红大象负面禁令去污、多角色串色、`cast-bible.json` 系列人物圣经与群演独立 `ref_*.jpg` 检查、同场日夜/站位/溃退方向校验）；`audit --profile short_drama`（`cut_boundaries.jpg` 切点前后并排对照图、Oklab 日夜跳变告警、情绪曲线门禁）；可选用户自配多模态服务的 `music-edit` | 创作方法引用、去污提示词与 `cast-bible.json`、切点对照图、`analysis.json` / `review.json` |

### 已解除的商业边界锁
- **自由画布与帧率**：支持 `64..7680` × `64..4320` 分辨率与 `1..120fps`，移除曾经的 `640×360` / `720p`、2s/4s/20s 时长上限与离散数值白名单。
- **全明文可审阅工程**：所有 `.fcproj` / `.ecproj` 均为清晰明文 JSON，用户随时可用 FilmCraft / EffectCraft 桌面客户端打开微调，无草稿加密与版本号漂移。
- **自动全链路严格校验**：每次构建校验 `.provenance.json` 来源 SHA-256、导出后自动运行 `ffprobe` 与 `ffmpeg -v error -xerror` 全解码验证，写出 `剪辑交付.md` 与 `素材来源.md`；短剧及全片可通过 `openedit audit [--profile short_drama]` 一次性完成重复源区间审计、全资产解码、响度/0削波体检、图形字幕整帧碰撞检查、节拍对齐误差、`cut_boundaries.jpg` 切点前后并排图（含 Oklab 日夜跳变告警）与联系表拼图。

## 安装与常用命令

### 命令行进阶安装（手动指定档位）

正式版及更新说明见 [GitHub Releases](https://github.com/buyaoqifiyiyi/editing-workbench/releases)。下载所选正式版的源码 ZIP 可获得安装脚本和 Agent Skill 模板；Python wheel 用于已有 Python 3.12 环境的用户。

#### Windows x64 一键安装

在联网的 Windows x64 电脑上，下载并解压项目 ZIP，双击根目录的 **`Install.cmd`** 默认只装 **`-PluginOnly` 工作台插件本体**（看到 `OpenEdit setup completed.` 表示成功），随后打开 Antigravity 左侧栏「视频工作台」即可一键自动下载推荐组合；若想直接在命令行按档位装齐，可运行 `scripts\setup.ps1`：

> **注意**：双击 `Install.cmd` 默认**只装工作台插件本体**（打开面板后再一键下载推荐组合）；如想不经过面板直接在命令行装齐离线 AI 模型与 HyperFrames，可在仓库目录用 PowerShell 运行 `scripts\setup.ps1`：

```powershell
# 查看将要安装的工具、模型清单与磁盘预估（零下载、零修改）
.\scripts\setup.ps1 -Tier full -WithAceStep -DryRun

# 方案 A：标准完全体（约 2.9 GB）：核心引擎 + DeepFilterNet 神经降噪 + 全套常用离线 AI + HyperFrames + 28 套 blender-skills
.\scripts\setup.ps1 -Tier full -InstallCopy -Gpu -HfMirror -SyncSkill

# 方案 B：标准完全体 + 本机零成本 MIT 原创配乐 ACE-Step 1.5（约 10 GB，推荐 6GB+ N 卡新机日常同配）
.\scripts\setup.ps1 -Tier full -InstallCopy -Gpu -HfMirror -SyncSkill -WithAceStep

# 方案 C：重型 GPU 1:1 满血同配版（约 15.4 GB）：在方案 B 基础上追加 MatAnyone 2、Video Depth Anything 与 allin1
.\scripts\setup.ps1 -Tier gpu-heavy -InstallCopy -Gpu -HfMirror -SyncSkill

# 已有旧环境，只按需增量补装本机配乐 / 神经降噪 / Blender 技能库（自动走国内镜像）：
$enginePython = Join-Path $env:LOCALAPPDATA 'OpenEditEngine\venv\Scripts\python.exe'
& $enginePython -m openedit_engine bootstrap --only acestep deepfilternet blender_skills --hf-endpoint https://hf-mirror.com
```

**新机 1:1 同配收尾清单**：

1. **Skill 与本机 MCP**：`-SyncSkill` 默认将 `adapters\skills\editing-workbench` 同步至 `%USERPROFILE%\.agents\skills\editing-workbench`（若存在 `%USERPROFILE%\.gemini\config\skills` 也会自动同步过去，切勿覆盖 `.magpie-library`）。需手动添加本地 MCP 服务的客户端，启动程序填 `%LOCALAPPDATA%\OpenEditEngine\venv\Scripts\openedit-mcp.exe` 展开后的完整路径（无需参数）。
2. **本机外挂软件（可选但为完整同配所需）**：
   - **Node.js `>=22.19` + Chrome/Edge**：用于 `HyperFrames` 数据动画叠层；
   - **Blender `5.2 LTS+`**：安装后加入 `PATH` 或设置 `OPENEDIT_BLENDER_EXE`，配合脚本自动拉取的 28 套 `EL4CTEO/blender-skills` 实现本机无头 3D 渲染；
   - **可选周边 CLI**：`gflow-cli`（Google Flow 生图/生视频：`gflow`）、`google-colab-cli`（`pip install google-colab-cli`，用于云端 1:1 3D 建模/4K 超分）。
3. **外部云端服务与关联技能**：
   - **`LibTV` MCP**：在新机单独接入并登录，用于 0 积分免费策划、高表现力 `speech-2.8-hd` 配音与视频生成；
   - **可选配套技能**：启用 `hyperframes` / `hyperframes-registry` 技能以便编写自定义 HTML 动效叠层。
4. **装完一句验收**：依次运行以下 3 条命令，全部返回 `ready` 即与本机配置完全一致：
   ```powershell
   & $enginePython -m openedit_engine doctor
   & $enginePython -m openedit_engine music-gen status
   & $enginePython -m openedit_engine blender status
   ```

#### macOS（Apple Silicon / Intel）一键安装

Mac 端（原生支持 M 系列 Apple Silicon 与 Intel）通过 `scripts/setup.sh` 自动安装 Python 3.12（可经 Homebrew 补齐）、FFmpeg、**FilmCraft / EffectCraft macOS Universal CLI**、RIFE macOS 版、DeepFilterNet macOS 版、28 套 `blender-skills`、离线 AI 权重与 HyperFrames（自动跳过 NVIDIA CUDA 依赖，`ACE-Step 1.5` 在 Mac 上自动切至标准 PyTorch / Apple Silicon MPS 模式）；默认将引擎装在 `~/OpenEditEngine`、工具与模型装在 `~/OpenEditTools`，加 `--sync-skill` 时会自动同步 Skill 至 `~/.agents/skills/editing-workbench`（若存在 `~/.gemini/config/skills` 也会同步过去，不会改动 `.magpie-library`）：

```bash
chmod +x ./scripts/setup.sh

# 预览将要安装的组件与体积（零下载）
./scripts/setup.sh --tier full --with-acestep --dry-run

# 标准完全体（推荐，约 2.9 GB）：含全套常用离线 AI + DeepFilterNet + HyperFrames + blender-skills
./scripts/setup.sh --tier full --install-copy --hf-mirror --sync-skill

# 标准完全体 + 本机 ACE-Step 1.5 原创配乐（约 10 GB）
./scripts/setup.sh --tier full --install-copy --hf-mirror --sync-skill --with-acestep

# 重型满血同配版（约 15.4 GB）：追加标准版 PyTorch / MatAnyone 2 / Video Depth Anything / allin1 / ACE-Step 1.5
./scripts/setup.sh --tier gpu-heavy --install-copy --hf-mirror --sync-skill
```

Mac 端本地 MCP 启动程序填 `~/OpenEditEngine/venv/bin/openedit-mcp` 展开后的完整路径（无参数），外部软件与云端服务（Node.js >=22.19、Blender 5.2+、`LibTV` / `gflow` / `Colab`）与可选 `hyperframes` 技能按前文清单接入。注：macOS 适配与包校验已通过跨平台模拟单测，首次在 Mac 实机安装后建议跑一遍 `~/OpenEditEngine/venv/bin/openedit doctor` 与 `music-gen status` / `blender status` 核验就绪。

也可以在激活虚拟环境后单独调用内置 `openedit bootstrap` 分级安装器（`core` / `ai` / `full` / `gpu-heavy`）：

```powershell
$engineVenv = Join-Path $env:LOCALAPPDATA 'OpenEditEngine\venv'
py -3.12 -m venv $engineVenv
$enginePython = Join-Path $engineVenv 'Scripts\python.exe'

# 1) 安装引擎与全套纯开源 Python 依赖（按需可选 [exchange] [rhythm] [audio] [vfx] [search] [scene-deps] [tracking] [mcp] [all] [gpu]）
& $enginePython -m pip install -e '.[all]'
# 2) 按档位安装外部工具与离线 AI 模型（可加 --dry-run 先预览，或 --hf-endpoint https://hf-mirror.com）
& $enginePython -m openedit_engine bootstrap --tier ai
```

| 档位（累计包含） | 约需磁盘空间 | 包含内容与许可说明 |
|---|---|---|
| `core` | ~550 MB | **FilmCraft** + **EffectCraft** 便携版 + 系统 `ffmpeg`/`ffprobe` 检测（MIT / Apache-2.0 / LGPL） |
| `ai`（推荐默认） | ~2.7 GB | `core` + **RIFE** Vulkan 补帧、**DeepFilterNet** 神经人声降噪（MIT/Apache-2.0）、PySceneDetect（无冲突独立挂载）、Demucs、faster-whisper-base、Silero VAD、YuNet、BiRefNet（MIT）、RVM（GPL-3.0）、Beat This!、CLAP、NeuFlow v2、Depth Anything V2、SigLIP 2 |
| `full` | ~2.9 GB | `ai` + **HyperFrames** 数据动画（需本机 Node.js >=22.19 + Chrome/Edge，Apache-2.0）+ **28 套 `EL4CTEO/blender-skills`**（MIT，配合本机 Blender 5.2+） |
| `gpu-heavy` | ~15.4 GB | `full` + 独立 PyTorch 工作环境（Windows 用 CUDA，macOS 用 MPS/CPU）、**MatAnyone 2**（NTU S-Lab License 1.0，默认仅非商用；商用需另获作者授权或改用 BiRefNet/RVM）、**Video Depth Anything**（Apache-2.0）、**allin1**（MIT）与 **ACE-Step 1.5** 本机配乐环境及 MIT 权重（~7.2 GB，亦可在 `ai`/`full` 下加 `-WithAceStep` 或 `--only acestep` 单独选装） |

### 日常诊断与剪辑指令（也可直接调用安装后的 `openedit`）：

```powershell
& $enginePython -m openedit_engine doctor
& $enginePython -m openedit_engine backends
& $enginePython -m openedit_engine capabilities --query blur --live
& $enginePython -m openedit_engine gflow lint --cast-bible cast-bible.json --shots shots.json
& $enginePython -m openedit_engine music-gen status
& $enginePython -m openedit_engine music-gen score --plan edit-plan.json --genre guofeng_comedy --out score-plan.json
& $enginePython -m openedit_engine music-gen generate --preset guofeng_comedy --duration 35 --master streaming_aac --out bgm-out
& $enginePython -m openedit_engine blender status
& $enginePython -m openedit_engine extensions install --kind extension --id modeling
& $enginePython -m openedit_engine modeling workflow
& $enginePython -m openedit_engine validate --plan edit-plan.json
& $enginePython -m openedit_engine build --plan edit-plan.json --out build-out --preview-times 0.5 2.0 --export final.mp4 --export-otio timeline.otio --export-fcpxml timeline.fcpxml
& $enginePython -m openedit_engine audit --plan edit-plan.json --build-dir build-out --export final.mp4 --profile short_drama --contact-sheet --out audit-out
& $enginePython -m openedit_engine checks
& $enginePython -m openedit_engine guide editing
& $enginePython -m openedit_engine knowledge "EffectCraft"
```

## Agent 与 MCP 集成

本次发行验证了 FilmCraft 0.21.1 和 EffectCraft 0.27.0。可查阅[两个剪辑后端的兼容记录](docs/craft-compatibility.md)和[其他组件的适配记录](docs/component-compatibility.md)，了解具体改动、验证结果及使用限制。

当前开发版可直接用 MCP `preview_frame` 查看已有 FC 时间线或 EC 合成的画面，用 `caption-export` 从 FC 工程按轨交付 SRT、WebVTT 和 TTML。EC 工程中的指定合成可作为透明叠层进入 FC 时间线。查看已有入口、原生命令与仍待接入的能力，请参阅 [FilmCraft 盘点](docs/upstream-filmcraft.md) 和 [EffectCraft 盘点](docs/upstream-effectcraft.md)。

维护 FilmCraft 和 EffectCraft 时，运行 `openedit upstream-check --review-dir D:/OpenEditReview --verify-pair` 即可生成逐版变更台账，并用隔离的候选版本验证现有工程。打开台账目录里的 `review.md` 查看影响、待验项和实际回执。[上游维护指南](src/openedit_engine/runtime/guides/maintenance.md)

维护 FFmpeg、HyperFrames、场景检测和离线模型时，运行 `openedit upstream-check --components ffmpeg hyperframes scenes models --review-dir D:/OpenEditReview`。同一目录的 `component-review.md` 汇总所用组件的上游版本、工作台入口、适配决定和验证证据。成片可用 `openedit media-qc --input final.mp4` 定位持续黑场、冻结和静音的起止时间，再按时间码回看。[组件能力盘点](docs/component-compatibility.md)

用户连接 MCP 时，工作台自动检查[工作台的 GitHub Releases](https://github.com/buyaoqifiyiyi/editing-workbench/releases)。Agent 可通过 `describe_operations` 的 `workbench_release` 查看本机版本、最新正式版和发布页。开发者负责适配后端并随工作台发布已经验收的版本组合。[维护与发布流程](src/openedit_engine/runtime/guides/maintenance.md#工作台发布)

配置可选的本地 Piper 后，Agent 可用 `voiceover` 生成离线占位旁白 WAV（仅用于无声粗剪或测时长；正式成片严禁使用机械 TTS，优先真人录音或 LibTV 等高表现力配音并编排呼吸气口），再用 `timeline` 将它放到指定音轨和起始帧。[配音与入轨示例](src/openedit_engine/runtime/guides/editing.md)

已有工程的局部改稿用 `timeline`。先读取轨道、片段 ID 和工程版本，再成组提交剪切、换素材、音量调整或音轨插入；支持按版本回退与重做。手持素材可以先用 `stabilize` 两遍稳像。长片用 `resume-export` 保存视频分段检查点，中断后用原参数继续，并可选择 AV1 和 10-bit 输出。Agent 可通过 `start_job` 使用这些操作，参数由 `describe_operations` 提供。[用法和示例](src/openedit_engine/runtime/guides/editing.md)

- **Agent 技能模板**：位于 [adapters/skills/editing-workbench](adapters/skills/editing-workbench)，提供统一的 `editing-workbench` Skill 入口（含 `openedit`、`planning`、`maintenance` 子模块）。
- **可选能力扩展 · 3D 角色建模（`modeling-workbench`）**：可在工作台面板「可选能力扩展」一键安装或运行 `openedit extensions install --kind extension --id modeling`（纯本地、免额外下载）；提供 `openedit modeling workflow / inspect / groom / loft / rig-check / verify`（配合官方 Blender Lab MCP 隔离装配可编辑四边笼架 `.blend`，详见 [3D 角色建模指南](src/openedit_engine/runtime/references/character-modeling.md)）。
- **本机 MCP Server**：通过 `openedit_engine.mcp_server` 提供 stdio 服务。用 `craft_session` 持续操作 FC/EC，用 `start_job` 调用 `craft-tools` 和 `craft-cli`，按需发现原生工具与参数。完整接口见 [MCP 工具表](docs/mcp.md)和[接入指南](docs/agents.md)。

## 许可证与回溯

- 工作台自有代码和文档采用 [MIT 许可证](LICENSE)。第三方代码、程序、模型和媒体按各自随附的许可证及署名要求使用。
- 商业宿主适配与桌面端工作台历史代码完整冻结在 Git annotated tag `archive/commercial-v0.6.3`；所有运行生成数据、素材、模型与私人密钥均严禁放入源码或包内。
