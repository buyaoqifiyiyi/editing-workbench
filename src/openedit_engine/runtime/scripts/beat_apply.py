"""Candidate-beat cuts or explicit audio marks in a new validated plan."""
import argparse
import copy
from decimal import Decimal
import json
import subprocess
import sys
from fractions import Fraction
from pathlib import Path
import tempfile
import editor

MAX_MARKS = 2048


def align_source_in_to_beat(clip_start, target_beat, peak_source_time, min_source_in=0.0):
    """Compute source_in so an in-clip visual/foley peak lands cleanly on target_beat."""
    offset = float(target_beat) - float(clip_start)
    if offset < 0.0:
        raise ValueError(f'target_beat ({target_beat}) must be >= clip_start ({clip_start})')
    return round(max(float(min_source_in), float(peak_source_time) - offset), 6)


def _micros(value):
    num = editor.number(value, 'timestamp')
    scaled = Decimal(str(num)) * 1_000_000
    if scaled != int(scaled):
        raise ValueError(f'Timestamp must have exact integer microsecond precision: {value}')
    return int(scaled)


def _is_structure_source(beats_path):
    p = Path(beats_path).resolve()
    return (p.is_file() and p.name == 'structure.json') or (p.is_dir() and (p / 'structure.json').is_file())


def _load_structure_grid(beats_path, music, *, use_downbeats=False):
    import music_structure
    grid = music_structure.load_rhythm_grid(beats_path)
    if Path(music['path']).resolve() != Path(grid['source_path']).resolve():
        raise ValueError('Beat report source must be the exact plan music source')
    raw_times = grid['downbeats'] if use_downbeats else grid['beats']
    if not raw_times:
        kind_label = 'downbeats' if use_downbeats else 'beats'
        raise ValueError(f'music-structure report contains no {kind_label}')
    start_us = round(Decimal(str(grid['start_seconds'])) * 1_000_000)
    dur_us = round(Decimal(str(grid['duration'])) * 1_000_000)
    pts_us = [start_us + round(Decimal(str(t)) * 1_000_000) for t in raw_times]
    if any(a >= b for a, b in zip(pts_us, pts_us[1:])):
        raise ValueError('music-structure beat timestamps must strictly increase')
    return grid, pts_us, start_us, start_us + dur_us


def mark_audio(args, plan, before, source_plan, out, every):
    import beats
    if len(plan['audio']) != 1:
        raise ValueError('Beat mapping requires exactly one music item')
    music = plan['audio'][0]
    if 'beat_marks' in music:
        raise ValueError('Beat mapping will not replace existing beat_marks')
    low = _micros(music['source_in'])
    high = low + _micros(music['duration'])
    use_downbeats = bool(getattr(args, 'use_downbeats', False))
    if _is_structure_source(args.beats):
        _, pts_us, coverage_low_us, coverage_high_us = _load_structure_grid(args.beats, music, use_downbeats=use_downbeats)
        candidates = [value for value in pts_us if low <= value < high and coverage_low_us <= value < coverage_high_us]
    else:
        result = beats.load_result(Path(args.beats).resolve())
        if Path(music['path']).resolve() != Path(result['source']['path']).resolve():
            raise ValueError('Beat report source must be the exact plan music source')
        selection = result['selection']
        rate = selection['sample_rate']
        coverage_low = Fraction(selection['start_us'])
        coverage_high = coverage_low + Fraction(selection['sample_count'] * 1_000_000, rate)
        candidates = []
        for sample in result['beat_samples']:
            point = coverage_low + Fraction(sample * 1_000_000, rate)
            if low <= point < high:
                value = round(point)
                if not (low <= value < high and coverage_low <= value < coverage_high):
                    raise ValueError('Quantized mark falls outside music selection or analyzed coverage')
                candidates.append(value)
    if any(a >= b for a, b in zip(candidates, candidates[1:])):
        raise ValueError('Beat microsecond quantization produced duplicate or reversed marks')
    chosen = candidates[every - 1::every]
    if not 1 <= len(chosen) <= MAX_MARKS:
        raise ValueError(f'Beat mapping requires 1..{MAX_MARKS} selected marks; no truncation or invented beats')
    output = copy.deepcopy(plan)
    output['audio'][0]['beat_marks'] = [value / 1_000_000 for value in chosen]
    output['notes'].append('离线节拍候选已映射为音轨拍点标记；音频对齐与人工听感需人工复核。')
    warnings = write_plan(output, out, source_plan, before)
    return {'status': 'candidate_plan_created', 'mode': 'mark_audio', 'plan': str(out),
            'source_plan': str(source_plan), 'beats': str(Path(args.beats).resolve()),
            'every': every, 'use_downbeats': use_downbeats, 'eligible_candidates': len(candidates),
            'beat_marks_us': chosen, 'input_plan_unchanged': True, 'warnings': warnings,
            'limitations': ['Audio alignment and human listening unverified',
                            'Plan only; no project build or export performed']}


