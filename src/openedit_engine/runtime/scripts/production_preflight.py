"""Offline production preflight shared by workflow routing, storyboard lint, paper edit, and canvas spend gates."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path, PureWindowsPath
import re
from typing import Any


BOARD_META_FIELDS = (
    'production_scope',
    'active_shot_allowlist',
    'director_intent',
    'target_duration_sec',
    'reserved_sec',
)
STORY_FINGERPRINT_FIELDS = (
    'id',
    'scene_id',
    'dialogue',
    'vo',
    'required_speech',
    'script',
    'action',
    'act',
    'narrative_beat',
    'beat_change',
    'subject',
    'trigger',
    'end_state',
    'cut_motivation',
    'prompt',
)
VALID_SCOPES = ('new_film', 'major_reshoot', 'local_edit')
MAX_RECEIPT_BYTES = 1024 * 1024

_SILENT_RE = re.compile(
    r'^(?:无(?:台词|旁白|对白|口播|人声)?|纯(?:音乐|环境音|画面|配乐)|静默|静音|none|silent|no\s+dialogue|n/a)[。.!！\s]*$',
    re.IGNORECASE,
)
_PAREN_STAGE_RE = re.compile(r'[（(【\[][^）)】\]]{1,80}[）)】\]]')
_QUOTED_SPEECH_RE = re.compile(r'“[^”]*”|「[^」]*」|『[^』]*』|"[^"]*"')
_DURATION_NUM = r'(\d{1,5}(?:\.\d+)?)'
_TARGET_EXPLICIT_ZH_RE = re.compile(
    r'(?:精剪为|剪成|成片(?:时长)?|交付(?:时长)?|目标(?:片长|时长)?|成片目标|总时长|片长)\s*(?:为|约|是|控制在|：|:)?\s*'
    + _DURATION_NUM + r'\s*(?:秒|s\b)',
    re.IGNORECASE,
)
_TARGET_FILM_ZH_RE = re.compile(
    _DURATION_NUM + r'\s*(?:秒|s\b)\s*(?:的)?(?:左右)?(?:广告|宣传片|成片|短片|视频|审看版|主片|片子|TVC)',
    re.IGNORECASE,
)
_TARGET_EN_RE = re.compile(
    r'(?:(?:target|final|delivery)\s*(?:duration|length|cut)?\s*[:=]?\s*' + _DURATION_NUM + r'\s*(?:s|sec|seconds)\b'
    r'|' + _DURATION_NUM + r'\s*(?:s|sec|seconds)\s*(?:commercial|ad|spot|film|video|cut)\b)',
    re.IGNORECASE,
)
_RESERVED_ZH_RE = re.compile(
    r'(?:片尾名片|片尾卡|片尾落版|片尾|非对白预留|无台词预留|留白)\s*(?:预留|留|停留|约|为|：|:)?\s*'
    + _DURATION_NUM + r'\s*(?:秒|s\b)',
    re.IGNORECASE,
)
_RESERVED_EN_RE = re.compile(
    r'(?:end\s*card|endcard|outro|non[- ]dialogue\s*reserve)\s*(?:of|for|:|=)?\s*'
    + _DURATION_NUM + r'\s*(?:s|sec|seconds)\b',
    re.IGNORECASE,
)
_BRIEF_WORD_COUNT_RE = re.compile(
    r'(\d{1,6})\s*(?:个)?字(?:符)?\s*(?:的)?(?:台词|对白|口播|旁白|文案|原稿)?',
)
_BRIEF_SPEECH_CONTEXT_RE = re.compile(r'台词|对白|口播|旁白|文案|原稿|念白|词')
_ENDCARD_SHOT_RE = re.compile(r'片尾|名片|落版|end\s*card|endcard|packshot|outro|logo', re.IGNORECASE)

_CONTACT_CUE_RE = re.compile(
    r'(?:销售|订购|联系|咨询|招商|服务|客服|订货)(?:电话|热线|方式|号码)'
    r'|(?:电话|热线|拨打|致电)\s*[：:，,\s]*(?:[0-9零〇一二三四五六七八九幺][\s，,、\-]*){5,}'
    r'|(?:[0-9零〇一二三四五六七八九幺][\s，,、\-]*){7,}',
)
_CONTACT_NEGATE_RE = re.compile(r'不(?:要|用|再|需)?(?:念|报|读|口播)(?:号码|电话|联系方式)|去掉(?:报号|电话口播)')
_NEGATION_WINDOW_RE = re.compile(
    r'(?:不要|不得|禁止|绝不|绝不再|避免|严禁|不做|杜绝|不再|切忌|拒绝|告别|消除|去除|无|别|未|not\s+to|avoid|no\s+)',
    re.IGNORECASE,
)
_DELIBERATE_SILENCE_RE = re.compile(r'有意静默|刻意安静|故意停顿|设计静默|戏剧静默|deliberate\s+silence', re.IGNORECASE)
_CAUSAL_TRIGGER_RE = re.compile(
    r'听到|听见|看到|看见|因为|随着|闻声|应声|循声|示意|触发|前因|视线带出|顺着|回望|转头看|目光落|声源|吸引',
    re.IGNORECASE,
)
_CROWD_FREEZE_RE = re.compile(
    r'(?:全场|全员|人群|群众|所有人|大家|群演|众人|食客们).{0,10}(?:突然|瞬间|立刻|一下子|齐齐|同时)?(?:安静|静止|僵住|停下|闭口|鸦雀无声|齐刷刷|齐转头|齐抬头|同时看)',
)
_UNMOTIVATED_CUT_RE = re.compile(
    r'(?:硬切|跳切|突然切到|莫名切镜|切全屏|切回全屏|hard[\s_-]?cut|jump[\s_-]?cut)',
    re.IGNORECASE,
)
_PROP_HANDOFF_RE = re.compile(
    r'(?:凭空(?:出现|消失|换手)|突然(?:递给|交给|换手|出现)|(?:道具|酒瓶|礼袋|托盘|杯子|包装).{0,8}(?:交接|换手|递出))',
)
_PROP_CAUSE_RE = re.compile(r'接住|接稳|松手|落在|放稳|稳放|腾出|接触|握住|递到.{0,6}手|手接|拿稳')

_PLACEHOLDER_VALUES = frozenset({
    'pending', 'unknown', 'todo', 'tbd', 'n/a', 'none', 'ok', 'pass', 'passed', 'yes', 'true',
    '待定', '无', '暂无', '未审', '通过', '已通过', '略', '待补',
})


def _is_finite_num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _is_positive_num(value: Any) -> bool:
    return _is_finite_num(value) and float(value) > 0.0


def _is_nonneg_num(value: Any) -> bool:
    return _is_finite_num(value) and float(value) >= 0.0


def _digest(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()


def _is_substantive_text(value: Any, min_len: int = 1) -> bool:
    if not isinstance(value, str):
        return False
    cleaned = re.sub(r'\s+', ' ', value).strip()
    if len(cleaned) < min_len:
        return False
    return cleaned.lower() not in _PLACEHOLDER_VALUES


def _sanitize_excerpt(text: str, limit: int = 200) -> str:
    clean = re.sub(r'https?://\S+', '[链接]', str(text or ''))
    clean = _CONTACT_CUE_RE.sub('[联系信息]', clean)
    clean = re.sub(r'\s+', ' ', clean).strip()
    return clean[:limit]


def extract_spoken_lines(shot: dict[str, Any]) -> list[str]:
    """Extract deduplicated spoken dialogue/VO lines; fallback to required_speech only when dialogue/vo absent."""
    lines: list[str] = []
    for key in ('dialogue', 'vo', 'required_speech'):
        if key == 'required_speech' and lines:
            break
        raw = shot.get(key)
        items = raw if isinstance(raw, list) else [raw]
        for item in items:
            if not isinstance(item, str):
                continue
            cleaned = _PAREN_STAGE_RE.sub('', item).strip()
            if not cleaned or _SILENT_RE.fullmatch(cleaned):
                continue
            if cleaned not in lines:
                lines.append(cleaned)
    return lines


_SPEAKING_CONTEXT_RE = re.compile(
    r'(?:说|喊|念|读|报|口播|旁白|台词|道|笑说|说道|接话|补充|介绍|朗读|dialogue|says?|speaks?|voiceover|\bvo\b)',
    re.IGNORECASE,
)
_ONSCREEN_CARD_CONTEXT_RE = re.compile(
    r'(?:名片|片尾卡|片尾|落版|牌匾|招牌|门头|字幕|屏幕显示|画面文字|字卡|标语|海报|包装印|瓶身印|end\s*card|on[- ]screen\s*text|caption|signboard)',
    re.IGNORECASE,
)
_ACRONYM_TOKEN_RE = re.compile(r'^[A-Z]{2,6}$')


def count_speech_units(text: str) -> tuple[int, int, int, int, int]:
    """Return (cjk_chars, digits, acronym_letters, english_words, total_characters)."""
    cjk = len(re.findall(r'[\u3400-\u9fff]', text))
    digits = len(re.findall(r'\d', text))
    latin_tokens = re.findall(r'[A-Za-z]+', text)
    acronym_letters = sum(len(tok) for tok in latin_tokens if _ACRONYM_TOKEN_RE.fullmatch(tok))
    en_words = sum(1 for tok in latin_tokens if not _ACRONYM_TOKEN_RE.fullmatch(tok))
    total_chars = cjk + digits + sum(len(tok) for tok in latin_tokens)
    return cjk, digits, acronym_letters, en_words, total_chars


def estimate_speech_seconds(text: str) -> tuple[float, int, int, float]:
    """Conservative natural-pace speech estimate: 4.2 CJK/digit/acronym-letter units/s + 2.6 EN words/s + pause breath."""
    cjk, digits, acronym_letters, en_words, total_chars = count_speech_units(text)
    units = cjk + digits + acronym_letters + en_words
    if units == 0:
        return 0.0, 0, total_chars, 0.0
    pauses = len(re.findall(r'[，、。！？,!?；;…]+', text))
    spoken_cjk_eq = cjk + digits + acronym_letters
    pause_sec = min(pauses * 0.14, max(0.0, spoken_cjk_eq / 4.2 * 0.25 + en_words / 2.6 * 0.25))
    est = spoken_cjk_eq / 4.2 + en_words / 2.6 + pause_sec
    return est, units, total_chars, pause_sec


def active_rows(rows: list[Any], meta: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    """Filter storyboard rows by active_shot_allowlist when declared, returning (active, missing_ids)."""
    valid_rows = [s for s in (rows or []) if isinstance(s, dict)]
    if not isinstance(meta, dict) or meta.get('active_shot_allowlist') is None:
        return valid_rows, []
    allow = meta.get('active_shot_allowlist')
    if not isinstance(allow, list) or not allow or not all(isinstance(x, str) and x.strip() for x in allow):
        raise ValueError('active_shot_allowlist must be a non-empty list of shot IDs')
    allow_norm = [x.strip() for x in allow]
    allow_set = set(allow_norm)
    filtered = [s for s in valid_rows if str(s.get('id') or '').strip() in allow_set]
    present = {str(s.get('id') or '').strip() for s in filtered}
    missing = [sid for sid in allow_norm if sid not in present]
    return filtered, missing


def _has_local_negation(clause: str, match_start: int) -> bool:
    window = clause[max(0, match_start - 14):match_start]
    return bool(_NEGATION_WINDOW_RE.search(window))


def direction_warnings(shot: dict[str, Any], sid: str) -> list[str]:
    """Check causal direction risks: sudden crowd silence/freeze, unmotivated jump cuts, unanchored prop handoffs."""
    scene_parts = [
        str(shot.get(k) or '')
        for k in ('action', 'act', 'narrative_beat', 'beat_change', 'script', 'prompt', 'transition_in')
        if str(shot.get(k) or '').strip()
    ]
    if not scene_parts:
        return []
    scene = '。'.join(scene_parts)
    scene_no_quotes = _QUOTED_SPEECH_RE.sub('', scene)
    has_shot_trigger = bool(str(shot.get('trigger') or '').strip())
    has_cut_motivation = bool(str(shot.get('cut_motivation') or '').strip())
    has_prop_anchor = bool(str(shot.get('contact_zone') or '').strip() or str(shot.get('interaction_anchor') or '').strip())

    warnings: list[str] = []
    for clause in re.split(r'[。！？\n；;]', scene_no_quotes):
        c = clause.strip()
        if not c:
            continue
        clause_caused = has_shot_trigger or bool(_CAUSAL_TRIGGER_RE.search(c))

        m_crowd = _CROWD_FREEZE_RE.search(c)
        if m_crowd and not _has_local_negation(c, m_crowd.start()) and not _DELIBERATE_SILENCE_RE.search(c) and not clause_caused:
            warnings.append(
                f'[Director] 因果与现场反应提示 ({sid})：存在“人群突然安静/静止/齐转头”但缺少声源或视线触发；'
                '请保持现场底声持续、前中后景错时反应，写清谁先听见、视线落向哪里再带动主桌反应。'
            )

        m_cut = _UNMOTIVATED_CUT_RE.search(c)
        if m_cut and not _has_local_negation(c, m_cut.start()) and not has_cut_motivation and not clause_caused:
            warnings.append(
                f'[Director] 切镜动机提示 ({sid})：存在未交代触发原因的硬切/跳切；'
                '请补齐触发→视线/动作→反应因果与空间轴线，不可仅靠声桥或莫名切全屏替代切镜动机。'
            )

        m_prop = _PROP_HANDOFF_RE.search(c)
        if (
            m_prop
            and not _has_local_negation(c, m_prop.start())
            and not has_prop_anchor
            and not _PROP_CAUSE_RE.search(c)
        ):
            warnings.append(
                f'[Director] 道具交接因果提示 ({sid})：存在缺少接触/落点交代的道具出现、消失或换手；'
                '请写清持物手、动作触发、接触/接稳与最终落点，避免多手或凭空消失。'
            )
    return list(dict.fromkeys(warnings))


def contact_vocalization_warnings(shot: dict[str, Any], sid: str) -> list[str]:
    """Detect vocalized phone numbers / contact lines without exposing raw numbers."""
    lines = extract_spoken_lines(shot)
    if not lines:
        return []
    combined = ' '.join(lines)
    if _CONTACT_NEGATE_RE.search(combined):
        return []
    if _CONTACT_CUE_RE.search(combined):
        return [
            f'[Screenwriter] 联系方式口播提示 ({sid})：检测到角色口播电话/联系方式；'
            '建议改为独立片尾名片呈现并避免剧情口播与片尾名片重复，若用户明确要求角色口播则保留原词、改动前先征询确认。'
        ]
    return []


def lint_video_prompt_advisories(prompt: str) -> list[str]:
    """Soft advisories for bare single video prompts (never blocks unrelated single prompts or images)."""
    text = str(prompt or '').strip()
    if not text:
        return []
    warns = direction_warnings({'prompt': text}, 'prompt')
    spoken_quotes = []
    for match in _QUOTED_SPEECH_RE.finditer(text):
        before = text[max(0, match.start() - 18):match.start()]
        if _ONSCREEN_CARD_CONTEXT_RE.search(before) and not _SPEAKING_CONTEXT_RE.search(before):
            continue
        if _SPEAKING_CONTEXT_RE.search(before):
            spoken_quotes.append(match.group(0).strip('“”「」『』"'))
    quoted = ' '.join(spoken_quotes)
    if quoted and _CONTACT_CUE_RE.search(quoted) and not _CONTACT_NEGATE_RE.search(quoted):
        warns.append(
            '[Screenwriter] 联系方式口播提示 (prompt)：提示词口播台词包含电话/联系方式；'
            '建议评估独立片尾名片方案并避免与片尾重复，若用户明确要求口播则保留原词。'
        )
    return list(dict.fromkeys(warns))


def _extract_target_duration(meta: dict[str, Any], intent: str, duration: Any = None, *, is_storyboard: bool = False) -> tuple[float | None, str, list[str]]:
    warns: list[str] = []
    if 'target_duration_sec' in meta and meta['target_duration_sec'] is not None:
        val = meta['target_duration_sec']
        if not _is_positive_num(val):
            raise ValueError('target_duration_sec must be a finite positive number')
        return float(val), 'target_duration_sec', warns

    candidates: set[float] = set()
    for regex in (_TARGET_EXPLICIT_ZH_RE, _TARGET_FILM_ZH_RE, _TARGET_EN_RE):
        for match in regex.finditer(intent):
            for grp in match.groups():
                if grp is not None:
                    v = float(grp)
                    if v > 0:
                        candidates.add(v)
        if candidates:
            break

    if len(candidates) == 1:
        return next(iter(candidates)), 'intent', warns
    if len(candidates) > 1:
        ordered = ', '.join(f'{c:g}s' for c in sorted(candidates))
        warns.append(
            f'[Screenwriter] 交付目标时长存在多个候选（{ordered}），暂无法自动定标；请显式设置 target_duration_sec 后再核对白容量。'
        )
        return None, 'ambiguous', warns

    if _is_positive_num(duration) and (is_storyboard or bool(intent.strip())):
        return float(duration), 'duration_arg', warns
    return None, 'unspecified', warns


def _extract_reserved_duration(meta: dict[str, Any], intent: str, rows: list[dict[str, Any]]) -> tuple[float, str]:
    if 'reserved_sec' in meta and meta['reserved_sec'] is not None:
        val = meta['reserved_sec']
        if not _is_nonneg_num(val):
            raise ValueError('reserved_sec must be a finite nonnegative number')
        return float(val), 'explicit'

    inferred = 0.0
    for regex in (_RESERVED_ZH_RE, _RESERVED_EN_RE):
        m = regex.search(intent)
        if m:
            inferred = float(m.group(1))
            break

    # Non-dialogue endcard shots already present in rows: take max rather than double-deducting.
    in_board_endcard = 0.0
    for s in rows:
        if extract_spoken_lines(s):
            continue
        blob = f"{s.get('id', '')} {s.get('title', '')} {s.get('scene_id', '')} {s.get('role', '')}"
        if str(s.get('role') or '').lower() == 'finale' or _ENDCARD_SHOT_RE.search(blob):
            dur = s.get('duration_sec', s.get('duration'))
            if _is_positive_num(dur):
                in_board_endcard += float(dur)

    if inferred > 0.0 and in_board_endcard > 0.0:
        return round(max(inferred, in_board_endcard), 2), 'intent_merged_endcard'
    if inferred > 0.0:
        return round(inferred, 2), 'intent'
    if in_board_endcard > 0.0:
        return round(in_board_endcard, 2), 'endcard_shot'
    return 0.0, 'none'


def analyze_speech_budget(
    rows: list[dict[str, Any]],
    meta: dict[str, Any],
    *,
    brief: str = '',
    duration: Any = None,
) -> dict[str, Any]:
    """Compute natural-speed dialogue capacity vs delivery target duration without modifying script copy."""
    intent = ' '.join(x for x in (str(brief or '').strip(), str(meta.get('director_intent') or '').strip()) if x)
    target_sec, target_source, warnings = _extract_target_duration(
        meta, intent, duration=duration, is_storyboard=bool(rows),
    )
    reserved_sec, reserved_source = _extract_reserved_duration(meta, intent, rows)
    blockers: list[str] = []
    per_shot: list[dict[str, Any]] = []
    planned_sec = 0.0
    total_units = 0
    total_chars = 0
    total_speech_sec = 0.0
    has_measured = False
    has_estimated = False

    for idx, shot in enumerate(rows):
        sid = str(shot.get('id') or f'shot[{idx}]')
        dur = shot.get('duration_sec', shot.get('duration'))
        dur_val = float(dur) if _is_positive_num(dur) else 0.0
        planned_sec += dur_val

        lines = extract_spoken_lines(shot)
        combined = ' '.join(lines)
        measured = shot.get('speech_duration_sec')
        if 'speech_duration_sec' in shot and measured is not None and not _is_positive_num(measured):
            raise ValueError(f'{sid}: speech_duration_sec must be a finite positive number')

        est_sec, units, chars, pause_sec = estimate_speech_seconds(combined)
        if units == 0 and measured is None:
            continue

        if measured is not None:
            secs = float(measured)
            src = 'timed_read'
            has_measured = True
        else:
            secs = est_sec
            src = 'estimate'
            has_estimated = True

        total_units += units
        total_chars += chars
        total_speech_sec += secs
        per_shot.append({
            'id': sid,
            'units': units,
            'characters': chars,
            'speech_sec': round(secs, 2),
            'estimated_sec': round(est_sec, 2),
            'pause_sec': round(pause_sec, 2),
            'shot_duration_sec': round(dur_val, 2) if dur_val > 0 else None,
            'source': src,
        })
        if dur_val > 0.0 and dur_val <= 30.0 and secs > dur_val * 1.15 and secs >= 2.0:
            warnings.append(
                f'[Screenwriter] Dialogue-budget overflow warning ({sid}): '
                f'{"measured" if src == "timed_read" else "estimated"} speech {secs:.1f}s '
                f'exceeds shot duration {dur_val:g}s (>115%); trim lines with approval or extend duration.'
            )
        warnings.extend(contact_vocalization_warnings(shot, sid))

    # Brief-only estimation (e.g. `prompt-craft route --brief "60秒广告，353字台词..."`)
    if not rows and intent:
        m_cnt = _BRIEF_WORD_COUNT_RE.search(intent)
        if m_cnt and _BRIEF_SPEECH_CONTEXT_RE.search(intent):
            units = int(m_cnt.group(1))
            if units > 0:
                secs = units / 4.2
                total_units = units
                total_chars = units
                total_speech_sec = secs
                has_estimated = True
                per_shot.append({
                    'id': 'brief',
                    'units': units,
                    'characters': units,
                    'speech_sec': round(secs, 2),
                    'estimated_sec': round(secs, 2),
                    'pause_sec': 0.0,
                    'shot_duration_sec': None,
                    'source': 'brief_estimate',
                })

    if has_measured and has_estimated:
        estimate_basis = 'mixed_timed_and_estimated'
    elif has_measured:
        estimate_basis = 'timed_read'
    elif has_estimated:
        estimate_basis = 'estimate_only'
    else:
        estimate_basis = 'no_speech'

    available_sec = round(max(0.0, target_sec - reserved_sec), 2) if target_sec is not None else None
    shortfall_sec = round(max(0.0, total_speech_sec - available_sec), 2) if available_sec is not None else None
    options: list[str] = []

    if target_sec is not None and (reserved_sec > target_sec or (available_sec is not None and total_speech_sec > available_sec + 1e-6)):
        options = [
            f'延长交付片长至约 {math.ceil(total_speech_sec + reserved_sec)} 秒（保留全部原稿自然原速）',
            '先由人工按原速试读实测并录入 speech_duration_sec 后复核',
            f'在用户明确同意后精简台词或拆分 {target_sec:g}s 精简版 + 完整原速版两个版本（禁止未经同意自行加速或删词）',
        ]
        basis_label = '实测试读' if estimate_basis == 'timed_read' else '自然原速估算（估算不等同实测，待试读核实）'
        footage_part = f'；素材镜头计划总长 {round(planned_sec, 2):g}s' if planned_sec > 0 else ''
        msg = (
            f'[Screenwriter] 全片台词容量冲突：{total_units} 个口播单位（{total_chars} 字符）按{basis_label}约需 {total_speech_sec:.1f}s，'
            f'而目标成片 {target_sec:g}s 扣除片尾/非对白预留 {reserved_sec:g}s 后仅可用 {available_sec:g}s'
            f'（缺口约 {shortfall_sec:.1f}s{footage_part}）。'
            '请先做原速试读，并选择延长片长、经同意精简台词或出长短双版，严禁靠后期加速强塞。'
        )
        warnings.append(msg)
        blockers.append(msg)
    elif target_sec is None and planned_sec > 0.0 and total_speech_sec > planned_sec * 1.05 and total_speech_sec >= 2.0:
        warnings.append(
            f'[Screenwriter] 全片原速台词估时 {total_speech_sec:.1f}s 超过当前镜头总长 {planned_sec:g}s；'
            '尚未声明目标交付时长 target_duration_sec，请先确认成片时长并按原速试读。'
        )

    return {
        'total_spoken_units': total_units,
        'total_spoken_characters': total_chars,
        'speech_duration_sec': round(total_speech_sec, 2),
        'estimate_basis': estimate_basis,
        'is_estimate_only': estimate_basis == 'estimate_only',
        'estimate_note': '已全部采用人工试读实测时长。' if estimate_basis == 'timed_read' else '自然原速估算不等同于实测试读，请以真实试读核实。',
        'planned_footage_sec': round(planned_sec, 2) if rows else None,
        'target_duration_sec': target_sec,
        'target_source': target_source,
        'reserved_sec': reserved_sec,
        'reserved_source': reserved_source,
        'available_speech_sec': available_sec,
        'shortfall_sec': shortfall_sec,
        'resolution_options': options,
        'per_shot': per_shot,
        'warnings': list(dict.fromkeys(warnings)),
        'blockers': list(dict.fromkeys(blockers)),
    }


def _read_safe_local_text(base_dir: str | Path | None, rel_path: Any) -> str:
    if not base_dir or not isinstance(rel_path, str) or not rel_path.strip():
        raise ValueError('Receipt path must be a non-empty relative path')
    raw = rel_path.strip()
    if raw.startswith(('\\\\', '//', '/', '\\')) or ':' in raw:
        raise ValueError('Absolute, drive-letter, or UNC receipt paths are forbidden')
    win_p = PureWindowsPath(raw)
    if win_p.anchor or win_p.is_absolute():
        raise ValueError('Receipt path must be relative to the storyboard directory')
    root = Path(base_dir).resolve(strict=True)
    if not root.is_dir():
        raise ValueError('Invalid storyboard base directory')
    cur = root
    for part in win_p.parts:
        if part in ('', '.'):
            continue
        if part == '..':
            raise ValueError('Parent traversal is forbidden in receipt path')
        cur = cur / part
        if cur.is_symlink() or getattr(cur, 'is_junction', lambda: False)():
            raise ValueError('Symlinks and junctions are forbidden in receipt path')
    resolved = cur.resolve(strict=True)
    if not resolved.is_relative_to(root):
        raise ValueError('Receipt path escapes storyboard directory')
    if not resolved.is_file():
        raise ValueError('Receipt path must be a regular file')
    if resolved.stat().st_size > MAX_RECEIPT_BYTES:
        raise ValueError('Receipt file exceeds 1 MiB limit')
    return resolved.read_text(encoding='utf-8-sig')


def _extract_receipt_path_from_summary(summary_text: str, run_id: str, role: str) -> str | None:
    lines = summary_text.splitlines()
    for line in lines:
        if run_id in line:
            matches = re.findall(r'`([^`\r\n]+\.json)`', line)
            if matches:
                return matches[-1].strip()
    role_kw = '导演' if role == 'director' else '光影'
    for line in lines:
        if role_kw in line and '.json' in line:
            matches = re.findall(r'`([^`\r\n]+\.json)`', line)
            if matches:
                return matches[-1].strip()
    return None


def verify_libtv_reviews(
    meta: dict[str, Any],
    base_dir: str | Path | None,
    *,
    required: bool,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Verify local LibTV dual-round text receipts offline and build sanitized portable evidence."""
    data = meta.get('libtv_reviews')
    if data is None or data == {}:
        return {
            'status': 'missing' if required else 'not_applicable',
            'required': required,
            'verified': False,
            'source': 'none',
            'total_power': None,
            'cost_status': 'unknown',
            'errors': [],
        }, None
    if not isinstance(data, dict):
        return {
            'status': 'invalid',
            'required': required,
            'verified': False,
            'source': 'invalid_type',
            'total_power': None,
            'cost_status': 'unknown',
            'errors': ['libtv_reviews must be a JSON object'],
        }, None

    raw_status = str(data.get('status') or '').strip().lower()
    if raw_status in ('unavailable', 'user_skipped'):
        reason = data.get('reason')
        if _is_substantive_text(reason, min_len=4):
            clean_reason = _sanitize_excerpt(str(reason), 200)
            verdict = {
                'status': raw_status,
                'required': required,
                'verified': False,
                'source': 'declared_exception',
                'reason': clean_reason,
                'total_power': None,
                'cost_status': 'not_applicable',
                'errors': [],
            }
            return verdict, {'status': raw_status, 'reason': clean_reason}
        return {
            'status': 'invalid',
            'required': required,
            'verified': False,
            'source': 'declared_exception',
            'total_power': None,
            'cost_status': 'unknown',
            'errors': [f'libtv_reviews status={raw_status!r} requires a substantive reason (>=4 chars)'],
        }, None

    errors: list[str] = []
    project_id = data.get('project_id')
    if not _is_substantive_text(project_id, min_len=2):
        errors.append('libtv_reviews.project_id is missing or invalid')

    summary_text = ''
    if data.get('summary_doc') is not None:
        try:
            summary_text = _read_safe_local_text(base_dir, data.get('summary_doc'))
        except (ValueError, OSError, UnicodeError) as exc:
            errors.append(f'summary_doc unreadable or unsafe: {exc}')

    adoption = data.get('adoption') or data.get('adoption_notes') or data.get('fusion_notes')
    if not adoption and summary_text:
        m_ad = re.search(r'(?:采纳|取舍|融合)[^\n]*\n[\s\S]{12,}', summary_text)
        if m_ad:
            adoption = m_ad.group(0)
    if not _is_substantive_text(adoption, min_len=12):
        errors.append('Missing substantive adoption/fusion rationale for LibTV dual review')

    portable: dict[str, Any] = {
        'project_id': str(project_id or '').strip(),
        'adoption': _sanitize_excerpt(str(adoption or ''), 240),
    }
    seen_runs: list[str] = []
    seen_templates: list[str] = []
    power_vals: list[float | None] = []
    receipt_sources: list[str] = []

    for role in ('director', 'lighting'):
        run_id = data.get(f'{role}_run_id')
        if not _is_substantive_text(run_id, min_len=2):
            errors.append(f'Missing {role}_run_id')
            continue
        run_str = str(run_id).strip()
        if run_str in seen_runs:
            errors.append(f'{role}_run_id duplicates another round run_id')
            continue

        raw_rec = data.get(f'{role}_receipt')
        rec_obj: Any = None
        if isinstance(raw_rec, dict):
            rec_obj = raw_rec
            receipt_sources.append('inline_receipt')
        else:
            rel_path = raw_rec if isinstance(raw_rec, str) and raw_rec.strip() else None
            if rel_path is None and summary_text:
                rel_path = _extract_receipt_path_from_summary(summary_text, run_str, role)
            if rel_path is None:
                errors.append(f'Missing {role}_receipt (provide relative path, inline sanitized receipt, or summary_doc link)')
                continue
            try:
                rec_text = _read_safe_local_text(base_dir, rel_path)
                rec_obj = json.loads(rec_text)
                receipt_sources.append('local_file')
            except (ValueError, OSError, UnicodeError, json.JSONDecodeError) as exc:
                errors.append(f'{role}_receipt invalid or unsafe: {exc}')
                continue

        if not isinstance(rec_obj, dict):
            errors.append(f'{role}_receipt must be a JSON object')
            continue
        if rec_obj.get('projectId') != project_id:
            errors.append(f'{role}_receipt.projectId does not match project_id')
        if rec_obj.get('runId') != run_str:
            errors.append(f'{role}_receipt.runId does not match {role}_run_id')
        if rec_obj.get('role') != role:
            errors.append(f'{role}_receipt.role must be {role!r}')
        if rec_obj.get('status') != 'completed':
            errors.append(f'{role}_receipt.status must be "completed"')
        if rec_obj.get('isTerminal') is not True:
            errors.append(f'{role}_receipt.isTerminal must be boolean true')
        if rec_obj.get('autoGenerate') is not False:
            errors.append(f'{role}_receipt.autoGenerate must be boolean false (text-only review)')
        skill = rec_obj.get('skill')
        tpl = skill.get('templateUuid') if isinstance(skill, dict) else None
        if not _is_substantive_text(tpl, min_len=2):
            errors.append(f'{role}_receipt.skill.templateUuid is missing')
        elif str(tpl).strip() in seen_templates:
            errors.append(f'{role}_receipt.skill.templateUuid duplicates another round template')
        else:
            seen_templates.append(str(tpl).strip())

        if not _is_substantive_text(rec_obj.get('response_text'), min_len=20):
            errors.append(f'{role}_receipt.response_text is missing or too short')

        seen_runs.append(run_str)
        raw_power = rec_obj.get('totalPower')
        power = float(raw_power) if _is_nonneg_num(raw_power) else None
        power_vals.append(power)

        portable[f'{role}_run_id'] = run_str
        portable[f'{role}_receipt'] = {
            'projectId': str(project_id or '').strip(),
            'runId': run_str,
            'role': role,
            'status': 'completed',
            'isTerminal': True,
            'autoGenerate': False,
            'skill': {'templateUuid': str(tpl or '').strip()},
            'totalPower': power,
            'response_text': _sanitize_excerpt(str(rec_obj.get('response_text') or ''), 200),
        }

    if errors or len(seen_runs) != 2 or len(seen_templates) != 2:
        return {
            'status': 'invalid',
            'required': required,
            'verified': False,
            'source': 'local_receipts',
            'total_power': None,
            'cost_status': 'unknown',
            'errors': list(dict.fromkeys(errors)) or ['Incomplete LibTV dual-round receipts'],
        }, None

    known_cost = all(p is not None for p in power_vals)
    total_power = round(sum(float(p) for p in power_vals), 6) if known_cost else None
    dir_digest = _digest([str(project_id).strip(), 'director', seen_runs[0], seen_templates[0]])
    lit_digest = _digest([str(project_id).strip(), 'lighting', seen_runs[1], seen_templates[1]])
    run_fp = _digest([str(project_id).strip(), seen_runs[0], seen_runs[1], seen_templates[0], seen_templates[1]])
    return {
        'status': 'verified',
        'required': required,
        'verified': True,
        'source': 'inline_receipts' if all(s == 'inline_receipt' for s in receipt_sources) else 'local_receipts',
        'run_fingerprint': run_fp,
        'director_run_digest': dir_digest,
        'lighting_run_digest': lit_digest,
        'total_power': total_power,
        'cost_status': 'recorded' if known_cost else 'unknown',
        'errors': [],
    }, portable


