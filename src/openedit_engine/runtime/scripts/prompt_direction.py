#!/usr/bin/env python3
"""Cross-genre director briefing, visual-craft translation, asset applicability, and knowledge coverage.

Deterministic director-assistance layer (NOT an LLM prompt rewriter):
- Translates creative domains & filmmaking jargon into visible screen behavior and compile hints.
- Provides bundled curated structural cases (zero private-DB dependency) alongside optional lazy local corpus/feedback.
- Differentiates model x genre strategies (protecting high-impact action speed contrast while keeping still-life/drama steady).
- Assesses reference asset applicability from explicit metadata / @ImageN declarations only (never guessing from filenames).
- Audits full knowledge-topic coverage without truncating required craft domains.
- Never calls ``knowledge_router.route_knowledge`` (strict anti-cycle guarantee).
"""
from __future__ import annotations

import inspect
from pathlib import Path
import re
from typing import Any

import knowledge_router

# ---------------------------------------------------------------------------
# Lightweight fallback model identity (used only if prompt_optimizer is absent)
# ---------------------------------------------------------------------------
_FALLBACK_VIDEO_FAMILIES = frozenset({
    'veo', 'omni', 'seedance', 'sora', 'kling', 'wan', 'runway', 'hailuo', 'happywan',
    'vidu', 'luma', 'pixverse', 'omnihuman',
})
_FALLBACK_IMAGE_FAMILIES = frozenset({
    'flux', 'midjourney', 'gpt_image', 'seedream', 'nano3', 'qwen_image',
})


def _resolve_model_identity_safe(
    model: str | None = None,
    submodel: str | None = None,
    *,
    is_video: bool | None = None,
) -> dict[str, Any]:
    """Lazily resolve model identity via prompt_optimizer with a pure-local fallback."""
    try:
        import prompt_optimizer  # noqa: PLC0415
        ident = prompt_optimizer.resolve_model_identity(model, submodel, is_video=is_video)
        if isinstance(ident, dict):
            return dict(ident)
    except Exception:
        pass

    raw = str(model or '').strip()
    low = raw.lower()
    sub = str(submodel or '').strip().lower() or None
    family = 'unknown'
    profile_key = 'neutral'

    if 'seedance' in low:
        family = 'seedance'
        profile_key = 'seedance-2.6' if ('2.6' in low or '26' in low or sub == 'seedance_26') else 'seedance-2.5'
    elif 'omni' in low and 'omnihuman' not in low and 'kling' not in low:
        family = 'omni'
        profile_key = 'omni-1.2-flash'
    elif 'veo' in low:
        family = 'veo'
        profile_key = 'veo'
    elif 'kling' in low:
        family = 'kling'
        profile_key = 'kling-v4-5'
    elif 'happywan' in low:
        family = 'happywan'
        profile_key = 'wan'
    elif 'wan' in low:
        family = 'wan'
        profile_key = 'wan'
    elif 'nano3' in low or 'nano-3' in low or 'nano_3' in low or 'nano2' in low:
        family = 'nano3'
        profile_key = 'nano3'
    elif low in ('mj', 'midjourney') or low.startswith('niji'):
        family = 'midjourney'
        profile_key = 'midjourney'
    elif 'flux' in low:
        family = 'flux'
        profile_key = 'flux'
    elif 'seedream' in low:
        family = 'seedream'
        profile_key = 'seedream'

    if is_video is None:
        resolved_video = family in _FALLBACK_VIDEO_FAMILIES and family not in _FALLBACK_IMAGE_FAMILIES
    else:
        resolved_video = bool(is_video)

    return {
        'raw_model': raw or None,
        'model_version': raw or (profile_key if profile_key != 'neutral' else family),
        'model_family': family,
        'submodel': sub,
        'is_video': resolved_video,
        'profile_key': profile_key,
        'profile': {},
    }


def _detect_generation_mode_safe(
    *,
    is_video: bool,
    refs: list[Any] | None = None,
    has_initial_frame: bool = False,
    has_end_frame: bool = False,
) -> str:
    """Lazily detect generation mode via prompt_optimizer with a pure-local fallback."""
    try:
        import prompt_optimizer  # noqa: PLC0415
        return str(prompt_optimizer.detect_generation_mode(
            is_video=is_video,
            refs=refs,
            has_initial_frame=has_initial_frame,
            has_end_frame=has_end_frame,
        ))
    except Exception:
        pass

    ref_count = len([
        r for r in (refs or [])
        if (isinstance(r, dict) and any(str(r.get(k) or '').strip() for k in ('path', 'file', 'id', 'role', 'desc')))
        or (not isinstance(r, dict) and str(r or '').strip())
    ])
    if is_video:
        if has_initial_frame or has_end_frame:
            return 'i2v'
        return 'r2v' if ref_count > 0 else 't2v'
    return 'i2i' if ref_count > 0 else 't2i'


def _call_optional_helper(fn, candidate_kwargs: dict[str, Any]) -> Any:
    """Invoke an optional external module function passing only accepted keyword args."""
    sig = inspect.signature(fn)
    params = sig.parameters
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    if has_var_kw:
        return fn(**candidate_kwargs)
    filtered = {k: v for k, v in candidate_kwargs.items() if k in params}
    return fn(**filtered)


# ---------------------------------------------------------------------------
# 10+ Creative Domains Registry (cross-genre & compound-genre support)
# ---------------------------------------------------------------------------
CREATIVE_DOMAINS: dict[str, dict[str, Any]] = {
    'action_combat': {
        'title_zh': '动作打斗与高冲击运动',
        'linked_topics': ('action_kinetics', 'wuxia_martial'),
        'director_questions': (
            '威胁或攻防意图在首秒如何让观众一眼看清？慢半拍的可见后果是什么？',
            '这次发力/受击的起点、接触部位、受力位移与落点（以及谁失衡/受损）是否形成完整因果？',
            '画面是否保留了急停与爆发的速度反差，而不是被平滑跟拍吞掉冲击力？',
        ),
        'scaffold_focus': (
            '起手威胁/空间距离 → 支撑蓄力与发力路线 → 精准接触点与反作用位移 → 惯性随动与失衡/喘息代价',
        ),
        'compile_template': 'action_physics_choreography',
        'priority_fields': ('spatial_map', 'combat_physics', 'reference_authority', 'prop_ledger'),
    },
    'emotion_drama': {
        'title_zh': '情感文戏与人物微表演',
        'linked_topics': ('dialogue_performance', 'romance_emotion', 'comedy_timing'),
        'director_questions': (
            '角色没说出口的潜台词是什么？它如何通过视线回避、停顿或未完成动作外化？',
            '听者在听到哪个触发词之后才启动眼神或呼吸变化？非说话人是否保持闭口异步微反应？',
            '两人的空间距离或手部微动作在镜头结束时比开始时改变了什么？',
        ),
        'scaffold_focus': (
            '空间站位与关系距离 → 触发词/外部事件 → 0.5s 呼吸停顿与视线偏移 → 克制微动作与闭口异步反应',
        ),
        'compile_template': 'drama_script_supervisor',
        'priority_fields': ('spatial_map', 'speaker_lock', 'story_goal', 'prop_ledger', 'reference_authority'),
    },
    'suspense_thriller': {
        'title_zh': '悬疑惊悚与信息差调度',
        'linked_topics': ('suspense_thriller', 'horror_supernatural', 'crime_procedural'),
        'director_questions': (
            '观众知道但角色不知道（或反之）的关键线索是什么？如何靠前景遮挡或画外空间制造压迫？',
            '异常揭示是否做到先见角色身体/视线反应、再迟到暴露威胁源，而非直接剧透？',
            '能否抽掉多余配乐，靠单一物理声源（滴水、门锁、脚步、电流声）驱动紧张感？',
        ),
        'scaffold_focus': (
            '受限视野与遮挡纵深 → 单一物理声源/异常线索 → 身体僵滞与视线迟到转向 → 单一可控信息揭示',
        ),
        'compile_template': 'drama_script_supervisor',
        'priority_fields': ('spatial_map', 'story_goal', 'optics_spec', 'prop_ledger'),
    },
    'commercial_ad': {
        'title_zh': '商业广告与产品卖点展示',
        'linked_topics': ('commercial_showcase', 'product_hardware_3c', 'tabletop_beauty_food', 'automotive_motion', 'corporate_brand'),
        'director_questions': (
            '前 3 秒静音观看时，视觉记忆点与产品核心卖点能否通过状态变化一眼成立？',
            '产品材质（金属/玻璃/液滴/织物）的主光反射、接触阴影与品牌铭文是否稳定不畸变？',
            '演示镜头是否展现了真实物理接触与使用结果，而非空转摆拍或口号堆砌？',
        ),
        'scaffold_focus': (
            '3 秒视觉钩子 → 产品支撑面与接触阴影 → 材质控光与功能状态变化 → 洁净品牌定版留白',
        ),
        'compile_template': 'micro_insert_bridge',
        'priority_fields': ('reference_authority', 'optics_spec', 'prop_ledger', 'spatial_map'),
    },
    'fashion_portrait': {
        'title_zh': '时尚人像与材质造型美学',
        'linked_topics': ('fashion_luxury_texture', 'lighting_atmosphere'),
        'director_questions': (
            '人物姿态的重心支点与肩颈线条如何形成高级张力，避免僵硬摆拍？',
            '服装面料（丝绸/厚呢/薄纱/皮革）随转身或风动呈现怎样的垂坠与滞后随动？',
            '肤质是否保留自然毛孔、碎发与真实光影过渡，防止过度磨皮成 AI 塑料脸？',
        ),
        'scaffold_focus': (
            '体态重心与视线方向 → 面料垂坠与风动滞后 → 主光肤色隔离与微瑕肌理 → 极简构图留白',
        ),
        'compile_template': 'micro_insert_bridge',
        'priority_fields': ('reference_authority', 'optics_spec', 'lighting', 'style_notes'),
    },
    'scifi_fantasy': {
        'title_zh': '科幻奇幻与世界规则尺度',
        'linked_topics': ('scifi_fantasy',),
        'director_questions': (
            '奇观/世界规则如何通过磨损器物、日常动作或局部接口自然透出（5% 冰山），而非旁白硬讲？',
            '前景微小人物或熟悉参照物如何与巨构/异象拉开明确尺度对比？',
            '能量特效或超自然现象是否真实照亮周围空气、地面反射与人物衣面，并产生环境物理反馈？',
        ),
        'scaffold_focus': (
            '前景人物/日常参照物 → 巨构或异象尺度对照 → 特效对环境光影与碎屑的因果反作用 → 角色应对动作',
        ),
        'compile_template': 'action_physics_choreography',
        'priority_fields': ('spatial_map', 'optics_spec', 'reference_authority', 'story_goal'),
    },
    'anime_comic_drama': {
        'title_zh': '漫剧动画与跨画风视觉表现',
        'linked_topics': ('theatrical_anime_craft', 'mixed_media_interaction'),
        'director_questions': (
            '角色表演是否从抽象“生动”落实到可见链条（外部刺激→眼神先行与眉眼/口角变化→支撑发力与受力回弹→发衣滞后→情绪转折），并留出看得清脸的近景避免被人物过小或道具/特效遮挡？',
            '镜头是否随动作换位，且避免在同一拍硬塞高密动作、微表情、极端机位与跨界转场（必要时先做减法）？',
            '关键姿态的剪影与前中后图层视差是否清晰可辨，避免混入实拍器材穿帮词？',
            '若涉及跨画风/跨世界转场，是否写清触发接触点、镜头进入/遮挡破裂、揭开新世界与人物动作/材质接续？',
        ),
        'scaffold_focus': (
            '画风媒介与分层明暗 → 刺激→眼神先行与眉眼/口角可读近景 → 支撑发力/受力回弹与发衣滞后 → 镜头随动作换位与情绪/跨界完整过程',
        ),
        'compile_template': 'action_physics_choreography',
        'priority_fields': ('spatial_map', 'reference_authority', 'prep_action', 'contact_zone', 'physical_feedback'),
    },
    'documentary': {
        'title_zh': '纪录片与纪实观察叙事',
        'linked_topics': ('documentary_interview', 'explainer_knowledge', 'vlog_travel'),
        'director_questions': (
            '摄影机处于什么观察立场（平视跟随/旁观固定/生活手持）？环境光与动线是否合乎现场逻辑？',
            '若混用历史档案与情景重演，是否做到视觉隔离与明确标注，绝不让 AI 冒充真实史料？',
            '口述或解说论点出现时，画面是否给出同步的实证细节、行为动作或环境呼吸？',
        ),
        'scaffold_focus': (
            '真实环境坐标与观察机位 → 自然现场光与人物真实停顿 → 证据画面/行为动作 → 同期声与环境底噪',
        ),
        'compile_template': 'drama_script_supervisor',
        'priority_fields': ('spatial_map', 'story_goal', 'speaker_lock', 'optics_spec'),
    },
    'music_video': {
        'title_zh': 'MV 音乐视觉与情绪节奏编排',
        'linked_topics': ('music_video_trailer', 'audio_sound_rhythm'),
        'director_questions': (
            '贯穿整段的核心视觉母题（道具/色域/动作呼应）是什么，而非零碎漂亮空镜拼盘？',
            '当前镜头处在乐句的铺垫、抽空蓄力还是情绪落点？色彩与镜头运动是否匹配情绪递进？',
            '人物状态或环境变化是否与节拍重音对齐，并在高潮前留出呼吸反差？',
        ),
        'scaffold_focus': (
            '核心视觉母题与段落色域 → 乐句位置（铺垫/抽空/落点） → 主体情绪动作递进 → 镜内运动与光色呼应',
        ),
        'compile_template': 'micro_insert_bridge',
        'priority_fields': ('story_goal', 'optics_spec', 'spatial_map', 'reference_authority'),
    },
    'image_gen_edit': {
        'title_zh': '生图构图与局部精修改图',
        'linked_topics': ('lighting_atmosphere', 'captions_motion_gfx'),
        'director_questions': (
            '画面主视觉焦点、前景/中景/背景层级与留白区域分别承担什么信息？',
            '多参考图各自的权责边界是什么（谁定人脸、谁定服装、谁定构图/光色、哪些元素明确不继承）？',
            '若是局部改图（I2I），精确改动范围是什么？其余未改区域（构图、人物、光影、字形）是否显式锁定不变？',
        ),
        'scaffold_focus': (
            '主体与前中后构图层级 → 参考图权责隔离（及 I2I 未改区锁定） → 材质与主光方向 → 精确引号内文字/洁净无字要求',
        ),
        'compile_template': None,
        'priority_fields': ('reference_authority', 'edit_instruction', 'optics_spec', 'lighting', 'style_notes'),
    },
}

