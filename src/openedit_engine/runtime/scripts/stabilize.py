"""Stabilize a local video using FFmpeg's two-pass vid.stab filters."""
import argparse
from pathlib import Path
import os
import subprocess
import sys
import tempfile

import runtime_core as core


def stabilize(source, output, smoothing):
    source = Path(source).resolve(strict=True)
    output = Path(output).resolve()
    if not 1 <= smoothing <= 100 or output.suffix.lower() != '.mp4':
        raise ValueError('Use --smoothing 1..100 and a new .mp4 destination')
    if output.exists():
        raise ValueError(f'Destination exists: {output}')
    ffmpeg = core.tool('ffmpeg')
    filters = core.run([ffmpeg, '-hide_banner', '-filters']).stdout
    if 'vidstabdetect' not in filters or 'vidstabtransform' not in filters:
        raise ValueError('The selected FFmpeg build needs libvidstab (vidstabdetect and vidstabtransform)')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='stabilize-') as directory:
        base = [ffmpeg, '-v', 'error', '-nostdin', '-xerror', '-i', source, '-map', '0:v:0']
        core.run([*base, '-vf', 'vidstabdetect=result=motion.trf', '-an', '-f', 'null', '-'],
                 timeout=7200, cwd=directory)
        pending = Path(directory) / 'stabilized.mp4'
        core.run([*base, '-map', '0:a?', '-vf', f'vidstabtransform=input=motion.trf:smoothing={smoothing}:optzoom=1',
                  '-fps_mode', 'passthrough', '-c:v', 'libx264', '-crf', '18', '-pix_fmt', 'yuv420p',
                  '-c:a', 'aac', '-movflags', '+faststart', pending], timeout=7200, cwd=directory)
        info = core.probe(pending)
        core.run([ffmpeg, '-v', 'error', '-xerror', '-i', pending, '-f', 'null', '-'], timeout=7200)
        if os.name == 'nt':
            os.rename(pending, output)
        else:
            os.link(pending, output)
    return dict(output=str(output), duration=info['duration'], has_audio=info['has_audio'],
                smoothing=smoothing, strict_decode='passed')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True)
    parser.add_argument('--out', required=True)
    parser.add_argument('--smoothing', type=int, default=15)
    args = parser.parse_args()
    try:
        core.emit(stabilize(args.input, args.out, args.smoothing))
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        core.emit({'error': str(exc)})
        return 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
