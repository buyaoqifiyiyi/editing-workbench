# AE 动效工艺实战指南：曲线手感、表达式、3D 运镜与反土味合成

> **直接代码化工具入口**：
> - 主轨运镜与情绪曲线：`motion_curves.CURVE_PRESETS`（含新增 `hover_hold` 滞空曲线）与 FilmCraft `clips[].camera_motion`（[计划格式](plan-format.md)）；
> - 验证无误的常用 AE 表达式模板：`motion_curves.get_ae_expression(name, ...)`（覆盖 `hover_float`、`wiggle_air`、`counter_floor`、`loop_pingpong`、`loop_cycle`、`counter_rotate`、`anti_scale_stroke`）；
> - 复合图层、`text_animators`、`line_draw` 与原生细节：见 [动效配方库](recipes.md) 与 [原生命令专题](craft-native-cookbook.md)。
- 111 项 AE 视效机制的纯开源 EC 0.27.0 映射、共性工程规则与 12 套特效技法配方索引：见 [EC 视效技法目录](ec-ae-vfx-catalog.md)。

## 一、速度/数值曲线手感与四大情绪

- **画外进场用减速（`easeOut`）、画内离场用加速（`easeIn`）、场内变化用缓入缓出**；匀速 `linear` 只用于旋转、加载进度或纯透明渐变；图表编辑器中关注过冲（`overshoot`）与慢漂滞空感（`hover_hold`，中间低速保留 `5%–15%` 漂移禁死停到 `0`）；高冲击碰撞瞬间速度**不归零**（[运镜转场与节奏卡点](camera-transitions-rhythm.md)）。
- 多关键帧路径必须平滑 `spatial_tangents`，`EffectCraft` 支持直接写 `ease: [{"side": "in"|"out", "speed", "influence"}]`。

## 二、预合成、轨道遮罩与防翻车参数

1. **同中心绑骨与曲线同步**：多图层共舞用 `type: "null"` + `parent`；蒙版/轨道遮罩（`alpha` 裁图形、`luma` 溶烟雾水墨）与被遮主体必须共享同一速度曲线与中心点，大缩放/抖动加 `ec.stylize.motiontile`（`mirrorEdges: true`）防黑角。
2. **修剪与发光实测红线**：
   - `path_vertices` 在 `space: "comp"` 下已按画布坐标绘出，**切忌再手写 `position: [0,0,0]`**（否则偏移半个画幅）；
   - **`ec.stylize.glow`** 真实参数名为 `based`、`threshold`、`radius`、`intensity`；暗底叠层须从 `t=0.0s` 起势防 `head_freeze`；表达式必须经 `expr.errors` 核验 `count == 0`（注意 `value + ...` 保关键帧、`Math.floor` 避 `0.4s` 提前跳字、`loopOut` 第 2 参是回溯关键帧数，可用 `valueAtTime` 做延迟滞后、`prop.convertExpressionToKeyframes` 烘焙精调）。

## 三、3D 摄像机绑骨与光感合成「反土味」

- **3D 摄像机空对象绑骨**：先 2D 定构图再开 `three_d: true`（远景天空保持 2D），相机不直接堆满旋转，用 `CamRigNull` + `twoNode` + `dof: true` + `motion_blur: true` 分层拉 Z 轴视差；复杂真实 3D 模型交 `colab-3d`。
- **光感与排版**：先用 `Multiply` 副光压暗边缘再用 `Screen`/`Add` 顺同一主光源方向局部提亮，投影（`dropShadow`）小距离紧贴底板（忌浮空大投影），装饰背景用 `ec.color.tint` 降至约 `30%` 饱和度保可读性，锐化控在 `15–25`。
