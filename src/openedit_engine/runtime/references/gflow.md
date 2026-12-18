# Google Flow（gflow-cli）可选联动指南

用于实拍素材缺少 B-roll 空镜、装饰贴图或相邻镜头缺过渡时，通过本机已安装的 [`gflow-cli`](https://github.com/ffroliva/gflow-cli) 调用用户自己的 Google Flow 账号生成图片或视频，完成 `ffprobe` 校验、可选 CFR 规范化与 `.provenance.json` 来源登记后进入 FilmCraft / EffectCraft 剪辑流程。核心离线剪辑流程不依赖本模块。

## 前置准备

1. **安装 `gflow-cli`**：`uv tool install gflow-cli`（引擎通过 `OPENEDIT_GFLOW_CLI`、`PATH` 或 `~/.local/bin/gflow(.exe)` 自动发现）。
2. **一次性交互登录**：由用户本人在图形界面终端执行 `gflow auth login --browser chrome`（引擎严禁自动拉起登录弹窗）。
3. **代理出口一致**：若网络需要代理，确保 `GFLOW_CLI_BROWSER_PROXY` 与 `HTTPS_PROXY` 指向同一个本地代理端口（如 `http://127.0.0.1:7897`），避免同一会话出现双 IP 出口。`openedit gflow status` 会自动检测两项是否对称配置。

## 子命令说明

| 子命令 | 作用 | 是否扣积分/配额 |
|---|---|---|
| `status` | 检查 `gflow` 可执行路径、版本与代理配置（加 `--live` 可连带跑 `auth list` 与 `doctor`） | 否（只读） |
| `credits` | 读取当前账号或全部档案的 Flow Veo 积分余额 | 否（只读） |
| `models` | 列出支持的图片/视频模型并附带即将停用提醒 | 否（只读） |
| `image` | 生成 1–4 张图片（无 `--ref` 走 `t2i`，带 `--ref` 走 `i2i`），校验并写入 `.provenance.json` | 计入每日图片配额（不扣 Veo 积分） |
| `video` | 生成视频（`t2v`/`i2v`/`r2v`），带排他防重发尝试锁；可加 `--normalize` 自动转为 30fps CFR H.264/AAC | **消耗 Veo 积分** |
| `bridge` | 从本机视频 `--from-video`（及可选 `--to-video`）用 FFmpeg 抽取干净首尾帧 PNG 并推断横竖屏比例；不传 `--prompt` 时仅抽帧 | 不传 `--prompt` 免费；传 `--prompt` 则走 `i2v` **消耗 Veo 积分** |

## 费用、风控与模型建议

- **Nano Banana 3 与双渠道分工**：生图现已支持 **Nano Banana 3**（`--model nano3` / `nano-3`，需 `gflow-cli >= 0.116.0`，最多支持 **14 张参考图**，计入每日 Flow 图片配额、不扣 Veo 积分）；工作台 `openedit gflow image` 覆盖 `t2i` / `i2i` 生图并已同步 14 种图片画幅（`gflow-cli >= 0.118.0` 新增 `8:1`/`4:1`/`21:9`/`3:2`/`5:4`/`1:8`/`1:4`/`2:3`/`4:5`，实验性传输通道使用下拉画幅会以退出码 `36` 拒绝），而 `gflow-cli >= 0.117.0` 原生新增 `gflow image layers`（补全背景 + 透明 RGBA 前景 PNG 拆层）、`gflow image svg`（可编辑 `<text>` 分层 SVG + 伴随 RGBA PNG，支持 `--embed`，需 Google AI 付费计划、不扣 Veo 积分），以及 `0.118.0` 的 `gflow data usage`（每日配额计数与预计重置时间）、`gflow video edit --count 1-4` 与 `--provider gemini`（按独立 Gemini API Key 计费），需要时按需直调原生 CLI。当主体带有复杂密集中文品名/小字时，仍须做 1:1 汉字裁切核验，或走对汉字更稳的 2K 生图渠道（如本机 `rhTV` MCP `Seedream 5.5`）出母版后再送入 Flow `video` 做 `i2v`，避免浪费 Veo 积分在错字素材上。
- **调用前确认授权**：任何会提交生成（尤其消耗 Veo 积分的 `video` 或带 `--prompt` 的 `bridge`）前，必须先得到用户明确授权，并先用 `credits` 核对余额或通过 `--max-credits` 设上限；不满足条件或中途失败时绝不自动重试。
- **停用与默认模型**：Flow 已于 **2026-12-07** 停用 `omni-flash`、`veo-fast` 与 `veo-quality`，并将于 **2026-12-22** 停用 Nano Banana Pro（`nano-pro`）；视频优先使用 `veo-lite`（默认）或 `omni-1.2`。图片默认保持 `nano2` 向后兼容，已升级 `gflow-cli >= 0.116.0` 时推荐显式选用 `--model nano3`。
- **输出目录隔离**：`--out` 必须位于引擎源码及 Skills 目录之外；同目录已存在同名成片或 `.provenance.json` 时会拒绝覆盖。
- **规范化入轨**：FilmCraft 主轨建议对生成的 AI 视频加 `--normalize`（默认 30fps 8-bit `yuv420p` CFR），生成 `.provenance.json` 后随计划一起进入 [素材来源核查](capabilities.md#media-prep) 与 `素材来源.md` 台账。
- **非官方接口边界**：`gflow-cli` 自动化 Google Flow 网页与私有接口，存在触发风控拦截或因前端改版报错的风险，应控制频率并保留重试决策给用户。

## 实战运维防踩坑守卫（2026-12-04 实测）

1. **跳过启动更新自检防退出码 33**：批处理或命令行调用前预设环境变量 `GFLOW_CLI_UPDATE_CHECK=0`，避免远端更新检测卡顿或非零退出中断流水线。
2. **所有调用严格串行（禁并发浏览器配置锁）**：多个镜头或图片生成任务必须按队列串行提交，并发调用会直接触发 `ProfileLockedError`。
3. **迁移宿主模型参数边界**：`veo-lite` 在当前宿主不支持强传 `--duration` / `--resolution`（触发参数校验报错但不扣费，按默认配置提交即可）；需要多图参考锁相与精确 `4s / 16:9` 控制时选用 `omni-1.2`（`--duration 4 --aspect 16:9`）。
4. **`MediaDownloadError` 免费拉回守卫**：若日志显示 `charged: "yes"` 云端已扣费成片，但因代理波动在 `flow-content.google` 下载阶段报错，**严禁重发 `video` 重新生成**；直接取回回执中的 `media_id`，改用 `gflow data download --out <dir> --json <media_id>` 免费重试拉回本地。
5. **`--initial-frame` 画质与画幅门禁**：`openedit gflow video` 会自动探测本地输入帧分辨率与画幅；若低于 `1280×720` 或与目标画幅偏差超 20%，会输出 `nano3` 重绘警告。严禁把低清糊图直接送入 `i2v`，应先用 `gflow image --model nano3 --ref <原图>` 二次高清重绘到 2.7K 并 1:1 核对文字。
6. **免费原生 `1080p` 增强**：视频生成后可用 `gflow video upscale <mediaId> --scale 1080p` 免费拉取原生增强版（仅 `--scale 4k` 消耗积分；若某条返回退出码 `22` 表示暂未提供该档位，回退使用原片高质量放大）。
7. **视频转绘白模实操红线**：网页端做参考视频转绘前先开启「返回无声视频（`return-silent-videos`）」避开 99% 音频报错；`<1.5s` 短切镜改用 `openedit whitebox analyze` 拆镜并抽干净白膜首尾帧走 `gflow video --initial-frame ... --end-frame ...`，最后用 `openedit whitebox assemble` 提速拼回与无损合声。

## 与半调纸拼贴 B-roll 工作流联动

当口播或解说出现无法实拍或截屏的抽象概念句时，可将 `gflow image --model nano2` + `gflow video --initial-frame ... --end-frame ... --normalize` 接入 **三闸门审批流程**（先确认隐喻 → 再确认拼贴静帧 → 最后生成首尾帧组装动画），详见 [半调纸拼贴 B-roll 工作流](collage-broll.md)。

## `T2V` / `R2V` / `I2V` 选型红线（防商业片死板）

- **Flow `Ingredients to Video`（`gflow video --ref ...` = `r2v`）**：用于产品宣传片、美妆与品牌广告——参考图只锁产品/人物外观基因，机位与流体动态由文本释放，**禁止商业片每段先画分镜首帧再走 `i2v`**。
- **Flow `Frames to Video`（`--initial-frame` / `--end-frame` = `i2v`）**：仅用于短剧/漫剧同场尾帧接力、密集中文包装特写或明确起止点过渡桥接；纯液体/蒸汽/空镜直接走 **`t2v`**。详见 [AIGC 全片型工作流](aigc-production-workflows.md)。
