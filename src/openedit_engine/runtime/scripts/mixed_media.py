"""Offline multi-track LK/homography mixed-media tracking, EC keyframe bridge, occluded compositing, and audit helpers."""
import argparse
import math
from pathlib import Path
import re
import sys

import editor
import file_hash

MAX_FRAMES = 1800
MAX_TRACKS = 32
MAX_SPEC_BYTES = 2 * 1024 * 1024
MAX_PIXELS = 4096 * 2160
VALID_MODES = frozenset({'point', 'segment', 'plane', 'manual_anchors'})
TRACK_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,47}$')


def _frame_intervals(container, stream):
    """Yield decoded video frames with real PTS intervals; allow unspecified SAR (None or 0/1) as square."""
    sar = stream.sample_aspect_ratio
    if sar is not None and sar != 0 and sar != 1:
        raise ValueError(f'Tracking requires square pixels (got sample_aspect_ratio={sar})')
    if float(stream.metadata.get('rotate', 0)) != 0:
        raise ValueError('Rotation metadata is not supported for tracking')
    first_pts = previous_time = previous = None
    dimensions = None
    for frame in container.decode(stream):
        if frame.pts is None or frame.time_base is None:
            raise ValueError('Every decoded frame must have a presentation timestamp')
        if frame.rotation != 0:
            raise ValueError('Rotation metadata is not supported for tracking')
        if dimensions is None:
            dimensions = (frame.width, frame.height)
        elif dimensions != (frame.width, frame.height):
            raise ValueError('Changing frame dimensions are not supported')
        stamp = frame.pts * frame.time_base
        if first_pts is None:
            first_pts = stamp
        time_s = stamp - first_pts
        if previous_time is not None and time_s <= previous_time:
            raise ValueError('Decoded presentation timestamps must strictly increase')
        if previous is not None:
            yield previous, float(previous_time), float(time_s)
        previous, previous_time = frame, time_s
    if previous is None:
        raise ValueError('Input has no decoded video frames')
    if previous.duration and previous.duration > 0:
        end = previous_time + previous.duration * previous.time_base
    elif stream.duration is not None and stream.start_time is not None:
        end = (stream.start_time + stream.duration) * stream.time_base - first_pts
    elif stream.average_rate and float(stream.average_rate) > 0:
        end = previous_time + (1.0 / float(stream.average_rate))
    else:
        raise ValueError('Final frame has no duration or usable stream end')
    if end <= previous_time:
        raise ValueError('Final frame end is not after its presentation timestamp')
    yield previous, float(previous_time), float(end)


def _is_finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _is_finite_xy(pt):
    return isinstance(pt, (list, tuple)) and len(pt) == 2 and _is_finite_number(pt[0]) and _is_finite_number(pt[1])


def _normalize_xy(pt, width, height, coords):
    if not _is_finite_xy(pt):
        raise ValueError(f'Point must contain two finite numbers: {pt!r}')
    x, y = float(pt[0]), float(pt[1])
    if coords == 'normalized':
        x *= float(width)
        y *= float(height)
    if not (-0.5 * width <= x <= 1.5 * width and -0.5 * height <= y <= 1.5 * height):
        raise ValueError(f'Point coordinate is out of supported bounds: ({x}, {y})')
    return [x, y]


def _quad_signed_area(quad):
    area = 0.0
    for i in range(4):
        x1, y1 = quad[i]
        x2, y2 = quad[(i + 1) % 4]
        area += x1 * y2 - x2 * y1
    return 0.5 * area


def validate_quad(quad, width, height, *, min_area=16.0):
    """Validate that a 4-point polygon is finite, convex, non-degenerate, and within sane bounds."""
    if not isinstance(quad, (list, tuple)) or len(quad) != 4:
        return False
    pts = []
    for p in quad:
        if not _is_finite_xy(p):
            return False
        x, y = float(p[0]), float(p[1])
        if not (-width <= x <= 2.0 * width and -height <= y <= 2.0 * height):
            return False
        pts.append((x, y))
    if abs(_quad_signed_area(pts)) < float(min_area):
        return False
    signs = []
    for i in range(4):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % 4]
        x2, y2 = pts[(i + 2) % 4]
        cross = (x1 - x0) * (y2 - y1) - (y1 - y0) * (x2 - x1)
        if abs(cross) < 1e-4:
            return False
        signs.append(cross > 0.0)
    return all(signs) or not any(signs)


def _to_uv_img(pt, width, height):
    return [round(float(pt[0]) / float(width), 6), round(float(pt[1]) / float(height), 6)]


def _to_uv_blender(pt, width, height):
    return [round(float(pt[0]) / float(width), 6), round(1.0 - float(pt[1]) / float(height), 6)]


def _segment_metrics(p0, p1):
    dx = float(p1[0]) - float(p0[0])
    dy = float(p1[1]) - float(p0[1])
    return {
        'midpoint': [round(0.5 * (p0[0] + p1[0]), 3), round(0.5 * (p0[1] + p1[1]), 3)],
        'angle_deg': round(math.degrees(math.atan2(dy, dx)), 3),
        'length_px': round(math.hypot(dx, dy), 3),
    }


def _lerp_xy(a, b, t):
    return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]


def _lerp_quad(q0, q1, t):
    return [_lerp_xy(q0[i], q1[i], t) for i in range(4)]


def _geom_drift_px(mode, pred_geom, target_geom):
    if mode == 'point':
        return math.hypot(
            pred_geom['point'][0] - target_geom['point'][0],
            pred_geom['point'][1] - target_geom['point'][1],
        )
    if mode == 'segment':
        d0 = math.hypot(pred_geom['p0'][0] - target_geom['p0'][0], pred_geom['p0'][1] - target_geom['p0'][1])
        d1 = math.hypot(pred_geom['p1'][0] - target_geom['p1'][0], pred_geom['p1'][1] - target_geom['p1'][1])
        return max(d0, d1)
    if mode == 'plane':
        return max(
            math.hypot(pred_geom['quad'][i][0] - target_geom['quad'][i][0],
                       pred_geom['quad'][i][1] - target_geom['quad'][i][1])
            for i in range(4)
        )
    return None


