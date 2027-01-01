# OpenEdit 全链路视频制片入口（production）

> **快速导览**：制片流程、场景分流、放行门禁、预算/授权边界、局部返工与跨人交接看 [制片 SOP](SOP.md) 与 [制片单](production-sheet.md)；具体制作工具链、生镜检查与引擎命令见本页与引擎指南。涉及 Google Flow 时，满血网页能力优先在已登录网页现场操作，`gflow` CLI 用于命令行批跑或备选查额/生镜。

用于**从零开始或仅有少量参考图/片段**的商业产品片、品牌广告、企业宣传片与混剪创作，串联找开源素材（`stock`）、AI 视觉锁相与生镜（`gflow`）、云端 1:1 图生 3D 与棚拍 HDRI 渲染（`colab-3d`）、本机 AI 抠像/插帧/分轨，再到 **FilmCraft + EffectCraft + HyperFrames** 合成与严格终检。

多集、多人审片或需要换景重拍时，先读 `read_guide("reference/production-canvas")`，收到换景/换人/换品意见先带原话跑 `prompt-craft route --brief` 看 `asset_change`，并用 `canvas progress --impact-asset <资产ID>` 反查全片关联镜头（含后半段及跨集），新图经 `--replaces` 登记采用后过期镜自动进入 `pending: review_assets`（留用旧镜须实看并显式 `--confirm-assets`）。默认由 Agent 选用候选版本、剪辑、质检并用 `canvas produce` 生成待审版 **`review.mp4`**（`delivery_ready: false`），正式交付须经人工连续视听与 `openedit editorial-ops finalize` 独立验收。将关键图片和带声音的试看片直接展示在当前对话，用户在对话里提意见。画布仅用于查看素材关联、生成进度和管理 API。每轮修改前读取 `canvas progress` 中的批注，结合对话修改后再出片。保留锁定镜头，内部选用与用户验收分开记录。提交结果未知时核账，禁止直接重发。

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

## 制作工具与专项检查

1. **开工自动喂卡 + 容量/双评审预检 + 生片硬拦**：先跑 `openedit prompt-craft route --brief "<简述>" [--genre <片型>]` 取开工行动卡与自然原速台词容量预演（冲突时先提延长/经同意精简/双版，禁后期加速）；开机前完成**立意反差自检（`premise_contrast`）**、复杂室内/打戏**俯视图/多角度空景破站桩**，并按**文戏场记/动作物理模板**编译提示词、走 **高风险镜先探路 + 3–5s 微距补镜 + 局部外科重拍**。高审美片型先走 **Midjourney/Niji 网页（`ego-browser` 操 `midjourney.com`，见 `reference/midjourney`）** 定 Look Frame/灵魂初脸/空景母版，再交 Nano Banana 3/Seedream 拆单视角与局改。已接 `LibTV` 时新片/重大重拍先出 6 维主稿，再分两轮独立跑**垂类导演 + 光影双 Skill** 纯文字评审（`autoGenerate: false` 各 `<=1250` 字，保留本地回执与采纳取舍，扣费以回执为准）融合清洗；直接跑 **`openedit prompt-craft lint --shots shots.json`** 或 `compile --shots`（默认全开三脑、容量/因果/口播预检、LibTV 回执核验、6 维丰富度、洁净音画与蓝图检查）；**`canvas generate` 发前自动拦截断链槽位、BGM 冲突、资产、缺失/过期双评审与明确容量冲突（`--force` 不绕资产、双评审与明确容量冲突；外站网页生片前须先跑同一预检）**。API 失败按 `canvas progress` 的 `job_recovery` 分流（`resume` / 核账守预算 / 确认未下单切已授权登录网页）。采用外部策划前先对照实拍素材与产品事实纠错，核心资产实图与预估费用获用户确认后再批量生片。
2. **三线并进做素材**：
   - AI 实拍镜头：跑完 `gflow video --normalize` 抽密集网格（非人群演 `1:1` 核脸），**先审无字原片再剪辑叠字**，必要时送云端 `blooper-qc` 查物理穿帮/人脸漂移；**结构性穿帮（错人错物/肢体口型异常/群演静止/因果硬伤）一律用 `canvas update-node --review-action reshoot --comment "<原因>" --time-sec <秒>` 撤销采用并回源定向重拍（保锁镜，禁放大遮挡硬撑）**，仅边缘微瑕或安全残帧走 `post_fix` 或局部微修；
   - 原创配乐与五层声场红线：`music-gen score`（12 套商业/短剧/国风预设 + 情绪曲线留白）配本机 `ACE-Step 1.5` 免费出曲，叠加 `stock` 检 CC0 拟音与环境底噪 + `separate` 分轨控制鼓点进出，禁用廉价合成 DSP 怪音；**默认保护人声对白 `1.0x` 原速（禁擅自加速），正式成片严禁使用本机机械 TTS（Edge TTS / Piper `voiceover`）合成旁白**，须采用真人实录或 `LibTV` `synthesize_speech` 等高表现力配音并编排自然断句与呼吸气口；
   - 1:1 3D 资产与本机渲染：`matting --backend birefnet` 抠单主体 → `colab-3d shape` 出 `.glb` → 本机已装 Blender 5.2+ 时优先用 `blender render-glb` 本机预览/全渲（或走 `colab-3d render --mode preview` 看图过关再全渲），多段 3D 必须共用同一套 `Poly Haven` CC0 棚拍 HDRI，走云端时下载完成立刻关停并复核 `No active sessions`。
3. **独立剪辑/美术前置与五层终验交付**：组装时间线前先在 `clips[].editorial` 落位跨场衔接、独立声桥轨与必说旁白，在顶层 `art_direction` 定母题/色板/字体层级/留白/`sample_times`（图形字幕必写生效字族 `font=`）；`style-profile scaffold` / `canvas export-plan` 自动写入 `style_profile`、`clips[].editorial` 与 `art_direction`。最后经 `validate` -> `build --preview-times` -> 实看 PNG 样张 -> `audit --contact-sheet --visual-qc --motion-review`（输出顶层 `evidence_summary`、`speech_pace_qc`、无时长上限的分块 `editorial_qc.dialogue_boundary_qc`、`creative_review` 与 `delivery_ready: false`）-> 主执行人按技术/目视/实听/连续播放/用户验收五层如实汇报（退出码/ASR/波形/binary 回执绝不代视听）-> 用户连续视听确认后运行 `openedit editorial-ops finalize` 签发正式交付回执并确认云端会话归零。
