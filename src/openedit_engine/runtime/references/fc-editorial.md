# FilmCraft 剪辑思维与 36 套可执行剪法目录

> **核心顺序：先用 FC 裸剪立住结构、情绪、节奏与声画，确认关光特效也能成立后，再决定是否叠加 EC 视效增强。**
> 完整参数 schema、默认值与适用边界以单一代码真相源 `openedit editorial-ops list-fc-recipes [--family <类别>]` 为准，本页只保留剪辑思维、六类选法边界与验片纪律，不另立第二份阈值表。

## 一、从“套模板”到“剪辑思维”：同一份素材的六种剪法

拿到素材先问“想让观众感受到什么”，再看素材里真实存在的表演、动作、景别与声音。哪怕是同一组镜头（例如：收到消息 → 看手机 → 坐在沙发上没说话），零特效也能靠顺序、停留与声画剪出六种截然不同的情绪：

| 主导情绪 | 优先 FC 组合 | 核心剪辑判断 |
|---|---|---|
| 悲伤 / 失落 | `reaction_hold` + `linger_ending` + `emotional_space` | 先给消息事实，再停在人物反应与沉默底噪上，释放真实源尾余韵 |
| 悬疑 / 吊胃口 | `delayed_reveal` + `detail_first` + `withhold_beat` | 先看人物异常反应或局部特写，晚一步揭晓答案并错开预期切点 |
| 愤怒 / 紧绷 | `jump_compress` + `accelerating_cuts` + `sound_drop` | 掐掉拖沓过程直逼动作，镜长逐级收紧并在落点瞬间抽低背景声 |
| 孤独 / 疏离 | `long_take` + `emotional_space` + `roomtone_fill` | 还原连续长镜与空间全景，不频繁碎切，保住连贯环境底噪 |
| 震惊 / 戛然而止 | `burst_hold` + `sound_drop` + `reaction_hold` | 前段急切蓄压后骤停在面部反应并瞬时抽声，绝不用花字点破 |
| 反差 / 黑色幽默 | `emotional_contrast` + `sound_counterpoint` + `delayed_reveal` | 去掉中性缓冲直接硬切反差，或以错位独立声场衬托严肃动作 |

### 每一刀的反事实自问（参考 Walter Murch 六维取舍，不打虚构分）

1. **情绪**：这一刀是否贴合当下最想传达的感受变化？换早 10 帧或晚 10 帧会损失什么？
2. **故事**：这一刀是否推进了信息或因果，还是在重复观众早已知道的事？
3. **节奏**：切点是否符合动作、呼吸或重音律动，形成松紧反差？
4. **视线追踪**：前镜结束时观众目光落点在哪里，后镜主体是否顺着视线接住？
5. **二维构图与三维空间**：切点前后方向、轴线与相对位置是否清楚不跳乱？
6. **纪实伦理红线**：并置会改变观众对人物动机的解读；纪实/访谈严禁错配无关反应或凭并置捏造虚假因果。

---

## 二、六大类 36 套可执行 FilmCraft 剪法速查

日常无需点名 ID，直接用自然语言运行 `openedit prompt-craft route --brief "<观众感受或剪辑问题>" --stage edit [--project-dir <项目目录>]` 获取候选，授权试剪时用 `openedit editorial-ops try-edit --plan <原计划> --out <新副本> --brief "<需求>" [--clip-index N] [--inputs <本地JSON>]` 生成可回退的单变量候选计划（原基准永不覆盖）。

<a id="narrative"></a>
### 1. 叙事结构（`narrative`，6 套）
- `result_first`（倒叙先果后因）：前置结果/结局镜立钩子，原因链保留顺叙；禁倒放冒充。
- `flashback_insert`（插叙回忆切入）：在当下触发镜后插入过去段并确保回到当下闭环。
- `cross_cut`（交叉剪辑双线同步）：两条同时推进的 `scene_id` 线索（各 >=2 镜）保内部先后交替切剪。
- `parallel_montage`（平行蒙太奇主题对照）：两组非同时 `state_group` 分阶段成对并置立意，不伪装同时。
- `delayed_reveal`（延迟揭示）：将反应镜移至答案镜前并校验无字幕提前剧透；若已先反应则保持不变。
- `motif_callback`（首尾母题呼应）：把非重复源区间的同母题回应镜移至结尾成闭环；严禁重放首镜。

