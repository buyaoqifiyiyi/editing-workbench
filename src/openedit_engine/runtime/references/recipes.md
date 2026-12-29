# 纯开源剪辑手法映射表与 EffectCraft 动效配方库

本指南将常见“商业剪辑/特效”创作手法直接映射到 **FilmCraft** 时间轴/调色/合成字段、**EffectCraft** `overlays[].recipe` 声明式透明叠层配方（编译为 ProRes 4444 RGBA `.mov` 自动合入主时间轴），以及离线音视频辅助命令。

> 证据边界：配方校验与 ProRes 4444 渲染证明合成结构、Alpha 通道与静帧构图合法；真实片源的阅读停留、色键边缘及连续视听节奏仍须结合 `preview` 与导出结果核查。

## 纯开源剪辑手法映射表

| 创作手法 | 纯开源实现方案 | 关键参数 / 命令入口 | 说明与边界 |
|---|---|---|---|
| 动态标题卡（底框 + 强调线 + 主副标题） | `overlays[].recipe: "title_card"` | `title`, `subtitle`, `highlights`, `text_preset`, `glow` | `Linear Wipe` 揭示底板，`dropShadow` + 可选发光 |
| 人物 / 章节下三分之一条（Lower Third） | `overlays[].recipe: "lower_third"` | `title`, `subtitle`, `align`, `position_y`, `accent_color` | 左/右安全区对齐，竖条伸缩 + 文字滑入 |
| 同句多色重点词弹字强调 | EffectCraft `recipe: "keyword_callout"` 或 FilmCraft `captions[]` | `highlights: [{start, end, color}]`, `text_preset` | 无需复杂入场用 FilmCraft；需弹性文字预设与发光用 `keyword_callout` |
| 卡点闪白 / 切点提亮冲击 | `overlays[].recipe: "beat_flash"` | `peak_time`, `peak_opacity`, `blend_mode: "Add"` | 在切点/重音峰值叠 `Add`/`Screen` 混合模式 |
| 影院黑边遮幅（入画 / 收回） | `overlays[].recipe: "cinematic_bars"` | `bar_ratio`, `animate_in`, `animate_out` | 位于高轨，避免压住关键脸部与底栏字幕 |
| 极简杂志毛玻璃穿搭 / 主题标签 | `overlays[].recipe: "frosted_glass_tag"` | `title`, `kicker`, `swatch_color`, `theme_mode`, `corner`, `tilt_deg` | 低饱和克制胶囊、同色系色点、明暗双模与防裁字自适配宽度 |
| 教程 / 章节进度条 | `overlays[].recipe: "progress_banner"` | `label`, `progress_start`, `progress_end`, `position` | 随段时长线性 `Linear Wipe` 推进 |
| 章节大标题开场（编号徽标 + 分隔线） | `overlays[].recipe: "chapter_opener"` | `title`, `badge`, `subtitle`, `card_style`, `highlights` | 居中卡片或极简悬浮风，带发光/投影与渐退 |
| 透明内框画中画边框（PiP 边框） | `overlays[].recipe: "pip_card"` | `corner`, `title`, `width_ratio`, `aspect`, `border_color` | 内框 100% 透明 Alpha，兼容横屏与竖屏四角安全区 |
| 双栏 / 三栏透明分屏分割线与角标 | `overlays[].recipe: "split_screen_frame"` | `layout: "vertical_2 \| horizontal_2 \| vertical_3"`, `labels` | 面板内保持全透明 Alpha，仅绘制分割线与可选角标 |
| 双色斜切擦除转场 | `overlays[].recipe: "wipe_transition"` | `direction`, `angle_offset`, `feather`, `peak_hold` | 双重 `Linear Wipe` 透明→全遮挡→透明过渡 |
| 跨镜光流甩镜过渡 | `overlays[].recipe: "whip_transition"` | `clip_a`, `clip_b`, `direction`, `cut_ratio`, `blur_length` | `MotionTile` + 方向模糊 + 光学畸变 + RGB 色散 + 回弹 |
| 重拍冲击与速度坡道 | `overlays[].recipe: "impact_punch"` | `clip`, `peak_time`, `scale_kick`, `time_remap_keys` | 径向模糊 + 阻尼震颤 + 胶片颗粒 + 可选贝塞尔变速 |
| 3D 相机前后景视差场景 | `overlays[].recipe: "parallax_3d_scene"` | `background`, `foreground`, `title`, `clones`, `orbit_rings` | `twoNode` 3D 相机 + Z 轴视差 + 可选虚影分身与光环 |
| 镜面 / 门框穿镜双区融合合成 | `overlays[].recipe: "portal_mirror_composite"` | `background`, `foreground`, `portal_quad`, `mode`, `reflection`, `sheen` | 镜内外双区遮罩 + 冷青玻璃融入 + 同步镜面反射 + 扫光高光 |
| 人物动势渐变残影分身拖尾 | `overlays[].recipe: "ghost_clone_echo"` | `foreground`, `clones`, `step_delay`, `spread_x`, `tint_color`, `blend_mode` | `2..6` 层延时偏移动态残影 + 双色渐变染色 + 柔焦与发光 |
| 前景遮挡擦除 / 匹配推进转场 | `overlays[].recipe: "match_cut_mask_wipe"` | `clip_a`, `clip_b`, `wiper`, `direction`, `angle_deg`, `feather_px`, `zoom_bridge` | 斜切羽化擦除 + 微推镜头桥接 + 光带接缝 + 可选前景穿梭遮挡物 |
| 渐进分屏与几何窗口揭示 | FilmCraft `clips[].mask` + `keyframes` | `shape`, `center`, `size`, `feather`, `keyframes` | 传 `feather: 0` 覆盖 FilmCraft 默认 10px 羽化 |
| 绿幕 / 蓝幕 / 单色键合成与前后穿插 | FilmCraft `clips[].chroma` + 复制前景同源上轨 + `mask` | `method: "ultra_key" \| "color_key"`, `key_color`, `spill` | 复杂非单色背景人物用 `openedit matting` 转 ProRes 4444 RGBA |
| 多轨成组旋转、缩放与统一调色 | FilmCraft `composites[]` 或 EffectCraft 合成叠层 | `tracks`, `transform`, `keyframes`, `grading`, `mask` | 在 `clip.nest` 嵌套片段外层统一施加运动与校色 |
| 一级/二级调色、色轮与局部校色 | FilmCraft `clips[].grading` | `saturation`, `wheels`, `red_hsl`, `hue_vs_*`, `local_circle` | `local_circle` 自动挂载至 Lumetri 椭圆遮罩 |
| 自动拍点标记、BGM 闪避与响度统一 | `music-structure` / `beats` / `beat-apply` / `sfx` / `ducking` | `audio[].beat_marks`, `fade_in`, `fade_out`, `loudness` | `loudness` 经 `essentialSound.setType` + `autoMatch` |

