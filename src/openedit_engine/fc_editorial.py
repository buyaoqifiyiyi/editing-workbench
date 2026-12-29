"""Pure-data FilmCraft editorial recipe catalog (6 families x 6 = 36 recipes) and thinking cues.

Intentionally stdlib-only (no cv2/ffmpeg/media probing on import) so openedit_engine.api,
knowledge_router, edit_decisions, fc_edits, and edit_review all share one single source of truth.
"""
from __future__ import annotations

from typing import Any

from . import ec_motion_bindings as _bindings

FC_GUIDE = 'reference/fc-editorial'

FC_FAMILIES: tuple[str, ...] = (
    'narrative',
    'emotion',
    'transition',
    'rhythm',
    'audiovisual',
    'information',
)

FC_FAMILY_META: dict[str, dict[str, str]] = {
    'narrative': {
        'title_zh': '叙事结构',
        'question': '什么时候让观众知道什么，顺序改变如何重塑悬念与因果？',
        'anchor': 'narrative',
    },
    'emotion': {
        'title_zh': '情绪调度',
        'question': '什么时候给观众停顿、落差或压抑，让感受自己发酵而不被说破？',
        'anchor': 'emotion',
    },
    'transition': {
        'title_zh': '镜头衔接',
        'question': '为什么就在这一帧切镜，视线、动作、形状或空间如何接力？',
        'anchor': 'transition',
    },
    'rhythm': {
        'title_zh': '节奏控制',
        'question': '什么时候该收紧逼近，什么时候该骤停或完整留住一段连续时间？',
        'anchor': 'rhythm',
    },
    'audiovisual': {
        'title_zh': '声画关系',
        'question': '声音怎样先于、滞后于或反衬画面，牵引注意力而不抢戏？',
        'anchor': 'audiovisual',
    },
    'information': {
        'title_zh': '信息表达',
        'question': '怎么用可见证据、尺度顺序与精简冗余，让观众一眼看懂且信服？',
        'anchor': 'information',
    },
}

SCALE_ORDER: dict[str, int] = {
    'ECU': 0, 'CU': 1, 'MCU': 2, 'MS': 3, 'FS': 4, 'WS': 5, 'EWS': 6,
}

INDEPENDENT_AUDIO_TRACKS: frozenset[str] = frozenset({
    'sfx', 'ambient', 'ambience', 'env', 'environment', 'foley', 'atmos', 'fx', 'roomtone',
})
MUSIC_AUDIO_TRACKS: frozenset[str] = frozenset({'music', 'bgm', 'score', 'music-bed'})
PROTECTED_AUDIO_TRACKS: frozenset[str] = frozenset({'voice', 'dialogue', 'narration', 'vocals', 'speech'})

# Single source of truth for numeric defaults and guard bounds (shared by fc_edits & docs)
DEFAULTS: dict[str, float | int] = {
    'min_clip_sec': 0.25,
    'reaction_hold_sec': 0.6,
    'emotional_space_sec': 1.0,
    'linger_extend_sec': 1.0,
    'pre_climax_pause_sec': 0.7,
    'pre_climax_duck_db': -24.0,
    'sound_drop_sec': 0.8,
    'sound_drop_duck_db': -28.0,
    'accel_decay': 0.78,
    'accel_min_dur_sec': 0.35,
    'burst_sec': 0.45,
    'burst_hold_sec': 2.0,
    'withhold_delay_sec': 0.35,
    'accent_max_shift_sec': 0.6,
    'match_window_frames': 12,
    'graphic_match_min_iou': 0.10,
    'motion_match_min_cos': 0.45,
    'motion_match_min_mag': 0.15,
    'audio_bridge_pre_sec': 0.5,
    'audio_bridge_post_sec': 0.5,
    'dialogue_threshold_db': -35.0,
    'dialogue_min_silence_sec': 0.45,
    'dialogue_breath_pad_sec': 0.12,
    'progressive_min_read_sec': 1.8,
}

MURCH_SIX_QUESTIONS: tuple[dict[str, str], ...] = (
    {'factor': 'emotion', 'label_zh': '情绪', 'question': '这一刀是否贴合当下最想让观众感受到的情绪变化？'},
    {'factor': 'story', 'label_zh': '故事', 'question': '这一刀是否推进了信息或因果，而非重复已知事实？'},
    {'factor': 'rhythm', 'label_zh': '节奏', 'question': '落切时机是否符合动作、呼吸或声音律动，有松有紧？'},
    {'factor': 'eye_trace', 'label_zh': '视线追踪', 'question': '上一镜结束时观众眼睛停在哪，下一镜主体是否顺着视线接住？'},
    {'factor': 'plane_2d', 'label_zh': '二维构图', 'question': '切点前后主体位置、方向与轴线是否清晰不跳乱？'},
    {'factor': 'space_3d', 'label_zh': '三维空间', 'question': '切镜后观众是否仍清楚人物与物件的物理相对位置？'},
)

EMOTIONAL_REFRAME_PATTERNS: tuple[dict[str, Any], ...] = (
    {
        'mood': 'sadness', 'label_zh': '悲伤 / 失落',
        'fc_recipes': ('reaction_hold', 'linger_ending', 'emotional_space'),
        'how': '先给触发事实再停在人物反应，保留沉默与真实环境底噪，尾镜借源尾延长余韵',
    },
    {
        'mood': 'suspense', 'label_zh': '悬疑 / 吊胃口',
        'fc_recipes': ('delayed_reveal', 'detail_first', 'withhold_beat'),
        'how': '先放异常反应或关键局部特写，延后揭示答案并刻意错开预期切点',
    },
    {
        'mood': 'anger', 'label_zh': '愤怒 / 紧绷',
        'fc_recipes': ('jump_compress', 'accelerating_cuts', 'sound_drop'),
        'how': '掐掉多余过程直逼动作，镜长逐级收紧并在落点短抽背景声',
    },
    {
        'mood': 'solitude', 'label_zh': '孤独 / 疏离',
        'fc_recipes': ('long_take', 'emotional_space', 'roomtone_fill'),
        'how': '还原连续长镜与空间全景，不频繁碎切，保持连贯房间底噪',
    },
    {
        'mood': 'shock', 'label_zh': '震惊 / 戛然而止',
        'fc_recipes': ('burst_hold', 'sound_drop', 'reaction_hold'),
        'how': '急切推进后骤停在面部反应并瞬间抽低环境/背景声，不靠叠花字点破',
    },
    {
        'mood': 'dark_humor', 'label_zh': '反差 / 黑色幽默',
        'fc_recipes': ('emotional_contrast', 'sound_counterpoint', 'delayed_reveal'),
        'how': '去掉缓冲直接并置反差镜头，或以错位反差环境声衬托严肃动作',
    },
)


def _r(
    intent: str,
    name_zh: str,
    family: str,
    *,
    goal: str,
    triggers: tuple[str, ...],
    negation_terms: tuple[str, ...],
    preconditions: list[str],
    allowed_inputs: dict[str, str],
    example_inputs: dict[str, Any],
    unique_change: str,
    baseline: str,
    choice: str,
    action: str,
    alternative: str,
    anti_patterns: list[str],
    verify: list[str],
    fallback: str,
    scope_kind: str,
    mode: str = 'video',
    min_clips: int = 2,
    fixed_total_duration: bool = False,
    specialized_variants: tuple[str, ...] = (),
) -> dict[str, Any]:
    fam = FC_FAMILY_META[family]
    return {
        'intent': intent,
        'fc_recipe': intent,
        'name_zh': name_zh,
        'family': family,
        'family_zh': fam['title_zh'],
        'guide': FC_GUIDE,
        'anchor': fam['anchor'],
        'goal': goal,
        'triggers': triggers,
        'negation_terms': negation_terms,
        'preconditions': preconditions,
        'allowed_inputs': allowed_inputs,
        'example_inputs': example_inputs,
        'unique_change': unique_change,
        'baseline': baseline,
        'choice': choice,
        'action': action,
        'alternative': alternative,
        'anti_patterns': anti_patterns,
        'verify': verify,
        'fallback': fallback,
        'scope_kind': scope_kind,
        'mode': mode,
        'min_clips': min_clips,
        'fixed_total_duration': fixed_total_duration,
        'specialized_variants': specialized_variants,
    }


