# 漫剪与节奏混剪

适用于音乐、情绪、角色动作和视觉冲击主导的漫剪（游戏/运动集锦与真人 MV 同理），制作与修订按 [创作决策层](../../guides/planning.md) 展开；剧情解说转 [讲解分区](explainer.md)。实测全片复盘（如《Departures》完整拉片基线）归档在 [创作案例库](../cases/creative-cases.md) 按需检索。

## 镜头与音乐如何共同推进

先看选中片段完整事件，确定它承担动作、关系、反应、细节或意象中的哪一种作用；再根据音乐的乐句、配器、留白与演唱段决定画面如何发展或反差，高潮也可是一次安静揭示或反应，不等于机械快切。

| 当前表达任务 | 先看什么，再决定怎样剪 | 失效信号与调整 |
|---|---|---|
| **两动作接成一股力量** | 比较运动方向、轨迹、速度和相位，试动作中接剪；声音可让接触而非切镜响应重音 | 发力重复、方向混乱或结果未看清时重选相位，不用震动掩盖 |
| **建立对峙、靠近或离开** | 看视线、相对位置与反应，决定揭示对象、延迟反打或景别切换 | 两张特写缺关系依据时补空间/物件线索，或改并置联想 |
| **回忆与当下关联** | 找同一物件、相近手势或构图，比较意象硬切、声音先入与局部叠化 | 无意义重影时换更清晰镜头，不从“悲伤”硬推叠化 |
| **音乐进入/释放冲击** | 核对前段期待；比较动作完成、景别骤变、短暂抽空与原声接触 | 全程同强度时重设前后反差与恢复，不堆爆亮抖动 |
| **持续情绪与视觉系统** | 留有变化的表情/环境/呼吸；明确主视觉、字与背景职责及到位后接管 | 几乎静止时缩短换镜；包装遮脸/主动作即重排 |

