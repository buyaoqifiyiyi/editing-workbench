# Craft 无头 CLI

`craft-cli` 补充工作台公共 MCP 中需要调用 FilmCraft 或 EffectCraft 原生 CLI 的操作。`start_job` 传 `operation: "craft-cli"` 和下表的 `params`。终态通过 `read_job_output` 读取 JSON 回执。

| 参数 | 类型 | 说明 |
|---|---|---|
| `backend` | 字符串，必填 | `filmcraft` 或 `effectcraft` |
| `action` | 字符串 | 默认 `discover`。返回所选二进制路径、实测版本及工作台允许的动作和参数 |
| `args` | 字符串数组 | 原生参数 token。选项和值各占一项，带空格的路径或名称仍只占一项。没有参数时可省略 `args` |
| `project` | 字符串 | 打开已有 `.fcproj` 或 `.ecproj`，源工程按只读方式使用。下表标明各动作是否需要工程 |

手工调试脚本也可用 `--args` 传内联 JSON 字符串数组，或重复传 `--arg=TOKEN`。选项和值可写为一项 `--flag=value`，布尔开关只写标志。每个动作校验选项、重复项及位置参数。程序以参数数组调用配置的 `filmcraft-cli` 或 `effectcraft-cli`，Windows 可带 `.exe`。相对路径以工作台的工作目录为基准，工程内的素材按各引擎规则解析。请使用来源可信的工程、模板、日志与素材。

## FilmCraft

| 动作 | `args` | 工程 |
|---|---|---|
| `probe` | `MEDIA`，可加 `--image-sequence` 探测编号序列的第一张图 | 省略 |
| `bench-decode` | `MEDIA`，可加 `--frames N` 指定解码帧数 | 省略 |
| `render` | `--out FILE.png`，可加 `--seconds S`、`--scale K`、`--allow-offline` | 必填 |
| `export` 查询预设 | `--list-presets`，可跟一个搜索词 | 省略 |
| `export` 导出 | `OUT`，可加 `--preset NAME`、`--format FORMAT`、`--settings JSON`、`--range entire\|inOut\|workArea` 或 `--start S --end S`、`--scale K`、`--quality 0..100`、`--no-audio`、`--gpu-rendering auto\|off`、`--queue`、`--allow-offline`、`--bundle` | 必填 |

自定义范围以秒为单位，须同时给出起点和终点。预设查询返回 `name`、`format` 和 `extension`。导出时使用完整预设名并匹配扩展名。MP4/M4V 可用 H.264、HEVC 或 AV1。MOV 可用 ProRes、DNxHR、APV、Motion-JPEG 或 H.264/HEVC，后两种使用 QuickTime 封装。其他输出包括 MXF OP1a/OP-Atom、GIF、WAV、AIFF、AAC/M4A、MP3、FLAC。MOV 是此版原生 Motion-JPEG 和 APV 的交付封装。编码器可用性由所选二进制决定。

PNG、TIFF、BMP、JPEG、Targa、DPX、OpenEXR 导出为序列。传入 `现有目录/新建目录/shot.png` 形式的基名，从 `shot000.png` 开始编号。JPEG 序列的格式名为 `jpg` 或 `jpegSequence`。原生 `jpeg` 对应 Motion-JPEG。原生报告提供帧数，工作台检查编号、格式及每帧解码，再发布整个目录。