FC_RECIPES: dict[str, dict[str, Any]] = {
    # ==================== 1. 叙事结构 (6) ====================
    'result_first': _r(
        'result_first', '倒叙先果后因', 'narrative',
        goal='先把高潮或结果抛给观众立住钩子，再回到前因交代来龙去脉',
        triggers=('result_first', '倒叙', '先果后因', '先给结果再讲原因', '结果前置', '先亮结局'),
        negation_terms=('倒叙', '先果后因', '结果前置', 'result_first'),
        preconditions=['窗口内至少 2 镜且能明确识别结果/终局镜（editorial.role=finale/hook 或 result_index）', '不将整段原视频倒放，且原因链仍保持顺时序'],
        allowed_inputs={'end_index': '可选，窗口结束主轨索引（闭区间）', 'result_index': '可选，结果镜在主轨的 0-based 索引'},
        example_inputs={'end_index': 2, 'result_index': 2},
        unique_change='将唯一结果镜前置至窗口首镜，其余原因镜保留原先后顺序紧随其后',
        baseline='按时间先后顺叙展开，最后再揭晓结果',
        choice='把结果/结局镜前置开场，随后按原因果顺序回溯过程，零特效',
        action='将已确认的结果镜（role=finale/hook 或 result_index）移至窗口首位，并校验无跨镜对白/字幕断裂',
        alternative='若开场剧透会削弱悬念，退回顺叙或改用延迟揭示',
        anti_patterns=['不能用 clip.reverse 倒放冒充倒叙', '结果镜已在首镜时不做无效改动', '不要打乱后续原因链的时间先后'],
        verify=['核对成片首镜确实切换为原结果镜，且后续原因链顺序与帧数完整', '播片确认开场钩子成立且未剧透失味'],
        fallback='若提前露底反而削弱后段惊喜，撤回倒叙恢复顺叙',
        scope_kind='window', min_clips=2, fixed_total_duration=True,
    ),
    'flashback_insert': _r(
        'flashback_insert', '插叙回忆切入', 'narrative',
        goal='在当下某个触发瞬间切入过去片段，随后回到当下继续推进',
        triggers=('flashback_insert', '插叙', '回忆插入', '切入回忆', '闪回插叙', '中间插一段过去'),
        negation_terms=('插叙', '回忆插入', '闪回', 'flashback_insert'),
        preconditions=['窗口内存在明确的过去片段（state_group=past/flashback 或 past_indices）与当下触发镜，且插叙后仍有当下回归镜'],
        allowed_inputs={'end_index': '可选，窗口结束主轨索引', 'trigger_index': '可选，当下触发镜索引（默认 clip_index）', 'past_indices': '可选，过去片段索引列表'},
        example_inputs={'trigger_index': 0, 'past_indices': [2], 'end_index': 2},
        unique_change='把过去段落整体移到当下触发镜之后，保证形成「当下触发 → 过去回忆 → 回到当下」闭环',
        baseline='当下与过去分别连续顺剪，不做中途插回',
        choice='把过去片段插在当下触发点之后并确保后接当下回归镜，靠剪辑顺序而非强滤镜区分时空',
        action='将已确认的过去段落插入 trigger_index 之后，并核实其后保留至少 1 镜当下回归',
        alternative='若缺少当下回归镜或时空混淆，改用独立声桥引出回忆而非硬插画面',
        anti_patterns=['插叙后没有回到当下会变成普通倒叙', '纪实片不要无依据拼插不同事件制造伪因果'],
        verify=['核对新顺序为「当下触发 → 过去段 → 当下回归」，源区间未丢失', '检视切入切出两处衔接是否清晰不跳戏'],
        fallback='若观众分不清过去与当下，退回顺叙或先立清晰物件/声音触发锚点',
        scope_kind='window', min_clips=3, fixed_total_duration=True,
    ),
    'cross_cut': _r(
        'cross_cut', '交叉剪辑双线同步', 'narrative',
        goal='把两条同时推进的线索交替切剪，制造紧迫感与汇合张力',
        triggers=('cross_cut', '交叉剪辑', '双线交叉', '两条线交替切', '两边同时进行', '交替推进'),
        negation_terms=('交叉剪辑', '双线交叉', 'cross_cut'),
        preconditions=['窗口内存在两条可辨识同时推进的线索（2 个 distinct scene_id 或显式 line_a_indices/line_b_indices），每条各 >= 2 镜'],
        allowed_inputs={'end_index': '可选，窗口结束主轨索引', 'line_a_indices': '可选，A 线索引列表（>=2）', 'line_b_indices': '可选，B 线索引列表（>=2）'},
        example_inputs={'end_index': 3, 'line_a_indices': [0, 1], 'line_b_indices': [2, 3]},
        unique_change='严格保持 A/B 各自内部时间顺序，将两段顺序交替重组为 A1→B1→A2→B2',
        baseline='先完整讲完 A 线，再完整讲 B 线',
        choice='按各自因果先后交替拼入 A/B 双线，靠空间切换建立同步紧迫感',
        action='识别两条 scene_id 或显式索引组（各 >=2 镜），保持组内原序交替编排',
        alternative='若两条线并非同时发生，改用平行蒙太奇（parallel_montage）做主题对照',
        anti_patterns=['单线不足 2 镜不能构成交叉剪辑', '绝不能打乱任一线内部的动作先后顺序'],
        verify=['核对新顺序严格呈 A/B 交替且各自内部 source_in 顺序未倒置', '连续观片确认双线空间方向清楚不混淆'],
        fallback='若频繁切换让观众认不清空间，加长每次停留或退回分段叙事',
        scope_kind='window', min_clips=4, fixed_total_duration=True,
    ),
    'parallel_montage': _r(
        'parallel_montage', '平行蒙太奇主题对照', 'narrative',
        goal='把不同时空的两条主题/命运线索分阶段成对并置，靠对照产生言外之意',
        triggers=('parallel_montage', '平行蒙太奇', '主题平行对照', '分阶段并置', '两条命运对照'),
        negation_terms=('平行蒙太奇', 'parallel_montage'),
        preconditions=['存在 2 个按主题区分的 state_group（或显式 group_a_indices/group_b_indices，各 >= 2 镜），不要求同时发生但各自保持因果顺序'],
        allowed_inputs={'end_index': '可选，窗口结束主轨索引', 'group_a_indices': '可选，主题组 A 索引列表', 'group_b_indices': '可选，主题组 B 索引列表', 'match_phase_duration': '可选布尔，是否对齐同阶段镜长（默认 false）'},
        example_inputs={'end_index': 3, 'group_a_indices': [0, 1], 'group_b_indices': [2, 3]},
        unique_change='按主题阶段成对重组两条非同时线索（可选对齐同阶段节奏时长），同时保留每条线内因果先后',
        baseline='各自独立成段叙述，不跨组对照',
        choice='按主题阶段成对并置两组镜头（不伪装为同时发生），用并置对照立意',
        action='依 editorial.state_group 或显式两组索引按阶段配对重组，绝不改动每组内部因果先后',
        alternative='若两组实为同场同步推进，改用交叉剪辑（cross_cut）',
        anti_patterns=['不能强行把无关素材硬凑成因果关系', '纪实片需明确只是对照而非同一时刻事件'],
        verify=['核对各阶段配对清晰且每组内部顺序不变', '观片确认主题对照成立且不误导为同一时空'],
        fallback='若并置主题牵强，退回各自完整陈述',
        scope_kind='window', min_clips=4, fixed_total_duration=True,
    ),
    'delayed_reveal': _r(
        'delayed_reveal', '延迟揭示（先反应后答案）', 'narrative',
        goal='先让观众看到人物表情或异常反应，晚一点再露出真正答案制造悬念',
        triggers=('delayed_reveal', '延迟揭示', '延后揭晓', '先看反应再给答案', '晚点再看答案', '吊胃口先给表情'),
        negation_terms=('延迟揭示', '延后揭晓', '先给答案', '别吊胃口', 'delayed_reveal'),
        preconditions=['窗口内可识别答案/信息镜（reveal_index 或 role=info/action）先于反应镜（reaction_index 或 role=reaction）', '答案信息未在前置字幕或上层画面提前剧透'],
        allowed_inputs={'end_index': '可选，窗口结束主轨索引', 'reveal_index': '可选，答案/信息镜索引', 'reaction_index': '可选，人物反应镜索引'},
        example_inputs={'end_index': 1, 'reveal_index': 0, 'reaction_index': 1},
        unique_change='将反应镜移到答案镜之前，形成「先见反应 → 再揭答案」，并校验无提前字幕剧透',
        baseline='按“先给答案/手机内容 → 再给人物反应”直白顺剪',
        choice='把人物反应前置、答案镜头后置，靠信息差立住悬念且零特效',
        action='将 reaction 镜调至 reveal 镜之前，并核查反应窗内不存在提前泄露答案的字幕或叠层',
        alternative='若想强调悲伤而非悬念，可保留“先答案后反应”并改用 reaction_hold 延长沉默',
        anti_patterns=['反应镜已经在答案镜前时不要重复对调', '字幕若在反应镜上已提前写出答案必须先改字幕或拒绝盲调'],
        verify=['抽帧核对新序确实先出表情/反应再切答案帧，且反应段无剧透字幕', '连续看片比较两版悬念与情感差异'],
        fallback='若先放反应让观众摸不着头脑，恢复先物证后反应',
        scope_kind='window', min_clips=2, fixed_total_duration=True,
    ),
    'motif_callback': _r(
        'motif_callback', '首尾母题呼应', 'narrative',
        goal='在结尾落回与开场同母题但不同镜头/源区间的呼应画面，形成情感闭环',
        triggers=('motif_callback', '首尾呼应', '母题呼应', '结尾回扣开头', '前后呼应'),
        negation_terms=('首尾呼应', '母题呼应', 'motif_callback'),
        preconditions=['存在开场母题镜（opening_index 默认 0）与一镜同母题但不同源区间的回应镜（callback_index 或同 state_group）'],
        allowed_inputs={'end_index': '可选，窗口结束主轨索引', 'opening_index': '可选，开场母题镜索引（默认 0）', 'callback_index': '可选，结尾呼应镜索引'},
        example_inputs={'opening_index': 0, 'callback_index': 1, 'end_index': 2},
        unique_change='将非重复源区间的呼应镜移至结尾位，与开场母题形成闭环（严格拒绝拿首镜重放冒充）',
        baseline='顺自然收尾，不刻意安排尾镜回扣开场意象',
        choice='将已验证非重复的呼应镜移至结尾与开头母题成闭环，禁止重放首镜',
        action='校验 callback 镜与开场镜源区间零重叠后移至窗口末位，保持中段顺叙不变',
        alternative='若无独立呼应镜头，宁可用余韵收尾（linger_ending）也不复制首镜充数',
        anti_patterns=['严禁复制开场同一源区间冒充首尾呼应', '回应镜已在末尾时不作无效写入'],
        verify=['核对首镜与尾镜源区间零重叠且同属核心母题', '连续播片确认结尾呼应自然不生硬'],
        fallback='若无合适呼应素材或强扣显得刻意，退回自然收尾',
        scope_kind='window', min_clips=3, fixed_total_duration=True,
    ),

    # ==================== 2. 情绪调度 (6) ====================
    'reaction_hold': _r(
        'reaction_hold', '反应镜头停留', 'emotion',
        goal='把切点多留在听者表情与沉默气口上，让观众自己读出人物转折',
        triggers=('reaction_hold', '反应镜头', '留反应', '多留一点反应', '停在反应', '听者表情'),
        negation_terms=('反应镜头', '留反应', '不要切到反应', '别留反应', 'reaction_hold'),
        preconditions=['目标反应镜存在真实源尾余量，且后接相邻镜头有足够入点滚动余量（或显式 ripple）'],
        allowed_inputs={'hold_sec': '可选，延长的停留秒数（默认 0.6s，范围 0.15..4.0）', 'ripple': '可选布尔，是否顺延后镜（默认 false 采用保总长滚动切）'},
        example_inputs={'hold_sec': 0.6},
        unique_change='将反应镜出点沿真实源尾外推并在保总长模式下联动后镜入点与 source_in（零特效、不动无关轨）',
        baseline='说完台词立刻切回说话人或直接切下一场',
        choice='滚动延留听者反应镜头与真实环境底噪，不加花字或滤镜点破情绪',
        action='按真实源尾余量将反应镜出点延长 hold_sec（默认 0.6s）并联动后镜切点，保留真实房间底噪',
        alternative='若只动声音不动画面，可在沉默点收轻配乐；若反应镜表演支撑不住则缩短停留',
        anti_patterns=['无真实源尾余量时严禁冻帧充数', '纪实片不要错配无关时刻的反应镜头'],
        verify=['核对切点帧数精确延后且总长/后镜同步未漂移', '试看确认停顿有张力而非拖沓'],
        fallback='若听者表情信息不足撑起停留，退回早切或切手部微动作',
        scope_kind='cut', min_clips=1, fixed_total_duration=True,
    ),
    'emotional_space': _r(
        'emotional_space', '情绪留白呼吸', 'emotion',
        goal='在情绪重场之间插入真实空镜或放宽切点呼吸余量，给观众消化空间',
        triggers=('emotional_space', '情绪留白', '留白呼吸', '给点呼吸空间', '插空镜缓冲', '喘口气'),
        negation_terms=('情绪留白', '留白', '别拖慢', 'emotional_space'),
        preconditions=['具备真实过渡/空镜素材（pillow_path 或 space_index），或切点前后两镜存在真实源余量可放宽呼吸'],
        allowed_inputs={'pillow_path': '可选，本地过渡空镜路径', 'space_index': '可选，已有空镜索引', 'space_sec': '可选，空镜时长（默认 1.0s）', 'pad_out_sec': '可选，前镜尾呼吸余量秒数', 'pad_in_sec': '可选，后镜首呼吸余量秒数', 'source_in': '可选，pillow_path 源入点'},
        example_inputs={'pad_out_sec': 0.4, 'pad_in_sec': 0.3},
        unique_change='在两段情绪节点间插入真实空镜或按真实源余量放宽切点前后呼吸帧（严禁静帧定格充数）',
        baseline='两段强情绪镜头紧挨硬切，不留过渡呼吸',
        choice='用真实空镜或真实源前后余量打开情绪呼吸空间，绝不靠黑屏冻帧硬拖',
        action='在切点插入已验证空镜或双向释放真实源前后余量，并保持环境声连贯',
        alternative='若需要紧绷窒息感而非缓冲，直接保留紧切或改用情绪反差并置',
        anti_patterns=['禁止拿定格画面或无意义黑屏假装留白', '信息过密前不要把空镜拖成冗长拖沓'],
        verify=['核对空镜源区间或切点前后源余量均真实有效', '连续观看确认留白有助消化情绪而不泄气'],
        fallback='若留白反而让节奏泄气，撤回空镜恢复紧切',
        scope_kind='cut', min_clips=2, fixed_total_duration=False,
    ),
    'build_release': _r(
        'build_release', '欲扬先抑 / 蓄力释放', 'emotion',
        goal='先压住蓄力与情绪准备，再在释放镜交出痛快落地，拉出心理势能',
        triggers=('build_release', '欲扬先抑', '先抑后扬', '先压后放', '蓄力再释放', '铺垫后爆发'),
        negation_terms=('欲扬先抑', '先抑后扬', 'build_release'),
        preconditions=['窗口内至少 3 镜且能辨识蓄力/准备、发力/动作、释放/结果三拍（editorial.role 或显式索引）'],
        allowed_inputs={'end_index': '可选，窗口结束主轨索引', 'prep_index': '可选，蓄力/抑制镜索引', 'action_index': '可选，发力/转折镜索引', 'release_index': '可选，释放/落点镜索引', 'suppress_sec': '可选，蓄力段目标秒数', 'action_sec': '可选，转折压缩秒数', 'release_sec': '可选，释放停留秒数'},
        example_inputs={'end_index': 2, 'suppress_sec': 1.6, 'action_sec': 0.6, 'release_sec': 1.8},
        unique_change='按「压抑蓄力 → 紧促转折 → 充分释放」校准三拍顺序与在源余量内的时长反差',
        baseline='三镜平均镜长平铺直叙',
        choice='通过三拍顺承与时长起伏先压后放，不用滤镜或花字强推情绪',
        action='确立 prep → action → release 顺序并收紧发力拍、保住蓄力与释放的真实源时长',
        alternative='若仅需高频加速后急停，改用快慢反差（burst_hold）',
        anti_patterns=['不能靠截断关键动作结果换取短时长', '三拍不足或无真实余量时不硬凑'],
        verify=['核对三拍时长形成明显起伏且总源范围合法', '观片确认蓄力压得住、释放立得住'],
        fallback='若压抑段过慢导致流失，缩短蓄力拍退回干脆推进',
        scope_kind='window', min_clips=3, fixed_total_duration=False,
    ),
    'pre_climax_pause': _r(
        'pre_climax_pause', '高潮前配乐静默抽空', 'emotion',
        goal='在爆发落点前短促抽低背景配乐、保住真实环境声，让随后的高潮更有冲击力',
        triggers=('pre_climax_pause', '高潮前静默', '高潮前抽空', '爆发前停音乐', '爆点前静音留白', '高潮前抽空配乐'),
        negation_terms=('高潮前静默', '不要抽空音乐', '音乐别停', '把配乐抽空', '把音乐抽空', '抽空配乐', 'pre_climax_pause'),
        preconditions=['计划中已有覆盖高潮落点前的独立 music/bgm 音轨（绝不擅改对白轨，也不生成或下载新音乐）'],
        allowed_inputs={'audio_index': '可选，music/bgm 音轨索引', 'climax_time': '可选，高潮落点秒数（默认目标镜起点）', 'pause_sec': '可选，抽空时长秒数（默认 0.7s）', 'duck_db': '可选，下压分贝（默认 -24.0dB）'},
        example_inputs={'pause_sec': 0.7, 'duck_db': -24.0},
        unique_change='仅对已确认的配乐轨在 [climax_time - pause_sec, climax_time] 写入增益下压与恢复关键帧，保留人声与现场声',
        baseline='背景音乐匀速铺过整个高潮切换点',
        choice='在高潮落点前对已有配乐轨做短促音量抽空并准时回升，不改画面也不碰对白轨',
        action='用音量关键帧把指定 music/bgm 轨在落点前下压 duck_db 并于落点恢复，绝不改动 voice 轨',
        alternative='若无配乐只有环境声且需要在落点之后骤静，改用落点短抽声（sound_drop）',
        anti_patterns=['严禁把人声对白轨当配乐抽空', '不要拉出长达数秒的死寂断层'],
        verify=['核对 .fcproj 配乐轨存在下压与回升关键帧，导出实测落点前 RMS 明显下降且对白不受损', '试听确认回升时机踩准爆发'],
        fallback='若抽空显得突兀断层，减轻 duck_db 或改用柔和淡落',
        scope_kind='audio_window', mode='audio', min_clips=1, fixed_total_duration=True,
    ),
    'linger_ending': _r(
        'linger_ending', '余韵收尾延长', 'emotion',
        goal='在真正尾镜多留一段真实源尾余韵，不急着戛然而止，让情绪自然回响',
        triggers=('linger_ending', '余韵收尾', '结尾多留一会', '尾镜延长', '留点余韵', '收尾慢一点'),
        negation_terms=('余韵收尾', '结尾干脆切', '不要拖尾', 'linger_ending'),
        preconditions=['目标必须是主轨真正末镜（clip_index == len-1），且该视频源确实拥有未播完的真实尾段余量'],
        allowed_inputs={'extend_sec': '可选，延长的真实源尾秒数（默认 1.0s，范围 0.2..5.0）'},
        example_inputs={'extend_sec': 1.0},
        unique_change='仅利用末镜未消耗的真实视频源尾延长片尾时长，绝不冻帧或拉长静图充数',
        baseline='尾镜动作/台词刚结束就立刻黑屏收束',
        choice='释放末镜真实源尾余量多留余韵，不靠定格帧或人工淡白拖时长',
        action='校验末镜为视频且剩余源尾 >= extend_sec 后顺延末镜 duration，同步照顾贴尾环境声淡出',
        alternative='若末镜本身已到源尾，改用前段环境声延留（L-cut）或保持干脆收尾',
        anti_patterns=['非最后一镜不能冒充余韵收尾', '无剩余源尾严禁定帧延长'],
        verify=['核对末镜新结束时间与源区间仍在原素材真实范围内且末帧持续推进不冻屏', '连续观片确认余韵自然'],
        fallback='若尾段表演松懈或晃动，退回原干脆落点',
        scope_kind='clip', min_clips=1, fixed_total_duration=False,
    ),
    'emotional_contrast': _r(
        'emotional_contrast', '情绪反差并置', 'emotion',
        goal='去掉中间平淡过渡，把情绪极性相反的两镜直接硬切并置，放大心理撞击',
        triggers=('emotional_contrast', '情绪反差', '反差并置', '一冷一热直切', '去掉缓冲直接反差', '强烈情绪对比'),
        negation_terms=('情绪反差', '不要硬切反差', '保留缓冲', 'emotional_contrast'),
        preconditions=['两镜具备明确反差（clip_a_index/clip_b_index 或不同 state_group/track_mode），且中间存在低信息缓冲镜或软叠化转场'],
        allowed_inputs={'clip_a_index': '可选，前情绪镜索引', 'clip_b_index': '可选，反差后镜索引', 'end_index': '可选，窗口结束索引'},
        example_inputs={'clip_a_index': 0, 'clip_b_index': 2},
        unique_change='移除两镜之间的低信息过渡缓冲镜（并撤除软叠化转场），让两极情绪直接硬切相撞',
        baseline='两段不同情绪间保留中性过场镜头或柔和叠化',
        choice='剔除中性缓冲与软叠化，让两段有依据的情绪反差直接硬切碰撞',
        action='删去 clip_a 与 clip_b 之间的低信息 transit/prep 缓冲镜并清掉缓冲叠化，安全前移后段',
        alternative='若中间镜头承载关键对白或信息，不可删除，改用声画对位（sound_counterpoint）',
        anti_patterns=['严禁删除含关键因果/对白的中间镜', '纪实片不得靠并置捏造不存在的讽刺因果'],
        verify=['核对两极反差镜现已直接硬切相邻且未伤及关键信息镜', '观片确认反差冲击准确而非跳戏'],
        fallback='若直切过于生硬突兀，恢复中性过渡镜或改用声音先入桥接',
        scope_kind='window', min_clips=3, fixed_total_duration=False,
    ),

    # ==================== 3. 镜头衔接 (6) ====================
    'action_match_cut': _r(
        'action_match_cut', '动作匹配切剪', 'transition',
        goal='顺着动作发力相位把前后两镜接顺，隐藏切点并保住动作结果',
        triggers=('action_match_cut', '动作匹配', '动作接剪', '动接动', '动作中切镜'),
        negation_terms=('动作匹配', '动作接剪', 'action_match_cut'),
        preconditions=['相邻两镜均为真实视频且切点附近有连续动作源余量（支持显式 out_a_source/in_b_source 或视觉相位对齐）'],
        allowed_inputs={'out_a_source': '可选，前镜最佳源出点秒数', 'in_b_source': '可选，后镜最佳源入点秒数', 'window_frames': '可选，帧搜索半径（默认 12）'},
        example_inputs={'window_frames': 10},
        unique_change='依据动作相位对齐结果精确修订前镜出点与后镜 source_in，顺畅接续动作且保留后镜结果',
        baseline='按原始整镜边界常规硬切',
        choice='对齐两镜动作发力相位接剪，不靠叠转场遮掩切点',
        action='结合 match_cut_align 或精准动作相位锚点调整前镜 duration 与后镜 source_in，保证切后留足动作结果',
        alternative='若两镜动作方向冲突，改用反应镜或视线匹配过渡',
        anti_patterns=['源素材静止或无动作重叠时不要强改切点', '不可把动作结果截没只留起手'],
        verify=['核对切点前后源时钟确实移动至最佳对齐帧，并查看 cut_boundaries.jpg 确认动势连贯'],
        fallback='若动作相位不匹配或有跳轴感，退回清晰硬切或中性过渡镜',
        scope_kind='cut', min_clips=2, fixed_total_duration=False,
    ),
    'eyeline_match': _r(
        'eyeline_match', '视线匹配切剪', 'transition',
        goal='先给人物看出去的视线，紧接切到他所看的对象，建立清晰空间与心理指向',
        triggers=('eyeline_match', '视线匹配', '视线接剪', '顺着眼神切', '他看向什么就切什么', '目光引导切镜'),
        negation_terms=('视线匹配', 'eyeline_match'),
        preconditions=['必须有明确的看者镜（looker_index）与被看对象镜（object_index）标注，严禁从画面亮度/均值猜测眼神方向'],
        allowed_inputs={'end_index': '可选，窗口结束索引', 'looker_index': '看者镜索引（默认 clip_index）', 'object_index': '被看对象镜索引', 'eyeline_dir': '可选，已核实视线方向说明（left|right|offscreen）', 'glance_source_out': '可选，看者眼神到位源秒数'},
        example_inputs={'looker_index': 0, 'object_index': 2, 'eyeline_dir': 'right'},
        unique_change='将已确认的被看对象镜紧接排到看者镜之后（并可按已核实眼神到位帧修剪看者出点）',
        baseline='人物视线与目标物件之间夹杂其他镜头或未按目光建立指向',
        choice='按已核实的「看者 → 所看对象」顺序接剪，建立自然视线连贯，不靠猜图编造眼神',
        action='依据显式 looker_index 与 object_index 将对象镜紧接看者镜后；如有核实 glance_source_out 则顺手落切在眼神到位处',
        alternative='若故意隐瞒所看对象制造悬念，改用延迟揭示（delayed_reveal）',
        anti_patterns=['绝不允许未看清眼神就靠像素统计猜视线方向', '对象镜已紧接在看者后且无剪点调整时返回 no_change'],
        verify=['核对对象镜紧随看者镜之后且方向标注一致，抽看切点前后两帧确认目光落点合理'],
        fallback='若左右朝向冲突显得看错人，插入全景交代相对位置',
        scope_kind='window', min_clips=2, fixed_total_duration=True,
    ),
    'graphic_match': _r(
        'graphic_match', '构图/形状匹配切剪', 'transition',
        goal='借前后两镜相似的几何轮廓、物件位置或构图锚点丝滑跨场',
        triggers=('graphic_match', '图形匹配', '构图匹配', '形状匹配', '同位构图切', '物件形状衔接'),
        negation_terms=('图形匹配', '构图匹配', '形状匹配', 'graphic_match'),
        preconditions=['相邻两镜在源余量内存在可验证的轮廓/构图同位帧（由边缘 shape_iou + 色调直方图搜索或显式 anchors 提供）'],
        allowed_inputs={'out_a_source': '可选，前镜构图匹配源出点', 'in_b_source': '可选，后镜构图匹配源入点', 'window_frames': '可选，搜索帧半径（默认 12）', 'min_shape_iou': '可选，最低轮廓重合阈值（默认 0.10）'},
        example_inputs={'window_frames': 12},
        unique_change='按纯边缘轮廓 IoU 与色调构图通道（独立于光流速度）把切点微调至形状最吻合的源帧对',
        baseline='忽略画面几何同位关系直接按原边硬切',
        choice='按轮廓形状与构图锚点对齐切点帧，靠画面本身几何共鸣换场而非贴转场特效',
        action='以 shape_iou+texture 通道或已核实同位源帧微调前镜出点与后镜入点；重合度不足时诚实拒绝',
        alternative='若两镜形状本无共鸣，改用声音桥或常规硬切，切忌强行缩放扭曲画面',
        anti_patterns=['禁止拿动作速度对齐冒充构图匹配', '边缘重合度过低时不得强改切点'],
        verify=['核对报告中 shape_iou 通道得分与切点源帧移动，并看切点并排图确认几何位置呼应'],
        fallback='若两镜轮廓差异太大，放弃构图匹配改用声音桥或自然硬切',
        scope_kind='cut', min_clips=2, fixed_total_duration=False,
    ),
    'motion_match': _r(
        'motion_match', '动势/速度方向匹配切剪', 'transition',
        goal='让前镜尾与后镜首的运动方向和速度大小自然接力，一气呵成跨镜',
        triggers=('motion_match', '动势匹配', '运动方向匹配', '速度匹配切', '顺着运动方向切', '运镜方向接力'),
        negation_terms=('动势匹配', '运动匹配', 'motion_match'),
        preconditions=['相邻两镜均具真实明显运动且光流方向一致（严禁静止镜头或相反运动方向对撞）'],
        allowed_inputs={'out_a_source': '可选，前镜动势匹配源出点', 'in_b_source': '可选，后镜动势匹配源入点', 'window_frames': '可选，帧搜索半径（默认 12）', 'min_cos_sim': '可选，最低方向余弦一致性（默认 0.45）'},
        example_inputs={'window_frames': 10},
        unique_change='专按光流方向余弦与速度幅值通道搜索并修剪切点，自动拦截静止帧与反向对冲',
        baseline='常规硬切，不刻意对准两镜运动速度与方向相位',
        choice='按真实光流方向与速度幅值对齐切点，拒绝方向对冲和静态伪匹配',
        action='计算切点窗口光流方向余弦与幅值比，仅当方向一致且速度达标时调整前镜出点与后镜入点',
        alternative='若两镜运动方向相反，改用中性静止反应镜缓冲或声音桥衔接',
        anti_patterns=['严禁把方向相反的两镜硬接成动势匹配', '静态画面无真实运动时必须拒绝'],
        verify=['核对光流方向余弦 cos_sim > 0.45 且幅值达标，看连续短段确认惯性连贯不倒冲'],
        fallback='若素材缺乏同向动势，退回常规硬切或节奏切',
        scope_kind='cut', min_clips=2, fixed_total_duration=False,
    ),
    'occlusion_cut': _r(
        'occlusion_cut', '前景遮挡切换', 'transition',
        goal='借实拍前景人物或物体扫过遮满画面的瞬间隐藏切点，实现无特效自然换场',
        triggers=('occlusion_cut', '遮挡切换', '前景遮挡切', '擦肩换场', '遮挡转场纯剪', '实体遮挡切镜'),
        negation_terms=('遮挡切换', '前景遮挡', 'occlusion_cut'),
        preconditions=['前镜尾或后镜首真实存在前景扫屏遮挡帧（由显式 wipe_out_source/wipe_in_source 或低纹理高遮挡帧检出确认），零 EC 擦除层'],
        allowed_inputs={'wipe_out_source': '可选，前镜全遮挡源秒数', 'wipe_in_source': '可选，后镜遮挡移开源秒数', 'window_frames': '可选，自动检测全遮挡帧窗口半径'},
        example_inputs={'window_frames': 12},
        unique_change='把前镜出点与后镜 source_in 精准裁到前景全遮挡帧，不用任何 EC 遮罩/擦除特效即可隐形换场',
        baseline='直接裸切，前景擦肩前后仍有无关余帧露出',
        choice='把切点精确裁进实拍前景全遮挡帧，纯时间轴完成无缝切换，不叠 EC 擦除层',
        action='依据显式遮挡源秒数或检出的高遮挡低梯度峰值帧裁剪前镜出点与后镜入点',
        alternative='若素材本身没有前景扫屏遮挡，改用常规硬切或再评估是否需要 EC 遮罩转场',
        anti_patterns=['素材里根本没有遮挡物时绝不能瞎裁几帧冒充遮挡切换', '不要在纯 FC 遮挡切里硬塞 EC 色带'],
        verify=['抽看切点前后两帧确认前景大面积遮挡接缝自然，零 EC overlay 注入'],
        fallback='若遮挡面积不够盖住背景跳变，退回常规动作切或声音桥',
        scope_kind='cut', min_clips=2, fixed_total_duration=False,
    ),
    'scale_progression': _r(
        'scale_progression', '景别递进（全景到细节）', 'transition',
        goal='在同场景内从宽景交代空间逐步推进到中景、近景与特写，层层聚焦重点',
        triggers=('scale_progression', '景别递进', '全景到特写', '远到近推进', '由大到小景别', '先建立空间再给特写'),
        negation_terms=('景别递进', '不要从全景到特写', 'scale_progression'),
        preconditions=['同场景窗口内至少 2 镜具有真实 editorial.shot_scale（或显式 clip_scales 绑定）且当前未呈由宽到紧排序'],
        allowed_inputs={'end_index': '可选，同场窗口结束主轨索引', 'clip_scales': '可选，{索引: ECU|CU|MCU|MS|FS|WS|EWS} 景别映射'},
        example_inputs={'end_index': 2},
        unique_change='严格按 EWS→WS→FS→MS→MCU→CU→ECU（由宽到紧）重排同场镜头，清晰交代空间再聚焦',
        baseline='景别杂乱跳跃或未经交代直接切特写',
        choice='按同场景由宽景到特写的经典景别递进重排，让空间认知层层递进',
        action='基于 editorial.shot_scale 或已核实的 clip_scales，将同 scene_id 窗口按 SCALE_ORDER 降序重排',
        alternative='若要反向制造悬念先给小物再揭全貌，改用细节先行（detail_first）',
        anti_patterns=['跨不同 scene_id 不可混在一起乱排', '切忌把已由宽到紧的段落重复改写'],
        verify=['核对新序列 shot_scale 严格由宽向紧递进，同场因果未倒置'],
        fallback='若强行递进打乱了既定台词/动作因果，退回保留原因果顺序',
        scope_kind='window', min_clips=2, fixed_total_duration=True,
    ),

    # ==================== 4. 节奏控制 (6) ====================
    'accelerating_cuts': _r(
        'accelerating_cuts', '渐进加速剪辑', 'rhythm',
        goal='让同一段内镜头长度逐级收紧，把紧张感与推进势头一步步顶高',
        triggers=('accelerating_cuts', '渐进加速', '越来越快', '越剪越快', '镜长递减', '节奏越收越紧'),
        negation_terms=('渐进加速', '不要越剪越快', '别加速', 'accelerating_cuts'),
        preconditions=['窗口内至少 3 镜，且在真实源余量下能排出严格递减的帧准确时长'],
        allowed_inputs={'end_index': '可选，窗口结束主轨索引', 'decay': '可选，相邻镜长收敛系数（默认 0.78，范围 0.50..0.94）', 'min_dur_sec': '可选，最短镜长下限（默认 0.35s）', 'preserve_total': '可选布尔，是否尽量守住窗口原总长（默认 true）'},
        example_inputs={'end_index': 3, 'decay': 0.78},
        unique_change='将窗口内各镜时长重塑为严格递减序列（d0 > d1 > ...），并在源余量允许时守住总长',
        baseline='各镜时长均匀平齐，缺乏递增压迫感',
        choice='让窗口镜长逐级收紧递减，靠剪辑密度推高紧张感而非加特效速度线',
        action='按整数帧网格计算严格递减镜长，逐镜核实真实源区间并在允许时守住原总长',
        alternative='若高潮末端需要骤停留反应，改用快慢反差（burst_hold）',
        anti_patterns=['不要把镜长压短到观众看不清画面（<0.25s）', '不要用提高 clip.speed 快放冒充剪辑加速'],
        verify=['核对窗口各镜实际帧数严格递减且无源超界/重叠', '连续播片确认加速自然不发慌'],
        fallback='若末几镜太短看不清信息，提高 min_dur_sec 或减少递减坡度',
        scope_kind='window', min_clips=3, fixed_total_duration=False,
    ),
    'burst_hold': _r(
        'burst_hold', '快慢反差（急切后急停停留）', 'rhythm',
        goal='先用连续短镜急切压迫，最后骤停在一镜长停留上，打出强烈呼吸落差',
        triggers=('burst_hold', '快慢反差', '急切后急停', '越剪越快突然停住', '三短一长', '突然停在他脸上'),
        negation_terms=('快慢反差', '不要急停', '不要突然停住', 'burst_hold'),
        preconditions=['窗口内至少 3 镜，且末镜具备足够真实源尾撑起长停留（>= 2 倍短镜时长）'],
        allowed_inputs={'end_index': '可选，窗口结束主轨索引', 'burst_sec': '可选，前段急切镜长（默认 0.45s）', 'hold_sec': '可选，末镜急停停留秒数（默认 2.0s）'},
        example_inputs={'end_index': 3, 'burst_sec': 0.45, 'hold_sec': 2.0},
        unique_change='压缩前 k-1 镜为紧促急切短镜并把末镜展开为真实长停留，构造 >=3x 镜长反差',
        baseline='所有镜头时长接近，或一路快切到底没有落脚停顿',
        choice='前几镜紧切蓄压、最后一镜骤然长停在表情/结果上，靠快慢呼吸反差立住记忆点',
        action='按帧收紧前段短镜至 burst_sec，并用真实源尾将末镜扩展至 hold_sec，校验无源超界',
        alternative='若只需要持续加速不需要最后急停，改用渐进加速（accelerating_cuts）',
        anti_patterns=['末镜源尾不够时严禁定格拉长', '急切前段不可压碎关键台词'],
        verify=['核对前段短镜时长与末镜长停比例 >= 2.0x 且全段帧衔接零间隙', '连续观片确认骤停瞬间有力'],
        fallback='若急切前段信息太密看不清，适度放宽 burst_sec',
        scope_kind='window', min_clips=3, fixed_total_duration=False,
    ),
    'withhold_beat': _r(
        'withhold_beat', '节奏欺骗 / 延拍落切', 'rhythm',
        goal='在观众预期落拍切镜的那一刻刻意延迟切入，打破机械卡点、制造悬念与张力',
        triggers=('withhold_beat', '节奏欺骗', '延拍落切', '晚半拍切', '故意躲开拍点', '打破机械卡点'),
        negation_terms=('节奏欺骗', '延拍', '必须卡正拍', 'withhold_beat'),
        preconditions=['存在相邻两镜切点及已知拍点时间（beat_time 或 audio[].beat_marks），前镜有真实源尾可后延'],
        allowed_inputs={'beat_time': '可选，预期拍点时间轴秒数', 'delay_sec': '可选，刻意延后秒数（默认 0.35s）', 'audio_index': '可选，读取 beat_marks 的音轨索引'},
        example_inputs={'beat_time': 2.0, 'delay_sec': 0.35},
        unique_change='保持音乐轨不动，将目标画面切点刻意滚动延后至预期拍点之后，保总长打破机械匀速',
        baseline='每一拍都机械准点硬切',
        choice='保持配乐不动，仅把目标画面切点故意晚落 delay_sec，打破可预测节拍',
        action='根据 beat_time 或 audio.beat_marks 定位预期拍点，保总长向前镜外滚 delay_sec 并联动后镜入点',
        alternative='若这一刀就需要准点重锤砸拍，改用重音落拍（accent_cut）',
        anti_patterns=['绝不移动音乐轨来凑画面延迟', '全片处处延拍会显得没卡准，只用在关键破局点'],
        verify=['核对音乐轨位置零变动，画面切点准确晚于目标拍点 delay_sec 且总长不变'],
        fallback='若延拍听感显得拖泥带水，撤回改落正拍',
        scope_kind='cut', min_clips=2, fixed_total_duration=True,
    ),
    'accent_cut': _r(
        'accent_cut', '重音落拍切剪', 'rhythm',
        goal='把关键切点精准滚到实测重音或鼓点帧上，让视听爆发同步咬合',
        triggers=('accent_cut', '重音切换', '落拍切', '踩重音切', '对准鼓点切', '切点对准重拍'),
        negation_terms=('重音切换', '不要卡拍', 'accent_cut'),
        preconditions=['存在相邻两镜切点、实测重音时刻（accent_time 或 audio[].beat_marks）以及对应方向的真实源余量，绝不挪动音乐'],
        allowed_inputs={'accent_time': '可选，目标重音时间轴秒数', 'max_shift_sec': '可选，允许滚动最大秒数（默认 0.6s）', 'audio_index': '可选，读取 beat_marks 的音轨索引'},
        example_inputs={'accent_time': 2.25},
        unique_change='保持音乐轨原位不动，保总长将两镜切点滚至实测重音帧，同步调整后镜 source_in',
        baseline='切点略早或略晚于重音，听感发散没咬合',
        choice='锁定音乐不动，仅将画面切点精准滚动对齐实测重音帧',
        action='取 accent_time 或 audio.beat_marks 映射的最近重音帧，校验前后源余量后执行保总长滚动切',
        alternative='若刻意制造悬念不落地，改用延拍落切（withhold_beat）',
        anti_patterns=['严禁挪动背景音乐去迁就画面', '切点已在重音 1 帧内时返回 no_change'],
        verify=['核对新切点与目标重音误差 <= 1 帧且音乐轨未变、总长不变'],
        fallback='若为了踩拍导致动作相位被截断，优先保动作退回原切点',
        scope_kind='cut', min_clips=2, fixed_total_duration=True,
    ),
    'jump_compress': _r(
        'jump_compress', '跳切压缩过程', 'rhythm',
        goal='在同一条镜头内部掐掉重复枯燥的中段过程，保留首尾状态直奔推进',
        triggers=('jump_compress', '跳切压缩', '中间掐掉一段', '跳切省过程', '跳过中间重复动作', '同镜跳切'),
        negation_terms=('跳切压缩', '不要跳切', '保持完整过程', 'jump_compress'),
        preconditions=['目标为单段视频镜头，明确了内部可删区间 [cut_start, cut_end]，掐完后首尾段各 >= 0.25s'],
        allowed_inputs={'cut_start': '镜头本地秒，开始掐掉的时刻', 'cut_end': '镜头本地秒，恢复播放的时刻'},
        example_inputs={'cut_start': 0.8, 'cut_end': 1.6},
        unique_change='把同一视频源镜拆为两段不连续 source_in 的紧邻片段，真实缩短片长并安全前移后续轨道',
        baseline='完整保留中间冗长无新信息的动作过程',
        choice='直接掐掉同源镜头中段冗余过程形成干脆跳切，真实压缩时长且不靠快放糊弄',
        action='在本地区间 [cut_start, cut_end] 拆分为两段不连续 source_in 片段并安全联动后续时间轴',
        alternative='若跳切太突兀需要掩护，可在跳切点上叠加相关 B-roll 证据镜（broll_evidence）',
        anti_patterns=['不能切在说话人半个字中间', '不可用于静态图片'],
        verify=['核对同一源文件拆成两段且后段 source_in 确实跳过中段区间，总片长真实缩短'],
        fallback='若跳切造成空间跳帧刺眼，恢复原段或加补镜遮盖',
        scope_kind='clip', min_clips=1, fixed_total_duration=False,
    ),
    'long_take': _r(
        'long_take', '还原连续长镜头停留', 'rhythm',
        goal='把被拆碎的同源顺承片段还原为完整连续长镜，守住呼吸感与表演真实性',
        triggers=('long_take', '长镜停留', '还原长镜头', '别拆碎连成一镜', '保留完整长镜', '合并成连续长镜'),
        negation_terms=('长镜头', '别合并', 'long_take'),
        preconditions=['窗口内 >= 2 段紧邻片段来自同一视频源、速度/构图兼容且源时钟单调顺承，合并后不超源长'],
        allowed_inputs={'end_index': '可选，待合并窗口结束主轨索引'},
        example_inputs={'end_index': 1},
        unique_change='将多段兼容且时间顺承的同源片段合并还原为 1 段真正连续播放的长镜头，零循环、零冻帧',
        baseline='把同一条连续表演拆成多段碎切或掐掉了中间呼吸',
        choice='按真实源时钟把兼容同源片段合并为完整连续长镜，把空间还给表演本身',
        action='核对窗口内各片段同源、同速且 source_in 顺承后合并为单段连续视频并安全调整后段',
        alternative='若中途确实有失误废帧无法连播，改用跳切压缩或补镜掩护',
        anti_patterns=['绝不允许把不同视频文件或倒序源段强合并', '严禁靠循环片段或冻帧拉长冒充长镜头'],
        verify=['核对合并后主轨片段数真实减少且保留单段连续 source_in..source_out 覆盖原首尾'],
        fallback='若连播中段节奏明显松垮，恢复精剪版本',
        scope_kind='window', min_clips=2, fixed_total_duration=False,
    ),

    # ==================== 5. 声画关系 (6) ====================
    'j_cut_audio_lead': _r(
        'j_cut_audio_lead', 'J-cut 声音先入', 'audiovisual',
        goal='让下一场声音在画面切过去前提前进入，先引发记忆或空间联想',
        triggers=('j_cut_audio_lead', 'j-cut', 'j cut', '声音先入', '先听见声音再切画面', '声先画后'),
        negation_terms=('j-cut', 'j cut', '声音先入', '要求声画同步', '保持声画同步', 'j_cut_audio_lead'),
        preconditions=['紧邻前镜切点（clip_index >= 1）及白名单独立 sfx/ambient 轨，且具备足够 source_in 回拉余量'],
        allowed_inputs={'audio_index': '可选，独立 sfx/ambient 音轨索引', 'offset_sec': '必填，声音提前进入秒数（0.05..5.0）', 'fade_sec': '可选，入场淡入秒数'},
        example_inputs={'audio_index': 0, 'offset_sec': 0.6},
        unique_change='将对齐切点的独立环境/音效轨起点提前 offset_sec、同步回拉 source_in 并延长 duration，保证切后零漂移',
        baseline='画切与声切同步，新画面出现后再带出环境声',
        choice='在独立环境/音效轨做声音先入（J-cut），零视觉特效',
        action='将下场独立 sfx/ambient 轨 start 提前至切点前 0.5–1.2s，等量回拉 source_in、增加 duration 并补短淡入',
        alternative='保留同步硬切，仅对比 0.6s 与 1.0s 两种提前量',
        anti_patterns=['严禁擅改音乐轨、对白轨或带关键帧/拍点标记的受保护轨道', '严禁只拉起点不回拉 source_in 导致切后声画漂移'],
        verify=['核对切点前波形提前起声且切点后与基线互相关偏移 0 ms', '试听确认未压住前镜对白'],
        fallback='若提前进声让人出戏或打架，缩回切点同步',
        scope_kind='audio_cut', mode='audiovisual', min_clips=2, fixed_total_duration=True,
    ),
    'l_cut_audio_carry': _r(
        'l_cut_audio_carry', 'L-cut 声音延留', 'audiovisual',
        goal='画面切到新场景后，让上一场尾音或情绪余韵继续留在耳边',
        triggers=('l_cut_audio_carry', 'l-cut', 'l cut', '声音延留', '声音延续到下一镜', '画切声留'),
        negation_terms=('l-cut', 'l cut', '声音延留', '画切声断', 'l_cut_audio_carry'),
        preconditions=['紧邻后镜切点及白名单独立 sfx/ambient 轨，且具备足够源尾延留余量'],
        allowed_inputs={'audio_index': '可选，独立 sfx/ambient 音轨索引', 'offset_sec': '必填，尾音延留秒数（0.05..5.0）', 'fade_sec': '可选，淡出秒数'},
        example_inputs={'audio_index': 0, 'offset_sec': 0.7},
        unique_change='保留画面切点不变，将贴切点尾部的独立环境/音效轨顺延 offset_sec 跨入后镜并补淡出',
        baseline='画面切点处声音同步收断',
        choice='用独立环境/音效轨做声音延留（L-cut），零视觉特效',
        action='将前镜独立 sfx/ambient 轨 duration 顺延 0.5–1.5s 跨过切点并加短淡出，不撞同轨下一段',
        alternative='在呼吸处同步硬切，把空间交还给新场景环境声',
        anti_patterns=['严禁擅改音乐/对白/受保护音轨', '不得超出源音频真实尾长或与同轨后续片段重叠'],
        verify=['核对延留不超源尾且切后波形平滑过渡无爆音', '试听确认尾音自然承接新画面'],
        fallback='若新画面需干脆冷切或已有新台词，收回延留',
        scope_kind='audio_cut', mode='audiovisual', min_clips=2, fixed_total_duration=True,
    ),
    'sound_bridge': _r(
        'sound_bridge', '声音桥跨切连接', 'audiovisual',
        goal='用一段独立共同声源横跨切点两侧，把两个不同时空或场景自然缝合',
        triggers=('sound_bridge', '声音桥', '声桥连接', '共用音效跨切点', '一声跨两场'),
        negation_terms=('声音桥', '不用声桥', 'sound_bridge'),
        preconditions=['存在真实相邻切点及明确独立非对白/非音乐声源（sound_path 或独立 audio_index），源锚点前后均有真实余量'],
        allowed_inputs={'sound_path': '可选，独立桥梁音效路径', 'audio_index': '可选，已有独立 sfx/ambient 轨索引', 'anchor_source_sec': '声源内对准切点的事件锚点秒数（默认 pre_sec）', 'pre_sec': '切点前铺入秒数（默认 0.5s）', 'post_sec': '切点后延续秒数（默认 0.5s）', 'track': '可选，白名单独立轨名（默认 sfx）', 'volume': '可选，音量 0.1..2.0'},
        example_inputs={'pre_sec': 0.5, 'post_sec': 0.6, 'anchor_source_sec': 0.6},
        unique_change='将单一独立共同声源的事件锚点精确压在切点上，同时向切点两侧对称/非对称跨接',
        baseline='两个场景各自断声硬切，缺乏共同听觉纽带',
        choice='用独立共同声源的锚点精准压住切点两侧搭起声音桥，区别于单侧提前/延留',
        action='校验源锚点前后余量后，把独立声源落于 [cut-pre_sec, cut+post_sec] 并配柔和入出淡变',
        alternative='若只需下场声先入用 J-cut，只需上场声拖尾用 L-cut',
        anti_patterns=['禁止用整片通铺 BGM 冒充跨切声音桥', '严禁改动 voice 轨或造成同轨重叠'],
        verify=['核对桥梁声轨精确跨越切点两侧且源锚点对齐切点', '试听确认跨场过渡顺滑不抢戏'],
        fallback='若桥梁音效显得生硬多余，撤除声桥恢复干净切点',
        scope_kind='audio_cut', mode='audiovisual', min_clips=2, fixed_total_duration=True,
    ),
    'sound_counterpoint': _r(
        'sound_counterpoint', '声画对位反差', 'audiovisual',
        goal='把情绪或语境反差的独立声源并置到目标画面上，靠视听错位产生深层张力',
        triggers=('sound_counterpoint', '声画对位', '音画反差', '声音和画面反着来', '听觉反差衬托画面'),
        negation_terms=('声画对位', '音画反差', '保持声画一致', 'sound_counterpoint'),
        preconditions=['必须由明确指定的独立反差声源（audio_index 或 sound_path）绑定到目标画面窗口，严禁自动猜测情绪语义'],
        allowed_inputs={'sound_path': '可选，已确认反差的本地独立音频路径', 'audio_index': '可选，已有白名单独立音轨索引', 'source_in': '可选，声源入点', 'volume': '可选，音量 0.1..2.0', 'fade_sec': '可选，入出淡变秒数', 'track': '可选，白名单独立轨名（默认 ambient）'},
        example_inputs={'audio_index': 0, 'volume': 0.8},
        unique_change='将已确认反差的独立声源精准对齐至目标画面区间（真实移动或落轨），绝不擅自挑选无关素材或动对白',
        baseline='画面配同情绪同步环境声，声画完全同向',
        choice='把明确指定的反差独立声源准确对齐到目标画面窗，用声画错位放大张力',
        action='校验声源位于白名单独立轨且无同轨冲突后，对齐目标镜头窗口并配克制淡入淡出',
        alternative='若反差过强让观众出戏，改回同向环境声并靠镜头节奏做反差',
        anti_patterns=['系统不得自行凭文件名猜测反差含义', '严禁动用对白轨或强行覆盖原台词'],
        verify=['核对独立声源真实落在目标画面时段且与原对白不冲突', '试听确认错位产生预期讽刺/张力而非违和'],
        fallback='若错位显得莫名其妙，撤回对位声源恢复同步声场',
        scope_kind='audio_window', mode='audiovisual', min_clips=1, fixed_total_duration=True,
    ),
    'sound_drop': _r(
        'sound_drop', '落点短抽声', 'audiovisual',
        goal='在震惊、重击或消息落下的那一刻瞬间压低背景/环境声再恢复，放大心理空白感',
        triggers=('sound_drop', '抽声', '突然抽掉背景声', '落点抽声', '声音瞬间抽空', '骤然安静一下'),
        negation_terms=('抽声', '不要抽声', '背景声别断', 'sound_drop'),
        preconditions=['存在覆盖落点之后的独立非对白音轨（music/ambient/sfx），绝不触碰 voice 轨'],
        allowed_inputs={'audio_index': '可选，目标非对白音轨索引', 'drop_time': '可选，抽声起点秒数（默认目标镜起点）', 'drop_sec': '可选，抽声持续秒数（默认 0.8s）', 'duck_db': '可选，压低分贝（默认 -28.0dB）'},
        example_inputs={'drop_sec': 0.8, 'duck_db': -28.0},
        unique_change='在事件落点之后 [drop_time, drop_time + drop_sec] 对指定非对白音轨写入陡降与恢复音量关键帧',
        baseline='事件发生后背景环境声或底乐毫无变化地继续平稳播放',
        choice='在落点之后瞬时压低背景/环境声再平滑回升，制造震惊抽离感（区别于高潮前铺垫静默）',
        action='用音量关键帧把指定非对白音轨在 [drop_time, drop_time+drop_sec] 压低 duck_db 后回升，保住人声',
        alternative='若需在高潮抵达之前提前静默铺垫，改用高潮前抽空（pre_climax_pause）',
        anti_patterns=['严禁抽掉主对白 voice 轨', '不可在无重叠的空白时段写入无效关键帧'],
        verify=['核对 .fcproj 音轨关键帧与导出波形在落点后 RMS 显著下潜并按时恢复'],
        fallback='若抽声幅度过大像掉线故障，减轻 duck_db 或缩短 drop_sec',
        scope_kind='audio_window', mode='audio', min_clips=1, fixed_total_duration=True,
    ),
    'roomtone_fill': _r(
        'roomtone_fill', '环境底噪延续填补', 'audiovisual',
        goal='用同空间环境底噪的真实余量填平声床断口，消除剪辑点突兀死静音',
        triggers=('roomtone_fill', '环境底噪延续', '底噪填补', '补环境底噪', '消除死静音断层', '填平声床断口'),
        negation_terms=('底噪填补', '保留死静音', 'roomtone_fill'),
        preconditions=['白名单独立环境/底噪轨存在真实断口，且相邻同空间底噪段具备真实未消耗源余量（绝不拉伸对白或硬循环短音效）'],
        allowed_inputs={'audio_index': '可选，断口前侧底噪段索引', 'gap_end_sec': '可选，填补到的目标结束秒数', 'crossfade_sec': '可选，过渡淡变秒数'},
        example_inputs={'audio_index': 0},
        unique_change='利用相邻同空间底噪的真实源尾（或后段真实源头回拉）填平声床空洞，零循环、不动对白',
        baseline='切点或对白剪辑缝隙处出现完全 0 电平的突兀死静音',
        choice='释放同空间环境底噪真实源余量平顺接住断口，绝不拉伸对白或硬循环短音频',
        action='检出独立环境轨的真实静音断口，校验相邻底噪源余量后延展填平并补柔和淡变',
        alternative='若现场未录够底噪余量，需先实录/采集独立同空间底噪文件，不可强行硬循环',
        anti_patterns=['严禁把对白轨拉长冒充底噪', '严禁把极短音效硬循环拼接制造机械周期嗡声'],
        verify=['核对底噪断口被真实源区间覆盖且导出波形底噪电平连贯无跌零断层'],
        fallback='若填补底噪与下场空间音色不一致，在切点做短淡出交接',
        scope_kind='audio_window', mode='audio', min_clips=1, fixed_total_duration=True,
    ),

    # ==================== 6. 信息表达 (6) ====================
    'broll_evidence': _r(
        'broll_evidence', 'B-roll 可见证据叠证', 'information',
        goal='讲话或解说说到关键处时，在上层叠出静音可见证据画面，边说边让观众眼见为实',
        triggers=('broll_evidence', 'b-roll', 'b roll', '插空镜佐证', '叠加证据画面', '可见证据补镜', '盖画面保原声'),
        negation_terms=('b-roll', '不要补镜', '不要盖住人脸', 'broll_evidence'),
        preconditions=['具备已验证的本地证据素材路径（broll_path），覆盖时段位于目标讲话镜窗口内'],
        allowed_inputs={'broll_path': '必填，本地可见证据视频/图片路径', 'start': '可选，补镜起始时间轴秒数（默认目标镜起点）', 'duration': '可选，补镜时长秒数', 'source_in': '可选，证据视频源入点', 'track': '可选，补镜轨名（默认 broll）'},
        example_inputs={'broll_path': '<local_evidence.mp4>', 'duration': 2.0},
        unique_change='在主轨上方、字幕与叠层下方新增静音 B-roll 片段，完整保留底层原声对白与字幕',
        baseline='全程干看人物口播，观众听完却没见到实际证据',
        choice='在主轨上方叠加静音可见证据画面，原声和字幕丝毫不中断',
        action='将本地证据素材以 volume=0 放置于主轨之上、字幕轨之下的安全补镜轨，严格校验源长与层序',
        alternative='若人物表情本身就是核心信息，留在主画面不做补镜遮盖',
        anti_patterns=['补镜绝不能盖住字幕轨', '补镜不可带出杂乱原声干扰主对白'],
        verify=['核对新轨位于 main_track 之上且在字幕轨之下、volume=0，抽帧确认证据画面清晰且字幕可见'],
        fallback='若补镜内容与当下台词不对应，撤除补镜或换真正对应物件镜头',
        scope_kind='clip', min_clips=1, fixed_total_duration=True,
    ),
    'detail_first': _r(
        'detail_first', '细节先行（先特写后全貌）', 'information',
        goal='先抛一个抓眼的关键局部特写建立好奇，再退回全貌揭示环境与人物关系',
        triggers=('detail_first', '细节先行', '先给特写再看全貌', '先特写后全景', '由近到远揭示', '先看局部再看整间屋子'),
        negation_terms=('细节先行', '不要先给特写', 'detail_first'),
        preconditions=['同场景窗口内至少 2 镜有明确景别（editorial.shot_scale 或显式 detail_index/wide_index/clip_scales）且尚未呈由近到远排列'],
        allowed_inputs={'end_index': '可选，同场窗口结束主轨索引', 'detail_index': '可选，特写/细节镜索引', 'wide_index': '可选，全貌/全景镜索引', 'clip_scales': '可选，{索引: shot_scale} 映射'},
        example_inputs={'end_index': 1},
        unique_change='严格按 ECU→CU→MCU→MS→FS→WS→EWS（由近到远，与景别递进方向相反）重排同场镜头',
        baseline='先给常规全景交代环境，再慢慢推近看局部',
        choice='把关键物件特写前置、全貌环境后置，靠视觉钩子先抓注意力再展开空间',
        action='依据 editorial.shot_scale 或显式绑定将同场镜头按 SCALE_ORDER 升序排列（由紧到宽）',
        alternative='若观众需要先认清空间位置再看细节，改用景别递进（scale_progression）',
        anti_patterns=['不要把不同场景的远近镜混排', '已在特写→全貌顺序时返回 no_change'],
        verify=['核对新序列 shot_scale 严格由紧到宽（特写在前、全貌在后）', '观片确认前两秒钩子清晰且退回全貌豁然开朗'],
        fallback='若开头特写过于抽象看不懂，先给一句环境声或退回全景起手',
        scope_kind='window', min_clips=2, fixed_total_duration=True,
    ),
    'multicam_cut': _r(
        'multicam_cut', '多机位同声切画面', 'information',
        goal='锁死同一条主音频不中断，在指定时间段切到同步的另一机位视角',
        triggers=('multicam_cut', '多机位切换', '切机位保主声', '换个机位视角', '双机位切画不切声'),
        negation_terms=('多机位切换', '不要切机位', '保持单机位', 'multicam_cut'),
        preconditions=['必须具备已验证同步关系（同时间段已同步的另一 camera_id 轨、或显式 alt_camera_path + sync_offset_sec/sync_json），严禁凭文件名猜测同步'],
        allowed_inputs={'alt_camera_path': '可选，同步备机位本地视频路径', 'sync_offset_sec': '备机位相对主机位的实测时间偏移秒数', 'sync_json': '可选，editorial-ops multicam-sync 输出 JSON 路径', 'switch_start': '可选，切至备机位的起始时间轴秒数', 'switch_end': '可选，切回主机位的结束时间轴秒数', 'camera_id': '可选，目标 camera_id'},
        example_inputs={'alt_camera_path': '<cam_b.mp4>', 'sync_offset_sec': 0.0, 'switch_start': 0.5, 'switch_end': 1.5},
        unique_change='把目标区间内画面无缝切换至同步备机位（volume=0）并保留主声持续锁定，绝不靠猜偏移对齐',
        baseline='整段停留单一机位，视角呆板或错失说话/倾听面',
        choice='锁定主声连贯不断，仅按实测同步偏移把指定区间画面切至同步机位',
        action='依据 sync_offset_sec 或 multicam-sync 回执换算备机位精确 source_in，仅切画面、锁死主声',
        alternative='若未做时间码/音频同步，必须先跑 editorial-ops multicam-sync 实测偏移后再切',
        anti_patterns=['绝不允许靠文件名相近假设两台机位天然同步', '切机位绝不能导致主声出现断音或双声回音'],
        verify=['核对切入区间备机位 source_in 严格遵守同步偏移且主音轨零中断/零重音'],
        fallback='若备机位焦点或口型不同步，立即撤回退回单机位主轨',
        scope_kind='clip', min_clips=1, fixed_total_duration=True,
    ),
    'comparison_cut': _r(
        'comparison_cut', '同尺度对比展示', 'information',
        goal='把前后或方案 A/B 两镜拉成相邻且同等停留时长，让观众直观看清真实差异',
        triggers=('comparison_cut', '对比展示', '前后对比剪辑', 'AB同尺度对比', '两版紧挨对比'),
        negation_terms=('对比展示', '不要对比', 'comparison_cut'),
        preconditions=['存在明确配对的 A/B 镜头（clip_a_index + clip_b_index 或成对 state_group），且两者在真实源余量下可统一可比时长'],
        allowed_inputs={'clip_a_index': '可选，对比前/A 镜索引', 'clip_b_index': '可选，对比后/B 镜索引', 'compare_sec': '可选，统一对比时长秒数（默认取两镜较短者）', 'end_index': '可选，窗口结束索引'},
        example_inputs={'clip_a_index': 0, 'clip_b_index': 2, 'compare_sec': 1.5},
        unique_change='将已配对的 A/B 两镜紧邻并排且统一为同等可比停留时长与一致 fit，不凭空贴包装标签',
        baseline='两版画面相隔较远或一长一短，观众难以对照真实变化',
        choice='把同主体的 A/B 两镜紧邻排布并统一可比停留时长，零多余装饰标签',
        action='将 clip_a 与 clip_b 相邻排布并把两者时长按整数帧统一到 compare_sec（不超过各自源长）',
        alternative='若需同屏左右同时看像素级差异，使用 practice-compare 生成对照审看片',
        anti_patterns=['严禁为凑对比凭空往成片里贴伪造文字标签', '已紧邻且等长时不作无效改动'],
        verify=['核对 A/B 两镜直接相邻且帧数严格相等、缩放适配方式一致'],
        fallback='若强行等长截断了其中一方的完整展示，恢复各自自然时长',
        scope_kind='window', min_clips=2, fixed_total_duration=False,
    ),
    'progressive_info': _r(
        'progressive_info', '信息递进排列', 'information',
        goal='按「提出问题 → 呈现证据 → 亮出结论」的清晰逻辑顺序排列，并给核心信息留足认读时间',
        triggers=('progressive_info', '信息递进', '先问题再证据后结论', '逻辑递进排列', '理顺讲解顺序'),
        negation_terms=('信息递进', '不要改讲解顺序', 'progressive_info'),
        preconditions=['窗口内各镜具备明确信息层级（editorial.role/info_weight 或显式 stage_map），避免跳步直接丢结论'],
        allowed_inputs={'end_index': '可选，窗口结束主轨索引', 'stage_map': '可选，{索引: question|evidence|demo|conclusion} 映射', 'min_read_sec': '可选，核心信息镜最低认读秒数（默认 1.8s）'},
        example_inputs={'end_index': 2, 'min_read_sec': 1.8},
        unique_change='按「问题/钩子 → 证据/演示 → 结论」重排窗口镜头，并在有真实源尾时保障核心信息镜达到最低认读时长',
        baseline='先甩结论再补前提，或重要证据一闪而过读不完',
        choice='理顺「问题 → 证据 → 结论」递进顺序并给核心证据留足认读停留，零花字包装',
        action='依据 editorial.role/info_weight 或 stage_map 排序，并在真实源尾允许时保障高信息镜时长 >= min_read_sec',
        alternative='若要反向做悬念钩子先亮惊人结果，改用倒叙先果后因（result_first）',
        anti_patterns=['不得在无真实源尾时硬延静止帧凑认读时长', '不要把带连续台词的整句强行拆乱'],
        verify=['核对排序严格按问题→证据→结论推进且高信息镜停留达标', '观片确认观众能一次读懂核心论点'],
        fallback='若原顺序本身承担口播语流因果，保留原序改用 B-roll 补足证据',
        scope_kind='window', min_clips=2, fixed_total_duration=False,
    ),
    'prune_redundancy': _r(
        'prune_redundancy', '冗余删减', 'information',
        goal='果断剪掉无新信息的过场、重复垫镜或无效对白停顿，让每一秒都推进表达',
        triggers=('prune_redundancy', '冗余删减', '删掉多余过场', '去掉拖沓镜头', '精简废镜头', '压缩冗余'),
        negation_terms=('冗余删减', '不要删镜头', '保留全部镜头', 'prune_redundancy'),
        preconditions=['窗口内存在明确可删的低价值中间段（editorial.role=transit/prep、info_weight=low 或显式 remove_indices），且保留关键因果首尾不被删光'],
        allowed_inputs={'end_index': '可选，窗口结束主轨索引', 'remove_indices': '可选，明确标记删除的中间镜索引列表'},
        example_inputs={'end_index': 3},
        unique_change='安全剔除已证实的低信息中间冗余镜并前移后段，完整保住核心因果与高信息镜头（对白气口精简见 clean_dialogue_trim）',
        baseline='保留所有准备、过场与重复画面，拖慢整片推进',
        choice='只删有依据的低信息冗余段并保留首尾因果骨架，零特效；若是对白停顿精简则走实测静音裁切（clean_dialogue_trim）',
        action='删除标为 transit/prep/low 或显式 remove_indices 的非首尾冗余镜，核实不误伤高信息与独立对白',
        alternative='若镜头本身承担情绪缓冲不可删，保留并改用情绪留白（emotional_space）',
        anti_patterns=['严禁把所有镜头删空或误删高信息/反应锚点', '不能把刻意沉默停顿当冗余一刀切'],
        verify=['核对被删项确属低信息过渡、剩余片段总数减少且相邻帧衔接干净无断音'],
        fallback='若删完后动作因果跳变看不懂，放回必要的衔接镜',
        scope_kind='window', min_clips=3, fixed_total_duration=False,
        specialized_variants=('clean_dialogue_trim',),
    ),
}