---

## 44 个内置 EffectCraft 声明式配方（`overlays[].recipe`）

在 `edit-plan.json` 的 `overlays[]`（或 `render-overlay --spec ...`）中直接声明 `recipe` 与 `params`，无需手写长 `layers` 数组或 JSX 脚本；注意**不能与 `layers` 或 `script` 混用**，且画布尺寸/安全区按当前项目 `width` / `height` 自适应缩放；引用本地素材的配方（`whip_transition`、`velocity_cut`、`impact_punch`、`parallax_3d_scene`、`hero_ring_cutout`、`portal_mirror_composite`、`ghost_clone_echo`、`match_cut_mask_wipe`，以及新增的 `ink_impact_flash`、`ribbed_glass_refraction`、`cutout_jitter_outline`、`freeze_pose_trail`）同样经 `.provenance.json` 校验并入 `素材来源.md`。支持 **8 套当代主题令牌**（`STYLE_THEMES`：`editorial_scrapbook` / `neon_cyber` / `cinema_clean` / `swiss_editorial` / `brutalist_kinetic` / `film_noir_warm` / `mixed_media_zine` / `luxury_minimal`，已淘汰旧版 `#0F172A + #38BDF8` 默认蓝黑盒）。原有 32 套配方叠加新增 12 套 AE 机制衍生特效配方（7 原生等价 + 5 商业近似，完整 111 项映射与 EC 0.27.0 实机边界见 [EC 视效技法目录](ec-ae-vfx-catalog.md)），共计 **44 套**。

### 1. `title_card` — 居中主副标题卡片

- **必填**：`title`（`<= 200` 字符）
- **可选**：`subtitle`（`<= 240`）、`theme`（8 套当代主题之一）、`highlights`（`[{start, end, color}]` 非重叠字符区间）、`accent_color`（默认主题色或 `#E5A95C`）、`text_color`（`#F4F1EA`）、`bg_color`（默认主题色或 `#0A0A0C`）、`bg_opacity`（`0..100`，默认 `82`）、`stroke_color`（`#0A0A0C`）、`glow`（默认 `false`）、`text_preset`（`none|typewriter|fadeUpCharacters|bounceInWords|trackingIn|scramble|blurIn|jitter|dropInLines`，默认 `fadeUpCharacters`）、`position_y`（`0.1..0.9`，默认 `0.5`）。

```json
{
  "name": "hero_title",
  "track": "overlay",
  "start": 0.2,
  "duration": 2.4,
  "recipe": "title_card",
  "params": {
    "title": "开源双核剪辑引擎",
    "subtitle": "FilmCraft + EffectCraft 声明式工作流",
    "highlights": [{"start": 0, "end": 4, "color": "#FACC15"}],
    "accent_color": "#38BDF8"
  }
}
```

### 2. `lower_third` — 人物 / 章节下三分之一条

- **必填**：`title`（`<= 120` 字符）
- **可选**：`subtitle`（`<= 180`）、`theme`、`accent_color`（默认主题色或 `#E5A95C`）、`bg_color`（默认主题色或 `#0A0A0C`）、`bg_opacity`（`84`）、`text_color`（`#F4F1EA`）、`align`（`left` | `right`，默认 `left`）、`position_y`（`0.15..0.92`，默认 `0.83`）。

```json
{
  "name": "speaker_lt",
  "track": "lower",
  "start": 1.0,
  "duration": 2.6,
  "recipe": "lower_third",
  "params": {
    "title": "主讲人 · 张工",
    "subtitle": "架构设计 / 无头批量合成演示",
    "align": "left"
  }
}
```

### 3. `keyword_callout` — 重点词动效弹字

- **必填**：`text`（`<= 160` 字符）
- **可选**：`theme`、`highlights`、`color`（`#F4F1EA`）、`stroke_color`（`#0A0A0C`）、`stroke_width`（`0..24`，默认 `3`）、`size`（`16..300`，默认随分辨率自适应）、`glow`（默认 `false`）、`text_preset`（默认 `bounceInWords`）、`position_y`（`0.1..0.9`，默认 `0.72`）。

### 4. `beat_flash` — 节拍闪白冲击

- **可选**：`color`（默认 `#FFFFFF`）、`peak_time`（相对叠加层起点的本地秒数，默认 `0.35 * duration`）、`peak_opacity`（`1..100`，默认 `85`）、`blend_mode`（`Add` | `Screen` | `Overlay` | `Normal`，默认 `Add`）、`glow`（默认 `true`）。

### 5. `kinetic_text` — 逐字动效标题

用 `text` 指定标题，按 `style` 选择逐字弹入、字距展开或随节拍高亮。使用 `beats` 提供本地时间轴上的节拍点。

### 6. `line_draw` — 路径描边

用 `points` 提供归一化坐标，`draw` 控制绘制时长，`erase` 控制末尾擦除时长。

### 7. `cinematic_bars` — 影院黑边遮幅

- **可选**：`bar_ratio`（上下单边占画高比例 `0.02..0.30`，默认 `0.11`）、`color`（默认 `#000000`）、`animate_in`（入场滑入秒数）、`animate_out`（退场滑出秒数，默认 `0.0`）。

### 8. `progress_banner` — 章节进度条

- **可选**：`theme`、`label`（`<= 120` 字符）、`progress_start` / `progress_end`（`0..1`，默认 `0.0` → `1.0`）、`bar_color`（默认主题色或 `#E5A95C`）、`track_color`（`#1C1C22`）、`text_color`（`#F4F1EA`）、`position`（`top` | `bottom`，默认 `bottom`）。

