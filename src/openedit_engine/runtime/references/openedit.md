# FilmCraft 与 EffectCraft 开源工作流

OpenEdit Engine 将 **ArtCraft FilmCraft**（非线性主剪辑、调色、字幕与导出）与 **ArtCraft EffectCraft**（合成动效与透明叠加）直接整合在统一白名单 CLI（`openedit`）和本机 MCP 服务中，全程以明文工程（`.fcproj` / `.ecproj`）驱动，无需逆向商业草稿，也不启动任何图形界面弹窗。

## EffectCraft

- **定位**：MIT/Apache-2.0 纯 Rust 动效合成内核，提供 **308 种内置特效**、9 种图层样式、形状/纯色/文字/外部片段层、文字动画器、蒙版、表达式、3D 相机/灯光、时间重映射/运动模糊以及 AE 风格 JSX 脚本能力。
- **ProRes 透明通道动效锁定**：当需要把高级文字动画、发光粒子、装饰卡片或表达式合成层叠加到主时间轴时，统一使用 EffectCraft 编译为 **`ProRes 4444 RGBA (.mov, yuva444p12le)`** 中间件（已实测完整保留 Alpha 透明度并无缝进入 FilmCraft V2+ 轨道；默认 CLI WebM VP9 导出会丢 Alpha，严禁作为透明叠层交付）。
- **两种使用方式**：
  1. 在 `edit-plan.json` 的 `overlays[]` 字段中声明图层或 `script`，执行 `openedit build` 时自动完成全部 EffectCraft 渲染、RGBA 校验与 FilmCraft 轨道合入（声明式图层与 `recipe` 自动启用基于内容哈希的外部叠层缓存 `%LOCALAPPDATA%\OpenEditEngine\overlay-cache`，可用 `OPENEDIT_OVERLAY_CACHE_DIR` 覆盖或加 `--no-overlay-cache` 禁用）。
  2. 独立制作 ProRes 透明通道动效或直接调用底层引擎：
     - `openedit render-overlay --spec <spec.json|inline_json> --out <新目录> [--no-video] [--gpu] [--no-cache]`
     - `openedit effectcraft-exec --commands <json> [--script <jsx文件或源码>] [--project <in.ecproj>] [--save-as <out.ecproj>]`

## HyperFrames（可选数据动画与 UI 叠层）

- **定位**：Apache-2.0 纯离线无头 HTML/CSS/SVG/GSAP 数据、UI 连续画布与平面 MG 动画引擎，专门补齐商业广告里的 **KPI 跳字、增长柱状/折线图、参数对比表、进度里程碑**、**单画布共享元素 FLIP + RK4 弹簧物理 UI 切换** 与技术流 **取景器 HUD、四联拍立得+手绘红圈、35mm 胶片卷轴、字体遮罩粒子消散**，输出锁定 **`ProRes 4444 RGBA (.mov, yuva444p12le)`** 后直通 FilmCraft 合成。
- **使用方式**：在 `edit-plan.json` 的 `overlays[]` 或 `render-overlay --spec` 中声明 `"backend": "hyperframes"`，既可直接选用 10 套内置配方（`kpi_bar_chart` / `kpi_counter_banner` / `comparison_table` / `milestone_progress` / `viewfinder_hud` / `polaroid_grid` / `filmstrip_reel` / `text_matte_dissolve` / `ui_flow_stage` / `kinetic_ui_title`，其中多卡/胶片/遮罩配方直接支持本地活视频 `video` + `source_in`），也可以用 `openedit hyperframes-catalog --query/--add` 从官方 **448+ 组件/模块库** 安装并组合成项目后通过 `overlays[].html` 接入（自动打包 `blocks/`/`components/`/`shaders/` 等全部子目录，自动链接本地 `vendor/gsap.min.js` 与 `vendor/cjk.ttf`，并复用 `overlay-cache` 缓存；若安装模块依赖外网 CDN 资源且允许联网则显式设 `allow_network: true`，否则改写为本地资产）。

## FilmCraft

