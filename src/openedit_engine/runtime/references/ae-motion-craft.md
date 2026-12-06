# AE 动效工艺实战指南：曲线手感、表达式、3D 运镜与反土味合成

本指南基于 B 站 **12 条高分 AE 实战教程**（播放量最高 63.4 万、单条收藏最高 5.2 万，全量提取真实字幕、UP 置顶/课代表笔记与关键演示帧）整理，并将每条 AE 工艺判断映射到 **OpenEdit Engine**（**EffectCraft 0.26.0** + **FilmCraft** + `shader-fx` + `HyperFrames`）可执行参数与实机 1080p 验真基线。

> 证据边界：本页归纳自已登录 B 站会话抓取的 `zh-CN`/`ai-zh` 字幕、章节、UP 置顶评论/高赞笔记及关键帧截图（所列 12 个 BV 与 [运镜转场与节奏卡点](camera-transitions-rhythm.md) 的 15 个 BV 互补无重复），并在本机 EffectCraft 0.26.0 + FilmCraft 0.21.0 完成 5 秒 1080p@30fps 实机编译、透明 ProRes 4444 渲染、`expr.errors == 0`、`ffmpeg -v error -xerror` 全解码与 16 格联系表视觉复核；具体成片连续视听仍须按成片实测核对。

**本次实看学习的 12 条 B 站 AE 教程目录**：
- **曲线手感**：`BV1454y1L7vS`（一寸彩色照，16.3 万播 / 1.3 万藏）、`BV17r4y1F7JA`（我是破美工，11.8 万播 / 7314 藏）、`BV1DB4y1T7kc`（于可音，22.7 万播 / 1.7 万赞）、`BV1mo4y1E75x`（daodaoup，4.0 万播 / 3183 藏）
- **表达式实战**：`BV1TD4y1b7CC`（Ck-design，12.2 万播 / 1.3 万藏）、`BV1XJ411y7Nm`（Ben_Marriott，1.0 万播 / 1702 藏）
- **3D 摄像机运镜**：`BV1Ty4y1K7RK`（Anrays，2.6 万播 / 1689 藏）、`BV1ETPwzcEDo`（半拳抄作业-，1.1 万播 / 1000 藏）
- **文字与形状修剪**：`BV1kf4y147Hp`（设计师深海，63.4 万播 / 5.2 万藏）、`BV13a411A7Xh`（刘改追，17.5 万播 / 1.4 万藏）
- **光感合成与轨道遮罩**：`BV1YyR5YrEPB`（_紙，9.1 万播 / 1.6 万藏，17.7% 极高收藏率）、`BV1Xt421K7e3`（17感课堂，1.8 万播 / 728 藏）

---

## 一、图表编辑器与速度曲线手感

### 1. 速度曲线 vs 数值曲线的选型原则
- **速度时间曲线（Speed Graph）**：Y 轴是像素/秒，**高度代表快慢，手柄只能水平拖动**。路径关键帧没有标量单位，**只能通过速度曲线调节**（`BV1454y1L7vS` 置顶笔记）。
- **数值时间曲线（Value Graph）**：Y 轴是属性本身数值（位移/缩放/旋转），**坡度越陡越快，越平越慢**，适合精细控制过冲（Overshoot）与多维度对比（`BV17r4y1F7JA`、`BV1mo4y1E75x`）。

### 2. 三大基础运动场景铁律（拒绝全程机械匀速）
| 运动场景 | 正确速度曲线 | 反例与原理 |
|---|---|---|
| **元素进场（画外 → 画内）** | **减速曲线（`easeOut` / 后段拉高影响 `75%–88%`）** | 禁先慢后快进场；物体在画外已加速冲入，到落点需像刹车/大臣见皇上一样收住（`BV1mo4y1E75x`、`BV1DB4y1T7kc`） |
| **元素离场（画内 → 画外）** | **加速曲线（`easeIn` / 起点影响 `70%–85%`）** | 禁带着刹车离场；从静止慢慢起步，越出画越快才自然 |
| **场内位移 / 缩放** | **缓入缓出（先慢 → 快 → 慢）** | 符合现实摩擦力；匀速仅用于持续旋转、进度加载或纯透明度渐变（`BV17r4y1F7JA`） |

