# 景别、人物与空间中的文字编排（代码路由版）

> `JL-01..JL-07` 的字中视频、分区变色、三段花字、逐字动效及口播双层重点词已全部转为代码配方；详细参数表见 [动效配方库](recipes.md)。

| 文字与画面关系 | 首选代码配方 / 操作 | 规范要点 |
|---|---|---|
| 字形内透视流动视频（海报镂空） | `overlays[].recipe = "text_video_knockout"`（AE/EffectCraft）或 `"text_matte_dissolve"`（HyperFrames） | 文字作 Alpha 轨道遮罩直填活视频，禁止手工烘焙不可修改图片 |
| 人物/色块穿过文字自动反色变色 | `zone_matte_motion`（多分区遮罩）或 `subject_interleave_stage`（前后穿插） | 字形与遮罩同中心绑定，避免位移后文字边界露缝；层序见 [合成执行顺序](green-screen.md#原生执行顺序) 与 [字形/材质组内合成](technique-combinations.md#三类遮罩不能混用) |
| 口播大字 / 双级重点标注 | `two_tier_keyword_callout`、`kinetic_text`（5 种文字动画器）、`fancy_callout` | 单左轴对齐；数字可单独放大高亮；不叠满屏多层字干扰主体阅读 |
| 主讲人 / 语音同期重点词 | `rough-cut --karaoke-mode` / `captions --stress-audio` | 用能量/停顿驱动字号和色块变化，句末按频道规范去句号 |

### 从句子到可执行排版

- 先确定最终定格构图、明暗对比和足够阅读的停留时间，再补入场和退场动画，不用花哨转场遮挡正文阅读。
- 多层合成必须分清作用层序：字符内材质/遮罩先在组内解决，人物前景再决定遮挡前后；用户嫌文字突兀时，依次排查“是否抢主视觉 → 是否与画面运动同中心 → 退场是否随镜头切换自然收干净”。

### 院线电影排版防 AI/UI 味红线

- **禁止 UI 模板 clichés**：不用 `// 01` 序号、洋泾浜英文眉标（`CASE FILE`、`LAW & HUMANITY`）、圆角描边徽章框、霓虹渐变装饰线、监视器 HUD 取景框，以及对白字幕高饱和花字变色。
- **华语院线实拍气质**：暗部留白优先用竖排主创字（`writing-mode: vertical-rl`），主标选用重雕版宋（`NotoSerifSC-VF` 900）、书法（`STXINGKA`）或档案仿宋（`STFANGSO`）配微胶片颗粒与光学虚焦拉实动效；底部对白字幕统一用暖象牙白（`#EAE6DC`）去句末句号压进遮幅安全区。
