#!/usr/bin/env python3
"""Cinematic camera-movement taxonomy, model-native AI prompt compiler, and storyboard hygiene CLI."""
import argparse
import json
from pathlib import Path
import tempfile

import editor
import prompt_guard

VIDEO_MODELS = ('veo', 'seedance', 'sora', 'kling', 'wan', 'runway', 'hailuo', 'happywan')
IMAGE_MODELS = ('flux', 'midjourney', 'gpt_image', 'seedream', 'nano3')
SUPPORTED_MODELS = VIDEO_MODELS + IMAGE_MODELS
SUPPORTED_MEDIA = ('live_action', '3d_animation', '2d_anime')
SUPPORTED_SPEEDS = ('slow', 'medium', 'fast')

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
    """Return structured cinematic camera, phase, scale, lens, lighting, film_stock, and model catalogs."""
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
        },
    }
    if cat == 'all':
        return {'status': 'passed', 'category': 'all', **full}
    if cat not in full:
        raise ValueError(f'Unknown catalog category: {category!r}; choose from all, {", ".join(full)}')
    return {'status': 'passed', 'category': cat, cat: full[cat]}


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
            quoted = dialogue if ('"' in dialogue or '“' in dialogue or '「' in dialogue) else f'"{dialogue}"'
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

    if model == 'seedance':
        end_st = str(spec.get('end_state') or '').strip()
        audio_line = '；'.join(x for x in (dialogue, sfx, ambient) if x) or ('同期物理拟音与环境底噪，无背景配乐' if lang == 'zh' else 'diegetic SFX and room tone, no background music')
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
        segs = [x for x in (subj_action, env, style_clause, camera_clause) if x]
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
        segs = [backbone, subj_action, env, camera_clause, style_clause]
        prompt = (', '.join(x for x in segs if x) if lang == 'en' else '，'.join(x for x in segs if x))
        neg = 'subtitles, cropped forehead, watermark' if lang == 'en' else '字幕，裁切额头，水印'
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
    model = str(raw.get('model') or 'veo').strip().lower()
    if model not in SUPPORTED_MODELS:
        raise ValueError(f'Unknown model {model!r}; choose from {", ".join(SUPPORTED_MODELS)}')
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
    warnings = prompt_guard.lint_prompt(
        prompt_text,
        refs=norm.get('refs'),
        is_video=is_video,
        model=model,
        medium=medium,
        duration=norm.get('duration'),
        aspect=norm.get('aspect'),
        has_initial_frame=bool(norm.get('has_initial_frame') or norm.get('start_frame_from') or norm.get('initial_frame')),
        strict_camera=True,
    )
    errors = []

    return {
        'status': 'failed' if errors else 'passed',
        'model': model,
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


def compile_storyboard(shots, cast_bible=None, defaults=None):
    """Compile a storyboard shot list and run cast-bible + blocking + prompt validation."""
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
    )
    merged_warnings = list(dict.fromkeys(all_warnings + list(board_res['warnings'])))
    return {
        'status': board_res['status'],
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


def cmd_compile(args):
    defaults = {
        k: getattr(args, k)
        for k in ('model', 'medium', 'lang', 'scale', 'lens', 'camera_move', 'speed', 'phase',
                  'trigger', 'end_state', 'subject', 'action', 'environment', 'lighting',
                  'film_stock', 'dialogue', 'sfx', 'ambient', 'duration', 'aspect',
                  'camera_side', 'flow_direction', 'style_notes')
        if getattr(args, k, None) is not None
    }
    if getattr(args, 'has_initial_frame', False):
        defaults['has_initial_frame'] = True
    if getattr(args, 'ref', None):
        defaults['refs'] = list(args.ref)

    if getattr(args, 'shots', None):
        payload = editor.read_json(args.shots)
        shots_list = payload.get('shots', payload) if isinstance(payload, dict) else payload
        bible = editor.read_json(args.cast_bible) if getattr(args, 'cast_bible', None) else {}
        result = compile_storyboard(shots_list, cast_bible=bible, defaults=defaults)
    else:
        result = compile_shot_prompt(defaults)

    if getattr(args, 'out', None):
        out_written = _write_new_json(args.out, result)
        result = {**result, 'output': out_written}
    return result


def cmd_lint(args):
    refs = list(getattr(args, 'ref', None) or [])
    prompt_text = getattr(args, 'prompt', None)
    prompt_warnings = (
        prompt_guard.lint_prompt(
            prompt_text,
            refs=refs,
            is_video=bool(getattr(args, 'is_video', False)),
            model=getattr(args, 'model', None),
            medium=getattr(args, 'medium', None),
            duration=getattr(args, 'duration', None),
            aspect=getattr(args, 'aspect', None),
            has_initial_frame=bool(getattr(args, 'has_initial_frame', False)),
            strict_camera=bool(getattr(args, 'strict_camera', False)),
        )
        if prompt_text
        else []
    )
    board_res = None
    if getattr(args, 'cast_bible', None) or getattr(args, 'shots', None):
        bible = editor.read_json(args.cast_bible) if getattr(args, 'cast_bible', None) else {}
        shots_payload = editor.read_json(args.shots) if getattr(args, 'shots', None) else []
        shots_list = shots_payload.get('shots', shots_payload) if isinstance(shots_payload, dict) else shots_payload
        board_res = prompt_guard.validate_cast_and_blocking(
            bible, shots_list, valid_camera_moves=CINEMATIC_CAMERA_MOVES,
        )
    if not prompt_text and board_res is None:
        raise ValueError('Provide --prompt or --shots/--cast-bible to lint')
    status = board_res['status'] if board_res is not None else 'passed'
    errors = list(board_res['errors']) if board_res is not None else []
    warnings = prompt_warnings + (list(board_res['warnings']) if board_res is not None else [])
    return {
        'status': status,
        'errors': errors,
        'warnings': warnings,
        'prompt_warnings': prompt_warnings,
        'cast_blocking': board_res,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    p_list = sub.add_parser('list', help='List cinematic camera moves, phases, scales, lenses, lighting, film stocks, and models')
    p_list.add_argument('--category', choices=('all', 'camera', 'phase', 'scale', 'lens', 'lighting', 'film_stock', 'models'), default='all')

    p_cmp = sub.add_parser('compile', help='Compile a single shot or storyboard shots.json into model-native prompts')
    p_cmp.add_argument('--model', choices=SUPPORTED_MODELS, default='veo')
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
    p_cmp.add_argument('--ref', action='append', default=[])
    p_cmp.add_argument('--camera-side')
    p_cmp.add_argument('--flow-direction')
    p_cmp.add_argument('--style-notes')
    p_cmp.add_argument('--shots', help='Optional shots JSON path for batch storyboard compilation')
    p_cmp.add_argument('--cast-bible', help='Optional cast-bible.json path for batch validation')
    p_cmp.add_argument('--out', help='Optional new JSON output path')

    p_lint = sub.add_parser('lint', help='Lint prompt hygiene, camera conflicts, medium leakage, model rules, and storyboard blocking')
    p_lint.add_argument('--prompt')
    p_lint.add_argument('--model', choices=SUPPORTED_MODELS)
    p_lint.add_argument('--medium', choices=SUPPORTED_MEDIA)
    p_lint.add_argument('--duration', type=float)
    p_lint.add_argument('--aspect')
    p_lint.add_argument('--has-initial-frame', action='store_true')
    p_lint.add_argument('--is-video', action='store_true')
    p_lint.add_argument('--strict-camera', action='store_true')
    p_lint.add_argument('--ref', action='append', default=[])
    p_lint.add_argument('--cast-bible')
    p_lint.add_argument('--shots')

    args = parser.parse_args()
    try:
        dispatch = {'list': cmd_list, 'compile': cmd_compile, 'lint': cmd_lint}
        result = dispatch[args.command](args)
        editor.emit(result)
        return 2 if isinstance(result, dict) and result.get('status') == 'failed' else 0
    except (ValueError, OSError, KeyError) as exc:
        editor.emit({'status': 'failed', 'error': str(exc)})
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
