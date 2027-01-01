#!/usr/bin/env python3
"""Creative design review, editorial/sound/typography checks, and strict final delivery gate.

Stdlib + sibling runtime helpers only (no external packages, no network I/O).
Separates technical pass, rendered sample verification, and human/user final acceptance.
Never claims OCR on baked PNGs, never fabricates speech proof from subtitles,
and never lets deterministic hard errors be overridden by a one-line text note.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import statistics
from typing import Any

import file_hash
import revision_review
import runtime_common

CREATIVE_REVIEW_SCHEMA = 'openedit.creative_review.v1'
DELIVERY_RECEIPT_SCHEMA = 'openedit.delivery_receipt.v1'

VALID_VOICE_SOURCES: tuple[str, ...] = (
    'live_recording',
    'native_video_audio',
    'high_expressive_vo',
    'libtv_vo',
    'edge_tts',
    'piper_tts',
    'preview_tts',
    'patched_with_preview_tts',
    'silent_intentional',
)
FORBIDDEN_COMMERCIAL_VOICE_SOURCES: frozenset[str] = frozenset({
    'edge_tts',
    'piper_tts',
    'preview_tts',
    'patched_with_preview_tts',
})

REVIEW_ROLES: tuple[str, ...] = (
    'director',
    'cinematographer',
    'editor',
    'art_director',
    'sound_director',
    'audience',
)

_MAX_JSON_BYTES = 16 * 1024 * 1024

_FULL_MIX_OR_BGM_TRACKS = frozenset({
    'bgm', 'music', 'score', 'soundtrack', 'master', 'full_mix', 'mix', 'music_bed', 'backing',
})
_NON_SPEECH_AUDIO_TRACKS = frozenset({
    'bgm', 'music', 'score', 'soundtrack', 'sfx', 'foley', 'ambient', 'ambience', 'room_bridge', 'roomtone', 'atmo',
})

_AUDIO_BRIDGE_COMMIT_RE = re.compile(
    r'(?:声桥|衔接|先入|提前|延留|渐入|渐退|融退|过渡|延续|交叉|淡入|淡出|切入.*声|'
    r'\b(?:j[\s-]?cut|l[\s-]?cut|sound\s+bridge|audio\s+bridge|crossfade|lead|carry|pre[\s-]?lap|overlap)\b)',
    re.IGNORECASE,
)
_NO_AUDIO_BRIDGE_RE = re.compile(
    r'^(?:无声桥|没有声桥|不用声桥|不需要声桥|不加声桥|不做声桥|普通底噪|普通环境底噪|仅底噪|无|没有|'
    r'none|n/?a|no\s+(?:sound|audio)\s+bridge|plain\s+room\s*tone|hard\s*cut\s*only)\s*[。.!！]?$',
    re.IGNORECASE,
)
_VISUAL_TRANSITION_PROMISE_RE = re.compile(
    r'(?:叠化|溶解|淡入淡出|柔焦|渐隐|渐显|划像|遮罩转场|光学过渡|匹配切|转场|'
    r'\b(?:dissolve|blur_dissolve|cross\s*dissolve|wipe|match[\s-]?cut|whip|transition|fade)\b)',
    re.IGNORECASE,
)
_NO_VISUAL_TRANSITION_RE = re.compile(
    r'(?:不要|不用|不做|不加|无|没有)\s*(?:叠化|溶解|转场|过渡|淡入淡出)|'
    r'\b(?:no\s+(?:transition|dissolve|fade)|hard\s*cut\s*only)\b',
    re.IGNORECASE,
)
_CONNECTING_VISUAL_MEANS = frozenset({
    'transition', 'motion_handoff', 'overlay_transition', 'carried_element', 'shader_transition',
})
_EXPLICIT_FORBIDDEN_TTS_RE = re.compile(
    r'(?:\bedge[\s_-]?tts\b|\bpiper[\s_-]?tts\b|edge\s*临时配音|机械\s*tts|临时试听配音|zh-cn-[a-z]+neural)',
    re.IGNORECASE,
)
_PATCHED_PREVIEW_UNVERIFIED_RE = re.compile(
    r'(?:预演男声|预演配音|预演语音|单字修补|补字修音)',
    re.IGNORECASE,
)
_PLACEHOLDER_OR_SAMPLE_TEXT_RE = re.compile(
    r'(?:AI\s*辅助制作样片|AI\s*样片|占位文案|测试字幕|待替换|<DISPLAY\s+TEXT>|Lorem\s+ipsum|\bTODO\b|\bTBD\b)',
    re.IGNORECASE,
)
_PLACEHOLDER_REVIEW_NOTE_RE = re.compile(
    r'^(?:ok|okay|pass|passed|good|fine|yes|true|skip|skipped|none|n/?a|tbd|todo|通过|可以|没问题|无|略|行|好|同意|确认)\s*[。.!！]?$',
    re.IGNORECASE,
)
_PROVISIONAL_ACCEPTANCE_RE = re.compile(
    r'(?:暂定|先这样|暂且保留|先保留这版|暂不终审|未终审|待终审|先不算终版)',
    re.IGNORECASE,
)
_IMAGE_SUFFIXES = frozenset({'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp', '.tif', '.tiff'})
_STRIP_SPEECH_PUNCT_RE = re.compile(r'[\s\u3000，。！？、；：""\'\'「」『』（）()【】\[\],.!?;:\-_·—…]+')


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')


def _read_bounded_json(path: Path, max_bytes: int = _MAX_JSON_BYTES) -> dict[str, Any] | None:
    try:
        if path.is_symlink() or not path.is_file():
            return None
        if path.stat().st_size > max_bytes:
            return None
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _norm_speech(text: str) -> str:
    return _STRIP_SPEECH_PUNCT_RE.sub('', str(text or '')).lower()


def _parse_clip_note_field(clip: dict[str, Any], key: str) -> str:
    ed = clip.get('editorial') if isinstance(clip.get('editorial'), dict) else {}
    if ed.get(key):
        return str(ed[key]).strip()
    prefix = f'{key} ='
    for note in (clip.get('notes') or []):
        if isinstance(note, str) and note.strip().startswith(prefix):
            val = note.strip()[len(prefix):].strip()
            if val:
                return val
    return ''


def _extract_required_speech(clip: dict[str, Any]) -> list[str]:
    ed = clip.get('editorial') if isinstance(clip.get('editorial'), dict) else {}
    raw = ed.get('required_speech')
    if isinstance(raw, str) and raw.strip():
        return [raw.strip()]
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    return []


def _clip_label(clip: dict[str, Any], idx: int) -> str:
    ed = clip.get('editorial') if isinstance(clip.get('editorial'), dict) else {}
    if ed.get('shot_id'):
        return str(ed['shot_id']).strip()
    for note in (clip.get('notes') or []):
        if isinstance(note, str) and '/' in note and len(note.strip()) <= 40:
            return note.strip().split('/')[0].strip()
    return f'clip[{idx}]'


def _main_track_clips(plan: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    mt = str(plan.get('main_track') or 'video')
    clips = [c for c in (plan.get('clips') or []) if isinstance(c, dict) and str(c.get('track') or 'video') == mt]
    clips.sort(key=lambda c: float(c.get('start', 0.0)))
    return mt, clips


def _timeline_duration(plan: dict[str, Any]) -> float:
    ends = [float(c.get('start', 0.0)) + float(c.get('duration', 0.0)) for c in (plan.get('clips') or []) if isinstance(c, dict)]
    ends += [float(o.get('start', 0.0)) + float(o.get('duration', 0.0)) for o in (plan.get('overlays') or []) if isinstance(o, dict)]
    return max([0.1] + ends)


def _compute_visual_means_at_cut(
    plan: dict[str, Any],
    v1_clips: list[dict[str, Any]],
    idx: int,
    cut_time: float,
    total_dur: float,
    connection_qc: dict[str, Any] | None = None,
) -> tuple[list[str], float | None]:
    """Return strictly connecting visual means at cut prev(idx-1) -> curr(idx) by reusing connection_qc."""
    _ = (idx, total_dur)
    conn = connection_qc
    if not isinstance(conn, dict):
        import audit_project
        conn = audit_project._analyze_connection_qc(plan, v1_clips)
    if isinstance(conn, dict):
        per_cut = conn.get('per_cut') or []
        for entry in per_cut:
            if isinstance(entry, dict) and abs(float(entry.get('time', -999)) - cut_time) <= 0.02:
                raw_means = list(entry.get('means') or [])
                # Only real connecting visual means count (accent with hard=True is NOT a connection!)
                means = [] if entry.get('hard') else sorted(m for m in raw_means if m in _CONNECTING_VISUAL_MEANS)
                jump = None
                for j in (conn.get('jarring_hard_cuts') or []):
                    if isinstance(j, dict) and abs(float(j.get('time', -999)) - cut_time) <= 0.02:
                        jump = float(j.get('cut_jump'))
                        break
                return means, jump
    return [], None


def _analyze_audio_bridge_at_cut(
    plan: dict[str, Any],
    cut_time: float,
    total_dur: float,
    planned_track: str = '',
    *,
    probes: dict[str, Any] | None = None,
    export_probe: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Verify whether a dedicated, audible audio track genuinely spans across cut_time (never full mix/BGM)."""
    export_cfg = plan.get('export') if isinstance(plan.get('export'), dict) else {}
    export_audio_enabled = (export_cfg.get('audio', True) is not False) and (
        (export_probe or {}).get('has_audio', True) is not False
    )
    if not export_audio_enabled:
        return {
            'verified': False,
            'dedicated_tracks': [],
            'premixed_or_bgm_tracks': [],
            'grazed_only_tracks': [],
            'planned_track': planned_track or None,
            'planned_track_matched': False if planned_track else None,
            'premixed_unverifiable': False,
            'export_audio_disabled': True,
        }

    audios = [a for a in (plan.get('audio') or []) if isinstance(a, dict)]
    probe_map = probes if isinstance(probes, dict) else {}
    dedicated_tracks: list[str] = []
    premixed_tracks: list[str] = []
    grazed_tracks: list[str] = []
    planned_track_matched = False

    fps = float((plan.get('canvas') or {}).get('fps') or 24.0)
    frame_s = 1.0 / max(1.0, fps)
    # Margin required on BOTH sides of cut (>= 2 frames)
    margin = max(0.06, 2.0 * frame_s)
    full_span_thresh = max(0.80 * total_dur, total_dur - 0.35) if total_dur <= 10.0 else 0.80 * total_dur

    for item in audios:
        vol = float(item.get('volume', 1.0))
        if vol <= 0.0:
            continue
        pinfo = probe_map.get(item.get('path')) or {}
        if pinfo and pinfo.get('has_audio') is False:
            continue
        s0 = float(item.get('start', 0.0))
        d0 = float(item.get('duration', 0.0))
        e0 = s0 + d0
        tr = str(item.get('track') or 'voice').strip()
        tr_low = tr.lower()
        is_planned = bool(planned_track and tr == planned_track)

        spans_both = (s0 <= cut_time - margin) and (e0 >= cut_time + margin)
        grazes = (not spans_both) and (s0 <= cut_time + 0.05) and (e0 >= cut_time - 0.05)

        if spans_both:
            # Full-length tracks and BGM/mix tracks NEVER qualify as dedicated sound bridges even if named in bridge_track!
            is_full_or_bgm = (d0 >= full_span_thresh) or (tr_low in _FULL_MIX_OR_BGM_TRACKS)
            if is_full_or_bgm:
                if tr not in premixed_tracks:
                    premixed_tracks.append(tr)
            else:
                if tr not in dedicated_tracks:
                    dedicated_tracks.append(tr)
                if is_planned:
                    planned_track_matched = True
        elif grazes and (is_planned or tr_low not in _FULL_MIX_OR_BGM_TRACKS):
            if tr not in grazed_tracks:
                grazed_tracks.append(tr)

    if planned_track:
        verified = planned_track_matched
    else:
        verified = bool(dedicated_tracks)

    return {
        'verified': verified,
        'dedicated_tracks': dedicated_tracks,
        'premixed_or_bgm_tracks': premixed_tracks,
        'grazed_only_tracks': grazed_tracks,
        'planned_track': planned_track or None,
        'planned_track_matched': planned_track_matched if planned_track else None,
        'premixed_unverifiable': bool(not verified and premixed_tracks),
    }


