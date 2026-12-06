# SAM 2 任意物体视频分割与蒙版追踪（`sam2`，Apache-2.0）

适用于“文字藏产品后”、单件商品局部提亮/换色、或常规前景遮挡跨镜转移（弥补矩形 `tracking` 易受旋转/遮挡丢框的不足，代码与权重均采用 Apache-2.0 可商用协议）。

## 常用指令

```powershell
# 1. 探测隔离环境与本地 checkpoint
openedit sam2 status

# 2. 用坐标点或边界框锁定任意物体，导出 ProRes 4444 透明通道 + 黑白蒙版 + 质心轨迹
openedit sam2 segment --input clip.mp4 --points "640,360:1" --out D:/proj/sam2_cup
openedit sam2 segment --input clip.mp4 --box 400 200 320 480 --feather 1.5 --out D:/proj/sam2_box
```

- **产物说明**：`foreground.mov`（`ProRes 4444 RGBA, yuva444p12le` 直入 FilmCraft 叠轨）、`mask.mp4`、`preview_overlay.png` / `preview_alpha.png`，以及直接喂给 `tracking-apply` 的质心轨迹 `tracking.json`（`method: "sam2_mask_centroid"`）。
- **环境准备**（按需安装，6 GB 显存优先选 `sam2.1_hiera_tiny.pt`）：
  - 独立环境 `%LOCALAPPDATA%\OpenEditTools\venvs\sam2`（或设置 `OPENEDIT_SAM2_PYTHON`），权重放 `%LOCALAPPDATA%\OpenEditTools\models\sam2\`（或 `OPENEDIT_SAM2_MODEL`）。
