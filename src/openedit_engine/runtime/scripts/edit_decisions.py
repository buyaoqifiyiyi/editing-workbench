#!/usr/bin/env python3
"""Intent-driven autonomous edit decision engine (single source of truth).

Maps natural-language viewer goals, shot/plan structural cues, constraints,
window-scoped media probes, and optional project-scoped review memory into
concrete, verifiable FilmCraft (36 FC recipes + clean_dialogue_trim) and
EffectCraft (14 EC recipes) candidates without requiring effect names or
forcing VFX on restrained edits. Stdlib-only on import; EC metadata and
project memory load lazily.
"""
from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from openedit_engine import ec_motion_bindings as _bindings
from openedit_engine import fc_editorial as _fce

EDITORIAL_INTENTS: tuple[str, ...] = tuple(_fce.FC_RECIPES.keys()) + tuple(_fce.SPECIALIZED_VARIANTS.keys())

RECIPE_INTENT_TO_NAME: dict[str, str] = {
    'impact_weight': 'ink_impact_flash',
    'pose_freeze_trail': 'freeze_pose_trail',
    'pixel_title_converge': 'pixel_type_converge',
    'subject_title_interleave': 'subject_interleave_stage',
    'perspective_title_echo': 'perspective_text_echo',
    'ribbed_glass_refract': 'ribbed_glass_refraction',
    'bar_wipe_transition': 'cartoon_bar_wipe',
    'cutout_jitter_edge': 'cutout_jitter_outline',
    'cel_anime_flame': 'anime_flame',
    'card_flip_title': 'rgb_card_flip',
    'suspended_string_title': 'suspended_type_strings',
    'radial_speed_burst': 'radial_speed_tunnel',
    'twisted_ring_form': 'twisted_ring_sculpture',
    'text_video_window': 'text_video_knockout',
}

RECIPE_NAME_TO_INTENT: dict[str, str] = {v: k for k, v in RECIPE_INTENT_TO_NAME.items()}

VALID_INTENTS: frozenset[str] = frozenset(
    EDITORIAL_INTENTS + tuple(RECIPE_INTENT_TO_NAME) + ('explore_unknown_craft',)
)

INDEPENDENT_AUDIO_TRACKS: frozenset[str] = _fce.INDEPENDENT_AUDIO_TRACKS

_REORDER_FC_INTENTS: frozenset[str] = frozenset({
    'result_first', 'flashback_insert', 'cross_cut', 'parallel_montage',
    'delayed_reveal', 'motif_callback', 'eyeline_match', 'scale_progression',
    'detail_first', 'comparison_cut', 'progressive_info',
})

_AUDIO_FC_INTENTS: frozenset[str] = frozenset({
    'pre_climax_pause', 'j_cut_audio_lead', 'l_cut_audio_carry',
    'sound_bridge', 'sound_counterpoint', 'sound_drop', 'roomtone_fill',
})

_DEMO_TEMPLATE_STRINGS: frozenset[str] = frozenset({
    '破界', '像素汇聚', '开场', '破局', '悬丝落字', '<DISPLAY TEXT>',
})

# ---------------------------------------------------------------------------
# Scrubbing, narrative phrase protection, clause polarity & constraints
# ---------------------------------------------------------------------------
_URL_OR_PATH_RE = re.compile(
    r'(?:https?://\S+|ftp://\S+|file://\S+|'
    r'[A-Za-z]:[\\/][^\s,，。;；"\'<>|]+|'
    r'/(?:Users|home|var|opt|etc|tmp|mnt|Volumes)/\S+|'
    r'(?<![A-Za-z0-9_])[\w.-]+\.(?:mp4|mov|mkv|avi|webm|png|jpg|jpeg|webp|wav|mp3|aac|json|fcproj|ecproj)\b)',
    re.IGNORECASE,
)
_QUOTED_DIALOGUE_RE = re.compile(
    r'[“"]([^”"\n]{1,300})[”"]|「([^」\n]{1,300})」|『([^』\n]{1,300})』',
)
_STATIC_REF_RE = re.compile(
    r'(?:静态持枪|持枪设定图|人物设定图|角色设定图|三视图|设定图|立绘设定|'
    r'仅锁定(?:外貌|外观)|外观锁定|static\s+pose\s+sheet|turnaround\s+sheet|character\s+sheet)',
    re.IGNORECASE,
)
_MACHINE_TAG_LINE_RE = re.compile(
    r'^\s*(?:knowledge_topics|edit_intent|try_edit_recipe|try_edit_meta|try_edit_audio)\s*[:=].*$',
    re.IGNORECASE | re.MULTILINE,
)
_EDIT_INTENT_TAG_RE = re.compile(
    r'^\s*edit_intent\s*=\s*([a-z0-9_]+)\s*$',
    re.IGNORECASE | re.MULTILINE,
)
_SENTENCE_SPLIT_RE = re.compile(r'[。！？!?\r\n]+')
_SHOT_BOUNDARY_RE = re.compile(
    r'(?:第[一二三四五六七八九十\d]+[镜场幕]|下一镜|镜头\s*\d+|(?<![a-z0-9])(?:shot\s*\d+|s\d+)(?![a-z0-9]))',
    re.IGNORECASE,
)
_CONTINUATION_START_RE = re.compile(
    r'^(?:同时|并|并且|而且|但是|但|不过|希望|想让|让观众|使观众|结果|下一秒|随后|于是|因此|却)',
)

# Narrative & positive-action phrases containing negative words (NOT editing prohibitions).
# Longer phrases MUST precede shorter substrings; lowercase tokens survive casefold().
_PROTECTED_NARRATIVE_PHRASES: tuple[tuple[str, str], ...] = (
    ('把句子中间多余的停顿剪掉', '__nar_trim_p0__'),
    ('不要保留停顿', '__nar_trim_pause__'),
    ('不保留停顿', '__nar_trim_pause2__'),
    ('去掉多余的停顿', '__nar_trim_p1__'),
    ('剪掉多余的停顿', '__nar_trim_p2__'),
    ('删掉多余的停顿', '__nar_trim_p3__'),
    ('去掉多余停顿', '__nar_trim_p4__'),
    ('删掉多余过场', '__nar_prune1__'),
    ('去掉中间缓冲', '__nar_contrast1__'),
    ('去掉缓冲', '__nar_contrast2__'),
    ('删掉多余', '__nar_prune2__'),
    ('去掉多余', '__nar_prune3__'),
    ('删掉废话', '__nar_prune4__'),
    ('去掉口误', '__nar_trim_flub__'),
    ('删掉口误', '__nar_trim_flub2__'),
    ('抽掉背景声', '__nar_sdrop1__'),
    ('抽空配乐', '__nar_preclimax1__'),
    ('抽掉配乐', '__nar_preclimax2__'),
    ('抽空音乐', '__nar_preclimax3__'),
    ('掐掉中段', '__nar_jump1__'),
    ('掐掉中间', '__nar_jump2__'),
    ('不要拆碎', '__nar_long1__'),
    ('别拆碎', '__nar_long2__'),
    ('不拆碎', '__nar_long3__'),
    ('先不给答案', '__nar_delay1__'),
    ('先别给答案', '__nar_delay2__'),
    ('别急着给答案', '__nar_delay3__'),
    ('不要急着切', '__nar_linger1__'),
    ('别急着切', '__nar_linger2__'),
    ('不急着切', '__nar_linger3__'),
    ('消除死静音', '__nar_rt1__'),
    ('门还没开', '__nar_door_closed__'),
    ('没分量', '__nar_no_weight__'),
    ('不够重', '__nar_light__'),
    ('没力道', '__nar_no_force__'),
    ('没劲', '__nar_weak__'),
    ('没接话', '__nar_no_reply__'),
    ('没回话', '__nar_no_answer__'),
    ('没有说话', '__nar_nospeak2__'),
    ('没说话', '__nar_no_speak__'),
    ('不说话了', '__nar_silent__'),
    ('没吭声', '__nar_mute__'),
    ('还没开', '__nar_not_open__'),
    ('还没切', '__nar_not_cut__'),
    ('还没进', '__nar_not_enter__'),
    ('还没到', '__nar_not_arrive__'),
    ('还没推开', '__nar_not_push__'),
    ('还没露', '__nar_not_show__'),
    ('不想再吵', '__nar_stop_argue__'),
    ('不那么平', '__nar_not_flat__'),
)

_NO_VFX_RE = re.compile(
    r'(?:不做特效|不加特效|不要特效|不要任何特效|禁止任何特效|零特效|禁(?:止|用)(?:任何)?特效|别加特效|别做特效|'
    r'不用特效|不做视觉包装|不加包装|不加动效|不要动效|不加花字|'
    r'纯实拍(?:不加|不用|无)特效|只剪掉停顿|只去停顿|只删停顿|只去气口|'
    r'(?<![a-z0-9])(?:no\s+vfx|no\s+effects|without\s+vfx|zero\s+vfx)(?![a-z0-9]))',
    re.IGNORECASE,
)
_KEEP_ORIGINAL_AUDIO_RE = re.compile(
    r'(?:保留原声|保留现场声|保留同期声|原声保留|只留原声|不要配乐|不加配乐|不铺(?:bgm|配乐|音乐)|无背景音乐)',
    re.IGNORECASE,
)
_AUDIO_ONLY_RE = re.compile(
    r'(?:只动声音|只改声音|只调声音|仅调音轨|仅动声音|只换(?:片尾)?音乐|只改对白|仅改对白|'
    r'别动画面|不要动画面|画面不要动|别动字幕和画面|不动画面|保持画面不变)',
)
_VISUAL_ONLY_RE = re.compile(r'(?:只改画面|只动画面|原声不动|不动声音|别动声音|不要动声音)')
_ADVICE_ONLY_RE = re.compile(r'(?:只要建议|仅给建议|只需建议|只给方案|不要实际改动|不落盘|别改工程|不改计划)')
_NO_CUTOUT_RE = re.compile(
    r'(?:没有抠像|没抠像|没法抠像|无法抠像|不能抠像|没抠图|无法抠图|无法分离主体|'
    r'没有透明(?:前景|通道|素材)?|无透明(?:通道|背景)?|'
    r'只有(?:普通)?(?:单张|一张)?(?:静图|图片|实拍单张)|普通单张静图)',
    re.IGNORECASE,
)
_NO_AUDIO_LEAD_RE = re.compile(
    r'(?:要求声画同步|保持声画同步|不要先听见|不要声音先入|不要提前进声|别做\s*j[\s-]?cut|不用\s*j[\s-]?cut)',
    re.IGNORECASE,
)
_NO_REACTION_HOLD_RE = re.compile(r'(?:不要切到.{0,4}反应|不留反应|别留反应|不要停在.{0,4}反应)')
_NO_IMPACT_RE = re.compile(r'(?:打击感不用(?:再)?加|不要加强打击感|别加打击感)')
_NO_ORDER_CHANGE_RE = re.compile(r'(?:不要改(?:变)?顺序|别改(?:变)?顺序|不改(?:变)?顺序|别动顺序|顺序不变|保持原(?:有)?顺序|不要重排|别重排|固定顺序)')
_NO_DELETE_CLIP_RE = re.compile(r'(?:别删(?:减)?镜头|不要删(?:减)?镜头|不删(?:减)?镜头|不要剪掉镜头|别剪掉镜头|不要删减|别删画面|保留所有镜头)')
_NO_TRIM_PAUSE_RE = re.compile(r'(?:不要剪停顿|别剪停顿|别删停顿|不要去气口|保持完整停顿|(?<!不要)保留停顿)')

_NATURAL_NEGATED_RECIPES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ('ink_impact_flash', re.compile(r'(?:别闪|不要闪|不闪白|不要闪白|不要黑白闪|不用黑白闪|别用闪帧|不加闪帧|别加冲击帧)')),
    ('freeze_pose_trail', re.compile(r'(?:不要残影|别加残影|不要重影|别做定格残影|不用定格残影)')),
    ('subject_interleave_stage', re.compile(r'(?:不要遮挡|别挡字|不要遮字|不要穿插)')),
    ('pixel_type_converge', re.compile(r'(?:不要方块|别用碎方块|不要像素字|不要散落方块|不要让碎方块|别让方块聚)')),
    ('cartoon_bar_wipe', re.compile(r'(?:不要横条|不要彩条|别用卡通转场)')),
    ('cutout_jitter_outline', re.compile(r'(?:不要白边|别加白边|别描边|不要抽帧白边)')),
    ('ribbed_glass_refraction', re.compile(r'(?:不要玻璃折射|不要条纹玻璃|不要长虹玻璃)')),
    ('anime_flame', re.compile(r'(?:不要火焰特效|别加火焰|不要卡通火)')),
    ('rgb_card_flip', re.compile(r'(?:不要翻牌|别翻转文字|不要错色描边)')),
    ('suspended_type_strings', re.compile(r'(?:不要吊线|别用牵线)')),
    ('radial_speed_tunnel', re.compile(r'(?:不要速度线|别加放射线)')),
    ('twisted_ring_sculpture', re.compile(r'(?:不要线环|不要线条雕塑)')),
    ('perspective_text_echo', re.compile(r'(?:不要文字拖尾|别加立体残影)')),
    ('text_video_knockout', re.compile(r'(?:不要字内视频|不要文字镂空)')),
)

_BUSY_BG_RE = re.compile(r'(?:复杂底|背景(?:太|较)?杂|纹理(?:太|较)?杂|杂乱(?:背景|纹理)|花哨背景|亮杂背景|底图太杂)')
_CLEAN_BG_RE = re.compile(r'(?:干净底|暗色干净底|暗底|纯色底|极简底|干净背景|纯暗背景|暗网格)')
_DIALOGUE_CTX_RE = re.compile(r'(?:访谈|采访|口播|对谈|独白|受访者|演讲)')
_ACTION_CTX_RE = re.compile(r'(?:打斗|追逐|动作戏|搏杀|格斗|出拳|重击|起跳|跑酷)')
_QUIET_CTX_RE = re.compile(r'(?:沉默|静默|安静|余韵|独处|孤独|抒情|离别)')
_SHOWCASE_CTX_RE = re.compile(r'(?:产品|展示|对比|科普|讲解|参数|教程)')

_SHOT_NON_DLG_FIELDS: tuple[str, ...] = (
    'subject', 'action', 'trigger', 'beat_change', 'narrative_beat',
    'end_state', 'prep_action', 'interaction_anchor', 'contact_zone', 'physical_feedback',
    'environment', 'style_notes', 'prompt', 'sfx', 'ambient', 'cut_motivation',
    'edit_instruction', 'entry_bridge', 'audio_bridge', 'transition_bridge',
)

