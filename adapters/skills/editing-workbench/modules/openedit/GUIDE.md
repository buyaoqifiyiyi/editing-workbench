# OpenEdit 纯开源剪辑执行模块

本模块用于直接调用本机 **OpenEdit Engine**（ArtCraft **FilmCraft** + ArtCraft **EffectCraft** + **FFmpeg / FFprobe** + 本地离线 AI 工具），将构思编译为明文 `.fcproj` / `.ecproj` 工程、ProRes 4444 透明叠加层、OTIO/FCPXML 交换工程与严格全解码验证的成品视频。

## 准备与参考阅读

- 有 `openedit-engine` MCP 时依次调用：
  1. `describe_operations(include_backends=True)` 确认 FilmCraft / EffectCraft / FFmpeg 全部就绪；
  2. `read_guide("editing")`、`read_guide("capabilities")`、`read_guide("plan-format")`，再按当前片型仅加读 `planning` 路由表对应的 **1–2 篇**专题（如 `reference/product-promo`、`reference/corporate-promo`、`reference/styles/explainer`、`reference/collage-broll`、`reference/launch-choreography`、`reference/manim`）；
  3. 其余专门技法与过往项目案例用 `search_knowledge("<具体剪辑或创作问题>")` 按需检索。
- 根据预览决定下一步剪辑时，用 `craft_session` 打开工程，保留返回的会话 ID。每次编辑后可请求 `render_frame` 直接看 PNG，并在同一会话继续修改或撤销，最后另存工程并关闭。
- 无 MCP 时在终端调用：

```powershell
$enginePython = if ($env:OPENEDIT_ENGINE_PYTHON) { $env:OPENEDIT_ENGINE_PYTHON } else { Join-Path $env:LOCALAPPDATA 'OpenEditEngine\venv\Scripts\python.exe' }
& $enginePython -m openedit_engine doctor
& $enginePython -m openedit_engine guide editing
& $enginePython -m openedit_engine guide capabilities
& $enginePython -m openedit_engine guide plan-format
& $enginePython -m openedit_engine guide reference/openedit
& $enginePython -m openedit_engine guide reference/recipes
```

## 标准制作与验证流