def _parse_stride_pattern(raw_pattern):
    if not raw_pattern:
        return None
    parts = [p.strip() for p in str(raw_pattern).split(',') if p.strip()]
    if not parts:
        raise ValueError('--stride-pattern must contain one or more comma-separated numbers')
    strides = []
    for p in parts:
        val = float(p)
        if val < 0.25 or val > 16.0:
            raise ValueError(f'--stride-pattern entries must be in [0.25, 16.0], got {val}')
        strides.append(val)
    return strides


def _select_candidate_beats(cand_fracs, clip_count, *, every, stride_pattern, drop_us_list, withhold_s, groove_mode):
    if withhold_s > 0 and drop_us_list:
        w_us = round(withhold_s * 1_000_000)
        cand_fracs = [
            f for f in cand_fracs
            if not any((d - w_us) <= f <= (d - 150_000) for d in drop_us_list)
        ]

    if stride_pattern is None and groove_mode == 'strict':
        chosen = cand_fracs[every - 1::every][:clip_count]
        return cand_fracs, chosen

    sub = 4 if (stride_pattern and any(abs(s - round(s)) > 1e-6 for s in stride_pattern)) else 1
    if sub > 1 and len(cand_fracs) >= 2:
        grid = []
        for a, b in zip(cand_fracs, cand_fracs[1:]):
            step = (b - a) / sub
            for k in range(sub):
                grid.append(a + step * k)
        grid.append(cand_fracs[-1])
    else:
        grid = list(cand_fracs)

    chosen = []
    idx = -1
    equal_streak = 0
    prev_step = None
    for ci in range(clip_count):
        base_beats = stride_pattern[ci % len(stride_pattern)] if stride_pattern else float(every)
        step_ticks = max(1, round(base_beats * sub))
        if prev_step == step_ticks:
            equal_streak += 1
        else:
            equal_streak = 1
        if groove_mode == 'tight_loose' and equal_streak >= 4:
            step_ticks += sub
            equal_streak = 0
        prev_step = round(base_beats * sub)
        idx += step_ticks
        if idx >= len(grid):
            break
        chosen.append(grid[idx])
    return cand_fracs, chosen


