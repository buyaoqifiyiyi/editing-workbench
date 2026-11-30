# FilmCraft 与 EffectCraft 兼容性

2026-11-30 在 Windows x64 无头环境验证了 FilmCraft 0.21.0 与 EffectCraft 0.26.0。

共评估 561 条发布说明和相邻版本变更。47 条有专项验证，281 条不影响当前工作流，233 条已记录暂缓理由。发行附件列出每条变更、影响、结论和上游出处。[下载逐项兼容记录](https://github.com/buyaoqifiyiyi/editing-workbench/releases/download/v1.3.0/craft-compatibility-v1.3.0.json)

| 上游版本 | 与工作台有关的变化 |
| --- | --- |
| FilmCraft 0.21.0 | 字幕、时间码、常用编解码器和 OTIO/FCPXML 迁入共享库，工程格式升至 v19。工作台按 FilmCraft 返回的轨道 ID 写入字幕和样式，支持同一工程中的多个自定义字幕轨。 [发布说明](https://github.com/storytold/filmcraft/releases/tag/v0.21.0) |
| EffectCraft 0.25.1 → 0.26.0 | 0.25.1 迁移媒体解码并扩大部分特效参数范围。0.26.0 增加导出分段计时，改进长 GOP 解码器复用、渲染缓存和导出清理。 [0.25.1 发布说明](https://github.com/storytold/effectcraft/releases/tag/v0.25.1) · [相邻版本差异](https://github.com/storytold/effectcraft/compare/v0.25.1...v0.26.0) |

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
