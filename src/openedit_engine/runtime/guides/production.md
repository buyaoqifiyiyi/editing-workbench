# 全链路视频制片指南（策划 → AI 资产/实拍 → 云端 3D 棚拍 → 后期精剪与交付）

本指南面向**从零制作或仅有少量素材**的商业产品片、品牌广告、企业宣传片与混剪大片，串联 `stock` + `gflow` + `colab-3d` + `colab-sr` + `matting` + `interpolate` + `separate` + `FilmCraft` + `EffectCraft` + `HyperFrames`。已有完整实拍只做剪辑时，沿用 [剪辑创作决策层](planning.md) 与 [开源剪辑步骤](editing.md)。

> **核心分流与费用守卫**：调用 `gflow`（Flow 积分）或 `colab-3d` / `colab-sr`（Colab GPU 算力）前，**必须查余额并向用户报备方案/预估开销、取得授权后再生成**；云端渲染先出静帧过关再全渲，下载后**立刻停机并核实 `Active assignments: 0`**。

---

## 五阶段端到端标准流

### 第 0 阶段：LibTV 免费策划、独立改编与同款定调（Brief + BPM 定调）

1. **LibTV Skill + Agent 免费策划与独立判断（0 积分，从零制片默认起步）**：若当前环境已接入 `LibTV` MCP，从零策划产品片、广告、宣传片或短剧前，先调用 `search_skill_templates` 找到匹配片型的策划 Skill（如《产品TVC广告》），新建项目并以 **`autoGenerate: false`（0 积分纯文字策划，严禁开启自动生图/生视频扣费）** 调 `run_agent` 产出四幕结构、情绪曲线、口播草案、分镜提示词与音效思路；**严禁盲目照搬 LibTV 原稿**，必须结合实际素材现状、产品事实纠错（修正原图错字/重复词）、合规与品牌边界（去店名、真瓶身抠图防 AI 改字）、实测 BGM 拍点、自然语速与画幅观感做独立判断和二次改编后再落地（未接入 `LibTV` 时直接本机策划）。
2. **拉片量化对照**：用 `openedit reference --detector pyscenedetect` 拆 1–3 条标杆成片读出 `editing_rhythm`（`ASL`、`pacing_quarters_cpm`、`dominant_palette_hex`），结合 [产品宣传片实战](../references/product-promo.md) / [企业宣传片实战](../references/corporate-promo.md) / [短剧全流程](../references/short-drama.md) 与 [剧本写作](../references/screenwriting-craft.md) / [分镜调度](../references/storyboard-blocking-camera.md) 定结构、色调与机位（过往实测标杆见 [商业案例归档](../references/cases/commercial-cases.md)）。
3. **先定音再定画**：用 `openedit stock` 检入 **CC0 / CC-BY** 音乐与物理拟音，跑 `music-structure` 定 `BPM`、下行拍与 Drop。

### 第 1 阶段：母版锁相与预算门禁（防多镜漂移）

1. **视觉母版与中文包装生图分流**：
   - 无密集汉字包装时，用 `openedit gflow image`（`nano2`）在同一项目锁光影；含明确中文品名/规格时，改用对汉字还原度更高的 2K 生图渠道（如本地 `rhTV` MCP `Seedream 5.5`）出关键帧，再交 Flow（`veo-lite` / `omni-1.2`）专注 `i2v`。
   - **实景写实四约束与 1:1 汉字验真**：生图提示词写明空场无人、真实道具比例、接触阴影与桌面/水台垂直倒影、统一光温（写法与渠道边界见 [生图与编译规范](../references/prompt-compilation-craft.md)）；出图必拼 **1:1 包装汉字裁切图（`text_crops_qa.jpg`）** 逐字核对再进视频生成。客户底图明显拉低质感或做作品集高定时，主动建议升级为极简高定棚拍场景。
2. **费用预算与授权**：查 `openedit gflow credits` 与 `openedit colab-3d usage`，列清 Flow 积分、Colab GPU 选型与免费音效计划后再进第 2 阶段。

### 第 2 阶段：并行三线资产制造（AI 实拍 + 真实五层声场 + 1:1 云端 3D）

