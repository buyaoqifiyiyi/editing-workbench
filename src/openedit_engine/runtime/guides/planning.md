---
name: editing-planner
description: 贯穿选段、表达主张、声画组织、镜头连接、技法取舍与短段修订的纯开源剪辑创作决策层。开工只读与当前题材匹配的 1–2 篇专题，局部修改只重审受影响部分。
---

# 剪辑创作决策层

本层将素材转为有依据的创作决定，由 [开源剪辑步骤](editing.md) 映射为纯开源操作；对用户保持简短方向，细节留 `creative-brief.json`/`notes`/`剪辑交付.md`。

## 纯开源后端职责分工

OpenEdit 纯开源三段协同（无闭源/分辨率/时长限制）：

- **Blender（3D 空间与分层渲染）**：空间透视、接触阴影、环境反射、微缩/桌面置景与分层通道渲染，输出透明 `ProRes 4444` 或多通道 PNG/EXR。
- **EffectCraft (`.ecproj`，替代 AE) / HyperFrames**：承接原生分层合成、跟踪关键帧绑定（光标/UI/运动标注）、遮罩/混合模式、漫画分格与时间轴图形动效，输出锁定 **ProRes 4444 RGBA (`.mov`)** 且保留可微调 `.ecproj`（商业/MG 可配定制 HTML/组件）。**配方是工具不是审美**（见 [审美思维手册](../references/aesthetic-thinking.md)）；影视/MV/短片禁无动机仪表盘盒/装饰硬框，漫画分镜跨格、手机界面/相纸容器与裸眼 3D 参考框等风格化叙事边框在动机成立时允许使用。
- **FilmCraft (`.fcproj`，主剪辑与交付)**：多轨 V/A 主剪辑、轻量调色（Lumetri/HSL/LUT）、26 混合模式、重点词高亮/字幕、OTIO/FCPXML 交换与多段合入 EC/Blender 透明叠层，无头导出并做重开 `.fcproj` 回读与严格解码验收。
- **FFmpeg 与离线 AI（按需白名单）**：按需调用 `inspect`、`reference`、`normalize-media`、`mesh-avatar`、`manim`、`sam2`、`music-gen`、`music-structure`、`shot-search`、`motion-analyze`、`sfx`/`sfx-search`、`interpolate`、`depth`、`shader-fx`、`auto-cut`/`rough-cut`/`auto-reframe`、`matting`、`audio-master`、`beats`/`beat-apply`、`ducking`、`transcribe`、`separate`、`denoise-audio`、`tracking`、`layout-tracks`、`audit`。独立任务不强建主轴。
- **简单素片可抽卡、复杂视效必手搓**：走步、空镜可 AI 补齐；凡**镜面/门框穿镜、对称倒影、前景遮挡擦除、残影分身与光学转场**禁整段抽卡，必拆层走 **Blender → EffectCraft (`.ecproj`，含 `portal_mirror_composite`/`match_cut_mask_wipe`) → FilmCraft (`.fcproj`)** 或 `shader-fx`/`HyperFrames` 实做。

## 片型与专题按需路由（开工只读 1–2 篇）

> 开工先跑 `prompt-craft route --brief "<简述>"` 自动召回专题（`compile`/`lint`/`canvas`/`gflow`/`audit` 默认生效），不以格式分代播片。

| 当前片型 / 场景 | 必读主指南（选 1 篇） | 按需加读（最多 1 篇） | 历史标杆案例（仅检索参考） |
|---|---|---|---|
| **3C 硬件 / 产品商业片** | [产品宣传片实战](../references/product-promo.md) | [发布片编排](../references/launch-choreography.md) | [商业片案例](../references/cases/commercial-cases.md) |
| **企业 / 工厂 / 消费品牌片** | [企业宣传片实战](../references/corporate-promo.md) | [商业展示规范](../references/styles/commercial.md) | [企宣案例](../references/cases/corporate-cases.md) |
| **精品口播 / 知识解说** | [讲解与解说](../references/styles/explainer.md) | [半调拼贴 B-roll](../references/collage-broll.md) | [创作案例](../references/cases/creative-cases.md) |
| **漫剪 / 剧场版双极** | [漫剪与节奏混剪](../references/styles/anime-mix.md) | [光影与滤镜](../references/cinematography-lighting-filters.md) | [创作案例](../references/cases/creative-cases.md) |
| **AI 广告短剧 / 画布流** | [全链路制片](production.md) + [AIGC 工作流](../references/aigc-production-workflows.md) | [LibTV 画布流](../references/libtv-canvas-workflows.md) | [商业案例](../references/cases/commercial-cases.md)（搜「北极裁员危机」）；[创作案例](../references/cases/creative-cases.md)（搜 `SansanYe`） |
| **数学 / 公式 / 算法科普** | [讲解与解说](../references/styles/explainer.md) | [Manim 科普动画](../references/manim.md) | — |
| **本机 3D 渲染 / Blender 技能** | [产品宣传片实战](../references/product-promo.md) | [本机 Blender 指南](../references/blender.md) | — |
| **剧本开发 / 全类型策划** | [全片型剧本写作](../references/screenwriting-craft.md) | [全类型片呈现](../references/genre-playbooks.md) | — |
| **分镜 / 2D / 编译** | [分镜调度](../references/storyboard-blocking-camera.md) | [提示词编译](../references/prompt-compilation-craft.md) | — |
| **光影 / 滤镜 / 调色** | [光影与滤镜](../references/cinematography-lighting-filters.md) | [编译](../references/prompt-compilation-craft.md) | — |
| **白模 / 白盒预演** | [白模与白盒](../references/whitebox-mannequin.md) | [Flow 指南](../references/gflow.md) | — |
| **美学定调 / 生图分工** | [Midjourney 指南](../references/midjourney.md) | [Flow 指南](../references/gflow.md) | — |
| **场记提示词架构** | [导演场记级模板](../references/director-prompt-architecture.md) | [编译手册](../references/prompt-compilation-craft.md) | — |
| **混合媒介 / 拼贴 / 虚实互动** | [混媒 `reference/mixed-media-direction`](../references/mixed-media-direction.md) | [审美思维](../references/aesthetic-thinking.md) | — |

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

