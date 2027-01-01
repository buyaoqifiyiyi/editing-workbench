---
name: modeling-workbench
description: 3D 角色制作与跨工作台协作统一插件：按严格生产 SOP 推进 Midjourney 原画定稿、Nano Banana 3 四视图、Tripo 整体建模、拆分与独显/合体人工复审、人体/发型/妆容/饰品/材质精修、官方 Blender Lab 6 视角 Cycles 实渲验收及可选绑骨交付；也支持对用户指定的已有模型做局部体检与跨台交接；白模预演用 whitebox，2D 立绘动效用 mesh-avatar。
---

# 3D 角色制作插件（Modeling Workbench · 生产 SOP）

本插件是日常 3D 角色制作与跨工作台协作的**唯一默认入口**。用户直接用自然语言说明目标与素材路径，Agent 在后台严格按本 SOP 与本机引擎单一事实来源（`cw_workflow` / `cw_route_problem` / `cw_project_status`）接续执行——**不得自由跳步、私自换工具，也不要求用户手切阶段或敲命令行**。

## 1. 模式、旧版 MCP 探测与执行铁律（强制）

- **开工先查版本能力标记（旧版 MCP 缓存防呆）**：
  - 调用 `cw_workflow`（或 `cw_doctor`），确认同时返回旧标记 `sop_enforced: true`（`sop_version: "sop-v1"`）、`professional_tools_enforced: true`，以及新标记 **`split_visual_review_enforced: true`**、**`workflow_policy_revision: "sop-v1.1-20261230"`**、**`workflow_capabilities.stage_04_split_visual_review_gate: true`** 与 **`workflow_capabilities.independent_part_routing: true`**。
  - 若宿主缓存了旧版 MCP 进程缺少任一标记，**严禁沿用旧缓存，也严禁宣称运行中 MCP 已热重载**；直接改走本机最新独立 CLI 兜底：
    `%LOCALAPPDATA%\CharacterWorkbench\venv\Scripts\character-workbench.exe`（或同目录 `python.exe -X utf8 -I -B -m character_workbench`）。
- **双模式分工**：
  - **新建 / 重制 / 升级角色 → 必须 `workflow_mode="production"`（默认）**：经 `cw_create_project(..., workflow_mode="production")` 建档，每步前后核对 `cw_project_status` 的 `next_action` 与阶段门禁；遇故障先调 `cw_route_problem(query, project_dir=...)`（或 CLI `route <query> --project <dir>`）按真实工程上下文分流。
  - **已有资产局部处理 / 单点体检 / 跨台单图 → 仅此时显式 `workflow_mode="asset"`**（或离线 `openedit modeling` 六项基础检查），绝不可凭 `asset` 工程宣称完成全流程生产。
- **专业工具优先、最小样本与连续 2 次停手铁律**（细则由 `cw_workflow` 的 `sop_policy` 与 `cw_route_problem` 编码输出，文档不复写参数）：
  1. **现成专业/开源工具优先**：优先使用经验证的专业插件、资产库或已核许可的开源工具（MPFB2 / AnyHair + 官方毛发节点 / Ucupaint / Tripo 或 JewelCraft 原库 / Blender Cycles）；Python 仅作调度、批处理、转换、局部校正与质检，**禁止自编简易建模算法或长求解器替代专业工具**。
  2. **最小难接缝样本 A/B 验证**：切新工具或修难区前，先查同源素材与工具清单，挑**最难接缝做单次最小样本**，用同机位灰模/纹理对照与硬指标判定。
  3. **连续 2 次停手换路线**：同一路线**连续 2 次无实质改善，或任一次伤及保护区（五官/眉眼/耳廓/颈口与原 4K 外观）**，立即停止盲试，切换成熟替代工具、局部重拓扑/局部替换或回上游补件（涉及重生图、重建或额外扣费须另行人工审批）。
  4. **缺工具即停机不降级**：指定插件、原资产或官方 Blender Lab MCP 不可用时，立即停在对应阶段如实报告，未经用户明确同意严禁降级或代填伪造回执。

## 2. 标准生产 SOP（01–10 主流程 + 11–14 可选动态交付）

> **人工边界原则（不加无端停顿）**：仅在 **01 原画选稿**、**02 四视图确认**、**04 独显+合体拆分复审**、**10 静态多视角验收拍板**，以及涉及**额外扣费/重生图重建/工具缺失降级**时停下请用户审批；其余阶段通过技术门禁即可顺畅推进。

