# 更新日志

## 1.7.4（2027-01-01）

- **制片预检、换资产反查与定向重拍门禁**：
  - 新增 `production_preflight.py` 与 `asset_change.py`，默认接入 `prompt-craft route` / `lint` / `compile` 与 `canvas` 发单前预检：提供自然原速台词容量预演、换景/换人/换品资产变更识别、`canvas progress --impact-asset` 关联镜头反查、`--replaces` 显式替代登记，以及 `canvas update-node --review-action reshoot` / `--confirm-assets` 定向重拍与锁镜保护。
  - 新增 `creative_review.py` 与 `editorial-ops finalize` 严格交付终验门禁，分离技术通过、实渲染样张校验与人工终审结论，默认保护人声 `1.0x` 原速（禁用本机机械 TTS 冒充商业终版人声），并同步标准 [制片 SOP](adapters/skills/editing-workbench/modules/production/SOP.md) 与制片单模板。
- **七轮返工复查机制、成片实测跳变与环境声循环核查**：
  - 新增 `revision_review.py`（`openedit.revision_review.v1`），接入既有 `route --stage edit/review`、`validate`、`build`、`audit`、`edit_review`、`finalize` 与 `canvas_store`，新增可选 `plan.revision_checks` 与 `clips[].editorial.{action_beat,on_screen_cue,voice_direction}`（旧计划缺省保持既有规范化哈希兼容）。
  - 落地静图动作硬阻断（`action_beat` 配静态图含推拉运镜在 `creative_review` 与 `finalize` 现场硬拦截）、商业/宣传片正文静图与 >6.0s 信息/动作长停留核查、转场清晰窗出镜首字对位（绑定母片 SHA-256 词级转写优先，无转写明确标为字幕时间代理）及全量 `dialogue_cue_scene_map` 定位、`audit` 实测无光学转场跳变（含源片内跳变且不被角标叠层或同源切片遮蔽）、独立环境声轨 4kHz 单声道归一化 FFT 自相关循环检测（0.7–10s 周期连续 ≥3 次），以及 `edit_review` / `finalize` 共用反伪证据拦截（拦截仅 MIME、`Showing binary file` 与仅凭波形/ASR/退出码充当实看实听）。
  - 能力边界明确：所有机器与时码指标仅辅助复查，不替代真人对配音音色情绪、口型吻合度、真实主体动作及整片连续视听的审美确认；环境声检测仅检验独立环境轨波形周期重复，不识别具体语义声源。
- **只读任务账本加固与可选本地 3D 角色建模扩展**：
  - 加固 `generation_ledger.py` 只读查询路径（SQLite `?mode=ro` + `PRAGMA query_only=ON`），确保查询任务状态与画布进度不创建文件、不建表、不触碰账本文件时间戳。
  - 新增可选纯本地扩展 `modeling-workbench` 与 `openedit modeling`（`workflow` / `inspect` / `groom` / `loft` / `rig-check` / `verify`）及脱敏参考文档（`character-modeling.md`、`cases/character-modeling-a2.md`），明确区分 `executable`（GLB/VRM 预检、发丝曲线诊断、四边笼放样、稀疏权重重算、交付核验与官方 Blender Lab MCP 隔离笼架装配）、`approximation` 与 `reference` 能力边界。

## 1.7.3（2026-12-29）

- **FilmCraft 六类 36 套可执行裸剪剪法与自主试剪/同项目复盘**：
  - 新增 `fc_editorial.py`、`fc_edits.py`、`edit_decisions.py`、`edit_review.py` 与 `fc-editorial.md` 指南，落地叙事结构、情绪调度、镜头衔接、节奏控制、声画关系、信息表达 **6 大类 × 6 套 = 36 套** FilmCraft 可执行剪法（含原有 J-cut / L-cut / 反应停留 / 动作匹配 4 项升级并入；原有对白气口与静音精简保留为 `prune_redundancy` 下的专门入口不重复计数）。
  - 支持直接按观众感受与素材证据自主选法、同目录可回退试剪（证据不足或要求保留原声时守住基线不硬剪）、结构指纹防伪与原生 `.fcproj` 回读核验，以及按项目隔离的条件化历史复盘与视觉检查记录回写。
- **EffectCraft 0.27.0 视效技法目录与 44 套透明叠层配方**：
  - 新增 111 项纯开源视效技法工程目录（`ec-ae-vfx-catalog.md`）与 `ec_motion_bindings.py` / `ec_motion_recipes.py`：其中 **12 项**封装为可直接产出 `ProRes 4444 RGBA` 的声明式配方（7 项原生等价 + 5 项本地近似替代，使 EffectCraft 内置透明叠层配方总计达 **44 套**），其余 99 项如实区分 `approximation`（57 项）与 `reference`（42 项）边界不夸大可执行范围。
