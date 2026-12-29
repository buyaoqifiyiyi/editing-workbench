"""Pure-data EffectCraft AE-derived motion recipe bindings and clause-aware query matching.

Intentionally dependency-free (stdlib only) so importing it from ``openedit_engine.api``
never loads ``runtime_core``, ``overlay_recipes``, ``ec_motion_recipes``, or renderers.
"""
from __future__ import annotations

import re
from typing import Any, Sequence
import unicodedata

_CLAUSE_SPLIT_RE = re.compile(r'[，,。；;！？!?\r\n]+')

# Compact spaces strictly between CJK and ASCII tokens so "3D 文字拖尾" == "3d文字拖尾"
# and "RGB 描边拖尾" == "rgb描边拖尾" while keeping ASCII word boundaries intact.
_CJK_TO_ASCII_SPACE_RE = re.compile(r'(?<=[\u3400-\u9fff])\s+(?=[a-z0-9])')
_ASCII_TO_CJK_SPACE_RE = re.compile(r'(?<=[a-z0-9])\s+(?=[\u3400-\u9fff])')
_MULTI_SPACE_RE = re.compile(r'\s+')
_ASCII_START_RE = re.compile(r'^[a-z0-9]')
_ASCII_END_RE = re.compile(r'[a-z0-9]$')

# Combined scanner for clause-level negation and positive pivot markers.
# Order matters: longer cues and "instead of" (negation) must precede shorter cues like "instead" (pivot).
_NEG_OR_PIVOT_RE = re.compile(
    r"(?P<neg>"
    r"不要用|不要加|不需要|不要|别再用|别用|别加|禁用|禁止使用|禁止|"
    r"不采用|不使用|不用|不加|去掉|去除|移除|删掉|删除|避免使用|避免|无需使用|无需|排除|取消|不含|"
    r"(?<![a-z0-9_-])(?:instead\s+of|do\s+not\s+use|don['’]t\s+use|do\s+not\s+add|don['’]t\s+add|"
    r"do\s+not|don['’]t|without|avoid|excluding|exclude|disable|remove|skip|no|not)(?![a-z0-9_-])"
    r")|"
    r"(?P<pivot>"
    r"只要保留|只保留|只需要|只要|只用|改为使用|改用|改为|换成|换用|转用|"
    r"而是用|而是|但是要|但要保留|但要|但保留|"
    r"(?<![a-z0-9_-])(?:instead|only\s+use|only\s+keep|use\s+only|only|switch\s+to|prefer)(?![a-z0-9_-])"
    r")",
    re.IGNORECASE,
)


def normalize_recipe_text(text: str) -> str:
    """Normalize text via NFKC + casefold and collapse whitespace."""
    norm = unicodedata.normalize('NFKC', str(text or '')).casefold()
    return _MULTI_SPACE_RE.sub(' ', norm).strip()


def compact_cjk_ascii_spaces(norm_text: str) -> str:
    """Remove spaces strictly between CJK and ASCII alphanumerics while keeping ASCII word gaps."""
    s = _CJK_TO_ASCII_SPACE_RE.sub('', norm_text)
    return _ASCII_TO_CJK_SPACE_RE.sub('', s)


def recipe_term_matches(term: str, compact_norm_text: str) -> bool:
    """Match a trigger or negation term against normalized + CJK/ASCII-compacted text."""
    if not term or not compact_norm_text:
        return False
    term_compact = compact_cjk_ascii_spaces(normalize_recipe_text(term))
    if not term_compact:
        return False
    has_ascii_start = bool(_ASCII_START_RE.search(term_compact))
    has_ascii_end = bool(_ASCII_END_RE.search(term_compact))
    if not has_ascii_start and not has_ascii_end:
        return term_compact in compact_norm_text
    pattern = re.escape(term_compact)
    if has_ascii_start:
        pattern = r'(?<![a-z0-9_-])' + pattern
    if has_ascii_end:
        pattern = pattern + r'(?![a-z0-9_-])'
    return re.search(pattern, compact_norm_text) is not None


