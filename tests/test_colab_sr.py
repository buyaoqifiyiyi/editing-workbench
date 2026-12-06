"""Unit tests for optional Google Colab GPU super-resolution (colab-sr) integration."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
scripts_dir = root / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
for p in (str(root / 'src'), str(scripts_dir)):
    if p not in sys.path:
        sys.path.insert(0, p)

import colab_sr  # noqa: E402
import colab_sr_self_check  # noqa: E402
import runtime_paths  # noqa: E402


class ColabSrTests(unittest.TestCase):
    def test_discover_colab_cli_explicit_env_and_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            fake = Path(directory) / ('colab.exe' if os.name == 'nt' else 'colab')
            fake.write_text('stub', encoding='utf-8')
            self.assertEqual(runtime_paths.discover_colab_cli(str(fake)), fake.resolve())
            with self.assertRaises(ValueError):
                runtime_paths.discover_colab_cli('relative-colab')
            with self.assertRaises(ValueError):
                runtime_paths.discover_colab_cli(str(Path(directory) / 'missing-colab'))
            with patch.dict(os.environ, {'OPENEDIT_COLAB_CLI': str(fake)}):
                self.assertEqual(runtime_paths.discover_colab_cli(), fake.resolve())
            with patch.dict(os.environ, {'OPENEDIT_COLAB_CLI': ''}), \
                    patch.object(runtime_paths.shutil, 'which', return_value=str(fake)):
                self.assertEqual(runtime_paths.discover_colab_cli(), fake.resolve())

    def test_parse_usage_and_pure_ascii_remote_scripts(self):
        parsed = colab_sr.parse_usage(
            'Current balance: 199.98 compute units\nUsage rate: 1.96/hr\nActive assignments: 1\n'
        )
        self.assertEqual(parsed['balance'], 199.98)
        self.assertEqual(parsed['usage_rate_per_hr'], 1.96)
        self.assertEqual(parsed['active_assignments'], 1)

        self.assertIn('realesrgan_general_x4v3', colab_sr.SR_MODELS)
        spec_v3 = colab_sr.SR_MODELS['realesrgan_general_x4v3']
        self.assertEqual(spec_v3['native_scale'], 4)
        self.assertEqual(spec_v3['weight_name'], 'realesr-general-x4v3.pth')

        re_script = colab_sr.build_realesrgan_script(
            kind='video',
            remote_input='/content/sr_in.mp4',
            remote_output='/content/sr_out.mp4',
            weight_name='RealESRGAN_x4plus.pth',
            weight_url='https://example.com/RealESRGAN_x4plus.pth',
            native_scale=4,
            requested_scale=2.0,
        )
        sv_script = colab_sr.build_seedvr2_script(
            kind='video',
            remote_input='/content/sr_in.mp4',
            remote_output='/content/sr_out.mp4',
            dit_model='seedvr2_ema_3b_fp8_e4m3fn.safetensors',
            resolution=1080,
        )
        re_script.encode('ascii')
        sv_script.encode('ascii')
        self.assertIn('spandrel', re_script)
        self.assertIn('F.interpolate', re_script)
        self.assertIn('antialias=True', re_script)
        self.assertIn('to(torch.uint8)', re_script)
        self.assertNotIn('Image.Resampling.LANCZOS', re_script)
        self.assertIn('inference_cli.py', sv_script)

    def test_colab_sr_offline_self_check_passes(self):
        with tempfile.TemporaryDirectory() as directory:
            outcome = colab_sr_self_check.check(Path(directory) / 'out')
            self.assertEqual(outcome['status'], 'passed')
            self.assertTrue(len(outcome['checks']) >= 7)

    def test_standalone_execution_bootstraps_paths_and_api_schema_accepts_new_flags(self):
        import subprocess
        import sys
        from openedit_engine import api  # noqa: E402
        script_path = scripts_dir / 'colab_sr.py'
        clean_env = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
        res = subprocess.run([sys.executable, str(script_path), 'models'], env=clean_env, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn('realesrgan_general_x4v3', res.stdout)

        schema = api.OPERATION_SCHEMAS['colab-sr']['subcommands']['upscale']
        self.assertIn('realesrgan_general_x4v3', schema['model']['choices'])
        self.assertIn('fallback_gpu', schema)
        self.assertIn('chunk_seconds', schema)

    def test_l4_503_auto_fallback_to_t4_and_chunked_upscale(self):
        import types
        with tempfile.TemporaryDirectory() as directory:
            root_dir = Path(directory)
            src_vid = root_dir / 'sample.mp4'
            src_vid.write_bytes(b'src')
            fake_cli = root_dir / ('colab.exe' if os.name == 'nt' else 'colab')
            fake_cli.write_text('stub', encoding='utf-8')
            calls = []

            def fake_run_colab(_cli, args, *, env, timeout=120, allow_exit_codes=(0,)):
                calls.append(list(args))
                if args[0] == 'new' and '--gpu' in args and args[args.index('--gpu') + 1] == 'L4':
                    raise ValueError('colab failed (exit 1): Service Unavailable')
                if args[0] == 'exec':
                    return types.SimpleNamespace(returncode=0, stdout='COLAB_SR_DONE:{"width":2160,"height":3840}\n', stderr='')
                if args[0] == 'download':
                    Path(args[-1]).write_bytes(b'fake-4k-chunk')
                return types.SimpleNamespace(returncode=0, stdout='ok', stderr='')

            def fake_prep(_src, _info, temp_dir, *, start=None, duration=None, clip_name='in_video_only.mp4'):
                p = Path(temp_dir) / clip_name
                p.write_bytes(b'chunk-in')
                return p, {'start': start or 0.0, 'duration': duration or 12.0}

            args = types.SimpleNamespace(
                input=str(src_vid), out=str(root_dir / 'out'), name='chunked_4k',
                backend='realesrgan', model='realesrgan_general_x4v3', scale=2.0, resolution=None,
                gpu='L4', fallback_gpu=None, high_mem=False, start=None, duration=None,
                chunk_seconds=6.0, max_upload_mb=48, tile=640, batch_size=5,
                normalize=False, target_fps=30, session=None, keep_session=False,
                review_note=None, dry_run=False, cli=str(fake_cli),
            )
            fake_info = {'kind': 'video', 'duration': 12.0, 'has_audio': False, 'video_codec': 'h264', 'vfr': False}
            with patch.object(colab_sr.editor, 'probe', return_value=fake_info), \
                 patch.object(colab_sr.editor, 'run'), \
                 patch.object(colab_sr, '_prepare_upload_clip', side_effect=fake_prep), \
                 patch.object(colab_sr, '_concat_mp4_segments', side_effect=lambda segs, out_p, td: Path(out_p).write_bytes(b'merged-4k')), \
                 patch.object(colab_sr, '_run_colab', side_effect=fake_run_colab), \
                 patch.object(colab_sr, 'write_provenance', return_value={'media': 'chunked_4k.mp4'}):
                rep = colab_sr.cmd_upscale(args)

            self.assertEqual(rep['status'], 'passed')
            self.assertEqual(rep['requested_gpu'], 'L4')
            self.assertEqual(rep['gpu'], 'T4')
            self.assertEqual(rep['chunks'], 2)
            self.assertTrue(rep['ephemeral_stopped'])
            self.assertTrue(any(c[0] == 'stop' for c in calls))
            self.assertTrue(any('L4 unavailable; fell back to T4' in w for w in rep['warnings']))


if __name__ == '__main__':
    unittest.main()