`--settings` 接收 FilmCraft 的 `ExportSettings` JSON 对象。原生设置按预设、JSON、独立参数的顺序覆盖。输出路径和时间范围由导出参数提供，`partOfBatch` 属于引擎内部任务状态。设置支持帧尺寸、帧率、码率模式、编解码参数、音频和字幕等。可用 `filmcraft-exec` 调用 `export.presets.get` 读取预设的实际设置。显式 `captionSidecar`、MXF OP-Atom、图像序列会按目录交付。需要接收预设附带的产物时，也可显式传 `--bundle` 采用同一目录规则。字幕副文件和 MXF OP-Atom 的独立单声道音频均计入回执。 [FilmCraft 固定版设置](https://github.com/storytold/filmcraft/blob/v0.21.0/crates/export/src/format.rs) · [导出与队列契约](https://github.com/storytold/filmcraft/blob/v0.21.0/crates/engine/src/export_tools.rs)

`--queue` 将本次导出加入原生临时队列并等到完成。保存的剪辑工程继续作为源输入。`--allow-offline` 显式接受素材离线时生成的占位内容。导出回执保留 `offlineMedia`，Program PNG 的回执保留原生 stderr 警告。通常素材离线会导致作业失败，暂存产物随作业清理。

```json
{"backend":"filmcraft","action":"export","project":"D:/edit/cut.fcproj","args":["D:/edit/range.mp4","--preset","Match Source – Adaptive High Bitrate","--start","1.25","--end","1.75","--gpu-rendering","off"]}
```

```json
{"backend":"filmcraft","action":"export","project":"D:/edit/cut.fcproj","args":["D:/edit/new-delivery/edit.mov","--queue","--start","0","--end","2","--format","h264","--settings","{\"frameSize\":[1280,720],\"hardwareEncoding\":\"off\",\"captionSidecar\":\"vtt\"}"]}
```

## EffectCraft

| 动作 | `args` | 工程 |
|---|---|---|
| `render-frame` | `--out FILE.png`，可选 `--comp C`、`--time S` 或零基 `--frame N`、`--max-side PX` 或 `--scale K`、`--transparent`、`--gpu` | 提供 `project`，或用模板参数 |
| `render` | `--out FILE`，可选 `--comp C`、`--start S`、`--end S` 或 `--work-area`，以及 `--fps N`、`--resolution full\|half\|third\|quarter\|K`、`--quality best\|draft`、`--progress`、`--gpu` 和编码参数 | 提供 `project`，或用模板参数 |
| `render` 工程队列 | `--queue --out NEW_DIR`，可加 `--progress`、`--gpu` | 必填 |
| `bench` CPU | 可选 `--comp C`、`--time S`、`--scale K`、`--n N`、`--play N`，后两个值为 1–10,000 | 必填 |
| `bench --gpu` | 可选 `--adv3d`、`--comp C`、`--time S`、`--n N`。以 Full/Half 比较 CPU 与无头 GPU，`--adv3d` 只比较生成的 Advanced 3D 合成 | 可选，省略时使用内置样例 |
| `bench --ops` | 可选 `--small`、`--layers 11..10000`、`--comps 1..1000`、`--footage 0..1000`，在隔离临时目录生成、保存并重开测试工程 | 省略 |
| `bench --roto` | 可选 `--frames 1..240`、`--fixes`、`--sam2 FILE`、`--mobilesam FILE`、`--clip FRAMES_DIR --truth MASKS_DIR` | 省略 |
| `replay` | `JOURNAL.jsonl`，可加 `--keep-going` 收集后续步骤结果 | 省略 |

模板模式用 `--template FILE.ectemplate` 替代 `project` 和 `--comp`。`--values FILE.json` 是可选的 Essential Graphics 控件名和值的映射，例如 `{"Badge Opacity":35}`。工作台在临时目录复制模板，让原生 CLI 在该处解包内嵌素材。引用其他媒体时，优先使用嵌入素材或绝对路径。

- **独立交付。** `--channels rgb` 为默认值。可用 H.264、HEVC 或 AV1 的 MP4，ProRes 或无压缩 MOV，VP9 或 AV1 的 WebM，GIF、WAV、AIFF，以及下表的图像序列。省略 `--format` 时从扩展名择默认值。`H.265`、`av01`、`OpenEXR Sequence` 等格式名可直接传入。`--audio auto|on|off` 控制音轨，显式开关按产物回读核验。
- **透明视频叠层。** `--channels rgba` 的视频输出使用 `.mov`，锁定 `--format prores --prores 4444 --channels rgba --audio off`。工作台用 FFprobe 和 FFmpeg 校验 ProRes、`yuva444p12le` 和 Alpha，确认无音频并全解码。单帧透明 PNG 使用 `render-frame --transparent`。
- **图像序列。** PNG、JPEG、TIFF、EXR、TGA 使用 `现有目录/新建目录/shot_[####].png` 形式的路径。可省略 `[####]`，原生随即使用 `_00000` 形式的后缀。序列使用合成上的帧号，起始范围可能从非零帧开始。PNG、TIFF、EXR、TGA 可选 `--channels rgba` 保存 Alpha。JPEG 和 TIFF 写出为原生扩展名 `.jpg`、`.tif`。交付目录名及上级路径须能进行无歧义的原生序列展开。
- **工程队列。** 从保存的 `.ecproj` 读取已勾选且处于 Queued 状态的条目。用 `--out NEW_DIR` 指定统一的新目录，文件写到 `item-ID/module-N/` 下。工作台先让原生引擎解析名称模板，再将这些文件名重新指向临时工程的各输出模块。队列设置继续决定时间、尺寸、格式及音轨，输出路径和备用存储被收在本次交付范围。全部模块通过产物校验后发布，原工程和原先配置的目标文件保留。RGBA 视频模块须配置 ProRes 4444 并关闭音频。

| 参数 | 适用范围 |
|---|---|
| `--prores proxy\|lt\|standard\|hq\|4444\|4444xq` | ProRes MOV |
| `--bitrate KBPS` | H.264、HEVC、AV1、WebM |
| `--profile main\|main10`、`--level auto\|4.1`、`--rate-control bitrate\|quality` | HEVC、AV1 及 AV1 WebM |
| `--video-quality 1..100` | HEVC/AV1 的质量模式及 WebM |
| `--keyint FRAMES` | H.264、HEVC、AV1、WebM，0 采用原生默认 |
| `--webm-codec vp9\|av1`、`--audio-bitrate KBPS`、`--opus-app audio\|voice` | WebM，后两个选项用于 Opus 音轨 |
| `--jpeg-quality 1..100` | JPEG 序列 |
| `--exr-compression none\|rle\|zips\|zip\|piz\|pxr24\|b44\|b44a\|dwaa\|dwab`、`--exr-depth half\|float` | OpenEXR 序列 |

EffectCraft 的单项 CLI 将 `--quality` 和两个数值质量选项映射到同一个字段。需要同时设置渲染品质与压缩品质时，先在工程队列中分别指定 Render Settings 与 Output Module，再执行 `render --queue`。无头 `--gpu` 随所选工程的渲染器设置工作。 [原生参数映射](https://github.com/storytold/effectcraft/blob/v0.26.0/apps/effectcraft-cli/src/main.rs) · [队列设置和输出格式](https://github.com/storytold/effectcraft/blob/v0.26.0/crates/project/src/render_queue.rs)

```json
{"backend":"effectcraft","action":"render","project":"D:/motion/title.ecproj","args":["--out","D:/motion/title.mp4","--format","h264","--channels","rgb","--audio","on"]}
```

```json
{"backend":"effectcraft","action":"render","args":["--template","D:/motion/badge.ectemplate","--values","D:/motion/values.json","--out","D:/motion/badge.mov","--channels","rgba"]}
```

```json
{"backend":"effectcraft","action":"render","project":"D:/motion/title.ecproj","args":["--out","D:/motion/new-frames/shot_[####].exr","--channels","rgba","--exr-compression","piz","--exr-depth","half"]}
```

```json
{"backend":"effectcraft","action":"render","project":"D:/motion/queued.ecproj","args":["--queue","--out","D:/motion/new-delivery","--progress"]}
```

`bench` 的 CPU、GPU、ops 和 Roto 参数各自生效。`--ops` 会在内存中的 egui 测试上下文模拟时间线滚动和项目面板操作，测量工程另存、重开、自动保存及编辑撤销，全程无窗口。源版会访问主合成第 11 层，工作台提前校验 `--layers` 的最小值。 [EffectCraft ops 基准源码](https://github.com/storytold/effectcraft/blob/v0.26.0/crates/engine/src/system/perf.rs) · [无头界面测量](https://github.com/storytold/effectcraft/blob/v0.26.0/crates/ui-egui/src/bench.rs)

`--roto` 默认运行原生合成样本，内置样本至少测 12 帧。自备样本时，`--clip` 和 `--truth` 必须一起提供，帧与真值蒙版文件须有唯一且对应的文件名主干，可用 PNG 或 JPEG。`--fixes` 测量达到目标遮罩所需的修正次数。默认运行经典跟踪器，有已安装的兼容权重时会追加模型结果。可用 `--sam2` 和 `--mobilesam` 显式传入本机权重文件。 [EffectCraft 原生 bench 实现](https://github.com/storytold/effectcraft/blob/v0.26.0/apps/effectcraft-cli/src/main.rs)

### Replay

Replay 接受 EffectCraft 原生 JSON Lines journal。首条可省略，也可指定 `{"start":"new"}`、`{"start":"demo"}` 或 `{"start":{"project":"cut.ecproj"}}`。支持原生导出的版本、应用、系统等头部字段，以及 `#`、`//` 和 JSON 注释行。项目和允许的导入素材可相对于 journal 定位。验证后的快照才交给原生 CLI，大小和行数上限沿用原生 64 MiB 与 100,000 行。

`command` 支持工程打开和本地素材导入、常见工程与合成编辑、图层、属性、关键帧、效果、队列配置及撤销重做。`expect` 仅调用只读查询，可用 JSON Pointer 和 `equals` 校验结果。原生 `expect_no_error`、逐行 `expect_error` 和首行 `allow_errors` 均可用。`--keep-going` 收集失败后的步骤，失败断言和 panic 仍使作业失败。完整的命令与查询许可表见 `craft_cli.py`。 [原生 journal 格式](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/agents.md#repro-scripts)

```jsonl
{"start":"new"}
{"command":"comp.new","params":{"name":"Replay","width":160,"height":96,"frameRate":24}}
{"expect":{"query":"comp.info","pointer":"/frameRate","equals":24}}
```

```jsonl
{"start":{"project":"title.ecproj"},"version":1}
{"command":"layer.rename","params":{"layer":"#1","name":"Badge"}}
{"expect_no_error":true}
{"expect":{"query":"comp.info","pointer":"/layers/0/name","equals":"Badge"}}
```

## 通用命令、工程保存与桌面控制

使用 `filmcraft-exec` 或 `effectcraft-exec` 提交有顺序的原生命令。按需提供 `project` 与 `save_as`，将编辑结果保存为独立工程。EffectCraft 的 JSX 走 `effectcraft-exec` 的 `script` 参数。批量保存、脚本与实际渲染分别使用这些入口或专用输出动作。Replay 许可表用于内存复现。

需要控制已打开的本机桌面实例时，在 MCP 的 `craft_session` 打开时传入 `bridge_port`，或用 `craft-tools` 单次调用。省略 `project`，连接会使用窗口当前打开的工程。也可运行 `openedit craft-session --backend effectcraft --bridge-port 9278` 建立原生 stdio 流。无头模式收到待界面执行的命令时会提示连接桌面。`craft-tools` 的 `native: true` 可保留原始回执用于诊断。

```json
{"operation":"craft-tools","params":{"backend":"effectcraft","bridge_port":9278}}
```

## 回执与产物

成功回执含 `status: "passed"`、`backend`、`action`。执行类动作另含 `returncode` 和 `result`。基准回执附 `benchmark_stream`。FilmCraft `bench-decode` 返回 `stdout` 文本，EffectCraft CPU/GPU `bench` 返回 `stderr` 文本，`--ops` 返回 `stdout` JSON 对象，`--roto` 返回 `stdout` JSON 数组。非零退出返回 `status: "failed"` 和诊断，原生 JSON 可用时一并返回。

单文件回执还含 `output`、`bytes`、`sha256`、`probe`、`strict_decode`。批量回执的 `output` 是交付目录，`artifacts` 按输出模块或副文件列出产物。每组图像记录 `pattern`、`first`、`last`、帧数、文件总大小、首帧探测及全组解码结果。队列回执还记录条目 ID、合成和模块号。调用方需选择一个现有目录下的新文件或新目录。

工作台在同卷临时目录执行原生 CLI。媒体经 FFprobe 核对，并以 FFmpeg 严格解码。序列还要核对连续编号、原生帧数和解码实际帧数。全部检查完成后发布。原生失败、缺文件、编解码校验不符或已有交付目标会导致作业失败。Windows 同卷目录重命名可阻止并发覆盖现有交付目录。 [FilmCraft 0.21.0 CLI](https://github.com/storytold/filmcraft/blob/v0.21.0/apps/filmcraft-cli/src/main.rs) · [EffectCraft 0.26.0 CLI](https://github.com/storytold/effectcraft/blob/v0.26.0/apps/effectcraft-cli/src/main.rs)

## 自动升级回归

`craft_cli_cases.verify(job, work_dir)` 接收公共 stdio MCP 作业回调。它调用 `job('craft-cli', params)`，返回 `status` 与按用例名索引的 `cases`，每个失败项含 `error`。若设置上游候选 CLI 路径，发现用例会核对 MCP 实际使用的二进制。FilmCraft 的契约覆盖 `probe`、`bench-decode`、`render`、`export`。共享同一工程的用例分别记录结果。

运行 `openedit contract-check --out <新目录>` 可复跑整组候选用例。EffectCraft GPU 短基准在内置 3D Showcase 和独立的 Advanced 3D 立方体工程上分别执行。两个样本均记录 Full/Half 的适配器、CPU/GPU 耗时、设备到主机回读及画面像素差异。立方体工程另导出 12 帧，记录原生自动选用的渲染器并核验全解码和首帧像素。无可用无头适配器或只选到软件适配器时，两项记为 `skipped`（未验证）并附原因，有可用设备的环境会自动执行。渲染失败或缺少要求的测量数据会使对应案例失败。

```json
{"backend":"effectcraft","action":"bench","args":["--gpu","--comp","3D Showcase","--time","0.08","--n","2"]}
```

Windows x64 实机回归使用 FilmCraft 0.21.0 和 EffectCraft 0.26.0。FC 样本探测 24 fps 视频和 48 kHz 音轨，解码 5 帧，用内置预设导出 12 帧范围并抽验首帧为蓝色。三张编号 PNG 被识别为 `ImageSequence`，明确报告缺少 1 号。EC 模板包含内嵌位图，`--values` 让第 7 帧的中心 Alpha 从 255 变为 89，背景保持透明。模板 MOV 回读为 6 帧 ProRes 4444 `yuva444p12le`，解码抽帧再次确认 Alpha。未知控件触发原生报错，工程、模板、数值文件和素材摘要一致。独立 MP4 回读为 24 帧 H.264 `yuv420p` 加 AAC，抽验画面及音频峰值。内存 replay 两次返回相同的步骤和断言结果。

本轮同样经真实 stdio MCP 验证了以下场景。

- FilmCraft 输出七种帧序列和 GIF，验证缺失素材时默认拒绝发布、显式允许时保留警告。TIFF 实机经过原生队列。H.264 MOV 回读为 96×64、三帧、High profile、48 kHz 单声道，并写出含期望正文的 WebVTT。MXF OP-Atom 产出一份 DNxHR 画面和两份单声道文件，三份分别全解码。
- FilmCraft 通过公共 MCP 以 `hardwareEncoding: "auto"` 导出 15 帧。当前 Windows 主机的原生回执显示选中 NVIDIA NVENC，H.264/AAC 成片严格全解码通过。`craft_agent_cases.py` 保留跨设备自动编码回归，读取实际编码器和诊断并校验成片。
- EffectCraft 输出五种帧序列。在 OpenEXR 文件头核对了十种压缩方式与 half、float 的全部二十种组合。原生队列从两个勾选条目交付三项输出，包含透明 PNG 序列、带声 H.264 和独立 AIFF。禁用条目及原路径上的已有文件保持原样。
- EffectCraft 读回了 Main10 的 HEVC 和 AV1、VP9/Opus 与 AV1/Opus WebM、无压缩 MOV、GIF、WAV 和 AIFF。原生项目 replay 从相对路径重开并改名，断言通过，源工程 SHA-256 一致。
- EffectCraft 在 NVIDIA GeForce RTX 3060 Laptop GPU 上使用 Vulkan 运行 3D Showcase 和 Advanced 3D 短基准。两个样本的 Full/Half 都记录到设备回读。立方体样片的自动渲染选中了 GPU，12 帧视频经严格解码，抽帧核对了主体和背景像素。
- EffectCraft `--ops` 样本包含三个合成、主合成 16 层和两项素材，测量保存、重开、自动保存、撤销及无头界面性能。`--roto` 使用四帧移动图形与配对真值，读取经典跟踪器的逐帧交并比。

证据范围为 Windows x64、所列固定版本及短样本。其他硬件编码器、特定硬件编码回退组合、FilmCraft GPU 渲染、EffectCraft 的 MobileSAM 与 SAM 2.1，以及跨平台、长片吞吐和桌面实机交互仍待相应环境验证。
