# 绿幕与色度抠除：跨类型的合成方法

## 选型依据

色度抠除与 AI 抠像按素材条件与合成目的选用，不限片种：

| 素材条件 | 处理选择 | 关键判断与执行边界 |
|---|---|---|
| **均匀绿幕 / 蓝幕 / 单色底** | 原生 FilmCraft `clips[].chroma`（`ultra_key` 默认支持抑色/`desaturate`，或 `color_key`）+ 局部静态蒙版 | 需查发丝、阴影、反光与主体同色区域；分片改容差，禁把固定强度当万能公式 |
| **已带直通道 Alpha** | 直接作为前景叠加（配 `subject_interleave_stage` 等配方） | 必须实查 Alpha 通道，不能仅凭 `.mov` 后缀推定含透明底 |
| **非绿幕复杂背景人物/前景** | **`openedit matting`** 离线 AI 抠像输出 `ProRes 4444 RGBA`（`matte.mov`, `yuva444p12le`），再入多轨或 `subject_interleave_stage` | 商用首选 MIT `BiRefNet` 或 GPL-3.0 `RVM`（`MatAnyone 2` 为 NTU 非商业许可，`RMBG-1.4` 仅限测试）；遮挡物下无像素证据，禁靠外置平滑糊边 |

## 原生执行顺序

1. **定层序再取色**：先写清“底景 → 夹层字/图形 → 透明主体 → 前段局部遮挡”，复杂共同缩放直接包进 `composites[]`（见 [混合模式与合成](capabilities.md#filmcraft-blend)）或调用 [空间动效卡](subject-graphic-interleave.md) 对应的 `subject_interleave_stage` 配方（[计划格式](plan-format.md)、[动效配方库](recipes.md)）。
2. **三底多帧验边**：先置黑底（查亮边残片）、灰底（查锯齿）与白底（查内部漏洞），再合回真实背景做连续帧播放核查，不以单帧代替全段。
3. **穿插与同机位实拍**：做前后穿插需复用同源同 `source_in` 的前景；物体从屏幕/道具里出现时优先同机位两次实拍对齐交互瞬间；素材来源合规按 [素材来源流程](stock-sources.md) 核验。

### 非绿幕 AI 抠像（`openedit matting`）速查

- **核心命令**：`openedit matting --input <前景> --out <新目录> [--backend auto|matanyone2|rvm|birefnet|rmbg] [--gpu] [--decontaminate] [--defringe 1] [--bottom-feather 0.12] [--clean-color-holes blue_sky]`
- **质量门禁**：输出 `matte.mov`（通过严格全解码）及 `matting-report.json`（关注 `adjacent_alpha_mad` / `dropout_warning`），交付前必叠真实背景抽帧复核。
