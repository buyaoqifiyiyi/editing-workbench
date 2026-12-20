# 2026 市面全片型 × 主流模型 AIGC 商业工作流与防死板实战手册

本手册解决“把短剧逐镜锁关键帧（`I2V`）硬套到化妆品/产品宣传片导致画面僵硬死板”的问题，统一打通 **5 种生成模式边界 × 4 大工作流范式 × 市面 10 大片型路由 × 2026 主流视频/生图/开源模型选型**，代码化路由与防死板预检入口见 `openedit prompt-craft route / list / lint`。

---

## 一、核心分水岭：五种生成模式边界与“防死板”原则

AI 视频之所以会“像动图 PPT 一样死板”，根源在于**把“锁构图的分镜首帧 `I2V`”当成了默认起点**。`I2V` 强制第 0 帧像素几何与静帧 100% 绑定，模型为保原图只敢做微幅晃动或机械假推拉；而 2026 年商业 AIGC 已转向**按镜头职责拆解模式**：

| 生成模式 | 锁定对象 | 释放维度 | 适用场景与商业红线 |
|---|---|---|---|
| **纯文生 `T2V`** | 物理法则与运镜语言 | **全部构图、流体、惯性与大动态** | 化妆品精华液滴落、水花飞溅、粉雾飘散、汽车追拍、情绪空镜；**禁传任何首帧静图** |
| **资产参考 `R2V`**（Flow `Ingredients` / Seedance `@Image` / Kling `Elements` / HappyWan `reference`） | **产品外观、人物脸谱、品牌色调** | **机位、景别、动作轨迹与环境光影** | **产品片主力模式**：只传产品净图/模特定妆图（`图管长什么样，文管怎么动与怎么拍`），不画单镜分镜首帧 |
| **首尾帧 `I2V`**（Flow `Frames to Video` / `tail_chain`） | **起点像素 + 终点像素** | 中间有限插值过渡 | **仅两类场景使用**：① 短剧/漫剧同场连续叙事防变脸跳光；② 密集中文包装特写与片尾 Hero 定版 |
| **视频驱动/局部重绘 `V2V`** | 动作节奏、姿态或原片机位 | 皮肤纹理、产品替换、光影时段 | Kling `Motion Control`、Runway `Aleph`/`Act-Two`、Wan `2.7`、`Wan 2.2+VACE`、`openedit whitebox` |
| **原生多镜 `Multi-Shot`** | 单次 8–30s 多切段剧本与声场 | 自动正反打与镜头调度 | `Veo 3.1`（时间戳分段）、`Seedance 2.5`（30s 整数秒）、`Kling 3.0`（6 切导演模式）、`Wan 2.6` |

### 参考资产双路线铁律：`asset_modular`（纯资产模块化）vs `keyframe_anchored`（单关键帧驱动）

| 路线（`--reference-strategy`） | 输入资产组合（严守单素材单职责） | 适用场景 | 严禁红线 |
|---|---|---|---|
| **路线 A · `asset_modular`**<br>（纯资产模块化 R2V） | ① **角色多视图设定板**（仅 `Seedance 2.5/2.6`、`HappyWan`、`MAGI-2` 且必带“不继承边框/灰底/平光”声明）或**独立单视角**（`ref_<name>_front/3q/back.png`，`Veo/Flow/Kling/I2V` 强制）<br>② **纯净无人环境空景**（`env_<scene>.png`）<br>③ **独立道具/产品净图**（`prop_<item>.png`） | 同场景多机位切换、12–30s 连续多镜、需要自由调度与跨镜复用资产 | 九宫格分镜板禁直喂（须先拆帧）；`Veo/Flow/Kling/I2V` 禁拼版三视图直喂；进逆光/暗调空景必声明“受环境空景主光照明，舍弃参考图棚拍平光” |
| **路线 B · `keyframe_anchored`**<br>（单关键帧精控驱动） | 前期用多资产合成的 **1 张高精电影关键帧**（`look_*` / `keyframe_*`） | 强光影名场面、精确构图特写、同场尾帧接力、密字定版与片尾 Hero | 视频阶段**只喂单张关键帧**，禁止再塞同角度角色定妆照（仅背影转正脸时显式加 `--back-to-front-reveal` 补正面图） |