def _track_lk_point(prev_gray, curr_gray, prev_xy, *, patch_radius=28, max_fb_error=2.5):
    """Forward-backward Lucas-Kanade tracking around prev_xy (OpenCV Apache-2.0)."""
    import cv2
    import numpy as np

    h, w = prev_gray.shape[:2]
    cx, cy = float(prev_xy[0]), float(prev_xy[1])
    x0 = max(0, int(math.floor(cx - patch_radius)))
    y0 = max(0, int(math.floor(cy - patch_radius)))
    x1 = min(w, int(math.ceil(cx + patch_radius)))
    y1 = min(h, int(math.ceil(cy + patch_radius)))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return False, list(prev_xy), float('inf'), 0.0

    roi = prev_gray[y0:y1, x0:x1]
    corners = cv2.goodFeaturesToTrack(
        roi, maxCorners=24, qualityLevel=0.02, minDistance=4, blockSize=5,
    )
    cand = [[cx, cy]]
    if corners is not None and len(corners) > 0:
        for c in corners.reshape(-1, 2):
            cand.append([float(c[0] + x0), float(c[1] + y0)])
    p0 = np.array(cand, dtype=np.float32).reshape(-1, 1, 2)

    lk_params = dict(
        winSize=(21, 21), maxLevel=3,
        criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01),
    )
    p1, st1, _ = cv2.calcOpticalFlowPyrLK(prev_gray, curr_gray, p0, None, **lk_params)
    if p1 is None or st1 is None:
        return False, list(prev_xy), float('inf'), 0.0
    p0_back, st2, _ = cv2.calcOpticalFlowPyrLK(curr_gray, prev_gray, p1, None, **lk_params)
    if p0_back is None or st2 is None:
        return False, list(prev_xy), float('inf'), 0.0

    fb = np.linalg.norm((p0 - p0_back).reshape(-1, 2), axis=1)
    ok = (st1.reshape(-1) == 1) & (st2.reshape(-1) == 1) & np.isfinite(fb) & (fb <= float(max_fb_error))
    inlier_count = int(np.sum(ok))
    if inlier_count == 0:
        min_fb = float(np.nanmin(fb)) if len(fb) else float('inf')
        return False, list(prev_xy), min_fb, 0.0

    disp = (p1 - p0).reshape(-1, 2)[ok]
    med_dx, med_dy = float(np.median(disp[:, 0])), float(np.median(disp[:, 1]))
    new_xy = [cx + med_dx, cy + med_dy]
    if not (0.0 <= new_xy[0] < float(w) and 0.0 <= new_xy[1] < float(h)):
        return False, list(prev_xy), float(np.median(fb[ok])), 0.0
    if math.hypot(med_dx, med_dy) > 0.30 * max(w, h):
        return False, list(prev_xy), float(np.median(fb[ok])), 0.0
    return True, new_xy, float(np.median(fb[ok])), inlier_count / max(1, len(cand))


def _track_lk_plane(prev_gray, curr_gray, prev_quad, width, height, *, max_fb_error=2.5, ransac_reproj=3.0):
    """Forward-backward LK + RANSAC homography planar tracking (OpenCV Apache-2.0)."""
    import cv2
    import numpy as np

    if not validate_quad(prev_quad, width, height):
        return False, [list(p) for p in prev_quad], float('inf'), 0.0

    mask = np.zeros((height, width), dtype=np.uint8)
    poly = np.array(prev_quad, dtype=np.int32).reshape(-1, 1, 2)
    cv2.fillConvexPoly(mask, poly, 255)
    corners = cv2.goodFeaturesToTrack(
        prev_gray, maxCorners=80, qualityLevel=0.015, minDistance=6, mask=mask, blockSize=5,
    )
    pts_list = corners.reshape(-1, 2).tolist() if (corners is not None and len(corners) > 0) else []
    cx = sum(p[0] for p in prev_quad) / 4.0
    cy = sum(p[1] for p in prev_quad) / 4.0
    for p in prev_quad:
        pts_list.append([cx + 0.85 * (p[0] - cx), cy + 0.85 * (p[1] - cy)])
    if len(pts_list) < 4:
        return False, [list(p) for p in prev_quad], float('inf'), 0.0

    p0 = np.array(pts_list, dtype=np.float32).reshape(-1, 1, 2)
    lk_params = dict(
        winSize=(21, 21), maxLevel=3,
        criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01),
    )
    p1, st1, _ = cv2.calcOpticalFlowPyrLK(prev_gray, curr_gray, p0, None, **lk_params)
    if p1 is None or st1 is None:
        return False, [list(p) for p in prev_quad], float('inf'), 0.0
    p0_back, st2, _ = cv2.calcOpticalFlowPyrLK(curr_gray, prev_gray, p1, None, **lk_params)
    if p0_back is None or st2 is None:
        return False, [list(p) for p in prev_quad], float('inf'), 0.0

    fb = np.linalg.norm((p0 - p0_back).reshape(-1, 2), axis=1)
    ok = (st1.reshape(-1) == 1) & (st2.reshape(-1) == 1) & np.isfinite(fb) & (fb <= float(max_fb_error))
    if int(np.sum(ok)) < 4:
        min_fb = float(np.nanmin(fb)) if len(fb) else float('inf')
        return False, [list(p) for p in prev_quad], min_fb, 0.0

    H, inliers = cv2.findHomography(p0.reshape(-1, 2)[ok], p1.reshape(-1, 2)[ok], cv2.RANSAC, float(ransac_reproj))
    if H is None or inliers is None or not np.all(np.isfinite(H)) or int(np.sum(inliers)) < 4:
        return False, [list(p) for p in prev_quad], float(np.median(fb[ok])), 0.0

    q_next = cv2.perspectiveTransform(np.array(prev_quad, dtype=np.float32).reshape(1, 4, 2), H).reshape(4, 2).tolist()
    if not validate_quad(q_next, width, height):
        return False, [list(p) for p in prev_quad], float(np.median(fb[ok])), 0.0
    return True, q_next, float(np.median(fb[ok])), int(np.sum(inliers)) / max(1, len(pts_list))


