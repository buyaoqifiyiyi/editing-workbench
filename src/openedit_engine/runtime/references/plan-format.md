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
- **可选顶层字段**：`mode`、`backend`、`audio`、`captions`、`overlays`（兼容别名 `motion_graphics`，两者自动归一化为 `overlays`）、`effects`、`filters`、`composites`、`layer_order`、`main_track`、`notes`、`missing_assets`、`export`、`allow_vip_effects`、`emotion_curve`、`style_profile`、`impact_flash_windows`、`art_direction`。
- **独立影视美术与排版规范 `art_direction`**（有字幕、动效叠层、多镜静态落版或指定抽查时码时，用于约束全片视觉母题与样张验收）：
  - 字段：`motif` / `visual_signature`（视觉母题）、`palette`（`#RRGGBB`/`#RRGGBBAA` 字典含 `primary`/`secondary`/`accent`/`background`/`text` 或文字说明）/ `palette_mood`、`typography`（`title_font`/`body_font`/`subtitle_font`/`scale_hierarchy` 字典或文字说明）、`layout_margins`（版面安全区与留白）、`motion_logic`（入出动效与节奏原则）、`avoid_cliches`（禁用廉价模板说明）、`sample_times`（1..16 个严格小于时间线总时长的抽查秒数，须在实渲染样张中按半帧精度核验）。
- **剪辑意图字段 `clips[].editorial`**（可选）：支持 `shot_id`、`scene_id`、`role`（`info|emotion|transit|prep|action|reaction|hook|finale`）、`shot_scale`（`ECU|CU|MCU|MS|FS|WS|EWS`）、`camera_id`、`state_group`、`info_weight`（`low|medium|high`）、`track_mode`（`quiet_drama|action_burst`）、`entry_bridge`（入点衔接设计）、`audio_bridge`（出点声桥承诺，首镜不丢；非否定/非普通底噪即计入核查）、`cut_motivation`（剪辑动机）、`bridge_track`（预期独立声桥轨名；全长总混/BGM 即使同名也不计作独立声桥）、`required_speech`（必说句字符串或 1..32 条数组）、`voice_source`（`live_recording|native_video_audio|high_expressive_vo|libtv_vo|silent_intentional`；`edge_tts|piper_tts|preview_tts|patched_with_preview_tts` 在正式放行期硬阻断）。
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
  - `kind: "graphic"`（默认）：默认置于 `track: "captions"`，编译为 FilmCraft `graphics.newText` 矢量图形文字层，默认坐标 `(x=0.0, y=-0.7)`（或直接传像素 `position: [px, py]`），支持 `font`（**实际生效的字体族名**，如 `"Microsoft YaHei"` / `"Noto Serif SC"`；仅写 `font_path` 而不写 `font=` 时 FilmCraft 会忽略该路径并回退默认字体，`validate` 将批量告警且 `audit` 会阻断正式放行）/ `font_style` / `font_path`（供外置字形检查使用，不替代 `font`）、`size`（`1..500`）、`color` / `stroke_color` / `background_color`（`#RRGGBB` 或 `#RRGGBBAA`）、`border`/`stroke`、`stroke_width`、`background`、`shadow`、`bold`、`italic`、`align`、`style.alpha` 与 `transform.alpha`；**同轨连续放置多条图形字幕时，起止时间须按 `canvas.fps` 对齐整帧并留 ≥1 帧空隙（如结束按 `end_frame - 1` 折算），避免帧四舍五入触发 `graphics.newText: V<N> is not free here` 槽位碰撞**。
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

## 创意审查与正式终验门禁（`editorial-ops finalize`）

`validate`、`build` 与 `audit` 默认输出 `creative_review`（`openedit.creative_review.v1`），并将未终验产物标为 `delivery_ready: false`（`release_stage: "review_only"` 或 `"blocked"`）。核验规则：
- **声画衔接**：切点表复用 `connection_qc` 仅认真实连接手段（`accent` 叠层不计入）；独立声桥须具非零音量且双侧跨切点 ≥2 帧，无条件排除全长总混/BGM；画面过渡承诺不被音轨代替，声桥承诺不被叠化代替。
- **旁白完整与转写绑定**：仅当外部转写 JSON/SRT 携带与当前成片一致的真实 SHA-256（或由同目录匹配大小与分段的 `transcript-report.json` 佐证）时自动标为 `transcript_verified`，绝不回退字幕顶替；无绑定转写但确有音轨时保持待人工听证（`review.speech_reviews`）。
- **图文样张**：仅认 `<build_dir>/previews` 或 `<audit_dir>/inspect_frames` 内经真实 SHA-256 与 PNG 像素校验的实渲帧；静态落版/图片层保持人工目视提醒，不冒充 OCR。

