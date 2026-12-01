# FilmCraft 上游能力与接入盘点

范围为 Windows x64 的 FilmCraft 0.21.0。官方标签指向 `1d72183dba1a424c16404741982472f98e294253`，实机 CLI 列出 748 个命令。对照 0.20.1 的命令回执，新增 30 个命令，29 个属于 `script.*`，另一个是 `timeline.slipPreview`。三个签名变动为 `graphics.set` 增加多剪辑参数、`media.relink` 增加脚本素材确认、`source.open` 增加聚焦参数。原生 MCP 工具目录无增减。发行代码为 MIT 或 Apache-2.0。 [FilmCraft v0.21.0 发布](https://github.com/storytold/filmcraft/releases/tag/v0.21.0) · [标签依赖与许可](https://github.com/storytold/filmcraft/blob/v0.21.0/Cargo.toml)

原生透传指 `filmcraft-exec` 在指定工程中调用 FilmCraft 命令，具体参数可通过 `filmcraft-cli describe <id>` 查询。原生目录的命令可能依赖选中项、设备、模型、项目状态或交互环境。表内实测证据按实际样本表述。 [官方 CLI/MCP 约定](https://github.com/storytold/filmcraft/blob/v0.21.0/docs/agents.md)

| 能力家族 | 当前接入 / 入口 | 原生透传 | 未接、优先级与下一步 | 证据与限制 | 官方来源 |
| --- | --- | --- | --- | --- | --- |
| 多语言原生字幕交付 | 本轮实现 `caption-export`，可从 `.fcproj` 按轨批量写 SRT / WebVTT / TTML，集成方已登记入口 | `captions.list`、`captions.import`、`captions.export` 已可透传单轨，`file.exportMedia` 有 SRT/VTT sidecar 参数 | **P0 新接**。把原生单格式导出组织成一份经逐轨复核的交付，避免多语言串轨。也可指定 SCC、MCC、EBU STL 或 DFXP。两版均以 30000/1001 fps 英文轨回读，中文在 DFXP 保留，编码丢字时整批退回 | 两条同名轨分别保留轨道 ID、中文双行、英文、语言和时间码。禁用轨仍可单独交付。回读与独立解析见下文 | [字幕命令与格式](https://github.com/storytold/filmcraft/blob/v0.21.0/docs/captions.md) · [标签源码](https://github.com/storytold/filmcraft/blob/v0.21.0/crates/engine/src/captions.rs) |
| 原生字幕编辑、图形文字、烧录 | `captions`、`build`、`caption-review`，支持字幕轨、图形文字重点字、字幕预览及烧录开关 | `captions.*`、`graphics.*`，包括 0.21.0 的 `graphics.set clips` 批量参数 | **P0 保持**。轨道样式及图形层已满足日常字幕；现有图形文字可按片段和层号通过 timeline 修改文案、局部字符样式、字号、行距及对齐，模板和工程间样式迁移按明确用例验证 | 前轮 1080p 回执验证两轨样式、自定义轨名、中文烧录和图形高亮。字幕侧文件按文本与时间交付，图形/字体/动画留在工程与画面 | [字幕与烧录](https://github.com/storytold/filmcraft/blob/v0.21.0/docs/captions.md) · [图形文字](https://github.com/storytold/filmcraft/blob/v0.21.0/docs/graphics.md) |
| 时间线、修剪、变速与转场 | `build` 多轨、切点、运动、音视频转场和嵌套，`timeline` 显式 ID 改稿、切除区间、版本撤销重做 | `timeline.*`、`trim.*`、`clip.*`，包括新增 `timeline.slipPreview` | 原生修剪监视器返回出点与入点时间。滚动、波纹、保留间隙、动态修剪的取消和提交均可通过 Agent 实际操作 | 前轮 stdio MCP 覆盖修剪、字幕跟随剪切、改稿保存及撤销重做。精确原生 tick 与工作台各入口支持的参数范围分别核对 | [时间线能力](https://github.com/storytold/filmcraft/blob/v0.21.0/README.md#edit) · [命令注册](https://github.com/storytold/filmcraft/blob/v0.21.0/crates/engine/src/commands.rs) |
| 项目素材、入轨、重连、代理 | `inspect`、`normalize-media`、`validate`、`build` 汇合媒体检查、CFR/Hi10P 前置处理、素材溯源及入轨 | `file.import`、`file.importImageSequence`、`media.relink`、`source.open`、项目及媒体命令 | 目录中的 `media.linkMedia` 提供无头批量重连模板。目录搬迁、按身份查询、显式离线素材手动重连、五种代理预设、重接原片和替换镜头均经公共 MCP 实测 | 前轮实跑 MP4、AVI、WebM、MOV、MKV 和独立 MP3/WAV/FLAC。原生标签支持 Y4M/DPX 等更多格式，工作台进料允许范围独立。本机回归已验证脚本引用素材重连时要求确认，重开后核对脚本标记 | [格式与编解码](https://github.com/storytold/filmcraft/blob/v0.21.0/README.md#formats-and-codecs) · [发布变更](https://github.com/storytold/filmcraft/releases/tag/v0.21.0) |
| 多机位、同步与合并 | `craft_session` 建组、切镜与录制，`multicam_preview` 返回同帧各机位的节目画面 | `clip.createMulticam`、`multicam.*`、`clip.multicamFlatten` | 已实测九机位切换、启停、分页、扁平化及音频跟随 | 合成音源的 12,000 个采样偏移对齐到 24 fps 的 6 帧。工程重开后，两段成片音调与画面均对应所选机位。现场噪声、多机时钟漂移及外部监视器输出仍待实拍验证 | [FilmCraft 编辑能力](https://github.com/storytold/filmcraft/blob/v0.21.0/README.md#edit) · [命令目录实现](https://github.com/storytold/filmcraft/blob/v0.21.0/crates/engine/src/commands.rs) |
| 拍摄脚本、镜次和素材定位 | 既有 `filmcraft-exec` 已验证中文拍摄脚本流程 | 0.21.0 新增 `script.importText` / `inspect` / `addTake` / `addMark` / `cueLine` 等脚本命令 | **P1 保留透传**。等实际项目需要批量镜次匹配或与工作台分镜数据互通，再考虑封装 | 集成方 `script-workflow.json` 实测中文两行持久化，第二行定位 `clip_a.mp4` 0.500 秒。本组沿用该证据。目录和参数差异见 `catalog-diff.json` | [0.21.0 发布说明](https://github.com/storytold/filmcraft/releases/tag/v0.21.0) · [原生命令入口](https://github.com/storytold/filmcraft/blob/v0.21.0/docs/agents.md) |
| 调色、关键帧、遮罩与合成 | `build` 的 Lumetri、LUT、HSL、曲线、色轮、变换、遮罩、混合、关键帧和透明叠层 | `lumetri.*`、`lut.*`、`effects.*`、`masks.*`、`graphics.*` | **P1 候选**。HDR、源色彩解释、波形图及显示管理需专用源和目标读数，不能从 SDR 抽帧外推 | 遮罩正反向跟踪、顶点改形、反相及删除已验证，历史物流车镜头的最大跟踪偏差为 1.93 像素。透明 EffectCraft 叠层沿用 ProRes 4444，FilmCraft 负责成片合成 | [调色](https://github.com/storytold/filmcraft/blob/v0.21.0/README.md#color) · [效果和运动](https://github.com/storytold/filmcraft/blob/v0.21.0/README.md#effects-and-motion) |
| 音频剪辑、混音与母带 | `build` 音轨、增益、淡变与 Essential Sound，`timeline` 增益改稿，`audio-master` / `audit` 由 FFmpeg 复核响度与削波 | `mixer.*`、`audio.*`、`clipMixer.*`、`essentialSound.*` | **P1 候选**。原生发送、子混音、自动化与专业多声道交付需分轨声源及回读证据 | 声音角色、响度匹配、对白触发配乐避让、跨工程复制声音设置已验证。对照两轨 WAV，配乐在对白期间降低 12 dB。新 H.264/AAC 实片也严格解码通过 | [FilmCraft 音频](https://github.com/storytold/filmcraft/blob/v0.21.0/README.md#audio) |
| 转写、脚本式剪辑、语音合成 | 工作台已有 `transcribe`、`captions`、`voiceover` 和 `auto-cut`，各有本地模型入口 | `transcript.*`、`tts.*` 原生命令家族 | **P2**。已有工作台管线满足主要需求，原生转写模型下载、说话人和文稿式剪辑保留专项评估 | 本组核对原生命令目录。模型下载、原生 ASR/TTS 和说话人质量未专项实测 | [官方转写说明](https://github.com/storytold/filmcraft/blob/v0.21.0/docs/transcripts.md) |
| 工程保存、版本、标记及项目管理 | `build` `.fcproj` 与素材清单、`timeline` 版本化改稿、计划标记和 `audit` | `file.*`、`project.*`、`markers.*`、`history.*` | 已验证标记改稿与 CSV 导出、素材箱管理、工程收集与模板复用。批量标记导入和崩溃恢复待验 | 0.21.0 的工程为 JSON v19。收集工程搬迁后仍可用。模板保留原片引用。桌面自动保存需要实际窗口验证 | [工程格式与保存](https://github.com/storytold/filmcraft/blob/v0.21.0/docs/project-files.md) |
| 工程与音频交换 | `build --export-otio` / `--export-fcpxml`，对当前原生字幕轨和可索引图形文字配套 SRT | `file.exportInterchange`、`file.exportEdl`、`file.exportFcp7Xml`、`file.exportAaf` / `exportOmf` 等 | **P1 候选**。优先保持已验证的 OTIO/FCPXML；经目标应用回读后再考虑 AAF/OMF/EDL 高层交付 | 前轮两种交换回读保留片段和时长。原生字幕不在交换主体文件，图形文字回读分别离线或缺失。多格式字幕可单独交付 | [交换格式](https://github.com/storytold/filmcraft/blob/v0.21.0/README.md#interchange) · [格式覆盖表](https://github.com/storytold/filmcraft/blob/v0.21.0/docs/file-format-parity.md) |
| 预览、成片编码、续导与审核 | `preview`、`export`、`resume-export`、`audit`，在成片上做 FFprobe 和严格解码 | `file.exportMedia` / `exportFrame`，预设、导出范围、队列和作业命令 | **P0 保持**。交付格式新增时需验证实际编码器与读端。`craft-cli` 已覆盖队列、MXF 分文件和字幕伴随文件。硬件回退和云发布需专项验证 | 导出队列已验证停止调度、取消活动项和重试，四份 H.264 输出逐帧解码通过。导出预设可按配置目录复用，导入后需重新收藏。本轮真实视频样本回读 H.264/AAC 与字幕烧录抽帧。原生桌面/跨平台、硬件和连续视听质量另验 | [成片导出](https://github.com/storytold/filmcraft/blob/v0.21.0/README.md#export) · [硬件覆盖](https://github.com/storytold/filmcraft/blob/v0.21.0/docs/hardware-parity.md) |
| 监看、示波器、缓存和桌面控制 | `preview` 导出 Program 抽帧，`audit` 生成审阅材料 | `source.*`、`playhead.*`、`scopes.*`、`mediaCache.*`，原生另有桌面桥接 | `scopes.read` 在无头工程中读出示波器数据；`craft-tools` 可显式连接桌面面板 | 五种示波器已用测试帧核对，桌面工具通过原生桥协议回归。实际面板、播放缓存及实时性能另验 | [官方监看说明](https://github.com/storytold/filmcraft/blob/v0.21.0/docs/monitors.md) · [无头与桥接](https://github.com/storytold/filmcraft/blob/v0.21.0/docs/agents.md) |

## `caption-export` 集成与验收

在 `_SCRIPTS` 将 `caption-export` 指向 [`filmcraft_caption_export.py`](../src/openedit_engine/runtime/scripts/filmcraft_caption_export.py)。参数可用下表的 `OPERATION_SCHEMAS` 类型，列表使用现有一次旗标后跟多个值的形式。

| Schema 键 | CLI 参数 | 类型与默认 |
| --- | --- | --- |
| `project` | `--project` | 必填字符串，FilmCraft `.fcproj` |
| `out` | `--out` | 必填字符串，新交付目录 |
| `tracks` | `--tracks` | `integer_list`，可选，选用 `captions.list` 的正整数轨道 ID。缺省选活动序列中所有非空原生轨，明确选择空轨或不存在的 ID 会报错 |
| `formats` | `--formats` | `string_list`，可选，默认输出 `srt`、`vtt`、`ttml`，可另选 `dfxp`、`scc`、`mcc`、`stl` |

`caption-export-report.json` 记录工程 SHA-256、源序列 ID 与帧率、轨 ID、同名轨各自的语言与条数、逐格式文件路径、摘要、大小和导出/回读警告。文件命名用 `track-<id>.<format>`，同名轨可并存。先在临时目录使用 FilmCraft 原生命令写完，再在独立无头会话按源帧率回读。正文比较归一化行内空白、空行、实体和常见 `b/i/u` 样式标记，保留非空行的边界。回读帧位必须和源轨一致，TTML 和 DFXP 另核对语言。源工程未被重新保存。处理失败不交付新目录，已有目录报冲突。成功返回 `passed` 和退出码 0，处理错误返回 `failed` 和退出码 1。 [源轨导出与共享格式实现](https://github.com/storytold/filmcraft/blob/v0.21.0/crates/engine/src/captions.rs) · [标签锁定的 TTML 写入器](https://github.com/storytold/craft-libs/blob/a4db799563c9ccd7217e1731ec34c58f6ba57248/crates/captions/src/ttml.rs)

工作台独立验证使用 0.21.0 打开早期 30 fps 字幕工程，并以既有 1080p 成片和 MDN 的实拍 `flower.mp4` 各建一份 30000/1001 帧率工程。在同名的中、英文轨上各生成 6 个文件，空轨自动略过，指定禁用英文轨只生成其 VTT。中文正文含双行、`&`、粗体标记与 emoji。独立检查 SRT/VTT 的毫秒时间码与源 tick 相差不超过 1 ms，TTML 的帧偏移与源 tick 一致。另以 PNG 开关对照查看双行中文字幕，FilmCraft 导出的 640×360 H.264/AAC MP4 经 FFmpeg 视频、音频严格全解码。独立测试覆盖选轨、格式回读漂移及交付写入失败。证据在 `OpenEdit-CraftCapabilities/fc/caption-delivery-evidence.json` 与 `camera-caption-evidence.json`。 [MDN 实拍样本页](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/video#try_it) · [此前 Craft 兼容性](craft-compatibility.md)

字幕发布平台可能采用不同样式或转义规则，本轮覆盖 FilmCraft 回读及三种文件的独立时间验证。工作台公共 MCP 已从 1080p 工程导出三种格式，也验证了从双语工程仅选择一条轨道交付 WebVTT。

## 原生 MCP 工具行为回归

FilmCraft 0.21.0 的无头会话公布 17 个原生工具，其中 9 个以本地素材实跑，8 个需要桌面桥接。原 `filmcraft-exec` 把命令数组逐项交给 `command_run`，公共入口在末尾追加一次序列状态。原生工具直调可以在一次会话内交替执行查询、素材导入、编辑、检查和渲染。 [原生 MCP 工具说明](https://github.com/storytold/filmcraft/blob/v0.21.0/docs/agents.md#mcp-server)

| 原生工具 | 既有接入与差距 | 自动回归断言 |
| --- | --- | --- |
| `command_run` | `filmcraft-exec` 已逐条驱动 FilmCraft 原生命令 | 同一会话创建项目和序列并保存 `.fcproj` |
| `command_list` | 工作台已有目录发现。原 `filmcraft-exec` 无工具级的 `filter` 与 `enabled_only` 调用 | 无字幕轨时禁用 `captions.setStyle`，添加字幕轨后同一过滤项立即变为已启用 |
| `command_batch` | `filmcraft-exec` 已顺序执行命令。原生批次的逐步结果和 `stop_on_error` 语义另有工具入口 | 按次序使用原生批次摆放两段，再用另一个批次波纹修剪、加标记并另存。断言完成数、剪辑 ID、修剪量和原工程摘要 |
| `media_import` | 工作台 `build` 内部已用此工具，`filmcraft-exec` 可调用对应 `file.import` 命令 | 导入两份本地 PNG，验证两项 ID 和保存后的工程媒体名称 |
| `project_inspect` | 后端已有项目检查，原 `filmcraft-exec` 的公开入口只附带末尾序列检查 | 在重开的工程中断言活动序列 ID 和两份媒体的项目项 ID |
| `doc_inspect` | 后端已有组合检查。公共命令列表无法在任意位置主动查询完整文档 | 一次读取项目树与序列，核对两者序列 ID、名称与帧率一致 |
| `sequence_inspect` | `filmcraft-exec` 已在末尾回读序列，直调可在会话中按需查询 | 分别重开原稿和改稿，断言 `0–30 / 30–60` 帧变为 `0–15 / 15–45` 帧，剪辑 ID 与第 15 帧的中文标记保留 |
| `render_frame` | 原生 `file.exportFrame` 可落盘，工作台另有预览入口。原 `filmcraft-exec` 无此工具的原生内联图片响应 | 0.75 秒、最长边 160 像素，改稿前取到红色镜头，改稿后取到蓝色镜头 |
| `render_preview` | 无头模式渲染 Program。桌面桥接模式含监看截图语义 | 检查同一时间的红蓝帧切换，并与 `render_frame` 的改稿帧做像素对照 |

无头用例中的 `ui_click`、`ui_control`、`ui_drag`、`ui_elements`、`ui_inspect`、`ui_key`、`ui_screenshot`、`ui_type` 逐项记为跳过，原因分别记录在机器回执中。这些工具依赖窗口部件、桌面控制通道、窗口交互或截图。无头编译和 Program 渲染由独立用例覆盖。使用公共 `craft-tools` 的 `bridge_port` 可连接已启用控制端口的本机窗口。独立的 `desktop_bridge_protocol` 回归将这八项工具逐一通过原生桥接客户端发到测试端点并核对截图回传。无头预览用例还按红、蓝测试帧比对波形、RGB 分量、直方图和两种矢量示波器的采样。 [桌面工具与无头入口](https://github.com/storytold/filmcraft/blob/v0.21.0/docs/agents.md)

[`filmcraft_native_cases.verify(run, work_dir)`](../src/openedit_engine/runtime/scripts/filmcraft_native_cases.py) 以 `run('filmcraft', calls, project=...)` 接收各调用的按序原生结果，在指定目录下保留隔离的工程和对比 PNG。返回 `status`、`backend`、`work_dir` 与按原生工具名索引的 `tools`。能力失败带错误，上游依赖失败时后续能力标为 `blocked`。用临时原生 stdio 客户端验收，0.20.1 与 0.21.0 的九项结果均通过。注入缺失 PNG 后，失败归到 `render_frame`，`render_preview` 仍能独立验收。目录和行为回执位于 `OpenEdit-CraftCapabilities/fc/native-cases`。升级过程通过公共 stdio MCP 重跑用例。对 0.21.0 及以后的版本，还会验证滑移预览与实际剪辑结果一致，并在工程重开后用剧本第二行的标记定位到绑定素材。

## 原生工具之外的 CLI 缺口

| 能力 | 实测差距 | 后端及公共接线 |
| --- | --- | --- |
| 编号素材序列的只读探测 | 同一个首帧 PNG 经 `mediaBrowser.probe` 得到单张 `Still`，原生 CLI 的 `probe --image-sequence` 得到 `ImageSequence` 和缺号 | 公共 MCP 的 `craft-cli`，指定 `backend=filmcraft`、`action=probe`，传入素材路径和 `--image-sequence` |
| 顺序解码基准 | 实测对 H.264 素材采样 6 帧，吞吐数值依设备而定 | `craft-cli` 的 `bench-decode` 接受文件路径、`--frames` 和帧数 |
| 预设与区间导出 | 查询导出预设，按时间区间导出并解码检查实际画面和帧数 | `craft-cli` 的 `export` 支持 `--list-presets`、`--preset`、`--start`、`--end`。其他格式和硬件编码取决于本机后端 |

## 0.21.0 的剧本与编辑命令

0.21.0 新增的 29 条 `script.*` 命令均可经 `craft-tools` 的 `command_run` 调用。工作台回归在隔离工程中创建剧本，编辑、拆分和合并中文台词，设置场号与页码，复制带场记板和标记的整段，再删除原场记板。重开后，用例核对复制的标记仍能定位到原素材。另有用例检查镜次顺序、台词覆盖、缩略图时间和位置、画外台词样式及重新绑定素材。

查镜次颜色时，可向 `craft-tools` 传 `{"backend":"filmcraft","command_filter":"script.setTakeStyle"}`。`value_hints` 列出工作台已实测的 19 个原生名称，区分大小写。例如 `color: "Blue"` 设置整个镜次，`lineColors: [{"line": 实际行ID, "color": "Rose"}]` 设置其中一行。行、镜次和标记 ID 可从 `script.inspect` 读取。复制片段后应使用新 ID。 [上游 ScriptColor 定义](https://github.com/storytold/filmcraft/blob/v0.21.0/crates/project/src/script.rs)

0.21.0 的三个既有命令增加了参数。下列行为在候选升级时通过 Agent 公共 MCP 验证。

- `graphics.set` 支持传入 `clips`。用例一次修改两个文字图形的字号，检查两个图层的文字边界均变化，一次撤销可恢复各自的原始状态，再保存、重开并回读修改结果。
- `media.relink` 增加 `confirmScriptSameFootage`。当替换素材与原文件不同，且素材已绑定剧本标记时，回归要求默认操作被拒绝。在独立测试工程里显式确认后，回读剧本标记、素材定位时间，并核对画面已经换成新的色块。真实项目应先复核绑定再确认。
- `source.open` 支持 `focus=false`。无头用例核对已打开的源素材 ID。实际桌面焦点切换需在真实窗口中验证。

## 从工作台查找、应用及验证效果

`craft-tools` 的 `effect_filter` 可按原生 ID、名称或类别筛选。每项含原生参数定义及适用入口。FilmCraft 0.21.0 在本机提供 304 项。

| 类别 | 数量 | Agent 操作和升级验证 |
| --- | ---: | --- |
| 视频效果和图形层 | 131 | 固有运动、不透明度和时间重映射通过 `effects.setParam` 修改。文字及形状使用图形层命令。其他视频效果通过 `effects.apply` 挂到片段。每项分别存为工程，重开核对目标及 ID，渲染 PNG 并解码。水平翻转对照色块位置，缩放和不透明度另核对像素变化。 |
| 音频效果 | 58 | 音量、分声道音量和声像通过片段上的固有效果控制，其余 55 项作为混音轨插入。重开后独奏导出各项 WAV，核对格式并严格解码。响度计的回归覆盖音频透传，插件界面与仪表数值需另验。 |
| 视频转场 | 112 | 在保留源余量的两个片段之间应用转场，重开核对 ID、片段和范围，严格解码转场区间，逐帧与硬切样本对照。 |
| 音频转场 | 3 | 对两段不同频率的声音设交叉淡化，重开核对 ID 及区间，通过解码后的采样检查两路测试音。 |

升级回执的 `e2e.agent_cases.filmcraft-effects.groups` 按类别及原生 ID 保留样本证据。适用范围是本机目录、上述素材和参数样本。外部插件、任意素材组合以及每个参数的全部取值仍需相应用例。

### 图形层对齐、分布与模板

在 FC 0.21.0，先用 `graphics.list` 读取单个图形片段的图层序号（从 0 开始）。用 `graphics.align` 按画布、整个组或选区内边缘对齐。`graphics.distribute` 的 `space=true` 按图层之间的空隙均分，默认按中心间距均分。图层尺寸不同时这两种分布会产生不同位置。查询 `graphics.alignFrame.*`、`graphics.alignGroup.*`、`graphics.alignSelection.*` 返回的 `explicit_layers` 模板可以传入片段 ID 和图层序号，直接在已保存工程上使用。作用于已选视频片段的快捷命令仍使用原生入口。

工作台回归包括六方向对齐、四种分布、按前后遮挡判断层序、撤销、重开和图形模板传值。将带有位置与颜色控件的 `.fcgt` 应用到新工程后，会检查控件值、图层位置及渲染颜色。活动会话回归还检查错误控件值被拒后节目的画面、音视频轨和前一步撤销。

### 嵌套序列

用同一会话或同一次 `craft-tools` 调用执行 `timeline.select` 和 `clip.nest`。选区中的关联音视频会一起进入子序列。用 `sequence.revealNested` 从父序列进入当前片段对应的子序列帧。要指定下一次放置序列的方式，先设置 `sequence.nestSequences` 的 `on` 参数。传 `true` 放置一个嵌套片段，传 `false` 按子序列各轨展开。

回归会在子序列加一段画面叠层并降低一段音频增益，保存重开父工程，核对嵌套边界帧、导出视频和声音采样。另验二层嵌套以及播放头在父子序列之间的位置映射。

### 轨道选择与音画目的轨

FC 0.21.0 的回归工程使用八条视频轨和八条音轨，逐一切换 V1–V8、A1–A8，并检查另一类轨道的目标集合。向上移动会选择编号更大的视频轨或编号更小的音轨。将素材的源轨分配到 V3、A4 后，回读实际片段位置，检查指定视频轨关闭后的黑帧和撤销恢复的红帧，再导出音频核对 A4 静音前后的一秒 PCM。独奏在本用例中检查轨道开关。

### 变速、定格与插帧

`timeline` 的片段记录提供速度百分比、反向与保留音高标志、源入出点。修改副本后可读回片段时长与各段起止帧。开发者回归将 48 帧四色素材做双倍速、倒放、半速拉伸、整段定格、余段定格及插入定格，保存重开并逐帧核对 H.264 导出。另用每个源帧移动四像素的纹理块对比三种慢放模式，在源帧之间检查光流输出与已知中间位置的误差。音频用例把 4 秒 440 Hz 测试音和画面一起加速到 2 秒，从导出音轨测量开启和关闭保调时的频率。

混音路由回归用一条衰减 12 dB 的音轨建立推子后发送，经立体声子混音返回主输出。保存、重开并导出 WAV 后，干声与等电平返回声叠加约增大 6.02 dB。静音发送、移除发送及子混音后分别导出，两份 PCM 都与干声逐样本一致。

### 转录、按词剪辑与字幕

FC 0.21.0 的 `transcript.createCaptions` 可将时间线转录写成字幕轨。离线模型逐字输出中文时，原生排版会在汉字之间插空格。工作台的 `timeline` 编辑 `transcript.importWords` 校验素材身份，使用 FC 投影到序列上的词时间，按 ASR 原文和标点生成字幕。升级回归使用自生成素材和已知词级时间，核对中英混排、字幕间隙、烧录导出每一帧、英文原生字幕与撤销。另用按词提升、提取、删除口头语和缩短停顿的工程检验剪后时长与词序，解码 WAV 验证提升留空、提取后有声。内置模型状态与工作台离线识别实测分别记录。

### 片段调色、参考镜头与 LUT 库

工作台的 `timeline` 修订支持 `lumetri.applyMatch`、`lumetri.applyPreset`、`lumetri.setInputLut`、`lumetri.setLook` 与 `lumetri.setSection`。上游匹配要求参考帧位于目标片段之外，工作台会在创建修订前检查帧号、轨道锁定和视频片段。查询预设目录、生成缩略图、烘焙 Cube 及管理工程 LUT 库可使用 `craft-tools`。

升级回归从公共 MCP 对两段各 24 帧的彩色渐变分别执行镜头匹配与黑白预设。重开工程检查目标和参考帧，导出两份 H.264 并严格解码全部 96 帧，逐帧对照预览。Cube 烘焙后分别接到输入和创意环节，关闭相应区段应恢复原像素。库内条目另行导出 Cube 与 3DL，从独立工程重新载入并核对颜色。匹配样本关闭人脸检测。

### 按帧留空或收拢

通过工作台的 `timeline` 编辑提交 `sequence.liftRange` 或 `sequence.cutRange`。两者都接收当前序列的 `start_frame` 和不含在范围内的 `end_frame`，并采用活动轨道目标与锁定设置。`sequence.liftRange` 保留清除范围的空段。`sequence.cutRange` 关闭空段并将后续内容前移。回执的 `native_commands` 分别记录 `sequence.lift` 和 `sequence.extract`。

升级回归从同一个两镜头工程生成两份改稿。重开后对照范围、原有入出点和后段的素材入点。留空样本核对首尾边界四张 PNG，并逐帧解码 60 帧 H.264，确认仅目标区间为黑场。

### 替换镜头并对齐源帧

使用工作台 `timeline` 提交 `clip.replaceFromBin`、`clip.replaceFromSource` 或 `clip.replaceFromSourceMatchFrame`。指定片段 ID 和替换素材 ID。按帧匹配时，`sourceFrame` 用替换素材帧率，`programFrame` 用序列帧率。回执记录实际更换的片段、素材不足的帧数和受限子片段的入点调整。回归用 30 fps 素材替换 24 fps 序列里的镜头，保存重开后检查片段位置、关联音频与增益、画面缩放及匹配帧颜色，并从严格解码的导出中核对新素材音轨。[FilmCraft 替换行为](https://github.com/storytold/filmcraft/blob/v0.21.0/crates/engine/src/clip_ops/replace.rs)

### 定位空隙和剪切点

`timeline` 支持按序列帧切开指定轨道或全部轨道、收拢指定轨道的一个空隙、合并相邻的连续剪辑。回归保存重开，检查剪切点与源范围、收拢前后其他轨道的时间，以及切点两侧的 PNG。同步锁挡住空隙时改稿失败。切点两侧属于不同素材时也会拒绝合并。[FilmCraft 序列命令](https://github.com/storytold/filmcraft/blob/v0.21.0/crates/engine/src/commands.rs)

`timeline.roll`、`timeline.slide` 和 `timeline.slip` 支持指定片段和移动量后另存改稿。回归比较三个操作的源入出点、时间线位置和关联声音，并验证素材余量不足时的裁限。滑移后的画面对照原版同一素材帧，滑动后的 72 帧样本通过严格解码。

### 交付可搬走的工程

从 `craft-tools` 的 `command_run` 调用 `file.projectManager`。传新目录 `destination`，可用 `sequences` 选择序列。先用 `dryRun: true` 预检文件清单，再用 `wait: true` 等待完成。`collect` 复制完整素材。`consolidate` 可指定保留的头尾帧数 `handles` 和转码预设。回归实测同名素材的区分、排除未用素材、移动交付目录后重开，以及音视频导出。 [FilmCraft 工程文档](https://github.com/storytold/filmcraft/blob/v0.21.0/docs/project-files.md)

在无头会话里用 `file.saveAsTemplate` 将工程保存到显式指定的 `.fcproj` 路径。再以该路径调用 `file.newProjectFromTemplate`，将新工程另存。回归重开后核对了序列、视频和音频轨、片段和标记。模板保存素材引用，搬走原素材后新工程会报告缺件。需要把素材一起交付时使用工程收集。

### 子片段与提取音频

`clip.makeSubclip` 可按源素材帧范围建子片段，也可按已有时间线片段的源区间建。用 `clip.editSubclip` 改范围或转成可访问全长的主素材。裁切受限的子片段会限制时间线延长，保留原入点的替换超出边界时会在回执列出 `sourceInClamped`。

`clip.breakoutToMono` 在素材箱生成独立的单声道引用，`clip.audioChannels` 指定后续入轨使用的通道。`clip.extractAudio` 将指定子片段的原始物理声道交付为 WAV。回归从低、高两个频率的立体声素材分别导出混音与提取音频，读回后核对通道和帧数。 [FilmCraft 音频选项](https://github.com/storytold/filmcraft/blob/v0.21.0/crates/engine/src/clip_ops/audio_options.rs)