### 3. 同一路径调出四种情绪质感（`BV1454y1L7vS`）
- **柔软（默认对称缓动）**：峰在正中，柔和自然，适合常规过渡。
- **活泼（左偏尖峰）**：拉高起始段输出影响（`out` 弱/`in` 强或高初始出速），起势轻快有弹跳感。
- **力量感 / 撞击（非零高速撞击）**：物体撞向目标时**到达帧速度绝不归零**，而是在撞击瞬间处于高入速，随后被撞物以**高初速 → 长尾减速**弹开或回弹（`BV1mo4y1E75x`）。
- **滞空感（Apple 发布会风格）**：把中间关键帧推近两端、抬高中间最低速度，形成“快冲 → 空中慢漂悬停（不死停）→ 快收”，既让观众看清主体又保持张力。

### 4. 卡点与调曲线三条防翻车红线
1. **永远不要把中间停顿点的速度贴死到 `0`**：卡点慢放段如果曲线贴死到零，画面会卡顿死停一下，整体流畅性立刻断裂；**最低点保留 `5%–15%` 微速漂移**（`BV1ETPwzcEDo`）。
2. **多关键帧路径必须做连续平滑**：3 个以上位置关键帧直接加缓动会一顿一顿，AE 中需将中间关键帧设为漂浮穿梭时间（Rove Across Time）并用钢笔工具平滑空间切线（`spatial_tangents`）。
3. **先找大方向再微调 + 目的决定幅度**：不要一开始一帧帧微调（容易陷在局部）；先用极端 `influence`（`75–95%`）试出节奏方向再收细（`BV1mo4y1E75x`）。同时牢记**表达信息优先于炫技**：需要观众读字或信息急切时曲线要克制平缓甚至直接硬切，否则陡峭曲线会抢走注意力、显得做作（`BV1DB4y1T7kc`）。

**OpenEdit 映射**：
- EffectCraft 透明叠层在 `layers[].keyframes[].keys[]` 中支持精确 `ease: [{"side": "in"|"out", "speed": <数>, "influence": <0.1..100>}]` 与 `spatial_tangents: {"in": [...], "out": [...], "break": true}`（详见 [原生命令专题](craft-native-cookbook.md)）。
- FilmCraft 主轨片段直接使用 `clips[].camera_motion`（`punch_out`、`slam_in`、`smooth_io`、`hard_out`、`hard_in` 配合非零 `drift: 0.04`）即已内置上述曲线与防死停逻辑（详见 [计划格式](plan-format.md)）。

---

## 二、图层架构、预合成与轨道遮罩

1. **“资产替换合成”与“动画总合成”解耦（`BV1Xt421K7e3`）**：复杂包装先建独立底层预合成仅承载可替换图片/文字（保持干净尺寸），上层总合成负责位移、蒙版与遮罩动画，避免后期换图把关键帧全部推翻。
2. **遮罩与运动主体必须使用同一条速度曲线**：只要画轴、边框或指示条使用了加速/减速曲线，下方用于揭示内容的 **蒙版路径或轨道遮罩（Track Matte）缩放/位移必须同步套用同一曲线**，否则边界必然露馅穿帮（`BV1Xt421K7e3`）。
3. **Alpha Matte vs Luma Matte 精确分工**：
   - 形状裁切、花边贴合底板、窗口扫出文字 → 用 **`alpha`**（Alpha 遮罩）；
   - 水墨晕染、烟雾消散、光影渐显 → 用 **`luma`**（亮度遮罩，白色可见、黑色隐去）。
