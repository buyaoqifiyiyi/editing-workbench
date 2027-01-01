#!/usr/bin/env python3
"""Cross-genre automatic knowledge router, executable action kinetic chain, and observable craft-gap checker."""
from __future__ import annotations

import re
from typing import Any

VALID_STAGES = ('script', 'storyboard', 'prompt', 'edit', 'review')

# Executable 11-ring action kinetic chain (synthesized by OpenEdit Engine from animation & action principles
# plus 0-credit LibTV action-director consultation; not a verbatim copyrighted specification).
ACTION_KINETIC_CHAIN_11: tuple[dict[str, Any], ...] = (
    {'ring': 1, 'id': 'danger_or_intent', 'name_zh': '危险/意图触发', 'subtypes': ('chase_parkour', 'parry_clash', 'stomp_launch', 'combat_exchange'),
     'prompt_cue': '明确逼近的威胁、攻防路径或逃生目标，让观众先看清“慢半拍会怎样”'},
    {'ring': 2, 'id': 'spatial_distance_and_path', 'name_zh': '空间距离与障碍路线', 'subtypes': ('chase_parkour', 'stomp_launch', 'combat_exchange'),
     'prompt_cue': '交代追逃距离差、障碍物间隔（每1.5–2s一次地形交互）与唯一突围路线'},
    {'ring': 3, 'id': 'gaze_anticipation', 'name_zh': '视线预判与锁靶', 'subtypes': ('chase_parkour', 'parry_clash', 'stomp_launch', 'combat_exchange'),
     'prompt_cue': '身体动作前视线先锁定落脚点或来袭方位'},
    {'ring': 4, 'id': 'support_contact', 'name_zh': '支撑面与反作用支点', 'subtypes': ('chase_parkour', 'parry_clash', 'stomp_launch', 'combat_exchange'),
     'prompt_cue': '写清哪只脚/手压在哪块受力面上（后腿蹬地、全脚掌压棚、前脚掌碾地）'},
    {'ring': 5, 'id': 'weight_compression', 'name_zh': '重心预压与蓄力回收', 'subtypes': ('chase_parkour', 'parry_clash', 'stomp_launch', 'combat_exchange'),
     'prompt_cue': '爆发前有“回收—短停—释放”蓄力（屈膝下沉、沉肩拧腰、回拉手臂），蓄力略慢释放极快'},
    {'ring': 6, 'id': 'sequential_drive', 'name_zh': '顺序发力链条', 'subtypes': ('parry_clash', 'stomp_launch', 'combat_exchange'),
     'prompt_cue': '髋→躯干→肩→肢端依次传递，而非四肢整体僵直平移'},
    {'ring': 7, 'id': 'velocity_spacing_contrast', 'name_zh': '速度与间距反差', 'subtypes': ('chase_parkour', 'parry_clash', 'stomp_launch', 'combat_exchange'),
     'prompt_cue': '制造急停/爆发/滞后追赶的相对速度差，避免角色与机位同速匀速漂移'},
    {'ring': 8, 'id': 'impact_contact_point', 'name_zh': '精准接触点与顿挫', 'subtypes': ('parry_clash', 'stomp_launch', 'combat_exchange'),
     'prompt_cue': '命中/踩踏/格挡瞬间交代接触部位与极短受力顿挫，杜绝隔空挥舞'},
    {'ring': 9, 'id': 'deformation_and_reaction', 'name_zh': '形变与物理反作用', 'subtypes': ('chase_parkour', 'parry_clash', 'stomp_launch', 'combat_exchange'),
     'prompt_cue': '写主体与接触面真实形变/反震（铁皮凹陷回弹、手腕震麻、鞋底打滑、水花/碎屑沿受力反向炸开）'},
    {'ring': 10, 'id': 'follow_through_overlap', 'name_zh': '惯性随动与重叠滞后', 'subtypes': ('chase_parkour', 'parry_clash', 'stomp_launch', 'combat_exchange'),
     'prompt_cue': '躯干急停或弹射后，头发、衣摆、持物与水珠滞后甩动（常见约 2–4 帧延迟），变向时质心先过冲再拉回'},
    {'ring': 11, 'id': 'recovery_and_cost', 'name_zh': '卸力恢复与可见代价', 'subtypes': ('chase_parkour', 'parry_clash', 'stomp_launch', 'combat_exchange'),
     'prompt_cue': '落地屈膝缓冲、踉跄半步、撑墙稳住、急促喘息或损耗累积，不能直挺挺复位'},
)


def select_action_kinetic_rings(subtypes: str | list[str] | tuple[str, ...] = 'chase_parkour') -> list[dict[str, Any]]:
    """Return the union of executable kinetic rings relevant to one or more action subtypes."""
    if isinstance(subtypes, str):
        wanted = {subtypes.strip().lower()}
    else:
        wanted = {str(s).strip().lower() for s in (subtypes or ()) if str(s).strip()}
    if not wanted:
        wanted = {'chase_parkour'}
    selected = [dict(r) for r in ACTION_KINETIC_CHAIN_11 if wanted.intersection(r['subtypes'])]
    return selected or [dict(r) for r in ACTION_KINETIC_CHAIN_11]


def _infer_action_subtypes(text: str, active_topics: list[str]) -> list[str]:
    subtypes: list[str] = []
    if re.search(r'(追逐|逃亡|跑酷|起跑|狂奔|冲刺|急刹|钻过|\bchase\b|\bpursuit\b|\bparkour\b)', text, re.IGNORECASE):
        subtypes.append('chase_parkour')
    if re.search(r'(蹬|踩踏|狠踏|腾跃|飞跃|跃起|弹跃|起跳|纵身|扑向|\bleap\b|\bstomp\b)', text, re.IGNORECASE):
        subtypes.append('stomp_launch')
    if re.search(r'(格开|格挡|截击|反抽|反击|闪避|近失|\bparry\b|\bdodge\b)', text, re.IGNORECASE):
        subtypes.append('parry_clash')
    if 'wuxia_martial' in active_topics or re.search(r'(打斗|对打|搏杀|格斗|过招|缠斗|劈砍|武打|\bcombat\b|\bfight\b)', text, re.IGNORECASE):
        subtypes.append('combat_exchange')
    return subtypes or ['chase_parkour']


_EXCLUDED_CREATIVE_GUIDES = frozenset({
    'maintenance',
    'migration',
    'plan-format',
    'capabilities',
    'reference/creative-knowledge-sources',
    'reference/openedit',
    'reference/media-api',
    'reference/production-canvas',
    'reference/stock-sources',
    'reference/colab-3d',
    'reference/colab-sr',
})

# Shot text fields allowed for routing extraction (omit title so movie titles never bias domain detection)
_ALLOWED_SHOT_TEXT_FIELDS = (
    'subject', 'action', 'trigger', 'beat_change', 'narrative_beat',
    'end_state', 'prep_action', 'interaction_anchor', 'contact_zone', 'physical_feedback',
    'environment', 'style_notes', 'prompt', 'sfx', 'ambient', 'cut_motivation',
)

_URL_OR_PATH_RE = re.compile(
    r'(?:https?://\S+|[A-Za-z]:\\[^\s,，。;；]+|/(?:Users|home|var|opt|etc|tmp)/\S+)',
    re.IGNORECASE,
)

# Explicit negation patterns (Chinese + English)
_NEGATED_ACTION_RE = re.compile(
    r'(?:无|没有|不要|禁止|非|免|不拍|不涉及|不含|excluding|without|no)\s*'
    r'(?:打斗|武打|格斗|搏杀|追逐|动作戏|跑酷|战斗|fight(?:ing)?|combat|chase|action(?:\s+scene)?)',
    re.IGNORECASE,
)
_NEGATED_DIALOGUE_RE = re.compile(
    r'(?:无|没有|不要|禁止|纯无|不含|without|no)\s*(?:对白|台词|说话|人声|口播|旁白|dialogue|speech|voiceover)',
    re.IGNORECASE,
)
_NEGATED_CAPTION_RE = re.compile(
    r'(?:无|没有|不要|禁止|洁净无|不含|without|no)\s*(?:字幕|花字|文字|字|标题|水印|subtitles?|captions?|text|textless)',
    re.IGNORECASE,
)
_NEGATED_AUDIO_RE = re.compile(
    r'(?:无|没有|不要|禁止|不含|without|no)\s*(?:背景音乐|配乐|音乐|bgm|music)',
    re.IGNORECASE,
)

# Camera-only phrases scrubbed before judging subject action/reaction/inertia
_CAMERA_ONLY_PHRASES_RE = re.compile(
    r'(?:倒退机位|前景机位|手持机位|镜头|机位|摄影机|相机|camera)\s*'
    r'(?:故意|轻轻|轻微|平稳|缓慢|匀速|惯性|保持[^\n，。]{0,8})?\s*'
    r'(?:追随|跟随|跟拍|追焦|前推|后拉|急推|震动|轻震|微震|抖动|晃动|上弹|微倾|平滑|移动|环绕|跟踪|'
    r'滞后(?:[\d.]+s)?|惯性(?:略退远(?:[\d.]+s)?)?|略退远(?:[\d.]+s)?|拉回|回拉|过冲|'
    r'tracks?|follows?|shakes?|pushes?|lags?|overshoots?|tracking\s+action)',
    re.IGNORECASE,
)
_LIVE_ACTION_META_RE = re.compile(r'\blive[\s-]+action\b|^\s*Action\s*:', re.IGNORECASE | re.MULTILINE)
_STATIC_REF_PHRASES_RE = re.compile(
    r'(?:静态持枪|持枪设定图|人物设定图|三视图|设定图|立绘|仅锁定(?:外貌|外观)|外观锁定|static\s+pose\s+sheet|turnaround\s+sheet)',
    re.IGNORECASE,
)

