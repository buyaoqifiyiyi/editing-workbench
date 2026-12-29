# 可选组件与依赖兼容性

开发者可用 `upstream-check --components ffmpeg hyperframes scenes models --review-dir <台账目录>` 刷新上游变化。能力盘点按任务列出现有入口、已接入的改进和暂缓项。见 [FFmpeg](upstream-ffmpeg.md)、[HyperFrames](upstream-hyperframes.md)、[场景检测](upstream-scenes.md)、[离线模型](upstream-models.md)及[维护流程](../src/openedit_engine/runtime/guides/maintenance.md)。

### 本轮开发版的取舍

| 优先级 | 影响剪辑的环节 | 本轮结果 |
| --- | --- | --- |
| 优先补齐 | 成片交付与叠层检查 | `media-qc` 定位连续黑场、冻结、静音。HyperFrames 正式渲染可启用 `check` 检查转场和运行时错误。 |
| 优先修复 | 粗剪字幕与音乐结构 | 异常词时码可回退到分段字幕，要求逐词高亮时继续严格校验。allin1 用现有四轨分离和本地权重完成冷缓存推理。 |
| 本轮接入 | 参考片拆解、搜镜和英文字幕 | `reference`、`shot-search` 新增自适应检测。`transcribe --task translate` 接受多语输入并输出分段英文字幕。 |
| 本轮接入 | 云端高帧率插帧（`rife-vfi`） | `PINNED_CLOUD_REPOS['practical_rife']` 升级至 `0ad9b77d61`（MIT，已过 Colab T4 FP16 实机验收），接入 `model/frame_gate.py` 重复帧/硬切保守门禁并按提交 SHA 隔离远端仓路径；保留原有 4.25/4.26 权重缓存、FP16 回退、显式 `scene_threshold` 覆盖与音轨封装，不启用可选 FFmpeg MCI 替代神经推理。 |
| 后续候选 | 特殊输入和诊断 | HDR 转 SDR、隔行素材、逐声道异常、动效逐帧差异及更多检测器分别需要匹配的素材或交付判据。各组文档列有适用条件。 |

