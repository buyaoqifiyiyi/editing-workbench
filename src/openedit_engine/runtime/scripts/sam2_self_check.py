#!/usr/bin/env python3
"""Self-check for SAM 2 segmentation/tracking orchestration, dry-run validation, and mocked E2E RGBA ProRes encoding."""
import argparse
import contextlib
import io
import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

import runtime_core as core
import sam2_mask


def _run_main(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = sam2_mask.main([str(x) for x in argv])
    return code, json.loads(buf.getvalue())


def check(root):
    root.mkdir(parents=True, exist_ok=False)
    checks = []

    code_st, rep_st = _run_main(['status'])
    assert code_st == 0 and 'license' in rep_st, rep_st
    assert 'Apache-2.0' in rep_st['license']
    checks.append(f'sam2 status returned cleanly (available={rep_st["available"]})')

    vid = root / 'sample.mp4'
    core.run([
        core.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
        '-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=12:d=1.0',
        '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', str(vid),
    ], timeout=30)

    code_bad, rep_bad = _run_main([
        'segment', '--input', str(vid), '--out', str(root / 'bad'), '--points', '999,50:1', '--dry-run',
    ])
    assert code_bad == 1 and 'outside video bounds' in rep_bad['error'], rep_bad
    checks.append('out-of-bounds prompt points cleanly refused')

    code_dry, rep_dry = _run_main([
        'segment', '--input', str(vid), '--out', str(root / 'dry_out'),
        '--box', '30', '20', '60', '50', '--dry-run',
    ])
    assert code_dry == 0 and rep_dry['dry_run'] is True and rep_dry['box_xywh'] == [30, 20, 60, 50], rep_dry
    checks.append('dry-run validated coordinates and built planned artifact paths')

    fake_py = root / 'python.exe'
    fake_py.write_bytes(b'stub')
    fake_ckpt = root / 'sam2.1_hiera_tiny.pt'
    fake_ckpt.write_bytes(b'stub-pt')

    def _fake_worker(cmd):
        frames_dir = Path(cmd[cmd.index('--frames-dir') + 1])
        masks_dir = Path(cmd[cmd.index('--out-masks-dir') + 1])
        frames = sorted(frames_dir.glob('*.jpg'))
        for i, _ in enumerate(frames):
            arr = np.zeros((90, 160), dtype=np.uint8)
            arr[20:70, 30 + i:90 + i] = 255
            Image.fromarray(arr, mode='L').save(masks_dir / f'{i:05d}.png')
        return {'status': 'passed', 'device': 'cpu', 'frames': len(frames), 'peak_vram_mb': 0.0}

    with patch.object(sam2_mask.runtime_paths, 'discover_sam2_python', return_value=fake_py), \
         patch.object(sam2_mask.runtime_paths, 'discover_model', return_value=fake_ckpt), \
         patch.object(sam2_mask, '_run_worker', side_effect=_fake_worker):
        code_ok, rep_ok = _run_main([
            'segment', '--input', str(vid), '--out', str(root / 'seg_out'),
            '--points', '60,45:1', '--box', '30', '20', '60', '50', '--feather', '1.0',
        ])
    assert code_ok == 0 and rep_ok['status'] == 'passed', rep_ok
    assert rep_ok['strict_decode']['foreground_mov'] == 'passed'
    assert rep_ok['strict_decode']['mask_mp4'] == 'passed'
    fg_probe = core.probe(rep_ok['artifacts']['foreground_mov'])
    assert fg_probe['pix_fmt'] == 'yuva444p12le', fg_probe
    tr_doc = core.read_json(rep_ok['artifacts']['tracking_json'])
    assert tr_doc['method'] == 'sam2_mask_centroid' and len(tr_doc['samples']) == rep_ok['frames_processed']
    checks.append(f'mocked SAM 2 pipeline produced strict-decoded yuva444p12le foreground.mov, mask.mp4, and {len(tr_doc["samples"])} tracking samples')

    return {'status': 'passed', 'check': 'sam2', 'checks': checks}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(argv)
    core.emit(check(args.out.resolve()))


if __name__ == '__main__':
    main()
