#!/usr/bin/env python3
"""Prompt-hygiene linter, cast-bible coverage check, and spatial/lighting continuity validator."""
import re

WORKFLOW_MODES = ('motion_first', 'hybrid_precision', 'continuity_first', 'performance_driven')
REFERENCE_STRATEGIES = ('asset_modular', 'keyframe_anchored', 'pure_t2v')
ASSET_REF_ROLES = ('character_view', 'environment_plate', 'prop_ref', 'keyframe', 'style_ref')
GENRE_TO_WORKFLOW_MODE = {
    'beauty_cosmetics': 'motion_first',
    'food_beverage': 'motion_first',
    'automotive_brand': 'motion_first',
    'hardware_3c': 'hybrid_precision',
    'fashion_luxury': 'hybrid_precision',
    'corporate_promo': 'hybrid_precision',
    'short_drama': 'continuity_first',
    'ai_comic_drama': 'continuity_first',
    'theatrical_anime': 'continuity_first',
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
_CROWD_CONTEXT_RE = re.compile(
    r'(大军|小兵|士兵|群演|兵卒|兵马|人潮|队伍|人群|众人|全军|尸群|蜂拥|四散奔逃|踩踏|多米诺|'
    r'\bcrowd\b|\bsoldiers?\b|\barmy\b|\btroops\b|\bstampede\b|\bmob\b|\bhorde\b|\bmultitude\b)',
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
    'seedance', 'seedance-2.5', 'seedance25', 'seedance-2.6', 'seedance26',
    'sora',
    'kling', 'kling-o3', 'kling-v3-omni', 'kling-v4', 'kling-v4-5', 'kling-motion', 'kling-v3-motion-control',
    'wan', 'runway', 'hailuo',
    'happywan', 'happywan-prime',
    'vidu', 'luma', 'pixverse', 'omnihuman',
})

