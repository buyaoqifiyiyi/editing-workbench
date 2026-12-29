# OpenEdit 引擎维护指南

仅在用户明确提出“维护引擎、修复 Bug、扩展能力或同步文档/技能”时进入本流程；普通剪辑任务不自动修改引擎源码。

## FC/EC 接入与维护

用 `craft_session`、`craft-tools` 和 `craft-cli` 按需发现并调用 FC/EC 原生工具、命令和 CLI 参数。遇到少用的命令，先用 `craft-tools` 查询调用模板、参数和所需工程状态。

后续适配由真实剪辑遇到的无头行为、参数或导出问题驱动。从工作台公开入口复现问题，按实际影响决定是否保留最小回归。验证以重开工程回读、抽帧、字幕时间或导出解码等实物结果为准。

## 源码架构与唯一真值

- **正式核心源码**：`src/openedit_engine/`（其中 `api.py` 维护唯一操作白名单与 BM25 知识检索，`software_backends.py` 与 `software_detection.py` 维护开源后端目录与只读探测，`runtime/scripts/` 存放底层编排与 `*_self_check.py`，`runtime/references/` 与 `runtime/guides/` 存放指南与技术规范）。
- **Skill 适配器模板**：`adapters/skills/editing-workbench/` 是外部宿主（`.agents/skills/editing-workbench` 与 `.gemini/config/skills/editing-workbench`）的唯一源模板；同步 Skill 目录时只同步 `SKILL.md`、`agents/` 与 `modules/`，**绝对禁止改动或覆盖**宿主目录中可能存在的 `.magpie-library`。

## 修改流程与禁止事项

FC/EC 新版本进入 `upstream-upgrade` 的候选验证时，完整 `contract-check` 会启动隔离的工作台 stdio MCP，选用本次候选二进制并运行仓库内的原生能力用例。可运行 `openedit contract-check --out <新的目录>` 单独复验并保留工程、预览和导出。需查 Agent 调用是否退化时，查看 JSON 回执的 `e2e.agent_cases`，其中保留了后端、用例、失败原因及未测的工具。用例失败会阻止该组合通过验证。`--skip-e2e` 仅检查上游声明。

候选程序与本机程序路径不同时，各后端的 `changes_from_installed` 列出新增、移除和声明变化的工具或命令。候选的 `requires_adaptation` 列出已消失且未找到等价入口的工具、命令和特效。CLI 帮助发生变化时，`changes_from_installed.cli_help` 保存变动行。复核时结合现有回归和实际剪辑流程判断影响。桌面工具转发与截图回传由 `craft_bridge_cases.py` 在本机测试端口重放，回执位于 `e2e.agent_cases.desktop_bridge_protocol`。

1. 修改代码或文档前先通过 `openedit paths`（或 `python -I -m openedit_engine paths`）核实当前虚拟环境解释器指向正式源码目录（editable 安装）。
2. 先审视假设、调用方与测试合约，尽量复用 `runtime_core.py`、`runtime_common.py`、`craft_rpc.py`、`file_hash.py` 等公共原语；新增白名单能力时同步更新 `api.py`、`OPERATION_SCHEMAS`、对应文档与单测。
3. **严格禁止**：
   - 未经用户明确指令执行 `git commit` 或 `git push`；
   - 启动任何 GUI 窗口进程（FilmCraft / EffectCraft / 商业软件前端）；
   - 修改外部商业软件用户数据目录或历史草稿；
   - 在代码或指南中写回假定商业硬件锁（如 640x360/2s 限制）；
   - 集成需网页手动审批或强制 `HF_TOKEN` 才能拉取的非开箱即用（Gated）云端模型（如 `BusterX-plusplus`）；云端模型须同时满足商用安全（MIT / Apache-2.0 / GPL-3.0）与公开可匿名拉取。

## 分层回归验收清单

改动结束后按影响范围在正式虚拟环境执行验证，并逐项记录实测读数（不将 skipped/mock 算作全通过）：