- **定位**：MIT/Apache-2.0 纯 Rust 非线性剪辑与调色混音内核，工程为明文 JSON 格式 `.fcproj`，支持自由画布（`64..7680` × `64..4320`，`1..120fps`）、多轨 V/A 排布、`clips[].camera_motion` 曲线运镜与跨切点动势接力、Lumetri 曲线/色轮/HSL/3D LUT、26 种混合模式、富文本多色高亮与烧录字幕。
- **核心操作与 CLI 入口**：
  - 环境与能力探测：`openedit doctor`、`openedit backends`、`openedit capabilities --query blur --live`
  - 媒体准备与 AI 工具：`openedit inspect [--contact-sheet] [--analyze-framing]`（含 `shot_scale`、`aesthetic_score`、`rule_of_thirds_crop` 与 `trim_suggestion`）、`openedit reference [--detector ffmpeg|pyscenedetect]`（附带 `editing_rhythm` 拉片节奏谱与主色板）、`openedit normalize-media`（单文件或目录批量 VFR/Hi10P → 8-bit CFR）、`openedit mesh-avatar status|render|attach`（**真 2D 网格 Live2D**：正面/微侧立绘分级拆层 + 4 节点发丝弹簧 + 真眨眼 + `3.2–4.6s` 慢呼吸，支持 `--width 1920 --height 1080 --fps 30|60 --codec prores_4444` 直出 `yuva444p12le` `.mov`）、`openedit auto-cut`、`openedit rough-cut`（去静音+字幕一步出工程）、`openedit auto-reframe`（横竖屏自动跟拍重构图）、`openedit matting [--target-fps 30] [--defringe 1] [--clean-color-holes blue_sky] [--bottom-feather 0.12]`（非绿幕 AI 抠像，含 MatAnyone 2/BiRefNet/RVM/RMBG → ProRes 4444 RGBA）、`openedit audio-master`（双遍 EBU R128 响度母带 + `afir` 卷积混响 + `sidechaincompress` 侧链压低与质检）、`openedit music-structure`（Beat This! ONNX / allin1 乐段结构分析）、`openedit sfx`（支持 `--from-structure` 直连 `music-structure` 自动生成 riser/drop/whoosh 音效床）/`openedit sfx-search`（CLAP 零样本音效检索）、`openedit motion-analyze`（NeuFlow v2/Farneback 光流 & OpenColorIO 2.6 / OpenDRT / Oklab MKL `--make-lut match_reference` `.cube` LUT）、`openedit interpolate`（Vulkan RIFE 慢动作/补帧）、`openedit depth`（Video Depth Anything/Depth Anything V2 景深与 2.5D 视差）、`openedit shot-search`（SigLIP 2 双语搜镜，支持 `--with-motion` 附带光流出入场动势）、`openedit shader-fx`（无头 ModernGL GL-Transitions & 16 套 ISF Shader，含 `halftone_print`、`mirror_tile`、`light_wrap`、`layer_motion_blur`、`deep_glow` 与 `shutter_motion_blur`）、`openedit beat-apply [--use-downbeats]`；各 AI 模块按支持范围提供 `--gpu` CUDA / Vulkan 加速。
  - 校验与编译：`openedit validate --plan <edit-plan.json>`、`openedit build --plan <edit-plan.json> --out <新目录> [--draft] [--export-scale 0.5] [--preview-times 0.5 2.0] [--export <out.mp4>] [--export-otio <timeline.otio>] [--export-fcpxml <timeline.fcpxml>]`
  - 二次审片与导出：`openedit preview --project <in.fcproj> --out <目录> --times 0.5 2.0`、`openedit export --project <in.fcproj> --out <out.mp4> --format h264|hevc|prores|wav|aac [--draft] [--scale 0.5] [--gpu-rendering auto|off] [--hardware-encoding off|auto]`
  - 高级直通逃生舱：`openedit filmcraft-exec --commands '[{"id":"...", "params":{...}}]' [--project <in.fcproj>] [--save-as <out.fcproj>]`（调用当前 FilmCraft 版本提供的原生命令，使用 capabilities --live 查看实测数量）

## 质量检查与导出验收

- `build` 与 `export` 在写出最终 `.mp4` / `.mov` 后自动调用 `ffprobe` 校验音视频流完整存在，并执行 `ffmpeg -v error -xerror -i <导出文件> -f null -` 进行严格全流解码检查。
- 交付前可运行 `openedit audit --plan <edit-plan.json> --build-dir <build目录> --export <out.mp4> --beats <music-structure目录> --contact-sheet [--visual-qc] [--motion-review] [--font-check <font>] --out <audit目录>` 一次性核验重复源区间、全资产严格解码、响度/0削波、视觉过曝/黑帧/缺字豆腐块门禁、`motion_qc` 静态冻屏扫描、`motion_review.mp4` 动态审片流 + `cut_strips.jpg`、节拍对齐误差与 `qc_contact_sheet.jpg` 联系表。
- 成片输出目录自动生成 `edit-plan.json`、`<name>.fcproj`、`overlays/`（如有）、`build-report.json`、`剪辑交付.md`、`素材来源.md` 与 `素材来源.json`。用户如需主观精调，可随时在 FilmCraft / EffectCraft 桌面客户端中直接打开这些明文工程继续编辑。
