---
name: colab-workbench
description: Google Colab GPU extension for OpenEdit Video Workbench (`colab-3d` and `colab-sr`). Use for cloud Hunyuan3D-2mini mesh generation, Blender 5.2 HDRI rendering, and Real-ESRGAN/SeedVR2 super-resolution.
---

# Google Colab 云端 GPU（轻薄本高显存模式 + `colab-3d` / `colab-sr`）

本扩展配合 `openedit-engine` 的 `cloud`、`colab-3d`、`colab-sr`、`music-gen` 操作与指南使用。

## 1. 三层零算力完整性检测与防漏费（0 算力）

- **静态 + 清单探针（<100ms，0 算力）**：`openedit cloud status`（或 `openedit doctor`）检查本地 `colab` + 系统凭据 + `rclone` + `OpenEditCloud/cloud-manifest.json`。
- **在线实时核验（0 算力点）**：`openedit cloud status --live` 查询实时算力点余额、`active_assignments` 与 Drive 配额。
- **常驻工作会话（反复修改不重拉权重）**：`openedit cloud start` 开启并缓存常驻 GPU 会话（`oe-work`），之后 `openedit cloud run` / `batch` 会自动复用该会话、保留已拉权重，加 `--ephemeral` 可强制一次性关机；收工后运行 `openedit cloud stop` 或在面板点 **「关机停表」**。
- **新用户一键初始化**：`openedit cloud bootstrap --live`（自动安装配置 `colab` 与 `rclone`、同步 Linux 版 FilmCraft/EffectCraft 至云盘并创建 `OpenEditCloud/` 清单；未装 Google Drive 桌面端也可纯靠 `rclone` 生效）。
- **初始化/刷新云端清单 / 清理懒缓存权重**：`openedit cloud init-manifest --live`、`openedit cloud cache-clean --keys <name>`（或 `--all`）。
- **轻薄本透明自动转云（`cloud_thin` 模式）**：开启轻薄本云端模式后，本地日常命令（`matting`、`transcribe`、`separate`、`depth`、`shot-search`、`interpolate`）无需改命令，默认自动转入 Colab 满血算完并把结果落回本地 `--out`。**严禁**在 `cloud_thin` 模式下为了并行或免排队附加 `--local-only` 强跑本机残血模型（引擎已做代码级硬拦截；多段素材请合入同一批 `openedit cloud batch` 并利用 `input_from_task` 云端原位串联；仅当切换算力模式为 `hybrid`/`local` 或显式设置环境变量 `OPENEDIT_ALLOW_THIN_LOCAL_OVERRIDE=1` 时才允许本机调试）。
- **一键止损**：`openedit cloud stop-all`（确保 `active_assignments: 0`）。
- **开卡前必报备**：每次实际创建 Colab GPU 实例前，先核对剩余算力并取得用户明确同意。

## 2. 核心云端流水线（统一批处理 + 30TB 云盘权重懒缓存）

