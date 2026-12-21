# 导演场记级提示词架构与低预算高命中制片手册

本手册提炼自 **340 份公开画布（特别聚焦低预算爆款与高密度真人格斗原版提示词）** 的逐字拆解，将「**空间坐标系 + 道具账本 + 参考图权限 + 口型锁 + 反轮流摆姿势物理锁**」以及「**俯视/多角度破站桩 + 草稿短镜/微距补镜/局部重拍 + 立意反差自检**」固化为可编译、可默认安检的工作台标准。

可执行模板与门禁入口：`openedit prompt-craft list --category prompt_blueprints`｜`route --genre <片型>`｜`compile --prompt-template <模板ID>`｜`lint --shots shots.json`。

---

## 一、为什么低预算更要写 3,000 字场记级提示词？

写几千字精密的场记级提示词花的是 **`0` 积分**。实测标杆证明，低预算想打出院线感，核心不是砸钱重抽，而是把钱花在刀刃上、把 1 条 `20–30s` 镜头当成一场完整 `8–15` 镜小戏写透：

- **《挺好的》**（全片仅 **`9` 条**视频）：单条 `24s` 内写出 **`3,192` 字**，含座位关系锁 + **`15` 个编号正反打镜头** + 精准停顿与克制微表演。
- **《棋局之外》**（4 分钟院线质感）：全片仅 **`6` 条**视频，前期磨透多张静帧与分镜。
- **《你不要过来啊！》**（仅用 **`1` 张参考图**）：单条 `45s` `19` 镜硬核真人格斗写出 **`11,443` 字**，靠四层立体空间动线、三反派差异化打法、超广角速度装置与持久破坏撑起全场。

---

## 二、文戏场记级模板（`drama_script_supervisor`）

适用于 `20–30s` 单场正反打文戏、强反转对话与微表情叙事，固定包含 7 个正向模块（**用正向锚点描述，避开单通道“粉红大象”堆砌否定词**）：

1. **【剧情目标与立意反差】**：明确观众这一条必须看懂的 1–3 件事与情绪落点。
2. **【参考素材职责与权限】（`REFERENCE AUTHORITY`）**：声明每张参考图唯一职责（人物外貌/干净空景/道具净图），明确**“为外貌、服装与空间唯一权威；仅允许动作、姿态、视线、自然微表情与衣料随剧情变化”**。
3. **【空间基准与坐标系】（`LOCATION MAP`）**：锁死画左/画中/画右站位、座位、朝向、米数距离与光源方位，附铁律：**“镜头换向只改画面左右，不改实际位置。”**
4. **【起始状态与道具账本】（`PROP LEDGER` + 接触受力）**：精确追踪关键道具在每段时间戳归属哪只手/口袋（如 `0–13.8s 在右侧围裙口袋 → 13.8–14.6s 右手取出 → 14.6s 起一直握在右手`），写明指腹接触、压按与重心反馈。
5. **【`SPEAKER LOCK` 口型锁】**：每句台词写明**“只有当前说话人产生口型，其余在场角色全程保持自然闭口状态，微表情异步回应”**，根治背景人物乱张嘴。
6. **【光学与运镜纪律】**：锁定离散视角度数（如 `63° / 47° / 29° / 18° FOV`）与物理推进速度（室内 `1 km/h`、外景 `2 km/h`），明确克制微摇或平稳固定。
7. **【逐镜微表演与停顿 + `HARD CUT`】**：不写油腻大悲大喜，改写**克制微表演**（如“眼神轻微变化、嘴微张、像平静汇报调查结果”），情绪落点留 **`0.5s` 停顿**让台词落地，切镜处显式标 **`HARD CUT`**。

---

## 三、硬核动作物理级模板（`action_physics_choreography`）

适用于 `12–45s` 真人近身搏杀、武侠对决与多战区追逐，专门封死 AI“轮流摆姿势过家家 + 莫名慢放 + 场景复位”三宗罪：

