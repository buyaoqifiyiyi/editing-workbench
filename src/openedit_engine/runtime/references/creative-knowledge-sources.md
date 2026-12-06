# 知识来源与证据层级

本页定位方法来源和限制，不把来源看成当前软件的能力证明。教程媒体、用户原片、工程、字幕、私密反馈、凭据、模型和缓存不打入本知识文件。

| 来源 | 可参考的内容 | 已知证据边界 |
|---|---|---|
| [通用剪辑](general-editing.md)、[漫剪](styles/anime-mix.md)、[规划](../guides/planning.md) | 剧情与非剧情的判断、镜头关系、声画、创作分流 | 既有创作知识；规则存在不证明 Agent 在实际任务中遵循或作品合格 |
| [教程方法索引](tutorial-library.md)、[组合方法](technique-combinations.md) | 常见视觉问题、方法与跨课程对照索引 | 原始观片媒体留在工作区外档案（不打入引擎包）；可复用方法均已按 OpenEdit 纯开源规范整理在手册及各专题卡内 |
| [已学课程实战总手册](course-techniques-openedit.md) | 15 类全课程（46 条）、秋叶（41 条）、七七第 214 集、Need-it-L 动漫排版与 81 套桌面模板方法映射 | 归档笔记基于带时间码字幕、全时长抽帧联系表及工程参数提取；已显式区分纯开源已支持能力与仍存边界（曲线变速/光流补帧/多段 EQ） |
| [运镜转场与节奏卡点实战](camera-transitions-rhythm.md) | B 站 15 条高播放量剪辑工艺教程（MotionForce、影视飓风、鹤唳云端、南门录像厅、壹帧冬冬、董肯特、遥十六、剪极社等）的运镜畸变、快慢衔接与音乐呼吸感法则 | 基于已登录 B 站会话读取的 `中文(AI)` 字幕、章节画面、工程界面截图、简介及UP置顶/课代表笔记（所访页面未提供 AI 视频总结）；具体参数落地仍以工程导帧与正常速度试听核验为准 |
| [AE 动效工艺实战指南](ae-motion-craft.md) | B 站 12 条高分 AE 工艺教程（`BV1454y1L7vS`、`BV17r4y1F7JA`、`BV1DB4y1T7kc`、`BV1mo4y1E75x`、`BV1TD4y1b7CC`、`BV1XJ411y7Nm`、`BV1Ty4y1K7RK`、`BV1ETPwzcEDo`、`BV1kf4y147Hp`、`BV13a411A7Xh`、`BV1YyR5YrEPB`、`BV1Xt421K7e3`）的速度曲线手感、表达式、3D 绑骨相机、轨道遮罩与光感合成反土味法则 | 基于已登录 B 站会话提取的 `zh-CN`/`ai-zh` 字幕、章节、UP 置顶/高赞笔记及关键帧截图，并在本机 EffectCraft 0.26.0 + FilmCraft 0.21.0 完成 5 秒 1080p@30fps 实机全解码、16 格联系表视觉复核与 `expr.errors == 0` 验真；成片连续视听仍以实际工程导出审看为准 |
| [企业宣传片全流程实战](corporate-promo.md) | B 站 12 条企业宣传片教程字幕/笔记 + 4 部真实标杆成片（`BV195411t7sC` 索尼、`BV1zc411M7cb` 天合光能 210、`BV1GAgpeiE5x` 罗曼、`BV1hV41147tv` 龙纪数字车间）的看片与量化拉片实测 | 12 条教程为已登录会话提取的 `ai-zh` 字幕/章节/评论；4 部标杆成片已完成完整下载、20 格时码联系表+1fps 采样视频观看及 `PySceneDetect`/FFmpeg `ebur128` 量化实测，具体参数落地仍以实际工程导出和连续视听核验为准 |
| [产品宣传片与 3C 硬件商业广告实战](product-promo.md) | B 站 9 条产品/声音/匹配教程（`BV1eJ411m7wL`、`BV1XHBXBaENH`、`BV19VR9ByE6m`、`BV1wm421n7Ba`、`BV1sS4y1E78F`、`BV17HTw6HEwR`、`BV1vf421f7ra`、`BV1Qr4y1S7r1`、`BV1M54y1h7pg`）+ 6 部标杆产品广告（`BV1eeHyzWEG2`、`BV1dM4y1r7Pf`、`BV1xRExzjEcr`、`BV1ha41177qB`、`BV1QBqgY7EzW`、`BV1Sz4y137Hz`）+ `SONIQ X1 v3.3` 实战基准 | 9 条教程同时基于 `ai-zh`/CC 字幕或本地 GPU `faster-whisper-base` 转写及 24 格联系表/时间轴单帧图视觉审看；6 部标杆片完成完整下载、`openedit reference` 切镜曲线+Oklab 色板+`ebur128`/RMS 实测及多密度联系表/帧带看片；`SONIQ X1 v3.3`（30.40s）完成本地全解码、`audit` 与 `reference` 实测，主观连续视听审美由使用者终审 |
| [短剧全流程实战](short-drama.md) | B 站 14 条短剧教程（策划/拍摄/剪辑/音效/调色/安全区/AI短剧：`BV17Uykz1E2h`、`BV14Ynv6cEwo`、`BV15i4y1f7nu`、`BV1wuJd6VEFe`、`BV1dCFUz7ESt`、`BV1Pv7DzVEjt`、`BV1MnCwBfEGu`、`BV1MxDLBEEHg`、`BV1684R6sEtZ`、`BV1Nt48enECA`、`BV196421f77n`、`BV1npK36UEHz`、`BV14WHN6mERA`、`BV16nKp6UEhW`）+ 6 部原生 `9:16` 标杆短剧成片（`BV1xrtuzWEKL`、`BV1oy411i7sF`、`BV19Z421N7eL`、`BV1MZpxezE1y`、`BV1QrcbehEzb`、`BV1mmZDBvEEe`） | 14 条教程基于本地 `faster-whisper` 带时码转写（无语音纯界面演示仅看画面）+ 24 格联系表与 1280px 高清工程单帧审看；6 部成片完成完整下载、`openedit reference --detector adaptive` 量化+`ebur128`/RMS/明暗实测及竖屏 6×4 联系表与 3 条 2fps 局部帧带视觉拆解；具体工程成片审美仍须正常倍速连续视听终审 |
| [AI 视频提示词防穿帮与成片吸引力实战手册](ai-video-prompting-and-appeal.md) | 2025–2026 六大主流视频模型官方提示词规范（Seedance 2.5/2.0、Veo 3/3.1、Sora 2、Runway Gen-4、Kling 2.5、Wan 2.2）+ GitHub 高星开源 AI 短剧/质检/声音项目（`HKUDS/ViMax` MIT、`zenstory-ai/drama-skills` MIT、`ace-step/ACE-Step` Apache-2.0、`hkchengrex/MMAudio` MIT、`Vchitect/VBench` Apache-2.0、`TIGER-AI-Lab/VideoScore2` MIT、`shijue-aid/aid-studio` MIT、`shiz81463/vertical-drama-director-skills` 思路参考）+ 实拍级商业成品 vs AI 样片量化及硬穿帮复盘 | 基于公开官方指南、GitHub 实查文档/源码与量化对比结论整理，仅提炼可验证方法与工艺规范；其中未声明 SPDX 许可证仓库严格只借鉴经验判据、不复制源码；工程包内不打入任何私有素材、截图、原片或第三方权重；具体模型输出仍须按手册双级审片门实际看片验真 |
| [全链路视频制片指南](../guides/production.md) & [Colab 云端 3D 指南](colab-3d.md) | `stock` + `gflow` + `colab-3d`（`Hunyuan3D-2mini` + Blender 4.2 + Poly Haven CC0 HDRI）+ 本机 `BiRefNet`/`RIFE`/`Demucs` + FC/EC/HyperFrames 五阶段实战链路 | 基于 `SONIQ X1 v3.3` 云端 `L4`/`T4` 真机踩坑验证整理（`hf-xet` 死锁、`transformers 4.48.3` 版本锁、1:1 外壳与统一 HDRI 渲染、100px 坐标网格校准）；云端配额与实际素材画质依使用者账号与输入基准而定 |
| [帧帧爱剪辑教程汇编](layered-reveal.md) | 分层、主体连续、接触与画面接管的操作结构 | 既有记录为10条教程每4秒采样及可见字幕，未连续试听或逐项原生复现；样例不是作者完整创作体系 |
| [节拍教学整理](beat-marking.md) | 按拍错开、候选点手动复核、动作落点 | 既有记录为采样图与字幕，未试听；具体示例时长和倍速不是通用参数 |
| [转场Time：创意转场](https://www.douyin.com/video/7672342201958993202) 与 [自然光线转场](https://www.douyin.com/video/7678662277125377320) | 视觉锚点、形状/遮挡及明暗接替的观察线索 | 历史本机资料中部分短段按4fps采样，不等于完整实时观片、试听或教程作者原创权属证明；每次实际获取范围另记 |
| [Adobe 匹配剪切](https://www.adobe.com/creativecloud/video/discover/match-cut.html)、[J/L剪切](https://helpx.adobe.com/premiere/desktop/edit-projects/trim-clips/perform-j-cuts-and-l-cuts.html) | 图形/动作/声音连接与声音画面边界 | 官方案例仅作方法解释；实际工程落地按 FilmCraft / EffectCraft 能力与预览验证 |
| [开源手法映射与动效配方库](recipes.md)、[OpenEdit 架构说明](openedit.md) | EffectCraft 13 套声明式与 Hero 配方及纯开源参数映射 | 由单元测试及无头 ProRes 4444 / 1080p 导出验证技术链路；真实审美与连续视听另行验收 |
| [创作修订](creative-review.md) 与项目外用户反馈 | 由具体反馈定位内容、节奏、声音或表现问题；保留实际对照 | 项目中的用户评价仅适用于对应版本和条件；未经用户认可不得作为正面案例 |
| [PySceneDetect](https://github.com/Breakthrough/PySceneDetect)（BSD-3-Clause）、[video-agent](https://github.com/agamm/video-agent)（MIT） | 参考切点候选与带理由的短段练习、回看 | 前者是实装可选依赖并复用OpenCV；后者仅借鉴流程，无源码复制。切点候选和对照文件不证明实际听看或审美合格 |
| [CapCut Mate 蒙版接口](https://github.com/Hommy-master/capcut-mate/blob/a20b54af0a2eab946a7a773b003f642a3534003b/docs/add_mask_keyframes.zh.md)（Apache-2.0及NOTICE） | 历史参数与坐标语义参考 | 仅作第三方结构对照，本引擎统一采用纯开源 FilmCraft / EffectCraft 参数与画布像素坐标系 |

外部资料如果不可访问，记录当前实际取得范围。对外部项目的源码、素材或许可证需要复用时再核对具体版本和再分发要求；链接到方法不等于把外部媒体或资源打进引擎。
