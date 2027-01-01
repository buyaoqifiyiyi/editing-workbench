# 开源剪辑引擎能力说明

OpenEdit Engine 采用纯开源工具链（ArtCraft **FilmCraft** + ArtCraft **EffectCraft** + **FFmpeg / FFprobe** + 离线 Python 音视频/跟踪组件），全面移除商业剪辑宿主曾存在的分辨率锁（640×360/720p）、时长上限（2s/4s）、固定离散参数白名单、密文草稿和跨版本逐项重新准入门槛。

> 证据口径：技术能力与实机测试结果只证明 CLI/MCP 构筑、回读、静帧渲染及导出全解码通过；完整成片的连续视听连贯性、艺术审美与 GUI 打开精修效果，仍由使用者最终观片确认。

<a id="filmcraft-editing"></a>
## 主剪辑与多轨时间轴

- **开源后端**：ArtCraft **FilmCraft**（Rust 内核，MIT/Apache-2.0，明文 `.fcproj` JSON 工程）。
- **已验证能力**：
  - 任意安全分辨率与帧率：支持宽度 `64..7680`、高度 `64..4320`、帧率 `1..120fps`、时长最高 `86400s`（24 小时），无商业宿主人工分辨率或时长上限。
  - 完整多轨 V/A 时间轴编排：支持 `layer_order` 自定义视频轨、叠加轨、文字轨及独立音轨顺序，自动按轨号顺序与 `0.000001s`（1 微秒）精度排布；同轨重叠及跨媒体类型同名轨道在 `validate` 阶段直接拒绝。
  - 转场、变速倒放、AE 曲线运镜与音频混音：`transition`（如 `Cross Dissolve`、擦除等，支持时长与入出边缘 `in`/`out`）、`clips[].camera_motion`（高密度贝塞尔/弹簧入出速率曲线 + 跨切点动势接力 + 自动防黑边预放大 + 永不死停微漂移）、片段速度 `0.05..32.0` 与 `reverse`；音频支持 `fade_in` / `fade_out`（FilmCraft `constant_power`）、`loudness`（`essentialSound.setType` + `essentialSound.autoMatch` 目标 LUFS 自动响度匹配）与 `beat_marks`（程序时间轴节拍标记）。
  - 行业标准工程互操作：支持同步导出 **OTIO** (`.otio`) 与 **FCPXML** (`.fcpxml`)，并经 FilmCraft MCP `file.exportOtio` / `file.exportFcpxml` 写出。
  - 无头成片导出与严格全解码：支持 H.264、HEVC、ProRes、WAV、AAC，支持关闭硬件编码（CRF 软件编码）或 `auto`（含本机 NVENC GPU 加速），每次导出均经 `ffprobe` 流存在检查与 `ffmpeg -v error -xerror -f null -` 全流无错解码验证。
- **使用边界**：手机 VFR 可变帧率或异形封装进入纯 Rust 解码器前应先执行 `normalize-media`；用户可使用 FilmCraft GUI 直接打开生成的明文 `.fcproj` 进行主观微调与最终视听确认。

<a id="effectcraft-overlays"></a>
## 动效合成与透明叠层（ProRes 4444）

- **开源后端**：ArtCraft **EffectCraft**（Rust 内核，MIT/Apache-2.0，明文 `.ecproj` JSON 工程）。
- **已验证能力**：
  - 覆盖 308 种内置特效、9 种图层样式、形状层/纯色层/文字层（含 `highlights` 区间高亮与 `text_preset` 动画器预设）/外部素材层（支持 `time`/`in`/`out`/`duration` 与 `time_remap`/`timeRemap` 连续变速曲线）/真实 **3D 相机层（`type="camera"` -> `layer.newCamera` + `three_d` Z 轴景深视差 + `motion_blur` 合成运动模糊）**、67 种内置入退场与行为预设、表达式、蒙版、灯光及 AE 风格 JSX 脚本（`effectcraft-exec` 与 `overlays[]` 声明式规范）。
  - **声明式可复用配方库（`overlays[].recipe`）**：可通过 `openedit capabilities --query recipe` 或 `describe_operations` 动态查询实时清单；当前内置 **44 个** 分辨率自适应配方（含经典图文/包装/分屏/花字、口播双级与复合图层、当代无框排版、8 个素材驱动 Hero 配方 `whip_transition`、`velocity_cut`、`impact_punch`、`parallax_3d_scene`、`hero_ring_cutout`、`portal_mirror_composite`、`ghost_clone_echo`、`match_cut_mask_wipe`，以及 **12 套 AE 机制衍生特效配方**：7 套原生等价 + 5 套商业插件开源近似），支持通过少量业务参数一键展开为标准 EffectCraft 多层工程，详见 [纯开源手法映射与配方库](recipes.md) 与 [EC 视效技法目录](ec-ae-vfx-catalog.md)。
  - **透明通道中间件锁定与内容寻址缓存**：在 1080p 实机验证中，CLI 默认 WebM VP9 导出会丢失 Alpha 通道；**`ProRes 4444 RGBA (.mov, yuva444p12le)`** 已实测保留完整可用 Alpha，并与 RGBA PNG 首尾协同。`render-overlay` 与 `build` 中的 `overlays` 均固定渲染 ProRes 4444 `.mov` 并自动挂载到 FilmCraft 上层视频轨合成；声明式/配方叠层默认按图层内容、画布、素材 SHA-256 与 CLI 指纹缓存在 `%LOCALAPPDATA%\OpenEditEngine\overlay-cache`（支持 `--no-cache` / `--no-overlay-cache` 绕过）。

<a id="hyperframes-data-motion"></a>
## 数据动画与 UI 透明叠层（HyperFrames）