完成完整连续视听与用户本人终审后，运行独立终验命令生成**全新**正式交付回执（绝不修改原 `audit-report.json` 或成片，目标 `--out` 已存在时拒绝覆盖）：

```sh
openedit editorial-ops finalize --audit <audit-report.json> --export <同一成片.mp4> --review <人工审片记录.json> --out <新交付回执.json>
```

`<人工审片记录.json>` 须由真实用户审片后如实填写（严禁预填通过、占位词或由 Agent 代签；程序会现场重验计划文件、构建报告、`build/edit-plan.json`、`.fcproj`、成片分辨率/严格解码与样张 PNG，但无法从密码学上认证操作者物理身份）：
- `export_sha256`：与当前成片及 `audit-report.json` 完全一致的 64 位 SHA-256。
- `reviewer_actor`：必须为 `"user"`。
- `continuous_audiovisual_review`：`{"verdict": "approved", "watched_full_duration": true, "listened_full_audio": true, "notes": "<具体连续看片听音结论>"}`。
- `user_final_acceptance`：`{"accepted": true, "statement": "<用户明确终审认可说明>"}`。
- `role_reviews`：完整涵盖 `director`、`cinematographer`、`editor`、`art_director`、`sound_director`、`audience` 六个视角（各含 `verdict` 与具体 `notes`；仅无图文时 `art_director`、无音轨时 `sound_director` 可填 `not_applicable`）。
- `visual_sample_reviews`（有图文/样张时必填）：每项须同时精确匹配 `category`、`time_s`（半帧内）与实渲 PNG 的 `sha256`，并附 `verdict: "approved"` 与具体 `notes`。
- `speech_reviews`（存在无绑定转写的必说句时必填）：按 `shot`、`window`、`heard_phrases`、`verdict: "approved"` 与实听 `notes` 逐镜确认；若备注含预演补字说明，另须提供 `voice_source_verifications`（`verified_non_tts: true` 与音源证据）。
- `major_cut_comparisons`（存在未解决重大硬切/预混声桥时必填；零音源明确声桥不可靠对比跳过）：须列 ≥2 种不同 `compared_options`、选定 `chosen`、`time_s`、具体 `evidence`、`verdict: "approved"`，并附 `<audit_dir>/comparisons/` 内真实异版视频的 `alternative_path` 与 `alternative_sha256`。
- `resolved_attentions`（若 `audit-report.json` 含非硬阻断 `attention_reasons`）：逐条给出完整对应 `attention`（或 `attention_index`）、`verdict: "approved"` 与具体 `resolution`；确定性硬阻断与 `review_gate.pass_gate != true` 不可人工口头覆盖。
- **反自相矛盾证据校验**：`finalize` 拒绝在 `continuous_audiovisual_review.notes`、`user_final_acceptance.statement` 或各角色/样张/语音评语中写入与批准矛盾的措辞（如“仅跑了 ASR/未实听/只拿到 binary/暂定”）；`editorial-ops review-edit` 与项目记忆重载同步禁止 `agent_visual_check` 填写 `human_watch_listen` 或仅凭 `technical_qc`/`audio_waveform` 冒充用户审美认可（保留真实人工静帧审美记录）。

### 原速保护（`speech_retime`）与分层审片收据（`evidence_summary`）