# Specialized dialogue-silence entry under prune_redundancy (keeps legacy intent name & baseline behavior intact)
SPECIALIZED_VARIANTS: dict[str, dict[str, Any]] = {
    'clean_dialogue_trim': {
        'intent': 'clean_dialogue_trim',
        'fc_recipe': 'clean_dialogue_trim',
        'parent_fc_recipe': 'prune_redundancy',
        'name_zh': '对白气口与冗余停顿精简',
        'family': 'information',
        'family_zh': FC_FAMILY_META['information']['title_zh'],
        'guide': FC_GUIDE,
        'anchor': 'information',
        'goal': '保持访谈朴实可信，只去掉实测无效长停顿并完整保住自然换气与原声',
        'triggers': ('clean_dialogue_trim', '剪掉停顿', '去掉多余停顿', '去气口', '访谈去停顿'),
        'negation_terms': ('不要剪停顿', '保留停顿', '不要去气口', 'clean_dialogue_trim'),
        'preconditions': ['目标视频具备真实音频流且 FFmpeg silencedetect 实测检出可安全裁剪的句中长静音（两侧各留 0.08–0.18s 自然换气）'],
        'allowed_inputs': {
            'threshold_db': '可选，静音判定阈值 dB（默认 -35.0）',
            'min_silence_sec': '可选，最短可删静音秒数（默认 0.45s）',
            'pad_sec': '可选，句首句尾自然呼吸留白秒数（默认 0.12s，范围 0.06..0.25）',
        },
        'example_inputs': {'threshold_db': -35.0, 'min_silence_sec': 0.45, 'pad_sec': 0.12},
        'unique_change': '依据 FFmpeg silencedetect 实测语流区间同步剪短音画以剔除句中无效长静音，保留段原声不变并双侧留足自然呼吸气口，零特效',
        'baseline': '不删气口整段直出，零特效',
        'choice': '只剪掉实测明显无效停顿（同步剪短音画、保留段原声不变且双侧留自然换气），零视觉特效',
        'action': '对目标片段实测静音边界（detect_speech_ffmpeg），同步裁剪超阈值句中死停顿并双侧各留 0.08–0.18s 自然换气、保留段原声不变，不加滤镜/转场/花字/配乐',
        'alternative': '若删停顿处跳切明显，优先用同机位微调景别或已有相关空镜（broll_evidence）掩护，不加转场特效',
        'anti_patterns': ['严禁仅因“保留原声/不做特效”就擅自删减没有明确要剪的停顿', '严禁吞掉字头字尾或把戏剧沉默当废静音删掉'],
        'verify': ['核对新拆分片段源区间避开句中死静音、两侧留足换气余量且原声零特效', '核对 audit 中 dialogue_boundary_qc 与 audio_qc，确保不吞字'],
        'fallback': '无合适掩护镜且跳切突兀时宁可保留原停顿也不硬加特效',
        'scope_kind': 'clip',
        'mode': 'audiovisual',
        'min_clips': 1,
        'fixed_total_duration': False,
    },
}

