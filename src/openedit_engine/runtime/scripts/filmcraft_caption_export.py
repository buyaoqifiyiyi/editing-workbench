"""Deliver selected native FilmCraft caption tracks with verified text and timing."""
import argparse
from html import unescape
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from caption_review import command
import craft_rpc
import file_hash
import filmcraft_backend as film
import runtime_core as core


DEFAULT_FORMATS = ('srt', 'vtt', 'ttml')
FORMATS = (*DEFAULT_FORMATS, 'dfxp', 'scc', 'mcc', 'stl')
REPORT = 'caption-export-report.json'


def _select_tracks(available, track_ids):
    if track_ids is None:
        selected = [track for track in available if track['captions']]
    else:
        if not track_ids or any(type(track_id) is not int or track_id <= 0 for track_id in track_ids):
            raise ValueError('Provide positive integer subtitle track IDs')
        if len(set(track_ids)) != len(track_ids):
            raise ValueError('Select each subtitle track ID only once')
        by_id = {track['id']: track for track in available}
        selected = []
        for track_id in track_ids:
            if track_id not in by_id:
                raise ValueError(f'Native subtitle track {track_id} is absent from the active sequence')
            track = by_id[track_id]
            if not track['captions']:
                raise ValueError(f'Native subtitle track {track_id} is empty')
            selected.append(track)
    if not selected:
        raise ValueError('The active sequence has no populated native subtitle tracks')
    return selected


def _cue_content(cues):
    content = []
    for cue in cues:
        text = unescape(re.sub(r'</?[biu]>', '', cue['text']))
        lines = [' '.join(line.split()) for line in text.splitlines() if line.strip()]
        content.append((cue['start'], cue['end'], '\n'.join(lines)))
    return content


def _verify_exports(cli, data_dir, rate, pending):
    with craft_rpc.CraftMcpClient([cli, '--data-dir', data_dir, 'mcp']) as reader:
        reader.call_tool('command_run', {'id': 'file.newProject', 'params': {'name': 'Caption delivery verification'}})
        reader.call_tool('command_run', {'id': 'file.newSequence', 'params': {'name': 'Readback', 'fps': rate['num'] / rate['den']}})
        if reader.call_tool('sequence_inspect')['settings']['frame_rate'] != rate:
            raise ValueError('FilmCraft could not recreate the source frame rate for subtitle readback')
        for stage_file, fmt, track, report in pending:
            imported = command(reader, 'captions.import', path=str(stage_file))
            readback, = command(reader, 'captions.list', track=imported['track'])['tracks']
            if _cue_content(readback['captions']) != _cue_content(track['captions']):
                warnings = (report.get('warnings') or []) + (imported.get('warnings') or [])
                detail = f': {warnings[0]}' if warnings else ''
                raise ValueError(f'{fmt.upper()} does not round-trip the text and frame timing of subtitle track {track["id"]}{detail}')
            if fmt in ('ttml', 'dfxp') and readback['language'] != (track['language'] or 'en'):
                raise ValueError(f'{fmt.upper()} language differs from subtitle track {track["id"]}')
            report['readback_warnings'] = imported.get('warnings', [])
            command(reader, 'captions.deleteTrack', track=imported['track'])


def _publish(paths, out):
    out.mkdir()
    created = []
    try:
        for path in paths:
            destination = out / path.name
            with path.open('rb') as source, destination.open('xb') as target:
                created.append(destination)
                shutil.copyfileobj(source, target)
    except BaseException:
        for path in created:
            path.unlink()
        out.rmdir()
        raise


def export_captions(project, out, *, tracks=None, formats=DEFAULT_FORMATS):
    project = Path(project).resolve(strict=True)
    if not project.is_file() or project.suffix.lower() != '.fcproj':
        raise ValueError('Provide a local FilmCraft .fcproj file')
    formats = tuple(formats)
    if not formats or set(formats) - set(FORMATS) or len(set(formats)) != len(formats):
        raise ValueError('Select one or more distinct subtitle formats: ' + ', '.join(FORMATS))
    out = Path(out).absolute()
    out = out.parent.resolve() / out.name
    if out.exists() or out.is_symlink():
        raise ValueError(f'Caption output directory already exists: {out}')
    out.parent.mkdir(parents=True, exist_ok=True)
    cli = film.find_cli()
    revision = file_hash.sha256(project)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix='.caption-export-') as temporary:
        stage = Path(temporary)
        data_dir = stage / 'filmcraft-data'
        pending = []
        outputs = []
        with craft_rpc.CraftMcpClient([cli, '--data-dir', data_dir, '--project', project, 'mcp']) as client:
            sequence = client.call_tool('sequence_inspect')
            selected = _select_tracks(command(client, 'captions.list')['tracks'], tracks)
            for track in selected:
                track_id = track['id']
                files = {}
                for fmt in formats:
                    path = stage / f'track-{track_id}.{fmt}'
                    written = command(client, 'captions.export', track=track_id, format=fmt, path=str(path))
                    size = path.stat().st_size
                    if not size or size != written['bytes'] or written['captions'] != len(track['captions']):
                        raise ValueError(f'Incomplete {fmt.upper()} export for native subtitle track {track_id}')
                    info = dict(path=str(out / path.name), bytes=size, sha256=file_hash.sha256(path),
                                warnings=written.get('warnings', []))
                    pending.append((path, fmt, track, info))
                    files[fmt] = info
                outputs.append(dict(id=track_id, name=track['name'], language=track['language'],
                                    caption_count=len(track['captions']), files=files))
        rate = sequence['settings']['frame_rate']
        _verify_exports(cli, data_dir, rate, pending)
        if file_hash.sha256(project) != revision:
            raise ValueError('FilmCraft project changed during caption delivery')
        result = dict(status='passed', operation='caption-export', project=str(project), project_sha256=revision,
                      sequence=dict(id=sequence['id'], name=sequence['name'], frame_rate=rate),
                      out=str(out), report=str(out / REPORT), tracks=outputs)
        core.write_json(stage / REPORT, result)
        _publish([*(path for path, _, _, _ in pending), stage / REPORT], out)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', required=True)
    parser.add_argument('--out', required=True, help='New directory for subtitle files and the delivery report')
    parser.add_argument('--tracks', nargs='+', type=int, help='Numeric track IDs (default all populated native tracks)')
    parser.add_argument('--formats', nargs='+', choices=FORMATS, default=DEFAULT_FORMATS)
    args = parser.parse_args(argv)
    try:
        core.emit(export_captions(args.project, args.out, tracks=args.tracks, formats=args.formats))
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        core.emit(dict(status='failed', operation='caption-export', error=str(exc)))
        return 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
