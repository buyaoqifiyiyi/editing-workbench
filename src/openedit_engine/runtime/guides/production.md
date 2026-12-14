# 全链路视频制片指南（策划 → AI 资产/实拍 → 云端 3D 棚拍 → 后期精剪与交付）

本指南面向**从零制作或仅有少量素材**的商业产品片、品牌广告、企业宣传片与混剪大片，串联 `stock` + `gflow` + `colab-3d` + `colab-sr` + `matting` + `interpolate` + `separate` + `FilmCraft` + `EffectCraft` + `HyperFrames`。已有完整实拍只做剪辑时，沿用 [剪辑创作决策层](planning.md) 与 [开源剪辑步骤](editing.md)。

> **核心分流与费用守卫**：调用 `gflow`（Flow 积分）或 `colab-3d` / `colab-sr`（Colab GPU 算力）前，**必须查余额并向用户报备方案/预估开销、取得授权后再生成**；云端渲染先出静帧过关再全渲，下载后**立刻停机并核实 `Active assignments: 0`**。

---

## 五阶段端到端标准流

### 第 0 阶段：LibTV 免费策划、独立改编与同款定调（Brief + BPM 定调）

1. **导演二次加工（Director's Pass）+ LibTV 0 积分免费策划**：剧本只是故事骨架，严禁照本宣科直拍——进分镜前先产出《视听二次加工》明确动作替代直白台词、包袱节拍与留白停顿。接入 `LibTV` 时无论起盘或已有剧本都先 `search_skill_templates` + **`autoGenerate: false`** 调 `run_agent` 作压力测试后独立改编再落地。
2. **拉片对照**：`openedit reference --detector pyscenedetect` 拆 1–3 条标杆成片读 `editing_rhythm`（`ASL`、`pacing_quarters_cpm`、`dominant_palette_hex`），结合 [产品宣传片](../references/product-promo.md) / [企业宣传片](../references/corporate-promo.md) / [短剧全流程](../references/short-drama.md) 与 [剧本写作](../references/screenwriting-craft.md) / [分镜调度](../references/storyboard-blocking-camera.md) 定调（案例见 [商业案例归档](../references/cases/commercial-cases.md)）。
3. **先定音再定画（优先原创配乐）**：优先用 `openedit music-gen`（MIT `ACE-Step 1.5` 本机/Colab 原创高审美配乐）+ `music-gen score` 贴合 `emotion_curve` 定各幕 BPM 与留白，辅以 `stock`（CC0/CC-BY 拟音）与 `music-structure` 抓下行拍。

### 第 1 阶段：母版锁相与预算门禁（防多镜漂移）

0. **原图核查 + `cast-bible.json` 群演定妆 + `gflow lint`**：先 `ffprobe` 核验原图，严禁糊图直入 `i2v` 或静态假推拉；连续剧与多角色/非人题材须建 `cast-bible.json` 并为配角与**群演兵种**绑定独立 `ref_*.jpg`（禁纯靠文字硬写），跑 `openedit gflow lint` 清粉红大象负面词污染后再抽片；需白模动作母版或纯几何预演控制片时，优先用 `openedit whitebox`（`analyze`/`mannequin-prompt`/`assemble` 或 `scaffold`/`probe`/`render`，见 [白模与白盒预演](../references/whitebox-mannequin.md)）。
1. **视觉母版与中文包装生图分流**：
   - 无密集汉字包装时，用 `openedit gflow image`（`nano2`）在同一项目锁光影；含明确中文品名/规格时，改用对汉字还原度更高的 2K 生图渠道（如本地 `rhTV` MCP `Seedream 5.5`）出关键帧，再交 Flow（`veo-lite` / `omni-1.2`）专注 `i2v`。
   - **实景写实四约束与 1:1 汉字验真**：生图提示词写明空场无人、真实道具比例、接触阴影与桌面/水台垂直倒影、统一光温（写法与渠道边界见 [生图与编译规范](../references/prompt-compilation-craft.md)）；出图必拼 **1:1 包装汉字裁切图（`text_crops_qa.jpg`）** 逐字核对再进视频生成。人物/婚纱类生图由源照派生独立单张正/侧面定妆（禁拼版三视图防分屏框渗入），双人含头纱锚点对齐目标画幅（如 `21:9`）并做 `1:1` 头部放大严查零穿帮再跑视频。客户底图明显拉低质感或做作品集高定时，主动建议升级为极简高定棚拍场景。
2. **费用预算与授权**：查 `openedit gflow credits` 与 `openedit colab-3d usage`，列清 Flow 积分、Colab GPU 选型与免费音效计划后再进第 2 阶段。

### 第 2 阶段：并行三线资产制造（AI 实拍 + 真实五层声场 + 1:1 云端 3D）

| 资产线 | 核心工具链与必查守卫 | 实战防踩坑要领 |
|---|---|---|
| **A. AI 实拍 / B-roll 线** | `openedit gflow video --normalize` | **先超分无字原片再剪辑（禁超分已烧字成品）**：用 `colab-sr` 前置将选中无字原片批量超分成 4K 干净底库；接入 LibTV 生镜时，高定商业大片优先 **`HappyWan`（`happywan` · 原生 `21:9 1080P @ 24fps`）** 拆 2 段 `15s` 并行、`create_node(nodeType="video", intent="reference", run=true)` 异步提交并设定时唤醒（避开同步 3 分钟超时与暗部噪点重的 `MAGI-2`）。**AI 原片必抽至片尾全段密集表**（禁只看前 1.5s），原片自带丝滑扫光/过渡则整段保留（禁同机位碎切叠缩放抽动）；滑轨/形变穿帮改用**已验真 2K 静帧浮点亚像素仿射缓推**（`PIL` `AFFINE`+`BICUBIC`，压轴用 100% 静态帧，避开 FFmpeg `zoompan` 1px 阶梯微抖）；液体后半段发糊则裁前段配 `minterpolate` 慢放。提示词防穿帮与 REV-15 救片见 [AI 视频提示词手册](../references/ai-video-prompting-and-appeal.md) |
| **B. 五层真实声场与配音红线** | `stock` / `sfx-search`（CC0）+ `separate` + 真人/`LibTV` 配音 | **禁用合成 DSP 怪音**，按“环境底噪 → 物理拟音 → 低通冲击（`<=180/550Hz`）→ `Demucs` 抽鼓造反差 → 返场”编排。**成片旁白严禁使用本机机械 TTS（Edge TTS / Piper `openedit voiceover` 等）**；须用真人或 `LibTV` `synthesize_speech`（如 `speech-2.8-hd`），保持 `1.0x` 原速并编排呼吸气口；无可用高表现力渠道先告知确认，绝不拿机械语音顶替 |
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
