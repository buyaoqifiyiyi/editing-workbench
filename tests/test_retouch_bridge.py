import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from PIL import Image

from openedit_engine import api
from openedit_engine.runtime.scripts import extensions, retouch_bridge
import runtime_core as core


class RetouchBridgeE2ETests(unittest.TestCase):
    def test_companion_status_and_list_state(self):
        st = retouch_bridge.bridge_status()
        self.assertTrue(st['ok'])
        self.assertIn('ready', st)

        state = extensions.list_state(include_release=False)
        companions = state.get('companions', [])
        ps = next((c for c in companions if c.get('id') == 'retouch-workbench'), None)
        self.assertIsNotNone(ps)
        if not (st['retouch_plugin_installed'] and st['retouch_python'] and st['photocraft_cli']):
            self.skipTest('Retouch Workbench companion not fully installed on this host')

        self.assertTrue(st['ready'])
        self.assertGreaterEqual(len(st['cinema_luts']), 1)
        self.assertTrue(ps['installed'])
        self.assertTrue(ps['ready'])

    def test_ps_to_video_pcraft_handoff_e2e(self):
        with tempfile.TemporaryDirectory(prefix='oe-ps2vid-') as tmp:
            root = Path(tmp)
            pcraft_src = api.RUNTIME / 'fixtures' / 'two-layers.pcraft'
            pcraft_copy = root / 'two-layers.pcraft'
            shutil.copy2(pcraft_src, pcraft_copy)

            still = root / 'still.png'
            Image.new('RGB', (32, 24), (180, 30, 30)).save(still, 'PNG')
            lut = root / 'grade.cube'
            lut.write_text('LUT_3D_SIZE 2\n0 0 0\n1 0 0\n0 1 0\n1 1 0\n0 0 1\n1 0 1\n0 1 1\n1 1 1\n', encoding='utf-8')

            manifest = root / 'handoff-manifest.json'
            manifest.write_text(json.dumps({
                'schemaVersion': 'workbench-handoff.v1',
                'handoffId': 'retouch-e2e-001',
                'direction': 'retouch_to_video',
                'sourceWorkbench': 'retouch-workbench',
                'targetWorkbench': 'editing-workbench',
                'intent': 'pcraft_overlay',
                'assets': {
                    'pcraftProject': str(pcraft_copy),
                    'primaryImage': str(still),
                    'lutCube': str(lut),
                },
            }), encoding='utf-8')

            out_dir = root / 'imported'
            res = retouch_bridge.import_handoff(manifest, out_dir, import_as='composition')
            self.assertTrue(res['ok'])
            ec = res['effectcraft']
            self.assertIsNotNone(ec)
            self.assertEqual(ec['layers'], ['Badge', 'Background'])
            self.assertTrue(Path(ec['ecproj']).is_file())
            self.assertTrue(Path(ec['preview_png']).is_file())
            self.assertGreater(Path(ec['preview_png']).stat().st_size, 0)
            self.assertIn('lut', res['edit_plan_snippets'])
            self.assertTrue(Path(res['report_path']).is_file())

    def test_video_to_ps_extract_frame_and_import_e2e(self):
        retouch_py = Path(os.environ.get('LOCALAPPDATA', '')) / 'RetouchTools' / 'venv' / 'Scripts' / 'python.exe'
        if not retouch_py.is_file():
            self.skipTest('RetouchTools venv python not present')

        with tempfile.TemporaryDirectory(prefix='oe-vid2ps-') as tmp:
            root = Path(tmp)
            video = root / 'sample.mp4'
            core.run([
                core.tool('ffmpeg'),
                '-y', '-f', 'lavfi', '-i', 'color=c=0x336699:s=160x90:d=1:r=25',
                '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(video),
            ])
            extract_dir = root / 'handoff_out'
            ext_res = retouch_bridge.extract_frame_for_retouch(
                video, 0.4, extract_dir, intent='i2v_keyframe', notes='Hero frame',
            )
            self.assertTrue(ext_res['ok'])
            self.assertTrue(Path(ext_res['frame_path']).is_file())
            self.assertTrue(Path(ext_res['manifest_path']).is_file())

            work_dir = root / 'ps_work'
            proc = subprocess.run(
                [str(retouch_py), '-m', 'retouch_engine.handoff', 'import',
                 '--manifest', ext_res['manifest_path'], '--work-dir', str(work_dir)],
                capture_output=True, text=True, encoding='utf-8', check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            imp = json.loads(proc.stdout)
            self.assertTrue(imp['ok'])
            self.assertTrue(imp['sourceReadOnly'])
            self.assertEqual(imp['imageProbe']['format'], 'PNG')
            self.assertEqual((imp['imageProbe']['width'], imp['imageProbe']['height']), (160, 90))


if __name__ == '__main__':
    unittest.main()