def split_clause_polarity(text: str) -> tuple[list[str], list[str]]:
    """Split text into (positive_spans, negated_spans) with clause-level negation and pivot termination.

    Examples:
    - "不要黑白闪，只要定格残影拖尾" -> pos=['定格残影拖尾'], neg=['黑白闪']
    - "黑白闪冲击帧接定格残影拖尾" -> pos=['黑白闪冲击帧接定格残影拖尾'], neg=[]
    - "不要文字拖尾，不用卡通转场" -> pos=[], neg=['文字拖尾', '卡通转场']
    - "不要黑白闪改用定格残影拖尾" -> pos=['定格残影拖尾'], neg=['黑白闪']
    """
    norm = normalize_recipe_text(text)
    if not norm:
        return [], []
    positive_spans: list[str] = []
    negated_spans: list[str] = []

    for raw_clause in _CLAUSE_SPLIT_RE.split(norm):
        clause = raw_clause.strip()
        if not clause:
            continue
        markers = list(_NEG_OR_PIVOT_RE.finditer(clause))
        if not markers:
            positive_spans.append(compact_cjk_ascii_spaces(clause))
            continue

        mode = 'pos'
        cursor = 0
        for idx, m in enumerate(markers):
            pre = clause[cursor:m.start()].strip()
            kind = m.lastgroup
            if kind == 'neg':
                next_start = markers[idx + 1].start() if idx + 1 < len(markers) else len(clause)
                post_until_next = clause[m.end():next_start].strip()
                if pre:
                    # Postfix negation like "黑白闪不要" / "把黑白闪去掉" negates the preceding short target.
                    if not post_until_next and mode == 'pos':
                        negated_spans.append(compact_cjk_ascii_spaces(pre))
                    elif mode == 'neg':
                        negated_spans.append(compact_cjk_ascii_spaces(pre))
                    else:
                        positive_spans.append(compact_cjk_ascii_spaces(pre))
                mode = 'neg'
            else:
                # Pivot back to positive unless it sits immediately after a negation cue with no target
                # between them (e.g. "不要改用黑白闪").
                if mode == 'neg' and not pre:
                    cursor = m.end()
                    continue
                if pre:
                    if mode == 'neg':
                        negated_spans.append(compact_cjk_ascii_spaces(pre))
                    else:
                        positive_spans.append(compact_cjk_ascii_spaces(pre))
                mode = 'pos'
            cursor = m.end()

        tail = clause[cursor:].strip()
        if tail:
            if mode == 'neg':
                negated_spans.append(compact_cjk_ascii_spaces(tail))
            else:
                positive_spans.append(compact_cjk_ascii_spaces(tail))

    return positive_spans, negated_spans


def match_recipe_bindings(
    text: str,
    bindings: Sequence[dict[str, Any]],
) -> tuple[list[dict[str, Any]], set[str]]:
    """Return ``(matched_bindings, negated_recipe_names)`` for a query or full brief."""
    positive_spans, negated_spans = split_clause_polarity(text)
    if not positive_spans and not negated_spans:
        return [], set()

    matched: list[dict[str, Any]] = []
    negated_recipes: set[str] = set()

    for binding in bindings:
        rname = str(binding.get('recipe') or '')
        triggers = tuple(binding.get('triggers') or ())
        neg_terms = tuple(binding.get('negation_terms') or ()) + triggers

        is_negated = bool(
            negated_spans
            and any(
                recipe_term_matches(term, span)
                for span in negated_spans
                for term in neg_terms
            )
        )
        if is_negated:
            if rname:
                negated_recipes.add(rname)
            continue

        is_positive = bool(
            positive_spans
            and any(
                recipe_term_matches(trigger, span)
                for span in positive_spans
                for trigger in triggers
            )
        )
        if is_positive:
            matched.append(binding)

    return matched, negated_recipes


