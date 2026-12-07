# 产品宣传片与 3C 硬件商业广告实战（节奏 → 3D/AI 协同 → 声场排版 → 交付）

> **一键工程预设与审片门禁**：起稿调用 **`openedit style-profile scaffold --profile product_promo`**（`1920×1080 @ 30fps`，`streaming_aac`），交付前跑 **`openedit audit --profile product_promo`** 自动检验爆点快切与长呼吸镜的节奏波浪反差（禁止 `[10,10,10,10]` 等长平铺）、高调白底亮度告警豁免与字幕句末句号清理。逐片案例与教程基线详见 [商业片标杆与案例库](cases/commercial-cases.md)。

结合 [企业宣传片实战](corporate-promo.md)：产品广告重“物理质感、感知反差与功能爽点”，而不是流水账汇报：

## 一、核心节奏、声场与 3C 镜头法则

1. **先声后画 + 微节奏波浪**：先定 `A1` 音乐重拍；按“慢→加速→高潮前 **`5–8 帧`全静黑场句号气口**→重锤全貌句号镜”组织极值反差（如 `0.45s` 快切接 `7s+` 定格呼吸，配合 `reference --detector pyscenedetect` 复核 `pacing_quarters_cpm`）；转场靠图形/动势/前景遮挡与声音搭桥。
2. **五层立体声场（禁用廉价 `whoosh`/`glitch`）**：① 开场 `1–2s` 真实环境底噪 → ② `sfx-search`/`stock` 物理拟音（触瓷/按键/气泡/电机）→ ③ `Riser` 气口接低通重低音 `Hit` → ④ `separate` 抽空鼓/贝斯制造 `8–12 dB` 卖点静默 → ⑤ **`audio-master --preset streaming_aac`**（`-14 LUFS / -1.8 dBTP`）按需同步交无 BGM 版与干声 `.wav`。
3. **钟形动效与 80% 单色基底**：优先 `cubic-bezier(0.16, 1, 0.3, 1)` 与极简纯白留白/高反差光影；白大理石/亮底卡片切深色轮廓字并避让产品主视觉与底部 `y >= 910px` 字幕区。

## 二、3D/AI 一致性、旁白红线与工作台工具流

- **AI × 3D 保真**：`openedit matting`（`BiRefNet`）+ **`colab-3d`**（`Hunyuan3D-2mini` + Blender `Is Camera Ray` + 共用棚拍 HDRI/`AgX`，爆炸前保留 `IntactShell`）；AI 原片查到片尾，禁用同机位硬切加机械抽搐缩放；1080p 统一预裁进 `velocity_cut` / `shader-fx`（严禁对桥接片段叠加二次 `camera_motion`/`grading`）；HyperFrames `overlays[]` 叠 `100px` 网格校对后跑 `npx hyperframes check`。
- **高奢旁白禁令**：**严禁本机机械 TTS（Edge TTS/Piper）做商业旁白**，必须用真人录音或 `LibTV synthesize_speech` 等高表现力配音锁声线、`1.0x` 自然断句并逐句核对字速一致性（`atempo <= 1.15`）。
- **关联深入**：[发布片编排与 Magic UI 映射](launch-choreography.md)、[商业展示规范](styles/commercial.md)、[运镜转场与节奏](camera-transitions-rhythm.md)、[全链路制片指南](../guides/production.md)、[Colab 3D](colab-3d.md) 与 [Colab 超分](colab-sr.md)。
