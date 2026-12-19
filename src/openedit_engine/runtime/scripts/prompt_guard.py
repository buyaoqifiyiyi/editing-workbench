#!/usr/bin/env python3
"""Prompt-hygiene linter, cast-bible coverage check, and spatial/lighting continuity validator."""
import re

WORKFLOW_MODES = ('motion_first', 'hybrid_precision', 'continuity_first', 'performance_driven')
GENRE_TO_WORKFLOW_MODE = {
    'beauty_cosmetics': 'motion_first',
    'food_beverage': 'motion_first',
    'automotive_brand': 'motion_first',
    'hardware_3c': 'hybrid_precision',
    'fashion_luxury': 'hybrid_precision',
    'corporate_promo': 'hybrid_precision',
    'short_drama': 'continuity_first',
    'ai_comic_drama': 'continuity_first',
    'ecommerce_ugc': 'performance_driven',
    'explainer_mv_trailer': 'performance_driven',
}
_HERO_LOCK_ROLES = frozenset({'hero_packshot', 'endcard', 'text_closeup', 'transition_bridge', 'bridge'})
_SENSORY_FREE_ROLES = frozenset({'sensory_broll', 'fluid_macro', 'atmosphere', 'ambient_broll'})

CAMERA_MOVE_IDS = frozenset({
    'static_hold',
    'dolly_in',
    'dolly_out',
    'truck_left',
    'truck_right',
    'pedestal_up',
    'pedestal_down',
    'pan_left',
    'pan_right',
    'tilt_up',
    'tilt_down',
    'tracking_follow',
    'tracking_lead',
    'orbit_arc',
    'crane_up_reveal',
    'crane_down_enter',
    'handheld_intimate',
    'rack_focus',
    'dutch_push',
    'dolly_zoom',
    'whip_pan',
    'fpv_flythrough',
})

_AXIS_BRIDGE_MODES = frozenset({
    'neutral_shot',
    'continuous_move',
    'character_cross',
    're_establish',
})

_PERIOD_CONTEXT_RE = re.compile(
    r'(三国|古装|古代|古风|汉服|唐宋|明清|武侠|仙侠|战国|秦汉|民国|80年代|90年代|怀旧|'
    r'军师|将军|公主|王座|宫殿|城墙|\bancient\b|\bthree kingdoms\b|\bdynasty\b|\bhanfu\b|'
    r'\bmedieval\b|\bperiod drama\b|\b1980s\b|\b1990s\b)',
    re.IGNORECASE,
)
_CROSSOVER_EXCEPTION_RE = re.compile(r'(穿越|time\s*travel|modern\s*tourist|cosplay)', re.IGNORECASE)
_LITERAL_COPY_OUTFIT_RE = re.compile(
    r'(保留原图服装|保留参考图的[^，。,.\n]{0,12}服装|原样保留[^，。,.\n]{0,12}服装|'
    r'same\s+outfit|same\s+clothes|keep[^,.\n]{0,16}(?:vest|t-?shirt|hoodie|jeans)|modern\s+vest)',
    re.IGNORECASE,
)
_PERIOD_GARMENT_RE = re.compile(
    r'(交领|右衽|鹤氅|道袍|儒衫|宽袖|广袖|比甲|披风|铠甲|盔甲|锦袍|官服|长衫|旗袍|中山装|工装|'
    r'海魂衫|棉袄|长袍|战袍|汉服|古装|\brobe\b|\bhanfu\b|\barmor\b|\btunic\b|\bcloak\b|'
    r'\bancient\s+costume\b|\bperiod\s+costume\b|\btraditional\s+attire\b)',
    re.IGNORECASE,
)

_NONHUMAN_CREATURE_RE = re.compile(
    r'(蟹|虾|海豹|水獭|兽人|动物拟人|\bcrab\b|\bshrimp\b|\botter\b|\banthropomorphic\b)',
    re.IGNORECASE,
)
_CROWD_SOLDIER_RE = re.compile(
    r'(大军|小兵|士兵|群演|兵卒|兵马|人潮|队伍|\bcrowd\b|\bsoldiers?\b|\barmy\b|\btroops\b)',
    re.IGNORECASE,
)
_CROWD_NONHUMAN_GUARD_RE = re.compile(
    r'(绝无人类|严禁[^，。\n]{0,16}人脸|严禁出现人类|无人脸|无人类|无肉色|蟹脸|虾脸|眼柄|小蟹钳|小虾钳|'
    r'非人类[^，。\n]{0,16}(?:小兵|士兵|群演)|no\s+human\s+(?:face|faces|soldiers|crowd))',
    re.IGNORECASE,
)
_HUMAN_LIMB_VERB_RE = re.compile(
    r'(叉腰|撑腰|握拳|攥缰绳|竖大拇指|十指紧扣|双手抱胸|hand\s+on\s+hip|human\s+hand|clenched\s+fist)',
    re.IGNORECASE,
)
_STAMPEDE_RE = re.compile(
    r'(撤退|溃退|逃跑|狂奔|多米诺|挤撞|人潮|踩踏|\bstampede\b|\bfleeing\b|\bretreat\b)',
    re.IGNORECASE,
)
_SCREEN_DIRECTION_RE = re.compile(
    r'(从左向右|从左往右|从右向左|从右往左|朝画面左|朝画面右|向画面左|向画面右|朝右|朝左|同向|'
    r'\bleft\s+to\s+right\b|\bright\s+to\s+left\b|\bsame\s+screen\s+direction\b)',
    re.IGNORECASE,
)