| 阶段 | 指定工具 / 渠道 | 最小交付物与真实证据 | 安全复用 / 并行检查点 | 失败切路线与人工边界 |
| --- | --- | --- | --- | --- |
| **01 原画设计** `01_concept` | **Midjourney**（`ego-browser` 网页版；禁跳过 MJ 由内置/NB3 代定审美） | 候选图交用户选定；仅已选原画导入 `concept_art`（`source="Midjourney:selected"` + 选稿依据 `label`；未选入 `reference_images`）+ **前置遮挡/可拆清单**（标出大帽、重刘海、贴脸发丝、耳罩/发饰/领饰等高遮挡或易粘连区） | 定稿原画只读复用至 02/10；未选稿前不并行开 02/03 | 缺真图或选稿依据停在 01；**人工选定原画为强制门禁** |
| **02 多视图生成** `02_multiview` | **Nano Banana 3**（`ego-browser` 操 `flow.google.com`，多参考/高思考/2K 原图；先正面静息 A-pose 再锁左/右 90° 与背面 180°） | 保持固定 **4 槽独立单图**（`multiview_front/left/right/back`，`source="Google Flow · Nano Banana 3"`）+ 全量 `multiview_check(allow_partial=False)` 联系表；**仅当 01 清单确有遮挡大缺件时**，单做**无帽/无遮挡补充参考**（另存独立参考，不替代原 4 槽） | 技术核验通过后，仅可并行跑无远端 key 的本地离线 `tripo_prepare` 备料；无遮挡补充参考仅按需另审，不阻塞正常无大遮挡角色 | 禁拼图裁切或镜像充数；身份或朝向漂移返修重出；**须用户审看并批准 `02_multiview`（补充参考另行审图）后方可提交 Tripo** |
| **03 整体建模** `03_base_model` | **Tripo Studio MCP**（核价确认 → 上传 02 已批四图取 `object_key` → `tripo_multiview_to_model` → 导出下载 GLB） | 真实 Tripo 整模 GLB 经 `tripo_import_result` 入库（真实 36 位任务 UUID、模型 UUID、交接记录与 SHA-256；>25MB 仅允许同 SHA-256 `reference` 引用） | **03 母模锁定为全角色比例、身份、4K 基准与常规外露件母源**（只读保护，后续 04 拆分、试验与独立替代件一律在独立副本进行，绝不覆盖原 03 母模） | 容器/网格/UV0/贴图校验失败或渠道受阻停在 03；禁手工标完成或非 Tripo 冒充；**原生分件 `generate_parts=true` 绝非默认方案**（仅本次冬雪 `texture=false` 个案实证，不外推全角色/全配置；仅核清 schema/兼容/纹理限制与报价审批后按需试验） |
| **04 模型拆分** `04_split_audit` | **Tripo 分件 / Blender** + 本机 `mesh_inspect` → `mesh_split`（可选 `mesh_relabel`）→ `mesh_audit_repair` + 按需开源库/工具（见第 3 节） | 拆清头/发/体/衣/鞋/饰，产出同源链 `parts_manifest`、`scene_bundle`、最新 `mesh_audit_report` + **单件独显与戴帽合体多视角灰模/纹理对照图** | **原件完整优先复用**；可做同源 `balanced`/`detailed` 归属对照；保留原 4K 仅限同拓扑逐面回绑；重拆/改标/重审前先做难接缝单样本核对 | **强制人工复审门禁**：技术 audit 过关仅至 `passed_technical`（`next_action` 仍留 04）；**摘帽后仍须独显验收独立完整头与完整无帽发型 + 戴帽合体多视角核看，并由用户登记 `04_split_audit` 批准（`approved_human`）方可进 05**；退回（`rework_required`）严格阻断 05+ 与交付（含 `--allow-draft`），连续 2 次无改善即切路线/按第 3 节分部位选型或回上游补件 |
| **05 人体精修** `05_body_face` | **MPFB2 CC0 `base.obj`**（验 SHA-256 指纹，标为参考网格）+ `body_register`（局部辅助可接 `region_sculpt`） | 非共线标志点 + 有效 `body`/`feet`/`shoes` `target_part_id` 无镜像配准（真 Z 区间裁剪为局部支撑，严禁整身插入；或 `reference_only=True` 配准后对同一目标跑有效 `region_sculpt`）+ `body_fit_report` | 05 更新 `scene_bundle` 不误废已过 04 批准；05 完成后，**06 发型与 07 妆容写独立目录可安全并行准备**（写 `scene_bundle` 的 08 须串行落盘） | 禁 `source_part_id`、伪造注释头、共线点、未命中修形或单跑 `region_sculpt`；缺 MPFB2 停在 05 报告；若查出跨件粘连/大缺面退回 04 |
| **06 发型精修** `06_hair_groom` | **受信 AnyHair standalone** + **Blender 官方毛发节点**（`hair_solve_anyhair` / 局部 `hair_recomb` / `hair_diagnose` / `hair_collision_check`） | 同次 AnyHair 求解的 `hair_raw_npz`/`hair_curves_npz`/`hair_solve_report`，以及覆盖全部可见 `head`/`accessories` 障碍物的急折诊断与射线穿插报告；10 须验官方毛发节点（`Duplicate Hair Curves` → `Frizz Hair Curves`）非零求值 | 只读复用 05 `scene_bundle`，可与 07 妆容并行准备；无 04 拆分缺陷/退回时的单纯梳发与微调在本阶段闭环 | 严禁 `hair_generate_guides`、外部 NPZ 或障碍物子集偷过；缺 AnyHair 停在 06（Hair Tool / 3D Hair Brush 未适配须另确认）；脸粘发/帽下缺顶须退回 04 |
| **07 妆容精修** `07_makeup_skin` | **Ucupaint**（官方 Blender Lab `makeup_prepare_ucupaint(source_blend=..., source_material=..., target_part_id=...)` → `makeup_import_manifest(input=..., ucupaint_receipt=...)`）；Krita 仅 `.ora` 互通 | 已结案 Ucupaint 回执 + 5 层唯一非空 RGBA sRGB + 2 张 L Non-Color（Roughness / Coat Weight）同分辨率 PNG 实时哈希一致 + 可重开 `.ora` | 复用 05 `scene_bundle`，输出独立角色，可与 06 发型并行准备 | 生产模式必传 `source_material`（多头部必传 `target_part_id`）；禁 `makeup_build` 替代，不以 `.ora` 充当 Krita 执行证明；缺 Ucupaint 或图层停在 07 |
| **08 饰品精修** `08_garment_accessories` | **Tripo 原分件**（普通饰品）或 **JewelCraft 原版 `gems.blend` 资产库**（`accessory_prepare_jewelcraft` 验指纹隔离提取，标素材库调用）+ `accessory_mount` | 逐件 `accessory_mount`（显式 XYZ、子件联动、主/子件均无 `floating_warning` 悬空告警且同次 GLB 校验通过）；明确核验无饰品角色方标不适用 | 依赖 05 `scene_bundle`，修改 `scene_bundle` 串行落盘后再进 09 | 清单缺失/损坏/未分类/隐藏饰品绝不判无饰品（须先 `mesh_relabel`，并重走 04 审计与人工复审）；悬空告警或未溯源饰件停在 08 |
| **09 材质精修** `09_materials` | `material_apply`（PBR 与当前头部 7 层妆容配方预备）+ **官方 Blender Lab Cycles**（Principled BSDF 接线与实渲核验） | `material_recipe`（绑定指定头部 7 层妆容与 Non-Color 通道，共享材质自动隔离）+ 自含 `assembled_glb` + 同批静态 Cycles 实渲回执 | 汇聚 07 妆容与 08 服装饰品；**与 10 复用同批 6 视角官方 Blender Lab Cycles 回执核验**，不重复渲染两遍 | `material_apply` 仅预备（禁关 `export_glb`），须叠加 Cycles 回执核验 Principled BSDF 接线、头部妆容接线与全量打包方过 09；Blender Lab 未连停机报告 |
| **10 最终验收** `10_static_review` | **官方 Blender Lab MCP**（`blender_prepare_job` 生产静态默认自动补全 6 视角 Cycles + 官方毛发节点且不隐式混入绑骨 → `blender_import_receipt`）+ `review_sheet` | 6 视角独立 PNG（`front/side_R/side_L/three_quarter_R/rear_back/full_front`）同规格去重 Cycles 回执 + 含定稿原画 7 图无空白无重复 `review_sheet`（`evidence_tier=cycles_render`） | 本机 CPU `review_snapshot` 仅存 `preview_*` 作快速自检，不替代实渲；**静态交付过人工批准后可直达 14（跳过 11–13）** | 禁拿 CPU 快照或手写标签冒充 Cycles 实渲；**须用户人工审看联系表拍板**（严禁代批），退回按 `cw_route_problem` 回到对应阶段 |
| **11 重拓扑与变形笼** `11_retopo_cage`（可选） | `cage_loft` / `rig_build_offline`（整模全四边面手工重拓扑属 `reference`） | 纯四边面开放变形笼 `cage_meshes_npz`、`cage_obj`、`cage_topology_report`（零重顶/退化面/非流形/反绕） | 依赖 10 静态验收通过；如修改四边笼须重新传权 | 能力级别明确标 `approximation`（原三角高模 + 四边传权笼，不冒称整模全四边面重拓扑） |
| **12 绑骨与权重** `12_rig_weights`（可选） | `rig_build_offline` → `rig_check` + `rig_pose_validate` + 官方 Blender Lab 隔离装配（`blender_prepare_job` / `blender_import_receipt`） | 骨表无环、千分权重严格和 1000、焊接三角邻接测地扩散防串权、离线摆姿复位报告与 `rig_*` 隔离回执 | Blender 绑骨回执独立存 `rig_*` 角色，**不覆盖 10 静态验收** | 权重/复位未过停在 12；VRM1 骨映射元数据不等于已导出 VRM 文件 |
| **13 动作测试与物理近似** `13_motion_physics`（可选） | `motion_export_skinned_glb` / `motion_retarget_bvh` / `motion_secondary_preview` | 带权 GLB、BVH 根位移与足滑步诊断、裙尾延迟近似报告 | 仅在用户要求动态测试时运行；只读引用 12 绑定资产 | **动态实证边界**：FK/BVH 验绑技术可运行 **≠ 真人自然表演**（真人感需重心先转移、骨盆承重、全身 IK 锁地、肩胯联动、真实物理碰撞与表情控制，属 `reference`） |
| **14 最终交付验收** `14_final_delivery` | `delivery_verify` / `delivery_package` / `verify-package` + FFmpeg/FFprobe | 自动剔除过期产物、去敏绝对路径的相对路径清单与 SHA-256 可搬迁交付包（含视频必过 `ffprobe` 计帧与 `ffmpeg -v error -xerror` 全流解码） | 静态模式可由 10 直达；交付打包与复核纯本地只读校验 | **即使 `--allow-draft` 草稿模式也绝不跳过 01–10 专业工具门禁与 04 人工批准**；汇报严格执行三层验收分离，绝不代批 |