def apply(args):
    import beats
    source_plan = Path(args.plan).resolve()
    requested_out = Path(args.out).absolute()
    if requested_out.exists() or requested_out.is_symlink():
        raise ValueError('Beat application requires a new output file; never overwrite a plan')
    out = requested_out.resolve()
    every = args.every
    if type(every) is not int or not 1 <= every <= 16:
        raise ValueError('Beat interval must be an integer from 1 to 16')
    stride_pattern = _parse_stride_pattern(getattr(args, 'stride_pattern', None))
    withhold_s = float(getattr(args, 'withhold_before_drop', 0.0) or 0.0)
    if withhold_s < 0.0 or withhold_s > 20.0:
        raise ValueError('--withhold-before-drop must be in [0.0, 20.0]')
    groove_mode = getattr(args, 'groove_mode', 'strict') or 'strict'
    if groove_mode not in ('strict', 'tight_loose'):
        raise ValueError('--groove-mode must be strict|tight_loose')
    if source_plan == out or out.exists():
        raise ValueError('Beat application requires a new output file; never overwrite a plan')
    if not out.parent.is_dir():
        raise ValueError('Beat output parent directory must already exist')
    before = source_plan.read_bytes()
    plan, _, _ = editor.validate_plan(source_plan)
    if getattr(args, 'mark_audio', False):
        return mark_audio(args, plan, before, source_plan, out, every)
    if len(plan['clips']) < 2 or any(plan.get(k) for k in
            ('captions', 'effects', 'filters', 'composites', 'missing_assets')):
        raise ValueError('Beat application requires at least two plain primary clips and no captions/effects/composites/missing assets')
    cursor = 0
    forbidden = ('transform', 'keyframes', 'motion_easing', 'animations', 'effects', 'filters',
                 'grading', 'mask', 'chroma', 'background', 'mix_mode', 'transition', 'speed_curve', 'matting_cache',
                 'shader_fx')
    for clip in plan['clips']:
        if (clip['track'] != 'video' or editor.us(clip['start']) != cursor or clip['speed'] != 1 or
                clip['volume'] != 0 or any(clip.get(k) for k in forbidden)):
            raise ValueError('Beat application admits ordered contiguous muted primary video clips at speed=1 without transforms/effects/keys/transitions')
        cursor = editor.end_us(clip)
    if len(plan['audio']) != 1:
        raise ValueError('Beat application requires exactly one independent music item')
    music = plan['audio'][0]
    if (music['track'] != 'music' or music['start'] != 0 or music['speed'] != 1 or
            any(music.get(k) for k in ('fade_in', 'fade_out', 'keyframes', 'denoise', 'loudness'))):
        raise ValueError('Beat application requires music starting at zero, speed=1, without fades/keys/denoise/loudness')
    offset = editor.us(music['source_in'])
    original_duration = editor.us(music['duration'])
    use_downbeats = bool(getattr(args, 'use_downbeats', False))
    fps = Fraction(str(plan['canvas']['fps']))
    if _is_structure_source(args.beats):
        grid, pts_us, cov_low, cov_high = _load_structure_grid(args.beats, music, use_downbeats=use_downbeats)
        raw_cands = [Fraction(pt - offset, 1) for pt in pts_us if 0 < (pt - offset) < original_duration]
        start_off_us = round(Decimal(str(grid['start_seconds'])) * 1_000_000) - offset
        drop_us_list = [
            start_off_us + round(Decimal(str(dp['time'])) * 1_000_000)
            for dp in (grid.get('drop_points') or []) if isinstance(dp, dict) and 'time' in dp
        ]
        filtered_cands, chosen_fracs = _select_candidate_beats(
            raw_cands, len(plan['clips']),
            every=every, stride_pattern=stride_pattern,
            drop_us_list=drop_us_list, withhold_s=withhold_s, groove_mode=groove_mode,
        )
        if len(chosen_fracs) != len(plan['clips']):
            raise ValueError('Insufficient candidate boundaries; no invented beats or looping source clips')
        chosen_us = [round(f) for f in chosen_fracs]
        frame_numbers = [0] + [round(Fraction(f, 1_000_000) * fps) for f in chosen_fracs]
        if any(a >= b for a, b in zip(frame_numbers, frame_numbers[1:])):
            raise ValueError('Beat frame quantization produced duplicate or reversed boundaries')
        frame_times = [Fraction(frame * 1_000_000, 1) / fps for frame in frame_numbers]
        boundaries = [round(point) for point in frame_times]
        detection_start = Fraction(cov_low - offset, 1)
        detection_end = Fraction(cov_high - offset, 1)
        eligible_count = len(filtered_cands)
        selected_us_list = chosen_us
    else:
        result = beats.load_result(Path(args.beats).resolve())
        media = Path(result['source']['path']).resolve()
        if Path(music['path']).resolve() != media:
            raise ValueError('Beat report source must be the exact plan music source')
        selection = result['selection']
        rate = selection['sample_rate']
        raw_cands = []
        for sample in result['beat_samples']:
            # Samples are indices inside the analyzed source selection; cuts use the music-local clock.
            if not 0 <= sample < selection['sample_count']:
                raise ValueError('Beat sample falls outside the analyzed selection')
            numerator = (selection['start_us'] - offset) * rate + sample * 1_000_000
            if 0 < numerator < original_duration * rate:
                raw_cands.append(Fraction(numerator, rate))
        filtered_cands, chosen_fracs = _select_candidate_beats(
            raw_cands, len(plan['clips']),
            every=every, stride_pattern=stride_pattern,
            drop_us_list=[], withhold_s=0.0, groove_mode=groove_mode,
        )
        if len(chosen_fracs) != len(plan['clips']):
            raise ValueError('Insufficient candidate boundaries; no invented beats or looping source clips')
        frame_numbers = [0] + [round((f / 1_000_000) * fps) for f in chosen_fracs]
        if any(a >= b for a, b in zip(frame_numbers, frame_numbers[1:])):
            raise ValueError('Beat frame quantization produced duplicate or reversed boundaries')
        frame_times = [Fraction(frame * 1_000_000, 1) / fps for frame in frame_numbers]
        boundaries = [round(point) for point in frame_times]
        detection_start = Fraction(selection['start_us'] - offset, 1)
        detection_end = detection_start + Fraction(selection['sample_count'] * 1_000_000, rate)
        eligible_count = len(filtered_cands)
        selected_us_list = [round(f) for f in chosen_fracs]
    if any(not (0 < point < original_duration and detection_start <= point < detection_end)
           for point in frame_times[1:] + boundaries[1:]):
        raise ValueError('Quantized cuts fall outside the music range or analyzed coverage')
    output = copy.deepcopy(plan)
    output['name'] = plan['name'][:90] + '-节拍候选'
    for index, clip in enumerate(output['clips']):
        clip['start'] = boundaries[index] / 1_000_000
        clip['duration'] = (boundaries[index + 1] - boundaries[index]) / 1_000_000
    output['audio'][0]['duration'] = boundaries[-1] / 1_000_000
    flash_strobe = getattr(args, 'flash_strobe', 'none') or 'none'
    flash_frames = int(getattr(args, 'flash_frames', 2) or 2)
    if not 1 <= flash_frames <= 4:
        raise ValueError(f'--flash-frames must be in [1, 4], got {flash_frames}')
    if flash_strobe != 'none':
        flash_dur = max(0.04, round(float(Fraction(flash_frames, 1) / fps), 6))
        flash_color = '#000000' if flash_strobe == 'black' else '#FFFFFF'
        flash_blend = 'Normal' if flash_strobe == 'black' else 'Add'
        if isinstance(output.get('layer_order'), list) and 'flash' not in output['layer_order']:
            output['layer_order'].append('flash')
        flash_track = 'flash' if isinstance(output.get('layer_order'), list) else 'overlay'
        overlays = output.setdefault('overlays', [])
        for b_idx, cut_us in enumerate(boundaries[1:-1], start=1):
            cut_s = cut_us / 1_000_000
            st = round(max(0.0, cut_s - flash_dur * 0.5), 6)
            overlays.append({
                'name': f'beat_strobe_{b_idx:03d}',
                'backend': 'effectcraft',
                'track': flash_track,
                'start': st,
                'duration': flash_dur,
                'recipe': 'beat_flash',
                'params': {
                    'color': flash_color,
                    'peak_time': round(flash_dur * 0.5, 6),
                    'peak_opacity': 92.0,
                    'blend_mode': flash_blend,
                    'glow': flash_strobe == 'white',
                },
            })
    raw_peaks = getattr(args, 'peak_offsets', None)
    if raw_peaks:
        peak_map = json.loads(raw_peaks) if isinstance(raw_peaks, str) else dict(raw_peaks)
        for k_str, pk_src in peak_map.items():
            ci = int(k_str)
            if 0 <= ci < len(output['clips']):
                c = output['clips'][ci]
                c['source_in'] = align_source_in_to_beat(c['start'], c['start'] + c['duration'], float(pk_src))
    output['notes'].append('按离线节拍候选生成；未经试听，仅作为节奏切点方案。')
    warnings = write_plan(output, out, source_plan, before)
    return {'status': 'candidate_plan_created', 'plan': str(out), 'source_plan': str(source_plan),
            'beats': str(Path(args.beats).resolve()), 'every': every, 'use_downbeats': use_downbeats,
            'stride_pattern': stride_pattern,
            'withhold_before_drop': withhold_s,
            'groove_mode': groove_mode,
            'eligible_candidates': eligible_count,
            'selected_candidate_us': selected_us_list,
            'frame_numbers': frame_numbers, 'boundaries_us': boundaries,
            'duration_us': boundaries[-1], 'original_music_duration_us': original_duration,
            'input_plan_unchanged': True, 'warnings': warnings,
            'limitations': ['Offline candidate timing only; listening and editorial quality unverified',
                            'No project build or export performed']}


