# Edit Plan 规范（edit-plan.json）

`openedit validate` 与 `openedit build` 接受纯开源开放剪辑计划 JSON（`schema_version` 为整数 `1` 或 `2`），统一由 `runtime_core.validate_plan` 进行结构、媒体流探测、微秒级时间量化、轨道冲突与素材边界校验。

## 顶层结构

```json
{
  "schema_version": 2,
  "name": "sample-project",
  "canvas": {"width": 1920, "height": 1080, "fps": 30},
  "clips": [],
  "audio": [],
  "captions": [],
  "overlays": [],
  "layer_order": ["video", "overlay", "captions", "C1", "A1", "voice"],
  "export": {"format": "h264", "crf": 20, "hardware_encoding": "off", "audio": true, "burn_captions": true},
  "notes": [],
  "missing_assets": []
}
```

- **必填字段**：`schema_version`（`1` 或 `2`）、`name`（1..200 字符）、`canvas`（`width` 整数 `64..7680`、`height` 整数 `64..4320`、`fps` 有限数值 `1..120`）、`clips`（非空数组）。
- **可选顶层字段**：`mode`、`backend`、`audio`、`captions`、`overlays`（兼容别名 `motion_graphics`，两者自动归一化为 `overlays`）、`effects`、`filters`、`composites`、`layer_order`、`notes`、`missing_assets`、`export`、`allow_vip_effects`、`emotion_curve`。
- **情绪曲线 `emotion_curve[]`**：`[{"time": 秒, "intensity": 1..5, "beat": "可选节拍说明"}]`（3–200 个时间严格递增点）；`audit --profile short_drama` 会检查 4 项规则：`missing_emotion_curve`（缺失）、`flat_emotion_curve`（高低差 `< 2`）、`peak_without_preceding_low`（峰前无 `<= peak - 2` 的低谷）、`no_silence_near_trough`（有音乐时谷底前后 `±3s` 缺 `>= 0.8s` 音乐静默）。
- **路径解析规则**：所有相对路径基于 `edit-plan.json` 所在目录解析，拒绝 `NUL` 字节与缺失文件。构建时同时校对同目录 `*.provenance.json` sidecar。

## 视频 / 图片片段：`clips[]`

- **必填**：`path`（支持 `.mp4/.mov/.mkv/.avi/.webm/.png/.jpg` 等媒体；若为 VFR 或 10-bit H.264 `yuv420p10le`/Hi10P 编码，FilmCraft 会静默渲染为 `MEDIA UNREADABLE` 红屏，须先用 `normalize-media` 转为 8-bit `yuv420p` CFR；另注意 12-bit 透明水印/ProRes 4444 `yuva444p12le` 做 FFmpeg 裁切定位时切忌用 `yuva444p12le` `overlay` 导致 RGB 亮度压暗成 `1/4`，应走 `format=rgba,crop,pad`）、`start`（`0..86400` 秒）、`duration`（`>0..86400` 秒）。`start` 与 `duration` 均自动量化到整微秒边界。
- **可选核心属性**：
  - `source_in`（默认 `0.0`）、`speed`（默认 `1.0`，允许范围 `0.05..32.0`）：视频要求 `source_in + duration * speed <= source_duration + 0.05s`。
  - `reverse`（布尔，倒放）、`volume`（`0..4.0`；自带音轨默认 `1.0`，纯图或静音默认 `0.0`，`>0` 时在 FilmCraft 联动放置到 `A1` 音轨）。
  - `track`（默认 `"video"`）：同一轨道名称不能混用不同媒体类型，同一轨道内任意两个片段不能时间重叠。
  - `fit`：`contain`（等比完整入框，默认）/ `cover`（等比铺满裁边）/ `fill`（非等比拉伸铺满画布）。当素材尺寸与画布不同时，`transform.scale_x`/`scale_y` 与缩放关键帧会自动在 `fit` 基础倍率上累乘。
