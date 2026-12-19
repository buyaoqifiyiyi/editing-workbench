# OpenEdit 全链路视频制片入口（production）

用于**从零开始或仅有少量参考图/片段**的商业产品片、品牌广告、企业宣传片与混剪创作，串联找开源素材（`stock`）、AI 视觉锁相与生镜（`gflow`）、云端 1:1 图生 3D 与棚拍 HDRI 渲染（`colab-3d`）、本机 AI 抠像/插帧/分轨，再到 **FilmCraft + EffectCraft + HyperFrames** 合成与严格终检。

本入口只保留分流边界与必查门禁，完整施工规范唯一真值来自独立引擎。有 `openedit-engine` MCP 时调用 `read_guide("production")`、`read_guide("reference/aigc-production-workflows")` 与 `read_guide("reference/colab-3d")`；否则执行：

```powershell
$enginePython = if ($env:OPENEDIT_ENGINE_PYTHON) { $env:OPENEDIT_ENGINE_PYTHON } else { Join-Path $env:LOCALAPPDATA 'OpenEditEngine\venv\Scripts\python.exe' }
& $enginePython -m openedit_engine guide production
& $enginePython -m openedit_engine guide reference/aigc-production-workflows
& $enginePython -m openedit_engine guide reference/colab-3d
& $enginePython -m openedit_engine guide reference/gflow
& $enginePython -m openedit_engine guide reference/product-promo
```

## 五阶段速查与必查守卫

1. **第 0/1/2 阶段自研原生主稿为主 × 已接 LibTV 默认必走一遍 0 积分 Skill 融合（第 3 阶段后期不绕 LibTV）**：第 0/1/2 阶段**先由 Agent 按目标模型原生语法独立起草 6 维导演主稿（不光靠 LibTV）**；只要已接入 `LibTV` MCP（除纯实拍粗剪或微调 1–2 处外），**默认必走一遍对应 0 积分 Skill（不用白不用）**——用单个无空格中文关键词 `search_skill_templates`（优先 `v1.0.5+`）并调 `run_agent(autoGenerate=false)`（视频按 `<=1250` 字分段取回防截断）抽取皮肤光影、材质、画风或表演细节，**以自研主稿为主干双线强强融合**；回本地按三步清洗（去私有 IP 残留/跨模型语法冲突与时空拆分 → 剥 `NEG:`/改正面锚点并消熟虾粉感/人手词/漏方向 → 拼版拆单张纯净 `ref_*.jpg`）并结合 `reference` 与 `stock` + `music-structure` 做**导演视听二次加工**。未接 LibTV 时直接以自研 6 维主稿定稿；先用 `openedit prompt-craft route --genre <片型>` 选定生成范式——**短剧/漫剧走 `continuity_first`（`cast-bible.json` 含群演 `ref_*.jpg` 与时代服装转译 + 同场尾帧接力 `I2V`），化妆品/美妆/快消/产品片走 `motion_first` / `hybrid_precision`（感官流体全走 `T2V`，产品互动走资产参考 `R2V`，禁逐镜首帧硬锁 `I2V`，仅密字包装特写与片尾 Hero 用 2K+`I2V`/3D/后期回贴）**；生图/生视频提示词与镜表必过 **`openedit prompt-craft lint --model <目标模型> --is-video --strict-camera --strict-richness --genre <片型>`** 或 **`openedit gflow lint --is-video --strict-richness --genre <片型>`**（防“粉红大象”负面禁令/Skill 模板残留污染、属性串色、`Stiff I2V overlock`、同场日夜/站位跳变与干瘪短句）；从零制片产出的核心资产（人物、场景/环境与关键道具母版）必须先交用户看图确认无误，调用任何付费/消耗算力工具前先跑 `gflow credits` / `colab-3d usage` 核查余额，**资产确认与费用授权均获拍板后再进第 2 阶段正式批量做片**。
2. **三线并进做素材**：
   - AI 实拍镜头：跑完 `gflow video --normalize` 必须抽密集网格（非人群演须 `1:1` 原图核脸）核查原片自带丝滑过渡，原生有过渡时整段保留；**先审无字原片再剪辑叠字**，AI 生镜或无字幕硬切粗剪入轨前可先送云端 `blooper-qc`（单镜用 `mode: "raw_clip"`，多镜粗剪可传 `cut_times` 与 `reference_images`）查物理穿帮/人脸漂移/时代违禁物，检出局部穿帮时先用 `vace inpaint` / `Wan 2.7` / `sam2` 修完再加字幕与包装；
   - 原创配乐与五层声场红线：`music-gen score`（12 套商业/短剧/国风预设 + 情绪曲线留白）配本机 `ACE-Step 1.5` 免费出曲，叠加 `stock` 检 CC0 拟音与环境底噪 + `separate` 分轨控制鼓点进出，禁用廉价合成 DSP 怪音；**正式成片严禁使用本机机械 TTS（Edge TTS / Piper `voiceover`）合成旁白**，须采用真人实录或 `LibTV` `synthesize_speech` 等高表现力配音并编排自然断句与呼吸气口；
   - 1:1 3D 资产与本机渲染：`matting --backend birefnet` 抠单主体 → `colab-3d shape` 出 `.glb` → 本机已装 Blender 5.2+ 时优先用 `blender render-glb` 本机预览/全渲（或走 `colab-3d render --mode preview` 看图过关再全渲），多段 3D 必须共用同一套 `Poly Haven` CC0 棚拍 HDRI，走云端时下载完成立刻关停并复核 `No active sessions`。
3. **精剪对齐与分层交付**：同缩放比切片喂入 EffectCraft `velocity_cut` 光学推镜、对最终缩放后的出片帧叠 `100px` 坐标网格看图精准对齐 `HyperFrames` SVG 引导线并验证名称一一对应，最后通过 `validate` -> `build --preview-times` -> 拼接总览大图复检 -> `audit [--profile short_drama] --contact-sheet --visual-qc --motion-review`（短剧必查 `cut_boundaries.jpg` 切点前后并排照） -> 确认云端会话归零后交付 `.fcproj` 与成片。
