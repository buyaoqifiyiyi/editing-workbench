# AI 视频提示词防穿帮、商业成片吸引力与最新开源生态实战手册

本手册聚焦 **提示词防穿帮、商业吸引力、双级审片与后期救片**：
- **抽卡 vs 手搓边界**：单人纯走步、空镜底板等**简单原子素材**可用 AI 生成；**镜面/门框穿镜、精准对称倒影、前景遮挡擦除、残影分身与光学折射转场**等复杂高级特效严禁整段交给 AI 抽卡蒙混，只生成干净主体与底板，核心效果必须交由 `matting` + `EffectCraft`（`portal_mirror_composite`/`ghost_clone_echo`/`match_cut_mask_wipe`）与 `shader-fx`（`god_rays`/`glass_refraction`/`anamorphic_whip`）手搓可控合成；
- **6 大以上主流视频模型规范**（Veo 3.1、Seedance 2.5、Kling 3.0/4.x、Runway Gen-4.5/Aleph、Wan 2.6/2.7/3.0、Vidu Q3/Q4、Luma Ray 3、PixVerse V7、OmniHuman 1.5、Hailuo H3；Sora 2 已于 2026 年停服）与 **8 项 OSS 生态参考**（含 `Wan-VACE`/`LTX-2`/`HunyuanVideo 1.5`）；
- **按片型分流生成模式**：短剧走 `continuity_first` 尾帧接力，化妆品/商业产品片走 [AIGC 全片型工作流](aigc-production-workflows.md) 的 `T2V` + 资产 `R2V` 动势优先分流；
- 严格区分 **Planned（计划拍的）≠ Observed（抽帧/听审实见的）≠ Accepted Canon（可进成片）**。模型声称“无字幕/不穿帮”仍须双核验。

---

## 一、六大主流视频模型提示词规范对照