- **空间变换与透明度：`transform`**：
  - 支持两种坐标系统：直接画布像素 `position: [px_x, px_y]`，或归一化坐标 `transform_x` / `transform_y`（以画布中心 `(0, 0)` 为原点，按 `x_px = w/2 + vx*(w/2)`、`y_px = h/2 - vy*(h/2)` 映射，推荐范围 `[-1, 1]`，引擎校验范围 `[-10000, 10000]`）。
  - 支持 `scale_x` / `scale_y`（`>0`，若两者不等自动关闭 `uniform_scale` 并独立设置 `scale_width`）、`rotation`（度）、`alpha`（`0..1`）、`flip_horizontal` / `flip_vertical`（布尔，编译为 FilmCraft `horizontal_flip` / `vertical_flip`）。
- **动态关键帧与 AE 速率曲线：`keyframes[]`、`motion_easing` 与 `camera_motion`**：
  - `keyframes[]`：每项包含 `property`、`time`（相对片段起点的本地秒数，`0..duration`）、`value`、可选 `interpolation`（`linear`、`smoothstep`、`easeIn`、`easeOut`、`bezier`、`hold`、`autoBezier`、`continuousBezier`）；支持 `position_x`、`position_y`、`uniform_scale`、`scale_x`、`scale_y`、`rotation`、`alpha`。
  - **`camera_motion`（声明式 AE Graph-Editor 运镜与跨切点动势编译器）**：支持仅传简单配置即展开为高密度精确贝塞尔/阻尼弹簧 `motion` 关键帧与自动防黑边预放大。字段：`preset` 或独立组合 `in_preset`（`whip_in_left|right|up|down`、`zoom_snap_in|out`、`zoom_punch`、`tilt_snap_cw|ccw`）+ `out_preset`（`whip_out_left|right|up|down`、`zoom_in_launch`、`zoom_out_launch`、`tilt_launch_cw|ccw`）+ `drift_mode`（`drift_push`、`drift_pull`、`pan_drift_left|right`、`tilt_drift_up|down`、`beat_breathe`、`handheld_micro`），辅以 `curve`（`expo_out`、`expo_in`、`snap_out`、`snap_in`、`cubic_io`、`overshoot`，以及从参考 AE 工程统计出的 `punch_out`（丝滑出势，参考工程卡点最常用）、`slam_in`（渐进加速落位）、`smooth_io`（柔和叙事运镜）、`hard_out`（快起长尾）、`hard_in`（前段几乎不动、末尾到位）；这组比 expo/snap 系列更顺滑，要冲击感时配合 `intensity` 约 `2.0–2.5` 与 `settle_ratio` 约 `0.2`，对应参考工程 0.3–0.5 秒内缩放 1.4–1.5 倍、甩镜约 0.35–0.4 画幅的幅度）、`intensity`（`0.1..2.5`）、`drift`（`0..0.25`，默认 `0.04` 保持永不死停的微推进）、`focus_point`（可选 `[fx, fy]` 焦点坐标，每项 `[-0.5, 0.5]`，推拉时将构图重心稳锁在该焦点）、`auto_overscan`（布尔默认 `true`，透明前景缩框立绘设 `false` 可保留紧凑尺寸不被拉回满屏）、`settle_ratio`/`launch_ratio`、`overshoot` 与 `samples`（`6..40`）。（仅 `alpha` 关键帧可与 `camera_motion` 共存。）