- **严禁脏混搭（防双表/服饰重影）**：将“带人物的场景关键帧”与“同角色定妆照”混喂给 R2V，模型会合并两张图中冲突的左右腕饰品、衣褶与光向。`openedit prompt-craft lint` 已代码级拦截该碰撞、拼版三视图与棚拍平光污染。
- **严禁物理摄影器材词入画**：视频提示词禁写“三脚架 / `tripod` / 滑轨 / 稳定器 / `gimbal`”（除非明确拍片场幕后），否则模型会把三脚架直接画进画面；统一改写为光学行为（`固定机位` / `平稳前推` / `locked-off static frame`）。
- **Seedance 2.5 长段多切与画质防糊守则（实测《缘》工作流沉淀）**：
  1. **20–30s 打包多切**：按幕打包 `20–30s`（如 `Seedance 2.5` 按条同价档），单段塞入 `4–10` 镜连续剧本，人物、服饰、光影与音色一致性远高于碎拍 `6–8s` 单镜；
  2. **精简高清参考图**：**低清/模糊的场景图会拉脏 `720P` 成片**，非跨幕强锚定空间可纯文字描述，仅保留高清（建议 `2K+`）角色图与核心空间板；
  3. **禁烤胶片颗粒**：AI 生视频提示词写 `画面锐利清晰、无胶片颗粒`（`prompt-craft lint` 已自动预警），降噪/锐化/超分（`SeedVR2` / `Topaz prob4`）及统一低饱和冷调 LUT（如 `oriental_ink_gotham` / `oriental_ink_cinema`）留后期施加，回忆段再单叠轻柔光；
  4. **外科局部修复**：尾段崩了切片续写，构图好内容错抽单帧重跑，**读错单字但音色极佳**时喂原片要求改词保音色、后期仅抽音频轨回贴。

---

## 二、四大 AIGC 范式 × 市面 10 大主流片型全覆盖矩阵

可执行路由入口：`openedit prompt-craft route --genre <片型> [--shot-role <镜头角色>]`

| 工作流范式 | 适用片型（`genre`） | 模式配比参考 | 主力视频 / 生图模型 | 核心铁律与防死板红线 |
|---|---|---|---|---|
| **1. 动势优先流**<br>`motion_first` | **美妆化妆品** `beauty_cosmetics`<br>**餐饮酒水** `food_beverage`<br>**汽车出行** `automotive_brand` | `T2V` 40–50%<br>`R2V` 35–45%<br>`I2V/3D` 10–15% | 视频：`Veo 3.1`、`Seedance 2.5`、`Kling 4.0/3.0`、`HappyWan`、`Runway Gen-4.5`<br>生图：`Seedream 5.5`、`Qwen Image 3.0`、`Nano3` | **禁止逐镜画分镜首帧再跑 `I2V`**；感官流体与空镜全走 `T2V`；产品互动走资产 `R2V`；仅密字瓶身与片尾 Hero 定版用 2K `I2V`/3D 或亚像素缓推；汽车高速追拍禁用静态车图拉 `I2V` 防轮毂滑步 |
| **2. 精准混合流**<br>`hybrid_precision` | **3C 硬件/UI** `hardware_3c`<br>**时尚奢品/婚纱** `fashion_luxury`<br>**企业宣传片** `corporate_promo` | `3D/实拍/R2V` 45–55%<br>`T2V` 20–25%<br>`HyperFrames/后期` 20–35% | 视频：`Veo 3.1`、`Luma Ray 3`、`Runway Gen-4.5/Aleph`、`HappyWan`<br>生图：`FLUX.2`、`Seedream 5.5`、`Midjourney v8.2` | 3C 结构爆炸走 `matting` + `colab-3d`/`blender render-glb` + 共用棚拍 HDRI；穿镜/倒影/分身严禁 AI 抽卡，交 `MatAnyone 2` + `EffectCraft`/`shader-fx`；企业实景保留真实门头/产线不造假；禁止均速卡片平铺 |
| **3. 连续叙事流**<br>`continuity_first` | **竖屏微短剧** `short_drama`<br>**AI 漫剧/2D·3D剧** `ai_comic_drama` | `I2V/尾帧接力` 55–70%<br>`R2V/Multi-Shot` 20–35%<br>`T2V` 10% | 视频：`Seedance 2.5`、`Vidu Q3/Q4`、`Kling 4.5/3.0`、`HappyWan`、`Hailuo 2.3/H3`<br>生图：`Nano3`、`Niji 8`、`Seedream 5.5` | 必建 `cast-bible.json`（含群演 `ref_*.jpg` 与时代服装转译）；同场连续镜强制 `start_frame_from` / `tail_chain`；短剧前 3s 强钩子、声画错位与 `>=0.8s` 谷底静默；2D 动漫禁写实拍光学词，3D 禁写写实词；复杂打斗先走 `whitebox` 白模 |
| **4. 表演节奏流**<br>`performance_driven` | **电商 UGC 带货** `ecommerce_ugc`<br>**知识口播/MV/预告** `explainer_mv_trailer` | `数字人/实拍/V2V` 45–50%<br>`R2V/拼贴` 25–30%<br>`T2V` 20–25% | 视频：`OmniHuman 1.5`、`PixVerse V7`、`Kling Motion Control`、`Veo 3.1`、`Seedance 2.5`<br>生图：`Seedream 5.5`、`Nano3`、`Qwen Image 3.0` | UGC 保留真实肤质纹理、自然气口与手持微晃，禁塑料磨皮；产品款/背景测品用 `V2V`（`Aleph`/`Wan 2.7`/`VACE`）快换；MV 靠 `PixVerse V7`+`music-structure` 踩拍；科普抽象概念走 `collage-broll` 或 `Manim`/`HyperFrames` |