- **提示词优化闭环、混合媒介与制片画布/离线动效增强**：
  - 新增提示词确定性优化、受控 A/B 比较、本地作品语料检索与脱敏反馈闭环（`prompt_optimizer.py`、`prompt_compare.py`、`prompt_corpus.py`、`prompt_feedback.py`），以及混合媒介编排与当代美学参考（`mixed_media.py`、`mixed-media-direction.md`、`aesthetic-thinking.md`）与自动知识路由（`knowledge_router.py`）。
  - 制片画布新增独立播放/预览加载优化（`media-preview.ts`、`playback-loader.ts`）与 `UpUp（UP8）` 渠道适配（`up8_provider.py`）；HyperFrames 内置离线动效配方扩充至 **20 套**。
- **外围工具与本机技能库基线更新及 HyperFrames 单页动效质检适配**：
  - `gflow-cli` 扩展固定版本由 `0.122.0` 升级至 `0.124.0`（继续仅作多账号 0 积分查询对照与 CLI 备选，主力仍为 `ego-browser` 网页版），包含 `v0.123.0` 安全修复（`GHSA-55jr-fh48-3x3f`）与 `v0.124.0` 诊断脱敏加固。
  - HyperFrames 新装基线由 `0.10.67` 升级至 `0.10.79`（GSAP 保持 `3.15.1`），并适配单页 HTML 作用域 `check`（多页面/多 `*.motion.json` 场景按原入口文件名精准绑定同名动效规则、保留单页旧式兼容）、缓存键纳入 `html_entry_name`，以及 `browserSkipped=true` 防误判阻断。
  - Blender Skills 新装基线由 `v2.1.2` 升级至 `v2.1.3`（`d26a1324ab74b5e1b952b1f7d5e776231d3aae8e`，MIT），同步加入 `component_update.py` 官方已验证提交白名单。
  - 云端 `Practical-RIFE` 锁死提交由 `bbfd2ea909` 升级至 `0ad9b77d61`（MIT，经 Colab Tesla T4 FP16 实机验收通过）：`cloud_tasks.py` 按提交 SHA 隔离远端仓库目录并强制校验 `HEAD`，接入上游 `model/frame_gate.py` 重复帧跳过与保守硬切保护（保留显式 `scene_threshold` 含 `0` 覆盖与原有 `0.32` 兜底、不改 4.25/4.26 权重缓存与音轨封装），并在报告输出 `repo_sha`、`frame_gate_enabled` 及重复/切镜/插帧计数。

## 1.7.2（2026-12-24）

- **工作台正式版更新联动同步已装受管组件（`component_update.py`）**：
  - 点击「更新工作台」升级到新正式版时，在核心引擎与面板刷新后通过独立后台进程自动核对并联动更新已安装的受管扩展模板、本地 CLI（`gflow-cli`、`google-colab-cli`、`OpenMotion`）及外围工具（HyperFrames/GSAP、Blender Skills、PySceneDetect、DeepFilterNet、已装完整 FilmCraft + EffectCraft 双后端配对）。
  - 支持 `1.7.1 → 1.7.2` 首次过渡触发，避免阻塞旧版 60 秒子进程超时；仅在可确认工作台托管归属且目标路径安全时执行更新，通过暂存或备份自检、失败时尝试自动恢复旧版并记录回执与结果，未安装组件、高于目标基线、外部路径/环境变量覆盖及本地脏仓库一律跳过，保留 `mcp_config.json`、凭据、`.magpie-library` 与个人设置。
  - **本机大型 AI 模型只做离线哈希核对**：将已验收的 13 项权重 SHA-256 与文件大小固化在 `bootstrap_tools.py`，更新时仅离线流式核对并提示变化文件的预估下载量，绝不自动下载；云端依赖与 Drive 缓存继续保持锁定。
- **控制面板逐项结果展示**：在视频工作台「运行版本与在线更新」卡片展示联动同步状态胶囊、紧凑中文汇总、可展开逐项明细（已更新 / 跳过 / 待核对 / 已回退 / 失败）及运行中自动有界刷新，刷新或重启后仍可查看最近回执。

## 1.7.1（2026-12-24）

- **同步已验收的三项外围安装基线**：
  - HyperFrames 新装基线升级至 `0.10.67`（GSAP 保持 `3.15.1`，`npm install` 增加 `--save-exact` 精确锁定），自动获得多 worker 重复入场定位修复、Windows 长导出结尾防停滞及 `lint`/`check` 提速。
  - `gflow-cli` 扩展固定版本升级至 `0.122.0`（继续仅作多账号积分查询对照与备选，生图/生视频主力仍为 `ego-browser` 网页版），获得退役模型剔除、已扣费移动失败保留与歧义报价拦截等修复。
  - Blender Skills 新装固定至官方标签 `v2.1.2`（`04fbfe6f4e93a9c9df623144e4ba64e43645a58b`）并增加完整 SHA 校验与暂存切换保护，修复 `batch_process` 数值导出参数与 `rig_check` 报错。