| 模型 / 系列 | 核心提示词结构 | 时间轴与镜头组织 | 参考图 / I2V 铁律 | 声音与禁忌写法 |
|---|---|---|---|---|
| **Seedance 2.6 / 2.5 / 2.0** | **导演分镜单**：`@素材` 单责 → 起点定格 → 因果动作 → 落点 → 运镜(与动势解耦) → 光影 → 声音 → 尾部约束 | **2.6/2.5**：4–30s 整数秒连续切片（`0-3s:`、`3-7s:`）；**2.6 取消 480p**（原生 4K 10-bit 24fps + 精准局部编辑），试样用 `2.5 Draft` 或 `2.6 Flash` | `@Image`/`@Video`/`@Audio` **单一职责**；`first_frame` + `last_frame` 锁首尾；已挂首帧不复述外貌 | `{对白}`/`<音效>`/`(BGM)` 分轨；**引语后禁原文重复台词（防烧录字幕）** |
| **Google Flow Omni 1.2 Flash** | **五要素声明式长句**：`主体动作 + 场景 + 构图运镜 + 风格光影 + 声音 + "引号文字"`（忌标签堆砌）；改片用 `Change X. Keep everything else identical.` | **3–15s 整数秒**（11–15s 需付费方案）；多镜写 `[0:00-0:03]` + `Hard cut`；`360p/720p` 试样后免费放大 `1080p` | 参考上限 **`<=7`**（图片+`@Name` 合计；本地 `video edit` `<=5`）；**带 `end_frame` 硬上限 `10s`**；拒用于 `gflow video chain` | **无独立负向框**；易自动切镜/加对白，单镜必写 `no cuts` 与声音锁（区别于 Kling O3 与 OmniHuman 1.5） |
| **Google Veo 3 / 3.1** | `[景别运镜] + [Subject] + [Action Chain] + [Context] + [光影] + [Audio/Dialogue]` | 4/6/8s 单镜或时间戳 Multi-Shot，线性微动作链忌多重转折 | **`Ingredients`**（`<=3` 张资产，商业首选）vs **`Frames`**（首尾过渡）；**`veo-fast`/`quality` 已停用** | 用 `SFX:` 标拟音；用肯定式物理排他句替代否定词 |
| **Runway Gen-4.5 / Aleph** | 纯自然语言**正向运动**描写；`Aleph` 用 `[源视频] + [编辑范围] + [目标替换] + [保留约束]` | `Gen-4.5` 注重物理惯性与 HDR/ACEScg；`Act-Two` 做表演驱动 | `@subject` 锚定跨镜一致；`Aleph` 原位换品/重打光/去路人 | **官方不建议写负向词**（全正向直陈防发僵） |
| **Kling 4.5 / 4.0 / O3 / Motion Control** | **导演简报前置运镜**：`[景别单轴运镜] + 主体 + 单一高动能动作 + 光影 + 声音`；多镜用 `@Element1/@Image1/<<<image_1>>>` + 硬切 | `4.0`：3–30s 4K（11000 字）；`4.5 Preview`：3–45s 动漫精控（22000 字）；`O3 Omni`：3–15s `smartStoryboard`（**上限 2000 字**）；`Motion`：**上限 2000 字** | **动作迁移 `characterOrientation`**：`video` 镜像驱动视频动作与运镜（只写场景光影）；`image` 锚定参考图朝向解锁自定义运镜（驱动视频须定机位且景别一致） | 单镜严控 `1 主动作 + 1 运镜轴`；I2V 不复述首帧外貌；活跃角色 `1–2` 人 |
| **Wan 2.6/2.7/3.0 & VACE** | 主体 + 空间层次 + 速率幅度 + 光影（`2.6` 15s 多机位、`2.7` 视频修改、`3.0` 全模态） | `Starring` 跨镜稳脸；开源 `Wan 2.2+VACE` 可自托管局部重绘/换品/FLF2V | 写明 **`layered composition`** 与 `fixed/unmoving`（定机位防漂移） | 明确运动速率与幅度防边缘糊边 |
| **Vidu Q3/Q4 & Luma Ray 3** | **Vidu**：主体参考+戏剧微表情+多语对白（Q4 2K/4K）；**Luma**：推理自然语段+手绘轨迹/HDR EXR | Vidu 强情感连续叙事；Luma `Draft → HiFi` 迭代 | 多主体独立参考图；Luma 帧标注直控运动轨迹 | Luma 禁堆负向词；Vidu 控多角色视线朝向 |
| **PixVerse V7 & OmniHuman 1.5** | **PixVerse V7**：主体参考+音乐节拍运镜；**OmniHuman 1.5**：音频驱动**演技指导**（`"先…再…"` + `talking/singing` + 表情贴合语调） | 按乐句切镜 / 对齐自然语音气口 | PixVerse 对接 BPM；OmniHuman 写明真实皮肤纹理（pores/peach fuzz） | 禁过度磨皮成“AI 塑料脸”；勿混同 Flow Omni 1.2 |
| **MiniMax Hailuo 2.3 / H3** | 官方三段式：`参考素材说明 → 核心创意（主风格+主体地点事件） → 画面过程说明 → 反向提示词` | 4–15s；支持多 Shot 分段或显式写“不要切镜”做一镜到底 | 全能参考上限 9 图/3 视频/3 音频（混合 `<=12`）；首尾帧 2 图不自动切镜 | 显式标注 J/L-cut；末尾附 `非叙事性音乐：N/A` |
| **`HappyWan`（Wan × HappyHorse）** | **四段式长剧结构**：`画风主干 + 选择性参考清单（保留 @图1 脸与衣，不参考背景）+ 全局设定锁 + [00:00–00:08] 分镜/同期声「对白」+ 行内尾部约束` | **2–45s**（`480P/720P/1080P`、**25000 字**、`21:9` 宽屏）；15–45s 必加时间戳或一镜到底锁防漂移 | **首尾帧与参考图列表严格互斥（禁混用）**；支持多模式 `generate/interpolate/reference/extend/edit` | **无独立负向词框**，行内尾注约束且禁与 `@图N` 矛盾（防色彩闪烁）；`21:9` 近景留足 `headroom` |
| **OpenAI Sora 2（已停服）** | 历史：`Subject → Action → Environment → Camera → Lighting/Audio` | **2026-04 停 App、2026-09 停 API** | 仅留历史 Prompt 语法参考，**新片勿选型** | 统一迁移至 Veo 3.1 / Seedance 2.5 / Kling / Runway |

**通用单镜骨架**：`起点定格（朝向/重心/双手与支撑面）→ 因果动作（触发+单手/身体接触）→ 落点与同步（明确支撑点，不抢手才写环境变化）→ 机位运动（单轨迹）→ 声音时间线（对白归属 + 物理拟音 + 环境底声）`。

