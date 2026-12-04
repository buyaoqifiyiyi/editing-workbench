# 全链路视频制片指南（策划 → AI 资产/实拍 → 云端 3D 棚拍 → 后期精剪与交付）

本指南面向**从零制作或仅有少量图片/片段**的商业产品片、品牌广告、企业宣传片与混剪大片，串联工作台全部能力（`stock` + `gflow` + `colab-3d` + `colab-sr` + `matting` + `interpolate` + `separate` + `FilmCraft` + `EffectCraft` + `HyperFrames`）。若用户已交齐全部成片实拍素材、只做剪辑，优先沿用 [剪辑创作决策层](planning.md) 与 [开源剪辑步骤](editing.md)。

> **核心分流与费用守卫**：全链路涉及调用 `gflow`（消耗 Google Flow Veo 积分）或 `colab-3d` / `colab-sr`（消耗 Google Colab GPU 算力点数）时，**必须先查询余额并向用户报备方案/预估开销、取得明确授权后再开机生成**；所有云端长耗时渲染**先出静帧预审看图过关再全渲**，下载后**立刻关机停实例**。

---

## 五阶段端到端标准流

### 第 0 阶段：同款拆解与制片简报（Brief + BPM 定调）

1. **拉片看同款与量化对照**：用 `openedit reference --detector pyscenedetect` 拆解 1–3 条标杆成片，读出 `editing_rhythm`（`ASL`、`pacing_quarters_cpm` 快慢波浪、`dominant_palette_hex` 与明暗极性）并结合 [产品宣传片与 3C 硬件实战](../references/product-promo.md) / [企业宣传片实战](../references/corporate-promo.md) / [短剧全流程实战](../references/short-drama.md) 定出 4 幕结构与世界观色调（如 80%+ `#EEECF0` 无边界白棚 + 中段短暗部微距反差）。
2. **先定音再定画面**：先用 `openedit stock` 检入 **CC0 / CC-BY** 音乐与物理拟音，跑 `music-structure` 测出 `BPM`、下行拍与 Drop 位置；音乐未锁定前绝不盲剪节奏。

### 第 1 阶段：母版锁相与预算门禁（防多镜漂移）

1. **单项目统一视觉母版图与中文包装生图分流**：
   - 当主体包装不含密集汉字、仅做空镜或光影氛围扩展时，可在 `openedit gflow image`（`nano2`）同一云端项目出基准图锁定光影（不耗 Veo 积分）；
   - **中文包装文字高精度场景**：Flow `nano2` 易在复杂小号汉字包装上丢笔画/错字；当主角包装含明确中文品名/规格时，应优先选用对中文小字还原度更高的 2K 生图渠道（如已连入本地的 `rhTV` MCP `Seedream 5.5`）产出 2K 关键帧，再交由 Flow（`veo-lite` / `omni-1.2`）专注做图生视频（`i2v`）；
   - **实景写实四约束与 1:1 汉字验真**：生图提示词须同时写清**空场无人（避免串镜路人）、与周边杯盘/道具匹配真实物理尺寸、真实接触阴影与桌面/水台垂直倒影、环境光温统一**；出图后必须抽拼 **1:1 包装汉字裁切质检图（`text_crops_qa.jpg`）** 逐字核对后方可进入视频生成。若客户提供的原始实景背景明显拉低商业质感或用户转向作品集/高定要求，主动建议升级为玄黑石台/棚拍极简奢品光影场景，不强行迁就廉价底图。
2. **明确费用预算与授权**：通过 `openedit gflow credits` 与 `openedit colab-3d usage` 核查余额，向用户列清拟消耗的 Flow 积分、Colab GPU 选型（`L4` / `T4` / `A100`）及免费 CC0 音效计划，确认后再进入第 2 阶段。

### 第 2 阶段：并行三线资产制造（AI 实拍 + 真实五层声场 + 1:1 云端 3D）

| 资产线 | 核心工具链与必查守卫 | 实战防踩坑要领 |
|---|---|---|
| **A. AI 实拍 / B-roll 线** | `openedit gflow video --normalize`（`veo-lite` / `omni-1.2`） | **必须先对生成的原片抽密集接触表**，核对 AI 自带的光流开合盖、推拉过渡或末段穿帮：原片自带顺滑扫光/过渡时整段保留（严禁同机位碎切叠缩放造成机械抽动）；若包装镜头中段出现滑轨/畸变穿帮，改用 **已验真 2K 静帧超采样亚像素 `zoompan`（先缩放到 `3840x2160` 再微推至 `1920x1080`，`x` 严控在 `(iw-iw/zoom)*...` 内防越界与微抖）**；若液体/倒酒后半段发雾发糊，仅裁干净前段并用 `setpts` + `minterpolate=fps=30:mi_mode=blend` 顺滑慢放（兼顾液体无畸变与 `audit` 零冻屏警告），提示词物理防穿帮、跨模型写法与夹帧救片细则见 [AI 视频提示词防穿帮与成片吸引力实战手册](../references/ai-video-prompting-and-appeal.md) |
| **B. 五层真实声场线** | `stock`（Openverse/Freesound CC0 拟音与环境底噪） + `separate`（Demucs 四分轨） | **禁用廉价合成 DSP `whoosh` / `glitch` 怪音**。按“环境底噪 → 陶瓷/按压物理拟音 → 低通压低的高冲击/低音（`<= 180Hz`/`550Hz`）→ `Demucs` 抽空鼓点/贝斯造真空降噪反差 → 完整返场”编排 |
| **C. 1:1 云端 3D 与插帧线** | `matting --backend birefnet`（透明单主体图）→ `openedit colab-3d shape`（`Hunyuan3D-2mini` 1:1 `.glb`）→ `colab-3d render --mode preview` 验真 → `colab-3d render` 全渲 → 本机 `interpolate`（Vulkan RIFE 2x） | 见 [Colab 云端 3D 指南](../references/colab-3d.md)：**全部 3D 镜头（如爆炸拆解与硬件微距）必须共用同一套 Poly Haven CC0 棚拍 HDRI 照明与合成曲线**；合体态优先使用无缝整壳防止剖切线穿帮；**Render 完毕下载后立刻停机并核实 `No active sessions`** |

