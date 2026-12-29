"""Executable genre style profiles: canvas, grading, loudness presets, recipe allow/deny policies, and starter plan scaffolding."""
import argparse
import json
import sys
import tempfile
from pathlib import Path

import runtime_core as core

EMOTION_MIN_RANGE = 2.0
TROUGH_SILENCE_MIN_S = 0.8
TROUGH_SEARCH_S = 3.0

STYLE_PROFILES = {
    'anime_mix': {
        'label': '漫剪与高密度节奏混剪',
        'source_doc': 'styles/anime-mix.md',
        'canvas': {'width': 1920, 'height': 1080, 'fps': 30.0},
        'loudness_preset': 'streaming',
        'theme': 'brutalist_kinetic',
        'caption_style': 'brutalist_impact',
        'grading_preset': 'idol_stage_rosy',
        'preferred_transitions': ['whip', 'velocity_cut', 'diagonal_slice_shear', 'suction_shake', 'rotating_jaws'],
        'preferred_recipes': [
            'beat_flash', 'impact_punch', 'kinetic_text', 'kinetic_slam_cut', 'kinetic_brutalist_type',
            'zone_matte_motion', 'subject_interleave_stage', 'progressive_split_reveal', 'text_video_knockout',
        ],
        'forbidden_recipes': [],
        'art_direction': {
            'typography': '超粗压缩显示体（OpenEditDisplay）+ 高反差斜切反白色块，0px 直角',
            'palette_mood': '暗黑底 #080808 + 荧光酸黄 #D9FF00 / 警戒红 #FF3B30 瞬时爆发',
            'pacing_signature': '高密 0.3–1.2s 连击配 2–4s 动作起势蓄力，严禁均匀节拍平铺',
            'visual_signature': '文字穿主体背后、反白闪切撞屏、速度坡道不断势',
            'catalog_queries': ['kinetic typography', 'impact transition', 'glitch flash'],
            'avoid_cliches': '禁圆角玻璃框、蓝黑仪表盘配色与软绵绵匀速淡入淡出',
        },
        'audit_policy': {
            'max_hard_cut_ratio': 0.70,
            'allow_light_ui_blowout': False,
            'max_metronome_streak': 3,
            'max_concurrent_text': 2,
            'wall_of_sound_limit_s': 40.0,
            'require_delayed_bgm_open': False,
            'strip_trailing_periods': False,
            'forbid_web_ui_chrome': True,
            'forbid_caption_stroke_swallow': True,
        },
    },
    'lyrical_mv': {
        'label': '抒情与空间羁绊 MV',
        'source_doc': 'styles/anime-mix.md',
        'canvas': {'width': 1920, 'height': 1080, 'fps': 24.0},
        'loudness_preset': 'streaming',
        'theme': 'film_noir_warm',
        'caption_style': 'cinema_clean',
        'grading_preset': 'high_key_dreamy',
        'preferred_transitions': [
            'Cross Dissolve', 'luma_highlight', 'luma_shadow', 'wind',
            'ripple', 'crystal_prism_dissolve', 'burn', 'organic_diagonal_wipe',
        ],
        'preferred_recipes': ['cinematic_bars', 'editorial_title_bleed', 'spatial_lyrics_3d'],
        'forbidden_recipes': ['filmstrip_reel', 'title_card', 'kpi_bar_chart', 'beat_flash', 'fancy_callout'],
        'art_direction': {
            'typography': '思源宋体（OpenEditSerif）宽字距留白排印，无框透明直叠画面',
            'palette_mood': '影院炭黑 #09090B + 暖钨琥珀 #D98A4E / 象牙米白 #EDE6D6',
            'pacing_signature': '长镜情绪沉吟 3.5–8s 与情绪节点亮度溶入呼吸交错',
            'visual_signature': '大羽化亮度/暗影蒙版、轻 Halation 光晕、克制微颗粒吃进底片',
            'catalog_queries': ['lyric reveal', 'light leak', 'film grain'],
            'avoid_cliches': '禁圆角字幕框、荧光蓝发光字与无因果抖动闪白',
        },
        'audit_policy': {
            'min_climax_hold_s': 3.5,
            'allow_light_ui_blowout': False,
            'max_concurrent_text': 2,
            'wall_of_sound_limit_s': 45.0,
            'require_delayed_bgm_open': False,
            'strip_trailing_periods': False,
            'forbid_web_ui_chrome': True,
            'forbid_caption_stroke_swallow': True,
        },
    },
    'vlog': {
        'label': '慢节奏与生活旅行 Vlog',
        'source_doc': 'styles/vlog.md',
        'canvas': {'width': 1920, 'height': 1080, 'fps': 30.0},
        'loudness_preset': 'streaming',
        'theme': 'swiss_editorial',
        'caption_style': 'editorial_minimal',
        'grading_preset': 'editorial_portra_warm',
        'preferred_transitions': ['Cross Dissolve', 'wipe_transition'],
        'preferred_recipes': ['editorial_title', 'editorial_title_bleed', 'minimal_lower_third_editorial', 'viewfinder_hud', 'polaroid_grid'],
        'forbidden_recipes': ['neon_strobe', 'fancy_callout'],
        'art_direction': {
            'typography': '瑞士杂志衬线主标 + 等宽时间/地点小标（OpenEditMono），左对齐不对称留白',
            'palette_mood': '暖纸米白 #F4F0E8 + 朱砂红点缀 #E6392A / 炭墨 #121212',
            'pacing_signature': '环境空镜开篇 3–5s 留呼吸，快切蒙太奇段 0.8–1.5s 提神',
            'visual_signature': '1px 细线章节分隔、胶片感暖调与真实环境音先入',
            'catalog_queries': ['editorial title', 'lower third', 'polaroid collage'],
            'avoid_cliches': '禁企业蓝白下三分之一条与满屏黑体大字贴片',
        },
        'audit_policy': {
            'require_delayed_bgm_open': True,
            'max_info_clip_s': 2.5,
            'max_heavy_opening_transitions': 1,
            'max_concurrent_text': 2,
            'wall_of_sound_limit_s': 40.0,
            'allow_light_ui_blowout': False,
            'strip_trailing_periods': False,
            'forbid_web_ui_chrome': True,
            'forbid_caption_stroke_swallow': True,
        },
    },
    'explainer_vertical': {
        'label': '竖屏精品与网感口播',
        'source_doc': 'styles/explainer.md',
        'canvas': {'width': 1080, 'height': 1920, 'fps': 30.0},
        'loudness_preset': 'podcast',
        'theme': 'mixed_media_zine',
        'caption_style': 'creator_kinetic',
        'grading_preset': 'editorial_portra_warm',
        'caption_y': -0.78,
        'preferred_transitions': ['Cross Dissolve', 'wipe_transition'],
        'preferred_recipes': [
            'mixed_media_cutout_burst', 'kinetic_brutalist_type', 'two_tier_keyword_callout',
            'vertical_chapter_rail', 'reaction_circle_pip', 'editorial_collage_card',
            'minimal_lower_third_editorial',
        ],
        'forbidden_recipes': [],
        'art_direction': {
            'typography': '强对比粗黑大字 + 手写笔触批注（OpenEditBrush）+ 撕纸拼贴标签',
            'palette_mood': '复古报刊米白 #F2E9D8 + 炭黑墨 #171614 + 印章红 #E53E30 / 荧光黄 #F7DF4C',
            'pacing_signature': '前 2s 反差钩子快切，每 4–6s 插入 B-roll 或定格撕纸打断单调',
            'visual_signature': '12fps 定格步进拼贴、手绘划重点笔触、全屏↔人像双向切换',
            'catalog_queries': ['caption slam', 'collage cutout', 'kinetic type'],
            'avoid_cliches': '禁整片静态 PPT 截图、Tailwind 蓝紫渐变卡片盒',
        },
        'audit_policy': {
            'max_concurrent_text': 2,
            'max_heavy_opening_transitions': 2,
            'sfx_spam_min_interval_s': 4.0,
            'max_info_clip_s': 2.5,
            'allow_light_ui_blowout': False,
            'require_delayed_bgm_open': False,
            'strip_trailing_periods': True,
            'forbid_web_ui_chrome': True,
            'forbid_caption_stroke_swallow': True,
        },
    },
    'commercial': {
        'label': '商业大片、产品发布与时尚穿搭',
        'source_doc': 'styles/commercial.md',
        'canvas': {'width': 1920, 'height': 1080, 'fps': 30.0},
        'loudness_preset': 'streaming_aac',
        'theme': 'luxury_minimal',
        'caption_style': 'luxury_serif',
        'grading_preset': 'luxury_obsidian_clean',
        'preferred_transitions': [
            'luma_highlight', 'organic_diagonal_wipe', 'burn',
            'crystal_prism_dissolve', 'anamorphic_whip',
        ],
        'preferred_recipes': [
            'editorial_title_bleed', 'minimal_lower_third_editorial', 'editorial_title',
            'frosted_glass_tag', 'portal_mirror_composite', 'ghost_clone_echo',
            'match_cut_mask_wipe', 'kpi_counter_banner', 'kinetic_ui_title',
        ],
        'forbidden_recipes': [],
        'art_direction': {
            'typography': '高奢细衬线主标 + 宽字距极简副标，出血/偏轴构图，无边框',
            'palette_mood': '黑曜石 #0C0C0E + 香槟哑金 #C8B08A / 柔象牙 #F8F7F4',
            'pacing_signature': '慢镜质感展示与 0.4–0.8s 材质微距急切强反差',
            'visual_signature': '无框印刷排印、轻薄柔光渐变托底、真实光学高光与阴影呼吸',
            'catalog_queries': ['luxury title', 'minimal reveal', 'editorial flash'],
            'avoid_cliches': '禁重边框圆角框、荧光青外发光与居中死板企业 PPT 卡',
        },
        'audit_policy': {
            'allow_light_ui_blowout': True,
            'strip_trailing_periods': True,
            'forbid_caption_stroke_swallow': True,
            'max_hard_cut_ratio': 0.65,
            'max_concurrent_text': 2,
            'wall_of_sound_limit_s': 45.0,
            'require_delayed_bgm_open': False,
            'forbid_web_ui_chrome': True,
        },
    },
    'documentary': {
        'label': '纪录片、纪实与深度访谈',
        'source_doc': 'styles/documentary.md',
        'canvas': {'width': 1920, 'height': 1080, 'fps': 25.0},
        'loudness_preset': 'broadcast',
        'theme': 'swiss_editorial',
        'caption_style': 'doc_quiet',
        'grading_preset': 'kodak_2383_cinema',
        'preferred_transitions': ['Cross Dissolve'],
        'preferred_recipes': ['minimal_lower_third_editorial', 'editorial_title_bleed', 'editorial_title', 'cinematic_bars', 'editorial_card', 'milestone_progress'],
        'forbidden_recipes': ['beat_flash', 'impact_punch', 'velocity_cut', 'fancy_callout'],
        'art_direction': {
            'typography': '理性衬线标题 + 等宽档案编号（OpenEditMono），左对齐网格',
            'palette_mood': '档案纸白 #F4F0E8 + 克制朱砂/灰金标注',
            'pacing_signature': '克制凝视镜头 4–8s 承载信息，以声桥 J/L-cut 缝合时空',
            'visual_signature': '无边框档案排版、1px 细线时间码与轻微胶片颗粒',
            'catalog_queries': ['documentary lower third', 'editorial title', 'archive'],
            'avoid_cliches': '禁综艺花字、蓝底电视台式色条下三分之一框',
        },
        'audit_policy': {
            'max_heavy_opening_transitions': 1,
            'max_concurrent_text': 2,
            'wall_of_sound_limit_s': 45.0,
            'allow_light_ui_blowout': False,
            'require_delayed_bgm_open': False,
            'strip_trailing_periods': False,
            'forbid_web_ui_chrome': True,
            'forbid_caption_stroke_swallow': True,
        },
    },
    'short_drama': {
        'label': '竖屏微短剧与强情绪反转剧',
        'source_doc': 'short-drama.md',
        'canvas': {'width': 1080, 'height': 1920, 'fps': 30.0},
        'loudness_preset': 'streaming',
        'theme': 'film_noir_warm',
        'caption_style': 'cinema_clean',
        'grading_preset': 'kodak_2383_cinema',
        'caption_y': -0.48,
        'preferred_transitions': ['Cross Dissolve', 'velocity_cut', 'whip'],
        'preferred_recipes': ['progressive_split_reveal', 'editorial_title_bleed', 'kinetic_slam_cut', 'keyword_callout', 'two_tier_keyword_callout'],
        'forbidden_recipes': ['kpi_bar_chart', 'candlestick_chart', 'viewfinder_hud', 'filmstrip_reel'],
        'art_direction': {
            'typography': '冷冽粗黑/衬线高反差戏剧字，避开 9:16 底部UI遮挡区',
            'palette_mood': '冷炭底 #09090B + 绯红危机 #B83227 / 暖钨焦糖 #D98A4E',
            'pacing_signature': '首切 ≤3.5s 抛冲突，反转瞬间用 0.5–1s 急切与静默形成落差',
            'visual_signature': '低机位压迫特写、暗部氛围与高表现力原声喘息',
            'catalog_queries': ['dramatic title', 'slam cut', 'split screen'],
            'avoid_cliches': '禁站桩正拍三脚架、廉价白边大粗字遮脸与均匀慢放',
        },
        'audit_policy': {
            'require_aspect': 'vertical',
            'max_opening_cut_s': 3.5,
            'require_9_16_safe_zone': True,
            'strip_trailing_periods': True,
            'max_concurrent_text': 2,
            'allow_light_ui_blowout': False,
            'require_delayed_bgm_open': False,
            'require_emotion_curve': True,
            'forbid_web_ui_chrome': True,
            'forbid_caption_stroke_swallow': True,
        },
    },
    'corporate_promo': {
        'label': '企业宣传片、智造工厂与政企片',
        'source_doc': 'corporate-promo.md',
        'canvas': {'width': 1920, 'height': 1080, 'fps': 25.0},
        'loudness_preset': 'streaming_aac',
        'theme': 'luxury_minimal',
        'caption_style': 'editorial_minimal',
        'grading_preset': 'editorial_portra_warm',
        'preferred_transitions': ['Cross Dissolve'],
        'preferred_recipes': ['minimal_lower_third_editorial', 'editorial_title_bleed', 'editorial_title', 'kinetic_text', 'line_draw'],
        'forbidden_recipes': ['beat_flash', 'neon_strobe', 'impact_punch', 'fancy_callout', 'velocity_cut'],
        'art_direction': {
            'typography': '现代无衬线/衬线大字级留白，配 1px 精密测绘细线与等宽数据',
            'palette_mood': '深炭 #0C0C0E + 暖香槟金 #C8B08A / 雾白 #E8E4DC',
            'pacing_signature': '稳健大气硬切 ≥85%，关键实力数据段适度停留 2.5–4s',
            'visual_signature': '去 PPT 化的克制建筑感排版、柔和暗渐变托字、自然光影统一',
            'catalog_queries': ['corporate minimal', 'clean lower third', 'line reveal'],
            'avoid_cliches': '禁“科技蓝渐变”光效、旋转地球与满屏圆角白框数据卡',
        },
        'audit_policy': {
            'require_aspect': 'horizontal',
            'min_hard_cut_ratio': 0.85,
            'max_shader_transitions': 4,
            'forbid_scene_bounce': True,
            'strip_trailing_periods': True,
            'allow_light_ui_blowout': True,
            'require_delayed_bgm_open': False,
            'forbid_web_ui_chrome': True,
            'forbid_caption_stroke_swallow': True,
        },
    },
    'product_promo': {
        'label': '3C 硬件商业片与旗舰产品广告',
        'source_doc': 'product-promo.md',
        'canvas': {'width': 1920, 'height': 1080, 'fps': 30.0},
        'loudness_preset': 'streaming_aac',
        'theme': 'luxury_minimal',
        'caption_style': 'luxury_serif',
        'grading_preset': 'luxury_obsidian_clean',
        'preferred_transitions': ['velocity_cut', 'luma_highlight', 'burn', 'organic_diagonal_wipe', 'crystal_prism_dissolve'],
        'preferred_recipes': [
            'editorial_title_bleed', 'minimal_lower_third_editorial', 'kinetic_ui_title',
            'ui_flow_stage', 'magic_bento_beam', 'spotlight_reveal', 'comparison_table', 'frosted_glass_tag',
        ],
        'forbidden_recipes': ['fancy_callout', 'neon_strobe'],
        'art_direction': {
            'typography': '极简高对比几何显示体 + 精密等宽规格数字，留白 ≥40%',
            'palette_mood': '黑曜石 #0C0C0E + 钛金香槟 #C8B08A / 纯净象牙 #F8F7F4',
            'pacing_signature': '慢镜工艺凝视（3s+）与重拍微距快切（0.3–0.6s）形成呼吸落差',
            'visual_signature': '无框参数排印、SVG 精确引导线、棚拍 HDRI 统一高光质感',
            'catalog_queries': ['product reveal', 'apple minimal', 'kinetic spec'],
            'avoid_cliches': '禁廉价霓虹发光框、Tailwind 蓝紫卡片与平庸居中字幕条',
        },
        'audit_policy': {
            'require_aspect': 'horizontal',
            'require_rhythm_contrast': True,
            'allow_light_ui_blowout': True,
            'strip_trailing_periods': True,
            'max_concurrent_text': 2,
            'require_delayed_bgm_open': False,
            'forbid_web_ui_chrome': True,
            'forbid_caption_stroke_swallow': True,
        },
    },
    'explainer_horizontal': {
        'label': '16:9 横屏知识解说与发布会口播',
        'source_doc': 'styles/explainer.md',
        'canvas': {'width': 1920, 'height': 1080, 'fps': 30.0},
        'loudness_preset': 'podcast',
        'theme': 'swiss_editorial',
        'caption_style': 'editorial_minimal',
        'grading_preset': 'editorial_portra_warm',
        'preferred_transitions': ['Cross Dissolve', 'wipe_transition'],
        'preferred_recipes': [
            'mixed_media_cutout_burst', 'editorial_title_bleed', 'minimal_lower_third_editorial',
            'kpi_bar_chart', 'comparison_table', 'magic_bento_beam', 'ui_flow_stage',
            'kinetic_ui_title', 'editorial_collage_card',
        ],
        'forbidden_recipes': ['neon_strobe', 'impact_punch'],
        'art_direction': {
            'typography': '杂志衬线大标题 + 清晰现代无衬线正文 + 等宽图表数字',
            'palette_mood': '编辑部暖纸白 #F4F0E8 + 炭黑 #121212 + 醒目朱砂红 #E6392A',
            'pacing_signature': '论点切换处 0.8–1.5s 拼贴/图表节奏提速，核心数据留足阅读窗',
            'visual_signature': '纸感混合媒介拼贴、定格撕纸、动态活视频容器拒绝静图 PPT',
            'catalog_queries': ['chart reveal', 'editorial collage', 'ui showcase'],
            'avoid_cliches': '禁暗蓝仪表盘套娃、每页同一种居中弹字模板',
        },
        'audit_policy': {
            'require_aspect': 'horizontal',
            'allow_light_ui_blowout': True,
            'strip_trailing_periods': True,
            'max_concurrent_text': 2,
            'max_info_clip_s': 2.5,
            'require_delayed_bgm_open': False,
            'forbid_web_ui_chrome': True,
            'forbid_caption_stroke_swallow': True,
        },
    },
    'cinema_trailer': {
        'label': '院线电影预告片与冷青金红悬疑大片',
        'source_doc': 'genre-playbooks.md',
        'canvas': {'width': 1920, 'height': 1080, 'fps': 24.0},
        'loudness_preset': 'streaming',
        'theme': 'film_noir_warm',
        'caption_style': 'cinema_clean',
        'grading_preset': 'brutalist_concrete_punch',
        'preferred_transitions': ['whip_pan', 'anamorphic_whip', 'velocity_cut', 'crystal_prism_dissolve', 'burn', 'flash_white'],
        'preferred_recipes': [
            'cinematic_bars', 'editorial_title_bleed', 'kinetic_slam_cut',
            'subject_interleave_stage', 'text_video_knockout', 'progressive_split_reveal',
            'velocity_cut', 'impact_punch',
        ],
        'forbidden_recipes': ['kpi_bar_chart', 'candlestick_chart', 'kpi_counter_banner', 'milestone_progress', 'ui_flow_stage', 'reaction_circle_pip'],
        'art_direction': {
            'typography': '院线宽银幕大衬线/超粗无框字，字距随镜头缓慢拉展',
            'palette_mood': '影院冷黑 #09090B + 烈日金琥珀 #D98A4E / 压迫暗红 #B83227',
            'pacing_signature': '三段加速度：慢铺垫 → 真空断奏 → 0.25–0.8s 高压连击收尾',
            'visual_signature': '前景穿字 3D 视差、大字镂空透视活视频、气口完整对白重构',
            'catalog_queries': ['trailer title', 'cinematic zoom', 'dark reveal'],
            'avoid_cliches': '禁任何网页 UI 盒/角标/数据条、禁从头炸到尾无静默落差',
        },
        'audit_policy': {
            'require_aspect': 'horizontal',
            'forbid_web_ui_chrome': True,
            'forbid_caption_stroke_swallow': True,
            'forbid_dialogue_cutoff': True,
            'max_concurrent_text': 2,
            'strip_trailing_periods': True,
            'allow_light_ui_blowout': False,
            'require_delayed_bgm_open': False,
        },
    },
    'motion_showreel': {
        'label': '原创视觉动效与工作室炫技宣传片',
        'source_doc': 'camera-transitions-rhythm.md',
        'canvas': {'width': 1920, 'height': 1080, 'fps': 30.0},
        'loudness_preset': 'streaming',
        'theme': 'brutalist_kinetic',
        'caption_style': 'brutalist_impact',
        'grading_preset': 'brutalist_concrete_punch',
        'preferred_transitions': [
            'velocity_cut', 'whip_transition', 'match_cut_mask_wipe',
            'wipe_transition', 'progressive_split_reveal', 'xfade:custom_chevron',
        ],
        'preferred_recipes': [
            'kinetic_brutalist_type', 'kinetic_slam_cut', 'velocity_cut', 'whip_transition',
            'match_cut_mask_wipe', 'wipe_transition', 'progressive_split_reveal',
            'ghost_clone_echo', 'impact_punch', 'beat_flash',
        ],
        'forbidden_recipes': [
            'kpi_bar_chart', 'candlestick_chart', 'kpi_counter_banner',
            'milestone_progress', 'ui_flow_stage', 'reaction_circle_pip', 'lower_third',
        ],
        'art_direction': {
            'typography': '粗犷派满屏巨字 + 反色色块撞屏 + 混合模式吃进底片',
            'palette_mood': '纯黑 #080808 + 酸黄 #D9FF00 / 信号红 #FF3B30',
            'pacing_signature': '后半程加速度递增，硬切 ≤35%，动势跨切点无缝接力',
            'visual_signature': '速度曲线动势桥接、残影分身拖尾、多栏错拍撕裂分屏',
            'catalog_queries': ['brutalist type', 'showreel transition', 'velocity cut'],
            'avoid_cliches': '禁重复源素材、禁呆板静图轮播与常规 Cross Dissolve 堆砌',
        },
        'audit_policy': {
            'require_aspect': 'horizontal',
            'forbid_duplicate_sources': True,
            'max_hard_cut_ratio': 0.35,
            'max_back_half_asl_ratio': 1.45,
            'forbid_web_ui_chrome': True,
            'forbid_caption_stroke_swallow': True,
            'allow_light_ui_blowout': True,
            'require_delayed_bgm_open': False,
            'strip_trailing_periods': False,
        },
    },
    'theatrical_anime': {
        'label': '剧场版双极动漫（空之境界 / 雾山五行双轨）',
        'source_doc': 'styles/anime-mix.md',
        'canvas': {'width': 1920, 'height': 1080, 'fps': 24.0},
        'loudness_preset': 'streaming_aac',
        'theme': 'film_noir_warm',
        'caption_style': 'cinema_clean',
        'grading_preset': 'knk_motivated_noir',
        'preferred_transitions': [
            'Cross Dissolve', 'luma_shadow', 'luma_highlight',
            'velocity_cut', 'flash_white', 'burn',
        ],
        'preferred_recipes': ['cinematic_bars', 'editorial_title_bleed', 'kinetic_slam_cut', 'impact_punch', 'beat_flash'],
        'forbidden_recipes': [
            'kpi_bar_chart', 'candlestick_chart', 'kpi_counter_banner',
            'milestone_progress', 'ui_flow_stage', 'reaction_circle_pip',
            'filmstrip_reel', 'title_card', 'fancy_callout',
        ],
        'art_direction': {
            'typography': '书法笔触/宽字距衬线极简无框标题，绝无盒体包裹',
            'palette_mood': '暗夜青黑 #09090B + 暖钨/绯红动机光源（knk_motivated_noir）',
            'pacing_signature': '文戏 6–9s 深沉凝视与武戏 1.2–2.2s 打击停帧双极反差',
            'visual_signature': '国风泼墨/水墨光学滤镜、打击停帧 3–5 帧、真空静音断奏',
            'catalog_queries': ['anime impact', 'ink wipe', 'cinematic title'],
            'avoid_cliches': '禁平均节奏、禁莫名子弹时间慢放与廉价发光字贴片',
        },
        'track_benchmarks': {
            'quiet_drama': {
                'asl_range_s': [6.0, 9.0],
                'median_s': [2.5, 6.6],
                'max_cpm': 12.0,
                'min_dark_ratio': 0.42,
                'min_dr_db': 30.0,
                'j_cut_ms': [-425, -350],
                'l_cut_ms': [288, 425],
            },
            'action_burst': {
                'asl_range_s': [1.2, 2.2],
                'median_s': [0.8, 1.5],
                'cpm_range': [25.0, 35.0],
                'min_cv': 1.1,
                'hitstop_frames': [3, 5],
                'vacuum_dip_ms': [300, 450],
                'sub_bass_hz': [20, 80],
            },
            'four_beat_thresholds': {
                'quiet_cpm_max': 12.0,
                'choke_s': [1.0, 3.0],
                'choke_db_drop': [-18.0, -10.0],
                'burst_cpm': [28.0, 48.0],
                'drop_quiet_s': 3.0,
            },
        },
        'audit_policy': {
            'require_aspect': 'horizontal',
            'require_bipolar_contrast': True,
            'min_climax_hold_s': 3.5,
            'allow_light_ui_blowout': False,
            'max_concurrent_text': 2,
            'require_delayed_bgm_open': False,
            'strip_trailing_periods': True,
            'forbid_web_ui_chrome': True,
            'forbid_caption_stroke_swallow': True,
            'forbid_dialogue_cutoff': True,
        },
    },
}


