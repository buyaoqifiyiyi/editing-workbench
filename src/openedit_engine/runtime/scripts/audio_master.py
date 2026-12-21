"""Pure FFmpeg two-pass EBU R128 loudness mastering & PCM audio QC (no extra dependencies)."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import wave

import numpy as np

import file_hash
import runtime_core as core

PRESETS = {
    'streaming': {'target_lufs': -14.0, 'true_peak': -1.0, 'lra': 11.0, 'note': 'Douyin / Bilibili / YouTube streaming'},
    'streaming_aac': {'target_lufs': -14.0, 'true_peak': -1.8, 'lra': 11.0, 'note': 'Streaming MP4/AAC master with -1.8 dBTP headroom against AAC encoding overshoot'},
    'podcast': {'target_lufs': -16.0, 'true_peak': -1.5, 'lra': 9.0, 'note': 'Voiceover / podcast / spoken word'},
    'broadcast': {'target_lufs': -23.0, 'true_peak': -1.0, 'lra': 7.0, 'note': 'EBU R128 / ITU broadcast standard'},
}
REVERB_PRESETS = {
    'room': {'rt60': 0.45, 'lpf_hz': 6500.0, 'predelay_ms': 8.0, 'seed': 101},
    'hall': {'rt60': 1.35, 'lpf_hz': 4800.0, 'predelay_ms': 18.0, 'seed': 202},
    'cathedral': {'rt60': 2.40, 'lpf_hz': 3800.0, 'predelay_ms': 28.0, 'seed': 303},
    'tunnel': {'rt60': 1.65, 'lpf_hz': 2800.0, 'predelay_ms': 22.0, 'seed': 404},
    'plate': {'rt60': 0.95, 'lpf_hz': 8200.0, 'predelay_ms': 4.0, 'seed': 505},
}
EQ_ROLES = ('bgm_under_dialogue', 'dialogue_clarity')
_NO_WIN = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
_JSON_BLOCK_RE = re.compile(r'\{[^{}]*"input_i"[^{}]*\}', re.DOTALL)


def _synthesize_room_ir(preset_name, sample_rate, out_wav):
    """Synthesize deterministic stereo room impulse response WAV for FFmpeg afir."""
    cfg = REVERB_PRESETS[preset_name]
    dur_s = min(3.5, cfg['rt60'] * 1.4)
    n = max(1024, int(round(dur_s * sample_rate)))
    rng = np.random.default_rng(cfg['seed'])
    decay_k = 6.907755 / max(0.05, cfg['rt60'])
    t = np.arange(n, dtype=np.float64) / sample_rate
    env = np.exp(-decay_k * t)
    predelay = int(round(cfg['predelay_ms'] * 0.001 * sample_rate))
    stereo = np.zeros((n, 2), dtype=np.float64)
    freqs = np.fft.rfftfreq(n, d=1.0 / sample_rate)
    roll = 1.0 / np.sqrt(1.0 + (freqs / cfg['lpf_hz']) ** 2)
    for ch in range(2):
        noise = rng.normal(0.0, 1.0, size=n) * env
        damped = np.fft.irfft(np.fft.rfft(noise) * roll, n=n)
        ir = np.zeros(n, dtype=np.float64)
        ir[0] = 1.0
        if predelay < n:
            tail = damped[predelay:]
            ir[predelay:] += 0.25 * tail / (np.max(np.abs(tail)) + 1e-12)
        for k in range(1, 6):
            tap = min(n - 1, predelay + int((0.007 * k + 0.002 * ch) * sample_rate))
            ir[tap] += ((-1.0) ** k) * (0.28 / k)
        stereo[:, ch] = np.clip(ir, -1.0, 1.0)
    pcm = (stereo * 32767.0).astype('<i2')
    with wave.open(str(out_wav), 'wb') as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(int(sample_rate))
        handle.writeframes(pcm.tobytes())
    return out_wav


def _apply_audio_fx(
    source,
    work_dir,
    *,
    sample_rate,
    channels,
    src_duration,
    reverb_ir=None,
    reverb_wet=0.18,
    sidechain=None,
    sc_threshold=0.05,
    sc_ratio=6.0,
    sc_attack=15.0,
    sc_release=220.0,
    tail_stop_at=None,
    tail_note_window=0.40,
    tail_pad=2.0,
    tail_reverb_ir='cathedral',
    tail_reverb_wet=0.62,
    drone_bridge=None,
    drone_solo_ratio=0.40,
    drone_gain_db=-3.0,
    sfx_hinge_splice=None,
    splice_at=None,
    hinge_sfx=None,
    splice_gap=0.15,
    muffle_span=None,
    muffle_hz=600.0,
    muffle_db=-5.0,
    delayed_bgm_start=None,
    bgm_fade_in=0.25,
    impact_dip=None,
    impact_dip_ms=350.0,
    impact_dip_db=-18.0,
    sub_hit=False,
    eq_role=None,
):
    """Apply optional FFmpeg sidechaincompress ducking, afir reverb, tail-isolated stop, or drone bridge."""
    ffmpeg = core.tool('ffmpeg')
    cur = Path(source)
    layout = 'mono' if int(channels) == 1 else 'stereo'
    fx_meta = {}

    if drone_bridge is not None:
        db_path = Path(os.path.expanduser(os.path.expandvars(str(drone_bridge)))).resolve()
        if not db_path.is_file():
            raise ValueError(f'Drone bridge file does not exist: {db_path}')
        db_info = core.probe(db_path)
        if not db_info.get('has_audio'):
            raise ValueError(f'Drone bridge file has no audio stream: {db_path}')
        drone_dur = max(0.3, float(db_info.get('duration') or 2.0))
        solo_lead = max(0.05, min(drone_dur * 0.85, drone_dur * float(drone_solo_ratio)))
        drone_fade_dur = max(0.10, drone_dur - solo_lead)
        delay_ms = int(round(solo_lead * 1000.0))
        music_fade_in = max(0.08, min(float(src_duration or 1.0) * 0.4, drone_fade_dur * 0.85))
        db_out = Path(work_dir) / 'drone_bridged.wav'
        fc = (
            f'[1:a:0]aformat=sample_rates={sample_rate}:channel_layouts={layout},'
            f'volume={float(drone_gain_db):.2f}dB,'
            f'afade=t=out:st={solo_lead:.6f}:d={drone_fade_dur:.6f}:curve=qsin[dr];'
            f'[0:a:0]aformat=sample_rates={sample_rate}:channel_layouts={layout},'
            f'afade=t=in:st=0:d={music_fade_in:.6f}:curve=log,'
            f'adelay={delay_ms}|{delay_ms}[mus];'
            f'[dr][mus]amix=inputs=2:duration=longest:normalize=0[out]'
        )
        _run_ffmpeg_capture([
            ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
            '-protocol_whitelist', 'file,pipe',
            '-i', str(cur), '-i', str(db_path),
            '-filter_complex', fc, '-map', '[out]',
            '-c:a', 'pcm_f32le', str(db_out),
        ])
        cur = db_out
        src_duration = float(core.probe(cur).get('duration') or (src_duration or 1.0))
        fx_meta['drone_bridge'] = {
            'path': str(db_path),
            'drone_duration': round(drone_dur, 4),
            'solo_lead_s': round(solo_lead, 4),
            'music_fade_in_s': round(music_fade_in, 4),
            'drone_gain_db': float(drone_gain_db),
        }

    if tail_stop_at is not None:
        stop_t = float(tail_stop_at)
        win_s = max(0.08, min(stop_t, float(tail_note_window)))
        split_t = max(0.0, stop_t - win_s)
        pad_s = max(0.3, min(8.0, float(tail_pad)))
        raw_tir = str(tail_reverb_ir or 'cathedral').strip()
        if raw_tir.lower() in REVERB_PRESETS:
            tir_wav = _synthesize_room_ir(raw_tir.lower(), sample_rate, Path(work_dir) / f'tail_ir_{raw_tir.lower()}.wav')
            tir_label = f'preset:{raw_tir.lower()}'
        else:
            tir_wav = Path(os.path.expanduser(os.path.expandvars(raw_tir))).resolve()
            if not tir_wav.is_file() or not core.probe(tir_wav).get('has_audio'):
                raise ValueError(f'Tail reverb IR WAV invalid or missing: {raw_tir}')
            tir_label = str(tir_wav)
        t_dry = round(max(0.0, 1.0 - float(tail_reverb_wet)), 4)
        t_wet = round(min(1.0, max(0.0, float(tail_reverb_wet))), 4)
        ts_out = Path(work_dir) / 'tail_stop.wav'
        if split_t > 0.05:
            cf = min(0.02, split_t * 0.25, win_s * 0.25)
            fc = (
                f'[0:a:0]aformat=sample_rates={sample_rate}:channel_layouts={layout},asplit=2[src_a][src_b];'
                f'[src_a]atrim=0:{split_t:.6f},asetpts=PTS-STARTPTS[head];'
                f'[src_b]atrim={split_t:.6f}:{stop_t:.6f},asetpts=PTS-STARTPTS,'
                f'afade=t=out:st={max(0.0, win_s - 0.015):.6f}:d=0.015,'
                f'apad=pad_dur={pad_s:.6f},asplit=2[tdry][toir];'
                f'[1:a:0]aformat=sample_rates={sample_rate}:channel_layouts={layout}[ir];'
                f'[toir][ir]afir=gtype=peak[twet];'
                f"[tdry][twet]amix=inputs=2:weights='{t_dry} {t_wet}':duration=longest:normalize=0,"
                f'afade=t=out:st={max(0.05, win_s + pad_s - 0.15):.6f}:d=0.15[tail];'
                f'[head][tail]acrossfade=d={cf:.6f}:c1=tri:c2=tri[out]'
            )
        else:
            fc = (
                f'[0:a:0]aformat=sample_rates={sample_rate}:channel_layouts={layout},'
                f'atrim=0:{stop_t:.6f},asetpts=PTS-STARTPTS,'
                f'afade=t=out:st={max(0.0, stop_t - 0.015):.6f}:d=0.015,'
                f'apad=pad_dur={pad_s:.6f},asplit=2[tdry][toir];'
                f'[1:a:0]aformat=sample_rates={sample_rate}:channel_layouts={layout}[ir];'
                f'[toir][ir]afir=gtype=peak[twet];'
                f"[tdry][twet]amix=inputs=2:weights='{t_dry} {t_wet}':duration=longest:normalize=0,"
                f'afade=t=out:st={max(0.05, stop_t + pad_s - 0.15):.6f}:d=0.15[out]'
            )
        _run_ffmpeg_capture([
            ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
            '-protocol_whitelist', 'file,pipe',
            '-i', str(cur), '-i', str(tir_wav),
            '-filter_complex', fc, '-map', '[out]',
            '-c:a', 'pcm_f32le', str(ts_out),
        ])
        cur = ts_out
        src_duration = float(core.probe(cur).get('duration') or (stop_t + pad_s))
        fx_meta['tail_stop'] = {
            'stop_at': round(stop_t, 4),
            'split_at': round(split_t, 4),
            'tail_pad_s': round(pad_s, 4),
            'ir': tir_label,
            'wet': float(tail_reverb_wet),
            'output_duration': round(src_duration, 4),
        }

    if eq_role is not None:
        if eq_role == 'bgm_under_dialogue':
            eq_af = 'highpass=f=200'
        elif eq_role == 'dialogue_clarity':
            eq_af = 'highpass=f=80,equalizer=f=3000:t=q:w=1.2:g=2.5,acompressor=threshold=-20dB:ratio=2.5:attack=10:release=120'
        else:
            raise ValueError(f'Unknown eq_role {eq_role!r}; choose from {EQ_ROLES}')
        eq_out = Path(work_dir) / f'eq_{eq_role}.wav'
        _run_ffmpeg_capture([
            ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
            '-protocol_whitelist', 'file,pipe',
            '-i', str(cur),
            '-af', f'aformat=sample_rates={sample_rate}:channel_layouts={layout},{eq_af}',
            '-c:a', 'pcm_f32le', str(eq_out),
        ])
        cur = eq_out
        fx_meta['eq_role'] = {'role': eq_role, 'filter': eq_af}

    if sidechain is not None:
        sc_path = Path(os.path.expanduser(os.path.expandvars(str(sidechain)))).resolve()
        if not sc_path.is_file():
            raise ValueError(f'Sidechain trigger file does not exist: {sc_path}')
        sc_info = core.probe(sc_path)
        if not sc_info.get('has_audio'):
            raise ValueError(f'Sidechain trigger file has no audio stream: {sc_path}')
        sc_dur = max(0.2, float(src_duration or sc_info.get('duration') or 1.0))
        sc_out = Path(work_dir) / 'sidechained.wav'
        fc = (
            f'[0:a:0]aformat=sample_rates={sample_rate}:channel_layouts={layout}[main];'
            f'[1:a:0]aformat=sample_rates={sample_rate}:channel_layouts={layout},'
            f'apad,atrim=0:{sc_dur:.6f}[key];'
            f'[main][key]sidechaincompress=threshold={sc_threshold}:ratio={sc_ratio}'
            f':attack={sc_attack}:release={sc_release}[out]'
        )
        _run_ffmpeg_capture([
            ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
            '-protocol_whitelist', 'file,pipe',
            '-i', str(cur), '-i', str(sc_path),
            '-filter_complex', fc, '-map', '[out]',
            '-c:a', 'pcm_f32le', str(sc_out),
        ])
        cur = sc_out
        fx_meta['sidechain'] = {
            'path': str(sc_path),
            'threshold': sc_threshold,
            'ratio': sc_ratio,
            'attack_ms': sc_attack,
            'release_ms': sc_release,
        }

    if reverb_ir is not None:
        raw_ir = str(reverb_ir).strip()
        if raw_ir.lower() in REVERB_PRESETS:
            preset_key = raw_ir.lower()
            ir_wav = _synthesize_room_ir(preset_key, sample_rate, Path(work_dir) / f'ir_{preset_key}.wav')
            ir_label = f'preset:{preset_key}'
        else:
            ir_wav = Path(os.path.expanduser(os.path.expandvars(raw_ir))).resolve()
            if not ir_wav.is_file():
                raise ValueError(f'Reverb IR WAV not found and not a preset {tuple(REVERB_PRESETS)}: {raw_ir}')
            if not core.probe(ir_wav).get('has_audio'):
                raise ValueError(f'Reverb IR file has no audio stream: {ir_wav}')
            ir_label = str(ir_wav)
        dry_gain = round(max(0.0, 1.0 - reverb_wet), 4)
        wet_gain = round(min(1.0, max(0.0, reverb_wet)), 4)
        rev_out = Path(work_dir) / 'reverb.wav'
        fc = (
            f'[0:a:0]aformat=sample_rates={sample_rate}:channel_layouts={layout},asplit=2[dry][toir];'
            f'[1:a:0]aformat=sample_rates={sample_rate}:channel_layouts={layout}[ir];'
            f'[toir][ir]afir=gtype=peak[wet];'
            f"[dry][wet]amix=inputs=2:weights='{dry_gain} {wet_gain}':duration=first:normalize=0[out]"
        )
        _run_ffmpeg_capture([
            ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
            '-protocol_whitelist', 'file,pipe',
            '-i', str(cur), '-i', str(ir_wav),
            '-filter_complex', fc, '-map', '[out]',
            '-c:a', 'pcm_f32le', str(rev_out),
        ])
        cur = rev_out
        fx_meta['reverb'] = {'ir': ir_label, 'wet': reverb_wet, 'dry': dry_gain}

    if sfx_hinge_splice is not None:
        if splice_at is None:
            raise ValueError('--sfx-hinge-splice requires --splice-at <seconds>')
        sp_t = float(splice_at)
        gap_s = max(0.0, min(1.5, float(splice_gap)))
        if sp_t <= 0.05:
            raise ValueError(f'--splice-at must be > 0.05s, got {sp_t}')
        tb_path = Path(os.path.expanduser(os.path.expandvars(str(sfx_hinge_splice)))).resolve()
        if not tb_path.is_file() or not core.probe(tb_path).get('has_audio'):
            raise ValueError(f'Splice incoming track invalid or missing audio: {tb_path}')
        sp_out = Path(work_dir) / 'hinge_spliced.wav'
        fade_a = min(0.08, sp_t * 0.4)
        b_delay_ms = int(round((sp_t + gap_s) * 1000.0))
        inputs = ['-i', str(cur), '-i', str(tb_path)]
        fc_parts = [
            f'[0:a:0]aformat=sample_rates={sample_rate}:channel_layouts={layout},'
            f'atrim=0:{sp_t:.6f},asetpts=PTS-STARTPTS,'
            f'afade=t=out:st={max(0.0, sp_t - fade_a):.6f}:d={fade_a:.6f}[ta];',
            f'[1:a:0]aformat=sample_rates={sample_rate}:channel_layouts={layout},'
            f'afade=t=in:st=0:d=0.03,adelay={b_delay_ms}|{b_delay_ms}[tb];',
        ]
        mix_labels = '[ta][tb]'
        n_mix = 2
        hx_label = None
        if hinge_sfx is not None:
            hx_path = Path(os.path.expanduser(os.path.expandvars(str(hinge_sfx)))).resolve()
            if not hx_path.is_file() or not core.probe(hx_path).get('has_audio'):
                raise ValueError(f'Hinge SFX file invalid or missing audio: {hx_path}')
            hx_delay_ms = int(round(max(0.0, sp_t - 0.03) * 1000.0))
            inputs.extend(['-i', str(hx_path)])
            fc_parts.append(f'[2:a:0]aformat=sample_rates={sample_rate}:channel_layouts={layout},adelay={hx_delay_ms}|{hx_delay_ms}[hx];')
            mix_labels += '[hx]'
            n_mix = 3
            hx_label = str(hx_path)
        fc_parts.append(f'{mix_labels}amix=inputs={n_mix}:duration=longest:normalize=0[out]')
        _run_ffmpeg_capture([
            ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
            '-protocol_whitelist', 'file,pipe', *inputs,
            '-filter_complex', ''.join(fc_parts), '-map', '[out]', '-c:a', 'pcm_f32le', str(sp_out),
        ])
        cur = sp_out
        src_duration = float(core.probe(cur).get('duration') or (src_duration or 1.0))
        fx_meta['sfx_hinge_splice'] = {
            'track_b': str(tb_path),
            'splice_at': round(sp_t, 4),
            'splice_gap_s': round(gap_s, 4),
            'hinge_sfx': hx_label,
        }

    if delayed_bgm_start is not None:
        del_s = float(delayed_bgm_start)
        if del_s < 0.0 or del_s > 60.0:
            raise ValueError(f'--delayed-bgm-start must be in [0.0, 60.0], got {del_s}')
        fade_in_s = max(0.01, min(5.0, float(bgm_fade_in)))
        del_ms = int(round(del_s * 1000.0))
        del_out = Path(work_dir) / 'delayed_bgm.wav'
        fc = (
            f'[0:a:0]aformat=sample_rates={sample_rate}:channel_layouts={layout},'
            f'adelay={del_ms}|{del_ms},afade=t=in:st={del_s:.6f}:d={fade_in_s:.6f}:curve=qsin[out]'
        )
        _run_ffmpeg_capture([
            ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
            '-protocol_whitelist', 'file,pipe', '-i', str(cur),
            '-filter_complex', fc, '-map', '[out]', '-c:a', 'pcm_f32le', str(del_out),
        ])
        cur = del_out
        src_duration = float(core.probe(cur).get('duration') or (src_duration or 1.0))
        fx_meta['delayed_bgm_start'] = {'delay_s': round(del_s, 4), 'fade_in_s': round(fade_in_s, 4)}

    if muffle_span is not None:
        parts = str(muffle_span).split(':')
        if len(parts) != 2:
            raise ValueError(f'--muffle-span must be START:END in seconds, got {muffle_span!r}')
        m_start, m_end = float(parts[0]), float(parts[1])
        if not (0.0 <= m_start < m_end):
            raise ValueError(f'--muffle-span requires 0 <= start < end, got {muffle_span!r}')
        cf = min(0.25, max(0.02, (m_end - m_start) * 0.2))
        wet_expr = f'clip((t-{m_start:.6f})/{cf:.6f}+1,0,1)*(1-clip((t-{m_end:.6f})/{cf:.6f},0,1))'
        dry_expr = f'1-({wet_expr})'
        muf_out = Path(work_dir) / 'muffled.wav'
        fc = (
            f'[0:a:0]aformat=sample_rates={sample_rate}:channel_layouts={layout},asplit=2[mdry][mwet];'
            f"[mdry]volume='{dry_expr}':eval=frame[d];"
            f"[mwet]lowpass=f={float(muffle_hz):.2f},lowpass=f={float(muffle_hz):.2f},"
            f"volume={float(muffle_db):.2f}dB,volume='{wet_expr}':eval=frame[w];"
            f'[d][w]amix=inputs=2:duration=longest:normalize=0[out]'
        )
        _run_ffmpeg_capture([
            ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
            '-protocol_whitelist', 'file,pipe', '-i', str(cur),
            '-filter_complex', fc, '-map', '[out]', '-c:a', 'pcm_f32le', str(muf_out),
        ])
        cur = muf_out
        fx_meta['muffle_span'] = {
            'start_s': round(m_start, 4),
            'end_s': round(m_end, 4),
            'lowpass_hz': float(muffle_hz),
            'gain_db': float(muffle_db),
        }

    if impact_dip is not None:
        imp_t = float(impact_dip)
        dip_s = float(impact_dip_ms) * 0.001
        dip_start = max(0.0, imp_t - dip_s)
        dip_lin = 10.0 ** (float(impact_dip_db) / 20.0)
        fade_dn = min(0.05, max(0.01, dip_s * 0.2))
        fade_up = 0.015
        vol_expr = (
            f"if(lt(t,{dip_start:.6f}),1,"
            f"if(lt(t,{dip_start + fade_dn:.6f}),1-(1-{dip_lin:.6f})*(t-{dip_start:.6f})/{fade_dn:.6f},"
            f"if(lt(t,{imp_t:.6f}),{dip_lin:.6f},"
            f"if(lt(t,{imp_t + fade_up:.6f}),{dip_lin:.6f}+(1-{dip_lin:.6f})*(t-{imp_t:.6f})/{fade_up:.6f},1))))"
        )
        imp_out = Path(work_dir) / 'impact_dip.wav'
        if sub_hit:
            # Synthesize phase-clean 68Hz -> 28Hz sub-bass drop (0.38s) aligned to impact_dip
            sub_dur = 0.38
            sub_n = max(64, int(round(sub_dur * sample_rate)))
            tt = np.arange(sub_n, dtype=np.float64) / sample_rate
            f0, f1 = 68.0, 28.0
            phase = 2.0 * math.pi * (f0 * tt + (f1 - f0) * (tt ** 2) / (2.0 * sub_dur))
            env = np.minimum(1.0, tt / 0.008) * np.exp(-tt / 0.14)
            sig = np.clip(0.82 * env * np.sin(phase), -0.95, 0.95)
            sub_wav = Path(work_dir) / 'sub_hit.wav'
            stereo_sub = np.column_stack((sig, sig)) if channels == 2 else sig[:, None]
            pcm_sub = (stereo_sub * 32767.0).astype('<i2')
            with wave.open(str(sub_wav), 'wb') as wh:
                wh.setnchannels(channels)
                wh.setsampwidth(2)
                wh.setframerate(int(sample_rate))
                wh.writeframes(pcm_sub.tobytes())
            imp_ms = int(round(imp_t * 1000.0))
            fc = (
                f"[0:a:0]aformat=sample_rates={sample_rate}:channel_layouts={layout},"
                f"volume='{vol_expr}':eval=frame[dipped];"
                f"[1:a:0]aformat=sample_rates={sample_rate}:channel_layouts={layout},"
                f"adelay={imp_ms}|{imp_ms}[sub];"
                f"[dipped][sub]amix=inputs=2:duration=first:normalize=0[out]"
            )
            _run_ffmpeg_capture([
                ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
                '-protocol_whitelist', 'file,pipe', '-i', str(cur), '-i', str(sub_wav),
                '-filter_complex', fc, '-map', '[out]', '-c:a', 'pcm_f32le', str(imp_out),
            ])
        else:
            fc = (
                f"[0:a:0]aformat=sample_rates={sample_rate}:channel_layouts={layout},"
                f"volume='{vol_expr}':eval=frame[out]"
            )
            _run_ffmpeg_capture([
                ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
                '-protocol_whitelist', 'file,pipe', '-i', str(cur),
                '-filter_complex', fc, '-map', '[out]', '-c:a', 'pcm_f32le', str(imp_out),
            ])
        cur = imp_out
        fx_meta['impact_dip'] = {
            'impact_s': round(imp_t, 4),
            'dip_start_s': round(dip_start, 4),
            'dip_ms': round(float(impact_dip_ms), 1),
            'dip_db': round(float(impact_dip_db), 2),
            'sub_hit': bool(sub_hit),
            'sub_band_hz': [28.0, 68.0] if sub_hit else None,
        }

    return cur, fx_meta


def _parse_loudnorm_float(value):
    if isinstance(value, (int, float)) and type(value) is not bool:
        val = float(value)
        return val if math.isfinite(val) else None
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ('-inf', 'inf', '+inf', 'nan', ''):
            return None
        try:
            val = float(text)
            return val if math.isfinite(val) else None
        except ValueError:
            return None
    return None


def _extract_loudnorm_json(stderr_text):
    matches = _JSON_BLOCK_RE.findall(stderr_text or '')
    if not matches:
        raise ValueError(f'FFmpeg loudnorm emitted no metrics JSON; tail={stderr_text[-800:] if stderr_text else ""}')
    return json.loads(matches[-1])


def _run_ffmpeg_capture(args, *, timeout=600):
    proc = subprocess.run(
        [str(x) for x in args],
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        timeout=timeout,
        creationflags=_NO_WIN,
    )
    if proc.returncode != 0:
        raise ValueError(f'{Path(str(args[0])).name} failed: {proc.stderr[-2000:]}')
    return proc


def measure_pcm_stats(media_path, *, channels=None, sample_rate=None):
    """Decode local media audio stream into PCM16 and measure peak, clipping, RMS, and DC offset."""
    ffmpeg = core.tool('ffmpeg')
    with tempfile.TemporaryDirectory(prefix='oe-pcm-qc-') as tmp:
        wav_path = Path(tmp) / 'probe.wav'
        cmd = [
            ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
            '-protocol_whitelist', 'file,pipe', '-i', str(media_path), '-map', '0:a:0', '-vn', '-sn', '-dn',
        ]
        if channels is not None:
            cmd.extend(['-ac', str(channels)])
        if sample_rate is not None:
            cmd.extend(['-ar', str(sample_rate)])
        cmd.extend(['-c:a', 'pcm_s16le', '-map_metadata', '-1', str(wav_path)])
        core.run(cmd, timeout=300)
        with wave.open(str(wav_path), 'rb') as handle:
            rate = handle.getframerate()
            ch = handle.getnchannels()
            nframes = handle.getnframes()
            if nframes <= 0:
                raise ValueError(f'{Path(media_path).name} decoded to 0 audio frames')
            raw = np.frombuffer(handle.readframes(nframes), dtype='<i2')
    samples = raw.astype(np.float64) / 32768.0
    abs_samples = np.abs(samples)
    peak_lin = float(abs_samples.max()) if samples.size else 0.0
    rms_lin = float(np.sqrt(np.mean(samples * samples))) if samples.size else 0.0
    clipped = int(np.count_nonzero((raw == 32767) | (raw == -32768)))
    dc_offset = float(np.mean(samples)) if samples.size else 0.0

    ch_i = max(1, int(ch))
    samples_2d = samples.reshape(-1, ch_i)
    if ch_i >= 2:
        left = samples_2d[:, 0]
        right = samples_2d[:, 1]
        mid = 0.5 * (left + right)
        side = 0.5 * (left - right)
        mid_rms = float(np.sqrt(np.mean(mid * mid)))
        side_rms = float(np.sqrt(np.mean(side * side)))
        denom = mid_rms + side_rms
        stereo_width = round(side_rms / denom, 4) if denom > 1e-7 else 0.0
    else:
        stereo_width = 0.0

    mono = np.mean(samples_2d, axis=1) if ch_i > 1 else samples_2d[:, 0]
    quiet_thresh = 10.0 ** (-35.0 / 20.0)
    win_q = max(1, int(round(rate * 0.1)))
    n_qw = len(mono) // win_q
    if n_qw >= 1:
        q_chunks = mono[:n_qw * win_q].reshape(n_qw, win_q)
        q_rms = np.sqrt(np.mean(q_chunks * q_chunks, axis=1))
        quiet_ratio_pct = round(100.0 * float(np.mean(q_rms < quiet_thresh)), 2)
    else:
        quiet_ratio_pct = 100.0 if rms_lin < quiet_thresh else 0.0

    hf_transient_spikes = []
    if rate >= 16000:
        win_hf = max(64, int(round(rate * 0.05)))
        n_hfw = len(mono) // win_hf
        if n_hfw >= 4:
            hf_chunks = mono[:n_hfw * win_hf].reshape(n_hfw, win_hf)
            hann = np.hanning(win_hf)
            win_gain = float(np.sqrt(np.mean(hann * hann))) or 1.0
            spec = np.fft.rfft(hf_chunks * hann, axis=1)
            mag2 = (spec.real * spec.real + spec.imag * spec.imag) / ((win_hf * win_gain) ** 2)
            if win_hf % 2 == 0:
                mag2[:, 1:-1] *= 2.0
            else:
                mag2[:, 1:] *= 2.0
            freqs = np.fft.rfftfreq(win_hf, d=1.0 / rate)
            hf_mask = freqs >= 3500.0
            tot_pow = np.sum(mag2, axis=1)
            hf_pow = np.sum(mag2[:, hf_mask], axis=1) if np.any(hf_mask) else np.zeros(n_hfw)
            hf_ratio_arr = hf_pow / (tot_pow + 1e-18)
            hf_dbfs_arr = 10.0 * np.log10(np.maximum(hf_pow, 1e-12))
            med_hf_db = float(np.median(hf_dbfs_arr))
            for idx in range(n_hfw):
                ratio_v = float(hf_ratio_arr[idx])
                db_v = float(hf_dbfs_arr[idx])
                if ratio_v >= 0.45 and db_v >= -28.0 and (db_v - med_hf_db) >= 10.0:
                    t_s = round((idx + 0.5) * win_hf / rate, 3)
                    hit = {'time_s': t_s, 'hf_ratio': round(ratio_v, 3), 'hf_dbfs': round(db_v, 2)}
                    if hf_transient_spikes and (t_s - hf_transient_spikes[-1]['time_s']) <= 0.15:
                        if db_v > hf_transient_spikes[-1]['hf_dbfs']:
                            hf_transient_spikes[-1] = hit
                    else:
                        hf_transient_spikes.append(hit)
                        if len(hf_transient_spikes) >= 20:
                            break

    return {
        'sample_rate': rate,
        'channels': ch,
        'frames': nframes,
        'duration': round(nframes / rate, 4),
        'sample_peak': round(peak_lin, 6),
        'sample_peak_dbfs': round(20.0 * math.log10(peak_lin), 2) if peak_lin > 0 else -120.0,
        'rms_dbfs': round(20.0 * math.log10(rms_lin), 2) if rms_lin > 0 else -120.0,
        'dc_offset': round(dc_offset, 6),
        'full_scale_clipped_samples': clipped,
        'total_channel_samples': int(samples.size),
        'stereo_width': stereo_width,
        'quiet_ratio_pct': quiet_ratio_pct,
        'hf_transient_spikes': hf_transient_spikes,
    }


def _ebur_prefix(*, channels=None, sample_rate=None, pre_filter=None):
    parts = []
    if channels is not None or sample_rate is not None:
        fmt_opts = []
        if sample_rate is not None:
            fmt_opts.append(f'sample_rates={int(sample_rate)}')
        if channels is not None:
            layout = 'mono' if int(channels) == 1 else 'stereo'
            fmt_opts.append(f'channel_layouts={layout}')
        parts.append('aformat=' + ':'.join(fmt_opts))
    if pre_filter:
        parts.append(pre_filter)
    return ','.join(parts)


def _measure_ebur128(media_path, *, i_target, tp_target, lra_target, channels=None, sample_rate=None, pre_filter=None):
    ffmpeg = core.tool('ffmpeg')
    af_loud = f'loudnorm=I={i_target}:TP={tp_target}:LRA={lra_target}:print_format=json'
    prefix = _ebur_prefix(channels=channels, sample_rate=sample_rate, pre_filter=pre_filter)
    af = f'{prefix},{af_loud}' if prefix else af_loud
    cmd = [
        ffmpeg, '-hide_banner', '-nostdin', '-protocol_whitelist', 'file,pipe',
        '-i', str(media_path), '-map', '0:a:0', '-vn', '-sn', '-dn',
        '-af', af, '-f', 'null', '-',
    ]
    proc = _run_ffmpeg_capture(cmd, timeout=600)
    raw_json = _extract_loudnorm_json(proc.stderr)
    return {
        'integrated_lufs': _parse_loudnorm_float(raw_json.get('input_i')),
        'true_peak_dbtp': _parse_loudnorm_float(raw_json.get('input_tp')),
        'lra_lu': _parse_loudnorm_float(raw_json.get('input_lra')),
        'threshold_lufs': _parse_loudnorm_float(raw_json.get('input_thresh')),
        'target_offset': _parse_loudnorm_float(raw_json.get('target_offset')),
        'raw': raw_json,
    }


def run_audio_master(args):
    source = Path(os.path.expanduser(os.path.expandvars(args.input))).resolve()
    if not source.is_file():
        raise ValueError(f'Input media is not a file: {source}')

    preset_cfg = PRESETS[args.preset]
    target_i = core.number(args.target_lufs, 'target_lufs', -40.0, -5.0) if args.target_lufs is not None else preset_cfg['target_lufs']
    target_tp = core.number(args.true_peak, 'true_peak', -9.0, 0.0) if args.true_peak is not None else preset_cfg['true_peak']
    target_lra = core.number(args.lra, 'lra', 1.0, 20.0) if args.lra is not None else preset_cfg['lra']
    sample_rate = int(args.sample_rate)

    info = core.probe(source)
    if not info.get('has_audio'):
        raise ValueError(f'audio-master requires a local file with an audio stream: {source}')

    src_ch = int(info.get('channels') or 2)
    channels = (1 if src_ch == 1 else 2) if args.channels == 'auto' else (1 if args.channels == 'mono' else 2)

    reverb_ir = getattr(args, 'reverb_ir', None)
    reverb_wet = core.number(getattr(args, 'reverb_wet', 0.18), 'reverb_wet', 0.0, 1.0)
    sidechain = getattr(args, 'sidechain', None)
    sc_threshold = core.number(getattr(args, 'sidechain_threshold', 0.05), 'sidechain_threshold', 0.001, 1.0)
    sc_ratio = core.number(getattr(args, 'sidechain_ratio', 6.0), 'sidechain_ratio', 1.0, 20.0)
    sc_attack = core.number(getattr(args, 'sidechain_attack', 15.0), 'sidechain_attack', 0.1, 2000.0)
    sc_release = core.number(getattr(args, 'sidechain_release', 220.0), 'sidechain_release', 0.1, 5000.0)
    tail_stop_raw = getattr(args, 'tail_stop_at', None)
    tail_stop_at = core.number(tail_stop_raw, 'tail_stop_at', 0.15, 86400.0) if tail_stop_raw is not None else None
    tail_note_window = core.number(getattr(args, 'tail_note_window', 0.40), 'tail_note_window', 0.05, 5.0)
    tail_pad = core.number(getattr(args, 'tail_pad', 2.0), 'tail_pad', 0.3, 8.0)
    tail_reverb_ir = getattr(args, 'tail_reverb_ir', 'cathedral')
    tail_reverb_wet = core.number(getattr(args, 'tail_reverb_wet', 0.62), 'tail_reverb_wet', 0.05, 1.0)
    drone_bridge = getattr(args, 'drone_bridge', None)
    drone_solo_ratio = core.number(getattr(args, 'drone_solo_ratio', 0.40), 'drone_solo_ratio', 0.05, 0.85)
    drone_gain_db = core.number(getattr(args, 'drone_gain_db', -3.0), 'drone_gain_db', -24.0, 6.0)
    sfx_hinge_splice = getattr(args, 'sfx_hinge_splice', None)
    splice_at_raw = getattr(args, 'splice_at', None)
    splice_at = core.number(splice_at_raw, 'splice_at', 0.05, 86400.0) if splice_at_raw is not None else None
    hinge_sfx = getattr(args, 'hinge_sfx', None)
    splice_gap = core.number(getattr(args, 'splice_gap', 0.15), 'splice_gap', 0.0, 1.5)
    muffle_span = getattr(args, 'muffle_span', None)
    muffle_hz = core.number(getattr(args, 'muffle_hz', 600.0), 'muffle_hz', 150.0, 4000.0)
    muffle_db = core.number(getattr(args, 'muffle_db', -5.0), 'muffle_db', -18.0, 0.0)
    delayed_raw = getattr(args, 'delayed_bgm_start', None)
    delayed_bgm_start = core.number(delayed_raw, 'delayed_bgm_start', 0.0, 60.0) if delayed_raw is not None else None
    bgm_fade_in = core.number(getattr(args, 'bgm_fade_in', 0.25), 'bgm_fade_in', 0.01, 5.0)
    impact_raw = getattr(args, 'impact_dip', None)
    impact_dip = core.number(impact_raw, 'impact_dip', 0.05, 86400.0) if impact_raw is not None else None
    impact_dip_ms = core.number(getattr(args, 'impact_dip_ms', 350.0), 'impact_dip_ms', 100.0, 900.0)
    impact_dip_db = core.number(getattr(args, 'impact_dip_db', -18.0), 'impact_dip_db', -45.0, -4.0)
    sub_hit = bool(getattr(args, 'sub_hit', False))
    if sub_hit and impact_dip is None:
        raise ValueError('--sub-hit requires --impact-dip <seconds>')
    eq_role = getattr(args, 'eq_role', None)
    if eq_role is not None and eq_role not in EQ_ROLES:
        raise ValueError(f'Unknown --eq-role {eq_role!r}; choose from {EQ_ROLES}')
    has_fx = bool(
        reverb_ir is not None or sidechain is not None or tail_stop_at is not None or drone_bridge is not None
        or sfx_hinge_splice is not None or muffle_span is not None or delayed_bgm_start is not None
        or impact_dip is not None or eq_role is not None
    )
    if args.measure_only and has_fx:
        raise ValueError('--measure-only cannot be combined with FX options (--reverb-ir, --sidechain, --tail-stop-at, --drone-bridge, --sfx-hinge-splice, --muffle-span, --delayed-bgm-start, --impact-dip, --eq-role)')

    out_cand = Path(args.out).resolve()
    if out_cand.exists() or out_cand.is_symlink():
        raise ValueError(f'Output directory already exists; choose a new directory: {args.out}')

    pcm_before = measure_pcm_stats(source, channels=channels, sample_rate=sample_rate)
    ebur_before = _measure_ebur128(source, i_target=target_i, tp_target=target_tp, lra_target=target_lra,
                                   channels=channels, sample_rate=sample_rate)

    before_i = ebur_before['integrated_lufs']
    ultra_quiet = before_i is None or before_i < -70.0
    if ultra_quiet and not args.measure_only:
        raise ValueError(
            f'Input audio is silent or ultra-quiet ({ebur_before["raw"].get("input_i")} LUFS < -70); '
            'refusing linear loudnorm gain boost (pass --measure-only to inspect)'
        )

    out_wav = out_cand / 'mastered.wav'
    norm_type = None
    ebur_after = None
    pcm_after = None
    fx_meta = {}
    warnings = []

    if pcm_before['full_scale_clipped_samples'] > 0:
        warnings.append(f'Input already contains {pcm_before["full_scale_clipped_samples"]} full-scale clipped samples.')
    if abs(pcm_before['dc_offset']) > 0.02:
        warnings.append(f'Input has noticeable DC offset ({pcm_before["dc_offset"]:+.4f}).')

    if not args.measure_only:
        with tempfile.TemporaryDirectory(prefix='oe-audio-fx-') as fx_tmp:
            work_source, fx_meta = _apply_audio_fx(
                source, fx_tmp,
                sample_rate=sample_rate, channels=channels,
                src_duration=info.get('duration') or pcm_before['duration'],
                reverb_ir=reverb_ir, reverb_wet=reverb_wet,
                sidechain=sidechain, sc_threshold=sc_threshold, sc_ratio=sc_ratio,
                sc_attack=sc_attack, sc_release=sc_release,
                tail_stop_at=tail_stop_at, tail_note_window=tail_note_window,
                tail_pad=tail_pad, tail_reverb_ir=tail_reverb_ir, tail_reverb_wet=tail_reverb_wet,
                drone_bridge=drone_bridge, drone_solo_ratio=drone_solo_ratio, drone_gain_db=drone_gain_db,
                sfx_hinge_splice=sfx_hinge_splice, splice_at=splice_at, hinge_sfx=hinge_sfx, splice_gap=splice_gap,
                muffle_span=muffle_span, muffle_hz=muffle_hz, muffle_db=muffle_db,
                delayed_bgm_start=delayed_bgm_start, bgm_fade_in=bgm_fade_in,
                impact_dip=impact_dip, impact_dip_ms=impact_dip_ms, impact_dip_db=impact_dip_db, sub_hit=sub_hit,
                eq_role=eq_role,
            )
            work_ebur = ebur_before if not fx_meta else _measure_ebur128(
                work_source, i_target=target_i, tp_target=target_tp, lra_target=target_lra,
                channels=channels, sample_rate=sample_rate,
            )
            work_i = work_ebur['integrated_lufs']
            pre_filter = None
            pass2_measured = work_ebur
            if work_i is not None and work_i > -0.5:
                pad_db = math.ceil(work_i) + 6
                pre_filter = f'volume=-{pad_db}dB'
                pass2_measured = _measure_ebur128(
                    work_source, i_target=target_i, tp_target=target_tp, lra_target=target_lra,
                    channels=channels, sample_rate=sample_rate, pre_filter=pre_filter,
                )
                warnings.append(f'Hot input ({work_i:+.2f} LUFS) pre-attenuated by -{pad_db} dB before two-pass loudnorm.')

            out = core.new_directory(out_cand)
            out_wav = out / 'mastered.wav'
            raw_b = pass2_measured['raw']
            prefix = _ebur_prefix(channels=channels, sample_rate=sample_rate, pre_filter=pre_filter)
            af_loud = (
                f'loudnorm=I={target_i}:TP={target_tp}:LRA={target_lra}'
                f':measured_I={raw_b["input_i"]}:measured_TP={raw_b["input_tp"]}'
                f':measured_LRA={raw_b["input_lra"]}:measured_thresh={raw_b["input_thresh"]}'
                f':offset={raw_b["target_offset"]}:linear=true:print_format=json'
            )
            af_pass2 = f'{prefix},{af_loud}' if prefix else af_loud
            ffmpeg = core.tool('ffmpeg')
            cmd2 = [
                ffmpeg, '-hide_banner', '-nostdin', '-n', '-protocol_whitelist', 'file,pipe',
                '-i', str(work_source), '-map', '0:a:0', '-vn', '-sn', '-dn',
                '-af', af_pass2, '-ar', str(sample_rate), '-ac', str(channels),
                '-c:a', 'pcm_s16le', '-map_metadata', '-1', '-map_chapters', '-1', str(out_wav),
            ]
            proc2 = _run_ffmpeg_capture(cmd2, timeout=600)
            try:
                pass2_json = _extract_loudnorm_json(proc2.stderr)
                norm_type = pass2_json.get('normalization_type')
            except ValueError:
                pass

        if not out_wav.is_file():
            raise RuntimeError(f'FFmpeg created no mastered WAV: {out_wav}')

        pcm_after = measure_pcm_stats(out_wav)
        ebur_after = _measure_ebur128(out_wav, i_target=target_i, tp_target=target_tp, lra_target=target_lra)

        after_i = ebur_after['integrated_lufs']
        after_tp = ebur_after['true_peak_dbtp']
        qc_i_ok = after_i is not None and abs(after_i - target_i) <= 1.5
        qc_tp_ok = after_tp is not None and after_tp <= target_tp + 0.3
        qc_clip_ok = pcm_after['full_scale_clipped_samples'] == 0
        pass_qc = bool(qc_i_ok and qc_tp_ok and qc_clip_ok)
        if not qc_i_ok:
            warnings.append(f'Post-master LUFS ({after_i}) deviated >1.5 LU from target {target_i}.')
        if not qc_tp_ok:
            warnings.append(f'Post-master true peak ({after_tp} dBTP) exceeded limit {target_tp}.')
        if not qc_clip_ok:
            warnings.append(f'Post-master WAV has {pcm_after["full_scale_clipped_samples"]} clipped samples.')
    else:
        out = core.new_directory(out_cand)
        pass_qc = bool(
            not ultra_quiet
            and ebur_before['true_peak_dbtp'] is not None
            and ebur_before['true_peak_dbtp'] <= target_tp + 0.3
            and abs(before_i - target_i) <= 1.5
            and pcm_before['full_scale_clipped_samples'] == 0
        )
        if ultra_quiet:
            warnings.append('Input integrated loudness is below -70 LUFS (near-silent).')

    report = {
        'status': 'passed',
        'operation': 'audio-master',
        'mode': 'measure_only' if args.measure_only else 'two_pass_linear_master',
        'preset': args.preset,
        'fx': fx_meta or None,
        'targets': {
            'integrated_lufs': target_i,
            'true_peak_dbtp': target_tp,
            'lra_lu': target_lra,
            'sample_rate': sample_rate,
            'channels': channels,
        },
        'input': {
            'path': str(source),
            'sha256': file_hash.sha256(source),
            'duration': info.get('duration'),
            'source_sample_rate': info.get('sample_rate'),
            'source_channels': info.get('channels'),
        },
        'before': {
            'integrated_lufs': before_i,
            'true_peak_dbtp': ebur_before['true_peak_dbtp'],
            'lra_lu': ebur_before['lra_lu'],
            'threshold_lufs': ebur_before['threshold_lufs'],
            'target_offset': ebur_before['target_offset'],
            'pcm': pcm_before,
        },
        'after': None if args.measure_only else {
            'integrated_lufs': ebur_after['integrated_lufs'],
            'true_peak_dbtp': ebur_after['true_peak_dbtp'],
            'lra_lu': ebur_after['lra_lu'],
            'threshold_lufs': ebur_after['threshold_lufs'],
            'normalization_type': norm_type,
            'pcm': pcm_after,
        },
        'output_media': None if args.measure_only else {
            'path': str(out_wav),
            'bytes': out_wav.stat().st_size,
            'sha256': file_hash.sha256(out_wav),
        },
        'pass_qc': pass_qc,
        'warnings': warnings,
        'boundaries': [
            'Two-pass FFmpeg EBU R128 loudnorm measures source first and applies linear gain + true-peak limiter to PCM16 WAV.',
            'Very short clips (< 3 s) or sparse speech bursts can measure wider EBU R128 gating error than steady dialogue.',
            'Loudness normalization does not replace perceptual listening QC for EQ, sibilance, or background noise.',
        ],
    }
    core.write_json(out / 'loudness-report.json', report)
    return report


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--input', required=True, help='Local audio or video file with an audio stream')
    parser.add_argument('--out', required=True, help='New output directory for mastered.wav and loudness-report.json')
    parser.add_argument('--preset', choices=tuple(PRESETS), default='streaming', help='Target preset: streaming (-14 LUFS), streaming_aac (-14 LUFS / -1.8 dBTP AAC headroom), podcast (-16 LUFS), broadcast (-23 LUFS)')
    parser.add_argument('--target-lufs', type=float, default=None, help='Override target integrated loudness LUFS in [-40, -5]')
    parser.add_argument('--true-peak', type=float, default=None, help='Override maximum true peak dBTP in [-9, 0]')
    parser.add_argument('--lra', type=float, default=None, help='Override loudness range target in [1, 20]')
    parser.add_argument('--sample-rate', type=int, choices=(44100, 48000), default=48000, help='Output WAV sample rate (default 48000)')
    parser.add_argument('--channels', choices=('auto', 'mono', 'stereo'), default='auto', help='Output channel layout (default auto)')
    parser.add_argument('--reverb-ir', default=None, help='Optional room preset (room|hall|cathedral|tunnel|plate) or local impulse WAV path for FFmpeg afir')
    parser.add_argument('--reverb-wet', type=float, default=0.18, help='Reverb wet mix in [0, 1] when --reverb-ir is set (default 0.18)')
    parser.add_argument('--sidechain', default=None, help='Optional voice/SFX key WAV to sidechain-duck this audio via FFmpeg sidechaincompress')
    parser.add_argument('--sidechain-threshold', type=float, default=0.05, help='Sidechain threshold in [0.001, 1.0] (default 0.05)')
    parser.add_argument('--sidechain-ratio', type=float, default=6.0, help='Sidechain compression ratio in [1, 20] (default 6.0)')
    parser.add_argument('--sidechain-attack', type=float, default=15.0, help='Sidechain attack ms in [0.1, 2000] (default 15)')
    parser.add_argument('--sidechain-release', type=float, default=220.0, help='Sidechain release ms in [0.1, 5000] (default 220)')
    parser.add_argument('--tail-stop-at', type=float, default=None, help='Cut and isolate final note before this timestamp (sec) and ring out reverb tail into silence')
    parser.add_argument('--tail-note-window', type=float, default=0.40, help='Isolated final-note slice seconds before --tail-stop-at (default 0.40)')
    parser.add_argument('--tail-pad', type=float, default=2.0, help='Silent reverb tail headroom seconds after --tail-stop-at (default 2.0)')
    parser.add_argument('--tail-reverb-ir', default='cathedral', help='Reverb IR preset or WAV for --tail-stop-at (default cathedral)')
    parser.add_argument('--tail-reverb-wet', type=float, default=0.62, help='Reverb wet mix for --tail-stop-at in [0.05, 1.0] (default 0.62)')
    parser.add_argument('--drone-bridge', default=None, help='Optional drone WAV to play solo first and crossfade smoothly into incoming track')
    parser.add_argument('--drone-solo-ratio', type=float, default=0.40, help='Fraction of drone played solo before music enters (default 0.40)')
    parser.add_argument('--drone-gain-db', type=float, default=-3.0, help='Gain trim dB for --drone-bridge (default -3.0)')
    parser.add_argument('--sfx-hinge-splice', default=None, help='Incoming Track B WAV spliced after --splice-at via impact SFX hinge')
    parser.add_argument('--splice-at', type=float, default=None, help='Timeline timestamp (sec) to cut Track A and fire --hinge-sfx')
    parser.add_argument('--hinge-sfx', default=None, help='Optional impact/gunshot SFX WAV mixed across --splice-at')
    parser.add_argument('--splice-gap', type=float, default=0.15, help='Gap seconds before Track B enters after --splice-at (default 0.15)')
    parser.add_argument('--muffle-span', default=None, help='Optional START:END seconds for subjective low-pass muffle immersion block')
    parser.add_argument('--muffle-hz', type=float, default=600.0, help='Low-pass cutoff Hz during --muffle-span (default 600.0)')
    parser.add_argument('--muffle-db', type=float, default=-5.0, help='Gain dB during --muffle-span (default -5.0)')
    parser.add_argument('--delayed-bgm-start', type=float, default=None, help='Prepend cold-open silence (sec) before BGM fades in')
    parser.add_argument('--bgm-fade-in', type=float, default=0.25, help='Fade-in seconds for --delayed-bgm-start (default 0.25)')
    parser.add_argument('--impact-dip', type=float, default=None, help='Impact timestamp (sec) for pre-hit vacuum silence dip')
    parser.add_argument('--impact-dip-ms', type=float, default=350.0, help='Pre-hit vacuum dip duration in ms [100, 900] (default 350)')
    parser.add_argument('--impact-dip-db', type=float, default=-18.0, help='Pre-hit vacuum dip attenuation dB [-45, -4] (default -18)')
    parser.add_argument('--sub-hit', action='store_true', help='Mix clean 68->28Hz sub-bass drop at --impact-dip')
    parser.add_argument('--eq-role', choices=EQ_ROLES, default=None, help='Optional drama mix EQ preset: bgm_under_dialogue (HPF 200Hz) or dialogue_clarity (HPF 80Hz + 3kHz presence + gentle compression)')
    parser.add_argument('--measure-only', action='store_true', help='Measure loudness & clipping QC without rendering mastered.wav')
    args = parser.parse_args(argv)
    try:
        report = run_audio_master(args)
    except Exception as exc:
        print(json.dumps({'status': 'failed', 'error': str(exc)}, ensure_ascii=False, indent=1))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