---

## 二、AI 视频提示词物理防穿帮 7 条红线

1. **固定结构遮挡与透视几何红线（防断手）**：机位在容器内部且盖子未开时，绝不要求看到外部双手抓盖掀开（否则必生无臂断手）；拍双手掀盖把机位放外斜上方交代双肩双臂，内部视角写成“盖已掀起半边露出暖光与外部笑脸”。
2. **道具物理五元组与支撑面硬锁（防悬空）**：特写/近景/持握核心道具必须锁死 **材质形制、相对尺寸、明确物理支撑面（桌/盘/掌心）、唯一归属手、接触阴影与状态变化**；无支撑设定绝不写单独特写。
3. **景深平面与人物数量双锁（防双景深断臂/分身）**：**严禁把同一人硬拆入前景微距手与后景虚化笑脸**——要么拆成两镜正反切，要么道具稳放桌盘内、后景人物垂手微笑看盘；显式声明人数（“画面仅单人，周围无路人与多余手”）防角落多手。
4. **`Action PREVIS` 肢体唯一分配（防第三只手）**：每人只有左手+右手，全身强占双臂运动（潜游、跑跳、摊手、抬笼）**绝不叠加额外手持道具**——要么双手捧物贴胸随流滑行不划水，要么空手畅游；双人/双动作并发必指明左右手及另一手静止状态。
5. **降级链 `L1→L4`、单责参考图与 `REF-TAIL`**：连崩镜绝不盲抽，按 **L1 锁简动作 → L2 拆成两镜 → L3 换桌面/过肩稳构图 → L4 改用已验真 2K 静帧浮点亚像素缓推或云端 3D** 降级；遵守 `One Job Per Reference` 与 `(path, role)` 去重；大转场切场（`REF-TAIL` C 类）**禁带上一镜尾帧**防残影污染。
6. **禁实体比喻词、防小字污染与就地正向内联**：视频模型会把任何比喻或反面实体词画出来（禁用“像美人鱼”“鬼魅般”“禁咬苹果脆响”），只写纯粹服装/肢体物理与柔和闷响质地；围裙/包装小字在 2K 生图阶段走高字准渠道配 `1:1` 裁切核字（见 [第 1 阶段：按片型选生镜轨、母版锁相与预算门禁](../guides/production.md#第-1-阶段按片型选生镜轨母版锁相与预算门禁)），视频少近停；用正句内联状态（“稳坐盘中带柔影 / 唇周洁净”）代替末尾堆“不要”。
7. **分片型选尾帧接力 vs 动势优先、以及防 3D 变真人**：**连续叙事剧集（`continuity_first`）**同场戏能单段包住不拆生，跨段必走**真实尾帧接力（`i2v` / `gflow bridge` / `extend`）**锁天色轴线；**化妆品/商业产品片（`motion_first`）**则禁用逐镜硬锁首帧，改用 **`T2V` + 资产 `R2V`** 释放物理流体与运镜（仅密字/Hero 定版用 `I2V`/3D，见 [AIGC 全片型工作流](aigc-production-workflows.md)）。**3D 动画全片禁用 `hyper-realistic`/`photorealistic`/`live-action`**，统一 `stylized 3D animated feature film look + appetizing stylized 3D food shading` 防真人化。

### 高危场景提示词改写速查表

| 高危场景 | 错误写法（必穿帮） | 正确写法 |
|---|---|---|
| **容器内部掀盖** | “笼内仰拍，透过未掀实的盖看见外手猛掀” | “笼内仰拍，盖已先掀开缝隙露出暖光蒸汽，看见外人俯身微笑” |
| **前景特写+本人笑脸** | “极大微距她双手掰包，后景看见她笑脸” | **拆两镜**，或包稳放白瓷盘中央（不浮空），后景她双手垂桌边微笑 |
| **潜泳 / 奔跑+拿物** | “手持半只包欢快潜游或摆臂大步奔跑” | “双手捧包贴胸，双肩收拢随水流摆腿滑行”或“空手双臂舒展畅游” |
| **实体比喻 / 否定名词** | “像美人鱼般滑行”“禁发出咬苹果咔嚓声” | 删全部实体词，写“穿原长裤滑行”“咬松软蒸包的绵软闷响” |
| **双人递接抢夺** | “A 拿包碰 B 又摸第三只，B 伸手挡” | **1 镜 1 交互**：写清 A 右手推至盘沿稳停、左手垂落，B 左手护盘 |
| **双扇玻璃门迎客/进店** | “单/双手推开透明玻璃门”（易生四层幽灵玻璃穿门梁+断把手悬空） | **去铰链旋转**：双扇白框门预先完全敞开固定于两侧，人物在敞开门洞内自然交手微笑迎客，镜头平稳前推（近景理货改透明无字罐防袋面乱码） |
| **3D 变真人 / 跨段漂移** | 写 `photorealistic`、各自独立 `r2v` 盲拼 | 删写实触发词统一 `stylized 3D`；能单段不拆生，分段必走首尾帧接力 |
| **婚纱头纱 / 飘带穿帮** | 笼统写“头纱随风飘扬” | 锁死附着点（“仅附着于后脑发髻，顺风向左后方垂落，双人头顶天空 100% 干净无纱影”），锚点图必做 `1:1` 放大查零穿帮再跑视频 |
| **`21:9` 手持道具近景裁脸** | “近景特写手持仙女棒/捧花” | 改写为“中景构图，预留充足头顶 headroom，完整保留双人头部与双眼”，避开超宽画幅上沿裁掉额头 |

---

## 三、让商业短片真正“吸引人”的 6 大法则

结合 [短剧全流程](short-drama.md) 与 [产品宣传片实战](product-promo.md)：

1. **黄金 3–6 秒“静音可读钩子”**：前 3 秒靠强视觉反差留人（爆燃/浓蒸汽/冲突），关掉声音也看得懂主角与渴望，淘汰站桩念词开场。
2. **四项排他性审美锁（`Aesthetic Decision Lock`）**：明确主光方向与三层纵深、可信广告级提鲜边界（避免原暗图发黑压食欲）、机位多样性（禁 `70%+` 平视正反打，穿插拉焦/俯仰/微表情）、快慢呼吸波形（敢留 `3–4.5s` 无台词食欲咀嚼/奇观巡游）。6 条核对判据：单帧唯一焦点、三层明暗景深、诱人色彩、动作预备/发力/余韵、三层声音厚度、密集对白后配呼吸段。
3. **镜头必要性双检、`Face Economy` 与余韵**：每镜开写前过 **删除损失测试** 与 **`Default-Replacement Loss`**（换成平视念词是否吸引力暴跌）；加生活化小动作，并在动作/咬下后多留 **`0.3–0.8s` `Post-action Residue`**，精华停留给清晰近景/特写。
4. **商业事实三分法**：① 眼见为实卖点（饱满馅料/断面）直接给 3–4.5s 特写少说话；② 情绪比喻靠视觉奇观“演实”；③ 硬参数收进反转包袱/尾版。宁可 56–62s 演透也不挤成喘不过气的 50s。
5. **真实感商业全声场铁律**：
   - **禁代码手搓正弦/白噪伪造写实拟音或配乐**；写实拟音用 **CC0 库**（`sfx-search`/`stock`）或 **[MMAudio](https://github.com/hkchengrex/MMAudio)**（MIT）；配乐用真库或 **[ACE-Step](https://github.com/ace-step/ACE-Step)**（Apache-2.0）及 [`separate`](capabilities.md#separation) 清脏轨；合成器 [`sfx`](capabilities.md#sfx-design) 仅作设计类冲击音效。
   - **混音四准绳**：铺低电平环境底噪+分情绪立体声（宽度 `~0.15–0.22`）+ 刻意喜剧 **`Designed Silence`**（`0.3–0.6s`）；**约 `73%` 对白跨过切点**（声音提前 `3–6` 帧先入或延后）；对白/SFX/音乐设平滑淡入出与 [`audio-master`](capabilities.md#audio-master) 房间感+闪避；**`±1 LU` 响度容差**（达标于 `-14 ~ -10 LUFS`、`<= -1.0 dBTP` 即停手，不陷入死循环微调）。
6. **视觉包装与天然暗区落版**：`>= 720p/1080p @ 30fps`；`0.1s` 定制封面帧；单行圆润带软影短字幕避开底部 `22%–26%` 与右侧 `14%–16%` 交互区；片尾预留暗部纹理落暖金大字与朱印，淘汰全屏黑罩压白字。

---

## 四、防漏检双级审片门与后期兜底救片手册

`1fps/2fps` 拼图必漏 `0.2–0.8s` 穿帮与听觉错配，必须跑双级质检：

1. **第一级：全片技术初筛**：
   - **夹帧 6 源**：AI 内部切点残留混合帧（裁剪避让内切点 **前后 `>= 1` 帧**）、片头 `4–6` 帧/片尾十余帧冻帧、半黑坏帧、`24→30fps` 升帧放大复制脏帧；直跑 [`openedit media-qc --ai-residue`](capabilities.md#project-audit) 或 `openedit audit --export <成片>` 自动定位。
   - **听觉扫雷**：[`audio-master --measure-only`](capabilities.md#audio-master) / `audit` 报积分响度、真峰值、`stereo_width`、`quiet_ratio_pct` 与 `hf_transient_spikes`（`>3.5kHz` 尖峰），并 **1x 原速通听抓错配脆响**。
2. **第二级：高危动作 `0.2–0.3s` 密帧 1:1 物理与风格四问**：
   对触碰/掀盖/水下/交互镜头跑 `openedit audit --export <成片> --inspect-frames --dense-step 0.25` 导出 `inspect_frames/` 1:1 原图回答：**① 数手与臂回肩连接；② 物体桌面/盘/手支撑、刚体铰链/把手连接与顶梁无穿模；③ 透视遮挡与唇周/小字洁净；④ 跨镜画风未突变真人实拍**。判定序 **`Story → Director's Cut → Technical`**，未覆盖核心中段动作必标 **`PROVISIONAL`**。
3. **REV-15 四级处置优先序（`能挑就不修 → 能修就不补 → 补不了才重生成`）**：
   - **`trim`（`minor` 最优先）**：掐头去尾（实测 83%+ 片头/86%+ 片尾需微裁）、抽掉 `<0.5s` 中段坏帧配反应镜或音效遮盖并看 `cut_strips`；
   - **`post_fix`（`minor/major`）**：`102%–108%` 去黑边、`120%–200%` 放大裁出边角坏手、查文字/左右手前提下水平翻转、`Demucs` 删脏 `Other` 重铺声场；
   - **`keep`（`note`）**：极短微瑕保留写备注，不重抽毁好表演；
   - **`regenerate`（`blocker`）**：整镜持续核心崩坏触发**单变量 Retake**（不动角色/场景参考图），连崩 2 次强制按 `L1→L4` 降级，3 次回退分镜。盲评隐藏版本号防偏见。

---

## 五、开源生态对照表与工作流衔接

| 开源项目 | 协议 | 核心能力 | 与 OpenEdit 融合方式 |
|---|---|---|---|
| **[HKUDS/ViMax](https://github.com/HKUDS/ViMax)** | MIT | 多智能体分镜、`best_image_selector` | 借鉴母版候选图择优与参考图门控 |
| **[zenstory-ai/drama-skills](https://github.com/zenstory-ai/drama-skills)** | MIT | Seedance 编译器、`(path, role)` 去重、`±1 LU`、`REV-15` | 吸收进本手册规范与 `audit` 分流 |
| **[ace-step/ACE-Step](https://github.com/ace-step/ACE-Step)** | Apache-2.0 | 开源音乐扩散模型，完整立体声配乐 | 替代手写波形 BGM |
| **[hkchengrex/MMAudio](https://github.com/hkchengrex/MMAudio)** | MIT | 视频动作同步生成写实 Foley 拟音 | 补 CC0 音效库不足的定制动作声 |
| **[Vchitect/VBench](https://github.com/Vchitect/VBench)** | Apache-2.0 | `VBench-2.0` 18 维真实性与 `Human_Anomaly` 畸变评测 | 扩展手部/人体异常检测参考 |
| **[TIGER-AI-Lab/VideoScore2](https://github.com/TIGER-AI-Lab/VideoScore2)** | MIT | 可解释 CoT 视频质量与物理异常评分 | 高危密帧自动预筛参考 |
| **[shijue-aid/aid-studio](https://github.com/shijue-aid/aid-studio)** | MIT | 开源全栈 AI 短剧导演台与资产预览台 | 跨集角色/音色台账参考 |
| **[shiz81463/vertical-drama-director-skills](https://github.com/shiz81463/vertical-drama-director-skills)** | 未声明（仅思路） | `frame-residue` 6 源、`rescue-playbook`、`73%` 跨切、禁手搓声 | 夹帧扫描与 `triage` 已内置 `media-qc`/`audit` |

- **衔接入口**：分镜提示词与全片型创作见 [全片型剧本写作](screenwriting-craft.md)、[全类型片呈现指南](genre-playbooks.md)、[电影分镜与场面调度](storyboard-blocking-camera.md)、[提示词编译与生图母版](prompt-compilation-craft.md) 及 [短剧全流程](short-drama.md)；商业拉片见 [产品宣传片](product-promo.md) + [创作修订](creative-review.md) + 三章；声音母带见 `sfx-search`/`separate`/`audio-master`；审片救片见 [全链路制片](../guides/production.md) + `audit` + 四章；开源追溯见 [知识来源](creative-knowledge-sources.md)。

## 六、自研原生主稿先行 + LibTV Skill 互补融合与防干瘪

- **严禁输出只堆否定词的干瘪 Prompt**：每条生视频提示词在满足物理防穿帮外，必须具备 **6 维导演细节**（景别焦距与单轴运镜轨迹、前中后景纵深、主光方向/色温与材质反光、分秒动作因果起落、肢体物理支撑点、声音/台词/拟音时间线）；提交生成前必过 **`openedit prompt-craft lint --model <目标模型> --is-video --strict-camera --strict-richness`**（纯否定句凑字数会被引擎扣掉后直接拦截）。
- **自研原生主稿为主干 + 已接 LibTV 默认必走一遍 0 积分 Skill 融合（不用白不用，不光靠 LibTV）**：先由 Agent 自己按目标模型专属语法（`Seedance 2.6/2.5`、`HappyWan`、`Kling 4.5/4.0/O3/Motion`、`Flow Omni 1.2`、`Veo 3.1`）与 6 维导演细节写出原生主稿；只要本机已接入 `LibTV` MCP（除纯实拍粗剪或微调 1–2 处外），**默认必走一遍对应 0 积分垂类 Skill（`autoGenerate: false`）抽微控细节并择优嫁接进自研主稿**，并按 [三步清洗规范](prompt-compilation-craft.md#自研模型原生主稿-libtv-skill-0-积分互补融合与本地三步清洗) 去私货、去跨模型冲突语法、清粉红大象/熟虾粉感/人类手脚词，通过 `--model <目标模型> --strict-richness`（`0` 告警）后再送平台执行；仅未接 LibTV 时独立自研定稿。

## LibTV Skill 0 积分策划/抽词取回与清洗要点

- `search_skill_templates` 须传**单个无空格中文关键词**（空格多词易返回空），优先选高迭代版本（`v1.0.5+` / `v1.0.10+`）。
- `get_agent_status` 返回的 `recentMessages[].preview` 会在约 `2000` 字符（含英文、空格与符号）处截断；需同一会话传精确 `runId` + `agentSession` 续写：`run_agent(autoGenerate=false, ...)` 分段输出（例如按每 `<=3` 镜一轮），每段总字符严格控在 `<=1100–1250`（纯中文可放宽至 `1400`）、在段落或表格边界暂停并标 `【待续】`/`【完】`，若又触及上限则从断句处接着要。
- 抽回资产/分镜/运镜 Skill 提示词后，严禁直接照搬原样生图或生视频：须与自研原生主稿融合并按 [提示词编译规范](prompt-compilation-craft.md#自研模型原生主稿-libtv-skill-0-积分互补融合与本地三步清洗) 做**本地三步清洗**（去私有 IP 残留/跨模型语法冲突与时空拆分 → 剥 `NEG:`/改正面锚点并消熟虾粉感/人手词/漏方向 → 单主体 `ref_*.jpg` 拆分）并过 `openedit prompt-craft lint --model <目标模型> --strict-camera --strict-richness`。
- `runId` 与 `upload_id` 一律从工具输出原样复制，严禁手打漏字符触发 `AGENT_RUN_NOT_FOUND`。
- 若遇到 MCP SSE 断连，等待约 `90s`（调用 `schedule`）确认 `doctor` 恢复后用原 `path` 与 `upload_id` 重试 `upload_complete`，不要重新申请 ticket 重传。
- `pendingActions` 出现任何需扣费项一律 `resolve_agent_action` 选 `reject`/`cancel`，`confirmSpend` 永远为 `false`。