_SCAFFOLD_KINETIC_PROFILES = frozenset({'anime_mix', 'motion_showreel', 'cinema_trailer', 'short_drama', 'theatrical_anime'})
_SCAFFOLD_RHYTHM_MULTIPLIERS = {
    'kinetic': (0.74, 0.58, 1.38, 0.66, 1.48, 0.82),
    'editorial': (1.12, 0.78, 1.42, 0.84, 1.26, 0.90),
}


def list_profiles():
    """Return summary metadata for all registered style profiles."""
    return {
        name: {
            'label': cfg['label'],
            'canvas': dict(cfg['canvas']),
            'loudness_preset': cfg['loudness_preset'],
            'theme': cfg['theme'],
            'grading_preset': cfg['grading_preset'],
            'forbidden_recipes': list(cfg['forbidden_recipes']),
        }
        for name, cfg in STYLE_PROFILES.items()
    }


def get_profile(name):
    """Return full configuration dict for a registered style profile."""
    if not isinstance(name, str) or name not in STYLE_PROFILES:
        raise ValueError(f'Unknown style profile: {name!r}; choose from {", ".join(sorted(STYLE_PROFILES))}')
    return STYLE_PROFILES[name]


CREATIVE_MINDSET_PROTOCOL = {
    'guide': 'reference/aesthetic-thinking',
    'core_rule': '配方是死的，思维是活的：先立全片唯一母题与裸片结构，再决定留白减法或定制视觉，拒绝把素材填进预设菜单。',
    'pre_cut_questions': [
        '唯一的 1 秒刺点是什么（观众看完唯一忘不掉的画面或声音瞬间）？',
        '贯穿全片的 1–2 个母题是什么（建立 → 重复 → 变奏 → 高潮打破）？',
        '裸片成立测试：关掉所有字卡、花字、滤镜后，画面顺序与声音本身立得住吗？',
        '哪 1–2 个关键高光镜拒绝现成配方，值得专门定制或极致留白？',
    ],
    'four_cuts_before_export': [
        '砍安全开场：枪毙第一直觉的“全景慢推 + 居中片名 + 淡入 BGM”套路。',
        '砍 30% 多余包装：删掉所有“去掉后情绪与信息不降反升”的字卡、滤镜与转场。',
        '撕开最平的 10 秒：用速度反差、大跨度跳切、抽声静默或留白打破均匀催眠感。',
        '检母题闭环：结尾是否呼应、递进或反转开头母题，而非居中贴一行结束语。',
    ],
}


