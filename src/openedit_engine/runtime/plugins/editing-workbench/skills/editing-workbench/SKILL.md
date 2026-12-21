---
name: editing-workbench
description: Agent 本机影视创作与剪辑技能，覆盖全片型剧本写作与诊断、分镜脚本与场面调度、AI 生图/生视频提示词编写，以及按素材/脚本/参考执行创作规划与纯开源剪辑，自动查阅已学知识库。明确维护请求时维护引擎与知识。
metadata:
  version: "3.1.0-openedit"
---

# Agent 剪辑 · 制作、规划与维护（OpenEdit 纯开源栈）

在当前 Agent 对话接收要求和本机素材路径，直接使用 **OpenEdit Engine**（**ArtCraft FilmCraft** + **EffectCraft** + **FFmpeg** + 离线开源 AI 工具）的 MCP 或 CLI，从创作规划执行到严格校验与成片交付。按本轮要求和分工组织流程，具体创作判断以 [planning](modules/planning/GUIDE.md) 为准。续接旧项目时在原项目目录核对 `edit-plan.json`、素材来源及 `.fcproj` 工程；新项目放在独立子目录。

所有能力、创作知识与字段规范由 `openedit-engine` 提供。音频与追踪辅助工具按引擎白名单按需调用，不引入闭源商业软件、加密草稿或云账号依赖。

| 当前任务 | 执行路径 |
|---|---|
| 独立写/改剧本、全类型策划、分镜脚本与场面调度、AI 生图/生视频提示词编写（仅交付文字方案） | 先跑 `openedit prompt-craft route --genre <片型>` 取开工行动卡，按需调 `read_guide` / `search_knowledge` 查 **1–2 篇**专题（`reference/screenwriting-craft`、`reference/genre-playbooks`、`reference/storyboard-blocking-camera`、`reference/prompt-compilation-craft`、`reference/midjourney`、`reference/libtv-canvas-workflows`、`reference/styles/anime-mix`）；先自研原生 6 维主稿，**已接 `LibTV` 时默认走 0 积分**双 Skill（1 影片/导演 + 1 光影**，`autoGenerate: false` 分两轮各 `<=1250` 字）抽细节双线融合**并三步清洗，最后直接跑 **`openedit prompt-craft lint --shots shots.json`**（默认自动全检三脑、丰富度、洁净音画与蓝图，无需背隐藏开关），只交付文稿与提示词 |
| 实拍转 3D 白模动作母版、单图反解或纯白盒预演（`whitebox`） | 读取引擎 `reference/whitebox-mannequin`，调用 `openedit whitebox`（`analyze`/`mannequin-prompt`/`assemble` 或 `photo-grid`/`scaffold`/`probe`/`render`/`prompt`）完成拆镜分流、0 红灯几何体检、纯离线 WebGL 渲染与无损回贴原声 |
| 从零视频制作 / 少量图片起手做商业片、广告、宣传片（需策划+找材/MJ·Flow生镜+云端3D+后期全链路） | 先进入 [全链路视频制片模块](modules/production/GUIDE.md) 并读引擎 `production`（开工跑 `prompt-craft route --genre <片型>` 取行动卡 → 高审美片型先走 **Midjourney/Niji 网页**定审美母图，再交 Nano Banana 3/Seedream 拆单视角与局改 → `prompt-craft lint --shots` 默认全检 → `canvas generate` / `gflow video` 发前硬伤自动拦截；已接 `LibTV` 时第 0–2 阶段默认走 0 积分**双 Skill（1 影片/导演 + 1 光影）**双线融合清洗；现代高审美选角与动作戏补 2–3 角度空景（`prompt-craft lint` 默认检慢放/站桩/远景/老土选角）；禁本机机械 TTS 作旁白；核心资产确认+费用授权后进第 2 阶段；导出后 `edit-plan.json` 自带 `style_profile` 自动验收） |
| 用户在 `ego lite` 登录了任意生图/生视频网站（Midjourney/即梦/可灵/海螺/Vidu/Runway/Flow/自定义站）交 Agent 接管 | 读取引擎 `production` 的「通用 `ego` 网页 AI 接管协议」（MJ 见 `reference/midjourney`）：优先用 `ego-browser nodejs`（`listTaskSpaces()`/`tabs()`）认领已打开的已登录标签页（或读 `config.env` 里面板选定的 `OPENEDIT_EGO_AI_SITE`），按目标站模型家族编译并清洗提示词、现场读 `snapshot` 操控；登录/验证码/支付一律 `handOff()` 交用户点完再接回，下载素材经 `openedit normalize-media`（30fps CFR）与抽帧核查后入剪辑轨 |
| 轻量多项目 API 制片画布（内置侧栏 `制片画布` + Wuwu / 自定义兼容站 BYOK） | 直接用内置 `openedit canvas`（`projects`/`create-project`/`upsert`/`generate`/`export-plan`）与 `openedit media-api`（读取引擎 `reference/media-api`）：每个项目独立 `canvas.json`，用户零表单看图播片采用，精剪回 FilmCraft |
| 已有成片/实拍素材/脚本/参考剪辑或明确局部修改 | 先读引擎 `planning`（按分流表判断，每版同步设计剧情与剪辑、先看同款与检索知识、主动创造连接并作对照），局部修改保留已认可部分只动受影响范围，再读 [开源剪辑执行模块](modules/openedit/GUIDE.md) |
| 多轨主剪辑、Lumetri 调色、重点词高亮与字幕、导出 | 由 **FilmCraft** 承接（`.fcproj` + `validate`/`layout-tracks`/`build`/`preview`/`export`/OTIO/FCPXML） |
| 高级文字动画、图层样式、表达式、308 特效与透明叠层 | 由 **EffectCraft** 编译为锁定 `ProRes 4444 RGBA (.mov)` 透明叠加层合入主轨 |
| 人像/海报/COS/锁脸首帧精修与 `.pcraft` 分层协同（联动 PS 工作台） | 视频抽帧交 PS 用 `openedit retouch-bridge extract-frame`；回收 `.pcraft`/透明层/LUT 进 EffectCraft 或 FilmCraft 用 `openedit retouch-bridge import-handoff` |
| 仅方向建议、要求拆解 | [规划模块](modules/planning/GUIDE.md)，读取引擎 `planning`；只给建议不构建/导出 |
| 明确维护 Skill/引擎/知识 | [维护模块](modules/maintenance/GUIDE.md)，读取引擎 `maintenance` 后按影响范围执行与验收 |