# Pink-elephant negative bans in a single positive text channel (zacharyczy/no-pink-elephant principle)
_NEG_CLAUSE_RE = re.compile(
    r'(?:严禁|禁止|绝不|绝无|切忌|别画|勿画|不要|\bno\s+|\bavoid\s+|\bwithout\s+|\bnever\s+)',
    re.IGNORECASE,
)
_PINK_ELEPHANT_RE = re.compile(
    r'(?:严禁|禁止|绝不|绝无|别画|勿画|不要|\bno\s+|\bavoid\s+)[^，。,.\n]{0,14}'
    r'(?:人脸|人手|人类|肉色|黑夜|圆盔|铁盔|马甲|熟蟹|红壳|麻将|播放键|水印|字幕|'
    r'human|face|faces|fingers|hand|helmet|night|moon|vest|text|watermark)',
    re.IGNORECASE,
)
_INLINE_NOT_BAN_RE = re.compile(r'(?<![A-Za-z])NOT\s+[A-Za-z][A-Za-z0-9_-]*')
_NEG_BLOCK_LEAK_RE = re.compile(r'(?:^|\n)\s*NEG\s*:')
_SKILL_PLACEHOLDER_RE = re.compile(
    r'(\[\+[^\]\n]{2,80}\]|NEG\s*:\s*\[[^\]\n]{2,80}\]|\{\{(?!Node\s|Image\s)[^}\n]*[\u4e00-\u9fff][^}\n]*\}\})'
)

# Attribute-bleeding risk: >=3 distinct subject roles stuffed into one unanchored flat prompt (ml-postech/ALE)
_MULTI_SUBJECT_ROLE_RE = re.compile(
    r'(蟹将军|蟹大将军|传令兵|小蟹兵|虾兵|大军|小兵|士兵|獭叔|娜娜|皮皮虾|主角|反派|将军|军师|副将|侍卫|'
    r'\bgeneral\b|\bmessenger\b|\bsoldiers\b|\bcrowd\b|\bhero\b|\bvillain\b)',
    re.IGNORECASE,
)
_ANCHOR_RE = re.compile(
    r'(\{\{Node\s+[^}]+\}\}|\{\{Image\s+\d+\}\}|Image\s+\d+|图[一二三123]|'
    r'@(?:Image|Video|Audio|Element|图片|图|视频|音频|figure)\s*\d+|<<<(?:image|video)_\d+>>>)',
    re.IGNORECASE,
)

_PERIOD_ERA_RE = re.compile(r'(ancient|three_kingdoms|dynasty|hanfu|medieval|1980s|1990s|古风|三国|怀旧)', re.IGNORECASE)

_VAGUE_BUZZ_RE = re.compile(
    r'(电影感|高级感|大片感|震撼|氛围感|\bcinematic\b|\bepic\b|\bmasterpiece\b|\bbreathtaking\b)',
    re.IGNORECASE,
)
_PHYSICAL_ANCHOR_RE = re.compile(
    r'(\b(?:1[4-9]|[2-9]\d|1\d\d|200)mm\b|\b3200k\b|\b5600k\b|chiaroscuro|rembrandt|rim light|practical light|'
    r'vision3|cinestill|portra|dolly|truck|pedestal|pan\b|tilt\b|orbit|crane|rack focus|handheld|static|fixed|'
    r'伦勃朗|轮廓光|明暗对照|主光|逆光|侧逆光|推镜|拉镜|摇镜|移镜|跟拍|环绕|升降|拉焦|手持|定机位|固定机位|'
    r'版面平移|版面同比例|层间视差|cel阴影|色指定)',
    re.IGNORECASE,
)

_CAMERA_AXIS_PATTERNS = {
    'lateral': re.compile(
        r'((?<!whip\s)(?<!whip-)(?<!swish\s)(?<!swish-)\bpan(?:ning)?\s*(?:left|right)?\b|\btruck(?:ing)?\s*(?:left|right)?\b|(?<!甩镜)横移|横摇|左摇|右摇|左移|右移)',
        re.IGNORECASE,
    ),
    'vertical': re.compile(
        r'(\btilt(?:ing)?\s*(?:up|down)?\b|\bpedestal\s*(?:up|down)?\b|\bcrane\s*(?:up|down)?\b|仰摇|俯摇|升降|拉升|下降)',
        re.IGNORECASE,
    ),
    'depth': re.compile(
        r'(\bdolly\s*(?:in|out)\b|\bpush[\s-]*in\b|\bpull[\s-]*(?:out|back)\b|\bzoom\s*(?:in|out)\b|缓推|推近|推进|拉远|后拉|变焦)',
        re.IGNORECASE,
    ),
    'orbit': re.compile(
        r'(\borbit\b|\barc\s*shot\b|环绕|弧线绕拍)',
        re.IGNORECASE,
    ),
    'whip': re.compile(
        r'(\bwhip[- ]?pan\b|\bswish[- ]?pan\b|甩镜)',
        re.IGNORECASE,
    ),
}
_MULTI_SHOT_MARKER_RE = re.compile(
    r'(第\s*\d+\s*个?镜头|镜头\s*\d+|shot\s*\d+(?:\s*\(\s*\d+(?::\d+)?\s*[-–]\s*\d+(?::\d+)?\s*s?\s*\))?|'
    r'\[\d+(?::\d+)?\s*[-–]\s*\d+(?::\d+)?\s*(?:s|秒)?\]|\b\d+\s*[-–]\s*\d+\s*s\s*:)',
    re.IGNORECASE,
)
_HIGH_RISK_CAMERA_RE = re.compile(
    r'(镜面穿镜|穿镜变装|门框穿越|portal\s+through\s+mirror|360\s*度环绕|360-?degree\s+orbit|'
    r'dolly\s*zoom|vertigo\s+effect|希区柯克变焦|无缝甩镜转场|seamless\s+whip\s+transition)',
    re.IGNORECASE,
)
_ANY_CAMERA_ANCHOR_RE = re.compile(
    r'(\bstatic\b|\bfixed\b|\bunmoving\b|\block(?:s|ed(?:-?off)?)?\b|\bdolly\b|\btruck\b|\bpedestal\b|'
    r'\bpan\b|\btilt\b|\btracking\b|\bfollow\b|\blead\b|\borbit\b|\barc\b|\bcrane\b|\bhandheld\b|'
    r'\brack\s*focus\b|\bdutch\b|\bwhip\b|\bfpv\b|\bpush[\s-]*in\b|\bpull[\s-]*(?:out|back)\b|'
    r'cel\s+layout|cel\s+layer|layout\s+(?:pan|rise|descent|pull|scale)|background\s+(?:layout\s+)?scroll|'
    r'canted\s+diagonal|perspective\s+layout|'
    r'定机位|固定机位|机位静止|推镜|缓推|前推|推近|推轨|退镜|拉镜|后拉|拉远|拉起|降镜|横移|横摇|俯拍|仰拍|升降|左摇|右摇|仰摇|俯摇|升起|下降|拉升|下沉|'
    r'跟拍|环绕|摇臂|手持|拉焦|变焦|甩镜|穿行|版面平移|版面同比例|版面等比|版面滚动|版面自|版面垂直|版面水平|固定版面|'
    r'层间视差|多角度背板|斜角倾构图|前景线稿虚化|分层清晰度)',
    re.IGNORECASE,
)