# ---------------------------------------------------------------------------
# Intent detection patterns (evaluated strictly on POSITIVE clause spans)
# ---------------------------------------------------------------------------
# --- FC Narrative (6) ---
_RE_RESULT_FIRST = re.compile(
    r'(?:(?:先给|先亮|先放|先把|开头先给).{0,10}(?:结果|结局|高潮|后果).{0,14}(?:再讲|再交代|再回|再看|再倒推|前因|原因)|'
    r'倒叙|先果后因|结果前置|\bresult[\s_]?first\b)',
    re.IGNORECASE,
)
_RE_FLASHBACK_INSERT = re.compile(
    r'(?:(?:当下|现在|听到|看到|触发).{0,16}(?:切入|插进|插入|切一段).{0,12}(?:过去|回忆|当年|以前).{0,14}(?:再回到|再切回|回到当下|继续)|'
    r'(?:中间|半途)插(?:一段|入).{0,8}(?:过去|回忆)|插叙|\bflashback[\s_]?insert\b)',
    re.IGNORECASE,
)
_RE_CROSS_CUT = re.compile(
    r'(?:(?:两条线|双线|两边|两处).{0,14}(?:同时|同步).{0,14}(?:交替|交叉|来回切|轮流切)|'
    r'两条(?:同时|同步)(?:进行|推进)?的?线索.{0,10}(?:交替|交叉|来回切|轮流切)|'
    r'(?:两条线|双线).{0,8}(?:交替切|来回切|交替推进)|交叉剪辑|双线交叉|\bcross[\s_-]?cut\b)',
    re.IGNORECASE,
)
_RE_PARALLEL_MONTAGE = re.compile(
    r'(?:(?:不同时空|两条命运|两组主题|两条线索|两段人生).{0,14}(?:分阶段|成对|平行).{0,10}(?:并置|对照|对比)|'
    r'平行蒙太奇|主题平行对照|\bparallel[\s_]?montage\b)',
    re.IGNORECASE,
)
_RE_DELAYED_REVEAL = re.compile(
    r'(?:(?:先(?:让观众)?看(?:到|见|清)?|先给|先放|先停在).{0,14}(?:表情|反应|脸色|眼神|神情|异常).{0,20}'
    r'(?:晚一点|再(?:让观众)?看|再给|再揭|再露|后面再|最后再).{0,14}(?:答案|内容|手机|结果|真相|写了什么|是什么|消息)|'
    r'(?:先别|先不|别急着|延后|延迟).{0,8}(?:给|揭|露|看).{0,8}(?:答案|真相|内容|结果)|'
    r'延迟揭示|延后揭晓|\bdelayed[\s_]?reveal\b)',
    re.IGNORECASE,
)
_RE_MOTIF_CALLBACK = re.compile(
    r'(?:(?:结尾|最后|尾镜).{0,12}(?:回扣|呼应|落回|对应).{0,12}(?:开头|开场|首镜|母题)|'
    r'首尾呼应|母题呼应|\bmotif[\s_]?callback\b)',
    re.IGNORECASE,
)

# --- FC Emotion (6) ---
_RE_REACTION_CONFLICT = re.compile(
    r'(?:吵架|争吵|争执|一直在吵|对峙|质问|谈判|沉默|没接话|没回话|没吭声|不说话了|停顿那一下|愣住|表情变化|眼神暗下去|眼神变化)',
    re.IGNORECASE,
)
_RE_REACTION_INSIGHT = re.compile(
    r'(?:观众才(?:知道|明白|读出|懂)|才看出来|已经决定|决定走|决定离开|情绪落差|留在听者|看她反应|看他反应|'
    r'留住反应|留反应|多留.{0,6}反应|停顿|沉默那一下|没接话那一下)',
    re.IGNORECASE,
)
_RE_REACTION_DIRECT = re.compile(
    r'(?:多留.{0,8}(?:反应时间|反应|听者表情)|留(?:住|下|一点).{0,6}反应|反应镜头停留|\breaction[\s_]?hold\b)',
    re.IGNORECASE,
)
_RE_EMOTIONAL_SPACE = re.compile(
    r'(?:插(?:入|一段)?空镜.{0,8}(?:缓冲|呼吸|留白)?|情绪留白|留白呼吸|给观众.{0,8}(?:喘口气|消化|呼吸空间)|'
    r'切点.{0,8}放宽呼吸|\bemotional[\s_]?space\b)',
    re.IGNORECASE,
)
_RE_BUILD_RELEASE = re.compile(
    r'(?:欲扬先抑|先抑后扬|先压后放|先压住.{0,12}再(?:爆发|释放)|先铺垫压抑.{0,12}再释放|蓄力.{0,10}再痛快释放|\bbuild[\s_]?release\b)',
    re.IGNORECASE,
)
_RE_PRE_CLIMAX_PAUSE = re.compile(
    r'(?:(?:高潮|爆发|爆点|落点|最燃).{0,8}(?:前|之前).{0,12}'
    r'(?:(?:抽空|停掉|静音|压低|抽掉).{0,8}(?:音乐|配乐|bgm)|把(?:音乐|配乐|bgm).{0,8}(?:抽空|停掉|静音|压低|抽掉))|'
    r'高潮前静默|高潮前抽空|抽空配乐|爆发前停音乐|\bpre[\s_]?climax[\s_]?pause\b)',
    re.IGNORECASE,
)
_RE_LINGER_ENDING = re.compile(
    r'(?:(?:结尾|尾镜|最后(?:一镜|一个镜头)?|片尾).{0,12}(?:多留|延长|慢一点|别急着切|不要急着切|不急着切|留余韵|留点余韵)|'
    r'余韵收尾|尾镜延长|\blinger[\s_]?ending\b)',
    re.IGNORECASE,
)
_RE_EMOTIONAL_CONTRAST = re.compile(
    r'(?:(?:去掉|删掉|撤掉).{0,10}(?:中间)?(?:缓冲|过场|过渡).{0,14}(?:直接|硬切|反差|并置|相撞)|'
    r'(?:情绪|一冷一热|一喜一悲).{0,10}(?:直接硬切|硬切并置|反差并置)|情绪反差并置|\bemotional[\s_]?contrast\b)',
    re.IGNORECASE,
)

# --- FC Transition / Connection (6) ---
_RE_EYELINE_MATCH = re.compile(
    r'(?:(?:顺着|跟着).{0,8}(?:眼神|视线|目光).{0,12}(?:切到|切向|接|看)|'
    r'先看.{0,8}(?:看出去|目光|眼神).{0,12}(?:再切|紧接).{0,8}(?:所看|对象|物件)|'
    r'视线匹配|视线接剪|\beyeline[\s_-]?match\b)',
    re.IGNORECASE,
)
_RE_GRAPHIC_MATCH = re.compile(
    r'(?:(?:形状|轮廓|构图|几何|物件位置).{0,12}(?:相似|一致|同位|吻合|匹配|呼应).{0,12}(?:切|接|跨场|转场|换场)|'
    r'图形匹配|构图匹配|形状匹配|\bgraphic[\s_-]?match\b)',
    re.IGNORECASE,
)
_RE_MOTION_MATCH = re.compile(
    r'(?:(?:顺着|沿着|承接).{0,10}(?:运动方向|运镜方向|速度方向|惯性|动势).{0,12}(?:切|接|接力|跨镜)|'
    r'动势匹配|运动方向匹配|速度匹配切|\bmotion[\s_-]?match\b)',
    re.IGNORECASE,
)
_RE_OCCLUSION_CUT = re.compile(
    r'(?:(?:前景|人物|物体|柱子|路人|擦肩).{0,12}(?:扫过|挡住|遮满|遮挡|穿过镜头).{0,14}(?:藏切点|隐藏切点|切镜|换场|切到下一)|'
    r'遮挡切换|前景遮挡切|\bocclusion[\s_-]?cut\b)',
    re.IGNORECASE,
)
_RE_SCALE_PROGRESSION = re.compile(
    r'(?:(?:从|先)(?:全景|远景|宽景|大景|建立空间).{0,14}(?:逐步|慢慢|递进|推进|切到|拉近到|过渡到).{0,12}(?:中景|近景|特写|细节)|'
    r'景别递进|由宽到紧|由远到近推进|\bscale[\s_]?progression\b)',
    re.IGNORECASE,
)
_RE_MATCH_CUT = re.compile(
    r'(?:(?:上一镜|前镜|前一个镜头).{0,22}(?:动作|挥手|推门|转身|姿态|发力).{0,20}(?:下一镜|后镜|直接接|顺着|衔接|接进)|'
    r'(?:顺着同一|沿同一|借同一个).{0,12}(?:动作|轨迹|发力).{0,12}(?:切到|接进|衔接|换场|切换)|'
    r'动作接剪|动作匹配切|动作匹配|动接动|\baction[\s_]?match[\s_]?cut\b|\bmatch[\s-]?cut\b)',
    re.IGNORECASE,
)

# --- FC Rhythm (6) ---
_RE_BURST_HOLD = re.compile(
    r'(?:(?:越剪越快|越来越快|连续急切|连切几镜|连续短镜|急切压迫|先快切).{0,18}(?:突然停|骤停|急停|停在|拉长|定住|长停)|'
    r'快慢反差|三短一长|急切后急停|\bburst[\s_]?hold\b)',
    re.IGNORECASE,
)
_RE_ACCEL_CUTS = re.compile(
    r'(?:越剪越快|越来越快|镜长.{0,6}(?:逐级|逐渐|越来越)(?:变短|收紧|递减)|节奏越收越紧|渐进加速|\baccelerating[\s_]?cuts?\b)',
    re.IGNORECASE,
)
_RE_WITHHOLD_BEAT = re.compile(
    r'(?:(?:故意|刻意).{0,8}(?:晚|延迟|慢|躲开|跳过).{0,8}(?:半拍|一拍|拍点|节拍).{0,8}切|'
    r'节奏欺骗|延拍落切|打破机械卡点|\bwithhold[\s_]?beat\b)',
    re.IGNORECASE,
)
_RE_ACCENT_CUT = re.compile(
    r'(?:(?:切点|这一刀|画面切).{0,10}(?:对准|踩准|滚到|落到|卡在).{0,10}(?:重音|重拍|鼓点|拍点)|'
    r'重音切换|重音落拍|踩重音切|\baccent[\s_]?cut\b)',
    re.IGNORECASE,
)
_RE_JUMP_COMPRESS = re.compile(
    r'(?:(?:同(?:一个)?镜头|镜内|过程太长|中间).{0,12}(?:掐掉|跳过|剪掉|删掉).{0,10}(?:中段|中间|重复过程|重复动作)|'
    r'跳切压缩|同镜跳切|\bjump[\s_]?compress\b)',
    re.IGNORECASE,
)
_RE_LONG_TAKE = re.compile(
    r'(?:不要拆碎|别拆碎|不拆碎|连成一镜|还原成?.{0,4}长镜|合并成?.{0,6}长镜|保留完整长镜|长镜停留|还原长镜头|\blong[\s_]?take\b)',
    re.IGNORECASE,
)

# --- FC Audiovisual (6) ---
_RE_JCUT_SOUND_FIRST = re.compile(
    r'(?:(?:门|画面|镜头|场景|人).{0,8}(?:还没开|还没推开|还没切|还没到|还没进|还没露|还没出来|未出现|之前).{0,14}(?:先听见|先听到|先响起|先传来|先入|声音先进|声先到)|'
    r'(?:先听见|先听到|先响起|先传来|声音先入|声音提前|环境音提前|海浪声提前|台词先进).{0,22}(?:画面还留在|镜头还留在|画面还在|还停在|再切|再看见|再进画面|画面才|切过去|引出|想到|想起)|'
    r'\bj[\s-]?cut\b)',
    re.IGNORECASE,
)
_RE_LCUT_SOUND_CARRY = re.compile(
    r'(?:(?:画面|镜头).{0,8}(?:已经切|切到|切走|转到|换到).{0,18}(?:刚才|上一场|上句|上一镜|那句|最后半句|尾音|余音|声音).{0,14}(?:还在|继续|延续|留在耳边|没断|带过去)|'
    r'(?:上句|上一场|刚才的).{0,10}(?:尾音|声音|话|环境声).{0,12}(?:延续到|带到|留在).{0,10}(?:下一镜|新画面|下场)|'
    r'\bl[\s-]?cut\b)',
    re.IGNORECASE,
)
_RE_SOUND_BRIDGE = re.compile(
    r'(?:(?:共用|同一段|同一个).{0,8}(?:声音|音效|声源).{0,12}(?:跨过|横跨|连起|缝合).{0,10}(?:切点|两场|两个场景)|'
    r'声音桥|声桥连接|\bsound[\s_]?bridge\b)',
    re.IGNORECASE,
)
_RE_SOUND_COUNTERPOINT = re.compile(
    r'(?:(?:声音|音效|声场).{0,10}(?:和|与)画面.{0,8}(?:反着来|反差|错位|对立)|'
    r'声画对位|音画反差|\bsound[\s_]?counterpoint\b)',
    re.IGNORECASE,
)
_RE_SOUND_DROP = re.compile(
    r'(?:(?:落点|重击后|震惊|消息落下|看到消息后|消息出现后|那一下).{0,12}(?:突然|瞬间|忽然)?'
    r'(?:(?:抽掉|抽空|压低|静音).{0,8}(?:背景声|环境声|声音|配乐)|把(?:背景声|环境声|声音|配乐).{0,8}(?:抽掉|抽空|压低|静音))|'
    r'落点短抽声|突然抽掉背景声|声音瞬间抽空|\bsound[\s_]?drop\b)',
    re.IGNORECASE,
)
_RE_ROOMTONE_FILL = re.compile(
    r'(?:(?:环境底噪|房间底噪|底噪|声床).{0,12}(?:延续|填补|填平|补齐|连贯|不断层|断口)|'
    r'消除死静音|填平声床断口|补环境底噪|\broomtone[\s_]?fill\b)',
    re.IGNORECASE,
)

