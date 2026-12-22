# 本机 MCP 接口（openedit-engine）

## Codex 侧栏

在已安装本仓库引擎、Node.js 和 Codex 的电脑上，从仓库根目录运行以下两条命令。自定义虚拟环境可用 `OPENEDIT_ENGINE_PYTHON` 指定解释器。

```sh
codex plugin marketplace add ./adapters/codex
codex plugin add openedit-panels@openedit-local
```

制片画布显示参考素材和生成结果的关联。「生成进度」按项目显示任务与各币种的预估费用。「API 渠道」管理供应商、模型目录及自定义单价。Agent 与面板共用本机配置，使用 `media-api providers --include-models` 读取脱敏配置，用 `media-api model-rate` 设置自定义模型估价。

审图和审片在当前对话中进行。Agent 通过引擎执行[制片工作流](../src/openedit_engine/runtime/references/production-canvas.md)。使用前可运行 `node adapters/codex/openedit-panels/start.cjs --check` 检查引擎兼容性。

重新打开 Codex 后，可在全局侧栏或对话侧面板的新增标签菜单中选择「视频工作台」和「制片画布」。本地插件通过 `--codex-panels` 复用引擎的界面和项目目录，保留原有 Agent 剪辑连接。升级引擎时请使用含此参数的版本。可用 `codex plugin list -m openedit-local --json` 检查是否已启用。入口声明遵循 [OpenAI MCP Extensions](https://github.com/openai/mcp-extensions/blob/main/docs/spec.md#mcp-app-entrypoints)。

## 引擎连接

使用官方 Python SDK `mcp` 仅运行本机 **stdio** 传输，不监听 HTTP 端口、不启动任何 GUI 应用、不读取 Agent 私人凭据。仅在调用方显式触发 `music-edit analyze` 或 `music-edit review` 时，才会按使用者单独配置的专用 API 端点发送选定音视频并发起模型请求；剪辑和媒体探测在本地运行，版本检查会访问 GitHub。见 [原生视听与音乐编排](../src/openedit_engine/runtime/references/music-edit.md)。

Agent 可在 `craft_session` 打开会话时传入 `backend` 和已启用的本地 `bridge_port`，连续操作该窗口并直接接收截图。会话打开时会探测窗口是否可达，关闭会话时只断开连接。一次性的调用也可向 `start_job` 的 `craft-tools` 操作提供端口。连接已有窗口时省略 `project`。FilmCraft 与 EffectCraft `>= 0.27.0` 的控制通道均要求两端使用同一个控制令牌（EffectCraft 使用 64 位十六进制 `EFFECTCRAFT_CONTROL_TOKEN` HMAC 握手）。省略端口时使用无头会话（EffectCraft `>= 0.27.0` 由工作台自动传入 `--headless` 与 `--automation-write-root`）；仅供界面执行的命令会提示连接桌面。

**本地权限**　为跨目录读取素材和保存工程，EffectCraft 0.27 无头自动化默认可读写当前账户有权限访问的本地磁盘目录。仅在可信的 Agent 会话中使用，执行外来 JSX 或命令前先核对其文件操作。

[EffectCraft 控制协议](https://github.com/storytold/effectcraft/blob/v0.27.0/docs/control-protocol.md) · [FilmCraft 控制协议](https://github.com/storytold/filmcraft/blob/v0.21.0/docs/control-protocol.md)

```json
{"action":"open","backend":"effectcraft","bridge_port":9278}
```

用返回的 `session_id` 调用 `list` 和 `call`。EffectCraft 可用 `execute_command` 执行 `window.panel`、用 `screenshot` 返回窗口 PNG。FilmCraft 可用 `ui_screenshot`。窗口上的编辑和保存仍使用对应后端的原生工具。

在 EC 无头会话中，调用 `execute_command` 并传入 `{"command":"comp.flowchart"}` 可读取工程中的合成、素材及图层来源关系。`comp.miniFlowchart` 只取当前合成与直接引用方、直接来源。返回的 `graph.nodes` 给出项目 ID，`graph.edges` 将每个图层连到来源。相同素材在两个图层中出现时会返回两条边。此查询也可作为 `craft-tools` 调用列表中的单步使用。

同一次 `craft-tools` 调用中，后续步骤可以直接使用前一步返回的 ID。例如在 FilmCraft 创建两级素材箱时，将以下数组作为 `calls` 传入。

```json
[
  {"tool":"command_run","arguments":{"id":"file.newBin","params":{"name":"素材总箱"}}},
  {"tool":"command_run","arguments":{"id":"file.newBin","params":{"name":"精选","parent":null}},
   "bindings":[{"from":[1,"bin"],"to":["params","parent"]}]}
]
```

`from` 的第一项是已执行的步骤编号（从 1 开始），后续各项是结果的字段名或数组下标（从 0 开始）。仅给步骤编号可复制整个结果。`to` 指向本步 `arguments` 内预留的 `null`，复制时保留值类型。工作台在执行前检查所有目标位置和步骤编号。如果运行时缺少指定的结果字段，工作台报告出错步骤并停止，先前已执行的编辑仍然生效。需要保存工程时，在步骤末尾调用对应的保存工具。

查询命令模板时，例如给 `start_job` 传 `{"operation":"craft-tools","params":{"backend":"effectcraft","command_filter":"effect.manage"}}`。若已打开的旧连接报告 `Unknown parameters: command_filter`，可在同一工具传 `{"operation":"craft-tools","arguments":["--backend","effectcraft","--command-filter","effect.manage"]}`，或重新连接 MCP 以刷新结构化参数。任务完成后读取 `commands[].alternative_calls`。

## 启动与客户端配置

下面的示例需将 <用户名> 替换为本机用户名。可使用脚本命令 `openedit-mcp`，也可直接使用虚拟环境 Python 启动模块 `openedit_engine.mcp_server`：

```json
{
  "mcpServers": {
    "openedit-engine": {
      "command": "C:/Users/<用户名>/AppData/Local/OpenEditEngine/venv/Scripts/python.exe",
      "args": ["-m", "openedit_engine.mcp_server"]
    }
  }
}
```

- 默认任务状态持久化目录为 `%LOCALAPPDATA%\OpenEditEngine\jobs`（可用环境变量 `OPENEDIT_ENGINE_STATE_DIR` 覆盖，也可在启动参数末尾传入 `["--state-dir", "<绝对路径>"]`）。状态目录应位于源码与 Skill 包之外。

## 受控工具

连接时，MCP 在后台只读[工作台的 GitHub Releases](https://github.com/buyaoqifiyiyi/editing-workbench/releases)。调用 `describe_operations` 并查看 `workbench_release`，其中 `installed_version` 是本机版本，`latest_tag` 是已发布的正式版，`url` 是发布页。`update_available` 表示有新版可供安装，`no_stable_release` 表示尚无正式版。此入口仅检查并提示。成功检查缓存 24 小时，联网失败后 1 小时内复用失败记录，到期后在下次连接时重试。离线使用可加启动参数 `--no-release-check`。

| 工具 | 用途 |
|---|---|
| `craft_session(action, ...)` | 在同一个 FC 或 EC 会话中分多次编辑、预览、撤销和保存。通过 `open` 获取 `session_id`，可传 `bridge_port` 连接已有窗口。用 `list` 发现工具，`call` 执行并接收结果或 PNG，`close` 释放会话。 |
| `multicam_preview(frame, out, project?, session_id?, page?, cell_side?, layout?)` | 传入已保存的 FC 工程路径或活动 FC 会话 ID，返回指定帧各机位的节目画面、机位名称和当前选择。`missing_media` 列出工程离线素材，只有当前帧渲染到离线占位画面的机位带 `offline_warning` 和图上 `OFFLINE` 标记。帧号和页码从 0 开始，`out` 使用新目录。 |
| `effectcraft_layout(session_id, layers, action, edge, to?)` | 在活动 EC 合成内对齐或分布图层。传 `get_comp` 返回的图层 ID，回执列出实际移动及跳过的锁定层。改动可以在原会话撤销。已保存工程使用 `start_job` 的 `effectcraft-layout` 操作，传入 `project` 和新的 `out` 工程路径，可选 `comp` 指定合成 ID。 |
| `describe_operations(operation=None, include_backends=False)` | 返回纯开源白名单操作说明、全部白名单操作（含 `bootstrap` 分层工具/模型初始化、`music-structure` 乐段分析、`sfx-search` CLAP 音效检索、`interpolate` Vulkan RIFE 补帧、`depth` 时域深度与 2.5D 视差、`shot-search` SigLIP 2 双语搜镜、`shader-fx` ModernGL 转场/滤镜、`auto-cut` 气口粗剪、`matting` AI 抠像、`sfx`、`motion-analyze` NeuFlow v2 与 AgX/ACES LUT、`audit` 端到端项目质检等）的结构化参数 Schema（`operation_schemas` 100% 覆盖）、会话任务限额（`job_limits`）及本地指南注册表；传 `operation` 聚焦单操作；传 `include_backends=true` 附带只读检测开源后端可用性（FilmCraft / EffectCraft / FFmpeg） |
| `read_guide(name)` | 读取打包注册的内置指南与参考文档（最多返回 `128Ki` 字符并清晰标出 `truncated`）；拒绝任意文件系统路径或符号链接越界 |
| `search_knowledge(query, limit=5)` | 在捆绑指南/参考库中执行按小节 Okapi BM25（`k1=1.2, b=0.35`）本地检索，返回指南名、小节标题/行号、`anchor`、局部多行 `context` 与关联 `capabilities` 锚点提示（`capability_hints`） |
| `start_job(operation, arguments=None, params=None, timeout_seconds=1800)` | 经核心 `command_for` 白名单校验启动独立进程任务（`arguments` 数组与结构化字典 `params` 二选一），返回 `job_id`；`job_id` 仅代表已启动，不代表完成 |
| `job_status(job_id)` | 查询任务当前状态（`running`/`cancelling`/`timing_out`/`succeeded`/`failed`/`cancelled`/`timed_out`）、返回码、日志尾摘录及日志文件位置；已被 LRU 淘汰的终态任务返回磁盘目录提示 |
| `read_job_output(job_id, stream='stdout', offset=0, limit=32768)` | 按 Unicode 字符偏移分页读取终态任务的受限 `stdout`/`stderr` 日志（`limit` in `1..65536`）；任务尚未完成时返回 `not_ready` |
| `preview_frame(project, seconds, out, max_side=1280)` | 按指定时刻返回当前工程的合成 PNG，尺寸上限可调至 2160 像素。 |
| `desktop_screenshot(backend, bridge_port)` | 从已启用本地控制端口的 FC 或 EC 窗口读取当前画面，直接返回 PNG 图像。 |
| `caption_review(project, text, out, occurrence?, replacement?, position?, start_frame?, end_frame?)` | 按完整原文在当前序列定位，返回字幕时间、图层信息和合成 PNG。重句用从 1 开始的 occurrence 区分。原生字幕可改起始帧和排他结束帧；只给一端时保留另一端。支持改字和图形文字定位，编辑后另存 revised.fcproj。out 使用新目录。 |
| `cancel_job(job_id)` | 终止所属子进程树（Windows 下通过 Job Object 收割）并等待结束后返回 |

## 并发、队列与进程树隔离

FC 的 `craft_session(action=open)` 可传 `data_dir` 指定无头配置目录。后续会话和 `craft-tools` 使用同一目录可复用自定义导出预设。要继续管理正在执行的原生导出队列，请沿用原 `session_id`。

`timeline`、`stabilize` 与 `resume-export` 均通过现有的 `start_job(operation, params)` 调用。例如，`{"operation":"resume-export","params":{"project":"D:/cuts/edit.fcproj","work":"D:/cuts/export-checkpoints","codec":"av1","bit_depth":10}}`。服务重启后，用同一组参数创建新的导出任务；新任务核对磁盘检查点并接续渲染。

配置本地 Piper 后，可调用 `start_job(operation="voiceover", params={"text":"欢迎来到海边。","model":"D:/voices/zh_CN-huayan-medium.onnx","out":"D:/cuts/旁白.wav"})`。用 `timeline` 查看空音轨，通过编辑操作 `audio.placeFile` 指定 WAV 路径、轨道 ID 和起始帧。服务启动环境可设置 `OPENEDIT_PIPER` 和 `OPENEDIT_PIPER_MODEL`。

- 同一 MCP 会话允许最多 **2 个** 并发活动子任务；内存中按 LRU 保留最近 **128 个** 任务句柄，满额时**仅淘汰最早访问的终态任务**，保留全部活动任务句柄，且被淘汰任务的磁盘日志目录（`stdout.log`、`stderr.log`、`result.json`）保持不删。
- 单任务默认超时 1800 秒（可设置正数至 7200 秒），每个流磁盘日志上限 `1 MiB` 并如实标记截断。
- Windows 使用 `CREATE_SUSPENDED` 创建子进程并绑定 `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` Job Object 后再用 `NtResumeProcess` 放行，关闭会话或调用 `cancel_job` 时连同 FFmpeg / FilmCraft / EffectCraft 子进程一并清理。
- 所有任务传递绝对路径参数，`succeeded` 仅代表进程退出码 0，仍须读取完整结构化输出核实 `build-report.json` 与 `strict_decode`。
