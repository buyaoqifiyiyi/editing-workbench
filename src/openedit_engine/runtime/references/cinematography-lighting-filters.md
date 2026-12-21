# 影视光影、物理光学滤镜与胶片调色实战指南

本指南将**电影摄影布光法、镜前物理光学扩散滤镜、胶片 Print 色彩科学**收口为前/后期协同的单一参考入口，并直接路由到 `openedit-engine` 可执行代码。衔接 [提示词编译与生图](prompt-compilation-craft.md) 与 [规划](../guides/planning.md)。

---

## 一、核心原则：为什么必须拆成三层（禁止让 AI 一口闷猜滤镜）

风格类视频做不出真电影感，90% 来自两个错误：① 把“低反差/均匀日光/棚拍灰墙”写进电影剧照（直接吃掉光向与立体）；② 把“欧美暗黑重橘青”硬套到日系清透片里，或让静态 `.cube` LUT 去干空间光学散射的活。

| 层级 | 负责的物理现象 | 为什么不能混为一谈 | 唯一执行入口 |
| --- | --- | --- | --- |
| **1. 布光层（前期拍摄/AI 生镜）** | 光源身份与方向（偏光轴 `>=30–45°`）、光比、阴影方向、空气介质、负补光 | 决定画面立体与多镜空间连续性；后期改不动光向 | `openedit prompt-craft compile --lighting <preset> --film-stock <stock> --optical-filter <filter>` |
| **2. 色彩科学层（3D LUT / Lumetri）** | 黑位托起/下压（Toe）、高光滚降（Shoulder）、减法饱和、暗/中/高色分离、肤色隔离 | 逐像素色彩映射，能统一全片影调，但**无法做空间光雾/扩散** | `openedit motion-analyze --make-lut <preset> [--apply-still <img>]` / FilmCraft `GRADING_PRESETS` |
| **3. 空间光学滤镜层（GPU Shader）** | **白柔 `White Mist` 雾光散射**、**黑柔 `Black Pro-Mist` 高光起晕**、`Halation` 红边溢光、MiniDV 3CCD 垂向溢光与色度柔化 | 依赖邻域像素卷积，必须用空间着色器在后期统一施加 | `openedit shader-fx effect` / `openedit shader-fx chain --preset <chain>` |

---

## 二、五大主流电影光影流派对照（选对风格再落笔）

| 流派 / 代表摄影 | 光比与黑位逻辑 | 色彩与暗部关系 | 适用题材与避坑 | `prompt-craft` / `shader-fx` 路由 |
| --- | --- | --- | --- | --- |
| **日系清透空气感**<br>今村圭佑（《余命10年》）/ 岩井俊二 | **`1:2 ~ 1:3`**；主逆光/侧逆光勾发丝与薄雾，弱反射托起面部暗部，黑位抬至 **`3–8 IRE`** 不死黑 | 邻近色域（蓝灰、浅青、奶白、原木），低饱和；仅暗部注微量冷青蓝，**肤色独立暖柔绝不泛青** | 青春/抒情微电影、日常治愈；**严禁硬压欧美死黑重橘青** | `--lighting japanese_backlight_air --film-stock fuji_eterna_250d --optical-filter white_mist_1_4` / LUT `fuji_eterna_air` / Chain `japanese_eterna_air` |
| **单一动机光源**<br>罗杰·狄金斯（Deakins） | 按场景定 **`3:1 ~ 6:1`**；每束光必答得出画内来源（窗/台灯/门缝），**默认禁正面假面光** | 减法负补光（黑旗）拉开前/中/后景三层亮度台阶；跨反打镜头锁死主光方位角与色温 | 悬疑、现实剧情、人物心理戏；禁止多向无理由补光 | `--lighting deakins_motivated_single --film-stock kodak_2383_print` / LUT `kodak_2383_d65` / Chain `kodak_2383_cinema` |
| **港风荧光霓虹**<br>王家卫 / 杜可风 | `4:1 ~ 8:1`；湿面镜面反射与门框遮挡分割空间 | 冷翠绿青荧光暗部对撞克制暖红琥珀霓虹高光 | 都市夜行、重逢错过、情绪张力；控住高光不过曝成死白 | `--lighting hk_fluorescent_neon --film-stock cinestill_800t --optical-filter black_pro_mist_1_4` / LUT `hk_wong_green_amber` / Chain `hk_neon_melancholy` |
| **蓝调时刻 / 明亮阴天** | 无硬投影，蓝调 `9000–11000K` 配远景暖实用灯；阴天 `6500–7500K` 借屋檐/树荫顶部负补光 | 蓝调冷靛配点状暖灯；阴天中性微冷保肤色通透 | 离别、静思、过渡空镜；避免阴天完全无暗层变成平光 | `--lighting blue_hour_melancholy` 或 `overcast_translucent` |
| **千禧复古 MiniDV** | 手持自然光，允许局部高光奶油溢出 | 轻抬青暖底灰、微降横向色度锐度、轻边缘色散与细噪点 | 私人记忆、家庭录像、双媒介叙事对撞；**AI 只出无字原片，OSD 后期叠** | `--film-stock minidv_2004_ccd` / LUT `minidv_2004_ccd` / Chain `vintage_minidv_memory` |
| **东方水墨有限色谱**<br>张艺谋《影》/ SansanYe《缘》 | 冷天光、顶漫射、侧逆轮廓与纱幕透光，配极弱暖点光与轻体积雾 | **非纯黑白**：低饱和墨灰冷调、纸感亮部，仅保留极弱肤色/暖木/朱红生命感（拒亮粉平光） | 新中式古风悲剧、宿命美学大片；**AI 生视频禁烤胶片颗粒（写画面锐利清晰、无胶片颗粒），颗粒与冷沉调色留后期超分后施加** | `--lighting chinese_ink_limited_palette --film-stock red_helium_oriental_ink --optical-filter black_pro_mist_1_8` / LUT `oriental_ink_gotham` / Chain `oriental_ink_cinema` |
| **剧场版暗部动机光**<br>《空之境界》静谧文戏 / 双极高潮 | **`4:1 ~ 12:1`**；每场只留 **1 个强动机光**（门缝/荧光管/打火机），深暗部 **`Y<38 ≥42%`**（夜谈可达 86%），建筑几何框分割主体 | 严格 **2–3 色有限色谱**，偏置留白 `24%–33%`，高光克制不爆死白 | 剧场版 2D 动画、悬疑心理文戏与双极高潮；**禁多向无理由平光/网页 UI 卡片盒** | `--lighting knk_motivated_noir` / `grading.preset: knk_motivated_noir` / LUT `knk_motivated_noir` / Chain `knk_motivated_noir` |