### 9. `chapter_opener` — 章节大标题开场

- **必填**：`title`（`<= 120` 字符）
- **可选**：`badge`（`<= 24`，默认 `"01"`）、`subtitle`（`<= 200`）、`highlights`、`card_style`（`card` | `minimal`，默认 `card`）、`accent_color`、`text_color`、`bg_color`、`bg_opacity`（`78`）、`glow`、`text_preset`、`position_y`（`0.15..0.85`）。

### 10. `pip_card` — 透明内框 PiP 装饰框

- 用于画中画（PiP）悬浮窗边框装饰。**可选**：`title`（角标标题，`<= 80`）、`corner`（`top_left` | `top_right` | `bottom_left` | `bottom_right`，默认 `bottom_right`）、`width_ratio`（`0.18..0.65`，默认 `0.32`）、`aspect`（`0.4..2.5`，默认 `1.7778`）、`border_color`、`border_width`（`1..24`，默认 `6`）、`bg_color`、`text_color`、`glow`（默认 `false`）。框内保持 `alpha=0`，不遮挡下方视频轨。

### 11. `split_screen_frame` — 多栏分屏分割框

- **可选**：`layout`（`vertical_2` | `horizontal_2` | `vertical_3`，默认 `vertical_2`）、`divider_color`（`#FFFFFF`）、`divider_width`（`2..32`，默认 `6`）、`labels`（与栏数匹配的 `2` 或 `3` 项文字数组，每项 `<= 40` 字符）、`badge_color`、`text_color`、`animate_in`。

### 12. `wipe_transition` — 双色斜切擦除转场叠层

- **可选**：`theme`、`direction`（`left` | `right` | `up` | `down`，默认 `left`）、`color`（主色 `#0A0A0C`）、`accent_color`（先导条色 `#E5A95C`）、`angle_offset`（`-35..35` 度，默认 `12`）、`feather`（`0..100`，默认 `16`）、`peak_hold`（中点满屏覆盖比例 `0..0.5`，默认 `0.12`）。

```json
{
  "name": "chap_01",
  "track": "overlay",
  "start": 0.0,
  "duration": 2.2,
  "recipe": "chapter_opener",
  "params": {"badge": "PART 01", "title": "开源剪辑工作流", "subtitle": "支持 22 套透明与 Hero 配方"}
}
```

### 13. `whip_transition` — 跨镜光流甩镜过渡（素材 Hero 配方）

- **必填**：`clip_a`（出画素材路径）、`clip_b`（入画素材路径）。
- **可选**：`direction`（`left` | `right` | `up` | `down`，默认 `left`）、`cut_ratio`（`0.15..0.85`，默认 `0.35`）、`scale_kick`（`100..160`，默认 `118`）、`blur_length`（`0..200`，默认 `90`）、`optics_fov`（`0..120`，默认 `54`）、`chromatic`（`0..60`，默认 `22`）、`glow`（默认 `true`）。自动启用 `motion_blur: true`。

### 14. `velocity_cut` — AE 速度曲线跨切点动势接力（素材 Hero 配方）

- **必填**：`clip_a`（出画素材路径）、`clip_b`（入画素材路径）。
- **可选**：`mode`（`zoom_in` | `zoom_out` | `slide_left` | `slide_right` | `slide_up` | `slide_down` | `spin_cw` | `spin_ccw`，默认 `zoom_in`）、`cut_ratio`（`0.2..0.8`，默认 `0.48`）、`velocity_curve`（`expo` | `snap` | `overshoot`，默认 `expo`）、`strength`（`0.3..2.0`，默认 `1.0`）、`drift_scale`（`0.0..0.15` 落位后持续微呼吸漂移，默认 `0.05`，绝不死停）、`blur_strength`（`0..120`，默认 `48`）、`optics_fov`（`0..95`，默认 `52`）、`chromatic`（`0..28`，默认 `9`）、`glow`（默认 `false`，`true` 时施加柔和高光微闪）、`time_ramp_boost`（`1.0..4.0` 可选源 `timeRemap` 速度坡道，默认 `1.0`）、`settle_to_100`（默认 `false`，设 `true` 强制首尾精确回到 `100%` 缩放与 `0°` 旋转并扩展镜像 `MotionTile` 至 `230%`/`185%`，消除覆盖主轨 V1 时的接缝跳变与黑边）。自动开启 `motion_blur: true` 与 `motiontile` 镜像扩边。

### 15. `impact_punch` — 重拍冲击与可选 `timeRemap` 速度坡道（素材 Hero 配方）

- **必填**：`clip`（本地视频/图像路径）。
- **可选**：`peak_time`（`0..duration`，默认 `0.0`，`0` 为落拍瞬间冲击，`>0` 为先推近到峰值爆发再回稳）、`scale_kick`（`100..180`，默认 `136`）、`shake_px`（`0..80`，默认 `18`）、`optics_fov`（默认 `58`）、`radial_blur`（默认 `18`）、`chromatic`（默认 `24`）、`grain`（`0..2.0`，默认 `0.30`）、`glow`（`0..2.0`，默认 `0.35`）、`time_remap_keys`（`[{time, value}]` 递增源时间曲线，提供时自动开启 `bezier` 变速重映射）。

### 16. `parallax_3d_scene` — 真 3D 相机 + Z 轴前后景视差场景（素材 Hero 配方）

- **必填**：`background`（后景层路径，置于 `z=+320`）、`foreground`（ProRes 4444 RGBA 透明前景，适配 `matting` 或 `depth --parallax-layers` 输出，置于 `z=0`）。
- **可选**：`theme`、`title`（`<= 120`）、`subtitle`（`<= 160`）、`accent_color`（默认 `#E5A95C`）、`secondary_color`（默认 `#D97757`）、`bg_exposure`（`-3..3`，默认 `-0.5`）、`camera_pan_x`（`-400..400`，默认 `90`）、`camera_zoom_delta`（`-400..400`，默认 `90`）、`clones`（默认 `false`，左右虚影分身）、`orbit_rings`（默认 `false`，前后 3D 能量环绕光环）。

### 17. `hero_ring_cutout` — 抠像破框 + 旋转机械圆环 + 拉焦登场（素材 Hero 配方）

