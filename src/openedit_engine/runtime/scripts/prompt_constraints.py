#!/usr/bin/env python3
"""Deterministic timeline parsing, feedback authorization parsing, and semantic constraint verification.

Pure in-memory analysis with zero filesystem, database, media, or network I/O.
"""
from __future__ import annotations

from collections import Counter
import re
from typing import Any

import prompt_guard

# ---------------------------------------------------------------------------
# Generic cross-domain regex patterns (zero sample-specific hardcoding)
# ---------------------------------------------------------------------------
_QUOTED_TEXT_RE = re.compile(r'[“"]([^”"\n]{1,120})[”"]|「([^」\n]{1,120})」|『([^』\n]{1,120})』')

# Boundary-safe reference slot extraction (@Image1 != @Image10; supports Chinese @图片1 and English @Image1)
_REF_SLOT_BOUNDARY_RE = re.compile(
    r'(?<![A-Za-z0-9_])'
    r'(?:(?P<kind>@Image|@图片|@Video|@视频|@Audio|@音频|@Element|@元素)(?P<idx>\d+)(?!\d)'
    r'|(?P<brace>\{\{\s*(?:Mixed|Image)\s*\d+\s*\}\}|\{\{[^{}\n]{1,40}\}\}))',
    re.IGNORECASE,
)

_MJ_FLAG_RE = re.compile(
    r'(?<!\S)(--(?:ar|aspect|raw|sref|oref|cref|v|niji|stylize|s|chaos|c|weird|w|seed|iw|cw|sw|ow|tile|style|no)\b(?:\s+[^\s-][^\s]*)?)',
    re.IGNORECASE,
)

# Polarity patterns (positive checks always strip matched negative spans first)
_NO_BGM_RE = re.compile(
    r'(无背景音乐|无配乐|禁背景音乐|禁用配乐|不要背景音乐|纯现场环境(?:拟)?音|纯现场拟音|'
    r'\bno\s+bgm\b|\bno\s+background\s+music\b|\bno\s+music\b|'
    r'\bwithout\s+(?:background\s+)?music\b|\bmusicless\b|\bdiegetic\s+sound\s+only\b)',
    re.IGNORECASE,
)
_HAS_BGM_RE = re.compile(
    r'(背景音乐|配乐|燃炸音乐|激昂音乐|\bbgm\b|\bsoundtrack\b|\bupbeat\s+music\b|\bbackground\s+music\b|\bwith\s+(?:[a-z]+\s+){0,2}music\b)',
    re.IGNORECASE,
)
_NO_SUBTITLE_RE = re.compile(
    r'(洁净无字|无字幕|无任何字幕|无文字|无花字|无屏幕文字|'
    r'\bno\s+subtitles?\b|\bno\s+captions?\b|\bno\s+text\b|\bno\s+on-?screen\s+text\b|'
    r'\btextless\b|\bwithout\s+(?:subtitles?|captions?|text)\b)',
    re.IGNORECASE,
)
_HAS_SUBTITLE_RE = re.compile(
    r'(醒目字幕|烧录字幕|屏幕字幕|加字幕|字幕显示|花字字幕|'
    r'\bburned[\s-]?in\s+subtitles?\b|\badd\s+subtitles?\b|\bon-?screen\s+subtitles?\b|\bwith\s+subtitles?\b|\bbold\s+captions?\b)',
    re.IGNORECASE,
)
_NO_DIALOGUE_RE = re.compile(
    r'(无对白|无台词|无旁白|无人声|\bno\s+dialogue\b|\bno\s+speech\b|\bno\s+voiceover\b|\bno\s+narration\b|\bwithout\s+dialogue\b)',
    re.IGNORECASE,
)
_SINGLE_SHOT_RE = re.compile(
    r'(单镜到底|一镜到底|全程无硬切|无硬切|单镜连续|单镜跟拍|单镜低位|'
    r'\bone[\s-]?take\b|\bsingle\s+continuous\s+shot\b|\bno\s+cuts\b|\bno\s+hard\s+cuts\b)',
    re.IGNORECASE,
)
_HARD_CUT_WORD_RE = re.compile(
    r'(?<!无)(?<!不)(?<!禁)(?<!非)(?:硬切|切至|切到|切换镜头|跳切|\bhard\s+cut\b|\bcut\s+to\b)',
    re.IGNORECASE,
)

# Handedness (holding/wielding prop; excludes empty-hand balance descriptions like "空左手后甩")
_RIGHT_HAND_HOLD_RE = re.compile(
    r'(?<!空)(?:右手(?:始终)?(?:紧握|握|持|挥|拿|扣紧|举|抓|提|托)|右手腕(?:全力)?挥|'
    r'\bright\s+hand\s+(?:holds?|grips?|swings?|carries?|wields?)\b)',
    re.IGNORECASE,
)
_LEFT_HAND_HOLD_RE = re.compile(
    r'(?<!空)(?:左手(?:始终)?(?:紧握|握|持|挥|拿|扣紧|举|抓|提|托)|左手腕(?:全力)?挥|'
    r'\bleft\s+hand\s+(?:holds?|grips?|swings?|carries?|wields?)\b)',
    re.IGNORECASE,
)
_NO_HAND_SWITCH_RE = re.compile(r'(不换手|禁止换手|勿换手|\bno\s+hand\s+switch\b|\bdo\s+not\s+switch\s+hands?\b)', re.IGNORECASE)
_HAND_SWITCH_RE = re.compile(r'(?<!不)(?<!禁)(?<!勿)(?<!无)(?:换手|换左手|换右手|\bswitch(?:es|ing)?\s+hands?\b)', re.IGNORECASE)