<a id="emotion"></a>
### 2. 情绪调度（`emotion`，6 套）
- `reaction_hold`（反应镜头停留）：按真实源尾滚动延留听者反应与沉默气口，保总长或安全顺延；禁冻帧。
- `emotional_space`（情绪留白呼吸）：插入真实过渡空镜或双向释放切点前后源余量打开呼吸；禁静图定格。
- `build_release`（欲扬先抑 / 蓄力释放）：按「蓄力压抑 → 紧促转折 → 充分释放」校准三拍顺序与时长起伏。
- `pre_climax_pause`（高潮前配乐静默抽空）：仅对计划已有 `music`/`bgm` 轨在落点前局部下压再回升，保住原声；不生成音乐、不动对白。
- `linger_ending`（余韵收尾延长）：仅对真正末镜利用未消耗的真实视频源尾延长余韵。
- `emotional_contrast`（情绪反差并置）：剔除反差两镜间的低信息过渡与软叠化直接硬切碰撞；纪实与高信息镜受保护。

<a id="transition"></a>
### 3. 镜头衔接（`transition`，6 套）
- `action_match_cut`（动作匹配切剪）：借 `match_cut_align` 或动作相位锚点对齐前后源帧，切后留足动作结果。
- `eyeline_match`（视线匹配切剪）：按已核实的「看者 → 所看对象」接剪；严禁凭亮度均值瞎猜眼神。
- `graphic_match`（构图/形状匹配切剪）：专按边缘轮廓 IoU 与色调通道对齐同位几何切点，重合度不足时拒绝。
- `motion_match`（动势/速度方向匹配切剪）：专按光流方向余弦与速度幅值接力，自动拦截静态与方向对冲。
- `occlusion_cut`（前景遮挡切换）：将切点精确裁进实拍前景全遮挡帧实现无特效隐形换场，零 EC 擦除层。
- `scale_progression`（景别递进）：同 `scene_id` 内按 `EWS→WS→FS→MS→MCU→CU→ECU` 由宽到紧递进聚焦。

<a id="rhythm"></a>
### 4. 节奏控制（`rhythm`，6 套）
- `accelerating_cuts`（渐进加速剪辑）：同窗口镜长逐级收紧递减，严守真实源余量与最低可读下限。
- `burst_hold`（快慢反差）：前几镜紧促急切、末镜骤然长停在表情/结果上，打出显著呼吸落差。
- `withhold_beat`（节奏欺骗 / 延拍落切）：锁死音乐不动，故意把目标画面切点滚到预期拍点之后破机械感。
- `accent_cut`（重音落拍切剪）：锁死音乐不动，把切点精准滚到实测重音或 `beat_marks` 帧上。
- `jump_compress`（跳切压缩过程）：在单段视频内部掐掉中段冗余过程，拆成两段不连续 `source_in` 真缩短片长。
- `long_take`（还原连续长镜头停留）：将同源兼容且时间顺承的多段碎切还原为单段连续长镜，零循环零冻帧。

<a id="audiovisual"></a>
### 5. 声画关系（`audiovisual`，6 套）
- `j_cut_audio_lead`（J-cut 声音先入）：仅作用于白名单独立 `sfx`/`ambient` 轨，提前进声并同步回拉 `source_in` 保切后零漂移。
- `l_cut_audio_carry`（L-cut 声音延留）：仅作用于白名单独立 `sfx`/`ambient` 轨，尾音跨切延留并柔和淡出。
- `sound_bridge`（声音桥跨切连接）：独立共同声源事件锚点压在切点上、同时覆盖切点两侧缝合两场。
- `sound_counterpoint`（声画对位反差）：将显式确认的反差独立声源对位落入目标画面窗，绝不猜语义或动对白。
- `sound_drop`（落点短抽声）：在事件落点之后瞬时压低非对白背景/环境声再恢复，制造震惊抽离。
- `roomtone_fill`（环境底噪延续填补）：释放相邻同空间底噪真实源余量填平声床断口，禁拉伸对白或硬循环。