| 资产线 | 核心工具链与必查守卫 | 实战防踩坑要领 |
|---|---|---|
| **A. AI 实拍 / B-roll 线** | `openedit gflow video --normalize` | **先超分无字原片再剪辑（禁超分已烧字成品）**：用 `colab-sr` 前置将选中无字原片批量超分成 4K 干净底库；**AI 原片必抽至片尾全段密集表**（禁只看前 1.5s），原片自带丝滑扫光/过渡则整段保留（禁同机位碎切叠缩放抽动）；滑轨/形变穿帮改用**已验真 2K 静帧浮点亚像素仿射缓推**（`PIL` `AFFINE`+`BICUBIC`，压轴用 100% 静态帧，避开 FFmpeg `zoompan` 1px 阶梯微抖）；液体后半段发糊则裁前段配 `minterpolate` 慢放。提示词防穿帮与 REV-15 救片见 [AI 视频提示词手册](../references/ai-video-prompting-and-appeal.md) |
| **B. 五层真实声场与配音红线** | `stock` / `sfx-search`（CC0）+ `separate` + 真人/`LibTV` 配音 | **禁用廉价合成 DSP `whoosh` / `glitch` 怪音**。按“环境底噪 → 陶瓷/触碰物理拟音 → 低通冲击/低音（`<= 180Hz`/`550Hz`）→ `Demucs` 抽空鼓点造真空反差 → 完整返场”编排。**成片旁白严禁使用本机机械 TTS（Edge TTS / Piper `openedit voiceover` 等）**（缺情绪、错断句、无气口）；正式旁白须采用真人录音或已接入的高表现力配音渠道（如 `LibTV` `synthesize_speech` 搭 `speech-2.8-hd` 等），保持 `1.0x` 自然语速并按句意和切镜编排呼吸气口；无可用高表现力渠道须先告知用户确认，绝不静默用机械语音顶替 |
| **C. 1:1 3D 与插帧线** | `matting --backend birefnet` → `colab-3d shape` → 本机 `blender render-glb`（或云端 `colab-3d render`）→ `interpolate` | 见 [Colab 3D](../references/colab-3d.md) 与 [本机 Blender](../references/blender.md)：本机已装 Blender 5.2+ 时优先本机 `blender render-glb` / `overlays[].backend="blender"` 直渲 `.glb`；全片 3D 须共用同套 Poly Haven HDRI，合体态留未剖切 `IntactShell`；用云端渲染时**下载后立刻停机** |

### 第 3 阶段：后期高精度合成与零误差校准（FC + EC + HyperFrames）

1. **连续光学推镜与 GPU 着色器桥接**：
   - 淘汰黑屏硬切与生硬 2D 黑圆遮罩；用同主轨缩放比（如 `1.18x`）裁出 `vc_a*` / `vc_b*` 进 `EffectCraft` `velocity_cut`，前景配 `BiRefNet` `matte.mov` + `parallax_3d_scene`（含 `yuva444p12le` Alpha 叠层若走 FFmpeg 处理时需核对 `inspect` `alpha_overlay_warning`，严禁直进 8-bit `overlay` 压暗亮度）。
   - 用 `shader-fx transition` 跨色系/产品桥接时，先按统一 `1080p @ 30fps` 与一致色调预烘焙各段并精确裁重叠区，**邻片与过渡桥严禁再叠 `camera_motion` 或二次 `grading`**（`audit` 会检出 `shader_seam_mismatches`）；同色系压轴揭幕优先 `1.0s` 暖光晕 `burn`。
2. **动态文案、书法避让与字幕规范（`HyperFrames` + `captions`）**：
   - 商业大字与书法（`font_path` + `fonts` 双字体）用钟形曲线与极简苹果语法（`NotoSansSC-VF.ttf` + 底部浅灰免责注脚）；严格避让主体/瓶盖（`y <= 255px`）、斜向高光束及底部字幕区（`y >= 910px`），亮底产品卡**禁用左上角暗色圆角黑框**（改深色描边字口+投影）。
   - 正式旁白须用真人或高表现力配音（禁本机机械 TTS）并按句意与切点编排呼吸气口；旁白须全片审计**字速（`字/秒`）一致性**（不给孤立段落加“语速略快”）；默认配齐底部居中微投影无黑框 `captions[]`，运行 `captions --strip-trailing-periods` 清光句末「。」，整帧对齐且钳位时长至 `next_start - start - 0.03` 防撞车；交付后由 `audit.caption_qc` 自动核查碰撞与句号。
   - **必做 100px 坐标网格校对**：对**经过最终主轨缩放的成片抽帧叠加 `100px` 网格**读点位更新 SVG `<path>`/`<circle>` 并核对标签与当前居中零件一致，渲染前跑 `npx hyperframes check` 验证 0 错。
3. **主轨与母带校准**：微秒整数对齐防重叠，用 `openedit audio-master --preset streaming_aac` 按 `-14 LUFS` 与 **`-1.8 dBTP` AAC 重采样安全余量**出母带（输出 `.fcproj` + `timeline.otio` / `timeline.fcpxml`）。

### 第 4 阶段：分层视觉自检与资源归零交付

1. `openedit validate --plan <edit-plan.json>`（`0` 警告，`source_overlaps_count == 0`）。
2. 全分辨率 `build --preview-times ... --export ...`，拼览关键帧图 `review_grid.jpg` 目视核对 1:1 接缝、缩放同步与标签点位。
3. 终端闭环验收：`ffmpeg -v error -xerror`（0 错）、`audio-master --measure-only`（`-14 LUFS` / `<= -1 dBTP` / `0` 削波）、`audit --contact-sheet --visual-qc --motion-review`（含 `caption_qc` / `ai_residue_qc` / `12fps` `motion_qc` 与 `1s/12帧` `review_sheets/sec_NNN.jpg`）、`reference`（确认 `pacing_quarters_cpm` 呈呼吸波浪），以及 **`openedit colab-3d status --live` 与 `openedit colab-sr status --live` 核实云端 `Active assignments: 0`**。
4. 同步写入 `剪辑交付.md` 与 `素材来源.md`（完整记录 CC0 / Flow / Colab / Poly Haven 来源与 SHA-256），由用户完成连续视听终审。
