# 企业宣传片全流程实战（策划分镜 → 多源整合 → 流畅组接 → 调色交付）

> **一键工程预设与审片门禁**：起稿调用 **`openedit style-profile scaffold --profile corporate_promo`**（`1920×1080 @ 25fps`，`streaming_aac`），交付前跑 **`openedit audit --profile corporate_promo`** 自动拦截特效转场超标（硬切需 `>= 85%`、全片特效转场 `<= 4` 处）、`A→B→A` 孤立回弹与字幕多余句号。过往 12 条教程及标杆案例实测见 [企业宣传片标杆与案例库](cases/corporate-cases.md)。

## 一、片种分流与多源素材合规

- **企业/工厂/政企/文旅**：重**空间逻辑、叙事逻辑、景别逻辑**（外景 → 设备工艺 → 研发 → 团队）；文旅按 `3s → 2s → 1s` 渐密，外贸忌空洞大词与老板仰望，突出真实工艺与人情味。对内按场地/内容/景别/人物/道具/参考图 6 列拆镜，严禁虚构数据。
- **7 类多源素材工具**：`stock`（仅取城景/氛围声，禁假冒产线，见 [商业展示规范](styles/commercial.md)）+ `gflow bridge/image`（缺过渡时抽首尾帧补镜，禁带配乐，见 [Flow 指南](gflow.md)）+ `colab-sr --normalize`（低清/老片超分统一为 8-bit CFR）。

## 二、声画骨架、经典组接与防跳脱红线

1. **音频骨架**：自然/车间空镜先裸铺 `4–15s` 实景拟音后再进音乐；人声用 `separate` + `ducking`，统一 `audio-master --preset streaming_aac`（`-14 LUFS / -1.8 dBTP`）。
2. **经典接法与调色**：开篇 `AA+BBB`（宏观 `3–5s` 接微距 `1.5–2s`）；外景转内景用同向推镜或大空间淡入；多源素材先统一 Rec.709 / `motion-analyze --make-lut` 拉齐色温（消费食品弃暗黑工业风，亮底字幕切换深色并关暗晕框）。
3. **破除跳脱六条铁律**（配合 [声画桥接与信息错位](creative-knowledge-techniques.md#声画桥接与信息错位)）：
   - **空间成组（0 回弹）**：新空间至少停留 `2–3 镜 / >=3.5s`（全→中→特），禁 `A→B→A` 按词闪切；
   - **硬切为主**：`>=85%` 干净硬切，全片 `shader-fx`/溶解 `<=4` 处，切口对齐 `1–2` 帧动势与视觉焦点；
   - **声桥粘合 + 拆长段**：下镜声音/首词提前 `0.3–0.6s` 先入；长多镜 AI 视频必按内切边界拆成 `1.3–4.0s` 单镜，章节小标横跨同组多镜保持稳定。

## 三、无框商业印刷排版与中段物理防穿帮审片

1. **零网页 UI 盒子红线**：严禁半透明圆角描边盒（`border-radius + border`）、红/蓝胶囊按钮套娃、`01 —` 序号与假英文眉标（`SUPPLY CHAIN STRENGTH`）、左右顶角双框夹击；按画面负空间明暗用素白金字或深炭黑（`#221413`）+品牌红无框直印（优选 `NotoSerifSC-VF` 700–800 + `1px` 细线，亮顶棚禁垫大块白雾遮罩防擦发顶）；`audit --profile corporate_promo` 自动拦截 **`web_ui_typography_cliche`**。
2. **字幕防描边吞白芯**：FilmCraft `graphics.newText` 读 `font` + `bold`（忽视单独 `font_path`），细体高描边会向内吞没白字；统一用粗体（如 `Microsoft YaHei` + `bold: true`）配极细描边（`stroke_width <= 1.2`）或纯投影，必抽深色衣物与亮白台面 `1:1` 预览核字；自动拦截 **`caption_stroke_swallow`**。
3. **中段 `45%` 动作与人-物连接必审**：`audit --contact-sheet` 自动抽每镜中段（`~45%` 处避开静态首帧），配合高危交互镜头 `0.5s` 密帧 `1:1` 严查门扇/把手物理连接、透明玻璃跨门梁穿模及近景袋面伪汉字。