VIDEO_MODEL_IDS = frozenset({
    'veo', 'veo-lite', 'veo3', 'veo31',
    'omni', 'omni-1.2', 'omni-1.2-flash', 'omni_1_2_flash',
    'seedance', 'seedance-2.6', 'seedance26',
    'sora',
    'kling', 'kling-o3', 'kling-v3-omni', 'kling-v4', 'kling-v4-5', 'kling-motion', 'kling-v3-motion-control',
    'wan', 'runway', 'hailuo',
    'happywan', 'happywan-prime',
    'vidu', 'luma', 'pixverse', 'omnihuman',
})
_RICH_CAMERA_RE = re.compile(
    r'(' + _ANY_CAMERA_ANCHOR_RE.pattern + r'|\b(?:1[4-9]|[2-9]\d|1\d\d|200)mm\b|'
    r'景别|机位|近景|中景|中近景|全景|大全景|特写|大特写|俯角|仰角|平视|'
    r'\bclose-?up\b|\bmedium\s+shot\b|\bwide\s+shot\b|\bmacro\b|\beye\s*level\b|\blow\s+angle\b|\bhigh\s+angle\b)',
    re.IGNORECASE,
)
_RICH_DEPTH_RE = re.compile(
    r'(前景|中景|后景|中后景|纵深|远山|天际|城墙|墙垛|层层|背景|桌前|阶下|沙场|殿柱|'
    r'\bforeground\b|\bmidground\b|\bbackground\b|\blayered\b|depth\s+of\s+field|\bbehind\b|\bhorizon\b|\bplinth\b|\bcorridor\b)',
    re.IGNORECASE,
)
_RICH_LIGHT_MAT_RE = re.compile(
    r'(\b\d{4}k\b|主光|逆光|侧光|顶光|补光|暖光|冷光|日光|天光|轮廓光|高光|哑光|漫反|反光|镜面|'
    r'绒毛|木纹|缎面|铠甲|金属|光斑|阴影|色温|材质|伦勃朗|赛璐璐|色指定|线宽|'
    r'\bchiaroscuro\b|\brembrandt\b|\bbacklight\b|\brim\s+light\b|\bpractical\s+light\b|'
    r'\bmatte\b|\bspecular\b|\bcaustics?\b|\bportra\b|\bvision3\b|\bcinestill\b|\bwarm\s+light\b|\bcool\s+light\b)',
    re.IGNORECASE,
)
_RICH_MOTION_BEAT_RE = re.compile(
    r'(\d+(?:\.\d+)?\s*(?:s|秒)|→|随后|紧接着|瞬间|渐强|缓推|拉远|扑跪|拔旗|挥扇|掀盖|翻倒|横穿|冲撞|打转|跌落|抬起|指向|急刹|'
    r'\bthen\b|\blands\b|\bripples\b|\bswells\b|\bdetaches\b|\btriggers\b|\bturns\b|\breaches\b|\bsteps\b|\bsways\b)',
    re.IGNORECASE,
)
_RICH_SUPPORT_RE = re.compile(
    r'(物理支撑|贴墙|抠住|撑地|踏地|踩|坐实|稳立|抓地|倚|抵|抱胸|托|按在|握|盘坐|单膝|接触影|重心|承重|挂在|扣实|'
    r'\bcontact\s+shadow\b|\bresting\s+on\b|\bgripping\b|\bplanted\b|\bsupported\s+by\b|\bseated\b|\bweight\b)',
    re.IGNORECASE,
)
_RICH_AUDIO_RE = re.compile(
    r'(声音|音效|台词|对白|战鼓|拟音|混响|嗡鸣|咔咔|回响|破音|气音|无背景配乐|'
    r'\bsfx:|ambient|\bdialogue:|\bspeech:|no\s+background\s+music|\broom\s+tone\b|\bfoley\b|\bn/a\b|'
    r'\{对白|[<＜]音效|纯环境|同期声|无对白|no\s+dialogue|no\s+bgm|diegetic|「[^」]{2,}」)',
    re.IGNORECASE,
)
_STRIP_NEG_SENTENCE_RE = re.compile(
    r'(?:严禁|禁止|绝不|绝无|不要|别画|勿画|绝对不要|绝不允许|无现代|无文字|无字幕|无水印|no\s+\w+|without\s+\w+)[^，。；;\n.]{0,40}',
    re.IGNORECASE,
)
_RICH_DIMENSION_LABELS = (
    ('camera_framing', '景别与机位轨迹'),
    ('depth_layers', '前中后景纵深'),
    ('lighting_material', '主光色温与材质反光'),
    ('motion_beat', '分秒动作因果'),
    ('physical_support', '肢体与物理支撑'),
    ('audio_timeline', '声音与拟音时间线'),
)