def _predict_next_geom(mode, prev_gray, gray, prev_geom, width, height, tcfg):
    """Shared LK prediction dispatcher used for both normal frames and re-anchor drift estimation."""
    if mode == 'point':
        ok, nxt, fb, ratio = _track_lk_point(
            prev_gray, gray, prev_geom['point'],
            patch_radius=tcfg['patch_radius'], max_fb_error=tcfg['max_fb_error'],
        )
        return ok, {'kind': 'point', 'point': nxt}, fb, ratio
    if mode == 'segment':
        ok0, n0, fb0, r0 = _track_lk_point(
            prev_gray, gray, prev_geom['p0'],
            patch_radius=tcfg['patch_radius'], max_fb_error=tcfg['max_fb_error'],
        )
        ok1, n1, fb1, r1 = _track_lk_point(
            prev_gray, gray, prev_geom['p1'],
            patch_radius=tcfg['patch_radius'], max_fb_error=tcfg['max_fb_error'],
        )
        ok = ok0 and ok1 and math.hypot(n1[0] - n0[0], n1[1] - n0[1]) >= 2.0
        return ok, {'kind': 'segment', 'p0': n0, 'p1': n1}, max(fb0, fb1), (min(r0, r1) if ok else 0.0)
    if mode == 'plane':
        ok, nq, fb, ratio = _track_lk_plane(
            prev_gray, gray, prev_geom['quad'], width, height,
            max_fb_error=tcfg['max_fb_error'], ransac_reproj=tcfg['ransac_reproj'],
        )
        return ok, {'kind': 'plane', 'quad': nq}, fb, ratio
    return False, prev_geom, float('inf'), 0.0


def _parse_spec(spec, width, height):
    if not isinstance(spec, dict):
        raise ValueError('Spec JSON root must be an object')
    cuts_raw = spec.get('cuts', [])
    if not isinstance(cuts_raw, list) or any(type(c) is not int or c < 0 for c in cuts_raw):
        raise ValueError('cuts must be a list of non-negative integer frame indices')
    cuts = sorted(set(cuts_raw))

    tracks_raw = spec.get('tracks')
    if not isinstance(tracks_raw, list) or not tracks_raw:
        raise ValueError('tracks must be a non-empty list')
    if len(tracks_raw) > MAX_TRACKS:
        raise ValueError(f'tracks count exceeds MAX_TRACKS ({MAX_TRACKS})')

    seen_ids_ci = set()
    parsed_tracks = []
    min_frame, max_frame = None, None
    for idx, raw in enumerate(tracks_raw):
        if not isinstance(raw, dict):
            raise ValueError(f'tracks[{idx}] must be an object')
        tid = raw.get('id')
        if not isinstance(tid, str) or not TRACK_ID_RE.match(tid):
            raise ValueError(f'tracks[{idx}].id must match {TRACK_ID_RE.pattern!r}: {tid!r}')
        if tid.casefold() in seen_ids_ci:
            raise ValueError(f'tracks[{idx}].id conflicts case-insensitively with an earlier track: {tid!r}')
        seen_ids_ci.add(tid.casefold())

        mode = raw.get('mode')
        if mode not in VALID_MODES:
            raise ValueError(f'tracks[{idx}].mode must be one of {sorted(VALID_MODES)}')
        coords = raw.get('coords', 'pixel')
        if coords not in ('pixel', 'normalized'):
            raise ValueError(f'tracks[{idx}].coords must be pixel or normalized')

        f_start, f_end = raw.get('frame_start'), raw.get('frame_end')
        if type(f_start) is not int or type(f_end) is not int or f_start < 0 or f_end < f_start:
            raise ValueError(f'tracks[{idx}] frame_start/frame_end must be valid non-negative integers')
        if f_end - f_start + 1 > MAX_FRAMES:
            raise ValueError(f'tracks[{idx}] exceeds MAX_FRAMES ({MAX_FRAMES})')
        for c in cuts:
            if f_start < c <= f_end:
                raise ValueError(f'Track {tid!r} [{f_start}, {f_end}] crosses source cut boundary {c}')

        anchors_raw = raw.get('anchors')
        if not isinstance(anchors_raw, list) or not anchors_raw:
            raise ValueError(f'tracks[{idx}].anchors must be a non-empty list')
        anchors = {}
        expected_kind = None
        for a in anchors_raw:
            if not isinstance(a, dict) or type(a.get('frame')) is not int:
                raise ValueError(f'Track {tid!r} anchor must have integer frame')
            af = a['frame']
            if not (f_start <= af <= f_end) or af in anchors:
                raise ValueError(f'Track {tid!r} anchor frame {af} out of range or duplicated')
            if mode == 'point' or (mode == 'manual_anchors' and 'point' in a):
                geom = {'kind': 'point', 'point': _normalize_xy(a.get('point'), width, height, coords)}
            elif mode == 'segment' or (mode == 'manual_anchors' and 'p0' in a):
                p0 = _normalize_xy(a.get('p0'), width, height, coords)
                p1 = _normalize_xy(a.get('p1'), width, height, coords)
                if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) < 2.0:
                    raise ValueError(f'Track {tid!r} anchor {af} segment endpoints must be distinct (>= 2px)')
                geom = {'kind': 'segment', 'p0': p0, 'p1': p1}
            elif mode == 'plane' or (mode == 'manual_anchors' and 'quad' in a):
                q_raw = a.get('quad')
                if not isinstance(q_raw, (list, tuple)) or len(q_raw) != 4:
                    raise ValueError(f'Track {tid!r} anchor {af} quad must have 4 points')
                q = [_normalize_xy(p, width, height, coords) for p in q_raw]
                if not validate_quad(q, width, height):
                    raise ValueError(f'Track {tid!r} anchor {af} quad is degenerate or non-convex')
                geom = {'kind': 'plane', 'quad': q}
            else:
                raise ValueError(f'Track {tid!r} anchor {af} missing geometry for mode {mode}')

            if expected_kind is None:
                expected_kind = geom['kind']
            elif geom['kind'] != expected_kind:
                raise ValueError(f'Track {tid!r} anchor {af} mixes geometry kinds ({geom["kind"]} vs {expected_kind})')
            anchors[af] = geom

        if f_start not in anchors:
            raise ValueError(f'Track {tid!r} must include an anchor at frame_start={f_start}')

        max_fb = raw.get('max_fb_error', 2.5)
        ransac_reproj = raw.get('ransac_reproj', 3.0)
        patch_radius = raw.get('patch_radius', 28)
        if not (_is_finite_number(max_fb) and 0.1 <= float(max_fb) <= 30.0):
            raise ValueError(f'Track {tid!r} max_fb_error must be in [0.1, 30.0]')
        if not (_is_finite_number(ransac_reproj) and 0.5 <= float(ransac_reproj) <= 20.0):
            raise ValueError(f'Track {tid!r} ransac_reproj must be in [0.5, 20.0]')
        if type(patch_radius) is not int or not (8 <= patch_radius <= 160):
            raise ValueError(f'Track {tid!r} patch_radius must be an integer in [8, 160]')

        parsed_tracks.append({
            'id': tid, 'mode': mode, 'frame_start': f_start, 'frame_end': f_end,
            'anchors': anchors, 'max_fb_error': float(max_fb),
            'ransac_reproj': float(ransac_reproj), 'patch_radius': patch_radius,
            'contact_role': raw.get('contact_role'),
        })
        min_frame = f_start if min_frame is None else min(min_frame, f_start)
        max_frame = f_end if max_frame is None else max(max_frame, f_end)

    if max_frame - min_frame + 1 > MAX_FRAMES:
        raise ValueError(f'Total decoded span [{min_frame}, {max_frame}] exceeds MAX_FRAMES ({MAX_FRAMES})')
    return cuts, parsed_tracks, min_frame, max_frame


