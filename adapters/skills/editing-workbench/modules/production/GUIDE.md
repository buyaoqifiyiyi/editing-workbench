# OpenEdit 全链路视频制片入口（production）

用于**从零开始或仅有少量参考图/片段**的商业产品片、品牌广告、企业宣传片与混剪创作，串联找开源素材（`stock`）、AI 视觉锁相与生镜（`gflow`）、云端 1:1 图生 3D 与棚拍 HDRI 渲染（`colab-3d`）、本机 AI 抠像/插帧/分轨，再到 **FilmCraft + EffectCraft + HyperFrames** 合成与严格终检。

本入口只保留分流边界与必查门禁，完整施工规范唯一真值来自独立引擎。有 `openedit-engine` MCP 时调用 `read_guide("production")` 与 `read_guide("reference/colab-3d")`；否则执行：

```powershell
$enginePython = if ($env:OPENEDIT_ENGINE_PYTHON) { $env:OPENEDIT_ENGINE_PYTHON } else { Join-Path $env:LOCALAPPDATA 'OpenEditEngine\venv\Scripts\python.exe' }
& $enginePython -m openedit_engine guide production
& $enginePython -m openedit_engine guide reference/colab-3d
& $enginePython -m openedit_engine guide reference/gflow
& $enginePython -m openedit_engine guide reference/product-promo
```

## 五阶段速查与必查守卫

1. **免费策划、导演二次加工与提示词防污染**：从零制片且已接入 `LibTV` MCP 时，默认先用 `search_skill_templates` 选对应片型 Skill 并调 `run_agent(autoGenerate=false)`（0 积分）做免费策划，再结合实际素材、产品纠错、合规边界、`reference` 与 `stock` + `music-structure` 做**导演视听二次加工**（改枯燥直白台词为动作/停顿/反差/喜剧三拍，禁止照本宣科）；多角色/连续剧先建 `cast-bible.json`（含**中近景群演兵种**独立纯净 `ref_*.jpg` 与时代服装转译），再用 `gflow image`（`nano2`）锁全片视觉母版图；生图/生视频提示词与镜表须先过 **`openedit gflow lint`**（防“粉红大象”负面禁令污染、属性串色、缺参考图硬写群演外貌及同场日夜/站位跳变）；调用任何付费/消耗算力工具前先跑 `gflow credits` / `colab-3d usage` 核查余额并取得用户授权。
2. **三线并进做素材**：
   - AI 实拍镜头：跑完 `gflow video --normalize` 必须抽密集网格（非人群演须 `1:1` 原图核脸）核查原片自带丝滑过渡，原生有过渡时整段保留；
   - 原创配乐与五层声场红线：`music-gen score`（12 套商业/短剧/国风预设 + 情绪曲线留白）配本机 `ACE-Step 1.5` 免费出曲，叠加 `stock` 检 CC0 拟音与环境底噪 + `separate` 分轨控制鼓点进出，禁用廉价合成 DSP 怪音；**正式成片严禁使用本机机械 TTS（Edge TTS / Piper `voiceover`）合成旁白**，须采用真人实录或 `LibTV` `synthesize_speech` 等高表现力配音并编排自然断句与呼吸气口；
   - 1:1 3D 资产与本机渲染：`matting --backend birefnet` 抠单主体 → `colab-3d shape` 出 `.glb` → 本机已装 Blender 5.2+ 时优先用 `blender render-glb` 本机预览/全渲（或走 `colab-3d render --mode preview` 看图过关再全渲），多段 3D 必须共用同一套 `Poly Haven` CC0 棚拍 HDRI，走云端时下载完成立刻关停并复核 `No active sessions`。
3. **精剪对齐与分层交付**：同缩放比切片喂入 EffectCraft `velocity_cut` 光学推镜、对最终缩放后的出片帧叠 `100px` 坐标网格看图精准对齐 `HyperFrames` SVG 引导线并验证名称一一对应，最后通过 `validate` -> `build --preview-times` -> 拼接总览大图复检 -> `audit [--profile short_drama] --contact-sheet --visual-qc --motion-review`（短剧必查 `cut_boundaries.jpg` 切点前后并排照） -> 确认云端会话归零后交付 `.fcproj` 与成片。