---

## 三、2026 主流视频、生图与开源自托管生态选型表

### 1. 主流视频生成模型（实测渠道与提示词分工）

| 模型家族 | 核心定位与 2026 关键能力 | 原生音画 / 参考上限 | 适用渠道与避坑 |
|---|---|---|---|
| **Google Veo 3.1** | 写实流体物理、空间音频、4K 放大；明确区分 **`Ingredients to Video`**（资产参考）与 **`Frames to Video`**（首尾过渡） | 共享潜空间音画一体；3 张资产图；4/6/8s | Google Flow 网页满血 / `gflow`（`veo-lite`/`omni-1.2`；**`veo-fast`/`veo-quality`/`omni-flash` 已于 2026-12-07 停用**）；对白严格守 4/6/8s 词数预算 |
| **Google Flow Omni 1.2 Flash** | 五要素声明式长句、多轮对话局部改片、原生音画一体与 3–15s 灵活时长 | `<=7` 项参考（本地 `video edit` `<=5`）；`end_frame` 硬上限 `10s` | Google Flow / `gflow`（`omni-1.2-flash`）；无负向框；单镜必写 `no cuts` 防自动切镜；拒用于 `video chain` |
| **ByteDance Seedance 2.6 / 2.5** | 商业与短剧全模态旗舰；**2.6 原生 4K 10-bit 24fps**、10+ 语种口型、精准局部编辑；`@Image`/`@Video`/`@Audio` 映射 | 原生 `{对白}`/`<音效>`/`(BGM)` 同步；4–30s 整数秒 | LibTV（`star-video2.6` / `2.6-flash` / `2.5` / `2.5-draft`）；**2.6 无 480p**（试样走 `2.5-draft`/`2.6-flash`）；引语后禁重复原文防烧录字幕 |
| **Kling 4.5 / 4.0 / O3 / Motion Control** | `4.0` 3–30s 4K（11000 字）；`4.5 Preview` 3–45s 动漫表演（22000 字）；`O3` 多镜编辑（2000 字）；`3.0 动作迁移`（2000 字，`characterOrientation=video|image`） | O3/2.6+ 原生音画；动作迁移 1 图 + 1 视频 | LibTV（`kling-v4` / `kling-v4-5` / `kling-v3-omni` / `kling-v3-motion-control`）；单镜限 1 主动作 + 1 运镜轴 |
| **Alibaba Wan 2.6 / 2.7 / 3.0 & HappyWan** | **Wan 2.6** 15s 多机位 + `Starring`；**Wan 2.7** 原位改片；**Wan 3.0** 全模态；**HappyWan**（`Wan × HappyHorse`）2–45s 四段式长剧 / 25000 字 | `Wan 2.5+` 与 `HappyWan` 支持同期音画；`HappyWan` 首尾帧与参考图互斥 | LibTV（`wanxiang-v2-6` / `wanx2.7-video` / `wanx3.0` / `happywan`）；`HappyWan` 无独立负向框、15–45s 必加时间戳或一镜到底锁、`21:9` 留足 `headroom` |
| **Vidu Q3 Pro / Q4 Preview** | 强主体一致性与高戏剧张力微表情，Q4 支持多语种对白与 **2K/4K 直出** | 多主体参考 + 多语种音画对白 | LibTV（`viduq3-pro` / `vidu-q4`）；微短剧与情感反打主力 |
| **MiniMax Hailuo 2.3 / H3** | 微表情细腻、多风格（水墨/CG/动漫）适应与高性价比试作；H3 支持多模态参考（`<=12` 项）与显式 J/L-cut | H3 支持多参、2 图首尾不自动切镜 | LibTV（`MiniMax-Hailuo-2.3` / `MiniMax-Hailuo-H3`）；使用官方三段式并结尾写 `非叙事性音乐：N/A` |
| **Runway Gen-4.5 / Aleph / Act-Two** | **Gen-4.5** 写实惯性与 HDR/ACEScg；**Aleph** 视频原位换品/重打光/去路人；**Act-Two** 角色演技迁移 | 平台/API 生态联动 | 商业 VFX、汽车大片与成片改光/换品；**官方禁写负向词** |
| **Luma Ray 3 / 3.2** | 推理驱动自检、Draft→HiFi 流程、**10/12/16-bit ACES EXR HDR** 与帧上手绘轨迹标注 | 原生帧标注轨迹控制 | 高定工业广告与精控运镜；同样不堆负向词 |
| **PixVerse V7 & OmniHuman 1.5** | **PixVerse V7** 运镜贴合音乐节奏（MV/踩点）；**OmniHuman 1.5** 多模态数字人口播 | 音乐节拍控制 / 音频驱动口播 | LibTV（`pixverse-v7` / `omnihuman-1.5`）；OmniHuman 须显式锚定真实皮肤肌理 |
| **OpenAI Sora 2（已停服）** | 仅保留历史 Prompt 编译器兼容 | — | **2026-04 停 App / 2026-09 停 API**，新片严禁再选型 |