def write_plan(output, out, source_plan, before):
    # Validate beside the final file so its already-absolute media paths retain their meaning.
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', suffix='.json',
                                         dir=out.parent, delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(output, handle, ensure_ascii=False, indent=2)
        normalized, _, warnings = editor.validate_plan(temporary)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    if source_plan.read_bytes() != before:
        raise ValueError('Input plan changed during beat application')
    payload = json.dumps(normalized, ensure_ascii=False, indent=2)
    created = False
    try:
        with out.open('x', encoding='utf-8') as handle:
            created = True
            handle.write(payload)
    except BaseException:
        if created:
            out.unlink(missing_ok=True)
        raise
    return warnings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--beats', type=Path, required=True)
    parser.add_argument('--every', type=int, default=4)
    parser.add_argument('--use-downbeats', action='store_true',
                        help='Consume downbeats instead of all beats when --beats points to music-structure output')
    parser.add_argument('--mark-audio', action='store_true',
                        help='Map existing candidates to limited native source-clock audio beat_marks; do not cut clips')
    parser.add_argument('--flash-strobe', choices=('none', 'black', 'white'), default='none',
                        help='Inject 1..4 frame black/white strobe beat_flash overlays at cut boundaries')
    parser.add_argument('--flash-frames', type=int, default=2, help='Strobe duration in frames [1..4] (default 2)')
    parser.add_argument('--peak-offsets', default=None,
                        help='Optional JSON map {"clip_idx": peak_source_time} aligning in-clip action peaks to outgoing beats')
    parser.add_argument('--stride-pattern', default=None,
                        help='Optional comma-separated beat strides e.g. "4,2,1,1,0.5,0.5" cycling per clip')
    parser.add_argument('--withhold-before-drop', type=float, default=0.0,
                        help='Skip beat cuts in [drop_t - seconds, drop_t - 0.15] so tension holds until drop (structure.json)')
    parser.add_argument('--groove-mode', choices=('strict', 'tight_loose'), default='strict',
                        help='tight_loose breaks >=4 equal-stride metronome cuts with a +1 beat breathing pocket')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        editor.emit(apply(args))
        return 0
    except (ValueError, TypeError, OSError, KeyError, subprocess.TimeoutExpired) as exc:
        editor.emit({'status': 'failed', 'error': str(exc), 'source_plan_modified': False})
        return 1


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
