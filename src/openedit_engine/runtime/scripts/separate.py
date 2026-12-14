"""Offline human-voice separation for a plan's audio: htdemucs ONNX, no torch, no host token.

Reads any media ffmpeg can decode, resamples it to 44.1 kHz stereo, runs the demucs ONNX model in
overlapping chunks, and writes `vocals.wav` plus `accompaniment.wav` (optionally all four stems) into
a new output directory, with a `separation.json` report. The model and `onnxruntime` are the caller's
prerequisites: this Skill ships neither and never installs packages.

Chunking lives here because the model has no front end: the input is the raw waveform and the segment
length comes from the model's own input shape. Overlapping chunks are combined with a triangular
window; the zero-padded tail of the last chunk is discarded rather than extrapolated.
"""
import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
import wave
from pathlib import Path
import file_hash

import numpy as np

import editor
import runtime_paths

RATE = 44100
CHANNELS = 2
STEM_NAMES = ('drums', 'bass', 'other', 'vocals')
MODEL_NAME = 'htdemucs_fp16weights.onnx'
MODEL_BYTES = 165612636
MODEL_SOURCE = 'hf-mirror StemSplitio/htdemucs-onnx'


def decode(path):
    """Decode any media to (samples, 2) float32 at 44.1 kHz through ffmpeg, then read it with the stdlib."""
    with tempfile.TemporaryDirectory(prefix='separation-') as tmp:
        target = Path(tmp) / 'decoded.wav'
        editor.run([editor.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
                    '-i', str(path), '-vn', '-ac', str(CHANNELS), '-ar', str(RATE),
                    '-c:a', 'pcm_s16le', str(target)], timeout=600)
        with wave.open(str(target), 'rb') as handle:
            if handle.getsampwidth() != 2 or handle.getnchannels() != CHANNELS:
                raise ValueError('ffmpeg did not deliver 16-bit stereo PCM for separation')
            raw = np.frombuffer(handle.readframes(handle.getnframes()), dtype='<i2')
    samples = raw.reshape(-1, CHANNELS).astype(np.float32) / 32768.0
    if samples.shape[0] == 0:
        raise ValueError(f'{Path(path).name} decoded to 0 audio samples; separation needs audible audio')
    return samples


def model_path(explicit):
    """--model, env vars, or %LOCALAPPDATA%\\OpenEditTools\\models\\demucs; never downloads weights."""
    candidate = explicit or os.environ.get('OPENEDIT_DEMUCS_MODEL')
    if candidate:
        path = Path(os.path.expanduser(os.path.expandvars(str(candidate)))).resolve()
        if not path.is_file():
            raise ValueError(f'Demucs model is not a file: {path}')
        return path
    discovered = runtime_paths.discover_model('demucs', include_env=False)
    if discovered is not None and discovered.is_file():
        return discovered
    raise ValueError(
        f'Offline separation needs the demucs ONNX model: pass --model PATH, set OPENEDIT_DEMUCS_MODEL, '
        f'or place {MODEL_NAME} under %LOCALAPPDATA%\\OpenEditTools\\models\\demucs\\. '
        f'This Skill ships no weights; the file measured here is {MODEL_NAME} ({MODEL_BYTES:,} B) from {MODEL_SOURCE}.'
    )


def session_for(model, *, device='cpu', gpu=False):
    """Open the model on CPU or optional CUDA/DirectML, reading segment length from its input graph."""
    if gpu or (device and device != 'cpu'):
        runtime_paths.prepare_cuda_dlls()
    try:
        import onnxruntime as ort
    except ImportError:
        raise ValueError(
            'Human voice separation needs onnxruntime in the interpreter running this script; '
            'install it there (pip install onnxruntime). This Skill never installs packages itself, '
            'and torch is not required.')
    providers = runtime_paths.resolve_ort_providers(ort.get_available_providers(), device=device, gpu=gpu)
    try:
        session = ort.InferenceSession(str(model), providers=providers)
    except Exception as error:  # onnxruntime raises its own RuntimeError family, not OSError
        raise ValueError(f'onnxruntime could not initialize {model.name}: {error}. '
                         'A "bad allocation" here is memory pressure: close other applications and retry.')
    waveform = session.get_inputs()[0]
    stems = session.get_outputs()[0]
    if len(waveform.shape) != 3 or waveform.shape[1] != CHANNELS:
        raise ValueError(f'Demucs model input must be [1, {CHANNELS}, samples], got {waveform.shape}')
    if len(stems.shape) != 4 or stems.shape[1] != len(STEM_NAMES):
        raise ValueError(f'Demucs model must return {len(STEM_NAMES)} stems, got {stems.shape}')
    return session, int(waveform.shape[2]), session.get_providers()


