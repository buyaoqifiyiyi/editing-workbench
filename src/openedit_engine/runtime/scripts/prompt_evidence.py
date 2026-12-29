#!/usr/bin/env python3
"""On-demand local visual reference inspection (SigLIP 2 ONNX) and video motion evidence extraction.

Never invoked implicitly during lightweight text-only lint/preflight/dry-run.
All visual and motion metrics are explicitly labeled as local approximations that
require human or host visual review rather than claiming deterministic proof.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
from typing import Any

import numpy as np
import runtime_core as core
import runtime_paths

MAX_IMAGE_BYTES = 30 * 1024 * 1024
IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp'}
VIDEO_EXTS = {'.mp4', '.mov', '.mkv', '.webm', '.avi', '.m4v'}

_SIGLIP2_CACHE: dict[str, Any] = {
    'dir': None,
    'vis_sess': None,
    'txt_sess': None,
    'tok': None,
    'provider': None,
    'error': None,
}


def _is_remote_url(raw: str) -> bool:
    low = str(raw or '').strip().lower()
    return low.startswith(('http://', 'https://', 'ftp://', 'data:', 'file://'))


def _reject_remote_url(raw: str, label: str) -> str:
    text = str(raw or '').strip()
    if not text:
        raise ValueError(f'{label} path cannot be empty')
    if _is_remote_url(text):
        raise ValueError(f'{label} only accepts local file paths, not remote URLs: {text[:80]}')
    return text


def _validate_local_image(raw: str, label: str = 'reference image') -> Path:
    text = _reject_remote_url(raw, label)
    p = Path(os.path.expandvars(text)).expanduser().resolve()
    if not p.is_file():
        raise ValueError(f'{label} does not exist: {p}')
    if p.suffix.lower() not in IMAGE_EXTS:
        raise ValueError(f'{label} has unsupported image extension {p.suffix!r}: {p.name}')
    size = p.stat().st_size
    if size <= 0 or size > MAX_IMAGE_BYTES:
        raise ValueError(f'{label} size ({size} bytes) exceeds allowed limit ({MAX_IMAGE_BYTES} bytes)')
    return p


def _load_rgb_image(path: Path) -> np.ndarray:
    from PIL import Image
    try:
        with Image.open(path) as im:
            rgb = im.convert('RGB')
            return np.asarray(rgb, dtype=np.uint8)
    except Exception as exc:
        raise ValueError(f'Failed to decode local image {path.name}: {exc}') from exc


def _image_dhash(rgb: np.ndarray) -> str:
    from PIL import Image
    small = np.asarray(Image.fromarray(rgb).convert('L').resize((9, 8), Image.Resampling.BILINEAR), dtype=np.int16)
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    val = 0
    for b in bits:
        val = (val << 1) | int(bool(b))
    return f'{val:016x}'


def _dhash_distance(h1: str, h2: str) -> int:
    return (int(h1, 16) ^ int(h2, 16)).bit_count()


def _load_siglip2_bundle() -> tuple[Any, Any, Any, Path, str] | tuple[None, None, None, None, str]:
    siglip_dir = runtime_paths.discover_model('siglip2')
    if siglip_dir is None:
        return None, None, None, None, 'SigLIP 2 ONNX model bundle not installed locally'
    dir_str = str(Path(siglip_dir).resolve())
    if _SIGLIP2_CACHE['dir'] == dir_str and _SIGLIP2_CACHE['vis_sess'] is not None:
        return (
            _SIGLIP2_CACHE['vis_sess'],
            _SIGLIP2_CACHE['txt_sess'],
            _SIGLIP2_CACHE['tok'],
            Path(dir_str),
            str(_SIGLIP2_CACHE['provider'] or 'CPU'),
        )
    try:
        import onnxruntime as ort
        from tokenizers import Tokenizer
        import shot_search

        vis_onnx, txt_onnx, tok_path = shot_search._find_siglip2_files(siglip_dir)
        providers = runtime_paths.resolve_ort_providers(
            ort.get_available_providers(), device='cpu', gpu=False,
        )
        vis_sess = ort.InferenceSession(str(vis_onnx), providers=providers)
        txt_sess = ort.InferenceSession(str(txt_onnx), providers=providers)
        tok = Tokenizer.from_file(str(tok_path))
        prov = vis_sess.get_providers()[0]
        _SIGLIP2_CACHE.update({
            'dir': dir_str,
            'vis_sess': vis_sess,
            'txt_sess': txt_sess,
            'tok': tok,
            'provider': prov,
            'error': None,
        })
        return vis_sess, txt_sess, tok, Path(dir_str), prov
    except Exception as exc:
        _SIGLIP2_CACHE['error'] = str(exc)
        return None, None, None, None, f'SigLIP 2 ONNX init failed: {exc}'


def _siglip2_text_embedding(text: str, txt_sess: Any, tok: Any) -> np.ndarray:
    enc = tok.encode(str(text or '').strip())
    raw_ids = list(enc.ids)
    if 1 not in raw_ids:
        raw_ids = raw_ids[:63] + [1]
    if len(raw_ids) < 64:
        raw_ids = raw_ids + [0] * (64 - len(raw_ids))
    else:
        raw_ids = raw_ids[:64]
    ids_arr = np.array([raw_ids], dtype=np.int64)
    out_names = [o.name for o in txt_sess.get_outputs()]
    out_idx = out_names.index('pooler_output') if 'pooler_output' in out_names else -1
    emb = txt_sess.run(None, {'input_ids': ids_arr})[out_idx][0].astype(np.float32)
    return emb / (float(np.linalg.norm(emb)) + 1e-12)


def _score_expected_vs_conflict(
    img_emb: np.ndarray,
    expected: str,
    conflict: str,
    txt_sess: Any,
    tok: Any,
) -> tuple[float | None, float | None, float | None, str]:
    exp_score = round(float(img_emb @ _siglip2_text_embedding(expected, txt_sess, tok)), 4) if expected else None
    conf_score = round(float(img_emb @ _siglip2_text_embedding(conflict, txt_sess, tok)), 4) if conflict else None
    margin = round(exp_score - conf_score, 4) if (exp_score is not None and conf_score is not None) else None
    clue = 'inconclusive'
    if margin is not None:
        if margin < -0.015:
            clue = 'conflict_stronger'
        elif margin > 0.015:
            clue = 'expected_stronger'
    return exp_score, conf_score, margin, clue


def inspect_reference_images(
    ref_paths: list[str],
    *,
    checks: list[dict[str, Any]] | None = None,
    prompt_slot_hints: dict[int, str] | None = None,
    strict_paths: bool = False,
) -> dict[str, Any]:
    """Inspect reference images while strictly preserving 1-based slot indices across missing/remote entries."""
    items: list[dict[str, Any]] = []
    slot_status: dict[int, tuple[str, str]] = {}
    rgbs: dict[int, np.ndarray] = {}
    hashes: dict[int, str] = {}
    sha_map: dict[str, list[int]] = {}
    warnings: list[str] = []

    for idx, raw in enumerate(ref_paths or [], 1):
        raw_str = str(raw or '').strip()
        if not raw_str:
            if strict_paths:
                raise ValueError(f'ref[{idx}] path cannot be empty')
            slot_status[idx] = ('not_checked', 'empty_ref_path')
            items.append({
                'ref_index': idx,
                'status': 'not_checked',
                'reason': 'empty_ref_path',
                'name': None,
            })
            warnings.append(f'Reference @Image{idx} path is empty; marked not_checked while preserving slot indices.')
            continue

        if _is_remote_url(raw_str):
            if strict_paths:
                raise ValueError(f'ref[{idx}] only accepts local file paths, not remote URLs: {raw_str[:80]}')
            slot_status[idx] = ('not_checked', 'remote_url_not_fetched')
            items.append({
                'ref_index': idx,
                'status': 'not_checked',
                'reason': 'remote_url_not_fetched',
                'name': raw_str[:80],
            })
            warnings.append(
                f'Reference @Image{idx} is a remote URL and was not fetched locally (status=not_checked); '
                'slot index preserved.'
            )
            continue

        p = Path(os.path.expandvars(raw_str)).expanduser().resolve()
        if not p.is_file():
            if strict_paths:
                raise ValueError(f'ref[{idx}] does not exist: {p}')
            slot_status[idx] = ('missing_local_file', 'missing_local_file')
            items.append({
                'ref_index': idx,
                'status': 'missing_local_file',
                'reason': 'missing_local_file',
                'name': p.name,
            })
            warnings.append(
                f'Reference @Image{idx} local file is missing ({p.name}); marked missing_local_file '
                'while preserving original 1-based slot indices.'
            )
            continue

        try:
            path = _validate_local_image(raw_str, f'ref[{idx}]')
            rgb = _load_rgb_image(path)
        except ValueError as exc:
            if strict_paths:
                raise
            slot_status[idx] = ('not_checked', str(exc))
            items.append({
                'ref_index': idx,
                'status': 'not_checked',
                'reason': str(exc),
                'name': p.name,
            })
            warnings.append(f'Reference @Image{idx} could not be decoded locally (status=not_checked): {exc}')
            continue

        h, w = int(rgb.shape[0]), int(rgb.shape[1])
        dhash = _image_dhash(rgb)
        sha = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
        rgbs[idx] = rgb
        hashes[idx] = dhash
        sha_map.setdefault(sha, []).append(idx)
        slot_status[idx] = ('ok', 'ok')
        items.append({
            'ref_index': idx,
            'status': 'ok',
            'name': path.name,
            'width': w,
            'height': h,
            'aspect': round(w / max(1, h), 3),
            'dhash': dhash,
        })

    # Near-duplicate detection only across actually decoded local slots, preserving original 1-based indices
    duplicate_pairs = []
    valid_indices = sorted(hashes.keys())
    for pos_a, idx_a in enumerate(valid_indices):
        for idx_b in valid_indices[pos_a + 1:]:
            dist = _dhash_distance(hashes[idx_a], hashes[idx_b])
            if dist <= 4:
                duplicate_pairs.append({'refs': [idx_a, idx_b], 'dhash_distance': dist})
                warnings.append(
                    f'Reference images @Image{idx_a} and @Image{idx_b} are near-identical (dhash distance={dist}); '
                    'remove duplicate slots to avoid wasted reference budget.'
                )

    explicit_checks = list(checks or [])
    slot_hints = dict(prompt_slot_hints or {})
    needs_vision = bool(explicit_checks or slot_hints)

    vision_status = 'not_checked'
    vision_provider = None
    vision_note = 'No image-text checks requested.'
    check_results: list[dict[str, Any]] = []
    slot_alignment: list[dict[str, Any]] = []

    if needs_vision:
        if not rgbs:
            vision_status = 'not_checked'
            vision_note = 'No locally readable reference images available for SigLIP 2 inspection.'
            for chk in explicit_checks:
                if not isinstance(chk, dict):
                    continue
                try:
                    ridx = int(chk.get('ref_index') or 0)
                except (TypeError, ValueError):
                    continue
                st, reason = slot_status.get(ridx, ('not_checked', 'ref_index_out_of_range'))
                check_results.append({
                    'ref_index': ridx,
                    'status': 'not_checked',
                    'reason': reason if st != 'ok' else 'no_local_images',
                    'expected': str(chk.get('expected') or '').strip(),
                    'conflict': str(chk.get('conflict') or '').strip(),
                    'source': 'siglip2_onnx',
                })
            for ridx in sorted(slot_hints):
                st, reason = slot_status.get(ridx, ('not_checked', 'ref_index_out_of_range'))
                slot_alignment.append({
                    'ref_index': ridx,
                    'status': 'not_checked',
                    'reason': reason,
                    'source': 'siglip2_onnx',
                })
        else:
            vis_sess, txt_sess, tok, model_dir, prov_or_err = _load_siglip2_bundle()
            if vis_sess is None:
                vision_status = 'unavailable'
                vision_note = prov_or_err
                for chk in explicit_checks:
                    if not isinstance(chk, dict):
                        continue
                    try:
                        ridx = int(chk.get('ref_index') or 0)
                    except (TypeError, ValueError):
                        continue
                    st, reason = slot_status.get(ridx, ('not_checked', 'ref_index_out_of_range'))
                    check_results.append({
                        'ref_index': ridx,
                        'status': 'not_checked',
                        'reason': 'vision_model_unavailable' if st == 'ok' else reason,
                        'expected': str(chk.get('expected') or '').strip(),
                        'conflict': str(chk.get('conflict') or '').strip(),
                        'source': 'siglip2_onnx',
                    })
                for ridx in sorted(slot_hints):
                    st, reason = slot_status.get(ridx, ('not_checked', 'ref_index_out_of_range'))
                    slot_alignment.append({
                        'ref_index': ridx,
                        'status': 'not_checked',
                        'reason': 'vision_model_unavailable' if st == 'ok' else reason,
                        'source': 'siglip2_onnx',
                    })
            else:
                import shot_search
                vision_status = 'ok'
                vision_provider = prov_or_err
                vision_note = (
                    'Local SigLIP 2 ONNX cosine clues (approximation only: cannot deterministically count props, '
                    'verify left/right handedness, or prove causal motion; confirm visually).'
                )
                img_embs: dict[int, np.ndarray] = {}
                for idx, rgb in rgbs.items():
                    img_embs[idx] = shot_search._siglip2_image_embedding(rgb, vis_sess, model_dir=model_dir)

                for chk in explicit_checks:
                    if not isinstance(chk, dict):
                        continue
                    try:
                        ridx = int(chk.get('ref_index') or 0)
                    except (TypeError, ValueError):
                        continue
                    expected = str(chk.get('expected') or '').strip()
                    conflict = str(chk.get('conflict') or '').strip()
                    if not expected and not conflict:
                        continue
                    if ridx not in img_embs:
                        st, reason = slot_status.get(ridx, ('not_checked', 'ref_index_out_of_range'))
                        check_results.append({
                            'ref_index': ridx,
                            'status': 'not_checked',
                            'reason': reason if st != 'ok' else 'not_decoded',
                            'expected': expected,
                            'conflict': conflict,
                            'source': 'siglip2_onnx',
                        })
                        continue
                    exp_score, conf_score, margin, clue = _score_expected_vs_conflict(
                        img_embs[ridx], expected, conflict, txt_sess, tok,
                    )
                    if clue == 'conflict_stronger':
                        warnings.append(
                            f'Visual clue on @Image{ridx} (SigLIP 2 approximation): conflict description scored '
                            f'higher than expected ({conf_score} vs {exp_score}, margin={margin}); inspect asset '
                            'visually and clean/replace the image if the conflict is real.'
                        )
                    check_results.append({
                        'ref_index': ridx,
                        'status': 'ok',
                        'expected': expected,
                        'conflict': conflict,
                        'expected_score': exp_score,
                        'conflict_score': conf_score,
                        'margin': margin,
                        'clue': clue,
                        'capability_level': 'approximation',
                        'source': 'siglip2_onnx',
                    })

                for ridx, hint_text in sorted(slot_hints.items()):
                    if not str(hint_text or '').strip():
                        continue
                    if ridx not in img_embs:
                        st, reason = slot_status.get(ridx, ('not_checked', 'ref_index_out_of_range'))
                        slot_alignment.append({
                            'ref_index': ridx,
                            'status': 'not_checked',
                            'reason': reason if st != 'ok' else 'not_decoded',
                            'source': 'siglip2_onnx',
                        })
                        continue
                    clean_hint = str(hint_text).strip()[:160]
                    t_emb = _siglip2_text_embedding(clean_hint, txt_sess, tok)
                    own_score = round(float(img_embs[ridx] @ t_emb), 4)
                    best_idx = ridx
                    best_score = own_score
                    for other_idx, other_emb in img_embs.items():
                        sc = round(float(other_emb @ t_emb), 4)
                        if sc > best_score:
                            best_score = sc
                            best_idx = other_idx
                    swapped_clue = (best_idx != ridx and (best_score - own_score) >= 0.03)
                    if swapped_clue:
                        warnings.append(
                            f'Slot alignment clue (SigLIP 2 approximation): @Image{ridx} description matched '
                            f'@Image{best_idx} higher ({best_score} vs {own_score}); verify reference slot ordering.'
                        )
                    slot_alignment.append({
                        'ref_index': ridx,
                        'status': 'ok',
                        'declared_score': own_score,
                        'best_matching_ref': best_idx,
                        'best_score': best_score,
                        'possible_slot_mismatch': swapped_clue,
                        'capability_level': 'approximation',
                        'source': 'siglip2_onnx',
                    })

    return {
        'capability_level': 'approximation',
        'vision_status': vision_status,
        'vision_provider': vision_provider,
        'vision_note': vision_note,
        'human_review_required': True,
        'refs': items,
        'duplicate_pairs': duplicate_pairs,
        'checks': check_results,
        'slot_alignment': slot_alignment,
        'warnings': warnings,
    }


def inspect_generated_image(
    image_path: str,
    *,
    prompt: str | None = None,
    checks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Inspect a locally generated image independently of reference-slot inspection."""
    path = _validate_local_image(image_path, 'generated image')
    rgb = _load_rgb_image(path)
    h, w = int(rgb.shape[0]), int(rgb.shape[1])
    mean_luma = round(float(np.mean(rgb.astype(np.float32) / 255.0)), 4)
    contrast_std = round(float(np.std(rgb.astype(np.float32) / 255.0)), 4)
    warnings: list[str] = []
    if contrast_std < 0.03:
        warnings.append('Generated image has near-flat contrast; verify it is not blank or collapsed.')

    clean_prompt = str(prompt or '').strip()[:160]
    explicit_checks = [chk for chk in (checks or []) if isinstance(chk, dict)]
    needs_vision = bool(clean_prompt or explicit_checks)

    vision_status = 'not_checked'
    vision_provider = None
    vision_note = 'No image-text checks requested.'
    check_results: list[dict[str, Any]] = []
    prompt_alignment: dict[str, Any] = {'status': 'not_checked'}

    if needs_vision:
        vis_sess, txt_sess, tok, model_dir, prov_or_err = _load_siglip2_bundle()
        if vis_sess is None:
            vision_status = 'unavailable'
            vision_note = prov_or_err
            if clean_prompt:
                prompt_alignment = {
                    'status': 'not_checked',
                    'reason': 'vision_model_unavailable',
                    'source': 'siglip2_onnx',
                }
            for chk in explicit_checks:
                expected = str(chk.get('expected') or '').strip()
                conflict = str(chk.get('conflict') or '').strip()
                if not expected and not conflict:
                    continue
                check_results.append({
                    'status': 'not_checked',
                    'reason': 'vision_model_unavailable',
                    'expected': expected,
                    'conflict': conflict,
                    'source': 'siglip2_onnx',
                })
        else:
            import shot_search
            vision_status = 'ok'
            vision_provider = prov_or_err
            vision_note = (
                'Local SigLIP 2 ONNX cosine clues on generated image (approximation only; confirm visually).'
            )
            img_emb = shot_search._siglip2_image_embedding(rgb, vis_sess, model_dir=model_dir)
            if clean_prompt:
                t_emb = _siglip2_text_embedding(clean_prompt, txt_sess, tok)
                prompt_alignment = {
                    'status': 'ok',
                    'prompt_score': round(float(img_emb @ t_emb), 4),
                    'capability_level': 'approximation',
                    'source': 'siglip2_onnx',
                }
            for chk in explicit_checks:
                expected = str(chk.get('expected') or '').strip()
                conflict = str(chk.get('conflict') or '').strip()
                if not expected and not conflict:
                    continue
                exp_score, conf_score, margin, clue = _score_expected_vs_conflict(
                    img_emb, expected, conflict, txt_sess, tok,
                )
                if clue == 'conflict_stronger':
                    warnings.append(
                        f'Visual clue on generated image (SigLIP 2 approximation): conflict description scored '
                        f'higher than expected ({conf_score} vs {exp_score}, margin={margin}); inspect image visually.'
                    )
                check_results.append({
                    'status': 'ok',
                    'expected': expected,
                    'conflict': conflict,
                    'expected_score': exp_score,
                    'conflict_score': conf_score,
                    'margin': margin,
                    'clue': clue,
                    'capability_level': 'approximation',
                    'source': 'siglip2_onnx',
                })

    return {
        'kind': 'image',
        'capability_level': 'approximation',
        'media_name': path.name,
        'width': w,
        'height': h,
        'mean_luma': mean_luma,
        'contrast_std': contrast_std,
        'vision_status': vision_status,
        'vision_provider': vision_provider,
        'vision_note': vision_note,
        'checks': check_results,
        'prompt_alignment': prompt_alignment,
        'human_review_required': True,
        'warnings': list(dict.fromkeys(warnings)),
    }


