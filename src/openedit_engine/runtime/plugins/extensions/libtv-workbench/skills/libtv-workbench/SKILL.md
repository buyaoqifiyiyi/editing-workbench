---
name: libtv-workbench
description: LibTV Remote MCP extension for OpenEdit Video Workbench. Use for OAuth verification via doctor, 0-credit Skill templating with local three-step prompt cleanup, speech-2.8-hd expressive voiceover, and HappyWan/Seedance cloud video generation.
---

# LibTV (`libtv-workbench`) 按需扩展

本扩展通过 Remote MCP（`https://mcp.liblib.tv/mcp`）接入 **LibTV**（可与 `editing-workbench` / `openedit-engine` 联动）。

## 1. 接入与验态（0 积分）

1. 先在桌面/Antigravity 中启用 `libtv-workbench` 插件并完成 OAuth 授权（或访问 [LibTV 官网](https://www.liblib.tv/) 登录账号）。
2. 每次开始任务前先调用 LibTV `doctor` 核对身份、`executionAdmission` 与有效会员权益，再用 `target_project` 绑定唯一画布项目。

## 2. 0 积分抽词与本地三步清洗

1. 调用 `search_skill_templates` 时传**单个无空格中文关键词**（避免空格多词返回空），优先高版本模板。
2. 已接入 LibTV 时，第 0/1/2 阶段**默认必走一遍 `run_agent(autoGenerate=false)`（0 积分，不用白不用）**抽取分镜架构与垂类微控词块，与 Agent 自己按目标模型原生语法起草的主稿**双线融合**；严禁原样照搬或跳过本地三步清洗（剥离私有 IP/跨模型冲突语法与 `NOT ...`/`NEG:` 残留、全部改写为正向视觉描述）及 `openedit prompt-craft lint --model <目标模型>` 终检。

## 3. 配音、生镜与交付链接

- **高表现力旁白**：正式成片旁白优先使用真人录音或 LibTV `synthesize_speech`（`speech-2.8-hd`），避免用本机机械 TTS 替代情绪旁白。
- **云端生镜**：生成 `HappyWan` / `Seedance` 等云端视频时，先用 `search_models` 与 `get_model` 核对实时参数契约，付费操作携带稳定幂等键并等待 `task_status` 回读结果。
- **返回精准入口**：凡在本轮新建、生成或回读了 LibTV 项目/画布资产，在回复末尾附上工具返回的精确 `editorUrl`。