assert len(FC_FAMILIES) == 6
assert len(FC_RECIPES) == 36
assert all(sum(1 for r in FC_RECIPES.values() if r['family'] == f) == 6 for f in FC_FAMILIES)


def get_fc_recipe(intent: str | None) -> dict[str, Any] | None:
    key = str(intent or '').strip().lower()
    if key in FC_RECIPES:
        return dict(FC_RECIPES[key])
    if key in SPECIALIZED_VARIANTS:
        return dict(SPECIALIZED_VARIANTS[key])
    return None


def is_fc_intent(intent: str | None) -> bool:
    key = str(intent or '').strip().lower()
    return key in FC_RECIPES or key in SPECIALIZED_VARIANTS


def list_fc_recipes(family: str | None = None) -> list[dict[str, Any]]:
    if family is not None:
        fam = str(family).strip().lower()
        if fam not in FC_FAMILY_META:
            raise ValueError(f'Unknown FC editorial family {family!r}; choose from {", ".join(FC_FAMILIES)}')
        keys = [k for k, v in FC_RECIPES.items() if v['family'] == fam]
    else:
        keys = list(FC_RECIPES.keys())

    out: list[dict[str, Any]] = []
    for k in keys:
        rec = FC_RECIPES[k]
        out.append({
            'intent': rec['intent'],
            'fc_recipe': rec['fc_recipe'],
            'name_zh': rec['name_zh'],
            'family': rec['family'],
            'family_zh': rec['family_zh'],
            'goal': rec['goal'],
            'preconditions': list(rec['preconditions']),
            'allowed_inputs': dict(rec['allowed_inputs']),
            'example_inputs': dict(rec['example_inputs']),
            'unique_change': rec['unique_change'],
            'baseline': rec['baseline'],
            'anti_patterns': list(rec['anti_patterns']),
            'verify': list(rec['verify']),
            'fallback': rec['fallback'],
            'scope_kind': rec['scope_kind'],
            'mode': rec['mode'],
            'min_clips': rec['min_clips'],
            'fixed_total_duration': rec['fixed_total_duration'],
            'guide': f"{rec['guide']}#{rec['anchor']}",
            **(
                {'specialized_variants': list(rec['specialized_variants'])}
                if rec.get('specialized_variants') else {}
            ),
        })
    return out