1. **探测与批量标准化**：先对陌生素材运行 `inspect [--contact-sheet] [--analyze-framing]`（批量拼图缩略图 + YuNet 景别 `shot_scale` / 美学打分 `aesthetic_score` / 三分法裁切 `rule_of_thirds_crop` / 首尾滞留 `trim_suggestion` 与硬切硬字幕扫雷）或参考片分析 `reference`（含 `editing_rhythm` 拉片节奏谱与主色三色板）；若存在 VFR 警告、**10-bit H.264（`yuv420p10le` / Hi10P，FilmCraft 会渲染为 `MEDIA UNREADABLE`）**或非常规编码，先调用 `normalize-media`（支持传入单文件或素材目录批量跳过合规文件、仅转码 VFR/Hi10P 并生成 `path_map`）转为 8-bit `yuv420p` 恒定帧率 CFR。
2. **可选 AI / 音视频白名单工具**：本机已内置自动发现 `%LOCALAPPDATA%\OpenEditTools\models\{demucs,whisper,vad,matting,face,beats,clap,depth,flow,siglip2,allin1}` 离线权重、RIFE / HyperFrames 以及 `%LOCALAPPDATA%\OpenEditEngine\mesh-avatar.json` 指向的 **Mesh Avatar Studio**（先查 `doctor` 或 `mesh-avatar status`，**禁止未盘点引擎已有工具与专业教程就私自手搓低阶替代特效**）。按创作场景组合调用（路线见 `reference/creative-knowledge-workflows`）：
   - **角色真 Live2D 与形象驱动**：`mesh-avatar`（`status` / `render --width 1920 --height 1080 --fps 30|60 --codec prores_4444` / `attach`，针对正面/微侧透明立绘实现分层真眨眼、4 节点发丝物理与慢呼吸，输出 `ProRes 4444 RGBA .mov`；90° 纯侧脸维持刚体动效，严禁用整图波浪冒充）；
   - **数学公式与算法科普动画（可选）**：`manim`（`status` / `render --script <场景.py> --scene <类名> --transparent --out <目录>`，MIT 协议 Manim Community 渲染透明 `ProRes 4444 RGBA .mov` 或 CFR MP4；纯 `Text`/`Axes`/`NumberPlane`/`Transform` 无需 LaTeX，详见 `reference/manim`）；
   - **本机 3D 渲染与 Blender 技能栈（可选）**：`blender`（`status` / `skills` / `read-skill` / `exec` / `render` / `render-glb`，按需调用隔离存放在 `%LOCALAPPDATA%\OpenEditTools\blender-skills` 的 28 个 `EL4CTEO/blender-skills` 技能与本机 Blender 5.2+，支持 `.glb` 本机布光/转盘出 `ProRes 4444 RGBA .mov`，详见 `reference/blender`）；
   - **节奏与声音**：`music-gen`（ACE-Step 1.5 MIT 商用配乐，12 套商业/短剧/国风预设 + `score` 情绪曲线编曲与留白）、`music-structure`（Beat This! ONNX / allin1 下行拍与乐段 Drop 分析）、`sfx --from-structure`（程序化音效床 + 闪避包络）、`sfx-search`（CLAP 零样本搜音效）、`audio-master`（双遍 EBU R128 母带 + `afir` 混响 + `--sidechain` 闪避；商业 MP4/AAC 分发用 `--preset streaming_aac` 留 `-1.8 dBTP` 安全余量）、`beats` / `beat-apply [--use-downbeats]`、`separate`、`ducking`、`denoise-audio`（DeepFilterNet 神经语音降噪 + FFT 回退）；
   - **搜镜、动势与视效**：`shot-search [--with-motion]`（SigLIP 2 双语搜镜 + 光流出入场动势）、`motion-analyze`（NeuFlow v2/Farneback 光流 & AgX/ACES/OpenDRT/`--make-lut match_reference --match-reference <参考片>` Oklab MKL 电影 LUT）、`matting [--target-fps 30] [--defringe 1] [--clean-color-holes blue_sky] [--bottom-feather 0.12]`（MatAnyone 2 / MIT BiRefNet / RVM ONNX 非绿幕抠像与动漫精修导出 ProRes 4444 RGBA；注意 `inspect` 对 `yuva444p12le` 的 `alpha_overlay_warning`）、`sam2`（Meta SAM 2 点/框任意物体视频蒙版追踪 -> ProRes 4444 + `tracking.json`）、`interpolate`（Vulkan RIFE 补帧/慢放）、`depth`（Video Depth Anything / Depth Anything V2 景深与 2.5D 视差）、`shader-fx`（ModernGL GL-Transitions & 14 套 ISF Shader，含 `light_wrap` / `layer_motion_blur` / `deep_glow` / `shutter_motion_blur` / `duotone_grade` / `color_pop` / `neon_strobe` / `dot_grid_backdrop` / `echo_chromatic_snap`）、`tracking` / `tracking-apply`；
   - **口播与重构图**：`auto-reframe`（横竖屏跟拍重构图）、`rough-cut`（去静音+字幕一步出粗剪工程）、`auto-cut`（Silero VAD / FFmpeg 气口粗剪）、`transcribe [--align --diarize]`（faster-whisper + 可选 WhisperX 强制对齐/说话人分离）、`captions [--strip-trailing-periods]`（商业片一键清句末「。」）或多模态 `music-edit`（AI 推理操作支持加 `--gpu` / `--device cuda` 启用 CUDA 加速）。