1. **【开场零废戏与 `1×` 极速锁】**：锁死**“全程 `1×` 真实极速连续攻防，开场一秒内落下首招”**，消除子弹时间慢放与无意义起手摆架。
2. **【参考图权限与武器手别锁】**：严格锁定生理左手/右手握持武器与唯一数量，保持全程一致、不互换左右手。
3. **【反轮流摆姿势物理锁】**：写明**“双方真实连续攻防、遵循体重重心物理与失衡卸力、整段招式丰富少重复；勾拳肘击短促打乱节奏、符合真实体重差；伤势持续影响呼吸、动作与重心，维持疲惫态”**。
4. **【多战区空间推进与持久破坏】**：规划 `3–4` 层空间纵深动线（如 `酒桌入口 → 双柱窄道 → 后堂柜台 → 门廊雨地`），声明**“环境破坏只增不减，打翻桌凳与碎裂器皿维持损毁态不复位、不消失”**。
5. **【贴身动态摄影与速度装置】**：拒绝 5 米外全景看戏，写死 `35mm` / `8–14mm` 贴身手持跟拍、过柱前景遮挡切镜、贴脸过肩急甩与撞击震镜；每镜至少携带一个速度装置（动态拖影 / 甩镜模糊 / 广角畸变）。
6. **【纯物理现场音】**：保留撞击、急促呼吸、木裂与衣料摩擦同期声，洁净无字、无背景音乐。

---

## 四、俯视 / 多角度分镜图破站桩（`Top-down → Multi-Angle`）

只喂 1 张正对门口的空景图，模型为了不穿帮就会把机位和演员焊死在原地 2 平米。破局路径：

- **复杂室内 / 3 人+ / 多机位 / 打戏**：先生成 **1 张俯视平面图（`top_down_plan`）** 锁定门窗、桌凳、立柱与动线，再由俯视图衍生 **`3×3` 九宫格多角度平视分镜并拆为单张图**，或直接补齐 **`2–3` 张不同角度纯净无人空景**（如入口正视、双柱窄道纵深、后堂柜台侧深）。
- **结构化登记**：在 `cast-bible.json` 的 `environments[]` 下填写 `top_down_plan` 与 `angle_plates`（支持字典或列表），并在 `shots.json` 标记 `top_down_plan` / `angle_plate` 或拉开不同 `camera_angle`，即可通过三脑默认检查（否则超过 3 镜同景单机位会触发 `Single-angle blocking lock warning`）。

---

## 五、草稿短镜 + 微距补镜 + 局部重拍机制（`Draft → Hero → Micro-Insert`）

低预算最稳的制片漏斗，绝不靠 3 条长毛片一发入魂：

1. **草稿探路筛戏（`Draft/Fast`）**：拿不准的走位、新角色口型与运镜构图，先放低价草稿/快速档试拍验证，过关后再升旗舰精出。
2. **主力段合理打包**：通过验证的文戏/同场多机位，按平台一口价甜蜜区打包 `20–30s` 场记级多镜（1 条顶 3–4 个独立碎镜）。
3. **`3–5s` 微距补镜（`micro_insert_bridge`）**：长镜之间（`>=8s` 接 `>=8s`）用**视频截帧**作为起始参考，补一条 `3–5s` 手部、道具、茶杯或眼神微距过场，留足 `0.3–0.8s` 余韵顺滑桥接；`paper_edit.json` 会自动标出 `recommended_micro_inserts` 与 `production_tier`。
4. **局部外科重拍**：预留 **`15%–25%`** 机动额，某几秒出错只切出失误单镜按 `micro_insert_bridge` 局部重拍替换，绝不整幕推倒重烧。

---

## 六、立意反差自检（`Premise Contrast Gate`）

决定作品能不能被观众记住的，永远是**立意反差**而不是特效堆砌（而且想好立意花 **`0` 积分**）。开机前在 `shots.json` 顶层填写 `premise_contrast`（或单镜 `contrast_hook` / `twist`），优先检查是否命中任一高口碑反差结构：

- **身份 / 场景错位**：如十位古人站进当代 Live House 陪加班打工人唱歌；
- **信息与真相反转**：如《挺好的》父母以为在谈假设，其实外星人平静报出“他今天失业了”；
- **宏大与日常反差**：如史诗神明劈山护谷，最后 8 秒切回暖灯木桌奶奶端白米饭；
- **期望落空与黑色幽默**：如严肃调查腔调汇报最刺痛的日常真相。

