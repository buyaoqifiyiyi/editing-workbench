# 开源剪辑步骤

本指南说明如何使用纯开源后端（ArtCraft **FilmCraft** + **EffectCraft** + **FFmpeg** + 本地离线 AI 工具）完成从素材诊断到工程编译、抽帧预览、成片导出与严格全解码验收的标准开源剪辑步骤与执行链路。开始制作或修订前，先按 [创作决策层](planning.md) 完成构思、选段与声画设计。

## 从工作台运行 FC 与 EC 原生工具

需要精调 EC 动画时，可在 `layers[].keyframes[].keys[]` 的单个关键帧上给出时间缓动和空间切线。`ease` 指定入段或出段的速度及影响百分比，`spatial_tangents` 使用相对当前位置的二维或三维偏移。例如，下列位置动画在一秒内从左移到右，中途向上弯曲。要让不透明度从静止开始变化，可给它的起始关键帧添加 `"ease":[{"side":"out","speed":0,"influence":75}]`。工程可重开继续编辑。

```json
{"path":"position","interpolation":"linear","keys":[
  {"time":0,"value":[20,48],"spatial_tangents":{"out":[0,-40],"break":true}},
  {"time":1,"value":[100,48],"spatial_tangents":{"in":[0,-40],"break":true}}
]}
```

时间缓动的 `influence` 范围是 0.1 至 100；可通过从零计数的 `dim` 选择单个分量。二维缩放的两个分量分别是 0、1，工作台会按工程实际属性检查索引。

多个图层要一起移动、缩放或旋转时，可以创建一个 `type: "null"` 的控制层，再在子层填写 `"parent": {"layer": "控制层的唯一名称"}`。绑定时默认保留子层当前画面位置。子层位置按父层局部坐标编写时，设 `"compensate": false`。控制层可以写在子层之后，也可以嵌套，父子关系会保存在 EC 工程中。

要按自定义轮廓显示素材，在 EC 叠层的图层上填写 `masks`。下面的遮罩由三个顶点组成，前两个顶点之间是一条向上弯曲的边。坐标使用图层空间的像素，切线是相对各顶点的偏移量。省略切线可画直边，设置 `inverted: true` 可保留轮廓外侧。此格式可用于 `render-overlay` 和剪辑计划的 `overlays[].layers`。

```json
{"masks":[{"vertices":[[12,40],[92,40],[12,90]],"inTangents":[[0,0],[0,-40],[0,0]],"outTangents":[[0,-40],[0,0],[0,0]],"closed":true}]}
```

每个遮罩可独立设置边缘。例如 `{"shape":"rect","rect":[28,24,64,48],"feather":8,"expansion":4,"opacity":60,"featherFalloff":"linear"}` 将边界外扩 4 像素，羽化 8 像素，内部不透明度为 60%。`expansion` 可为负数以收缩边界，`featherFalloff` 可选 `linear` 或 `smooth`。自定义顶点遮罩也支持这四项。

已有工程中要单独调整一段边缘，可用 `get_layer` 读取 `properties` 下 `masks` 分组中的遮罩 `uid`。通过 `mask.featherPoint.add` 传图层 ID、遮罩 UID、从零开始的边编号 `segment`、沿边位置 `t`（0 至 1）与像素半径 `radius`。用 `mask.featherPoint.list` 读取当前点，用 `mask.featherPoint.set` 或 `remove` 指定点的 `index` 修改或删除。另存工程并打开后仍可单独调整这些点。

要让遮罩从一个轮廓过渡到另一个轮廓，在 `mask.new` 中指定 `closed=true`，用 `get_property` 读取实际的 Mask Path 路径和值。沿用其路径值结构，用 `add_keyframe` 设置首尾两个轮廓；再对同一遮罩调用 `mask.interpolate`，传 `times=[起始秒,结束秒]`、`keyframeRate` 及轮廓匹配参数。生成的中间关键帧可以逐个修改。

需要让文字或图形跟随画面上一点时，可在 EC 叠层的目标图层填写 `motion_track`。它与 `render-overlay`、剪辑计划的 `overlays[].layers` 使用同一格式。例如，下列两层输出一个随素材移动的红色方块，源素材本身保持透明。工程保存可编辑的位置关键帧。

```json
[
  {"type":"footage","name":"底片","path":"shot.mp4","opacity":0},
  {"type":"shape","name":"标记","kind":"rect","size":[12,12],"fill":"#ff0033",
   "motion_track":{"layer":"底片","center":[120,80],"feature_size":[16,16],"search_size":[40,40]}}
]
```

`center` 使用素材像素。默认从合成第 0 帧分析到最后一帧。可以用 `start_frame` 和 `end_frame` 指定包含两端的合成帧范围。默认方向为 `forward`，在起始帧选点；用 `direction: "backward"` 时在结束帧选点。`feature_size` 是用于匹配的图块宽高，`search_size` 是每步查找的区域宽高，两者都可省略。跟踪点应有清楚的纹理，对遮挡或重复纹理应单独检查预览。目标已有位置关键帧或位置表达式时，使用独立的跟随图层。

遇到高层操作尚未封装的编辑任务，先用公共 MCP 的 `start_job` 运行 `craft-tools`，传入 `{"backend":"filmcraft"}` 或 `{"backend":"effectcraft"}`。结果列出本机版本声明的工具、参数结构和桌面依赖。FC 的 `command_list` 与 EC 的 `list_commands` 可按关键词查编辑命令，EC 还可用 `describe_command` 查单条参数。

查特效时，同一操作接受 `{"backend":"filmcraft","effect_filter":"Gaussian Blur"}`，换成 `effectcraft` 可查 EC。每项保留原生 ID 和参数定义，`entrypoint` 给出挂载、修改或创建它的入口。可按类别查询，例如 `AudioTransition`。FC 区分片段自带效果、混音轨插入、图形层和转场，执行前从当前工程读取目标片段或轨道 ID。

查编辑命令可传 `{"backend":"effectcraft","command_filter":"comp.new"}`。结果中的 `enabled` 反映查询时的工程状态。按原生命令声明填写 `call.arguments.params`，将填好的 `call` 放入下一次请求的 `calls` 数组。查已有工程时，两次均指定同一 `project` 或 `bridge_port`。无头会话中需要持久化的编辑应在该批调用中保存工程。

两种查询都支持用 `*` 匹配全表，默认内联返回 24 项。把 `next_offset` 作为下次的 `offset` 即可翻页，`limit` 可调整每页大小。单独指定 `out` 并省略分页参数可将完整匹配结果写入新的 JSON 文件。

FC 分镜剧本使用 `script.inspect` 读取行、场记板、镜次和标记的 ID。按台词定位素材可用 `script.cueLine`；按标记定位可用 `script.cueMark`。`script.copySection` 的结果可直接作为 `script.pasteSection` 的 `section` 参数，粘贴后重新读取新的行与标记 ID。设置镜次或单行颜色时，查 `script.setTakeStyle` 返回的 `value_hints`，选择其中区分大小写的颜色名。

下面的调用读取 EC 工程中的指定合成。

```json
{
  "operation": "craft-tools",
  "params": {
    "backend": "effectcraft",
    "project": "D:/edit/title.ecproj",
    "calls": [{"tool": "get_comp", "arguments": {"comp": "Main Title"}}]
  }
}
```

