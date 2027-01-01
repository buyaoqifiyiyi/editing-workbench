"""Mock-only regressions for media generation spend and recovery."""
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from openedit_engine.runtime.scripts import media_providers as media


BLOCKED_PROMPT = '全程纯现场环境音，禁止背景音乐；突然鼓点骤停冲锋。'


class GenerationLedgerTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(tmp)
        self.provider = {
            'id': 'test-provider', 'base_url': 'https://provider.example',
            'api_key': 'secret-provider-key', 'route_keys': {'test-route': 'secret-route-key'},
        }
        self.offering = {
            'offering_key': 'test-route', 'invocation_id': 'video-model', 'protocol': 'wuwu-videos',
            'durations': {'min': 1, 'max': 10, 'default': 4}, 'duration_field': 'duration',
            'pricing': {'base': 2, 'currency': 'credits', 'mode': 'per_second'},
        }
        self.enterContext(patch.object(media.urllib.request, 'urlopen', side_effect=AssertionError('Network forbidden')))
        self.http = self.enterContext(patch.object(media, '_http_json'))
        self.download = self.enterContext(patch.object(media, '_http_download', side_effect=self.fake_download))
        media.save_config({'providers': {self.provider['id']: self.provider}}, self.root)

    @staticmethod
    def fake_download(url, dest, **kwargs):
        dest.write_bytes(b'mock media')
        return dest

    def generate(self, **kwargs):
        request = dict(
            kind='video', prompt='Camera tracks a runner.', out_dir=self.root / 'out',
            engine_dir=self.root, project_id='project', node_id='shot', poll_intervals=(0,),
        )
        request.update(kwargs)
        return media.execute_generation(self.provider, self.offering, **request)

    def jobs(self, project_id=None):
        return media.generation_jobs(project_id, engine_dir=self.root)

    def test_checkpoint_is_durable_before_submit_and_before_poll(self):
        def request(url, **kwargs):
            job, = self.jobs('project')
            if kwargs.get('method') == 'POST':
                self.assertEqual(job['status'], 'submitting')
                self.assertEqual(job['cost']['amount'], 8)
                self.assertEqual(job['budget'], 8)
                self.assertEqual(kwargs['payload']['idempotency_key'], kwargs['headers']['Idempotency-Key'])
                return {'id': 'remote/1', 'status': 'queued'}
            self.assertTrue(url.endswith('/remote%2F1'))
            self.assertEqual(job['task_id'], 'remote/1')
            self.assertEqual(job['status'], 'submitted')
            raise KeyboardInterrupt()

        self.http.side_effect = request
        with self.assertRaises(KeyboardInterrupt):
            self.generate(budget=8)
        job, = self.jobs('project')
        self.assertEqual(self.jobs('other'), [])
        self.http.side_effect = None
        self.http.return_value = {'status': 'completed'}
        result = media.resume_generation(job['id'], engine_dir=self.root)
        self.assertEqual((result['project_id'], result['node_id']), ('project', 'shot'))
        self.assertEqual(result['cost_estimate']['amount'], 8)
        self.assertEqual(Path(result['primary_path']).read_bytes(), b'mock media')
        self.assertTrue(self.download.call_args.args[0].endswith('/remote%2F1/content'))
        self.assertEqual(self.download.call_args.kwargs['headers']['Authorization'], 'Bearer secret-route-key')
        calls = self.http.call_count
        self.assertEqual(self.generate()['primary_path'], result['primary_path'])
        self.assertEqual(self.http.call_count, calls)

    def test_budget_and_prompt_guard_block_before_submit(self):
        with self.assertRaisesRegex(ValueError, 'exceeds the budget'):
            self.generate(params={'duration': 4.6}, budget=9, force=True)
        for invalid in (-1, float('inf'), float('nan'), True):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'non-negative'):
                self.generate(budget=invalid)
        with self.assertRaisesRegex(ValueError, 'prompt guard'):
            self.generate(prompt=BLOCKED_PROMPT)
        self.offering['pricing'] = {}
        with self.assertRaisesRegex(ValueError, 'no numeric quote'):
            self.generate(budget=10_000)
        self.assertEqual(self.jobs(), [])
        self.http.assert_not_called()

    def test_ambiguous_submit_cannot_retry_and_errors_do_not_echo_response(self):
        self.http.side_effect = RuntimeError('secret-provider-key and https://cdn.example/signed?token=secret')
        with self.assertRaisesRegex(RuntimeError, 'Submission outcome is unknown') as raised:
            self.generate(idempotency_key='take-1')
        self.assertNotIn('secret', str(raised.exception))
        job, = self.jobs()
        self.assertEqual(job['status'], 'submission_unknown')
        self.assertNotIn('secret', json.dumps(job))
        with self.assertRaisesRegex(RuntimeError, 'No recoverable provider response'):
            media.resume_generation(job['id'], engine_dir=self.root)
        with self.assertRaisesRegex(RuntimeError, 'No recoverable provider response'):
            self.generate(idempotency_key='take-1', force=True)
        with self.assertRaisesRegex(ValueError, 'different request'):
            self.generate(idempotency_key='take-1', prompt='Different camera move.')
        self.http.assert_called_once()

    def test_download_failure_resumes_sync_response_without_second_post(self):
        self.offering['protocol'] = 'openai-images'
        self.http.return_value = {'data': [
            {'b64_json': base64.b64encode(b'mock image').decode()},
            {'url': 'https://cdn.example/image.png?token=private'},
        ]}
        self.download.side_effect = OSError('unable to read signed token=private')
        with self.assertRaisesRegex(RuntimeError, 'download was interrupted') as raised:
            self.generate(kind='image')
        self.assertNotIn('private', str(raised.exception))
        job, = self.jobs()
        self.assertNotIn('private', json.dumps(job))
        self.download.side_effect = self.fake_download
        result = media.resume_generation(job['id'], engine_dir=self.root)
        self.assertEqual([Path(p).read_bytes() for p in result['local_paths']], [b'mock image', b'mock media'])
        self.assertIsNone(self.download.call_args.kwargs['headers'])
        self.assertIsNone(result['payload_sent'])
        self.http.assert_called_once()

    def test_poll_timeout_keeps_task_and_resume_surfaces_terminal_failure_safely(self):
        self.http.return_value = {'id': 'remote', 'status': 'queued'}
        with self.assertRaisesRegex(TimeoutError, 'Local job ID'):
            self.generate(max_wait_seconds=0)
        job, = self.jobs()
        self.assertEqual(job['task_id'], 'remote')
        self.http.return_value = {'status': 'failed', 'error': 'secret error details'}
        with self.assertRaisesRegex(RuntimeError, 'terminal generation failure') as raised:
            media.resume_generation(job['id'], engine_dir=self.root)
        self.assertNotIn('secret', str(raised.exception))
        self.assertEqual(self.jobs()[0]['status'], 'failed')
        with self.assertRaisesRegex(RuntimeError, 'terminal generation failure'):
            self.generate()
        self.assertEqual(self.http.call_count, 2)

    def test_concurrent_generate_has_only_one_billing_post(self):
        sent = threading.Event()
        release = threading.Event()

        def submit(url, **kwargs):
            sent.set()
            self.assertTrue(release.wait(5))
            return {'id': 'remote', 'status': 'completed'}

        self.http.side_effect = submit
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.generate)
            try:
                self.assertTrue(sent.wait(5))
                with self.assertRaisesRegex(RuntimeError, 'No recoverable provider response'):
                    pool.submit(self.generate).result(timeout=5)
            finally:
                release.set()
            self.assertTrue(first.result(timeout=5)['primary_path'])
        self.http.assert_called_once()

    def test_project_budget_counts_pending_jobs_atomically_across_nodes(self):
        sent = threading.Event()
        release = threading.Event()

        def submit(url, **kwargs):
            sent.set()
            self.assertTrue(release.wait(5))
            raise OSError('Submit response lost.')

        self.http.side_effect = submit
        limits = {'credits': 15, 'CNY': 100}
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.generate, project_budget=limits)
            try:
                self.assertTrue(sent.wait(5))
                with self.assertRaisesRegex(ValueError, 'cumulative generation cost'):
                    pool.submit(self.generate, node_id='another-shot', project_budget=limits).result(timeout=5)
            finally:
                release.set()
            with self.assertRaisesRegex(RuntimeError, 'Submission outcome is unknown'):
                first.result(timeout=5)
        with self.assertRaisesRegex(ValueError, 'cumulative generation cost'):
            self.generate(node_id='another-shot', project_budget=limits)
        self.http.assert_called_once()
        self.assertEqual(len(self.jobs()), 1)

    def test_project_budget_separates_projects_currencies_and_duplicates(self):
        limits = {'credits': 8, 'CNY': 8}
        self.http.return_value = {'id': 'remote', 'status': 'completed'}
        first = self.generate(project_budget=limits)
        self.assertEqual(self.generate(project_budget=limits)['job_id'], first['job_id'])
        self.assertEqual(media.resume_generation(first['job_id'], engine_dir=self.root)['job_id'], first['job_id'])
        self.generate(project_id='other-project', project_budget=limits)
        self.offering['pricing']['currency'] = 'CNY'
        self.generate(node_id='new-currency', project_budget=limits)
        with self.assertRaisesRegex(ValueError, 'no matching project budget'):
            self.generate(node_id='no-currency-budget', project_budget={'credits': 8})
        self.offering['pricing']['base'] = None
        with self.assertRaisesRegex(ValueError, 'requires a numeric quote'):
            self.generate(node_id='unpriced', project_budget=limits)
        self.assertEqual(len(self.jobs('project')), 2)
        self.assertEqual(self.http.call_count, 3)

    def test_prior_unpriced_job_prevents_enforcing_new_limit(self):
        self.http.return_value = {'id': 'remote', 'status': 'completed'}
        self.offering['pricing']['base'] = None
        self.generate()
        self.offering['pricing']['base'] = 2
        with self.assertRaisesRegex(ValueError, 'previous generation has an unknown quote'):
            self.generate(node_id='another-shot', project_budget={'credits': 100})
        self.http.assert_called_once()

    def test_model_rate_is_shared_between_agent_and_panel(self):
        from openedit_engine import api
        pid = self.provider['id']
        def rate(**params):
            args = api.arguments_from_params('media-api', dict(subcommand='model-rate', provider=pid,
                                                               model='custom-video', **params))
            result = io.StringIO()
            with patch.dict('os.environ', {'OPENEDIT_ENGINE_DIR': str(self.root)}), redirect_stdout(result):
                media.main(args)
            self.assertNotIn(self.provider['api_key'], result.getvalue())
            return json.loads(result.getvalue())['providers'][0]['models']
        def estimate():
            _, _, offering = media.resolve_model_offering(pid, 'custom-video', engine_dir=self.root)
            return media.estimate_request_cost(offering, {'duration': 6})['amount']
        models = rate(amount=1.25, currency='CNY', mode='per_second')
        self.assertEqual(models[0]['id'], 'custom-video')
        self.assertEqual(estimate(), 7.5)
        with self.assertRaises(ValueError):
            rate(amount=-1, currency='CNY')
        price = {'mode': 'fixed_request', 'base': 14, 'currency': 'CNY'}
        media.save_cached_catalog(pid, {'models': [{'id': 'custom-video', 'offerings': [
            {'pricing': price, 'offering_key': 'catalog'}]}]}, self.root)
        self.assertEqual(estimate(), 14)
        self.assertNotIn('local_rate', rate(clear=True)[0])
        self.assertEqual(estimate(), 14)
        self.assertEqual(media.load_config(self.root)['providers'][pid]['api_key'], self.provider['api_key'])
        self.http.assert_not_called()

    def test_cli_jobs_resume_budget_and_force(self):
        def cli(*args):
            output = io.StringIO()
            with redirect_stdout(output):
                media.main([*args, '--engine-dir', str(self.root)])
            return json.loads(output.getvalue())

        generate = [
            'generate', '--provider', self.provider['id'], '--model', 'video-model',
            '--out-dir', str(self.root / 'out'), '--prompt', BLOCKED_PROMPT,
            '--budget', '7',
        ]
        with patch.object(media, 'resolve_model_offering', return_value=(self.provider, {'id': 'video-model'}, self.offering)):
            preview = cli(*generate, '--dry-run')
            self.assertEqual(preview['prompt_guard']['status'], 'blocked')
            self.assertIn('exceeds the budget', preview['budget_error'])
            with self.assertRaisesRegex(ValueError, 'exceeds the budget'):
                cli(*generate, '--force')
            self.http.assert_not_called()
            generate[-1] = '8'
            self.http.return_value = {'id': 'remote', 'status': 'completed'}
            result = cli(*generate, '--force', '--project-id', 'project', '--node-id', 'shot')
        jobs = cli('jobs', '--project-id', 'project')
        self.assertEqual([j['id'] for j in jobs], [result['job_id']])
        resumed = cli('resume', '--job-id', result['job_id'])
        self.assertEqual(resumed['primary_path'], result['primary_path'])
        self.http.assert_called_once()

    def test_readonly_ledger_queries_do_not_create_or_touch_mtime(self):
        import os
        from openedit_engine.runtime.scripts import canvas_store
        from openedit_engine.runtime.scripts.generation_ledger import GenerationLedger

        ledger = GenerationLedger(self.root)
        # Missing ledger: read returns empty and does not create file
        self.assertEqual(ledger.jobs(), [])
        self.assertEqual(ledger.jobs('project'), [])
        with self.assertRaisesRegex(ValueError, 'Unknown local generation job ID'):
            ledger.get('missing-id')
        self.assertFalse(ledger.path.exists())

        # Racing empty file before DDL: returns empty without mutating mtime
        ledger.path.write_bytes(b'')
        old_ts = 1700000000
        os.utime(ledger.path, (old_ts, old_ts))
        empty_mtime_ns = ledger.path.stat().st_mtime_ns
        self.assertEqual(ledger.jobs(), [])
        with self.assertRaisesRegex(ValueError, 'Unknown local generation job ID'):
            ledger.get('missing-id')
        self.assertEqual(ledger.path.stat().st_mtime_ns, empty_mtime_ns)
        ledger.path.unlink()

        # Seed a real local job and canvas project, then pin an old baseline mtime
        self.http.return_value = {'id': 'remote-ro', 'status': 'completed'}
        gen = self.generate(project_id='project', node_id='shot-ro')
        canvas_store.create_project('RO Probe', project_id='project', engine_dir=self.root)
        os.utime(ledger.path, (old_ts, old_ts))
        baseline_mtime_ns = ledger.path.stat().st_mtime_ns

        self.assertEqual(len(ledger.jobs()), 1)
        self.assertEqual(len(ledger.jobs('project')), 1)
        self.assertEqual(ledger.jobs('other'), [])
        self.assertEqual(ledger.get(gen['job_id'])['id'], gen['job_id'])
        shown = canvas_store.load_canvas('project', engine_dir=self.root)
        self.assertEqual(len(shown['canvas']['jobs']), 1)
        progress = canvas_store.production_progress('project', engine_dir=self.root)
        self.assertIn('estimated_project_cost', progress)
        self.assertEqual(ledger.path.stat().st_mtime_ns, baseline_mtime_ns)

        # Subsequent write still succeeds and is visible immediately to read-only readers
        ledger.update(gen['job_id'], status='completed', error='post-read-note')
        self.assertEqual(ledger.get(gen['job_id'])['error'], 'post-read-note')
        self.assertEqual(ledger.jobs('project')[0]['error'], 'post-read-note')


if __name__ == '__main__':
    unittest.main()
