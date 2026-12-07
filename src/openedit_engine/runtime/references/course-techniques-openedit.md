# 已学课程实战总手册（纯开源 OpenEdit 映射 · 精简索引版）

> 原先整理的各套长篇理论课程现已直接映射到引擎工具与代码预设；查阅工具边界见 [能力状态](capabilities.md)、[计划格式](plan-format.md)、[动效配方库](recipes.md)，赛道预设用 `openedit style-profile list`。

## 关键帧曲线、缓动与运动力学

- **先定状态后选曲线**：`clips[].keyframes[]`（支持 `linear`/`smoothstep`/`easeIn`/`easeOut`/`bezier`/`hold`/`continuousBezier`）与 `overlays[].layers[].keyframes[]` 控制起点、到位停顿与回弹斜率 `dv/dt`；匀速平移/进度条用 `linear`，挤压拉伸分别关键帧化 `scale_x`/`scale_y`。

## 抠像、边缘质检与前景穿插

- 均匀单色幕用 `clips[].chroma`（`ultra_key`/`color_key`）；**非绿幕 AI 抠像**与复杂背景人物统一用 [`openedit matting`](capabilities.md#ai-matting)（MIT `BiRefNet` / `RVM` 输出直通道 ProRes 4444），黑/灰/白三底验边后再用 `subject_interleave_stage` 做前后穿插与重影（[绿幕与色度抠除](green-screen.md)、[主体与图形穿插](subject-graphic-interleave.md)）。

## 运动跟踪、失准修正与竖屏跟拍

- **单目标跟踪**：[`openedit tracking`](capabilities.md#offline-tracking)（CSRT）+ `tracking-apply` 写位置关键帧，目标出画或重度遮挡时分段接续，严禁被隐藏轨干扰。
- **横转竖跟拍**：直接调用 [`openedit auto-reframe`](capabilities.md#auto-reframe)（硬切边界隔离 + YuNet 人脸追踪 + `fit="cover"` 防黑边）。

## 动态几何蒙版与钢笔贝塞尔遮罩

- FilmCraft 原生 `clips[].mask`（`rectangle`/`ellipse`/`polygon`/`bezier`）做硬边条带或分屏拼接时务必显式设 **`feather: 0`**；固定底图扫窗请动画 `mask.keyframes[]` 而非整层位移；多片渐进分屏直接用配方 **`progressive_split_reveal`**（[组合方法](technique-combinations.md)、[分层揭示](layered-reveal.md#split)）。

## 多级嵌套合成、字中视频与动漫分层排版

- 跨层整组运镜与局部校色统一装入 **`composites[]`** 保留可编辑性；**字中视频**直接用 EffectCraft 配方 **`text_video_knockout`**（或 HyperFrames **`text_matte_dissolve`**）；动漫人物重影＋双层错位字＋圆环穿插可直接调用 **`subject_interleave_stage`** / **`hero_ring_cutout`** 与 **`kinetic_text`**（错峰入画 + 尾帧齐剪）。

## 超燃卡点接力与多图模板编排

- 节拍检测用 `openedit beats` / `music-structure`，按 `tight_loose` / 跨拍步幅与前后闪光切镜用 **`beat-apply --flash-strobe`**，重排三短一长或渐慢接管用 **`editorial-ops plan-pace`**；四角小窗积累、斜切穿屏与照片墙收束分别用 **`pip_card` / `match_cut_mask_wipe` / `polaroid_grid` / `progressive_split_reveal`**。教程口述帧数按当前 `canvas.fps` 换算物理秒数。

## 四角透视、3D 空间运镜与特效参数关键帧

- 3D 摄像机运镜、斜向文本墙与空间聚焦推进通过 `overlays[]` + **`effectcraft-exec`**（或 `spatial_lyrics_3d` / `chat_dialogue_stage`）完成；调色＋扫光＋镜头光斑一键三步链用 **`shader-fx chain --preset warm_cinematic|neon_night|action_impact`**；冲击效果遵循 `0 → 峰值 → 0` 短区间 `Add`/`Screen` 混合（详见 [EffectCraft 能力](capabilities.md#effectcraft-overlays)）。

## 变速、倒放与当前能力边界

- 恒定变速/倒放：`clips[].speed` / `clips[].reverse` / `openedit reverse`；**片内非线性曲线变速坡道与光流补帧慢动作**已内置 **`clips[].speed_curve`**（与 `editorial-ops plan-pace --preset decel_to_slowmo`）及 **`openedit interpolate`**（Vulkan RIFE + `--deband`）。改速须核对可用源时长，细线/刀刃高速遮挡极易出现光流边缘涂抹，务必人工审看预览。

## 完整调色工作流：基础校正、曲线色轮与局部调色

- 调色统一先白平衡与基础明暗，再上风格与局部调整，全部映射到 FilmCraft Lumetri（[色彩引擎](capabilities.md#filmcraft-grading)）：
  - `clips[].grading` 完整支持 `luma_curve`、`rgb_curves`、5 组 HSL 曲线、**三色轮**（`wheels.shadows`/`midtones`/`highlights`）、二级抠色 `hsl` 与局部椭圆遮罩 **`local_circle`**；
  - 跨多镜头“调节层”等价做法：将片段包进 **`composites[]`** 后在外层挂接 `composites[].grading`，预设盘可直接套用 `style_profiles`（`anime_mix` / `commercial` / `vlog` / `documentary` 等）。

## 声音处理、字幕高亮与口播粗剪一条龙

1. **人声分离**：[`openedit separate --gpu`](capabilities.md#separation)（5.1/7.1 环绕声自动无损拆中置，双声道走 `htdemucs` ONNX）。
2. **口播粗剪与字幕高亮**：[`openedit rough-cut`](capabilities.md#rough-cut)（Silero VAD 去气口 + Whisper 词级对齐 + `--karaoke-mode`；按停顿切句与能量分级用 `captions --stress-audio`）。
3. **动态闪避与转场声链**：[`openedit ducking`](capabilities.md#ducking)（支持人声间隔反向呼吸引导）＋ `sfx`（含 `reverse` / 组合音效与前置预铺）。
4. **母带与体检**：[`openedit audio-master`](capabilities.md#audio-master)（EBU R128 `streaming`/`podcast`/`broadcast` + `--tail-stop-at` + `--sfx-hinge-splice` + `--muffle-span`）；缺独立多段参量 EQ 时保留无损分轨供外部精细修整。