### 导演审美思维（先母题、敢取舍、破死配方）

详见 [审美思维手册](../references/aesthetic-thinking.md)：
- **立母题与裸片测试**：先定 1 秒刺点与 1–2 个母题（建立→重复→变奏→打破）；先验关光包装单靠画面顺序与声音成不成立。
- **毙掉安全解**：枪毙“全景慢推+居中片名+淡入 BGM”开场；用 **0.25–0.8s 急切 ↔ 3–6s 凝视/抽声** 拉反差，删多余包装。
- **长进画面**：文字顺负空间与遮挡生长（敢偏轴/无字），1–2 个高光镜优先定制 `overlays[].html`/原生层或留白。
- **底线不磨棱角**：`audit` 守黑屏/爆音/吞字；交稿前做「砍安全开场 / 砍多余包装 / 撕开最平 10 秒 / 检母题闭环」四刀自砍。

**剪辑前先看同款作品。** 新建或整体重剪时主动搜索同题材可观看作品，拆看叙事推进、景别连接、节奏起伏、构图层次与声音参与；本地参考配合 `openedit reference --detector pyscenedetect` 读取切点、ASL 与四分位 `pacing_quarters_cpm`（仅作候选，不能代替观看运动与特效；标题/封面只标线索，复用已有近期参考，不授权外发用户素材）。

- **仿剪风格指纹协议**：遇到“仿照某视频剪辑”时先判片型（平面 MG 容器流 / 节奏变速流 / 情绪叙事流，禁将平面 MG 扁平化为全屏硬切），提取画幅/常驻 HUD、单双色对比节奏、缓动与耦合残影规则、逐段 `overlays[]`/`shader-fx` 映射及文字字形检查（`audit --font-check`）；同步用 `reference --detector pyscenedetect` + `motion-analyze --make-lut match_reference` 对齐节奏谱与 Oklab 主色。按 **Director（`inspect --contact-sheet --analyze-framing` 定景别与裁切）→ Trim Refiner（容器优先传活视频 `video` + `source_in` 防静态 PPT，`camera_motion` / `velocity_cut` 继承速度，视觉统一克制）→ Reviewer（`audit --contact-sheet --visual-qc --motion-review` 双线查冻屏与跳切）** 闭环打磨。

以上贯穿 5 项动作（结果写入分析、`creative-brief.json` 或 `notes`）：

1. **选材与设计配对**：关键段落写清信息/关系变化与对应镜头手段（区分原片运动与新增剪辑）。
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

**双 Skill 借力与旁白红线**：先自研 6 维主稿，已接 `LibTV` 按主领域 0 积分跑**双 Skill（1 垂类导演 + 1 光影，`autoGenerate: false` 分两轮，以真实回执为准）**融合清洗；**禁本机机械 TTS（Edge/Piper `voiceover`）作旁白**，必用真人或 `LibTV` `synthesize_speech` 并留呼吸气口。

完成条件：段落与声音变化对应合理，留足阅读与反应时长，未试听标清未核实。

### 4. 在关键连接处作选择