1. **包与接口单元测试**：`& <venv-python> -m unittest discover -s tests -v`（覆盖 API 白名单、MCP 协议与结构化参数、Job 进程树清理、BM25 检索与锚点、后端探测、安全校验及各业务流程）。
2. **运行时诊断与自检**：`openedit doctor`、`openedit backends`、`openedit checks`（注意核实 `passed` / `failed` / `skipped` 项，如 `separate`/`transcribe` 因无外部模型权重跳过须如实标注）。
3. **实时 stdio MCP 核验**：以独立子进程起 `openedit_engine.mcp_server`，完成 `initialize`、`tools/list`、`describe_operations(include_backends=True)`、`search_knowledge` 与 `read_guide`。
4. **实机渲染与严格解码复验**：在独立临时目录编译 1080p 测试工程（含 EffectCraft ProRes 4444 透明叠层 + FilmCraft 多轨与中文字幕高亮 + 导出 MP4），核验 `ffmpeg -v error -xerror` 全解码与 PNG 预览图后清理临时目录。
5. **外部台账归档**：向 `Skill维护层/变更/<日期-事项-版本>/` 写入变更 `README.md` 与 `hashes.txt`（实测 SHA-256），并更新外部 `任务清单.md`。

## 上游版本追踪与升级复验

### FFmpeg、HyperFrames、场景检测与离线模型

维护者执行 `openedit upstream-check --components ffmpeg hyperframes scenes models --review-dir D:/OpenEditReview`。可以只选一组，或加上 `craft` 以及 `gflow`、`colab`、`deepfilternet` 分组同时检查。MCP 的 `start_job` 接受操作名 `upstream-check` 和相同的 `components` 数组、`review_dir`。省略目录时结果只写到命令输出。省略组件参数时沿用原有 Craft 流程。

打开目录中的 `component-review.md` 查看各组件的观察记录。原始 `component-review.json` 保存上游版本、发布说明或提交链接、本机探测结果，以及每次观察到变化时的记录。在 `components → 名称 → history` 的对应记录填写 `impact`、`decision` 和 `evidence`，分别写明受影响的工作台能力、处理决定、可复查的命令或产物。下次运行会更新 Markdown 并保留旧记录。网络故障单独写入 `last_scan.errors`，可重试相应分组。

模型扫描复用安装清单，读取官方仓库修订和文件元数据；对本机清单目录中已安装且上游提供 SHA-256 的 Hugging Face 权重比较内容摘要。新修订会分别列出清单文件变化及仓库新增、移除的文件，便于区分权重更新和可选新变体。本机探测与文件一致性是两种证据，能力验证另需实际运行对应工作流。`history` 记录每次扫描所见版本，跳过扫描期间的中间版本时可沿来源与比较链接追查。这四组扫描均按开发者请求运行。

- **升级即评估适配（禁止只换二进制）**：每次升级任何上游组件时，必须同步核对新版 Release Notes 与实机 `--help`/能力清单，将关键变更明确分为「自动生效 / 值得接入工作台 / 暂缓（附理由）」三类；同步基线版本号与低风险高价值适配（附单元测试与实机验收），再把 `impact`、`decision` 与 `evidence` 写入 `component-review.json` 并刷新 `component-review.md`，不得升完仍留空白 `pending`。

### FilmCraft 和 EffectCraft 的逐版记录

工作台的 `contract-check --inventory --skip-e2e` 会在 JSON 的 `filmcraft.inventory`、`effectcraft.inventory` 返回当前二进制声明的原生工具、命令和参数。MCP 作业也可传 `inventory=true`。分别保存基线和候选的输出，对比命令增删及同名命令参数变化，再按涉及的工作台入口准备专项素材。命令能被列出只说明该版本声明了它。

首次运行 `openedit upstream-check --review-dir D:/OpenEditReview --verify-pair`。Agent 可通过 `start_job` 用相同操作名和参数 `review_dir`、`verify_pair` 调用。只收集变更时省略 `--verify-pair`。复用同一个台账目录，打开 `review.md` 查看可读报告。表中的待核对提示供选择测试使用，逐项决定及证据由维护者填写。

1. `review.json` 从仓库已验证的起点开始保存中间正式发布、完整说明和各项变更。若发布说明引用了别的比较起点，或只有简介，检查器会分页读取相邻标签之间的实际提交。每次运行重新核对修订；保持原文相同的已填评估，发生变更时重新列为待评估。
2. 在 `components → 组件 → releases → 版本 → changes` 中填写每项的 `impact`（影响哪项工作台能力）、`decision` 和 `evidence`（具体用例、产物路径、源码依据或暂缓原因）。决定取 `verified`、`unaffected`、`needs-adaptation` 或 `deferred`。无结论保留 `pending`。在扫描结束后编辑，下一次扫描会重算进度。流程分别展示已发现版本、连续评估完成的版本和本机使用版本。
3. 验证时对本机组合和候选组合各运行后端 MCP 契约、中文字幕与透明叠层工程、交换格式和完整解码。记录视频与音频的解码摘要、合成预览图像素差异，并用候选组合重新打开旧工程导出。每次回执保存在 `runs/<运行编号>/result.json`。成片有变化时保留证据，结果为 `needs-review`；需要逐项看它是否符合此次升级预期。
4. 对实际修复或新能力补充针对性样例，写入对应条目的证据。工程回归通过只能证明这份工程兼容。时间线操作、字幕随动与中断续导另有实机测试 `test_timeline_delivery.py`，可分别指定两个后端 CLI 运行。正式采用沿用 `upstream-upgrade` 和原有回退机制。