# High-confidence topic cues (content-driven)
_ACTION_KINETICS_CUE_RE = re.compile(
    r'(追逐|逃亡|跑酷|猛然[^\n，。]{0,8}起跑|起跑|狂奔|冲刺|急刹|滑铲|翻滚|翻越|跨越|'
    r'狠蹬|蹬[^\n，。]{0,6}(?:雨棚|墙|地|梁|台|踏)|踩踏|狠踏|腾跃|飞跃|跃起|弹跃|起跳|纵身|扑向|钻过|'
    r'挥[^\n，。]{0,6}格开|格开|格挡|截击|反抽|反击|闪避|近失|袭来|追击|'
    r'打斗|对打|搏杀|格斗|过招|缠斗|劈砍|扫堂|对砍|武打|动作戏|夺刀|拳脚|'
    r'题材\s*action\b|\baction\s+(?:scene|sequence|film|beat|choreography)\b|'
    r'\bchase\b|\bpursuit\b|\bparkour\b|\bparry\b|\bdodge\b|\bleap\b|\bstomp\b|\bcombat\b|\bfight\b)',
    re.IGNORECASE,
)
_ACTION_COMBAT_PARRY_RE = re.compile(
    r'(格开|格挡|截击|反抽|反击|打斗|对打|搏杀|格斗|过招|缠斗|劈砍|扫堂|对砍|武打|夺刀|拳脚|\bparry\b|\bcombat\b|\bfight\b)',
    re.IGNORECASE,
)
_WUXIA_CUE_RE = re.compile(
    r'(wuxia_martial|武侠|侠客|剑客|江湖|轻功|拆招|内力|古装打斗|刀剑|竹林对峙|绣春刀|\bwuxia\b|\bmartial\b)',
    re.IGNORECASE,
)
_SUSPENSE_CUE_RE = re.compile(
    r'(mystery_thriller|悬疑|惊悚|桌下炸弹|线索|潜行|监视|窥视|跟踪|悬念|幕后黑手|\bsuspense\b|\bthriller\b|\bmystery\b)',
    re.IGNORECASE,
)
_ROMANCE_CUE_RE = re.compile(
    r'(?:^|\W)romance(?:\W|$)|(爱情|告白|暗恋|暧昧|心动|重逢|分手|克制情感|未完成动作|牵手|对视心动)',
    re.IGNORECASE,
)
_COMEDY_CUE_RE = re.compile(
    r'(?:^|\W)comedy(?:\W|$)|(喜剧|黑色幽默|搞笑|荒诞|三拍法则|捧哏|笑点|反差喜感|\bslapstick\b)',
    re.IGNORECASE,
)
_HORROR_CUE_RE = re.compile(
    r'(?:^|\W)horror(?:\W|$)|(恐怖|惊吓|怪奇|超自然|幽灵|鬼影|诡异|jump\s*scare|\bsupernatural\b)',
    re.IGNORECASE,
)
_CRIME_CUE_RE = re.compile(
    r'(?:^|\W)crime(?:\W|$)|(犯罪|警匪|刑侦|审讯|证物|卧底|缉毒|程序剧|\bdetective\b|\bprocedural\b)',
    re.IGNORECASE,
)
_SCIFI_CUE_RE = re.compile(
    r'(sci_fi_fantasy|科幻|奇幻|巨构|赛博|星际|飞船|机甲|魔法世界|冰山法则|\bsci-?fi\b|\bfantasy\b)',
    re.IGNORECASE,
)
_TABLETOP_CUE_RE = re.compile(
    r'(tabletop_commercial|美妆|化妆品|精华液|口红|护肤|美食|餐饮|饮品|咖啡|拉丝|探针镜头|probe\s*lens|高速升格|桌面微距)',
    re.IGNORECASE,
)
_HARDWARE_3C_CUE_RE = re.compile(
    r'(hardware_3c|product_promo|(?<![a-z0-9])3c(?![a-z0-9])|智能手机|手机壳|旗舰手机|耳机|手表|笔记本|数码相机|微单|单反|硬件|芯片|数码产品|产品演示|产品宣传|开箱|\bgadget\b|\bdevice\b)',
    re.IGNORECASE,
)
_AUTOMOTIVE_CUE_RE = re.compile(
    r'(automotive_brand|汽车|超跑|新能源车|轮胎|轮毂|漂移|引擎|车灯|试驾|车身|\bautomotive\b|\bsupercar\b)',
    re.IGNORECASE,
)
_FASHION_CUE_RE = re.compile(
    r'(fashion_luxury|奢品|高定|时装|面料|丝绸|珠宝|腕表|秀场|\bfashion\b|\bluxury\b)',
    re.IGNORECASE,
)
_CORPORATE_CUE_RE = re.compile(
    r'(corporate_promo|企业宣传|工厂|车间|生产线|品牌故事|企业形象|园区|\bcorporate\b)',
    re.IGNORECASE,
)
_DOCUMENTARY_CUE_RE = re.compile(
    r'(?:^|\W)documentary(?:\W|$)|(纪录片|访谈|口述史|历史档案|史料|情景重演|\binterview\b|\barchival\b)',
    re.IGNORECASE,
)
_EXPLAINER_CUE_RE = re.compile(
    r'(ecommerce_ugc|explainer|科普|解说|口播|教程|公式|算法|原理|讲解|测评|带货|manim|\btutorial\b)',
    re.IGNORECASE,
)
_MV_TRAILER_CUE_RE = re.compile(
    r'(music_video|lyrical_mv|cinema_trailer|motion_showreel|(?<![a-z0-9])mv(?![a-z0-9])|音乐视觉|乐句|鼓点|双倍速对口型|预告片|混剪|\btrailer\b)',
    re.IGNORECASE,
)
_VLOG_CUE_RE = re.compile(
    r'(?:^|\W)vlog(?:\W|$)|(旅行记录|探店|日常记录|出行vlog)',
    re.IGNORECASE,
)
_MIXED_MEDIA_CUE_RE = re.compile(
    r'(mixed_media|混合媒介|虚实互动|创意拼贴|跨画风|破框|漫画页|碎镜|ben-?day|波普漫画|网点|相纸|'
    r'跨世界(?:转场|切换|破界|切镜)|不同世界(?:切换|转场|切镜)|切换画风|双画风(?:切换|转场)|画风(?:切换|转场|突变)|'
    r'海报[^\n，。]{0,6}(?:伸进|抓取|穿出)|涂鸦互动|\bmixed[\s-]?media\b|\bcollage\b)',
    re.IGNORECASE,
)
_CHARACTER_MODELING_CUE_RE = re.compile(
    r'(角色建模|人物建模|3d\s*角色|布线绑骨|四边面(?:变形)?笼|传权笼|anyhair|vrm1?\s*人形骨|'
    r'原生发丝(?:梳理|诊断)|发束梳理|3d\s*角色绑定|\bcharacter[\s_-]?modeling\b|\bmodeling[\s_-]?workbench\b|\brig[\s_-]?check\b)',
    re.IGNORECASE,
)
_ANIME_CUE_RE = re.compile(
    r'(theatrical_anime|ai_comic_drama|anime_mix|2d_anime|日漫|剧场版动画|二维动画|国漫|漫剧|动漫|原画|作画|\banime\b)',
    re.IGNORECASE,
)
_DIALOGUE_CUE_RE = re.compile(
    r'(dialogue_continuity|(?<!无字)对白(?!气泡)|台词|对话|争执|质问|谈判|对坐|正反打|开口|说道|问道|回答|说话|\bdialogue\b|\bconversation\b)',
    re.IGNORECASE,
)
_CAMERA_ONER_CUE_RE = re.compile(
    r'(一镜到底|单镜到底|伪一镜|长镜头|绕拍|倒退跟拍|贴地跟拍|前景遮挡|擦黑|甩摇|荷兰角|运镜|转场|\bone-?take\b|\boner\b|\btracking\b)',
    re.IGNORECASE,
)
_LIGHTING_CUE_RE = re.compile(
    r'(光影|轮廓光|逆光|钠灯|霓虹|色温|光比|暗部|调色|滤镜|伦勃朗|chiaroscuro|rembrandt|lighting)',
    re.IGNORECASE,
)
_AUDIO_CUE_RE = re.compile(
    r'(拟音|环境音|抽声|静默|声桥|j-?cut|l-?cut|低频|响度|呼吸声|铁皮声|碎镜声|\bfoley\b|\bsfx\b|\bsound\s+design\b)',
    re.IGNORECASE,
)
_CAPTION_GFX_CUE_RE = re.compile(
    r'(字幕排版|花字|标题卡|动效叠层|文字动画|无框排版|\btypography\b|\boverlay\b|\bmotion\s+graphics?\b)',
    re.IGNORECASE,
)

# Observable gap detectors (high-confidence, specific, non-spammy)
_TIME_SEG_MARKER_RE = re.compile(
    r'(?:^|[。\n；;】\s])(?:\[?(?:00:)?(\d+(?:\.\d+)?)\s*[-–至~]\s*(?:00:)?(\d+(?:\.\d+)?)\s*[s秒]?\]?)\s*[：:]',
)
_ACTION_EVENT_RE = re.compile(
    r'(枪响|起跑|狂奔|冲刺|追击|格开|格挡|截击|劈砍|出拳|挥刀|袭击|墨刺|墨弹|爆炸|撞击|跃起|蹬|急刹|开打|交手|attack|strike|sprint|gunshot|chase)',
    re.IGNORECASE,
)
_INTENTIONAL_SLOW_OPEN_RE = re.compile(
    r'(刻意慢热|慢热铺垫|先静后动|缓慢建立悬念|静谧开场|intentional\s+slow|deliberate\s+slow\s+burn|slow\s+build)',
    re.IGNORECASE,
)
_ANTICIPATION_SUPPORT_RE = re.compile(
    r'(屈膝|屈曲|压低重心|重心下沉|蓄力|回拉|沉肩|转胯|拧腰|脚尖蹬地|全脚掌|前脚掌|支撑腿|蹲姿|前倾|蹬地借力|重心转移|'
    r'\banticipation\b|\bcrouch\b|\bweight\s+shift\b|\bcoil\b|\bbrace\b|\bplant(?:ed|s)?\b)',
    re.IGNORECASE,
)
_SUBJECT_REACTION_INERTIA_RE = re.compile(
    r'(凹陷|下陷|回弹|形变|反震|震麻|震开|虎口|后坐|失衡|打滑|踉跄|撑墙|缓冲|喘息|喘气|汗珠|疲惫|伤势|'
    r'(?:头发|短发|长发|发丝|衣摆|披风|外套|水花|水珠|衣角|袖口)[^\n，。]{0,10}(?:滞后|甩动|甩开|飞溅|晚)|'
    r'\brecoil\b|\bdent\b|\brebound\b|\bdeform\b|\bstagger\b|\bskid\b|\bfollow-?through\b|\binertia\b|\bbreath(?:ing|less)?\b)',
    re.IGNORECASE,
)
_UNIFORM_CAMERA_DAMPEN_RE = re.compile(
    r'(匀速前推|匀速前压|平滑弧线|平滑右弧|稳占画幅|恒定跟拍|全程平稳|constant\s+speed\s+track|smooth\s+uniform\s+arc)',
    re.IGNORECASE,
)
_INTENTIONAL_STEADY_CAM_RE = re.compile(
    r'(刻意平稳|故意匀速|客观冷峻机位|intentional\s+steady|deliberately\s+steady)',
    re.IGNORECASE,
)
_MULTI_PERSON_DLG_RE = re.compile(
    r'(两人|双方|二人|三人|四人|父母|母子|父子|甲[^\n]{0,30}乙|对手|对坐|正反打|two\s+people|both\s+characters)',
    re.IGNORECASE,
)
_DLG_REACTION_LOCK_RE = re.compile(
    r'(闭口|口型|speaker\s*lock|回应|反应|点头|摇头|停顿|沉默|视线|眼神|微表情|抬头|低头|听见|listen|react|closed\s+mouth|pause)',
    re.IGNORECASE,
)
_PRODUCT_DEMO_CUE_RE = re.compile(
    r'(产品演示|功能演示|展示[^\n，。]{0,8}卖点|卖点功能|开箱展示|演示[^\n，。]{0,8}功能|product\s+demo)',
    re.IGNORECASE,
)
_PRODUCT_RESULT_CONTACT_RE = re.compile(
    r'(接触阴影|接触|阴影|点亮|状态变化|使用结果|对比|反光|材质|稳放|握持|按压|展开|切换|曲线|数据变化|表面张力|contact\s+shadow|visible\s+result|state\s+change)',
    re.IGNORECASE,
)
_DOC_ARCHIVE_RE = re.compile(r'(档案|史料|历史影像|老照片|旧胶片|archival|archive\s+footage)', re.IGNORECASE)
_DOC_REENACT_RE = re.compile(r'(重演|情景还原|演员还原|演绎还原|reenact(?:ment)?)', re.IGNORECASE)
_DOC_SEPARATION_RE = re.compile(r'(标注|分离|区分|注明|视觉隔离|不冒充|label(?:ed)?|separat(?:e|ed))', re.IGNORECASE)
_EXPLAINER_CLAIM_RE = re.compile(r'(原理|机制|算法|为什么|结论|核心原因|底层逻辑|explain(?:s|ing)?\s+why|mechanism)', re.IGNORECASE)
_EXPLAINER_EVIDENCE_RE = re.compile(
    r'(图示|示意图|波形|对比|实验|演示|数据图|模型|动画拆解|公式动画|b-?roll|画面证据|案例画面|diagram|evidence|chart|demo)',
    re.IGNORECASE,
)
_MIXED_INTERACT_ACTION_RE = re.compile(
    r'(伸进[^\n，。]{0,6}(?:海报|相纸|屏幕|画框)|抓住[^\n，。]{0,6}(?:相纸|海报|画中)|虚实互动|踏碎[^\n，。]{0,6}(?:积水|镜面)|跨画风破界)',
    re.IGNORECASE,
)
_MIXED_CONTACT_FEEDBACK_RE = re.compile(
    r'(接触阴影|接触|受力|形变|凹陷|回弹|重心|手腕|指腹|压紧|紧握|水花|反光|边缘遮挡|physical_feedback|contact_zone|interaction_anchor)',
    re.IGNORECASE,
)
_ANIME_ABSTRACT_PERF_RE = re.compile(
    r'(表情(?:生动|丰富|自然|饱满|到位|鲜活|细腻|传神|有张力)|动作生动|有生命力|表演生动|神态生动|演技自然|情绪饱满|表情变化|微表情变化)',
    re.IGNORECASE,
)
_ANIME_FACE_OCCLUDED_RE = re.compile(
    r'(遮挡(?:人脸|脸部|下半张脸|眉眼)|挡住(?:人脸|脸部|下半张脸|口鼻|眉眼)|看不清(?:脸|表情|五官))',
    re.IGNORECASE,
)
_ANIME_CONCRETE_EXPR_RE = re.compile(
    r'(偏眼|斜眼|眼神(?:一凛|骤缩|锁|扫|抬|落|定|转|追)|双瞳|瞳孔(?:收缩|骤缩|微张)|压眉|皱眉|挑眉|蹙眉|眉峰|'
    r'睁大眼|眯眼|咬牙|紧咬|抿唇|嘴角(?:上扬|微扬|紧绷|抽动)|冷笑|微笑|大笑|露齿|怒吼|惊愕|错愕|'
    r'露出眉眼|眉眼清晰|眼角|目光锁|视线先行|先看|先偏眼|'
    r'\bgaze\b|\beye\s+dart\b|\bpupil\b|\bfurrow(?:ed)?\s+brow\b|\bgrit(?:ted)?\s+teeth\b|\bsmirk\b|\bgrin\b)',
    re.IGNORECASE,
)
_CROSS_WORLD_TRANS_CUE_RE = re.compile(
    r'(跨世界(?:转场|切换|破界|切镜)|不同世界(?:切换|转场|切镜)|跨画风(?:转场|切换|破界)|穿镜转场|碎镜转场|'
    r'双画风(?:切换|转场)|(?:无缝)?跨画风转|'
    r'从[^\n，。；;]{1,14}(?:切换|转场|变成|转入)[^\n，。；;]{1,14}(?:漫画|波普|水墨|赛璐璐|粘土|定格|三维|3d|2d|另一世界))',
    re.IGNORECASE,
)
_INTENTIONAL_HARD_CUT_RE = re.compile(
    r'(有意硬切|刻意硬切|直接硬切|硬切到|跳切到|干脆硬切|\bintentional\s+hard\s+cut\b|\bdirect\s+hard\s+cut\b|\bhard\s+cut\s+to\b)',
    re.IGNORECASE,
)
_TRANS_CONTACT_RE = re.compile(
    r'(水面|水洼|积水|镜面|水镜|玻璃|画框|相框|海报|纸面|门框|踏中|踩中|狠踏|踩碎|触碰|点触|刷尖入水|接触点|触发物|'
    r'\bcontact\b|\bsurface\b|\bripple\b|\bmirror\b|\bpuddle\b|\bframe\b)',
    re.IGNORECASE,
)
_TRANS_BREAK_ENTER_RE = re.compile(
    r'(潜入|钻入|穿入|切入水下|水下|冲破|碎裂|炸裂|裂开|撕裂|撕开|破镜|破框|遮挡|擦黑|吞没|穿过镜面|穿过画框|'
    r'\bsubmerge\b|\bshatter\b|\bbreak\s+through\b|\bocclude\b|\bwipe\b|\bcrack\b)',
    re.IGNORECASE,
)
_TRANS_REVEAL_RE = re.compile(
    r'(露出|揭开|显露|展现|展开|撕出|露现|破出|切出新世界|\breveal\b|\buncover\b|\bexpose\b)',
    re.IGNORECASE,
)
_TRANS_CONT_RE = re.compile(
    r'(顺势|冲出|跃出|接续|延续|继续向前|连贯冲刺|动作延续|材质(?:同步|切换)|切换[^\n，。；;]{0,6}(?:材质|网点|墨线|画风)|'
    r'同步转为|网点化|continues?\s+running|material\s+shift|momentum\s+carries)',
    re.IGNORECASE,
)

