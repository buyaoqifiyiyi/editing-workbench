#!/usr/bin/env python3
"""Offline real-work public canvas prompt corpus indexer and privacy-safe retriever.

Explicitly imports local public canvas JSON snapshots into a dedicated SQLite index
(`<engine_dir>/prompt_corpus.sqlite3`, independent of `prompt_cases.sqlite3`) via atomic
temp-file replacement. Stores ONLY structural features, duration/reference statistics,
anonymized author hashes, and synthesized director-ready transferable takeaways — never
raw prompt full text, signed URLs, secrets, local paths, or author identities.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import statistics
from typing import Any
from uuid import uuid4

import knowledge_router

SCHEMA_VERSION = '1'
EVIDENCE_STATUS = 'unverified_public_canvas_node'
EVIDENCE_DISCLAIMER = (
    '来源为公开画布生成节点与资源元数据（unverified_public_canvas_node），正片是否采用及成片效果未证实；'
    '仅存储脱敏结构特征、长度统计与提炼后的可迁移要点，不保存原始提示词全文、签名 URL、本地路径或作者真实身份。'
)

_AUTHOR_HASH_SALT = 'openedit-prompt-corpus-v1:'

# ---------------------------------------------------------------------------
# Sanitization & exclusion regexes
# ---------------------------------------------------------------------------
_URL_RE = re.compile(r'(?:https?|ftp|file)://[^\s"\'<>）)】\]]+|data:[a-z0-9/+.-]+;base64,[A-Za-z0-9+/=]+', re.IGNORECASE)
_LOCAL_PATH_RE = re.compile(
    r'(?:[A-Za-z]:\\[^\s"\'<>，。；;）)】\]]+|/(?:Users|home|var|opt|etc|tmp|mnt|Volumes)/[^\s"\'<>，。；;）)】\]]+)',
    re.IGNORECASE,
)
_SECRET_RE = re.compile(
    r'(?:(?:sig|token|signature|access_key|secret|api[_-]?key|x-amz-[a-z-]+)\s*=\s*[A-Za-z0-9._~:/?#\[\]@!$&\'()*+,;=%-]+'
    r'|Bearer\s+[A-Za-z0-9._~+/=-]{8,}|sk-[A-Za-z0-9_-]{12,})',
    re.IGNORECASE,
)
_EMAIL_RE = re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b')
_PHONE_RE = re.compile(r'(?<!\d)(?:\+?86[-\s]?)?1[3-9]\d{9}(?!\d)')
_SOCIAL_HANDLE_RE = re.compile(r'(?:抖音|小红书|微博|B站|vx|微信号?|wx|QQ|IG|Twitter|X)\s*[:：]?\s*@?[A-Za-z0-9_\u4e00-\u9fff-]{2,24}', re.IGNORECASE)

_UPSCALER_MODEL_RE = re.compile(
    r'(?:upscal|subtitle[-_]?eraser|eraser|super[-_]?res|denoise|interpolat|topaz-video|volcano-video-upscaler)',
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Catalog category labels (safe public taxonomy only)
# ---------------------------------------------------------------------------
_CAT_LABELS: dict[int, str] = {
    1900: '全网爆款',
    1100: '商业广告',
    1200: '专业影视',
    1300: '动漫游戏',
    9006: '动漫挑战赛',
    1800: '短剧漫剧',
    1950: '教学教程',
    1600: '工具演示',
    1500: '教育生活',
    3067: 'AI电影单元',
    8264: '手机AI短片',
    3062: 'AI短片创作',
    3063: '剧场计划',
    1000: '精选画布',
}
_PRIMARY_CAT_ORDER = (1900, 1100, 1200, 1300, 9006, 1800, 1950, 1600, 1500, 3067, 8264, 3062, 3063, 1000)

# ---------------------------------------------------------------------------
# Scrubbing patterns to prevent negation / SFX / dialogue quote false positives
# ---------------------------------------------------------------------------
_PROHIBITION_CLAUSE_RE = re.compile(
    r'(?:严禁|禁止|切勿|不要|避免|不可|不得|绝不|绝无|杜绝|不含|不涉及|不拍|无任何|'
    r'do\s+not|don\'t|never|avoid|without|forbid(?:den)?|no\s+(?:fighting|combat|chase|action|dialogue|speech|subtitles?|text|bgm|music))'
    r'[^，。；;\n！？!?]{0,36}',
    re.IGNORECASE,
)
_ANGLE_SFX_RE = re.compile(r'<[^>\n]{1,60}>')
_SFX_CLAUSE_RE = re.compile(
    r'(?:音效|拟音|环境音|环境声|现场声|同期声|背景音|声音设计|声效|SFX|Foley|Ambient)\s*[:：][^\n。；;]{1,80}',
    re.IGNORECASE,
)
_SOUND_NOUN_ACTION_RE = re.compile(
    r'(?:打斗声|搏斗声|格斗声|追逐声|枪声|炮声|爆炸声|撞击声|刀剑声|剑鸣声|劈砍声|厮杀声|喊杀声|脚步声|奔跑声|急刹声|拳脚声|'
    r'sound\s+of\s+(?:fighting|gunshots?|explosions?|running|chase))',
    re.IGNORECASE,
)
_TEMPLATE_VAR_RE = re.compile(r'\{\{[^{}\n]{1,60}\}\}')
_QUOTED_DIALOGUE_RE = re.compile(
    r'(?:「([^」\n]{3,120})」|“([^”\n]{4,120})”|『([^』\n]{3,120})』|(?<!\{)\{([^{}\n]{3,100})\}(?!\})|"([^"\n]{6,120})")'
)
_SPEECH_CONTEXT_RE = re.compile(
    r'(?:台词|对白|独白|旁白|对话|说道|说|问|答|喊|低声|轻声|怒吼|开口|念白|口型|嘴型|唇形|spoken|dialogue|says?|asks?|whispers?|shouts?)',
    re.IGNORECASE,
)
_EXPLICIT_DIALOGUE_LINE_RE = re.compile(
    r'(?:台词|对白|独白|旁白|说道|开口说|低声说|问道|回答|喊道|对话)\s*[:：]\s*([^\n。；;]{2,100})',
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Topic, intent, medium, ref role & craft extractors
# ---------------------------------------------------------------------------
PRIMARY_DOMAIN_TOPICS = frozenset({
    'action_kinetics',
    'wuxia_martial',
    'mixed_media_interaction',
    'suspense_thriller',
    'romance_emotion',
    'comedy_timing',
    'horror_supernatural',
    'crime_procedural',
    'scifi_fantasy',
    'tabletop_beauty_food',
    'automotive_motion',
    'product_hardware_3c',
    'fashion_luxury_texture',
    'corporate_brand',
    'commercial_showcase',
    'documentary_interview',
    'explainer_knowledge',
    'music_video_trailer',
    'vlog_travel',
    'dialogue_performance',
    'theatrical_anime_craft',
})
AUXILIARY_CRAFT_TOPICS = frozenset({
    'camera_blocking_oner',
    'lighting_atmosphere',
    'audio_sound_rhythm',
    'captions_motion_gfx',
})

# Soft related-domain clusters (only give partial affinity when exact topic isn't hit)
_RELATED_TOPIC_CLUSTERS: tuple[frozenset[str], ...] = (
    frozenset({'product_hardware_3c', 'tabletop_beauty_food', 'fashion_luxury_texture', 'automotive_motion', 'corporate_brand', 'commercial_showcase'}),
    frozenset({'action_kinetics', 'wuxia_martial'}),
    frozenset({'suspense_thriller', 'crime_procedural', 'horror_supernatural'}),
    frozenset({'dialogue_performance', 'romance_emotion', 'comedy_timing'}),
)

_COMMERCIAL_SHOWCASE_RE = re.compile(
    r'(商业广告|产品广告|品牌广告|产品展示|产品特写|瓶身|包装盒|商品|电商主图|广告片|宣传片|卖点|货架|展示台|质感特写|'
    r'commercial\s+ad|product\s+shot|packshot|brand\s+film|hero\s+product|bottle|packaging|skincare|cosmetic|perfume)',
    re.IGNORECASE,
)
_EXTRA_DIALOGUE_CUE_RE = re.compile(
    r'(文戏|对手戏|对白戏|双人对话|两人对坐|交谈|倾诉|吵架|争吵|审问|告白|独白|口型同步|嘴型|唇形|念白|对视说话|轻声说|低声问|'
    r'two[\s-]?shot\s+dialogue|talking\s+head|lip[\s-]?sync|conversation|monologue|arguing)',
    re.IGNORECASE,
)
_EXTRA_ACTION_CUE_RE = re.compile(
    r'(挥刷|格开|甩开|跃过|翻墙|急停|滑步|侧翻|后空翻|飞踢|拔刀|出剑|挥剑|劈下|迎击|突刺|闪身|俯冲|逃跑|紧追|拦截|格斗|肉搏|'
    r'parkour|sprint|dodge|parry|slash|kick|punch|tackle|vault|combat)',
    re.IGNORECASE,
)

_MEDIUM_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ('2d_anime', re.compile(r'(2d|二维|日漫|国漫|手绘|赛璐璐|番剧|剧场版动画|漫画风|水墨动画|板绘|anime|cel[- ]?shad|2d\s+animation)', re.IGNORECASE)),
    ('3d_animation', re.compile(r'(3d动画|三维动画|cg动画|皮克斯|迪士尼|虚幻引擎|盲盒|黏土|定格动画|3d\s+render|pixar|unreal\s+engine|claymation|stop[- ]?motion|cgi\s+character)', re.IGNORECASE)),
    ('mixed_media', re.compile(r'(混合媒介|虚实互动|拼贴|破框|实拍与动画|真人与漫画|mixed[\s-]?media|collage|live[- ]?action\s*\+\s*2d)', re.IGNORECASE)),
    ('live_action', re.compile(r'(实拍|真人|纪录片|胶片摄影|电影实拍|摄影机实拍|live[\s-]?action|photorealistic|real\s+footage|cinematography|35mm\s+film)', re.IGNORECASE)),
)

_GENRE_TO_TOPICS: dict[str, tuple[str, ...]] = {
    'action': ('action_kinetics',),
    'chase': ('action_kinetics',),
    'wuxia': ('wuxia_martial', 'action_kinetics'),
    'wuxia_martial': ('wuxia_martial', 'action_kinetics'),
    'beauty_cosmetics': ('tabletop_beauty_food', 'commercial_showcase'),
    'food_beverage': ('tabletop_beauty_food', 'commercial_showcase'),
    'hardware_3c': ('product_hardware_3c', 'commercial_showcase'),
    'product_promo': ('commercial_showcase', 'product_hardware_3c'),
    'commercial': ('commercial_showcase',),
    'automotive_brand': ('automotive_motion', 'commercial_showcase'),
    'fashion_luxury': ('fashion_luxury_texture', 'commercial_showcase'),
    'corporate_promo': ('corporate_brand', 'commercial_showcase'),
    'short_drama': ('dialogue_performance',),
    'drama': ('dialogue_performance',),
    'dialogue': ('dialogue_performance',),
    'ai_comic_drama': ('theatrical_anime_craft',),
    'anime': ('theatrical_anime_craft',),
    'mixed_media': ('mixed_media_interaction',),
    'mixed-media': ('mixed_media_interaction',),
    'documentary': ('documentary_interview',),
    'explainer': ('explainer_knowledge',),
    'ecommerce_ugc': ('commercial_showcase', 'explainer_knowledge'),
    'explainer_mv_trailer': ('music_video_trailer', 'explainer_knowledge'),
    'music_video': ('music_video_trailer',),
    'scifi': ('scifi_fantasy',),
    'sci_fi_fantasy': ('scifi_fantasy',),
    'horror': ('horror_supernatural',),
    'suspense': ('suspense_thriller',),
    'romance': ('romance_emotion', 'dialogue_performance'),
    'comedy': ('comedy_timing',),
    'crime': ('crime_procedural',),
    'vlog': ('vlog_travel',),
}

_INTENT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ('chase_parkour', re.compile(r'(追逐|逃亡|跑酷|狂奔|冲刺|起跑|急刹|翻越|钻过|追击|紧追|parkour|chase|sprint)', re.IGNORECASE)),
    ('combat_parry', re.compile(r'(打斗|对打|搏杀|格斗|格开|格挡|截击|反击|迎击|挥砍|劈砍|拔刀|出剑|过招|parry|combat|fight|duel)', re.IGNORECASE)),
    ('stomp_launch', re.compile(r'(蹬地|狠蹬|踩踏|腾跃|飞跃|跃起|起跳|纵身|弹跃|leap|stomp|vault)', re.IGNORECASE)),
    ('product_showcase', re.compile(r'(产品|瓶身|包装|卖点|开箱|演示|展示台|微距质感|品牌|商标|logo|packshot|product\s+demo|commercial)', re.IGNORECASE)),
    ('sensory_macro', re.compile(r'(微距|拉丝|水滴|水雾|蒸汽|倾倒|飞溅|高光|金属反光|质感|泡沫|升格|macro|probe\s+lens|slow[\s-]?motion\s+splash)', re.IGNORECASE)),
    ('dialogue_acting', re.compile(r'(对白|台词|说话|开口|对话|质问|争执|谈判|倾诉|文戏|正反打|口型|dialogue|conversation|speaking)', re.IGNORECASE)),
    ('emotional_closeup', re.compile(r'(微表情|眼神|泪光|眼眶|沉默|停顿|呼吸起伏|克制|心动|对视|subtle\s+expression|gaze|tears|close[- ]?up\s+emotion)', re.IGNORECASE)),
    ('world_establishing', re.compile(r'(大远景|全景建立|空镜|航拍|世界观|城市俯瞰|巨构|建立空间|establishing\s+shot|aerial|wide\s+landscape)', re.IGNORECASE)),
    ('vfx_transformation', re.compile(r'(变身|变形|粒子|能量爆发|法术|特效|碎裂|时空|破框|魔法|transformation|particles|vfx|shatter)', re.IGNORECASE)),
    ('mv_rhythm', re.compile(r'(卡点|鼓点|节拍|跳舞|舞蹈|演奏|唱歌|乐句|mv|beat[\s-]?sync|dance|music\s+video)', re.IGNORECASE)),
    ('tail_continuity', re.compile(r'(尾帧|接上一|承接上|无缝衔接|延续上一镜|continue\s+from|last\s+frame)', re.IGNORECASE)),
)

_CRAFT_PATTERNS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ('anticipation_support', '蓄力预压与支点', re.compile(
        r'(屈膝|沉髋|压低重心|重心下沉|蓄力|回拉|沉肩|转胯|拧腰|蹬地|全脚掌|前脚掌|支撑腿|蹲姿|前倾|anticipation|crouch|weight\s+shift|coil|brace)',
        re.IGNORECASE,
    )),
    ('impact_deformation', '受力形变与反作用', re.compile(
        r'(凹陷|下陷|回弹|形变|压弯|反震|震麻|震开|撕裂|碎裂|轰碎|飞散|水花|飞溅|溅起|碎屑|后坐|recoil|dent|rebound|deform|shatter|splash)',
        re.IGNORECASE,
    )),
    ('inertia_follow_through', '惯性随动滞后', re.compile(
        r'(惯性|滞后|超调|甩动|甩开|衣摆|发丝|披风|飘动|飘落|余韵|随风|褶皱|follow[- ]?through|inertia|trailing|momentum)',
        re.IGNORECASE,
    )),
    ('recovery_cost', '落地缓冲与代价', re.compile(
        r'(缓冲|滑退|打滑|踉跄|撑墙|喘息|急促呼吸|汗珠|失衡|稳住重心|stagger|skid|panting|recover|balance)',
        re.IGNORECASE,
    )),
    ('spatial_displacement', '空间路径与位移', re.compile(
        r'(从左向右|从右向左|纵深|窄巷|障碍|前景|中景|远景|越过|穿过|逼近|退远|轴线|视点|foreground|depth|trajectory|axis)',
        re.IGNORECASE,
    )),
    ('camera_tracking', '动态运镜与机位节奏', re.compile(
        r'(跟拍|倒退跟拍|贴地跟拍|推镜|拉镜|摇镜|环绕|甩摇|手持|呼吸感|滞后追赶|震镜|过冲|dolly|pan|tilt|orbit|tracking|handheld|whip\s+pan)',
        re.IGNORECASE,
    )),
    ('shot_size_lens', '景别与焦段控制', re.compile(
        r'(\d{2,3}\s*mm|特写|近景|中景|全景|远景|大特写|过肩|俯拍|仰拍|浅景深|广角|长焦|微距|close[- ]?up|wide\s+shot|medium\s+shot|macro|OTS)',
        re.IGNORECASE,
    )),
    ('single_take_continuity', '单镜连续调度', re.compile(
        r'(一镜到底|单镜到底|单镜连续|全程无硬切|无硬切|连续运镜|长镜头|one[- ]?take|single\s+continuous\s+shot|no\s+cuts)',
        re.IGNORECASE,
    )),
    ('timestamp_multishot', '时间轴分拍结构', re.compile(
        r'(\[?\d{1,2}(?:\.\d+)?\s*[-–~至到]\s*\d{1,2}(?:\.\d+)?\s*[sS秒]\]?|\d{1,2}[:：]\d{2}\s*[-–~至到]\s*\d{1,2}[:：]\d{2}|镜\s*\d+|镜头\s*\d+|Shot\s*\d+)',
        re.IGNORECASE,
    )),
    ('lighting_color', '光影方向与色温层次', re.compile(
        r'(逆光|侧光|轮廓光|顶光|伦勃朗|冷暖|色温|暖橙|冷青|钠灯|霓虹|高光|暗部|反差|丁达尔|柔光|硬光|backlight|rim\s+light|key\s+light|color\s+grade)',
        re.IGNORECASE,
    )),
    ('anti_ai_gloss', '去油腻与材质实感', re.compile(
        r'(纪实|实拍质感|胶片颗粒|自然肤质|毛孔|粗糙|哑光|磨砂|湿润反光|纸感|不糊黑|不磨皮|film\s+grain|natural\s+skin|matte|specular|raw\s+texture)',
        re.IGNORECASE,
    )),
    ('dialogue_reaction', '表演微反应与口型控制', re.compile(
        r'(微表情|眼神变化|停顿|沉默|点头|摇头|闭口|口型|视线转移|抬头|低头|深吸一口气|pause|gaze|reaction|lip[\s-]?sync|micro[- ]?expression)',
        re.IGNORECASE,
    )),
    ('explicit_ref_roles', '显式参考图职责分工', re.compile(
        r'(@(?:Image|图|图片|Video|Audio|Element)\s*\d+|\{\{\s*(?:Mixed|Image|Node)\s*\d+\s*\}\}|(?:图片|参考图)\s*\d+\s*(?:为|作为|锁定|参考|提供|保持))',
        re.IGNORECASE,
    )),
    ('strict_ref_lock', '外观与资产一致性锁', re.compile(
        r'(严格保持|唯一锁定|外观锁定|完全一致|不要改变|保持一致|五官一致|服装一致|不换手|不镜像|strictly\s+keep|maintain\s+exact|consistent\s+with)',
        re.IGNORECASE,
    )),
    ('tail_continuity', '前镜尾帧衔接', re.compile(
        r'(接上一|承接|尾帧|无缝衔接|延续上|上一镜|continuing\s+from|match\s+previous)',
        re.IGNORECASE,
    )),
)
_CRAFT_LABEL_MAP = {k: label for k, label, _ in _CRAFT_PATTERNS}

_NO_BGM_RE = re.compile(r'(无背景音乐|不要背景音乐|禁.*背景音乐|无BGM|禁.*BGM|无配乐|纯环境音|纯现场.*音|no\s+bgm|no\s+background\s+music|no\s+music)', re.IGNORECASE)
_NO_SUBTITLE_RE = re.compile(r'(无字幕|不要字幕|禁.*字幕|无任何字幕|无文字|无水印|洁净无字|画面干净|no\s+subtitles?|no\s+text|no\s+caption|textless)', re.IGNORECASE)
_NO_DIALOGUE_RE = re.compile(r'(无对白|无台词|无旁白|不要对白|不要台词|no\s+dialogue|no\s+speech|no\s+voiceover)', re.IGNORECASE)
_HAS_SFX_RE = re.compile(r'(<[^>\n]{2,60}>|音效\s*[:：]|拟音|环境音|环境声|现场声|同期声|SFX\s*[:：]|Foley|Ambient)', re.IGNORECASE)

_REF_ROLE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ('角色造型', re.compile(r'(角色|人物|主角|配角|定妆|人设|脸|服装|造型|三视图|立绘|肖像|人物图|模特|character|cast|portrait|outfit|turnaround)', re.IGNORECASE)),
    ('动作姿势', re.compile(r'(动作|姿势|姿态|起跑|打斗|格斗|舞姿|手势|pose|action|motion\s+ref)', re.IGNORECASE)),
    ('环境场景', re.compile(r'(场景|环境|背景|空景|街道|雨巷|室内|室外|房间|地点|空间|scene|env|background|location|interior|exterior)', re.IGNORECASE)),
    ('道具产品', re.compile(r'(道具|产品|包装|瓶身|武器|手机|汽车|手表|耳机|物件|商品|logo|prop|product|weapon|bottle|packaging|object)', re.IGNORECASE)),
    ('尾帧衔接', re.compile(r'(尾帧|末帧|首帧|首尾|衔接|续接|抽帧|截帧|last\s*frame|end\s*frame|start\s*frame|tail)', re.IGNORECASE)),
    ('分镜构图', re.compile(r'(分镜|宫格|故事板|草图|构图|线稿|视角|storyboard|grid|layout|sketch)', re.IGNORECASE)),
    ('风格光影', re.compile(r'(风格|画风|色调|光影|氛围|滤镜|质感参考|style|lighting|mood|color\s+ref)', re.IGNORECASE)),
)

_TIME_BEAT_RE = re.compile(
    r'(?:\[?(?:00:)?\d{1,2}(?:\.\d+)?\s*[-–~至到]\s*(?:00:)?\d{1,2}(?:\.\d+)?\s*[sS秒]?\]?'
    r'|(?:^|[\n。；;\s])(?:镜|镜头|分镜|场景|Shot|Scene)\s*\d+\s*[:：]?)',
    re.IGNORECASE,
)
_HARD_CUT_RE = re.compile(r'(?<!无)(?<!不)(?<!禁)(?<!非)(?:硬切|切至|切到|切换镜头|跳切|转场至|镜头切换|hard\s+cut|cut\s+to)', re.IGNORECASE)
_SINGLE_SHOT_RE = re.compile(r'(一镜到底|单镜到底|全程无硬切|无硬切|单镜连续|one[- ]?take|single\s+continuous\s+shot|no\s+cuts)', re.IGNORECASE)


# ---------------------------------------------------------------------------
# Path & text utilities
# ---------------------------------------------------------------------------
def default_corpus_db_path(engine_dir: str | Path | None = None) -> Path:
    """Resolve `<engine_dir>/prompt_corpus.sqlite3` (independent of `prompt_cases.sqlite3`)."""
    if engine_dir is not None:
        base = Path(os.path.expandvars(str(engine_dir))).expanduser().resolve()
    else:
        env_override = os.environ.get('OPENEDIT_ENGINE_DIR', '').strip()
        if env_override:
            base = Path(os.path.expandvars(env_override)).expanduser().resolve()
        else:
            import bootstrap_tools
            base = bootstrap_tools.default_engine_dir()
    return base / 'prompt_corpus.sqlite3'


def _sanitize_text(text: str, max_len: int = 120) -> str:
    """Strip URLs, local paths, secret tokens, emails, phones, and social handles."""
    s = str(text or '').strip()
    if not s:
        return ''
    s = _URL_RE.sub('', s)
    s = _LOCAL_PATH_RE.sub('', s)
    s = _SECRET_RE.sub('', s)
    s = _EMAIL_RE.sub('', s)
    s = _PHONE_RE.sub('', s)
    s = _SOCIAL_HANDLE_RE.sub('', s)
    s = re.sub(r'[\r\n\t]+', ' ', s)
    s = re.sub(r'\s+', ' ', s).strip(' -_|·,，。:：')
    return s[:max_len]


def _hash_author(raw_author: str) -> str:
    cleaned = str(raw_author or '').strip() or 'anonymous'
    return hashlib.sha256((_AUTHOR_HASH_SALT + cleaned).encode('utf-8')).hexdigest()[:16]


def _hash_prompt(prompt: str) -> str:
    norm = re.sub(r'\s+', ' ', str(prompt or '').strip().lower())
    return hashlib.sha256(norm.encode('utf-8')).hexdigest()[:24]


def _parse_positive_float(val: Any, *, max_val: float = 180.0) -> float | None:
    if val is None or val == '' or isinstance(val, bool):
        return None
    try:
        s = str(val).strip().lower()
        s = re.sub(r'(?:sec|seconds|秒|s)$', '', s).strip()
        fv = float(s)
        if math.isfinite(fv) and 0.0 < fv <= max_val:
            return fv
    except (TypeError, ValueError):
        return None
    return None


def _quantile(sorted_vals: list[float], p: float) -> float | None:
    if not sorted_vals:
        return None
    n = len(sorted_vals)
    idx = (n - 1) * p
    lo = int(math.floor(idx))
    hi = min(n - 1, lo + 1)
    frac = idx - lo
    return round(sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac, 2)


def _detect_language(text: str) -> str:
    zh = len(re.findall(r'[\u4e00-\u9fff]', text))
    en = len(re.findall(r'[A-Za-z]', text))
    if zh >= 8 and en >= 20 and en > zh:
        return 'mixed'
    if zh >= 4:
        return 'zh'
    if en >= 8:
        return 'en'
    return 'zh' if zh >= en else 'en'


# ---------------------------------------------------------------------------
# Model normalization & version matching
# ---------------------------------------------------------------------------
def _parse_model_identity(model: str | None, submodel: str | None = None) -> dict[str, Any]:
    """Normalize raw model/submodel into (raw, family, version, is_draft)."""
    raw = str(model or '').strip()
    sub = str(submodel or '').strip()
    combined = f'{raw} {sub}'.strip().lower()
    low = raw.lower()
    tail = low.split('/')[-1] if '/' in low else low
    is_draft = bool(re.search(r'(?:^|[-_])(draft|flash|fast|turbo|mini|lite|preview)(?:$|[-_])', tail))

    family = 'unknown'
    version = ''

    # Seedance / LibTV star-video2* family
    if 'seedance' in combined or 'star-video' in combined:
        family = 'seedance'
        if re.search(r'2[._]?6\b', combined):
            version = '2.6'
        elif re.search(r'2[._]?5\b', combined):
            version = '2.5'
        elif re.search(r'1[._]?5\b', combined):
            version = '1.5'
        elif re.search(r'(?:star-video|seedance)[-_]?2(?:\.0)?(?=$|[-_\s])', combined):
            version = '2.0'
        elif 'pro' in combined or 'lite' in combined:
            version = '1.0'
    elif 'kling' in combined:
        family = 'kling'
        if re.search(r'(?:v?4[-._]?5|45\b)', combined):
            version = '4.5'
        elif re.search(r'(?:v?4(?:\.0)?(?=$|[-_\s])|40\b)', combined):
            version = '4.0'
        elif re.search(r'(?:o3|v3[-_]?omni)', combined):
            version = 'o3'
        elif re.search(r'v?3(?:[-_.]|$)', combined):
            version = '3.0'
        elif re.search(r'2[-._]6', combined):
            version = '2.6'
        elif re.search(r'2[-._]5', combined):
            version = '2.5'
        elif re.search(r'o1\b', combined):
            version = 'o1'
        elif 'motion' in combined:
            version = 'motion'
    elif 'happywan' in combined:
        family = 'happywan'
        version = 'prime' if 'prime' in combined else 'base'
    elif 'wanx' in combined or 'wanxiang' in combined or re.search(r'(?:^|[-_/])wan(?:$|[-_.\d])', combined):
        family = 'wan'
        m = re.search(r'(\d+\.\d+|\d+[-_]\d+)', combined)
        if m:
            version = m.group(1).replace('-', '.').replace('_', '.')
    elif 'hailuo' in combined or 'minimax' in combined:
        family = 'hailuo'
        if 'h3' in combined:
            version = 'h3'
        elif '2.3' in combined:
            version = '2.3'
        elif 'o2' in combined:
            version = 'o2'
    elif 'vidu' in combined:
        family = 'vidu'
        m = re.search(r'q(\d+)', combined)
        if m:
            version = f'q{m.group(1)}'
    elif 'pixverse' in combined:
        family = 'pixverse'
        m = re.search(r'v?(\d+(?:\.\d+)?)', combined)
        if m:
            version = m.group(1)
    elif 'veo' in combined:
        family = 'veo'
        m = re.search(r'(\d+(?:\.\d+)?)', combined)
        if m:
            version = m.group(1)
    elif 'omnihuman' in combined:
        family = 'omnihuman'
    elif 'omni' in combined:
        family = 'omni'
        m = re.search(r'(\d+(?:\.\d+)?)', combined)
        if m:
            version = m.group(1)
    elif 'sora' in combined:
        family = 'sora'
        m = re.search(r'(\d+(?:\.\d+)?)', combined)
        if m:
            version = m.group(1)
    elif 'runway' in combined:
        family = 'runway'
    elif 'luma' in combined:
        family = 'luma'
    elif 'magi' in combined:
        family = 'magi'
        m = re.search(r'(\d+(?:\.\d+)?)', combined)
        if m:
            version = m.group(1)
    elif 'happy-horse' in combined:
        family = 'happy_horse'
        m = re.search(r'(\d+(?:\.\d+)?)', combined)
        if m:
            version = m.group(1)
    elif 'motion' in combined:
        family = 'motion'
        m = re.search(r'(\d+(?:\.\d+)?)', combined)
        if m:
            version = m.group(1)
    elif tail:
        family = re.sub(r'[^a-z0-9_]+', '_', tail).strip('_')[:24] or 'unknown'

    return {
        'raw': raw or 'unknown',
        'family': family,
        'version': version,
        'is_draft': is_draft,
    }


def _classify_model_match(
    query_ident: dict[str, Any],
    entry_model: str,
    entry_family: str,
    entry_version: str,
) -> tuple[str, str]:
    """Return (model_match, cross_model_note) comparing query model against corpus entry."""
    q_fam = query_ident['family']
    q_ver = query_ident['version']
    q_raw = query_ident['raw']

    if q_fam == 'unknown':
        return 'cross_model', f'未指定目标模型，当前样例来自 {entry_model}（{entry_family}），仅借鉴导演与结构手法'

    if entry_family == q_fam:
        if q_ver and entry_version:
            if entry_version == q_ver:
                return 'exact', ''
            return (
                'cross_version',
                f'跨版本参考（{entry_version} 类比 {q_ver}），不可直接当作 {q_ver} 真值',
            )
        if not q_ver:
            if entry_model.lower() == q_raw.lower():
                return 'exact', ''
            ver_tag = entry_version or entry_model
            return (
                'cross_version',
                f'同模型族参考（查询未限定版本，样例来自 {entry_model}/{ver_tag}）',
            )
        # Query specified version, entry lacks parsed version
        return (
            'cross_version',
            f'跨版本参考（{entry_model} 类比 {q_ver}），不可直接当作 {q_ver} 真值',
        )

    return (
        'cross_model',
        f'跨模型参考（{entry_model} [{entry_family}] 类比 {q_raw}），仅借鉴导演/结构手法，模型语法与能力上限不可直接套用',
    )


# ---------------------------------------------------------------------------
# Feature extraction (with negation, SFX, and quoted-dialogue scrubbing)
# ---------------------------------------------------------------------------
def _split_and_scrub_prompt(prompt: str) -> tuple[str, str, str]:
    """Return (general_clean, action_clean, dialogue_text) with prohibitions/SFX/quotes isolated."""
    raw = str(prompt or '')
    # Strip template placeholders like {{Mixed1}} / {{Node1}} so they are never mistaken for {dialogue}
    raw_no_tpl = _TEMPLATE_VAR_RE.sub(' ', raw)

    # Extract explicit dialogue quotes & dialogue lines BEFORE scrubbing
    dlg_parts: list[str] = []
    if not _NO_DIALOGUE_RE.search(raw_no_tpl):
        has_speech_ctx = bool(_SPEECH_CONTEXT_RE.search(raw_no_tpl))
        for m in _QUOTED_DIALOGUE_RE.finditer(raw_no_tpl):
            # Single-brace {台词} or 「台词」 are strong dialogue markers; generic "..." / “...” require speech context
            is_brace_or_corner = raw_no_tpl[m.start()] in ('{', '「', '『')
            if is_brace_or_corner or has_speech_ctx:
                q = next((g for g in m.groups() if g), '').strip()
                if q:
                    dlg_parts.append(q)
        for m in _EXPLICIT_DIALOGUE_LINE_RE.finditer(raw_no_tpl):
            seg = m.group(1).strip()
            if seg:
                dlg_parts.append(seg)
    dialogue_text = '\n'.join(dlg_parts)

    # Remove URLs/paths, prohibition clauses, angle-bracket SFX, and SFX clauses
    scrubbed = _URL_RE.sub(' ', raw_no_tpl)
    scrubbed = _LOCAL_PATH_RE.sub(' ', scrubbed)
    scrubbed = _PROHIBITION_CLAUSE_RE.sub(' ', scrubbed)
    scrubbed = _ANGLE_SFX_RE.sub(' ', scrubbed)
    scrubbed = _SFX_CLAUSE_RE.sub(' ', scrubbed)
    scrubbed = knowledge_router._scrub_for_detection(scrubbed)

    # For action detection, also remove quoted dialogue text and pure sound-effect nouns
    no_quotes = _QUOTED_DIALOGUE_RE.sub(' ', scrubbed)
    general_clean = _SOUND_NOUN_ACTION_RE.sub(' ', no_quotes)
    action_text = knowledge_router._scrub_action_only(general_clean)
    return general_clean, action_text, dialogue_text


def _detect_medium(text: str, *, explicit_medium: str | None = None, cat_label: str = '') -> str:
    if explicit_medium:
        em = str(explicit_medium).strip().lower()
        if em in ('2d_anime', '3d_animation', 'live_action', 'mixed_media'):
            return em
    for medium_id, rx in _MEDIUM_PATTERNS:
        if rx.search(text):
            return medium_id
    if cat_label in ('动漫游戏', '动漫挑战赛', '短剧漫剧'):
        return '2d_anime'
    return 'unspecified'


def _extract_topics_and_intents(
    raw_text: str,
    *,
    medium: str | None = None,
    genre: str | None = None,
    explicit_topics: list[str] | None = None,
    cat_label: str = '',
    pre_scrubbed: tuple[str, str, str] | None = None,
) -> tuple[list[str], list[str], set[str], str]:
    """Extract (topics, intent_tags, negated_topics, medium_hint) safely without false positives."""
    general_clean, action_clean, dialogue_text = (
        pre_scrubbed if pre_scrubbed is not None else _split_and_scrub_prompt(raw_text)
    )
    negated = knowledge_router._detect_negations(raw_text)
    if _NO_DIALOGUE_RE.search(raw_text):
        negated.add('dialogue_performance')
    if _NO_SUBTITLE_RE.search(raw_text):
        negated.add('captions_motion_gfx')

    medium_hint = _detect_medium(general_clean, explicit_medium=medium, cat_label=cat_label)

    # Reuse knowledge_router topic detection on scrubbed non-dialogue text + extracted dialogue text
    kr_topics, _, kr_neg = knowledge_router._detect_content_topics(
        general_clean,
        dialogue_text=dialogue_text,
        medium=medium_hint if medium_hint != 'unspecified' else None,
    )
    negated.update(kr_neg)
    topics: list[str] = [t for t in kr_topics if t not in negated]

    # Extra action cue check strictly on action_clean (never on quotes/prohibitions/SFX)
    if 'action_kinetics' not in negated and 'action_kinetics' not in topics:
        if _EXTRA_ACTION_CUE_RE.search(action_clean):
            topics.append('action_kinetics')

    # Commercial showcase detector
    if _COMMERCIAL_SHOWCASE_RE.search(general_clean):
        if 'commercial_showcase' not in topics:
            topics.append('commercial_showcase')

    # Dialogue detector (respecting no-dialogue negation)
    if 'dialogue_performance' not in negated and 'dialogue_performance' not in topics:
        if dialogue_text.strip() or _EXTRA_DIALOGUE_CUE_RE.search(general_clean):
            topics.append('dialogue_performance')

    # Genre mapping
    if genre:
        g_norm = str(genre).strip().lower()
        for mapped in _GENRE_TO_TOPICS.get(g_norm, ()):
            if mapped not in negated and mapped not in topics:
                topics.append(mapped)

    # Explicit user topics
    for t in (explicit_topics or ()):
        ts = str(t or '').strip()
        if ts and ts not in negated and ts not in topics:
            topics.append(ts)

    # Intent tags (action intents scanned strictly on action_clean)
    intents: list[str] = []
    for intent_id, rx in _INTENT_PATTERNS:
        if intent_id in ('chase_parkour', 'combat_parry', 'stomp_launch'):
            if 'action_kinetics' in negated:
                continue
            if rx.search(action_clean):
                intents.append(intent_id)
        elif intent_id == 'dialogue_acting':
            if 'dialogue_performance' in negated:
                continue
            if dialogue_text.strip() or rx.search(general_clean):
                intents.append(intent_id)
        else:
            if rx.search(general_clean):
                intents.append(intent_id)

    return topics, intents, negated, medium_hint


def _extract_craft_and_audio(
    raw_prompt: str,
    *,
    pre_scrubbed: tuple[str, str, str] | None = None,
) -> tuple[list[str], list[str], int, str]:
    """Extract (craft_tags, audio_constraints, beat_count, shot_structure)."""
    general_clean, action_clean, dialogue_text = (
        pre_scrubbed if pre_scrubbed is not None else _split_and_scrub_prompt(raw_prompt)
    )
    craft_tags: list[str] = []
    for cid, _, rx in _CRAFT_PATTERNS:
        target_text = action_clean if cid in (
            'anticipation_support', 'impact_deformation', 'inertia_follow_through', 'recovery_cost'
        ) else raw_prompt
        if rx.search(target_text):
            craft_tags.append(cid)

    audio_constraints: list[str] = []
    if _NO_BGM_RE.search(raw_prompt):
        audio_constraints.append('no_bgm')
    if _NO_SUBTITLE_RE.search(raw_prompt):
        audio_constraints.append('no_subtitle')
    if _NO_DIALOGUE_RE.search(raw_prompt):
        audio_constraints.append('no_dialogue')
    elif dialogue_text.strip():
        audio_constraints.append('has_dialogue')
    if _HAS_SFX_RE.search(raw_prompt):
        audio_constraints.append('has_sfx_ambient')

    time_beats = _TIME_BEAT_RE.findall(raw_prompt)
    beat_count = max(1, min(12, len(time_beats))) if time_beats else 1

    has_single_lock = bool(_SINGLE_SHOT_RE.search(raw_prompt))
    has_hard_cut = bool(_HARD_CUT_RE.search(general_clean))
    if has_single_lock and not has_hard_cut:
        shot_structure = 'single_shot'
    elif has_hard_cut or (len(time_beats) >= 2 and not has_single_lock):
        shot_structure = 'multi_shot'
    else:
        shot_structure = 'single_shot'

    return craft_tags, audio_constraints, beat_count, shot_structure


def _normalize_generation_mode(
    mode_type_raw: str,
    *,
    img_count: int,
    vid_count: int,
    aud_count: int,
    prompt: str = '',
    node_name: str = '',
) -> str:
    mt = str(mode_type_raw or '').strip().lower()
    total_refs = img_count + vid_count + aud_count

    if mt in ('r2v', 'i2v', 't2v', 'fl2v', 'v2v', 'a2v'):
        return mt
    if 'videoedit' in mt or 'videoextend' in mt or 'motion' in mt:
        return 'v2v'
    if 'audio2video' in mt:
        return 'a2v'
    if 'frames2video' in mt or 'multiframe' in mt or 'firstlast' in mt or 'startend' in mt or '首尾' in node_name:
        return 'fl2v'
    if 'text2video' in mt:
        return 't2v' if total_refs == 0 else ('v2v' if vid_count > 0 else ('r2v' if img_count >= 2 else 'i2v'))
    if 'mixed2video' in mt:
        if total_refs == 0:
            return 't2v'
        return 'r2v'
    if 'singleimage2video' in mt or 'image2video' in mt:
        if img_count >= 2 or vid_count > 0:
            return 'r2v'
        return 'i2v'

    if vid_count > 0:
        return 'v2v'
    if img_count >= 2:
        return 'r2v'
    if img_count == 1:
        return 'i2v'
    if aud_count > 0:
        return 'a2v'
    if re.search(r'@(?:Image|图|图片)\s*2', prompt, re.IGNORECASE):
        return 'r2v'
    if re.search(r'@(?:Image|图|图片)\s*1', prompt, re.IGNORECASE):
        return 'i2v'
    return 't2v'


def _extract_ref_summary_from_node(
    node: dict[str, Any],
    node_by_id: dict[str, dict[str, Any]],
    in_edge_sources: list[str],
    prompt: str,
) -> tuple[int, int, int, list[str]]:
    """Count image/video/audio refs from edges + params lists and extract safe slot role tags."""
    data = node.get('data') or {}
    params = data.get('params') if isinstance(data.get('params'), dict) else {}

    img_ids: set[str] = set()
    vid_ids: set[str] = set()
    aud_ids: set[str] = set()
    anon_img = 0
    anon_vid = 0
    anon_aud = 0
    role_texts: list[str] = []

    # 1. Incoming DAG edges
    for sid in in_edge_sources:
        sn = node_by_id.get(sid)
        if not sn:
            continue
        stype = str(sn.get('type') or '').lower()
        sdata = sn.get('data') or {}
        sname = str(sdata.get('name') or '')
        if sname:
            role_texts.append(sname)
        if stype == 'image':
            img_ids.add(sid)
        elif stype == 'video':
            vid_ids.add(sid)
        elif stype == 'audio':
            aud_ids.add(sid)

    # 2. params.mixedList
    mixed_list = params.get('mixedList')
    if isinstance(mixed_list, list):
        for item in mixed_list:
            if not isinstance(item, dict):
                continue
            mtype = str(item.get('mediaType') or item.get('type') or '').lower()
            ref_nid = str(item.get('nodeId') or '').strip()
            lbl = str(item.get('label') or '').strip()
            if lbl:
                role_texts.append(lbl)
            if mtype == 'image' or (not mtype and ref_nid in img_ids):
                if ref_nid:
                    img_ids.add(ref_nid)
                else:
                    anon_img += 1
            elif mtype == 'video' or (not mtype and ref_nid in vid_ids):
                if ref_nid:
                    vid_ids.add(ref_nid)
                else:
                    anon_vid += 1
            elif mtype == 'audio' or (not mtype and ref_nid in aud_ids):
                if ref_nid:
                    aud_ids.add(ref_nid)
                else:
                    anon_aud += 1

    # 3. Legacy params.imageList / videoList / audioList
    img_list = params.get('imageList') if isinstance(params.get('imageList'), list) else []
    vid_list = params.get('videoList') if isinstance(params.get('videoList'), list) else []
    aud_list = params.get('audioList') if isinstance(params.get('audioList'), list) else []

    img_count = max(len(img_ids) + anon_img, len(img_list))
    vid_count = max(len(vid_ids) + anon_vid, len(vid_list))
    aud_count = max(len(aud_ids) + anon_aud, len(aud_list))

    # 4. Extract prompt slot-assignment snippets (only around @ImageN / 图片N / 参考图N)
    for m in re.finditer(
        r'(?:@(?:Image|图|图片|Video|Audio|Element)\s*\d+|\{\{\s*(?:Mixed|Image)\s*\d+\s*\}\}|参考图\s*\d+|图片\s*\d+)[^\n。；;]{0,40}',
        prompt,
        re.IGNORECASE,
    ):
        role_texts.append(m.group(0))

    combined_roles = ' '.join(role_texts)
    roles: list[str] = []
    for role_label, rx in _REF_ROLE_PATTERNS:
        if rx.search(combined_roles):
            roles.append(role_label)
    if vid_count > 0 and '动态视频参考' not in roles:
        roles.append('动态视频参考')
    if aud_count > 0 and '音色音频参考' not in roles:
        roles.append('音色音频参考')
    if not roles and (img_count > 0):
        roles.append('通用画面参考')

    return img_count, vid_count, aud_count, roles[:5]


def _extract_duration_and_output(node: dict[str, Any]) -> dict[str, Any]:
    """Extract duration with strict priority: resourceMeta.items -> settings.duration -> legacy params.duration."""
    data = node.get('data') or {}
    params = data.get('params') if isinstance(data.get('params'), dict) else {}
    settings = params.get('settings') if isinstance(params.get('settings'), dict) else {}

    rm = node.get('resourceMeta') if isinstance(node.get('resourceMeta'), dict) else (
        data.get('resourceMeta') if isinstance(data.get('resourceMeta'), dict) else {}
    )
    items_raw = rm.get('items')
    rm_items: list[dict[str, Any]] = []
    if isinstance(items_raw, list):
        rm_items = [it for it in items_raw if isinstance(it, dict)]
    elif isinstance(items_raw, dict):
        rm_items = [it for it in items_raw.values() if isinstance(it, dict)]

    rm_durs: list[float] = []
    has_valid_rm = False
    for it in rm_items:
        dsec = _parse_positive_float(it.get('durationSec'))
        if dsec is not None:
            rm_durs.append(dsec)
            has_valid_rm = True
        elif any(
            it.get(k) not in (None, '', 0, False)
            for k in ('byteSize', 'sourceUrl', 'url', 'width', 'height', 'mimeType')
        ):
            has_valid_rm = True

    has_url_output = False
    for k in ('url', 'videoUrl', 'resultUrl', 'mediaUrl'):
        val = data.get(k)
        if isinstance(val, str) and val.strip():
            has_url_output = True
            break
        if isinstance(val, list) and any(isinstance(x, str) and x.strip() for x in val):
            has_url_output = True
            break

    has_valid_output = has_valid_rm or has_url_output

    requested_dur = _parse_positive_float(settings.get('duration'))
    legacy_dur = _parse_positive_float(params.get('duration'))

    duration_sec: float | None = None
    duration_source = 'unknown'
    duration_confidence = 'low'
    duration_ambiguous = False
    conflict_legacy = False
    conflict_settings = False

    if rm_durs:
        spread = max(rm_durs) - min(rm_durs)
        med_dur = round(float(statistics.median(rm_durs)), 2)
        if len(rm_durs) > 1 and spread > 0.6:
            duration_sec = med_dur
            duration_source = 'ambiguous'
            duration_confidence = 'low'
            duration_ambiguous = True
        else:
            duration_sec = med_dur
            duration_source = 'resource_meta'
            duration_confidence = 'high'
            if legacy_dur is not None and abs(legacy_dur - med_dur) > 0.8:
                conflict_legacy = True
            if requested_dur is not None and abs(requested_dur - med_dur) > 0.8:
                conflict_settings = True
    elif requested_dur is not None:
        duration_sec = round(requested_dur, 2)
        duration_source = 'settings'
        duration_confidence = 'medium'
    elif legacy_dur is not None:
        duration_sec = round(legacy_dur, 2)
        duration_source = 'legacy_default'
        duration_confidence = 'low'

    return {
        'has_valid_output': has_valid_output,
        'duration_sec': duration_sec,
        'duration_source': duration_source,
        'duration_confidence': duration_confidence,
        'duration_ambiguous': duration_ambiguous,
        'requested_duration': round(requested_dur, 2) if requested_dur is not None else None,
        'legacy_default_duration': round(legacy_dur, 2) if legacy_dur is not None else None,
        'conflict_legacy': conflict_legacy,
        'conflict_settings': conflict_settings,
    }


def _build_transferable_takeaways(
    *,
    generation_mode: str,
    duration_sec: float | None,
    duration_source: str,
    char_count: int,
    beat_count: int,
    shot_structure: str,
    ref_img_count: int,
    ref_vid_count: int,
    ref_aud_count: int,
    ref_roles: list[str],
    craft_tags: list[str],
    audio_constraints: list[str],
    topics: list[str],
) -> tuple[list[str], str]:
    """Synthesize 1-3 privacy-safe Chinese director takeaways and applicability boundary."""
    tips: list[str] = []

    # 1. Pacing / reference-slot structure takeaway
    dur_str = (
        f'约{duration_sec:g}s（资源元数据实测）' if (duration_sec and duration_source == 'resource_meta')
        else (f'约{duration_sec:g}s（配置时长）' if (duration_sec and duration_source == 'settings')
              else '未确认真实时长')
    )
    struct_zh = '单镜连续调度' if shot_structure == 'single_shot' else f'{beat_count}段分拍/切镜结构'
    mode_zh = generation_mode.upper()
    if ref_img_count + ref_vid_count + ref_aud_count > 0:
        role_str = '、'.join(ref_roles[:3]) if ref_roles else '主体参考'
        ref_parts = []
        if ref_img_count:
            ref_parts.append(f'{ref_img_count}图')
        if ref_vid_count:
            ref_parts.append(f'{ref_vid_count}视频')
        if ref_aud_count:
            ref_parts.append(f'{ref_aud_count}音频')
        ref_desc = '+'.join(ref_parts)
        if 'explicit_ref_roles' in craft_tags:
            tips.append(
                f'{mode_zh}（{ref_desc}）{dur_str}采用{struct_zh}（正文约{char_count}字），通过显式参考槽位将「{role_str}」分工给素材，正文聚焦动态变化。'
            )
        else:
            tips.append(
                f'{mode_zh}（{ref_desc}，{role_str}）{dur_str}采用{struct_zh}（正文约{char_count}字），建议在文本中显式写明各参考素材分工以免串图。'
            )
    else:
        tips.append(
            f'纯文本 {mode_zh} {dur_str}采用{struct_zh}（正文约{char_count}字），无外部参考依赖，重点靠画面构图与动态动词驱动。'
        )

    # 2. Craft / kinetic / visual discipline takeaway
    pure_kinetic_hits = [
        _CRAFT_LABEL_MAP[c] for c in (
            'anticipation_support', 'impact_deformation', 'inertia_follow_through', 'recovery_cost'
        ) if c in craft_tags
    ]
    cam_light_hits = [
        _CRAFT_LABEL_MAP[c] for c in (
            'camera_tracking', 'shot_size_lens', 'lighting_color', 'anti_ai_gloss', 'dialogue_reaction', 'spatial_displacement'
        ) if c in craft_tags
    ]
    is_action_domain = bool({'action_kinetics', 'wuxia_martial'}.intersection(topics))
    is_commercial_domain = bool(
        {'commercial_showcase', 'product_hardware_3c', 'tabletop_beauty_food', 'fashion_luxury_texture', 'automotive_motion'}.intersection(topics)
    )
    if is_action_domain and len(pure_kinetic_hits) >= 2:
        extra = f'，并配合「{"/".join(cam_light_hits[:2])}」' if cam_light_hits else ''
        tips.append(f'动作物理层落实了「{" + ".join(pure_kinetic_hits[:3])}」{extra}，有助于避免角色匀速漂移或隔空挥舞。')
    elif cam_light_hits:
        tips.append(f'导演控制层明确了「{" + ".join(cam_light_hits[:3])}」，可迁移其机位、景别与光影/表演组织方式。')
    elif 'strict_ref_lock' in craft_tags or 'tail_continuity' in craft_tags:
        lock_labels = [_CRAFT_LABEL_MAP[c] for c in ('strict_ref_lock', 'tail_continuity') if c in craft_tags]
        tips.append(f'连续性控制采用了「{" + ".join(lock_labels)}」，适合同场连续镜头保外观与光色统一。')

    # 3. Audio / negative discipline takeaway
    audio_notes: list[str] = []
    if 'no_bgm' in audio_constraints:
        audio_notes.append('显式关闭背景音乐')
    if 'no_subtitle' in audio_constraints:
        audio_notes.append('声明洁净无字幕')
    if 'has_sfx_ambient' in audio_constraints:
        audio_notes.append('补充现场拟音/环境声')
    if 'has_dialogue' in audio_constraints:
        audio_notes.append('内嵌对白线索')
    if audio_notes:
        tips.append(f'声画约束层采用「{"、".join(audio_notes[:3])}」，降低自动叠字或乱配乐对后期剪辑的干扰。')

    # Applicability boundary
    boundaries: list[str] = []
    if duration_source != 'resource_meta':
        boundaries.append('该节点缺少高置信资源实测时长，不可将其字数密度当作硬基准')
    if generation_mode == 'r2v' and ref_img_count >= 2:
        boundaries.append('不适用于零参考纯 T2V（未提供多参考资产时需补齐主体与场景视觉锚点）')
    elif generation_mode == 't2v':
        boundaries.append('不适用于强外观锁定的多图 R2V 续接镜（需改写为参考槽位分工）')
    elif generation_mode == 'fl2v':
        boundaries.append('仅适用于有明确首尾帧图的过渡镜，不适用于纯开放动作生成')
    if is_commercial_domain:
        boundaries.append('不适用于多角色连续剧情对白，且密字包装定版仍需 2K 母版或后期回贴核验')
    elif is_action_domain:
        boundaries.append('不适用于静态文戏或低速产品定版镜')
    elif 'dialogue_performance' in topics:
        boundaries.append('不适用于高强度打斗追逐或纯流体感官空镜')
    if not boundaries:
        boundaries.append('跨题材或大幅改换时长/参考数量时不可直接套用字数与分拍节奏')

    return tips[:3], '；'.join(boundaries[:2]) + '。'


# ---------------------------------------------------------------------------
# Canvas directory loading & indexing
# ---------------------------------------------------------------------------
def _locate_source_files(source: str | Path) -> tuple[list[Path], dict[str, dict[str, Any]]]:
    """Resolve canvas JSON files and optional catalog_all.json from a study root or canvas directory."""
    raw_str = str(source or '').strip()
    if not raw_str:
        raise ValueError('source path cannot be empty')
    if raw_str.lower().startswith(('http://', 'https://', 'ftp://')):
        raise ValueError('source must be a local directory, not a remote URL')

    root = Path(os.path.expandvars(raw_str)).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise ValueError(f'source directory does not exist: {root}')

    canvases_dir = root / 'canvases'
    if canvases_dir.is_dir():
        json_files = sorted(p for p in canvases_dir.glob('*.json') if p.is_file())
        catalog_candidates = [root / 'catalog_all.json', canvases_dir / 'catalog_all.json']
    else:
        json_files = sorted(
            p for p in root.glob('*.json')
            if p.is_file() and p.name.lower() not in ('catalog_all.json', 'harvest_queue.json', 'analysis_summary.json')
        )
        catalog_candidates = [root / 'catalog_all.json', root.parent / 'catalog_all.json']

    if not json_files:
        raise ValueError(f'no canvas JSON files found in source directory: {root}')

    cat_map: dict[str, dict[str, Any]] = {}
    for cpath in catalog_candidates:
        if cpath.is_file():
            try:
                cdata = json.loads(cpath.read_text(encoding='utf-8'))
                if isinstance(cdata, list):
                    for item in cdata:
                        if isinstance(item, dict) and item.get('templateUuid'):
                            cat_map[str(item['templateUuid'])] = item
            except Exception:
                pass
            break

    return json_files, cat_map


def _resolve_primary_cat_label(tag_ids: list[Any] | None) -> str:
    tag_set = set()
    for t in (tag_ids or ()):
        try:
            tag_set.add(int(t))
        except (TypeError, ValueError):
            pass
    for tid in _PRIMARY_CAT_ORDER:
        if tid in tag_set and tid != 1000:
            return _CAT_LABELS.get(tid, '精选画布')
    if 1000 in tag_set:
        return _CAT_LABELS[1000]
    return '公开画布'


def _parse_canvas_file(
    fp: Path,
    cat_map: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Parse one canvas JSON file into sanitized candidate video_generate entries + counters."""
    stats = {
        'skipped_no_prompt': 0,
        'skipped_no_output': 0,
        'skipped_upscaler': 0,
        'deduped_removed': 0,
        'conflict_legacy': 0,
        'conflict_settings': 0,
        'conflict_ambiguous': 0,
    }
    try:
        raw = json.loads(fp.read_text(encoding='utf-8'))
    except Exception:
        return [], stats
    if not isinstance(raw, dict):
        return [], stats

    detail = ((raw.get('data') or {}).get('detail') if isinstance(raw.get('data'), dict) else None)
    if not isinstance(detail, dict):
        detail = raw.get('detail') if isinstance(raw.get('detail'), dict) else raw

    sd = detail.get('snapshotData')
    if isinstance(sd, str):
        try:
            snap = json.loads(sd)
        except Exception:
            return [], stats
    elif isinstance(sd, dict):
        snap = sd
    elif isinstance(raw.get('nodes'), list):
        snap = raw
    else:
        return [], stats

    nodes = snap.get('nodes') or []
    edges = snap.get('edges') or []
    if not isinstance(nodes, list) or not nodes:
        return [], stats

    work_id_raw = str(detail.get('templateUuid') or detail.get('uuid') or fp.stem).strip()
    work_id = re.sub(r'[^A-Za-z0-9_-]+', '', work_id_raw)[:40] or hashlib.sha256(fp.stem.encode('utf-8')).hexdigest()[:16]
    cmeta = cat_map.get(work_id_raw) or cat_map.get(fp.stem) or {}

    raw_author = str(
        detail.get('ownerUuid')
        or detail.get('ownerId')
        or cmeta.get('ownerUuid')
        or cmeta.get('ownerId')
        or detail.get('nickname')
        or cmeta.get('nickname')
        or work_id
    )
    author_hash = _hash_author(raw_author)

    tag_ids = cmeta.get('sourceTagIds') or detail.get('sourceTagIds') or []
    cat_label = _resolve_primary_cat_label(tag_ids if isinstance(tag_ids, list) else [])
    raw_title = str(detail.get('name') or cmeta.get('name') or '').strip()
    safe_title = _sanitize_text(raw_title, max_len=32)
    work_label = f'[{cat_label}] {safe_title}' if safe_title else f'[{cat_label}] 样本#{work_id[:8]}'

    node_by_id = {str(n.get('id')): n for n in nodes if isinstance(n, dict) and n.get('id')}
    in_edges: dict[str, list[str]] = defaultdict(list)
    if isinstance(edges, list):
        for e in edges:
            if not isinstance(e, dict):
                continue
            src = str(e.get('source') or '')
            tgt = str(e.get('target') or '')
            if src in node_by_id and tgt in node_by_id:
                in_edges[tgt].append(src)

    # Collect per-work candidates and deduplicate identical normalized prompts within the same work
    best_by_prompt_hash: dict[str, tuple[tuple[int, int, int, str], dict[str, Any]]] = {}

    for n in nodes:
        if not isinstance(n, dict):
            continue
        if str(n.get('type') or '').strip().lower() != 'video':
            continue
        data = n.get('data') if isinstance(n.get('data'), dict) else {}
        if str(data.get('action') or '').strip().lower() != 'video_generate':
            continue
        params = data.get('params') if isinstance(data.get('params'), dict) else {}
        model_raw = str(params.get('model') or '').strip()
        if _UPSCALER_MODEL_RE.search(model_raw):
            stats['skipped_upscaler'] += 1
            continue

        prompt = str(params.get('prompt') or '').strip()
        if not prompt:
            stats['skipped_no_prompt'] += 1
            continue

        dur_info = _extract_duration_and_output(n)
        if not dur_info['has_valid_output']:
            stats['skipped_no_output'] += 1
            continue

        nid = str(n.get('id') or '').strip()
        nid_safe = re.sub(r'[^A-Za-z0-9_-]+', '', nid)[:48] or hashlib.sha256(prompt.encode('utf-8')).hexdigest()[:12]
        node_name = str(data.get('name') or '')
        settings = params.get('settings') if isinstance(params.get('settings'), dict) else {}
        mode_type_raw = str(params.get('modeType') or settings.get('modeType') or '').strip()

        ident = _parse_model_identity(model_raw)
        img_cnt, vid_cnt, aud_cnt, ref_roles = _extract_ref_summary_from_node(
            n, node_by_id, in_edges.get(nid, []), prompt,
        )
        gen_mode = _normalize_generation_mode(
            mode_type_raw,
            img_count=img_cnt,
            vid_count=vid_cnt,
            aud_count=aud_cnt,
            prompt=prompt,
            node_name=node_name,
        )

        pre_scrubbed = _split_and_scrub_prompt(prompt)
        topics, intents, _, medium_hint = _extract_topics_and_intents(
            prompt, cat_label=cat_label, pre_scrubbed=pre_scrubbed,
        )
        craft_tags, audio_constraints, beat_count, shot_structure = _extract_craft_and_audio(
            prompt, pre_scrubbed=pre_scrubbed,
        )
        if aud_cnt > 0 and 'voice_ref' not in audio_constraints:
            audio_constraints.append('voice_ref')

        char_count = len(prompt)
        dur_sec = dur_info['duration_sec']
        chars_per_sec = round(char_count / dur_sec, 2) if (dur_sec and dur_sec > 0) else None
        language = _detect_language(prompt)

        transferable, not_applicable_when = _build_transferable_takeaways(
            generation_mode=gen_mode,
            duration_sec=dur_sec,
            duration_source=dur_info['duration_source'],
            char_count=char_count,
            beat_count=beat_count,
            shot_structure=shot_structure,
            ref_img_count=img_cnt,
            ref_vid_count=vid_cnt,
            ref_aud_count=aud_cnt,
            ref_roles=ref_roles,
            craft_tags=craft_tags,
            audio_constraints=audio_constraints,
            topics=topics,
        )

        craft_score = round(
            len(craft_tags) * 1.2
            + (1.5 if dur_info['duration_confidence'] == 'high' else (0.5 if dur_info['duration_confidence'] == 'medium' else 0.0))
            + (0.8 if 'explicit_ref_roles' in craft_tags else 0.0)
            + (0.5 if not ident['is_draft'] else 0.0),
            2,
        )

        phash = _hash_prompt(prompt)
        conf_rank = {'high': 3, 'medium': 2, 'low': 1}[dur_info['duration_confidence']]
        rep_key = (conf_rank, 0 if ident['is_draft'] else 1, img_cnt + vid_cnt + aud_cnt, nid_safe)

        entry = {
            'work_id': work_id,
            'node_id': nid_safe,
            'author_hash': author_hash,
            'work_label': work_label,
            'work_category': cat_label,
            'prompt_hash': phash,
            'model': ident['raw'],
            'model_family': ident['family'],
            'model_version': ident['version'],
            'is_draft_variant': 1 if ident['is_draft'] else 0,
            'mode_type_raw': mode_type_raw[:40],
            'generation_mode': gen_mode,
            'duration_sec': dur_sec,
            'duration_source': dur_info['duration_source'],
            'duration_confidence': dur_info['duration_confidence'],
            'duration_ambiguous': 1 if dur_info['duration_ambiguous'] else 0,
            'requested_duration': dur_info['requested_duration'],
            'legacy_default_duration': dur_info['legacy_default_duration'],
            'language': language,
            'char_count': char_count,
            'chars_per_sec': chars_per_sec,
            'beat_count': beat_count,
            'shot_structure': shot_structure,
            'ref_img_count': img_cnt,
            'ref_vid_count': vid_cnt,
            'ref_aud_count': aud_cnt,
            'ref_roles_json': json.dumps(ref_roles, ensure_ascii=False),
            'medium_hint': medium_hint,
            'topics_json': json.dumps(topics, ensure_ascii=False),
            'intent_tags_json': json.dumps(intents, ensure_ascii=False),
            'craft_tags_json': json.dumps(craft_tags, ensure_ascii=False),
            'audio_constraints_json': json.dumps(audio_constraints, ensure_ascii=False),
            'transferable_json': json.dumps(transferable, ensure_ascii=False),
            'not_applicable_when': not_applicable_when,
            'craft_score': craft_score,
            '_conflict_legacy': dur_info['conflict_legacy'],
            '_conflict_settings': dur_info['conflict_settings'],
            '_conflict_ambiguous': dur_info['duration_ambiguous'],
        }

        if phash in best_by_prompt_hash:
            stats['deduped_removed'] += 1
            prev_key, _ = best_by_prompt_hash[phash]
            if rep_key > prev_key:
                best_by_prompt_hash[phash] = (rep_key, entry)
        else:
            best_by_prompt_hash[phash] = (rep_key, entry)

    entries: list[dict[str, Any]] = []
    for _, entry in best_by_prompt_hash.values():
        if entry.pop('_conflict_legacy', False):
            stats['conflict_legacy'] += 1
        if entry.pop('_conflict_settings', False):
            stats['conflict_settings'] += 1
        if entry.pop('_conflict_ambiguous', False):
            stats['conflict_ambiguous'] += 1
        entries.append(entry)

    return entries, stats


