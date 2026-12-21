---
name: editing-planner
description: 贯穿选段、表达主张、声画组织、镜头连接、技法取舍与短段修订的纯开源剪辑创作决策层。开工只读与当前题材匹配的 1–2 篇专题，局部修改只重审受影响部分。
---

# 剪辑创作决策层

本层把实际素材转化为有依据的创作决定，[开源剪辑步骤](editing.md) 将这些决定映射到 **OpenEdit Engine** 的纯开源可编辑操作。对用户保持简短方向与关键取舍；详细源时码、连接依据、取舍和修订留在项目分析、`creative-brief.json`、`notes` 或 `剪辑交付.md`，不要求用户审核逐镜头表。

## 纯开源后端职责分工

OpenEdit Engine 采用纯开源多核协同架构，无商业版分辨率、时长或密文草稿限制：

- **FilmCraft（主剪辑 / 调色 / 字幕 / 导出）**：多轨 V/A 时间轴、转场、变速/倒放、Lumetri 曲线/色轮/HSL/LUT、26 混合模式、多色重点词高亮、图形/烧录字幕、OTIO/FCPXML 交换与编码导出，产出可微调的明文 `.fcproj` 工程。
- **EffectCraft / HyperFrames（动效与透明叠层）**：所有成片默认设计动效与视觉层次，按片型克制选型：商业宣传、口播、平面 MG 用 EffectCraft `overlays[]`（22 套配方）或 HyperFrames（**14 套**离线配方 + `hyperframes-catalog` 448+ 组件/自定义 `overlays[].html`）输出 **ProRes 4444 RGBA (.mov, `yuva444p12le`)**；影视叙事、抒情 MV、剧情短片禁用硬边框/玻璃卡/英文角标 UI 盒，改用 **FilmCraft 大羽化蒙版（`feather 120–180px`）+ GPU Shader 转场 + 极轻 `halation_bloom` + 无框文字与 `cinematic_bars`**。
- **FFmpeg 与离线 AI（按需白名单）**：仅按创作问题调用 `inspect`、`reference`、`normalize-media`、`mesh-avatar`、`manim`、`sam2`（任意物体蒙版追踪）、`music-gen`（MIT 原创配乐）、`music-structure`、`shot-search`、`motion-analyze`、`sfx`/`sfx-search`、`interpolate`、`depth`、`shader-fx`、`auto-cut`/`rough-cut`/`auto-reframe`、`matting`、`audio-master`、`beats`/`beat-apply`、`ducking`、`transcribe [--align --diarize]`、`separate`、`denoise-audio`（DeepFilterNet 神经降噪）、`tracking`、`layout-tracks` 与 `audit`；轮廓清楚的人物关键镜先试 `matting` 查 `dropout_warning`。独立特效/调色/音频任务不强建主轴。
- **简单素片可抽卡、复杂视效必手搓**：单人走步、纯棚空镜等简单原子素片可由 AI 生成补齐；凡涉及**镜面/门框穿镜、对称倒影、前景遮挡擦除、残影分身与高级光学转场**，严禁指望 AI 整段抽卡代工，第一步必须拆后期图层，优先用 `EffectCraft`（含 `portal_mirror_composite`/`ghost_clone_echo`/`match_cut_mask_wipe` 等 22 套配方）、`FilmCraft`、`shader-fx`（`god_rays`/`glass_refraction`/`anamorphic_whip`）或 `HyperFrames`/`Blender` 实做。

## 片型与专题按需路由（开工只读 1–2 篇）

