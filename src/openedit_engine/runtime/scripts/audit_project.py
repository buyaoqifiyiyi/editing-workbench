"""End-to-end project audit: plan validation, source overlap check, strict decode, loudness QC, beat alignment, and contact sheet."""
import argparse
from collections import defaultdict
import json
import math
import os
from pathlib import Path
import re
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import audio_master
import file_hash
import media_qc
import revision_review
import runtime_core as core
import runtime_paths

DEFAULT_REVIEW_FPS = 12.0

# Regression-review warning thresholds for alpha-weighted subject/graphic interleave overlap
# (regression alert lines only, not universal aesthetic rules).
OCCLUSION_MIN_RATIO = 0.01
OCCLUSION_FULL_RATIO = 0.95
_INTERLEAVE_VIDEO_EXTS = frozenset({
    '.mp4', '.mov', '.mkv', '.webm', '.avi', '.mxf', '.m4v', '.ts', '.mts', '.m2ts',
})

_TEXT_PARAM_KEYS = frozenset({
    'title', 'subtitle', 'text', 'label', 'sublabel', 'badge', 'period',
    'kpi_label', 'pill_text', 'note', 'rec_label', 'top_right', 'bottom_left',
    'top_code', 'bottom_code', 'left', 'right', 'value', 'display', 'header',
    'left_header', 'right_header',
})


def _parse_sfnt_cmap(data, offset, codepoints):
    if offset + 12 > len(data):
        return
    num_tables = struct.unpack_from('>H', data, offset + 4)[0]
    cmap_off = None
    cmap_len = 0
    for i in range(num_tables):
        rec_off = offset + 12 + i * 16
        if rec_off + 16 > len(data):
            break
        tag, _, tbl_off, tbl_len = struct.unpack_from('>4sIII', data, rec_off)
        if tag == b'cmap':
            cmap_off, cmap_len = tbl_off, tbl_len
            break
    if cmap_off is None or cmap_off + 4 > len(data) or cmap_off + cmap_len > len(data):
        return
    _, num_sub = struct.unpack_from('>HH', data, cmap_off)
    for i in range(num_sub):
        sub_rec = cmap_off + 4 + i * 8
        if sub_rec + 8 > len(data):
            break
        plat_id, enc_id, rel_off = struct.unpack_from('>HHI', data, sub_rec)
        if not ((plat_id == 3 and enc_id in (1, 10)) or (plat_id == 0 and enc_id in (3, 4))):
            continue
        sub_off = cmap_off + rel_off
        if sub_off + 4 > len(data):
            continue
        fmt = struct.unpack_from('>H', data, sub_off)[0]
        if fmt == 4 and sub_off + 14 <= len(data):
            seg_count_x2 = struct.unpack_from('>H', data, sub_off + 6)[0]
            seg_count = seg_count_x2 // 2
            end_base = sub_off + 14
            start_base = end_base + seg_count_x2 + 2
            if start_base + seg_count_x2 > len(data):
                continue
            for j in range(seg_count):
                e_cp = struct.unpack_from('>H', data, end_base + j * 2)[0]
                s_cp = struct.unpack_from('>H', data, start_base + j * 2)[0]
                if s_cp == 0xFFFF and e_cp == 0xFFFF:
                    continue
                if s_cp <= e_cp:
                    codepoints.update(range(s_cp, e_cp + 1))
        elif fmt == 12 and sub_off + 16 <= len(data):
            num_groups = struct.unpack_from('>I', data, sub_off + 12)[0]
            grp_base = sub_off + 16
            if grp_base + num_groups * 12 > len(data):
                continue
            for j in range(num_groups):
                s_cp, e_cp, _ = struct.unpack_from('>III', data, grp_base + j * 12)
                e_clamped = min(e_cp, 0x10FFFF)
                if s_cp <= e_clamped:
                    codepoints.update(range(s_cp, e_clamped + 1))


def _ttf_codepoints(font_path):
    """Extract supported Unicode codepoints from a local TTF/OTF/TTC cmap table via stdlib struct."""
    try:
        data = Path(font_path).read_bytes()
    except OSError:
        return None
    if len(data) < 12:
        return None
    codepoints = set()
    magic = data[:4]
    if magic == b'ttcf':
        num_fonts = struct.unpack_from('>I', data, 8)[0]
        for i in range(min(num_fonts, 32)):
            off_pos = 12 + i * 4
            if off_pos + 4 > len(data):
                break
            font_off = struct.unpack_from('>I', data, off_pos)[0]
            _parse_sfnt_cmap(data, font_off, codepoints)
    elif magic in (b'\x00\x01\x00\x00', b'OTTO', b'true'):
        _parse_sfnt_cmap(data, 0, codepoints)
    else:
        return None
    return codepoints if codepoints else None


def _iter_text_param_strings(obj, out_list):
    if isinstance(obj, dict):
        for key, val in obj.items():
            if key in _TEXT_PARAM_KEYS and isinstance(val, str) and val.strip():
                out_list.append(val)
            elif isinstance(val, (dict, list)):
                _iter_text_param_strings(val, out_list)
    elif isinstance(obj, list):
        for item in obj:
            _iter_text_param_strings(item, out_list)


def _collect_plan_texts(plan):
    collected = []
    for idx, cap in enumerate(plan.get('captions') or []):
        if isinstance(cap, dict) and isinstance(cap.get('text'), str) and cap['text'].strip():
            collected.append((f'captions[{idx}]', cap['text'], cap.get('font_path')))
    for idx, ov in enumerate(plan.get('overlays') or []):
        if not isinstance(ov, dict):
            continue
        ov_font = ov.get('font_path')
        param_texts = []
        if isinstance(ov.get('params'), dict):
            _iter_text_param_strings(ov['params'], param_texts)
        for text_val in param_texts:
            collected.append((f'overlays[{idx}].params', text_val, ov_font))
        for lidx, layer in enumerate(ov.get('layers') or []):
            if isinstance(layer, dict) and layer.get('type') == 'text' and isinstance(layer.get('text'), str) and layer['text'].strip():
                collected.append((f'overlays[{idx}].layers[{lidx}]', layer['text'], layer.get('font_path') or ov_font))
    return collected


def _check_font_glyphs(plan, extra_font_path=None):
    override_font = None
    if extra_font_path:
        override_font = Path(os.path.expanduser(os.path.expandvars(str(extra_font_path)))).resolve()
        if not override_font.is_file():
            raise ValueError(f'Font file does not exist: {override_font}')
    default_font = override_font or runtime_paths.discover_cjk_font_file()

    texts = _collect_plan_texts(plan)
    cmap_cache = {}
    checked_fonts = []
    missing = []

    def _get_cmap(fpath):
        key = str(Path(fpath).resolve())
        if key not in cmap_cache:
            cmap_cache[key] = _ttf_codepoints(key)
            if key not in checked_fonts:
                checked_fonts.append(key)
        return cmap_cache[key], key

    for source_label, text, item_font in texts:
        target_font = item_font or default_font
        if target_font is None or not Path(target_font).is_file():
            continue
        cps, font_key = _get_cmap(target_font)
        if cps is None:
            continue
        absent = []
        seen_ch = set()
        for ch in text:
            if ch.isspace() or ord(ch) < 32:
                continue
            if ord(ch) not in cps and ch not in seen_ch:
                seen_ch.add(ch)
                absent.append(f'{ch} (U+{ord(ch):04X})')
        if absent:
            missing.append({
                'font': font_key,
                'source': source_label,
                'missing_chars': absent[:16],
                'sample': text[:48],
            })

    return {
        'checked_fonts': checked_fonts,
        'checked_strings': len(texts),
        'missing': missing,
    }