# Lightweight per-stage supplementary guidance (never crowds out primary domain guides)
_STAGE_GUIDANCE: dict[str, dict[str, str]] = {
    'script': {
        'guide': 'reference/screenwriting-craft',
        'section': '',
        'directive': '剧本阶段先锁人物目标、障碍、可见代价与立意反差，不靠旁白硬灌设定。',
    },
    'storyboard': {
        'guide': 'reference/storyboard-blocking-camera',
        'section': '四、空间场面调度',
        'directive': '分镜阶段先定空间基准、多角度机位动线与每镜单一视觉变化，避免原地站桩。',
    },
    'prompt': {
        'guide': 'reference/prompt-compilation-craft',
        'section': '',
        'directive': '提示词阶段用目标模型原生正向语法落实物理支撑、接触反馈与声画时间线。',
    },
    'edit': {
        'guide': 'editing',
        'section': '',
        'directive': '剪辑阶段以动作发力点、J/L-cut 声桥与快慢反差立节奏，不靠整段匀速加速救节奏。',
    },
    'review': {
        'guide': 'reference/creative-review',
        'section': '',
        'directive': '审片阶段必须静音+有声连续播片核验接触、惯性与因果，禁止拿格式分数代替主观审美。',
    },
}

# Single-source topic registry covering all 12 production genres, 13 style profiles, 6 shot roles,
# 10 playbook genres, and core craft domains.
TOPIC_REGISTRY: dict[str, dict[str, Any]] = {
    'action_kinetics': {
        'title_zh': '动作动力学与追逐打击感',
        'priority': 100,
        'kind': 'craft',
        'preferred_guides': (
            ('reference/storyboard-blocking-camera', '五、动作预演'),
            ('reference/genre-playbooks', '2. 动作 / 冒险 / 追逐'),
            ('reference/director-prompt-architecture', '三、硬核动作物理级模板'),
        ),
        'bm25_query': '动作预演 11环动力链 蓄力 受力 反作用力 追逐 打击感 惯性',
        'libtv_queries': ('打斗', '追逐', '动作', '动漫分镜'),
        'directives': (
            '开场从威胁已逼近的半截动作切入，交代空间距离、攻击路径与失败代价，避免数秒铺垫后再起跑。',
            '关键蹬踏、跃起、格挡必写支撑腿屈膝蓄力、接触点形变反作用（如铁皮凹陷回弹/手腕反震）及头发衣摆惯性滞后。',
            '让摄影机有惯性（滞后急追、过冲回拉、受击震动）而非全程匀速平滑轨道，并用落地缓冲/打滑/喘息交代代价。',
        ),
        'review_questions': (
            '静音连续回看时，能否一眼看出威胁从哪来、慢半拍会有什么后果？',
            '每次起跳、踩踏或格挡，能否指出支撑发力点、接触面形变与附属物惯性滞后？',
            '人物落地或受击后是否出现真实失衡、缓冲与损耗，而非轻飘匀速复位？',
        ),
    },
    'wuxia_martial': {
        'title_zh': '古装武侠与东方动作身段',
        'priority': 96,
        'kind': 'playbook',
        'preferred_guides': (
            ('reference/genre-playbooks', '8. 古装 / 武侠 / 东方动作'),
            ('reference/storyboard-blocking-camera', '八、真人动作戏与武侠打斗铁律'),
        ),
        'bm25_query': '武侠 快慢交响 轻功 拆招 多战区 极速 持久破坏',
        'libtv_queries': ('武侠', '打斗', '动作'),
        'directives': (
            '融合静极而动（眼神/衣袂悬停对峙）与高速拆招的快慢交响，先用中全景交代站位与轻功轨迹再切兵器受击。',
            '多战区纵深推进并保持兵器与环境破坏只增不减，显式锁 1× 真实极速搏杀防莫名慢放。',
        ),
        'review_questions': (
            '是否存在静动反差与清晰身段轨迹，而非碎剪掩盖动作逻辑？',
            '双方攻防是否连续可信且环境破坏跨镜不复位？',
        ),
    },
    'theatrical_anime_craft': {
        'title_zh': '剧场版动漫与 2D 作画节奏',
        'priority': 84,
        'kind': 'genre',
        'preferred_guides': (
            ('reference/styles/anime-mix', '剧场版双极动漫与打击感配方'),
            ('reference/storyboard-blocking-camera', '七、日本动画管线、迪士尼核心法则与 2D 等效表'),
        ),
        'bm25_query': '剧场版 双极 动漫 作画拍数 On 1s 预备动作 跟随动作 2D',
        'libtv_queries': ('动漫分镜', '漫剧', '分镜'),
        'directives': (
            '2D 动画优先用版面占比、前中后层视差、On 1s/2s/3s 拍数反差、预备动作与跟随滞后表现重量感。',
            '表演优先写清可见链条（刺激→眼神先行与眉眼/口角变化→支撑发力与受力回弹→发衣滞后→情绪转折），留出可读近景，不把高密动作、微表情、极端机位与跨界转场挤在同一拍。',
            '文武戏拉开节奏与明暗反差，安静文戏保持克制呼吸与光影层次，不强套武打快切。',
        ),
        'review_questions': (
            '2D 画面是否避免实拍器材穿帮词，并保证关键帧剪影与角色面部表情清晰不被遮挡？',
            '文戏停留与动作爆发之间是否形成明显的快慢和明暗呼吸感？',
            '若缺镜或动作未达成，是否如实标明而非拿已被用户否定的旧路线或转绘衍生片段硬补？',
        ),
    },
    'mixed_media_interaction': {
        'title_zh': '混合媒介与跨画风虚实互动',
        'priority': 88,
        'kind': 'genre',
        'preferred_guides': (
            ('reference/mixed-media-direction', '四、掌心接物、手机边框踩实与虚实合成互动'),
            ('reference/mixed-media-direction', '1. 面向后期的分镜准备字段'),
            ('reference/aesthetic-thinking', ''),
        ),
        'bm25_query': '混合媒介 虚实互动 动作准备 接触锚点 受力反馈 裸片成立',
        'libtv_queries': ('创意', '分镜', '动漫分镜'),
        'directives': (
            '凡跨画风/虚实互动镜头须先明确主道具如何改写行动规则，并落实 prep_action、contact_zone 与 physical_feedback。',
            '跨画风/跨世界转场须写清并核验完整过程：触发接触点 → 镜头进入/遮挡或破裂 → 揭开新世界 → 同一角色动作延续与材质同步切换；同拍多诉求时先减次要动作与机位。',
            '审片时两端风格有变不足以证明转场成立，须在预计与实际发生窗口连续抽帧核查，未拍出如实标未达成，绝不用被否定的旧素材顶替。',
        ),
        'review_questions': (
            '主道具或画风破界是否真正改变了人物下一步行动，而非纯特效装饰？',
            '跨画风/跨世界转场是否在预计与实际窗口连续抽帧核验了接触、进入/破裂、揭开新世界与人物动作材质接续？',
            '跨画风接触边缘、受光方向与前景遮挡在连续播放中是否无穿模与漂浮？',
        ),
    },
    'character_modeling': {
        'title_zh': '3D 角色建模、发丝梳理与布线绑骨',
        'priority': 87,
        'kind': 'craft',
        'preferred_guides': (
            ('reference/character-modeling', '角色建模流程与交付边界'),
            ('reference/cases/character-modeling-a2', ''),
        ),
        'bm25_query': '3D 角色建模 原生发丝梳理 四边面变形笼 布线绑骨 VRM1',
        'libtv_queries': ('角色', '分镜'),
        'directives': (
            '先跑 openedit modeling workflow/inspect/groom/loft/rig-check/verify 完成确定性预检与回执对账，再经官方 Blender Lab MCP 在隔离场景装配与实渲。',
            '严格区分技术可运行、静帧/联系表实物成效与人工审美/真人动作自然度三层结论，FK 验绑通过不代表真人表演自然。',
        ),
        'review_questions': (
            '源工程与只读基线是否零改动，全部贴图与嵌套妆容层是否确认打包且零外链？',
            '发丝主束/飞丝分层、正侧露眼、帽饰求值碰撞与四边笼/稀疏权重是否均有实测回执？',
            '是否如实区分了当前可执行 FK 能力与尚未跑通的动捕/IK/物理参考项？',
        ),
    },
    'dialogue_performance': {
        'title_zh': '人物对白、微表演与口型调度',
        'priority': 86,
        'kind': 'craft',
        'preferred_guides': (
            ('reference/director-prompt-architecture', '二、文戏场记级模板'),
            ('reference/storyboard-blocking-camera', '五、动作预演'),
            ('reference/short-drama', ''),
        ),
        'bm25_query': 'SPEAKER LOCK 口型锁 触发词 听者信息延迟 微表演 停顿 空间基准',
        'libtv_queries': ('短剧', '分镜', '导演'),
        'directives': (
            '多人对话锁死 SPEAKER LOCK（仅当前说话人动口型，其余角色闭口异步微反应），并按触发词后延迟起反应。',
            '用克制微动作与 0.5s 停顿落情绪，避免浮夸油腻表演与 AI 金句腔。',
        ),
        'review_questions': (
            '听者是否在听见关键触发词之后才启动视线或身体反应，且非说话人未误张嘴？',
            '空间左右位置与道具归属手在正反打换向时是否保持物理一致？',
        ),
    },
    'suspense_thriller': {
        'title_zh': '悬疑惊悚信息差调度',
        'priority': 90,
        'kind': 'playbook',
        'preferred_guides': (
            ('reference/genre-playbooks', '1. 悬疑 / 惊悚'),
        ),
        'bm25_query': '悬疑 惊悚 Suspense 桌下炸弹 画外空间 迟到揭示 信息差',
        'libtv_queries': ('悬疑', '短剧', '分镜'),
        'directives': (
            '保持“有线索可推断但尚不足定论”的信息差，善用画外空间、遮挡与迟到揭示（先反应后对象）。',
            '先撤底噪留单一物理声源建立不安，单 Clip 只安排 1 次清晰信息变化。',
        ),
        'review_questions': (
            '观众能否靠画面线索感到危险逼近，而非靠廉价紧张配乐硬催情绪？',
            '角色反应是否按“身体→视线→语言”展开而非提前剧透？',
        ),
    },
    'romance_emotion': {
        'title_zh': '爱情与克制关系调度',
        'priority': 88,
        'kind': 'playbook',
        'preferred_guides': (
            ('reference/genre-playbooks', '3. 爱情 / 关系 / 情感'),
        ),
        'bm25_query': '爱情 关系 未完成动作 距离变化 克制 反应优先',
        'libtv_queries': ('情感', '短剧', '分镜'),
        'directives': (
            '用可观察的距离变化与未完成动作（收回的手、被打断的对视）推进关系，行为早于台词。',
            '禁用廉价旋转逆光慢动作代替真实关系转折，反应镜头优先于说话者。',
        ),
        'review_questions': (
            '关掉台词后，双人距离与手部/视线微动作是否仍能看出关系规则改变了？',
        ),
    },
    'comedy_timing': {
        'title_zh': '喜剧节奏与三拍错位',
        'priority': 88,
        'kind': 'playbook',
        'preferred_guides': (
            ('reference/genre-playbooks', '4. 喜剧 / 黑色幽默'),
        ),
        'bm25_query': '喜剧 三拍法则 停顿 动作错位 稳固全景 Straight Man',
        'libtv_queries': ('喜剧', '短剧', '分镜'),
        'directives': (
            '用稳固中全景保物理因果，严格执行“事实发生→停顿→反应”与三拍递进，角色必须当真。',
            '提示词禁写“搞笑地”，改为精确可摄的动作错位并留足停顿帧。',
        ),
        'review_questions': (
            '笑点是否来自结构落差与精确停顿，而非浮夸挤眉弄眼或滑稽音效？',
        ),
    },
    'horror_supernatural': {
        'title_zh': '恐怖怪奇与反常静默',
        'priority': 88,
        'kind': 'playbook',
        'preferred_guides': (
            ('reference/genre-playbooks', '5. 恐怖 / 怪奇 / 超自然'),
        ),
        'bm25_query': '恐怖 怪奇 不可控感 画外空间 反常静默 异常源',
        'libtv_queries': ('悬疑', '恐怖', '分镜'),
        'directives': (
            '坚持部分可见+部分不可见，用受限视线、遮挡/影子和单 Clip 1 个可命名异常代替全屏畸变怪物。',
            '先建稳定底噪再抽一层造反常静默，强释放后必留回落段。',
        ),
        'review_questions': (
            '恐惧是否由空间方位与不可控规则建立，而非孤立突脸惊吓？',
        ),
    },
    'crime_procedural': {
        'title_zh': '犯罪警匪与程序因果',
        'priority': 88,
        'kind': 'playbook',
        'preferred_guides': (
            ('reference/genre-playbooks', '6. 犯罪 / 警匪 / 程序'),
        ),
        'bm25_query': '犯罪 警匪 程序 因果 证据 观察 推断 职业克制',
        'libtv_queries': ('刑侦', '悬疑', '短剧'),
        'directives': (
            '按“观察→推断→行动→后果”推进，用稳定客观机位与细节特写（门锁/物件交接）锚定可追溯因果。',
            '避开 AI 生成可读证件或密字屏幕，改拍递物、查看与收起的职业动作。',
        ),
        'review_questions': (
            '每一步行动与证据交接是否环环相扣且保持职业克制？',
        ),
    },
    'scifi_fantasy': {
        'title_zh': '科幻奇幻冰山法则与尺度反差',
        'priority': 88,
        'kind': 'playbook',
        'preferred_guides': (
            ('reference/genre-playbooks', '7. 科幻 / 奇幻'),
        ),
        'bm25_query': '科幻 奇幻 冰山原则 巨物感 比例反差 局部接口',
        'libtv_queries': ('科幻', '分镜', '导演'),
        'directives': (
            '遵循 5%/95% 冰山法则，用磨损器物、日常规则冲突与前景微小人类剪影对比巨构建立尺度感。',
            '严禁开场长旁白或字幕墙灌设定，用清晰人物参照与低频机械底噪传达世界观。',
        ),
        'review_questions': (
            '世界观是否通过器物痕迹与人物比例自然透出，而非靠旁白硬解释？',
        ),
    },
    'commercial_showcase': {
        'title_zh': '商业展示与品牌视觉质感',
        'priority': 80,
        'kind': 'genre',
        'preferred_guides': (
            ('reference/styles/commercial', ''),
            ('reference/aigc-production-workflows', ''),
        ),
        'bm25_query': '商业展示 品牌质感 动势优先 黄金3秒 接触阴影',
        'libtv_queries': ('广告', '产品', '宣传片'),
        'directives': (
            '明确主体识别、材质反射与使用前后可见状态变化，避免空洞平拍或死板逐镜 I2V 锁帧。',
        ),
        'review_questions': (
            '主体轮廓、材质高光与接触阴影在连续镜头中是否保持真实一致？',
        ),
    },
    'product_hardware_3c': {
        'title_zh': '3C 硬件与产品演示证据链',
        'priority': 84,
        'kind': 'genre',
        'preferred_guides': (
            ('reference/product-promo', ''),
            ('reference/launch-choreography', ''),
        ),
        'bm25_query': '产品宣传片 3C 硬件 黄金3秒 可见结果 接触阴影 密字',
        'libtv_queries': ('产品', '广告', '宣传片'),
        'directives': (
            '黄金 3 秒给静音可读视觉钩子，产品交互必写清实体支撑面、接触阴影与使用前后可见状态变化。',
            '密字包装与屏幕 UI 先走 2K 验字或后期回贴，避免全片逐镜 I2V 僵化锁帧。',
        ),
        'review_questions': (
            '演示镜头是否呈现了真实触碰阴影与立即可见的功能结果，而非空转展示？',
        ),
    },
    'tabletop_beauty_food': {
        'title_zh': '美食美妆与桌面微距流体动势',
        'priority': 86,
        'kind': 'genre',
        'preferred_guides': (
            ('reference/genre-playbooks', '9. 桌面微距广告 / 美食美妆'),
            ('reference/aigc-production-workflows', ''),
        ),
        'bm25_query': '桌面微距 美食 美妆 探针镜头 高速升格 流体 T2V R2V',
        'libtv_queries': ('广告', '产品', '美食'),
        'directives': (
            '走动势优先流（感官流体优先 T2V、产品交互走资产 R2V），善用探针镜头、高速升格与轮廓扫光表现质地重量。',
            '产品与液滴/食物必有真实物理接触与阴影反馈，保留 3–4.5s 感官停留。',
        ),
        'review_questions': (
            '流体、肌理或飞溅升格是否具有真实表面张力与食欲/质感诱惑，而非塑料僵硬？',
        ),
    },
    'automotive_motion': {
        'title_zh': '汽车载具动态与轮地接触',
        'priority': 86,
        'kind': 'genre',
        'preferred_guides': (
            ('reference/styles/commercial', ''),
            ('reference/aigc-production-workflows', ''),
        ),
        'bm25_query': '汽车 商业展示 动势优先 T2V R2V 车身反光 质感',
        'libtv_queries': ('汽车', '广告', '产品'),
        'directives': (
            '用轮地接触阴影、悬架压低/侧倾与车身连续环境反光建立重量与速度，优先 T2V 释放行驶动势、R2V 锁车标外形。',
            '区分低角贴地速度镜与静谧内饰材质特写，避免车身比例在转弯中漂移。',
        ),
        'review_questions': (
            '车轮与路面接触阴影、悬架重心转移和车身环境反射在连续行驶中是否一致？',
        ),
    },
    'fashion_luxury_texture': {
        'title_zh': '时尚奢品材质与布料动态',
        'priority': 84,
        'kind': 'genre',
        'preferred_guides': (
            ('reference/styles/commercial', ''),
            ('reference/cinematography-lighting-filters', ''),
        ),
        'bm25_query': '时尚 奢品 商业展示 光影 材质 质感 调色',
        'libtv_queries': ('时尚', '广告', '光影'),
        'directives': (
            '聚焦织物垂坠惯性、金属/肌肤高光过渡与克制构图留白，避免过度磨皮成 AI 塑料肤质。',
            '混合高精度静帧/3D 材质特写与自然步态 R2V，控制色温统一。',
        ),
        'review_questions': (
            '面料重量、肤质肌理与光影层次是否保持高级克制，无廉价过曝或塑料感？',
        ),
    },
    'corporate_brand': {
        'title_zh': '企业形象片行动与状态变化',
        'priority': 82,
        'kind': 'genre',
        'preferred_guides': (
            ('reference/corporate-promo', ''),
            ('reference/styles/commercial', ''),
        ),
        'bm25_query': '企业宣传片 组织行动 状态变化 硬切 避免回弹',
        'libtv_queries': ('宣传片', '广告', '导演'),
        'directives': (
            '围绕具体组织行动与前后状态变化组织段落，硬切占比高、忌 A→B→A 情绪回弹与空洞口号堆砌。',
            '人物操作、产线运转与结果交付须形成可验证的因果链。',
        ),
        'review_questions': (
            '每个段落是否展现了真实动作与结果变化，而非空镜头配口号？',
        ),
    },
    'documentary_interview': {
        'title_zh': '纪录片与访谈伦理节奏',
        'priority': 86,
        'kind': 'genre',
        'preferred_guides': (
            ('reference/styles/documentary', ''),
        ),
        'bm25_query': '纪录片 访谈 双栏 档案 重演 分离 纸上剪辑',
        'libtv_queries': ('纪录片', '访谈', '分镜'),
        'directives': (
            '严格分离真实档案/口述史料与情景重演，严禁用 AI 生成影像冒充真实史料，重演须清晰标注。',
            '用 J/L-cut 声桥串联访谈气口与证据画面，保留真实思考停顿。',
        ),
        'review_questions': (
            '档案素材与重演画面是否视觉区分清楚，访谈气口与画面证据是否自然咬合？',
        ),
    },
    'explainer_knowledge': {
        'title_zh': '知识解说、科普与口播证据流',
        'priority': 85,
        'kind': 'genre',
        'preferred_guides': (
            ('reference/styles/explainer', ''),
            ('reference/collage-broll', ''),
            ('reference/manim', ''),
        ),
        'bm25_query': '讲解 解说 科普 证据型 B-roll 模式刷新 拼贴 公式 Manim',
        'libtv_queries': ('科普', '口播', '分镜'),
        'directives': (
            '每 8–15 秒做模式刷新，所有原理/数据结论须配可见证据画面（图示、实测对比、B-roll 或公式动画）。',
            '避免廉价圆角 UI 盒与简化失真，竖屏内容严格避开平台上下交互遮挡区。',
        ),
        'review_questions': (
            '每个核心论点出现时，画面是否给出同步的视觉证据而非干讲？',
        ),
    },
    'music_video_trailer': {
        'title_zh': 'MV 音乐视觉与预告片节奏编排',
        'priority': 84,
        'kind': 'genre',
        'preferred_guides': (
            ('reference/genre-playbooks', '10. MV 音乐视觉片'),
            ('reference/camera-transitions-rhythm', ''),
        ),
        'bm25_query': 'MV 音乐视觉 预告片 乐句 高密蓄力 抽空停顿 节奏反差',
        'libtv_queries': ('预告片', 'MV', '分镜'),
        'directives': (
            '严格按乐句/情绪波峰谷排布剪辑密度，高潮前留 0.5–1.5s 抽空蓄力再重砸落点，拒绝整片平均碎切。',
            '预告片保持前 5 秒冷钩子、零重复源片与气口完整对白。',
        ),
        'review_questions': (
            '剪辑密度是否随乐句/情绪形成明显的蓄力、留白与爆发落差？',
        ),
    },
    'vlog_travel': {
        'title_zh': 'Vlog 与旅行空间叙事',
        'priority': 80,
        'kind': 'genre',
        'preferred_guides': (
            ('reference/styles/vlog', ''),
        ),
        'bm25_query': 'Vlog 旅行 空间移动 同期声 情绪呼吸',
        'libtv_queries': ('Vlog', '旅行', '分镜'),
        'directives': (
            '用出发→途中→抵达的空间移动线索和真实环境同期声串联段落，保留自然生活气口与节奏呼吸。',
        ),
        'review_questions': (
            '观众能否顺着空间移动和真实环境音进入现场，而非零碎风景拼接？',
        ),
    },
    'camera_blocking_oner': {
        'title_zh': '运镜调度、空间轴线与一镜到底',
        'priority': 74,
        'kind': 'craft',
        'preferred_guides': (
            ('reference/storyboard-blocking-camera', '三、运动能量分配与运镜四时相'),
            ('reference/storyboard-blocking-camera', '四、空间场面调度'),
            ('reference/camera-transitions-rhythm', ''),
        ),
        'bm25_query': '运镜 调度 180度 空间基准 一镜到底 前景遮挡 转场 连接',
        'libtv_queries': ('一镜到底', '运镜', '分镜'),
        'directives': (
            '运镜必须服务于人物动机与空间因果（单轨迹为主），绕拍或遮挡换向时锁定世界坐标不翻轴。',
            '一镜到底与动作戏叠加时，优先确保主体力学与危险因果，不得为求轨迹平滑牺牲爆发与重量感。',
        ),
        'review_questions': (
            '镜头运动是否由人物动作或信息揭示驱动，而非无目的滑行？',
            '绕拍、前景遮挡或切镜后，人物左右站位与空间方向是否仍一眼清晰？',
        ),
    },
    'lighting_atmosphere': {
        'title_zh': '光影布光、色温与材质反光',
        'priority': 68,
        'kind': 'craft',
        'preferred_guides': (
            ('reference/cinematography-lighting-filters', ''),
        ),
        'bm25_query': '光影 轮廓光 补光 色温 材质反光 暗部 调色 滤镜',
        'libtv_queries': ('光影',),
        'directives': (
            '明确单一主光方向、冷暖对比与不同材质反光差异，遮挡致暗时保持主光源方向与曝光基准恒定。',
            '光影参数不可挤占核心动作与表演篇幅。',
        ),
        'review_questions': (
            '跨镜或遮挡前后主光方向、色温与关键高光材质是否保持同源一致？',
        ),
    },
    'audio_sound_rhythm': {
        'title_zh': '声场、物理拟音与静默反差',
        'priority': 70,
        'kind': 'craft',
        'preferred_guides': (
            ('reference/creative-knowledge-audio', ''),
            ('reference/camera-transitions-rhythm', ''),
        ),
        'bm25_query': '声桥 J-cut L-cut 拟音 环境底噪 抽声 静默 响度',
        'libtv_queries': ('分镜',),
        'directives': (
            '以真实材质声与环境底噪立空间，关键高潮前用短暂抽声留白制造落差，动作重音与接触帧严格对齐。',
        ),
        'review_questions': (
            '拟音质地是否匹配画面材质，且声画在接触瞬间精准同步不发飘？',
        ),
    },
    'captions_motion_gfx': {
        'title_zh': '字幕排印与无框动效叠层',
        'priority': 68,
        'kind': 'craft',
        'preferred_guides': (
            ('reference/ae-motion-craft', ''),
            ('reference/text-in-scene', ''),
        ),
        'bm25_query': '字幕 排版 无框 动效 透明叠层 视觉吃进画面',
        'libtv_queries': ('分镜',),
        'directives': (
            '动效与文字需贴合画面母题和自然空间留白，避开廉价网页 UI 边框盒与平台遮挡安全区。',
        ),
        'review_questions': (
            '文字与叠层是否不遮挡主体视线、阅读时长充裕且与画面风格统一？',
        ),
    },
    'general_story_craft': {
        'title_zh': '通用叙事因果与导演审美底线',
        'priority': 50,
        'kind': 'fallback',
        'preferred_guides': (
            ('planning', '导演审美思维'),
            ('reference/aesthetic-thinking', ''),
            ('reference/creative-knowledge-story', ''),
        ),
        'bm25_query': '审美思维 母题 裸片成立 人物 目标 障碍 代价 因果',
        'libtv_queries': ('分镜', '导演'),
        'directives': (
            '先明确 1 秒视觉刺点、人物目标/障碍/代价与贯穿母题，通过“裸片成立测试”后再叠加技巧包装。',
        ),
        'review_questions': (
            '去掉所有花哨包装后，单看连续画面与声音，观众能否立刻看懂发生了什么？',
        ),
    },
}