- **开源后端**：**HyperFrames**（Apache-2.0，无头 Node.js + Chromium 渲染内核；通过 `overlays[].backend: "hyperframes"` 或 `render-overlay --spec` 启用，不替代主时间轴与 EffectCraft）。
- **已验证能力**：
  - **16 套内置数据、UI 连续画布与技术流 MG 动画配方（全面支持活视频容器）**：商业数据 5 套（`kpi_bar_chart`、`kpi_counter_banner`、`comparison_table`、`milestone_progress`、`candlestick_chart` K 线蜡烛图）、UI 丝滑切换 4 套（`ui_flow_stage` 单画布共享元素 FLIP 展开 + RK4 弹簧物理 + 虚拟相机、`kinetic_ui_title` 错峰三联动标题、`magic_bento_beam` Magic UI 风格 Bento 节点光束流转卡、`chat_dialogue_stage` 气泡对话级联聚焦）与技术流平面 MG 7 套（`viewfinder_hud` 取景器 HUD、`polaroid_grid` 拍立得+避让手绘红圈、`filmstrip_reel` 35mm 胶片卷轴、`text_matte_dissolve` 字体遮罩星尘消散、`spotlight_reveal` 摆动聚光灯揭示、`editorial_collage_card` 半调杂志风定格拼贴卡、`spatial_lyrics_3d` 级联 3D 歌词星芒推进）；其中 `ui_flow_stage`、`polaroid_grid`、`filmstrip_reel`、`text_matte_dissolve`、`editorial_collage_card` 原生支持传入本地活视频 `video` / `fill_video` + `source_in`（构建期自动预裁并同步为静音 H.264 写入 `<video data-start>`，彻底告别 PPT 静图感），并保留 `image` 向后兼容与共享 `theme` 风格令牌（`editorial_scrapbook` / `neon_cyber` / `cinema_clean`）。详见 [商业发布片与动效映射](launch-choreography.md) 与 [半调纸拼贴 B-roll 工作流](collage-broll.md)。
  - **官方全量组件与模块库（`hyperframes-catalog`）**：支持直接检索并安装官方 **448+ Block / Component**（转场、叠层、动效字效、Mock UI/对话/代码、图表地图、WebGL/WebGPU Shader、3D 等）：`openedit hyperframes-catalog --query <词> [--tag <标签>] [--type block|component]` 检索，`openedit hyperframes-catalog --add <名称...> --dir <工程目录> [--vars ...]` 自动脚手架初始化并安装到项目目录，同时自动链接本地 `vendor/gsap.min.js` 与 `vendor/cjk.ttf`，随后即可把 `<工程目录>/index.html` 填进 `overlays[].html`（配合 `backend: "hyperframes"`）直接渲染进 FilmCraft。
  - **自定义 HTML 与完整子目录打包**：支持传入本地 `.html` 项目或内联 HTML/CSS/SVG/GSAP/Three.js 代码与 `--variables` 参数注入；staging 时自动打包 `compositions/`、`blocks/`、`components/`、`assets/`、`vendor/`、`fonts/`、`styles/`、`images/`、`scripts/`、`shaders/`、`lib/` 及同级静态/着色器/配置文件，并在未自带时自动补齐 `vendor/gsap.min.js` 与 `vendor/cjk.ttf`（且 `overlay-cache` 哈希覆盖上述全部子目录）。默认启用纯离线静态检查，自动拦截 `index.html` 与 `compositions/`/`blocks/`/`components/` 内的外部 `http(s)://` 资源（若已安装的 Catalog 模块需从 CDN 加载第三方库且允许联网，可显式设 `allow_network: true` 或改写为本地 `vendor/`）。
  - **严格 Alpha 锁定与质检**：与 EffectCraft 同构导出 **`ProRes 4444 RGBA (.mov, yuva444p12le)`** 直通 FilmCraft 叠加轨，默认先跑 `hyperframes lint --json`（可选 `check: true` 进行布局/WCAG 对比度/首帧空屏检查），并复用内容寻址 `overlay-cache` 与 `ffmpeg -v error -xerror` 严格解码验收。
- **使用边界**：需本机安装 Node.js (>=22.19) 与 `hyperframes` CLI（支持隔离装于 `%LOCALAPPDATA%\OpenEditTools\hyperframes` 或 `OPENEDIT_HYPERFRAMES_CLI`）及本地 Chromium/Chrome；渲染过程强制关闭遥测与自动更新，严禁调用交互预览 GUI。

<a id="filmcraft-grading"></a>
## 调色与 Lumetri

- 通过 `clips[].grading`（及 `composites[].grading`）接入 FilmCraft 原生 Lumetri 引擎，完整支持连续参数与二级控制：
  - 基础与创意调色：`exposure`、`contrast`、`saturation`（独立映射 Lumetri 基础饱和度）、`highlights`、`shadows`、`whites`、`blacks`、`temperature`、`tint`、`creative_sat`、`vibrance`、`sharpen` / `sharpness`、`faded_film`、`look_intensity`、`vignette`（`-5..5`） / `vignette_midpoint` / `vignette_roundness` / `vignette_feather`。
  - 全曲线与三色轮：亮度/RGB 曲线（`luma_curve`、`rgb_curves`）、5 组 HSL/Hue 曲线（`hue_vs_sat`、`hue_vs_hue`、`hue_vs_luma`、`luma_vs_sat`、`sat_vs_sat`）以及三区色轮（`wheels` / `primary_wheel` 的 `shadows` / `midtones` / `highlights` `[x, y]` 与 `*_l`）。
  - 二级 HSL、3D LUT 与局部遮罩：完整 `hsl` 二级抠像（或单色简写 `red_hsl` / `green_hsl` / `blue_hsl`）、前置 `input_lut` 与创意 `lut` / `look`（支持标准 33×33×33 `.cube` 电影风格 LUT，配合 `look_intensity` 控量），内置 `preset`（`tone_first_bw_audit` / `sunset_warm` / `depressed_yellow_green` / `high_key_dreamy` / `idol_stage_rosy`），以及基于 Lumetri 椭圆遮罩的 `local_circle`。

<a id="filmcraft-blend"></a>
## 混合模式与合成

- `clips[]` 与 `composites[]` 原生支持 26 种混合模式（`blend_mode` / `mix_mode`）、静态与关键帧不透明度 `alpha`（`0..1`）、`fit`（`contain`/`cover`/`fill`）倍率联动、`flip_horizontal` / `flip_vertical` 水平/垂直镜像翻转。
- 支持 `position`（画布像素）、`transform_x` / `transform_y`（中心原点归一化 `[-1, 1]` 映射）、`scale_x` / `scale_y`（非等比自动展开 `scale_width`）、`rotation`、`keyframes` 插值、`mask`（矩形/椭圆/多边形/贝塞尔静态与关键帧遮罩）、`chroma`（`ultra_key` / `color_key` 绿幕/蓝幕/指定色键抠像）与 `composites[]` 嵌套合成组（`timeline.select` + `clip.nest`）。

<a id="text-highlights"></a>
## 图形字幕、重点词高亮与烧录字幕

- **图形字幕（`kind="graphic"`）**：通过 `graphics.newText` 在指定视频轨生成可编辑富文本图形层，原生支持 CJK 字体（默认优先检索 `Noto Sans SC` / `Microsoft YaHei` / `SimHei`，亦可通过 `font` 或本地静态 TTF/OTF `font_path` 指定）、描边、阴影、背景条，以及时间轴关键帧（位置/缩放/旋转/不透明度）。
- **同句多色重点词高亮（`highlights`）**：在同一段文本内通过 `graphics.setCharStyle` 按非重叠半开字符区间 `0 <= start < end <= len(text)` 施加多种 `#RRGGBB` 着色，兼容英文与中文标点。
- **烧录字幕轨（`kind="subtitle"`）**：通过 `captions.newTrack` + `captions.setStyle` + `captions.add` 写入独立字幕轨（默认 `C1`），并在导出时受 `--no-burn-captions` / `export.burn_captions` 控制烧录或保留软字幕结构；商业字幕可通过 `openedit captions --strip-trailing-periods` 一键清掉句末「。」（且同步接入 `audit.caption_qc` 自动巡检整帧碰撞、残留句号与语速波动）。

<a id="media-prep"></a>
## 媒体探测与 VFR 标准化

- `inspect` 与 `reference` 基于 `ffprobe` / `ffmpeg`（已验证至 FFmpeg 9.0.2，使用现代 `-fps_mode vfr` 抽取参考帧与镜头切换候选）探测本地音视频与图片流参数、像素格式 Alpha 通道及 VFR 标志；对 `ProRes 4444`（`yuva444p12le`）带透明通道素材额外给出 **`alpha_overlay_warning`** 提示（提醒不可直接喂给 FFmpeg 8-bit `overlay` 滤镜，防直通亮度压暗）；`inspect` 支持 `--contact-sheet` 一键拼合批量缩略条带总览图，以及 `--analyze-framing` 复用 YuNet 人脸中心/头顶留白与**景别估计**（`shot_scale`: `ECU|CU|MCU|MS|WS`）、清晰度与构图美学综合分（`aesthetic_score`/`sharpness_score`）、三分法裁切推荐（`rule_of_thirds_crop`）、首尾冗余滞留修剪建议（`trim_suggestion`）、帧间硬切检测与底栏硬字幕扫雷；`reference` 同时支持显式 `--detector pyscenedetect`（基于已装 PySceneDetect 0.7.4 `ContentDetector` 提取 `scenes`/`cuts`）并在所有模式额外输出 **`editing_rhythm` 拉片节奏谱**（ASL 平均镜头时长、4 分段速率曲线、Oklab 主色三色板与景别序列）。
- `normalize-media` 将手机录制的可变帧率（VFR）或 10-bit Hi10P 编码转为恒定帧率（CFR）8-bit H.264/AAC 或 ProRes；传入文件夹时自动进入**批量模式**，跳过已合规的 8-bit CFR 素材，仅转换 VFR/Hi10P 异常文件并输出可直接用于 `migrate --map` 的 `path_map` 与 `prepare-report.json`（加 `--force` 强制重编全部文件）。
- **素材来源核查（`.provenance.json`）**：构建前优先于落盘目录强制检查同目录 sidecar `*.provenance.json`，核对 `license_verification == "agent_review_recorded"`、`review_note` 与实测 `sha256`，校验不通过立即中止生成，并在成果目录写出 `素材来源.md` 与 `素材来源.json`。

