"""Offline gflow integration self-check. Flow calls are mocked; FFmpeg frame extraction & normalization are real."""
import argparse
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as Args
from unittest.mock import patch

from PIL import Image

import editor
import gflow
import runtime_core as core
import runtime_paths


def _refuses(action):
    try:
        action()
    except (ValueError, OSError):
        return
    raise AssertionError('Expected refusal')


def _make_png(path, size=(64, 64), color=(32, 128, 220)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', size, color=color).save(path)
    return path


def _make_video(path, *, width=320, height=180, duration=1.0, color='navy'):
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

    # 1. Output dir safety: reject engine runtime and skills directories.
    for forbidden in (runtime_paths.RUNTIME_ROOT / 'gflow-out', Path.home() / '.agents' / 'skills' / 'gflow-out'):
        _refuses(lambda: gflow.cmd_image(Args(
            prompt='test', out=str(forbidden), ref=[], model='nano2', aspect='16:9', count=1, dry_run=True
        )))
    checks.append('output directory guard rejects engine and skills paths')

    # 2. Status (missing CLI + proxy mismatch warning).
    with patch.object(runtime_paths, 'discover_gflow_cli', return_value=None), \
            patch.object(runtime_paths, 'stock_config', return_value=root / 'absent-config.env'), \
            patch.dict(gflow.os.environ, {'GFLOW_CLI_BROWSER_PROXY': 'http://127.0.0.1:7897', 'HTTPS_PROXY': ''}):
        st = gflow.cmd_status(Args(cli=None, live=False, profile=None))
        assert st['installed'] is False
        assert any('GFLOW_CLI_BROWSER_PROXY' in w for w in st['warnings'])
    checks.append('status detects missing CLI and asymmetric proxy warning')

    # 3. Credits & models mocked responses.
    fake_cli = root / 'fake-gflow.exe'
    fake_cli.write_text('stub', encoding='utf-8')
    with patch.object(runtime_paths, 'discover_gflow_cli', return_value=fake_cli):
        with patch.object(gflow, '_run_gflow', return_value=Args(returncode=0, stdout='{"credits": 120}', stderr='')):
            cr = gflow.cmd_credits(Args(cli=None, profile=None, all=False, refresh=False))
            assert cr['credits'] == {'credits': 120}
        with patch.object(gflow, '_run_gflow', return_value=Args(returncode=0, stdout='{"video": {"models": []}}', stderr='')):
            md = gflow.cmd_models(Args(cli=None))
            assert 'omni-flash' in md['retiring_models']
    checks.append('credits and models wrappers parse JSON and attach retirement advisories')

    # 4. Image dry-run + mocked t2i & i2i + runtime_core.provenance validation.
    img_out = root / 'images'
    dry_img = gflow.cmd_image(Args(
        prompt='rainy neon alley', out=str(img_out), ref=[], model='nano2',
        aspect='16:9', count=1, dry_run=True, cli=str(fake_cli),
    ))
    assert dry_img['status'] == 'dry_run' and dry_img['mode'] == 't2i'

    def _fake_run_img(_cli, argv, *, env, timeout=600, allow_exit_codes=(0,)):
        out_idx = argv.index('--out')
        staged_dir = Path(argv[out_idx + 1])
        gen_file = _make_png(staged_dir / 'gen_0.png', size=(128, 72))
        return Args(returncode=0, stdout=json.dumps({'files': [str(gen_file)], 'project_id': 'proj_1'}), stderr='')

    with patch.object(gflow, '_run_gflow', side_effect=_fake_run_img):
        res_t2i = gflow.cmd_image(Args(
            prompt='rainy neon alley', out=str(img_out), name='alley', ref=[],
            model='nano2', aspect='16:9', count=1, dry_run=False, cli=str(fake_cli),
        ))
        placed_img = Path(res_t2i['outputs'][0]['media'])
        assert placed_img.is_file() and Path(res_t2i['outputs'][0]['provenance']).is_file()
        # Existing target refusal.
        _refuses(lambda: gflow.cmd_image(Args(
            prompt='rainy neon alley', out=str(img_out), name='alley', ref=[],
            model='nano2', aspect='16:9', count=1, dry_run=False, cli=str(fake_cli),
        )))
        res_i2i = gflow.cmd_image(Args(
            prompt='same alley at dawn', out=str(img_out), name='alley_dawn', ref=[str(placed_img)],
            model='nano2', aspect='16:9', count=1, dry_run=False, cli=str(fake_cli),
        ))
        assert res_i2i['mode'] == 'i2i' and Path(res_i2i['outputs'][0]['media']).is_file()
    checks.append('image t2i/i2i provenance sidecar placement and overwrite refusal')

    # 5. Video validation, mocked t2v + real FFmpeg CFR normalization + runtime_core.provenance().
    vid_out = root / 'videos'
    _refuses(lambda: gflow.cmd_video(Args(
        prompt='bad', out=str(vid_out), mode='auto', initial_frame=None,
        end_frame=str(placed_img), ref=[], model='veo-lite', aspect='16:9', count=1, dry_run=True,
    )))
    _refuses(lambda: gflow.cmd_video(Args(
        prompt='bad', out=str(vid_out), mode='auto', initial_frame=str(placed_img),
        end_frame=None, ref=[str(placed_img)], model='veo-lite', aspect='16:9', count=1, dry_run=True,
    )))

    def _fake_run_vid(_cli, argv, *, env, timeout=900, allow_exit_codes=(0,)):
        out_idx = argv.index('--out-dir')
        staged_dir = Path(argv[out_idx + 1])
        gen_vid = _make_video(staged_dir / 'clip.mp4', width=320, height=180, duration=0.8)
        return Args(returncode=0, stdout=json.dumps({'file': str(gen_vid), 'media_id': 'm_123'}), stderr='')

    with patch.object(gflow, '_run_gflow', side_effect=_fake_run_vid):
        res_vid = gflow.cmd_video(Args(
            prompt='slow push in on neon street', out=str(vid_out), mode='auto',
            name='street_broll', initial_frame=None, end_frame=None, ref=[],
            model='veo-lite', aspect='16:9', duration=4, resolution=None, count=1,
            max_credits=20, normalize=True, target_fps=30, dry_run=False, cli=str(fake_cli),
        ))
    raw_vid = Path(res_vid['outputs'][0]['media'])
    norm_vid = Path(res_vid['outputs'][0]['normalized']['media'])
    assert raw_vid.is_file() and norm_vid.is_file()
    assert res_vid['outputs'][0]['normalized']['probe']['fps'] == 30.0
    plan = {
        'schema_version': 1,
        'name': 'gflow-prov-check',
        'mode': 'script',
        'canvas': {'width': 320, 'height': 180, 'fps': 30},
        'clips': [{'path': str(norm_vid), 'start': 0, 'duration': 0.5}],
        'audio': [],
        'captions': [],
    }
    records = core.provenance(plan)
    assert len(records) == 1 and records[0]['provider'] == 'google_flow'
    checks.append('video t2v validation, attempt lock, real CFR normalization, and runtime_core.provenance pass')

    # 6. Bridge: real FFmpeg frame extraction (16:9 & 9:16 auto-aspect) + mocked i2v.
    src_land = _make_video(root / 'src_land.mp4', width=320, height=180, duration=1.0, color='blue')
    src_port = _make_video(root / 'src_port.mp4', width=180, height=320, duration=1.0, color='green')

    br_frames_only = gflow.cmd_bridge(Args(
        from_video=str(src_port), from_time=None, to_video=None, to_time=None,
        out=str(root / 'bridge-portrait'), name='p_bridge', prompt=None,
        model='veo-lite', aspect=None, duration=None, resolution=None, max_credits=None,
        normalize=False, target_fps=30, dry_run=False, cli=None,
    ))
    assert br_frames_only['status'] == 'frames_extracted'
    assert br_frames_only['inferred_aspect'] == '9:16'
    assert Path(br_frames_only['frames']['start']['path']).is_file()

    with patch.object(gflow, '_run_gflow', side_effect=_fake_run_vid):
        br_gen = gflow.cmd_bridge(Args(
            from_video=str(src_land), from_time=0.8, to_video=str(src_land), to_time=0.1,
            out=str(root / 'bridge-land'), name='l_bridge', prompt='smooth whip pan transition',
            model='veo-lite', aspect=None, duration=4, resolution=None, max_credits=20,
            normalize=False, target_fps=30, dry_run=False, cli=str(fake_cli),
        ))
    assert br_gen['status'] == 'passed' and br_gen['mode'] == 'i2v'
    assert br_gen['inferred_aspect'] == '16:9'
    assert Path(br_gen['frames']['start']['path']).is_file() and Path(br_gen['frames']['end']['path']).is_file()
    assert Path(br_gen['outputs'][0]['media']).is_file()
    checks.append('bridge real FFmpeg frame extraction, auto aspect, and mocked i2v generation')

    return {
        'status': 'passed',
        'offline_flow_mocks': True,
        'checks': checks,
        'human_review': 'unverified',
        'live_flow_generation': 'unverified',
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out')
    args = parser.parse_args()
    if args.out:
        outcome = check(Path(args.out).resolve())
    else:
        with tempfile.TemporaryDirectory(prefix='openedit-gflow-check-') as temporary:
            outcome = check(Path(temporary) / 'check')
    editor.emit(outcome)


if __name__ == '__main__':
    main()