def _cues_match_report(cues: list[dict[str, Any]], rep_doc: dict[str, Any], filename: str) -> bool:
    """Verify sibling transcript-report.json genuinely produced the supplied transcript file."""
    files_map = rep_doc.get('files')
    if not isinstance(files_map, dict) or filename not in files_map:
        return False
    segs = [s for s in (rep_doc.get('segments') or []) if isinstance(s, dict) and str(s.get('text') or '').strip()]
    if not segs and not cues:
        return True
    if not cues or not segs:
        return False
    # Exact segment-level match (transcript.json or 字幕.srt)
    if len(cues) == len(segs):
        all_ok = True
        for c, s in zip(cues, segs):
            if _norm_speech(c['text']) != _norm_speech(s.get('text') or ''):
                all_ok = False
                break
            if abs(float(c['start']) - float(s.get('start') or 0.0)) > 0.15 or abs(float(c['end']) - float(s.get('end') or 0.0)) > 0.15:
                all_ok = False
                break
        if all_ok:
            return True
    # Word-level SRT produced alongside transcript-report.json: joined text & time envelope must match
    if filename.lower().endswith('.srt'):
        rep_text = _norm_speech(rep_doc.get('text_all') or ''.join(str(s.get('text') or '') for s in segs))
        cue_text = _norm_speech(''.join(c['text'] for c in cues))
        if rep_text and cue_text == rep_text:
            rep_s0 = min(float(s.get('start') or 0.0) for s in segs)
            rep_e1 = max(float(s.get('end') or 0.0) for s in segs)
            if abs(cues[0]['start'] - rep_s0) <= 0.5 and abs(cues[-1]['end'] - rep_e1) <= 0.5:
                return True
    return False