# Mapping from knowledge_router TOPIC_REGISTRY IDs to our 10 creative domains
_TOPIC_TO_DOMAINS: dict[str, tuple[str, ...]] = {
    'action_kinetics': ('action_combat',),
    'wuxia_martial': ('action_combat',),
    'dialogue_performance': ('emotion_drama',),
    'romance_emotion': ('emotion_drama',),
    'comedy_timing': ('emotion_drama',),
    'suspense_thriller': ('suspense_thriller',),
    'horror_supernatural': ('suspense_thriller',),
    'crime_procedural': ('suspense_thriller',),
    'commercial_showcase': ('commercial_ad',),
    'product_hardware_3c': ('commercial_ad',),
    'tabletop_beauty_food': ('commercial_ad',),
    'automotive_motion': ('commercial_ad',),
    'corporate_brand': ('commercial_ad',),
    'fashion_luxury_texture': ('fashion_portrait',),
    'scifi_fantasy': ('scifi_fantasy',),
    'theatrical_anime_craft': ('anime_comic_drama',),
    'mixed_media_interaction': ('anime_comic_drama',),
    'documentary_interview': ('documentary',),
    'explainer_knowledge': ('documentary',),
    'vlog_travel': ('documentary',),
    'music_video_trailer': ('music_video',),
}

_GENRE_TO_DOMAINS: dict[str, tuple[str, ...]] = {
    'action': ('action_combat',),
    'wuxia': ('action_combat',),
    'martial': ('action_combat',),
    'short_drama': ('emotion_drama',),
    'drama': ('emotion_drama',),
    'romance': ('emotion_drama',),
    'comedy': ('emotion_drama',),
    'suspense': ('suspense_thriller',),
    'thriller': ('suspense_thriller',),
    'horror': ('suspense_thriller',),
    'crime': ('suspense_thriller',),
    'commercial': ('commercial_ad',),
    'product_promo': ('commercial_ad',),
    'hardware_3c': ('commercial_ad',),
    'beauty_cosmetics': ('commercial_ad',),
    'food_beverage': ('commercial_ad',),
    'automotive_brand': ('commercial_ad',),
    'corporate_promo': ('commercial_ad',),
    'fashion': ('fashion_portrait',),
    'fashion_luxury': ('fashion_portrait',),
    'portrait': ('fashion_portrait',),
    'scifi': ('scifi_fantasy',),
    'sci_fi': ('scifi_fantasy',),
    'sci_fi_fantasy': ('scifi_fantasy',),
    'fantasy': ('scifi_fantasy',),
    'anime': ('anime_comic_drama',),
    'theatrical_anime': ('anime_comic_drama',),
    'ai_comic_drama': ('anime_comic_drama', 'emotion_drama'),
    'mixed_media': ('anime_comic_drama',),
    'documentary': ('documentary',),
    'explainer': ('documentary',),
    'vlog': ('documentary',),
    'mv': ('music_video',),
    'music_video': ('music_video',),
    'lyrical_mv': ('music_video', 'emotion_drama'),
    'cinema_trailer': ('music_video',),
    'image': ('image_gen_edit',),
    'still': ('image_gen_edit',),
    'poster': ('image_gen_edit',),
    'i2i': ('image_gen_edit',),
    't2i': ('image_gen_edit',),
}

_EXTRA_DOMAIN_CUES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ('image_gen_edit', re.compile(
        r'(生图|出图|局部改图|局部修改|局部替换|只改|仅改|仅将|换装|去背景|修图|海报设计|生成海报|主视觉海报|静帧图|封面图|定妆图|主视觉|'
        r'其余[^\n，。]{0,8}不变|\bt2i\b|\bi2i\b|\binpaint(?:ing)?\b|local\s+edit|poster\s+key\s+visual)',
        re.IGNORECASE,
    )),
    ('fashion_portrait', re.compile(
        r'(时尚|人像|肖像|写真|模特|棚拍|高定|时装|裙摆|丝绸|薄纱|肤质|微瑕|妆造|穿搭|大头照|'
        r'\bfashion\b|\bportrait\b|\beditorial\s+shoot\b|\bcouture\b)',
        re.IGNORECASE,
    )),
    ('emotion_drama', re.compile(
        r'(情感|文戏|潜台词|告别|重逢|争吵|沉默|哽咽|落泪|眼眶|低头不语|压抑情绪|克制表演|内心戏|听者反应|'
        r'\bsubtext\b|\bemotional\s+drama\b|\bmicro-?expression\b)',
        re.IGNORECASE,
    )),
    ('commercial_ad', re.compile(
        r'(商业广告|广告片|产品卖点|品牌展示|tvc|静物棚拍|商品展示|瓶身|表盘|旗舰款|卖点演示|'
        r'\bcommercial\b|\bpackshot\b|\bproduct\s+shot\b)',
        re.IGNORECASE,
    )),
    ('music_video', re.compile(
        r'(音乐视觉|音画母题|歌词情绪|副歌|主歌|踩点|乐句|情绪递进|\bmusic\s+video\b|\bmv\b)',
        re.IGNORECASE,
    )),
    ('documentary', re.compile(
        r'(纪录片|纪实|观察视角|访谈|口述|现场同期声|历史档案|情景重演|\bdocumentary\b|\bobsevational\b|\bverite\b)',
        re.IGNORECASE,
    )),
    ('scifi_fantasy', re.compile(
        r'(科幻|奇幻|世界观|世界规则|巨构|赛博|机甲|飞船|星际|异星|魔法|能量场|全息|'
        r'\bsci-?fi\b|\bfantasy\b|\bmecha\b|\bmegastructure\b)',
        re.IGNORECASE,
    )),
)


