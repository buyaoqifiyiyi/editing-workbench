# 制片画布操作指南

「视频工作台」管理引擎和工具，「制片画布」管理项目、分镜、生成与审片。画布和 Agent 共用本机项目目录。两台电脑之间没有自动同步。

## 对话制片与素材画布

用户在当前对话提出需求、看图看片和提修改意见。Agent 将关键图片和带声音、字幕的试看片直接展示在对话中。用简短说明标明版本或镜头，用户可以直接描述想改的地方。仅在需要定位歧义时追问。

制片画布显示参考图、提示词、视频和生成结果的关联。「生成进度」列出当前项目的任务、状态和分币种预估费用。「API 渠道」管理供应商、密钥与模型目录。先同步目录，自定义渠道缺少报价时可在「模型与价格」下填写模型 ID、单价、币种和计价方式。渠道报价优先于本地估价。密钥在本机输入，不要把凭据贴到聊天或写入项目文件。

Agent 通过下列命令读取或维护同一份配置。示例使用自定义视频渠道和每秒单价。移除本地估价用 `model-rate --provider studio --model river-video --clear`，不会删除渠道目录。

```sh
openedit media-api providers --include-models
openedit media-api model-rate --provider studio --model river-video --amount 1.25 --currency CNY --mode per_second
openedit media-api estimate --provider studio --model river-video --duration 6
```

## 从剧本到分镜

Agent 把分镜保存为 UTF-8 的 `shots.json`，通过引擎导入。已有 `openedit.paper_edit.v1` 可直接导入。若只有故事梗概，先按[策划指南](../guides/planning.md)定人物和行动，再拆镜头。

```json
{
  "series": "河流日记",
  "episode": "01",
  "director_intent": "用水声把码头和船舱连起来",
  "cast_bible": {"pilot": "黄雨衣，蓝色帆布袋"},
  "canvas": {"width": 1920, "height": 1080, "fps": 24},
  "budget": {"credits": 100},
  "shots": [
    {"id": "E01-S01", "order": 1, "duration": 3, "source_in": 0.5, "script": "清晨，小舟驶离码头"},
    {"id": "E01-S02", "order": 2, "duration": 2, "script": "船夫收紧湿缆绳", "audio_bridge": "延续水声"}
  ]
}
```

镜号在项目内唯一。导入同一镜号会合并，保留原版本、批注和其他集，不会删除缺席的镜头。排序用 `order`，相同时按画布横纵坐标。时长取整到项目帧率。系列设定、角色表与导演意图用于交接，需要模型看到的约束应写入镜头提示词或选择参考素材。预算按整个项目累计，导入新的 `budget` 会替换限额。

```sh
openedit canvas create-project --id river --title River
openedit canvas import-shots --project river --shots shots.json
openedit canvas progress --project river --episode 01
```

## 生成、重拍与复用

Agent 根据镜头选用已配置的渠道、模型和已采用的角色图、视频或音频。参考可以跨集。检查提示词、上传范围和报价后自行决定是否提交。参考上传需要已配置的上传器。也可以用下列命令预检或登记本地素材。

```sh
openedit canvas upsert --project river --id pilot --kind image --file pilot.png --approved
openedit canvas generate --project river --id E01-S01 --provider PROVIDER --model MODEL --from-shot --ref-node pilot --dry-run
openedit canvas upsert --project river --id E01-S01 --kind video --file river.mp4
openedit canvas upsert --project river --id E01-S02 --kind video --file rope.mp4
```

预检不会上传和扣费。真实生成须先获授权，去掉 `--dry-run` 时建议同时设置单次上限 `--budget`。本机账本记录预估费用，实际收费以供应商为准。未知报价无法通过有限预算。任务失败或提交结果未知时保留估算占用，避免超支。只有明确要付费重拍时才用新 `--idempotency-key`。

中断后先查 `canvas progress`，有远端任务号或已保存下载结果时用 `openedit canvas resume --project river --job-id JOB_ID`，只继续原任务。遇到 `submission_unknown` 先核对供应商后台，禁止直接重发。不要分享凭据、签名链接或生成账本。

## 资产变更反查与替换门禁