CASE_REFERENCE_GUIDANCE_BY_PROFILE = {
    'short_drama': {
        'level': 'reference',
        'guide': 'reference/cases/creative-cases',
        'query': 'SansanYe 玉佩匹配剪辑 低质场景图 多机位空景',
        'planning': '用核心道具跨时空同位传信息；先做多机位无人物空景定空间与入画后果（一次性低一致性镜宁纯词不喂低质场景图）；正剧守单点高光，避高饱和滥光。',
        'review': '逐切核对道具方位/手势与信息变化、切点前后空间逻辑与妆造是否漂移（仅人工参考，不替代视听判断）。',
    },
    'lyrical_mv': {
        'level': 'reference',
        'guide': 'reference/cases/creative-cases',
        'query': 'SansanYe 霓虹肤色 色彩弧线 双时间线光学',
        'planning': '高饱和夜景/MV 守「中性白光保肤色、彩色实景灯仅染环境」防脸发紫脏色；以情绪弧线或双时间线区分镜头光学语言与色域。',
        'review': '逐切核对人物肤色与环境彩灯是否隔离干净、双时间线光学与情绪弧线是否一目了然。',
    },
    'cinema_trailer': {
        'level': 'reference',
        'guide': 'reference/cases/creative-cases',
        'query': 'SansanYe 手绘分镜 白模站位 灰度深度视频',
        'planning': '先立唯一视觉母题与宽幅纵深；复杂多人站位或极端运镜优先用白模（openedit whitebox）或灰度深度视频（openedit depth）并显式隔离外观光色。',
        'review': '核对跨景别人物/建筑比例稳定度、标题主副层级与镜头内叠字在动态画面上的可读性。',
    },
    'vlog': {
        'level': 'reference',
        'guide': 'reference/cases/creative-cases',
        'query': 'SansanYe 真人感 直闪定格 皮肤微瑕',
        'planning': '优先实拍感空景并核查地面落脚空间防穿帮；保留皮肤微瑕/碎发拒过度磨皮；可用粗糙手持动态踩重拍切高清直闪定格拉反差。',
        'review': '核对动态切直闪定格回接人物动作与手势是否顺滑、脚下支撑面与手持道具无悬浮穿帮。',
    },
    'commercial': {
        'level': 'reference',
        'guide': 'reference/cases/creative-cases',
        'query': 'SansanYe 商业 TVC Logo 独立层 多图参考权限',
        'planning': '实景门头/场地先洗无人物多角度空景；客户品牌 Logo 与日期净底独立图层处理（或 EffectCraft/HyperFrames 透明叠层）禁 AI 重绘文字；多图参考显式拆分身份/姿势/环境权限。',
        'review': '1:1 复核品牌字形/日期、产品反光与接触影，确认多图参考未发生串脸、串服或背景串色。',
    },
}