- **兼容性与发布规范**：保持安装器既有跳过策略，已安装的旧版本组件不会被自动强制替换；在 `maintenance.md` 补充发布前同步已验收上游依赖基线、测试与文档的固定流程。

## 1.7.0（2026-12-22）

- 安装器固定 FilmCraft 0.21.1 和 EffectCraft 0.27.0，更新 Windows、macOS 和 Linux 的安装包校验值。
- EffectCraft 0.27 支持无头会话、通过 CLI 执行 JSX、读取合成结构及检查透明叠层的帧率和时长。保留旧版调用路径。
- 画布聚焦素材关联、生成进度和 API 配置。审图审片移至对话，Agent 通过引擎处理分镜编排、版本选择、分集交付和质检。
- 将当前查看版本与采用版本分开保存，增加修订冲突检查、历史快照、损坏文件备份和还原。
- 生成任务按项目、币种预留报价，支持中断后继续原任务。提交结果不明时需人工核对供应商记录。
- 正式导出保留可编辑工程，支持按镜头复用已校验的画面分段。审片记录带镜号和源素材时间。
- Codex 可安装独立的双面板适配器。更新流程核对正式版标签，云任务保留停机无法确认的状态。

## 1.6.1（2026-12-22）

- **《空之境界》+《雾山五行》剧场版双极美学与 4 项引擎升级**：
  - 新增 `theatrical_anime` 风格画像与开工行动卡，接入动作打击停帧与变速曲线（`speed_ramp.py`）、剧场版光学/国风滤镜链（`shader_fx.py`）、暗部冷暖 LUT 与调色预设（`motion_flow.py` / `filmcraft_backend.py`），并支持 `audit_project.py` 自动识别 `edit-plan.json` 画像质检。
- **「学了必用上」第四层默认生效门禁、现代选角审美、双 Skill 联动与 Midjourney 专属工作流**：
  - 在 `maintenance.md` 固化第四层默认生效门禁；`prompt_guard.py`、`prompt_craft.py`、`gflow.py`、`canvas_store.py` 必经路口默认开启 6 维丰富度、现代选角审美、动作物理与双 Skill 提示；新增 `midjourney.md` 美术定调/角色定妆指南与 `ego-browser` 接管流程。
- **场记级导演提示词架构与 7 项低预算盲区收口**：
  - 新增 `director-prompt-architecture.md` 以及 `drama_script_supervisor` / `action_physics_choreography` / `micro_insert_bridge` 3 套可执行模板；默认开启空间坐标、道具账本、`SPEAKER LOCK`、`REFERENCE AUTHORITY`、`>=7` 参考图过载与 AI 金句腔对白预警，升级三脑立意反差/破站桩/微距补镜检查与 `paper_edit.json` `iteration_protocol`。
  - `canvas_store.py` 默认帧率调整为电影原生 `24fps`、补齐 `generate` 参数安检透传并新增 0 积分 `canvas extract-frame` / `canvas extract-voice`；`audio_master.py` 新增 `bgm_under_dialogue` 与 `dialogue_clarity` 短剧清澈混音 EQ 预设。
- **「制片画布」影院全屏播放、SafeContentFrame 跨域鉴权与切项目卡死修复**：
  - 新增影院全屏模式与系统播放器一键唤起（`POST /api/media/open`），兼容 `*.scf.usercontent.goog` 跨域鉴权。
  - 修复多视频并发 `Range: bytes=0-` 占满 Chromium 6 连接导致永久卡在「正在切换项目…」的问题：`main.mjs` 对音视频 `206` 响应封顶 `512 KiB` / `1 MiB` 并补齐后缀 Range 与流回收；前端新增 GET/POST 超时取消、2 路并发视频元数据加载队列与 `switchSeq` 状态机防竞态。

## 1.6.0（2026-12-21）

- **轻量内置多项目 API「制片画布」与可插拔第三方媒体 API（`media-api` / `canvas`）**：
  - 新增多项目彻底隔离的画布后端 `canvas_store.py` 与极简零表单审片前端（`ui/workbench-canvas-lite` 打包为 46 KB 轻量页，`canvas_ui` HTTP 侧栏与 `workbench_canvas` MCP 双端复用）：支持多项目新建/切换/移除（不误删外部素材目录）、原生 `HTTP 206` 本地视频分段流播、贝塞尔连线、多版本切换、一键采用与 `edit-plan.json` 导出。
  - 新增可自由增删且 Key 脱敏的 `API 渠道` 抽屉（经 stdin 传密不泄露命令行，修复 Windows 中文环境 GBK/UTF-8 乱码），以及 `media_providers.py`（Wuwu / Orbis AI / OpenAI 兼容生图与异步任务 / 自定义渠道、目录同步、连通性探测、自动 CFR 标准化与 `media-api.md` 手册）。
