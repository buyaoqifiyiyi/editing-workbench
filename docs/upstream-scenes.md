# PySceneDetect 上游能力盘点（0.7.3）

版本与许可沿用 [component-compatibility.md](component-compatibility.md) 已核实结论：scenedetect 0.7.3（2026-11-08 发布，BSD-3-Clause），bootstrap 以 `--no-deps --target` 安装到可选目录，避免 opencv-python 污染 headless 环境。本轮只接 Python API 的离线检测能力，不接上游 CLI 与 GUI。能力描述取自本机 0.7.3 源码/docstring 与官方文档。

## 能力家族

| 能力家族 | 上游能力/变化 | 已接/未接 | 工作台入口 | 排序理由 | 证据 / 明确边界 | 官方来源 | 下一步 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 内容感知切点 ContentDetector | HSV 内容差分，threshold 默认 27 | 已接（既有） | `media_prep.extract_reference(detector='pyscenedetect')`；`shot_search --detector pyscenedetect/auto` | 高：硬切素材主力检测器 | 真实 38s 动漫成片 24 场景/23 切点；合成双场景样本切点落在 1.5s | [detectors](https://www.scenedetect.com/docs/latest/api/detectors.html) | 保持 |
| 运动自适应 AdaptiveDetector | 两遍检测：内容差分 + 滚动均值（window_width=2），抑制相机运动/快速平移误检；adaptive_threshold 默认 3.0 | **已接·本轮新增** | `reference --detector adaptive --adaptive-threshold`；`shot-search --detector adaptive --adaptive-threshold` | **高**：运镜多的素材 ContentDetector 易漏切/误切，Adaptive 是官方推荐的运动场景方案 | 真实成片 Adaptive 28 场景/27 切点，比 Content 多 4 个运镜段切点；合成样本切点正确、报告标注 `detector='adaptive'` 与参数。边界：多出的切点未经人工裁定，两种检测器都只看窗口内画面，不检查音频/特效 | [v0.7.3](https://github.com/Breakthrough/PySceneDetect/releases/tag/v0.7.3) · [AdaptiveDetector](https://www.scenedetect.com/docs/latest/api/detectors.html#scenedetect.detectors.adaptive_detector.AdaptiveDetector) | 对运镜素材做人工裁定后决定默认策略 |
| 淡入淡出 ThresholdDetector | 黑场/纯色阈值检测 fade | 未接 | — | 中：淡入淡出素材才有增量 | 本机 0.7.3 含该检测器；当前素材以硬切为主 | [detectors](https://www.scenedetect.com/docs/latest/api/detectors.html) | 转场密集的素材再评估 |
| 直方图 HistogramDetector | 直方图差分，实验性 | 未接 | — | 低：与 Content 重叠 | 上游标注 experimental | [detectors](https://www.scenedetect.com/docs/latest/api/detectors.html) | 不接 |
| 感知哈希 HashDetector | 感知哈希差分，实验性 | 未接 | — | 低：与 Content 重叠 | 上游标注 experimental | [detectors](https://www.scenedetect.com/docs/latest/api/detectors.html) | 不接 |
| 解码后端 OpenCV / PyAV / MoviePy | 0.7.3 修复 PyAV 缺 PTS 计时与部分 VFR 末场景识别 | OpenCV 已接；PyAV/MoviePy 未接 | `open_video` 默认走现有 cv2 | 中：PyAV 对 VFR 计时更稳，但需额外依赖与实机复验 | 本轮全部实测走 OpenCV 后端；0.7.3 计时修复对 PyAV 后端的收益未验证 | [v0.7.3](https://github.com/Breakthrough/PySceneDetect/releases/tag/v0.7.3) | VFR 素材出现计时问题时评估 PyAV 后端 |
| 场景帧导出 save-images | 按场景/间隔导出帧 | 未接 | — | 低：与既有抽帧重复 | `media_prep` 已用 ffmpeg 在场景起点附近抽参考帧 | [cli](https://www.scenedetect.com/docs/latest/cli.html) | 不重复接入 |
| 视频流生命周期 | VideoStream seek/close、上下文管理 | 部分已接 | 两条检测路径均在 finally 释放底层 capture | 高：防句柄泄漏 | 既有实现保持；未改用上游 context manager 写法 | [api](https://www.scenedetect.com/docs/latest/api.html) | 保持 |
| EDL / OTIO / stats 导出 | 场景列表导出剪辑交换格式 | 未接 | — | 低：引擎已有自己的交换格式 | 本机 0.7.3 含导出模块 | [api](https://www.scenedetect.com/docs/latest/api.html) | 有外部交换需求再评估 |
| 上游 CLI detect-adaptive/content 等 | 命令行检测 | 未接 | — | 不接：工作台统一走 Python API 与单一命令面 | 本机 CLI 可用但入口重复 | [cli](https://www.scenedetect.com/docs/latest/cli.html) | 不接 |

## 本轮实现与实测

- `media_prep.extract_reference` 新增 `detector='adaptive'` 与 `adaptive_threshold`（默认 3.0，范围 0.1–255）；报告标注 `detector='adaptive'`、`detector_params.adaptive_threshold`。参数互斥校验：adaptive 拒绝 content_threshold/threshold，pyscenedetect 拒绝 adaptive_threshold，ffmpeg 拒绝三者。
- `shot_search._detect_shots` 与 CLI 新增 `--detector adaptive`、`--adaptive-threshold`（默认 3.0）；缓存键仅在 adaptive 时追加阈值后缀，避免不同阈值共用索引。时间码读取改用 `.seconds`（0.7.3 弃用 `get_seconds()`）。
- **显式检测器失败不再静默降级**：`--detector adaptive/pyscenedetect` 缺依赖或运行失败时直接抛出；`auto` 保留旧的静默回退（整段 + stride 切分）。修复了此前显式 adaptive 失败仍按 stride 出结果、报告却标 adaptive 的问题。
- 可选目录加载器优先 `pyscenedetect-0.7.3`，glob 回退兼容已有 0.7.2；`OPENEDIT_PYSCENEDETECT_DIR` 可显式指定。bootstrap 已钉 `scenedetect==0.7.3`。
- 真实素材回执（隔离目录，1920x1440 60fps 38.1s 动漫成片，只读）：Content 24 场景/23 切点，Adaptive 28/27；shot_search content 24 段、adaptive 28 段、auto 38 段。Adaptive 在运镜段多识别 4 个切点（如 23.0s、26.9s、28.0s、29.8s），两种结果均如实记录，未做人工裁定。
- 独立测试 `tests/test_scene_adaptive.py`（8 项）：合成双场景 adaptive/content 提取与标注、跨检测器参数拒绝、搜镜边界、显式 adaptive 缺依赖/运行失败抛出、显式 pyscenedetect 失败抛出、auto 保留回退（后四项 mock，无真实解码失败注入）。

## 入口与版本状态

- `reference` 与 `shot-search` 的 CLI 及 api.py schema 均已暴露 `--detector adaptive` 与 `--adaptive-threshold`（shot-search 默认 3.0）。
- bootstrap 钉 `scenedetect==0.7.3`；component-compatibility.md 依赖表中的 0.7.2 为发行前基线历史值，加载器对两版目录均兼容。

## 边界

- Adaptive 与 Content 的切点差异未经人工裁定；检测器只看窗口内画面，窗口边缘可能截断首尾镜头，音频与特效不检查。
- PyAV/MoviePy 后端、Threshold/Histogram/Hash 检测器、EDL/OTIO 导出均未实测。
- 显式 adaptive/pyscenedetect 现在失败即报错，调用方需处理异常；auto 行为不变。
- 实测为有限素材样本；连续视听审美确认仍需使用者完成。
