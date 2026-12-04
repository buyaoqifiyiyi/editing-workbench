"""Unit tests for optional Google Flow (gflow-cli) integration."""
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

import gflow  # noqa: E402
import gflow_self_check  # noqa: E402
import runtime_paths  # noqa: E402


class GflowTests(unittest.TestCase):
    def test_discover_gflow_cli_explicit_env_and_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            fake = Path(directory) / ('gflow.exe' if os.name == 'nt' else 'gflow')
            fake.write_text('stub', encoding='utf-8')
            self.assertEqual(runtime_paths.discover_gflow_cli(str(fake)), fake.resolve())
            with self.assertRaises(ValueError):
                runtime_paths.discover_gflow_cli('relative-gflow')
            with self.assertRaises(ValueError):
                runtime_paths.discover_gflow_cli(str(Path(directory) / 'missing-gflow'))
            with patch.dict(os.environ, {'OPENEDIT_GFLOW_CLI': str(fake)}):
                self.assertEqual(runtime_paths.discover_gflow_cli(), fake.resolve())
            with patch.dict(os.environ, {'OPENEDIT_GFLOW_CLI': ''}), \
                    patch.object(runtime_paths.shutil, 'which', return_value=str(fake)):
                self.assertEqual(runtime_paths.discover_gflow_cli(), fake.resolve())

    def test_gflow_offline_self_check_passes(self):
        with tempfile.TemporaryDirectory() as directory:
            outcome = gflow_self_check.check(Path(directory) / 'out')
            self.assertEqual(outcome['status'], 'passed')
            self.assertTrue(len(outcome['checks']) >= 6)

    def test_retiring_model_advisory_and_dry_run_flags(self):
        with tempfile.TemporaryDirectory() as directory:
            out_dir = Path(directory) / 'out'
            res = gflow.cmd_video(type('Args', (), {
                'prompt': 'sunset ocean waves',
                'out': str(out_dir),
                'mode': 'auto',
                'name': None,
                'initial_frame': None,
                'end_frame': None,
                'ref': [],
                'model': 'omni-flash',
                'aspect': '16:9',
                'duration': 6,
                'resolution': '720p',
                'count': 1,
                'max_credits': 30,
                'project': None,
                'profile': None,
                'browser_visibility': 'headless',
                'normalize': True,
                'target_fps': 30,
                'review_note': None,
                'dry_run': True,
                'cli': None,
            })())
            self.assertEqual(res['status'], 'dry_run')
            self.assertIn('--out-dir', res['command'])
            self.assertIn('--max-credits', res['command'])
            self.assertTrue(any('2026-12-05' in w for w in res['warnings']))


if __name__ == '__main__':
    unittest.main()
