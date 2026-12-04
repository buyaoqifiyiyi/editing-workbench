# 开源剪辑步骤

本指南说明如何使用纯开源后端（ArtCraft **FilmCraft** + **EffectCraft** + **FFmpeg** + 本地离线 AI 工具）完成从素材诊断到工程编译、抽帧预览、成片导出与严格全解码验收的标准开源剪辑步骤与执行链路。开始制作或修订前，先按 [创作决策层](planning.md) 完成构思、选段与声画设计。

## 创作衔接与成片类型分区

- **分流、同款参考与双线判断**：需求分流以 [分流（唯一维护位置）](planning.md#分流唯一维护位置) 为准，不在此重复分流规则；每版按照 [每版同时设计剧情与剪辑](planning.md#每版同时设计剧情与剪辑) 与 [创作判断流程](planning.md#创作判断流程) 展开 6 步创作判断，仅在核心目标冲突、不可替代素材缺失或需外部付费/外发授权时询问用户。
- **整版重剪 vs 局部修改**：整体优化默认从原素材建立新版本目录与 `edit-plan.json`（复用分析与反馈，旧版时间轴只作对照）；用户指定局部修改时只重审受影响镜头、阅读与相邻连接，不重剪全片也不覆盖用户手工调整后的工程。
- **片型与专项方法路由**（先定表达目的再选片源，混合片按段落切换）：

| 类型或专项问题 | 按需读取 |
|---|---|
| 漫剪、节奏混剪、情绪 MV | [漫剪与节奏混剪](../references/styles/anime-mix.md) |
| Vlog、旅行、生活记录 | [Vlog](../references/styles/vlog.md) |
| 纪实、纪录片、访谈 | [纪录片与纪实](../references/styles/documentary.md) |
| 剧情解说、知识、精品口播、教程 | [讲解与解说](../references/styles/explainer.md) |
| 产品、商业、品牌展示 | [商业展示](../references/styles/commercial.md) |
| 剧情叙事、相册、活动、口播与通用连接 | [通用剪辑方法](../references/general-editing.md) |
| 绿幕/蓝幕去底、分层揭示、镜头去重与修订 | [绿幕](../references/green-screen.md)、[分层揭示](../references/layered-reveal.md)、[镜头使用与去重](../references/general-editing.md#镜头使用与去重)、[创作修订](../references/creative-review.md) |

## 1. 环境与后端就绪检查

1. 首先核对本机纯开源工具链状态（或经 MCP `describe_operations(include_backends=True)`）：
   - `openedit doctor`（确认 `ready: true`，核实 `filmcraft`、`effectcraft`、`ffmpeg` 与本机 GPU/AI 扩展可用性）。
   - `openedit capabilities --query blur --live`（按需检索 FilmCraft / EffectCraft 实际可用命令与特效名称，所有字段规范以 [能力状态](../references/capabilities.md) 与 [计划规范](../references/plan-format.md) 为准）。

## 2. 素材探测、预处理与创作检索

1. **媒体检查与参考探测**：使用 `openedit inspect --input <文件或目录> --out <新探测目录>` 查看分辨率、编码、帧率、音轨与 VFR/Hi10P 警告；需要观察本地参考视频切点候选时使用 `openedit reference --detector pyscenedetect`。
2. **VFR / Hi10P 选择性标准化**：若检测到手机 VFR 视频或 **10-bit H.264（`yuv420p10le` / Hi10P）**，先执行 `openedit normalize-media --input <源视频或目录> --out <输出目录>` 转为恒定帧率 8-bit `yuv420p` CFR；长片或大体积片源可先用轻量代理与 `shot-search [--with-motion]` 初筛命中区间，再选择性标准化选中片段，节省算力并防止声画漂移或 `MEDIA UNREADABLE`。
3. **可选离线 AI 辅助与创作知识检索**：
   - 使用 `openedit knowledge "<问题>"` 或 MCP `search_knowledge` 检索叙事、声画关系、转场、混合与构图方法，并用 `guide` / `read_guide` 读原文。
   - 按任务白名单按需调用：`music-structure`（Beat This!/allin1 乐段/下行拍/Drop 分析）、`shot-search [--with-motion]`（SigLIP 2 双语搜镜与出入场动势）、`motion-analyze`（NeuFlow v2/Farneback 光流 & AgX/ACES `.cube` LUT）、`sfx [--from-structure]` / `sfx-search`（程序化音效合成 & CLAP 检索）、`interpolate`（Vulkan RIFE 补帧/慢放，自定义慢放倍数用 `--model auto`/`rife-v4.6`）、`depth`（Video Depth Anything/Depth Anything V2 景深视差）、`shader-fx`（ModernGL GL-Transitions & ISF Shader）、`matting`（MatAnyone 2/BiRefNet/RVM 非绿幕抠像）、`auto-reframe`（16:9 ↔ 9:16 竖屏智能跟拍重构图）、`rough-cut`（去气口+字幕一步出粗剪工程）、`audio-master`（双遍 EBU R128 响度母带、`afir` 卷积混响与 `sidechaincompress` 侧链压低）、`beats` / `beat-apply [--use-downbeats]`、`transcribe`、`separate`、`ducking`、`denoise-audio`、`captions`、`tracking` / `tracking-apply`。
   - 前期快速迭代可对 `build` / `export` / `render-overlay` 加 `--draft` 生成半分辨率快速预览草稿（最终交付前去掉 `--draft` 以全分辨率严格全解码导出）。

## 3. 编写计划、校验、轨道整理与工程编译

1. 在项目独立目录下编制 `edit-plan.json`（规范见 [计划格式](../references/plan-format.md) 与 [开源工作流](../references/openedit.md)）：
   - 支持自由画布尺寸（`64..7680` × `64..4320`、`1..120fps`），无商业分辨率/时长锁。
   - 主剪辑、转场、Lumetri 调色、运动与不透明度关键帧、26 种混合模式、`highlights` 多色高亮文字与烧录字幕轨写入 `clips`/`audio`/`captions`（有双语歌词或对白时在 `layer_order` 将字幕轨置于常规特效叠层上方；切点与时长按整微秒边界计算防重叠）。
   - **动效层（所有片型默认必做）**：按 [动效层默认考虑](planning.md#动效层默认考虑) 为每个段落设计 EffectCraft 或 HyperFrames 动效，声明到 `overlays[]`（18 套 EffectCraft 内置声明式与 Hero 配方，另有 10 套 HyperFrames 离线配方，见 [配方与映射](../references/recipes.md)；也可用 EffectCraft `layers` / `script` 调用 308 种特效、图层样式、形状、3D 视差与表达式，或用 `openedit hyperframes-catalog` 检索/安装官方 448+ HyperFrames 组件与自定义 HTML/GSAP/Shader/3D 工程并以 `backend: "hyperframes"` + `html` 接入，遵循 `~/.agents/skills/hyperframes/SKILL.md` 契约）。编译时自动无头渲染为 **`ProRes 4444 RGBA (.mov)`** 透明叠加层并挂入 FilmCraft 上层轨道；多个短促叠层用 `track: "auto:<前缀>"` 自动分轨。不加动效的段落在 `notes` 或 `剪辑交付.md` 写明理由。
   - 所有联网/第三方授权素材均应附带通过校验的 `.provenance.json` sidecar。
2. 执行严格结构与媒体探测校验：`openedit validate --plan <edit-plan.json>`。
3. **可选人工可编辑轨道整理**：多轨显式 `layer_order` 计划在正式编译前，可按 [安全轨道复用](../references/plan-format.md#安全轨道复用) 运行 `openedit layout-tracks --plan <计划> --out <新计划.json>` 合并不同时段的普通视频叠层，审阅映射报告与画面后再决定是否采用。
4. **先编排看图再全量导出**：长片或重特效工程建议先执行 `openedit build --plan <计划> --out <新目录> --preview-times ...`（或 `--draft`）快速产出 `.fcproj` 与关键帧 PNG 并目视核查遮挡/字幕/重影/着色素接缝；确认无误后再执行全分辨率导出与交换文件生成：

```powershell
openedit build --plan '<项目>\edit-plan.json' --out '<项目>\build-v1' --preview-times 0.5 2.0 --export '<项目>\build-v1\final.mp4' --export-otio '<项目>\build-v1\timeline.otio' --export-fcpxml '<项目>\build-v1\timeline.fcpxml'
```

## 4. 抽帧核查、严格全解码与交付

1. **视觉抽帧与端到端质检**：对 `previews/frame-*.png` 逐帧检查文字位置、抗锯齿、透明叠层边界、遮挡层级与构图重心，并运行 `openedit audit --plan '<项目>\edit-plan.json' --build-dir '<项目>\build-v1' --export '<项目>\build-v1\final.mp4' --contact-sheet --motion-review --out '<项目>\audit-v1'` 检查源区间重叠、全资产严格解码、响度削波、`motion_qc` 冻屏扫描、`cut_strips.jpg` 切点四联条、`motion_review.mp4` 动态审片流、节拍对齐误差与 `qc_contact_sheet.jpg` 联系表拼图；导出后也可单独跑 `openedit media-qc --input final.mp4` 排查黑场/静帧/静音段。
2. **导出与严格解码**：`build --export` 或 `openedit export` 会自动执行 `ffprobe` 流检查及 `ffmpeg -v error -xerror -i <导出文件> -f null -` 严格全流无错解码验证。长片分段断点续导用 `openedit resume-export --project 工程.fcproj --work 检查点目录`（损坏或参数变化请换新目录）；手持稳像用 `openedit stabilize --input 手持.mp4 --out 稳定.mp4`。
3. **两类验收分离交付**：交付项目目录内的明文 `<name>.fcproj`、`overlays/`（如有）、`build-report.json`、`audit-report.json`（如已运行）、`剪辑交付.md` 与 `素材来源.md` / `素材来源.json`。向用户汇报时须严格按照 [交付与两类验收分离](planning.md#交付与两类验收分离) 分开列出内容/视听表达取舍与技术验证层级，并提醒使用者按需打开 `.fcproj` 在 GUI 中做主观精修与完整连续视听验收。

## 局部改稿、防漂移与会话审片

1. **严格划清两阶段真相源**：结构粗剪期改 `edit-plan.json` 重跑 `build`（复用 `overlay-cache`）；一旦进入局部精修或用户手工改过 `.fcproj`，即以最新 `.fcproj` 为唯一真相源，只用 `timeline` / `caption_review` / `craft_session` 做增量副本修改，**严禁再全量 `build` 覆盖**。
2. **零漂移改稿优先**：只换画面不改节奏优先用 `clip.replaceFromBin` / `clip.replaceFromSourceMatchFrame`；调整镜头内部画面用 `timeline.slip`；微调相邻切点用 `timeline.roll`；明确要删插段落才用 `sequence.cutRange`（抽除前移）或 `sequence.liftRange`（保留空段）。
3. **读取版本与提交增量修订**：先跑 `openedit timeline --project 原版.fcproj` 读取 `tracks`、片段 `id`、`captions`、`markers` 与 `revision`，把编辑数组放进 `修改.json`（支持内联 JSON 或文件路径）提交：

```powershell
openedit timeline --project 原版.fcproj --revision <刚读到的revision> --edits 修改.json --out 第一轮改稿
```

   需要回退或重做时用 `timeline --project 第一轮改稿/revised.fcproj --undo` 与 `timeline --project 原版.fcproj --redo 第一轮改稿`（核对父子 SHA-256）；改稿后直接用返回的 `revised.fcproj` 继续导出。
4. **改稿前后防漂移自检（`diff`）**：每次 `timeline` 修订都会在回执和 `revision.json` 自动附带 `diff`（包含 `duration_delta_frames`、`clips.added/removed/shifted/modified/unchanged_count`、`tracks_affected/tracks_unchanged`、`captions_changed` 与 `timeline_drift`）。每次局部改稿后必须立刻核对未要求修改的轨道、字幕和下游片段是否保持零漂移，若出现意外位移立即 `undo` 回退。
5. **交互审片、字幕与本地配音**：
   - **逐句看字幕与交付**：用 MCP `caption_review`（或 CLI `openedit caption-review`）核查并微调匹配文本与帧范围；按轨批量导出多语言字幕用 `openedit caption-export --project 成片.fcproj --out 字幕交付`。
   - **持续会话与实时取帧**：根据刚看到的画面决定下一步时，用 MCP `craft_session`（`open` → `call` 调 `playhead.nextEdit` / 编辑命令 → `render_frame` 收内联 PNG → 另存 → `close`）；审 `.ecproj` 或指定秒数画面用 `preview_frame`。
   - **本地旁白**：需离线生成人声时可用 `openedit voiceover --text "..." --model <zh_CN-huayan-medium.onnx> --out <旁白.wav>`（需本机安装 `piper-tts` 或 `OPENEDIT_PIPER` 并注意模型卡许可），再用 `audio.placeFile` 放入音轨。

## 按需查阅 FC / EC 原生进阶命令

当高层操作未覆盖具体需求时，先通过 `craft-tools`（`effect_filter` / `command_filter`）、`craft-cli` 或 `craft_session` 查询并直调本机原生工具与命令（含桌面窗口 `bridge_port` 与 `desktop_screenshot`）；各类进阶原生玩法按需读取 [FC 与 EC 原生命令专题手册](../references/craft-native-cookbook.md)（`read_guide("reference/craft-native-cookbook")` 或 `search_knowledge`），涵盖：
- **EC 进阶合成**：关键帧缓动与空间切线、空对象父子级、自由顶点/局部羽化/插值遮罩、单点 `motion_track`、图层样式与排布、多效果栈、声音驱动关键帧、表达式排错、3D 模型灯光与相机求解、Roto/Paint/Puppet 变形与无头 `autosave`。
- **FC 进阶剪辑**：剧本台词/场记板（`script.*`）、多机位 `multicam_preview` 与切镜、选轨分配、定格与变速插帧、并联混音（`mixer.*`）、Lumetri 匹配与烘焙、匹配帧/重复帧检测、AAF/OMF/EDL 交换、内嵌字幕恢复、ASR 词级导入、搜索箱与导出队列。