# --- FC Information (6 + clean_dialogue_trim) ---
_RE_BROLL_EVIDENCE = re.compile(
    r'(?:(?:讲到|说到|解说|口播).{0,14}(?:叠|插|盖上|切出).{0,10}(?:证据|空镜|画面|实物|b[\s-]?roll)|'
    r'(?:可见证据|证据画面).{0,8}(?:叠证|补镜|佐证)|盖画面保原声|\bb[\s-]?roll\b|\bbroll[\s_]?evidence\b)',
    re.IGNORECASE,
)
_RE_DETAIL_FIRST = re.compile(
    r'(?:先(?:给|看|露|抛|放).{0,12}(?:特写|局部|细节|小物).{0,16}(?:再(?:让人)?看清|再看|再给|再切|再退回|再揭示).{0,12}(?:整间|全貌|全景|环境|屋子|空间)|'
    r'细节先行|先特写后全景|先局部再全貌|由近到远揭示|\bdetail[\s_]?first\b)',
    re.IGNORECASE,
)
_RE_MULTICAM_CUT = re.compile(
    r'(?:(?:锁(?:定|死)?主声|不切声|声音不断).{0,12}(?:切|换).{0,8}(?:机位|视角)|'
    r'多机位切换|切机位保主声|双机位切画|\bmulticam[\s_]?cut\b)',
    re.IGNORECASE,
)
_RE_COMPARISON_CUT = re.compile(
    r'(?:(?:前后|两版|A/?B).{0,10}(?:紧挨|并排|同尺度|等长).{0,10}(?:对比|对照|展示)|'
    r'对比展示|同尺度对比|\bcomparison[\s_]?cut\b)',
    re.IGNORECASE,
)
_RE_PROGRESSIVE_INFO = re.compile(
    r'(?:(?:先|按).{0,6}问题.{0,8}证据.{0,8}结论|信息递进|逻辑递进排列|理顺讲解顺序|\bprogressive[\s_]?info\b)',
    re.IGNORECASE,
)
_RE_INTERVIEW_CLEAN = re.compile(r'(?:访谈|采访|口播|对谈|纪录片人物|受访者|医生访谈|讲课|独白)', re.IGNORECASE)
_RE_TRIM_ONLY = re.compile(
    r'(?:只剪掉停顿|只去停顿|只删停顿|去气口|不要保留停顿|不保留停顿|'
    r'把句子中间多余的停顿剪掉|去掉多余的?停顿|剪掉多余的?停顿|删掉多余的?停顿|'
    r'剪掉多余的?气口|去掉多余的?气口|剪掉句中静音|删掉句中静音)',
    re.IGNORECASE,
)
_RE_TRIM_PAUSE_EXPLICIT = re.compile(
    r'(?:(?:把句子中间|句中)?(?:多余的?)?(?:停顿|气口|长静音|静音段).{0,6}(?:剪掉|删掉|去掉)|'
    r'(?:剪掉|删掉|去掉).{0,10}(?:多余的?)?(?:停顿|气口|长静音|静音段)|不要保留停顿|不保留停顿)',
    re.IGNORECASE,
)
_RE_FLUB_ONLY = re.compile(r'(?:去掉口误|删掉口误|剪掉口误)', re.IGNORECASE)
_RE_PRUNE_REDUNDANCY = re.compile(
    r'(?:(?:删掉|去掉|剪掉|精简|压缩).{0,10}(?:多余|冗余|拖沓|无用|重复).{0,8}(?:过场|镜头|画面|片段|过程)|'
    r'冗余删减|精简废镜头|\bprune[\s_]?redundancy\b)',
    re.IGNORECASE,
)

# --- EC Visual (14) ---
_RE_IMPACT_ACTION = re.compile(
    r'(?:拳|出拳|挥拳|重击|砸(?:下|在|向|中)?|撞击|拍击|踢中|劈砍|劈中|砍中|格挡|打在|击中|落地一砸|摔落)',
    re.IGNORECASE,
)
_RE_IMPACT_GOAL = re.compile(
    r'(?:没分量|不够重|没力道|没劲|打得飘|轻飘飘|冲击感|打击感|跟着一震|震一下|一震|震感|爆发瞬间|顿挫|发力感|砸出分量)',
    re.IGNORECASE,
)
_RE_POSE_ACTION = re.compile(
    r'(?:起跳|跳起(?:来)?|腾空|落地|出拳|挥拍|转身|跳跃|跃起|冲刺|往前跑|向前跑|动作|姿势)',
    re.IGNORECASE,
)
_RE_POSE_STAY_GOAL = re.compile(
    r'(?:同时看清|同时看见|同屏看清|同屏看见|一帧看清|留在原地|停在原地|冻在原地|定格在原地|'
    r'原地定格|定格残影|残影定格|时间静止|分身残影|(?:之前的动作|刚才的姿势|走过的姿势|跳起来的姿势).{0,12}(?:留|定格))',
    re.IGNORECASE,
)
_RE_PIXEL_TITLE = re.compile(
    r'(?:(?:片名|标题|大字|文字|字).{0,18}(?:散落|碎方块|小方块|像素块|马赛克块|方块).{0,16}(?:聚成|聚拢|拼成|拼出|汇成|合拢|组成)|'
    r'(?:散落|碎方块|小方块|像素块|方块).{0,18}(?:聚成|聚拢|拼成|拼出|汇成|合拢).{0,12}(?:片名|标题|字|文字))',
    re.IGNORECASE,
)
_RE_INTERLEAVE_SUBJECT = re.compile(r'(?:跑步的人|走过的人|人物|主角|奔跑|冲出画面|穿过画面|跑过|走过|前景人物|主体|肩膀|身体|背影)', re.IGNORECASE)
_RE_INTERLEAVE_TITLE = re.compile(
    r'(?:(?:片名|标题|大字|文字).{0,16}(?:留在.{0,6}(?:身后|背后|后面)|被.{0,8}(?:肩膀|身体|人|主体)挡住|藏在.{0,6}(?:身后|后面)|从.{0,6}(?:身后|背后)露出来)|'
    r'(?:人物|肩膀|身体|前景).{0,14}(?:挡住|遮住|穿过|压住).{0,10}(?:片名|标题|大字|文字))',
    re.IGNORECASE,
)
_RE_PERSP_TEXT = re.compile(
    r'(?:(?:片名|标题|大字|文字).{0,16}(?:从远到近|纵深|透视|立体|冲向镜头).{0,16}(?:层层|拖尾|轮廓|残影|重影|叠影)|'
    r'(?:层层|多层).{0,10}(?:透视|立体).{0,10}(?:文字|大字|标题|轮廓))',
    re.IGNORECASE,
)
_RE_RIBBED_GLASS = re.compile(
    r'(?:(?:隔着|透过|经过|穿过).{0,12}(?:竖条|条纹|长虹|楞纹|瓦楞|百叶).{0,6}玻璃.{0,14}(?:折射|扭曲|切片|错位|模糊|遮掩|过渡|光影)|'
    r'(?:竖条|条纹|长虹).{0,6}玻璃.{0,12}(?:折射|切片|扭曲|折光|错位))',
    re.IGNORECASE,
)
_RE_BAR_WIPE = re.compile(
    r'(?:(?:多道|多条|几条|错开|彩色|色带|横条).{0,12}(?:横条|色带|彩条|条纹).{0,14}(?:扫过|划过|遮满|盖满|擦除|换场|转场|切景)|'
    r'(?:活泼|轻快|卡通).{0,10}(?:横条|色带|彩条).{0,10}(?:转场|换场|遮罩))',
    re.IGNORECASE,
)
_RE_CUTOUT_JITTER = re.compile(
    r'(?:(?:抠像|人物|主体|贴纸|纸片|立绘).{0,16}(?:手绘白边|白边|粗描边|贴纸边|撕纸边).{0,16}(?:跳动|抖动|抽帧|低帧|一顿一顿|微抖)|'
    r'(?:白边|描边|轮廓).{0,12}(?:低帧|抽帧|像贴纸|像纸片).{0,12}(?:跳动|抖动|晃动))',
    re.IGNORECASE,
)
_RE_ANIME_FLAME = re.compile(
    r'(?:(?:二次元|动漫|赛璐璐|卡通|手绘|分色|扁平色块).{0,10}(?:火焰|火舌|烈焰|能量火|火光)|'
    r'(?:火焰|火舌).{0,12}(?:分色|色块|赛璐璐|手绘动漫|卡通化))',
    re.IGNORECASE,
)
_RE_CARD_FLIP = re.compile(
    r'(?:(?:标题|大字|文字|字牌|字母|牌面).{0,16}(?:翻牌|翻转板|翻面|翻过去).{0,16}(?:变成另一|切换成|露出背面|错色|彩边|rgb|红绿蓝)|'
    r'(?:翻牌|翻面).{0,12}(?:切标题|换字|变成另一行字))',
    re.IGNORECASE,
)
_RE_SUSPENDED_STRINGS = re.compile(
    r'(?:(?:片名|标题|文字|每个字|大字).{0,14}(?:细线|丝线|吊线|提线|木偶线).{0,14}(?:吊起|吊着|垂落|落下|晃动|轻摆|摇晃)|'
    r'(?:被|像被).{0,6}(?:细线|丝线|线).{0,8}(?:吊|提|拉)着.{0,12}(?:字|标题|片名))',
    re.IGNORECASE,
)
_RE_RADIAL_SPEED = re.compile(
    r'(?:(?:从画面中心|中心向外|四周).{0,14}(?:放射线|速度线|流光线条|冲刺线).{0,14}(?:爆射|冲击波|冲击感|推冲|隧道|穿梭)|'
    r'(?:速度线|放射线).{0,12}(?:环状冲击波|冲击波|向镜头冲|爆发加速))',
    re.IGNORECASE,
)
_RE_TWISTED_RING = re.compile(
    r'(?:(?:线条|线环|圆环|丝带|光环).{0,14}(?:扭缠|扭转|缠绕|交错环绕).{0,14}(?:立体|3d|雕塑|旋转形态|视觉主景|概念背景)|'
    r'(?:多层|发光|概念).{0,8}(?:线环|线条).{0,10}(?:扭成|缠成|雕塑))',
    re.IGNORECASE,
)
_RE_TEXT_VIDEO = re.compile(
    r'(?:(?:实景|画面|视频|动态影像|风景|海浪|城市).{0,14}(?:只在|藏在|嵌在|放进|透出在).{0,12}(?:大字|粗体字|标题|文字).{0,8}(?:笔画|轮廓|内部|里面)|'
    r'(?:大字|标题|文字).{0,10}(?:笔画|字形|轮廓)里.{0,10}(?:播放|透出|流动|装进).{0,10}(?:画面|视频|实景))',
    re.IGNORECASE,
)
_RE_EXPLORE_CRAFT_PROBLEM = re.compile(
    r'(?:(?:想让观众|希望观众|观众看|画面太|剪出来太|节奏太|转场太|衔接太|声音太|总觉得|怎么把|如何让|想要一种|想把这个镜头做得|怎么剪).{1,36}'
    r'(?:感|平|乱|断|跳|僵|慢|快|糊|不清|压迫|窒息|呼吸|转场|衔接|层|对比|反差|留白|推进|沉浸|撕裂|晕眩|失真|回响|错位|情绪|悲伤|悬疑|孤独|震惊))',
    re.IGNORECASE,
)
_RE_EMOTIONAL_REFRAME_OPEN = re.compile(
    r'(?:(?:同一段素材|这段素材|看了一眼手机|收到.{0,6}消息).{0,24}(?:怎么剪|不同情绪|悲伤|悬疑|愤怒|孤独|震惊|黑色幽默|没有说话))',
    re.IGNORECASE,
)


def mapped_recipe_names() -> set[str]:
    return set(RECIPE_INTENT_TO_NAME.values())


def infer_context_condition(text: str | None) -> str:
    s = str(text or '')
    if _BUSY_BG_RE.search(s):
        return 'busy_background'
    if _CLEAN_BG_RE.search(s):
        return 'clean_background'
    if _DIALOGUE_CTX_RE.search(s):
        return 'dialogue_scene'
    if _ACTION_CTX_RE.search(s):
        return 'action_scene'
    if _QUIET_CTX_RE.search(s):
        return 'quiet_scene'
    if _SHOWCASE_CTX_RE.search(s):
        return 'showcase_scene'
    return 'unspecified'


def _strip_for_intent_scan(text: str) -> str:
    s = str(text or '')
    if not s:
        return ''
    s = _MACHINE_TAG_LINE_RE.sub(' ', s)
    s = _URL_OR_PATH_RE.sub(' ', s)
    s = _QUOTED_DIALOGUE_RE.sub(' ', s)
    s = _STATIC_REF_RE.sub(' ', s)
    return re.sub(r'[ \t]+', ' ', s).strip()


def _extract_explicit_intent_tags(text: str) -> list[str]:
    found: list[str] = []
    for m in _EDIT_INTENT_TAG_RE.finditer(str(text or '')):
        tok = m.group(1).strip().lower()
        if tok in VALID_INTENTS and tok not in found:
            found.append(tok)
    return found


def _protect_narrative(text: str) -> str:
    out = text
    for src, tok in _PROTECTED_NARRATIVE_PHRASES:
        out = out.replace(src, tok)
    return out


def _restore_narrative(text: str) -> str:
    out = text
    for src, tok in _PROTECTED_NARRATIVE_PHRASES:
        out = out.replace(tok, src)
    return out


def _positive_sentence_windows(clean_text: str) -> list[str]:
    """Return positive-polarity local windows; never stitches across shot boundaries."""
    sents = [seg.strip() for seg in _SENTENCE_SPLIT_RE.split(clean_text) if seg.strip()]
    if not sents:
        return []
    pos_sents: list[tuple[str, bool]] = []
    for s in sents:
        prot = _protect_narrative(s)
        pos_spans, _ = _bindings.split_clause_polarity(prot)
        if not pos_spans:
            pos_sents.append(('', bool(_SHOT_BOUNDARY_RE.search(s))))
            continue
        restored = '，'.join(_restore_narrative(sp) for sp in pos_spans if sp.strip())
        pos_sents.append((restored, bool(_SHOT_BOUNDARY_RE.search(s))))

    windows: list[str] = []
    for i, (ps, _has_shot) in enumerate(pos_sents):
        if ps:
            windows.append(ps)
        if ps and i + 1 < len(pos_sents):
            nxt_ps, nxt_has_shot = pos_sents[i + 1]
            if nxt_ps and not nxt_has_shot and _CONTINUATION_START_RE.search(nxt_ps):
                pair = f'{ps}。{nxt_ps}'
                if len(pair) <= 220:
                    windows.append(pair)
    return windows


def _extract_constraints(clean_text: str) -> dict[str, Any]:
    prot_for_c = _protect_narrative(clean_text)
    no_vfx = bool(_NO_VFX_RE.search(clean_text))
    keep_audio = bool(_KEEP_ORIGINAL_AUDIO_RE.search(clean_text))
    audio_only = bool(_AUDIO_ONLY_RE.search(clean_text))
    visual_only = bool(_VISUAL_ONLY_RE.search(clean_text))
    advice_only = bool(_ADVICE_ONLY_RE.search(clean_text))
    no_cutout = bool(_NO_CUTOUT_RE.search(clean_text))
    no_audio_lead = bool(_NO_AUDIO_LEAD_RE.search(clean_text))
    no_reaction_hold = bool(_NO_REACTION_HOLD_RE.search(clean_text))
    no_impact = bool(_NO_IMPACT_RE.search(clean_text))
    no_order_change = bool(_NO_ORDER_CHANGE_RE.search(clean_text))
    no_delete_clip = bool(_NO_DELETE_CLIP_RE.search(clean_text))
    no_trim_pause = bool(_NO_TRIM_PAUSE_RE.search(prot_for_c))

    negated_recipes: set[str] = set()
    explicit_recipes: set[str] = set()
    for rname, pat in _NATURAL_NEGATED_RECIPES:
        if pat.search(clean_text):
            negated_recipes.add(rname)

    try:
        from openedit_engine import api as _api
        matched_b, neg_b = _bindings.match_recipe_bindings(clean_text, _api._EXECUTABLE_RECIPE_BINDINGS)
        negated_recipes.update(neg_b)
        for b in matched_b:
            rname = str(b.get('recipe') or '')
            if rname and rname not in negated_recipes:
                explicit_recipes.add(rname)
    except Exception:
        pass

    matched_fc, neg_fc = _fce.match_fc_recipes(prot_for_c)
    literal_fc = {str(item['intent']) for item in matched_fc if item.get('intent') and item['intent'] not in neg_fc}
    explicit_fc = _fce.explicit_fc_mentions(prot_for_c) - set(neg_fc)

    return {
        'no_vfx': no_vfx,
        'keep_original_audio': keep_audio,
        'audio_only': audio_only,
        'visual_only': visual_only,
        'advice_only': advice_only,
        'no_cutout': no_cutout,
        'no_audio_lead': no_audio_lead,
        'no_reaction_hold': no_reaction_hold,
        'no_impact': no_impact,
        'no_order_change': no_order_change,
        'no_delete_clip': no_delete_clip,
        'no_trim_pause': no_trim_pause,
        'negated_recipes': negated_recipes,
        'explicit_recipes': explicit_recipes,
        'negated_fc_recipes': set(neg_fc),
        'literal_fc_recipes': literal_fc,
        'explicit_fc_recipes': explicit_fc,
    }