4. **多图层公共运动绑空对象（`Null`）**：不要给 5 个图层各自重复 K 相同运镜关键帧；建一个 `type: "null"` 控制层统一运动，子层通过 `parent: {"layer": "控制层", "compensate": true}` 继承。
5. **描边/缩放运镜防黑边**：凡涉及大幅缩放、抖动或甩镜的图层，先挂 `ec.stylize.motiontile` 开启镜像边缘（`mirrorEdges: true`），严禁在屏幕边角露出黑边。

**OpenEdit 映射**：
- EffectCraft `layers[]` 原生支持 `type: "null"`、`parent`、`track_matte: {"layer": "...", "kind": "alpha"|"alphaInverted"|"luma"|"lumaInverted"}`、顶点 `masks`（含 `feather`/`expansion` 抑制白边），以及形状层 `trim: true` + `contents/trim/start|end|offset` 实现修剪路径生长（见 [recipes.md](recipes.md) `line_draw`）。

---

## 三、高频表达式实战与安全规范

整理自 `BV1TD4y1b7CC` 与 `BV1XJ411y7Nm`（Ben Marriott），以下写法均已对齐 AE 与 EffectCraft 表达式引擎：

| 高频表达式 / 写法 | 真实用途与参数要点 | 实战避坑提醒 |
|---|---|---|
| `time * N` | 随秒数匀速自增（旋转 `time * 50`、噪波演化 `time * 4`） | 不要把 `time` 直接丢进整数计数器不取整 |
| `value + ...` | **在表达式上叠加手调关键帧控制权**（如 `value + [0, Math.sin(time * 3.2) * 5, 0]`） | 不加 `value` 会锁死原有关键帧与属性数值 |
| `*-1`（乘负一） | 子层反向抵消父层旋转（摩天轮吊篮保持水平） | 直接关联父层 `rotation` 后尾端乘 `*-1` |
| `wiggle(freq, amp)` | 有机晃动；**柔和空气飘动用极低频 `wiggle(0.5, 8)`** | 严禁高频高幅乱抖冒充质感；与刚体晃动区分 |
| `posterizeTime(fps);` | **只对单个属性做低帧率抽帧**（如 12fps 抖动/闪烁叠在 30fps 平滑位移上） | 比整个调整层加抽帧更高级，能保留主运动丝滑度 |
| `loopOut("cycle"\|"pingpong"\|"offset", 0)` | 无限循环；`pingpong` 做往复呼吸，`offset` 做同向累加前进 | **第 2 个参数是回溯关键帧个数（`0`=全部），不是循环次数！**（`BV1TD4y1b7CC` 置顶勘误） |
| `linear(t, tMin, tMax, v1, v2)` | 把滑块/时间/音频振幅安全映射到目标区间 | 对应区间外自动钳位，不会数值飞出界 |
| `Math.floor(...)` | 数字计数器/倒计时取整（配合 `.toFixed(0)`） | 避免用 `Math.round()`，否则 `0.0–0.49s` 会提前跳字造成 0.4 秒首帧偏差 |
| 保持子层缩放 / 保持描边 | 子层缩放 `value / parentScale * 100`；描边抗缩放 `value / length(toComp([0,0]), toComp([0.7071,0.7071])) \|\| 0.001` | 防止父级放大时子图形描边跟着变粗变廉价（`BV1XJ411y7Nm`） |

**OpenEdit 门禁**：
- 在 EffectCraft 中写入 `layers[].expressions` 后，必须调用 `expr.errors` 确认 `count == 0`；需要针对某个节拍点人工精调时，用 `prop.convertExpressionToKeyframes` 烘焙后再改键（见 [原生命令专题](craft-native-cookbook.md)）。

---

## 四、3D 摄像机运镜、文字动效与光感合成「反土味」法则