def _load_verified_transcript(
    transcript_path: str | Path | None,
    export_probe: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Load external transcript JSON/SRT ONLY via audit_project._load_speech_cues and require export SHA-256 match."""
    if not transcript_path:
        return {'provided': False, 'binding': 'none', 'cues': [], 'warning': None}
    raw_tp = Path(str(transcript_path)).expanduser()
    if raw_tp.is_symlink() or not raw_tp.is_file():
        return {'provided': True, 'binding': 'missing_file', 'cues': [], 'warning': f'转写文件不存在或为符号链接：{raw_tp}'}
    tp = raw_tp.resolve()

    exp_sha = str((export_probe or {}).get('sha256') or '').strip().lower()
    recorded_sha = ''
    try:
        import audit_project
        # Pass empty plan {} so _load_speech_cues NEVER falls back to plan captions!
        cues, _ = audit_project._load_speech_cues(tp, {}, include_words=True)
        if tp.suffix.lower() == '.json':
            data = _read_bounded_json(tp)
            if isinstance(data, dict):
                recorded_sha = str(
                    data.get('audio_sha256')
                    or data.get('source_sha256')
                    or ((data.get('audio') or {}).get('sha256') if isinstance(data.get('audio'), dict) else '')
                    or ''
                ).strip().lower()
    except Exception as exc:
        return {'provided': True, 'binding': 'parse_error', 'cues': [], 'warning': f'转写文件解析失败：{exc}'}

    if not recorded_sha:
        sib_rep = tp.parent / 'transcript-report.json'
        rep_doc = _read_bounded_json(sib_rep)
        if rep_doc and isinstance(rep_doc.get('audio'), dict):
            sib_sha = str(rep_doc['audio'].get('sha256') or '').strip().lower()
            if sib_sha:
                files_map = rep_doc.get('files') if isinstance(rep_doc.get('files'), dict) else {}
                size_ok = (tp.name in files_map) and (int(files_map[tp.name]) == tp.stat().st_size)
                if size_ok and _cues_match_report(cues, rep_doc, tp.name):
                    recorded_sha = sib_sha
                else:
                    return {
                        'provided': True,
                        'binding': 'report_mismatch',
                        'path': str(tp),
                        'cues': [],
                        'warning': (
                            f'同目录 transcript-report.json 与转写文件 {tp.name} 大小或分段内容不一致，'
                            '已拒绝借用旁侧报告的音源哈希作为旁白证据。'
                        ),
                    }

    if recorded_sha and exp_sha:
        if recorded_sha != exp_sha:
            return {
                'provided': True,
                'binding': 'sha256_mismatch',
                'path': str(tp),
                'recorded_sha256': recorded_sha,
                'export_sha256': exp_sha,
                'cues': [],
                'warning': (
                    f'转写文件 {tp.name} 绑定的音源 SHA-256 ({recorded_sha[:12]}) 与当前导出母片 '
                    f'({exp_sha[:12]}) 不一致，已拒绝将其作为旁白完整性证据。'
                ),
            }
        return {
            'provided': True,
            'binding': 'matched_export_sha256',
            'path': str(tp),
            'recorded_sha256': recorded_sha,
            'cues': cues,
            'warning': None,
        }

    return {
        'provided': True,
        'binding': 'unverified_unhashed',
        'path': str(tp),
        'cues': [],
        'warning': (
            f'转写文件 {tp.name} 缺少与当前导出母片绑定的 SHA-256（请用 transcribe --word-timestamps 对当前成片生成，'
            '或在 finalize 审片记录的 speech_reviews 中提供人工实听核验）。'
        ),
    }


def _analyze_sound_completeness(
    plan: dict[str, Any],
    v1_clips: list[dict[str, Any]],
    probes: dict[str, Any] | None,
    *,
    transcript_path: str | Path | None = None,
    export_probe: dict[str, Any] | None = None,
    verified_transcript: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Check required speech coverage, voice source rules, and transcript window match."""
    probe_map = probes if isinstance(probes, dict) else {}
    audios = [a for a in (plan.get('audio') or []) if isinstance(a, dict)]
    tr_info = verified_transcript if isinstance(verified_transcript, dict) else _load_verified_transcript(
        transcript_path, export_probe=export_probe,
    )

    hard_blockers: list[str] = []
    warnings: list[str] = []
    clip_checks: list[dict[str, Any]] = []
    forbidden_tts_hits: list[dict[str, Any]] = []
    unverified_patch_notes: list[str] = []

    if tr_info.get('binding') in ('sha256_mismatch', 'missing_file', 'parse_error', 'report_mismatch') and tr_info.get('warning'):
        hard_blockers.append(tr_info['warning'])
    elif tr_info.get('binding') == 'unverified_unhashed' and tr_info.get('warning'):
        warnings.append(tr_info['warning'])

    export_cfg = plan.get('export') if isinstance(plan.get('export'), dict) else {}
    export_audio_enabled = (export_cfg.get('audio', True) is not False) and (
        (export_probe or {}).get('has_audio', True) is not False
    )

    # Scan plan notes & audio paths for explicit forbidden TTS declarations (never guess unknown mixes)
    for idx, aud in enumerate(audios):
        ap = str(aud.get('path') or '')
        if _EXPLICIT_FORBIDDEN_TTS_RE.search(ap):
            hit = {'scope': f'audio[{idx}]', 'track': aud.get('track'), 'reason': f'音轨路径显式含机械/临时 TTS 标记：{Path(ap).name}'}
            forbidden_tts_hits.append(hit)
            hard_blockers.append(hit['reason'])

    for note in (plan.get('notes') or []):
        if not isinstance(note, str):
            continue
        if _EXPLICIT_FORBIDDEN_TTS_RE.search(note):
            hit = {'scope': 'plan.notes', 'reason': f'工程备注显式载明使用禁用的机械/试听 TTS：{note[:80]}'}
            forbidden_tts_hits.append(hit)
            hard_blockers.append(hit['reason'])
        elif _PATCHED_PREVIEW_UNVERIFIED_RE.search(note):
            unverified_patch_notes.append(note[:120])
            warnings.append('工程备注提及使用预演素材补字修音，正式商用交付前请核实音源并非机械试听 TTS 并亲自通听自然度。')

    for idx, clip in enumerate(v1_clips):
        ed = clip.get('editorial') if isinstance(clip.get('editorial'), dict) else {}
        req_phrases = _extract_required_speech(clip)
        voice_source = str(ed.get('voice_source') or '').strip()
        if not req_phrases and not voice_source:
            continue

        sid = _clip_label(clip, idx)
        c_start = float(clip.get('start', 0.0))
        c_dur = float(clip.get('duration', 0.0))
        c_end = c_start + c_dur

        # Check forbidden voice_source
        if voice_source in FORBIDDEN_COMMERCIAL_VOICE_SOURCES:
            msg = f'{sid}: editorial.voice_source={voice_source!r} 属于禁用的机械/试听 TTS 来源，禁止作为正式旁白放行。'
            forbidden_tts_hits.append({'scope': sid, 'voice_source': voice_source, 'reason': msg})
            hard_blockers.append(msg)

        # Check active audio presence in window (captions/overlays NEVER count as audio!)
        pinfo = probe_map.get(clip.get('path')) or {}
        clip_has_audible = bool(export_audio_enabled and float(clip.get('volume', 0.0)) > 0.0 and pinfo.get('has_audio', False))
        overlapping_tracks: list[str] = []
        min_ov = min(0.25, c_dur * 0.4)
        if export_audio_enabled:
            for aud in audios:
                if float(aud.get('volume', 1.0)) <= 0.0:
                    continue
                apinfo = probe_map.get(aud.get('path')) or {}
                if apinfo and apinfo.get('has_audio') is False:
                    continue
                tr_name = str(aud.get('track') or 'voice').strip()
                if tr_name.lower() in _NON_SPEECH_AUDIO_TRACKS:
                    continue
                a0 = float(aud.get('start', 0.0))
                a1 = a0 + float(aud.get('duration', 0.0))
                ov = min(c_end, a1) - max(c_start, a0)
                if ov >= min_ov:
                    overlapping_tracks.append(tr_name)

        has_active_audio = clip_has_audible or bool(overlapping_tracks)
        missing_phrases: list[str] = []
        matched_phrases: list[str] = []
        status = 'ok'

        if voice_source in FORBIDDEN_COMMERCIAL_VOICE_SOURCES:
            status = 'blocked_forbidden_tts'
        elif req_phrases and not has_active_audio:
            status = 'silent_missing_speech'
            missing_phrases = list(req_phrases)
            hard_blockers.append(
                f'{sid} ({c_start:.2f}–{c_end:.2f}s): 要求必说句 {req_phrases}，但该时段无有效人声音轨（纯静音、导出禁音或仅文字卡不得顶替旁白）。'
            )
        elif req_phrases and tr_info['provided'] and tr_info['binding'] == 'matched_export_sha256':
            # Strict positive overlap inside [c_start, c_end] — neighbor shot cues NEVER bleed into this window!
            win_cues = []
            for cue in tr_info['cues']:
                ce0, ce1 = float(cue['start']), float(cue['end'])
                ov_c = min(ce1, c_end) - max(ce0, c_start)
                if (ce1 > ce0 and ov_c >= min(0.05, max(0.001, ce1 - ce0))) or (ce1 == ce0 and c_start <= ce0 <= c_end):
                    win_cues.append(cue['text'])
            win_text = ' '.join(win_cues)
            norm_win = _norm_speech(win_text)
            for phrase in req_phrases:
                np = _norm_speech(phrase)
                if np and np in norm_win:
                    matched_phrases.append(phrase)
                else:
                    missing_phrases.append(phrase)
            if missing_phrases:
                status = 'missing_required_speech'
                hard_blockers.append(
                    f'{sid} ({c_start:.2f}–{c_end:.2f}s): 绑定转写时窗内未命中必说短语 {missing_phrases}。'
                )
            else:
                status = 'transcript_verified'
        elif req_phrases:
            status = 'audio_present_speech_unverified'
            warnings.append(
                f'{sid} ({c_start:.2f}–{c_end:.2f}s): 检测到有效音轨，但未提供与母片 SHA-256 绑定的转写核验，必说句 {req_phrases} 须经人工试听确认（review.speech_reviews）。'
            )

        clip_checks.append({
            'shot': sid,
            'window': [round(c_start, 3), round(c_end, 3)],
            'required_speech': req_phrases,
            'voice_source': voice_source or 'undeclared',
            'has_active_audio': has_active_audio,
            'active_audio_tracks': (['clip_native'] if clip_has_audible else []) + sorted(set(overlapping_tracks)),
            'matched_phrases': matched_phrases,
            'missing_phrases': missing_phrases,
            'status': status,
        })

    return {
        'checked_clips': len(clip_checks),
        'transcript_binding': tr_info['binding'],
        'clips': clip_checks,
        'forbidden_tts_hits': forbidden_tts_hits,
        'unverified_patch_notes': unverified_patch_notes,
        'hard_blockers': hard_blockers,
        'warnings': warnings,
        'pass_sound_completeness': len(hard_blockers) == 0,
    }


def _verify_sample_png(
    path_str: str,
    expected_sha: str,
    allowed_root: Path | None,
) -> dict[str, Any] | None:
    """Strictly verify a rendered PNG preview inside allowed_root with non-empty SHA-256 and real PIL decode."""
    if not path_str or not expected_sha or len(expected_sha) != 64 or allowed_root is None:
        return None
    import edit_review
    p_raw = Path(path_str)
    if p_raw.is_symlink() or not p_raw.is_file():
        return None
    try:
        p_res = p_raw.resolve()
        root_res = allowed_root.resolve()
    except OSError:
        return None
    if not edit_review._safe_is_within(p_res, root_res):
        return None
    if not file_hash.matches(p_res, expected_sha):
        return None
    try:
        from PIL import Image
        with Image.open(p_res) as im:
            if (im.format or '').upper() != 'PNG':
                return None
            im.verify()
        with Image.open(p_res) as im2:
            w, h = im2.size
        if w < 64 or h < 64:
            return None
    except Exception:
        return None
    return {
        'path': str(p_res),
        'rel_path': p_res.relative_to(root_res).as_posix(),
        'sha256': expected_sha.lower(),
        'width': int(w),
        'height': int(h),
    }


def _analyze_visual_typography_design(
    plan: dict[str, Any],
    v1_clips: list[dict[str, Any]],
    probes: dict[str, Any] | None,
    *,
    caption_qc: dict[str, Any] | None = None,
    editorial_qc: dict[str, Any] | None = None,
    build_dir: str | Path | None = None,
    audit_out_dir: str | Path | None = None,
    build_previews: list[dict[str, Any]] | None = None,
    inspect_frames: dict[str, Any] | None = None,
    profile_name: str | None = None,
) -> dict[str, Any]:
    """Audit typography/art-direction declaration, placeholder labels, baked graphics, and real rendered samples."""
    probe_map = probes if isinstance(probes, dict) else {}
    mt = str(plan.get('main_track') or 'video')
    captions = [c for c in (plan.get('captions') or []) if isinstance(c, dict)]
    overlays = [o for o in (plan.get('overlays') or []) if isinstance(o, dict)]

    # Identify baked still graphic clips (non-main image clips or main-track tail still endcards)
    baked_graphics: list[dict[str, Any]] = []
    for idx, c in enumerate(plan.get('clips') or []):
        if not isinstance(c, dict):
            continue
        p = str(c.get('path') or '')
        pinfo = probe_map.get(p) or {}
        is_img = (pinfo.get('kind') == 'image') or (Path(p).suffix.lower() in _IMAGE_SUFFIXES)
        if not is_img:
            continue
        tr = str(c.get('track') or 'video')
        s0 = round(float(c.get('start', 0.0)), 3)
        d0 = round(float(c.get('duration', 0.0)), 3)
        if tr != mt:
            baked_graphics.append({
                'kind': 'non_main_graphic_clip',
                'track': tr,
                'file': Path(p).name,
                'window': [s0, round(s0 + d0, 3)],
                'sample_time': round(s0 + d0 * 0.5, 3),
                'note': '静态图片叠层无法由程序读取内部字形与配色，必须通过实渲染样张人工目视核查是否含模板/样片标识。',
            })
        elif v1_clips and c is v1_clips[-1]:
            baked_graphics.append({
                'kind': 'endcard_still_clip',
                'track': tr,
                'file': Path(p).name,
                'window': [s0, round(s0 + d0, 3)],
                'sample_time': round(s0 + d0 * 0.5, 3),
                'note': '静态片尾/落版图须通过实渲染样张人工核对品牌、字号、留白与信息准确度。',
            })

    non_main_bg = [bg for bg in baked_graphics if bg['kind'] == 'non_main_graphic_clip']
    end_bg = [bg for bg in baked_graphics if bg['kind'] == 'endcard_still_clip']
    declared_ad = plan.get('art_direction') if isinstance(plan.get('art_direction'), dict) else None
    has_explicit_sample_times = bool(
        isinstance(declared_ad, dict)
        and isinstance(declared_ad.get('sample_times'), list)
        and len(declared_ad['sample_times']) > 0
    )
    # Pure single-still technical/photo clip with no captions/overlays should NOT force commercial art_direction
    art_direction_required = bool(captions or overlays or non_main_bg or (len(v1_clips) >= 2 and end_bg))
    applicable = bool(captions or overlays or baked_graphics or has_explicit_sample_times)
    if not applicable:
        return {
            'applicable': False,
            'art_direction_required': False,
            'status': 'not_applicable',
            'art_direction_declared': bool(plan.get('art_direction')),
            'missing_design_fields': [],
            'hard_blockers': [],
            'warnings': [],
            'samples_ready': True,
            'required_samples': [],
            'verified_samples': [],
            'missing_samples': [],
            'human_visual_design_approved': False,
        }

    hard_blockers: list[str] = []
    warnings: list[str] = []

    # Font / palette / placeholder inventory from captions & overlay text
    explicit_fonts: set[str] = set()
    ignored_font_path_indices: list[int] = []
    colors: set[str] = set()
    sizes: set[float] = set()
    placeholder_hits: list[dict[str, Any]] = []

    for idx, cap in enumerate(captions):
        txt = str(cap.get('text') or '')
        if _PLACEHOLDER_OR_SAMPLE_TEXT_RE.search(txt):
            placeholder_hits.append({'scope': f'captions[{idx}]', 'text': txt[:60]})
        if cap.get('font'):
            explicit_fonts.add(str(cap['font']).strip())
        elif cap.get('kind', 'graphic') != 'subtitle' and cap.get('font_path'):
            ignored_font_path_indices.append(idx)
        if cap.get('color'):
            colors.add(str(cap['color']).upper())
        if cap.get('size') is not None:
            sizes.add(float(cap['size']))

    for idx, ov in enumerate(overlays):
        ov_texts: list[str] = []
        rparams = ov.get('params') if isinstance(ov.get('params'), dict) else {}
        for k in ('title', 'subtitle', 'badge', 'text', 'eyebrow', 'label'):
            if isinstance(rparams.get(k), str):
                ov_texts.append(rparams[k])
        for ly in (ov.get('layers') or []):
            if isinstance(ly, dict) and isinstance(ly.get('text'), str):
                ov_texts.append(ly['text'])
        for t in ov_texts:
            if _PLACEHOLDER_OR_SAMPLE_TEXT_RE.search(t):
                placeholder_hits.append({'scope': f'overlays[{idx}]', 'text': t[:60]})

    if placeholder_hits:
        hard_blockers.append(
            f'检出 {len(placeholder_hits)} 处占位/样片标识文字（如 {placeholder_hits[0]["text"]!r}），正式成片前必须清理。'
        )
    if ignored_font_path_indices:
        hard_blockers.append(
            f'{len(ignored_font_path_indices)} 条图形字幕仅设 font_path 未设 font=，FilmCraft 将忽略该字体并回退默认字体。'
        )
    if isinstance(caption_qc, dict) and caption_qc.get('stroke_swallow_risks'):
        hard_blockers.append(
            f'{len(caption_qc["stroke_swallow_risks"])} 条图形字幕描边过粗存在吞字风险，请收细描边或改用投影。'
        )
    if isinstance(editorial_qc, dict):
        typo_qc = editorial_qc.get('typography_qc') or {}
        if typo_qc.get('pass_typography_qc') is False:
            hard_blockers.append('动效叠层检出 AI 网页卡片/模板化装饰，请改为与影片母题一致的无框排印。')

    # Declared art_direction vs advisory profile suggestion (check all 5 required design dimensions when applicable)
    missing_design_fields: list[str] = []
    if art_direction_required:
        if declared_ad is None:
            missing_design_fields = ['motif', 'palette', 'typography', 'layout_margins', 'motion_logic']
            warnings.append(
                '计划未声明独立 art_direction（母题/配色/字体层级/留白/动效逻辑）；叠字与包装前应先定全片视觉规范并做真实样张复核。'
            )
        else:
            if not (declared_ad.get('motif') or declared_ad.get('visual_signature')):
                missing_design_fields.append('motif')
            if not (declared_ad.get('palette') or declared_ad.get('palette_mood')):
                missing_design_fields.append('palette')
            if not declared_ad.get('typography'):
                missing_design_fields.append('typography')
            if not declared_ad.get('layout_margins'):
                missing_design_fields.append('layout_margins')
            if not declared_ad.get('motion_logic'):
                missing_design_fields.append('motion_logic')
            if missing_design_fields:
                warnings.append(f'plan.art_direction 缺少关键视觉设定：{", ".join(missing_design_fields)}。')

    advisory_profile_art = None
    eff_prof = profile_name or plan.get('style_profile')
    if eff_prof:
        try:
            import style_profiles
            prof_obj = style_profiles.STYLE_PROFILES.get(eff_prof)
            if isinstance(prof_obj, dict) and isinstance(prof_obj.get('art_direction'), dict):
                advisory_profile_art = {
                    'profile': eff_prof,
                    'advisory_suggestion_only': True,
                    **prof_obj['art_direction'],
                }
        except Exception:
            pass

    fps = float((plan.get('canvas') or {}).get('fps') or 24.0)
    frame_tol = 0.5 / max(1.0, fps)
    total_dur = _timeline_duration(plan)

    # Required representative sample windows (subtitle, overlay/non-main graphic, endcard, art_direction.sample_times)
    required_samples: list[dict[str, Any]] = []
    if captions:
        rep_cap = captions[len(captions) // 2]
        cs = float(rep_cap['start'])
        cd = float(rep_cap['duration'])
        required_samples.append({
            'category': 'subtitle_sample',
            'window': [round(cs, 3), round(cs + cd, 3)],
            'recommended_time': round(cs + cd * 0.5, 3),
            'target': str(rep_cap.get('text') or '')[:30],
            'exact_frame': False,
        })
    if overlays:
        rep_ov = overlays[0]
        os0 = float(rep_ov['start'])
        od0 = float(rep_ov['duration'])
        required_samples.append({
            'category': 'overlay_sample',
            'window': [round(os0, 3), round(os0 + od0, 3)],
            'recommended_time': round(os0 + od0 * 0.5, 3),
            'target': str(rep_ov.get('name') or 'overlay[0]'),
            'exact_frame': False,
        })
    if non_main_bg:
        bg0 = non_main_bg[0]
        required_samples.append({
            'category': 'graphic_clip_sample',
            'window': bg0['window'],
            'recommended_time': bg0['sample_time'],
            'target': bg0['file'],
            'exact_frame': False,
        })
    if end_bg:
        eb = end_bg[0]
        required_samples.append({
            'category': 'endcard_sample',
            'window': eb['window'],
            'recommended_time': eb['sample_time'],
            'target': eb['file'],
            'exact_frame': False,
        })
    if isinstance(declared_ad, dict) and isinstance(declared_ad.get('sample_times'), list):
        for st_idx, st_raw in enumerate(declared_ad['sample_times']):
            if isinstance(st_raw, bool) or not isinstance(st_raw, (int, float)):
                continue
            st = round(float(st_raw), 3)
            if st < 0.0 or st >= total_dur - 1e-9:
                hard_blockers.append(
                    f'plan.art_direction.sample_times[{st_idx}]={st}s 必须严格小于时间线总时长（{total_dur:.3f}s）。'
                )
                continue
            required_samples.append({
                'category': f'art_direction_sample_{st_idx}',
                'window': [st, st],
                'recommended_time': st,
                'target': f'art_direction.sample_times[{st_idx}]',
                'exact_frame': True,
            })

    # Match ONLY against verified PNGs confined to <build_dir>/previews or <audit_out_dir>/inspect_frames with real SHA-256
    verified_previews: list[dict[str, Any]] = []
    bdir_resolved = Path(build_dir).expanduser().resolve() if build_dir is not None else None
    previews_root = (bdir_resolved / 'previews') if bdir_resolved is not None else None
    inspect_root = (Path(audit_out_dir).expanduser().resolve() / 'inspect_frames') if audit_out_dir is not None else None

    raw_build_pvs: list[dict[str, Any]] = []
    if isinstance(build_previews, list):
        raw_build_pvs.extend(pv for pv in build_previews if isinstance(pv, dict))
    elif bdir_resolved is not None:
        brep = _read_bounded_json(bdir_resolved / 'build-report.json')
        if brep and isinstance(brep.get('previews'), list):
            raw_build_pvs.extend(pv for pv in brep['previews'] if isinstance(pv, dict))

    for pv in raw_build_pvs:
        pp = str(pv.get('path') or '').strip()
        psha = str(pv.get('sha256') or '').strip()
        pt = pv.get('time')
        if not pp or not psha or pt is None or isinstance(pt, bool):
            continue
        chk = _verify_sample_png(pp, psha, previews_root)
        if chk is not None:
            verified_previews.append({**chk, 'time': round(float(pt), 3), 'source': 'build_preview'})

    if isinstance(inspect_frames, dict) and isinstance(inspect_frames.get('frames'), list):
        for fr in inspect_frames['frames']:
            if not isinstance(fr, dict):
                continue
            pp = str(fr.get('path') or '').strip()
            psha = str(fr.get('sha256') or '').strip()
            pt = fr.get('time_s')
            if not pp or not psha or pt is None or isinstance(pt, bool):
                continue
            chk = _verify_sample_png(pp, psha, inspect_root)
            if chk is not None:
                verified_previews.append({**chk, 'time': round(float(pt), 3), 'source': 'inspect_frame'})

    verified_samples: list[dict[str, Any]] = []
    missing_samples: list[dict[str, Any]] = []
    for req in required_samples:
        w0, w1 = req['window']
        if req.get('exact_frame') or abs(w1 - w0) < 1e-6:
            matched = next(
                (pv for pv in verified_previews if abs(pv['time'] - w0) <= frame_tol + 1e-6),
                None,
            )
        else:
            # Strictly inside [w0, w1) with zero outside-window grace expansion!
            matched = next(
                (pv for pv in verified_previews if w0 - 1e-6 <= pv['time'] < w1 - 1e-6),
                None,
            )
        if matched:
            verified_samples.append({**req, 'preview': matched})
        else:
            missing_samples.append(req)

    if missing_samples:
        cats = ', '.join(f'{m["category"]}@{m["recommended_time"]}s' for m in missing_samples)
        warnings.append(f'缺少已核验的图文样张预览帧（{cats}）；构建时请加对应 --preview-times 并人工目视确认版式。')

    return {
        'applicable': True,
        'art_direction_required': art_direction_required,
        'status': 'blocked' if hard_blockers else ('needs_samples_and_review' if missing_samples else 'ready_for_visual_review'),
        'art_direction_declared': declared_ad is not None,
        'declared_art_direction': declared_ad,
        'missing_design_fields': missing_design_fields,
        'advisory_profile_art_direction': advisory_profile_art,
        'inventory': {
            'captions_count': len(captions),
            'overlays_count': len(overlays),
            'explicit_fonts': sorted(explicit_fonts),
            'ignored_font_path_indices': ignored_font_path_indices,
            'caption_colors': sorted(colors),
            'caption_sizes': sorted(sizes),
        },
        'baked_graphics_require_visual_review': baked_graphics,
        'placeholder_hits': placeholder_hits,
        'required_samples': required_samples,
        'verified_samples': verified_samples,
        'missing_samples': missing_samples,
        'samples_ready': len(missing_samples) == 0,
        'hard_blockers': hard_blockers,
        'warnings': warnings,
        'human_visual_design_approved': False,
    }


def _analyze_speech_retime(
    plan: dict[str, Any],
    probes: dict[str, Any] | None,
) -> dict[str, Any]:
    """Enforce natural 1.0x dialogue speed on all audible speech audio tracks and video clips via shared runtime_core helpers."""
    import runtime_core as core

    probe_map = probes if isinstance(probes, dict) else {}
    audios = [a for a in (plan.get('audio') or []) if isinstance(a, dict)]
    all_clips = [c for c in (plan.get('clips') or []) if isinstance(c, dict)]
    export_cfg = plan.get('export') if isinstance(plan.get('export'), dict) else {}
    export_audio_enabled = export_cfg.get('audio', True) is not False

    unauthorized_items: list[dict[str, Any]] = []
    authorized_items: list[dict[str, Any]] = []
    undeclared_items: list[dict[str, Any]] = []
    hard_blockers: list[str] = []
    warnings: list[str] = []

    def _inspect_item(scope: str, item: dict[str, Any], duration: float) -> None:
        speed = float(item.get('speed', 1.0))
        sr = item.get('speech_retime') if isinstance(item.get('speech_retime'), dict) else {}
        eff_speed, source = core.speech_retime_effective_speed(item, duration=duration)
        if source is None:
            undeclared_items.append({
                'scope': scope,
                'plan_speed': round(speed, 4),
                'status': 'no_declared_retime',
                'note': '未声明变速（plan.speed=1.0），但不排除源音频已在外部预烘焙变速，需结合母片转写/实听确认。',
            })
            return

        auth = sr.get('user_authorized') is True and _is_substantive_text(sr.get('reason'), min_len=4)
        entry = {
            'scope': scope,
            'effective_speed': eff_speed,
            'evidence_source': source,
            'user_authorized': auth,
            'reason': str(sr.get('reason') or '').strip() or None,
        }
        if auth:
            authorized_items.append(entry)
            warnings.append(
                f'{scope}: 人声对白存在已授权变速（{f"{eff_speed:.2f}x" if eff_speed else "speed_curve"}，依据：{entry["reason"]}），'
                '仍须在连续实听中确认自然度与无吞字。'
            )
        else:
            unauthorized_items.append(entry)
            desc = f'{eff_speed:.2f}×' if eff_speed is not None else '变速曲线(speed_curve)'
            hard_blockers.append(
                f'{scope}: 人声对白存在未经用户明确授权的变速（{desc}，来源 {source}）；'
                '默认必须保护人声原速，禁止靠加速或减速强塞时长；如确系用户明确同意，须在 speech_retime 写明 user_authorized=true 与授权依据。'
            )

    if export_audio_enabled:
        for idx, aud in enumerate(audios):
            if not core.is_speech_audio_track(aud):
                continue
            tr_name = str(aud.get('track') or 'voice').strip().lower()
            _inspect_item(f'audio[{idx}] ({tr_name})', aud, float(aud.get('duration') or 0.0))

        for idx, clip in enumerate(all_clips):
            pinfo = probe_map.get(clip.get('path')) or {}
            if not core.is_speech_video_clip(clip, pinfo):
                continue
            tr_label = str(clip.get('track') or 'video').strip()
            _inspect_item(f'{_clip_label(clip, idx)} ({tr_label})', clip, float(clip.get('duration') or 0.0))

    if unauthorized_items:
        status = 'blocked_unauthorized_retime'
    elif authorized_items:
        status = 'authorized_retime'
    elif undeclared_items:
        status = 'no_declared_retime_unverified_prebaked'
    else:
        status = 'not_applicable'

    return {
        'status': status,
        'pass_speech_retime': len(unauthorized_items) == 0,
        'unauthorized_items': unauthorized_items,
        'authorized_items': authorized_items,
        'undeclared_speech_items_count': len(undeclared_items),
        'hard_blockers': hard_blockers,
        'warnings': warnings,
    }


def build_creative_review(
    plan: dict[str, Any],
    probes: dict[str, Any] | None = None,
    *,
    plan_path: str | Path | None = None,
    connection_qc: dict[str, Any] | None = None,
    caption_qc: dict[str, Any] | None = None,
    visual_qc: dict[str, Any] | None = None,
    editorial_qc: dict[str, Any] | None = None,
    audio_qc: dict[str, Any] | None = None,
    speech_pace_qc: dict[str, Any] | None = None,
    build_dir: str | Path | None = None,
    audit_out_dir: str | Path | None = None,
    build_previews: list[dict[str, Any]] | None = None,
    inspect_frames: dict[str, Any] | None = None,
    export_probe: dict[str, Any] | None = None,
    strict_decode: dict[str, Any] | None = None,
    transcript_path: str | Path | None = None,
    profile_name: str | None = None,
    is_draft: bool = False,
    export_scale: float | None = None,
    ambience_loop_qc: dict[str, Any] | None = None,
    has_export: bool | None = None,
) -> dict[str, Any]:
    """Build deterministic creative review covering editorial cuts, sound completeness, typography, and release readiness."""
    mt, v1_clips = _main_track_clips(plan)
    total_dur = _timeline_duration(plan)

    # 1. Narrative, emotion & pacing summary
    scenes = [str((c.get('editorial') or {}).get('scene_id') or '').strip() for c in v1_clips if isinstance(c.get('editorial'), dict)]
    distinct_scenes = list(dict.fromkeys(s for s in scenes if s))
    roles = [str((c.get('editorial') or {}).get('role') or '').strip() for c in v1_clips if isinstance(c.get('editorial'), dict)]
    durs = [round(float(c.get('duration', 0.0)), 3) for c in v1_clips]
    asl = round(statistics.mean(durs), 3) if durs else 0.0
    cv = round(statistics.pstdev(durs) / asl, 3) if len(durs) >= 2 and asl > 0 else 0.0

    emo = plan.get('emotion_curve') if isinstance(plan.get('emotion_curve'), list) else []
    emo_vals = [float(p['intensity']) for p in emo if isinstance(p, dict) and 'intensity' in p]
    emotion_summary = {
        'declared': bool(emo_vals),
        'points': len(emo_vals),
        'span': round(max(emo_vals) - min(emo_vals), 2) if len(emo_vals) >= 2 else 0.0,
    }

    # 2. Complete main-track cut table + opening entry
    opening_entry = None
    if v1_clips:
        c0 = v1_clips[0]
        eb0 = _parse_clip_note_field(c0, 'entry_bridge')
        if eb0:
            opening_entry = {'shot': _clip_label(c0, 0), 'entry_bridge': eb0}

    cut_table: list[dict[str, Any]] = []
    major_cuts_needing_attention: list[dict[str, Any]] = []
    editorial_warnings: list[str] = []

    eff_conn_qc = connection_qc
    if not isinstance(eff_conn_qc, dict) and len(v1_clips) >= 2:
        import audit_project
        eff_conn_qc = audit_project._analyze_connection_qc(plan, v1_clips)

    fps = float((plan.get('canvas') or {}).get('fps') or 24.0)
    frame_s = 1.0 / max(1.0, fps)

    for idx in range(1, len(v1_clips)):
        prev_c = v1_clips[idx - 1]
        curr_c = v1_clips[idx]
        t = round(float(curr_c.get('start', 0.0)), 3)
        prev_end = round(float(prev_c.get('start', 0.0)) + float(prev_c.get('duration', 0.0)), 3)
        gap_s = round(t - prev_end, 3)
        prev_ed = prev_c.get('editorial') if isinstance(prev_c.get('editorial'), dict) else {}
        curr_ed = curr_c.get('editorial') if isinstance(curr_c.get('editorial'), dict) else {}
        prev_scene = str(prev_ed.get('scene_id') or '').strip()
        curr_scene = str(curr_ed.get('scene_id') or '').strip()
        cross_scene = bool(prev_scene and curr_scene and prev_scene != curr_scene)

        motivation = (
            _parse_clip_note_field(curr_c, 'cut_motivation')
            or _parse_clip_note_field(prev_c, 'cut_motivation')
            or str(curr_c.get('reason') or '').strip()
        )
        struct_audio_bridge = str(prev_ed.get('audio_bridge') or '').strip()
        raw_audio_bridge = _parse_clip_note_field(prev_c, 'audio_bridge')
        if struct_audio_bridge:
            has_audio_bridge_plan = not bool(_NO_AUDIO_BRIDGE_RE.match(struct_audio_bridge))
        else:
            has_audio_bridge_plan = bool(
                raw_audio_bridge
                and not _NO_AUDIO_BRIDGE_RE.match(raw_audio_bridge)
                and _AUDIO_BRIDGE_COMMIT_RE.search(raw_audio_bridge)
            )
        entry_bridge = _parse_clip_note_field(curr_c, 'entry_bridge')
        vis_probe = f'{entry_bridge} {motivation}'.strip()
        planned_visual_promise = bool(
            vis_probe
            and not _NO_VISUAL_TRANSITION_RE.search(vis_probe)
            and _VISUAL_TRANSITION_PROMISE_RE.search(vis_probe)
        )
        planned_bridge_track = str(prev_ed.get('bridge_track') or curr_ed.get('bridge_track') or '').strip()

        visual_means, cut_jump = _compute_visual_means_at_cut(plan, v1_clips, idx, t, total_dur, eff_conn_qc)
        audio_bridge_check = _analyze_audio_bridge_at_cut(
            plan, t, total_dur, planned_track=planned_bridge_track,
            probes=probes, export_probe=export_probe,
        )

        jarring = cut_jump is not None
        is_major = bool(cross_scene or has_audio_bridge_plan or planned_visual_promise or jarring)

        candidates: list[dict[str, Any]] = []
        if is_major:
            if has_audio_bridge_plan or cross_scene:
                candidates.append({
                    'option': 'sound_bridge / j_cut_audio_lead',
                    'description': '用独立声桥音轨提前 0.3–0.5s 引入下场环境声并自然融退前场尾音',
                    'tried': False,
                })
            candidates.append({
                'option': 'optical_transition',
                'description': '使用原生 blur_dissolve / Cross Dissolve（6–15 帧）平滑过渡',
                'tried': False,
            })
            candidates.append({
                'option': 'motivated_hard_cut_with_ab',
                'description': '保留硬切但须做短段对比并经连续视听确认无割裂感（仅写文字理由不算已比较）',
                'tried': False,
            })

        status = 'ok_plain_cut'
        todo = ''
        if is_major:
            if has_audio_bridge_plan and not audio_bridge_check['verified']:
                status = 'missing_audio_bridge'
                if audio_bridge_check.get('export_audio_disabled'):
                    todo = f'{t:.3f}s 处声明了声桥（{raw_audio_bridge[:60]}），但当前导出已禁用音轨或成片无音频。'
                elif audio_bridge_check['premixed_unverifiable']:
                    todo = (
                        f'{t:.3f}s 处声明了声桥（{raw_audio_bridge[:60]}），但工程仅存在全长预混/配乐轨，'
                        '无法自动证实跨场声桥已落实；请拆独立声桥轨或经实际对比试听核验。'
                    )
                else:
                    todo = (
                        f'{t:.3f}s 处声明了声桥（{raw_audio_bridge[:60]}），但未检出跨越切点的独立可听声桥轨'
                        '（仅做画面叠化不满足声桥承诺）；请补独立声桥轨并对比试听。'
                    )
                editorial_warnings.append(todo)
            elif planned_visual_promise and not visual_means:
                status = 'missing_visual_transition'
                todo = (
                    f'{t:.3f}s 处声明了画面过渡（{vis_probe[:60]}），但主轨当前未实现转场/运动匹配/非常驻承接元素'
                    '（仅有音轨不能替代画面过渡承诺）；请落实视觉过渡或提供真实 A/B 对照片段。'
                )
                editorial_warnings.append(todo)
            elif not visual_means and not audio_bridge_check['verified']:
                status = 'needs_comparison_or_bridge'
                why = '跨场景切点' if cross_scene else '大画面跳变硬切'
                todo = f'{t:.3f}s 为重大切点（{why}），当前为纯硬切且无独立声桥；请实际试剪转场/声桥或提供可复核 A/B 对比审片记录。'
                editorial_warnings.append(todo)
            else:
                status = 'implemented'

        cut_entry = {
            'cut_index': idx,
            'time_s': t,
            'gap_s': gap_s,
            'has_timeline_gap': abs(gap_s) > max(0.05, 1.5 * frame_s),
            'prev_shot': _clip_label(prev_c, idx - 1),
            'curr_shot': _clip_label(curr_c, idx),
            'prev_scene_id': prev_scene or None,
            'curr_scene_id': curr_scene or None,
            'cross_scene': cross_scene,
            'is_major_cut': is_major,
            'declared_motivation': motivation or None,
            'planned_audio_bridge': raw_audio_bridge or None,
            'planned_entry_bridge': entry_bridge or None,
            'actual_visual_means': visual_means,
            'actual_audio_bridge': audio_bridge_check,
            'cut_jump': cut_jump,
            'status': status,
            'candidate_options': candidates,
            'todo': todo or None,
        }
        cut_table.append(cut_entry)
        if is_major and status != 'implemented':
            major_cuts_needing_attention.append(cut_entry)

    # 3. Sound completeness, voice source & natural-speed dialogue protection
    tr_info = _load_verified_transcript(transcript_path, export_probe=export_probe)
    sound_comp = _analyze_sound_completeness(
        plan, v1_clips, probes,
        transcript_path=transcript_path,
        export_probe=export_probe,
        verified_transcript=tr_info,
    )
    speech_retime_qc = _analyze_speech_retime(plan, probes)
    rev_review = revision_review.build_revision_review(
        plan, v1_clips, probes,
        plan_path=plan_path,
        profile_name=profile_name or plan.get('style_profile'),
        verified_transcript=tr_info,
        connection_qc=eff_conn_qc,
        caption_qc=caption_qc,
        ambience_loop_qc=ambience_loop_qc,
        has_export=bool(has_export if has_export is not None else (export_probe is not None)),
    )

    # 4. Visual / typography design & real rendered sample verification
    visual_design = _analyze_visual_typography_design(
        plan, v1_clips, probes,
        caption_qc=caption_qc,
        editorial_qc=editorial_qc,
        build_dir=build_dir,
        audit_out_dir=audit_out_dir,
        build_previews=build_previews,
        inspect_frames=inspect_frames,
        profile_name=profile_name,
    )

    # 5. Aggregate hard blockers vs human review items
    hard_blockers: list[str] = []
    if is_draft or (export_scale is not None and float(export_scale) < 0.999):
        hard_blockers.append('当前导出为草稿或缩分辨率版本（draft / scale < 1.0），禁止充作正式终版交付。')
    if isinstance(strict_decode, dict):
        for k, st in strict_decode.items():
            if st != 'passed':
                hard_blockers.append(f'严格解码未通过：{k}={st}')
    if isinstance(audio_qc, dict) and audio_qc.get('pass_qc') is False:
        hard_blockers.append('音频响度或真峰值质检未通过，请先做母带修正。')
    if isinstance(visual_qc, dict) and visual_qc.get('pass_qc') is False:
        hard_blockers.append('画面技术质检（过曝/黑帧/缺字/肤色）未通过。')
    if isinstance(caption_qc, dict) and caption_qc.get('frame_collisions'):
        hard_blockers.append(f'字幕存在 {len(caption_qc["frame_collisions"])} 处整帧时间碰撞。')
    hard_blockers.extend(sound_comp['hard_blockers'])
    hard_blockers.extend(speech_retime_qc['hard_blockers'])
    hard_blockers.extend(visual_design['hard_blockers'])
    hard_blockers.extend(rev_review['hard_blockers'])
    hard_blockers = list(dict.fromkeys(hard_blockers))

    human_review_items: list[str] = []
    for mc in major_cuts_needing_attention:
        if mc.get('todo'):
            human_review_items.append(mc['todo'])
    if visual_design['applicable']:
        if not visual_design['samples_ready']:
            human_review_items.append('需补齐并实看图文/片尾渲染样张后再定稿。')
        else:
            human_review_items.append('需在已生成样张上完成美术字体、配色与构图的人工审美确认。')
        if visual_design.get('baked_graphics_require_visual_review'):
            human_review_items.append('需人工目视核查静态图片层/片尾落版，确认无样片水印与廉价模板感。')
    for w in sound_comp['warnings']:
        human_review_items.append(w)
    for w in speech_retime_qc['warnings']:
        human_review_items.append(w)
    if isinstance(speech_pace_qc, dict):
        for w in (speech_pace_qc.get('warnings') or []):
            human_review_items.append(w)
    if isinstance(editorial_qc, dict):
        dlg_b = editorial_qc.get('dialogue_boundary_qc') or {}
        for w in (dlg_b.get('warnings') or []):
            human_review_items.append(w)
    for w in rev_review['warnings']:
        human_review_items.append(w)
    vc_rev = (rev_review.get('av_alignment') or {}).get('voice_casting_review') or {}
    if vc_rev.get('required') and vc_rev.get('note'):
        human_review_items.append(vc_rev['note'])
    human_review_items.append('需完成六视角内容审查（导演/摄影/剪辑/美术/声音/普通观众）、连续视听复核与用户终审确认（editorial-ops finalize）。')
    human_review_items = list(dict.fromkeys(human_review_items))

    release_stage = 'blocked' if hard_blockers else 'review_only'

    return {
        'schema': CREATIVE_REVIEW_SCHEMA,
        'delivery_ready': False,
        'release_stage': release_stage,
        'main_track': mt,
        'editorial_design': {
            'narrative_structure': {
                'duration_s': round(total_dur, 3),
                'clip_count': len(v1_clips),
                'distinct_scenes': distinct_scenes,
                'declared_roles': [r for r in roles if r],
                'opening_entry': opening_entry,
            },
            'emotion_summary': emotion_summary,
            'pacing_summary': {
                'min_s': min(durs) if durs else 0.0,
                'median_s': round(statistics.median(durs), 3) if durs else 0.0,
                'max_s': max(durs) if durs else 0.0,
                'asl_s': asl,
                'cv': cv,
            },
            'cut_table': cut_table,
            'major_cuts_count': sum(1 for c in cut_table if c['is_major_cut']),
            'major_cuts_needing_attention': [c['time_s'] for c in major_cuts_needing_attention],
            'warnings': editorial_warnings,
        },
        'sound_completeness': sound_comp,
        'speech_retime_qc': speech_retime_qc,
        'visual_typography_design': visual_design,
        'revision_review': rev_review,
        'hard_blockers': hard_blockers,
        'human_review_items': human_review_items,
        'required_finalize_roles': list(REVIEW_ROLES),
        'next_step': (
            '先修复全部 hard_blockers 并重导重审，再进行人工连续视听与 finalize 放行。'
            if hard_blockers
            else '当前仅作审看版（review_only）；请完成连续视听与六视角审片后运行 openedit editorial-ops finalize --audit <audit-report.json> --export <成片.mp4> --review <review.json> --out <receipt.json>。'
        ),
    }


# ---------------------------------------------------------------------------
# Strict final delivery acceptance gate (editorial-ops finalize)
# ---------------------------------------------------------------------------
def _is_substantive_text(val: Any, min_len: int = 6, *, reject_provisional: bool = False) -> bool:
    if not isinstance(val, str):
        return False
    s = re.sub(r'\s+', ' ', val).strip()
    if len(s) < min_len:
        return False
    if _PLACEHOLDER_REVIEW_NOTE_RE.match(s):
        return False
    if revision_review.contradictory_evidence_reason(s):
        return False
    if reject_provisional and _PROVISIONAL_ACCEPTANCE_RE.search(s):
        return False
    return True


def _attention_matches(supplied: str, target_reason: str) -> bool:
    """Require exact normalized match or substantial >=16-char match covering >=60% of the attention reason."""
    s_norm = re.sub(r'\s+', ' ', str(supplied or '')).strip().lower()
    r_norm = re.sub(r'\s+', ' ', str(target_reason or '')).strip().lower()
    if not s_norm or not r_norm:
        return False
    if s_norm == r_norm:
        return True
    if len(s_norm) >= 16 and len(s_norm) >= 0.6 * len(r_norm) and (s_norm in r_norm or r_norm in s_norm):
        return True
    return False


def finalize_delivery(
    audit_report_path: str | Path,
    export_path: str | Path,
    review_input: dict[str, Any] | str | Path,
    out_path: str | Path,
) -> dict[str, Any]:
    """Live re-verification of plan, build, .fcproj, export, samples, 6-role review, continuous watch/listen & user signoff.

    Writes a brand-new delivery receipt JSON ONLY when every live check and review requirement passes.
    Never modifies the input audit-report.json or export file; fails cleanly with specific blockers.
    """
    import audit_project
    import edit_review
    import runtime_core as core

    raw_audit = Path(audit_report_path)
    if raw_audit.is_symlink() or not raw_audit.is_file():
        raise ValueError(f'Audit report does not exist: {audit_report_path}')
    audit_p = raw_audit.expanduser().resolve()
    audit_dir = audit_p.parent
    audit_doc = edit_review._read_bounded_json(audit_p, _MAX_JSON_BYTES, root_dir=audit_dir)
    if audit_doc is None or audit_doc.get('operation') != 'audit':
        raise ValueError(f'Invalid or unreadable audit-report.json: {audit_p}')

    raw_export = Path(export_path)
    if raw_export.is_symlink() or not raw_export.is_file():
        raise ValueError(f'Export file does not exist: {export_path}')
    exp_p = raw_export.expanduser().resolve()
    actual_exp_sha = file_hash.sha256(exp_p)

    out_raw = Path(out_path).expanduser()
    if out_raw.exists() or out_raw.is_symlink():
        raise FileExistsError(f'Final receipt output already exists; choose a new --out path: {out_raw}')
    out_p = out_raw.resolve()
    if out_p.exists() or out_p.is_symlink():
        raise FileExistsError(f'Final receipt output already exists; choose a new --out path: {out_p}')

    # Parse review input
    if isinstance(review_input, dict):
        review = dict(review_input)
    else:
        raw_str = str(review_input or '').strip()
        if raw_str.startswith('{'):
            review = json.loads(raw_str)
        else:
            cand = Path(raw_str)
            if cand.is_symlink() or not cand.is_file():
                raise ValueError(f'Review JSON file does not exist: {review_input}')
            review = _read_bounded_json(cand.expanduser().resolve())
    if not isinstance(review, dict):
        raise ValueError('--review must be a JSON object or path to a JSON object file')

    blockers: list[str] = []

    # 1. Exact version & fingerprint binding against audit + LIVE re-verification of plan, build_dir, .fcproj & export
    exp_probe = audit_doc.get('export_probe') if isinstance(audit_doc.get('export_probe'), dict) else {}
    audit_exp_sha = str(exp_probe.get('sha256') or '').strip()
    er = audit_doc.get('edit_review') if isinstance(audit_doc.get('edit_review'), dict) else {}
    er_exp_sha = str(er.get('export_sha256') or '').strip()
    er_plan_sha = str(er.get('plan_sha256') or '').strip()
    if er.get('schema') != edit_review.EDIT_REVIEW_SCHEMA:
        blockers.append('audit-report.json 缺少合法的 edit_review schema（需使用当前版本完整 audit）。')
    if not audit_exp_sha or audit_exp_sha != actual_exp_sha:
        blockers.append('导出成片 SHA-256 与 audit-report.json 不匹配，拒绝沿用旧版审片报告放行。')
    if not er_exp_sha or er_exp_sha != actual_exp_sha:
        blockers.append('导出成片 SHA-256 与 edit_review 绑定哈希缺失或不一致。')

    rev_sha = str(review.get('export_sha256') or '').strip().lower()
    if not rev_sha or rev_sha != actual_exp_sha.lower():
        blockers.append('review.export_sha256 必须与当前成片真实 SHA-256 完全一致，防止错版/旧版审片记录复放。')

    bv = er.get('build_verification') if isinstance(er.get('build_verification'), dict) else {}
    for k in ('plan_match', 'export_match', 'fcproj_match'):
        if bv.get(k) != 'matched':
            blockers.append(f'构建指纹校验未通过：{k}={bv.get(k)!r}（需使用含 --build-dir 的完整 audit 报告）。')
    if bv.get('export_strict_decode') != 'passed':
        blockers.append(f'严格解码未通过：export_strict_decode={bv.get("export_strict_decode")!r}。')
    if bv.get('is_draft') is not False:
        blockers.append('build_verification.is_draft 必须明确为布尔 false（禁止草稿版或未知状态放行）。')
    scale_val = bv.get('export_scale')
    if scale_val is None or isinstance(scale_val, bool) or not isinstance(scale_val, (int, float)) or abs(float(scale_val) - 1.0) > 1e-6:
        blockers.append(f'build_verification.export_scale 必须明确为 1.0，当前为 {scale_val!r}。')

    # Live re-read & validate plan file on disk
    plan_raw_str = str(audit_doc.get('plan') or '').strip()
    norm_plan: dict[str, Any] | None = None
    live_norm_plan_sha = ''
    plan_p: Path | None = None
    if not plan_raw_str:
        blockers.append('audit-report.json 缺少 plan 路径，无法现场复核计划一致性。')
    else:
        cand_plan = Path(plan_raw_str)
        if cand_plan.is_symlink() or not cand_plan.is_file():
            blockers.append(f'计划文件已不存在或为符号链接，无法现场复核：{plan_raw_str}')
        else:
            plan_p = cand_plan.expanduser().resolve()
            expected_plan_file_sha = str(audit_doc.get('plan_file_sha256') or bv.get('plan_file_sha256') or '').strip()
            if not expected_plan_file_sha:
                blockers.append('audit-report.json 缺少 plan_file_sha256 核对指纹，无法证明计划未在审计后被改动。')
            elif not file_hash.matches(plan_p, expected_plan_file_sha):
                blockers.append('计划文件在 audit 后已被修改（plan_file_sha256 不一致），请重新构建并重跑 audit。')
            try:
                norm_plan, live_probes, _ = core.validate_plan(plan_p)
                live_norm_plan_sha = edit_review.plan_content_sha256(norm_plan)
                if not er_plan_sha or live_norm_plan_sha != er_plan_sha:
                    blockers.append('当前规范化计划哈希与 audit-report.json 不一致，请重跑 build 与 audit。')
                live_retime = _analyze_speech_retime(norm_plan, live_probes)
                for hb_rt in (live_retime.get('hard_blockers') or []):
                    blockers.append(f'现场重验人声原速硬阻断（不可人工口头覆盖）：{hb_rt}')
                _, live_v1 = _main_track_clips(norm_plan)
                live_density = revision_review.analyze_shot_density_and_motion(
                    norm_plan, live_v1, live_probes, profile_name=norm_plan.get('style_profile'),
                )
                for hb_sd in (live_density.get('hard_blockers') or []):
                    blockers.append(f'现场重验动态动作与静图硬阻断（不可人工口头覆盖）：{hb_sd}')
            except Exception as exc:
                blockers.append(f'现场重验计划文件失败：{exc}')

    # Live re-read & validate build_dir, build-report.json, build/edit-plan.json, and <plan.name>.fcproj
    build_dir_raw = str(audit_doc.get('build_dir') or bv.get('build_dir') or '').strip()
    bdir: Path | None = None
    live_build_previews: list[dict[str, Any]] = []
    if not build_dir_raw:
        blockers.append('audit-report.json 缺少 build_dir（必须使用含 --build-dir 的完整 audit 报告）。')
    else:
        cand_bdir = Path(build_dir_raw)
        if cand_bdir.is_symlink() or not cand_bdir.is_dir():
            blockers.append(f'构建目录已不存在或为符号链接：{build_dir_raw}')
        else:
            bdir = cand_bdir.expanduser().resolve()
            brep_p = bdir / 'build-report.json'
            expected_brep_sha = str(audit_doc.get('build_report_sha256') or bv.get('build_report_sha256') or '').strip()
            if brep_p.is_symlink() or not brep_p.is_file() or not edit_review._safe_is_within(brep_p, bdir):
                blockers.append('构建目录缺少合法的 build-report.json。')
            else:
                if not expected_brep_sha:
                    blockers.append('audit-report.json 缺少 build_report_sha256 核对指纹，请使用当前版本 audit 重新生成报告。')
                elif not file_hash.matches(brep_p, expected_brep_sha):
                    blockers.append('build-report.json 在 audit 后已被修改，请重跑 audit。')
                brep = edit_review._read_bounded_json(brep_p, _MAX_JSON_BYTES, root_dir=bdir)
                if not isinstance(brep, dict) or brep.get('status') != 'passed':
                    blockers.append('构建目录 build-report.json 不可读或状态不是 passed。')
                else:
                    b_exp = brep.get('export') if isinstance(brep.get('export'), dict) else {}
                    if brep.get('draft') is not False or b_exp.get('draft') is not False:
                        blockers.append('build-report.json 未明确声明非草稿构建（draft 须为 false），禁止终验放行。')
                    b_scale = b_exp.get('scale')
                    if b_scale is None or isinstance(b_scale, bool) or abs(float(b_scale) - 1.0) > 1e-6:
                        blockers.append(f'build-report.json 导出缩放必须为 1.0，当前为 {b_scale!r}。')
                    if b_exp.get('strict_decode') != 'passed':
                        blockers.append('build-report.json 导出 strict_decode 未通过。')
                    if str(b_exp.get('sha256') or '').strip() != actual_exp_sha:
                        blockers.append('build-report.json 记录的导出 SHA-256 与当前成片不一致。')
                    if live_norm_plan_sha and str(brep.get('plan_sha256') or '').strip() != live_norm_plan_sha:
                        blockers.append('build-report.json 记录的 plan_sha256 与当前计划不一致。')
                    if bv.get('project_sha256') and str(brep.get('project_sha256') or '').strip() != str(bv['project_sha256']).strip():
                        blockers.append('build-report.json 记录的 project_sha256 与审计记录不一致。')
                    if isinstance(brep.get('previews'), list):
                        live_build_previews = [p for p in brep['previews'] if isinstance(p, dict)]

                    build_plan = edit_review._read_bounded_json(bdir / 'edit-plan.json', _MAX_JSON_BYTES, root_dir=bdir)
                    if build_plan is None:
                        blockers.append('构建目录缺少合法的 edit-plan.json 规范化快照。')
                    elif live_norm_plan_sha and edit_review.plan_content_sha256(build_plan) != live_norm_plan_sha:
                        blockers.append('构建目录 edit-plan.json 与当前计划内容不一致。')

                    if norm_plan is not None and plan_p is not None:
                        fc_live = edit_review._verify_fcproj_in_build_dir(bdir, brep, norm_plan, plan_dir=plan_p.parent)
                        if fc_live.get('fcproj_match') != 'matched':
                            blockers.append(f'现场重验 .fcproj 工程文件与当前计划不一致（fcproj_match={fc_live.get("fcproj_match")!r}）。')

    # Live probe & strict decode of the actual export file
    live_exp_probe: dict[str, Any] | None = None
    try:
        live_exp_probe = core.probe(exp_p)
        if not (live_exp_probe.get('kind') == 'video' or live_exp_probe.get('has_video')):
            blockers.append('当前成片经 ffprobe 复核不是有效视频文件。')
        elif norm_plan is not None:
            cw = int((norm_plan.get('canvas') or {}).get('width') or 0)
            ch = int((norm_plan.get('canvas') or {}).get('height') or 0)
            ew = int(live_exp_probe.get('width') or 0)
            eh = int(live_exp_probe.get('height') or 0)
            if cw and ch and (ew != cw or eh != ch):
                blockers.append(f'当前成片实测分辨率 {ew}x{eh} 与计划画布 {cw}x{ch} 不一致（拒绝缩分辨率版）。')
    except Exception as exc:
        blockers.append(f'当前成片现场 ffprobe 复核失败：{exc}')

    dec_live, dec_err = audit_project._strict_decode(exp_p)
    if dec_live != 'passed':
        blockers.append(f'当前成片现场严格全解码未通过：{dec_err or dec_live}')

    # 2. Deterministic technical & creative hard blockers (NEVER overridable by human text)
    if int(audit_doc.get('source_overlaps_count') or 0) > 0:
        blockers.append(f'存在 {audit_doc["source_overlaps_count"]} 处源区间重复重叠，不可放行。')
    sd = audit_doc.get('strict_decode') if isinstance(audit_doc.get('strict_decode'), dict) else {}
    if sd.get('export') != 'passed' or any(v != 'passed' for v in sd.values()):
        blockers.append('全资产/导出严格解码存在未通过项，不可放行。')
    rg = audit_doc.get('review_gate')
    if not isinstance(rg, dict) or rg.get('pass_gate') is not True:
        blockers.append('audit review_gate 缺失或未通过（pass_gate 须明确为 true），不可放行。')
    aqc = audit_doc.get('audio_qc')
    if isinstance(aqc, dict) and aqc.get('pass_qc') is False:
        blockers.append('音频响度/削波质检未通过，不可放行。')
    vqc = audit_doc.get('visual_qc')
    if isinstance(vqc, dict) and vqc.get('pass_qc') is False:
        blockers.append('画面技术质检（过曝/黑帧/缺字/肤色）未通过，不可放行。')
    cqc = audit_doc.get('caption_qc')
    if isinstance(cqc, dict) and cqc.get('pass_qc') is False:
        blockers.append('字幕技术质检未通过（如字体路径被忽略、字幕碰撞或描边吞字），不可放行。')
    eqc = audit_doc.get('editorial_qc')
    if isinstance(eqc, dict):
        if (eqc.get('typography_qc') or {}).get('pass_typography_qc') is False:
            blockers.append('动效叠层检出 AI 模板/网页框装饰，不可放行。')
        if (eqc.get('interleave_qc') or {}).get('pass_interleave_qc') is False:
            blockers.append('主体穿插遮挡质检未通过，不可放行。')

    cr = audit_doc.get('creative_review') if isinstance(audit_doc.get('creative_review'), dict) else {}
    if not cr or cr.get('schema') != CREATIVE_REVIEW_SCHEMA or cr.get('status') == 'degraded':
        blockers.append('audit-report.json 缺少有效的 creative_review 数据或处于降级状态，请重新运行当前版本 audit。')
    elif (
        not isinstance(cr.get('editorial_design'), dict)
        or not isinstance(cr['editorial_design'].get('cut_table'), list)
        or not isinstance(cr.get('sound_completeness'), dict)
        or not isinstance(cr.get('visual_typography_design'), dict)
        or not isinstance(cr.get('hard_blockers'), list)
    ):
        blockers.append('audit-report.json 的 creative_review 结构不完整（缺少 editorial_design/cut_table/sound_completeness/visual_typography_design/hard_blockers）。')
    for hb in (cr.get('hard_blockers') or []):
        blockers.append(f'确定性硬阻断（不可人工口头覆盖）：{hb}')

    # 3. Reviewer actor & anti-agent-signing rule
    actor = str(review.get('reviewer_actor') or '').strip().lower()
    if actor != 'user':
        blockers.append('reviewer_actor 必须显式为 "user"（严禁 Agent 代签或自动放行）。')

    # 4. Continuous audiovisual review (separate from technical QC & user acceptance)
    cav = review.get('continuous_audiovisual_review')
    if not isinstance(cav, dict):
        blockers.append('缺少 continuous_audiovisual_review 对象，必须独立记录完整连续视听结果。')
    else:
        if cav.get('verdict') != 'approved':
            blockers.append(f'continuous_audiovisual_review.verdict 须为 "approved"，当前为 {cav.get("verdict")!r}。')
        if cav.get('watched_full_duration') is not True:
            blockers.append('continuous_audiovisual_review.watched_full_duration 必须为布尔 true。')
        if cav.get('listened_full_audio') is not True:
            blockers.append('continuous_audiovisual_review.listened_full_audio 必须为布尔 true。')
        if not _is_substantive_text(cav.get('notes'), min_len=6):
            blockers.append('continuous_audiovisual_review.notes 须填写具体连续看片听音结论（禁止空值或“通过/ok”等占位词）。')

    # 5. Explicit user final acceptance
    ufa = review.get('user_final_acceptance')
    if not isinstance(ufa, dict):
        blockers.append('缺少 user_final_acceptance 对象，必须包含用户本人明确终审认可。')
    else:
        if ufa.get('accepted') is not True:
            blockers.append('user_final_acceptance.accepted 必须为布尔 true。')
        if not _is_substantive_text(ufa.get('statement'), min_len=6, reject_provisional=True):
            blockers.append('user_final_acceptance.statement 须填写具体终审认可说明（禁止空白、占位词、未实看/未实听或“暂定”措辞）。')

    # 6. Six-role creative review (director, cinematographer, editor, art_director, sound_director, audience)
    roles_in = review.get('role_reviews')
    vtd = cr.get('visual_typography_design') if isinstance(cr.get('visual_typography_design'), dict) else {}
    has_audio_stream = bool((live_exp_probe or exp_probe).get('has_audio', True))
    if not isinstance(roles_in, dict):
        blockers.append(f'缺少 role_reviews（需完整涵盖 6 视角：{", ".join(REVIEW_ROLES)}）。')
    else:
        for role in REVIEW_ROLES:
            entry = roles_in.get(role)
            if not isinstance(entry, dict):
                blockers.append(f'role_reviews 缺少 {role} 视角审查结论。')
                continue
            verdict = entry.get('verdict')
            allow_na = (
                (role == 'art_director' and vtd.get('applicable') is False)
                or (role == 'sound_director' and not has_audio_stream)
            )
            if verdict == 'not_applicable':
                if not allow_na:
                    blockers.append(f'role_reviews.{role} 在本项目适用，不允许填 not_applicable 跳过。')
                elif not _is_substantive_text(entry.get('notes'), min_len=4):
                    blockers.append(f'role_reviews.{role} 标为 not_applicable 时仍须写明原因。')
            elif verdict != 'approved':
                blockers.append(f'role_reviews.{role}.verdict 须为 "approved"，当前为 {verdict!r}。')
            elif not _is_substantive_text(entry.get('notes'), min_len=6):
                blockers.append(f'role_reviews.{role}.notes 须填写实质性审片评语（禁止占位词）。')

    # 7. Unverified required speech & suspicious preview-patch voice checks
    sound_c = cr.get('sound_completeness') if isinstance(cr.get('sound_completeness'), dict) else {}
    if sound_c.get('pass_sound_completeness') is False:
        blockers.append('声音/旁白完整性存在未解决阻断，不可放行。')
    unverified_speech_clips = [
        c for c in (sound_c.get('clips') or [])
        if isinstance(c, dict) and c.get('status') == 'audio_present_speech_unverified'
    ]
    speech_reviews = review.get('speech_reviews') if isinstance(review.get('speech_reviews'), list) else []
    for sc in unverified_speech_clips:
        shot_id = str(sc.get('shot') or '')
        swin = sc.get('window') or [0.0, 0.0]
        reqs = list(sc.get('required_speech') or [])
        matched_sp = next(
            (
                sr for sr in speech_reviews
                if isinstance(sr, dict)
                and str(sr.get('shot') or '').strip() == shot_id
                and isinstance(sr.get('window'), list) and len(sr['window']) == 2
                and not any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in sr['window'])
                and abs(float(sr['window'][0]) - float(swin[0])) <= 0.15
                and abs(float(sr['window'][1]) - float(swin[1])) <= 0.15
            ),
            None,
        )
        if matched_sp is None:
            blockers.append(
                f'镜头 {shot_id} ({swin[0]}–{swin[1]}s) 缺少绑定母片的转写，须在 review.speech_reviews 提供对应窗口的人工听证记录（不可用泛泛角色评语替代）。'
            )
            continue
        heard = matched_sp.get('heard_phrases')
        heard_norm = _norm_speech(' '.join(str(x) for x in heard)) if isinstance(heard, list) else _norm_speech(str(heard or ''))
        missing_heard = [p for p in reqs if _norm_speech(p) not in heard_norm]
        if missing_heard:
            blockers.append(f'镜头 {shot_id} 的 speech_reviews.heard_phrases 未覆盖全部必说短语：{missing_heard}。')
        if matched_sp.get('verdict') != 'approved' or not _is_substantive_text(matched_sp.get('notes'), min_len=6):
            blockers.append(f'镜头 {shot_id} 的 speech_reviews 缺少 verdict="approved" 或有效人工听证说明。')

    patch_notes = [str(n) for n in (sound_c.get('unverified_patch_notes') or []) if str(n).strip()]
    if patch_notes:
        vs_verifs = review.get('voice_source_verifications') if isinstance(review.get('voice_source_verifications'), list) else []
        valid_vs = [
            v for v in vs_verifs
            if isinstance(v, dict)
            and v.get('verified_non_tts') is True
            and v.get('verdict') == 'approved'
            and _is_substantive_text(v.get('source_evidence'), min_len=6)
        ]
        if not valid_vs:
            blockers.append(
                '工程备注含预演素材补字/修音说明，须在 review.voice_source_verifications 中提交非机械 TTS 音源核实证据后方可放行。'
            )

    # 8. Major cut comparisons with verifiable alternative video clip inside <audit_dir>/comparisons
    ed_des = cr.get('editorial_design') if isinstance(cr.get('editorial_design'), dict) else {}
    cut_table = [c for c in (ed_des.get('cut_table') or []) if isinstance(c, dict)]
    cuts_requiring_comp = [c for c in cut_table if c.get('is_major_cut') and c.get('status') != 'implemented']
    raw_comps = review.get('major_cut_comparisons') if isinstance(review.get('major_cut_comparisons'), list) else []
    comp_root = audit_dir / 'comparisons'
    verified_comp_cuts: set[float] = set()
    for mc in cuts_requiring_comp:
        t_cut = float(mc['time_s'])
        ab_info = mc.get('actual_audio_bridge') if isinstance(mc.get('actual_audio_bridge'), dict) else {}
        if mc.get('status') == 'missing_audio_bridge' and not ab_info.get('premixed_unverifiable'):
            blockers.append(
                f'重大切点 {t_cut:.3f}s 声明了声桥但切点处无任何跨切点音源（非预混）；不得仅靠文字对比放行，请补齐独立声桥轨后重导重审。'
            )
            continue
        match_c = next(
            (
                item for item in raw_comps
                if isinstance(item, dict)
                and isinstance(item.get('time_s'), (int, float))
                and not isinstance(item.get('time_s'), bool)
                and abs(float(item['time_s']) - t_cut) <= 0.15
            ),
            None,
        )
        if match_c is None:
            blockers.append(
                f'重大切点 {t_cut:.3f}s（{mc.get("status")}）缺少 major_cut_comparisons 实看对比记录（仅在计划写理由不能放行）。'
            )
            continue
        opts = match_c.get('compared_options')
        norm_opts = [str(o).strip() for o in (opts if isinstance(opts, list) else []) if str(o).strip()]
        chosen_opt = str(match_c.get('chosen') or '').strip()
        cut_ok = True
        if len(set(norm_opts)) < 2:
            blockers.append(f'重大切点 {t_cut:.3f}s 的 compared_options 至少须列出 2 种不同对比方案。')
            cut_ok = False
        if not chosen_opt or chosen_opt not in norm_opts:
            blockers.append(f'重大切点 {t_cut:.3f}s 须在 chosen 中明确选定 compared_options 之一。')
            cut_ok = False
        if match_c.get('verdict') != 'approved' or not _is_substantive_text(match_c.get('evidence'), min_len=6):
            blockers.append(f'重大切点 {t_cut:.3f}s 缺少 verdict="approved" 或有效对比观察证据。')
            cut_ok = False

        # Require a real distinct comparison video clip strictly inside <audit_dir>/comparisons
        alt_raw = str(match_c.get('alternative_path') or '').strip()
        alt_sha = str(match_c.get('alternative_sha256') or '').strip().lower()
        if not alt_raw or not alt_sha or len(alt_sha) != 64:
            blockers.append(
                f'重大切点 {t_cut:.3f}s 缺少可核对的对照片段证据（须提供位于 audit/comparisons 内的 alternative_path 与 64 位 alternative_sha256）。'
            )
            cut_ok = False
        else:
            alt_cand = Path(alt_raw) if Path(alt_raw).is_absolute() else (comp_root / alt_raw)
            if alt_cand.is_symlink() or not alt_cand.is_file() or not edit_review._safe_is_within(alt_cand, comp_root):
                blockers.append(
                    f'重大切点 {t_cut:.3f}s 的对照片段路径必须位于审片目录 comparisons/ 内且为真实文件（非符号链接）：{alt_raw}'
                )
                cut_ok = False
            else:
                real_alt_sha = file_hash.sha256(alt_cand.resolve())
                if real_alt_sha.lower() != alt_sha:
                    blockers.append(f'重大切点 {t_cut:.3f}s 的 alternative_sha256 与磁盘文件不一致。')
                    cut_ok = False
                elif real_alt_sha.lower() == actual_exp_sha.lower():
                    blockers.append(f'重大切点 {t_cut:.3f}s 的对照片段与当前成片哈希完全相同，不能充作不同版本对比。')
                    cut_ok = False
                else:
                    try:
                        alt_probe = core.probe(alt_cand.resolve())
                        if not (alt_probe.get('kind') == 'video' or alt_probe.get('has_video')) or float(alt_probe.get('duration') or 0.0) <= 0.0:
                            blockers.append(f'重大切点 {t_cut:.3f}s 的对照片段不是有效视频文件。')
                            cut_ok = False
                        elif mc.get('planned_audio_bridge') and not alt_probe.get('has_audio'):
                            blockers.append(f'重大切点 {t_cut:.3f}s 涉及声桥对比，但对照片段不含音轨。')
                            cut_ok = False
                    except Exception as exc:
                        blockers.append(f'重大切点 {t_cut:.3f}s 的对照片段探测失败：{exc}')
                        cut_ok = False
        if cut_ok:
            verified_comp_cuts.add(t_cut)

    # 9. Visual / typography art_direction + LIVE PNG re-verification + strict (category, time_s, sha256) review match
    if vtd.get('applicable'):
        if vtd.get('art_direction_required', True):
            if not vtd.get('art_direction_declared') or vtd.get('missing_design_fields'):
                missing_f = ', '.join(vtd.get('missing_design_fields') or ['art_direction'])
                blockers.append(f'本项目包含图文/包装但 plan.art_direction 缺失（{missing_f}），须先补齐视觉规范并重跑构建审计。')
        if not vtd.get('samples_ready'):
            blockers.append('图文/片尾缺少已验证的真实渲染样张（请 build 带对应 --preview-times 并重跑 audit）。')

        fps_live = float(((norm_plan or {}).get('canvas') or {}).get('fps') or 24.0)
        sample_time_tol = 0.5 / max(1.0, fps_live)
        previews_root = (bdir / 'previews') if bdir is not None else None
        inspect_root = audit_dir / 'inspect_frames'
        audit_inspect_frames = [
            fr for fr in ((audit_doc.get('inspect_frames') or {}).get('frames') or [])
            if isinstance(fr, dict)
        ] if isinstance(audit_doc.get('inspect_frames'), dict) else []
        verified_by_cat = {
            str(vs.get('category') or ''): vs
            for vs in (vtd.get('verified_samples') or [])
            if isinstance(vs, dict) and isinstance(vs.get('preview'), dict)
        }
        req_samples = [s for s in (vtd.get('required_samples') or []) if isinstance(s, dict)]
        sample_reviews = review.get('visual_sample_reviews') if isinstance(review.get('visual_sample_reviews'), list) else []
        for req in req_samples:
            cat = str(req.get('category') or '')
            vs_entry = verified_by_cat.get(cat)
            pv = (vs_entry or {}).get('preview') if isinstance(vs_entry, dict) else None
            if not isinstance(pv, dict):
                blockers.append(f'缺少已核验的样张元数据：{cat}。')
                continue
            pv_src = str(pv.get('source') or '').strip()
            if pv_src not in ('build_preview', 'inspect_frame'):
                blockers.append(f'图文样张 {cat} 来源非法（仅接受 build_preview 或 inspect_frame）：{pv_src!r}。')
                continue
            allowed_root = inspect_root if pv_src == 'inspect_frame' else previews_root
            pv_sha = str(pv.get('sha256') or '').strip().lower()
            pv_path = str(pv.get('path') or '').strip()
            pv_time = pv.get('time')
            if pv_time is None or isinstance(pv_time, bool) or not isinstance(pv_time, (int, float)):
                blockers.append(f'图文样张 {cat} 缺少合法时码。')
                continue
            # Window bounds check against required sample window
            w0, w1 = req.get('window') or [0.0, 0.0]
            if req.get('exact_frame') or abs(float(w1) - float(w0)) < 1e-6:
                in_req_win = abs(float(pv_time) - float(w0)) <= sample_time_tol + 1e-6
            else:
                in_req_win = (float(w0) - 1e-6 <= float(pv_time) < float(w1) - 1e-6)
            if not in_req_win:
                blockers.append(f'图文样张 {cat} 时码 {pv_time}s 超出目标有效窗口 {req.get("window")}。')
                continue
            live_png = _verify_sample_png(pv_path, pv_sha, allowed_root)
            if live_png is None:
                blockers.append(f'图文样张 {cat} 现场复核失败（文件被改动、超出受限目录、为符号链接或非有效 PNG）。')
                continue
            # ALWAYS cross-check against the live manifest (never bypass when list is empty!)
            live_path_norm = live_png['path'].casefold()
            if pv_src == 'build_preview':
                in_manifest = any(
                    str(bp.get('sha256') or '').strip().lower() == pv_sha
                    and bp.get('path') and Path(str(bp['path'])).expanduser().resolve().as_posix().lower() == Path(live_png['path']).as_posix().lower()
                    and bp.get('time') is not None and not isinstance(bp.get('time'), bool)
                    and abs(float(bp['time']) - float(pv_time)) <= sample_time_tol + 1e-6
                    for bp in live_build_previews
                )
            else:
                in_manifest = any(
                    str(fr.get('sha256') or '').strip().lower() == pv_sha
                    and fr.get('path') and Path(str(fr['path'])).expanduser().resolve().as_posix().lower() == Path(live_png['path']).as_posix().lower()
                    and fr.get('time_s') is not None and not isinstance(fr.get('time_s'), bool)
                    and abs(float(fr['time_s']) - float(pv_time)) <= sample_time_tol + 1e-6
                    for fr in audit_inspect_frames
                )
            if not in_manifest:
                blockers.append(f'图文样张 {cat} 与当前 {pv_src} 清单中的路径、时码或哈希不一致（或清单为空）。')
                continue
            _ = live_path_norm

            matched_sr = next(
                (
                    sr for sr in sample_reviews
                    if isinstance(sr, dict)
                    and str(sr.get('category') or '').strip() == cat
                    and isinstance(sr.get('time_s'), (int, float))
                    and not isinstance(sr.get('time_s'), bool)
                    and abs(float(sr['time_s']) - float(pv_time)) <= sample_time_tol + 1e-6
                    and str(sr.get('sha256') or '').strip().lower() == pv_sha
                ),
                None,
            )
            if matched_sr is None:
                blockers.append(
                    f'缺少与实渲染样张精确匹配的视觉审查记录：{cat}（须同时匹配 category、time_s={pv_time} 与 sha256={pv_sha[:12]}…）。'
                )
            elif matched_sr.get('verdict') != 'approved' or not _is_substantive_text(matched_sr.get('notes'), min_len=6):
                blockers.append(f'图文样张 {cat} 未获 verdict="approved" 或缺少有效视觉评语。')

    # 10. Any remaining non-hard attention_reasons must be explicitly accounted for (no 1-char substring match!)
    att_reasons = [str(a) for a in (audit_doc.get('attention_reasons') or []) if str(a).strip()]
    if isinstance(norm_plan, dict):
        live_rev_checks = revision_review.collect_revision_history(norm_plan).get('declared_revision_checks') or []
        att_set = set(att_reasons)
        for rc_item in live_rev_checks:
            expected_rc_msg = revision_review.format_revision_check_warning(rc_item)
            if expected_rc_msg not in att_set:
                blockers.append(
                    f'audit-report.json 缺少当前计划 revision_checks 对应的复核提示（{rc_item}），请重新运行 audit 后再终验放行。'
                )
    resolved_att = review.get('resolved_attentions') if isinstance(review.get('resolved_attentions'), list) else []
    if att_reasons:
        valid_res_notes = [
            item for item in resolved_att
            if isinstance(item, dict)
            and item.get('verdict') == 'approved'
            and _is_substantive_text(item.get('resolution'), min_len=6)
        ]
        all_major_cuts_verified = bool(cuts_requiring_comp) and (len(verified_comp_cuts) == len(cuts_requiring_comp))
        conn_qc_doc = audit_doc.get('connection_qc') if isinstance(audit_doc.get('connection_qc'), dict) else None
        conn_warnings = {
            str(w).strip() for w in ((conn_qc_doc or {}).get('warnings') or []) if str(w).strip()
        }
        exp_cut_warnings = {
            str(w).strip()
            for w in ((((conn_qc_doc or {}).get('export_observed_cuts')) or {}).get('warnings') or [])
            if str(w).strip()
        }
        rev_warnings = {
            str(w).strip()
            for w in (((cr.get('revision_review') or {}).get('warnings')) or [])
            if str(w).strip()
        }
        unhandled = []
        for idx_att, reason in enumerate(att_reasons):
            is_revision_or_export_cut = (
                reason.startswith(revision_review.REVISION_CHECK_ATTENTION_PREFIX)
                or reason.startswith(revision_review.PRIOR_FEEDBACK_ATTENTION_PREFIX)
                or (reason in rev_warnings)
                or (reason in exp_cut_warnings)
            )
            is_legacy_conn_cut_attn = (
                not is_revision_or_export_cut
                and any(k in reason.lower() for k in ('hard cut', 'cut-boundary', 'cut_jump'))
                and (conn_qc_doc is None or reason in conn_warnings)
            )
            if is_legacy_conn_cut_attn and all_major_cuts_verified:
                continue
            matched_att = any(
                (
                    isinstance(item.get('attention_index'), int)
                    and not isinstance(item.get('attention_index'), bool)
                    and item['attention_index'] == idx_att
                )
                or _attention_matches(str(item.get('attention') or ''), reason)
                for item in valid_res_notes
            )
            if matched_att:
                continue
            unhandled.append(reason)
        for u in unhandled:
            blockers.append(f'audit 提示项尚未在 resolved_attentions 中给出有效核处：{u}')

    if blockers:
        raise ValueError('Final delivery gate rejected:\n- ' + '\n- '.join(dict.fromkeys(blockers)))

    receipt = {
        'schema': DELIVERY_RECEIPT_SCHEMA,
        'status': 'passed',
        'delivery_ready': True,
        'release_stage': 'final_accepted',
        'finalized_at': _utc_now_iso(),
        'audit_report': str(audit_p),
        'build_dir': str(bdir) if bdir is not None else None,
        'export_path': str(exp_p),
        'export_sha256': actual_exp_sha,
        'plan_sha256': live_norm_plan_sha or er_plan_sha,
        'plan_file_sha256': file_hash.sha256(plan_p) if plan_p is not None else None,
        'build_verification': bv,
        'live_reverification': {
            'plan_validated': True,
            'build_report_matched': True,
            'fcproj_matched': True,
            'export_probe_matched': True,
            'export_strict_decode': 'passed',
        },
        'reviewer_actor': 'user',
        'identity_boundary': (
            '程序已现场复核成片/计划/构建/工程/样张哈希一致性与完整人工记录结构，但无法从密码学上认证操作者物理身份；'
            '须由真实用户在连续看片听音后确认放行。'
        ),
        'continuous_audiovisual_review': cav,
        'user_final_acceptance': ufa,
        'role_reviews': {r: roles_in[r] for r in REVIEW_ROLES},
        'major_cut_comparisons': raw_comps,
        'visual_sample_reviews': review.get('visual_sample_reviews') or [],
        'speech_reviews': speech_reviews,
        'voice_source_verifications': review.get('voice_source_verifications') or [],
        'resolved_attentions': resolved_att,
    }
    out_p.parent.mkdir(parents=True, exist_ok=True)
    runtime_common.write_json_atomic(out_p, receipt)
    return {**receipt, 'receipt_path': str(out_p)}