`calls` 也接受存有同一数组的 JSON 文件。需要原样测试上游当前声明时，单步可传 `"native":true`，使用目录里的原生工具名和参数。默认在同一无头工程会话里顺序执行整批调用，结果按顺序返回。需要保留改稿时，在批内调用保存工具并指定新工程路径。后续任务从该副本打开。调用失败前已经导出的文件可能仍在。较大的目录或内联 PNG 可用 `out` 写入新的 JSON 文件。在对话里看画面可直接用 `preview_frame`。在已启用控制端口的本机 FC 或 EC 窗口上操作时，传入该窗口的整数 `bridge_port` 并省略 `project`。例如 `{"backend":"filmcraft","bridge_port":9886,"calls":[{"tool":"ui_inspect"}]}` 读取当前窗口状态，端口换成实际值。要在对话中看窗口画面，调用 `desktop_screenshot(backend, bridge_port)` 即可收到 PNG 图像。显式桥接批次中的编辑作用于当前打开的工程。FC 通过启动工作台进程的环境变量 `FILMCRAFT_CONTROL_TOKEN` 获取控制令牌。

需要探测 FC 原生媒体、按预设导出或用 EC 模板渲染时，运行 `craft-cli` 并只传 `backend` 查看该后端支持的操作及参数。再次调用时传入 `action` 和 `args` 字符串数组。例如，`{"backend":"filmcraft","action":"probe","args":["D:/edit/clip.mov"]}` 会返回 FilmCraft 对素材的探测结果。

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

`sequence.cutRange` 提取范围并将后续内容前移。需要保留空段时，使用同样帧参数的 `sequence.liftRange`，后续片段和字幕留在原时间点。两项操作都遵循工程的轨道目标和锁定设置。修改按顺序执行，某一步找不到目标会整批放弃。支持 `timeline.trim`、`timeline.razor`、`timeline.move`、`timeline.delete`、`clip.replaceFromBin`、`clip.speedDuration` 等片段命令。原生命令的参数可用 `capabilities --live --query 命令名` 查看。将本地旁白插入现有音轨用 `{"id":"audio.placeFile","params":{"path":"D:/media/voice.wav","track":4,"frame":0}}`，目标位置采用覆盖放置，保留后续片段的起点。

替换镜头时，`clip.replaceFromBin` 接收 `clips` 和项目素材 ID `item`，可传 `keepSourceIn: true` 保留原素材入点。`clip.replaceFromSource` 使用新素材在源监看中的入点。`clip.replaceFromSourceMatchFrame` 还接收 `sourceFrame` 和 `programFrame`，将新素材中的指定帧对齐到活动序列的指定帧。两边各按自己的帧率计数。改稿回执的 `replacements` 列出实际更换的片段 ID、素材不足的帧数和受限子片段入点的调整。FilmCraft 可能依照关联选择同时替换音频。

用 `sequence.addEdit` 在指定帧切开 `tracks` 列出的音视频轨，轨道 ID 从 `timeline` 读回。`sequence.addEditAllTracks` 只接收 `frame`，采用 FilmCraft 的全轨切开规则，包括可切分的字幕。`sequence.closeGap` 接收轨道 ID `track` 和空隙内的 `frame`，其他轨道的同步锁仍生效。要合并同一来源的连续切点，用 `sequence.joinThroughEdits`，将同轨道上切点两侧的片段 ID 按从左到右的顺序放进 `cut`。

`timeline.roll` 使用相邻的 `left` 和 `right` 片段 ID 移动切点。`timeline.slide` 使用 `clip` 调整片段在时间线上的位置并修剪两侧镜头。`timeline.slip` 使用 `clip` 改变源素材入出点，保持时间线位置。三者都接收 `deltaFrames` 或 `delta`，单位分别是序列帧和 FilmCraft tick。传 `followLinks: false` 只修改指定片段或剪切点。实际移动量会受片段和素材余量限制，从新版回执读回。

审片意见可保存在当前序列的 `markers` 中。下例从第 6 帧开始标记 9 帧。重新读取 `timeline` 可得到标记 ID、作者、批注、颜色和区间 `[start_frame, end_frame)`。点标记两端帧号相同。

```json
[{"id":"markers.addRange","params":{"frame":6,"durationFrames":9,"name":"转场","comment":"检查环境声是否连续","author":"审片"}}]
```

用 `markers.edit` 或 `markers.delete` 传入读到的 `marker` ID，可在新工程版本修改或删除指定标记。另支持 `markers.add`、`markers.addChapter` 和 `markers.addFlashCue`。要给他人交付清单，用 `craft-tools` 打开修订后的工程，调用 `command_run` 执行 `markers.exportCsv`，将 `params.path` 指向新的 CSV 文件。

继续编辑使用返回的新版工程路径。用 `timeline --project 第一轮改稿/revised.fcproj --undo` 取得上一版，再用 `timeline --project 原版.fcproj --redo 第一轮改稿` 选择这一版。两个命令会核对父子工程的文件哈希。任一版本被另行编辑后，重新读取时间线，再基于当前版本开始一轮改稿。直接改工程后，用该版继续导出；原始计划文件保持原样。

## 生成本地旁白

本地旁白可用 `openedit voiceover --text "欢迎来到海边。" --model D:/voices/zh_CN-huayan-medium.onnx --out D:/cuts/旁白.wav` 生成。输出目录须已存在。生成后用上一节的 `audio.placeFile` 将 WAV 放入选定的音轨。