_GENRE_DEFAULT_TOPICS: dict[str, tuple[str, ...]] = {
    'beauty_cosmetics': ('tabletop_beauty_food', 'lighting_atmosphere'),
    'food_beverage': ('tabletop_beauty_food', 'lighting_atmosphere'),
    'hardware_3c': ('product_hardware_3c', 'lighting_atmosphere'),
    'fashion_luxury': ('fashion_luxury_texture', 'lighting_atmosphere'),
    'automotive_brand': ('automotive_motion', 'camera_blocking_oner'),
    'short_drama': ('dialogue_performance', 'camera_blocking_oner'),
    'ai_comic_drama': ('theatrical_anime_craft', 'dialogue_performance'),
    'theatrical_anime': ('theatrical_anime_craft', 'lighting_atmosphere'),
    'ecommerce_ugc': ('explainer_knowledge', 'product_hardware_3c'),
    'corporate_promo': ('corporate_brand', 'camera_blocking_oner'),
    'explainer_mv_trailer': ('music_video_trailer', 'explainer_knowledge'),
    'mixed_media': ('mixed_media_interaction', 'camera_blocking_oner'),
}

# Neutral profile defaults used ONLY when no more specific genre was given
_STYLE_PROFILE_TOPICS: dict[str, tuple[str, ...]] = {
    'anime_mix': ('theatrical_anime_craft', 'music_video_trailer'),
    'lyrical_mv': ('music_video_trailer', 'romance_emotion'),
    'vlog': ('vlog_travel', 'audio_sound_rhythm'),
    'explainer_vertical': ('explainer_knowledge', 'captions_motion_gfx'),
    'commercial': ('commercial_showcase', 'lighting_atmosphere'),
    'documentary': ('documentary_interview', 'audio_sound_rhythm'),
    'short_drama': ('dialogue_performance', 'camera_blocking_oner'),
    'corporate_promo': ('corporate_brand', 'camera_blocking_oner'),
    'product_promo': ('commercial_showcase', 'product_hardware_3c'),
    'explainer_horizontal': ('explainer_knowledge', 'captions_motion_gfx'),
    'cinema_trailer': ('music_video_trailer', 'audio_sound_rhythm'),
    'motion_showreel': ('music_video_trailer', 'camera_blocking_oner'),
    'theatrical_anime': ('theatrical_anime_craft', 'lighting_atmosphere'),
}