def _format_sample(frame_idx, time_s, kind, geom, width, height, *, source, lost=False, fb_error=None, inlier_ratio=None, reanchor_drift=None):
    item = {
        'frame': frame_idx,
        'time': round(float(time_s), 6),
        'source': source,
        'lost': bool(lost),
    }
    if fb_error is not None and math.isfinite(fb_error):
        item['fb_error_px'] = round(float(fb_error), 4)
    if inlier_ratio is not None and math.isfinite(inlier_ratio):
        item['inlier_ratio'] = round(float(inlier_ratio), 4)
    if reanchor_drift is not None and math.isfinite(reanchor_drift):
        item['reanchor_drift_px'] = round(float(reanchor_drift), 3)

    if kind == 'point':
        pt = geom['point']
        item['xy'] = [round(pt[0], 3), round(pt[1], 3)]
        item['uv_img'] = _to_uv_img(pt, width, height)
        item['uv_blender'] = _to_uv_blender(pt, width, height)
    elif kind == 'segment':
        p0, p1 = geom['p0'], geom['p1']
        item['p0'] = [round(p0[0], 3), round(p0[1], 3)]
        item['p1'] = [round(p1[0], 3), round(p1[1], 3)]
        item['p0_uv_blender'] = _to_uv_blender(p0, width, height)
        item['p1_uv_blender'] = _to_uv_blender(p1, width, height)
        item.update(_segment_metrics(p0, p1))
    elif kind == 'plane':
        q = geom['quad']
        item['quad'] = [[round(p[0], 3), round(p[1], 3)] for p in q]
        item['quad_uv_img'] = [_to_uv_img(p, width, height) for p in q]
        item['quad_uv_blender'] = [_to_uv_blender(p, width, height) for p in q]
    return item


def _interpolate_lost_or_manual(track_cfg, raw_records, width, height):
    """Fill lost or manual_anchors frames with explicit source labels (never pretending to be lk_measured)."""
    mode = track_cfg['mode']
    anchors = track_cfg['anchors']
    anchor_frames = sorted(anchors.keys())
    kind = anchors[anchor_frames[0]]['kind']
    samples = []

    for idx, rec in enumerate(raw_records):
        f = rec['frame']
        if not rec['lost'] and rec['source'] != 'manual_pending':
            samples.append(_format_sample(
                f, rec['time'], kind, rec['geom'], width, height,
                source=rec['source'], lost=False,
                fb_error=rec.get('fb_error'), inlier_ratio=rec.get('inlier_ratio'),
                reanchor_drift=rec.get('reanchor_drift'),
            ))
            continue

        left_rec = next((raw_records[j] for j in range(idx - 1, -1, -1)
                         if not raw_records[j]['lost'] and raw_records[j]['source'] != 'manual_pending'), None)
        right_rec = next((raw_records[j] for j in range(idx + 1, len(raw_records))
                          if not raw_records[j]['lost'] and raw_records[j]['source'] != 'manual_pending'), None)

        has_bracket = left_rec is not None and right_rec is not None and right_rec['frame'] > left_rec['frame']
        if has_bracket:
            t = (f - left_rec['frame']) / float(right_rec['frame'] - left_rec['frame'])
            if kind == 'point':
                geom = {'kind': 'point', 'point': _lerp_xy(left_rec['geom']['point'], right_rec['geom']['point'], t)}
            elif kind == 'segment':
                p0 = _lerp_xy(left_rec['geom']['p0'], right_rec['geom']['p0'], t)
                p1 = _lerp_xy(left_rec['geom']['p1'], right_rec['geom']['p1'], t)
                geom = {'kind': 'segment', 'p0': p0, 'p1': p1} if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) >= 2.0 else left_rec['geom']
            else:
                cand_q = _lerp_quad(left_rec['geom']['quad'], right_rec['geom']['quad'], t)
                geom = {'kind': 'plane', 'quad': cand_q} if validate_quad(cand_q, width, height) else left_rec['geom']
            src_label = 'manual_interpolated' if mode == 'manual_anchors' else 'lost_interpolated'
        else:
            geom = left_rec['geom'] if left_rec is not None else anchors[anchor_frames[0]]
            src_label = 'manual_held' if mode == 'manual_anchors' else 'lost_held'

        samples.append(_format_sample(
            f, rec['time'], kind, geom, width, height,
            source=src_label, lost=(mode != 'manual_anchors'),
            fb_error=rec.get('fb_error'), inlier_ratio=0.0,
        ))
    return kind, samples


def _shrink_for_diag(bgr, max_w=960):
    import cv2

    h, w = bgr.shape[:2]
    if w <= max_w:
        return bgr.copy(), 1.0
    scale = float(max_w) / float(w)
    return cv2.resize(bgr, (max_w, max(1, int(round(h * scale)))), interpolation=cv2.INTER_AREA), scale


