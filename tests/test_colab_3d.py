"""Unit tests for optional Google Colab GPU 3D generation & Blender HDRI rendering (colab-3d)."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image

root = Path(__file__).resolve().parents[1]
scripts_dir = root / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
for p in (str(root / 'src'), str(scripts_dir)):
    if p not in sys.path:
        sys.path.insert(0, p)

import blender_backend  # noqa: E402
import colab_3d  # noqa: E402
import colab_3d_self_check  # noqa: E402
import runtime_paths  # noqa: E402


class Colab3dTests(unittest.TestCase):
    def test_presets_and_pure_ascii_remote_scripts(self):
        presets = colab_3d.cmd_presets(None)
        self.assertEqual(presets['blender_version'], '5.2.3')
        self.assertIn('hunyuan3d_2mini', presets['shape_models'])
        self.assertIn('studio_small_09', presets['hdri_presets'])
        self.assertIn('studio_small_08', presets['hdri_presets'])
        self.assertIn('transparent', presets['backdrops'])
        self.assertIn('blend', presets['render_modes'])
        self.assertIn('mov', presets['formats'])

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
        blend_skill_script = colab_3d.build_blender_driver_script(
            mode='blend',
            hdri_id='studio_small_09',
            hdri_url=presets['hdri_presets']['studio_small_09']['url'],
            backdrop='transparent',
            remote_blend='/content/scene.blend',
            skill='blender-lighting-lookdev',
            skill_script='turntable.py',
            script_args=['--frames', '12'],
            remote_output='/content/turn.mov',
            out_format='mov',
            frames=12,
        )
        exec_script = colab_3d.build_blender_exec_script(
            skill='blender-core',
            skill_script='env_report.py',
            remote_blend='/content/scene.blend',
            remote_save_blend='/content/out.blend',
            script_args=['--objects', 'Hero'],
        )
        for script_text in (pin_script, shape_script, render_script, blend_skill_script, exec_script):
            script_text.encode('ascii')

        self.assertIn('hf-xet', pin_script)
        self.assertIn('diffusers==0.32.2', pin_script)
        self.assertIn('transformers==4.48.3', pin_script)
        self.assertIn('Hunyuan3DDiTFlowMatchingPipeline', shape_script)
        self.assertIn('Is Camera Ray', render_script)
        self.assertIn('compositing_node_group', render_script)
        self.assertIn('Fog Glow', render_script)
        self.assertIn('blender-5.2.3-linux-x64.tar.xz', render_script)
        self.assertIn('EL4CTEO/blender-skills.git', blend_skill_script)
        self.assertIn('prores_ks', blend_skill_script)
        self.assertIn('@@JSON@@', exec_script)

    def test_colab_3d_offline_self_check_passes(self):
        with tempfile.TemporaryDirectory() as directory:
            outcome = colab_3d_self_check.check(Path(directory) / 'out')
            self.assertEqual(outcome['status'], 'passed')
            self.assertTrue(len(outcome['checks']) >= 8)

    def test_remote_blender_52_scripts_execute_cleanly_on_local_blender_52(self):
        exe = runtime_paths.discover_blender_exe()
        if exe is None:
            self.skipTest('Blender executable not installed locally')
        _, ver = blender_backend._probe_blender_version(exe)
        if not ver or ver < (5, 2, 0):
            self.skipTest(f'Blender >= 5.2 required, found {ver}')

        no_win = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        with tempfile.TemporaryDirectory(prefix='oe-c3d-live52-') as tmp:
            root_dir = Path(tmp)
            glb_path = root_dir / 'cube.glb'
            blend_path = root_dir / 'scene.blend'
            prep_py = root_dir / 'prep_assets.py'
            prep_py.write_text(
                'import bpy, sys\n'
                'glb_out, blend_out = sys.argv[sys.argv.index("--") + 1:][:2]\n'
                'bpy.ops.wm.read_factory_settings(use_empty=True)\n'
                'bpy.ops.mesh.primitive_cube_add(size=1.2)\n'
                'bpy.ops.export_scene.gltf(filepath=glb_out, export_format="GLB")\n'
                'cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))\n'
                'cam.location = (0.0, -4.5, 1.2)\n'
                'cam.rotation_euler = (-cam.location).to_track_quat("-Z", "Y").to_euler()\n'
                'bpy.context.scene.collection.objects.link(cam)\n'
                'bpy.context.scene.camera = cam\n'
                'sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", type="SUN"))\n'
                'bpy.context.scene.collection.objects.link(sun)\n'
                'bpy.ops.wm.save_as_mainfile(filepath=blend_out)\n',
                encoding='utf-8',
            )
            subprocess.run(
                [str(exe), '-b', '--factory-startup', '--python-exit-code', '1',
                 '-P', str(prep_py), '--', str(glb_path), str(blend_path)],
                check=True, capture_output=True, text=True, timeout=120, creationflags=no_win,
            )

            env_png = root_dir / 'env.png'
            Image.new('RGB', (16, 8), (180, 190, 210)).save(env_png)

            hdri_script = root_dir / 'hdri_render.py'
            hdri_script.write_text(colab_3d._builtin_hdri_render_script(), encoding='ascii')
            prev_png = root_dir / 'hdri_preview.png'
            subprocess.run(
                [str(exe), '-b', '--factory-startup', '--python-exit-code', '1',
                 '-P', str(hdri_script), '--',
                 '--mesh', str(glb_path), '--hdri', str(env_png), '--out', str(prev_png),
                 '--mode', 'preview', '--backdrop', 'dark', '--engine', 'eevee',
                 '--samples', '8', '--width', '320', '--height', '180'],
                check=True, capture_output=True, text=True, timeout=120, creationflags=no_win,
            )
            with Image.open(prev_png) as img:
                self.assertEqual(img.size, (320, 180))

            blend_script = root_dir / 'blend_render.py'
            blend_script.write_text(colab_3d._blend_file_render_script(), encoding='ascii')
            blend_png = root_dir / 'blend_preview.png'
            subprocess.run(
                [str(exe), '-b', '--factory-startup', '--python-exit-code', '1',
                 '-P', str(blend_script), '--',
                 '--blend', str(blend_path), '--out', str(blend_png),
                 '--frames-dir', str(root_dir / 'frames'), '--is-still',
                 '--backdrop', 'transparent', '--engine', 'eevee',
                 '--samples', '8', '--width', '320', '--height', '180'],
                check=True, capture_output=True, text=True, timeout=120, creationflags=no_win,
            )
            with Image.open(blend_png) as img:
                self.assertEqual((img.mode, img.size), ('RGBA', (320, 180)))


if __name__ == '__main__':
    unittest.main()
