# 导演创作、提示词优化、真实作品检索与 A/B 对照指南（`prompt-craft`）

> 适用范围：覆盖动作打斗、情感文戏、悬疑惊悚、商业广告、时尚人像、科幻奇幻、漫剧动画、纪录片、MV 与生图/局部改图的**全片型导演简报**、**真实作品离线案例检索**、**资产适用性判断**、**知识调用完整性核查**、**模型可执行性校验**、**实拍反馈闭环**与 **A/B 对照评估**。
> 能力三态标注：提示词分析、反向语义约束守卫、知识完整性核查、本地 SQLite 案例/语料检索与 A/B 规则对照为 **`executable`**；本地 SigLIP 2 ONNX 图文对照与中心区光流/帧差运动线索为 **`approximation`**；开源方法借鉴、公开画布统计口径与成片艺术审美判定为 **`reference`**（**所有自动指标均不替代真实连续播片与人工审美验收**）。

## 1. 职责分工与四层架构（程序辅助，Agent 主导创作）

1. **规范层（`knowledge_router.py`）**：按简述/分镜自动路由全部必需专业主题（截断前保留全量 `required_topics`），输出逐主题覆盖状态 `coverage`，任何未覆盖核心专业或检索降级均标 `needs_review`，杜绝“只查运镜光影却漏掉动作/表演”。
2. **真实案例层（`prompt_corpus.py` + `prompt_direction.py`）**：
   - 离线私有语料库 `prompt_corpus.sqlite3`（位于引擎数据目录，与用户经验库隔离，无库时优雅只读降级、不自动创建）：按 `resourceMeta.items[].durationSec` 优先核对**实际资源时长**（与 `settings.duration`、`params.duration` 历史默认 5 秒严格分离，杜绝默认时长污染），仅存脱敏结构化特征与可迁移要点，不存原始全文、URL、密钥或个人隐私；
   - 随包内建匿名/出处明确的结构化范例（覆盖 10+ 创作类型与复合题材），保障无私有语料的普通用户开箱可用；
   - `star-video2.5*` 样本在匹配 `seedance-2.6` 时一律明标**跨版本参考**，公开画布节点统一标 `unverified_public_canvas_node`（正片采用与效果未证实）。
3. **导演转译与资产判断层（`prompt_direction.py`）**：默认挂载于 `prompt-craft route / compile / lint / optimize`。将抽象导演/动画术语转译为可见画面行为（刺激→眼神先行与眉眼/口角变化→支撑发力与受力回弹→发衣滞后）、空间起终点与物理后果；按**分模型 × 分题材**给出差异策略（明确**保护高冲击动作的速度反差与失控感**，不把动作戏一律磨平为“沉稳/平顺”；商业静物与文戏按需控光留白；未知模型回退中性）；延续“角色多视图 + 环境空景，必要时才用关键帧”原则，对高表演动画默认不自动推荐白模视频参考（仅在用户明确要求复刻运镜/轨迹时启用并提示僵硬与面部衰减风险），仅依明确槽位与元数据判断动作姿势图/构图参考/俯视图/白模参考缺口（不靠文件名臆造画面内容）。**选材约束**：凡用户已否定的路线/源片及其转绘、衍生剪段不得自动回流补镜，未达成的转场或动作须如实记录。
4. **守门校验、实拍反馈与对照层（`prompt_optimizer.py` / `prompt_feedback.py` / `prompt_compare.py`）**：
   - `optimize` 负责确定性安全局改、时间轴单调性与越界核查、精确反向语义约束守卫（`@Image1` vs `@Image10`、`@图片N`、左右手/方向遗漏或反向追加、数量、起止、中英否定极性、台词/画内字、MJ 参数与 `keep`），失败即回退原稿；不伪装为大模型全文重写器，也不把长而富含动作空间因果的稿件机械砍字。
   - `prompt_feedback.py`（`prompt_cases.sqlite3`）严格区分 `observed_issues`、`unverified_hypotheses`、`failed_actions` 与 `verified_success_actions`——**仅当 `outcome=="success"` 且具备真实生成复核依据时才记为验证成功策略**，未实拍策略与旧库条目自动降级，绝不误推为已验证成功。
   - `prompt_compare.py` 支持跨题材 A/B/C 多版受控对照，自动核查单变量配置一致性、等价稿、槽位差异、时间/约束违背及可选真实试拍的可用率与单合格镜头成本；仅文本对照绝不宣布成片质量胜负。