# Spatial motion direction vectors (supports optional "画面" prefix and optional "方" suffix)
_DIR_L_TO_R_RE = re.compile(
    r'(从左向?右方?|自左向?右方?|由左向?右方?|'
    r'(?:自|从|由)?(?:画面)?左前方?(?:斜射|飞射|射|冲)?(?:向|至|到)(?:画面)?右后方?|'
    r'(?:自|从|由)?(?:画面)?左后方?(?:斜射|飞射|射|冲)?(?:向|至|到)(?:画面)?右前方?|'
    r'左\s*(?:→|->)\s*右|\bleft\s+to\s+right\b|\bL\s*->\s*R\b)',
    re.IGNORECASE,
)
_DIR_R_TO_L_RE = re.compile(
    r'(从右向?左方?|自右向?左方?|由右向?左方?|'
    r'(?:自|从|由)?(?:画面)?右后方?(?:斜射|飞射|射|冲)?(?:向|至|到)(?:画面)?左前方?|'
    r'(?:自|从|由)?(?:画面)?右前方?(?:斜射|飞射|射|冲)?(?:向|至|到)(?:画面)?左后方?|'
    r'右\s*(?:→|->)\s*左|\bright\s+to\s+left\b|\bR\s*->\s*L\b)',
    re.IGNORECASE,
)

# Explicit uniqueness & count/ordinal locks
_COUNT_LOCK_RE = re.compile(
    r'(唯一|只有一[把个只枚根道条辆件张]|仅一[把个只枚根道条辆件张]|不重复插\S{1,4}|\bsingle\s+(?:prop|weapon|subject)\b)',
    re.IGNORECASE,
)
_NUM_CLASSIFIER_RE = re.compile(
    r'(?<![一二两三四五六七八九十零\d])(一|二|两|三|四|五|六|七|八|九|十|\d+)\s*(枚|把|道|支|根|辆|架|发|颗|张|座|扇|盏)',
)
_ORDINAL_CLASSIFIER_RE = re.compile(
    r'(首|第一|第二|第三|第四|第五|第\d+)\s*(枚|把|道|支|根|辆|架|发|颗)',
)
_ZH_NUM_MAP = {
    '一': 1, '首': 1, '第一': 1,
    '二': 2, '两': 2, '第二': 2,
    '三': 3, '第三': 3,
    '四': 4, '第四': 4,
    '五': 5, '第五': 5,
    '六': 6, '七': 7, '八': 8, '九': 9, '十': 10,
}

# Timeline parsing regexes (never consume preceding delimiter such as '】' or '。')
# Supports explicit MM:SS (e.g. [00:08–00:20], 0:03-0:06) and decimal/integer seconds (e.g. 0–0.7s, 0至0.7秒)
# without ever splitting 00:20 into "00" + ":" or confusing aspect ratios like 16:9.
_BRACKET_TITLE_RE = re.compile(r'【[^】\n]{1,60}】')
_UNCLOSED_BRACKET_TITLE_RE = re.compile(r'【[^】\n]{1,40}(?=\s+\d)')
_TIME_TOKEN_PAT = r'(?:(?P<{p}mm>\d{{1,2}}):(?P<{p}ss>[0-5]\d(?:\.\d+)?)(?!\d)|(?P<{p}sec>\d+(?:\.\d+)?))'
_TIME_RANGE_ANY_RE = re.compile(
    r'(?<![\d.A-Za-z:])'
    r'(?P<lbr>\[)?'
    + _TIME_TOKEN_PAT.format(p='s_')
    + r'\s*(?P<s_unit>s|sec|secs|秒)?'
    + r'\s*(?P<sep>[-–—~]|至|到)\s*'
    + _TIME_TOKEN_PAT.format(p='e_')
    + r'\s*(?P<e_unit>s|sec|secs|秒)?'
    + r'(?P<rbr>\])?'
    + r'(?P<colon>\s*(?:：|:(?!\d)))?',
    re.IGNORECASE,
)
_TIME_POINT_RE = re.compile(
    r'(?<![\d.A-Za-z:])(?:(?P<mm>\d{1,2}):(?P<ss>[0-5]\d(?:\.\d+)?)(?!\d)|(?P<sec>\d+(?:\.\d+)?)\s*(?P<unit>s(?![A-Za-z])|秒))',
    re.IGNORECASE,
)
_PARALLEL_TRACK_SPLIT_RE = re.compile(
    r'(?:\n\s*\n+|(?<=\n)(?=(?:景别机位|纵深层次|主光材质|动作因果(?:与支撑)?|声音时间线|光影(?:与色彩)?|画面光色|全程采用|运镜(?:与机位)?|声音(?:与画面)?)[：:]?)|(?=【[^】\n]{1,40}】))',
    re.IGNORECASE,
)
_NON_ACTION_RECAP_TRACK_RE = re.compile(
    r'^(?:光影|画面光色|主光材质|声音|全程采用|运镜|纵深层次|景别机位|【(?:光色|材质|声音|音频|画面|约束|空间|参考图))',
)
_DURATION_PREFIX_RE = re.compile(
    r'(?:约|持续|长达|总长|全长|时长|共|每|每拍|停顿|定格|冻结|拉长为|拉长至|维持|保持|缓冲|间隔|延时|延迟|耗时|用时|相隔|每隔|不足|超过|大于|小于|留足|约有|'
    r'\b(?:for|within|about|around|lasts?|lasting|of|takes?|over|under)\s+)$',
    re.IGNORECASE,
)
_DURATION_SUFFIX_RE = re.compile(
    r'^(?:\s*(?:短镜|镜头|短片|视频|分拍|钟|以内|内|左右|上下|以上|以下|长|时间|单镜|一镜|连拍|长镜|动作镜|成片|全片|片长|'
    r'clip|shot|video|long|duration|freeze|stall|pause)\b)',
    re.IGNORECASE,
)