def _create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        '''
        CREATE TABLE corpus_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE corpus_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            work_id TEXT NOT NULL,
            node_id TEXT NOT NULL,
            author_hash TEXT NOT NULL,
            work_label TEXT NOT NULL,
            work_category TEXT NOT NULL,
            prompt_hash TEXT NOT NULL,
            model TEXT NOT NULL,
            model_family TEXT NOT NULL,
            model_version TEXT NOT NULL,
            is_draft_variant INTEGER NOT NULL DEFAULT 0,
            mode_type_raw TEXT NOT NULL,
            generation_mode TEXT NOT NULL,
            duration_sec REAL,
            duration_source TEXT NOT NULL,
            duration_confidence TEXT NOT NULL,
            duration_ambiguous INTEGER NOT NULL DEFAULT 0,
            requested_duration REAL,
            legacy_default_duration REAL,
            language TEXT NOT NULL,
            char_count INTEGER NOT NULL,
            chars_per_sec REAL,
            beat_count INTEGER NOT NULL,
            shot_structure TEXT NOT NULL,
            ref_img_count INTEGER NOT NULL,
            ref_vid_count INTEGER NOT NULL,
            ref_aud_count INTEGER NOT NULL,
            ref_roles_json TEXT NOT NULL,
            medium_hint TEXT NOT NULL,
            topics_json TEXT NOT NULL,
            intent_tags_json TEXT NOT NULL,
            craft_tags_json TEXT NOT NULL,
            audio_constraints_json TEXT NOT NULL,
            transferable_json TEXT NOT NULL,
            not_applicable_when TEXT NOT NULL,
            craft_score REAL NOT NULL,
            UNIQUE(work_id, prompt_hash)
        );

        CREATE INDEX idx_corpus_family_mode ON corpus_entries(model_family, generation_mode);
        CREATE INDEX idx_corpus_dur_src ON corpus_entries(duration_source, duration_sec);
        CREATE INDEX idx_corpus_work_author ON corpus_entries(work_id, author_hash);
        '''
    )


