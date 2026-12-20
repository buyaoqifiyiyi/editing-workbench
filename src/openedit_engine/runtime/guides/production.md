# 全链路视频制片指南（策划 → AI 资产/实拍 → 3D 棚拍 → 后期精剪）

面向**从零制作或少素材**的商业广告、产品片与混剪大片，串联 `stock` + `gflow` + `colab-3d` + `colab-sr` + `matting` + `interpolate` + `separate` + `FilmCraft` + `EffectCraft` + `HyperFrames`。已有完整实拍仅剪辑时走 [剪辑创作决策层](planning.md) 与 [开源剪辑步骤](editing.md)。

> **费用守卫**：调 `gflow` / `colab-3d` / `colab-sr` 前**先查余额、报方案并获授权**；云端渲染先出静帧，下载后**立刻停机并核实 `Active assignments: 0`**。

> **按当前档位定制方案（无 Colab 也能跑）**：定分镜与后期前先读 `openedit doctor` 的 `production_profile`，围绕本机 `ready_techniques` 选路线；缺重模型或未接 Colab 时自动采用 `unavailable_and_alternatives` 本机方案（如直出高清片代 SeedVR2 超分、多抽/遮挡代 Wan-VACE、2.5D 视差或本机 Blender 代云端 3D、商用配乐库+Demucs 代 ACE-Step），绝不写执行到一半跑不动的方案。

---

## 五阶段端到端标准流

### 第 0 阶段：LibTV 免费策划、独立改编与定调

1. **自研原生主稿为主 × 已接 LibTV 0 积分 Skill 融合（第 3 阶段不绕 LibTV）**：先出《视听二次加工》明确动作替台词，**二创/改编必以原著设定与用户原作分镜为第一约束（禁按 BGM 歌词倒推剧情、禁擅自编造违背人设的奇观戏）**，并过 **`prompt-craft lint --shots <分镜.json> --triad-gate`**（编剧/导演/剪辑三脑前置门禁）。写生镜 Prompt 先由 Agent 自研 6 维主稿；已接 `LibTV` 时第 0–2 阶段默认走对应 0 积分 Skill（`autoGenerate: false`，`<=1250` 字分段）抽微控细节双线融合，经 [三步清洗](../references/prompt-compilation-craft.md) 过 `prompt-craft lint --model <模型> --is-video --strict-camera --strict-richness`（0 告警）。
2. **拉片定调**：`openedit reference --detector pyscenedetect` 读 `editing_rhythm`（`ASL`、`pacing_quarters_cpm`、`dominant_palette_hex`），结合 [产品宣传片](../references/product-promo.md) / [企业宣传片](../references/corporate-promo.md) / [短剧](../references/short-drama.md) / [剧本](../references/screenwriting-craft.md) / [分镜](../references/storyboard-blocking-camera.md)（案例见 [商业案例](../references/cases/commercial-cases.md)）定调。
3. **先定音再定画**：优先 `openedit music-gen`（MIT `ACE-Step 1.5`）+ `music-gen score` 贴 `emotion_curve` 定 BPM 与留白，辅以 `stock` 拟音与 `music-structure`。

<a id="第-1-阶段按片型选生镜轨母版锁相与预算门禁"></a>
### 第 1 阶段：选生镜轨、资产确认与预算门禁

#### 通用 `ego` 网页 AI 接管协议（即梦 / 可灵 / 海螺 / Vidu / Runway / Flow / 自定义站点）