_SHOT_ROLE_TOPICS: dict[str, tuple[str, ...]] = {
    'sensory_broll': ('tabletop_beauty_food', 'lighting_atmosphere'),
    'product_action': ('product_hardware_3c',),
    'hero_packshot': ('commercial_showcase', 'lighting_atmosphere'),
    'dialogue_continuity': ('dialogue_performance',),
    'performance_ugc': ('explainer_knowledge',),
    'complex_vfx': ('mixed_media_interaction', 'camera_blocking_oner'),
}

_GENRE_ALIAS_MAP = {
    'mixed-media': 'mixed_media',
    'mixedmedia': 'mixed_media',
}


def _detect_negations(text: str) -> set[str]:
    """Return topic IDs explicitly excluded by user negation phrases."""
    raw = str(text or '')
    blocked: set[str] = set()
    if _NEGATED_ACTION_RE.search(raw):
        blocked.update({'action_kinetics', 'wuxia_martial'})
    if _NEGATED_DIALOGUE_RE.search(raw):
        blocked.add('dialogue_performance')
    if _NEGATED_CAPTION_RE.search(raw):
        blocked.add('captions_motion_gfx')
    return blocked


def _scrub_for_detection(text: str) -> str:
    """Remove negated clauses, static ref phrases, and URLs/paths."""
    cleaned = _URL_OR_PATH_RE.sub(' ', str(text or ''))
    cleaned = _NEGATED_ACTION_RE.sub(' ', cleaned)
    cleaned = _NEGATED_DIALOGUE_RE.sub(' ', cleaned)
    cleaned = _NEGATED_CAPTION_RE.sub(' ', cleaned)
    cleaned = _NEGATED_AUDIO_RE.sub(' ', cleaned)
    cleaned = _STATIC_REF_PHRASES_RE.sub(' ', cleaned)
    return cleaned


def _scrub_action_only(text: str) -> str:
    """Scrub camera-only phrases and live-action labels so they are not misread as physical action."""
    cleaned = _scrub_for_detection(text)
    cleaned = _LIVE_ACTION_META_RE.sub(' ', cleaned)
    return _CAMERA_ONLY_PHRASES_RE.sub(' ', cleaned)


def _sanitize_evidence_tag(value: str) -> str:
    cleaned = _URL_OR_PATH_RE.sub('', str(value or '')).strip()
    cleaned = re.sub(r'\s+', ' ', cleaned)
    return cleaned[:48]


def _extract_shot_texts(shot: dict[str, Any]) -> tuple[str, str]:
    """Return (non_dialogue_text, dialogue_text) from allowed structured shot fields (omitting title)."""
    non_dlg_parts: list[str] = []
    dlg_parts: list[str] = []
    for field in _ALLOWED_SHOT_TEXT_FIELDS:
        val = shot.get(field)
        if isinstance(val, str) and val.strip():
            non_dlg_parts.append(val.strip())
    raw_dlg = shot.get('dialogue')
    if isinstance(raw_dlg, str) and raw_dlg.strip():
        dlg_parts.append(raw_dlg.strip())
    timeline = shot.get('shots_timeline')
    if isinstance(timeline, list):
        for seg in timeline[:12]:
            if isinstance(seg, str) and seg.strip():
                non_dlg_parts.append(seg.strip())
            elif isinstance(seg, dict):
                for k in ('time', 'action', 'camera', 'sfx', 'beat', 'prompt'):
                    v = seg.get(k)
                    if isinstance(v, str) and v.strip():
                        non_dlg_parts.append(v.strip())
                dv = seg.get('dialogue')
                if isinstance(dv, str) and dv.strip():
                    dlg_parts.append(dv.strip())
    return '\n'.join(non_dlg_parts), '\n'.join(dlg_parts)


def _extract_shot_text(shot: dict[str, Any]) -> str:
    """Compatibility helper returning combined safe shot text."""
    non_dlg, dlg = _extract_shot_texts(shot)
    return '\n'.join(p for p in (non_dlg, dlg) if p)


def _extract_plan_context(plan: dict[str, Any] | None) -> tuple[str, list[str], str]:
    """Extract (primary_notes_text, explicit_topic_tags, weak_plan_name) — never reading media filenames."""
    if not isinstance(plan, dict):
        return '', [], ''
    parts: list[str] = []
    tagged_topics: list[str] = []
    for note in (plan.get('notes') or [])[:12]:
        if isinstance(note, str) and note.strip():
            sn = note.strip()
            if re.match(r'^(?:edit_intent|try_edit_recipe|try_edit_meta|try_edit_audio)\s*[:=]', sn, re.IGNORECASE):
                continue
            parts.append(sn)
    for clip in (plan.get('clips') or [])[:40]:
        if not isinstance(clip, dict):
            continue
        reason = clip.get('reason')
        if isinstance(reason, str) and reason.strip():
            parts.append(reason.strip())
        for note in (clip.get('notes') or [])[:10]:
            if not isinstance(note, str) or not note.strip():
                continue
            s = note.strip()
            m = re.match(r'^knowledge_topics\s*=\s*(.+)$', s)
            if m:
                for tok in re.split(r'[\s,]+', m.group(1).strip()):
                    if tok in TOPIC_REGISTRY and tok not in tagged_topics:
                        tagged_topics.append(tok)
                continue
            if re.match(r'^(?:edit_intent|try_edit_recipe|try_edit_meta|try_edit_audio)\s*[:=]', s, re.IGNORECASE):
                continue
            if not re.match(r'^S?\w+\s*/\s*V\d+$', s):
                parts.append(s)
    weak_name = str(plan.get('name') or '').strip() if isinstance(plan.get('name'), str) else ''
    return '\n'.join(parts), tagged_topics, weak_name


def _detect_content_topics(
    text: str,
    *,
    dialogue_text: str = '',
    medium: str | None = None,
) -> tuple[list[str], list[str], set[str]]:
    """Detect explicit scene/domain topics from content text with negation & false-positive guards."""
    raw = str(text or '')
    dlg_raw = str(dialogue_text or '')
    negated = _detect_negations(f'{raw}\n{dlg_raw}')
    if not raw.strip() and not dlg_raw.strip():
        topics = ['theatrical_anime_craft'] if str(medium or '').strip().lower() == '2d_anime' else []
        ev = ['medium:2d_anime'] if topics else []
        return topics, ev, negated

    general_clean = _scrub_for_detection(raw)
    action_clean = _scrub_action_only(raw)
    matched: list[str] = []
    evidence: list[str] = []

    def _add(topic_id: str, label: str):
        if topic_id in negated:
            return
        if topic_id not in matched:
            matched.append(topic_id)
        tag = _sanitize_evidence_tag(label)
        if tag and tag not in evidence:
            evidence.append(tag)

    # 1. Explicit physical action (scanned ONLY on non-dialogue action text!)
    act_hits = [m.group(0) for m in _ACTION_KINETICS_CUE_RE.finditer(action_clean)]
    if act_hits:
        uniq = list(dict.fromkeys(h.strip() for h in act_hits if h.strip()))[:3]
        _add('action_kinetics', f"action_cue:{'/'.join(uniq)}")

    # 2. Structured dialogue field triggers dialogue_performance even without literal "对白"
    if dlg_raw.strip() and not _NEGATED_DIALOGUE_RE.search(dlg_raw):
        _add('dialogue_performance', 'field:dialogue')

    # 3. Other content-driven topics
    detectors = (
        ('wuxia_martial', _WUXIA_CUE_RE, 'wuxia_cue'),
        ('mixed_media_interaction', _MIXED_MEDIA_CUE_RE, 'mixed_media_cue'),
        ('character_modeling', _CHARACTER_MODELING_CUE_RE, 'modeling_cue'),
        ('suspense_thriller', _SUSPENSE_CUE_RE, 'suspense_cue'),
        ('romance_emotion', _ROMANCE_CUE_RE, 'romance_cue'),
        ('comedy_timing', _COMEDY_CUE_RE, 'comedy_cue'),
        ('horror_supernatural', _HORROR_CUE_RE, 'horror_cue'),
        ('crime_procedural', _CRIME_CUE_RE, 'crime_cue'),
        ('scifi_fantasy', _SCIFI_CUE_RE, 'scifi_cue'),
        ('tabletop_beauty_food', _TABLETOP_CUE_RE, 'tabletop_cue'),
        ('automotive_motion', _AUTOMOTIVE_CUE_RE, 'auto_cue'),
        ('product_hardware_3c', _HARDWARE_3C_CUE_RE, 'product_cue'),
        ('fashion_luxury_texture', _FASHION_CUE_RE, 'fashion_cue'),
        ('corporate_brand', _CORPORATE_CUE_RE, 'corporate_cue'),
        ('documentary_interview', _DOCUMENTARY_CUE_RE, 'doc_cue'),
        ('explainer_knowledge', _EXPLAINER_CUE_RE, 'explainer_cue'),
        ('music_video_trailer', _MV_TRAILER_CUE_RE, 'mv_trailer_cue'),
        ('vlog_travel', _VLOG_CUE_RE, 'vlog_cue'),
        ('dialogue_performance', _DIALOGUE_CUE_RE, 'dialogue_cue'),
        ('theatrical_anime_craft', _ANIME_CUE_RE, 'anime_cue'),
        ('camera_blocking_oner', _CAMERA_ONER_CUE_RE, 'camera_cue'),
        ('lighting_atmosphere', _LIGHTING_CUE_RE, 'lighting_cue'),
        ('audio_sound_rhythm', _AUDIO_CUE_RE, 'audio_cue'),
        ('captions_motion_gfx', _CAPTION_GFX_CUE_RE, 'caption_cue'),
    )
    for tid, pattern, prefix in detectors:
        m = pattern.search(general_clean)
        if m:
            hit = (m.group(1) if m.lastindex and m.group(1) else m.group(0)).strip()
            _add(tid, f'{prefix}:{hit}')

    if str(medium or '').strip().lower() == '2d_anime':
        _add('theatrical_anime_craft', 'medium:2d_anime')

    return matched, evidence, negated