FFmpeg 9.1 的 AAC 编码变化直接关系到现有 H.264/AAC 交付。该版还增加了 NVIDIA 光流插帧和 DirectML 零拷贝推理，工作台当前分别走 RIFE 和独立模型执行器。双版本的成片解码与区间检查可复现，音质变化、这些新增硬件路径尚待专项验证。[FFmpeg 9.1 变更说明](https://github.com/FFmpeg/FFmpeg/blob/n9.1/Changelog)

### v1.3.1 发行基线

2026-11-30 盘点除 FilmCraft/EffectCraft 外的全部 bootstrap 组件、FFmpeg、Node/HyperFrames/GSAP、Piper、MCP SDK 与 `pyproject.toml` Python 依赖。候选环境采用 Python 3.12、独立 npm 安装目录和便携 FFmpeg。表中的本机版本是升级前的基线。后端组合另见 [FilmCraft 与 EffectCraft 兼容性](craft-compatibility.md)。

最终发行依赖组合通过 244 项源码测试和 38 项运行时自检，均无跳过。覆盖新版本的 PySceneDetect、HyperFrames、中文 Piper 真实合成与模型抠像。早期并行验收中 BiRefNet 曾因内存分配失败，最终完整复验通过。隔离安装的正式 wheel 通过 stdio MCP 导出 1080p 成片、预览两类中文字幕、写出交换字幕及严格全解码。

## 外部二进制与渲染后端

| 组件 | 当前 | 上游最新 | 来源 / 许可 | 结论 |
| --- | --- | --- | --- | --- |
| FFmpeg / FFprobe | 9.0.2（gyan essentials） | 9.1 | [ffmpeg.org](https://ffmpeg.org/download.html) · [gyan.dev](https://www.gyan.dev/ffmpeg/builds/) / LGPL·GPL | **建议系统侧升级 9.1**（已实测，见下）；bootstrap 仅探测系统二进制，无 pin 可改 |
| RIFE ncnn Vulkan | 20221029 | 20221029（官方最后 release；仓库最后 push 2024-01） | [nihui/rife-ncnn-vulkan](https://github.com/nihui/rife-ncnn-vulkan/releases) / MIT | 保留，当前即最新 |
| Node.js | 22.23.4 | HyperFrames 0.10.0 要求 ≥22.19 | [nodejs.org](https://nodejs.org/) | 保留，满足新约束 |
| HyperFrames | 0.9.84 | 0.10.0（2026-11-30） | [heygen-com/hyperframes](https://github.com/heygen-com/hyperframes/releases/tag/v0.10.0) / Apache-2.0 | 采用 0.10.0 作为新安装的固定版本，已完成无头渲染验证。 |
| GSAP | 3.15.1 | 3.15.1 | [npm](https://www.npmjs.com/package/gsap) / [Standard “no charge” license](https://gsap.com/standard-license/) | 保留，当前即最新 |
| Piper（旁白，caller-supplied，不在 bootstrap 目录） | piper-tts 1.8.0 | 1.8.0 | [OHF-Voice/piper1-gpl](https://github.com/OHF-Voice/piper1-gpl) / GPL-3.0-or-later（旧 rhasspy/piper 二进制为 MIT，CLI 契约兼容） | 保留；语音模型不随包分发（`zh_CN-huayan-medium` 模型卡数据集许可标为 Unknown） |

## Python 依赖（引擎 venv，Python 3.12）

| 包 | 升级前约束 | 升级前本机 | 核对时的上游最新 | 结论与原因 |
| --- | --- | --- | --- | --- |
| Pillow | ==12.3.0 | 12.3.0 | 13.0.0 | 采用新版，基础操作隔离测试及发行包验证见下。 |
| numpy | ==2.5.3 | 2.5.3 | 2.5.5 | 采用新版，基础操作隔离测试及发行包验证见下。 |
| imageio | ==2.38.0 | 2.38.0 | 2.38.2 | 采用新版，基础操作隔离测试及发行包验证见下。 |
| fonttools | ==4.60.2 | 4.60.2 | 4.69.1（4.69.0 已 yank） | 采用新版，基础操作隔离测试及发行包验证见下。 |
| opentimelineio | ==0.18.1 | 0.18.1 | 0.18.1 | 保留，当前即最新 |
| librosa | ==0.11.0 | 0.11.0 | 1.0.1（2026-11-12） | 保留。大版本；引擎所用 `beat_track`/`onset_detect`/`melspectrogram`/`power_to_db`/`frames_to_time` 合成音频冒烟全通过，真实音频端到端未复验 |
| numba | ==0.68.0 | 0.68.0 | 0.68.1 | 保留。冒烟通过（llvmlite 0.50.0 满足 >=0.50,<0.51），完整端到端未复验 |
| scipy | ==1.18.1 | 1.18.1 | 1.18.1 | 保留，当前即最新 |
| faster-whisper | ==1.2.1 | 1.2.1 | 1.2.1（2025-10-31） | 保留，当前即最新。注意其 `decode_audio` 使用 `av.open(metadata_errors=…)`，与 av≥19 不兼容；引擎 `transcribe.py` 走 ffmpeg→WAV→wave/numpy 绕过 PyAV，不受影响 |
| ctranslate2（传递依赖） | 未固定 | 4.8.3 | 4.9.1（2026-11-22） | 保留 4.8.3。4.9.1 在 faster-whisper 1.2.1 下 tiny 模型 int8 CPU 加载+推理实测通过（合成音频、引擎等价 numpy 输入路径），真实语音回归未复验；4.9.1 启用 Whisper encoder flash_attention |
| onnxruntime / onnxruntime-gpu | >=1.31.0 | gpu 1.32.0 | 1.32.0 | 保留，当前即最新。1.32 GPU extras 为 CUDA 13（nvrtc/runtime~=13.0、cufft~=12.0、curand~=10.0）+ cuDNN 9（cudnn-cu13~=9.0） |
| av | ==19.0.1 | 19.0.1 | 19.0.2 | 保留。解码 120 帧 + libx264 编码冒烟通过，完整端到端未复验；19.0.0 起移除 `metadata_errors`/`metadata_encoding`（[官方 CHANGELOG](https://github.com/PyAV-Org/PyAV/blob/main/CHANGELOG.rst)） |
| moderngl | ==5.13.0 | 5.13.0 | 5.13.0 | 保留，当前即最新（glcontext 3.1.0） |
| opencolorio | ==2.6.0 | 2.6.0 | 2.6.0 | 保留，当前即最新 |
| tokenizers | ==0.23.3 | 0.23.3 | 0.23.3 | 保留，当前即最新 |
| huggingface-hub | >=2.0.0 | 2.2.0 | 2.5.0 | 保留现有 pin（范围已覆盖）。2.5.0 导入冒烟通过，所需 click>=8.4.2 / httpx2>=2.0 / hf-xet>=1.6 本机均满足；完整端到端未复验 |
| click | >=8.0,<9.0 | 8.5.0 | 8.5.1 | 保留现有 pin。8.5.1 导入冒烟通过；`__version__` 属性弃用（9.1 移除），引擎 <9 不受影响 |
| platformdirs | >=4.0 | 4.13.5 | 4.14.9 | 保留现有 pin。4.14.9 随隔离栈安装并导入通过 |
| tqdm | >=4.60 | 4.70.1 | 4.70.1 | 保留，当前即最新 |
| opencv-contrib-python-headless | ==4.13.0.92 | 4.13.0.92 | 5.1.0.95（4.x 最新 4.14.0.94） | 保留。4.14 与 5.1 的 CSRT init/update、YuNet 2023mar/2026may 加载/检测 API 实测通过，但 tracking/auto-reframe 完整端到端未复验；5.x 为大版本且需配 YuNet 2026may（见约束） |
| mcp | ==2.3.0 | 2.3.0（+mcp-types 2.3.0） | 2.3.0（[python-sdk v2.3.0](https://github.com/modelcontextprotocol/python-sdk/releases/tag/v2.3.0)，2026-10-02） | 保留，当前即最新。pydantic>=2.12 / httpx2>=2.10 / anyio>=4.9 / pywin32>=311 等本机均满足 |
| scenedetect（bootstrap `--no-deps` target） | ==0.7.2 | 0.7.2 | 0.7.3（2026-11-08） | 新安装使用 0.7.3，双场景参考帧和搜镜切点均通过。 |

## GPU worker 隔离栈

| 项 | 本机 | 上游 | 结论 |
| --- | --- | --- | --- |
| torch | 2.9.1+cu128 | PyPI 最新 2.15.0；cu128 索引 cp312 上限 2.11.0+cu128；cu130 索引 cp312 有 2.12.0–2.14.1 | 保留。升级需 MatAnyone2 / Video-Depth-Anything / allin1 大模型实机复验，本轮未做；沿用 cu128 可升 2.11.0 而无需改 bootstrap 索引，2.12+ 需改 `DEFAULT_TORCH_INDEX_URL`（发布决策） |
| torchvision | 0.24.1+cu128 | cu128 cp312 上限 0.26.0+cu128 | 保留，随 torch 同步决策 |
| torchaudio | 2.9.1（CPU 构建） | cu128 cp312 上限 2.11.0+cu128 | 保留；与 torch/torchvision 的 cu128 构建不一致，建议下次 worker 重建时对齐 +cu128 |
| 其余 worker 依赖 | numpy 2.5.5、opencv-python-headless 5.1.0.95、Pillow 13.0.0、librosa 1.0.1、numba 0.68.1、huggingface-hub 2.4.0、all-in-one-infer 3.1.0（=PyPI 最新）、hydra 1.3.8、omegaconf 2.3.1、einops 0.8.2 | — | 与引擎 venv 隔离，互不约束；torch CUDA 可用（True） |

## 模型权重与 vendor 来源（SHA-256 核对）

| 组件 | 来源 / 许可 | 上游当前 | 本机核对 | 结论 |
| --- | --- | --- | --- | --- |
| Demucs htdemucs fp16 | [StemSplitio/htdemucs-onnx](https://huggingface.co/StemSplitio/htdemucs-onnx) / MIT | `d05c269d…` | 一致 | 保留 |
| Whisper base | [Systran/faster-whisper-base](https://huggingface.co/Systran/faster-whisper-base) / MIT | 仓库 2023-11 后未变（model.bin `d01c3014…`） | 目录请求 base；探测接受任意本地 whisper 目录 | 保留 |
| Silero VAD | [onnx-community/silero-vad](https://huggingface.co/onnx-community/silero-vad) / MIT | `a4a068cd…`（2024-12） | 一致 | 保留 |
| YuNet 人脸 | [opencv_zoo](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) / MIT | 2023mar（本机 `8f2383e4…`）；新增 2026may（`ebafce4e…`，229738 B，动态输入维度） | 2023mar 一致；2026may 在 OpenCV 4.13/4.14/5.1 加载+检测实测通过 | 保留 2023mar；2026may 为同权重再导出候选，完整 auto-reframe 端到端未复验，OpenCV 5.x ORT 引擎变尺寸推理需它 |
| BiRefNet-lite | [onnx-community/BiRefNet_lite-ONNX](https://huggingface.co/onnx-community/BiRefNet_lite-ONNX) / MIT | `56000243…`；旧 repo ID `BiRefNet_lite` 已 301 改名 | 一致 | 更新上游仓库 ID，复用已安装权重。 |
| RVM resnet50 fp32 | [PeterL1n/RobustVideoMatting v1.0.0](https://github.com/PeterL1n/RobustVideoMatting/releases/tag/v1.0.0)（2021-09）/ **GPL-3.0** | v1.0.0 即最新 | 一致 | 保留；GPL 权重，商业集成需许可评估 |
| Beat This! | [nilsbc/beat-this-onnx](https://huggingface.co/nilsbc/beat-this-onnx) / MIT | final0 `a7e2c68b…`（=目录 pin）、logmel `f5afa499…`；仓库 2026-11-09 新增 small0 轻量变体（`53fda6e9…`，10.1 MB） | 一致，目录 SHA pin 仍有效 | 保留；small0 为可选新能力，未接入 |
| CLAP HTSAT fp16 | [Xenova/clap-htsat-unfused](https://huggingface.co/Xenova/clap-htsat-unfused) / Apache-2.0 | audio `65963cfa…` / text `c1fd1e4c…`（2024-10） | 一致 | 保留 |
| NeuFlow v2 mixed | [bukuroo/NeuFlowV2-ONNX](https://huggingface.co/bukuroo/NeuFlowV2-ONNX) / Apache-2.0 | `7a079294…`（2025-08） | 一致 | 保留 |
| Depth Anything V2 small fp16 | [onnx-community/depth-anything-v2-small](https://huggingface.co/onnx-community/depth-anything-v2-small) / Apache-2.0 | `2df6223f…`（仓库 2026-04 元数据更新，权重未变） | 一致 | 保留 |
| SigLIP2 base fp16 | [onnx-community/siglip2-base-patch16-224-ONNX](https://huggingface.co/onnx-community/siglip2-base-patch16-224-ONNX) / Apache-2.0 | text `711da56a…` / vision `a1959f7b…`（2025-02） | 一致 | 保留 |
| MatAnyone2 | [pq-yang/MatAnyone2](https://github.com/pq-yang/MatAnyone2) v1.0.0（2026-03）/ **NTU S-Lab 1.0（默认非商业）** | vendor HEAD `0079197`（2026-07）= 上游 HEAD；权重 v1.0.0 即最新 | 一致 | 保留；非商业许可边界 |
| Video-Depth-Anything | [DepthAnything/Video-Depth-Anything](https://github.com/DepthAnything/Video-Depth-Anything) / Apache-2.0 | vendor HEAD `4f5ae23`（2025-10）= 上游；HF small 权重 `256875362c`（2025-01） | 一致 | 保留 |
| allin1 harmonix folds | [taejunkim/allinone](https://huggingface.co/taejunkim/allinone) rev `379e5fd`（2023-10）/ MIT | HF sha = 目录 pin rev；GitHub 仓库 404，HF 为权威来源 | 一致 | 保留 |

## 实测覆盖（本轮隔离回执）

- **FFmpeg 9.1**（gyan release essentials，便携解压）：H.264 样本 `ffmpeg -v error -xerror … -f null -` 严格全解码退出 0；`prores_ks -profile:v 4444 -pix_fmt yuva444p12le` 编码 + 严格全解码退出 0，ffprobe 回读 `prores / yuva444p12le`。
- **HyperFrames 0.10.0 + GSAP 3.15.1**（独立 npm prefix，Node 22.23.4，`OPENEDIT_HYPERFRAMES_CLI` 指向隔离 CLI）：`hyperframes_self_check.py` 全量通过——10 recipes、4 个真实无头渲染、ProRes 4444 alpha、缓存命中、动态卡片帧差 12.88，耗时 27.4 s，`status: passed`。
- **scenedetect 0.7.3**（`pip --no-deps --target` + `OPENEDIT_PYSCENEDETECT_DIR`）：`media_prep` 参考帧提取对双场景样本正确分出 0–2 s / 2–4 s 两段，`detector_version 0.7.3`；`shot_search._detect_shots(detector='pyscenedetect')` 返回真实切点 `[[0,2],[2,4]]`；默认加载仍命中已装 0.7.2；仅存在 0.7.3 目录时 glob 回退命中。
- **ctranslate2 4.9.1 + faster-whisper 1.2.1**（`--target` 覆盖）：tiny 模型 int8 CPU 加载 + 转写管线运行正常（合成音频、numpy 输入，引擎等价路径）。
- **OpenCV 4.14.0.94 / 5.1.0.95**（`--target` 覆盖）：`TrackerCSRT_create` init/update 通过；YuNet 2023mar 与 2026may 在 4.13/4.14/5.1 均加载并运行检测（5.1 有新图引擎警告）。
- **核心候选栈隔离 venv**（numpy 2.5.5、numba 0.68.1、librosa 1.0.1、scipy 1.18.1、Pillow 13.0.0、imageio 2.38.2、fonttools 4.69.1、av 19.0.2）：librosa 节拍、onset、mel、power_to_db、frames_to_time 全通过；Pillow `fromarray(mode=RGB/RGBA/L)` + PNG 往返 + alpha_composite + LANCZOS 通过；imageio PNG 往返、fontTools TTFont 往返、av 解码 120 帧 + libx264 编码通过。huggingface-hub 2.5.0 / click 8.5.1 / platformdirs 4.14.9 导入冒烟通过。
- **仓库回归**：`tests.test_runtime_safety.RuntimeSafety.test_open_scripts_import_cleanly_in_fresh_process` 与 `tests.test_open_engine.InspectTriageTests.test_inspect_contact_sheet_and_framing_scan` 通过。

## 1.3.0 采用的版本

- 基础依赖采用 Pillow 13.0.0、NumPy 2.5.5、imageio 2.38.2 和 fontTools 4.69.1。
- PySceneDetect 固定为 0.7.3。参考帧提取和自然语言搜镜共用可选目录加载逻辑，优先寻找本版目录，并兼容已有 0.7.2 安装。0.7.3 修正了 PyAV 缺少 PTS 时的计时与部分 VFR 末场景识别问题。[发布说明](https://github.com/Breakthrough/PySceneDetect/releases/tag/v0.7.3)
- 新安装的 HyperFrames 和 GSAP 分别固定为 0.10.0 和 3.15.1。已有可用安装会继续使用，显式重装该组件可切换版本。Node.js 最低版本为 22.19。
- BiRefNet 改用上游重命名后的仓库 ID，已装模型的权重摘要一致。系统 FFmpeg 9.1 的便携版通过专项测试，系统安装仍由用户管理。

## 兼容约束

- av≥19 移除 `metadata_errors`/`metadata_encoding`：faster-whisper 1.2.1 直接文件解码不可用；引擎 ASR 绕过 PyAV 不受影响，第三方直调需 av<19 或等上游修复。
- onnxruntime-gpu 1.32 的 cuda/cudnn extras 指向 CUDA 13 + cuDNN 9；`pyproject` gpu extra 的 `nvidia-cublas-cu12>=12.0` 与该栈不一致（本机另装 cu13 cublas 13.10.0.20），需 GPU 复核后调整。`constraints.txt` / `requirements-offline-audio.txt` 仍写 `onnxruntime==1.31.0`，建议对齐 1.32.0。
- numba 0.68.x：numpy>=1.22,<2.6、llvmlite>=0.50,<0.51；librosa 1.0.1：numpy>=2.1、numba>=0.61、scipy>=1.15、scikit-learn>=1.6。
- YuNet `detect` 输入图像尺寸须与 `FaceDetectorYN_create` 的 input_size 一致（auto_reframe 已先 resize）；2023mar 固定维度供 4.x DNN，2026may 动态维度供 5.x ORT 引擎。
- HyperFrames 0.10.0 要求 Node ≥22.19；scenedetect 要求 click!=8.3.0；bootstrap 以 `--no-deps` 安装 scenedetect 以避免 opencv-python 污染 headless CSRT 环境，该方式应保留。
- Pillow 13：py≥3.11；I 模式 PNG 保存移除；`fromarray` mode 参数仅保留同 dtype 用法（引擎 uint8 RGB/RGBA/L 用法兼容）。
- mcp 2.3.0：pydantic>=2.12、httpx2>=2.10、mcp-types==2.3.0、anyio>=4.9、pywin32>=311。
- BiRefNet ONNX 在多进程并行负载下可能 `bad allocation`（首次并行自检），单独运行通过；建议 matting 串行或预留内存余量。
- RVM 权重 GPL-3.0、MatAnyone2 默认 NTU S-Lab 非商业许可，商业分发需单独评估；Piper 语音模型因数据集许可 Unknown 不随包分发。

## 覆盖边界

- 38 项自检覆盖本版选定的依赖组合。未采用的候选版本仅做表内注明的专项或冒烟测试。
- ctranslate2 4.9.1 未做真实语音回归；torch worker 升级、OpenCV 5 完整回归、YuNet 2026may 完整 auto-reframe 均未做。
- FFmpeg 9.1 实测为便携二进制严格解码与 ProRes alpha 往返，未替换系统安装；GUI 打开微调与连续视听审美确认仍需使用者完成。
- 上游元数据为 2026-11-30 快照；HF 仓库改名/新增变体以官方 API 为准。