def _merge_constraints(global_c: dict[str, Any], local_c: dict[str, Any]) -> dict[str, Any]:
    neg = set(global_c.get('negated_recipes') or ()) | set(local_c.get('negated_recipes') or ())
    exp = (set(global_c.get('explicit_recipes') or ()) | set(local_c.get('explicit_recipes') or ())) - neg
    neg_fc = set(global_c.get('negated_fc_recipes') or ()) | set(local_c.get('negated_fc_recipes') or ())
    lit_fc = (set(global_c.get('literal_fc_recipes') or ()) | set(local_c.get('literal_fc_recipes') or ())) - neg_fc
    exp_fc = (set(global_c.get('explicit_fc_recipes') or ()) | set(local_c.get('explicit_fc_recipes') or ())) - neg_fc
    return {
        'no_vfx': bool(global_c.get('no_vfx') or local_c.get('no_vfx')),
        'keep_original_audio': bool(global_c.get('keep_original_audio') or local_c.get('keep_original_audio')),
        'audio_only': bool(global_c.get('audio_only') or local_c.get('audio_only')),
        'visual_only': bool(global_c.get('visual_only') or local_c.get('visual_only')),
        'advice_only': bool(global_c.get('advice_only') or local_c.get('advice_only')),
        'no_cutout': bool(global_c.get('no_cutout') or local_c.get('no_cutout')),
        'no_audio_lead': bool(global_c.get('no_audio_lead') or local_c.get('no_audio_lead')),
        'no_reaction_hold': bool(global_c.get('no_reaction_hold') or local_c.get('no_reaction_hold')),
        'no_impact': bool(global_c.get('no_impact') or local_c.get('no_impact')),
        'no_order_change': bool(global_c.get('no_order_change') or local_c.get('no_order_change')),
        'no_delete_clip': bool(global_c.get('no_delete_clip') or local_c.get('no_delete_clip')),
        'no_trim_pause': bool(global_c.get('no_trim_pause') or local_c.get('no_trim_pause')),
        'negated_recipes': neg,
        'explicit_recipes': exp,
        'negated_fc_recipes': neg_fc,
        'literal_fc_recipes': lit_fc,
        'explicit_fc_recipes': exp_fc,
    }


# ---------------------------------------------------------------------------
# Lazy authoritative EC recipe metadata lookup
# ---------------------------------------------------------------------------
_RECIPE_META_CACHE: dict[str, dict[str, Any]] = {}


def get_recipe_metadata(recipe_name: str) -> dict[str, Any] | None:
    if not recipe_name:
        return None
    if recipe_name in _RECIPE_META_CACHE:
        return dict(_RECIPE_META_CACHE[recipe_name])
    try:
        from openedit_engine import api as _api
        target_binding = next(
            (b for b in _api._EXECUTABLE_RECIPE_BINDINGS if b.get('recipe') == recipe_name),
            None,
        )
        if target_binding is None:
            return None
        entries, _ = _api._executable_recipe_entries([target_binding])
        entry = next((e for e in entries if e.get('recipe') == recipe_name), None)
        if entry is None:
            return None
        _RECIPE_META_CACHE[recipe_name] = entry
        return dict(entry)
    except Exception:
        return None


def _sanitize_limitation(text: str) -> str:
    s = str(text or '').strip()
    for demo in _DEMO_TEMPLATE_STRINGS:
        s = s.replace(demo, '')
    return s


# ---------------------------------------------------------------------------
# Intent detection + table-driven builder
# ---------------------------------------------------------------------------
def _detect_intents(windows: list[str], constraints: dict[str, Any]) -> list[tuple[str, list[str]]]:
    found: dict[str, list[str]] = {}
    neg_fc = set(constraints.get('negated_fc_recipes') or ())

    def _add(intent: str, tag: str) -> None:
        if intent in neg_fc:
            return
        tags = found.setdefault(intent, [])
        if tag not in tags:
            tags.append(tag)

    for w in windows:
        # 1. EC Visual high-precision intents
        if _RE_IMPACT_ACTION.search(w) and _RE_IMPACT_GOAL.search(w) and not constraints.get('no_impact'):
            _add('impact_weight', 'cue:impact_action+weight_goal')
        if _RE_POSE_ACTION.search(w) and _RE_POSE_STAY_GOAL.search(w):
            _add('pose_freeze_trail', 'cue:multi_pose_stay_in_place')
        if _RE_PIXEL_TITLE.search(w):
            _add('pixel_title_converge', 'cue:scattered_blocks_to_title')
        if _RE_INTERLEAVE_SUBJECT.search(w) and _RE_INTERLEAVE_TITLE.search(w):
            _add('subject_title_interleave', 'cue:subject_occludes_title')
        if _RE_PERSP_TEXT.search(w):
            _add('perspective_title_echo', 'cue:perspective_title_echo')
        if _RE_RIBBED_GLASS.search(w):
            _add('ribbed_glass_refract', 'cue:ribbed_glass_refraction')
        if _RE_BAR_WIPE.search(w):
            _add('bar_wipe_transition', 'cue:staggered_bar_wipe_cut')
        if _RE_CUTOUT_JITTER.search(w):
            _add('cutout_jitter_edge', 'cue:cutout_handdrawn_jitter_edge')
        if _RE_ANIME_FLAME.search(w):
            _add('cel_anime_flame', 'cue:stylized_cel_flame')
        if _RE_CARD_FLIP.search(w):
            _add('card_flip_title', 'cue:title_card_flip_rgb')
        if _RE_SUSPENDED_STRINGS.search(w):
            _add('suspended_string_title', 'cue:string_suspended_title')
        if _RE_RADIAL_SPEED.search(w):
            _add('radial_speed_burst', 'cue:radial_speed_tunnel')
        if _RE_TWISTED_RING.search(w):
            _add('twisted_ring_form', 'cue:twisted_ring_3d_sculpture')
        if _RE_TEXT_VIDEO.search(w):
            _add('text_video_window', 'cue:video_inside_title_glyphs')

        # 2. FC Narrative (6)
        w_delayed = bool(_RE_DELAYED_REVEAL.search(w))
        if w_delayed:
            _add('delayed_reveal', 'cue:reaction_before_answer')
        if _RE_RESULT_FIRST.search(w):
            _add('result_first', 'cue:outcome_before_cause')
        if _RE_FLASHBACK_INSERT.search(w):
            _add('flashback_insert', 'cue:insert_past_and_return')
        if _RE_CROSS_CUT.search(w):
            _add('cross_cut', 'cue:simultaneous_interleave')
        if _RE_PARALLEL_MONTAGE.search(w):
            _add('parallel_montage', 'cue:thematic_parallel_juxtapose')
        if _RE_MOTIF_CALLBACK.search(w):
            _add('motif_callback', 'cue:opening_ending_motif_echo')

        # 3. FC Rhythm (check burst_hold BEFORE accelerating_cuts & reaction_hold!)
        w_burst = bool(_RE_BURST_HOLD.search(w))
        if w_burst:
            _add('burst_hold', 'cue:fast_burst_then_sudden_hold')
        elif _RE_ACCEL_CUTS.search(w):
            _add('accelerating_cuts', 'cue:progressive_shorter_cuts')
        if _RE_WITHHOLD_BEAT.search(w):
            _add('withhold_beat', 'cue:delay_cut_past_beat')
        if _RE_ACCENT_CUT.search(w):
            _add('accent_cut', 'cue:cut_on_audio_accent')
        if _RE_JUMP_COMPRESS.search(w):
            _add('jump_compress', 'cue:excise_middle_process')
        if _RE_LONG_TAKE.search(w):
            _add('long_take', 'cue:restore_continuous_take')

        # 4. FC Emotion (6)
        if not w_delayed and not w_burst and not constraints.get('no_reaction_hold'):
            if (_RE_REACTION_CONFLICT.search(w) and _RE_REACTION_INSIGHT.search(w)) or _RE_REACTION_DIRECT.search(w):
                _add('reaction_hold', 'cue:conflict_silence_reaction')
        if _RE_EMOTIONAL_SPACE.search(w):
            _add('emotional_space', 'cue:breathing_pillow_or_handles')
        if _RE_BUILD_RELEASE.search(w):
            _add('build_release', 'cue:suppress_then_release_arc')
        if _RE_PRE_CLIMAX_PAUSE.search(w):
            _add('pre_climax_pause', 'cue:music_pause_before_climax')
        if _RE_LINGER_ENDING.search(w):
            _add('linger_ending', 'cue:extend_real_tail_ending')
        if _RE_EMOTIONAL_CONTRAST.search(w):
            _add('emotional_contrast', 'cue:drop_buffer_hard_contrast')

        # 5. FC Transition / Connection (6, specific before generic match cut)
        w_spec_tr = False
        if _RE_EYELINE_MATCH.search(w):
            _add('eyeline_match', 'cue:looker_to_object_eyeline')
            w_spec_tr = True
        if _RE_GRAPHIC_MATCH.search(w):
            _add('graphic_match', 'cue:shape_composition_match')
            w_spec_tr = True
        if _RE_MOTION_MATCH.search(w):
            _add('motion_match', 'cue:optical_flow_direction_match')
            w_spec_tr = True
        if _RE_OCCLUSION_CUT.search(w):
            _add('occlusion_cut', 'cue:foreground_wipe_occlusion_cut')
            w_spec_tr = True
        if _RE_SCALE_PROGRESSION.search(w):
            _add('scale_progression', 'cue:wide_to_detail_progression')
            w_spec_tr = True
        if not w_spec_tr and _RE_MATCH_CUT.search(w):
            _add('action_match_cut', 'cue:cross_cut_motion_continuity')

        # 6. FC Audiovisual (6)
        if _RE_JCUT_SOUND_FIRST.search(w) and not constraints.get('no_audio_lead'):
            _add('j_cut_audio_lead', 'cue:sound_before_picture_cut')
        if _RE_LCUT_SOUND_CARRY.search(w):
            _add('l_cut_audio_carry', 'cue:audio_carries_over_cut')
        if _RE_SOUND_BRIDGE.search(w):
            _add('sound_bridge', 'cue:shared_sound_spans_cut')
        if _RE_SOUND_COUNTERPOINT.search(w):
            _add('sound_counterpoint', 'cue:contrasting_sound_over_picture')
        if _RE_SOUND_DROP.search(w) and 'pre_climax_pause' not in found:
            _add('sound_drop', 'cue:drop_sound_after_hit')
        if _RE_ROOMTONE_FILL.search(w) and 'l_cut_audio_carry' not in found and 'j_cut_audio_lead' not in found:
            _add('roomtone_fill', 'cue:fill_ambient_bed_gap')

        # 7. FC Information (6 + clean_dialogue_trim)
        if _RE_BROLL_EVIDENCE.search(w):
            _add('broll_evidence', 'cue:overlay_muted_visual_proof')
        if _RE_DETAIL_FIRST.search(w):
            _add('detail_first', 'cue:close_detail_before_wide')
        if _RE_MULTICAM_CUT.search(w):
            _add('multicam_cut', 'cue:switch_synced_camera_lock_audio')
        if _RE_COMPARISON_CUT.search(w):
            _add('comparison_cut', 'cue:adjacent_equal_scale_compare')
        if _RE_PROGRESSIVE_INFO.search(w):
            _add('progressive_info', 'cue:question_evidence_conclusion')
        if not constraints.get('no_trim_pause'):
            if _RE_TRIM_PAUSE_EXPLICIT.search(w) or (_RE_INTERVIEW_CLEAN.search(w) and _RE_TRIM_ONLY.search(w)):
                _add('clean_dialogue_trim', 'cue:restrained_interview_trim')
            elif _RE_INTERVIEW_CLEAN.search(w) and (
                constraints.get('no_vfx') or constraints.get('keep_original_audio') or _RE_FLUB_ONLY.search(w)
            ):
                _add('clean_dialogue_trim', 'cue:restrained_interview_baseline_only')
            elif _RE_PRUNE_REDUNDANCY.search(w) and not constraints.get('no_delete_clip'):
                _add('prune_redundancy', 'cue:remove_redundant_transit')

    # Positive explicit EC recipe mentions map to actionable intents (unless negated)
    for rname in sorted(constraints.get('explicit_recipes') or ()):
        it = RECIPE_NAME_TO_INTENT.get(rname)
        if it and it not in found:
            _add(it, f'explicit_recipe:{rname}')

    # Positive literal FC recipe IDs/Chinese names also map unless negated or shadowed by specialized variant
    for fc_it in sorted(constraints.get('literal_fc_recipes') or ()):
        if fc_it == 'prune_redundancy' and ('clean_dialogue_trim' in found or constraints.get('no_delete_clip')):
            continue
        if fc_it == 'accelerating_cuts' and 'burst_hold' in found:
            continue
        if fc_it == 'reaction_hold' and ('delayed_reveal' in found or 'burst_hold' in found):
            continue
        if fc_it == 'pre_climax_pause' and 'sound_drop' in found:
            continue
        if fc_it == 'roomtone_fill' and ('l_cut_audio_carry' in found or 'j_cut_audio_lead' in found):
            continue
        if fc_it not in found:
            _add(fc_it, f'explicit_fc:{fc_it}')

    return list(found.items())