_2D_MEDIUM_HINT_RE = re.compile(
    r'(2d\s*动画|2d\s*动漫|赛璐璐|番剧|\b2d\s*anime\b|\bcel[- ]?shad)',
    re.IGNORECASE,
)
_2D_OPTICAL_LEAK_RE = re.compile(
    r'(\b(?:1[4-9]|[2-9]\d|1\d\d|200)mm\b|shallow depth of field|\bbokeh\b|film grain|\bsteadicam\b|'
    r'\bgimbal\b|\banamorphic\b|subsurface scattering|浅景深|胶片颗粒|稳定器|摇臂|轨道车|次表面散射)',
    re.IGNORECASE,
)
_3D_MEDIUM_HINT_RE = re.compile(
    r'(3d\s*动画|风格化\s*3d|\bstylized\s+3d\b|\b3d\s+animated\b)',
    re.IGNORECASE,
)
_3D_REALISM_LEAK_RE = re.compile(
    r'(\bphotorealistic\b|\bhyper-?realistic\b|\blive-?action\b|实拍质感|照片级写实)',
    re.IGNORECASE,
)

_LITERAL_METAPHOR_RE = re.compile(
    r'(像美人鱼|如美人鱼|鬼魅般|像鬼一样|像苹果一样|\blike a mermaid\b|\blike a ghost\b)',
    re.IGNORECASE,
)
_DIALOGUE_QUOTE_RE = re.compile(r'"([^"]+)"|“([^”]+)”|「([^」]+)」')
_MODEL_NEG_RE = re.compile(r'(--no\b|negative\s*prompt|\bwithout\s+\w+|严禁|不要)', re.IGNORECASE)
_HANDHELD_CLOSEUP_RE = re.compile(r'(特写|近景|close-?up|ecu|mcu)', re.IGNORECASE)
_HANDHELD_PROP_RE = re.compile(r'(手持|捧花|仙女棒|举着|holding|sparkler|bouquet)', re.IGNORECASE)
_HEADROOM_GUARD_RE = re.compile(r'(headroom|头顶留白|留白|完整头部|完整双眼|full head|both eyes)', re.IGNORECASE)
_SINGLE_TAKE_LOCK_RE = re.compile(
    r'(一镜到底|连续长镜头|不切镜|无切镜|continuous\s+(?:shot|take)|single\s+(?:continuous\s+)?(?:shot|take)|no\s+cuts)',
    re.IGNORECASE,
)


def lint_costume_period(prompt, refs):
    """Warn when i2i period prompts risk copying modern clothing from a character reference instead of translating tailoring."""
    if not refs or not prompt:
        return []
    text = str(prompt)
    if not _PERIOD_CONTEXT_RE.search(text) or _CROSSOVER_EXCEPTION_RE.search(text):
        return []
    if _LITERAL_COPY_OUTFIT_RE.search(text) or not _PERIOD_GARMENT_RE.search(text):
        return [(
            'Reference-to-period costume warning: keep immutable identity anchors (face, body, glasses, palette, motifs) '
            'but explicitly translate garment tailoring (e.g. 交领右衽/宽袖鹤氅/比甲/铠甲) to match the period setting '
            'instead of copying modern casual clothing from the reference image.'
        )]
    return []


def lint_pink_elephant(prompt):
    """Detect negative-ban tokens inside single-channel positive prompts ('pink elephant' attention activation)."""
    text = str(prompt or '').strip()
    if not text:
        return []
    concrete_bans = _PINK_ELEPHANT_RE.findall(text)
    neg_count = len(_NEG_CLAUSE_RE.findall(text))
    inline_not_count = len(_INLINE_NOT_BAN_RE.findall(text))
    has_neg_block = bool(_NEG_BLOCK_LEAK_RE.search(text))
    if concrete_bans or inline_not_count >= 2 or (neg_count + inline_not_count) >= 3 or has_neg_block:
        return [(
            'Pink-elephant prompt pollution warning: placing explicit negative bans in a single positive prompt '
            '(e.g. "严禁人脸/不要黑夜/no helmet/NOT .../NEG:") still activates those visual concepts; rewrite as affirmative visual '
            'carriers (e.g. 扁宽青灰蟹壳+双黑眼柄, 晴朗日光, 光洁无字画面) and anchor with isolated reference images.'
        )]
    return []


def lint_skill_template_residue(prompt):
    """Detect unexpanded Skill-template placeholders, pasted NEG blocks, or untranslated Chinese node tags."""
    text = str(prompt or '').strip()
    if not text:
        return []
    matches = _SKILL_PLACEHOLDER_RE.findall(text)
    has_neg_block = bool(_NEG_BLOCK_LEAK_RE.search(text))
    if matches or has_neg_block:
        return [(
            'Skill-template residue warning: expand shared micro-control blocks, strip pasted NEG: blocks and '
            'unbound template placeholders (e.g. [+...], {{中文节点}}), and verify no private Skill IP defaults leaked in.'
        )]
    return []


def lint_attribute_bleeding(prompt, refs=None):
    """Detect >=3 unanchored subject roles packed into one flat prompt without per-character reference isolation."""
    text = str(prompt or '').strip()
    if not text:
        return []
    roles = {m.lower() for m in _MULTI_SUBJECT_ROLE_RE.findall(text)}
    ref_list = list(refs or [])
    if len(roles) >= 3 and len(ref_list) < 2 and not _ANCHOR_RE.search(text):
        return [(
            'Attribute-bleeding warning: 3+ distinct character/crowd roles appear in one flat prompt without '
            'isolated reference anchors (risk of outfit/species cross-talk per ALE/Regional Prompting); bind clean '
            'single-subject ref_*.jpg images via --ref / {{Node ...}} or split multi-character beats.'
        )]
    return []