- **曲线变速 `speed_curve`（AE 时间重映射，主时间线可用）**：片段级对象，构建时先离线烘焙成新素材再上时间线（与 `shader_fx` 同流程，烘焙后片段 `source_in=0`、`speed=1`、原声静音，需要声音请另放音轨）。二选一：`preset` 或 `keys`；可选 `frame_blend`（`auto` 默认：快放做帧混合出拖影、慢放做相邻帧融合；`none` 取最近帧，硬朗定格感）。预设（从 4 个参考 AE 工程统计）：`freeze`（`at` 秒后定格在当前帧，`at=0` 整段定格；对应参考工程卡点定格）、`rush_stop`（`at` 默认 0.4×时长、`rush_speed` 0.5..12 默认 3、`tail_speed` 0..1 默认 0.05、`curve` 默认 `smooth_io`：先 3 倍左右冲出，再掉到近乎定格慢爬，参考工程最常见的变速）、`burst`（`at`、`burst_len`、`lead_speed` 默认 1.7、`burst_speed` 2..20 默认 10、`tail_speed` 默认 0.1：中途爆冲约 0.3 秒后急停）、`slow_hit`（`at` 后进入 `slow_speed` 0.05..1 默认 0.3 慢放，落点慢放）。自定义 `keys`：`[{t, v, curve}]`，`t` 为片段本地秒（首个必须 0、末个必须等于 `duration`），`v` 为相对 `source_in` 的源秒数，`curve` 塑造结束于该键的一段：`linear`、`hold` 或任一 `camera_motion` 曲线名。不能与 `speed != 1` 或 `reverse` 同用；单段最多 1800 帧输出、120 秒源；源素材范围按曲线实际用到的最远位置校验。
- **抠像贴纸 `sticker`（白描边 + 硬投影 + 可选毛边）**：只用于带透明通道的片段（先跑 matting，用它输出的 ProRes 4444 `matte.mov`）。构建时离线烘焙成新的 ProRes 4444 素材再上时间线，透明通道保留，可继续叠 `camera_motion`、`grading` 等。可写风格名字符串或对象。风格 `style`：`sticker`（默认，10px 白描边 + 65% 黑色硬投影）、`paper_cut`（16px 白边 + 毛边，撕纸感）、`shadow_only`（只要硬投影）、`white_offset`（白色错位底板，印刷错版感）。可覆盖字段：`stroke_width` 0..60、`stroke_color`、`shadow_opacity` 0..1、`shadow_distance` 0..80、`shadow_angle` 0..360（AE 约定：0 朝上、顺时针，默认 135 即右下）、`shadow_softness` 0..40、`shadow_color`、`roughen` 0..1、`roughen_scale` 2..200。像素值都按 1080p 计，其它分辨率自动等比换算。默认值取自 4 个参考 AE 工程（140 处投影、108 处填充、18 处毛边的实际参数：投影多为白色或黑色、距离 8–12px、柔化 2、不透明度 65–100%）。暂不能与 `speed_curve` 同用；单段最多 900 帧。
- **遮罩：`mask`（原生静态 + 关键帧遮罩）**：
  - 形状 `shape`（兼容 `type`）：`rectangle`（`rect`）、`ellipse`（`circle`）、`polygon`、`bezier`；可附带目标 `effect`（默认 `"opacity"`）与 `corner_radius`（px）。
  - 坐标与尺寸：像素坐标 `center: [x, y]` 与 `size: [w, h]`，或归一化坐标 `center_x` / `center_y` 与画布比例 `width` / `height`（`0.0001..10.0`），或多边形/贝塞尔顶点 `path`（或 `points`，至少 3 个 `[x, y]` 点）。
  - 参数：`feather`（`0..1000`px；显式传入 `0` 会覆盖 FilmCraft 默认 `10px` 羽化）、`opacity`（`0..1`）、`expansion`（`-1000..1000`px）、`inverted`（或 `invert`）、`mode`（`none`/`add`/`subtract`/`intersect`/`lighten`/`darken`/`difference`）。
  - 遮罩关键帧 `keyframes[]`：按片段本地 `time`（`0..duration`）动态更新 `feather`、`opacity`、`expansion`、`path`、`center`、`size`（对 `rectangle`/`ellipse` 自动重算四顶点/贝塞尔路径）。
  - 遮罩关键帧可选 `interpolation`：`linear`（默认，线性过渡）或 `hold`（保持当前形状，到下一个关键帧所在帧再一次性跳变，用于宫格逐格弹出、方框/圆形阶梯放大等“定住再跳”效果）。`hold` 在校验期展开为“下一关键帧前一帧（按 `canvas.fps`）的同状态副本”，因此不同 `fps` 下都精确到帧；使用 `hold` 时关键帧时间不可重复。遮罩路径不支持 `easeIn`/`easeOut` 等缓动，传入会直接报错。
