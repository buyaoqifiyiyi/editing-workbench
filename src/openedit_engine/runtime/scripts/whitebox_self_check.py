"""Offline self-check for whitebox live-action mannequin & scene.json previs workbench."""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace as Args

import runtime_core as core
import whitebox


def check(root):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    checks = []

    # 1. Scaffold all 3 starter templates and verify 0-red geometric probe
    for tpl in ('multicam', 'topdown_formation', 'photo_corridor'):
        sc_path = root / f'{tpl}.json'
        sc_res = whitebox.scaffold_scene(tpl, sc_path)
        assert sc_res['status'] == 'passed' and sc_path.is_file(), sc_res
        pr_res = whitebox.probe_scene(core.read_json(sc_path), label=tpl)
        assert pr_res['red_count'] == 0, (tpl, pr_res)
    checks.append('scaffold x3 + 0-red geometric probe verified')

    # 2. Broken scene catches red issues (inside prop + dead time)
    broken = {
        'meta': {'duration': 4, 'fps': 30, 'aspect': '16:9', 'hero': 'hero'},
        'world': {
            'ground': {'type': 'plane', 'size': 50, 'color': 'ground'},
            'props': [{'shape': 'box', 'size': [4, 4, 4], 'pos': [0, 0, 5], 'color': 'env'}],
        },
        'subjects': [{'id': 'hero', 'shape': 'human', 'height': 1.75, 'color': 'hero', 'path': [{'t': 0, 'p': [0, 0, 0]}, {'t': 4, 'p': [0, 0, 0]}]}],
        'shots': [{'t': [0, 4], 'rig': 'static', 'pos': [0, 1.5, 5], 'lookAt': 'hero', 'lens': 35}],
    }
    bad_probe = whitebox.probe_scene(broken, label='broken')
    assert bad_probe['status'] == 'failed' and bad_probe['red_count'] >= 2, bad_probe
    checks.append('probe catches inside-box camera and dead-time red issues')

    # 3. Compile scene.json measured prompt + offline WebGL HTML build
    mc_scene = core.read_json(root / 'multicam.json')
    pr_prompt = whitebox.compile_scene_prompt(mc_scene, platform='seedance')
    assert pr_prompt['status'] == 'passed' and '参考 @白模1 的：' in pr_prompt['video_prompt'] and '不从 @白模1 继承：' in pr_prompt['video_prompt'], pr_prompt
    build_res = whitebox.render_whitebox(root / 'multicam.json', root / 'wb_build', mode='build')
    assert build_res['status'] == 'passed' and Path(build_res['html']).is_file(), build_res
    html_text = Path(build_res['html']).read_text(encoding='utf-8')
    assert 'preserveDrawingBuffer: true' in html_text and 'hf-seek' in html_text and 'http://' not in html_text and 'https://' not in html_text
    checks.append('scene prompt compiler and offline WebGL build verified')

    # 4. photo-grid on synthetic corridor image (with Unicode filename)
    img_path = root / '走廊测试.png'
    import cv2
    import numpy as np
    canvas = np.full((360, 640, 3), 210, dtype=np.uint8)
    cv2.line(canvas, (0, 360), (320, 180), (40, 40, 40), 2)
    cv2.line(canvas, (640, 360), (320, 180), (40, 40, 40), 2)
    whitebox._write_image_unicode(img_path, canvas)
    grid_out = root / '走廊网格.jpg'
    pg_res = whitebox.render_photo_grid(img_path, grid_out)
    assert pg_res['status'] == 'passed' and grid_out.is_file(), pg_res
    checks.append('photo-grid Unicode path + calibration lines verified')

    # 5. mannequin-prompt Stage 1 & Stage 2
    mp1 = whitebox.build_mannequin_prompt(stage='stage1', preset='blank_joint', platform='flow', subject_count=2, source_duration=14.25, aspect='16:9')
    assert mp1['recommended_target_duration_sec'] == 15 and not mp1['warnings'], mp1
    mp2 = whitebox.build_mannequin_prompt(stage='stage2', preset='multi_redwhite', platform='seedance', hero_desc='穿棕色风衣主角')
    assert '不从 @视频1 继承' in mp2['prompt'] and not mp2['warnings'], mp2
    checks.append('mannequin-prompt stage1/stage2 + prompt_guard verified')

    # 6. Live-action analyze (<1.5s routing) + assemble (retime + splice + audio remux + compare)
    ffmpeg = core.tool('ffmpeg')
    src_vid = root / 'src_2shot.mp4'
    s1_vid = root / 'clip1.mp4'
    s2_vid = root / 'clip2.mp4'
    core.run([
        ffmpeg, '-v', 'error', '-nostdin', '-y',
        '-f', 'lavfi', '-i', 'color=c=navy:s=640x360:r=24:d=2.0',
        '-f', 'lavfi', '-i', 'color=c=orange:s=640x360:r=24:d=0.8',
        '-f', 'lavfi', '-i', 'sine=frequency=440:duration=2.8',
        '-filter_complex', '[0:v][1:v]concat=n=2:v=1:a=0[v]',
        '-map', '[v]', '-map', '2:a:0',
        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '128k',
        str(src_vid),
    ], timeout=120)
    core.run([ffmpeg, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'color=c=0xdddddd:s=640x360:r=24:d=2.0', '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(s1_vid)], timeout=60)
    core.run([ffmpeg, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'color=c=0xeeeeee:s=640x360:r=24:d=2.0', '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(s2_vid)], timeout=60)

    an_res = whitebox.analyze_video(src_vid, root / 'an_out', detector='ffmpeg', threshold=0.3)
    assert an_res['shot_count'] == 2 and an_res['short_shot_indices'] == [2], an_res
    as_res = whitebox.assemble_clips(
        [str(s1_vid), str(s2_vid)], str(src_vid), root / 'as_out',
        durations=[2.0, 0.8], compare=True, contact_sheet=True,
    )
    assert as_res['status'] == 'passed' and as_res['strict_decode'] == 'passed' and as_res['has_audio'], as_res
    assert Path(as_res['compare_video']).is_file() and Path(as_res['contact_sheet']).is_file()
    checks.append('analyze (<1.5s short-shot routing) + assemble (retime, audio mux, compare, decode) verified')

    return {'status': 'passed', 'checks': checks}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True)
    args = parser.parse_args(argv)
    try:
        core.emit(check(args.out))
        return 0
    except Exception as exc:
        core.emit({'status': 'failed', 'error': str(exc)})
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