# Feedback authorization parsing (strictly rejects negated phrases like "不要换手/别改方向")
_CLAUSE_SPLIT_RE = re.compile(r'[，,。；;！!？?\n]+')
_NEGATION_RE = re.compile(
    r'(不要|别|禁止|切勿|严禁|勿|不能|不可|不许|不准|不改|不换|不反|不镜像|未授权|保持不|维持原|'
    r"\bdo\s+not\b|\bdon'?t\b|\bnever\b|\bavoid\b|\bno\s+flip\b|\bno\s+mirror\b|\bkeep\s+the\s+same\b)",
    re.IGNORECASE,
)
_AUTH_DIR_CHANGE_RE = re.compile(
    r'(改为从右向?左|改为从左向?右|改成反向|方向改为|方向改成|请改方向|允许改方向|允许反向|允许镜像|'
    r'反向调整|镜像翻转|\bflip\s+direction\b|\breverse\s+direction\b|\bmirror\s+direction\b|\bchange\s+direction\s+to\b)',
    re.IGNORECASE,
)
_AUTH_HAND_CHANGE_RE = re.compile(
    r'(改为左手|改为右手|换成左手|换成右手|改用左手|改用右手|请换手|允许换手|改换手|'
    r'\bswitch\s+to\s+(?:left|right)\s+hand\b|\bchange\s+hand\s+to\b|\bswitch\s+hands?\b)',
    re.IGNORECASE,
)


def strip_quoted_dialogue(text: str) -> str:
    return _QUOTED_TEXT_RE.sub(' ', str(text or ''))


def extract_quoted_texts(text: str) -> list[str]:
    out: list[str] = []
    for groups in _QUOTED_TEXT_RE.findall(str(text or '')):
        val = next((g for g in groups if g), '').strip()
        if val:
            out.append(val)
    return out


def extract_ref_slots(text: str) -> list[dict[str, Any]]:
    """Extract boundary-safe reference/placeholder tokens with normalized kind and index."""
    kind_map = {
        '@image': 'image', '@图片': 'image',
        '@video': 'video', '@视频': 'video',
        '@audio': 'audio', '@音频': 'audio',
        '@element': 'element', '@元素': 'element',
    }
    slots: list[dict[str, Any]] = []
    for m in _REF_SLOT_BOUNDARY_RE.finditer(str(text or '')):
        raw = m.group(0)
        if m.group('brace'):
            slots.append({
                'token': raw,
                'norm_token': re.sub(r'\s+', ' ', raw).lower(),
                'kind': 'placeholder',
                'index': None,
            })
        else:
            k_raw = m.group('kind')
            idx = int(m.group('idx'))
            slots.append({
                'token': raw,
                'norm_token': f'{k_raw.lower()}{idx}',
                'kind': kind_map.get(k_raw.lower(), k_raw.lower()),
                'index': idx,
            })
    return slots


def _has_positive_mention(text: str, pos_re: re.Pattern[str], neg_re: re.Pattern[str]) -> bool:
    stripped = neg_re.sub(' ', text)
    return bool(pos_re.search(stripped))


def parse_feedback_authorizations(
    feedback: str | None = None,
    review: dict[str, Any] | None = None,
) -> dict[str, bool]:
    """Determine explicit authorization for direction or handedness changes, guarding against negation traps."""
    rev = review if isinstance(review, dict) else {}
    allow_dir = bool(rev.get('allow_direction_change'))
    allow_hand = bool(rev.get('allow_handedness_change'))
    fb = str(feedback or '').strip()
    if fb:
        for clause in _CLAUSE_SPLIT_RE.split(fb):
            c = clause.strip()
            if not c:
                continue
            if _NEGATION_RE.search(c):
                continue
            if _AUTH_DIR_CHANGE_RE.search(c):
                allow_dir = True
            if _AUTH_HAND_CHANGE_RE.search(c):
                allow_hand = True
    return {
        'allow_direction_change': allow_dir,
        'allow_handedness_change': allow_hand,
    }


