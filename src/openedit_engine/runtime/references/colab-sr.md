# Google Colab（google-colab-cli）云端 GPU 超分指南

用于实拍素材模糊、低清素材或 AI 生成片段分辨率不足且本机显卡（如 6GB/8GB 显存）难以胜任重型视频超分时，通过本机已安装并授权的官方 [`google-colab-cli`](https://github.com/googlecolab/google-colab-cli) 调用用户自己的 Google Colab 算力额度在云端 GPU（T4 / L4 / A100）完成超分，随后合回本地音轨、严格解码校验并写入 `.provenance.json` 来源卡片。核心离线剪辑流程不依赖本模块。

## 前置准备

1. **安装 `google-colab-cli`**：`uv tool install google-colab-cli`（引擎通过 `OPENEDIT_COLAB_CLI`、`PATH` 或 `~/.local/bin/colab(.exe)` 自动发现）。
2. **一次性 OAuth2 授权**：在终端设置代理后执行 `colab usage`，用浏览器打开授权链接并**勾选全部权限复选框（含 Colaboratory / Cloud Platform / Drive）**，把授权码粘贴回终端即可把凭据存进系统凭据库。
3. **代理环境变量**：若需要走本地代理访问 Google，确保 `HTTPS_PROXY` 在环境变量或 `%LOCALAPPDATA%/OpenEditEngine/config.env` 中就绪。

## 子命令与预设模型

| 子命令 | 作用 | 是否消耗算力额度 |
|---|---|---|
| `status` | 检查 `colab` 路径、版本与代理配置（加 `--live` 同步读取 `usage` 与 `sessions`） | 否（只读） |
| `usage` | 查询当前 Colab 算力点数余额、消耗速率与活动实例数 | 否（只读） |
| `models` | 列出支持的 Real-ESRGAN 与 SeedVR2 预设及其推荐 GPU | 否（只读） |
| `upscale` | 本地裁段 → 起云端 GPU 超分 → 下载并无损合回原音轨 → 强制关机 → 写 `.provenance.json` | **消耗 Colab 算力额度** |

### 预设模型选择

- **Real-ESRGAN（`--backend realesrgan`，默认 T4 GPU，速度快最省额度）**：
  - `realesrgan_x4`（默认）：通用实拍图片/视频 4 倍超分；
  - `realesrgan_x2`：通用实拍轻度提清 2 倍超分，边缘锐利、不易过平滑；
  - `realesrgan_general_x4v3`：`SRVGGNetCompact` 轻量 4 倍模型，配合显存内 `bicubic antialias` 下采至 2 倍（T4 上 1080p→4K 实测约 `1.05 fps`），兼顾汉字锐度与整片耗时/算力成本，适合长片整片 4K 超分；
  - `anime_6b` / `anime_video`：二次元/动漫线条与视频专用 4 倍超分。
- **SeedVR2（`--backend seedvr2`，扩散视频重建，适合极糊老片或低清 AI 视频）**：
  - `seedvr2_3b`（默认 L4 GPU）：3B FP8 扩散重建，默认短边目标 `--resolution 1080`；
  - `seedvr2_7b`（默认 A100 GPU）：7B FP8 重型扩散重建，适合严重压缩模糊的短片段。

## 传输体积、自动关机与入轨规则

- **先裁短片段再上传**：`colab upload` 走 Jupyter Contents API（内存 Base64 传输），**不要上传整部长视频**。请用 `--start` 与 `--duration` 只裁出时间轴真正用到的片段（默认 `--max-upload-mb 48` 超限会在开卡前报错拦截）；原片音频留在本地，超分完成后自动无损混流回原音轨。
- **自动停机防漏费**：未传 `--session` 时，`upscale` 会创建临时会话并在 `finally` 中强制执行 `colab stop` 销毁实例（即使中间报错也会关机）。每次实际开机前，应先用 `usage` 核对余额并向用户确认。
- **规范化入轨**：视频建议附加 `--normalize` 输出 30fps 8-bit `yuv420p` CFR MP4，生成的 `.provenance.json` 自动纳入 [素材来源核查](capabilities.md#media-prep) 与 `素材来源.md`。

## 长片全片超分与防断流实战规程

- **严禁对已压字/烧录字幕/合成转场的成品整片超分**：凡后续可能调序、改文案或精修排版的项目，必须**先对原始无字干净素材（低清原视频片段 + 关键帧底图）批量云端超分并落盘为可复用 4K 干净底片库**，再按原生 4K 画布完成转场、EffectCraft 文案与字幕合成；既保证文字/字幕真 4K 原生锐度，又让后续任何改序/改字零云端算力复出。
- **代理环境加载**：手动调用 `colab` CLI 时同样须先载入 `%LOCALAPPDATA%/OpenEditEngine/config.env` 的 `HTTPS_PROXY`/`HTTP_PROXY`（脚本已内置自动读取）。
- **先跑 2 帧 1:1 裁切 A/B 门禁**：正式开跑整片前，务必抽 2 帧含细字/材质的代表帧对比模型锐度与实测帧速，避免误选过慢模型或产生塑料蜡感。
- **显存内缩放与 uint8 回传**：非原生倍率（如 4x 模型输出 2x/4K）必须在 CUDA 上直接做 `F.interpolate(..., mode='bicubic', align_corners=False, antialias=True)` 并转 `uint8` 再回传 CPU；严禁将 8K FP32 张量回拷 CPU 用 PIL 缩放（T4 上会把每帧耗时拖慢约 2.7 倍）。
- **24–28 MB 分片传输 + SHA-256 校验**：Jupyter `/api/contents` 采用单请求 Base64 JSON 传输，大于 ~48 MB 的长片易触发代理 `ConnectionResetError(10054)`；整片上传/下载按 `24–28 MB` 切分并校验 SHA-256。
- **分段断点续跑与防重启卡死**：Colab WebSocket 代理在长执行约 17–20 分钟时可能断流；长片按 `450` 帧（15 秒 / 约 7 分钟每段）分段推理并以 `ffprobe` 帧数判定已完成段实现零损续跑；遇断流后**避免直接调用易卡死的 `colab restart-kernel`**，优先直接 `colab exec` 重连。
- **关停核验与 4K 超采样分发版**：下载校验完毕立刻 `colab stop` 并用 `colab usage` 核实 `Active assignments: 0`；可同步在本地用 Lanczos 将 4K 超分母版下采样一份高锐度 1080p 轻量分发版。
- **单会话自动分段与 503 显卡自动回退**：`colab_sr.py` 已内置脚本根路径自举，并支持 `--chunk-seconds`（单会话内按秒数自动拆段上传、逐段超分回传再无损拼合+本地混流，规避 4K 输出超 `48 MB` 触发 `10054` 断流）与 `--fallback-gpu`（临时实例遇 `L4`/`A100` HTTP 503 不可用时自动回退至 `T4`，默认开启、传 `none` 可关闭）。