_RECIPE_CRAFT_TABLE: dict[str, dict[str, Any]] = {
    'impact_weight': {
        'goal': '让落拳/重击更有分量、观众跟着一震，同时下一秒仍看得清表情',
        'baseline': '先核实蓄力预压、精准接触帧与受击反作用，收紧出拳前冗余并在接触点落切点配干脆撞击起音，下一秒留清面部表情',
        'choice': '常规主选先调接触点切剪、压紧预备动作并立住撞击起音、保住下一秒表情；仅当风格与匹配底片允许时短试 ink_impact_flash',
        'action': '先在接触帧调整切点与撞击声并留清表情；若短试 ink_impact_flash 须喂入与时间窗对齐的本地底片 clip 并提供精准 impact_time（全画面替换，闪后立刻恢复清晰表情）',
        'needs': ['精准接触帧 impact_time 与帧对齐本地底片 clip（全画面替换，非透明叠加）'],
        'verify': ['与无闪帧基线做短段对比，核对接触瞬间震感与闪后下一秒表情清晰未被盖住', '核查 audit 中 blowout_frames 与 luma_shocks 仅落在极短接触瞬间'],
        'fallback': '若闪帧抢走或盖住表情、风格跳戏或底片未对齐，立即撤掉配方退回切点+撞击声',
        'baseline_primary': True,
    },
    'pose_freeze_trail': {
        'goal': '人在向前运动的同时，把起跳、腾空、落地等历史姿势原地定格留存',
        'baseline': '按起跳—腾空—落地三拍动作快切或分屏对照展示关键姿态',
        'choice': '用 freeze_pose_trail 按采样时间点冻结历史姿势并保留活体前景（不拿延时平移重影冒充）',
        'action': '将带真实透明 Alpha 通道的动态人物视频喂入 freeze_pose_trail 的 foreground，对准起跳到落地区间设 3–6 份快照并保持 live_hero=true',
        'needs': ['带真实透明 Alpha 通道的动态视频前景（ProRes 4444 .mov）；普通单张静图或未抠像视频不可用'],
        'verify': ['抽帧核对各历史姿势永久停在原地不平移且透明边缘无黑框', '与普通快切版对照确认多姿势叠放后依然清晰'],
        'fallback': '若缺少真透明动态前景、抠像毛边重或仅有一张静图，退回三拍分段接剪或先做 openedit matting',
        'requires_cutout': True,
        'requires_alpha_video': True,
    },
    'pixel_title_converge': {
        'goal': '让片名像散落的碎方块逐步聚拢成清晰可读的字形',
        'baseline': '无框静态片名或克制淡入，不加碎块汇聚动效',
        'choice': '用 pixel_type_converge 生成透明 ProRes 4444 片名叠层，末尾留足清晰认读停留',
        'action': '传入项目真实片名文案（text，<=24字），duration 设 >=2.2s 保证聚拢后留足读字时间，叠于干净底景上方并与静态片名对比',
        'needs': ['项目真实片名文案（text，<=24字）及足够背景反差'],
        'verify': ['抽检片头分散态、中段聚拢态与结尾静止态，确认最终字形完整且未盖住主体/字幕', '该配方为商业机制近似，不保证左右两侧逐粒独立轨迹'],
        'fallback': '若底图纹理太杂发糊或片长不够认读，立即退回高对比无框静态片名',
    },
    'subject_title_interleave': {
        'goal': '让前景人物从片名前方穿过，使片名自然留在身后被肩膀遮挡',
        'baseline': '把片名排在人物轨迹外的画面留白区，避免压脸或遮挡混淆',
        'choice': '用 subject_interleave_stage 搭建「背景 → 标题层 → 真透明人物前景」三层穿插结构',
        'action': '确认层序为底景在下、片名居中、真透明人物前景在最上；传入 foreground 与真实 headline/headline_image 并微调遮挡位置',
        'needs': ['真透明人物前景 foreground（非绿幕须先 matting）与真实标题文案或标题图 headline_image'],
        'verify': ['动态视频或原生文本不能仅信 plan_transform_estimate，必须实渲染抽帧核验肩膀与笔画遮挡边缘'],
        'fallback': '若抠像毛边重或遮挡面积过大看不清标题，改回人物轨迹外侧留白落字',
        'requires_cutout': True,
    },
    'perspective_title_echo': {
        'goal': '让片名大字沿纵深由远及近推进并拖出层层立体轮廓',
        'baseline': '普通无框大字缩放或直接定版',
        'choice': '用 perspective_text_echo 生成透明 3D 透视文字拖尾叠层',
        'action': '传入真实标题 text（<=32字）并调 focal_preset 与 echoes，中后段验收近景主字压住远处残影',
        'needs': ['真实标题文案 text'],
        'verify': ['抽检中后段帧确认主字清晰且未与底景打架'],
        'fallback': '底景复杂导致残影发乱时减层数或退回静态大字',
    },
    'ribbed_glass_refract': {
        'goal': '借竖条长虹玻璃折光错位给画面增加朦胧质感或遮掩过渡',
        'baseline': '用焦外虚化或柔和叠化过渡',
        'choice': '用 ribbed_glass_refraction 对本地底片做长虹竖条折光切片（全画面替换）',
        'action': '喂入与时间窗对齐的本地底片 clip，调 flutes 与 softness，仅在目标过渡段使用',
        'needs': ['本地底片 clip（全画面处理，非透明叠层）'],
        'verify': ['抽帧核对条纹折痕连贯、无透明黑洞且关键主体可辨'],
        'fallback': '画面信息被条纹打碎看不清主体时退回焦外或叠化',
    },
    'bar_wipe_transition': {
        'goal': '用多道错开色带横扫遮满画面，完成利落活泼的切点换场',
        'baseline': '按动作或节奏直接硬切',
        'choice': '用 cartoon_bar_wipe 在两镜真实切点叠放首尾透明、中点全遮挡的错帧横条转场',
        'action': '把叠层中点精确压在相邻两镜切点上，按片子色盘配置 colors，时长控在 0.5–1.2s',
        'needs': ['真实两镜切点与契合当前片子的色板'],
        'verify': ['核对首尾帧全透明、中点切点帧完全遮挡且颜色不跳戏'],
        'fallback': '风格过于卡通与题材不符时撤掉退回硬切',
    },
    'cutout_jitter_edge': {
        'goal': '给抠像主体加上手绘感白边与低帧贴纸微抖',
        'baseline': '主体干净抠像直接叠放，不加描边抖动',
        'choice': '用 cutout_jitter_outline 为真透明主体叠手绘抽帧白边',
        'action': '传入真透明抠像 foreground，设 outline_px 与 jitter_fps（4–6fps），保持外部 Alpha 干净',
        'needs': ['真透明 RGBA 抠像图或视频 foreground'],
        'verify': ['抽帧核对主体外沿白边干净、抖动幅度和频次自然不遮脸'],
        'fallback': '边缘杂乱或画风不搭时撤掉白边退回干净抠像',
        'requires_cutout': True,
    },
    'cel_anime_flame': {
        'goal': '在二次元/风格化动作或发力瞬间叠放手绘分色赛璐璐火焰',
        'baseline': '靠动作节奏、色彩对比与实拍火光/音效表现能量感',
        'choice': '用 anime_flame 生成透明 ProRes 4444 分色赛璐璐火焰叠层',
        'action': '按场景色盘设 core_color/mid_color/outer_color 与 turbulence，仅短时覆于发力点',
        'needs': ['契合片子色盘的参数与克制作用时窗'],
        'verify': ['抽帧核对火焰分色边缘清晰、不挡主角面部与字幕'],
        'fallback': '与写实画风违和时立刻撤掉，改用节奏与声效表现力量',
    },
    'card_flip_title': {
        'goal': '让标题像翻牌板翻面切换到另一行字并带轻度 RGB 错色描边',
        'baseline': '两行标题按节拍干净硬切或渐隐切换',
        'choice': '用 rgb_card_flip 制作翻面双字牌透明叠层',
        'action': '同时提供真实的 front text 与 back_text（<=18字），中点翻面与节拍对齐',
        'needs': ['真实正反两行标题 text 与 back_text'],
        'verify': ['抽检翻面前、翻面中点与背面定版帧，确认两行字均清晰无裁切'],
        'fallback': '信息密度过高或偏炫时退回干脆两拍硬切标题',
    },
    'suspended_string_title': {
        'goal': '让片名文字像被细线吊起垂落并带轻摆仪式感',
        'baseline': '极简静态居中/偏轴片名',
        'choice': '用 suspended_type_strings 生成悬丝吊线字透明叠层',
        'action': '传入简短真实标题 text（<=12字），调 swing_deg 与 string_color，留足垂落定版时间',
        'needs': ['简短真实标题 text（<=12字）'],
        'verify': ['抽帧确认垂落到位后文字稳固可读、细线不与杂乱背景混淆'],
        'fallback': '背景线条杂乱看不清悬丝时退回无框静态片名',
    },
    'radial_speed_burst': {
        'goal': '在冲刺或爆发瞬间从画面中心向外爆射速度线与环状冲击波',
        'baseline': '用紧切节奏、运镜急推与音效表现速度冲击',
        'choice': '用 radial_speed_tunnel 生成透明放射速度线与冲击波叠层',
        'action': '将叠层对齐爆发短窗（0.5–1.5s），调 ring_count 与配色避免遮住中心主体',
        'needs': ['明确的爆发短时段与中心安全留空'],
        'verify': ['抽帧确认中心主体清晰可见、外圈速度线发散连贯'],
        'fallback': '画面过花抢主体时减线密度或退回纯节奏+运镜',
    },
    'twisted_ring_form': {
        'goal': '用扭缠旋转的多层发光线环打造概念立体视觉主景或片头背景',
        'baseline': '极简暗底/几何留白背景衬托主体',
        'choice': '用 twisted_ring_sculpture 生成旋转线环立体雕塑透明叠层',
        'action': '调 rings、twist_turns 与主题色，作为片头或独立空镜概念视觉使用',
        'needs': ['明确色盘与独立展示时段（勿直接糊在人脸或密字幕上）'],
        'verify': ['抽帧确认旋转形态连贯、高光不过曝且不干扰叠加文字可读性'],
        'fallback': '概念元素压过主体信息时撤回改用纯暗留白底',
    },
    'text_video_window': {
        'goal': '让动态实景画面在粗体大字笔画内部透视播放',
        'baseline': '在压暗实景上直接叠高对比无框标题',
        'choice': '用 text_video_knockout 将实景视频作为大字笔画填充层',
        'action': '传入本地填充视频 video 与简短粗体文案 text，调 stroke_width 保住轮廓可读性',
        'needs': ['本地填充视频 video 与简短粗体文案 text'],
        'verify': ['抽帧确认字形轮廓清晰、高光未吞掉笔画边缘'],
        'fallback': '细笔画或过亮底片导致看不清字时退回暗底+无框实字',
    },
}


def _build_research_decision(
    clean_text: str,
    evidence: list[str],
    scope: dict[str, Any],
    bm25_hits: list[dict[str, Any]] | None,
    context_condition: str,
    *,
    include_emotional_reframe: bool = False,
) -> dict[str, Any]:
    top_hit = next((h for h in (bm25_hits or []) if isinstance(h, dict) and h.get('guide')), None)
    guide_id = top_hit['guide'] if top_hit else (_fce.FC_GUIDE if include_emotional_reframe else 'reference/creative-knowledge-techniques')
    sec = f"{guide_id}#{top_hit.get('section', '')}" if top_hit else guide_id
    line_suffix = f" (L{top_hit['line']})" if (top_hit and top_hit.get('line')) else ''

    if include_emotional_reframe:
        trial = '保持同一份原始素材零特效，先定唯一情绪目标，再选 1 个 FC 结构/节奏/声画变量（如延迟揭示 vs 反应停留 vs 落点抽声）做 3s 对照'
        falsify = '用 Walter Murch 六问复核情绪与信息是否真实改变，未改善则撤回换另一条 FC 思路'
    elif re.search(r'(?:压迫|窒息|晕眩|错位|回忆|梦境|失真)', clean_text):
        trial = '对比“收窄景别+延长静止停留并抽空配乐留低频环境声”与“常规节奏硬切”两版 3s 短样'
        falsify = '若连续观看未产生更强紧绷/抽离感或观众看不清空间关系，退回常规剪法'
    elif re.search(r'(?:节奏|太慢|太快|太拖|太平|太乱)', clean_text):
        trial = '对比“删去中间过渡冗余帧、制造 3 短 1 长镜长反差”与“原节奏直出”两版 4s 短样'
        falsify = '若切短后动作因果断裂或读不清信息，立即放回必要停留'
    elif re.search(r'(?:空间|跳轴|方向|位置|混淆)', clean_text):
        trial = '在切点前补一个视线/手部交接过渡镜或核对 cut_boundaries.jpg 空间轴线，与原硬切对照'
        falsify = '若补镜后仍跳轴，换景别落差更大的机位而非加转场遮丑'
    else:
        trial = '保留无特效基线，在独立副本只改切点位置或独立环境声进出点做一个 3s 单变量对照短样'
        falsify = '连续两轮单变量对比无肉眼/听感明显提升即停手退回基线'

    dec: dict[str, Any] = {
        'intent': 'explore_unknown_craft',
        'scope': scope,
        'context_condition': context_condition,
        'goal': '同一份素材可依情绪目标衍生不同纯剪辑路径，先定目标再做单变量有界试验' if include_emotional_reframe else '当前诉求超出固定配方映射，结合真实命中资料做单变量有界试验',
        'evidence': evidence,
        'baseline': '先做一版无特效朴素剪法作为参照基准',
        'choice': f'先读命中资料 {sec}{line_suffix}，在本项目做一次单变量对照短样：{trial}',
        'action': f'读取 {sec}{line_suffix}，只改动单一变量完成短样试验并用 practice-compare 对照基线，绝不编造不存在的配方',
        'alternative': '若当前开源能力无法保真达成该表现，明确记录能力缺口并选保留叙事作用的可执行替代',
        'recipe': None,
        'fc_recipe': None,
        'required_inputs': [],
        'needs': ['先明确想让观众产生哪一种主导情绪，再绑定具体镜头与唯一改动变量'],
        'state': 'research',
        'verify': [falsify, '按实看结果记入本项目复盘，不泛化为全局定律'],
        'fallback': '两到三轮单变量短试无明显改善时退回朴素基线',
        'guide': guide_id,
    }
    if include_emotional_reframe:
        dec['thinking_options'] = [
            {'mood': p['mood'], 'label_zh': p['label_zh'], 'fc_recipes': list(p['fc_recipes']), 'how': p['how']}
            for p in _fce.EMOTIONAL_REFRAME_PATTERNS
        ]
        dec['murch_questions'] = [dict(q) for q in _fce.MURCH_SIX_QUESTIONS]
    return dec