- **色键抠像：`chroma`**：
  - `method`：`"ultra_key"`（默认，专业绿幕/蓝幕抠像，支持 `key_color`/`color` `#RRGGBB`、`setting`、`output`、`transparency`、`highlight`、`shadow`、`tolerance`、`pedestal`、`choke`、`soften`、`spill`、`contrast`、`mid_point`、`desaturate`、`range`、`spill_luma`，别名 `strength`/`feather`）或 `"color_key"`（支持 `color`/`key_color`、`tolerance` `0..255`、`thin` `-5..5`、`feather` `0..50`）。
- **混合模式与转场**：
  - `blend_mode`（字符串，如 `screen`、`multiply`、`overlay` 等）或 `mix_mode`（对象或字符串，支持 `opacity` 设定不透明度）。
  - `transition`：字符串名称（如 `"Cross Dissolve"`）或对象 `{"name": "whip", "duration": 0.14, "frames": 8, "edge": "in"|"out", "align": "center"|"start"|"end", "reverse": false, "params": {"direction": 1, "blur": 90}}`。引擎在所有视频片段全部入轨后统一挂接边界转场，避免首片段无前邻边界失败；除常规溶解外，FilmCraft 原生支持方向动感转场 `whip`、`cross_zoom`、`zoom_blur`、`travel_motion`、`pull_motion`、`motion_camera`、`directional_blur_transition`、`dip_to_black`、`blur_dissolve`、`flash`。注意 FilmCraft 溶解转场的准确名称为 `"Cross Dissolve"` 或 `"blur_dissolve"`（勿误写裸 `"dissolve"` 触发未知转场校验报错）；重跑 `openedit build` 须使用全新或已清理的 `--out` 目录，避免目标目录已存在触发 `[WinError 183]`。
- **调色、滤镜、特效与响度：`grading` / `effects` / `filters` / `loudness`**：
  - `grading`：支持基础调色（`exposure`、`contrast`、`saturation` 映射基础饱和度，**注意 FilmCraft Lumetri `saturation` 中性值为 `100.0`、有效范围 `0..200`，切勿误传 `0.94` 等小数比例导致画面去色发灰；`contrast`/`highlights`/`shadows`/`temperature`/`tint` 中性值为 `0.0`、范围 `-100..100`**、`highlights`、`shadows`、`whites`、`blacks`、`temperature`、`tint`）、创意/锐化/暗角（`creative_sat`、`vibrance`、`sharpen`/`sharpness`、`faded_film`、`look_intensity`、`vignette`（`-5..5`）、`vignette_midpoint`、`vignette_roundness`、`vignette_feather`）、曲线（`luma_curve`、`rgb_curves`、`hue_vs_sat`、`hue_vs_hue`、`hue_vs_luma`、`luma_vs_sat`、`sat_vs_sat`）、三色轮（`wheels` / `primary_wheel` 的 `shadows`/`midtones`/`highlights` `[x, y]` 与 `*_l` 亮度）、HSL 二级调色（完整 `hsl` 对象或单组简写 `red_hsl` / `green_hsl` / `blue_hsl`，支持 `lightness` 自动编译至 `hue_vs_luma`）、`input_lut` 与 `lut`/`look`、局部椭圆校色遮罩 `local_circle`。
  - `effects` / `filters`：字符串或 `{"name": "...", "params": {...}}` 数组，映射为 FilmCraft `effects.apply` + `effects.setParam`。
  - `loudness`：应用于带音轨视频片段（`volume > 0`），支持目标响度数字（LUFS `-60..0`）或 `{"target_lufs": -16.0, "type": "dialogue|music|sfx|ambience", "enabled": true}`，通过 FilmCraft `essentialSound.setType` + `essentialSound.autoMatch` 自动匹配响度。
  - `denoise` / `animations` / `background` 为兼容保留字段，不直接编译，验证时会明确输出警告提示改用 `denoise-audio` 或 EffectCraft `overlays[]`。

## 独立音频轨：`audio[]`