| 当前片型 / 场景 | 必读主指南（选 1 篇） | 按需加读（最多 1 篇） | 历史标杆案例（仅检索参考） |
|---|---|---|---|
| **3C 硬件 / 产品商业片** | [产品宣传片实战](../references/product-promo.md) | [发布片编排](../references/launch-choreography.md) | [商业片案例](../references/cases/commercial-cases.md) |
| **企业 / 工厂 / 消费品牌片** | [企业宣传片实战](../references/corporate-promo.md) | [商业展示规范](../references/styles/commercial.md) | [企宣案例](../references/cases/corporate-cases.md) |
| **精品口播 / 知识解说** | [讲解与解说](../references/styles/explainer.md) | [半调拼贴 B-roll](../references/collage-broll.md) | [创作案例](../references/cases/creative-cases.md) |
| **漫剪 / 剧场版双极** | [漫剪与节奏混剪](../references/styles/anime-mix.md) | [光影与滤镜](../references/cinematography-lighting-filters.md) | [创作案例](../references/cases/creative-cases.md) |
| **AI 广告短剧 / 画布流** | [全链路制片](production.md) + [AIGC 工作流](../references/aigc-production-workflows.md) | [LibTV 画布流](../references/libtv-canvas-workflows.md) | [商业片案例](../references/cases/commercial-cases.md) |
| **数学 / 公式 / 算法科普** | [讲解与解说](../references/styles/explainer.md) | [Manim 科普动画](../references/manim.md) | — |
| **本机 3D 渲染 / Blender 技能** | [产品宣传片实战](../references/product-promo.md) | [本机 Blender 指南](../references/blender.md) | — |
| **剧本开发 / 全类型策划** | [全片型剧本写作](../references/screenwriting-craft.md) | [全类型片呈现](../references/genre-playbooks.md) | — |
| **分镜 / 2D / 编译** | [分镜调度](../references/storyboard-blocking-camera.md) | [提示词编译](../references/prompt-compilation-craft.md) | — |
| **光影 / 滤镜 / 调色** | [光影与滤镜](../references/cinematography-lighting-filters.md) | [编译](../references/prompt-compilation-craft.md) | — |
| **白模 / 白盒预演** | [白模与白盒](../references/whitebox-mannequin.md) | [Flow 指南](../references/gflow.md) | — |
| **美学定调 / 生图分工** | [Midjourney 指南](../references/midjourney.md) | [Flow 指南](../references/gflow.md) | — |
| **场记提示词架构** | [导演场记级模板](../references/director-prompt-architecture.md) | [编译手册](../references/prompt-compilation-craft.md) | — |

## 分流（唯一维护位置）

按创作要求是否明确分流，与是否新项目无关：

| 情况 | 做法 |
|---|---|
| 只有素材或笼统的“帮我剪一下”，且未授权自主决定 | 轻量查看实际素材，提供简短方向，等待用户选择 |
| 已给脚本、指定模仿视频，或明确了主题、表达、风格、结构等方向 | 保留已有要求，直接进入相关创作判断；细节自行决定，不追加方向选择 |
| 已选定方向或明确让 Agent 自主决定并直接剪 | 按下述流程自行取舍并执行，不增加确认 |
| 明确的局部修改 | 保留认可内容，只检查受影响的镜头、阅读、声音和相邻连接；不重剪全片 |
| 用户主动要求比较或重新考虑方向 | 按请求给选项，即使已有脚本或参考 |

用户只要建议或拆解时以文本结束，不 `build` / `export`。执行中仅在三类情形询问用户：**核心目标冲突、不可替代素材缺失、或需外部付费/外发服务（如云端 `music-edit`、付费在线素材）**；密钥已配置不等于当次任务已授权。

## 每版同时设计剧情与剪辑