CASE_REFERENCE_GUIDANCE_BY_GENRE = {
    'short_drama': CASE_REFERENCE_GUIDANCE_BY_PROFILE['short_drama'],
    'explainer_mv_trailer': {
        'level': 'reference',
        'guide': 'reference/cases/creative-cases',
        'query': 'SansanYe 霓虹肤色 手绘分镜 白模站位',
        'planning': '仅适用于 MV 与预告片段落（口播/科普段按讲解规范执行）：高饱和夜景守中性肤光与环境彩灯分工，复杂运镜或站位用白模/灰度深度图约束并按情绪推进色域。',
        'review': 'MV/预告段逐切查人物肤色是否被彩灯染脏、时间线与片名层级是否可辨。',
    },
    'ecommerce_ugc': CASE_REFERENCE_GUIDANCE_BY_PROFILE['vlog'],
    'fashion_luxury': {
        'level': 'reference',
        'guide': 'reference/cases/creative-cases',
        'query': 'SansanYe 多图参考权限 霓虹肤色 皮肤微瑕',
        'planning': '多图参考显式拆分身份/姿势/环境权限（动作图明写只参考动作构图、不参考人脸服装场景）；夜景造型守中性白光保肤色、彩色灯仅染环境。',
        'review': '逐镜核对多图参考是否串脸串服、脚下接触影与高光反光是否自然贴合实景。',
    },
    'beauty_cosmetics': {
        'level': 'reference',
        'guide': 'reference/cases/creative-cases',
        'query': 'SansanYe 皮肤微瑕 多图参考权限 商业 TVC',
        'planning': '特写坚持自然毛孔与克制柔焦（拒塑料磨皮），产品瓶身与文字标识独立资产层保护，多图生片拆分身份/姿势/环境权限。',
        'review': '1:1 复核肤质肌理真实度、产品字形反光与手持接触区无畸变。',
    },
    'corporate_promo': {
        'level': 'reference',
        'guide': 'reference/cases/creative-cases',
        'query': 'SansanYe 商业 TVC Logo 独立层 多机位空景',
        'planning': '真实门头与场地先洗无人物多角度空景锁结构，客户品牌 Logo/日期净底独立图层或代码透明叠层单独演绎，严禁 AI 重绘商用字形。',
        'review': '1:1 复核门头/Logo 字形与日期无误、实景透视与环境反光自然。',
    },
}