1. **入口发现顺序**：① 对话已说明登录某站点的先查 `ego-browser tab list` 附着；② 否则读 `config.env` 中 `OPENEDIT_EGO_AI_SITE`；③ 均未指定走默认 Flow / `LibTV`。
2. **实时 `snapshot` + 原生主稿融合清洗后再填表**：严禁写死易失效 DOM 脚本；填表前先按目标站模型家族**自研原生主稿**，已接 `LibTV` 时默认走一遍 0 积分 Skill 融合微控细节并本地清洗，过 `openedit prompt-craft lint --model <目标模型> --is-video --strict-camera --strict-richness` 零告警再提交；登录/扫码/付费交 `handOff()` 由用户点完。
3. **计费防过期与回流入轨**：提交前先核清**按条固定价（宜打包同场 12–15s，勿跨画幅；微电影每包尾部预留 1–2 个高潮走马灯专属新特写以保零重复）vs 按秒计费（宜拍短单镜）**分界及**服务器保留时限（如 12h 清理）**；出片立刻下载本地并经 `openedit normalize-media` 转为 24/30fps CFR 与 `48kHz` 音频（警惕 Seedance 等容器头虚标 `60fps`，以 `ffprobe -count_frames` 实数帧为准），抽帧核查后再入轨。

0. **先路由范式再出图**：调 [AIGC 工作流](../references/aigc-production-workflows.md) 与 `openedit prompt-craft route --genre <片型>`：
   - **短剧/漫剧（`continuity_first`）**：建 `cast-bible.json` + 独立 `ref_*.jpg`（含兵种/时代服装转译），同场尾帧接力（`I2V`）+ `gflow lint --genre short_drama --is-video --strict-richness`；白模预演用 `openedit whitebox`。
   - **商业感官（`motion_first` / `hybrid_precision`）**：**严禁每段先画首帧跑 `I2V`**；流体/空镜走纯 **`T2V`**，产品/模特交互走资产 **`R2V`**，仅密字特写与片尾用 2K 母版+`I2V`/3D 或 `sam2`+`tracking` 回贴；过 `--strict-richness` 防 `Stiff I2V overlock`。
1. **三大独立母版与中文包装 1:1 验真**：第 1 阶段拆齐**① 角色多视图板（`Seedance 2.5/2.6`、`HappyWan`、`MAGI-2` 必带不继承声明可直喂；`Veo/Flow/Kling/I2V` 与九宫格须拆单视角）② 纯净无人空景 `env_*` ③ 道具/产品净图**，视频参考二选一（`asset_modular` 为主，仅强光影/密字/尾帧接力走 `keyframe_anchored`，禁带人关键帧混喂定妆照，禁器材词）。无密字用 `nano2`/`nano3`；中文品名用 **`Qwen Image 3.0`** / **`Seedream 5.5`** 出 2K 母版写清接触影（[生图与编译规范](../references/prompt-compilation-craft.md)），拼 **`text_crops_qa.jpg`** `1:1` 核字；双人头纱 `1:1` 核穿帮。
2. **资产与预算双门禁**：从零制片产出的**人物、场景、环境、道具/产品资产**须先交**用户确认**，并查 `gflow credits` / `colab-3d usage` 报备预估费用；**双方拍板后再进第 2 阶段正式做片**。

### 第 2 阶段：并行三线资产制造

| 资产线 | 核心工具与守卫 | 实战防踩坑要领 |
|---|---|---|
| **A. AI 实拍 / B-roll** | `openedit gflow video --normalize` | `colab-sr` 先把无字原片超分至 4K；LibTV 宽幅优选 `HappyWan`（避 `MAGI-2`）。**禁只看 4 帧拼图验收**：正片必抽 `1s/12帧` `review_sheets`，Colab 就绪时必跑 `blooper-qc` + `vlm-review`，局部穿帮先 `vace`/`sam2` 修；缓推用 `PIL AFFINE+BICUBIC`。见 [AI 视频手册](../references/ai-video-prompting-and-appeal.md) |
| **B. 五层声场与配音红线** | `stock` / `sfx-search` + `separate` + 真人/`LibTV` 配音 | **禁合成 DSP 怪音**，按底噪→物理拟音→低通冲击(`<=180/550Hz`)→`Demucs` 抽鼓→返场编排。**严禁本机机械 TTS（Edge TTS/Piper `openedit voiceover`）作旁白**；必用真人或 `LibTV` `synthesize_speech`（如 `speech-2.8-hd`，`1.0x` 原速+留**呼吸气口**），无渠道先告知不顶替。画外音（VO）禁盯镜张嘴且选口语声；出镜口播须真对口型 |
| **C. 3D 与插帧** | `matting --backend birefnet` → `colab-3d shape` → 本机 `blender render-glb` / `colab-3d render` → `interpolate` | 见 [Colab 3D](../references/colab-3d.md) 与 [Blender](../references/blender.md)：本机有 Blender 5.2+ 优先直渲 `.glb`；共用 Poly Haven HDRI，合体留 `IntactShell`；云端**下载即停机** |

