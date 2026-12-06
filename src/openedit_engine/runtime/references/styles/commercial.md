# 商业展示、产品与品牌宣传

适用于产品识别、功能展示、品牌情绪或传播目标主导的成片，具体全链路参数与标杆对照按需见 [产品宣传片实战](../product-promo.md)、[企业宣传片实战](../corporate-promo.md) 与 [商业案例库](../cases/commercial-cases.md)。

## 目标、片源与节奏文字

- **事实与素材边界**：区分真实功能演示、使用场景、包装细节与示意动画，产品/规格/数值按可核实资料处理，不靠剪辑暗示未证实效果，禁用他人实拍冒充甲方产品。
- **结构与阅读优先级**：首次识别与核心功能给足观看时长，不在关键卖点硬做无法阅读的闪片；本地字体通过 `captions[].font_path` 传入（缺品牌字库在交付中明示限制），关键信息可读性永远高于装饰。

## 动效层推荐组合

按 [动效层默认考虑](../../guides/planning.md#动效层默认考虑) 逐段选型（参数见 [动效配方库](../recipes.md)）：
- **开场**：`cinematic_bars` + `title_card` / `kinetic_ui_title`（快切切点配 `beat_flash`）；
- **章节与卖点**：品牌色 `chapter_opener`（`minimal`）+ `keyword_callout` 一词一镜 + HyperFrames `kpi_counter_banner` / `kpi_bar_chart`（原画已含大字时不重叠字）；
- **转场与收尾**：品牌色 `wipe_transition` 或 `whip_transition` / `velocity_cut`；落 LOGO 标版前配一记 `beat_flash`，标版保持纯净只留口号。

## 硬件概念商业片与纯 UI 产品发布实战纪律（卡拍 LUT + OpenMotion / HyperFrames 模板）

1. **硬件概念片**：文档明示虚构参数边界，依 `music-structure` 对齐 BPM，统一单一 `33×33×33` `.cube` 电影 LUT（`ACES`/`AgX`）收束多源微距色温，配透明数据叠层与程序声效收口。
2. **纯 UI 产品发布短片（OpenMotion MCP / HyperFrames WebGL 模板）**：渲染 WebGL 着色器 HTML 模板（流体折射、微光玻璃）时**必须启用 `--browser-gpu`**；远程模板目录拉取断连（`ECONNRESET`）时先预热缓存再批量改编。
3. **浅色高调 UI 在 `visual_qc` 中的判读原则**：纯白/浅灰底色（如 `#fbfefd`）可能触发面向实拍的 `highlight_clip_ratio` 过曝提醒（`35–51%`），**严禁为凑数值压暗品牌底色**，改以严格解码、`audio_qc` 全绿与逐帧目视清晰度放行。

## 奢品与国潮作品集商业大片实战规范（GPU 光学转场 × 手写书法交互 × 同步电影字幕）

面向酒类/非遗/高定礼盒商业片的核心铁律（`玄金游龙 × 东方高定` 基线见 [商业案例库](../cases/commercial-cases.md)）：

1. **原片自带扫光禁碎切叠缩放**：AI 或实拍微距自带丝滑扫光时整段保留，严禁同景别拆刀并叠 `camera_motion` 制造机械抽动。
2. **GPU 光学着色器无缝桥接（淘汰断黑与模糊甩镜）**：先按统一 `1080p @ 30fps` 与微调色调预烘焙各段再送 `openedit shader-fx transition`（**邻片不再叠二次 `camera_motion` / `grading` 防端点跳变**）：暗部→英雄全貌用 `luma_highlight`、斜光束跨色用 `organic_diagonal_wipe`、同暖调延展用 `burn`、包装↔倒酒↔合照用 `crystal_prism_dissolve`；换景音乐下潜 `1.5–2 dB` 接低频重锤，禁整轨断气静音。
3. **双字体毛笔书法避让排版（`HyperFrames`）**：`font_path` 挂行楷 + `overlays[].fonts` 挂衬线中宋与朱印（`#B52822`），配 `clip-path` 毛笔擦除；抽帧避让 **瓶盖顶（`y <= 255px`）、底部字幕区（`y < 880px`）与斜向高光炫光束**。
4. **同步底部电影字幕**：商业旁白段默认配齐居中无边框微投影 `captions[]`（`kind: "graphic"`, `size: 34`, `border: false`, `shadow: true`, `position: [960, 992]`，整帧对齐间隔 `>= 1` 帧），配 `captions --strip-trailing-periods` 清光句末「。」，仅纯拟音感官高潮段留白无字。

## 时尚穿搭与镜面穿镜特效商业片实战纪律

1. **简单原子素片可 AI 抽卡，复杂高级视效必先拆层手搓**：单人纯走步换装、静止棚拍空镜等简单原子素材可交给 AI 生成；但**穿镜入画、对称倒影、前景遮挡擦除、残影分身与光学玻璃折射**这类客户付费购买的高级商业特效，严禁整段丢给视频大模型抽卡代工——第一步必须先拆后期图层，直接调用内置代码能力手搓合成（`portal_mirror_composite` 穿镜双区融合、`ghost_clone_echo` 残影分身、`match_cut_mask_wipe` 遮挡匹配擦除，以及 GPU `god_rays` 丁达尔光束、`glass_refraction` 长虹玻璃折射、`anamorphic_whip` 宽银幕光斑甩镜）。
2. **已有 AI 局部穿帮优先后期挽救**：若源片已出现水波纹、玻璃残留或背景细道具淡出，优先用 EffectCraft 内框无残影空镜底板 + GPU `MatAnyone 2`（出镜段用倒序传播保脚靴完整）救活，禁用硬垂直黑条截断人物。
3. **双区玻璃融合与超细微粒子**：穿镜接触期拆为 `Actor_Outside`（`14px` 柔羽反选切面）+ `Actor_InsideGlass`（严格内框蒙版 + 轻微冷青 `Tint`/柔焦/向内景深缩放）+ 相向倒影 + `Glass_Sheen`（对应 `portal_mirror_composite` 底层工程结构），配合 `0.6–1.5px` 超细冰银星尘（`Screen`、`<=0.30s` 速散，禁大圆光斑滞留深色衣物）。
4. **消失背景细道具的正片叠底追踪补回**：从同机位清晰帧提取中性灰白归一化 `Multiply` 底板，静止段直接渐入，运镜倾斜/推近段用结构特征 `estimateAffinePartial2D` 同步仿射跟踪。
5. **白棚极简风贴纸审美与多方案先审后合**：冷白/低奢服装片严禁高饱和粗白边卡通贴纸，优先匹配场景材质（如 `frosted_glass_tag` 毛玻璃 + 服装同色系色点，深色特写切暗色毛玻璃），先在实拍真帧出 3–4 套风格小样给甲方定稿再进 4K 合片。
6. **先洁净底片 4K 超分、再原生 4K 排版与白墙水印护影**：Colab 4K 超分必须吃无贴纸/无片尾字干净底片；片尾大字、毛玻璃卡片与循环透明水印（`yuva444p12le`）均在 4K 原生叠加，细白手写水印在白棚底加轻柔中性暗影保可读性并让片尾标题避开水印高度。

## 声音与来源收口

保留说明真实体验的声音（设计音效不冒充实测性能）；[`openedit audio-master --preset streaming_aac`](../capabilities.md#audio-master) 统一响度，[`openedit auto-reframe`](../capabilities.md#auto-reframe) 适配横竖屏；第三方素材与商用字体必须核查许可并留 `.provenance.json`。深入实施按题材跳转 [产品宣传片实战](../product-promo.md)、[企业宣传片实战](../corporate-promo.md)、[发布片编排](../launch-choreography.md) 或 [商业案例库](../cases/commercial-cases.md)。
