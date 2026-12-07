# 分层揭示、同源窗口补齐与主体穿插（代码路由版）

> 原图解长篇案例中的几何遮罩与层序规范已下沉为 EffectCraft 声明式配方；先调用对应配方或 AI 抠像工具，再结合本页边界自检。详细配方参数见 [动效配方库](recipes.md)，图层执行规则见 [组合方法](technique-combinations.md)。

| 场景目标 | 直接调用代码入口 | 关键约束（不可省略） |
|---|---|---|
| <a id="reveal"></a>**旧镜头底 + 同源分区渐显新画面** | `overlays[].recipe = "progressive_split_reveal"` 或 `"portal_mirror_composite"` | 同源副本严禁直接叠全图；用纯色阿尔法轨道遮罩按时间错拍揭示 |
| <a id="split"></a>**N 格渐进分屏 / 斜切转场重组全屏** | `progressive_split_reveal`（`vertical_strips` \| `horizontal_strips`）、`match_cut_mask_wipe` | FilmCraft 主轨原生 `mask` 必须显式传 `feather: 0`；条带拼合建议加分隔线并用纯色底查缝 |
| <a id="subject"></a>**主体连续 / 前景人物冲出画框** | `subject_interleave_stage` + [`openedit matting`](capabilities.md#ai-matting)（非绿幕 AI 抠像） | 同源透明主体副本必须与框内源 `time`/`source_in`/缩放旋转一致，否则必然双影 |
| <a id="occlusion"></a>**主文字/圆环与透明前景前后穿插** | `subject_interleave_stage`（自带 `interleave_rig` 主控点＋前后段圆环遮罩） | 背景/文字/前段绕环与主体全部绑定同一 `parent` 共同中心；需要复杂实景贴合再配 [绿幕与色度抠除](green-screen.md) |
| <a id="motif"></a>**高频小图形 / 分形母题定调收束** | `dot_grid_backdrop` / `halftone_print` / `kinetic_text` + `plan-pace` | 开场快速建立视觉母题，段落中段变换尺度或布局推进，末尾统一回到全画幅主体 |