# ---------------------------------------------------------------------------
# Bundled Curated Structural Examples (zero private DB required; no verbatim copying)
# ---------------------------------------------------------------------------
BUNDLED_CURATED_EXAMPLES: tuple[dict[str, Any], ...] = (
    {
        'id': 'bundled_shen_zai_qi_zhong',
        'title': '《身在其中》连续压迫与全景表演空间法',
        'domains': ('action_combat', 'anime_comic_drama'),
        'topics': ('action_kinetics', 'camera_blocking_oner'),
        'modes': ('r2v', 't2v', 'i2v'),
        'evidence_status': 'public_canvas_pattern_unverified_playback',
        'source': '公开动作画布结构归纳（《身在其中》，非原词照抄，未做逐帧实拍真值背书）',
        'model_context': '多参考视频模型（2.5 代画布经验；迁移至 Seedance 2.6 或其他模型需小样实测）',
        'craft_takeaway': (
            '高烈度交锋中不让角色每次受击后都“直挺挺站稳复位”，而是设计急刹失衡尚未站稳即遭下一击的连续压迫；'
            '同时善用固定或克制的大全景为完整身段、位移与攻防关系留出呼吸空间，不靠碎剪和乱晃掩盖动作逻辑。'
        ),
        'transferable': (
            '适合 1v1/1v多连续攻防、追逐急停变向与需要看清双方空间距离的动作镜。',
        ),
        'not_applicable_when': (
            '不适用于只需要安静情绪特写、商业微距静物展示或 2 秒以内纯局部插入镜。',
        ),
    },
    {
        'id': 'bundled_changan_jinglei',
        'title': '《长安惊雷篇》受击位移重点与特效帧区分法',
        'domains': ('action_combat', 'anime_comic_drama'),
        'topics': ('action_kinetics', 'wuxia_martial', 'theatrical_anime_craft'),
        'modes': ('r2v', 't2v', 'i2v'),
        'evidence_status': 'public_canvas_pattern_unverified_playback',
        'source': '公开动作画布结构归纳（《长安惊雷篇》，自主提炼结构规律，无原词复刻）',
        'model_context': '动作/国漫多参考视频流（2.5 代归纳，跨版本需复核顿挫表现）',
        'craft_takeaway': (
            '把“受击滑退”单独作为核心视觉重点写透，并用地面参照物（砖缝、积水、栏杆阴影）让观众直观读出滑行距离与速度；'
            '严格区分 1–2 帧特效闪帧（星芒/冲击波瞬闪）与人物物理停顿，避免把人物本身写死成僵硬定格导致视频卡顿。'
        ),
        'transferable': (
            '适合重击击飞、兵器格挡反震、雨地/雪地滑退等强调重量与冲击力的镜头。',
        ),
        'not_applicable_when': (
            '不适用于轻柔抒情慢镜、无物理对抗的文戏对话或需要全程静止锁帧的定版产品镜。',
        ),
    },
    {
        'id': 'bundled_moshe_feishen_feiren',
        'title': '《末世之下·非神非人》参考权限解耦与近景后掠显速法',
        'domains': ('action_combat', 'scifi_fantasy'),
        'topics': ('action_kinetics', 'scifi_fantasy', 'camera_blocking_oner'),
        'modes': ('r2v', 'i2v'),
        'evidence_status': 'public_canvas_pattern_unverified_playback',
        'source': '公开动作/末世画布结构归纳（《末世之下·非神非人》，抽象结构提炼）',
        'model_context': '多图 R2V 模型（适用于需要混用外观图与动作/构图参考图的场景）',
        'craft_takeaway': (
            '明确将“动作姿势/构图参考图”与“角色外貌/服装/道具设定图”做权责解耦，声明前者只借姿态构图不继承脸与衣着；'
            '高速推进时借助近景建筑立柱、残墙或前景杂物高速后掠制造强烈相对速度感，而不是只写“速度很快”。'
        ),
        'transferable': (
            '适合多图 R2V 跑酷、高楼/废墟穿梭、需要引入外部姿态图又怕串脸串服装的镜头。',
        ),
        'not_applicable_when': (
            '不适用于纯文生图/纯文生视频（无多参考图），或空旷无任何前景参照物的纯白棚拍镜。',
        ),
    },
    {
        'id': 'bundled_daji_yuanqi',
        'title': '《妲己·缘起》五段式完整攻防物理因果链',
        'domains': ('action_combat', 'scifi_fantasy'),
        'topics': ('action_kinetics', 'wuxia_martial'),
        'modes': ('r2v', 't2v', 'i2v'),
        'evidence_status': 'public_canvas_pattern_unverified_playback',
        'source': '公开东方奇幻动作画布结构归纳（《妲己·缘起》，抽象因果链归纳）',
        'model_context': '长/中时长视频动作镜头（跨模型适用，具体拍数需按时长收口）',
        'craft_takeaway': (
            '每一次攻防交手写清“攻击起点 → 精确接触位 → 受力位移方向 → 最终落点 → 避险/脱身结果”五步闭环，'
            '杜绝隔空挥舞和无因果瞬移，让模型按真实力学推演画面。'
        ),
        'transferable': (
            '适合武侠拆招、法术/冷兵器对撞、单挑破招与需要清晰胜负结果的中长动作段。',
        ),
        'not_applicable_when': (
            '3 秒极短氛围空镜或抽象 MV 意识流剪影不强求塞满五段攻防闭环。',
        ),
    },
    {
        'id': 'bundled_bainiao',
        'title': '《白鸟》精简泛饰与斜对角空间动线法',
        'domains': ('action_combat', 'anime_comic_drama', 'music_video'),
        'topics': ('action_kinetics', 'camera_blocking_oner'),
        'modes': ('r2v', 't2v', 'i2v'),
        'evidence_status': 'public_canvas_pattern_unverified_playback',
        'source': '公开画布改词对比归纳（《白鸟》，非原词照抄，结构精简经验）',
        'model_context': '高密度提示词减脂重构（各代视频与生图模型通用参考）',
        'craft_takeaway': (
            '删掉空泛形容词与重复画质套话，把省出来的篇幅换成精确的斜对角空间动线（如左后高处斜扑向右前低位），'
            '既释放画面纵深张力，又大幅降低模型因词多冲突产生的动作跑偏。'
        ),
        'transferable': (
            '适合所有提示词冗长、运动方向含糊、画面显平的动态或构图镜头。',
        ),
        'not_applicable_when': (
            '不适用于故意追求对称居中静态构图的正面定妆照或正面访谈机位。',
        ),
    },
    {
        'id': 'bundled_cross_emotion_drama',
        'title': '跨题材范例 · 情感文戏（潜台词、视线与听者延迟）',
        'domains': ('emotion_drama',),
        'topics': ('dialogue_performance', 'romance_emotion'),
        'modes': ('r2v', 't2v', 'i2v'),
        'evidence_status': 'reference_craft_pattern',
        'source': '全片型导演文戏方法与场记纪律归纳',
        'model_context': '对话/短剧视频模型（需配合口型锁与异步反应规则）',
        'craft_takeaway': (
            '用“先停顿 0.5 秒呼吸 → 视线错开再回看 → 手指微收/搁杯未完成动作”外化潜台词；'
            '严格写清听者在听见关键触发词之后才启动微表情与反应，其余非说话角色保持闭口。'
        ),
        'transferable': (
            '适合情感对峙、克制告白、重逢试探、家庭/职场暗流对话。',
        ),
        'not_applicable_when': (
            '不适用于无人物纯景空镜或高速搏杀动作主拍。',
        ),
    },
    {
        'id': 'bundled_cross_suspense_thriller',
        'title': '跨题材范例 · 悬疑惊悚（信息遮蔽、空间压迫与单一声源）',
        'domains': ('suspense_thriller',),
        'topics': ('suspense_thriller', 'horror_supernatural', 'crime_procedural'),
        'modes': ('r2v', 't2v', 'i2v'),
        'evidence_status': 'reference_craft_pattern',
        'source': '悬疑惊悚场面调度与信息差方法归纳',
        'model_context': '中慢节奏视频生成与光影构图（通用方法参考）',
        'craft_takeaway': (
            '用门框、柱影或虚化前景遮挡部分空间，只露出局部异常线索而不提前暴露全貌；'
            '抽空嘈杂配乐，用单一物理声源（滴水、门栓轻响、脚步停顿）驱动角色先僵滞后转头的迟到揭示。'
        ),
        'transferable': (
            '适合潜行侦查、密室逼近、恐怖异象铺垫与刑侦搜证镜头。',
        ),
        'not_applicable_when': (
            '不适用于明快轻喜剧、高饱和快消广告或直给型功能教程。',
        ),
    },
    {
        'id': 'bundled_cross_commercial_ad',
        'title': '跨题材范例 · 商业广告（卖点可视化、材质控光与记忆点）',
        'domains': ('commercial_ad',),
        'topics': ('commercial_showcase', 'product_hardware_3c', 'tabletop_beauty_food', 'automotive_motion', 'corporate_brand'),
        'modes': ('r2v', 't2v', 'i2v', 't2i', 'i2i'),
        'evidence_status': 'reference_craft_pattern',
        'source': '商业 TVC 与桌面微距实证工作流归纳',
        'model_context': '商业视频/定版生图（产品形态与铭文需强锚定或后期回贴）',
        'craft_takeaway': (
            '把抽象卖点翻译成 3 秒可见状态变化（水珠滚落、屏显点亮、表面光泽扫过），锁清产品实体支撑面与接触阴影；'
            '保持稳控布光和干净材质分层，避免用花哨晃镜或 AI 重绘把品牌字形搞畸变。'
        ),
        'transferable': (
            '适合 3C 硬件、美妆液体、美食微距、汽车漆面与品牌 Packshot 镜头。',
        ),
        'not_applicable_when': (
            '不适用于追求失控晃动感的粗糙手持纪实或高烈度街头搏杀戏。',
        ),
    },
    {
        'id': 'bundled_cross_fashion_portrait',
        'title': '跨题材范例 · 时尚人像（姿态张力、布料运动与自然肤质）',
        'domains': ('fashion_portrait',),
        'topics': ('fashion_luxury_texture', 'lighting_atmosphere'),
        'modes': ('r2v', 'i2v', 't2i', 'i2i'),
        'evidence_status': 'reference_craft_pattern',
        'source': '时尚视觉与人像自然肌理控制归纳',
        'model_context': '高质感人像视频与静帧生图（通用审美参考）',
        'craft_takeaway': (
            '以清晰重心偏移与肩颈线条立住姿态张力，细写薄纱/丝绸/大衣下摆随微风或转身的滞后飘动；'
            '明确要求自然毛孔、碎发与中性白光锁肤色（彩灯只打环境），压制廉价 AI 塑料磨皮。'
        ),
        'transferable': (
            '适合时尚大片、奢品广告、高质感人像写真与角色定妆片头。',
        ),
        'not_applicable_when': (
            '不适用于硬核二次元平涂赛璐璐或大远景群像调度。',
        ),
    },
    {
        'id': 'bundled_cross_scifi_fantasy',
        'title': '跨题材范例 · 科幻奇幻（世界规则、尺度对比与特效环境因果）',
        'domains': ('scifi_fantasy',),
        'topics': ('scifi_fantasy',),
        'modes': ('r2v', 't2v', 'i2v', 't2i'),
        'evidence_status': 'reference_craft_pattern',
        'source': '科幻奇幻冰山世界观与视效环境耦合方法归纳',
        'model_context': '大场景科幻/奇幻视频与概念图（通用参考）',
        'craft_takeaway': (
            '通过磨损工具、日常标识或局部机械接口暗示世界规则（冰山 5%），用前景微小人物剪影衬托巨构体量；'
            '任何能量光束或异象必须同步改写周边地面反光、空气尘雾散射与衣面受光，绝不让特效贴片悬浮。'
        ),
        'transferable': (
            '适合星际巨构、赛博都市、机甲交互、奇幻法术与科幻动作广告复合镜。',
        ),
        'not_applicable_when': (
            '不适用于纯写实生活 Vlog 或无超现实元素的室内日常访谈。',
        ),
    },
    {
        'id': 'bundled_cross_documentary',
        'title': '跨题材范例 · 纪录片（观察视角、环境逻辑与史料隔离）',
        'domains': ('documentary',),
        'topics': ('documentary_interview', 'explainer_knowledge', 'vlog_travel'),
        'modes': ('t2v', 'r2v', 'i2v'),
        'evidence_status': 'reference_craft_pattern',
        'source': '纪录片与纪实观察伦理规范归纳',
        'model_context': '纪实与科普视频生成/规划（通用伦理与调度参考）',
        'craft_takeaway': (
            '保持克制的观察者机位与合乎现场逻辑的自然光和人物停顿，用环境同期声与真实行为细节支撑叙事；'
            '严禁拿 AI 生成影像冒充真实历史档案，情景重演必须与史料视觉隔离并显式标注。'
        ),
        'transferable': (
            '适合人物纪实、行业实录、科普实证画面与旅行观察短片。',
        ),
        'not_applicable_when': (
            '不适用于夸张二次元特效打斗或超现实风格化拼贴 MV。',
        ),
    },
    {
        'id': 'bundled_cross_mv',
        'title': '跨题材范例 · MV 音乐视觉（音画母题与情绪递进）',
        'domains': ('music_video',),
        'topics': ('music_video_trailer', 'audio_sound_rhythm'),
        'modes': ('t2v', 'r2v', 'i2v'),
        'evidence_status': 'reference_craft_pattern',
        'source': 'MV 视觉母题与色彩/节奏弧线方法归纳',
        'model_context': '音乐视觉与预告片短段生成（跨模型参考）',
        'craft_takeaway': (
            '围绕单一可复现的视觉母题与分段色彩弧线推进情绪，在副歌落点前安排短暂抽空留白或低幅蓄力，'
            '避免全片平均碎切或堆砌彼此无关的唯美空镜。'
        ),
        'transferable': (
            '适合抒情/节奏 MV、概念预告片与情绪递进视觉短片。',
        ),
        'not_applicable_when': (
            '不适用于需要逐字精准口型与长段逻辑推进的严肃审讯/程序剧场次。',
        ),
    },
    {
        'id': 'bundled_cross_image_gen_edit',
        'title': '跨题材范例 · 生图与局部改图（构图层级、权责与未改区锁定）',
        'domains': ('image_gen_edit',),
        'topics': ('lighting_atmosphere', 'captions_motion_gfx'),
        'modes': ('t2i', 'i2i'),
        'evidence_status': 'reference_craft_pattern',
        'source': 'T2I 构图层级与 I2I 精准局部编辑方法归纳',
        'model_context': 'Nano Banana 3 / Midjourney / Flux / Seedream 等图像模型',
        'craft_takeaway': (
            '生图先定主体焦点与前中后空间层级、再用具体材质和单一主光替代空泛画质词；'
            '局部改图（I2I）须一针见血指明唯一改动目标，并显式锁定其余人物姿态、背景、光线与构图保持完全不变。'
        ),
        'transferable': (
            '适合海报主视觉、角色/场景设定图、商品换色换装、局部去杂物与单帧精修。',
        ),
        'not_applicable_when': (
            '不适用于连续时间轴动作编排或需要多拍声画演进的视频镜头。',
        ),
    },
)


# ---------------------------------------------------------------------------
# Jargon -> Visible Screen Behavior Translation Table
# ---------------------------------------------------------------------------
_JARGON_TRANSLATIONS: tuple[dict[str, Any], ...] = (
    {
        'term': '动力链传导',
        'aliases': ('动力链', '发力链', '顺序发力', 'kinetic chain'),
        'domain': 'action_combat',
        'visible_action': '先视线锁靶，后脚蹬地压实支撑面，屈膝沉髋带动转腰、转肩，最后甩出前臂与器械/拳脚。',
        'spatial_path': '从支撑脚底向上经髋肩拧转延伸至攻击落点，忌四肢整体僵直平移。',
        'physical_or_env_feedback': '鞋底搓地扬尘或溅水、地面/受力面短暂凹陷回弹、手腕受反震微顿。',
        'avoid_abstract_phrasing': '不要只写“动力链传导完美/充满力量感”。',
    },
    {
        'term': '惯性超调',
        'aliases': ('动量过冲', '惯性滞后', '惯性随动', 'follow-through', 'overshoot'),
        'domain': 'action_combat',
        'visible_action': '躯干或双脚急刹停住后，上身略微前倾再拉回，头发、衣摆、围巾或持物滞后半拍甩过肩头才回落。',
        'spatial_path': '主干在落点先止步，附属物沿原运动矢量越过落点 15–30cm 后折返。',
        'physical_or_env_feedback': '鞋跟在湿地面擦滑半步、水珠沿切线方向甩飞、落地屈膝卸力喘息。',
        'avoid_abstract_phrasing': '不要只写“富有惯性超调与动量过冲”。',
    },
    {
        'term': '轮廓光提亮一档',
        'aliases': ('轮廓光', '边缘光', '硬轮廓光', 'rim light'),
        'domain': 'fashion_portrait',
        'visible_action': '从主体侧后上方切出一道清晰窄亮边，勾勒发梢、肩线与湿润衣领边缘，面部受光仍保持层次不发平。',
        'spatial_path': '背侧高位主光源斜切人物外轮廓，与较暗背景拉开明暗分离边界。',
        'physical_or_env_feedback': '金属扣件/湿发出现窄条高光，哑光织物仅在边缘微亮不泛塑料油光。',
        'avoid_abstract_phrasing': '不要只写“轮廓光提亮一档/打光高级”。',
    },
    {
        'term': '压迫感',
        'aliases': ('空间压迫', '紧迫感', '窒息感', 'oppressive'),
        'domain': 'suspense_thriller',
        'visible_action': '低机位或逼近的前景门框/窄墙挤占画幅两侧，威胁物占比放大或阴影越过人物脚面，人物收肩屏息退路受阻。',
        'spatial_path': '前景遮挡物与逼近阴影向画面中心主体持续收窄。',
        'physical_or_env_feedback': '环境静默只剩单一滴水/脚步/门栓声，冷硬侧光拉长墙面畸变投影。',
        'avoid_abstract_phrasing': '不要只写“充满强烈压迫感”。',
    },
    {
        'term': '高级感',
        'aliases': ('电影感', '大片质感', '氛围感', '奢华感', 'cinematic'),
        'domain': 'commercial_ad',
        'visible_action': '克制为 1–2 组主辅色与干净构图留白，写清哑光/拉丝金属/玻璃/自然肤质的不同反光，删掉廉价霓虹混光与杂物。',
        'spatial_path': '主光方向统一，前景适度虚化引导视线落到唯一主体焦点。',
        'physical_or_env_feedback': '实体接触处有柔和准确的接触阴影，织物与皮肤保留真实微纹理不磨皮。',
        'avoid_abstract_phrasing': '不要只写“极强高级感/顶级电影质感/8K大片”。',
    },
    {
        'term': '打击感',
        'aliases': ('重击感', '冲击力', '拳拳到肉', 'impact'),
        'domain': 'action_combat',
        'visible_action': '攻击命中具体部位瞬间出现极短受力顿挫，被击者肩背折弯或整个人滑退半步，接触处炸开碎屑/水花。',
        'spatial_path': '攻击方向与受击滑退方向严格同向，地面参照物清晰衬出滑行位移。',
        'physical_or_env_feedback': '护具/墙面出现裂痕或凹痕、兵器震颤、受击者踉跄撑地恢复。',
        'avoid_abstract_phrasing': '不要只写“打击感炸裂/动作极具冲击力”。',
    },
    {
        'term': '潜台词',
        'aliases': ('暗流涌动', '情绪张力', '克制情感', 'subtext'),
        'domain': 'emotion_drama',
        'visible_action': '角色嘴上平静回应，但手指悄悄攥紧桌沿、视线先避开半秒再缓缓抬眼，伸出一半的手又收回来。',
        'spatial_path': '双人保持克制间距，动作在靠近与撤回之间停留于临界位置。',
        'physical_or_env_feedback': '0.5 秒呼吸停顿与杯盏轻碰声填补静默，听者在触发词后再起微表情。',
        'avoid_abstract_phrasing': '不要只写“潜台词丰富/情绪暗流涌动”。',
    },
    {
        'term': '速度感',
        'aliases': ('高速感', '疾驰感', '动感', 'speed'),
        'domain': 'action_combat',
        'visible_action': '近景路灯、墙柱或雨丝在画面边缘高速向后掠过，主体急停再突然前窜，镜头略微滞后半拍再急追拉近。',
        'spatial_path': '利用斜对角推进或前景密集参照物拉大主体与环境的相对速度差。',
        'physical_or_env_feedback': '衣摆拉直后飘、地面水花向后斜甩、急转弯时身体大幅内倾。',
        'avoid_abstract_phrasing': '不要只写“速度极快/极具速度感”。',
    },
    {
        'term': '史诗尺度感',
        'aliases': ('宏大感', '巨物感', '震撼感', 'epic scale'),
        'domain': 'scifi_fantasy',
        'visible_action': '在画面下方边缘放一个微小站立人物或熟悉车辆作参照，远处巨构被薄雾与大气透视分层推远。',
        'spatial_path': '低角仰拍由前景微小人物视线一路向上延伸至顶出画幅的巨型结构。',
        'physical_or_env_feedback': '云雾缓慢绕过巨构表面、远处机械微光与低频风声建立真实体量。',
        'avoid_abstract_phrasing': '不要只写“宏大史诗感/震撼世界观”。',
    },
    {
        'term': '自然肌理',
        'aliases': ('活人感', '真实感', '去塑料感', 'skin texture'),
        'domain': 'fashion_portrait',
        'visible_action': '保留细微毛孔、眼下自然阴影、鬓角碎发与衣物自然折痕，采用方向明确的自然窗光或中性主光。',
        'spatial_path': '柔和侧光勾出面部真实体块起伏，避免正面死白平光吞掉五官结构。',
        'physical_or_env_feedback': '皮肤高光温和集中于鼻梁颧骨微点，无整体蜡质磨皮油光。',
        'avoid_abstract_phrasing': '不要只写“超级真实/完美无瑕活人感”。',
    },
)


