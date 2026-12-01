"""Isolated CUDA PyTorch worker for all-in-one music structure analysis (allin1_infer)."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stems-dir', required=True)
    parser.add_argument('--out-json', required=True)
    parser.add_argument('--model', default='harmonix-all')
    parser.add_argument('--device', default='cuda')
    parser.add_argument('--snapshot', required=True)
    args = parser.parse_args(argv)

    with tempfile.TemporaryDirectory(prefix='oe-allin1-work-') as td:
        work = Path(td)
        snapshot = Path(args.snapshot).resolve(strict=True)
        hub = work / 'hub'
        repo = hub / 'models--taejunkim--allinone'
        os.environ['HF_HUB_CACHE'] = str(hub)
        os.environ['HF_HUB_OFFLINE'] = '1'

        import torch
        import allin1_infer
        from allin1_infer.models.loaders import ENSEMBLE_MODELS, NAME_TO_FILE

        staged = repo / 'snapshots' / snapshot.name
        staged.mkdir(parents=True)
        for fold in ENSEMBLE_MODELS.get(args.model, [args.model]):
            filename = NAME_TO_FILE[fold]
            # HF cache files can be symlinks. Link the underlying checkpoint into the temporary cache.
            source = (snapshot / filename).resolve(strict=True)
            destination = staged / filename
            try:
                os.link(source, destination)
            except OSError:
                shutil.copyfile(source, destination)
        # bootstrap installs the pinned files directly, so its cache may have no refs/main.
        (repo / 'refs').mkdir()
        (repo / 'refs' / 'main').write_text(snapshot.name, encoding='ascii')

        dev = 'cuda' if (args.device == 'cuda' and torch.cuda.is_available()) else 'cpu'
        stems_dir = Path(args.stems_dir).resolve()
        stems = {name: stems_dir / f'stem-{name}.wav' for name in ('bass', 'drums', 'other', 'vocals')}
        res = allin1_infer.analyze(
            stems_input=stems,
            out_dir=None,
            model=args.model,
            device=dev,
            demix_dir=str(work / 'demix'),
            spec_dir=str(work / 'spec'),
            keep_byproducts=False,
            overwrite=True,
            multiprocess=False,
        )
    if isinstance(res, list):
        res = res[0]
    segs = [
        {'label': str(s.label), 'start': round(float(s.start), 4), 'end': round(float(s.end), 4)}
        for s in (getattr(res, 'segments', None) or [])
    ]
    payload = {
        'status': 'passed',
        'model': args.model,
        'device': dev,
        'bpm': round(float(getattr(res, 'bpm', 0.0) or 0.0), 3),
        'beats': [round(float(x), 4) for x in (getattr(res, 'beats', None) or [])],
        'downbeats': [round(float(x), 4) for x in (getattr(res, 'downbeats', None) or [])],
        'beat_positions': [int(x) for x in (getattr(res, 'beat_positions', None) or [])],
        'segments': segs,
    }
    Path(args.out_json).resolve().write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
