#!/usr/bin/env python3
"""Prompt-hygiene linter, cast-bible coverage check, and spatial/lighting continuity validator."""
import re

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
    r'(叉腰|握拳|攥缰绳|竖大拇指|十指紧扣|双手抱胸|hand\s+on\s+hip|human\s+hand|clenched\s+fist)',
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

# Attribute-bleeding risk: >=3 distinct subject roles stuffed into one unanchored flat prompt (ml-postech/ALE)
_MULTI_SUBJECT_ROLE_RE = re.compile(
    r'(蟹将军|蟹大将军|传令兵|小蟹兵|虾兵|大军|小兵|士兵|獭叔|娜娜|皮皮虾|主角|反派|将军|军师|副将|侍卫|'
    r'\bgeneral\b|\bmessenger\b|\bsoldiers\b|\bcrowd\b|\bhero\b|\bvillain\b)',
    re.IGNORECASE,
)
_ANCHOR_RE = re.compile(r'(\{\{Node\s+[^}]+\}\}|\{\{Image\s+\d+\}\}|Image\s+\d+|图[一二三123])', re.IGNORECASE)

_PERIOD_ERA_RE = re.compile(r'(ancient|three_kingdoms|dynasty|hanfu|medieval|1980s|1990s|古风|三国|怀旧)', re.IGNORECASE)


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
    if concrete_bans or neg_count >= 3:
        return [(
            'Pink-elephant prompt pollution warning: placing explicit negative bans in a single positive prompt '
            '(e.g. "严禁人脸/不要黑夜/no helmet") still activates those visual concepts; rewrite as affirmative visual '
            'carriers (e.g. 扁宽青灰蟹壳+双黑眼柄, 晴朗日光, 光洁无字画面) and anchor with isolated reference images.'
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


def lint_prompt(prompt, refs=None, *, is_video=False):
    """Run all prompt-hygiene linters in deterministic order."""
    _ = bool(is_video)
    warnings = []
    warnings.extend(lint_costume_period(prompt, refs))
    warnings.extend(lint_pink_elephant(prompt))
    warnings.extend(lint_attribute_bleeding(prompt, refs))
    warnings.extend(lint_crowd_and_motion(prompt, refs))
    return warnings


def validate_cast_and_blocking(cast_bible, shots):
    """Validate episodic cast reference coverage, same-scene tail-frame chaining, and spatial blocking."""
    errors = []
    warnings = []
    bible = dict(cast_bible or {})
    shot_list = list(shots or [])
    chars = {c.get('id'): c for c in (bible.get('characters') or []) if isinstance(c, dict) and c.get('id')}
    is_period = bool(_PERIOD_ERA_RE.search(str(bible.get('era') or '')))

    if is_period:
        for cid, char in chars.items():
            if not str(char.get('period_tailoring') or '').strip():
                warnings.append(f'Cast character "{cid}" in period series lacks period_tailoring specification.')

    for idx, shot in enumerate(shot_list):
        if not isinstance(shot, dict):
            errors.append(f'shot[{idx}] must be an object')
            continue
        sid = shot.get('id') or f'shot[{idx}]'
        shot_refs = list(shot.get('refs') or [])

        # 1. Cast & crowd reference coverage
        for cid in (shot.get('cast') or []):
            if cid not in chars:
                errors.append(f'{sid}: cast member "{cid}" is missing from cast_bible.characters')
                continue
            char = chars[cid]
            role = str(char.get('role') or 'supporting').lower()
            ref_path = str(char.get('ref_path') or '').strip()
            if role in ('lead', 'supporting', 'crowd') and not ref_path:
                errors.append(
                    f'{sid}: missing dedicated ref image (ref_path) for {role} "{cid}"; '
                    'never rely on text prompts alone for supporting or crowd appearance.'
                )
            elif ref_path and ref_path not in shot_refs:
                shot_refs.append(ref_path)

        # 2. Same-scene continuity & lighting check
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
                if not shot.get('start_frame_from') and not shot.get('tail_chain'):
                    errors.append(
                        f'{sid}: Same-scene continuation in "{cur_scene}" must chain from previous shot tail frame '
                        '(set start_frame_from or tail_chain=true).'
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
            for w in lint_prompt(prompt_text, refs=shot_refs, is_video=True):
                warnings.append(f'{sid}: {w}')

    return {
        'status': 'failed' if errors else 'passed',
        'errors': errors,
        'warnings': warnings,
        'characters_checked': len(chars),
        'shots_checked': len(shot_list),
    }