# ---------------------------------------------------------------------------
# Domain & Topic Detection (pure in-memory; NEVER calls route_knowledge)
# ---------------------------------------------------------------------------
def _detect_domains_and_topics(
    text: str,
    *,
    medium: str | None = None,
    genre: str | None = None,
    topics: list[str] | None = None,
    is_video: bool = True,
    generation_mode: str | None = None,
) -> tuple[list[str], list[str], list[str]]:
    """Return (active_domains, active_topics, evidence) using pure in-memory detection."""
    raw_text = str(text or '')
    detected_topics, evidence, negated = knowledge_router._detect_content_topics(raw_text, medium=medium)

    merged_topics: list[str] = []
    for t in (topics or ()):
        ts = str(t or '').strip()
        if ts and ts not in negated and ts not in merged_topics:
            merged_topics.append(ts)
    for t in detected_topics:
        if t not in negated and t not in merged_topics:
            merged_topics.append(t)

    domains: list[str] = []

    def _add_domain(dom: str, ev: str) -> None:
        if dom in CREATIVE_DOMAINS and dom not in domains:
            domains.append(dom)
        if ev and ev not in evidence:
            evidence.append(ev)

    # 1. Explicit genre mapping
    norm_genre = str(genre or '').strip().lower().replace('-', '_')
    if norm_genre:
        if norm_genre in _GENRE_TO_DOMAINS:
            for d in _GENRE_TO_DOMAINS[norm_genre]:
                _add_domain(d, f'genre:{norm_genre}')
        else:
            for token in re.split(r'[\s,/+|]+', norm_genre):
                if token in _GENRE_TO_DOMAINS:
                    for d in _GENRE_TO_DOMAINS[token]:
                        _add_domain(d, f'genre:{token}')

    # 2. Topic -> domain mapping
    for tid in merged_topics:
        if tid in CREATIVE_DOMAINS:
            _add_domain(tid, f'topic:{tid}')
        for d in _TOPIC_TO_DOMAINS.get(tid, ()):
            _add_domain(d, f'topic:{tid}')

    # 3. Direct domain cues in text (catches fashion_portrait, image_gen_edit, commercial_ad, etc.)
    cleaned_text = knowledge_router._scrub_for_detection(raw_text)
    for dom, pat in _EXTRA_DOMAIN_CUES:
        if dom == 'action_combat' and 'action_kinetics' in negated:
            continue
        m = pat.search(cleaned_text)
        if m:
            _add_domain(dom, f'domain_cue:{m.group(0).strip()[:24]}')

    # 4. Still image / I2I mode always activates image_gen_edit
    norm_mode = str(generation_mode or '').strip().lower()
    if (not is_video) or norm_mode in ('t2i', 'i2i'):
        _add_domain('image_gen_edit', f'mode:{norm_mode or "image"}')

    # Ensure linked canonical topics exist when domain was triggered via genre/cue (without violating negations)
    for dom in domains:
        linked = CREATIVE_DOMAINS[dom].get('linked_topics') or ()
        if linked and not any(lt in merged_topics for lt in linked):
            first_t = linked[0]
            if first_t not in negated and first_t in knowledge_router.TOPIC_REGISTRY:
                merged_topics.append(first_t)

    return domains, merged_topics, evidence[:12]


# ---------------------------------------------------------------------------
# Public API 1: build_model_genre_strategy
# ---------------------------------------------------------------------------
_MODEL_STRATEGY_BASE: dict[str, dict[str, Any]] = {
    'seedance-2.6': {
        'evidence_level': 'approximation',
        'evidence_note': (
            'Seedance 2.6 当前策略为基于既有 2.5 经验与小样本对比的跨版本近似（approximation），'
            '严禁将 Seedance 2.5 规律直接冒充 2.6 已实拍真值；高风险动作镜建议先出短样实测。'
        ),
        'ref_syntax': '@ImageN 简洁声明权责，不复述参考图已锁定的长篇静态外貌细节。',
        'video_pacing': '5s 短镜聚焦 1–2 条连续大动作弧线，禁用机械的“定格微停 1–2 帧”人物卡死指令。',
    },
    'seedance-2.5': {
        'evidence_level': 'reference',
        'evidence_note': (
            '基于公开画布样本与 2.5 实操归纳（reference），用于 2.5 代多参工作流；跨版本迁移须重新核验。'
        ),
        'ref_syntax': '@ImageN / {{Mixed N}} 明确声明取何物与不继承边框/背景，多视图设定板需加不继承声明。',
        'video_pacing': '保持单条主导运镜轨迹与明确物理因果段，避免 7+ 张参考图互相打架。',
    },
    'veo': {
        'evidence_level': 'reference',
        'evidence_note': '基于 Veo 提示词结构实践（reference），强调直接物理动词与声音锚点。',
        'ref_syntax': '以 Ingredients / 简洁主体参照锚定核心人物与环境，避免过多冲突参考图。',
        'video_pacing': '用凝练直接的物理动作动词与同步现场音效推进，不硬塞亚秒级过密拆拍。',
    },
    'omni-1.2-flash': {
        'evidence_level': 'reference',
        'evidence_note': '基于 Omni 全正向短句结构实践（reference），强调无 NEG 块的清晰正向表达。',
        'ref_syntax': '用正向简洁指代绑定参考对象，显式声明单镜连续与洁净环境音。',
        'video_pacing': '全正向措辞描述单一连续动作与声场，避免复杂负向列表干扰模型注意力。',
    },
    'kling-v4-5': {
        'evidence_level': 'reference',
        'evidence_note': '基于 Kling 多机位/单帧工作流样本归纳（reference），支持长段与单关键帧流。',
        'ref_syntax': '@ElementN 或清晰主体/道具连续性声明；Kling 单帧/首尾帧流需锁清起止构图。',
        'video_pacing': '可承载较长段落或多机位切分，但严禁在同一拍内叠加相互冲突的运镜轨迹。',
    },
    'wan': {
        'evidence_level': 'reference',
        'evidence_note': '基于 Wan / HappyWan 多参与图生视频实践（reference）。',
        'ref_syntax': '清晰指向核心参考主体与背景；I2V 模式下不重复堆砌首帧已有静态外貌。',
        'video_pacing': '以直接运动动词和自然二级随动（发丝、衣摆、水花）驱动画面，减少抽象修饰词。',
    },
    'nano3': {
        'evidence_level': 'executable',
        'evidence_note': 'Nano Banana 3 生图与局部编辑规则明确（executable）：精确局部目标 + 未改区严格锁定。',
        'ref_syntax': '明确区分每张参考图只取何元素；I2I 局部改图显式写清改动目标并锁死其余区域完全不变。',
        'video_pacing': '静态成图聚焦单一视觉焦点、前中后景层级与真实材质光线。',
    },
    'midjourney': {
        'evidence_level': 'executable',
        'evidence_note': 'Midjourney 原生参数与精简词序规则明确（executable）：严禁破坏原生标志位。',
        'ref_syntax': '完整保留 --ar / --raw / --sref / --oref / --v / --niji 等原生参数，不强改语法风格。',
        'video_pacing': '删减“8K/超高清/大师杰作”等空泛画质词，改用具体摄影焦段、材质与构图词汇。',
    },
    'flux': {
        'evidence_level': 'reference',
        'evidence_note': 'Flux 构图层次与精确文字排印实践（reference）。',
        'ref_syntax': '清晰描述主体层级、光源方位与材质反光，画面内文字用精确引号锁死拼写。',
        'video_pacing': '避免矛盾风格词堆叠，以清晰自然语言直述空间层次与材质细节。',
    },
    'seedream': {
        'evidence_level': 'reference',
        'evidence_note': 'Seedream 构图与中英排印实践（reference）。',
        'ref_syntax': '精简构图说明 + 明确材质分离 + 引号锁死画面文字或声明洁净无字。',
        'video_pacing': '主体比例、光影方向与辅助元素职责一目了然，少堆空洞形容词。',
    },
    'neutral': {
        'evidence_level': 'reference',
        'evidence_note': '未识别具体模型或未知版本，回退至中性通用策略（reference），不套用特定厂商专有语法。',
        'ref_syntax': '清晰区分参考资产职责，不堆砌矛盾修饰词或跨平台专属标记。',
        'video_pacing': '保持清晰可见动作、单一主导机位与准确光影/材质描述，实拍前先小样验证。',
    },
}