隔离验证会从官方 Release 下载并核验发生变更的 Windows 便携包，缓存按 SHA-256 存放在台账的 `archives`。运行目录会保留小工程、候选版本的校验值和导出文件供复查。该操作不会切换日常剪辑所用版本。

### 自动升级与回退

复用已经维护的台账目录执行 `openedit upstream-upgrade --review-dir D:/OpenEditReview --keep-versions 3`。用 `--dry-run` 只查看候选。MCP 通过 `start_job` 调用同名操作，使用 `review_dir`、`keep_versions` 参数。开始用这套流程管理正式版本后，普通 `upstream-upgrade` 会沿用已经登记的台账。组件没有新版时只刷新记录。

升级会对日常组合和候选组合重新验收，比较完整视频、音频和旧工程的导出结果。程序核对当前版本至候选版本间每一项的影响与依据，对已标记 `needs-adaptation` 或人工结论依据不全的条目阻断切换，新发现的待评估条目可记录通用工程实测回执，专项结论保持待评估。对照通过、记录齐全且候选 CLI 的 SHA-256 与实测文件一致后，一起切换两个后端的活动版本。通用工程通过时，逐项台账里已说明理由的待评估和暂缓结论仍然保留。已知问题会破坏日常流程时，应将该项记为 `needs-adaptation` 并填写依据。管理模式至少保留当前及上一版。

每次成功切换会在对应的 `runs` 验收目录写入 `activation.json`。执行 `openedit upstream-upgrade --rollback` 可恢复上一组版本。回退后，自动检查会暂缓再次采用刚撤回的标签；修复适配后可显式使用 `--retry-failed` 重新验收。版本选择记录在工具目录的 `upstream-state.json`，设置了独立 CLI 路径的开发环境继续遵循显式设置。

- **只读检查上游**：运行 `openedit upstream-check [--state <路径> --save-state]` 对比本机版本、已验证基线与 GitHub Releases 最新版本；只读不下载，绝不覆盖 `OpenEditTools` 现有目录。
- **沙箱复验新版**：将上游便携包解压到临时目录后，在新终端设置 `$env:OPENEDIT_FILMCRAFT_CLI` / `$env:OPENEDIT_EFFECTCRAFT_CLI` 指向新版二进制，运行 `openedit contract-check` 执行真实 MCP 契约与微型全特性 E2E 严格解码回归；全部通过后再移入 `OpenEditTools` 并保留上一个稳定版以便回滚。
- **门禁式自动升级**：运行 `openedit upstream-upgrade [--min-age-hours 24 --keep-versions 2]` 自动校验官方 SHA-256、在隔离沙箱跑通真机 `contract-check` 后再原子切换进 `OpenEditTools`（同时保留旧版用于回滚，失败版本自动拦截并记录状态）。


### 工作台发布

1. 开发者在维护环境收集 FilmCraft 和 EffectCraft 变更，根据受影响的工作台能力适配并验证。保留逐版台账、组合回执和仍待专项验证的项目。
2. 发版前，在 `bootstrap_tools.py` 的核心组件清单固定两个后端的版本及各架构便携包的 SHA-256，并对照组件验收台账核对本轮实际升级且通过验收的上游依赖版本，同步 `bootstrap_tools.py`、`extensions_registry.json` 的固定版本、已验收模型权重 `sha256`/`size_bytes` 及关联测试、文档与更新日志（区分历史、暂缓及云端未冒烟项；严禁提交本机安装目录、模型权重、凭据或回退包）。正式版更新联动由 `component_update.py` 在核心刷新后的独立后台进程中执行，仅更新已安装的受管组件并自动回退失败项、模型只做离线哈希提示、云端依赖保持锁定，切勿在非正式分支、`sync`、脏工作树或首次安装时触发。同步修改 `pyproject.toml`、`openedit_engine.__version__` 和更新日志。在对应源码提交上创建 `vX.Y.Z` 正式 Release。发布说明写清用户可见变化、验证平台和已知限制。GitHub 自动生成的标签源码包对应这次发布。
3. 用户通过工作台仓库的 Releases 接收更新，也可在仓库 Watch 设置中只订阅 Releases。Agent 连接时自动查询该仓库的最新正式版，使用 `describe_operations` 查看版本及发布链接。后端的上游扫描、候选验证与切换由开发者按需运行。

