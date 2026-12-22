# FilmCraft 与 EffectCraft 兼容性

2026-11-30 在 Windows x64 无头环境验证了 FilmCraft 0.21.0 与 EffectCraft 0.26.0；2026-12-22 适配并验证了 **EffectCraft 0.27.0**（搭配 FilmCraft 0.21.1）。

按剪辑任务查看[FilmCraft 能力矩阵](upstream-filmcraft.md)与[EffectCraft 能力矩阵](upstream-effectcraft.md)。两表列出已有工作台入口、可由原生命令完成的操作、已补的缺口及其验证边界。

### 这次升级在命令层改了什么

工作台提供两条 Agent 入口。`craft-tools` 根据本机程序的实时工具表返回参数，并能在一个无头会话中依次执行多项原生工具。`craft-cli` 提供媒体探测、解码测速和模板渲染等 CLI 操作。两者均经工作台公共 MCP 的 `start_job` 调用。传入已打开窗口的本地 `bridge_port`，Agent 可使用 FC 的 8 项桌面工具及 EC 桥接目录额外提供的 9 项工具。[CLI 参数、用例与覆盖边界](craft-native-cli.md)

**升级时的自动验收**：开发者运行现有的 `upstream-upgrade`，候选程序会通过 `contract-check` 执行真实 stdio MCP 工程用例。查看 `e2e.agent_cases` 定位受影响的用例、工具和读回结果。查看各组件的 `changes_from_installed` 核对版本间新增、移除和声明变化的接口。其中 `cli_help` 保存候选 CLI 帮助文本新增或删除的行，便于发现只出现在命令行的新参数。行为失败会阻止该组合通过，目录新增项会单列待测工具。已有工具、命令或特效消失且缺少已知等价入口时，`requires_adaptation` 列出受影响的 ID 并拦截候选。`command_coverage` 标明原生行为用例调用过的命令 ID，其他专项用例的覆盖另计。`desktop_bridge_protocol` 使用真实原生客户端和隔离的本地协议测试端点，核对桌面工具转发和 PNG 像素。实际窗口显示与交互需单独验收。`openedit contract-check --out <新目录>` 可以复现并保留工程及渲染证据。[等价调用与升级判定](craft-auto-adaptation.md)

| 后端 | 两个实际安装版本的对比 | 对工作台的影响 |
| --- | --- | --- |
| FilmCraft 0.20.1 → 0.21.0 | 原生 MCP 工具仍为 17 个，命令从 718 增至 748。新增 29 个 `script.*` 命令及 `timeline.slipPreview`。`graphics.set`、`media.relink`、`source.open` 的参数说明有变化。 | 可把剧本行绑定到素材拍次和源时间点。实测通过 `filmcraft-exec` 保存两行中文、建立拍次、给第二行打点，重开工程后定位到正确源片 0.5 秒。 |
| EffectCraft 0.25.1 → 0.26.0 | 原生 MCP 工具均为 27 个，命令均为 766 个。`camera.dolly`、`camera.orbit`、`camera.pan` 及 `file.import` 的参数说明有变化。 | 维护相机和导入流程时要核对参数。渲染、缓存和长 GOP 解码的行为变化还需样片验证。 |
| EffectCraft 0.26.0 → 0.27.0 | 无头 `mcp --headless` 列出 28 个工具（新增 `agent_folders`），命令从 766 增至 770（新增 `layer.mask.bounds`、`layer.resetCameraPose`、`renderQueue.progress`、`view.activatePane`），特效仍为 308 个。无头默认受限且需显式授权根目录；`--control` 桥接改用 64 位十六进制 `EFFECTCRAFT_CONTROL_TOKEN` HMAC 握手与内联 base64 截图；CLI `render` 新增 `--allow-missing`、`--allow-missing-effects`。 | 工作台对 `>= 0.27.0` 自动注入 `--headless` 与 `--automation-write-root`；合成图与缺素材查询改读 `file.saveCopy` 快照；`effectcraft-exec` / `render-overlay` JSX 改走 `effectcraft-cli script`；Windows 自动清理空 `.effectcraft-cleanup-*` 目录。 |