def _build_fc_decision(
    intent: str,
    evidence: list[str],
    scope: dict[str, Any],
    constraints: dict[str, Any],
    *,
    context_condition: str,
    plan_ctx: dict[str, Any],
) -> dict[str, Any]:
    spec = _fce.get_fc_recipe(intent)
    if not spec:
        return {}

    audio_only = bool(constraints.get('audio_only'))
    visual_only = bool(constraints.get('visual_only'))
    no_order = bool(constraints.get('no_order_change'))
    no_vfx = bool(constraints.get('no_vfx'))
    mode = spec.get('mode', 'video')

    has_ind_audio = bool(plan_ctx.get('has_independent_audio'))
    has_music_audio = bool(plan_ctx.get('has_music_audio'))
    has_prev_cut = bool(plan_ctx.get('has_prev_cut'))
    has_next_cut = bool(plan_ctx.get('has_next_cut'))
    has_clip_media = bool(plan_ctx.get('has_clip_media'))

    # Respect strict channel / order / non-executable baseline constraints
    if intent == 'clean_dialogue_trim' and 'cue:restrained_interview_baseline_only' in evidence and 'cue:restrained_interview_trim' not in evidence:
        return {
            'intent': intent, 'fc_recipe': None, 'family': spec['family'], 'family_zh': spec['family_zh'],
            'scope': scope, 'context_condition': context_condition, 'goal': spec['goal'],
            'evidence': list(evidence),
            'baseline': spec['baseline'],
            'choice': '未明确要求裁剪停顿（或仅提口误需人工语义核对），保持完整原声整段直出、零特效',
            'action': '不自动切剪停顿也不加视觉特效；若确需去句中无效长静音，请明确说明剪掉多余停顿',
            'alternative': spec['alternative'], 'recipe': None, 'required_inputs': [],
            'needs': ['如需自动去句中长静音请明确提出，口误删改需逐句实听核对'],
            'state': 'baseline', 'verify': ['核对完整原声未遭误剪且零特效'], 'fallback': spec['baseline'],
            'guide': f'{spec["guide"]}#{spec["anchor"]}',
        }

    # Only clean_dialogue_trim cuts synced video+audio together; _AUDIO_FC_INTENTS (including J/L, sound_bridge,
    # sound_counterpoint) ONLY modify independent audio tracks and MUST be allowed under audio_only!
    if (visual_only or audio_only) and intent == 'clean_dialogue_trim':
        which = '不动声音' if visual_only else '不动画面'
        return {
            'intent': intent, 'fc_recipe': None, 'family': spec['family'], 'family_zh': spec['family_zh'],
            'scope': scope, 'context_condition': context_condition, 'goal': spec['goal'],
            'evidence': evidence + [f'constraint:{"visual_only" if visual_only else "audio_only"}'],
            'baseline': spec['baseline'],
            'choice': f'当前要求{which}，而 {spec["name_zh"]} 需要同步裁剪音画，暂缓执行',
            'action': '保持当前音画时间轴不变，待解除单通道锁定后再裁剪气口',
            'alternative': spec['baseline'], 'recipe': None, 'required_inputs': [],
            'needs': ['需允许音画联动裁剪以防声画错位'], 'state': 'hold',
            'verify': ['核对原音轨与画面均未被改动'], 'fallback': spec['baseline'],
            'guide': f'{spec["guide"]}#{spec["anchor"]}',
        }

    if visual_only and intent in _AUDIO_FC_INTENTS:
        return {
            'intent': intent, 'fc_recipe': None, 'family': spec['family'], 'scope': scope,
            'context_condition': context_condition, 'goal': spec['goal'],
            'evidence': evidence + ['constraint:visual_only'],
            'baseline': spec['baseline'],
            'choice': f'当前要求不动声音，暂缓 {spec["name_zh"]} 音轨调整',
            'action': '保留当前音轨时间与增益不变，仅通过画面切点衔接',
            'alternative': spec['alternative'], 'recipe': None, 'required_inputs': [],
            'needs': ['需放开独立音轨调整限制'], 'state': 'hold',
            'verify': ['核对原音轨时间与增益未被修改'], 'fallback': spec['baseline'],
            'guide': f'{spec["guide"]}#{spec["anchor"]}',
        }

    if audio_only and intent not in _AUDIO_FC_INTENTS:
        if intent == 'reaction_hold':
            return {
                'intent': intent, 'fc_recipe': None, 'family': spec['family'], 'scope': scope,
                'context_condition': context_condition, 'goal': '借沉默停顿和情绪落差传达人物转折',
                'evidence': evidence + ['constraint:audio_only'],
                'baseline': '保持现有画面切点不变，仅在沉默落点收轻或抽空配乐',
                'choice': '当前要求只动声音/不动画面，仅用配乐留白与环境底噪立住沉默落差',
                'action': '不改画面切点，在沉默落点前收轻或抽空 BGM（保留真实房间底噪，不做死静音），不加视觉特效',
                'alternative': '若放开画面剪辑，可将画面多留在听者表情 1.0–2.5s',
                'recipe': None, 'required_inputs': [], 'needs': ['核对沉默起止秒数与底噪连续性'],
                'state': 'baseline', 'verify': ['试听确认环境底噪连贯无断层'], 'fallback': '维持原音画同步',
                'guide': f'{spec["guide"]}#{spec["anchor"]}',
            }
        return {
            'intent': intent, 'fc_recipe': None, 'family': spec['family'], 'scope': scope,
            'context_condition': context_condition, 'goal': spec['goal'],
            'evidence': evidence + ['constraint:audio_only'],
            'baseline': '保持当前画面轨道与切点不变',
            'choice': f'当前要求只动声音/不动画面，暂缓 {spec["name_zh"]}',
            'action': '保留现有画面切点、顺序与字幕不动，仅调整指定音轨',
            'alternative': spec['baseline'], 'recipe': None, 'required_inputs': [],
            'needs': ['如需调整画面切点或顺序，请放开画面限制'], 'state': 'hold',
            'verify': ['核对画面与字幕轨未被改动'], 'fallback': '保持原画面不变',
            'guide': f'{spec["guide"]}#{spec["anchor"]}',
        }

    if no_order and intent in _REORDER_FC_INTENTS:
        return {
            'intent': intent, 'fc_recipe': None, 'family': spec['family'], 'scope': scope,
            'context_condition': context_condition, 'goal': spec['goal'],
            'evidence': evidence + ['constraint:no_order_change'],
            'baseline': spec['baseline'],
            'choice': f'当前要求保持原镜头顺序不变，暂缓 {spec["name_zh"]}',
            'action': '保持现有镜序不变，优先通过切点停留、景别衔接或声音层次调整张力',
            'alternative': spec['alternative'], 'recipe': None, 'required_inputs': [],
            'needs': ['如需调整叙事或景别顺序，请放开顺序限制'], 'state': 'hold',
            'verify': ['核对原镜头顺序未被调换'], 'fallback': spec['baseline'],
            'guide': f'{spec["guide"]}#{spec["anchor"]}',
        }

    # Determine realistic readiness state (preserving exact legacy baseline states for J/L, reaction, interview!)
    if constraints.get('advice_only'):
        state = 'baseline'
    elif intent == 'j_cut_audio_lead':
        ready = has_ind_audio and has_prev_cut
        state = 'try' if ready else 'baseline'
    elif intent == 'l_cut_audio_carry':
        ready = has_ind_audio and has_next_cut
        state = 'try' if ready else 'baseline'
    elif intent == 'pre_climax_pause':
        state = 'try' if has_music_audio else 'needs_input'
    elif intent in ('sound_drop', 'roomtone_fill'):
        state = 'try' if (has_ind_audio or has_music_audio) else 'needs_input'
    elif intent in ('reaction_hold', 'clean_dialogue_trim', 'action_match_cut'):
        state = 'baseline' if not has_clip_media else 'try'
    else:
        state = 'try' if has_clip_media else 'baseline'

    ev = list(evidence)
    if no_vfx and intent == 'clean_dialogue_trim' and 'constraint:no_vfx' not in ev:
        ev.append('constraint:no_vfx')

    return {
        'intent': intent,
        'fc_recipe': spec['fc_recipe'],
        'family': spec['family'],
        'family_zh': spec['family_zh'],
        'scope': scope,
        'context_condition': context_condition,
        'goal': spec['goal'],
        'evidence': ev,
        'baseline': spec['baseline'],
        'choice': spec['choice'],
        'action': spec['action'],
        'alternative': spec['alternative'],
        'recipe': None,
        'required_inputs': [],
        'needs': list(spec['preconditions']),
        'state': state,
        'verify': list(spec['verify']),
        'fallback': spec['fallback'],
        'guide': f'{spec["guide"]}#{spec["anchor"]}',
    }


def _build_decision(
    intent: str,
    evidence: list[str],
    scope: dict[str, Any],
    constraints: dict[str, Any],
    *,
    context_condition: str = 'unspecified',
    plan_context: dict[str, Any] | None = None,
    bm25_hits: list[dict[str, Any]] | None = None,
    clean_text: str = '',
) -> dict[str, Any]:
    plan_ctx = plan_context or {}

    # 1. All 36 FilmCraft editorial recipes + clean_dialogue_trim
    if _fce.is_fc_intent(intent):
        return _build_fc_decision(
            intent, evidence, scope, constraints,
            context_condition=context_condition, plan_ctx=plan_ctx,
        )

    # 2. Recipe-backed EC visual candidates (14 registered EC bindings)
    no_vfx = bool(constraints.get('no_vfx'))
    audio_only = bool(constraints.get('audio_only'))
    no_cutout = bool(constraints.get('no_cutout'))
    neg_recipes = set(constraints.get('negated_recipes') or ())

    has_clip_media = bool(plan_ctx.get('has_clip_media'))
    has_alpha_video = bool(plan_ctx.get('has_alpha_video'))
    has_alpha_image = bool(plan_ctx.get('has_alpha_image'))
    has_prev_cut = bool(plan_ctx.get('has_prev_cut'))
    has_next_cut = bool(plan_ctx.get('has_next_cut'))

    rname = RECIPE_INTENT_TO_NAME.get(intent)
    if rname:
        spec = _RECIPE_CRAFT_TABLE.get(intent)
        if not spec:
            return {}
        meta = get_recipe_metadata(rname)
        recipe_blocked = no_vfx or audio_only or (rname in neg_recipes)
        cutout_blocked = bool(spec.get('requires_cutout') and no_cutout)

        if audio_only:
            return {
                'intent': intent, 'scope': scope, 'context_condition': context_condition,
                'goal': spec['goal'],
                'evidence': evidence + ['constraint:audio_only'],
                'baseline': '保持当前画面与标题不变，不改画面轨道',
                'choice': '当前要求只动声音/不动画面，暂缓视觉改稿与叠层',
                'action': '保留现有画面、字幕与叠层不动，仅处理用户指定的声音/配乐调整',
                'alternative': spec['baseline'],
                'recipe': None, 'fc_recipe': None, 'required_inputs': [],
                'needs': ['如确实需要改画面/标题，请放开画面修改限制'],
                'state': 'hold',
                'verify': ['核对画面与字幕轨未被改动'],
                'fallback': '保持原画面不变',
            }

        if recipe_blocked or cutout_blocked:
            tag = 'constraint:no_cutout' if cutout_blocked else 'constraint:recipe_blocked'
            return {
                'intent': intent, 'scope': scope, 'context_condition': context_condition,
                'goal': spec['goal'],
                'evidence': evidence + [tag],
                'baseline': spec['baseline'],
                'choice': (
                    f'按当前限制或素材前提不使用 {rname}，采用朴素剪法'
                    if not cutout_blocked
                    else f'缺少真透明抠像前景，暂缓 {rname}，改用朴素替代方案'
                ),
                'action': spec['fallback'],
                'alternative': spec['baseline'],
                'recipe': rname if (cutout_blocked and not recipe_blocked) else None,
                'fc_recipe': None,
                'required_inputs': list((meta or {}).get('required_inputs') or ()),
                'needs': list(spec['needs']),
                'state': 'hold' if cutout_blocked else 'baseline',
                'verify': ['核对朴素替代方案满足当前表达与阅读清晰度'],
                'fallback': spec['baseline'],
            }

        if meta is None:
            return {
                'intent': intent, 'scope': scope, 'context_condition': context_condition,
                'goal': spec['goal'],
                'evidence': evidence + ['meta:unavailable'],
                'baseline': spec['baseline'],
                'choice': f'当前环境未加载到 {rname} 的权威注册元数据，暂缓试剪并退回朴素方案',
                'action': spec['baseline'],
                'alternative': spec['fallback'],
                'recipe': None, 'fc_recipe': None, 'required_inputs': [],
                'needs': [f'先核实 {rname} 在 overlay_recipes 中可用后再试'],
                'state': 'hold',
                'verify': ['核对 openedit capabilities 与 overlay_recipes 注册状态'],
                'fallback': spec['baseline'],
            }

        req_inputs = list(meta.get('required_inputs') or ())
        guide = meta.get('guide') or 'reference/ec-ae-vfx-catalog'
        fidelity = meta.get('source_fidelity')
        limitations = _sanitize_limitation(meta.get('limitations') or '')

        if spec.get('baseline_primary'):
            state = 'baseline' if not has_clip_media else 'needs_input'
        elif not req_inputs:
            state = 'try' if (intent != 'bar_wipe_transition' or has_prev_cut or has_next_cut) else 'needs_input'
        elif req_inputs == ['clip'] and has_clip_media:
            state = 'needs_input'
        elif req_inputs == ['foreground']:
            if spec.get('requires_alpha_video'):
                state = 'try' if has_alpha_video else 'needs_input'
            else:
                state = 'try' if (has_alpha_video or has_alpha_image) else 'needs_input'
        else:
            state = 'needs_input'

        needs = list(spec['needs'])
        if state == 'try' and spec.get('requires_cutout'):
            needs = ['已探测到相交窗口内带 Alpha 素材，但 has_alpha 不等同边缘干净分离，渲染前须抽帧确认'] + needs

        return {
            'intent': intent,
            'scope': scope,
            'context_condition': context_condition,
            'goal': spec['goal'],
            'evidence': evidence,
            'baseline': spec['baseline'],
            'choice': spec['choice'],
            'action': spec['action'],
            'alternative': spec['baseline'],
            'recipe': rname,
            'fc_recipe': None,
            'required_inputs': req_inputs,
            'needs': needs,
            'state': state,
            'verify': list(spec['verify']),
            'fallback': spec['fallback'],
            'guide': guide,
            'source_fidelity': fidelity,
            'limitations': limitations,
        }

    if intent == 'explore_unknown_craft':
        return _build_research_decision(
            clean_text, evidence, scope, bm25_hits, context_condition,
            include_emotional_reframe=bool(_RE_EMOTIONAL_REFRAME_OPEN.search(clean_text)),
        )

    return {}


# ---------------------------------------------------------------------------
# Project-scoped review memory hook (load ONCE per decide/for_plan call)
# ---------------------------------------------------------------------------
def _load_memory_once(project_dir: str | Path | None) -> dict[str, Any] | None:
    if not project_dir:
        return None
    try:
        import edit_review
        if hasattr(edit_review, 'load_project_memory'):
            return edit_review.load_project_memory(project_dir)
    except Exception:
        return None
    return None


def _apply_memory_snapshot(
    decisions: list[dict[str, Any]],
    *,
    memory: dict[str, Any] | None,
    style_profile: str | None = None,
    explicit_recipes: set[str] | None = None,
    explicit_fc_recipes: set[str] | None = None,
) -> list[dict[str, Any]]:
    if not decisions or not memory or memory.get('status') != 'ok':
        return decisions
    try:
        import edit_review
        if hasattr(edit_review, 'apply_memory_to_decisions'):
            return edit_review.apply_memory_to_decisions(
                decisions,
                project_dir=None,
                memory=memory,
                style_profile=style_profile,
                explicit_recipes=explicit_recipes or set(),
                explicit_fc_recipes=explicit_fc_recipes or set(),
            )
    except Exception:
        return decisions
    return decisions


