# 漫剪、MV 与口播单项实战案例摘要

本目录归档单部参考作品或单项成片的实操复盘摘要，保持主方法指南 [漫剪与节奏混剪](../styles/anime-mix.md) 与 [讲解与解说](../styles/explainer.md) 精简高密度。

---

## 一、慢速抒情 MV（以《Departures》类角色羁绊向为例）实操拆解

- **曲风与选材边界**：抒情向与角色羁绊向 MV 即使原作为热血战斗番，也应清零拔剑、爆炸、火焰等硬冲突素材与 Drop 轰炸音效，给高潮泪点留足 `5–7s` 长镜头停留，不硬凑“后 1/4 切镜变密”。
- **80% 柔叠化 + 20% 因果原生转场落点**：仅在 `8–12` 个大乐段切换或核心歌词落点选用 `shader-fx transition`（`luma_highlight` / `luma_shadow` / `wind` / `ripple` / `crystal_prism_dissolve` / `burn` / `organic_diagonal_wipe`）或 FilmCraft 原生 `140–170px` 大羽化 `polygon`/`ellipse` 蒙版（底轨延长 `1.05s` 托底，主轨 `source_in` 顺推防 0 源重叠），全片禁用带边框卡片的 UI 包装盒。
- **跨接调色与实操细节**：烘焙好的过渡段 `[t_cut - D/2, t_cut + D/2]` 同步配前后镜头的均值 Lumetri 参数防色温跳变；近景拥抱/脸偏下时把 `captions[]` 临时移到上方净空天际（`y: 0.715..0.81`）；Windows 中文路径写 JPEG 联系表改用 `cv2.imencode(".jpg", img)[1].tofile(path)` 绕过 `cv2.imwrite` 静默空文件坑。

---

## 二、竖屏杂志风与横屏发布会口播实测参数基线

- **竖屏 `1080×1920 @ 30fps` 杂志风口播**：面部净空 `y=350..1080`；胸下浮卡 `y=1080..1460`；高亮字幕 `y=1710`（`#0E1117E6` + `#FACC15`）；全屏 UI 使用 `0.40–0.46s` 双向 `clip-path: inset(... round 40~44px)` 卷帘转场，并把主轨景别切换提前 `0.5–0.6s` 藏在不透明全屏 UI 背后；12-bit `yuva444p12le` 水印现已由 `inspect` 自动标出 `alpha_overlay_warning`（FFmpeg 裁切须先 `format=rgba` 防亮度跌成 1/4）。
- **横屏 `1920×1080 @ 30fps` 发布会双语口播**：4K 二次剪辑先抽帧实测原硬字幕精确像素高度（如双行黑条 `140.5px`），在顶层 `ProRes 4444` 以略高实黑遮幅（如 `152px`）100% 严密覆盖；切点成对组合原生转场 + 跨切点 `camera_motion` + 轻音效达到 `connection_qc.hard_cuts == 0`；亮底 UI 浮卡底不透明度 `>= 0.90`；先 `separate` 剥离现场残响再以干声 `sidechaincompress` 压低 BGM `-10..-12 dB`。

---

## 三、华语犯罪悬疑院线长预告（《烈日灼心》90s 原生 4K 纯剪辑实战基线）

- **结构与选材铁律**：4 幕 120 BPM 强节拍推进（`1088×454` 无字原片直裁 `2.40:1`，74 镜独立 4K 场景零重复）；前 5s 设冷开场字中画钩子；第 78s 用 `1.25–1.52s` 真真空黑场静音承接压轴金句与低音号角砸落。
- **院线排版、3D 视差与穿透字定量基线**：
  - 删光 `// 01`、假英文、`pill` 描边盒与高潮压暗遮罩，改用 `NotoSerifSC-VF 900`、`STXINGKA`、`STFANGSO` 与 `#EAE6DC` 黑边字幕；冷青暗部×烈日金红高反差实测有效画面 `Mean Luma 66.4/255`（摆脱 `<35` 偏暗闷片）。
  - 双主演 4K 抠像（BiRefNet）须做 `1–2px` Alpha 内缩 + `15px` 向内暗边去溢（清零发际白边）并保膨胀修补环境底景，大字仅做 `15%–25%` 边缘轻度咬合防遮死；`text_video_knockout` 填视频须走曲线拉反差（`mean 120–145`、`>=250 < 1%`）。
- **对白与拟音**：23 条拟音先过 `htdemucs` 剥离串入人声，14 句对白按静音气口复切（头尾 `<0.012 RMS` 防卡断音节），已固化为 `analyze_dialogue_boundary_qc` 与 `cinema_trailer` 自动门禁。
- **引擎同步升级**：`effectcraft_backend` 补传 `applyFill` 修复 `text_video_knockout` 空心描边变实心白块 Bug；`overlay_recipes._cap_motiontile_for_canvas` 自动将 `>1080p` 画布的 `motiontile` 平铺缓冲封顶在 `14.95M` 像素内防 4K OOM；此前另已修 `_mirror_uv` 倒置、`RGBA` 升格、`colab_sr` 代理防挂起与 `duplicate_source_files` 统计。

---

## 四、工作室原创视觉炫技宣传片（华升工作室 VV / VANGUARD 52.3s 66 镜零重复 × 58 转场复盘）

- **全片资产零重复预算基线**：`52.3s @ 1080p 30fps`（`126.1 BPM`，Drop 位于 `7.00s`），共 **66 镜全球零重复**（`22` 暗调物理光追 3D + `11` 亮调/材质光追 3D + `32` 风格各异 HyperFrames 代码动效 + `1` 严格单次 `8,500` 晶体 3D 聚标，`0` 作品封面，前 `46.10s` 禁剧透聚标），`48.96–52.30s` 沿 `60°` 双 `V` 光幕锁回原版Logo。
- **转场连贯升级与混合渲染管线**：针对 `v6` 有 50+ 裸硬切问题，`v7` 升级为 **58 组跨切转场 + 12 处节奏特效**：`29` 组 `trans_geo` FFmpeg 桥接（含 `format=gbrp` 双 `V` 60° 激光折线/菱形虹膜/RGB 色散切片）+ `29` 组 EffectCraft 光学旋转/超景深穿刺/光流甩镜/`±30°` 斜切/错位 3-4 条分屏，全片转场中帧零黑边、零偏色。
- **关键踩坑与算数分工**：（1）严守参考片「反抄袭隔离单」，`v4` 照搬波普/黑胶/弹簧网被推翻重做，全部视觉须从双 `V` `60°` 几何与朱漆/金箔/宣纸色盘原生生长；（2）含 `MotionTile + RadialBlur + Optics + Chromatic + MotionBlur` 的 EffectCraft 叠层实测单条约 `70s`，应先测单条样片再估全量耗时，并用双轨分工提速；（3）`1s` 短 3D 底片优先本机 RTX 3060 OptiX 实染，避开云端冷启动等待。
- **已沉淀工作台硬能力**：`velocity_cut` 新增 `settle_to_100` 零跳变参数；`audit` 识别 `match_cut_mask_wipe`/`progressive_split_reveal` 并放宽桥接挂靠阈值（`0.06s`）；新增 `motion_showreel` 风格配置强制零重复素材、硬切 `<= 35%` 与后半段 ASL 防塌陷。
