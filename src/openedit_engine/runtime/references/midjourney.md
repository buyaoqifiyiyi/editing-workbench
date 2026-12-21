# Midjourney / Niji 网页出图指南（艺术总监 · `ego-browser` 接管）

面向高审美片型（`theatrical_anime` / `ai_comic_drama` / `short_drama` / `fashion_luxury` / `beauty_cosmetics` / `automotive_brand`），通过 `ego-browser` 现场操作 **`https://www.midjourney.com/`** 网页版出审美母图，再交工程美术模型拆单视角与局改。

> **费用与授权边界**：登录、2FA、人机验证（Cloudflare/Turnstile）及付费订阅一律调用 `task.handOff()` 交用户处理；常规条款/Cookie/继续提示弹窗按授权直接点击推进。严禁将 MJ 当成像素级三视图对齐或中文密字包装主力。

## 1. 生图职责分工（艺术总监 vs 工程美术 vs 排版专精）

| 角色定位 | 模型 / 渠道 | 最该干的活（扬长） | 不该干的活（避短） |
| --- | --- | --- | --- |
| **艺术总监 · 定审美上限** | **Midjourney / Niji**（`ego-browser` 操 `midjourney.com`） | 全片定调图（Look Frame）、主角灵魂初脸、核心无人空景母版、`--sref` 光色氛围探索 | 严格几何三视图对齐、中文密字包装、精确局部改图（如只改左手道具） |
| **工程美术 · 听话拆解与量产** | **Nano Banana 3**（内置 / Flow 满血）& **Seedream 5.5** | 照 MJ 母图扩纯浅灰底 `#D8DCE0` 正/侧/背单视角（再程序化无损横拼）、换装局改、干净道具净图、Flow 原生拆层与 2K/4K 放大 | 凭空摸索顶级电影光影和风格天花板 |
| **商业文字排版专精** | **Qwen Image 3.0** / **Seedream 5.5** | 中文密字瓶身、门头、屏显参数（必配 `1:1` 裁切核字） | — |

## 2. MJ / Niji 现代参数与写词速查

- **句式原则**：英文短句、核心视觉与情绪词前置、逗号分隔；**禁堆长篇中文剧情段落**（稀释 token 权重）；**禁正文写自然语言负面词**（`without / no / avoid / 不要 / 严禁`），排除项统一放进 `--no <item>`。
- **常用参数**：
  - `--ar 16:9` / `9:16` / `2:3`：锁定画幅比例。
  - `--raw`：现代 Raw 模式（取代旧 `--style raw`），抑制 AI 甜腻磨皮与过度美化。
  - `--niji 6` / `--niji 7` / `--niji 8`：2D 剧场版与动漫引擎（按网页当前可用版本选）。
  - `--sref <URL|code> --sw <0..1000>`：锁定风格、光影与色盘锚点。
  - `--oref <URL> --ow <1..1000>`：锁定角色或物体外观一致性。
  - `--stylize <0..1000>`：风格化强度；`--no text, watermark, subtitles, split screen`：集中排除污染项。
- **CLI 编译与安检**：`openedit prompt-craft compile --model midjourney [--submodel niji] --lang en --aspect 16:9 ...`（默认自动带 `--raw` 或 `--niji`，并自动拦截正文负面词与过长中文段落）。

## 3. `ego-browser` 操 `midjourney.com` 标准操作流（Windows / PowerShell）

1. **先读指南再建 `.mjs`**：会话首次执行 `ego-browser skill` 核对 API。PowerShell 严禁向 `-e` 传多行或中文；每轮新建独立 UTF-8 `.mjs`（`round-01.mjs`、`round-02.mjs`...），执行：
   `ego-browser nodejs -e "await import('file:///C:/.../round-01.mjs')"`
2. **单空间续接 + 现场读 `snapshot`**：单目标只用一个 `taskSpace`（续接用 `listTaskSpaces()` + `claimTaskSpace()` / `takeOverTaskSpace()`，严禁新开空间逃避错误）；每轮操作后打印 `await page.snapshot()` 定位下一轮，**禁写死脆弱 DOM 选择器**。
3. **交接与弹窗**：常规弹窗直接点；遇登录、2FA、人机验证或支付页面立即 `await task.handOff()` 并退出该轮（不调 `finish()`），等用户完成后 `takeOverTaskSpace(spaceId)` 接回。
4. **原图落盘与入画布**：MJ CDN 对 `page.fetch` 会返 `403`，务必打开 `/jobs/<uuid>?index=N` 点击 `"Download image"` 配合 `page.waitForEvent("download")` + `download.saveAs("C:/abs/path.png")`（JS 内一律正斜杠绝对路径）落盘至项目 `assets/`，立刻跑：
   `openedit canvas upsert --project <id> --kind asset --source "MJ 网页" --file <path>`
5. **收尾**：单独一轮脚本执行 `await task.finish({ keep: [] })` 关闭任务空间。

## 4. 现代审美选角、多角度空景与 V9 审核避坑

- **现代高审美选角基线**：去 AI 塑料感 ≠ 显老、胡茬沧桑或破烂草蓑衣；除非剧本显式要求老年/粗粝角色，默认采用 `23–28` 岁锋利高骨相、无胡茬、`100mm` 通透自然肤质与现代剪裁化服装轮廓。
- **动作戏多角度空景**：打斗或追逐场景先补 `2–3` 张不同角度的无人空景母版（如门口正拍 / 中堂双柱窄道 / 后堂柜台炭炉），防止视频模型被单机位三脚架锁死在原地 2 平米。
- **V9 写实人像审核防风控**：先**单条试发**主角人像过审再批量发；规避 `scar` / `fugitive` / `hunter` / `saber` / `damp` / `skin pores` 及具体年龄数字等易触发误拦词，若 V9 仍提示谨慎审核，仅切 Settings 试 `V8` 一次，仍拒立即停发保护账号。

## 5. 交接铁律

MJ 灵魂母图经用户点头后，再喂给 Nano Banana 3 / Seedream 5.5 拆单视角并按 [LibTV 画布流](libtv-canvas-workflows.md) 程序化无损横拼；跨模型完整编译语法见 [提示词编译](prompt-compilation-craft.md)。