3. **验证、轨道整理、单镜小样验真与编译叠加**：写出 `edit-plan.json`（主轨支持声明式 `clips[].camera_motion` 展开 AE Graph-Editor 入出曲线、跨切点动势接力与持续呼吸漂移；高阶透明动效与 Hero 场景写入 `overlays[]`：常规影视包装推荐 EffectCraft 的 **16 个** 分辨率自适应配方 `title_card` / `lower_third` / `keyword_callout` / `beat_flash` / `cinematic_bars` / `progress_banner` / `chapter_opener` / `pip_card` / `split_screen_frame` / `wipe_transition` / `editorial_card` 及 5 套素材 Hero 配方 `whip_transition` / `velocity_cut` / `impact_punch` / `parallax_3d_scene` / `hero_ring_cutout` 或 `layers`/`script`；商业数据图表、UI 连续画布切换、平面技术流 MG、WebGPU/Shader 转场与 3D 动效包装可设 `backend: "hyperframes"`，既可选用 **14 套** 纯离线内置配方 `kpi_bar_chart` / `kpi_counter_banner` / `comparison_table` / `milestone_progress` / `viewfinder_hud` / `polaroid_grid` / `filmstrip_reel` / `text_matte_dissolve` / `ui_flow_stage` / `kinetic_ui_title` / `magic_bento_beam` / `spotlight_reveal` / `candlestick_chart` / `editorial_collage_card` — 容器配方优先传入活视频 `video` + `source_in` 以防静图 PPT 感、支持共享 `theme` 令牌 — 也可用 `hyperframes-catalog` 检索并安装官方 **448+ 组件与模块库** 后结合共享技能 `hyperframes` / `hyperframes-registry` 编写自定义 `overlays[].html` 工程；3D 镜头或 `.glb` 透视动效可设 `backend: "blender"` 并按需调用 `EL4CTEO/blender-skills`，均自动产出锁定格式的 `ProRes 4444 RGBA .mov`），执行 `validate` 后，对多轨显式 `layer_order` 计划可按需运行 `layout-tracks` 安全整理复用叠层轨；显式 `layer_order` 按列表从下到上叠放（背景轨可排在主镜头轨下面），主镜头轨不叫 `video` 时在计划顶层写 `main_track`，否则 `audit` / `music-fit` 认不到切点；**凡新增人物动画或陌生动态机制，先出 1 镜 3–5 秒纯底小样确认运动自然再整片批处理**，长片或重特效工程先跑 `build --draft` 或仅带 `--preview-times` 的 `build` 看图核帧，确认后再全分辨率 `build --plan <计划> --out <新目录> --preview-times <时间列表> --export <输出.mp4> --export-otio <timeline.otio> --export-fcpxml <timeline.fcpxml>`。
4. **交付前质检与两类验收分离汇报**：使用 MCP 时经 `start_job` -> 轮询 `job_status` -> `read_job_output` 获取完整结构化报告；运行 `audit --plan <计划> --build-dir <build目录> --export <输出.mp4> [--profile short_drama] [--beats <structure目录>] --contact-sheet [--visual-qc] [--motion-review] [--review-sheets] [--font-check <font>] --out <audit目录>` 检查源区间重叠、全资产严格解码、响度/0削波、**`caption_qc` 字幕整帧碰撞/句末句号/语速波动**、视觉过曝/黑帧/Oklab 跳变/缺字豆腐块（`visual_qc`）、节奏分布（`pacing_qc`）、**12fps 静态冻屏扫描与切点动势能量（`motion_qc`）**、节拍对齐误差、360p/12fps 动态审片视频（`motion_review.mp4`）、**1s/12帧逐秒 4×3 拼图页（`review_sheets/sec_NNN.jpg`）**、切点爆裂条（`cut_strips.jpg`）、**`cut_boundaries.jpg` 切点前后并排对照图（`short_drama` 自动启用 Oklab 日夜跳变与情绪曲线门禁）**与 `qc_contact_sheet.jpg`，并对 `previews/frame-*.png` 与联系表/切点条目视核查文字/Alpha/构图（若在授权前提下调用 `music-edit review`，须核对画面与音轨版本及覆盖范围一致）。严禁启动任何 GUI 界面；交付时按 `planning` 分开汇报内容/视听表达取舍与技术验证层级，并告知使用者可随时打开 `.fcproj` 做主观精修与完整连续视听审片。
