"""Self-check for blender_backend: status, isolated blender-skills, dry-run, overlay ProRes 4444 + cache, and render-glb."""
import argparse
import os
from pathlib import Path
import subprocess

import blender_backend
import runtime_core as core
import runtime_paths

_MINI_SCENE = '''import bpy, math

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
bpy.ops.mesh.primitive_cube_add(size=1.2, location=(0.0, 0.0, 0.0))
cube = bpy.context.active_object
cube.rotation_euler = (0.3, 0.4, 0.2)

cam_data = bpy.data.cameras.new("Cam")
cam = bpy.data.objects.new("Cam", cam_data)
cam.location = (0.0, -4.5, 1.4)
direction = -cam.location
cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
scene.collection.objects.link(cam)
scene.camera = cam

ldata = bpy.data.lights.new("Key", type="SUN")
ldata.energy = 2.5
light = bpy.data.objects.new("Key", ldata)
light.rotation_euler = (0.6, 0.2, 0.5)
scene.collection.objects.link(light)
'''

_EXPORT_GLB_EXPR = '''import bpy, sys
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2, radius=1.0)
bpy.ops.export_scene.gltf(filepath=sys.argv[sys.argv.index("--") + 1], export_format="GLB")
'''


def check(root):
    root.mkdir(parents=True, exist_ok=False)
    status_rep = blender_backend.cmd_status(argparse.Namespace(probe_gpu=False))
    assert status_rep['status'] in ('ready', 'degraded', 'unavailable')

    skills_rep = blender_backend.cmd_skills(argparse.Namespace(query=None, limit=50))
    skills_checked = False
    if skills_rep['status'] == 'ok':
        assert skills_rep['total'] >= 1
        first_skill = skills_rep['skills'][0]['name']
        read_rep = blender_backend.cmd_read_skill(
            argparse.Namespace(name=first_skill, reference=None, max_chars=2000)
        )
        assert read_rep['status'] == 'ok' and read_rep['text']
        skills_checked = True

    scene_py = root / 'mini_scene.py'
    scene_py.write_text(_MINI_SCENE, encoding='utf-8')
    dry_rep = blender_backend.cmd_render(argparse.Namespace(
        blend=None, script=str(scene_py), out=str(root / 'dry_out'),
        width=320, height=180, fps=24.0, duration=None, frames=2, frame_start=1,
        engine='eevee', samples=8, transparent=True, preview_frame=None,
        preview_only=False, draft=False, params_json=None, timeout=120, dry_run=True,
    ))
    assert dry_rep['status'] == 'dry_run'
    assert dry_rep['planned_output'].endswith('render_rgba.mov')

    exe = runtime_paths.discover_blender_exe()
    live_overlay = False
    live_cache_hit = False
    live_glb_preview = False
    if exe is not None and status_rep['compatible_5_2_plus']:
        spec = {
            'name': 'self_check_cube',
            'backend': 'blender',
            'start': 0.0,
            'duration': 0.1,
            'width': 320,
            'height': 180,
            'fps': 20.0,
            'engine': 'eevee',
            'samples': 8,
            'transparent': True,
            'script': str(scene_py),
        }
        cache_dir = root / 'overlay_cache'
        ov1 = blender_backend.build_overlay(
            spec, root / 'ov_1', width=320, height=180, fps=20.0,
            render_video=True, draft=False, use_cache=True, cache_dir=cache_dir,
        )
        assert ov1['status'] == 'passed'
        assert ov1['overlay_video']['pix_fmt'] == 'yuva444p12le'
        assert ov1['overlay_video']['strict_decode'] == 'passed'
        live_overlay = True

        ov2 = blender_backend.build_overlay(
            spec, root / 'ov_2', width=320, height=180, fps=20.0,
            render_video=True, draft=False, use_cache=True, cache_dir=cache_dir,
        )
        assert ov2['cache']['hit'] is True
        live_cache_hit = True

        glb_path = root / 'sample_asset.glb'
        subprocess.run(
            [str(exe), '-b', '--factory-startup', '--python-exit-code', '1',
             '--python-expr', _EXPORT_GLB_EXPR, '--', str(glb_path)],
            check=True, capture_output=True, text=True, timeout=120,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
        glb_rep = blender_backend.cmd_render_glb(argparse.Namespace(
            mesh=str(glb_path), out=str(root / 'glb_preview'),
            mode='preview', backdrop='transparent', hdri='none', material='ceramic_white',
            smooth=True, engine='eevee', samples=8, width=320, height=180, fps=24.0,
            duration=None, frames=1, rot_x=0.0, rot_y=0.0, rot_z=0.0,
            camera_distance=5.5, camera_elevation=0.75, lens=52.0,
            draft=False, timeout=120, dry_run=False,
        ))
        assert glb_rep['status'] == 'passed'
        assert Path(glb_rep['provenance']).is_file()
        live_glb_preview = True

    return {
        'status': 'passed',
        'blender_available': status_rep['available'],
        'compatible_5_2_plus': status_rep['compatible_5_2_plus'],
        'skills_checked': skills_checked,
        'skills_count': status_rep['skills_count'],
        'dry_run_verified': True,
        'live_overlay_verified': live_overlay,
        'live_cache_hit_verified': live_cache_hit,
        'live_glb_preview_verified': live_glb_preview,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(argv)
    core.emit(check(args.out.resolve()))


if __name__ == '__main__':
    main()
