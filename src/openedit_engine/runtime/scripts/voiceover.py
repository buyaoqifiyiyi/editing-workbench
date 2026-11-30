"""Offline voiceover synthesis: local Piper CLI + caller-supplied ONNX voice, mono 16-bit WAV for audio tracks.

Piper (piper-tts, GPL-3.0-or-later, https://github.com/OHF-Voice/piper1-gpl) and the voice weights are the
caller's prerequisites: this script ships neither, never downloads and never installs packages. The CLI runs
as a separate process with UTF-8 text on stdin and `--model` / `--output_file`, which also matches the older
MIT rhasspy/piper binary. Voice language follows the model: zh_CN-huayan-medium speaks Chinese through the
espeak-ng data bundled in the wheel; other languages need a matching voice. Synthesis goes to a temporary WAV
that is validated and atomically moved to --out, so failures and timeouts leave no half file and never
overwrite an existing recording.
"""
import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

import editor
import file_hash


def resolve_piper(explicit):
    """--piper executable, else OPENEDIT_PIPER / PATH / tools-bin discovery, else `python -m piper` here."""
    if explicit:
        candidate = Path(os.path.expanduser(os.path.expandvars(str(explicit))))
        if not candidate.is_file():
            raise ValueError(f'Piper executable is not a file: {candidate}')
        return [str(candidate.resolve())]
    found = editor.tool_path('piper')
    if found:
        return [found]
    if importlib.util.find_spec('piper') is not None:
        return [editor.py(), '-m', 'piper']
    raise ValueError(
        'Offline voiceover needs the open-source Piper CLI: pass --piper EXE, set OPENEDIT_PIPER, put piper on '
        'PATH, or install piper-tts in the interpreter running this script (pip install piper-tts). '
        'This script never installs packages itself.')


def resolve_model(explicit):
    """--model or OPENEDIT_PIPER_MODEL pointing at a local voice .onnx with its .onnx.json beside it."""
    candidate = explicit or os.environ.get('OPENEDIT_PIPER_MODEL')
    if not candidate or not str(candidate).strip():
        raise ValueError(
            'Offline voiceover needs a local Piper voice: pass --model VOICE.onnx or set OPENEDIT_PIPER_MODEL '
            '(e.g. zh_CN-huayan-medium.onnx from rhasspy/piper-voices). This script never downloads weights.')
    model = Path(os.path.expanduser(os.path.expandvars(str(candidate)))).resolve()
    if not model.is_file():
        raise ValueError(f'Piper voice model is not a file: {model}')
    config = Path(str(model) + '.json')
    if not config.is_file():
        raise ValueError(f'Piper voice config missing: {config} (expected beside the .onnx)')
    return model, config


def run_piper(command, text, timeout):
    """Run the Piper CLI with UTF-8 text on stdin; mirrors editor.run's windowless, captured contract."""
    result = subprocess.run(
        [str(x) for x in command],
        input=text,
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        timeout=timeout,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        env=dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8'),
    )
    if result.returncode:
        raise ValueError(f'piper failed: {result.stderr[-2000:]}')
    return result


def wav_info(path):
    """Validate mono 16-bit PCM and read every frame so a truncated WAV can never reach the audio track."""
    with wave.open(str(path), 'rb') as handle:
        channels, width, rate = handle.getnchannels(), handle.getsampwidth(), handle.getframerate()
        frames = handle.getnframes()
        raw = handle.readframes(frames)
    if channels != 1 or width != 2:
        raise ValueError(f'Piper delivered {channels}-channel {width * 8}-bit audio; the track needs mono 16-bit PCM')
    if rate <= 0 or frames <= 0 or len(raw) != frames * width * channels:
        raise ValueError('Piper produced an empty or truncated WAV; check the text and the voice language')
    return {'sample_rate': rate, 'channels': channels, 'sample_width_bytes': width,
            'frames': frames, 'seconds': round(frames / rate, 3)}


def run_voiceover(args):
    text = editor.check_text(args.text, 'voiceover text', 4000)
    timeout = editor.number(args.timeout, 'timeout', 1, 3600)
    out = Path(os.path.expanduser(os.path.expandvars(str(args.out)))).resolve()
    if out.suffix.lower() != '.wav':
        raise ValueError(f'--out must be a .wav path: {out}')
    if out.exists():
        raise ValueError(f'Output already exists; choose a new WAV path: {out}')
    if not out.parent.is_dir():
        raise ValueError(f'Output directory does not exist: {out.parent}')
    command = resolve_piper(args.piper)
    model, config = resolve_model(args.model)

    fd, temp_name = tempfile.mkstemp(prefix='.voiceover-', suffix='.wav', dir=out.parent)
    os.close(fd)
    temp = Path(temp_name)
    try:
        started = time.perf_counter()
        run_piper(command + ['--model', str(model), '--output_file', str(temp)], text + '\n', timeout)
        audio = wav_info(temp)
        synthesis_seconds = time.perf_counter() - started
        if os.name == 'nt':
            os.rename(temp, out)  # Fails if another job already published this path.
        else:
            os.link(temp, out)
    finally:
        temp.unlink(missing_ok=True)

    return {
        'status': 'passed',
        'text': text,
        'chars': len(text),
        'out': str(out),
        'bytes': out.stat().st_size,
        'audio': audio,
        'model': {'path': str(model), 'bytes': model.stat().st_size, 'sha256': file_hash.sha256(model),
                  'config': str(config), 'config_sha256': file_hash.sha256(config)},
        'piper': {'command': command, 'synthesis_seconds': round(synthesis_seconds, 3)},
        'params': {'timeout': timeout},
        'boundaries': [
            'Voice language follows the model (zh_CN-huayan-medium speaks Chinese); other languages need a matching voice.',
            'Piper CLI and voice weights are caller-supplied; nothing is downloaded or installed here.',
            'Output is mono 16-bit PCM WAV at the voice sample rate, ready for an audio track.',
        ],
    }


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--text', required=True, help='narration text, max 4000 characters')
    parser.add_argument('--model', help='local Piper voice .onnx, else OPENEDIT_PIPER_MODEL')
    parser.add_argument('--out', required=True, help='new WAV path; never overwrites')
    parser.add_argument('--piper', help='Piper executable, else OPENEDIT_PIPER / PATH / python -m piper')
    parser.add_argument('--timeout', type=float, default=300, help='synthesis timeout in seconds (1..3600)')
    args = parser.parse_args(argv)
    try:
        report = run_voiceover(args)
    except Exception as error:  # keep the JSON-only stdout contract, like editor.py does
        print(json.dumps({'status': 'failed', 'error': str(error)}, ensure_ascii=False, indent=1))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