## 3. 第 04 步拆分复审、实测证据与开源工具边界

- **强制视觉复审与代码门禁（04 → 05 单一事实来源）**：
  - `mesh_audit_repair` 技术通过仅进入 `passed_technical`（`sop_passed_for_next=False`，`next_action` 留 `04_split_audit`）。
  - 必须完成**独显检查**（**摘帽/摘饰后仍须验独立完整裸头/脸部、完整无帽双马尾/全发型与摘饰本体**）+ **戴帽/全件合体多视角灰模与纹理检查**，由用户明确认可并经 `cw_record_review(..., stage_id="04_split_audit", verdict="approved")`（CLI `review --stage 04_split_audit --verdict approved`）登记后变为 `approved_human` 才放行 05。
  - 用户退回（`rework_required`/`rejected`）将 `status="rework_required"` 与 `next_action="04_split_audit"` 锁死，阻断 05、下游全部阶段及 14 交付（含 `--allow-draft`）；自动重跑 `mesh_audit_repair` 绝不覆盖用户退回反馈；重跑 `mesh_split`/`mesh_relabel`/`mesh_audit_repair` 或换件（即使产出同哈希）均使旧 04 批准自动失效（`invalidated`）；下游 05/08/09 合法更新 `scene_bundle` 不误废已过 04 批准。
  - 遇脸粘发、眉眼误切、摘帽缺顶、发饰粘连或局部反复手修仍穿插，调用 `cw_route_problem`（传 `project_dir` 或上下文）会直接回流 `04_split_audit`（04 待审/退回上下文优先于 05–14 请求；普通选型询问不伪报拆分缺陷，无拆分缺陷与退回时的单纯梳发/正常饰品归正仍走 `06_hair_groom`/`08_garment_accessories`）。