def lint_crowd_and_motion(prompt, refs=None):
    """Warn when anthropomorphic crowd or retreat prompts risk human-face reversion, human hands, or converging crowds."""
    text = str(prompt or '').strip()
    if not text:
        return []
    warnings = []
    has_creature = bool(_NONHUMAN_CREATURE_RE.search(text))
    if has_creature and _CROWD_SOLDIER_RE.search(text) and not _CROWD_NONHUMAN_GUARD_RE.search(text):
        warnings.append(
            'Non-human crowd species warning: bind a dedicated crowd reference image (e.g. ref_crab_troops.jpg) and '
            'describe positive crowd anatomy (e.g. 非人类蟹脸/眼柄/小蟹钳) instead of relying on flat army labels; '
            'verify mid/background crowd frames at 1:1 resolution.'
        )
    if has_creature and _HUMAN_LIMB_VERB_RE.search(text):
        warnings.append(
            'Non-human anatomy warning: avoid human hand/limb verbs (e.g. 叉腰/握拳/攥缰绳); '
            'specify creature limb anatomy (e.g. 举双蟹螯/双螯抱胸).'
        )
    if _STAMPEDE_RE.search(text) and not _SCREEN_DIRECTION_RE.search(text):
        warnings.append(
            'Crowd flow direction warning: lock a single explicit screen-space running direction '
            '(e.g. 全军统一从左向右同向狂奔) so the stampede brushes past the hero in passing '
            'instead of converging inward onto them.'
        )
    return warnings


def lint_vague_buzzwords(prompt):
    """Warn when abstract buzzwords appear without concrete camera, lens, or lighting anchors."""
    text = str(prompt or '').strip()
    if not text:
        return []
    if _VAGUE_BUZZ_RE.search(text) and not _PHYSICAL_ANCHOR_RE.search(text):
        return [(
            'Vague buzzword warning: replace empty adjectives (e.g. 电影感/高级感/cinematic/epic) with '
            'observable camera path, focal length/framing, and physical lighting/film-stock anchors.'
        )]
    return []


def lint_camera_motion_prompt(prompt, *, model=None, is_video=False, strict_camera=False):
    """Check multi-axis camera conflicts, high-risk AI camera tricks, and missing camera anchors."""
    text = str(prompt or '').strip()
    if not text:
        return []
    warnings = []
    norm_model = str(model or '').strip().lower()
    video_mode = bool(is_video or norm_model in VIDEO_MODEL_IDS)
    if video_mode and not _MULTI_SHOT_MARKER_RE.search(text):
        axes = [axis for axis, pat in _CAMERA_AXIS_PATTERNS.items() if pat.search(text)]
        limit = 2 if norm_model.startswith('kling') else 3
        if len(axes) >= limit:
            warnings.append(
                f'Multi-axis camera conflict warning: single-shot prompt combines {len(axes)} camera axes '
                f'({", ".join(axes)}); keep 1 primary camera trajectory per clip to avoid warping/jitter.'
            )
    if _HIGH_RISK_CAMERA_RE.search(text):
        warnings.append(
            'High-risk AI camera warning: portal/mirror-through, 360-degree orbit, dolly-zoom, or seamless whip '
            'transitions frequently fail in pure AI generation; generate clean plates/subjects and composite via '
            'OpenEdit (matting + EffectCraft portal_mirror_composite/whip_transition, shader-fx, camera_motion, or blender/colab-3d).'
        )
    if strict_camera and video_mode and not _ANY_CAMERA_ANCHOR_RE.search(text):
        warnings.append(
            'Missing camera anchor warning: declare an explicit camera movement or fixed/static lock '
            '(e.g. slow dolly in / static tripod hold) so the generator does not invent random drift.'
        )
    return warnings


def lint_medium_leakage(prompt, *, medium=None):
    """Warn when 2D anime prompts leak live-action optics or 3D animation prompts leak photorealistic tags."""
    text = str(prompt or '').strip()
    if not text:
        return []
    warnings = []
    norm_med = str(medium or '').strip().lower()
    if norm_med == '2d_anime' or (not norm_med and _2D_MEDIUM_HINT_RE.search(text)):
        leaked = _2D_OPTICAL_LEAK_RE.findall(text)
        if leaked:
            warnings.append(
                f'2D medium optical-leakage warning: remove live-action camera/optics terms ({", ".join(leaked[:4])}); '
                'use 2D equivalents (版面占比, 层间视差, 版面平移, Cel阴影层数).'
            )
    if norm_med == '3d_animation' or (not norm_med and _3D_MEDIUM_HINT_RE.search(text)):
        leaked_3d = _3D_REALISM_LEAK_RE.findall(text)
        if leaked_3d:
            warnings.append(
                f'3D medium realism-leakage warning: remove realism triggers ({", ".join(leaked_3d[:4])}) '
                'to prevent stylized 3D characters from drifting into live-action skin pores.'
            )
    return warnings