- **必填**：`path`（必须含有效音频流）、`start`、`duration`。
- **可选**：`source_in`、`speed`（`0.25..4.0`）、`volume`（`0..4.0`）、`track`（**v1/v2 默认值为 `"voice"`**）、`fade_in` / `fade_out`（秒，`fade_in + fade_out <= duration`，编译为 FilmCraft `constant_power` 入/出淡变转场）、`loudness`（LUFS 数字或 `essentialSound` 配置对象，按 `voice`/`bgm` 轨道默认推断 `dialogue`/`music`）、`denoise`（校验期提示使用离线 `denoise-audio`）、`beat_marks`（严格递增的源时钟秒数列表，按 `source_in`/`speed` 换算为程序时间轴黄色节拍标记 `#FFD54F`）。
- **动态音量关键帧 `keyframes[]`**：每项格式 `{"time": t_sec, "value": linear_gain}`，由 `runtime_core.validate_parameter_keys` 严格校验：非空数组、**必须从 `time == 0` 起步**、本地时间与源时间均严格递增、`value in [0, 10]`；构建时由线性增益转为分贝（dB）写入 FilmCraft 音量关键帧（如 `ducking` 生成的闪避曲线）。

## 字幕与图形标题：`captions[]`

- **必填**：`text`（1..4000 非空字符）、`start`、`duration`。
- **双模式 `kind`**：
  - `kind: "graphic"`（默认）：默认置于 `track: "captions"`，编译为 FilmCraft `graphics.newText` 矢量图形文字层，默认坐标 `(x=0.0, y=-0.7)`（或直接传像素 `position: [px, py]`），支持 `font` / `font_style` / `font_path`（静态 TTF/OTF）、`size`（`1..500`）、`color` / `stroke_color` / `background_color`（`#RRGGBB` 或 `#RRGGBBAA`）、`border`/`stroke`、`stroke_width`、`background`、`shadow`、`bold`、`italic`、`align`、`style.alpha` 与 `transform.alpha`；**同轨连续放置多条图形字幕时，起止时间须按 `canvas.fps` 对齐整帧并留 ≥1 帧空隙（如结束按 `end_frame - 1` 折算），避免帧四舍五入触发 `graphics.newText: V<N> is not free here` 槽位碰撞**。
  - **描边默认值**：`border` 默认 `true`，`stroke` 是它的同义字段（只写 `stroke: false` 即可关闭描边；两者同时出现且取值相反时报错）。未写 `stroke_width` 时按字号自动取 `size × 0.08`（限制在 `1..4` px），避免小字号被固定 4px 描边吃掉笔画；显式 `stroke_width` 超过 `size × 0.1` 时校验期给出警告。图形文字描边不支持透明度，`stroke_color` 带非 `FF` 的 Alpha 会被当作不透明渲染并给出警告。小字号片名建议 `border: false` + `shadow: true`。
  - `kind: "subtitle"`：默认置于 `track: "C1"`，创建独立 Subtitle 字幕轨并可在导出时烧录画面或随时间轴保留。
- **同句多色重点词：`highlights[]`**：
  - 配列元素：`{"start": int, "end": int, "color": "#RRGGBB"}`，遵循半开字符区间 `0 <= start < end <= len(text)`，构建前排序并拒绝任意两段重叠。
- **图形关键帧：`keyframes[]`**：支持 `position_x`/`position_y`/`uniform_scale`/`scale_y`/`rotation`/`alpha`，按时间分组合并通过 `graphics.set` 写入精确关键帧。

## 高级动效透明叠加层：`overlays[]`（别名 `motion_graphics[]`）

```json
{
  "name": "hero_title_fx",
  "track": "overlay",
  "start": 0.4,
  "duration": 3.0,
  "layers": [
    {
      "type": "text",
      "name": "title",
      "text": "开源双核渲染",
      "size": 76,
      "color": "#FFFFFF",
      "stroke_color": "#0F172A",
      "stroke_width": 4,
      "position": [960, 480],
      "keyframes": [
        {"path": "opacity", "keys": [{"time": 0, "value": 0}, {"time": 0.35, "value": 100}], "interpolation": "easeOut"}
      ]
    }
  ]
}
```