def story_fingerprint(rows: list[dict[str, Any]]) -> str:
    """Canonical fingerprint of active shot IDs, spoken script, and substantive scene blocking."""
    norm = []
    for idx, s in enumerate(rows):
        if not isinstance(s, dict):
            continue
        item = {'id': str(s.get('id') or f'shot[{idx}]')}
        for key in STORY_FINGERPRINT_FIELDS[1:]:
            val = s.get(key)
            if val is not None and val != '' and val != []:
                item[key] = val
        norm.append(item)
    return _digest(norm)


def extract_portable_board_meta(
    meta: dict[str, Any] | None,
    base_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Return safe, portable preflight metadata for paper_edit or canvas storage (never trusts self-reported passed)."""
    if not isinstance(meta, dict):
        return {}
    out: dict[str, Any] = {}
    for key in BOARD_META_FIELDS:
        if meta.get(key) is not None:
            out[key] = meta[key]
    if isinstance(meta.get('libtv_reviews'), dict) and meta['libtv_reviews']:
        _, portable = verify_libtv_reviews(meta, base_dir, required=False)
        if portable is not None:
            out['libtv_reviews'] = portable
    return out


def check(
    rows: list[Any],
    meta: dict[str, Any] | None = None,
    *,
    base_dir: str | Path | None = None,
    brief: str = '',
    duration: Any = None,
    previous_record: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run complete offline production preflight: capacity, director causal checks, and LibTV dual-review gate."""
    meta_dict = meta if isinstance(meta, dict) else {}
    scope = meta_dict.get('production_scope')
    if scope is not None:
        if not isinstance(scope, str) or scope.strip() not in VALID_SCOPES:
            raise ValueError(f'production_scope must be one of {VALID_SCOPES}, got {scope!r}')
        scope = scope.strip()

    filtered_rows, missing_allowlist = active_rows(rows or [], meta_dict)
    budget = analyze_speech_budget(filtered_rows, meta_dict, brief=brief, duration=duration)
    cur_story_fp = story_fingerprint(filtered_rows)

    has_intent_or_target = bool(str(meta_dict.get('director_intent') or '').strip()) or (budget['target_duration_sec'] is not None)
    required = (
        scope in ('new_film', 'major_reshoot')
        or (
            scope != 'local_edit'
            and (
                bool(meta_dict.get('libtv_reviews'))
                or (len(filtered_rows) >= 2 and has_intent_or_target)
            )
        )
    )

    prev_libtv = (previous_record or {}).get('libtv') if isinstance(previous_record, dict) else None
    prev_required = bool(isinstance(prev_libtv, dict) and prev_libtv.get('required'))
    if scope != 'local_edit' and prev_required:
        required = True

    # Preserve original verified binding across verified / stale / intermediate invalid states
    prev_binding: dict[str, Any] | None = None
    if isinstance(prev_libtv, dict):
        raw_bind = prev_libtv.get('verified_binding')
        if isinstance(raw_bind, dict) and raw_bind.get('story_fingerprint') and raw_bind.get('run_fingerprint'):
            prev_binding = dict(raw_bind)
        elif prev_libtv.get('status') in ('verified', 'stale') and prev_libtv.get('story_fingerprint') and prev_libtv.get('run_fingerprint'):
            prev_binding = {
                'story_fingerprint': prev_libtv.get('story_fingerprint'),
                'run_fingerprint': prev_libtv.get('run_fingerprint'),
                'director_run_digest': prev_libtv.get('director_run_digest'),
                'lighting_run_digest': prev_libtv.get('lighting_run_digest'),
            }

    def _reuses_bound_run(candidate: dict[str, Any], binding: dict[str, Any]) -> bool:
        if candidate.get('run_fingerprint') == binding.get('run_fingerprint'):
            return True
        if candidate.get('director_run_digest') and candidate.get('director_run_digest') == binding.get('director_run_digest'):
            return True
        if candidate.get('lighting_run_digest') and candidate.get('lighting_run_digest') == binding.get('lighting_run_digest'):
            return True
        return False

    has_incoming_reviews = isinstance(meta_dict.get('libtv_reviews'), dict) and bool(meta_dict['libtv_reviews'])

    if has_incoming_reviews:
        review, portable_reviews = verify_libtv_reviews(meta_dict, base_dir, required=required)
        if review['status'] == 'verified':
            if prev_binding is not None and _reuses_bound_run(review, prev_binding):
                if cur_story_fp != prev_binding['story_fingerprint']:
                    review = {
                        **review,
                        'status': 'stale',
                        'verified': False,
                        'story_fingerprint': prev_binding['story_fingerprint'],
                        'current_story_fingerprint': cur_story_fp,
                        'verified_binding': prev_binding,
                        'errors': ['剧本或镜头内容已发生实质变动，旧 LibTV 双评审回执（含单轮沿用）已过期，须重新完成两轮全新评审。'],
                    }
                else:
                    review['story_fingerprint'] = cur_story_fp
                    review['verified_binding'] = prev_binding
            else:
                new_binding = {
                    'story_fingerprint': cur_story_fp,
                    'run_fingerprint': review.get('run_fingerprint'),
                    'director_run_digest': review.get('director_run_digest'),
                    'lighting_run_digest': review.get('lighting_run_digest'),
                }
                review['story_fingerprint'] = cur_story_fp
                review['verified_binding'] = new_binding
        elif prev_binding is not None and review['status'] not in ('unavailable', 'user_skipped'):
            review['verified_binding'] = prev_binding
    elif isinstance(prev_libtv, dict) and prev_libtv.get('status') in ('verified', 'unavailable', 'user_skipped', 'stale', 'invalid'):
        portable_reviews = ((previous_record or {}).get('board_meta') or {}).get('libtv_reviews') if isinstance(previous_record, dict) else None
        review = dict(prev_libtv)
        review['required'] = required
        if prev_binding is not None:
            review['verified_binding'] = prev_binding
            if review.get('status') in ('verified', 'stale'):
                if cur_story_fp != prev_binding['story_fingerprint']:
                    review['status'] = 'stale'
                    review['verified'] = False
                    review['story_fingerprint'] = prev_binding['story_fingerprint']
                    review['current_story_fingerprint'] = cur_story_fp
                    review['errors'] = ['剧本或镜头内容已发生实质变动，旧 LibTV 双评审回执已过期，须重新完成两轮全新评审。']
                else:
                    review['status'] = 'verified'
                    review['verified'] = True
                    review['story_fingerprint'] = cur_story_fp
                    review.pop('current_story_fingerprint', None)
                    review['errors'] = []
        elif review.get('status') == 'invalid' and required:
            review['verified'] = False
    else:
        review, portable_reviews = verify_libtv_reviews(meta_dict, base_dir, required=required)
        if review['status'] == 'verified':
            review['story_fingerprint'] = cur_story_fp
            review['verified_binding'] = {
                'story_fingerprint': cur_story_fp,
                'run_fingerprint': review.get('run_fingerprint'),
                'director_run_digest': review.get('director_run_digest'),
                'lighting_run_digest': review.get('lighting_run_digest'),
            }

    warnings: list[str] = list(budget['warnings'])
    blockers: list[str] = list(budget['blockers'])

    if missing_allowlist:
        msg = f'[Preflight] active_shot_allowlist 包含未在当前分镜中出现的镜号：{", ".join(missing_allowlist)}。'
        warnings.append(msg)
        blockers.append(msg)

    if required and review['status'] not in ('verified', 'unavailable', 'user_skipped'):
        detail = f"（{'；'.join(review.get('errors') or [])}）" if review.get('errors') else ''
        msg = (
            f"[Preflight] LibTV 双评审未就绪（status={review['status']}）{detail}："
            '新片/重大重拍须先分别完成垂类导演与光影两轮独立纯文字评审（autoGenerate=false）并保留回执与采纳取舍；'
            '若未接入或经用户明确跳过，须在 libtv_reviews 写明 status=unavailable|user_skipped 及具体原因。'
        )
        warnings.append(msg)
        blockers.append(msg)
    elif review['status'] in ('unavailable', 'user_skipped'):
        warnings.append(
            f"[Preflight] 本稿以已记录例外推进（libtv_reviews={review['status']}：{review.get('reason', '')}），"
            '未完成 LibTV 双评审，请由主执行人补足本地导演与光影复核。'
        )
    elif review['status'] == 'invalid' and not required:
        warnings.append(
            f"[Preflight] 提供的 libtv_reviews 无法核验（{'；'.join(review.get('errors') or [])}），"
            '本次局部任务不视为已通过云端双评审。'
        )

    dir_warnings: list[str] = []
    for idx, shot in enumerate(filtered_rows):
        sid = str(shot.get('id') or f'shot[{idx}]')
        dir_warnings.extend(direction_warnings(shot, sid))
    warnings.extend(dir_warnings)

    warnings = list(dict.fromkeys(warnings))
    blockers = list(dict.fromkeys(blockers))
    status = 'blocked' if blockers else ('attention' if warnings else 'passed')
    return {
        'schema': 'openedit.production_preflight.v1',
        'status': status,
        'needs_review': bool(warnings or blockers),
        'production_scope': scope or ('new_film_inferred' if required else 'unspecified'),
        'active_shot_ids': [str(s.get('id') or f'shot[{i}]') for i, s in enumerate(filtered_rows)],
        'missing_allowlist_ids': missing_allowlist,
        'story_fingerprint': cur_story_fp,
        'speech_budget': budget,
        'libtv_review': review,
        'director_warnings': list(dict.fromkeys(dir_warnings)),
        'warnings': warnings,
        'blockers': blockers,
        'portable_libtv_reviews': portable_reviews,
    }


def public_summary(result: dict[str, Any]) -> dict[str, Any]:
    """Return a clean public preflight summary without internal storage-only keys."""
    return {k: v for k, v in (result or {}).items() if k != 'portable_libtv_reviews'}