# Single pure-data source of truth for the 12 AE-derived EffectCraft motion recipes
# (7 native_equivalent + 5 approximation).
EC_MOTION_RECIPE_BINDINGS: tuple[dict[str, Any], ...] = (
    {
        'recipe': 'perspective_text_echo',
        'status': 'executable',
        'source_fidelity': 'native_equivalent',
        'source_slug': 'ae-text-trail',
        'guide': 'reference/ec-ae-vfx-catalog',
        'guides': ('reference/ec-ae-vfx-catalog', 'reference/recipes', 'reference/ae-motion-craft'),
        'triggers': (
            'perspective_text_echo', 'ae-text-trail',
            '3d文字拖尾', '3d 文字拖尾', '文字拖尾', '文字透视拖尾', '立体文字拖尾',
            'echo拖尾', '残影文字', 'text trail',
        ),
        'negation_terms': ('perspective_text_echo', 'ae-text-trail', '3d文字拖尾', '文字拖尾', 'echo拖尾'),
        'key_param_names': ('text', 'fill_color', 'stroke_color', 'stroke_width', 'echoes', 'focal_preset', 'vanishing_offset_x'),
        'verification': (
            'openedit render-overlay --spec <overlay.json> --out <dir> --no-cache',
            '确认 EC ec.time.echo 使用 echoOperator=5 (Composite In Front) 且近景实字遮挡远处残影',
        ),
        'limitations': 'EC 0.27.0 原生等价实现；必须将 3D 文字与广角相机（默认 24mm，支持 15–50mm）预合成后再挂 Echo，首帧无历史帧，应在推进中后段验收。',
        'overlay_template': {
            'name': 'text_echo_trail', 'track': 'overlay', 'start': 0.0, 'duration': 2.5,
            'recipe': 'perspective_text_echo',
            'params': {'text': '破界', 'stroke_color': '#3B82F6', 'echoes': 6, 'focal_preset': '24mm'},
        },
    },
    {
        'recipe': 'ink_impact_flash',
        'status': 'executable',
        'source_fidelity': 'native_equivalent',
        'source_slug': 'ae-bw-impact-flash',
        'guide': 'reference/ec-ae-vfx-catalog',
        'guides': ('reference/ec-ae-vfx-catalog', 'reference/recipes', 'reference/ae-motion-craft'),
        'triggers': (
            'ink_impact_flash', 'ae-bw-impact-flash',
            '黑白闪', '黑白闪冲击帧', '横向拉丝笔触', '黑白冲击帧', '拉丝笔触', '漫画冲击帧', 'impact flash',
        ),
        'negation_terms': ('ink_impact_flash', 'ae-bw-impact-flash', '黑白闪', '黑白闪冲击帧', '黑白冲击帧', '横向拉丝'),
        'key_param_names': ('clip', 'blend_original', 'threshold', 'extract_white', 'streak_px', 'impact_time', 'streak_band', 'invert_peak'),
        'verification': (
            'openedit render-overlay --spec <overlay.json> --out <dir> --no-cache',
            '对比 streak_px>0 与 streak_px=0 的横向拉丝差异，核实底层保留灰阶且垂直零碎裂',
        ),
        'limitations': 'EC 0.27.0 原生等价实现；底层保留灰阶层次、上层按 streak_band 局域横向拉丝，复杂暗背景人物若需全轮廓分离请先 matting。',
        'overlay_template': {
            'name': 'bw_impact_flash', 'track': 'overlay', 'start': 0.0, 'duration': 1.5,
            'recipe': 'ink_impact_flash',
            'params': {
                'clip': '<local-clip-or-image>',
                'blend_original': 38.0,
                'streak_px': 76.0,
                'streak_band': 'center',
                'invert_peak': True,
            },
        },
    },
    {
        'recipe': 'ribbed_glass_refraction',
        'status': 'executable',
        'source_fidelity': 'native_equivalent',
        'source_slug': 'ae-glass-slice-effect',
        'guide': 'reference/ec-ae-vfx-catalog',
        'guides': ('reference/ec-ae-vfx-catalog', 'reference/recipes', 'reference/ae-motion-craft'),
        'triggers': (
            'ribbed_glass_refraction', 'ae-glass-slice-effect',
            '长虹玻璃', '长虹玻璃切片', '玻璃切片', '条纹玻璃墙', '竖条玻璃折射',
            'cc blobbylize玻璃', 'cc blobbylize长虹玻璃', 'ribbed glass',
        ),
        'negation_terms': ('ribbed_glass_refraction', 'ae-glass-slice-effect', '长虹玻璃', '玻璃切片', '条纹玻璃'),
        'key_param_names': ('clip', 'flutes', 'softness', 'cut_away', 'jitter_amount', 'jitter_speed', 'sheen_opacity', 'refraction_enabled'),
        'verification': (
            'openedit render-overlay --spec <overlay.json> --out <dir> --no-cache',
            '对比 refraction_enabled=true/false 纹理折痕偏移及不同帧条纹动态错位，确认无透明黑洞',
        ),
        'limitations': 'EC 0.27.0 原生等价实现；以 ec.distort.cctiler 替代 4000px 上限的 ccrepetile，隐藏驱动预合成垫暗底且主体下方保留同构图原片垫层防穿洞，另有 shader-fx glass_refraction 可作 GPU 对照。',
        'overlay_template': {
            'name': 'ribbed_glass', 'track': 'overlay', 'start': 0.0, 'duration': 2.0,
            'recipe': 'ribbed_glass_refraction',
            'params': {
                'clip': '<local-clip-or-image>',
                'flutes': 16,
                'softness': 24.0,
                'cut_away': 0.2,
                'jitter_amount': 0.85,
                'jitter_speed': 1.6,
                'sheen_opacity': 18.0,
            },
        },
    },
    {
        'recipe': 'cartoon_bar_wipe',
        'status': 'executable',
        'source_fidelity': 'native_equivalent',
        'source_slug': 'ae-cartoon-transition',
        'guide': 'reference/ec-ae-vfx-catalog',
        'guides': ('reference/ec-ae-vfx-catalog', 'reference/recipes', 'reference/ae-motion-craft'),
        'triggers': (
            'cartoon_bar_wipe', 'ae-cartoon-transition',
            '卡通转场', '多条卡通转场', '渐进式多条卡通转场', '卡通横条转场', '多条色带转场', '卡片擦除转场', 'card wipe转场',
        ),
        'negation_terms': ('cartoon_bar_wipe', 'ae-cartoon-transition', '卡通转场', '多条卡通转场', '卡通横条转场', '卡片擦除'),
        'key_param_names': ('colors', 'rows', 'stagger_frames', 'stretch_x', 'peak_hold'),
        'verification': (
            'openedit render-overlay --spec <overlay.json> --out <dir> --no-cache',
            '核验首尾帧全透明、中点切点帧全遮挡无漏底、单列 7 行垂直渐变自上向下 3 层色带错帧推进',
        ),
        'limitations': 'EC 0.27.0 原生等价实现；纯程序化透明转场叠层，不需输入底片，支持自定义 1..4 色板与 3..24 行。',
        'overlay_template': {
            'name': 'cartoon_wipe', 'track': 'overlay', 'start': 0.0, 'duration': 1.2,
            'recipe': 'cartoon_bar_wipe',
            'params': {'colors': ['#FFFFFF', '#FF7373', '#6D90EE'], 'rows': 7, 'stagger_frames': 3, 'stretch_x': 106.0},
        },
    },
    {
        'recipe': 'cutout_jitter_outline',
        'status': 'executable',
        'source_fidelity': 'native_equivalent',
        'source_slug': 'ae-cartoon-card-character',
        'guide': 'reference/ec-ae-vfx-catalog',
        'guides': ('reference/ec-ae-vfx-catalog', 'reference/recipes', 'reference/ae-motion-craft'),
        'triggers': (
            'cutout_jitter_outline', 'ae-cartoon-card-character',
            '卡通立绘白边抽帧', '白边抽帧', '抽帧白边', '卡通立绘白边', '贴纸白边', '抖动白边', '卡通卡片人物',
        ),
        'negation_terms': ('cutout_jitter_outline', 'ae-cartoon-card-character', '白边抽帧', '抽帧白边', '抖动白边', '贴纸白边'),
        'key_param_names': ('foreground', 'outline_color', 'outline_px', 'jitter_fps', 'roughen_border', 'roughen_scale', 'shadow_offset'),
        'verification': (
            'openedit render-overlay --spec <overlay.json> --out <dir> --no-cache',
            '核验同拍内静态零漂移、跨拍边缘锐利跳变、外部透明通道干净无白底',
        ),
        'limitations': 'EC 0.27.0 原生等价实现；输入 foreground 必须带透明 Alpha 通道，且 EC simplechoker 扩张上限为 100px。',
        'overlay_template': {
            'name': 'jitter_outline', 'track': 'overlay', 'start': 0.0, 'duration': 2.0,
            'recipe': 'cutout_jitter_outline',
            'params': {'foreground': '<local-rgba-cutout>', 'outline_color': '#FFFFFF', 'outline_px': 28.0, 'jitter_fps': 5.0},
        },
    },
    {
        'recipe': 'freeze_pose_trail',
        'status': 'executable',
        'source_fidelity': 'approximation',
        'source_slug': 'ae-time-freeze-trail',
        'guide': 'reference/ec-ae-vfx-catalog',
        'guides': ('reference/ec-ae-vfx-catalog', 'reference/recipes', 'reference/ae-motion-craft'),
        'triggers': (
            'freeze_pose_trail', 'ae-time-freeze-trail',
            '定格残影', '定格残影拖尾', '时间静止拖尾', '时间静止残影', '时间静止分身', '时间静止特效',
            '姿态定格分身', '姿态冻结拖尾', 'time freeze trail',
        ),
        'negation_terms': ('freeze_pose_trail', 'ae-time-freeze-trail', '定格残影', '时间静止拖尾', '时间静止残影', '姿态定格'),
        'key_param_names': ('foreground', 'snapshots', 'start_time', 'end_time', 'trail_opacity', 'fade_out', 'tint_color', 'live_hero'),
        'verification': (
            'openedit render-overlay --spec <overlay.json> --out <dir> --no-cache',
            '核验各历史采样姿态与位置永久静止定格，与活体前景分离（区别于延时平移 ghost_clone_echo）',
        ),
        'limitations': '对 AE Trapcode Particular 方案的纯开源 EC 近似（source_fidelity=approximation）：用 EC layer.freezeFrame 精确锁死各时刻快照，强要求带透明 Alpha 的动态前景视频，不适合 90° 侧视环绕。',
        'overlay_template': {
            'name': 'freeze_trail', 'track': 'overlay', 'start': 0.0, 'duration': 2.5,
            'recipe': 'freeze_pose_trail',
            'params': {'foreground': '<local-rgba-moving-video-prores4444>', 'snapshots': 6, 'live_hero': True},
        },
    },
    {
        'recipe': 'anime_flame',
        'status': 'executable',
        'source_fidelity': 'native_equivalent',
        'source_slug': 'ae-anime-fire',
        'guide': 'reference/ec-ae-vfx-catalog',
        'guides': ('reference/ec-ae-vfx-catalog', 'reference/recipes', 'reference/ae-motion-craft'),
        'triggers': (
            'anime_flame', 'ae-anime-fire',
            '赛璐璐动漫火焰', '动漫火焰', '赛璐璐火焰', '二次元火焰', '魔法火焰', '卡通火焰',
        ),
        'negation_terms': ('anime_flame', 'ae-anime-fire', '动漫火焰', '赛璐璐火焰', '赛璐璐动漫火焰'),
        'key_param_names': ('core_color', 'mid_color', 'rim_color', 'flow_speed', 'stagger_frames', 'glow_intensity', 'scale'),
        'verification': (
            'openedit render-overlay --spec <overlay.json> --out <dir> --no-cache',
            '核验透明画布、三火舌轮廓向上翻卷、分形阈值边沿调制与四层色带+亮核硬边层次',
        ),
        'limitations': 'EC 0.27.0 原生等价实现；以克制原生 Glow 替代 Deep Glow 保持透明底纯净无灰雾。',
        'overlay_template': {
            'name': 'cel_flame', 'track': 'overlay', 'start': 0.0, 'duration': 2.5,
            'recipe': 'anime_flame',
            'params': {'core_color': '#0F7353', 'mid_color': '#525252', 'rim_color': '#FEC955', 'flow_speed': 1.0},
        },
    },
    {
        'recipe': 'rgb_card_flip',
        'status': 'executable',
        'source_fidelity': 'native_equivalent',
        'source_slug': 'ae-text-flip-anim',
        'guide': 'reference/ec-ae-vfx-catalog',
        'guides': ('reference/ec-ae-vfx-catalog', 'reference/recipes', 'reference/ae-motion-craft'),
        'triggers': (
            'rgb_card_flip', 'ae-text-flip-anim',
            '文字翻转', '文字卡片翻转', 'rgb描边拖尾', 'rgb 描边拖尾', '翻牌文字', '卡片翻转标题',
        ),
        'negation_terms': ('rgb_card_flip', 'ae-text-flip-anim', '文字翻转', '文字卡片翻转', 'rgb描边拖尾'),
        'key_param_names': ('text', 'back_text', 'front_colors', 'back_colors', 'rows', 'columns', 'stagger_frames', 'stroke_px'),
        'verification': (
            'openedit render-overlay --spec <overlay.json> --out <dir> --no-cache',
            '核验中段大卡片 X 轴同向错时翻转（cardScale=1）+红绿蓝原生描边按图层局部时间错帧拖尾并收净、落定后干净收敛为清晰背面主字',
        ),
        'limitations': 'EC 0.27.0 原生等价实现；基于 Card Wipe 噪波驱动 X 轴同向翻牌（cardScale=1）与原生 layerStyles/stroke 局部时基收尾描边，非简单 RGB 横移色差。',
        'overlay_template': {
            'name': 'card_flip_title', 'track': 'overlay', 'start': 0.0, 'duration': 2.2,
            'recipe': 'rgb_card_flip',
            'params': {'text': '开场', 'back_text': '破局', 'rows': 6, 'columns': 10},
        },
    },
    {
        'recipe': 'suspended_type_strings',
        'status': 'executable',
        'source_fidelity': 'approximation',
        'source_slug': 'ae-text-string-connect',
        'guide': 'reference/ec-ae-vfx-catalog',
        'guides': ('reference/ec-ae-vfx-catalog', 'reference/recipes', 'reference/ae-motion-craft'),
        'triggers': (
            'suspended_type_strings', 'ae-text-string-connect',
            '木偶吊线', '文字牵线', '吊线文字', '提线文字', '牵线落字', 'plexus文字',
        ),
        'negation_terms': ('suspended_type_strings', 'ae-text-string-connect', '木偶吊线', '文字牵线', '吊线文字'),
        'key_param_names': ('text', 'text_color', 'string_color', 'string_thickness', 'drop_px', 'swing_deg'),
        'verification': (
            'openedit render-overlay --spec <overlay.json> --out <dir> --no-cache',
            '核验顶锚点稳固、逐字同步落字且每根 EC Beam 牵线不断裂不发灰',
        ),
        'limitations': '对 Rowbyte Plexus 的纯开源 EC 近似（source_fidelity=approximation）：用同步关键帧 ec.generate.beam 在 2D 画面空间精确连线，最多 10 字，无真 3D 景深前后穿插。',
        'overlay_template': {
            'name': 'puppet_strings', 'track': 'overlay', 'start': 0.0, 'duration': 2.2,
            'recipe': 'suspended_type_strings',
            'params': {'text': '悬丝落字', 'drop_px': 220.0, 'swing_deg': 16.0},
        },
    },
    {
        'recipe': 'pixel_type_converge',
        'status': 'executable',
        'source_fidelity': 'approximation',
        'source_slug': 'ae-mc-text-converge',
        'guide': 'reference/ec-ae-vfx-catalog',
        'guides': ('reference/ec-ae-vfx-catalog', 'reference/recipes', 'reference/ae-motion-craft'),
        'triggers': (
            'pixel_type_converge', 'ae-mc-text-converge',
            '像素方块文字汇聚', '方块文字汇聚', '像素文字汇聚', 'mc文字汇聚', '像素汇字', '方块汇聚文字',
        ),
        'negation_terms': ('pixel_type_converge', 'ae-mc-text-converge', '像素方块文字汇聚', '像素文字汇聚', '方块文字汇聚', '像素汇字', '像素汇聚'),
        'key_param_names': ('text', 'text_color', 'glow_color', 'cols', 'rows', 'scatter_strength', 'wipe_angle'),
        'verification': (
            'openedit render-overlay --spec <overlay.json> --out <dir> --no-cache',
            '核验开头像素块 3D 分散、中段斜向羽化先后汇聚、结尾归零拼成清晰可辨字形',
        ),
        'limitations': '对 Trapcode Form 的纯开源 EC 近似（source_fidelity=approximation）：以块噪波+斜向黑遮罩线性擦除驱动 ec.sim.carddance 3D 像素片收敛，无 Form 分形涡流场。',
        'overlay_template': {
            'name': 'pixel_converge', 'track': 'overlay', 'start': 0.0, 'duration': 2.4,
            'recipe': 'pixel_type_converge',
            'params': {'text': '像素汇聚', 'cols': 56, 'rows': 28, 'wipe_angle': -48.0},
        },
    },
    {
        'recipe': 'radial_speed_tunnel',
        'status': 'executable',
        'source_fidelity': 'approximation',
        'source_slug': 'ae-glowing-speed-lines',
        'guide': 'reference/ec-ae-vfx-catalog',
        'guides': ('reference/ec-ae-vfx-catalog', 'reference/recipes', 'reference/ae-motion-craft'),
        'triggers': (
            'radial_speed_tunnel', 'ae-glowing-speed-lines',
            '流光速度线', '冲击波隧道', '速度线隧道', '穿梭速度线', '锥形速度线', '径向流光隧道',
        ),
        'negation_terms': ('radial_speed_tunnel', 'ae-glowing-speed-lines', '流光速度线', '冲击波隧道', '速度线隧道'),
        'key_param_names': ('line_color', 'accent_color', 'ring_color', 'rays', 'shockwaves', 'speed', 'center_clear_ratio'),
        'verification': (
            'openedit render-overlay --spec <overlay.json> --out <dir> --no-cache',
            '核验透明中心安全区、锥形速度线由内向外动态运动与等距冲击波环叠加无黑底',
        ),
        'limitations': '对双套 Trapcode Particular 的纯开源 EC 近似（source_fidelity=approximation）：以确定性圆周错时锥形光束与周期扩张环在透明画布叠加，不适合大偏心 3D 环绕相机。',
        'overlay_template': {
            'name': 'speed_tunnel', 'track': 'overlay', 'start': 0.0, 'duration': 2.0,
            'recipe': 'radial_speed_tunnel',
            'params': {'rays': 24, 'shockwaves': 4, 'speed': 1.0, 'center_clear_ratio': 0.22},
        },
    },
    {
        'recipe': 'twisted_ring_sculpture',
        'status': 'executable',
        'source_fidelity': 'approximation',
        'source_slug': 'ae-concept-line-motion',
        'guide': 'reference/ec-ae-vfx-catalog',
        'guides': ('reference/ec-ae-vfx-catalog', 'reference/recipes', 'reference/ae-motion-craft'),
        'triggers': (
            'twisted_ring_sculpture', 'ae-concept-line-motion',
            '概念线条', '3d流体雕塑', '3d 流体雕塑', '3d线条雕塑', '3d 线条雕塑',
            '线条流体雕塑', '立体线环雕塑', '扭转线环',
        ),
        'negation_terms': ('twisted_ring_sculpture', 'ae-concept-line-motion', '概念线条', '3d流体雕塑', '流体雕塑', '线条雕塑', '扭转线环'),
        'key_param_names': ('outer_color', 'inner_color', 'rings', 'twist_deg', 'stroke_px', 'camera_orbit_deg'),
        'verification': (
            'openedit render-overlay --spec <overlay.json> --out <dir> --no-cache',
            '核验内外双层真 3D 线环按线性次序均匀展开无扎堆，并随 35mm 相机环绕呈现空间透视',
        ),
        'limitations': '对 Element 3D 的纯开源 EC 近似（source_fidelity=approximation）：用真 three_d 描边椭圆阵列与 35mm 相机环绕实现立体丝带造型，无实体管状曲面受光（需实体受光请走 Blender）。',
        'overlay_template': {
            'name': 'ring_sculpture', 'track': 'overlay', 'start': 0.0, 'duration': 2.5,
            'recipe': 'twisted_ring_sculpture',
            'params': {'rings': 20, 'twist_deg': 135.0, 'camera_orbit_deg': 22.0},
        },
    },
)
