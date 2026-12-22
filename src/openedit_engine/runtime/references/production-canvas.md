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

`canvas export-plan` 生成采用版硬切时间线，声桥和剪辑动机写入备注，具体混音和特效按[剪辑指南](../guides/editing.md)制作。`canvas produce --draft` 可跳过待审镜头，正式交付要求本集镜头全部采用并可读取。命令行指定新目录。

```sh
openedit canvas export-plan --project river --episode 01 --out edit-plan.json
openedit canvas produce --project river --episode 01 --out cut-v1 --incremental
openedit canvas produce --project river --episode 01 --out cut-v2 --previous cut-v1
```

增量模式限画布生成的全分辨率硬切工程。保留 ProRes 分段会增加磁盘占用。素材哈希、画幅、入点、帧区间或工具变化会使对应分段失效。每次重新编译可编辑工程、混音、编码和解码质检。若手工改过工程，继续在原工程剪辑，避免用画布重建覆盖手工改动。

查看 `delivery.json` 中的 `segments`、`omitted`、`issues`、`review_actions`。按镜号和 `source_sec` 回看素材，全片响度问题按整片处理。交付要带工程、素材及审片报告。自动检查通过后仍需人工连续视听。
