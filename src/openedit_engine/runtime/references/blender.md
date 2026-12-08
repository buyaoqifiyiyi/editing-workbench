# 本机 Blender 5.2+ 与 3D 技能指南（blender）

用于在本地无头运行 **Blender 5.2 LTS / 5.3+**（GPL-3.0-or-later）及按需加载的 **EL4CTEO/blender-skills**（28 个 MIT 协议工作流技能，独立存放在 `%LOCALAPPDATA%\OpenEditTools\blender-skills`，不占用全局技能上下文），直接产出锁定 **`ProRes 4444 RGBA`（`yuva444p12le`）** 透明叠层或 8-bit CFR MP4，并与 `colab-3d` 产出的 `.glb` 无缝衔接。

## 一、核心子命令（`openedit blender` / MCP `start_job(operation="blender", ...)`）

| 子命令 | 用途 |
|---|---|
| `status [--probe-gpu]` | 检查本机 Blender（>=5.2）、Cycles GPU 设备与 `%LOCALAPPDATA%\OpenEditTools\blender-skills` 就绪状态 |
| `skills [--query <词>] [--limit N]` | 检索 28 个隔离存放的 `blender-*` 技能及附带脚本清单 |
| `read-skill --name <blender-xxx> [--reference <ref>]` | 按需读取单个技能的 `SKILL.md` / `references/` 与脚本路径 |
| `exec (--skill <blender-xxx> --script <name.py> \| --script <path.py>) [--blend <in.blend>] [--save <out.blend>] [--args-json <json>]` | 按 `@@JSON@@` 契约无头运行 `blender-skills` 资产检查、材质、绑定、动画、天气或 QA 脚本 |
| `render (--blend <f.blend> \| --script <scene.py>) --out <新目录> [--transparent \| --no-transparent] [--engine auto\|cycles\|eevee] [--samples 32] [--draft]` | 渲染 `.blend` 或 `.py` 场景；`--preview-only` 出单帧 PNG，否则输出 ProRes 4444 `.mov` / CFR `.mp4` 并严格全解码 |
| `render-glb --mesh <model.glb> --out <新目录> [--mode preview\|turntable\|orbit] [--backdrop transparent\|dark\|white] [--hdri studio_small_09\|none\|<path.hdr>] [--material keep\|ceramic_white\|matte_dark\|brushed_metal]` | **本地接管 `colab-3d` `.glb`**：归一化缩放、`Is Camera Ray` 隔离背景、Poly Haven HDRI 或离线三点棚拍光渲染并写 `.provenance.json` |

## 二、接入 `edit-plan.json` 的 `overlays[]`（`backend: "blender"`）

在时间轴计划或 `render-overlay --spec` 中声明 `"backend": "blender"`，即可像 `EffectCraft` / `HyperFrames` 一样自动缓存、渲染为 `ProRes 4444 RGBA` 并合入 FilmCraft：

- **输入源（四选一）**：`glb`（`.glb`/`.gltf` 模型）、`blend`（`.blend` 工程）、`script`（`.py` 场景脚本）或 `skill` + `skill_script`（直接调用 `blender-skills` 技能脚本）。
- **常用参数**：`engine`（`auto`/`cycles`/`eevee`）、`samples`、`backdrop`（`transparent`/`dark`/`white`）、`transparent`（默认 `true`）、`hdri`（`studio_small_09`/`studio_small_08`/`photo_studio_loft_hall`/`none` 或本地 `.hdr`/`.exr`）、`mode`（`turntable`/`orbit`/`preview`）、`material`、`rot`（`[rx, ry, rz]`）、`camera`（`{distance, elevation, lens, fov}`）、`frame_start`/`frame_end`、`params`、`script_args`。

## 三、Blender 5.x 硬约束与与 `colab-3d` 协同

1. **Blender 5.x API 兼容**：EEVEE 引擎名为 `BLENDER_EEVEE`（不再使用 4.x `BLENDER_EEVEE_NEXT`）；Blender 5.0+ 已移除旧 `scene.use_nodes`/`scene.node_tree`，自定义驱动脚本请勿调用旧合成器接口。
2. **与 `colab-3d` 双向协同（同版本 Blender 5.2 LTS）**：
   - **云生模 → 本机渲**：用 `colab-3d shape` 生成 `.glb` 后，在本机直接用 `openedit blender render-glb` 或 `overlays[].backend: "blender"` 完成打光试看、转盘渲染与透明合成，免起 Colab 渲染实例。
   - **本机建调 → 云端终渲**：在本机用 `openedit blender` 免费完成建模、材质、打光和低采样小样后，直接用 `openedit colab-3d render --mode blend --blend scene.blend [--backdrop transparent --format mov]` 或 `openedit colab-3d exec --skill <blender-xxx> --script <name.py>` 卸载到 Colab L4/A100 跑最终重度光追或烘焙。
3. **严格遵守纯无头与先看帧再全渲**：先跑 `render-glb --mode preview` 或 `render --preview-only` / `build --draft` 核对朝向、材质与透明边缘，确认后再全分辨率出片并执行 `audit --contact-sheet`。
