# 全链路视频制片指南（策划 → AI 资产/实拍 → 云端 3D 棚拍 → 后期精剪与交付）

本指南面向**从零制作或仅有少量素材**的商业产品片、品牌广告、企业宣传片与混剪大片，串联 `stock` + `gflow` + `colab-3d` + `colab-sr` + `matting` + `interpolate` + `separate` + `FilmCraft` + `EffectCraft` + `HyperFrames`。已有完整实拍只做剪辑时，沿用 [剪辑创作决策层](planning.md) 与 [开源剪辑步骤](editing.md)。

> **核心分流与费用守卫**：调用 `gflow`（Flow 积分）或 `colab-3d` / `colab-sr`（Colab GPU 算力）前，**必须查余额并向用户报备方案/预估开销、取得授权后再生成**；云端渲染先出静帧过关再全渲，下载后**立刻停机并核实 `Active assignments: 0`**。

---

## 五阶段端到端标准流

### 第 0 阶段：LibTV 全流程策划、独立改编与同款定调（Brief + BPM 定调）

1. **导演二次加工（Director's Pass）+ LibTV 0 积分免费策划与抽词**：剧本只是骨架，严禁照本宣科——先产出《视听二次加工》明确动作替台词与留白。接入 `LibTV` 时用单个中文关键词 `search_skill_templates`（优先 `v1.0.5+`）+ **`autoGenerate: false`**（0 积分）做策划/已有剧本压测/拉片后独立判断改编，禁照搬（全流程产出均须过 [本地三步清洗](../references/prompt-compilation-craft.md)）。
2. **拉片对照**：`openedit reference --detector pyscenedetect` 拆 1–3 条标杆成片读 `editing_rhythm`（`ASL`、`pacing_quarters_cpm`、`dominant_palette_hex`），结合 [产品宣传片](../references/product-promo.md) / [企业宣传片](../references/corporate-promo.md) / [短剧全流程](../references/short-drama.md) 与 [剧本写作](../references/screenwriting-craft.md) / [分镜调度](../references/storyboard-blocking-camera.md) 定调（案例见 [商业案例归档](../references/cases/commercial-cases.md)）。
3. **先定音再定画（优先原创配乐）**：优先用 `openedit music-gen`（MIT `ACE-Step 1.5` 本机/Colab 原创高审美配乐）+ `music-gen score` 贴合 `emotion_curve` 定各幕 BPM 与留白，辅以 `stock`（CC0/CC-BY 拟音）与 `music-structure` 抓下行拍。

<a id="第-1-阶段按片型选生镜轨母版锁相与预算门禁"></a>
### 第 1 阶段：按片型选生镜轨、资产确认与预算门禁

#### 通用 `ego` 网页 AI 接管协议（不限平台，即梦 / 可灵 / 海螺 / Vidu / Runway / Flow / 自定义站点）

当用户不使用 Google Flow，或在任意第三方 AI 生图/生视频网站使用会员账号时，Agent 通过 `ego-browser`（`ego lite`）按以下协议统一接管：

1. **接管入口发现顺序**：① 若用户在对话中说明已在 `ego` 登录某网站或要求接管当前网页，先查 `ego-browser tab list` 直接附着到对应已登录标签页（或打开用户指定网址）；② 否则读取引擎 `config.env` 中用户在面板选定的常用站点 `OPENEDIT_EGO_AI_SITE`；③ 都未指定时再走默认 Google Flow / `LibTV`。
2. **现场探测 + 分平台编译提示词**：一律通过 `ego-browser` 读取实时页面 `snapshot` 操作网页（严禁写死易失效的固定 DOM 脚本）；填写提示词前，先按目标站点模型家族（`Veo` / `Seedance` / `Kling` / `Hailuo` / `Vidu` / `Runway` / 通用自然语言）经 `openedit prompt-craft lint` 洗净负向词与禁词再提交。
3. **人机交接与点数确认**：遇到账号登录、扫码、验证码或充值付款，立即通过 `handOff()` 交用户在 `ego` 窗口点完后再继续接管；大批量生成前先在页面核对扣费说明再提交。
4. **回流统一进剪辑轨**：网页下载的生成素材统一落入当前项目目录，先经 `openedit normalize-media`（转为 30fps 8-bit `yuv420p` CFR）并做关键帧防穿帮核查，再进入 `FilmCraft` / `EffectCraft` 编排合成。

