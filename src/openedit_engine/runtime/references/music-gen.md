# ACE-Step 1.5 商用免版权配乐生成（`music-gen`，MIT）

面向商业广告、宣传片与口播底乐的原声配乐生成（`ACE-Music/ACE-Step-1.5` 代码与权重均为 MIT 商业友好训练），生成 `48kHz` 立体声 PCM16 `music.wav` 并自动附带 `.provenance.json` MIT 溯源卡，生成后可直接衔接 `music-structure` 抓下行拍/Drop 与 `separate` 拆鼓点做降噪反差。

## 常用指令

```powershell
# 1. 查看本地 venv 与 Colab 就绪状态，以及 12 套内置曲风预设
openedit music-gen status
openedit music-gen presets

# 2. 按曲风预设或自定义提示词生成配乐（支持本地 CUDA/MPS 或 --backend colab）
openedit music-gen score --plan D:/proj/edit-plan.json --genre guofeng_comedy --out D:/proj/score-plan.json
openedit music-gen generate --preset guofeng_comedy --duration 35 --master streaming_aac --out D:/proj/bgm_v1
openedit music-gen generate --prompt "warm cinematic cello, gentle felt piano, no drums" --duration 45 --backend colab --out D:/proj/bgm_colab --dry-run
```

- **12 套内置预设**：商业类（`tech_launch`、`luxury_cinematic`、`upbeat_promo`、`corporate_warm`、`emotional_piano`、`lo_fi_explainer`）+ 短剧/国风/情绪类（`guofeng_comedy`、`epic_ancient_battle`、`warm_nostalgia`、`short_drama_tension`、`emotional_reversal`、`quirky_stinger`）。`score` 会按 `emotion_curve` 自动映射分幕预设与谷底留白静默窗口。
- **新机一键本机部署（含国内镜像支持）**：执行 `openedit bootstrap --only acestep --hf-endpoint https://hf-mirror.com`（或安装脚本传 `-WithAceStep` / `--with-acestep`）即可自动配置隔离 venv（`torch 2.6` + `torchao==0.9.0` + `ace-step15-fork`）与 `%LOCALAPPDATA%\OpenEditTools\vendors\ACE-Step-1.5\checkpoints` 商用 MIT 权重；`--backend colab` 会消耗用户 Google Colab 算力并在 `finally` 自动停机，执行前须先确认授权。
