# EffectCraft 0.27.0 视效技法目录（111 项纯开源映射与工程边界）

> **开源合规与独立工程声明（MIT）**：本文档为 OpenEdit Engine（MIT 协议）下的原创工程索引与纯开源实现目录。全部 111 个条目编号与唯一 `ae-...` 标识仅用于与外部开源研究目录 `MXINGXXX/aftereffects-tutorial-skills`（v0.4.0，固定提交 `671b6852ab30c63283d8c2b5a16fe73208725348`，采用 CC BY-NC-SA 4.0）建立只读来源对照；正文完全基于通用计算机图形学原理与 EffectCraft 0.27.0 实机测试结果独立编写，不转载原教程步骤文本、原参数附表正文、原截图路径或 JSX 源码。配方总览见 [纯开源手法映射与配方库](recipes.md)，曲线与表达式规范见 [AE 动效工艺实战指南](ae-motion-craft.md)。

### EffectCraft 0.27.0 实机核验的共性工程规则

以下规则均经本机 EffectCraft 0.27.0 无头 RPC 管线出帧实测确认，编写自定义 `overlays[].layers` 或维护声明式配方时须严格遵守：

1. **坐标空间以已测效果为准**：在本条 RPC 管线上，实测 `ec.generate.gradientramp`（`start`/`end`）、`ec.generate.beam`（`startPoint`/`endPoint`）与 `ec.transition.cardwipe` 等效果点参数均采用画布像素坐标，而非归一化 `[0, 1]` 区间；不同分辨率输出时需按画幅宽高换算。
2. **已测效果枚举为 0-based**：已核对 EffectCraft 0.27.0 源码及实机渲染的多项下拉枚举均为 0 起始，与 AE ExtendScript 的 1 起始存在偏移，移植时不可盲抄数值。已确认差异包括：`ec.time.echo` 的 `echoOperator=5` 为 `Composite In Front`（值 `6` 在 EC 中为 `Blend`）；`ec.distort.ccblobbylize` 的 `property=6` 为 `Lightness`（`5` 为 `Hue`）；`ec.matte.simplechoker` 的 `view=1` 为 `Matte`；`ec.stylize.roughenedges` 的 `edgeType=2` 为 `Cut`；`ec.transition.cardwipe` 的 `rowsAndColumns=0`、`flipAxis=1`（Y 轴）、`flipOrder=8`（Gradient）；`ec.generate.grid` 的 `Stencil Alpha` 混合枚举为 `18`。
3. **关键数值量程与尺寸边界**：实测 `ec.generate.radiowaves` 的 `waveStroke/opacity` 量程为 `0..100`（传入 `1.0` 会几乎不可见）；`ec.stylize.roughenedges` 的 `stretch` 量程为 `[-10..10]`（为 AE 量程的十分之一）；`ec.matte.simplechoker` 的 `chokeMatte` 下限为 `-100.0`；`ec.stylize.ccrepetile` 扩展边界受限于 `4000px`，大倍率条纹平铺优先改用分辨率无关的 `ec.distort.cctiler`。
4. **预合成顺序与辅助源隐藏**：实测 `layer.precompose` 保持输入图层的既有堆叠顺序；充当置换图、渐变驱动或遮罩源的辅助预合成在主合成中应显式关闭可见性（`visible: false`）。
5. **偏移实例的图层局部时间**：向带有时间偏移（`time`/`in` 非零）的 `comp_instance` 调用 `add_keyframe` 时，时间戳按**图层局部时间**解释（实际合成时刻 = 实例偏移量 + 关键帧局部时间）；编写尾段淡出或收敛曲线时需按局部可用时长钳位，防止越界或提前消失。
6. **原生描边与定格冻结原语**：已实测 `layer.style.stroke`（`layerStyles/stroke/color`、`size`、`opacity`）可在预合成与副本上稳定绘制外轮廓描边；`layer.freezeFrame`（声明式字段 `freeze_at`）配合 `in=t_snap` 可对带 Alpha 的动态视频在指定时刻锁死姿态与位置，出生前完全不可见且无时间重映射漂移。
7. **中文字形一致性**：含汉字的显示标题优先指定完整 CJK 粗体（如 `Noto Sans SC` Bold/Heavy），避免对含中文文案套用仅覆盖拉丁字符的显示字体导致汉字回退为细体或异族字形。

### 状态分级、17 项原生组验证分层与 5 份附表指针

- **三类状态口径（共 111 项，严格一一对应）**：
  - `executable`（**12 项**：`#2, #4, #5, #6, #7, #9, #10, #11, #12, #13, #24, #64`）：已封装为 `overlays[].recipe` 声明式配方（含 7 项原生等价 `native_equivalent` 与 5 项商业插件替代 `approximation`），可直接产出 `ProRes 4444 RGBA`。其余 99 项未封装独立配方，不虚绑任何配方 ID。
  - `approximation`（**57 项**）：尚未封装一键配方，但可通过 EffectCraft 原生效果链、表达式、`shader-fx`、HyperFrames 或 Blender 配合构建近似视觉实现。
  - `reference`（**42 项**）：依赖闭源商业插件特有管线（如 Element 3D 多材质/Matte Shadow、Particular 多系统级联/流体涡流、Stardust 体素/路径网格、Mir 高密高度场、RealFlow 流体解算或独立物理扩展），本目录记录通用机制、无法直接映射的阻塞点与纯开源外部工具链分工。
- **17 项原生组验证分层**（编号 `2, 8, 9, 10, 11, 12, 13, 14, 15, 16, 52, 64, 66, 71, 76, 87, 89`）：
  - 7 项已落地可执行原生配方：`#2, #9, #10, #11, #12, #13, #64`；
  - 8 项已完成 EC 0.27.0 核心子链出帧渲染验证：`#14, #16`（仅前段 3D 铰链折叠）`, #52, #66, #71, #76, #87, #89`；
  - 1 项仅完成视觉子链出帧、未接入真实音频 FFT 动态验证：`#15`；
  - 1 项仅完成命令接口核查（确认 `advanced3D` 与 `layer.newModel` 存在）、未用外部烘焙 FBX 资产实测动画 Take 激活：`#8`。
- **5 份带独立参数附表的来源目录**：源仓库固定提交 `671b6852ab30c63283d8c2b5a16fe73208725348` 下，`#3`（`ae-pv-tech-transition`）、`#26`（`ae-anime-op-light-rays`）、`#38`（`ae-umbrella-page-flip`）、`#39`（`ae-glowing-light-lines`）与 `#47`（`ae-fingerprint-transition`）目录内附独立参数对照表，以下对应条目均标注目录指针供外部查证。

---

## 1. 玻璃破碎裂缝自发光 · ae-glass-crack-glow

- 状态：`reference`｜保真度：`reference`｜原依赖：Element 3D、Deep Glow、Trapcode Shine
- 机制：利用前景预破碎玻璃几何体作为深度遮挡体，遮住后方高饱和自发光平面，使光线仅从碎片缝隙中透出，再叠加指数辉光、径向放射光束与暗部压深增强裂隙对比。
- 路线：轻量 2.5D 裂纹可用 `ec.sim.shatter` 做单层碎裂，但缺乏跨组 3D 遮挡裂缝透光；高保真版本需在 Blender 中以 Cell Fracture 切割玻璃模型并放置背面自发光面板渲染透明通道或分层序列，回导 EffectCraft 叠 `ec.stylize.glow`、`ec.blur.ccradialfast` 与 `ec.color.curves`。
- 边界：需要外部玻璃漫反射/反射贴图；EC 0.27.0 无 Element 3D 跨组 Matte Shadow 深度遮挡平面管线。
- 来源：[ae-glass-crack-glow/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-glass-crack-glow/SKILL.md)

## 2. 赛璐璐动漫火焰 · ae-anime-fire

- 状态：`executable`（原生组，已实现配方 `anime_flame`）｜保真度：`native_equivalent`｜验证：EC 0.27.0 声明式配方实测出帧
- 输入与参数：纯程序化零外部素材，输出透明通道 `ProRes 4444`；支持 `core_color`（默认 `#0F7353`）、`mid_color`（`#525252`）、`rim_color`（`#FEC955`）、`flow_speed`（`1.0`）、`stagger_frames`（`4`）、`glow_intensity`（`0.75`）、`scale`（`100`）与 `theme`。
- EC 实测与纠偏：封闭三舌火焰轮廓经 `ec.stylize.roughenedges`（`edgeType=2` Cut 硬边）与向上平移的 `ec.distort.turbulentdisplace` 形成扭动火形，辅以流动高对比分形杂色加 `ec.stylize.threshold` 作 `luma` 轨道遮罩调制火舌边缘；另建隐藏流动分形置换图预合成驱动 4 层错帧/缩比 `comp_instance`（外缘亮黄、错帧影灰、核心暗青、内芯热黄），最后用克制的 `Screen` 模式原生 `ec.stylize.glow` 替代 Deep Glow，避免透明底泛灰。
- 边界：主合成中的置换源须保持隐藏；置换源与火舌轮廓亮度遮罩分离，防止生硬阶梯锯齿喂入置换位移。
- 来源：[ae-anime-fire/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-anime-fire/SKILL.md)