有本机 MCP（`openedit-engine`）时，先调用 `describe_operations(include_backends=True)` 与 `openedit doctor` 核对后端及 `production_profile`（无 Colab 时直接按当前本机已就绪的满血能力定制替代路线，不硬写依赖未就绪云端模型的方案），只按 `planning` 的「片型与专题按需路由表」读取与当前题材匹配的 **1–2 篇**指南（`production` / `planning` / `editing` + 对应片型专题），其余长案例或专题均通过 `search_knowledge` 按需检索，不整库通读。

> **轻薄本云端满血硬约束（`cloud_thin` 模式）**：当 `openedit doctor` / `cloud status` 显示当前为 `cloud_thin` 时，所有重型 AI 后期（超分、补帧、抠像、转写、分轨、深度、搜镜、VACE 重绘、3D/Blender）**必须走 Colab 云端满血模型**；**严禁**为了并行或免排队擅自附加 `--local-only` 强跑本机残血模型（引擎已做代码级硬拦截）。多章/多段素材请合并进同一批 `openedit cloud batch`（支持 `input_from_task` 云端原位串联）一次跑完。

新建、整体重剪或解决创意问题时，按 `planning` 先看同款参考（区分真实连续看片与标题封面线索），用 `search_knowledge` 或 CLI `openedit knowledge "具体问题"` 检索已学创作方法并结合 `reference/creative-knowledge-techniques` 的“主动展开候选”作方案对照，再落到选段、切点、主动连接条件、J/L-cut 声桥、节奏与构图；多轨显式 `layer_order` 计划可先 `layout-tracks` 检查安全轨道复用，建议先 `build --preview-times` 或 `--draft` 核帧后再全分辨率导出与 `audit --contact-sheet` 质检。仅在核心目标冲突、不可替代素材缺失或需外部付费/外发服务（如配置自配多模态 `music-edit`）时询问用户，外发 `music-edit review` 前须核对画面与音轨版本及时间段一致；交付时按 `planning` 分别汇报内容表达与技术校验层级。

制作任务不自动进入维护；只要建议不扩大成实际构建。MCP `start_job` 返回 `job_id` 后持续查询 `job_status`，终态通过 `read_job_output` 读结果；`succeeded`（退出码 0）不替代 PNG 静帧检查、`openedit audit` 端到端质检、`ffmpeg -v error -xerror` 全解码核查及使用者的完整视听验收。严禁启动任何图形界面弹窗。

没有 MCP 或需命令行直调时，优先使用 `openedit` 或以下绝对解释器：

```powershell
$enginePython = if ($env:OPENEDIT_ENGINE_PYTHON) { $env:OPENEDIT_ENGINE_PYTHON } else { Join-Path $env:LOCALAPPDATA 'OpenEditEngine\venv\Scripts\python.exe' }
& $enginePython -m openedit_engine paths
& $enginePython -m openedit_engine doctor
& $enginePython -m openedit_engine backends
& $enginePython -m openedit_engine guide production
& $enginePython -m openedit_engine guide planning
& $enginePython -m openedit_engine guide editing
```

具体参数用 `-m openedit_engine <操作> --help`；维护按维护模块先读 `maintenance`。技能 ID 保持 `editing-workbench`，显示名为“Agent 剪辑”。