def _check_observable_gaps(
    text: str,
    active_topics: list[str],
    *,
    genre: str | None = None,
    duration: float | None = None,
    stage: str = 'prompt',
) -> list[str]:
    """Emit specific, high-confidence advisory warnings for objectively observable craft gaps."""
    raw = str(text or '').strip()
    if not raw or stage in ('script', 'edit', 'review'):
        return []
    warnings: list[str] = []
    action_clean = _scrub_action_only(raw)
    general_clean = _scrub_for_detection(raw)

    # 1. Action kinetics observable gaps
    if 'action_kinetics' in active_topics:
        if not _INTENTIONAL_SLOW_OPEN_RE.search(raw):
            markers = list(_TIME_SEG_MARKER_RE.finditer(raw))
            if len(markers) >= 2:
                first_action_start = None
                for idx, m in enumerate(markers):
                    start_s = float(m.group(1))
                    body_end = markers[idx + 1].start() if idx + 1 < len(markers) else len(raw)
                    body = raw[m.end():body_end]
                    if _ACTION_EVENT_RE.search(_scrub_action_only(body)):
                        first_action_start = start_s
                        break
                if first_action_start is not None and first_action_start >= 2.5:
                    warnings.append(
                        f'Action opening-delay warning: chase/action conflict first begins at {first_action_start:g}s '
                        f'(0–{first_action_start:g}s is buildup); cut into half-action or land the initial threat within 1s '
                        f'unless intentional slow-burn ("刻意慢热") is desired.'
                    )

        has_high_kinetic = bool(re.search(
            r'(追逐|跑酷|起跑|狂奔|冲刺|急刹|蹬|踩踏|狠踏|腾跃|飞跃|跃起|弹跃|起跳|格开|格挡|截击|反抽|扑向|'
            r'\bchase\b|\bparkour\b|\bparry\b|\bleap\b|\bstomp\b)',
            action_clean,
            re.IGNORECASE,
        ))
        if has_high_kinetic and not _ANTICIPATION_SUPPORT_RE.search(action_clean):
            warnings.append(
                'Action anticipation/weight warning: chase/stomp/parry prompt lacks concrete body preparation '
                '(support leg crouch, weight compression, hip/shoulder coil, or foot-plant anticipation) and risks looking floaty.'
            )

        if has_high_kinetic and not _SUBJECT_REACTION_INERTIA_RE.search(action_clean):
            warnings.append(
                'Action reaction/inertia warning: prompt lacks subject/surface physical reaction, inertia follow-through, '
                'or visible recovery/cost (surface dent/rebound, wrist recoil, skid/stagger recovery, or trailing fabric/hair lag; '
                'camera motion or sparks alone do not supply physical weight).'
            )

        if _UNIFORM_CAMERA_DAMPEN_RE.search(raw) and not _INTENTIONAL_STEADY_CAM_RE.search(raw):
            warnings.append(
                'Action camera-inertia warning: local uniform/smooth tracking segments ("匀速前推/匀速前压/平滑弧线/稳占") '
                'can dampen relative speed and impact force; contrast speed with lag/catch-up or overshoot unless steady tracking is intentional.'
            )

    # 2. Mixed-media virtual/real physical contact without physical anchor/feedback
    if 'mixed_media_interaction' in active_topics:
        if _MIXED_INTERACT_ACTION_RE.search(general_clean) and not _MIXED_CONTACT_FEEDBACK_RE.search(general_clean):
            warnings.append(
                'Mixed-media contact warning: virtual-real interaction lacks explicit contact shadow, grip/surface deformation, '
                'or physical feedback (define contact_zone and physical_feedback to prevent floating overlays).'
            )

    # 3. Multi-person dialogue without listener reaction / lip-lock
    if 'dialogue_performance' in active_topics:
        if _MULTI_PERSON_DLG_RE.search(general_clean) and not _DLG_REACTION_LOCK_RE.search(general_clean):
            warnings.append(
                'Dialogue reaction/speaker-lock warning: multi-person dialogue prompt lacks listener reaction timing '
                'or SPEAKER LOCK (closed-mouth non-speakers + post-trigger gaze/pause response).'
            )

    # 4. 3C / product demo without visible usage result or contact shadow
    if 'product_hardware_3c' in active_topics and genre != 'beauty_cosmetics':
        if _PRODUCT_DEMO_CUE_RE.search(general_clean) and not _PRODUCT_RESULT_CONTACT_RE.search(general_clean):
            warnings.append(
                'Product demo evidence warning: product demonstration lacks physical contact shadow or visible '
                'usage state change/result (avoid abstract feature-claim phrasing).'
            )

    # 5. Documentary mixing archive footage + reenactment without separation/labeling
    if 'documentary_interview' in active_topics:
        if (
            _DOC_ARCHIVE_RE.search(general_clean)
            and _DOC_REENACT_RE.search(general_clean)
            and not _DOC_SEPARATION_RE.search(general_clean)
        ):
            warnings.append(
                'Documentary archive/reenactment warning: prompt mixes archival footage and reenactment without '
                'explicit visual separation or labeling ("情景重演"); never let AI impersonate historical archive.'
            )

    # 6. Explainer making claim/mechanism without visible visual evidence/diagram/demo
    if 'explainer_knowledge' in active_topics:
        if _EXPLAINER_CLAIM_RE.search(general_clean) and not _EXPLAINER_EVIDENCE_RE.search(general_clean):
            warnings.append(
                'Explainer visual-evidence warning: explanatory claim lacks paired visual proof '
                '(diagram, waveform, real comparison demo, or evidence B-roll).'
            )

    # 7. Anime character performance / face readability advisory check
    is_anime_ctx = (
        'theatrical_anime_craft' in active_topics
        or genre in ('theatrical_anime', 'ai_comic_drama', 'anime_mix')
    )
    if is_anime_ctx:
        has_occluded_face = bool(_ANIME_FACE_OCCLUDED_RE.search(general_clean))
        has_abstract_perf = bool(_ANIME_ABSTRACT_PERF_RE.search(general_clean))
        has_concrete_expr = bool(_ANIME_CONCRETE_EXPR_RE.search(general_clean))
        if has_occluded_face or (has_abstract_perf and not has_concrete_expr):
            warnings.append(
                'Anime performance/expression warning: prompt asks for expressive acting or obscures the face without '
                'concrete readable cues; replace abstract terms with stimulus -> gaze-first eye/brow/mouth change -> '
                'support/recoil -> hair/cloth lag in a readable close/medium framing '
                '(e.g. "侧近景露出眉眼，听见破空声先偏眼，压眉咬牙，格挡后腕部回弹").'
            )

    # 8. Cross-world / cross-style continuous transition bridge check
    if _CROSS_WORLD_TRANS_CUE_RE.search(general_clean) and not _INTENTIONAL_HARD_CUT_RE.search(general_clean):
        stage_hits = {
            'trigger_contact': bool(_TRANS_CONTACT_RE.search(general_clean)),
            'entry_or_break': bool(_TRANS_BREAK_ENTER_RE.search(general_clean)),
            'new_world_reveal': bool(_TRANS_REVEAL_RE.search(general_clean)),
            'motion_and_material_continuation': bool(_TRANS_CONT_RE.search(general_clean)),
        }
        missing_stages = [k for k, ok in stage_hits.items() if not ok]
        if (not stage_hits['entry_or_break']) or sum(stage_hits.values()) < 3:
            warnings.append(
                f'Cross-world transition warning: cross-world/cross-style transition lacks concrete bridge stages '
                f'(missing: {", ".join(missing_stages)}); specify trigger contact -> lens entry/occlusion/break -> '
                f'new-world reveal -> continuous character motion & material shift '
                f'(different start/end styles alone do not prove the transition happened).'
            )

    return list(dict.fromkeys(warnings))