def format_fc_recipe_match(rec: dict[str, Any]) -> dict[str, Any]:
    """Canonical compact payload for a matched FC recipe across search_knowledge and routing."""
    return {
        'fc_recipe': rec['fc_recipe'],
        'intent': rec['intent'],
        'name_zh': rec['name_zh'],
        'family': rec['family'],
        'family_zh': rec['family_zh'],
        'goal': rec['goal'],
        'guide': f"{rec['guide']}#{rec['anchor']}",
        'mode': rec['mode'],
        'allowed_inputs': dict(rec['allowed_inputs']),
        'fallback': rec['fallback'],
    }


def explicit_fc_mentions(text: str) -> set[str]:
    """Return FC intents explicitly named by ID, formal method name, or '必须用/指定用/就用 + method' (never broad daily phrasing)."""
    pos_spans, neg_spans = _bindings.split_clause_polarity(text)
    if not pos_spans:
        return set()
    pool = list(FC_RECIPES.values()) + list(SPECIALIZED_VARIANTS.values())
    out: set[str] = set()
    import re as _re
    force_re = _re.compile(r'(?:必须用|指定用|强制用|就用|还是要用|改用|明确用)')
    for rec in pool:
        key = rec['intent']
        triggers = tuple(rec.get('triggers') or ())
        neg_terms = tuple(rec.get('negation_terms') or ()) + triggers
        if neg_spans and any(_bindings.recipe_term_matches(term, span) for span in neg_spans for term in neg_terms):
            continue
        # Canonical explicit names: exact recipe ID, full name_zh, short primary name before '（', or first formal Chinese term
        short_zh = str(rec['name_zh']).split('（', 1)[0].strip()
        formal_terms = tuple(dict.fromkeys([
            key,
            rec['name_zh'],
            short_zh,
            *(t for t in triggers[:2] if len(t) >= 2),
        ]))
        matched_formal = any(_bindings.recipe_term_matches(term, span) for span in pos_spans for term in formal_terms)
        matched_forced = any(
            force_re.search(span) and any(_bindings.recipe_term_matches(term, span) for term in triggers)
            for span in pos_spans
        )
        if matched_formal or matched_forced:
            out.add(key)
    return out