### 第 3 阶段：后期高精度合成与零误差校准（FC + EC + HyperFrames）

1. **连续光学推镜与视差切片（`EffectCraft`）**：
   - 遇到白棚实拍 → 3D 暗棚拆解 → 3D 微距微粒，**彻底淘汰黑屏硬切与生硬 2D 黑圆遮罩**；
   - 按主轨完全一致的缩放比（如 `1.18x cover`）预先裁出前后镜头的 `vc_a*` / `vc_b*` 同步区间送入 `velocity_cut`，实现尺度与动势 100% 对齐的光学钻入；前景人物/产品配 `BiRefNet` `matte.mov` + `parallax_3d_scene`。
   - **GPU 着色器无接缝桥接与避坑**：使用 `shader-fx transition` 连接跨产品/跨色调镜头时，务必先按统一 `1080p @ 30fps` 与一致色调预烘焙各主段并精确截取末/首重叠区间渲染过渡桥；主段与过渡桥片段**严禁再单独叠加 `camera_motion` 缩放或二次 `grading`**，否则入出接点必现微小跳帧或色差（`audit` 会主动检出 `shader_seam_mismatches`）。
2. **动态文案、降噪声波环、手写书法与安全区校准（`HyperFrames` + 字幕）**：
   - 使用钟形缓动曲线、苹果语法或 `font_path` + `fonts` 双字体手写书法排版；所有叠层排版需严格避让主产品（如紧构图瓶盖顶 `y <= 255px`）、斜向高光炫光束及底部字幕安全区（`y >= 910px`），渲染后抽全分辨率预览帧目视复核文字清晰度与对比度；有商业旁白时默认补齐居中微投影无边框底部 `captions[]`（整帧对齐并留 `>= 1` 帧间隔）。
   - 使用钟形缓动曲线与极简苹果语法（`NotoSansSC-VF.ttf` + `GSAP` + 底部浅灰免责注脚），让字画随镜头呼吸；
   - **必做 100px 坐标网格校对**：对**经过最终主轨缩放（如 `1.18x`）的渲染成片抽帧叠加 `100px` 坐标网格**，看图直读点位更新 SVG `<path>` / `<circle>`，并逐一核对**文字标签名称是否对应画面当前居中的真实零件**（如芯片 / 钕磁环 / 铜音圈 / 镀钛振膜）；渲染前跑 `npx hyperframes check` 验证 0 报错。
3. **主轨时间轴与可精修工程（`FilmCraft`）**：
   - 用严格微秒整数对齐入出点防止源重叠，先用 `audio-master` 混母带对齐 `-14 LUFS`，通过 `edit-plan.json` 输出可由桌面端打开微调的 `.fcproj` 工程以及 `timeline.otio` / `timeline.fcpxml`。

### 第 4 阶段：分层视觉自检与资源归零交付

1. `openedit validate --plan <edit-plan.json>`（`0` 警告，`source_overlaps_count == 0`）。
2. 全分辨率 `openedit build --preview-times ... --export ... --export-otio ... --export-fcpxml ...`，把所有关键接点预览帧拼成总览审片大图（`review_grid.jpg`），直接看图检查 1:1 外壳接缝、推镜同步性与引导线落点。
3. 跑通终端质检闭环：`ffmpeg -v error -xerror`（0 错）、`audio-master --measure-only`（`-14 LUFS` / `<= -1 dBTP` / `0` 削波）、`audit --contact-sheet --visual-qc --motion-review`、`reference`（确认四分位 `pacing_quarters_cpm` 呈真实呼吸波浪），以及 **`openedit colab-3d status --live` 确认云端会话数为 0**。
4. 同步写入 `剪辑交付.md`（写清已验证技术数据与待人工连续看片确认项）与 `素材来源.md`（完整记录 CC0 / CC-BY / Flow / Colab / Hunyuan3D / Poly Haven 来源与 SHA-256 凭据）。