def get_profile_case_guidance(profile_name):
    """Return optional reference-tier case guidance for applicable style profiles."""
    item = CASE_REFERENCE_GUIDANCE_BY_PROFILE.get(str(profile_name or '').strip())
    return dict(item) if item else None


def get_genre_case_guidance(genre_name):
    """Return optional reference-tier case guidance for applicable prompt-craft genres."""
    item = CASE_REFERENCE_GUIDANCE_BY_GENRE.get(str(genre_name or '').strip())
    return dict(item) if item else None


def profile_action_card(profile_name, *, include_knowledge=True):
    """Return a compact, ready-to-use开工 action card for a style profile."""
    cfg = get_profile(profile_name)
    policy = cfg['audit_policy']
    key_rules = [
        f"思维先于配方：{CREATIVE_MINDSET_PROTOCOL['core_rule']}（详见 reference/aesthetic-thinking）",
        '动刀前先定 1 秒刺点、1–2 个母题与裸片成立测试；1–2 个高光镜优先定制或极致留白，不套模板',
    ]
    if policy.get('require_aspect'):
        key_rules.append(f"画幅锁定 {policy['require_aspect']}（{cfg['canvas']['width']}x{cfg['canvas']['height']}@{cfg['canvas']['fps']:g}fps）")
    if policy.get('require_bipolar_contrast'):
        key_rules.append('文武双轨分治：文戏 ASL 6–9s / 暗部 ≥42% / DR ≥30dB，武戏 ASL 1.2–2.2s / 25–35 刀/分 / CV ≥1.1')
        key_rules.append('打击感走非破坏配方：speed_curve=hitstop + shader_fx=wushan_hitstop_impact + audio-master --impact-dip --sub-hit')
        key_rules.append('近 85% 切点错位：J-cut 提前 350–425ms / L-cut 延后 288–425ms')
    if policy.get('max_opening_cut_s'):
        key_rules.append(f"首切 ≤{policy['max_opening_cut_s']}s")
    if policy.get('require_9_16_safe_zone'):
        key_rules.append('字幕避开 9:16 平台上下遮挡区（建议 y=-0.48）')
    if policy.get('require_emotion_curve'):
        key_rules.append('填写 plan.emotion_curve 且情绪谷底配 ≥0.8s 音乐静默')
    if policy.get('min_hard_cut_ratio'):
        key_rules.append(f"硬切占比 ≥{int(float(policy['min_hard_cut_ratio']) * 100)}%")
    if policy.get('forbid_duplicate_sources'):
        key_rules.append('主轨零重复源片')
    if policy.get('forbid_web_ui_chrome'):
        key_rules.append('禁 AI 网页 UI 卡片盒/仪表盘角标，用无框排版')
    if policy.get('strip_trailing_periods'):
        key_rules.append('字幕清句末中文句号')
    if cfg.get('grading_preset'):
        key_rules.append(f"默认调色预设 {cfg['grading_preset']}，响度母带 {cfg['loudness_preset']}")
    caption_style_name = cfg.get('caption_style') or 'cinema_clean'
    caption_style_spec = None
    try:
        import captions
        if caption_style_name in captions.CAPTION_STYLES:
            caption_style_spec = dict(captions.CAPTION_STYLES[caption_style_name])
    except (ImportError, AttributeError):
        caption_style_spec = None
    art_dir = dict(cfg.get('art_direction') or {})
    if art_dir.get('typography'):
        key_rules.append(f"当代排印：{art_dir['typography']}")
    if art_dir.get('avoid_cliches'):
        key_rules.append(f"反老套：{art_dir['avoid_cliches']}")
    if art_dir.get('catalog_queries'):
        qs = ' / '.join(art_dir['catalog_queries'])
        key_rules.append(f"先检索 452 组件库再手搓：openedit hyperframes-catalog --query <{qs}>")
    out = {
        'profile': profile_name,
        'label': cfg['label'],
        'theme': cfg['theme'],
        'caption_style': caption_style_name,
        'caption_style_preset': caption_style_spec,
        'canvas': dict(cfg['canvas']),
        'grading_preset': cfg['grading_preset'],
        'loudness_preset': cfg['loudness_preset'],
        'preferred_recipes': list(cfg['preferred_recipes']),
        'forbidden_recipes': list(cfg['forbidden_recipes']),
        'art_direction': art_dir,
        'key_rules': key_rules,
        'creative_mindset': CREATIVE_MINDSET_PROTOCOL,
        'source_doc': cfg['source_doc'],
    }
    case_guidance = get_profile_case_guidance(profile_name)
    if case_guidance is not None:
        out['case_guidance'] = case_guidance
    if include_knowledge:
        import knowledge_router
        out['knowledge_review'] = knowledge_router.route_knowledge(
            style_profile=profile_name, stage='edit', include_per_shot=False,
        )
    return out


