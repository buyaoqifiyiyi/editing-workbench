# FFmpeg / FFprobe 剪辑能力盘点

版本沿用 [组件兼容性盘点](component-compatibility.md)。本机基线为 Gyan essentials 9.0.2，升级候选为 9.1。FFmpeg 官方提供源码，Windows 二进制由 Gyan 等构建方提供。许可随构建选项变化，纳入 GPL 组件的构建按 GPL 分发。工作台调用现有系统二进制或显式 `OPENEDIT_FFMPEG` / `OPENEDIT_FFPROBE` 指定的二进制。 [FFmpeg 下载](https://ffmpeg.org/download.html) · [FFmpeg 许可说明](https://ffmpeg.org/legal.html) · [Gyan 9.1 构建](https://github.com/GyanD/codexffmpeg/releases/tag/9.1)

| 能力家族 | 已接 / 未接 | 工作台入口 | 优先级与理由 | 证据与边界 | 官方来源 | 下一步 |
| --- | --- | --- | --- | --- | --- | --- |
| 成片连续黑场、冻结、静音 | 已接三个区间检测，真实 MCP 作业通过 | `media_qc.py`、公共操作 `media-qc` | **P0**。交付前需要时间码，短缺陷容易落在抽帧间隙，响度均值也会掩盖局部静音 | 原 `audit` 有抽帧近黑、剪口/运动与整体响度。`auto-cut` 已能用 `silencedetect` 生成粗剪保留段。新扫描给出主视频、主音频的起止位置，支持各流独立片尾和有意黑场、静帧、停顿的人工复核 | [黑场、冻结、静音滤镜](https://ffmpeg.org/ffmpeg-filters.html) | 可直接用下方参数执行。需要与 `audit` 汇总时可复用 `scan_media` |
| 容器与流探测、严格解码 | 已接 JSON 探测和全解码 | `inspect`、`export`、`audit`、`resume-export` | **P0 保持**。出流和解码完整性是交付底线 | `ffprobe` 提供流属性，`-xerror` 让解码错误中止。历史 9.1 H.264 与 ProRes alpha 回执见组件兼容性 | [FFprobe JSON](https://ffmpeg.org/ffprobe.html#json) · [FFmpeg CLI 选项](https://ffmpeg.org/ffmpeg.html) | 沿用现有严格解码。在它之外运行有内容语义的区间检查 |
| 镜头检测、抽帧与构图 | 已接剪口、定时抽帧、联系表。自动黑边裁切未接 | `reference`、`shot-search`、`inspect`、`audit --contact-sheet` / `--visual-qc` | **P2**。参考分析已经具备帧和剪口定位 | 已有 FFmpeg 场景检测与可选 PySceneDetect，还有抽样亮度/OKLab 指标。`cropdetect` 的有效画面推断需区分黑边与有意遮幅 | [FFmpeg `select`、`scdet` 与 `cropdetect`](https://ffmpeg.org/ffmpeg-filters.html) | 等待跨镜头黑边样本，再评估是否加入只读建议 |
| 进料转码、时间基及色彩 | 已接 CFR H.264/AAC 和 ProRes 中间件。显式 HDR 到 SDR 参数及隔行检测/去隔行未接 | `normalize-media`、`validate` | **P1 候选**。手机和旧素材可能影响颜色、运动和时长 | 当前能规整 VFR、Hi10P 等输入。命令清单显示本机有 `idet`、`bwdif`、`zscale`、`tonemap`。不同 HDR 色域和场序需要真实源与目标读数 | [色彩、时间基和去隔行滤镜](https://ffmpeg.org/ffmpeg-filters.html) | 先用手机 HDR 和隔行样本定验收条件，再考虑显式转换 |
| Alpha 合成中间件 | 已接 ProRes 4444 及 alpha 检查 | `render-overlay`、`build`、`audit` | **P0 保持**。失去 alpha 会破坏整条叠层链 | 沿用 ProRes 4444 `yuva444p12le`、FFprobe 与严格解码。9.1 便携版往返记录在组件兼容性盘点 | [FFmpeg 编解码器](https://ffmpeg.org/ffmpeg-codecs.html) | 新渲染候选继续按同一交付契约验收 |
| 音频预处理、母带 | 已接 16 kHz PCM、两遍 `loudnorm`、真峰、PCM 削波、压低旁轨、卷积混响。相位/逐声道异常未接 | `transcribe`、`auto-cut`、`audio-master`、`audit` | **P1 候选**。双声道交付可能有单边掉声或相位抵消 | 新 `media-qc` 复用 `silencedetect` 联合声道行为，单边静音时整体可能仍有声。响度与真峰沿用现有母带判据 | [FFmpeg 音频滤镜](https://ffmpeg.org/ffmpeg-filters.html#Audio-Filters) | 有声道交付规范时，用左/右掉声与反相样本评估逐声道模式 |
| 运动修复与速度 | 已接两遍 `vid.stab` 防抖、RIFE 补帧及计划内变速曲线 | `stabilize`、`interpolate`、`build` 的 `speed_curve` | **P2**。主路径已有专门实现，低纹理、旋转和画幅裁切需人工回看 | 本机命令列出 `vidstabdetect` / `vidstabtransform`。`stabilize` 有构建能力检查。RIFE 负责补帧推理，FFmpeg 负责媒体链路 | [FFmpeg 防抖和插帧滤镜](https://ffmpeg.org/ffmpeg-filters.html) | 保留现有入口和构建检查，有特定镜头问题再补样本 |
| 编码和封装交付 | 已接 H.264、分段续导、AV1 候选编码、拼接及完整解码 | `export`、`resume-export` | **P0 保持**。直接关系到成片可读和重试一致性 | `resume-export` 复核编码、像素格式、帧数和音轨，并执行严格全解码。编码可用性取决于实际 FFmpeg 构建 | [编码器](https://ffmpeg.org/ffmpeg-codecs.html) · [封装器](https://ffmpeg.org/ffmpeg-formats.html) | 增加交付编码前先确定目标平台和验收素材 |
| 有参考成片对比与图像缺陷统计 | 已有 Craft 组合回归的解码摘要和预览差异。通用 PSNR/SSIM/VMAF、模糊与块效应阈值未接 | `upstream-check --verify-pair`、`audit --visual-qc` | **P2**。对齐参考、正确颜色转换和交付阈值影响解读 | 本机命令列出 `libvmaf`、`ssim`、`psnr`、`blurdetect` 与 `blockdetect`，本轮对这些候选仅确认可用项。VMAF 依赖 libvmaf 和对齐参考 | [FFmpeg 质量比较与图像分析滤镜](https://ffmpeg.org/ffmpeg-filters.html) | 在明确有同源参考的交付任务上先验证对齐、缩放和阈值，再决定入口 |

## `media-qc` 集成约定

脚本位于 [`runtime/scripts/media_qc.py`](../src/openedit_engine/runtime/scripts/media_qc.py)，可用 Python 从源码直接验收。扫描主视频与主音频，有默认标记时优先，否则取同类首流。封面、附带图片和缩略图不会占用主视频。它保留两条流在同一媒体时间线上的偏移，并用各自的解码末端收尾。输出只有 JSON，源文件保持只读。 [FFmpeg 流选择与进度输出](https://ffmpeg.org/ffmpeg.html)

| 参数键 | CLI 参数 | 类型 | 默认与约束 |
| --- | --- | --- | --- |
| `input` | `--input` | string | 必填，已有本地媒体文件 |
| `min_black` | `--min-black` | number | 0.5 秒，大于或等于 0.000001 |
| `min_freeze` | `--min-freeze` | number | 2.0 秒，大于或等于 0.000001 |
| `min_silence` | `--min-silence` | number | 0.75 秒，大于或等于 0.000001 |
| `silence_db` | `--silence-db` | number | −50 dBFS，范围 [−120, 0] |

运行 `openedit media-qc --input final.mp4` 或通过 MCP 的 `start_job` 提交 `media-qc` 作业。Python 调用为 `media_qc.scan_media(input_path, ...)`。

报告含 `status`、`operation`、`input`、`thresholds` 和 `checks`。`checks.black`、`checks.freeze`、`checks.silence` 分别给出 `status`、`stream_index`、`stream_end_s` 及 `intervals`。区间带 `start_s`、`end_s`、`duration_s` 与 `end_at_eof`，秒数依据媒体时间戳。相应流缺失时标 `not_applicable`，时间和索引为 `null`。`passed` 与 `attention` 均为退出码 0，处理失败返回 `failed` 与非零退出码。

黑场采用像素亮度阈值 0.10 和黑像素比例 0.98，冻结噪声阈值为 −60 dB。黑、冻、静音可在同一时间重叠。尾部冻结至少需要在后续一帧达到检测时长。静音检测只覆盖已解码的音频样本，音轨开始前或结束后的空白按流时间范围处理。成片有意留黑、定格与停顿也可能命中，报告供复核时间码使用。 [FFmpeg 滤镜定义](https://ffmpeg.org/ffmpeg-filters.html)

## 隔离实测

系统 Gyan essentials 9.0.2 与隔离的 Gyan essentials 9.1 结果一致。9.1 便携包摘要与构建方发布页一致。两套二进制均通过 `test_media_qc.py` 的独立测试，覆盖 VFR、音视频不同长度、默认音轨延迟、无音轨及无效输入。三份媒体都用 `-v error -xerror` 完整解码视频与音频。 [Gyan 9.1 资产及摘要](https://github.com/GyanD/codexffmpeg/releases/expanded_assets/9.1)

| 实测样本 | 回读结果（秒，冻结阈值 1 秒） |
| --- | --- |
| `known-defects.mkv`，编码的已知区间 | 黑场 1.000–1.640，片尾冻结 2.200–3.440，静音 1.000–2.120 和 3.000–4.200。视频与音频分别在 3.440 和 4.200 收尾 |
| `filmcraft-1080p.mp4`，既有 FilmCraft H.264/AAC 交付样本 | 黑场和冻结无命中。原音轨命中 0.000–1.000 和 1.480–3.008 两段静音 |
| `filmcraft-1080p-injected.mp4`，用既有成片制作的缺陷复查版 | 黑场 0.600–1.240，片尾冻结 2.120–3.440。新增静音与原末段静音相连，定位为 1.152–3.440，原片头静音也保留 |

样本、逐版测试日志、完整 JSON、流信息与 SHA-256 记录在 `OpenEdit-ComponentReview/ffmpeg/evidence.json` 及同目录。公共 MCP 实测回执见同一验收目录的 `mcp-media-qc.json`。
