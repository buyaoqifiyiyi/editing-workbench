# Google Colab 云端图生 3D 与棚拍 HDRI 渲染指南（colab-3d）

用于“外观 1:1 匹配产品片”或“需要把单张高清参考图变成可拆解、与实拍质感一致的 3D 光追镜头”时，通过本机已安装并授权的 [`google-colab-cli`](https://github.com/googlecolab/google-colab-cli) 调用用户 Google Colab GPU（`L4` / `T4` / `A100`），串联 **Tencent `Hunyuan3D-2mini`（5–6 GB 显存纯几何重建 `.glb`）** 与 **Blender 4.2 Cycles + Poly Haven CC0 摄影棚柔光 HDRI** 完成云端 3D 生成与渲染，并在本机衔接 RIFE 2 倍插帧与 FilmCraft / EffectCraft 合成。

> 硬件实测结论（已于 `SONIQ X1 v3.3` 实战验证）：**`T4` 与 `L4` 在 `Hunyuan3D-2mini` 纯几何生成与 Blender Cycles 渲染成片上像素质量完全一致**；`L4` 显存更大（24GB vs 16GB）、光追速度快约 1.5–2 倍（`~22s` 出三张预审、`~9min` 渲完 144 帧 1080p）且算力点费率更高；`T4` 费率更低、在 `L4` 缺货时可无缝作为备选。

---

## 一、子命令与核心能力

| 子命令 | 作用 | 是否消耗算力 |
|---|---|---|
| `status` | 检查 `google-colab-cli` 与代理配置（加 `--live` 查询额度与当前活动实例） | 否（只读） |
| `usage` | 查询 Colab 算力余额、消耗速率与活动会话数 | 否（只读） |
| `presets` | 列出内置 3D 生成模型、`Poly Haven` CC0 摄影棚 HDRI 预设与画布/GPU 选项 | 否（只读） |
| `shape` | 上传清洁透明/白棚参考图 → `Hunyuan3D-2mini` 生成 **1:1 几何 `.glb`** → 强制停机 → 写 `.provenance.json` | **消耗 Colab 算力** |
| `render` | 上传 `.glb`（或自定义拆解渲染 `--script`）→ Blender 4.2 + Poly Haven HDRI 光追渲染 `preview` / `turntable` / `custom` → 严格解码 & 可选 `--normalize` → 强制停机 → 写 `.provenance.json` | **消耗 Colab 算力** |

内置 CC0 HDRI 预设（Poly Haven 2K）：
- `studio_small_09`（默认）：双八角柔光箱环形裹光，陶瓷、金属倒角高光渐变极细腻；
- `studio_small_08`：均衡双侧棚拍柔光，适合中灰调与漫反射材质；
- `photo_studio_loft_hall`：大空间棚拍高挑反射，适合大曲率亮面金属。

---

## 二、让 AI 实拍与 3D CG 融为一体的关键工程实践

1. **只取 AI 几何形，不用 AI 糊贴图**：`Hunyuan3D-2mini` 跑 `shape-only`（关闭纹理分支，显存仅 `5–6 GB`）+ 提前用 `openedit matting --backend birefnet` 抠好单主体透明图喂入（跳过云端 `rembg` 二次加载），生成 50 万顶点级干净 `.glb` 后进 Blender 手工赋予可微调程序化 PBR 材质。
2. **`Light Path -> Is Camera Ray` 隔离暗场与真实棚拍反射**：World 节点用 `Is Camera Ray` 分路——物体吃满 `studio_small_09_2k.hdr`（`Strength=1.35`）的 360° 连续柔光反射，而相机背景射线保持纯净深黑 `(0.002, 0.002, 0.003)` 或白棚 `(0.935, 0.929, 0.941)`，彻底消灭生硬方形面光贴片感。
3. **外壳归一化、无缝合体与内件比例**：
   - 导入 `.glb` 后按三维最大跨度 `max_span` 归一化并施以 `Smooth(factor=0.50, iterations=18)` 消除 Marching-Cubes 微型阶梯波纹；
   - 为爆炸前合体阶段保留未剖切的 **`IntactShell`** 独立网格，**消除爆炸启动前的垂直剖切线**，并在合体帧隐藏内部导音嘴等突出件防穿模露头；
   - 内部器件整体按壳腔比例缩放（如 `~1.28x` 占腔体 62%–65% 截面），避免零件在小核大壳里显得空洞或失真。
4. **合成器光学收口 + 全 3D 段落统一 HDRI**：开启 Blender `CompositorNodeGlare`（`FOG_GLOW`）+ 微量 `Lensdist Dispersion (0.002)` + `AgX - Medium High Contrast`；拆解与微距两段必须共用同一 HDRI 环境。

---

## 三、Colab Python 3.13 运行时防踩坑守卫（`colab-3d` 已自动内置）

- **封杀 `hf-xet` 死锁**：Colab 未登录态下 `hf-xet` 下载大模型常在 `0.00B` 死锁；`colab-3d shape` 自动卸载 `hf-xet`、设置 `HF_HUB_DISABLE_XET=1`，并直接用 `curl -fL` 高速下载 `model.fp16.safetensors` 到 `/content/hy3d_local/`。
- **锁死兼容版本并强制重启内核**：Colab Python 3.13 预装的 `transformers 5.x` 重命名了 DINOv2 权重键且与 `diffusers`/`huggingface-hub` 冲突；`colab-3d shape` 先以 `--no-deps` 锁死 `diffusers==0.32.2`、`transformers==4.48.3`、`huggingface-hub==0.28.1` 并自动调用 `colab restart-kernel` 后再加载推理，**从根源避免半途报错**。
- **先看图再全渲 & `finally` 自动关机**：永远先跑 `render --mode preview` 拉回 `PNG` 核对朝向、比例与光照；长期会话或单次临时会话未传 `--keep-session` 时，`shape` / `render` 均在 `finally` 块强制执行 `colab stop` 防漏费（并在交付前再用 `colab-3d status --live` 复核 `Active assignments: 0`）。

> 可选本机加速联动：`colab-3d render` 默认渲 30fps 半帧数/关键帧序列即可，拉回本机后用 RTX 显卡跑 `openedit interpolate --slow-factor 0.5 --target-fps 30 --model rife-v4.6 --backend rife --gpu-id 0` 倍帧成丝滑 30fps，算力开销立减一半。

---

## 四、云端 Blender 4.2 品牌三维字标与代理稳健实践（2026-12-04 实测）

1. **代理大字体断连替代方案（`fontTools` → 轻量 SVG 内嵌）**：代理环境下用 `colab upload` 传输 `10MB+` 中文字体 `.ttf` 易触发 `ConnectionResetError`；改在本机先用 `fontTools` 提取目标汉字与印章的精确 Bezier 矢量轮廓为仅 **`~18 KB`** 的 SVG 字符串直接内嵌在渲染脚本里，零网络丢包风险且笔画 1:1 锐利。
2. **SVG 导入 Blender 材质与倒角铁律**：`bpy.ops.import_curve.svg` 会自动在 0 号材质槽挂入默认黑材质且导入比例为微小米级——必须按顺序先执行 `obj.data.materials.clear()` 清理默认黑槽、调用 `transform_apply(scale=True)` 归一化世界尺寸后，再设置毫米级 `extrude` 与 `bevel_depth` 并赋红漆/拉丝金材质。
3. **`AgX` + 高亮影棚 HDRI 下的正红压深校准**：在 `AgX` 色彩空间搭配 `studio_small_09`（`Strength ≈ 1.55`）双柔光包裹下，常规高亮红 `(0.58, 0.014, 0.018)` 会发飘偏粉珊瑚色；需将基础线性 RGB 压深至 **`(0.28, 0.004, 0.006)`** 档位，才能在全白影棚扫光下呈现出沉稳高级的车漆品牌正红。
4. **`colab upload` 路径避坑与停机收尾**：`colab upload` 若直传尚未创建的深层子目录易触发 Jupyter 500 报错；稳妥做法是直接传到 `/content/` 根目录再执行脚本，且渲染脚本结尾与任务终态必须核验 `openedit colab-3d usage` 为 **`active_assignments: 0`**。
