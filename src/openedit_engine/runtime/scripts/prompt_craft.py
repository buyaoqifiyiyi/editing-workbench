#!/usr/bin/env python3
"""Cinematic camera-movement taxonomy, model-native AI prompt compiler, and storyboard hygiene CLI."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

import editor
import knowledge_router
import production_preflight
import prompt_guard
import prompt_optimizer

VIDEO_MODELS = (
    'veo', 'omni', 'seedance', 'sora', 'kling', 'wan', 'runway', 'hailuo', 'happywan',
    'vidu', 'luma', 'pixverse', 'omnihuman',
)
MODEL_ALIASES = {
    'omni-1.2': ('omni', None),
    'omni-1.2-flash': ('omni', None),
    'omni_1_2_flash': ('omni', None),
    'seedance-2.6': ('seedance', 'seedance_26'),
    'seedance-2.5': ('seedance', 'seedance_25'),
    'happywan-prime': ('happywan', 'happywan_prime'),
    'kling-o3': ('kling', 'kling_o3'),
    'kling-v3-omni': ('kling', 'kling_o3'),
    'kling-v4': ('kling', 'kling_40'),
    'kling-v4-5': ('kling', 'kling_45'),
    'kling-motion': ('kling', 'kling_motion'),
    'kling-v3-motion-control': ('kling', 'kling_motion'),
    'mj': ('midjourney', None),
    'niji': ('midjourney', 'niji'),
    'niji6': ('midjourney', 'niji6'),
    'niji7': ('midjourney', 'niji7'),
    'niji8': ('midjourney', 'niji8'),
}
IMAGE_MODELS = ('flux', 'midjourney', 'gpt_image', 'seedream', 'nano3', 'qwen_image')
SUPPORTED_MODELS = VIDEO_MODELS + IMAGE_MODELS
SUPPORTED_MEDIA = ('live_action', '3d_animation', '2d_anime')
SUPPORTED_SPEEDS = ('slow', 'medium', 'fast')
SHOT_ROLES = (
    'sensory_broll', 'product_action', 'hero_packshot',
    'dialogue_continuity', 'performance_ugc', 'complex_vfx',
)

MIXED_MEDIA_SHOT_FIELDS = (
    'prep_action', 'interaction_anchor', 'contact_zone', 'physical_feedback',
    'motion_in', 'motion_out', 'clean_margin', 'transition_bridge',
    'collage_form', 'composition_mode', 'camera_motion_family',
    'intentional_motif_repeat',
)
_MIXED_MEDIA_DIVERSITY_FIELDS = (
    'collage_form', 'composition_mode', 'camera_motion_family',
)
_MIXED_MEDIA_CONSEQUENCE_FIELDS = (
    'beat_change', 'state_after', 'delete_loss', 'dramatic_event', 'narrative_beat',
)
_GENRE_ALIASES = {
    'mixed-media': 'mixed_media',
    'mixedmedia': 'mixed_media',
}
_EXTRA_GENRE_WORKFLOW_PROFILES = {
    'mixed_media': {
        'name_zh': '混合媒介 / 创意拼贴 / 虚实互动短片',
        'workflow_mode': 'hybrid_precision',
        'style_profile': 'explainer_vertical',
        'mode_mix': {'live_or_r2v': '45%', 'vfx_blender_post': '35%', 't2v_or_collage': '20%'},
        'recommended_video_models': ['veo', 'seedance', 'kling', 'runway', 'omni'],
        'recommended_image_models': ['midjourney', 'nano3', 'seedream', 'flux'],
        'keyframe_policy': '实拍或 R2V 主体预留动作准备、接触反馈与后期留白；复杂遮挡转场、虚实交互、手机/相纸容器与 3D 空间配准拆层交 EffectCraft (.ecproj) / HyperFrames / Blender 合成并合入 FilmCraft (.fcproj)，不靠 AI 整段硬抽。',
        'anti_stiffness_rules': [
            '主道具移除测试：先写清核心道具如何改写人物下一步行动或画面规则，并在关键互动镜用 beat_change/state_after 写明可见后果、delete_loss 写明删去该拍会损失什么，再反推动作底片',
            '凡虚实互动镜头必须具备动作准备（prep_action）、接触锚点（interaction_anchor/contact_zone）与受力反馈（physical_feedback）',
            '先做 3–5s 动态小样与裸片成立测试，确认接触阴影、遮挡前后关系与受光色温一致后再铺全片',
            '相邻镜头切换 collage_form / composition_mode / camera_motion_family 防止套路重复（有意母题呼应标 intentional_motif_repeat=true）',
        ],
        'post_rescue_tools': ['matting', 'sam2', 'tracking', 'blender', 'shader-fx'],
        'shot_role_overrides': {
            'complex_vfx': '实拍/AI 只出带动作准备与受力反馈的干净底板，遮挡擦除、3D 配准与拼贴容器交 Blender + EffectCraft (.ecproj) + FilmCraft (.fcproj) 三段拆层合成。',
            'product_action': '用实体物理容器（手机屏、拍立得相纸、桌面道具）提供视觉合理性，保证接触阴影与环境反射一致。',
            'sensory_broll': '优先做材质质感微距特写或彻底减法单色背景高光镜，避免满屏杂乱叠层。',
        },
    },
}


def _resolve_genre_entry(genre):
    raw = str(genre or '').strip().lower()
    if not raw:
        return None, None
    canonical = _GENRE_ALIASES.get(raw, raw)
    if canonical in GENRE_WORKFLOW_MATRIX:
        return canonical, GENRE_WORKFLOW_MATRIX[canonical]
    if canonical in _EXTRA_GENRE_WORKFLOW_PROFILES:
        return canonical, _EXTRA_GENRE_WORKFLOW_PROFILES[canonical]
    return canonical, None


def _is_mixed_media_genre(genre):
    canonical, _ = _resolve_genre_entry(genre)
    return canonical == 'mixed_media'


def _guard_genre_and_workflow(genre, workflow_mode):
    if _is_mixed_media_genre(genre):
        return 'explainer_mv_trailer', (workflow_mode or 'hybrid_precision')
    return genre, workflow_mode

AIGC_WORKFLOW_MODES = {
    'motion_first': {
        'title_zh': '动势优先商业流（T2V 感官 + 资产 R2V + 仅 Hero 锁帧）',
        'summary': '取消逐镜分镜首帧 I2V，优先用 T2V 释放流体/物理动势，用多图资产 R2V 锁产品外观与品牌基因，仅密字特写与片尾定版使用 2K I2V 或 3D/后期回贴。',
        'keyframe_policy': 'forbid_per_shot_keyframe_lock; sensory_broll=T2V, product_action=asset_R2V, hero_packshot=I2V_or_3D',
        'same_scene_tail_chain': False,
        'best_genres': ['beauty_cosmetics', 'food_beverage', 'automotive_brand'],
        'anti_stiffness_rule': '不要为每段商业切镜先画分镜首帧再 I2V；若局部分字微漂，先保动态后用 SAM2/tracking/VACE/Wan 2.7 回贴真包装。',
    },
    'hybrid_precision': {
        'title_zh': '精准混合商业流（真实 3D / R2V / 定版 I2V 协同）',
        'summary': '几何零容错产品（3C 硬件/高定表包/大厂门头）走 Blender/Colab-3D 或高字准 2K 静态母版，氛围空镜与人物互动走 T2V/R2V，后期统一 LUT 与 Optical Bridge。',
        'keyframe_policy': 'geometry_or_3d_for_hero; T2V_or_R2V_for_lifestyle_and_environment',
        'same_scene_tail_chain': False,
        'best_genres': ['hardware_3c', 'fashion_luxury', 'corporate_promo'],
        'anti_stiffness_rule': '严禁所有镜头都用静态图微动代替实拍动态；生活化交互镜用 R2V 释放手势与运镜。',
    },
    'continuity_first': {
        'title_zh': '连续叙事流（角色表 + 首尾帧接力 I2V + 轴线锁定）',
        'summary': '剧情短剧与 AI 漫剧优先保证主角脸谱、服装时代、日夜光温与 180° 视线轴线连续，同场连续切镜强制走 cast-bible 与尾帧接力（I2V/R2V）。',
        'keyframe_policy': 'cast_bible_plus_same_scene_tail_frame_chain',
        'same_scene_tail_chain': True,
        'best_genres': ['short_drama', 'ai_comic_drama'],
        'anti_stiffness_rule': '同场动作避免站桩念白，结合多角度正反打与原生 Multi-Shot/Motion Control 保持戏剧张力。',
    },
    'performance_driven': {
        'title_zh': '表演与节奏驱动流（口播/数字人/实拍混编 + 节拍/V2V）',
        'summary': '电商 UGC/信息流/知识口播/MV/预告片以真实口型表演、动作迁移 V2V、节拍混剪与 HyperFrames 图文包装为核心，不强求逐镜尾帧接力。',
        'keyframe_policy': 'avatar_or_v2v_motion_plus_beat_synced_broll',
        'same_scene_tail_chain': False,
        'best_genres': ['ecommerce_ugc', 'explainer_mv_trailer'],
        'anti_stiffness_rule': '拒绝数字人僵硬念稿与全屏静态 PPT；用呼吸气口、手持微动、PixVerse/Veo 节拍镜与活视频容器提鲜。',
    },
}

GENRE_WORKFLOW_MATRIX = {
    'beauty_cosmetics': {
        'name_zh': '美妆 / 化妆品 / 护肤 / 香氛商业广告',
        'workflow_mode': 'motion_first',
        'style_profile': 'product_promo',
        'mode_mix': {'t2v': '45%', 'r2v': '40%', 'i2v_or_3d': '15%'},
        'recommended_video_models': ['veo', 'seedance', 'kling', 'happywan', 'wan', 'omni'],
        'recommended_image_models': ['midjourney', 'seedream', 'qwen_image', 'nano3', 'flux'],
        'keyframe_policy': '仅密集中文瓶身特写与片尾 Hero 定版用 2K+I2V/3D；流体/精华/水雾/肤质动态全走 T2V 或资产参考 R2V。',
        'anti_stiffness_rules': [
            '严禁为每个分镜先画静态关键帧再强锁 I2V（必成动图 PPT）',
            'R2V 只传干净产品白底/棚拍资产图或模特定妆图（图管外观，文管运镜与物理流体）',
            '瓶身文字轻微漂移优先后段用 openedit sam2 + tracking 或 Wan 2.7/Runway Aleph/VACE 回贴，不牺牲全片动感',
        ],
        'post_rescue_tools': ['sam2', 'tracking', 'interpolate', 'shader-fx', 'colab-sr'],
        'shot_role_overrides': {
            'sensory_broll': '首选纯 T2V（Veo 3.1 / Kling 4.0 / Seedance 2.5），用高速升格与 Probe Lens 描写水滴/膏体/光斑，不传任何首帧图。',
            'product_action': '首选资产参考 R2V（Flow Ingredients / Seedance @Image / HappyWan reference），只放产品净图与手势动作描述，释放环绕或推拉运镜。',
            'hero_packshot': '用 Seedream 5.5 / Qwen Image 3.0 出 2K 母版并 1:1 核字，再走 Veo/Seedance I2V 微推或 Blender 3D + 亚像素仿射缓推。',
            'complex_vfx': '玻璃穿镜、对称倒影、液体折射先拆层，交 EffectCraft/shader-fx/Blender 合成，不靠 AI 硬抽。',
        },
    },
    'food_beverage': {
        'name_zh': '餐饮美食 / 茶饮酒水感官宣传片',
        'workflow_mode': 'motion_first',
        'style_profile': 'product_promo',
        'mode_mix': {'t2v': '50%', 'r2v': '35%', 'i2v_or_3d': '15%'},
        'recommended_video_models': ['veo', 'kling', 'seedance', 'luma', 'omni'],
        'recommended_image_models': ['seedream', 'nano3', 'qwen_image'],
        'keyframe_policy': '蒸汽、拉丝、倾倒溅落优先 T2V 释放流体惯性；带商标瓶罐用 R2V 资产图或局部回贴，汉字招牌/礼盒定版才用 I2V。',
        'anti_stiffness_rules': [
            '给食欲特写保留 3-4.5s 呼吸停留与原生脆响/沸腾 Foley，不用 1s 碎切破坏热气感',
            '液体后半段发糊时裁剪干净前段配 RIFE/minterpolate 慢放',
        ],
        'post_rescue_tools': ['interpolate', 'sfx-search', 'shader-fx', 'sam2'],
        'shot_role_overrides': {
            'sensory_broll': '纯 T2V 微距升格（沸油气泡、拉丝、冰块落杯），配原生 SFX 拟音。',
            'product_action': '资产 R2V 传品牌杯身/瓶身净图，控制手部倾倒或举杯交互。',
            'hero_packshot': '高字准 2K 母版 + 1:1 汉字裁切核验后走轻量 I2V 扫光或亚像素缓推。',
        },
    },
    'hardware_3c': {
        'name_zh': '3C 数码 / 智能硬件 / UI 产品发布片',
        'workflow_mode': 'hybrid_precision',
        'style_profile': 'product_promo',
        'mode_mix': {'cg_3d_hyperframes': '45%', 'r2v_or_i2v': '35%', 't2v': '20%'},
        'recommended_video_models': ['veo', 'luma', 'runway', 'seedance', 'omni'],
        'recommended_image_models': ['flux', 'seedream', 'qwen_image'],
        'keyframe_policy': '硬件结构爆炸与转盘必走 Blender/Colab-3D 保 1:1 几何；抽象声学/材质隐喻走 T2V；界面展示走 HyperFrames 活视频容器。',
        'anti_stiffness_rules': [
            '禁止用整套均速 HyperFrames 卡片平铺全片（必出快慢波浪节奏）',
            '多段 3D 统一共用一套 Poly Haven 棚拍 HDRI，velocity_cut 同缩放比衔接',
        ],
        'post_rescue_tools': ['colab-3d', 'blender', 'hyperframes-catalog', 'shader-fx'],
        'shot_role_overrides': {
            'sensory_broll': '纯 T2V 或 shader-fx 声波/微距粒子隐喻空镜。',
            'hero_packshot': 'matting + colab-3d shape + 本机 blender render-glb 直出带通道工业级旋转/爆炸镜。',
            'complex_vfx': 'HyperFrames 448+ 组件/WebGL 着色器 + EffectCraft velocity_cut/parallax_3d_scene。',
        },
    },
    'fashion_luxury': {
        'name_zh': '时尚穿搭 / 轻奢珠宝 / 婚礼高定短片',
        'workflow_mode': 'hybrid_precision',
        'style_profile': 'commercial',
        'mode_mix': {'r2v': '50%', 't2v_or_i2v': '25%', 'vfx_post': '25%'},
        'recommended_video_models': ['happywan', 'runway', 'veo', 'luma'],
        'recommended_image_models': ['midjourney', 'seedream', 'flux'],
        'keyframe_policy': '人物与礼服/包袋用独立单张正侧定妆图走 R2V（禁拼版三视图），头纱/饰品需先 1:1 放大查零穿帮；穿镜/倒影交后期合成。',
        'anti_stiffness_rules': [
            '穿镜变装、对称倒影、残影分身严禁 AI 整段抽卡，拆层交 MatAnyone 2 + portal_mirror_composite',
            '21:9 近景必须显式保留头顶 headroom 防裁额头',
        ],
        'post_rescue_tools': ['matting', 'sam2', 'shader-fx', 'colab-sr'],
        'shot_role_overrides': {
            'product_action': '多角度服装/珠宝净图走 R2V（HappyWan / Runway Gen-4.5 / Veo Ingredients），锁定衣料纹理与动态走姿。',
            'complex_vfx': 'AI 只出干净走路底板，穿镜/折射/残影交给 EffectCraft 与 shader-fx。',
        },
    },
    'automotive_brand': {
        'name_zh': '汽车出行 / 户外运动 / 宏大品牌大片',
        'workflow_mode': 'motion_first',
        'style_profile': 'commercial',
        'mode_mix': {'t2v': '40%', 'r2v': '45%', 'v2v_or_i2v': '15%'},
        'recommended_video_models': ['runway', 'veo', 'kling', 'wan', 'omni'],
        'recommended_image_models': ['midjourney', 'flux', 'seedream'],
        'keyframe_policy': '高速追拍、飞沙溅水、航拍穿行优先 T2V 或白模/实拍 V2V 运动引导；车型外观锁靠多角度 R2V，车标尾版用 I2V。',
        'anti_stiffness_rules': [
            '严禁用静态车图 I2V 强拉伪追拍（轮毂与地面接触影极易滑步穿帮）',
            '用 Runway Gen-4.5/Veo 强调物理惯性、悬挂反馈与空间环境音',
        ],
        'post_rescue_tools': ['interpolate', 'motion-analyze', 'shader-fx', 'audio-master'],
        'shot_role_overrides': {
            'sensory_broll': '纯 T2V 写实公路/雨夜光影空镜与 FPV 穿行（高风险大穿行配合后期剪辑收口）。',
            'product_action': '多角度车型参考图走 R2V 或 Runway/Kling 运动控制，锁轮毂车漆。',
        },
    },
    'short_drama': {
        'name_zh': '竖屏微短剧 / 品牌剧情短片（9:16）',
        'workflow_mode': 'continuity_first',
        'style_profile': 'short_drama',
        'mode_mix': {'i2v_tail_chain': '55%', 'r2v_multishot': '35%', 't2v': '10%'},
        'recommended_video_models': ['seedance', 'vidu', 'kling', 'happywan', 'veo'],
        'recommended_image_models': ['midjourney', 'nano3', 'seedream'],
        'keyframe_policy': '强制建 cast-bible.json（含群演兵种 ref_*.jpg）与时代服装转译；同场连续镜必走尾帧接力（start_frame_from / tail_chain）。',
        'anti_stiffness_rules': [
            '前 3 秒进强情绪/视觉钩子，拒绝站桩念旁白；正反打声画错位 + 情绪谷底 >=0.8s 音乐静默',
            '优先用原生音画同步（HappyWan / Seedance 2.5 / Vidu Q3/Q4）出对白，严禁本机机械 TTS',
        ],
        'post_rescue_tools': ['audit', 'captions', 'separate', 'music-gen'],
        'shot_role_overrides': {
            'dialogue_continuity': '走 cast-bible + 同场尾帧接力 I2V 或 Vidu/Seedance/Kling Multi-Shot 正反打，严守 180° 轴线与时代服装。',
            'sensory_broll': '即使在短剧内，纯过场空镜/闪回蒙太奇可标 montage=true 解除尾帧强锁。',
        },
    },
    'ai_comic_drama': {
        'name_zh': 'AI 漫剧 / 2D 动漫 / 3D 风格化连续剧',
        'workflow_mode': 'continuity_first',
        'style_profile': 'anime_mix',
        'mode_mix': {
            'r2v_elements': '默认主轨（自然语言导演提示词 + 按画风分责的角色多视图/环境/道具静图）',
            't2v': '无需锁固定角色或资产的氛围空镜与纯动效镜',
            'i2v': '按需用于精确接戏、密字定版或单关键帧模型流',
            'v2v_motion': '仅用户明确要求复刻运镜/物理轨迹时按需启用（白模先作内部预演，留意僵硬与表情衰减风险）',
        },
        'recommended_video_models': ['kling', 'vidu', 'seedance', 'hailuo', 'happywan'],
        'recommended_image_models': ['midjourney', 'nano3', 'qwen_image'],
        'keyframe_policy': '2D 动漫严防实拍光学词泄漏（用版面占比/层间视差）；3D 动漫禁写 photorealistic；表演优先走「导演提示词 + 按画风分责的角色多视图/环境/道具静图」，不默认强制尾帧；仅难描述的核心构图按需补单张独立原画（不保证锁定时间点）；白模先作内部空间规划，仅用户明确要求复刻轨迹时考虑视频参考并提示僵硬与表情损失风险。',
        'anti_stiffness_rules': [
            '表演优先写清「刺激→眼神先行与眉眼/口角变化→支撑发力→受力回弹与发衣滞后→情绪转折」，留足露脸近景，避免人物过小或道具遮脸',
            '正面透明立绘微动走本机 mesh-avatar 真 Live2D 骨骼，不用视频模型硬抽眨眼；白模仅作内部预演，不默认喂入最终视频生成',
            '选材红线：用户已否定的路线/源片及其转绘、衍生剪段一并排除出补镜候选（除非用户另行指定），未拍出的转场或动作如实标未达成',
        ],
        'post_rescue_tools': ['whitebox', 'mesh-avatar', 'matting', 'interpolate'],
        'shot_role_overrides': {
            'dialogue_continuity': 'cast-bible 锁定画风/时代/非人解剖（如蟹螯禁写五指动词），默认角色多视图 + 环境静图配自然表演提示词，仅强锚定接戏时按需走尾帧接力。',
            'complex_vfx': '先在导演提示词拆清触发接触、遮挡破裂与动作接续，难表达构图按需补单张原画（不保证锁时间点）；白模先作内部规划，仅用户明确要求复刻轨迹时启用视频参考并提示动作僵硬与表情损失风险。',
        },
    },
    'theatrical_anime': {
        'name_zh': '剧场版双极动漫（《空之境界》静谧文戏 × 《雾山五行》爆发打戏）',
        'workflow_mode': 'continuity_first',
        'style_profile': 'theatrical_anime',
        'mode_mix': {
            'r2v_elements': '默认主轨（自然语言导演提示词驱动动作与运镜 + 按画风分责的角色多视图/环境/必要道具静图）',
            't2v': '无需锁固定资产的氛围空镜与纯动效镜头',
            'i2v': '按需用于精确接戏、关键定版或首尾帧主导模型流',
            'v2v_motion': '仅用户明确要求精确复刻运镜/运动轨迹时启用（不作为默认武打路径，需提前提示僵硬与表情细节损失风险）',
        },
        'recommended_video_models': ['kling', 'seedance', 'happywan', 'vidu', 'veo'],
        'recommended_image_models': ['midjourney', 'nano3', 'seedream'],
        'keyframe_policy': '表演与表情优先：默认走「自然语言导演提示词 + 按画风分责的角色多视图/对应环境/必要道具静图」，文戏锁单一强动机光 + 建筑几何框 + 2–3 色有限色谱（深暗部 Y<38 ≥42%）；仅难表达构图按需补少量独立原画（不把静图当时间锁死关键帧）；不默认强制尾帧或绑定白模/动作视频，白模先作内部预演，仅明确要求复刻轨迹时考虑并提示僵硬风险；严禁自带 BGM。',
        'anti_stiffness_rules': [
            '同一部片分文戏轨（ASL 6–9s / DR ≥30dB）与武戏轨（ASL 1.2–2.2s / 25–35 刀/分 / CV ≥1.1），严禁全程平切',
            '重击统一走 OpenEdit 后期非破坏配方（speed_curve=hitstop + wushan_hitstop_impact + audio-master --impact-dip --sub-hit）',
            '近 85% 切点错位（J-cut -350~-425ms / L-cut +288~+425ms），文戏留足窒息停顿与坠静收束',
            '高表演动画优先靠导演提示词与分画风静图资产放开动作与表情，不默认绑定白模或强制尾帧；单拍不硬塞高密动作、微表情、极端机位与跨界转场，必要时先做减法',
            '选材红线：已被用户否定的路线/源片及其二维转绘与衍生剪段一并排除出补镜候选（除非用户另行明确指定），缺镜或漏转场如实标未达成',
        ],
        'post_rescue_tools': ['shader-fx', 'audio-master', 'motion-analyze', 'colab-sr'],
        'shot_role_overrides': {
            'dialogue_continuity': '单一动机光源 + 门框/窗棂几何分割，留足露眼露嘴近景与微表情时间，优先 J/L-cut 声桥与 35mm 暗部压黑柔辉。',
            'complex_vfx': '动作与表情优先用自然语言导演提示词 + 分画风静态角色/环境/道具图驱动，难表达构图按需补单张原画，后期叠 3–5f Hitstop 与反相冲击帧；白模先作内部规划，仅用户明确要求复刻运镜/轨迹时再启用视频参考并提示动作僵硬与表情损失风险。',
        },
    },
    'ecommerce_ugc': {
        'name_zh': '电商带货 / 信息流口播 / UGC 种草广告',
        'workflow_mode': 'performance_driven',
        'style_profile': 'explainer_vertical',
        'mode_mix': {'avatar_or_ugc': '50%', 'r2v_product': '30%', 't2v_hook': '20%'},
        'recommended_video_models': ['omnihuman', 'seedance', 'kling', 'pixverse', 'veo'],
        'recommended_image_models': ['seedream', 'nano3', 'qwen_image'],
        'keyframe_policy': '数字人/真人手持口播走 OmniHuman 1.5 / Kling 动作迁移 / V2V 换品；测品背景/款式快速迭代走 ComfyUI/Wan-VACE/Runway Aleph。',
        'anti_stiffness_rules': [
            '加入自然呼吸停顿、手持微晃与真实皮肤纹理（peach fuzz/pores），告别塑料磨皮与播音腔',
            '前 3 秒静音可读钩子 + 避开平台上下右侧安全区，字幕清句末句号',
        ],
        'post_rescue_tools': ['rough-cut', 'captions', 'auto-reframe', 'sam2'],
        'shot_role_overrides': {
            'performance_ugc': 'OmniHuman 1.5 / Kling Motion Control 生成自然手持口播与微表情，产品用资产图 R2V 或 V2V 替换嵌入。',
            'sensory_broll': '前 3 秒质感痛点钩子用 T2V 或实拍高速特写，不用死板首帧。',
        },
    },
    'corporate_promo': {
        'name_zh': '企业宣传片 / 工厂实力 / 品牌形象片',
        'workflow_mode': 'hybrid_precision',
        'style_profile': 'corporate_promo',
        'mode_mix': {'live_or_r2v': '55%', 't2v': '25%', 'hyperframes_motion': '20%'},
        'recommended_video_models': ['veo', 'runway', 'luma', 'happywan', 'omni'],
        'recommended_image_models': ['flux', 'seedream', 'qwen_image'],
        'keyframe_policy': '真实厂房/门店必须保留实拍底片或真实门头参考 R2V（禁用假图冒充实景）；概念科技/宏观航拍空镜可用 T2V；数字大字走 HyperFrames 无框排版。',
        'anti_stiffness_rules': [
            '硬切比例 >= 85%，杜绝 A->B->A 回弹与廉价网页圆角 UI 徽章盒',
            '旁白禁用机械 TTS，保留真实车间/门店环境底噪与声桥',
        ],
        'post_rescue_tools': ['editorial-ops', 'hyperframes-catalog', 'audio-master', 'audit'],
        'shot_role_overrides': {
            'product_action': '实拍素材优先；需补景时传门头/产线真实照走 R2V 或 Luma/Runway 稳定航拍。',
            'hero_packshot': 'HyperFrames 无框衬线大字 + 朱印/细分隔线，避开 web UI 俗套卡片。',
        },
    },
    'explainer_mv_trailer': {
        'name_zh': '知识口播 / 节奏 MV / 电影预告片',
        'workflow_mode': 'performance_driven',
        'style_profile': 'explainer_horizontal',
        'mode_mix': {'broll_t2v_or_collage': '45%', 'v2v_style_or_mv': '30%', 'hyperframes_manim': '25%'},
        'recommended_video_models': ['pixverse', 'runway', 'veo', 'seedance', 'omni'],
        'recommended_image_models': ['nano3', 'midjourney', 'qwen_image'],
        'keyframe_policy': '科普抽象概念用三闸门半调拼贴（collage-broll）或 Manim/HyperFrames；MV 节拍镜用 PixVerse V7 / Runway V2V 转绘 + T2V 奇观空镜。',
        'anti_stiffness_rules': [
            '口播 8-15s 模式刷新，网页证据截图与活视频容器混编，拒绝纯黑静态 PPT',
            'MV 与预告片用 music-structure 抓下行拍与 Drop，配合 80% 匹配切 + 20% GPU Shader 转场',
        ],
        'post_rescue_tools': ['music-structure', 'manim', 'shader-fx', 'music-fit'],
        'shot_role_overrides': {
            'performance_ugc': '口播主体保留实拍或高表现力音画对位，配 rough-cut/captions。',
            'sensory_broll': 'PixVerse V7 / Veo / T2V 生成贴合节拍的抽象概念奇观或拼贴动效。',
        },
    },
}

# Empirically distilled from LibTV 创作精选 (6,011 works / 340 public canvases / 276 authors, 2026-12-20)
CANVAS_WORKFLOW_BLUEPRINTS = {
    'voice_anchored_drama': {
        'title_zh': '短剧 / 漫剧音色锚定闭环',
        'best_genres': ['short_drama', 'ai_comic_drama'],
        'prevalence_note': '短剧漫剧 73.5%、王者无界 70.6%、全网爆款 61.4% 画布采用独立音色/音频跨场回灌。',
        'node_pipeline': [
            '1. 按 C/P/S/A 编号建立角色资产、环境空景与核心道具库',
            '2. 先出近景单人干声节点（SeedAudio 1.5 / 截取首段人声），声明无BGM/环境声/混响',
            '3. 将同一角色音色节点连线复用至多场 video_generate，正文写死「角色X图 ↔ 角色X音色」',
            '4. 重要歌唱或对口型正片前先跑 6s 单镜对口型测试节点',
        ],
        'recommended_models': ['star-video2.5', 'seed-audio-1.5', 'doubao-seedream-5-5', 'happywan-prime'],
        'duration_sweet_spot': '单场 7-15s 或 20-30s 连续多镜；开场 0-3s 进冲突/台词',
        'guardrails': [
            '音频节点出边跨场共享，不每场重抽新声线',
            '视频 prompt 禁用 BGM/烧录字幕，BGM 交后期混音（低对白 18-22dB + ducking -6~-8dB）',
        ],
        'openedit_equivalent': 'openedit separate / audio-master --sidechain + cast-bible.json',
    },
    'commercial_grid_tvc': {
        'title_zh': '商业 TVC 宫格预演 + 净品白底多视图',
        'best_genres': ['beauty_cosmetics', 'food_beverage', 'hardware_3c', 'automotive_brand', 'fashion_luxury'],
        'prevalence_note': '商业广告分区 42.9% 使用宫格故事板预演、38.1% 挂载视频超分、23.8% 含脚本节点。',
        'node_pipeline': [
            '1. 多参照图 → 白底多角度净品视图（单一高频 Hub 节点）',
            '2. 黑棚/纯白定稿图显式锁铭文、屏显参数与息屏态',
            '3. 用生图模型出 9/16 宫格分镜预演定景别，拆单帧时明写去角标文字',
            '4. mixed2video 仅保留拟音音效 + 禁 BGM，核心镜送 Topaz/Volcano 超分',
            '5. 单独按秒轴配乐（mureka-8 / ACE-Step），并单设「备用空境」与「定稿/问题」组',
        ],
        'recommended_models': ['doubao-seedream-5-5', 'kling-v3-omni', 'star-video2', 'topaz-video-upscaler', 'mureka-8'],
        'duration_sweet_spot': '单镜 3-5s 精控节奏，成片 40-61s，配 1-2 个 15s 拆解/奇观长镜',
        'guardrails': [
            '宫格拆单帧必写去左上角序号字，且禁止边框/灰底泄漏进正片',
            '商业 Hero 密字特写先 2K 母版 1:1 核字，动态镜走 R2V/T2V 防死板',
        ],
        'openedit_equivalent': 'openedit prompt-craft route --genre beauty_cosmetics + sam2 + colab-sr',
    },
    'draft_to_upscale_funnel': {
        'title_zh': '草稿筛戏 → 转正/超分预算漏斗',
        'best_genres': ['short_drama', 'ai_comic_drama', 'corporate_promo', 'fashion_luxury', 'explainer_mv_trailer'],
        'prevalence_note': '王者无界 58.8%、X小时黑客松 57.1%、海南电影节 34.8% 启用 draft 模型，全样本超分率 22.9%。',
        'node_pipeline': [
            '1. 90%+ 试拍与高频重拍放在 Draft/Flash/Fast 档（验证构图、走位与对白）',
            '2. 仅将过审镜头切至旗舰模型（star-video2.5 / kling-v4-5 / wanx3.0-prime）精出',
            '3. 核心高光镜送 topaz-video-upscaler / volcano-video-upscaler（或 Colab SeedVR2）',
            '4. 若模型意外烧录硬字幕，补挂 volcano-subtitle-eraser 收口',
        ],
        'recommended_models': ['star-video2.5-draft', 'star-video2.5-flash', 'star-video2.5', 'topaz-video-upscaler'],
        'duration_sweet_spot': '试样 5s / 转正 8-25s；长片保留 >=15-25% 重抽机动额',
        'guardrails': [
            '重抽考古显示第一大修复是删减多余参考图（159 > 123）而非堆图',
            '动作迁移参考视频须整秒时长 + 固定 24fps + 1080P',
        ],
        'openedit_equivalent': 'openedit cloud batch (colab-sr / blooper-qc / vlm-review)',
    },
    'non_ai_asset_sheet_stitch': {
        'title_zh': '程序化无损拼图资产板（禁 AI 重融）',
        'best_genres': ['short_drama', 'ai_comic_drama', 'fashion_luxury', 'corporate_promo'],
        'prevalence_note': '340 画布中 3 栏设定图 1,606 张，先拆图/编辑再喂视频占比 59.5%（719 vs 490），高复刻模板均强调无损拼版。',
        'node_pipeline': [
            '1. 分别独立生成高清正脸特写、正面全身、背面全身（必要时去头防抢脸算力）',
            '2. 用普通图像软件横向拼版（禁喂 AI 二次重融合，防特征互染与撞脸）',
            '3. 跨龄或群像另建纯剪影身高比例表（仅锚高度差，不继承灰底与基准线）',
            '4. 换装另开分支局部编辑，严禁覆盖主角色高清原脸',
        ],
        'recommended_models': ['doubao-seedream-5-5', 'lib-image-2.6-s', 'mj-v8.2'],
        'duration_sweet_spot': '资产定妆阶段一次性冻结，全片 Hub 节点复用（P75=4 次，最高 20-45 次）',
        'guardrails': [
            '中性灰/白无缝棚拍底 + 正文显式声明「不继承背景/棚拍平光/边框/基准线」',
            '进入逆光/暗调戏份时重新声明场景主光覆盖参考图平光',
        ],
        'openedit_equivalent': 'openedit prompt-craft compile --reference-strategy asset_modular',
    },
    'kling45_packed_multishot': {
        'title_zh': 'Kling 4.5 高密度多镜切段 + 纯现场音',
        'best_genres': ['ai_comic_drama', 'automotive_brand', 'explainer_mv_trailer', 'beauty_cosmetics'],
        'prevalence_note': '2026-12-15 上线 5 天内跃居第 3 视频模型（185 次），中位时长 30.0s（P75=45.0s）、中位提示词 2,784 字。',
        'node_pipeline': [
            '1. 双路线二选一：8-13s 高密度 4-5 机位硬切，或 25-45s 按帧合同分配镜头单元',
            '2. 声明 fps/总帧数/镜头单元数，并明确闪切/负片/转场计入总时长不外延',
            '3. 采用 [Global Lock]+[Visual DNA] 前置，仅写纯现场拟音（禁鼓点等音乐冲突词）',
            '4. 成片关键镜过 topaz/volcano 超分至 4K',
        ],
        'recommended_models': ['kling-v4-5', 'doubao-seedream-5-5', 'topaz-video-upscaler', 'volcano-video-upscaler'],
        'duration_sweet_spot': '8-13s 动作密剪 或 25-45s 概念/打斗长段（100% 可灵动漫赛中位 30s）',
        'guardrails': [
            '参考板停帧切入须明写 HARD CUT 并禁止边框/纸边重现',
            '同时禁 BGM 时严禁残留「鼓点骤停」，改写为「风声骤停」等纯物理音',
        ],
        'openedit_equivalent': 'openedit prompt-craft compile --model kling-v4-5',
    },
    'table_driven_30s_vlog': {
        'title_zh': '表格驱动 30s Vlog / 探店连拍工厂',
        'best_genres': ['ecommerce_ugc', 'explainer_mv_trailer', 'food_beverage'],
        'prevalence_note': '代表案《SansanYe-AiVlog》单模板被复制 774 次，单条 30s 拆 10-20 镜（1.5-2s/镜）。',
        'node_pipeline': [
            '1. 建 1×4 白底电商人设表 + 复刻实拍场景参考图',
            '2. 用 Markdown 表格锁定：镜号｜时长｜景别｜动作｜参考图ID（1.5-2s/镜）',
            '3. 绑定 2-3 个高频生活锚点（如美甲/手机/耳机）贯穿转场',
            '4. 单条 30s mixed2video（控在 7-12 张精简高清参考内防过载）一次生成',
        ],
        'recommended_models': ['star-video2.5', 'doubao-seedream-5-0-pro', 'doubao-seedream-5-5'],
        'duration_sweet_spot': '单条 20-30s（拆 10-20 个快节奏镜），适合电商/探店/Vlog',
        'guardrails': [
            '避免超量堆塞无关参考图（全样本 >=7 图占 18.4%，但重抽最常删图）',
            '删除任一入边图片后立即清理正文残留占位符/人名指代',
        ],
        'openedit_equivalent': 'openedit normalize-media + rough-cut + audit --viral-pacing',
    },
    'minimal_high_remix_flow': {
        'title_zh': '极简高复刻爆款 / 移动端轻量化流',
        'best_genres': ['ecommerce_ugc', 'short_drama', 'explainer_mv_trailer'],
        'prevalence_note': '全站复制最高 3 份画布均极精简：《过来人》67 节点/复 16,558，《长安》167/复 6,450，《挺好的》65/复 4,800；手机黑客松 95.8% App 创作。',
        'node_pipeline': [
            '1. 冻结 1-3 件高复用核心锚点（如共用麦克风/床位/2-3 张 seedream-5-5 底图）',
            '2. 省去冗余分组，复用统一院线母版质量前缀 + 空间轴线锁',
            '3. 直接跑 16-30s mixed2video 长段（9-24 条节点即可撑完 3-15 分钟短片）',
            '4. 设独立「视频截帧」节点做因果特写桥接与尾帧续镜',
        ],
        'recommended_models': ['doubao-seedream-5-5', 'star-video2.5', 'star-video2.5-draft'],
        'duration_sweet_spot': '单段 16-30s，适合快速验证脚本创意与团队模板复用',
        'guardrails': [
            '群戏必须显式写明左右座次、隔板无走道与异步反应防全员齐动',
            '避免在单段同时写过长静态镜头，仍守住 0-3s 视觉/台词强钩子',
        ],
        'openedit_equivalent': 'openedit prompt-craft lint --viral-gate --viral-discipline',
    },
}

GENRE_TO_BLUEPRINTS = {
    'beauty_cosmetics': ['commercial_grid_tvc', 'kling45_packed_multishot'],
    'food_beverage': ['commercial_grid_tvc', 'table_driven_30s_vlog'],
    'hardware_3c': ['commercial_grid_tvc'],
    'fashion_luxury': ['commercial_grid_tvc', 'non_ai_asset_sheet_stitch', 'draft_to_upscale_funnel'],
    'automotive_brand': ['commercial_grid_tvc', 'kling45_packed_multishot'],
    'short_drama': ['voice_anchored_drama', 'non_ai_asset_sheet_stitch', 'draft_to_upscale_funnel', 'minimal_high_remix_flow'],
    'ai_comic_drama': ['voice_anchored_drama', 'kling45_packed_multishot', 'non_ai_asset_sheet_stitch', 'draft_to_upscale_funnel'],
    'theatrical_anime': ['non_ai_asset_sheet_stitch', 'draft_to_upscale_funnel', 'kling45_packed_multishot', 'voice_anchored_drama'],
    'ecommerce_ugc': ['table_driven_30s_vlog', 'minimal_high_remix_flow'],
    'corporate_promo': ['commercial_grid_tvc', 'draft_to_upscale_funnel', 'non_ai_asset_sheet_stitch'],
    'explainer_mv_trailer': ['minimal_high_remix_flow', 'kling45_packed_multishot', 'table_driven_30s_vlog', 'draft_to_upscale_funnel'],
}

MODEL_PROFILES = {
    'veo': {
        'kind': 'video', 'status': 'active', 'local_channel': 'Google Flow (veo-lite / veo-3.1)',
        'supported_modes': ['t2v', 'r2v_ingredients', 'i2v_frames', 'multi_shot'],
        'strengths': '高写实流体物理、Ingredients to Video（最多3张资产锁身份不锁构图）、Start/End Frame 桥接与原生空间音画同步（4/6/8s）。',
        'pitfalls': '对话受 4/6/8s 词数硬预算限制；gflow-cli 下 veo-fast/veo-quality 已于 2026-12-07 停用，优先网页满血或 veo-lite/omni-1.2。',
    },
    'omni': {
        'kind': 'video', 'status': 'active', 'local_channel': 'Google Flow (omni-1.2-flash / omni_1_2_flash)',
        'supported_modes': ['t2v', 'r2v_7refs', 'i2v_frames', 'v2v_delta_edit', 'multi_shot'],
        'strengths': '全模态原生音画一体（3-15s 整数秒）、最多 7 项图片/@Name 参考（本地 video edit 最多 5 图）、多轮对话局部改片、360p/720p 试样后可免费 1080p 放大。',
        'pitfalls': '带 end_frame 时最长仅 10s（超 10s Flow 静默丢尾帧并按单首帧计费）；无独立负向框，须全正向叙述；开放提示词易自动切镜/加对白，单镜必写 no cuts 与声音锁；不支持 gflow video chain。区别于 Kling O3 Omni 与 OmniHuman 1.5。',
    },
    'seedance': {
        'kind': 'video', 'status': 'active', 'local_channel': 'LibTV (Seedance 2.6 / 2.6 Flash / 2.5 / 2.5 Draft / 2.0)',
        'supported_modes': ['t2v', 'r2v_multimodal', 'i2v', 'v2v_edit', 'extend', 'multi_shot'],
        'strengths': '全模态参考旗舰（@Image/@Video/@Audio 单责映射，4-30s 整数秒）；2.6 升级原生 4K 10-bit 24fps、10+ 语种口型与局部精准编辑（Precision Delta Editing）；{对白}/<音效>/(BGM) 音画分轨。',
        'pitfalls': '2.6 已取消 480p 档（试样请用 2.5 Draft 或 2.6 Flash）；严禁在引语对白后用旁白原文重复台词（会触发烧录字幕）；仅接受整数秒时长。',
    },
    'kling': {
        'kind': 'video', 'status': 'active', 'local_channel': 'LibTV (Kling 4.5 Preview / 4.0 / O3 Omni / 3.0 / 3.0 Motion Control)',
        'supported_modes': ['t2v', 'r2v_elements', 'i2v', 'v2v_edit', 'v2v_motion_control', 'multi_shot'],
        'strengths': '4.0（3-30s 4K 11000 字）高视听品质；4.5 Preview（3-45s 22000 字）专精动漫与细腻表演；O3 Omni（3-15s smartStoryboard 多镜+编辑+音画）；3.0 动作迁移支持 characterOrientation=video|image。',
        'pitfalls': 'O3 与动作迁移提示词硬上限 2000 字符；单镜严控 1 主动作 + 1 运镜轴，I2V 不复述首帧外貌；动作迁移选 image 朝向时驱动视频须为固定机位且景别对齐。',
    },
    'wan': {
        'kind': 'video', 'status': 'active', 'local_channel': 'LibTV (Wan 2.6 / 2.7 / 3.0) & Open-Source Wan 2.2+VACE',
        'supported_modes': ['t2v', 'r2v_starring', 'i2v', 'v2v_edit', 'multi_shot'],
        'strengths': 'Wan 2.6 15s 多机位与 Starring 跨镜稳脸；Wan 2.7 视频修改画面/剧情/环境；Wan 3.0 全模态超写实；开源 Wan 2.2+VACE 可自托管局部重绘与换品。',
        'pitfalls': '定机位必须显式写 fixed/unmoving 防漂移；2.2 本地需写 layered composition 拉纵深。',
    },
    'runway': {
        'kind': 'video', 'status': 'active', 'local_channel': 'Cloud API (Gen-4.5 / Aleph / Act-Two)',
        'supported_modes': ['t2v', 'r2v', 'i2v', 'v2v_relight_swap', 'mocap_act_two'],
        'strengths': 'Gen-4.5 电影级物理惯性与 HDR/ACEScg；Aleph 原位视频对象替换/重打光/去路人；Act-Two 精细表演迁移。',
        'pitfalls': '官方不建议写 Negative Prompt，必须全正向运动描述。',
    },
    'hailuo': {
        'kind': 'video', 'status': 'active', 'local_channel': 'LibTV (Hailuo 2.3 / H3 / H3-Max)',
        'supported_modes': ['t2v', 'r2v', 'i2v_start_end', 'multi_shot'],
        'strengths': '微表情表演细腻、高性价比快速试作、多画风（水墨/CG/动漫）适应性强；H3 支持多参（<=12 项）与显式 J/L-cut。',
        'pitfalls': '须用官方三段式并结尾声明“非叙事性音乐：N/A”；首尾帧 2 图不自动切镜。',
    },
    'happywan': {
        'kind': 'video', 'status': 'active', 'local_channel': 'LibTV (HappyWan / HappyWan-Prime, Wan × HappyHorse)',
        'supported_modes': ['t2v', 'r2v_reference', 'i2v', 'extend', 'edit'],
        'strengths': '长时序 2-45s 音画同步（480P/720P/1080P、25000 字长提示词），四段式模块化剧本与选择性参考继承（@图1/{{Node id}}），支持 21:9 电影宽屏。',
        'pitfalls': '首尾帧与参考图列表严格互斥（禁混用）；无独立负向词框，约束须行内尾注且禁与 @图N 矛盾；15-45s 未写 [00:00-00:08] 分镜或一镜到底锁易漂移；21:9 近景留足 headroom。',
    },
    'vidu': {
        'kind': 'video', 'status': 'active', 'local_channel': 'LibTV (Vidu Q2 / Q3 Pro / Q4 Preview)',
        'supported_modes': ['t2v', 'r2v_subject', 'i2v', 'multi_lingual_dialogue'],
        'strengths': '强主体参考一致性、高张力戏剧表演与微表情、Q4 支持多语种对白及 2K/4K 直出，极适合短剧与剧情驱动镜。',
        'pitfalls': '多角色同框需先配独立主体参考图与清晰空间朝向，避免表演抢戏。',
    },
    'luma': {
        'kind': 'video', 'status': 'active', 'local_channel': 'Cloud API (Luma Ray 3 / Ray 3.2)',
        'supported_modes': ['t2v', 'r2v_character', 'i2v_keyframes', 'v2v_modify'],
        'strengths': '推理驱动视觉自检、Draft 快速构想→HiFi 成片、原生 10/12/16-bit ACES EXR HDR 输出与帧上手绘轨迹标注。',
        'pitfalls': '避免堆砌负面提示词，优先用自然语言明确物理状态与光线。',
    },
    'pixverse': {
        'kind': 'video', 'status': 'active', 'local_channel': 'LibTV (PixVerse V5.5 / V7)',
        'supported_modes': ['t2v', 'r2v_music_sync', 'i2v'],
        'strengths': 'V7 擅长多模态主体还原与运镜贴合音乐节奏，适合 MV、时尚踩点与高动感转场镜头。',
        'pitfalls': '注意抽检高频切镜边缘伪影，与音乐波形配合使用效果最佳。',
    },
    'omnihuman': {
        'kind': 'video', 'status': 'active', 'local_channel': 'LibTV (OmniHuman 1.5)',
        'supported_modes': ['r2v_avatar_audio', 'v2v_lipsync'],
        'strengths': '音频驱动数字人表演（Prompt=演技指导而非场景生成），按 "先...再..." 编排动作与 talking/singing 状态，契合语音韵律与自然微表情。',
        'pitfalls': '需写明真实皮肤纹理、毛孔与自然呼吸停顿，防过度磨皮产生“AI 塑料感”；勿与 Google Flow Omni 1.2 Flash 或 Kling O3 Omni 混淆。',
    },
    'sora': {
        'kind': 'video', 'status': 'discontinued_2026_09', 'local_channel': '已停服（2026-04 停 App / 2026-09 停 API，仅留历史编译器兼容）',
        'supported_modes': ['legacy_reference_only'],
        'strengths': '历史物理模拟与摄影指导简报语法基线。',
        'pitfalls': 'OpenAI 已于 2026 年 9 月下线 Sora 2 API，新项目请直接切换 Veo 3.1 / Seedance 2.5 / Kling 3.0-4.0 / Runway Gen-4.5。',
    },
    'nano3': {
        'kind': 'image', 'status': 'active', 'local_channel': 'Google Flow Web (nano3) & Built-in image-generator',
        'supported_modes': ['t2i', 'i2i_14refs', 'layer_extract', 'layered_svg', 'upscale_2k_4k'],
        'strengths': '最多 14 张参考图融图、思考深度控制、原生透明拆层与分层 SVG 输出、迭代极快。',
        'pitfalls': '复杂密集中文包装小字仍建议走 Seedream 5.5 / Qwen Image 3.0 并 1:1 裁切核字。',
    },
    'seedream': {
        'kind': 'image', 'status': 'active', 'local_channel': 'LibTV (Seedream 4.6 / 5.0 Pro / 5.5)',
        'supported_modes': ['t2i', 'i2i_edit', 'transparent_bg', 'zh_typography'],
        'strengths': '商业摄影质感、稳定交互编辑、文生透明背景（5.5）及高中文包装/海报字准。',
        'pitfalls': '写实棚拍需写明接触影与垂直倒影，避免悬浮感。',
    },
    'qwen_image': {
        'kind': 'image', 'status': 'active', 'local_channel': 'LibTV (Qwen Image 3.0 / Qwen Edit)',
        'supported_modes': ['t2i', 'i2i_edit', 'complex_typography'],
        'strengths': '复杂版面设计与中英日多语种文字渲染精度极高，适合化妆品包装瓶身、品牌海报与多字排版母版。',
        'pitfalls': '复杂文字出图后仍须做 1:1 裁切人工核字再送下游。',
    },
    'flux': {
        'kind': 'image', 'status': 'active', 'local_channel': 'LibTV (Genesis F.3) / ComfyUI FLUX.2',
        'supported_modes': ['t2i', 'i2i_multi_ref', 'hex_color_control'],
        'strengths': 'T5-XXL 长句写实理解、多参考图身份/产品一致（FLUX.2 支持多图与精准 Hex 色值）、开源可控生态丰富。',
        'pitfalls': '官方不支持 Negative Prompt（写 without/no 易反向激活），全改为正向画面描述。',
    },
    'midjourney': {
        'kind': 'image', 'status': 'active',
        'local_channel': 'Midjourney Web (ego-browser on midjourney.com) / LibTV (MJ V7-V8 / Niji)',
        'supported_modes': ['t2i', 'oref', 'sref', 'niji', 'raw'],
        'strengths': '艺术总监定位：定全片 Look Frame、主角灵魂初脸、核心无人空景母版与 --sref 光色氛围探索；Niji 专精 2D 剧场版与动漫。',
        'pitfalls': '英文短句权重词前置；用 --raw 抑制甜腻磨皮、用 --no 集中排除（勿在正文堆不要/without）；不做严格三视图对齐或中文密字包装（母图过审后交 Nano Banana 3 / Seedream 拆单视角）。',
    },
    'gpt_image': {
        'kind': 'image', 'status': 'active', 'local_channel': 'OpenAI / LibTV (General Image 3)',
        'supported_modes': ['t2i', 'i2i_multi_turn', 'opaque_cutout'],
        'strengths': '复杂空间逻辑推理、多轮一致性修改与精准布局还原。',
        'pitfalls': '早期 1/1.5 版本仅固定比例，商业宽画幅用新版或转流。',
    },
    'wan_vace_oss': {
        'kind': 'oss_pipeline', 'status': 'active', 'local_channel': 'ComfyUI + WanVideoWrapper / DiffSynth-Studio (Apache-2.0)',
        'supported_modes': ['v2v_inpaint', 'product_swap', 'relighting', 'flf2v'],
        'strengths': '开源可自托管视频局部重绘、产品/角色替换、IC-LoRA 重打光与首尾帧过渡（FLF2V）。',
        'pitfalls': '本机轻薄本禁强跑 14B 权重，走 Colab/云端算力完成后立刻停机。',
    },
    'ltx2_oss': {
        'kind': 'oss_pipeline', 'status': 'active', 'local_channel': 'Lightricks/LTX-2 (ComfyUI)',
        'supported_modes': ['t2v', 'i2v', 'native_audio_sync', 'depth_pose_control'],
        'strengths': '开源音画同步原生生成、低延迟快速出样与深度/姿态多模态控制。',
        'pitfalls': '受模型参数量限制，极限写实皮肤微距仍建议云端商业模型兜底。',
    },
    'hunyuan_video_15_oss': {
        'kind': 'oss_pipeline', 'status': 'active', 'local_channel': 'Tencent HunyuanVideo 1.5 (8.3B Open-Weight)',
        'supported_modes': ['t2v', 'i2v', 'bilingual_prompt'],
        'strengths': '8.3B 轻量级 DiT（~14GB 显存可跑）、原生双语理解与平滑相机运镜。',
        'pitfalls': '消费级显存需开启 offload；复杂多人物交互建议拆单镜。',
    },
}

CINEMATIC_CAMERA_MOVES = {
    'static_hold': {
        'category': 'static',
        'en': 'locked-off static camera holding completely steady with zero drift',
        'zh': '固定机位保持完全静止',
        'anime_2d_en': 'static cel layout frame holding completely steady',
        'anime_2d_zh': '固定版面静帧保持完全稳定',
        'default_speed': 'slow',
        'ai_risk': 'low',
        'post_fallback': 'clips[].camera_motion(drift_mode="none") for absolute lock or drift_push(drift=0.02) for subtle breath',
    },
    'dolly_in': {
        'category': 'linear_depth',
        'en': 'smooth physical dolly-in along the Z-axis toward the subject',
        'zh': '沿纵深平滑前推接近主体（推轨）',
        'anime_2d_en': 'progressive cel frame scale-in revealing closer foreground layers',
        'anime_2d_zh': '版面等比推进放大，逐步带出前景层次与主体细节',
        'default_speed': 'slow',
        'ai_risk': 'low',
        'post_fallback': 'clips[].camera_motion(drift_mode="drift_push", curve="smooth_io")',
    },
    'dolly_out': {
        'category': 'linear_depth',
        'en': 'smooth physical dolly-out pulling backward to reveal surrounding space',
        'zh': '沿纵深平滑后拉退镜揭示周围环境空间',
        'anime_2d_en': 'progressive cel frame pull-back widening the layout to reveal background space',
        'anime_2d_zh': '版面等比后拉缩小，逐步展露四周环境层与人物处境',
        'default_speed': 'slow',
        'ai_risk': 'low',
        'post_fallback': 'clips[].camera_motion(drift_mode="drift_pull", curve="smooth_io")',
    },
    'truck_left': {
        'category': 'linear_lateral',
        'en': 'smooth lateral camera truck moving left with foreground parallax',
        'zh': '机位沿水平轨道向左平行横移，带动前景视差掠过',
        'anime_2d_en': 'horizontal cel layout pan moving left with multi-plane layer parallax and fixed horizon',
        'anime_2d_zh': '版面水平向左平移并保持地平线与消失点不变，前中后景层间视差错动',
        'default_speed': 'medium',
        'ai_risk': 'low',
        'post_fallback': 'clips[].camera_motion(drift_mode="pan_drift_left") or depth --parallax-layers',
    },
    'truck_right': {
        'category': 'linear_lateral',
        'en': 'smooth lateral camera truck moving right with foreground parallax',
        'zh': '机位沿水平轨道向右平行横移，带动前景视差掠过',
        'anime_2d_en': 'horizontal cel layout pan moving right with multi-plane layer parallax and fixed horizon',
        'anime_2d_zh': '版面水平向右平移并保持地平线与消失点不变，前中后景层间视差错动',
        'default_speed': 'medium',
        'ai_risk': 'low',
        'post_fallback': 'clips[].camera_motion(drift_mode="pan_drift_right") or depth --parallax-layers',
    },
    'pedestal_up': {
        'category': 'linear_vertical',
        'en': 'vertical camera pedestal rising straight upward while keeping framing level',
        'zh': '机位垂直平稳升起并保持水平视角',
        'anime_2d_en': 'vertical cel layout rise with parallax between foreground and background planes',
        'anime_2d_zh': '版面垂直平稳上移，前景与背景层形成纵向视差',
        'default_speed': 'slow',
        'ai_risk': 'low',
        'post_fallback': 'clips[].camera_motion(drift_mode="tilt_drift_up")',
    },
    'pedestal_down': {
        'category': 'linear_vertical',
        'en': 'vertical camera pedestal lowering straight downward while keeping framing level',
        'zh': '机位垂直平稳下降并保持水平视角',
        'anime_2d_en': 'vertical cel layout descent with parallax between foreground and background planes',
        'anime_2d_zh': '版面垂直平稳下沉，前景与背景层形成纵向视差',
        'default_speed': 'slow',
        'ai_risk': 'low',
        'post_fallback': 'clips[].camera_motion(drift_mode="tilt_drift_down")',
    },
    'pan_left': {
        'category': 'rotational',
        'en': 'controlled horizontal camera pan sweeping left across the scene',
        'zh': '机位平稳向左横摇扫视场景',
        'anime_2d_en': 'horizontal background layout scroll leftward keeping perspective vanishing point intact',
        'anime_2d_zh': '背景版面平稳向左滚动横摇，维持原透视消失点不变',
        'default_speed': 'medium',
        'ai_risk': 'low',
        'post_fallback': 'clips[].camera_motion(drift_mode="pan_drift_left")',
    },
    'pan_right': {
        'category': 'rotational',
        'en': 'controlled horizontal camera pan sweeping right across the scene',
        'zh': '机位平稳向右横摇扫视场景',
        'anime_2d_en': 'horizontal background layout scroll rightward keeping perspective vanishing point intact',
        'anime_2d_zh': '背景版面平稳向右滚动横摇，维持原透视消失点不变',
        'default_speed': 'medium',
        'ai_risk': 'low',
        'post_fallback': 'clips[].camera_motion(drift_mode="pan_drift_right")',
    },
    'tilt_up': {
        'category': 'rotational',
        'en': 'vertical camera tilt angling upward from lower detail to reveal scale',
        'zh': '机位自下而上平稳仰摇，逐步揭示全貌与压迫感',
        'anime_2d_en': 'vertical cel layout pan scanning upward from detail to upper silhouette',
        'anime_2d_zh': '版面自下而上纵向扫描摇镜，从局部细节过渡到上方主体全貌',
        'default_speed': 'slow',
        'ai_risk': 'low',
        'post_fallback': 'clips[].camera_motion(drift_mode="tilt_drift_up")',
    },
    'tilt_down': {
        'category': 'rotational',
        'en': 'vertical camera tilt angling downward to anchor the subject or floor',
        'zh': '机位自上而下平稳俯摇，落定至主体或地面接触细节',
        'anime_2d_en': 'vertical cel layout pan scanning downward onto the focal subject',
        'anime_2d_zh': '版面自上而下纵向扫描摇镜，最终定格在核心动作或地面落点',
        'default_speed': 'slow',
        'ai_risk': 'low',
        'post_fallback': 'clips[].camera_motion(drift_mode="tilt_drift_down")',
    },
    'tracking_follow': {
        'category': 'tracking',
        'en': 'steady behind-shoulder tracking shot following the moving subject at matching pace',
        'zh': '同速跟拍机位自后方/侧后方稳定跟随主体移动',
        'anime_2d_en': 'looping layered background scroll keeping the running subject framed on-model',
        'anime_2d_zh': '角色在画幅内保持稳定占比，背景多层循环滚动配合层间视差跟拍',
        'default_speed': 'medium',
        'ai_risk': 'low',
        'post_fallback': 'tracking + tracking-apply or auto-reframe',
    },
    'tracking_lead': {
        'category': 'tracking',
        'en': 'backward-moving lead tracking shot staying in front of the advancing subject',
        'zh': '前导倒退跟拍机位居主体前方同步后退，正面捕捉表情与推进气势',
        'anime_2d_en': 'frontal cel framing while background layers recede outward around the advancing character',
        'anime_2d_zh': '主体保持正面核心版面，周围背景层向两侧及后方持续扩张退远',
        'default_speed': 'medium',
        'ai_risk': 'low',
        'post_fallback': 'auto-reframe + clips[].camera_motion(drift_mode="drift_pull")',
    },
    'orbit_arc': {
        'category': 'orbital',
        'en': 'smooth semi-circular orbital arc moving around the subject while keeping eye-line locked',
        'zh': '机位围绕主体做平滑半弧形环绕移动，始终锁定主体视线中心',
        'anime_2d_en': 'multi-angle cel keyframe turn with counter-shifting background panels',
        'anime_2d_zh': '多角度背板轮换配合背景层反向位移，呈现弧线环绕透视转换',
        'default_speed': 'slow',
        'ai_risk': 'medium',
        'post_fallback': 'For full 360-degree orbit or rigid 3D product turnaround, use blender / colab-3d (mode="orbit"|"turntable")',
    },
    'crane_up_reveal': {
        'category': 'crane',
        'en': 'sweeping crane shot rising high and tilting down to reveal the expansive environment',
        'zh': '机位高位拉升并略微下俯，宏大揭示主体与全局环境关系',
        'anime_2d_en': 'sweeping vertical layout rise with expanding multi-plane scale separation',
        'anime_2d_zh': '大幅纵向升镜拉开版面层级，前景退让并展开全景环境空间',
        'default_speed': 'slow',
        'ai_risk': 'medium',
        'post_fallback': 'depth --parallax-layers + EffectCraft 3D camera (CamRigNull + twoNode)',
    },
    'crane_down_enter': {
        'category': 'crane',
        'en': 'sweeping crane shot descending smoothly from wide overlook into intimate eye-level framing',
        'zh': '机位自高空俯瞰平滑下降进入人物平视近景',
        'anime_2d_en': 'vertical layout descent shifting smoothly from wide overview into character framing',
        'anime_2d_zh': '版面自高空俯瞰平滑下切，逐层推进至人物平视版面',
        'default_speed': 'slow',
        'ai_risk': 'medium',
        'post_fallback': 'depth --parallax-layers + EffectCraft 3D camera (CamRigNull + twoNode)',
    },
    'handheld_intimate': {
        'category': 'handheld',
        'en': 'subtle organic handheld camera breath with intimate documentary immediacy',
        'zh': '轻柔克制的有机手持呼吸晃动，强化近距离临场感',
        'anime_2d_en': 'subtle tilted cel composition with organic line-boil vibration and frame tension',
        'anime_2d_zh': '微倾构图配合克制的线条抖动与帧间呼吸感，强化紧张临场情绪',
        'default_speed': 'medium',
        'ai_risk': 'low',
        'post_fallback': 'clips[].camera_motion(drift_mode="handheld_micro", auto_overscan=True)',
    },
    'rack_focus': {
        'category': 'optical',
        'en': 'deliberate focus pull shifting sharpness cleanly from foreground element to background subject',
        'zh': '清晰焦平面从前景物件平滑转移至后景主体（拉焦揭示）',
        'anime_2d_en': 'foreground cel layer softens into simplified tone while background layer sharpens to crisp ink',
        'anime_2d_zh': '前景线稿虚化降级为柔边色块，后景主体线稿转为锐利实边（分层清晰度切换）',
        'default_speed': 'slow',
        'ai_risk': 'medium',
        'post_fallback': 'depth --dof-blur or EffectCraft camera.linkFocusToLayer',
    },
    'dutch_push': {
        'category': 'expressive',
        'en': 'canted Dutch-angle slow forward push building psychological unease',
        'zh': '倾斜荷兰角构图配合缓慢前推，积聚心理失衡与压迫感',
        'anime_2d_en': 'canted diagonal cel layout slowly enlarging inward with sharp angular tension',
        'anime_2d_zh': '斜角倾构图版面缓慢向内放大，利用斜线失衡强化心理压迫',
        'default_speed': 'slow',
        'ai_risk': 'medium',
        'post_fallback': 'clips[].camera_motion(in_preset="tilt_snap_cw", drift_mode="drift_push")',
    },
    'dolly_zoom': {
        'category': 'complex_optical',
        'en': 'dolly-zoom (Vertigo effect): camera tracks backward while framing tightens on the subject',
        'zh': '希区柯克变焦（推拉逆变焦）：机位后退同时压缩拉近背景，主体大小不变而空间骤然变形',
        'anime_2d_en': 'subject stays fixed in cel frame size while background layers stretch and compress dramatically',
        'anime_2d_zh': '人物在版面内保持原大小，背景层剧烈拉远变形，制造眩晕反差',
        'default_speed': 'medium',
        'ai_risk': 'high',
        'post_fallback': 'Use depth --parallax-layers + EffectCraft 3D camera (counter-animate position Z and zoom)',
    },
    'whip_pan': {
        'category': 'expressive',
        'en': 'rapid directional whip-pan streaking horizontally into a crisp landing frame',
        'zh': '高速方向甩镜带动横向动态残影后精准煞停落幅',
        'anime_2d_en': 'directional speed-lines and brief smear frame snapping cleanly into the landing layout',
        'anime_2d_zh': '短促方向速度线配合极简动态拖影迅速甩入，随后在目标版面干净定格',
        'default_speed': 'fast',
        'ai_risk': 'high',
        'post_fallback': 'Generate clean static/slow plates, then apply clips[].camera_motion(out_preset="whip_out_right", in_preset="whip_in_right") + shader-fx(anamorphic_whip)',
    },
    'fpv_flythrough': {
        'category': 'complex_aerial',
        'en': 'agile first-person continuous fly-through threading smoothly through open space',
        'zh': '灵动第一视角连续穿行运镜，顺滑穿过开阔空间通道',
        'anime_2d_en': 'high-speed dynamic perspective layout rushing forward through receding depth layers (On 1s)',
        'anime_2d_zh': '一拍一高帧密度动态透视版面快速前冲，前景层连续向两侧飞掠退让',
        'default_speed': 'fast',
        'ai_risk': 'high',
        'post_fallback': 'Keep AI plates simple; execute complex pass-throughs via blender / colab-3d or EffectCraft portal_mirror_composite',
    },
}

assert frozenset(CINEMATIC_CAMERA_MOVES) == prompt_guard.CAMERA_MOVE_IDS

MOVEMENT_PHASES = {
    'preemptive': {
        'en': 'camera moves slightly ahead of the character reaction to preemptively reveal the cue',
        'zh': '运镜抢先于人物反应启动，提前揭示关键线索',
        'anime_2d_en': 'layout shifts slightly ahead of character reaction to reveal the cue early',
        'anime_2d_zh': '版面运镜抢先于角色反应启动，提前露出线索',
    },
    'sync': {
        'en': 'camera moves in lockstep with the subject beat so audience and character discover together',
        'zh': '运镜与主体动作节拍同步推进，观众与角色同时感知变化',
        'anime_2d_en': 'layout movement synchronizes tightly with the character keyframe beat',
        'anime_2d_zh': '版面运动与角色动作关键帧同步推进',
    },
    'delayed': {
        'en': 'camera holds briefly after the action, then catches up and settles on the aftermath',
        'zh': '动作发生后镜头滞后半拍再跟进落幅，突出反应余韵',
        'anime_2d_en': 'layout holds briefly after the beat before sliding to settle on the aftermath',
        'anime_2d_zh': '动作结束后版面短暂停顿再滞后跟进定格，留出反应余韵',
    },
    'refuse_follow': {
        'en': 'subject exits or shifts while camera refuses to follow, holding tension on the remaining space',
        'zh': '主体位移或出画时镜头拒绝跟随，死守原构图制造心理施压与留白张力',
        'anime_2d_en': 'character moves off-panel while layout refuses to follow, holding pressure on the empty space',
        'anime_2d_zh': '角色移出或偏移时版面拒绝跟随，死守原空间强化留白压迫感',
    },
}

SHOT_SCALES = {
    'ecu': {'en': 'extreme close-up', 'zh': '大特写', 'anime_2d_en': 'extreme close-up framing on eyes or key prop', 'anime_2d_zh': '局部眼部或关键物件大特写版面'},
    'cu': {'en': 'close-up', 'zh': '特写', 'anime_2d_en': 'head-and-shoulders facial close-up framing', 'anime_2d_zh': '面部特写版面'},
    'mcu': {'en': 'medium close-up', 'zh': '近景', 'anime_2d_en': 'chest-up character framing', 'anime_2d_zh': '胸上近景版面'},
    'ms': {'en': 'medium shot', 'zh': '中景', 'anime_2d_en': 'waist-up medium character framing', 'anime_2d_zh': '腰上中景版面'},
    'mls': {'en': 'medium long shot', 'zh': '中全景', 'anime_2d_en': 'knee-up character framing with surrounding layout', 'anime_2d_zh': '膝上中全景版面'},
    'ws': {'en': 'wide shot', 'zh': '全景', 'anime_2d_en': 'full-body character framing inside layered environment', 'anime_2d_zh': '全身全景版面，完整交代环境层次'},
    'ews': {'en': 'extreme wide establishing shot', 'zh': '大远景建立镜头', 'anime_2d_en': 'expansive establishing background layout', 'anime_2d_zh': '大远景全景背景建立版面'},
    'ots': {'en': 'over-the-shoulder shot', 'zh': '过肩镜头', 'anime_2d_en': 'over-the-shoulder layered framing', 'anime_2d_zh': '过肩前后层错位构图'},
    'pov': {'en': 'first-person POV shot', 'zh': '主观第一人称视角', 'anime_2d_en': 'first-person subjective cel perspective', 'anime_2d_zh': '主观第一视角版面构图'},
    'low_angle': {'en': 'low-angle shot looking up', 'zh': '低角度仰拍', 'anime_2d_en': 'low-angle upward perspective layout', 'anime_2d_zh': '低机位仰视透视版面'},
    'high_angle': {'en': 'high-angle shot looking down', 'zh': '高角度俯拍', 'anime_2d_en': 'high-angle downward perspective layout', 'anime_2d_zh': '高机位俯视透视版面'},
    'top_down': {'en': 'overhead top-down bird’s-eye shot', 'zh': '垂直顶视俯拍', 'anime_2d_en': 'overhead flat top-down layout', 'anime_2d_zh': '垂直顶视平面布局'},
}

LENS_PROFILES = {
    '24mm': {
        'en': '24mm wide-angle lens with pronounced spatial perspective',
        'zh': '24mm 广角透视镜头（强化空间纵深与主观沉浸感）',
        'anime_2d_en': 'wide exaggerated perspective with strong scale contrast between foreground and background layers',
        'anime_2d_zh': '广张力透视版面，拉大前景与背景层间尺度差',
    },
    '35mm': {
        'en': '35mm cinema lens balancing subject presence and environment',
        'zh': '35mm 纪实视角（人物与环境自然共生）',
        'anime_2d_en': 'balanced character-in-environment cel framing with clear mid-ground context',
        'anime_2d_zh': '人物与环境均衡共存的中宽版面布局',
    },
    '50mm': {
        'en': '50mm natural neutral prime lens',
        'zh': '50mm 标准中性视角（客观自然透视）',
        'anime_2d_en': 'natural neutral cel proportion with clean foreground-background separation',
        'anime_2d_zh': '自然中性角色比例与干净的前后景分层',
    },
    '85mm': {
        'en': '85mm portrait telephoto lens with shallow depth of field isolating the subject',
        'zh': '85mm 肖像长焦与浅景深抽离背景，突出人物微表情',
        'anime_2d_en': 'tight portrait cel framing with crisp subject ink and simplified soft-edge background shapes',
        'anime_2d_zh': '人物紧致肖像版面，主体线稿实边、背景降级为简化无细节色块',
    },
    '135mm': {
        'en': '135mm compressed telephoto lens creating voyeuristic spatial compression',
        'zh': '135mm 长焦压缩视角（强烈前后景逼近与窥视张力）',
        'anime_2d_en': 'compressed flat layout stacking foreground silhouette close against the subject',
        'anime_2d_zh': '高压缩扁平层次构图，前景遮挡与主体紧凑贴合',
    },
    'anamorphic': {
        'en': 'anamorphic widescreen cinema lens with horizontal oval bokeh and subtle edge sweep',
        'zh': '宽银幕变形宽画幅光学视角，水平光斑与银幕包裹感',
        'anime_2d_en': 'widescreen panoramic cel framing with clean horizontal negative space',
        'anime_2d_zh': '宽银幕横向留白版面构图，强化左右空间调度张力',
    },
}

LIGHTING_PRESETS = {
    'chiaroscuro': {
        'en': 'high-contrast Chiaroscuro lighting with deep sculpted shadows and crisp key beam',
        'zh': '强明暗对照（Chiaroscuro），大面积深阴影配锐利主光束',
        'anime_2d_en': 'high-contrast 2-tone hard-edge cel shading with deep cool shadow blocks and sharp key rim',
        'anime_2d_zh': '强明暗硬边赛璐璐两阶阴影，大面积冷暗部与锐利主光高光区对比',
    },
    'rembrandt': {
        'en': 'Rembrandt portrait lighting casting a warm key triangle on the shadowed cheek',
        'zh': '伦勃朗三角侧逆布光，暗侧脸颊保留清晰受光三角区',
        'anime_2d_en': 'directional side-key cel shading preserving a warm lit triangle on the shadowed cheek',
        'anime_2d_zh': '侧向主光色指定阴影，暗侧脸颊留出经典受光面体现立体结构',
    },
    'motivated_practical': {
        'en': 'motivated practical light source inside the frame illuminating nearby textures with soft fill',
        'zh': '画内可见实景光源动机（台灯/霓虹/烛火）照亮近处材质并辅以柔和面补光',
        'anime_2d_en': 'warm practical glow inside the scene casting colored rim highlights across cel layers',
        'anime_2d_zh': '画面内光源（灯火/屏幕）投射暖色边缘光与对应阴影方向',
    },
    'rim_backlight': {
        'en': 'crisp edge rim backlight separating the silhouette cleanly from the darker background',
        'zh': '锐利边缘轮廓背光，将主体剪影与暗背景干净剥离',
        'anime_2d_en': 'crisp bright rim highlight tracing the character silhouette against a simplified dark background',
        'anime_2d_zh': '明亮轮廓高光勾勒主体剪影，与暗色简化背景清晰分离',
    },
    'soft_natural': {
        'en': 'directional soft natural window/daylight with smooth tonal roll-off and grounded contact shadows',
        'zh': '柔和定向自然光，明暗过渡顺滑且接触投影扎实',
        'anime_2d_en': 'clean soft-gradient daylight cel palette with grounded contact shadows',
        'anime_2d_zh': '通透自然日光色指定，配干净平涂与扎实地面接触影',
    },
    'neon_cyber': {
        'en': 'cool cyan ambient fill contrasted against warm magenta/amber practical neon reflections',
        'zh': '冷青环境底光与暖洋红/琥珀实景霓虹高光形成冷暖对冲',
        'anime_2d_en': 'cool cyan cel shadow palette contrasted with vivid neon magenta edge accents',
        'anime_2d_zh': '冷青暗部色指定对撞洋红/琥珀高光轮廓色',
    },
    'cel_flat': {
        'en': 'clean high-key commercial lighting with controlled soft shadows and crisp readability',
        'zh': '明快干净平光结构，阴影克制且主体轮廓清晰可读',
        'anime_2d_en': 'clean flat cel color blocks with crisp 1-step shadow edge and clear silhouette readability',
        'anime_2d_zh': '干净平涂赛璐璐一阶硬阴影，色指定明快且剪影清晰可读',
    },
    'japanese_backlight_air': {
        'en': 'directional rear-side natural backlight skimming hair edges and atmospheric haze, shadows falling toward camera with lifted airy cyan-slate detail',
        'zh': '日系清透强侧逆自然背光（今村圭佑式），光缘勾勒发丝与空气雾感，阴影朝镜头倾落且暗部微提冷青蓝层次通透',
        'anime_2d_en': 'luminous rear-side backlight rim along hair and shoulders with lifted cool cyan-slate cel shadow blocks',
        'anime_2d_zh': '通透侧逆背光勾勒发丝与肩线，暗部采用微提冷青蓝清透赛璐璐阴影块',
    },
    'deakins_motivated_single': {
        'en': 'single motivated window or practical light source carving spatial depth with clean negative fill and zero artificial front fill',
        'zh': '罗杰·迪金斯式单一动机光源（窗光/实景灯），自然负补光切出干净空间纵深与克制明暗层',
        'anime_2d_en': 'single directional motivated window light carving cel shadow planes with deep clean background separation',
        'anime_2d_zh': '单一动机窗光或实景灯切出干净赛璐璐明暗面与前后空间分离',
    },
    'blue_hour_melancholy': {
        'en': 'cool cobalt-slate blue-hour twilight ambient skylight balanced by subtle distant warm tungsten practicals',
        'zh': '蓝调时刻冷钴青天光漫射，远景辅以克制暖钨丝实用光点缀冷暖呼吸',
        'anime_2d_en': 'cool slate-blue twilight color script accented by tiny distant warm tungsten practical glows',
        'anime_2d_zh': '冷青蓝暮色色指定，远景以微弱暖黄灯火建立情绪冷暖对比',
    },
    'overcast_translucent': {
        'en': 'airy diffused overcast skylight shaped by overhead architectural or foliage negative fill for soft translucent dimensionality',
        'zh': '明亮阴天柔散天光结合屋檐/树荫顶部负补光，呈现通透柔和肤质与立体感而非平光',
        'anime_2d_en': 'bright translucent overcast cel palette with gentle overhead shadow gradient preserving volume',
        'anime_2d_zh': '明亮阴天通透色指定，配合顶部轻柔阴影渐变保留人物立体感',
    },
    'hk_fluorescent_neon': {
        'en': 'emerald-cyan practical fluorescent shadow ambiance contrasted with restrained warm red-amber neon specular reflections',
        'zh': '港风冷翠绿青荧光暗部氛围，局部对撞克制暖红琥珀霓虹高光反射',
        'anime_2d_en': 'emerald-cyan fluorescent shadow palette contrasted with warm red-amber neon cel edge highlights',
        'anime_2d_zh': '冷翠青荧光阴影色指定对撞暖红琥珀霓虹边缘高光',
    },
    'chinese_ink_limited_palette': {
        'en': 'cool overcast skylight, diffused top bounce, directional side-rear rim, silk-screen translucency, and restrained tiny warm practical accents with subtle volumetric mist and damp reflections; zero harsh flat modern high-key',
        'zh': '东方水墨写实有限色谱布光（张艺谋《影》/《缘》式）：冷天光、顶漫射光、侧逆光、纱幕后透光与极弱暖色点光源为主，配轻体积雾、薄雾水汽与潮湿反射，舍弃现代高饱和平光与大面积硬光',
        'anime_2d_en': 'muted ink-wash cool skylight cel script with delicate directional side-rear rim, translucent mist layers, and restrained tiny warm accents',
        'anime_2d_zh': '克制东方水墨冷天光色指定，配侧逆轮廓光、轻薄雾气与极弱暖点光',
    },
    'knk_motivated_noir': {
        'en': 'single motivated practical light beam (slit doorway, cold fluorescent tube, or lighter flame) carving deep shadow mass (>=42% dark frame) inside architectural geometric framing with a restrained 2-3 color palette and generous negative space',
        'zh': '《空之境界》式单一强动机光源（窄门光缝/冷绿荧光管/打火机火苗），大面积深暗部（Y<38 ≥42%），建筑门框窗棂几何分割主体，2–3 色有限色谱与偏置留白',
        'anime_2d_en': 'theatrical 2D anime single motivated practical light cutting deep cool shadow blocks inside rigid architectural doorway/corridor frames, limited 2-3 hue color script, crisp negative space',
        'anime_2d_zh': '剧场版 2D 动画单一动机光源切出大面积冷暗部，门框/走廊/窗棂几何分割主体，2–3 色有限色指定与大面积偏置留白',
    },
}

FILM_STOCK_PRESETS = {
    'vision3_500t': {
        'en': 'Kodak Vision3 500T tungsten palette with cool cyan-blue shadows, warm amber highlights, and smooth roll-off',
        'zh': 'Kodak Vision3 500T 质感锚（青蓝阴影 + 暖琥珀高光 + 柔和滚降）',
        '3d_safe_en': 'stylized 3D animated feature film look with cool cyan-blue shadows and warm amber highlights',
        '3d_safe_zh': '风格化 3D 动画电影质感，青蓝阴影搭配暖琥珀高光',
        'anime_2d_en': 'theatrical 2D anime theatrical color script with cool blue shadows and warm amber highlights',
        'anime_2d_zh': '剧场版 2D 动画色指定质感，冷蓝暗部搭配暖琥珀高光',
    },
    'cinestill_800t': {
        'en': 'CineStill 800T night tungsten aesthetic with subtle red-orange highlight halation and teal shadows',
        'zh': 'CineStill 800T 夜景钨丝质感（霓虹高光微红橙光晕 + 青色暗部）',
        '3d_safe_en': 'stylized 3D animated night aesthetic with subtle warm highlight bloom and teal shadows',
        '3d_safe_zh': '风格化 3D 动画夜景质感，高光带暖色辉光与青色暗部',
        'anime_2d_en': 'night 2D anime cel aesthetic with warm bloom accents and cool teal shadow tones',
        'anime_2d_zh': '夜景 2D 动画赛璐璐质感，暖色辉光高光配冷青阴影',
    },
    'portra_400': {
        'en': 'Kodak Portra 400 daylight balance with creamy natural skin tones and luminous highlights',
        'zh': 'Kodak Portra 400 日光质感（奶油般自然肤色与通透低反差高光）',
        '3d_safe_en': 'stylized 3D animated feature film look with warm daylight balance and soft pastel highlights',
        '3d_safe_zh': '风格化 3D 动画电影质感，暖调日光平衡与通透柔和反差',
        'anime_2d_en': 'warm sunlit 2D anime color palette with gentle pastel highlights and clear line work',
        'anime_2d_zh': '暖调日光 2D 动画色指定，柔和粉彩高光与清晰线稿',
    },
    'stylized_3d': {
        'en': 'stylized 3D animated feature film look with tactile sculpted shaders and rich depth lighting',
        'zh': '风格化 3D 动画电影质感，材质细腻可触且纵深光影层次分明',
        '3d_safe_en': 'stylized 3D animated feature film look with tactile sculpted shaders and rich depth lighting',
        '3d_safe_zh': '风格化 3D 动画电影质感，材质细腻可触且纵深光影层次分明',
        'anime_2d_en': 'refined 2D hand-drawn animation aesthetic with clean cel shading',
        'anime_2d_zh': '精致 2D 手绘动画质感与干净赛璐璐阴影',
    },
    'cel_2d': {
        'en': 'crisp 2D hand-drawn animation cel style with consistent line weight and curated color palette',
        'zh': '精致 2D 手绘赛璐璐动画画风，统一线宽与严谨色指定',
        '3d_safe_en': 'stylized 3D cel-shaded animated film look with crisp graphic silhouettes',
        '3d_safe_zh': '风格化三渲二 3D 动画电影质感，剪影利落',
        'anime_2d_en': 'crisp 2D hand-drawn anime cel aesthetic with consistent line weight and curated color script',
        'anime_2d_zh': '精致 2D 手绘赛璐璐动画画风，统一线宽与严谨色指定',
    },
    'fuji_eterna_250d': {
        'en': 'Fujifilm Eterna 250D cinema palette with muted memory-like saturation, lifted cyan-slate shadows, creamy pastel highlight roll-off, and transparent natural skin',
        'zh': 'Fujifilm Eterna 250D 日系电影胶片质感（低饱和记忆色、暗部微提冷青蓝不死黑、奶油般高光滚降与清透肤色）',
        '3d_safe_en': 'stylized 3D animated cinema look with muted Eterna-inspired saturation, lifted cyan-slate shadows, and creamy highlight roll-off',
        '3d_safe_zh': '风格化 3D 动画电影质感，低饱和微提冷青暗部与奶油般高光滚降',
        'anime_2d_en': 'muted theatrical 2D anime color script with airy lifted cyan-slate shadows and gentle pastel highlights',
        'anime_2d_zh': '低饱和剧场版 2D 动画色指定，微提冷青暗部搭配清透粉彩高光',
    },
    'fuji_pro400h': {
        'en': 'Fujifilm Pro 400H daylight palette with airy cyan-green shadow undertone and clean luminous pastel highlights',
        'zh': 'Fujifilm Pro 400H 日光清透胶片质感（青绿微冷暗部底色与通透粉彩高光）',
        '3d_safe_en': 'stylized 3D animated daylight look with airy cyan-green shadow undertone and luminous soft highlights',
        '3d_safe_zh': '风格化 3D 动画日光质感，青绿微冷阴影与通透柔亮高光',
        'anime_2d_en': 'bright pastel 2D anime daylight color script with cool cyan-green shadow accents',
        'anime_2d_zh': '明亮粉彩 2D 动画日光色指定，淡青绿阴影层次',
    },
    'kodak_2383_print': {
        'en': 'Kodak 2383 theatrical print curve with rich sculpted contrast, cool clean teal shadow density, and warm golden highlight roll-off',
        'zh': 'Kodak 2383 院线拷贝印片质感（扎实 S 曲线反差、干净冷青暗部与暖金高光滚降）',
        '3d_safe_en': 'stylized 3D theatrical animated film look with rich contrast, clean teal shadow density, and warm golden highlights',
        '3d_safe_zh': '风格化 3D 院线动画质感，扎实反差配冷青暗部与暖金高光',
        'anime_2d_en': 'theatrical 2D anime film print color script with crisp contrast, cool teal shadows, and warm golden highlights',
        'anime_2d_zh': '剧场版 2D 动画印片色指定，明快反差配冷青暗部与暖金高光',
    },
    'minidv_2004_ccd': {
        'en': 'early-2000s consumer 3CCD MiniDV candid video look with creamy overexposed highlight bloom, soft nostalgic cyan-warm palette, and clean frameless raw frame',
        'zh': '千禧年初 3CCD 手持复古 MiniDV 质感（奶油高光溢出、青暖怀旧色彩、柔和模拟纹理且画面无叠字无水印）',
        '3d_safe_en': 'nostalgic stylized 3D home-video look with soft highlight bloom and warm-cyan retro palette',
        '3d_safe_zh': '怀旧风格化 3D 家庭录像质感，柔和高光溢出与青暖复古色',
        'anime_2d_en': 'nostalgic early-2000s 2D anime home-video palette with soft bloom highlights and gentle warm-cyan tint',
        'anime_2d_zh': '千禧年怀旧 2D 动画录像带色指定，柔和辉光高光配青暖色调',
    },
    'ilford_hp5_bw': {
        'en': 'classic Ilford HP5 monochrome silver-halide film aesthetic with expressive midtone gradation and organic grain',
        'zh': 'Ilford HP5 黑白银盐胶片质感（丰富中间调灰阶过渡与有机银盐颗粒）',
        '3d_safe_en': 'stylized monochrome 3D animated film look with sculpted midtone grayscale depth',
        '3d_safe_zh': '风格化黑白 3D 动画质感，层次丰富的灰阶雕塑光影',
        'anime_2d_en': 'monochrome ink-and-wash 2D anime tonal script with expressive grayscale midtones',
        'anime_2d_zh': '黑白水墨感 2D 动画灰阶色指定，突出明暗节奏与线条',
    },
    'red_helium_oriental_ink': {
        'en': 'RED Weapon Helium 8K digital cinema optics with ARRI/Zeiss Master Prime 32/40/50mm T2.0-T2.8 glass, limited ink-slate color palette with low saturation, crisp ink tonal gradation, paper-soft highlights, restrained natural skin/wood/crimson life, razor-sharp clean detail and zero baked AI film grain',
        'zh': 'RED Weapon Helium 8K + ARRI/Zeiss Master Prime（32/40/50mm T2.0-T2.8）东方水墨写实有限色谱：整体低饱和墨灰冷调、纸感亮部与深厚灰阶，保留极弱肤色/暖木/朱红生命感，画面锐利清晰、无胶片颗粒（颗粒留后期）',
        '3d_safe_en': 'stylized 3D theatrical Oriental ink-wash cinema look with restrained low-saturation slate palette, crisp tonal gradation, subtle crimson/wood warmth, razor-sharp clean detail',
        '3d_safe_zh': '风格化 3D 东方水墨电影质感，克制冷灰低饱和色调配极弱朱红/暖木点缀，锐利干净',
        'anime_2d_en': 'restrained Oriental ink-wash theatrical 2D color script with low-saturation slate tones, paper-soft highlights, and subtle crimson/warm-wood accents',
        'anime_2d_zh': '克制东方水墨剧场版 2D 色指定，低饱和墨灰调配纸感亮部与微弱朱红点缀',
    },
}

OPTICAL_FILTER_PRESETS = {
    'white_mist_1_4': {
        'en': '1/4 White Mist optical diffusion creating delicate veiling glare that blooms highlights and gently lifts nearby shadows into airy film softness',
        'zh': '1/4 白柔镜（White Mist）光学扩散，亮部形成细微散射雾光并轻轻托起邻近暗部，呈现日系空气感柔化',
        '3d_safe_en': 'gentle airy highlight diffusion with delicate atmospheric haze lifting adjacent dark areas',
        '3d_safe_zh': '轻柔空气感高光散射与薄雾柔化，轻托邻近暗部',
        'anime_2d_en': 'soft airy atmospheric backlight wash gently lifting cel shadow contrast',
        'anime_2d_zh': '轻柔空气感背光雾化洗色，柔和托起赛璐璐暗部反差',
    },
    'black_pro_mist_1_4': {
        'en': '1/4 Black Pro-Mist optical diffusion blooming specular highlights smoothly while preserving crisp dark shadow contrast',
        'zh': '1/4 黑柔镜（Black Pro-Mist）光学扩散，高光柔和起晕同时保住干净深沉暗部对比',
        '3d_safe_en': 'clean specular highlight bloom preserving crisp deep shadow contrast',
        '3d_safe_zh': '干净的高光柔和起晕并保持扎实暗部对比',
        'anime_2d_en': 'restrained bright-edge cel glow keeping clean deep shadow shapes intact',
        'anime_2d_zh': '克制的高光边缘柔辉光，保留清晰沉稳的赛璐璐阴影块',
    },
    'black_pro_mist_1_8': {
        'en': 'subtle 1/8 Black Pro-Mist diffusion taking the harsh digital edge off highlights while keeping crisp fine texture',
        'zh': '1/8 轻度黑柔镜扩散，微去数码锐利感并完整保留细节锐度与干净暗部',
        '3d_safe_en': 'subtle soft specular roll-off preserving crisp sculpted surface texture',
        '3d_safe_zh': '极其克制的高光柔化滚降，完整保留精致表面肌理',
        'anime_2d_en': 'very light luminous accent around bright painted areas preserving crisp line art',
        'anime_2d_zh': '极轻的高光提亮柔晕，保留利落手绘线条',
    },
    'glimmerglass_1_4': {
        'en': '1/4 Glimmerglass optical filter adding pearlescent restrained highlight glow with clean crisp skin and shadow fidelity',
        'zh': '1/4 Glimmerglass 珍珠柔光镜，高光呈通透珠光微晕，肤质与暗部锐度扎实干净',
        '3d_safe_en': 'pearlescent restrained specular glow retaining crisp sculpted material clarity',
        '3d_safe_zh': '通透珠光感克制高光晕，保留清晰材质锐度',
        'anime_2d_en': 'clean pearlescent specular bloom accent around bright highlights while keeping crisp linework',
        'anime_2d_zh': '高光区清透珠光微晕，维持干净利落的赛璐璐线稿',
    },
    'vintage_anamorphic_flare': {
        'en': 'vintage anamorphic optical coating yielding restrained low-contrast veiling flare and delicate horizontal specular streak',
        'zh': '复古变形宽银幕镜头低反差镀膜眩光与克制横向拉丝高光',
        '3d_safe_en': 'subtle horizontal warm-cool light streak across intense specular sources',
        '3d_safe_zh': '强高光源处克制的横向光学拉丝辉光',
        'anime_2d_en': 'stylized delicate horizontal flare streak across bright key light accents',
        'anime_2d_zh': '强光源处细腻的风格化横向拉丝光带',
    },
    'clean_prime': {
        'en': 'clean modern cinema prime glass delivering crisp micro-contrast and pure un-bloomed highlights',
        'zh': '干净现代电影定焦镜片，微反差利落且高光无额外雾晕',
        '3d_safe_en': 'crisp clean rendering with high micro-contrast and pure specular edges',
        '3d_safe_zh': '干净利落渲染，高微反差与纯净高光边缘',
        'anime_2d_en': 'crisp clean un-bloomed cel painting with razor-sharp edge contrast',
        'anime_2d_zh': '无雾晕干净赛璐璐平涂，边缘对比明快利落',
    },
}

_SPEED_LABELS = {
    'slow': {'en': 'slow, measured', 'zh': '缓慢平稳地'},
    'medium': {'en': 'smooth, steady', 'zh': '稳健顺滑地'},
    'fast': {'en': 'brisk, decisive', 'zh': '凌厉果断地'},
}


REFERENCE_ROUTE_SPECS = {
    'asset_modular': {
        'title_zh': '路线 A：纯资产模块化全能参考（R2V 主力）',
        'inputs': ['角色多视图设定板（仅 Seedance 2.5/2.6 / HappyWan / MAGI-2 且必带不继承声明）或独立拆分的单视角图 (character_view)', '纯净无人环境空景图 (env_*)', '独立道具/产品净图 (prop_*)'],
        'best_for': '同场景多机位切换、12–30s 连续多镜、需要最大动作自由度的叙事与商业镜（新一代多参主力占 ~77%–82%）',
        'rules': [
            '按模型分流：Seedance 2.5/2.6 / HappyWan / MAGI-2 可直喂角色多视图板（优选无头全身+高清脸无损横拼）且必写「不继承分栏边框/浅灰底/棚拍平光」；Veo/Flow Omni/Kling O3·4.5/I2V 与九宫格分镜板仍须拆成单视角图',
            '严禁同镜混喂带人物的关键帧（look_*/keyframe_*）与同角度角色定妆照（防双表/服饰冲突）',
            '棚拍平光定妆图进入逆光/暗调空景时，提示词须声明“受环境空景主光照明，舍弃参考图棚拍平光”',
        ],
    },
    'keyframe_anchored': {
        'title_zh': '路线 B：单关键帧强控驱动（I2V / 单图精控）',
        'inputs': ['前期由资产合成的 1 张高精电影关键帧 (keyframe)'],
        'best_for': '强光影名场面、精确构图情绪特写、密字定版与片尾 Hero 镜头',
        'rules': [
            '视频阶段只喂该单张关键帧，不再额外塞入同角度角色定妆照',
            '仅当关键帧为背影/远景且镜头中段需转身露正脸时，显式标 back_to_front_reveal=true 补 1 张正面脸部参考',
        ],
    },
    'pure_t2v': {
        'title_zh': '路线 C：纯文生动态（T2V）',
        'inputs': ['无参考图（纯物理法则与运镜描述）'],
        'best_for': '感官流体、氛围空镜与无需锁定具体脸/产品像素的转场',
        'rules': ['严禁混入物理摄影器材名词（三脚架/tripod/滑轨/稳定器），避免器材被画进画面'],
    },
}

# Empirically distilled from top low-budget & high-craft LibTV canvases (2026-12-22 prompt forensics)
PROMPT_BLUEPRINTS = {
    'drama_script_supervisor': {
        'title_zh': '文戏场记级多镜模板（《挺好的》/《没唱完的歌》/《长安异闻录》范式）',
        'best_for': '20–30s 高性价比单场 8–15 镜正反打文戏、强反转对话与微表情叙事（0 积分写透剧本）',
        'required_blocks': [
            '【剧情目标与立意反差】',
            '【参考素材职责与权限】（REFERENCE AUTHORITY：每张图唯一职责 + 仅允许动作/表情/衣料随风变化）',
            '【空间基准与坐标系】（画左/画右座位、朝向距离、镜头换向只改画面左右不改实际位置）',
            '【起始状态与道具账本】（精确到谁的手/口袋 + 接触与受力反馈）',
            '【SPEAKER LOCK 口型锁】（说话人独占口型，其余在场角色保持自然闭口）',
            '【光学与运镜纪律】（固定档 FOV / 物理推进速度 + 克制微摇）',
            '【逐镜微表演与停顿】（克制演法、无对白停顿半秒让台词落定、显式 HARD CUT）',
        ],
        'default_model_fit': ['seedance', 'happywan', 'kling', 'veo', 'omni'],
        'budget_note': '3,000+ 字精密分镜花 0 积分，把 1 条 20–30s 镜头当成一场完整 8–15 镜小戏拍透。',
    },
    'action_physics_choreography': {
        'title_zh': '硬核动作物理级多镜模板（《最后一击》/《你不要过来啊！》范式）',
        'best_for': '12–45s 真人近身搏杀、武侠对决、多战区追逐与反过家家动作戏',
        'required_blocks': [
            '【剧情定位与开场零废戏】（全程 1× 真实极速搏杀，开场一秒内落下首招）',
            '【参考图权限与武器手别锁】（生理左手/右手武器锁定，唯一武器保持稳定）',
            '【反轮流摆姿势物理锁】（真实连续攻防、体重重心驱动、受击失衡与伤势持续影响呼吸和重心）',
            '【多战区空间推进与持久破坏】（3–4 层战区纵深移动，环境破坏只增不减维持损毁态）',
            '【贴身动态摄影与速度装置】（35mm/超广角贴背手持、前景遮挡擦镜、过肩急甩与冲击震镜）',
            '【逐镜动接动与纯物理音】（撞击、呼吸、衣料撕裂同期声，洁净无字无背景音乐）',
        ],
        'default_model_fit': ['seedance', 'kling', 'happywan', 'veo'],
        'budget_note': '配合 2–3 角度无人空景破站桩，按段交接伤情与家具损毁退出态，避免原地 2 平米重抽。',
    },
    'micro_insert_bridge': {
        'title_zh': '3–5 秒微距补镜 / 局部外科重拍模板（《长安异闻录》截帧桥接范式）',
        'best_for': '长镜之间的手部/道具/眼神 3–5s 因果过场补镜，或仅针对失误单镜的 Draft-first 外科重拍',
        'required_blocks': [
            '【补镜因果职责】（承接前镜截帧状态，桥接至下一镜动势/情绪入口）',
            '【参考图权限与道具状态】（仅承接前镜截帧与当前道具损毁态，保持外貌与环境光温一致）',
            '【空间微坐标与物理接触】（手部/物件落点距离、指腹受力与接触阴影）',
            '【光学聚焦与微动态】（固定机位或轻柔拉焦，保留 0.3–0.8s 动作后情绪余韵）',
            '【纯现场细节拟音】（器皿轻碰、衣料摩擦或呼吸声，洁净无字无背景音乐）',
        ],
        'default_model_fit': ['seedance', 'happywan', 'omni', 'veo', 'kling'],
        'budget_note': '低预算救场利器：先用 Draft/Fast 档试拍单镜补桥，避免整幕 30s 推倒重来。',
    },
}


def list_catalog(category='all'):
    """Return structured cinematic camera, phase, scale, lens, lighting, film_stock, workflows, genres, blueprints, and model catalogs."""
    cat = str(category or 'all').strip().lower()
    full = {
        'camera': CINEMATIC_CAMERA_MOVES,
        'phase': MOVEMENT_PHASES,
        'scale': SHOT_SCALES,
        'lens': LENS_PROFILES,
        'lighting': LIGHTING_PRESETS,
        'film_stock': FILM_STOCK_PRESETS,
        'optical_filter': OPTICAL_FILTER_PRESETS,
        'reference_strategies': REFERENCE_ROUTE_SPECS,
        'models': {
            'video': list(VIDEO_MODELS),
            'image': list(IMAGE_MODELS),
            'media': list(SUPPORTED_MEDIA),
            'speeds': list(SUPPORTED_SPEEDS),
            'shot_roles': list(SHOT_ROLES),
        },
        'workflows': AIGC_WORKFLOW_MODES,
        'genres': GENRE_WORKFLOW_MATRIX,
        'model_profiles': MODEL_PROFILES,
        'blueprints': CANVAS_WORKFLOW_BLUEPRINTS,
        'prompt_blueprints': PROMPT_BLUEPRINTS,
    }
    if cat == 'all':
        return {'status': 'passed', 'category': 'all', **full}
    if cat not in full:
        raise ValueError(f'Unknown catalog category: {category!r}; choose from all, {", ".join(full)}')
    return {'status': 'passed', 'category': cat, cat: full[cat]}


_MJ_ART_DIRECTOR_GENRES = frozenset((
    'theatrical_anime', 'ai_comic_drama', 'short_drama',
    'fashion_luxury', 'beauty_cosmetics', 'automotive_brand',
))


def _compact_edit_decisions(decisions, limit=4):
    try:
        import edit_decisions
        return edit_decisions.compact(decisions, limit=limit)
    except Exception:
        return []


def build_genre_action_card(
    genre,
    *,
    brief=None,
    stage='storyboard',
    shot_role=None,
    knowledge_review=None,
    embed_compact_knowledge=False,
):
    """Build a compact开工 action card surfacing hot rules, presets, blueprints, and must-read guides."""
    g, entry = _resolve_genre_entry(genre)
    if entry is None:
        return None
    wf_mode = entry['workflow_mode']
    bp_ids = list(GENRE_TO_BLUEPRINTS.get(g, ()))
    is_theatrical = (g == 'theatrical_anime')
    is_mixed_media = (g == 'mixed_media')
    uses_mj_master = (g in _MJ_ART_DIRECTOR_GENRES) or is_mixed_media
    kr = knowledge_review if knowledge_review is not None else knowledge_router.route_knowledge(
        genre=g, style_profile=entry['style_profile'], shot_role=shot_role,
        brief=brief, stage=stage, include_per_shot=False,
    )
    active_topics = list(kr.get('active_topics') or [])
    has_explicit_context = bool((brief and str(brief).strip()) or (knowledge_review is not None and not kr.get('insufficient_context')))
    has_action_topic = ('action_kinetics' in active_topics) or ('wuxia_martial' in active_topics)
    has_oner_intent = bool(brief and knowledge_router._CAMERA_ONER_CUE_RE.search(str(brief)) and ('一镜' in str(brief) or '单镜' in str(brief) or 'oner' in str(brief).lower() or 'one-take' in str(brief).lower()))

    base_must_read = (
        ['reference/mixed-media-direction', 'reference/aesthetic-thinking', 'reference/blender']
        if is_mixed_media
        else (
            ['reference/styles/anime-mix', 'reference/cinematography-lighting-filters']
            if is_theatrical
            else (
                ['reference/short-drama', 'reference/libtv-canvas-workflows']
                if g in ('short_drama', 'ai_comic_drama')
                else ['reference/aigc-production-workflows', 'reference/libtv-canvas-workflows']
            )
        )
    )
    if uses_mj_master and 'reference/midjourney' not in base_must_read:
        base_must_read.append('reference/midjourney')
    if g in ('short_drama', 'ai_comic_drama', 'theatrical_anime', 'explainer_mv_trailer', 'corporate_promo'):
        if 'reference/director-prompt-architecture' not in base_must_read:
            base_must_read.append('reference/director-prompt-architecture')
    routed_primary = [item['guide'] for item in (kr.get('primary_guides') or []) if item.get('guide')]
    must_read = list(dict.fromkeys(routed_primary + base_must_read))

    if has_action_topic:
        rec_template = 'action_physics_choreography'
    elif has_explicit_context and is_theatrical:
        rec_template = 'drama_script_supervisor'
    elif g == 'theatrical_anime':
        rec_template = 'action_physics_choreography'
    elif g in ('short_drama', 'ai_comic_drama', 'explainer_mv_trailer', 'corporate_promo'):
        rec_template = 'drama_script_supervisor'
    else:
        rec_template = 'micro_insert_bridge'

    prompt_blueprint = {
        'recommended_template': rec_template,
        'available_templates': list(PROMPT_BLUEPRINTS),
        'required_blocks': '空间基准 + 道具账本 + 参考图权限 + SPEAKER LOCK / 动作物理锁',
        'compile_command': f'openedit prompt-craft compile --model seedance-2.6 --prompt-template {rec_template}',
    }
    if has_oner_intent:
        prompt_blueprint['note'] = '当前含一镜到底意图，保持单镜连续运镜与动作因果，勿强套硬切（HARD CUT）模板。'
    blocking_breakout = '复杂室内/多机位/打戏先出俯视平面图 + 3×3 多角度拆单帧或 2–3 角度无人空景（cast_bible.environments[].angle_plates），彻底破除单机位三脚架站桩。'
    low_budget_iteration = '草稿短镜 + 微距补镜 + 局部重拍机制：先用 Draft/Fast 档试拍验走位与构图 → 过审主力段打包 20–30s 旗舰多镜 → 首条过关后用 canvas extract-voice 抽干声通过 --ref-audio 锁全片音色，用 canvas extract-frame 截尾帧补 3–5s 微距过场，仅做局部单镜外科重拍（预留 15–25% 机动额，禁整幕返工）。'
    premise_contrast_gate = '立意反差自检：开机前在 shots.json 写清 premise_contrast（核心反差/反转钩子/情绪错位），拒绝平铺直叙教科书流程。'
    film_skill_map = {
        'short_drama': '动作 / 武侠 / 短剧',
        'theatrical_anime': '打斗 / 动漫分镜',
        'ai_comic_drama': '漫剧 / 分镜',
        'product_promo': '产品 / 广告',
        'beauty_cosmetics': '产品 / 广告',
        'food_beverage': '产品 / 广告',
        'hardware_3c': '产品 / 广告',
        'automotive_brand': '产品 / 广告',
        'fashion_luxury': '产品 / 广告',
        'corporate_promo': '宣传片',
    }
    libtv_recs = kr.get('libtv_recommendations') or {}
    libtv_dual_skill = {
        'film_skill_query': libtv_recs.get('primary_query') or film_skill_map.get(g, '分镜'),
        'fallback_queries': list(libtv_recs.get('fallback_queries') or ()),
        'lighting_skill_query': '光影',
        'execution_status': 'recommended_only',
        'mode': 'autoGenerate=false（纯文本两轮评审各选 1 模板 <=1250 字，与自研 6 维主稿双线融合并本地清洗；实际扣费以平台回执为准）',
    }
    presets = {
        'style_profile': entry['style_profile'],
        'lighting': 'knk_motivated_noir' if is_theatrical else ('deakins_motivated_single' if wf_mode == 'continuity_first' else 'soft_natural'),
        'grading_preset': 'knk_motivated_noir' if is_theatrical else None,
        'shader_chain': 'wushan_hitstop_impact' if is_theatrical else None,
        'audio_master': 'streaming_aac' + (' --impact-dip <t> --sub-hit' if is_theatrical else ''),
    }
    image_pipeline = {
        'art_director': (
            'Midjourney / Niji (ego-browser 操 midjourney.com) — 定全片 Look Frame / 主角灵魂初脸 / 核心空景母版'
            if uses_mj_master
            else '按需跳过 MJ，直用 Nano Banana 3 / FLUX 出底图'
        ),
        'engineering_artist': 'Nano Banana 3 (内置/Flow) & Seedream 5.5 — 照母图拆单视角、换装局改、道具净图与 2K/4K 拆层',
        'cjk_typography': 'Qwen Image 3.0 / Seedream 5.5 — 中文密字包装/门头/屏显并 1:1 裁切核字',
    }
    rules = []
    if uses_mj_master:
        rules.append('生图职责分工：Midjourney/Niji (ego-browser 操 midjourney.com) 定审美母图（Look Frame/灵魂初脸/空景）→ Nano Banana 3/Seedream 拆单视角与局改')
    rules.extend([
        f"工作流范式：{wf_mode}；核心资产先单视角高清出图再程序横拼（禁 AI 二次重融）",
        '草稿筛戏漏斗：先用 Draft/Flash 档试拍，仅过审高光镜切旗舰/超分',
        '若已接 LibTV MCP：新片/重大重拍开工须先跑垂类导演 + 光影双 Skill 两轮独立纯文本评审（autoGenerate=false，保留回执与采纳取舍；实际扣费以回执为准）',
        '剧本容量与原速预演：开拍前先按自然原速估算全部台词与片尾预留时长，冲突时提出延长/经同意精简/双版，禁止后期擅自加速强塞',
        '场记级提示词架构：长段/多镜必写【空间基准 + 道具账本 + 参考图权限 + SPEAKER LOCK / 反轮流摆姿势物理锁】（openedit prompt-craft list --category prompt_blueprints）',
        '穷拍出大片闭环：先过立意反差自检 → 俯视/多角度空景破站桩 → Draft 试拍 + 3–5s 微距补镜 + 局部外科重拍',
        '阶段 1 资产与预算双门禁：人物/多角度空景/道具拼 assets_signoff_grid.jpg 交用户确认并报备预估费用后再批量生片',
        '视频提示词禁自带 BGM / 禁烧录字幕；断链槽位与辅助板漏声明会被生片前安检默认拦截',
    ])
    profile_card = None
    case_guidance = None
    try:
        import style_profiles
        profile_card = style_profiles.profile_action_card(entry['style_profile'], include_knowledge=False)
        case_guidance = style_profiles.get_genre_case_guidance(g)
    except (ImportError, ValueError, KeyError, AttributeError):
        profile_card = None
        case_guidance = None
    recommended_theme = profile_card.get('theme') if profile_card else None
    caption_style = profile_card.get('caption_style') if profile_card else None
    grading_preset = profile_card.get('grading_preset') if profile_card else None
    art_direction = profile_card.get('art_direction') if profile_card else None
    creative_mindset = profile_card.get('creative_mindset') if profile_card else None
    preferred_recipes = list(profile_card.get('preferred_recipes') or []) if profile_card else []
    catalog_queries = list((art_direction or {}).get('catalog_queries') or [])
    if creative_mindset and creative_mindset.get('core_rule'):
        rules.insert(0, creative_mindset['core_rule'])
    if art_direction and art_direction.get('typography'):
        rules.append(f"当代美术指导（主题 {recommended_theme}）：{art_direction['typography']}；{art_direction.get('avoid_cliches', '')}")
    rules.append(
        '独立剪辑与美术前置：组装前先逐切点规划跨场转场、独立声桥与情绪节奏（重大硬切须短段对比），'
        '叠字包装前先定 plan.art_direction（母题/色板/字体层级/留白/动效）并跑 --preview-times 实看样张，图形字幕必写显式 font=。'
    )
    ac_info = kr.get('asset_change') if isinstance(kr.get('asset_change'), dict) else None
    if ac_info and ac_info.get('detected') and not ac_info.get('advice_only'):
        rules.insert(0, f"资产变更回退门禁（回退第 {ac_info.get('rollback_stage')} 阶段）：先重做对应资产实图并反查所有同场关联镜头，获实图与预算确认后再重拍。")
    if catalog_queries:
        rules.append(f"动效/排版破保守：优先检索 452 组件库（openedit hyperframes-catalog --query \"{catalog_queries[0]}\"）而非复用老圆角蓝黑盒")
    if g in ('short_drama', 'theatrical_anime', 'cinema_trailer'):
        if has_action_topic or not (brief and str(brief).strip()):
            rules.append('现代高审美选角（去塑料≠显老胡茬/脏土）；仅有打戏/追逐时启用打戏四铁律（2–3 角度空景全空间移动 / 1×极速禁莫名慢放 / 贴身手持第三名拳手运镜 / 后期 0.6–2.2s 高密短切）')
        else:
            rules.append('现代高审美选角（去塑料≠显老胡茬/脏土），文戏保持克制微表演与光影呼吸')
    rules.extend(entry.get('anti_stiffness_rules') or [])
    compact_decs = _compact_edit_decisions(kr.get('edit_decisions'))
    embedded_kr = (
        {
            'stage': kr.get('stage'),
            'review_status': kr.get('review_status'),
            'active_topics': active_topics,
            'primary_guides': kr.get('primary_guides') or [],
            'edit_decisions': compact_decs,
            'warnings': kr.get('warnings') or [],
        }
        if embed_compact_knowledge
        else kr
    )
    preflight_card = production_preflight.public_summary(
        production_preflight.check([], meta={}, brief=brief or '')
    ) if brief else None
    card = {
        'genre': g,
        'name_zh': entry['name_zh'],
        'style_profile': entry['style_profile'],
        'recommended_theme': recommended_theme,
        'caption_style': caption_style,
        'grading_preset': grading_preset,
        'preferred_recipes': preferred_recipes,
        'art_direction': art_direction,
        'creative_mindset': creative_mindset,
        'catalog_queries': catalog_queries,
        'workflow_mode': wf_mode,
        'blueprints': bp_ids,
        'presets': presets,
        'image_pipeline': image_pipeline,
        'libtv_dual_skill': libtv_dual_skill,
        'libtv_recommendations': libtv_recs,
        'knowledge_review': embedded_kr,
        'edit_decisions': compact_decs,
        'asset_change': ac_info,
        'prompt_blueprint': prompt_blueprint,
        'blocking_breakout': blocking_breakout,
        'low_budget_iteration': low_budget_iteration,
        'premise_contrast_gate': premise_contrast_gate,
        'rules': rules[:18],
        'must_read_guides': must_read,
        'next_command': f'openedit prompt-craft lint --shots shots.json --genre {g}',
        'audit_command': 'openedit audit --plan edit-plan.json --export out.mp4 --out audit --contact-sheet --visual-qc --motion-review',
    }
    if preflight_card is not None:
        card['production_preflight'] = preflight_card
    if case_guidance is not None:
        card['case_guidance'] = case_guidance
    return card


def _safe_director_brief(
    text,
    *,
    model=None,
    submodel=None,
    medium=None,
    genre=None,
    duration=None,
    refs=None,
    is_video=None,
    has_initial_frame=False,
    has_end_frame=False,
    topics=None,
    knowledge_review=None,
    include_corpus=True,
    include_feedback=True,
):
    """Lazily call prompt_direction.director_brief; only degrade on missing module, never hide programming bugs."""
    try:
        import prompt_direction
    except ImportError as exc:
        return {
            'status': 'degraded',
            'error': f'ImportError: {exc}',
            'human_review_required': True,
        }
    return prompt_direction.director_brief(
        str(text or ''),
        model=model,
        submodel=submodel,
        medium=medium,
        genre=genre,
        duration=duration,
        refs=refs,
        is_video=is_video,
        has_initial_frame=has_initial_frame,
        has_end_frame=has_end_frame,
        topics=topics,
        knowledge_review=knowledge_review,
        include_corpus=include_corpus,
        include_feedback=include_feedback,
    )


def _build_storyboard_director_brief(
    shots_list,
    *,
    knowledge_review,
    default_model=None,
    default_submodel=None,
    default_medium=None,
    default_genre=None,
    default_is_video=None,
):
    """Build per-shot director briefs sharing a single knowledge_review (never re-runs route_knowledge)."""
    shot_dicts = [s for s in (shots_list or []) if isinstance(s, dict)]
    if not shot_dicts:
        return _safe_director_brief(
            '',
            model=default_model,
            submodel=default_submodel,
            medium=default_medium,
            genre=default_genre,
            is_video=default_is_video,
            topics=(knowledge_review or {}).get('required_topics') or (knowledge_review or {}).get('active_topics'),
            knowledge_review=knowledge_review,
            include_corpus=True,
            include_feedback=True,
        )

    shot_topic_map = {}
    for sr in ((knowledge_review or {}).get('shot_reviews') or []):
        if isinstance(sr, dict) and sr.get('id'):
            shot_topic_map[str(sr['id'])] = sr.get('required_topics') or sr.get('topics') or []

    per_shot_entries = []
    for idx, s in enumerate(shot_dicts):
        sid = str(s.get('id') or f'shot[{idx}]')
        sp = str(s.get('prompt') or '').strip()
        s_topics = shot_topic_map.get(sid) or (knowledge_review or {}).get('required_topics') or (knowledge_review or {}).get('active_topics')
        s_is_vid = s.get('is_video') if s.get('is_video') is not None else default_is_video
        sd = _safe_director_brief(
            sp,
            model=s.get('model') or default_model,
            submodel=s.get('submodel') or default_submodel,
            medium=s.get('medium') or default_medium,
            genre=s.get('genre') or default_genre,
            duration=s.get('duration'),
            refs=s.get('refs'),
            is_video=s_is_vid,
            has_initial_frame=bool(s.get('has_initial_frame') or s.get('initial_frame') or s.get('start_frame_from')),
            has_end_frame=bool(s.get('has_end_frame') or s.get('end_frame') or s.get('end_frame_from')),
            topics=s_topics,
            knowledge_review=knowledge_review,
            include_corpus=True,
            include_feedback=True,
        )
        per_shot_entries.append((sid, sd))

    if len(per_shot_entries) == 1:
        return per_shot_entries[0][1]

    return {
        'mode': 'multi_shot',
        'shot_count': len(per_shot_entries),
        'human_review_required': True,
        'knowledge_coverage': (knowledge_review or {}).get('coverage'),
        'per_shot': [{'id': sid, **sd} for sid, sd in per_shot_entries],
    }


def recommend_workflow(
    genre=None,
    shot_role=None,
    *,
    brief=None,
    stage='storyboard',
    model=None,
    submodel=None,
    medium=None,
    duration=None,
    refs=None,
    is_video=None,
    has_initial_frame=False,
    has_end_frame=False,
    project_dir=None,
):
    """Recommend AIGC workflow mode, T2V/R2V/I2V mix, models, and automatic knowledge routing by genre or brief."""
    has_genre = genre is not None and bool(str(genre).strip())
    has_brief = brief is not None and bool(str(brief).strip())
    if not has_genre and not has_brief:
        raise ValueError('Provide --genre or --brief to route workflow and knowledge')
    role_norm = None
    if shot_role is not None and str(shot_role).strip():
        role_norm = str(shot_role).strip().lower()
        if role_norm not in SHOT_ROLES:
            raise ValueError(f'Unknown shot_role {shot_role!r}; choose from {", ".join(SHOT_ROLES)}')
    resolved_project_dir = project_dir if project_dir is not None else Path.cwd()
    route_preflight = production_preflight.public_summary(
        production_preflight.check([], meta={}, brief=brief or '', duration=duration)
    )
    if not has_genre:
        kr = knowledge_router.route_knowledge(
            shot_role=role_norm, medium=medium, brief=brief, stage=stage, duration=duration, refs=refs,
            include_per_shot=False, project_dir=resolved_project_dir,
        )
        director = _safe_director_brief(
            brief or '',
            model=model,
            submodel=submodel,
            medium=medium,
            genre=None,
            duration=duration,
            refs=refs,
            is_video=is_video,
            has_initial_frame=has_initial_frame,
            has_end_frame=has_end_frame,
            topics=kr.get('required_topics') or kr.get('active_topics'),
            knowledge_review=kr,
        )
        return {
            'status': 'attention' if route_preflight['needs_review'] else 'passed',
            'needs_review': route_preflight['needs_review'],
            'warnings': list(route_preflight['warnings']),
            'production_preflight': route_preflight,
            'genre': None,
            'genre_status': 'undetermined',
            'workflow_mode': None,
            'shot_role': role_norm,
            'stage': kr['stage'],
            'edit_decisions': _compact_edit_decisions(kr.get('edit_decisions')),
            'asset_change': kr.get('asset_change'),
            **({'revision_review': kr['revision_review']} if kr.get('revision_review') else {}),
            'knowledge_review': kr,
            'director_brief': director,
            'libtv_recommendations': kr['libtv_recommendations'],
            'next_command': 'openedit prompt-craft lint --shots shots.json',
        }
    g, entry = _resolve_genre_entry(genre)
    if entry is None:
        valid = sorted(set(GENRE_WORKFLOW_MATRIX) | set(_EXTRA_GENRE_WORKFLOW_PROFILES))
        raise ValueError(f'Unknown genre {genre!r}; choose from {", ".join(valid)}')
    wf_mode = entry['workflow_mode']
    wf_info = dict(AIGC_WORKFLOW_MODES[wf_mode])
    if g in ('ai_comic_drama', 'theatrical_anime'):
        wf_info.update({
            'title_zh': '表演优先连续叙事流（导演提示词 + 分画风静图资产，按需原画/尾帧）',
            'summary': '动画与漫剧优先以自然语言导演提示词放开动作、表情与运镜，配合按画风分责的角色多视图、对应环境与必要道具静图；仅在强锚定接戏或难描述核心构图时按需追加原画/首尾帧，不默认绑定白模视频或强制同场尾帧。',
            'keyframe_policy': entry['keyframe_policy'],
            'same_scene_tail_chain': False,
        })
    role_advice = None
    if role_norm is not None:
        role_advice = entry.get('shot_role_overrides', {}).get(
            role_norm,
            f'Follow {wf_mode} default policy: {wf_info["keyframe_policy"]}',
        )
    kr = knowledge_router.route_knowledge(
        genre=g, style_profile=entry['style_profile'], shot_role=role_norm, medium=medium,
        brief=brief, stage=stage, duration=duration, refs=refs, include_per_shot=False,
        project_dir=resolved_project_dir,
    )
    director = _safe_director_brief(
        brief or entry['name_zh'],
        model=model,
        submodel=submodel,
        medium=medium,
        genre=g,
        duration=duration,
        refs=refs,
        is_video=is_video,
        has_initial_frame=has_initial_frame,
        has_end_frame=has_end_frame,
        topics=kr.get('required_topics') or kr.get('active_topics'),
        knowledge_review=kr,
    )
    return {
        'status': 'attention' if route_preflight['needs_review'] else 'passed',
        'needs_review': route_preflight['needs_review'],
        'warnings': list(route_preflight['warnings']),
        'production_preflight': route_preflight,
        'genre': g,
        'name_zh': entry['name_zh'],
        'workflow_mode': wf_mode,
        'workflow_title_zh': wf_info['title_zh'],
        'workflow_summary': wf_info['summary'],
        'same_scene_tail_chain': wf_info['same_scene_tail_chain'],
        'style_profile': entry['style_profile'],
        'mode_mix': entry['mode_mix'],
        'recommended_video_models': entry['recommended_video_models'],
        'recommended_image_models': entry['recommended_image_models'],
        'keyframe_policy': entry['keyframe_policy'],
        'director_brief': director,
        'asset_pack_checklist': {
            'character_views': '按模型分流：① Seedance 2.5/2.6、HappyWan、MAGI-2（mixed2video）支持直喂角色多视图设定板（优选「上部高清正脸 + 下部无头/弱脸全身正背」程序化无损横拼），正文必写「仅取外貌与服装，不继承分栏边框/浅灰底/棚拍平光」；② Veo/Flow Omni/Kling O3·4.5/I2V 须拆分为独立单视角（ref_<name>_front/3q/back.png）。',
            'environment_plates': '为每个核心场景准备纯净无人环境空景图（env_<scene>.png）；多机位/室内戏/打戏先出俯视平面图（top_down_plan）+ 3×3 九宫格拆单帧或 2–3 角度无人空景（cast_bible.environments[].angle_plates），彻底破除单机位站桩。',
            'prop_plates': '独立道具/产品净图（prop_<item>.png），与角色图分离绑定。',
            'keyframe_only_when': '仅在强光影名场面、精确构图特写、同场尾帧接力、密字定版或吃首尾帧的模型（如 Kling 4.5 / Veo Frames）时才先合关键帧并走 keyframe_anchored。',
        },
        'reference_routes': REFERENCE_ROUTE_SPECS,
        'anti_stiffness_rules': entry['anti_stiffness_rules'],
        'post_rescue_tools': entry['post_rescue_tools'],
        'recommended_canvas_blueprints': [
            {'id': bp_id, **CANVAS_WORKFLOW_BLUEPRINTS[bp_id]}
            for bp_id in GENRE_TO_BLUEPRINTS.get(g, ())
            if bp_id in CANVAS_WORKFLOW_BLUEPRINTS
        ],
        'action_card': build_genre_action_card(
            g, brief=brief, stage=stage, shot_role=role_norm, knowledge_review=kr,
            embed_compact_knowledge=False,
        ),
        'edit_decisions': _compact_edit_decisions(kr.get('edit_decisions')),
        'asset_change': kr.get('asset_change'),
        **({'revision_review': kr['revision_review']} if kr.get('revision_review') else {}),
        'knowledge_review': kr,
        'libtv_recommendations': kr['libtv_recommendations'],
        'shot_role': role_norm,
        'shot_role_advice': role_advice,
    }


def _pick_text(entry, *, lang, medium):
    if medium == '2d_anime':
        key = f'anime_2d_{lang}'
        if key in entry:
            return entry[key]
    if medium == '3d_animation':
        key = f'3d_safe_{lang}'
        if key in entry:
            return entry[key]
    return entry[lang]


def _compose_camera_clause(spec, *, lang, medium, model):
    move_id = spec['camera_move']
    move_info = CINEMATIC_CAMERA_MOVES[move_id]
    speed = spec['speed']
    phase = spec['phase']
    phase_info = MOVEMENT_PHASES[phase]

    move_text = _pick_text(move_info, lang=lang, medium=medium)
    phase_text = _pick_text(phase_info, lang=lang, medium=medium)
    sp_label = _SPEED_LABELS[speed][lang]

    trigger = str(spec.get('trigger') or '').strip()
    end_state = str(spec.get('end_state') or '').strip()
    camera_side = str(spec.get('camera_side') or '').strip()
    flow_direction = str(spec.get('flow_direction') or '').strip()

    parts = []
    if spec.get('scale'):
        parts.append(_pick_text(SHOT_SCALES[spec['scale']], lang=lang, medium=medium))
    if spec.get('lens'):
        parts.append(_pick_text(LENS_PROFILES[spec['lens']], lang=lang, medium=medium))

    if move_id == 'static_hold':
        core_move = move_text
        if model == 'wan':
            core_move = (
                'unmoving shot, camera remains fixed and steady'
                if lang == 'en' else '固定机位保持完全静止'
            )
    else:
        if lang == 'en':
            core_move = f'{sp_label} {move_text}'
        else:
            core_move = f'{sp_label}{move_text}'

    if trigger:
        core_move = (f'triggered by {trigger}, {core_move}' if lang == 'en' else f'由{trigger}触发，{core_move}')
    if phase != 'sync' or trigger:
        core_move = f'{core_move}; {phase_text}' if lang == 'en' else f'{core_move}，{phase_text}'
    if end_state:
        core_move = (
            f'{core_move}, settling on {end_state}' if lang == 'en'
            else f'{core_move}，最终落幅定格于{end_state}'
        )
    if camera_side:
        core_move = f'{core_move} (camera side: {camera_side})' if lang == 'en' else f'{core_move}（机位侧：{camera_side}）'
    if flow_direction:
        core_move = (
            f'{core_move} (screen flow: {flow_direction})' if lang == 'en'
            else f'{core_move}（画面运动方向：{flow_direction}）'
        )
    parts.append(core_move)

    if model == 'happywan' and str(spec.get('aspect') or '').strip() == '21:9' and spec.get('scale') in ('ecu', 'cu', 'mcu'):
        parts.append(
            'preserve generous headroom with full head and both eyes visible inside 21:9 frame'
            if lang == 'en'
            else '保持中近景构图预留充足头顶留白并完整保留头部与双眼'
        )
    return (', '.join(p for p in parts if p) if lang == 'en' else '，'.join(p for p in parts if p))


def _compose_mixed_media_clause(spec, *, lang):
    """Translate optional mixed-media direction fields into natural visual acting/framing cues without leaking internal keys or tool names."""
    prep = str(spec.get('prep_action') or '').strip()
    anchor = str(spec.get('interaction_anchor') or '').strip()
    zone = str(spec.get('contact_zone') or '').strip()
    feedback = str(spec.get('physical_feedback') or '').strip()
    motion_in = str(spec.get('motion_in') or '').strip()
    motion_out = str(spec.get('motion_out') or '').strip()
    margin = str(spec.get('clean_margin') or '').strip()
    bridge = str(spec.get('transition_bridge') or '').strip()

    if anchor and zone and zone.lower() not in anchor.lower() and anchor.lower() not in zone.lower():
        contact_desc = f'{anchor} ({zone})' if lang == 'en' else f'{anchor}的{zone}'
    else:
        contact_desc = anchor or zone

    parts = []
    if lang == 'en':
        if prep:
            parts.append(f'starting with {prep}')
        if motion_in:
            parts.append(f'entering from {motion_in}')
        if contact_desc:
            parts.append(f'aligning cleanly at {contact_desc}')
        if feedback:
            parts.append(f'showing {feedback}')
        if motion_out:
            parts.append(f'exiting toward {motion_out}')
        if bridge:
            parts.append(f'carrying momentum smoothly into {bridge}')
        if margin:
            parts.append(f'keeping {margin} uncluttered with open negative space')
        return ', '.join(parts)

    if prep:
        parts.append(f'先做{prep}起势')
    if motion_in:
        parts.append(f'从{motion_in}方向入画')
    if contact_desc:
        parts.append(f'在{contact_desc}精准对位接触')
    if feedback:
        parts.append(f'随之呈现{feedback}')
    if motion_out:
        parts.append(f'向{motion_out}方向出画')
    if bridge:
        parts.append(f'动势顺延为{bridge}')
    if margin:
        parts.append(f'画面{margin}保持干净简洁留白')
    return '，'.join(parts)


def _has_mixed_media_fields(shot):
    if not isinstance(shot, dict):
        return False
    for key in MIXED_MEDIA_SHOT_FIELDS:
        val = shot.get(key)
        if key == 'intentional_motif_repeat':
            if bool(val):
                return True
        elif val is not None and str(val).strip():
            return True
    return False


def _lint_mixed_media_shot(shot):
    """Validate optional mixed-media post-interaction readiness on a single shot."""
    if not isinstance(shot, dict) or not _has_mixed_media_fields(shot):
        return []
    warnings = []
    anchor = str(shot.get('interaction_anchor') or '').strip()
    zone = str(shot.get('contact_zone') or '').strip()
    prep = str(shot.get('prep_action') or '').strip()
    feedback = str(shot.get('physical_feedback') or '').strip()
    motion_in = str(shot.get('motion_in') or '').strip()
    motion_out = str(shot.get('motion_out') or '').strip()
    bridge = str(shot.get('transition_bridge') or '').strip()

    if anchor or zone:
        if not feedback:
            warnings.append(
                'Mixed-media interaction warning: interaction_anchor/contact_zone is set without physical_feedback '
                '(specify weight shift, recoil, gaze lock, or hair/fabric reaction to avoid floating composite look).'
            )
        if not prep:
            warnings.append(
                'Mixed-media anticipation warning: interaction_anchor/contact_zone is set without prep_action '
                '(add an anticipation beat before contact or trigger).'
            )
    elif feedback:
        warnings.append(
            'Mixed-media anchor warning: physical_feedback is set without interaction_anchor/contact_zone '
            '(specify the relative hand/foot/gaze contact zone).'
        )

    if bridge and not (motion_in or motion_out):
        warnings.append(
            'Mixed-media bridge warning: transition_bridge is set without motion_in/motion_out screen flow direction.'
        )
    return warnings


def lint_mixed_media_storyboard(shots, *, genre=None, workflow_mode=None):
    """Audit mixed-media interaction readiness and adjacent-shot diversity repetition when mixed-media metadata or genre is active."""
    shot_list = [s for s in (shots or []) if isinstance(s, dict)]
    explicit_mm_genre = _is_mixed_media_genre(genre)
    has_any_mm = explicit_mm_genre or any(_has_mixed_media_fields(s) for s in shot_list)
    if not has_any_mm:
        return {
            'active': False,
            'checked_shots': 0,
            'warnings': [],
            'diversity_repeats': [],
            'exempted_repeats': [],
        }

    warnings = []
    diversity_repeats = []
    exempted_repeats = []
    checked_shots = 0
    interactive_sids = []
    has_interactive_consequence = False

    for idx, shot in enumerate(shot_list):
        sid = str(shot.get('id') or f'shot[{idx}]')
        shot_mm = _has_mixed_media_fields(shot)
        if shot_mm:
            checked_shots += 1
            for w in _lint_mixed_media_shot(shot):
                warnings.append(f'{sid}: {w}')
        elif explicit_mm_genre and str(shot.get('shot_role') or '').strip().lower() == 'complex_vfx':
            checked_shots += 1
            warnings.append(
                f'{sid}: Mixed-media preparation warning: complex_vfx shot in mixed_media genre lacks '
                'interaction_anchor/contact_zone or clean_margin metadata.'
            )

        has_anchor = bool(
            str(shot.get('interaction_anchor') or '').strip()
            or str(shot.get('contact_zone') or '').strip()
        )
        if explicit_mm_genre and has_anchor:
            interactive_sids.append(sid)
            if any(str(shot.get(k) or '').strip() for k in _MIXED_MEDIA_CONSEQUENCE_FIELDS):
                has_interactive_consequence = True

        if idx > 0:
            prev = shot_list[idx - 1]
            prev_sid = str(prev.get('id') or f'shot[{idx - 1}]')
            exempt = bool(shot.get('intentional_motif_repeat'))
            for axis in _MIXED_MEDIA_DIVERSITY_FIELDS:
                prev_raw = str(prev.get(axis) or '').strip()
                curr_raw = str(shot.get(axis) or '').strip()
                if prev_raw and curr_raw and prev_raw.lower() == curr_raw.lower():
                    rec = {
                        'prev_shot': prev_sid,
                        'shot': sid,
                        'field': axis,
                        'value': curr_raw,
                        'exempted': exempt,
                    }
                    if exempt:
                        exempted_repeats.append(rec)
                    else:
                        diversity_repeats.append(rec)
                        warnings.append(
                            f'{sid}: Mixed-media diversity warning: adjacent shots {prev_sid} -> {sid} repeat '
                            f'{axis}="{curr_raw}". Vary the visual form or set intentional_motif_repeat=true if intentional.'
                        )

    if explicit_mm_genre and interactive_sids and not has_interactive_consequence:
        sample_ids = ', '.join(interactive_sids[:4])
        if len(interactive_sids) > 4:
            sample_ids += f' (+{len(interactive_sids) - 4})'
        warnings.append(
            f'Mixed-media consequence warning: interactive shot(s) [{sample_ids}] declare '
            'interaction_anchor/contact_zone without consequence metadata '
            '(beat_change/state_after/delete_loss/dramatic_event/narrative_beat). '
            'Pick at least one key interaction to state the visible change or next action lost '
            'if the prop is removed (pure decorative accents can be omitted).'
        )

    return {
        'active': True,
        'checked_shots': checked_shots,
        'warnings': list(dict.fromkeys(warnings)),
        'diversity_repeats': diversity_repeats,
        'exempted_repeats': exempted_repeats,
    }


def _compose_style_clause(spec, *, lang, medium):
    items = []
    if medium == '3d_animation' and not spec.get('film_stock'):
        items.append(
            'stylized 3D animated feature film look' if lang == 'en' else '风格化 3D 动画电影质感'
        )
    elif medium == '2d_anime' and not spec.get('film_stock'):
        items.append(
            '2D hand-drawn anime cel aesthetic with clean consistent line weight'
            if lang == 'en' else '2D 手绘赛璐璐动画质感，线宽统一且色指定严谨'
        )
    if spec.get('film_stock'):
        items.append(_pick_text(FILM_STOCK_PRESETS[spec['film_stock']], lang=lang, medium=medium))
    if spec.get('lighting'):
        items.append(_pick_text(LIGHTING_PRESETS[spec['lighting']], lang=lang, medium=medium))
    if spec.get('optical_filter'):
        items.append(_pick_text(OPTICAL_FILTER_PRESETS[spec['optical_filter']], lang=lang, medium=medium))
    if (
        spec.get('reference_strategy') == 'asset_modular'
        and medium == 'live_action'
        and spec.get('lighting') not in (None, 'soft_natural', 'cel_flat')
    ):
        items.append(
            'subjects inherit environmental illumination and shadows from the empty plate, discarding flat studio reference lighting'
            if lang == 'en'
            else '人物完全受环境空景主光与漫反射照明，舍弃参考图棚拍平光'
        )
    notes = str(spec.get('style_notes') or '').strip()
    if notes:
        items.append(notes)
    return (', '.join(items) if lang == 'en' else '，'.join(items))


_DIRECTOR_MODULE_KEYS = (
    'prompt_template', 'spatial_map', 'prop_ledger', 'speaker_lock',
    'reference_authority', 'combat_physics', 'story_goal', 'optics_spec',
)


def render_director_prompt_modules(spec, camera_clause, style_clause, *, lang, medium):
    """Render affirmative, model-native script-supervisor / combat-physics multi-module video prompts."""
    model = spec['model']
    tpl = str(spec.get('prompt_template') or '').strip().lower()
    refs_list = [str(r).strip() for r in (spec.get('refs') or []) if str(r).strip()]
    subject = str(spec.get('subject') or '').strip()
    action = str(spec.get('action') or '').strip()
    mm_clause = _compose_mixed_media_clause(spec, lang=lang)
    if mm_clause:
        action = (f'{action}, {mm_clause}' if lang == 'en' else f'{action}，{mm_clause}') if action else mm_clause
    env = str(spec.get('environment') or '').strip()
    dialogue = str(spec.get('dialogue') or '').strip()
    sfx = str(spec.get('sfx') or '').strip()
    ambient = str(spec.get('ambient') or '').strip()
    end_st = str(spec.get('end_state') or '').strip()
    shots_timeline = spec.get('shots_timeline') if isinstance(spec.get('shots_timeline'), list) else None

    def _quote(text_val, *, cjk_brackets=False):
        if any(q in text_val for q in ('"', '“', '「')):
            return text_val
        return f'「{text_val}」' if cjk_brackets else f'"{text_val}"'

    if model == 'seedance':
        tag_fmt = (lambda i: f'@Image{i}') if lang == 'en' else (lambda i: f'@图片{i}')
    elif model == 'happywan':
        tag_fmt = (lambda i: f'@figure{i}') if lang == 'en' else (lambda i: f'@图{i}')
    elif model == 'kling':
        tag_fmt = lambda i: f'@Element{i}'
    else:
        tag_fmt = (lambda i: f'Image {i}') if lang == 'en' else (lambda i: f'图{i}')

    ref_tags_str = (', ' if lang == 'en' else '、').join(tag_fmt(i) for i in range(1, len(refs_list) + 1))

    def _default_ref_auth():
        base_tags = f'{ref_tags_str} ' if ref_tags_str else ''
        if lang == 'en':
            return (
                f'{base_tags}each reference holds one sole authority (identity, wardrobe, or clean space); '
                'only pose, gaze, natural expression, and fabric motion change.'
            )
        return (
            f'{base_tags}每张参考素材各司单一职责，为外貌、服装与空间唯一权威；'
            '仅允许动作、姿态、视线、自然微表情与衣料运动随剧情变化。'
        )

    def _default_spatial():
        if lang == 'en':
            if tpl == 'action_physics_choreography':
                return 'Multi-zone depth progression from entry zone through corridor pillars into rear counter; left/right screen coordinates stay anchored and damage stays visible.'
            if tpl == 'micro_insert_bridge':
                return 'Close physical framing anchored to previous clip frame; exact hand-to-prop contact distance stays locked across the cut.'
            return 'Fixed left/right seating and front-mid-back depth coordinates; reversing shot angle flips screen left/right only while world positions stay fixed.'
        if tpl == 'action_physics_choreography':
            return (
                f'画左至画右纵深多战区推进：{env or "入口酒桌→中堂双柱窄道→后堂柜台"}；'
                '每个锚点固定位置，镜头换向只改画面左右，不改实际空间位置，环境破坏只增不减维持损毁态。'
            )
        if tpl == 'micro_insert_bridge':
            return f'承接前镜截帧微坐标（{env or "手部与关键物件距画面中央约0.5米"}），空间朝向与接触阴影保持连贯。'
        return (
            f'固定空间基准（{env or "画左、画中、画右各自固定站位与前景桌几分层，距主镜约1.5–2米"}）；'
            '镜头换向只改画面左右，不改实际位置。'
        )

    def _default_prop():
        if lang == 'en':
            if tpl == 'action_physics_choreography':
                return 'Strict physiological left/right weapon hand lock; single weapon persists continuously; overturned furniture and debris remain in damaged state.'
            return 'Track active prop ownership in exact hand/pocket across every timestamp; physical touch transfers momentum and keeps persistent state.'
        if tpl == 'action_physics_choreography':
            return '武器严格生理左手/右手锁定，全程单一武器稳定延续；打翻桌凳与碎裂器皿维持损毁态不复位、不消失。'
        return '关键道具全程写清持有手/口袋归属与交接时刻，接触与受力自然传递重心与表面形变，状态只随因果推进不复位。'

    def _default_speaker():
        if lang == 'en':
            return 'Only the active speaking character moves lips for each line; every other character in frame keeps a natural closed mouth.'
        return '口型锁：每句台词只有当前说话人产生口型，其余在场角色全程保持自然闭口状态，微表情异步回应。'

    def _default_combat():
        if lang == 'en':
            return (
                '1x real-time high-speed continuous exchange (zero slow-motion, first strike lands within 1 second); '
                'grounded body weight and balance recovery, non-turn-taking attacks with varied choreography, '
                'persistent injury fatigue affecting breath and stance, weapon hand lock, and dynamic speed device per cut.'
            )
        return (
            '全程1×真实极速连续攻防（开场一秒内落下首招，节奏紧促凌厉）；'
            '双方真实连续攻防、遵循体重重心物理与失衡卸力、整段招式丰富少重复；'
            '生理左手/右手武器锁定，伤势持续影响呼吸与重心，环境破坏只增不减维持损毁态，'
            '每镜配备贴身手持跟拍与动态拖影或甩镜模糊速度装置。'
        )

    def _default_story_goal():
        if lang == 'en':
            if tpl == 'action_physics_choreography':
                return f'{subject or "Two fighters"} engage in a grounded multi-zone physical exchange ending on {end_st or "decisive disarmed standoff"}.'
            if tpl == 'micro_insert_bridge':
                return f'3-5s causal micro-insert bridging {subject or "hand/prop action"} into the next cut with 0.5s emotional residue.'
            return f'{subject or "Characters"} complete a restrained dramatic exchange with clear subtext and emotional landing.'
        if tpl == 'action_physics_choreography':
            return f'{subject or "交战双方"}在连续多战区完成高密度近身攻防，最终落点定格于{end_st or "失衡控场收束"}。'
        if tpl == 'micro_insert_bridge':
            return f'3–5秒因果微距补镜：承接前镜截帧完成{subject or "手部/关键道具接触动作"}，留足0.5秒情绪余韵桥接下一镜。'
        return f'{subject or "在场角色"}通过克制微表演、停顿与潜台词完成本场情绪转折与信息落点。'

    def _default_optics():
        if medium == '2d_anime':
            return '版面占比分层明确、层间视差与固定透视消失点，切镜以硬切推进。' if lang == 'zh' else 'Layered cel framing with stable vanishing point and hard cuts.'
        if tpl == 'action_physics_choreography':
            if lang == 'en':
                return '35mm/wide-angle close kinetic handheld tracking ("camera as third fighter"), foreground pillar wipes, OTS whip-pans, and impact shake.'
            return '35mm/超广角贴身手持跟拍（摄影机当第三名拳手），借过柱前景遮挡切镜、贴脸过肩急甩与撞击真实震镜。'
        if lang == 'en':
            return f'{camera_clause}. Discrete locked FOV blocks (63°/47°/29°/18°), naturalistic 35mm live-action texture with foreground framing, calm 1–2 km/h glide, clean headroom.'
        return f'{camera_clause}。离散锁定视角（63°/47°/29°/18° FOV），35mm/50mm 实拍质感与自然前景遮挡，平滑克制运镜（约 1–2 km/h 推速），保持头顶留白与稳定轴线。'

    story_goal = str(spec.get('story_goal') or '').strip() or _default_story_goal()
    ref_auth = str(spec.get('reference_authority') or '').strip() or (
        _default_ref_auth() if (refs_list or tpl in ('drama_script_supervisor', 'action_physics_choreography', 'micro_insert_bridge')) else ''
    )
    spatial_map = str(spec.get('spatial_map') or '').strip() or _default_spatial()
    prop_ledger = str(spec.get('prop_ledger') or '').strip() or (
        _default_prop() if tpl in ('drama_script_supervisor', 'action_physics_choreography', 'micro_insert_bridge') else ''
    )
    speaker_lock = str(spec.get('speaker_lock') or '').strip() or (
        _default_speaker() if (tpl == 'drama_script_supervisor' or dialogue) else ''
    )
    combat_physics = str(spec.get('combat_physics') or '').strip() or (
        _default_combat() if tpl == 'action_physics_choreography' else ''
    )
    optics_spec = str(spec.get('optics_spec') or '').strip() or _default_optics()

    lines = []
    if lang == 'en':
        lines.append(f'[STORY GOAL] {story_goal}')
        if ref_auth:
            lines.append(f'[REFERENCE AUTHORITY] {ref_auth}')
        lines.append(f'[LOCATION MAP] {spatial_map}')
        if prop_ledger:
            lines.append(f'[PROP LEDGER] {prop_ledger}')
        if combat_physics:
            lines.append(f'[COMBAT PHYSICS] {combat_physics}')
        if speaker_lock:
            lines.append(f'[SPEAKER LOCK] {speaker_lock}')
        lines.append(f'[OPTICS & CAMERA] {optics_spec}')
        if style_clause:
            lines.append(f'[LIGHTING & TEXTURE] {style_clause}')
        else:
            lines.append('[LIGHTING & TEXTURE] Motivated directional light with crisp shadow hierarchy, natural skin texture, and clean sharp frame.')
    else:
        lines.append(f'【剧情目标】{story_goal}')
        if ref_auth:
            lines.append(f'【参考素材职责】{ref_auth}')
        lines.append(f'【空间基准】{spatial_map}')
        if prop_ledger:
            lines.append(f'【道具账本】{prop_ledger}')
        if combat_physics:
            lines.append(f'【动作物理锁】{combat_physics}')
        if speaker_lock:
            lines.append(f'【SPEAKER LOCK】{speaker_lock}')
        lines.append(f'【光学与运镜】{optics_spec}')
        if style_clause:
            lines.append(f'【光影质感】{style_clause}')
        else:
            lines.append('【光影质感】单一动机主光切出清晰明暗层次，保留真实肤质纹理与自然前景遮挡，画面锐利清晰。')

    shot_lines = []
    if shots_timeline:
        for idx, item in enumerate(shots_timeline, 1):
            if not isinstance(item, dict):
                continue
            t_rng = str(item.get('time') or f'00:{(idx-1)*4:02d}-00:{idx*4:02d}').strip()
            t_scale = str(item.get('scale') or '').strip()
            t_fov = str(item.get('fov') or '').strip()
            t_cam = str(item.get('camera') or '').strip()
            t_sub = str(item.get('subject') or subject).strip()
            t_act = str(item.get('action') or '').strip()
            t_res = str(item.get('restraint') or '').strip()
            t_pause = item.get('pause_sec')
            t_spd = str(item.get('speed_device') or '').strip()
            t_dmg = str(item.get('damage_state') or '').strip()
            t_dlg = str(item.get('dialogue') or '').strip()
            t_sfx = str(item.get('sfx') or '').strip()
            is_hard_cut = bool(item.get('hard_cut', idx < len(shots_timeline)))
            if lang == 'en':
                bits = [x for x in (t_scale, t_fov, t_cam, t_sub, t_act) if x]
                if t_res:
                    bits.append(f'restrained micro-acting: {t_res}')
                if t_pause is not None:
                    bits.append(f'hold {t_pause}s pause for emotion to land')
                if t_spd:
                    bits.append(f'speed device: {t_spd}')
                if t_dmg:
                    bits.append(f'persistent state: {t_dmg}')
                if t_dlg:
                    q = _quote(t_dlg)
                    bits.append(f'{{Dialogue: {q}}}' if model == 'seedance' else f'Dialogue: {q}')
                if t_sfx:
                    bits.append(f'<SFX: {t_sfx}>' if model == 'seedance' else f'SFX: {t_sfx}')
                cut_tail = ' HARD CUT.' if is_hard_cut else ''
                shot_lines.append(f'Shot {idx} [{t_rng}]: ' + ', '.join(bits) + '.' + cut_tail)
            else:
                bits = [x for x in (t_scale, t_fov, t_cam, t_sub, t_act) if x]
                if t_res:
                    bits.append(f'克制微表演：{t_res}')
                if t_pause is not None:
                    bits.append(f'停留{t_pause}秒让情绪落定')
                if t_spd:
                    bits.append(f'速度装置：{t_spd}')
                if t_dmg:
                    bits.append(f'状态延续：{t_dmg}')
                if t_dlg:
                    if model == 'seedance':
                        bits.append(f'{{对白：{_quote(t_dlg)}}}')
                    elif model == 'happywan':
                        bits.append(f'台词：{_quote(t_dlg, cjk_brackets=True)}')
                    else:
                        bits.append(f'台词：{_quote(t_dlg)}')
                if t_sfx:
                    bits.append(f'<音效：{t_sfx}>' if model == 'seedance' else f'音效：{t_sfx}')
                cut_tail = ' HARD CUT' if is_hard_cut else ''
                shot_lines.append(f'镜头{idx} [{t_rng}]：' + '，'.join(bits) + '。' + cut_tail)
    else:
        single_bits = [x for x in (subject, action or ('按因果推进单镜物理动作并稳固落位' if lang == 'zh' else 'executes clean causal physical beat'), end_st) if x]
        if dialogue:
            if model == 'seedance':
                single_bits.append(f'{{对白：{_quote(dialogue)}}}' if lang == 'zh' else f'{{Dialogue: {_quote(dialogue)}}}')
            elif model == 'happywan':
                single_bits.append(f'台词：{_quote(dialogue, cjk_brackets=True)}' if lang == 'zh' else f'Dialogue: {_quote(dialogue)}')
            else:
                single_bits.append(f'台词：{_quote(dialogue)}' if lang == 'zh' else f'Dialogue: {_quote(dialogue)}')
        if sfx:
            single_bits.append(f'<音效：{sfx}>' if (model == 'seedance' and lang == 'zh') else (f'<SFX: {sfx}>' if model == 'seedance' else f'SFX: {sfx}'))
        if lang == 'en':
            if tpl == 'drama_script_supervisor':
                single_bits.append('subtle eye shift, hold 0.5s pause after line')
            shot_lines.append('Shot 1 [00:00-00:05]: ' + ', '.join(single_bits) + '.')
        else:
            if tpl == 'drama_script_supervisor':
                single_bits.append('克制微表情，说完停留0.5秒让情绪落定')
            elif tpl == 'micro_insert_bridge':
                single_bits.append('保留0.5秒动作后情绪余韵')
            shot_lines.append('镜头1 [00:00-00:05]：' + '，'.join(single_bits) + '。')

    lines.append(('[SHOT LIST]\n' if lang == 'en' else '【逐镜】\n') + '\n'.join(shot_lines))

    amb_val = ambient or ('纯现场环境音、自然实景呼吸声' if lang == 'zh' else 'pure diegetic room tone and natural ambient sound')
    if model == 'veo':
        footer = (
            f'Ambient noise: {amb_val}, no background music. Clean text-free frame.'
            if lang == 'en'
            else f'Ambient noise: {amb_val}，无背景配乐。洁净无字无字幕画面。'
        )
        neg = 'subtitles, watermark, background music' if lang == 'en' else '字幕，水印，背景音乐'
    elif model == 'seedance':
        footer = (
            f'Audio timeline: {amb_val}; (zero BGM, clean text-free frame).'
            if lang == 'en'
            else f'声音时间线：{amb_val}；（无背景配乐，洁净无字无字幕画面）。'
        )
        neg = 'subtitles, text overlay, background music' if lang == 'en' else '字幕，花字，背景音乐'
    elif model == 'happywan':
        footer = (
            f'Audio: {amb_val}, zero background music, clean text-free frame.'
            if lang == 'en'
            else f'声音：{amb_val}，无背景音乐、洁净无字无字幕画面。'
        )
        neg = ''
    elif model in ('omni', 'runway', 'luma'):
        footer = (
            f'Audio: {amb_val}, pure diegetic sound, zero BGM, clean text-free frame.'
            if lang == 'en'
            else f'声音：{amb_val}，纯现场环境音（无背景音乐），洁净无字无字幕画面。'
        )
        neg = ''
    elif model == 'hailuo':
        footer = (
            f'Audio: {amb_val}, clean text-free frame. Non-diegetic music: N/A.'
            if lang == 'en'
            else f'声音：{amb_val}，洁净无字无字幕画面。非叙事性音乐：N/A。'
        )
        neg = 'Non-diegetic music: N/A' if lang == 'en' else '非叙事性音乐：N/A'
    else:
        footer = (
            f'Audio: {amb_val}, pure diegetic sound, zero BGM, clean text-free frame.'
            if lang == 'en'
            else f'声音：{amb_val}，纯现场环境音（无背景音乐），洁净无字无字幕画面。'
        )
        neg = 'subtitles, camera shake, extra limbs' if lang == 'en' else '字幕，多余肢体，画面撕裂'
    lines.append(footer)
    return '\n'.join(lines), neg


def _format_for_model(spec, camera_clause, style_clause, *, lang, medium):
    if any(spec.get(k) for k in _DIRECTOR_MODULE_KEYS):
        return render_director_prompt_modules(spec, camera_clause, style_clause, lang=lang, medium=medium)
    model = spec['model']
    subject = str(spec.get('subject') or '').strip()
    action = str(spec.get('action') or '').strip()
    mm_clause = _compose_mixed_media_clause(spec, lang=lang)
    if mm_clause:
        action = (f'{action}, {mm_clause}' if lang == 'en' else f'{action}，{mm_clause}') if action else mm_clause
    env = str(spec.get('environment') or '').strip()
    dialogue = str(spec.get('dialogue') or '').strip()
    sfx = str(spec.get('sfx') or '').strip()
    ambient = str(spec.get('ambient') or '').strip()
    has_init = bool(spec.get('has_initial_frame'))
    aspect = str(spec.get('aspect') or '').strip()
    edit_instruction = str(spec.get('edit_instruction') or '').strip()
    on_screen_text = str(spec.get('on_screen_text') or '').strip()
    shots_timeline = spec.get('shots_timeline') if isinstance(spec.get('shots_timeline'), list) else None
    single_shot = True if spec.get('single_shot') is None else bool(spec.get('single_shot'))
    char_orient = str(spec.get('character_orientation') or '').strip().lower()
    submodel = str(spec.get('submodel') or '').strip().lower()
    refs_list = [str(r).strip() for r in (spec.get('refs') or []) if str(r).strip()]

    def _quote(text_val, *, cjk_brackets=False):
        if any(q in text_val for q in ('"', '“', '「')):
            return text_val
        return f'「{text_val}」' if cjk_brackets else f'"{text_val}"'

    subj_action = (
        ' '.join(x for x in (subject, action) if x)
        if lang == 'en'
        else '，'.join(x for x in (subject, action) if x)
    )
    if has_init and not subj_action:
        subj_action = 'subject from the initial frame executes the beat cleanly' if lang == 'en' else '首帧主体按因果顺畅完成动作'

    if model == 'veo':
        segs = [f'[{camera_clause}]']
        if subj_action:
            segs.append(subj_action)
        if env:
            segs.append(env)
        if style_clause:
            segs.append(style_clause)
        if dialogue:
            quoted = _quote(dialogue)
            segs.append(f'Dialogue: {quoted}' if lang == 'en' else f'台词：{quoted}')
        if sfx:
            segs.append(f'SFX: {sfx}')
        amb_text = ambient or ('subtle room tone and natural environment sound, no background music.' if lang == 'en' else '轻柔环境底噪与实景空间声，无背景配乐。')
        if 'music' not in amb_text.lower() and '配乐' not in amb_text:
            amb_text = f'{amb_text}, no background music.' if lang == 'en' else f'{amb_text}，无背景配乐。'
        segs.append(f'Ambient noise: {amb_text}')
        prompt = (' '.join(segs) if lang == 'en' else ' '.join(segs))
        neg = 'subtitles, watermark, background music' if lang == 'en' else '字幕，水印，背景音乐'
        return prompt, neg

    if model == 'omni':
        if edit_instruction:
            if lang == 'en':
                prompt = (
                    f'Change {edit_instruction}. Keep everything else identical '
                    '(preserve subject identity, lighting direction, wardrobe, and camera motion).'
                )
            else:
                prompt = f'局部调整：{edit_instruction}。其余画面元素保持完全一致（锁定主体外貌、光影方向、服装与原有运镜轨迹）。'
            return prompt, ''
        if shots_timeline:
            blocks = []
            for idx, item in enumerate(shots_timeline, 1):
                if not isinstance(item, dict):
                    continue
                t_rng = str(item.get('time') or f'0:0{idx-1}-0:0{idx}').strip()
                t_cam = str(item.get('camera') or '').strip()
                t_sub = str(item.get('subject') or '').strip()
                t_act = str(item.get('action') or '').strip()
                t_dlg = str(item.get('dialogue') or '').strip()
                t_sfx = str(item.get('sfx') or '').strip()
                core_bits = [x for x in (t_cam, t_sub, t_act) if x]
                if t_dlg:
                    core_bits.append(f'Dialogue: {_quote(t_dlg)}' if lang == 'en' else f'台词：{_quote(t_dlg)}')
                if t_sfx:
                    core_bits.append(f'Audio: {t_sfx}' if lang == 'en' else f'音效：{t_sfx}')
                sep = ', ' if lang == 'en' else '，'
                blocks.append(f'[{t_rng}] {sep.join(core_bits)}')
            joiner = ' Hard cut. ' if lang == 'en' else ' 硬切。'
            tail_parts = [x for x in (env, style_clause) if x]
            if on_screen_text:
                tail_parts.append(f'On-screen text: "{on_screen_text}"' if lang == 'en' else f'画面文字："{on_screen_text}"')
            prompt = joiner.join(blocks)
            if tail_parts:
                prompt = f'{prompt}. ' + ('. '.join(tail_parts) if lang == 'en' else '。'.join(tail_parts))
            return prompt, ''
        prose = []
        if subj_action:
            prose.append(subj_action)
        if env:
            prose.append(env)
        cam_take = (
            f'{camera_clause}, one continuous unbroken take (no cuts)'
            if (lang == 'en' and single_shot)
            else (f'{camera_clause}，单镜头一镜到底持续拍摄（无切镜）' if single_shot else camera_clause)
        )
        prose.append(cam_take)
        if style_clause:
            prose.append(style_clause)
        audio_bits = []
        if dialogue:
            audio_bits.append(f'Dialogue: {_quote(dialogue)}' if lang == 'en' else f'台词：{_quote(dialogue)}')
        if sfx:
            audio_bits.append(sfx)
        if ambient:
            audio_bits.append(ambient)
        if audio_bits:
            if not dialogue:
                audio_bits.append('pure diegetic sound' if lang == 'en' else '纯同期环境音，无背景配乐')
            prose.append((f'Audio: {", ".join(audio_bits)}' if lang == 'en' else f'声音：{"，".join(audio_bits)}'))
        else:
            prose.append(
                'Audio: pure diegetic room tone only (no dialogue or BGM)'
                if lang == 'en'
                else '声音：纯环境同期底噪，无对白、无背景配乐'
            )
        if on_screen_text:
            prose.append(f'On-screen text: "{on_screen_text}"' if lang == 'en' else f'画面文字："{on_screen_text}"')
        prompt = ('. '.join(prose) + '.' if lang == 'en' else '。'.join(prose) + '。')
        return prompt, ''

    if model == 'seedance':
        if edit_instruction:
            if lang == 'en':
                prompt = f'Preserve untouched frames, identity, and lighting; delta edit: {edit_instruction}.'
            else:
                prompt = f'保持主体身份、光影与未改帧一致，局部精准修改：{edit_instruction}。'
            return prompt, ('subtitles, text overlay, background music' if lang == 'en' else '字幕，花字，背景音乐')
        if shots_timeline:
            ref_head = ''
            if refs_list:
                ref_tags = ', '.join(f'@Image{i}' for i in range(1, len(refs_list) + 1)) if lang == 'en' else '、'.join(f'@图片{i}' for i in range(1, len(refs_list) + 1))
                ref_head = (f'References: {ref_tags} (one dedicated role per asset). ' if lang == 'en' else f'参考映射：{ref_tags}（单素材单职责）。')
            seg_lines = []
            for idx, item in enumerate(shots_timeline, 1):
                if not isinstance(item, dict):
                    continue
                t_rng = str(item.get('time') or f'{(idx-1)*3}-{idx*3}s').strip()
                t_cam = str(item.get('camera') or '').strip()
                t_sub = str(item.get('subject') or '').strip()
                t_act = str(item.get('action') or '').strip()
                t_dlg = str(item.get('dialogue') or '').strip()
                t_sfx = str(item.get('sfx') or '').strip()
                bits = [x for x in (t_cam, t_sub, t_act) if x]
                if t_dlg:
                    bits.append(f'{{Dialogue: {_quote(t_dlg)}}}' if lang == 'en' else f'{{对白：{_quote(t_dlg)}}}')
                if t_sfx:
                    bits.append(f'<SFX: {t_sfx}>' if lang == 'en' else f'<音效：{t_sfx}>')
                seg_lines.append(f'{t_rng}: ' + (', '.join(bits) if lang == 'en' else '，'.join(bits)))
            footer = (
                f'Style & lighting: {style_clause or "coherent lighting and texture"}. Keep lighting and identity consistent across cuts; (no BGM, clean text-free frame).'
                if lang == 'en'
                else f'光影质感：{style_clause or "主光方向明确且跨切一致"}。保持光影与身份统一；（无背景配乐，无字幕）。'
            )
            prompt = ref_head + ' '.join(seg_lines) + ' ' + footer
            return prompt, ('subtitles, text overlay, background music' if lang == 'en' else '字幕，花字，背景音乐')
        end_st = str(spec.get('end_state') or '').strip()
        audio_parts = []
        if dialogue:
            audio_parts.append(f'{{Dialogue: {_quote(dialogue)}}}' if lang == 'en' else f'{{对白：{_quote(dialogue)}}}')
        if sfx:
            audio_parts.append(f'<SFX: {sfx}>' if lang == 'en' else f'<音效：{sfx}>')
        if ambient:
            audio_parts.append(ambient)
        audio_parts.append('(no BGM, clean text-free frame)' if lang == 'en' else '(无背景配乐，无字幕)')
        audio_line = (' ' if lang == 'en' else '；').join(audio_parts)
        if lang == 'en':
            items = [
                f'Initial state: {subject or "anchored starting posture"}.',
                f'Causal action: {action or "single clear physical beat"}.',
                f'Landing & environment: {end_st or env or "clean settled posture in context"}.',
                f'Camera: {camera_clause}.',
                f'Visual style: {style_clause or "coherent lighting and texture"}.',
                f'Audio timeline: {audio_line}.',
            ]
        else:
            items = [
                f'起点定格：{subject or "保持稳定起始站位与支撑关系"}；',
                f'因果动作：{action or "执行单一清晰物理交互"}；',
                f'落点与环境：{end_st or env or "在清晰空间层次中稳固落位"}；',
                f'运镜：{camera_clause}；',
                f'光影质感：{style_clause or "主光方向明确且层次分明"}；',
                f'声音时间线：{audio_line}。',
            ]
        prompt = ' '.join(items)
        neg = 'subtitles, text overlay, background music' if lang == 'en' else '字幕，花字，背景音乐'
        return prompt, neg

    if model == 'sora':
        if lang == 'en':
            prompt = (
                f'Scene Setup: {env or "grounded physical environment"}. '
                f'Subject & Action: {subj_action or "clear motivated character beat"}. '
                f'Camera Grammar: {camera_clause}. '
                f'Lighting & Audio: {style_clause or "motivated practical light"}'
                + (f'; SFX: {sfx}' if sfx else '')
                + (f'; Dialogue: {dialogue}' if dialogue else '')
                + '.'
            )
        else:
            prompt = (
                f'场景设置：{env or "物理真实且纵深清晰的环境"}。'
                f'主体与动作：{subj_action or "节奏清晰的实体动作"}。'
                f'摄影机语法：{camera_clause}。'
                f'光影与声音：{style_clause or "动机明确的主光与材质反光"}'
                + (f'；拟音：{sfx}' if sfx else '')
                + (f'；对白：{dialogue}' if dialogue else '')
                + '。'
            )
        neg = 'subtitles, watermark, background music' if lang == 'en' else '字幕，水印，背景音乐'
        return prompt, neg

    if model == 'kling':
        if submodel == 'kling_motion' or char_orient in ('video', 'image'):
            eff_orient = char_orient or 'video'
            if eff_orient == 'video':
                segs = [x for x in (subject, env, style_clause) if x]
                orient_note = (
                    'character pose, motion, and camera mirror the driving video'
                    if lang == 'en'
                    else '角色动作、朝向与运镜严格镜像驱动视频'
                )
                segs.append(orient_note)
            else:
                segs = [x for x in (camera_clause, subject, env, style_clause) if x]
                orient_note = (
                    'character orientation anchored to input image, pair with static-camera driving video'
                    if lang == 'en'
                    else '角色基础朝向锚定参考图，请配固定机位驱动视频'
                )
                segs.append(orient_note)
            if sfx or ambient:
                segs.append(' / '.join(x for x in (sfx, ambient) if x))
            prompt = (', '.join(segs) if lang == 'en' else '，'.join(segs))
            neg = 'subtitles, camera shake, extra limbs' if lang == 'en' else '字幕，多余肢体，画面撕裂'
            return prompt, neg
        if shots_timeline:
            el_head = ''
            if refs_list:
                el_tags = ', '.join(f'@Element{i}' for i in range(1, len(refs_list) + 1))
                el_head = (f'Elements: {el_tags}. ' if lang == 'en' else f'主体锚定：{el_tags}。')
            shot_parts = []
            for idx, item in enumerate(shots_timeline, 1):
                if not isinstance(item, dict):
                    continue
                t_rng = str(item.get('time') or f'{(idx-1)*3}-{idx*3}s').strip()
                t_cam = str(item.get('camera') or '').strip()
                t_sub = str(item.get('subject') or '').strip()
                t_act = str(item.get('action') or '').strip()
                t_dlg = str(item.get('dialogue') or '').strip()
                bits = [x for x in (t_cam, t_sub, t_act) if x]
                if t_dlg:
                    bits.append(f'Dialogue: {_quote(t_dlg)}' if lang == 'en' else f'台词：{_quote(t_dlg)}')
                if lang == 'en':
                    shot_parts.append(f'Shot {idx} ({t_rng}): ' + ', '.join(bits))
                else:
                    shot_parts.append(f'第{idx}个镜头 [{t_rng}]：' + '，'.join(bits))
            joiner = '. Hard cut. ' if lang == 'en' else '。硬切转场。'
            tail = (
                f'Style: {style_clause or "coherent lighting"}. Keep consistent identity across cuts.'
                if lang == 'en'
                else f'画风与光影：{style_clause or "光影一致"}。跨切镜保持角色外貌服装统一。'
            )
            prompt = el_head + joiner.join(shot_parts) + '. ' + tail
            neg = 'subtitles, camera shake, extra limbs' if lang == 'en' else '字幕，多余肢体，画面撕裂'
            return prompt, neg
        segs = [x for x in (camera_clause, subj_action, env, style_clause) if x]
        if dialogue:
            segs.append(f'Dialogue: {_quote(dialogue)}' if lang == 'en' else f'台词：{_quote(dialogue)}')
        if sfx:
            segs.append(f'SFX: {sfx}' if lang == 'en' else f'音效：{sfx}')
        prompt = (', '.join(segs) if lang == 'en' else '，'.join(segs))
        neg = 'subtitles, camera shake, extra limbs' if lang == 'en' else '字幕，多余肢体，画面撕裂'
        return prompt, neg

    if model == 'wan':
        env_layer = env or ('layered composition with distinct foreground, midground, and background depth' if lang == 'en' else '前中后三层纵深空间层次与空气微动')
        segs = [x for x in (subj_action, env_layer, camera_clause, style_clause) if x]
        prompt = (', '.join(segs) if lang == 'en' else '，'.join(segs))
        neg = 'subtitles, blurred edge, watermark' if lang == 'en' else '字幕，边缘糊边，水印'
        return prompt, neg

    if model == 'runway':
        segs = [x for x in (camera_clause, subj_action, env, style_clause) if x]
        prompt = ('. '.join(segs) if lang == 'en' else '。'.join(segs))
        return prompt, ''

    if model == 'hailuo':
        if lang == 'en':
            prompt = (
                f'Core Concept: {style_clause or "coherent visual tone"}; {camera_clause}. '
                f'Visual Progression (one continuous shot, do not cut): {subj_action or "steady action"}; {env or "clear setting"}. '
                f'Non-diegetic music: N/A.'
            )
        else:
            prompt = (
                f'核心创意：{style_clause or "统一光影质感"}；{camera_clause}。'
                f'画面过程说明（一镜到底，不要切镜）：{subj_action or "动作连贯推进"}；{env or "空间层次清晰"}。'
                f'非叙事性音乐：N/A。'
            )
        return prompt, ('非叙事性音乐：N/A' if lang == 'zh' else 'Non-diegetic music: N/A')

    if model == 'happywan':
        backbone = (
            '35mm cinema aesthetic' if medium == 'live_action'
            else ('stylized 3D animated feature film look' if medium == '3d_animation' else '2D anime theatrical layout')
        )
        if lang == 'zh':
            backbone = (
                '35mm 电影风格主干' if medium == 'live_action'
                else ('风格化 3D 动画电影质感' if medium == '3d_animation' else '2D 剧场版动画画风主干')
            )
        parts = [backbone]
        if refs_list:
            ref_tags = ', '.join(f'@figure{i}' for i in range(1, len(refs_list) + 1)) if lang == 'en' else '、'.join(f'@图{i}' for i in range(1, len(refs_list) + 1))
            parts.append(
                f'References: retain identity and outfit from {ref_tags} only'
                if lang == 'en'
                else f'参考清单：仅保留 {ref_tags} 主体身份与服装细节'
            )
        if shots_timeline:
            for idx, item in enumerate(shots_timeline, 1):
                if not isinstance(item, dict):
                    continue
                t_rng = str(item.get('time') or f'00:0{(idx-1)*5}–00:{idx*5:02d}').strip()
                t_cam = str(item.get('camera') or '').strip()
                t_sub = str(item.get('subject') or '').strip()
                t_act = str(item.get('action') or '').strip()
                t_dlg = str(item.get('dialogue') or '').strip()
                t_sfx = str(item.get('sfx') or '').strip()
                bits = [x for x in (t_cam, t_sub, t_act) if x]
                if t_dlg:
                    bits.append(f'Dialogue: {_quote(t_dlg)}' if lang == 'en' else f'台词：{_quote(t_dlg, cjk_brackets=True)}')
                if t_sfx:
                    bits.append(f'SFX: {t_sfx}' if lang == 'en' else f'环境音：{t_sfx}')
                sep = ', ' if lang == 'en' else '，'
                parts.append(f'[{t_rng}] {sep.join(bits)}')
            if style_clause:
                parts.append(style_clause)
        else:
            take_prefix = 'Continuous single take' if lang == 'en' else '一镜到底连续拍摄'
            body = ', '.join(x for x in (subj_action, env, camera_clause, style_clause) if x) if lang == 'en' else '，'.join(x for x in (subj_action, env, camera_clause, style_clause) if x)
            parts.append(f'{take_prefix}: {body}' if lang == 'en' else f'{take_prefix}：{body}')
            audio_bits = []
            if dialogue:
                audio_bits.append(f'Dialogue: {_quote(dialogue)}' if lang == 'en' else f'台词：{_quote(dialogue, cjk_brackets=True)}')
            if sfx:
                audio_bits.append(sfx)
            if ambient:
                audio_bits.append(ambient)
            if audio_bits:
                parts.append((f'Audio: {", ".join(audio_bits)}' if lang == 'en' else f'声音：{"，".join(audio_bits)}'))
        tail = 'zero background music, clean text-free frame' if lang == 'en' else '无背景音乐、无字幕'
        parts.append(tail)
        prompt = ('. '.join(x for x in parts if x) if lang == 'en' else '。'.join(x for x in parts if x))
        return prompt, ''

    if model == 'vidu':
        audio_cue = '；'.join(x for x in (dialogue, sfx, ambient) if x)
        segs = [subj_action, env, camera_clause, style_clause]
        if audio_cue:
            segs.append(f'Audio: {audio_cue}' if lang == 'en' else f'音画对白：{audio_cue}')
        prompt = (', '.join(x for x in segs if x) if lang == 'en' else '，'.join(x for x in segs if x))
        neg = 'subtitles, watermark, background music' if lang == 'en' else '字幕，水印，背景音乐'
        return prompt, neg

    if model == 'luma':
        segs = [subj_action, env, camera_clause, style_clause]
        prompt = ('. '.join(x for x in segs if x) if lang == 'en' else '。'.join(x for x in segs if x))
        return prompt, ''

    if model == 'pixverse':
        segs = [subj_action, camera_clause, env, style_clause]
        if sfx or ambient:
            segs.append(' / '.join(x for x in (sfx, ambient) if x))
        prompt = (', '.join(x for x in segs if x) if lang == 'en' else '，'.join(x for x in segs if x))
        neg = 'subtitles, watermark, flicker' if lang == 'en' else '字幕，水印，闪烁'
        return prompt, neg

    if model == 'omnihuman':
        skin_anchor = (
            'natural skin texture with subtle pores, organic breathing pauses, natural talking micro-gestures'
            if lang == 'en'
            else '真实自然肤质纹理，保留呼吸气口与自然口播微动作'
        )
        segs = [subj_action, skin_anchor, env, camera_clause, style_clause]
        if dialogue:
            segs.append(f'Speech: "{dialogue}"' if lang == 'en' else f'口播台词：「{dialogue}」')
        prompt = (', '.join(x for x in segs if x) if lang == 'en' else '，'.join(x for x in segs if x))
        neg = 'plastic airbrushed skin, subtitles, watermark' if lang == 'en' else '塑料磨皮感，字幕，水印'
        return prompt, neg

    if model == 'qwen_image':
        segs = [subj_action, env, camera_clause, style_clause]
        prompt = ('. '.join(x for x in segs if x) if lang == 'en' else '。'.join(x for x in segs if x))
        neg = 'garbled text, misspelled typography, watermark' if lang == 'en' else '错别字，乱码排版，水印'
        return prompt, neg

    if model == 'flux':
        segs = [x for x in (subj_action, camera_clause, env, style_clause) if x]
        prompt = ('. '.join(segs) if lang == 'en' else '。'.join(segs))
        return prompt, ''

    if model == 'midjourney':
        segs = [x for x in (subj_action, env, style_clause, camera_clause) if x]
        prompt = (', '.join(segs) if lang == 'en' else '，'.join(segs))
        flags = []
        sub = str(spec.get('submodel') or '').strip().lower()
        sub_is_niji = sub in ('niji', 'niji6', 'niji7', 'niji8')
        if aspect and '--ar ' not in prompt:
            flags.append(f'--ar {aspect}')
        if '--niji' not in prompt and '--v ' not in prompt:
            if sub_is_niji:
                niji_ver = sub[4:] if len(sub) > 4 else '6'
                flags.append(f'--niji {niji_ver}')
            elif medium == '2d_anime':
                flags.append('--niji 6')
        if '--raw' not in prompt and '--style raw' not in prompt:
            if spec.get('mj_raw') is True or (
                spec.get('mj_raw') is not False and medium != '2d_anime' and not sub_is_niji
            ):
                flags.append('--raw')
        for flag_name, spec_key in (
            ('--sref', 'sref'),
            ('--sw', 'sw'),
            ('--oref', 'oref'),
            ('--ow', 'ow'),
            ('--stylize', 'stylize'),
            ('--no', 'no_terms'),
        ):
            val = spec.get(spec_key)
            if val is not None and str(val).strip() and f'{flag_name} ' not in prompt:
                flags.append(f'{flag_name} {str(val).strip()}')
        if flags:
            prompt = f'{prompt} {" ".join(flags)}'.strip()
        return prompt, ''

    # gpt_image, seedream, nano3
    segs = [x for x in (subj_action, env, camera_clause, style_clause) if x]
    prompt = ('. '.join(segs) if lang == 'en' else '，'.join(segs))
    neg = 'text watermark, extra limbs' if lang == 'en' else '文字水印，多余肢体'
    return prompt, neg


def _normalize_shot_spec(raw):
    if not isinstance(raw, dict):
        raise ValueError('Shot spec must be a JSON object')
    model_raw = str(raw.get('model') or 'veo').strip().lower()
    submodel = str(raw.get('submodel') or '').strip().lower() or None
    if model_raw in MODEL_ALIASES:
        model, alias_sub = MODEL_ALIASES[model_raw]
        if not submodel and alias_sub:
            submodel = alias_sub
    else:
        model = model_raw
    if model not in SUPPORTED_MODELS:
        raise ValueError(f'Unknown model {model_raw!r}; choose from {", ".join(SUPPORTED_MODELS)}')
    medium = str(raw.get('medium') or 'live_action').strip().lower()
    if medium not in SUPPORTED_MEDIA:
        raise ValueError(f'Unknown medium {medium!r}; choose from {", ".join(SUPPORTED_MEDIA)}')
    lang = str(raw.get('lang') or 'zh').strip().lower()
    if lang not in ('zh', 'en'):
        raise ValueError(f'Unknown lang {lang!r}; choose from zh, en')

    camera_move = str(raw.get('camera_move') or 'static_hold').strip().lower()
    if camera_move not in CINEMATIC_CAMERA_MOVES:
        raise ValueError(f'Unknown camera_move {camera_move!r}; choose from {", ".join(sorted(CINEMATIC_CAMERA_MOVES))}')

    phase = str(raw.get('phase') or 'sync').strip().lower()
    if phase not in MOVEMENT_PHASES:
        raise ValueError(f'Unknown phase {phase!r}; choose from {", ".join(MOVEMENT_PHASES)}')

    speed = raw.get('speed')
    if speed is None or not str(speed).strip():
        speed = CINEMATIC_CAMERA_MOVES[camera_move]['default_speed']
    else:
        speed = str(speed).strip().lower()
        if speed not in SUPPORTED_SPEEDS:
            raise ValueError(f'Unknown speed {speed!r}; choose from {", ".join(SUPPORTED_SPEEDS)}')

    scale = raw.get('scale')
    if scale is not None and str(scale).strip():
        scale = str(scale).strip().lower()
        if scale not in SHOT_SCALES:
            raise ValueError(f'Unknown scale {scale!r}; choose from {", ".join(SHOT_SCALES)}')
    else:
        scale = None

    lens = raw.get('lens')
    if lens is not None and str(lens).strip():
        lens = str(lens).strip().lower()
        if lens not in LENS_PROFILES:
            raise ValueError(f'Unknown lens {lens!r}; choose from {", ".join(LENS_PROFILES)}')
    else:
        lens = None

    lighting = raw.get('lighting')
    if lighting is not None and str(lighting).strip():
        lighting = str(lighting).strip().lower()
        if lighting not in LIGHTING_PRESETS:
            raise ValueError(f'Unknown lighting {lighting!r}; choose from {", ".join(LIGHTING_PRESETS)}')
    else:
        lighting = None

    film_stock = raw.get('film_stock')
    if film_stock is not None and str(film_stock).strip():
        film_stock = str(film_stock).strip().lower()
        if film_stock not in FILM_STOCK_PRESETS:
            raise ValueError(f'Unknown film_stock {film_stock!r}; choose from {", ".join(FILM_STOCK_PRESETS)}')
    else:
        film_stock = None

    optical_filter = raw.get('optical_filter')
    if optical_filter is not None and str(optical_filter).strip():
        optical_filter = str(optical_filter).strip().lower()
        if optical_filter not in OPTICAL_FILTER_PRESETS:
            raise ValueError(f'Unknown optical_filter {optical_filter!r}; choose from {", ".join(OPTICAL_FILTER_PRESETS)}')
    else:
        optical_filter = None

    reference_strategy = raw.get('reference_strategy')
    if reference_strategy is not None and str(reference_strategy).strip():
        reference_strategy = str(reference_strategy).strip().lower()
        if reference_strategy not in prompt_guard.REFERENCE_STRATEGIES:
            raise ValueError(
                f'Unknown reference_strategy {reference_strategy!r}; '
                f'choose from {", ".join(prompt_guard.REFERENCE_STRATEGIES)}'
            )
    else:
        reference_strategy = None

    prompt_template = raw.get('prompt_template')
    if prompt_template is not None and str(prompt_template).strip():
        prompt_template = str(prompt_template).strip().lower()
        if prompt_template not in PROMPT_BLUEPRINTS:
            raise ValueError(
                f'Unknown prompt_template {prompt_template!r}; '
                f'choose from {", ".join(PROMPT_BLUEPRINTS)}'
            )
    else:
        prompt_template = None

    mm_norm = {}
    for key in MIXED_MEDIA_SHOT_FIELDS:
        if key == 'intentional_motif_repeat':
            if key in raw:
                mm_norm[key] = bool(raw.get(key))
        elif raw.get(key) is not None and str(raw.get(key)).strip():
            mm_norm[key] = str(raw.get(key)).strip()

    return {
        **raw,
        **mm_norm,
        'model': model,
        'submodel': submodel,
        'medium': medium,
        'lang': lang,
        'camera_move': camera_move,
        'phase': phase,
        'speed': speed,
        'scale': scale,
        'lens': lens,
        'lighting': lighting,
        'film_stock': film_stock,
        'optical_filter': optical_filter,
        'reference_strategy': reference_strategy,
        'prompt_template': prompt_template,
        'back_to_front_reveal': bool(raw.get('back_to_front_reveal')),
    }


def compile_shot_prompt(spec, *, _batch=False):
    """Compile a structured cinematic shot dictionary into a model-native AI prompt and run hygiene lint."""
    norm = _normalize_shot_spec(spec)
    model = norm['model']
    medium = norm['medium']
    lang = norm['lang']
    is_video = model in VIDEO_MODELS

    camera_clause = _compose_camera_clause(norm, lang=lang, medium=medium, model=model)
    style_clause = _compose_style_clause(norm, lang=lang, medium=medium)
    prompt_text, negative_prompt = _format_for_model(norm, camera_clause, style_clause, lang=lang, medium=medium)

    move_info = CINEMATIC_CAMERA_MOVES[norm['camera_move']]
    is_delta_edit = bool(str(norm.get('edit_instruction') or '').strip())
    char_orient_norm = str(norm.get('character_orientation') or '').strip().lower()
    is_video_mirror_motion = (
        model == 'kling'
        and (norm.get('submodel') == 'kling_motion' or char_orient_norm == 'video')
        and char_orient_norm != 'image'
    )
    warnings = prompt_guard.lint_prompt(
        prompt_text,
        refs=norm.get('refs'),
        is_video=is_video,
        model=model,
        medium=medium,
        duration=norm.get('duration'),
        aspect=norm.get('aspect'),
        has_initial_frame=bool(norm.get('has_initial_frame') or norm.get('start_frame_from') or norm.get('initial_frame')),
        has_end_frame=bool(norm.get('has_end_frame') or norm.get('end_frame') or norm.get('end_frame_from')),
        submodel=norm.get('submodel'),
        strict_camera=not (is_delta_edit or is_video_mirror_motion),
        ref_strategy=norm.get('reference_strategy'),
        back_to_front_reveal=norm.get('back_to_front_reveal'),
    )
    mm_shot_warnings = _lint_mixed_media_shot(norm)
    if mm_shot_warnings:
        warnings = list(dict.fromkeys(list(warnings) + mm_shot_warnings))
    raw_model_spec = spec.get('model') if isinstance(spec, dict) else None
    opt_analysis = prompt_optimizer.analyze_prompt(
        prompt_text,
        model=raw_model_spec or model,
        submodel=norm.get('submodel'),
        medium=medium,
        genre=spec.get('genre') if isinstance(spec, dict) else None,
        duration=norm.get('duration'),
        aspect=norm.get('aspect'),
        is_video=is_video,
        refs=norm.get('refs'),
        has_initial_frame=bool(norm.get('has_initial_frame') or norm.get('start_frame_from') or norm.get('initial_frame')),
        has_end_frame=bool(norm.get('has_end_frame') or norm.get('end_frame') or norm.get('end_frame_from')),
    )
    opt_summary = prompt_optimizer.summarize_optimization_for_embed(opt_analysis)
    if opt_analysis.get('warnings'):
        warnings = list(dict.fromkeys(list(warnings) + list(opt_analysis['warnings'])))
    kr = None
    if not _batch:
        raw_non_dlg, _ = knowledge_router._extract_shot_texts(spec if isinstance(spec, dict) else {})
        raw_shot_eval = knowledge_router._extract_shot_text(spec if isinstance(spec, dict) else {})
        kr = knowledge_router.route_knowledge(
            genre=spec.get('genre') if isinstance(spec, dict) else None,
            shot_role=spec.get('shot_role') if isinstance(spec, dict) else None,
            medium=medium,
            prompt=raw_shot_eval or prompt_text,
            decision_prompt=raw_non_dlg,
            duration=norm.get('duration'),
            refs=norm.get('refs'),
            stage='prompt',
            include_per_shot=False,
        )
        if kr.get('warnings'):
            warnings = list(dict.fromkeys(list(warnings) + list(kr['warnings'])))
    errors = []

    out = {
        'status': 'failed' if errors else 'passed',
        'model': model,
        'model_status': MODEL_PROFILES.get(model, {}).get('status', 'active'),
        'medium': medium,
        'lang': lang,
        'is_video': is_video,
        'reference_strategy': norm.get('reference_strategy'),
        'prompt': prompt_text,
        'negative_prompt': negative_prompt,
        'camera_spec': {
            'camera_move': norm['camera_move'],
            'speed': norm['speed'],
            'phase': norm['phase'],
            'scale': norm['scale'],
            'lens': norm['lens'],
            'ai_risk': move_info['ai_risk'],
            'post_fallback': move_info['post_fallback'],
        },
        'warnings': warnings,
        'errors': errors,
    }
    if kr is not None:
        out['knowledge_review'] = kr
        out['director_brief'] = _safe_director_brief(
            prompt_text,
            model=raw_model_spec or model,
            submodel=norm.get('submodel'),
            medium=medium,
            genre=spec.get('genre') if isinstance(spec, dict) else None,
            duration=norm.get('duration'),
            refs=norm.get('refs'),
            is_video=is_video,
            has_initial_frame=bool(norm.get('has_initial_frame') or norm.get('start_frame_from') or norm.get('initial_frame')),
            has_end_frame=bool(norm.get('has_end_frame') or norm.get('end_frame') or norm.get('end_frame_from')),
            topics=kr.get('required_topics') or kr.get('active_topics'),
            knowledge_review=kr,
            include_corpus=True,
            include_feedback=True,
        )
    out['prompt_optimization'] = opt_summary
    if _has_mixed_media_fields(norm):
        out['mixed_media_spec'] = {k: norm[k] for k in MIXED_MEDIA_SHOT_FIELDS if k in norm}
    if is_video:
        out['richness'] = prompt_guard.score_video_prompt_richness(prompt_text, medium=medium)
    return out


def compile_storyboard(
    shots,
    cast_bible=None,
    defaults=None,
    *,
    workflow_mode=None,
    genre=None,
    quick=False,
    board_meta=None,
    project_dir=None,
):
    """Compile a storyboard shot list and run workflow-aware cast-bible + blocking + prompt validation."""
    if not isinstance(shots, list):
        raise ValueError('shots must be a list of shot objects')
    base = dict(defaults or {})
    compiled_shots = []
    board_shots = []
    all_warnings = []

    raw_merged_shots = []
    for idx, raw in enumerate(shots):
        if not isinstance(raw, dict):
            raise ValueError(f'shot[{idx}] must be an object')
        merged = {**base, **raw}
        sid = str(merged.get('id') or f'shot[{idx}]')
        raw_merged_shots.append({**merged, 'id': sid})
        compiled = compile_shot_prompt(merged, _batch=True)
        compiled_shots.append({'id': sid, **compiled})
        board_shots.append({
            **merged,
            'id': sid,
            'prompt': compiled['prompt'],
        })
        for w in compiled['warnings']:
            all_warnings.append(f'{sid}: {w}')

    guard_genre, guard_wf = _guard_genre_and_workflow(genre, workflow_mode)
    board_res = prompt_guard.validate_cast_and_blocking(
        cast_bible or {},
        board_shots,
        valid_camera_moves=CINEMATIC_CAMERA_MOVES,
        workflow_mode=guard_wf,
        genre=guard_genre,
        strict_richness=not quick,
        viral_discipline=not quick,
    )
    preflight_res = production_preflight.check(raw_merged_shots, board_meta, base_dir=project_dir)
    preflight_pub = production_preflight.public_summary(preflight_res)
    triad_res = None
    if not quick:
        triad_res = prompt_guard.audit_triad_storyboard(
            board_shots, genre=guard_genre, workflow_mode=board_res.get('workflow_mode') or guard_wf,
            board_meta=board_meta, base_dir=project_dir,
        )
    mm_res = lint_mixed_media_storyboard(
        board_shots, genre=genre, workflow_mode=board_res.get('workflow_mode') or guard_wf,
    )
    import asset_change as _ac
    redesign_res = _ac.check_storyboard_asset_redesign(
        raw_merged_shots, board_meta=board_meta, cast_bible=cast_bible, base_dir=project_dir,
    )
    kr = knowledge_router.route_knowledge(
        genre=genre,
        medium=base.get('medium'),
        shots=raw_merged_shots,
        stage='storyboard',
        project_dir=project_dir,
    )
    merged_warnings = list(dict.fromkeys(
        all_warnings
        + list(board_res['warnings'])
        + (list(triad_res['warnings']) if triad_res is not None else [])
        + list(preflight_pub['warnings'])
        + list(mm_res['warnings'])
        + list(redesign_res['warnings'])
        + list(kr.get('warnings') or [])
    ))
    merged_errors = list(dict.fromkeys(list(board_res['errors']) + list(redesign_res['errors'])))
    board_director = _build_storyboard_director_brief(
        board_shots,
        knowledge_review=kr,
        default_model=base.get('model'),
        default_submodel=base.get('submodel'),
        default_medium=base.get('medium'),
        default_genre=genre,
        default_is_video=None,
    )
    if isinstance(board_director, dict) and board_director.get('mode') == 'multi_shot':
        by_sid = {item['id']: item for item in (board_director.get('per_shot') or []) if isinstance(item, dict)}
        for c_item in compiled_shots:
            if c_item['id'] in by_sid:
                c_item['director_brief'] = by_sid[c_item['id']]
    elif len(compiled_shots) == 1:
        compiled_shots[0]['director_brief'] = board_director
    comp_status = 'failed' if merged_errors else (
        'attention' if (board_res['status'] != 'passed' or preflight_pub['needs_review']) else 'passed'
    )
    out = {
        'status': comp_status,
        'needs_review': bool(preflight_pub['needs_review']),
        'workflow_mode': board_res.get('workflow_mode'),
        'shots': compiled_shots,
        'cast_blocking': board_res,
        'production_preflight': preflight_pub,
        'asset_redesign_audit': redesign_res,
        'knowledge_review': kr,
        'director_brief': board_director,
        'prompt_optimization': {
            'per_shot': [
                {'id': item['id'], **(item.get('prompt_optimization') or {})}
                for item in compiled_shots
            ],
        },
        'errors': merged_errors,
        'warnings': merged_warnings,
    }
    if triad_res is not None:
        out['triad_audit'] = triad_res
    if mm_res['active']:
        out['mixed_media_audit'] = mm_res
    if genre:
        card = build_genre_action_card(genre, knowledge_review=kr, embed_compact_knowledge=True)
        if card is not None:
            out['action_card'] = card
    return out


def _write_new_json(out_path, payload):
    target = Path(out_path).expanduser().resolve()
    if target.exists():
        raise FileExistsError(f'Output file already exists; choose a new --out path: {target}')
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            'w', encoding='utf-8', dir=target.parent, prefix='.prompt-craft-', suffix='.tmp', delete=False
        ) as handle:
            tmp_path = Path(handle.name)
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        tmp_path.replace(target)
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
    return str(target)


def cmd_list(args):
    return list_catalog(getattr(args, 'category', 'all'))


def cmd_route(args):
    is_vid_flag = True if getattr(args, 'is_video', False) else None
    return recommend_workflow(
        getattr(args, 'genre', None),
        shot_role=getattr(args, 'shot_role', None),
        brief=getattr(args, 'brief', None),
        stage=getattr(args, 'stage', None) or 'storyboard',
        model=getattr(args, 'model', None),
        submodel=getattr(args, 'submodel', None),
        medium=getattr(args, 'medium', None),
        duration=getattr(args, 'duration', None),
        refs=list(getattr(args, 'ref', None) or []) or None,
        is_video=is_vid_flag,
        has_initial_frame=bool(getattr(args, 'has_initial_frame', False)),
        has_end_frame=bool(getattr(args, 'has_end_frame', False)),
        project_dir=getattr(args, 'project_dir', None),
    )


def cmd_compile(args):
    defaults = {
        k: getattr(args, k)
        for k in ('model', 'submodel', 'medium', 'lang', 'scale', 'lens', 'camera_move', 'speed', 'phase',
                  'trigger', 'end_state', 'subject', 'action', 'environment', 'lighting',
                  'film_stock', 'optical_filter', 'reference_strategy', 'prompt_template',
                  'spatial_map', 'prop_ledger', 'speaker_lock', 'reference_authority', 'combat_physics',
                  'dialogue', 'sfx', 'ambient', 'duration', 'aspect',
                  'camera_side', 'flow_direction', 'style_notes', 'edit_instruction',
                  'on_screen_text', 'character_orientation',
                  'prep_action', 'interaction_anchor', 'contact_zone', 'physical_feedback',
                  'motion_in', 'motion_out', 'clean_margin', 'transition_bridge',
                  'collage_form', 'composition_mode', 'camera_motion_family')
        if getattr(args, k, None) is not None
    }
    if getattr(args, 'intentional_motif_repeat', False):
        defaults['intentional_motif_repeat'] = True
    if getattr(args, 'back_to_front_reveal', False):
        defaults['back_to_front_reveal'] = True
    if getattr(args, 'has_initial_frame', False):
        defaults['has_initial_frame'] = True
    if getattr(args, 'has_end_frame', False):
        defaults['has_end_frame'] = True
    if getattr(args, 'ref', None):
        defaults['refs'] = list(args.ref)

    if getattr(args, 'shots', None):
        payload = editor.read_json(args.shots)
        shots_list = payload.get('shots', payload) if isinstance(payload, dict) else payload
        wf_mode = getattr(args, 'workflow_mode', None) or (payload.get('workflow_mode') if isinstance(payload, dict) else None)
        genre = getattr(args, 'genre', None) or (payload.get('genre') if isinstance(payload, dict) else None)
        bible = (
            editor.read_json(args.cast_bible)
            if getattr(args, 'cast_bible', None)
            else (payload.get('cast_bible') if isinstance(payload, dict) and isinstance(payload.get('cast_bible'), dict) else {})
        )
        result = compile_storyboard(
            shots_list, cast_bible=bible, defaults=defaults,
            workflow_mode=wf_mode, genre=genre, quick=bool(getattr(args, 'quick', False)),
            board_meta=payload if isinstance(payload, dict) else None,
            project_dir=Path(args.shots).resolve().parent,
        )
    else:
        if getattr(args, 'genre', None):
            defaults['genre'] = args.genre
        result = compile_shot_prompt(defaults)

    if getattr(args, 'out', None):
        out_written = _write_new_json(args.out, result)
        result = {**result, 'output': out_written}
    return result


def scaffold_paper_edit(
    shots,
    *,
    genre=None,
    workflow_mode=None,
    title=None,
    viral_gate=False,
    board_meta=None,
    knowledge_review=None,
    project_dir=None,
):
    """Build an openedit.paper_edit.v1 pre-shoot timeline skeleton with handles, triad audit, and low-budget iteration protocol."""
    shot_list = [s for s in (shots or []) if isinstance(s, dict)]
    guard_genre, guard_wf = _guard_genre_and_workflow(genre, workflow_mode)
    triad = prompt_guard.audit_triad_storyboard(
        shot_list, genre=guard_genre, workflow_mode=guard_wf, viral_gate=viral_gate,
        board_meta=board_meta, base_dir=project_dir,
    )
    preflight_pub = triad.get('production_preflight') or production_preflight.public_summary(
        production_preflight.check(shot_list, board_meta, base_dir=project_dir)
    )
    timeline_beats = []
    recommended_micro_inserts = []
    cursor = 0.0
    prev_entry = None
    for idx, s in enumerate(shot_list):
        sid = str(s.get('id') or f'shot[{idx}]')
        dur_raw = s.get('duration')
        dur = float(dur_raw) if isinstance(dur_raw, (int, float)) and not isinstance(dur_raw, bool) and float(dur_raw) > 0 else None
        hs_raw = s.get('handles_sec')
        handles = float(hs_raw) if isinstance(hs_raw, (int, float)) and not isinstance(hs_raw, bool) and float(hs_raw) >= 0 else 1.0
        start_sec = round(cursor, 2)
        end_sec = round(cursor + dur, 2) if dur is not None else None
        rec_gen = round(dur + handles * 2.0, 2) if dur is not None else None
        if dur is not None:
            cursor += dur
        if dur is not None and dur <= 5.0:
            prod_tier = 'micro_insert_3_5s'
        elif dur is not None and dur >= 12.0:
            prod_tier = 'draft_then_flagship_multishot'
        else:
            prod_tier = 'draft_probe_to_flagship'
        if prev_entry is not None and prev_entry[1] is not None and dur is not None:
            if prev_entry[1] >= 8.0 and dur >= 8.0:
                recommended_micro_inserts.append({
                    'between': [prev_entry[0], sid],
                    'suggested_duration_sec': 3.5,
                    'template': 'micro_insert_bridge',
                    'reason': 'Both adjacent shots are >=8.0s; insert a 3-5s causal hand/prop/eyes close-up bridge from extracted tail frame.',
                })
        prev_entry = (sid, dur)
        beat_item = {
            'id': sid,
            'start_sec': start_sec,
            'end_sec': end_sec,
            'duration_sec': dur,
            'handles_sec': handles,
            'recommended_gen_duration_sec': rec_gen,
            'production_tier': prod_tier,
            'scale': prompt_guard._extract_shot_scale(s),
            'camera_move': s.get('camera_move'),
            'beat_change': s.get('beat_change') or s.get('narrative_beat'),
            'emotion_level': s.get('emotion_level'),
            'entry_bridge': s.get('entry_bridge'),
            'cut_motivation': s.get('cut_motivation'),
            'audio_bridge': s.get('audio_bridge'),
            'exit_residue_sec': s.get('exit_residue_sec', 0.5),
        }
        for carry_k in (
            'scene_id', 'role', 'dialogue', 'vo', 'required_speech', 'speech_duration_sec', 'voice_source',
            'action_beat', 'on_screen_cue', 'voice_direction',
            'bridge_track', 'transition', 'asset_nodes', 'environment_id', 'cast',
            'prop_ids', 'asset_change', 'replaces_assets',
            'refs', 'generation_mode', 'reference_strategy',
            'script', 'action', 'act', 'narrative_beat', 'subject', 'trigger', 'end_state', 'prompt',
        ):
            if s.get(carry_k) is not None:
                val = s[carry_k]
                if carry_k == 'refs' and project_dir is not None and isinstance(val, list):
                    import asset_change as _ac_pe
                    val, _ = _ac_pe.resolve_board_relative_paths(refs=val, base_dir=project_dir)
                beat_item[carry_k] = val
        timeline_beats.append(beat_item)
    micro_insert_slots = [b['id'] for b in timeline_beats if b['production_tier'] == 'micro_insert_3_5s']
    if (
        isinstance(knowledge_review, dict)
        and len(knowledge_review.get('shot_reviews') or []) == len(shot_list)
    ):
        kr = knowledge_review
    else:
        kr = knowledge_router.route_knowledge(
            genre=genre, shots=shot_list, stage='storyboard', project_dir=project_dir,
        )
    shot_reviews = kr.get('shot_reviews') or []
    for idx, beat in enumerate(timeline_beats):
        sr_decs = shot_reviews[idx].get('edit_decisions') if idx < len(shot_reviews) else []
        beat['edit_decisions'] = _compact_edit_decisions(sr_decs, limit=2)
    pe_out = {
        'schema': 'openedit.paper_edit.v1',
        'title': title or '',
        'genre': genre,
        'workflow_mode': workflow_mode,
        'summary': {
            'total_shots': triad['metrics']['total_shots'],
            'total_planned_sec': triad['metrics']['total_planned_sec'],
            'paper_asl': triad['metrics']['paper_asl'],
            'paper_cv': triad['metrics']['paper_cv'],
            'triad_status': triad['status'],
        },
        'iteration_protocol': {
            'draft_probe_first': True,
            'micro_insert_slots': micro_insert_slots,
            'targeted_reshoot_budget': '15%-25%',
            'recommended_micro_inserts': recommended_micro_inserts,
        },
        'timeline_beats': timeline_beats,
        'triad_audit': triad,
        'production_preflight': preflight_pub,
        'needs_review': bool(preflight_pub.get('needs_review')),
        'knowledge_review': kr,
    }
    if isinstance(board_meta, dict):
        if isinstance(board_meta.get('art_direction'), dict):
            pe_out['art_direction'] = board_meta['art_direction']
        if isinstance(board_meta.get('cast_bible'), dict):
            if project_dir is not None:
                import asset_change as _ac_pe
                _, res_b = _ac_pe.resolve_board_relative_paths(cast_bible=board_meta['cast_bible'], base_dir=project_dir)
                pe_out['cast_bible'] = res_b
            else:
                pe_out['cast_bible'] = board_meta['cast_bible']
        for meta_k in ('episode', 'asset_change', 'redesign_scope', 'director_intent'):
            if board_meta.get(meta_k) is not None:
                pe_out[meta_k] = board_meta[meta_k]
        if board_meta.get('revision_checks') is not None:
            import revision_review as _rr_pe
            pe_out['revision_checks'] = _rr_pe.validate_revision_checks(
                board_meta['revision_checks'], 'board.revision_checks',
            )
        portable_meta = production_preflight.extract_portable_board_meta(board_meta, project_dir)
        for p_k, p_v in portable_meta.items():
            if p_k not in pe_out or p_k == 'libtv_reviews':
                pe_out[p_k] = p_v
    return pe_out


def cmd_lint(args):
    refs = list(getattr(args, 'ref', None) or [])
    prompt_text = getattr(args, 'prompt', None)
    quick = bool(getattr(args, 'quick', False))
    has_shots = bool(getattr(args, 'shots', None))
    strict_richness = bool(getattr(args, 'strict_richness', False)) or (has_shots and not quick)
    viral_discipline = bool(getattr(args, 'viral_discipline', False)) or (has_shots and not quick)
    viral_gate = bool(getattr(args, 'viral_gate', False))
    triad_gate = bool(getattr(args, 'triad_gate', False)) or (has_shots and not quick)
    paper_edit_out = getattr(args, 'paper_edit_out', None)
    is_video = bool(getattr(args, 'is_video', False))
    model_name = getattr(args, 'model', None)
    medium_name = getattr(args, 'medium', None)
    prompt_warnings = (
        prompt_guard.lint_prompt(
            prompt_text,
            refs=refs,
            is_video=is_video,
            model=model_name,
            medium=medium_name,
            duration=getattr(args, 'duration', None),
            aspect=getattr(args, 'aspect', None),
            has_initial_frame=bool(getattr(args, 'has_initial_frame', False)),
            has_end_frame=bool(getattr(args, 'has_end_frame', False)),
            submodel=getattr(args, 'submodel', None),
            strict_camera=bool(getattr(args, 'strict_camera', False)),
            strict_richness=strict_richness,
            viral_discipline=viral_discipline,
            ref_strategy=getattr(args, 'reference_strategy', None),
            back_to_front_reveal=bool(getattr(args, 'back_to_front_reveal', False)),
        )
        if prompt_text
        else []
    )
    board_res = None
    narr_res = None
    triad_res = None
    mm_res = None
    redesign_res = None
    shots_list = []
    wf_mode = getattr(args, 'workflow_mode', None)
    genre = getattr(args, 'genre', None)
    shots_title = None
    shots_payload = None
    if getattr(args, 'cast_bible', None) or getattr(args, 'shots', None):
        shots_payload = editor.read_json(args.shots) if getattr(args, 'shots', None) else []
        bible = (
            editor.read_json(args.cast_bible)
            if getattr(args, 'cast_bible', None)
            else (shots_payload.get('cast_bible') if isinstance(shots_payload, dict) and isinstance(shots_payload.get('cast_bible'), dict) else {})
        )
        raw_shots_list = shots_payload.get('shots', shots_payload) if isinstance(shots_payload, dict) else shots_payload
        wf_mode = wf_mode or (shots_payload.get('workflow_mode') if isinstance(shots_payload, dict) else None)
        genre = genre or (shots_payload.get('genre') if isinstance(shots_payload, dict) else None)
        shots_title = shots_payload.get('title') if isinstance(shots_payload, dict) else None
        top_defaults = {}
        if isinstance(shots_payload, dict):
            for k in ('model', 'submodel', 'medium', 'aspect', 'is_video', 'reference_strategy', 'genre'):
                if shots_payload.get(k) is not None:
                    top_defaults[k] = shots_payload.get(k)
        if medium_name is None and top_defaults.get('medium'):
            medium_name = top_defaults['medium']
        if model_name is None and top_defaults.get('model'):
            model_name = top_defaults['model']
        shots_list = []
        for s in (raw_shots_list or []):
            if isinstance(s, dict):
                merged_s = {**top_defaults, **s}
                if 'refs' in s:
                    merged_s['refs'] = s['refs']
                shots_list.append(merged_s)
            else:
                shots_list.append(s)
        guard_genre, guard_wf = _guard_genre_and_workflow(genre, wf_mode)
        board_res = prompt_guard.validate_cast_and_blocking(
            bible, shots_list, valid_camera_moves=CINEMATIC_CAMERA_MOVES, workflow_mode=guard_wf, genre=guard_genre,
            strict_richness=strict_richness, viral_discipline=viral_discipline,
        )
        mm_res = lint_mixed_media_storyboard(shots_list, genre=genre, workflow_mode=guard_wf)
        import asset_change as _ac
        shots_base_dir = Path(args.shots).expanduser().resolve().parent if getattr(args, 'shots', None) else None
        redesign_res = _ac.check_storyboard_asset_redesign(
            shots_list,
            board_meta=shots_payload if isinstance(shots_payload, dict) else None,
            cast_bible=bible,
            base_dir=shots_base_dir,
        )
    if getattr(args, 'audit_narrative', False) or viral_gate:
        if not getattr(args, 'shots', None):
            flag_name = '--viral-gate' if viral_gate and not getattr(args, 'audit_narrative', False) else '--audit-narrative'
            raise ValueError(f'{flag_name} requires --shots <storyboard.json>')
        guard_genre, _ = _guard_genre_and_workflow(genre, wf_mode)
        narr_res = prompt_guard.audit_storyboard_narrative(shots_list, genre=guard_genre, viral_gate=viral_gate)
    if triad_gate or paper_edit_out:
        if not getattr(args, 'shots', None):
            flag_name = '--paper-edit-out' if paper_edit_out and not triad_gate else '--triad-gate'
            raise ValueError(f'{flag_name} requires --shots <storyboard.json>')
        guard_genre, guard_wf = _guard_genre_and_workflow(genre, wf_mode)
        triad_res = prompt_guard.audit_triad_storyboard(
            shots_list, genre=guard_genre, workflow_mode=guard_wf, viral_gate=viral_gate,
            board_meta=shots_payload if isinstance(shots_payload, dict) else None,
            base_dir=Path(args.shots).expanduser().resolve().parent if getattr(args, 'shots', None) else None,
        )
    if not prompt_text and board_res is None:
        raise ValueError('Provide --prompt or --shots/--cast-bible to lint')
    shots_project_dir = Path(args.shots).resolve().parent if getattr(args, 'shots', None) else None
    preflight_pub = None
    if shots_list:
        preflight_res = production_preflight.check(
            shots_list,
            shots_payload if isinstance(shots_payload, dict) else {},
            base_dir=shots_project_dir,
            duration=getattr(args, 'duration', None),
        )
        preflight_pub = production_preflight.public_summary(preflight_res)
    elif prompt_text and (is_video or (model_name in VIDEO_MODELS)):
        pv_warns = production_preflight.lint_video_prompt_advisories(prompt_text)
        if pv_warns:
            prompt_warnings = list(dict.fromkeys(list(prompt_warnings) + pv_warns))
    kr = knowledge_router.route_knowledge(
        genre=genre,
        medium=medium_name,
        prompt=prompt_text,
        shots=shots_list if shots_list else None,
        duration=getattr(args, 'duration', None),
        refs=refs,
        stage='storyboard' if shots_list else 'prompt',
        project_dir=shots_project_dir,
    )
    kr_warnings = list(kr.get('warnings') or [])
    if prompt_text and not shots_list and kr_warnings:
        prompt_warnings = list(dict.fromkeys(list(prompt_warnings) + kr_warnings))
    opt_embed = None
    opt_warnings = []
    if shots_list:
        per_shot_opt = []
        for idx, s in enumerate(shots_list):
            if not isinstance(s, dict):
                continue
            sp = str(s.get('prompt') or '').strip()
            if not sp:
                continue
            sid = str(s.get('id') or f'shot[{idx}]')
            an = prompt_optimizer.analyze_prompt(
                sp,
                model=s.get('model') or model_name,
                submodel=s.get('submodel') or getattr(args, 'submodel', None),
                medium=s.get('medium') or medium_name,
                genre=s.get('genre') or genre,
                duration=s.get('duration'),
                aspect=s.get('aspect') or getattr(args, 'aspect', None),
                is_video=s.get('is_video') if s.get('is_video') is not None else (True if is_video else None),
                refs=s.get('refs'),
                has_initial_frame=bool(s.get('has_initial_frame') or s.get('initial_frame') or s.get('start_frame_from')),
                has_end_frame=bool(s.get('has_end_frame') or s.get('end_frame') or s.get('end_frame_from')),
            )
            per_shot_opt.append({'id': sid, **prompt_optimizer.summarize_optimization_for_embed(an)})
            for w in an.get('warnings') or []:
                opt_warnings.append(f'{sid}: {w}')
        opt_embed = {'per_shot': per_shot_opt}
    elif prompt_text:
        an = prompt_optimizer.analyze_prompt(
            prompt_text,
            model=model_name,
            submodel=getattr(args, 'submodel', None),
            medium=medium_name,
            genre=genre,
            duration=getattr(args, 'duration', None),
            aspect=getattr(args, 'aspect', None),
            is_video=True if is_video else None,
            refs=refs,
            has_initial_frame=bool(getattr(args, 'has_initial_frame', False)),
            has_end_frame=bool(getattr(args, 'has_end_frame', False)),
        )
        opt_embed = prompt_optimizer.summarize_optimization_for_embed(an)
        opt_warnings = list(an.get('warnings') or [])
        if opt_warnings:
            prompt_warnings = list(dict.fromkeys(list(prompt_warnings) + opt_warnings))
    errors = list(board_res['errors']) if board_res is not None else []
    if redesign_res is not None and redesign_res['errors']:
        errors = list(dict.fromkeys(errors + list(redesign_res['errors'])))
    pf_needs_review = bool(preflight_pub and preflight_pub.get('needs_review'))
    if errors:
        status = 'failed'
    elif (board_res is not None and board_res['status'] != 'passed') or pf_needs_review:
        status = 'attention'
    else:
        status = 'passed'
    merged_tail = []
    if triad_res is not None:
        merged_tail.extend(triad_res['warnings'])
    elif narr_res is not None:
        merged_tail.extend(narr_res['warnings'])
    if preflight_pub is not None:
        merged_tail.extend(preflight_pub['warnings'])
    if mm_res is not None and mm_res['active']:
        merged_tail.extend(mm_res['warnings'])
    if redesign_res is not None and redesign_res['warnings']:
        merged_tail.extend(redesign_res['warnings'])
    merged_tail.extend(kr_warnings)
    merged_tail.extend(opt_warnings)
    warnings = list(dict.fromkeys(
        prompt_warnings
        + (list(board_res['warnings']) if board_res is not None else [])
        + merged_tail
    ))
    if shots_list:
        director_embed = _build_storyboard_director_brief(
            shots_list,
            knowledge_review=kr,
            default_model=model_name,
            default_submodel=getattr(args, 'submodel', None),
            default_medium=medium_name,
            default_genre=genre,
            default_is_video=True if is_video else None,
        )
    else:
        director_embed = _safe_director_brief(
            prompt_text or '',
            model=model_name,
            submodel=getattr(args, 'submodel', None),
            medium=medium_name,
            genre=genre,
            duration=getattr(args, 'duration', None),
            refs=refs,
            is_video=True if is_video else None,
            has_initial_frame=bool(getattr(args, 'has_initial_frame', False)),
            has_end_frame=bool(getattr(args, 'has_end_frame', False)),
            topics=kr.get('required_topics') or kr.get('active_topics'),
            knowledge_review=kr,
            include_corpus=True,
            include_feedback=True,
        )
    res = {
        'status': status,
        'needs_review': pf_needs_review,
        'errors': errors,
        'warnings': warnings,
        'prompt_warnings': prompt_warnings,
        'cast_blocking': board_res,
        'knowledge_review': kr,
        'director_brief': director_embed,
        'prompt_optimization': opt_embed,
    }
    if preflight_pub is not None:
        res['production_preflight'] = preflight_pub
    if narr_res is not None:
        res['narrative_audit'] = narr_res
    if triad_res is not None:
        res['triad_audit'] = triad_res
    if mm_res is not None and mm_res['active']:
        res['mixed_media_audit'] = mm_res
    if redesign_res is not None:
        res['asset_redesign_audit'] = redesign_res
    if genre:
        card = build_genre_action_card(genre, knowledge_review=kr, embed_compact_knowledge=True)
        if card is not None:
            res['action_card'] = card
            res['recommended_blueprints'] = list(card['blueprints'])
    if paper_edit_out:
        pe = scaffold_paper_edit(
            shots_list, genre=genre, workflow_mode=wf_mode, title=shots_title, viral_gate=viral_gate,
            board_meta=shots_payload if isinstance(shots_payload, dict) else None,
            knowledge_review=kr,
            project_dir=shots_project_dir,
        )
        res['paper_edit_output'] = _write_new_json(paper_edit_out, pe)
    if prompt_text and (is_video or (model_name in VIDEO_MODELS)):
        res['richness'] = prompt_guard.score_video_prompt_richness(prompt_text, medium=medium_name)
    return res


def cmd_optimize(args):
    prompt_text = getattr(args, 'prompt', None)
    shots_path = getattr(args, 'shots', None)
    if bool(prompt_text) == bool(shots_path):
        raise ValueError('Provide exactly one of --prompt or --shots for prompt-craft optimize.')
    review_doc = None
    if getattr(args, 'review', None):
        rpath = Path(args.review).expanduser().resolve()
        if not rpath.is_file():
            raise ValueError(f'Review JSON file does not exist: {rpath}')
        if rpath.stat().st_size > prompt_optimizer.OPTIMIZATION_THRESHOLDS['max_review_bytes']:
            raise ValueError(f'Review JSON exceeds max allowed size ({prompt_optimizer.OPTIMIZATION_THRESHOLDS["max_review_bytes"]} bytes).')
        review_doc = editor.read_json(str(rpath))
        if not isinstance(review_doc, dict):
            raise ValueError('--review file must contain a JSON object.')
    is_vid_flag = True if getattr(args, 'is_video', False) else None
    if shots_path:
        payload = editor.read_json(shots_path)
        res = prompt_optimizer.optimize_storyboard(
            payload,
            model=getattr(args, 'model', None),
            submodel=getattr(args, 'submodel', None),
            medium=getattr(args, 'medium', None),
            genre=getattr(args, 'genre', None),
            aspect=getattr(args, 'aspect', None),
            is_video=is_vid_flag,
            feedback=getattr(args, 'feedback', None),
            review=review_doc,
            media=getattr(args, 'media', None),
            candidate=getattr(args, 'candidate', None),
            record_case_flag=bool(getattr(args, 'record_case', False)),
        )
    else:
        res = prompt_optimizer.optimize_prompt(
            prompt_text,
            model=getattr(args, 'model', None),
            submodel=getattr(args, 'submodel', None),
            medium=getattr(args, 'medium', None),
            genre=getattr(args, 'genre', None),
            duration=getattr(args, 'duration', None),
            aspect=getattr(args, 'aspect', None),
            is_video=is_vid_flag,
            refs=list(getattr(args, 'ref', None) or []),
            has_initial_frame=bool(getattr(args, 'has_initial_frame', False)),
            has_end_frame=bool(getattr(args, 'has_end_frame', False)),
            feedback=getattr(args, 'feedback', None),
            review=review_doc,
            media=getattr(args, 'media', None),
            candidate=getattr(args, 'candidate', None),
            record_case_flag=bool(getattr(args, 'record_case', False)),
        )
    if getattr(args, 'out', None):
        res['output_path'] = _write_new_json(args.out, res)
    return res


def cmd_corpus_build(args):
    src_raw = str(getattr(args, 'source', '') or '').strip()
    if not src_raw or src_raw.lower().startswith(('http://', 'https://')):
        raise ValueError('--source must be an existing local directory path (remote URLs are rejected).')
    src_path = Path(src_raw).expanduser().resolve()
    if not src_path.is_dir():
        raise ValueError(f'--source directory does not exist: {src_path}')
    import prompt_corpus
    res = prompt_corpus.build_index(src_path)
    if getattr(args, 'out', None):
        res['output_path'] = _write_new_json(args.out, res)
    return res


def cmd_corpus_status(args):
    import prompt_corpus
    res = prompt_corpus.index_status()
    if getattr(args, 'out', None):
        res['output_path'] = _write_new_json(args.out, res)
    return res


def cmd_corpus_search(args):
    brief_txt = str(getattr(args, 'brief', '') or '').strip()
    if not brief_txt:
        raise ValueError('--brief cannot be empty for prompt-craft corpus-search.')
    if len(brief_txt) > 8000:
        raise ValueError('--brief exceeds maximum allowed length (8000 chars).')
    limit = getattr(args, 'limit', 3)
    if limit is None:
        limit = 3
    limit = max(1, min(10, int(limit)))
    is_vid_flag = True if getattr(args, 'is_video', False) else None
    import prompt_corpus
    res = prompt_corpus.search_examples(
        brief_txt,
        model=getattr(args, 'model', None),
        submodel=getattr(args, 'submodel', None),
        medium=getattr(args, 'medium', None),
        genre=getattr(args, 'genre', None),
        duration=getattr(args, 'duration', None),
        refs=list(getattr(args, 'ref', None) or []) or None,
        is_video=is_vid_flag,
        limit=limit,
    )
    if getattr(args, 'out', None):
        res['output_path'] = _write_new_json(args.out, res)
    return res


def cmd_compare(args):
    in_raw = str(getattr(args, 'input', '') or '').strip()
    if not in_raw or in_raw.lower().startswith(('http://', 'https://')):
        raise ValueError('--input must be an existing local JSON file path.')
    in_path = Path(in_raw).expanduser().resolve()
    if not in_path.is_file():
        raise ValueError(f'--input JSON file does not exist: {in_path}')
    if in_path.stat().st_size > 2 * 1024 * 1024:
        raise ValueError('--input JSON exceeds maximum allowed size (2 MB).')
    payload = editor.read_json(str(in_path))
    if not isinstance(payload, dict):
        raise ValueError('--input JSON must contain an object.')
    import prompt_compare
    res = prompt_compare.compare_variants(payload)
    if getattr(args, 'out', None):
        res['output_path'] = _write_new_json(args.out, res)
    return res


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')

    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    p_list = sub.add_parser('list', help='List camera moves, phases, scales, lenses, lighting, film stocks, models, workflows, and genres')
    p_list.add_argument(
        '--category',
        choices=('all', 'camera', 'phase', 'scale', 'lens', 'lighting', 'film_stock', 'optical_filter', 'reference_strategies', 'models', 'workflows', 'genres', 'model_profiles', 'blueprints', 'prompt_blueprints'),
        default='all',
    )

    cli_genres = tuple(GENRE_WORKFLOW_MATRIX) + tuple(_EXTRA_GENRE_WORKFLOW_PROFILES) + tuple(_GENRE_ALIASES)

    p_route = sub.add_parser('route', help='Recommend AIGC workflow mode, T2V/R2V/I2V mix, models, and automatic knowledge routing by genre or brief')
    p_route.add_argument('--genre', choices=cli_genres, default=None)
    p_route.add_argument('--brief', help='Optional creative brief or scene summary for automatic knowledge routing')
    p_route.add_argument('--stage', choices=knowledge_router.VALID_STAGES, default='storyboard')
    p_route.add_argument('--shot-role', choices=SHOT_ROLES)
    p_route.add_argument('--model', choices=SUPPORTED_MODELS + tuple(MODEL_ALIASES))
    p_route.add_argument('--submodel', help='Optional model variant hint')
    p_route.add_argument('--medium', choices=SUPPORTED_MEDIA)
    p_route.add_argument('--duration', type=float)
    p_route.add_argument('--ref', action='append', default=[])
    p_route.add_argument('--is-video', action='store_true')
    p_route.add_argument('--has-initial-frame', action='store_true')
    p_route.add_argument('--has-end-frame', action='store_true')
    p_route.add_argument('--project-dir', help='Optional local project directory to read project-scoped edit review memory (read-only)')

    p_cmp = sub.add_parser('compile', help='Compile a single shot or storyboard shots.json into model-native prompts')
    p_cmp.add_argument('--model', choices=SUPPORTED_MODELS + tuple(MODEL_ALIASES), default='veo')
    p_cmp.add_argument('--submodel', help='Optional variant hint (e.g. kling_o3, kling_motion, kling_40, kling_45)')
    p_cmp.add_argument('--medium', choices=SUPPORTED_MEDIA, default='live_action')
    p_cmp.add_argument('--lang', choices=('zh', 'en'), default='zh')
    p_cmp.add_argument('--scale', choices=tuple(SHOT_SCALES))
    p_cmp.add_argument('--lens', choices=tuple(LENS_PROFILES))
    p_cmp.add_argument('--camera-move', choices=tuple(CINEMATIC_CAMERA_MOVES))
    p_cmp.add_argument('--speed', choices=SUPPORTED_SPEEDS)
    p_cmp.add_argument('--phase', choices=tuple(MOVEMENT_PHASES), default='sync')
    p_cmp.add_argument('--trigger')
    p_cmp.add_argument('--end-state')
    p_cmp.add_argument('--subject')
    p_cmp.add_argument('--action')
    p_cmp.add_argument('--environment')
    p_cmp.add_argument('--lighting', choices=tuple(LIGHTING_PRESETS))
    p_cmp.add_argument('--film-stock', choices=tuple(FILM_STOCK_PRESETS))
    p_cmp.add_argument('--optical-filter', choices=tuple(OPTICAL_FILTER_PRESETS))
    p_cmp.add_argument('--reference-strategy', choices=prompt_guard.REFERENCE_STRATEGIES, help='Reference routing strategy: asset_modular, keyframe_anchored, or pure_t2v')
    p_cmp.add_argument('--prompt-template', choices=tuple(PROMPT_BLUEPRINTS), help='Director-bible multi-module template: drama_script_supervisor, action_physics_choreography, or micro_insert_bridge')
    p_cmp.add_argument('--spatial-map', help='Explicit spatial coordinate / LOCATION MAP lock')
    p_cmp.add_argument('--prop-ledger', help='Explicit prop hand/pocket ownership & persistent damage ledger')
    p_cmp.add_argument('--speaker-lock', help='Explicit SPEAKER LOCK rule (only active speaker moves lips)')
    p_cmp.add_argument('--reference-authority', help='Explicit REFERENCE AUTHORITY boundary per attached reference')
    p_cmp.add_argument('--combat-physics', help='Explicit anti-turn-taking combat physics & injury persistence rules')
    p_cmp.add_argument('--back-to-front-reveal', action='store_true', help='Allow pairing a back-view keyframe with a front portrait ref for turn-around reveals')
    p_cmp.add_argument('--dialogue')
    p_cmp.add_argument('--sfx')
    p_cmp.add_argument('--ambient')
    p_cmp.add_argument('--duration', type=float)
    p_cmp.add_argument('--aspect')
    p_cmp.add_argument('--has-initial-frame', action='store_true')
    p_cmp.add_argument('--has-end-frame', action='store_true')
    p_cmp.add_argument('--edit-instruction', help='Delta edit instruction (Omni/Seedance surgical video edit)')
    p_cmp.add_argument('--on-screen-text', help='Quoted on-screen text (Omni 1.2 Flash)')
    p_cmp.add_argument('--character-orientation', choices=('video', 'image'), help='Kling Motion Control orientation')
    p_cmp.add_argument('--ref', action='append', default=[])
    p_cmp.add_argument('--camera-side')
    p_cmp.add_argument('--flow-direction')
    p_cmp.add_argument('--style-notes')
    p_cmp.add_argument('--prep-action', help='Optional mixed-media anticipation beat before contact/trigger')
    p_cmp.add_argument('--interaction-anchor', help='Optional relative visual anchor for live/CG interaction')
    p_cmp.add_argument('--contact-zone', help='Optional hand/foot/gaze contact zone for compositing')
    p_cmp.add_argument('--physical-feedback', help='Optional weight shift, recoil, gaze, or fabric reaction')
    p_cmp.add_argument('--motion-in', help='Optional screen entry direction')
    p_cmp.add_argument('--motion-out', help='Optional screen exit direction')
    p_cmp.add_argument('--clean-margin', help='Optional uncluttered margin reserved for compositing')
    p_cmp.add_argument('--transition-bridge', help='Optional cross-shot action transition bridge')
    p_cmp.add_argument('--collage-form', help='Optional mixed-media spatial collage form metadata')
    p_cmp.add_argument('--composition-mode', help='Optional framing/composition mode metadata')
    p_cmp.add_argument('--camera-motion-family', help='Optional camera motion family metadata')
    p_cmp.add_argument('--intentional-motif-repeat', action='store_true', help='Exempt intentional motif repetition across adjacent shots')
    p_cmp.add_argument('--shots', help='Optional shots JSON path for batch storyboard compilation')
    p_cmp.add_argument('--cast-bible', help='Optional cast-bible.json path for batch validation')
    p_cmp.add_argument('--workflow-mode', choices=prompt_guard.WORKFLOW_MODES)
    p_cmp.add_argument('--genre', choices=cli_genres)
    p_cmp.add_argument('--quick', action='store_true', help='Skip default triad/richness/viral storyboard checks for a quick compile')
    p_cmp.add_argument('--out', help='Optional new JSON output path')

    p_lint = sub.add_parser('lint', help='Lint prompt hygiene, camera conflicts, medium leakage, model rules, and storyboard blocking')
    p_lint.add_argument('--prompt')
    p_lint.add_argument('--model', choices=SUPPORTED_MODELS + tuple(MODEL_ALIASES))
    p_lint.add_argument('--submodel', help='Optional variant hint (e.g. kling_o3, kling_motion, kling_40, kling_45)')
    p_lint.add_argument('--medium', choices=SUPPORTED_MEDIA)
    p_lint.add_argument('--duration', type=float)
    p_lint.add_argument('--aspect')
    p_lint.add_argument('--has-initial-frame', action='store_true')
    p_lint.add_argument('--has-end-frame', action='store_true')
    p_lint.add_argument('--is-video', action='store_true')
    p_lint.add_argument('--strict-camera', action='store_true')
    p_lint.add_argument('--strict-richness', action='store_true', help='Warn when a video prompt lacks 6-dimension director detail')
    p_lint.add_argument('--viral-discipline', action='store_true', help='Warn when a video prompt lacks empirical LibTV viral hygiene (no-BGM ambient, textless frame, anti-AI-gloss cues)')
    p_lint.add_argument('--ref', action='append', default=[])
    p_lint.add_argument('--reference-strategy', choices=prompt_guard.REFERENCE_STRATEGIES)
    p_lint.add_argument('--back-to-front-reveal', action='store_true')
    p_lint.add_argument('--cast-bible')
    p_lint.add_argument('--shots')
    p_lint.add_argument('--audit-narrative', action='store_true', help='Run mute-pantomime hook, ambient-density, prop monotonicity, and cold/warm contrast checks on --shots')
    p_lint.add_argument('--viral-gate', action='store_true', help='Enforce data-backed LibTV viral retention gates (no black open/mid-resets, <=4s opening cut, <=5s hook line, varied CV, concrete anchors) on --shots')
    p_lint.add_argument('--triad-gate', action='store_true', help='Run pre-shoot Screenwriter + Director + Editor paper-edit triad audit on --shots')
    p_lint.add_argument('--paper-edit-out', help='Write openedit.paper_edit.v1 pre-shoot timeline skeleton JSON from --shots')
    p_lint.add_argument('--workflow-mode', choices=prompt_guard.WORKFLOW_MODES)
    p_lint.add_argument('--genre', choices=cli_genres)
    p_lint.add_argument('--quick', action='store_true', help='Opt out of default triad/richness/viral checks when linting --shots')

    p_opt = sub.add_parser('optimize', help='Optimize image/video prompts, verify semantic constraints, apply media/review feedback, and optionally record reviewed cases')
    p_opt.add_argument('--prompt', help='Single prompt text to optimize or verify (mutually exclusive with --shots)')
    p_opt.add_argument('--shots', help='Storyboard JSON path to optimize per shot (mutually exclusive with --prompt)')
    p_opt.add_argument('--model', choices=SUPPORTED_MODELS + tuple(MODEL_ALIASES))
    p_opt.add_argument('--submodel', help='Optional variant hint')
    p_opt.add_argument('--medium', choices=SUPPORTED_MEDIA)
    p_opt.add_argument('--genre', choices=cli_genres)
    p_opt.add_argument('--duration', type=float)
    p_opt.add_argument('--aspect')
    p_opt.add_argument('--ref', action='append', default=[])
    p_opt.add_argument('--is-video', action='store_true')
    p_opt.add_argument('--has-initial-frame', action='store_true')
    p_opt.add_argument('--has-end-frame', action='store_true')
    p_opt.add_argument('--feedback', help='Free-text revision feedback for a single shot')
    p_opt.add_argument('--review', help='Path to structured review JSON (issues/keep/edits/reference_checks/outcome)')
    p_opt.add_argument('--media', help='Optional local generated video or image path for motion/visual evidence')
    p_opt.add_argument('--candidate', help='Optional external/hand-edited candidate prompt to verify against original constraints')
    p_opt.add_argument('--record-case', action='store_true', help='Explicitly record reviewed outcome and sanitized lessons into local SQLite case library')
    p_opt.add_argument('--out', help='Optional new JSON output path (refuses overwrite)')

    p_cb = sub.add_parser('corpus-build', help='Build or atomically update the local sanitized real-work prompt corpus SQLite index from a local canvas directory')
    p_cb.add_argument('--source', required=True, help='Local directory containing public canvas JSON files or research root with canvases/')
    p_cb.add_argument('--out', help='Optional new JSON output path (refuses overwrite)')

    p_cst = sub.add_parser('corpus-status', help='Inspect local real-work prompt corpus SQLite index status (read-only, never creates a DB)')
    p_cst.add_argument('--out', help='Optional new JSON output path (refuses overwrite)')

    p_cs = sub.add_parser('corpus-search', help='Search similar real-work examples from the local sanitized prompt corpus index')
    p_cs.add_argument('--brief', required=True, help='Creative brief or shot description')
    p_cs.add_argument('--model', choices=SUPPORTED_MODELS + tuple(MODEL_ALIASES))
    p_cs.add_argument('--submodel', help='Optional variant hint')
    p_cs.add_argument('--medium', choices=SUPPORTED_MEDIA)
    p_cs.add_argument('--genre', choices=cli_genres)
    p_cs.add_argument('--duration', type=float)
    p_cs.add_argument('--ref', action='append', default=[])
    p_cs.add_argument('--is-video', action='store_true')
    p_cs.add_argument('--limit', type=int, default=3)
    p_cs.add_argument('--out', help='Optional new JSON output path (refuses overwrite)')

    p_cmp_ab = sub.add_parser('compare', help='Run controlled cross-genre A/B prompt and optional empirical run comparison from a local JSON spec')
    p_cmp_ab.add_argument('--input', required=True, help='Local JSON file describing base_prompt, baseline_config, and variants')
    p_cmp_ab.add_argument('--out', help='Optional new JSON output path (refuses overwrite)')

    args = parser.parse_args()
    try:
        dispatch = {
            'list': cmd_list,
            'route': cmd_route,
            'compile': cmd_compile,
            'lint': cmd_lint,
            'optimize': cmd_optimize,
            'corpus-build': cmd_corpus_build,
            'corpus-status': cmd_corpus_status,
            'corpus-search': cmd_corpus_search,
            'compare': cmd_compare,
        }
        result = dispatch[args.command](args)
        editor.emit(result)
        return 2 if isinstance(result, dict) and result.get('status') in ('failed', 'rejected') else 0
    except (ValueError, OSError, KeyError) as exc:
        editor.emit({'status': 'failed', 'error': str(exc)})
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
