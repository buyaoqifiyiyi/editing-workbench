import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest


LAUNCHER = Path(__file__).resolve().parents[1] / 'adapters/codex/openedit-panels/start.cjs'


@unittest.skipUnless(shutil.which('node'), 'Codex launcher requires Node.js')
class CodexLauncherTests(unittest.TestCase):
    def test_current_engine_supports_panels(self):
        result = subprocess.run(
            ['node', str(LAUNCHER), '--check'],
            env={**os.environ, 'OPENEDIT_ENGINE_PYTHON': sys.executable},
            capture_output=True, encoding='utf-8', timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '')

    def test_old_engine_reports_missing_panels_on_stderr(self):
        result = subprocess.run(
            ['node', '-e', """
const cp = require('node:child_process');
cp.spawnSync = () => ({status: 0, stdout: 'usage: mcp_server.py [--no-release-check]'});
cp.spawn = () => { throw new Error('Old engine should not be started'); };
require(process.argv[1]);
""", str(LAUNCHER)],
            capture_output=True, encoding='utf-8', timeout=20,
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')
        self.assertIn('不支持 --codex-panels', result.stderr)
        self.assertIn('OPENEDIT_ENGINE_PYTHON', result.stderr)