收到换景、换造型或换核心产品/道具修改时，先带用户原话跑 `openedit prompt-craft route --brief "<用户原话>" [--stage edit] [--project-dir <项目目录>]` 查看 `asset_change`（核心视觉资产变更回退第 1 阶段，推翻故事回退第 0 阶段）；改图前先只读反查全片所有共用该资产的镜头（含非相邻及跨集镜头），再登记新版实图并交用户确认与重算预算：

```sh
openedit canvas progress --project river --impact-asset E02
openedit canvas upsert --project river --id E02-v2 --kind image --file E02_v2.png --replaces E02 --approved
openedit canvas update-node --project river --id E01-S02 --approved true --confirm-assets
```

- `--impact-asset <资产ID>` 可重复传入，按显式 `shot.asset_nodes`、结构化字段与画布边反查受影响镜头、已锁定镜头、跨集镜头与同场景候选，绝不波及无关场景。
- 同一视觉资产采用新版本、撤销采用、本地文件被改，或新视觉资产经 `--replaces <旧ID>` 采用后，所有受影响已采用视频在 `canvas progress` 中持续记为 `pending: review_assets` 并移出 `ready`，正常 `export-plan` / `produce` 会拒绝放行过期素材（`--draft` 可跳过）。已锁定镜头保持锁定，绝不自动解锁。
- 修复过期镜头仅两条路径：① 按新版已采用资产重拍并采用新 take（须同步更新 `shot.asset_nodes`）；② 经实看确认保留旧版后，在上游依赖全部可用时显式运行 `update-node --approved true --confirm-assets` 重新确认。切换回旧 take 不会洗掉过期状态。
- 生片发前门禁在上传与扣费前自动拦截：禁止传入已过期/被取代资产、禁止新旧混传或借旧路径/拷贝图绕过、禁止仅写进提示词或 `connect_from` 而不实际传入已采用 `--ref-node` / `--ref-image`；`--force` 不可绕过资产门禁。每次提交的参考快照按独立 `job_id` 存入本地生成台账，`canvas resume` 恢复时沿用原任务快照；遇到 `submission_unknown` 仍先核对渠道账单，严禁直接重发。

## 制片预检、结构性重拍与任务恢复

分镜 JSON 支持下列结构化预检字段（`prompt-craft route/lint/compile`、`paper_edit` 与 `canvas import-shots` 共享离线校验，`canvas generate` 发前门禁自动生效；独立网页渠道无法由本地代码直接拦停，须先运行同一预检再下单）：

```json
{
  "production_scope": "new_film",
  "target_duration_sec": 60,
  "reserved_sec": 4,
  "active_shot_allowlist": ["E01-S01", "E01-S02"],
  "libtv_reviews": {
    "project_id": "proj-demo",
    "director_run_id": "run-dir-1",
    "lighting_run_id": "run-lit-1",
    "director_receipt": "_work/director_r1.json",
    "lighting_receipt": "_work/lighting_r1.json",
    "adoption": "采纳导演四拍因果与光影三层光锁，拒绝全屏硬切"
  }
}
```

- **容量与双评审门禁**：单镜可填实测试读时长 `speech_duration_sec` 覆盖估算；新片/重大重拍（`production_scope: new_film|major_reshoot` 或多镜带交付目标/导演意图）须提供两轮独立纯文字回执（`autoGenerate: false`、`status: completed`、`isTerminal: true`、不同 `runId` 与 `skill.templateUuid`、仅限分镜本地目录相对路径或脱敏内联对象），或写明 `status: "unavailable"|"user_skipped"` 与具体 `reason`。剧本/镜头实质改写会使旧回执指纹自动失效，`--force` 不可绕过资产、双评审或明确容量冲突；非有效清单内的废弃历史镜会被排除在生成、统计与导出之外。
- **结构性穿帮定向重拍（`--review-action`）**：普通 `--comment` 不会取消采用；发现错人错物、肢体/口型/因果硬伤或群演僵直时显式执行 `reshoot`，自动撤销该 take 采用资格并拦截重新采用或 `--confirm-assets` 绕过（保护其他已采用 take 与锁镜历史）；仅轻微可剪修瑕疵用 `post_fix`：