def _analyze_visual_frame(img_rgb, ts):
    arr = np.asarray(img_rgb, dtype=np.float32)
    luma = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    h = luma.shape[0]
    band = max(1, h // 10)
    clip_ratio = float((luma >= 250.0).mean())
    black_ratio = float((luma <= 10.0).mean())
    luma_mean = float(luma.mean())
    luma_std = float(luma.std())
    p05, p50, p95 = [float(x) for x in np.percentile(luma, (5.0, 50.0, 95.0))]

    sub = arr[::8, ::8, :].reshape(-1, 3) / 255.0
    lin = np.where(sub <= 0.04045, sub / 12.92, np.power((sub + 0.055) / 1.055, 2.4))
    l_v = np.cbrt(np.maximum(0.4122215 * lin[:, 0] + 0.5363325 * lin[:, 1] + 0.0514460 * lin[:, 2], 0.0))
    m_v = np.cbrt(np.maximum(0.2119035 * lin[:, 0] + 0.6806995 * lin[:, 1] + 0.1073970 * lin[:, 2], 0.0))
    s_v = np.cbrt(np.maximum(0.0883025 * lin[:, 0] + 0.2817188 * lin[:, 1] + 0.6299787 * lin[:, 2], 0.0))
    ok_l = float((0.2104543 * l_v + 0.7936178 * m_v - 0.0040720 * s_v).mean())
    ok_a = float((1.9779985 * l_v - 2.4285922 * m_v + 0.4505937 * s_v).mean())
    ok_b = float((0.0259040 * l_v + 0.7827718 * m_v - 0.8086758 * s_v).mean())

    return {
        'time': round(float(ts), 3),
        'highlight_clip_ratio': round(clip_ratio, 4),
        'near_black_ratio': round(black_ratio, 4),
        'luma_mean': round(luma_mean, 2),
        'luma_std': round(luma_std, 2),
        'luma_p05': round(p05, 1),
        'luma_p50': round(p50, 1),
        'luma_p95': round(p95, 1),
        'luma_dynamic_range': round(p95 - p05, 1),
        'oklab_mean': [round(ok_l, 4), round(ok_a, 4), round(ok_b, 4)],
        'top_band_luma': round(float(luma[:band, :].mean()), 2),
        'bottom_band_luma': round(float(luma[-band:, :].mean()), 2),
        'is_blowout': bool(clip_ratio >= 0.35),
        'is_black': bool(black_ratio >= 0.95),
        'is_flat': bool(luma_std < 6.0),
    }


def main_track(plan):
    """Track that carries the shots (plan main_track, default 'video'); cuts are read from it."""
    return str(plan.get('main_track') or 'video')


def _analyze_pacing_qc(v1_clips, plan=None):
    """Advisory editing rhythm & cadence telemetry for primary V1 timeline clips."""
    durs = [max(0.0, float(c['duration'])) for c in v1_clips]
    if not durs:
        return {
            'clip_count': 0,
            'asl_seconds': 0.0,
            'min_duration_s': 0.0,
            'max_duration_s': 0.0,
            'duration_cv': 0.0,
            'micro_cuts_under_0_25s': 0,
            'long_holds_over_6s': 0,
            'rhythm_monotony_warning': False,
            'notes': [],
        }
    mean_d = sum(durs) / len(durs)
    var_d = sum((d - mean_d) ** 2 for d in durs) / len(durs)
    cv = (var_d ** 0.5) / mean_d if mean_d > 1e-6 else 0.0
    micro = sum(1 for d in durs if d < 0.25)
    holds = sum(1 for d in durs if d > revision_review.LONG_HOLD_WARNING_S)
    has_accents = any(
        c.get(k) for c in v1_clips for k in ('camera_motion', 'shader_fx', 'transition')
    ) or any(abs(float(c.get('speed', 1.0)) - 1.0) > 1e-3 for c in v1_clips)
    if isinstance(plan, dict) and plan.get('overlays'):
        has_accents = True
    monotony = bool(len(durs) >= 5 and cv < 0.08 and not has_accents)
    pacing_contrast_advisory = bool(len(durs) >= 6 and cv < 0.15)
    notes = []
    if len(durs) >= 6 and cv < 0.08:
        notes.append('uniform_metronome_cadence_consider_variation')
    elif pacing_contrast_advisory:
        notes.append('flat_pacing_low_contrast_consider_burst_and_hold')
    if monotony:
        notes.append('rhythm_monotony_uniform_cuts_without_accents')
    if micro > 0:
        notes.append(f'{micro}_micro_cut_under_250ms')
    if holds > 0:
        notes.append(f'{holds}_long_hold_over_6s')
    return {
        'clip_count': len(durs),
        'asl_seconds': round(mean_d, 3),
        'min_duration_s': round(min(durs), 3),
        'max_duration_s': round(max(durs), 3),
        'duration_cv': round(cv, 3),
        'micro_cuts_under_0_25s': micro,
        'long_holds_over_6s': holds,
        'rhythm_monotony_warning': monotony,
        'pacing_contrast_advisory': pacing_contrast_advisory,
        'notes': notes,
    }


def _load_speech_cues(transcript_path, plan, *, include_words=False):
    """Load speech cues from transcript JSON/SRT, or fall back to plan['captions']."""
    cues = []
    source = 'none'
    if transcript_path:
        tp = Path(os.path.expanduser(os.path.expandvars(str(transcript_path)))).resolve()
        if not tp.is_file():
            raise ValueError(f'Transcript file does not exist: {tp}')
        raw = tp.read_text(encoding='utf-8-sig')
        if tp.suffix.lower() == '.json':
            data = json.loads(raw)
            items = data.get('segments', data) if isinstance(data, dict) else data
            if isinstance(items, list):
                for seg in items:
                    if not isinstance(seg, dict):
                        continue
                    txt = str(seg.get('text') or '').strip()
                    if not txt:
                        continue
                    s0 = float(seg.get('start') or 0.0)
                    e0 = float(seg.get('end') or s0)
                    cue = {'start': max(0.0, s0), 'end': max(s0, e0), 'text': txt}
                    if include_words and isinstance(seg.get('words'), list):
                        cue['words'] = [dict(w) for w in seg['words'] if isinstance(w, dict)]
                    cues.append(cue)
            source = f'json:{tp.name}'
        else:
            def _ts(val):
                h, m, rest = val.strip().replace(',', '.').split(':')
                return int(h) * 3600.0 + int(m) * 60.0 + float(rest)
            for block in re.split(r'\r?\n\s*\r?\n', raw.strip()):
                lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
                ts_idx = next((i for i, ln in enumerate(lines) if '-->' in ln), -1)
                if ts_idx < 0:
                    continue
                left, right = lines[ts_idx].split('-->', 1)
                txt = ' '.join(lines[ts_idx + 1:]).strip()
                if txt:
                    s0 = _ts(left)
                    e0 = _ts(right.split()[0])
                    cues.append({'start': max(0.0, s0), 'end': max(s0, e0), 'text': txt})
            source = f'srt:{tp.name}'
    elif isinstance(plan, dict) and plan.get('captions'):
        for cap in plan.get('captions') or []:
            if not isinstance(cap, dict):
                continue
            txt = str(cap.get('text') or '').strip()
            if not txt:
                continue
            s0 = float(cap.get('start') or 0.0)
            d0 = float(cap.get('duration') or 0.0)
            e0 = float(cap.get('end')) if cap.get('end') is not None else (s0 + max(0.0, d0))
            cues.append({'start': max(0.0, s0), 'end': max(s0, e0), 'text': txt})
        if cues:
            source = 'plan:captions'
    cues.sort(key=lambda c: c['start'])
    return cues, source


def _analyze_viral_pacing_qc(export_path, export_probe, plan, *, style_mode='viral_narrative', transcript_path=None):
    """Empirical LibTV viral retention & pacing audit on a rendered export."""
    dur = float((export_probe or {}).get('duration') or 0.0)
    if dur <= 0.1 or not (export_probe or {}).get('has_video'):
        return {
            'style_mode': style_mode,
            'metrics': {'duration_sec': round(dur, 2)},
            'warnings': ['Export has no video stream or duration <= 0.1s; viral pacing check skipped.'],
            'pass_qc': False,
            'caveats': ['scdet=12 may undercount dark low-contrast cuts; verify visually on dark scenes.'],
        }

    ffmpeg = core.tool('ffmpeg')
    scan_dur = min(dur, 300.0)

    # 1. Opening 0-1s luma (black card detection)
    lum = subprocess.run([
        ffmpeg, '-hide_banner', '-nostats', '-t', f'{min(1.0, dur):.2f}', '-i', str(export_path),
        '-vf', 'scale=64:36,signalstats,metadata=print',
        '-an', '-f', 'null', '-',
    ], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30)
    yavgs = [float(x) for x in re.findall(r'YAVG=([\d.]+)', lum.stderr or '')]
    opening_luma = round(statistics.mean(yavgs), 1) if yavgs else None
    starts_black_card = bool(opening_luma is not None and opening_luma < 22.0)

    # 2. Scene cuts via scdet=threshold=12
    sc = subprocess.run([
        ffmpeg, '-hide_banner', '-nostats', '-t', f'{scan_dur:.2f}', '-i', str(export_path),
        '-vf', 'scale=320:-2,scdet=threshold=12:sc_pass=1',
        '-an', '-f', 'null', '-',
    ], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=180)
    cuts = []
    for m in re.finditer(r'lavfi\.scd\.time:\s*([\d.]+)', sc.stderr or ''):
        t = float(m.group(1))
        if 0.15 < t < scan_dur - 0.15:
            if not cuts or (t - cuts[-1]) >= 0.25:
                cuts.append(round(t, 3))

    bounds = [0.0] + cuts + [scan_dur]
    shot_lens = [round(bounds[i + 1] - bounds[i], 3) for i in range(len(bounds) - 1) if bounds[i + 1] - bounds[i] >= 0.15]
    shot_count = len(shot_lens)
    asl_sec = round(statistics.mean(shot_lens), 3) if shot_lens else round(scan_dur, 3)
    med_sl = round(statistics.median(shot_lens), 3) if shot_lens else round(scan_dur, 3)
    std_sl = statistics.pstdev(shot_lens) if len(shot_lens) > 1 else 0.0
    cv_sl = round(std_sl / max(0.01, asl_sec), 3)
    first_cut = cuts[0] if cuts else round(scan_dur, 3)
    cuts_3s = sum(1 for c in cuts if c <= 3.0)
    cuts_10s = sum(1 for c in cuts if c <= 10.0)
    cpm = round(len(cuts) / (scan_dur / 60.0), 2) if scan_dur > 0 else 0.0

    # 3. Audio telemetry (16kHz mono PCM, capped at 240s)
    has_audio = bool((export_probe or {}).get('has_audio'))
    open_3s_db = None
    silence_pct = None
    dyn_range_db = None
    wav_dur = 0.0
    if has_audio:
        wh_cap = min(dur, 240.0)
        with tempfile.TemporaryDirectory(prefix='oe-viral-aud-') as tmpd:
            wav_p = Path(tmpd) / 'aud.wav'
            subprocess.run([
                ffmpeg, '-y', '-v', 'error', '-t', f'{wh_cap:.2f}', '-i', str(export_path),
                '-vn', '-ac', '1', '-ar', '16000', '-c:a', 'pcm_s16le', str(wav_p),
            ], check=True, timeout=60)
            with wave.open(str(wav_p), 'rb') as wf:
                sr = wf.getframerate()
                raw = wf.readframes(wf.getnframes())
            arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            wav_dur = len(arr) / float(max(1, sr))
            if len(arr) > sr // 4:
                n3 = min(len(arr), 3 * sr)
                rms3 = float(np.sqrt(np.mean(arr[:n3] * arr[:n3])))
                open_3s_db = round(20.0 * math.log10(max(1e-6, rms3)), 1)
                win = int(0.1 * sr)
                nfrm = len(arr) // win
                if nfrm >= 1:
                    frames = arr[:nfrm * win].reshape(nfrm, win)
                    fdb = 20.0 * np.log10(np.maximum(1e-6, np.sqrt(np.mean(frames * frames, axis=1))))
                    silence_pct = round(float(np.mean(fdb < -40.0) * 100.0), 1)
                    dyn_range_db = round(float(np.percentile(fdb, 95) - np.percentile(fdb, 10)), 1)

    # 4. Speech hook telemetry (mega-segment capped eff_speech_cov_pct)
    cues, cue_source = _load_speech_cues(transcript_path, plan)
    first_speech_sec = None
    chars_per_min = None
    eff_speech_cov_pct = None
    total_chars = 0
    if cues:
        wd = max(1.0, wav_dur if wav_dur > 0 else scan_dur)
        scoped = [c for c in cues if c['start'] < wd]
        if scoped:
            first_speech_sec = round(scoped[0]['start'], 2)
            eff_sp = 0.0
            for c in scoped:
                nch = len(re.sub(r'[\s，。！？、；：…—,.!?;:\-\"\'“”‘’「」]', '', c['text']))
                total_chars += nch
                seg_d = max(0.0, min(wd, c['end']) - c['start'])
                eff_sp += min(seg_d, max(0.4, nch / 3.0 + 0.5))
            chars_per_min = round(total_chars / (wd / 60.0), 1)
            eff_speech_cov_pct = round(min(100.0, 100.0 * eff_sp / wd), 1)

    # 5. Threshold evaluation (viral_narrative vs art_festival)
    is_viral = (style_mode != 'art_festival')
    warnings = []
    if starts_black_card:
        warnings.append(
            f'Opening black/near-black card detected (0–1s luma={opening_luma} < 22.0); '
            'start directly on live motion (0.0% of LibTV 30w+ hits open black).'
        )

    fc_limit = 4.0 if is_viral else 10.0
    pov_exception = bool(open_3s_db is not None and open_3s_db >= -20.0 and chars_per_min is not None and chars_per_min >= 90.0)
    if first_cut > fc_limit and not pov_exception:
        warnings.append(
            f'Slow opening cut: first_cut_sec={first_cut:.2f}s exceeds {fc_limit:.1f}s '
            f'({style_mode}; POV/long-take exception requires open_3s_db>=-20 and chars_per_min>=90).'
        )

    if is_viral and dur >= 12.0 and cuts_10s < 2 and not pov_exception:
        warnings.append(
            f'Low opening cut density: cuts_first_10s={cuts_10s} (<2 cuts in opening 10s; LibTV 30w+ median: 3).'
        )

    asl_limit = 5.0 if is_viral else 9.0
    if asl_sec > asl_limit and not pov_exception:
        warnings.append(
            f'Slow average shot length: asl_sec={asl_sec:.2f}s exceeds {asl_limit:.1f}s ({style_mode}; LibTV 30w+ median: 3.26s).'
        )

    cv_limit = 0.72 if is_viral else 0.60
    if shot_count >= 5 and cv_sl < cv_limit:
        warnings.append(
            f'Flat metronome shot-length rhythm: shot_len_cv={cv_sl:.3f} < {cv_limit:.2f} '
            'across {n} shots; vary tight reaction inserts against longer holds.'.format(n=shot_count)
        )

    sil_limit = 5.0 if is_viral else 12.0
    if silence_pct is not None and silence_pct > sil_limit:
        warnings.append(
            f'Excess dead-air silence: silence_pct={silence_pct:.1f}% (> {sil_limit:.1f}% below -40 dB; LibTV 30w+ median: 0.85%).'
        )

    if is_viral and has_audio and open_3s_db is not None and open_3s_db < -24.0:
        warnings.append(
            f'Weak opening 3s loudness: open_3s_db={open_3s_db:.1f} dB (< -24.0 dB; LibTV 30w+ median: -16.2 dB).'
        )

    if cues and first_speech_sec is not None:
        fs_limit = 5.0 if is_viral else 18.0
        if first_speech_sec > fs_limit:
            warnings.append(
                f'Late first dialogue/VO hook: first_speech_sec={first_speech_sec:.2f}s (> {fs_limit:.1f}s; LibTV 30w+ median: 0.19s).'
            )
    if cues and chars_per_min is not None:
        cpm_limit = 60.0 if is_viral else 30.0
        if chars_per_min < cpm_limit:
            warnings.append(
                f'Sparse dialogue/VO density: chars_per_min={chars_per_min:.1f} (< {cpm_limit:.1f}; LibTV 30w+ median: 122.9).'
            )

    return {
        'style_mode': style_mode,
        'cue_source': cue_source,
        'metrics': {
            'duration_sec': round(dur, 2),
            'scanned_sec': round(scan_dur, 2),
            'opening_luma_0_1s': opening_luma,
            'starts_black_card': starts_black_card,
            'cut_count': len(cuts),
            'shot_count': shot_count,
            'first_cut_sec': first_cut,
            'cuts_first_3s': cuts_3s,
            'cuts_first_10s': cuts_10s,
            'asl_sec': asl_sec,
            'median_shot_len': med_sl,
            'shot_len_cv': cv_sl,
            'cuts_per_min': cpm,
            'open_3s_db': open_3s_db,
            'silence_pct': silence_pct,
            'dyn_range_db': dyn_range_db,
            'first_speech_sec': first_speech_sec,
            'total_chars': total_chars if cues else None,
            'chars_per_min': chars_per_min,
            'eff_speech_cov_pct': eff_speech_cov_pct,
        },
        'warnings': warnings,
        'pass_qc': not warnings,
        'caveats': [
            'scdet=12 may undercount dark low-contrast cuts; verify visually on dark scenes.',
            'eff_speech_cov_pct caps Whisper VAD mega-segments at min(seg_dur, chars/3.0+0.5) to prevent music/reverb inflation.',
        ],
    }


# Overlay recipes that are themselves a shot-to-shot transition when they straddle a cut.
_TRANSITION_RECIPES = frozenset({
    'whip_transition', 'wipe_transition', 'velocity_cut',
    'match_cut_mask_wipe', 'progressive_split_reveal',
})
# Short accents that sit on a cut without connecting the two shots.
_ACCENT_RECIPES = frozenset({'beat_flash', 'impact_punch'})
_OUT_MOTION_PREFIXES = ('whip_out', 'zoom_in_launch', 'zoom_out_launch', 'tilt_launch')
_IN_MOTION_PREFIXES = ('whip_in', 'zoom_snap', 'tilt_snap')
_OPPOSING_MOTION_PAIRS = frozenset({
    ('whip_out_right', 'whip_in_left'),
    ('whip_out_left', 'whip_in_right'),
    ('whip_out_up', 'whip_in_down'),
    ('whip_out_down', 'whip_in_up'),
    ('zoom_in_launch', 'zoom_snap_out'),
    ('zoom_out_launch', 'zoom_snap_in'),
    ('tilt_launch_cw', 'tilt_snap_ccw'),
    ('tilt_launch_ccw', 'tilt_snap_cw'),
})
CONNECTION_MIN_CUTS = 6
HARD_CUT_RATIO_ALERT = 0.8
JARRING_CUT_JUMP = 80.0  # mean 0-255 grey difference on the cut frame (motion_qc.cut_continuity[].cut_jump)


def _motion_preset(clip, side):
    cm = clip.get('camera_motion')
    if not isinstance(cm, dict):
        return 'none'
    p = str(cm.get(f'{side}_preset') or 'none')
    single = str(cm.get('preset') or 'none')
    prefixes = _OUT_MOTION_PREFIXES if side == 'out' else _IN_MOTION_PREFIXES
    if p == 'none' and single.startswith(prefixes):
        p = single
    return p


def _shader_transition_preset(clip):
    raw_path = str(clip.get('path') or '').strip()
    if not raw_path:
        return None
    clip_path = Path(raw_path)
    report_path = clip_path.parent / 'shader-fx-report.json'
    if not report_path.is_file():
        return None
    try:
        data = json.loads(report_path.read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    if data.get('operation') != 'shader-fx' or data.get('mode') != 'transition':
        return None
    out_name = Path(str(data.get('output') or '')).name
    if out_name != clip_path.name:
        return None
    return str(data.get('preset') or 'shader_transition')


def _analyze_connection_qc(plan, v1_clips, cut_continuity=None, ai_residue_qc=None):
    """How each main-track cut is connected, as far as the plan shows: transitions, shader-fx bridges,
    camera_motion hand-offs, transition overlays, and elements (other-track clips / overlays) that carry across the cut.
    Counts the means; does not judge whether a connection looks good."""
    cuts = [round(float(c['start']), 3) for c in v1_clips[1:]]
    spans = [float(c['start']) + float(c['duration']) for c in plan.get('clips', [])]
    spans += [float(o['start']) + float(o['duration']) for o in plan.get('overlays', [])]
    timeline = max([0.1] + spans)
    kinds = {t: set() for t in cuts}

    bridge_presets = [_shader_transition_preset(clip) for clip in v1_clips]
    shader_bridges = []
    shader_seam_mismatches = []
    for i, (clip, preset) in enumerate(zip(v1_clips, bridge_presets)):
        if not preset:
            continue
        shader_bridges.append(preset)
        t_in = round(float(clip['start']), 3)
        t_out = round(float(clip['start']) + float(clip['duration']), 3)
        if t_in in kinds:
            kinds[t_in].add('shader_transition')
        if t_out in kinds:
            kinds[t_out].add('shader_transition')
        neighbors = []
        if i > 0 and not bridge_presets[i - 1]:
            neighbors.append((v1_clips[i - 1], t_in))
        if i + 1 < len(v1_clips) and not bridge_presets[i + 1]:
            neighbors.append((v1_clips[i + 1], t_out))
        for nb, boundary_t in neighbors:
            bad_fields = [k for k in ('camera_motion', 'grading') if nb.get(k)]
            if bad_fields:
                shader_seam_mismatches.append({
                    'time': boundary_t,
                    'preset': preset,
                    'neighbor_fields': bad_fields,
                })

    for i, clip in enumerate(v1_clips):
        tr = clip.get('transition')
        if not tr:
            continue
        edge = tr.get('edge') if isinstance(tr, dict) else None
        edge = edge or ('in' if i > 0 else 'out')
        t = round(float(clip['start']) + (float(clip['duration']) if edge == 'out' else 0.0), 3)
        if t in kinds:
            kinds[t].add('transition')
    motion_direction_clashes = []
    for prev, cur in zip(v1_clips, v1_clips[1:]):
        t = round(float(cur['start']), 3)
        prev_out = _motion_preset(prev, 'out')
        cur_in = _motion_preset(cur, 'in')
        if prev_out != 'none' or cur_in.startswith(_IN_MOTION_PREFIXES):
            kinds[t].add('motion_handoff')
        if (prev_out, cur_in) in _OPPOSING_MOTION_PAIRS:
            motion_direction_clashes.append({'time': t, 'prev_out': prev_out, 'cur_in': cur_in})

    elements = []
    for c in plan.get('clips', []):
        if c.get('track', 'video') != main_track(plan):
            elements.append(('clip', str(c.get('track', '')), float(c['start']), float(c['duration']), ''))
    for o in plan.get('overlays', []):
        recipe = str(o.get('recipe') or '')
        elements.append(('overlay', recipe or str(o.get('track') or 'overlay'), float(o['start']), float(o['duration']), recipe))
    carried, persistent = [], []
    for kind, label, start, dur, recipe in elements:
        end = start + dur
        if recipe in _TRANSITION_RECIPES or recipe in _ACCENT_RECIPES:
            tag = 'overlay_transition' if recipe in _TRANSITION_RECIPES else 'accent'
            for t in cuts:
                if start - 0.05 <= t <= end + 0.05:
                    kinds[t].add(tag)
            continue
        crossed = [t for t in cuts if start <= t - 0.06 and end >= t + 0.06]
        if not crossed:
            continue
        if dur >= 0.8 * timeline:
            persistent.append({'kind': kind, 'label': label, 'start': round(start, 3), 'duration': round(dur, 3)})
            continue
        carried.append({'kind': kind, 'label': label, 'start': round(start, 3), 'duration': round(dur, 3),
                        'cuts_crossed': len(crossed)})
        for t in crossed:
            kinds[t].add('carried_element')

    connecting = {'transition', 'motion_handoff', 'overlay_transition', 'carried_element', 'shader_transition'}
    per_cut = [{'time': t, 'means': sorted(kinds[t]), 'hard': not (kinds[t] & connecting)} for t in cuts]
    hard = [c for c in per_cut if c['hard']]
    jumps = {}
    for c in cut_continuity or []:
        jumps[round(float(c['time']), 3)] = float(c['cut_jump'])
    jarring = [{'time': c['time'], 'cut_jump': round(jumps[c['time']], 3)} for c in hard
               if c['time'] in jumps and jumps[c['time']] >= JARRING_CUT_JUMP]
    ratio = round(len(hard) / len(cuts), 3) if cuts else 0.0
    means_count = defaultdict(int)
    for c in per_cut:
        for m in c['means']:
            means_count[m] += 1

    warnings = []
    if len(cuts) >= CONNECTION_MIN_CUTS and ratio >= HARD_CUT_RATIO_ALERT:
        warnings.append(f'{len(hard)}/{len(cuts)} main-track cuts ({ratio:.0%}) are plain hard cuts with no transition, '
                        'motion hand-off or element carried across; every hard cut needs a written reason in the connection table.')
    if len(cuts) >= CONNECTION_MIN_CUTS and not carried and not shader_bridges:
        warnings.append('No element (other-track clip or overlay) carries across any cut; every cut replaces the whole picture.')
    if shader_seam_mismatches:
        times = ', '.join(f"{m['time']:.2f}s({m['preset']})" for m in shader_seam_mismatches[:6])
        warnings.append(
            f'{len(shader_seam_mismatches)} shader-fx transition seam(s) neighbor a clip with post-bake '
            f'camera_motion/grading at {times}; pre-bake unified grade and motion before slicing transition handles '
            'to prevent seam pops.'
        )
    if jarring:
        times = ', '.join(f"{j['time']:.2f}s({j['cut_jump']:.0f})" for j in jarring[:6])
        warnings.append(f'{len(jarring)} hard cut(s) with a large picture jump (cut_jump >= {JARRING_CUT_JUMP:.0f}) at {times}; '
                        'design a connection there or state why the jump is intended.')
    if motion_direction_clashes:
        clashes = ', '.join(f"{c['time']:.2f}s({c['prev_out']}->{c['cur_in']})" for c in motion_direction_clashes[:6])
        warnings.append(
            f'{len(motion_direction_clashes)} opposing camera_motion hand-off(s) detected at {clashes}; '
            'match exit and entry momentum direction across cuts.'
        )
    export_observed_cuts = revision_review.analyze_export_observed_cuts(
        plan, v1_clips, per_cut, ai_residue_qc,
    )
    warnings.extend(export_observed_cuts.get('warnings') or [])
    return {
        'cuts': len(cuts),
        'hard_cuts': len(hard),
        'hard_cut_ratio': ratio,
        'connected_by': dict(sorted(means_count.items())),
        'carried_elements': carried,
        'persistent_frame_elements': persistent,
        'shader_transition_clips': len(shader_bridges),
        'shader_seam_mismatches': shader_seam_mismatches,
        'motion_direction_clashes': motion_direction_clashes,
        'matting_clips': sum(1 for c in plan.get('clips', []) if c.get('matting_cache')),
        'jarring_hard_cuts': jarring,
        'jarring_cut_jump_threshold': JARRING_CUT_JUMP,
        'export_observed_cuts': export_observed_cuts,
        'per_cut': per_cut,
        'warnings': warnings,
        'note': ('Counts connection means readable from the plan (transition, shader-fx transition bridges, camera_motion hand-off, '
                 'transition overlays, elements crossing a cut); it does not judge whether they look good. A hard cut with a stated '
                 'reason is fine. beat_flash/impact_punch accents do not count as connections; whole-film frames (HUD, background grid) '
                 'are listed in persistent_frame_elements and do not count either.'),
    }


def _sample_export_times(v1_clips, total_dur, sheet_frames):
    dur = max(0.05, float(total_dur))

    def _clip_mid_sample(clip):
        st = float(clip['start'])
        cd = max(0.0, float(clip['duration']))
        # Sample ~45% into each clip so AI i2v motion deformation & active overlays show instead of static start holds.
        offset = min(max(0.05, cd * 0.45), max(0.05, cd - 0.08)) if cd >= 0.2 else cd * 0.5
        return min(max(0.0, round(st + offset, 3)), max(0.0, dur - 0.04))

    raw_times = [_clip_mid_sample(c) for c in v1_clips]
    if len(raw_times) < sheet_frames:
        need = sheet_frames - len(raw_times)
        step = dur / float(need + 1)
        for i in range(1, need + 1):
            raw_times.append(round(min(max(0.0, dur - 0.04), i * step), 3))
    picked = []
    for ts in sorted(raw_times):
        if not picked or abs(ts - picked[-1]) >= 0.03:
            picked.append(ts)
    if len(picked) > sheet_frames:
        idxs = [round(i * (len(picked) - 1) / (sheet_frames - 1)) for i in range(sheet_frames)]
        picked = [picked[i] for i in dict.fromkeys(idxs)]
    return picked or [0.0]


def _strict_decode(path):
    try:
        core.run(
            [core.tool('ffmpeg'), '-hide_banner', '-v', 'error', '-xerror', '-nostdin', '-i', str(path), '-f', 'null', '-'],
            timeout=300,
        )
        return 'passed', None
    except (ValueError, subprocess.SubprocessError, OSError) as exc:
        return 'failed', str(exc)


def _check_source_overlaps(plan, probes, overlap_tol):
    v1_clips = sorted(
        (c for c in plan.get('clips', []) if c.get('track', 'video') == main_track(plan)),
        key=lambda c: float(c['start']),
    )
    used = defaultdict(list)
    overlaps = []
    for clip in v1_clips:
        p = str(Path(clip['path']).resolve())
        info = probes.get(clip['path']) or probes.get(p) or {}
        if info.get('kind') == 'image':
            continue
        s_in = float(clip.get('source_in', 0.0))
        spd = float(clip.get('speed', 1.0))
        s_out = s_in + float(clip['duration']) * spd
        for prev_in, prev_out, prev_start in used[p]:
            if max(s_in, prev_in) < min(s_out, prev_out) - overlap_tol:
                overlaps.append({
                    'path': p,
                    'name': Path(p).name,
                    'first': {'timeline_start': round(prev_start, 6), 'source_in': round(prev_in, 6), 'source_out': round(prev_out, 6)},
                    'second': {'timeline_start': round(float(clip['start']), 6), 'source_in': round(s_in, 6), 'source_out': round(s_out, 6)},
                })
        used[p].append((s_in, s_out, float(clip['start'])))
    return v1_clips, overlaps


def _check_duplicate_source_files(plan, probes):
    """Identify source video files reused across multiple main-track clips (advisory)."""
    v1_clips = sorted(
        (c for c in plan.get('clips', []) if c.get('track', 'video') == main_track(plan)),
        key=lambda c: float(c['start']),
    )
    grouped = defaultdict(list)
    for clip in v1_clips:
        p = str(Path(clip['path']).resolve())
        info = probes.get(clip['path']) or probes.get(p) or {}
        if info.get('kind') == 'image':
            continue
        s_in = float(clip.get('source_in', 0.0))
        spd = float(clip.get('speed', 1.0))
        s_out = s_in + float(clip['duration']) * spd
        grouped[p].append((float(clip['start']), s_in, s_out))

    duplicates = []
    for p, entries in grouped.items():
        if len(entries) >= 2:
            duplicates.append({
                'path': p,
                'name': Path(p).name,
                'count': len(entries),
                'timeline_starts': [round(e[0], 4) for e in entries],
                'source_intervals': [[round(e[1], 4), round(e[2], 4)] for e in entries],
            })
    return duplicates


def _filter_intentional_overlay_residue(ai_residue_qc, plan):
    """Move expected beat_flash / progressive_split_reveal findings out of AI defect alerts."""
    if not isinstance(ai_residue_qc, dict):
        return ai_residue_qc
    filtered = list(ai_residue_qc.get('filtered_intentional_overlays') or [])
    flash_windows = []
    split_windows = []
    for ov in plan.get('overlays') or []:
        if not isinstance(ov, dict) or 'start' not in ov or 'duration' not in ov:
            continue
        st = float(ov['start'])
        dur = max(0.0, float(ov['duration']))
        w0, w1 = st - 0.15, st + dur + 0.15
        recipe = str(ov.get('recipe') or '')
        kind = str(ov.get('kind') or '')
        oid = str(ov.get('id') or '')
        if recipe == 'beat_flash' or kind == 'beat_flash' or oid.startswith('auto:flash') or 'flash' in recipe.lower():
            flash_windows.append((w0, w1, oid or recipe or 'beat_flash', recipe or kind or 'beat_flash'))
        if recipe == 'progressive_split_reveal' or 'split' in recipe.lower():
            split_windows.append((w0, w1, oid or recipe or 'progressive_split_reveal', recipe or 'progressive_split_reveal'))

    def _match(t_s, windows):
        for w0, w1, oid, rec in windows:
            if w0 <= t_s <= w1:
                return oid, rec
        return None

    kept_residue = []
    for item in ai_residue_qc.get('residue_frames') or []:
        hit = _match(float(item.get('time_s', -1.0)), flash_windows)
        if hit:
            filtered.append({**item, 'category': 'residue_frames', 'overlay_id': hit[0], 'overlay_recipe': hit[1]})
        else:
            kept_residue.append(item)
    ai_residue_qc['residue_frames'] = kept_residue

    kept_half = []
    for item in ai_residue_qc.get('half_black_frames') or []:
        hit = _match(float(item.get('time_s', -1.0)), split_windows)
        if hit:
            filtered.append({**item, 'category': 'half_black_frames', 'overlay_id': hit[0], 'overlay_recipe': hit[1]})
        else:
            kept_half.append(item)
    ai_residue_qc['half_black_frames'] = kept_half
    ai_residue_qc['filtered_intentional_overlays'] = filtered
    return ai_residue_qc


def _check_rhythm_alignment(plan, v1_clips, beats_arg):
    import music_structure

    grid = music_structure.load_rhythm_grid(beats_arg)
    src_path = Path(grid['source_path']).resolve()
    audio_list = plan.get('audio') or []
    matched_audio = next(
        (a for a in audio_list if Path(a['path']).resolve() == src_path),
        audio_list[0] if audio_list else None,
    )
    if matched_audio is not None:
        a_start = float(matched_audio.get('start', 0.0))
        a_in = float(matched_audio.get('source_in', 0.0))
        a_spd = float(matched_audio.get('speed', 1.0))
        music_matched = Path(matched_audio['path']).resolve() == src_path
    else:
        a_start, a_in, a_spd, music_matched = 0.0, 0.0, 1.0, False

    raw_pts = set()
    for t in grid.get('beats', []):
        raw_pts.add(float(t))
    for t in grid.get('downbeats', []):
        raw_pts.add(float(t))
    for dp in grid.get('drop_points', []):
        if isinstance(dp, dict) and 'time' in dp:
            raw_pts.add(float(dp['time']))

    s0 = float(grid.get('start_seconds', 0.0))
    targets = sorted({
        round(a_start + (s0 + t - a_in) / max(1e-6, a_spd), 6)
        for t in raw_pts
        if a_start + (s0 + t - a_in) / max(1e-6, a_spd) >= -1e-6
    })
    if not targets:
        raise ValueError(f'No timeline rhythm targets could be mapped from: {beats_arg}')

    fps = float(plan['canvas']['fps'])
    frame_tol_ms = 1000.0 / max(1.0, fps) + 0.5
    cut_deltas = []
    for clip in v1_clips[1:]:
        st = float(clip['start'])
        nearest = min(targets, key=lambda t: abs(t - st))
        delta_ms = round(abs(st - nearest) * 1000.0, 2)
        cut_deltas.append({
            'cut_time': round(st, 6),
            'clip': Path(clip['path']).name,
            'nearest_target': nearest,
            'delta_ms': delta_ms,
        })
    deltas_only = [d['delta_ms'] for d in cut_deltas]
    return {
        'beats_kind': grid['kind'],
        'music_source_matched': music_matched,
        'target_count': len(targets),
        'v1_cuts_checked': len(cut_deltas),
        'frame_tolerance_ms': round(frame_tol_ms, 2),
        'median_delta_ms': round(statistics.median(deltas_only), 2) if deltas_only else 0.0,
        'max_delta_ms': round(max(deltas_only), 2) if deltas_only else 0.0,
        'within_frame_count': sum(1 for d in deltas_only if d <= frame_tol_ms),
        'cuts': cut_deltas,
    }


def _inspect_sampled_frames(export_path, v1_clips, total_dur, sheet_frames, tmp_dir):
    picked = _sample_export_times(v1_clips, total_dur, sheet_frames)
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir, ignore_errors=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg = core.tool('ffmpeg')
    metrics = []
    try:
        for idx, ts in enumerate(picked):
            png = tmp_dir / f'f_{idx:03d}.png'
            pre = max(0.0, ts - 1.0)
            post = ts - pre
            core.run(
                [ffmpeg, '-hide_banner', '-v', 'error', '-y', '-ss', f'{pre:.6f}', '-i', str(export_path),
                 '-ss', f'{post:.6f}', '-frames:v', '1', str(png)],
                timeout=60,
            )
            with Image.open(png) as raw_im:
                metrics.append(_analyze_visual_frame(raw_im.convert('RGB'), ts))
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    return picked, metrics


def _build_contact_sheet(export_path, v1_clips, total_dur, sheet_frames, out_path, metrics_out=None):
    picked = _sample_export_times(v1_clips, total_dur, sheet_frames)

    info = core.probe(export_path)
    src_w = max(1, int(info.get('width') or 1920))
    src_h = max(1, int(info.get('height') or 1080))
    cols = min(4, len(picked))
    rows = (len(picked) + cols - 1) // cols
    tile_w = 400
    tile_h = max(90, round(tile_w * src_h / float(src_w)))
    header_h, pad = 24, 6
    canvas = Image.new(
        'RGB',
        (cols * (tile_w + pad) + pad, rows * (tile_h + header_h + pad) + pad),
        (16, 18, 24),
    )
    draw = ImageDraw.Draw(canvas)
    mono_font = runtime_paths.discover_mono_font_file()
    try:
        font = ImageFont.truetype(str(mono_font), 13) if mono_font else ImageFont.load_default()
    except Exception:
        font = ImageFont.load_default()

    tmp_dir = out_path.parent / '_tmp_audit_frames'
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir, ignore_errors=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    try:
        ffmpeg = core.tool('ffmpeg')
        for idx, ts in enumerate(picked):
            png = tmp_dir / f'f_{idx:03d}.png'
            pre = max(0.0, ts - 1.0)
            post = ts - pre
            core.run(
                [ffmpeg, '-hide_banner', '-v', 'error', '-y', '-ss', f'{pre:.6f}', '-i', str(export_path),
                 '-ss', f'{post:.6f}', '-frames:v', '1', str(png)],
                timeout=60,
            )
            with Image.open(png) as raw_im:
                rgb_im = raw_im.convert('RGB')
                if metrics_out is not None:
                    metrics_out.append(_analyze_visual_frame(rgb_im, ts))
                im = rgb_im.resize((tile_w, tile_h), Image.Resampling.LANCZOS)
            r, c = divmod(idx, cols)
            x0 = pad + c * (tile_w + pad)
            y0 = pad + r * (tile_h + header_h + pad)
            canvas.paste(im, (x0, y0 + header_h))
            draw.rectangle([x0, y0 + header_h, x0 + tile_w - 1, y0 + header_h + tile_h - 1], outline=(65, 76, 96))
            draw.rectangle([x0, y0, x0 + tile_w - 1, y0 + header_h - 2], fill=(28, 32, 42))
            draw.text((x0 + 6, y0 + 4), f't={ts:.3f}s (#{idx + 1})', fill=(240, 245, 255), font=font)
        canvas.save(out_path, quality=90)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    return {'path': str(out_path), 'frames': len(picked), 'times': [round(t, 3) for t in picked]}


def _build_cut_boundaries_check(export_path, v1_clips, total_dur, out_dir):
    """Extract prev-tail vs next-head pairs across V1 cuts, detect night/day or color shocks, and save cut_boundaries.jpg."""
    raw_cuts = []
    seen = set()
    for clip in (v1_clips or [])[1:]:
        ct = round(float(clip.get('start', 0.0)), 4)
        if 0.12 <= ct <= max(0.12, float(total_dur) - 0.12) and ct not in seen:
            seen.add(ct)
            raw_cuts.append(ct)
    cut_times = sorted(raw_cuts)[:16]
    if not cut_times:
        return None

    info = core.probe(export_path)
    src_w = max(1, int(info.get('width') or 1920))
    src_h = max(1, int(info.get('height') or 1080))
    tile_w = 340
    tile_h = max(90, round(tile_w * src_h / float(src_w)))
    header_h, pad = 24, 6
    canvas = Image.new(
        'RGB',
        (2 * (tile_w + pad) + pad, len(cut_times) * (tile_h + header_h + pad) + pad),
        (16, 18, 24),
    )
    draw = ImageDraw.Draw(canvas)
    mono_font = runtime_paths.discover_mono_font_file()
    try:
        font = ImageFont.truetype(str(mono_font), 12) if mono_font else ImageFont.load_default()
    except Exception:
        font = ImageFont.load_default()

    ffmpeg = core.tool('ffmpeg')
    tmp_dir = out_dir / '_tmp_cut_boundaries'
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir, ignore_errors=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    pairs, shocks = [], []
    out_path = out_dir / 'cut_boundaries.jpg'
    try:
        for r_idx, ct in enumerate(cut_times):
            ta = max(0.0, round(ct - 0.12, 3))
            tb = min(max(0.0, float(total_dur) - 0.04), round(ct + 0.12, 3))
            feats = []
            imgs = []
            for side_idx, ts in enumerate((ta, tb)):
                png = tmp_dir / f'b_{r_idx}_{side_idx}.png'
                pre = max(0.0, ts - 1.0)
                post = ts - pre
                core.run(
                    [ffmpeg, '-hide_banner', '-v', 'error', '-y', '-ss', f'{pre:.6f}', '-i', str(export_path),
                     '-ss', f'{post:.6f}', '-frames:v', '1', str(png)],
                    timeout=60,
                )
                with Image.open(png) as raw_im:
                    rgb_im = raw_im.convert('RGB')
                    feats.append(_analyze_visual_frame(rgb_im, ts))
                    imgs.append(rgb_im.resize((tile_w, tile_h), Image.Resampling.LANCZOS))
            la, aa, ba = feats[0]['oklab_mean']
            lb, ab, bb = feats[1]['oklab_mean']
            dl = abs(la - lb)
            db = abs(ba - bb)
            de = ((la - lb) ** 2 + (aa - ab) ** 2 + (ba - bb) ** 2) ** 0.5
            shock = bool(de >= 0.28 or (dl >= 0.20 and db >= 0.06))
            pair = {
                'cut_time': round(ct, 3),
                'tail_time': ta,
                'head_time': tb,
                'delta_oklab_l': round(dl, 4),
                'delta_oklab_b': round(db, 4),
                'delta_oklab': round(de, 4),
                'shock': shock,
            }
            pairs.append(pair)
            if shock:
                shocks.append(pair)

            y0 = pad + r_idx * (tile_h + header_h + pad)
            border = (244, 63, 94) if shock else (65, 76, 96)
            labels = (
                f'cut#{r_idx + 1} TAIL {ta:.2f}s (L={la:.2f},b={ba:+.2f})',
                f'HEAD {tb:.2f}s (dL={dl:.2f},dE={de:.2f}{" !SHOCK" if shock else ""})',
            )
            for c_idx, (im, lbl) in enumerate(zip(imgs, labels)):
                x0 = pad + c_idx * (tile_w + pad)
                canvas.paste(im, (x0, y0 + header_h))
                draw.rectangle([x0, y0 + header_h, x0 + tile_w - 1, y0 + header_h + tile_h - 1], outline=border)
                draw.rectangle([x0, y0, x0 + tile_w - 1, y0 + header_h - 2], fill=(56, 20, 30) if shock else (28, 32, 42))
                draw.text((x0 + 6, y0 + 5), lbl, fill=(240, 245, 255), font=font)
        canvas.save(out_path, quality=90)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    return {'path': str(out_path), 'pairs': pairs, 'shocks': shocks}


def _analyze_motion_qc(export_path, v1_clips, total_dur, sample_fps=DEFAULT_REVIEW_FPS):
    """Sample grayscale energy at review_fps (default 12fps) to flag frozen spans and cut momentum."""
    sample_fps = float(sample_fps or DEFAULT_REVIEW_FPS)
    dt = 1.0 / sample_fps
    min_frozen_frames = max(2, int(round(0.8 * sample_fps)))
    ffmpeg = core.tool('ffmpeg')
    cmd = [
        ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin',
        '-i', str(export_path),
        '-vf', f'fps={sample_fps:g},scale=160:90,format=gray',
        '-f', 'rawvideo', '-pix_fmt', 'gray', '-',
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        timeout=180,
        check=True,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )
    frame_bytes = 160 * 90
    raw = proc.stdout or b''
    n_frames = len(raw) // frame_bytes
    if n_frames < 2:
        return {
            'sample_fps': round(sample_fps, 3),
            'sampled_frames': int(n_frames),
            'mean_motion_energy': 0.0,
            'p90_motion_energy': 0.0,
            'dynamic_ratio': 0.0,
            'frozen_segments': [],
            'cut_continuity': [],
            'advisory_notes': [],
        }

    frames = np.frombuffer(raw[:n_frames * frame_bytes], dtype=np.uint8).reshape(n_frames, 90, 160)
    diffs = np.mean(np.abs(frames[1:].astype(np.float32) - frames[:-1].astype(np.float32)), axis=(1, 2))
    static_eps = 0.45

    dur = max(0.1, float(total_dur))
    # Detect unexpected mid-video / mid-transition black flash frames (excludes head fade-in & tail fade-out)
    frame_luma = np.mean(frames, axis=(1, 2))
    mid_lo = 0.60
    mid_hi = max(mid_lo, dur - 1.50)
    mid_black_flashes = []
    b_start = None
    b_min = 255.0
    for idx in range(n_frames):
        t_s = idx * dt
        lv = float(frame_luma[idx])
        is_mid_black = (mid_lo <= t_s <= mid_hi) and (lv < 8.0)
        if is_mid_black:
            if b_start is None:
                b_start = idx
                b_min = lv
            else:
                b_min = min(b_min, lv)
        elif b_start is not None:
            ts0, ts1 = b_start * dt, (idx - 1) * dt
            mid_black_flashes.append({
                'start': round(ts0, 3),
                'end': round(ts1, 3),
                'min_luma': round(b_min, 2),
                'near_cut': any(abs(ts0 - float(c['start'])) <= 0.45 or abs(ts1 - float(c['start'])) <= 0.45 for c in v1_clips[1:]),
            })
            b_start = None
    if b_start is not None:
        ts0, ts1 = b_start * dt, (n_frames - 1) * dt
        mid_black_flashes.append({
            'start': round(ts0, 3),
            'end': round(ts1, 3),
            'min_luma': round(b_min, 2),
            'near_cut': any(abs(ts0 - float(c['start'])) <= 0.45 or abs(ts1 - float(c['start'])) <= 0.45 for c in v1_clips[1:]),
        })

    frozen = []
    run_start = None
    for idx, val in enumerate(diffs):
        if float(val) < static_eps:
            if run_start is None:
                run_start = idx
        elif run_start is not None:
            length = idx - run_start
            if length >= min_frozen_frames:
                frozen.append({
                    'start': round(run_start * dt, 2),
                    'end': round((idx + 1) * dt, 2),
                    'duration': round(length * dt, 2),
                    'mean_diff': round(float(np.mean(diffs[run_start:idx])), 3),
                })
            run_start = None
    if run_start is not None:
        length = len(diffs) - run_start
        if length >= min_frozen_frames:
            frozen.append({
                'start': round(run_start * dt, 2),
                'end': round((len(diffs) + 1) * dt, 2),
                'duration': round(length * dt, 2),
                'mean_diff': round(float(np.mean(diffs[run_start:])), 3),
            })

    win = max(2, int(round(0.25 * sample_fps)))
    cut_continuity = []
    for clip in v1_clips[1:]:
        t_cut = float(clip['start'])
        if not (0.2 <= t_cut <= max(0.2, dur - 0.25)):
            continue
        c_idx = int(round(t_cut * sample_fps))
        pre_sl = diffs[max(0, c_idx - win):max(0, c_idx - 1)]
        post_sl = diffs[min(len(diffs), c_idx + 1):min(len(diffs), c_idx + win)]
        pre_e = round(float(np.mean(pre_sl)), 3) if pre_sl.size else 0.0
        post_e = round(float(np.mean(post_sl)), 3) if post_sl.size else 0.0
        jump_e = round(float(diffs[min(len(diffs) - 1, max(0, c_idx - 1))]), 3)
        if pre_e < static_eps and post_e < static_eps:
            flag = 'stagnant'
        elif abs(pre_e - post_e) > 2.5 and min(pre_e, post_e) < static_eps:
            flag = 'dead_stop'
        else:
            flag = 'ok'
        cut_continuity.append({
            'time': round(t_cut, 3),
            'pre_energy': pre_e,
            'post_energy': post_e,
            'cut_jump': jump_e,
            'flag': flag,
        })

    notes = []
    if frozen:
        notes.append(f'{len(frozen)}_frozen_segment_over_0_8s')
    if mid_black_flashes:
        notes.append(f'{len(mid_black_flashes)}_mid_black_flash_detected')
    if any(c['flag'] != 'ok' for c in cut_continuity):
        notes.append('low_motion_continuity_around_cuts')

    return {
        'sample_fps': round(sample_fps, 3),
        'sampled_frames': int(n_frames),
        'mean_motion_energy': round(float(np.mean(diffs)), 3),
        'p90_motion_energy': round(float(np.percentile(diffs, 90)), 3),
        'dynamic_ratio': round(float(np.mean(diffs >= static_eps)), 4),
        'frozen_segments': frozen,
        'mid_black_flashes': mid_black_flashes,
        'cut_continuity': cut_continuity,
        'advisory_notes': notes,
    }


def _read_exact_bytes(stream, size):
    buf = bytearray()
    while len(buf) < size:
        chunk = stream.read(size - len(buf))
        if not chunk:
            break
        buf.extend(chunk)
    return bytes(buf)


def _build_per_second_review_sheets(export_path, total_dur, out_dir, review_fps=DEFAULT_REVIEW_FPS):
    """Stream video at review_fps (default 12fps) and emit one 4x3 contact sheet JPEG per second."""
    review_fps = float(review_fps or DEFAULT_REVIEW_FPS)
    frames_per_sheet = max(1, int(round(review_fps)))
    cols = 4
    rows = max(1, math.ceil(frames_per_sheet / cols))

    info = core.probe(export_path)
    src_w = max(1, int(info.get('width') or 1920))
    src_h = max(1, int(info.get('height') or 1080))
    if src_w >= src_h:
        tile_w = 320
        tile_h = max(90, (round(tile_w * src_h / float(src_w)) // 2) * 2)
    else:
        tile_w = 240
        tile_h = max(120, min(432, (round(tile_w * src_h / float(src_w)) // 2) * 2))

    sheets_dir = out_dir / 'review_sheets'
    sheets_dir.mkdir(parents=True, exist_ok=True)
    banner_h, header_h, pad = 28, 22, 6
    canvas_w = cols * (tile_w + pad) + pad
    canvas_h = banner_h + rows * (tile_h + header_h + pad) + pad

    mono_font = runtime_paths.discover_mono_font_file()
    try:
        pil_font = ImageFont.truetype(str(mono_font), 13) if mono_font else ImageFont.load_default()
        banner_font = ImageFont.truetype(str(mono_font), 14) if mono_font else pil_font
    except Exception:
        pil_font = ImageFont.load_default()
        banner_font = pil_font

    ffmpeg = core.tool('ffmpeg')
    cmd = [
        ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin',
        '-i', str(export_path),
        '-vf', f'fps={review_fps:g},scale={tile_w}:{tile_h}:force_original_aspect_ratio=decrease,pad={tile_w}:{tile_h}:(ow-iw)/2:(oh-ih)/2',
        '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-',
    ]
    frame_bytes = tile_w * tile_h * 3
    sheets = []
    total_frames = 0

    def _flush_sheet(sec_idx, batch):
        sheet_path = sheets_dir / f'sec_{sec_idx:03d}.jpg'
        canvas = Image.new('RGB', (canvas_w, canvas_h), (16, 18, 24))
        draw = ImageDraw.Draw(canvas)
        start_s = batch[0][0]
        end_s = batch[-1][0]
        draw.rectangle([0, 0, canvas_w, banner_h], fill=(24, 29, 39))
        draw.text(
            (pad, 6),
            f'sec {sec_idx:03d} | {start_s:.3f}s - {end_s:.3f}s | {review_fps:g}fps (1s/{len(batch)}f)',
            fill=(235, 242, 255), font=banner_font,
        )
        for k, (ts, im) in enumerate(batch):
            r, c = divmod(k, cols)
            x0 = pad + c * (tile_w + pad)
            y0 = banner_h + pad + r * (tile_h + header_h + pad)
            canvas.paste(im, (x0, y0 + header_h))
            draw.rectangle([x0, y0 + header_h, x0 + tile_w - 1, y0 + header_h + tile_h - 1], outline=(65, 76, 96))
            draw.rectangle([x0, y0, x0 + tile_w - 1, y0 + header_h - 2], fill=(28, 32, 42))
            draw.text((x0 + 6, y0 + 4), f'{ts:.3f}s #{k + 1}/{frames_per_sheet}', fill=(240, 245, 255), font=pil_font)
        canvas.save(sheet_path, quality=88)
        sheets.append({
            'second': sec_idx,
            'start_s': round(start_s, 3),
            'end_s': round(end_s, 3),
            'frames': len(batch),
            'path': str(sheet_path),
        })

    with tempfile.TemporaryFile(mode='w+b') as err_log:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=err_log,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
        batch = []
        sec_idx = 0
        try:
            while True:
                raw_frame = _read_exact_bytes(proc.stdout, frame_bytes)
                if len(raw_frame) < frame_bytes:
                    break
                ts = total_frames / review_fps
                im = Image.frombytes('RGB', (tile_w, tile_h), raw_frame)
                batch.append((ts, im))
                total_frames += 1
                if len(batch) >= frames_per_sheet:
                    _flush_sheet(sec_idx, batch)
                    sec_idx += 1
                    batch = []
            if batch:
                _flush_sheet(sec_idx, batch)
            if proc.stdout:
                proc.stdout.close()
            rc = proc.wait(timeout=180)
        except Exception:
            proc.kill()
            proc.wait()
            raise
        if rc != 0:
            err_log.seek(0)
            err_text = err_log.read().decode('utf-8', errors='replace').strip()
            raise RuntimeError(f'review_sheets extraction failed (exit {rc}): {err_text}')

    return {
        'dir': str(sheets_dir),
        'fps': round(review_fps, 3),
        'seconds_per_sheet': 1.0,
        'frames_per_sheet': frames_per_sheet,
        'grid': f'{cols}x{rows}',
        'tile_size': [tile_w, tile_h],
        'duration_s': round(float(total_dur or 0.0), 3),
        'sheet_count': len(sheets),
        'total_frames': total_frames,
        'sheets': sheets,
    }


def _build_motion_review_artifacts(export_path, v1_clips, total_dur, out_dir, has_audio, review_fps=DEFAULT_REVIEW_FPS, review_sheets=None):
    """Render compact 360p/12fps motion_review.mp4 with timestamp HUD plus cut_strips.jpg burst sheet."""
    review_fps = float(review_fps or DEFAULT_REVIEW_FPS)
    ffmpeg = core.tool('ffmpeg')
    review_mp4 = out_dir / 'motion_review.mp4'

    vf_parts = [f'fps={review_fps:g}', 'scale=640:360:force_original_aspect_ratio=decrease', 'pad=640:360:(ow-iw)/2:(oh-ih)/2']
    font_file = runtime_paths.discover_mono_font_file()
    if font_file is None or not Path(font_file).is_file():
        font_file = runtime_paths.discover_cjk_font_file()
    if font_file is not None and Path(font_file).is_file():
        font_esc = str(Path(font_file).resolve()).replace('\\', '/').replace(':', '\\:')
        vf_parts.append(
            f"drawtext=fontfile='{font_esc}':text='%{{pts\\:hms}}':x=14:y=14:"
            f"fontsize=18:fontcolor=white:box=1:boxcolor=black@0.65:boxborderw=5"
        )

    cmd = [
        ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
        '-i', str(export_path),
        '-vf', ','.join(vf_parts),
        '-c:v', 'libx264', '-preset', 'fast', '-crf', '28', '-pix_fmt', 'yuv420p', '-movflags', '+faststart',
    ]
    if has_audio:
        cmd.extend(['-c:a', 'aac', '-b:a', '96k'])
    else:
        cmd.append('-an')
    cmd.append(str(review_mp4))
    core.run(cmd, timeout=240)
    dec_status, dec_err = _strict_decode(review_mp4)
    if dec_status != 'passed':
        raise RuntimeError(f'motion_review.mp4 strict decode failed: {dec_err}')

    dur = max(0.08, float(total_dur))
    cut_times = [float(c['start']) for c in v1_clips[1:] if 0.04 < float(c['start']) < dur - 0.04]
    if not cut_times:
        cut_times = [round(dur * f, 3) for f in (0.25, 0.5, 0.75) if dur > 0.4] or [round(dur * 0.5, 3)]
    if len(cut_times) > 6:
        idxs = [round(i * (len(cut_times) - 1) / 5) for i in range(6)]
        cut_times = [cut_times[i] for i in dict.fromkeys(idxs)]

    info = core.probe(export_path)
    src_w = max(1, int(info.get('width') or 1920))
    src_h = max(1, int(info.get('height') or 1080))
    offsets = (-0.12, -0.03, 0.03, 0.12)
    tile_w = 320
    tile_h = max(80, round(tile_w * src_h / float(src_w)))
    header_h, pad = 26, 6
    canvas = Image.new(
        'RGB',
        (len(offsets) * (tile_w + pad) + pad, len(cut_times) * (tile_h + header_h + pad) + pad),
        (16, 18, 24),
    )
    draw = ImageDraw.Draw(canvas)
    mono_font = runtime_paths.discover_mono_font_file()
    try:
        pil_font = ImageFont.truetype(str(mono_font), 13) if mono_font else ImageFont.load_default()
    except Exception:
        pil_font = ImageFont.load_default()

    strips_path = out_dir / 'cut_strips.jpg'
    tmp_dir = out_dir / '_tmp_cut_strips'
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir, ignore_errors=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    try:
        for r_idx, ct in enumerate(cut_times):
            y0 = pad + r_idx * (tile_h + header_h + pad)
            for c_idx, off in enumerate(offsets):
                ts = max(0.0, min(max(0.0, dur - 0.04), ct + off))
                png = tmp_dir / f'c_{r_idx}_{c_idx}.png'
                pre = max(0.0, ts - 1.0)
                post = ts - pre
                core.run([
                    ffmpeg, '-hide_banner', '-v', 'error', '-y', '-ss', f'{pre:.6f}', '-i', str(export_path),
                    '-ss', f'{post:.6f}', '-frames:v', '1', str(png),
                ], timeout=60)
                with Image.open(png) as raw_im:
                    tile = raw_im.convert('RGB').resize((tile_w, tile_h), Image.Resampling.LANCZOS)
                x0 = pad + c_idx * (tile_w + pad)
                canvas.paste(tile, (x0, y0 + header_h))
                border = (244, 63, 94) if off in (-0.03, 0.03) else (65, 76, 96)
                draw.rectangle([x0, y0 + header_h, x0 + tile_w - 1, y0 + header_h + tile_h - 1], outline=border)
                draw.rectangle([x0, y0, x0 + tile_w - 1, y0 + header_h - 2], fill=(28, 32, 42))
                draw.text((x0 + 6, y0 + 5), f'cut={ct:.2f}s ({off * 1000:+.0f}ms)', fill=(240, 245, 255), font=pil_font)
        canvas.save(strips_path, quality=90)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    return {
        'video': {
            'path': str(review_mp4),
            'sha256': file_hash.sha256(review_mp4),
            'bytes': review_mp4.stat().st_size,
            'width': 640,
            'height': 360,
            'fps': round(review_fps, 3),
            'strict_decode': dec_status,
        },
        'cut_strips': {
            'path': str(strips_path),
            'cuts': [round(t, 3) for t in cut_times],
            'offsets_ms': [round(o * 1000) for o in offsets],
        },
        'review_sheets': review_sheets,
    }


def _export_inspect_frames(export_path, out_dir, times_with_reasons, max_frames, total_dur):
    """Extract full-resolution 1:1 PNG frames for anomalies or dense manual inspection."""
    dur = max(0.02, float(total_dur or 0.02))
    sorted_pts = sorted((max(0.0, min(dur - 0.005, float(t))), reason) for t, reason in times_with_reasons)
    merged = []
    for ts, reason in sorted_pts:
        if merged and abs(ts - merged[-1][0]) < 0.03:
            if reason not in merged[-1][1]:
                merged[-1][1].append(reason)
        else:
            merged.append([round(ts, 3), [reason]])
    picked = merged[:max_frames]
    inspect_dir = out_dir / 'inspect_frames'
    inspect_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg = core.tool('ffmpeg')
    exported = []
    for idx, (ts, reasons) in enumerate(picked):
        out_png = inspect_dir / f'f_{idx:03d}_{ts:.3f}s.png'
        pre = max(0.0, ts - 1.0)
        post = ts - pre
        core.run(
            [ffmpeg, '-hide_banner', '-v', 'error', '-y', '-ss', f'{pre:.6f}', '-i', str(export_path),
             '-ss', f'{post:.6f}', '-frames:v', '1', str(out_png)],
            timeout=60,
        )
        with Image.open(out_png) as raw_im:
            w, h = raw_im.size
        exported.append({
            'time_s': ts,
            'path': str(out_png),
            'sha256': file_hash.sha256(out_png),
            'width': w,
            'height': h,
            'reasons': reasons,
        })
    return {'dir': str(inspect_dir), 'count': len(exported), 'frames': exported}


def _analyze_caption_qc(plan):
    """Audit graphic caption collisions, trailing periods, pace outliers, and stroke-swallow / ignored font_path."""
    fps = float((plan.get('canvas') or {}).get('fps') or 30.0)
    captions = plan.get('captions') or []
    by_track = defaultdict(list)
    trailing_period_indices = []
    excess_punctuation_indices = []
    ignored_font_path_indices = []
    stroke_swallow_risks = []
    pace_items = []

    for idx, cap in enumerate(captions):
        if not isinstance(cap, dict):
            continue
        text = str(cap.get('text') or '')
        stripped_t = text.rstrip()
        if stripped_t.endswith('。'):
            trailing_period_indices.append(idx)
        punct_hits = re.findall(r'[，。！？、；：,.!?;:]', stripped_t)
        if len(punct_hits) >= 3 or stripped_t.endswith(('，', '、', ',')):
            excess_punctuation_indices.append(idx)
        start = float(cap.get('start') or 0.0)
        duration = float(cap.get('duration') or 0.0)
        if cap.get('kind') != 'subtitle':
            track = str(cap.get('track') or 'captions')
            by_track[track].append((start, idx, duration))
            if 'font_path' in cap and not cap.get('font'):
                ignored_font_path_indices.append(idx)
            if bool(cap.get('border', cap.get('stroke', True))) and 'stroke_width' in cap:
                size = float(cap.get('size') or 56.0)
                sw = float(cap.get('stroke_width') or 0.0)
                bold = bool(cap.get('bold')) or ('bold' in str(cap.get('font_style') or '').lower())
                if bold:
                    max_rec = max(2.4, round(size * 0.09, 2))
                elif size <= 44.0:
                    max_rec = max(1.5, round(size * 0.055, 2))
                else:
                    max_rec = max(3.8, round(size * 0.082, 2))
                if sw > max_rec:
                    stroke_swallow_risks.append({
                        'index': idx,
                        'size': size,
                        'stroke_width': sw,
                        'bold': bold,
                        'max_recommended_stroke': max_rec,
                    })
        if duration >= 0.3 and text.strip():
            units = len(re.findall(r'[\u4e00-\u9fff]|[A-Za-z0-9]+', text))
            if units > 0:
                pace_items.append({
                    'index': idx,
                    'start': round(start, 3),
                    'duration': round(duration, 3),
                    'cps': round(units / duration, 2),
                    'sample': text.strip()[:36],
                })

    frame_collisions = []
    for track, items in sorted(by_track.items()):
        items.sort(key=lambda item: (item[0], item[1]))
        for (sa, idx_a, dur_a), (sb, idx_b, _dur_b) in zip(items, items[1:]):
            end_frame_a = round((sa + dur_a) * fps)
            start_frame_b = round(sb * fps)
            if start_frame_b <= end_frame_a:
                frame_collisions.append({
                    'track': track,
                    'index_a': idx_a,
                    'index_b': idx_b,
                    'end_frame_a': end_frame_a,
                    'start_frame_b': start_frame_b,
                    'gap_s': round(sb - (sa + dur_a), 4),
                })

    median_cps = None
    pace_outliers = []
    if len(pace_items) >= 4:
        median_cps = round(statistics.median(item['cps'] for item in pace_items), 2)
        thresh = max(7.0, median_cps * 1.6)
        for item in pace_items:
            if item['cps'] > thresh:
                pace_outliers.append({**item, 'median_cps': median_cps})

    advisories = []
    if trailing_period_indices:
        advisories.append(
            f'{len(trailing_period_indices)} caption(s) end with Chinese full-stop period (。); '
            'use captions --strip-trailing-periods for clean commercial subtitles.'
        )
    if excess_punctuation_indices:
        advisories.append(
            f'{len(excess_punctuation_indices)} caption(s) carry dense or trailing comma punctuation; '
            'trim redundant subtitle punctuation for cleaner on-screen reading (never auto-rewritten).'
        )
    if pace_outliers:
        advisories.append(
            f'{len(pace_outliers)} caption(s) exceed speaking pace threshold (median {median_cps} u/s); '
            'check VO segment for rushed delivery or cramped duration.'
        )
    if ignored_font_path_indices:
        advisories.append(
            f'{len(ignored_font_path_indices)} graphic caption(s) set font_path without font=; '
            'FilmCraft graphics.newText reads font= (e.g. "Microsoft YaHei") + bold=True.'
        )
    if stroke_swallow_risks:
        first_sw = stroke_swallow_risks[0]
        advisories.append(
            f'{len(stroke_swallow_risks)} graphic caption(s) use stroke_width={first_sw["stroke_width"]}px '
            f'on size={first_sw["size"]}px (bold={first_sw["bold"]}), exceeding {first_sw["max_recommended_stroke"]}px '
            'and risking hollow/blackened white glyph fills over dark clothing.'
        )

    return {
        'total_captions': len(captions),
        'frame_collisions': frame_collisions,
        'trailing_period_count': len(trailing_period_indices),
        'trailing_period_indices': trailing_period_indices,
        'excess_punctuation_count': len(excess_punctuation_indices),
        'excess_punctuation_indices': excess_punctuation_indices,
        'ignored_font_path_indices': ignored_font_path_indices,
        'stroke_swallow_risks': stroke_swallow_risks,
        'median_cps': median_cps,
        'pace_outliers': pace_outliers,
        'advisories': advisories,
        'pass_qc': (
            len(frame_collisions) == 0
            and len(stroke_swallow_risks) == 0
            and len(ignored_font_path_indices) == 0
        ),
    }


def _collect_overlay_html(html_spec, plan_dir=None, *, _depth=0, _visited=None):
    """Collect inline/file HTML along with HyperFrames sub-compositions and local stylesheets."""
    if not isinstance(html_spec, str) or not html_spec.strip() or _depth > 4:
        return ''
    visited = set() if _visited is None else _visited
    base_dir = Path(plan_dir).resolve() if plan_dir is not None else None
    chunks = []
    if '<' in html_spec:
        html_text = html_spec
    else:
        cand = Path(html_spec)
        if not cand.is_file() and base_dir is not None:
            cand = base_dir / html_spec
        if not cand.is_file():
            return ''
        resolved = str(cand.resolve())
        if resolved in visited:
            return ''
        visited.add(resolved)
        try:
            html_text = cand.read_text(encoding='utf-8')
        except OSError:
            return ''
        base_dir = cand.resolve().parent
    chunks.append(html_text)
    if base_dir is not None:
        for ref in re.findall(r'data-composition-src\s*=\s*["\']([^"\']+)["\']', html_text, re.I):
            sub_path = (base_dir / ref).resolve()
            if sub_path.is_file() and str(sub_path) not in visited:
                sub_html = _collect_overlay_html(str(sub_path), plan_dir=sub_path.parent, _depth=_depth + 1, _visited=visited)
                if sub_html:
                    chunks.append(sub_html)
        for href in re.findall(r'<link[^>]+rel\s*=\s*["\']stylesheet["\'][^>]+href\s*=\s*["\']([^"\']+)["\']', html_text, re.I):
            css_path = (base_dir / href).resolve()
            if css_path.is_file() and str(css_path) not in visited:
                visited.add(str(css_path))
                try:
                    chunks.append(f'<style>\n{css_path.read_text(encoding="utf-8")}\n</style>')
                except OSError:
                    pass
    return '\n'.join(chunks)


def analyze_overlay_typography_hygiene(plan, *, plan_dir=None):
    """Detect AI web-UI dashboard chrome in HyperFrames/HTML overlays (including sub-compositions)."""
    issues = []
    checked = 0
    for idx, ov in enumerate(plan.get('overlays') or []):
        if not isinstance(ov, dict) or ov.get('allow_web_ui_chrome'):
            continue
        ov_name = str(ov.get('name') or f'overlay_{idx}')
        recipe_name = str(ov.get('recipe') or '')
        if recipe_name in ('title_card', 'lower_third', 'chapter_opener'):
            checked += 1
            rparams = ov.get('params') if isinstance(ov.get('params'), dict) else {}
            r_bg = str(rparams.get('bg_color') or '#0A0A0C').strip().upper()
            r_ac = str(rparams.get('accent_color') or '#E5A95C').strip().upper()
            if r_bg in ('#0F172A', '#0B1220', '#0B1222') and r_ac == '#38BDF8':
                issues.append({'overlay': ov_name, 'index': idx, 'kind': 'tailwind_cliche_palette'})
        elif recipe_name in ('kpi_bar_chart', 'kpi_counter_banner', 'comparison_table', 'milestone_progress'):
            checked += 1
            rparams = ov.get('params') if isinstance(ov.get('params'), dict) else {}
            r_bg = str(rparams.get('bg_color') or '#0A0A0C').strip().upper()
            r_ac = str(rparams.get('accent_color') or '#E5A95C').strip().upper()
            if r_bg in ('#0F172A', '#0B1220', '#0B1222') and r_ac == '#38BDF8':
                issues.append({'overlay': ov_name, 'index': idx, 'kind': 'tailwind_cliche_palette'})
        html = _collect_overlay_html(ov.get('html'), plan_dir=plan_dir)
        if '<' not in html:
            continue
        checked += 1
        html_low = html.lower()
        if ('#0f172a' in html_low or '#0b1220' in html_low or '#0b1222' in html_low) and '#38bdf8' in html_low:
            issues.append({'overlay': ov_name, 'index': idx, 'kind': 'tailwind_cliche_palette'})
        style_text = '\n'.join(re.findall(r'<style[^>]*>([\s\S]*?)</style>', html, re.I))
        body_no_assets = re.sub(r'<(?:style|script)[^>]*>[\s\S]*?</(?:style|script)>', '\n', html, flags=re.I)

        rule_blocks = re.findall(r'\{([^{}]+)\}', style_text)
        inline_styles = re.findall(r'style\s*=\s*["\']([^"\']+)["\']', body_no_assets, re.I)
        has_rounded_box = any(
            re.search(r'border-radius\s*:\s*(?:[4-9]|\d{2,})(?:\.\d+)?px', blk, re.I)
            and re.search(r'background(?:-color)?\s*:\s*(?:rgba?\(|#[0-9a-f]{3,8})', blk, re.I)
            and re.search(r'border\s*:\s*\d+(?:\.\d+)?px\s+solid\b', blk, re.I)
            for blk in rule_blocks + inline_styles
        )
        if has_rounded_box:
            issues.append({'overlay': ov_name, 'index': idx, 'kind': 'rounded_border_box'})

        has_accent_bar_card = any(
            re.search(r'background(?:-color)?\s*:\s*(?:rgba?\(|#[0-9a-f]{3,8})', blk, re.I)
            and re.search(r'border-(?:left|top)\s*:\s*(?:[3-9]|\d{2,})(?:\.\d+)?px\s+solid\b', blk, re.I)
            for blk in rule_blocks + inline_styles
        )
        if has_accent_bar_card:
            issues.append({'overlay': ov_name, 'index': idx, 'kind': 'accent_bar_card'})

        pill_classes = re.findall(
            r'\.([A-Za-z0-9_-]+)\s*\{[^{}]*border-radius\s*:\s*(?:[6-9]|\d{2,})(?:\.\d+)?px[^{}]*background',
            style_text, re.I | re.S,
        )
        pill_classes += re.findall(
            r'\.([A-Za-z0-9_-]+)\s*\{[^{}]*background[^{}]*border-radius\s*:\s*(?:[6-9]|\d{2,})(?:\.\d+)?px',
            style_text, re.I | re.S,
        )
        has_pill_cluster = bool(re.search(r'border-radius\s*:\s*999px', style_text + '\n' + body_no_assets, re.I))
        if not has_pill_cluster:
            for cls in dict.fromkeys(pill_classes):
                hits = re.findall(rf'class\s*=\s*["\'][^"\']*\b{re.escape(cls)}\b[^"\']*["\']', body_no_assets)
                if len(hits) >= 3:
                    has_pill_cluster = True
                    break
        if has_pill_cluster:
            issues.append({'overlay': ov_name, 'index': idx, 'kind': 'pill_cluster'})

        has_top_left = any(
            re.search(r'\bleft\s*:\s*(?:[1-9]\d{1,2})px', blk, re.I)
            and re.search(r'\btop\s*:\s*(?:\d{1,3})px', blk, re.I)
            and not re.search(r'\bwidth\s*:\s*1920px', blk, re.I)
            for blk in rule_blocks + inline_styles
        )
        has_top_right = any(
            re.search(r'\bright\s*:\s*(?:[1-9]\d{1,2})px', blk, re.I)
            and re.search(r'\btop\s*:\s*(?:\d{1,3})px', blk, re.I)
            and not re.search(r'\bwidth\s*:\s*1920px', blk, re.I)
            for blk in rule_blocks + inline_styles
        )
        if has_top_left and has_top_right:
            issues.append({'overlay': ov_name, 'index': idx, 'kind': 'dual_corner_boxes'})

        text_lines = [ln.strip() for ln in re.sub(r'<[^>]+>', '\n', body_no_assets).splitlines() if ln.strip()]
        joined_text = '\n'.join(text_lines)
        if re.search(r'[\u4e00-\u9fff]', joined_text):
            has_num_eyebrow = any(re.match(r'^(?://\s*)?0[1-9]$', ln) for ln in text_lines)
            has_en_eyebrow = (not ov.get('allow_english_eyebrow')) and bool(
                re.search(r'\b[A-Z]{3,}(?:\s+[A-Z]{3,}){1,5}\b', joined_text)
            )
            if has_num_eyebrow or has_en_eyebrow:
                issues.append({'overlay': ov_name, 'index': idx, 'kind': 'cliche_eyebrow'})

    warnings = []
    if issues:
        kinds = ', '.join(sorted({it['kind'] for it in issues}))
        warnings.append(
            f'Detected {len(issues)} AI web-UI overlay chrome pattern(s) ({kinds}); '
            'replace rounded bordered cards/pills/numeric-or-English eyebrows with borderless print typography and 1px hairlines.'
        )
    return {
        'checked_overlays': checked,
        'web_ui_chrome_issues': issues,
        'pass_typography_qc': len(issues) == 0,
        'warnings': warnings,
    }


_SCALE_RANK = {'ECU': 0, 'CU': 1, 'MCU': 2, 'MS': 3, 'FS': 4, 'WS': 5, 'EWS': 6}


def analyze_dialogue_boundary_qc(plan, *, plan_dir=None):
    """Detect mid-syllable head/tail cutoffs on local WAV dialogue/voiceover cues without fades (chunked, unbounded length)."""
    issues = []
    skipped = []
    eligible = 0
    checked = 0
    non_speech_tracks = {'bgm', 'music', 'score', 'soundtrack', 'sfx', 'foley', 'ambient', 'ambience', 'room_bridge', 'roomtone', 'atmo', 'bed'}

    for idx, item in enumerate(plan.get('audio') or []):
        if not isinstance(item, dict):
            continue
        track = str(item.get('track') or '').strip().lower()
        role = str(item.get('role') or '').strip().lower()
        if track in non_speech_tracks:
            continue
        is_dlg = any(k in track for k in ('dialogue', 'voice', 'vocal', 'narration', 'speech')) or track in ('vo', 'v1_vo', 'dub') or role == 'dialogue'
        if not is_dlg:
            continue
        if float(item.get('volume', 1.0)) <= 0.0:
            continue

        eligible += 1
        raw_path = item.get('path')
        dur = float(item.get('duration') or 0.0)
        speed = float(item.get('speed') or 1.0)
        if dur < 0.35:
            skipped.append({'audio_index': idx, 'path': Path(str(raw_path or '')).name if raw_path else None, 'reason': 'duration_too_short'})
            continue
        if not raw_path:
            skipped.append({'audio_index': idx, 'path': None, 'reason': 'missing_path'})
            continue
        wav_path = Path(str(raw_path))
        if not wav_path.is_file() and plan_dir is not None and not wav_path.is_absolute():
            cand = Path(plan_dir) / wav_path
            if cand.is_file():
                wav_path = cand
        if not wav_path.is_file():
            skipped.append({'audio_index': idx, 'path': wav_path.name, 'reason': 'missing_file'})
            continue
        if wav_path.suffix.lower() != '.wav':
            skipped.append({'audio_index': idx, 'path': wav_path.name, 'reason': 'unsupported_format_non_wav'})
            continue

        try:
            with wave.open(str(wav_path), 'rb') as wf:
                sr = wf.getframerate()
                nch = wf.getnchannels()
                sw = wf.getsampwidth()
                nframes = wf.getnframes()
                if sr <= 0 or nch <= 0 or sw not in (1, 2, 4) or nframes <= 0:
                    skipped.append({'audio_index': idx, 'path': wav_path.name, 'reason': 'invalid_wav_header'})
                    continue
                src_in = max(0.0, float(item.get('source_in') or 0.0))
                src_span = dur * max(0.05, speed)
                start_f = min(int(round(src_in * sr)), nframes)
                want_f = min(int(round(src_span * sr)), max(0, nframes - start_f))
                if want_f < int(0.15 * sr):
                    skipped.append({'audio_index': idx, 'path': wav_path.name, 'reason': 'source_window_too_short'})
                    continue

                wf.setpos(start_f)
                head_n = max(1, min(want_f, int(0.035 * sr)))
                tail_n = max(1, min(want_f, int(0.045 * sr)))
                chunk_frames = max(1, min(want_f, int(sr * 4)))
                remaining = want_f
                sum_sq = 0.0
                total_n = 0
                head_buf = []
                head_got = 0
                tail_buf = np.empty(0, dtype=np.float32)

                while remaining > 0:
                    to_read = min(chunk_frames, remaining)
                    raw = wf.readframes(to_read)
                    if not raw:
                        break
                    if sw == 1:
                        chunk = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
                    elif sw == 2:
                        chunk = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                    else:
                        chunk = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
                    if nch > 1:
                        valid_len = (chunk.size // nch) * nch
                        if valid_len == 0:
                            break
                        chunk = chunk[:valid_len].reshape(-1, nch).mean(axis=1)
                    if chunk.size == 0:
                        break
                    sum_sq += float(np.dot(chunk.astype(np.float64), chunk.astype(np.float64)))
                    total_n += int(chunk.size)
                    if head_got < head_n:
                        need = head_n - head_got
                        head_buf.append(chunk[:need])
                        head_got += min(need, int(chunk.size))
                    if chunk.size >= tail_n:
                        tail_buf = chunk[-tail_n:].copy()
                    else:
                        combined_tail = np.concatenate((tail_buf, chunk)) if tail_buf.size else chunk
                        tail_buf = combined_tail[-tail_n:].copy()
                    remaining -= int(chunk.size)
        except (wave.Error, OSError, EOFError):
            skipped.append({'audio_index': idx, 'path': wav_path.name, 'reason': 'read_error'})
            continue

        if total_n < int(0.15 * sr) or not head_buf or tail_buf.size == 0:
            skipped.append({'audio_index': idx, 'path': wav_path.name, 'reason': 'short_read'})
            continue
        if total_n < int(want_f * 0.90):
            skipped.append({'audio_index': idx, 'path': wav_path.name, 'reason': 'premature_eof'})
            continue

        checked += 1
        clip_rms = float(math.sqrt(sum_sq / total_n))
        if clip_rms < 0.015:
            continue
        head_arr = np.concatenate(head_buf) if len(head_buf) > 1 else head_buf[0]
        head_rms = float(np.sqrt(np.mean(head_arr * head_arr)))
        tail_rms = float(np.sqrt(np.mean(tail_buf * tail_buf)))
        fade_in = float(item.get('fade_in') or 0.0)
        fade_out = float(item.get('fade_out') or 0.0)
        thresh = max(0.025, clip_rms * 0.50)
        head_bad = fade_in < 0.06 and head_rms > thresh
        tail_bad = fade_out < 0.06 and tail_rms > thresh
        if head_bad or tail_bad:
            issues.append({
                'audio_index': idx,
                'path': wav_path.name,
                'duration_s': round(dur, 3),
                'source_span_s': round(total_n / sr, 3),
                'head_bad': head_bad,
                'tail_bad': tail_bad,
                'head_rms': round(head_rms, 4),
                'tail_rms': round(tail_rms, 4),
                'clip_rms': round(clip_rms, 4),
            })

    warnings = []
    if issues:
        warnings.append(
            f'{len(issues)} dialogue/voiceover cue(s) show abrupt mid-syllable head/tail RMS energy without fades; '
            're-slice in natural pause valleys (<0.012 RMS) or add >=0.06s fades.'
        )
    if eligible > 0 and skipped:
        reasons_s = ', '.join(sorted({s['reason'] for s in skipped}))
        warnings.append(
            f'Dialogue boundary QC covered only {checked}/{eligible} audible dialogue cue(s) '
            f'({len(skipped)} skipped: {reasons_s}); skipped cues remain unverified.'
        )

    if eligible == 0:
        status = 'not_applicable'
        pass_flag = None
    elif checked == 0:
        status = 'unverified'
        pass_flag = False
    elif issues:
        status = 'attention'
        pass_flag = False
    elif skipped:
        status = 'partial_unverified'
        pass_flag = None
    else:
        status = 'passed'
        pass_flag = True

    return {
        'status': status,
        'eligible_cues': eligible,
        'checked_cues': checked,
        'skipped_cues': skipped,
        'coverage_ratio': round(checked / eligible, 3) if eligible > 0 else None,
        'cutoff_risks': issues,
        'pass_dialogue_boundary_qc': pass_flag,
        'warnings': warnings,
    }


def _analyze_speech_pace_qc(plan, *, probes=None, export_probe=None, transcript_path=None):
    """Detect global and consecutive-window speech/caption density risks without overclaiming source retime proof."""
    import creative_review

    probe_map = probes if isinstance(probes, dict) else {}

    def _spoken_units(text):
        cjk_d = len(re.findall(r'[\u3400-\u9fff\d]', str(text or '')))
        en_w = len(re.findall(r'[A-Za-z]+', str(text or '')))
        return cjk_d + en_w

    def _eval_segments(segs):
        valid = []
        for s in segs:
            t0, t1 = float(s.get('start', 0.0)), float(s.get('end', 0.0))
            dur = t1 - t0
            text = str(s.get('text') or '').strip()
            units = _spoken_units(text)
            if dur < 0.5 or units < 2:
                continue
            valid.append({
                'start': round(t0, 3),
                'end': round(t1, 3),
                'duration': round(dur, 3),
                'units': units,
                'cps': round(units / dur, 2),
            })
        if not valid:
            return {
                'segments_checked': 0, 'total_units': 0, 'total_speech_sec': 0.0,
                'median_cps': None, 'weighted_cps': None, 'fast_windows': [], 'rushed': False,
            }
        tot_u = sum(x['units'] for x in valid)
        tot_d = sum(x['duration'] for x in valid)
        med = round(statistics.median(x['cps'] for x in valid), 2)
        w_cps = round(tot_u / tot_d, 2) if tot_d > 0 else None

        fast_windows = []
        n = len(valid)
        i = 0
        while i < n:
            if valid[i]['cps'] < 6.8:
                i += 1
                continue
            j = i
            win_u = valid[i]['units']
            win_d = valid[i]['duration']
            while j + 1 < n and (valid[j + 1]['start'] - valid[j]['end']) <= 1.2 and valid[j + 1]['cps'] >= 6.5:
                j += 1
                win_u += valid[j]['units']
                win_d += valid[j]['duration']
            win_cps = round(win_u / win_d, 2) if win_d > 0 else 0.0
            if (win_d >= 3.0 and win_u >= 24 and win_cps >= 7.0) or ((j - i + 1) >= 2 and win_u >= 18 and win_cps >= 7.2):
                fast_windows.append({
                    'start': valid[i]['start'],
                    'end': valid[j]['end'],
                    'duration_s': round(win_d, 2),
                    'units': win_u,
                    'cps': win_cps,
                    'segment_count': j - i + 1,
                })
            i = j + 1

        rushed = (
            (len(valid) >= 4 and med >= 7.0)
            or (tot_u >= 40 and w_cps is not None and w_cps >= 6.8)
            or bool(fast_windows)
        )
        return {
            'segments_checked': len(valid),
            'total_units': tot_u,
            'total_speech_sec': round(tot_d, 2),
            'median_cps': med,
            'weighted_cps': w_cps,
            'fast_windows': fast_windows,
            'rushed': rushed,
        }

    export_cfg = plan.get('export') if isinstance(plan.get('export'), dict) else {}
    export_audio_enabled = (export_cfg.get('audio', True) is not False) and (
        (export_probe or {}).get('has_audio', True) is not False
    )

    tr_info = creative_review._load_verified_transcript(transcript_path, export_probe=export_probe)
    asr_stats = _eval_segments(tr_info['cues']) if (export_audio_enabled and tr_info['binding'] == 'matched_export_sha256') else None

    # Only count captions overlapping explicit audible speech audio tracks, declared speech clips, or verified ASR spans.
    speech_spans = []
    if export_audio_enabled:
        for a in (plan.get('audio') or []):
            if not core.is_speech_audio_track(a):
                continue
            a0 = float(a.get('start') or 0.0)
            a1 = a0 + float(a.get('duration') or 0.0)
            if a1 > a0:
                speech_spans.append((a0, a1))
        for c in (plan.get('clips') or []):
            pinfo = probe_map.get(c.get('path')) or {}
            if not core.is_speech_video_clip(c, pinfo):
                continue
            c0 = float(c.get('start') or 0.0)
            c1 = c0 + float(c.get('duration') or 0.0)
            if c1 > c0:
                speech_spans.append((c0, c1))
        if tr_info['binding'] == 'matched_export_sha256':
            for cue in tr_info['cues']:
                q0, q1 = float(cue.get('start') or 0.0), float(cue.get('end') or 0.0)
                if q1 > q0:
                    speech_spans.append((q0, q1))

    cap_segs = []
    if export_audio_enabled and speech_spans:
        for cap in (plan.get('captions') or []):
            if not isinstance(cap, dict):
                continue
            c0 = float(cap.get('start') or 0.0)
            cd = float(cap.get('duration') or 0.0)
            c1 = c0 + cd
            txt = str(cap.get('text') or '').strip()
            if cd < 0.5 or not txt:
                continue
            min_ov = min(0.25, cd * 0.5)
            if any(min(c1, s1) - max(c0, s0) >= min_ov for s0, s1 in speech_spans):
                cap_segs.append({'start': c0, 'end': c1, 'text': txt})
    caption_proxy = _eval_segments(cap_segs)

    warnings = []
    fast_windows = []
    caption_reading_risk = False
    if asr_stats is not None and asr_stats['segments_checked'] > 0:
        evidence_source = 'verified_transcript_density'
        transcript_density_available = True
        fast_windows = list(asr_stats['fast_windows'])
        rushed = bool(asr_stats['rushed'])
        if rushed:
            win_str = ', '.join(f'{w["start"]:.1f}–{w["end"]:.1f}s({w["cps"]}字/s)' for w in fast_windows[:4])
            extra = f'；连续高密时段：{win_str}' if win_str else ''
            warnings.append(
                f'全局/窗口转写语速密度偏快风险（依据母片 SHA-256 绑定转写密度，非人耳实听验证）：'
                f'中位 {asr_stats["median_cps"]} 单位/秒、加权 {asr_stats["weighted_cps"]} 单位/秒{extra}；请实听核查是否存在过度加速或赶词。'
            )
            status = 'attention_transcript'
        elif caption_proxy['rushed']:
            caption_reading_risk = True
            fast_windows = list(caption_proxy['fast_windows'])
            win_str = ', '.join(f'{w["start"]:.1f}–{w["end"]:.1f}s({w["cps"]}字/s)' for w in fast_windows[:4])
            extra = f'；高密字幕段：{win_str}' if win_str else ''
            warnings.append(
                f'字幕阅读密度预警（绑定转写密度未超标，不可推断人声加速，仅提示字幕切分偏密）：'
                f'字幕中位 {caption_proxy["median_cps"]} 单位/秒、加权 {caption_proxy["weighted_cps"]} 单位/秒{extra}。'
            )
            status = 'attention_caption_only'
        else:
            status = 'ok_transcript_density'
    elif caption_proxy['segments_checked'] > 0:
        evidence_source = 'caption_proxy_unverified'
        transcript_density_available = False
        fast_windows = list(caption_proxy['fast_windows'])
        rushed = bool(caption_proxy['rushed'])
        if rushed:
            win_str = ', '.join(f'{w["start"]:.1f}–{w["end"]:.1f}s({w["cps"]}字/s)' for w in fast_windows[:4])
            extra = f'；高密字幕段：{win_str}' if win_str else ''
            warnings.append(
                f'字幕密度提示语速偏快风险（未提供母片绑定转写，仅 caption_proxy 代理估算，不代表已证实人声倍率）：'
                f'中位 {caption_proxy["median_cps"]} 单位/秒、加权 {caption_proxy["weighted_cps"]} 单位/秒{extra}；'
                '请核对是否经过变速并亲自实听确认。'
            )
        status = 'attention_caption_proxy' if rushed else 'proxy_only_unverified'
    else:
        evidence_source = 'none'
        transcript_density_available = False
        rushed = False
        status = 'not_applicable'

    return {
        'status': status,
        'evidence_source': evidence_source,
        'transcript_binding': tr_info['binding'],
        'transcript_density_available': transcript_density_available,
        'retime_verified': False,
        'rushed_delivery_risk': rushed,
        'caption_reading_risk': caption_reading_risk,
        'asr_metrics': asr_stats,
        'caption_proxy': caption_proxy,
        'fast_windows': fast_windows,
        'warnings': warnings,
    }


def _resolve_safe_local_file(raw_path, plan_dir=None):
    """Safely resolve a local file path without network access or crashing on missing files."""
    if not isinstance(raw_path, str) or not raw_path.strip() or '://' in raw_path or '\0' in raw_path:
        return None, 'invalid_local_path'
    base_dir = Path(plan_dir).resolve() if plan_dir is not None else Path.cwd()
    try:
        resolved = Path(core.local_media_path(raw_path, base_dir))
    except (ValueError, OSError):
        return None, 'missing_file'
    return resolved, None


def _load_static_alpha_image(path):
    """Load alpha channel ('L') from a local static image that carries explicit transparency."""
    if path.suffix.lower() in _INTERLEAVE_VIDEO_EXTS:
        return None, 'video_media'
    try:
        with Image.open(path) as im:
            if getattr(im, 'n_frames', 1) > 1:
                return None, 'animated_image'
            bands = im.getbands()
            if 'A' not in bands and 'transparency' not in im.info:
                return None, 'no_alpha_channel'
            alpha_img = im.convert('RGBA').getchannel('A').copy()
            return alpha_img, None
    except Exception:
        return None, 'unreadable_image'


def _project_alpha_to_canvas(alpha_img, eval_w, eval_h, eval_scale, pos, scale_pct):
    """Project an alpha 'L' image onto the evaluation canvas using EffectCraft center-anchor position & % scale."""
    canvas = np.zeros((eval_h, eval_w), dtype=np.float32)
    sx = float(scale_pct[0]) / 100.0
    sy = float(scale_pct[1]) / 100.0
    if sx <= 0.0 or sy <= 0.0:
        return canvas
    scaled_w = alpha_img.width * sx
    scaled_h = alpha_img.height * sy
    dw = int(round(scaled_w * eval_scale))
    dh = int(round(scaled_h * eval_scale))
    if dw <= 0 or dh <= 0:
        return canvas
    left = (float(pos[0]) - scaled_w * 0.5) * eval_scale
    top = (float(pos[1]) - scaled_h * 0.5) * eval_scale
    ox = int(round(left))
    oy = int(round(top))
    dst_x0 = max(0, ox)
    dst_y0 = max(0, oy)
    dst_x1 = min(eval_w, ox + dw)
    dst_y1 = min(eval_h, oy + dh)
    if dst_x1 <= dst_x0 or dst_y1 <= dst_y0:
        return canvas
    resized = alpha_img.resize((dw, dh), Image.Resampling.BILINEAR)
    arr = np.asarray(resized, dtype=np.float32) / 255.0
    src_x0 = dst_x0 - ox
    src_y0 = dst_y0 - oy
    src_x1 = src_x0 + (dst_x1 - dst_x0)
    src_y1 = src_y0 + (dst_y1 - dst_y0)
    canvas[dst_y0:dst_y1, dst_x0:dst_x1] = arr[src_y0:src_y1, src_x0:src_x1]
    return canvas


def _classify_alpha_occlusion(base_alpha_eff, fg_alpha_eff):
    """Classify alpha-weighted overlap between occluded base/headline plate and foreground cutout."""
    base_ink = float(np.sum(base_alpha_eff))
    if base_ink <= 1e-6:
        return {'status': 'no_base_ink', 'base_ink': 0.0, 'overlap_ink': 0.0, 'overlap_ratio': None}
    overlap_ink = float(np.sum(base_alpha_eff * fg_alpha_eff))
    ratio = overlap_ink / base_ink
    if overlap_ink <= 0.0 or ratio == 0.0:
        status = 'none'
    elif ratio < OCCLUSION_MIN_RATIO:
        status = 'negligible'
    elif ratio > OCCLUSION_FULL_RATIO:
        status = 'full'
    else:
        status = 'partial'
    return {
        'status': status,
        'base_ink': round(base_ink, 4),
        'overlap_ink': round(overlap_ink, 4),
        'overlap_ratio': round(ratio, 6),
    }


def analyze_subject_interleave_qc(plan, *, plan_dir=None):
    """Default plan-level alpha-weighted occlusion check for subject_interleave_stage overlays."""
    overlays = plan.get('overlays') or [] if isinstance(plan, dict) else []
    targets = [
        (idx, ov) for idx, ov in enumerate(overlays)
        if isinstance(ov, dict) and ov.get('recipe') == 'subject_interleave_stage'
    ]
    thresholds = {'min_ratio': OCCLUSION_MIN_RATIO, 'full_ratio': OCCLUSION_FULL_RATIO}
    if not targets:
        return {
            'checked_overlays': 0,
            'status': 'not_applicable',
            'measurement_mode': 'plan_transform_estimate',
            'thresholds': thresholds,
            'items': [],
            'warnings': [],
            'advisories': [],
            'requires_render_review': False,
            'pass_interleave_qc': True,
        }

    import overlay_recipes

    canvas_cfg = (plan.get('canvas') or {}) if isinstance(plan, dict) else {}
    default_w = int(canvas_cfg.get('width') or 1920)
    default_h = int(canvas_cfg.get('height') or 1080)
    items = []
    warnings = []
    advisories = []

    for idx, ov in targets:
        name = str(ov.get('name') or f'overlay_{idx}')
        w = int(ov.get('width') or default_w)
        h = int(ov.get('height') or default_h)
        raw_dur = ov.get('duration')
        dur = float(raw_dur) if isinstance(raw_dur, (int, float)) and raw_dur > 0 else 1.0
        raw_params = ov.get('params') if isinstance(ov.get('params'), dict) else {}

        try:
            params = overlay_recipes.validate_recipe_spec({
                'recipe': 'subject_interleave_stage',
                'duration': max(0.04, dur),
                'params': dict(raw_params),
            })
        except ValueError as exc:
            reason = f'invalid_params: {exc}'
            items.append({
                'overlay_index': idx,
                'name': name,
                'status': 'unverifiable',
                'reason': reason,
                'measurement_mode': 'plan_transform_estimate',
                'verified_by_render': False,
                'note': 'Static plan sampling could not validate overlay params; render and inspect frames.',
            })
            advisories.append(f"overlays[{idx}] ({name}) interleave unverifiable ({reason}); render and inspect frames.")
            continue

        if not params.get('headline_image'):
            reason = 'native_text_headline_only' if params.get('headline') else 'missing_headline_image'
            items.append({
                'overlay_index': idx,
                'name': name,
                'status': 'unverifiable',
                'reason': reason,
                'measurement_mode': 'plan_transform_estimate',
                'verified_by_render': False,
                'note': 'Native text headline or missing headline_image cannot be statically alpha-sampled; inspect rendered frames (render-overlay --no-video / preview).',
            })
            advisories.append(f"overlays[{idx}] ({name}) uses {reason}; static occlusion check is unverifiable and requires rendered-frame review.")
            continue

        fg_path, fg_path_err = _resolve_safe_local_file(params['foreground'], plan_dir=plan_dir)
        hl_path, hl_path_err = _resolve_safe_local_file(params['headline_image'], plan_dir=plan_dir)
        if fg_path_err or hl_path_err:
            reason = f"foreground:{fg_path_err}" if fg_path_err else f"headline_image:{hl_path_err}"
            items.append({
                'overlay_index': idx,
                'name': name,
                'status': 'unverifiable',
                'reason': reason,
                'measurement_mode': 'plan_transform_estimate',
                'verified_by_render': False,
                'note': 'Local RGBA media file could not be read; verify paths and inspect rendered frames.',
            })
            advisories.append(f"overlays[{idx}] ({name}) interleave unverifiable ({reason}); inspect rendered frames.")
            continue

        fg_alpha, fg_img_err = _load_static_alpha_image(fg_path)
        hl_alpha, hl_img_err = _load_static_alpha_image(hl_path)
        if fg_img_err or hl_img_err:
            reasons = []
            if fg_img_err:
                reasons.append(f'foreground:{fg_img_err}')
            if hl_img_err:
                reasons.append(f'headline_image:{hl_img_err}')
            reason = ', '.join(reasons)
            items.append({
                'overlay_index': idx,
                'name': name,
                'status': 'unverifiable',
                'reason': reason,
                'measurement_mode': 'plan_transform_estimate',
                'verified_by_render': False,
                'note': 'Video, animated, or non-alpha media cannot be statically sampled; inspect rendered frames (render-overlay --no-video / preview).',
            })
            advisories.append(f"overlays[{idx}] ({name}) interleave unverifiable ({reason}); render and inspect frames.")
            continue

        planes = overlay_recipes.subject_interleave_plane_transforms(params, w, h, dur)
        eval_scale = min(1.0, 1024.0 / max(1, w, h))
        eval_w = max(1, int(round(w * eval_scale)))
        eval_h = max(1, int(round(h * eval_scale)))
        sample_times = (0.0, round(dur * 0.5, 4), round(dur, 4))
        samples = []
        for t in sample_times:
            hl_tf = overlay_recipes.eval_subject_interleave_plane(planes, 'headline_image', t)
            fg_tf = overlay_recipes.eval_subject_interleave_plane(planes, 'foreground', t)
            base_eff = _project_alpha_to_canvas(hl_alpha, eval_w, eval_h, eval_scale, hl_tf['position'], hl_tf['scale'])
            fg_eff = _project_alpha_to_canvas(fg_alpha, eval_w, eval_h, eval_scale, fg_tf['position'], fg_tf['scale'])
            metrics = _classify_alpha_occlusion(base_eff, fg_eff)
            samples.append({'time': round(t, 4), **metrics})

        statuses = [s['status'] for s in samples]
        if all(st == 'partial' for st in statuses):
            item_status = 'partial'
        elif samples[1]['status'] != 'partial':
            item_status = samples[1]['status']
        else:
            item_status = next(
                (st for st in ('no_base_ink', 'full', 'none', 'negligible') if st in statuses),
                statuses[0],
            )

        valid_ratios = [s['overlap_ratio'] for s in samples if s['overlap_ratio'] is not None]
        item = {
            'overlay_index': idx,
            'name': name,
            'status': item_status,
            'measurement_mode': 'plan_transform_estimate',
            'verified_by_render': False,
            'min_overlap_ratio': min(valid_ratios) if valid_ratios else None,
            'mid_overlap_ratio': samples[1]['overlap_ratio'],
            'max_overlap_ratio': max(valid_ratios) if valid_ratios else None,
            'samples': samples,
        }
        items.append(item)

        if item_status in ('no_base_ink', 'none', 'negligible', 'full'):
            mid_r = samples[1]['overlap_ratio']
            ratio_desc = 'n/a (base_ink=0)' if mid_r is None else f'{mid_r * 100:.2f}%'
            if item_status == 'no_base_ink':
                advice = 'headline_image has zero visible alpha inside the composition frame; check headline_image alpha and headline_image_y/headline_image_x.'
            elif item_status in ('none', 'negligible'):
                advice = (
                    f'overlap is {item_status} ({ratio_desc} < {OCCLUSION_MIN_RATIO * 100:.0f}%), '
                    'so layer order alone does not create effective subject-headline interleave; '
                    'adjust params.headline_image_y / params.headline_image_x or params.fg_scale.'
                )
            else:
                advice = (
                    f'overlap is full ({ratio_desc} > {OCCLUSION_FULL_RATIO * 100:.0f}%), '
                    'nearly obscuring the headline plate behind foreground; '
                    'adjust params.headline_image_y / params.headline_image_x or reduce params.fg_scale.'
                )
            warnings.append(f"overlays[{idx}] ({name}) subject_interleave_stage interleave QC failed ({item_status}): {advice}")

    has_failure = any(it['status'] in ('no_base_ink', 'none', 'negligible', 'full') for it in items)
    has_unverifiable = any(it['status'] == 'unverifiable' for it in items)
    if has_failure:
        overall_status = 'failed'
        pass_qc = False
    elif has_unverifiable:
        overall_status = 'unverifiable'
        pass_qc = None
    else:
        overall_status = 'partial'
        pass_qc = True

    return {
        'checked_overlays': len(items),
        'status': overall_status,
        'measurement_mode': 'plan_transform_estimate',
        'thresholds': thresholds,
        'items': items,
        'warnings': warnings,
        'advisories': advisories,
        'requires_render_review': bool(has_unverifiable),
        'pass_interleave_qc': pass_qc,
    }


def _analyze_editorial_qc(plan, v1_clips, probes, visual_qc, pacing_qc, connection_qc, audio_qc, frame_metrics, rhythm_alignment=None, *, plan_dir=None):
    """Advisory editorial checks: FPS drift, opening hook, SFX density, load, J-cut bridges, scene groups, and groove."""
    canvas_fps = float((plan.get('canvas') or {}).get('fps') or 30.0)
    warnings = []

    fps_drift_risks = []
    for idx, clip in enumerate(plan.get('clips', [])):
        info = probes.get(clip['path']) or {}
        if info.get('kind') != 'video':
            continue
        cfps = float(info.get('fps') or 0.0)
        if cfps > 0.0 and abs(cfps - canvas_fps) >= 0.5:
            fps_drift_risks.append({
                'clip_index': idx,
                'path': Path(clip['path']).name,
                'clip_fps': round(cfps, 3),
                'canvas_fps': round(canvas_fps, 3),
                'drift_frames_per_sec': round(abs(cfps - canvas_fps), 3),
            })
    if fps_drift_risks:
        warnings.append(f'{len(fps_drift_risks)} clip(s) differ from canvas {canvas_fps:g}fps by >=0.5 fps (cumulative drift risk).')

    heavy_open = 0
    for c in v1_clips:
        if float(c['start']) < 30.0 and c.get('transition'):
            heavy_open += 1
    for o in plan.get('overlays', []):
        if float(o['start']) < 30.0 and str(o.get('recipe') or '') in _TRANSITION_RECIPES:
            heavy_open += 1
    frame_tol = 2.0 / max(1.0, canvas_fps)
    ov_sorted = sorted((plan.get('overlays') or []), key=lambda o: float(o['start']))
    desynced_pairs = []
    for oa, ob in zip(ov_sorted, ov_sorted[1:]):
        if abs(float(oa['start']) - float(ob['start'])) <= 0.15:
            ea = float(oa['start']) + float(oa['duration'])
            eb = float(ob['start']) + float(ob['duration'])
            if abs(ea - eb) > frame_tol:
                desynced_pairs.append({'a': oa.get('name', ''), 'b': ob.get('name', ''), 'end_delta_s': round(abs(ea - eb), 4)})
    if heavy_open >= 3:
        warnings.append(f'{heavy_open} heavy transitions inside opening 30s hook window; prefer clean hard cuts first.')
    if desynced_pairs:
        warnings.append(f'{len(desynced_pairs)} paired overlay(s) drift >2 frames on exit alignment.')

    audio_list = plan.get('audio') or []
    sfx_items = [a for a in audio_list if a.get('track') == 'sfx']
    tl_end = max([float(c['start']) + float(c['duration']) for c in v1_clips] + [1.0])
    sfx_spam = bool(len(sfx_items) >= 4 and (tl_end / len(sfx_items)) < 4.0)
    if sfx_spam:
        warnings.append(f'High SFX density ({len(sfx_items)} SFX cues over {tl_end:.1f}s); avoid per-beat SFX spam.')

    unglued_bursts = []
    run_idx = []
    for idx, c in enumerate(v1_clips):
        if float(c['duration']) < 1.0:
            run_idx.append(idx)
        else:
            if len(run_idx) >= 3:
                rs = float(v1_clips[run_idx[0]]['start'])
                re_t = float(v1_clips[run_idx[-1]]['start']) + float(v1_clips[run_idx[-1]]['duration'])
                glued = any(
                    a.get('track') != 'music' and float(a['start']) <= re_t and (float(a['start']) + float(a['duration'])) >= rs
                    for a in audio_list
                )
                if not glued:
                    unglued_bursts.append({'start': round(rs, 3), 'end': round(re_t, 3), 'clips': len(run_idx)})
            run_idx = []
    if len(run_idx) >= 3:
        rs = float(v1_clips[run_idx[0]]['start'])
        re_t = float(v1_clips[run_idx[-1]]['start']) + float(v1_clips[run_idx[-1]]['duration'])
        glued = any(
            a.get('track') != 'music' and float(a['start']) <= re_t and (float(a['start']) + float(a['duration'])) >= rs
            for a in audio_list
        )
        if not glued:
            unglued_bursts.append({'start': round(rs, 3), 'end': round(re_t, 3), 'clips': len(run_idx)})
    if unglued_bursts:
        warnings.append(f'{len(unglued_bursts)} rapid micro-cut burst(s) lack spanning SFX audio glue.')

    events = []
    for item in (plan.get('captions') or []) + (plan.get('overlays') or []):
        if isinstance(item, dict) and ('text' in item or 'recipe' in item or 'layers' in item):
            s0 = float(item.get('start') or 0.0)
            d0 = float(item.get('duration') or 0.0)
            if d0 > 0:
                events.append((s0, 1))
                events.append((s0 + d0, -1))
    events.sort(key=lambda pair: (pair[0], pair[1]))
    cur_txt, max_txt = 0, 0
    for _, delta in events:
        cur_txt += delta
        max_txt = max(max_txt, cur_txt)
    if max_txt >= 3:
        warnings.append(f'Up to {max_txt} concurrent text/overlay items detected; reduce simultaneous comprehension load.')

    luma_shocks = []
    for fa, fb in zip(frame_metrics or [], (frame_metrics or [])[1:]):
        dl = abs(float(fa['oklab_mean'][0]) - float(fb['oklab_mean'][0]))
        if dl > 0.35:
            t_mid = 0.5 * (float(fa['time']) + float(fb['time']))
            bridged = any(
                float(a['start']) <= t_mid - 0.35 and (float(a['start']) + float(a['duration'])) >= t_mid + 0.35
                for a in audio_list if a.get('track') != 'music'
            )
            if not bridged:
                luma_shocks.append({'time_a': fa['time'], 'time_b': fb['time'], 'delta_oklab_l': round(dl, 3)})
    if luma_shocks:
        warnings.append(f'{len(luma_shocks)} large Oklab luminance jump(s) (>0.35) lack an insert bridge or J/L audio lap.')

    orphan_bounces = []
    extreme_scale_jumps = []
    info_overlength = []
    slow_scale_stagnation = False
    ping_pong_multicam = []
    scales_tagged = [(i, (c.get('editorial') or {}).get('shot_scale')) for i, c in enumerate(v1_clips) if (c.get('editorial') or {}).get('shot_scale') in _SCALE_RANK]
    for (ia, sa), (ib, sb) in zip(scales_tagged, scales_tagged[1:]):
        if ib == ia + 1 and abs(_SCALE_RANK[sb] - _SCALE_RANK[sa]) >= 3:
            ed_b = v1_clips[ib].get('editorial') or {}
            if not v1_clips[ib].get('transition') and ed_b.get('role') not in ('hook', 'finale', 'action'):
                extreme_scale_jumps.append({'cut_index': ib, 'from': sa, 'to': sb})
    scene_runs = []
    for i, c in enumerate(v1_clips):
        sid = (c.get('editorial') or {}).get('scene_id')
        if sid is None:
            continue
        if scene_runs and scene_runs[-1][0] == sid:
            scene_runs[-1][1] += 1
        else:
            scene_runs.append([sid, 1, float(c['start'])])
    for j in range(1, len(scene_runs) - 1):
        if scene_runs[j][1] == 1 and scene_runs[j - 1][0] == scene_runs[j + 1][0] != scene_runs[j][0]:
            orphan_bounces.append({'scene': scene_runs[j][0], 'start': round(scene_runs[j][2], 3)})
    for i, c in enumerate(v1_clips):
        if (c.get('editorial') or {}).get('role') == 'info' and float(c['duration']) > 2.5:
            info_overlength.append({'clip_index': i, 'duration': round(float(c['duration']), 3)})
    slow_run = 0
    prev_sc = None
    for c in v1_clips:
        sc = (c.get('editorial') or {}).get('shot_scale')
        if float(c['duration']) >= 4.0 and sc and sc == prev_sc:
            slow_run += 1
            if slow_run >= 3:
                slow_scale_stagnation = True
        else:
            slow_run = 1 if (float(c['duration']) >= 4.0 and sc) else 0
        prev_sc = sc if float(c['duration']) >= 4.0 else None
    for i in range(len(v1_clips) - 2):
        ca, cb, cc = v1_clips[i], v1_clips[i + 1], v1_clips[i + 2]
        cam_a = (ca.get('editorial') or {}).get('camera_id')
        cam_b = (cb.get('editorial') or {}).get('camera_id')
        cam_c = (cc.get('editorial') or {}).get('camera_id')
        if cam_a and cam_b and cam_c and cam_a == cam_c != cam_b and max(float(ca['duration']), float(cb['duration']), float(cc['duration'])) < 1.2:
            ping_pong_multicam.append({'start': round(float(ca['start']), 3), 'cameras': [cam_a, cam_b, cam_c]})
    if orphan_bounces:
        warnings.append(f'{len(orphan_bounces)} orphan 1-shot spatial bounce(s) detected (group >=2-3 shots per scene).')
    if extreme_scale_jumps:
        warnings.append(f'{len(extreme_scale_jumps)} unmotivated 2-pole scale jump(s) (|delta_scale|>=3).')
    if info_overlength:
        warnings.append(f'{len(info_overlength)} info-tagged clip(s) exceed 2.5s; compress informational exposition.')
    if slow_scale_stagnation:
        warnings.append('Slow segment (>=4s holds) repeats identical shot_scale >=3 times; alternate WS/CU contrast.')
    if ping_pong_multicam:
        warnings.append(f'{len(ping_pong_multicam)} fast multicam ping-pong switch(es) (<1.2s) detected.')

    metronome_streak = 0
    if rhythm_alignment and len(rhythm_alignment.get('cuts') or []) >= 4:
        tol_ms = max(45.0, float(rhythm_alignment.get('frame_tolerance_ms') or 40.0))
        on_t = [float(x['cut_time']) for x in rhythm_alignment['cuts'] if float(x['delta_ms']) <= tol_ms]
        dts = [b - a for a, b in zip(on_t, on_t[1:])]
        cur = 1 if len(on_t) >= 2 else 0
        for idx in range(1, len(dts)):
            if abs(dts[idx] - dts[idx - 1]) <= 0.06:
                cur += 1
            else:
                cur = 2
            metronome_streak = max(metronome_streak, cur)
    if metronome_streak >= 4:
        warnings.append(f'Metronome fatigue: {metronome_streak} consecutive equal-stride beat cuts; add a loose breather pocket.')

    wall_of_sound = False
    for a in audio_list:
        if a.get('track') == 'music' and float(a['duration']) > 40.0:
            base_v = max(1e-4, float(a.get('volume', 1.0)))
            kfs = a.get('keyframes') or []
            if not any(float(k['value']) <= 0.5 * base_v for k in kfs):
                wall_of_sound = True
    if wall_of_sound:
        warnings.append('Music runs >40s continuously with no pause/dropout (>=-6dB dip); consider a rhythmic pause.')

    canvas_w = int((plan.get('canvas') or {}).get('width') or 1920)
    canvas_h = int((plan.get('canvas') or {}).get('height') or 1080)
    has_video_clip = any((probes.get(c['path']) or {}).get('kind') == 'video' for c in v1_clips)
    still_interleave = []
    low_res_clips = []
    for idx, c in enumerate(v1_clips):
        info = probes.get(c['path']) or {}
        kind = info.get('kind')
        if has_video_clip and kind == 'image':
            still_interleave.append({'clip_index': idx, 'path': Path(c['path']).name})
        w_px = int(info.get('width') or 0)
        h_px = int(info.get('height') or 0)
        if w_px > 0 and h_px > 0 and (w_px < int(canvas_w * 0.75) or h_px < int(canvas_h * 0.75)):
            low_res_clips.append({
                'clip_index': idx,
                'path': Path(c['path']).name,
                'width': w_px,
                'height': h_px,
                'canvas_width': canvas_w,
                'canvas_height': canvas_h,
            })
    if still_interleave:
        warnings.append(
            f'{len(still_interleave)} raw still image(s) interleaved directly into video main track (PPT-slideshow feel); '
            'redraw via Nano Banana 3 and animate into full-motion video instead.'
        )
    if low_res_clips:
        warnings.append(
            f'{len(low_res_clips)} main-track clip(s) are below 75% of canvas {canvas_w}x{canvas_h}; '
            'redraw low-res photos at 2.7K (nano3) or upscale natively (e.g. `gflow video upscale --scale 1080p`) before cutting.'
        )

    typo_qc = analyze_overlay_typography_hygiene(plan, plan_dir=plan_dir)
    warnings.extend(typo_qc['warnings'])
    dlg_qc = analyze_dialogue_boundary_qc(plan, plan_dir=plan_dir)
    warnings.extend(dlg_qc['warnings'])
    interleave_qc = analyze_subject_interleave_qc(plan, plan_dir=plan_dir)
    warnings.extend(interleave_qc['warnings'])

    advisory_notes = []
    v1_span_dur = max((float(c.get('start', 0.0)) + float(c.get('duration', 0.0)) for c in (v1_clips or [])), default=0.0)
    if len(v1_clips or []) == 1 and v1_span_dur >= 45.0:
        advisory_notes.append('single_flattened_long_clip_check_native_fcproj_workflow')
    return {
        'fps_drift_risks': fps_drift_risks,
        'opening_hook_hygiene': {'heavy_transitions_first_30s': heavy_open, 'desynced_overlay_pairs': desynced_pairs},
        'sfx_density': {'sfx_cue_count': len(sfx_items), 'sfx_spam_warning': sfx_spam, 'unglued_fast_bursts': unglued_bursts},
        'comprehension_load': {'max_concurrent_text': max_txt},
        'luma_shocks': luma_shocks,
        'shot_group_and_scale': {
            'orphan_scene_bounces': orphan_bounces,
            'extreme_scale_jumps': extreme_scale_jumps,
            'info_overlength': info_overlength,
            'slow_scale_stagnation': slow_scale_stagnation,
            'ping_pong_multicam': ping_pong_multicam,
        },
        'beat_groove': {'metronome_beat_streak': metronome_streak, 'metronome_fatigue': metronome_streak >= 4},
        'wall_of_sound_warning': wall_of_sound,
        'source_media_quality': {
            'still_photo_interleave': still_interleave,
            'low_res_upscale_clips': low_res_clips,
        },
        'typography_qc': typo_qc,
        'dialogue_boundary_qc': dlg_qc,
        'interleave_qc': interleave_qc,
        'advisory_notes': advisory_notes,
        'warnings': warnings,
    }


def _build_triage(strict_decode, overlaps, ai_residue_qc, audio_qc, visual_qc, connection_qc, caption_qc=None):
    """Classify findings into REV-15 4-tier rescue actions: trim / post_fix / keep / regenerate."""
    trim_items = []
    post_fix_items = []
    keep_items = []
    regen_items = []

    for key, status in (strict_decode or {}).items():
        if status != 'passed':
            regen_items.append({'severity': 'blocker', 'target': key, 'issue': 'strict_decode_failed'})
    if overlaps:
        regen_items.append({
            'severity': 'blocker',
            'target': 'plan',
            'issue': 'source_interval_overlaps',
            'count': len(overlaps),
        })

    if ai_residue_qc and ai_residue_qc.get('status') != 'not_applicable':
        scanned = int(ai_residue_qc.get('scanned_frames') or 0)
        head_f = int(ai_residue_qc.get('head_freeze_frames') or 0)
        tail_f = int(ai_residue_qc.get('tail_freeze_frames') or 0)
        if 4 <= head_f < scanned:
            trim_items.append({
                'severity': 'minor',
                'kind': 'head_freeze',
                'frames': head_f,
                'suggested_in_s': ai_residue_qc.get('safe_in_s'),
                'action': f'trim head to >= {ai_residue_qc.get("safe_in_s")}s',
            })
        if 4 <= tail_f < scanned:
            trim_items.append({
                'severity': 'minor',
                'kind': 'tail_freeze',
                'frames': tail_f,
                'suggested_out_s': ai_residue_qc.get('safe_out_s'),
                'action': f'trim tail to <= {ai_residue_qc.get("safe_out_s")}s',
            })
        for item in ai_residue_qc.get('residue_frames', []):
            trim_items.append({
                'severity': 'minor',
                'kind': 'ai_residue_frame',
                'time_s': item['time_s'],
                'frame': item['frame'],
                'span_frames': item['span_frames'],
                'action': (
                    '仅边缘轻微残帧可安全剪除；若为错人错物、肢体/口型/时空因果异常或群演僵直等结构性穿帮，'
                    '严禁放大裁切或遮挡，须回源定向重拍受影响镜头（正常静态片尾不判重生，不自动付费）'
                ),
            })
        for item in ai_residue_qc.get('blend_cut_frames', []):
            trim_items.append({
                'severity': 'minor',
                'kind': 'ai_blend_cut_frame',
                'time_s': item['time_s'],
                'frame': item['frame'],
                'action': 'trim >=1 frame inside internal AI cut boundary',
            })
        for item in ai_residue_qc.get('half_black_frames', []):
            post_fix_items.append({
                'severity': 'major',
                'kind': 'half_black_edge_frame',
                'time_s': item['time_s'],
                'side': item['side'],
                'action': '仅边缘极窄黑边可安全微裁或剪去异常帧；若主体构图受损或属生成硬伤，须回源定向重拍而非强行放大遮盖',
            })
        if ai_residue_qc.get('internal_cuts'):
            rev_cut_frames = {
                int(c.get('frame'))
                for c in (((connection_qc or {}).get('export_observed_cuts') or {}).get('untransitioned_review_cuts') or [])
                if isinstance(c, dict) and c.get('frame') is not None
            }
            kept_internal = [
                c for c in ai_residue_qc['internal_cuts']
                if not (isinstance(c, dict) and c.get('frame') in rev_cut_frames)
            ]
            if kept_internal:
                keep_items.append({
                    'severity': 'note',
                    'kind': 'internal_cuts_detected',
                    'count': len(kept_internal),
                    'action': 'keep if clean; verify in/out cuts stay >=1 frame clear of internal cut boundaries',
                })

    if visual_qc:
        if visual_qc.get('blowout_frames'):
            post_fix_items.append({
                'severity': 'minor',
                'kind': 'highlight_blowout',
                'count': len(visual_qc['blowout_frames']),
                'action': 'pull highlights down or trim overexposed tail frames',
            })
        if visual_qc.get('black_frames'):
            trim_items.append({
                'severity': 'minor',
                'kind': 'near_black_frames',
                'count': len(visual_qc['black_frames']),
                'action': 'trim black frames',
            })
        if (visual_qc.get('font_glyphs') or {}).get('missing'):
            post_fix_items.append({
                'severity': 'major',
                'kind': 'missing_font_glyphs',
                'count': len(visual_qc['font_glyphs']['missing']),
                'action': 'switch subtitle/overlay font to full CJK fallback before export',
            })

    if audio_qc:
        if not audio_qc.get('pass_qc', True):
            post_fix_items.append({
                'severity': 'major',
                'kind': 'loudness_or_peak',
                'action': 'run audio-master within +-1 LU target and <= -1 dBTP true peak',
            })
        if audio_qc.get('hf_transient_spikes'):
            post_fix_items.append({
                'severity': 'minor',
                'kind': 'hf_transient_spikes',
                'count': len(audio_qc['hf_transient_spikes']),
                'times': [s['time_s'] for s in audio_qc['hf_transient_spikes'][:6]],
                'action': 'listen at 1x speed to confirm >3.5kHz transients are not mismatched crunch SFX',
            })
        notes = set(audio_qc.get('advisory_notes') or [])
        if 'narrow_or_mono_stereo' in notes or 'high_quiet_gap_ratio' in notes:
            post_fix_items.append({
                'severity': 'minor',
                'kind': 'soundstage_thin_or_dry',
                'advisory_notes': sorted(notes),
                'action': 'add stereo CC0 ambience/BGM bed and L/J-cut dialogue overlap',
            })

    if connection_qc and connection_qc.get('warnings'):
        exp_rev_cuts = ((connection_qc.get('export_observed_cuts') or {}).get('untransitioned_review_cuts') or [])
        if exp_rev_cuts:
            post_fix_items.append({
                'severity': 'major',
                'kind': 'untransitioned_export_cut',
                'count': len(exp_rev_cuts),
                'times': [c['time_s'] for c in exp_rev_cuts[:8]],
                'action': '复核成片无光学转场跳变（含源片内切镜与角标下硬切）：确属有意硬切须连看确认，否则补做转场/柔化过渡',
            })
        post_fix_items.append({
            'severity': 'minor',
            'kind': 'cut_connections',
            'warnings': connection_qc['warnings'],
            'action': 'review bare hard cuts for J/L audio bridge or visual reaction anchor',
        })

    if caption_qc and caption_qc.get('frame_collisions'):
        post_fix_items.append({
            'severity': 'major',
            'kind': 'graphic_caption_frame_collision',
            'count': len(caption_qc['frame_collisions']),
            'action': 'snap graphic captions to frame grid with >=1 frame gap between adjacent items on the same track',
        })
    if caption_qc and caption_qc.get('stroke_swallow_risks'):
        post_fix_items.append({
            'severity': 'major',
            'kind': 'graphic_caption_stroke_swallow',
            'count': len(caption_qc['stroke_swallow_risks']),
            'action': 'use bold=True with thin stroke_width (<=1.2px) or border=False + shadow=True so stroke never swallows white fill',
        })

    if regen_items:
        recommended = 'regenerate'
    elif post_fix_items and trim_items:
        recommended = 'trim_and_post_fix'
    elif trim_items:
        recommended = 'trim'
    elif post_fix_items:
        recommended = 'post_fix'
    else:
        recommended = 'keep'

    return {
        'trim': trim_items,
        'post_fix': post_fix_items,
        'keep': keep_items,
        'regenerate': regen_items,
        'recommended_action': recommended,
    }


def run_audit(args):
    plan_path = Path(os.path.expanduser(os.path.expandvars(str(args.plan)))).resolve()
    if not plan_path.is_file():
        raise ValueError(f'Plan file does not exist: {plan_path}')
    overlap_tol = core.number(args.overlap_tolerance, 'overlap_tolerance', 0.0, 1.0)
    sheet_frames = int(args.sheet_frames)
    if not 4 <= sheet_frames <= 120:
        raise ValueError(f'--sheet-frames must be in [4, 120], got {sheet_frames}')
    inspect_max = int(getattr(args, 'inspect_max', 24))
    if not 1 <= inspect_max <= 360:
        raise ValueError(f'--inspect-max must be in [1, 360], got {inspect_max}')
    raw_dense_step = getattr(args, 'dense_step', None)
    dense_step = core.number(raw_dense_step, 'dense_step', 0.05, 10.0) if raw_dense_step is not None else None
    raw_review_fps = getattr(args, 'review_fps', None)
    review_fps = core.number(raw_review_fps, 'review_fps', 1.0, 30.0) if raw_review_fps is not None else DEFAULT_REVIEW_FPS

    export_path = None
    if args.export:
        export_path = Path(os.path.expanduser(os.path.expandvars(str(args.export)))).resolve()
        if not export_path.is_file():
            raise ValueError(f'Export media file does not exist: {export_path}')

    build_dir = None
    if args.build_dir:
        build_dir = Path(os.path.expanduser(os.path.expandvars(str(args.build_dir)))).resolve()
        if not build_dir.is_dir():
            raise ValueError(f'Build directory does not exist: {build_dir}')

    if args.contact_sheet and export_path is None:
        raise ValueError('--contact-sheet requires --export <media_file>')
    if getattr(args, 'visual_qc', False) and export_path is None:
        raise ValueError('--visual-qc requires --export <media_file>')
    if getattr(args, 'motion_review', False) and export_path is None:
        raise ValueError('--motion-review requires --export <media_file>')
    if getattr(args, 'review_sheets', False) and export_path is None:
        raise ValueError('--review-sheets requires --export <media_file>')
    if getattr(args, 'inspect_frames', False) and export_path is None:
        raise ValueError('--inspect-frames requires --export <media_file>')
    if dense_step is not None and export_path is None:
        raise ValueError('--dense-step requires --export <media_file>')
    if getattr(args, 'viral_pacing', False) and export_path is None:
        raise ValueError('--viral-pacing requires --export <media_file>')

    out_cand = Path(args.out).resolve()
    if out_cand.exists() or out_cand.is_symlink():
        raise ValueError(f'Output directory already exists; choose a new directory: {args.out}')

    plan, probes, plan_warnings = core.validate_plan(plan_path)
    font_glyphs = _check_font_glyphs(plan, extra_font_path=getattr(args, 'font_check', None))
    v1_clips, overlaps = _check_source_overlaps(plan, probes, overlap_tol)
    duplicate_sources = _check_duplicate_source_files(plan, probes)

    rhythm_alignment = None
    if args.beats:
        rhythm_alignment = _check_rhythm_alignment(plan, v1_clips, args.beats)

    strict_decode = {}
    attention_reasons = []
    if plan.get('clips') and not v1_clips:
        attention_reasons.append(
            f'Main track {main_track(plan)!r} has no clips, so cut, pacing, rhythm and connection checks see 0 cuts; '
            'set plan "main_track" to the track that carries the shots.')
    export_probe = None
    audio_qc = None

    if export_path is not None:
        export_probe = core.probe(export_path)
        export_probe['sha256'] = file_hash.sha256(export_path)
        export_probe['bytes'] = export_path.stat().st_size
        dec_status, dec_err = _strict_decode(export_path)
        strict_decode['export'] = dec_status
        if dec_status != 'passed':
            attention_reasons.append(f'Export strict decode failed: {dec_err}')

        if export_probe.get('has_audio'):
            preset_cfg = audio_master.PRESETS[args.preset]
            pcm = audio_master.measure_pcm_stats(export_path)
            ebur = audio_master._measure_ebur128(
                export_path,
                i_target=preset_cfg['target_lufs'],
                tp_target=preset_cfg['true_peak'],
                lra_target=preset_cfg['lra'],
            )
            before_i = ebur['integrated_lufs']
            tp = ebur['true_peak_dbtp']
            clipped = pcm['full_scale_clipped_samples']
            ultra_quiet = before_i is None or before_i < -70.0
            i_ok = (not ultra_quiet) and abs(before_i - preset_cfg['target_lufs']) <= 1.5
            tp_ok = tp is not None and tp <= preset_cfg['true_peak'] + 0.3
            clip_ok = clipped == 0
            qc_warnings = []
            if ultra_quiet:
                qc_warnings.append('Exported audio integrated loudness is below -70 LUFS (near-silent).')
            elif not i_ok:
                qc_warnings.append(f'Loudness {before_i:+.2f} LUFS deviates >1.5 LU from {args.preset} target ({preset_cfg["target_lufs"]:+.1f}).')
            if not tp_ok:
                qc_warnings.append(f'True peak {tp} dBTP exceeds limit {preset_cfg["true_peak"]}.')
            if not clip_ok:
                qc_warnings.append(f'Detected {clipped} full-scale clipped PCM samples.')
            audio_advisories = []
            if pcm.get('channels', 1) >= 2 and pcm.get('stereo_width', 0.0) < 0.05:
                audio_advisories.append('narrow_or_mono_stereo')
            if pcm.get('quiet_ratio_pct', 0.0) > 25.0:
                audio_advisories.append('high_quiet_gap_ratio')
            if pcm.get('hf_transient_spikes'):
                audio_advisories.append('hf_transient_spikes_detected')
            audio_qc = {
                'preset': args.preset,
                'targets': preset_cfg,
                'integrated_lufs': before_i,
                'true_peak_dbtp': tp,
                'lra_lu': ebur['lra_lu'],
                'pcm': pcm,
                'stereo_width': pcm.get('stereo_width', 0.0),
                'quiet_ratio_pct': pcm.get('quiet_ratio_pct', 0.0),
                'hf_transient_spikes': pcm.get('hf_transient_spikes', []),
                'advisory_notes': audio_advisories,
                'pass_qc': bool(i_ok and tp_ok and clip_ok),
                'warnings': qc_warnings,
            }
            if not audio_qc['pass_qc']:
                attention_reasons.extend(qc_warnings)

    if build_dir is not None:
        ov_root = build_dir / 'overlays'
        if ov_root.is_dir():
            for mov in sorted(ov_root.glob('*/*.mov')):
                rel_key = mov.relative_to(build_dir).as_posix()
                dec_status, dec_err = _strict_decode(mov)
                strict_decode[rel_key] = dec_status
                if dec_status != 'passed':
                    attention_reasons.append(f'Overlay {rel_key} strict decode failed: {dec_err}')

    if overlaps:
        attention_reasons.append(f'Detected {len(overlaps)} duplicate source interval overlap(s) on primary video track.')
    if rhythm_alignment and rhythm_alignment['v1_cuts_checked'] > 0:
        r_tol = max(25.0, rhythm_alignment['frame_tolerance_ms'])
        if rhythm_alignment['median_delta_ms'] > r_tol:
            attention_reasons.append(
                f'Median V1 cut delta ({rhythm_alignment["median_delta_ms"]} ms) exceeds tolerance ({r_tol:.1f} ms).'
            )

    spans = (
        [float(c['start']) + float(c['duration']) for c in plan.get('clips', [])]
        + [float(a['start']) + float(a['duration']) for a in plan.get('audio', [])]
        + [float(o['start']) + float(o['duration']) for o in plan.get('overlays', [])]
    )
    timeline_dur = round(max([0.0] + spans), 4)
    plan_stats = {
        'duration_s': timeline_dur,
        'canvas': plan['canvas'],
        'total_clips': len(plan.get('clips', [])),
        'main_track': main_track(plan),
        'v1_cuts': len(v1_clips),
        'audio_items': len(plan.get('audio', [])),
        'overlays': len(plan.get('overlays', [])),
        'composites': len(plan.get('composites', [])),
        'captions': len(plan.get('captions', [])),
        'lut_graded_clips': sum(1 for c in plan.get('clips', []) if isinstance(c.get('grading'), dict) and ('lut' in c['grading'] or 'look' in c['grading'])),
        'variable_speed_clips': sum(1 for c in plan.get('clips', []) if abs(float(c.get('speed', 1.0)) - 1.0) > 1e-4),
        'beat_marks': sum(len(a.get('beat_marks', [])) for a in plan.get('audio', [])),
    }

    out_dir = core.new_directory(out_cand)
    contact_sheet = None
    cut_boundaries = None
    motion_qc = None
    motion_review = None
    review_sheets = None
    ai_residue_qc = None
    inspect_frames = None
    frame_metrics = []
    if export_path is not None and export_probe and export_probe.get('has_video'):
        eff_dur = export_probe.get('duration') or timeline_dur
        motion_qc = _analyze_motion_qc(export_path, v1_clips, eff_dur, sample_fps=review_fps)
        if motion_qc and motion_qc.get('mid_black_flashes'):
            intent_windows = []
            for win in (plan.get('impact_flash_windows') or []):
                if isinstance(win, dict) and 'start' in win and 'end' in win:
                    intent_windows.append((float(win['start']), float(win['end'])))
            for c in (plan.get('clips') or []):
                if not isinstance(c, dict):
                    continue
                sfx_list = c.get('shader_fx') or []
                if any(
                    isinstance(fx, dict) and fx.get('preset') in ('wushan_hitstop_impact', 'impact_flash_invert')
                    for fx in sfx_list
                ):
                    cs = float(c.get('start', 0.0))
                    cd = float(c.get('duration', 0.0))
                    intent_windows.append((cs, cs + cd))
            kept_blacks = []
            intentional_blacks = []
            for mb in motion_qc['mid_black_flashes']:
                mb_s = float(mb['start'])
                mb_e = float(mb['end'])
                mb_dur = max(0.0, mb_e - mb_s)
                in_intent = mb_dur <= 0.25 and any(
                    (ws - 0.12) <= mb_s and mb_e <= (we + 0.12)
                    for ws, we in intent_windows
                )
                if in_intent:
                    intentional_blacks.append(mb)
                else:
                    kept_blacks.append(mb)
            motion_qc['mid_black_flashes'] = kept_blacks
            motion_qc['intentional_impact_flashes'] = intentional_blacks
            if intentional_blacks and 'advisory_notes' in motion_qc:
                motion_qc['advisory_notes'] = [
                    n for n in motion_qc['advisory_notes'] if not n.endswith('_mid_black_flash_detected')
                ]
                if kept_blacks:
                    motion_qc['advisory_notes'].append(f'{len(kept_blacks)}_mid_black_flash_detected')
        ai_residue_qc = _filter_intentional_overlay_residue(media_qc.scan_ai_residue(export_path), plan)
        if ai_residue_qc.get('residue_frames'):
            r_times = ', '.join(f'{x["time_s"]:.2f}s' for x in ai_residue_qc['residue_frames'][:4])
            attention_reasons.append(f'Detected {len(ai_residue_qc["residue_frames"])} AI residue flash frame span(s) at {r_times}.')
        if ai_residue_qc.get('blend_cut_frames'):
            b_times = ', '.join(f'{x["time_s"]:.2f}s' for x in ai_residue_qc['blend_cut_frames'][:4])
            attention_reasons.append(f'Detected {len(ai_residue_qc["blend_cut_frames"])} AI internal cut blend frame(s) at {b_times}.')
        if ai_residue_qc.get('half_black_frames'):
            h_times = ', '.join(f'{x["time_s"]:.2f}s({x["side"]})' for x in ai_residue_qc['half_black_frames'][:4])
            attention_reasons.append(f'Detected {len(ai_residue_qc["half_black_frames"])} half-black edge frame(s) at {h_times}.')
        if motion_qc and motion_qc.get('mid_black_flashes'):
            mb_times = ', '.join(f'{x["start"]:.2f}s' for x in motion_qc['mid_black_flashes'][:4])
            attention_reasons.append(
                f'Detected {len(motion_qc["mid_black_flashes"])} unexpected mid-video black flash frame(s) at {mb_times} '
                '(check transition/xfade bugs such as FFmpeg 8 zoomin).'
            )
        if args.contact_sheet:
            contact_sheet = _build_contact_sheet(
                export_path, v1_clips, eff_dur,
                sheet_frames, out_dir / 'qc_contact_sheet.jpg', metrics_out=frame_metrics,
            )
            if len(v1_clips) > 1:
                cut_boundaries = _build_cut_boundaries_check(export_path, v1_clips, eff_dur, out_dir)
        elif getattr(args, 'visual_qc', False):
            _, frame_metrics = _inspect_sampled_frames(
                export_path, v1_clips, eff_dur,
                sheet_frames, out_dir / '_tmp_visual_qc',
            )
        if getattr(args, 'motion_review', False) or getattr(args, 'review_sheets', False):
            review_sheets = _build_per_second_review_sheets(
                export_path, eff_dur, out_dir, review_fps=review_fps,
            )
        if getattr(args, 'motion_review', False):
            motion_review = _build_motion_review_artifacts(
                export_path, v1_clips, eff_dur, out_dir, bool(export_probe.get('has_audio')),
                review_fps=review_fps, review_sheets=review_sheets,
            )

    blowout_frames = [m for m in frame_metrics if m['is_blowout']]
    black_frames = [m for m in frame_metrics if m['is_black']]
    flat_frames = [m for m in frame_metrics if m['is_flat'] and not m['is_black']]
    vqc_warnings = []
    if blowout_frames:
        times_str = ', '.join(f'{m["time"]:.2f}s({m["highlight_clip_ratio"]:.0%})' for m in blowout_frames[:4])
        vqc_warnings.append(f'Highlight clipping blowout detected at {times_str}.')
    if black_frames:
        times_str = ', '.join(f'{m["time"]:.2f}s' for m in black_frames[:4])
        vqc_warnings.append(f'Near-black frame detected at {times_str}.')
    if font_glyphs['missing']:
        first_m = font_glyphs['missing'][0]
        vqc_warnings.append(f'Font missing glyphs in {first_m["source"]}: {", ".join(first_m["missing_chars"])}.')
    if cut_boundaries and cut_boundaries.get('shocks'):
        c_times = ', '.join(f'{s["cut_time"]:.2f}s(dE={s["delta_oklab"]:.2f})' for s in cut_boundaries['shocks'][:4])
        vqc_warnings.append(f'Cut-boundary day/night or color jump detected at {c_times}; review cut_boundaries.jpg.')
    # Audit referenced 3D .cube LUT files for zombie-lip split / corpse-desat / fried-orange skin
    lut_skin_qc = []
    seen_luts = set()
    for clip in plan.get('clips', []):
        gr = clip.get('grading')
        if not isinstance(gr, dict):
            continue
        for key in ('lut', 'look', 'input_lut'):
            spec = gr.get(key)
            if not (isinstance(spec, str) and spec.lower().endswith('.cube')):
                continue
            cand = Path(spec)
            if not cand.is_absolute():
                cand = (plan_path.parent / cand).resolve()
            if cand.is_file() and str(cand) not in seen_luts:
                seen_luts.add(str(cand))
                import motion_flow
                res = motion_flow.audit_cube_lut(cand)
                lut_skin_qc.append(res)
                if not res['pass_qc']:
                    for w_msg in res['warnings']:
                        vqc_warnings.append(f'LUT skin safety warning ({cand.name}): {w_msg}')
    attention_reasons.extend(vqc_warnings)

    oklab_deltas = []
    for fa, fb in zip(frame_metrics, frame_metrics[1:]):
        la, aa, ba = fa['oklab_mean']
        lb, ab, bb = fb['oklab_mean']
        oklab_deltas.append(round(((la - lb) ** 2 + (aa - ab) ** 2 + (ba - bb) ** 2) ** 0.5, 4))

    def _med(vals):
        s = sorted(vals)
        return round(s[len(s) // 2], 1) if s else 0.0

    scope_summary = {
        'median_p05': _med([m['luma_p05'] for m in frame_metrics]),
        'median_p50': _med([m['luma_p50'] for m in frame_metrics]),
        'median_p95': _med([m['luma_p95'] for m in frame_metrics]),
        'low_contrast_frames': sum(1 for m in frame_metrics if m.get('luma_dynamic_range', 255.0) < 42.0),
    }
    visual_qc = {
        'sampled_frames': len(frame_metrics),
        'max_highlight_clip_ratio': round(max((m['highlight_clip_ratio'] for m in frame_metrics), default=0.0), 4),
        'max_near_black_ratio': round(max((m['near_black_ratio'] for m in frame_metrics), default=0.0), 4),
        'max_adjacent_oklab_delta': round(max(oklab_deltas, default=0.0), 4),
        'scope_summary': scope_summary,
        'blowout_frames': blowout_frames,
        'black_frames': black_frames,
        'flat_frames': flat_frames,
        'font_glyphs': font_glyphs,
        'lut_skin_qc': lut_skin_qc,
        'pass_qc': not (blowout_frames or black_frames or font_glyphs['missing'] or any(not r['pass_qc'] for r in lut_skin_qc)),
        'warnings': vqc_warnings,
    }
    pacing_qc = _analyze_pacing_qc(v1_clips, plan)
    connection_qc = _analyze_connection_qc(
        plan, v1_clips, (motion_qc or {}).get('cut_continuity'), ai_residue_qc=ai_residue_qc,
    )
    attention_reasons.extend(connection_qc['warnings'])
    ambience_loop_qc = revision_review.analyze_ambience_loop_qc(plan, probes, export_probe=export_probe)
    attention_reasons.extend(ambience_loop_qc.get('warnings') or [])
    caption_qc = _analyze_caption_qc(plan)
    if caption_qc['frame_collisions']:
        first_c = caption_qc['frame_collisions'][0]
        attention_reasons.append(
            f'Detected {len(caption_qc["frame_collisions"])} graphic caption frame-rounding collision(s) '
            f'(e.g. track {first_c["track"]} #{first_c["index_a"]}->#{first_c["index_b"]} '
            f'f{first_c["end_frame_a"]} vs f{first_c["start_frame_b"]}).'
        )
    if caption_qc['ignored_font_path_indices']:
        attention_reasons.append(
            f'Detected {len(caption_qc["ignored_font_path_indices"])} graphic caption(s) setting font_path without font=; '
            'FilmCraft graphics.newText ignores font_path and falls back to default font — set explicit font= and font_style/bold.'
        )
    if caption_qc['stroke_swallow_risks']:
        first_sw = caption_qc['stroke_swallow_risks'][0]
        attention_reasons.append(
            f'Detected {len(caption_qc["stroke_swallow_risks"])} graphic caption(s) with heavy stroke_width={first_sw["stroke_width"]}px '
            f'on size={first_sw["size"]}px (max recommended {first_sw["max_recommended_stroke"]}px).'
        )

    if export_path is not None and export_probe and export_probe.get('has_video'):
        eff_dur = float(export_probe.get('duration') or timeline_dur or 0.0)
        inspect_targets = []
        if ai_residue_qc:
            for item in ai_residue_qc.get('residue_frames', []):
                inspect_targets.append((item['time_s'], 'ai_residue'))
            for item in ai_residue_qc.get('blend_cut_frames', []):
                inspect_targets.append((item['time_s'], 'blend_cut'))
            for item in ai_residue_qc.get('half_black_frames', []):
                inspect_targets.append((item['time_s'], f'half_black_{item["side"]}'))
        for m in blowout_frames:
            inspect_targets.append((m['time'], 'blowout'))
        for m in black_frames:
            inspect_targets.append((m['time'], 'near_black'))
        if motion_qc:
            for item in motion_qc.get('mid_black_flashes', []):
                inspect_targets.append((item['start'], 'mid_black_flash'))
        if getattr(args, 'inspect_frames', False) or dense_step is not None:
            step = dense_step if dense_step is not None else 0.5
            t_cur = 0.0
            while t_cur <= max(0.0, eff_dur - 0.01):
                inspect_targets.append((round(t_cur, 3), f'dense_{step:.2g}s'))
                t_cur += step
        if inspect_targets:
            inspect_frames = _export_inspect_frames(export_path, out_dir, inspect_targets, inspect_max, eff_dur)

    triage = _build_triage(strict_decode, overlaps, ai_residue_qc, audio_qc, visual_qc, connection_qc, caption_qc)
    editorial_qc = _analyze_editorial_qc(
        plan, v1_clips, probes, visual_qc, pacing_qc, connection_qc, audio_qc, frame_metrics,
        rhythm_alignment=rhythm_alignment, plan_dir=plan_path.parent,
    )
    if not editorial_qc['typography_qc']['pass_typography_qc']:
        attention_reasons.append(
            f"Detected {len(editorial_qc['typography_qc']['web_ui_chrome_issues'])} AI web-UI overlay chrome issue(s); "
            'replace rounded bordered cards/accent-bar boxes/pills/cliche eyebrows with borderless print typography.'
        )
    if editorial_qc['interleave_qc']['pass_interleave_qc'] is False:
        for w_msg in editorial_qc['interleave_qc']['warnings']:
            if w_msg not in attention_reasons:
                attention_reasons.append(w_msg)
    dlg_b_qc = editorial_qc.get('dialogue_boundary_qc') or {}
    for w_msg in (dlg_b_qc.get('warnings') or []):
        if w_msg not in attention_reasons:
            attention_reasons.append(w_msg)
    speech_pace_qc = _analyze_speech_pace_qc(
        plan, probes=probes, export_probe=export_probe, transcript_path=getattr(args, 'transcript', None),
    )
    for w_msg in (speech_pace_qc.get('warnings') or []):
        if w_msg not in attention_reasons:
            attention_reasons.append(w_msg)
    profile_name = getattr(args, 'profile', None) or plan.get('style_profile')
    if profile_name:
        import style_profiles
        p_qc = style_profiles.evaluate_plan_against_profile(
            plan, profile_name, caption_qc=caption_qc, visual_qc=visual_qc,
            editorial_qc=editorial_qc, duplicate_sources=duplicate_sources,
            connection_qc=connection_qc, plan_dir=plan_path.parent,
        )
        editorial_qc['profile_qc'] = p_qc
        editorial_qc['warnings'].extend(p_qc['warnings'])
        if not p_qc.get('pass_profile_qc', True):
            for w in p_qc.get('warnings') or []:
                if w not in attention_reasons:
                    attention_reasons.append(w)

    review_gate = _build_review_gate(
        export_path, export_probe, review_sheets, ai_residue_qc, visual_qc, cut_boundaries, motion_qc,
        connection_qc=connection_qc,
        speech_pace_qc=speech_pace_qc,
        ambience_loop_qc=ambience_loop_qc,
        profile_name=profile_name,
        build_dir=Path(args.build_dir).resolve() if getattr(args, 'build_dir', None) else None,
        out_dir=out_dir,
        blooper_report=getattr(args, 'blooper_report', None),
        vlm_report=getattr(args, 'vlm_report', None),
        require_cloud_review=bool(getattr(args, 'require_cloud_review', False)),
    )
    attention_reasons.extend(review_gate['warnings'])

    viral_pacing_qc = None
    if getattr(args, 'viral_pacing', False) and export_path is not None:
        viral_pacing_qc = _analyze_viral_pacing_qc(
            export_path, export_probe, plan,
            style_mode=str(getattr(args, 'viral_style', None) or 'viral_narrative'),
            transcript_path=getattr(args, 'transcript', None),
        )
        attention_reasons.extend(viral_pacing_qc['warnings'])

    import knowledge_router
    knowledge_review = knowledge_router.route_knowledge(
        style_profile=profile_name,
        plan=plan,
        stage='review',
        include_per_shot=False,
        project_dir=plan_path.parent,
    )

    try:
        import edit_review
        edit_review_summary = edit_review.build_edit_review(
            plan=plan,
            probes=probes,
            plan_path=plan_path,
            build_dir=build_dir,
            export_probe=export_probe,
            strict_decode=strict_decode,
            editorial_qc=editorial_qc,
            visual_qc=visual_qc,
            audio_qc=audio_qc,
            motion_qc=motion_qc,
            review_gate=review_gate,
            profile_name=profile_name,
            knowledge_review=knowledge_review,
        )
    except Exception as exc:
        edit_review_summary = {
            'schema': 'openedit.edit_review.v1',
            'status': 'degraded',
            'error': type(exc).__name__,
            'items': [],
        }

    try:
        import creative_review
        bv = edit_review_summary.get('build_verification') if isinstance(edit_review_summary, dict) else {}
        creative_review_summary = creative_review.build_creative_review(
            plan=plan,
            probes=probes,
            plan_path=plan_path,
            connection_qc=connection_qc,
            caption_qc=caption_qc,
            visual_qc=visual_qc,
            editorial_qc=editorial_qc,
            audio_qc=audio_qc,
            speech_pace_qc=speech_pace_qc,
            build_dir=build_dir,
            audit_out_dir=out_dir,
            inspect_frames=inspect_frames,
            export_probe=export_probe,
            strict_decode=strict_decode,
            transcript_path=getattr(args, 'transcript', None),
            profile_name=profile_name,
            is_draft=bool((bv or {}).get('is_draft')),
            export_scale=(bv or {}).get('export_scale'),
            ambience_loop_qc=ambience_loop_qc,
            has_export=(export_path is not None),
        )
        for msg in list(creative_review_summary.get('hard_blockers') or []):
            if msg not in attention_reasons:
                attention_reasons.append(msg)
        rr_sum = creative_review_summary.get('revision_review') if isinstance(creative_review_summary.get('revision_review'), dict) else {}
        for msg in list(rr_sum.get('warnings') or []):
            if msg not in attention_reasons:
                attention_reasons.append(msg)
    except Exception as exc:
        err_msg = f'creative_review 降级失败：{type(exc).__name__}'
        creative_review_summary = {
            'schema': 'openedit.creative_review.v1',
            'status': 'degraded',
            'delivery_ready': False,
            'release_stage': 'blocked',
            'error': type(exc).__name__,
            'hard_blockers': [err_msg],
        }
        if err_msg not in attention_reasons:
            attention_reasons.append(err_msg)

    if isinstance(edit_review_summary, dict) and edit_review_summary.get('status') == 'degraded':
        er_err = f'edit_review 降级失败：{edit_review_summary.get("error") or "unknown"}'
        if er_err not in attention_reasons:
            attention_reasons.append(er_err)
    attention_reasons = list(dict.fromkeys(attention_reasons))

    sound_c = creative_review_summary.get('sound_completeness') if isinstance(creative_review_summary.get('sound_completeness'), dict) else {}
    sc_clips = [c for c in (sound_c.get('clips') or []) if isinstance(c, dict)]
    sc_verified = sum(1 for c in sc_clips if c.get('status') == 'transcript_verified')
    vis_sampled = int((visual_qc or {}).get('sampled_frames') or 0) if isinstance(visual_qc, dict) else 0
    if not isinstance(visual_qc, dict):
        vis_status = 'not_run'
    elif visual_qc.get('pass_qc') is False:
        vis_status = 'failed'
    elif vis_sampled == 0:
        vis_status = 'not_run'
    else:
        vis_status = 'passed'
    cap_total = int((caption_qc or {}).get('total_captions') or 0) if isinstance(caption_qc, dict) else 0
    if not isinstance(caption_qc, dict):
        cap_status = 'not_run'
    elif cap_total == 0:
        cap_status = 'not_applicable'
    else:
        cap_status = 'passed' if caption_qc.get('pass_qc') else 'failed'

    evidence_summary = {
        'technical_checks': {
            'strict_decode': strict_decode if strict_decode else 'not_run',
            'audio_qc': ('passed' if audio_qc.get('pass_qc') else 'failed') if isinstance(audio_qc, dict) else 'not_run',
            'visual_qc': vis_status,
            'visual_sampled_frames': vis_sampled,
            'caption_qc': cap_status,
            'dialogue_boundary_qc': {
                'status': dlg_b_qc.get('status'),
                'eligible_cues': dlg_b_qc.get('eligible_cues', 0),
                'checked_cues': dlg_b_qc.get('checked_cues', 0),
                'skipped_cues': len(dlg_b_qc.get('skipped_cues') or []),
            },
            'speech_retime': (creative_review_summary.get('speech_retime_qc') or {}).get('status', 'not_run'),
            'ambience_loop_qc': ambience_loop_qc.get('status', 'not_run'),
            'export_observed_cuts': (connection_qc.get('export_observed_cuts') or {}).get('status', 'not_run'),
            'shot_density_qc': ((creative_review_summary.get('revision_review') or {}).get('shot_density_motion') or {}).get('status', 'not_run'),
            'av_alignment_qc': ((creative_review_summary.get('revision_review') or {}).get('av_alignment') or {}).get('status', 'not_run'),
            'cloud_review': review_gate.get('cloud_review_status', 'unverified'),
        },
        'transcript_asr': {
            'binding': sound_c.get('transcript_binding', 'none'),
            'asr_segments_checked': int(((speech_pace_qc.get('asr_metrics') or {}).get('segments_checked')) or 0),
            'required_speech_clips_checked': len(sc_clips),
            'required_speech_verified_clips': sc_verified,
            'speech_pace_source': speech_pace_qc.get('evidence_source'),
            'speech_pace_status': speech_pace_qc.get('status'),
            'transcript_density_available': bool(speech_pace_qc.get('transcript_density_available')),
            'retime_verified': False,
        },
        'machine_visual_artifacts': {
            'contact_sheet_generated': bool(contact_sheet),
            'review_sheets_count': int((review_sheets or {}).get('sheet_count') or 0),
            'inspect_frames_count': len((inspect_frames or {}).get('frames') or []),
            'flagged_seconds': list(review_gate.get('flagged_seconds') or []),
            'note': '仅代表已生成本地审片图与机器指标，不代表已完成人工目视核验。',
        },
        'human_visual_inspection': 'unverified',
        'human_audio_listening': 'unverified',
        'continuous_audiovisual_playback': 'unverified',
        'user_final_acceptance': 'unverified',
        'release_stage': creative_review_summary.get('release_stage', 'review_only'),
        'attention_count': len(attention_reasons),
        'hard_blocker_count': len(creative_review_summary.get('hard_blockers') or []),
    }

    report = {
        'status': 'attention' if (
            attention_reasons
            or creative_review_summary.get('status') == 'degraded'
            or bool(creative_review_summary.get('hard_blockers'))
            or not review_gate.get('pass_gate', True)
        ) else 'passed',
        'delivery_ready': False,
        'release_stage': creative_review_summary.get('release_stage', 'review_only'),
        'evidence_summary': evidence_summary,
        'operation': 'audit',
        'effective_profile': profile_name,
        'knowledge_review': knowledge_review,
        'edit_review': edit_review_summary,
        'creative_review': creative_review_summary,
        'plan': str(plan_path),
        'plan_file_sha256': file_hash.sha256(plan_path),
        'build_dir': str(build_dir) if build_dir is not None else None,
        'build_report_sha256': (
            file_hash.sha256(build_dir / 'build-report.json')
            if (build_dir is not None and (build_dir / 'build-report.json').is_file() and not (build_dir / 'build-report.json').is_symlink())
            else None
        ),
        'plan_warnings': plan_warnings,
        'plan_stats': plan_stats,
        'source_overlaps_count': len(overlaps),
        'source_overlaps': overlaps,
        'duplicate_source_files_count': len(duplicate_sources),
        'duplicate_source_files': duplicate_sources,
        'export_probe': export_probe,
        'strict_decode': strict_decode,
        'audio_qc': audio_qc,
        'ambience_loop_qc': ambience_loop_qc,
        'visual_qc': visual_qc,
        'pacing_qc': pacing_qc,
        'viral_pacing_qc': viral_pacing_qc,
        'speech_pace_qc': speech_pace_qc,
        'connection_qc': connection_qc,
        'caption_qc': caption_qc,
        'editorial_qc': editorial_qc,
        'motion_qc': motion_qc,
        'ai_residue_qc': ai_residue_qc,
        'inspect_frames': inspect_frames,
        'triage': triage,
        'motion_review': motion_review,
        'review_sheets': review_sheets,
        'review_gate': review_gate,
        'rhythm_alignment': rhythm_alignment,
        'contact_sheet': contact_sheet,
        'cut_boundaries': cut_boundaries,
        'attention_reasons': attention_reasons,
        'continuous_audiovisual_review': 'unverified',
    }
    core.write_json(out_dir / 'audit-report.json', report)
    return report


def _probe_cloud_qa_ready():
    """Read-only probe for Colab cloud QA readiness (never starts a VM)."""
    try:
        import cloud_runtime
        return bool(cloud_runtime.probe_layer1()['ready'])
    except Exception:
        return False


def _review_issues_valid(issues):
    return isinstance(issues, list) and all(
        isinstance(issue, dict) and issue.get('severity') in ('low', 'medium', 'high')
        and isinstance(issue.get('observation'), str) and issue['observation'].strip()
        for issue in issues
    )


def _vlm_content_valid(review):
    if not isinstance(review, dict):
        return False
    summary = review.get('summary')
    score = review.get('overall_score_10')
    return (
        isinstance(summary, str) and bool(summary.strip())
        and type(score) in (int, float) and 0 <= score <= 10
        and _review_issues_valid(review.get('issues'))
    )


def _cloud_review_verdict(data, report_type):
    """Return a verdict for a usable report, or None for incomplete results."""
    if report_type == 'vlm-review':
        frames = data.get('frames_sampled')
        review = data.get('review')
        if (
            data.get('status') not in (None, 'completed', 'passed')
            or type(frames) is not int or frames < 1 or not _vlm_content_valid(review)
        ):
            return None
        return 'fail' if any(i['severity'] == 'high' for i in review['issues']) else 'pass'

    shots = data.get('shots')
    issues = data.get('issues')
    stages = data.get('stages_executed')
    models = data.get('models_used')
    known_stages = ('physics', 'face', 'objects', 'continuity')
    if (
        data.get('status') != 'completed' or not isinstance(shots, list) or not shots
        or data.get('shots_count') != len(shots)
        or not all(
            isinstance(s, dict) and type(s.get('shot_idx')) is int
            and type(s.get('start_s')) in (int, float) and type(s.get('end_s')) in (int, float)
            and 0 <= s['start_s'] <= s['end_s'] < math.inf for s in shots
        )
        or not _review_issues_valid(issues)
        or not isinstance(stages, list) or not stages
        or any(stage not in known_stages for stage in stages)
        or not isinstance(models, dict)
        or not any(isinstance(models.get(stage), dict) and models[stage] for stage in stages)
        or data.get('verdict') not in ('pass', 'warn', 'fail')
    ):
        return None
    counts = {severity: sum(i['severity'] == severity for i in issues) for severity in ('high', 'medium', 'low')}
    if data.get('issue_counts') != counts:
        return None
    continuity = data.get('continuity_review')
    if 'continuity' in stages:
        if not isinstance(continuity, dict) or not _vlm_content_valid(continuity.get('review')):
            return None
        tags = continuity.get('evidence_tags')
        if not isinstance(tags, list) or not tags or not all(isinstance(t, str) and t.strip() for t in tags):
            return None
        if continuity['review'].get('pass_recommended') is False:
            return 'fail'
    if counts['high']:
        return 'fail'
    return data['verdict']


def _resolve_cloud_report(explicit_path, search_dirs, filenames, report_type, export_sha):
    folders = search_dirs
    candidates = []
    if explicit_path:
        path = Path(explicit_path).expanduser().resolve()
        if path.is_dir():
            folders = [path]
        else:
            folders = []
            candidates.append(path)
    for folder in folders:
        if folder.is_dir():
            for name in filenames:
                candidates.extend((folder / name, *sorted(folder.glob(f'*/{name}')), *sorted(folder.glob(f'*/*/{name}'))))
    unverified = None
    for path in dict.fromkeys(candidates):
        if not path.is_file():
            continue
        reason = 'invalid_content'
        try:
            data = json.loads(path.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            data = None
        if isinstance(data, dict):
            if not data.get('report_type') or not data.get('source_sha256') or not data.get('reviewed_sha256'):
                reason = 'missing_provenance'
            elif data['report_type'] != report_type or data.get('input_kind') != 'video':
                reason = 'wrong_type'
            elif not isinstance(data['reviewed_sha256'], str) or not re.fullmatch('[0-9a-f]{64}', data['reviewed_sha256']):
                reason = 'invalid_provenance'
            elif export_sha is None or data['source_sha256'] != export_sha:
                reason = 'source_unavailable' if export_sha is None else 'source_mismatch'
            else:
                verdict = _cloud_review_verdict(data, report_type)
                if verdict is not None:
                    return {'path': str(path), 'status': 'verified', 'verdict': verdict}
        if unverified is None:
            unverified = {'path': str(path), 'status': 'unverified', 'reason': reason}
    return unverified


def _build_review_gate(
    export_path,
    export_probe,
    review_sheets,
    ai_residue_qc,
    visual_qc,
    cut_boundaries,
    motion_qc,
    *,
    connection_qc=None,
    speech_pace_qc=None,
    ambience_loop_qc=None,
    profile_name=None,
    build_dir=None,
    out_dir=None,
    blooper_report=None,
    vlm_report=None,
    require_cloud_review=False,
):
    """Map flagged timestamps to 1s/12f review_sheets and enforce cloud QA gate when applicable."""
    flagged_secs = set()
    if isinstance(ai_residue_qc, dict):
        for key in ('residue_frames', 'blend_cut_frames', 'half_black_frames'):
            for item in (ai_residue_qc.get(key) or []):
                if isinstance(item, dict) and item.get('time_s') is not None:
                    flagged_secs.add(max(0, int(float(item['time_s']))))
    if isinstance(visual_qc, dict):
        for key in ('blowout_frames', 'black_frames'):
            for item in (visual_qc.get(key) or []):
                if isinstance(item, dict) and item.get('time') is not None:
                    flagged_secs.add(max(0, int(float(item['time']))))
    if isinstance(cut_boundaries, dict):
        for shock in (cut_boundaries.get('shocks') or []):
            if isinstance(shock, dict) and shock.get('cut_time') is not None:
                flagged_secs.add(max(0, int(float(shock['cut_time']))))
    if isinstance(motion_qc, dict):
        for seg in (motion_qc.get('frozen_segments') or []):
            if isinstance(seg, dict) and seg.get('start') is not None:
                flagged_secs.add(max(0, int(float(seg['start']))))
    if isinstance(connection_qc, dict):
        for jump in (connection_qc.get('jarring_hard_cuts') or []):
            if isinstance(jump, dict) and jump.get('time') is not None:
                flagged_secs.add(max(0, int(float(jump['time']))))
        for cut_item in ((connection_qc.get('export_observed_cuts') or {}).get('untransitioned_review_cuts') or []):
            if isinstance(cut_item, dict) and cut_item.get('time_s') is not None:
                flagged_secs.add(max(0, int(float(cut_item['time_s']))))
    if isinstance(ambience_loop_qc, dict):
        for tr_item in (ambience_loop_qc.get('flagged_tracks') or []):
            win = tr_item.get('timeline_window') if isinstance(tr_item, dict) else None
            if isinstance(win, list) and win and win[0] is not None:
                flagged_secs.add(max(0, int(float(win[0]))))
    if isinstance(speech_pace_qc, dict):
        for win in (speech_pace_qc.get('fast_windows') or []):
            if isinstance(win, dict) and win.get('start') is not None:
                flagged_secs.add(max(0, int(float(win['start']))))

    sheet_map = {}
    sheet_count = 0
    if isinstance(review_sheets, dict):
        sheet_count = int(review_sheets.get('sheet_count') or 0)
        for item in (review_sheets.get('sheets') or []):
            if isinstance(item, dict) and item.get('second') is not None and item.get('path'):
                sheet_map[int(item['second'])] = str(item['path'])

    flagged_review_sheets = [
        {'second': sec, 'path': sheet_map[sec]}
        for sec in sorted(flagged_secs)
        if sec in sheet_map
    ]

    search_dirs = [path for folder in (out_dir, build_dir) if folder is not None
                   for path in (Path(folder), Path(folder).parent)]
    export_sha = (export_probe or {}).get('sha256') if export_path is not None else None
    if export_sha is None and export_path is not None and Path(export_path).is_file():
        export_sha = file_hash.sha256(export_path)
    blooper = _resolve_cloud_report(
        blooper_report, search_dirs, ('blooper_qc.json', 'blooper-report.json', 'blooper_qc_report.json'),
        'blooper-qc', export_sha,
    )
    vlm = _resolve_cloud_report(
        vlm_report, search_dirs, ('vlm_review.json', 'vlm-review-report.json', 'vlm_report.json'),
        'vlm-review', export_sha,
    )
    cloud_reports = {'blooper-qc': blooper, 'vlm-review': vlm}
    unverified = [name for name, report in cloud_reports.items() if not report or report['status'] != 'verified']
    rejected = [name for name, report in cloud_reports.items() if report and report.get('verdict') == 'fail']

    dur = float((export_probe or {}).get('duration') or 0.0) if export_path is not None else 0.0
    auto_gate = export_path is not None and dur >= 15.0 and profile_name == 'short_drama'
    cloud_ready = _probe_cloud_qa_ready() if auto_gate else False
    enforce_cloud_gate = bool(require_cloud_review or (auto_gate and cloud_ready))

    warnings = []
    if rejected:
        warnings.append(f'Review gate: cloud QA found blocking issues ({", ".join(rejected)}).')
    if enforce_cloud_gate:
        if sheet_count == 0:
            warnings.append(
                'Review gate: missing 1s/12f review_sheets; run audit with --motion-review or --review-sheets '
                '(4-frame skim sheets are not sufficient for final sign-off).'
            )
        if unverified:
            warnings.append(
                f'Review gate: missing or unverified cloud QA report(s) ({", ".join(unverified)}). '
                'Pass reports for this export with --blooper-report / --vlm-report.'
            )

    return {
        'enforce_cloud_gate': enforce_cloud_gate,
        'cloud_qa_ready': cloud_ready,
        'review_sheets_count': sheet_count,
        'flagged_seconds': sorted(flagged_secs),
        'flagged_review_sheets': flagged_review_sheets,
        'blooper_report': blooper,
        'vlm_report': vlm,
        'cloud_review_status': 'failed' if rejected else ('unverified' if unverified else 'verified'),
        'warnings': warnings,
        'pass_gate': not warnings,
    }


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--plan', required=True, help='Path to validated edit-plan.json')
    parser.add_argument('--out', required=True, help='New output directory for audit-report.json and optional contact sheet')
    parser.add_argument('--export', default=None, help='Optional exported .mp4/.mov path for strict decode, loudness QC, and contact sheet')
    parser.add_argument('--build-dir', default=None, help='Optional build output directory to verify all rendered overlays/*.mov')
    parser.add_argument('--beats', default=None, help='Optional music-structure (structure.json or dir) or beats dir for cut alignment check')
    parser.add_argument('--preset', choices=tuple(audio_master.PRESETS), default='streaming', help='Audio loudness target preset (default streaming)')
    parser.add_argument('--contact-sheet', action='store_true', help='Generate qc_contact_sheet.jpg from cut points and uniform frames (requires --export)')
    parser.add_argument('--visual-qc', action='store_true', help='Inspect sampled export frames for highlight blowout/black frames (also runs with --contact-sheet)')
    parser.add_argument('--motion-review', action='store_true', help='Render compact 360p/12fps motion_review.mp4 with timestamp HUD, cut_strips.jpg, and 1s/12f review_sheets (requires --export)')
    parser.add_argument('--review-sheets', action='store_true', help='Generate 1-second 4x3 (12fps default) contact sheets under review_sheets/sec_NNN.jpg (requires --export)')
    parser.add_argument('--review-fps', type=float, default=DEFAULT_REVIEW_FPS, help='Frame rate in [1.0, 30.0] for motion_qc, motion_review.mp4, and per-second review sheets (default 12)')
    parser.add_argument('--inspect-frames', action='store_true', help='Export full-resolution 1:1 PNG frames for anomalies or dense sampling into inspect_frames/ (requires --export)')
    parser.add_argument('--dense-step', type=float, default=None, help='Dense sampling step in seconds [0.05, 10.0] for 1:1 inspect_frames export (requires --export)')
    parser.add_argument('--inspect-max', type=int, default=24, help='Maximum 1:1 inspect PNG frames to export in [1, 360] (default 24)')
    parser.add_argument('--font-check', default=None, help='Optional TTF/OTF/TTC font path to check caption/overlay glyph coverage')
    parser.add_argument('--blooper-report', default=None, help='Optional path to cloud blooper-qc report JSON or directory')
    parser.add_argument('--vlm-report', default=None, help='Optional path to cloud vlm-review report JSON or directory')
    parser.add_argument('--require-cloud-review', action='store_true', help='Enforce 1s/12f review_sheets plus cloud blooper-qc and vlm-review reports as an audit gate')
    parser.add_argument('--viral-pacing', action='store_true', help='Run empirical LibTV viral pacing & retention audit (black open, first cut, ASL/CV, silence%%, open 3s loudness, transcript hooks) on --export')
    parser.add_argument('--viral-style', choices=('viral_narrative', 'art_festival'), default='viral_narrative', help='Threshold profile for --viral-pacing (default viral_narrative)')
    parser.add_argument('--transcript', default=None, help='Optional transcript JSON ([{start,end,text}]) or SRT path for --viral-pacing speech hook metrics')
    parser.add_argument('--sheet-frames', type=int, default=16, help='Target frames in [4, 120] for contact sheet (default 16)')
    parser.add_argument('--overlap-tolerance', type=float, default=0.01, help='Tolerance in seconds for source interval overlap check (default 0.01)')
    import style_profiles
    parser.add_argument(
        '--profile', default=None,
        choices=tuple(style_profiles.STYLE_PROFILES),
        help='Optional genre style profile for profile discipline checks',
    )
    args = parser.parse_args(argv)
    try:
        report = run_audit(args)
    except Exception as exc:
        print(json.dumps({'status': 'failed', 'error': str(exc)}, ensure_ascii=False, indent=1))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=1))
    gate = report['review_gate']
    if gate['enforce_cloud_gate'] and not gate['pass_gate']:
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