def _open_readonly(db_path: Path) -> sqlite3.Connection:
    uri = db_path.resolve().as_uri() + '?mode=ro'
    return sqlite3.connect(uri, uri=True)


def build_index(source: str | Path, *, engine_dir: str | Path | None = None) -> dict[str, Any]:
    """Build or atomically replace the offline prompt corpus SQLite index from local canvas JSONs."""
    json_files, cat_map = _locate_source_files(source)

    all_entries: list[dict[str, Any]] = []
    agg = Counter()
    for fp in json_files:
        entries, st = _parse_canvas_file(fp, cat_map)
        all_entries.extend(entries)
        for k, v in st.items():
            agg[k] += v

    if not all_entries:
        raise ValueError(
            f'No valid video_generate nodes with non-empty prompt and output resource found across {len(json_files)} JSON files.'
        )

    db_path = default_corpus_db_path(engine_dir)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = db_path.with_name(f'.{db_path.name}.{os.getpid()}.{uuid4().hex[:8]}.tmp')
    built_at = datetime.now(timezone.utc).isoformat()

    try:
        conn = sqlite3.connect(str(tmp_path))
        try:
            conn.execute('PRAGMA journal_mode=OFF')
            conn.execute('PRAGMA synchronous=OFF')
            _create_schema(conn)

            insert_sql = '''
                INSERT INTO corpus_entries (
                    work_id, node_id, author_hash, work_label, work_category, prompt_hash,
                    model, model_family, model_version, is_draft_variant, mode_type_raw,
                    generation_mode, duration_sec, duration_source, duration_confidence,
                    duration_ambiguous, requested_duration, legacy_default_duration,
                    language, char_count, chars_per_sec, beat_count, shot_structure,
                    ref_img_count, ref_vid_count, ref_aud_count, ref_roles_json,
                    medium_hint, topics_json, intent_tags_json, craft_tags_json,
                    audio_constraints_json, transferable_json, not_applicable_when, craft_score
                ) VALUES (
                    :work_id, :node_id, :author_hash, :work_label, :work_category, :prompt_hash,
                    :model, :model_family, :model_version, :is_draft_variant, :mode_type_raw,
                    :generation_mode, :duration_sec, :duration_source, :duration_confidence,
                    :duration_ambiguous, :requested_duration, :legacy_default_duration,
                    :language, :char_count, :chars_per_sec, :beat_count, :shot_structure,
                    :ref_img_count, :ref_vid_count, :ref_aud_count, :ref_roles_json,
                    :medium_hint, :topics_json, :intent_tags_json, :craft_tags_json,
                    :audio_constraints_json, :transferable_json, :not_applicable_when, :craft_score
                )
            '''
            conn.executemany(insert_sql, all_entries)

            meta_rows = [
                ('schema_version', SCHEMA_VERSION),
                ('built_at', built_at),
                ('source_files_scanned', str(len(json_files))),
                ('deduped_removed', str(agg['deduped_removed'])),
                ('skipped_no_prompt', str(agg['skipped_no_prompt'])),
                ('skipped_no_output', str(agg['skipped_no_output'])),
                ('skipped_upscaler', str(agg['skipped_upscaler'])),
                ('conflicts_legacy_vs_rm', str(agg['conflict_legacy'])),
                ('conflicts_settings_vs_rm', str(agg['conflict_settings'])),
                ('conflicts_multi_rm_ambiguous', str(agg['conflict_ambiguous'])),
                ('evidence_disclaimer', EVIDENCE_DISCLAIMER),
            ]
            conn.executemany('INSERT INTO corpus_meta (key, value) VALUES (?, ?)', meta_rows)
            conn.commit()

            # Verify integrity & non-empty count before replacing target
            chk = conn.execute('PRAGMA integrity_check').fetchone()
            if not chk or str(chk[0]).lower() != 'ok':
                raise RuntimeError(f'SQLite integrity_check failed: {chk}')
            cnt = conn.execute('SELECT COUNT(*) FROM corpus_entries').fetchone()[0]
            if int(cnt) <= 0:
                raise RuntimeError('Built corpus index unexpectedly empty')
        finally:
            conn.close()

        os.replace(str(tmp_path), str(db_path))
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise

    status = index_status(engine_dir=engine_dir)
    status['source_files_scanned'] = len(json_files)
    status['deduped_removed'] = int(agg['deduped_removed'])
    status['skipped_no_prompt'] = int(agg['skipped_no_prompt'])
    status['skipped_no_output'] = int(agg['skipped_no_output'])
    status['skipped_upscaler'] = int(agg['skipped_upscaler'])
    return status


