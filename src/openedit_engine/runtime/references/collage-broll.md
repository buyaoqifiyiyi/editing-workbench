# 半调纸拼贴 B-roll 与三闸门审批工作流（MIT）

吸收并融合开源项目 [`pyang5166/gbro-collage-broll`](https://github.com/pyang5166/gbro-collage-broll)（MIT 协议）的核心方法，为口播、商业解说与抽象概念段落提供两条互补的开源执行路径。

## 双路径选型

| 路径 | 适用场景 | 执行工具 | 成本与可控性 |
|---|---|---|---|
| **Track A：纯离线矢量/HTML 拼贴卡** | 已有本地图片/活视频素材、需要可改字/透明叠层/精确时间轴控制 | HyperFrames 内置配方 `editorial_collage_card` | **\$0 算力**，纯离线 12fps 定格组装动效，直出 `ProRes 4444 RGBA` |
| **Track B：生成式 5 秒半调报纸拼贴 B-roll** | 抽象概念、隐喻画面（无实拍或截屏证据可抓），需商业杂志风定格组装垫片 | **三闸门流程 + `openedit gflow`** | 消耗用户授权的 Flow 积分；交付 24fps 无声 MP4 垫片 |

> **何时不要用 Track B 生成式拼贴**：需要逐层可控文字/图表动画 → 改用 HyperFrames 配方或 `hyperframes-catalog`；需要真实产品操作界面或真人口播 → 改用真实截图/录屏或实拍。

---

## Track B：三闸门审批协议（先定隐喻，再出静帧，最后出视频）

严禁跳过前两道闸门直接生视频，以防抽象词直接生片出现废稿或语义偏题：

### Gate 1：隐喻确认（\$0 算力，必须停下确认）
针对每句 4–6 秒的抽象口播文稿，先输出结构化隐喻方案并等待用户确认：
1. **核心意思 & 情绪基调**；
2. **一句话视觉命题**（单句只表达一个清晰隐喻，避免多喻堆砌）；
3. **3–6 个具象拼贴物件**（剪报、胶带、印章、仪表、机械零件等）；
4. **强烈平坦纯色底色 + 局部点缀色**（按语义变化，不强制单一背景色；常用杂志黄 `#FACC15`、复古青、朱红或深钴蓝）；
5. **预期组装顺序**（`assemble-from-empty`：先纸底落位 → 主体剪报逐件贴入 → 局部彩色卡/印章定格收尾）。

### Gate 2：半调拼贴静帧确认（`gflow image --model nano2`）
Gate 1 获批后，再编写图像提示词调用 `openedit gflow image`（默认 `nano2`，先查 `gflow credits`）：
- **视觉规格要求**：
  - 强烈、平坦、均匀的高饱和色场背景 + 细微纸张颗粒；
  - 主体采用黑白半调印刷网点照片剪贴（halftone photographic cut-outs），关键卡/按钮/印章使用高对比彩色纸片；
  - 所有纸片带清晰裁切边缘、奶油白（`#FFFDF5`）手剪包边（keyline）与柔和低透明度投影；
  - **严禁生成字幕、口播全文、App 界面框、Logo 或水印**。
- 将生成的静帧拼成编号联系表供用户核准；未通过的编号只重修该编号，通过后再进入 Gate 3。

### Gate 3：首尾帧组装动画出片（`gflow video --normalize`）
- 准备两张关键帧：
  - **首帧**：与 Gate 2 批准静帧同尺寸、同色温的**纯净平坦纸底空画面**（可用 PIL 生成与底色像素对齐的纸纹底图）；
  - **尾帧**：Gate 2 已批准的完整拼贴静帧。
- 调用 `openedit gflow video --initial-frame <空底图> --end-frame <拼贴终帧> --normalize`（先过 `gflow credits` 预算确认），提示词强调 **stop-motion paper cut-out assembly from empty background**（从空底逐件拼装落位），禁止漂移、慢摇或相机晃动。
- 输出经 `--normalize` 转成恒定帧率 CFR 的无声 MP4 B-roll 垫片，直接入主轨或结合 `J/L-cut` 衔接口播。