- **必填**：`foreground`（本地 RGBA / ProRes 4444 透明人物前景，如 `openedit matting --bottom-feather 0.12 --defringe 1` 输出）。
- **可选**：`background`（省略时直接透明叠加在 FilmCraft 主视频轨之上）、`theme`（`editorial_scrapbook|neon_cyber|cinema_clean`）、`title` / `subtitle`（自动带暗底档案衬卡）、`accent_color`、`secondary_color`、`bg_color`、`ring_count`（`1..3`，默认 `2`）、`ring_speed`（`-360..360` deg/s）、`focus_pull_s`（入场高斯拉焦时长 `0..2.0`s）、`focus_pull_blur`（初始虚焦半径 `0..60`）、`fg_scale`（`50..160`）、`fg_offset_x`/`fg_offset_y`（`-0.4..0.4`）、`glow`。

### 18. `editorial_card` — 透明内框多栏剪贴簿卡片边框

- **可选**：`theme`、`panels`（`1..3` 栏，框内保持 100% 透明 Alpha 直透主视频）、`labels`（各栏左下暗底角标数组）、`header`（顶部档案标题徽章）、`border_color`、`accent_color`、`badge_bg`、`border_width`（`2..20`）、`gap_px`、`margin_ratio`、`animate_in`、`glow`。

### 19. `frosted_glass_tag` — 极简杂志毛玻璃服装 / 主题标签

- **必填**：`title`（`<= 80` 字符）。
- **可选**：`kicker`（顶部英文字号小标，`<= 60`）、`swatch_color`（左下同色系圆点，`#6082A8`）、`theme_mode`（`light` | `dark`，默认 `light`；深色外套特写自动切换 `dark`）、`corner`（`top_left` | `top_right` | `bottom_left` | `bottom_right` | `custom`，默认 `top_left`）、`position`（`[nx, ny]` `0.08..0.92`，`corner="custom"` 时必填）、`tilt_deg`（`-12..12`，默认 `-1.8`）、`animate_in`（`0..1.5`，默认 `0.26`）、`animate_out`（`0..1.5`，默认 `0.18`）。自动按标题视觉宽度防裁切计算框宽。

### 20. `portal_mirror_composite` — 镜面 / 门框穿镜双区融合合成（素材 Hero 配方）

- **必填**：`background`（干净空镜/背景底板路径）、`foreground`（RGBA / ProRes 4444 透明人物前景，如 `openedit matting` 输出）。
- **可选**：`portal_quad`（`3..12` 个 `[nx, ny]` `0..1` 多边形顶点定界镜面或门框玻璃区域）、`mode`（`enter` 走入镜内 | `exit` 迈出镜外，默认 `enter`）、`cross_start` / `cross_end`（交叉融合时段）、`feather_px`（边界羽化像素，默认 `14`）、`glass_tint`（`#B8D6E8`）、`glass_tint_amount`（`0..100`，默认 `22`）、`glass_blur`（`0..30`，默认 `2.5`）、`reflection`（同步镜面水平翻转倒影，默认 `true`）、`sheen`（镜面玻璃扫光，默认 `true`）。严禁用硬黑条切断人物，彻底杜绝 AI 穿镜水波纹与穿帮残留。

### 21. `ghost_clone_echo` — 人物动势渐变残影分身拖尾（素材 Hero 配方）

- **必填**：`foreground`（RGBA / ProRes 4444 透明主体抠像）。
- **可选**：`theme`、`background`（背景底板，省略时透明直叠主时间轴）、`clones`（`2..6` 层拖尾分身，默认 `4`）、`step_delay`（逐层延时间隔 `0.02..0.30`s）、`spread_x` / `spread_y`（`1080p` 基准散开位移）、`scale_step`（逐层缩放步长）、`tint_color`（首层染色 `#E5A95C`）、`secondary_color`（尾层渐变染色 `#E6392A`）、`blend_mode`（`Screen` | `Add` | `Normal`）、`peak_opacity`（`15..95`）、`glow`（发光，默认 `true`）。

### 22. `match_cut_mask_wipe` — 斜切匹配擦除 + 光带接缝（素材 Hero 配方）

- **必填**：`clip_a`（出画素材）、`clip_b`（入画素材）。
- **可选**：`wiper`（可选穿过画面的透明前景柱体/人物遮挡物）、`direction`（`left_to_right` | `right_to_left` | `bottom_to_top` | `top_to_bottom`）、`angle_deg`（`-45..45` 斜切角）、`feather_px`（`2..120` 边缘羽化）、`edge_glow_color` / `edge_glow_opacity`（接缝柔和光带扫过）、`zoom_bridge`（`0..18` 衔接微缩放动势桥接）。

### 23. `zone_matte_motion` — 多分区 Alpha 遮罩变色运镜

- **必填**：`text`（`<= 40`）。**可选**：`base_color`、`zone1_color`、`zone2_color`、`backdrop_style`（`diamond_stripe|vertical_bars|diagonal_band`）、`motion_direction`（`left_to_right|right_to_left|bottom_to_top`）。

### 24. `fancy_callout` — 三段式花字/3D 霓虹斜面包装

- **必填**：`text`（`<= 80`）。**可选**：`subtitle`、`style`（`gold_glow|cyan_neon|variety_stroke|neon_bevel`）、`in_anim`（`slingshot_pop|blur_slide_left|curtain_open|scale_snap`）、`loop_anim`（`none|gentle_bounce|pulse_glow|wave_sway`）、`out_anim`（`fade_out|pop_down|slide_out`）、`tilt_y_deg`。

### 25–27. 口播双级重点与拉片封装（`two_tier_keyword_callout` / `vertical_chapter_rail` / `reaction_circle_pip`）

- `two_tier_keyword_callout`：单左轴对齐、实心底标高亮（`tier1_text`）+ 红色虚线下划线（`tier2_text`）+ 数字放大标红 + 柔光阴影（`shadow_blur` `3..15`）。
- `vertical_chapter_rail`：左上/右上极简毛玻璃竖向进度条（`label`, `progress_start/end`, `side`）。
- `reaction_circle_pip`：双人互动圆形白边透明内框浮窗（`corner`, `diameter_ratio`, `badge`）。