<a id="transcription"></a>
## 离线语音转写（Whisper / WhisperX）

- 通过 `transcribe` 调用本地 `faster-whisper` 进行离线 ASR 语音识别，输出带段级/词级时间戳的 JSON 或 SRT。
- **WhisperX 音素强制对齐与说话人区分**：可按需叠加 `--align`（调用隔离环境 `whisperx` 跑 wav2vec2 音素强制对齐，精确修匀逐词起止用于高同步 `词级字幕.srt` 与卡拉 OK）与 `--diarize`（结合 `HF_TOKEN` 环境变量区分多人访谈 `SPEAKER_00` 并写出 `speakers.json`；pyannote 权重受 CC-BY-4.0 与 Hugging Face 条款约束）。
- **边界**：包内不内置大模型权重，调用方需通过 `--model` 传入本机已下载的 Whisper 权重目录或标识，WhisperX 环境位于 `%LOCALAPPDATA%\OpenEditTools\venvs\whisperx`（或 `OPENEDIT_WHISPERX_PYTHON`）；缺本地权重时在 `checks` 中明确跳过，不冒充通过。

<a id="separation"></a>
## 离线人声与伴奏分离（Demucs）

- 通过 `separate` 调用本地 `onnxruntime` 运行 Demucs ONNX 权重，分离人声（vocals）与伴奏（accompaniment）；支持 `--strategy auto|surround-center|demucs`，在 5.1/7.1 环绕声源上免模型直接无损提取中置对白声道与伴奏床。
- **边界**：需调用方自备并通过 `--model`、`OPENEDIT_DEMUCS_MODEL` 或默认 `%LOCALAPPDATA%\OpenEditTools\models\demucs\` 自动发现传入 Demucs ONNX 权重（`doctor` 会在 `local_models` 中报告已发现的本地模型）。

<a id="auto-cut"></a>
## 离线气口 / 静音粗剪（auto-cut）

- 通过 `auto-cut` 自动移除停顿与静音，按 `silero_vad.onnx`（512 采样点 + 64 上下文 Silero VAD v5 推理）或内置 **FFmpeg `silencedetect` 回退**识别语音段，生成带安全首尾 padding、可选无咔嗒声 `voice` 音频淡入淡出的已校验 `edit-plan.json` 与 `cuts.json`。
- **边界**：纯静音输入不会写出空片段无效计划（返回 `kept_count=0, plan_path=null`）；若需自然呼吸停顿节奏，应结合 `cuts.json` 边界时间戳审阅微调 `--threshold` / `--min-silence`。

<a id="ai-matting"></a>
## 非绿幕离线 AI 抠像（matting -> ProRes 4444）

- 通过 `matting` 支持 **MatAnyone 2**（`matanyone2.pth` 跨帧记忆视频抠像，经隔离 PyTorch CUDA 环境调用；支持 `--mask` 首帧蒙版或本地 BiRefNet 自动起模、`--max-size`、`--warmup` 与 `--decontaminate` 边缘去底色溢色；注意采用 **NTU S-Lab License 1.0 默认仅限非商用**）、**RVM**（`rvm_*.onnx` 时域循环状态，GPL-3.0）、**BiRefNet**（`birefnet*.onnx`，MIT）与 **RMBG**（`rmbg*.onnx`，仅非商业用途）生成带直通道 Alpha 的 `ProRes 4444 RGBA (.mov, yuva444p12le)` 与 `preview_rgba.png` / `preview_alpha.png`；新增动漫精修开关 `--target-fps`（如 `30`fps 智能抽帧提速）、`--defringe`（边缘去白边）、`--clean-color-holes`（如 `blue_sky` 清理发缝/丝带闭合蓝天残留洞）与 `--bottom-feather`（半身像底部渐隐羽化）。
- **边界**：ONNX 模式 CPU 默认可控边界（`--max-frames` 默认 600）；报告新增逐帧 `min_fg_ratio`、`top_band_min_fg_ratio`、`max_frame_fg_drop` 与 `dropout_warning` 指标辅助排查削顶或帧间突变（仍不替代实景合入后的发丝/边缘人工检视）；支持 `--gpu` / `--device cuda|auto` 启用 CUDA 加速。

<a id="auto-reframe"></a>
## 竖屏智能重构图（auto-reframe：16:9 ↔ 9:16）

- 通过 `auto-reframe` 先用 PySceneDetect / FFmpeg 切出硬切镜头边界（保证摇镜关键帧不跨切点滑动），再按帧提取 **OpenCV YuNet 人脸检测**（MIT，自动发现 `%LOCALAPPDATA%\OpenEditTools\models\face\`）与梯度/运动显著性fallback，做镜头内曲线平滑与死区抑制。
- 自动换算 FilmCraft `fit="cover"` 下的防黑边约束坐标，写出可直接在 FilmCraft GUI 手动精修的 `edit-plan.json` 与 `reframe.json`。

<a id="rough-cut"></a>
## 一键粗剪联动流水线（rough-cut）与快速草稿模式

- `rough-cut` 将 `auto-cut`（Silero VAD / FFmpeg 去静音气口）→ `transcribe`（Whisper 词级时间戳，支持 `--gpu` CUDA 加速）→ 片段严格限域字幕 / `--karaoke-mode` 逐词高亮映射串联为一条指令，直接产出校验通过的粗剪 `edit-plan.json`。
- `build --draft`、`export --draft` 与 `render-overlay --draft` 打通 FilmCraft `--scale 0.5`、`--gpu-rendering` 与 EffectCraft `--resolution half --quality draft`（草稿与正式版叠层缓存哈希严格隔离），显著加速前期粗剪审片。

<a id="audio-master"></a>
## 音频响度母带、卷积混响与侧链闪避（audio-master）

- `audio-master` 基于 FFmpeg 双遍线性 EBU R128 `loudnorm` 与 PCM16 统计，内置 `streaming`（`-14 LUFS / -1.0 dBTP`）、`streaming_aac`（`-14 LUFS / -1.8 dBTP`，为商业 MP4/AAC 重采样预留防过冲削波安全余量）、`podcast`（`-16 LUFS / -1.5 dBTP`）与 `broadcast`（`-23 LUFS / -1.0 dBTP`）预设，输出 `mastered.wav` 与 `loudness-report.json`（含前后积分响度、真峰值、削波采样数与 `--measure-only` 只测不写模式），并随 PCM 体检一并报告 **`stereo_width` 立体声宽、`-35 dBFS` 静音空拍占比 `quiet_ratio_pct` 与 `>3.5kHz` 瞬间脆响尖峰 `hf_transient_spikes`** 辅助排查干播单声道与错配拟音。
- **卷积空间混响、尾音骤停与侧链压低**：支持 `--reverb-ir`（内置程序脉冲 `room` / `hall` / `cathedral` / `tunnel` / `plate` 或本地脉冲响应 `.wav` via FFmpeg `afir`）与 `--reverb-wet`、`--tail-stop-at`（孤立尾音加长混响骤停，主段干声零浑浊）、`--drone-bridge`（前置铺垫音独奏+非对称淡入淡出衔接），以及 `--sidechain`（经 FFmpeg `sidechaincompress` 由人声/音效触发自动闪避压低背景音，可配 `--sidechain-threshold`/`--sidechain-ratio`/`--sidechain-attack`/`--sidechain-release`）。若自行接入 OpenAIR 等第三方高校声学脉冲文件，需单文件复核其商用授权（默认仅依赖 MIT/CC0/内置算法合成）。

<a id="music-structure"></a>
## 离线音乐结构、下行拍与副歌高潮分析（music-structure）

- 通过 `music-structure` 对音乐或视频音轨进行纯离线节拍与乐段结构切分：自动优先采用 **Beat This! ONNX**（CP-JKU `beat-this`，MIT 协议，CUDA/CPU ONNX 推理 `50.0fps` 精准节拍网格）、支持显式 `--backend allin1 --gpu` 调用隔离 CUDA 环境运行 **allin1**（`harmonix-all`，MIT 协议，识别 `start` / `verse` / `chorus` / `bridge` / `outro` 语义乐段、下行拍与副歌 Drop 点），或无模型时使用 `librosa` / 频谱通量 `spectral` 回退，输出 `structure.json`。

<a id="sfx-design"></a>
## 程序化立体声电影音效合成（sfx）

- 通过 `sfx`（纯 NumPy + SciPy DSP）按剪辑点/节拍偏移或直接传 `--from-structure <music-structure目录或structure.json>` 自动读取下行拍/Drop/乐段边界，直接离线生成 48kHz 立体声 PCM16 `sfx_bed.wav`，内置 `whoosh`（立体声左右声像扫频）、`riser`、`sub_drop`、`impact`、`katana_draw`、`laser_sweep`、`glitch_tick`、`bass_swell`、`drone`、`heartbeat`、`slowmo_whoosh` 11 类音效及 `reverse` 倒放、`envelope_keyframes` 包络与 `layer_recipe` 组合床（`tension_stack`/`action_impact_stack`/`ethereal_slowmo`）及平滑软限幅（确保零满幅削波）。
- 同步生成按微秒严格递增的 BGM 闪避包络 `bgm_duck_keyframes.json`，可直接写入主音轨 `audio[].keyframes` 与人声/音效形成呼吸压低配合。

<a id="sfx-search"></a>
## 本地音效库零样本语义搜索与 Freesound CC0（sfx-search / stock）

- 通过 `sfx-search` 对本机拟音/SFX 目录进行零样本自然语言搜索：内置 **LAION CLAP HTSAT ONNX**（Apache-2.0，CUDA/CPU）声学-文本跨模态嵌入检索（外部 `--index-cache` 支持按文件长度与 `mtime_ns` 增量缓存复用）与声学描述符（谱质心/平坦度/起音瞬态）离线回退，精准匹配 `whoosh` / 金属打击 / 环境雨声等素材。
- Online 素材工具 `stock` 同步接入 **Freesound APIv2（CC0-only 硬性过滤）**，在提供 `FREESOUND_API_KEY` 后显式按 CC0 公有领域协议搜素与落盘 `.provenance.json` 溯源伴生卡，绝不混入未授权音效。

<a id="motion-flow"></a>
## 神经/稠密光流分析与 OpenColorIO 2.6 AgX/ACES 3D `.cube` LUT（motion-analyze）

- 通过 `motion-analyze` 支持 **NeuFlow v2 ONNX**（Apache-2.0，CUDA/CPU 神经网络稠密光流）与 OpenCV Farneback 估算每个素材的入场/出场运动方向（`entry_vector` / `exit_vector`）、推拉散度（`zoom_divergence`：`push_in` / `pull_out`）、动作爆发峰值（`action_peaks`）与视觉重心轨迹（`centroid`），辅助确定动势接应转场与音效卡点。
- 基于 **OpenColorIO 2.6**（BSD-3-Clause）与 **Oklab/OpenDRT** 算法导出标准 Adobe 33×33×33 `.cube` LUT：内置 `agx_base`、`agx_punchy`、`aces_cinema`、`aces_filmic_warm`、`opendrt_filmic`（OpenDRT 高光肩部柔顺滚落）、电影风格 **`fuji_eterna_air`** / **`kodak_2383_d65`** / **`hk_wong_green_amber`** / **`minidv_2004_ccd`**（加 `--apply-still <img.png> --lut-strength` 可直接套色出预览静帧）、**`match_reference`**（`--match-reference <参考片或图像>`，以 Oklab MKL 协方差色彩迁移对齐目标影调并附带主色板 `target_palette_hex`）及 `steel_violet` / `cinema_warm` / `teal_orange`，独立生成 LUT 时无需传入 `--input` 视频，可直接喂给 FilmCraft `clips[].grading.lut`。

<a id="interpolate"></a>
## Vulkan RIFE 神经网络补帧与丝滑慢动作（interpolate）

- 通过 `interpolate` 调用独立便携二进制 **`rife-ncnn-vulkan`**（MIT 协议，本机 Vulkan GPU，内置 `rife-v4.6` / `rife-anime` 等模型）或内置 FFmpeg `minterpolate` 补帧升格（`--multiplier` / `--target-fps`）与高质慢动作（`--slow-factor` 如 `0.5` 二倍慢放，自动串联标准 `atempo` 音频同步）。
- 支持 `--deband` 挂载 FFmpeg 去色带滤镜消除 8-bit 动漫渐变断层，导出后自动经 `ffmpeg -v error -xerror` 全流严苛解码核验。

<a id="depth-parallax"></a>
## 时域视频深度估计、光学虚化与 2.5D 视差层（depth）

- 通过 `depth` 调用隔离 CUDA PyTorch 工作的 **Video Depth Anything Small**（Apache-2.0，跨帧时域一致深度图）或 **Depth Anything V2 Small ONNX**（Apache-2.0，图像与单帧高速 CUDA/CPU 推理，带轻量梯度回退），导出 `depth.mp4` / `depth.png` 与中帧预览 `preview_depth.png`。
- 支持可选 `--dof-blur` / `--dof-focus` 按深度掩膜生成焦点光学景深散景预览，及 `--parallax-layers` 自动分离前后景并编码带直通道 Alpha 的 **`ProRes 4444` (`yuva444p12le`)** 与 EffectCraft 3D 视差合成规范。

<a id="shot-search"></a>
## 离线双语自然语言以文搜镜（shot-search）

- 通过 `shot-search` 基于 **Google SigLIP 2 ONNX**（Apache-2.0，`CUDAExecutionProvider`/CPU）与 `PySceneDetect` / 等距抽帧，支持纯离线**中英文双语**自然语言搜寻长素材库中的特定镜头（如 `"bright red fire explosion flash"` 或 `"蓝色大海波浪"`），输出带时间码区间、得分排名与缩略图的 `shot-search-report.json`；加 `--with-motion` 时同步对 top-K 命中镜头计算 `motion-analyze` 入出场光流方向、推拉趋势与动作峰值；无权重时提供颜色直方图离线回退，并支持外部 `--index-cache` 增量索引复用。

<a id="shader-fx"></a>
## 无头 ModernGL GPU Shader 转场与 ISF 滤镜（shader-fx）

- 通过 `shader-fx` 在纯无头 **ModernGL OpenGL 3.3 Core**（`create_standalone_context`，绝不弹窗或启动 GUI 桌面）中实时编译与执行行业标准着色器：
  - `transition`：兼容 MIT **`GL-Transitions`** 协议，内置 **27 种**转场预设：经典 10 套（`directionalwarp`、`crosszoom`、`glitch_memories`、`swirl`、`radial`、`zoom_in_circles`、`wind`、`dreamy_zoom`、`burn`、`chromatic_split`）、AE/商业参考 13 套（`whip_pan`、`flash_white`、`pixelize`、`ripple`、`noise_dissolve`、`doorway`、`slice_shift`、`circle_iris`、**`venetian_blinds`** 百叶窗条状揭示、**`anamorphic_whip`** 宽银幕光学光斑+色散甩镜、**`diagonal_slice_shear`** 斜切镜面剪切、**`suction_shake`** 回吸震动、**`rotating_jaws`** 旋转黑边闪白）及影视抒情 4 套（**`luma_highlight`** 高光亮度蒙版溶入、**`luma_shadow`** 暗影柔和漫入、**`organic_diagonal_wipe`** 分形水雾扰动斜切、**`crystal_prism_dissolve`** 结晶微光颗粒渗透），并支持自定义 `--shader <custom.glsl>` 与 `--params` 参数覆盖。
  - `effect`：内置 **ISF**（Interactive Shader Format，MIT）JSON 头与 `prevImage` / `nextImage` / `bgImage` 采样器，提供 **39 套** 滤镜预设：`halation_bloom`、`light_leak`、`impact_shake`、`handheld_shake`、`twitch`、`datamosh`、`prism_chromatic`、`film_grain_vignette`、`glitch_scanline`、`radial_zoom_blur`、技术流 5 件套（`duotone_grade`、`color_pop`、`neon_strobe`、`dot_grid_backdrop`、`echo_chromatic_snap`）、电影光学扩散与胶片 4 件套（**`white_mist`** 白柔雾光散射、**`black_pro_mist`** 黑柔高光起晕、**`minidv_ccd`** 千禧 3CCD 垂向溢光/色度柔化、**`film_print_grade`** 三区印片调色）、**5 级 Mipmap Bloom `deep_glow`**、**时域快门角运动模糊 `shutter_motion_blur`**，以及透明立绘/抠像动势与光学融合两件套：**`layer_motion_blur`**（出入场预乘 Alpha 安全方向模糊）与 **`light_wrap`**（按 `--bg` 底层高亮漫射包裹边缘），以及高级光学氛围两件套：**`god_rays`**（屏幕空间丁达尔体积光束）与 **`glass_refraction`**（长虹玻璃柱面折射 + 磨砂 + 色散高光），以及从参考 AE 工程学来的两件套：**`halftone_print`**（按亮度出旋转印刷网点，`keepColor` 保留原色）与 **`mirror_tile`**（AE 动态拼贴+镜像边缘，缩小/甩镜/抖动不露黑边），以及扫光与镜头光斑两件套：**`light_sweep`**（CC Light Sweep 式单次定向光带扫过，`direction`/`width`/`sharpness` 控制角度与软硬边）与 **`lens_flare`**（Optical Flares 式点光源：核心光晕+水平变形宽荧幕拉丝+沿光轴穿过画面中心的多重鬼影光环），以及实拍抠像两件套：**`chroma_key`**（绿幕/蓝幕色键：YUV 色度距离抠像+自动去绿/蓝边 spill suppression，配合 `--alpha` 直接导出带透明通道的抠像结果）与 **`roughen_edges`**（AE Roughen Edges 式噪声位移毛边轮廓，手撕纸/做旧质感，`rate` > 0 时毛边随时间抖动），以及从参考 AE 工程学来的 **`mesh_warp`**（Puppet Pin / Mesh Warp 式局部网格变形：最多 3 个软边界定位点，每个可关键帧摆姿势，也可叠加持续摆动 `swayAmp`/`swayFreq` 做头发/衣角/耳朵的局部生命感，区别于 wiggle 的整层刚体抖动），以及持续画面扭曲两件套 **`turbulent_displace`** / **`polar_warp`**，以及博主实战提炼 5 件套：**`glass_swipe`**（折射放大玻璃条扫过）、**`outline_pop`**（发光描边冲击波）、**`optical_clarity`**（高光扩散+多尺度清晰度）、**`depth_parallax`**（深度图 2.5D 视差）、**`alpha_rim_glow`**（透明主体霓虹轮廓发光）；支持自定义 `.fs`；加 `--alpha` 直接输出保留透明通道的 **`ProRes 4444` (`yuva444p12le`)** `.mov`（完整支持从 `yuva444p12le` / RGBA 视频直读透明通道）供时间轴叠层使用。若需人物立绘真 Live2D 眨眼/发丝飘动/呼吸动画，请直接调用内置 [`mesh-avatar`](#mesh-avatar)，绝不用整图正弦扭曲替代。
  - **参考工程抖动两件套**（取自 4 个参考 AE 工程的 Twitch 23 处 / S_Shake 11 处关键帧，可用于片段级 `shader_fx`）：`handheld_shake`（持续手持感：多层平滑噪声驱动位移+轻微滚转，`amplitude` 默认 9px@1080p、`frequency` 2.2、`rotation` 0.35°，自动最小预放大防黑边；对应 S_Shake 低幅 0.2 的持续用法）、`twitch`（Twitch 式随机跳变：按 `rate` 步进随机触发 `chance`，每步叠加位移 `shift`、缩放 `zoomKick`、RGB 分离 `rgbSplit` 与曝光闪 `flash`）。两者都有 `start` + `decay`：`decay=0` 整段持续（对应 7.11 工程 22 个图层强度定在 100），`decay>0` 从 `start` 起二次衰减到 0（对应福利连 Twitch 80→0 用 0.42 秒、S_Shake 0.7→0 用 0.63 秒；卡点冲击推荐 `decay` 0.4–0.65）；`seed` 换随机序列。像素参数按 1080p 写，其它分辨率自动换算。
  - **持续画面扭曲两件套**（区别于转场类一次性 `swirl`/`directionalwarp`，这两者挂在画面上从头到尾持续生效，对应参考工程里湍流置换 6+ 处、极坐标 10 处的用法）：`turbulent_displace`（AE Turbulent Displace 式连续湍流置换：多octave噪声场随 `evolution` 时间演化整屏形变，`amount` 默认 18px@1080p、`scale` 控制噪声颗粒粗细、`complexity` 控制 octave 数，`seed` 换花纹）、`polar_warp`（AE Polar Coordinates 式极坐标映射：`interpolation` 0=原画、1=完全极坐标（鱼眼/小世界隧道效果，视觉极端，仅用于刻意的"小星球"镜头），默认 0.15 做轻微镜头感弧度弯曲，可配 `spin` 做持续旋转、`zoom`/`center` 调范围；两者默认强度都偏克制，大幅调高前先用试验台联系表核对不要把人物挤到无法辨认）。

<a id="ducking"></a>
## 自动音频闪避（Ducking）

- 通过 `ducking` 读取人声音频（`--vocals`）或语音时间戳 JSON（`--speech-json`），基于实时响度包络门限（`--duck-db`、`--attack`、`--release`、`--floor-margin-db` 等）自动生成 `audio[].keyframes`（要求 `t=0` 起步且源/本地时间严格递增），交由 FilmCraft 编译为 A 轨音频增益关键帧实现背景音乐自动压低。

<a id="offline-denoise"></a>
## 离线音频神经降噪（DeepFilterNet / FFT）

- 通过 `denoise-audio` 默认优先调用便携本机 **DeepFilterNet**（`deep-filter.exe`，MIT / Apache-2.0 神经语音降噪，带延迟补偿与可选 `--post-filter` / `--atten-lim-db`）清除空调底噪、风噪与稳态环境声而自然保留人声；支持 `--backend fft` 回退到 FFmpeg 频谱降噪，输出与原声精确等长对齐的 `dry.wav` + `denoised.wav`（48kHz 以外采样率自动安全重采样与严格样本钳位）。

<a id="beat-editing"></a>
## 离线节拍检测与按拍切镜

- 通过 `beats`（基于 `librosa`）或 `music-structure`（Beat This! ONNX / allin1 `structure.json`）提取节拍候选；通过 `beat-apply`（支持消费 `music-structure` 并加 `--use-downbeats` 仅对齐下行拍）按 `--every N` 生成对齐项目帧率的剪切计划或音频标记，并与 `music-edit compile` 的 80ms 吸附窗口协同工作。

<a id="offline-tracking"></a>
## 离线单目标跟踪

- 通过 `tracking`（基于 OpenCV CSRT 与 PyAV 真实 PTS 解码）追踪选定视频区间内单目标 ROI 轨迹；通过 `tracking-apply` 将轨迹映射为目标层的 `position_x` / `position_y` 关键帧。

<a id="mixed-media"></a>
## 混合媒介多轨追踪、虚实合成与多样性审计（mixed-media）

- 通过 `mixed-media --spec <spec.json> --out <新目录>`（OpenCV 前后向 Lucas-Kanade 与 RANSAC 平面单应，PyAV 真实微秒 PTS，不跨源切点）对点/线段/平面四角执行多轨标注与重锚跟踪，并显式区分实测帧与失跟/人工插值帧；配套提供 `build_ec_keyframes_from_track`（直转 **EffectCraft** `.ecproj` 原生位置/旋转关键帧）、前后景遮挡与接触阴影/局部受光合成原语，以及轨迹漂移、遮罩边缘抖动与相邻段落构图重复审计。详见 [混合媒介导演与虚实合成指南](mixed-media-direction.md)。

<a id="project-audit"></a>
## 端到端项目质检与联系表（audit）

- 通过 `audit --plan <edit-plan.json> --out <新目录> [--export <成片.mp4>] [--build-dir <build目录>] [--beats <music-structure|beats目录>] [--preset streaming|streaming_aac|podcast|broadcast] [--contact-sheet] [--visual-qc] [--motion-review] [--review-sheets] [--review-fps 12] [--inspect-frames] [--dense-step 0.0833] [--inspect-max 24] [--font-check <ttf/ttc>]` 对成品交付执行一键自动化审计：
  - 主视频轨重复源区间重叠检查（`source_overlaps`）；
  - **字幕与旁白工程巡检（`caption_qc`）**：自动核查图形字幕按项目帧率四舍五入后是否发生整帧起止碰撞（`frame_collisions`，命中直接触发 `attention` 与 `triage` `major` 级 `graphic_caption_frame_collision`）、残留句末「。」（`trailing_period_count` 提示）及旁白中段语速突变（`pace_outliers`）；
  - 成片及 `build-dir/overlays/*/*.mov` 的全流严格解码核验（`ffmpeg -v error -xerror`）；
  - 双轨响度、真峰值、0 削波采样体检，以及 **`stereo_width` 立体声宽、`-35 dBFS` 静音空拍占比与 `>3.5kHz` 瞬间脆响尖峰提示**（复用 `audio-master` PCM 与 EBU R128 指标）；
  - V1 切点与节拍/Drop 目标的时间偏差统计（中位数/最大值毫秒误差）；
  - **视觉卫生、AI 原生帧率夹帧扫雷与字体门禁（`visual_qc` / `ai_residue_qc` / `motion_qc` / `--motion-review` / `--review-sheets` / `--inspect-frames`）**：在提供 `--export` 时自动运行原生帧率 `ai_residue_qc`（复用 `media-qc --ai-residue` 检出 **1–2 帧 AI 残帧尖峰、`24→30fps` 复制残帧、内部 AI 切点混合过渡帧、半黑边缘坏帧与首尾起幅/尾帧冻屏安全入出点**），按异常时间点或 `--dense-step`（最小支持 `0.05s`，即 `0.0833s` = `12fps`）导出 **`inspect_frames/` 原分辨率 1:1 PNG 单帧**（上限 `360`），并输出 `REV-15` 四级 **`triage` 处置建议（`trim` / `post_fix` / `keep` / `regenerate`）**；在生成 `qc_contact_sheet.jpg` 或传入 `--visual-qc` 时顺带抽检高亮过曝占比（`>= 35%` 亮斑告警）、全黑死帧（`>= 95%` 黑帧告警）、相邻采样帧 Oklab 跳变（`max_adjacent_oklab_delta`），并用本地 TTF/TTC `cmap` 校验 `captions`/`overlays` 全字符覆盖率拦截 `[?]` 豆腐块；同时按默认 **`12fps`**（可用 `--review-fps` 在 `[1, 30]` 调节）计算 `motion_qc`（`dynamic_ratio` 活跃运动占比、连续 `>= 0.8s` 静态冻屏 `frozen_segments` 告警、V1 切点前后运动能量 `cut_continuity`）；加 `--review-sheets` 或 `--motion-review` 自动生成 **1s/12帧（每 1 秒 1 张 4×3）逐秒审片拼图 `review_sheets/sec_NNN.jpg`**，`--motion-review` 同时输出带时间码 HUD 的轻量 **`motion_review.mp4`**（360p/12fps）与 V1 切点前后 `±120ms` 四联爆裂条带 **`cut_strips.jpg`** 用于高速动态审片；
  - 优先覆盖 V1 切点的 `qc_contact_sheet.jpg` 拼图联系表。
- **边界**：`audit` 的 `status == "passed"` 仅证明技术数据与指标达标，`continuous_audiovisual_review` 始终标为 `"unverified"`，不替代人类连续看片审美确认。

<a id="mesh-avatar"></a>
## 真 2D 网格 Live2D 透明人物动画（mesh-avatar）

- 通过 `openedit mesh-avatar status`（或 `openedit doctor` 的 `mesh_avatar` 字段）自动探测本机配置的 **Mesh Avatar Studio**（MIT WebGL2 2D 网格立绘运行时与 Playwright 无头浏览器管线）。
- **核心原理与真实表现**：严格按插画分层补底与骨骼物理驱动——eye 区域按多边形拆出独立眼球层、反混合上下睫毛层并对眼眶补肤色底图实现清晰不涂抹的自然眨眼；头发按“发根锁死（`weight=0`）→ 发梢 4 节点高阻尼弹簧链”独立驱动飘动而不扭曲帽檐、脸部或衣领；头部绕颈椎支点做 `2.5D` 微转头与 `3.2–4.6s` 慢呼吸曲线。
- **双路径交付与 1080p 直出**：支持**单张正面透明立绘零外发短路径**（`new-project.py` → 网格精准标点 → `build-layers.py` 拆层视觉验收 → `pack-avatar` / `validate-avatar` → `openedit mesh-avatar render --width 1920 --height 1080 --fps 30 --codec prores_4444` 直出锁定 `ProRes 4444 RGBA .mov`，自动发现本机 Chrome/Edge 并通过严格解码核验）以及视频情境变体流程，详情见 [Mesh Avatar 流程与规范](mesh-avatar.md)。
- **适用边界**：面向正面或微侧半身透明立绘；**90° 纯侧脸或大遮挡转身镜**应保持刚体锐利剪影，改用 `layer_motion_blur` + `light_wrap --bg` 与缓慢单向漂移。

<a id="gflow-media"></a>
## Google Flow AI 补镜头与首尾帧桥接（gflow，可选）

- 通过 `openedit gflow`（MCP `start_job(operation="gflow", ...)`）按需调用本机已安装并登录的 **`gflow-cli`**，在实拍缺 B-roll 空镜、贴图或缺少相邻镜头过渡时生成图片（Nano Banana 2.1 / Pro / 2 Lite）与视频（Veo 3.1 Lite / Omni 1.2）。
- **核心联动能力**：
  - `gflow status / credits / models`：只读核查 CLI 探测、代理一致性、积分余额与即将停用模型提醒；
  - `gflow image` / `gflow video`：支持文生/图生/参考图生成、`--normalize` 自动转 30fps CFR H.264/AAC（直入 FilmCraft），以及落盘前 `ffprobe` 检验与 `.provenance.json` sidecar 登记（自动进入 `素材来源.md`）；
  - `gflow bridge`：从本机视频 `--from-video`（及可选 `--to-video`）无损抽取干净 PNG 首尾帧并自动推断横竖屏比例，不传 `--prompt` 时零扣费仅抽帧，传入 `--prompt` 时直接发起 `i2v` 过渡生成。
- **授权与风控边界**：仅在明确获用户授权且本机完成 `gflow auth login --browser chrome` 后调用；视频生成消耗用户账号 Flow 积分，详细参数与约束见 [Google Flow 联动指南](gflow.md)。

<a id="colab-sr"></a>
## Google Colab 云端 GPU 超分（colab-sr，可选）

- 通过 `openedit colab-sr`（MCP `start_job(operation="colab-sr", ...)`）按需调用本机已安装并授权的官方 **`google-colab-cli`**，在素材模糊、低清或由 AI 生成的片段分辨率不足时，卸载到用户 Google Colab GPU（T4 / L4 / A100）完成开源超分。
- **双引擎与剪辑联动机制**：
  - **Real-ESRGAN（经 MIT `spandrel` 加载官方权重）**：`realesrgan_x4` / `realesrgan_x2`（通用实拍/视频）与 `anime_6b` / `anime_video`（动漫线条），默认用 T4，速度快且最省算力点数；
  - **SeedVR2（Apache-2.0 扩散视频/图片重建）**：`seedvr2_3b`（默认 L4）/ `seedvr2_7b`（默认 A100），适合极糊老片或压缩严重的低清视频细节重建；
  - **防爆传与防漏费守卫**：视频先在本地按 `--start` / `--duration` 只裁无声短片段（默认上限 48 MiB）再上传，音频留在本地；超分完自动无损合回原音轨、通过 `ffmpeg -v error -xerror` 严格解码、可选 `--normalize` 转 30fps CFR，并在 `finally` 中强制执行 `colab stop` 自动释放实例，最后写入 `.provenance.json` 融入 `素材来源.md`。详见 [Google Colab 云端超分指南](colab-sr.md)。

<a id="colab-3d"></a>
## Google Colab 云端图生 3D 与棚拍 HDRI 渲染（colab-3d，可选）

- 通过 `openedit colab-3d`（`shape`/`render`/`exec`，MCP `start_job(operation="colab-3d", ...)`）调用本机已授权的 **`google-colab-cli`**，完成“单主体参考图 → 1:1 几何外壳（`Hunyuan3D-2mini` `.glb`）→ Blender 5.2.6 LTS Cycles/EEVEE + Poly Haven CC0 棚拍柔光 HDRI 光追渲染（`preview` / `turntable` / `blend` / `custom`，支持 `--backdrop transparent` 直出 ProRes 4444 `.mov`）以及云端按需运行 `EL4CTEO/blender-skills`（`exec`）”闭环。
- **内置一致性与防漏费守卫**：自动绕开 Colab Python 3.13 的 `hf-xet` 下载死锁并 `--no-deps` 锁死兼容依赖与重启内核；使用 `Is Camera Ray` 隔离开相机背板与 360° 棚拍 HDRI 反射、`max_span` 归一化与 `Smooth(0.50, 18)` 消阶梯；全部临时会话在 `finally` 中强制执行 `colab stop` 并写入 `.provenance.json`，视频自动严格解码与可选 `--normalize`。详见 [Google Colab 云端 3D 渲染指南](colab-3d.md)。

<a id="blender-3d"></a>
## 本机 Blender 5.2+ 3D 渲染与技能栈（blender，可选）

- 通过 `openedit blender`（`status`/`skills`/`read-skill`/`exec`/`render`/`render-glb`，MCP `start_job(operation="blender", ...)`）或在 `edit-plan.json` 的 `overlays[]` 声明 `backend: "blender"`，按需调用独立存放在 `%LOCALAPPDATA%\OpenEditTools\blender-skills` 的 **28 个 `EL4CTEO/blender-skills` 专业工作流**（零全局上下文占用）与本机 Blender 5.2+（EEVEE / Cycles），直接输出 **`ProRes 4444 RGBA`（`yuva444p12le`）** 透明叠层或 8-bit CFR MP4。
- **与 `colab-3d` 无缝协同**：云端生成 `.glb` 后可直接在本地跑 `render-glb` 棚拍布光/转盘/轨道渲染（复用 Poly Haven HDRI 或离线三点面光并自动写 `.provenance.json`）。详见 [本机 Blender 5.2+ 与 3D 技能指南](blender.md)。

<a id="character-modeling"></a>
## 3D 角色建模、发丝诊断与布线绑骨（modeling / modeling-workbench，可选）

- 通过工作台可选扩展 `modeling-workbench` 与 `openedit modeling`（`workflow`/`inspect`/`groom`/`loft`/`rig-check`/`verify`，MCP `start_job(operation="modeling", ...)`）执行纯本地 3D 角色流程：`executable` 覆盖二进制 GLB/VRM 入库自包含预检、分区原生发丝控制线/求值线诊断（`>65°` 急折、引导自洽、跨区链接与根尖/弧长保护）、环形截面纯四边面变形笼放样与拓扑体检、骨架规格与 4 槽千分稀疏权重离线重算、交付工程/回执与演示 MP4 严格解码核验，以及经官方 Blender Lab MCP 隔离调用 `modeling_blender.py::build_cage_rig` 生成独立可编辑带权笼架 `.blend`。
- **能力边界**：`approximation` 为保留原三角高模+分片四边笼传权与纯手动 FK 验绑演示；真人动捕重定向、全身 IK 锁地、重心自动转移、自动布料/长发物理、整模全四边面重拓扑与 VRM 导出均标为 `reference`（未跑通）。白模预演仍走 `whitebox`，2D 立绘动效仍走 `mesh-avatar`。详见 [3D 角色建模指南](character-modeling.md) 与 [A2 实跑案例](cases/character-modeling-a2.md)。

<a id="manim-animation"></a>
## Manim 数学、公式与算法动画（manim，可选）

- 通过 `openedit manim status / render`（MCP `start_job(operation="manim", ...)`）按需调用开源 **Manim Community**（MIT），将数学公式推导、坐标系函数演化、几何证明与算法图解脚本渲染为锁定 **`ProRes 4444 RGBA`（`yuva444p12le`）** 透明叠层（默认 `--transparent`）或 8-bit CFR MP4（`--no-transparent`），直接导入 FilmCraft 主轨/叠加轨。
- **安全与可选 LaTeX 边界**：执行前先用 `ast` 静态核对 `Scene` 类存在并检查是否使用 `Tex`/`MathTex`；纯 `Text`/`Axes`/`NumberPlane`/`Graph`/`Transform` 场景无需安装 LaTeX 即可运行，仅公式排版需要本机 PATH 上的 `latex` + `dvisvgm`。详见 [Manim 数学与算法动画指南](manim.md)。

<a id="sam2-segmentation"></a>
## SAM 2 任意物体视频分割与追踪（sam2，可选）

- 通过 `openedit sam2 status / segment`（MCP `start_job(operation="sam2", ...)`）按需调用 **Meta SAM 2**（Apache-2.0），只需传入 `--points "x,y:1"` 或 `--box X Y W H` 即可在遮挡/旋转下整段锁定任意产品、瓶身、局部道具，输出带直通道 Alpha 的 `ProRes 4444` `foreground.mov`、`mask.mp4`、`preview_overlay.png` 与兼容 `tracking-apply` 的质心轨迹 `tracking.json`。详见 [SAM 2 指南](sam2.md)。

<a id="music-gen"></a>
## ACE-Step 1.5 商用免版权配乐生成（music-gen，可选）

- 通过 `openedit music-gen status / presets / score / generate`（MCP `start_job(operation="music-gen", ...)`）调用 **ACE-Step 1.5**（MIT 商业合规训练）按 12 套商业与短剧/国风/情绪预设（或自定义提示词/歌词）及 `emotion_curve` 自动分幕规划，生成 `48kHz` 立体声 `music.wav` + MIT `.provenance.json`（支持本地隔离 CUDA venv 或 `--backend colab` 自动停机渲染）。详见 [ACE-Step 1.5 配乐指南](music-gen.md)。

<a id="prompt-craft"></a>
## 电影运镜与提示词编译质检（prompt-craft）

- 通过 `openedit prompt-craft list / route / compile / lint`（MCP `start_job(operation="prompt-craft", ...)`）直接调用结构化电影级运镜词典（22 项运镜 + 4 时相 + 12 景别 + 6 焦段 + 7 布光 + 5 胶片质感）、**4 大 AIGC 范式 × 10 大市面片型路由**（`route --genre <片型>`，解决美妆/产品片逐镜锁帧死板问题）与分模型提示词编译器（支持 `veo`/`seedance`/`kling`/`wan`/`runway`/`hailuo`/`happywan`/`vidu`/`luma`/`pixverse`/`omnihuman`/`sora`(历史兼容) 及 `flux`/`midjourney`/`gpt_image`/`seedream`/`nano3`/`qwen_image`），并自动按 `live_action`/`3d_animation`/`2d_anime` 做媒介防泄漏编译。
- 统一 `lint` 同时覆盖多轨冲突运镜、高危 AI 抽卡运镜后期兜底（`camera_motion` / `EffectCraft` / `shader-fx` / `blender`）、2D 实拍光学词泄漏、3D 写实词漂移、空泛词、实体比喻、Veo 对白字数预算、FLUX/Runway/Luma 负向词禁忌、同场 180° 越轴警告，以及**按 `workflow_mode`/`genre` 分流的商业片 `Stiff I2V overlock` 死板预警**。详见 [AIGC 全片型工作流](aigc-production-workflows.md)、[分镜与镜头语言](storyboard-blocking-camera.md) 与 [提示词编译手册](prompt-compilation-craft.md)。

<a id="whitebox-previs"></a>
## 3D 白模动作母版与白盒预演工作台（whitebox）

- 通过 `openedit whitebox`（MCP `start_job(operation="whitebox", ...)`）统一提供两套白模工作流：
  - **实拍转 3D 白模/红白模动作母版**：`analyze`（PySceneDetect/FFmpeg 拆镜、`ceil` 向上取整、`<1.5s` 短镜自动分流 `keyframe_i2v` 防吞镜）→ `mannequin-prompt`（`blank_joint` 无性别无五官默认档 / `single_clay` / `multi_redwhite` / Stage-2 换皮提示词）→ `assemble`（按原镜时长提速拼回、无损回贴原声与左右分屏对照）；
  - **从零 / 单图反解 `scene.json` 白盒预演**：`photo-grid`（10×10 刻度网格）→ `scaffold` → `probe`（纯数学 0 红灯体检）→ `render`（100% 离线 WebGL + HyperFrames 抽帧/MP4 + 幂等 `f0` 首帧修复）→ `prompt`（几何实测事实表与「继承/不继承」提示词）。详见 [3D 白模与白盒预演指南](whitebox-mannequin.md)。

## 其他扩展能力与验收边界

- **Mesh Avatar 透明形象**：完整流程、坐标规范与变体授权边界详见 [`mesh-avatar`](#mesh-avatar) 与 [Mesh Avatar 流程与规范](mesh-avatar.md)。
- **10-bit H.264 (Hi10P) 兼容守卫**：实测 FilmCraft 对 `h264` + `yuv420p10le` 等 10-bit H.264 编码会静默渲染为 `MEDIA UNREADABLE` 警告画面（12-bit ProRes 4444 与 8-bit `yuv420p` 不受影响）；`inspect`、`validate` 与 `build` 已内置自动识别与前置拦截，提示先执行 `normalize-media` 转为 8-bit `yuv420p` CFR。
- **多模态音乐驱动编排（`music-edit`）**：通过 `prepare` -> `analyze` / `review` -> `compile` 对接使用者自配的 OpenAI 兼容或 Gemini 原生视听模型（仅在显式 `analyze` / `review` 时产生请求与 API 用量；支持将 `beats` 或 `music-structure` 节拍直接编译为纯开源 `openedit`/`filmcraft` 计划）。详见 [原生视听与音乐编排](music-edit.md)。
- **剪辑编排与多机位工具集（`editorial-ops`）**：提供 `match-cut-align`（光流/边缘 IoU/色调无技巧转场选帧）、`multicam-sync`/`multicam-switch`（SMPTE 时码与 GCC-PHAT 互相关自动合板 + `afv`/`master_lock` 切镜）、`inject-pause`（段落/悬念/高潮停顿与音空注入）及 `plan-pace`（三短一长、渐慢升格、预告加速骤停、无效过程删减与按场组景别重排），并配合 `beat-apply --stride-pattern/--groove-mode tight_loose`、`audio-master --sfx-hinge-splice/--muffle-span/--delayed-bgm-start`、`ducking --pause-swell-db`、`captions --stress-audio` 与 `audit.editorial_qc` 形成闭环。
- **赛道风格引擎与分赛道质检（`style-profile` / `audit --profile`）**：提供 `list` / `show` / `scaffold` 复用 `anime_mix`、`lyrical_mv`、`vlog`、`explainer_vertical`、`explainer_horizontal`、`commercial`、`product_promo`、`corporate_promo`、`short_drama`、`documentary` 共 **10 套全行业赛道规范**；`audit --profile` 自动核查禁用配方、9:16 平台安全区（`short_drama`）、企业片 `>=85%` 硬切与零回弹（`corporate_promo`）、商业片节奏反差（`product_promo`）、冷开场进乐延迟、句号清理与高光爆闪豁免，输出 `editorial_qc.profile_qc`。
- **AE 曲线与表达式模板库（`motion_curves`）**：除 10 套贝塞尔推进/冲击曲线与节拍阶梯缩放外，内置 `hover_hold` 滞空曲线与 `get_ae_expression()`（`hover_float`/`wiggle_air`/`counter_floor`/`loop_pingpong`/`loop_cycle`/`counter_rotate`/`anti_scale_stroke`）。
- **三步滤镜组合预设链（`shader-fx chain`）**：直接一键执行 `duotone_grade -> light_sweep -> lens_flare` 串联（`warm_cinematic` / `neon_night` / `action_impact`），支持 `--alpha` 直出 ProRes 4444 与 `--params` 按步参数覆写。
- **验证分级声明**：`validate` 通过 ≠ `build` 通过 ≠ `export` 全解码通过 ≠ 人类主观视听认可；关键视觉效果应同时结合 `preview` PNG 帧、`audit` 联系表及使用者最终看片反馈。
