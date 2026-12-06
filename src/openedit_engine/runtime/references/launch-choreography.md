# 商业发布片编排、Magic UI 移植与单点动效映射

本指南整合三项开源动效实践，全部收敛到本机 **OpenEdit Engine（HyperFrames + EffectCraft + FilmCraft + shader-fx）** 纯离线执行路径：

1. **商业发布片镜头编排**（来源：[`heygen-com/hyperframes-launches`](https://github.com/heygen-com/hyperframes-launches)，Apache-2.0）；
2. **Magic UI 动效组件移植思路**（来源：[`magicuidesign/magicui`](https://github.com/magicuidesign/magicui)，MIT）；
3. **单点动效与迪士尼 12 原则工程映射**（Clean-room 方法论总结）。

---

## 一、商业发布片编排语法（源自 HyperFrames Launches, Apache-2.0）

制作 30–60 秒产品发布片、SaaS/AI 演示片时，按以下四条语法组织 `STORYBOARD` 与 `overlays[].html`：

1. **每幕必有“持续运动路线”（No Dead Time）**：
   - 任何镜头都明确归属一条驱动路线：**光标驱动交互**（Cursor-led Action）→ **共享元素形变**（Shared-Element Morph）→ **有意图的相机推进**（Camera with Intent）。
2. **两类高频共享元素形变（Shared-Element Morph）**：
   - **入口控件变输入框**：居中大号 CTA/Logo 按钮点击后原地无缝扩成完整提示词卡片（文字微溶、卡片外壳撑开），同时背景色调与幽灵底纹随输入关键词实时响应（Live-reacting Canvas）。
   - **画中播放器撑满全屏**：产品界面内的视频播到约 `50%` 时，界面外壳退隐，播放框平滑放大接管为 `100%` 全幅画面（底边仅保留极细进度条），播放结束定格落版后再由上层 UI 浮出收口。
3. **“截断曲线”转场接缝（Cut-the-Curve Seam）**：
   - 切镜不留在静止尾帧：上一镜的文字或窗口在高速滑出中段直接切入下一镜的滑入中段（两镜运动方向与速率连续），避免“停住 → 等半拍 → 再动”的 PPT 顿挫感。
4. **克制的“句末定格呼吸”（0.35–0.45s Stillness）**：
   - 当流式输出一句核心主张（如 `"Building it now…"`）刚刚收尾时，允许留 `0.35–0.45s` 纯净静止停顿让观众读完，再以 Cut-the-Curve 切入高密度 UI 演示。

> 上游 [`heygen-com/hyperframes-launches`](https://github.com/heygen-com/hyperframes-launches)（Apache-2.0）包含 `HF-heygen-stripe`、`claude-design-send-hyperframes-launch`、`figma-launch`、`pr-to-video-launch`、`timeline-launch` 等完整多场景 HyperFrames HTML 源码与 `STORYBOARD.md`，编写自定义 `overlays[].html` 时可直接借鉴其 `compositions/` 分场景架构与节奏表。

---

## 二、Magic UI（MIT）到纯离线 HyperFrames 的移植规则

不必为视频引入 React / Next.js / Tailwind 运行时；直接把 Magic UI 的视觉原语写成标准 HTML/SVG/CSS + 本地 `vendor/gsap.min.js`：

| Magic UI 组件 | 引擎直接替代配方 / 移植写法 | 适用画面 |
|---|---|---|
| **Bento Grid + Animated Beam + Border Beam** | 直接调用内置配方 **`magic_bento_beam`** | AI 工作流拓扑、系统架构连接、多节点流向主控中心 |
| **Number Ticker** | `kpi_counter_banner` / `kpi_bar_chart` | 战报数据、增长指标滚字 |
| **Safari / Terminal / iPhone Frame** | `ui_flow_stage`（传入活视频 `video`）或 `hyperframes-catalog` 搜索 `browser-device-stage` | SaaS 界面实操演示、CLI 命令流展示 |
| **Text Reveal / Word Pull Up / Blur Fade** | `kinetic_ui_title`（`blur_scale_y` / `clip_wipe` / `spring_card`） | 章节标题、核心卖点逐词错峰入场 |

---

## 三、单点高频动效与迪士尼 12 原则工程映射

将动画基本原则直接落到本机可执行参数，不手搓无序随机漂移：

- **高频单点动效配方**：
  - **摆动聚光灯揭示** → HyperFrames 内置 **`spotlight_reveal`**（顶部灯头阻尼摆动扫光 + 地面光斑偏移 + 标题辉光渐亮）；
  - **金融 K 线蜡烛图** → HyperFrames 内置 **`candlestick_chart`**（逐根 OHLC 蜡烛生长 + 3 期均线描边 + 实时价格跳数 + 拐点弹性气泡标注）；
  - **黑白转彩色聚焦** → `openedit shader-fx transition --preset luma_highlight` 或 `duotone_grade`（从去色高反差平滑过渡到全彩主体）；
  - **极速推拉 / 鱼眼冲击转场** → EffectCraft **`velocity_cut`** / **`whip_transition`** / **`impact_punch`**；
  - **其他 448+ 块与组件**（如 CRT 扫描线、代码 Diff、聊天对话、粒子光效、3D 舞台等）→ 先运行 `openedit hyperframes-catalog --query "<英文关键词>"` 检索安装，再进自定义 `overlays[].html`。
- **迪士尼动效核心参数纪律**：
  - **预备（Anticipation）**：主体弹出前先给 `60–90ms` 反向微缩/微撤（如 `scale 1 → 0.94 → 1.04 → 1.0`）；
  - **跟随与错峰（Follow-through & Overlap）**：同组标签、标题、副标题错峰 `30–60ms` 入场，不齐步僵直出现；
  - **挤压与拉伸（Squash & Stretch）**：仅在弹性碰撞/落位瞬间施加 ≤8% 的面积守恒形变，禁止全程果冻抖动。
