"""Offline colab-3d integration self-check. Colab CLI calls are mocked; FFmpeg decode, normalize, GLB check, and provenance are real."""
import argparse
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace as Args
from unittest.mock import patch

from PIL import Image

import colab_3d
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


def _make_png(path, size=(96, 96), color=(230, 230, 235, 255)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGBA', size, color=color).save(path)
    return path


def _make_minimal_glb(path):
    """Write a minimal valid 12-byte glTF binary header + empty JSON chunk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    json_bytes = b'{"asset":{"version":"2.0"}} '
    header = struct.pack('<III', 0x46546C67, 2, 12 + 8 + len(json_bytes))
    chunk = struct.pack('<II', len(json_bytes), 0x4E4F534A) + json_bytes
    path.write_bytes(header + chunk)
    return path


def check(root):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    checks = []

    src_img = _make_png(root / 'solo_ref.png')
    sample_glb = _make_minimal_glb(root / 'sample_input.glb')

    # 1. Output dir safety guard.
    for forbidden in (runtime_paths.RUNTIME_ROOT / '3d-out', Path.home() / '.agents' / 'skills' / '3d-out'):
        _refuses(lambda: colab_3d.cmd_shape(Args(input=str(src_img), out=str(forbidden), dry_run=True)))
        _refuses(lambda: colab_3d.cmd_render(Args(mesh=str(sample_glb), out=str(forbidden), mode='preview', dry_run=True)))
    checks.append('output directory guard rejects engine and skills paths')

    # 2. Presets, status & usage.
    pr = colab_3d.cmd_presets(Args())
    assert 'hunyuan3d_2mini' in pr['shape_models']
    assert 'studio_small_09' in pr['hdri_presets'] and 'studio_small_08' in pr['hdri_presets']
    fake_cli = root / 'fake-colab.exe'
    fake_cli.write_text('stub', encoding='utf-8')
    with patch.object(runtime_paths, 'discover_colab_cli', return_value=fake_cli), \
            patch.object(colab_sr, '_run_colab', return_value=Args(
                returncode=0,
                stdout='Current balance: 150.00 compute units\nUsage rate: 4.80/hr\nActive assignments: 0\n',
                stderr='',
            )):
        usg = colab_3d.cmd_usage(Args(cli=None))
        assert usg['balance'] == 150.0 and usg['active_assignments'] == 0
    checks.append('presets catalog and live usage parsing work cleanly')

    # 3. Validation & oversize guards.
    _refuses(lambda: colab_3d.cmd_shape(Args(input=str(sample_glb), out=str(root / 'bad-in'), dry_run=True)))
    _refuses(lambda: colab_3d.cmd_render(Args(out=str(root / 'missing-mesh'), mode='preview', dry_run=True)))
    _refuses(lambda: colab_3d.cmd_render(Args(out=str(root / 'missing-blend'), mode='blend', dry_run=True)))
    _refuses(lambda: colab_3d.cmd_render(Args(out=str(root / 'missing-script'), mode='custom', dry_run=True)))
    _refuses(lambda: colab_3d.cmd_exec(Args(out=str(root / 'bad-skill'), skill='../bad', script='x.py', dry_run=True)))
    big_img = root / 'big.png'
    big_img.write_bytes(b'\x89PNG\r\n\x1a\n' + b'0' * (2 * 1024 * 1024))
    with patch.object(editor, 'probe', return_value={'kind': 'image', 'width': 64, 'height': 64}):
        _refuses(lambda: colab_3d.cmd_shape(Args(
            input=str(big_img), out=str(root / 'oversize'), max_upload_mb=1, dry_run=True
        )))
    checks.append('input kind, missing mesh/script, and max-upload guards reject invalid calls')

    # 4. Dry-run shape, render (including blend/transparent/mov), and exec.
    dry_shape = colab_3d.cmd_shape(Args(input=str(src_img), out=str(root / 'dry-shape'), dry_run=True))
    dry_render = colab_3d.cmd_render(Args(
        mesh=str(sample_glb), out=str(root / 'dry-render'), mode='turntable', hdri='studio_small_09', backdrop='dark', dry_run=True
    ))
    sample_blend = root / 'scene.blend'
    sample_blend.write_bytes(b'BLENDER-v502')
    dry_blend = colab_3d.cmd_render(Args(
        blend=str(sample_blend), out=str(root / 'dry-blend'), mode='blend', backdrop='transparent', dry_run=True
    ))
    dry_exec = colab_3d.cmd_exec(Args(
        skill='blender-core', script='env_report.py', blend=str(sample_blend),
        out=str(root / 'dry-exec'), download_blend=True, dry_run=True,
    ))
    assert dry_shape['status'] == 'dry_run' and dry_shape['gpu'] == 'L4'
    assert dry_render['status'] == 'dry_run' and dry_render['format'] == 'mp4'
    assert dry_blend['status'] == 'dry_run' and dry_blend['format'] == 'mov' and dry_blend['blender_version'] == '5.2.6'
    assert dry_exec['status'] == 'dry_run' and dry_exec['skill'] == 'blender-core' and dry_exec['planned_output'].endswith('.blend')
    checks.append('dry-run resolves shape, render (mp4/mov/blend), and exec defaults')

    # 5. Mocked shape extraction (pin + restart-kernel + shape + valid glTF header + auto-stop).
    shape_calls = []

    def _fake_colab_shape(_cli, argv, *, env, timeout=120, allow_exit_codes=(0,)):
        shape_calls.append(list(argv))
        if argv[0] == 'exec' and 'run_hy3d_shape' in argv[-1]:
            return Args(returncode=0, stdout='COLAB_3D_DONE:{"verts":12,"faces":20}\n', stderr='')
        if argv[0] == 'download':
            _make_minimal_glb(Path(argv[-1]))
        return Args(returncode=0, stdout='', stderr='')

    with patch.object(colab_sr, '_run_colab', side_effect=_fake_colab_shape):
        res_shape = colab_3d.cmd_shape(Args(
            input=str(src_img), out=str(root / 'shape-out'), name='earbud_shell', cli=str(fake_cli), dry_run=False
        ))
    assert res_shape['status'] == 'passed' and res_shape['ephemeral_stopped'] is True
    assert any(c[0] == 'restart-kernel' for c in shape_calls)
    assert any(c[0] == 'stop' for c in shape_calls)
    assert Path(res_shape['output']['mesh']).is_file()
    assert Path(res_shape['output']['provenance']).is_file()
    checks.append('mocked shape extraction enforces kernel restart, GLB check, provenance, and stop')

    # 6. Mocked preview PNG + turntable MP4 with real FFmpeg normalize & runtime_core.provenance().
    def _fake_colab_preview(_cli, argv, *, env, timeout=120, allow_exit_codes=(0,)):
        if argv[0] == 'exec':
            return Args(returncode=0, stdout='COLAB_3D_DONE:{"mode":"preview"}\n', stderr='')
        if argv[0] == 'download':
            _make_png(Path(argv[-1]), size=(160, 90))
        return Args(returncode=0, stdout='', stderr='')

    with patch.object(colab_sr, '_run_colab', side_effect=_fake_colab_preview):
        res_prev = colab_3d.cmd_render(Args(
            mesh=res_shape['output']['mesh'], out=str(root / 'prev-out'), mode='preview', cli=str(fake_cli), dry_run=False
        ))
    assert res_prev['status'] == 'passed' and res_prev['output']['kind'] == 'image'

    def _fake_colab_turn(_cli, argv, *, env, timeout=120, allow_exit_codes=(0,)):
        if argv[0] == 'exec':
            return Args(returncode=0, stdout='COLAB_3D_DONE:{"mode":"turntable"}\n', stderr='')
        if argv[0] == 'download':
            editor.run([
                editor.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
                '-f', 'lavfi', '-i', 'color=c=black:s=160x90:r=24:d=0.6',
                '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(Path(argv[-1])),
            ], timeout=60)
        return Args(returncode=0, stdout='', stderr='')

    with patch.object(colab_sr, '_run_colab', side_effect=_fake_colab_turn):
        res_turn = colab_3d.cmd_render(Args(
            mesh=res_shape['output']['mesh'], out=str(root / 'turn-out'), mode='turntable',
            normalize=True, target_fps=30, cli=str(fake_cli), dry_run=False,
        ))
    norm_vid = Path(res_turn['output']['normalized']['media'])
    assert res_turn['output']['normalized']['probe']['fps'] == 30.0
    assert core.provenance({
        'schema_version': 1, 'name': 'colab3d-turn', 'mode': 'script',
        'canvas': {'width': 160, 'height': 90, 'fps': 30},
        'clips': [{'path': str(norm_vid), 'start': 0, 'duration': 0.5}], 'audio': [], 'captions': [],
    })[0]['provider'] == 'google_colab'
    checks.append('mocked preview PNG, turntable MP4 decode, CFR normalize, and provenance pass')

    # 7. Mocked mode=blend transparent ProRes 4444 MOV + colab-3d exec with @@JSON@@ & .blend download.
    def _fake_colab_blend_mov(_cli, argv, *, env, timeout=120, allow_exit_codes=(0,)):
        if argv[0] == 'exec':
            return Args(returncode=0, stdout='COLAB_3D_DONE:{"mode":"blend"}\n', stderr='')
        if argv[0] == 'download':
            editor.run([
                editor.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
                '-f', 'lavfi', '-i', 'color=c=white@0.5:s=160x90:r=24:d=0.4,format=rgba',
                '-an', '-c:v', 'prores_ks', '-profile:v', '4444', '-pix_fmt', 'yuva444p12le', str(Path(argv[-1])),
            ], timeout=60)
        return Args(returncode=0, stdout='', stderr='')

    with patch.object(colab_sr, '_run_colab', side_effect=_fake_colab_blend_mov):
        res_blend_mov = colab_3d.cmd_render(Args(
            blend=str(sample_blend), out=str(root / 'blend-mov-out'), mode='blend',
            backdrop='transparent', format='mov', frames=10, cli=str(fake_cli), dry_run=False,
        ))
    assert res_blend_mov['status'] == 'passed' and res_blend_mov['format'] == 'mov'
    assert res_blend_mov['output']['probe']['has_alpha'] is True

    def _fake_colab_exec(_cli, argv, *, env, timeout=120, allow_exit_codes=(0,)):
        if argv[0] == 'exec':
            return Args(
                returncode=0,
                stdout='COLAB_3D_DONE:{"results":[{"ok":true,"blender":"5.2.3"}],"result":{"ok":true,"blender":"5.2.3"},"saved_blend":"/content/saved.blend"}\n',
                stderr='',
            )
        if argv[0] == 'download':
            Path(argv[-1]).write_bytes(b'BLENDER-v502-saved')
        return Args(returncode=0, stdout='', stderr='')

    with patch.object(colab_sr, '_run_colab', side_effect=_fake_colab_exec):
        res_exec = colab_3d.cmd_exec(Args(
            skill='blender-core', script='env_report.py', blend=str(sample_blend),
            out=str(root / 'exec-out'), download_blend=True, cli=str(fake_cli), dry_run=False,
        ))
    assert res_exec['status'] == 'passed' and res_exec['result']['blender'] == '5.2.3'
    assert res_exec['saved_blend'] and Path(res_exec['saved_blend']).is_file()
    checks.append('mocked blend transparent ProRes 4444 .mov and colab-3d exec + .blend download pass')

    # 8. Guaranteed colab stop even when remote exec fails for shape, render, and exec.
    fail_shape_calls = []

    def _fake_fail(_cli, argv, *, env, timeout=120, allow_exit_codes=(0,)):
        fail_shape_calls.append(list(argv))
        if argv[0] == 'exec':
            raise ValueError('simulated remote failure')
        return Args(returncode=0, stdout='', stderr='')

    with patch.object(colab_sr, '_run_colab', side_effect=_fake_fail):
        _refuses(lambda: colab_3d.cmd_shape(Args(input=str(src_img), out=str(root / 'fail-s'), cli=str(fake_cli), dry_run=False)))
        _refuses(lambda: colab_3d.cmd_render(Args(
            mesh=str(sample_glb), out=str(root / 'fail-r'), mode='preview', cli=str(fake_cli), dry_run=False
        )))
        _refuses(lambda: colab_3d.cmd_exec(Args(
            skill='blender-core', script='env_report.py', out=str(root / 'fail-e'), cli=str(fake_cli), dry_run=False
        )))
    assert sum(1 for c in fail_shape_calls if c[0] == 'stop') == 3
    checks.append('ephemeral VM stop runs in finally for shape, render, and exec failures')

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
        with tempfile.TemporaryDirectory(prefix='openedit-colab-3d-check-') as temporary:
            outcome = check(Path(temporary) / 'check')
    editor.emit(outcome)


if __name__ == '__main__':
    raise SystemExit(main())