0. **先路由范式再出图（严禁拿短剧锁帧法硬套产品片）**：开工先调 [AIGC 全片型工作流](../references/aigc-production-workflows.md) 与 `openedit prompt-craft route --genre <片型>` 定轨：
   - **连续叙事轨（短剧 / 漫剧 `continuity_first`）**：建 `cast-bible.json` 绑独立 `ref_*.jpg`（含群演兵种与时代服装转译），同场走尾帧接力（`I2V`）+ `openedit gflow lint --genre short_drama`；白模动作预演用 `openedit whitebox`。
   - **商业感官轨（美妆/食品/汽车 `motion_first` & 3C/奢品 `hybrid_precision`）**：**严禁每段先画分镜首帧再跑 `I2V`**（防死板）；流体/空镜走纯 **`T2V`**，产品交互/模特涂抹走资产 **`R2V`**（Flow `Ingredients`/Seedance `@Image`/HappyWan `reference`，图管外观文管运镜），仅密字包装特写与片尾 Hero 用 2K 母版+`I2V`/3D 或后段 `sam2`+`tracking` 回贴；过 `prompt-craft lint` 防 `Stiff I2V overlock`。
1. **视觉母版与中文包装 1:1 验真**：无密集汉字用 `nano2`/`nano3` 锁光影；中文品名改用 **`Qwen Image 3.0`** 或 **`Seedream 5.5`** 出 2K 母版，写明空场、真实比例、接触影与垂直倒影（见 [生图与编译规范](../references/prompt-compilation-craft.md)），必拼 **`text_crops_qa.jpg`** `1:1` 核字再入镜；派生单张正侧定妆（禁拼版），双人头纱 `1:1` 核穿帮再跑视频。核心资产与难镜可先 `autoGenerate: false`（0 积分）调 LibTV 高迭代 Skill 抽微控词，经本地三步清洗过 `lint` 后出图。
2. **资产用户确认与预算双门禁**：从零制片产出的**人物定妆、场景/环境与关键道具/产品资产**须先交用户看图确认无误，并查 `gflow credits` / `colab-3d usage` 报备预估费用；**两者均获拍板后再进第 2 阶段正式做片**。

### 第 2 阶段：并行三线资产制造（AI 实拍 + 真实五层声场 + 1:1 云端 3D）

| 资产线 | 核心工具链与必查守卫 | 实战防踩坑要领 |
|---|---|---|
| **A. AI 实拍 / B-roll 线** | `openedit gflow video --normalize` | **先超分无字原片再剪辑**：`colab-sr` 批量把无字原片超分至 4K 底库；LibTV 高定宽幅优选 **`HappyWan`**（`21:9 1080P@24fps`）拆 2 段 `15s` 并行（避开噪点重的 `MAGI-2`）。**原片必做全段物理核查**（含推门/落物交接禁只看 3 帧拼图，必要时跑 `audit --review-sheets` 或 `blooper-qc`，局部穿帮先 `vace inpaint`/`Wan 2.7`/`sam2` 修完再加字）；原片自带丝滑扫光则整段保留；滑轨/形变改用 **2K 静帧亚像素仿射缓推**（`PIL` `AFFINE`+`BICUBIC`，压轴全静态，禁 `zoompan` 阶梯抖动）；液体后段发糊裁前段配 `minterpolate` 慢放。防穿帮见 [AI 视频手册](../references/ai-video-prompting-and-appeal.md) |
| **B. 五层真实声场与配音红线** | `stock` / `sfx-search`（CC0）+ `separate` + 真人/`LibTV` 配音 | **禁用合成 DSP 怪音**，按“环境底噪 → 物理拟音 → 低通冲击（`<=180/550Hz`）→ `Demucs` 抽鼓造反差 → 返场”编排。**成片旁白严禁使用本机机械 TTS（Edge TTS / Piper `openedit voiceover` 等）**；须用真人或 `LibTV` `synthesize_speech`（如 `speech-2.8-hd`），保持 `1.0x` 原速并编排呼吸气口；无可用高表现力渠道先告知确认，绝不拿机械语音顶替。**第一人称声画表演二选一锁死**：走纯画外音（VO）时，人物全程做专注干活的纪实抓拍、禁长时间盯镜头摆拍或无声张嘴，且优先选自然口语化音色（禁电台播音腔）；走出镜口播则须做真同步对口型，严禁声画割裂“四不像” |
| **C. 1:1 3D 与插帧线** | `matting --backend birefnet` → `colab-3d shape` → 本机 `blender render-glb`（或云端 `colab-3d render`）→ `interpolate` | 见 [Colab 3D](../references/colab-3d.md) 与 [本机 Blender](../references/blender.md)：本机已装 Blender 5.2+ 时优先本机 `blender render-glb` / `overlays[].backend="blender"` 直渲 `.glb`；全片 3D 须共用同套 Poly Haven HDRI，合体态留未剖切 `IntactShell`；用云端渲染时**下载后立刻停机** |