- **分部位独立件选型与配准边界（单一事实来源见 `cw_workflow` `sop_policy.part_routing_sop` / `tool_evidence_registry.winter_independent_parts` 与 `cw_route_problem` `part_routing`，不复写量化大表）**：
  - **原件优先与审批红线**：完整无缺损的 03 母模外露件/小饰件优先复用（`reuse_intact_original_part`）；全部选型返回仅作建议（`advisory_only: true`、`production_approved: false`）而非自动动作，**任何独立件重生成/补图或额外费用须另行人工审批**，且绝不覆盖原 03 母模。
  - **按需参考选型原则（冬雪单角色静态对照参考，不直接外推全角色/全品类）**：
    - **带功能内腔/压合面/内衬/指定背面缺损的硬饰** → 首选明确画出凹腔的**受控正背双图 `B2`**（`cavity_controlled_front_back_B2`），不用自动四视图 `B1` 盲猜厚度/内腔；**冬雪 `B2` 背面系常规内置单图编辑生成，非 Flow 四视图**。
    - **无内腔/不需要内衬的简单凸面且原件缺失** → 才按需考虑**单图 `A`**（`simple_convex_single_view_A`）。
    - **眼周切穿、缺颅、严重遮挡或明确需完整无发头** → **`C` 仅条件候选**（`bare_head_conditional_C`），须复核身份、颈口、双耳、后发与合体；**单纯粘发或帽下发型缺失绝不能无条件换头**。
    - **独立件 P2 / 智能低模 / 四边拓扑 `D`** → 仅作低模预览与法线烘焙参考（`p2_preview_bake_only_D`），**水密生产不通过（`fail`）**。
  - **开源库配准与口径边界（无自编求解器）**：耳罩类外轮廓先等比缩放平移并限制外侧采样，再调 `trimesh.registration.icp(reflection=False, scale=False)` 锁定迭代尺度；无发头用 9 点 `trimesh.registration.procrustes(reflection=False, scale=True)`；二者均验证无镜像单位旋转 `det(R_unit) ≈ +1`。表面距 `p50/p95` 为假定 1.60 m 全高的旧→新表面距（非物理装配间隙），BVH 重叠计数含合理接触区而非穿入深度，零自交仅限当次检测容差。
  - **明确未实测项**：`B2` 尚未跑 Flow 四视图对照也未扩展实测至帽子/面具/鞋履等品类；无发头 `C` 尚未实测 `delight=true`、与 06 `AnyHair` / 07 `Ucupaint` 串联、Cycles 材质光影、BlendShape 表情、绑骨/VRM 导出及跨角色复用。