def evaluate_plan_against_profile(plan, profile_name, *, caption_qc=None, visual_qc=None, editorial_qc=None, duplicate_sources=None, connection_qc=None, plan_dir=None):
    """Check an edit plan against genre-specific style discipline policies."""
    cfg = get_profile(profile_name)
    policy = cfg['audit_policy']
    forbidden = set(cfg['forbidden_recipes'])
    violations = []
    warnings = []
    canvas = plan.get('canvas') or {}
    cw = float(canvas.get('width') or cfg['canvas']['width'])
    ch = float(canvas.get('height') or cfg['canvas']['height'])
    mt = str(plan.get('main_track') or 'video')
    v1 = [c for c in (plan.get('clips') or []) if isinstance(c, dict) and c.get('track', 'video') == mt]

    used_forbidden = sorted({
        str(ov.get('recipe')) for ov in (plan.get('overlays') or [])
        if isinstance(ov, dict) and ov.get('recipe') in forbidden
    })
    if used_forbidden:
        msg = f'Profile {profile_name} forbids decorative overlay recipe(s): {", ".join(used_forbidden)}'
        violations.append({'rule': 'forbidden_recipes', 'items': used_forbidden})
        warnings.append(msg)

    req_aspect = policy.get('require_aspect')
    if req_aspect == 'vertical' and cw >= ch:
        msg = f'Profile {profile_name} requires vertical canvas (got {int(cw)}x{int(ch)}).'
        violations.append({'rule': 'aspect_mismatch', 'canvas': [int(cw), int(ch)]})
        warnings.append(msg)
    elif req_aspect == 'horizontal' and cw <= ch:
        msg = f'Profile {profile_name} requires horizontal canvas (got {int(cw)}x{int(ch)}).'
        violations.append({'rule': 'aspect_mismatch', 'canvas': [int(cw), int(ch)]})
        warnings.append(msg)

    if policy.get('require_delayed_bgm_open'):
        music_items = [a for a in (plan.get('audio') or []) if isinstance(a, dict) and a.get('track') == 'music']
        immediate = []
        for a in music_items:
            if float(a.get('start', 0.0)) < 1.0:
                base_v = max(1e-4, float(a.get('volume', 1.0)))
                kfs = a.get('keyframes') or []
                starts_silent = bool(kfs and float(kfs[0].get('value', base_v)) <= 0.1 * base_v)
                if not starts_silent:
                    immediate.append(Path(str(a.get('path', 'music'))).name)
        if immediate:
            msg = f'Profile {profile_name} recommends delayed BGM open (>=1.0s ambience/VO cold open before music enters).'
            violations.append({'rule': 'delayed_bgm_open', 'items': immediate})
            warnings.append(msg)

    max_open = policy.get('max_opening_cut_s')
    if max_open is not None and v1 and float(v1[0].get('duration', 0.0)) > float(max_open):
        dur0 = round(float(v1[0].get('duration', 0.0)), 3)
        msg = f'Profile {profile_name} expects an opening cut within <= {max_open}s (first clip is {dur0}s).'
        violations.append({'rule': 'slow_opening_hook', 'duration': dur0, 'max': float(max_open)})
        warnings.append(msg)

    if policy.get('require_9_16_safe_zone'):
        unsafe_caps = []
        for idx, cap in enumerate(plan.get('captions') or []):
            if not isinstance(cap, dict):
                continue
            pos = cap.get('position')
            if isinstance(pos, (list, tuple)) and len(pos) >= 2:
                screen_y = float(pos[1]) / max(1.0, ch)
            else:
                screen_y = (1.0 - float(cap.get('y', -0.7))) * 0.5
            if screen_y > 0.78 or screen_y < 0.12:
                unsafe_caps.append({'index': idx, 'screen_y_pct': round(screen_y, 3)})
        if unsafe_caps:
            msg = (
                f'Profile {profile_name}: {len(unsafe_caps)} caption(s) fall in 9:16 platform UI deadzone '
                '(top 12% or bottom 22%; place dialogue around y=-0.48 i.e. 72%-78% height).'
            )
            violations.append({'rule': 'platform_safe_zone', 'items': unsafe_caps})
            warnings.append(msg)

    min_hc = policy.get('min_hard_cut_ratio')
    if min_hc is not None and len(v1) >= 4:
        tr_count = sum(
            1 for c in v1
            if isinstance(c.get('transition'), dict) and c['transition'].get('name') not in (None, 'cut', 'hard_cut')
        )
        hc_ratio = (len(v1) - tr_count) / len(v1)
        if hc_ratio < float(min_hc):
            msg = f'Profile {profile_name} expects >= {int(float(min_hc) * 100)}% clean hard cuts (got {int(hc_ratio * 100)}%).'
            violations.append({'rule': 'low_hard_cut_ratio', 'ratio': round(hc_ratio, 3), 'required': float(min_hc)})
            warnings.append(msg)

    max_sh = policy.get('max_shader_transitions')
    if max_sh is not None:
        tr_clips = sum(
            1 for c in v1
            if isinstance(c.get('transition'), dict) and c['transition'].get('name') not in (None, 'cut', 'hard_cut')
        )
        tr_ovs = sum(
            1 for ov in (plan.get('overlays') or [])
            if isinstance(ov, dict) and ov.get('recipe') in ('wipe_transition', 'whip_transition', 'velocity_cut', 'impact_punch', 'match_cut_mask_wipe')
        )
        if tr_clips + tr_ovs > int(max_sh):
            msg = f'Profile {profile_name} limits special transitions to <= {int(max_sh)} across the cut (got {tr_clips + tr_ovs}).'
            violations.append({'rule': 'excess_shader_transitions', 'count': tr_clips + tr_ovs, 'max': int(max_sh)})
            warnings.append(msg)

    if policy.get('forbid_scene_bounce') and editorial_qc:
        bounces = (editorial_qc.get('shot_group_and_scale') or {}).get('orphan_scene_bounces') or []
        if bounces:
            msg = f'Profile {profile_name} forbids A->B->A single-shot scene bounces ({len(bounces)} found); group shots by physical space.'
            violations.append({'rule': 'orphan_scene_bounce', 'items': bounces})
            warnings.append(msg)

    if policy.get('require_rhythm_contrast') and len(v1) >= 4:
        durs = [float(c.get('duration', 0.0)) for c in v1 if float(c.get('duration', 0.0)) > 0.0]
        if durs and (max(durs) / max(min(durs), 0.05) < 2.0):
            msg = f'Profile {profile_name} expects contrast between burst cuts and breathing holds (max/min duration < 2.0x across {len(v1)} clips).'
            violations.append({'rule': 'flat_rhythm_contrast', 'min_s': round(min(durs), 3), 'max_s': round(max(durs), 3)})
            warnings.append(msg)

    if v1:
        any_action_durs = []
        for c in v1:
            dur_c = float(c.get('duration', 0.0))
            if dur_c <= 0.0:
                continue
            ed = c.get('editorial')
            t_mode = str(ed.get('track_mode') or '').strip().lower() if isinstance(ed, dict) else ''
            if t_mode in ('action', 'action_burst'):
                any_action_durs.append(dur_c)
        if any_action_durs and max(any_action_durs) > 4.5:
            max_a = max(any_action_durs)
            msg = (
                f'Profile {profile_name} detected uncut action_burst clip ({max_a:.2f}s > 4.5s); '
                'cut fight sequences into 0.6–2.2s action beats instead of pasting uncut long takes.'
            )
            violations.append({'rule': 'action_burst_under_cut', 'max_clip_s': round(max_a, 3), 'ceil_s': 4.5})
            warnings.append(msg)

    if policy.get('require_bipolar_contrast') and v1:
        quiet_durs = []
        action_durs = []
        for c in v1:
            dur_c = float(c.get('duration', 0.0))
            if dur_c <= 0.0:
                continue
            ed = c.get('editorial')
            t_mode = str(ed.get('track_mode') or '').strip().lower() if isinstance(ed, dict) else ''
            if t_mode in ('quiet', 'quiet_drama'):
                quiet_durs.append(dur_c)
            elif t_mode in ('action', 'action_burst'):
                action_durs.append(dur_c)
        if quiet_durs:
            q_asl = sum(quiet_durs) / len(quiet_durs)
            if q_asl < 4.5:
                msg = f'Profile {profile_name} quiet_drama track ASL {q_asl:.2f}s is too frantic (target 6.0–9.0s, floor >=4.5s).'
                violations.append({'rule': 'quiet_track_too_fast', 'asl': round(q_asl, 3), 'min_asl': 4.5})
                warnings.append(msg)
        if action_durs:
            a_asl = sum(action_durs) / len(action_durs)
            if a_asl > 2.6:
                msg = f'Profile {profile_name} action_burst track ASL {a_asl:.2f}s is too sluggish (target 1.2–2.2s, ceil <=2.6s).'
                violations.append({'rule': 'action_track_too_slow', 'asl': round(a_asl, 3), 'max_asl': 2.6})
                warnings.append(msg)
        if len(v1) >= 6 and not (quiet_durs and action_durs):
            durs = [float(c.get('duration', 0.0)) for c in v1 if float(c.get('duration', 0.0)) > 0.0]
            if durs:
                mean_d = sum(durs) / len(durs)
                std_d = (sum((d - mean_d) ** 2 for d in durs) / len(durs)) ** 0.5
                cv = std_d / max(mean_d, 1e-6)
                if cv < 1.10:
                    msg = (
                        f'Profile {profile_name} detected flat rhythm (CV={cv:.2f} < 1.10 across {len(durs)} clips); '
                        'separate quiet_drama (6–9s) and action_burst (1.2–2.2s) beats.'
                    )
                    violations.append({'rule': 'flat_bipolar_rhythm', 'cv': round(cv, 3), 'min_cv': 1.1})
                    warnings.append(msg)
        scope = (visual_qc or {}).get('scope_summary') if isinstance(visual_qc, dict) else None
        if scope and scope.get('median_p50') is not None:
            all_durs = [float(c.get('duration', 0.0)) for c in v1 if float(c.get('duration', 0.0)) > 0.0]
            avg_all = (sum(all_durs) / len(all_durs)) if all_durs else 0.0
            is_quiet_dominant = (len(quiet_durs) >= len(action_durs) and len(quiet_durs) > 0) or avg_all >= 5.0
            if is_quiet_dominant and float(scope['median_p50']) > 155.0:
                msg = (
                    f'Profile {profile_name} quiet drama appears overly bright (median_p50={scope["median_p50"]:.1f} > 155); '
                    'maintain motivated dark shadow mass (target Y<38 >= 42%).'
                )
                violations.append({'rule': 'washed_out_quiet_drama', 'median_p50': round(float(scope['median_p50']), 1), 'max_p50': 155.0})
                warnings.append(msg)

    if policy.get('strip_trailing_periods') and caption_qc and int(caption_qc.get('trailing_period_count') or 0) > 0:
        msg = f'Profile {profile_name} recommends stripping trailing Chinese full-stop periods (found {caption_qc["trailing_period_count"]}).'
        violations.append({'rule': 'trailing_periods', 'count': caption_qc['trailing_period_count']})
        warnings.append(msg)

    if policy.get('forbid_caption_stroke_swallow') and caption_qc and caption_qc.get('stroke_swallow_risks'):
        risks = caption_qc['stroke_swallow_risks']
        msg = (
            f'Profile {profile_name} caught {len(risks)} graphic caption stroke-swallow risk(s) '
            '(thick stroke on regular/small font eats white fill); use bold=True with thin stroke or shadow-only.'
        )
        violations.append({'rule': 'caption_stroke_swallow', 'count': len(risks), 'items': risks})
        warnings.append(msg)

    if policy.get('forbid_web_ui_chrome'):
        typo_qc = (editorial_qc or {}).get('typography_qc')
        if typo_qc is None:
            import audit_project
            typo_qc = audit_project.analyze_overlay_typography_hygiene(plan, plan_dir=plan_dir)
        chrome_hits = list(typo_qc.get('web_ui_chrome_issues') or [])
        blocked_dashboard_recipes = {'kpi_counter_banner', 'milestone_progress', 'ui_flow_stage', 'magic_bento_beam'} - set(cfg.get('preferred_recipes') or ())
        for ov_idx, ov in enumerate(plan.get('overlays') or []):
            if isinstance(ov, dict) and not ov.get('allow_web_ui_chrome') and ov.get('recipe') in blocked_dashboard_recipes:
                chrome_hits.append({'overlay': ov.get('name') or f'overlay_{ov_idx}', 'index': ov_idx, 'kind': f'dashboard_recipe:{ov.get("recipe")}'})
        if chrome_hits:
            msg = (
                f'Profile {profile_name} forbids AI web-UI dashboard chrome ({len(chrome_hits)} hit(s)); '
                'use borderless NotoSerifSC-VF 700-800 print typography and 1px hairlines in natural negative space.'
            )
            violations.append({'rule': 'web_ui_typography_cliche', 'items': chrome_hits})
            warnings.append(msg)

    if policy.get('forbid_dialogue_cutoff'):
        dlg_qc = (editorial_qc or {}).get('dialogue_boundary_qc')
        if dlg_qc is None:
            import audit_project
            dlg_qc = audit_project.analyze_dialogue_boundary_qc(plan)
        if dlg_qc.get('cutoff_risks'):
            risks = dlg_qc['cutoff_risks']
            msg = (
                f'Profile {profile_name} caught {len(risks)} dialogue boundary cutoff risk(s) '
                '(abrupt head/tail RMS without natural pause valley or fade).'
            )
            violations.append({'rule': 'dialogue_mid_syllable_cutoff', 'count': len(risks), 'items': risks})
            warnings.append(msg)

    min_hold = policy.get('min_climax_hold_s')
    if min_hold is not None:
        if len(v1) >= 3 and max((float(c.get('duration', 0.0)) for c in v1), default=0.0) < float(min_hold):
            msg = f'Profile {profile_name} expects a breath/climax hold >= {min_hold}s (none found).'
            violations.append({'rule': 'min_climax_hold_s', 'required': min_hold})
            warnings.append(msg)

    light_exempt = bool(policy.get('allow_light_ui_blowout'))
    if light_exempt and visual_qc and visual_qc.get('blowout_frames'):
        warnings.append(
            f'Profile {profile_name}: light/high-key UI blowout alerts ({len(visual_qc["blowout_frames"])}) are expected '
            'and must not be darkened artificially.'
        )

    if policy.get('forbid_duplicate_sources') and v1:
        dups = duplicate_sources
        if dups is None:
            grouped = {}
            for clip in v1:
                raw_p = str(clip.get('path') or '')
                if Path(raw_p).suffix.lower() in ('.png', '.jpg', '.jpeg', '.bmp', '.webp', '.tif', '.tiff'):
                    continue
                resolved = str(Path(raw_p).resolve())
                grouped.setdefault(resolved, []).append(round(float(clip.get('start', 0.0)), 4))
            dups = [
                {'path': p, 'name': Path(p).name, 'count': len(starts), 'timeline_starts': starts}
                for p, starts in grouped.items() if len(starts) >= 2
            ]
        if dups:
            names = ', '.join(f"{d.get('name', Path(d['path']).name)}x{d['count']}" for d in dups[:6])
            msg = (
                f'Profile {profile_name} forbids repeated main-track worlds/sources '
                f'({len(dups)} reused source(s): {names}).'
            )
            violations.append({'rule': 'duplicate_source_files', 'count': len(dups), 'items': dups})
            warnings.append(msg)

    max_hc_ratio = policy.get('max_hard_cut_ratio')
    if max_hc_ratio is not None and len(v1) >= 4:
        c_qc = connection_qc
        if c_qc is None:
            import audit_project
            c_qc = audit_project._analyze_connection_qc(plan, v1)
        hc_ratio = float(c_qc.get('hard_cut_ratio', 0.0))
        if hc_ratio > float(max_hc_ratio):
            msg = (
                f'Profile {profile_name} limits plain hard cuts to <= {int(float(max_hc_ratio) * 100)}% '
                f'(got {hc_ratio:.0%}: {c_qc.get("hard_cuts", 0)}/{c_qc.get("cuts", 0)}).'
            )
            violations.append({'rule': 'excess_hard_cut_ratio', 'ratio': round(hc_ratio, 3), 'max': float(max_hc_ratio)})
            warnings.append(msg)

    max_bh_ratio = policy.get('max_back_half_asl_ratio')
    if max_bh_ratio is not None and len(v1) >= 8:
        body = sorted(v1, key=lambda c: float(c.get('start', 0.0)))[:-1]
        mid = len(body) // 2
        front_durs = [float(c.get('duration', 0.0)) for c in body[:mid] if float(c.get('duration', 0.0)) > 0.0]
        back_durs = [float(c.get('duration', 0.0)) for c in body[mid:] if float(c.get('duration', 0.0)) > 0.0]
        if front_durs and back_durs:
            asl_front = sum(front_durs) / len(front_durs)
            asl_back = sum(back_durs) / len(back_durs)
            if asl_front > 0.0 and (asl_back / asl_front) > float(max_bh_ratio):
                ratio = asl_back / asl_front
                msg = (
                    f'Profile {profile_name} detected back-half pace collapse '
                    f'(front ASL {asl_front:.2f}s -> back ASL {asl_back:.2f}s, {ratio:.2f}x > {float(max_bh_ratio):.2f}x).'
                )
                violations.append({
                    'rule': 'back_half_pace_collapse',
                    'front_asl': round(asl_front, 3),
                    'back_asl': round(asl_back, 3),
                    'ratio': round(ratio, 3),
                    'max_ratio': float(max_bh_ratio),
                })
                warnings.append(msg)

    _evaluate_emotion_curve(plan, profile_name, policy, violations, warnings)

    out = {
        'profile': profile_name,
        'label': cfg['label'],
        'recommended_loudness_preset': cfg['loudness_preset'],
        'light_ui_blowout_exempt': light_exempt,
        'violations': violations,
        'warnings': warnings,
        'pass_profile_qc': len(violations) == 0,
    }
    case_guidance = get_profile_case_guidance(profile_name)
    if case_guidance is not None:
        out['manual_review'] = {
            'level': case_guidance['level'],
            'blocking': False,
            'guide': case_guidance['guide'],
            'query': case_guidance['query'],
            'checklist': [case_guidance['review']],
        }
    return out


