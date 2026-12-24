"""Offline unit tests for tiered openedit bootstrap installer and catalog safety."""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

from openedit_engine import api, software_detection as detection

SCRIPTS = Path(__file__).resolve().parents[1] / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import bootstrap_tools  # noqa: E402
import craft_activation  # noqa: E402
import upstream_guard  # noqa: E402


class _FakeHttpResponse:
    def __init__(self, data: bytes):
        self._buf = io.BytesIO(data)

    def read(self, n=-1):
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class BootstrapTests(unittest.TestCase):
    def test_cli_help_prints_default_windows_paths(self):
        result = subprocess.run(
            [sys.executable, '-I', '-m', 'openedit_engine', 'bootstrap', '--help'],
            capture_output=True, text=True, check=True,
        )
        for folder in ('OpenEditTools', 'OpenEditEngine'):
            self.assertIn('%LOCALAPPDATA%\\' + folder, result.stdout)

    def test_craft_download_uses_the_workbench_pins(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for app in ('filmcraft', 'effectcraft'):
                entry = bootstrap_tools.CATALOG_BY_ID[app]
                pinned = entry['version']
                wrong = root / f'{app}-99.9.9'
                wrong.mkdir()
                (wrong / f'{app}-cli{detection._exe_suffix()}').touch()
                self.assertFalse(bootstrap_tools.detect_component(entry, root, root)[0])
                with patch.object(bootstrap_tools.sys, 'platform', 'win32'), \
                        patch.object(bootstrap_tools.platform, 'machine', return_value='AMD64'), \
                        patch.object(upstream_guard, '_download_verified_zip', side_effect=RuntimeError('end of fixture')) as fetch:
                    with self.assertRaisesRegex(RuntimeError, 'end of fixture'):
                        bootstrap_tools._install_craft_release(entry, root)
                url, _, digest, repo = fetch.call_args.args
                self.assertEqual(url, f'https://github.com/{repo}/releases/download/v{pinned}/{app}-{pinned}-windows-x64-portable.zip')
                self.assertEqual(digest, entry['portable_sha256']['x64'])

    def test_linux_craft_archive_and_safe_tar_extract(self):
        entry = {
            'app_id': 'filmcraft',
            'version': '0.21.1',
            'portable_sha256': {'linux-x64': 'deadbeef' * 8},
        }
        with patch.object(bootstrap_tools.sys, 'platform', 'linux'), \
                patch.object(bootstrap_tools.platform, 'machine', return_value='x86_64'):
            fname, digest = bootstrap_tools._craft_archive(entry)
        self.assertEqual(fname, 'filmcraft-0.21.1-linux-x86_64.tar.gz')
        self.assertEqual(digest, 'deadbeef' * 8)

        for app in ('filmcraft', 'effectcraft'):
            real_entry = bootstrap_tools.CATALOG_BY_ID[app]
            pinned = real_entry['version']
            for machine_val, expected_arch, sha_key in (
                ('x86_64', 'x86_64', 'linux-x64'),
                ('aarch64', 'aarch64', 'linux-arm64'),
            ):
                with patch.object(bootstrap_tools.sys, 'platform', 'linux'), \
                        patch.object(bootstrap_tools.platform, 'machine', return_value=machine_val):
                    real_fname, real_digest = bootstrap_tools._craft_archive(real_entry)
                self.assertEqual(real_fname, f'{app}-{pinned}-linux-{expected_arch}.tar.gz')
                self.assertEqual(real_digest, real_entry['portable_sha256'][sha_key])
                self.assertEqual(len(real_digest), 64)

        with tempfile.TemporaryDirectory(prefix='openedit-tar-test-') as tmp:
            root = Path(tmp)
            good_tar = root / 'good.tar.gz'
            with tarfile.open(good_tar, 'w:gz') as tf:
                info = tarfile.TarInfo('portable/filmcraft-cli')
                data = b'good-tar'
                info.size = len(data)
                info.mode = 0o755
                tf.addfile(info, io.BytesIO(data))
            good_out = root / 'good-out'
            bootstrap_tools._extract_craft_archive(good_tar, good_out)
            self.assertEqual((good_out / 'portable' / 'filmcraft-cli').read_bytes(), b'good-tar')

            evil_tar = root / 'evil.tar.gz'
            with tarfile.open(evil_tar, 'w:gz') as tf:
                info = tarfile.TarInfo('../escape.txt')
                data = b'bad'
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
            with self.assertRaises(RuntimeError):
                bootstrap_tools._extract_craft_archive(evil_tar, root / 'out')

    def test_catalog_integrity_and_no_personal_paths(self):
        ids = [entry['id'] for entry in bootstrap_tools.CATALOG]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 20)
        for entry in bootstrap_tools.CATALOG:
            self.assertIn(entry['tier'], bootstrap_tools.TIERS)
            self.assertTrue(entry['license'].strip(), entry['id'])
            serialized = json.dumps(entry, ensure_ascii=False)
            self.assertNotRegex(serialized, r'(?i)[a-z]:[/\\]+users[/\\]+')

    def test_dry_run_empty_and_prepopulated_temp_dirs(self):
        with tempfile.TemporaryDirectory(prefix='openedit-boot-test-') as tmp:
            root = Path(tmp)
            tools_dir = root / 'tools'
            engine_dir = root / 'engine'
            with patch.object(bootstrap_tools, '_system_ffmpeg_status', return_value={}):
                core_rep = bootstrap_tools.run_bootstrap(
                    tier='core', tools_dir=tools_dir, engine_dir=engine_dir, dry_run=True,
                )
            self.assertEqual(core_rep['status'], 'passed')
            self.assertEqual([c['id'] for c in core_rep['components']], ['filmcraft', 'effectcraft', 'ffmpeg'])
            self.assertEqual(core_rep['summary']['planned'], 3)
            self.assertFalse(tools_dir.exists())

            full_rep = bootstrap_tools.run_bootstrap(
                tier='gpu-heavy', tools_dir=tools_dir, engine_dir=engine_dir, dry_run=True,
            )
            self.assertEqual(full_rep['status'], 'passed')
            self.assertEqual(len(full_rep['components']), len(bootstrap_tools.CATALOG))

            # Pre-populate a small subset inside isolated temp dirs
            (tools_dir / 'models' / 'vad').mkdir(parents=True, exist_ok=True)
            (tools_dir / 'models' / 'vad' / 'silero_vad.onnx').write_bytes(b'vad-fixture')
            opt_init = engine_dir / 'optional' / 'pyscenedetect-0.7.4' / 'scenedetect' / '__init__.py'
            opt_init.parent.mkdir(parents=True, exist_ok=True)
            opt_init.write_text('# fixture', encoding='utf-8')
            sub_rep = bootstrap_tools.run_bootstrap(
                only=['vad', 'pyscenedetect'], tools_dir=tools_dir, engine_dir=engine_dir, dry_run=True,
            )
            self.assertEqual(sub_rep['summary']['already_installed'], 2)
            self.assertEqual(sub_rep['summary']['planned'], 0)

    def test_system_ffmpeg_auto_install_skipped_on_dry_run_and_handles_both_outcomes(self):
        with tempfile.TemporaryDirectory(prefix='openedit-ffmpeg-auto-') as tmp:
            root = Path(tmp)
            tools_dir = root / 'tools'
            engine_dir = root / 'engine'
            with patch.object(bootstrap_tools, '_system_ffmpeg_status', return_value={}), \
                    patch.object(bootstrap_tools, '_try_install_system_ffmpeg') as mock_try:
                dry = bootstrap_tools.run_bootstrap(
                    only=['ffmpeg'], tools_dir=tools_dir, engine_dir=engine_dir, dry_run=True,
                )
            mock_try.assert_not_called()
            self.assertEqual(dry['components'][0]['status'], 'planned')

            with patch.object(bootstrap_tools, '_system_ffmpeg_status', return_value={}), \
                    patch.object(bootstrap_tools, '_try_install_system_ffmpeg', return_value={'ffmpeg': 'C:/ffmpeg.exe', 'ffprobe': 'C:/ffprobe.exe'}) as mock_try_ok:
                ok_rep = bootstrap_tools.run_bootstrap(
                    only=['ffmpeg'], tools_dir=tools_dir, engine_dir=engine_dir, dry_run=False,
                )
            mock_try_ok.assert_called_once()
            self.assertEqual(ok_rep['status'], 'passed')
            self.assertEqual(ok_rep['summary']['installed'], 1)
            self.assertEqual(ok_rep['components'][0]['status'], 'installed')

            with patch.object(bootstrap_tools, '_system_ffmpeg_status', return_value={}), \
                    patch.object(bootstrap_tools, '_try_install_system_ffmpeg', return_value=None) as mock_try_miss:
                skip_rep = bootstrap_tools.run_bootstrap(
                    only=['ffmpeg'], tools_dir=tools_dir, engine_dir=engine_dir, dry_run=False,
                )
            mock_try_miss.assert_called_once()
            self.assertEqual(skip_rep['status'], 'passed')
            self.assertEqual(skip_rep['summary']['skipped'], 1)
            self.assertEqual(skip_rep['components'][0]['status'], 'skipped')
            self.assertTrue(skip_rep['manual_hints'])

    def test_download_file_sha256_verify_and_atomic_cleanup(self):
        payload = b'openedit-bootstrap-verified-bytes'
        good_sha = hashlib.sha256(payload).hexdigest()
        bad_sha = '0' * 64
        with tempfile.TemporaryDirectory(prefix='openedit-dl-test-') as tmp:
            dest = Path(tmp) / 'nested' / 'model.onnx'
            with patch('urllib.request.urlopen', return_value=_FakeHttpResponse(payload)):
                info = bootstrap_tools.download_file('https://example.invalid/model.onnx', dest, expected_sha256=good_sha)
            self.assertEqual(info['sha256'], good_sha)
            self.assertEqual(dest.read_bytes(), payload)
            self.assertFalse(dest.with_name('model.onnx.part').exists())

            bad_dest = Path(tmp) / 'nested' / 'corrupt.onnx'
            with patch('urllib.request.urlopen', return_value=_FakeHttpResponse(payload)):
                with self.assertRaisesRegex(RuntimeError, 'SHA-256 mismatch'):
                    bootstrap_tools.download_file('https://example.invalid/bad.onnx', bad_dest, expected_sha256=bad_sha)
            self.assertFalse(bad_dest.exists())
            self.assertFalse(bad_dest.with_name('corrupt.onnx.part').exists())

    def test_zip_slip_rejected_by_safe_extract(self):
        with tempfile.TemporaryDirectory(prefix='openedit-zip-test-') as tmp:
            root = Path(tmp)
            zpath = root / 'evil.zip'
            with zipfile.ZipFile(zpath, 'w') as zf:
                zf.writestr('../escape.txt', 'bad')
            with self.assertRaises(RuntimeError):
                upstream_guard._safe_extract_zip(zpath, root / 'out')

    def test_only_selection_unknown_rejection_and_api_schema(self):
        with self.assertRaisesRegex(ValueError, 'Unknown component'):
            bootstrap_tools.select_components(only=['no-such-model'])
        chosen = bootstrap_tools.select_components(only=['vad', 'flow'])
        self.assertEqual([c['id'] for c in chosen], ['vad', 'flow'])

        tokens = api.arguments_from_params('bootstrap', {
            'tier': 'ai',
            'only': ['vad', 'flow'],
            'hf_endpoint': 'https://hf-mirror.com',
            'dry_run': True,
        })
        self.assertIn('--tier', tokens)
        self.assertIn('--dry-run', tokens)
        self.assertIn('https://hf-mirror.com', tokens)
        cmd = api.command_for('bootstrap', tokens)
        self.assertEqual(Path(cmd[1]).name, 'bootstrap_tools.py')


class CraftReleaseInstallTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='openedit-craft-install-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.tools = self.root / 'custom-tools'
        self.state_path = self.tools / 'upstream-state.json'
        self.apps = ('filmcraft', 'effectcraft')
        self.old_versions = dict(zip(self.apps, ('0.20.1', '0.24.1')))
        self.payloads = {}
        self.downloads = []
        self.fail_app = None
        overrides = {f'OPENEDIT_{app.upper()}_{suffix}': '' for app in self.apps for suffix in ('CLI', 'ROOT')}
        self.enterContext(patch.dict(os.environ, {
            **overrides, 'LOCALAPPDATA': str(self.root), 'OPENEDIT_CRAFT_TOOLS_DIR': str(self.tools),
        }))
        self.enterContext(patch.object(bootstrap_tools.platform, 'machine', return_value='AMD64'))
        self.enterContext(patch.object(bootstrap_tools, '_system_ffmpeg_status', return_value={
            'ffmpeg': 'fake-ffmpeg', 'ffprobe': 'fake-ffprobe',
        }))
        sha_key = (
            'linux-x64' if sys.platform.startswith('linux')
            else ('macos-universal' if sys.platform == 'darwin' else 'x64')
        )
        for app in self.apps:
            entry = bootstrap_tools.CATALOG_BY_ID[app]
            buffer = io.BytesIO()
            cli_payload = f'release-{app}'.encode()
            if sys.platform.startswith('linux'):
                with tarfile.open(fileobj=buffer, mode='w:gz') as tf:
                    info = tarfile.TarInfo(f'portable/{self.cli_name(app)}')
                    info.size = len(cli_payload)
                    info.mode = 0o755
                    tf.addfile(info, io.BytesIO(cli_payload))
            else:
                with zipfile.ZipFile(buffer, 'w') as zf:
                    zf.writestr(f'portable/{self.cli_name(app)}', cli_payload)
            self.payloads[app] = buffer.getvalue()
            self.enterContext(patch.dict(entry['portable_sha256'], {
                sha_key: hashlib.sha256(self.payloads[app]).hexdigest(),
            }))
        self.enterContext(patch('urllib.request.urlopen', side_effect=self.fetch))

    @staticmethod
    def cli_name(app):
        return f'{app}-cli{detection._exe_suffix()}'

    def fetch(self, request, **_kwargs):
        app = Path(request.full_url).name.split('-')[0]
        self.downloads.append(app)
        if app == self.fail_app:
            raise OSError(f'{app} fixture download failed')
        return _FakeHttpResponse(self.payloads[app])

    def make_cli(self, app, version):
        cli = self.tools / f'{app}-{version}' / self.cli_name(app)
        cli.parent.mkdir(parents=True, exist_ok=True)
        cli.write_bytes(f'legacy-{app}-{version}'.encode())
        return cli

    def install(self, **kwargs):
        return bootstrap_tools.run_bootstrap(tier='core', tools_dir=self.tools, engine_dir=self.root / 'engine', **kwargs)

    def active(self, path_cli=None):
        with patch.object(detection.shutil, 'which', return_value=str(path_cli) if path_cli else None):
            return {app: detection.find_craft_cli(app) for app in self.apps}

    def seed_old_pair(self, *, pinned):
        old = {app: self.make_cli(app, version) for app, version in self.old_versions.items()}
        state = {'schema_version': 1, 'audit': 'preserved'}
        if pinned:
            state['active_pair'] = {app: p.relative_to(self.tools).as_posix() for app, p in old.items()}
        self.state_path.write_text(json.dumps(state), encoding='utf-8')
        return old, state

    def test_old_pin_and_path_yield_to_release_but_explicit_overrides_win(self):
        old, old_state = self.seed_old_pair(pinned=True)
        stray = self.make_cli('filmcraft', '99.9.9')
        collision = self.make_cli('effectcraft', bootstrap_tools.CATALOG_BY_ID['effectcraft']['version'])
        collision_bytes = collision.read_bytes()
        report = self.install()
        self.assertEqual(report['status'], 'passed')
        self.assertEqual(self.active(stray), report['craft_pair'])
        with patch.object(detection.shutil, 'which', return_value=str(stray)), \
                patch.object(detection, '_tool_path', return_value=None):
            detected = detection.detect_backends()
        self.assertEqual({app: detected[app]['path'] for app in self.apps}, report['craft_pair'])
        self.assertTrue(all(detected[app]['version_status'] in ('verified', 'verified_runtime') for app in self.apps))
        state = json.loads(self.state_path.read_text(encoding='utf-8'))
        self.assertEqual(state['previous_pair'], old_state['active_pair'])
        self.assertEqual(state['audit'], 'preserved')
        self.assertEqual(collision.read_bytes(), collision_bytes)
        for app, path in report['craft_pair'].items():
            self.assertEqual(Path(path).read_bytes(), f'release-{app}'.encode())
            self.assertEqual(state['verified_versions'][app]['version'], bootstrap_tools.CATALOG_BY_ID[app]['version'])
        with patch.dict(os.environ, {'OPENEDIT_FILMCRAFT_CLI': str(stray),
                                     'OPENEDIT_EFFECTCRAFT_ROOT': str(old['effectcraft'].parent)}):
            self.assertEqual(self.active(), {'filmcraft': str(stray), 'effectcraft': str(old['effectcraft'])})
        craft_activation.rollback(self.tools, self.state_path)
        self.assertEqual(self.active(stray), {app: str(path) for app, path in old.items()})

    def test_second_download_failure_keeps_legacy_pair_and_retry_reuses_first(self):
        old, _ = self.seed_old_pair(pinned=False)
        before = self.state_path.read_bytes()
        self.fail_app = 'effectcraft'
        install_engine = Mock()
        report = self.install(_before_switch=install_engine)
        self.assertEqual(report['status'], 'failed')
        install_engine.assert_not_called()
        self.assertIsNone(report['craft_pair'])
        self.assertEqual(self.state_path.read_bytes(), before)
        self.assertEqual(self.active(), {app: str(path) for app, path in old.items()})
        self.fail_app = None
        retry = self.install()
        self.assertEqual(retry['status'], 'passed')
        self.assertEqual(self.downloads, ['filmcraft', 'effectcraft', 'effectcraft'])
        self.assertEqual(self.active(), retry['craft_pair'])

    def test_engine_install_failure_leaves_old_pair_and_cached_retry(self):
        old, _ = self.seed_old_pair(pinned=True)
        before = self.state_path.read_bytes()

        def fail_engine_install():
            self.assertEqual(self.active(), {app: str(path) for app, path in old.items()})
            raise RuntimeError('fixture engine install failed')

        with self.assertRaisesRegex(RuntimeError, 'fixture engine install failed'):
            self.install(_before_switch=fail_engine_install)
        self.assertEqual(self.state_path.read_bytes(), before)
        install_engine = Mock()
        self.assertEqual(self.install(_before_switch=install_engine)['status'], 'passed')
        install_engine.assert_called_once_with()
        self.assertEqual(self.downloads, list(self.apps))

    def test_bootstrap_refuses_to_race_another_craft_activation(self):
        with bootstrap_tools.runtime_common.file_lock(self.tools / '.upstream-upgrade.lock'):
            with self.assertRaisesRegex(ValueError, 'Another OpenEdit Craft upgrade'):
                self.install()
        self.assertFalse(self.state_path.exists())
        self.assertEqual(self.downloads, [])

    def test_single_component_and_failed_state_write_do_not_publish_a_pair(self):
        self.assertEqual(self.install(only=['filmcraft'])['status'], 'passed')
        self.assertFalse(self.state_path.exists())
        with patch.object(detection.shutil, 'which', return_value=None):
            with self.assertRaisesRegex(ValueError, 'filmcraft-cli not found'):
                detection.find_craft_cli('filmcraft')
        write = bootstrap_tools.runtime_common.write_json_atomic

        def fail_state_write(path, payload):
            if path == self.state_path:
                raise PermissionError('fixture state write failed')
            return write(path, payload)

        with patch.object(bootstrap_tools.runtime_common, 'write_json_atomic', side_effect=fail_state_write):
            with self.assertRaisesRegex(PermissionError, 'fixture state write failed'):
                self.install()
        self.assertFalse(self.state_path.exists())
        self.assertEqual(self.install()['status'], 'passed')
        self.assertEqual(self.downloads, list(self.apps))

    def test_force_and_repeat_keep_existing_rollback(self):
        old, _ = self.seed_old_pair(pinned=True)
        first = self.install()['craft_pair']
        self.fail_app = 'effectcraft'
        before = self.state_path.read_bytes()
        self.assertEqual(self.install(force=True)['status'], 'failed')
        self.assertEqual(self.state_path.read_bytes(), before)
        self.assertEqual(self.active(), first)
        self.fail_app = None
        forced = self.install(force=True)['craft_pair']
        self.assertNotEqual(first, forced)
        self.assertTrue(all(Path(path).is_file() for path in first.values()))
        after = self.state_path.read_bytes()
        self.assertEqual(self.install()['craft_pair'], forced)
        self.assertEqual(self.state_path.read_bytes(), after)
        craft_activation.rollback(self.tools, self.state_path)
        self.assertEqual(self.active(), {app: str(path) for app, path in old.items()})

    def test_verified_active_pair_is_reused_without_redownload_or_downgrade(self):
        fc_cli = self.make_cli('filmcraft', '0.21.2')
        ec_cli = self.make_cli('effectcraft', '0.27.0')
        _, ec_zip_sha = bootstrap_tools._craft_archive(bootstrap_tools.CATALOG_BY_ID['effectcraft'])
        seed_state = {
            'schema_version': 1,
            'active_pair': {
                'filmcraft': fc_cli.relative_to(self.tools).as_posix(),
                'effectcraft': ec_cli.relative_to(self.tools).as_posix(),
            },
            'verified_versions': {
                'filmcraft': {
                    'version': '0.21.2',
                    'tag': 'v0.21.2',
                    'zip_sha256': 'a' * 64,
                    'cli_sha256': bootstrap_tools.file_hash.sha256(fc_cli),
                },
                'effectcraft': {
                    'version': '0.27.0',
                    'tag': 'v0.27.0',
                    'zip_sha256': ec_zip_sha,
                    'cli_sha256': bootstrap_tools.file_hash.sha256(ec_cli),
                },
            },
        }
        self.state_path.write_text(json.dumps(seed_state), encoding='utf-8')
        before_bytes = self.state_path.read_bytes()

        reused = self.install()
        self.assertEqual(reused['status'], 'passed')
        self.assertEqual(reused['summary']['already_installed'], 3)
        self.assertEqual(self.downloads, [])
        self.assertEqual(self.state_path.read_bytes(), before_bytes)
        by_id = {item['id']: item for item in reused['components']}
        self.assertEqual(by_id['filmcraft']['version'], '0.21.2')
        self.assertEqual(by_id['effectcraft']['version'], '0.27.0')
        self.assertEqual(reused['craft_pair'], {'filmcraft': str(fc_cli), 'effectcraft': str(ec_cli)})

        # Tampering only effectcraft triggers redownload of effectcraft while preserving filmcraft 0.21.2
        ec_cli.write_bytes(b'corrupted-effectcraft-binary')
        repaired = self.install()
        self.assertEqual(repaired['status'], 'passed')
        self.assertEqual(self.downloads, ['effectcraft'])
        after_state = json.loads(self.state_path.read_text(encoding='utf-8'))
        self.assertEqual(after_state['active_pair']['filmcraft'], fc_cli.relative_to(self.tools).as_posix())
        self.assertEqual(after_state['verified_versions']['filmcraft']['version'], '0.21.2')
        self.assertNotEqual(after_state['active_pair']['effectcraft'], ec_cli.relative_to(self.tools).as_posix())

        # Explicit force=True still downloads a fresh release pair
        self.downloads.clear()
        forced = self.install(force=True)
        self.assertEqual(forced['status'], 'passed')
        self.assertEqual(self.downloads, ['filmcraft', 'effectcraft'])

    def test_macos_craft_archive_rife_url_and_torch_index(self):
        with patch.object(bootstrap_tools.sys, 'platform', 'darwin'):
            for app in ('filmcraft', 'effectcraft'):
                entry = bootstrap_tools.CATALOG_BY_ID[app]
                filename, digest = bootstrap_tools._craft_archive(entry)
                self.assertEqual(filename, f"{app}-cli-{entry['version']}-macos-universal.zip")
                self.assertEqual(digest, entry['portable_sha256']['macos-universal'])
                self.assertEqual(len(digest), 64)
            rife_url = bootstrap_tools._zip_bundle_url(bootstrap_tools.CATALOG_BY_ID['rife'])
            self.assertTrue(rife_url.endswith('-macos.zip'))
            self.assertEqual(bootstrap_tools._default_torch_index_url(), '')

            assets = [
                {'name': 'filmcraft-0.21.0-windows-x64-portable.zip'},
                {'name': 'filmcraft-cli-0.21.0-macos-universal.zip'},
                {'name': 'SHA256SUMS.txt'},
            ]
            with patch.object(upstream_guard.sys, 'platform', 'darwin'):
                asset, sums = upstream_guard._select_portable_asset('filmcraft', '0.21.0', assets)
            self.assertEqual(asset['name'], 'filmcraft-cli-0.21.0-macos-universal.zip')
            self.assertEqual(sums['name'], 'SHA256SUMS.txt')

    def test_jobs_and_omni_config_guard_wintypes_and_mono_font(self):
        root = Path(__file__).resolve().parents[1]
        for rel in ('src/openedit_engine/jobs.py', 'src/openedit_engine/runtime/scripts/omni_config.py'):
            text = (root / rel).read_text(encoding='utf-8')
            self.assertNotIn('from ctypes import wintypes', text)
        import runtime_paths
        mono = runtime_paths.discover_mono_font_file()
        self.assertTrue(mono is None or Path(mono).is_file())

    def test_acestep_deepfilternet_and_blender_skills_detection_and_urls(self):
        with tempfile.TemporaryDirectory(prefix='openedit-parity-test-') as tmp:
            root = Path(tmp)
            tools = root / 'tools'
            engine = root / 'engine'
            ace_entry = bootstrap_tools.CATALOG_BY_ID['acestep']
            df_entry = bootstrap_tools.CATALOG_BY_ID['deepfilternet']
            bs_entry = bootstrap_tools.CATALOG_BY_ID['blender_skills']

            self.assertEqual([c['id'] for c in bootstrap_tools.select_components(only=['acestep'])], ['acestep'])
            self.assertFalse(bootstrap_tools.detect_component(ace_entry, tools, engine)[0])

            # Partial checkpoints + venv should still report incomplete
            py_rel = 'Scripts/python.exe' if os.name == 'nt' else 'bin/python'
            py_path = tools / ace_entry['venv_rel'] / py_rel
            py_path.parent.mkdir(parents=True, exist_ok=True)
            py_path.write_text('py', encoding='utf-8')
            ckpt = tools / ace_entry['checkpoints_rel']
            (ckpt / 'acestep-v15-turbo').mkdir(parents=True, exist_ok=True)
            (ckpt / 'vae').mkdir(parents=True, exist_ok=True)
            self.assertFalse(bootstrap_tools.detect_component(ace_entry, tools, engine)[0])

            # All 3 checkpoint dirs + venv present -> detected
            (ckpt / 'Qwen3-Embedding-0.6B').mkdir(parents=True, exist_ok=True)
            ok_ace, found_ace = bootstrap_tools.detect_component(ace_entry, tools, engine)
            self.assertTrue(ok_ace)
            self.assertEqual(Path(found_ace), py_path.resolve())

            # blender_skills detection
            self.assertFalse(bootstrap_tools.detect_component(bs_entry, tools, engine)[0])
            bs_dir = tools / bs_entry['target_dir']
            bs_dir.mkdir(parents=True, exist_ok=True)
            (bs_dir / 'README.md').write_text('# skills', encoding='utf-8')
            self.assertTrue(bootstrap_tools.detect_component(bs_entry, tools, engine)[0])

            # deepfilternet platform URL resolution + detection
            with patch.object(bootstrap_tools.sys, 'platform', 'win32'):
                self.assertEqual(bootstrap_tools._platform_binary_url(df_entry), bootstrap_tools._DEEPFILTER_WIN_URL)
            with patch.object(bootstrap_tools.sys, 'platform', 'darwin'), \
                    patch.object(bootstrap_tools.platform, 'machine', return_value='arm64'):
                self.assertEqual(bootstrap_tools._platform_binary_url(df_entry), bootstrap_tools._DEEPFILTER_MACOS_ARM64_URL)
            with patch.object(bootstrap_tools.sys, 'platform', 'darwin'), \
                    patch.object(bootstrap_tools.platform, 'machine', return_value='x86_64'):
                self.assertEqual(bootstrap_tools._platform_binary_url(df_entry), bootstrap_tools._DEEPFILTER_MACOS_X64_URL)
            with patch.object(bootstrap_tools.sys, 'platform', 'linux'):
                self.assertEqual(bootstrap_tools._platform_binary_url(df_entry), bootstrap_tools._DEEPFILTER_LINUX_URL)

            df_bin = tools / df_entry['target_rel']
            df_bin.parent.mkdir(parents=True, exist_ok=True)
            df_bin.write_bytes(b'df-bin')
            self.assertTrue(bootstrap_tools.detect_component(df_entry, tools, engine)[0])

    def test_download_file_emits_progress_with_content_length(self):
        class _ProgressResp(_FakeHttpResponse):
            def __init__(self, data: bytes):
                super().__init__(data)
                self.headers = {'Content-Length': str(len(data))}

        payload = b'a' * (300 * 1024)
        stderr_buf = io.StringIO()
        ticks = iter([0.0, 2.0, 4.0, 6.0])
        with tempfile.TemporaryDirectory(prefix='openedit-dl-prog-') as tmp:
            dest = Path(tmp) / 'model.bin'
            with patch('urllib.request.urlopen', return_value=_ProgressResp(payload)), \
                    patch.object(bootstrap_tools.time, 'monotonic', side_effect=lambda: next(ticks, 8.0)), \
                    patch.object(bootstrap_tools.sys, 'stderr', stderr_buf):
                info = bootstrap_tools.download_file(
                    'https://example.invalid/model.bin',
                    dest,
                    progress_label='SigLIP 2 SO400M',
                )
        self.assertEqual(info['bytes'], len(payload))
        out = stderr_buf.getvalue()
        self.assertIn('[OpenEdit:progress] SigLIP 2 SO400M', out)
        self.assertIn('MB/s', out)
        self.assertIn('%', out)

    def test_pinned_hyperframes_and_blender_skills_installers(self):
        hf_entry = bootstrap_tools.CATALOG_BY_ID['hyperframes']
        self.assertEqual(hf_entry['packages'], ('hyperframes@0.10.67', 'gsap@3.15.1'))

        bs_entry = bootstrap_tools.CATALOG_BY_ID['blender_skills']
        self.assertEqual(bs_entry.get('git_tag'), 'v2.1.2')
        self.assertEqual(bs_entry.get('pinned_revision'), '04fbfe6f4e93a9c9df623144e4ba64e43645a58b')

        with tempfile.TemporaryDirectory(prefix='openedit-pin-inst-') as tmp:
            tools = Path(tmp) / 'tools'
            tools.mkdir(parents=True)

            with patch('shutil.which', return_value='npm'), patch('subprocess.run') as mock_npm:
                res = bootstrap_tools._install_npm_hyperframes(hf_entry, tools)
            self.assertEqual(res['action'], 'installed')
            npm_cmd = mock_npm.call_args.args[0]
            self.assertIn('--save-exact', npm_cmd)
            self.assertEqual(npm_cmd[-2:], ['hyperframes@0.10.67', 'gsap@3.15.1'])

            # Pinned git clone verifies exact SHA before replacing an existing dir
            existing = tools / 'blender-skills'
            existing.mkdir(parents=True)
            (existing / 'keep.txt').write_text('old-baseline', encoding='utf-8')

            def _fake_git_bad(cmd, **_kwargs):
                if 'clone' in cmd:
                    stage = Path(cmd[-1])
                    stage.mkdir(parents=True, exist_ok=True)
                    (stage / 'README.md').write_text('new', encoding='utf-8')
                    return subprocess.CompletedProcess(cmd, 0, '', '')
                if 'rev-parse' in cmd:
                    return subprocess.CompletedProcess(cmd, 0, 'deadbeef' * 5 + '\n', '')
                raise AssertionError(cmd)

            with patch('shutil.which', return_value='git'), \
                    patch('subprocess.run', side_effect=_fake_git_bad):
                with self.assertRaisesRegex(RuntimeError, 'Git revision mismatch'):
                    bootstrap_tools._install_git_clone(bs_entry, tools)
            self.assertEqual((existing / 'keep.txt').read_text(encoding='utf-8'), 'old-baseline')

            clone_cmds = []

            def _fake_git_ok(cmd, **_kwargs):
                clone_cmds.append(list(cmd))
                if 'clone' in cmd:
                    stage = Path(cmd[-1])
                    stage.mkdir(parents=True, exist_ok=True)
                    (stage / 'README.md').write_text('v2.1.2', encoding='utf-8')
                    return subprocess.CompletedProcess(cmd, 0, '', '')
                if 'rev-parse' in cmd:
                    return subprocess.CompletedProcess(cmd, 0, bs_entry['pinned_revision'] + '\n', '')
                raise AssertionError(cmd)

            with patch('shutil.which', return_value='git'), \
                    patch('subprocess.run', side_effect=_fake_git_ok):
                ok_res = bootstrap_tools._install_git_clone(bs_entry, tools)
            self.assertEqual(ok_res['action'], 'installed')
            self.assertEqual((existing / 'README.md').read_text(encoding='utf-8'), 'v2.1.2')
            self.assertFalse((existing / 'keep.txt').exists())
            self.assertIn('--branch', clone_cmds[0])
            self.assertIn('v2.1.2', clone_cmds[0])

            # Unpinned git_clone entries keep default branch clone behavior
            unpinned = bootstrap_tools.CATALOG_BY_ID['matanyone2_vendor']
            with patch('shutil.which', return_value='git'), patch('subprocess.run') as mock_unpinned:
                bootstrap_tools._install_git_clone(unpinned, tools)
            unpinned_cmd = mock_unpinned.call_args.args[0]
            self.assertNotIn('--branch', unpinned_cmd)
            self.assertEqual(unpinned_cmd[:4], ['git', 'clone', '--depth', '1'])


if __name__ == '__main__':
    unittest.main()