# ---------------------------------------------------------------------------
# Read-only status inspection (NEVER creates DB file)
# ---------------------------------------------------------------------------
def index_status(*, engine_dir: str | Path | None = None) -> dict[str, Any]:
    """Inspect prompt corpus index read-only without creating files or directories."""
    db_path = default_corpus_db_path(engine_dir)
    if not db_path.exists():
        return {
            'status': 'missing',
            'index_db_present': False,
            'db_path': str(db_path),
            'entry_count': 0,
            'unique_works': 0,
            'unique_authors_anonymized': 0,
            'model_distribution': {},
            'model_family_distribution': {},
            'duration_source_distribution': {
                'resource_meta': 0,
                'settings': 0,
                'legacy_default': 0,
                'ambiguous': 0,
                'unknown': 0,
            },
            'duration_conflicts': {
                'legacy_vs_resource_meta': 0,
                'settings_vs_resource_meta': 0,
                'multi_resource_ambiguous': 0,
            },
            'built_at': None,
            'schema_version': None,
            'evidence_disclaimer': EVIDENCE_DISCLAIMER,
        }

    if not db_path.is_file() or db_path.stat().st_size == 0:
        return {
            'status': 'corrupt',
            'index_db_present': True,
            'db_path': str(db_path),
            'error': 'Corpus database file is empty or invalid.',
            'entry_count': 0,
            'unique_works': 0,
            'unique_authors_anonymized': 0,
            'model_distribution': {},
            'model_family_distribution': {},
            'duration_source_distribution': {},
            'duration_conflicts': {},
            'built_at': None,
            'schema_version': None,
            'evidence_disclaimer': EVIDENCE_DISCLAIMER,
        }

    conn: sqlite3.Connection | None = None
    try:
        conn = _open_readonly(db_path)
        chk = conn.execute('PRAGMA quick_check').fetchone()
        if not chk or str(chk[0]).lower() != 'ok':
            raise sqlite3.DatabaseError(f'quick_check failed: {chk}')

        tables = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if 'corpus_entries' not in tables or 'corpus_meta' not in tables:
            raise sqlite3.DatabaseError('Missing required corpus_entries/corpus_meta tables')

        meta = {str(k): str(v) for k, v in conn.execute('SELECT key, value FROM corpus_meta').fetchall()}
        entry_count, unique_works, unique_authors = conn.execute(
            'SELECT COUNT(*), COUNT(DISTINCT work_id), COUNT(DISTINCT author_hash) FROM corpus_entries'
        ).fetchone()
        entry_count = int(entry_count or 0)

        model_dist = {
            str(m): int(c)
            for m, c in conn.execute(
                'SELECT model, COUNT(*) AS cnt FROM corpus_entries GROUP BY model ORDER BY cnt DESC, model ASC'
            ).fetchall()
        }
        family_dist = {
            str(f): int(c)
            for f, c in conn.execute(
                'SELECT model_family, COUNT(*) AS cnt FROM corpus_entries GROUP BY model_family ORDER BY cnt DESC, model_family ASC'
            ).fetchall()
        }
        dur_dist = {
            'resource_meta': 0,
            'settings': 0,
            'legacy_default': 0,
            'ambiguous': 0,
            'unknown': 0,
        }
        for ds, c in conn.execute(
            'SELECT duration_source, COUNT(*) FROM corpus_entries GROUP BY duration_source'
        ).fetchall():
            dur_dist[str(ds)] = int(c)

        conflicts = {
            'legacy_vs_resource_meta': int(meta.get('conflicts_legacy_vs_rm', '0') or 0),
            'settings_vs_resource_meta': int(meta.get('conflicts_settings_vs_rm', '0') or 0),
            'multi_resource_ambiguous': int(meta.get('conflicts_multi_rm_ambiguous', '0') or 0),
        }

        return {
            'status': 'ready' if entry_count > 0 else 'empty',
            'index_db_present': True,
            'db_path': str(db_path),
            'entry_count': entry_count,
            'unique_works': int(unique_works or 0),
            'unique_authors_anonymized': int(unique_authors or 0),
            'model_distribution': model_dist,
            'model_family_distribution': family_dist,
            'duration_source_distribution': dur_dist,
            'duration_conflicts': conflicts,
            'built_at': meta.get('built_at'),
            'schema_version': meta.get('schema_version'),
            'evidence_disclaimer': meta.get('evidence_disclaimer') or EVIDENCE_DISCLAIMER,
        }
    except Exception as exc:
        return {
            'status': 'corrupt',
            'index_db_present': True,
            'db_path': str(db_path),
            'error': _sanitize_text(str(exc), max_len=160),
            'entry_count': 0,
            'unique_works': 0,
            'unique_authors_anonymized': 0,
            'model_distribution': {},
            'model_family_distribution': {},
            'duration_source_distribution': {},
            'duration_conflicts': {},
            'built_at': None,
            'schema_version': None,
            'evidence_disclaimer': EVIDENCE_DISCLAIMER,
        }
    finally:
        if conn is not None:
            conn.close()


