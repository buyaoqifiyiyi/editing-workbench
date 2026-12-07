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

1. **免费策划、独立判断与预算门禁**：从零制片且已接入 `LibTV` MCP 时，默认先用 `search_skill_templates` 选对应片型 Skill 并调 `run_agent(autoGenerate=false)`（0 积分）做免费策划，再结合实际素材、产品纠错、合规边界、`reference` 与 `stock` + `music-structure` 独立判断改编并锁拍点（不可全盘照搬原稿），再用 `gflow image`（`nano2`）锁全片统一视觉母版图；调用任何付费/消耗算力工具前先跑 `gflow credits` / `colab-3d usage` 核查余额并取得用户授权。
2. **三线并进做素材**：
   - AI 实拍镜头：跑完 `gflow video --normalize` 必须抽密集网格核查原片自带丝滑过渡，原生有过渡时整段保留；
   - 五层真实声场与配音红线：`stock` 检 CC0 拟音与环境底噪 + `separate`（Demucs）分轨控制鼓点进出，禁用廉价合成 DSP 怪音；**正式成片严禁使用本机机械 TTS（Edge TTS / Piper `voiceover`）合成旁白**，须采用真人实录或 `LibTV` `synthesize_speech` 等高表现力配音并编排自然断句与呼吸气口；
   - 1:1 云端 3D：`matting --backend birefnet` 抠单主体 → `colab-3d shape` 出 `.glb` → **`colab-3d render --mode preview` 看图过关再全渲**，多段 3D 必须共用同一套 `Poly Haven` CC0 棚拍 HDRI，下载完成立刻关停并复核 `No active sessions`。
3. **精剪对齐与分层交付**：同缩放比切片喂入 EffectCraft `velocity_cut` 光学推镜、对最终缩放后的出片帧叠 `100px` 坐标网格看图精准对齐 `HyperFrames` SVG 引导线并验证名称一一对应，最后通过 `validate` -> `build --preview-times` -> 拼接总览大图复检 -> `audit --contact-sheet --visual-qc --motion-review` -> 确认云端会话归零后交付 `.fcproj` 与成片。
