# 主体与图形、文字前后穿插（代码路由版）

> `CR-01..CR-06` 所总结的多层夹层与共同运镜规范，已沉淀为标准可调用配方 [**`subject_interleave_stage`**](recipes.md) 与 **`hero_ring_cutout`**。非单色背景先跑 `openedit matting` 生成透明前景，绿幕实拍详见 [绿幕与色度抠除](green-screen.md)。

## 直接调用方式与图层纪律

- **一键执行**：`overlays[]` 指定 `"recipe": "subject_interleave_stage"`，传入透明 `foreground`、可选 `background`、`headline`（自动置入主体**背后**）、`ring_count`（`1..2`，自动拆为**后半环在背、前半环过胸前**）与 `kicker`（自动置入主体**最前方**），全层统绑 `interleave_rig` 主控点同步推拉/漂移。
- **三层核对顺序（自底向上）**：
  1. **下层底板**：可选背景或 FilmCraft 主视频轨，保证主体离开前背景有独立节奏。
  2. **夹层与主体**：主体透明前景与穿插圆环/大字共父级运动；若背景为透明直叠，边缘过渡加小羽化、不用硬色块硬掩。
  3. **上层前景徽章/羽化收边**：短标签与前遮挡圆环只占小角或下半区，不抢主角人脸视线与动作路径。
- **真三层 3D 视差抠像红线**：严禁把抠像底景替换成死黑（失去真实环境光影即无抠像意义）；用膨胀 Alpha + OpenCV 修补制作原环境干净背景并加浅景深暗调虚化防“双头重影”，让人物头肩真正压住中景大字一部分，配合 `subject_interleave_stage` 的 `headline_image`、`headline_image_x` / `headline_image_y`（`0.0..1.0`，默认 `0.5`）与 `parallax_depth`（`0.0–1.0`）精准控制主体与标题遮挡咬合及三速独立视差。
- **默认穿插核查与能力边界（`executable`）**：`openedit audit` 默认运行 `editorial_qc.interleave_qc`（无需额外开关），对静态本地 RGBA `foreground` 与 `headline_image` 在初/中/末三时刻按 `plan_transform_estimate` 估算加权遮挡率（`<1%` `negligible`、`==0` `none`、`>95%` `full`、`no_base_ink` 均告警，提醒调 `headline_image_y`/`fg_scale`）；纯原生 `headline` 文本、视频前景或无 Alpha 素材标注 `unverifiable`，须实渲染抽帧复核——仅有位置与层级先后不等于真实穿插。