### 28–30. 高频复合图层配方（`subject_interleave_stage` / `progressive_split_reveal` / `text_video_knockout`）

- `subject_interleave_stage`：单 `interleave_rig` 主控点同步推动透明前景（`foreground`）、背后大字（`headline`）或透明字板（`headline_image`，支持 `headline_image_x`/`headline_image_y` `0.0..1.0` 定位，默认 `0.5`）、前后穿插分裂圆环（`ring_count`/`interleave_split`）与前端胶囊标签（`kicker`），可选 `background`（省略时直接透明叠加主轨）。`openedit audit` 默认经 `editorial_qc.interleave_qc` 估算静态 RGBA 穿插遮挡率（原生文本/视频/无 Alpha 返回 `unverifiable`，须实渲染抽帧复核）。
- `progressive_split_reveal`：`2..4` 路视频/图片（`clip_1..4`）通过合成坐标系纯色 Alpha 轨道遮罩错拍划入分屏（`vertical_strips` \| `horizontal_strips`），支持分隔线与底栏标签，避免源素材分辨率不一致引起的裁切错位。
- `text_video_knockout`：粗体大字直接作为 Alpha 轨道遮罩实时透视下方流动视频（`video`、`zoom_start/end`、`bg_opacity` 设 `0` 可透明直叠主时间轴），彻底免去手工烘焙静态图片。

### 31–32. 当代无框排版与撞屏转场配方（`editorial_title` / `kinetic_slam_cut`）

- `editorial_title`（默认主题 `swiss_editorial`）：无框杂志/院线主副标题，`2px` 细线伸展 + 可选 `kicker` + 大字号 `trackingIn`/`fadeUpCharacters` 紧贴阴影（无圆角底盒、无霓虹外发光）；支持 `title`, `kicker`, `subtitle`, `theme`, `align` (`left|center|right`), `position_y`, `rule_width_ratio`, `tracking_expand`。
- `kinetic_slam_cut`（默认主题 `brutalist_kinetic`）：高冲击全画幅撞屏文字/闪切转场，含可选反白闪帧、微震颤、`148% -> 100% -> 104%` 不断势过冲（自动启用 `motion_blur`）；支持 `text`, `subtext`, `theme`, `bg_opacity`（`0` 透明直叠）, `invert_flash`, `shake_px`。

### 33–44. AE 机制衍生特效配方（7 原生等价 + 5 商业近似，详查 [EC 视效技法目录](ec-ae-vfx-catalog.md)）

由 EffectCraft 0.27.0 实机核验落地的 12 套原创声明式特效配方，完整 111 项技法映射、0-based 枚举纠偏与边界见 [EC 视效技法目录](ec-ae-vfx-catalog.md)：

| 配方 ID | 保真度 | 必填输入与前提 | 最新核心默认参数与特性说明 |
|---|---|---|---|
| `perspective_text_echo` | `native_equivalent`（原生等价） | `text`（`<=32` 字，无外部素材） | 24mm 广角 3D 描边字 + 预合成 `Echo`（`echoOperator=5`）；`echoes=6`、`decay=0.84`、`stroke_width=6.5`、`vanishing_offset_x=0.14` |
| `ink_impact_flash` | `native_equivalent`（原生等价） | `clip`（本地图/视频） | 灰阶底层（`blend_original=38`）+ 局部横向分形拉丝（`streak_px=76`、`streak_band="center"`、`maxVertical=0`），可选 `invert_peak` |
| `ribbed_glass_refraction` | `native_equivalent`（原生等价） | `clip`（本地图/视频） | `CC Tiler` + `Card Wipe` X 抖动 + `CC Blobbylize`（`property=6`）+ 原底兜底零穿洞；`flutes=16`、`softness=24`、`cut_away=0.2`、`sheen_opacity=18` |
| `cartoon_bar_wipe` | `native_equivalent`（原生等价） | 无（纯程序化透明转场） | 垂直渐变驱动单列多行全宽横条 `Card Wipe` + 多色错帧；`rows=7`、`stagger_frames=3`、`stretch_x=106`，首尾全透明、切点全遮挡 |
| `cutout_jitter_outline` | `native_equivalent`（原生等价） | `foreground`（必带透明 Alpha） | `Simple Choker(Matte)` + `Extract` + 预合成 + Cut `Roughen Edges`；`outline_px=28`、`jitter_fps=5`、`roughen_border=40`、`roughen_scale=115` |
| `anime_flame` | `native_equivalent`（原生等价） | 无（纯程序化透明火焰） | 封闭赛璐璐轮廓 + 分形阈值边沿调制 + 流动置换四层错帧硬边火焰；`flow_speed=1.0`、`stagger_frames=4`、`glow_intensity=0.75` |
| `rgb_card_flip` | `native_equivalent`（原生等价） | `text`（`<=24` 字，`back_text` 可选） | 噪波驱动 X 轴 3D 翻牌 + 原生 `layer.style.stroke` 红绿蓝错帧拖尾按局部时间收净；`rows=6`、`columns=10`、`stroke_px=3.5` |
| `freeze_pose_trail` | `approximation`（商业近似） | `foreground`（必为带 Alpha 动态视频） | `layer.freezeFrame` 精确锁定历史采样姿态与位置（拒静图/无 Alpha 源）；`snapshots=6`、`trail_opacity=84`、`live_hero=true` |
| `suspended_type_strings` | `approximation`（商业近似） | `text`（`1..10` 可见字） | 逐字阻尼下落摆动 + 顶部固定悬钉与旋转同步 `ec.generate.beam` 吊线（2D 画面空间近似）；`string_thickness=2.8`、`drop_px=230`、`swing_deg=16` |
| `pixel_type_converge` | `approximation`（商业近似） | `text`（`<=24` 字） | 块状噪波配 `-48°` 羽化黑遮罩驱动 `ec.sim.carddance` 原生分块斜向汇聚（无永久粗马赛克）；`cols=56`、`rows=28`、`scatter_strength=1.8` |
| `radial_speed_tunnel` | `approximation`（商业近似） | 无（纯程序化透明叠层） | 多周期循环发射锥形速度线 + 等距扩张发光冲击波环（`Add`，保中心透明）；`rays=24`、`shockwaves=4`、`center_clear_ratio=0.22` |
| `twisted_ring_sculpture` | `approximation`（商业近似） | 无（纯程序化透明 3D 叠层） | 共享单一真 3D 空间的内外双组线性扭转线环 + 35mm 相机环绕 + 预合成柔光；`rings=20`、`twist_deg=135`、`camera_orbit_deg=22` |