def decide(
    *,
    brief: str | None = None,
    prompt: str | None = None,
    shots: list[dict[str, Any]] | None = None,
    plan: dict[str, Any] | None = None,
    probes: dict[str, Any] | None = None,
    style_profile: str | None = None,
    stage: str = 'edit',
    bm25_hits: list[dict[str, Any]] | None = None,
    project_dir: str | Path | None = None,
    explicit_recipes: list[str] | set[str] | None = None,
    max_decisions: int = 6,
) -> dict[str, Any]:
    """Produce structured top-level and per-shot edit decisions; loads project memory at most once."""
    del stage
    top_raw = '\n'.join(p for p in (str(brief or '').strip(), str(prompt or '').strip()) if p).strip()
    top_clean = _strip_for_intent_scan(top_raw)
    global_c = _extract_constraints(top_clean)
    top_condition = infer_context_condition(top_clean)

    top_explicit = set(global_c['explicit_recipes']) | (
        {str(r) for r in (explicit_recipes or ()) if r} - set(global_c['negated_recipes'])
    )
    top_explicit_fc = set(global_c['explicit_fc_recipes'])
    memory_snap = _load_memory_once(project_dir)

    per_shot: dict[str, list[dict[str, Any]]] = {}
    top_decisions: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, Any]] = set()

    def _append_top(dec: dict[str, Any]) -> None:
        if not dec:
            return
        sc = dec.get('scope') or {}
        key = (str(dec.get('intent') or ''), str(sc.get('id') or 'brief'), sc.get('shot_index'))
        if key in seen_keys:
            return
        seen_keys.add(key)
        top_decisions.append(dec)

    # 1. Brief / prompt level
    top_tags = _extract_explicit_intent_tags(top_raw)
    if top_clean or top_tags:
        windows = _positive_sentence_windows(top_clean) if top_clean else []
        detected = _detect_intents(windows, global_c)
        for tag_intent in top_tags:
            if all(it != tag_intent for it, _ in detected):
                detected.append((tag_intent, [f'plan_intent:{tag_intent}']))

        scope = {'kind': 'brief', 'id': 'brief', 'shot_index': None, 'clip_index': None, 'start': None, 'end': None}
        brief_decs: list[dict[str, Any]] = []
        for intent, ev in detected[:max_decisions]:
            dec = _build_decision(
                intent, ev, scope, global_c,
                context_condition=top_condition, bm25_hits=bm25_hits, clean_text=top_clean,
            )
            if dec:
                brief_decs.append(dec)

        if not detected and not shots and not global_c['no_vfx'] and not global_c['audio_only']:
            if any(_RE_EXPLORE_CRAFT_PROBLEM.search(w) for w in windows) or _RE_EMOTIONAL_REFRAME_OPEN.search(top_clean):
                brief_decs.append(_build_decision(
                    'explore_unknown_craft', ['cue:unmapped_craft_problem'], scope, global_c,
                    context_condition=top_condition, bm25_hits=bm25_hits, clean_text=top_clean,
                ))

        brief_decs = _apply_memory_snapshot(
            brief_decs, memory=memory_snap, style_profile=style_profile,
            explicit_recipes=top_explicit, explicit_fc_recipes=top_explicit_fc,
        )
        for dec in brief_decs:
            _append_top(dec)

    # 2. Per-shot isolated evaluation
    if isinstance(shots, list):
        for idx, shot in enumerate(shots):
            if not isinstance(shot, dict):
                continue
            sid = str(shot.get('id') or f'shot[{idx}]')
            parts: list[str] = []
            for f in _SHOT_NON_DLG_FIELDS:
                val = shot.get(f)
                if isinstance(val, str) and val.strip():
                    parts.append(val.strip())
            timeline = shot.get('shots_timeline')
            if isinstance(timeline, list):
                for seg in timeline[:12]:
                    if isinstance(seg, str) and seg.strip():
                        parts.append(seg.strip())
                    elif isinstance(seg, dict):
                        for k in ('action', 'camera', 'sfx', 'beat', 'prompt'):
                            v = seg.get(k)
                            if isinstance(v, str) and v.strip():
                                parts.append(v.strip())
            s_raw = '\n'.join(parts).strip()
            s_clean = _strip_for_intent_scan(s_raw)
            local_c = _merge_constraints(global_c, _extract_constraints(s_clean))
            s_cond = infer_context_condition(s_clean)
            if s_cond == 'unspecified':
                s_cond = top_condition
            s_windows = _positive_sentence_windows(s_clean) if s_clean else []
            s_detected = _detect_intents(s_windows, local_c)
            for tag_intent in _extract_explicit_intent_tags(s_raw):
                if all(it != tag_intent for it, _ in s_detected):
                    s_detected.append((tag_intent, [f'shot_intent:{tag_intent}']))

            start_sec = shot.get('start_sec')
            dur_sec = shot.get('duration') or shot.get('duration_sec')
            end_sec = None
            try:
                st_f = float(start_sec) if start_sec is not None else None
                dur_f = float(dur_sec) if dur_sec is not None else None
                if st_f is not None and dur_f is not None:
                    end_sec = round(st_f + dur_f, 3)
            except (TypeError, ValueError):
                st_f = None
            s_scope = {
                'kind': 'shot', 'id': sid, 'shot_index': idx,
                'clip_index': None, 'start': st_f, 'end': end_sec,
            }
            shot_decs: list[dict[str, Any]] = []
            for intent, ev in s_detected[:3]:
                dec = _build_decision(
                    intent, ev, s_scope, local_c,
                    context_condition=s_cond, bm25_hits=bm25_hits, clean_text=s_clean,
                )
                if dec:
                    shot_decs.append(dec)
            shot_decs = _apply_memory_snapshot(
                shot_decs,
                memory=memory_snap,
                style_profile=style_profile,
                explicit_recipes=set(local_c['explicit_recipes']),
                explicit_fc_recipes=set(local_c['explicit_fc_recipes']),
            )
            per_shot[f'{idx}:{sid}'] = shot_decs
            for dec in shot_decs:
                if len(top_decisions) < max_decisions:
                    _append_top(dec)

    # 3. Optional plan-level evaluation (reuses same memory_snap once; never double-applied)
    if isinstance(plan, dict):
        plan_decs = for_plan(
            plan,
            probes=probes,
            project_dir=None,
            memory=memory_snap,
            style_profile=style_profile or plan.get('style_profile'),
            brief=brief if not top_decisions else None,
            explicit_recipes=top_explicit,
            max_decisions=max_decisions,
        )
        for dec in plan_decs:
            if len(top_decisions) < max_decisions:
                _append_top(dec)

    return {
        'decisions': top_decisions[:max_decisions],
        'per_shot': per_shot,
        'constraints': {
            'no_vfx': global_c['no_vfx'],
            'keep_original_audio': global_c['keep_original_audio'],
            'audio_only': global_c['audio_only'],
            'visual_only': global_c['visual_only'],
            'advice_only': global_c['advice_only'],
            'no_cutout': global_c['no_cutout'],
            'no_order_change': global_c['no_order_change'],
            'no_trim_pause': global_c['no_trim_pause'],
            'negated_recipes': sorted(global_c['negated_recipes']),
            'negated_fc_recipes': sorted(global_c['negated_fc_recipes']),
        },
    }


def _window_overlaps_pos(a0: float, a1: float, b0: float, b1: float) -> bool:
    return (a0 < b1 - 1e-4) and (b0 < a1 - 1e-4)


def _clip_window_signals(
    plan: dict[str, Any],
    probes: dict[str, Any] | None,
    main_clips: list[dict[str, Any]],
    clip_index: int | None,
) -> dict[str, Any]:
    """Compute window-scoped media capability signals strictly for the target clip/cut."""
    probe_map = probes if isinstance(probes, dict) else {}
    if not main_clips:
        return {
            'has_clip_media': False, 'has_prev_cut': False, 'has_next_cut': False,
            'has_alpha_video': False, 'has_alpha_image': False,
            'has_independent_audio': False, 'has_music_audio': False,
        }

    if clip_index is not None and 0 <= clip_index < len(main_clips):
        cur = main_clips[clip_index]
        w_start = float(cur.get('start', 0.0))
        w_end = w_start + float(cur.get('duration', 0.0))
        has_prev_cut = (
            clip_index > 0
            and abs((float(main_clips[clip_index - 1].get('start', 0.0)) + float(main_clips[clip_index - 1].get('duration', 0.0))) - w_start) <= 0.05
        )
        has_next_cut = (
            clip_index < len(main_clips) - 1
            and abs(float(main_clips[clip_index + 1].get('start', 0.0)) - w_end) <= 0.05
        )
    else:
        w_start = float(main_clips[0].get('start', 0.0))
        w_end = max(float(c.get('start', 0.0)) + float(c.get('duration', 0.0)) for c in main_clips)
        has_prev_cut = len(main_clips) >= 2
        has_next_cut = len(main_clips) >= 2

    has_alpha_video = False
    has_alpha_image = False
    for c in (plan.get('clips') or []):
        if not isinstance(c, dict):
            continue
        cs = float(c.get('start', 0.0))
        ce = cs + float(c.get('duration', 0.0))
        if not _window_overlaps_pos(cs, ce, w_start, w_end):
            continue
        info = probe_map.get(c.get('path')) if isinstance(c.get('path'), str) else None
        if isinstance(info, dict) and info.get('has_alpha'):
            if info.get('kind') == 'video':
                has_alpha_video = True
            elif info.get('kind') == 'image':
                has_alpha_image = True

    has_ind_audio = False
    has_music_audio = False
    for a in (plan.get('audio') or []):
        if not isinstance(a, dict):
            continue
        track = str(a.get('track') or 'voice').lower()
        info = probe_map.get(a.get('path')) if isinstance(a.get('path'), str) else None
        if isinstance(info, dict) and not info.get('has_audio', True):
            continue
        a_s = float(a.get('start', 0.0))
        a_e = a_s + float(a.get('duration', 0.0))
        near = _window_overlaps_pos(a_s, a_e, w_start, w_end) or abs(a_s - w_start) <= 0.08 or abs(a_e - w_end) <= 0.08
        if near and track in _fce.MUSIC_AUDIO_TRACKS:
            has_music_audio = True
        if near and track in INDEPENDENT_AUDIO_TRACKS and not a.get('keyframes') and not a.get('beat_marks'):
            has_ind_audio = True

    return {
        'has_clip_media': True,
        'has_prev_cut': has_prev_cut,
        'has_next_cut': has_next_cut,
        'has_alpha_video': has_alpha_video,
        'has_alpha_image': has_alpha_image,
        'has_independent_audio': has_ind_audio,
        'has_music_audio': has_music_audio,
    }


def _proactive_plan_suggestions(
    plan: dict[str, Any],
    probes: dict[str, Any] | None,
    main_clips: list[dict[str, Any]],
    brief_clean: str,
    global_c: dict[str, Any],
    top_cond: str,
    *,
    target_clip_index: int | None = None,
    target_end_index: int | None = None,
    for_try_edit: bool = False,
) -> list[dict[str, Any]]:
    """Observe real timeline structure (roles, durations, scales, transitions) to propose bounded FC ideas."""
    if not main_clips or global_c.get('audio_only') or global_c.get('advice_only'):
        return []
    out: list[dict[str, Any]] = []
    style_p = str(plan.get('style_profile') or '').lower()
    is_doc = (style_p == 'documentary')

    pos_win_text = ' '.join(_positive_sentence_windows(brief_clean))
    if not pos_win_text:
        return []

    want_suspense = bool(re.search(r'(?:更悬疑|悬念|吊胃口|不够悬疑)', pos_win_text))
    want_pace = bool(re.search(r'(?:有点平|太平|太拖|太慢|太单调|没节奏|提提节奏)', pos_win_text))
    want_clarity = bool(re.search(r'(?:没看清|看不清|太快没看懂|信息太碎)', pos_win_text))

    n_clips = len(main_clips)
    lo = max(0, target_clip_index) if target_clip_index is not None else 0
    hi = min(n_clips - 1, target_end_index) if target_end_index is not None else (n_clips - 1)

    # 1. Explicit info before reaction when user wants more suspense -> delayed_reveal
    if want_suspense and not is_doc and not global_c.get('no_order_change') and 'delayed_reveal' not in (global_c.get('negated_fc_recipes') or ()):
        pairs: list[int] = []
        for i in range(lo, hi):
            r_a = str((main_clips[i].get('editorial') or {}).get('role') or '').lower()
            r_b = str((main_clips[i + 1].get('editorial') or {}).get('role') or '').lower()
            if r_a == 'info' and r_b == 'reaction':
                pairs.append(i)
        if pairs and (not for_try_edit or (len(pairs) == 1 and (target_clip_index is None or pairs[0] == target_clip_index))):
            pi = pairs[0]
            st = round(float(main_clips[pi]['start']), 3)
            en = round(float(main_clips[pi + 1]['start']) + float(main_clips[pi + 1]['duration']), 3)
            sc = {'kind': 'clip', 'id': f'clip[{pi}]', 'clip_index': pi, 'end_index': pi + 1, 'start': st, 'end': en}
            out.append(_build_decision(
                'delayed_reveal', [f'plan_structure:info[{pi}]->reaction[{pi+1}]+suspense_goal'],
                sc, global_c, context_condition=top_cond,
                plan_context=_clip_window_signals(plan, probes, main_clips, pi), clean_text=brief_clean,
            ))

    # 2. Explicit low-info middle transit dead weight when user says flat/dragging -> prune_redundancy (bounded window)
    if want_pace and not global_c.get('no_delete_clip') and 'prune_redundancy' not in (global_c.get('negated_fc_recipes') or ()):
        win_hi = hi if target_end_index is not None else (min(n_clips - 1, lo + 2) if for_try_edit else hi)
        if win_hi - lo >= 2:
            dead_mids: list[int] = []
            for i in range(lo + 1, win_hi):
                ed = main_clips[i].get('editorial') or {}
                r_i = str(ed.get('role') or '').lower()
                iw_i = str(ed.get('info_weight') or '').lower()
                if iw_i == 'high' or r_i in ('reaction', 'finale', 'hook'):
                    continue
                if iw_i == 'low' or r_i == 'transit':
                    dead_mids.append(i)
            if dead_mids and (not for_try_edit or len(dead_mids) == 1):
                di = dead_mids[0]
                st = round(float(main_clips[lo]['start']), 3)
                en = round(float(main_clips[win_hi]['start']) + float(main_clips[win_hi]['duration']), 3)
                sc = {
                    'kind': 'clip', 'id': f'clip[{lo}]', 'clip_index': lo,
                    'end_index': win_hi, 'remove_index': di, 'start': st, 'end': en,
                }
                out.append(_build_decision(
                    'prune_redundancy', [f'plan_structure:low_info_transit[{di}]+pace_goal'],
                    sc, global_c, context_condition=top_cond,
                    plan_context=_clip_window_signals(plan, probes, main_clips, lo), clean_text=brief_clean,
                ))
            elif not for_try_edit:
                # Only suggest burst_hold in advisory mode, NEVER auto-burst an entire film in try-edit!
                durs = [float(c['duration']) for c in main_clips[:6]]
                if len(durs) >= 3 and max(durs) / max(min(durs), 0.1) < 1.25:
                    st = round(float(main_clips[0]['start']), 3)
                    en = round(float(main_clips[min(3, len(main_clips) - 1)]['start']) + float(main_clips[min(3, len(main_clips) - 1)]['duration']), 3)
                    sc = {'kind': 'clip', 'id': 'clip[0]', 'clip_index': 0, 'start': st, 'end': en}
                    out.append(_build_decision(
                        'burst_hold', ['plan_structure:uniform_clip_durations+flat_goal'],
                        sc, global_c, context_condition=top_cond,
                        plan_context=_clip_window_signals(plan, probes, main_clips, 0), clean_text=brief_clean,
                    ))

    # 3. High-info clip too short when user says hard to read -> progressive_info
    if want_clarity and not for_try_edit:
        for i, c in enumerate(main_clips):
            ed = c.get('editorial') or {}
            if str(ed.get('info_weight') or '').lower() == 'high' and float(c['duration']) < 1.5:
                st = round(float(c['start']), 3)
                en = round(st + float(c['duration']), 3)
                sc = {'kind': 'clip', 'id': f'clip[{i}]', 'clip_index': i, 'start': st, 'end': en}
                out.append(_build_decision(
                    'progressive_info', [f'plan_structure:short_high_info[{i}]+clarity_goal'],
                    sc, global_c, context_condition=top_cond,
                    plan_context=_clip_window_signals(plan, probes, main_clips, i), clean_text=brief_clean,
                ))
                break

    return [d for d in out if d]


