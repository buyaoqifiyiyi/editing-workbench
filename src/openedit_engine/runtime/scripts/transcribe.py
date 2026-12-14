"""Offline transcription for a plan's audio: faster-whisper on CPU, local weights only, no network, no host token.

Reads any media ffmpeg can decode, resamples it to 16 kHz mono, transcribes segments with a local CTranslate2
Whisper model, and writes `transcript.json` (report), `transcript.txt` (timeline) and `字幕.srt`. The model and
`faster-whisper` are the caller's prerequisites: this Skill ships neither and never installs packages. The hub
offline switches are set before the import so a missing model can never turn into a download.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path
import file_hash

import numpy as np

import editor
import runtime_paths

RATE = 16000
COMPUTE_TYPES = ('int8', 'int8_float32', 'float32')
COMPUTE_TYPES_CUDA = ('float16', 'int8_float16', 'int8', 'float32')
MODEL_CACHES = (('models--Systran--faster-whisper-base', 145217532),
                ('models--Systran--faster-whisper-tiny', 75538270))
_WHISPERX_WORKER = Path(__file__).resolve().with_name('whisperx_worker.py')
_NO_WIN = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0


def decode(path):
    """Decode any media to (samples,) float32 at 16 kHz mono through ffmpeg, then read it with the stdlib."""
    with tempfile.TemporaryDirectory(prefix='transcribe-') as tmp:
        target = Path(tmp) / 'decoded.wav'
        editor.run([editor.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
                    '-protocol_whitelist', 'file,pipe', '-i', str(path), '-vn', '-ac', '1', '-ar', str(RATE), '-c:a', 'pcm_s16le', str(target)],
                   timeout=600)
        with wave.open(str(target), 'rb') as handle:
            if handle.getsampwidth() != 2 or handle.getnchannels() != 1 or handle.getframerate() != RATE:
                raise ValueError('ffmpeg did not deliver 16 kHz mono 16-bit PCM for transcription')
            frames = handle.getnframes()
            raw = np.frombuffer(handle.readframes(frames), dtype='<i2')
    if frames == 0:
        raise ValueError(f'{Path(path).name} decoded to 0 audio samples; transcription needs audible speech')
    return raw.astype(np.float32) / 32768.0


def resolve_model(explicit):
    """--model, env vars, or %LOCALAPPDATA%\\OpenEditTools\\models; HF cache or directory holding model.bin."""
    candidate = explicit or os.environ.get('OPENEDIT_WHISPER_MODEL')
    if candidate:
        root = Path(os.path.expanduser(os.path.expandvars(str(candidate)))).resolve()
    else:
        root = runtime_paths.discover_model('whisper', include_env=False)
        if root is None:
            listing = ', '.join(f'{name} (model.bin {size:,} B)' for name, size in MODEL_CACHES)
            raise ValueError(
                'Offline transcription needs a local faster-whisper model: pass --model DIR, set '
                'OPENEDIT_WHISPER_MODEL, or place weights under %LOCALAPPDATA%\\OpenEditTools\\models\\. '
                f'This Skill ships no weights; the caches measured here are {listing}, '
                'either the HF cache directory or its snapshot directory.'
            )
    if not root.is_dir():
        raise ValueError(f'Whisper model directory does not exist: {root}')
    snapshots = root / 'snapshots'
    if snapshots.is_dir():
        found = sorted(path for path in snapshots.iterdir() if (path / 'model.bin').is_file())
        if not found:
            raise ValueError(f'No snapshot with model.bin under {snapshots}')
        return found[-1]
    if (root / 'model.bin').is_file():
        return root
    raise ValueError(f'{root} is neither a snapshot directory nor a HuggingFace cache directory for '
                     'faster-whisper (needs model.bin)')


def model_files(model_dir):
    files = []
    for name in sorted(path.name for path in model_dir.iterdir() if path.is_file()):
        path = model_dir / name
        files.append({'file': name, 'bytes': path.stat().st_size,
                      'sha256': sha256(path) if name == 'model.bin' else None})
    return files


def sha256(path):
    return file_hash.sha256(path).upper()


def resolve_device(device='cpu', gpu=False):
    """Resolve deterministic CTranslate2 execution device ('cpu' by default; 'cuda' when GPU enabled)."""
    req = (device or 'cpu').strip().lower()
    if req not in ('cpu', 'cuda', 'auto'):
        raise ValueError(f'Unsupported transcription device: {device}; choose cpu, cuda, or auto')
    if gpu and req == 'cpu':
        req = 'auto'
    if req == 'cpu':
        return 'cpu'
    runtime_paths.prepare_cuda_dlls()
    try:
        import ctranslate2
        cuda_count = int(ctranslate2.get_cuda_device_count())
    except Exception:
        cuda_count = 0
    if cuda_count > 0:
        return 'cuda'
    if req == 'cuda':
        raise ValueError('CUDA device requested for faster-whisper, but no CUDA GPU is available')
    return 'cpu'


def load_model(model_dir, compute_type, threads, *, device='cpu'):
    """Import and open the model offline; both the runtime and the weights are caller-supplied."""
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['TRANSFORMERS_OFFLINE'] = '1'
    if device == 'cuda':
        runtime_paths.prepare_cuda_dlls()
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise ValueError(
            'Offline transcription needs faster-whisper in the interpreter running this script; install it '
            'there (pip install faster-whisper). It runs on CTranslate2 and does not need torch. This Skill '
            'never installs packages itself.')
    kwargs = {'device': device, 'compute_type': compute_type, 'local_files_only': True}
    if threads and device == 'cpu':
        kwargs['cpu_threads'] = threads
    started = time.perf_counter()
    try:
        model = WhisperModel(str(model_dir), **kwargs)
    except Exception as error:  # CTranslate2 raises its own RuntimeError family, not OSError
        raise ValueError(f'faster-whisper could not load {model_dir.name}: {error}')
    return model, time.perf_counter() - started


def srt_timestamp(seconds):
    milliseconds = max(0, int(round(seconds * 1000)))
    hours, rest = divmod(milliseconds, 3600000)
    minutes, rest = divmod(rest, 60000)
    whole, milliseconds = divmod(rest, 1000)
    return f'{hours:02d}:{minutes:02d}:{whole:02d},{milliseconds:03d}'


def srt_text(segments):
    lines = []
    for index, segment in enumerate(segments, start=1):
        text = segment['text'].strip()
        if not text:
            continue
        lines += [str(index), f"{srt_timestamp(segment['start'])} --> {srt_timestamp(segment['end'])}", text, '']
    return '\n'.join(lines)


def word_cues(segments, duration):
    """Validate model words without inventing durations, text or character-level timestamps."""
    limit = editor.us(editor.number(duration, 'word source duration', .000001))
    cues, previous_end = [], None
    for segment_index, segment in enumerate(segments):
        if not isinstance(segment, dict):
            raise ValueError('Word-level transcript segments must be objects')
        words = segment.get('words')
        if not isinstance(words, list) or not words:
            raise ValueError('Word-level transcript requires nonempty model words for each segment')
        a = editor.us(editor.number(segment.get('start'), 'word segment start'))
        b = editor.us(editor.number(segment.get('end'), 'word segment end'))
        if b <= a or b > limit:
            raise ValueError('Word segment range is invalid or beyond source duration')
        text_parts = []
        for word_index, word in enumerate(words):
            if not isinstance(word, dict):
                raise ValueError('Each model word must be an object')
            text = word.get('word')
            if not isinstance(text, str) or not text.strip() or '\x00' in text:
                raise ValueError('Each model word requires nonempty original text without NUL')
            start = editor.us(editor.number(word.get('start'), 'word start'))
            end = editor.us(editor.number(word.get('end'), 'word end'))
            editor.number(word.get('probability'), 'word probability', 0, 1)
            if end <= start:
                raise ValueError('Model word has nonpositive duration; do not invent an interval')
            if start < a or end > b or (previous_end is not None and start < previous_end):
                raise ValueError('Model words overlap, are unordered or extend outside their segment')
            previous_end = end
            text_parts.append(text)
            cues.append({'text': text, 'start': start / 1e6, 'end': end / 1e6,
                         'segment_index': segment_index, 'word_index': word_index})
        if ''.join(text_parts) != segment.get('text'):
            raise ValueError('Model word text does not exactly reconstruct the original segment')
    return cues


def _write_pcm16_wav(wav_path, samples_f32, rate=RATE):
    pcm = np.clip(np.round(samples_f32 * 32768.0), -32768, 32767).astype('<i2')
    with wave.open(str(wav_path), 'wb') as handle:
        handle.setparams((1, 2, int(rate), 0, 'NONE', 'not compressed'))
        handle.writeframes(pcm.tobytes())


def _run_whisperx_worker(whisperx_py, wav_path, seg_in_path, seg_out_path, *, language, device, align_model=None, diarize=False, hf_token_env='HF_TOKEN'):
    cmd = [
        str(whisperx_py), str(_WHISPERX_WORKER),
        '--audio', str(wav_path),
        '--segments-in', str(seg_in_path),
        '--segments-out', str(seg_out_path),
        '--language', str(language),
        '--device', str(device),
    ]
    if align_model:
        cmd.extend(['--align-model', str(align_model)])
    if diarize:
        cmd.append('--diarize')
        cmd.extend(['--hf-token-env', str(hf_token_env or 'HF_TOKEN')])
    proc = subprocess.run(
        cmd, capture_output=True, text=True, encoding='utf-8', errors='replace',
        timeout=1800, creationflags=_NO_WIN,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or '').strip()[-1500:]
        raise RuntimeError(f'WhisperX worker failed (exit {proc.returncode}): {detail}')
    return json.loads(Path(seg_out_path).read_text(encoding='utf-8'))


def _reconcile_aligned_words(orig_text, raw_words, seg_start, seg_end, global_prev_end):
    """Map WhisperX aligned words back onto orig_text with monotonic, positive-duration intervals."""
    if not raw_words or not orig_text.strip():
        return []
    rebuilt = []
    cursor = 0
    for idx, rw in enumerate(raw_words):
        if not isinstance(rw, dict):
            continue
        token = str(rw.get('word') or '')
        stripped = token.strip()
        if not stripped:
            continue
        pos = orig_text.find(stripped, cursor)
        if pos == -1:
            pos = orig_text.lower().find(stripped.lower(), cursor)
        if pos == -1:
            return []
        end_pos = pos + len(stripped)
        if not rebuilt and pos > 0:
            chunk_text = orig_text[:end_pos]
        else:
            chunk_text = orig_text[cursor:end_pos]
        cursor = end_pos
        s = float(rw.get('start') if rw.get('start') is not None else seg_start)
        e = float(rw.get('end') if rw.get('end') is not None else max(s + 0.01, seg_end))
        prob = rw.get('probability', rw.get('score', 0.85))
        prob = max(0.0, min(1.0, float(0.85 if prob is None else prob)))
        entry = {'word': chunk_text, 'start': s, 'end': e, 'probability': round(prob, 4)}
        if rw.get('speaker'):
            entry['speaker'] = str(rw['speaker'])
        rebuilt.append(entry)
    if not rebuilt:
        return []
    if cursor < len(orig_text):
        rebuilt[-1]['word'] = rebuilt[-1]['word'] + orig_text[cursor:]
    if ''.join(w['word'] for w in rebuilt) != orig_text:
        return []

    prev = max(seg_start, global_prev_end if global_prev_end is not None else seg_start)
    for idx, w in enumerate(rebuilt):
        remain = len(rebuilt) - idx
        max_end = max(seg_end - 0.001 * (remain - 1), prev + 0.001)
        s = max(prev, min(w['start'], max_end - 0.001))
        e = max(s + 0.001, min(w['end'], seg_end))
        if idx == len(rebuilt) - 1:
            e = max(s + 0.001, min(max(e, w['end']), seg_end))
        w['start'] = round(s, 3)
        w['end'] = round(e, 3)
        prev = w['end']
    return rebuilt


def run_transcription(args, *, allow_segment_fallback=False):
    source = Path(os.path.expanduser(os.path.expandvars(args.input))).resolve()
    if not source.is_file():
        raise ValueError(f'Input media is not a file: {source}')
    out = Path(args.out).resolve()
    if out.exists():
        raise ValueError(f'Output directory already exists; build a new named version: {out}')
    if not 1 <= args.beam_size <= 10:
        raise ValueError('--beam-size must be in [1, 10]')
    actual_device = resolve_device(getattr(args, 'device', 'cpu'), getattr(args, 'gpu', False))
    compute_type = args.compute_type or ('float16' if actual_device == 'cuda' else 'int8')
    if actual_device == 'cuda':
        if compute_type not in COMPUTE_TYPES_CUDA:
            raise ValueError(f'--compute-type must be one of {COMPUTE_TYPES_CUDA} on CUDA')
    elif compute_type not in COMPUTE_TYPES:
        raise ValueError(f'--compute-type must be one of {COMPUTE_TYPES} on CPU')
    if args.language != 'auto' and not re.fullmatch(r'[a-z]{2,3}', args.language):
        raise ValueError("--language must be 'auto' or a two-to-three letter code such as zh or en")
    want_words = bool(getattr(args, 'word_timestamps', False))
    if type(getattr(args, 'word_timestamps', False)) is not bool and hasattr(args, 'word_timestamps'):
        raise ValueError('--word-timestamps must be a boolean')
    use_align = bool(getattr(args, 'align', False))
    use_diarize = bool(getattr(args, 'diarize', False))
    if use_align:
        want_words = True
    task = getattr(args, 'task', 'transcribe')
    if task not in ('transcribe', 'translate'):
        raise ValueError('--task must be transcribe or translate')
    if task == 'translate' and (want_words or use_align or use_diarize):
        raise ValueError('English translation uses segment timestamps. Omit --word-timestamps, --align, and --diarize.')

    import cloud_runtime
    cloud_res = cloud_runtime.maybe_route_to_cloud(
        'transcribe',
        input_path=source,
        out_dir=out,
        params={
            'language': None if args.language == 'auto' else args.language,
            'task': task,
            'word_align': bool(use_align or want_words),
            'diarize': bool(use_diarize),
        },
        force_local=bool(getattr(args, 'local_only', False)),
    )
    if cloud_res is not None:
        return cloud_res

    whisperx_py = None
    hf_token_env = getattr(args, 'hf_token_env', 'HF_TOKEN') or 'HF_TOKEN'
    if use_align or use_diarize:
        whisperx_py = runtime_paths.discover_whisperx_python()
        if whisperx_py is None:
            raise ValueError(
                'WhisperX isolated Python environment was not found; install whisperx under '
                '%LOCALAPPDATA%\\OpenEditTools\\venvs\\whisperx or set OPENEDIT_WHISPERX_PYTHON.'
            )
        if use_diarize and not os.environ.get(hf_token_env, '').strip():
            raise ValueError(
                f'Speaker diarization requires a HuggingFace read token in env var {hf_token_env!r} '
                '(and accepting pyannote/speaker-diarization-3.1 model terms on HuggingFace).'
            )
    source_hash = sha256(source) if want_words else None

    model_dir = resolve_model(args.model)
    files = model_files(model_dir)
    model_bin = model_dir / 'model.bin'
    model, load_seconds = load_model(model_dir, compute_type, args.threads, device=actual_device)
    if task == 'translate' and model.supported_languages == ['en']:
        raise ValueError('English translation requires a multilingual Whisper model, such as faster-whisper-base')

    audio = decode(source)
    seconds = audio.shape[0] / RATE
    if args.max_seconds:
        if not 0 < args.max_seconds <= seconds:
            raise ValueError(f'--max-seconds must be inside the media ({seconds:.3f} s), or omitted')
        audio = audio[:int(args.max_seconds * RATE)]
    if args.verbose:
        print(f'transcribing {audio.shape[0] / RATE:.3f} s from {source.name}', file=sys.stderr, flush=True)

    language = None if args.language == 'auto' else args.language
    started = time.perf_counter()
    iterator, info = model.transcribe(audio, language=language, task=task, beam_size=args.beam_size,
                                      vad_filter=not args.no_vad, condition_on_previous_text=True,
                                      word_timestamps=want_words)
    segments = []
    for segment in iterator:
        start, end = round(segment.start, 3), round(segment.end, 3)
        if task == 'translate':
            start, end = max(0.0, start), min(end, round(audio.shape[0] / RATE, 3))
            if end <= start:
                continue
        item = {'id': len(segments), 'start': start, 'end': end,
                'text': segment.text, 'avg_logprob': round(segment.avg_logprob, 4),
                'no_speech_prob': round(segment.no_speech_prob, 4),
                'compression_ratio': round(segment.compression_ratio, 4)}
        if want_words:
            item['words'] = [{'word': word.word, 'start': round(word.start, 3), 'end': round(word.end, 3),
                              'probability': round(word.probability, 4)} for word in segment.words or []]
        segments.append(item)
    infer_seconds = time.perf_counter() - started
    alignment_mode = 'model_segment'
    speakers_summary = []
    if (use_align or use_diarize) and segments:
        align_lang = args.language if args.language != 'auto' else info.language
        with tempfile.TemporaryDirectory(prefix='openedit-wx-') as wx_tmp:
            wx_dir = Path(wx_tmp)
            wx_wav = wx_dir / 'audio_16k.wav'
            wx_in = wx_dir / 'segments_in.json'
            wx_out = wx_dir / 'segments_out.json'
            _write_pcm16_wav(wx_wav, audio, RATE)
            wx_in.write_text(json.dumps({'segments': segments}, ensure_ascii=False), encoding='utf-8')
            wx_res = _run_whisperx_worker(
                whisperx_py, wx_wav, wx_in, wx_out,
                language=align_lang,
                device=actual_device,
                align_model=getattr(args, 'align_model', None),
                diarize=use_diarize,
                hf_token_env=hf_token_env,
            )
        wx_segs = wx_res.get('segments') or []
        prev_word_end = None
        seen_speakers = {}
        for idx, orig in enumerate(segments):
            matched = wx_segs[idx] if idx < len(wx_segs) else {}
            if matched.get('speaker'):
                spk = str(matched['speaker'])
                orig['speaker'] = spk
                seen_speakers[spk] = seen_speakers.get(spk, 0) + 1
            if use_align:
                rw = matched.get('words') or []
                rebuilt = _reconcile_aligned_words(
                    orig['text'], rw, float(orig['start']), float(orig['end']), prev_word_end,
                )
                if rebuilt:
                    orig['words'] = rebuilt
                    prev_word_end = rebuilt[-1]['end']
        if use_align:
            alignment_mode = 'whisperx_forced_alignment'
        speakers_summary = [{'speaker': k, 'segment_count': v} for k, v in sorted(seen_speakers.items())]
    elif want_words:
        alignment_mode = 'faster_whisper_word_estimates'

    text_all = ''.join(segment['text'] for segment in segments).strip()
    words = []
    word_timing_warning = None
    if want_words:
        try:
            words = word_cues(segments, round(audio.shape[0] / RATE, 3))
        except ValueError as error:
            if not allow_segment_fallback:
                raise
            word_timing_warning = str(error)
            for segment in segments:
                segment.pop('words', None)
    if want_words and sha256(source) != source_hash:
        raise ValueError('Source changed during word transcription; no transcript will be delivered')
    has_word_timings = want_words and word_timing_warning is None

    out.mkdir(parents=True)
    (out / 'transcript.json').write_text(json.dumps({'segments': segments, 'textAll': text_all},
                                                    ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    (out / 'transcript.txt').write_text(''.join(
        (f"[{segment['start']:8.3f} → {segment['end']:8.3f}] [{segment['speaker']}] {segment['text']}\n"
         if segment.get('speaker') else
         f"[{segment['start']:8.3f} → {segment['end']:8.3f}] {segment['text']}\n")
        for segment in segments),
        encoding='utf-8')
    cues = srt_text(segments)
    if cues:
        (out / '字幕.srt').write_text(cues + '\n', encoding='utf-8')
    if words:
        (out / '词级字幕.srt').write_text(srt_text(words) + '\n', encoding='utf-8')
    if use_diarize:
        (out / 'speakers.json').write_text(json.dumps({
            'speakers': speakers_summary,
            'segments': [{'id': s['id'], 'start': s['start'], 'end': s['end'],
                          'speaker': s.get('speaker'), 'text': s['text']} for s in segments],
        }, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')

    report = {
        'status': 'passed',
        'input': str(source),
        'out': str(out),
        'offline': {'HF_HUB_OFFLINE': os.environ.get('HF_HUB_OFFLINE'),
                    'TRANSFORMERS_OFFLINE': os.environ.get('TRANSFORMERS_OFFLINE'), 'local_files_only': True},
        'model': {'requested': str(args.model or os.environ.get('OPENEDIT_WHISPER_MODEL') or model_dir),
                  'resolved': str(model_dir), 'files': files, 'model_bin_bytes': model_bin.stat().st_size,
                  'model_bin_sha256': next(item['sha256'] for item in files if item['file'] == 'model.bin'),
                  'device': actual_device, 'compute_type': compute_type, 'load_seconds': round(load_seconds, 3)},
        'audio': {'path': str(source), 'bytes': source.stat().st_size, 'sample_rate': RATE,
                  'seconds': round(audio.shape[0] / RATE, 3),
                  'decode_path': 'ffmpeg 16 kHz mono PCM16, then stdlib wave + numpy (PyAV is bypassed: '
                                 'av 19.0.1 rejects the metadata_errors keyword faster-whisper passes)'},
        'params': {'language': args.language, 'task': task, 'beam_size': args.beam_size, 'vad_filter': not args.no_vad,
                   'device': actual_device, 'compute_type': compute_type, 'threads': args.threads,
                   'condition_on_previous_text': True, 'word_timestamps': has_word_timings,
                   'alignment_mode': alignment_mode, 'align': use_align, 'diarize': use_diarize,
                   'level': 'word' if has_word_timings else 'segment'},
        'info': {'language': info.language, 'language_probability': round(info.language_probability, 6),
                 **({'target_language': 'en'} if task == 'translate' else {}),
                 'duration': round(info.duration, 3),
                 'duration_after_vad': round(float(getattr(info, 'duration_after_vad', 0.0) or 0.0), 3)},
        'stats': {'segment_count': len(segments), 'chars': len(text_all),
                  'first_segment_start': segments[0]['start'] if segments else None,
                  'last_segment_end': segments[-1]['end'] if segments else None,
                  'infer_seconds': round(infer_seconds, 3),
                  'realtime_factor': round(infer_seconds / info.duration, 4) if info.duration else None,
                  **({'speaker_count': len(speakers_summary)} if use_diarize else {})},
        'segments': segments,
        'speakers': speakers_summary if use_diarize else None,
        'text_all': text_all,
        'files': {path.name: path.stat().st_size for path in sorted(out.iterdir())},
        'boundaries': [
            f'{actual_device.upper()} {compute_type} execution; weights and faster-whisper are caller-supplied and never downloaded here.',
            'Segment text is machine output: no human correction, no punctuation or wording cleanup.',
            ('Phoneme-level forced alignment via WhisperX (BSD-2-Clause); check wav2vec2 alignment model card if using non-default languages.'
             if alignment_mode == 'whisperx_forced_alignment'
             else ('Word intervals are model alignment estimates, not forced alignment or guaranteed character timing; zero/overlapping words are refused.'
                   if has_word_timings else 'Timings are the model\'s segment boundaries.')),
            *(('Speaker diarization uses pyannote via WhisperX (CC-BY-4.0 weights / HF gated terms).',) if use_diarize else ()),
            'Set --no-vad to keep non-speech regions; with VAD on, silent stretches produce no cues at all.',
            'files lists the artifacts written beside the report; transcript-report.json itself is not listed.',
        ],
    }
    if want_words:
        report['audio']['sha256'] = source_hash
        if word_timing_warning is None:
            report['stats']['word_count'] = len(words)
        else:
            report['word_timing_warning'] = word_timing_warning
    (out / 'transcript-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    return report


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--input', required=True, help='media ffmpeg can decode')
    parser.add_argument('--out', required=True, help='new directory for the transcript, cues and report')
    parser.add_argument('--model', help='faster-whisper model directory, else OPENEDIT_WHISPER_MODEL')
    parser.add_argument('--language', default='zh', help="'auto' or a code such as zh / en; default zh")
    parser.add_argument('--task', choices=('transcribe', 'translate'), default='transcribe',
                        help='Transcribe in the source language or translate multilingual speech to English subtitles')
    parser.add_argument('--beam-size', type=int, default=5)
    parser.add_argument('--device', choices=('cpu', 'cuda', 'auto'), default='cpu',
                        help='Execution device: cpu (default), cuda, or auto')
    parser.add_argument('--gpu', action='store_true', help='Prefer CUDA GPU when available (auto device selection)')
    parser.add_argument('--compute-type', default=None,
                        help='CPU: int8/int8_float32/float32; CUDA: float16/int8_float16/int8/float32')
    parser.add_argument('--threads', type=int, default=0, help='0 leaves the thread count to the runtime')
    parser.add_argument('--no-vad', action='store_true', help='disable the voice-activity filter')
    parser.add_argument('--word-timestamps', action='store_true',
                        help='Include validated model word intervals and 词级字幕.srt; not forced alignment unless --align is passed')
    parser.add_argument('--align', action='store_true',
                        help='Run WhisperX wav2vec2 phoneme-level forced alignment (implies --word-timestamps)')
    parser.add_argument('--diarize', action='store_true',
                        help='Run WhisperX + pyannote speaker diarization (requires HF token env var)')
    parser.add_argument('--align-model', default=None,
                        help='Optional WhisperX alignment model name or local path')
    parser.add_argument('--hf-token-env', default='HF_TOKEN',
                        help='Environment variable name holding HF token for --diarize (default HF_TOKEN)')
    parser.add_argument('--max-seconds', type=float, default=None, help='transcribe only the first N seconds')
    parser.add_argument('--local-only', action='store_true', help='Bypass cloud_thin/hybrid auto-routing and run strictly locally')
    parser.add_argument('--verbose', action='store_true', help='progress on stderr')
    args = parser.parse_args(argv)
    try:
        report = run_transcription(args)
    except Exception as error:  # keep the JSON-only stdout contract, like editor.py does
        print(json.dumps({'status': 'failed', 'error': str(error)}, ensure_ascii=False, indent=1))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
