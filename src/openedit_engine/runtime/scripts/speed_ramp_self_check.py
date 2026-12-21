"""speed_curve validation, preset shapes and real frame-accurate baking on a frame-indexed test clip."""
import argparse
import json
from pathlib import Path
import subprocess

import numpy as np

import editor
import speed_ramp

FPS = 30
W, H = 160, 96


def make_indexed_clip(path, frames):
    """Each frame encodes its index in a flat gray level band (index*2) so decoded frames are identifiable."""
    proc = subprocess.Popen([
        editor.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
        '-f', 'rawvideo', '-pix_fmt', 'gray', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-',
        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '0', '-pix_fmt', 'yuv420p', '-g', '1', str(path),
    ], stdin=subprocess.PIPE)
    for i in range(frames):
        proc.stdin.write(np.full((H, W), min(254, i * 2), np.uint8).tobytes())
    proc.stdin.close()
    assert proc.wait() == 0


def decoded_levels(path):
    raw = subprocess.run([
        editor.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-i', str(path),
        '-map', '0:v:0', '-pix_fmt', 'gray', '-f', 'rawvideo', '-'], capture_output=True, check=True).stdout
    arr = np.frombuffer(raw, np.uint8).reshape(-1, H, W)
    return [float(f[H // 4:3 * H // 4, W // 4:3 * W // 4].mean()) for f in arr]


def expect_error(spec, duration, fragment):
    try:
        speed_ramp.validate_speed_curve(spec, duration, label='c')
    except ValueError as exc:
        assert fragment in str(exc), (fragment, str(exc))
        return
    raise AssertionError(f'expected rejection containing {fragment!r} for {spec}')


def check(root):
    root.mkdir(parents=True, exist_ok=False)
    checks = []

    # 1) validation
    expect_error({}, 2.0, 'non-empty')
    expect_error({'preset': 'nope'}, 2.0, 'preset must be one of')
    expect_error({'preset': 'freeze', 'keys': []}, 2.0, 'exactly one of')
    expect_error({'preset': 'freeze', 'rush_speed': 2}, 2.0, 'do not apply')
    expect_error({'preset': 'rush_stop', 'rush_speed': 40}, 2.0, 'rush_speed must be within')
    expect_error({'keys': [{'t': 0, 'v': 0}, {'t': 1.0, 'v': 1}]}, 2.0, 'end at the clip duration')
    expect_error({'keys': [{'t': 0, 'v': 0}, {'t': 0, 'v': 1}]}, 2.0, 'strictly increasing')
    expect_error({'keys': [{'t': 0, 'v': 0}, {'t': 2, 'v': 1, 'curve': 'wobble'}]}, 2.0, 'curve must be one of')
    expect_error({'preset': 'burst', 'at': 1.8, 'burst_len': 0.5}, 2.0, 'at + burst_len')
    checks.append('invalid speed_curve specs are rejected with precise messages')

    # 2) preset shapes
    fz = speed_ramp.validate_speed_curve({'preset': 'freeze', 'at': 0.5}, 2.0)
    assert abs(speed_ramp.source_offset(fz['keys'], 0.25) - 0.25) < 1e-9
    assert abs(speed_ramp.source_offset(fz['keys'], 1.7) - 0.5) < 1e-9 and fz['max_source'] == 0.5
    rs = speed_ramp.validate_speed_curve({'preset': 'rush_stop', 'at': 0.8, 'rush_speed': 3.0, 'tail_speed': 0.05}, 2.0)
    assert abs(rs['max_source'] - (2.4 + 0.06)) < 1e-6, rs
    mid = speed_ramp.source_offset(rs['keys'], 0.4)
    assert 0.9 < mid < 1.5, mid  # smooth_io: centre of the rush is near half of 2.4s
    bu = speed_ramp.validate_speed_curve({'preset': 'burst', 'at': 0.6, 'burst_len': 0.3}, 2.0)
    vals = [speed_ramp.source_offset(bu['keys'], i / 100) for i in range(201)]
    assert all(b >= a - 1e-9 for a, b in zip(vals, vals[1:])), 'burst must be monotonic'
    assert abs(bu['max_source'] - (1.7 * 0.6 + 10.0 * 0.3 + 0.1 * 1.1)) < 1e-6, bu
    sh = speed_ramp.validate_speed_curve({'preset': 'slow_hit', 'at': 1.0, 'slow_speed': 0.25}, 2.0)
    assert abs(sh['max_source'] - 1.25) < 1e-9
    hs = speed_ramp.validate_speed_curve({'preset': 'hitstop', 'at': 0.5, 'hold_sec': 0.125, 'resume_speed': 1.0}, 2.0)
    assert abs(speed_ramp.source_offset(hs['keys'], 0.56) - 0.5) < 1e-6 and abs(hs['max_source'] - 1.875) < 1e-6, hs
    expect_error({'preset': 'hitstop', 'at': 1.9, 'hold_sec': 0.2}, 2.0, 'at + hold_sec')
    checks.append('freeze / rush_stop / burst / slow_hit / hitstop produce the expected source mapping and are monotonic')

    # 3) real bake, frame accurate with frame_blend=none
    src = root / '编号测试 源.mp4'
    make_indexed_clip(src, 120)
    cfg = speed_ramp.validate_speed_curve({'preset': 'freeze', 'at': 0.5, 'frame_blend': 'none'}, 1.5)
    rep = speed_ramp.bake_clip(src, 0.2, cfg, 1.5, FPS, root / 'freeze', editor.tool('ffmpeg'), FPS)
    lv = decoded_levels(rep['output'])
    assert len(lv) == 45, len(lv)
    for i in (0, 5, 14):
        assert abs(lv[i] - (6 + i) * 2) < 2.5, (i, lv[i])  # source_in 0.2s = frame 6
    assert all(abs(x - (6 + 15) * 2) < 2.5 for x in lv[16:]), lv[16:20]
    checks.append('freeze bake shows source frames 6..21 then holds frame 21 exactly')

    cfg = speed_ramp.validate_speed_curve(
        {'keys': [{'t': 0, 'v': 0}, {'t': 0.5, 'v': 1.5}, {'t': 1.0, 'v': 1.75}], 'frame_blend': 'none'}, 1.0)
    rep = speed_ramp.bake_clip(src, 0.0, cfg, 1.0, FPS, root / 'custom', editor.tool('ffmpeg'), FPS)
    lv = decoded_levels(rep['output'])
    # frame 5: t=1/6 -> v=0.5s -> src 15; frame 20: t=2/3 -> v=1.5+0.5/6 -> src 47.5
    assert abs(lv[5] - 15 * 2) < 2.5 and abs(lv[20] - 47.5 * 2) < 3.5, (lv[5], lv[20])
    assert abs(rep['speed_max'] - 3.0) < 0.05 and abs(rep['speed_min'] - 0.5) < 0.05, rep
    checks.append('custom linear keys run at x3 then x0.5 with the matching decoded source frames')

    cfg = speed_ramp.validate_speed_curve({'preset': 'rush_stop', 'at': 0.5, 'rush_speed': 3.0}, 1.0)
    rep = speed_ramp.bake_clip(src, 0.0, cfg, 1.0, FPS, root / 'blend', editor.tool('ffmpeg'), FPS)
    lv = decoded_levels(rep['output'])
    assert len(lv) == 30 and all(b >= a - 2.5 for a, b in zip(lv, lv[1:])), lv
    checks.append('auto frame blending keeps brightness monotonic across the rush')

    # 4) plan validation wiring
    plan_path = root / 'plan.json'
    plan = {'schema_version': 2, 'name': 'ramp', 'canvas': {'width': W, 'height': H, 'fps': FPS},
            'clips': [{'path': str(src), 'start': 0, 'duration': 1.0, 'speed_curve': {'preset': 'rush_stop'}}]}
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
    editor.validate_plan(plan_path)
    plan['clips'][0]['speed'] = 2.0
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
    try:
        editor.validate_plan(plan_path)
        raise AssertionError('speed + speed_curve should be rejected')
    except ValueError as exc:
        assert 'cannot be combined' in str(exc), exc
    plan['clips'][0].pop('speed')
    plan['clips'][0]['speed_curve'] = {'preset': 'burst', 'burst_speed': 20, 'burst_len': 0.5}
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
    try:
        editor.validate_plan(plan_path)
        raise AssertionError('source overrun should be rejected')
    except ValueError as exc:
        assert 'exceeds media duration' in str(exc), exc
    checks.append('edit-plan validation accepts speed_curve, rejects speed conflict and source overrun')

    # 5) prerender rewires clip
    class _Core:
        tool = staticmethod(editor.tool)
        probe = staticmethod(editor.probe)

    class _Hash:
        @staticmethod
        def sha256(p):
            import hashlib
            return hashlib.sha256(Path(p).read_bytes()).hexdigest()

    out = root / 'build'
    out.mkdir()
    p2 = {'canvas': {'fps': FPS}, 'clips': [
        {'path': str(src), 'start': 0, 'duration': 1.0, 'source_in': 0.1, 'volume': 1.0, 'speed_curve': {'preset': 'slow_hit'}},
        {'path': str(src), 'start': 1.0, 'duration': 1.0}]}
    new_plan, reports = speed_ramp.prerender(p2, out, {}, _Core, _Hash)
    c0 = new_plan['clips'][0]
    assert 'speed_curve' not in c0 and c0['source_in'] == 0.0 and c0['volume'] == 0.0 and Path(c0['path']).is_file()
    assert new_plan['clips'][1] == p2['clips'][1] and 'speed_curve' in p2['clips'][0] and len(reports) == 1
    checks.append('prerender bakes only ramped clips, repoints them and leaves the input plan untouched')

    return {'status': 'passed', 'checks': checks}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True)
    print(json.dumps(check(Path(parser.parse_args().out)), ensure_ascii=False, indent=2))