- **Antigravity 左侧栏全面切换原生 HTTP 侧栏并彻底去重（左侧与右侧一样秒开）**：
  - `extensions.py` 为「视频工作台」与「制片画布」的 `sidecar.json` 同时声明 `SIDECAR_UI_ENTRYPOINT_AUX_PANE` 与 `SIDECAR_UI_ENTRYPOINT_SIDEBAR`，`mcp_server.py` 移除 `workbench_panel` 与 `workbench_canvas` 的慢速 `com.google.antigravity/ui` 入口声明（保留 `ui.resourceUri` 兼容其他宿主），彻底解决左侧栏打开慢及右侧菜单重复项问题。
- **编剧 × 导演 × 剪辑三脑前置门禁（`--triad-gate`）与 LibTV 340 画布大样本工作流蓝图**：
  - `prompt_guard.py`、`prompt_craft.py` 与 `api.py` 新增 `audit_triad_storyboard` 三脑联动审查、`scaffold_paper_edit`（`--paper-edit-out` 导出 `openedit.paper_edit.v1` 时间轴骨架）、7 套工业级画布拓扑蓝图（`CANVAS_WORKFLOW_BLUEPRINTS`）、按模型分流的多视图/单关键帧策略与 3 条高精度防重抽门禁（`lint_dangling_ref_slots` / `lint_audio_bgm_conflict` / `lint_reference_board_leak`），同步新增 `libtv-canvas-workflows.md` 实战手册。
- **电影光影/物理光学滤镜三层协同与成片防黑闪/人像 LUT 质检防线**：
  - 新增 `cinematography-lighting-filters.md` 指南，扩充 `prompt_craft.py` 布光/胶片/光学滤镜编译、`motion_flow.py` 风格 3D LUT 生成与 `audit_cube_lut` 人像肤色防僵尸化质检、`shader_fx.py` 物理光学扩散滤镜链（White Mist / Black Pro-Mist / Halation / MiniDV）、`filmcraft_backend.py` 调色预设与 `audit_project.py` `visual_qc.lut_skin_qc` 及中段纯黑闪帧（`mid_black_flashes`）自动扫描拦截。

## 1.5.8（2026-12-19）

- **三云端模块（Google Colab / Google Flow / LibTV）统一升级为直接弹出真实授权登录页，并新增 LibTV 令牌自动续期**：
  - **LibTV**：新增 RFC 8414 / PKCE `S256` 动态注册与本地回调工作线程（`extensions.py oauth-login`），点击「登录」直接弹出 `mcp.liblib.tv` MCP OAuth 授权确认页并原子写回凭证（不覆盖其他 MCP 账号，不落盘泄露密钥）；新增 `refresh_token` 无感自动续期与 HTTP 401 自动重试，面板区分「已授权 / 令牌待续期 / 待登录」并在授权完成后自动轮询刷新状态。
  - **Google Colab**：点「登录」直接通过本机 `google-colab-cli` 环境启动 `InstalledAppFlow.run_local_server`（`prompt=select_account consent`）弹出 Google 选账号授权页并自动写入系统钥匙串（未安装 CLI 时明确提示先下载安装）。
  - **Google Flow**：主按钮直接在 `ego lite` 弹出 Google 账号选择与登录页并登录跳转 Flow，同时在积分栏常驻「绑定/切换 CLI 账号」按钮直接拉起前台 Chrome 执行 `gflow auth login --browser chrome`。
  - **双通道统一**：MCP Server 新增 App-only 工具 `wb_login` 与 `wb_open_ego`，使 Sidecar 面板与对话框 MCP App 面板拥有完全一致的真授权体验。
- **多模型生视频提示词编译与双线融合升级**：
  - `prompt_craft.py`、`prompt_guard.py` 与 `api.py` 新增 `omni` 模型、`--submodel`、`--has-end-frame`、`--edit-instruction`、`--on-screen-text` 与 `--character-orientation` 参数支持与校验；指南与技能文档升级为「Agent 先按目标模型原生语法自研 6 维导演主稿 + 已接 LibTV 时默认走一遍 0 积分垂类 Skill 抽微控细节双线融合 + 本地三步清洗与 `--strict-richness` 门禁」。
- **上游外围基线更新**：同步更新 HyperFrames `0.10.46`、PySceneDetect `0.7.4`、`gflow` `0.119.0` 与云端 Blender `5.2.6` 基线。

## 1.5.7（2026-12-19）

