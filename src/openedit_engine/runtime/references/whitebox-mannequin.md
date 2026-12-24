# 3D 白模动作母版与白盒预演指南（`openedit whitebox`）

吸收 [`gnipbao/video-to-mannequin`](https://github.com/gnipbao/video-to-mannequin)（MIT）与 [`alchaincyf/seedance-skill`](https://github.com/alchaincyf/seedance-skill)（MIT）并固化为纯离线可执行命令，对应两条产线：

| 场景 | 产线与命令链路 | 适用边界 |
|---|---|---|
| **已有实拍原片 → 3D 白模动作母版** | `whitebox analyze`（拆镜 + `<1.5s` 短镜自动分流）→ `mannequin-prompt` → Flow/`i2v` 转绘 → `assemble`（提速拼回 + 无损回贴原声 + 左右对比） | 需要 1:1 锁定真实动作、手势交互、遮挡关系与运镜呼吸感 |
| **无实拍原片 / 单张照片反解 → `scene.json` 白盒预演** | （单图先 `photo-grid`）→ `scaffold` / 手写 `scene.json` → `probe`（**0 红灯门禁**）→ `render`（纯离线 WebGL + HyperFrames）→ `prompt` | 需要确定性机位、景别、站位轨迹与精确硬切时间点；纯特写/微距/无直线参照的自然景观不做照片反解，复杂交互改走实拍转绘或参考图 |

---

## 一、可执行命令速查

| 子命令 | 作用 |
|---|---|
| `openedit whitebox analyze --input <原片> --out <dir> [--short-shot-threshold 1.5 --extract-clips]` | 探测比例与 `ceil(duration)`、PySceneDetect/FFmpeg 自动拆镜、把 `<1.5s` 短镜标为 `keyframe_i2v` 并抽每镜首/中/尾 PNG 与总览拼图 |
| `openedit whitebox mannequin-prompt --stage stage1\|stage2 --preset blank_joint\|single_clay\|multi_redwhite\|multi_white` | 生成去粉红大象污染的阶段 1（转白模/红白模）或阶段 2（白模二创换人换景）提示词，附带 `ceil` 尾帧保持、防多余人影与 `prompt_guard` 自检 |
| `openedit whitebox assemble --clips ... --source <原片> [--durations ... --compare --contact-sheet] --out <dir>` | 按原镜时长精准提速拼接、无损/AAC 回贴原声、严格全解码，并生成左右同步对照视频与 4×4 拼图 |
| `openedit whitebox photo-grid --input <图> --out <网格图>` | 叠加 10×10 刻度网格 + 三分线 + Hough 斜线参考（支持中文路径） |
| `openedit whitebox scaffold --template multicam\|topdown_formation\|photo_corridor --out <scene.json>` | 生成通过 0 红灯体检的 `scene.json` 起手样板 |
| `openedit whitebox probe --scene <scene.json>` | **渲染前纯数学几何体检**：拦截主体出画、占比过小且静止、配角首尾帧缺失/画面重叠、相机穿模/低地洞、死时间与俯拍队形裁切 |
| `openedit whitebox render --scene <scene.json> --mode build\|preview\|video --out <dir>` | 编译 100% 离线 WebGL 确定性工程（零外链、`preserveDrawingBuffer: true`），经 HyperFrames 抽帧验构图或渲染 MP4 并幂等修复 `f0` 首帧未结算 |
| `openedit whitebox prompt --scene <scene.json> --platform seedance\|flow` | 从 `scene.json` 几何实测景别、焦段、距离、俯角与切点，生成与白模严格对齐的「继承/不继承」提示词与 6 要素参考图提示词 |

---

## 二、无法代码化的审美、提示词与平台边界

1. **白模样式两档选型**：
   - `blank_joint`（默认）：无性别、无五官纯光滑蛋形头、清晰球关节人偶——最干净，下游二次控制不受人物身材/表情偏置；
   - `single_clay` / `multi_redwhite` / `multi_white`：当下游二创必须继承原片女性/男性身形曲线、眼神视线与 C 位主角防串人时启用；写实比例须配「合身收腰圆领短袖 T 恤 + 修身全长长裤」避免审核误判裸露，睁眼须正向写「白色眼白 + 深灰黑瞳孔虹膜」避免闭眼/死鱼眼。
2. **Google Flow 实操红线**：
   - 提交视频转绘前必开启 **「返回无声视频（return-silent-videos）」**（避开 99% 音频合成报错），音轨留在本地用 `assemble` 回贴；
   - `<1.5s` 结尾短镜极易被长视频编辑吞镜或幻觉多人物，按 `analyze` 分流改抽干净白膜首尾帧走 `gflow video --initial-frame ... --end-frame ...`（`omni-1.2-flash`），再回 `assemble` 提速拼回；
   - 高频浏览器自动化点击易撞「异常活动」风控，多轮参考视频建议人工节拍提交或控制队列频率。
3. **白盒预演四条铁律**：
   - **定向引用必填两半**：每个参考素材必须同时写明**「继承什么」与「不继承什么」**（白模只交运镜/轨迹/切点，不交材质光影；参考图只交材质光影，不交构图站位）；
   - **`zoom` ≠ `dolly`**：`zoom` 机位不动只变焦（透视冻结），`dolly` 机位真实前推/后拉（透视改变）；
   - **防颜色泄漏与防黑边**：除主角（`hero` 红色）与必要第二主体（`second` 蓝色）外，人群/环境一律灰白系（实证蓝色人群白模会导致成片长出蓝面罩）；参考图禁写 `anamorphic` /「变形宽银幕」防画出黑边；
   - **照片反解四步读数**：`photo-grid` 叠网格后禁止肉眼盲估——读墙脚/天花板延长线灭点 `y`（`=0.5` 水平、`<0.5` 上仰、`>0.5` 俯视）→ 地平线穿 standing 人体部位即相机高度 → 用人 `1.7m`/门 `2.1m`/车高 `1.5m` 换算尺寸 → `render --mode preview` 2–3 轮并排收敛后，再加主体 `path` 与运镜（主体必须有位移或相机必须有运动，避免死时间）。
4. **`f0` 首帧与抽帧必看**：`probe` 0 红灯只保几何不保审美；渲染 `video` 后必须目视 `contact_sheet.jpg` 确认人物正反朝向（人形带前向鼻锥与胸标）、切点切换与无地面洞。

---

## 三、MIT 上游溯源与改写记录

| 上游仓库 | 协议 | 吸收组件与本地演化 |
|---|---|---|
| [`gnipbao/video-to-mannequin`](https://github.com/gnipbao/video-to-mannequin) | MIT | 吸收两阶段白模/红白模规范、`ceil` 时长规则、防审核着装与睁眼对比写法、FFmpeg 无损合轨思路；新增 PySceneDetect/FFmpeg 自动拆镜、`<1.5s` 短镜 `i2v` 分流、`blank_joint` 无性别无五官默认档及 `prompt_guard` 去粉红大象污染 |
| [`alchaincyf/seedance-skill`](https://github.com/alchaincyf/seedance-skill) | MIT | 吸收 `scene.json` 唯一真源、11 种纯数学相机 `solver`、`probe` 渲染前体检、`make_prompt` 实测几何编译、`photo_grid`（补齐 Windows 中文路径兼容）、`f0` 幂等修复；渲染器重写为 **0 外链 100% 离线 WebGL1 + 平面接触阴影 + `preserveDrawingBuffer: true`**，无缝对接 HyperFrames `0.10.67` |