### 第 3 阶段：后期合成与校准（FC + EC + HyperFrames）

1. **原生无损剪辑、转场与光学桥接**：剪辑、转场与调色**一律留在 FilmCraft（`.fcproj`）原生非破坏性工程中由 `openedit export` 出片**（严禁绕开工作台用 FFmpeg 焊死调色或避开 `mid_black_flashes` 自动扫描；特别避开 FFmpeg 8 `xfade=zoomin` 的 `yuv420p` 纯黑帧 bug）。同主轨缩放（`1.18x`）裁 `vc_a*`/`vc_b*` 进 `EffectCraft` `velocity_cut`，前景配 `BiRefNet` `matte.mov` + `parallax_3d_scene`（`yuva444p12le` 叠层防 `alpha_overlay_warning`）。`shader-fx transition` 跨色系桥接先预烘焙再裁重叠区，**严禁叠 `camera_motion` 或二次 `grading`**（防 `shader_seam_mismatches`）；同色系揭幕用 `1.0s` 暖光晕 `burn`。
2. **动态文案、书法、ASR 校对与字幕（`HyperFrames` + `captions`）**：大字与书法（`NotoSansSC-VF.ttf` + 底部注脚）避开主体/瓶盖（`y <= 255px`）、高光束与字幕区（`y >= 910px`），亮底**禁暗角黑框**；全片审计`字/秒`一致，中文哭腔/唱腔 WhisperX 转写**必对照原著人名与官方歌词逐字纠错**后再上字幕；**空间已分离的左侧竖排歌词全程保持满亮连贯，严禁因底部对白而整句隐藏断档**；配无黑框 `captions[]` + `--strip-trailing-periods`，`next_start - start - 0.03` 防撞并过 `audit.caption_qc`。**必在最终缩放帧叠 `100px` 网格校准坐标**，`npx hyperframes check` 0 错，根 `index.html` 写 `data-width`/`height`/`fps` 且禁对 GSAP 节点写 CSS `transform`（初态用 `tl.fromTo`）；先 `build --preview-times` 对比定色。
3. **主轨与母带（含原唱 BGM 分轨闪避甜点）**：微秒对齐，原声微电影保留原片对白/拟音并优先用 `Demucs` 分轨做温和闪避（对白段伴奏约 **`-3.5 dB`**、原唱人声约 **`-7.8 dB`**，人声领先 **`+7..+16 dB`**，忌压死至 `-19 dB` 导致 BGM 消失）；`openedit audio-master --preset streaming_aac` 按 `-14 LUFS` 与 **`-1.8 dBTP`** 出母带（输出 `.fcproj` + `timeline.otio` / `timeline.fcpxml`）。

### 第 4 阶段：自检与归零交付

1. `openedit validate --plan <edit-plan.json>`（`0` 警告，`source_overlaps_count == 0`）。
2. 全分辨率 `build --preview-times ... --export ...`，审 `review_grid.jpg` 1:1 接缝与标签点位。
3. 终验：`ffmpeg -v error -xerror`、`audio-master --measure-only`、`cloud batch`（`blooper-qc`+`vlm-review`，就绪必跑）、`audit --contact-sheet --visual-qc --motion-review --blooper-report ... --vlm-report ...`（复检 `review_gate.flagged_review_sheets` `1s/12帧` 页）、`reference`，并核实 **`Active assignments: 0`**。
4. 写 `剪辑交付.md` 与 `素材来源.md` 交用户终审。
