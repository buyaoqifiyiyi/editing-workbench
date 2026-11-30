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
| 剧情解说、知识、教程 | [讲解与解说](../references/styles/explainer.md) |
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
   - **动效层（所有片型默认必做）**：按 [动效层默认考虑](planning.md#动效层默认考虑) 为每个段落设计 EffectCraft 动效，声明到 `overlays[]`（18 套 EffectCraft 内置声明式与 Hero 配方，另有 10 套 HyperFrames 配方，见 [配方与映射](../references/recipes.md)；也可用 `layers` / `script` 调用 308 种特效、图层样式、形状、3D 视差与表达式）。编译时自动由 EffectCraft 无头渲染为 **`ProRes 4444 RGBA (.mov)`** 透明叠加层并挂入 FilmCraft 上层轨道；多个短促叠层用 `track: "auto:<前缀>"` 自动分轨。不加动效的段落在 `notes` 或 `剪辑交付.md` 写明理由。
   - 所有联网/第三方授权素材均应附带通过校验的 `.provenance.json` sidecar。
2. 执行严格结构与媒体探测校验：`openedit validate --plan <edit-plan.json>`。
3. **可选人工可编辑轨道整理**：多轨显式 `layer_order` 计划在正式编译前，可按 [安全轨道复用](../references/plan-format.md#安全轨道复用) 运行 `openedit layout-tracks --plan <计划> --out <新计划.json>` 合并不同时段的普通视频叠层，审阅映射报告与画面后再决定是否采用。
4. **先编排看图再全量导出**：长片或重特效工程建议先执行 `openedit build --plan <计划> --out <新目录> --preview-times ...`（或 `--draft`）快速产出 `.fcproj` 与关键帧 PNG 并目视核查遮挡/字幕/重影/着色素接缝；确认无误后再执行全分辨率导出与交换文件生成：

```powershell
openedit build --plan '<项目>\edit-plan.json' --out '<项目>\build-v1' --preview-times 0.5 2.0 --export '<项目>\build-v1\final.mp4' --export-otio '<项目>\build-v1\timeline.otio' --export-fcpxml '<项目>\build-v1\timeline.fcpxml'
```

## 4. 抽帧核查、严格全解码与交付

1. **视觉抽帧与端到端质检**：对 `previews/frame-*.png` 逐帧检查文字位置、抗锯齿、透明叠层边界、遮挡层级与构图重心，并运行 `openedit audit --plan '<项目>\edit-plan.json' --build-dir '<项目>\build-v1' --export '<项目>\build-v1\final.mp4' --contact-sheet --out '<项目>\audit-v1'` 检查源区间重叠、全资产严格解码、响度削波、节拍对齐误差与 `qc_contact_sheet.jpg` 联系表拼图。
2. **导出与严格解码**：`build --export` 或 `openedit export` 会自动执行 `ffprobe` 流检查及 `ffmpeg -v error -xerror -i <导出文件> -f null -` 严格全流无错解码验证。
3. **两类验收分离交付**：交付项目目录内的明文 `<name>.fcproj`、`overlays/`（如有）、`build-report.json`、`audit-report.json`（如已运行）、`剪辑交付.md` 与 `素材来源.md` / `素材来源.json`。向用户汇报时须严格按照 [交付与两类验收分离](planning.md#交付与两类验收分离) 分开列出内容/视听表达取舍与技术验证层级，并提醒使用者按需打开 `.fcproj` 在 GUI 中做主观精修与完整连续视听验收。

## 剪完后逐句看字幕

使用 MCP 工具 `caption_review` 或 CLI `openedit caption-review --project 工程.fcproj --text 原文 --out 新目录`，在当前活动序列按完整原文匹配，取显示区间的中间帧。相同文字可传 occurrence；可用 replacement 改字，图形文字还可传 position（画布像素）。继续改稿用返回的 revised_project，回退本次改动用 source。图层四角坐标只描述图形层，遮挡及可读性查看最终合成帧。

## 在已确认的工程上继续改稿

用 `openedit timeline --project 原版.fcproj` 获取当前序列、轨道和片段 ID、帧率、原生字幕时间及工程的 `revision`。活动片段的开始帧包含在区间内，结束帧在区间外。把一次改稿的操作放进一个 JSON 数组，然后执行：

```powershell
openedit timeline --project 原版.fcproj --revision <刚读到的revision> --edits 修改.json --out 第一轮改稿
```

例如删除第 25 至 49 帧，并对明确选中的音频片段设置增益。例中 14 要替换为刚读到的音频片段 ID。

```json
[
  {"id":"sequence.cutRange","params":{"start_frame":25,"end_frame":50}},
  {"id":"clip.audioGain","params":{"clips":[14],"mode":"set","db":-4}}
]
```

范围剪除使用 FilmCraft 的序列提取，遵循工程的轨道目标和锁定设置。修改按顺序执行，某一步找不到目标会整批放弃。支持 `timeline.trim`、`timeline.razor`、`timeline.move`、`timeline.delete`、`clip.replaceFromBin`、`clip.speedDuration` 等片段命令。原生命令的参数可用 `capabilities --live --query 命令名` 查看。将本地旁白插入现有音轨用 `{"id":"audio.placeFile","params":{"path":"D:/media/voice.wav","track":4,"frame":0}}`，目标位置采用覆盖放置，保留后续片段的起点。

继续编辑使用返回的新版工程路径。用 `timeline --project 第一轮改稿/revised.fcproj --undo` 取得上一版，再用 `timeline --project 原版.fcproj --redo 第一轮改稿` 选择这一版。两个命令会核对父子工程的文件哈希。任一版本被另行编辑后，重新读取时间线，再基于当前版本开始一轮改稿。直接改工程后，用该版继续导出；原始计划文件保持原样。

## 生成本地旁白

本地旁白可用 `openedit voiceover --text "欢迎来到海边。" --model D:/voices/zh_CN-huayan-medium.onnx --out D:/cuts/旁白.wav` 生成。输出目录须已存在。生成后用上一节的 `audio.placeFile` 将 WAV 放入选定的音轨。

首次使用配音时，在工作台 Python 环境运行 `python -m pip install piper-tts==1.8.0`，或把 `OPENEDIT_PIPER` 设置为独立环境的 piper.exe 完整路径。将所选声音的 .onnx 和同名 .onnx.json 放在一起。Piper 引擎使用 GPL-3.0-or-later，各声音的授权请查看对应模型卡。中文验证使用的 huayan-medium 模型卡将训练集许可列为 Unknown，安装包未收录该声音。[Piper 引擎](https://github.com/OHF-Voice/piper1-gpl) · [huayan-medium 模型与模型卡](https://huggingface.co/rhasspy/piper-voices/tree/main/zh/zh_CN/huayan/medium)

## 长片分段导出与稳像

- `openedit resume-export --project 工程.fcproj --work 检查点目录` 按整帧区间渲染只含画面的 ProRes 视频段，把完整时间线一次混音为 WAV，最后合成 H.264/AAC MP4。可指定 `--codec av1 --bit-depth 10`。默认每 300 帧保存一个检查点，可用 `--segment-frames` 调整。MP4 和检查点在同一目录，预留中间媒体空间；最终成片确认后可归档或移走该目录。
- 中断后用相同工程、参数、工作目录重试。工作台核对工程、引用文件、渲染器和已完成段的哈希；损坏的中间段会重做。最后一次 MP4 编码中断时，重新编码已验证的中间媒体。更改素材、工程或导出设置时使用新目录。普通导出继续用 `export`。
- `openedit stabilize --input 手持镜头.mp4 --out 稳定镜头.mp4` 先估计相机运动，再平滑画面，输出可重新入轨的 H.264 素材。平滑半径用 `--smoothing` 以帧设置；算法会为防止露出黑边适当放大画面。需要带 `vidstabdetect` 和 `vidstabtransform` 的 FFmpeg。

校对整段字幕时，先读取 `timeline` 的 `captions`。列表包含字幕轨和图形文字，按时间列出原文、轨道、起止秒与同文序号。把 `text` 和 `occurrence` 传给 `caption_review`，可直接查看该处合成画面并改稿。
