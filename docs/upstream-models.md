# 离线模型能力与上游边界

盘点日期为 2026-11-30。已核实的版本、权重摘要、许可和依赖以[组件兼容性表](component-compatibility.md)为基线。表中写明当前工作台入口、实际覆盖和后续优先级。

| 能力家族 | 已接与未接 | 工作台入口 | 排序理由、证据与边界 | 下一步 | 官方来源 |
| --- | --- | --- | --- | --- | --- |
| Whisper 多语言 ASR / 翻译 | 已接 base、兼容本机 tiny，输出转写、段/词级 SRT。英文段级 SRT 已接公共 MCP 和 CLI。任意目标语及强制对齐未接。 | MCP `transcribe` 的 `task: "translate"`、CLI `transcribe --task translate` | **公共 MCP 已实测**。用本地 base 将普通话样本翻译为两条英文 SRT。FilmCraft 原生轨及 OTIO/FCPXML 伴随 SRT 也已单独验收。中英混说仍可能保留原语，译文需审校。 | 需要更高质量时再比较已支持翻译的其他多语模型。 | [Whisper](https://github.com/openai/whisper) · [faster-whisper](https://github.com/SYSTRAN/faster-whisper) · [base 权重](https://huggingface.co/Systran/faster-whisper-base) |
| Silero VAD 与粗剪 | 已接语音区间、静音粗剪及字幕重映射。本轮补齐词时码异常回退。说话人分轨未接。 | `auto-cut --detector silero`、`rough-cut` | **已优先实现**。真实语音出现零时长词，普通粗剪沿用模型原有段时码，交付两个片段、三条字幕。卡拉 OK 和显式词级转写仍要求有效词时码。 | 用多人对话和有噪声的素材量化检出，评估是否增设说话人模型。 | [Silero VAD](https://github.com/snakers4/silero-vad) |
| Demucs 音源分离 | 已接 htdemucs fp16 ONNX，人声、伴奏和四分轨。六轨和多模型集成未接。 | `separate --stems all` | **已优先复用**。实际 12 秒音乐切片在 CPU 分离，四轨送入 allin1 CUDA worker。分轨纯净度需听审。 | 有混音或旁白需求时复用现有四轨。换模型前比较串漏、瞬态和重构差异。 | [Meta Demucs](https://github.com/facebookresearch/demucs) · [ONNX 权重](https://huggingface.co/StemSplitio/htdemucs-onnx) |
| Beat This! 节拍与下拍 | 已接 final0、logmel 和节拍网格。small0 未接。 | `music-structure --backend beat-this`、`beat-apply` | **保留默认**。本机专项自检通过。派生乐段标签仍需听审。 | 低配性能受限时再对照 small0 的下拍偏差和耗时。 | [CPJKU](https://github.com/CPJKU/beat_this) · [ONNX 权重](https://huggingface.co/nilsbc/beat-this-onnx) |
| allin1 乐段结构（CUDA worker） | 已接 Harmonix 八折、节拍、下拍及段落。本轮改用已管理 ONNX 四轨和固定快照。直接复用用户预分轨、导出中间特征暂缓。 | `music-structure --backend allin1 --gpu` | **已优先实现**。原路径可命中独立 demucs-infer 缓存。隔离目录只有已管理文件、没有 HF `refs/main`，外网代理封锁，实测输出 25 拍、6 下拍和乐段。分离用 CPU，乐段推理用 CUDA。 | 用完整人声歌曲验副歌边界、长曲耗时及内存。 | [Harmonix 权重](https://huggingface.co/taejunkim/allinone) · [all-in-one-infer 分轨输入](https://pypi.org/project/all-in-one-infer/) |
| CLAP 音效检索 | 已接 HTSAT 文本与音频 ONNX、本地库排行和缓存。自动下载素材库未接。 | `sfx-search --backend clap` | **保留**。两组权重齐全，专项自检通过。授权由源音效库记录。 | 用项目样本对比命中率，再决定是否扩大索引。 | [LAION CLAP](https://github.com/LAION-AI/CLAP) · [ONNX 转换](https://huggingface.co/Xenova/clap-htsat-unfused) |
| YuNet 人脸重构图 | 已接 2023mar、场景分段和可编辑关键帧。多人身份保持与 2026may 默认切换未接。 | `auto-reframe --detector yunet` | **保留稳定版本**。本机权重和自检通过。2026may 的既有证据限于加载和检测。 | 用多脸抢焦、遮挡和切镜样本复验后再换默认权重。 | [OpenCV Zoo YuNet](https://raw.githubusercontent.com/opencv/opencv_zoo/main/models/face_detection_yunet/README.md) |
| BiRefNet-lite 前景提取 | 已接 ONNX 前景、Alpha 和 MatAnyone2 自动首帧种子。互动点选和跨切点身份追踪未接。 | `matting --backend birefnet` | **保留**。本机抠像自检通过。逐帧前景时域一致性有限。 | 用发丝、透明材质和高速运动对照时域方案。 | [BiRefNet](https://github.com/ZhengPeng7/BiRefNet) · [Lite ONNX](https://huggingface.co/onnx-community/BiRefNet_lite-ONNX) |
| RVM 人像时域抠像 | 已接 ResNet50 ONNX、recurrent state、预测前景及保留音频。通用对象分割未接。 | `matting --backend rvm` | **保留**。权重已安装，抠像自检通过。GPL-3.0 须按用途与再分发条件核对。 | 补边缘串色、长遮挡和发丝样本。 | [Robust Video Matting](https://github.com/PeterL1n/RobustVideoMatting) |
| MatAnyone2（CUDA worker） | 已接 v1.0.0 权重和 vendor、首帧遮罩或自动种子、时域 Alpha 输出。互动点选与长镜头重分割未接。 | `matting --backend matanyone2 --mask … --gpu` | **短片已通**。官方示例 CUDA 输出 12 帧 1920×1088 ProRes 4444，严格全解码。NTU S-Lab 许可默认非商业。 | 场景遮挡与长镜头单验。商业使用先核对许可或换用其他已接模型。 | [MatAnyone2](https://github.com/pq-yang/MatAnyone2) |
| Depth Anything V2 单帧相对深度 | 已接 Small ONNX、相对深度及 DoF。度量深度未接。 | `depth --backend depth-anything-v2` | **保留**。Small 权重和自检通过。单帧路线有帧间稳定性限制，其他体量许可也与 Small 有差异。 | 静帧优先用 Small，运动镜头优先验证时域路线。 | [Depth Anything V2](https://github.com/DepthAnything/Depth-Anything-V2) · [Small ONNX](https://huggingface.co/onnx-community/depth-anything-v2-small) |
| Video Depth Anything（CUDA worker） | 已接 Small 时域相对深度、DoF、前后景视差。实验性 streaming 和度量深度未接。 | `depth --backend video-depth-anything --gpu --parallax-layers` | **短片已通**。官方实拍样本 CUDA 导出两层各 16 帧 ProRes 4444，严格全解码。 | 有长镜头内存或一致性诉求时比较 streaming 与现有按段流程。 | [Video Depth Anything](https://github.com/DepthAnything/Video-Depth-Anything) |
| NeuFlow v2 光流 | 已接 mixed ONNX、方向与缩放趋势，Farneback 回退。密集光流稳像、遮挡补偿未接。 | `motion-analyze`、`shot-search --with-motion` | **保留**。本机权重及专项自检通过。当前入口侧重剪辑运动分析。 | 用真实运动接点和遮挡样本量化是否值得新增参数。 | [NeuFlow v2](https://github.com/neufieldrobotics/NeuFlow_v2) · [ONNX 转换](https://huggingface.co/bukuroo/NeuFlowV2-ONNX) |
| SigLIP 2 双语搜镜 | 已接 base 文本和图像 ONNX、选帧、检索及缓存。跨项目持久索引和视频动作级模型未接。 | `shot-search --backend siglip2` | **保留**。两组权重齐全，检索自检通过。静帧语义对快速动作和瞬时事件有局限。 | 先在真实项目做命中率评估，再扩大长期索引。 | [Google SigLIP 2](https://huggingface.co/google/siglip2-base-patch16-224) · [ONNX bundle](https://huggingface.co/onnx-community/siglip2-base-patch16-224-ONNX) |
| PyTorch worker / ORT 执行栈 | 已接隔离 torch 2.9.1+cu128 和三个 worker，ONNX 路线独立。新版 torch 栈尚未整体采纳。 | `matting`、`depth`、`music-structure`、`doctor` | **升级暂缓**。三条真实任务均命中 CUDA。CUDA 可见并不能替代实际模型测试；本版依赖兼容边界见组件表。 | 重建时对齐 torch、vision、audio 构建标签，再跑三个真实任务。 | [PyTorch 版本矩阵](https://pytorch.org/get-started/previous-versions/) · [ORT CUDA](https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html) |
| Piper 旁白（邻项） | 已接调用者提供的 piper-tts 1.8.0 和语音模型。权重不随包分发，音色克隆未接。 | `voiceover`、`timeline` 入轨 | **按需选用**。本机中文真实合成 3.878 秒、22.05 kHz 单声道。Piper GPL，Huayan 语音卡的数据集许可为 Unknown。 | 需要分发模型时选择许可明确的声音。 | [Piper](https://github.com/OHF-Voice/piper1-gpl) · [Huayan 模型卡](https://huggingface.co/rhasspy/piper-voices/blob/main/zh/zh_CN/huayan/medium/MODEL_CARD) |
| RIFE Vulkan 补帧（邻项） | 已接便携 20221029 和 rife-v4.6 等模型。按镜头自动选模型未接。 | `interpolate --backend rife --model rife-v4.6` | **保留**。实拍短段从 20 fps 到 40 fps，24 帧严格全解码。跨切点可能产生残影。 | 先按镜头分段处理，再验遮挡和慢动作的连续表现。 | [rife-ncnn-vulkan](https://github.com/nihui/rife-ncnn-vulkan) |
| RMBG 1.4 与无模型旁路 | 已接调用者提供的 RMBG ONNX。PySceneDetect、CSRT、Farneback 和 FFmpeg 回退已有。RMBG 权重不属 bootstrap 管理。 | `matting --backend rmbg`、`tracking`、`reference` | **按场景选用**。RMBG 1.4 有非商业限制，其他传统组件无需模型。 | 需要商业抠像时先核对许可适用的模型。 | [BRIA RMBG 1.4](https://huggingface.co/briaai/RMBG-1.4) · [PySceneDetect](https://github.com/Breakthrough/PySceneDetect) · [OpenCV](https://github.com/opencv/opencv) |

## 公共 MCP 与 CLI

公共 MCP 可用 `start_job` 调用 `transcribe`，在 `params` 中设置 `task: "translate"`。CLI 使用 `--task translate`。两者默认 `transcribe`。真实 stdio MCP 作业使用本地 Whisper base（CPU int8），回执为 `succeeded`，生成两条英文字幕及 UTF-8 SRT。

`language` 仍指源语，可用 `auto`。翻译需要支持该任务的多语模型，与 `word_timestamps` 互斥。原产物名 `transcript.json`、`transcript.txt`、`字幕.srt` 和 `transcript-report.json` 继续使用。翻译回执在 `params.task` 和 `info.target_language` 标明任务及目标语。普通粗剪在回执记录 `caption_timing` 和回退原因。allin1 复用原参数，并在结果中附上 `separation` 的模型与执行器信息。

allin1 的临时缓存只准备当前模型需要的权重。默认八折快照的权重合计约 10.7 MiB。同卷优先硬链接，跨卷或文件系统不支持硬链接时逐文件复制。临时缓存继续在离线模式下按固定快照解析权重。

本轮复验包括 12 项模型相关运行时自检、三条真实 CUDA worker 任务、Piper 中文旁白、显式 RIFE 补帧和 FilmCraft 字幕交付。采用公开语音测试文件、官方视频示例和署名授权音乐。识别和翻译质量、长镜头及完整连续成片以人工审阅为准。