使用 `openedit contract-check --inventory --skip-e2e` 可重取本机两套后端的命令 ID、标签、参数说明和 MCP 工具名。省去 `--skip-e2e` 可同时执行既有合成回归。目录包含依赖工程状态及桌面交互的命令，逐项实测范围以能力矩阵为准。[FilmCraft 0.21.0](https://github.com/storytold/filmcraft/releases/tag/v0.21.0) · [EffectCraft 0.26.0](https://github.com/storytold/effectcraft/releases/tag/v0.26.0) · [EffectCraft 0.27.0](https://github.com/storytold/effectcraft/releases/tag/v0.27.0) · [0.26.0...0.27.0](https://github.com/storytold/effectcraft/compare/v0.26.0...v0.27.0)

共评估 561 条发布说明和相邻版本变更。47 条有专项验证，281 条不影响当前工作流，233 条已记录暂缓理由。发行附件列出每条变更、影响、结论和上游出处。[下载逐项兼容记录](https://github.com/buyaoqifiyiyi/editing-workbench/releases/download/v1.3.0/craft-compatibility-v1.3.0.json)

| 上游版本 | 与工作台有关的变化 |
| --- | --- |
| FilmCraft 0.21.0 | 字幕、时间码、常用编解码器和 OTIO/FCPXML 迁入共享库，工程格式升至 v19。工作台按 FilmCraft 返回的轨道 ID 写入字幕和样式，支持同一工程中的多个自定义字幕轨。 [发布说明](https://github.com/storytold/filmcraft/releases/tag/v0.21.0) |
| EffectCraft 0.25.1 → 0.26.0 | 0.25.1 迁移媒体解码并扩大部分特效参数范围。0.26.0 增加导出分段计时，改进长 GOP 解码器复用、渲染缓存和导出清理。 [0.25.1 发布说明](https://github.com/storytold/effectcraft/releases/tag/v0.25.1) · [相邻版本差异](https://github.com/storytold/effectcraft/compare/v0.25.1...v0.26.0) |
| EffectCraft 0.26.0 → 0.27.0 | 无头 MCP 强制受限（`--headless` + `--automation-write-root`），拒绝 `run_script`/`script.run`/`file.runScript`/`script_ui`/`layer.openSource`；桥接启用 HMAC 令牌握手；渲染默认拦截缺失素材与特效；改进 Roto Brush/3D 性能与位置路径缓动求值（成对验收中 93/93 用例与 308 特效全过，`contract_lt.mov` 稳态帧 `f09–f43` 逐像素一致，仅入场 `f02–f08` 与退场 `f44–f53` 存在平滑缓动差异）。 [0.27.0 发布说明](https://github.com/storytold/effectcraft/releases/tag/v0.27.0) · [相邻版本差异](https://github.com/storytold/effectcraft/compare/v0.26.0...v0.27.0) |

## 实测覆盖

- FilmCraft 生成并重开多轨工程。1080p 样本核对了原生中文字幕的时间码和烧录开关、图形文字重点字、转场、混音和透明叠层。OTIO/FCPXML 回读核对了时长与音视频片段，FilmCraft 原生命令也验证了 SRT 导入以及 SRT、WebVTT、TTML 导出。
- 通过工作台的 stdio MCP 验证时间线改稿、字幕随剪切移动、撤销重做和中断后继续导出。FilmCraft 0.20.1 和 0.21.0 均通过自定义字幕轨及独立样式测试。
- EffectCraft 0.25.1 与 0.26.0 均渲染了文字范围选择器及常规和扩展数值的 Gaussian Blur。0.26.0 实测 Particle Playground 在发射器移动后仍保留旧位置的粒子，并通过了路径修剪、关键帧、表达式和旧工程重开测试。透明叠层以 ProRes 4444 RGBA（`yuva444p12le`）导出，验证了 Alpha 重导入及与 FilmCraft 合成，成片及中间件均通过 FFmpeg 严格全解码。

## 覆盖边界

- 交换样本的音视频片段可以回读。原生字幕没有写入这两种交换文件，图形文字在 OTIO 回读时显示为离线素材，在 FCPXML 样本中缺失。
- 素材扩展名仍受工作台输入规则约束，例如 Y4M 需先转换为受支持格式。
- 实测范围为无头软件渲染及有限媒体、特效样本。桌面交互、GPU 性能与故障恢复、专业封装和模型相关特效需专项验证。

## 交换字幕伴随文件

通过 `build --export-otio` 或 `build --export-fcpxml` 导出时，工作台在交换文件旁为当前序列的原生字幕轨及含可索引文字的视频轨写出 UTF-8 SRT。同目录、同主文件名的 OTIO 和 FCPXML 共用一套字幕。已有 SRT 和轨道重名用数字后缀避开。若请求的交换文件已存在，该路径会报冲突。

`build-report.json` 中的 `interchange_subtitles` 按交换格式记录每轨的类型、工程轨道 ID、名称、SRT 路径和字幕条数。SRT 保留正文与时间轴起止时间，精度为毫秒。字体、颜色、高亮、位置和动效仍保存在原始 `.fcproj`，接收端可单独导入对应 SRT。