_CAMERA_GEAR_NOUN_RE = re.compile(
    r'(三脚架|滑轨|稳定器|摇臂架|摄影机架|\btripod\b|\bgimbal\b|\bslider\s+rail\b|\bcamera\s+rig\b|\bdolly\s+track\b)',
    re.IGNORECASE,
)
_BTS_CONTEXT_RE = re.compile(
    r'(片场|幕后|拍摄花絮|摄影棚花絮|道具.*三脚架|behind[\s-]?the[\s-]?scenes|\bcamera\s+crew\b|\bfilm\s+set\b)',
    re.IGNORECASE,
)
_TURNAROUND_SHEET_RE = re.compile(
    r'(turnaround|char_?sheet|model_?sheet|contact_?sheet|signoff_|multi_?view|three_?view|三视图|九宫格|拼版|拼图)',
    re.IGNORECASE,
)
_STORYBOARD_GRID_ONLY_RE = re.compile(
    r'(九宫格|四宫格|六宫格|十二宫格|contact_?sheet|storyboard_?grid|grid_?board)',
    re.IGNORECASE,
)
_MULTIVIEW_SHEET_CAPABLE_PREFIXES = ('seedance', 'happywan', 'magi', 'star-video')
_KEYFRAME_REF_RE = re.compile(
    r'(?:^|[/\\])(?:look_|keyframe|kf_|storyboard_|scene_char|still_)',
    re.IGNORECASE,
)
_CHAR_PORTRAIT_REF_RE = re.compile(
    r'(?:^|[/\\])(?:ref_(?!env|empty|scene|bg|loc|plate|prop|item|obj|dv|cam|bottle|product|pack)|cast_|char_(?!sheet)|portrait_|headshot_)',
    re.IGNORECASE,
)
_STUDIO_FLAT_REF_RE = re.compile(
    r'(?:studio_?ref|ref_[^/\\]*(?:front|side|3q|back|turnaround))',
    re.IGNORECASE,
)
_DRAMATIC_LIGHT_CUE_RE = re.compile(
    r'(逆光|背光|backlight|rim[\s-]?light|blue[\s-]?hour|蓝调|low[\s-]?key|暗调|chiaroscuro|'
    r'neon|霓虹|破晓|暮色|kodak[\s_]?2383|cinestill|vision3[\s_]?500t|side[\s-]?backlight|侧逆)',
    re.IGNORECASE,
)
_ENV_LIGHT_INHERIT_RE = re.compile(
    r'(受环境|环境光照明|环境主光|自然融入环境|舍弃[^，。；,.]{0,8}(?:平光|棚拍)|丢弃[^，。；,.]{0,8}(?:平光|棚拍)|'
    r'inherit[^.,;\n]{0,24}environment|environmental\s+(?:light|illuminat)|discard[^.,;\n]{0,18}(?:studio|flat)|'
    r'drop[^.,;\n]{0,18}(?:studio|flat)|lit\s+by\s+the\s+(?:scene|environment))',
    re.IGNORECASE,
)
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
    r'\bgimbal\b|\banamorphic\b|subsurface scattering|white\s*mist|(?:black\s*)?pro-?mist|glimmerglass|'
    r'veiling\s*glare|diffusion\s*filter|浅景深|胶片颗粒|稳定器|摇臂|轨道车|次表面散射|白柔|黑柔|柔光镜)',
    re.IGNORECASE,
)
_FLAT_STUDIO_LIGHT_RE = re.compile(
    r'(plain seamless(?: matte)? light-?gray(?: plaster)? wall|even flat lighting|flat daylight|studio softbox|'
    r'low-contrast.*even daylight|影棚平光|均匀平光|浅灰素墙)',
    re.IGNORECASE,
)
_DRAMATIC_CINEMA_LIGHT_RE = re.compile(
    r'(\bchiaroscuro\b|4:1\s*(?:cinema\s*)?contrast|\bsilhouette\b|35mm\s+cinema|strong\s+(?:side-?)?backlight|'
    r'强明暗对照|剪影|强逆光)',
    re.IGNORECASE,
)
_HEAVY_WESTERN_CONTRAST_RE = re.compile(
    r'(crushed black shadows?|heavy teal[- ]and[- ]orange|pitch[- ]black crushed|死黑泥潭|重橘青)',
    re.IGNORECASE,
)
_AIRY_JP_ETERNA_RE = re.compile(
    r'(fujifilm\s+eterna|eterna\s+250d|white\s*mist|pro\s*400h|日系清透|空气感.*白柔|白柔.*空气感)',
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
    if _STAMPEDE_RE.search(text) and _CROWD_CONTEXT_RE.search(text) and not _SCREEN_DIRECTION_RE.search(text):
        warnings.append(
            'Crowd flow direction warning: lock a single explicit screen-space running direction '
            '(e.g. 全军统一从左向右同向狂奔) so the stampede brushes past the hero in passing '
            'instead of converging inward onto them.'
        )
    return warnings


_AI_VISUAL_SLOP_RE = re.compile(
    r'(8k\s+ultra\s+detailed|trending\s+on\s+artstation|unreal\s+engine\s*5|octane\s+render|'
    r'hyperrealistic\s+masterpiece|hdr\s*超饱和|超高清\s*8k\s*大片|满屏发光粒子|炫酷粒子特效)',
    re.IGNORECASE,
)
_CYBER_NEON_SLOP_RE = re.compile(
    r'(?:(?:cyberpunk|赛博朋克)[^，。,.\n]{0,18}(?:blue\s+and\s+purple|neon\s+blue|蓝紫霓虹|青紫霓虹)|'
    r'(?:蓝紫|青紫)霓虹(?:光|氛围|渐变))',
    re.IGNORECASE,
)
_MOTIVATED_LIGHT_RE = re.compile(
    r'(practical\s+light|motivated|实景光源|钠灯|钨丝|3200k|5600k|霓虹灯牌)',
    re.IGNORECASE,
)


def lint_ai_visual_cliches(prompt, *, medium=None):
    """Warn against dated AI-slop visual clichés lacking contemporary art direction or motivated lighting."""
    _ = medium
    text = str(prompt or '').strip()
    if not text:
        return []
    warnings = []
    if _AI_VISUAL_SLOP_RE.search(text):
        warnings.append(
            'AI visual cliché warning: drop render-engine/8K spam (8k ultra detailed / ArtStation / UE5 / Octane / HDR超饱和); '
            'anchor real film stock (Kodak Vision3 / Portra / Eterna), optical texture, and asymmetric editorial negative space.'
        )
    if _CYBER_NEON_SLOP_RE.search(text) and not _MOTIVATED_LIGHT_RE.search(text):
        warnings.append(
            'AI neon cliché warning: generic blue-purple cyberpunk neon looks dated; specify motivated single-source '
            'practical lighting (e.g. sodium vapor / tungsten 3200K / real signage) with shadow falloff.'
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


def lint_camera_gear_leakage(prompt, *, is_video=False, model=None):
    """Warn when physical camera-rig nouns appear in video prompts (generators literally draw tripods/rigs)."""
    text = str(prompt or '').strip()
    norm_model = str(model or '').strip().lower()
    if not text or not (is_video or norm_model in VIDEO_MODEL_IDS):
        return []
    if _CAMERA_GEAR_NOUN_RE.search(text) and not _BTS_CONTEXT_RE.search(text):
        return [(
            'Camera-gear noun leakage warning: avoid physical rig nouns (三脚架/tripod/gimbal/滑轨) in video prompts '
            'because models literally render tripods/rigs inside the frame; describe optical camera behavior instead '
            '(固定机位/平稳前推/locked-off static frame).'
        )]
    return []


_POV_RECORDING_RE = re.compile(
    r'(自拍视角|自拍近景|DV\s*自拍|摄影机视角|摄像机视角|主观镜头|主观手持|取景器视角|第一人称拍摄|'
    r'\bselfie\s+pov\b|\bcamcorder\s+pov\b|\bfirst[- ]person\s+pov\b)',
    re.IGNORECASE,
)
_CAMCORDER_IN_FRAME_RE = re.compile(
    r'(手持[^\n，。]{0,12}(?:MiniDV|DV|摄影机|摄像机)|'
    r'桌上[^\n，。]{0,12}(?:MiniDV|DV|摄影机|摄像机)|'
    r'手握[^\n，。]{0,12}(?:MiniDV|DV|摄影机|摄像机)|'
    r'(?:MiniDV|DV|摄影机|摄像机)[^\n，。]{0,14}(?:摆在|放在|桌上|机身质感|对准自己|朝向自己)|'
    r'\bholding\b[^,\n.]{0,16}\bcamcorder\b|\bcamcorder\s+on\s+(?:the\s+)?desk\b)',
    re.IGNORECASE,
)
_MIRROR_REFLECTION_RE = re.compile(r'(镜中|镜子|倒影|反光|\bmirror\b|\breflection\b)', re.IGNORECASE)

_DRAMATIC_EVENT_RE = re.compile(
    r'(争吵|冲突|崩溃|跪|退婚|嫁衣|战甲|车祸|急诊|病床|诊断|吞药|吃药|药瓶|遗物|遗书|'
    r'血|泪|哭|死亡|去世|葬礼|灵堂|告别|透明|消失|破碎|碎裂|拦截|危机|逃|追|发现|震惊|'
    r'倒计时|未接来电|对峙|反目|逼迫|质问|证物袋|求救|刺|斩|摔碎|撕毁|'
    r'\bcollapse\b|\bcrisis\b|\bhospital\b|\bfuneral\b|\bblood\b|\bbetrayal\b|\bconflict\b|'
    r'\baccident\b|\bcrash\b|\bcountdown\b|\bdisappear\b|\bvanish\b|\bthreat\b|\bconfront\b|'
    r'\bultimatum\b|\bverdict\b|\bgrief\b|\btear\b|\btears\b)',
    re.IGNORECASE,
)
_AMBIENT_MOOD_RE = re.compile(
    r'(空景|空镜|风景|海面|飘落|斜影|静止|余晖|晚风|微风|霓虹空镜|静物|'
    r'\bambient\b|\bempty\b|\bscenery\b|\blandscape\b)',
    re.IGNORECASE,
)
_INTERPERSONAL_ACTION_RE = re.compile(
    r'(递|抢|推|拉|抱|扶|按|撕|打|跑|摔|挡|躲|吻|刺|斩|拨打|冲|握住|攥紧|举起|放下|掀|'
    r'\bhandoff\b|\bgrab\b|\bpush\b|\bembrace\b|\btear\b|\bsmash\b|\brun\b|\bslap\b|\bblock\b)',
    re.IGNORECASE,
)
_PROP_OPEN_DESTROY_RE = re.compile(
    r'(撕开塑封|拆封|拆开|打碎|摔碎|撕碎|烧毁|折断|扯断|剪断|'
    r'\btear(?:s|ing)?\b[^,\n.]{0,16}\bcellophane\b|\bunwrapped\b|\bshattered\b|\bburned\b|\bbroken\b)',
    re.IGNORECASE,
)
_PROP_INTACT_SEALED_RE = re.compile(
    r'(未拆封|裹[^\n，。]{0,8}塑封|密封塑封|完好无损|完整未开|'
    r'\bsealed\s+in\s+cellophane\b|\bunopened\b|\bintact\b)',
    re.IGNORECASE,
)
_PROP_NOUN_RE = re.compile(r'(塑封|磁带|盒|信|玉|杯|瓶|手机|\btape\b|\bletter\b|\bjade\b|\bphone\b)', re.IGNORECASE)
_COLD_TONE_RE = re.compile(r'(冷|蓝|青|暗|夜|雨|雪|灰|\bcold\b|\bblue\b|\bdark\b|\bnight\b|\brain\b|\bsnow\b)', re.IGNORECASE)
_WARM_TONE_RE = re.compile(r'(暖|金|琥珀|黄昏|阳光|烛|红|樱|\bwarm\b|\bgold\b|\bamber\b|\bsunset\b|\bsunlit\b|\bcandle\b|\bcrimson\b)', re.IGNORECASE)
_DIALOGUE_CUE_RE = re.compile(
    r'(\{[^}\n]{1,120}\}|「[^」\n]{1,120}」|“[^”\n]{1,120}”|'
    r'台词|旁白|对白|轻声|低声|说出|哽咽|唤道|问道|\bdialogue\b|\bvo\b)',
    re.IGNORECASE,
)

# Data-backed viral discipline regexes (calibrated from 22 LibTV canvases / 896 video prompts)
_VIRAL_NO_BGM_RE = re.compile(
    r'(无背景音乐|无\s*bgm|不要背景音乐|禁止背景音乐|纯现场环境音|纯环境音|同期声|'
    r'no\s+background\s+music|no\s+bgm|\bdiegetic\b)',
    re.IGNORECASE,
)
_VIRAL_MV_INTENT_RE = re.compile(r'(\bmv\b|音乐视频|歌曲|唱歌|演唱|music\s+video)', re.IGNORECASE)
_VIRAL_NO_SUBTITLE_RE = re.compile(
    r'(无字幕|洁净无字|无文字|无水印|不要字幕|clean\s+frame|no\s+subtitles?|\btextless\b)',
    re.IGNORECASE,
)
_VIRAL_ANTI_GLOSS_RE = re.compile(
    r'(手持|微晃|呼吸感|纪实|实拍|前景遮挡|自然光|非对称|高感|胶片|ARRI|Alexa|35mm|50mm|'
    r'\bPOV\b|第一视角|handheld|naturalistic|documentary|foreground\s+framing|raw\s+live[- ]?action)',
    re.IGNORECASE,
)
_OPENING_BLACK_CARD_RE = re.compile(
    r'(黑屏|黑场|全黑|淡入|片名卡|字幕卡|black\s+screen|black\s+card|fade\s+from\s+black|title\s+card)',
    re.IGNORECASE,
)
_TITLE_OVER_MOTION_RE = re.compile(r'(片名叠在动态|压在画面|片名浮在|叠在动态画面)', re.IGNORECASE)
_MID_BLACK_RESET_RE = re.compile(r'(黑场|黑屏转场|淡出黑屏|black\s+card|fade\s+to\s+black)', re.IGNORECASE)
_CONCRETE_NUM_ANCHOR_RE = re.compile(
    r'(\d+\s*(?:天|日|宿|夜|小时|时辰|分钟|秒|个月|月|年|岁|载|万|千|百|公斤|克|斤|块|元|文|两|只|条|张|盒|卷|次|%)|'
    r'[一二三四五六七八九十百千万]+[天日宿夜月年岁载块元两文克斤只张盒卷])',
)
_CONCRETE_PROP_ANCHOR_RE = re.compile(
    r'(死亡证明|红章|血指印|典契|退婚书|遗书|账本|倒计时|地契|粮票|病历|诊断书|契书|证物袋|录音笔|合同|通缉令|官印)',
)


def lint_viral_video_discipline(prompt, *, is_video=False, model=None, medium=None, on_screen_text=None):
    """Enforce empirical 22-canvas LibTV prompt hygiene: clean audio (no BGM), textless frame, and live anti-AI-gloss texture."""
    text = str(prompt or '').strip()
    norm_model = str(model or '').strip().lower()
    if not text or not (is_video or norm_model in VIDEO_MODEL_IDS):
        return []
    warnings = []
    if not _VIRAL_NO_BGM_RE.search(text) and not _VIRAL_MV_INTENT_RE.search(text):
        warnings.append(
            'Viral clean-audio discipline: lock diegetic sound only so BGM stays decoupled for post-mix '
            '(add affirmative phrasing such as "纯现场环境音（无背景音乐）").'
        )
    if not str(on_screen_text or '').strip() and not _VIRAL_NO_SUBTITLE_RE.search(text):
        warnings.append(
            'Viral clean-frame discipline: prevent burned-in subtitles/watermarks with affirmative wording '
            '(add "洁净无字无字幕画面").'
        )
    norm_med = str(medium or '').strip().lower()
    _non_live_text = bool(re.search(
        r'(二维动画|2D\s*动画|手绘动画|赛璐璐|日系剧场版|定格动画|黏土动画|粘土动画|3D\s*动画|2d_anime|3d_animation|cel[\s-]?shaded|stop[\s-]?motion)',
        text, re.IGNORECASE,
    ))
    if norm_med in ('', 'live_action') and not (norm_med == '' and _non_live_text) and not _VIRAL_ANTI_GLOSS_RE.search(text):
        warnings.append(
            'Viral anti-AI-gloss discipline: add organic live-action camera/texture cues '
            '(e.g. "轻微手持呼吸感、前景遮挡、自然光实拍质感、35mm/50mm") to avoid glossy staged AI framing.'
        )
    return warnings


def lint_pov_camera_paradox(prompt, *, is_video=False, model=None):
    """Warn when a first-person recording/selfie POV shot places the recording camcorder visible inside the frame."""
    text = str(prompt or '').strip()
    norm_model = str(model or '').strip().lower()
    if not text or not (is_video or norm_model in VIDEO_MODEL_IDS):
        return []
    if _POV_RECORDING_RE.search(text) and _CAMCORDER_IN_FRAME_RE.search(text) and not _MIRROR_REFLECTION_RE.search(text):
        return [(
            'POV camera paradox: shot declares first-person recording/selfie POV while also placing the recording '
            'camcorder visible inside the frame (without mirror framing); keep the camera off-screen or switch to '
            'third-person framing.'
        )]
    return []


_VIDEO_GRAIN_BAKE_RE = re.compile(
    r'(胶片颗粒|银盐颗粒|细密颗粒|电影颗粒|\bfilm\s+grain\b|\bheavy\s+grain\b|\bsilver[- ]halide\s+grain\b)',
    re.IGNORECASE,
)
_GRAIN_NEGATION_RE = re.compile(
    r'(?:无|不要|不加|零|去掉|不含|去除|避免|禁)\s*(?:任何)?\s*(?:胶片颗粒|银盐颗粒|细密颗粒|电影颗粒|\bgrain\b)|'
    r'\b(?:no|zero|without|avoid)\s+(?:film\s+|heavy\s+)?grain\b',
    re.IGNORECASE,
)
_VINTAGE_ANALOG_RE = re.compile(r'(MiniDV|3CCD|Ilford|HP5|VHS|Super\s*8|16mm\s+vintage|home[- ]video)', re.IGNORECASE)


def lint_video_grain_bake(prompt, *, is_video=False, model=None):
    """Warn when a video prompt asks the generator to bake film grain into compressed 720p/1080p video."""
    text = str(prompt or '').strip()
    norm_model = str(model or '').strip().lower()
    if not text or not (is_video or norm_model in VIDEO_MODEL_IDS):
        return []
    if _VIDEO_GRAIN_BAKE_RE.search(text) and not _GRAIN_NEGATION_RE.search(text) and not _VINTAGE_ANALOG_RE.search(text):
        return [(
            'Video grain bake warning: avoid baking film grain inside 720p/1080p AI video generation (causes muddy '
            'compression softness); request sharp clean texture ("画面锐利清晰、无胶片颗粒") and add optical grain '
            '+ denoise/upscale in post.'
        )]
    return []


def audit_storyboard_narrative(shots, *, genre=None, max_hook_window_sec=20.0, strict_contrast=False, viral_gate=False):
    """Advisory storyboard self-check for opening clarity, passive-scenery density, prop monotonicity, tonal variety, and viral retention gates."""
    warnings = []
    shot_list = [s for s in (shots or []) if isinstance(s, dict)]
    if not shot_list:
        return {'status': 'passed', 'warnings': [], 'metrics': {'total_shots': 0}}

    def _is_flashback(shot):
        return bool(shot.get('flashback')) or str(shot.get('timeline') or '').strip().lower() in ('past', 'flashback', 'memory')

    def _has_dialogue(shot, blob):
        return (
            bool(str(shot.get('dialogue') or '').strip())
            or bool(str(shot.get('vo') or '').strip())
            or bool(_DIALOGUE_CUE_RE.search(blob))
        )

    # 1. Opening clarity (action, dialogue, or conflict cue — no mandatory spoiler)
    hook_shots = []
    acc_sec = 0.0
    has_durs = any(isinstance(s.get('duration'), (int, float)) and not isinstance(s.get('duration'), bool) and s['duration'] > 0 for s in shot_list)
    if has_durs:
        for s in shot_list:
            d = float(s.get('duration') or 0.0)
            hook_shots.append(s)
            acc_sec += d
            if acc_sec >= float(max_hook_window_sec):
                break
    else:
        hook_shots = shot_list[:2]

    has_opening_hook = False
    for s in hook_shots:
        blob = f"{s.get('act', '')} {s.get('narrative_beat', '')} {s.get('prompt', '')}"
        if (
            bool(str(s.get('dramatic_event') or '').strip())
            or bool(_DRAMATIC_EVENT_RE.search(blob))
            or bool(_INTERPERSONAL_ACTION_RE.search(blob))
            or _has_dialogue(s, blob)
        ):
            has_opening_hook = True
            break
    if len(shot_list) >= 3 and not has_opening_hook:
        warnings.append(
            f'Opening clarity note: first {max_hook_window_sec:g}s reads as purely passive scenery without action, '
            'dialogue, or conflict cue; consider anchoring character intent or dramatic context earlier (advisory only).'
        )

    # 2. Passive-scenery density (dialogue/VO/action all count as active storytelling)
    ambient_ids = []
    for i, s in enumerate(shot_list):
        blob = f"{s.get('act', '')} {s.get('narrative_beat', '')} {s.get('prompt', '')}"
        has_event = bool(str(s.get('dramatic_event') or '').strip()) or bool(_DRAMATIC_EVENT_RE.search(blob))
        has_action = bool(_INTERPERSONAL_ACTION_RE.search(blob)) or _has_dialogue(s, blob)
        if _AMBIENT_MOOD_RE.search(blob) and not has_event and not has_action:
            ambient_ids.append(str(s.get('id') or f'shot[{i}]'))
    ambient_ratio = len(ambient_ids) / len(shot_list)
    if len(shot_list) >= 4 and ambient_ratio >= 0.50:
        pct = int(round(ambient_ratio * 100))
        warnings.append(
            f'Passive-scenery density note: {len(ambient_ids)}/{len(shot_list)} shots ({pct}%) read as passive '
            f'scenery without visible action, dialogue, or conflict cue ({", ".join(ambient_ids[:5])}); verify each '
            'empty shot earns its pacing or carries audio-visual intent (advisory only).'
        )

    # 3. Prop state monotonicity across chronological non-flashback shots
    opened_events = []
    prop_violations = []
    for i, s in enumerate(shot_list):
        if _is_flashback(s):
            continue
        sid = str(s.get('id') or f'shot[{i}]')
        blob = str(s.get('prompt') or '')
        p_ids = {str(p).strip().lower() for p in (s.get('prop_ids') or []) if str(p).strip()}
        nouns = {m.group(0).lower() for m in _PROP_NOUN_RE.finditer(blob)}
        if _PROP_INTACT_SEALED_RE.search(blob):
            for prev_sid, prev_pids, prev_nouns in opened_events:
                if (p_ids and prev_pids and (p_ids & prev_pids)) or (nouns and prev_nouns and (nouns & prev_nouns)):
                    shared = sorted((p_ids & prev_pids) or (nouns & prev_nouns))
                    warnings.append(
                        f'Prop state monotonicity warning: {sid} depicts an intact/sealed state ({", ".join(shared)}) '
                        f'after {prev_sid} already opened or destroyed it; mark flashback=true or keep prop state consistent.'
                    )
                    prop_violations.append((prev_sid, sid, shared))
                    break
        if _PROP_OPEN_DESTROY_RE.search(blob):
            opened_events.append((sid, p_ids, nouns))

    # 4. Tonal variety (allows gradual lighting progression without forced cold/warm ping-pong)
    contrast_genres = {'short_drama', 'micro_film', 'brand_film', 'narrative', 'ai_comic_drama', 'explainer_mv_trailer'}
    norm_genre = str(genre or '').strip().lower()
    has_cold = False
    has_warm = False
    distinct_lightings = set()
    has_tonal_arc = False
    for s in shot_list:
        lt = str(s.get('lighting') or '').strip().lower()
        if lt:
            distinct_lightings.add(lt)
        if str(s.get('tonal_arc') or '').strip():
            has_tonal_arc = True
        blob = f"{s.get('lighting', '')} {s.get('prompt', '')}"
        if _COLD_TONE_RE.search(blob):
            has_cold = True
        if _WARM_TONE_RE.search(blob):
            has_warm = True
    has_tonal_progression = (has_cold and has_warm) or (
        not strict_contrast and (len(distinct_lightings) >= 2 or has_tonal_arc)
    )
    if len(shot_list) >= 5 and (not norm_genre or norm_genre in contrast_genres) and not has_tonal_progression:
        warnings.append(
            'Tonal variety note: storyboard stays on a single lighting pole across >=5 shots with no lighting '
            'preset progression; confirm the flat palette is an intentional mood choice rather than accidental '
            'monotony (advisory only).'
        )

    # 5. Empirical viral retention metrics (always computed; warnings gated behind viral_gate=True)
    def _shot_blob(s):
        return f"{s.get('act', '')} {s.get('narrative_beat', '')} {s.get('title', '')} {s.get('prompt', '')}"

    def _shot_is_hook(s, blob):
        return (
            bool(str(s.get('dramatic_event') or '').strip())
            or bool(_DRAMATIC_EVENT_RE.search(blob))
            or bool(_INTERPERSONAL_ACTION_RE.search(blob))
            or _has_dialogue(s, blob)
        )

    s0 = shot_list[0]
    s0_blob = _shot_blob(s0)
    starts_black_card_risk = bool(_OPENING_BLACK_CARD_RE.search(s0_blob) and not _TITLE_OVER_MOTION_RE.search(s0_blob))
    mid_black_card_shots = []
    for i, s in enumerate(shot_list):
        if 0 < i < len(shot_list) - 1 and _MID_BLACK_RESET_RE.search(_shot_blob(s)):
            mid_black_card_shots.append(str(s.get('id') or f'shot[{i}]'))

    timed_durs = [
        float(s['duration'])
        for s in shot_list
        if isinstance(s.get('duration'), (int, float)) and not isinstance(s.get('duration'), bool) and float(s['duration']) > 0
    ]
    shot_duration_asl = None
    shot_duration_cv = None
    if timed_durs:
        mean_d = sum(timed_durs) / len(timed_durs)
        var_d = sum((d - mean_d) ** 2 for d in timed_durs) / len(timed_durs)
        shot_duration_asl = round(mean_d, 3)
        shot_duration_cv = round((var_d ** 0.5) / mean_d, 3) if mean_d > 1e-6 else 0.0

    first_dialogue_sec = None
    acc_t = 0.0
    for s in shot_list:
        if _has_dialogue(s, _shot_blob(s)):
            first_dialogue_sec = round(acc_t, 2)
            break
        d = s.get('duration')
        if isinstance(d, (int, float)) and not isinstance(d, bool) and float(d) > 0:
            acc_t += float(d)

    anchor_matches = set()
    for s in shot_list:
        b = f"{_shot_blob(s)} {s.get('dialogue', '')} {s.get('vo', '')}"
        for m in _CONCRETE_NUM_ANCHOR_RE.findall(b):
            anchor_matches.add(m)
        for m in _CONCRETE_PROP_ANCHOR_RE.findall(b):
            anchor_matches.add(m)
    concrete_anchor_count = len(anchor_matches)

    if viral_gate:
        if starts_black_card_risk:
            warnings.append(
                'Viral opening black-card warning: shot 0 opens on a black/fade-in/title card (0.0% of LibTV 30w+ hits open black); '
                'start directly on live dramatic motion and float the title over action.'
            )
        if mid_black_card_shots:
            warnings.append(
                f'Viral mid-film black-reset warning: internal black-card transitions detected in {", ".join(mid_black_card_shots[:5])}; '
                'cut directly on action/sound bridges instead of resetting emotional tension to black.'
            )
        s0_dur = float(s0.get('duration') or 0.0) if isinstance(s0.get('duration'), (int, float)) and not isinstance(s0.get('duration'), bool) else 0.0
        if s0_dur > 4.0 and not _MULTI_SHOT_MARKER_RE.search(s0_blob) and not s0.get('pov_continuous'):
            warnings.append(
                f'Viral opening hook pacing warning: shot 0 lasts {s0_dur:g}s (>4.0s) without internal multi-shot timestamps '
                'or pov_continuous=true; tighten opening cut <=4.0s.'
            )
        early_hook = False
        early_t = 0.0
        for s in shot_list:
            if _shot_is_hook(s, _shot_blob(s)):
                early_hook = True
                break
            d = float(s.get('duration') or 0.0) if isinstance(s.get('duration'), (int, float)) and not isinstance(s.get('duration'), bool) else 0.0
            early_t += d
            if early_t >= 5.0:
                break
        if not early_hook:
            warnings.append(
                'Viral opening hook pacing warning: no conflict, dialogue, or physical action hook appears within the first 5.0s.'
            )
        if (first_dialogue_sec is None or first_dialogue_sec > 5.0) and not s0.get('visual_cold_open'):
            warnings.append(
                f'Viral opening hook pacing warning: first dialogue/VO arrives at {first_dialogue_sec}s (>5.0s) without visual_cold_open=true; '
                'front-load an opening line within 0–5s (LibTV 30w+ median: 0.19s).'
            )
        if len(timed_durs) >= 4 and shot_duration_cv is not None:
            multi_cnt = sum(1 for s in shot_list if _MULTI_SHOT_MARKER_RE.search(_shot_blob(s)))
            if shot_duration_cv < 0.35 or (shot_duration_asl is not None and shot_duration_asl > 6.0 and multi_cnt < (len(shot_list) / 2.0)):
                warnings.append(
                    f'Viral rhythm monotony warning: storyboard ASL={shot_duration_asl}s, CV={shot_duration_cv} '
                    '(aim for varied durations CV>=0.35 in board / >=0.72 in final cut and ASL<=6.0s unless multi-shot timestamps split each clip).'
                )
        if len(shot_list) >= 4 and concrete_anchor_count == 0:
            warnings.append(
                'Viral concrete-anchor warning: zero specific numeric, deadline, or documentary prop anchors found across >=4 shots; '
                'ground abstract emotion in concrete stakes (e.g. "四个月阳寿", "三百二十块", "血指印典契").'
            )

    return {
        'status': 'attention' if warnings else 'passed',
        'warnings': warnings,
        'metrics': {
            'total_shots': len(shot_list),
            'hook_window_sec': round(acc_sec, 2) if has_durs else None,
            'has_opening_hook': has_opening_hook,
            'ambient_shots': len(ambient_ids),
            'ambient_ratio': round(ambient_ratio, 3),
            'prop_violations': len(prop_violations),
            'has_cold_tone': has_cold,
            'has_warm_tone': has_warm,
            'distinct_lightings': len(distinct_lightings),
            'has_tonal_progression': has_tonal_progression,
            'starts_black_card_risk': starts_black_card_risk,
            'mid_black_card_shots': mid_black_card_shots,
            'shot_duration_asl': shot_duration_asl,
            'shot_duration_cv': shot_duration_cv,
            'first_dialogue_sec': first_dialogue_sec,
            'concrete_anchor_count': concrete_anchor_count,
        },
    }


# --- Three-brain pre-production triad gate (Screenwriter x Director x Editor paper-edit) ---
_SCALE_ALIAS_MAP = {
    'ecu': 'ecu', 'extreme_closeup': 'ecu', 'extreme_close_up': 'ecu',
    'cu': 'cu', 'closeup': 'cu', 'close_up': 'cu',
    'mcu': 'mcu', 'medium_closeup': 'mcu', 'medium_close_up': 'mcu',
    'ms': 'ms', 'medium': 'ms', 'medium_shot': 'ms',
    'mls': 'mls', 'medium_long': 'mls', 'medium_long_shot': 'mls',
    'ws': 'ws', 'wide': 'ws', 'wide_shot': 'ws', 'ls': 'ws', 'long': 'ws', 'long_shot': 'ws',
    'ews': 'ews', 'extreme_wide': 'ews', 'extreme_wide_shot': 'ews',
}
_SCALE_INFER_PATTERNS = (
    ('ecu', re.compile(r'(大特写|极端特写|\bextreme\s+close[- ]?up\b|\becu\b)', re.I)),
    ('cu', re.compile(r'(特写|\bclose[- ]?up\b|\bcu\b)', re.I)),
    ('mcu', re.compile(r'(中近景|近景|\bmedium\s+close[- ]?up\b|\bmcu\b)', re.I)),
    ('ms', re.compile(r'(中景|\bmedium\s+shot\b|\bms\b)', re.I)),
    ('mls', re.compile(r'(中远景|中全景|\bmedium\s+long\b|\bmls\b)', re.I)),
    ('ews', re.compile(r'(大远景|大全景|\bextreme\s+wide\b|\bews\b)', re.I)),
    ('ws', re.compile(r'(全景|远景|\bwide\s+shot\b|\blong\s+shot\b)', re.I)),
)
_BRIDGE_CUE_RE = re.compile(
    r'(J-?cut|L-?cut|声音先入|声桥|动作匹配|图形匹配|匹配切|遮挡转场|硬切转场|音桥|无缝衔接|match\s+cut|sound\s+bridge)',
    re.I,
)
_DELIBERATE_CUT_RE = re.compile(r'(match_?cut|jump_?cut|montage|匹配切|跳切|蒙太奇)', re.I)
_BREATH_SILENCE_RE = re.compile(r'(静默|留白|停顿|真空|呼吸|silence|valley|breathe|hold)', re.I)
_AUDIO_BRIDGE_TEXT_RE = re.compile(r'(J-?cut|L-?cut|声音先入|声桥|音桥|跨切)', re.I)


def _extract_shot_scale(shot):
    raw_scale = str(shot.get('scale') or '').strip().lower()
    if raw_scale:
        if raw_scale in _SCALE_ALIAS_MAP:
            return _SCALE_ALIAS_MAP[raw_scale]
        return raw_scale
    blob = f"{shot.get('shot_size', '')} {shot.get('prompt', '')}"
    for code, rx in _SCALE_INFER_PATTERNS:
        if rx.search(blob):
            return code
    return None


def _is_valid_pos_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and float(v) > 0


def audit_triad_storyboard(shots, *, genre=None, workflow_mode=None, viral_gate=False, board_meta=None, base_dir=None):
    """Run pre-shoot Screenwriter + Director + Editor (paper-edit) triad audit on storyboard shots."""
    import production_preflight
    raw_shot_list = [s for s in (shots or []) if isinstance(s, dict)]
    shot_list, _ = production_preflight.active_rows(raw_shot_list, board_meta)
    preflight_res = production_preflight.check(raw_shot_list, board_meta, base_dir=base_dir)
    if not shot_list:
        empty_sec = {'status': 'passed', 'warnings': []}
        pf_pub = production_preflight.public_summary(preflight_res)
        pf_warns = list(pf_pub['warnings'])
        return {
            'status': 'attention' if pf_warns else 'passed',
            'warnings': pf_warns,
            'screenwriter': empty_sec,
            'director': empty_sec,
            'editor_paper_edit': empty_sec,
            'production_preflight': pf_pub,
            'metrics': {
                'total_shots': 0,
                'total_planned_sec': 0.0,
                'paper_asl': None,
                'paper_cv': None,
                'cuts_first_10s': 0,
                'state_change_ratio': 0.0,
                'distinct_scales': 0,
                'connected_cuts': 0,
                'total_cuts': 0,
                'has_premise_contrast': False,
                'short_insert_shots': 0,
            },
        }

    # --- 1. Screenwriter Brain ---
    narr = audit_storyboard_narrative(shot_list, genre=genre, viral_gate=viral_gate)
    sw_warnings = [f'[Screenwriter] {w}' for w in narr['warnings']]

    change_count = 0
    emotion_vals = []
    dialogue_shot_count = 0
    for i, s in enumerate(shot_list):
        sid = str(s.get('id') or f'shot[{i}]')
        dlg = f"{s.get('dialogue', '')} {s.get('vo', '')}".strip()
        blob = f"{s.get('act', '')} {s.get('narrative_beat', '')} {s.get('prompt', '')}"
        has_dlg = bool(dlg) or bool(_DIALOGUE_CUE_RE.search(blob))
        if has_dlg:
            dialogue_shot_count += 1
        has_explicit_change = any(
            bool(str(s.get(k) or '').strip())
            for k in ('beat_change', 'state_after', 'delete_loss', 'dramatic_event', 'narrative_beat')
        )
        has_action_change = bool(_INTERPERSONAL_ACTION_RE.search(blob)) or bool(_DRAMATIC_EVENT_RE.search(blob))
        if has_explicit_change or has_action_change or has_dlg:
            change_count += 1

        ev = s.get('emotion_level')
        if isinstance(ev, (int, float)) and not isinstance(ev, bool):
            emotion_vals.append(float(ev))

    sw_warnings.extend(preflight_res['speech_budget']['warnings'])
    sw_warnings = list(dict.fromkeys(sw_warnings))

    state_change_ratio = round(change_count / len(shot_list), 3)
    if len(shot_list) >= 4 and state_change_ratio < 0.50:
        sw_warnings.append(
            f'[Screenwriter] Flat narrative-ledger warning: only {change_count}/{len(shot_list)} shots '
            f'({int(round(state_change_ratio * 100))}%) declare beat_change/state_after/delete_loss or visible action/dialogue.'
        )
    if len(emotion_vals) >= 4:
        max_ev = max(emotion_vals)
        span_ev = max_ev - min(emotion_vals)
        if (max_ev > 1.0 and span_ev < 2.0) or (max_ev <= 1.0 and span_ev < 0.2):
            sw_warnings.append(
                f'[Screenwriter] Flat emotion-curve warning: emotion_level span is only {span_ev:.2f} '
                f'across {len(emotion_vals)} shots; add tension/valley contrast before shooting.'
            )

    meta = board_meta if isinstance(board_meta, dict) else {}
    has_premise_contrast = (
        any(bool(str(meta.get(k) or '').strip()) for k in ('premise_contrast', 'hook_irony', 'creative_twist', 'logline_contrast'))
        or any(bool(str(s.get(k) or '').strip()) for s in shot_list for k in ('contrast_hook', 'twist', 'irony', 'reversal'))
        or any(
            _PREMISE_CONTRAST_RE.search(
                f"{s.get('act', '')} {s.get('narrative_beat', '')} {s.get('beat_change', '')} {s.get('title', '')} {s.get('prompt', '')}"
            )
            for s in shot_list
        )
    )
    norm_genre_triad = str(genre or '').strip().lower()
    if (
        len(shot_list) >= 4
        and norm_genre_triad in ('', 'short_drama', 'ai_comic_drama', 'theatrical_anime', 'explainer_mv_trailer', 'corporate_promo')
        and not has_premise_contrast
    ):
        sw_warnings.append(
            '[Screenwriter] Premise-contrast warning: storyboard shows no declared premise_contrast / hook_irony '
            'or visible reversal/contrast beat across >=4 shots; verify the story has an unexpected contrast or '
            'emotional hook rather than a flat textbook sequence.'
        )

    # --- 2. Director Brain ---
    dir_warnings = []
    scales = [_extract_shot_scale(s) for s in shot_list]
    run_scale = None
    run_ids = []

    def _flush_run():
        if run_scale is not None and len(run_ids) >= 3:
            dir_warnings.append(
                f'[Director] Shot-scale monotony warning ({", ".join(run_ids)}): >=3 consecutive shots '
                f'locked on "{run_scale}"; vary shot size (CU/MS/WS/OTS) to avoid static talking-head monotony.'
            )

    for i, s in enumerate(shot_list):
        sid = str(s.get('id') or f'shot[{i}]')
        if s.get('montage') or s.get('pov_continuous'):
            _flush_run()
            run_scale = None
            run_ids = []
            continue
        sc = scales[i]
        if sc is not None and sc == run_scale:
            run_ids.append(sid)
        else:
            _flush_run()
            run_scale = sc
            run_ids = [sid] if sc is not None else []
    _flush_run()

    for i in range(1, len(shot_list)):
        prev_s, cur_s = shot_list[i - 1], shot_list[i]
        prev_scene = str(prev_s.get('scene_id') or '').strip()
        cur_scene = str(cur_s.get('scene_id') or '').strip()
        if not prev_scene or prev_scene != cur_scene:
            continue
        if scales[i - 1] is None or scales[i - 1] != scales[i]:
            continue
        prev_ang = str(prev_s.get('camera_angle') or prev_s.get('camera_axis') or '').strip().lower()
        cur_ang = str(cur_s.get('camera_angle') or cur_s.get('camera_axis') or '').strip().lower()
        prev_mov = str(prev_s.get('camera_move') or '').strip().lower()
        cur_mov = str(cur_s.get('camera_move') or '').strip().lower()
        intent_blob = (
            f"{cur_s.get('cut_motivation', '')} {cur_s.get('entry_bridge', '')} "
            f"{prev_s.get('cut_motivation', '')} {prev_s.get('entry_bridge', '')}"
        )
        if prev_ang == cur_ang and prev_mov == cur_mov and not _DELIBERATE_CUT_RE.search(intent_blob):
            prev_id = str(prev_s.get('id') or f'shot[{i - 1}]')
            cur_id = str(cur_s.get('id') or f'shot[{i}]')
            dir_warnings.append(
                f'[Director] 30-degree jump-cut warning ({prev_id} -> {cur_id}): adjacent same-scene shots share '
                f'scale "{scales[i]}" without angle/axis/move change or deliberate match/jump motivation.'
            )

    non_none_scales = [sc for sc in scales if sc is not None]
    distinct_scales = len(set(non_none_scales))
    if len(shot_list) >= 5 and len(non_none_scales) >= 4 and distinct_scales <= 1:
        dir_warnings.append(
            f'[Director] Visual-variety warning: all {len(non_none_scales)} labeled shots stay on one scale '
            f'("{non_none_scales[0]}"); diversify framing before generating video.'
        )

    # Top-down / multi-angle blocking breakout check per scene
    meta_has_multiview = bool(meta.get('top_down_plan') or meta.get('multi_angle_plates'))
    scene_groups = {}
    for s in shot_list:
        if s.get('montage'):
            continue
        sc_id = str(s.get('scene_id') or '').strip()
        if sc_id:
            scene_groups.setdefault(sc_id, []).append(s)
    for sc_id, sc_shots in scene_groups.items():
        if len(sc_shots) < 3:
            continue
        sc_has_multiview = meta_has_multiview or any(
            bool(s.get(k)) for s in sc_shots for k in ('top_down_plan', 'angle_plate', 'multi_angle_grid')
        )
        distinct_angles = {
            str(s.get('camera_angle') or s.get('camera_axis') or '').strip().lower()
            for s in sc_shots
            if str(s.get('camera_angle') or s.get('camera_axis') or '').strip()
        }
        distinct_env_refs = set()
        for s in sc_shots:
            for r in (s.get('refs') or []):
                rp, _ = _parse_ref_entry(r)
                if rp and re.search(r'(?:^|[\\/])(?:env|scene)_', rp, re.IGNORECASE):
                    distinct_env_refs.add(rp.lower())
        if not sc_has_multiview and len(distinct_angles) <= 1 and len(distinct_env_refs) <= 1:
            dir_warnings.append(
                f'[Director] Single-angle blocking lock warning (scene "{sc_id}", {len(sc_shots)} shots): '
                '>=3 same-scene shots share <=1 camera angle/empty plate without top_down_plan or multi-angle '
                'breakdown; prepare a top-down layout + 3x3/multi-angle plates (2–3 env angles) to break stationary tripod staging.'
            )

    # --- 3. Editor Paper-Edit Brain ---
    ed_warnings = []
    timed_durs = [float(s['duration']) for s in shot_list if _is_valid_pos_num(s.get('duration'))]
    total_planned_sec = round(sum(timed_durs), 2) if timed_durs else 0.0
    paper_asl = None
    paper_cv = None
    if timed_durs:
        mean_d = sum(timed_durs) / len(timed_durs)
        var_d = sum((d - mean_d) ** 2 for d in timed_durs) / len(timed_durs)
        paper_asl = round(mean_d, 3)
        paper_cv = round((var_d ** 0.5) / mean_d, 3) if mean_d > 1e-6 else 0.0

    cuts_first_10s = 0
    acc_t = 0.0
    for i in range(len(shot_list) - 1):
        d = float(shot_list[i]['duration']) if _is_valid_pos_num(shot_list[i].get('duration')) else 0.0
        acc_t += d
        if 0.0 < acc_t < 10.0:
            cuts_first_10s += 1

    multi_cnt = sum(1 for s in shot_list if _MULTI_SHOT_MARKER_RE.search(str(s.get('prompt') or '')))
    if len(timed_durs) >= 4 and paper_cv is not None and paper_cv < 0.25 and multi_cnt < (len(shot_list) / 2.0):
        ed_warnings.append(
            f'[Editor] Paper-edit rhythm monotony warning: planned ASL={paper_asl}s, CV={paper_cv} (<0.25); '
            'mix quick impact cuts with sustained holds before generating video.'
        )

    total_cuts = max(0, len(shot_list) - 1)
    connected_cuts = 0
    for i in range(1, len(shot_list)):
        prev_s, cur_s = shot_list[i - 1], shot_list[i]
        has_link = any(
            bool(str(cur_s.get(k) or '').strip())
            for k in ('cut_motivation', 'entry_bridge', 'audio_bridge', 'transition_in')
        ) or any(
            bool(str(prev_s.get(k) or '').strip())
            for k in ('transition_out', 'exit_trigger')
        ) or bool(_BRIDGE_CUE_RE.search(f"{prev_s.get('prompt', '')} {cur_s.get('prompt', '')}"))
        if has_link:
            connected_cuts += 1

    if len(shot_list) >= 4 and connected_cuts == 0:
        ed_warnings.append(
            f'[Editor] Missing cut-motivation design warning: 0/{total_cuts} transitions declare '
            'cut_motivation / entry_bridge / audio_bridge (or action/match/J-L bridge cues); design cuts before shooting.'
        )

    has_good_handles = False
    has_audio_bridge = False
    for i, s in enumerate(shot_list):
        sid = str(s.get('id') or f'shot[{i}]')
        hs = s.get('handles_sec')
        if isinstance(hs, (int, float)) and not isinstance(hs, bool):
            if 0.0 <= float(hs) < 0.5:
                ed_warnings.append(
                    f'[Editor] Insufficient trim handles warning ({sid}): handles_sec={float(hs):g}s (<0.5s); '
                    'leave >=0.5–1.0s extra AI head/tail margin for clean trims and J/L-cut overlaps.'
                )
            elif float(hs) >= 0.5:
                has_good_handles = True
        if str(s.get('audio_bridge') or '').strip() or _AUDIO_BRIDGE_TEXT_RE.search(str(s.get('prompt') or '')):
            has_audio_bridge = True

    if len(shot_list) >= 4 and dialogue_shot_count >= 2 and not has_audio_bridge and not has_good_handles:
        ed_warnings.append(
            '[Editor] J/L-cut & handles advisory: dialogue storyboard has 0 shots declaring '
            'audio_bridge (j_cut/l_cut) or handles_sec (>=0.5s); reserve trim margin for overlapping speech bridges.'
        )

    if (
        len(timed_durs) >= 6
        and total_planned_sec >= 25.0
        and all(d < 2.5 for d in timed_durs)
        and not any(_BREATH_SILENCE_RE.search(f"{s.get('beat_change', '')} {s.get('prompt', '')}") for s in shot_list)
    ):
        ed_warnings.append(
            f'[Editor] Missing breathing beat warning: all {len(timed_durs)} shots across {total_planned_sec:g}s '
            'are <2.5s with no silence/hold beat reserved; plant at least one emotional valley or pause.'
        )

    if str(genre or '').strip().lower() == 'theatrical_anime':
        if len(timed_durs) >= 5 and paper_cv is not None and paper_cv < 1.10:
            ed_warnings.append(
                f'[Editor] Theatrical anime bipolar rhythm warning: planned CV={paper_cv:.2f} (<1.10); '
                'contrast quiet_drama holds (6–9s) against action_burst cuts (1.2–2.2s).'
            )
        if len(shot_list) >= 4 and not has_audio_bridge:
            ed_warnings.append(
                '[Editor] Theatrical J/L-cut advisory: declare audio_bridge (j_cut -350~-425ms / l_cut +288~+425ms) '
                'on dramatic scene cuts (~85% of theatrical anime cuts stagger sound and picture).'
            )

    short_insert_shots = sum(1 for d in timed_durs if d <= 5.0)
    if len(timed_durs) >= 4 and all(d >= 8.0 for d in timed_durs) and multi_cnt < (len(shot_list) / 2.0):
        ed_warnings.append(
            f'[Editor] Missing short/micro-insert beats warning: all {len(timed_durs)} timed shots are >=8.0s '
            'with zero 3–5s micro-insert/detail bridge shots (and <50% multi-shot timestamps); mix 3–5s '
            'close-up/frame-extracted micro-inserts + Draft-first probes & targeted single-shot reshoots instead '
            'of betting everything on monolithic long takes.'
        )

    dir_warnings.extend(preflight_res['director_warnings'])
    dir_warnings = list(dict.fromkeys(dir_warnings))
    all_warnings = list(dict.fromkeys(sw_warnings + dir_warnings + ed_warnings + preflight_res['warnings']))
    return {
        'status': 'attention' if all_warnings else 'passed',
        'warnings': all_warnings,
        'screenwriter': {'status': 'attention' if sw_warnings else 'passed', 'warnings': sw_warnings},
        'director': {'status': 'attention' if dir_warnings else 'passed', 'warnings': dir_warnings},
        'editor_paper_edit': {'status': 'attention' if ed_warnings else 'passed', 'warnings': ed_warnings},
        'production_preflight': production_preflight.public_summary(preflight_res),
        'metrics': {
            'total_shots': len(shot_list),
            'total_planned_sec': total_planned_sec,
            'paper_asl': paper_asl,
            'paper_cv': paper_cv,
            'cuts_first_10s': cuts_first_10s,
            'state_change_ratio': state_change_ratio,
            'distinct_scales': distinct_scales,
            'connected_cuts': connected_cuts,
            'total_cuts': total_cuts,
            'has_premise_contrast': has_premise_contrast,
            'short_insert_shots': short_insert_shots,
        },
    }


def _parse_ref_entry(ref):
    if isinstance(ref, dict):
        return str(ref.get('path') or ref.get('file') or '').strip(), str(ref.get('role') or '').strip().lower()
    return str(ref or '').strip(), ''
    if isinstance(ref, dict):
        return str(ref.get('path') or ref.get('file') or '').strip(), str(ref.get('role') or '').strip().lower()
    return str(ref or '').strip(), ''


def lint_reference_assets(
    prompt,
    refs=None,
    *,
    ref_strategy=None,
    has_initial_frame=False,
    is_video=False,
    model=None,
    back_to_front_reveal=False,
):
    """Enforce clean reference-asset routing: no composite turnarounds, no keyframe+portrait collisions, no studio-light bleed."""
    text = str(prompt or '').strip()
    norm_model = str(model or '').strip().lower()
    video_mode = bool(is_video or norm_model in VIDEO_MODEL_IDS)
    ref_list = list(refs or [])
    if not video_mode or (not ref_list and not has_initial_frame):
        return []

    warnings = []
    parsed = [_parse_ref_entry(r) for r in ref_list]
    parsed = [(p, role) for p, role in parsed if p or role]

    # Gate A: composite turnaround / contact sheets fed straight into video generation
    # Model-tiered per 2026-12 340-canvas empirical study:
    #   - Storyboard grids (九宫格/四宫格/contact_sheet) always warn (must split or isolate).
    #   - Character multi-view sheets are accepted on Seedance/HappyWan/MAGI mixed2video ONLY with non-inheritance guard.
    #   - Veo/Omni/Kling/I2V (keyframe_anchored or has_initial_frame) always warn and require sliced single views.
    composite_hits = [p for p, _ in parsed if p and _TURNAROUND_SHEET_RE.search(p)]
    if composite_hits:
        grid_hits = [p for p in composite_hits if _STORYBOARD_GRID_ONLY_RE.search(p)]
        char_sheet_hits = [p for p in composite_hits if not _STORYBOARD_GRID_ONLY_RE.search(p)]
        sheet_capable = (
            norm_model.startswith(_MULTIVIEW_SHEET_CAPABLE_PREFIXES)
            and not has_initial_frame
            and str(ref_strategy or '').strip().lower() != 'keyframe_anchored'
        )
        if grid_hits or (char_sheet_hits and not sheet_capable):
            bad_hits = (grid_hits or char_sheet_hits)[:2]
            warnings.append(
                f'Composite turnaround-sheet warning ({", ".join(bad_hits)}): never feed multi-angle grids/sheets '
                'straight into this model/mode (Veo/Omni/Kling/I2V or storyboard grids cause cloned twins or split outfits); '
                'slice into clean single-view files (e.g. ref_char_front.png, ref_char_3q.png).'
            )
        elif char_sheet_hits and not _BOARD_NO_LEAK_GUARD_RE.search(text):
            warnings.append(
                f'Composite turnaround-sheet warning ({", ".join(char_sheet_hits[:2])}): Seedance/HappyWan mixed-reference '
                'accepts character multi-view sheets (prefer headless full-body + HQ face layout), but you must explicitly '
                'state that split borders, gray studio backdrop, and flat lighting are not inherited.'
            )

    # Gate B: dirty mix of character-bearing keyframe + same-character portrait ref
    has_keyframe = bool(has_initial_frame) or any(
        role == 'keyframe' or (not role and p and _KEYFRAME_REF_RE.search(p))
        for p, role in parsed
    )
    has_char_portrait = any(
        role == 'character_view' or (not role and p and _CHAR_PORTRAIT_REF_RE.search(p) and not _TURNAROUND_SHEET_RE.search(p))
        for p, role in parsed
    )
    if has_keyframe and has_char_portrait and not back_to_front_reveal:
        warnings.append(
            'Reference role collision warning (keyframe + character portrait): mixing a character-bearing keyframe '
            'with a portrait ref causes conflicting watches/outfits/poses. Choose one route: '
            '(A) asset_modular (sliced single-view character + empty env_* plate + prop_* plate) or '
            '(B) keyframe_anchored (single composited keyframe only; set back_to_front_reveal=true solely for back-to-front turns).'
        )

    # Gate C: neutral studio turnaround ref dropped into backlit/low-key scene without lighting-decouple instruction
    has_studio_ref = any(
        p and _STUDIO_FLAT_REF_RE.search(p) and 'cinema' not in p.lower()
        for p, _ in parsed
    )
    if has_studio_ref and text and _DRAMATIC_LIGHT_CUE_RE.search(text) and not _ENV_LIGHT_INHERIT_RE.search(text):
        warnings.append(
            'Studio-flat turnaround lighting bleed warning: neutral studio ref paired with dramatic/backlit scene '
            'without lighting handoff; explicitly instruct the model that subjects inherit environmental illumination '
            'and shadows from the scene plate and discard flat studio reference lighting.'
        )
    return warnings


def lint_camera_motion_prompt(prompt, *, model=None, is_video=False, strict_camera=False):
    """Check multi-axis camera conflicts, high-risk AI camera tricks, rig-noun leaks, and missing camera anchors."""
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
    warnings.extend(lint_camera_gear_leakage(text, is_video=video_mode, model=model))
    warnings.extend(lint_pov_camera_paradox(text, is_video=video_mode, model=model))
    warnings.extend(lint_video_grain_bake(text, is_video=video_mode, model=model))
    if strict_camera and video_mode and not _ANY_CAMERA_ANCHOR_RE.search(text):
        warnings.append(
            'Missing camera anchor warning: declare an explicit camera movement or fixed/static lock '
            '(e.g. slow dolly in / locked-off static frame) so the generator does not invent random drift.'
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


def lint_lighting_consistency(prompt, *, medium=None):
    """Warn on live-action lighting/filter contradictions (flat studio vs dramatic cinema, heavy crushed dark vs airy Eterna)."""
    text = str(prompt or '').strip()
    if not text:
        return []
    norm_med = str(medium or '').strip().lower()
    if norm_med and norm_med != 'live_action':
        return []
    warnings = []
    if _FLAT_STUDIO_LIGHT_RE.search(text) and _DRAMATIC_CINEMA_LIGHT_RE.search(text):
        warnings.append(
            'Lighting contradiction warning: flat studio/gray-wall cues conflict with dramatic cinema '
            'backlight/silhouette cues; remove flat-fill terms or keep studio turnaround refs separate from look frames.'
        )
    if _HEAVY_WESTERN_CONTRAST_RE.search(text) and _AIRY_JP_ETERNA_RE.search(text):
        warnings.append(
            'Lighting contrast contradiction warning: heavy crushed blacks / teal-orange conflict with airy '
            'Fujifilm Eterna / White Mist lifted-shadow aesthetics; choose one coherent film stock & shadow curve.'
        )
    return warnings


# --- Empirical LibTV 340-canvas / 413-reroll-diff hygiene rules (2026-12-20) ---
_DANGLING_REF_PHRASE_RE = re.compile(
    r'(?:(?:环境|角色|服装|动作|风格|造型|道具)?(?:严格)?参考[ \t]+(?:[，,。；;\n]|中(?:的|之))|'
    r'(?:^|[，。；;\n]\s*)用于[^，。；;\n]{1,14}的外貌(?:[，,。；;\n]|$)|\{\{\s*\}\})',
)
_SLOT_INDEX_RE = re.compile(
    r'(?:\{\{(?:Mixed|Image|Portrait|Element)\s+(\d+)\}\}|'
    r'@(?:Image|图片|图)\s*(\d+)|'
    r'(?<![\u4e00-\u9fffA-Za-z0-9_])(?:图片|参考图)\s*(\d+))',
    re.IGNORECASE,
)
_NO_BGM_BAN_RE = re.compile(
    r'(?:无\s*BGM|不要\s*BGM|禁\s*BGM|无背景音乐|不要背景音乐|禁止背景音乐|'
    r'无配乐|不要配乐|纯现场音|纯同期声|no\s+bgm|no\s+background\s+music|no\s+music\b)',
    re.IGNORECASE,
)
_AFFIRMATIVE_MUSIC_CUE_RE = re.compile(
    r'(鼓点|管弦乐|弦乐渐强|民谣感|背景音乐渐强|配乐渐强|BGM\s*渐强|BGM\s*响起|配乐响起|'
    r'music\s+swells|upbeat\s+music|orchestral\s+score|drum\s+beat\s+stops)',
    re.IGNORECASE,
)
_MUSIC_NEG_PREFIX_RE = re.compile(r'(?:无|没有|不要|禁|禁止|去除|剥离|取消|非|no\s+|without\s+)\s*$', re.IGNORECASE)
_REF_BOARD_HINT_RE = re.compile(
    r'(九宫格|四宫格|六宫格|十二宫格|三栏|分镜网格|剪影比例|身高剪影|红线箭头|标注箭头|'
    r'storyboard[_\-\s]*grid|grid[_\-\s]*board|height[_\-\s]*sheet|silhouette[_\-\s]*sheet|annotated)',
    re.IGNORECASE,
)
_BOARD_NO_LEAK_GUARD_RE = re.compile(
    r'(?:不继承|不出现|不保留|不要出现|严禁出现|去掉|去除|仅作参考|仅参考|只参考|reference\s+only|'
    r'no\s+grid|no\s+border|no\s+borders|no\s+gray\s+background|no\s+split\s+screen)',
    re.IGNORECASE,
)


def lint_dangling_ref_slots(prompt, refs=None):
    """Warn on orphaned reference phrases left after deleting inputs or out-of-bounds {{Mixed N}}/@ImageN indices."""
    text = str(prompt or '').strip()
    if not text:
        return []
    warnings = []
    dangling = _DANGLING_REF_PHRASE_RE.findall(text)
    if dangling:
        sample = dangling[0].strip()[:24]
        warnings.append(
            f'Dangling reference phrase warning ({sample!r}): prompt retains orphaned wording left after '
            'removing or reordering attached inputs; remove dead reference clauses or reconnect the asset.'
        )
    ref_count = len([r for r in (refs or []) if str(r or '').strip()])
    if ref_count > 0:
        bad_indices = []
        for m in _SLOT_INDEX_RE.finditer(text):
            idx_val = int(m.group(1) or m.group(2) or m.group(3))
            if idx_val > ref_count:
                bad_indices.append(f'{m.group(0)}>{ref_count}')
        if bad_indices:
            warnings.append(
                f'Reference slot out-of-bounds warning ({", ".join(sorted(set(bad_indices))[:4])}): '
                f'only {ref_count} ref(s) attached; reindex placeholders to match actual input slots.'
            )
    return warnings


def lint_audio_bgm_conflict(prompt, *, is_video=False, model=None):
    """Warn when a video prompt forbids BGM/music while also requesting drum beats, score swells, or upbeat music."""
    text = str(prompt or '').strip()
    norm_model = str(model or '').strip().lower()
    if not text or not (is_video or norm_model in VIDEO_MODEL_IDS):
        return []
    if not _NO_BGM_BAN_RE.search(text):
        return []
    conflicts = []
    for m in _AFFIRMATIVE_MUSIC_CUE_RE.finditer(text):
        prefix = text[max(0, m.start() - 10):m.start()]
        if _MUSIC_NEG_PREFIX_RE.search(prefix):
            continue
        conflicts.append(m.group(0))
    if conflicts:
        return [(
            f'BGM directive conflict warning ({", ".join(dict.fromkeys(conflicts[:3]))}): '
            'prompt bans BGM/music while also calling for musical cues; replace musical terms with pure '
            'diegetic Foley (e.g. "风声骤停" instead of "鼓点骤停") or remove the no-BGM ban.'
        )]
    return []


def lint_reference_board_leak(prompt, refs=None, *, is_video=False, model=None):
    """Warn when a multi-panel grid/silhouette/annotated ref lacks explicit non-inheritance guard wording."""
    text = str(prompt or '').strip()
    norm_model = str(model or '').strip().lower()
    if not text or not (is_video or norm_model in VIDEO_MODEL_IDS):
        return []
    ref_blob = ' '.join(str(r or '') for r in (refs or []))
    if not _REF_BOARD_HINT_RE.search(text + ' ' + ref_blob):
        return []
    if _BOARD_NO_LEAK_GUARD_RE.search(text):
        return []
    return [(
        'Reference-board leak warning: multi-panel grid, silhouette height chart, or annotated arrow '
        'reference detected without a non-inheritance guard; split single views first or state explicitly '
        'that borders, gray backdrops, grid lines, and annotation marks are excluded from the final shot.'
    )]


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

    if norm_model in ('midjourney', 'mj', 'niji', 'niji6', 'niji7', 'niji8'):
        stripped_mj = re.sub(r'--no\s+[^-][^-\n]*?(?=\s--|$)', '', text, flags=re.IGNORECASE)
        if (
            re.search(
                r'(?:严禁|禁止|绝不|绝无|别画|勿画|不要|\bwithout\b|\bavoid\b|\bnever\b|\bdo\s+not\b|\bno\s+(?:text|watermark|subtitles?|people|crowd|border|frame|blur|cgi|3d)\b)',
                stripped_mj,
                re.IGNORECASE,
            )
            or _INLINE_NOT_BAN_RE.search(stripped_mj)
            or _NEG_BLOCK_LEAK_RE.search(stripped_mj)
        ):
            warnings.append(
                'Midjourney negative-clause warning: avoid prose negative words (without/avoid/不要/严禁) '
                'inside the main prompt; move exclusions into --no <item>.'
            )
        if len(re.findall(r'[\u4e00-\u9fff]', text)) > 120:
            warnings.append(
                'Midjourney prompt-language/length warning: long Chinese narrative paragraphs dilute '
                'Midjourney token weights; condense into front-loaded English visual phrases + --ar/--raw/--sref/--oref flags.'
            )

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


_COMBAT_CUE_RE = re.compile(
    r'(打斗|对打|搏杀|格斗|过招|缠斗|劈砍|扫堂|对砍|武打|动作戏|夺刀|拳脚|'
    r'\bmartial arts\b|\bsword fight\b|\bcombat\b|\bfight scene\b|\bbrawl\b)',
    re.IGNORECASE,
)
_ACTION_SPEED_ANCHOR_RE = re.compile(
    r'(1\s*[x×]|原速|极速|真实速率|real-?time|刻意升格|艺术慢动作|intentional slow)',
    re.IGNORECASE,
)
_SLOWMO_TRIGGER_RE = re.compile(
    r'(爆散|飞溅|碎屑|水雾|火星四溅|慢动作|慢放|升格|slow[\s-]?motion|bullet[\s-]?time)',
    re.IGNORECASE,
)
_MULTI_ZONE_TRAVEL_RE = re.compile(
    r'(柜台|茶架|窄道|双柱|走廊|楼梯|后堂|门廊|战区|跨区|穿行|撞进|一路逼入|'
    r'\bhallway\b|\bcorridor\b|\bcounter\b|across the room|multi-zone)',
    re.IGNORECASE,
)
_KINETIC_CAMERA_RE = re.compile(
    r'(手持|贴身|贴背|过肩|前景遮挡|过柱|低角广角|急甩|震镜|第三名拳手|'
    r'\bhandheld\b|over-the-shoulder|foreground wipe|whip[\s-]?pan|camera shake|tight tracking)',
    re.IGNORECASE,
)
_COMBAT_SEG_RE = re.compile(
    r'(?:\[\d{1,2}:\d{2}|(?:^|[。\n；;])\s*\d+(?:\.\d+)?\s*[-–至]\s*\d+(?:\.\d+)?\s*[s秒])'
)
_COMBAT_PHYSICS_LOCK_RE = re.compile(
    r'(连续攻防|不轮流|非轮流|不摆姿势|不重复|不可[^\n，。]{0,10}打飞|重心|失衡|卸力|不复位|只增不减|'
    r'伤势|持续影响|第一拳[^\n，。]{0,8}一秒|开场[^\n，。]{0,8}一秒|生理左手|生理右手|'
    r'武器[^\n，。]{0,8}锁定|速度装置|动态拖影|甩镜模糊|'
    r'continuous\s+exchange|no\s+turn-taking|persistent\s+damage|weapon\s+hand\s+lock|weight-grounded)',
    re.IGNORECASE,
)
_SPATIAL_COORD_RE = re.compile(
    r'(空间基准|LOCATION\s*MAP|东西南北|画左|画右|画面左|画面右|左侧|右侧|中央|距[^\n，。]{0,6}米|'
    r'位置参考|座位|方位|朝东|朝西|朝南|朝北|战区|层空间|镜头换向只改|'
    r'left\s+side|right\s+side|spatial\s+map|compass|meters?\s+away)',
    re.IGNORECASE,
)
_TRANSFERRABLE_PROP_RE = re.compile(
    r'(油瓶|酒坛|茶杯|酒杯|茶壶|瓶子|玻璃瓶|重剑|巨盾|长刀|短刀|绣春刀|转轮枪|手枪|工具箱|箱子|'
    r'信封|典契|契书|磁带|手机|灯笼|油灯|手杖|陶碗|瓷杯|'
    r'\bbottle\b|\bsword\b|\bgun\b|\bshield\b|\btoolbox\b|\bletter\b|\bphone\b|\blantern\b)',
    re.IGNORECASE,
)
_PROP_LEDGER_LOCK_RE = re.compile(
    r'(道具账本|PROP\s*LEDGER|左手|右手|口袋|持握|握在|攥着|塞进|放在|始终.*手|'
    r'不复位|不消失|不复原|不会掉|维持损毁|只增不减|接触与受力|'
    r'right\s+hand|left\s+hand|pocket|prop\s+ledger|persistent\s+damage)',
    re.IGNORECASE,
)
_MULTI_SPEAKER_GROUP_RE = re.compile(
    r'(四人|三人|两人|双方|父母|母亲.*父亲|父亲.*母亲|众人|伴舞|侍从|群演|混混|对手|甲.*乙|乙.*甲|多角色|'
    r'both\s+characters|four\s+people|group|listeners|background\s+actors)',
    re.IGNORECASE,
)
_SPEAKER_LOCK_RE = re.compile(
    r'(SPEAKER\s*LOCK|口型锁|只有[^\n，。]{0,16}口型|产生口型|独占口型|保持[^\n，。]{0,10}闭口|'
    r'其余[^\n，。]{0,12}闭口|非说话[^\n，。]{0,8}闭口|'
    r'natural\s+closed\s+mouth|only\s+[^\n,.]{1,24}\s+moves?\s+lips|speaker\s+lock)',
    re.IGNORECASE,
)
_REF_AUTHORITY_RE = re.compile(
    r'(参考素材职责|参考图权限|REFERENCE\s*AUTHORITY|只允许变化|唯一权威|唯一外景|唯一内景|'
    r'单职责|单素材单职责|只认|仅保留|仅取|reference\s+authority|sole\s+authority|only\s+allow)',
    re.IGNORECASE,
)
_PREMISE_CONTRAST_RE = re.compile(
    r'(反差|反转|真相|原来|其实|误以为|却|竟然|打破|颠覆|意外|揭示|揭晓|悬念|代价|荒诞|错位|'
    r'秘密|假象|背叛|卧底|contrast|twist|irony|reveal|reversal|unexpected|subvert)',
    re.IGNORECASE,
)
_AI_SLOP_DIALOGUE_RE = re.compile(
    r'(命运的齿轮|岁月的长河|时间的尽头|灵魂的深处|世界从未温柔|光芒万丈|星辰大海|逆天改命|'
    r'终将照亮|深渊凝视|破茧成蝶|不负韶华|宇宙的尽头|'
    r'gears\s+of\s+destiny|river\s+of\s+time|depths\s+of\s+my\s+soul)',
    re.IGNORECASE,
)
_AI_SLOP_HARD_RE = re.compile(
    r'(命运的齿轮|岁月的长河|时间的尽头|灵魂的深处|星辰大海|逆天改命|'
    r'gears\s+of\s+destiny|river\s+of\s+time)',
    re.IGNORECASE,
)
_ANIME_MEDIUM_RE = re.compile(r'(2d\s*anime|cel[\s-]?shaded|动漫|漫画)', re.IGNORECASE)
_LIVE_CASTING_RE = re.compile(
    r'(真人|实拍|35mm|film still|portrait|武侠|短剧|青年|剑客|\bactor\b|male lead|female lead)',
    re.IGNORECASE,
)
_AGED_GRUNGE_RE = re.compile(
    r'(胡茬|满脸沧桑|破烂草蓑衣|草蓑衣|粗糙糙汉|糙汉|蓬头垢面|grizzled|stubble beard|tattered straw cloak)',
    re.IGNORECASE,
)
_SCRIPT_AGED_ALLOW_RE = re.compile(
    r'(老年|老者|乞丐|中年大叔|沧桑大叔|\belderly\b|\bold man\b|\bbeggar\b|script_requires_aged)',
    re.IGNORECASE,
)


def lint_action_combat_craft(prompt, refs=None, *, is_video=False, model=None, duration=None):
    """Catch unintended slow-mo, 1-plate stationary fights, and distant spectator camera on combat video prompts."""
    text = str(prompt or '').strip()
    norm_model = str(model or '').strip().lower()
    if not text or not (is_video or norm_model in VIDEO_MODEL_IDS):
        return []
    if not _COMBAT_CUE_RE.search(text):
        return []
    warnings = []
    if not _ACTION_SPEED_ANCHOR_RE.search(text) and _SLOWMO_TRIGGER_RE.search(text):
        warnings.append(
            'Action speed warning: combat prompt risks unintended AI slow-motion/bullet-time; '
            'explicitly lock 1x real-time high-speed combat ("全程1×真实极速搏杀、无慢动作升格") unless intentional slow-mo is required.'
        )
    seg_count = len(_COMBAT_SEG_RE.findall(text))
    is_long_combat = (duration is not None and float(duration) >= 8.0) or seg_count >= 2
    ref_list = [str(r) for r in (refs or []) if str(r).strip()]
    env_refs = [r for r in ref_list if re.search(r'(?:^|[\\/])(?:env|scene)_', r, re.IGNORECASE)]
    if is_long_combat and ref_list and len(env_refs) <= 1 and not _MULTI_ZONE_TRAVEL_RE.search(text):
        warnings.append(
            'Action blocking warning: long combat clip anchored to <=1 empty plate risks a 2m stationary stage fight; '
            'supply 2–3 angle env_* plates and block multi-zone spatial movement + persistent prop damage.'
        )
    if not _KINETIC_CAMERA_RE.search(text):
        warnings.append(
            'Action camera warning: combat prompt lacks close kinetic camera choreography '
            '("摄影机当第三名拳手": 35mm low-angle handheld, foreground pillar wipes, OTS whip-pans, impact shake) '
            'and risks falling back to a distant static wide shot.'
        )
    is_extended_combat = (duration is not None and float(duration) >= 12.0) or seg_count >= 3
    if is_extended_combat and not _COMBAT_PHYSICS_LOCK_RE.search(text):
        warnings.append(
            'Action physics-discipline warning: extended combat prompt (>=12s or >=3 beats) lacks anti-slop '
            'physics locks (continuous non-turn-taking exchange, weight-grounded impacts, persistent prop damage '
            '& injury fatigue, left/right weapon hand lock, 1st strike within 1s, per-shot speed device).'
        )
    return warnings


def lint_reference_overload(refs=None, *, is_video=False, model=None):
    """Warn when >=7 references are attached to one video generation (empirical #1 reroll cause)."""
    norm_model = str(model or '').strip().lower()
    if not (is_video or norm_model in VIDEO_MODEL_IDS):
        return []
    count = len([r for r in (refs or []) if str(_parse_ref_entry(r)[0] or '').strip()])
    if count >= 7:
        return [(
            f'Reference overload warning: {count} references attached (>=7); empirical reroll data shows '
            'removing extra/conflicting references is the #1 fix—trim to <=4–6 clean high-res refs or drop redundant framing refs.'
        )]
    return []


def lint_ai_cliche_dialogue(prompt, *, is_video=False, model=None):
    """Warn when quoted dialogue reads like fortune-cookie/slogan AI speech rather than natural spoken lines."""
    text = str(prompt or '').strip()
    norm_model = str(model or '').strip().lower()
    if not text or not (is_video or norm_model in VIDEO_MODEL_IDS):
        return []
    spans = []
    for g1, g2, g3 in _DIALOGUE_QUOTE_RE.findall(text):
        spans.append((g1 or g2 or g3).strip())
    for m in re.findall(r'\{([^}\n]{2,120})\}', text):
        spans.append(m.strip())
    if not spans:
        return []
    joined = ' '.join(spans)
    hits = {m.lower() for m in _AI_SLOP_DIALOGUE_RE.findall(joined)}
    if len(hits) >= 2 or _AI_SLOP_HARD_RE.search(joined):
        return [(
            'AI-cliche dialogue warning: quoted line reads like staged aphorism/slogan speech; '
            'rewrite as natural spoken wording with pauses, half-sentences, or mundane phrasing.'
        )]
    return []


def lint_director_prompt_architecture(prompt, refs=None, *, is_video=False, model=None, duration=None, director_strict=False):
    """Catch missing spatial coordinates, prop ledger, SPEAKER LOCK, and REFERENCE AUTHORITY on long/multi-shot prompts."""
    text = str(prompt or '').strip()
    norm_model = str(model or '').strip().lower()
    if not text or not (is_video or norm_model in VIDEO_MODEL_IDS):
        return []
    shot_marker_count = len(_MULTI_SHOT_MARKER_RE.findall(text)) + len(re.findall(r'(?:^|\n)\s*#?\s*镜头\s*\d+', text))
    ref_list = [str(r) for r in (refs or []) if str(r).strip()]
    is_long_multi = bool(
        director_strict
        or shot_marker_count >= 3
        or (duration is not None and float(duration) >= 15.0 and len(ref_list) >= 2)
    )
    warnings = []
    if is_long_multi and not _SPATIAL_COORD_RE.search(text):
        warnings.append(
            'Director spatial-coordinate warning: long/multi-shot video prompt lacks explicit spatial coordinates '
            '(【空间基准】/LOCATION MAP: left/right seating, compass/distance, "镜头换向只改画面左右不改实际位置"); '
            'add spatial anchors to prevent axis flips and teleporting.'
        )
    if is_long_multi and _TRANSFERRABLE_PROP_RE.search(text) and not _PROP_LEDGER_LOCK_RE.search(text):
        warnings.append(
            'Prop-ledger continuity warning: long/multi-shot prompt handles key props without explicit hand/pocket '
            'ownership or state ledger (【道具账本】+【接触与受力】); track per-beat prop ownership and persistent '
            'state so items never teleport or reset.'
        )
    if (
        _DIALOGUE_CUE_RE.search(text)
        and _MULTI_SPEAKER_GROUP_RE.search(text)
        and (director_strict or shot_marker_count >= 2 or (duration is not None and float(duration) >= 12.0))
        and not _SPEAKER_LOCK_RE.search(text)
    ):
        warnings.append(
            'Speaker-lock warning: multi-character dialogue prompt lacks SPEAKER LOCK (explicitly stating only '
            'the active speaker moves lips while other present characters keep natural closed mouths) to prevent '
            'background NPC lip-flapping.'
        )
    if is_long_multi and len(ref_list) >= 3 and not _REF_AUTHORITY_RE.search(text):
        warnings.append(
            'Reference-authority warning: >=3 references attached to a long/multi-shot clip without declaring '
            'REFERENCE AUTHORITY (each ref sole role + what may change vs stay locked); add explicit per-ref '
            'authority boundaries to stop identity/wardrobe drift.'
        )
    return warnings


def lint_casting_aesthetic(prompt, *, is_video=False, model=None, medium=None):
    """Warn against equating anti-AI-plastic realism with aged/bearded/grungy leads on live-action casting prompts."""
    _ = (is_video, model)
    text = str(prompt or '').strip()
    if not text or str(medium or '').strip().lower() == '2d_anime':
        return []
    if _ANIME_MEDIUM_RE.search(text):
        return []
    if not _LIVE_CASTING_RE.search(text):
        return []
    if _AGED_GRUNGE_RE.search(text) and not _SCRIPT_AGED_ALLOW_RE.search(text):
        return [(
            'Modern casting aesthetic warning: avoid equating anti-AI-plastic with aged/bearded/grungy leads; '
            'default to 23–28yo sharp bone structure, clean-shaven natural 100mm skin texture, and tailored modern silhouettes '
            'unless the script explicitly requires an aged/gritty character.'
        )]
    return []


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
        "(prompt-craft compile), and when LibTV is connected run 0-credit 双 Skill（1 影片 + 1 光影）by default to fuse micro-details + local 3-step cleanup."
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
    viral_discipline=False,
    on_screen_text=None,
    ref_strategy=None,
    back_to_front_reveal=False,
):
    """Run all prompt-hygiene linters in deterministic order."""
    warnings = []
    warnings.extend(lint_costume_period(prompt, refs))
    warnings.extend(lint_pink_elephant(prompt))
    warnings.extend(lint_skill_template_residue(prompt))
    warnings.extend(lint_dangling_ref_slots(prompt, refs=refs))
    warnings.extend(lint_attribute_bleeding(prompt, refs))
    warnings.extend(lint_reference_board_leak(prompt, refs=refs, is_video=is_video, model=model))
    warnings.extend(lint_audio_bgm_conflict(prompt, is_video=is_video, model=model))
    warnings.extend(lint_reference_assets(
        prompt,
        refs=refs,
        ref_strategy=ref_strategy,
        has_initial_frame=has_initial_frame,
        is_video=is_video,
        model=model,
        back_to_front_reveal=back_to_front_reveal,
    ))
    warnings.extend(lint_reference_overload(refs=refs, is_video=is_video, model=model))
    warnings.extend(lint_crowd_and_motion(prompt, refs))
    warnings.extend(lint_vague_buzzwords(prompt))
    warnings.extend(lint_ai_visual_cliches(prompt, medium=medium))
    warnings.extend(lint_camera_motion_prompt(prompt, model=model, is_video=is_video, strict_camera=strict_camera))
    warnings.extend(lint_action_combat_craft(prompt, refs=refs, is_video=is_video, model=model, duration=duration))
    warnings.extend(lint_casting_aesthetic(prompt, is_video=is_video, model=model, medium=medium))
    warnings.extend(lint_director_prompt_architecture(prompt, refs=refs, is_video=is_video, model=model, duration=duration))
    warnings.extend(lint_ai_cliche_dialogue(prompt, is_video=is_video, model=model))
    warnings.extend(lint_medium_leakage(prompt, medium=medium))
    warnings.extend(lint_lighting_consistency(prompt, medium=medium))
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
    if viral_discipline:
        warnings.extend(lint_viral_video_discipline(
            prompt, is_video=is_video, model=model, medium=medium, on_screen_text=on_screen_text,
        ))
    return warnings


def lint_generation_blockers(
    prompt,
    *,
    refs=None,
    is_video=False,
    model=None,
    duration=None,
    aspect=None,
    has_initial_frame=False,
    has_end_frame=False,
    genre=None,
    medium=None,
):
    """Classify deterministic spend-blocking prompt bugs vs soft advisory warnings before AI generation."""
    blockers = list(dict.fromkeys(
        lint_dangling_ref_slots(prompt, refs=refs)
        + lint_audio_bgm_conflict(prompt, is_video=is_video, model=model)
        + lint_reference_board_leak(prompt, refs=refs, is_video=is_video, model=model)
    ))
    blocker_set = set(blockers)
    all_warns = lint_prompt(
        prompt,
        refs=refs,
        is_video=is_video,
        model=model,
        medium=medium,
        duration=duration,
        aspect=aspect,
        has_initial_frame=has_initial_frame,
        has_end_frame=has_end_frame,
        strict_richness=is_video,
        viral_discipline=is_video,
    )
    kr = None
    opt_summary = None
    if str(prompt or '').strip():
        import knowledge_router
        import production_preflight
        import prompt_optimizer
        if is_video:
            all_warns = list(all_warns) + production_preflight.lint_video_prompt_advisories(prompt)
        kr = knowledge_router.route_knowledge(
            genre=genre,
            medium=medium,
            prompt=prompt,
            duration=duration,
            refs=refs,
            stage='prompt',
            include_per_shot=False,
        )
        all_warns = list(all_warns) + list(kr.get('warnings') or [])
        opt_analysis = prompt_optimizer.analyze_prompt(
            prompt,
            model=model,
            medium=medium,
            genre=genre,
            duration=duration,
            aspect=aspect,
            is_video=is_video,
            refs=refs,
            has_initial_frame=has_initial_frame,
            has_end_frame=has_end_frame,
            include_cases=False,
        )
        opt_summary = prompt_optimizer.summarize_optimization_for_embed(opt_analysis)
        all_warns = list(all_warns) + list(opt_analysis.get('warnings') or [])
    warnings = [w for w in dict.fromkeys(all_warns) if w not in blocker_set]
    out = {
        'status': 'blocked' if blockers else 'passed',
        'blockers': blockers,
        'warnings': warnings,
    }
    if kr is not None:
        out['knowledge_review'] = kr
    if opt_summary is not None:
        out['prompt_optimization'] = opt_summary
    return out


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


def validate_cast_and_blocking(cast_bible, shots, *, valid_camera_moves=None, workflow_mode=None, genre=None, strict_richness=False, viral_discipline=False):
    """Validate episodic cast reference coverage, workflow-aware keyframe policy, and spatial blocking."""
    errors = []
    warnings = []
    bible = dict(cast_bible or {})
    shot_list = list(shots or [])
    effective_mode = _resolve_workflow_mode(bible, workflow_mode=workflow_mode, genre=genre)
    chars = {c.get('id'): c for c in (bible.get('characters') or []) if isinstance(c, dict) and c.get('id')}
    envs = {e.get('id'): e for e in (bible.get('environments') or []) if isinstance(e, dict) and e.get('id')}
    props = {p.get('id'): p for p in (bible.get('props') or []) if isinstance(p, dict) and p.get('id')}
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

        # 0b. Track keyframe lock usage & derive effective reference strategy
        uses_i2v = bool(
            shot.get('initial_frame')
            or shot.get('start_frame_from')
            or str(shot.get('generation_mode') or '').strip().lower() == 'i2v'
        )
        gen_mode = str(shot.get('generation_mode') or '').strip().lower()
        explicit_ref_strategy = str(shot.get('reference_strategy') or '').strip().lower()
        if explicit_ref_strategy:
            if explicit_ref_strategy not in REFERENCE_STRATEGIES:
                errors.append(
                    f'{sid}: unknown reference_strategy "{explicit_ref_strategy}"; '
                    f'choose from {", ".join(REFERENCE_STRATEGIES)}'
                )
            ref_strategy = explicit_ref_strategy
        elif uses_i2v:
            ref_strategy = 'keyframe_anchored'
        elif gen_mode == 't2v':
            ref_strategy = 'pure_t2v'
        elif gen_mode in ('r2v', 'multi_shot') or shot.get('environment_id'):
            ref_strategy = 'asset_modular'
        else:
            ref_strategy = None
        back_to_front = bool(shot.get('back_to_front_reveal'))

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

        # 1. Cast, environment empty-plate, and prop reference coverage
        #    Avoid blindly injecting character portraits into keyframe_anchored I2V shots unless back_to_front_reveal=True.
        existing_paths = {_parse_ref_entry(r)[0] for r in shot_refs}
        for cid in (shot.get('cast') or []):
            if cid not in chars:
                errors.append(f'{sid}: cast member "{cid}" is missing from cast_bible.characters')
                continue
            char = chars[cid]
            char_role = str(char.get('role') or 'supporting').lower()
            ref_views = char.get('ref_views')
            view_paths = []
            if isinstance(ref_views, dict):
                view_paths = [str(v).strip() for v in ref_views.values() if str(v).strip()]
            elif isinstance(ref_views, list):
                view_paths = [str(v).strip() for v in ref_views if str(v).strip()]
            primary_ref = str(char.get('ref_path') or '').strip() or (view_paths[0] if view_paths else '')
            if char_role in ('lead', 'supporting', 'crowd') and not primary_ref:
                errors.append(
                    f'{sid}: missing dedicated ref image (ref_path or ref_views) for {char_role} "{cid}"; '
                    'never rely on text prompts alone for supporting or crowd appearance.'
                )
            elif primary_ref and (ref_strategy != 'keyframe_anchored' or back_to_front):
                if primary_ref not in existing_paths:
                    shot_refs.append({'path': primary_ref, 'role': 'character_view'})
                    existing_paths.add(primary_ref)

        env_id = str(shot.get('environment_id') or '').strip()
        if env_id:
            if env_id not in envs:
                errors.append(f'{sid}: environment "{env_id}" is missing from cast_bible.environments')
            else:
                env_entry = envs[env_id]
                env_path = str(env_entry.get('empty_plate_path') or env_entry.get('ref_path') or '').strip()
                if not env_path:
                    angle_plates = env_entry.get('angle_plates')
                    if isinstance(angle_plates, dict):
                        vals = [str(v).strip() for v in angle_plates.values() if str(v).strip()]
                        env_path = vals[0] if vals else ''
                    elif isinstance(angle_plates, list):
                        vals = [str(v).strip() for v in angle_plates if str(v).strip()]
                        env_path = vals[0] if vals else ''
                has_top_down = bool(str(env_entry.get('top_down_plan') or '').strip())
                if not env_path and not has_top_down:
                    warnings.append(
                        f'{sid}: environment "{env_id}" lacks empty_plate_path; generate a clean unpeopled '
                        'environment plate (env_*.png) for modular R2V consistency.'
                    )
                elif env_path and ref_strategy == 'asset_modular' and _KEYFRAME_REF_RE.search(env_path):
                    warnings.append(
                        f'{sid}: environment "{env_id}" points to "{env_path}" which looks like a character-bearing '
                        'keyframe (look_/keyframe_*); use a clean unpeopled empty plate (env_*.png) in asset_modular mode.'
                    )
                elif env_path and env_path not in existing_paths and ref_strategy == 'asset_modular':
                    shot_refs.append({'path': env_path, 'role': 'environment_plate'})
                    existing_paths.add(env_path)

        for pid in (shot.get('prop_ids') or []):
            if pid not in props:
                errors.append(f'{sid}: prop "{pid}" is missing from cast_bible.props')
                continue
            prop_path = str(props[pid].get('ref_path') or '').strip()
            if not prop_path:
                warnings.append(f'{sid}: prop "{pid}" lacks ref_path in cast_bible.props.')
            elif prop_path not in existing_paths and ref_strategy == 'asset_modular':
                shot_refs.append({'path': prop_path, 'role': 'prop_ref'})
                existing_paths.add(prop_path)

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
            _shot_model = str(shot.get('model') or '').strip().lower()
            _image_models = {'flux', 'midjourney', 'mj', 'niji', 'niji6', 'niji7', 'niji8', 'gpt_image', 'seedream', 'nano3', 'qwen_image'}
            if shot.get('is_video') is not None:
                _shot_is_video = bool(shot.get('is_video'))
            elif _shot_model in _image_models:
                _shot_is_video = False
            else:
                _shot_is_video = True
            for w in lint_prompt(
                prompt_text,
                refs=shot_refs,
                is_video=_shot_is_video,
                model=shot.get('model'),
                medium=shot.get('medium'),
                duration=shot.get('duration'),
                aspect=shot.get('aspect'),
                has_initial_frame=bool(shot.get('start_frame_from') or shot.get('initial_frame')),
                has_end_frame=bool(shot.get('end_frame') or shot.get('end_frame_from')),
                submodel=shot.get('submodel'),
                strict_richness=strict_richness,
                viral_discipline=viral_discipline,
                on_screen_text=shot.get('on_screen_text'),
                ref_strategy=ref_strategy,
                back_to_front_reveal=back_to_front,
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
