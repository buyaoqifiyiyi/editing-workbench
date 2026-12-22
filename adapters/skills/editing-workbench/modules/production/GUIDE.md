# OpenEdit 全链路视频制片入口（production）

用于**从零开始或仅有少量参考图/片段**的商业产品片、品牌广告、企业宣传片与混剪创作，串联找开源素材（`stock`）、AI 视觉锁相与生镜（`gflow`）、云端 1:1 图生 3D 与棚拍 HDRI 渲染（`colab-3d`）、本机 AI 抠像/插帧/分轨，再到 **FilmCraft + EffectCraft + HyperFrames** 合成与严格终检。

多集、多人审片或需要重拍时，先读 `read_guide("reference/production-canvas")`，用 `canvas progress` 交接修订号、待办与预算。默认由 Agent 选用候选版本、剪辑、质检并用 `canvas produce` 生成审片版。将关键图片和带声音的试看片直接展示在当前对话，用户在对话里提意见。画布仅用于查看素材关联、生成进度和管理 API。每轮修改前读取 `canvas progress` 中的批注，结合对话修改后再出片。保留锁定镜头，内部选用与用户验收分开记录。提交结果未知时核账，禁止直接重发。

本入口只保留分流边界与必查门禁，完整施工规范唯一真值来自独立引擎。有 `openedit-engine` MCP 时调用 `read_guide("production")`、`read_guide("reference/aigc-production-workflows")` 与 `read_guide("reference/colab-3d")`；否则执行：

```powershell
$enginePython = if ($env:OPENEDIT_ENGINE_PYTHON) { $env:OPENEDIT_ENGINE_PYTHON } else { Join-Path $env:LOCALAPPDATA 'OpenEditEngine\venv\Scripts\python.exe' }
& $enginePython -m openedit_engine guide production
& $enginePython -m openedit_engine guide reference/aigc-production-workflows
& $enginePython -m openedit_engine guide reference/colab-3d
& $enginePython -m openedit_engine guide reference/gflow
& $enginePython -m openedit_engine guide reference/midjourney
& $enginePython -m openedit_engine guide reference/product-promo
```

## 五阶段速查与必查守卫

1. **开工自动喂卡 + 默认全检 + 生片硬拦**：先跑 `openedit prompt-craft route --genre <片型>` 取开工行动卡（含蓝图、场记模板 `reference/director-prompt-architecture`、生图分工、预设与必读 1–2 篇）；开机前完成**立意反差自检（`premise_contrast`）**，复杂室内/打戏先出**俯视图/多角度空景破站桩**，并按**文戏场记/动作物理模板**编译提示词、走 **Draft 短镜探路 + 3–5s 微距补镜 + 局部外科重拍**。高审美片型先走 **Midjourney/Niji 网页（`ego-browser` 操 `midjourney.com`，见 `reference/midjourney`）** 定 Look Frame/灵魂初脸/空景母版（现代高审美选角，去塑料≠显老胡茬），再交 Nano Banana 3/Seedream 拆单视角与局改。已接 `LibTV` 时第 0–2 阶段默认走 0 积分**双 Skill（1 影片/导演 + 1 光影**，`autoGenerate: false` 分两轮各 `<=1250` 字）与自研 6 维主稿双线融合并三步清洗；直接跑 **`openedit prompt-craft lint --shots shots.json`** 或 `compile --shots`（**默认全开三脑、6 维丰富度、空间/道具/口型锁、动作/选角检查、洁净音画与蓝图检查**，`--quick` 仅临时跳过）；**`canvas generate` 与 `gflow video` 发前自动拦截断链槽位、BGM 冲突与辅助板漏声明**（`--force` 仅应急放行）。采用外部策划前，先对照实拍素材、产品事实和授权范围纠错，结合音乐节拍调整镜头，避免照搬。核心资产出图交用户确认并核查 `gflow credits` / `colab-3d usage` 授权后再批量生片。
2. **三线并进做素材**：
   - AI 实拍镜头：跑完 `gflow video --normalize` 必须抽密集网格（非人群演须 `1:1` 原图核脸）核查原片自带丝滑过渡，原生有过渡时整段保留；**先审无字原片再剪辑叠字**，AI 生镜或无字幕硬切粗剪入轨前可先送云端 `blooper-qc`（单镜用 `mode: "raw_clip"`，多镜粗剪可传 `cut_times` 与 `reference_images`）查物理穿帮/人脸漂移/时代违禁物，检出局部穿帮时先用 `vace inpaint` / `Wan 2.7` / `sam2` 修完再加字幕与包装；
   - 原创配乐与五层声场红线：`music-gen score`（12 套商业/短剧/国风预设 + 情绪曲线留白）配本机 `ACE-Step 1.5` 免费出曲，叠加 `stock` 检 CC0 拟音与环境底噪 + `separate` 分轨控制鼓点进出，禁用廉价合成 DSP 怪音；**正式成片严禁使用本机机械 TTS（Edge TTS / Piper `voiceover`）合成旁白**，须采用真人实录或 `LibTV` `synthesize_speech` 等高表现力配音并编排自然断句与呼吸气口；
   - 1:1 3D 资产与本机渲染：`matting --backend birefnet` 抠单主体 → `colab-3d shape` 出 `.glb` → 本机已装 Blender 5.2+ 时优先用 `blender render-glb` 本机预览/全渲（或走 `colab-3d render --mode preview` 看图过关再全渲），多段 3D 必须共用同一套 `Poly Haven` CC0 棚拍 HDRI，走云端时下载完成立刻关停并复核 `No active sessions`。
3. **精剪对齐与自动验收交付**：使用 HyperFrames 引导线时，在最终缩放帧上按引擎指南校准坐标，逐个核对标注名称、引导线落点和对应实物。`style-profile scaffold` / `canvas export-plan` 自动写入 `style_profile`（如 `theatrical_anime` 双轨标尺、预设 `knk_motivated_noir` 与非破坏 `wushan_hitstop_impact` 打击组合）；最后通过 `validate` -> `build --preview-times` -> 拼接总览大图复检 -> `audit --contact-sheet --visual-qc --motion-review`（**自动沿用 `plan.style_profile`，无需手动补 `--profile`**）-> 确认云端会话归零后交付 `.fcproj` 与成片。