> 边界：上述素材驱动配方引用的媒体文件同样会经过 `validate_plan` 本地安全路径解析与 `.provenance.json` 来源 SHA-256 核验；EffectCraft 渲染时自动加入内容寻址缓存键。

---

## 20 个 HyperFrames 动画、UI 连续舞台与当代动态排版配方（`backend: "hyperframes"`）

当需要制作**KPI 数据图表**、**UI 级连续画布过渡**或**平面剪贴簿 / 技术流 MG 包装**时，可在 `overlays[]`（或 `render-overlay --spec`）中指定 `"backend": "hyperframes"`，引擎会将其纯离线渲染为 `ProRes 4444 RGBA (.mov, yuva444p12le)` 并复用 `overlay-cache` 缓存直接合成进 FilmCraft：

| 配方名 | 核心用途 | 必填与常用参数 | 说明与防踩坑设计 |
|---|---|---|---|
| `kpi_bar_chart` | KPI 跳字 + 动态增长柱状图 + 独立安全带趋势折线 | `title`, `kpi_target`, `bars: [{label, value, display?, highlight?}]` (`2..6` 项), `subtitle`, `badge`, `period`, `kpi_label`, `kpi_prefix`, `kpi_suffix`, `kpi_decimals`, `pill_text`, `note`, `show_trend`, `position` | 趋势折线位于柱顶标签上方独立安全带，无标签穿刺遮挡；KPI 与柱体同拍同步定格 |
| `kpi_counter_banner` | 多指标战报数字滚动横幅 | `metrics: [{label, target, prefix?, suffix?, decimals?, accent?}]` (`1..4` 项), `title`, `badge`, `position` (`bottom\|center\|top`) | 适合口播底部/产品片尾多组战报指标同步跳数 |
| `comparison_table` | 双方案参数逐行对比卡 | `title`, `rows: [{label, left, right}]` (`2..5` 项), `subtitle`, `badge`, `left_header`, `right_header`, `position` | 右列高亮强调优势参数，逐行滑入入场 |
| `milestone_progress` | 阶段达成进度条逐项推进卡 | `title`, `steps: [{label, value, percent}]` (`2..5` 项), `badge`, `position` | 适合漏斗转化率、项目进度或实测得分演示 |
| `viewfinder_hud` | 透明取景器 HUD（四角框 + `REC` 闪烁 + 实时时间码） | `theme`, `rec_label`, `show_rec`, `blink_hz`, `timecode_fps`, `start_seconds`, `top_right`, `bottom_left`, `pill_opacity`, `show_crosshair`, `margin_px` | 内框 100% 透明；时间码与 `REC` 自动加半透明暗底防过亮背景吞字 |
| `polaroid_grid` | 四联 / 三联拍立得照片墙 + 外圈手绘红圈点亮 | `theme`, `cards: [{label, sublabel?, image?|video?, source_in?, tilt_deg?}]` (`2..4` 项), `highlight_index`, `circle_color`, `layout`, `stagger` | **原生支持活视频（`video` + `source_in` 自动同步/短片循环）** 与静图；自动护头顶比例裁切、红圈永不压盖底部标签 |
| `filmstrip_reel` | 35mm 齿孔胶片卷轴连播 | `theme`, `frames: [{label?, image?|video?, source_in?}]` (`2..8` 项), `top_code`, `bottom_code`, `height_ratio`, `position_y`, `pulse_beats` | 支持每格独立活视频连播；`2..5` 格自动等宽铺满全宽防右侧留黑，`6..8` 格自动横向走带；齿孔轨与片号标签严格分区不重叠；矢量 SVG 播放角标免豆腐块（适合平面 MG/档案风格，抒情 MV/影视正片慎用） |
| `text_matte_dissolve` | 大字标题遮罩填充 + 方向性星尘粒子消散 | `theme`, `text`, `subtitle`, `fill_image?|fill_video?`, `source_in?`, `dissolve_start`, `dissolve_direction` (`right\|left\|up`), `particle_count`, `font_size`, `glow` | 支持动态视频实时绘制字内流动画面（`fill_video`）或静图填充 + 确定性粒子星尘消散 |
| `ui_flow_stage` | 单画布共享元素 FLIP 展开 + RK4 弹簧物理 + 虚拟相机推拉摇移 | `theme`, `cards: [{title, subtitle?, tag?, image?|video?, source_in?, accent_color?}]` (`2..4` 项), `focus_index`, `states` (`overview\|focus\|split\|hero_zoom`), `spring_stiffness`, `spring_damping`, `camera_zoom`, `motion_blur_strength` | **多卡同播 60fps 活视频（告别 PPT 静图）**，同一连续画布完成列表→聚焦→大特写 UI 切换与速度耦合方向模糊 |
| `kinetic_ui_title` | 现代 UI 三联动微交互标题（`blur + scale + y` 微距错峰 + 玻璃衬卡） | `theme`, `title`, `subtitle`, `badge`, `stagger_ms`, `reveal_style` (`blur_scale_y\|clip_wipe\|spring_card`), `spring_stiffness`, `spring_damping`, `glass_card` | 按中英文语义拆词 20–40ms 弹性错峰入场，支持剪贴蒙版展开与克制玻璃卡片 |
| `magic_bento_beam` | Magic UI 风格 Bento 节点拓扑 + 流动 SVG 光束（Animated Beam）+ 扫边光环（Border Beam） | `theme`, `title`, `subtitle`, `badge`, `hub_label`, `hub_badge`, `nodes: [{label, detail?, tag?, highlight?}]` (`2..4` 项), `beam_color`, `bg_opacity` | 适合 AI 工作流架构、多模块流向主控中心演示；设 `bg_opacity: 0` 可作透明悬浮卡片 |
| `spotlight_reveal` | 顶部摆动聚光灯体积光锥扫光 + 地面光斑 + 标题辉光揭示 | `theme`, `title`, `subtitle`, `badge`, `swing_deg` (`5..45`), `beam_color`, `font_size`, `bg_opacity` | 适合开场金句、章节引出与概念定调；阻尼摆动最终精准定焦于中心排版 |
| `candlestick_chart` | 深色交易终端 K 线蜡烛图（OHLC 逐根生长 + 均线描边 + 实时跳价 + 弹性拐点标注） | `theme`, `title`, `symbol`, `badge`, `candles: [{label?, open, high, low, close}]` (`4..24` 根), `up_color`, `down_color`, `ma_color`, `callout_index`, `callout_label`, `bg_opacity` | 自动校验 OHLC 上下影线边界并绘制 3 期移动均线，适合财经/行情/增长拐点讲解 |
| `editorial_collage_card` | 商业杂志风半调网点纸底 + 胶带贴纸剪报框 + 定格组装动画 | `theme`, `title`, `kicker`, `note`, `items: [{caption?, accent?, image?|video?, source_in?}]` (`1..3` 项), `bg_color`, `paper_color`, `ink_color`, `bg_opacity`, `stop_motion_fps` (`6..24`) | 复刻杂志拼贴质感（支持活视频/图片/纯文字剪报），按 `stop_motion_fps` 步进量化出定格装配感；无本地素材时可配合 [半调纸拼贴三闸门流程](collage-broll.md) |
| `spatial_lyrics_3d` | 叠加式级联 3D 摄像机歌词推进 + 四角星视差粒子场 | `lines: [{text, time?, x?, y?, z?, accent?}]` (`2..10`), `star_count`, `camera_fov`, `bg_opacity` | 级联叠加 3D 运镜消除拐角顿挫，支持透明直叠或深空星场 |
| `chat_dialogue_stage` | 气泡对话缩放弹出 + 3D 摄像机聚焦运镜 + 顶部弹窗滑入 | `messages: [{side, text, time?}]` (`2..6`), `contact_name`, `banner_title`, `zoom_scale` | 圆角气泡从底角不失真弹入并自动拉远接横幅提醒 |
| `editorial_title_bleed` | 无框出血杂志/院线大字标题 + `1px` 细线 + 轻SVG噪点 + 混合模式 | `title`, `subtitle`, `kicker`, `index_label`, `layout` (`asymmetric\|split\|bleed`), `font_role` (`serif\|sans\|display\|brush`), `grain`, `blend_mode` (`normal\|difference\|screen\|overlay`) | 自动挂载多角色字体包（思源黑/思源宋/Bahnschrift/手写/等宽），零框盒零荧光发光 |
| `kinetic_brutalist_type` | 先锋粗犷派满屏巨字 + 反色色块撞屏 | `lines` (`2..5` 文本或 `{text, highlight?, invert?}`), `tag`, `stop_motion_fps` (`0\|8\|12\|15\|24`), `skew_deg`, `bg_opacity` | `0px` 直角反色块 + `expo.out` 或定格量化撞屏，适配漫剪/潮牌/Showreel |
| `mixed_media_cutout_burst` | 撕纸拼贴定格爆发 + 半调圆点 + 手绘 SVG 划线 | `title`, `callout`, `items: [{label?, image?, video?, source_in?, accent?}]` (`1..3`), `stop_motion_fps` (`6..24`) | 原生支持活视频/静图，多边形撕纸边缘 + 胶带 + 笔触动画，适合头部解说/口播 |
| `minimal_lower_third_editorial` | 极简无框下三分之一条（柔边渐变托底 + `1px` 细线） | `title`, `subtitle`, `index_label`, `align` (`left\|right`), `font_role`, `scrim_opacity` (`0..60`) | 告别电视台蓝底色框，用遮罩滑入与细线承接人物/章节信息 |

