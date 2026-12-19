#!/usr/bin/env python3
"""Cinematic camera-movement taxonomy, model-native AI prompt compiler, and storyboard hygiene CLI."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

import editor
import prompt_guard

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
}
IMAGE_MODELS = ('flux', 'midjourney', 'gpt_image', 'seedream', 'nano3', 'qwen_image')
SUPPORTED_MODELS = VIDEO_MODELS + IMAGE_MODELS
SUPPORTED_MEDIA = ('live_action', '3d_animation', '2d_anime')
SUPPORTED_SPEEDS = ('slow', 'medium', 'fast')
SHOT_ROLES = (
    'sensory_broll', 'product_action', 'hero_packshot',
    'dialogue_continuity', 'performance_ugc', 'complex_vfx',
)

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
        'recommended_image_models': ['seedream', 'qwen_image', 'nano3', 'flux'],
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
        'recommended_image_models': ['nano3', 'seedream', 'midjourney'],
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
        'mode_mix': {'i2v_or_r2v': '70%', 'v2v_motion': '20%', 't2v': '10%'},
        'recommended_video_models': ['kling', 'vidu', 'seedance', 'hailuo', 'happywan'],
        'recommended_image_models': ['nano3', 'midjourney', 'qwen_image'],
        'keyframe_policy': '2D 动漫严防实拍光学词泄漏（用版面占比/层间视差）；3D 动漫禁写 photorealistic；角色三视图定妆后走 R2V+尾帧接力或 Kling 4.5 动漫精控。',
        'anti_stiffness_rules': [
            '打斗/复杂位移优先用白模 V2V（openedit whitebox）或 Kling Motion Control 迁移真动态',
            '正面透明立绘微动走本机 mesh-avatar 真 Live2D 骨骼，不用视频模型硬抽眨眼',
        ],
        'post_rescue_tools': ['whitebox', 'mesh-avatar', 'matting', 'interpolate'],
        'shot_role_overrides': {
            'dialogue_continuity': 'cast-bible 锁定画风/时代/非人解剖（如蟹螯禁写五指动词），同场串行尾帧接力。',
            'complex_vfx': '用 openedit whitebox 先出动作白模，再 Stage-2 换皮生成。',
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
        'kind': 'image', 'status': 'active', 'local_channel': 'LibTV (Style Image V7 / V8.2 / Niji 8)',
        'supported_modes': ['t2i', 'oref', 'sref', 'storyboard_grid'],
        'strengths': '时尚大片、电影美学氛围、--oref/--sref 跨镜锁风格与 Niji 8 高速多格动漫创作。',
        'pitfalls': '前缀权重高；需写 --style raw 抑制过度 AI 甜腻磨皮；精字包装不作主力。',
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
        'en': 'locked-off static tripod camera holding completely steady',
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
}

_SPEED_LABELS = {
    'slow': {'en': 'slow, measured', 'zh': '缓慢平稳地'},
    'medium': {'en': 'smooth, steady', 'zh': '稳健顺滑地'},
    'fast': {'en': 'brisk, decisive', 'zh': '凌厉果断地'},
}


def list_catalog(category='all'):
    """Return structured cinematic camera, phase, scale, lens, lighting, film_stock, workflows, genres, and model catalogs."""
    cat = str(category or 'all').strip().lower()
    full = {
        'camera': CINEMATIC_CAMERA_MOVES,
        'phase': MOVEMENT_PHASES,
        'scale': SHOT_SCALES,
        'lens': LENS_PROFILES,
        'lighting': LIGHTING_PRESETS,
        'film_stock': FILM_STOCK_PRESETS,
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
    }
    if cat == 'all':
        return {'status': 'passed', 'category': 'all', **full}
    if cat not in full:
        raise ValueError(f'Unknown catalog category: {category!r}; choose from all, {", ".join(full)}')
    return {'status': 'passed', 'category': cat, cat: full[cat]}


def recommend_workflow(genre, shot_role=None):
    """Recommend AIGC workflow mode, generation mix, models, and anti-stiffness guardrails for a genre."""
    g = str(genre or '').strip().lower()
    if g not in GENRE_WORKFLOW_MATRIX:
        raise ValueError(f'Unknown genre {genre!r}; choose from {", ".join(sorted(GENRE_WORKFLOW_MATRIX))}')
    entry = GENRE_WORKFLOW_MATRIX[g]
    wf_mode = entry['workflow_mode']
    wf_info = AIGC_WORKFLOW_MODES[wf_mode]
    role_advice = None
    role_norm = None
    if shot_role is not None and str(shot_role).strip():
        role_norm = str(shot_role).strip().lower()
        if role_norm not in SHOT_ROLES:
            raise ValueError(f'Unknown shot_role {shot_role!r}; choose from {", ".join(SHOT_ROLES)}')
        role_advice = entry.get('shot_role_overrides', {}).get(
            role_norm,
            f'Follow {wf_mode} default policy: {wf_info["keyframe_policy"]}',
        )
    return {
        'status': 'passed',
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
        'anti_stiffness_rules': entry['anti_stiffness_rules'],
        'post_rescue_tools': entry['post_rescue_tools'],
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
    notes = str(spec.get('style_notes') or '').strip()
    if notes:
        items.append(notes)
    return (', '.join(items) if lang == 'en' else '，'.join(items))


def _format_for_model(spec, camera_clause, style_clause, *, lang, medium):
    model = spec['model']
    subject = str(spec.get('subject') or '').strip()
    action = str(spec.get('action') or '').strip()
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
        if aspect:
            prompt = f'{prompt} --ar {aspect}'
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

    return {
        **raw,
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
    }


def compile_shot_prompt(spec):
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
    )
    errors = []

    out = {
        'status': 'failed' if errors else 'passed',
        'model': model,
        'model_status': MODEL_PROFILES.get(model, {}).get('status', 'active'),
        'medium': medium,
        'lang': lang,
        'is_video': is_video,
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
    if is_video:
        out['richness'] = prompt_guard.score_video_prompt_richness(prompt_text, medium=medium)
    return out


def compile_storyboard(shots, cast_bible=None, defaults=None, *, workflow_mode=None, genre=None):
    """Compile a storyboard shot list and run workflow-aware cast-bible + blocking + prompt validation."""
    if not isinstance(shots, list):
        raise ValueError('shots must be a list of shot objects')
    base = dict(defaults or {})
    compiled_shots = []
    board_shots = []
    all_warnings = []

    for idx, raw in enumerate(shots):
        if not isinstance(raw, dict):
            raise ValueError(f'shot[{idx}] must be an object')
        merged = {**base, **raw}
        sid = str(merged.get('id') or f'shot[{idx}]')
        compiled = compile_shot_prompt(merged)
        compiled_shots.append({'id': sid, **compiled})
        board_shots.append({
            **merged,
            'id': sid,
            'prompt': compiled['prompt'],
        })
        for w in compiled['warnings']:
            all_warnings.append(f'{sid}: {w}')

    board_res = prompt_guard.validate_cast_and_blocking(
        cast_bible or {},
        board_shots,
        valid_camera_moves=CINEMATIC_CAMERA_MOVES,
        workflow_mode=workflow_mode,
        genre=genre,
    )
    merged_warnings = list(dict.fromkeys(all_warnings + list(board_res['warnings'])))
    return {
        'status': board_res['status'],
        'workflow_mode': board_res.get('workflow_mode'),
        'shots': compiled_shots,
        'cast_blocking': board_res,
        'errors': list(board_res['errors']),
        'warnings': merged_warnings,
    }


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
    return recommend_workflow(args.genre, shot_role=getattr(args, 'shot_role', None))


def cmd_compile(args):
    defaults = {
        k: getattr(args, k)
        for k in ('model', 'submodel', 'medium', 'lang', 'scale', 'lens', 'camera_move', 'speed', 'phase',
                  'trigger', 'end_state', 'subject', 'action', 'environment', 'lighting',
                  'film_stock', 'dialogue', 'sfx', 'ambient', 'duration', 'aspect',
                  'camera_side', 'flow_direction', 'style_notes', 'edit_instruction',
                  'on_screen_text', 'character_orientation')
        if getattr(args, k, None) is not None
    }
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
        bible = editor.read_json(args.cast_bible) if getattr(args, 'cast_bible', None) else {}
        result = compile_storyboard(shots_list, cast_bible=bible, defaults=defaults, workflow_mode=wf_mode, genre=genre)
    else:
        result = compile_shot_prompt(defaults)

    if getattr(args, 'out', None):
        out_written = _write_new_json(args.out, result)
        result = {**result, 'output': out_written}
    return result


def cmd_lint(args):
    refs = list(getattr(args, 'ref', None) or [])
    prompt_text = getattr(args, 'prompt', None)
    strict_richness = bool(getattr(args, 'strict_richness', False))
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
        )
        if prompt_text
        else []
    )
    board_res = None
    if getattr(args, 'cast_bible', None) or getattr(args, 'shots', None):
        bible = editor.read_json(args.cast_bible) if getattr(args, 'cast_bible', None) else {}
        shots_payload = editor.read_json(args.shots) if getattr(args, 'shots', None) else []
        shots_list = shots_payload.get('shots', shots_payload) if isinstance(shots_payload, dict) else shots_payload
        wf_mode = getattr(args, 'workflow_mode', None) or (shots_payload.get('workflow_mode') if isinstance(shots_payload, dict) else None)
        genre = getattr(args, 'genre', None) or (shots_payload.get('genre') if isinstance(shots_payload, dict) else None)
        board_res = prompt_guard.validate_cast_and_blocking(
            bible, shots_list, valid_camera_moves=CINEMATIC_CAMERA_MOVES, workflow_mode=wf_mode, genre=genre,
            strict_richness=strict_richness,
        )
    if not prompt_text and board_res is None:
        raise ValueError('Provide --prompt or --shots/--cast-bible to lint')
    status = board_res['status'] if board_res is not None else 'passed'
    errors = list(board_res['errors']) if board_res is not None else []
    warnings = prompt_warnings + (list(board_res['warnings']) if board_res is not None else [])
    res = {
        'status': status,
        'errors': errors,
        'warnings': warnings,
        'prompt_warnings': prompt_warnings,
        'cast_blocking': board_res,
    }
    if prompt_text and (is_video or (model_name in VIDEO_MODELS)):
        res['richness'] = prompt_guard.score_video_prompt_richness(prompt_text, medium=medium_name)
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
        choices=('all', 'camera', 'phase', 'scale', 'lens', 'lighting', 'film_stock', 'models', 'workflows', 'genres', 'model_profiles'),
        default='all',
    )

    p_route = sub.add_parser('route', help='Recommend AIGC workflow mode, T2V/R2V/I2V mix, models, and anti-stiffness rules by genre')
    p_route.add_argument('--genre', required=True, choices=tuple(GENRE_WORKFLOW_MATRIX))
    p_route.add_argument('--shot-role', choices=SHOT_ROLES)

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
    p_cmp.add_argument('--shots', help='Optional shots JSON path for batch storyboard compilation')
    p_cmp.add_argument('--cast-bible', help='Optional cast-bible.json path for batch validation')
    p_cmp.add_argument('--workflow-mode', choices=prompt_guard.WORKFLOW_MODES)
    p_cmp.add_argument('--genre', choices=tuple(GENRE_WORKFLOW_MATRIX))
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
    p_lint.add_argument('--ref', action='append', default=[])
    p_lint.add_argument('--cast-bible')
    p_lint.add_argument('--shots')
    p_lint.add_argument('--workflow-mode', choices=prompt_guard.WORKFLOW_MODES)
    p_lint.add_argument('--genre', choices=tuple(GENRE_WORKFLOW_MATRIX))

    args = parser.parse_args()
    try:
        dispatch = {'list': cmd_list, 'route': cmd_route, 'compile': cmd_compile, 'lint': cmd_lint}
        result = dispatch[args.command](args)
        editor.emit(result)
        return 2 if isinstance(result, dict) and result.get('status') == 'failed' else 0
    except (ValueError, OSError, KeyError) as exc:
        editor.emit({'status': 'failed', 'error': str(exc)})
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