- `clips[]` 与 `audio[]` 均支持可选 `speech_retime` 对象：`{"baked_speed": 1.25, "original_duration": 10.0, "user_authorized": true, "reason": "用户明确同意加速 1.25 倍以压入 60 秒"}`（`user_authorized` 须为严格布尔值，为 `true` 时 `reason` 不可为空或占位词）。
- 可听人声轨（`voice`/`dialogue`/`vocal`/`vo` 等）或带声明原声对白的 `clips[]` 一旦存在未经 `user_authorized: true` 授权的加速、减速、`speed_curve` 或声明预烘焙变速，`validate` 会发出警告，`audit` 的 `creative_review.speech_retime_qc` 会写入硬阻断并阻止 `finalize` 放行（非对白 BGM/拟音、无声画面与运镜 `speed` 不受影响；工程草稿与原生变速能力保持可用）。
- `audit-report.json` 顶层输出 `evidence_summary`（分列技术检查、绑定母片 SHA-256 的 `speech_pace_qc` 转写/字幕密度风险、无时长上限分块覆盖率统计的 `editorial_qc.dialogue_boundary_qc`、机器审片图与未验证的人工目视/实听/连续播放/用户终验；`retime_verified` 始终为 `false`，密度检查不代表已实听验证），任何硬阻断、模块降级、已核失败的云端报告或有效 `attention_reasons` 均会使顶层 `status` 保持 `attention` 而非 `passed`。

### 七轮返工复查字段与边界（`revision_checks` / `action_beat` / `on_screen_cue` / `voice_direction`）

为防止局部修改后漏检旧问题或产生新错位，计划支持以下可选字段（旧计划省略时不写入默认值，不影响既有规范化哈希）：
- 顶层 `revision_checks`（可选，`1..32` 条非空纯文本短句，每条 `<=200` 字，拒绝“通过/ok/无”占位）：用于显式承接用户对话指出的旧问题、受影响邻近段及跨独立目录（如新建 `cut-vXX`）的返工复查项；每条均写入 `creative_review.revision_review` 与 `audit` 的 `attention_reasons`（并在 `finalize` 的 `resolved_attentions` 逐项闭环）。同目录仅只读加载当前目录下 `audit*` 中经校验的 `rejected`/`needs_revision` 反馈（绝不跨父目录扫描）。
- `clips[].editorial.action_beat`（可选，`<=240` 字）：声明该主轨镜头必须发生的真实主体动作；若对应素材为静态图片（即使带 `camera_motion` 推拉），`creative_review` 与 `finalize` 现场硬阻断。商业/宣传片（`commercial`/`product_promo`/`corporate_promo`）未声明的正文静图与超过 `6.0s` 的 `info`/`action`/`prep` 长停留也会逐镜标出待核（保留合法片尾名片、非主轨叠层与明确静态展示）。
- `clips[].editorial.on_screen_cue`（可选，`<=200` 字）：声明必须在本镜转场彻底清晰后露脸说出的首句短语（区别于允许 J/L-cut 的 `required_speech`）。优先用绑定母片 SHA-256 的词级/首句转写校验，无绑定转写时仅作 `caption_proxy` 提示（明确非实听）；早于清晰窗或存在多处同名歧义时提示复核。同时 `av_alignment.dialogue_cue_scene_map` 会逐条列出转写或字幕时间代理的起声镜号与下一镜切点/清晰时刻供人工复查（严格区分绑定转写与字幕代理，不代表实听）。
- `clips[].editorial.voice_direction`（可选，`<=200` 字）：写明人物身份、情境与语气意图，供配音选声与分轨/总混实听对照。

```json
{
  "revision_checks": ["核对开场举杯首字落回彩色主桌后", "核查片尾四处切镜转场与环境声无循环"],
  "clips": [
    {
      "path": "media/pour_motion.mp4",
      "start": 4.833333,
      "duration": 3.5,
      "transition": {"name": "blur_dissolve", "frames": 12, "edge": "in", "align": "center"},
      "editorial": {
        "shot_id": "S05",
        "action_beat": "工人起身端杯向镜头举杯",
        "on_screen_cue": "来 让我们共同举杯",
        "voice_direction": "现场聚餐工人真诚自然口吻，无播报腔"
      }
    }
  ]
}
```

- **成片跳变与环境声循环核验边界**：`audit` 复用 `media_qc.scan_ai_residue` 在 `connection_qc.export_observed_cuts` 区分时间线切点与源片内部跳变（角标叠层 `carried_element` 与同源切片不再遮蔽跳变）；`ambience_loop_qc` 仅对独立环境声轨做 4kHz 单声道波形周期自相关（0.7–10s、连续 ≥3 周期），只证明分轨波形周期重复，不代表识别出笑声语义，也不替代单轨与总混实听；音色情绪、口型与画面真实动作仍须人工连续视听确认。