def _evaluate_emotion_curve(plan, profile_name, policy, violations, warnings):
    """Validate story emotion arc contrast, pre-peak trough, and music silence near the trough."""
    curve = plan.get('emotion_curve')
    if not curve:
        if policy.get('require_emotion_curve'):
            violations.append({'rule': 'missing_emotion_curve'})
            warnings.append('请在 plan.emotion_curve 登记逐段情绪强度 1–5')
        return
    pts = [
        (float(p['time']), float(p['intensity']))
        for p in curve
        if isinstance(p, dict) and 'time' in p and 'intensity' in p
    ]
    if not pts:
        return
    intensities = [v for _, v in pts]
    lo, hi = min(intensities), max(intensities)
    if hi - lo < EMOTION_MIN_RANGE:
        violations.append({'rule': 'flat_emotion_curve', 'min': lo, 'max': hi})
        warnings.append(f'Profile {profile_name}: emotion_curve range {hi - lo:.2f} < {EMOTION_MIN_RANGE} (min={lo}, max={hi}).')

    peak_idx = max(i for i, (_, v) in enumerate(pts) if v == hi)
    if not any(v <= hi - EMOTION_MIN_RANGE for _, v in pts[:peak_idx]):
        violations.append({'rule': 'peak_without_preceding_low', 'peak_time': pts[peak_idx][0], 'peak': hi})
        warnings.append(
            f'Profile {profile_name}: emotion_curve peak at {pts[peak_idx][0]}s lacks a preceding low (<= {hi - EMOTION_MIN_RANGE:g}).'
        )

    trough_idx = next(i for i, (_, v) in enumerate(pts) if v == lo)
    t = pts[trough_idx][0]
    music_items = [
        a for a in (plan.get('audio') or [])
        if isinstance(a, dict) and any(k in str(a.get('track', '')).lower() for k in ('music', 'bgm'))
    ]
    if music_items:
        timeline_end = max(
            (float(c.get('start', 0.0)) + float(c.get('duration', 0.0)) for c in (plan.get('clips') or []) if isinstance(c, dict)),
            default=0.0,
        )
        w_start = max(0.0, t - TROUGH_SEARCH_S)
        w_end = min(max(timeline_end, w_start), t + TROUGH_SEARCH_S)
        intervals = []
        for a in music_items:
            s = max(w_start, float(a.get('start', 0.0)))
            e = min(w_end, float(a.get('start', 0.0)) + float(a.get('duration', 0.0)))
            if e > s:
                intervals.append((s, e))
        intervals.sort()
        cursor = w_start
        max_gap = 0.0
        for s, e in intervals:
            if s > cursor:
                max_gap = max(max_gap, s - cursor)
            cursor = max(cursor, e)
        if w_end > cursor:
            max_gap = max(max_gap, w_end - cursor)
        if max_gap + 1e-6 < TROUGH_SILENCE_MIN_S:
            violations.append({'rule': 'no_silence_near_trough', 'trough_time': t, 'max_gap': round(max_gap, 3)})
            warnings.append(
                f'Profile {profile_name}: emotion_curve trough at {t}s lacks >= {TROUGH_SILENCE_MIN_S}s music silence '
                f'(longest gap {round(max_gap, 3)}s).'
            )