def _build_free_text_query(text: str) -> str:
    """Build a compact <=220-char BM25 query sampling head, middle, and tail of long prompts."""
    cleaned = _scrub_for_detection(text)
    cleaned = re.sub(r'[【】\[\]（）()《》“”"\'：:；;，,。、！？!?]+', ' ', cleaned)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    if not cleaned:
        return ''
    if len(cleaned) <= 200:
        return cleaned
    n = len(cleaned)
    head = cleaned[:70].strip()
    mid_start = max(70, (n // 2) - 35)
    mid = cleaned[mid_start:mid_start + 70].strip()
    tail = cleaned[max(mid_start + 70, n - 70):].strip()
    return f'{head} {mid} {tail}'.strip()[:220]


def _is_substantive_line(line: str) -> bool:
    s = line.strip()
    if not s or len(s) < 4:
        return False
    if s in ('---', '***') or s.startswith(('```', '|---', '<!--', 'name:', 'description:')):
        return False
    if s.startswith('|') and s.endswith('|') and s.count('|') >= 3 and re.fullmatch(r'[\|\s:\-]+', s):
        return False
    if re.fullmatch(r'(?:[-*]\s*)?(?:\[[^\]]+\]\([^\)]+\)\s*[｜|/·、]?\s*)+', s):
        return False
    return True


def _lookup_topic_guides(
    api_mod,
    active_topics: list[str],
    free_text: str,
    *,
    stage: str = 'prompt',
    style_profile: str | None = None,
    used_fallback_only: bool = False,
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Retrieve verified guide anchors from cached safe corpus + one dynamic BM25 free-text recall."""
    primary_guides: list[dict[str, Any]] = []
    supporting_excerpts: list[dict[str, Any]] = []
    seen_guide_lines: set[tuple[str, int]] = set()
    seen_primary_guides: set[str] = set()

    all_sections, _, _, _, _ = api_mod._get_knowledge_corpus()
    if not all_sections:
        return 'degraded', [], [], []

    # Direct full-text executable recipe matching independent of 220-char BM25 truncation and _pack_hit.
    full_recipe_text = _URL_OR_PATH_RE.sub(' ', str(free_text or '')).strip()
    matched_recipe_entries, _ = (
        api_mod._matching_executable_recipes(full_recipe_text)
        if full_recipe_text
        else ([], {})
    )
    executable_recipes: list[str] = []
    for rec in matched_recipe_entries:
        rname = rec.get('recipe') if isinstance(rec, dict) else str(rec)
        if rname and rname not in executable_recipes:
            executable_recipes.append(rname)

    negated_catalog_tokens: set[str] = set()
    if full_recipe_text and hasattr(api_mod, 'match_recipe_bindings') and hasattr(api_mod, '_EXECUTABLE_RECIPE_BINDINGS'):
        _, neg_names = api_mod.match_recipe_bindings(full_recipe_text, api_mod._EXECUTABLE_RECIPE_BINDINGS)
        if neg_names:
            for b in api_mod._EXECUTABLE_RECIPE_BINDINGS:
                rname = str(b.get('recipe') or '')
                if rname in neg_names:
                    negated_catalog_tokens.add(rname.casefold())
                    slug = str(b.get('source_slug') or '').casefold()
                    if slug:
                        negated_catalog_tokens.add(slug)

    def _pack_hit(hit: dict[str, Any], why: str) -> dict[str, Any]:
        return {
            'guide': hit['guide'],
            'section': hit['section'],
            'line': int(hit['line']),
            'excerpt': str(hit.get('excerpt') or '')[:220],
            'why': why,
        }

    def _first_substantive_in_sections(sections_list: list[dict[str, Any]], start_idx: int):
        for sec in sections_list[start_idx:]:
            in_frontmatter = (sec['start'] == 1)
            for n, line in sec['body']:
                st = line.strip()
                if in_frontmatter and st == '---':
                    in_frontmatter = False
                    continue
                if in_frontmatter and ':' in st and n <= 8:
                    continue
                if _is_substantive_line(st):
                    return sec, n, st
        sec0 = sections_list[start_idx]
        return sec0, sec0['start'], sec0['raw_head']

    def _resolve_from_corpus(pref_guide: str, pref_sec: str):
        if pref_guide in _EXCLUDED_CREATIVE_GUIDES:
            return None
        matches = [s for s in all_sections if s['guide'] == pref_guide]
        if not matches:
            return None
        if pref_sec:
            idx = next((i for i, s in enumerate(matches) if pref_sec in s['heading']), None)
            if idx is None:
                return None
        else:
            idx = next((i for i, s in enumerate(matches) if not s['heading'].startswith('reference/')), 0)
        sec, hit_line, hit_text = _first_substantive_in_sections(matches, idx)
        return {
            'guide': sec['guide'],
            'section': sec['heading'],
            'line': hit_line,
            'excerpt': hit_text[:220],
            'executable_recipes': [],
        }

    def _resolve_recipe_from_corpus(rec: dict[str, Any]):
        pref_guide = str(rec.get('guide') or '')
        if not pref_guide or pref_guide in _EXCLUDED_CREATIVE_GUIDES:
            return None
        matches = [s for s in all_sections if s['guide'] == pref_guide]
        if not matches:
            return None
        rname = str(rec.get('recipe') or '').casefold()
        slug = str(rec.get('source_slug') or '').casefold()
        chosen_idx = None
        for i, s in enumerate(matches):
            head_norm = s['head_norm']
            if (rname and api_mod._knowledge_match(rname, head_norm)) or (
                slug and api_mod._knowledge_match(slug, head_norm)
            ):
                chosen_idx = i
                break
        if chosen_idx is None:
            for i, s in enumerate(matches):
                body_norm = s['body_norm']
                if (rname and api_mod._knowledge_match(rname, body_norm)) or (
                    slug and api_mod._knowledge_match(slug, body_norm)
                ):
                    chosen_idx = i
                    break
        if chosen_idx is None:
            return None
        sec = matches[chosen_idx]
        hit_line = None
        hit_text = None
        for n, line in sec['body']:
            st = line.strip()
            if not _is_substantive_line(st):
                continue
            line_norm = api_mod._tokenize_text(st)[0]
            if (rname and api_mod._knowledge_match(rname, line_norm)) or (
                slug and api_mod._knowledge_match(slug, line_norm)
            ):
                hit_line, hit_text = n, st
                break
        if hit_line is None:
            sec, hit_line, hit_text = _first_substantive_in_sections(matches, chosen_idx)
        return {
            'guide': sec['guide'],
            'section': sec['heading'],
            'line': hit_line,
            'excerpt': hit_text[:220],
            'executable_recipes': [],
        }

    def _is_negated_catalog_hit(hit: dict[str, Any]) -> bool:
        if not negated_catalog_tokens or hit.get('guide') != 'reference/ec-ae-vfx-catalog':
            return False
        if hit.get('executable_recipes'):
            return False
        sec_text = api_mod._tokenize_text(
            f"{hit.get('section') or ''}\n{hit.get('excerpt') or ''}\n{hit.get('context') or ''}"
        )[0]
        return any(api_mod._knowledge_match(tok, sec_text) for tok in negated_catalog_tokens)

    catalog_recipe_hits: list[tuple[str, dict[str, Any]]] = []
    for rec in matched_recipe_entries:
        if not isinstance(rec, dict) or not rec.get('source_slug'):
            continue
        resolved = _resolve_recipe_from_corpus(rec)
        if resolved is not None:
            catalog_recipe_hits.append((str(rec.get('recipe') or ''), resolved))

    # 1. Free-text BM25 recall across the ENTIRE registered guide library (discovers newly added guides!)
    free_results: list[dict[str, Any]] = []
    free_q = _build_free_text_query(free_text)
    if free_q:
        free_payload = api_mod.search_knowledge(free_q, limit=6)
        free_results = [
            r for r in (free_payload.get('results') or [])
            if r.get('guide') not in _EXCLUDED_CREATIVE_GUIDES and not _is_negated_catalog_hit(r)
        ]

    # If only fallback general_story_craft matched, promote exact matched catalog recipe or top BM25 hit first!
    if used_fallback_only:
        if catalog_recipe_hits:
            first_rname, first_hit = catalog_recipe_hits[0]
            key = (first_hit['guide'], int(first_hit['line']))
            seen_guide_lines.add(key)
            seen_primary_guides.add(first_hit['guide'])
            primary_guides.append(_pack_hit(first_hit, f'动效配方({first_rname})'))
        elif free_results:
            top_free = free_results[0]
            key = (top_free['guide'], int(top_free['line']))
            seen_guide_lines.add(key)
            seen_primary_guides.add(top_free['guide'])
            primary_guides.append(_pack_hit(top_free, '全文 BM25 动态召回'))

    # 2. Exact-anchor lookup against the same safe cached corpus for active topics
    for tid in active_topics[:4]:
        meta = TOPIC_REGISTRY.get(tid)
        if not meta:
            continue
        chosen = None
        for pref_guide, pref_sec in meta.get('preferred_guides') or ():
            chosen = _resolve_from_corpus(pref_guide, pref_sec)
            if chosen is not None:
                break
        if chosen is None:
            q = str(meta.get('bm25_query') or meta['title_zh'])[:240]
            payload = api_mod.search_knowledge(q, limit=3)
            results = [r for r in (payload.get('results') or []) if r.get('guide') not in _EXCLUDED_CREATIVE_GUIDES]
            chosen = results[0] if results else None
        if chosen is None:
            continue
        key = (chosen['guide'], int(chosen['line']))
        if key in seen_guide_lines:
            continue
        seen_guide_lines.add(key)
        packed = _pack_hit(chosen, meta['title_zh'])
        if len(primary_guides) < 2 and chosen['guide'] not in seen_primary_guides:
            primary_guides.append(packed)
            seen_primary_guides.add(chosen['guide'])
        elif len(supporting_excerpts) < 4:
            supporting_excerpts.append(packed)

    # 2b. Exact readable line references for matched EC motion recipes (primary domain guides stay first)
    added_catalog = 0
    for rname, hit in catalog_recipe_hits:
        if len(supporting_excerpts) >= 4 or added_catalog >= 3:
            break
        key = (hit['guide'], int(hit['line']))
        if key in seen_guide_lines:
            continue
        seen_guide_lines.add(key)
        supporting_excerpts.append(_pack_hit(hit, f'动效配方({rname})'))
        added_catalog += 1

    # 3. Preserve highest-ranked novel free-text BM25 hits first (never let later lower hits overwrite top novel hit)
    novel_free = []
    other_free = []
    known_guides = set(seen_primary_guides) | {s['guide'] for s in supporting_excerpts}
    for hit in free_results:
        key = (hit['guide'], int(hit['line']))
        if key in seen_guide_lines:
            continue
        if hit['guide'] not in known_guides:
            novel_free.append(hit)
            known_guides.add(hit['guide'])
        else:
            other_free.append(hit)

    for hit in novel_free:
        key = (hit['guide'], int(hit['line']))
        if key in seen_guide_lines:
            continue
        seen_guide_lines.add(key)
        packed = _pack_hit(hit, '全文 BM25 动态召回')
        if len(primary_guides) < 2 and hit['guide'] not in seen_primary_guides:
            primary_guides.append(packed)
            seen_primary_guides.add(hit['guide'])
        elif len(supporting_excerpts) < 4:
            supporting_excerpts.append(packed)
        else:
            # Keep top novel discovery without replacing an earlier novel discovery
            replace_idx = next(
                (i for i in range(len(supporting_excerpts) - 1, -1, -1) if supporting_excerpts[i]['why'] != '全文 BM25 动态召回'),
                None,
            )
            if replace_idx is not None:
                supporting_excerpts[replace_idx] = packed
            break

    for hit in other_free:
        if len(supporting_excerpts) >= 4:
            break
        key = (hit['guide'], int(hit['line']))
        if key in seen_guide_lines:
            continue
        seen_guide_lines.add(key)
        supporting_excerpts.append(_pack_hit(hit, '全文 BM25 补充召回'))

    # 4. Lightweight stage-specific supporting guide (never crowds out primary domain guides)
    st_meta = _STAGE_GUIDANCE.get(stage)
    if st_meta and len(supporting_excerpts) < 4:
        st_guide = st_meta['guide']
        if st_guide not in seen_primary_guides and all(s['guide'] != st_guide for s in supporting_excerpts):
            hit = _resolve_from_corpus(st_guide, st_meta.get('section') or '')
            if hit is not None:
                key = (hit['guide'], int(hit['line']))
                if key not in seen_guide_lines:
                    seen_guide_lines.add(key)
                    supporting_excerpts.append(_pack_hit(hit, f'阶段指引({stage})'))

    # 5. Ensure style_profile source_doc is represented if room remains
    if style_profile and len(supporting_excerpts) < 4:
        try:
            import style_profiles
            cfg = style_profiles.STYLE_PROFILES.get(style_profile)
            if cfg and cfg.get('source_doc'):
                src_guide = 'reference/' + str(cfg['source_doc']).replace('.md', '').replace('\\', '/')
                if src_guide not in seen_primary_guides and all(s['guide'] != src_guide for s in supporting_excerpts):
                    hit = _resolve_from_corpus(src_guide, '')
                    if hit is not None:
                        key = (hit['guide'], int(hit['line']))
                        if key not in seen_guide_lines:
                            seen_guide_lines.add(key)
                            supporting_excerpts.append(_pack_hit(hit, f'风格规范({style_profile})'))
        except Exception:
            pass

    return 'ok', primary_guides, supporting_excerpts, executable_recipes[:6]


def _build_libtv_recommendations(
    active_topics: list[str],
    *,
    combined_text: str = '',
) -> dict[str, Any]:
    """Build single-word searchable LibTV skill recommendations where primary domain is never crowded out."""
    primary_topic = next(
        (t for t in active_topics if t not in ('camera_blocking_oner', 'lighting_atmosphere', 'audio_sound_rhythm', 'captions_motion_gfx')),
        active_topics[0] if active_topics else 'general_story_craft',
    )
    specialist_queries: list[str] = []
    if primary_topic == 'action_kinetics':
        # Pure chase prioritizes '追逐'; chase+parry/combat prioritizes '打斗'
        if _ACTION_COMBAT_PARRY_RE.search(_scrub_action_only(combined_text)):
            specialist_queries.extend(['打斗', '追逐', '动作'])
        else:
            specialist_queries.extend(['追逐', '打斗', '动作'])
    for tid in active_topics:
        if tid in ('lighting_atmosphere', 'camera_blocking_oner', 'audio_sound_rhythm', 'captions_motion_gfx'):
            continue
        for q in TOPIC_REGISTRY.get(tid, {}).get('libtv_queries', ()):
            if q and q not in specialist_queries:
                specialist_queries.append(q)
    if not specialist_queries:
        specialist_queries = ['分镜', '导演']

    complementary_queries: list[str] = []
    if 'camera_blocking_oner' in active_topics:
        q = '一镜到底' if re.search(r'一镜到底|单镜到底|伪一镜|\bone-?take\b|\boner\b', combined_text, re.IGNORECASE) else '运镜'
        if q not in specialist_queries:
            complementary_queries.append(q)

    primary_query = specialist_queries[0]
    fallback_queries = [q for q in specialist_queries[1:4] if q != primary_query]
    return {
        'execution_status': 'recommended_only',
        'primary_domain': primary_topic,
        'primary_query': primary_query,
        'fallback_queries': fallback_queries,
        'complementary_queries': complementary_queries,
        'lighting_query': '光影',
        'rule': (
            '按当前主领域先跑 1 轮垂类导演 Skill（单次仅传 1 个无空格关键词，空结果按 fallback_queries 递补）'
            '+ 1 轮光影 Skill（autoGenerate=false 纯文本评审，实际扣费以平台回执为准）；复合场景可按 complementary_queries 补查专项，运镜与光影不可替代主领域咨询。'
        ),
    }


def route_knowledge(
    *,
    genre: str | None = None,
    style_profile: str | None = None,
    shot_role: str | None = None,
    medium: str | None = None,
    stage: str = 'prompt',
    brief: str | None = None,
    prompt: str | None = None,
    shots: list[dict[str, Any]] | None = None,
    plan: dict[str, Any] | None = None,
    duration: float | None = None,
    refs: list[str] | None = None,
    include_per_shot: bool = True,
    project_dir: Any = None,
    decision_prompt: str | None = None,
) -> dict[str, Any]:
    """Single source of truth for cross-genre automatic knowledge routing and observable gap review."""
    norm_stage = str(stage or 'prompt').strip().lower()
    if norm_stage not in VALID_STAGES:
        raise ValueError(f'Unknown stage {stage!r}; choose from {", ".join(VALID_STAGES)}')

    norm_genre = str(genre).strip().lower() if genre and str(genre).strip() else None
    if norm_genre:
        norm_genre = _GENRE_ALIAS_MAP.get(norm_genre, norm_genre)
    norm_profile = str(style_profile).strip().lower() if style_profile and str(style_profile).strip() else None
    norm_role = str(shot_role).strip().lower() if shot_role and str(shot_role).strip() else None
    norm_medium = str(medium).strip().lower() if medium and str(medium).strip() else None

    non_dlg_chunks: list[str] = []
    dlg_chunks: list[str] = []
    plan_tagged_topics: list[str] = []
    weak_plan_name = ''

    if brief and str(brief).strip():
        non_dlg_chunks.append(str(brief).strip())
    if prompt and str(prompt).strip():
        non_dlg_chunks.append(str(prompt).strip())
    if plan is not None:
        plan_notes, plan_tagged_topics, weak_plan_name = _extract_plan_context(plan)
        if plan_notes:
            non_dlg_chunks.append(plan_notes)

    shot_reviews: list[dict[str, Any]] = []
    shot_review_keys: list[str] = []
    shot_topics_union: list[str] = []
    shot_warnings_union: list[str] = []
    shot_evidence_union: list[str] = []
    shot_negated_union: set[str] = set()

    if isinstance(shots, list):
        for idx, shot in enumerate(shots):
            if not isinstance(shot, dict):
                continue
            sid = str(shot.get('id') or f'shot[{idx}]')
            s_non_dlg, s_dlg = _extract_shot_texts(shot)
            if s_non_dlg:
                non_dlg_chunks.append(s_non_dlg)
            if s_dlg:
                dlg_chunks.append(s_dlg)
            s_role = str(shot.get('shot_role') or norm_role or '').strip().lower() or None
            s_med = str(shot.get('medium') or norm_medium or '').strip().lower() or None
            s_topics, s_ev, s_neg = _detect_content_topics(s_non_dlg, dialogue_text=s_dlg, medium=s_med)
            shot_negated_union.update(s_neg)
            if s_role and s_role in _SHOT_ROLE_TOPICS:
                for t in _SHOT_ROLE_TOPICS[s_role]:
                    if t not in s_neg and t not in s_topics:
                        s_topics.append(t)
                s_ev.append(f'shot_role:{s_role}')
            if not s_topics and norm_genre in _GENRE_DEFAULT_TOPICS:
                for t in _GENRE_DEFAULT_TOPICS[norm_genre]:
                    if t not in s_neg and t not in s_topics:
                        s_topics.append(t)
            if not s_topics:
                s_topics.append('general_story_craft')
            s_dur = shot.get('duration')
            try:
                s_dur_f = float(s_dur) if s_dur is not None else duration
            except (TypeError, ValueError):
                s_dur_f = duration
            s_eval = '\n'.join(p for p in (s_non_dlg, s_dlg) if p)
            s_warns = _check_observable_gaps(
                s_eval, s_topics, genre=norm_genre, duration=s_dur_f, stage=norm_stage,
            )
            for t in s_topics:
                if t not in shot_topics_union:
                    shot_topics_union.append(t)
            for w in s_warns:
                prefixed = f'{sid}: {w}'
                if prefixed not in shot_warnings_union:
                    shot_warnings_union.append(prefixed)
            for ev in s_ev[:2]:
                tag = _sanitize_evidence_tag(f'{sid}({ev})')
                if tag and tag not in shot_evidence_union:
                    shot_evidence_union.append(tag)
            if include_per_shot:
                s_directives = []
                s_questions = []
                for t in s_topics[:2]:
                    meta = TOPIC_REGISTRY.get(t) or {}
                    if meta.get('directives'):
                        s_directives.append(meta['directives'][0])
                    if meta.get('review_questions'):
                        s_questions.append(meta['review_questions'][0])
                shot_review_keys.append(f'{idx}:{sid}')
                shot_reviews.append({
                    'id': sid,
                    'topics': s_topics[:4],
                    'required_topics': list(s_topics),
                    'trigger_evidence': s_ev[:4],
                    'directives': s_directives,
                    'review_questions': s_questions,
                    'warnings': s_warns,
                })

    combined_non_dlg = '\n'.join(non_dlg_chunks).strip()
    combined_dlg = '\n'.join(dlg_chunks).strip()
    content_topics, trigger_evidence, negated_topics = _detect_content_topics(
        combined_non_dlg, dialogue_text=combined_dlg, medium=norm_medium,
    )
    negated_topics.update(shot_negated_union)

    # Plan exported knowledge_topics tags (explicitly carried from storyboard)
    for t in plan_tagged_topics:
        if t not in negated_topics and t not in content_topics:
            content_topics.append(t)
            trigger_evidence.append(f'plan_tag:{t}')

    # Weak fallback: plan.name ONLY when notes/tags yielded no content topic (never judge action by title alone)
    if not content_topics and weak_plan_name:
        wk_topics, wk_ev, wk_neg = _detect_content_topics(weak_plan_name)
        negated_topics.update(wk_neg)
        for t in wk_topics:
            if t != 'action_kinetics' and t not in negated_topics and t not in content_topics:
                content_topics.append(t)
        for ev in wk_ev:
            if not ev.startswith('action_cue:'):
                trigger_evidence.append(f'plan_name:{ev}')

    for t in shot_topics_union:
        if t not in negated_topics and t not in content_topics:
            content_topics.append(t)
    for ev in shot_evidence_union[:6]:
        if ev not in trigger_evidence:
            trigger_evidence.append(ev)

    # Layer defaults cleanly: shot_role -> genre defaults (respecting content & negations) -> profile ONLY if no genre
    active_topics: list[str] = list(content_topics)
    if norm_role and norm_role in _SHOT_ROLE_TOPICS:
        trigger_evidence.append(f'shot_role:{norm_role}')
        for t in _SHOT_ROLE_TOPICS[norm_role]:
            if t not in negated_topics and t not in active_topics:
                active_topics.append(t)

    if norm_genre and norm_genre in _GENRE_DEFAULT_TOPICS:
        trigger_evidence.append(f'genre:{norm_genre}')
        genre_defaults = list(_GENRE_DEFAULT_TOPICS[norm_genre])
        # Compound genre disambiguation: don't inject MV into pure math explainer, or vice versa
        if norm_genre == 'explainer_mv_trailer':
            if 'explainer_knowledge' in content_topics and 'music_video_trailer' not in content_topics:
                genre_defaults = [t for t in genre_defaults if t != 'music_video_trailer']
            elif 'music_video_trailer' in content_topics and 'explainer_knowledge' not in content_topics:
                genre_defaults = [t for t in genre_defaults if t != 'explainer_knowledge']
        for t in genre_defaults:
            if t not in negated_topics and t not in active_topics:
                active_topics.append(t)
    elif norm_profile and norm_profile in _STYLE_PROFILE_TOPICS:
        # Only derive defaults from style_profile when no specific genre was provided
        trigger_evidence.append(f'style_profile:{norm_profile}')
        for t in _STYLE_PROFILE_TOPICS[norm_profile]:
            if t not in negated_topics and t not in active_topics:
                active_topics.append(t)

    combined_text = '\n'.join(p for p in (combined_non_dlg, combined_dlg) if p).strip()
    insufficient_context = not (combined_text or norm_genre or norm_profile or norm_role or norm_medium)
    used_fallback_only = False
    if not active_topics:
        active_topics.append('general_story_craft')
        trigger_evidence.append('fallback:general_story_craft')
        used_fallback_only = True

    content_set = set(content_topics)
    active_topics.sort(
        key=lambda tid: (
            0 if tid in content_set else 1,
            -int(TOPIC_REGISTRY.get(tid, {}).get('priority', 50)),
            tid,
        )
    )
    required_topics = list(active_topics)
    truncated_topics = required_topics[5:]
    active_topics = active_topics[:5]

    # Run observable gap checks on explicit prompt OR concrete brief (when prompt omitted)
    warnings = list(shot_warnings_union)
    eval_text = str(prompt or '').strip()
    if not eval_text and brief and str(brief).strip():
        brief_s = str(brief).strip()
        if len(brief_s) >= 16 or _TIME_SEG_MARKER_RE.search(brief_s):
            eval_text = brief_s
    if eval_text:
        for w in _check_observable_gaps(
            eval_text, required_topics, genre=norm_genre, duration=duration, stage=norm_stage,
        ):
            if w not in warnings:
                warnings.append(w)

    # Dynamic BM25 retrieval from bundled guides (degrades cleanly without leaking paths/prompts)
    retrieval_status = 'ok'
    retrieval_error = None
    primary_guides: list[dict[str, Any]] = []
    supporting_excerpts: list[dict[str, Any]] = []
    executable_recipes: list[str] = []
    try:
        from openedit_engine import api
        retrieval_status, primary_guides, supporting_excerpts, executable_recipes = _lookup_topic_guides(
            api, active_topics, combined_text,
            stage=norm_stage, style_profile=norm_profile, used_fallback_only=used_fallback_only,
        )
        if retrieval_status != 'ok':
            retrieval_error = 'empty_corpus'
    except Exception as exc:
        retrieval_status = 'degraded'
        retrieval_error = type(exc).__name__

    directives: list[str] = []
    review_questions: list[str] = []
    for tid in active_topics[:3]:
        meta = TOPIC_REGISTRY.get(tid) or {}
        for d in meta.get('directives') or ():
            if d not in directives:
                directives.append(d)
        for q in meta.get('review_questions') or ():
            if q not in review_questions:
                review_questions.append(q)
    st_dir = (_STAGE_GUIDANCE.get(norm_stage) or {}).get('directive')
    if st_dir and st_dir not in directives:
        directives.append(st_dir)

    libtv_recs = _build_libtv_recommendations(required_topics, combined_text=combined_non_dlg)

    # Knowledge coverage completeness check across ALL required topics (delegated to prompt_direction pure section-aware checker)
    final_primary = primary_guides[:2]
    final_supporting = supporting_excerpts[:4]
    prelim_review_status = 'needs_review' if (warnings or insufficient_context or retrieval_status != 'ok') else 'ready_for_human_review'
    prelim_kr = {
        'retrieval_status': retrieval_status,
        'review_status': prelim_review_status,
        'insufficient_context': insufficient_context,
        'required_topics': required_topics,
        'active_topics': active_topics,
        'primary_guides': final_primary,
        'supporting_excerpts': final_supporting,
        'warnings': warnings,
        'libtv_recommendations': libtv_recs,
    }
    cov_core = None
    try:
        import prompt_direction
        fn_cov = getattr(prompt_direction, 'check_knowledge_coverage', None)
        if callable(fn_cov):
            cov_core = fn_cov(prelim_kr, required_topics=required_topics)
    except ImportError:
        cov_core = None
    if cov_core is None:
        cov_core = {
            'status': 'needs_review',
            'human_review_required': True,
            'degraded': True,
            'required_topics': required_topics,
            'covered_topics': [],
            'uncovered_topics': list(required_topics),
            'per_topic_tasks': [],
        }

    uncovered_topics = list(cov_core.get('uncovered_topics') or [])
    next_actions: list[str] = []
    for tid in uncovered_topics:
        meta = TOPIC_REGISTRY.get(tid) or {}
        title_zh = str(meta.get('title_zh') or tid)
        pref_guides = [g for g, _ in (meta.get('preferred_guides') or ())]
        if pref_guides:
            next_actions.append(f'补读 {pref_guides[0]} 以覆盖「{title_zh}」')
        else:
            next_actions.append(f'显式核查「{title_zh}」对应指南与验收点')

    per_topic_tasks = []
    for task_item in (cov_core.get('per_topic_tasks') or []):
        tid = task_item.get('topic')
        per_topic_tasks.append({
            **task_item,
            'truncated_from_active': tid in truncated_topics,
        })

    coverage = {
        **cov_core,
        'truncated_topics': truncated_topics,
        'per_topic_tasks': per_topic_tasks,
        'next_actions': list(dict.fromkeys(next_actions))[:8],
    }

    uncovered_content_topics = [t for t in uncovered_topics if t in content_set]
    review_status = (
        'needs_review'
        if (warnings or insufficient_context or retrieval_status != 'ok' or uncovered_content_topics or truncated_topics)
        else 'ready_for_human_review'
    )

    decisions_list: list[dict[str, Any]] = []
    per_shot_decs: dict[str, list[dict[str, Any]]] = {}
    fc_recipes_list: list[dict[str, Any]] = []
    try:
        import edit_decisions
        from openedit_engine import fc_editorial as _fce
        dec_bundle = edit_decisions.decide(
            brief=brief,
            prompt=decision_prompt if decision_prompt is not None else prompt,
            shots=shots,
            plan=plan,
            style_profile=norm_profile,
            stage=norm_stage,
            bm25_hits=final_primary + final_supporting,
            project_dir=project_dir,
            explicit_recipes=executable_recipes,
        )
        decisions_list = list(dec_bundle.get('decisions') or [])
        per_shot_decs = dict(dec_bundle.get('per_shot') or {})
        seen_fc: set[str] = set()
        for dec in decisions_list:
            fcr = dec.get('fc_recipe')
            if fcr and fcr not in seen_fc:
                spec = _fce.get_fc_recipe(fcr)
                if spec:
                    seen_fc.add(fcr)
                    fc_recipes_list.append({
                        'fc_recipe': spec['fc_recipe'],
                        'intent': spec['intent'],
                        'name_zh': spec['name_zh'],
                        'family': spec['family'],
                        'family_zh': spec['family_zh'],
                        'guide': f'{spec["guide"]}#{spec["anchor"]}',
                        'state': dec.get('state'),
                    })
    except Exception:
        decisions_list = []
        per_shot_decs = {}
        fc_recipes_list = []

    try:
        import asset_change as _ac
        asset_change_report = _ac.detect_asset_change(
            brief=brief,
            project_dir=project_dir,
            shots=shots,
            retrieval_degraded=(retrieval_status != 'ok'),
        )
    except Exception:
        asset_change_report = {
            'detected': False,
            'change_types': [],
            'rollback_stage': None,
            'requires_asset_redesign': False,
            'requires_user_asset_signoff': False,
            'requires_budget_recheck': False,
            'advice_only': False,
            'confidence': 'none',
            'matched_signals': [],
            'canvas_lookup': {'status': 'not_checked', 'canvas_path': None, 'affected_shots': [], 'needs_manual_disambiguation': False, 'manual_check_hint': ''},
            'next_actions': [],
            'warnings': ['资产变更检测降级，请人工核对是否涉及场景/角色/道具重做及受影响镜头。'],
            'read_only': True,
        }

    if asset_change_report.get('detected'):
        for w_ac in (asset_change_report.get('warnings') or []):
            if w_ac not in warnings:
                warnings.append(w_ac)
        if not asset_change_report.get('advice_only'):
            stage_num = asset_change_report.get('rollback_stage')
            c_types = '/'.join(asset_change_report.get('change_types') or [])
            ac_dir = (
                f'检测到核心资产/设定变更（{c_types}）：须回退至第 {stage_num} 阶段重做对应资产实图、'
                '反查全片所有同场关联镜头，并经用户确认实图与预算后再重拍。'
            )
            if ac_dir not in directives:
                directives.insert(0, ac_dir)

    out: dict[str, Any] = {
        'stage': norm_stage,
        'retrieval_status': retrieval_status,
        'review_status': review_status,
        'human_review_required': True,
        'insufficient_context': insufficient_context,
        'active_topics': active_topics,
        'required_topics': required_topics,
        'topic_titles': [TOPIC_REGISTRY[t]['title_zh'] for t in active_topics if t in TOPIC_REGISTRY],
        'trigger_evidence': list(dict.fromkeys(trigger_evidence))[:8],
        'primary_guides': final_primary,
        'supporting_excerpts': final_supporting,
        'executable_recipes': executable_recipes,
        'fc_recipes': fc_recipes_list,
        'edit_decisions': decisions_list,
        'asset_change': asset_change_report,
        'directives': directives[:6],
        'review_questions': review_questions[:6],
        'warnings': warnings,
        'coverage': coverage,
        'libtv_recommendations': libtv_recs,
        'limitation_note': (
            '自动知识路由与提示词检查只能定位可观察的结构缺口，不能代替真实连续播片与主观动作/审美验收。'
        ),
    }
    if retrieval_error:
        out['retrieval_error'] = retrieval_error
    if norm_stage in ('edit', 'review'):
        try:
            import revision_review as _rr
            out['revision_review'] = _rr.build_route_revision_review(
                brief,
                stage=norm_stage,
                style_profile=norm_profile,
                project_dir=project_dir,
            )
        except Exception:
            pass
    if 'action_kinetics' in required_topics or 'wuxia_martial' in required_topics:
        out['action_kinetic_chain'] = select_action_kinetic_rings(
            _infer_action_subtypes(combined_non_dlg, required_topics)
        )
    if shot_reviews:
        for sr, sr_key in zip(shot_reviews, shot_review_keys):
            sr['edit_decisions'] = list(per_shot_decs.get(sr_key) or [])
        out['shot_reviews'] = shot_reviews
    return out
