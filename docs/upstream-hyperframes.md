# HyperFrames 上游能力盘点（0.10.0）

版本与许可沿用 [component-compatibility.md](component-compatibility.md) 已核实结论：HyperFrames 0.10.0（Apache-2.0，2026-11-30 发布，breaking 要求 Node ≥22.19 + Undici 8），GSAP 3.15.1。本轮只接无头能力，GUI/云/外发入口一律不接。能力描述取自本机 0.10.0 CLI `--help` 与官方发布说明。

## 能力家族

| 能力家族 | 上游命令/变化 | 已接/未接 | 工作台入口 | 排序理由 | 证据 / 明确边界 | 官方来源 | 下一步 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 无头渲染质检 gate | `check`（lint+runtime+layout+motion+WCAG contrast+craft+audio+hdr 一次浏览器会话）；0.10.0 修复 check 与截图一致性 | **已接·本轮增强** | `hyperframes_backend.build_overlay` 的 `spec.check`（opt-in、非 draft） | **高**：运动叠层最易在转场接缝出现瞬时重叠/越界，单帧预览看不出 | 本轮加 `--at-transitions` 并输出结构化摘要；真实渲染回执 41 个 layout 采样含 33 个转场采样、8 pass 全 ok、ProRes `yuva444p12le` 严格解码通过；注入运行时 JS 错误被 check 拦截（`runtime/page_error`）。边界：craft 对短叠层报 `line_unread` 警告（非错误、不阻断）；check 仍 opt-in 且 draft 跳过 | [v0.10.0](https://github.com/heygen-com/hyperframes/releases/tag/v0.10.0) · 本机 `check --help` | 评估把 check 作为非 draft 渲染默认预检；短叠层可考虑 `--no-craft` 降噪 |
| 静态 lint | `lint --json` | 已接 | `build_overlay` 渲染前必跑 | 高：~0.5s 拦截结构错误 | 既有回归通过；负例 `root_missing_dimensions` 在 lint 阶段即被拦 | [repo](https://github.com/heygen-com/hyperframes) | 保持 |
| 渲染 | `render --format mov/mp4/webm`；0.10.0 分布式渲染共享视频测量、4k 每段只捕捉一次 | 已接 | `build_overlay` `render --format mov` | 高：核心产出 | 真实渲染 + 严格全解码 + alpha 核验通过；分布式性能随 CLI 自动获得 | [v0.10.0](https://github.com/heygen-com/hyperframes/releases/tag/v0.10.0) | 保持 |
| 关键帧截图 | `snapshot --at` | 已接 | `build_overlay` `render_video=False` 分支 | 高：静帧质检 | 既有 self_check 覆盖 | [repo](https://github.com/heygen-com/hyperframes) | 保持 |
| 运行时校验 | `validate`（**上游已弃用，改用 check**） | 未接 | — | 低：已被 check 取代 | 本机 `validate --help` 标注 deprecated | 本机 CLI | 不接 |
| 时间线布局巡检 | `inspect` | 未接 | — | 中：check 已含 layout，独立巡检长时间线才有增量 | 本机 `inspect --help` | [repo](https://github.com/heygen-com/hyperframes) | 长叠层/多段工程再评估 |
| 关键帧 onion-shot 诊断 | `keyframes` | 未接 | — | 中：运动诊断候选 | 本机 `keyframes --help` | [repo](https://github.com/heygen-com/hyperframes) | 与引擎运动质检去重后评估 |
| 渲染对原片逐帧评分 | `diff` | 未接 | — | 中：与原片一致性 QC | 本机 `diff --help` | [repo](https://github.com/heygen-com/hyperframes) | 候选，需定义参考片来源 |
| 视频测量 | `measure`（clock/cuts/events/frames/motion/crops/boxes/eases/look） | 未接 | — | 中：与引擎素材分析重叠 | 本机 `measure --help` | [repo](https://github.com/heygen-com/hyperframes) | 与引擎 inspect/motion_flow 去重 |
| 音频测量/节拍/响度 | `audio` / `beats` / `normalize-audio` | 未接 | — | 低·中：与引擎 audio_master/beats 重叠 | 本机 CLI | [repo](https://github.com/heygen-com/hyperframes) | 评估去重，避免双套响度逻辑 |
| 调色/变体对比 | `grade-compare` / `compare` | 未接 | — | 低：创意对比候选 | 本机 CLI | [repo](https://github.com/heygen-com/hyperframes) | 按需 |
| 确定性媒体处理 | `media-treatment` | 未接 | — | 低 | 本机 CLI | [repo](https://github.com/heygen-com/hyperframes) | 按需 |
| 网站捕捉 | `capture` | 未接 | — | 低：涉网络/隐私边界 | 本机 CLI | [repo](https://github.com/heygen-com/hyperframes) | 离线边界，不接 |
| 云/分布式部署 | `cloud` / `lambda` / `cloudrun` | 未接 | — | 不接：外发/付费 | 本机 CLI | [repo](https://github.com/heygen-com/hyperframes) | 授权边界，不接 |
| GUI/桌面 | `preview` / `present` / `open` / studio | 未接 | — | 不接：禁止 GUI | 本机 CLI | [repo](https://github.com/heygen-com/hyperframes) | 禁止 |
| 本地 AI | `tts` / `transcribe` / `models` / `remove-background` | 未接 | — | 低：与引擎离线 AI 重叠，许可/权重边界 | 本机 CLI | [repo](https://github.com/heygen-com/hyperframes) | 不重复接入 |
| 工具维护 | `browser` / `doctor` / `clean` / `upgrade` | 部分（browser 由工作台发现） | `runtime_paths.discover_chromium_browser` | 低 | 工作台自管浏览器发现 | [repo](https://github.com/heygen-com/hyperframes) | doctor 可作环境诊断候选 |

## 本轮实现与实测

- 改动 `hyperframes_backend.py`：check 分支加 `--at-transitions`；新增 `_summarize_check` 把 check JSON 折叠为可操作摘要（`ok/errors/warnings/infos`、逐 pass 计数、`layout_samples/transition_samples`、findings 列表）；失败时按首批 error 的 `pass/code/message` 报错。复用既有 `spec.check` 入口，未新增参数。
- **variables 上游限制**：0.10.0 的 `check`/`lint`/`snapshot` 均无 `--variables` 支持（仅 `render` 有，本机 CLI help 核实）。`check=true` 且 spec 带 `variables` 时，摘要标注 `variables_applied=false` 与说明：该 gate 校验的是默认变量页面，渲染变体未经 check 校验。
- **缓存键计入实际生效的 check**：`_overlay_cache_key` 增加 `check_effective`，渲染路径传入 `spec.check and not draft`。修复 `draft=true`（跳过 check）与 `draft=false, quality='draft'`（执行 check）同 quality 字符串时的键碰撞；省略该参数的旧调用回退 `spec.check` 语义。
- **缓存命中恢复质检报告**：缓存元数据保存 `lint`/`check` 摘要，命中时原样恢复到结果，不再出现命中即丢报告。
- 真实渲染回执（隔离目录）：kpi_bar_chart 1.2s 叠层，check ok、0 error、3 craft 警告、41 layout 采样/33 转场采样、8 pass 全 ok，`strict_decode=passed`、`pix_fmt=yuva444p12le`。
- 负例回执：注入运行时 JS 错误的离线 HTML，check 阶段拦截，报错 `HyperFrames check failed (1 errors): runtime/page_error: qc_gate_boom`。
- 缓存实测回执（隔离目录，快照模式）：首跑 miss 入库（22.7s）→ 二跑 hit（0.03s）且 check/lint 报告完整恢复；`draft=true` 跳过 check、`quality='draft'` 执行 check，两者缓存键不同。7 项断言全过。
- 独立测试 `tests/test_hyperframes_check.py`（6 项）：摘要计数/findings/转场采样、非字典回退、check 分支含 `--at-transitions` 且运行时错误阻断、缓存键区分跳过/生效 check、命中恢复 lint/check、check+variables 标注 `variables_applied=false`（mock，无浏览器）。

## 入口说明

- `check` 为 overlay spec 的布尔字段，由 `validate_overlay_spec` 校验，经 `render-overlay --spec` 或 build 计划 overlays 传入；本轮未新增顶层参数或 schema 字段。

## 边界

- check 为 opt-in 且 draft 跳过；craft 规则面向整片，短叠层会产生 `line_unread` 等警告（不阻断）。
- check 校验默认变量页面；带 `variables` 的渲染变体不在 check 覆盖内（上游无 `--variables` 支持），结果以 `variables_applied=false` 明示。
- 未接云渲染、GUI、网站捕捉与本地 AI；`inspect/diff/keyframes/measure/audio` 等待与引擎现有能力去重后评估。
- 实测为无头渲染与有限叠层样本；连续视听审美确认仍需使用者完成。

## 0.10.79 更新与单页动效质检适配（2026-12-28）

- **版本与基线**：升级至 HyperFrames `0.10.79`（Apache-2.0，Node `>=22.19.0`，[Release v0.10.79](https://github.com/heygen-com/hyperframes/releases/tag/v0.10.79)），GSAP 保持 `3.15.1`。
- **自动生效改进**：内嵌音频导出与 >2 GiB 长音频淡出修复、带括号 CSS 图片路径隔离、compile worker 退出防 `ffmpeg` 孤儿进程、Windows 显卡可用时 `snapshot`/`check` 浏览器复用提速，以及 US/World/Spain 地图块离线内嵌数据。
- **工作台单页作用域质检与防误判适配（`hyperframes_backend.py`）**：
  - 针对文件型 `spec.html` 在多页面工程或存在同名 `*.motion.json` sidecar 时的串用/歧义问题，在 `check=true`（非 `draft`）阶段按原入口文件名传入 `hyperframes check <staged-entry.html>`（检查结束后清理临时副入口文件，不改原工程、渲染仍走 `index.html`），同时保留单页单个任意命名 sidecar 的向后兼容；上游 `visibleDuring` 规则由 CLI 原生解析，不在引擎重复实现 schema。
  - `_overlay_cache_key` 对文件型 `html` 纳入 `html_entry_name`，避免同内容不同入口名命中错误缓存。
  - `_summarize_check` 透出 `browser_skipped`、`entry_file` 与 `ignored_motion_specs`，当 `browserSkipped=true` 时强制将 `ok` 置为 `false` 并阻断，防止浏览器审计跳过被误判为通过；不全局开启 `--strict` 以避免无害忽略提示误拦。
- **已知上游注意项**：`v0.10.79` 标注源音频静音空隙起剪时下一段声音可能提前（#11059），可见层无法捕获时由静默黑屏改为直接报错中止，`hyperframes add` 始终联网拉最新清单；工作台仍只接无头能力，不接 Studio/GUI/云端外发命令。