# ---------------------------------------------------------------------------
# Retrieval & comparable statistics
# ---------------------------------------------------------------------------
def _parse_query_refs(refs: list[Any] | None, text: str) -> tuple[int, int, int, list[str]]:
    img_cnt = vid_cnt = aud_cnt = 0
    role_texts: list[str] = []
    img_exts = ('.png', '.jpg', '.jpeg', '.webp', '.bmp')
    vid_exts = ('.mp4', '.mov', '.mkv', '.webm', '.avi')
    aud_exts = ('.mp3', '.wav', '.m4a', '.flac', '.ogg', '.aac')

    for item in (refs or ()):
        if isinstance(item, dict):
            mtype = str(item.get('mediaType') or item.get('type') or item.get('kind') or '').lower()
            for k in ('role', 'label', 'name', 'desc', 'description'):
                if item.get(k):
                    role_texts.append(str(item[k]))
            if 'video' in mtype:
                vid_cnt += 1
            elif 'audio' in mtype:
                aud_cnt += 1
            else:
                img_cnt += 1
        elif isinstance(item, str) and item.strip():
            low = item.strip().lower()
            if low.endswith(vid_exts):
                vid_cnt += 1
            elif low.endswith(aud_exts):
                aud_cnt += 1
            elif low.endswith(img_exts) or '@' in low:
                img_cnt += 1
            else:
                img_cnt += 1
            role_texts.append(Path(item.strip()).stem)

    if img_cnt == 0 and vid_cnt == 0 and aud_cnt == 0 and text:
        img_tags = set(re.findall(r'@(?:Image|图|图片)\s*(\d+)', text, re.IGNORECASE))
        vid_tags = set(re.findall(r'@(?:Video|视频)\s*(\d+)', text, re.IGNORECASE))
        aud_tags = set(re.findall(r'@(?:Audio|音频)\s*(\d+)', text, re.IGNORECASE))
        img_cnt = len(img_tags)
        vid_cnt = len(vid_tags)
        aud_cnt = len(aud_tags)

    for m in re.finditer(r'(?:@(?:Image|图|图片)\s*\d+|参考图\s*\d+)[^\n。；;]{0,36}', text or '', re.IGNORECASE):
        role_texts.append(m.group(0))

    combined = ' '.join(role_texts)
    roles = [lbl for lbl, rx in _REF_ROLE_PATTERNS if rx.search(combined)]
    if vid_cnt > 0 and '动态视频参考' not in roles:
        roles.append('动态视频参考')
    if aud_cnt > 0 and '音色音频参考' not in roles:
        roles.append('音色音频参考')
    return img_cnt, vid_cnt, aud_cnt, roles[:5]


