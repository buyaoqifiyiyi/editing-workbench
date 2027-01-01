# 开源剪辑步骤

本指南说明如何使用纯开源后端（ArtCraft **FilmCraft** + **EffectCraft** + **FFmpeg** + 离线 AI 工具）执行诊断、计划编译、抽帧预览、导出与严格全解码验收。制作或修订前先按 [创作决策层](planning.md) 完成构思、选段与声画设计。

## 创作衔接与按需阅读路由

- **分流、同款参考与双线判断**：以 [分流（唯一维护位置）](planning.md#分流唯一维护位置) 为准，按 [每版同时设计剧情与剪辑](planning.md#每版同时设计剧情与剪辑) 与 [创作判断流程](planning.md#创作判断流程) 执行，仅在目标冲突、素材缺失或需外部付费/外发时询问用户。
- **整版重剪 vs 局部修改**：整体优化从原素材建新版本；局部修改只重审受影响段落及接点，不重剪全片。
- **按片型只读 1–2 篇专题**（混合片按段落切换）：

| 类型或专项问题 | 按需读取 |
|---|---|
| 3C 硬件 / 产品商业片 / 发布片编排 | [产品宣传片实战](../references/product-promo.md)、[发布片编排](../references/launch-choreography.md)、[商业展示](../references/styles/commercial.md) |
| 企业 / 工厂 / 消费品牌宣传片 | [企业宣传片实战](../references/corporate-promo.md) |
| AI 短剧 / 从零策划生成 | [全链路制片](production.md)、[短剧全流程](../references/short-drama.md)、[AI 提示词与吸引力](../references/ai-video-prompting-and-appeal.md) |
| 漫剪、节奏混剪、情绪 MV | [漫剪与节奏混剪](../references/styles/anime-mix.md) |
| 精品口播、知识解说、报纸拼贴、科普公式 | [讲解与解说](../references/styles/explainer.md)、[半调拼贴 B-roll](../references/collage-broll.md)、[Manim 科普动画](../references/manim.md) |
| Vlog / 纪实 / 通用叙事与镜头去重 | [Vlog](../references/styles/vlog.md)、[纪录片](../references/styles/documentary.md)、[通用剪辑](../references/general-editing.md#镜头使用与去重) |
| 绿幕、分层揭示、修订与过往实测案例 | [绿幕](../references/green-screen.md)、[分层揭示](../references/layered-reveal.md)、[创作修订](../references/creative-review.md)、[商业案例](../references/cases/commercial-cases.md) / [企宣案例](../references/cases/corporate-cases.md) |

## 1. 环境与后端就绪检查

1. 用 `openedit doctor`（或 MCP `describe_operations(include_backends=True)`）确认 `filmcraft`、`effectcraft`、`ffmpeg` 及本地 GPU/AI 模型可用。
2. 用 `openedit capabilities --query <词> --live` 查实时可用命令；字段枚举与单位以 [能力状态](../references/capabilities.md) 与 [计划规范](../references/plan-format.md) 为准。

## 2. 素材探测、预处理与创作检索

1. **媒体检查与参考分析**：运行 `openedit inspect --input <路径> --out <新目录> [--contact-sheet --analyze-framing]` 看分辨率、编码、帧率、音轨、VFR/Hi10P 警告与构图景别；本地参考片用 `openedit reference --detector pyscenedetect` 提取切点、ASL 与四分位速率。若需叠入已带 Alpha 的 `ProRes 4444`（`yuva444p12le`）素材，先留心 `inspect` 的 `alpha_overlay_warning`，严禁直接喂给 FFmpeg 普通 8-bit `overlay` 压暗亮度。
2. **VFR / Hi10P 选择性标准化**：命中 VFR 或 10-bit H.264（`yuv420p10le`）时先用 `openedit normalize-media --input <路径> --out <目录>` 转为 8-bit `yuv420p` CFR，防 `MEDIA UNREADABLE` 与声画漂移；大长片先代理 + `shot-search [--with-motion]` 初筛再只转命中段。
3. **按意图决策、自主检索与按需离线 AI**：
   - 收到自然语言剪辑目标时，先带原意与项目目录跑 `openedit prompt-craft route --brief "<观众感受或问题>" --stage edit --project-dir <项目目录>` 读取 `edit_decisions` 与 `fc_recipes`（**先用 FilmCraft 36 套剪辑思维与剪法做裸剪立骨**，详查 [FC 剪辑思维与 36 剪法](../references/fc-editorial.md) 与 `openedit editorial-ops list-fc-recipes`，先对照朴素切点/声音/顺序再判断需不需要 EC 增强；自动带入本项目已有复盘与否决经验；规则未覆盖的新机制先查 `openedit knowledge` 与 `capabilities` 定单变量假设和淘汰条件，不编造配方）。
   - 授权制作且需短段对比时，可在不修改原基准计划的前提下用 `openedit editorial-ops try-edit --plan <原计划> --out <新候选计划> --brief "<需求>" [--clip-index N] [--inputs <本地JSON>]` 生成独立可校验的 FC 时间轴或 EC 叠层试剪版，仅要求建议或局部文字调整时不自动渲染。
   - 按问题调用白名单工具：`music-gen`（ACE-Step 1.5 MIT 原创配乐）、`music-structure`、`sfx [--from-structure]` / `sfx-search`、`audio-master --preset streaming|streaming_aac|podcast|broadcast`（商业 MP4/AAC 分发推荐 `--preset streaming_aac` 预留 `-1.8 dBTP` 余量）、`beats` / `beat-apply [--use-downbeats]`、`separate`、`ducking`、`denoise-audio`（DeepFilterNet 神经降噪）、`transcribe [--align --diarize]`（WhisperX 对齐/说话人）、`captions --strip-trailing-periods`（商业片自动清句末「。」）、`rough-cut`、`auto-cut`、`auto-reframe`、`matting`、`sam2`（任意物体分割追踪）、`mesh-avatar`、`manim`、`blender`（本机 Blender 5.2+ 3D 渲染、`render-glb` 与按需调用 `EL4CTEO/blender-skills`）、`shot-search [--with-motion]`、`motion-analyze`、`interpolate`、`depth`、`shader-fx`、`tracking`/`tracking-apply`。前期快审可对 `build` / `export` / `render-overlay` 加 `--draft`。

## 3. 编写计划、校验、轨道整理与工程编译

1. 在独立目录写 `edit-plan.json`（见 [计划格式](../references/plan-format.md) 与 [开源工作流](../references/openedit.md)）：
   - **独立剪辑设计、原速保护与视觉美术前置**：组装时间线前先逐切点规划跨场衔接、独立声桥轨（全长总混/BGM 不顶替声桥）与必说旁白，在 `clips[].editorial` 落位并在顶层 `art_direction` 定母题、配色、字体层级、留白与 `sample_times`；图形字幕必写生效字族 `font=`（仅 `font_path` 会被 FilmCraft 忽略并在 `audit` 阻断）。**默认保护人声对白 `1.0x` 原速**，未经用户明确同意严禁加速或减速强塞时长（确获授权须在 `speech_retime` 写明 `user_authorized: true` 与依据）。
   - 支持 `64..7680` × `64..4320`、`1..120fps` 自由画布；整微秒边界算术防源重叠；多轨显式 `layer_order` 将字幕置于常规叠层上方，主轨不叫 `video` 时写顶层 `main_track`。
   - **动效与视觉层（按母题取舍，禁止为凑效果强贴）**：先按 [审美思维手册](../references/aesthetic-thinking.md) 与 [动效层按母题取舍](planning.md#动效层默认考虑) 决定留白还是定制，需叠加层时写进 `overlays[]`——EffectCraft（44 配方，含 12 套特效技法配方，见 [ec-ae-vfx-catalog.md](../references/ec-ae-vfx-catalog.md)；另支持 `layers`/`script`）、HyperFrames（`backend: "hyperframes"`，优先为关键镜定制 `overlays[].html` 或检索 `hyperframes-catalog` 452 组件，常规可用 20 套离线配方）或本机 Blender（`backend: "blender"`），均出 **`ProRes 4444 RGBA (.mov)`**；减法留白与定制理由写入 `notes` / `剪辑交付.md`。
   - 第三方/AI 生成资产均需带通过校验的 `.provenance.json` sidecar。
2. 校验与可选合轨：`openedit validate --plan <edit-plan.json>`；多轨显式 `layer_order` 可按 [安全轨道复用](../references/plan-format.md#安全轨道复用) 跑 `openedit layout-tracks` 审阅合轨再决定采用。
3. **先小样看图再全分辨率导出**：长片或重特效先 `--preview-times` 或 `--draft` 出图核帧，确认无误再全分辨率编译导出与交换：

```powershell
openedit build --plan '<项目>\edit-plan.json' --out '<项目>\build-v1' --preview-times 0.5 2.0 --export '<项目>\build-v1\final.mp4' --export-otio '<项目>\build-v1\timeline.otio' --export-fcpxml '<项目>\build-v1\timeline.fcpxml'
```

## 4. 抽帧核查、严格全解码与交付

1. **视觉与端到端质检及复盘回流**：目视检查 `previews/frame-*.png`，并运行 `openedit audit --plan '<项目>\edit-plan.json' --build-dir '<项目>\build-v1' --export '<项目>\build-v1\final.mp4' --contact-sheet --visual-qc --motion-review --out '<项目>\audit-v1'` 检查源重叠、全流严格解码、响度/削波、`caption_qc`、`ai_residue_qc`、`motion_qc` 冻屏、`review_sheets/sec_NNN.jpg`（`1s/12帧`、1s 一张 4×3）、`cut_strips.jpg`、`motion_review.mp4`（`12fps`）与 `qc_contact_sheet.jpg`；报告内置 `edit_review` 自动对照时段级 QC 与落地状态。Agent 实看预览或收到用户明确反馈后，用 `openedit editorial-ops review-edit --audit '<项目>\audit-v1\audit-report.json' --feedback <本地JSON>` 记入同目录 `edit-feedback.json`（不改原审片报告，静帧观察绝不冒充用户认可），下次同项目 `route`/`validate`/`try-edit` 自动只读复用。
   - **全片强审片硬规（主执行人负责，严禁 4 帧抽样或代理证据糊弄交付）**：① 由主执行人直接核查 `audit-report.json` 的 `evidence_summary`、`speech_pace_qc`、`editorial_qc.dialogue_boundary_qc` 与 `review_gate.flagged_review_sheets`（`1s/12帧` 审片页）；子代理仅为可选辅助，须确认其具备实看/实听能力且获准才可委派，连续报错或无实证时立即止损接管；② **严禁把退出码 0、ASR 转写、波形或仅返回文件类型的 binary 回执当作真实目视/实听**，必须分层汇报技术检查、目视、实听、连续播放与用户终验；③ **只要 `openedit cloud status` 显示 Colab 就绪，正式成片交付前必跑一次同会话 `openedit cloud batch`（合并 `blooper-qc` 四阶段穿帮审查 + `vlm-review` 导演审片官），回传 `--blooper-report` / `--vlm-report`（或加 `--require-cloud-review`）验收，跑完核实 `实例 0`。**
   - **七轮返工复查（改动必回查整段与旧问题）**：局部改稿先跑 `prompt-craft route --stage edit` 读 `revision_review`，把历次反馈与受影响邻近段写入 `plan.revision_checks`（跨目录新版必须显式继承），并在相关镜头填 `editorial.action_beat`/`on_screen_cue`/`voice_direction`；`audit` 自动汇总 `creative_review.revision_review`（含静图动作冲突、长停留、清晰窗对位、`export_observed_cuts` 成片跳变与 `ambience_loop_qc` 环境声周期重复），详见 [计划格式](../references/plan-format.md)。
2. **导出保障**：`export` 自动运行 `ffprobe` 与 `ffmpeg -v error -xerror -f null -` 严格解码；分段续导用 `resume-export`，稳像用 `stabilize`。
3. **分层验收与正式放行门禁**：交付 `.fcproj`、`overlays/`、`build-report.json`、`audit-report.json`、`剪辑交付.md` 与 `素材来源.md/.json`（未终验前一律为 `review_only` / `delivery_ready: false`）；按 [交付与两类验收分离](planning.md#交付与两类验收分离) 分层汇报，由用户在 FilmCraft GUI 或成片上完成六视角审查与连续视听后，按 [计划格式](../references/plan-format.md) 运行 `openedit editorial-ops finalize` 签发正式交付回执。
4. **FilmCraft / EffectCraft 原生无损主轴铁律（严禁偷懒用脚本替代剪辑与调色）**：严禁用裸 FFmpeg/Python/OpenCV 拼接、转场或 `lut3d`/numpy 调色脚本绕过 **FilmCraft（`.fcproj`）** 或 **EffectCraft（`.ecproj`）** 焊死成片再走过场打包（独立预处理、抠像与超分除外）；所有剪辑切点、转场（`clips[].transition` / `shader-fx`）、调色（`clips[].grading` 使用已验证 `GRADING_PRESETS` / `motion-analyze --make-lut` 与 Lumetri `look_intensity`）与字幕/叠层必须留在非破坏性原生工程中由 `openedit export` 出片。`openedit audit` 已自动拦截中段黑闪帧（`mid_black_flashes`）与 LUT 肤色/唇色异常（`lut_skin_qc`）。

## 局部改稿、防漂移与会话审片

1. **两阶段真相源**：粗剪改 `edit-plan.json` 重跑 `build`；一旦进精修或手工改过 `.fcproj`，严禁再全量 `build` 覆盖，只用 `timeline` / `caption_review` / `craft_session` 做增量修订。
2. **零漂移修订与自检**：换画不改节奏优先 `clip.replaceFromBin` / `clip.replaceFromSourceMatchFrame`，调内画面用 `timeline.slip`，微调切点用 `timeline.roll`，删插用 `sequence.cutRange` / `liftRange`。先 `openedit timeline --project 原版.fcproj` 读 `revision`，提交 `--edits 修改.json --out 新目录` 后立刻核对回执 `diff`（`timeline_drift`、`tracks_unchanged`），漂移即 `timeline --undo` 回退。
3. **会话交互与配音**：逐句核对字幕用 `caption_review` / `caption-export`；边看图边剪用 MCP `craft_session`（`open → call → render_frame → close`）；仅无声占位或离线粗剪测时长时可用 `voiceover`，**正式成片严禁使用本机机械 TTS（Edge TTS / Piper）冒充情绪旁白**，须采用真人录音或高表现力配音（如 `LibTV` `synthesize_speech`）并编排自然断句与呼吸气口。

## 按需查阅 FC / EC 原生进阶命令

高层操作未覆盖时，通过 `craft-tools`、`craft-cli` 或 `craft_session` 直调原生命令；进阶做法读 [FC 与 EC 原生命令专题手册](../references/craft-native-cookbook.md)（缓动切线、父子级、自由蒙版、单点跟踪、3D 求解、Puppet、多机位、混音、AAF/EDL 交换等）。