---

## 三、光学扩散滤镜与胶片 Halation 物理差异（别再混叫）

| 滤镜 / 光学现象 | 物理作用区 | 对暗部对比的影响 | 一句话选型 |
| --- | --- | --- | --- |
| **White Mist（白柔 `1/4`）** | 白颗粒同时散射高光与环境光（**Veiling Glare**） | 轻柔托起邻近暗部、微降数码微反差 | 日系逆光、空气感青春、回忆滤镜 |
| **Black Pro-Mist（黑柔 `1/4` / `1/8`）** | 黑颗粒仅散射亮高光点 | **暗部保持通透干净、不发灰** | 夜景灯火、室内实用光、通用高级去数码味 |
| **Glimmerglass（珍珠柔光 `1/4`）** | 珠光微晕扩散 | 几乎不损锐度与暗部反差 | 人像近景、保持毛孔/眼神光清晰 |
| **Halation（胶片光晕）** | 光穿透乳剂经片基背反射回红层 | 仅在极亮像素紧贴暗边处泛暖红橙边 | 钨丝灯泡、车灯、强烈窗边高光 |

---

## 四、时刻/天气光影速查（色温 · 阴影硬度 · 反射色）

- **黎明破晓**：`9000–12000K`（地平线 `5500–7000K`），极软无硬影、暗部大幅托起，冷青蓝带微弱暖粉地平线。
- **明亮阴天**：`6500–7500K`，整空即柔光箱，借建筑/树冠负补光保留立体，灰白配冷灰绿环境反射。
- **黄金时刻**：`2800–4000K`，中偏硬长斜影，暖金橙主光对撞天穹冷蓝紫阴影补色。
- **蓝调时刻**：`9000–11000K`，无直射太阳，饱和靛蓝天光衬暖黄窗灯/路灯。
- **雨天反光**：`7000–8500K`，冷灰蓝底借湿沥青镜面拉出暖霓虹/车灯高光。
- **降雪漫射**：`6000–7000K`，高反照率白面把暗部托得极高，阴影呈清淡冷蓝而非死黑。

---

## 五、LibTV 0 积分光影 Skill 按需路由 & 引擎命令速查

- **LibTV 0 积分免费抽词（`autoGenerate: false`）**：`AI 视频光影提示词`、`光影时刻与天气`、`狄金斯光影方法`、`日系写实蓝调小清新导演`（回本地做三步纯净，禁止照搬私货与否定句）。
- **编译与防矛盾门禁**：`openedit prompt-craft compile --lighting japanese_backlight_air --film-stock fuji_eterna_250d --optical-filter white_mist_1_4`（`lint` 自动拦 2D 动漫泄漏白柔/黑柔词及平光/死黑冲突词）。
- **导出 33³ `.cube` LUT + 静帧直试**：`openedit motion-analyze --make-lut fuji_eterna_air --apply-still in.png --lut-strength 0.85 --out <新目录>`
- **GPU 光学滤镜链（支持静帧 `--max-frames 1` 与视频）**：`openedit shader-fx chain --preset japanese_eterna_air --input in.png --max-frames 1 --out <新目录>`
- **日系后期调色 4 条验收线**：**肤色不青、暗部不死、白墙不蓝、无满屏塑料光晕**。

---

## 六、人像与微电影调色红线（防恐怖片翻车）

- **严禁手搓「背景抽灰 + HSV 选色留红」LUT 套在真人脸上**：人的嘴唇、鼻翼、眼睑与红发同处红色色相带，强行去色留红会把肤色压成惨白僵尸灰、嘴唇鼻孔提成血红口红（`motion_flow.audit_cube_lut` 与 `openedit audit` 的 `lut_skin_qc` 会自动拦截 `zombie_lip_split`、`corpse_desat_skin` 与 `fried_orange_skin`）。
- **必须走工作台验证过的无损调色链路**：优先复用 FilmCraft 内置 `GRADING_PRESETS` 或 `openedit motion-analyze --make-lut <preset>`，挂进 `.fcproj` 的 `clips[].grading`（配合 `look_intensity` 控量），**严禁用 FFmpeg `lut3d` 把未验片的 LUT 破坏性烘焙进素材**。
- **原片已够自然时克制用色**：MJ9 / Seedance 2.6 等高质量原片自带自然 35mm 肤色与冷暖层次时，优先保留原片原色或仅挂轻度 `look_intensity <= 0.35`；定色前必做 **1:1 原片 vs 调色静帧同屏对照**（重点看人脸、嘴唇、鼻翼、高光）。
