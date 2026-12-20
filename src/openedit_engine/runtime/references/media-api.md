# OpenEdit 轻量直连 API 与多项目制片画布指南（media-api / canvas）

`openedit canvas` 与 `openedit media-api` 提供零外部大程序依赖的轻量内置方案：每个项目独立文件夹与 `canvas.json`，左侧栏直接打开 **`制片画布`** 查看结果、切版本、采用片段与管理 API 渠道，精剪照样回 **FilmCraft `.fcproj`**。

1. **多项目隔离画布（内置侧栏 `制片画布`）**：存放于 `%LOCALAPPDATA%\OpenEditEngine\canvas-projects\`（或外部自定义目录），每个片子一份独立 `canvas.json` 与 `assets/`；用户零表单只管看图、播视频、切版本、点“采用”。
2. **素材与镜头来源解耦**：
   - **包月网页订阅（Midjourney / Google Flow / 即梦等）**：走 `ego-browser` 生成后调 `openedit canvas upsert` 推入对应项目画布。
   - **直连 API（如 Wuwu / 自定义 OpenAI 兼容站）**：配置存 `%LOCALAPPDATA%\OpenEditEngine\canvas-providers.json`（默认零渠道、任意渠道可增删、Key 全程脱敏），Agent 可直接调 `openedit canvas generate` 一键生成并落盘推上画布（可选 `--auto-cfr` 自动转 30fps CFR）。

## 常用命令

```powershell
# 项目管理
openedit canvas projects
openedit canvas create-project --title "赛博短片"
openedit canvas show --project <id>

# 直连 API 生成并自动推上画布（--dry-run 可先预览请求体与费用）
openedit canvas generate --project <id> --id shot1 --provider wuwu --model wan4-prime --kind video --duration 6 --aspect-ratio 16:9 --prompt "..." --connect-from hero --auto-cfr

# 推送任意外部来源素材（MJ / Flow / 本地视频）
openedit canvas upsert --project <id> --id hero --kind asset --title "主角定妆" --source "MJ 网页" --file "C:\proj\hero.png"

# 导出 FilmCraft 入门时间线
openedit canvas export-plan --project <id> --out "C:\proj\edit-plan.json"

# 查看 / 增删 / 测试渠道（Key 自动脱敏）
openedit media-api providers --include-models
openedit media-api add --id wuwu --name "Wuwu 视频生成" --kind wuwu --base-url "https://wuwu055.top" --catalog-url "https://wuwu055.top/v1/public/catalog.json" --protocol wuwu-videos --download-auth always --api-key "wwu_..."
openedit media-api remove --id orbis
openedit media-api sync-catalog --provider wuwu
openedit media-api test --provider wuwu
openedit media-api estimate --provider wuwu --model apipath-sseedance26-full-bs --duration 6
```

- **Wuwu 硬规则**：必带 `idempotency_key`；参考图不可与首尾帧混用，且尾帧必须配首帧；不调用 403 `/cancel`；下载 `/v1/videos/{id}/content` 必带 `Bearer` Key。
- **Orbis 硬规则**：字段按线路 `spec.items[].field` 映射；下载外部 OBS/CDN URL 时严禁透传 Orbis Key。
- **本地参考素材隐私**：默认关闭自动上传第三方图床（`uploader.mode = "none"`）。
