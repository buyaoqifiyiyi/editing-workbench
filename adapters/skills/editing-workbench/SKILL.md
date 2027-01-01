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
| 独立写/改剧本、全类型策划、分镜脚本与场面调度、AI 生图/生视频提示词编写（仅交付文字方案） | 先带实际简述（及已知模型/时长/参考图）跑 `openedit prompt-craft route --brief "<简述>" [--genre <片型>]` 取自动知识路由、自然语速容量预演（`production_preflight`）、全量覆盖检查、导演简报与行动卡（按镜头读 1–2 篇主指南并显式处理 `coverage`/`needs_review` 或注明有意偏离，读取失败/降级不视作审完；可按需用 `corpus-search` 查本地真实作品库、用 `compare` 做受控 A/B 对照）；Agent 先按导演简报与相似案例撰写原生 6 维可见画面主稿，**已接 `LibTV` 时新片/重大重拍先走**垂类导演 + 光影双 Skill 两轮独立纯文字评审（`autoGenerate: false` 分轮各 `<=1250` 字，保留回执与采纳取舍，扣费以平台回执为准，动作/故事主领域不被运镜或光影挤掉）融合清洗，再用 **`openedit prompt-craft optimize`** 做确定性安全核查与语义约束反向验收（保留原稿约束，成片复盘时结合 `--review/--media` 局部修订，仅对真实实拍核实结果显式 `--record-case`），最后直接跑 **`openedit prompt-craft lint --shots shots.json`**（默认自动全检三脑、台词容量/因果/联系方式提示、LibTV 双评审回执、丰富度、洁净音画、蓝图、导演简报与模型可执行性摘要；格式分数不替代连续播片审美），只交付文稿与提示词，不生片 |
| 实拍转 3D 白模动作母版、单图反解或纯白盒预演（`whitebox`） | 读取引擎 `reference/whitebox-mannequin`，调用 `openedit whitebox`（`analyze`/`mannequin-prompt`/`assemble` 或 `photo-grid`/`scaffold`/`probe`/`render`/`prompt`）完成拆镜分流、0 红灯几何体检、纯离线 WebGL 渲染与无损回贴原声 |
| 3D 角色建模、原生发丝诊断与布线绑骨（`modeling` / `modeling-workbench`） | 读取引擎 `reference/character-modeling`，调用 `openedit modeling`（`workflow`/`inspect`/`groom`/`loft`/`rig-check`/`verify`）完成本地 GLB/VRM 预检、发丝诊断、纯四边笼放样、离线绑骨重算与交付核验；交互 `.blend` 装配仅经官方 Blender Lab MCP 隔离执行（不替代 `whitebox` 白模预演或 `mesh-avatar` 2D 立绘） |
| 制片 SOP、制片统筹、项目接班与局部返工管理 | 先看 [制片 SOP](modules/production/SOP.md) 做场景分流、阶段放行、换景资产反查（`prompt-craft route --brief` + `canvas progress --impact-asset`）与预算/授权门禁，并用 [制片单](modules/production/production-sheet.md) 登记进度、锁定镜与交接；技术工具检查见 [全链路制片入口](modules/production/GUIDE.md) |
| 从零视频制作 / 少量图片起手做商业片、广告、宣传片（需策划+找材/MJ·Flow生镜+云端3D+后期全链路） | 先按 [制片 SOP](modules/production/SOP.md) 与 [制片单](modules/production/production-sheet.md) 确认阶段门禁与交接，再进入 [全链路视频制片模块](modules/production/GUIDE.md) 并读引擎 `production`（新片与重大改稿开工必带真实简述跑 `prompt-craft route --brief "<简述>" [--genre <片型>]` 取自动知识路由、自然原速容量预演、`asset_change` 资产回退评估、完整性覆盖、导演简报与资产适用性建议；涉及换景/换人/换品必先 `canvas progress --impact-asset` 反查全片关联镜头、完成新实图确认与 `--replaces` 登记后再发单 → 已接 `LibTV` 时先出 6 维主稿并分两轮独立跑**垂类导演 + 光影**纯文字评审（`autoGenerate: false`，留回执与采纳取舍，扣费以回执为准）融合清洗 → 高审美片型先走 **Midjourney/Niji 网页**定审美母图，再交 Nano Banana 3/Seedream 拆单视角与局改，生视频默认多视图+环境图优先、仅必要时用关键帧 → 结合 `prompt-craft optimize` 与 **`prompt-craft lint --shots`** 默认全检并处理全部容量/因果/双评审 `needs_review` → `canvas generate` 发前自动拦截资产、双评审与明确容量冲突（外站生片前须先跑同一预检；API 确认未下单失败可切已授权登录网页核价推进，`submission_unknown` 先核账禁重发）；结构性穿帮用 `canvas update-node --review-action reshoot` 撤销采用并定向重拍（保锁镜）；人声默认 `1.0x` 原速保护、禁本机机械 TTS；核心资产确认+费用授权后进第 2 阶段；组装前先定 `clips[].editorial` 与 `art_direction` 并实看样张，`audit` 输出 `evidence_summary`、`creative_review` 与 `review_only`，主执行人负责验收且严禁以退出码/ASR/波形/binary 回执代视听，用户连续视听终审后跑 `editorial-ops finalize` 签发正式交付回执） |
| 用户在 `ego lite` 登录了任意生图/生视频网站（Midjourney/即梦/可灵/海螺/Vidu/Runway/Flow/自定义站）交 Agent 接管 | 读取引擎 `production` 的「通用 `ego` 网页 AI 接管协议」（MJ 见 `reference/midjourney`）：优先用 `ego-browser nodejs`（`listTaskSpaces()`/`tabs()`）认领已打开的已登录标签页（或读 `config.env` 里面板选定的 `OPENEDIT_EGO_AI_SITE`），按目标站模型家族编译并清洗提示词、现场读 `snapshot` 操控；登录/验证码/支付一律 `handOff()` 交用户点完再接回，下载素材经 `openedit normalize-media`（30fps CFR）与抽帧核查后入剪辑轨 |
| 轻量多项目 API 制片画布（内置侧栏 `制片画布` + Wuwu / 自定义兼容站 BYOK） | 直接用内置 `openedit canvas`（`projects`/`create-project`/`upsert`/`generate`/`export-plan`）与 `openedit media-api`（读取引擎 `reference/media-api`）：每个项目独立 `canvas.json`，用户零表单看图播片采用，精剪回 FilmCraft |
| 已有成片/实拍素材/脚本/参考剪辑或明确局部修改 | 先带用户原话（无需点名技法或特效）与当前项目目录跑默认 `openedit prompt-craft route --brief "<观众感受或剪辑问题>" --stage edit [--project-dir <项目目录>]` 查看 `asset_change`（命中换景/换资产先退回第 1 阶段重做实图并 `canvas progress --impact-asset` 反查关联镜）、`revision_review`（七轮返工复查清单与历史反馈；独立新版须把旧问题写入 `plan.revision_checks`，并在镜头补写 `action_beat`/`on_screen_cue`/`voice_direction`）、`edit_decisions` 与 `fc_recipes`（先用 **FilmCraft 36 套剪辑思维与剪法**做独立剪辑设计与裸剪立骨，详见 `reference/fc-editorial` 与 `editorial-ops list-fc-recipes`，对照朴素剪法、素材前提与同项目历史复盘，裸剪成立后再判是否需要 EC 增强，叠字前先定 `art_direction`、`font=` 与样张），再读引擎 `planning` 与 `reference/aesthetic-thinking`；授权制作时可在独立副本用 `editorial-ops try-edit` 单变量试剪、实看核验并按需淘汰，局部修改保留已认可部分只动受影响范围并复查整段与旧问题，正式交付走 `audit` + 连续视听 + `editorial-ops finalize`，再读 [开源剪辑执行模块](modules/openedit/GUIDE.md) |
| 多轨主剪辑、36 套 FC 剪法、Lumetri 调色、重点词高亮与字幕、导出 | 由 **FilmCraft** 承接（`.fcproj` + `editorial-ops list-fc-recipes`/`try-edit`/`validate`/`layout-tracks`/`build`/`preview`/`export`/OTIO/FCPXML） |
| 高级文字动画、图层样式、表达式、308 特效与透明叠层 | **配方只是工具不是审美**：先立母题与减法留白，关键高光镜优先手写定制 `overlays[].html` 或 **EffectCraft** 原生图层让视觉吃进画面；常规重复信息再选 EffectCraft（44 配方，可经 `openedit knowledge` 与 `reference/ec-ae-vfx-catalog` 检索）/ **HyperFrames**（20 配方 + 452 组件库）编译为 `ProRes 4444 RGBA (.mov)` 合入主轨 |
| 人像/海报/COS/锁脸首帧精修与 `.pcraft` 分层协同（联动 PS 工作台） | 视频抽帧交 PS 用 `openedit retouch-bridge extract-frame`；回收 `.pcraft`/透明层/LUT 进 EffectCraft 或 FilmCraft 用 `openedit retouch-bridge import-handoff` |
| 交互式查看或微调用户已打开的 Blender 场景（灯光/材质/物体/视口预览） | 已连通官方 Blender Lab MCP 时默认直接用官方工具（`get_objects_summary`、`execute_blender_code` 等）原地检查与微调，不把会重置场景的批处理 `main()` 塞入当前会话，未连通时不声称可访问未保存场景；无头透明视频叠层（`ProRes 4444`）、`openedit blender` 批处理与 Colab 云端策略不变 |
| 仅方向建议、要求拆解 | [规划模块](modules/planning/GUIDE.md)，读取引擎 `planning`；只给建议不构建/导出 |
| 明确维护 Skill/引擎/知识 | [维护模块](modules/maintenance/GUIDE.md)，读取引擎 `maintenance` 后按影响范围执行与验收 |

