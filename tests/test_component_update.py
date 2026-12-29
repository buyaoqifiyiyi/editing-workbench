"""Offline isolated tests for OpenEdit 1.7.2 linked component updates and rollback safety."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
for p in (str(ROOT / 'src'), str(SCRIPTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

import bootstrap_tools  # noqa: E402
import component_update as cu  # noqa: E402
import extensions  # noqa: E402
import openedit_engine  # noqa: E402
import runtime_common  # noqa: E402


def _make_fake_dist_info(site_dir, name, version):
    d = Path(site_dir) / f'{name.replace("-", "_")}-{version}.dist-info'
    d.mkdir(parents=True, exist_ok=True)
    (d / 'METADATA').write_text(f'Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n', encoding='utf-8')


def _git_env():
    env = os.environ.copy()
    env.update({
        'GIT_AUTHOR_NAME': 'Test',
        'GIT_AUTHOR_EMAIL': 'test@example.invalid',
        'GIT_COMMITTER_NAME': 'Test',
        'GIT_COMMITTER_EMAIL': 'test@example.invalid',
        'GIT_CONFIG_NOSYSTEM': '1',
        'GIT_CONFIG_GLOBAL': os.devnull,
    })
    return env


def _init_local_blender_skills_repo(tmp_root):
    """Create a local git repo mimicking EL4CTEO/blender-skills with v2.1.1 and v2.1.2 tags."""
    src_repo = Path(tmp_root) / 'el4cteo' / 'blender-skills'
    src_repo.mkdir(parents=True)
    env = _git_env()
    git = shutil.which('git')

    def _run(*args, cwd=src_repo):
        return subprocess.run([git, *args], cwd=str(cwd), env=env, capture_output=True, text=True, check=True)

    _run('init', '-b', 'main')
    (src_repo / 'package.json').write_text(json.dumps({'name': 'blender-skills', 'version': '2.1.1'}), encoding='utf-8')
    (src_repo / 'skills' / 'blender-core' / 'scripts').mkdir(parents=True)
    (src_repo / 'skills' / 'blender-lighting-lookdev' / 'scripts').mkdir(parents=True)
    (src_repo / 'skills' / 'blender-core' / 'SKILL.md').write_text('# v2.1.1\n', encoding='utf-8')
    (src_repo / 'skills' / 'blender-core' / 'scripts' / 'env_report.py').write_text('print("2.1.1")\n', encoding='utf-8')
    (src_repo / 'skills' / 'blender-lighting-lookdev' / 'scripts' / 'turntable.py').write_text('print("tt")\n', encoding='utf-8')
    _run('add', '.')
    _run('commit', '-m', 'Release 2.1.1')
    sha_old = _run('rev-parse', 'HEAD').stdout.strip()
    _run('tag', 'v2.1.1')

    (src_repo / 'package.json').write_text(json.dumps({'name': 'blender-skills', 'version': '2.1.2'}), encoding='utf-8')
    (src_repo / 'skills' / 'blender-core' / 'SKILL.md').write_text('# v2.1.2\n', encoding='utf-8')
    _run('add', '.')
    _run('commit', '-m', 'Release 2.1.2')
    sha_new = _run('rev-parse', 'HEAD').stdout.strip()
    _run('tag', 'v2.1.2')
    return src_repo, sha_old, sha_new


class ComponentUpdateTests(unittest.TestCase):
    def test_version_compare_and_receipt_sanitization(self):
        self.assertEqual(cu.compare_versions('0.10.46', '0.10.67'), -1)
        self.assertEqual(cu.compare_versions('0.10.67', '0.10.67'), 0)
        self.assertEqual(cu.compare_versions('0.10.68', '0.10.67'), 1)
        self.assertEqual(cu.compare_versions('0.6.4-test.5', '0.6.4-test.6'), -1)
        self.assertEqual(cu.compare_versions('0.6.4-test.6', '0.6.4'), -1)
        self.assertIsNone(cu.compare_versions('custom-dev', '1.0.0'))

        with tempfile.TemporaryDirectory(prefix='oe-cu-stale-') as tmp:
            eng = Path(tmp) / 'engine'
            eng.mkdir()
            old_ts = time.time() - 120.0
            runtime_common.write_json_atomic(cu.receipt_path(eng), {
                'schema_version': 1,
                'run_id': 'crashed-run',
                'workbench_version': openedit_engine.__version__,
                'status': 'running',
                'started_at': old_ts,
                'updated_at': old_ts,
                'items': [],
            })
            rec = cu.read_receipt(eng, current_version=openedit_engine.__version__)
            self.assertEqual(rec['status'], 'failed')
            self.assertIn('未正常结束', rec['message'])

    def test_managed_extension_template_preserves_secrets_and_libtv_omission(self):
        with tempfile.TemporaryDirectory(prefix='oe-cu-ext-') as tmp:
            plugs = Path(tmp) / 'plugins'
            plugs.mkdir()

            # 1. Managed gflow-workbench at older version 1.0.0 with user mcp_config & .magpie-library & custom file
            gflow_entry = extensions._extension_by_id('gflow')
            gdir = plugs / gflow_entry['plugin_dir']
            gdir.mkdir()
            (gdir / 'plugin.json').write_text(json.dumps({'name': 'gflow-workbench', 'version': '1.0.0'}), encoding='utf-8')
            (gdir / 'mcp_config.json').write_text(json.dumps({'token': 'keep-secret'}), encoding='utf-8')
            (gdir / '.magpie-library').mkdir()
            (gdir / '.magpie-library' / 'note.txt').write_text('do-not-touch', encoding='utf-8')
            (gdir / 'custom.txt').write_text('user-custom', encoding='utf-8')
            extensions._write_managed_marker(gdir, 'gflow', '1.0.0')

            res = cu._update_managed_extension_template(gflow_entry, plugs, 'run12345')
            self.assertEqual(res['status'], 'updated')
            self.assertEqual(res['from_version'], '1.0.0')
            self.assertEqual(res['to_version'], gflow_entry['version'])
            self.assertEqual(json.loads((gdir / 'plugin.json').read_text(encoding='utf-8'))['version'], gflow_entry['version'])
            self.assertEqual(json.loads((gdir / 'mcp_config.json').read_text(encoding='utf-8'))['token'], 'keep-secret')
            self.assertEqual((gdir / '.magpie-library' / 'note.txt').read_text(encoding='utf-8'), 'do-not-touch')
            self.assertEqual((gdir / 'custom.txt').read_text(encoding='utf-8'), 'user-custom')

            # Second run at same version -> skipped
            res_same = cu._update_managed_extension_template(gflow_entry, plugs, 'run12346')
            self.assertEqual(res_same['status'], 'skipped')

            # 2. Managed libtv-workbench intentionally lacking mcp_config.json (global reuse) must NOT recreate it
            libtv_entry = extensions._extension_by_id('libtv')
            ldir = plugs / libtv_entry['plugin_dir']
            ldir.mkdir()
            (ldir / 'plugin.json').write_text(json.dumps({'name': 'libtv-workbench', 'version': '0.9.0'}), encoding='utf-8')
            extensions._write_managed_marker(ldir, 'libtv', '0.9.0')
            res_libtv = cu._update_managed_extension_template(libtv_entry, plugs, 'run12347')
            self.assertEqual(res_libtv['status'], 'updated')
            self.assertFalse((ldir / 'mcp_config.json').exists())

            # 3. Unmanaged directory (no marker) -> skipped
            colab_entry = extensions._extension_by_id('colab')
            cdir = plugs / colab_entry['plugin_dir']
            cdir.mkdir()
            (cdir / 'plugin.json').write_text(json.dumps({'name': 'colab-workbench', 'version': '0.1.0'}), encoding='utf-8')
            res_unmanaged = cu._update_managed_extension_template(colab_entry, plugs, 'run12348')
            self.assertEqual(res_unmanaged['status'], 'skipped')
            self.assertEqual(json.loads((cdir / 'plugin.json').read_text(encoding='utf-8'))['version'], '0.1.0')

    def test_hyperframes_upgrade_skip_and_rollback_on_verify_failure(self):
        hf_entry = bootstrap_tools.CATALOG_BY_ID['hyperframes']
        target_hf = hf_entry['packages'][0].split('@')[-1]
        target_gsap = hf_entry['packages'][1].split('@')[-1]
        with tempfile.TemporaryDirectory(prefix='oe-cu-hf-') as tmp:
            tools = Path(tmp) / 'tools'
            hf = tools / 'hyperframes'

            def _seed_hf(hf_ver, gsap_ver):
                if hf.exists():
                    bootstrap_tools._rmtree_force(hf)
                (hf / 'node_modules' / 'hyperframes' / 'bin').mkdir(parents=True)
                (hf / 'node_modules' / 'gsap' / 'dist').mkdir(parents=True)
                (hf / 'node_modules' / 'hyperframes' / 'package.json').write_text(
                    json.dumps({'name': 'hyperframes', 'version': hf_ver}), encoding='utf-8',
                )
                (hf / 'node_modules' / 'gsap' / 'package.json').write_text(
                    json.dumps({'name': 'gsap', 'version': gsap_ver}), encoding='utf-8',
                )
                (hf / 'node_modules' / 'hyperframes' / 'bin' / 'hyperframes.mjs').write_text(f'// {hf_ver}\n', encoding='utf-8')
                (hf / 'node_modules' / 'gsap' / 'dist' / 'gsap.min.js').write_text('// gsap\n', encoding='utf-8')
                (hf / 'user-note.txt').write_text('keep-me', encoding='utf-8')

            def _fake_npm_install(_entry, stage_root, **_kwargs):
                dst = Path(stage_root) / 'hyperframes'
                (dst / 'node_modules' / 'hyperframes' / 'bin').mkdir(parents=True)
                (dst / 'node_modules' / 'gsap' / 'dist').mkdir(parents=True)
                (dst / 'node_modules' / 'hyperframes' / 'package.json').write_text(
                    json.dumps({'name': 'hyperframes', 'version': target_hf}), encoding='utf-8',
                )
                (dst / 'node_modules' / 'gsap' / 'package.json').write_text(
                    json.dumps({'name': 'gsap', 'version': target_gsap}), encoding='utf-8',
                )
                (dst / 'node_modules' / 'hyperframes' / 'bin' / 'hyperframes.mjs').write_text(f'// {target_hf}\n', encoding='utf-8')
                (dst / 'node_modules' / 'gsap' / 'dist' / 'gsap.min.js').write_text('// gsap\n', encoding='utf-8')
                return {'action': 'installed', 'path': str(dst)}

            # 1. Happy path upgrade + preserves user-note.txt
            _seed_hf('0.10.67', target_gsap)
            with patch.dict(os.environ, {'OPENEDIT_HYPERFRAMES_CLI': ''}), \
                    patch('shutil.which', return_value='node'), \
                    patch.object(bootstrap_tools, '_install_npm_hyperframes', side_effect=_fake_npm_install), \
                    patch.object(cu, '_extract_version_from_cli', return_value=target_hf):
                res = cu._update_hyperframes(tools, os.environ.copy(), 'runhf001')
            self.assertEqual(res['status'], 'updated')
            self.assertEqual((hf / 'user-note.txt').read_text(encoding='utf-8'), 'keep-me')
            self.assertEqual(json.loads((hf / 'node_modules/hyperframes/package.json').read_text(encoding='utf-8'))['version'], target_hf)

            # 2. Already up to date -> skipped
            with patch.dict(os.environ, {'OPENEDIT_HYPERFRAMES_CLI': ''}):
                res_same = cu._update_hyperframes(tools, os.environ.copy(), 'runhf002')
            self.assertEqual(res_same['status'], 'skipped')

            # 3. Post-swap verification failure -> rolled_back and old file hash intact
            _seed_hf('0.10.67', target_gsap)
            old_hash = hashlib.sha256((hf / 'node_modules/hyperframes/bin/hyperframes.mjs').read_bytes()).hexdigest()
            ver_calls = iter([target_hf, '0.0.0-broken'])  # stage verify passes, post-swap verify fails
            with patch.dict(os.environ, {'OPENEDIT_HYPERFRAMES_CLI': ''}), \
                    patch('shutil.which', return_value='node'), \
                    patch.object(bootstrap_tools, '_install_npm_hyperframes', side_effect=_fake_npm_install), \
                    patch.object(cu, '_extract_version_from_cli', side_effect=lambda *a, **kw: next(ver_calls)):
                res_rb = cu._update_hyperframes(tools, os.environ.copy(), 'runhf003')
            self.assertEqual(res_rb['status'], 'rolled_back')
            self.assertEqual(
                hashlib.sha256((hf / 'node_modules/hyperframes/bin/hyperframes.mjs').read_bytes()).hexdigest(),
                old_hash,
            )

            # 4. Pre-swap install failure -> failed, old dir untouched
            with patch.dict(os.environ, {'OPENEDIT_HYPERFRAMES_CLI': ''}), \
                    patch('shutil.which', return_value='node'), \
                    patch.object(bootstrap_tools, '_install_npm_hyperframes', side_effect=RuntimeError('network timeout')):
                res_fail = cu._update_hyperframes(tools, os.environ.copy(), 'runhf004')
            self.assertEqual(res_fail['status'], 'failed')
            self.assertEqual(
                hashlib.sha256((hf / 'node_modules/hyperframes/bin/hyperframes.mjs').read_bytes()).hexdigest(),
                old_hash,
            )

            # 5. External env override -> skipped
            with patch.dict(os.environ, {'OPENEDIT_HYPERFRAMES_CLI': str(hf / 'custom.mjs')}):
                res_env = cu._update_hyperframes(tools, os.environ.copy(), 'runhf005')
            self.assertEqual(res_env['status'], 'skipped')

    def test_blender_skills_local_repo_upgrade_dirty_skip_and_custom_commit_skip(self):
        if not shutil.which('git'):
            self.skipTest('git not available')
        with tempfile.TemporaryDirectory(prefix='oe-cu-bs-') as tmp:
            src_repo, sha_old, sha_new = _init_local_blender_skills_repo(tmp)
            tools = Path(tmp) / 'tools'
            tools.mkdir()
            dest = tools / 'blender-skills'
            git = shutil.which('git')
            env = _git_env()

            def _clone_old():
                if dest.exists():
                    bootstrap_tools._rmtree_force(dest)
                subprocess.run(
                    [git, 'clone', '--depth', '1', '--branch', 'v2.1.1', str(src_repo), str(dest)],
                    env=env, capture_output=True, text=True, check=True,
                )

            patched_entry = dict(
                bootstrap_tools.CATALOG_BY_ID['blender_skills'],
                repo_url=str(src_repo),
                git_tag='v2.1.2',
                pinned_revision=sha_new,
            )

            # 1. Dirty repo -> skipped, preserves untracked file
            _clone_old()
            (dest / 'my-custom.txt').write_text('keep', encoding='utf-8')
            with patch.dict(os.environ, {'OPENEDIT_BLENDER_SKILLS_DIR': ''}), \
                    patch.dict(bootstrap_tools.CATALOG_BY_ID, {'blender_skills': patched_entry}), \
                    patch.object(cu, '_KNOWN_OFFICIAL_BLENDER_SKILLS_SHAS', frozenset({sha_old, sha_new})):
                res_dirty = cu._update_blender_skills(tools, env, 'runbs001')
            self.assertEqual(res_dirty['status'], 'skipped')
            self.assertEqual((dest / 'my-custom.txt').read_text(encoding='utf-8'), 'keep')

            # 2. Unknown local custom commit -> skipped
            (dest / 'my-custom.txt').unlink()
            (dest / 'local.txt').write_text('fork', encoding='utf-8')
            subprocess.run([git, '-C', str(dest), 'add', 'local.txt'], env=env, check=True, capture_output=True)
            subprocess.run([git, '-C', str(dest), 'commit', '-m', 'custom'], env=env, check=True, capture_output=True)
            with patch.dict(os.environ, {'OPENEDIT_BLENDER_SKILLS_DIR': ''}), \
                    patch.dict(bootstrap_tools.CATALOG_BY_ID, {'blender_skills': patched_entry}), \
                    patch.object(cu, '_KNOWN_OFFICIAL_BLENDER_SKILLS_SHAS', frozenset({sha_old, sha_new})):
                res_custom = cu._update_blender_skills(tools, env, 'runbs002')
            self.assertEqual(res_custom['status'], 'skipped')
            self.assertTrue((dest / 'local.txt').is_file())

            # 3. Clean official v2.1.1 -> upgrades cleanly to v2.1.2 (exact sha_new)
            _clone_old()
            with patch.dict(os.environ, {'OPENEDIT_BLENDER_SKILLS_DIR': ''}), \
                    patch.dict(bootstrap_tools.CATALOG_BY_ID, {'blender_skills': patched_entry}), \
                    patch.object(cu, '_KNOWN_OFFICIAL_BLENDER_SKILLS_SHAS', frozenset({sha_old, sha_new})):
                res_ok = cu._update_blender_skills(tools, env, 'runbs003')
            self.assertEqual(res_ok['status'], 'updated')
            cur_sha = subprocess.run([git, '-C', str(dest), 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
            self.assertEqual(cur_sha, sha_new)
            bootstrap_tools._rmtree_force(dest)
            bootstrap_tools._rmtree_force(src_repo)

    def test_uv_tool_ownership_guard_upgrade_and_rollback(self):
        with tempfile.TemporaryDirectory(prefix='oe-cu-uv-') as tmp:
            root = Path(tmp)
            plugs = root / 'plugins'
            tools = root / 'tools'
            uv_tools = root / 'uv-tools'
            uv_bins = root / 'uv-bins'
            for d in (plugs, tools, uv_tools, uv_bins):
                d.mkdir(parents=True)

            entry = extensions._extension_by_id('gflow')
            pkg = entry['package']
            exe_name = 'gflow.exe' if os.name == 'nt' else 'gflow'
            third_party = uv_bins / ('other.exe' if os.name == 'nt' else 'other')
            third_party.write_text('third-party-keep', encoding='utf-8')

            def _seed_uv_gflow(ver):
                t_env = uv_tools / pkg
                if t_env.exists():
                    bootstrap_tools._rmtree_force(t_env)
                _make_fake_dist_info(t_env / 'Lib' / 'site-packages', pkg, ver)
                ep = uv_bins / exe_name
                ep.write_text(f'bin-{ver}', encoding='utf-8')
                ep_toml = str(ep).replace('\\', '\\\\')
                (t_env / 'uv-receipt.toml').write_text(
                    f'[tool]\nentrypoints = [{{ name = "gflow", install-path = "{ep_toml}", from = "{pkg}" }}]\n',
                    encoding='utf-8',
                )

            # 1. Unowned global uv tool (no managed plugin & no ownership record) -> skipped
            _seed_uv_gflow('0.119.0')
            with patch.dict(os.environ, {'OPENEDIT_GFLOW_CLI': ''}), \
                    patch('shutil.which', return_value='uv'), \
                    patch.object(cu, '_uv_tool_dirs', return_value=(uv_tools, uv_bins)):
                res_unowned = cu._update_uv_or_venv_tool(entry, plugs, tools, os.environ.copy(), 'runuv001')
            self.assertEqual(res_unowned['status'], 'skipped')
            self.assertIn('非工作台托管', res_unowned['reason'])

            # Grant workbench ownership via managed plugin marker
            gdir = plugs / entry['plugin_dir']
            gdir.mkdir()
            extensions._write_managed_marker(gdir, 'gflow', entry['version'])

            # 2. Failed uv install -> rolled_back, old env & entrypoint restored, third-party binary untouched
            with patch.dict(os.environ, {'OPENEDIT_GFLOW_CLI': ''}), \
                    patch('shutil.which', return_value='uv'), \
                    patch.object(cu, '_uv_tool_dirs', return_value=(uv_tools, uv_bins)), \
                    patch('subprocess.run', return_value=subprocess.CompletedProcess(['uv'], 1, '', 'boom')):
                res_rb = cu._update_uv_or_venv_tool(entry, plugs, tools, os.environ.copy(), 'runuv002')
            self.assertEqual(res_rb['status'], 'rolled_back')
            self.assertEqual((uv_bins / exe_name).read_text(encoding='utf-8'), 'bin-0.119.0')
            self.assertEqual(third_party.read_text(encoding='utf-8'), 'third-party-keep')

            # 3. Successful uv install (no --force flag!) -> updated
            uv_cmds = []

            def _fake_uv_ok(cmd, **_kwargs):
                uv_cmds.append(list(cmd))
                _seed_uv_gflow(entry['pinned_version'])
                return subprocess.CompletedProcess(cmd, 0, 'installed', '')

            with patch.dict(os.environ, {'OPENEDIT_GFLOW_CLI': ''}), \
                    patch('shutil.which', return_value='uv'), \
                    patch.object(cu, '_uv_tool_dirs', return_value=(uv_tools, uv_bins)), \
                    patch('subprocess.run', side_effect=_fake_uv_ok), \
                    patch.object(cu, '_extract_version_from_cli', return_value=entry['pinned_version']):
                res_ok = cu._update_uv_or_venv_tool(entry, plugs, tools, os.environ.copy(), 'runuv003')
            self.assertEqual(res_ok['status'], 'updated')
            self.assertNotIn('--force', uv_cmds[0])
            self.assertEqual((uv_bins / exe_name).read_text(encoding='utf-8'), f'bin-{entry["pinned_version"]}')
            self.assertEqual(third_party.read_text(encoding='utf-8'), 'third-party-keep')

            # 4. New entrypoint created during upgrade + CLI self-check returns None -> rolled_back, new extra cleaned, old & third-party preserved
            _seed_uv_gflow('0.119.0')
            extra_ep = uv_bins / ('gflow-extra.exe' if os.name == 'nt' else 'gflow-extra')

            def _fake_uv_bad_cli(cmd, **_kwargs):
                t_env = uv_tools / pkg
                _make_fake_dist_info(t_env / 'Lib' / 'site-packages', pkg, entry['pinned_version'])
                ep = uv_bins / exe_name
                ep.write_text('bin-broken', encoding='utf-8')
                extra_ep.write_text('bin-extra-new', encoding='utf-8')
                ep_toml = str(ep).replace('\\', '\\\\')
                ex_toml = str(extra_ep).replace('\\', '\\\\')
                (t_env / 'uv-receipt.toml').write_text(
                    f'[tool]\nentrypoints = [\n'
                    f'  {{ name = "gflow", install-path = "{ep_toml}", from = "{pkg}" }},\n'
                    f'  {{ name = "gflow-extra", install-path = "{ex_toml}", from = "{pkg}" }},\n'
                    f']\n',
                    encoding='utf-8',
                )
                return subprocess.CompletedProcess(cmd, 0, 'installed', '')

            with patch.dict(os.environ, {'OPENEDIT_GFLOW_CLI': ''}), \
                    patch('shutil.which', return_value='uv'), \
                    patch.object(cu, '_uv_tool_dirs', return_value=(uv_tools, uv_bins)), \
                    patch('subprocess.run', side_effect=_fake_uv_bad_cli), \
                    patch.object(cu, '_extract_version_from_cli', return_value=None):
                res_bad_cli = cu._update_uv_or_venv_tool(entry, plugs, tools, os.environ.copy(), 'runuv004')
            self.assertEqual(res_bad_cli['status'], 'rolled_back')
            self.assertFalse(extra_ep.exists())
            self.assertEqual((uv_bins / exe_name).read_text(encoding='utf-8'), 'bin-0.119.0')
            self.assertEqual(third_party.read_text(encoding='utf-8'), 'third-party-keep')

            # 5. Empty or mismatched receipt entrypoints -> skipped without touching binaries
            (uv_tools / pkg / 'uv-receipt.toml').write_text('[tool]\nentrypoints = []\n', encoding='utf-8')
            with patch.dict(os.environ, {'OPENEDIT_GFLOW_CLI': ''}), \
                    patch('shutil.which', return_value='uv'), \
                    patch.object(cu, '_uv_tool_dirs', return_value=(uv_tools, uv_bins)):
                res_empty = cu._update_uv_or_venv_tool(entry, plugs, tools, os.environ.copy(), 'runuv005')
            self.assertEqual(res_empty['status'], 'skipped')

    def test_venv_backup_failure_leaves_original_intact_and_swap_keeps_existing_backups(self):
        with tempfile.TemporaryDirectory(prefix='oe-cu-bk-') as tmp:
            root = Path(tmp)
            plugs, tools = root / 'plugins', root / 'tools'
            plugs.mkdir()
            tools.mkdir()

            # 1. Venv copytree backup failure must not touch or swap original venv
            entry = extensions._extension_by_id('gflow')
            pkg = entry['package']
            exe_name = 'gflow.exe' if os.name == 'nt' else 'gflow'
            venv_dir = tools / 'venvs' / pkg
            venv_bin = venv_dir / ('Scripts' if os.name == 'nt' else 'bin') / exe_name
            venv_bin.parent.mkdir(parents=True)
            venv_bin.write_text('orig-venv-bin', encoding='utf-8')
            _make_fake_dist_info(venv_dir / 'Lib' / 'site-packages', pkg, '0.119.0')

            with patch.dict(os.environ, {'OPENEDIT_GFLOW_CLI': ''}), \
                    patch('shutil.copytree', side_effect=OSError('disk full')):
                res = cu._update_uv_or_venv_tool(entry, plugs, tools, os.environ.copy(), 'runvb001')
            self.assertEqual(res['status'], 'failed')
            self.assertEqual(venv_bin.read_text(encoding='utf-8'), 'orig-venv-bin')

            # 2. _transactional_dir_swap never deletes pre-existing backup directories
            target = root / 'tool-dir'
            stage = root / 'stage-dir'
            prior_backup = root / '.tool-dir.rollback.runsw001'
            for d, content in ((target, 'old'), (stage, 'new'), (prior_backup, 'prior-user-backup')):
                d.mkdir()
                (d / 'marker.txt').write_text(content, encoding='utf-8')
            outcome, _ = cu._transactional_dir_swap(stage, target, lambda _p: None, run_id='runsw001')
            self.assertEqual(outcome, 'updated')
            self.assertEqual((target / 'marker.txt').read_text(encoding='utf-8'), 'new')
            self.assertEqual((prior_backup / 'marker.txt').read_text(encoding='utf-8'), 'prior-user-backup')

    def test_offline_model_hash_audit_reports_only_changed_bytes_without_downloading(self):
        with tempfile.TemporaryDirectory(prefix='oe-cu-mdl-') as tmp:
            tools = Path(tmp) / 'tools'
            eng = Path(tmp) / 'engine'
            tools.mkdir()
            eng.mkdir()

            # Install 'vad' with tampered bytes (hash mismatch -> review + exact size_bytes)
            vad_entry = bootstrap_tools.CATALOG_BY_ID['vad']
            vad_spec = vad_entry['files'][0]
            vad_path = tools / vad_spec['local']
            vad_path.parent.mkdir(parents=True, exist_ok=True)
            vad_path.write_bytes(b'old-vad-weights')

            # Install 'face' (no pinned sha256 -> skipped with unpinned notice)
            face_entry = bootstrap_tools.CATALOG_BY_ID['face']
            face_path = tools / face_entry['files'][0]['local']
            face_path.parent.mkdir(parents=True, exist_ok=True)
            face_path.write_bytes(b'yunet-bytes')

            # Install 'demucs' with matching sha256 (patched -> skipped)
            demucs_entry = bootstrap_tools.CATALOG_BY_ID['demucs']
            demucs_path = tools / demucs_entry['files'][0]['local']
            demucs_path.parent.mkdir(parents=True, exist_ok=True)
            demucs_path.write_bytes(b'ok-demucs')
            demucs_sha = hashlib.sha256(b'ok-demucs').hexdigest()

            # Partially installed multi-file model (1 matching file + 1 missing file -> review with missing size)
            partial_ok = tools / 'partial' / 'a.bin'
            partial_ok.parent.mkdir(parents=True, exist_ok=True)
            partial_ok.write_bytes(b'part-a')
            partial_entry = {
                'id': 'partial_mdl',
                'display_name': 'Partial Model',
                'kind': 'files',
                'files': (
                    {'local': 'partial/a.bin', 'sha256': hashlib.sha256(b'part-a').hexdigest(), 'size_bytes': 6},
                    {'local': 'partial/b.bin', 'sha256': '0' * 64, 'size_bytes': 4096},
                ),
            }
            absent_entry = {
                'id': 'absent_mdl',
                'display_name': 'Absent Model',
                'kind': 'files',
                'files': (
                    {'local': 'absent/a.bin', 'sha256': '1' * 64, 'size_bytes': 1024},
                ),
            }

            patched_demucs = dict(
                demucs_entry,
                files=(dict(demucs_entry['files'][0], sha256=demucs_sha, size_bytes=9),),
            )
            with patch.object(bootstrap_tools, 'CATALOG', (vad_entry, face_entry, patched_demucs, partial_entry, absent_entry)), \
                    patch('urllib.request.urlopen', side_effect=AssertionError('Models must never touch network!')):
                items = cu._audit_local_models_offline(tools, eng)

            by_id = {i['id']: i for i in items}
            self.assertEqual(by_id['model:vad']['status'], 'review')
            self.assertEqual(by_id['model:vad']['download_bytes'], vad_spec['size_bytes'])
            self.assertEqual(by_id['model:face']['status'], 'skipped')
            self.assertIn('未锁定', by_id['model:face']['reason'])
            self.assertEqual(by_id['model:demucs']['status'], 'skipped')
            self.assertIn('一致', by_id['model:demucs']['reason'])
            self.assertEqual(by_id['model:partial_mdl']['status'], 'review')
            self.assertEqual(by_id['model:partial_mdl']['download_bytes'], 4096)
            self.assertNotIn('model:absent_mdl', by_id)

    def test_trigger_guards_and_legacy_171_migration(self):
        with tempfile.TemporaryDirectory(prefix='oe-cu-trig-') as tmp:
            root = Path(tmp)
            plugs, tools, eng = root / 'plugins', root / 'tools', root / 'engine'
            for d in (plugs, tools, eng):
                d.mkdir()
            prev_marker = {'managed_by': 'openedit-workbench', 'id': 'core', 'version': '1.7.1'}

            # 1. Explicit OPENEDIT_LINKED_UPDATE == current version triggers linked_release
            ns_fresh = argparse.Namespace(engine_dir=str(eng), python=None, skill_source=None, state_dir=None)
            prev_marker_cur = {'managed_by': 'openedit-workbench', 'id': 'core', 'version': '1.7.2'}
            with patch.dict(os.environ, {cu.LINKED_UPDATE_ENV: openedit_engine.__version__}), \
                    patch.object(cu, 'launch_background_update', return_value={'status': 'running', 'trigger': 'linked_release'}) as mock_launch:
                res = extensions._maybe_launch_linked_component_update(
                    plugins_dir=plugs, tools_dir=tools, engine_dir=eng,
                    prev_marker=prev_marker_cur, prev_version='1.7.2', cli_args=ns_fresh,
                )
            self.assertEqual(res['trigger'], 'linked_release')
            self.assertEqual(mock_launch.call_args.kwargs['trigger'], 'linked_release')
            self.assertEqual(mock_launch.call_args.kwargs['target_version'], openedit_engine.__version__)
            self.assertEqual(mock_launch.call_args.kwargs['from_version'], '1.7.2')

            # 1b. Explicit 'disabled' sentinel blocks legacy fallback even when direct_url matches
            with patch.dict(os.environ, {cu.LINKED_UPDATE_ENV: 'disabled'}), \
                    patch.object(extensions, '__version__', '1.7.2'), \
                    patch.object(extensions, '_is_editable_repo_checkout', return_value=False), \
                    patch.object(extensions, '_is_official_release_direct_url', return_value=True), \
                    patch.object(cu, 'launch_background_update') as mock_dis:
                res_dis = extensions._maybe_launch_linked_component_update(
                    plugins_dir=plugs, tools_dir=tools, engine_dir=eng,
                    prev_marker=prev_marker, prev_version='1.7.1', cli_args=ns_fresh,
                )
            self.assertIsNone(res_dis)
            mock_dis.assert_not_called()

            # 2. Legacy 1.7.1 -> 1.7.2 without env flag triggers ONLY with verified official v1.7.2 direct_url.json
            fake_dist_tag = type('FakeDist', (), {
                'read_text': lambda self, name: json.dumps({
                    'url': f'https://github.com/{extensions.WORKBENCH_REPO}/archive/refs/tags/v1.7.2.zip',
                }) if name == 'direct_url.json' else None,
            })()
            fake_dist_main = type('FakeDist', (), {
                'read_text': lambda self, name: json.dumps({
                    'url': f'https://github.com/{extensions.WORKBENCH_REPO}/archive/refs/heads/main.zip',
                }) if name == 'direct_url.json' else None,
            })()

            with patch.dict(os.environ, {cu.LINKED_UPDATE_ENV: ''}), \
                    patch.object(extensions, '__version__', '1.7.2'), \
                    patch.object(extensions, '_is_editable_repo_checkout', return_value=False), \
                    patch('importlib.metadata.distribution', return_value=fake_dist_tag), \
                    patch.object(cu, 'launch_background_update', return_value={'status': 'running', 'trigger': 'legacy_migration'}) as mock_leg:
                res_leg = extensions._maybe_launch_linked_component_update(
                    plugins_dir=plugs, tools_dir=tools, engine_dir=eng,
                    prev_marker=prev_marker, prev_version='1.7.1', cli_args=ns_fresh,
                )
            self.assertEqual(res_leg['trigger'], 'legacy_migration')
            self.assertEqual(mock_leg.call_args.kwargs['from_version'], '1.7.1')

            # 2b. Legacy without env flag MUST NOT trigger when direct_url points to refs/heads/main.zip
            with patch.dict(os.environ, {cu.LINKED_UPDATE_ENV: ''}), \
                    patch.object(extensions, '__version__', '1.7.2'), \
                    patch.object(extensions, '_is_editable_repo_checkout', return_value=False), \
                    patch('importlib.metadata.distribution', return_value=fake_dist_main), \
                    patch.object(cu, 'launch_background_update') as mock_main:
                res_main = extensions._maybe_launch_linked_component_update(
                    plugins_dir=plugs, tools_dir=tools, engine_dir=eng,
                    prev_marker=prev_marker, prev_version='1.7.1', cli_args=ns_fresh,
                )
            self.assertIsNone(res_main)
            mock_main.assert_not_called()

            # 2c. Newer releases (e.g. 1.7.3) without env flag MUST NOT replay legacy 1.7.1 -> 1.7.2 migration
            with patch.dict(os.environ, {cu.LINKED_UPDATE_ENV: ''}), \
                    patch.object(extensions, '__version__', '1.7.3'), \
                    patch.object(extensions, '_is_editable_repo_checkout', return_value=False), \
                    patch.object(extensions, '_is_official_release_direct_url', return_value=True), \
                    patch.object(cu, 'launch_background_update') as mock_no_replay:
                res_newer = extensions._maybe_launch_linked_component_update(
                    plugins_dir=plugs, tools_dir=tools, engine_dir=eng,
                    prev_marker=prev_marker, prev_version='1.7.1', cli_args=ns_fresh,
                )
            self.assertIsNone(res_newer)
            mock_no_replay.assert_not_called()

            # 3. setup.ps1 / setup.sh (passes --python) must NEVER trigger (even with explicit env)
            ns_setup = argparse.Namespace(engine_dir=str(eng), python=sys.executable, skill_source=None, state_dir=None)
            with patch.dict(os.environ, {cu.LINKED_UPDATE_ENV: openedit_engine.__version__}), \
                    patch.object(extensions, '_is_editable_repo_checkout', return_value=False), \
                    patch.object(cu, 'launch_background_update') as mock_no:
                res_setup = extensions._maybe_launch_linked_component_update(
                    plugins_dir=plugs, tools_dir=tools, engine_dir=eng,
                    prev_marker=prev_marker, prev_version='1.7.1', cli_args=ns_setup,
                )
            self.assertIsNone(res_setup)
            mock_no.assert_not_called()

            # 4. Non-release ref ('main'), fork repo, and _install_core_plugin_fresh disabled sentinel
            self.assertIsNone(extensions._extract_stable_release_version('refs/heads/main'))
            self.assertIsNone(extensions._extract_stable_release_version('refs/tags/v1.7.2', repo='someone/fork'))
            self.assertEqual(extensions._extract_stable_release_version('refs/tags/v1.7.2'), '1.7.2')

            captured_env = {}

            def _fake_fresh(cmd, **kwargs):
                captured_env.update(kwargs.get('env') or {})
                return subprocess.CompletedProcess(cmd, 0, json.dumps({'status': 'installed'}), '')

            with patch('subprocess.run', side_effect=_fake_fresh):
                extensions._install_core_plugin_fresh(plugs, tools, eng, {}, linked_update_version=None)
            self.assertEqual(captured_env.get(cu.LINKED_UPDATE_ENV), 'disabled')

    def test_bootstrap_lock_conflict_and_partial_failure_isolation(self):
        with tempfile.TemporaryDirectory(prefix='oe-cu-iso-') as tmp:
            root = Path(tmp)
            plugs, tools, eng = root / 'plugins', root / 'tools', root / 'engine'
            for d in (plugs, tools, eng):
                d.mkdir()

            # 1. Busy .bootstrap.lock aborts cleanly without mutating components
            with runtime_common.file_lock(tools / '.bootstrap.lock', blocking=False):
                busy_res = cu.run_linked_update(plugins_dir=plugs, tools_dir=tools, engine_dir=eng)
            self.assertEqual(busy_res['status'], 'failed')
            self.assertIn('占用', busy_res['message'])

            # 2. One item raising an unexpected exception does not stop subsequent items; cloud APIs are never touched
            with patch.object(cu, '_update_hyperframes', side_effect=RuntimeError('unexpected boom')), \
                    patch.object(cu, '_update_blender_skills', return_value=cu._make_item('blender_skills', 'BS', 'tool', 'updated', '已升级', from_version='2.1.1', to_version='2.1.2')), \
                    patch('cloud_runtime.probe_cloud_status', side_effect=AssertionError('Cloud must never be invoked!')):
                res = cu.run_linked_update(plugins_dir=plugs, tools_dir=tools, engine_dir=eng)
            self.assertEqual(res['status'], 'partial')
            self.assertEqual(res['summary']['failed'], 1)
            self.assertEqual(res['summary']['updated'], 1)

            # 3. Active worker receipt is NOT marked failed by an older resident process reading with current_version='1.7.1'
            running_rec = {
                'schema_version': 1,
                'run_id': 'activerun001',
                'workbench_version': '1.7.2',
                'from_version': '1.7.1',
                'trigger': 'linked_release',
                'status': 'running',
                'started_at': time.time() - 5.0,
                'updated_at': time.time() - 5.0,
                'finished_at': None,
                'message': '运行中',
                'summary': cu._summarize_items([]),
                'items': [],
            }
            runtime_common.write_json_atomic(cu.receipt_path(eng), running_rec)
            with runtime_common.file_lock(cu._worker_lock_path(eng), blocking=False):
                loaded = cu.read_receipt(eng, current_version='1.7.1')
            self.assertEqual(loaded['status'], 'running')
            self.assertEqual(json.loads(cu.receipt_path(eng).read_text(encoding='utf-8'))['status'], 'running')

            # 4. External overrides & spoofed repo origins are strictly skipped
            self.assertEqual(cu._normalize_git_repo_url('https://github.com/EL4CTEO/blender-skills.git'), 'https://github.com/el4cteo/blender-skills')
            self.assertNotEqual(
                cu._normalize_git_repo_url('https://evil.example/EL4CTEO/blender-skills.git'),
                cu._normalize_git_repo_url('https://github.com/EL4CTEO/blender-skills.git'),
            )
            with patch.dict(os.environ, {'OPENEDIT_DEEPFILTER_CLI': 'C:\\custom\\df.exe'}):
                df_res = cu._update_deepfilternet(tools, os.environ.copy(), 'rundf001')
            self.assertEqual(df_res['status'], 'skipped')

    def test_real_subprocess_e2e_install_core_plugin_launches_worker_and_persists_receipt(self):
        with tempfile.TemporaryDirectory(prefix='oe-cu-e2e-') as tmp:
            root = Path(tmp)
            plugs, tools, eng = root / 'plugins', root / 'tools', root / 'engine'
            for d in (plugs, tools, eng):
                d.mkdir()

            # Pre-seed an old managed gflow plugin template (1.0.0) with user secret mcp_config.json
            gflow_entry = extensions._extension_by_id('gflow')
            gdir = plugs / gflow_entry['plugin_dir']
            gdir.mkdir()
            (gdir / 'plugin.json').write_text(json.dumps({'name': 'gflow-workbench', 'version': '1.0.0'}), encoding='utf-8')
            (gdir / 'mcp_config.json').write_text(json.dumps({'secret': 'keep-e2e'}), encoding='utf-8')
            extensions._write_managed_marker(gdir, 'gflow', '1.0.0')

            env = os.environ.copy()
            env[cu.LINKED_UPDATE_ENV] = openedit_engine.__version__
            env['OPENEDIT_HYPERFRAMES_CLI'] = ''
            env['OPENEDIT_BLENDER_SKILLS_DIR'] = ''
            env['OPENEDIT_GFLOW_CLI'] = ''
            env['OPENEDIT_COLAB_CLI'] = ''
            env['UV_TOOL_DIR'] = str(root / 'empty-uv-tools')
            env['UV_TOOL_BIN_DIR'] = str(root / 'empty-uv-bins')
            env['PYTHONDONTWRITEBYTECODE'] = '1'

            proc = subprocess.run(
                [
                    sys.executable, '-I', '-m', 'openedit_engine', 'extensions', 'install-core-plugin',
                    '--plugins-dir', str(plugs),
                    '--tools-dir', str(tools),
                    '--engine-dir', str(eng),
                ],
                env=env,
                capture_output=True,
                text=True,
                encoding='utf-8',
                timeout=45,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload['status'], 'installed')
            self.assertIn('component_update', payload)
            self.assertEqual(payload['component_update']['trigger'], 'linked_release')

            # Wait for detached background worker to finish (isolated empty tools -> finishes quickly)
            deadline = time.monotonic() + 25.0
            final_rec = None
            while time.monotonic() < deadline:
                rec = cu.read_receipt(eng, current_version=openedit_engine.__version__)
                if rec and rec.get('status') != 'running':
                    final_rec = rec
                    break
                time.sleep(0.25)
            self.assertIsNotNone(final_rec, 'Background linked worker did not reach terminal state in time')
            self.assertIn(final_rec['status'], ('completed', 'partial'))
            by_id = {i['id']: i for i in final_rec['items']}
            self.assertEqual(by_id['ext:gflow']['status'], 'updated')
            self.assertEqual(json.loads((gdir / 'mcp_config.json').read_text(encoding='utf-8'))['secret'], 'keep-e2e')
            self.assertEqual(json.loads((gdir / 'plugin.json').read_text(encoding='utf-8'))['version'], gflow_entry['version'])


if __name__ == '__main__':
    unittest.main()