说清“前镜让人看哪里 → 怎样交接 → 下一画面如何停稳或释放”，按 [从表达目标到画面连接](../references/general-editing.md#从表达目标到画面连接) 评估动作、视线、景别、构图、意象与声音。缺少天然匹配时主动创造连接（裁切位移锚点、光流/速度匹配、`matting` 遮挡破框、干净 `shader-fx` 或小窗接管），并检查前滚不夹原片内切点、遵守无重复要求；强变化后交还清楚主体并留呼吸。

**衔接表（整版新建或重剪必交）**：`build` 前在 `剪辑交付.md`（或 `notes`）逐切点写“前镜 → 后镜 → 衔接方式 → 理由”（硬切必须写具体重音/反差/动作理由，只写“卡拍”无效）；导出后核对与 `audit` 的 `connection_qc` 一致。

完成条件：切点落到源入出点、构图或声音边界；衔接表与 `connection_qc` 无矛盾。

### 5. 把技巧变成适量且可执行的表现

按连接问题选技法，不设固定“情绪→技巧”公式，先做“无此效果的剪法”对照。开场做表现先核对 `doctor`/`describe_operations`/`capabilities` 及 [配方库](../references/recipes.md)、[教程索引](../references/tutorial-library.md)，**引擎已有能力严禁手搓降级替代**（如禁止整图正弦波冒充 `mesh-avatar`）。

- **轨道与职责**：主轨/调色/`camera_motion`/字幕用 FilmCraft（`layer_order` 自底向上，非 `video` 写 `main_track`）；透明特效与 3D 视差用 EffectCraft `overlays[]`（44 配方，见 [EC 技法目录](../references/ec-ae-vfx-catalog.md) `reference/ec-ae-vfx-catalog` 与 [AE 动效工艺](../references/ae-motion-craft.md)；`subject_interleave_stage` 支持 `headline_image_x/y`）；图表/MG 用 HyperFrames（20 配方 + 452 组件）。
- **AI 与能力边界**：检索按 `executable`/`approximation`/`reference` 区分；`mesh-avatar` 限正面/微侧；`matting` 查 `dropout_warning`；`parallax_3d_scene` 底板清主体；`interpolate --model auto`；`depth` 避反光；`shader-fx` 防边拉；多轨跑 `layout-tracks`（[安全轨道复用](../references/plan-format.md#安全轨道复用)）。

<a id="动效层默认考虑"></a>
#### 动效层与原生视觉语法按母题取舍

1. **先做减法，再决定加什么**：不为“每片必有动效”而强贴字卡/转场；若纯粹硬切、静默与原生构图更有力量，直接零装饰留白并在 `notes` 写明审美取舍。
2. **要加就服务母题或专门定制**：商业/口播/科普/MG 拒绝贴片模板感——常规信息用无框/拼贴配方或 `hyperframes-catalog` 452 组件提速，核心高光镜优先手写定制 `overlays[].html`/EffectCraft 原生图层让文字与图形吃进画面；影视/抒情 MV 依赖镜头本体、声画错位、大羽化蒙版与克制光学呼吸，拒用生硬包装盒。
3. **先验真再展开**：全片统一视觉母题/字体角色/缓动脾气，新定制动效先 `render-overlay --no-video` 或 `--preview-times` 看真帧再合入主轴。

完成条件：技巧服务表达、参数合法、每段动效/留白理由明确。

### 6. 用短段结果回看决定

**新角色/陌生动态先出 3–5s 小样验连贯动作再批处理。** 终片先 `--preview-times` 看图，再跑 `openedit audit --contact-sheet --visual-qc --motion-review`（禁只看 4 帧拼图交付）；Colab 就绪必跑 `blooper-qc`+`vlm-review` 并逐秒复检 `review_gate.flagged_review_sheets` 对应 `1s/12帧` `review_sheets`。单变量对比见 [短段比较](../references/creative-review.md#短段比较与反馈积累)；`music-edit review` 必核版本哈希，见 [全模态审片](../references/music-edit.md#成片全模态审片)。

完成条件：已回溯修正并标明未验边界。

## 给用户的方向与交接

- **方向未定**：给 **3 个**（素材仅支持 2 个时说明）差异化方向与 1 个推荐，未看片只给条件建议。
- **参考边界**：区分完整观片与封面/线索，不虚构原作者轨道与未验证参数。
- **交接修订**：复用分析/`creative-brief.json`/`notes`/`剪辑交付.md`（含衔接表），局部修订只重验受影响段。

## 交付与两类验收分离

交付区分**技术可运行 / 可见实物成效 / 人工审美认可**，不把自动指标当连续视听合格：

1. **内容与视听表达**：交代剧情推进与剪辑取舍（选段、声桥、转场与动效、`connection_qc` 硬切占比与跨镜延续、调色与字幕分工）及待确认审美风险。
2. **技术验证**：分层报出 `validate`、`ffmpeg -v error -xerror` 全解码、预览 PNG、`audit`（含 `caption_qc`/`motion_qc` 及 `subject_interleave_stage` 默认 `interleave_qc` 与 `unverifiable` 抽帧边界）、`qc_contact_sheet.jpg`、已授权 `music-edit review`，可开 `.fcproj` 精修并作 `continuous_audiovisual_review`。