def _spans_overlap(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    for s, e in spans:
        if start < e and end > s:
            return True
    return False


def _parse_time_val(mm_str: str | None, ss_str: str | None, sec_str: str | None) -> tuple[float, str]:
    if mm_str is not None and ss_str is not None:
        return int(mm_str) * 60.0 + float(ss_str), f'{mm_str}:{ss_str}'
    return float(sec_str or '0'), str(sec_str or '0')


def _compute_track_spans(raw: str) -> list[tuple[int, int]]:
    """Split text into independent logical timeline tracks (paragraphs, dimension lines, or 【...】 blocks)."""
    boundaries = [0]
    for m in _PARALLEL_TRACK_SPLIT_RE.finditer(raw):
        pos = m.end()
        if pos > boundaries[-1] and pos < len(raw):
            boundaries.append(pos)
    boundaries.append(len(raw))
    return [(boundaries[i], boundaries[i + 1]) for i in range(len(boundaries) - 1)]


def _track_index_for(pos: int, track_spans: list[tuple[int, int]]) -> int:
    for idx, (s, e) in enumerate(track_spans):
        if s <= pos < e:
            return idx
    return max(0, len(track_spans) - 1)


def parse_timeline(text: str, *, duration: float | None = None) -> dict[str, Any]:
    """Parse Chinese/English beat time ranges and absolute second anchors and validate timeline integrity."""
    raw = str(text or '')
    bracket_spans = [(m.start(), m.end()) for m in _BRACKET_TITLE_RE.finditer(raw)]
    bracket_spans.extend((m.start(), m.end()) for m in _UNCLOSED_BRACKET_TITLE_RE.finditer(raw))
    quote_spans = [(m.start(), m.end()) for m in _QUOTED_TEXT_RE.finditer(raw)]
    track_spans = _compute_track_spans(raw)

    segments: list[dict[str, Any]] = []
    inline_ranges: list[dict[str, Any]] = []
    all_range_spans: list[tuple[int, int]] = []

    for m in _TIME_RANGE_ANY_RE.finditer(raw):
        if _spans_overlap(m.start(), m.end(), bracket_spans) or _spans_overlap(m.start(), m.end(), quote_spans):
            continue
        s_mm, s_ss, s_sec = m.group('s_mm'), m.group('s_ss'), m.group('s_sec')
        e_mm, e_ss, e_sec = m.group('e_mm'), m.group('e_ss'), m.group('e_sec')
        s_unit = m.group('s_unit') or ''
        e_unit = m.group('e_unit') or ''
        has_mmss = (s_mm is not None) or (e_mm is not None)
        has_unit = bool(s_unit or e_unit)
        colon = m.group('colon') or ''
        has_brackets = bool(m.group('lbr') and m.group('rbr'))
        # Require explicit time unit, mm:ss prefix, or decimal seconds (prevents matching "1-2帧" or "2-3个")
        after_tail = raw[m.end():min(len(raw), m.end() + 8)]
        if not has_unit and not has_mmss:
            if not colon and not has_brackets:
                continue
            if '.' not in (s_sec or '') and '.' not in (e_sec or ''):
                continue
        if re.match(r'^\s*(?:帧|倍|档|级|张|把|枚|个|次|步|人|块|道|套|篇|集|部|镜|fps|px|mm)\b', after_tail, re.IGNORECASE):
            continue

        start_val, start_str = _parse_time_val(s_mm, s_ss, s_sec)
        end_val, end_str = _parse_time_val(e_mm, e_ss, e_sec)
        token_raw = raw[m.start():m.end() - len(colon)]
        all_range_spans.append((m.start(), m.end()))

        prev_ch = raw[m.start() - 1] if m.start() > 0 else ''
        at_header_boundary = (m.start() == 0) or (prev_ch in '。\n；;】 \t，,：:')
        after_ch = raw[m.end():m.end() + 1]
        is_header = bool(
            at_header_boundary
            and (colon or has_brackets or (has_unit and after_ch in ('，', ',', ' ')))
        )
        t_idx = _track_index_for(m.start(), track_spans)
        rec = {
            'start_s': start_val,
            'end_s': end_val,
            'start_str': start_str,
            'end_str': end_str,
            'sep': m.group('sep'),
            'unit': e_unit or s_unit or ('' if has_mmss else 's'),
            'colon': colon,
            'header_start': m.start(),
            'header_end': m.end(),
            'token': token_raw,
            'track_index': t_idx,
            'is_bracketed': has_brackets,
            'is_mmss': has_mmss,
            'has_colon': bool(colon),
        }
        if is_header:
            segments.append(rec)
        else:
            inline_ranges.append(rec)

    # Group segments by logical track to compute clean body spans (never crossing into another parallel track)
    tail_boundary = len(raw)
    if segments:
        last_seg = segments[-1]
        last_track_end = track_spans[last_seg['track_index']][1]
        tail_m = re.search(r'(【(?:声音|音频|画面|约束|禁止)[^】]*】)', raw[last_seg['header_end']:last_track_end])
        if tail_m:
            tail_boundary = last_seg['header_end'] + tail_m.start()
        else:
            tail_boundary = last_track_end
        for idx, seg in enumerate(segments):
            t_end = track_spans[seg['track_index']][1]
            if idx + 1 < len(segments) and segments[idx + 1]['track_index'] == seg['track_index']:
                body_end = segments[idx + 1]['header_start']
            else:
                body_end = min(t_end, tail_boundary) if idx == len(segments) - 1 else t_end
            seg['body_start'] = seg['header_end']
            seg['body_end'] = body_end
            seg['body'] = raw[seg['body_start']:body_end]
            seg['points'] = []

    # Extract absolute point timestamps (skipping ALL range spans, 【...】 titles, quotes, and duration phrases)
    points: list[dict[str, Any]] = []
    for m in _TIME_POINT_RE.finditer(raw):
        if (
            _spans_overlap(m.start(), m.end(), all_range_spans)
            or _spans_overlap(m.start(), m.end(), bracket_spans)
            or _spans_overlap(m.start(), m.end(), quote_spans)
        ):
            continue
        before_ctx = raw[max(0, m.start() - 16):m.start()]
        after_ctx = raw[m.end():min(len(raw), m.end() + 16)]
        if _DURATION_PREFIX_RE.search(before_ctx):
            continue
        if _DURATION_SUFFIX_RE.search(after_ctx):
            continue
        val, _ = _parse_time_val(m.group('mm'), m.group('ss'), m.group('sec'))
        # Skip opening clip-duration declaration like "5秒单镜到底" or "手绘黏土定格动画，8秒，小狐狸..."
        if m.start() < 48 and duration is not None and abs(val - float(duration)) <= 0.05 and not m.group('mm'):
            continue
        if not segments and m.start() < 40 and re.match(r'^\s*[，,]\s*', after_ctx) and not m.group('mm'):
            continue

        t_idx = _track_index_for(m.start(), track_spans)
        seg_idx = None
        for idx, seg in enumerate(segments):
            if seg['body_start'] <= m.start() < seg['body_end']:
                seg_idx = idx
                break
        pt = {
            'time_s': val,
            'token': m.group(0),
            'start': m.start(),
            'end': m.end(),
            'segment_index': seg_idx,
            'track_index': t_idx,
        }
        points.append(pt)
        if seg_idx is not None:
            segments[seg_idx]['points'].append(pt)

    # Validate timeline integrity per logical track (avoids false positives across parallel dimension tracks)
    issues: list[dict[str, Any]] = []
    eps = 0.05
    dur_val = float(duration) if duration is not None and float(duration) > 0 else None
    oob_limit = (dur_val + max(0.25, dur_val * 0.05)) if dur_val is not None else None

    all_ranges = sorted(segments + inline_ranges, key=lambda r: r['header_start'])
    ranges_by_track: dict[int, list[dict[str, Any]]] = {}
    for r in all_ranges:
        ranges_by_track.setdefault(r['track_index'], []).append(r)

    for t_idx, t_ranges in ranges_by_track.items():
        track_head = raw[track_spans[t_idx][0]:track_spans[t_idx][0] + 24].strip()
        is_sound_or_parallel_overlay = track_head.startswith(('声音时间线', '音轨', '音效时间线'))
        for i, seg in enumerate(t_ranges):
            if seg['start_s'] > seg['end_s'] + 1e-6:
                issues.append({
                    'code': 'timeline_inversion',
                    'detail': f"时间段 {seg['token']} 起始时间晚于结束时间（{seg['start_s']:g}s > {seg['end_s']:g}s）。",
                })
            if i > 0:
                prev = t_ranges[i - 1]
                if seg['start_s'] < prev['start_s'] - 1e-6:
                    issues.append({
                        'code': 'timeline_inversion',
                        'detail': f"时间段顺序倒置：{seg['token']} 位于 {prev['token']} 之后。",
                    })
                elif not is_sound_or_parallel_overlay and seg['start_s'] < prev['end_s'] - eps:
                    issues.append({
                        'code': 'timeline_overlap',
                        'detail': f"时间段重叠：{prev['token']} 与 {seg['token']} 存在重叠区间。",
                    })
            if oob_limit is not None and (seg['end_s'] > oob_limit or seg['start_s'] > oob_limit):
                issues.append({
                    'code': 'timeline_out_of_bounds',
                    'detail': f"时间段 {seg['token']} 超出设定时长 {dur_val:g}s。",
                })

    for seg in segments:
        prev_pt: dict[str, Any] | None = None
        for pt in seg['points']:
            if pt['time_s'] < seg['start_s'] - eps or pt['time_s'] > seg['end_s'] + eps:
                issues.append({
                    'code': 'timeline_inversion',
                    'detail': f"分段 {seg['token']} 内出现越界/倒置时间锚点 {pt['token']}。",
                })
            if prev_pt is not None and pt['time_s'] < prev_pt['time_s'] - eps:
                issues.append({
                    'code': 'timeline_inversion',
                    'detail': f"分段 {seg['token']} 内时间锚点非单调：{prev_pt['token']} 后出现 {pt['token']}。",
                })
            prev_pt = pt

    # Per-track monotonic & bounds check on point anchors (skip non-action recap tracks like lighting/camera notes)
    points_by_track: dict[int, list[dict[str, Any]]] = {}
    for pt in points:
        points_by_track.setdefault(pt['track_index'], []).append(pt)
    for t_idx, t_pts in points_by_track.items():
        track_head = raw[track_spans[t_idx][0]:track_spans[t_idx][0] + 24].strip()
        is_recap_track = bool(_NON_ACTION_RECAP_TRACK_RE.match(track_head)) and t_idx not in {s['track_index'] for s in segments}
        prev_pt_t: dict[str, Any] | None = None
        for pt in t_pts:
            if oob_limit is not None and pt['time_s'] > oob_limit:
                issues.append({
                    'code': 'timeline_out_of_bounds',
                    'detail': f"时间锚点 {pt['token']} 超出设定时长 {dur_val:g}s。",
                })
            if not is_recap_track and prev_pt_t is not None and pt['time_s'] < prev_pt_t['time_s'] - eps:
                issues.append({
                    'code': 'timeline_inversion',
                    'detail': f"时间锚点顺序倒置：{prev_pt_t['token']} 后出现 {pt['token']}。",
                })
            prev_pt_t = pt

    # Deduplicate identical issue details
    dedup_issues: list[dict[str, Any]] = []
    seen_i: set[tuple[str, str]] = set()
    for it in issues:
        k = (it['code'], it['detail'])
        if k not in seen_i:
            seen_i.add(k)
            dedup_issues.append(it)

    all_seg_for_bounds = all_ranges or []
    return {
        'segments': segments,
        'all_ranges': [{'start_s': r['start_s'], 'end_s': r['end_s']} for r in all_seg_for_bounds],
        'points': points,
        'issues': dedup_issues,
        'start_s': all_seg_for_bounds[0]['start_s'] if all_seg_for_bounds else (points[0]['time_s'] if points else None),
        'end_s': all_seg_for_bounds[-1]['end_s'] if all_seg_for_bounds else (points[-1]['time_s'] if points else None),
        'tail_boundary': tail_boundary,
        'track_count': len(ranges_by_track),
    }


def _normalize_count_val(tok: str) -> int | None:
    t = str(tok or '').strip()
    if t in _ZH_NUM_MAP:
        return _ZH_NUM_MAP[t]
    if t.isdigit():
        return int(t)
    if t.startswith('第') and t[1:].isdigit():
        return int(t[1:])
    return None


def _extract_count_locks(text: str, *, exclude_substrings: list[str] | None = None) -> dict[str, Any]:
    """Extract uniqueness locks and explicit count+classifier pairs from unquoted text."""
    work = strip_quoted_dialogue(text)
    for sub in (exclude_substrings or []):
        if sub:
            work = work.replace(sub, ' ')
    unique_tokens = list(dict.fromkeys(m.group(0) for m in _COUNT_LOCK_RE.finditer(work)))
    counts: Counter[tuple[int, str]] = Counter()
    for m in _NUM_CLASSIFIER_RE.finditer(work):
        n = _normalize_count_val(m.group(1))
        if n is not None:
            counts[(n, m.group(2))] += 1
    ordinals: Counter[tuple[int, str]] = Counter()
    for m in _ORDINAL_CLASSIFIER_RE.finditer(work):
        n = _normalize_count_val(m.group(1))
        if n is not None:
            ordinals[(n, m.group(2))] += 1
    return {
        'unique_tokens': unique_tokens,
        'counts': counts,
        'ordinals': ordinals,
    }


def verify_semantic_constraints(
    original_prompt: str,
    candidate_prompt: str,
    *,
    refs: list[Any] | None = None,
    is_video: bool = False,
    model: str | None = None,
    medium: str | None = None,
    duration: float | None = None,
    aspect: str | None = None,
    keep_phrases: list[str] | None = None,
    allow_direction_change: bool = False,
    allow_handedness_change: bool = False,
    authorized_edits: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Verify candidate prompt preserves hard constraints, boundaries, counts, timeline, and polarity."""
    orig = str(original_prompt or '').strip()
    cand = str(candidate_prompt or '').strip()
    violations: list[dict[str, Any]] = []

    scope_note = (
        'Deterministic verification protects boundary-exact reference slots (@ImageN/@图片N), '
        'quoted copy, MJ flags, polarity (ZH/EN no-BGM/no-subtitle/no-dialogue/single-shot), '
        'handedness, motion direction, explicit count/ordinal locks, timeline monotonicity/bounds, '
        'user keep phrases, and prompt_guard blockers; open-ended creative nuance still requires human review.'
    )

    if not cand:
        violations.append({'code': 'empty_candidate', 'detail': 'Candidate prompt is empty.'})
        return {'passed': False, 'violations': violations, 'guard_blockers': [], 'scope_note': scope_note}

    # Collect substrings explicitly replaced by authorized review.edits
    replaced_before = [
        str(ed.get('before') or '')
        for ed in (authorized_edits or [])
        if isinstance(ed, dict) and str(ed.get('before') or '')
    ]

    # 1. Boundary-exact reference slots & placeholders (@Image1 != @Image10, @图片1 vs @Image1)
    orig_slots = extract_ref_slots(orig)
    cand_slots = extract_ref_slots(cand)
    orig_norm_set = {s['norm_token']: s['token'] for s in orig_slots}
    cand_norm_set = {s['norm_token']: s['token'] for s in cand_slots}

    for norm_tok, raw_tok in orig_norm_set.items():
        if norm_tok not in cand_norm_set:
            violations.append({
                'code': 'missing_ref_slot',
                'token': raw_tok,
                'detail': f'Missing required reference/placeholder token {raw_tok}.',
            })
    for norm_tok, raw_tok in cand_norm_set.items():
        if norm_tok not in orig_norm_set:
            violations.append({
                'code': 'unexpected_ref_slot',
                'token': raw_tok,
                'detail': f'Candidate introduced ungrounded or drifted reference slot {raw_tok}.',
            })

    # 2. Quoted dialogue & exact on-screen copy
    orig_quotes = extract_quoted_texts(orig)
    for q in orig_quotes:
        if any(q in b for b in replaced_before):
            continue
        if q not in cand:
            violations.append({
                'code': 'missing_quoted_text',
                'token': q,
                'detail': f'Missing exact quoted text "{q}".',
            })

    # 3. Midjourney native flags (boundary-safe)
    orig_flags = list(dict.fromkeys(re.sub(r'\s+', ' ', m.strip()) for m in _MJ_FLAG_RE.findall(orig)))
    cand_flags_low = {re.sub(r'\s+', ' ', m.strip()).lower() for m in _MJ_FLAG_RE.findall(cand)}
    for fl in orig_flags:
        if fl.lower() not in cand_flags_low:
            violations.append({
                'code': 'missing_mj_flag',
                'token': fl,
                'detail': f'Missing native flag {fl}.',
            })

    # 4. Negative & positive polarity (ZH + EN)
    orig_unquoted = strip_quoted_dialogue(orig)
    cand_unquoted = strip_quoted_dialogue(cand)

    if _NO_BGM_RE.search(orig_unquoted):
        if not _NO_BGM_RE.search(cand_unquoted) or _has_positive_mention(cand_unquoted, _HAS_BGM_RE, _NO_BGM_RE):
            violations.append({
                'code': 'polarity_reversal',
                'field': 'audio_bgm',
                'detail': 'Original requires no-BGM/no-music/diegetic audio, but candidate dropped or reversed it.',
            })
    elif _has_positive_mention(orig_unquoted, _HAS_BGM_RE, _NO_BGM_RE) and _NO_BGM_RE.search(cand_unquoted):
        violations.append({
            'code': 'polarity_reversal',
            'field': 'audio_bgm',
            'detail': 'Original explicitly requested music/BGM, but candidate inverted it to no-music.',
        })

    if _NO_SUBTITLE_RE.search(orig_unquoted):
        if not _NO_SUBTITLE_RE.search(cand_unquoted) or _has_positive_mention(cand_unquoted, _HAS_SUBTITLE_RE, _NO_SUBTITLE_RE):
            violations.append({
                'code': 'polarity_reversal',
                'field': 'clean_frame',
                'detail': 'Original requires textless/no-subtitle frame, but candidate dropped or reversed it.',
            })
    elif _has_positive_mention(orig_unquoted, _HAS_SUBTITLE_RE, _NO_SUBTITLE_RE) and _NO_SUBTITLE_RE.search(cand_unquoted):
        violations.append({
            'code': 'polarity_reversal',
            'field': 'clean_frame',
            'detail': 'Original requested subtitles/text, but candidate inverted it to textless/no-subtitle.',
        })

    if _NO_DIALOGUE_RE.search(orig_unquoted) and not _NO_DIALOGUE_RE.search(cand_unquoted):
        violations.append({
            'code': 'polarity_reversal',
            'field': 'no_dialogue',
            'detail': 'Original requires no dialogue/speech, but candidate dropped that constraint.',
        })

    if _SINGLE_SHOT_RE.search(orig_unquoted) and _HARD_CUT_WORD_RE.search(cand_unquoted):
        violations.append({
            'code': 'polarity_reversal',
            'field': 'single_shot',
            'detail': 'Original requires single continuous shot without hard cuts, but candidate introduced cut wording.',
        })

    # 5. Handedness preservation (reversal, omission, AND conflicting dual addition)
    if not allow_handedness_change:
        orig_r = bool(_RIGHT_HAND_HOLD_RE.search(orig_unquoted))
        orig_l = bool(_LEFT_HAND_HOLD_RE.search(orig_unquoted))
        cand_r = bool(_RIGHT_HAND_HOLD_RE.search(cand_unquoted))
        cand_l = bool(_LEFT_HAND_HOLD_RE.search(cand_unquoted))
        if orig_r and not orig_l:
            if cand_l and not cand_r:
                violations.append({'code': 'handedness_drift', 'subtype': 'reversal', 'detail': 'Original locks right-hand prop hold, but candidate flipped to left hand.'})
            elif not cand_r and not cand_l:
                violations.append({'code': 'handedness_drift', 'subtype': 'omission', 'detail': 'Original locks right-hand prop hold, but candidate omitted handedness.'})
            elif cand_r and cand_l:
                violations.append({'code': 'handedness_drift', 'subtype': 'conflict', 'detail': 'Original locks right-hand only, but candidate added conflicting left-hand hold.'})
        elif orig_l and not orig_r:
            if cand_r and not cand_l:
                violations.append({'code': 'handedness_drift', 'subtype': 'reversal', 'detail': 'Original locks left-hand prop hold, but candidate flipped to right hand.'})
            elif not cand_r and not cand_l:
                violations.append({'code': 'handedness_drift', 'subtype': 'omission', 'detail': 'Original locks left-hand prop hold, but candidate omitted handedness.'})
            elif cand_r and cand_l:
                violations.append({'code': 'handedness_drift', 'subtype': 'conflict', 'detail': 'Original locks left-hand only, but candidate added conflicting right-hand hold.'})
        if _NO_HAND_SWITCH_RE.search(orig_unquoted) and _HAND_SWITCH_RE.search(cand_unquoted):
            violations.append({'code': 'handedness_drift', 'subtype': 'conflict', 'detail': 'Original forbids switching hands, but candidate introduced hand-switch wording.'})

    # 6. Spatial motion direction preservation (reversal, omission, AND conflicting dual addition)
    if not allow_direction_change:
        orig_lr = bool(_DIR_L_TO_R_RE.search(orig_unquoted))
        orig_rl = bool(_DIR_R_TO_L_RE.search(orig_unquoted))
        cand_lr = bool(_DIR_L_TO_R_RE.search(cand_unquoted))
        cand_rl = bool(_DIR_R_TO_L_RE.search(cand_unquoted))
        if orig_lr and not orig_rl:
            if cand_rl and not cand_lr:
                violations.append({'code': 'direction_drift', 'subtype': 'reversal', 'detail': 'Original locks left-to-right trajectory, but candidate flipped to right-to-left.'})
            elif not cand_lr and not cand_rl:
                violations.append({'code': 'direction_drift', 'subtype': 'omission', 'detail': 'Original locks left-to-right trajectory, but candidate omitted spatial direction.'})
            elif cand_lr and cand_rl:
                violations.append({'code': 'direction_drift', 'subtype': 'conflict', 'detail': 'Original locks left-to-right trajectory, but candidate also added conflicting right-to-left direction.'})
        elif orig_rl and not orig_lr:
            if cand_lr and not cand_rl:
                violations.append({'code': 'direction_drift', 'subtype': 'reversal', 'detail': 'Original locks right-to-left trajectory, but candidate flipped to left-to-right.'})
            elif not cand_lr and not cand_rl:
                violations.append({'code': 'direction_drift', 'subtype': 'omission', 'detail': 'Original locks right-to-left trajectory, but candidate omitted spatial direction.'})
            elif cand_lr and cand_rl:
                violations.append({'code': 'direction_drift', 'subtype': 'conflict', 'detail': 'Original locks right-to-left trajectory, but candidate also added conflicting left-to-right direction.'})

    # 7. Explicit count / ordinal & uniqueness locks
    orig_counts = _extract_count_locks(orig, exclude_substrings=replaced_before)
    cand_counts = _extract_count_locks(cand)
    if orig_counts['unique_tokens'] and not cand_counts['unique_tokens']:
        violations.append({
            'code': 'count_lock_drift',
            'detail': f"Original uniqueness lock ({', '.join(orig_counts['unique_tokens'][:3])}) was dropped in candidate.",
        })
    for (num_val, cls_tok), orig_freq in orig_counts['counts'].items():
        if cand_counts['counts'][(num_val, cls_tok)] < orig_freq:
            violations.append({
                'code': 'count_lock_drift',
                'token': f'{num_val}{cls_tok}',
                'detail': f'Explicit quantity lock ({num_val}{cls_tok}) was dropped or altered in candidate.',
            })
    for (ord_val, cls_tok), orig_freq in orig_counts['ordinals'].items():
        if cand_counts['ordinals'][(ord_val, cls_tok)] < orig_freq:
            violations.append({
                'code': 'count_lock_drift',
                'token': f'第{ord_val}{cls_tok}',
                'detail': f'Explicit ordinal lock (第{ord_val}{cls_tok}) was dropped or altered in candidate.',
            })

    # 8. Timeline integrity & start/end boundary preservation
    orig_tl = parse_timeline(orig, duration=duration)
    cand_tl = parse_timeline(cand, duration=duration)
    orig_tl_set = {(it['code'], it['detail']) for it in orig_tl['issues']}
    for it in cand_tl['issues']:
        if (it['code'], it['detail']) not in orig_tl_set or cand != orig:
            # Always flag newly introduced timeline errors; if unchanged passthrough on pre-broken orig, don't false-reject identity
            if cand != orig or (it['code'], it['detail']) not in orig_tl_set:
                violations.append({'code': it['code'], 'detail': it['detail']})
    if orig_tl['segments'] and cand_tl['segments']:
        if abs(orig_tl['segments'][0]['start_s'] - cand_tl['segments'][0]['start_s']) > 0.05:
            violations.append({
                'code': 'timeline_boundary_drift',
                'detail': (
                    f"Timeline start shifted from {orig_tl['segments'][0]['start_s']:g}s "
                    f"to {cand_tl['segments'][0]['start_s']:g}s."
                ),
            })
        if abs(orig_tl['segments'][-1]['end_s'] - cand_tl['segments'][-1]['end_s']) > 0.05:
            violations.append({
                'code': 'timeline_boundary_drift',
                'detail': (
                    f"Timeline end shifted from {orig_tl['segments'][-1]['end_s']:g}s "
                    f"to {cand_tl['segments'][-1]['end_s']:g}s."
                ),
            })

    # 9. User-locked keep phrases
    for kp in (keep_phrases or []):
        phrase = str(kp or '').strip()
        if phrase and phrase not in cand:
            violations.append({
                'code': 'missing_locked_phrase',
                'token': phrase,
                'detail': f'User-locked phrase "{phrase}" was removed.',
            })

    # 10. Deterministic prompt_guard blocker check (zero I/O)
    guard = prompt_guard.lint_generation_blockers(
        cand,
        refs=refs,
        is_video=is_video,
        model=model,
        medium=medium,
        duration=duration,
        aspect=aspect,
    )
    for b in guard.get('blockers') or []:
        violations.append({'code': 'guard_blocker', 'detail': b})

    return {
        'passed': len(violations) == 0,
        'violations': violations,
        'guard_blockers': list(guard.get('blockers') or []),
        'scope_note': scope_note,
    }