def analyze_video_motion(
    video_path: str,
    *,
    expected_single_shot: bool = True,
    max_frames: int = 720,
    min_stall_sec: float = 0.28,
) -> dict[str, Any]:
    """Analyze a local generated video for center-subject low-motion stalls and abrupt visual jumps.

    Reuses runtime_core path validation + ffmpeg file protocol whitelist + media_qc.scan_ai_residue.
    Returns approximation clues only (never claims flash frames or global motion are proven bloopers).
    """
    _reject_remote_url(video_path, 'video media')
    target = core.local_media_path(str(video_path), Path.cwd(), 'generated video evidence')
    p = Path(target)
    if p.suffix.lower() not in VIDEO_EXTS:
        raise ValueError(f'Unsupported video extension {p.suffix!r}: {p.name}')

    probed = core.run([
        core.tool('ffprobe'), '-v', 'error', '-protocol_whitelist', 'file',
        '-show_entries',
        'format=duration:stream=index,codec_type,width,height,r_frame_rate,avg_frame_rate,duration',
        '-of', 'json', target,
    ])
    pdata = json.loads(probed.stdout or '{}')
    streams = pdata.get('streams') or []
    vstream = next((s for s in streams if s.get('codec_type') == 'video'), None)
    if vstream is None:
        raise ValueError(f'No video stream found in {p.name}')

    import media_qc
    fps = (
        media_qc._parse_fps_str(vstream.get('avg_frame_rate'))
        or media_qc._parse_fps_str(vstream.get('r_frame_rate'))
        or 24.0
    )
    raw_dur = vstream.get('duration') or (pdata.get('format') or {}).get('duration')
    dur_s = float(raw_dur) if raw_dur is not None else 0.0
    if dur_s <= 0.0:
        raise ValueError(f'Invalid or zero duration video: {p.name}')

    scan_fps = fps
    if dur_s * fps > max_frames:
        scan_fps = max(4.0, max_frames / dur_s)

    vf = (
        'scale=160:90,format=gray'
        if abs(scan_fps - fps) < 0.01
        else f'fps={scan_fps:.6f},scale=160:90,format=gray'
    )
    cmd = [
        core.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin',
        '-protocol_whitelist', 'file', '-i', target,
        '-map', f"0:{vstream['index']}", '-vf', vf, '-f', 'rawvideo', '-pix_fmt', 'gray', '-',
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        timeout=180,
        check=True,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )
    frame_bytes = 160 * 90
    raw = proc.stdout or b''
    n_frames = len(raw) // frame_bytes
    if n_frames < 4:
        raise ValueError(f'Video has too few decoded frames ({n_frames}) for motion analysis')

    frames_u8 = np.frombuffer(raw[:n_frames * frame_bytes], dtype=np.uint8).reshape(n_frames, 90, 160)
    frames_f = frames_u8.astype(np.float32)

    full_diff = np.mean(np.abs(frames_f[1:] - frames_f[:-1]), axis=(1, 2))
    center_u8 = frames_u8[:, 12:78, 35:125]
    center_f = center_u8.astype(np.float32)
    center_diff = np.mean(np.abs(center_f[1:] - center_f[:-1]), axis=(1, 2))

    motion_method = 'center_gray_diff'
    center_mag = center_diff
    try:
        import cv2
        mags = []
        for idx in range(n_frames - 1):
            flow = cv2.calcOpticalFlowFarneback(
                center_u8[idx], center_u8[idx + 1], None,
                0.5, 2, 11, 2, 5, 1.1, 0,
            )
            mag = np.sqrt(flow[..., 0] ** 2 + flow[..., 1] ** 2)
            mags.append(float(np.percentile(mag, 75)))
        center_mag = np.asarray(mags, dtype=np.float32)
        motion_method = 'center_farneback_p75'
    except Exception:
        pass

    med_mag = float(np.median(center_mag))
    p75_mag = float(np.percentile(center_mag, 75))
    p25_mag = float(np.percentile(center_mag, 25))
    low_thresh = max(0.22, min(med_mag * 0.58, p75_mag * 0.45)) if motion_method == 'center_farneback_p75' else max(1.6, min(med_mag * 0.55, p75_mag * 0.45))

    min_run_frames = max(3, int(round(min_stall_sec * scan_fps)))
    low_motion_windows: list[dict[str, Any]] = []
    run_start: int | None = None
    for idx, val in enumerate(center_mag):
        is_low = float(val) <= low_thresh
        if is_low and run_start is None:
            run_start = idx
        elif not is_low and run_start is not None:
            run_len = idx - run_start
            if run_len >= min_run_frames:
                low_motion_windows.append({
                    'start_s': round(run_start / scan_fps, 2),
                    'end_s': round(idx / scan_fps, 2),
                    'duration_s': round(run_len / scan_fps, 2),
                    'mean_center_motion': round(float(np.mean(center_mag[run_start:idx])), 3),
                })
            run_start = None
    if run_start is not None:
        run_len = len(center_mag) - run_start
        if run_len >= min_run_frames:
            low_motion_windows.append({
                'start_s': round(run_start / scan_fps, 2),
                'end_s': round(len(center_mag) / scan_fps, 2),
                'duration_s': round(run_len / scan_fps, 2),
                'mean_center_motion': round(float(np.mean(center_mag[run_start:])), 3),
            })

    jump_candidates: list[dict[str, Any]] = []
    med_full = float(np.median(full_diff))
    p90_full = float(np.percentile(full_diff, 90))
    jump_thresh = max(16.0, med_full * 2.4, p90_full * 1.25)
    for idx, val in enumerate(full_diff):
        if float(val) >= jump_thresh:
            a = frames_f[idx].ravel()
            b = frames_f[idx + 1].ravel()
            a_std = float(np.std(a))
            b_std = float(np.std(b))
            corr = float(np.corrcoef(a, b)[0, 1]) if (a_std > 1e-3 and b_std > 1e-3) else 1.0
            rebound = False
            if idx + 2 < n_frames:
                d_skip = float(np.mean(np.abs(frames_f[idx + 2] - frames_f[idx])))
                if d_skip < float(val) * 0.65:
                    rebound = True
            if corr < 0.72 and not rebound:
                jump_candidates.append({
                    'time_s': round((idx + 1) / scan_fps, 2),
                    'frame_diff': round(float(val), 2),
                    'frame_corr': round(corr, 3),
                    'likely_single_frame_flash': False,
                })

    residue = media_qc.scan_ai_residue(target, max_frames=max_frames)
    warnings: list[str] = []
    if low_motion_windows:
        spans = ', '.join(f"{w['start_s']}-{w['end_s']}s" for w in low_motion_windows[:5])
        warnings.append(
            f'Center-zone sustained low-motion clue (approximation) at {spans}; '
            'check dense frames for unwanted character freeze/stall.'
        )
    if expected_single_shot and (jump_candidates or residue.get('internal_cuts')):
        times = sorted({
            *[round(float(j['time_s']), 2) for j in jump_candidates],
            *[round(float(c.get('time_s') or 0.0), 2) for c in (residue.get('internal_cuts') or [])],
        })
        warnings.append(
            f'Unexpected visual jump / possible hard-cut clue in single-shot clip near {times[:5]}s; '
            'verify frame continuity visually (could also be rapid whip/explosion).'
        )

    return {
        'kind': 'video',
        'capability_level': 'approximation',
        'media_name': p.name,
        'duration_s': round(dur_s, 3),
        'width': int(vstream.get('width') or 0),
        'height': int(vstream.get('height') or 0),
        'fps': round(fps, 3),
        'scan_fps': round(scan_fps, 3),
        'scanned_frames': int(n_frames),
        'motion_method': motion_method,
        'motion_stats': {
            'median_center_motion': round(med_mag, 3),
            'p25_center_motion': round(p25_mag, 3),
            'p75_center_motion': round(p75_mag, 3),
            'low_motion_threshold': round(low_thresh, 3),
        },
        'low_motion_windows': low_motion_windows,
        'visual_jump_clues': jump_candidates,
        'ai_residue_summary': {
            'status': residue.get('status'),
            'internal_cuts': residue.get('internal_cuts') or [],
            'head_freeze_frames': residue.get('head_freeze_frames', 0),
            'tail_freeze_frames': residue.get('tail_freeze_frames', 0),
        },
        'expected_single_shot': bool(expected_single_shot),
        'human_review_required': True,
        'limitation_note': (
            'Local optical-flow/frame-diff clues are approximations only; flash frames, rapid impacts, or '
            'intentional stillness can trigger them. Confirm causal physics, handedness, and prop integrity visually.'
        ),
        'warnings': warnings,
    }


def inspect_media_evidence(
    media_path: str,
    *,
    prompt: str | None = None,
    expected_single_shot: bool = True,
    checks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Dispatch local generated image or video to the matching evidence analyzer."""
    text = _reject_remote_url(media_path, 'media')
    p = Path(os.path.expandvars(text)).expanduser().resolve()
    if not p.is_file():
        raise ValueError(f'Media file does not exist: {p}')
    ext = p.suffix.lower()
    if ext in VIDEO_EXTS:
        return analyze_video_motion(str(p), expected_single_shot=expected_single_shot)
    if ext in IMAGE_EXTS:
        return inspect_generated_image(str(p), prompt=prompt, checks=checks)
    raise ValueError(f'Unsupported media extension {ext!r}: expected image or video file')