### 2. 主流生图母版与开源自托管栈（ComfyUI / Colab）

- **生图模型分工**：
  - **高字准中文包装 / 海报排版**：**`Qwen Image 3.0`**（复杂版面与中英日文字最佳）与 **`Seedream 5.5`**（写实商业棚拍 + 原生透明背景）。
  - **多参考工业写实 / 精准品牌色**：**`FLUX.2` / `Genesis F.3`**（最多 10 图参考、支持 Hex 色值，**禁用负向词**）。
  - **快速迭代 / 14 图融合 / 透明拆层 & 分层 SVG**：**`Nano Banana 3`**（Google Flow 网页满血主力）。
  - **时尚情绪 / 动漫多格**：**`Midjourney v7/v8.2` & `Niji 8`**（配 `--style raw`、`--oref`/`--sref`）。
- **开源自托管视频管线（ComfyUI + 云端 GPU）**：
  - **`Wan 2.2 + Wan-VACE`（Apache-2.0）**：配合 `ComfyUI-WanVideoWrapper` / `DiffSynth-Studio` 做局部重绘、产品/角色替换、IC-LoRA 重打光与 `FLF2V` 首尾帧控制。
  - **`LTX-2`**：开源原生音画同步与深度/姿态多模态低延迟试片。
  - **`HunyuanVideo 1.5`（8.3B）**：消费级 ~14GB 显存可跑的中英双语 T2V/I2V 开源底座。