## 3. 漫剪 PV 像素腐蚀消散转场 · ae-pv-tech-transition

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Trapcode Form、Trapcode Particular、Deep Glow｜附参数表
- 机制：构建单一向上推进的毛边湍流扫描带，同步驱动四条并行支路：块状分形与马赛克结合线性擦除作为亮度遮罩腐蚀主体轮廓、边缘检测生成冷色线框、数字网格采样字符矩阵以及基于 Alpha 发射的飘散粒子。
- 路线：扫描带、马赛克腐蚀退场与冷色线框支路可在 EffectCraft 直接用 `ec.stylize.roughenedges`、`ec.distort.turbulentdisplace`、`ec.noise.fractal`、`ec.stylize.mosaic`、`ec.transition.linearwipe`、`ec.stylize.findedges` 与 `ec.stylize.glow` 组合完成；0/1 字符矩阵与飘散粒子需在 HyperFrames Canvas 或 `ec.sim.ccparticleworld` 中做降级近似。
- 边界：强依赖带 Alpha 的前景素材；EC 缺少按预合成像素精确发射的 Form 网格与 Particular 图层发射器。
- 来源：[ae-pv-tech-transition/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-pv-tech-transition/SKILL.md)｜附表目录：[skills/ae-pv-tech-transition](https://github.com/MXINGXXX/aftereffects-tutorial-skills/tree/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-pv-tech-transition)

## 4. 木偶吊线文字牵线动画 · ae-text-string-connect

- 状态：`executable`（商业插件开源近似，已实现配方 `suspended_type_strings`）｜保真度：`approximation`｜验证：EC 0.27.0 声明式配方实测出帧
- 输入与参数：必填 `text`（`1..10` 个可见字符，纯文字零外部素材）；可选 `text_color`（`#F8FAFC`）、`string_color`（`#E2E8F0`）、`string_thickness`（`2.8`）、`drop_px`（`230`）、`swing_deg`（`16`）、`size` 与 `theme`。
- EC 实测与边界：将原 Plexus 3D 群组连线转为 2D 画面空间精确绑定——逐字拆分独立文本层并统一 CJK Bold 字体避免汉字回退，错峰赋予下落过冲与阻尼摆动；每个字上方配置固定悬点圆钉与独立 `ec.generate.beam`（`compositeOnOriginal=false`、`length=100`、`time=50`，像素坐标驱动），并按字形基线旋转角同步解算字顶挂点位置，保证吊线不脱节、不发灰。仅限 2D 平面连线，无真 3D 景深前后穿插（需真 3D 绳线遮挡请交 Blender Hook 曲线）。
- 来源：[ae-text-string-connect/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-text-string-connect/SKILL.md)

## 5. 时间静止定格残影拖尾 · ae-time-freeze-trail

- 状态：`executable`（商业插件开源近似，已实现配方 `freeze_pose_trail`）｜保真度：`approximation`｜验证：EC 0.27.0 声明式配方实测出帧
- 输入与参数：必填带透明 Alpha 通道的动态视频 `foreground`（如 `ProRes 4444 RGBA`，参数校验直接拒绝静图与无 Alpha 源）；可选 `snapshots`（`2..12`，默认 `6`）、`start_time`、`end_time`、`trail_opacity`（`84`）、`fade_out`（`true`）、`tint_color`（默认 `None` 保持原色）、`live_hero`（`true`）与 `theme`。
- EC 实测与边界：以 EC 原生 `layer.freezeFrame`（`freeze_at`）替代 Particular 零速纹理多边形时间冻结：按采样时间表复制多份前景，逐层锁定出生瞬间姿态与空间位置并设 `in=t_snap`，出生前完全不可见，顶层保留活体动态主体（与延时平移的常规重影有本质区别）。静态平面定格不耐 90° 侧视环绕，真 3D 环绕需在 Blender 烘焙网格实例化。
- 来源：[ae-time-freeze-trail/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-time-freeze-trail/SKILL.md)

## 6. 抽象概念 3D 线条流体雕塑 · ae-concept-line-motion

- 状态：`executable`（商业插件开源近似，已实现配方 `twisted_ring_sculpture`）｜保真度：`approximation`｜验证：EC 0.27.0 声明式配方实测出帧
- 输入与参数：纯程序化零外部素材，输出透明通道；支持 `outer_color`（`#F8FAFC`）、`inner_color`（主题强调色或 `#38BDF8`）、`rings`（`10..32`，默认 `20`）、`twist_deg`（`30..260`，默认 `135`）、`stroke_px`（`3.0`）、`camera_orbit_deg`（`22`）与 `theme`。
- EC 实测与边界：针对 Element 3D 圆环阵列动画插值，本配方在同一 3D 预合成内构建内外双组 `three_d` 描边椭圆阵列，沿 Z 深度与三轴旋转按严格线性顺序铺开（防两端扎堆，将所有环放在同一 3D 预合成内保持空间排布并在预合成外统一叠加柔和 `Screen` 发光，避免单层 2D 效果打断 3D 层次），由 35mm 双节点相机环绕拍摄。受限于薄描边 3D 椭圆片层，未经专项 Z-buffer 实体遮挡验证，也不具备实体管状曲面的漫反射受光，需实体 3D 管材请转 Blender Geometry Nodes。
- 来源：[ae-concept-line-motion/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-concept-line-motion/SKILL.md)

## 7. 像素方块文字斜向羽化汇聚 · ae-mc-text-converge

- 状态：`executable`（商业插件开源近似，已实现配方 `pixel_type_converge`）｜保真度：`approximation`｜验证：EC 0.27.0 声明式配方实测出帧
- 输入与参数：必填 `text`（`<=24` 字符，零外部素材）；可选 `text_color`（`#F8FAFC`）、`glow_color`（主题强调色或 `#38BDF8`）、`cols`（`18..88`，默认 `56`）、`rows`（`10..48`，默认 `28`）、`scatter_strength`（`1.8`）、`wipe_angle`（`-48`）、`size` 与 `theme`。
- EC 实测与边界：针对 Trapcode Form 亮度贴图驱动分散的原理，采用独立隐藏驱动预合成（块状彩色分形噪波 + 顶层纯黑 `ec.transition.linearwipe` 按 `-48°` 羽化扫过归零）驱动 `ec.sim.carddance` 原生分块，在分散态呈 3D 像素方块散落、随羽化锋面斜向归零后拼回清晰锐利的原生汉字（无永久粗马赛克失真），顶层叠双级 `Screen` 原生发光。不含 Form 内置分形涡流场。
- 来源：[ae-mc-text-converge/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-mc-text-converge/SKILL.md)

## 8. 3D 模型烘焙动画导入与激活 · ae-2027-import-model-anim

- 状态：`reference`（原生组）｜保真度：`reference`｜验证：仅命令接口级核查（`command_check_only`，未用外部烘焙 FBX 实测动画 Take 播放）
- 输入：外部 3D 软件预先勾选烘焙动画导出的 `.fbx` 或 `.glb` 模型资产。
- **通用机制与 EC 现状**：外部 DCC 导出骨骼或破碎网格动画需烘焙关键帧，进入高级 3D 合成环境后通常处于静止默认态，须核对轴向单位并在模型层动画选项中显式选中烘焙轨道（Take）。已核实 EffectCraft 0.27.0 命令清单支持 `comp.renderer=advanced3D` 与 `layer.newModel`，但本机尚未引入带烘焙 Take 的外部 FBX 资产进行实际播放验证。
- 建议：复杂烘焙 3D 动画在导入前先经 Blender 检视并转为规范 `.glb`，或直接在 Blender 中渲染带 Alpha 的 `ProRes 4444` 序列交由主轴合成。
- 来源：[ae-2027-import-model-anim/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-2027-import-model-anim/SKILL.md)

## 9. 卡通渐进式多条色带转场 · ae-cartoon-transition

- 状态：`executable`（原生组，已实现配方 `cartoon_bar_wipe`）｜保真度：`native_equivalent`｜验证：EC 0.27.0 声明式配方实测出帧
- 输入与参数：纯程序化透明转场叠层，无需底片；支持 `colors`（1..4 色数组，默认 `["#FFFFFF", "#FF7373", "#6D90EE"]`）、`rows`（`3..24`，默认 `7`）、`stagger_frames`（`1..10`，默认 `3`）、`stretch_x`（`100..280`，默认 `106`）、`peak_hold` 与 `theme`。
- EC 实测与纠偏：利用隐藏的垂直 `ec.generate.gradientramp` 驱动单列多行 `ec.transition.cardwipe`（`rowsAndColumns=0`、`columns=1`、`flipAxis=0`、`flipOrder=8`、`backSelf=false`、`completion` 按 `72→0→0→72` 走含峰值保持段），避免双列 3D 透视切角与对向冲突；再经 `ec.generate.fill` 去除 3D 明暗灰阶，最终用多份错帧 `comp_instance` 按 `stretch_x=106` 贴边并分色，确保首尾全透明且切点完全遮挡无漏缝。
- 来源：[ae-cartoon-transition/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-cartoon-transition/SKILL.md)

## 10. 长虹玻璃切片折射与动态抖动墙 · ae-glass-slice-effect

- 状态：`executable`（原生组，已实现配方 `ribbed_glass_refraction`）｜保真度：`native_equivalent`｜验证：EC 0.27.0 声明式配方实测出帧
- 输入与参数：必填本地图片或视频 `clip`；可选 `flutes`（`6..64`，默认 `16`）、`softness`（`1..40`，默认 `24`）、`cut_away`（`0..25`，默认 `0.2`）、`jitter_amount`（`0..8`，默认 `0.85`）、`jitter_speed`（`1.6`）、`sheen_opacity`（`18`）、`refraction_enabled`（`true`）与 `theme`。
- EC 实测与纠偏：先建暗底板再建水平线性 `ec.generate.gradientramp` 与分辨率无关的 `ec.distort.cctiler`（`scale=100/flutes`，规避 `ccrepetile` 的 4000px 上限），叠 `ec.transition.cardwipe`（`completion=0`、1 行 × `flutes` 列、仅启 X 位置抖动，注意速度键为 `positionJitter/jitterSpeed` 无 `x` 前缀）；该隐藏预合成作为折射源喂入 `ec.distort.ccblobbylize`（`property=6` Lightness），并在主体下方保留同构图原底确保不透明素材零边缘穿洞，可选 Overlay 叠微弱折痕高光；GPU 对照亦可调用 `shader-fx` 的 `glass_refraction`。
- 来源：[ae-glass-slice-effect/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-glass-slice-effect/SKILL.md)

## 11. 黑白闪冲击帧与横向拉丝笔触 · ae-bw-impact-flash

- 状态：`executable`（原生组，已实现配方 `ink_impact_flash`）｜保真度：`native_equivalent`｜验证：EC 0.27.0 声明式配方实测出帧
- 输入与参数：必填本地图片或视频 `clip`；可选 `blend_original`（`0..85`，默认 `38`）、`threshold`（`20..235`，默认 `127`）、`extract_white`（`8..220`，默认 `72`）、`streak_px`（`0..260`，默认 `76`）、`impact_time`、`streak_band`（`center|upper|lower|full`，默认 `center`）、`invert_peak`（`false`）、`stripe_width`（`920`）、`stripe_height`（`7`）与 `theme`。
- EC 实测与边界：双层分离构架——底层以 `ec.color.tint` + `ec.stylize.ccthreshold`（整数阈值 + 原图混合比例）保住灰阶层次；上层经 `ec.stylize.threshold` + `ec.key.extract` 抽取墨块并加羽化局部带蒙版，引用隐藏的横向极细拉伸 `ec.noise.fractal` 预合成驱动 `ec.distort.displacementmap`（`maxVertical=0`、`expandOutput=true`）产生纯横向笔触撕裂，可选短促峰值反相闪白（按 `max(2/fps, 0.06s)` 并在片尾截断，24–30fps 下约 2 帧）。复杂暗背景主体如需严格沿人体轮廓拉丝，应先做前景抠像。
- 来源：[ae-bw-impact-flash/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-bw-impact-flash/SKILL.md)

## 12. 卡通立绘白边抽帧跳动背板 · ae-cartoon-card-character

- 状态：`executable`（原生组，已实现配方 `cutout_jitter_outline`）｜保真度：`native_equivalent`｜验证：EC 0.27.0 声明式配方实测出帧
- 输入与参数：必填带透明 Alpha 通道的主体立绘或视频 `foreground`；可选 `outline_color`（`#FFFFFF`）、`outline_px`（`4..95`，默认 `28`，受 EC `-100` 下限钳位）、`jitter_fps`（`1..15`，默认 `5`）、`roughen_border`（`40`）、`roughen_scale`（`115`）、`edge_sharpness`（`10`）、`shadow_offset`（`0`）与 `theme`。
- EC 实测与纠偏：底层复制透明主体施加负值 `ec.matte.simplechoker`（`view=1` Matte）扩张剪影，以 `ec.key.extract` 去黑留白后立即 `precompose` 隔离边界防裁边，再施 `ec.generate.fill` 与 `ec.stylize.roughenedges`（`edgeType=2` Cut），在 `evolutionOptions/randomSeed` 写入 `Math.floor(time * jitter_fps)` 离散跳变表达式实现同拍静止、跨拍抽帧抖动；顶层覆盖无损原立绘。不透明素材无法分离干净外框。
- 来源：[ae-cartoon-card-character/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-cartoon-card-character/SKILL.md)

## 13. 3D 广角描边文字透视拖尾 · ae-text-trail

- 状态：`executable`（原生组，已实现配方 `perspective_text_echo`）｜保真度：`native_equivalent`｜验证：EC 0.27.0 声明式配方实测出帧
- 输入与参数：必填 `text`（`<=32` 字符，零外部素材）；可选 `fill_color`（`#FFFFFF`）、`stroke_color`（主题强调色或 `#3B82F6`）、`stroke_width`（`6.5`）、`size`、`echoes`（`2..12`，默认 `6`）、`echo_step_sec`、`decay`（`0.84`）、`focal_preset`（默认 `24mm`）、`vanishing_offset_x`（`0.14`）、`start_z`（`980`）、`end_z`（`-140`）、`font_role`（默认 `sans` 配 `Heavy`，含汉字避免拉丁字体回退）与 `theme`。
- EC 实测与纠偏：24mm 双节点广角相机放大空间纵深，3D 描边文字沿对角偏轴 Z 路径线性推进，将文字与相机共同 `precompose` 后在父合成挂载 `ec.time.echo`（负残影步长、`echoOperator=5` 为 `Composite In Front`，切忌套用 AE 编号 `6` 误触发 Blend 叠糊）。推进段须保持线性速度以获得均匀阶梯残影，首帧因无历史采样应在推进中后段验收。
- 来源：[ae-text-trail/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-text-trail/SKILL.md)

## 14. 螺旋胶卷圆柱盘旋与局部玻璃碎裂 · ae-spiral-film-shatter

- 状态：`approximation`（原生组）｜保真度：`native_equivalent`｜验证：EC 0.27.0 核心子链出帧验证通过
- 输入：纯程序化或配可选装饰纹理图。
- 机制与实测：将带双排齿孔的宽长条胶卷在中间合成倾斜旋转一定角度，经 `ec.perspective.cccylinder`（`render=0`）卷曲为楼梯状螺旋，再在外层用互补蒙版拆出局部区域施加 `ec.sim.shatter`（`view=0` Rendered、`pattern=1` Glass、`extrusionDepth=0`、高粘度 `viscosity=1.0`）制造裂开而不飞散的边缘撕裂造型。
- 纠偏与边界：EC 中 `ec.sim.shatter` 默认 `view=1`（线框）须显式改为 `0`（Rendered），且力场中心 `force1Position` 需按当前画布像素坐标设置；齿孔中继器与互补蒙版需组合多层预合成搭建。
- 来源：[ae-spiral-film-shatter/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-spiral-film-shatter/SKILL.md)

## 15. 风格化环形透视音频频谱 · ae-stylized-audio-spectrum

- 状态：`reference`（原生组）｜保真度：`native_equivalent`｜验证：仅验证 EC 视觉子链出帧（`Polar + Optics + Grid`），**未接入真实音频做 FFT 响应实测**
- 输入：强依赖节奏明显的外部音频文件。
- 机制与实测：音频频谱经单色化、极坐标（`ec.distort.polar`，`Rect to Polar=0`）卷圆并用反转光学补偿（`ec.distort.opticscompensation`）拉出透视放射感，叠加圆环蒙版与网格（`ec.generate.grid` 设 `Stencil Alpha=18`）切出科技刻度；外圈渐细弧线可用原生形状层描边锥度与修剪路径替代 3D Stroke。
- 纠偏与未验边界：`ec.generate.stroke` 不含锥度参数，外弧须改用形状层路径；视觉几何子链已通过 EC 渲染核验，但 `ec.generate.audiospectrum` 接入真实音轨后的实时 FFT 动态波形表现尚未实机验证。
- 来源：[ae-stylized-audio-spectrum/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-stylized-audio-spectrum/SKILL.md)

## 16. 六面 3D 礼盒铰链折叠切换 · ae-gift-box-fold

- 状态：`reference`（原生组）｜保真度：`approximation`｜验证：仅验证 EC 前段 3D 父子铰链折叠子链出帧，**未用外部礼盒模型验后段切换**
- 输入：后段真实礼盒依赖外部 `.obj`/`.glb` 3D 模型资产。
- 机制与实测：将 6 块等尺寸 3D 平面锚点对齐到折叠边并建立两级父子铰链折成立方体，父级绑定至盒体几何中心空对象后高速旋转并配合运动模糊，在极短叠化帧内切入实体 3D 礼盒。前段原生 3D 铰链折叠已在 EC 实机出帧确认。
- 纠偏与边界：总控空对象须位于立方体几何中心避免旋转甩飞；实体模型本体不可重复绑定总控父级以防双重变换；后段实体礼盒建议交由 Blender 预渲染或接入 `advanced3D` 并配合 `ec.time.pixelmotionblur` 衔接。
- 来源：[ae-gift-box-fold/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-gift-box-fold/SKILL.md)

## 17. 多系统级联无限烟花 · ae-infinite-fireworks

- 状态：`reference`｜保真度：`reference`｜原依赖：Trapcode Particular 多系统级联、Deep Glow（可选）
- 机制：在单一粒子物理空间内串联 4 套母子系统：主升空粒子携带随机色与存活尾焰，寿终触发子系统球壳炸裂并按粒子继承母色，爆炸粒子继续发射次级星芒尾迹。
- 路线：`ec.sim.ccparticleworld` 仅支持单级发射，无法完成寿终触发与逐粒子继承染色；高完成度烟花需在 Blender 粒子/几何节点或 HyperFrames Canvas/WebGL 中编程模拟后输出透明序列合入。
- 边界：缺少多系统父子事件触发（Emit at Life End）与继承颜色链。
- 来源：[ae-infinite-fireworks/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-infinite-fireworks/SKILL.md)

## 18. 五色彩带立体扭转飘带 · ae-anime-color-ribbons

- 状态：`reference`｜保真度：`reference`｜原依赖：Trapcode Particular
- 机制：以 3D 空间路径驱动零速长寿纹理切片连续排列成带，取消粒子自动朝向摄像机并对切片施加绕轴自转，产生收腰翻转的立体丝带效果。
- 路线：在 EC 内仅可用 `ec.time.echo` 模拟平面多色拖尾；真 3D 扭转彩带应在 Blender 中用曲线扫掠或阵列修改器生成并渲染带 Alpha 序列。
- 边界：EC 缺少沿空间灯光路径发射且关闭面朝相机独立扭转的切片粒子管线。
- 来源：[ae-anime-color-ribbons/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-anime-color-ribbons/SKILL.md)

## 19. 卡通弹性网格背景 · ae-cartoon-bouncy-bg

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Trapcode Particular（可纯原生替代）
- 机制：先在留足缩放安全边的单元预合成内制作带过冲回弹的贴纸动画，再按规则二维网格实例化并错峰触发播放，形成波浪状 Q 弹背景。
- 路线：完全可在 EffectCraft 原生实现——给单个带 Alpha 贴纸预合成编写阻尼回弹表达式，复制多层排成中小规模网格（建议 `<= 10×10`），用 `layer.timing` 错开入点或配合 `timeRemap` / `valueAtTime` 控制波前相位。
- 边界：需要一张带透明通道的卡通贴纸图；超大密度网格在多层预合成下渲染开销显著上升，更适合转 HyperFrames Canvas。
- 来源：[ae-cartoon-bouncy-bg/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-cartoon-bouncy-bg/SKILL.md)

## 20. 多字体 3D 垂直字符空间 · ae-character-space

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Trapcode Particular、Deep Glow（可选，可纯原生替代）
- 机制：将单帧切换不同字母的预合成作为粒子贴图，在广角透视下施加负重力与空气阻力形成向上飘升的立体字符柱，并以多套字体实例叠加拉出层次。
- 路线：中低密度（约 `<= 40` 列）可在 EC 直接用 3D 文字层、广角相机、`text_animators` 字符偏移与循环上升表达式搭配 `ec.transition.linearwipe` 渐隐近似；超高密度字符雨建议交给 HyperFrames Canvas/WebGL。
- 边界：依赖本地多款风格字体；EC 缺少自带渐隐拖尾的粒子辅助系统，过多 3D 文字层会影响无头渲染速度。
- 来源：[ae-character-space/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-character-space/SKILL.md)

## 21. 爱心粒子爆炸延迟湍流飘散 · ae-heart-particle-burst

- 状态：`reference`｜保真度：`reference`｜原依赖：Trapcode Particular、Deep Glow 2
- 机制：由圆盘发射器一次性高速向外爆开并靠空气阻力在空旷处刹停成环，将湍流场的淡入时间延后，使心形粒子先保留几何环阵再逐步被扰动吹散，同时以渐变色带随机染色。
- 路线：在 EC 中可用 `ec.sim.ccparticleworld`（爆炸发射 + 阻力 + 自定义心形纹理贴图 + Add 叠加）配合双层 `ec.stylize.glow` 与后段关键帧渐强的 `ec.distort.turbulentdisplace` 近似，但缺乏逐粒子独立延时风场。
- 边界：EC 粒子系统不支持圆盘发射形状、湍流延迟淡入曲线及多色标随机填充映射。
- 来源：[ae-heart-particle-burst/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-heart-particle-burst/SKILL.md)

## 22. 双组粒子蒙太奇拆分瀑布 · ae-particle-waterfall

- 状态：`reference`｜保真度：`reference`｜原依赖：Trapcode Particular（双实例）
- 机制：绕开真实 3D 流体碰撞，将盘面流淌与边缘下坠拆分为两路独立发射：一路平面辐射并用 3D 圆盘 Alpha 遮罩截边，另一路沿极细环形遮罩边向下发射高重力长丝拖尾水帘。
- 路线：EC 可原生搭建渐变背景与 3D 圆盘遮罩，边缘水帘可用圆环遮罩叠加纵向拉伸 `ec.noise.fractal` 与 `ec.distort.displacementmap` 做 2D 平面水流近似；立体丝状瀑布需交 Blender 或 WebGL。
- 边界：缺少读取 3D 相减蒙版窄环的图层发射器与超长寿命垂落辅助尾丝。
- 来源：[ae-particle-waterfall/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-particle-waterfall/SKILL.md)

## 23. 冰蓝丝光上下穿梭背景 · ae-silky-light-ribbon

- 状态：`reference`｜保真度：`reference`｜原依赖：Trapcode 3D Stroke、Particular、Starglow、Deep Glow 2
- 机制：在窄条预合成内以锥形描边配合非等比拉伸分形杂色切出柔滑丝光单元，再用两组反向发射的精灵粒子满屏穿梭，顶层叠星芒与染色辉光。
- 路线：丝光母体可用 EC 形状锥度与 `ec.noise.fractal` 构建，并复制十余层错峰上下平移配 `ec.blur.directional`、双层 `ec.stylize.glow` 与 `ec.color.tint` 做静态密度近似；高密丝光背景更适合用 `shader-fx` 或 HyperFrames 实现。
- 边界：缺少 3D Stroke 动态锥度偏移、精灵随出生播放及 Starglow 十字星芒滤波。
- 来源：[ae-silky-light-ribbon/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-silky-light-ribbon/SKILL.md)

## 24. 锥形流光速度线与冲击波隧道 · ae-glowing-speed-lines

- 状态：`executable`（商业插件开源近似，已实现配方 `radial_speed_tunnel`）｜保真度：`approximation`｜验证：EC 0.27.0 声明式配方实测出帧
- 输入与参数：纯程序化透明通道叠层，零外部素材；支持 `line_color`（`#8BCCFF`）、`accent_color`（`#FCE98C`）、`ring_color`（`#3EF190`）、`rays`（`12..36`，默认 `24`）、`shockwaves`（`2..6`，默认 `4`）、`speed`（`0.4..2.5`，默认 `1.0`）、`center_clear_ratio`（`0.12..0.38`，默认 `0.22`）与 `theme`。
- EC 实测与边界：针对双套 Particular 圆环发射与反向冲击波环，本配方采用确定性圆周错相排布的锥形激光速度线按多周期循环持续发射，从中心透明净空区外缘冲向画外，并叠加等距扩张的模糊发光冲击波环（`Add` 混合，保留透明中心不遮挡主体）。适用于正视角高速穿梭包装，不适合大角度偏心 3D 环绕机位。
- 来源：[ae-glowing-speed-lines/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-glowing-speed-lines/SKILL.md)

## 25. 黑球星盘黑洞与吸积环 · ae-black-sphere-effect

- 状态：`reference`｜保真度：`reference`｜原依赖：Trapcode Particular（球形流体涡流）
- 机制：通过粒子流体涡流管牵引条纹贴图绕中心旋转并顺运动方向弯曲成吸积盘，再翻立为正视图叠加原生 `CC Flo Motion` 吸入收缩与反 Alpha 中心挖空，与正交 3D 星盘叠合。
- 路线：3D 星盘（`ec.blur.gaussian`）、中心黑洞与 `ec.distort.ccflomotion` 吸入挖空可在 EC 搭建；核心流体涡流吸积盘需转 Blender 曲线涡流渲染或 `shader-fx` 极坐标漩涡着色器。
- 边界：EC 缺少实时三维涡流管物理场与切向自动弯折的纹理多边形粒子。
- 来源：[ae-black-sphere-effect/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-black-sphere-effect/SKILL.md)

## 26. 动漫 OP 光线三镜头 · ae-anime-op-light-rays

- 状态：`reference`｜保真度：`reference`｜原依赖：Trapcode Particular、Trapcode Form｜附参数表
- 机制：由三组独立粒子光线镜头组成——定向高速流光配辅助刀刃尾迹冲屏、高密度球壳经纬网格叠加分形场位移与双色发光的星云球，以及三层错相位/错速率的方块光柱群。
- 路线：EC 可原生承接广角机位、时间倒放、双色 `ec.stylize.glow` 与反 Alpha 圆遮罩；冲屏速度线可改用径向透明速度线叠层方案或 `ec.sim.ccparticleworld` + `ec.blur.ccradialfast` 近似，高密度球壳星云则宜交由 Blender 或 HyperFrames WebGL 构建。
- 边界：缺少 Particular 辅助刀刃生命曲线与 Form 球壳高密网格实时分形位移。
- 来源：[ae-anime-op-light-rays/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-anime-op-light-rays/SKILL.md)｜附表目录：[skills/ae-anime-op-light-rays](https://github.com/MXINGXXX/aftereffects-tutorial-skills/tree/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-anime-op-light-rays)

## 27. 动漫文字阵列水波扩散动效 · ae-anime-text-motion

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Trapcode Form（其余全原生）
- 机制：将虚线方格排布为规则网格并在尾段向外散开，前段用扩张正圆描边叠加湍流置换作为 Alpha 轨道遮罩切出分形杂色水波丝线，并以双圆环错帧遮罩驱动文字阵列闪现。
- 路线：绝大部分可直接在 EC 完成——形状虚线与双层中继器构建网格，尾段改用索引表达式驱动散开，水波丝线与字符遮罩直通 `ec.distort.turbulentdisplace`、`ec.noise.fractal` 与 `layer.setTrackMatte(alpha)`。
- 边界：EC 缺少 Form 单参数全局分散，需以多格位姿表达式替代。
- 来源：[ae-anime-text-motion/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-anime-text-motion/SKILL.md)

## 28. 摇曳花海 3D 阵列 · ae-flower-sea-anim

- 状态：`reference`｜保真度：`reference`｜原依赖：Trapcode Form
- 机制：对单株花朵抠像提亮并将锚点置于底部制作无缝循环摇曳，随后铺平于三维网格平面上大批量实例化，施以随机位移与空间点光照明形成广角花海。
- 路线：前景抠像（`ec.keying.keylight`）、调色、闭合摇曳与广角相机均可在 EC 完成；中小数量（数十朵以内）可用 3D 副本加正弦摇曳表达式近似，数百朵以上的高密花海与真实受光应交 Blender Geometry Nodes Scatter 渲染。
- 边界：需外部纯底花朵素材；EC 不适合数百级 3D 透明纹理片实例化的实时光照与性能负载。
- 来源：[ae-flower-sea-anim/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-flower-sea-anim/SKILL.md)

## 29. 卡通方块像素眼泪贴图驱动 · ae-cartoon-tears

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Trapcode Form（可纯原生替代）
- 机制：先用阈值与抠像提纯把渐变水滴分离为扁平卡通色块，再让规则像素点阵按坐标采样该预合成的颜色与透明度，从而改色时像素化结果实时联动。
- 路线：2D 像素点阵几乎可等价落地于 EC——源贴图预合成用 `ec.stylize.ccthreshold`、`ec.key.extract` 与 `ec.generate.fill` 分色，主合成挂锐利模式 `ec.stylize.mosaic` 叠加 `ec.generate.grid` 缝隙（圆点风可用 `ec.sim.ccballaction`）。
- 边界：需一张明暗渐变水滴原图；纯 2D 原生方案不含三维网格透视旋转与分形位移。
- 来源：[ae-cartoon-tears/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-cartoon-tears/SKILL.md)

## 30. 方块风卡通立体地图 · ae-mc-cartoon-map

- 状态：`reference`｜保真度：`reference`｜原依赖：Trapcode Mir 3
- 机制：对同构的彩色地图与黑白高程图同步执行锐利马赛克与色阶色调分离，压缩为离散高度台阶，再以极高顶点密度的 3D 平面按灰度做 Z 轴位移并开启平面着色与环境光遮蔽形成体素阶梯地形。
- 路线：EC 仅承担贴图阶梯化预处理（`ec.color.tint`、`ec.stylize.mosaic`、`ec.stylize.posterize`）；真实体素高程 3D 地形应在 Blender 中用高度贴图置换或 Geometry Nodes 立方体采样生成并渲染。
- 边界：需配套彩图与高程图；EC 缺少百万级顶点高度场网格与环境光遮蔽。
- 来源：[ae-mc-cartoon-map/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-mc-cartoon-map/SKILL.md)

## 31. 马赛克叠化抽象生长转场 · ae-abstract-growth-transition

- 状态：`reference`｜保真度：`reference`｜原依赖：Trapcode Mir 3
- 机制：将马赛克画面与清晰原图做交叉叠化，同时充当高密三维网格的纹理贴图与多轴振幅驱动图，随振幅关键帧拉出立体像素柱阵生长过渡。
- 路线：叠化源与单色调色可在 EC 原生完成；平面拉伸感可用 `ec.distort.displacementmap` 轻量近似，立体像素柱阵生长须转交 Blender Geometry Nodes。
- 边界：需高对比底图；EC 缺少数十万顶点三维网格的双通道实时拉伸生长。
- 来源：[ae-abstract-growth-transition/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-abstract-growth-transition/SKILL.md)

## 32. 强透视双眼圆环隧道 · ae-cartoon-lines

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Trapcode EchoSpace（可纯原生替代）
- 机制：将单个 3D 圆环配合广角相机沿 Z 轴等差复制并施加递减缩放与偏心摆动，形成向深处延展的透视圆环隧道，再在总合成左右镜像拼接为双眼对称构图。
- 路线：可完全采用 EC 原生方案——创建圆环形状层、24mm 广角相机与控制空对象（`ec.control.slider`），复制约 10 份 3D 图层用 `index` 表达式自动展开 Z 间距、缩放递减与摆动相位，总合成加负 X 缩放副本完成对称镜像。
- 边界：零外部素材与无核心阻塞，仅不具备插件一键清理副本的交互按钮。
- 来源：[ae-cartoon-lines/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-cartoon-lines/SKILL.md)

## 33. 3D 逐张发牌散牌动画 · ae-card-dealing-anim

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D（可纯原生替代）
- 机制：把多张卡牌纹理编为起始牌堆与目标矩阵两组三维位姿，按序插值使卡牌依次从牌堆飞出、旋转并整齐落入二维网格阵。
- 路线：可在 EC 直接用 3D 图层配合 35mm 相机与主控滑块，通过错峰 `ease()` 表达式将每张卡牌从叠放位置平滑插值并翻转到目标行列坐标。
- 边界：需准备多张卡牌图片；原生 3D 图层为薄片无物理厚度，若需双面不同图案或实体厚边需双层微错 Z 绑定或交 Blender。
- 来源：[ae-card-dealing-anim/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-card-dealing-anim/SKILL.md)

## 34. 视觉错觉文字空间投射 · ae-text-space

- 状态：`reference`｜保真度：`reference`｜原依赖：Element 3D
- 机制：由多个错落方块拼出三维阶梯结构，沿正交视角将一张平面排版海报整体投影烘焙到所有方块表面；在长焦正视视角下呈现完整平面海报，相机偏转后立即显露出立体错位纵深。
- 路线：须先在 Blender 中搭建阶梯几何体并使用 `Project from View` / `UV Project` 烘焙正交投影 UV，导出 `.glb` 后交由 EC `advanced3D`（`layer.newModel`）或直接在 Blender 内完成转角运镜。
- 边界：需一张平面海报图；EC 缺少对任意三维模型实时执行相机正交 UV 投影的功能。
- 来源：[ae-text-space/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-text-space/SKILL.md)

## 35. 风格化黑白 3D 书本轮廓炸开 · ae-stylized-scene-v1

- 状态：`reference`｜保真度：`reference`｜原依赖：Element 3D、Trapcode 3D Stroke（可选）
- 机制：提取高对比人物剪影作为空间分布源，将自动追踪挤出的纯黑白平面着色 3D 书本按人物轮廓聚合排布，再随分散参数炸开并推镜穿行。
- 路线：剪影抠取（`ec.key.extract` + `ec.generate.fill`）与路径追踪可在 EC 执行；按剪影聚集并向三维空间炸开的书本群需在 Blender Geometry Nodes 中渲染带 Alpha 序列回导合成。
- 边界：需人物剪影素材；EC 缺少按图层 Alpha 轮廓分布 3D 挤出模型的复制与分散管线。
- 来源：[ae-stylized-scene-v1/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-stylized-scene-v1/SKILL.md)

## 36. 黑白高光硬切白描边 3D 心形 · ae-stylized-scene-v2

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D（后段风格化全原生）
- 机制：高反光深色 3D 心形阵列在空间升空，同层依次叠加阈值硬切提取纯白高光块、毛边制造手绘破口，再以图层样式外描边勾出统一白边，形成二值漫画质感。
- 路线：后段二值漫画描边子链完全直通 EC（`ec.stylize.threshold` → `ec.stylize.roughenedges` → `layer.style.stroke` 白外描边）；前端 3D 心形阵列少量可用 EC `advanced3D` 导入模型，大数量阵列由 Blender 渲染明暗序列喂入 EC 后处理。
- 边界：EC 无单层 3×3×3 高反光模型批量复制器，但后段风格化滤镜链无阻碍。
- 来源：[ae-stylized-scene-v2/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-stylized-scene-v2/SKILL.md)

## 37. 雕花圆镜多图 3D 阵列 · ae-anime-mirror-character

- 状态：`reference`｜保真度：`reference`｜原依赖：Element 3D
- 机制：将镂空圆形花纹抠图追踪后挤出金属雕花镜框并装配底座，为多套独立材质槽分别绑定不同角色图并前置玻璃反光片，最后做三维网格阵列散开与环境光遮蔽。
- 路线：花纹抠图与 `layer.autoTrace` 可在 EC 完成；完整金属雕花与玻璃反光 3D 阵列交由 Blender 渲染；轻量平面版可用 2.5D 圆形蒙版角色图叠斜向渐变 `Add` 反光条近似。
- 边界：需花纹图与角色原图；EC 缺少多材质槽雕花挤出、玻璃折射叠加与阵列 SSAO。
- 来源：[ae-anime-mirror-character/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-anime-mirror-character/SKILL.md)

## 38. 意境雨伞翻书 · ae-umbrella-page-flip

- 状态：`reference`｜保真度：`reference`｜原依赖：Element 3D、Trapcode Particular｜附参数表
- 机制：将程序化百叶窗半透明书页置于三维平面的边缘轴心，借双群组按序插值与弯曲变形把书页沿弧线展开成发光伞面，以半截圆环拼接伞柄并叠加闪烁星点粒子。
- 路线：EC 仅适合生成百叶窗贴图（`ec.transition.venetian`）、星点精灵与常规相机；半透明多层弯曲书页伞面需在 Blender 中程序化建模弯曲并渲染 Alpha 序列，星点可用 `ec.sim.ccparticleworld` 补充。
- 边界：EC 缺少强制半透明排序、双群组按序弯曲插值及圆环按贴图 Alpha 切半的 3D 几何能力。
- 来源：[ae-umbrella-page-flip/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-umbrella-page-flip/SKILL.md)｜附表目录：[skills/ae-umbrella-page-flip](https://github.com/MXINGXXX/aftereffects-tutorial-skills/tree/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-umbrella-page-flip)

## 39. 金色流光线条与翻飞书页 · ae-glowing-light-lines

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Trapcode Particular、Element 3D、Deep Glow（可选）｜附参数表
- 机制：以单一三维空间曲线路径同步驱动三层视觉元素：顺轨铺开的金光丝带、伴随星尘以及沿同一路径飞舞的弯曲翻页书页预渲染精灵。
- 路线：金色流光可用 EC `shape.newPath` 配描边锥度、修剪路径与双层 `ec.stylize.glow` 替代，飞舞书页可用 `ec.distort.ccbendit` / `ec.distort.ccpageturn` 预渲染后喂给 `ec.sim.ccparticleworld` 做轻量近似；高保真 3D 沿曲线翻飞书页流交由 Blender 曲线阵列与粒子渲染。
- 边界：需书页纹理素材；EC 缺少灯光轨迹样条发射与高细分实时网格弯曲噪波变形器。
- 来源：[ae-glowing-light-lines/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-glowing-light-lines/SKILL.md)｜附表目录：[skills/ae-glowing-light-lines](https://github.com/MXINGXXX/aftereffects-tutorial-skills/tree/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-glowing-light-lines)

## 40. 动漫花瓣雨 · ae-anime-petal-rain

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D、Trapcode Particular、Deep Glow 2
- 机制：先将带双面受光的单瓣 3D 花瓣模型预渲染为无缝旋转的透明循环序列，再以盒状空间发射器配合浮力与漩涡流体场随机相位播放飘落，末段加柔光与红蓝色差。
- 路线：EC 可用 `advanced3D`（`layer.newModel`）预渲染单瓣花瓣旋转透明序列，再由 `ec.sim.ccparticleworld` 配自定义贴图、`ec.stylize.glow` 与 `ec.vr.chromaticaberrations` 做近似飘落；自然流体漩涡飘散建议交 Blender 粒子湍流场。
- 边界：需单瓣花瓣 3D 模型或序列图；EC 粒子缺少随机循环精灵相位与流体浮力涡旋。
- 来源：[ae-anime-petal-rain/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-anime-petal-rain/SKILL.md)

## 41. 3D 模型与粒子真实前后穿插 · ae-e3d-particle-interaction

- 状态：`reference`｜保真度：`reference`｜原依赖：Element 3D、Trapcode Particular
- 机制：在共享摄像机下让三维主体额外输出标定好近远裁剪面的灰度深度缓冲（Z-Buffer），传入粒子系统作为遮挡深度图，使环绕流光与丝带在 360° 运动中实现精准的真前后遮挡。
- 路线：EC 虽有 `ec.3d.channelextract` / `ec.3d.depthmatte` 提取深度通道，但 `ec.sim.ccparticleworld` 不接受外部深度缓冲裁剪；真 3D 环绕穿插应在 Blender 同空间直接渲染，轻量 2.5D 可将粒子拆为前景/背景两层夹住主体。
- 边界：需 3D 主体模型；EC 粒子缺少 Z-Buffer 深度比较与流体涡流辅助丝带。
- 来源：[ae-e3d-particle-interaction/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-e3d-particle-interaction/SKILL.md)

## 42. 节点粒子翅膀飞行分裂拖尾 · ae-split-animation

- 状态：`reference`｜保真度：`reference`｜原依赖：Superluminal Stardust
- 机制：以多节点有向图组织主翅膀飞行与多级子拖尾，在主体粒子极窄的生命周期窗口内触发垂直劈分与横向风力，分裂出两条带独立次级拖尾的子航迹。
- 路线：EC 无多级生命周期事件产卵粒子引擎；静态固定路径的 2D 分裂可用多条 `shape.newPath` + Trim Paths 手动编排，程序化分裂流需在 Blender Geometry Nodes 或 Three.js 中实现。
- 边界：缺少节点化粒子图与按生命百分比窗口触发的三级嵌套产卵。
- 来源：[ae-split-animation/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-split-animation/SKILL.md)

## 43. 能量流动丝状流光 · ae-energy-flow

- 状态：`reference`｜保真度：`reference`｜原依赖：Superluminal Stardust、Deep Glow
- 机制：先用分形杂色、波形变形与动态拼贴程序化生成无缝长条丝状纹理，再映射到沿 3D 灯光路径弯曲并扭转的高细分双面平面上，设全自发光并叠双层染色辉光。
- 路线：长条流动丝状纹理可在 EC 完全原生生成（`ec.noise.fractal` + `ec.distort.wavewarp` + `ec.stylize.motiontile`）；三维曲线丝带扭转交由 Blender 曲线平面与滚动 UV 渲染，回 EC 叠 `ec.stylize.glow` 与 `ec.color.tritone`。
- 边界：EC 缺少沿空间灯光曲线扭转高细分平面的 3D 节点变形管线。
- 来源：[ae-energy-flow/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-energy-flow/SKILL.md)

## 44. 3D 空间胶卷飞舞阵列 · ae-flying-film-strip

- 状态：`reference`｜保真度：`reference`｜原依赖：Superluminal Stardust
- 机制：将双排齿孔胶卷长条贴于高分段 3D 平面，沿穿镜空间路径做扭转弯曲，再用空间复制节点偏移派生多条交错飞舞的胶卷花束并启用相机景深。
- 路线：EC 可建胶卷长条预合成与景深相机，但 `ec.perspective.cccylinder` 仅支持规则圆柱面；穿镜弯曲花束需交 Blender Curve Modifier 加集合实例化渲染。
- 边界：需多张展示照片；EC 缺少沿自由三维曲线弯曲细分网格与多份空间交错复制。
- 来源：[ae-flying-film-strip/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-flying-film-strip/SKILL.md)

## 45. 3D 青铜剑流螺旋汇聚阵列 · ae-sword-stream-converge

- 状态：`reference`｜保真度：`reference`｜原依赖：Superluminal Stardust
- 机制：令模型粒子沿空间路径定向发射飞剑模型（仅放开轴向自转防止乱刺），配合金属环境反射与空间复制节点生成多股交织的螺旋剑阵。
- 路线：EC `advanced3D` 仅适合少量静态模型沿路径手动编排；大规模定向飞剑螺旋阵应交 Blender Geometry Nodes（Curve to Points + Align Euler + 实例化）或 Three.js 渲染。
- 边界：需飞剑 `.obj`/`.glb` 模型与 HDR 环境图；EC 缺少沿样条发射 3D 网格群体与自动定向阵列。
- 来源：[ae-sword-stream-converge/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-sword-stream-converge/SKILL.md)

## 46. 卡通眼泪液态水柱与焦散 · ae-watery-anime-eyes

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Superluminal Stardust（焦散/调色原生）
- 机制：用粒子流体经体素网格实时熔融出带水折射率的 3D 液态泪柱，再将生成的灰度高度/反射结果送入原生焦散（Caustics）对下方角色脸部产生水波折射与高光提亮。
- 路线：后段合成直通 EC（`ec.sim.caustics` + `ec.color.exposure` + `ec.color.curves`）；前端泪柱高度图在纯 EC 可用 `ec.noise.fractal` + `ec.distort.turbulentdisplace` + `ec.stylize.ccglass` 近似，高真实感液态表面则由 Blender Metaball 渲染。
- 边界：需角色脸部底图；EC 缺少体素粒子熔融与物理折射率 3D 玻璃材质。
- 来源：[ae-watery-anime-eyes/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-watery-anime-eyes/SKILL.md)

## 47. 指纹转场与 3D 档案箱群 · ae-fingerprint-transition

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D、Superluminal Stardust｜附参数表
- 机制：用抠取毛边着色的指纹完成前段转场，随后在 3D 空间沿指纹开放路径分布档案纸箱并分别施加水平双单轴湍流（避开垂直轴穿地），地面独立分支叠加边缘检测、指纹亮度遮罩与无缝平铺。
- 路线：转场暗红指纹（`ec.key.extract` + `ec.generate.fill` + `ec.stylize.roughenedges`）与指纹地面（`ec.stylize.findedges` + `ec.noise.fractal` + Luma Matte + `ec.stylize.ccrepetile`）均可在 EC 完整构建；沿指纹轮廓散布的三维档案箱群建议在 Blender Geometry Nodes 生成并渲染合入。
- 边界：需指纹与纸箱贴图素材；EC 缺少双材质箱导出及沿蒙版路径的节点粒子散布。
- 来源：[ae-fingerprint-transition/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-fingerprint-transition/SKILL.md)｜附表目录：[skills/ae-fingerprint-transition](https://github.com/MXINGXXX/aftereffects-tutorial-skills/tree/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-fingerprint-transition)

## 48. 遮罩矢量场曲线粒子流动 · ae-particle-flow

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Fluxion、Deep Glow（可选）
- 机制：将多条开放曲线蒙版实时编译为三维引导矢量场，令发射出的曲线条或弯曲箭头沿场线曲率弯折并紧贴路径流动。
- 路线：贴轨 2D 线条流可在 EC 用多条 `shape.newPath` 配合虚线描边、修剪路径与偏移表达式近似；满屏高密度实时矢量场弯折流适合用 `shader-fx` 自定义流场着色器或 HyperFrames Canvas 实现。
- 边界：EC 缺少多蒙版矢量场求解引擎与沿曲率动态形变的粒子几何体。
- 来源：[ae-particle-flow/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-particle-flow/SKILL.md)

## 49. 等距箭头线条迷宫解谜 · ae-line-maze

- 状态：`approximation`｜保真度：`approximation`｜原依赖：BAO Boa（矢量风可纯原生替代）
- 机制：以正交网格为标尺绘制多条互不交叉的直角折线路径，让定长色带与箭头沿折线逐段滑过直角拐点解开迷宫。
- 路线：纯矢量迷宫在 EC 中基本无阻塞——以 `ec.generate.grid` 辅助对齐，使用 `shape.newPath` 绘制正交折线并同步推动 Trim Paths 的 Start/End 保持箭身定长，头部三角形借 `layer.autoOrient(alongPath)` 自动拐弯。
- 边界：仅带复杂纹理的位图长条柔性弯折依赖路径网格变形插件，矢量描边风格零阻塞。
- 来源：[ae-line-maze/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-line-maze/SKILL.md)

## 50. 双层水波电路迷宫生长 · ae-maze-growth-anim

- 状态：`approximation`｜保真度：`approximation`｜原依赖：mazeFX、AutoFill
- 机制：生成圆角迷宫线条后以多点泛洪波前从多源头沿连通路径生长展开；外层施大比例毛边呈水波边缘，内层用正值收缩遮罩裁出高对比分形电路纹理芯。
- 路线：后段水波外壳与电路内芯完全直通 EC（`ec.stylize.roughenedges`、`ec.matte.simplechoker` 正值收缩、`ec.noise.fractal` 与 `ec.color.tint`）；前端迷宫路径可由脚本生成 DFS/Prim 圆角折线配合多支路 Trim Paths 或 `ec.transition.gradientwipe` 近似生长。
- 边界：EC 不运行加密商业脚本，也不含按连通 Alpha 轮廓自动多点泛洪的波前求解器。
- 来源：[ae-maze-growth-anim/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-maze-growth-anim/SKILL.md)

## 51. 歌词文字拆字变形与拖尾连线 · ae-lyric-morph-motion

- 状态：`approximation`｜保真度：`approximation`｜原依赖：TextExploder、Super Morphings
- 机制：将整句歌词按单字拆分并成对配组，在横排与竖排等版式间施加带过冲弹性的位姿/形变插值，同时沿位移弧线同步拉出细长修剪拖尾线。
- 路线：可完全通过 EC 原生脚本与声明式图层替代——按单字构建文本层并赋予带回弹表达式的位置/缩放/旋转关键帧，配合 `shape.newPath` 与 Trim Paths 绘制跟随弧线的拖尾细线。
- 边界：EC 无法直接调用 AE 商业 ScriptUI 拆字与加密变形扩展，但原生脚本自动化无本质障碍。
- 来源：[ae-lyric-morph-motion/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-lyric-morph-motion/SKILL.md)

## 52. 卡通燃烧洞口转场 · ae-cartoon-fire-transition

- 状态：`approximation`（原生组）｜保真度：`native_equivalent`｜验证：EC 0.27.0 核心子链出帧验证通过
- 输入：待切换的前后画面 A/B。
- 机制与实测：扩张圆形轮廓先经 `ec.stylize.roughenedges` 再施 `ec.distort.turbulentdisplace` 形成燃烧洞口预合成；复制两层并将**上层遮罩源右移数帧**设为 `alphaInverted` 轨道遮罩切出空心跳动火环，再以此环作 Alpha 遮罩裁切高对比橙色 `ec.noise.fractal` 与双层 `ec.stylize.glow`，洞口外缘叠径向 `Multiply` 焦黑压暗。EC 已实机验证空心跳动火环出帧。
- 纠偏与边界：`Roughen Edges` 须位于 `Turbulent Displace` 之前；切空心环时必须右移上层遮罩源（移下层会导致整层全透明）；压暗层须同步跟随洞口遮罩避免全屏变暗。
- 来源：[ae-cartoon-fire-transition/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-cartoon-fire-transition/SKILL.md)

## 53. 风格化 3D 文字碰撞堆积 · ae-stylized-text-collision

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Physic3D 扩展、Video Gogh（可选）
- 机制：在三维刚体物理世界中区分静态托架、休眠横梁与动态拆字及几何块，解算坍塌碰撞后烘焙为独立 3D 模型轨道，外加黑色轮廓描边与笔触油画风滤镜。
- 路线：刚体物理碰撞在 Blender Rigid Body 中解算并烘焙为 `.glb` 导回 EC `advanced3D`（`layer.newModel`），后段风格化直通 EC 的 `layer.style.stroke` 黑边与 `ec.stylize.cartoon` / `ec.stylize.brushstrokes` / `ec.stylize.posterize`。
- 边界：EC 无内置 3D 刚体碰撞扩展与多槽位批量覆写接口。
- 来源：[ae-stylized-text-collision/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-stylized-text-collision/SKILL.md)

## 54. 卡通绳索悬挂物理文字 · ae-cartoon-rope-text

- 状态：`approximation`｜保真度：`approximation`｜原依赖：PhysicDesk 2D 物理扩展
- 机制：将单字文本与顶部固定锚条通过具备刚度与弹性恢复系数的可拉伸绳索关节接入 2D 刚体世界，解算重力下落、互撞摇摆并烘焙回矢量绳索与可编辑文字层。
- 路线：若不涉及相邻文字轮廓物理互撞，可在 EC 内以阻尼单摆与弹簧表达式驱动单字位姿并由 `ec.generate.beam` 或形状路径实时连线近似；需要真实多体互撞与弹性绳拉扯时，宜用 Blender 或 Matter.js 烘焙关键帧导回 EC。
- 边界：EC 无交互式 2D 弹性绳物理求解器。
- 来源：[ae-cartoon-rope-text/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-cartoon-rope-text/SKILL.md)

## 55. 音游金属方块噪波起伏 · ae-rhythm-cube-wave

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D
- 机制：将带大倒角与高反光镀铬材质的立方柱排布为高密度 3D 网格阵列，仅在垂直轴施以低频空间噪波演化形成连绵波浪起伏，配合环境反射旋转与接触阴影。
- 路线：EC 原生 3D 图元缺精细倒角且数百级独立图层过重；推荐在 Blender Geometry Nodes 中实例化倒角柱阵叠加 Noise Texture 与 HDRI 渲染，或采用 HyperFrames Three.js `InstancedMesh` 输出透明序列。
- 边界：EC 缺少 GPU 实例化 3D 网格与空间噪波场批量驱动器。
- 来源：[ae-rhythm-cube-wave/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-rhythm-cube-wave/SKILL.md)

## 56. Candy 风卡通白边魔方 · ae-candy-rubik-anim

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D
- 机制：采用内外双壳立方体嵌套——内壳涂饱和糖果色，外壳略微放大并贴空心白描边透明纹理形成卡通粗白边；拼装成三层魔方切片并按层绑定独立空对象逐层拧转。
- 路线：在 Blender 中使用 Solidify 反法线白边双壳建出三层魔方切片，导出 `.glb` 后送入 EC `advanced3D` 分别挂接 3 个 3D 空对象执行层旋转，或直接在 Blender 内渲染带 Alpha 序列。
- 边界：EC 缺少对内置原语施加 Alpha 阈值镂空双壳材质与分组空对象一键导出流程。
- 来源：[ae-candy-rubik-anim/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-candy-rubik-anim/SKILL.md)

## 57. 真 3D 盘绕文字流动双环 · ae-coiled-text-flow

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Superluminal Stardust
- 机制：以动态拼贴驱动无尽横向滚动文字条，再将高分段双面 3D 平面沿闭合跑道曲线弯折成竖立环形，经级联变换派生第二环实现真三维穿插交错。
- 路线：正圆单环可在 EC 用 `ec.stylize.motiontile` 配合 `ec.perspective.cccylinder` 近似；非圆闭合跑道曲线及双环真 3D 穿插须交 Blender Curve Modifier 加滚动贴图或 Three.js 渲染。
- 边界：EC 缺少沿自由 3D 闭合路径弯曲网格及节点化级联变换链。
- 来源：[ae-coiled-text-flow/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-coiled-text-flow/SKILL.md)

## 58. 折纸鸽子 3D 折叠转场 · ae-creative-transition-99

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Transformer CEP 扩展（产出为原生 3D 结构）
- 机制：将待转场画面预合成后拆分为数十片无缝互补三角形 3D 图层（使用 Alpha Add 消除共边抗锯齿缝），再按多层父子空对象骨骼链依次折叠成折纸飞鸟离场。
- 路线：中小片数（约 6–12 片）可在 EC 原生用 `layer.precompose`、互补三角蒙版、开启 `threeD`、`Alpha Add` 混合与 `layer.setParent` 空对象链重建；简化折叠可用 `ec.transition.cardwipe`。
- 边界：需转场源画面；EC 无商业折纸一键切分与多骨骼模板扩展。
- 来源：[ae-creative-transition-99/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-creative-transition-99/SKILL.md)

## 59. 卡通紫粉玻璃破碎转场 · ae-cartoon-glass-shatter

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D 及预碎模型包
- 机制：将破碎前画面映射至预切割玻璃多物体模型的漫射与折射通道并偏染紫粉折射色，借双群组径向分离引擎使碎片由中心向外翻滚炸裂。
- 路线：轻量 2.5D 风格化破碎可在 EC 用 `ec.sim.shatter`（Glass 模式）叠 `ec.stylize.findedges`、`ec.stylize.glow` 与 `ec.color.tint` 近似；真 3D 厚度折射炸裂需在 Blender 用 Cell Fracture + Glass BSDF 渲染。
- 边界：需待破碎底图；EC 缺少预切割多子物体折射模型包与径向群组分离驱动。
- 来源：[ae-cartoon-glass-shatter/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-cartoon-glass-shatter/SKILL.md)

## 60. 卡通水面花瓣与焦散涟漪 · ae-cartoon-water-petals

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D（仅花瓣模型；焦散与水波全原生）
- 机制：三维花瓣借摇摆表达式漂浮水面，下方镜像副本做暗色填充与湍流扰动模拟倒影；底层以扩张柔化白环驱动原生焦散（Caustics，抑制表面着色仅保留折射）制造清澈水波涟漪。
- 路线：除 E3D 花瓣外全部直通 EC（`ec.blur.fastbox`、`ec.generate.fill`、`ec.distort.turbulentdisplace`、`ec.blur.gaussian`、`ec.sim.caustics` 与 `wiggle` 表达式）；花瓣可改用 EC `advanced3D` `layer.newModel` 或透明 PNG 加 `ec.distort.bezierwarp` 替代。
- 边界：需水底背景图与花瓣素材；给 3D 模型层叠加 2D 滤镜前须先预合成。
- 来源：[ae-cartoon-water-petals/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-cartoon-water-petals/SKILL.md)

## 61. 卡通玻璃星空牛顿摆 · ae-cartoon-pendulum-balls

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D
- 机制：挤出凹角支架配基础几何搭成摆架，内挂多颗赋予繁星自发光与折射环境的透明玻璃球及细吊线，将首尾两球偏移至顶部支点锚心并交替施加摆动关键帧。
- 路线：平面 2.5D 近似可用 `ec.perspective.ccsphere` 贴星空图配合矢量支架/吊线与顶部锚点 Z 旋转关键帧搭建；真 3D 折射玻璃球与金属架交 Blender 渲染或导出 `.glb`。
- 边界：需星空与流光环境贴图；EC 无矢量路径挤出、玻璃内自发光叠加与辅助通道锚点偏移。
- 来源：[ae-cartoon-pendulum-balls/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-cartoon-pendulum-balls/SKILL.md)

## 62. 卡通问号物理掉落堆积 · ae-cartoon-letter-drop

- 状态：`approximation`｜保真度：`approximation`｜原依赖：PhysicDesk 2D 物理扩展
- 机制：在三面刚体边界容器内由顶部线发射器连续投放数十个字符刚体，经重力碰撞堆积后回导为独立文字图层并统一填色配蓝底。
- 路线：不强求精确字形轮廓互撞时，可用脚本在 EC 批量生成多层文字配合分层落高与阻尼弹跳表达式，再 `layer.precompose` 统一 `ec.generate.fill`；若要真实轮廓碰撞堆叠，宜先在 Blender 或 Matter.js 烘焙每帧位姿写入 EC 关键帧。
- 边界：EC 无内置 2D 轮廓刚体发射与堆积物理求解器。
- 来源：[ae-cartoon-letter-drop/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-cartoon-letter-drop/SKILL.md)

## 63. 创意折笔发条文字动画 · ae-creative-text-anim

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Newton 4（仅末段坍塌；前两段全原生）
- 机制：将汉字拆解为旋转发条与分节折笔，借轨道遮罩逐段推出并嵌套预合成施加 `CC Bend It` 弯曲微颤；末段切冻结帧拆封闭蒙版交由刚体物理自由坍塌。
- 路线：前两段完全直通 EC 原生（`layer.newText`、分节蒙版、`layer.setTrackMatte` 与 `ec.distort.ccbendit`）；末段可用 `layer.freezeFrame` 加多层蒙版配抛物线弹跳表达式或 Blender 刚体替代 Newton 4。
- 边界：可选底部捏发条透明手部素材；EC 不含 Newton 4 交互式 2D 刚体窗口。
- 来源：[ae-creative-text-anim/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-creative-text-anim/SKILL.md)

## 64. 文字卡片翻转与 RGB 描边拖尾 · ae-text-flip-anim

- 状态：`executable`（原生组，已实现配方 `rgb_card_flip`）｜保真度：`native_equivalent`｜验证：EC 0.27.0 声明式配方实测出帧
- 输入与参数：必填 `text`（`<=24` 字符，零外部素材）；可选 `back_text`（默认同 `text`）、`front_colors`（默认 `["#F472B6", "#FB7185"]`）、`back_colors`（默认 `["#38BDF8", "#14B8A6"]`）、`rows`（`4..30`，默认 `6`）、`columns`（`6..44`，默认 `10`）、`stagger_frames`（`3`）、`size`、`stroke_px`（`3.5`）与 `theme`。
- EC 实测与纠偏：正反两面渐变文字预合成统一完整 CJK Heavy 字形，由高对比分形噪波驱动 `ec.transition.cardwipe`（`flipAxis=0` X 轴、`flipOrder=8` Gradient、`backSelf=false` 并配首尾归零的三轴中段抖动，注意 X 抖动速度键名为 `positionJitter/jitterSpeed`）；外层按红/绿/蓝三色错帧复制 `comp_instance`，黑填后施加原生 `layer.style.stroke` 外描边并按**图层局部时间**在落定瞬间淡出收净，顶层叠加清晰主翻转层。
- 来源：[ae-text-flip-anim/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-text-flip-anim/SKILL.md)

## 65. 卡通 3D 流动胶卷 · ae-cartoon-film-strip

- 状态：`reference`｜保真度：`reference`｜原依赖：BAO Boa（胶卷母体全原生）
- 机制：用形状中继器加反转 Alpha 遮罩在超长母体上镂空双排齿孔并叠四色渐变、分形阈值斑块与投影，再将长条映射到三维 S 形开放曲线上加轴向扭转并沿路径滑行。
- 路线：母体胶卷条完全可在 EC 搭建（中继器、`alphaInverted`、`ec.generate.fourcolor`、`ec.noise.fractal`、`ec.stylize.threshold` 与 `ec.perspective.dropshadow`）；三维 S 形路径滑行交由 Blender Curve 修改器贴图平面渲染回 EC。
- 边界：EC 缺少沿 3D 开放曲线做实时贴图滑移与弯曲变形的网格插件。
- 来源：[ae-cartoon-film-strip/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-cartoon-film-strip/SKILL.md)

## 66. 电波锯齿扩散冲击环 · ae-radio-wave-expand

- 状态：`approximation`（原生组）｜保真度：`native_equivalent`｜验证：EC 0.27.0 核心子链出帧验证通过
- 输入：纯程序化零外部素材。
- 机制与实测：双层 `ec.generate.radiowaves`（底主波 + 顶副波配高对比分形 Luma 遮罩切出碎斑）叠加水平方向 `ec.distort.turbulentdisplace`（`displacement=7`）形成尖锐锯齿，经 `ec.color.colorama`（按 Alpha 映射火焰色带）与 `ec.color.huesaturation` 偏转色相，最后加双层 `ec.stylize.glow`（缺红蓝色差可补 `ec.color.cccoloroffset`）。核心效果链已在 EC 出帧实测通过。
- 纠偏：EC 中 `ec.generate.radiowaves` 的 `waveStroke/opacity` 量程为 **`0..100`**（而非 `0..1`），误填 `1.0` 会导致波纹近乎不可见。
- 来源：[ae-radio-wave-expand/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-radio-wave-expand/SKILL.md)

## 67. 水彩墨条粒子流动 · ae-watercolor-ink-flow

- 状态：`reference`｜保真度：`reference`｜原依赖：Trapcode Particular 多系统（墨刷预处理原生）
- 机制：将白底黑墨笔刷抠透填白，用窄竖条 Alpha 遮罩做横向扫描制成时间切片动画，再由领跑主粒子驱动零速子粒子按出生时刻逐切片播放连成水彩墨带。
- 路线：墨刷提取与遮罩切片可在 EC 用 `ec.key.extract` + `ec.generate.fill` + 轨道遮罩完成；2D 可控墨带可用 `shape.newPath` + Trim Paths + `ec.stylize.roughenedges` + `ec.distort.turbulentdisplace` 手动编排近似。
- 边界：需横向笔刷图；EC 粒子不支持父子多系统发射及按出生相位逐帧回放切片。
- 来源：[ae-watercolor-ink-flow/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-watercolor-ink-flow/SKILL.md)

## 68. 方块图像 3D 穿梭转场 · ae-block-image-transition

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D（网格与追踪原生）
- 机制：由反转网格自动追踪生成百余个独立方块路径并分离挤出，以整图正交 UV 映射待转场画面后沿 Z 轴堆叠多层阵列，先严密封缝再向外炸开通道供相机穿越。
- 路线：网格与路径追踪直通 `ec.generate.grid` + `layer.autoTrace`；在 EC 中可用 `ec.sim.carddance` 或 `ec.transition.cardwipe` 叠多层 Z 轴副本与 3D 相机做平面切片穿梭近似，真厚度立方块阵交 Blender Array + UV Project。
- 边界：需转场画面素材；EC 缺少整图 UV 映射挤出分离与多子物体径向封缝。
- 来源：[ae-block-image-transition/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-block-image-transition/SKILL.md)

## 69. 卡通折纸风车转动与飘叶 · ae-cartoon-windmill-spin

- 状态：`reference`｜保真度：`reference`｜原依赖：Element 3D、Trapcode Particular
- 机制：高细分挤出带色倒角的直角三角形并大幅卷弯成单片折纸风叶，环形拼齐 4 叶配握柄旋转，背景叠加受纵深强风吹拂且非朝向相机翻滚的白叶粒子流。
- 路线：轻量 2.5D 版本可用 4 个形状层加 `ec.distort.ccbendit` 拼接风车，配合 `ec.sim.ccparticleworld` 做背景飘叶；立体曲面折纸与均匀外扩描边应交 Blender 建模渲染。
- 边界：EC 缺少高细分大角度曲面卷弯、挤出倒角描边与关闭朝向相机的 3D 翻滚粒子精灵。
- 来源：[ae-cartoon-windmill-spin/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-cartoon-windmill-spin/SKILL.md)

## 70. 卡通双星手绘白描边转场 · ae-cartoon-star-transition

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Trapcode Particular（笔触与描边全原生）
- 机制：将五角星与六角星错帧排入精灵预合成，以斜角定向发射器结合湍流随机抽取静止帧并多色着色，同层再叠画笔锯齿与白色外描边形成手绘贴纸流转场。
- 路线：在 EC 中可建双星预合成，以双层 `ec.sim.ccparticleworld`（分别加载五角与六角星）叠 `ec.stylize.brushstrokes` 与 `layer.style.stroke` 白外边近似，或用 HyperFrames Canvas 精确控制全屏遮挡覆盖率。
- 边界：EC 粒子不支持单发射器随机静止帧多形抽取与多色带随机映射。
- 来源：[ae-cartoon-star-transition/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-cartoon-star-transition/SKILL.md)

## 71. 手绘流动水彩线条背景 · ae-watercolor-line-bg

- 状态：`approximation`（原生组）｜保真度：`native_equivalent`｜验证：EC 0.27.0 完整 7 效果链出帧验证通过（保留透明缝）
- 输入：纯程序化零外部素材。
- 机制与实测：将非等比竖向极细拉伸的 `ec.noise.fractal` 沿垂直方向平移，经 `ec.key.extract` 抠去暗区留出透明缝隙，由 `ec.color.colorama` 映射彩带并用 `ec.color.huesaturation` 降饱和错相派生多层，再顺序挂接 `ec.stylize.roughenedges`（竖向拉伸毛刺）、静态 `ec.stylize.scatter` 纸粒与 `ec.stylize.brushstrokes` 短笔触。整条 7 效果链已在 EC 出帧验证。
- 纠偏：EC 中 `ec.stylize.roughenedges` 的 `stretch` 量程为 **`[-10..10]`**（为 AE 量程的十分之一），需填入 `-10.0` 而非 `-100`。
- 来源：[ae-watercolor-line-bg/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-watercolor-line-bg/SKILL.md)

## 72. 3D 金属边框魔法卡牌 · ae-magic-card-effect

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D、Trapcode 3D Stroke（发光原生）
- 机制：将镂空外框与角色卡面分离，把外框挤出金属厚度包裹居中的卡面平面，上层沿同步摄像机空间的 3D 轮廓路径游走锥形流光与发光。
- 路线：简单几何卡框可用 EC `advanced3D` 3D 形状挤出边框、3D 卡面层、环境灯光与 3D 路径 Trim 流光加双层 `ec.stylize.glow` 近似；复杂雕花卡框需在 Blender 建模导出 `.glb`。
- 边界：需卡框与卡面原图；EC 缺独立多槽材质复制与 3D Stroke 真空间锥度流光。
- 来源：[ae-magic-card-effect/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-magic-card-effect/SKILL.md)

## 73. 武器双层粒子流光拖尾 · ae-weapon-particle-glow

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Trapcode Particular
- 机制：叠合两层粒子：底层为球形暖金光尘，上层用横向羽化光带贴图并开启顺运动方向拉伸，紧贴武器挥动或轮廓轨道拉出流光尾迹。
- 路线：可用双层 `ec.sim.ccparticleworld`（柔球 + 自定义光带纹理片）近似，或以 `shape.newPath` 配修剪路径、`ec.distort.turbulentdisplace`、`ec.generate.cclightsweep` 与 `ec.stylize.glow` 做精准刃口扫光。
- 边界：需武器图片或视频素材；EC 粒子缺少沿速度矢量自适应拉长的纹理片模式。
- 来源：[ae-weapon-particle-glow/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-weapon-particle-glow/SKILL.md)

## 74. 音频驱动 3D 粒子波浪 · ae-particle-driven-audio

- 状态：`reference`｜保真度：`reference`｜原依赖：Trapcode Form、Sound Keys（可选）
- 机制：将单层粒子网格水平铺展成放射地毯，用音频振幅同时调制分形位移、分散度与粒子大小，并以由中心向外的延迟波前扩散，叠加延时减弱副本拉出双层浪差。
- 路线：EC 的 `keys.audioToKeyframes`、`ec.generate.audiospectrum` 与 `ec.distort.polar` 仅适合 2D 平面波纹；真 3D 音频驱动粒子网格波浪推荐用 HyperFrames Three.js/WebGL 读取音频 FFT 数据渲染。
- 边界：需节奏型音频；EC 缺少 3D 网格顶点多路音频响应与径向延时传播。
- 来源：[ae-particle-driven-audio/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-particle-driven-audio/SKILL.md)

## 75. 掌中 3D 微缩城市实拍合成 · ae-palm-city-effect

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D（相机反求与 Roto 原生）
- 机制：对实拍手掌运镜做 3D 摄像机反求锁定掌心平面，放置受合成灯光与接触阴影照射的微缩 3D 城市，顶层复刻实拍并通过 Roto 抠出手指边缘形成握持遮挡。
- 路线：整体流程均可向 EC 开源管线映射——`camera.analyze` / `createFromSolve` 反求相机、`advanced3D` `layer.newModel` 载入已在 Blender 合批的微缩城市 `.glb`、`layer.newLight` 打光，顶层用 SAM 2 或 `roto.stroke` + 冻结抠手指做前景遮挡。
- 边界：需实拍手掌视频与城市 3D 模型；多栋建筑合批与材质整理须先在 Blender 完成，无头 Roto 选区需显式坐标输入。
- 来源：[ae-palm-city-effect/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-palm-city-effect/SKILL.md)

## 76. 3D 立体图书翻页打开效果 · ae-book-open-effect

- 状态：`approximation`（原生组）｜保真度：`native_equivalent`｜验证：EC 0.27.0 核心 3D 左书脊锚点翻页子链出帧验证通过
- 输入：封面、封底与若干等尺寸内页图文素材。
- 机制与实测：开启图层 3D 开关并将锚点锁定在左书脊边缘，各页沿 Z 轴微差递增避免深度穿模，绑定总控空对象配合 35–50mm 相机，封面率先绕 Y 轴翻开、内页错帧依次展开并留微翘倾角与书缝阴影。EC 已实机验证左缘锚点 Y 轴翻页完整跨过画布中线（若需柔性卷曲页角可另用 2D `ec.distort.ccpageturn`）。
- 纠偏与边界：双面页面防文字镜像须正反双层微错 Z 间距绑定；依赖用户提供具体图文页面资产。
- 来源：[ae-book-open-effect/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-book-open-effect/SKILL.md)

## 77. 桌面实拍圣诞树粒子汇聚 · ae-desk-xmas-tree-converge

- 状态：`reference`｜保真度：`reference`｜原依赖：Element 3D、Trapcode Form、Starglow
- 机制：3D 相机反求锁住实拍桌面后，将圣诞树三维模型作为 Form 的模型顶点分布基座并替换为随机装饰精灵，借分散值反向归零从空间散落汇聚成树，树顶叠星芒装饰。
- 路线：EC 可负责桌面相机反求（`camera.analyze`）、树顶星与 `ec.stylize.glow` / `ec.blur.directional` 光效；按 3D 网格表面分布并汇聚的精灵群需交 Blender Geometry Nodes 渲染透明序列回 EC 合成。
- 边界：需实拍桌面视频、圣诞树模型与元素 PNG 序列；EC 无模型顶点粒子分布收敛管线。
- 来源：[ae-desk-xmas-tree-converge/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-desk-xmas-tree-converge/SKILL.md)

## 78. 黑白灰音游方块螺旋空间 · ae-rhythm-cube-spiral

- 状态：`reference`｜保真度：`reference`｜原依赖：Element 3D
- 机制：在同场景内用三套群组分工——固定中心骨架、带多子物体空间噪波律动的螺旋环以及大范围离散悬浮碎片，底垫黑白灰渐变突出极简几何纵深。
- 路线：背景渐变直用 `ec.generate.gradientramp`；三群组环形阵列与噪波律动交 Blender Geometry Nodes 或 HyperFrames Three.js `InstancedMesh` 渲染。
- 边界：EC 缺少环形三维阵列复制器与多子物体噪波演化器。
- 来源：[ae-rhythm-cube-spiral/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-rhythm-cube-spiral/SKILL.md)

## 79. 体素冰屋生长与法线卡通描边 · ae-mc-igloo-growth

- 状态：`reference`｜保真度：`reference`｜原依赖：Element 3D（边缘描边后处理全原生）
- 机制：对包含数十个独立子块的体素冰屋模型做定向群组插值逐块生长，另复制一层仅输出法线通道（Normal Pass），叠加原生边缘检测反转、去色与 Overlay 零插件提取干净 3D 棱线。
- 路线：后段法线棱线提取完全直通 EC（`ec.stylize.findedges` + 反转 + `ec.color.tint` + `Overlay`）；前端逐块体素生长与 Color/Normal 双通道输出交 Blender 渲染序列回 EC 叠合。
- 边界：需多子对象体素模型；EC 模型层不支持子对象级定向生长与独立法线通道输出。
- 来源：[ae-mc-igloo-growth/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-mc-igloo-growth/SKILL.md)

## 80. 桌面电脑屏幕 3D 内空间透视 · ae-desktop-pc-perspective

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D（相机跟踪原生）
- 机制：反求实拍笔记本运镜并用临时空对象归零过大空间坐标，构建法线朝内的盒状房间空腔，内部摆放立体贴图立牌与灯光，外部用绑在屏幕平面的 3D 蒙版窗口裁切视口制造裸眼纵深。
- 路线：可在 EC 原生全链近似——`camera.analyze` 反求并做父子归零，以 5 面 3D 贴图图层拼出无前盖的内向空腔盒，内部置 3D 立牌或 `layer.newModel` 并加 `layer.newLight`，顶层按屏幕边缘做蒙版窗口裁切。
- 边界：需实拍屏幕运镜视频；相比 E3D 翻转单盒法线，EC 需拼装 5 面独立 3D 图层。
- 来源：[ae-desktop-pc-perspective/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-desktop-pc-perspective/SKILL.md)

## 81. 炸金硬币物理掉落与底座 · ae-gold-burst-effect

- 状态：`reference`｜保真度：`reference`｜原依赖：Element 3D、Physic3D 扩展
- 机制：建模阵列硬币与环形托座后交由 3D 刚体扩展执行重力碰撞散落与烘焙，最终在高级 3D 合成中由环境球 HDR 照亮金属质感。
- 路线：硬币阵列与刚体碰撞在 Blender Array + Rigid Body 中解算烘焙并导出 `.glb`，后段 HDR 金属布光可在 EC `advanced3D`（Environment 灯与 `material.set`）或直接由 Blender 渲染完成。
- 边界：EC 无 3D 刚体物理扩展与阵列导出模型工具。
- 来源：[ae-gold-burst-effect/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-gold-burst-effect/SKILL.md)

## 82. 实拍环绕 3D 铠甲组装穿插 · ae-armor-assemble-anim

- 状态：`reference`｜保真度：`reference`｜原依赖：Element 3D
- 机制：外部 3D 软件以统一世界原点导出人体代理模型与逐帧动态铠甲网格序列，配合实拍相机反求校准后，将人体代理设为深度遮罩体（Matte Shadow / Holdout）自动裁掉位于身体背面的铠甲碎片。
- 路线：用 EC `camera.analyze` 与 `camera.exportBlender` 将反求相机导出至 Blender，在 Blender 中以 Holdout 代理人体配合动态铠甲序列渲染透明前景，再导回 EC 与实拍叠合。
- 边界：需环绕实拍、人体代理与逐帧动态网格序列；EC 不支持动态 OBJ 网格序列播放及同空间 Holdout 遮挡。
- 来源：[ae-armor-assemble-anim/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-armor-assemble-anim/SKILL.md)

## 83. 螺旋液体环绕折射 · ae-liquid-orbit-effect

- 状态：`reference`｜保真度：`reference`｜原依赖：RealFlow、Element 3D（背景虚化原生）
- 机制：在独立流体软件解算螺旋水流并导出逐帧三维网格序列（跳过首帧空网格），于三维渲染插件赋高透水折射玻璃材质与环境反射，底图配高斯模糊拉出景深。
- 路线：EC 仅承担背景模糊或 2D 水带包装；真实 3D 折射螺旋水流应由 Blender Mantaflow 流体解算配合 Glass BSDF 与 HDRI 渲染透明视频导回 EC。
- 边界：需外部流体序列；EC 无流体网格求解器、逐帧网格序列播放与物理折射着色器。
- 来源：[ae-liquid-orbit-effect/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-liquid-orbit-effect/SKILL.md)

## 84. 体素城堡径向生长 · ae-mc-castle-growth

- 状态：`reference`｜保真度：`reference`｜原依赖：Element 3D
- 机制：将多材质体素城堡拆分多子物体后，利用径向动画插值波前从主楼中心向外平滑缩放大片建筑区块，同时靠高环境曝光与环境光遮蔽凸显体素体块感。
- 路线：EC `layer.newModel` 仅载入静态网格；体素按距中心半径波前逐块生长应交 Blender Geometry Nodes 驱动实例缩放渲染回 EC。
- 边界：需体素城堡模型；EC 缺少按大型模型子网格自动拆分的径向插值生长器。
- 来源：[ae-mc-castle-growth/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-mc-castle-growth/SKILL.md)

## 85. 教室逆光与花瓣飘落 · ae-ark-p3-classroom

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D、Deep Glow 2、Trapcode Particular
- 机制：以强平行光穿透教室白模窗户投下清晰窗格阴影与环境遮蔽，窗外天空降饱和叠指数逆光辉光制造空气过曝感，室内叠加零初速顺风湍流飘荡的单瓣花瓣精灵。
- 路线：在 EC `advanced3D` 中可用 `layer.newModel` 载入 PBR 教室 `.glb`，配平行光与环境光、低饱和背景（`ec.color.huesaturation`）、`ec.sim.ccparticleworld` 飘瓣与双层 `ec.stylize.glow` 近似；若追求强接触暗角阴影与柔和体积光，建议在 Blender 渲染底景后回 EC 叠花瓣。
- 边界：需教室 3D 模型、天空图与花瓣图；EC 缺实时 SSAO 与多轴独立风场粒子。
- 来源：[ae-ark-p3-classroom/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-ark-p3-classroom/SKILL.md)

## 86. 螺旋金色圣诞树粒子 · ae-glowing-xmas-tree-particles

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Trapcode Particular、Optical Flares（雪花抠像原生）
- 机制：由 3D 空对象沿圆锥螺旋线上升收尖带动偏心发射器，驱动多层条纹光丝、光斑与抠出雪花形成缠绕光树，树顶以点光源追踪耀斑。
- 路线：保留 3D 空对象螺旋路径，在 EC 改用多层 `ec.sim.ccparticleworld`（Producer 表达式绑定螺旋灯光，雪花用 `ec.key.extract` 处理）配双层 `ec.stylize.glow` 与 `toComp` 绑定的 `ec.generate.lensflare` 近似。
- 边界：需雪花贴图；EC 无 Streaklet 条纹粒子着色与 Optical Flares 多光圈预设。
- 来源：[ae-glowing-xmas-tree-particles/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-glowing-xmas-tree-particles/SKILL.md)

## 87. 胶卷 3D 圆柱前后环绕展示 · ae-film-strip-orbit

- 状态：`approximation`（原生组）｜保真度：`native_equivalent`｜验证：EC 0.27.0 前后双层夹心渲染出帧验证通过
- 输入：胶卷框/照片素材与中心主体前景。
- 机制与实测：将排好照片的胶卷预合成在主合成拆成夹住中心主体的上下两层 `ec.perspective.cccylinder`——上层仅渲染外侧（`render=1` Outside）、下层仅渲染内侧（`render=2` Inside），同步驱动圆柱 Y 轴旋转实现环绕前后遮挡，并提高环境光（Ambient）提亮背光面。已在 EC 实机验证夹心遮挡。
- 纠偏与边界：EC 中 `ec.perspective.cccylinder` 的 Shading 默认值（`ambient/diffuse/specular/metal`）与 AE 存在差异，须显式写全光照参数；圆柱效果为伪 3D，不随外部 3D 相机位移自动透视，须靠效果自身旋转参数同步。
- 来源：[ae-film-strip-orbit/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-film-strip-orbit/SKILL.md)

## 88. 螺旋路径发光粒子圣诞树 · ae-particle-xmas-tree

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Trapcode Particular（雪花/发光/渐变全原生）
- 机制：点光源按圆锥螺旋表达式盘旋上升，主副两层高密低速长寿粒子在轨道上滞留凝结成发光圣诞树，配双层原生发光、顶星、飘雪与深蓝径向背景。
- 路线：螺旋表达式、径向 `ec.generate.gradientramp`、`ec.sim.ccsnowfall`、双层 `ec.stylize.glow` 与树顶星全部直通 EC；螺旋粒子链改用双层 `ec.sim.ccparticleworld` 绑定螺旋点位即可高度近似。
- 边界：`ccparticleworld` Producer 需将合成像素坐标换算至效果空间，且缺少随生命精细色带曲线。
- 来源：[ae-particle-xmas-tree/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-particle-xmas-tree/SKILL.md)

## 89. 倒酒液体流动动效 · ae-wine-pour-effect

- 状态：`approximation`（原生组）｜保真度：`native_equivalent`｜验证：EC 0.27.0 抛物线路径与流动毛边子链出帧验证通过
- 输入：包含瓶口与杯口位置关系的画面底图。
- 机制与实测：沿瓶口至杯内绘制抛物线开放路径描边，先用 `ec.generate.fill` 吸色统一液色，再叠 `ec.stylize.roughenedges`（控制低复杂度避免火焰锯齿）并同步推进 `evolution` 与正向 Y 偏移形成连续下流液柱（可选模糊+色阶做融球收边），顶层复制底图蒙版遮挡杯口前壁。液柱流动子链已在 EC 实机出帧确认。
- 纠偏与边界：`Fill` 须置于 `Roughen Edges` 上方；`Complexity` 须严控在低值区防止边缘尖刺化；前景杯口遮罩与吸色强依赖具体画面构图，不可脱离底图预设固定坐标。
- 来源：[ae-wine-pour-effect/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-wine-pour-effect/SKILL.md)

## 90. 运动镜头归一化铠甲合成 · ae-tracked-armor-comp

- 状态：`reference`｜保真度：`reference`｜原依赖：Element 3D（3D 相机反求原生）
- 机制：对环绕镜头完成 3D 反求后，用临时父级空对象将场景整体等比缩放到合理坐标量级，再以简化人体代理写深度遮挡（Matte Shadow），令高面数铠甲在环绕机位中准确被躯体遮挡。
- 路线：使用 EC `camera.analyze`、`createFromSolve` 与缩放归一化后通过 `camera.exportBlender` 导出相机，在 Blender 中配合 Holdout 代理人体与 PBR 铠甲渲染透明序列回导 EC 合成。
- 边界：需环绕视频、人体简模与高面数铠甲资产；EC 缺少双模型深度 Holdout 渲染与复杂多通道材质编辑。
- 来源：[ae-tracked-armor-comp/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-tracked-armor-comp/SKILL.md)

## 91. 酒杯液体倾泻飞溅流体 · ae-wine-glass-splash

- 状态：`reference`｜保真度：`reference`｜原依赖：RealFlow、Element 3D、Deep Glow 2（可选）
- 机制：外部流体解算器同步输出运动酒杯与飞溅酒液两套逐帧网格序列，置于同一渲染群组对齐坐标防穿模，并赋物理玻璃折射材质匹配底图环境光。
- 路线：真 3D 液体飞溅由 Blender Mantaflow 流体与玻璃杯动画同场渲染透明序列回 EC；纯 EC 2D 简化仅能以 `ec.sim.ccparticleworld` 配合模糊与色阶阈值做平面融球模拟。
- 边界：需双套动态网格序列与背景图；EC 不支持流体网格求解与逐帧 OBJ 折射渲染。
- 来源：[ae-wine-glass-splash/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-wine-glass-splash/SKILL.md)

## 92. 魔法灵魂宝石 3D 折射辉光 · ae-soul-gem-effect

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D、Pro Shaders 2 / Deep Glow 2（可选）
- 机制：对多部件宝石模型分别指定宝石折射、暗漆与金属材质槽，旋转环境球制造表面流光扫过，辅以环境光遮蔽压缝和克制指数辉光。
- 路线：将带完整 PBR 贴图的 `.glb` 载入 EC `advanced3D`（`layer.newModel`），配合旋转的 `layer.newLight`（Environment）与双层克制 `ec.stylize.glow` 即可近似；高精度折射焦散需交 Blender Cycles/EEVEE。
- 边界：需多部件宝石 3D 模型与环境球；EC 缺多槽位拖拽换材、环境对比滑块与实时 SSAO。
- 来源：[ae-soul-gem-effect/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-soul-gem-effect/SKILL.md)

## 93. 高速乒乓球光晕与火焰粒子拖尾 · ae-pingpong-effect

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Optical Flares、Trapcode Particular
- 机制：先借外部视觉跟踪把高速小球的逐帧位置写入空对象关键帧，再驱动点光源同步牵引镜头光晕与贴合运动轨迹的火焰粒子尾迹。
- 路线：获取轨迹写入空对象后，EC 内可用中心表达式绑定空对象的 `ec.generate.lensflare` 叠加 Producer 绑定空对象的 `ec.sim.ccparticleworld`（配 `ec.noise.fractal` + 橙黄 `ec.color.tint` + `Add`）近似。
- 边界：需高速球赛视频与精准轨迹（复杂白衣背景下微小高速球需外部检测/人工补锚）；EC 粒子缺子帧高密采样拖尾。
- 来源：[ae-pingpong-effect/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-pingpong-effect/SKILL.md)

## 94. 螺旋上升水流环绕与景深虚化 · ae-spiral-water-flow

- 状态：`reference`｜保真度：`reference`｜原依赖：RealFlow、Element 3D
- 机制：在独立流体软件用样条引导与噪波力场解算环绕兵器的螺旋水柱序列，三维插件赋双面玻璃折射与环境反射，并通过分层分离背景施以大半径高斯模糊拉出景深。
- 路线：螺旋水体与兵器同场景交 Blender Curve + Mantaflow / Geometry Nodes 渲染透明序列，回 EC 叠合底图与 `ec.blur.gaussian` 虚化背景；纯 EC 2D 简化仅可用 `ccparticleworld` + `turbulentdisplace` + `ccglass`。
- 边界：需流体序列与兵器模型；EC 无样条流体网格解算与双面折射着色器。
- 来源：[ae-spiral-water-flow/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-spiral-water-flow/SKILL.md)

## 95. 3D 碎石阶梯逐级定向生长 · ae-staircase-growth-anim

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D
- 机制：由多片带透明碎石贴图的 3D 切片拼出单级台阶阵列，通过双群组定向波前插值让碎石按高度自下而上逐级缩放聚合成悬浮阶梯。
- 路线：轻量方案可在 EC 中用多层 3D 碎石预合成配合 `index` 错峰线性缩放表达式、`ec.stylize.glow` 与 `ec.color.curves` 近似；高密度立体石块逐级生长交 Blender Geometry Nodes 按高度场驱动实例缩放。
- 边界：需透明碎石贴图；EC 缺三维子物体定向波前扫描引擎。
- 来源：[ae-staircase-growth-anim/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-staircase-growth-anim/SKILL.md)

## 96. 3D 空间轨迹飞舞门票粒子群 · ae-flying-tickets-anim

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Trapcode Particular
- 机制：以命名的空间曲线路径牵引盒状发射的门票精灵顺飞行方向翻转，并通过大尺寸近景与小尺寸远景两套发射层拉开前后景深和运动模糊层次。
- 路线：可在 EC 使用 `ec.sim.ccparticleworld`（自定义门票纹理片并开启朝向运动方向），或生成 30–60 个带三维 `wiggle` 与路径关键帧的 3D 门票图层配合 35mm 景深相机近似。
- 边界：需带透明通道的门票 PNG；EC 粒子缺少灯光样条运动路径牵引与自带景深散景。
- 来源：[ae-flying-tickets-anim/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-flying-tickets-anim/SKILL.md)

## 97. 全息炫彩箔材质 3D 玻璃心脏 · ae-chromatic-heart-effect

- 状态：`reference`｜保真度：`reference`｜原依赖：Element 3D、Holographic Foil
- 机制：给 3D 心脏模型赋折射玻璃材质与局部高亮反射图，借助锥化变形器模拟心跳挤压律动，外环配细柱阵列，顶层以滤色叠加高频薄膜干涉全息虹彩滤镜。
- 路线：推荐在 Blender 中结合 Glass BSDF、薄膜干涉虹彩着色节点与 Simple Deform Taper 渲染，或编写 `shader-fx` 薄膜干涉着色器；纯 EC 仅能以 `layer.newModel` 叠 `ec.color.colorama` + `ec.stylize.findedges`（`Screen`）做色相模拟。
- 边界：需 3D 心脏模型与反光贴图；EC 缺物理薄膜虹彩滤镜与外部模型锥化变形器。
- 来源：[ae-chromatic-heart-effect/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-chromatic-heart-effect/SKILL.md)

## 98. 螺旋金属格栅与罗马数字时间隧道 · ae-time-tunnel-effect

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D（原始矢量格栅与文字全原生）
- 机制：将镂空方框、中继器格栅与罗马数字三路矢量轮廓挤出为镀铬立体框架，按固定角度递增旋转并沿 Z 轴顺序阵列延伸成穿梭时间隧道。
- 路线：矢量方框、格栅与罗马数字可在 EC 原生构建成单元预合成，复制十余份 3D 图层用表达式递增 Z 深度与 Z 轴旋转角度，配 `ec.stylize.glow` 与 `ec.blur.cameralens` 做轻量近似；实体倒角金属质感交 Blender 阵列渲染。
- 边界：EC 原生 3D 图层缺金属倒角侧厚与有序 Z 阵列复制器。
- 来源：[ae-time-tunnel-effect/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-time-tunnel-effect/SKILL.md)

## 99. 双层折射水晶苹果与贯穿发光丝线 · ae-crystal-apple-effect

- 状态：`reference`｜保真度：`reference`｜原依赖：Element 3D
- 机制：同位叠加两层苹果网格——内层高反光镀铬打底，外层高折射率玻璃以盒式 UV 映射细线裂纹形成通透割裂感，再用多根贯穿极细圆柱施加边缘菲涅尔自发光。
- 路线：高质量水晶双层折射与内部发光丝线应交 Blender Glass BSDF 与发光曲线体渲染；纯 EC 2.5D 近似仅能对透明苹果图叠 `ec.stylize.ccglass`、`ec.distort.displacementmap`、`ec.color.tritone` 与 `ec.stylize.glow`。
- 边界：需苹果 3D 模型与高对比反射图；EC 不支持双层重叠网格的实时内部折射与菲涅尔自发光细柱阵。
- 来源：[ae-crystal-apple-effect/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-crystal-apple-effect/SKILL.md)

## 100. 像素方块 3D 刚体均匀破碎 · ae-mc-shatter-effect

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Physic3D 扩展
- 机制：将组合立方体按均匀方格切分为规则体素碎块，在三维刚体物理引擎中解算碰撞崩塌并导出带烘焙动画的 `.glb` 至高级 3D 合成布光。
- 路线：轻量 2.5D 近似可用 EC 原生 `ec.sim.shatter`（Bricks 模式、适度挤出深度并联动合成相机）；真实体素三维刚体碰撞碎裂应在 Blender 用均匀网格切割配合 Rigid Body 烘焙导出 `.glb` 送入 EC `layer.newModel`。
- 边界：EC 无内置 3D 体积均匀切割与多体碰撞回弹解算器。
- 来源：[ae-mc-shatter-effect/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-mc-shatter-effect/SKILL.md)

## 101. 水下 3D 罗盘与双层夹心气泡 · ae-compass-underwater-bubbles

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D、Trapcode Particular
- 机制：将 3D 罗盘夹在共享同一空间锚点的前后两层上升气泡之间，利用摄像机近远可见深度裁剪把气泡一分为二，使罗盘自然穿行于气泡群内部。
- 路线：在 EC `advanced3D` 用 `layer.newModel` 载入罗盘 `.glb`，前后夹配双层负重力气泡 `ec.sim.ccparticleworld`（或 `ec.sim.foam`）并叠 `ec.color.tritone` 青蓝水下调色即可近似夹心层次。
- 边界：需罗盘模型与透明气泡贴图；EC 粒子不支持模型表面发射与精确世界深度平面裁剪。
- 来源：[ae-compass-underwater-bubbles/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-compass-underwater-bubbles/SKILL.md)

## 102. 3D 悬挂晃动胶片阵列 · ae-hanging-film-effect

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D、Pro Shaders 2（可选）
- 机制：抠透胶片外框后与横杆夹具编组做一维横向阵列复制，为各片施加轻微随机转角与低频摆动噪波，配合金属塑料反光表现悬垂晃动感。
- 路线：在 EC 可用 `ec.key.extract` + `ec.generate.fill` 预处理多组 3D 胶片预合成，配合 `random`/`sin` 轻微摆动表达式、矢量横杆、`ec.generate.cclightsweep` 扫光与 35mm 相机近似。
- 边界：需胶片框、照片与背景素材；原生 3D 平面无塑料侧厚与环境球反射，仅以微错 Z 与扫光模拟。
- 来源：[ae-hanging-film-effect/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-hanging-film-effect/SKILL.md)

## 103. 节点路径变形底片滑行 · ae-film-negative-motion

- 状态：`reference`｜保真度：`reference`｜原依赖：Superluminal Stardust
- 机制：将无缝拼条的胶片贴于高细分 3D 平面并沿点光三维路径实时弯曲滑行，经空间复制节点错位派生多条平行波动的底片带并反射炫彩环境。
- 路线：真三维曲面路径滑行应交 Blender 高细分平面加 Curve/Array 修改器与 HDRI 渲染；纯 EC 伪 3D 仅能用 `ec.stylize.ccrepetile` 配多层不同倾角的 `ec.perspective.cccylinder` 近似。
- 边界：需齿孔底图、照片与环境贴图；EC 缺三维曲线实时网格变形与空间错位复制节点。
- 来源：[ae-film-negative-motion/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-film-negative-motion/SKILL.md)

## 104. 3D 扭曲环绕流动胶卷空间 · ae-oneclick-film-space

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D
- 机制：用无缝平铺长条驱动流动胶卷纹理，映射到高密顶点平面开 Alpha 阈值镂空齿孔，叠加扭曲、弯曲与噪波三种变形器后再做双层环形空间阵列。
- 路线：EC 可保留无缝滚动长条预合成（`ec.stylize.ccrepetile`），再以多层错开半径与三轴倾角的 `ec.perspective.cccylinder`（区分 Inside/Outside 遮挡）配合 3D 相机做环绕近似。
- 边界：需透明胶卷框与照片；`cccylinder` 受限于规则圆柱面，无法产生高密网格自由扭曲和噪波波浪。
- 来源：[ae-oneclick-film-space/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-oneclick-film-space/SKILL.md)

## 105. 7×4 双面逐块翻牌标题 · ae-flip-title-v3

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Cut By Mask 脚本（可选，可纯原生替代）
- 机制：将正反两张同尺寸标题海报等分为 7×4 网格切片并两两配对（背面略向后错位 Z 防深度闪烁并父子挂接正面），逐块独立控制 X 轴 180° 翻转节奏与缓动。
- 路线：EC 可通过 `layer.precompose` 与网格蒙版批量生成 28 对 3D 双面切片（背面 Z 偏 `-2px` 加 `layer.setParent`）实现逐块精调；若追求快捷一键驱动，亦可用 `ec.sim.carddance`（`rows=4`、`columns=7`、配 `backLayer` 与灰度梯度层驱动 X 翻转）近似。
- 边界：需正反两张同尺寸海报；Card Dance 快捷方案不支持对单个切片独立微调缓动曲线。
- 来源：[ae-flip-title-v3/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-flip-title-v3/SKILL.md)

## 106. 多层 3D 面具翻折剥离变脸 · ae-face-morph-effect

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D
- 机制：在标准焦段抑制广角畸变下，将同位堆叠的多层 3D 面具模型开启双面绘制，由动画插值引擎配合弯曲变形把表层逐层掀飞剥离并露出纯白衬底背面与下层新面孔。
- 路线：EC 平面 2.5D 近似可将多份人像蒙版层叠 `ec.distort.ccpageturn`（设纯白背面）或 `ec.transition.cardwipe` 依次翻起；紧贴 3D 面部曲面的多层剥离交 Blender 渲染。
- 边界：需 3D 面具模型与人像贴图；EC 缺三维曲面多层叠加与顺序弯曲掀飞引擎。
- 来源：[ae-face-morph-effect/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-face-morph-effect/SKILL.md)

## 107. 高对比红白黑风格化 3D 酒杯 · ae-stylized-cup-op

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D（RGB 硬阈值原生）
- 机制：组合高分段圆管与锥化圆柱搭出酒杯，内配红酒并给杯壁赋强反光滤色玻璃与高对比环境贴图，外层叠加原生分通道阈值（CC Threshold RGB）将连续光影压平为硬边红白黑三色块。
- 路线：后段三色块压平直通 EC `ec.stylize.ccthresholdrgb` 与 `ec.stylize.posterize`；简化杯体可用 `layer.new3dPrimitive` 或多层 `ec.perspective.cccylinder` 近似，带锥化玻璃折射的完整酒杯由 Blender 渲染明暗序列回 EC 压阈值。
- 边界：EC 3D 原语缺少锥化变形与高对比玻璃折射着色。
- 来源：[ae-stylized-cup-op/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-stylized-cup-op/SKILL.md)

## 108. 双面硬币 3D 刚体掉落堆砌 · ae-coin-drop-op

- 状态：`reference`｜保真度：`reference`｜原依赖：Physic3D 扩展、Element 3D（可选）
- 机制：将双材质槽硬币模型交由 3D 物理扩展连续稳态发射并碰撞堆砌，导入高级 3D 后借模型素材覆盖槽位批量绑定正反面动态合成贴图。
- 路线：在 Blender 构建双材质硬币并用 Rigid Body 烘焙掉落堆叠，导出 `.glb` 进 EC `advanced3D`（`layer.newModel`）布光；纯 EC 2.5D 简化仅能以 `ccparticleworld` 或阻尼弹跳表达式模拟。
- 边界：需硬币正反面图与双槽模型；EC 无 3D 刚体碰撞堆砌及模型多槽动态合成贴图覆写命令。
- 来源：[ae-coin-drop-op/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-coin-drop-op/SKILL.md)

## 109. 实景道路三维幻术螺旋扭曲 · ae-ground-illusion-spiral

- 状态：`reference`｜保真度：`reference`｜原依赖：BR Projection、Element 3D
- 机制：按实景照片相机视角把二维道路投影烘焙至水平地面平面，再将该贴图映射到大面积高细分双面 3D 网格上施加 Twist 扭转，使整条实景街道像丝带般在空中拧转。
- 路线：在 Blender 匹配照片相机并用 `UV Project` 将道路投射到高细分双面平面，挂载 `Simple Deform (Twist)` 渲染回 EC；纯 EC 仅能用 `ec.distort.cornerpin` 与 `ec.distort.meshwarp` 做小幅 2D 变形。
- 边界：需实景道路照片；EC 缺相机投影烘焙脚本与十万面级 3D 平面扭转变形器。
- 来源：[ae-ground-illusion-spiral/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-ground-illusion-spiral/SKILL.md)

## 110. 电光蓝方格地面起伏发光生长 · ae-ground-growth-anim

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D、Deep Glow 2
- 机制：让磨砂黑方块阵与负菲涅尔边缘发光的电光蓝方块阵交错起伏，以定向动画插值错开几何生长与材质点亮的时序，并单独提取自发光通道叠加 Overlay 辉光。
- 路线：EC `advanced3D` 可用小规模 3D 立方体阵列、波浪表达式、双层 `ec.stylize.glow`（`Overlay`）与冷蓝 `ec.color.tint` 近似；高密阵列与分离 Emission 通道渲染交 Blender Geometry Nodes。
- 边界：EC 缺少负菲涅尔边缘发光着色器、几何/材质分时插值及独立照明通道输出。
- 来源：[ae-ground-growth-anim/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-ground-growth-anim/SKILL.md)

## 111. Roto 分层穿插 3D 环绕剑阵 · ae-magic-sword-circle

- 状态：`approximation`｜保真度：`approximation`｜原依赖：Element 3D（Roto 抠像原生）
- 机制：将数十把飞剑沿倾斜圆环排列环绕旋转，用 Roto 抠出实拍前景人物夹在两层同步剑阵之间，借助摄像机近远裁剪面把剑阵一分为二形成环绕前后穿插。
- 路线：EC 可通过 `ec.matte.rotobrush`（或透明立绘）抠出人物夹心，上下两层利用 `advanced3D` 多实例 `layer.newModel`（或 2D 飞剑贴图 3D 图层）按环形表达式的 Z 深度分拆前后半圈实现穿插遮挡。
- 边界：需飞剑模型/PNG 与人物视频/立绘；EC 缺少单层环形批量复制器与按相机近远裁剪面一键劈分前后圈机制。
- 来源：[ae-magic-sword-circle/SKILL.md](https://github.com/MXINGXXX/aftereffects-tutorial-skills/blob/671b6852ab30c63283d8c2b5a16fe73208725348/skills/ae-magic-sword-circle/SKILL.md)
