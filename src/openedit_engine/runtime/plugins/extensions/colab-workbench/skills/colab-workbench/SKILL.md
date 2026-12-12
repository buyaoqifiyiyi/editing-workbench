---
name: colab-workbench
description: Google Colab GPU extension for OpenEdit Video Workbench (`colab-3d` and `colab-sr`). Use for cloud Hunyuan3D-2mini mesh generation, Blender 5.2 HDRI rendering, and Real-ESRGAN/SeedVR2 super-resolution.
---

# Google Colab 云端 GPU（`colab-3d` / `colab-sr`）按需扩展

本扩展配合 `openedit-engine` 的 `colab-3d`、`colab-sr` 操作与指南使用。

## 1. 首次授权与状态核验（0 算力）

- 检查 CLI 与代理：`openedit colab-sr status --live` 或 `openedit colab-3d usage`。
- 首次使用须由用户在终端手动配置代理后执行一次 `colab usage` 完成 OAuth2 授权。
- **开卡前必报备**：每次实际创建 Colab GPU 实例前，先核对剩余算力并取得用户明确同意。

## 2. 两条核心流水线

- **云端超分（`colab-sr`）**：先用 `--start` / `--duration` 裁出所需干净片段（严禁对已烧录字幕成片超分，上传受 `--max-upload-mb` 保护），超分后自动无损混流本地音轨。
- **图生 3D 与云端渲染（`colab-3d`）**：先本地 `matting --backend birefnet` 抠单主体 → `colab-3d shape` 出 `.glb` → `colab-3d render --mode preview` 先看图再全渲（多段统一同一 `Poly Haven` HDRI）。
- **防漏费铁律**：所有任务完成后务必确认 `openedit colab-3d usage` 返回 `active_assignments: 0`（无残留活动会话）。
- 完整参数与防断流实战细则请通过 `openedit-engine` 调用 `read_guide("reference/colab-3d")` 与 `read_guide("reference/colab-sr")`。