- **通用样式与质检参数**：数据/UI/MG 配方支持 `accent_color`、`bg_color`、`bg_opacity` 或共享 **8 套 `theme` 令牌**（`editorial_scrapbook` / `neon_cyber` / `cinema_clean` / `swiss_editorial` / `brutalist_kinetic` / `film_noir_warm` / `mixed_media_zine` / `luxury_minimal`），自动探测并挂载本地多角色字体包（`OpenEditCJK` 思源黑优先 / `OpenEditSerif` 思源宋 / `OpenEditDisplay` 几何粗体 / `OpenEditBrush` 手写 / `OpenEditMono` 等宽）；支持横/竖屏及 4K 按短边自适应缩放，容器配方优先传本地 **`video` + `source_in`**（自动转码预裁为同帧率静音 H.264 进 `assets/` 防冻帧，保留 `image`/`fill_image` 向后兼容）并自动进 `.provenance.json` 溯源与 `overlay-cache` 哈希；设 `"check": true` 可额外执行 `hyperframes check` 布局与 WCAG 对比度核验。发布片整片编排语法见 [商业发布片编排与动效映射](launch-choreography.md)，硬核数学公式/算法演示见 [Manim 动画指南](manim.md)。
- **官方全量 Catalog 组件与自定义 HTML 接入（452 Block / Component）**：除上述 20 套开箱即用配方外，还可用 `openedit hyperframes-catalog --query <关键词> [--tag <标签>]` 搜索官方全部转场、叠层、动态字体、Mock UI、图表地图、WebGL/WebGPU Shader 与 3D 组件，用 `openedit hyperframes-catalog --add <名称...> --dir <工程目录>` 一键初始化并安装，编写/组合 `index.html`（遵循 `~/.agents/skills/hyperframes/SKILL.md` 契约，可引用自动链接的 `vendor/gsap.min.js`、`vendor/cjk.ttf` 与多角色字体）后在 `overlays[]` 传入 `"backend": "hyperframes", "html": "<工程目录>/index.html"` 即可自动渲染为 `ProRes 4444 RGBA .mov` 合入 FilmCraft 主轨（若所装模块含 CDN 链接需放行时加 `"allow_network": true`）。

```json
{
  "name": "hud_overlay",
  "backend": "hyperframes",
  "track": "V3",
  "start": 0.0,
  "duration": 8.0,
  "recipe": "viewfinder_hud",
  "params": {
    "theme": "editorial_scrapbook",
    "top_right": "4:3 · 60FPS",
    "bottom_left": "RE:SCRAPBOOK",
    "timecode_fps": 30
  }
}
```