def _topics_in_same_cluster(t1: set[str], t2: set[str]) -> bool:
    for cl in _RELATED_TOPIC_CLUSTERS:
        if t1.intersection(cl) and t2.intersection(cl):
            return True
    return False


def _compute_comparable_stats(
    rows: list[sqlite3.Row],
    *,
    query_ident: dict[str, Any],
    query_mode: str | None,
    query_duration: float | None,
) -> dict[str, Any]:
    """Compute char_count / chars_per_sec / beat_count stats strictly from high-confidence resource_meta rows."""
    q_fam = query_ident['family']
    q_ver = query_ident['version']

    # Strictly high-confidence resource_meta (NEVER legacy_default or ambiguous!)
    high_rows = [
        r for r in rows
        if r['duration_source'] == 'resource_meta'
        and r['duration_confidence'] == 'high'
        and not int(r['duration_ambiguous'] or 0)
        and r['duration_sec'] is not None
        and float(r['duration_sec']) > 0
    ]

    basis_parts = ['resource_meta_only(排除legacy_default与ambiguous)']
    pool = high_rows

    # 1. Model family filter
    fam_matched = False
    if q_fam != 'unknown':
        fam_pool = [r for r in pool if r['model_family'] == q_fam]
        if fam_pool:
            pool = fam_pool
            fam_matched = True
            basis_parts.append(f'family={q_fam}')
        else:
            basis_parts.append(f'family={q_fam}(库内无同族样本,暂不混用他族)')
            pool = []

    # 2. Generation mode filter
    if pool and query_mode:
        mode_pool = [r for r in pool if r['generation_mode'] == query_mode]
        if mode_pool:
            pool = mode_pool
            basis_parts.append(f'mode={query_mode}')
        else:
            basis_parts.append(f'mode={query_mode}(无同模式高置信样本)')
            pool = []

    # 3. Duration proximity band
    dur_lo = dur_hi = None
    if pool and query_duration is not None and query_duration > 0:
        tol = max(2.0, round(query_duration * 0.35, 2))
        dur_lo = round(max(0.5, query_duration - tol), 2)
        dur_hi = round(query_duration + tol, 2)
        dur_pool = [r for r in pool if dur_lo <= float(r['duration_sec']) <= dur_hi]
        pool = dur_pool
        basis_parts.append(f'duration={dur_lo:g}-{dur_hi:g}s')

    if not pool:
        return {
            'comparable_count': 0,
            'char_count_median': None,
            'char_count_p25': None,
            'char_count_p75': None,
            'chars_per_sec_median': None,
            'chars_per_sec_p25': None,
            'chars_per_sec_p75': None,
            'beat_count_median': None,
            'duration_basis': ' | '.join(basis_parts),
            'limitation_note': (
                '当前筛选条件下暂无满足「高置信 resource_meta 时长 + 同模型族/同模式/相近时长」的可比样本；'
                '已严格拒绝混入 legacy_default(默认5秒) 与多资源冲突节点。'
            ),
        }

    chars = sorted(float(r['char_count']) for r in pool)
    cps = sorted(float(r['chars_per_sec']) for r in pool if r['chars_per_sec'] is not None)
    beats = sorted(float(r['beat_count']) for r in pool)

    # Check if stats come from cross-version samples (e.g. star-video2.5* for seedance-2.6)
    versions_in_pool = sorted({str(r['model_version'] or r['model']) for r in pool})
    ver_note = ''
    if fam_matched and q_ver and q_ver not in versions_in_pool:
        ver_note = (
            f'统计样本来自同族跨版本（{", ".join(versions_in_pool[:3])} 类比 {q_ver}），不可直接当作 {q_ver} 真值；'
        )

    return {
        'comparable_count': len(pool),
        'char_count_median': _quantile(chars, 0.5),
        'char_count_p25': _quantile(chars, 0.25),
        'char_count_p75': _quantile(chars, 0.75),
        'chars_per_sec_median': _quantile(cps, 0.5),
        'chars_per_sec_p25': _quantile(cps, 0.25),
        'chars_per_sec_p75': _quantile(cps, 0.75),
        'beat_count_median': _quantile(beats, 0.5),
        'duration_basis': ' | '.join(basis_parts),
        'limitation_note': (
            f'{ver_note}基于 {len(pool)} 条公开画布高置信 resource_meta 节点统计（{EVIDENCE_STATUS}），'
            '仅作篇幅与拍数参考，不代表平台硬上限或正片验证结论。'
        ),
    }