首次使用配音时，在工作台 Python 环境运行 `python -m pip install piper-tts==1.8.0`，或把 `OPENEDIT_PIPER` 设置为独立环境的 piper.exe 完整路径。将所选声音的 .onnx 和同名 .onnx.json 放在一起。Piper 引擎使用 GPL-3.0-or-later，各声音的授权请查看对应模型卡。中文验证使用的 huayan-medium 模型卡将训练集许可列为 Unknown，安装包未收录该声音。[Piper 引擎](https://github.com/OHF-Voice/piper1-gpl) · [huayan-medium 模型与模型卡](https://huggingface.co/rhasspy/piper-voices/tree/main/zh/zh_CN/huayan/medium)

## 长片分段导出与稳像

- `openedit resume-export --project 工程.fcproj --work 检查点目录` 按整帧区间渲染只含画面的 ProRes 视频段，把完整时间线一次混音为 WAV，最后合成 H.264/AAC MP4。可指定 `--codec av1 --bit-depth 10`。默认每 300 帧保存一个检查点，可用 `--segment-frames` 调整。MP4 和检查点在同一目录，预留中间媒体空间；最终成片确认后可归档或移走该目录。
- 中断后用相同工程、参数、工作目录重试。工作台核对工程、引用文件、渲染器和已完成段的哈希；损坏的中间段会重做。最后一次 MP4 编码中断时，重新编码已验证的中间媒体。更改素材、工程或导出设置时使用新目录。普通导出继续用 `export`。
- `openedit stabilize --input 手持镜头.mp4 --out 稳定镜头.mp4` 先估计相机运动，再平滑画面，输出可重新入轨的 H.264 素材。平滑半径用 `--smoothing` 以帧设置；算法会为防止露出黑边适当放大画面。需要带 `vidstabdetect` 和 `vidstabtransform` 的 FFmpeg。

校对整段字幕时，先读取 `timeline` 的 `captions`。列表包含字幕轨和图形文字，按时间列出原文、轨道、起止秒与同文序号。把 `text` 和 `occurrence` 传给 `caption_review`，可直接查看该处合成画面并改稿。

用 `start_frame`、`end_frame` 可调整原生字幕的显示区间。例如，`start_frame=39, end_frame=48` 表示第 39 至 47 帧可见，帧号从零开始。只传一端可保留另一端。CLI 对应 `--start-frame` 和 `--end-frame`。预览取调整后的区间中点，字幕交付和后续修改使用返回的 `revised_project`。

交付原生字幕轨时，执行 `openedit caption-export --project 成片.fcproj --out 字幕交付`，每条有内容的原生字幕轨会分别导出 SRT、WebVTT 和 TTML。可以指定 `--tracks 13 --formats vtt ttml`。操作会用原工程帧率回读字幕，报告记录逐轨文件、摘要及上游警告。图形文字沿用交换导出的伴随 SRT。

播出交付可指定 `--formats scc mcc stl`，定时文本 XML 可指定 `dfxp`。工作台将每个文件重新导入，检查可见文字、分行和帧时间。若上游编码丢字或改变时间，该批文件不会进入交付目录，错误会给出字幕轨和格式。中文项目可选 TTML 或 DFXP 保留汉字。

审 EffectCraft 合成时，MCP 的 `preview_frame` 接受 `.ecproj`、`seconds` 和可选合成名 `comp`，直接返回透明 PNG。CLI 可用 `openedit preview --project 标题.ecproj --comp "Main Title" --times 0.25 0.75 --out 动效审片`。审整张剪辑画面时，对最终 `.fcproj` 的相同时刻采帧。新叠层可用 `render-overlay --preview-time 0.25 --no-video` 指定抽帧秒数。

逐剪点审片时，在同一次 FilmCraft `craft-tools` 调用中依次执行 `command_run`（`id: playhead.nextEdit`）和 `render_frame`（例如 `{"max_side":960}`），PNG 会显示播放头所在帧。需要看切换前一帧时，接着执行 `playhead.stepBack` 并再次渲染。所选片段的 `playhead.selectedClipEnd` 停在最后一帧可见画面。

如果下一步取决于刚看到的画面，可用 MCP 工具 `craft_session` 保留同一个无头工程。以下每行是一次单独的工具调用，请把 `<id>` 换成第一步返回的 `session_id`。

```jsonl
{"action":"open","backend":"filmcraft","project":"D:/edit/cut.fcproj"}
{"action":"call","session_id":"<id>","tool":"command_run","arguments":{"id":"playhead.nextEdit"}}
{"action":"call","session_id":"<id>","tool":"render_frame","arguments":{"max_side":960}}
```

收到 PNG 后，可按画面继续编辑、撤销或查看另一个切点，保留播放头、选择和撤销历史。EffectCraft 用同样方式打开 `.ecproj`。传 `{"action":"list","session_id":"<id>"}` 读取该后端原生工具的名称和参数。需要交付时在会话内调用 FC 的 `file.saveAs` 或 EC 的 `save_project` 保存副本，再传 `{"action":"close","session_id":"<id>"}`。每个会话拥有独立工程状态。需要直接使用 MCP 客户端时，可以把 `openedit craft-session --backend filmcraft --project D:/edit/cut.fcproj` 作为 stdio 服务器命令。

EC 无头会话可以在打开时传 `autosave=true`，或用原生流命令 `openedit craft-session --backend effectcraft --autosave`。收到编辑回执后，可查 `get_project` 的 `autosave.latestPath` 和 `autosave.error`。中断后重新开启带自动保存的会话，从 `autosave.previousSessions` 选中要恢复的 `autosave` 路径，调用 `open_project` 打开检查点，再用 `save_project` 另存正式工程。已有会话的检查点可能仍在更新，恢复前确认要使用的版本。

FC 的工作台无头会话也可在打开时传 `autosave=true`。工作台为每个会话保留最近一次未保存修订的副本，保存结果见编辑回执的 `_meta.filmcraftAutoSave` 或 `project_inspect` 的 `autosave`。若 `error` 有值，编辑可能已经生效，先检查会话，必要时用 `file.saveAs` 保存。中断后在同一工作台状态目录重新开启带自动保存的会话，从 `autosave.previousSessions` 选择检查点。open 的 `project` 也可以直接传检查点的路径。恢复后用 `file.saveAs` 另存正式工程。列表包含近期检查点，有的会话可能仍在编辑。

查当前工程可执行的编辑命令时，用 `call` 调用 FC 的 `command_list` 或 EC 的 `list_commands`，传 `{"enabled_only":true}`。省略该参数可查看完整命令目录，EC 加 `{"schemas":true}` 可读取输入声明。校对重句时，先用 FC 的 `captions.list` 按轨道和时间定位字幕 ID，再执行 `captions.goTo` 和 `render_frame`。对该 ID 调用 `captions.setText` 后再取一帧，即可在保存前检查画面。

多机位工程中，用 `multicam_preview(project, frame, out)` 查看同一个节目帧上各机位切入后的画面，包括节目叠层。星号标记该帧原先选中的机位；返回的 `cells` 给出名称、屏幕机位号 `camera`、原始角度 `angle` 和像素区域。隐藏机位后，屏幕机位号会重新编号。机位较多时可传 `layout="2x2"` 和从 0 开始的 `page`。CLI 等价命令为 `openedit multicam-preview --project 导播.fcproj --frame 36 --out 机位对照`。

在活动 FC 会话校对未保存的改动时，给 `multicam_preview` 传入 `session_id`、`frame` 和 `out`。工作台从临时副本取图，原会话保留当前播放头、机位选择与撤销记录。随后在原会话通过 `multicam.cutToCamera` 传屏幕机位号 `camera` 和预览回执里的 `time` 即可切镜。若要随画面切换声音，建组时给 `clip.createMulticam` 指定 `audio="switch"`，切镜前执行 `multicam.audioFollowsVideo` 并传 `{"enabled":true}`。

工程有离线素材时，`missing_media` 会列出素材 ID 和路径。只有在该帧实际画出了离线占位图的机位才显示 `OFFLINE`，并在对应单元格返回 `offline_warning`。素材搬家后可查 `media.linkMedia` 的 `auto_relink_folder` 模板，将 `folder` 填为新目录。检查返回的 `remaining` 和 `needsReview`。对手动标为离线的条目，用 `media.search` 核对候选，再用 `media.relink` 指定素材 ID 和路径。

EC 0.26.0 中，替换整个文字图层可执行 `text.edit`，参数为 `{"layer":"标题","select":"all"}`，然后执行 `text.insert` 写入新正文。返回的 `anchor` 和 `caret` 是字符索引，“中文🙂A”的末端为 4。局部选区用 `text.setSelection` 的 `start` 和 `end`。这个版本的命令说明也列出 `select:"all"`，但原生参数校验会拒绝；工作台查询 `text.setSelection` 时在 `alternative_calls.select_all` 提供当前活动文字图层可直接使用的调用。

混排字幕用 Unicode 码点计算选区。分解形式的 `e` 加组合音标占两个位置。只有给 `text.deleteSurrounding` 传 `bytes=true` 时，前后删除长度才用 UTF-8 字节计数，选区本身仍按码点读回。

在 EffectCraft 中，依次执行 `execute_command`（`command: time.nextKey`）和 `render_frame`（例如 `{"transparent":true}`），可直接查看跳到关键帧后的合成。使用 `time.workAreaEnd` 可查看工作区的最后一帧。保持在同一次调用内，渲染步骤可沿用刚刚移动的播放头。

成片导出后可运行 `openedit media-qc --input final.mp4`。MCP 使用 `start_job` 调用 `media-qc`。在 `checks.black`、`checks.freeze` 和 `checks.silence` 的 `intervals` 中读取起止秒数，从同一版工程用 `preview_frame` 查看命中区间前后画面。标记为 `attention` 的静帧、黑场或停顿需结合剪辑意图复核。

分析镜头运动较多的参考片时，可为 `reference` 或 `shot-search` 选择 `--detector adaptive`。需要英文字幕时，对多语 Whisper 模型运行 `transcribe --task translate`，按段审校输出的 `字幕.srt`。为 HyperFrames 的正式叠层启用转场检查，可在叠层 JSON 中写入 `"check": true`，从 `overlay-report.json` 查看错误、警告及发生位置。

修剪时先调用 `trim.selectEditPoint` 选择片段、边和模式，再用 `trim.monitor` 读取 `outgoing`、`incoming`。两侧都有视频时，在同一会话用 `render_frame` 渲染各自的节目时间，`seconds = time / 254016000000`。在叠轨工程里，这是包含可见叠层的节目画面。滚动切点后可用 `sequence_inspect` 核对前后片段边界。动态试剪可执行 `trim.shuttle`，用相同的秒制时钟调用 `trim.tick`，最后用 `trim.cancelDynamic` 取消或用 `trim.shuttleStop` 提交。

EC 图层样式的属性可以直接改。添加样式后，在 `craft_session` 中调用 `get_layer`，传图层名称和 `flat=true`。选取返回的 `layerStyles/` 路径，使用 `set_property` 修改，再用 `render_frame` 查看透明 RGBA 画面。例如颜色叠加的 `layerStyles/colorOverlay/color` 传 `[0,1,0,1]` 得到绿色。渲染队列需要中途查看或取消时，在同一活动会话调用 `renderQueue.render` 并传 `wait=false`；调用 `renderQueue.stop` 后用 `renderQueue.list` 等待对应条目变为 `UserStopped`。

### EC 图层排版

在活动会话中，从 `get_comp` 取当前合成的图层 ID，然后调用 `effectcraft_layout`。例如 `{"session_id":"…","layers":[2,53,104],"action":"align","edge":"left","to":"selection"}` 会把未锁定目标的左边缘对齐到这些目标的最左侧。按画布对齐时传 `to="composition"`。分布至少需要三个未锁定目标，例如 `action="distribute", edge="hcenter"` 会保持两端位置，使各层中心等距。可选的六个方向为 `left/hcenter/right/top/vcenter/bottom`。

回执中的 `locked` 给出跳过的 ID，`moved` 给出实际移动的 ID。锁定层的自身变换不参与这次编辑，子层仍会继承父层的运动。完成后在同一会话用 `render_frame` 检查画面，需要撤销时调用原生 `undo`。对工程副本执行同样的排版时使用 `effectcraft-layout`，传原工程、图层 ID 和新的输出工程路径。

FC 图形层的 `graphics.list` 返回从 0 开始的图层序号。对齐一个图形片段里的指定层时，传 `graphics.align` 的 `clip`、`layers`、`align` 和 `to`。图层间要留出相同空隙时，用 `graphics.distribute` 并传 `space=true`。在 EC 中，多层按先后顺序出场可用 `layer.sequence`，让三层按时间逐个错开可用 `layer.quickOffset`。叠化用原生 `layer.sequence` 传 `overlap=true`、以秒计的 `duration` 以及 `transition="crossDissolve"`。逐帧检查时读取 `render_frame` 指定时刻的透明画面。

### 嵌套工程的预览和改稿

FC 中将选片与 `clip.nest` 放在同一个会话，使用 `sequence.revealNested` 进入播放头对应的子序列帧。想让所有引用点同步改稿时，用 `sequence.nestSequences` 传 `on=true` 后再放置序列。

EC 中用 `comp.miniFlowchart` 查询当前合成的直接引用关系，沿 `graph.edges` 的 `comp`、`layer`、`source` 找到对应图层和源。预览当前帧时可直接执行 `comp.copyFrame` 目录里的 `alternative_calls.inline_frame`，Agent 能拿到透明 PNG。展开预合成前，用 `layer.unprecompose` 的 `inspect_unpack` 模板指定目标图层，读取会丢失哪些属性，再决定如何处理。

### EC 调整同一图层的多个效果

用 `get_layer` 读取图层的属性树，找到 `match="effects"` 的组。其子项给出每个效果的名称、UID 和当前路径。图层已有辉光时，新加的 Tint 可能在 `effects/#2`。用 `effect.apply` 返回的路径构造 `set_property` 的参数，例如将该路径拼上 `/black` 设置暗部映射。用 `effect.reorder` 调整顺序后，重新读取属性树获取新路径。复制、重排、旁路和移除指定实例时可以直接传效果 UID，避免同名效果产生歧义。

检查当前环境的插件和辅助程序时，查询 `effect.manage` 的命令目录，在同一会话执行 `alternative_calls.plugins` 和 `alternative_calls.helpers`。查看可用效果及参数时调用 `effect.list`，可传 `filter`。旁路前后在同一时间、分辨率和透明设置下调用 `render_frame`，即可比较该效果的贡献。

### FC 选轨与源轨分配

在同一 `craft_session` 中，`timeline.setTargeting` 的 `targeted` 决定哪些轨道参与后续的定向操作，`sourcePatch` 决定插入素材的画面或声音落到哪条轨道。例如给 V3 和 A4 分别设置 `sourcePatch=true`，随后调用 `timeline.place` 放入音视频素材，省略 `track` 和 `audioTrack` 即沿用这两个目标。

要确认结果，从该命令的 `alternative_calls` 取 `inspect_targeting`，用返回的 `active_sequence` 在 `targeting` 中读取当前设置。新会话可能尚未写入该序列的选轨记录。用 `inspect_switches` 查看各轨实际的画面输出、静音和独奏开关。要只关闭某轨画面，先核对定向操作的目标集合，再执行 `timeline.toggleOutputTargetedVideo`。

### 在 FC 中修改既有片段的速度和定格

读取 `timeline` 后，用片段的 `id` 定位目标。`speed_percent` 的 100 表示原速，`reverse` 表示倒放，`maintain_pitch` 是保留音高开关。源入点和出点使用 `source_in_ticks`、`source_out_ticks`，每秒 254016000000 ticks。区间 `start_frame` 到 `end_frame` 使用序列帧号，右端不含。原生序列未提供的字段会返回 null。

将速度从 86.8% 恢复到原速，可提交 `{"id":"clip.speedDuration","params":{"clips":[118],"speed":100,"reverse":false,"ripple":false}}`。用 `timeline.rateStretch` 改变片段一端的时长，传 `clip`、`edge` 和 `deltaFrames`。例如 `edge="out", deltaFrames=24` 将尾端向后拉 24 帧。使用读取时间线时得到的 `revision` 并提供新输出目录，就能预览修改后的副本。

在 MCP 的 `start_job` 中，`timeline` 的 `params.edits` 可以直接传编辑对象数组，也可传 JSON 文本或本地 JSON 文件路径。给关联音画一起加速时，从两条轨道读取片段 ID，一起传给 `clip.speedDuration` 的 `clips`。例如 `speed=200, maintainPitch=true` 会将时长减半并保持音频基频。

并联混音用 `craft-tools` 打开 FC 工程，先用 `mixer.inspect` 读到音轨标识，再用 `mixer.addSubmix` 创建返回通道。将结果中的 `ref` 传给 `mixer.addSend.target`，同时指定源 `strip`、`levelDb` 和 `preFader`。记下返回的 `send` 序号，传给 `mixer.setSend` 可静音对比干声，传给 `mixer.removeSend` 可移除发送。保存到新工程后，可重开检查 `strips[].sends` 或导出 WAV。

### 给 FC 工程副本调色

从 `timeline` 读出视频片段 ID、起止帧和 `revision`。传入原工程、新输出目录和编辑数组即可保存独立调色版本。匹配另一镜头时用 `{"id":"lumetri.applyMatch","params":{"clip":5,"referenceFrame":30,"faceDetection":false}}`。参考帧使用序列帧号，须落在目标片段范围以外的另一视频镜头。用 `preview_frame` 在相同时间点对照原版和修订，再单独检查参考镜头。可用 `timeline` 的 `undo` 返回前一版。

在 `craft-tools` 查询 `lumetri.applyPreset` 后用 `list_presets` 取得准确名称。通过 `lumetri.presetThumbnails` 生成预设对照图，选定后用 `lumetri.applyPreset` 传入 `clips` 与 `name`。在 `timeline` 内使用 `lumetri.setInputLut` 或 `lumetri.setLook` 时，给目标 `clip` 加上本地 `path` 或工程 LUT 的 `lut` 引用。用 `lumetri.setSection` 设置 `basic` 或 `creative` 的 `on` 可旁路对应环节。通过 `craft-tools` 的 `lumetri.exportCube` 烘焙片段调色时，查看结果的 `leftOut` 了解省略了哪些效果。导出 LUT 库的单独条目用 `lut.export`，支持 Cube 和 3DL。

### 在 FC 解释素材色彩和像素宽高比

通过 `media.colorInfo` 查看素材库 `item` 的检测值、覆盖值与生效值。用 `color.spaces` 取得色彩空间 ID，再在 `clip.interpretFootage` 中传 `items`、`colorSpace` 和像素宽高比 `pixelAspect=[分子,分母]`。这是素材库项目的设置，会影响该素材在时间线上的引用。另存后重开抽帧检查。用 `colorSpace="auto"`、`pixelAspect="file"` 恢复文件解释。

### 在 FC 节目与素材之间匹配帧

在同一个 `craft_session` 中，在节目监看器定位目标帧并选中片段，调用 `sequence.matchFrame`。用 `source.inspect` 读取源素材 ID 与游标。反查时，先用 `source.open` 打开素材并用 `source.setPlayhead` 设定源帧，再调用 `sequence.reverseMatchFrame`，用 `sequence_inspect` 核对节目游标。若需指定项目素材的海报帧，用 `clip.setPosterFrame` 传 `item` 和源时间 `time`（FilmCraft ticks），用 `clip.clearPosterFrame` 清除。另存重开后可继续使用保存的节目帧和海报帧。

要检查片段是否复用了同一素材中的帧，用 `sequence.duplicateFrames` 读取各片段在节目时间线上的重复区间。结果包含 `clip`、组别颜色，以及起止 tick。修剪或合拢空隙后重新查询即可得到移动后的节目区间。用 `sequence.showDuplicateFrameMarkers` 的 `on` 参数开关标记。

### 交换 FC 工程与音频剪辑

打开要交付的序列，在 `craft_session` 中传新文件的 `path`，使用 `file.exportOtio`、`file.exportFcpxml`、`file.exportFcp7Xml`、`file.exportEdl`、`file.exportAaf` 或 `file.exportOmf`。也可用 `file.exportInterchange` 并显式指定 `format`。素材清单用 `file.exportAle`，可按 `items` 选素材。要提取节目图像，用 `file.exportFrame`，指定 `target="program"` 和时间 tick。

交换文件可在新会话导入，AAF 也可走 `file.importAaf`。对照节目起止帧、素材入出点、`offlineMedia` 与 `report`，并从重开工程抽帧或导出音频复核。OMF 只写音轨。EDL 不保存帧率或分辨率，默认回读可能采用和源工程不同的序列设置。需要交付字幕时另行导出字幕轨。

需要交付可编辑的 FC 工程时，用 `file.exportSelectionProject` 指定 `items` 和新工程的路径。实测选中序列和它引用的素材项会保留，其他项目项会移除。交付时一同保留素材的可访问路径，并重开抽帧。

### 从 FC 时间线生成带字幕子序列

从 `timeline` 读取工程及其 `revision`，在修订的 `edits` 中传入：

```json
{"id":"sequence.makeCaptionedSubsequence","params":{"name":"交付片段","start_frame":4,"end_frame":14}}
```

`end_frame` 为不包含的结束帧。新版本打开独立子序列。与范围相交的原生字幕会裁切到新起止点，相对新序列从零计时，并保留轨道顺序、语言、样式和 WebVTT 设置。原序列的入出点及字幕仍可重开核对。已设置独立音视频入出点时，先清除它们再提交共同范围。

### 在 FC 导出工作区和预渲染

用 `sequence.setWorkArea` 或 `sequence.setWorkAreaIn` / `sequence.setWorkAreaOut` 设置工作区，再用 `file.exportMedia` 的 `range="workArea"` 导出。预渲染的 `sequence.renderInToOut` 和 `sequence.renderEffectsInToOut` 使用节目入出点。后者只为超出预览预算的片段生成缓存。

用 `sequence.renderSelection` 预渲染选中片段，或用 `sequence.renderAudio` 生成音频缓存。`wait=true` 可等渲染结束，用 `sequence.renderBar` 查看缓存文件数和已渲染帧数。需要重建时，用 `sequence.deleteRenderFilesInToOut` 清理与节目入出点相交的缓存文件，或用 `sequence.deleteRenderFiles` 清理该序列全部预渲染缓存。

### 在 FC 用离线素材预剪

原片尚未到位时，用 `file.newOfflineFile` 建立素材项，指定预期的文件名、音视频类型、帧率和时长。用 `clip.editOffline` 记录卷号、场次、镜号和备注，再用返回的素材项 ID 放入时间线。交付原片后，用 `media.relink` 指定同一素材项和实际文件路径，另存工程。重开后用 `media.status` 核对已在线，核对原入出点并抽帧或导出确认画面。

同目录下的编号图像可用 `file.importImageSequence` 导入，传第一张图的 `path`。检查回执中的帧数和 `missing`，用返回的素材项 ID 放入时间线，重开抽查首、中、尾帧。

### 从素材文件恢复内嵌文本字幕

先从 `timeline` 读取片段 ID 和 `revision`，再提交带新输出目录的 `timeline` 修订。

```json
{"id":"captions.restoreEmbedded","params":{"clip":7,"stream":2,"name":"源字幕"}}
```

`stream` 使用工作台 `inspect` 回执里 `items[].subtitle_streams[].index` 的文件内流索引。同一行会列出编码、语言和标题。文件只有一个字幕流时可省略。工作台从片段或子片段的原素材提取文本，按源入出点、播放速度和正放或倒放方向映射到序列帧。对定格片段，定格源帧上的字幕会显示整个片段。非线性变速、素材帧率覆盖和同轨重叠会报错。图片字幕需要先转换为文本。修订回执的 `embedded_captions` 提供新轨道 ID、字幕流和条数。重开 `revised.fcproj` 后用 `timeline` 核对文字与起止帧。

### 把离线词级转录写进 FC

对片段的原始素材运行 `transcribe` 并设 `word_timestamps=true`，取得 `transcript-report.json`。读取目标工程的 `timeline`，从片段行取素材的 `item` 和片段的 `id`。在带 `revision` 和新输出目录的 `timeline` 修订中提交下列编辑，把词、时间和识别置信度存入素材，并为这次时间线放置单独生成字幕轨。

```json
{"id":"transcript.importWords","params":{"item":4,"report":"D:/edit/asr/transcript-report.json","clip":7,"captionTrack":"旁白","maxChars":24,"maxGapSeconds":0.5}}
```

省略 `clip`、`captionTrack` 和排版参数时只导入素材转录。导入会核对素材路径、字节数和 SHA-256，并替换该素材原有的转录。新字幕使用报告中的原始词间隔、标点及当前序列上的时间。ASR 分段、停顿达到设定秒数或长度超出设定字符数时换条；单个长词保持完整。关联音画可使用有转录的音频片段 ID。重开新工程后用 `timeline` 检查字幕文本与起止时间，用 `preview_frame` 检查画面。

通过 `craft-tools` 在同一 FC 会话运行 `transcript.inspect`、`transcript.search`，可获当前时间线的词序号。用 `transcript.select` 设置序列入出点，用 `transcript.lift` 在原位置留空，用 `transcript.extract` 剪除并合拢。说话人序号配合素材 `item` 使用。原生识别器状态可从 `transcript.generate` 的 `inspect_models` 模板查看。

### 按组修改 EC 动画

在同一个 `craft-tools` 批次或持续会话中，用 `get_property` 取得图层、属性 UID 和各键的图层内时间。查 `keys.selectLabelGroup` 可取得 `select_seed` 和 `inspect_selection` 模板。选中一个键，用 `keys.selectEqual` 扩展到同值键，再用 `keys.setLabel` 标记。保存重开后选中其中一个键，调用 `keys.selectLabelGroup(scope="all")`，检查选中键的图层、属性和时间，再执行 `keys.move`、`keys.setMuted` 或单侧缓动。用 `get_property(time=...)` 和透明 PNG 查看静音对动画求值的影响。

让多层动画依次开始时，先选中各层需要错开的键，再用 `keys.quickOffset` 指定最后一层偏移的合成秒数。要使缩放在中点达到起止比例的几何平均值，可选中同一缩放属性的两个键后执行 `keys.exponentialScale`。导入相机位置轨迹可给 `keys.rpfCameraImport` 传本地 CSV，表头为 `time,x,y,z`，时间用秒。用返回的图层 ID 和命令目录里的 `inspect_position` 模板读取轨迹。

定格有三种剪辑结果。以时间线第 16 帧为例：

| 想得到的结果 | `timeline` 编辑及参数 |
| --- | --- |
| 整个片段显示第 16 帧 | `clip.frameHoldOptions`，传 `clips=[片段ID], frame=16` |
| 播放到第 16 帧，此后保持该帧直到原片段结束 | `clip.frameHold`，传 `clips=[片段ID], frame=16` |
| 停半秒，再接着播放剩余内容 | `clip.insertFrameHoldSegment`，传 `clip=片段ID, frame=16, seconds=0.5` |

`frame` 采用从 0 开始的序列帧号，工作台按该序列的实际帧率换算。更改慢动作插帧方式用 `clip.setTimeInterpolation`，传 `clips` 和 `mode`，模式可选 `frameSampling`、`frameBlending`、`opticalFlow`。在要看的时间点取帧时，选在两个源帧之间才能看出插值差别。

### 用 EC 的声音驱动画面

把音频放入合成后，执行 `keys.audioToKeyframes`。用返回的 `layer` ID 填入目录中的 `inspect_controller` 模板，在效果属性树中找到左、右和双声道滑块，再用 `get_property` 读取相应路径。比如用双声道驱动图层亮灭，可对 `transform/opacity` 设置表达式 `thisComp.layer("Audio Amplitude").effect("Both Channels")("Slider") * 3`。多个控制层时，确保表达式指向所需的唯一层名。

先用 `expr.errors` 查表达式并在有声和静音区各取一帧。需要手工改个别节拍时，用 `prop.convertExpressionToKeyframes` 把不透明度烘焙成关键帧，保存重开后用 `add_keyframe` 在目标时刻更新值。

### 在镜头内跟踪遮罩

用 FC 的 `masks.add` 在目标效果上画出起始形状，或用 `masks.list` 查现有遮罩。局部模糊时选片段上的 `gaussian_blur` 效果，抠出局部画面时选 `opacity`。记下返回的 `clip`、数字 `effect` 和从 0 开始的 `mask`。

给 `timeline` 提交 `{"id":"masks.track","params":{"clip":5,"effect":1,"mask":0,"startFrame":4,"endFrame":12,"method":"position"}}`，将示例 ID 换成当前工程的值。两个端点都是序列帧号，必须在同一片段内。起始帧大于终止帧时向后跟踪，可选方法还有 `positionRotation` 和 `positionScaleRotation`。完成后会生成可编辑的工程副本；在副本上取起始、中间和结束帧检查目标轮廓。

### 复用图形模板并单独改一个实例

在模板源合成里用 `essential.addProperty` 暴露文字或不透明度等属性，用 `essential.addMedia` 暴露替换图片，再用 `essential.exportTemplate` 导出。将模板导入目标合成时设置 `addToComp=true`，保存返回的实例图层 ID。用 `essential.instance` 查看该图层的控件 ID、名称和覆盖状态。用 `essential.set` 改实例的数值或素材，保存后在目标合成取帧检查。

恢复一个控件用 `essential.revert`，将实例值写回源合成用 `essential.pushToComp`。省略 `control` 会作用于该实例的全部覆盖项。单条工作台命令支持唯一名称或数字 ID，原生调用请传数字 ID。批处理中用读回的控件 ID，或绑定前一步返回的数字控件字段，例如素材替换结果的 `$1.control`。镜像和对应的源控件共享同一个值。

### 修改 FC 图形片段中的文字

用 `timeline` 读取工程版本和视频片段 ID，再用 `graphics.list` 查目标片段中的图层。把返回的数字 `layer` 和 `clip` 传给每条改稿操作。下面两步先改第二层文字，再给开头两个字着色。

```json
[
  {"id":"graphics.setText","params":{"clip":5,"layer":1,"text":"进站通知\n第二行"}},
  {"id":"graphics.setCharStyle","params":{"clip":5,"layer":1,"start":0,"end":2,"style":{"bold":true,"color":"#ffcc00"}}}
]
```

字符范围含起点、到终点之前结束。传 `clear=true` 可移除范围样式。同一入口支持字号及行距的增减、左中右对齐、点文字与段落文字转换，以及按图层编号删除。每步使用当时的层号，删除图层后应重新查询编号。传入原版本的 `revision` 和新的输出目录，重开输出工程即可复核。

### 在对白出现时压低配乐

读取 FC 时间线，找到对白和配乐的音频片段 ID。通过 `timeline` 的 `edits` 调用 `essentialSound.setType`，分别设置 `type=dialogue` 和 `type=music`。给配乐调用 `essentialSound.applyPreset`，传 `type=music` 和 `preset="Duck Under Dialogue"`。用 `essentialSound.set` 的 `values={"ducking.reduceDb":-12}` 指定压低量，再对配乐调用 `essentialSound.generateDucking`。在回执的 `audio_analysis` 中核对白触发片段与音量关键帧。需要对白响度匹配时，可对对白调用 `essentialSound.autoMatch`，传目标 LUFS 数值 `target`，回执含实测响度与增益。

如需复用另一工程的声音设置，在 `craft-tools` 中查找 `essentialSound.savePreset` 并读取 `copy_to_project` 模板。填入源片段、目标工程、目标片段和另存路径，在同一批调用里保存预设、打开目标、应用并另存。自定义声音预设仅在当前原生进程可用，已经应用到片段的设置随工程保存。

### 按目标时长重混 FC 配乐

在 `craft-tools` 里用 `sequence_inspect` 读取音频片段的 `clip` ID，再通过 `command_run` 执行 `clip.remix`，传入 `clip` 和目标 `seconds`。需要调整已有重混时，用 `clip.remix.properties` 修改时长及 `segments`、`variations`（0 到 100）。回执提供实际 `seconds` 与 `cuts`。FC 按节拍拼接，实际时长可能与目标相差一拍以内。遇到相邻片段挡住延长时，先检查可用空位。用 `clip.remix.revert` 恢复原长，编辑完成后在同一批次调用 `file.saveAs` 另存工程。

### 对齐并合并 FC 外录声音

在 `craft-tools` 里用 `sequence_inspect` 取得机内画面与外录声音的时间线 `clip` ID。给 `clip.synchronize` 传两者的 `clips`、参考 `reference` 和 `method="audio"`，检查返回的 `startFrame` 及 `audio.reliable`。要生成可反复上轨的素材，用 `clip.mergeClips` 传入素材库的 `items` ID 和 `method="audio"`，并按需设 `removeVideoAudio=true`，再把返回的 `item` 传给 `timeline.place`。

### 在 FC 重开工程并使用素材搜索箱

打开工程后，可在 `craft-tools` 或持续的 `craft_session` 调用 `openedit_search_bins`，查看已有搜索箱的 `bin`、名称和条件。调用 `project.searchBinItems` 查询当前匹配的素材 ID。用 `file.newSearchBin` 或 `project.editSearchBin` 设条件，`rows` 中每行传 `column`、`operator`、`text`，`matchAll` 控制取交集还是并集。素材改名后再查一次即可取得最新结果。可把返回的素材 ID 交给 `timeline.place` 上轨，如需保留搜索箱改动，在同一会话另存工程。

### 在 FC 生成简化序列和交接副本

先用 `sequence_inspect` 记下原序列 ID。执行 `sequence.simplify` 会生成并打开新的序列，返回 `sequence` ID 和移除、移动、合拢等读数。可用 `keep="video"` 或 `keep="audio"` 制作交接版本，再按需启用 `closeGaps`、`moveClipsDown`、`removeVideoEffects` 或 `removeText`。需要第二个版本时，用 `sequence.open` 重新打开原序列再执行；最后另存工程，按两个序列 ID 分别核对。

### 按顺序或按标记批量铺片

在 `craft-tools` 中查 `clip.automateToSequence`。传入素材库 `items` 和 `ordering="selection"` 后，素材按传入顺序铺放。顺排用 `placement="sequentially"`，并先用 `playhead.set` 设起点。选 `method="insert"` 会向后推开现有片段。按标记铺片可用 `at_markers` 模板，将 `markers.add` 的 `name` 留空，已有带名称的审片标记会跳过。用 `stillFrames` 控制静帧长度，检查回执中的 `starts` 后在同批次另存工程。

### 将镜头检测结果转为可编辑片段

FC 的 `clip.sceneEditDetection` 支持在时间线切开镜头，并用 `createSubclips=true` 和 `generateMarkers=true` 在素材库创建子片段及源标记。回执的 `cuts` 是时间线切点，`mediaCuts` 是素材切点。EC 的 `layer.sceneEditDetection` 可通过 `mode` 选择写入图层标记、分割为图层或分割为预合成。两边工作流都可传 `wait=true` 等结果，检查切点后再在同一批次另存工程。

### 管理 FC 导出队列

用 `craft_session(action=open, backend=filmcraft)` 打开工程，在同一会话中加入导出任务、启动和查询队列。`export.queue.stop` 让待执行任务继续等待，当前正在编码的任务可用 `export.queue.cancel` 单独取消。重开会话时队列为空。需要复用自定义导出预设时，在打开会话或调用 `craft-tools` 时传相同的 `data_dir`。将预设导出并导入其他配置目录后，按需重新收藏。

### 在 EC 替换素材并保留轨道遮罩

通过 `layer.setTrackMatte` 指定目标 `layer`、遮罩 `matte` 和 `kind`，支持 `alpha`、`alphaInverted`、`luma` 与 `lumaInverted`。用 `layer.replaceSource` 将新素材的 `item` 换入目标图层，然后重开工程确认入出点及遮罩，抽取透明 PNG 检查边缘。传 `matte=null` 可清除关联。

### 在 EC 定位表达式错误

执行 `expr.errors` 并指定 `comp` 和秒数 `time`，可从结果取得具体图层、属性路径和错误消息。用 `expr.languageMenu` 查询表达式函数，用 `prop.setExpression` 修正表达式，再用 `get_property` 或透明 `render_frame` 检查求值。通过 `layer.expressions` 可批量停用或启用指定图层的表达式。

### 在 EC 保存当前帧或工作区预览

用 `time.set` 移动合成播放头，再调用 `comp.saveFrameAs` 保存单张 PNG。传 `time` 可直接指定合成秒数，`scale` 可调整尺寸，`transparent=false` 可带上合成背景。用 `render_frame` 可以取得内联透明 PNG。要保存工作区内的逐帧预览，先设 `comp.workArea`，再用 `render.saveCurrentPreview` 指定新文件名；结果是带帧号的 PNG 序列。

### 在 EC 把所选素材批量建成合成

在同一会话用 `project.select` 选择素材库 ID，再调用 `file.newCompFromSelection`。传 `single=true` 可放进一份合成，再加 `sequence=true` 依次排放。需要留重叠时传 `overlap=true` 和以秒计的 `overlapDuration`。省略 `single` 时各素材分别生成合成。用回执中的 `comps` ID 查询图层与抽帧。需要查素材或嵌套合成在哪里被使用时，`project.usedIn` 返回直接引用和图层数，可继续查询上一层合成。

### 在 EC 将视频与遥测数据对齐

用 `file.import` 导入视频和带时间列的 CSV，再用 `layer.addItem` 把视频加为图层。调用 `layer.alignVideoToData`，指定视频 `layer`、数据素材 `data`、时间列 `key` 与视频首帧时间 `videoStart`。`dataStart` 用合成秒数设定第一条数据出现的位置。检查回执的 `startTime`，并在保存重开后抽帧核对数据读数和画面。

### 在 EC 导入并重打光三维模型

用 `layer.newModel` 导入本地模型并取得图层 ID。模型图层会使用 Advanced 3D，OBJ 的材质文件应随素材保留。可先用 `layer.newLight` 新建灯光，再通过 `layer.lightSettings` 改色或强度。用 `set_property` 调整模型位置，重开另存工程后用透明 `render_frame` 检查主体和背景。交给主剪辑合成时，使用 ProRes 4444 RGBA 透明中间件。

### 在 EC 预渲染或从一个队列项输出多种格式

用 `render.preRender` 指定合成和 ProRes 输出路径，随后执行 `renderQueue.render`。渲染完成后，父合成中的嵌套合成引用会换成预渲染素材。保存并重开工程可核对引用和画面。需要同一合成同时交付 MP4 和透明中间件时，先用 `renderQueue.add` 创建 H.264 输出，再用 `render.addOutputModule` 添加 ProRes 4444 RGBA 输出。以实际文件和 FFprobe 读数核对两个输出的音轨以及透明通道。

用 `file.checkOutput` 检查输出路径是否覆盖当前工程或引用素材。路径合法性、父目录和写入权限要另行确认。用 `render.backend` 查询实际活动后端和工程渲染器偏好。默认无头会话即使把偏好切到 GPU，`active` 仍会返回 CPU。

### 收拢 EC 工程后交付

替换链接素材用 `file.replaceFootage`，传素材项 `item` 和新文件 `path`。同一路径上的内容更新后，用 `file.reloadFootage` 刷新；另外保存，重开并检查图层范围、变换与画面。对离线素材可用 `file.replaceWithPlaceholder` 保留图层等待新素材。

工作台的无头 `file.findMissing` 调用传 `what="footage"`，会通过 EC 脚本接口补查链接文件。这样刚从磁盘移走的文件也会列入回执，查询时无需刷新或保存工程。

替换有声视频后可在重开的工程里用 `renderQueue.add` 导出，指定 `format="h264"`、`audio="on"`、`channels="rgb"`。用 FFprobe 确认音视频流，再严格解码并核对切点前后画面和音轨。透明叠层仍使用 ProRes 4444 RGBA。

在新工程副本中用 `file.consolidateFootage` 合并重复素材项，再用 `file.removeUnusedFootage` 移除所有合成都没有使用的素材。只交付部分合成时，先用 `project.select` 指定要交付的合成，再用 `file.reduceProject` 保留选中合成、嵌套合成和引用素材。保存重开后用 `project.usedIn` 核对保留项的引用，用透明预览对照收拢前后的画面。

### EC 相机跟焦和三维跟踪

在 `render-overlay` 或剪辑计划的相机层中设置 `"dof":true,"focus_target":"主角"`。目标可以写在相机之后，其图层名须唯一。纵深方向运动的目标层使用 `three_d=true`。打开保存的工程，在多个时间点读取相机的 `cameraOptions/focusDistance`；`evaluated` 是当时的实际对焦距离。已有工程可以直接调用 `camera.linkFocusToLayer` 绑定动态目标、`camera.setFocusToLayer` 采样一次距离，或用 `camera.linkFocusToPoi` 跟随相机兴趣点。

要从实拍镜头恢复相机运动，在 EC 工程导入素材并将其加入合成，对该素材层调用 `track.camera`，设 `wait=true`。用返回的 `layer` 和 `effect` 查询 `camera.solveStatus`，核对 `solved`、`solvedFrames` 与平均重投影误差。随后用 `camera.points` 查指定时刻的可见点；用同一平面上三个分开的点 ID 调用 `camera.setGroundPlane`。用 `camera.create` 建立带关键帧的相机，或用 `camera.createFromSolve` 及 `kind="null"` 在选点处放置可编辑空对象。普通相机可直接用 `layer.newCamera` 创建。

需要 Blender 交付时，`camera.exportBlender` 接受输出脚本路径、起始帧、传感器宽度和单位比例。脚本引用原视频；将视频一起交付或在目标机器重新链接。单目求解的物理比例需要现场参照。要为已有 EC 相机生成双眼视图，用 `camera.stereoRig` 创建左右眼合成，通过返回的 `leftComp` 和 `rightComp` 分别预览。

在同一个 `craft_session` 中，用 `view.set3DView` 选择 `custom1` 等三维视图，按需用 `view.set3DViewCamera` 设置 `eye`、`poi` 和 `zoom`。调用 `camera.fromView` 后用 `view.get3D` 核对活动相机，再保存工程。已有带相机的 glTF 模型可通过 `camera.fromModel` 的 `layers` 参数指定图层。返回的相机图层 ID 可在 `get_comp` 中核对。EffectCraft 0.26.0 的实测正交模型相机转换后表现为透视相机，交付时需核对投影。

需要能中止时，用 `track.camera` 的 `wait=false` 启动。使用同一会话执行 `camera.cancel`，再按 `layer` 和 `effect` 轮询 `camera.solveStatus`，直到 `running=false`。如需重试，可用 `camera.analyze`。

### 用 EC 画笔或框选跟踪抠像

在同一个 `craft_session` 中导入素材并打开合成。先用 `roto.models` 查看可用引擎，使用 `roto.model.select` 选择内置 `classical`。用 `roto.stroke` 在素材帧上以像素坐标给出 `fg` 和 `bg` 笔触，记下返回的 `layer` 和 `effect`。用 `roto.span` 设定首尾帧，再运行 `roto.propagate` 和 `roto.freeze`，两步都可设 `wait=true`。保存重开后用 `roto.status` 传 `frame` 和 `compute=true` 复查该帧遮罩。要修改笔触，先 `roto.unfreeze`，再用 `roto.clearStrokes` 按帧和笔触类型清除。

若已有目标框，在参考帧用 `objectMatte.apply` 提供 `point`、`box` 与 `track=true`，并用 `before` / `after` 指定跟踪范围。接着用 `objectMatte.propagate`、`objectMatte.freeze` 和 `objectMatte.status`。检查首、中、尾的透明帧。导出透明中间件沿用 ProRes 4444 RGBA，并用 FFprobe 和严格解码核查。

### 用笔刷修整单帧

可以用 EC 原生绘制命令逐帧修画面。要仿制画面一块区域，先用 `paint.setCloneSource` 指定源图层和取样点，再用 `paint.stroke` 提交 `kind=clone`、目标路径 `points`、`cloneSource` 和 `clonePosition`。橡皮的 `eraseMode=paintOnly` 会露出底图，`layerSourceAndPaint` 会擦出透明区域。只改一帧时同时传 `durationMode=singleFrame` 和 `frame`。要单独撤掉某笔，用 `paint.removeStroke` 指定创建时返回的笔画 ID。

### 让透明图层弯曲和随动

用 `craft-tools` 在 EC 合成里选定素材图层，调用 `puppet.addPin` 放置底座、关节和末端图钉。`puppet.info` 返回每枚图钉的 ID、种类、初始位置和指定时间的位置。把末端 ID 传给 `puppet.movePin`，用 `position=[x,y]` 和秒数 `time` 指定动作。让关节跟随时，给 `puppet.follow` 传末端 `leader`、从动图钉数组 `pins` 和延时 `delay`。要按手绘轨迹移动，用 `puppet.recordPin` 传起始秒数 `start` 和相对起点的 `[秒,x,y]` 采样数组。

保存工程后重开，在动作前后分别调用 `render_frame` 对照底座和末端。需要叠入主时间线时，用 ProRes 4444 RGBA 导出。要读旋转、缩放、刚度或前后遮挡值，在图层属性树中找到对应图钉后用 `get_property` 读取。
