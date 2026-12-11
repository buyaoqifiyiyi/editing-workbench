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

## 三、华语犯罪悬疑院线长预告（《烈日灼心》90s 纯剪辑实战基线）

- **结构与选材铁律**：4 幕 120 BPM 强节拍推进（`1088×454` 无字原片直裁 `2.40:1`，72 处出场镜次零重复）；第 78s 用 `1.25s` 真真空黑场静音（`-160 dBFS`）承接压轴金句与低音号角砸落。
- **院线排版与抠像教训**：删光 `// 01`、假英文、`pill` 描边盒与彩色高亮字幕，改用竖排主创、雕塑重黑宋 `NotoSerifSC-VF 900`、行楷 `STXINGKA` 与 `#EAE6DC` 素白台词；人物抠像必须保留 OpenCV 膨胀修补的干净原环境底景+浅景深暗调，并让头肩实质遮挡中景巨字、配三速视差推进，禁止死黑底。
- **引擎同步升级**：修复 `shader_fx` 中 `diagonal_slice_shear`/`suction_shake` 的 `_mirror_uv` `[0,1]` 上下倒置 Bug；`hyperframes_backend` 自动将不透明 `RGB` 预览升格 `RGBA`；`colab_sr` 传入 `stdin=DEVNULL` 并镜像代理变量防挂起；`subject_interleave_stage` 新增 `headline_image` 与 `parallax_depth`；`audit_project` 新增 `duplicate_source_files` 统计及闪切/分屏误报过滤。
