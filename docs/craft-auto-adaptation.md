# Craft 上游自动适配

工作台保留已有 Agent 入口。每个 EffectCraft stdio 会话以 `initialize.serverInfo.name` 确认后端，从当前二进制的 `tools/list` 读取完整工具目录及输入声明。兼容规则在首次相关调用或工具发现时选定，随会话结束清除。已声明且兼容的同名入口优先。

| 工作台支持的等价入口 | 采用的上游约定 |
| --- | --- |
| `list_commands` ↔ `command_list` | 相同的 `filter`、`enabled_only`、`schemas`、`compact` 参数和命令目录。 |
| `execute_command` ↔ `command_run` | 两者按相同命令 ID 调用引擎。由原生输入声明选择 `command` 或 `id`，保留原调用的 `params`。同名入口的字段变化也走该规则。 |

适配仅接受匹配上述参数形态的声明。批处理、检查、保存、导出和桌面工具各自使用原生入口。`batch` 支持原子撤销和步骤结果引用，`command_batch` 则按步骤分别处理。找不到兼容声明时，升级契约报告缺项。每次适配只发一条实际调用，收到错误时直接返回。 [EffectCraft 0.26.0 工具表](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/agents.md#tools) · [上游批处理及执行约定](https://github.com/storytold/effectcraft/blob/v0.26.0/docs/mcp.md)

## 查看声明与选择

- `craft-tools --backend effectcraft` 显示原生目录，包括安装版本新公布的工具。缺失且可适配的旧名称附加在目录末尾，并带有 `openedit_compatibility` 字段。Python 客户端的 `list_native_tools()` 提供原生目录。若候选改变同名工具的参数，开发者可按新声明构造调用并在该步传 `"native":true`，工作台会按原名和参数直接发给原生后端。这也支持验证尚无兼容规则的新形态。
- 实际发生改写时，作业的 stderr 记录 `Craft MCP adaptation`，包含请求工具、原生工具、字段映射及上游依据。在公共 MCP 作业中可用 `job_status` 查看 stderr 尾部。
- `contract-check --inventory --skip-e2e` 中的 `inventory` 记录原生工具、输入声明和命令目录。`compatibility` 记录可用的适配路线或缺项。指定候选二进制时，`changes_from_installed` 仍显示原生声明的增删改，`compatibility_from_installed` 记录两侧采用的路线。
- FilmCraft 通过 `effects.list`、EffectCraft 通过 `list_effects` 读取特效及详细参数。两侧目录有效时，`changes_from_installed.effects` 列出新增、移除和定义发生变化的 ID，`details` 保留对应的参数、类型和默认值。旧目录中的特效或参数消失会拦截候选；若旧目录有效而候选目录不可用，报告会指出缺失的目录。
- EffectCraft 原生命令声明了结构化输入时，升级检查同时比较这些声明。旧属性被删或新增必填字段时，回执中的 `requires_adaptation.command_parameters` 会列出具体命令和字段。
- 两个版本都有的命令如果声明变化，`changes_from_installed.commands.details` 会保存变化字段的原文，包括新旧参数说明。维护者可以直接查看 FC 新增的参数，或 EC 的结构化声明，无需重新安装旧版本。
- 比较候选版本时，`command_change_verification` 将新增和声明变化的命令与本次 Agent 实测对照。`invoked_in_passing_suite` 列出在通过的后端用例中直接调用过的 ID，`without_passing_direct_case` 列出缺少这类证据的 ID。跳过实测或后端用例失败时，受影响的命令全部列入后一项。升级成功和被拦截的回执都会保留这份记录。
- 维护台账的 `review.md` 展示本次变化的命令有多少条已经直接调用，并列出仍缺用例的 ID。`review.json` 和切换后的 `verified_versions` 保留对应的结构化记录。
- 两个后端的桌面桥工具目录也会单独比较。读取声明时会预留本机空闲端口，避免连到用户的窗口。已消失的桥接专用工具会列在 `requires_adaptation.bridge_tools`。
- 工作台会比较无头和桌面桥工具的输入声明，包括嵌套对象和数组元素。属性移除、新增必填、类型或枚举缩窄以及数值上下界收紧，会在 `tool_parameters` 或 `bridge_tool_parameters` 下列出工具及字段路径。EC 已识别的命令别名按实际可调用的入口比较。可选字段增加和已支持的 `command` / `id` 对应关系可继续通过。
- 通过 `contract-check --inventory --report <新文件>` 可把完整结构化清单保存到磁盘，回执返回文件路径。效果参数类型变化、取值范围缩窄、FC 按位置访问的选项重排、EC 可选值被删除时，`requires_adaptation.effect_constraints` 会列出受影响的字段。
- 工作台用例通过真实 MCP 比较两个后端的原生命令清单和 Agent 可检索的 ID，核对首尾页，并用查询返回的调用模板在隔离工程里新建 FC 序列和 EC 合成。回执中的 `command_coverage` 分别列出可发现数量、实际调用的命令和其余 ID。
- 完整检查从工作台公共 MCP 获取 FilmCraft 特效目录。视频效果、音频效果和转场分别用对应素材验证。`e2e.agent_cases.filmcraft-effects` 记录每个 ID 的工程、输出或失败原因。候选增加新类别而用例尚未覆盖时，对应 ID 会出现在 `unverified` 中。
- `upstream-check --review-dir <目录> --verify-pair` 的候选回执和 `upstream-upgrade` 的门禁使用同一契约检查。升级状态保存适配选择。适配模块和桌面桥协议用例均计入适配器指纹，规则或用例变化后可重新评估之前被拦截的候选。

- EC 的 `mask_edit` 用例会保存并重新打开工程，检查插点、移动顶点、平滑切线及路径开闭。`effectcraft-vertex-masks` 从公共入口渲染三种遮罩，检查直边、曲边和反转的透明像素，再将曲线遮罩放入 FC 成片并逐帧核对轮廓内外的颜色。

## 复现

当前版 EC 的关键帧曲线用例从公共入口创建具有空间切线和时间缓动的图层；重开后选中、微移、复制、粘贴、删除及重新定时，再在 FC 成片里检查曲线中点及末帧。透明 MOV 的取样 Alpha 与重开工程的透明度按帧对照。

FC 的 `captions.editing` 用例覆盖原生字幕的分合、增删、移动、裁边、复制、样式、导航、轨道显隐和导入导出。公共工作台回归再选取重句中的第二条，修改文字及帧范围，重新打开工程导出 SRT、WebVTT 和 TTML，并将字幕起止处的四张预览与底片逐像素对照。

播出字幕样本使用 30000/1001 fps。检查会导出并回读英文 DFXP、SCC、MCC 和 EBU STL，核对中文 DFXP 内容，并检查含无法编码的中文时整批交付会报告失败。

指定候选 CLI 时，工作台会先读取本机旧版的命令目录。旧版握手失败、命令目录为空、条目缺少有效 ID 或 ID 重复时，升级检查会失败。回执中的 `comparison_error` 会说明原因。首次安装可单独验证候选版本，同一路径也可执行自检；这两种情况都不会生成新旧版本差异。

在仓库根目录使用当前工作台的 Python 运行。

```powershell
$enginePython = Join-Path $env:LOCALAPPDATA 'OpenEditEngine\venv\Scripts\python.exe'
& $enginePython -I -m unittest discover -s tests -p 'test_craft_adaptation.py' -v
$env:OPENEDIT_TEST_REAL_CRAFT = '1'
& $enginePython -I -m unittest discover -s tests -p 'test_craft_adaptation.py' -v
Remove-Item Env:OPENEDIT_TEST_REAL_CRAFT
```

漂移 fixture 让内置客户端看不到 `list_commands` 和 `execute_command`。实机用例把调用转发给安装的 EffectCraft CLI，核对命令列表、创建合成后的名称和宽度，以及每步实际发出的工具名。专项测试覆盖同名参数变化、未知形态、调用失败和升级目录差异。FilmCraft 0.20.1 → 0.21.0 与 EffectCraft 0.25.1 → 0.26.0 可用机器上保留的两组二进制复验。前一组在独立进程里设为 `OPENEDIT_FILMCRAFT_CLI` 和 `OPENEDIT_EFFECTCRAFT_CLI`，再把后一组传给 Python `upstream_guard.contract_check(filmcraft_cli=..., effectcraft_cli=..., inventory=True)`。使用默认的完整回归会跑真实候选渲染和工作台用例。

本次实机对照的两个 EffectCraft 版本各返回 308 项，ID、名称和类别均一致。专项 fixture 另覆盖删除、添加、改名、换类别及空目录。候选渲染通过严格解码，生成了可读取的 PNG 和 `yuva444p12le` 透明叠层，桌面桥的本机协议用例通过。缺少等价入口的工具、命令或特效删除时，`requires_adaptation` 会列出受影响的 ID，升级保持当前组合。

当前组合的真实工程回归覆盖跨步骤传值。FilmCraft 通过新建素材箱返回的 ID 嵌套、改名并移动素材，再次打开工程核对树结构。EffectCraft 使用返回的合成和图层 ID 设置透明度，通过渲染像素核对结果。播放头用例逐帧核对 FC 的剪点、所选片段和序列边界，以及 EC 的关键帧、所选图层和工作区边界。升级候选也使用这些用例。

`e2e.agent_cases.interactive-sessions` 保存当前候选通过多次独立 MCP 请求连续编辑同一工程的结果。每个后端记录实际 CLI 路径、版本、预览像素、保存后重开及两个活动会话的隔离结果。FC 还在同帧定位重复字幕、改字并撤销，核对改动区域与恢复后的像素。失败记录给出后端和具体操作，供下次升级定位需要适配的部分。