def lint_physics_and_model_rules(
    prompt,
    *,
    model=None,
    duration=None,
    aspect=None,
    has_initial_frame=False,
    has_end_frame=False,
    refs=None,
    submodel=None,
    is_video=False,
):
    """Check literal-metaphor hazards, Veo/Omni/Seedance/HappyWan/Kling contracts, negative bans, and 21:9 headroom."""
    text = str(prompt or '').strip()
    if not text:
        return []
    warnings = []
    norm_model = str(model or '').strip().lower()
    is_omni = norm_model in ('omni', 'omni-1.2', 'omni-1.2-flash', 'omni_1_2_flash')

    if _LITERAL_METAPHOR_RE.search(text):
        warnings.append(
            'Literal-metaphor hazard warning: video/image models render metaphor nouns literally '
            '(e.g. mermaid/ghost/apple); describe concrete physical material, anatomy, and sound texture instead.'
        )

    if norm_model.startswith('veo') and isinstance(duration, (int, float)) and not isinstance(duration, bool) and duration > 0:
        dur = float(duration)
        if dur <= 4.0:
            max_cjk, max_words = 14, 8
        elif dur <= 6.0:
            max_cjk, max_words = 22, 14
        elif dur <= 8.0:
            max_cjk, max_words = 32, 22
        else:
            max_cjk, max_words = max(1, int(round(dur * 3.8))), max(1, int(round(dur * 2.6)))
        total_cjk = 0
        total_words = 0
        for g1, g2, g3 in _DIALOGUE_QUOTE_RE.findall(text):
            line = (g1 or g2 or g3).strip()
            total_cjk += len(re.findall(r'[\u4e00-\u9fff]', line))
            total_words += len(re.findall(r"[A-Za-z0-9']+", line))
        if total_cjk > max_cjk or total_words > max_words:
            warnings.append(
                f'Veo dialogue budget warning: quoted speech ({total_cjk} zh chars / {total_words} en words) '
                f'exceeds {dur:g}s lip-sync budget (<= {max_cjk} zh chars / {max_words} en words).'
            )

    if (norm_model in ('flux', 'runway', 'luma') or is_omni) and (
        _MODEL_NEG_RE.search(text) or _INLINE_NOT_BAN_RE.search(text) or _NEG_BLOCK_LEAK_RE.search(text)
    ):
        warnings.append(
            f'Model negative-prompt warning: {norm_model} discourages/ignores negative clauses (--no/without/严禁/不要/NOT/NEG:); '
            'rewrite as direct affirmative visual descriptions.'
        )

    if is_omni:
        if isinstance(duration, (int, float)) and not isinstance(duration, bool):
            dur = float(duration)
            if not dur.is_integer() or not (3.0 <= dur <= 15.0):
                warnings.append(
                    f'Omni 1.2 duration warning: duration={duration} should be an integer in [3, 15] seconds.'
                )
            if has_end_frame and dur > 10.0:
                warnings.append(
                    'Omni 1.2 end-frame duration limit warning: max 10s when using end_frame '
                    '(above 10s Flow silently drops the end frame and bills start-only).'
                )
        if refs and len(list(refs)) > 7:
            warnings.append(
                'Omni 1.2 reference cap warning: max 7 combined image/@Name references '
                '(max 5 for local video edit).'
            )

    if norm_model.startswith('seedance'):
        if isinstance(duration, (int, float)) and not isinstance(duration, bool):
            dur = float(duration)
            if not dur.is_integer() or not (4.0 <= dur <= 30.0):
                warnings.append(
                    f'Seedance duration warning: duration={duration} should be an integer in [4, 30] seconds.'
                )
        for m in _DIALOGUE_QUOTE_RE.finditer(text):
            line = (m.group(1) or m.group(2) or m.group(3) or '').strip()
            if len(line) >= 4:
                remainder = text[:m.start()] + text[m.end():]
                if line in remainder:
                    warnings.append(
                        'Seedance subtitle-leak warning: do not repeat quoted dialogue verbatim in narration text '
                        '(triggers burned-in subtitles).'
                    )
                    break

    if norm_model.startswith('happywan'):
        if isinstance(duration, (int, float)) and not isinstance(duration, bool):
            dur = float(duration)
            if not (2.0 <= dur <= 45.0):
                warnings.append(
                    f'HappyWan duration warning: duration={duration} must be within 2–45 seconds.'
                )
            elif dur >= 15.0 and not _MULTI_SHOT_MARKER_RE.search(text) and not _SINGLE_TAKE_LOCK_RE.search(text):
                warnings.append(
                    'HappyWan long-form drift warning: 15–45s prompts without timestamped shot blocks '
                    '([00:00-00:08]) or explicit single-take lock risk scene/wardrobe drift.'
                )
        if (has_initial_frame or has_end_frame) and refs:
            warnings.append(
                'HappyWan frame/reference conflict warning: do not combine start/end frames with reference lists '
                'in one pass (mutually exclusive).'
            )

    if norm_model.startswith('kling'):
        variant = str(submodel or norm_model).strip().lower()
        if variant in ('kling_o3', 'kling-o3', 'kling-v3-omni', 'kling_motion', 'kling-motion', 'kling-v3-motion-control'):
            if len(text) > 2000:
                warnings.append(
                    f'Kling O3 / Motion Control prompt length warning: {len(text)} chars exceeds 2000-char contract limit.'
                )
        if isinstance(duration, (int, float)) and not isinstance(duration, bool):
            dur = float(duration)
            if variant in ('kling_o3', 'kling-o3', 'kling-v3-omni'):
                if not (3.0 <= dur <= 15.0):
                    warnings.append(f'Kling O3 duration warning: duration={duration} should be within 3–15 seconds.')
            elif variant in ('kling_40', 'kling-v4'):
                if not (3.0 <= dur <= 30.0):
                    warnings.append(f'Kling 4.0 duration warning: duration={duration} should be within 3–30 seconds.')
            elif not (3.0 <= dur <= 45.0):
                warnings.append(f'Kling duration warning: duration={duration} should be within 3–45 seconds.')

    if (str(aspect or '').strip() == '21:9' and (is_video or norm_model)
            and _HANDHELD_CLOSEUP_RE.search(text) and _HANDHELD_PROP_RE.search(text)
            and not _HEADROOM_GUARD_RE.search(text)):
        warnings.append(
            '21:9 headroom warning: close-up with handheld prop in 21:9 risks cropping the forehead; '
            'frame as medium shot with explicit headroom and both eyes visible.'
        )

    return warnings


def score_video_prompt_richness(prompt, *, medium=None):
    """Score 6 directorial detail dimensions on affirmative video prompt content (anti-dryness check)."""
    _ = medium
    text = str(prompt or '').strip()
    if not text:
        return {
            'dimensions': {k: False for k, _ in _RICH_DIMENSION_LABELS},
            'score': 0,
            'max_score': len(_RICH_DIMENSION_LABELS),
            'missing': [label for _, label in _RICH_DIMENSION_LABELS],
            'effective_units': 0,
            'passed': False,
        }
    affirmative = _STRIP_NEG_SENTENCE_RE.sub('', text)
    cjk_count = len(re.findall(r'[\u4e00-\u9fff]', affirmative))
    en_words = len(re.findall(r"[A-Za-z0-9']+", affirmative))
    effective_units = cjk_count + (2 * en_words)

    dimensions = {
        'camera_framing': bool(_RICH_CAMERA_RE.search(text)),
        'depth_layers': bool(_RICH_DEPTH_RE.search(text)),
        'lighting_material': bool(_RICH_LIGHT_MAT_RE.search(text)),
        'motion_beat': bool(_RICH_MOTION_BEAT_RE.search(text)),
        'physical_support': bool(_RICH_SUPPORT_RE.search(text)),
        'audio_timeline': bool(_RICH_AUDIO_RE.search(text)),
    }
    score = sum(1 for v in dimensions.values() if v)
    missing = [label for key, label in _RICH_DIMENSION_LABELS if not dimensions[key]]
    return {
        'dimensions': dimensions,
        'score': score,
        'max_score': len(_RICH_DIMENSION_LABELS),
        'missing': missing,
        'effective_units': effective_units,
        'passed': bool(score >= 4 and effective_units >= 60),
    }