### 1. 3D 摄像机运镜标准工序（`BV1ETPwzcEDo`、`BV1Ty4y1K7RK`）
1. **先 2D 构图定边界，再开 3D 拉纵深**：先在一个 2D 参考合成摆好前景与背景构图防穿帮；切正式 3D 合成时，**天空/远景云雾保留 2D 不开 3D**，其余图层开 `three_d: true`，按默认相机距离成倍推远背景 Z 轴并按比例放大背景保持视觉尺寸一致。
2. **相机绑双空对象（Null Rig）防轴向打架**：不要把所有 XYZ 旋转和推进全堆在 `Camera` 单层上；用 `CamRigNull` 控制平推/推拉或用双 Null 分开控制“俯仰推进”与“Y 轴环绕”。
3. **双视图 + 钢笔平滑路径**：配合顶视图/侧视图查看摄像机穿行横截面，把拐点拉成顺滑贝塞尔曲线防止折角顿挫；同步开启合成与图层 `motion_blur: true` 消除高速运镜频闪。

### 2. 光感合成与排版防土味七条铁律（`BV1YyR5YrEPB`、`BV1kf4y147Hp`）
1. **画面要压暗，光影反差才立得住**：想做高级光感，第一件事不是疯狂加 Glow，而是**先用 `Multiply`（相乘）副光压暗四周与暗部**，只在主体或主光源侧用 `Screen`/`Add` 局部提亮，形成手电筒聚光层次。
2. **光源方向必须全层统一**：如果主光从右上角打入，那么标题受光侧、人物局部提亮遮罩、暗部重塑阴影、投影方向必须全部顺应同一个光源角度。
3. **背景纹理与装饰压低饱和度，信息可读性永远第一**：装饰水晶、纹理背景用 `ec.color.tint`（类似 `CC Toner`）压成低饱和紫灰/冷灰（混合原色约 `30%`），文字底层若背景复杂必须垫暗底卡片，绝不让花哨底纹抢走文字阅读。
4. **投影（Drop Shadow）必须紧贴，禁浮空大投影**：投影距离过大、太虚会像廉价贴图浮在半空；需要质感时保持小距离、低散射，让文字或元素“镶/贴”在背板上。
5. **人物融入暗背景三步法**：① 曲线整体压暗立绘使其不刺眼发白；② 顺光源方向对受光半身做局部遮罩微提亮；③ 发丝/手臂/衣褶交界手绘高斯模糊暗影（`Multiply`）拉开立体度；锐化仅加轻微 `15–25` 提升清晰度，**严禁拉到 45 以上炸出噪点颗粒**。
6. **文字动效组合克制**：先用 AE/EffectCraft 文字动画器（`text_animators` 错峰位置+透明淡出）或内置预设打底，再叠加微位移或局部双色高亮，避免整句彩虹渐变大粗边。
7. **高频参数忌贪多**：光晕（Glow）中心避开正脸和主信息，阈值调高、强度压低（`0.25–0.60`），保留边缘细腻辉光而非整块糊成白斑。

---

## 五、OpenEdit 实机 1080p 验证基线与避坑实录

本指南已在本地 **EffectCraft 0.26.0 + FilmCraft 0.21.0 + `sfx` + `audio-master`** 完成全链路 1080p@30fps 实机验证（工程与 `ProRes 4444 RGBA` 中间件、`audit` 报告均通过 `ffmpeg -v error -xerror` 全流解码、16 格联系表与逐帧审片检查）：

1. **已实测通过的 5 项联合机制**：
   - **3D 空对象绑骨相机**：`type: "null"`（`three_d: true` + `ease` 非零漂移）+ `type: "camera"`（`twoNode` + `dof: true` + `parent: {"layer": "CamRigNull", "compensate": true}`）联合多层 Z 轴视差（`+180` / `0` / `-20` / `-100`）与 `motion_blur: true`。
   - **Trim Paths 修剪线框 + 克制发光**：`path_vertices` + `trim: true` + `contents/trim/end`（`4 -> 100`，出段 `influence: 88`）+ `ec.stylize.glow`。
   - **Text Animator 错峰字符揭示 + 多色高亮**：`text_animators`（`opacity: 0, position: [0, 44, 0]`）+ `highlights` 区间着重点色 + `styles: ["dropShadow"]`。
   - **同步曲线 Alpha 轨道遮罩**：`SubtitleMatte` 形状层与副标题 `track_matte: {"layer": "SubtitleMatte", "kind": "alpha"}` 配合同一组 `bezier` 入出曲线。
   - **表达式与关键帧安全叠加**：`expressions: {"transform/position": "value + [0, Math.sin(time * 3.2) * 5, 0]"}` 通过 `expr.errors` 核查（`count: 0`）。