def search_examples(
    text: str,
    *,
    model: str | None = None,
    submodel: str | None = None,
    medium: str | None = None,
    genre: str | None = None,
    duration: float | None = None,
    refs: list[Any] | None = None,
    is_video: bool | None = None,
    topics: list[str] | None = None,
    generation_mode: str | None = None,
    engine_dir: str | Path | None = None,
    limit: int = 3,
) -> dict[str, Any]:
    """Search offline public-canvas prompt examples with strict relevance gate and diversity capping."""
    db_path = default_corpus_db_path(engine_dir)
    max_results = max(1, min(10, int(limit or 3)))

    if not db_path.exists():
        return {
            'status': 'missing',
            'matches': [],
            'stats': {},
            'limitation_note': '离线公开画布案例库尚未建立（prompt_corpus.sqlite3 不存在）；只读降级，不自动建库。',
            'index_db_present': False,
        }

    if is_video is False:
        return {
            'status': 'ready',
            'matches': [],
            'stats': {},
            'limitation_note': '当前离线作品案例库仅索引视频生成节点（video_generate），不适用于纯图片生成任务。',
            'index_db_present': True,
        }

    conn: sqlite3.Connection | None = None
    try:
        conn = _open_readonly(db_path)
        conn.row_factory = sqlite3.Row
        chk = conn.execute('PRAGMA quick_check').fetchone()
        if not chk or str(chk[0]).lower() != 'ok':
            raise sqlite3.DatabaseError(f'quick_check failed: {chk}')
        rows = conn.execute('SELECT * FROM corpus_entries').fetchall()
    except Exception:
        return {
            'status': 'corrupt',
            'matches': [],
            'stats': {},
            'limitation_note': '离线公开画布案例库文件损坏或不可读，已安全只读降级，请重新执行 build_index 重建。',
            'index_db_present': True,
        }
    finally:
        if conn is not None:
            conn.close()

    if not rows:
        return {
            'status': 'empty',
            'matches': [],
            'stats': {},
            'limitation_note': '离线公开画布案例库为空（0 条记录），请导入本地画布目录后重建索引。',
            'index_db_present': True,
        }

    # Analyze query
    q_text = str(text or '').strip()
    q_ident = _parse_model_identity(model, submodel)
    q_dur = _parse_positive_float(duration)
    q_img_cnt, q_vid_cnt, q_aud_cnt, q_ref_roles = _parse_query_refs(refs, q_text)
    q_ref_role_set = set(q_ref_roles)

    if generation_mode:
        q_mode: str | None = _normalize_generation_mode(
            generation_mode,
            img_count=q_img_cnt,
            vid_count=q_vid_cnt,
            aud_count=q_aud_cnt,
            prompt=q_text,
        )
    elif q_img_cnt + q_vid_cnt + q_aud_cnt > 0:
        q_mode = _normalize_generation_mode(
            '',
            img_count=q_img_cnt,
            vid_count=q_vid_cnt,
            aud_count=q_aud_cnt,
            prompt=q_text,
        )
    else:
        q_mode = None

    q_pre_scrubbed = _split_and_scrub_prompt(q_text)
    q_topics, q_intents, q_negated, q_medium = _extract_topics_and_intents(
        q_text,
        medium=medium,
        genre=genre,
        explicit_topics=topics,
        pre_scrubbed=q_pre_scrubbed,
    )
    q_craft, _, _, _ = _extract_craft_and_audio(q_text, pre_scrubbed=q_pre_scrubbed)
    q_topic_set = set(q_topics)
    q_primary_topics = q_topic_set.intersection(PRIMARY_DOMAIN_TOPICS)
    q_aux_topics = q_topic_set.intersection(AUXILIARY_CRAFT_TOPICS)
    q_intent_set = set(q_intents)
    q_craft_set = set(q_craft)

    comparable_stats = _compute_comparable_stats(
        rows,
        query_ident=q_ident,
        query_mode=q_mode,
        query_duration=q_dur,
    )

    # Score candidates with STRICT semantic topic/intent relevance gate
    scored: list[tuple[float, sqlite3.Row, dict[str, Any]]] = []
    for r in rows:
        e_topics = set(json.loads(r['topics_json'] or '[]'))
        e_intents = set(json.loads(r['intent_tags_json'] or '[]'))
        e_craft = set(json.loads(r['craft_tags_json'] or '[]'))
        e_ref_roles = set(json.loads(r['ref_roles_json'] or '[]'))

        e_primary = e_topics.intersection(PRIMARY_DOMAIN_TOPICS)
        e_aux = e_topics.intersection(AUXILIARY_CRAFT_TOPICS)

        # Reject candidates dominated by explicitly negated topics (e.g. query says "无打斗", candidate is pure action)
        if q_negated and e_primary and e_primary.issubset(q_negated):
            continue

        direct_primary_overlap = q_primary_topics.intersection(e_primary)
        direct_intent_overlap = q_intent_set.intersection(e_intents)
        cluster_affinity = (
            not direct_primary_overlap
            and bool(q_primary_topics)
            and bool(e_primary)
            and _topics_in_same_cluster(q_primary_topics, e_primary)
        )

        # STRICT RELEVANCE GATE: unrelated domain/intent candidates NEVER recalled just for matching model/mode
        if q_primary_topics or q_intent_set:
            if not direct_primary_overlap and not direct_intent_overlap and not cluster_affinity:
                continue
            # If query has specific primary topics (like action_kinetics or commercial_showcase) and ONLY
            # a generic intent matched without domain compatibility, check domain conflict
            if q_primary_topics and not direct_primary_overlap and not cluster_affinity:
                # Only allow intent-only pass if candidate does not belong to an unrelated primary domain
                if e_primary and not e_primary.issubset({'theatrical_anime_craft'}):
                    continue
        else:
            # Query has no primary domain topic/intent: require auxiliary topic, craft, or medium overlap
            if not (q_aux_topics.intersection(e_aux) or q_craft_set.intersection(e_craft) or (q_medium != 'unspecified' and r['medium_hint'] == q_medium)):
                continue

        # 1. Relevance score
        rel_score = (
            len(direct_primary_overlap) * 32.0
            + len(direct_intent_overlap) * 18.0
            + (12.0 if cluster_affinity else 0.0)
            + len(q_aux_topics.intersection(e_aux)) * 4.0
            + min(3, len(q_craft_set.intersection(e_craft))) * 2.5
        )
        if q_medium != 'unspecified' and r['medium_hint'] == q_medium:
            rel_score += 8.0
        elif q_medium != 'unspecified' and r['medium_hint'] != 'unspecified' and r['medium_hint'] != q_medium:
            rel_score -= 3.0

        # 2. Model match score
        model_match, cross_note = _classify_model_match(
            q_ident, r['model'], r['model_family'], r['model_version'],
        )
        if model_match == 'exact':
            model_score = 22.0
        elif model_match == 'cross_version':
            model_score = 13.0
        else:
            model_score = 2.0
        if int(r['is_draft_variant'] or 0):
            model_score -= 2.5

        # 3. Generation mode score
        mode_score = 0.0
        if q_mode:
            if r['generation_mode'] == q_mode:
                mode_score = 12.0
            elif {r['generation_mode'], q_mode} <= {'r2v', 'i2v'}:
                mode_score = 4.0
            else:
                mode_score = -4.0

        # 4. Duration confidence & proximity score
        dur_conf = str(r['duration_confidence'] or 'low')
        dur_src = str(r['duration_source'] or 'unknown')
        e_dur = float(r['duration_sec']) if r['duration_sec'] is not None else None
        if dur_conf == 'high' and dur_src == 'resource_meta':
            dur_score = 10.0
        elif dur_conf == 'medium':
            dur_score = 3.0
        else:
            dur_score = -6.0  # Strongly demote legacy_default / ambiguous

        if q_dur is not None and e_dur is not None and dur_src == 'resource_meta':
            diff = abs(e_dur - q_dur)
            ratio = max(e_dur, q_dur) / max(0.5, min(e_dur, q_dur))
            if diff <= 1.5:
                dur_score += 18.0
            elif diff <= 3.0:
                dur_score += 11.0
            elif diff <= 5.5:
                dur_score += 3.0
            elif ratio >= 2.5:
                dur_score -= min(22.0, 8.0 + diff * 0.7)
            else:
                dur_score -= min(12.0, diff * 0.6)

        # 5. Reference profile similarity
        ref_score = 0.0
        if q_img_cnt + q_vid_cnt + q_aud_cnt > 0:
            diff_i = abs(int(r['ref_img_count']) - q_img_cnt)
            diff_v = abs(int(r['ref_vid_count']) - q_vid_cnt)
            diff_a = abs(int(r['ref_aud_count']) - q_aud_cnt)
            ref_score += max(0.0, 6.0 - (diff_i * 1.5 + diff_v * 2.5 + diff_a * 2.0))
            ref_score += min(3, len(q_ref_role_set.intersection(e_ref_roles))) * 2.0

        # 6. Structural craft quality tie-breaker
        quality_score = min(8.0, float(r['craft_score'] or 0.0) * 0.7)

        total_score = rel_score + model_score + mode_score + dur_score + ref_score + quality_score

        reasons: list[str] = []
        if direct_primary_overlap:
            reasons.append(f'题材命中:{",".join(sorted(direct_primary_overlap)[:2])}')
        elif cluster_affinity:
            reasons.append(f'相近题材:{",".join(sorted(e_primary)[:2])}')
        if direct_intent_overlap:
            reasons.append(f'意图命中:{",".join(sorted(direct_intent_overlap)[:2])}')
        reasons.append(f'模型:{model_match}({r["model"]})')
        if q_mode and r['generation_mode'] == q_mode:
            reasons.append(f'同模式:{q_mode}')
        if e_dur is not None and dur_src == 'resource_meta':
            reasons.append(f'实测时长:{e_dur:g}s')
        if q_medium != 'unspecified' and r['medium_hint'] == q_medium:
            reasons.append(f'同媒介:{q_medium}')

        scored.append((
            total_score,
            r,
            {
                'model_match': model_match,
                'cross_model_note': cross_note,
                'match_reason': '；'.join(reasons),
            },
        ))

    # Deterministic descending sort
    scored.sort(key=lambda item: (-item[0], str(item[1]['work_id']), str(item[1]['node_id'])))

    # Diversity capping: max 1 match per work_id AND max 1 match per anonymized author_hash
    matches: list[dict[str, Any]] = []
    seen_works: set[str] = set()
    seen_authors: set[str] = set()
    for _, r, meta in scored:
        wid = str(r['work_id'])
        ahash = str(r['author_hash'])
        if wid in seen_works or ahash in seen_authors:
            continue
        seen_works.add(wid)
        seen_authors.add(ahash)

        ref_roles = json.loads(r['ref_roles_json'] or '[]')
        img_c = int(r['ref_img_count'])
        vid_c = int(r['ref_vid_count'])
        aud_c = int(r['ref_aud_count'])
        ref_parts = []
        if img_c:
            ref_parts.append(f'{img_c}图')
        if vid_c:
            ref_parts.append(f'{vid_c}视频')
        if aud_c:
            ref_parts.append(f'{aud_c}音频')
        ref_summary_zh = (
            f'{"+".join(ref_parts)}（{"、".join(ref_roles[:3])}）'
            if ref_parts else '无外部参考（纯文本）'
        )
        craft_raw = json.loads(r['craft_tags_json'] or '[]')
        craft_readable = [_CRAFT_LABEL_MAP.get(c, c) for c in craft_raw]

        matches.append({
            'work_id': wid,
            'node_id': str(r['node_id']),
            'work_label': str(r['work_label']),
            'model': str(r['model']),
            'model_family': str(r['model_family']),
            'model_match': meta['model_match'],
            'cross_model_note': meta['cross_model_note'],
            'generation_mode': str(r['generation_mode']),
            'duration_sec': float(r['duration_sec']) if r['duration_sec'] is not None else None,
            'duration_source': str(r['duration_source']),
            'duration_confidence': str(r['duration_confidence']),
            'ref_summary': {
                'image_count': img_c,
                'video_count': vid_c,
                'audio_count': aud_c,
                'total_refs': img_c + vid_c + aud_c,
                'role_tags': ref_roles,
                'summary_zh': ref_summary_zh,
            },
            'topics': json.loads(r['topics_json'] or '[]'),
            'intent_tags': json.loads(r['intent_tags_json'] or '[]'),
            'craft_tags': craft_readable,
            'transferable': json.loads(r['transferable_json'] or '[]'),
            'not_applicable_when': str(r['not_applicable_when']),
            'match_reason': meta['match_reason'],
            'evidence_status': EVIDENCE_STATUS,
        })
        if len(matches) >= max_results:
            break

    limitation_parts = [
        f'检索结果来自公开画布生成节点与资源元数据（{EVIDENCE_STATUS}），正片是否采用及成片效果未证实；',
        '已按同作品与匿名作者去重限流，仅返回脱敏提炼后的可迁移要点。',
    ]
    if not matches:
        limitation_parts.append('未召回满足题材/意图相关性门槛的样例（已禁止仅因模型或模式相同而强行召回不相关题材）。')
    elif any(m['model_match'] != 'exact' for m in matches):
        limitation_parts.append('部分或全部样例为跨版本/跨模型参考，请结合 cross_model_note 谨慎类比。')

    return {
        'status': 'ready',
        'matches': matches,
        'stats': comparable_stats,
        'limitation_note': ''.join(limitation_parts),
        'index_db_present': True,
    }