def build_model_genre_strategy(
    *,
    model: str | None = None,
    submodel: str | None = None,
    generation_mode: str | None = None,
    medium: str | None = None,
    genre: str | None = None,
    topics: list[str] | None = None,
    duration: float | None = None,
) -> dict[str, Any]:
    """Build differentiated model x genre prompt strategy with explicit evidence grading."""
    norm_mode_in = str(generation_mode or '').strip().lower() or None
    inferred_is_video: bool | None = None
    if norm_mode_in in ('t2v', 'i2v', 'r2v'):
        inferred_is_video = True
    elif norm_mode_in in ('t2i', 'i2i'):
        inferred_is_video = False

    ident = _resolve_model_identity_safe(model, submodel, is_video=inferred_is_video)
    is_video = bool(ident['is_video'])
    mode = norm_mode_in or ('r2v' if is_video else 't2i')
    profile_key = ident['profile_key'] if ident['profile_key'] in _MODEL_STRATEGY_BASE else 'neutral'
    base = _MODEL_STRATEGY_BASE[profile_key]

    # Resolve active domains from genre + topics + mode
    domains, resolved_topics, _ = _detect_domains_and_topics(
        '',
        medium=medium,
        genre=genre,
        topics=topics,
        is_video=is_video,
        generation_mode=mode,
    )

    is_image = (not is_video) or mode in ('t2i', 'i2i')
    has_action = ('action_combat' in domains) or any(t in ('action_kinetics', 'wuxia_martial') for t in resolved_topics)
    has_commercial = ('commercial_ad' in domains) or any(
        t in ('commercial_showcase', 'product_hardware_3c', 'tabletop_beauty_food', 'automotive_motion', 'corporate_brand')
        for t in resolved_topics
    )
    has_drama = ('emotion_drama' in domains) or ('documentary' in domains) or any(
        t in ('dialogue_performance', 'romance_emotion', 'documentary_interview') for t in resolved_topics
    )
    has_suspense = ('suspense_thriller' in domains) or any(
        t in ('suspense_thriller', 'horror_supernatural', 'crime_procedural') for t in resolved_topics
    )
    has_fashion = 'fashion_portrait' in domains
    has_scifi_anime_mv = any(d in domains for d in ('scifi_fantasy', 'anime_comic_drama', 'music_video'))

    if is_image:
        genre_bucket = 'image_gen_edit'
    elif has_action and has_commercial:
        genre_bucket = 'compound_action_commercial'
    elif has_action:
        genre_bucket = 'high_impact_action'
    elif has_commercial:
        genre_bucket = 'commercial_still_life'
    elif has_suspense:
        genre_bucket = 'suspense_atmosphere'
    elif has_drama:
        genre_bucket = 'emotion_dialogue'
    elif has_fashion:
        genre_bucket = 'fashion_portrait'
    elif has_scifi_anime_mv:
        genre_bucket = 'scifi_anime_mv'
    else:
        genre_bucket = 'general'

    dos: list[str] = [base['ref_syntax'], base['video_pacing']]
    donts: list[str] = []
    prompt_structure_tips: list[str] = []

    if genre_bucket in ('high_impact_action', 'compound_action_commercial'):
        camera_and_pacing_policy = {
            'protect_speed_contrast': True,
            'allow_controlled_imbalance': True,
            'steady_camera_preferred': False,
            'anti_flattening_guard': (
                '严禁把高冲击动作片型一律改写成“平稳推进 / 沉稳 / 平顺 / 全程匀速跟拍”；'
                '必须明确保留急刹、爆发、失衡、滑退反震与镜头滞后/急追的速度反差。'
            ),
            'forbidden_flattening_terms': ['平稳推进', '沉稳', '平顺', '全程平稳', '匀速平滑跟拍'],
            'guidance': (
                '在动作发力拍保留猛烈速度反差与可见失控感（急刹打滑、反震踉跄、发丝衣摆惯性滞后），'
                '仅在需要看清全场攻防距离时选用有意识的稳固大全景而非把动作本身写平。'
            ),
        }
        dos.extend([
            '写清威胁/起手 → 支撑蓄力 → 接触位形变反震 → 滑退/失衡与缓冲恢复的物理因果。',
            '用近景物体后掠、地面参照物位移和停—爆速度差呈现力量，而非泛写“冲击力很强”。',
        ])
        donts.extend([
            '不要把高烈度动作压平为“沉稳、平顺、平稳推进”或全程匀速轨道滑行。',
            '不要在 5 秒内强塞 4+ 段碎拍或给人物本体下“机械定格两帧”指令。',
        ])
        if genre_bucket == 'compound_action_commercial':
            dos.append('复合商业动作镜须分段切分节奏：交锋拍保留速度反差与失控感，末段产品定版拍再切回稳控材质高光与清晰可读形态。')
    elif genre_bucket == 'commercial_still_life':
        camera_and_pacing_policy = {
            'protect_speed_contrast': False,
            'allow_controlled_imbalance': False,
            'steady_camera_preferred': True,
            'anti_flattening_guard': None,
            'forbidden_flattening_terms': [],
            'guidance': '商业静物与产品展示优先平稳控光、克制推轨/微距探针与准确材质反光，保产品比例与铭文不变形。',
        }
        dos.extend([
            '锁定产品实体支撑面、接触阴影、主光方向与可见功能/材质状态变化。',
            '保留 3 秒视觉记忆点与干净品牌留白，密字/Logo 严禁交由视频模型自由重绘。',
        ])
        donts.extend([
            '不要用无动机剧烈晃镜破坏产品轮廓和表面反光质感。',
            '不要只堆空泛广告口号而缺少物理接触与使用结果。',
        ])
    elif genre_bucket == 'emotion_dialogue':
        camera_and_pacing_policy = {
            'protect_speed_contrast': False,
            'allow_controlled_imbalance': False,
            'steady_camera_preferred': True,
            'anti_flattening_guard': None,
            'forbidden_flattening_terms': [],
            'guidance': '情感文戏与纪实对话优先平稳呼吸机位、视线与停顿留白，靠听者延迟反应与克制微动作推进情绪。',
        }
        dos.extend([
            '多人对话显式声明口型归属（仅说话人开口，其余闭口异步反应），触发词后再起视线/呼吸变化。',
            '用未完成动作与站位距离变化表达潜台词，给人物 0.5 秒呼吸停顿。',
        ])
        donts.extend([
            '不要硬套动作片高速甩摇或廉价旋转慢动作代替真实关系转折。',
            '不要让听者在说话人开口前提前抢戏或全员同步机械点头。',
        ])
    elif genre_bucket == 'suspense_atmosphere':
        camera_and_pacing_policy = {
            'protect_speed_contrast': False,
            'allow_controlled_imbalance': False,
            'steady_camera_preferred': True,
            'anti_flattening_guard': None,
            'forbidden_flattening_terms': [],
            'guidance': '悬疑惊悚保持克制逼近或静态压迫构图，善用遮挡与画外空间迟到揭示，不提前亮明全貌。',
        }
        dos.extend([
            '单镜只安排 1 次清晰信息变化，先给身体僵滞与视线反应再揭示异常源。',
            '抽去多余配乐，以单一物理声源（滴水、门锁、脚步）建立不安感。',
        ])
        donts.extend([
            '不要靠满屏畸变怪物或廉价突然大声效替代空间信息差。',
        ])
    elif genre_bucket == 'image_gen_edit':
        camera_and_pacing_policy = {
            'protect_speed_contrast': False,
            'allow_controlled_imbalance': False,
            'steady_camera_preferred': True,
            'anti_flattening_guard': None,
            'forbidden_flattening_terms': [],
            'guidance': '静态生图与 I2I 聚焦构图层级、参考权责隔离与未改区严格锁定，避免引入视频运镜时间轴废词。',
        }
        if mode == 'i2i':
            dos.append('I2I 局部改图须精确指明改动区域与目标效果，并显式锁死其余构图、人物、光线与未改物体保持不变。')
        else:
            dos.append('T2I 明确前中后景构图层级、唯一主光方向、具体材质与精确引号内文字（或声明洁净无字）。')
        donts.extend([
            '不要堆砌“8K/超高清/大师杰作”等空泛画质热词。',
            '不要把时间轴分秒运动描述混进单帧静态图提示词。',
        ])
    else:
        camera_and_pacing_policy = {
            'protect_speed_contrast': False,
            'allow_controlled_imbalance': False,
            'steady_camera_preferred': True if genre_bucket == 'fashion_portrait' else False,
            'anti_flattening_guard': None,
            'forbidden_flattening_terms': [],
            'guidance': '按镜头情绪与空间动机选择单一主导机位，保证主体肌理/尺度参照与光影方向连贯一致。',
        }
        if genre_bucket == 'fashion_portrait':
            dos.append('强调体态支点、布料滞后垂坠与自然毛孔微瑕，避免塑料磨皮。')
        elif genre_bucket == 'scifi_anime_mv':
            dos.append('明确世界规则参照物/核心母题与特效对环境光影的真实因果反馈。')
        donts.append('不要在同一镜中叠加彼此冲突的画风词或矛盾运镜指令。')

    if is_video and duration is not None:
        try:
            dur = float(duration)
            if dur <= 6.0:
                prompt_structure_tips.append(f'当前时长约 {dur:g}s：控制在 1–2 个连续主导动作拍内，留出受力结果与缓冲读出时间。')
            elif dur <= 12.0:
                prompt_structure_tips.append(f'当前时长约 {dur:g}s：可分 2–3 个清晰因果拍，确保每拍有明确空间起止点。')
            else:
                prompt_structure_tips.append(f'当前时长约 {dur:g}s：长段须显式锁死空间基准、道具账本与阶段转折点防漂移。')
        except (TypeError, ValueError):
            pass

    if str(medium or '').strip().lower() == '2d_anime':
        prompt_structure_tips.append('2D 动画媒介禁用实拍器材穿帮词，改用景别构图、图层视差、明暗剪影与随动滞后表达质感。')

    # Cross-version honesty flag for Seedance 2.6 or unknown versions
    cross_version_warning = None
    if profile_key == 'seedance-2.6':
        cross_version_warning = (
            'Seedance 2.6 规则当前标注为 approximation；所有源自 2.5 画布的经验仅作参考，不可冒充 2.6 实拍真值。'
        )
    elif profile_key == 'neutral':
        cross_version_warning = '未匹配已知模型档位，已回退为中性通用策略。'

    return {
        'model_version': ident['model_version'],
        'model_family': ident['model_family'],
        'profile_key': profile_key,
        'submodel': ident['submodel'],
        'generation_mode': mode,
        'is_video': is_video,
        'genre_bucket': genre_bucket,
        'active_domains': domains,
        'evidence_level': base['evidence_level'],
        'evidence_note': base['evidence_note'],
        'cross_version_warning': cross_version_warning,
        'camera_and_pacing_policy': camera_and_pacing_policy,
        'dos': list(dict.fromkeys(dos)),
        'donts': list(dict.fromkeys(donts)),
        'prompt_structure_tips': prompt_structure_tips,
    }


# ---------------------------------------------------------------------------
# Public API 2: assess_reference_assets
# ---------------------------------------------------------------------------
_SLOT_DECL_RE = re.compile(
    r'(?:@Image|@图片|\{\{\s*(?:Image|Mixed)\s*)(\d+)\s*(?:\}\})?\s*([^；;。\n【]{3,160})',
    re.IGNORECASE,
)

_ROLE_NORMALIZE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ('character_multiview', re.compile(r'(三视图|多视图|设定图|设定板|角色卡|人物外观|外貌锁定|turnaround|character[_\s-]?sheet|multiview)', re.IGNORECASE)),
    ('action_pose', re.compile(r'(动作参考|姿势参考|姿态参考|武打参考|构图参考|动作姿势|pose[_\s-]?ref|action[_\s-]?ref)', re.IGNORECASE)),
    ('composition_camera', re.compile(r'(机位参考|构图视角|镜头构图|分镜草图|火柴人|composition[_\s-]?ref|camera[_\s-]?ref|storyboard[_\s-]?sketch)', re.IGNORECASE)),
    ('spatial_sketch', re.compile(r'(俯视图|俯视草图|空间草图|动线图|站位图|平面图|topdown|floorplan|blocking[_\s-]?map)', re.IGNORECASE)),
    ('depth_or_whitebox', re.compile(r'(深度图|深度视频|白模|3d白模|骨骼视频|depth|whitebox|previz)', re.IGNORECASE)),
    ('keyframe', re.compile(r'(首帧|尾帧|关键帧|首尾帧|截帧|keyframe|start[_\s-]?frame|end[_\s-]?frame)', re.IGNORECASE)),
    ('environment', re.compile(r'(环境图|场景图|空景|背景图|场景底图|场景结构|environment|scene[_\s-]?bg|clean[_\s-]?env)', re.IGNORECASE)),
    ('prop_product', re.compile(r'(道具|武器|产品|商品|瓶身|手表|手机|载具|prop|product|vehicle)', re.IGNORECASE)),
    ('character', re.compile(r'(角色|人物|主角|人脸|面容|服装|character|portrait|face|outfit)', re.IGNORECASE)),
)

_HIGH_SPEED_ACTION_RE = re.compile(
    r'(高速打斗|打斗|搏杀|格斗|跑酷|翻滚|飞跃|腾跃|急刹|滑铲|追逐|对打|劈砍|拆招|武侠|'
    r'\bparkour\b|\bcombat\b|\bfight\b|\bchase\b|\bhigh[- ]speed\b)',
    re.IGNORECASE,
)
_EXTREME_PERSPECTIVE_RE = re.compile(
    r'(极端透视|超广角|鱼眼|大仰拍|大俯拍|垂直俯拍|贴地仰拍|荷兰角|倾斜角|90度滚转|90°滚转|倒置机位|'
    r'extreme\s+perspective|dutch\s+angle|fisheye|bird.?s[\s-]eye|worm.?s[\s-]eye|90\s*deg\s*roll)',
    re.IGNORECASE,
)
_COMPLEX_CAMERA_RE = re.compile(
    r'(一镜到底|单镜到底|长镜头穿梭|360度环绕|360°环绕|环绕子弹时间|穿越障碍|复杂运镜|绕拍穿门|90°滚转|'
    r'one[\s-]?take|oner|360\s*orbit|bullet\s*time|complex\s+camera|fpv\s+flythrough)',
    re.IGNORECASE,
)
_MULTI_ACTOR_BLOCKING_RE = re.compile(
    r'(多人调度|群战|围攻|三人|四人|多人交错|多方对峙|双人绕行|错身交锋|群像走位|'
    r'multi[- ]actor|crowd\s+blocking|three\s+characters|four\s+characters|group\s+fight)',
    re.IGNORECASE,
)
_STRONG_ANCHOR_KEYFRAME_RE = re.compile(
    r'(精准接戏|尾帧接续|无缝接上一镜|同位匹配剪辑|匹配切|定版\s*packshot|品牌定版|首尾帧精准对齐|'
    r'exact\s+match\s+cut|frame[\s-]accurate\s+continuation|hero\s+packshot|start[\s-]to[\s-]end\s+lock)',
    re.IGNORECASE,
)
_NEGATED_VIDEO_REF_RE = re.compile(
    r'(?:无|不用|不要|不靠|禁用|禁止|去掉|去除|放弃|取消|不喂|不使用|零)\s*'
    r'(?:3d\s*)?(?:白模|白膜|视频参考|参考视频|动作视频|深度视频|骨骼视频|运动视频|v2v)|'
    r'\bno\s+(?:3d\s+)?(?:whitebox|previz|video\s+ref(?:erence)?|motion\s+video|depth\s+video)\b|'
    r'\bwithout\s+(?:3d\s+)?(?:whitebox|previz|video\s+ref(?:erence)?)\b',
    re.IGNORECASE,
)
_EXPLICIT_WHITEBOX_REQUEST_RE = re.compile(
    r'(?:明确|要求|需要|采用|使用|启用|喂入|套用|参考|用|靠|通过)\s*[^\n，。；;]{0,8}'
    r'(?:3d\s*)?(?:白模|白膜|深度视频|骨骼视频|whitebox|previz)[^\n，。；;]{0,18}'
    r'(?:锁|控|复刻|驱动|引导|对齐|运镜|轨迹|动线|视频)|'
    r'(?:3d\s*)?(?:白模|白膜|whitebox|previz)\s*(?:视频|v2v)\s*(?:复刻|锁|控|引导|驱动)',
    re.IGNORECASE,
)


def _normalize_declared_role(raw_role: str | None, raw_desc: str | None = None) -> str | None:
    """Normalize explicit role/description text only (never called on filenames!)."""
    combined = f'{raw_role or ""} {raw_desc or ""}'.strip()
    if not combined:
        return None
    for canonical, pat in _ROLE_NORMALIZE_PATTERNS:
        if pat.search(combined):
            return canonical
    # Preserve explicit user-provided role string if non-empty
    if raw_role and str(raw_role).strip():
        return str(raw_role).strip().lower()
    return 'declared_other'