2. **实机渲染视觉抽帧抓出的 3 个真坑（已修正验证）**：
   - **`path_vertices` 切忌手写 `position: [0, 0, 0]`**：`shape.newPath` 在 `space: "comp"` 下已按画布像素坐标绘制且层默认锚点在画布中心；额外写 `position: [0, 0, 0]` 会把整个路径向左上角偏移半个画幅！**正确做法是省略 `position`**（如需 3D Z 轴仅保留默认位置或用 `anchor` 对齐）。
   - **`ec.stylize.glow` 真实参数名**：必须传 `based`、`threshold`、`radius`、`intensity`（切勿猜写成 `glowIntensity`/`glowThreshold`，否则会触发 `prop.set` 回滚报错）。
   - **消除片头滞留 `head_freeze`**：暗底叠加层若前 `0.3s` 才缓慢淡入，会被 `audit` 判定首帧静态滞留与 `flat_frames`；把线条生长与底板入场直接从 `t=0.0s` 起势、主标题 `t=0.15s` 接力，实机联系表首尾均顺滑无冻屏。

### AE 工艺 → OpenEdit 纯开源可执行对照表（含诚实边界）

| AE 原生/教程手法 | OpenEdit 可复用实现路径 | 已知边界（不强求 1:1 假装） |
|---|---|---|
| 图表编辑器速度/数值曲线 | EffectCraft `keys.setEase`（`speed` + `influence`）& `spatial_tangents`；FilmCraft `camera_motion` / `speed_curve` | 没有 GUI 实时 60fps 手柄拖拽手感，需靠极值试样 + `review_sheets` 12fps 逐帧看动作弧度 |
| 表达式（`time`/`+value`/`wiggle`/`loopOut`/`posterizeTime`/`linear`） | EffectCraft `expressions` + `expr.errors` 零错检查 + `prop.convertExpressionToKeyframes` | 运行时仅覆盖 EffectCraft 支持的 AE JS 子集；复杂第三方脚本 UI 面板不可直接加载 |
| 3D 图层 + 摄像机 + 景深 + 空对象绑骨 | EffectCraft `three_d: true` + `type: "camera"` + `type: "null"` + `parent` + `focus_target` + `motion_blur` | 属于 2.5D 卡片空间透视，复杂真实 3D 模型/流体场景走 `colab-3d`（Blender） |
| 轨道遮罩（Alpha/Luma Matte）与 Trim Paths | EffectCraft `track_matte` + `masks` + `trim: true`（`contents/trim/*`）或 `line_draw` 配方 | 不能直接读取闭源 `.aep` 二进制工程；需按图层/脚本结构重写为 `.ecproj` 或计划 JSON |
| Deep Glow / CC Light Sweep / 光感合成 / 毛边 | `shader-fx`（`deep_glow` / `light_sweep` / `lens_flare` / `roughen_edges` / `mirror_tile`）+ `ec.stylize.glow` + `blend_mode`（`Screen`/`Add`/`Multiply`） | 闭源 `.aex`（如 Particular 大规模 3D 粒子、Element 3D、Saber、Optical Flares 原插件）无法直接挂载 |
| 文字动画器 / 平面 MG 排版 | EffectCraft `text_animators` / `text_preset` / 22 套配方；HyperFrames 14 套配方 + 448+ Catalog 组件 | 极复杂的逐帧手绘变形仍需外部绘帧或 `mesh-avatar`（正面/微侧立绘 Live2D）承接 |
