"""Headless QC gate summary for hyperframes_backend (HyperFrames 0.10.0 check)."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1] / 'src/openedit_engine/runtime/scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import hyperframes_backend as hb  # noqa: E402


class CheckSummaryTests(unittest.TestCase):
    def test_summarize_counts_findings_and_transition_samples(self):
        payload = {
            'ok': False,
            'strict': False,
            'lint': {'ok': True, 'errorCount': 0, 'warningCount': 1, 'infoCount': 0,
                     'findings': [{'code': 'lint_warn', 'severity': 'warning', 'message': 'm'}]},
            'runtime': {'ok': False, 'errorCount': 1, 'warningCount': 0, 'infoCount': 0,
                        'findings': [{'code': 'page_error', 'severity': 'error', 'message': 'boom', 'selector': '#x', 'time': 0.1}]},
            'layout': {'ok': True, 'errorCount': 0, 'warningCount': 0, 'infoCount': 0, 'findings': [],
                       'samples': [0, 0.5, 1], 'transitionSamples': [0, 1]},
            'contrast': {'ok': True, 'errorCount': 0, 'warningCount': 0, 'infoCount': 0, 'findings': []},
        }
        summary = hb._summarize_check(payload)
        self.assertFalse(summary['ok'])
        self.assertEqual(summary['errors'], 1)
        self.assertEqual(summary['warnings'], 1)
        self.assertEqual(summary['layout_samples'], 3)
        self.assertEqual(summary['transition_samples'], 2)
        self.assertEqual(summary['passes']['runtime']['errors'], 1)
        self.assertEqual(summary['findings'][1]['code'], 'page_error')
        self.assertEqual(summary['findings'][1]['pass'], 'runtime')

    def test_summarize_non_dict_fallback(self):
        summary = hb._summarize_check(None)
        self.assertFalse(summary['ok'])
        self.assertEqual(summary['findings'], [])
        self.assertEqual(summary['passes'], {})

    def test_check_gate_is_transition_aware_and_blocks_on_runtime_error(self):
        with tempfile.TemporaryDirectory(prefix='oe-hf-check-') as tmp:
            root = Path(tmp)
            gsap = root / 'gsap.min.js'
            gsap.write_text('//gsap', encoding='utf-8')
            font = root / 'cjk.ttf'
            font.write_bytes(b'\x00\x01\x00\x00')
            spec = {
                'name': 't', 'duration': 0.8, 'width': 320, 'height': 240, 'fps': 30,
                'backend': 'hyperframes', 'recipe': 'kpi_bar_chart', 'check': True,
                'params': {'title': 'T', 'kpi_label': 'L', 'kpi_target': 10,
                           'bars': [{'label': 'A', 'value': 5, 'display': '+5%'},
                                    {'label': 'B', 'value': 10, 'display': '+10%'}]},
            }
            calls = []

            class FakeResult:
                def __init__(self, returncode, stdout):
                    self.returncode = returncode
                    self.stdout = stdout
                    self.stderr = ''

            def fake_run(args, *, env, timeout=180, check=True):
                calls.append(list(args))
                if 'lint' in args:
                    return FakeResult(0, '{"ok":true}')
                if 'check' in args:
                    return FakeResult(1, json.dumps({
                        'ok': False,
                        'runtime': {'ok': False, 'errorCount': 1, 'warningCount': 0, 'infoCount': 0,
                                    'findings': [{'code': 'page_error', 'severity': 'error', 'message': 'boom'}]},
                    }))
                return FakeResult(0, '{}')

            with patch.object(hb, 'find_cli', return_value=str(root / 'cli.mjs')), \
                 patch.object(hb, '_cli_command', return_value=['node', str(root / 'cli.mjs')]), \
                 patch.object(hb, '_subprocess_env', return_value={}), \
                 patch.object(hb, '_run_hf', side_effect=fake_run), \
                 patch.object(hb.runtime_paths, 'discover_hyperframes_gsap', return_value=str(gsap)), \
                 patch.object(hb.runtime_paths, 'discover_cjk_font_file', return_value=str(font)):
                with self.assertRaises(RuntimeError) as ctx:
                    hb.build_overlay(spec, str(root / 'out'), draft=False, render_video=False, use_cache=False)

            self.assertIn('check failed', str(ctx.exception))
            self.assertIn('page_error', str(ctx.exception))
            check_args = next(c for c in calls if 'check' in c)
            self.assertIn('--at-transitions', check_args)
            self.assertIn('--json', check_args)


class CacheRegressionTests(unittest.TestCase):
    def _kpi_spec(self, **extra):
        spec = {
            'name': 't', 'duration': 0.8, 'width': 320, 'height': 240, 'fps': 30,
            'backend': 'hyperframes', 'recipe': 'kpi_bar_chart', 'check': True,
            'params': {'title': 'T', 'kpi_label': 'L', 'kpi_target': 10,
                       'bars': [{'label': 'A', 'value': 5, 'display': '+5%'},
                                {'label': 'B', 'value': 10, 'display': '+10%'}]},
        }
        spec.update(extra)
        return spec

    def test_cache_key_separates_skipped_check_from_effective_check(self):
        # draft=True skips check (hf_quality='draft'); draft=False + quality='draft'
        # runs check with the same hf_quality. The keys must not collide.
        with tempfile.TemporaryDirectory(prefix='oe-hf-key-') as tmp:
            cli = Path(tmp) / 'cli.mjs'
            cli.write_text('//cli', encoding='utf-8')
            spec = self._kpi_spec()
            kwargs = dict(
                width=320, height=240, fps=30.0, duration=0.8,
                render_video=False, preview_time=0.4, gpu=False, quality='draft',
                generated_files={'index.html': '<html></html>'}, font_file=None, gsap_file=None,
            )
            key_skipped = hb._overlay_cache_key(str(cli), spec, check_effective=False, **kwargs)
            key_checked = hb._overlay_cache_key(str(cli), spec, check_effective=True, **kwargs)
            key_checked_again = hb._overlay_cache_key(str(cli), spec, check_effective=True, **kwargs)
            self.assertIsNotNone(key_skipped)
            self.assertIsNotNone(key_checked)
            self.assertNotEqual(key_skipped, key_checked)
            self.assertEqual(key_checked, key_checked_again)

    def test_cache_hit_restores_lint_and_check_reports(self):
        with tempfile.TemporaryDirectory(prefix='oe-hf-cache-') as tmp:
            root = Path(tmp)
            entry_html = root / 'index.html'
            entry_html.write_text('<html><body>x</body></html>', encoding='utf-8')
            preview_png = root / 'preview_rgba.png'
            Image.new('RGBA', (320, 240), (10, 20, 30, 255)).save(preview_png)
            lint_report = {'ok': True, 'errorCount': 0}
            check_report = {'ok': True, 'errors': 0, 'warnings': 2, 'layout_samples': 5, 'transition_samples': 3}
            result = {
                'width': 320, 'height': 240, 'fps': 30.0, 'duration': 0.8, 'quality': 'looks',
                'lint': lint_report, 'check': check_report, 'overlay_video': None,
            }
            entry_dir = root / 'cache' / 'ab' / 'abcd1234'
            hb._store_cache(entry_dir, entry_html, preview_png, result, render_video=False)
            restored = hb._try_restore_cache(
                entry_dir, root / 'out', 'T', render_video=False,
                width=320, height=240, fps=30.0, duration=0.8,
                spec={'recipe': 'kpi_bar_chart'}, cache_key='abcd1234',
                cache_root=root / 'cache', quality='looks',
            )
            self.assertIsNotNone(restored)
            self.assertTrue(restored['cache']['hit'])
            self.assertEqual(restored['lint'], lint_report)
            self.assertEqual(restored['check'], check_report)

    def test_check_with_variables_reports_default_variable_limitation(self):
        with tempfile.TemporaryDirectory(prefix='oe-hf-vars-') as tmp:
            root = Path(tmp)
            spec = {
                'name': 't', 'duration': 0.8, 'width': 320, 'height': 240, 'fps': 30,
                'backend': 'hyperframes', 'check': True,
                'html': '<!doctype html><html><body><div id="x">hi</div></body></html>',
                'variables': {'title': 'Variant'},
            }
            calls = []

            class FakeResult:
                def __init__(self, returncode, stdout):
                    self.returncode = returncode
                    self.stdout = stdout
                    self.stderr = ''

            def fake_run(args, *, env, timeout=180, check=True):
                calls.append(list(args))
                if 'lint' in args:
                    return FakeResult(0, '{"ok":true}')
                if 'check' in args:
                    return FakeResult(0, '{"ok":true,"lint":{"ok":true,"errorCount":0,"warningCount":0,"infoCount":0,"findings":[]}}')
                if 'snapshot' in args:
                    snap_dir = Path(args[args.index('--output') + 1])
                    snap_dir.mkdir(parents=True, exist_ok=True)
                    Image.new('RGBA', (320, 240), (0, 0, 0, 255)).save(snap_dir / 'frame-0000.png')
                    return FakeResult(0, '{}')
                return FakeResult(0, '{}')

            with patch.object(hb, 'find_cli', return_value=str(root / 'cli.mjs')), \
                 patch.object(hb, '_cli_command', return_value=['node', str(root / 'cli.mjs')]), \
                 patch.object(hb, '_subprocess_env', return_value={}), \
                 patch.object(hb, '_run_hf', side_effect=fake_run), \
                 patch.object(hb.runtime_paths, 'discover_hyperframes_gsap', return_value=None), \
                 patch.object(hb.runtime_paths, 'discover_cjk_font_file', return_value=None):
                result = hb.build_overlay(spec, str(root / 'out'), draft=False, render_video=False, use_cache=False)

            self.assertTrue(result['check']['ok'])
            self.assertFalse(result['check']['variables_applied'])
            self.assertIn('default-variable', result['check']['variables_note'])
            check_args = next(c for c in calls if 'check' in c)
            self.assertNotIn('--variables-file', check_args)


if __name__ == '__main__':
    unittest.main()