每个制作版本同时落实两条思路：**剧情思路**决定观众获知什么与关系/情绪如何变化；**剪辑思路**决定镜头、切点、节奏、构图与声画关系如何让变化发生。第一版即需同时体现，不能只拼故事不作剪辑表达。生镜前跑 `prompt-craft lint --shots <分镜.json>`（默认自动全检三脑、丰富度、洁净音画并附行动卡；见 [三脑门禁](../references/screenwriting-craft.md#七编剧-导演-剪辑三脑前置门禁triad-gate)）。

**剪辑前先看同款作品。** 新建或整体重剪时主动搜索同题材可观看作品，拆看叙事推进、景别连接、节奏起伏、构图层次与声音参与；本地参考配合 `openedit reference --detector pyscenedetect` 读取切点、ASL 与四分位 `pacing_quarters_cpm`（仅作候选，不能代替观看运动与特效；标题/封面只标线索，复用已有近期参考，不授权外发用户素材）。

- **仿剪风格指纹协议**：遇到“仿照某视频剪辑”时先判片型（平面 MG 容器流 / 节奏变速流 / 情绪叙事流，禁将平面 MG 扁平化为全屏硬切），提取画幅/常驻 HUD、单双色对比节奏、缓动与耦合残影规则、逐段 `overlays[]`/`shader-fx` 映射及文字字形检查（`audit --font-check`）；同步用 `reference --detector pyscenedetect` + `motion-analyze --make-lut match_reference` 对齐节奏谱与 Oklab 主色。按 **Director（`inspect --contact-sheet --analyze-framing` 定景别与裁切）→ Trim Refiner（容器优先传活视频 `video` + `source_in` 防静态 PPT，`camera_motion` / `velocity_cut` 继承速度，视觉统一克制）→ Reviewer（`audit --contact-sheet --visual-qc --motion-review` 双线查冻屏与跳切）** 闭环打磨。

以上贯穿 5 项动作（结果写入分析、`creative-brief.json` 或 `notes`）：

1. **选材与设计配对**：关键段落写清信息/关系变化与对应镜头手段（区分原片自带运动/切镜与本次新增剪辑）。
2. **知识先于决定**：用 `search_knowledge` / `openedit knowledge` 按 [主动展开候选](../references/creative-knowledge-techniques.md#主动展开候选) 比较通用与高级候选，再落选材与层序。
3. **局部先验后再展开**：先验通代表段落，不以补字幕、全片匀速轻推或零散贴盒结清剪辑表达。
4. **每版双线自审与 `music-fit`**：没有可观看参考片时，音乐主导成片导出后运行 `openedit music-fit --input 成片 --plan edit-plan.json --out 新目录`（有工程必传 `--plan`；有结构时加 `--structure --music-offset`），核对卡拍比例、密段对高音、爆点画面承接与收尾不泄气，并结合衔接表与 `connection_qc` 消除“卡拍 100% 全硬切”。
5. **反馈精准更新**：只认可剧情时保留剧情重做视听表现；局部改稿只复查受影响段落及相邻接点。

## 创作判断流程

从 [创作知识库](../references/creative-knowledge.md) 按问题检索相关章节，按上面路由表只读当前题材指南。

### 1. 从连续素材确认事件

短素材用 `inspect` 抽帧看流；长片或 10-bit HEVC 先轻代理 + `shot-search [--with-motion]` 初筛，仅对命中段执行 `normalize-media` 转为 8-bit `yuv420p` CFR（防 `MEDIA UNREADABLE` 与 VFR 声画漂移）。核查动作起收、注意力、视线、运动方向、景别、光色与原片内切点，区分**画面事实、推断与待核实项**。

完成条件：主线对应真实源段，事件与声音状态清楚；无素材只给条件性建议，不编台词/时码。

### 2. 建立有镜头依据的表达

用一句可执行主张说明观众将看到什么变化，再选支撑镜头与主视觉体系（`motion-analyze --make-lut`、Lumetri、`overlays[].recipe`、分层字幕）。缺因果时调整结构并说明缺口；获授权用 `gflow` 补镜时见 [Google Flow 指南](../references/gflow.md)，需云端超分时按 [Colab 超分指南](../references/colab-sr.md) 仅裁必要段并关机。

完成条件：关键段落有真实画面改变信息/关系，冗余镜头已删减。

### 3. 让声音与画面共同组织时间

音乐主导先定实际 BGM 源段，配合 `music-structure`（下行拍/Drop）、`separate`（人声分离）、`sfx`/`sfx-search`（音效床与 CC0 拟音）与 `ducking`/`audio-master --sidechain`（闪避与母带）。**演唱 MV** 先分离人声 + `transcribe` 对歌词（乱码直接问用户），**纯音乐**跳过分离/转写/问歌词，由配器、能量起伏与旋律动机定落点（疑似无人声先看 `separate` 后 `vocals` RMS 是否静音，禁直接 `transcribe` 器乐出幻觉）；绝不直抄未经核对的平台 LRC 时码。原声主导保留因果、完整口型与反应（详见 [混剪声音策略](../references/styles/anime-mix.md#bgm-与原声并置)）。指定自动卡点需按 [原生视听与音乐编排](../references/music-edit.md) 核查授权与配置，严禁均匀每 N 拍切镜冒充内容匹配。

**双 Skill 借力与旁白红线**：新片/重拍先自研 6 维主稿，已接 `LibTV` 时默认 0 积分跑**1 影片/导演 Skill + 1 光影 Skill**（`autoGenerate: false` 分两轮抽词）双线融合清洗，禁照搬；**禁本机机械 TTS（Edge/Piper `voiceover`）作旁白**，必用真人或 `LibTV` `synthesize_speech` 并留呼吸气口。

完成条件：段落与声音变化对应合理，留足阅读与反应时长，未试听标清未核实。

### 4. 在关键连接处作选择

说清“前镜让人看哪里 → 怎样交接 → 下一画面如何停稳或释放”，按 [从表达目标到画面连接](../references/general-editing.md#从表达目标到画面连接) 评估动作、视线、景别、构图、意象与声音。缺少天然匹配时主动创造连接（裁切位移锚点、光流/速度匹配、`matting` 遮挡破框、干净 `shader-fx` 或小窗接管），并检查前滚不夹原片内切点、遵守无重复要求；强变化后交还清楚主体并留呼吸。

**衔接表（整版新建或重剪必交）**：`build` 前在 `剪辑交付.md`（或 `notes`）逐切点写“前镜 → 后镜 → 衔接方式 → 理由”（硬切必须写具体重音/反差/动作理由，只写“卡拍”无效）；导出后核对与 `audit` 的 `connection_qc` 一致。

完成条件：切点落到源入出点、构图或声音边界；衔接表与 `connection_qc` 无矛盾。

### 5. 把技巧变成适量且可执行的表现

按连接问题选技法，不设固定“情绪→技巧”公式，先做“无此效果的剪法”对照。开场做表现先核对 `doctor`/`describe_operations`/`capabilities` 及 [配方库](../references/recipes.md)、[教程索引](../references/tutorial-library.md)，**引擎已有能力严禁手搓降级替代**（如禁止整图正弦波冒充 `mesh-avatar`）。

- **轨道与职责**：主轨、Lumetri、`camera_motion`、遮罩、嵌套、多色高亮与字幕用 FilmCraft（显式 `layer_order` 从下到上叠放，字幕置于常规特效叠层上方；主镜头轨不叫 `video` 时写顶层 `main_track`）；透明特效与 3D 视差用 EffectCraft `overlays[]`（22 套配方，曲线与表达式见 [AE 动效工艺](../references/ae-motion-craft.md)）；图表、演示、动力学排版、WebGL/Shader 与平面 MG 用 HyperFrames（**14 套**离线配方 + `hyperframes-catalog` 448+ 组件/自定义 `overlays[].html`，写前读 `hyperframes` / `hyperframes-registry` 技能），均输出 `ProRes 4444 RGBA`。
- **AI 边界与轨道复用**：`mesh-avatar` 仅用于正面/微侧透明立绘；`matting` 查 `dropout_warning`；`parallax_3d_scene` 底板先清主体防双影；`interpolate` 自定义慢放用 `--model auto`；`depth` 避大面积反光；`shader-fx` 抽帧防边缘拉伸。`edit-plan.json` 严格只写允许字段、整微秒算术防重叠，多轨显式 `layer_order` 可先用 `openedit layout-tracks` 按 [安全轨道复用](../references/plan-format.md#安全轨道复用) 审阅合轨。

<a id="动效层默认考虑"></a>
#### 动效层与原生视觉语法按片型克制选型

1. **按片型分流**：
   - **商业 / 口播 / 科普 / 平面 MG**：用配方或 `hyperframes-catalog` 组件替代静态 PIL 图或普通字幕——标题 `title_card`/`chapter_opener`/`kinetic_ui_title`；人物 `lower_third`；关键词 `keyword_callout`；重拍 `beat_flash`/`impact_punch`；图表 `progress_banner`/HyperFrames `kpi_*`；演示 `ui_flow_stage`/Catalog（容器传活视频 `video` + `source_in`）。
   - **抒情 MV / 影视剧情片**：**“80% 柔叠化或匹配硬切打底 + 20% 因果原生转场”**，用 FilmCraft 大羽化蒙版 + GPU `luma_highlight`/`luma_shadow`/`organic_diagonal_wipe`/`crystal_prism_dissolve`/低幅 `wind`/`ripple`/`burn` + 克制 `halation_bloom` + 无框文字与 `cinematic_bars`。
2. **逐段表态与审美**：每段写明叠层/转场理由或留白原因；统一主色盘、字体与缓动；抽帧查是否误塞不搭调 UI 盒或错配题材画面；新动效先 `render-overlay --no-video` 或短片 `--preview-times` 验真。

完成条件：技巧服务表达、参数合法、每段动效/留白理由明确。

### 6. 用短段结果回看决定

**新角色/陌生动态先出 3–5s 小样验连贯动作再批处理。** 终片先 `--preview-times` 看图，再跑 `openedit audit --contact-sheet --visual-qc --motion-review`（禁只看 4 帧拼图交付）；Colab 就绪必跑 `blooper-qc`+`vlm-review` 并逐秒复检 `review_gate.flagged_review_sheets` 对应 `1s/12帧` `review_sheets`。单变量对比见 [短段比较](../references/creative-review.md#短段比较与反馈积累)；`music-edit review` 必核版本哈希，见 [全模态审片](../references/music-edit.md#成片全模态审片)。

完成条件：问题已回溯修正，交付区分已验证层级与未验边界。

## 给用户的方向与交接

- **方向未定**：给 **3 个**（素材仅支持 2 个时说明）有实质差异的方向与 1 个推荐，没看片只给条件性建议。
- **参考边界**：区分完整观片与封面/线索，不虚构原作者轨道与未验证参数。
- **交接与修订**：在分析、`creative-brief.json`、`notes`、`剪辑交付.md`（含衔接表）复用记录，局部修订只重验受影响段落及接点。

## 交付与两类验收分离

汇报成果时严格区分两类验收，不把自动指标当连续视听合格：

1. **内容与视听表达层面**：分别交代剧情推进与剪辑表现思路（选段、声桥、转场与动效取舍、`connection_qc` 硬切占比与跨镜延续元素数、调色与字幕分工）及待确认审美风险。
2. **技术验证层面**：分层报出 `validate`、`ffmpeg -v error -xerror` 全解码、预览静帧 PNG、`audit`（含 `caption_qc`/`motion_qc`）与 `qc_contact_sheet.jpg`、已授权时 `music-edit review` 覆盖范围，并提醒用户可随时打开 `.fcproj` 在 GUI 主观精修并作最终 `continuous_audiovisual_review` 终审。