- **全满血本地模型清单与无 Colab 自适应制作方案**：
  - 本地安装档位全面切换为当前配置可运行的满血模型（含 Whisper `large-v3-turbo`、BiRefNet 满血抠像、SigLIP 2 SO400M 中文搜镜等，自动识别并支持清理历史残血权重），控制面板按「模型名称 / 配置要求（内存+显存）/ 功能」通俗三列展示并支持单装自选。
  - `openedit doctor` 新增 `production_profile`（输出本机 `ready_techniques` 与缺项 `unavailable_and_alternatives`），在未接入 Colab 或仅本地满血配置下自动围绕本机能力定制可执行制作方案，避免执行中途卡死。
- **全局后台任务进度条与通俗提示统一优化**：
  - 新增 `job-format.ts` 将所有后台任务原始日志翻译为通俗步骤与进度条，默认折叠原始日志并支持随时展开排障；收起日志不再丢失进行中的进度展示。
  - 修复重复点击安装/升级触发 `Another openedit bootstrap task is already running` 报错的问题：自动认领并重连运行中的后台任务，同时在面板与后台新增取消任务能力（Sidecar `POST /api/job/cancel` + MCP `cancel_job`）。
- **生视频提示词防干瘪 6 维门禁与创意前置全流程 LibTV 0 积分抽词二次纯净**：
  - `prompt_guard.py`、`prompt_craft.py`、`gflow.py` 与 `api.py` 新增 `--strict-richness` 生视频细节密度门禁：扣除纯否定句凑字数后核查景别焦距与单轴运镜、前中后景纵深、主光色温与材质、分秒动作因果、物理支撑点及声音时间线 6 维细节，同时补齐中文运镜动词锚点与非人角色 `撑腰` 穿帮检测。
  - 制片指南、提示词参考手册与 `editing-workbench` 核心技能固化「第 0/1/2 阶段创意前置默认先用 LibTV 对应垂类 Skill（`autoGenerate: false`、0 积分，分段取回防截断）抽齐导演细节 → 本地三步二次纯净 + `--strict-richness` 零告警；第 3 阶段后期精剪与小微调直走本机开源剪辑链」。

## 1.5.6（2026-12-18）

- **新增通用 `ego` 网页 AI 接管栏与标准接管协议（支持即梦 / 可灵 / 海螺 / Vidu / Runway / Flow 及任意自定义网站）**：
  - 主面板在三张云端卡片下方新增紧凑的 **「`ego` 网页 AI 接管」** 横条：预置 Google Flow、即梦 AI、可灵 AI、海螺 AI、Vidu、Runway 快捷入口，同时支持输入并保存任意 `https://` 生图/生视频网站（持久化到 `config.env` 的 `OPENEDIT_EGO_AI_SITE` 与 `OPENEDIT_EGO_CUSTOM_SITES`，Sidecar 新增 `POST /api/ego/open` 与 CLI `open-ego`），点击即直接用 `ego lite` 浏览器打开登录。
  - 在制片指南与核心 `editing-workbench` Skill 补充通用 `ego` 网页 AI 接管协议：用户在任意网页登好后，Agent 可通过 `ego-browser` 直接认领已打开的标签页或首选站点，按目标平台模型家族编译并清洗提示词、现场 `snapshot` 操控、登录/验证码/付款 `handOff()` 交用户点按，下载素材统一经 `openedit normalize-media` 与防穿帮质检进入剪辑工程。

## 1.5.5（2026-12-18）

- **Google Flow 切换为 `ego lite` 网页版为主 + 保留 `gflow CLI` 多账号积分查询**：
  - 后端新增 `discover_ego_browser_cli`、`discover_ego_app_exe` 与零子进程只读探测 `_probe_ego_local`，自动识别本机 `ego lite`（`ego-browser`）安装状态、版本号与本地登录会话，并同步至工作台主面板与设置页连接引导；未绑定 `gflow` 账号时自动隐藏误导性的 `0 Credits`。
  - 主面板点击「在 ego 登录 / 打开」自动直接拉起 `ego lite` 打开 `https://flow.google.com/`（未安装时主按钮「下载 ego」直达 `https://lite.ego.app/`）；同时完整保留多账号积分展示、`刷新积分`、`gflow auth login --browser chrome` 一键绑定及 `ego-browser import --browser chrome` 一键复制命令。

## 1.5.4（2026-12-18）