### 第 3 阶段：后期高精度合成与零误差校准（FC + EC + HyperFrames）

1. **连续光学推镜与 GPU 着色器桥接**：
   - 淘汰黑屏硬切与生硬 2D 黑圆遮罩；用同主轨缩放比（如 `1.18x`）裁出 `vc_a*` / `vc_b*` 进 `EffectCraft` `velocity_cut`，前景配 `BiRefNet` `matte.mov` + `parallax_3d_scene`（含 `yuva444p12le` Alpha 叠层若走 FFmpeg 处理时需核对 `inspect` `alpha_overlay_warning`，严禁直进 8-bit `overlay` 压暗亮度）。
   - 用 `shader-fx transition` 跨色系/产品桥接时，先按统一 `1080p @ 30fps` 与一致色调预烘焙各段并精确裁重叠区，**邻片与过渡桥严禁再叠 `camera_motion` 或二次 `grading`**（`audit` 会检出 `shader_seam_mismatches`）；同色系压轴揭幕优先 `1.0s` 暖光晕 `burn`。
2. **动态文案、书法避让与字幕规范（`HyperFrames` + `captions`）**：
   - 商业大字与书法（`font_path` + `fonts` 双字体）用钟形曲线与极简苹果语法（`NotoSansSC-VF.ttf` + 底部浅灰免责注脚）；严格避让主体/瓶盖（`y <= 255px`）、斜向高光束及底部字幕区（`y >= 910px`），亮底产品卡**禁用左上角暗色圆角黑框**（改深色描边字口+投影）。
   - 旁白须全片审计**字速（`字/秒`）一致性**（不给孤立段落加“语速略快”）；默认配齐底部居中微投影无黑框 `captions[]`，`captions --strip-trailing-periods` 清句末「。」，整帧对齐且钳位至 `next_start - start - 0.03` 防撞车；由 `audit.caption_qc` 自动核查。
   - **必做 100px 坐标网格校对**：对**经过最终主轨缩放的成片抽帧叠加 `100px` 网格**读点位更新 SVG `<path>`/`<circle>` 并核对标签与当前居中零件一致，渲染前跑 `npx hyperframes check` 验证 0 错。HyperFrames 多叠层各自独立子目录，根 `index.html` 显式写 `data-width`/`height`/`fps` 挂载 `compositions/card.html` 且严禁在 GSAP 动画节点写 CSS `transform`（初态交 `tl.fromTo`）；调色方向待定时先用 `build --preview-times`（不 `--export`）快速出 4 格真实渲染对比图选定，慎用跨色域强 `match_reference` 防皮肤泛紫绿。
3. **主轨与母带校准**：微秒整数对齐防重叠，用 `openedit audio-master --preset streaming_aac` 按 `-14 LUFS` 与 **`-1.8 dBTP` AAC 重采样安全余量**出母带（输出 `.fcproj` + `timeline.otio` / `timeline.fcpxml`）。

### 第 4 阶段：分层视觉自检与资源归零交付

1. `openedit validate --plan <edit-plan.json>`（`0` 警告，`source_overlaps_count == 0`）。
2. 全分辨率 `build --preview-times ... --export ...`，拼览关键帧图 `review_grid.jpg` 目视核对 1:1 接缝、缩放同步与标签点位。
3. 终端验收：`ffmpeg -v error -xerror`（0 错）、`audio-master --measure-only`（`-14 LUFS`/`<= -1 dBTP`/0 削波）、`audit --contact-sheet --visual-qc --motion-review`、`reference`（`pacing_quarters_cpm` 波浪），以及 `openedit colab-3d status --live` / `colab-sr status --live` 核实 `Active assignments: 0`。
4. 写入 `剪辑交付.md` 与 `素材来源.md`（记清来源与 SHA-256），交用户连续视听终审。
