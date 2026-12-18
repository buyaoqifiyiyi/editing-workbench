# 运镜冲击力、无痕动势转场与音乐呼吸感实战法则

> **直接代码化执行入口**：速度曲线与阶梯卡拍见 `motion_curves`（含 `tilt_drift_up|down`、`handheld_micro`、`focus_point`）；运镜方向对冲自动拦截见 `audit.connection_qc.motion_direction_clashes`；光学畸变爆发/冲击转场用 `velocity_cut`、`whip_transition`、`impact_punch` 与 `shader-fx`；鼓点与呼吸律动见 `beat-apply --groove-mode tight_loose --withhold-before-drop` 与 `editorial-ops`。证据明细归档于 [来源与证据](creative-knowledge-sources.md)。

## 一、运镜冲击力、防黑边与四忌

- **爆发感核心**：微幅反向预备（Anticipation）+ `Optics Compensation`（`ec.distort.opticscompensation`，`reverseLensDistortion: true`）+ 陡峭速率手柄 + 外层 `Motion Tile`（`ec.stylize.motiontile`，`mirrorEdges: true`）防黑边；旋转接续尾势（如 `-90° -> 0°`）。
- **四条运镜红线**：禁方向对冲、禁夹停滞碎尾、禁无缓冲线性陡变、禁无动机跳轴跳景别（`audit.editorial_qc` 自动抓单调机械 cut）。

## 二、快对快、慢对慢与无痕动势转场

- **超级变速铁律**：A 镜尾加速冲入切点时，B 镜首必须同处高速再缓降回常速（**快对快、慢对慢**），120fps 在 30fps/60fps 优先整除降速（`0.25x` / `0.5x`）；暗场低对比慎强用光流补帧防撕裂。
- **Walter Murch 排序（情绪 51% > 故事 23% > 节奏 10% > 视线追踪 7%）**：保住接续视线落区与动作接力，透明主体可经 `openedit matting` 提前半拍跨镜穿屏盖切点。

## 三、音乐驱动、鼓点分轨与节奏呼吸感

1. **先分轨再选曲段**：先摸清前奏/副歌（Drop）/间奏再下手（拒从 `0:00` 死剪前 30s）；按 `openedit separate --stems all --gpu` 拆出 `drums.wav` 再跑 `openedit beats` 定重锤 Kick 与轻切 Snare，BGM 始终锁原速不随画面变速变调。
2. **四条呼吸与节奏突变律**：
   - **拒当机械“变速齿轮”**：用 `beat-apply --groove-mode tight_loose` 保持“一张一弛（快慢快 / 三紧一松）”；
   - **高密蓄力与高潮留白**：干净特写 `3–10 帧` 蓄力快切后接 `0.5–1.5s` 短暂抽空停顿（`editorial-ops inject-pause --mode pre_climax` / [声画先入后出桥接](creative-knowledge-techniques.md#声画桥接与信息错位)），重砸在 Drop 第 1 拍爆发；
   - **多层叠加节奏**：AE/叠层合成可保持 `main_track` 稳态（0–6 段底片），靠上层文字/遮罩按 **0.5–0.9s（密集 MV）** 或 **1.3s+（蓄力）** 轮换出节奏感（参见 [节拍卡点](beat-marking.md)）。

## 四、高密炫技片无痕转场与防踩坑纪律

- **零跳变桥接**：`velocity_cut` 叠层须启 `settle_to_100: true`（或用 `whip_transition`）锁死首尾 `100%` 缩放与 `0°` 旋转；入场源时钟按半程前扣并用 `tpad` 补短尾，防跳帧与回弹。
- **FFmpeg 自定义几何光刃色彩坑**：`xfade=transition=custom` 写高亮光刃表达式前须先 `format=gbrp`、转场后再回 `format=yuv420p`，严禁在原始 `yuv420p` 直接叠加亮度污染 UV 通道发紫发绿。
- **分层渲染预算**：EffectCraft 含 `MotionTile + RadialBlur + Optics + Chromatic + MotionBlur` 单条约 `60–75s`，大批转场宜走「EffectCraft 光学核心 + FFmpeg 极速几何/色散桥接」混合搭配，先跑 1 条实测基准耗时再报工期。
- **自动门禁入口**：原创动效与炫技宣传片用 `openedit audit --profile motion_showreel` 校验全局零重复、硬切占比（`<= 35%`）与后半段防塌陷。
