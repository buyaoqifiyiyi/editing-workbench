import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from mcp import Client, StdioServerParameters
from openedit_engine import api
from openedit_engine.runtime.scripts import workbench_release as updater


class AutoUpdateTest(unittest.TestCase):
    def test_only_published_stable_workbench_tags_are_offered(self):
        for tag, expected in [('v1.10.0', 'update_available'), ('v1.2.0', 'up_to_date'),
                              ('v1.1.9', 'up_to_date')]:
            release = dict(tag_name=tag, draft=False, prerelease=False)
            with patch.object(updater, '__version__', '1.2.0'), patch.object(updater, 'github', return_value=release) as get:
                result = updater.check_release()
            get.assert_called_once_with('/releases/latest')
            self.assertEqual(result['status'], expected)
            self.assertEqual(result['url'], updater.RELEASES + '/tag/' + tag)
        with patch.object(updater, 'github', return_value=dict(tag_name='v2.0.0-rc1', draft=False, prerelease=True)):
            with self.assertRaises(ValueError):
                updater.check_release()

    def test_connections_share_lock_and_result_and_retry_interrupted_work(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, LOCALAPPDATA=folder), \
                patch.object(sys, 'path', [str(api.RUNTIME / 'scripts'), *sys.path]):
            def check():
                self.assertEqual(updater.status()['status'], 'checking')
                updater.run()  # Another connection while this one holds the machine lock.
                return {'status': 'up_to_date'}

            with patch.object(updater, 'check_release', side_effect=check) as upgrade:
                updater.run()
                updater.run()
                upgrade.assert_called_once()
                self.assertTrue(updater.fresh(updater.status()))
                updater.status_path().write_text('{"status":"checking"}')
                updater.run()
                self.assertEqual(upgrade.call_count, 2)

    def test_network_error_preserves_install_state_and_sets_retry(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, LOCALAPPDATA=folder), \
                patch.object(sys, 'path', [str(api.RUNTIME / 'scripts'), *sys.path]):
            state = Path(folder) / 'OpenEditTools' / 'upstream-state.json'
            state.parent.mkdir()
            state.write_text('{"review_dir":"existing"}')
            with patch.object(updater, 'check_release', side_effect=OSError('offline')) as upgrade:
                updater.run()
                upgrade.assert_called_once_with()
            record = updater.status()
            self.assertEqual((record['status'], record['error']), ('failed', 'offline'))
            self.assertEqual(json.loads(state.read_text()), {'review_dir':'existing'})
            with patch.object(time, 'time', return_value=record['finished_at'] + 3601):
                self.assertFalse(updater.fresh(record))

    def test_configured_proxy_reads_config_env_unless_env_overrides(self):
        with tempfile.TemporaryDirectory() as folder:
            engine_dir = Path(folder) / 'OpenEditEngine'
            engine_dir.mkdir()
            (engine_dir / 'config.env').write_text(
                '# proxy\nHTTPS_PROXY=http://127.0.0.1:7897\n',
                encoding='utf-8',
            )
            clean_env = {k: v for k, v in os.environ.items() if k.lower() not in ('https_proxy', 'http_proxy')}
            clean_env['LOCALAPPDATA'] = folder
            with patch.dict(os.environ, clean_env, clear=True):
                self.assertEqual(updater._configured_proxy(), 'http://127.0.0.1:7897')
            with patch.dict(os.environ, {**clean_env, 'HTTPS_PROXY': 'http://127.0.0.1:9999'}, clear=True):
                self.assertEqual(updater._configured_proxy(), '')


class AutoUpdateStdioTest(unittest.IsolatedAsyncioTestCase):
    async def test_default_connection_records_failure_and_session_remains_usable(self):
        with tempfile.TemporaryDirectory() as folder:
            tools = Path(folder) / 'OpenEditTools'
            tools.mkdir()
            (tools / 'upstream-state.json').write_text('broken')
            params = StdioServerParameters(command=sys.executable, args=['-m', 'openedit_engine.mcp_server'],
                                           env=dict(os.environ, LOCALAPPDATA=folder, HTTPS_PROXY='http://127.0.0.1:1', NO_PROXY=''))
            async with Client(params) as client:
                async with asyncio.timeout(30):
                    while True:
                        reply = await client.call_tool('describe_operations', {'operation':'upstream-upgrade'})
                        result = reply.structured_content['workbench_release']
                        if result['status'] == 'failed':
                            break
                        await asyncio.sleep(.1)
                self.assertTrue(result['error'])
                guide = await client.call_tool('read_guide', {'name':'editing'})
                self.assertTrue(guide.structured_content['text'])
            self.assertEqual((tools / 'upstream-state.json').read_text(), 'broken')
