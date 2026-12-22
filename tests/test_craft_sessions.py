import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from mcp_types import CallToolResult, TextContent

from openedit_engine.craft_sessions import CraftSessions
from openedit_engine import software_detection


class CraftSessionLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.registry = CraftSessions()
        self.client = MagicMock()
        self.client.server_info.name = 'filmcraft'
        self.client.server_info.version = 'test'
        self.client.call_tool = AsyncMock()
        self.enterContext(patch('openedit_engine.craft_sessions.Client', return_value=self.client))
        self.enterContext(patch('openedit_engine.craft_sessions.craft_session_command', return_value=['native', 'mcp']))
        self.addAsyncCleanup(self.registry.shutdown)

    async def test_failed_open_releases_session(self):
        self.client.__aenter__.side_effect = ValueError('native initialization failed')
        with self.assertRaisesRegex(ValueError, 'initialization failed'):
            await self.registry.open('filmcraft', None)
        self.assertFalse(self.registry.sessions)

    async def test_wrong_binary_is_closed_at_handshake(self):
        with self.assertRaisesRegex(ValueError, 'Expected effectcraft'):
            await self.registry.open('effectcraft', None)
        self.client.__aexit__.assert_awaited_once()
        self.assertFalse(self.registry.sessions)

    async def test_refused_desktop_probe_does_not_leave_a_session(self):
        self.client.call_tool.return_value = CallToolResult(
            is_error=True, content=[TextContent(text='cannot reach desktop')])
        with self.assertRaisesRegex(ValueError, 'desktop bridge.*cannot reach desktop'):
            await self.registry.open('filmcraft', None, bridge_port=9234)
        self.client.call_tool.assert_awaited_once_with('ui_inspect', {})
        self.client.__aexit__.assert_awaited_once()
        self.assertFalse(self.registry.sessions)

    async def test_session_serializes_calls_and_shutdown_interrupts_live_request(self):
        running = asyncio.Event()
        disconnected = asyncio.Event()

        async def edit(*_):
            running.set()
            await disconnected.wait()
            raise ConnectionError('closed')

        async def disconnect(*_):
            disconnected.set()

        self.client.call_tool.side_effect = edit
        self.client.__aexit__.side_effect = disconnect
        session_id = (await self.registry.open('filmcraft', None))['session_id']
        first = asyncio.create_task(self.registry.use(session_id, 'command_run', {}))
        await running.wait()
        queued = asyncio.create_task(self.registry.use(session_id, 'project_inspect', {}))
        await asyncio.sleep(0)
        self.client.call_tool.assert_awaited_once()
        await self.registry.shutdown()
        outcomes = await asyncio.gather(first, queued, return_exceptions=True)
        self.assertIsInstance(outcomes[0], ConnectionError)
        self.assertIsInstance(outcomes[1], ValueError)
        self.client.__aexit__.assert_awaited_once()
        self.client.call_tool.assert_awaited_once()

    async def test_partial_native_batch_keeps_evidence_and_marks_error(self):
        session_id = (await self.registry.open('filmcraft', None))['session_id']
        evidence = '{"completed":1,"failed":1}'
        self.client.call_tool.return_value = CallToolResult(content=[TextContent(text=evidence)])
        result = await self.registry.use(session_id, 'command_batch', {'steps': []})
        self.assertTrue(result.is_error)
        self.assertEqual(result.content[0].text, evidence)
        with self.assertRaisesRegex(ValueError, 'bridge_port'):
            await self.registry.use(session_id, 'ui_click', {})
        await self.registry.close(session_id)
        with self.assertRaisesRegex(ValueError, 'closed'):
            await self.registry.use(session_id, 'command_run', {})


class EffectCraftHeadlessArgsTests(unittest.TestCase):
    def test_effectcraft_headless_mcp_args_gates_on_version(self):
        with tempfile.TemporaryDirectory() as folder:
            cli = Path(folder) / 'effectcraft-cli.exe'
            cli.write_bytes(b'fixture')
            with patch.object(software_detection, '_cached_cli_version', return_value='0.27.0'), \
                    patch.object(software_detection, '_effectcraft_automation_roots', return_value=['C:\\']):
                self.assertEqual(
                    software_detection.effectcraft_headless_mcp_args(cli),
                    ['mcp', '--headless', '--automation-write-root', 'C:\\'],
                )
                self.assertEqual(
                    software_detection.effectcraft_headless_mcp_args(cli, autosave=True),
                    ['mcp', '--headless', '--autosave', '--automation-write-root', 'C:\\'],
                )
            with patch.object(software_detection, '_cached_cli_version', return_value='0.26.0'):
                self.assertEqual(software_detection.effectcraft_headless_mcp_args(cli), ['mcp'])
                self.assertEqual(software_detection.effectcraft_headless_mcp_args(cli, autosave=True), ['mcp', '--autosave'])
            self.assertEqual(software_detection.effectcraft_headless_mcp_args('ec-cli'), ['mcp'])
