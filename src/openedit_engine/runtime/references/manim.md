# Manim 数学、公式与算法动画集成指南（MIT）

OpenEdit Engine 通过可选操作 `openedit manim`（基于开源 [Manim Community](https://github.com/ManimCommunity/manim)，MIT 协议）为硬核数学推导、公式演化、几何证明与算法原理科普提供矢量级精确动画渲染，并与主剪辑 **FilmCraft** 无缝衔接。

## 何时选用 Manim vs 其他后端

| 需求 | 首选方案 | 原因 |
|---|---|---|
| 数学公式推导、坐标系函数变换、矩阵/几何/图论算法动画 | **`openedit manim`** | 原生支持 `Axes`、`NumberPlane`、`VGroup`、`Transform`、`Create`、`Write` 与精确 LaTeX 排版 |
| KPI 柱状图、K 线终端、Bento/聚光灯、UI 连续画布、HTML/GSAP MG | **HyperFrames**（`overlays[].backend: "hyperframes"`） | 无需 Python 场景脚本，浏览器原生排版/CJK/SVG/Shader，14 套内置配方开箱即用 |
| 文字闪切、扫光、速度斜坡、Hero 透明叠层 | **EffectCraft** | 原生 308 特效、图层样式与表达式 |
| 实物 3D 拆解、产品棚拍旋转 | **`openedit colab-3d`** | Hunyuan3D + Blender Cycles 棚拍 HDRI 光追 |

## 环境探测与隔离安装

```powershell
# 查看本机 Manim CLI 与 LaTeX 就绪状态
openedit manim status
```

- 推荐在独立虚拟环境安装，避免污染主引擎依赖：
  ```powershell
  python -m venv "$env:LOCALAPPDATA\OpenEditTools\venvs\manim"
  & "$env:LOCALAPPDATA\OpenEditTools\venvs\manim\Scripts\python.exe" -m pip install manim
  ```
- **Windows LaTeX 可选说明**：
  - 使用 `Text`、`VGroup`、`Axes`、`NumberPlane`、`Dot`、`Line`、`Arrow`、`Graph`、`Transform` 等图形与中文文案时，**完全不需要安装 LaTeX**（中文推荐 `Text("中文", font="Microsoft YaHei")`）。
  - 只有脚本中使用 `Tex` / `MathTex` / `TexTemplate` 渲染 LaTeX 公式时，才需要本机 PATH 上存在 `latex`/`xelatex`/`pdflatex` 与 `dvisvgm`（如 MiKTeX 或 TinyTeX）；否则 `manim render` 会提前拦截并提示。

## 渲染与导入 FilmCraft 流程

1. **只读预览命令（不执行实际渲染）**：
   ```powershell
   openedit manim render --script .\scenes\algo.py --scene MatrixProof --out .\out_dry --dry-run
   ```
2. **输出透明叠层（默认 `--transparent`，推荐）**：
   ```powershell
   openedit manim render --script .\scenes\algo.py --scene MatrixProof --quality h --fps 30 --out .\out_manim
   ```
   - 引擎会在运行前先用 Python `ast` 静态核对 `Scene` 类名存在（不在主进程导入未信任脚本）。
   - 渲染完成后自动通过 FFmpeg 标准化为锁定 **`ProRes 4444 RGBA`（`yuva444p12le`）** 文件 `<Scene>_rgba.mov`，完成 `ffmpeg -v error -xerror` 全流严格解码与中点 `preview_mid.png` 抽帧验收。
   - 生成的 `.mov` 可直接放入 `edit-plan.json` 的 `clips[]`（置于上层叠加轨如 `V2`）叠加到实拍/口播主轨上。
3. **输出不透明成片（`--no-transparent`）**：
   ```powershell
   openedit manim render --script .\scenes\algo.py --scene MatrixProof --no-transparent --bg-color "#0B1120" --out .\out_manim_mp4
   ```
   - 输出 8-bit CFR `yuv420p` H.264 `.mp4`，可直接作为全屏独立 B-roll 镜头剪入主轨 `video`。
