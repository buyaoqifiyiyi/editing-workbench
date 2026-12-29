"""Unit and optional live smoke tests for local Blender (>=5.2) backend and EL4CTEO/blender-skills."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1] / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import blender_backend  # noqa: E402
import runtime_core as core  # noqa: E402
import runtime_paths  # noqa: E402


_MINI_PY = '''import bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
bpy.ops.mesh.primitive_cube_add(size=1.0)
cam_data = bpy.data.cameras.new("Cam")
cam = bpy.data.objects.new("Cam", cam_data)
cam.location = (0.0, -4.0, 1.2)
cam.rotation_euler = (-cam.location).to_track_quat("-Z", "Y").to_euler()
scene.collection.objects.link(cam)
scene.camera = cam
ldata = bpy.data.lights.new("Sun", type="SUN")
light = bpy.data.objects.new("Sun", ldata)
scene.collection.objects.link(light)
'''


def _create_fake_skills_tree(root):
    skills_root = root / 'blender-skills' / 'skills'
    core_dir = skills_root / 'blender-core'
    (core_dir / 'scripts').mkdir(parents=True)
    (core_dir / 'references').mkdir(parents=True)
    (core_dir / 'SKILL.md').write_text(
        '---\nname: blender-core\ndescription: Core API rules\n---\n# Core\n', encoding='utf-8'
    )
    (core_dir / 'references' / 'api-changes-5x.md').write_text('# 5.x API\n', encoding='utf-8')
    (core_dir / 'scripts' / '_bpyx.py').write_text('MARK = "@@JSON@@"\n', encoding='utf-8')
    (core_dir / 'scripts' / 'env_report.py').write_text('print("ok")\n', encoding='utf-8')

    light_dir = skills_root / 'blender-lighting-lookdev'
    (light_dir / 'scripts').mkdir(parents=True)
    (light_dir / 'SKILL.md').write_text(
        '---\nname: blender-lighting-lookdev\ndescription: Studio lighting and turntables\n---\n# Light\n',
        encoding='utf-8',
    )
    (light_dir / 'scripts' / 'turntable.py').write_text('print("tt")\n', encoding='utf-8')
    return skills_root


class BlenderBackendUnitTests(unittest.TestCase):
    def test_discovery_and_status_compat(self):
        with tempfile.TemporaryDirectory(prefix='oe-bl-disc-') as tmp:
            root = Path(tmp)
            fake_exe = root / 'Blender 5.2' / 'blender.exe'
            fake_exe.parent.mkdir(parents=True)
            fake_exe.write_text('exe', encoding='utf-8')
            skills_root = _create_fake_skills_tree(root)

            with patch.dict(os.environ, {
                'OPENEDIT_BLENDER_EXE': str(fake_exe),
                'OPENEDIT_BLENDER_SKILLS_DIR': str(skills_root.parent),
            }):
                self.assertEqual(runtime_paths.discover_blender_exe(), fake_exe.resolve())
                self.assertEqual(runtime_paths.discover_blender_skills_dir(), skills_root.resolve())

                with patch.object(blender_backend, '_probe_blender_version', return_value=('Blender 5.2.2 LTS', (5, 2, 2))):
                    st_ok = blender_backend.cmd_status(argparse.Namespace(probe_gpu=False))
                self.assertEqual(st_ok['status'], 'ready')
                self.assertTrue(st_ok['compatible_5_2_plus'])
                self.assertEqual(st_ok['skills_count'], 2)

                with patch.object(blender_backend, '_probe_blender_version', return_value=('Blender 4.2.3', (4, 2, 3))):
                    st_old = blender_backend.cmd_status(argparse.Namespace(probe_gpu=False))
                self.assertEqual(st_old['status'], 'degraded')
                self.assertFalse(st_old['compatible_5_2_plus'])

            with patch.object(runtime_paths, 'discover_blender_exe', return_value=None), \
                 patch.object(runtime_paths, 'discover_blender_skills_dir', return_value=None):
                st_missing = blender_backend.cmd_status(argparse.Namespace(probe_gpu=False))
            self.assertEqual(st_missing['status'], 'unavailable')
            self.assertFalse(st_missing['available'])

    def test_discover_blender_exe_supports_official_blender_path_and_precedence(self):
        with tempfile.TemporaryDirectory(prefix='oe-bl-env-') as tmp:
            root = Path(tmp)
            p_explicit = root / 'explicit' / 'blender.exe'
            p_oe = root / 'oe' / 'blender.exe'
            p_legacy = root / 'legacy' / 'blender.exe'
            p_official = root / 'official' / 'blender.exe'
            for p in (p_explicit, p_oe, p_legacy, p_official):
                p.parent.mkdir(parents=True)
                p.write_text('exe', encoding='utf-8')

            with patch.dict(os.environ, {'BLENDER_PATH': str(p_official)}, clear=True):
                self.assertEqual(runtime_paths.discover_blender_exe(), p_official.resolve())
                self.assertEqual(runtime_paths.discover_blender_exe(str(p_explicit)), p_explicit.resolve())
            with patch.dict(os.environ, {'BLENDER_EXE': str(p_legacy), 'BLENDER_PATH': str(p_official)}, clear=True):
                self.assertEqual(runtime_paths.discover_blender_exe(), p_legacy.resolve())
            with patch.dict(
                os.environ,
                {
                    'OPENEDIT_BLENDER_EXE': str(p_oe),
                    'BLENDER_EXE': str(p_legacy),
                    'BLENDER_PATH': str(p_official),
                },
                clear=True,
            ):
                self.assertEqual(runtime_paths.discover_blender_exe(), p_oe.resolve())
                self.assertEqual(runtime_paths.discover_blender_exe(str(p_explicit)), p_explicit.resolve())

    def test_skills_search_and_read_skill_safety(self):
        with tempfile.TemporaryDirectory(prefix='oe-bl-sk-') as tmp:
            skills_root = _create_fake_skills_tree(Path(tmp))
            with patch.object(runtime_paths, 'discover_blender_skills_dir', return_value=skills_root):
                all_rep = blender_backend.cmd_skills(argparse.Namespace(query=None, limit=20))
                self.assertEqual(all_rep['total'], 2)
                filt = blender_backend.cmd_skills(argparse.Namespace(query='turntable lighting', limit=20))
                self.assertEqual([s['name'] for s in filt['skills']], ['blender-lighting-lookdev'])

                rd = blender_backend.cmd_read_skill(
                    argparse.Namespace(name='blender-core', reference='api-changes-5x', max_chars=2000)
                )
                self.assertEqual(rd['status'], 'ok')
                self.assertIn('5.x API', rd['text'])
                self.assertIn('env_report.py', rd['scripts'])
                self.assertNotIn('_bpyx.py', rd['scripts'])

                for bad_name in ('../etc', 'not-blender-prefix', 'blender-missing'):
                    with self.assertRaises(ValueError):
                        blender_backend.cmd_read_skill(
                            argparse.Namespace(name=bad_name, reference=None, max_chars=2000)
                        )

    def test_exec_json_parsing_and_dry_run(self):
        with tempfile.TemporaryDirectory(prefix='oe-bl-exec-') as tmp:
            root = Path(tmp)
            skills_root = _create_fake_skills_tree(root)
            fake_exe = root / 'blender.exe'
            fake_exe.write_text('exe', encoding='utf-8')
            with patch.object(runtime_paths, 'discover_blender_skills_dir', return_value=skills_root), \
                 patch.object(runtime_paths, 'discover_blender_exe', return_value=fake_exe):
                dry = blender_backend.cmd_exec(argparse.Namespace(
                    skill='blender-core', script='env_report.py', blend=None, save=None,
                    args_json='{"objects":["Cube"]}', timeout=60, dry_run=True,
                ))
                self.assertEqual(dry['status'], 'dry_run')
                self.assertIn('--objects', dry['planned_command'])

                class Done:
                    returncode = 0
                    stdout = 'Noise\n@@JSON@@{"ok":true,"blender":"5.2.2 LTS"}\n'
                    stderr = ''

                with patch.object(blender_backend, '_run_blender', return_value=Done()):
                    res = blender_backend.cmd_exec(argparse.Namespace(
                        skill='blender-core', script='env_report', blend=None, save=None,
                        args_json=None, timeout=60, dry_run=False,
                    ))
                self.assertEqual(res['status'], 'passed')
                self.assertEqual(res['result']['blender'], '5.2.2 LTS')

    def test_render_and_render_glb_dry_run_and_validation(self):
        with tempfile.TemporaryDirectory(prefix='oe-bl-dry-') as tmp:
            root = Path(tmp)
            sc = root / 'scene.py'
            sc.write_text('import bpy\n', encoding='utf-8')
            glb = root / 'hero.glb'
            glb.write_bytes(b'glTF')
            with patch.object(runtime_paths, 'discover_blender_exe', return_value=None):
                rn = blender_backend.cmd_render(argparse.Namespace(
                    blend=None, script=str(sc), out=str(root / 'rn_out'),
                    width=1280, height=720, fps=30.0, duration=2.0, frames=None, frame_start=1,
                    engine='eevee', samples=16, transparent=True, preview_frame=None,
                    preview_only=False, draft=True, params_json=None, timeout=120, dry_run=True,
                ))
                self.assertEqual(rn['status'], 'dry_run')
                self.assertEqual(rn['width'], 640)
                self.assertTrue(rn['planned_output'].endswith('render_rgba.mov'))

                gb = blender_backend.cmd_render_glb(argparse.Namespace(
                    mesh=str(glb), out=str(root / 'gb_out'),
                    mode='turntable', backdrop='transparent', hdri='none', material='keep',
                    smooth=True, engine='auto', samples=32, width=1920, height=1080, fps=30.0,
                    duration=None, frames=24, rot_x=0.0, rot_y=0.0, rot_z=0.0,
                    camera_distance=6.2, camera_elevation=0.75, lens=52.0,
                    draft=False, timeout=120, dry_run=True,
                ))
                self.assertEqual(gb['status'], 'dry_run')
                self.assertTrue(gb['planned_output'].endswith('turntable_rgba.mov'))

            with self.assertRaises(ValueError):
                blender_backend.cmd_render_glb(argparse.Namespace(
                    mesh=str(glb), out=str(root / 'bad_hdr'),
                    mode='preview', backdrop='dark', hdri='nonexistent_preset', material='keep',
                    smooth=True, engine='auto', samples=16, width=640, height=360, fps=30.0,
                    duration=None, frames=1, rot_x=0.0, rot_y=0.0, rot_z=0.0,
                    camera_distance=6.2, camera_elevation=0.75, lens=52.0,
                    draft=False, timeout=120, dry_run=True,
                ))

    def test_validate_overlay_spec_and_mocked_cache(self):
        with tempfile.TemporaryDirectory(prefix='oe-bl-ov-') as tmp:
            root = Path(tmp)
            glb = root / 'model.glb'
            glb.write_bytes(b'glTF')
            spec = {
                'name': 'hero_3d',
                'backend': 'blender',
                'duration': 1.0,
                'glb': 'model.glb',
                'hdri': 'none',
            }
            norm = blender_backend.validate_overlay_spec(dict(spec), base_dir=root)
            self.assertEqual(norm['glb'], str(glb.resolve()))
            self.assertTrue(norm['transparent'])

            for bad in (
                {'backend': 'blender', 'duration': 1.0},
                {'backend': 'blender', 'duration': 1.0, 'glb': str(glb), 'blend': str(glb)},
                {'backend': 'blender', 'duration': 1.0, 'glb': str(glb), 'layers': []},
                {'backend': 'blender', 'duration': 1.0, 'glb': str(glb), 'html': '<div></div>'},
            ):
                with self.assertRaises(ValueError):
                    blender_backend.validate_overlay_spec(dict(bad), base_dir=root)

            fake_exe = root / 'blender.exe'
            fake_exe.write_text('exe', encoding='utf-8')
            cache_dir = root / 'cache'

            class DoneOk:
                returncode = 0
                stdout = '@@JSON@@{"ok":true,"engine_used":"BLENDER_EEVEE"}\n'
                stderr = ''

            def fake_run_blender(cmd, **_kwargs):
                driver = Path(cmd[cmd.index('-P') + 1])
                text = driver.read_text(encoding='utf-8')
                raw_cfg = text.split('CFG = json.loads(', 1)[1].splitlines()[0].rstrip(')')
                fdir = Path(json.loads(json.loads(raw_cfg))['frames_dir'])
                fdir.mkdir(parents=True, exist_ok=True)
                for i in range(1, 5):
                    Image.new('RGBA', (320, 180), (10, 120, 200, 180)).save(fdir / f'frame_{i:04d}.png')
                return DoneOk()

            def fake_encode(frames_dir, out_video, *, fps, transparent, preview_png, preview_index, timeout=300):
                Path(out_video).write_bytes(b'prores4444')
                Image.new('RGBA', (320, 180), (10, 120, 200, 180)).save(preview_png)
                return {'pix_fmt': 'yuva444p12le', 'video_codec': 'prores', 'has_alpha': True}

            with patch.object(runtime_paths, 'discover_blender_exe', return_value=fake_exe), \
                 patch.object(blender_backend, '_probe_blender_version', return_value=('Blender 5.2.2 LTS', (5, 2, 2))), \
                 patch.object(blender_backend, '_run_blender', side_effect=fake_run_blender), \
                 patch.object(blender_backend, '_encode_sequence_and_verify', side_effect=fake_encode):
                r1 = blender_backend.build_overlay(
                    dict(spec), root / 'ov1', width=320, height=180, fps=20.0,
                    base_dir=root, use_cache=True, cache_dir=cache_dir,
                )
                self.assertEqual(r1['status'], 'passed')
                self.assertFalse(r1['cache']['hit'])
                self.assertTrue(r1['cache']['stored'])

                with patch.object(blender_backend, '_run_blender', side_effect=AssertionError('cache miss!')):
                    r2 = blender_backend.build_overlay(
                        dict(spec), root / 'ov2', width=320, height=180, fps=20.0,
                        base_dir=root, use_cache=True, cache_dir=cache_dir,
                    )
                self.assertTrue(r2['cache']['hit'])
                self.assertTrue(Path(r2['overlay_video']['path']).is_file())

    def test_live_blender_overlay_smoke_when_available(self):
        exe = runtime_paths.discover_blender_exe()
        if exe is None:
            self.skipTest('Blender executable not installed locally')
        _, ver = blender_backend._probe_blender_version(exe)
        if not ver or ver < (5, 2, 0):
            self.skipTest(f'Blender >= 5.2 required, found {ver}')
        with tempfile.TemporaryDirectory(prefix='oe-bl-live-') as tmp:
            root = Path(tmp)
            sc = root / 'mini.py'
            sc.write_text(_MINI_PY, encoding='utf-8')
            cache_dir = root / 'cache'
            spec = {
                'name': 'live_cube',
                'backend': 'blender',
                'duration': 0.1,
                'engine': 'eevee',
                'samples': 8,
                'transparent': True,
                'script': str(sc),
            }
            r1 = blender_backend.build_overlay(
                dict(spec), root / 'out1', width=320, height=180, fps=20.0,
                use_cache=True, cache_dir=cache_dir,
            )
            self.assertEqual(r1['status'], 'passed')
            self.assertEqual(r1['overlay_video']['pix_fmt'], 'yuva444p12le')
            r2 = blender_backend.build_overlay(
                dict(spec), root / 'out2', width=320, height=180, fps=20.0,
                use_cache=True, cache_dir=cache_dir,
            )
            self.assertTrue(r2['cache']['hit'])


if __name__ == '__main__':
    unittest.main()