缺少 `premise_contrast` 且全分镜无可见反差/反转节拍时，`openedit prompt-craft lint --shots shots.json` 会默认亮出 `[Screenwriter] Premise-contrast warning` 提醒先磨好故事钩子再花钱生片。

---

## 七、实拍避坑、声画闭环与视觉小神技（6 条补遗）

1. **去 AI 金句腔与反派辨识度**：对白改大白话、半截话与真实停顿（`lint_ai_cliche_dialogue` 默认预警格言口号）；反派写生活化造型特征（如板寸花衬衫叼烟壮汉/灰鸭舌帽瘦小跟班）避免全剧反派撞脸。
2. **删干扰图 + 构图解绑**：413 组重抽第一大修正是**减参考图**而非堆图；参考控在 `<=4–6` 张（`>=7` 张触发 `Reference overload warning`）。借场景图只取光色氛围时，必写「不沿用原图构图，重新设计本镜视角」。
3. **首段干声自回灌 + 短剧清澈混音**：首条过关后用 `canvas extract-voice` 抽 `3–5s` 干声，通过 `--ref-audio` 锁住后续场次音色（正文写“仅取嗓音音色，不复读录音内容”）；后期 BGM 配 `audio-master --eq-role bgm_under_dialogue --sidechain <人声>`（`HPF 200Hz` + 低对白 `18–22dB`），人声配 `--eq-role dialogue_clarity`（`2–4kHz` 提清 + 轻压）。
4. **视频截帧补微距镜 + 默认 24fps CFR**：`canvas extract-frame` 一键截尾帧直连 `micro_insert_bridge`；`canvas generate` 默认 `24fps` CFR 并透传 `duration` / 首尾帧至全量发前安检。
5. **3 个低成本视觉神技**：① 首尾帧材质同构无缝转场（如黑蛋糕撒糖粉 → 黑岩山脊落雪）；② 俯视图画红线箭头轨迹标注（明写“成片不出现任何红线标注”）；③ 复杂切镜该拆就拆，勿硬撑一镜到底。
6. **3 条模型字面死穴**：① 换装必须连鞋履与配饰写全；② 枪击/飞射物写“弹孔与反作用力”不写飞行子弹；③ 群演/追兵冲过主角必写“只从身侧呼啸奔过、不攻击不接触”行为铁则。

---

## 八、可执行 CLI 速查

```powershell
# 1. 查看 3 套场记级/物理级/补镜提示词模板
openedit prompt-craft list --category prompt_blueprints

# 2. 按片型拉取开工行动卡（自动附 prompt_blueprint / blocking_breakout / low_budget_iteration / premise_contrast_gate）
openedit prompt-craft route --genre short_drama

# 3. 编译文戏场记级或硬核动作物理级多镜提示词
openedit prompt-craft compile --model seedance-2.6 --prompt-template drama_script_supervisor --subject "母子露台对话" --dialogue "后面的我忘了" --duration 20 --ref char_a.png --ref env_a.png
openedit prompt-craft compile --model seedance-2.6 --prompt-template action_physics_choreography --subject "两人雨夜茶肆搏杀" --duration 15 --ref env_z1.png --ref env_z2.png --ref char_a.png

# 4. 默认全检分镜（自动跑立意反差、单机位站桩、微距补镜节奏与空间/道具/口型锁）并生成纸面粗剪
openedit prompt-craft lint --shots shots.json --paper-edit-out paper-edit.json

# 5. 画布 0 积分截尾帧补微距镜 + 抽首段干声自回灌 + 短剧清澈混音
openedit canvas extract-frame --project demo --from-node s1 --id s1_tail
openedit canvas extract-voice --project demo --from-node s1 --id voice_a --start 0.5 --duration 4.0
openedit audio-master --input bgm.wav --out bgm_eq --preset streaming_aac --eq-role bgm_under_dialogue --sidechain voice_a.wav
openedit audio-master --input voice_a.wav --out vox_eq --preset streaming_aac --eq-role dialogue_clarity
```

关联手册：[提示词编译手册](prompt-compilation-craft.md)｜[分镜调度与动作四铁律](storyboard-blocking-camera.md)｜[全片型剧本写作](screenwriting-craft.md)｜[LibTV 画布工作流](libtv-canvas-workflows.md)。
