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
        self.assertIn('inference_cli.py', sv_script)

    def test_colab_sr_offline_self_check_passes(self):
        with tempfile.TemporaryDirectory() as directory:
            outcome = colab_sr_self_check.check(Path(directory) / 'out')
            self.assertEqual(outcome['status'], 'passed')
            self.assertTrue(len(outcome['checks']) >= 7)


if __name__ == '__main__':
    unittest.main()