```sh
openedit canvas update-node --project river --id E01-S02 --review-action reshoot --time-sec 4.2 --comment "群演突然静止且道具换手穿帮，须回源重拍"
openedit canvas update-node --project river --id E01-S01 --review-action post_fix --time-sec 0.1 --comment "首帧边缘 2 帧残影，后期裁切首部即可"
```

- **计费安全恢复（`canvas progress` → `job_recovery`）**：`submitted`/`downloading` 且带 `task_id` 优先 `canvas resume`；`submitting`/`submission_unknown` 标为 `verify_billing_hold`（先核账守预算，严禁重发）；确认提交前失败可核对已授权登录网页渠道报价后推进；同类连续失败 `>=2` 次触发 `escalate_to_lead`，停止自动重试并由主执行人接管。

## 审片、交接与还原

Agent 负责比较候选版本和临时选用。修改前读取历史批注与对话意见，注意区分批注所属的版本。按用户意见局部重拍并重新导出，保留已锁定镜头，内部选用与用户验收分开记录。最终交付使用本地采用文件。

```sh
openedit canvas update-node --project river --id E01-S01 --approved true
openedit canvas update-node --project river --id E01-S02 --approved true
openedit canvas history --project river
openedit canvas progress --project river --since 3
```

交接给其他 Agent 时附项目 ID、集数、修订号和上次交付目录。并发修改带 `--expected-revision`，冲突时先重新读取。历史保留最近 30 次修改。用 `canvas restore --project river --revision N --expected-revision M` 新建还原版本，M 取当前修订号。若 JSON 损坏，先用 history 检查 last_saved_revision。恢复会备份损坏原件并保留当前预算和任务账本。外部媒体不在快照中，保留素材原件。

## 字幕、配音与音乐

Agent 用 `canvas upsert --project river --id narrator --kind asset --file narration.wav --approved` 登记音频，再为分镜设置 `voice_node` 为 `narrator`。分镜 JSON 还支持 `subtitle`、`music_node`、`sfx_node`、`original_volume`。各音轨用对应的 `voice_in`、`voice_volume` 等字段指定音频入点与音量。音频在镜头结束或素材用尽时截止，跨镜头连续配乐应在导出的多轨工程中编排。将带字幕和混音的导出草稿发到对话中审看。

## 剪辑与交付

`canvas export-plan` 透传分镜的 `clips[].editorial`（`shot_id`、`scene_id`、`entry_bridge`、`audio_bridge`、`cut_motivation`、`bridge_track`、`required_speech`、`voice_source`）、顶层 `art_direction` 与原生 `clips[].transition`；具体精剪、独立声桥与视觉版式按[剪辑指南](../guides/editing.md)与[计划格式](plan-format.md)执行。`canvas produce --draft` 输出 `draft.mp4` 并可跳过待审镜头；非草稿 `canvas produce` 默认输出待审版 **`review.mp4`**（`delivery_ready: false`、`release_stage: "review_only"` 或 `"blocked"`），且在计划含原生转场或 `shader_fx` 时自动从 `--incremental` 退回常规全分辨率构建。正式交付须经人工连续视听与 `openedit editorial-ops finalize` 独立验收。

```sh
openedit canvas export-plan --project river --episode 01 --out edit-plan.json
openedit canvas produce --project river --episode 01 --out cut-v1 --incremental
openedit canvas produce --project river --episode 01 --out cut-v2 --previous cut-v1
```

增量模式限画布生成的全分辨率硬切工程（含原生转场或 `shader_fx` 时自动退回常规全分辨率构建并在 `delivery.json` 记录 `incremental_fallback_reason`）。保留 ProRes 分段会增加磁盘占用。素材哈希、画幅、入点、帧区间或工具变化会使对应分段失效。每次重新编译可编辑工程、混音、编码和解码质检。若手工改过工程，继续在原工程剪辑，避免用画布重建覆盖手工改动。

查看 `delivery.json` 中的 `segments`、`omitted`、`issues`、`review_actions` 与 `creative_review`。按镜号和 `source_sec` 回看素材，全片响度问题按整片处理。交付要带工程、素材及审片报告；自动检查通过后仅代表待审版技术就绪，须经六视角审查、人工连续视听与用户终审确认后执行 `openedit editorial-ops finalize` 方可产出正式交付回执。
