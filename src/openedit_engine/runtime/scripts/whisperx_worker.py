#!/usr/bin/env python3
"""Isolated WhisperX (BSD-2-Clause) worker for phoneme-level forced word alignment and optional pyannote diarization."""
import argparse
import gc
import json
import os
from pathlib import Path
import sys

import torch
import whisperx


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--audio', required=True, help='16 kHz mono WAV extracted by transcribe.py')
    parser.add_argument('--segments-in', required=True, help='Input segments JSON')
    parser.add_argument('--segments-out', required=True, help='Output refined segments JSON')
    parser.add_argument('--language', required=True, help='ISO language code such as zh or en')
    parser.add_argument('--device', choices=('cpu', 'cuda'), default='cpu')
    parser.add_argument('--align-model', default=None, help='Optional explicit HuggingFace/local wav2vec2 align model')
    parser.add_argument('--diarize', action='store_true')
    parser.add_argument('--hf-token-env', default='HF_TOKEN', help='Environment variable holding HF read token for pyannote')
    args = parser.parse_args(argv)

    os.environ.setdefault('TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD', '1')
    payload = json.loads(Path(args.segments_in).read_text(encoding='utf-8'))
    segments = payload.get('segments') or []

    audio = whisperx.load_audio(str(Path(args.audio).resolve()))
    device = 'cuda' if (args.device == 'cuda' and torch.cuda.is_available()) else 'cpu'

    align_kw = {'language_code': args.language, 'device': device}
    if args.align_model:
        align_kw['model_name'] = args.align_model
    model_a, metadata = whisperx.load_align_model(**align_kw)
    aligned = whisperx.align(
        segments,
        model_a,
        metadata,
        audio,
        device,
        return_char_alignments=False,
    )
    del model_a
    gc.collect()
    if device == 'cuda':
        torch.cuda.empty_cache()

    if args.diarize:
        token = os.environ.get(args.hf_token_env or 'HF_TOKEN', '').strip()
        if not token:
            raise ValueError(f'Missing non-empty HF token in env var {args.hf_token_env!r} for pyannote diarization')
        diarize_cls = getattr(whisperx, 'DiarizationPipeline', None)
        if diarize_cls is None:
            from whisperx.diarize import DiarizationPipeline as diarize_cls  # noqa: N813
        diarize_model = diarize_cls(use_auth_token=token, device=device)
        diarize_segments = diarize_model(str(Path(args.audio).resolve()))
        aligned = whisperx.assign_word_speakers(diarize_segments, aligned)

    Path(args.segments_out).write_text(
        json.dumps(aligned, ensure_ascii=False, indent=1),
        encoding='utf-8',
    )
    print(json.dumps({
        'status': 'passed',
        'device': device,
        'segments': len(aligned.get('segments') or []),
        'diarized': bool(args.diarize),
    }, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