- **轻薄本高显存统一入口（`openedit cloud run / batch`）**：支持 `--models-cache {auto,hf_only,drive_only,refresh}`（默认 `auto`：首次从 HuggingFace 拉取后自动缓存在 30TB Drive `OpenEditCloud/models/`，后续开机直从 Google 内网恢复，本机硬盘 0 占用），默认强制仅限商用安全模型（MIT / Apache-2.0 / GPL-3.0），且**开箱即用红线**强制拦截需手动网页审批或强制 `HF_TOKEN` 的 Gated 模型（如 `BusterX-plusplus`）。
- **全能视频编辑 & 修穿帮（`--task vace`）**：基于 `Wan2.1-VACE`（`1.3B` / `14B`，Apache-2.0），支持 `flf2v`（首尾帧过渡桥接，`params.end_frame`）、`inpaint`（去穿帮/水印，`params.mask` 或 `params.box`）、`outpaint`（横屏改竖屏扩图）与 `r2v`（`params.reference_images`）。
- **扩散级超分与高清放大（`--task sr-upscale`）**：支持 `seedvr2_3b` / `seedvr2_7b`（Apache-2.0）与 `realesrgan_*` / `anime_*`（BSD-3-Clause），自动无损混流本地音轨。
- **带 PBR 贴图图生 3D 与云渲染串联（`--task trellis-3d` -> `--task blender-render`）**：`trellis-3d` 基于隔离 Python 3.11 环境跑 `microsoft/TRELLIS-image-large`（MIT，预编译 CUDA 轮子从 GitHub Release 秒装并缓存在云盘），直接导出带贴图 `.glb`；配合 `blender-render`（Blender 5.2.3 Cycles OptiX，默认 `material_mode=auto` 保留 PBR 材质）可一键 `input_from_task` 出高清静帧或转盘视频。
- **CUDA 新一代插帧（`--task rife-vfi`）**：基于 `Practical-RIFE v4.26 / v4.25`（MIT），自动切点保护与 H.264 封装，支持倍帧与慢动作升格。
- **音素级逐字字幕与说话人分离（`--task transcribe`）**：默认在隔离环境调用 `WhisperX` 音素强制对齐输出 `words` 逐字时间轴与 `karaoke.ass`（传 `params.diarize=true` 并配置 `HF_TOKEN` 可开启说话人分离），自动降级 `transformers` 保障稳态出片。
- **零 API 费云端 VLM 导演审片官（`--task vlm-review`）**：基于 `Qwen2.5-VL / Qwen3-VL`（Apache-2.0，16GB 显卡自动 4-bit NF4 量化），输出 `vlm_review.json`、`vlm_review.md` 与拼接联系表 `contact_sheet.jpg`。
- **全维 AI 穿帮与跨镜连戏专审（`--task blooper-qc`）**：纯开箱即用商用安全四段流水线——`VideoScore2`（Apache-2.0，单镜物理崩坏与视觉畸变）+ OpenCV `YuNet/SFace`（MIT/Apache-2.0，对照 `params.reference_images` 与镜内/跨镜人脸漂移）+ `Grounding DINO`（Apache-2.0，按 `preset` 时代违禁词或 `forbidden_objects` 框选穿帮物）+ `Qwen3-VL-8B / Qwen2.5-VL-7B`（切点并排与语义连戏终审），输出 `blooper_qc.json`、`blooper_qc.md`、`cut_pairs.jpg`、`suspect_crops.jpg` 及可直接串联 `--task vace --mode inpaint` 的 `vace_fix_suggestions.json`。**先审无字原片/硬切粗剪再剪辑叠字**：优先在无字幕/无包装原片上跑 `blooper-qc`（支持 `params.mode`：`raw_clip` 单镜原片、`continuity_drama` 连续剧连戏、`commercial_montage` 多人混剪、`auto`，以及 `params.cut_times` 显式切点；有局部穿帮时先用 `vace inpaint` 修完再叠字幕与包装）。
- **传统独立超分/白模命令（`colab-sr` / `colab-3d`）**：仍兼容保留；完整指南可通过 `openedit-engine` 调用 `read_guide("reference/colab-3d")` 与 `read_guide("reference/colab-sr")`。
- **防漏费铁律**：所有任务完成后务必确认 `openedit cloud status --live` 返回 `active_assignments: 0`（无残留活动会话）。
- **免等加速上传与零损全链路提速**：任务 `"input"` 支持传 `drive://projects/...`（或放进已同步的 `G:\我的云端硬盘\OpenEditCloud\`）直接 0 上传秒读云盘原片；`transcribe` / `separate` / `vlm-review` / `shot-search` 自动无损抽音频或轻量分析代理（`blooper-qc` 使用 `1280p/8fps` 高清代理保留手脸与文字细节）再传，视觉出片任务 100% 保持原画质并支持 4 路并发字节切块合体。云端端自动启用 Drive 多路 HTTP Range 并发恢复权重、`hf_transfer`、`uv pip`、`WhisperX` 环境/权重懒缓存、GPU `h264_nvenc` 硬编与 RIFE FP16 异步流水线；通过 `input_from_task` 串联的批处理默认跳过中间大视频重传（仅留预览与报告，下游失败自动补救回传；如需保留可设 `keep_intermediate: true`），成片下载默认开启 4 路多线程分段。