- 每项必须唯一命名 `name`（1..64 安全字符），指定 `start`、`duration`（`0.04..3600`s），可覆盖 `width`/`height`/`fps`（否则继承画布设置），可选 `backend`（`"effectcraft"` 默认，或 `"hyperframes"`、`"blender"`），可选顶层 `motion_blur`（仅 EffectCraft，开启合成运动模糊 `comp.setSwitch`），默认进入 `track: "overlay"`。
- 当 `backend: "effectcraft"`（默认）：必须提供 `recipe`（**22 个** EffectCraft 配方含 `velocity_cut`/`frosted_glass_tag`/`portal_mirror_composite`/`ghost_clone_echo`/`match_cut_mask_wipe`，配合可选 `params`，与 `layers`/`script` 互斥）、`layers`（支持 `solid`、`shape`、`footage`、`text` 与 `camera`；其中 `footage` 支持 `time`/`in`/`out`/`duration`/`anchor` 及 `time_remap`/`timeRemap` S 形曲线时间重映射，可见图元支持 `three_d` Z 轴景深坐标 `[x, y, z]` 与单层 `motion_blur`，`camera` 支持 `camera_type`/`preset`/`position`/`poi` 与 `transform/position`/`cameraOptions/zoom` 关键帧；保留 `keyframes`/`expressions`/`effects`/`highlights`/`text_preset`/`styles`/`masks`/`blend_mode`/`builtin_presets`）或 `script`（AE 风格 `.jsx` / JS 源码）。
- 当 `backend: "hyperframes"`（可选数据动画、Catalog 组件与 HTML/GSAP/Shader/3D 叠层后端，Apache-2.0）：支持 `recipe`（**14 套** 配方：`kpi_bar_chart`、`kpi_counter_banner`、`comparison_table`、`milestone_progress`、`viewfinder_hud`、`polaroid_grid`、`filmstrip_reel`、`text_matte_dissolve`、`ui_flow_stage`、`kinetic_ui_title`、`magic_bento_beam`、`spotlight_reveal`、`candlestick_chart`、`editorial_collage_card`；其中多卡/胶片/字体遮罩/拼贴容器支持传入原生活视频 `video` / `fill_video` + `source_in` 而不局限于静图）或 `html`（本地 `.html` 工程路径或内联 HTML 字符串，可搭配 `openedit hyperframes-catalog` 安装的 `blocks/`/`components/`/`shaders/` 等全部子目录并自动补齐本地 `vendor/gsap.min.js` 与 `vendor/cjk.ttf`，与 `recipe` 互斥，不可混用 EffectCraft 的 `layers`/`script`/`effects`/`motion_blur`），另支持可选 `variables`（JSON 参数对象，仅搭配 `html`）、`check`（布尔，非草稿模式追加运行 `hyperframes check` 布局与对比度质检）、`allow_network`（默认 `false`，拒绝 `index.html` 与 `compositions/`/`blocks/`/`components/` 中的外部 HTTP(S) 资源；Catalog 模块若需拉取外部 CDN 库则显式设 `true` 或改写为本地引用）与 `font_path`（覆盖本地静态 CJK `.ttf`/`.otf` 字体，映射为 `vendor/cjk.ttf`）与 `fonts`（可选多字体映射对象 `{"serif": "C:/.../STZHONGS.TTF"}`，最多 8 个别名、`[A-Za-z0-9_-]`，仅限 `.ttf`/`.otf`/`.woff2`/`.woff`；自动硬链接或拷入 `vendor/fonts/<alias><ext>` 并计入 `overlay-cache` 哈希，供手写书法 + 衬线双字体排版零冗余复用）。需单独抽取某时刻透明 PNG 快照验收排版时，可用 `hyperframes render <目录> --format png-sequence --start T --end (T+0.04) --fps <fps> -o <输出目录>`；含 WebGL 着色器的模板须配 `--browser-gpu`。详见 [动效配方与手法映射](recipes.md)。
- 当 `backend: "blender"`（可选本机 Blender 5.2+ 3D 透明叠层后端）：必须四选一指定 `glb`（`.glb`/`.gltf`）、`blend`（`.blend`）、`script`（`.py`）或 `skill` + `skill_script`（按需运行 `EL4CTEO/blender-skills` 脚本）；可选 `engine`（`auto`/`cycles`/`eevee`）、`samples`、`backdrop`（`transparent`/`dark`/`white`，默认 `transparent`）、`transparent`（默认随 `backdrop`）、`hdri`（`studio_small_09`/`studio_small_08`/`photo_studio_loft_hall`/`none` 或本地 `.hdr`/`.exr`）、`mode`（`turntable`/`orbit`/`preview`）、`material`（`keep`/`ceramic_white`/`matte_dark`/`brushed_metal`）、`rot`（`[rx, ry, rz]`）、`camera`（`distance`/`elevation`/`lens`/`fov`）、`frame_start`/`frame_end`、`params` 与 `script_args`。详见 [本机 Blender 指南](blender.md)。
- 构建时自动由对应后端无头渲染为 `ProRes 4444 RGBA (.mov, yuva444p12le)`，经完整 Alpha 与严格解码校验后置于 FilmCraft 对应视频轨。