def lint_video_prompt_richness(prompt, *, is_video=False, model=None, medium=None):
    """Warn when a video prompt is sparse/dry and lacks concrete directorial detail."""
    text = str(prompt or '').strip()
    norm_model = str(model or '').strip().lower()
    if not text or not (is_video or norm_model in VIDEO_MODEL_IDS):
        return []
    rep = score_video_prompt_richness(text, medium=medium)
    if rep['passed']:
        return []
    missing_desc = '、'.join(rep['missing']) if rep['missing'] else '具体正向画面密度'
    return [(
        f"Sparse video prompt warning (richness {rep['score']}/{rep['max_score']}, effective={rep['effective_units']}): "
        f"missing {missing_desc}; author/expand all 6 director dimensions in target-model native syntax first "
        "(prompt-craft compile), and when LibTV is connected run a 0-credit Skill by default to fuse micro-details + local 3-step cleanup."
    )]


def lint_prompt(
    prompt,
    refs=None,
    *,
    is_video=False,
    model=None,
    medium=None,
    duration=None,
    aspect=None,
    has_initial_frame=False,
    has_end_frame=False,
    submodel=None,
    strict_camera=False,
    strict_richness=False,
):
    """Run all prompt-hygiene linters in deterministic order."""
    warnings = []
    warnings.extend(lint_costume_period(prompt, refs))
    warnings.extend(lint_pink_elephant(prompt))
    warnings.extend(lint_skill_template_residue(prompt))
    warnings.extend(lint_attribute_bleeding(prompt, refs))
    warnings.extend(lint_crowd_and_motion(prompt, refs))
    warnings.extend(lint_vague_buzzwords(prompt))
    warnings.extend(lint_camera_motion_prompt(prompt, model=model, is_video=is_video, strict_camera=strict_camera))
    warnings.extend(lint_medium_leakage(prompt, medium=medium))
    warnings.extend(lint_physics_and_model_rules(
        prompt,
        model=model,
        duration=duration,
        aspect=aspect,
        has_initial_frame=has_initial_frame,
        has_end_frame=has_end_frame,
        refs=refs,
        submodel=submodel,
        is_video=is_video,
    ))
    if strict_richness:
        warnings.extend(lint_video_prompt_richness(prompt, is_video=is_video, model=model, medium=medium))
    return warnings


def _resolve_workflow_mode(bible, *, workflow_mode=None, genre=None):
    """Resolve effective AIGC workflow mode from explicit mode, genre, or cast_bible metadata."""
    if workflow_mode is not None and str(workflow_mode).strip():
        mode = str(workflow_mode).strip().lower()
        if mode not in WORKFLOW_MODES:
            raise ValueError(f'Unknown workflow_mode {workflow_mode!r}; choose from {", ".join(WORKFLOW_MODES)}')
        return mode
    if genre is not None and str(genre).strip():
        g = str(genre).strip().lower()
        if g not in GENRE_TO_WORKFLOW_MODE:
            raise ValueError(f'Unknown genre {genre!r}; choose from {", ".join(sorted(GENRE_TO_WORKFLOW_MODE))}')
        return GENRE_TO_WORKFLOW_MODE[g]
    bible_mode = str(bible.get('workflow_mode') or '').strip().lower()
    if bible_mode:
        if bible_mode not in WORKFLOW_MODES:
            raise ValueError(f'Unknown cast_bible workflow_mode {bible_mode!r}; choose from {", ".join(WORKFLOW_MODES)}')
        return bible_mode
    bible_genre = str(bible.get('genre') or '').strip().lower()
    if bible_genre:
        if bible_genre not in GENRE_TO_WORKFLOW_MODE:
            raise ValueError(f'Unknown cast_bible genre {bible_genre!r}; choose from {", ".join(sorted(GENRE_TO_WORKFLOW_MODE))}')
        return GENRE_TO_WORKFLOW_MODE[bible_genre]
    return 'continuity_first'