def separate(mix, session, segment, overlap, verbose):
    """Overlapping chunk inference + triangular window; the padded tail is zeroed, never extrapolated."""
    samples = mix.shape[0]
    hop = max(1, int(segment * (1.0 - overlap)))
    window = np.concatenate([np.arange(1, segment // 2 + 1),
                             np.arange(segment - segment // 2, 0, -1)]).astype(np.float32)
    window /= window.max()
    accumulated = np.zeros((len(STEM_NAMES), samples, CHANNELS), dtype=np.float64)
    weight = np.zeros(samples, dtype=np.float64)
    chunks = 0
    started = time.time()
    for start in range(0, samples, hop):
        chunk = mix[start:start + segment]
        if chunk.shape[0] < segment:
            chunk = np.pad(chunk, ((0, segment - chunk.shape[0]), (0, 0)))
        stems = session.run(None, {'mix': chunk.T[None].astype(np.float32)})[0][0]
        take = min(segment, samples - start)
        for index in range(len(STEM_NAMES)):
            accumulated[index, start:start + take] += stems[index].T[:take] * window[:take, None]
        weight[start:start + take] += window[:take]
        chunks += 1
        if verbose:
            print(f'chunk {chunks}: start={start} samples={take}', file=sys.stderr, flush=True)
    quiet = weight < 0.01
    weight = np.maximum(weight, 1e-6)
    return ([np.where(quiet[:, None], 0.0, accumulated[index] / weight[:, None])
             for index in range(len(STEM_NAMES))], chunks, time.time() - started)


def write_wav(path, data):
    pcm = np.clip(data, -1.0, 1.0)
    pcm = (pcm * 32767.0).astype('<i2')
    with wave.open(str(path), 'wb') as handle:
        handle.setnchannels(data.shape[1])
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes(pcm.tobytes())


def digest(path):
    return file_hash.sha256(path).upper()


def _extract_surround_center(source, out, source_info, *, stems='pair'):
    """Lossless surround Center-channel dialogue extraction (5.1/7.1) without AI re-synthesis."""
    ffmpeg = editor.tool('ffmpeg')
    ch = int(source_info.get('channels') or 0)
    if ch < 6:
        raise ValueError(f'Surround center extraction requires >=6 channels (5.1/7.1), got {ch}')
    out.mkdir(parents=True)
    vocals_wav = out / 'vocals.wav'
    acc_wav = out / 'accompaniment.wav'
    # ITU/FFmpeg 5.1/7.1 layout order: c0=FL, c1=FR, c2=FC (center dialogue), c3=LFE, c4=BL/SL, c5=BR/SR
    if ch >= 8:
        acc_pan = 'pan=stereo|c0=0.65*c0+0.45*c4+0.35*c6+0.30*c3|c1=0.65*c1+0.45*c5+0.35*c7+0.30*c3'
    else:
        acc_pan = 'pan=stereo|c0=0.70*c0+0.50*c4+0.35*c3|c1=0.70*c1+0.50*c5+0.35*c3'
    editor.run([
        ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
        '-i', str(source), '-vn', '-af', 'pan=stereo|c0=c2|c1=c2',
        '-ar', str(RATE), '-ac', str(CHANNELS), '-c:a', 'pcm_s16le', str(vocals_wav),
    ], timeout=600)
    editor.run([
        ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
        '-i', str(source), '-vn', '-af', acc_pan,
        '-ar', str(RATE), '-ac', str(CHANNELS), '-c:a', 'pcm_s16le', str(acc_wav),
    ], timeout=600)
    if stems == 'all':
        for idx, sname in ((0, 'fl'), (1, 'fr'), (2, 'fc'), (3, 'lfe'), (4, 'sl'), (5, 'sr')):
            editor.run([
                ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
                '-i', str(source), '-vn', '-af', f'pan=stereo|c0=c{idx}|c1=c{idx}',
                '-ar', str(RATE), '-ac', str(CHANNELS), '-c:a', 'pcm_s16le', str(out / f'stem-{sname}.wav'),
            ], timeout=600)

    def _wav_rms(path):
        with wave.open(str(path), 'rb') as h:
            raw = np.frombuffer(h.readframes(h.getnframes()), dtype='<i2').astype(np.float64) / 32768.0
        return float(np.sqrt(np.mean(raw ** 2))) if raw.size else 0.0, int(raw.size // CHANNELS)

    v_rms, n_samples = _wav_rms(vocals_wav)
    a_rms, _ = _wav_rms(acc_wav)
    report = {
        'status': 'passed',
        'strategy': 'surround-center',
        'input': str(source),
        'out': str(out),
        'source_channels': ch,
        'source_layout': source_info.get('channel_layout'),
        'sample_rate': RATE,
        'channels': CHANNELS,
        'samples': n_samples,
        'seconds': round(n_samples / RATE, 3),
        'stem_rms': {'vocals': round(v_rms, 5), 'accompaniment': round(a_rms, 5)},
        'files': {path.name: path.stat().st_size for path in sorted(out.glob('*.wav'))},
        'boundaries': [
            'Extracted discrete Center (FC) dialogue and non-Center M&E bed directly from surround channels without Demucs re-synthesis.',
        ],
    }
    (out / 'separation.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    return report


def run_separation(args):
    source = Path(os.path.expanduser(os.path.expandvars(args.input)))
    if not source.is_file():
        raise ValueError(f'Input media is not a file: {source}')
    out = Path(args.out).resolve()
    if out.exists():
        raise ValueError(f'Output directory already exists; build a new named version: {out}')
    if not 0.0 <= args.overlap < 0.5:
        raise ValueError('--overlap must be in [0, 0.5): the window needs more than half a segment')

    strategy = getattr(args, 'strategy', 'auto')
    source_info = editor.probe(source)
    if not source_info.get('has_audio'):
        raise ValueError(f'{source.name} has no audio stream')
    src_ch = int(source_info.get('channels') or 0)
    if strategy == 'surround-center' or (strategy == 'auto' and src_ch >= 6):
        return _extract_surround_center(source, out, source_info, stems=args.stems)

    import cloud_runtime
    cloud_res = cloud_runtime.maybe_route_to_cloud(
        'separate',
        input_path=source,
        out_dir=out,
        params={'stems': args.stems},
        force_local=bool(getattr(args, 'local_only', False)),
    )
    if cloud_res is not None:
        return cloud_res

    model = model_path(args.model)
    session, segment, providers = session_for(
        model, device=getattr(args, 'device', 'cpu'), gpu=getattr(args, 'gpu', False),
    )
    mix = decode(source)
    stems, chunks, elapsed = separate(mix, session, segment, args.overlap, args.verbose)

    out.mkdir(parents=True)
    vocals = stems[STEM_NAMES.index('vocals')]
    accompaniment = np.sum([stems[index] for index in range(len(STEM_NAMES))
                            if STEM_NAMES[index] != 'vocals'], axis=0)
    write_wav(out / 'vocals.wav', vocals)
    write_wav(out / 'accompaniment.wav', accompaniment)
    if args.stems == 'all':
        for name, data in zip(STEM_NAMES, stems):
            write_wav(out / f'stem-{name}.wav', data)

    reconstruction = np.sum(stems, axis=0)
    mix_norm = float(np.linalg.norm(mix.ravel()))
    report = {
        'status': 'passed',
        'strategy': 'demucs',
        'input': str(source),
        'out': str(out),
        'model': {'path': str(model), 'bytes': model.stat().st_size, 'sha256': digest(model),
                  'segment': segment, 'stems': list(STEM_NAMES)},
        'providers': list(providers),
        'sample_rate': RATE,
        'channels': CHANNELS,
        'samples': int(mix.shape[0]),
        'seconds': round(mix.shape[0] / RATE, 3),
        'overlap': args.overlap,
        'chunks': chunks,
        'inference_seconds': round(elapsed, 2),
        # Relative error is undefined for silence; RMS below still measures any output signal.
        'reconstruction_rel_err': (round(float(np.linalg.norm((reconstruction - mix).ravel())) /
                                         mix_norm, 6) if mix_norm else None),
        'stem_rms': {name: round(float(np.sqrt((stems[index] ** 2).mean())), 5)
                     for index, name in enumerate(STEM_NAMES)},
        'files': {path.name: path.stat().st_size for path in sorted(out.glob('*.wav'))},
        'boundaries': [
            f'Providers: {", ".join(providers)}, fp16 weights; both the model and onnxruntime are caller-supplied.',
            'Stems sum back to the mixture inside the windowed region; the padded tail is discarded.',
            'Real music was not measured here: stem order follows the demucs convention and was only '
            'cross-checked by energy on a synthetic mix (no drums, no bass).',
        ],
    }
    (out / 'separation.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    return report


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--input', required=True, help='media ffmpeg can decode')
    parser.add_argument('--out', required=True, help='new directory for the stems and report')
    parser.add_argument('--model', help=f'demucs ONNX weights, else OPENEDIT_DEMUCS_MODEL (e.g. {MODEL_NAME})')
    parser.add_argument('--stems', default='pair', choices=('pair', 'all'),
                        help="'pair' writes vocals + accompaniment, 'all' adds the four raw stems")
    parser.add_argument('--overlap', type=float, default=0.25, help='chunk overlap fraction, default 0.25')
    parser.add_argument('--strategy', choices=('auto', 'surround-center', 'demucs'), default='auto',
                        help='auto uses lossless Center-channel extraction on 5.1/7.1 surround else Demucs ONNX')
    parser.add_argument('--device', choices=('cpu', 'cuda', 'auto'), default='cpu', help='Execution device (default cpu)')
    parser.add_argument('--gpu', action='store_true', help='Prefer CUDA/DirectML ORT provider when available')
    parser.add_argument('--local-only', action='store_true', help='Bypass cloud_thin/hybrid auto-routing and run strictly locally')
    parser.add_argument('--verbose', action='store_true', help='chunk progress on stderr')
    args = parser.parse_args(argv)
    try:
        report = run_separation(args)
    except Exception as error:  # keep the JSON-only stdout contract, like editor.py does
        print(json.dumps({'status': 'failed', 'error': str(error)}, ensure_ascii=False, indent=1))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
