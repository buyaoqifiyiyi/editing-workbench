"""Offline colab-sr integration self-check. Colab CLI calls are mocked; FFmpeg trim, remux, normalize, and provenance are real."""
import argparse
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as Args
from unittest.mock import patch

from PIL import Image

import colab_sr
import editor
import runtime_core as core
import runtime_paths


def _refuses(action):
    try:
        action()
    except (ValueError, OSError):
        return
    raise AssertionError('Expected refusal')


def _make_png(path, size=(64, 36), color=(200, 120, 40)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', size, color=color).save(path)
    return path


def _make_video(path, *, width=160, height=90, duration=1.5, color='purple'):
    path.parent.mkdir(parents=True, exist_ok=True)
    editor.run([
        editor.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
        '-f', 'lavfi', '-i', f'color=c={color}:s={width}x{height}:r=24:d={duration}',
        '-f', 'lavfi', '-i', f'sine=frequency=440:sample_rate=48000:duration={duration}',
        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(path),
    ], timeout=60)
    return path


def check(root):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    checks = []

    # 1. Output dir safety: reject engine runtime and skills dirs.
    src_img = _make_png(root / 'src.png', size=(64, 36))
    for forbidden in (runtime_paths.RUNTIME_ROOT / 'sr-out', Path.home() / '.agents' / 'skills' / 'sr-out'):
        _refuses(lambda: colab_sr.cmd_upscale(Args(
            input=str(src_img), out=str(forbidden), backend='realesrgan', model='realesrgan_x2', dry_run=True
        )))
    checks.append('output directory guard rejects engine and skills paths')

    # 2. Status (missing CLI vs mocked live usage).
    with patch.object(runtime_paths, 'discover_colab_cli', return_value=None):
        st = colab_sr.cmd_status(Args(cli=None, live=False))
        assert st['installed'] is False

    fake_cli = root / 'fake-colab.exe'
    fake_cli.write_text('stub', encoding='utf-8')
    with patch.object(runtime_paths, 'discover_colab_cli', return_value=fake_cli), \
            patch.object(colab_sr, '_run_colab', return_value=Args(
                returncode=0,
                stdout='Current balance: 199.98 compute units\nUsage rate: 0.00/hr\nActive assignments: 0\n',
                stderr='',
            )):
        usg = colab_sr.cmd_usage(Args(cli=None))
        assert usg['balance'] == 199.98 and usg['active_assignments'] == 0
    checks.append('status and usage parsing work cleanly')

    # 3. Models catalog & validation guards.
    md = colab_sr.cmd_models(Args())
    assert 'realesrgan_x4' in md['models'] and 'realesrgan_general_x4v3' in md['models'] and 'seedvr2_3b' in md['models']
    _refuses(lambda: colab_sr.cmd_upscale(Args(
        input=str(src_img), out=str(root / 'bad-mix'), backend='seedvr2', model='realesrgan_x4', dry_run=True
    )))
    _refuses(lambda: colab_sr.cmd_upscale(Args(
        input=str(src_img), out=str(root / 'bad-trim'), backend='realesrgan', model='realesrgan_x2',
        start=0.2, duration=0.5, dry_run=True
    )))
    checks.append('backend/model mismatch and image trim guards reject invalid calls')

    # 4. Dry-run for Real-ESRGAN and SeedVR2.
    dry_re = colab_sr.cmd_upscale(Args(
        input=str(src_img), out=str(root / 'dry-re'), backend='realesrgan', model='realesrgan_x2', dry_run=True
    ))
    dry_re_v3 = colab_sr.cmd_upscale(Args(
        input=str(src_img), out=str(root / 'dry-re-v3'), backend='realesrgan', model='realesrgan_general_x4v3',
        scale=2.0, dry_run=True
    ))
    dry_sv = colab_sr.cmd_upscale(Args(
        input=str(src_img), out=str(root / 'dry-sv'), backend='seedvr2', model='seedvr2_3b', dry_run=True
    ))
    assert dry_re['status'] == 'dry_run' and dry_re['gpu'] == 'T4'
    assert dry_re_v3['status'] == 'dry_run' and dry_re_v3['gpu'] == 'T4' and dry_re_v3['scale'] == 2.0
    assert dry_sv['status'] == 'dry_run' and dry_sv['gpu'] == 'L4'
    checks.append('dry-run resolves preset GPU defaults for both backends')

    # 5. Mocked image upscale -> probe + runtime_core.provenance().
    img_calls = []

    def _fake_colab_img(_cli, argv, *, env, timeout=120, allow_exit_codes=(0,)):
        img_calls.append(list(argv))
        if argv[0] == 'exec':
            return Args(returncode=0, stdout='COLAB_SR_DONE:{"width":128,"height":72}\n', stderr='')
        if argv[0] == 'download':
            _make_png(Path(argv[-1]), size=(128, 72))
        return Args(returncode=0, stdout='', stderr='')

    with patch.object(colab_sr, '_run_colab', side_effect=_fake_colab_img):
        res_img = colab_sr.cmd_upscale(Args(
            input=str(src_img), out=str(root / 'img-out'), name='upscaled_img',
            backend='realesrgan', model='realesrgan_x2', cli=str(fake_cli), dry_run=False,
        ))
    assert res_img['status'] == 'passed' and res_img['ephemeral_stopped'] is True
    assert any(c[0] == 'stop' for c in img_calls)
    placed_img = Path(res_img['output']['media'])
    assert res_img['output']['probe']['width'] == 128 and res_img['output']['probe']['height'] == 72
    assert core.provenance({
        'schema_version': 1, 'name': 'sr-img', 'mode': 'script',
        'canvas': {'width': 128, 'height': 72, 'fps': 30},
        'clips': [{'path': str(placed_img), 'start': 0, 'duration': 1.0}], 'audio': [], 'captions': [],
    })[0]['provider'] == 'google_colab'
    checks.append('mocked image upscale, auto stop, and provenance validation pass')

    # 6. Video trim + oversize upload guard + mocked video upscale with real audio remux + normalize.
    src_vid = _make_video(root / 'src_vid.mp4', width=160, height=90, duration=1.5)
    oversize_clip = root / 'oversize_stub.mp4'
    oversize_clip.write_bytes(b'0' * (2 * 1024 * 1024))
    with patch.object(colab_sr, '_prepare_upload_clip', return_value=(oversize_clip, None)):
        # Ensure oversize guard rejects before calling colab new.
        _refuses(lambda: colab_sr.cmd_upscale(Args(
            input=str(src_vid), out=str(root / 'oversize'), backend='realesrgan', model='realesrgan_x2',
            max_upload_mb=1, cli=str(fake_cli), dry_run=True,
        )))

    vid_calls = []

    def _fake_colab_vid(_cli, argv, *, env, timeout=120, allow_exit_codes=(0,)):
        vid_calls.append(list(argv))
        if argv[0] == 'exec':
            return Args(returncode=0, stdout='COLAB_SR_DONE:{"width":320,"height":180}\n', stderr='')
        if argv[0] == 'download':
            # Write video-only upscaled stream; local remux must restore original audio.
            editor.run([
                editor.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
                '-f', 'lavfi', '-i', 'color=c=teal:s=320x180:r=24:d=0.6',
                '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(Path(argv[-1])),
            ], timeout=60)
        return Args(returncode=0, stdout='', stderr='')

    with patch.object(colab_sr, '_run_colab', side_effect=_fake_colab_vid):
        res_vid = colab_sr.cmd_upscale(Args(
            input=str(src_vid), out=str(root / 'vid-out'), name='upscaled_vid',
            backend='realesrgan', model='realesrgan_x2', start=0.3, duration=0.6,
            normalize=True, target_fps=30, cli=str(fake_cli), dry_run=False,
        ))
    placed_vid = Path(res_vid['output']['media'])
    norm_vid = Path(res_vid['output']['normalized']['media'])
    assert res_vid['output']['probe']['has_audio'] is True
    assert res_vid['output']['normalized']['probe']['fps'] == 30.0
    assert core.provenance({
        'schema_version': 1, 'name': 'sr-vid', 'mode': 'script',
        'canvas': {'width': 320, 'height': 180, 'fps': 30},
        'clips': [{'path': str(norm_vid), 'start': 0, 'duration': 0.5}], 'audio': [], 'captions': [],
    })[0]['provider'] == 'google_colab'
    assert placed_vid.is_file() and norm_vid.is_file()
    checks.append('video trim, real audio remux, CFR normalize, and provenance pass')

    # 7. Guaranteed colab stop even when remote exec fails.
    fail_calls = []

    def _fake_colab_fail(_cli, argv, *, env, timeout=120, allow_exit_codes=(0,)):
        fail_calls.append(list(argv))
        if argv[0] == 'exec':
            raise ValueError('simulated remote failure')
        return Args(returncode=0, stdout='', stderr='')

    with patch.object(colab_sr, '_run_colab', side_effect=_fake_colab_fail):
        _refuses(lambda: colab_sr.cmd_upscale(Args(
            input=str(src_img), out=str(root / 'fail-stop'), backend='realesrgan', model='realesrgan_x2',
            cli=str(fake_cli), dry_run=False,
        )))
    assert any(c[0] == 'stop' for c in fail_calls), fail_calls
    checks.append('ephemeral VM stop runs in finally even on remote execution failure')

    return {
        'status': 'passed',
        'offline_colab_mocks': True,
        'checks': checks,
        'human_review': 'unverified',
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out')
    args = parser.parse_args()
    if args.out:
        outcome = check(Path(args.out).resolve())
    else:
        with tempfile.TemporaryDirectory(prefix='openedit-colab-sr-check-') as temporary:
            outcome = check(Path(temporary) / 'check')
    editor.emit(outcome)


if __name__ == '__main__':
    main()