- **工作台接入 LibTV 扩展与全员三卡并排展示**：新增 `libtv-workbench` 托管插件模板（Remote MCP `https://mcp.liblib.tv/mcp`，安装时若检测到全局 `LibTV` 配置自动去重复用），在工作台主视图将 `Google Colab`、`Google Flow` 与 `LibTV` 并排展示，支持在线刷新 LibTV 网关与当前 VIP 权益状态（OAuth 凭证仅驻留内存，严禁落盘缓存）。
- **三插件统一补齐「下载安装 / 下载更新」与「登录」自动跳转按钮**：在主面板三张卡片、设置页云端连接引导及可选扩展列表中，为 `Google Colab`、`Google Flow`、`LibTV` 全部加上下载与登录按钮；点击「登录」支持在桌面浏览器自动打开对应官网，或未授权时直接拉起 `colab usage` / `gflow auth login` OAuth 流程（Sidecar 新增 `/api/open-url` 与 `/api/auth/login` 路由）。

## 1.5.3（2026-12-18）

- **复用已校验的 Craft 后端，避免安装推荐组合时重复下载与版本降级**：修复 `bootstrap_tools.py` 仅检索新版 `*-workbench` 缓存目录而忽略 `upstream-state.json` 中已通过 `active_pair` / `verified_versions` 校验的现有 `filmcraft`（如 `0.21.1`）与 `effectcraft`（`0.26.0`）的问题；满足版本与 SHA-256 校验时直接判定为 `already_installed` 跳过重复下载，并防止已验高版本被回写成低基线版本。

## 1.5.2（2026-12-18）

- **补齐 Linux Craft 工具包 SHA-256 锁定并修复云端发版阻塞**：为 `bootstrap_tools.py` 中的 `filmcraft`（`0.21.0`）与 `effectcraft`（`0.26.0`）补齐 `linux-x64` / `linux-arm64` 哈希校验，修复 Linux ARM64 资产文件名架构映射（`aarch64`），并使 `tests/test_bootstrap.py` 跨平台兼容 `ubuntu-latest` 发版 CI，打通从 `v1.3.3` 停滞以来的云端 Release 自动发布。
- **优化版本面板“本地领先云端”提示**：当本地运行版本高于 GitHub Releases 公开最新正式版时，面板不再矛盾地提示“当前已是最新正式版”，改为明确展示“本地领先云端”状态与等待发版引导。

## 1.5.1（2026-12-18）

- **轻量插件首装与 3 步傻瓜式引导**：`bootstrap/install.ps1`、`bootstrap/install.sh`、`Install.cmd` 与 `Install-macOS.command` 默认走新增的 `-PluginOnly` / `--plugin-only` 模式，新用户将仓库发给 AI Agent 后只需 ~20 MB 秒装插件本体，打开 Antigravity 面板自动跳转到配置推荐页。
- **一键推荐自动补齐 FFmpeg 与实时进度**：在面板点击「一键采用推荐组合」后，自动尝试通过 WinGet（Windows）或 Homebrew（macOS）补齐 FFmpeg/FFprobe，并将下载安装进度实时输出到任务日志中。
- **Colab / Google Flow 交互式连接引导**：在面板内新增带状态检查的「云端算力与扩展连接引导」折叠区，提供一键安装扩展、一键复制 `colab usage` / `rclone` / `gflow auth` 授权命令及 Colab 个人账号计费提示；同步补充 `README.md` 与 `docs/team-plugin-guide.md` 的 Agent 首装流程说明。

## 1.5.0（2026-12-18）

- **按本机硬件自动推荐组合（`detect_hardware` + `recommend_setup`）**：自动识别 NVIDIA 独显与显存、Apple Silicon 芯片、系统内存与工具盘可用空间，结合 Colab 云端就绪状态动态推荐最适合的本地 / 混合 / 云端算力模式与安装档位，并在工作台面板顶部提供推荐卡片与动态 `推荐` 徽标（完整保留全本地四档入口）。
- **「运行版本与在线更新」可视化卡片**：在控制面板「环境与安装」页新增版本与在线更新卡片，直观展示当前界面版本、实际运行后台、通信桥接通道与目标版本，支持「检查更新」「核验前后台版本」「立即更新 / 重新同步」与「查看发布页」，默认用清晰的一句话状态反馈替代原始 JSON 运行日志。
- **本地安装档位修复**：面板安装本地 AI 档时若检测到 NVIDIA 独显自动启用 `--gpu`（CUDA 加速）；修复非源码拷贝版（`-InstallCopy`）用户点击本地 AI 档时误执行 `pip install openedit-engine[all]` 报错的问题，改为从已安装包元数据解析可选依赖。

## 1.4.0（2026-12-18）

