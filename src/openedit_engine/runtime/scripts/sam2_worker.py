#!/usr/bin/env python3
"""Isolated PyTorch CUDA worker for Meta SAM 2 (Apache-2.0) video object segmentation & propagation."""
import argparse
import contextlib
import json
import os
from pathlib import Path
import sys

import numpy as np
from PIL import Image
import torch

from sam2.build_sam import build_sam2_video_predictor


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--frames-dir', required=True)
    parser.add_argument('--model', required=True)
    parser.add_argument('--model-cfg', required=True)
    parser.add_argument('--out-masks-dir', required=True)
    parser.add_argument('--frame-idx', type=int, default=0)
    parser.add_argument('--points-json', default=None, help='Optional JSON list of [x, y, label] rows')
    parser.add_argument('--box-json', default=None, help='Optional JSON list [x1, y1, x2, y2]')
    parser.add_argument('--device', choices=('auto', 'cuda', 'cpu'), default='auto')
    args = parser.parse_args(argv)

    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['TRANSFORMERS_OFFLINE'] = '1'

    if args.device == 'cuda' and not torch.cuda.is_available():
        sys.stderr.write('CUDA requested for SAM 2, but torch.cuda.is_available() is False\n')
        return 2
    use_cuda = args.device in ('auto', 'cuda') and torch.cuda.is_available()
    device = torch.device('cuda' if use_cuda else 'cpu')

    frames_dir = Path(args.frames_dir).resolve()
    out_dir = Path(args.out_masks_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    ckpt = Path(args.model).resolve()
    if not ckpt.is_file():
        sys.stderr.write(f'SAM 2 checkpoint not found: {ckpt}\n')
        return 3

    points = None
    labels = None
    if args.points_json:
        raw_pts = json.loads(args.points_json)
        if raw_pts:
            points = np.array([[float(p[0]), float(p[1])] for p in raw_pts], dtype=np.float32)
            labels = np.array([int(p[2]) for p in raw_pts], dtype=np.int32)

    box = None
    if args.box_json:
        raw_box = json.loads(args.box_json)
        if raw_box:
            box = np.array([float(v) for v in raw_box], dtype=np.float32)

    if points is None and box is None:
        sys.stderr.write('SAM 2 worker requires at least one of --points-json or --box-json\n')
        return 4

    if use_cuda:
        torch.cuda.reset_peak_memory_stats(device)

    predictor = build_sam2_video_predictor(args.model_cfg, str(ckpt), device=device)
    amp_ctx = (
        torch.amp.autocast('cuda', dtype=torch.bfloat16)
        if use_cuda
        else contextlib.nullcontext()
    )
    frame_files = sorted(frames_dir.glob('*.jpg'))
    total_frames = len(frame_files)
    masks_by_idx = {}

    with torch.inference_mode(), amp_ctx:
        state = predictor.init_state(video_path=str(frames_dir))
        predictor.add_new_points_or_box(
            inference_state=state,
            frame_idx=int(args.frame_idx),
            obj_id=1,
            points=points,
            labels=labels,
            box=box,
        )
        for f_idx, obj_ids, mask_logits in predictor.propagate_in_video(state):
            for i, oid in enumerate(obj_ids):
                if int(oid) == 1:
                    masks_by_idx[int(f_idx)] = (mask_logits[i] > 0.0).cpu().numpy().squeeze()
                    break
        if int(args.frame_idx) > 0:
            for f_idx, obj_ids, mask_logits in predictor.propagate_in_video(state, reverse=True):
                if int(f_idx) in masks_by_idx:
                    continue
                for i, oid in enumerate(obj_ids):
                    if int(oid) == 1:
                        masks_by_idx[int(f_idx)] = (mask_logits[i] > 0.0).cpu().numpy().squeeze()
                        break

    for idx in range(total_frames):
        mask = masks_by_idx.get(idx)
        if mask is None:
            with Image.open(frame_files[idx]) as im:
                w, h = im.size
            arr = np.zeros((h, w), dtype=np.uint8)
        else:
            arr = (np.asarray(mask, dtype=bool).astype(np.uint8)) * 255
        Image.fromarray(arr, mode='L').save(out_dir / f'{idx:05d}.png')

    peak_vram_mb = round(torch.cuda.max_memory_allocated(device) / (1024.0 * 1024.0), 1) if use_cuda else 0.0
    print(json.dumps({
        'status': 'passed',
        'device': str(device),
        'frames': total_frames,
        'peak_vram_mb': peak_vram_mb,
    }, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