### 学习新知识与经验复盘的「代码 + 知识库」双向并行规则（三层消化门禁）

凡学习新教程、拆解创作者方法、做项目复盘或沉淀实战经验，严禁把长篇过程直接堆进核心指南（防上下文膨胀与中段遗忘），统一采用**代码 + 知识库双向并行**的三层消化规则（与修图工作台保持同一维护口径）：

- **维护与日常分域**：仅在明确维护请求时改动源码与知识库；问题先从公开入口复现；新增或重做能力前先评估成熟开源方案与许可证再落地。
- **能力三态统一标注**：知识检索、配方路由与交付汇报统一使用 `executable`（原生可执行）、`approximation`（本地近似平替）、`reference`（仅视觉/方法参考），普通指南或方法参考严禁标为 `executable`。
- **三层验收结论分离**：所有回归与交付严格拆分三层结论——① **技术可运行**（校验/渲染/严格解码通过）、② **本次有可见实物成效**（静帧/实测指标达标）、③ **人工审美认可**（交人终审，自动指标不替代审美）。
- **反自欺红线**：默认字库排字不算改字；仅有位置与图层先后不等于真实主体穿插（须经 `audit` 默认 `interleave_qc` 或实渲染抽帧核实）；严禁把技术术语、调试标签或占位文案印进成片；专项核查与效果仅在计划声明对应意图时触发评估，不向无关工程强塞滤镜或误报。

1. **第一层 · 代码与门禁优先（确定性手艺与硬红线）**：跨项目高频可复用的量化约束与工程操作（如字幕碰撞、句末「。」清理、AAC `-1.8 dBTP` 余量、9:16 平台安全区、硬切占比、节奏停顿、防冻屏/溢色与 `subject_interleave_stage` 穿插遮挡预警等）优先下沉进 `audit_project.py`、`style_profiles.py`、`editorial_ops.py`、`captions.py`、`audio_master.py`、`motion_curves.py` 等代码层，并补最小单元测试与 `api.py` Schema；一次性奇招或纯主观审美取舍不强行写死。
2. **第二层 · 命名配方与预设固化**：高频可复用的视听版式、转场/滤镜链、声场母带或赛道参数组合，固化为 `EffectCraft` / `HyperFrames` 命名配方、`shader-fx chain` 预设或 `STYLE_PROFILES`，并在 `search_knowledge` 检索命中对应主题时直接吐出结构化 `executable_recipes`，让工作台一叫即出、零理解偏差。
3. **第三层 · 知识库极简路由 + 案例库归档（双向同步瘦身）**：主文档只保留代码无法替人拍板的审美取舍、实拍/策划思路与一行“目标 → 代码/配方入口”极简路由；凡某段方法已落成代码，须同步删减旧文档里的重复参数教学，守住 `test_knowledge_search.py` 的篇幅上限与全部 `#` 锚点；单次成片的实测数据、参数基线与拉片流水账归档至 `src/openedit_engine/runtime/references/cases/`（`commercial-cases.md` / `corporate-cases.md` / `creative-cases.md`），平日常驻零占用，按需通过 `search_knowledge` 召回。
4. **第四层硬门禁 · 默认生效与必经路口接线（防学了不用）**：以后新增任何跨项目规则、门禁或知识，**严禁只加 `default=False` 的隐藏开关，也严禁只写进冷门 Markdown 等 Agent 想起来去读**。每次沉淀必须至少接入以下一条主动生效路径，并补 1 条**不带额外隐藏 flag 的最短日常命令实测用例**：
   - ① **必经代码默认开启**：挂进 `prompt-craft lint/compile --shots`、`canvas generate`、`gflow video`、`audit` 等必经路口默认执行（仅留 `--quick` / `--force` 临时豁免）；
   - ② **开工自动喂牌**：写进 `prompt_craft.build_genre_action_card` / `style_profiles.profile_action_card` 或 `scaffold_plan`，让 `route` / `canvas create-project --genre` / `style-profile scaffold` 开工即吐精简规则、预设名与 1–2 篇必读文档；
   - ③ **首屏路由与自动召回覆盖测试**：`edit-plan.json` 必须写入 `style_profile` 让 `audit` 自动识别生效；新专题放入 `references/` 后经 `knowledge_router.py` + `search_knowledge` 全库 BM25 自动可达，并同步补齐 `test_knowledge_routing.py` 路由覆盖测试以防未来新增知识失联。
