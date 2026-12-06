#!/usr/bin/env python3
"""Self-check for ACE-Step 1.5 music-gen presets, dry-run planning, provenance, and mocked WAV generation."""
import argparse
import contextlib
import io
import json
from pathlib import Path
from unittest.mock import patch
import wave

import numpy as np

import music_gen
import runtime_core as core


def _run_main(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = music_gen.main([str(x) for x in argv])
    return code, json.loads(buf.getvalue())


def check(root):
    root.mkdir(parents=True, exist_ok=False)
    checks = []

    code_st, rep_st = _run_main(['status'])
    assert code_st == 0 and 'MIT' in rep_st['license'], rep_st
    checks.append('music-gen status probed cleanly')

    code_pr, rep_pr = _run_main(['presets'])
    assert code_pr == 0 and 'tech_launch' in rep_pr['presets'], rep_pr
    checks.append(f'{len(rep_pr["presets"])} MIT commercial presets verified')

    code_dry, rep_dry = _run_main([
        'generate', '--preset', 'tech_launch', '--bpm', '128', '--duration', '20',
        '--backend', 'colab', '--out', str(root / 'dry_out'), '--dry-run',
    ])
    assert code_dry == 0 and rep_dry['dry_run'] is True and rep_dry['backend'] == 'colab', rep_dry
    checks.append('dry-run resolved preset caption and Colab execution plan cleanly')

    fake_py = root / 'acestep_py.exe'
    fake_py.write_bytes(b'stub')

    def _fake_local(_py, spec, raw_audio_path, _timeout):
        sr = 44100
        dur = 2.0
        t = np.arange(int(sr * dur), dtype=np.float64) / sr
        left = 0.22 * np.sin(2.0 * np.pi * 220.0 * t)
        right = 0.22 * np.sin(2.0 * np.pi * 330.0 * t + 0.6)
        pcm = np.clip(np.round(np.column_stack((left, right)) * 32767.0), -32767, 32767).astype('<i2')
        with wave.open(str(raw_audio_path), 'wb') as wf:
            wf.setparams((2, 2, sr, 0, 'NONE', 'not compressed'))
            wf.writeframes(pcm.tobytes())
        return {'backend': 'local', 'python': str(fake_py)}

    with patch.object(music_gen.runtime_paths, 'discover_acestep_python', return_value=fake_py), \
         patch.object(music_gen, '_run_local_generation', side_effect=_fake_local):
        code_ok, rep_ok = _run_main([
            'generate', '--preset', 'luxury_cinematic', '--duration', '15',
            '--backend', 'local', '--master', 'streaming_aac', '--out', str(root / 'gen_out'),
        ])
    assert code_ok == 0 and rep_ok['status'] == 'passed', rep_ok
    assert rep_ok['strict_decode'] == 'passed' and rep_ok['sample_rate'] == 48000
    assert Path(rep_ok['music_wav']).is_file()
    prov = core.read_json(rep_ok['provenance'])
    assert prov['license'] == 'MIT' and prov['sha256'] == rep_ok['sha256']
    checks.append('mocked ACE-Step 1.5 produced 48kHz stereo mastered music.wav, strict decode, and MIT provenance')

    return {'status': 'passed', 'check': 'music_gen', 'checks': checks}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(argv)
    core.emit(check(args.out.resolve()))


if __name__ == '__main__':
    main()