def match_fc_recipes(text: str, *, limit: int = 6) -> tuple[list[dict[str, Any]], set[str]]:
    """Clause-aware lightweight matching for FC editorial recipes (returns compact metadata + negated IDs)."""
    pos_spans, neg_spans = _bindings.split_clause_polarity(text)
    if not pos_spans and not neg_spans:
        return [], set()

    matched: list[dict[str, Any]] = []
    negated: set[str] = set()
    pool = list(FC_RECIPES.values()) + list(SPECIALIZED_VARIANTS.values())

    for rec in pool:
        key = rec['intent']
        triggers = tuple(rec.get('triggers') or ())
        neg_terms = tuple(rec.get('negation_terms') or ()) + triggers
        is_neg = bool(
            neg_spans
            and any(_bindings.recipe_term_matches(term, span) for span in neg_spans for term in neg_terms)
        )
        if is_neg:
            negated.add(key)
            continue
        is_pos = bool(
            pos_spans
            and any(_bindings.recipe_term_matches(term, span) for span in pos_spans for term in triggers)
        )
        if is_pos:
            matched.append(format_fc_recipe_match(rec))
            if len(matched) >= limit:
                break

    return matched, negated


def catalog_payload(family: str | None = None) -> dict[str, Any]:
    items = list_fc_recipes(family=family)
    return {
        'status': 'ok',
        'action': 'list-fc-recipes',
        'family_filter': family,
        'count': len(items),
        'families': [
            {
                'id': fid,
                'title_zh': FC_FAMILY_META[fid]['title_zh'],
                'question': FC_FAMILY_META[fid]['question'],
                'count': sum(1 for r in items if r['family'] == fid),
            }
            for fid in FC_FAMILIES
            if family is None or fid == family
        ],
        'murch_review_questions': [dict(q) for q in MURCH_SIX_QUESTIONS],
        'emotional_reframe_guide': [
            {
                'mood': p['mood'],
                'label_zh': p['label_zh'],
                'fc_recipes': list(p['fc_recipes']),
                'how': p['how'],
            }
            for p in EMOTIONAL_REFRAME_PATTERNS
        ],
        'recipes': items,
    }