- **原 4K 保护与局部修补红线**：
  - 保留原 4K 顶点/UV/贴图**仅限同拓扑逐面回绑**；不同拓扑补全件/降清件只作几何引导或独立烘焙；**P2.0 仅作轻量预览或人工重拓扑底稿**（看真四边面须用完整 OBJ 目录而非三角化 GLB）。
  - 局部重拓扑/替换仅在独立副本进行，**严格锁死五官、眉眼、耳廓、颈口与原 4K 外观**，保留原 03 母模；严禁 `mesh_assemble(extra_inputs=...)` 注入未受控部件。
- **真实个案试验记录（仅限对应角色个案，严禁直接外推全角色/全配置）**：
  - **冬雪 A2+B3 · Tripo 原生分件 `generate_parts=true`（仅本次 `texture=false` 个案）**（HD `v3.5-20261108`、`detailed`、`texture=false`，实扣 75 积分）：产出 63 件 806,892 面、0 UV/材质/贴图、非同拓扑不可回绑 4K，焊点后闭合件 **0/63**、开放边界边 **29,608 条**，脸部左眼上睑/虹膜、额头/后脑与双马尾根仍有明显破洞（仅小饰件剥离较净）。说明本次配置下整模后切与原生分件本质均为开放薄壳切分，均不能凭空补全被遮挡头颅/眼周/帽下发壳；大缺件应走专业素体/本地精修，或按上述分部位策略另审独立建配。
  - **春樱 A1+B3 · HoloPart**（顶层 MIT，子目录含 Tencent Hunyuan FlashVDM / HunyuanDiT 社区限制许可）：贝雷帽 `p27` 底缘顺碎边异常多延约 **43.4 mm** 垂挂异物且丢失 4K UV/贴图，不纳入正式管线。
  - **春樱 A1+B3 · RetopoFlow 3.4.10**（代码 GPL，Blender 5.2.2 LTS）：仅完成加载/采样与帽顶 4 面小样写回验证（未测交互 modal 主循环与眼区布线）；重拓扑优先用 Blender 原生 `Shrinkwrap` + `Poly Build` + Retopology 叠加，RetopoFlow 仅人工交互画长段布线时按需启用。
  - **春樱 A1+B3 · Tripo 官方零件补全**（`tripo_complete_model`）：单个静态件（如 `p27` 帽底）封口明显好于 HoloPart，但全 61 件贴图退化至 **64–512 px**（无 4K），仅作局部几何引导参考，不能整套替换原 4K 分件。
  - **春樱 A1+B3 · Tripo P2.0 四边面**（`tripo_smart_low_poly_model`，实扣 40 积分）：产出 13,253 原生多边形（82.25% 四边面）与 4 张 4K 烘焙图，但**合单件且含 85 条非流形边、782 条边界边**，双马尾下段与内裙偏差较大，仅作轻量预览或重拓扑底稿，不可直替高清主资产或直出可动画 VRM。