def proactive_try_candidates(
    plan: dict[str, Any],
    probes: dict[str, Any] | None,
    *,
    brief: str,
    clip_index: int,
    end_index: int | None = None,
    project_dir: str | Path | None = None,
    style_profile: str | None = None,
) -> list[dict[str, Any]]:
    """Bounded proactive structural candidates for try-edit when brief gives a viewer goal without naming a method."""
    brief_clean = _strip_for_intent_scan(brief)
    if not brief_clean:
        return []
    brief_c = _extract_constraints(brief_clean)
    if brief_c.get('advice_only'):
        return []

    # Extract ONLY safety prohibitions from plan.notes (never let stale plan notes inject positive directives!)
    plan_notes_raw = '\n'.join(
        str(n).strip() for n in (plan.get('notes') or [])[:12] if isinstance(n, str) and n.strip()
    )
    notes_c = _extract_constraints(_strip_for_intent_scan(plan_notes_raw)) if plan_notes_raw else {}
    merged_c = dict(brief_c)
    for k in ('no_vfx', 'audio_only', 'visual_only', 'no_order_change', 'no_delete_clip', 'no_trim_pause', 'no_audio_lead', 'no_reaction_hold'):
        merged_c[k] = bool(brief_c.get(k) or notes_c.get(k))
    merged_c['negated_fc_recipes'] = set(brief_c.get('negated_fc_recipes') or ()) | set(notes_c.get('negated_fc_recipes') or ())

    main_track = str(plan.get('main_track') or 'video')
    main_clips = sorted(
        [c for c in (plan.get('clips') or []) if isinstance(c, dict) and str(c.get('track') or 'video') == main_track],
        key=lambda c: float(c.get('start', 0.0)),
    )
    cond = infer_context_condition(brief_clean)
    if cond == 'unspecified' and plan_notes_raw:
        cond = infer_context_condition(_strip_for_intent_scan(plan_notes_raw))

    cands = _proactive_plan_suggestions(
        plan, probes, main_clips, brief_clean, merged_c, cond,
        target_clip_index=clip_index, target_end_index=end_index, for_try_edit=True,
    )
    if not cands:
        return []
    eff_style = style_profile if style_profile is not None else plan.get('style_profile')
    mem = _load_memory_once(project_dir)
    return _apply_memory_snapshot(
        cands,
        memory=mem,
        style_profile=eff_style,
        explicit_recipes=set(),
        explicit_fc_recipes=set(brief_c.get('explicit_fc_recipes') or ()),
    )


def match_fc_intents_for_query(text: str, *, limit: int = 6) -> tuple[list[dict[str, Any]], set[str]]:
    """Pure, side-effect-free FC matcher for api.search_knowledge reusing natural-language intent priority."""
    clean = _strip_for_intent_scan(text)
    if not clean:
        return [], set()
    c = _extract_constraints(clean)
    windows = _positive_sentence_windows(clean)
    detected = _detect_intents(windows, c)

    negated: set[str] = set(c.get('negated_fc_recipes') or ())
    if c.get('no_audio_lead'):
        negated.add('j_cut_audio_lead')
    if c.get('no_reaction_hold'):
        negated.add('reaction_hold')
    if c.get('no_trim_pause'):
        negated.add('clean_dialogue_trim')
    if c.get('no_order_change'):
        negated.update(_REORDER_FC_INTENTS)

    matched: list[dict[str, Any]] = []
    seen: set[str] = set()

    for intent, ev in detected:
        if not _fce.is_fc_intent(intent) or intent in negated or intent in seen:
            continue
        if intent == 'clean_dialogue_trim' and 'cue:restrained_interview_baseline_only' in ev and 'cue:restrained_interview_trim' not in ev:
            continue
        spec = _fce.get_fc_recipe(intent)
        if not spec:
            continue
        if c.get('visual_only') and (intent in _AUDIO_FC_INTENTS or intent == 'clean_dialogue_trim'):
            continue
        if c.get('audio_only') and intent not in _AUDIO_FC_INTENTS:
            continue
        seen.add(intent)
        matched.append(_fce.format_fc_recipe_match(spec))
        if len(matched) >= limit:
            break

    # Merge any literal FC ID/name triggers respecting exact dedup precedence
    lit_matched, lit_neg = _fce.match_fc_recipes(_protect_narrative(clean), limit=limit)
    negated.update(lit_neg)
    for item in lit_matched:
        fid = item['intent']
        if fid in negated or fid in seen:
            continue
        if fid == 'accelerating_cuts' and 'burst_hold' in seen:
            continue
        if fid == 'reaction_hold' and ('delayed_reveal' in seen or 'burst_hold' in seen):
            continue
        if fid == 'prune_redundancy' and ('clean_dialogue_trim' in seen or c.get('no_delete_clip')):
            continue
        if fid == 'pre_climax_pause' and 'sound_drop' in seen:
            continue
        if fid == 'roomtone_fill' and ('l_cut_audio_carry' in seen or 'j_cut_audio_lead' in seen):
            continue
        spec = _fce.get_fc_recipe(fid)
        if not spec:
            continue
        if c.get('visual_only') and (fid in _AUDIO_FC_INTENTS or fid == 'clean_dialogue_trim'):
            continue
        if c.get('audio_only') and fid not in _AUDIO_FC_INTENTS:
            continue
        seen.add(fid)
        matched.append(item)
        if len(matched) >= limit:
            break

    return matched, negated


def for_plan(
    plan: dict[str, Any],
    probes: dict[str, Any] | None = None,
    *,
    plan_path: str | Path | None = None,
    project_dir: str | Path | None = None,
    memory: dict[str, Any] | None = None,
    style_profile: str | None = None,
    brief: str | None = None,
    explicit_recipes: list[str] | set[str] | None = None,
    max_decisions: int = 6,
) -> list[dict[str, Any]]:
    """Evaluate an edit-plan.json prioritizing explicit try-edit/intent tags across ALL clips, then cues & structure."""
    if not isinstance(plan, dict):
        return []
    resolved_project_dir = project_dir
    if resolved_project_dir is None and memory is None and plan_path is not None:
        try:
            resolved_project_dir = Path(plan_path).resolve().parent
        except Exception:
            resolved_project_dir = None

    memory_snap = memory if memory is not None else _load_memory_once(resolved_project_dir)

    plan_notes_raw = '\n'.join(
        str(n).strip() for n in (plan.get('notes') or [])[:12] if isinstance(n, str) and n.strip()
    )
    combined_top_raw = '\n'.join(p for p in (str(brief or '').strip(), plan_notes_raw) if p).strip()
    top_clean = _strip_for_intent_scan(combined_top_raw)
    global_c = _extract_constraints(top_clean)
    top_cond = infer_context_condition(top_clean)

    main_track = str(plan.get('main_track') or 'video')
    main_clips = sorted(
        [c for c in (plan.get('clips') or []) if isinstance(c, dict) and str(c.get('track') or 'video') == main_track],
        key=lambda c: float(c.get('start', 0.0)),
    )

    decisions: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    def _add(dec: dict[str, Any]) -> None:
        if not dec:
            return
        sc = dec.get('scope') or {}
        key = (str(dec.get('intent') or ''), str(sc.get('id') or 'plan'))
        if key in seen:
            return
        seen.add(key)
        decisions.append(dec)

    # Priority 1: Scan ALL clips (no 40-clip cap!) for explicit edit_intent / try_edit_meta tags so late edits never vanish
    for idx, clip in enumerate(main_clips):
        notes_list = [str(n).strip() for n in (clip.get('notes') or []) if isinstance(n, str) and n.strip()]
        c_raw = '\n'.join(notes_list)
        explicit_tags = _extract_explicit_intent_tags(c_raw)
        if not explicit_tags:
            continue
        c_clean = _strip_for_intent_scan(c_raw)
        local_c = _merge_constraints(global_c, _extract_constraints(c_clean))
        c_cond = infer_context_condition(c_clean)
        if c_cond == 'unspecified':
            c_cond = top_cond
        st = round(float(clip.get('start', 0.0)), 3)
        en = round(st + float(clip.get('duration', 0.0)), 3)
        scope = {'kind': 'clip', 'id': f'clip[{idx}]', 'clip_index': idx, 'start': st, 'end': en}
        win_ctx = _clip_window_signals(plan, probes, main_clips, idx)
        for tag_intent in explicit_tags:
            _add(_build_decision(
                tag_intent, [f'plan_intent:{tag_intent}'], scope, local_c,
                context_condition=c_cond, plan_context=win_ctx, clean_text=c_clean,
            ))

    # Priority 2: Clip reason / natural notes / editorial.role across main clips
    for idx, clip in enumerate(main_clips):
        if len(decisions) >= max_decisions:
            break
        c_parts: list[str] = []
        reason = clip.get('reason')
        if isinstance(reason, str) and reason.strip():
            c_parts.append(reason.strip())
        for note in (clip.get('notes') or [])[:10]:
            if isinstance(note, str) and note.strip():
                s = note.strip()
                if not re.match(r'^S?\w+\s*/\s*V\d+$', s):
                    c_parts.append(s)
        c_raw = '\n'.join(c_parts).strip()
        c_clean = _strip_for_intent_scan(c_raw)
        local_c = _merge_constraints(global_c, _extract_constraints(c_clean))
        c_cond = infer_context_condition(c_clean)
        if c_cond == 'unspecified':
            c_cond = top_cond

        c_windows = _positive_sentence_windows(c_clean) if c_clean else []
        detected = _detect_intents(c_windows, local_c)

        ed = clip.get('editorial') if isinstance(clip.get('editorial'), dict) else {}
        ed_role = str(ed.get('role') or '').lower()
        ed_mode = str(ed.get('track_mode') or '').lower()
        prev_role = (
            str((main_clips[idx - 1].get('editorial') or {}).get('role') or '').lower()
            if idx > 0 and isinstance(main_clips[idx - 1].get('editorial'), dict)
            else ''
        )
        if ed_role == 'reaction' and not local_c['no_reaction_hold']:
            if all(it != 'reaction_hold' for it, _ in detected):
                ev_tag = 'plan_editorial:action_to_reaction' if prev_role == 'action' else 'plan_editorial:role=reaction'
                detected.append(('reaction_hold', [ev_tag]))
        if ed_mode == 'quiet_drama':
            local_c = {**local_c, 'no_vfx': True}

        if not detected:
            continue
        st = round(float(clip.get('start', 0.0)), 3)
        en = round(st + float(clip.get('duration', 0.0)), 3)
        scope = {'kind': 'clip', 'id': f'clip[{idx}]', 'clip_index': idx, 'start': st, 'end': en}
        win_ctx = _clip_window_signals(plan, probes, main_clips, idx)

        for intent, ev in detected[:2]:
            _add(_build_decision(
                intent, ev, scope, local_c,
                context_condition=c_cond, plan_context=win_ctx, clean_text=c_clean,
            ))
            if len(decisions) >= max_decisions:
                break

    # Priority 3: Plan-level notes, tags-only notes, or explicit brief
    top_tags = _extract_explicit_intent_tags(combined_top_raw)
    if len(decisions) < max_decisions and (top_clean or top_tags):
        windows = _positive_sentence_windows(top_clean) if top_clean else []
        detected_top = _detect_intents(windows, global_c)
        for tag_intent in top_tags:
            if all(it != tag_intent for it, _ in detected_top):
                detected_top.append((tag_intent, [f'plan_intent:{tag_intent}']))
        plan_end = None
        if main_clips:
            plan_end = round(max(float(c.get('start', 0.0)) + float(c.get('duration', 0.0)) for c in main_clips), 3)
        scope = {'kind': 'plan', 'id': 'plan', 'clip_index': None, 'start': 0.0, 'end': plan_end}
        plan_ctx = _clip_window_signals(plan, probes, main_clips, None)
        for intent, ev in detected_top:
            _add(_build_decision(
                intent, ev, scope, global_c,
                context_condition=top_cond, plan_context=plan_ctx, clean_text=top_clean,
            ))
            if len(decisions) >= max_decisions:
                break

    # Priority 4: Proactive structural editorial observations (bounded)
    if len(decisions) < max_decisions and top_clean:
        for s_dec in _proactive_plan_suggestions(plan, probes, main_clips, top_clean, global_c, top_cond):
            _add(s_dec)
            if len(decisions) >= max_decisions:
                break

    eff_style = style_profile if style_profile is not None else plan.get('style_profile')
    exp_set = set(global_c['explicit_recipes']) | (
        {str(r) for r in (explicit_recipes or ()) if r} - set(global_c['negated_recipes'])
    )
    decisions = _apply_memory_snapshot(
        decisions,
        memory=memory_snap,
        style_profile=eff_style,
        explicit_recipes=exp_set,
        explicit_fc_recipes=set(global_c['explicit_fc_recipes']),
    )
    # Keep all Priority-1 explicit tag items + up to max_decisions total
    return decisions[:max(max_decisions, sum(1 for d in decisions if any(str(e).startswith('plan_intent:') for e in (d.get('evidence') or ()))))]


def compact(decisions: list[dict[str, Any]] | None, *, limit: int = 4) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for d in (decisions or [])[:limit]:
        if not isinstance(d, dict):
            continue
        item: dict[str, Any] = {
            'intent': d.get('intent'),
            'scope': (d.get('scope') or {}).get('id'),
            'state': d.get('state'),
            'choice': d.get('choice'),
            'baseline': d.get('baseline'),
            'recipe': d.get('recipe'),
            'needs': list(d.get('needs') or ())[:2],
            'fallback': d.get('fallback'),
        }
        if d.get('fc_recipe'):
            item['fc_recipe'] = d['fc_recipe']
            item['family'] = d.get('family')
        if d.get('thinking_options'):
            item['thinking_options'] = d['thinking_options'][:6]
        if d.get('project_memory'):
            item['project_memory'] = d['project_memory']
        out.append(item)
    return out


def primary_intent_for_shot(shot: dict[str, Any], *, brief: str | None = None) -> str | None:
    res = decide(brief=brief, shots=[shot], max_decisions=2)
    decs = res.get('decisions') or []
    if not decs:
        return None
    intent = str(decs[0].get('intent') or '')
    return intent if intent in VALID_INTENTS and intent != 'explore_unknown_craft' else None
