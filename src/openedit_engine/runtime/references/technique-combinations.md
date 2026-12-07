# 方法组合与技术流控制（代码路由与规则索引）

> 高频视觉技法（分屏、主图文字穿插、字中视频、链式调色扫光）已全部工程化；先从下表直取代码入口，再用 `openedit audit --profile <赛道>` 自动把关。

## 按目标检索

| 表达目标 | 直接调用代码入口 | 参考链接与注意事项 |
|---|---|---|
| 多个分区逐次揭示并汇成整屏（画中画重复如何全画幅接管） | `progressive_split_reveal`、`pip_card`、`editorial-ops plan-pace` | [渐进分屏](layered-reveal.md#split)；积少成多到 2/3 时切入全幅接管，勿长期停在零散多窗 |
| 按拍揭示补齐新镜头 | `progressive_split_reveal`、`portal_mirror_composite` | [分层补齐](layered-reveal.md#reveal)；同源副本须与底层帧钟完全对齐 |
| 主体冲出画框 / 图形文字前后穿插 | `subject_interleave_stage`、`hero_ring_cutout` + `matting` | [主体连续](layered-reveal.md#subject)、[遮挡层序](layered-reveal.md#occlusion) |
| 文字融入景物 / 字形内放活视频 | `text_video_knockout`、`zone_matte_motion`、`text_matte_dissolve` | [文字融景](text-in-scene.md#从句子到可执行排版)、[合成执行顺序](green-screen.md#原生执行顺序) |
| 音画不对口 / 切点生硬（声音先行桥接） | `editorial-ops inject-pause`、`sfx`（预铺进前镜）、`audio-master --sfx-hinge-splice` | 声音先行半拍或强声波掩护切点，严禁把停顿做成无意图死黑帧 |
| 三步链式调色 + 扫光 + 镜头光斑 | `shader-fx chain --preset warm_cinematic\|neon_night\|action_impact` | 一键串联 `duotone_grade -> light_sweep -> lens_flare` 避免手拼多次管线 |

## 技术流段落如何组织

- 起手先靠 `style-profile show --profile <赛道>` 定清目标画幅、响度与禁忌配方，主段落遵循 **触发（音画钩子）→ 递进演变 → 高潮接管 → 释放呼吸（`plan-pace` / `beat-apply --groove-mode tight_loose`）**，连续机械等距硬切会在 `audit` 中触发单调报警。

## 同源图层与共同中心

- 多层叠合需要共同缩放/位移（如主体与背后大字、双层遮罩边框）时，**统一挂到同一个父级 `'null'` 控点（`parent`）**，严禁各层分别算偏移导致帧间错位撕裂；同源视频多轨分切须显式锁定一致的 `source_in`、`fit` 与起始偏移。

## 三类遮罩不能混用

1. **FilmCraft 主轨几何 `clips[].mask`**：适合局部压暗、锐利拼接（`feather: 0`）或画中画窗口，**禁止充当人物轮廓抠像**。
2. **EffectCraft `'solid'` Alpha 轨道遮罩（`track_matte`）**：合成分辨率坐标系下最稳的分屏/条带/穿插裁切路径，不随源素材分辨率错位；文字内贴视频同理用文字层作 `track_matte`。
3. **AI / 绿幕透明前景（`openedit matting` / `chroma`）**：复杂实景或发丝边缘的唯一正解。

## 作用范围与时长

- 单片段局部调色/变形放 `clips[]`；跨多镜头统一调色（调节层等价物）归入 `composites[].grading`；高轨闪白与氛围光（如 `beat_flash`）只覆盖切点附近短时长（`0.15..0.5s`）并使用 `Add`/`Screen`，避免整段过曝压死暗部。