def scaffold_plan(profile_name, clips, out_path, *, audio=None, clip_duration=2.5, name=None, rhythm_contrast=True):
    """Build a starter edit-plan.json configured cleanly for a genre profile."""
    cfg = get_profile(profile_name)
    if not clips:
        raise ValueError('scaffold requires at least one --clips media path')
    target_dur = float(core.number(clip_duration, 'clip_duration', 0.1, 120.0))
    out_p = Path(out_path).resolve()
    if out_p.exists() or out_p.is_symlink():
        raise ValueError(f'Output plan already exists: {out_p}')

    use_contrast = bool(rhythm_contrast and len(clips) >= 3)
    pattern = _SCAFFOLD_RHYTHM_MULTIPLIERS['kinetic' if profile_name in _SCAFFOLD_KINETIC_PROFILES else 'editorial']
    caption_style_name = cfg.get('caption_style') or 'cinema_clean'

    plan_clips = []
    cursor = 0.0
    for idx, raw_p in enumerate(clips):
        cp = Path(raw_p).expanduser().resolve()
        info = core.probe(cp)
        if info['kind'] not in ('video', 'image'):
            raise ValueError(f'Expected video or image clip at index {idx}: {cp}')
        raw_target = target_dur * pattern[idx % len(pattern)] if use_contrast else target_dur
        if info['kind'] == 'image':
            dur = max(0.4, raw_target) if use_contrast else raw_target
        else:
            max_src = max(0.1, float(info['duration']) - 0.02)
            dur = min(max(0.4, raw_target), max_src) if (use_contrast and max_src >= 0.4) else min(raw_target, max_src)
        entry = {
            'path': str(cp),
            'track': 'video',
            'start': round(cursor, 6),
            'duration': round(dur, 6),
            'source_in': 0.0,
            'volume': 1.0 if (info.get('has_audio') and profile_name in ('vlog', 'explainer_vertical', 'explainer_horizontal', 'documentary', 'short_drama')) else 0.0,
        }
        if cfg['grading_preset']:
            entry['grading'] = {'preset': cfg['grading_preset']}
        plan_clips.append(entry)
        cursor = round(cursor + dur, 6)

    audio_items = []
    layers = ['video']
    if audio:
        ap = Path(audio).expanduser().resolve()
        a_info = core.probe(ap)
        if not a_info.get('has_audio'):
            raise ValueError(f'Audio input has no audio stream: {ap}')
        a_dur = min(cursor, float(a_info.get('duration') or cursor))
        delay_start = 1.5 if (cfg['audit_policy'].get('require_delayed_bgm_open') and cursor >= 3.0) else 0.0
        audio_items.append({
            'path': str(ap),
            'track': 'music',
            'start': delay_start,
            'duration': round(max(0.1, min(a_dur, cursor - delay_start)), 6),
            'source_in': 0.0,
            'volume': 0.7 if profile_name in ('vlog', 'explainer_vertical', 'explainer_horizontal', 'documentary', 'short_drama', 'corporate_promo') else 1.0,
        })
        layers.append('music')

    palette_mood = (cfg.get('art_direction') or {}).get('palette_mood', '')
    notes = [
        f'Scaffolded from style-profile {profile_name} ({cfg["label"]}); theme={cfg["theme"]}, '
        f'caption_style={caption_style_name}, grading_preset={cfg["grading_preset"]}, '
        f'loudness preset={cfg["loudness_preset"]}.'
    ]
    if palette_mood:
        notes.append(f'Palette mood: {palette_mood}')
    if cfg['audit_policy'].get('require_emotion_curve'):
        notes.append('交付前填写 emotion_curve（谷底配 ≥0.8s 音乐静默）')

    plan = {
        'schema_version': 2,
        'name': name or f'{profile_name}_starter',
        'style_profile': profile_name,
        'canvas': dict(cfg['canvas']),
        'layer_order': layers,
        'clips': plan_clips,
        'audio': audio_items,
        'notes': notes,
    }
    tmp_p = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', suffix='.json', dir=out_p.parent, delete=False) as fh:
            tmp_p = Path(fh.name)
            json.dump(plan, fh, ensure_ascii=False, indent=2)
        norm_plan, _, warnings = core.validate_plan(tmp_p)
    finally:
        if tmp_p is not None:
            tmp_p.unlink(missing_ok=True)
    core.write_json(out_p, norm_plan)
    return {
        'status': 'passed',
        'action': 'scaffold',
        'profile': profile_name,
        'theme': cfg['theme'],
        'caption_style': caption_style_name,
        'grading_preset': cfg['grading_preset'],
        'rhythm_contrast': use_contrast,
        'loudness_preset': cfg['loudness_preset'],
        'clip_count': len(norm_plan['clips']),
        'duration': round(cursor, 4),
        'plan': str(out_p),
        'action_card': profile_action_card(profile_name),
        'warnings': warnings,
    }


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest='action', required=True)

    sub.add_parser('list', help='List all executable genre style profiles')

    p_show = sub.add_parser('show', help='Inspect full policy and recipe list for a style profile')
    p_show.add_argument('--profile', required=True, choices=tuple(STYLE_PROFILES))

    p_sc = sub.add_parser('scaffold', help='Create a starter edit-plan.json configured for a genre style profile')
    p_sc.add_argument('--profile', required=True, choices=tuple(STYLE_PROFILES))
    p_sc.add_argument('--clips', nargs='+', required=True, help='Ordered local clip/image paths')
    p_sc.add_argument('--out', required=True, help='New output edit-plan.json path')
    p_sc.add_argument('--audio', default=None, help='Optional music WAV/MP3 path')
    p_sc.add_argument('--clip-duration', type=float, default=2.5)
    p_sc.add_argument('--uniform', action='store_true', help='Disable anti-metronome rhythm duration contrast')
    p_sc.add_argument('--name', default=None)

    args = parser.parse_args(argv)
    try:
        if args.action == 'list':
            rep = {'status': 'passed', 'action': 'list', 'profiles': list_profiles()}
        elif args.action == 'show':
            rep = {'status': 'passed', 'action': 'show', 'profile': args.profile, **get_profile(args.profile)}
        elif args.action == 'scaffold':
            rep = scaffold_plan(
                args.profile, args.clips, args.out,
                audio=args.audio, clip_duration=args.clip_duration, name=args.name,
                rhythm_contrast=not args.uniform,
            )
        else:
            raise ValueError(f'Unknown action: {args.action}')
    except Exception as exc:
        print(json.dumps({'status': 'failed', 'error': str(exc)}, ensure_ascii=False, indent=1))
        return 1
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
