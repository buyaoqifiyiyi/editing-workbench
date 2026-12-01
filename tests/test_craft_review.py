import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from openedit_engine import api

sys.path.insert(0, str(api.RUNTIME / 'scripts'))
import craft_review as review


def release(tag, notes):
    return dict(tag_name=tag, html_url='https://example.org/' + tag, published_at='2026-11-30',
                body=notes, prerelease=False, draft=False)


class CraftReviewTests(unittest.TestCase):
    def test_review_summary_names_unexercised_changed_commands(self):
        import tempfile
        coverage = {'suite_status': 'passed', 'invoked_in_passing_suite': ['script.create'],
                    'without_passing_direct_case': ['script.future']}
        scan = {'checked_at': 'test', 'apps': {
            app: {'repo': repo, 'fetch_ok': True, 'latest_tag': 'v1',
                  'local_baseline': {'verified_baseline': '0.1.0'}} for app, repo in review.guard.TRACKED_REPOS}}
        with tempfile.TemporaryDirectory() as tmp, patch.object(review, 'collect'), patch.object(
                review, 'compare_pair', return_value={'directory': str(Path(tmp) / 'runs/test'), 'status': 'passed',
                    'candidate': {'filmcraft': {'command_change_verification': coverage}, 'effectcraft': {}}}):
            result = review.review(scan, tmp, verify=True, timeout=10)
            ledger = review.core.read_json(Path(result['ledger']))
            self.assertEqual(ledger['last_pair_check']['command_change_verification'], {'filmcraft': coverage})
            summary = Path(result['summary']).read_text(encoding='utf-8')
            self.assertIn('2 条命令中，1 条', summary)
            self.assertIn('尚缺直接验证的命令包括 script.future', summary)

    def test_history_keeps_all_intermediate_releases_and_requires_endpoint(self):
        with patch.object(review.guard, '_github_json', return_value=[
                release('v0.3.0', ''), release('v0.1.1', ''), release('v0.1.0', ''),
                dict(release('v0.2.0', ''), draft=True)]):
            result = review.release_range('owner/project', 'v0.1.0', 'v0.3.0', 15)
            self.assertEqual([r['tag_name'] for r in result], ['v0.1.1', 'v0.3.0'])
            with self.assertRaisesRegex(ValueError, 'missing'):
                review.release_range('owner/project', 'v0.1.0', 'v0.4.0', 15)

    def test_actual_tag_comparison_when_release_uses_older_base(self):
        notes = '## Changes\n* stale PR\n**Full Changelog**: https://github.com/a/b/compare/v0.0.2...v0.3.0'
        with patch.object(review.guard, '_github_json', return_value=dict(status='ahead', total_commits=1,
                commits=[dict(sha='abc', commit=dict(message='Real update\nDetails'))])) as fetch:
            result = review.capture(release('v0.3.0', notes), 'v0.2.0', 'a/b', 12)
        self.assertIn('compare/v0.2.0...v0.3.0?', fetch.call_args.args[1])
        self.assertEqual(result['changes']['abc']['change'], 'Real update')
        self.assertEqual(result['notes'], notes)

    def test_scan_preserves_assessment_and_keeps_pending_on_amended_notes(self):
        component = dict(from_tag='v0.1.0', releases={})
        entry = dict(local_version='0.1.0', latest_tag='v0.2.0', repo='a/b')
        notes = '* Clip trim https://github.com/a/b/pull/10\n## New Contributors\n* Alice first contributed.'
        with patch.object(review, 'release_range', return_value=[release('v0.2.0', notes)]):
            review.collect(entry, component, 15)
            rows = component['releases']['v0.2.0']['changes']
            self.assertEqual(list(rows), ['PR-10'])
            self.assertEqual(component['pending_items'], 1)
            rows['PR-10'].update(decision='verified', impact='Trim affects our timeline', evidence='run A / trim')
            review.collect(entry, component, 15)
            self.assertEqual(component['assessed_through'], 'v0.2.0')
        with patch.object(review, 'release_range', return_value=[release('v0.2.0', notes.replace('trim', 'move'))]):
            review.collect(entry, component, 15)
        self.assertEqual(component['assessed_through'], 'v0.1.0')
        self.assertEqual(component['releases']['v0.2.0']['superseded_assessments'][0]['decision'], 'verified')

    def test_verification_failure_keeps_installed_receipt(self):
        import tempfile
        latest = dict(latest_tag='v0.2.0', latest_version='0.2.0', local_version='0.1.0')
        installed = dict(status='passed', filmcraft={'version':'0.1.0'}, effectcraft={'version':'0.1.0'})
        with tempfile.TemporaryDirectory() as tmp, patch.object(review, 'render_pair', return_value=installed), \
                patch.object(review.software_detection, 'find_craft_cli', return_value='test-cli'), \
                patch.object(review, 'stage', side_effect=ValueError('bad archive')):
            result = review.compare_pair(dict(apps={'filmcraft':latest,'effectcraft':latest}), Path(tmp), 10)
            self.assertEqual(result['status'], 'failed')
            self.assertEqual(result['installed'], installed)
            self.assertTrue((Path(result['directory']) / 'result.json').is_file())