---

## 独立预览与快速调试

```powershell
# 仅验证并生成 EffectCraft 工程及单帧透明 RGBA PNG（不写 MOV，速度最快）
openedit render-overlay --spec hero_title.json --out .\test_overlay --no-video
```

## 参考工程文字动画两件套（`kinetic_text` / `line_draw`，2026-11-28）

取自 4 个参考 AE 工程的文字动画器与路径修剪关键帧：范围选择器从 -100% 扫到 100%（最快 0.18 秒、常见 0.6–1.7 秒），常配字距 -36→0；路径修剪 Trim End 0→100 统一 0.47–0.5 秒。

- `kinetic_text`（`overlays[].recipe`）：`style` 五选一
  - `pop_bounce`：逐字从 0 放大淡入，第二个动画器给每个字落位时加一下回弹（默认 0.7 秒）。
  - `tracking_sweep`：字距收拢 + 淡入扫入（默认 0.7 秒、字距 -36）。
  - `random_pop`：乱序逐字出现（默认 1.2 秒，`seed` 换顺序）。
  - `beat_wave`：文字常驻，每个 `beats` 时刻一道放大+变色+收紧的高亮带扫过（默认 0.35 秒）。
  - `flash_sweep`：每拍一道窄高亮闪扫（默认 0.18 秒，对应参考工程最快的一闪）。
  - 通用参数：`text`（必填）、`start`、`reveal`、`beats`、`by_words`（按词而非按字）、`size`、`position_y`、`color`、`accent_color`、`stroke_color`、`stroke_width`、`tracking`、`fade_out`。
- `line_draw`：沿 `points`（0..1 画面坐标，2–32 个点）画出一条线，`draw` 默认 0.47 秒，`easing` 默认 easeOut；`erase` > 0 时结尾从起点擦掉；`width` 按 1080p 计，`closed` 画闭合形状。
- 底层能力：EffectCraft 声明式文字层新增 `text_animators[]`（`properties` 可用 scale/opacity/position/rotation/tracking/blur/fillColor 等，`selector` 可设 start/end/offset/shape/based_on/randomize/random_seed/ease_high/ease_low/amount），按 `text/animators/#n/...` 路径打关键帧；形状层新增 `path_vertices`（自由折线路径）与 `trim: true`（路径修剪，动画 `contents/trim/start|end|offset`）。

## 参考工程扫光+镜头光斑+调色 风格预设（2026-11-28）

取自参考 AE 工程的 Optical Flares / CC Light Sweep 用法，结合引擎已有调色滤镜，已直接封装为 **`openedit shader-fx chain --preset warm_cinematic|neon_night|action_impact`**（MCP `shader-fx` `chain` 子命令）一键三步串联输出；每步亦可在单滤镜模式单独微调或用 `--params` 按阶段覆写参数：

| 风格 | 调色 | 扫光 `light_sweep` | 镜头光斑 `lens_flare` | 适用场景 |
|---|---|---|---|---|
| `warm_cinematic` 暖色电影感 | `duotone_grade`：暗部近黑、中间调暖褐、高光暖白，`gamma 1.05`、`mixAmount 0.35` | `direction 115°`、`width 0.1`、`intensity 1.1`、暖白光 `[1.0,0.92,0.75]` | 暖黄核心 + 3 层光环，光源偏右上角 | 回忆/温情向片段，日落逆光质感 |
| `neon_night` 冷蓝紫夜景 | `duotone_grade`：暗部深蓝紫、高光偏青，`gamma 1.2`、`mixAmount 0.45` | `direction 70°`、`width 0.08`、`intensity 1.6`（更锐利）、冷青光 | 冷青核心 + 5 层光环，紫色调环点缀 | 赛博/夜景/科技感片段 |
| `action_impact` 高对比动作感 | `duotone_grade`：中性灰偶调，`gamma 0.85` 压暗提亮对比、`highlightCap 0.97` 防死白 | `direction 95°`、`width 0.14`、`intensity 2.0`（最强最快，`duration 0.4s`） | 暖白核心 + 橙色光环，4 层 | 打斗/冲击/高能量卡点段落 |

**注意事项**：
- 第一版 `action_impact` 用了 `color_pop`（选择性保留某色相）打底，实测发现这个思路依赖素材本身要有对应色相的主体——在冷色调素材上测试时整个画面被判定成"非目标色相"而大幅去色，人物也跟着褪色。换成不挑颜色的 `duotone_grade`（整体压对比度+控高光）之后，在任意素材上都稳定。**做通用调色风格预设时优先用 `duotone_grade`/`film_grain_vignette` 这类对全图统一处理的滤镜，避免用 `color_pop` 这种依赖画面本身色相分布的滤镜**，否则预设效果会随素材内容剧烈漂移。
- 可在 `edit-plan.json` 的 `effects`、`filters` 或 EffectCraft 叠层中组合上述三步参数。

## 当代字幕样式、调色、光影链与 LUT 预设（v1.7 底层升级）

- **字幕样式预设（`captions --style <名称|auto>`）**：`cinema_clean`、`editorial_minimal`、`creator_kinetic`、`luxury_serif`、`brutalist_impact`、`doc_quiet`；默认重音与卡拉 OK 高亮已迁至暖金 `#E5A95C`。
- **FilmCraft Lumetri 预设（`GRADING_PRESETS` 新增 4 套）**：`editorial_portra_warm`、`luxury_obsidian_clean`、`brutalist_concrete_punch`、`silver_gelatin_mono`。
- **光学链预设（`shader-fx chain --preset ...` 新增 3 套）**：`editorial_portra_film`、`luxury_obsidian_sheen`、`brutalist_chrome_punch`。
- **程序化 `.cube` LUT（`motion-analyze --make-lut ...` 新增 2 套）**：`portra_400_editorial`、`obsidian_luxury_clean`（均通过肤色/唇色饱和度自动质检）。
- **抗节拍器脚手架（`style-profile scaffold`）**：默认对 `>=3` 镜头施加非均匀呼吸时长对比（`--uniform` 可关闭），并向全部片段挂载该片型的当代 `theme`、`caption_style` 与 `grading_preset`。