# ---------------------------------------------------------------------------
# Optional CLI entry
# ---------------------------------------------------------------------------
def _build_cli() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description='Offline public canvas prompt corpus indexer and retriever.')
    sub = p.add_subparsers(dest='cmd', required=True)

    pb = sub.add_parser('build', help='Build or atomically replace corpus index from a local canvas directory.')
    pb.add_argument('source', help='Local study root or canvases directory')
    pb.add_argument('--engine-dir', default=None)

    ps = sub.add_parser('status', help='Show read-only corpus index status.')
    ps.add_argument('--engine-dir', default=None)

    pq = sub.add_parser('search', help='Search offline prompt corpus examples.')
    pq.add_argument('text', help='Query text or draft prompt')
    pq.add_argument('--model', default=None)
    pq.add_argument('--submodel', default=None)
    pq.add_argument('--medium', default=None)
    pq.add_argument('--genre', default=None)
    pq.add_argument('--duration', type=float, default=None)
    pq.add_argument('--mode', dest='generation_mode', default=None)
    pq.add_argument('--limit', type=int, default=3)
    pq.add_argument('--engine-dir', default=None)
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_cli().parse_args(argv)
    if args.cmd == 'build':
        res = build_index(args.source, engine_dir=args.engine_dir)
    elif args.cmd == 'status':
        res = index_status(engine_dir=args.engine_dir)
    else:
        res = search_examples(
            args.text,
            model=args.model,
            submodel=args.submodel,
            medium=args.medium,
            genre=args.genre,
            duration=args.duration,
            generation_mode=args.generation_mode,
            engine_dir=args.engine_dir,
            limit=args.limit,
        )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