---

## 四、“先保动势、后锁产品/修字”商业逆向工艺

做化妆品/饮品/3C 商业片时，不要为了保护包装文字而在第 0 步用静帧把全片动态锁死；应反过来用**动势优先三步救字法**：

1. **先放开动态出片**：流体/环境空镜走 **`T2V`**，模特涂抹/手持/扫光走 **资产 `R2V`**（只喂干净产品图与模特图）。
2. **仅 1–2 个定版镜用强锁**：需要一字不差读清中文小字的主展示镜，单独走 **2K 母版（`Seedream 5.5` / `Qwen Image 3.0` + `1:1` 裁切核字）+ 微幅 `I2V` / `PIL` 浮点亚像素缓推 / `Blender 3D` 转盘**。
3. **动态镜出现轻微文字漂移时做“局部手术”而非返工静帧**：
   - 云端视频局部改绘：用 `Wan 2.7` / `Runway Aleph` / `Wan-VACE` 仅重绘局部文字或替换包装；
   - 本机工作台精准回贴：用 `openedit sam2`（点/框锁定瓶身出 `foreground.mov` + `tracking.json`）配合 `tracking-apply` / `EffectCraft` / `Blender` 贴回真实高清标签或 3D 瓶身，再用 `openedit colab-sr` 统一超分出片。

---

## 五、可执行 CLI 与防死板自动门禁

```powershell
# 1. 按片型与镜头角色查询推荐范式、模式配比与模型
openedit prompt-craft route --genre beauty_cosmetics --shot-role product_action
openedit prompt-craft list --category genres

# 2. 按片型分流编译与质检（商业片取消同场强制尾帧接力，改查 Stiff I2V overlock 死板预警）
openedit prompt-craft compile --shots shots.json --genre beauty_cosmetics
openedit prompt-craft compile --model seedance --reference-strategy asset_modular --lighting japanese_backlight_air --ref ref_hero_front.png --ref env_crossing_empty.png
openedit prompt-craft lint --shots shots.json --genre beauty_cosmetics
openedit prompt-craft lint --model seedance-2.6 --is-video --strict-richness --reference-strategy asset_modular --ref ref_hero_front.png --ref env_crossing_empty.png --prompt "..."
openedit gflow lint --shots shots.json --genre short_drama --cast-bible cast-bible.json
```

### 22 份爆款公开画布提示词四件套与低预算迭代（`--viral-discipline`）

基于 LibTV `22` 份公开画布（`1,022` 连线节点中位 `4.0` 参考输入、`896` 条提示词），实拍/叙事类视频提示词默认建议固化四件套（均用正向措辞避开粉红大象污染）：

- **去 AI 光滑/实拍感**（34.7%）：`轻微手持呼吸感、前景遮挡、自然光实拍质感`；
- **洁净无字幕**（31.5%）：`洁净无字无字幕画面`；
- **纯现场环境音（无背景音乐）**（25.9%）：生成期剥离 BGM，配乐交后期 `ACE-Step` 统一混音；
- **因果物理 + 尾帧接续**（21.5% / 6.8%）：动作写出起因-过程-结果，跨段连戏传上镜尾帧。
- **预算纪律**：爆款中位重抽率 `38%`；低预算平台建议保留 **`15%–25%`** 机动额仅重抽 `0–3s` 钩子与高潮表情镜，后期仅对核心镜头做 Colab 超分。校验入口：`openedit prompt-craft lint --is-video --viral-discipline --strict-richness --prompt "..."`（案例基线见 [creative-cases](cases/creative-cases.md)）。
- **大样本画布蓝图延伸**：基于 **6,011 部作品 / 340 份公开画布**的 7 套工业拓扑（音色锚定闭环、商业宫格 TVC、草稿转正漏斗、程序化拼图板、Kling 4.5 多镜切段、30s 表格 Vlog、极简高复刻流）及断链/BGM冲突/辅助板泄漏门禁见 [LibTV 创作精选画布工作流](libtv-canvas-workflows.md) 与 `openedit prompt-craft list --category blueprints`。