- **已核源码许可的按需开源工具（严禁把小样冒烟写成角色实测通过）**：
  - **Blender 5.2.2 原生 `Mesh Fairing` / `Shrinkwrap`**（GPL-3.0-or-later）：`Mesh Fairing` 仅核验 RNA 接口、`Shrinkwrap` 仅完成帽顶 4×4 小样贴合（`character_verified: false`）。
  - **`libigl 2.6.3`**（MPL-2.0）：当前仅完成 4 点 harmonic 极小功能冒烟（`character_verified: false`）。
  - **`PyMeshLab 2025.7.post1`**（GPLv3）：当前仅完成自交检测极小功能冒烟（`character_verified: false`）。

## 4. 跨工作台按需协作（不擅自外发或代批）

仅在用户要求跨台接力时调用对应工作台，先由 `cw_prepare_handoff(project_dir, target, out_dir, role='review_renders', view=..., intent=...)` 在**角色工程外新目录**准备并校验单图（原工程零改动），再真实调用接收端并核对回执：

- **角色 → 修图（`retouch-workbench`）**：`cw_prepare_handoff(..., target='retouch')` 生成 `workbench-handoff.v1` 清单 → 调 `handoff_import(manifest_path, work_dir)` 核对 `sourceReadOnly: true` 与 `imageProbe` 真编码；如需回交剪辑再调 `handoff_export`。
- **角色 / 修图 → 剪辑（`editing-workbench`）**：拿清单调 `openedit-engine` 的 `start_job(operation='retouch-bridge', params={'subcommand': 'import-handoff', ...})`，核对终态 `video-import-report.json`。
- **角色 → 动效（`motion-workbench`）**：仅在用户明确指定目标动效项目 ID 后调 `motion_import_assets` 并核对返回资产 ID。
- **修图 / 视频帧 → 角色**：按用途导入目标工程（生产工程未选原画前勿冒充 MJ 定稿，已有资产局部处理用 `workflow_mode="asset"`）。
- **严禁把“准备交接”说成“接收完成”，也不把“导入素材”说成“已上轨、已建模或导出成片”**。

## 5. 边界、隔离与三层验收红线

- **不替代的相近能力**：实拍转白模/白盒预演交 `openedit whitebox`；2D 立绘眨眼与飘动交 `openedit mesh-avatar`；纯视频剪辑与成片交付交 `editing-workbench`。
- **官方 Blender Lab 隔离约定**：所有 `.blend` 装配、重载或 Cycles 渲染一律仅通过官方 **Blender Lab MCP**（`execute_blender_code`）走 `blender_prepare_job` → 隔离装配 → `blender_import_receipt`；严禁直启 Blender CLI、`open_mainfile`、`save_as_mainfile`、`read_factory_settings` 或全局清理孤立数据。未连接时停止并请用户开启 Blender 与官方 Blender Lab MCP。
- **隐私与凭据**：严禁把 Tripo 签名上传 URL、临时授权头或账号凭据写入磁盘或回执。
- **三层验收分离**：汇报始终区分 **① 技术可运行**、**② 实物与静帧可见成效** 与 **③ 人工审美/真人表演认可**——绝不替用户登记 `cw_record_review(..., verdict="approved")`。
