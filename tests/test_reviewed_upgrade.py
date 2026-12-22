import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from openedit_engine import api

sys.path.insert(0, str(api.RUNTIME / 'scripts'))
import reviewed_upgrade as upgrade


class ReviewedUpgradeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.stage = self.root / '.stage'
        self.ledger = self.root / 'ledger'
        self.ledger.mkdir()
        self.state_path = self.root / 'upstream-state.json'
        self.state = {'custom_field': 'preserved'}
        self.state_path.write_text(json.dumps(self.state), encoding='utf-8')
        self.scan = dict(status='ok', apps={})
        self.receipt = dict(status='passed', installed={}, candidate={}, archives={}, directory=str(self.ledger))
        self.paths = {}
        for app in upgrade.APPS:
            exe = app + '-cli' + upgrade.software_detection._exe_suffix()
            old = self.root / (app + '-0.1.0') / exe
            old.parent.mkdir()
            old.write_bytes(b'old')
            self.paths[app] = old
            candidate = self.stage / app / exe
            candidate.parent.mkdir(parents=True)
            candidate.write_bytes(b'candidate')
            self.receipt['installed'][app] = dict(version='0.1.0', cli_sha256=upgrade.file_hash.sha256(old))
            self.receipt['candidate'][app] = dict(version='0.2.0', cli_sha256=upgrade.file_hash.sha256(candidate))
            self.receipt['archives'][app] = dict(tag='v0.2.0', sha256='a'*64)
            self.scan['apps'][app] = dict(local_version='0.1.0', latest_version='0.2.0', latest_tag='v0.2.0',
                                          update_available=True, published_at='2026-11-01T00:00:00Z')

    def activate(self):
        return upgrade.activate(self.root, self.state, self.scan, self.receipt, self.stage, self.ledger,
                                custom=True, keep_versions=2)

    def test_tamper_blocks_both_before_first_switch(self):
        self.receipt['candidate']['effectcraft']['cli_sha256'] = 'bad'
        with self.assertRaisesRegex(ValueError, 'reviewed binary'):
            self.activate()
        self.assertEqual(json.loads(self.state_path.read_text()), self.state)
        self.assertFalse((self.root / 'filmcraft-0.2.0').exists())

    def test_second_move_failure_pins_old_pair_and_retry_recovers(self):
        rename = Path.rename
        def second_fails(path, target):
            if target.name == 'effectcraft-0.2.0':
                raise OSError('in use')
            return rename(path, target)
        with patch.object(Path, 'rename', second_fails), self.assertRaisesRegex(OSError, 'in use'):
            self.activate()
        pinned = json.loads(self.state_path.read_text())
        self.assertEqual(upgrade.selected(self.root, pinned, True), self.paths)
        # A retry gets freshly extracted files, including the folder published by the interrupted run.
        import shutil
        shutil.copytree(self.root / 'filmcraft-0.2.0', self.stage / 'filmcraft')
        self.state = pinned
        coverage = {'suite_status': 'passed', 'invoked_in_passing_suite': ['script.create'],
                    'without_passing_direct_case': []}
        self.receipt['candidate']['filmcraft']['command_change_verification'] = coverage
        result = self.activate()
        self.assertEqual(result['status'], 'upgraded')
        accepted = json.loads(self.state_path.read_text())
        self.assertEqual(accepted['custom_field'], 'preserved')
        self.assertEqual(accepted['verified_versions']['filmcraft']['command_change_verification'], coverage)
        self.assertEqual(accepted['previous_pair'], pinned['active_pair'])

    def test_rollback_hold_precedes_candidate_download(self):
        with patch.object(upgrade.guard, 'upstream_check', return_value=self.scan), \
                patch.object(upgrade.craft_review, 'review', side_effect=AssertionError('unexpected review')):
            result = upgrade.run(self.root, {'rolled_back_tags': {'effectcraft': 'v0.2.0'}}, self.ledger,
                                 custom_tools=True, rollback=False, min_age_hours=0, keep_versions=2,
                                 dry_run=False, retry_failed=False, timeout=20)
        self.assertEqual(result['held_after_rollback'], ['effectcraft'])

    def test_gate_auto_passes_pending_only_and_keeps_incomplete_human_conclusions_blocked(self):
        updates = {'effectcraft': self.scan['apps']['effectcraft']}
        blank = dict(decision='pending', impact='', evidence='')
        ok = dict(decision='deferred', impact='Interactive performance only', evidence='CLI output compared; GUI untested')
        rows = {'A': blank, 'B': ok, 'C': dict(ok, decision='needs-adaptation'),
                'D': dict(ok, decision='verified', evidence=''),
                'E': dict(ok, decision='unaffected', impact='')}
        components = {'effectcraft': {'releases': {'v0.1.0': {'changes': {'old': blank}},
                                                   'v0.2.0': {'changes': rows}}}}
        blocked = upgrade.unresolved_changes(components, updates)
        self.assertEqual({r['key']: r['reason'] for r in blocked},
                         {'C': 'needs-adaptation', 'D': 'missing impact or evidence', 'E': 'missing impact or evidence'})

    def stage_review(self, changes_by_app=None, status='passed'):
        """Build a mock craft_review.review that writes the ledger, a real receipt file and staged binaries."""
        def fake_review(scan, directory, *, verify, timeout, stage_dir=None):
            ledger = Path(directory)
            if stage_dir is not None:
                for app in upgrade.APPS:
                    shutil.copytree(self.stage / app, Path(stage_dir) / app)
            components = {}
            for app in upgrade.APPS:
                changes = (changes_by_app or {}).get(app, {
                    'PR-1': dict(change='Upstream change', impact='', decision='pending', evidence='')})
                components[app] = dict(repo='a/b', from_tag='v0.1.0', installed_version='0.1.0',
                                       runtime_verified_version='0.1.0', seen_tag='v0.2.0',
                                       releases={'v0.2.0': dict(tag='v0.2.0', url='https://example.org/v0.2.0',
                                           published_at='2026-11-01T00:00:00Z', compare='https://example.org/cmp',
                                           source='release-notes', notes='', changes=changes)})
            data = dict(schema_version=1, components=components, last_scan='2026-11-30T00:00:00Z', errors={})
            (ledger / 'review.json').write_text(json.dumps(data), encoding='utf-8')
            runs = ledger / 'runs' / 'testrun'
            runs.mkdir(parents=True, exist_ok=True)
            self.receipt['directory'] = str(runs)
            (runs / 'result.json').write_text(json.dumps(self.receipt), encoding='utf-8')
            return dict(status=status, ledger=str(ledger / 'review.json'), errors={},
                        receipt=str(runs / 'result.json'), summary=str(ledger / 'review.md'))
        return fake_review

    def run_upgrade(self, changes_by_app=None, status='passed'):
        state = dict(self.state, active_pair={app: self.paths[app].relative_to(self.root).as_posix()
                                              for app in upgrade.APPS})
        with patch.object(upgrade.guard, 'upstream_check', return_value=self.scan), \
                patch.object(upgrade.craft_review, 'review', side_effect=self.stage_review(changes_by_app, status)):
            return upgrade.run(self.root, state, self.ledger, custom_tools=True, rollback=False,
                               min_age_hours=0, keep_versions=2, dry_run=False, retry_failed=False, timeout=20)

    def test_run_upgrades_blank_fields_and_records_pair_acceptance_without_touching_human_fields(self):
        human = dict(change='Human reviewed', impact='Affects timeline', decision='verified', evidence='run X / trim')
        changes = {'filmcraft': {'PR-1': human},
                   'effectcraft': {'PR-2': dict(change='Upstream change', impact='', decision='pending', evidence='')}}
        result = self.run_upgrade(changes)
        self.assertEqual(result['status'], 'upgraded')
        self.assertEqual(sorted(result['upgraded']), sorted(upgrade.APPS))
        self.assertEqual([c['key'] for c in result['pair_accepted_changes']], ['PR-2'])
        accepted = json.loads(self.state_path.read_text())
        self.assertEqual(accepted['custom_field'], 'preserved')
        for app in upgrade.APPS:
            self.assertEqual(accepted['verified_versions'][app]['version'], '0.2.0')
            self.assertTrue((self.root / (app + '-0.2.0')).is_dir())
        data = json.loads((self.ledger / 'review.json').read_text())
        self.assertEqual(data['last_activation']['status'], 'upgraded')
        kept = data['components']['filmcraft']['releases']['v0.2.0']['changes']['PR-1']
        self.assertEqual(kept, human)
        stamped = data['components']['effectcraft']['releases']['v0.2.0']['changes']['PR-2']
        self.assertEqual((stamped['impact'], stamped['decision'], stamped['evidence']), ('', 'pending', ''))
        self.assertFalse(stamped['pair_acceptance']['individually_verified'])
        self.assertEqual(stamped['pair_acceptance']['receipt'], 'runs/testrun/result.json')
        summary = (self.ledger / 'review.md').read_text(encoding='utf-8')
        self.assertIn('成对验收通过，未专项验证', summary)
        activation = json.loads((self.ledger / 'runs' / 'testrun' / 'activation.json').read_text())
        self.assertEqual(activation['status'], 'upgraded')

    def test_run_blocks_on_needs_adaptation_and_records_failure_ledger(self):
        changes = {app: {'PR-9': dict(change='Breaking change', impact='', decision='needs-adaptation', evidence='')}
                   for app in upgrade.APPS}
        result = self.run_upgrade(changes)
        self.assertEqual(result['status'], 'blocked')
        self.assertTrue(all(c['reason'] == 'needs-adaptation' for c in result['changes']))
        self.assertEqual(json.loads(self.state_path.read_text()), self.state)
        for app in upgrade.APPS:
            self.assertFalse((self.root / (app + '-0.2.0')).exists())
        data = json.loads((self.ledger / 'review.json').read_text())
        self.assertEqual(data['last_activation']['status'], 'blocked')
        for app in upgrade.APPS:
            row = data['components'][app]['releases']['v0.2.0']['changes']['PR-9']
            self.assertNotIn('pair_acceptance', row)
        activation = json.loads((self.ledger / 'runs' / 'testrun' / 'activation.json').read_text())
        self.assertEqual(activation['status'], 'blocked')

    def test_run_blocks_incomplete_human_conclusion_and_records_ledger(self):
        changes = {app: {'PR-5': dict(change='Claimed verified', impact='Affects export', decision='verified', evidence='')}
                   for app in upgrade.APPS}
        result = self.run_upgrade(changes)
        self.assertEqual(result['status'], 'blocked')
        self.assertTrue(all(c['reason'] == 'missing impact or evidence' for c in result['changes']))
        self.assertEqual(json.loads(self.state_path.read_text()), self.state)
        data = json.loads((self.ledger / 'review.json').read_text())
        self.assertEqual(data['last_activation']['status'], 'blocked')
        for app in upgrade.APPS:
            self.assertNotIn('pair_acceptance', data['components'][app]['releases']['v0.2.0']['changes']['PR-5'])

    def test_run_keeps_upgraded_when_final_ledger_write_fails(self):
        self.state['active_pair'] = {app: self.paths[app].relative_to(self.root).as_posix() for app in upgrade.APPS}
        with patch.object(upgrade.guard, 'upstream_check', return_value=self.scan), \
                patch.object(upgrade.craft_review, 'review', side_effect=self.stage_review()), \
                patch.object(upgrade, 'note_activation', side_effect=OSError('ledger disk full')):
            result = upgrade.run(self.root, self.state, self.ledger, custom_tools=True, rollback=False,
                                 min_age_hours=0, keep_versions=2, dry_run=False, retry_failed=False, timeout=20)
        self.assertEqual(result['status'], 'upgraded')
        self.assertIn('ledger disk full', result['ledger_warning'])
        accepted = json.loads(self.state_path.read_text())
        for app in upgrade.APPS:
            self.assertEqual(accepted['verified_versions'][app]['version'], '0.2.0')

    def test_run_keeps_upgraded_when_pair_acceptance_stamp_fails(self):
        self.state['active_pair'] = {app: self.paths[app].relative_to(self.root).as_posix() for app in upgrade.APPS}
        with patch.object(upgrade.guard, 'upstream_check', return_value=self.scan), \
                patch.object(upgrade.craft_review, 'review', side_effect=self.stage_review()), \
                patch.object(upgrade.craft_review, 'record_pair_acceptance', side_effect=OSError('stamp write failed')):
            result = upgrade.run(self.root, self.state, self.ledger, custom_tools=True, rollback=False,
                                 min_age_hours=0, keep_versions=2, dry_run=False, retry_failed=False, timeout=20)
        self.assertEqual(result['status'], 'upgraded')
        self.assertIn('stamp write failed', result['ledger_warning'])
        accepted = json.loads(self.state_path.read_text())
        for app in upgrade.APPS:
            self.assertEqual(accepted['verified_versions'][app]['version'], '0.2.0')

    def test_run_records_ledger_when_pair_review_does_not_pass(self):
        result = self.run_upgrade(status='needs-review')
        self.assertEqual(result['status'], 'blocked')
        self.assertEqual(result['reason'], 'pair review did not pass')
        data = json.loads((self.ledger / 'review.json').read_text())
        self.assertEqual(data['last_activation']['status'], 'blocked')
        self.assertEqual(json.loads(self.state_path.read_text()), self.state)

    def test_run_records_failed_activation_ledger_and_reraises(self):
        self.state['active_pair'] = {app: self.paths[app].relative_to(self.root).as_posix() for app in upgrade.APPS}
        with patch.object(upgrade.guard, 'upstream_check', return_value=self.scan), \
                patch.object(upgrade.craft_review, 'review', side_effect=self.stage_review()), \
                patch.object(upgrade, 'activate', side_effect=ValueError('activation exploded')):
            with self.assertRaisesRegex(ValueError, 'activation exploded'):
                upgrade.run(self.root, self.state, self.ledger, custom_tools=True, rollback=False,
                            min_age_hours=0, keep_versions=2, dry_run=False, retry_failed=False, timeout=20)
        data = json.loads((self.ledger / 'review.json').read_text())
        self.assertEqual(data['last_activation']['status'], 'failed')
        activation = json.loads((self.ledger / 'runs' / 'testrun' / 'activation.json').read_text())
        self.assertEqual(activation['status'], 'failed')
        self.assertEqual(activation['error'], 'activation exploded')

    def test_discovery_does_not_revert_a_switch_completed_during_network_request(self):
        def fetch(repo, *, timeout):
            self.state_path.write_text(json.dumps({'active_pair': {'marker': 'new selection'}}))
            return {'tag_name': 'v0.2.0'}
        installed = {app: dict(installed=True, version='0.1.0') for app in (*upgrade.APPS, 'ffmpeg')}
        with patch.object(upgrade.guard, '_fetch_github_latest_release', side_effect=fetch), \
                patch.object(upgrade.software_detection, 'detect_backends', return_value=installed):
            upgrade.guard.upstream_check(state_path=self.state_path, save_state=True)
        self.assertEqual(json.loads(self.state_path.read_text())['active_pair'], {'marker': 'new selection'})

    def test_run_syncs_cloud_linux_tools_for_managed_pair(self):
        state = dict(self.state, active_pair={app: self.paths[app].relative_to(self.root).as_posix()
                                              for app in upgrade.APPS})
        exe_suffix = upgrade.software_detection._exe_suffix()
        promoted = {app: (self.root / (app + '-0.2.0') / (app + '-cli' + exe_suffix)).resolve()
                    for app in upgrade.APPS}
        with patch.object(upgrade.guard, 'upstream_check', return_value=self.scan), \
                patch.object(upgrade.craft_review, 'review', side_effect=self.stage_review()), \
                patch.object(upgrade, 'selected', side_effect=[self.paths, self.paths, promoted]), \
                patch.object(upgrade.guard, 'sync_cloud_linux_tools', return_value={'status': 'synced'}) as sync:
            result = upgrade.run(self.root, state, self.ledger, custom_tools=False, rollback=False,
                                 min_age_hours=0, keep_versions=2, dry_run=False, retry_failed=False, timeout=20)
        self.assertEqual(result['status'], 'upgraded')
        self.assertEqual(result['cloud_linux_sync'], {'status': 'synced'})
        sync.assert_called_once_with(
            ['filmcraft', 'effectcraft'],
            target_tags={'filmcraft': 'v0.2.0', 'effectcraft': 'v0.2.0'},
            timeout=20,
        )