- **云端 Colab 瘦客户端与高速缓存管线**：新增 Colab GPU 云端 AI 套件、Drive 惰性模型缓存、并行分片 Range 下载 / 8MB 断点续传与 SHA-256 去重、无损智能预压缩与直通、NVENC+FP16 异步管线、本地重型 AI 清理；固定云端 Linux 同步标签并接入 TRELLIS.2 与 Qwen3-VL 审查追踪。
- **云端全维穿帮审查（`blooper-qc`）**：接入 VideoScore2 + YuNet/SFace + Grounding DINO + Qwen3-VL 商业安全流水线及 1280p/8fps QC 代理。
- **AIGC 片型路由与提示词编译升级**：新增 `aigc-production-workflows` 指南与 `prompt-craft route` 片型工作流路由、反僵硬 I2V 门禁、`motion_showreel` 风格配置，修复 Windows GBK 控制台 UTF-8 输出问题。
- **PS 修图工作台协同与面板重设计**：新增 `retouch-bridge`（`.pcraft` 分层导入、视频抽帧交接与多路径 ArtCraft CLI 自动探测）、协作伙伴状态探测，以及工作台面板极简无边框单色细线重设计。
- **剪辑质检增强**：补全 HyperFrames 子合成扫描与反 AI 排版门禁、提炼 `cinema_trailer` / `corporate_promo` 质检规则并修复 `applyFill` 与 4K MotionTile 内存溢出。

## 1.3.2 – 1.3.3（2026-12-12）

### 短剧导演、提示词净化与切点审片升级
- **提示词防污染与系列人物圣经（`prompt_guard.py` + `openedit gflow lint`）**：落地 `no-pink-elephant` 负面禁令去污检测、多主体跨角色属性串色检测、`cast-bible.json` 系列人物与中近景群演独立纯净 `ref_*.jpg` 强制覆盖校验、以及同场光影一致性/围城机位侧/溃退统一方向矢量的镜表拦截闸。
- **切点并排照与短剧门禁（`audit --profile short_drama`）**：自动生成 `cut_boundaries.jpg`（`prev_tail | next_head` 并排对照拼图 + Oklab 日夜/色温跳变检测），配合图形字幕零间隙碰撞警告、`emotion_curve` 情绪曲线核验与「导演二次加工卡（Director's Pass）」。

### 原创配乐与本机 3D/新机同配部署
- **ACE-Step 1.5（MIT）短剧/国风配乐引擎升级**：新增 6 套短剧/国风/情绪预设（共 12 套，含 `guofeng_comedy`、`epic_ancient_battle`、`warm_nostalgia`、`short_drama_tension`、`emotional_reversal`、`quirky_stinger`），新增 `openedit music-gen score` 按时间轴情绪曲线自动分幕配乐与设置谷底静默窗口，并接入真实上游 `AceStepHandler` + `generate_music` 本地/Colab 推理通道。
- **本机 3D 与一键同配引导器（`bootstrap_tools.py` / `setup.ps1` / `setup.sh`）**：将 `deepfilternet`、`blender_skills`（28 套 `EL4CTEO/blender-skills`）及可一键走国内阿里云/魔搭镜像安装的 `acestep`（PyTorch 2.6 `cu124`/MPS + `torchao==0.9.0` + MIT 权重）纳入分级安装器，安装脚本新增 `-WithAceStep` / `--with-acestep` 及双目录 Skill 同步。

## 1.3.1（2026-11-30）

- 修复 `openedit bootstrap --help` 遇到 Windows 默认路径时退出报错的问题。安装帮助现在能显示工具和引擎目录，并覆盖了实际 CLI 入口的回归测试。

## 1.3.0（2026-11-30）

- 锁定 FilmCraft 0.21.0、EffectCraft 0.26.0 及对应的便携包校验值。开发者记录上游变更、验收候选组合和回退，用户 MCP 只检查工作台 GitHub Releases。
- Agent 可直接查看工程的合成 PNG。时间线按顺序列出字幕轨和图形文字；同一句多次出现时可用序号定位、改字并回看。
- 导出 OTIO 或 FCPXML 时，工作台为每条字幕轨和含图形文字的视频轨生成 UTF-8 SRT，在构建报告中列明对应关系。SRT 可在接收端单独导入以恢复正文和时间，样式保存在原生工程中。
- 修复自定义字幕轨名称被当作轨道 ID 的问题，多语言字幕可以分别设置样式并保存。安装发行版时，两个后端准备完成后再切换活动组合。保留上一组供回退。
- 增加按项目版本批量修改时间线、撤销与恢复、中断后分段续导、本地旁白、稳像、变速和透明贴纸。
- MCP 握手报告实际工作台版本。`capabilities --live` 核对两个后端的实际工具和命令。修复运行时自检帮助和动效配方目录的过期计数。
- 更新 Pillow、NumPy、imageio 和 fontTools。新安装固定 PySceneDetect 0.7.3、HyperFrames 0.10.0 和 GSAP 3.15.1；修复搜镜偶尔忽略已安装场景检测器的问题。
- 工作台自有代码和文档采用 MIT 许可证。

### 剪辑与原生转场

源自《罪恶王冠 · Departures》五版完整抒情 MV 实战打磨的一轮引擎能力与创作审美升级，聚焦“告别突兀 UI 包装盒、用克制且惊艳的原生蒙版与光影 Shader 承接叙事”。