def assess_reference_assets(
    text: str,
    *,
    model: str | None = None,
    submodel: str | None = None,
    medium: str | None = None,
    genre: str | None = None,
    duration: float | None = None,
    refs: list[Any] | None = None,
    is_video: bool | None = None,
    has_initial_frame: bool = False,
    has_end_frame: bool = False,
    topics: list[str] | None = None,
) -> dict[str, Any]:
    """Assess reference asset applicability from explicit metadata & @ImageN declarations only."""
    raw_text = str(text or '')
    ident = _resolve_model_identity_safe(model, submodel, is_video=is_video)
    video_mode = bool(ident['is_video'])
    mode = _detect_generation_mode_safe(
        is_video=video_mode,
        refs=refs,
        has_initial_frame=has_initial_frame,
        has_end_frame=has_end_frame,
    )
    domains, active_topics, _ = _detect_domains_and_topics(
        raw_text,
        medium=medium,
        genre=genre,
        topics=topics,
        is_video=video_mode,
        generation_mode=mode,
    )

    # Extract explicit @ImageN / @图片N / {{Image N}} declarations from prompt text
    slot_declarations: dict[int, str] = {}
    for m in _SLOT_DECL_RE.finditer(raw_text):
        slot_idx = int(m.group(1))
        desc = m.group(2).strip(' ：:，,')
        if slot_idx not in slot_declarations and desc:
            slot_declarations[slot_idx] = desc

    parsed_refs: list[dict[str, Any]] = []
    cleanup_actions: list[dict[str, Any]] = []
    declared_roles: set[str] = set()
    all_visual_verified = True
    any_ref_present = False

    for idx, item in enumerate(refs or (), start=1):
        any_ref_present = True
        if isinstance(item, dict):
            slot = int(item['slot']) if isinstance(item.get('slot'), int) else idx
            raw_role = str(item.get('role') or item.get('type') or item.get('kind') or '').strip() or None
            raw_desc = str(item.get('desc') or item.get('description') or '').strip() or None
            slot_text_desc = slot_declarations.get(slot)
            conflict_raw = item.get('conflict') if 'conflict' in item else item.get('conflicts')
            visual_verified = bool(item.get('visual_verified'))
            if not visual_verified:
                all_visual_verified = False

            if raw_role or raw_desc:
                norm_role = _normalize_declared_role(raw_role, raw_desc)
                role_source = 'explicit_ref_metadata'
            elif slot_text_desc:
                norm_role = _normalize_declared_role(None, slot_text_desc)
                role_source = 'prompt_slot_declaration'
            else:
                norm_role = None
                role_source = 'undeclared'

            if norm_role:
                declared_roles.add(norm_role)

            conflict_list: list[str] = []
            if isinstance(conflict_raw, str) and conflict_raw.strip():
                conflict_list.append(conflict_raw.strip())
            elif isinstance(conflict_raw, (list, tuple)):
                conflict_list.extend(str(c).strip() for c in conflict_raw if str(c).strip())
            elif conflict_raw is True:
                conflict_list.append('已声明存在资产冲突（未附具体说明）')

            if conflict_list:
                cleanup_actions.append({
                    'priority': 'high',
                    'slot': slot,
                    'action': 'resolve_or_decouple_conflicting_asset',
                    'reason': '；'.join(conflict_list),
                    'guidance': (
                        f'参考槽位 @Image{slot} 已声明冲突（{"；".join(conflict_list)}），'
                        '生成前须先替换干净资产、拆图隔离或显式写入权责否定句，严禁直接带着冲突图硬抽。'
                    ),
                })

            parsed_refs.append({
                'slot': slot,
                'declared_role': norm_role,
                'raw_role': raw_role,
                'declared_desc': raw_desc or slot_text_desc,
                'role_source': role_source,
                'has_conflict': bool(conflict_list),
                'conflicts': conflict_list,
                'visual_verified': visual_verified,
            })
        else:
            # Bare string / filename: NEVER infer content or role from filename!
            all_visual_verified = False
            slot_text_desc = slot_declarations.get(idx)
            if slot_text_desc:
                norm_role = _normalize_declared_role(None, slot_text_desc)
                role_source = 'prompt_slot_declaration'
                if norm_role:
                    declared_roles.add(norm_role)
            else:
                norm_role = None
                role_source = 'undeclared'
            parsed_refs.append({
                'slot': idx,
                'declared_role': norm_role,
                'raw_role': None,
                'declared_desc': slot_text_desc,
                'role_source': role_source,
                'has_conflict': False,
                'conflicts': [],
                'visual_verified': False,
            })

    # Include @ImageN slots mentioned in text even when refs list was omitted
    existing_slots = {r['slot'] for r in parsed_refs}
    for slot_idx, desc in sorted(slot_declarations.items()):
        if slot_idx not in existing_slots:
            any_ref_present = True
            all_visual_verified = False
            norm_role = _normalize_declared_role(None, desc)
            if norm_role:
                declared_roles.add(norm_role)
            parsed_refs.append({
                'slot': slot_idx,
                'declared_role': norm_role,
                'raw_role': None,
                'declared_desc': desc,
                'role_source': 'prompt_slot_declaration',
                'has_conflict': False,
                'conflicts': [],
                'visual_verified': False,
            })

    if not any_ref_present:
        inspection_status = 'metadata_only_unverified'
        pixels_verified = False
    elif all_visual_verified:
        inspection_status = 'visual_verified'
        pixels_verified = True
    else:
        inspection_status = 'metadata_only_unverified'
        pixels_verified = False

    # Flag undeclared refs (so agent knows we didn't guess from filenames)
    undeclared_slots = [r['slot'] for r in parsed_refs if r['role_source'] == 'undeclared']
    if undeclared_slots:
        cleanup_actions.append({
            'priority': 'medium',
            'slot': undeclared_slots[0],
            'action': 'declare_ref_responsibility',
            'reason': f'槽位 {undeclared_slots} 仅提供文件或缺少 role/desc 及正文 @ImageN 职责声明，系统未根据文件名臆断内容。',
            'guidance': '请在参考元数据中注明 role/desc，或在提示词中写清 @ImageN 各自只负责外貌、环境、道具还是姿态构图。',
        })

    # Flag ref overload (>=7 refs often fight each other per LibTV 413-diff archaeology)
    if len(parsed_refs) >= 7:
        cleanup_actions.append({
            'priority': 'high',
            'slot': None,
            'action': 'trim_overloaded_refs',
            'reason': f'当前参考槽位达 {len(parsed_refs)} 个（>=7 图高负载），极易互相打架或引发槽位串味。',
            'guidance': '优先精简非核心参考图，聚焦主角多视图 + 干净空景 + 最多 1–2 个强必要道具/姿态参考。',
        })

    # Determine supplemental asset suggestions based strictly on shot intent + model capability
    scrubbed_action = knowledge_router._scrub_action_only(raw_text)
    scrubbed_general = knowledge_router._scrub_for_detection(raw_text)

    needs_high_speed_action = bool(_HIGH_SPEED_ACTION_RE.search(scrubbed_action)) or (
        'action_combat' in domains and 'action_kinetics' in active_topics
    )
    needs_extreme_perspective = bool(_EXTREME_PERSPECTIVE_RE.search(scrubbed_general))
    needs_complex_camera = bool(_COMPLEX_CAMERA_RE.search(scrubbed_general))
    needs_multi_actor = bool(_MULTI_ACTOR_BLOCKING_RE.search(scrubbed_general))
    needs_strong_anchor = bool(_STRONG_ANCHOR_KEYFRAME_RE.search(scrubbed_general))
    is_kling_single_frame = ident['model_family'] == 'kling' and (has_initial_frame or has_end_frame or mode == 'i2v')
    norm_genre_low = str(genre or '').strip().lower()
    norm_medium_low = str(medium or '').strip().lower()
    is_anime_performance_context = (
        norm_genre_low in ('theatrical_anime', 'ai_comic_drama', 'anime_mix', 'anime')
        or norm_medium_low == '2d_anime'
        or 'theatrical_anime_craft' in active_topics
    )
    explicit_no_video_ref = bool(_NEGATED_VIDEO_REF_RE.search(raw_text))
    scrubbed_no_neg_video = _NEGATED_VIDEO_REF_RE.sub(' ', raw_text)
    explicit_whitebox_request = (not explicit_no_video_ref) and bool(
        _EXPLICIT_WHITEBOX_REQUEST_RE.search(scrubbed_no_neg_video)
    )

    recommended_supplements: list[dict[str, Any]] = []

    if video_mode and needs_high_speed_action and 'action_pose' not in declared_roles:
        recommended_supplements.append({
            'asset_type': 'action_pose_ref',
            'priority': 'optional_high_value',
            'reason': '高速打斗/跑酷/高难肢体交互仅靠文字易飘或四肢错位，可按需挑最难表达的 1 拍补充干净动作姿势参考图。',
            'decoupling_rule': (
                '必须在提示词显式声明：仅参考动作姿势与发力重心，不参考人脸、服装、道具与背景；'
                '静图构图/姿态参考不保证锁定精确时间点，且注意控制总参考图数避免过载。'
                if is_anime_performance_context
                else '必须在提示词显式声明：仅参考动作姿势与发力重心，不参考人脸、服装、道具与背景。'
            ),
        })

    if needs_extreme_perspective and 'composition_camera' not in declared_roles:
        recommended_supplements.append({
            'asset_type': 'composition_camera_ref',
            'priority': 'optional_high_value',
            'reason': '极端透视/大仰俯/倾斜机位靠纯文字易自动拉平，可按需为最难写准的一拍补充构图/机位参考图。',
            'decoupling_rule': (
                '显式声明仅参考机位视角与透视构图，不继承参考图主体外观与场景内容；'
                '构图原画不保证锁死时间点，参考图已较多时优先精简。'
                if is_anime_performance_context
                else '显式声明仅参考机位视角与透视构图，不继承参考图主体外观与场景内容。'
            ),
        })

    if video_mode and needs_multi_actor and 'spatial_sketch' not in declared_roles:
        recommended_supplements.append({
            'asset_type': 'spatial_topdown_sketch',
            'priority': 'optional_high_value',
            'reason': '多人空间调度或复杂追逃走位易翻轴穿帮，可补充极简俯视动线/站位草图锁空间关系。',
            'decoupling_rule': '声明俯视草图仅控站位与运动轨迹，不继承草图线条、文字与灰白底色。',
        })

    should_suggest_whitebox = False
    if video_mode and 'depth_or_whitebox' not in declared_roles and not explicit_no_video_ref:
        if is_anime_performance_context:
            should_suggest_whitebox = explicit_whitebox_request
        else:
            should_suggest_whitebox = bool(
                needs_complex_camera
                or (needs_multi_actor and needs_high_speed_action)
                or explicit_whitebox_request
            )
    if should_suggest_whitebox:
        recommended_supplements.append({
            'asset_type': 'depth_or_3d_whitebox_video',
            'priority': 'conditional' if is_anime_performance_context else 'optional_high_value',
            'reason': (
                '已检测到明确使用白模/深度视频复刻运镜或物理轨迹的需求：可作为轨迹参考，但白模先宜作内部空间规划，'
                '喂入视频模型时可能继承白模僵硬动作并导致面部表情细节衰减。'
                if is_anime_performance_context
                else '复杂一镜到底/大角度滚转/多主体穿行靠静图难控运动轨迹，可按需用深度视频或 3D 白模视频控动线，但需权衡动作僵硬与面部细节衰减风险。'
            ),
            'decoupling_rule': (
                '深度/白模仅用于运镜与空间轨迹约束，光色与外观须由设定图和提示词补足；'
                '须留意视频参考可能继承僵硬姿势并削弱人物面部表情细节，表演细腻度优先时改用导演提示词 + 静图多视图/环境图。'
            ),
        })

    # Respect user default policy: multiview + clean env first; keyframes ONLY when strictly anchored
    keyframe_recommended = bool(video_mode and (needs_strong_anchor or is_kling_single_frame))
    if keyframe_recommended and not (has_initial_frame or has_end_frame or 'keyframe' in declared_roles):
        recommended_supplements.append({
            'asset_type': 'selective_keyframe',
            'priority': 'conditional',
            'reason': (
                '当前镜头命中强锚定场景（精准接戏/匹配切/品牌定版 Packshot 或单帧主导模型流），'
                '仅对此类强锚定镜建议按需补充首帧或首尾关键帧。'
            ),
            'decoupling_rule': '不要顺手推广为全片每镜必加首尾帧，常规镜头仍坚持角色多视图 + 干净环境图。',
        })

    has_multiview_or_char = bool(declared_roles & {'character_multiview', 'character'})
    has_env = 'environment' in declared_roles
    multiview_plus_env_sufficient = bool(
        video_mode
        and not keyframe_recommended
        and not cleanup_actions
        and not recommended_supplements
    )

    policy_note = (
        '默认坚持“角色多视图 + 干净环境图、必要时才用关键帧”；'
        '仅依据显式参考元数据与提示词 @ImageN 声明判断，未做视觉核验时绝不凭文件名臆断图像内容。'
    )
    if 'depth_or_whitebox' in declared_roles:
        policy_note += (
            ' 已声明白模/深度视频参考：请留意其可能继承僵硬姿势并削弱面部表情细节，'
            '仅在运镜/物理轨迹精确复刻优先于表演细腻度时保留。'
        )
    elif is_anime_performance_context:
        policy_note += (
            ' 高表演动画默认以自然语言导演提示词 + 分画风静图资产放开动作与表情，不自动追加白模视频参考。'
        )

    return {
        'default_policy': 'multiview_and_clean_env_first_keyframe_only_when_needed',
        'inspection_status': inspection_status,
        'pixels_verified': pixels_verified,
        'filename_inference_disabled': True,
        'model_family': ident['model_family'],
        'generation_mode': mode,
        'ref_count': len(parsed_refs),
        'parsed_refs': parsed_refs,
        'declared_roles': sorted(declared_roles),
        'has_character_ref_declared': has_multiview_or_char,
        'has_environment_ref_declared': has_env,
        'keyframe_recommended': keyframe_recommended,
        'multiview_plus_env_sufficient': multiview_plus_env_sufficient,
        'asset_cleanup_actions': cleanup_actions,
        'recommended_supplements': recommended_supplements,
        'policy_note': policy_note,
    }


