"""Inspect or revise one caption in the current FilmCraft sequence."""
import argparse
import math
from pathlib import Path
import sys

import craft_rpc
import filmcraft_backend as film
import runtime_core as core


def command(client, name, /, **params):
    return client.call_tool('command_run', {'id': name, 'params': params})


def caption_index(client, sequence):
    hits = []
    for track in command(client, 'captions.list')['tracks']:
        for cue in track['captions']:
            hits.append(dict(kind='subtitle', id=cue['id'], text=cue['text'], track=track['id'],
                             track_name=track['name'], locked=track['locked'], start=cue['start'], end=cue['end']))
    for track in sequence['video']:
        for clip in track['items']:
            if not any(e['effect'] == 'graphic_text' for e in clip['effects']):
                continue
            layers = command(client, 'graphics.list', clip=clip['clip'])['layers']
            for layer in layers:
                if layer['kind'] == 'text':
                    hits.append(dict(kind='graphic', id=clip['clip'], layer=layer['layer'], text=layer['text'],
                                     track=track['id'], track_name=track['name'],
                                     locked=track['locked'], start=clip['start'], end=clip['end']))
    hits.sort(key=lambda hit: (hit['start'], hit['id'], hit.get('layer', 0)))
    counts = {}
    for hit in hits:
        text = hit['text']
        counts[text] = counts.get(text, 0) + 1
        hit['occurrence'] = counts[text]
    return hits


def review(args):
    source = Path(args.project).resolve(strict=True)
    if source.suffix.lower() != '.fcproj' or not args.text.strip():
        raise ValueError('Provide a FilmCraft .fcproj and nonempty exact caption text')
    if args.replacement is not None and not args.replacement.strip():
        raise ValueError('Replacement text must not be blank')
    with craft_rpc.CraftMcpClient([film.find_cli(), '--project', source, 'mcp']) as client:
        sequence = client.call_tool('sequence_inspect')
        hits = [row for row in caption_index(client, sequence) if row['text'] == args.text]
        if not hits:
            raise ValueError('No exact text match in the active sequence')
        if len(hits) > 1 and args.occurrence is None:
            times = [round(h['start'] / film.TICKS_PER_SEC, 3) for h in hits[:20]]
            raise ValueError(f'{len(hits)} matches; choose --occurrence from 1 to {len(hits)}. Start times: {times}')
        which = 1 if args.occurrence is None else args.occurrence
        if not 1 <= which <= len(hits):
            raise ValueError(f'Occurrence must be in 1..{len(hits)}')
        cue = hits[which - 1]
        retiming = args.start_frame is not None or args.end_frame is not None
        editing = retiming or args.replacement is not None or args.position is not None
        if editing and cue['locked']:
            raise ValueError('The selected caption track is locked')
        rate = sequence['settings']['frame_rate']
        frame_ticks = film.TICKS_PER_SEC * rate['den']
        if retiming:
            if cue['kind'] != 'subtitle':
                raise ValueError('Frame range edits require a native subtitle')
            params = {}
            expected = {edge: cue[edge] for edge in ('start', 'end')}
            for edge, value in (('start', args.start_frame), ('end', args.end_frame)):
                if value is not None:
                    if value < 0:
                        raise ValueError(f'{edge}_frame must be nonnegative')
                    expected[edge] = (value * frame_ticks + rate['num'] // 2) // rate['num']
                    params[edge + 'Frame'] = value
            if expected['end'] <= expected['start']:
                raise ValueError('The subtitle end must follow its start')
            actual = command(client, 'captions.setTimes', caption=cue['id'], **params)
            if any(abs(actual[edge] - ticks) > 1 for edge, ticks in expected.items()):
                raise ValueError('FilmCraft could not apply the requested subtitle range exactly')
            cue.update(start=actual['start'], end=actual['end'])
        if args.position is not None:
            if cue['kind'] != 'graphic':
                raise ValueError('Native caption position is track-wide; individual positioning requires graphic text')
            if not all(math.isfinite(n) for n in args.position):
                raise ValueError('Position coordinates must be finite')
        if args.replacement is not None:
            if cue['kind'] == 'subtitle':
                command(client, 'captions.setText', caption=cue['id'], text=args.replacement)
            else:
                command(client, 'graphics.setText', clip=cue['id'], layer=cue['layer'], text=args.replacement)
        first = -(-cue['start'] * rate['num'] // frame_ticks)
        last = (cue['end'] * rate['num'] - 1) // frame_ticks
        if last < first:
            raise ValueError('The selected caption spans no frame in this sequence')
        frame = (first + last) // 2
        seconds = frame * rate['den'] / rate['num']
        geometry = None
        if cue['kind'] == 'graphic':
            command(client, 'playhead.set', frame=frame)
            if args.position is not None:
                command(client, 'graphics.set', clip=cue['id'], layer=cue['layer'], props={'position': args.position})
            layers = command(client, 'graphics.list', clip=cue['id'])['layers']
            layer = next(layer for layer in layers if layer['layer'] == cue['layer'])
            geometry = {'layer': cue['layer'], 'position': layer['position'], 'graphic_quad': layer.get('quad')}
        result = client.call_tool('render_frame', {'seconds': seconds, 'max_side': 1280})
        png = craft_rpc.extract_png_bytes(result)
        if not png:
            raise RuntimeError('FilmCraft returned no preview image')
        out = core.new_directory(args.out)
        preview = out / 'frame.png'
        preview.write_bytes(png)
        report = dict(source=str(source), sequence=sequence['id'], match=which, matches=len(hits),
                      kind=cue['kind'], id=cue['id'], track=cue['track_name'], original=args.text,
                      text=args.replacement if args.replacement is not None else args.text,
                      start=cue['start'] / film.TICKS_PER_SEC, end=cue['end'] / film.TICKS_PER_SEC,
                      frame=frame, seconds=seconds, preview=str(preview))
        if geometry:
            report.update(geometry)
        if editing:
            revised = out / 'revised.fcproj'
            command(client, 'file.saveAs', path=str(revised))
            report['revised_project'] = str(revised)
        core.write_json(out / 'review.json', report)
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', required=True)
    parser.add_argument('--text', required=True)
    parser.add_argument('--out', required=True)
    parser.add_argument('--occurrence', type=int)
    parser.add_argument('--replacement')
    parser.add_argument('--start-frame', type=int, help='First visible sequence frame of a native subtitle')
    parser.add_argument('--end-frame', type=int, help='Exclusive end frame of a native subtitle')
    parser.add_argument('--position', type=float, nargs=2, metavar=('X', 'Y'))
    try:
        core.emit(review(parser.parse_args()))
        return 0
    except (ValueError, OSError, RuntimeError) as exc:
        core.emit({'error': str(exc)})
        return 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