## 嵌套合成组：`composites[]`

- 将一个或多个已存在轨道上的视频/叠层/图形片段打包为 FilmCraft 嵌套序列（`timeline.select` + `clip.nest`），再对外层嵌套片段统一施加整体变换、关键帧、混合模式、遮罩、调色与滤镜：
  - **必填**：`tracks`（非空已声明轨道名数组）。
  - **可选**：`name`、`start`、`duration`（若指定则按时间区间交集筛选选中片段；省略时选中这些轨道上的全部已入轨片段）、`transform`、`keyframes`、`motion_easing`、`camera_motion`、`blend_mode`、`mix_mode`、`mask`、`grading`、`effects`、`filters`。

## 轨道顺序与来源 Sidecar 约束

- **轨道类型与重叠校验**：同一 `track` 名称不能同时承载不同类型的项目（`video` / `text` / `audio` / `effect` / `filter`），且同一轨道内不可发生区间重叠。
- **自动分轨 `track: "auto:<前缀>"`**：`clips[]`、`captions[]`、`overlays[]`、`audio[]` 中写 `auto:flash` 这类轨名的项目，会在校验期按开始时间贪心打包进最少的互不重叠轨道 `flash1..N`（同一开始时间保持数组顺序；编号自动跳过已被显式使用的轨名），适合大量短促闪白、揭示块等叠层。编号越大的轨道越靠上层。若同时写了 `layer_order`，须在其中放一个 `"auto:flash"` 占位，校验期会原地展开为 `flash1..N`；漏写会报错。同一前缀只应承载同一类型的项目。
- **`layer_order`**：若显式提供，必须不重复、无空白、且与工程中**实际出现的所有非空轨道集合完全一致**（包括视频、透明叠层 `overlay`、图形字幕、Subtitle 字幕轨与音频轨名称，若连带音轨 `A1` 会由 `clips[].volume > 0` 自动激活，也可先省略或显式列出所有活跃轨名）。
- **`.provenance.json` Sidecar**：若引用媒体同目录存在 `<文件名>.provenance.json`，则必须同时包含 `"license_verification": "agent_review_recorded"`、非空 `review_note` 与匹配的实时 `sha256` 摘要，否则 `build` 在建目录前即中止并报错。

## 安全轨道复用

`openedit layout-tracks --plan <已生成计划> --out <不存在的新计划.json>` 对含显式 `layer_order` 的多轨计划，按整轨尝试复用不同时段的普通视频叠层轨，独立输出新计划与 `.layout.json` 映射报告，便于使用者在 FilmCraft GUI 中打开 `.fcproj` 人工微调，同时保持源计划与已保存工程原样不动（目标或报告已存在时直接拒绝）。

- **安全边界与受保护轨道**：主视频轨 `video`、已有多片段职责轨、`composites` 成员轨、`overlays` 透明叠层轨、`captions` 字幕轨、`audio` 音轨、`effects`/`filters` 屏障，以及含 `transition`、`matting_cache`、`mix_mode`、`blend_mode`、`chroma`、`speed_curve`、`motion_easing` 或 `camera_motion` 的片段轨均保持不合并、不越过重叠区。
- **映射核查**：合并后的轨名为 `复用叠层N`，`.layout.json` 记录原轨、片段序号、起止时间与合并原因。无显式 `layer_order` 或无安全可合并轨道时返回 `unchanged`，沿用原计划；轨道整理不改变画面与声音内容，也不替代预览核帧与用户人工微调验证。
