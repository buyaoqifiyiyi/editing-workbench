# EffectCraft 上游能力与接入盘点

截至 2026-12-22，本机已适配并验证 **EffectCraft 0.27.0**（搭配 FilmCraft 0.21.1；本次发行基线为 0.27.0 标签 `f34b176a0ced3c852ecc5be9addffcfdbbdc1573`）。`0.27.0` Windows x64 无头会话（`mcp --headless`）列出 **28** 个 MCP 工具（新增 `agent_folders`）、**770** 个命令（新增 `layer.mask.bounds`、`layer.resetCameraPose`、`renderQueue.progress`、`view.activatePane`）和 **308** 个特效。相较 0.26.0，无头模式默认受限并要求显式 `--automation-write-root`（工作台自动注入），桥接启用 64 位十六进制 `EFFECTCRAFT_CONTROL_TOKEN` HMAC 握手与内联 base64 截图，CLI `render` 新增 `--allow-missing` 与 `--allow-missing-effects`。源码采用 MIT 或 Apache-2.0，随附资源各自保留许可。 [0.27.0 发布](https://github.com/storytold/effectcraft/releases/tag/v0.27.0) · [0.26.0...0.27.0](https://github.com/storytold/effectcraft/compare/v0.26.0...v0.27.0) · [0.26.0 发布](https://github.com/storytold/effectcraft/releases/tag/v0.26.0) · [许可与归属](https://github.com/storytold/effectcraft/blob/v0.27.0/README.md#license-and-credits)

`effectcraft-exec` 透传工程上下文中的原生命令 JSON 和 JSX。原生 CLI/MCP 另提供命令描述、属性树、效果参数查询和渲染工具。目录中的命令可能依赖素材、活动合成、模型或桌面桥接。P0 是直接影响现有剪辑交付的能力，P1 需要明确用途与样本，P2 保持原生使用。 [原生 CLI 源码](https://github.com/storytold/effectcraft/blob/v0.26.0/apps/effectcraft-cli/src/main.rs) · [Agent 接入](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/agents.md) · [MCP 约定](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/mcp.md)

动画预设可经 `craft-tools` 保存为 `.ecpreset`，应用时以目标合成的播放头为起点。用例验证不透明度与 Gaussian Blur 参数的关键帧平移、保存重开和渲染变化。以属性保存的特效参数需要目标图层已有对应特效。

原生蒙版跟踪用 `track.mask`，传素材图层、蒙版 ID、开始和结束秒数，设置 `wait: true`。回归在已知平移素材中，以 `position` 和 `positionScaleRotation` 跟踪同一段蒙版路径。重开后路径关键帧和末帧透明边界均通过核对。实际旋转、透视、遮挡及人脸模型需要对应样本。 [EffectCraft 跟踪命令](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/agents.md#mask-tracking-and-mask-interpolation)

时间线交换用 `file.exportTimeline` 和 `file.importTimeline`。OTIO、FCPXML、AAF 和 FCP7 XML 的回归将 18 帧半透明图形预渲染为 ProRes 4444 RGBA。重开 EC 后核对轨道和画面，再在 FC 导入同一个交换文件并保存副本。FC 的叠层位置和时段均符合预期，样本的合成颜色与 EC 有差异。AAF 另验证了后台导出和包含音频的正式成片。EDL 用例保留底轨和音频，OMF 用例只保留音频，两种格式都会返回丢失提示。 [EffectCraft 交换命令](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/agents.md)

对带透明缺洞的素材，用 `contentFill.set` 设置方法和工作区，再以 `contentFill.generate` 指定素材图层、输出目录与 `wait: true`。纯色样本核对了 `edgeBlend`、`object` 和 `surface`，渐变样本另验 `edgeBlend`。每组核对三帧颜色、Alpha 和重开后的合成画面。复杂纹理和移动遮挡待专项验证。

| 能力家族 | 当前接入 / 工作台入口 | 原生透传或原生工具 | 未接、优先级与下一步 | 证据与限制 | 官方来源 |
| --- | --- | --- | --- | --- | --- |
| 工程、合成与预合成 | `render-overlay`、`build` 可引用已有 `.ecproj`，按名称或 ID 选合成，另存可编辑工程并输出透明叠层 | `comp.*`、`project.*`、`file.importProject`。原生 MCP 有 `get_project`、`get_comp` | **P0 已补**。已有工程直接复用，保留复杂合成和动画。跨项目收集和模板变量另评 | 双合成工程按名称和 ID 取用，并验证相对路径、外链实拍素材和源 SHA-256。选中合成沿用原尺寸和帧率 | [工程及合成](https://github.com/storytold/effectcraft/blob/v0.26.0/README.md#what-effectcraft-is) · [工程格式](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/file-format-parity.md#after-effects-own-formats) |
| 预览、审阅与帧定位 | `render-overlay` 接受 `--preview-time`，原生工程 spec 接受 `preview_frame`。`preview` 输出 PNG，MCP `preview_frame` 返回内联 PNG | 原生 CLI `render-frame --frame`，原生 MCP `render_frame` / `render_preview`；后者支持时间列表和缩略图拼图 | **P0 已补**。原生帧索引适合检查逐帧切换；高层实时播放和拼图暂留原生 | 24 fps 第 11、12 帧的遮罩位置符合预期。集成实测 MCP 第 7 帧与原生 PNG 的 RGBA 逐像素相同 | [CLI 预览参数](https://github.com/storytold/effectcraft/blob/v0.26.0/apps/effectcraft-cli/src/main.rs) · [MCP 输出](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/mcp.md) |
| 素材、解释、序列与代理 | 声明式 footage、既有合成外链、计划素材记录。`inspect` / `normalize-media` 可前置检查或转换 | `file.import`、`footage.*`、`file.collectFiles`，原生覆盖分层图像、图像序列、视频和音频 | `craft-tools` 已验证代理切换、帧率解释、离线重连、按目录预检和工程收集。专业格式仍按素材专项验收 | 实拍 MP4 相对路径可编译重开。合成样本移走原片后，收集工程仍能重开、预览和导出 ProRes 4444 RGBA。收集副本与源文件 SHA-256 一致 | [素材解释与媒体管理](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/footage.md) · [素材格式](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/file-format-parity.md#footage-video-and-audio) |
| 图层、合成模式、层级与调整层 | `render-overlay` / `build` 有文字、形状、纯色、素材和相机层，支持变换、混合模式 | `layer.addItem`、`layer.setParent`、`layer.newAdjustment`、空对象、预合成和图层样式 | **P1 候选**。常用素材可声明式描述，父子绑定用命名 parent 引用，空对象和调整层可用 null、adjustment 图层类型 | 前轮图形叠层和本轮实拍遮罩提供像素证据。已检查两级父子链保存重开、调整层作用范围和预合成前后的像素。布尔开关和混合模式组合仍需逐项验收 | [图层与混合能力](https://github.com/storytold/effectcraft/blob/v0.26.0/README.md#animate) |
| 形状、自由路径与运算器 | 形状层、描边、填充、自由路径及 Trim Paths，可用于叠层配方 | `shape.*`、`path.*`、`layer.addShapeItem`，含重复器、偏移、合并路径及更多运算器 | **P1 保持**。只在模板需要时扩充声明式运算器 | 前轮实测路径修剪，本轮椭圆作为轨道遮罩源。原生运算器组合未穷举 | [形状与路径](https://github.com/storytold/effectcraft/blob/v0.26.0/README.md#animate) |
| 文字、字体、范围样式与文字动画 | 文字层、字符级编辑、范围选择器、可变字重、打字机预设和 CJK 字体 | `text.*`、`layer.setText`、`layer.applyTextPreset`，原生 MCP `list_fonts` | EC 0.26.0+ 全选用 `text.edit(select="all")`；命令目录返回可用模板 | 字符选区、插入、删除和撤销均有回读；字重、选择器位移、打字机显字和重开以 RGBA 像素核对。字体证据随本机字库记录 | [原生文字与动画](https://github.com/storytold/effectcraft/blob/v0.26.0/README.md#animate) · [字体格式](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/file-format-parity.md#interchange-and-data) |
| 图层遮罩与轨道遮罩 | 图层 `masks` 支持每个遮罩单独羽化、外扩或收缩、不透明度和衰减曲线。已有工程可编辑局部羽化点。目标图层的 `track_matte`，按 spec 中的唯一图层名引用 | `mask.*`、`layer.setMask`、`layer.setTrackMatte` | **P0 已补**。实拍画中画、文字揭示和运动图形可直接使用已有层作遮罩 | 两遮罩工程重开后分别保留 100% 和 60% 不透明度；四帧 ProRes 4444 的透明通道已与预览逐像素比对。以同一实拍素材抽验四种模式的 RGBA PNG，中心／外侧 Alpha 分别为 `255/0`、`0/255`、`64/0`、`191/255` | [原生遮罩与轨道遮罩](https://github.com/storytold/effectcraft/blob/v0.26.0/README.md#animate) · [命令调用规范](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/agents.md) |
| 关键帧、表达式和脚本 | 声明式关键帧和表达式，`render-overlay` 支持 `script`，`effectcraft-exec` 支持 JSX | `keys.*`、`prop.*`、`expr.*` 及原生 MCP 的属性、关键帧、批处理和脚本工具 | **P0 保持**。0.27.0 无头受限模式拒绝 `run_script`/`script.run`/`file.runScript`/`script_ui`；工作台 `render-overlay` 与 `effectcraft-exec` 自动改走 `effectcraft-cli script --json --save-as` | 前轮实测关键帧、表达式及引擎渲染。已验证 hold、弧形位移、不透明度缓动、成组重定时和 FC 成片。脚本对象模型和交互界面覆盖以固定标签为准 | [表达式与动画](https://github.com/storytold/effectcraft/blob/v0.26.0/README.md#animate) · [脚本对象模型](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/scripting-parity.md) |
| 时间映射、帧率、运动模糊与标记 | `timeRemap`、素材入出点、运动模糊和合成前缀导出，`craft-tools` 可设置帧混合与合成或图层标记 | `time.*`、`markers.*`、`layer.frameBlending`、`layer.enableTimeRemap` | 三种帧混合模式已在半帧样本比较像素。合成标记可转到图层，重新打开可读取标记时间、时长、评论和标签 | 另有 24 fps 精确帧和 18／6 帧前缀样本。非整数帧率与复杂运动的全片比较需专项验证 | [原生时间工具](https://github.com/storytold/effectcraft/blob/v0.26.0/README.md#animate) |
| 特效、调色、键控与模拟 | 声明式 `effects` 按名称或 ID 加载并设参，参数可关键帧化。复杂特效组可随工程复用 | `effect.*`、原生 MCP `list_effects` / `add_effect`。目录还有层样式、色彩空间和多种媒体效果 | **P1 保持**。优先对常用效果做画面回归，按目标素材评估高级键控、HDR、OCIO 和外部插件 | 前轮验证 Gaussian Blur、数值范围和 Particle Playground 粒子保留。实机扫描 308 项，参数目录与像素验收范围不同 | [特效及参数](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/effects.md) · [特效覆盖](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/effects-parity.md) |
| 3D、相机、灯光与模型 | 声明式相机可按名称跟焦，3D 层支持纵深运动。原生接口可以从素材求解相机、设置地面、创建空对象并导出 Blender 脚本 | `camera.*`、`light.*`、`material.*`，原生可导入 GLB/glTF、OBJ、STL 和有限 FBX | **P1 候选**。优先原生复用，只有可复用镜头需求时才加轻量灯光或相机参数 | 已验证对焦表达式、环绕控制、双眼视差、相机求解后按帧回读和 Blender 背景模式导入。灯光、阴影、模型材质和软阴影未在本轮专项复验 | [原生 3D](https://github.com/storytold/effectcraft/blob/v0.26.0/README.md#3d) · [模型格式](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/file-format-parity.md#3d-models) |
| 跟踪、稳定、Roto、修补与绘制 | EC 叠层通过 `motion_track` 将单点平移写入目标图层。`craft-tools` 可运行 Warp Stabilizer。工作台另有独立离线抠像和修补链路 | `track.*`、`warp.*`、`roto.*`、`objectMatte.*`、`contentFill.*`、`paint.*`、`puppet.*`，部分依赖辅助进程或模型 | 已验证单点位置跟踪、Warp 的 No Motion 模式、五类木偶图钉及笔刷、仿制和擦除。实拍遮挡、手持长镜头和 Roto 仍需专门样本 | Warp 回归重开工程并逐帧比较含平移和旋转抖动的 16 帧合成样本。正反向跟踪、稳定锚点、木偶动画与逐帧擦除有透明视频回归 | [Warp Stabilizer](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/agents.md#warp-stabilizer) · [Roto/SAM 2](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/roto-brush-sam2.md) |
| 模板、共享资源与数据图形 | `craft-cli` 的 `render-frame`、`render` 可接收 `.ectemplate` 和变量 JSON；已有叠层配方及 `.ecproj` 复用 | `templates.*`、`essential.*`、`library.*`，原生数据支持 JSON、CSV、TSV | **已接**可编辑模板创建、图形实例的媒体与属性覆盖、逐项恢复与写回。批量文案、字体替换及跨工具模板需各自的样片 | 实测内嵌图片及不透明度变量，预览 Alpha 从 255 变为 89，导出六帧透明 MOV 后核对了首帧像素。错误变量名被拒绝，源文件摘要保持一致 | [模板 CLI](https://github.com/storytold/effectcraft/blob/v0.26.0/apps/effectcraft-cli/src/main.rs) · [格式与数据](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/file-format-parity.md) |
| 渲染、队列、音频与性能 | `render-overlay` 输出 RGBA PNG 与无音频 ProRes 4444 MOV，`build` 将透明叠层交给 FilmCraft 混合并导出成片 | `renderQueue.*`、`render.*`，原生 CLI 提供图像序列、压缩视频、音频和渲染参数 | **P0 保持**透明编码及严格解码。`craft-cli` 实测 EXR 序列、原生队列、WAV 和 AIFF；长项目资源消耗仍需验证 | 已核对透明中间件及最终成片。EC 工程音频不随叠层进入剪辑轨。GPU、长项目吞吐及连续视听审查需专项验收 | [原生渲染与音频](https://github.com/storytold/effectcraft/blob/v0.26.0/README.md#export) · [队列格式](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/file-format-parity.md#render-queue-outputs-outputformatall-14) |
| 格式互操作、桌面监看与自动化 | 工作台交付 `.ecproj`、PNG 与透明 MOV，`craft-tools` 可导入和导出时间线 | `file.importLottie`、`file.exportLottie`、`file.importTimeline`、`file.exportTimeline`。桌面控制通道另有面板操作 | Lottie 形状动画往返、EC 与 FC 的时间线交换已有样本。本地桌面桥可连窗口并返回截图 | 已核对 Lottie 位置关键帧、交换文件的音视频边界、透明中间件和格式丢失提示。复杂资产、第三方播放器和真实窗口另验 | [原生往返范围](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/file-format-parity.md) · [桌面与无头边界](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/control-protocol.md) |

## 参数与交付

`overlays[].layers[].masks` 支持自定义顶点及贝塞尔切线，可保存为可编辑的 EC 路径。EC 0.25.1 和 0.26.0 均已核对直边、曲边和反转的透明区域。升级回归还会检查插点、移动、平滑和打开闭合路径后的工程读数。[剪辑计划写法](../src/openedit_engine/runtime/guides/editing.md)

EC 单点位置跟踪已接入 `render-overlay` 和剪辑计划的 `motion_track`。升级回归用 8 帧已知平移素材验证整段正向分析和第 2 至第 6 帧的反向分析。回执保留重开工程后的最大坐标误差，并逐帧验证 ProRes 4444 输出的 Alpha 区域。原生 `track.stabilize` 另验反向分析和锚点关键帧，重置、切换及删除其他跟踪器后，已有跟踪数据仍可回读。这里的实测范围是有纹理、没有遮挡的平面位移，透视、相机解算、真实拍摄遮挡和 Roto 模型需专门素材。[编辑指南](../src/openedit_engine/runtime/guides/editing.md)

- `render-overlay --spec overlay.json --out <目录>` 可使用 `{"project":"motion/titles.ecproj","comp":"Main Title","preview_frame":12}`。`comp` 可填正整数 ID，省略时使用活动合成。相对 `project` 和声明式 footage 路径以 JSON 文件所在目录为基准，内联 JSON 以进程工作目录为基准。`build` 计划中的路径以计划所在目录为基准，原生工程内部相对素材以 `.ecproj` 所在目录为基准。
- `preview_frame` 是原生合成的零基帧号，只指定预览 PNG。`--preview-time` 使用秒，两者互斥。原生工程模式与 `recipe`、`layers`、`script`、`motion_blur` 互斥。独立渲染默认取源合成全长，`duration` 可选取从 0 秒开始的前缀。计划内仍须指定 `start` 与 `duration`，`start` 定位 FilmCraft 时间线落点。源工程保留，交付目录中另存 `.ecproj`，外链保留为引用。工作台跳过原生工程叠层缓存，以便素材更新后重新渲染。
- `preview --project titles.ecproj --comp "Main Title" --times 0.25 0.5 --out <目录>` 可给多个秒值，可用 `--max-side` 限长边。MCP `preview_frame` 接受 `project`、`seconds`、`out`、可选 `comp`、`max_side`，返回报告和内联 PNG。此入口的时标为秒。
- 声明式图层可填 `"track_matte":{"layer":"Gate","kind":"alpha"}`。`Gate` 必须是同一 spec 中唯一命名的另一图层，可列在目标前或后。`kind` 默认为 `alpha`，另接 `alphaInverted`、`luma`、`lumaInverted`。按原生语义，遮罩源供合成取样，默认隐藏于画面。

## 本轮验收

- 使用 Video Depth Anything 示例中的实拍片段建立含两个合成的工程。已验证独立 CLI 渲染和相对路径读入。24 fps 的 `Main Title` 在零基第 11、12 帧之间从左侧遮罩切到右侧，原生 PNG 和解码后 ProRes 的左右 Alpha 读数均为 `[255,0]`、`[0,255]`。可编辑副本重新打开后仍能取外链素材，原工程摘要一致。 [实际媒体来源](https://github.com/DepthAnything/Video-Depth-Anything/blob/main/assets/example_videos/davis_rollercoaster.mp4)
- 用公开 CLI `build` 将两段原生工程叠层和一段声明式轨道遮罩叠到 FilmCraft 时间线。3 个中间 MOV 分别为 18、6、12 帧，FFprobe 确认为 ProRes 4444 与 `yuva444p12le`。三个 MOV 和 42 帧 H.264/AAC 成片均经 FFmpeg 严格全解码。FilmCraft PNG 和解码后的 MP4 像素均确认遮罩内出现素材、遮罩外保留底片。
- 集成方另用实时 stdio MCP 跑通混合工程，1080p 成片及两份遮罩 MOV 严格全解码通过。另经 `.ecproj` 公共预览入口，MCP 内联返回的 `Main Title` 第 7 帧与原生同尺寸 PNG 的 RGBA 像素完全一致，源工程摘要一致。CLI 与 MCP 证据各有独立回执。
- EC 专项覆盖原生工程重开、相邻帧、时长边界、帧／秒互斥、声明式素材相对路径和遮罩引用。既有 EC 缓存专项覆盖命中、禁用和损坏恢复。前轮字幕、媒体及 Craft 兼容专项见[兼容性记录](craft-compatibility.md)。

## 原生工具自动回归

`effectcraft-exec` 原有入口接受命令和可选 JSX，`save_as` 与结果中的活动合成提供保存和检查。直接工具调用还可以在同一会话中读取属性树、改关键帧、撤销重做、组批和获取内联联系表。`effectcraft_native_cases.verify(run, work_dir)` 为这些行为建立了独立用例。本机 0.27.0（`mcp --headless`）从 `tools/list` 枚举的 **28** 个工具（较 0.26.0 的 27 个新增 `agent_folders`，工作台自动注入 `--headless` 与 `--automation-write-root`）均在临时原生 stdio 客户端实跑。升级验收从工作台公共 stdio MCP 重跑这些工程用例。0.26.0 起还用明确的三维枢轴测试相机绕转、平移、推进，核对位移和距离，再重开工程读回相机位置。特效目录回归逐个挂载已声明的特效，保存后在新会话重开工程，逐项核对 ID 和顺序，并把每项特效单独应用于测试图层，输出一帧 80×48 的 RGBA PNG，解码并记录摘要。各参数的画面语义由专项样本验证。 [固定标签 MCP](https://github.com/storytold/effectcraft/blob/v0.27.0/docs/mcp.md) · [无头 CLI](https://github.com/storytold/effectcraft/blob/v0.27.0/apps/effectcraft-cli/src/main.rs)

| 用例 | 原生工具 | 可重复的断言 |
| --- | --- | --- |
| 命令、特效和字体 | `list_commands`、`command_list`、`describe_command`、`list_effects`、`list_fonts` | 命令别名查询结果一致，建合成参数有帧率，Gaussian Blur 可查，字体计数与样式数据一致。 |
| 工程、合成和状态 | `open_project`、`execute_command`、`command_run`、`get_project`、`get_comp`、`get_state`、`doc_inspect` | 从空工程建 160×96、24 fps 合成并加形状层，校对工程和合成的 ID、图层及活动状态。 |
| 属性、关键帧和 PNG | `get_layer`、`get_property`、`set_property`、`add_keyframe`、`render_frame`、`render_preview` | 改不透明度为 80%，写入两个 Hold 关键帧。单帧和两格内联 PNG 的 Alpha 与预期位置一致。 |
| 特效、另存和重开 | `add_effect`、`save_project`、`open_project`、`get_property` | 模糊量 12 和位置关键帧在另存、同会话重开和新会话加载后均可回读，读取前后工程 SHA-256 一致。 |
| JSX、撤销与历史 | `run_script`、`undo`、`redo`、`history`、`get_property` | 0.26.0 用 JSX 改不透明度为 60% 并验证撤销/重做与历史跳转；0.27.0 无头受限模式下断言 `run_script`/`script.run`/`file.runScript` 返回 `confined` 错误且会话保持可用，撤销/历史改用 `set_property` 验证；JSX 走 `effectcraft-cli script --json --save-as`。 |
| 批处理 | `batch`、`command_batch` | 引用前一步新增的图层并开启 Solo，一次撤销整组。非原子批处理依次定位第 6 和第 12 帧。 |
| 区间媒体交付 | `execute_command` 调 `renderQueue.add` 和 `renderQueue.render` | 0.50–0.75 秒导出六帧 ProRes 4444 RGBA，FFprobe 读回 `yuva444p12le`，FFmpeg 严格全解码通过，首帧 Alpha 证明输出从第二个关键帧开始。0.27.0 起 `craft-cli` `render` 支持 `--allow-missing` 与 `--allow-missing-effects`，Windows 自动清理空的 `.effectcraft-cleanup-*` 目录。 |
| ScriptUI 面板交互 | `run_script` 和 `script_ui` 的全部 5 项动作 | 0.26.0 在无头会话中创建脚本面板、填写中文、点击按钮、读回回调修改后的字幕再关闭；0.27.0 无头受限模式下验证 `script_ui` 被安全拒绝（`confined`）。 |
| PhotoCraft 分层工程导入（0.26.0 起） | 用 `execute_command` 执行 `file.import`，在 `params.paths` 中指定本地 `.pcraft`，在 `params.importAs` 中选择导入方式 | 工作台自带 32×24 双层色块样例。以 `footage` 导入可得到整图，`composition` 和 `compositionLayerSizes` 可保留 Badge、Background 两层。三种模式均保存 EC 工程、重开、核对图层并逐像素检查预览。 |

分层导入使用 PhotoCraft 保存的图层像素；部分蒙版、效果和色彩配置受上游支持范围限制。此版本的 `compositionLayerSizes` 对 PhotoCraft 图层仍保留文档画布边界，Agent 可以从导入结果的 `warnings` 查看上游说明。验证所用的合成色块由 PhotoCraft CLI 0.23.1 生成，运行回归只需 EC 读取随工作台分发的样例。

每次 `run('effectcraft', calls, project=None)` 在同一作业内保留工程和历史状态，返回与 calls 等长且顺序一致的原生结果。用例会给产物分配独立目录，并按能力报告成败。`render_preview` 的结果需要保留原生 image 内容块，以便解码检查像素。用例只创建本地合成和文件。传入 `bridge_port` 后，目录额外开放 9 个桌面工具。升级回归用原生桥接客户端检查这 9 项的协议转发、中文及截图回传。真实窗口、GPU 与 Roto 权重、外部下载和发布仍需对应环境。 [桥接和原生工具范围](https://github.com/storytold/effectcraft/blob/v0.26.0/README.md#built-for-agents) · [Roto 模型依赖](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/roto-brush-sam2.md)

实机升级回归经工作台公共 MCP 调用了以上 27 个原生工具。`craft-cli` 另验证了模板预览与透明区间渲染、独立交付带声 MP4、用 `bench` 读取渲染性能和用 `replay` 重放带断言的编辑记录。[原生 CLI 子命令](https://github.com/storytold/effectcraft/blob/v0.26.0/apps/effectcraft-cli/src/main.rs)

### 图层样式和渲染队列

工程内的图层样式可以通过 `craft_session` 编辑。添加样式后调用 `get_layer(flat=true)`，用返回的 `layerStyles/` 路径读写属性。例如颜色叠加的 `layerStyles/colorOverlay/color` 接受归一化 RGBA。查询 `layer.style.options` 的命令目录会得到 `inspect_properties` 调用模板。九种原生样式均已和无样式底图做像素对照，移除后还原底图。颜色叠加另有重开后取色、禁用及移除验证。PSD 导入样式的转换需要含样式的 PSD 样本。

渲染队列支持复制、重排、开关、设置输出模块和路径、保存及应用模板。本机样本涵盖透明六帧 ProRes 4444、全长与半分辨率 H.264、单帧 PNG 及队列重开。运行长任务时，可在同一 `craft_session` 中调用 `renderQueue.render(wait=false)`，再用 `renderQueue.list` 查看状态。取消时调用 `renderQueue.stop`，持续查询到目标条目为 `UserStopped` 即可确认。桌面完成通知仅核对标志位。

### 图层选择、对齐与分布

FC 和 EC 使用各自的原生图层坐标。EC 的 `layer.align` 在显式传 ID 时会移动锁定图层。工作台的 `effectcraft_layout` 会在同一个会话内读取图层开关，过滤锁定目标，然后提交一次原生编辑。用例从渲染图读取三个不同尺寸色块的边界，逐项核对六个方向上的画布对齐、选区对齐和边缘或中心分布。另验多选、平移、层序遮挡、锚点位置补偿和工程重开。

### 图层时间与脚本出错处理

EC 0.26.0 在 24 fps 四段颜色素材上实测了逐帧及十帧移动、滑移、时间伸缩、倒放、启用时间重映射、定格当前帧和定格裁剪后的最后一帧。`layer.freezeOnLastFrame` 会将最后保留的源帧延长到合成结尾。多层顺序排列与交叉叠化用透明通道检查指定帧的可见性和叠化进度。

从工作台执行 `run_script` 或 `script.run` 时，EC 返回的顶层 `ok:false` 会使该工具调用失败。0.26.0 活动会话返回原生错误消息和行列，可在同一会话继续编辑。0.27.0 无头受限模式下，上述脚本工具与 `file.runScript`、`script_ui` 均会被明确拒绝（包含 `confined`），会话本身保持可用；需要执行 JSX 时改走 `effectcraft-exec` 或 `render-overlay`（底层调用 `effectcraft-cli script --json --save-as`）。在 `craft-tools` 的有序调用列表中，脚本抛错或受限拒绝会阻止列表后续步骤执行。脚本正常返回布尔值 false 会保留为成功结果。

### 预合成、引用关系与画布

`layer.precompose` 支持将属性移入子合成，单素材也可用 `mode="leave"` 保留外层属性。`file.replaceWithPrecomp` 可将同一素材在多个合成中的使用位置一并换成共享预合成。在展开前获取 `layer.unprecompose` 目录中的 `alternative_calls.inspect_unpack`，指定目标层即可用 `dryRun=true` 查看会丢失的属性。强制展开会丢失外层的非默认不透明度，回归会取样 Alpha 并验证一次撤销可以恢复画面。

无头工作台的 `comp.flowchart` 和 `comp.miniFlowchart` 会返回每个图层的来源引用。0.27.0 起，工作台内部 `effectcraft_composition_graph` 与 `effectcraft_missing_footage` 改读 `file.saveCopy` 导出的 `.ecproj` 快照（不再依赖无头受限的 `run_script`）；预合成跳转在 0.27.0 无头受限模式下改用 `comp.open` / `comp.close`（`layer.openSource` 会被拒绝）。该图覆盖素材和合成之间的来源关系，表达式、父子变换及轨道遮罩需通过相应属性查询。画布回归覆盖九种锚点改尺寸、边界和选区裁剪、缩放、工作区修剪与当前帧导出。分层 PSD 通过回导、关层和取色验收，分层 EXR 逐一解码合成及各层的 RGBA 再与独立渲染逐像素比较。

### 同图层的效果编辑和管理器查询

EC 0.26.0 的无头 `effect.manage` 返回打开管理器的前端指令。工作台在命令目录提供两个只读调用模板，分别查询插件和辅助程序清单。此路径已实测空插件、空辅助程序的环境；外部插件的安装和运行需另验。

工作台回归在已有一个效果的图层上添加 Tint，核对改色后保存重开、黑白映射交换、撤销、旁路和移除后的 RGBA 画面。另验复制、重排、粘贴和重置，检查同名效果的 UID、顺序、映射值及副本独立性。用例使用程序生成的小图层，可随上游版本验证自动运行。

### 可编辑模板与实例

工作台回归从素材创建 `.ectemplate`，检查主合成、属性与媒体控件、分组排序、注释、镜像、链接和解除链接。导入新的父合成后，同时替换图案和透明度，从实例恢复图案或把透明度写回源合成，重开检查父合成和源合成两幅画面。模板包的哈希在实例改稿前后一致。EC 0.26.0 原生的 `essential.revert`、`essential.pushToComp` 会把字符串控件名当作省略选择器。工作台单命令先向实例查出唯一数字 ID，名称重名、缺失或显式空值会报错。

### 笔刷、仿制和擦除

Agent 可用 `paint.presets` 查预设，用 `paint.brushPreset` 按名称选笔刷，再用 `paint.options` 调整默认值。`paint.stroke` 返回可编辑的笔画 ID。`kind=clone` 支持从图层指定位置取样，`eraseMode=paintOnly` 可擦去笔画露出底图，`layerSourceAndPaint` 可擦穿图层。使用 `durationMode=singleFrame` 和 `frame` 能只改一帧。回归用例重开工程后移除一笔，验证仿制区域保留，并核对八帧透明视频中擦除的帧号。

### 木偶变形与录制

木偶变形的 10 个 `puppet.*` 命令有独立工作台回归。样本给透明图层放置五类图钉，调整网格，按选择删除，设置末端位移、关节延迟跟随及采样轨迹。重开工程验证动作和图钉属性，导出 ProRes 4444 并检查逐帧 Alpha。见[FC 与 EC 原生命令专题手册](../src/openedit_engine/runtime/references/craft-native-cookbook.md#让透明图层弯曲和随动)。

### 声音幅度与动画关键帧

EC 的按标签选键、时间偏移、单侧缓动、空间切线及助手命令都有可重跑的工程用例。分组改稿用两个 80% 不透明度关键帧检查选择范围、标签跨会话恢复、静音和解除静音，再把空间路径由弧线改成直线。重开后导出 16 帧 ProRes 4444 视频，检查中间两帧的整幅 Alpha 与预览。助手用例覆盖指数缩放、生成抖动键再平滑、分层错开，以及从 CSV 导入相机并检查三维图层投影。相机用例使用两个位置采样。

EC 0.26.0 的 `keys.audioToKeyframes` 会生成控制图层并返回图层 ID。工作台为该命令提供 `inspect_controller` 读取模板。回归样本依次播放静音、左声道、右声道、双声道，检查三个滑块在 24 fps 合成中各自的 24 个关键帧，再用双声道值实际驱动图形透明度。烘焙前后对照四个时间点的 RGBA，保存重开并将其中一个烘焙键改为完全不透明，检查另外三个时间点的画面。