# ---------------------------------------------------------------------------
# Public API 3: check_knowledge_coverage
# ---------------------------------------------------------------------------
def _guide_covers_topic(guide_item: dict[str, Any], tid: str) -> bool:
    """Strictly verify whether a retrieved guide excerpt genuinely covers a required topic."""
    if not isinstance(guide_item, dict):
        return False
    if guide_item.get('topic') == tid:
        return True
    item_topics = guide_item.get('topics')
    if isinstance(item_topics, (list, tuple, set)) and tid in item_topics:
        return True

    meta = knowledge_router.TOPIC_REGISTRY.get(tid)
    why = str(guide_item.get('why') or '')
    g_name = str(guide_item.get('guide') or '')
    g_sec = str(guide_item.get('section') or '')

    if meta:
        title_zh = str(meta.get('title_zh') or '')
        if title_zh and title_zh in why:
            return True
        if tid in why:
            return True
        for pref_guide, pref_sec in meta.get('preferred_guides') or ():
            if g_name == pref_guide:
                if not pref_sec or pref_sec in g_sec:
                    return True
        return False

    # Custom/domain topic fallback (must explicitly match why/guide/topic)
    dom_meta = CREATIVE_DOMAINS.get(tid)
    if dom_meta:
        if dom_meta['title_zh'] in why or tid in why:
            return True
        return any(_guide_covers_topic(guide_item, lt) for lt in dom_meta.get('linked_topics', ()))
    return tid in why or tid == g_name


def _observable_task_for_topic(tid: str) -> tuple[str, str, str, list[str]]:
    """Return (title_zh, observable_task, review_question, expected_guides) for a topic."""
    meta = knowledge_router.TOPIC_REGISTRY.get(tid)
    if meta:
        title = str(meta.get('title_zh') or tid)
        directives = meta.get('directives') or ()
        questions = meta.get('review_questions') or ()
        expected = [
            f'{g}#{s}' if s else g
            for g, s in (meta.get('preferred_guides') or ())
        ]
        task = directives[0] if directives else f'核对 {title} 对应的画面可见行为与因果逻辑。'
        q = questions[0] if questions else f'当前镜头是否满足 {title} 的核心专业底线？'
        return title, task, q, expected

    dom = CREATIVE_DOMAINS.get(tid)
    if dom:
        title = dom['title_zh']
        qs = dom.get('director_questions') or ()
        sc = dom.get('scaffold_focus') or ()
        task = sc[0] if sc else f'落实 {title} 的核心导演决策与可见画面表达。'
        q = qs[0] if qs else f'当前镜头是否落实了 {title} 专业要求？'
        return title, task, q, []

    return tid, f'核对主题 {tid} 对应的专业知识与画面可观察结果。', f'主题 {tid} 是否已在镜头中落实？', []


def check_knowledge_coverage(
    knowledge_review: dict[str, Any] | None,
    *,
    required_topics: list[str] | None = None,
    brief_topics: list[str] | None = None,
) -> dict[str, Any]:
    """Audit full knowledge-topic coverage without dropping truncated/non-primary domains."""
    kr = knowledge_review if isinstance(knowledge_review, dict) else None

    # Full union of required topics (NEVER truncated to top 2 guides!)
    all_required: list[str] = []
    sources_to_union: list[Any] = [
        required_topics,
        kr.get('required_topics') if kr else None,
        kr.get('active_topics') if kr else None,
        brief_topics,
    ]
    for src in sources_to_union:
        if isinstance(src, (list, tuple)):
            for item in src:
                tid = str(item or '').strip()
                if tid and tid not in all_required:
                    all_required.append(tid)

    reasons: list[str] = []
    if kr is None:
        degraded = True
        retrieval_status = 'missing'
        insufficient_context = True
        warnings: list[str] = []
        retrieved_guides: list[dict[str, Any]] = []
        explicit_covered: set[str] = set()
        reasons.append('missing_knowledge_review')
    else:
        retrieval_status = str(kr.get('retrieval_status') or 'unknown').strip().lower()
        degraded = retrieval_status != 'ok'
        if degraded:
            reasons.append(f'retrieval_degraded:{retrieval_status}')
        insufficient_context = bool(kr.get('insufficient_context'))
        if insufficient_context:
            reasons.append('insufficient_context')
        warnings = [str(w) for w in (kr.get('warnings') or ()) if str(w).strip()]
        if warnings:
            reasons.append(f'knowledge_warnings_present:{len(warnings)}')
        if str(kr.get('review_status') or '').strip().lower() == 'needs_review':
            reasons.append('upstream_review_status_needs_review')

        retrieved_guides = []
        for bucket_key in ('primary_guides', 'supporting_excerpts', 'topic_guides'):
            bucket = kr.get(bucket_key)
            if isinstance(bucket, list):
                for entry in bucket:
                    if isinstance(entry, dict):
                        retrieved_guides.append(entry)

        explicit_covered = set()
        if not degraded and isinstance(kr.get('covered_topics'), (list, tuple, set)):
            explicit_covered.update(str(t).strip() for t in kr['covered_topics'] if str(t).strip())

    if not all_required:
        insufficient_context = True
        if 'no_required_topics' not in reasons:
            reasons.append('no_required_topics')

    covered_topics: list[str] = []
    uncovered_topics: list[str] = []
    per_topic_tasks: list[dict[str, Any]] = []

    for tid in all_required:
        title_zh, observable_task, review_question, expected_guides = _observable_task_for_topic(tid)
        matched_anchors: list[str] = []
        if not degraded:
            for g in retrieved_guides:
                if _guide_covers_topic(g, tid):
                    g_ref = f"{g.get('guide', '')}:{g.get('line', '')}".rstrip(':')
                    if g.get('section'):
                        g_ref = f"{g.get('guide', '')}#{g.get('section')}"
                    if g_ref and g_ref not in matched_anchors:
                        matched_anchors.append(g_ref)

        is_covered = (not degraded) and (bool(matched_anchors) or tid in explicit_covered)
        if is_covered:
            covered_topics.append(tid)
            gap_status = 'covered_ready_to_apply'
        else:
            uncovered_topics.append(tid)
            gap_status = 'degraded_retrieval_gap' if degraded else 'uncovered_gap'

        per_topic_tasks.append({
            'topic': tid,
            'title_zh': title_zh,
            'covered': is_covered,
            'gap_status': gap_status,
            'guide_sources': matched_anchors if is_covered else expected_guides,
            'observable_task': observable_task,
            'review_question': review_question,
        })

    if uncovered_topics:
        reasons.append(f'uncovered_topics:{",".join(uncovered_topics)}')

    needs_review = bool(
        degraded
        or uncovered_topics
        or insufficient_context
        or warnings
        or (kr is None)
        or (kr is not None and str(kr.get('review_status') or '').strip().lower() == 'needs_review')
    )
    status = 'needs_review' if needs_review else 'ready_for_agent_review'

    libtv_status = None
    if kr and isinstance(kr.get('libtv_recommendations'), dict):
        libtv_status = kr['libtv_recommendations'].get('execution_status')

    return {
        'status': status,
        'human_review_required': True,
        'retrieval_status': retrieval_status,
        'degraded': degraded,
        'insufficient_context': insufficient_context,
        'required_topics': all_required,
        'covered_topics': covered_topics,
        'uncovered_topics': uncovered_topics,
        'warning_count': len(warnings),
        'reasons': list(dict.fromkeys(reasons)),
        'per_topic_tasks': per_topic_tasks,
        'libtv_execution_status': libtv_status,
        'review_discipline_note': (
            '自动检索、指南命中与外部 Skill 推荐均不等于已完成导演审阅；'
            '凡存在未覆盖必需主题、检索降级或可观察告警，必须先补齐对应专业核查再放行。'
        ),
    }


# ---------------------------------------------------------------------------
# Internal helpers for director_brief
# ---------------------------------------------------------------------------
def _select_bundled_examples(
    domains: list[str],
    topics: list[str],
    mode: str,
    *,
    limit: int = 4,
) -> list[dict[str, Any]]:
    """Rank and return bundled curated structural examples covering active domains."""
    dom_set = set(domains)
    top_set = set(topics)
    scored: list[tuple[int, int, dict[str, Any]]] = []
    for idx, ex in enumerate(BUNDLED_CURATED_EXAMPLES):
        ex_doms = set(ex['domains'])
        ex_tops = set(ex['topics'])
        dom_overlap = len(dom_set & ex_doms)
        top_overlap = len(top_set & ex_tops)
        mode_bonus = 1 if mode in ex['modes'] else 0
        score = dom_overlap * 4 + top_overlap * 2 + mode_bonus
        if dom_overlap > 0 or top_overlap > 0:
            scored.append((score, -idx, ex))

    if not scored:
        # Neutral fallback: surface image example for image mode, else general drama + bainaio
        fallback_ids = ('bundled_cross_image_gen_edit',) if mode in ('t2i', 'i2i') else (
            'bundled_bainiao', 'bundled_cross_emotion_drama',
        )
        return [
            {
                'id': ex['id'],
                'title': ex['title'],
                'domains': list(ex['domains']),
                'evidence_status': ex['evidence_status'],
                'source': ex['source'],
                'model_context': ex['model_context'],
                'craft_takeaway': ex['craft_takeaway'],
                'transferable': list(ex['transferable']),
                'not_applicable_when': list(ex['not_applicable_when']),
            }
            for ex in BUNDLED_CURATED_EXAMPLES
            if ex['id'] in fallback_ids
        ]

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)

    # For compound genres, ensure at least 1 top example per activated domain where available
    chosen: list[dict[str, Any]] = []
    chosen_ids: set[str] = set()
    for dom in domains:
        for _, _, ex in scored:
            if dom in ex['domains'] and ex['id'] not in chosen_ids:
                chosen.append(ex)
                chosen_ids.add(ex['id'])
                break
        if len(chosen) >= limit:
            break

    for _, _, ex in scored:
        if len(chosen) >= limit:
            break
        if ex['id'] not in chosen_ids:
            chosen.append(ex)
            chosen_ids.add(ex['id'])

    return [
        {
            'id': ex['id'],
            'title': ex['title'],
            'domains': list(ex['domains']),
            'evidence_status': ex['evidence_status'],
            'source': ex['source'],
            'model_context': ex['model_context'],
            'craft_takeaway': ex['craft_takeaway'],
            'transferable': list(ex['transferable']),
            'not_applicable_when': list(ex['not_applicable_when']),
        }
        for ex in chosen
    ]


def _query_local_corpus(
    *,
    text: str,
    model: str | None,
    submodel: str | None,
    model_family: str,
    generation_mode: str,
    medium: str | None,
    genre: str | None,
    duration: float | None,
    refs: list[Any] | None,
    is_video: bool,
    topics: list[str],
    engine_dir: str | Path | None,
    limit: int = 3,
) -> tuple[str, list[dict[str, Any]]]:
    """Lazily query prompt_corpus.search_examples without coupling to private DB paths."""
    try:
        import prompt_corpus  # noqa: PLC0415
        search_fn = getattr(prompt_corpus, 'search_examples', None)
        if not callable(search_fn):
            return 'unavailable', []
        raw = _call_optional_helper(search_fn, {
            'query': text,
            'text': text,
            'model': model,
            'submodel': submodel,
            'model_family': model_family,
            'generation_mode': generation_mode,
            'medium': medium,
            'genre': genre,
            'duration': duration,
            'refs': refs,
            'is_video': is_video,
            'topics': topics,
            'engine_dir': engine_dir,
            'limit': limit,
        })
    except Exception:
        return 'unavailable', []

    items: list[Any] = []
    raw_status = None
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, dict):
        raw_status = str(raw.get('status') or '').strip().lower() or None
        for key in ('matches', 'results', 'examples', 'items'):
            val = raw.get(key)
            if isinstance(val, list):
                items = val
                break

    cleaned = [dict(x) for x in items if isinstance(x, dict)][:limit]
    if cleaned:
        return 'ok', cleaned
    if raw_status in ('missing', 'corrupt'):
        return raw_status, []
    return 'empty', []


def _query_local_feedback(
    *,
    model: str | None,
    submodel: str | None,
    generation_mode: str,
    topics: list[str],
    genre: str | None,
    medium: str | None,
    engine_dir: str | Path | None,
    limit: int = 3,
) -> tuple[str, list[dict[str, Any]]]:
    """Lazily query prompt_feedback.query_cases preserving original verification/review status."""
    try:
        import prompt_feedback  # noqa: PLC0415
        query_fn = getattr(prompt_feedback, 'query_cases', None)
        if not callable(query_fn):
            return 'unavailable', []
        raw = _call_optional_helper(query_fn, {
            'model': model,
            'submodel': submodel,
            'generation_mode': generation_mode,
            'topics': topics,
            'genre': genre,
            'medium': medium,
            'engine_dir': engine_dir,
            'limit': limit,
        })
    except Exception:
        return 'unavailable', []

    items: list[Any] = []
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, dict):
        for key in ('cases', 'results', 'matches', 'items'):
            val = raw.get(key)
            if isinstance(val, list):
                items = val
                break

    normalized: list[dict[str, Any]] = []
    for entry in items[:limit]:
        if not isinstance(entry, dict):
            continue
        copy = dict(entry)
        outcome = str(copy.get('outcome') or copy.get('status') or 'unverified').strip().lower()
        review_level = str(
            copy.get('verification_level')
            or copy.get('review_level')
            or copy.get('verification_status')
            or copy.get('evidence_level')
            or 'unverified'
        ).strip().lower()
        non_verified_levels = (
            'unverified', 'observed_unverified', 'failed_experiment',
            'draft', 'failed', 'rejected', 'pending',
        )
        is_verified_success = (
            outcome in ('success', 'improved', 'passed', 'verified_success', 'good', 'approved')
            and review_level not in non_verified_levels
            and bool(
                copy.get('verification_level')
                or copy.get('review_level')
                or copy.get('verification_status')
                or copy.get('verified')
            )
        )
        copy.setdefault('outcome', outcome)
        copy.setdefault('review_level', review_level)
        copy['is_verified_success'] = is_verified_success
        if not is_verified_success:
            copy['caution_note'] = (
                '原始记录非已审实拍成功（可能为未验证/失败/混合案例），严禁包装为已验证成功经验。'
            )
        normalized.append(copy)

    return ('ok' if normalized else 'empty'), normalized