切点记录写进 [衔接表](../../guides/planning.md#4-在关键连接处作选择)（每个切点一行）。动作/视线/空间条件见 [画面连接](../general-editing.md#从表达目标到画面连接)，技法组合见 [组合方法](../technique-combinations.md)。

## 片源与段落设计

- **原片内切与有效停留**：区分原片自带闪光/内切与本次剪辑；静图、定格或人物近静态段缩短无新信息的停留，不靠窗口轻推冒充推进。
- **段落、重影与倒叙边界**：优先建引入→变化→蓄势→爆发→回落结构；强变化后交还完整可辨认主体；重影、黑底小窗或黑场短句仅作具体语境候选；倒叙不默认倒放动作，按事件动机重组，回忆呼应遵循 [镜头使用与去重](../general-editing.md#镜头使用与去重)。时长由有效推进与音乐定，不拖凑。

## 技术流与平面 MG 审美纪律

画中画、遮挡与多轨组合读 [跨教程组合方法](../technique-combinations.md)、[分层揭示](../layered-reveal.md)、[文字融景](../text-in-scene.md)、[主体与图形穿插](../subject-graphic-interleave.md) 与 [节拍卡点](../beat-marking.md)；课程映射见 [已学课程总手册](../course-techniques-openedit.md)。

1. **统一视觉令牌与安全曝光**：同一计划复用统一 `theme`（`editorial_scrapbook` / `neon_cyber` / `cinema_clean`）与 `shader-fx`（`duotone_grade`、`color_pop`、`neon_strobe`、`dot_grid_backdrop`、`echo_chromatic_snap`）；亮画叠分屏开启 `highlightCap` 防爆顶，`viewfinder_hud` 保持 `pill_opacity` 暗底衬条。
2. **动漫 AI 抠像精修**：用 `openedit matting --gpu --target-fps 30 --defringe 1 [--clean-color-holes blue_sky] [--bottom-feather 0.12]` 去白边、清发缝蓝洞并柔化底部，避免纸片贴图。
3. **矢量符号与单轮密检**：装饰符号优先 `filmstrip_reel` 矢量路径防字符豆腐块；导前用 `inspect --contact-sheet --analyze-framing` 看 `trim_suggestion` 掐头去尾，再跑 `audit --contact-sheet --visual-qc --motion-review` 一次扫除过曝、死黑、匀速节拍器、Oklab 跳变与冻屏。
4. **活视频 UI 流与人物驱动边界**：多卡片切换用 HyperFrames `ui_flow_stage`（**传 `video` + `source_in` 播活视频**），非科技/古风/日漫正片禁硬插网页磨砂弹窗；切点用 `camera_motion`（`whip_*`/`zoom_*`+微 `drift`；缩框立绘设 `auto_overscan: false`）或 `velocity_cut` 继承速度；正面/微侧透明立绘优先调用 [`openedit mesh-avatar`](../capabilities.md#mesh-avatar)（禁整图波浪扭曲），90° 纯侧脸与刚体抠像保持锐利轮廓配 `layer_motion_blur` + `light_wrap --bg`，再叠 `deep_glow` 与 `shutter_motion_blur`。

### 高密度炫技漫剪纪律

- **4–9 格动态拼贴与提前起势转场**：强技术表现向围绕章节组织 4–9 格活视频拼贴（`6px` 描边+微震，交替斜切/五五分屏/`3×3` 墙）与轮换不重复 `shader-fx`；将 `0.30s` GPU 转场置于主拍前 `[beat - 0.30, beat]` 精准砸拍，接缝配 `2` 帧 `Cross Dissolve` 消硬跳。
- **字藏人后与净入点**：“字藏人后”实帧核对字宽破出人物躯干/披风；阶梯蒙版揭示时底轨首格铺满不留黑空；能量特效片段避开原片首 `0.3s` 黑底导入帧；成品人声/交响燃曲禁堆合成音效。

## 文字与歌词分工

区分对白、歌词与装饰文字，按 [从句子到可执行排版](../text-in-scene.md#从句子到可执行排版) 先定最终构图对比与停留再写进入退场；竖排只用于纵向留白短词；底板只在对比或遮挡确需时加；文案需有镜头与后文呼应依据；真实人物遮挡须前景通道而非矩形盖字，文字层序与高亮见 [配方库](../recipes.md) 与 [高亮字幕](../capabilities.md#text-highlights)。带演唱 MV 需核实与本地音轨乐句同步，**绝不直抄未经核对的平台 LRC 时码**。

## 空间与抒情 MV 原生审美纪律

先查主体能否分离背景，设好可辨认的起止构图与独立背景视差，文字不足时重审主体、图形与镜头状态变化。慢速抒情/羁绊 MV 按 [动效层克制选型](../../guides/planning.md#动效层默认考虑) 遵循以下纪律：

1. **曲风与歌词优先，禁错配战斗库**：柔和怀念向曲风**即使原作是热血战斗番也剔除拔剑、爆炸与凶狠对峙**，禁叠 Drop 爆炸音效；高潮泪点长镜头给足 `5–7s` 停留，不硬切凑密。
2. **80% 柔叠化 + 20% 因果原生转场表**（仅在 8–12 个大乐段/时空转折/核心歌词落点选用）：

| 歌词/画面因果 | 原生转场 / 特效 | 关键参数与效果 |
|---|---|---|
| 瞳光/天空/追光溶入 | `shader-fx transition --preset luma_highlight` | 亮部柔溶（`smoothness ~0.30, edge_glow ~0.06`） |
| 夜色/回忆沉入尾奏 | `shader-fx transition --preset luma_shadow` | 暗部柔和漫入（`smoothness ~0.32`），无亮闪 |
| 风散/消逝意象 | `shader-fx transition --preset wind` | 横向丝缕吹散（`size ~0.35–0.38`） |
| 落泪/回忆轻漾 | `shader-fx transition --preset ripple` | 极低幅水波（`amplitude ~24–28, strength ~0.014`） |
| 结晶/诀别消融 | `shader-fx transition --preset crystal_prism_dissolve` | 晶体噪点柔溶带微弱冰蓝光晕（`edge ~0.24, glow ~0.18`） |
| 冷暖跨幕自然擦除 | `shader-fx transition --preset burn` / `organic_diagonal_wipe` | 低色偏琥珀漏光或水雾扰动斜边 |
| 细节/怀中扩开全屏 | FilmCraft `clips[].mask`（`polygon`/`ellipse`） | 上轨配 `feather: 140–170px`，底轨延 `1.05s` 0 重叠续播 |
| 高光微笑/拥抱柔辉 | `shader-fx effect --preset halation_bloom` | 克制柔辉（`intensity ~0.28, threshold ~0.78, radius 7.0`） |

3. **禁用 UI 包装盒与跨接调色统一**：清零 `filmstrip_reel`、玻璃卡 `title_card`、英文档案标语与生硬贴纸，片名用无框纯净字体，用 `cinematic_bars` 随副歌开合区分时空；预烘焙 `transition.mp4` 居中跨 `[t_cut - D/2, t_cut + D/2]` 顺推前后片段 `source_in` 并同步前后均值 Lumetri 防色温跳变；FilmCraft 中 `transform_y` 负值为上移（拥抱脸偏低时把字幕移至上方天际 `y: 0.715..0.81`），OpenCV 写中文路径联系表用 `cv2.imencode(".jpg", img)[1].tofile(path)`。

## 动效层推荐组合

- **燃向 / 平面 MG**：`beat_flash`、`impact_punch`、`velocity_cut` / `whip_transition`、`keyword_callout` / `text_matte_dissolve`、`kinetic_ui_title` / `title_card`、`parallax_3d_scene` / `hero_ring_cutout`、`editorial_card` / `polaroid_grid` / `filmstrip_reel` / `ui_flow_stage`。
- **抒情 MV / 情感向**：`Cross Dissolve` / `blur_dissolve` 打底 + 上表 `shader-fx` 原生转场与大羽化蒙版 + `halation_bloom` + `cinematic_bars` + 无框字幕。

## 转场、声音并置与修订

- **转场与冲击**：先设计 A 如何变成 B，可围绕单一视觉母题贯串全片再轮换推拉、遮罩揭示与抠像破框；震动须服从实际冲击与动作识别，原片已有爆亮时禁再叠闪白；即使卡拍 100%，全片硬切或零跨镜延续仍须回衔接表重做。

### BGM 与原声并置

- BGM 管连续情绪与节拍，原声补局部动作与关系；打戏保留完整招式词句与接触起音（不移离接触点）；情绪 MV 与对白段保留完整问答、口型同步与停顿，待台词和余音结束再平滑回升 BGM（绝不与混响原片同音量铺满，也禁盲目全局压低 BGM）。
- 有音乐与人声冲突先查独立音轨或调用 [`separate --gpu`](../capabilities.md#separation)、[`ducking`](../capabilities.md#ducking) 写明确 `audio.keyframes`，再用 [`audio-master`](../capabilities.md#audio-master) 统一响度；仅获波形或缺可靠转写时标注未核实，绝不从波形编造词或时码，密集节奏配合 [节拍卡点](../beat-marking.md) 人工复核。

- **反馈与修订**：定位源片问题或本次操作，参考 [剪辑修订](../creative-review.md)；`audit` `connection_qc` 报无理由硬切或大跳变时逐切点回衔接表核改。实测案例如《Departures》全片复盘见 [创作案例库](../cases/creative-cases.md)。

## 剧场版双极动漫与打击感配方（`theatrical_anime`）

基于 11 段原片 5 维量化拉片（《空之境界》静谧/双极 6 段 + 《雾山五行》打戏 5 段）提炼的双轨决策标尺，**代码默认真值见 `style_profiles.py`、`shader_fx.py`、`speed_ramp.py`、`audio_master.py`**：

| 轨道 / 阶段 | 核心量化标尺 | 声场 / 错位剪辑配方 |
|---|---|---|
| **文戏轨（`quiet_drama`）** | `ASL 6–9s`、中位 `2.5–6.6s`、`≤12 刀/分`、深暗部 `Y<38 ≥42%`、2–3 主色簇 | `DR ≥30dB`，静谧留白占比 `~50%`，建筑几何框 + 单一强动机光 |
| **武戏轨（`action_burst`）** | `ASL 1.2–2.2s`、中位 `0.8–1.5s`、`25–35 刀/分`、`CV ≥1.1`、底色低饱和/高光高饱和 | `20–80Hz` 次低音峰段占 `40–62%`，重击前真空静音 `300–450ms` |
| **四拍切换** | 压（`≤12 刀/分`）→ 窒息（`1–3s` 骤压 `-10~-18dB`）→ 炸（`28–48 刀/分` `+18~+25dB`）→ 坠静（`3s` 内回 `0–6 刀/分`） | 近 **85%** 切点错位：**J-cut `39–53%`（`-350 ~ -425ms`）** / **L-cut `35–46%`（`+288 ~ +425ms`）** |

- **非破坏性一行配方**（全留 FilmCraft 工程，禁绕开工作台硬焊全片）：
  - `style-profile scaffold --profile theatrical_anime`：自动写入 `style_profile`、预设 `knk_motivated_noir` 与 `streaming_aac`，并返回开工 `action_card`；
  - 打击感片段：`speed_curve: {"preset": "hitstop"}`（默认 `3f` 顿帧）+ `shader_fx: [{"preset": "wushan_hitstop_impact"}]`（`1f 纯黑 → 1f 纯白 → 1f 黑白锯齿反相 + impact_shake`）；`audit` 自动豁免该片段窗内 `1–2f` 意图黑帧，窗外意外黑帧照抓；
  - 重击声场：`openedit audio-master --input in.wav --out out_dir --preset streaming_aac --impact-dip <撞击秒> --sub-hit`（默认 `350ms / -18dB` 真空下潜 + `68→28Hz` 次低音重锤）。
- **AI 与后期分工**：前期锁双轨氛围锚点、按画风分责准备角色多视图/环境/必要道具静图、草稿档筛戏、禁自带 BGM；**表演与表情优先**走自然语言导演提示词放开肢体与面部演出，仅难描述构图按需补少量独立原画（不把静图当时间锁定关键帧）；白模先作内部空间预演，仅在明确要求精确复刻运镜/物理轨迹时再启用视频参考（须权衡僵硬动作与面部细节损失风险）；后期用 `theatrical_anime` 预设 + Hitstop 组合拳 + J/L-cut 混音拉打击感与电影感。
- **表演与跨世界转场写法示例（通用原则）**：
  - 抽象弱稿：「少女格挡黑墨，表情生动，跨世界转场变成黑白漫画街」
  - 可见因果稿：「侧近景露出眉眼，听见破空声先偏眼锁敌、压眉咬牙，屈膝支撑反手格挡后手腕回弹、短发滞后甩动；随后靴底踏中水面，镜头潜入水下，镜面碎裂露出黑白漫画街，她顺势向前冲出且衣发同步切为网点材质」
- **验收与选材底线**：跨世界转场须在预计及实际发生窗口连续抽帧核对过程，两端画风变化不等于转场成立；已被用户否定的旧路线/源片及其二维转绘与衍生剪段一律排除出补镜候选，未拍出的镜头或转场如实标未达成。
