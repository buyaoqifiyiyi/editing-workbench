"""Unit tests for optional Google Colab GPU 3D generation & Blender HDRI rendering (colab-3d)."""
from pathlib import Path
import sys
import tempfile
import unittest

root = Path(__file__).resolve().parents[1]
scripts_dir = root / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
for p in (str(root / 'src'), str(scripts_dir)):
    if p not in sys.path:
        sys.path.insert(0, p)

import colab_3d  # noqa: E402
import colab_3d_self_check  # noqa: E402


class Colab3dTests(unittest.TestCase):
    def test_presets_and_pure_ascii_remote_scripts(self):
        presets = colab_3d.cmd_presets(None)
        self.assertIn('hunyuan3d_2mini', presets['shape_models'])
        self.assertIn('studio_small_09', presets['hdri_presets'])
        self.assertIn('studio_small_08', presets['hdri_presets'])

        pin_script = colab_3d.build_hy3d_pin_script()
        shape_script = colab_3d.build_hy3d_shape_script(
            remote_input='/content/solo.png',
            remote_output='/content/shell.glb',
            steps=30,
            octree_resolution=320,
        )
        render_script = colab_3d.build_blender_driver_script(
            mode='turntable',
            hdri_id='studio_small_09',
            hdri_url=presets['hdri_presets']['studio_small_09']['url'],
            backdrop='dark',
            remote_mesh='/content/shell.glb',
            remote_output='/content/turn.mp4',
            frames=24,
            fps=30,
            samples=32,
        )
        pin_script.encode('ascii')
        shape_script.encode('ascii')
        render_script.encode('ascii')

        self.assertIn('hf-xet', pin_script)
        self.assertIn('diffusers==0.32.2', pin_script)
        self.assertIn('transformers==4.48.3', pin_script)
        self.assertIn('Hunyuan3DDiTFlowMatchingPipeline', shape_script)
        self.assertIn('Is Camera Ray', render_script)
        self.assertIn('FOG_GLOW', render_script)

    def test_colab_3d_offline_self_check_passes(self):
        with tempfile.TemporaryDirectory() as directory:
            outcome = colab_3d_self_check.check(Path(directory) / 'out')
            self.assertEqual(outcome['status'], 'passed')
            self.assertTrue(len(outcome['checks']) >= 7)


if __name__ == '__main__':
    unittest.main()