## 2. 常用命令（均已注册至 CLI 与 MCP 白名单）

```powershell
# 1) 全片型路由 + 导演简报 + 知识完整性 + 资产适用性 + 相似案例
openedit prompt-craft route --brief "<简述>" --model seedance-2.6 --medium 2d_anime --duration 5 --is-video --ref ref1.jpg

# 2) 从本地公开画布目录离线构建/查询真实作品案例索引（原子更新，零外发）
openedit prompt-craft corpus-build --source "<本地画布目录>"
openedit prompt-craft corpus-status
openedit prompt-craft corpus-search --brief "<镜头描述>" --model seedance-2.6 --duration 5 --limit 3

# 3) 提示词确定性优化、候选稿反向校验、审片反馈闭环与显式入库
openedit prompt-craft optimize --shots shots.json --review review.json --media raw_clip.mp4 --candidate "<导演精修稿>" --out optimized.json
openedit prompt-craft optimize --shots shots.json --review review.json --media raw_clip.mp4 --record-case

# 4) 跨题材受控 A/B/C 对照（仅文字不判成片胜负；配对实拍自动算可用率与单合格镜头成本）
openedit prompt-craft compare --input compare_spec.json --out compare_report.json
```

结构化 `review.json` 与 `compare_spec.json` 最小示例：

```json
{
  "outcome": "mixed",
  "generation_verified": false,
  "issues": [{"code": "freeze_stall", "start_s": 1.5, "end_s": 2.04, "detail": "急刹后人物停滞"}, {"code": "duplicate_prop_asset", "ref_index": 2, "detail": "背面图自带多余道具"}],
  "keep": ["左鬓双白交叉发卡", "无背景音乐"],
  "edits": [{"before": "需要局部替换的唯一原句", "after": "替换后的局部新句"}],
  "verified_actions": ["仅在 outcome=success 且 generation_verified=true 时才进入已验证成功策略，否则自动降级为待验证假设"]
}
```

```json
{
  "experiment_id": "cross-genre-ab-01",
  "genre": "theatrical_anime",
  "medium": "2d_anime",
  "base_prompt": "<基准原稿>",
  "baseline_config": {"model": "seedance-2.6", "duration": 5, "aspect": "16:9", "is_video": true, "refs": ["r1.jpg"], "variable_under_test": "prompt_text"},
  "variants": [
    {"id": "A", "label": "版本A", "prompt": "<A稿>"},
    {"id": "B", "label": "版本B", "prompt": "<B稿>", "runs": [{"run_id": "r1", "seed": 42, "usable": true, "cost": 1.07, "manual_scores": {"tension": 4.5}}]}
  ]
}
```

## 3. 边界、隐私与开源参考

- **零隐式副作用**：`generation_preflight`、`canvas quote`、`gflow` 与普通无媒体 `lint` 绝不触发远端请求、媒体解码或自动建库；永不静默修改已报价生成 payload，永不自动触发付费重拍。
- **启发式阈值与视觉线索边界**：字数密度与拍数阈值仅作启发式参考（不作为平台硬上限，也非跨模型定论）；本地 SigLIP 2 ONNX 对否定词与细小局部道具准确度有限，只作近似辅助线索。
- **开源方法出处（均自研实现，未复制 AGPL/无证源码）**：[Prompt Optimizer](https://github.com/linshenkx/prompt-optimizer)（AGPL-3.0；借鉴结构化与按反馈局部修订思路）、[Wan 2.1 `prompt_extend.py`](https://github.com/Wan-Video/Wan2.1/blob/main/wan/utils/prompt_extend.py)（Apache-2.0）、[SCMAPR](https://github.com/HiThink-Research/SCMAPR)、[RAPO/RAPO++](https://github.com/Vchitect/RAPO)、[Prompt-A-Video](https://github.com/jiyt17/Prompt-A-Video) 与 [ViDSPy](https://github.com/leockl/vidspy)（MIT）。