def _draw_diag(image_bgr, scale, track_id, sample, kind):
    import cv2
    import numpy as np

    canvas = image_bgr.copy()
    color = (0, 120, 255) if sample['lost'] else ((0, 255, 160) if sample['source'] == 'anchor' else (60, 230, 80))
    if kind == 'point':
        x, y = int(round(sample['xy'][0] * scale)), int(round(sample['xy'][1] * scale))
        cv2.circle(canvas, (x, y), 8, color, 2, cv2.LINE_AA)
        cv2.drawMarker(canvas, (x, y), color, cv2.MARKER_CROSS, 14, 2)
    elif kind == 'segment':
        p0 = (int(round(sample['p0'][0] * scale)), int(round(sample['p0'][1] * scale)))
        p1 = (int(round(sample['p1'][0] * scale)), int(round(sample['p1'][1] * scale)))
        cv2.line(canvas, p0, p1, color, 2, cv2.LINE_AA)
        cv2.circle(canvas, p0, 5, (0, 200, 255), -1)
        cv2.circle(canvas, p1, 5, (255, 80, 200), -1)
    elif kind == 'plane':
        pts = np.array([[p[0] * scale, p[1] * scale] for p in sample['quad']], dtype=np.int32).reshape(-1, 1, 2)
        cv2.polylines(canvas, [pts], True, color, 2, cv2.LINE_AA)
    label = f"{track_id} f={sample['frame']} {sample['source']}"
    if sample['lost']:
        label += ' [LOST]'
    cv2.rectangle(canvas, (6, 6), (min(canvas.shape[1] - 6, 12 + len(label) * 8), 28), (15, 18, 22), -1)
    cv2.putText(canvas, label, (10, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 1, cv2.LINE_AA)
    return canvas


def execute(args):
    spec_path = Path(args.spec).expanduser().resolve()
    output = Path(args.out).expanduser().resolve()
    if not spec_path.is_file():
        raise ValueError(f'Spec file does not exist: {spec_path}')
    if spec_path.stat().st_size > MAX_SPEC_BYTES:
        raise ValueError(f'Spec file exceeds MAX_SPEC_BYTES ({MAX_SPEC_BYTES})')
    if output.exists():
        raise FileExistsError(f'Output already exists; choose a new directory: {output}')
    spec = editor.read_json(spec_path)
    raw_input = spec.get('input')
    if not isinstance(raw_input, str) or not raw_input.strip():
        raise ValueError('Spec JSON must include a local input media path')
    source = Path(raw_input).expanduser()
    source = (spec_path.parent / source).resolve() if not source.is_absolute() else source.resolve()
    if not source.is_file():
        raise ValueError(f'Input media is not a file: {source}')

    try:
        import av
        import cv2
    except ImportError as exc:
        raise ValueError('mixed-media requires av and opencv in this interpreter') from exc

    initial_stat = source.stat()
    digest = file_hash.sha256(source)

    with av.open(str(source)) as container:
        if len(container.streams.video) != 1:
            raise ValueError('Select a media file containing exactly one video stream')
        stream = container.streams.video[0]
        width, height = stream.codec_context.width, stream.codec_context.height
        if width <= 0 or height <= 0 or width * height > MAX_PIXELS:
            raise ValueError(f'Unsupported decoded frame resolution: {width}x{height}')
        cuts, tracks_cfg, min_frame, max_frame = _parse_spec(spec, width, height)

        states = {
            tcfg['id']: {'cfg': tcfg, 'records': [], 'curr_geom': None, 'was_lost': False, 'diag': {}}
            for tcfg in tracks_cfg
        }
        prev_gray = None
        decoded_count = 0
        for frame_idx, (frame, time_s, following_s) in enumerate(_frame_intervals(container, stream)):
            time_us, following_us = editor.us(time_s), editor.us(following_s)
            if following_us <= time_us:
                raise ValueError('Decoded frame interval is below supported microsecond resolution')
            if frame_idx > max_frame:
                break
            decoded_count = frame_idx + 1
            if frame_idx < min_frame:
                continue

            bgr = frame.to_ndarray(format='bgr24')
            gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            t_sec = time_us / 1_000_000.0
            diag_thumb = None

            for tcfg in tracks_cfg:
                if not (tcfg['frame_start'] <= frame_idx <= tcfg['frame_end']):
                    continue
                st = states[tcfg['id']]
                mode, anchors = tcfg['mode'], tcfg['anchors']
                is_anchor = frame_idx in anchors

                if mode == 'manual_anchors':
                    if is_anchor:
                        st['curr_geom'] = anchors[frame_idx]
                        rec = {'frame': frame_idx, 'time': t_sec, 'source': 'anchor', 'lost': False, 'geom': st['curr_geom']}
                    else:
                        rec = {'frame': frame_idx, 'time': t_sec, 'source': 'manual_pending', 'lost': False, 'geom': st['curr_geom']}
                    st['records'].append(rec)
                elif is_anchor:
                    anchor_geom = anchors[frame_idx]
                    drift = None
                    if st['curr_geom'] is not None and not st['was_lost'] and prev_gray is not None:
                        ok, pred_geom, _, _ = _predict_next_geom(mode, prev_gray, gray, st['curr_geom'], width, height, tcfg)
                        if ok:
                            drift = _geom_drift_px(mode, pred_geom, anchor_geom)
                    st['curr_geom'] = anchor_geom
                    st['was_lost'] = False
                    st['records'].append({
                        'frame': frame_idx, 'time': t_sec, 'source': 'anchor', 'lost': False,
                        'geom': anchor_geom, 'reanchor_drift': drift,
                    })
                elif st['was_lost'] or prev_gray is None or st['curr_geom'] is None:
                    st['records'].append({
                        'frame': frame_idx, 'time': t_sec, 'source': 'lost_pending', 'lost': True, 'geom': st['curr_geom'],
                    })
                else:
                    ok, nxt_geom, fb, ratio = _predict_next_geom(mode, prev_gray, gray, st['curr_geom'], width, height, tcfg)
                    if ok:
                        st['curr_geom'] = nxt_geom
                        st['records'].append({
                            'frame': frame_idx, 'time': t_sec, 'source': 'lk_measured', 'lost': False,
                            'geom': nxt_geom, 'fb_error': fb, 'inlier_ratio': ratio,
                        })
                    else:
                        st['was_lost'] = True
                        st['records'].append({
                            'frame': frame_idx, 'time': t_sec, 'source': 'lost_pending', 'lost': True,
                            'geom': st['curr_geom'], 'fb_error': fb, 'inlier_ratio': 0.0,
                        })

                mid_f = (tcfg['frame_start'] + tcfg['frame_end']) // 2
                if frame_idx in (tcfg['frame_start'], mid_f, tcfg['frame_end']):
                    if diag_thumb is None:
                        diag_thumb = _shrink_for_diag(bgr)
                    if frame_idx == tcfg['frame_start']:
                        st['diag']['first'] = (frame_idx, diag_thumb[0], diag_thumb[1])
                    if frame_idx == mid_f:
                        st['diag']['middle'] = (frame_idx, diag_thumb[0], diag_thumb[1])
                    if frame_idx == tcfg['frame_end']:
                        st['diag']['last'] = (frame_idx, diag_thumb[0], diag_thumb[1])

            prev_gray = gray

    if decoded_count <= max_frame:
        raise ValueError(f'Requested max frame {max_frame} exceeds decoded video length ({decoded_count} frames)')
    current_stat = source.stat()
    if (current_stat.st_size, current_stat.st_mtime_ns) != (initial_stat.st_size, initial_stat.st_mtime_ns):
        raise ValueError('Input changed during tracking; discard this result and retry with a stable file')

    tracks_out = {}
    any_lost = False
    for tcfg in tracks_cfg:
        tid = tcfg['id']
        kind, samples = _interpolate_lost_or_manual(tcfg, states[tid]['records'], width, height)
        lost_frames = [s['frame'] for s in samples if s['lost']]
        measured_frames = sum(1 for s in samples if s['source'] == 'lk_measured')
        anchor_frames = sum(1 for s in samples if s['source'] == 'anchor')
        drifts = [s['reanchor_drift_px'] for s in samples if 'reanchor_drift_px' in s]
        if lost_frames:
            any_lost = True
        tracks_out[tid] = {
            'id': tid, 'mode': tcfg['mode'], 'kind': kind,
            'frame_start': tcfg['frame_start'], 'frame_end': tcfg['frame_end'],
            'contact_role': tcfg['contact_role'],
            'status': 'partial_lost' if lost_frames else ('manual_anchors' if tcfg['mode'] == 'manual_anchors' else 'tracked'),
            'measured_count': measured_frames, 'anchor_count': anchor_frames,
            'lost_count': len(lost_frames), 'lost_frames': lost_frames,
            'max_reanchor_drift_px': (round(max(drifts), 3) if drifts else None),
            'samples': samples,
        }

    max_drift_limit = spec.get('max_drift_px', 12.0)
    if not (_is_finite_number(max_drift_limit) and float(max_drift_limit) > 0.0):
        raise ValueError('max_drift_px must be a positive finite number')

    audit = audit_mixed_media_sequence(tracks_out, segments=spec.get('segments'), max_drift_px=float(max_drift_limit))
    report = {
        'schema_version': 1,
        'status': 'partial_lost' if any_lost else 'tracked',
        'method': 'opencv_lk_fb_homography',
        'source': {
            'path': str(source), 'sha256': digest, 'bytes': initial_stat.st_size,
            'width': width, 'height': height,
        },
        'cuts': cuts,
        'tracks': tracks_out,
        'qc_summary': audit,
        'boundaries': [
            '2D sparse LK + RANSAC planar homography tracking is NOT a full 3D camera solver; use Blender Camera Solver for 3D parallax scenes.',
            'Tracks never cross declared source cuts; lost intervals keep lost=true and source="lost_interpolated" or "lost_held".',
            'manual_anchors tracks always label interpolated frames as source="manual_interpolated" or "manual_held".',
            'Automated drift/diversity metrics screen technical failures only and never replace continuous visual review.',
        ],
    }

    output.mkdir(parents=True, exist_ok=False)
    for tid, tdata in tracks_out.items():
        by_frame = {s['frame']: s for s in tdata['samples']}
        seen_f = set()
        for tag, (fidx, img, scale) in states[tid]['diag'].items():
            if fidx in seen_f or fidx not in by_frame:
                continue
            seen_f.add(fidx)
            drawn = _draw_diag(img, scale, tid, by_frame[fidx], tdata['kind'])
            ok_enc, enc = cv2.imencode('.png', drawn)
            if ok_enc:
                (output / f'{tid}_{tag}.png').write_bytes(enc.tobytes())
    editor.write_json(output / 'mixed_media_tracks.json', report)
    return report


# ---------------------------------------------------------------------------
# EffectCraft Native Keyframe Bridge
# ---------------------------------------------------------------------------
def build_ec_keyframes_from_track(
    track_data,
    *,
    fps=24.0,
    frame_map=None,
    offset_xy=(0.0, 0.0),
    include_rotation=False,
    skip_lost=False,
):
    """Convert a tracked point/segment trajectory into EffectCraft declarative layer keyframes.

    Args:
        track_data: One track dict from mixed_media_tracks.json (`tracks[id]`).
        fps: Target EffectCraft composition FPS.
        frame_map: Optional mapping `{source_frame: target_comp_frame}` or list of `(target_comp_frame, source_frame)`.
        offset_xy: Optional `(dx, dy)` pixel offset applied to `transform/position`.
        include_rotation: For `segment` tracks, emit `transform/rotation` keyframes from `angle_deg`.
        skip_lost: If True, omit samples marked `lost=True` instead of emitting fallback keys.
    """
    if not _is_finite_number(fps) or float(fps) <= 0.0:
        raise ValueError('fps must be a positive finite number')
    samples = track_data.get('samples') or []
    by_src = {int(s['frame']): s for s in samples}
    dx, dy = float(offset_xy[0]), float(offset_xy[1])

    if frame_map is None:
        base_f = samples[0]['frame'] if samples else 0
        pairs = [(int(s['frame']) - base_f, int(s['frame'])) for s in samples]
    elif isinstance(frame_map, dict):
        pairs = sorted((int(dst_f), int(src_f)) for src_f, dst_f in frame_map.items())
    else:
        pairs = [(int(dst_f), int(src_f)) for dst_f, src_f in frame_map]

    pos_keys, rot_keys = [], []
    lost_comp_frames = []
    measured_count = 0
    for dst_f, src_f in pairs:
        s = by_src.get(src_f)
        if s is None:
            continue
        if s.get('lost'):
            lost_comp_frames.append(dst_f)
            if skip_lost:
                continue
        if s.get('source') in ('anchor', 'lk_measured'):
            measured_count += 1
        t = round(float(dst_f) / float(fps), 6)
        center = _sample_center(s)
        if center is None:
            continue
        pos_keys.append({
            'time': t,
            'value': [round(float(center[0]) + dx, 2), round(float(center[1]) + dy, 2)],
        })
        if include_rotation and 'angle_deg' in s:
            rot_keys.append({
                'time': t,
                'value': round(float(s['angle_deg']), 3),
            })

    groups = [{'path': 'transform/position', 'interpolation': 'linear', 'keys': pos_keys}]
    if include_rotation and rot_keys:
        groups.append({'path': 'transform/rotation', 'interpolation': 'linear', 'keys': rot_keys})
    return {
        'keyframes': groups,
        'meta': {
            'track_id': track_data.get('id'),
            'fps': float(fps),
            'keyframe_count': len(pos_keys),
            'measured_or_anchor_count': measured_count,
            'lost_comp_frames': lost_comp_frames,
            'skip_lost': bool(skip_lost),
        },
    }


# ---------------------------------------------------------------------------
# Reusable Compositing & Visual-Realism Audit Primitives
# ---------------------------------------------------------------------------
def warp_quad_rgba(src_img, dst_quad, out_size, *, border_feather=1.5, specular_strength=0.0):
    """Perspective-warp BGR or BGRA image onto dst_quad with premultiplied-safe alpha feathering."""
    import cv2
    import numpy as np

    out_w, out_h = int(out_size[0]), int(out_size[1])
    if not validate_quad(dst_quad, out_w, out_h):
        raise ValueError(f'Invalid or degenerate destination quad: {dst_quad!r}')
    if src_img.ndim != 3 or src_img.shape[2] not in (3, 4):
        raise ValueError('src_img must be HxWx3 (BGR) or HxWx4 (BGRA)')
    sh, sw = src_img.shape[:2]
    if src_img.shape[2] == 3:
        bgr = src_img.astype(np.uint8).copy()
        alpha_src = np.full((sh, sw), 255, dtype=np.uint8)
    else:
        bgr = src_img[:, :, :3].astype(np.uint8).copy()
        alpha_src = src_img[:, :, 3].astype(np.uint8).copy()

    if specular_strength > 0.0:
        yy, xx = np.mgrid[0:sh, 0:sw].astype(np.float32)
        diag = (xx / max(1.0, sw) * 0.72 + yy / max(1.0, sh) * 0.28)
        band = np.exp(-((diag - 0.34) / 0.14) ** 2) * float(specular_strength) * 255.0
        bgr = np.clip(bgr.astype(np.float32) + band[:, :, None], 0, 255).astype(np.uint8)

    src_quad = np.array([[0, 0], [sw - 1, 0], [sw - 1, sh - 1], [0, sh - 1]], dtype=np.float32)
    dst_arr = np.array(dst_quad, dtype=np.float32)
    M = cv2.getPerspectiveTransform(src_quad, dst_arr)
    # Warp RGB with BORDER_REPLICATE and alpha with BORDER_CONSTANT=0 to prevent dark/bright edge fringes.
    warped_bgr = cv2.warpPerspective(bgr, M, (out_w, out_h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    warped_a = cv2.warpPerspective(
        alpha_src, M, (out_w, out_h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0,
    )
    if border_feather and float(border_feather) > 0.0:
        a = warped_a.astype(np.float32) / 255.0
        k = max(3, int(round(float(border_feather) * 2.0)) | 1)
        a_soft = cv2.GaussianBlur(a, (k, k), float(border_feather) * 0.55)
        warped_a = np.clip(np.minimum(a, a_soft) * 255.0, 0, 255).astype(np.uint8)
    return np.dstack([warped_bgr, warped_a])


def render_contact_shadow_mask(shape_hw, points_or_quad, *, radius_px=18.0, offset=(0.0, 4.0), strength=0.45):
    """Build a soft float32 contact-shadow attenuation mask in [0, 1] at contact points or edges."""
    import cv2
    import numpy as np

    h, w = int(shape_hw[0]), int(shape_hw[1])
    mask = np.zeros((h, w), dtype=np.float32)
    if not points_or_quad:
        return mask
    ox, oy = float(offset[0]), float(offset[1])
    pts = [(float(p[0]) + ox, float(p[1]) + oy) for p in points_or_quad]
    if len(pts) == 1:
        cv2.circle(mask, (int(round(pts[0][0])), int(round(pts[0][1]))), max(2, int(round(radius_px * 0.45))), 1.0, -1)
    elif len(pts) == 2:
        p0 = (int(round(pts[0][0])), int(round(pts[0][1])))
        p1 = (int(round(pts[1][0])), int(round(pts[1][1])))
        cv2.line(mask, p0, p1, 1.0, max(2, int(round(radius_px * 0.35))), cv2.LINE_AA)
    else:
        cv2.fillConvexPoly(mask, np.array(pts, dtype=np.int32).reshape(-1, 1, 2), 1.0)
    sigma = max(1.0, float(radius_px) * 0.55)
    mask = cv2.GaussianBlur(mask, (0, 0), sigmaX=sigma, sigmaY=sigma)
    peak = float(mask.max())
    if peak > 1e-6:
        mask = (mask / peak) * max(0.0, min(1.0, float(strength)))
    return np.clip(mask, 0.0, 1.0)


def render_local_light_tint(shape_hw, center_xy, *, radius_px=120.0, color_bgr=(180, 235, 255), strength=0.22):
    """Build a smooth radial local-light bounce field (float32 HxWx3 in 0..255 scale)."""
    import numpy as np

    h, w = int(shape_hw[0]), int(shape_hw[1])
    cx, cy = float(center_xy[0]), float(center_xy[1])
    r = max(1.0, float(radius_px))
    yy, xx = np.ogrid[0:h, 0:w]
    falloff = np.exp(-1.6 * (((xx - cx) ** 2 + (yy - cy) ** 2) / (r * r))).astype(np.float32) * float(strength)
    return falloff[:, :, None] * np.array(color_bgr, dtype=np.float32).reshape(1, 1, 3)


def composite_occluded_layers(
    base_bgr,
    *,
    behind_bgra=None,
    person_matte=None,
    front_person_mask=None,
    front_bgra=None,
    contact_shadow=None,
    local_light=None,
    light_wrap_strength=0.0,
):
    """Composite behind-person 3D, contact shadow, local bounce light, person matte, and front 3D layers."""
    import cv2
    import numpy as np

    out = base_bgr.astype(np.float32).copy()
    h, w = out.shape[:2]
    matte = None
    if person_matte is not None:
        matte = person_matte.astype(np.float32)
        if matte.max() > 1.01:
            matte = matte / 255.0
        if matte.shape[:2] != (h, w):
            matte = cv2.resize(matte, (w, h), interpolation=cv2.INTER_LINEAR)
        matte = np.clip(matte, 0.0, 1.0)

    if behind_bgra is not None:
        a = behind_bgra[:, :, 3].astype(np.float32) / 255.0
        if matte is not None:
            a = a * (1.0 - matte)
        out = behind_bgra[:, :, :3].astype(np.float32) * a[:, :, None] + out * (1.0 - a[:, :, None])

    if contact_shadow is not None:
        sh = np.clip(contact_shadow.astype(np.float32), 0.0, 0.95)
        out = out * (1.0 - sh[:, :, None])

    if local_light is not None:
        ll = local_light.astype(np.float32)
        if matte is not None:
            ll = ll * matte[:, :, None]
        out = np.clip(out + ll, 0.0, 255.0)

    if light_wrap_strength and float(light_wrap_strength) > 0.0 and matte is not None and behind_bgra is not None:
        dil = cv2.GaussianBlur(matte, (0, 0), sigmaX=7.0, sigmaY=7.0)
        rim = np.clip((dil - matte) * 2.2, 0.0, 1.0) * matte
        bg_glow = cv2.GaussianBlur(behind_bgra[:, :, :3].astype(np.float32), (0, 0), sigmaX=9.0, sigmaY=9.0)
        bg_a = cv2.GaussianBlur(behind_bgra[:, :, 3].astype(np.float32) / 255.0, (0, 0), sigmaX=9.0, sigmaY=9.0)
        out = np.clip(out + bg_glow * (rim * bg_a * float(light_wrap_strength))[:, :, None], 0.0, 255.0)

    if front_bgra is not None:
        a = front_bgra[:, :, 3].astype(np.float32) / 255.0
        if front_person_mask is not None:
            fpm = front_person_mask.astype(np.float32)
            if fpm.max() > 1.01:
                fpm = fpm / 255.0
            if fpm.shape[:2] != (h, w):
                fpm = cv2.resize(fpm, (w, h), interpolation=cv2.INTER_LINEAR)
            a = a * (1.0 - np.clip(fpm, 0.0, 1.0))
        out = front_bgra[:, :, :3].astype(np.float32) * a[:, :, None] + out * (1.0 - a[:, :, None])

    return np.clip(out, 0.0, 255.0).astype(np.uint8)


def _sample_center(sample):
    if 'xy' in sample:
        return sample['xy']
    if 'midpoint' in sample:
        return sample['midpoint']
    if 'quad' in sample:
        q = sample['quad']
        return [sum(p[0] for p in q) / 4.0, sum(p[1] for p in q) / 4.0]
    return None


def audit_mixed_media_sequence(
    tracks_dict,
    *,
    segments=None,
    matte_edge_jitter=None,
    contact_drifts_px=None,
    max_drift_px=12.0,
    max_lost_ratio=0.15,
    max_jump_px=80.0,
    max_edge_jitter=0.18,
):
    """Audit tracking drift, lost intervals, matte edge jitter, and adjacent-segment motif repetition."""
    issues = []
    metrics = {'tracks': {}, 'repeated_segments': []}

    for tid, tdata in (tracks_dict or {}).items():
        samples = tdata.get('samples', [])
        n = len(samples)
        lost_count = sum(1 for s in samples if s.get('lost'))
        lost_ratio = (lost_count / float(n)) if n else 0.0
        drifts = [float(s['reanchor_drift_px']) for s in samples if 'reanchor_drift_px' in s]
        max_drift = max(drifts) if drifts else None

        max_step = 0.0
        prev_c = None
        for s in samples:
            c = _sample_center(s)
            if c is not None and prev_c is not None:
                step = math.hypot(c[0] - prev_c[0], c[1] - prev_c[1])
                if step > max_step:
                    max_step = step
            prev_c = c

        metrics['tracks'][tid] = {
            'frames': n, 'lost_count': lost_count, 'lost_ratio': round(lost_ratio, 4),
            'max_reanchor_drift_px': (round(max_drift, 3) if max_drift is not None else None),
            'max_step_jump_px': round(max_step, 3),
        }
        if lost_ratio > float(max_lost_ratio):
            issues.append({
                'code': 'track_lost_ratio_high', 'track': tid, 'severity': 'warning',
                'detail': f'Track {tid!r} lost {lost_count}/{n} frames ({lost_ratio:.1%}); add re-anchors or inspect occlusion.',
            })
        if max_drift is not None and max_drift > float(max_drift_px):
            issues.append({
                'code': 'reanchor_drift_high', 'track': tid, 'severity': 'warning',
                'detail': f'Track {tid!r} drifted {max_drift:.1f}px before re-anchor (limit {max_drift_px}px).',
            })
        if max_step > float(max_jump_px):
            issues.append({
                'code': 'trajectory_step_jump', 'track': tid, 'severity': 'warning',
                'detail': f'Track {tid!r} jumped {max_step:.1f}px in a single frame (limit {max_jump_px}px).',
            })

    if contact_drifts_px is not None:
        max_contact = max((float(v) for v in contact_drifts_px), default=0.0)
        metrics['max_contact_drift_px'] = round(max_contact, 3)
        if max_contact > float(max_drift_px):
            issues.append({
                'code': 'contact_drift_high', 'severity': 'warning',
                'detail': f'Contact point drifted {max_contact:.1f}px from hand/foot anchor (limit {max_drift_px}px).',
            })

    if matte_edge_jitter is not None:
        jitter = float(matte_edge_jitter)
        metrics['matte_edge_jitter'] = round(jitter, 4)
        if jitter > float(max_edge_jitter):
            issues.append({
                'code': 'matte_edge_jitter_high', 'severity': 'warning',
                'detail': f'Matte boundary jitter {jitter:.3f} exceeds {max_edge_jitter}; stabilize alpha or feather edges.',
            })

    if isinstance(segments, list) and len(segments) >= 2:
        for i in range(1, len(segments)):
            prev_s, curr_s = segments[i - 1], segments[i]
            if not isinstance(prev_s, dict) or not isinstance(curr_s, dict) or curr_s.get('intentional_motif_repeat'):
                continue
            for key in ('collage_form', 'composition_mode', 'camera_motion_family'):
                v0, v1 = prev_s.get(key), curr_s.get(key)
                if v0 and v1 and v0 == v1:
                    metrics['repeated_segments'].append({'index': i, 'field': key, 'value': v1})
                    issues.append({
                        'code': 'adjacent_visual_form_repeat', 'severity': 'warning',
                        'detail': f'Segment {i} repeats {key}={v1!r} from segment {i - 1} without intentional_motif_repeat.',
                    })

    return {
        'status': 'attention' if issues else 'passed',
        'issues': issues,
        'metrics': metrics,
        'continuous_visual_review': 'unverified',
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--spec', required=True, help='Path to mixed-media tracking spec JSON')
    parser.add_argument('--out', required=True, help='New output directory for tracks and diagnostic PNGs')
    args = parser.parse_args(argv)
    try:
        report = execute(args)
        editor.emit(report)
        return 0
    except Exception as exc:
        editor.emit({'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'})
        return 1


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