### 新增与修复
- **新增 4 套抒情/影视 GL-Transitions 原生转场预设（`shader_fx.py`，现共 23 套）**：
  - `luma_highlight`：高光亮度蒙版溶入（晴空/瞳光/光柱优先柔和溶解，带极轻暖光边）。
  - `luma_shadow`：暗影柔和漫入（夜色/回忆收束与尾奏闭环）。
  - `organic_diagonal_wipe`：低频分形噪点扰动的大羽化有机水雾斜切擦除（告别硬直擦除线）。
  - `crystal_prism_dissolve`：菱形旋转晶体颗粒柔溶（适配结晶/星尘/离别意象，带轻冰蓝折射光边）。
- **修复 `hyperframes_backend.py` `filmstrip_reel` 两处缺陷**：
  - 修复 `2..5` 格在 `1920px` 宽屏下总宽不足导致右侧空出约 1/3 死黑带的问题（低于画布宽时自动等宽扩满全条，仅 `6..8` 格以上走带）；
  - 修复脚本中误引未定义变量 `n_frames`（实为 `nFrames`）导致角标计数始终卡在 `1 / N` 的 JS `ReferenceError`。
- **同步 `api.py` Schema 与知识检索**：补全 `shader-fx transition`（23 套）与 `effect`（28 套）全部枚举，并在 BM25 词表补充「亮度蒙版」「不规则转场」「抒情」等触发词。

### 创作与审美规范升级
- `guides/planning.md` 与 `references/styles/anime-mix.md` 明确区分**商业/平面 MG 包装流**与**影视/抒情 MV 原生流**：严禁向慢歌硬塞战斗库与突兀 UI 盒，确立“80% 柔叠化打底 + 20% 有画面/歌词因果的原生大羽化蒙版与有机 Shader 转场”方法，并沉淀完整实操避坑清单。

## 1.2.0（2026-11-28）

对照用户提供的 4 个参考 AE 工程（5.16 / 7.11 / 7.20 / 福利连）做的一轮补课，详见
`runtime/references/` 下的 `引擎补课计划.md`、`补课计划-AE工程.md`。

### 新增能力

- **扫光** `light_sweep`：CC Light Sweep 式单次定向光带扫过画面，`direction`/`width`/`sharpness` 控制角度与软硬边。
- **镜头光斑** `lens_flare`：Optical Flares 式点光源，核心光晕 + 水平拉丝 + 沿光轴的多重鬼影光环。
- **绿幕/蓝幕色键抠像** `chroma_key`：YUV 色度距离抠像 + 自动去绿/蓝边 spill suppression，配合 `--alpha` 导出透明通道。
- **边缘粗糙化** `roughen_edges`：AE Roughen Edges 式噪声位移毛边轮廓，手撕纸/做旧质感。
- **网格变形/人偶定位** `mesh_warp`：Puppet Pin / Mesh Warp 式局部网格变形，最多 3 个软边界定位点，可关键帧摆姿势，也可叠加持续摆动做头发/衣角生命感。
- **百叶窗转场** `venetian_blinds`：条状揭示新画面，`count`/`vertical` 控制条数和横竖方向。
- **持续湍流扭曲** `turbulent_displace`：AE Turbulent Displace 式连续湍流置换，多octave噪声场随时间演化整屏形变，区别于转场类一次性扭曲，可挂满全片。
- **持续极坐标扭曲** `polar_warp`：AE Polar Coordinates 式极坐标映射，默认强度调成轻微镜头弧度感，可配持续旋转；原型默认强度过猛（会把画面挤成一个圆洞），已核实收窄默认值。
- **逐字文字动画** `kinetic_text`（5 种风格）与路径画线生长 `line_draw`：对应参考工程里常见的文字入场和 Trim Paths 路径修剪用法。
- **缓动曲线**：新增 5 条基于参考工程关键帧速度/影响力统计换算出的贝塞尔曲线预设。
- **扫光+镜头光斑+调色 风格预设**（3 套，`recipes.md`）：`warm_cinematic`/`neon_night`/`action_impact`，每套是"调色 → 扫光 → 镜头光斑"的三步链式配方，均用试验台真实画面渲染验证过。

### 文档

- `camera-transitions-rhythm.md` 新增第四节：对 4 份参考剪辑表做的节奏统计（节奏重点间隔中位数 0.53s、均值 0.94s），及"主轨少切、靠上层元素带动节奏"的结论。
- `capabilities.md`、`recipes.md` 同步补充上述新能力的参数说明与使用边界。

### 说明

这轮缺口是对照这 4 个参考工程排出来的，不是通用结论；以后拿到新参考素材仍需走"统计用量 → 核对能力 → 排优先级 → 补上并验证"的流程。