def _build_jargon_translations(text: str, domains: list[str]) -> list[dict[str, Any]]:
    """Surface jargon translations matched in text first, followed by domain-relevant items."""
    raw = str(text or '')
    low = raw.lower()
    dom_set = set(domains)
    matched: list[dict[str, Any]] = []
    domain_relevant: list[dict[str, Any]] = []

    for item in _JARGON_TRANSLATIONS:
        keys = (item['term'],) + tuple(item.get('aliases') or ())
        hit = any((k.lower() in low) for k in keys if k)
        packed = {
            'term': item['term'],
            'matched_in_text': hit,
            'domain': item['domain'],
            'visible_action': item['visible_action'],
            'spatial_path': item['spatial_path'],
            'physical_or_env_feedback': item['physical_or_env_feedback'],
            'avoid_abstract_phrasing': item['avoid_abstract_phrasing'],
        }
        if hit:
            matched.append(packed)
        elif item['domain'] in dom_set:
            domain_relevant.append(packed)

    out = matched + domain_relevant[:max(2, 5 - len(matched))]
    if not out:
        # Neutral baseline helpful translations
        for item in _JARGON_TRANSLATIONS[:3]:
            out.append({
                'term': item['term'],
                'matched_in_text': False,
                'domain': item['domain'],
                'visible_action': item['visible_action'],
                'spatial_path': item['spatial_path'],
                'physical_or_env_feedback': item['physical_or_env_feedback'],
                'avoid_abstract_phrasing': item['avoid_abstract_phrasing'],
            })
    return out


def _build_compile_template_hints(
    domains: list[str],
    topics: list[str],
    *,
    is_video: bool,
    mode: str,
    duration: float | None,
) -> dict[str, Any]:
    """Map active domains/modes to prompt_craft.compile_shot_prompt templates and fields."""
    if not is_video or mode in ('t2i', 'i2i'):
        fields = ['reference_authority', 'optics_spec', 'lighting', 'style_notes']
        if mode == 'i2i':
            fields.insert(0, 'edit_instruction')
        return {
            'recommended_template': None,
            'alternate_templates': [],
            'priority_fields': fields,
            'field_guidance': {
                'edit_instruction': 'I2I 局部改图时精确写明唯一修改目标，并显式锁定其余未改区域不变。',
                'reference_authority': '写清每张参考图只取何要素（人物/服装/构图/材质）以及不继承项。',
                'optics_spec': '指定画幅、构图层级与具体焦段/景深，不用空泛 8K 画质词。',
                'lighting': '明确单一主光方向、色温与材质反光差异。',
            },
            'mixed_media_fields': [],
        }

    recommended = 'drama_script_supervisor'
    alternates: list[str] = []
    if 'action_combat' in domains or 'action_kinetics' in topics or 'wuxia_martial' in topics:
        recommended = 'action_physics_choreography'
        alternates = ['drama_script_supervisor', 'micro_insert_bridge']
    elif any(d in domains for d in ('commercial_ad', 'fashion_portrait', 'music_video')) and (
        duration is None or duration <= 6.0
    ):
        recommended = 'micro_insert_bridge'
        alternates = ['drama_script_supervisor', 'action_physics_choreography']
    elif 'scifi_fantasy' in domains and 'action_combat' not in domains:
        recommended = 'action_physics_choreography' if (duration is not None and duration <= 6.0) else 'drama_script_supervisor'
        alternates = ['micro_insert_bridge', 'action_physics_choreography']
    else:
        recommended = 'drama_script_supervisor'
        alternates = ['micro_insert_bridge', 'action_physics_choreography']

    priority_fields: list[str] = []
    for dom in domains:
        for f in CREATIVE_DOMAINS[dom].get('priority_fields') or ():
            if f not in priority_fields:
                priority_fields.append(f)
    if not priority_fields:
        priority_fields = ['spatial_map', 'story_goal', 'reference_authority', 'optics_spec']

    mixed_media_fields: list[str] = []
    if 'mixed_media_interaction' in topics or 'anime_comic_drama' in domains:
        mixed_media_fields = ['prep_action', 'interaction_anchor', 'contact_zone', 'physical_feedback']

    field_guidance_catalog = {
        'spatial_map': '交代人物/主体起止方位、左右轴线、障碍距离与景深参照物。',
        'combat_physics': '写清支撑腿蓄力、发力路线、接触点形变反震、位移落点与失衡/喘息代价。',
        'reference_authority': '明确每个 @ImageN 只锁定外观/环境/道具还是姿态构图，声明不继承边框底色。',
        'prop_ledger': '登记关键道具归属手、数量唯一性与损毁只增不减状态。',
        'speaker_lock': '多人对话锁死仅说话人动口型，其余闭口异步微反应并在触发词后启动。',
        'story_goal': '明确本镜唯一核心视觉变化、潜台词或信息揭示目的。',
        'optics_spec': '写清镜头焦段、光影主源方向、色温与材质反光（2D 动画避实拍器材词）。',
        'prep_action': '跨画风/虚实互动前交代身体预备动作。',
        'contact_zone': '明确跨画风实体与虚拟介质的接触部位与接触阴影。',
        'physical_feedback': '写出破界或接触引发的形变、凹陷、飞溅或反作用反馈。',
        'lighting': '明确单一主光方向与冷暖分层。',
        'style_notes': '简洁锁定核心画风/媒介与去塑料感肌理要求。',
    }
    field_guidance = {k: field_guidance_catalog[k] for k in priority_fields if k in field_guidance_catalog}

    return {
        'recommended_template': recommended,
        'alternate_templates': [t for t in alternates if t != recommended],
        'priority_fields': priority_fields,
        'field_guidance': field_guidance,
        'mixed_media_fields': mixed_media_fields,
    }


# ---------------------------------------------------------------------------
# Public API 4: director_brief
# ---------------------------------------------------------------------------
def director_brief(
    text: str,
    *,
    model: str | None = None,
    submodel: str | None = None,
    medium: str | None = None,
    genre: str | None = None,
    duration: float | None = None,
    refs: list[Any] | None = None,
    is_video: bool | None = None,
    has_initial_frame: bool = False,
    has_end_frame: bool = False,
    topics: list[str] | None = None,
    engine_dir: str | Path | None = None,
    knowledge_review: dict[str, Any] | None = None,
    include_corpus: bool = True,
    include_feedback: bool = True,
) -> dict[str, Any]:
    """Generate a deterministic cross-genre director brief without rewriting user prose."""
    raw_text = str(text or '').strip()
    ident = _resolve_model_identity_safe(model, submodel, is_video=is_video)
    video_mode = bool(ident['is_video'])
    mode = _detect_generation_mode_safe(
        is_video=video_mode,
        refs=refs,
        has_initial_frame=has_initial_frame,
        has_end_frame=has_end_frame,
    )

    domains, detected_topics, detection_evidence = _detect_domains_and_topics(
        raw_text,
        medium=medium,
        genre=genre,
        topics=topics,
        is_video=video_mode,
        generation_mode=mode,
    )

    # Director questions across ALL activated domains (compound genres keep every domain's key questions)
    director_questions: list[dict[str, str]] = []
    per_domain_limit = 2 if len(domains) >= 2 else 3
    for dom in domains:
        meta = CREATIVE_DOMAINS[dom]
        for q in (meta.get('director_questions') or ())[:per_domain_limit]:
            director_questions.append({
                'domain': dom,
                'domain_title': meta['title_zh'],
                'question': q,
            })
    if not director_questions:
        director_questions.append({
            'domain': 'general',
            'domain_title': '通用导演构思',
            'question': '本镜唯一的核心视觉变化、主体动机与空间起止方位是什么？',
        })

    # Concise non-injecting writing scaffold
    domain_focus = [
        {
            'domain': dom,
            'domain_title': CREATIVE_DOMAINS[dom]['title_zh'],
            'flow': CREATIVE_DOMAINS[dom]['scaffold_focus'][0],
        }
        for dom in domains
    ]
    if video_mode:
        core_order = [
            '1. 资产权责（仅列需要锚定的参考图分工，不复述参考图已锁定静态外观）',
            '2. 空间基准与起始态势（方位、障碍距离、起手威胁或关系距离）',
            '3. 核心可见动作与因果演进（发力/接触/位移/反应，按时长控拍数）',
            '4. 机位动机、光影材质与纯现场声场（无 BGM/无字幕要求按需显式声明）',
        ]
    elif mode == 'i2i':
        core_order = [
            '1. 精确改动目标（仅指出需要修改的局部对象或属性）',
            '2. 未改区严格锁定（显式保持构图、人物、光线与其余区域完全不变）',
            '3. 材质与光照融合（改动区与原图主光方向、色温、阴影自然匹配）',
        ]
    else:
        core_order = [
            '1. 主视觉焦点与前中后景构图层级',
            '2. 参考图权责隔离（若有参考图，声明各取何元素与不继承项）',
            '3. 具体材质、单一主光方向与色彩层次',
            '4. 精确引号内画面文字或洁净无字声明',
        ]

    writing_scaffold = {
        'mode': mode,
        'do_not_inject_verbatim': True,
        'core_order': core_order,
        'domain_focus': domain_focus,
        'concise_rules': [
            '此框架仅供 Agent 导演构思参考，严禁把模板标题或套话直接硬塞进用户原稿。',
            '优先用可见行为、空间起终点和物理/环境反馈替代抽象质感形容词。',
        ],
    }

    strategy = build_model_genre_strategy(
        model=model,
        submodel=submodel,
        generation_mode=mode,
        medium=medium,
        genre=genre,
        topics=detected_topics,
        duration=duration,
    )
    asset_assessment = assess_reference_assets(
        raw_text,
        model=model,
        submodel=submodel,
        medium=medium,
        genre=genre,
        duration=duration,
        refs=refs,
        is_video=video_mode,
        has_initial_frame=has_initial_frame,
        has_end_frame=has_end_frame,
        topics=detected_topics,
    )
    knowledge_coverage = check_knowledge_coverage(
        knowledge_review,
        brief_topics=detected_topics,
    )
    jargon_translations = _build_jargon_translations(raw_text, domains)
    compile_hints = _build_compile_template_hints(
        domains,
        detected_topics,
        is_video=video_mode,
        mode=mode,
        duration=duration,
    )
    bundled_examples = _select_bundled_examples(domains, detected_topics, mode, limit=max(3, len(domains) + 1))

    if include_corpus:
        corpus_status, local_corpus_matches = _query_local_corpus(
            text=raw_text,
            model=ident['model_version'],
            submodel=ident['submodel'],
            model_family=ident['model_family'],
            generation_mode=mode,
            medium=medium,
            genre=genre,
            duration=duration,
            refs=refs,
            is_video=video_mode,
            topics=detected_topics,
            engine_dir=engine_dir,
        )
    else:
        corpus_status, local_corpus_matches = 'disabled', []

    if include_feedback:
        feedback_status, feedback_cases = _query_local_feedback(
            model=ident['model_version'],
            submodel=ident['submodel'],
            generation_mode=mode,
            topics=detected_topics,
            genre=genre,
            medium=medium,
            engine_dir=engine_dir,
        )
    else:
        feedback_status, feedback_cases = 'disabled', []

    out: dict[str, Any] = {
        'role_split': {
            'is_llm_rewriter': False,
            'program_responsibilities': [
                '确定性解析模型版本、生成模式、跨题材/复合题材与专业主题',
                '召回引擎随包结构化范例与可选本地语料/反馈经验（严格分源不混同）',
                '依据显式元数据与 @ImageN 声明做资产适用性与冲突排查（不靠文件名臆断）',
                '全量核查必需专业知识主题覆盖缺口并输出可执行分主题验收任务',
                '提供分模型 × 分题材差异化策略与反向约束保护规则',
            ],
            'agent_responsibilities': [
                '结合导演问题完成真正的创意取舍、空间调度与情绪/动作节奏构思',
                '将专业术语转译为自然流畅、具体可见的画面行为与物理因果',
                '在不破坏用户锁定语义与原稿语气的前提下完成最终提示词撰写或改写',
            ],
            'boundary_note': (
                '本模块是确定性导演简报、知识转译与缺口检查器，不是 LLM 自动重写器；'
                '不往用户原稿硬塞模板套话，也不代替 Agent 或人工完成最终审美拍板。'
            ),
        },
        'model_identity': {
            'raw_model': ident['raw_model'],
            'model_version': ident['model_version'],
            'model_family': ident['model_family'],
            'profile_key': ident['profile_key'],
            'submodel': ident['submodel'],
            'is_video': video_mode,
            'generation_mode': mode,
        },
        'detected_domains': domains,
        'domain_titles': [CREATIVE_DOMAINS[d]['title_zh'] for d in domains],
        'is_compound_genre': len(domains) >= 2,
        'detected_topics': detected_topics,
        'detection_evidence': detection_evidence,
        'director_questions': director_questions,
        'jargon_to_visible_translations': jargon_translations,
        'writing_scaffold': writing_scaffold,
        'compile_template_hints': compile_hints,
        'model_genre_strategy': strategy,
        'asset_assessment': asset_assessment,
        'knowledge_coverage': knowledge_coverage,
        'bundled_curated_examples': bundled_examples,
        'local_corpus_matches': local_corpus_matches,
        'corpus_status': corpus_status,
        'feedback_cases': feedback_cases,
        'feedback_status': feedback_status,
    }

    if 'action_kinetics' in detected_topics or 'wuxia_martial' in detected_topics:
        subtypes = knowledge_router._infer_action_subtypes(raw_text, detected_topics)
        out['action_kinetic_rings'] = knowledge_router.select_action_kinetic_rings(subtypes)

    return out