def validate_cast_and_blocking(cast_bible, shots, *, valid_camera_moves=None, workflow_mode=None, genre=None, strict_richness=False):
    """Validate episodic cast reference coverage, workflow-aware keyframe policy, and spatial blocking."""
    errors = []
    warnings = []
    bible = dict(cast_bible or {})
    shot_list = list(shots or [])
    effective_mode = _resolve_workflow_mode(bible, workflow_mode=workflow_mode, genre=genre)
    chars = {c.get('id'): c for c in (bible.get('characters') or []) if isinstance(c, dict) and c.get('id')}
    is_period = bool(_PERIOD_ERA_RE.search(str(bible.get('era') or '')))
    allowed_moves = frozenset(valid_camera_moves) if valid_camera_moves is not None else CAMERA_MOVE_IDS

    if is_period:
        for cid, char in chars.items():
            if not str(char.get('period_tailoring') or '').strip():
                warnings.append(f'Cast character "{cid}" in period series lacks period_tailoring specification.')

    i2v_count = 0
    non_hero_i2v = 0
    for idx, shot in enumerate(shot_list):
        if not isinstance(shot, dict):
            errors.append(f'shot[{idx}] must be an object')
            continue
        sid = shot.get('id') or f'shot[{idx}]'
        shot_refs = list(shot.get('refs') or [])

        # 0. Optional structured camera_move validation
        cmove = shot.get('camera_move')
        if cmove is not None and str(cmove).strip():
            cmove_norm = str(cmove).strip()
            if cmove_norm not in allowed_moves:
                errors.append(
                    f'{sid}: unknown camera_move "{cmove_norm}"; choose from {", ".join(sorted(allowed_moves))}'
                )

        # 0b. Track keyframe lock usage for commercial/motion-first anti-stiffness checks
        uses_i2v = bool(
            shot.get('initial_frame')
            or shot.get('start_frame_from')
            or str(shot.get('generation_mode') or '').strip().lower() == 'i2v'
        )
        role = str(shot.get('shot_role') or '').strip().lower()
        if effective_mode in ('motion_first', 'hybrid_precision') and uses_i2v:
            i2v_count += 1
            if role in _SENSORY_FREE_ROLES:
                warnings.append(
                    f'{sid}: Stiff I2V risk on sensory/fluid shot ({role}); omit keyframe lock and use T2V or '
                    'loose style R2V to preserve fluid physics and dynamic camera motion.'
                )
            if role not in _HERO_LOCK_ROLES:
                non_hero_i2v += 1

        # 1. Cast & crowd reference coverage
        for cid in (shot.get('cast') or []):
            if cid not in chars:
                errors.append(f'{sid}: cast member "{cid}" is missing from cast_bible.characters')
                continue
            char = chars[cid]
            char_role = str(char.get('role') or 'supporting').lower()
            ref_path = str(char.get('ref_path') or '').strip()
            if char_role in ('lead', 'supporting', 'crowd') and not ref_path:
                errors.append(
                    f'{sid}: missing dedicated ref image (ref_path) for {char_role} "{cid}"; '
                    'never rely on text prompts alone for supporting or crowd appearance.'
                )
            elif ref_path and ref_path not in shot_refs:
                shot_refs.append(ref_path)

        # 2. Same-scene continuity, lighting & 180-degree axis check
        if idx > 0 and isinstance(shot_list[idx - 1], dict):
            prev = shot_list[idx - 1]
            prev_scene = str(prev.get('scene_id') or '').strip()
            cur_scene = str(shot.get('scene_id') or '').strip()
            if prev_scene and cur_scene and prev_scene == cur_scene:
                prev_light = str(prev.get('lighting') or '').strip().lower()
                cur_light = str(shot.get('lighting') or '').strip().lower()
                if prev_light and cur_light and prev_light != cur_light:
                    errors.append(
                        f'{sid}: Same-scene lighting shock in scene "{cur_scene}" '
                        f'({prev_light} -> {cur_light}); split scenes or match lighting.'
                    )
                if effective_mode == 'continuity_first' and not shot.get('montage'):
                    if not shot.get('start_frame_from') and not shot.get('tail_chain'):
                        errors.append(
                            f'{sid}: Same-scene continuation in "{cur_scene}" must chain from previous shot tail frame '
                            '(set start_frame_from or tail_chain=true).'
                        )
                prev_axis = str(prev.get('camera_axis') or '').strip().lower()
                cur_axis = str(shot.get('camera_axis') or '').strip().lower()
                bridge = str(shot.get('axis_bridge') or '').strip().lower()
                if prev_axis and cur_axis and prev_axis != cur_axis:
                    if not bridge or bridge not in _AXIS_BRIDGE_MODES:
                        warnings.append(
                            f'{sid}: 180-degree axis jump warning in scene "{cur_scene}" ({prev_axis} -> {cur_axis}) '
                            f'without valid axis_bridge ({", ".join(sorted(_AXIS_BRIDGE_MODES))}).'
                        )

        # 3. Spatial blocking & crowd direction gates
        btype = str(shot.get('blocking_type') or '').strip().lower()
        if btype in ('confrontation', 'siege'):
            if not str(shot.get('camera_side') or '').strip():
                errors.append(f'{sid}: blocking_type="{btype}" requires explicit camera_side (e.g. wall_top_looking_out).')
            if shot.get('has_gate') and not str(shot.get('gate_state') or '').strip():
                warnings.append(f'{sid}: siege/confrontation shot with gate should declare gate_state (closed/open).')
        if btype in ('retreat', 'chase', 'stampede'):
            if not str(shot.get('flow_direction') or '').strip():
                errors.append(f'{sid}: blocking_type="{btype}" requires explicit flow_direction (e.g. L->R or R->L).')

        # 4. Prompt lint
        prompt_text = str(shot.get('prompt') or '').strip()
        if prompt_text:
            for w in lint_prompt(
                prompt_text,
                refs=shot_refs,
                is_video=True,
                model=shot.get('model'),
                medium=shot.get('medium'),
                duration=shot.get('duration'),
                aspect=shot.get('aspect'),
                has_initial_frame=bool(shot.get('start_frame_from') or shot.get('initial_frame')),
                has_end_frame=bool(shot.get('end_frame') or shot.get('end_frame_from')),
                submodel=shot.get('submodel'),
                strict_richness=strict_richness,
            ):
                warnings.append(f'{sid}: {w}')

    if effective_mode in ('motion_first', 'hybrid_precision') and shot_list:
        if non_hero_i2v >= 2 or (len(shot_list) >= 3 and (i2v_count / len(shot_list)) > 0.4):
            warnings.append(
                'Stiff I2V overlock warning: commercial/product promos should not lock every shot with storyboard keyframes; '
                'use T2V for sensory/fluid B-roll and asset-only R2V (--ref / Ingredients / intent="reference") for product/model motion, '
                'reserving I2V/3D strictly for hero packshots or dense-text closeups.'
            )

    return {
        'status': 'failed' if errors else 'passed',
        'workflow_mode': effective_mode,
        'errors': errors,
        'warnings': warnings,
        'characters_checked': len(chars),
        'shots_checked': len(shot_list),
    }