<a id="information"></a>
### 6. 信息表达（`information`，6 套 + 对白气口特化）
- `broll_evidence`（B-roll 可见证据叠证）：在主轨之上、字幕与叠层之下新增静音证据轨，原声与字幕完整保留。
- `detail_first`（细节先行）：同场内按 `ECU→CU→…→WS→EWS` 先抛关键局部特写再退回全貌（与景别递进方向相反）。
- `multicam_cut`（多机位同声切画面）：依据实测 `sync_offset_sec`/`sync_json` 或同刻 `camera_id` 仅切画面、锁死主声；禁凭文件名猜同步。
- `comparison_cut`（同尺度对比展示）：将配对 A/B 两镜拉成相邻且同等可比时长与一致 `fit`，不虚构贴标。
- `progressive_info`（信息递进排列）：按「问题 → 证据 → 结论」重排并在真实源尾内保障核心信息认读时长。
- `prune_redundancy`（冗余删减）：安全删除低信息中间过渡/垫镜并保首尾因果骨架；**对白气口专入口 `clean_dialogue_trim`** 基于 FFmpeg `silencedetect` 实测同步剪短音画剔除句中无效长停顿、保留段原声不变并双侧留自然换气，零特效。

---

## 三、技术验真与项目内复盘边界

- **四层证据绝不混用**：`audit` 会只读校验同目录基线计划文件哈希与前后结构摘要（排除备注/标签，基线缺失、被改或跨目录均不升级）、`.fcproj` 活跃序列真实轨道/ticks/全路径/`project_sha256` 与音频关键帧 dB、计划与导出哈希及严格解码；只有全部实证匹配才标 `export_verified`（纯技术层级，不等于好看）；裸标签或静帧目检（`agent_visual_check`）永远不能升级为 `user_review accepted`。
- **同项目条件化复用**：经 `editorial-ops review-edit` 写入同审片目录 `edit-feedback.json` 后，仅当同项目、风格与语境条件相容且无冲突时，用户明确否决的 FC 剪法才会在下轮自动退回基线并暂停自动试剪；不跨项目串用，也不覆盖用户当下明确指定方法名。

## 四、方法来源与开源边界

- **原生时间轴与开源实现思路（独立 MIT 实现，未拷贝外部 GPL/LGPL 代码）**：[ArtCraft FilmCraft](https://github.com/storytold/filmcraft) 0.21.1（MIT OR Apache-2.0）、[OpenTimelineIO](https://github.com/AcademySoftwareFoundation/OpenTimelineIO) 0.18.1（Apache-2.0，`track_algo.py` 非破坏性裁剪与转场保护思路）、[MLT `mlt_playlist.c`](https://github.com/mltframework/mlt/blob/master/src/framework/mlt_playlist.c)（LGPL-2.1-or-later，移位/缩切/拆镜概念）、[Kdenlive `timelinemodel.cpp`](https://github.com/KDE/kdenlive/blob/master/src/timeline2/model/timelinemodel.cpp)（GPL-3.0-only，联动轨与回退保护思路）、[Pitivi `timeline.py`](https://github.com/pitivi/pitivi/blob/master/pitivi/timeline/timeline.py)（LGPL-2.1-or-later，涟漪与吸附思路）、[`auto-editor` `edit.nim`](https://github.com/WyattBlue/auto-editor/blob/master/src/edit.nim)（Unlicense，音量阈值分段思路）。
- **剪辑理论与教材参考**：[Yale Film Analysis · Part 4: Editing](https://filmanalysis.yale.edu/editing/)（连续性剪辑、正反打、交叉剪辑、视线/图形/动作匹配、长镜与节奏）、[Apple Final Cut Pro 官方中文手册：创建拆分编辑](https://support.apple.com/zh-cn/guide/final-cut-pro/ver1632d82c/mac)（J/L-cut 拆分概念）、[Walter Murch《In the Blink of an Eye》出版简介](https://www.silmanjamespress.com/shop/filmmaking-directing/in-the-blink-of-an-eye2nd-edition/)（仅参考出版页六维取舍框架，未通读全书原文；Adobe/Blackmagic 教材页未成功访问），以及工作台既有 [通用剪辑](general-editing.md)、[审美思维](aesthetic-thinking.md) 与 [运镜节奏](camera-transitions-rhythm.md)。