有本机 MCP（`openedit-engine`）时，先调用 `describe_operations(include_backends=True)` 与 `openedit doctor` 核对后端及 `production_profile`（无 Colab 时直接按当前本机已就绪的满血能力定制替代路线，不硬写依赖未就绪云端模型的方案），只按 `planning` 的「片型与专题按需路由表」读取与当前题材匹配的 **1–2 篇**指南（`production` / `planning` / `editing` + 对应片型专题），其余长案例或专题均通过 `search_knowledge` 按需检索，不整库通读。

> **轻薄本云端满血硬约束（`cloud_thin` 模式）**：当 `openedit doctor` / `cloud status` 显示当前为 `cloud_thin` 时，所有重型 AI 后期（超分、补帧、抠像、转写、分轨、深度、搜镜、VACE 重绘、3D/Blender）**必须走 Colab 云端满血模型**；**严禁**为了并行或免排队擅自附加 `--local-only` 强跑本机残血模型（引擎已做代码级硬拦截）。多章/多段素材请合并进同一批 `openedit cloud batch`（支持 `input_from_task` 云端原位串联）一次跑完。

新建、整体重剪或解决创意问题时，不再要求用户点名技法：默认把用户想让观众感受到的结果直接送入 `prompt-craft route --brief "<原意>" --stage edit` 读取 `edit_decisions` 与同项目历史经验，按 `planning` 看同款参考（区分真实连续看片与标题封面线索），用 `search_knowledge` 或 CLI `openedit knowledge "具体问题"` 检索已学创作方法并结合 `reference/creative-knowledge-techniques` 的“主动展开候选”作方案对照（规则未覆盖的新机制先查资料与真实能力、定单变量假设与淘汰条件再试样），再落到选段、切点、主动连接条件、J/L-cut 声桥、节奏与构图；多轨显式 `layer_order` 计划可先 `layout-tracks` 检查安全轨道复用，建议先 `build --preview-times` 或 `--draft` 核帧后再全分辨率导出与 `audit --contact-sheet` 质检（`audit` 自动写出 `edit_review`，Agent 实看预览或收到用户明确反馈后主动用 `editorial-ops review-edit` 记入同审片目录 `edit-feedback.json`，区分技术通过、静帧观察与用户认可；仅要求建议/文稿时不渲染也不写学习记录，普通项目不跨项目串用经验、不自动改引擎或全局 Skill）。仅在核心目标冲突、不可替代素材缺失或需外部付费/外发服务（如配置自配多模态 `music-edit`）时询问用户，外发 `music-edit review` 前须核对画面与音轨版本及时间段一致；交付时按 `planning` 分别汇报内容表达与技术校验层级。

制作任务不自动进入维护；只要建议不扩大成实际构建。MCP `start_job` 返回 `job_id` 后按需查询终态，长等待须设置真实异步唤醒；`succeeded`（退出码 0）、ASR 转写、音频波形或仅返回文件类型的 binary 提示均不替代真实目视、真实实听、`openedit audit`（含 `evidence_summary`）、`ffmpeg -v error -xerror` 全解码核查及使用者的完整连续视听终验。主执行人负责统筹验收，子代理连续报错或无实证时立即止损接管。严禁启动任何图形界面弹窗。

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
