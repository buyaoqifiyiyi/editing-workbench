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


class CatalogIntegrationTests(unittest.TestCase):
    def test_api_registers_hyperframes_catalog_and_knowledge_anchor(self):
        src_root = Path(__file__).resolve().parents[1] / 'src'
        if str(src_root) not in sys.path:
            sys.path.insert(0, str(src_root))
        from openedit_engine import api

        self.assertIn('hyperframes-catalog', api.operations())
        self.assertIn('hyperframes-catalog', api.OPERATION_SCHEMAS)
        tokens = api.arguments_from_params(
            'hyperframes-catalog',
            {'add': ['flash-through-white'], 'dir': 'C:/tmp/hf-proj', 'force': True},
        )
        self.assertEqual(tokens, ['--add', 'flash-through-white', '--dir', 'C:/tmp/hf-proj', '--force'])
        hits = api.search_knowledge('hyperframes catalog')
        self.assertTrue(
            any(h.get('guide') == 'capabilities' and h.get('anchor') == 'hyperframes-data-motion'
                for h in hits.get('results', [])),
            hits,
        )

    def test_stage_validate_and_cache_key_cover_catalog_subdirs(self):
        with tempfile.TemporaryDirectory(prefix='oe-hf-cat-') as tmp:
            root = Path(tmp)
            proj = root / 'proj'
            (proj / 'blocks' / 'fx').mkdir(parents=True)
            (proj / 'components').mkdir(parents=True)
            (proj / 'shaders').mkdir(parents=True)
            entry = proj / 'index.html'
            entry.write_text('<!doctype html><html><body>ok</body></html>', encoding='utf-8')
            block_html = proj / 'blocks' / 'fx' / 'index.html'
            block_html.write_text('<div>local</div>', encoding='utf-8')
            (proj / 'components' / 'helper.js').write_text('export const x = 1;', encoding='utf-8')
            (proj / 'shaders' / 'wipe.glsl').write_text('void main() {}', encoding='utf-8')

            spec = {'name': 'c', 'duration': 1.0, 'backend': 'hyperframes', 'html': str(entry)}
            validated = hb.validate_overlay_spec(dict(spec))
            self.assertEqual(Path(validated['html']), entry.resolve())

            cli = root / 'cli.mjs'
            cli.write_text('//cli', encoding='utf-8')
            gsap = root / 'gsap.min.js'
            gsap.write_text('//gsap', encoding='utf-8')
            font = root / 'cjk.ttf'
            font.write_bytes(b'\x00\x01\x00\x00')

            staged = root / 'staged'
            hb._stage_project(staged, validated, width=640, height=360, fps=30, duration=1.0, gsap_file=gsap, font_file=font)
            self.assertTrue((staged / 'blocks' / 'fx' / 'index.html').is_file())
            self.assertTrue((staged / 'components' / 'helper.js').is_file())
            self.assertTrue((staged / 'shaders' / 'wipe.glsl').is_file())
            self.assertTrue((staged / 'vendor' / 'gsap.min.js').is_file())
            self.assertTrue((staged / 'vendor' / 'cjk.ttf').is_file())

            kw = dict(width=640, height=360, fps=30.0, duration=1.0, render_video=False,
                      preview_time=0.5, gpu=False, quality='draft', generated_files=None,
                      font_file=font, gsap_file=gsap)
            k1 = hb._overlay_cache_key(str(cli), validated, **kw)
            block_html.write_text('<div>changed</div>', encoding='utf-8')
            k2 = hb._overlay_cache_key(str(cli), validated, **kw)
            self.assertNotEqual(k1, k2)

            block_html.write_text('<script src="https://cdn.example.com/lib.js"></script>', encoding='utf-8')
            with self.assertRaises(ValueError):
                hb.validate_overlay_spec({'name': 'c', 'duration': 1.0, 'backend': 'hyperframes', 'html': str(entry)})
            hb.validate_overlay_spec({
                'name': 'c', 'duration': 1.0, 'backend': 'hyperframes',
                'html': str(entry), 'allow_network': True,
            })

    def test_catalog_search_and_add_validation(self):
        class FakeResult:
            def __init__(self, stdout):
                self.returncode = 0
                self.stdout = stdout
                self.stderr = ''

        with tempfile.TemporaryDirectory(prefix='oe-hf-cli-') as tmp:
            root = Path(tmp)
            cli = root / 'cli.mjs'
            cli.write_text('//cli', encoding='utf-8')
            gsap = root / 'gsap.min.js'
            gsap.write_text('//gsap', encoding='utf-8')
            font = root / 'cjk.ttf'
            font.write_bytes(b'\x00\x01\x00\x00')

            calls = []

            def fake_run(args, *, env, timeout=60, check=True):
                calls.append(list(args))
                if 'catalog' in args and '--query' in args:
                    return FakeResult(json.dumps({'total': 3, 'results': [{'name': 'a'}, {'name': 'b'}, {'name': 'c'}]}))
                if 'catalog' in args:
                    return FakeResult(json.dumps([{'name': 'x'}, {'name': 'y'}]))
                if 'init' in args:
                    p = Path(args[args.index('init') + 1])
                    p.mkdir(parents=True, exist_ok=True)
                    (p / 'index.html').write_text('<html></html>', encoding='utf-8')
                    return FakeResult('')
                if 'add' in args:
                    return FakeResult(json.dumps({'installed': ['flash-through-white']}))
                return FakeResult('{}')

            with patch.object(hb, 'find_cli', return_value=str(cli)), \
                 patch.object(hb, '_cli_command', return_value=['node', str(cli)]), \
                 patch.object(hb, '_subprocess_env', return_value={}), \
                 patch.object(hb, '_run_hf', side_effect=fake_run), \
                 patch.object(hb.runtime_paths, 'discover_hyperframes_gsap', return_value=str(gsap)), \
                 patch.object(hb.runtime_paths, 'discover_cjk_font_file', return_value=str(font)):
                res_dict = hb.catalog_search(query='wipe', limit=2)
                self.assertEqual(res_dict['total'], 3)
                self.assertEqual(res_dict['returned'], 2)

                res_list = hb.catalog_search(tag='transition', limit=1)
                self.assertEqual(res_list['total'], 2)
                self.assertEqual(res_list['returned'], 1)

                proj = root / 'my_proj'
                added = hb.catalog_add(['flash-through-white'], str(proj), variables={'speed': 1.2}, force=True)
                self.assertEqual(added['status'], 'ok')
                self.assertTrue((proj / 'vendor' / 'gsap.min.js').is_file())
                self.assertTrue((proj / 'vendor' / 'cjk.ttf').is_file())
                add_cmd = next(c for c in calls if 'add' in c)
                self.assertIn('--force', add_cmd)
                self.assertIn('--vars', add_cmd)

                for bad in ('--evil', '../escape', 'bad name', ''):
                    with self.assertRaises(ValueError):
                        hb.catalog_add([bad], str(proj))

    def test_extra_fonts_validation_staging_and_cache_invalidation(self):
        import runtime_core as core

        with tempfile.TemporaryDirectory(prefix='oe-hf-fonts-') as tmp:
            root = Path(tmp)
            cli = root / 'cli.mjs'
            cli.write_text('//cli', encoding='utf-8')
            gsap = root / 'gsap.min.js'
            gsap.write_text('//gsap', encoding='utf-8')
            main_font = root / 'brush.ttf'
            main_font.write_bytes(b'\x00\x01\x00\x00main')
            serif_font = root / 'serif.ttf'
            serif_font.write_bytes(b'\x00\x01\x00\x00serif1')
            html_file = root / 'index.html'
            html_file.write_text('<div>multi</div>', encoding='utf-8')

            spec = hb.validate_overlay_spec({
                'name': 'multi',
                'duration': 1.0,
                'backend': 'hyperframes',
                'html': str(html_file),
                'font_path': str(main_font),
                'fonts': {'serif': 'serif.ttf'},
            }, base_dir=root)
            self.assertEqual(spec['fonts']['serif'], str(serif_font.resolve()))

            staged = root / 'staged'
            hb._stage_project(staged, spec, width=1920, height=1080, fps=30, duration=1.0,
                              gsap_file=gsap, font_file=main_font)
            staged_serif = staged / 'vendor' / 'fonts' / 'serif.ttf'
            self.assertTrue(staged_serif.is_file())
            self.assertEqual(staged_serif.read_bytes(), b'\x00\x01\x00\x00serif1')

            kw = dict(width=1920, height=1080, fps=30.0, duration=1.0, render_video=False,
                      preview_time=0.5, gpu=False, quality='draft', generated_files=None,
                      font_file=main_font, gsap_file=gsap)
            k1 = hb._overlay_cache_key(str(cli), spec, **kw)
            serif_font.write_bytes(b'\x00\x01\x00\x00serif2')
            k2 = hb._overlay_cache_key(str(cli), spec, **kw)
            self.assertNotEqual(k1, k2)

            # Reject bad alias, missing file, disallowed extension, and effectcraft misuse
            for bad_fonts in (
                {'bad alias': 'serif.ttf'},
                {'../evil': 'serif.ttf'},
                {'missing': 'nope.ttf'},
                {'badext': 'index.html'},
                {},
            ):
                with self.assertRaises(ValueError):
                    hb.validate_overlay_spec({
                        'name': 'bad', 'duration': 1.0, 'backend': 'hyperframes',
                        'html': str(html_file), 'fonts': bad_fonts,
                    }, base_dir=root)

            plan_path = root / 'plan.json'
            plan_path.write_text(json.dumps({
                'schema_version': 2,
                'name': 'font_gate_test',
                'canvas': {'width': 320, 'height': 180, 'fps': 30},
                'clips': [{'path': 'index.html', 'start': 0.0, 'duration': 1.0}],
                'overlays': [{
                    'name': 'ec_bad', 'backend': 'effectcraft', 'start': 0.0, 'duration': 1.0,
                    'fonts': {'serif': 'serif.ttf'},
                    'layers': [{'type': 'text', 'text': 'hi'}],
                }],
            }), encoding='utf-8')
            with patch.object(core, 'probe', return_value={
                'kind': 'image', 'width': 320, 'height': 180, 'fps': 0.0, 'duration': 0.0,
                'has_video': True, 'has_audio': False, 'vfr': False,
            }):
                with self.assertRaisesRegex(ValueError, 'hyperframes'):
                    core.validate_plan(str(plan_path))

    def test_safe_zone_validation_cache_key_and_no_best_effort_render(self):
        with tempfile.TemporaryDirectory(prefix='oe-hf-sz-') as tmp:
            root = Path(tmp)
            gsap = root / 'gsap.min.js'
            gsap.write_text('//gsap', encoding='utf-8')
            font = root / 'cjk.ttf'
            font.write_bytes(b'\x00\x01\x00\x00')
            cli = root / 'cli.mjs'
            cli.write_text('//cli', encoding='utf-8')
            base = {
                'name': 'sz', 'duration': 0.8, 'width': 320, 'height': 240, 'fps': 30,
                'backend': 'hyperframes', 'recipe': 'kpi_bar_chart', 'check': True, 'safe_zone': 'TikTok',
                'params': {'title': 'T', 'kpi_label': 'L', 'kpi_target': 10,
                           'bars': [{'label': 'A', 'value': 5, 'display': '+5%'},
                                    {'label': 'B', 'value': 10, 'display': '+10%'}]},
            }
            norm = hb.validate_overlay_spec(dict(base))
            self.assertEqual(norm['safe_zone'], 'tiktok')
            with self.assertRaises(ValueError):
                hb.validate_overlay_spec({**base, 'safe_zone': 'invalid_zone'})

            kw = dict(width=320, height=240, fps=30.0, duration=0.8, render_video=False,
                      preview_time=0.4, gpu=False, quality='looks',
                      generated_files={'index.html': '<html></html>'}, font_file=font, gsap_file=gsap)
            k_tt = hb._overlay_cache_key(str(cli), norm, check_effective=True, **kw)
            k_std = hb._overlay_cache_key(str(cli), {**norm, 'safe_zone': 'standard'}, check_effective=True, **kw)
            self.assertNotEqual(k_tt, k_std)

            calls = []

            class FakeResult:
                def __init__(self, stdout='{"ok":true}'):
                    self.returncode = 0
                    self.stdout = stdout
                    self.stderr = ''

            def fake_run(args, *, env, timeout=180, check=True):
                calls.append(list(args))
                if 'render' in args:
                    mov_path = Path(args[args.index('--output') + 1])
                    mov_path.parent.mkdir(parents=True, exist_ok=True)
                    mov_path.write_bytes(b'MOV')
                return FakeResult()

            def fake_core_run(cmd, **_kwargs):
                if str(cmd[-1]).endswith('.png'):
                    Image.new('RGBA', (320, 240), (0, 0, 0, 0)).save(cmd[-1])

            with patch.object(hb, 'find_cli', return_value=str(cli)), \
                 patch.object(hb, '_cli_command', return_value=['node', str(cli)]), \
                 patch.object(hb, '_subprocess_env', return_value={}), \
                 patch.object(hb, '_run_hf', side_effect=fake_run), \
                 patch.object(hb.runtime_paths, 'discover_hyperframes_gsap', return_value=str(gsap)), \
                 patch.object(hb.runtime_paths, 'discover_cjk_font_file', return_value=str(font)), \
                 patch.object(hb.core, 'probe', return_value={'has_alpha': True, 'pix_fmt': 'yuva444p12le', 'video_codec': 'prores'}), \
                 patch.object(hb.core, 'run', side_effect=fake_core_run), \
                 patch.object(hb.core, 'tool', return_value='ffmpeg'):
                hb.build_overlay(norm, str(root / 'out'), draft=False, render_video=True, use_cache=False)

            check_args = next(c for c in calls if 'check' in c)
            self.assertIn('--safe-zone', check_args)
            self.assertEqual(check_args[check_args.index('--safe-zone') + 1], 'tiktok')
            render_args = next(c for c in calls if 'render' in c)
            self.assertIn('--no-best-effort', render_args)

    def test_stage_project_omits_unreferenced_root_but_keeps_referenced_html(self):
        with tempfile.TemporaryDirectory(prefix='oe-hf-stage-roots-') as tmp:
            root = Path(tmp)
            proj = root / 'multi'
            proj.mkdir()
            main_text = (
                '<!doctype html><html><body>'
                '<div data-composition-id="main"><iframe src="detail.html"></iframe></div>'
                '</body></html>'
            )
            alt_text = '<!doctype html><html><body><div data-composition-id="alt">Alt</div></body></html>'
            detail_text = '<!doctype html><html><body><div data-composition-id="detail">Detail</div></body></html>'
            helper_text = '<!doctype html><html><body><div>Helper</div></body></html>'
            motion_text = '{"duration":1.0,"assertions":[]}'

            main_html = proj / 'main.html'
            alt_html = proj / 'alt.html'
            detail_html = proj / 'detail.html'
            helper_html = proj / 'helper.html'
            alt_motion = proj / 'alt.motion.json'
            main_html.write_text(main_text, encoding='utf-8')
            alt_html.write_text(alt_text, encoding='utf-8')
            detail_html.write_text(detail_text, encoding='utf-8')
            helper_html.write_text(helper_text, encoding='utf-8')
            alt_motion.write_text(motion_text, encoding='utf-8')

            gsap = root / 'gsap.min.js'
            gsap.write_text('//gsap', encoding='utf-8')
            font = root / 'cjk.ttf'
            font.write_bytes(b'\x00\x01\x00\x00')

            staged = root / 'staged'
            entry, _ = hb._stage_project(
                staged,
                {'name': 'm', 'duration': 1.0, 'backend': 'hyperframes', 'html': str(main_html)},
                width=640, height=360, fps=30, duration=1.0, gsap_file=gsap, font_file=font,
            )
            self.assertEqual(entry, staged / 'index.html')
            self.assertEqual((staged / 'index.html').read_bytes(), main_html.read_bytes())
            self.assertTrue((staged / 'detail.html').is_file())
            self.assertEqual((staged / 'detail.html').read_bytes(), detail_html.read_bytes())
            self.assertTrue((staged / 'helper.html').is_file())
            self.assertTrue((staged / 'alt.motion.json').is_file())
            self.assertFalse((staged / 'alt.html').exists())
            # Source directory remains intact
            self.assertTrue(alt_html.is_file())
            self.assertEqual(alt_html.read_text(encoding='utf-8'), alt_text)

            # Second sub-case: only main.html + unreferenced alt.html + alt.motion.json (no matched sidecar)
            proj2 = root / 'multi_only_alt_motion'
            proj2.mkdir()
            main2 = proj2 / 'main.html'
            alt2 = proj2 / 'alt.html'
            main2.write_text('<!doctype html><html><body><div data-composition-id="main">M</div></body></html>', encoding='utf-8')
            alt2.write_text(alt_text, encoding='utf-8')
            (proj2 / 'alt.motion.json').write_text(motion_text, encoding='utf-8')

            staged2 = root / 'staged2'
            hb._stage_project(
                staged2,
                {'name': 'm2', 'duration': 1.0, 'backend': 'hyperframes', 'html': str(main2)},
                width=640, height=360, fps=30, duration=1.0, gsap_file=gsap, font_file=font,
            )
            self.assertFalse((staged2 / 'alt.html').exists())
            self.assertEqual(sorted(p.name for p in staged2.glob('*.html')), ['index.html'])
            target2, temp2 = hb._resolve_check_target(staged2, {'html': str(main2)})
            self.assertEqual(target2, staged2 / 'main.html')
            self.assertEqual(temp2, target2)
            self.assertTrue(target2.is_file())

    def test_scoped_html_check_motion_sidecars_cache_key_and_browser_skipped(self):
        with tempfile.TemporaryDirectory(prefix='oe-hf-scoped-') as tmp:
            root = Path(tmp)
            proj = root / 'multi'
            proj.mkdir()
            html_body = '<!doctype html><html><body><div id="headline">Hi</div></body></html>'
            foo = proj / 'foo.html'
            bar = proj / 'bar.html'
            idx = proj / 'index.html'
            foo.write_text(html_body, encoding='utf-8')
            bar.write_text(html_body, encoding='utf-8')
            idx.write_text(html_body, encoding='utf-8')
            (proj / 'foo.motion.json').write_text(
                json.dumps({'duration': 1.0, 'assertions': [{'kind': 'visibleDuring', 'selector': '#headline', 'fromSec': 0.1, 'toSec': 0.8}]}),
                encoding='utf-8',
            )
            (proj / 'bar.motion.json').write_text(
                json.dumps({'duration': 1.0, 'assertions': [{'kind': 'visibleDuring', 'selector': '#missing', 'fromSec': 0.1, 'toSec': 0.8}]}),
                encoding='utf-8',
            )
            cli = root / 'cli.mjs'
            cli.write_text('//cli', encoding='utf-8')

            # Cache key must separate identical-content files with different entry names
            kw = dict(width=320, height=180, fps=30.0, duration=1.0, render_video=False,
                      preview_time=0.5, gpu=False, quality='looks', generated_files=None,
                      font_file=None, gsap_file=None, check_effective=True)
            k_foo = hb._overlay_cache_key(str(cli), {'name': 'a', 'duration': 1.0, 'backend': 'hyperframes', 'html': str(foo), 'check': True}, **kw)
            k_bar = hb._overlay_cache_key(str(cli), {'name': 'a', 'duration': 1.0, 'backend': 'hyperframes', 'html': str(bar), 'check': True}, **kw)
            self.assertNotEqual(k_foo, k_bar)

            # Multi-page scoped check selects foo.html and removes temp foo.html copy before render/snapshot
            seen_targets = []
            temp_existed_during_check = []
            temp_existed_during_snap = []

            class FakeResult:
                def __init__(self, returncode=0, stdout='{"ok":true}'):
                    self.returncode = returncode
                    self.stdout = stdout
                    self.stderr = ''

            def fake_run(args, *, env, timeout=180, check=True):
                if 'check' in args:
                    target = Path(args[-1])
                    seen_targets.append(target)
                    temp_existed_during_check.append(target.is_file())
                    return FakeResult(0, json.dumps({
                        'ok': True,
                        'entryFile': target.name,
                        'browserSkipped': False,
                        'motion': {
                            'ok': True, 'errorCount': 0, 'warningCount': 1, 'infoCount': 0,
                            'findings': [{'code': 'motion_spec_ignored', 'severity': 'warning',
                                          'sourceFile': 'bar.motion.json', 'message': 'Skipped bar.motion.json'}],
                        },
                    }))
                if 'snapshot' in args:
                    proj_arg = Path(args[args.index('snapshot') + 1])
                    temp_existed_during_snap.append((proj_arg / 'foo.html').exists())
                    snap_dir = Path(args[args.index('--output') + 1])
                    snap_dir.mkdir(parents=True, exist_ok=True)
                    Image.new('RGBA', (320, 180), (0, 0, 0, 255)).save(snap_dir / 'frame-0000.png')
                    return FakeResult(0, '{}')
                return FakeResult(0, '{"ok":true}')

            with patch.object(hb, 'find_cli', return_value=str(cli)), \
                 patch.object(hb, '_cli_command', return_value=['node', str(cli)]), \
                 patch.object(hb, '_subprocess_env', return_value={}), \
                 patch.object(hb, '_run_hf', side_effect=fake_run), \
                 patch.object(hb.runtime_paths, 'discover_hyperframes_gsap', return_value=None), \
                 patch.object(hb.runtime_paths, 'discover_cjk_font_file', return_value=None):
                res_foo = hb.build_overlay(
                    {'name': 'f', 'duration': 1.0, 'width': 320, 'height': 180, 'fps': 30,
                     'backend': 'hyperframes', 'html': str(foo), 'check': True},
                    str(root / 'out_foo'), draft=False, render_video=False, use_cache=False,
                )
                self.assertEqual(seen_targets[-1].name, 'foo.html')
                self.assertTrue(temp_existed_during_check[-1])
                self.assertFalse(temp_existed_during_snap[-1])
                self.assertEqual(res_foo['check']['entry_file'], 'foo.html')
                self.assertEqual(res_foo['check']['ignored_motion_specs'], ['bar.motion.json'])
                self.assertFalse(res_foo['check']['browser_skipped'])

                # Index entry with sibling sidecars also passes index.html directly
                hb.build_overlay(
                    {'name': 'i', 'duration': 1.0, 'width': 320, 'height': 180, 'fps': 30,
                     'backend': 'hyperframes', 'html': str(idx), 'check': True},
                    str(root / 'out_idx'), draft=False, render_video=False, use_cache=False,
                )
                self.assertEqual(seen_targets[-1].name, 'index.html')

                # Draft still skips check completely
                prev_cnt = len(seen_targets)
                hb.build_overlay(
                    {'name': 'd', 'duration': 1.0, 'width': 320, 'height': 180, 'fps': 30,
                     'backend': 'hyperframes', 'html': str(foo), 'check': True},
                    str(root / 'out_draft'), draft=True, render_video=False, use_cache=False,
                )
                self.assertEqual(len(seen_targets), prev_cnt)

            # Legacy single-page project with one arbitrary-named sidecar keeps directory check
            legacy = root / 'legacy'
            legacy.mkdir()
            l_html = legacy / 'main.html'
            l_html.write_text(html_body, encoding='utf-8')
            (legacy / 'custom.motion.json').write_text('{"duration":1,"assertions":[]}', encoding='utf-8')
            staged_legacy = root / 'staged_legacy'
            staged_legacy.mkdir()
            (staged_legacy / 'index.html').write_text(html_body, encoding='utf-8')
            (staged_legacy / 'custom.motion.json').write_text('{"duration":1,"assertions":[]}', encoding='utf-8')
            target_leg, temp_leg = hb._resolve_check_target(staged_legacy, {'html': str(l_html)})
            self.assertEqual(target_leg, staged_legacy)
            self.assertIsNone(temp_leg)

            # Non-matching sibling sidecar isolation: foo.html without foo.motion.json alongside bar.html + bar.motion.json
            staged_iso = root / 'staged_iso'
            staged_iso.mkdir()
            (staged_iso / 'index.html').write_text(html_body, encoding='utf-8')
            (staged_iso / 'bar.html').write_text(html_body, encoding='utf-8')
            (staged_iso / 'bar.motion.json').write_text('{"duration":1,"assertions":[]}', encoding='utf-8')
            target_iso, temp_iso = hb._resolve_check_target(staged_iso, {'html': str(foo)})
            self.assertEqual(target_iso.name, 'foo.html')
            self.assertEqual(temp_iso, target_iso)

            # browserSkipped=True must never pass as ok
            skipped_summary = hb._summarize_check({'ok': True, 'browserSkipped': True})
            self.assertFalse(skipped_summary['ok'])
            self.assertTrue(skipped_summary['browser_skipped'])

            def fake_run_skipped(args, *, env, timeout=180, check=True):
                if 'check' in args:
                    return FakeResult(0, json.dumps({'ok': True, 'browserSkipped': True}))
                return FakeResult(0, '{"ok":true}')

            with patch.object(hb, 'find_cli', return_value=str(cli)), \
                 patch.object(hb, '_cli_command', return_value=['node', str(cli)]), \
                 patch.object(hb, '_subprocess_env', return_value={}), \
                 patch.object(hb, '_run_hf', side_effect=fake_run_skipped), \
                 patch.object(hb.runtime_paths, 'discover_hyperframes_gsap', return_value=None), \
                 patch.object(hb.runtime_paths, 'discover_cjk_font_file', return_value=None):
                with self.assertRaisesRegex(RuntimeError, 'browserSkipped=true'):
                    hb.build_overlay(
                        {'name': 's', 'duration': 1.0, 'width': 320, 'height': 180, 'fps': 30,
                         'backend': 'hyperframes', 'html': html_body, 'check': True},
                        str(root / 'out_skip'), draft=False, render_video=False, use_cache=False,
                    )


if __name__ == '__main__':
    unittest.main()
