"""Restartable FilmCraft H.264 delivery using frame-aligned ProRes checkpoints."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import craft_rpc
import file_hash
import filmcraft_backend as film
import runtime_common
import runtime_core as core


def source_files(project):
    """Include the project, file media, LUTs and other explicitly referenced local files."""
    paths = {project}

    def visit(value, is_reference=False):
        if isinstance(value, dict):
            for key, child in value.items():
                field = key.replace('_', '').lower()
                if field == 'imagesequence' and isinstance(child, dict):
                    raise ValueError('Image sequences require a file-list checkpoint; use regular export for this project')
                reference = (field.endswith('path') or field.endswith('file') or field in
                             {'proxy', 'inputlut', 'looklut', 'creativelook', 'lut', 'fontfile'})
                visit(child, is_reference or reference)
        elif isinstance(value, list):
            for child in value:
                visit(child, is_reference)
        elif is_reference and isinstance(value, str) and value and '\0' not in value:
            candidate = Path(value)
            if candidate.suffix and (candidate.is_absolute() or '/' in value or '\\' in value
                                     or candidate.suffix.lower() in core.MEDIA_EXT | {'.cube', '.ttf', '.otf'}):
                path = project.parent / candidate
                try:
                    if path.is_file():
                        paths.add(path.resolve())
                except OSError:
                    pass  # text and expressions can also contain slashes

    visit(core.read_json(project))
    return sorted(paths)


def write_state(path, state):
    temporary = path.with_suffix('.new')
    core.write_json(temporary, state)
    os.replace(temporary, path)


def frame_count(path):
    raw = core.run([core.tool('ffprobe'), '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                    'stream=nb_frames', '-of', 'csv=p=0', path])
    return int(raw.stdout.strip())


def publish(pending, final):
    if os.name == 'nt':
        os.rename(pending, final)
    else:
        os.link(pending, final)
        pending.unlink()


def render_checkpoint(cli, project, pending, options):
    command = [cli, '--compact', '--project', project, 'export', pending, *options]
    if os.name != 'nt':
        core.run(command, timeout=7200)
        return
    # On Windows FC can acknowledge a finished export and linger during process
    # teardown. Only release it after its final receipt identifies the entire file.
    with tempfile.NamedTemporaryFile() as out, tempfile.TemporaryFile() as err:
        # Use independent file offsets and Windows delete-on-close semantics.
        # Child handles may outlive the process after cancellation.
        fd = os.open(out.name, os.O_RDONLY | os.O_BINARY | os.O_TEMPORARY)
        with os.fdopen(fd, 'rb') as reader:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                deadline = time.monotonic() + 7200
                while process.poll() is None:
                    if time.monotonic() > deadline:
                        raise TimeoutError('FilmCraft checkpoint export timed out')
                    reader.seek(0)
                    raw = reader.read()
                    if raw.endswith(b'\n'):
                        receipt = json.loads(raw)
                        result = receipt.get('result', {})
                        if (receipt.get('offlineMedia') == [] and result.get('bytes', 0) > 0
                                and Path(result.get('path', '')).resolve() == pending
                                and pending.is_file() and pending.stat().st_size == result['bytes']):
                            try:
                                process.wait(timeout=1)
                            except subprocess.TimeoutExpired:
                                return
                            break
                    time.sleep(.1)
                if process.returncode:
                    err.seek(0)
                    raise ValueError(f'FilmCraft checkpoint export failed: {err.read()[-2000:].decode(errors="replace")}')
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait()


def export(args, *, shot_ranges=None, previous=None):
    # Only the canvas compiler provides frame ranges for its gapless, single-track hard cuts.
    # General FilmCraft projects keep the original whole-project checkpoint identity.
    import shutil
    project = Path(args.project).resolve(strict=True)
    work = Path(args.work).resolve()
    if project.suffix.lower() != '.fcproj' or args.segment_frames <= 0:
        raise ValueError('Use a .fcproj and a positive segment frame count')
    work.mkdir(parents=True, exist_ok=True)
    with runtime_common.file_lock(work / '.export.lock', busy_message='This export is already running'):
        state_path = work / 'checkpoint.json'
        if not state_path.exists() and any(p.name != '.export.lock' for p in work.iterdir()):
            raise ValueError('Use an empty directory or the original checkpoint directory')
        cli, ffmpeg = film.find_cli(), core.tool('ffmpeg')
        inputs = {str(p): file_hash.sha256(p) for p in source_files(project)}
        identity = dict(version=1, project=str(project), inputs=inputs, segment_frames=args.segment_frames,
                        codec=args.codec, bit_depth=args.bit_depth,
                        renderer=file_hash.sha256(cli), encoder=file_hash.sha256(ffmpeg))
        if shot_ranges:
            identity['shot_ranges'] = shot_ranges
        if state_path.exists():
            state = core.read_json(state_path)
            if state.get('identity') != identity:
                raise ValueError('Project, source files, tools or segment size changed. Use a new checkpoint directory.')
        else:
            state = dict(identity=identity, verified={})
            write_state(state_path, state)
        final = work / 'final.mp4'
        pending_final = work / '.partial.mp4'
        if not final.exists() and state.get('final_sha256') and file_hash.matches(pending_final, state['final_sha256']):
            publish(pending_final, final)
        if final.exists():
            if not file_hash.matches(final, state.get('final_sha256')):
                raise ValueError('Existing final.mp4 does not match its verified receipt')
            return dict(status='passed', output=str(final), sha256=state['final_sha256'], already_complete=True)
        with craft_rpc.CraftMcpClient([cli, '--project', project, 'mcp']) as client:
            seq = client.call_tool('sequence_inspect')
        frames = seq['durationFrames']
        if frames <= 0:
            raise ValueError('Active sequence is empty')
        rate = seq['settings']['frame_rate']
        step = rate['den'] / rate['num']
        reused, rendered = [], []

        reuse = {}
        if previous:
            old = core.read_json(previous / 'checkpoint.json')
            before = old['identity']
            if all(before.get(k) == identity[k] for k in ('version', 'renderer', 'encoder')):
                for item in before.get('shot_ranges', []):
                    name = f"video-{int(item['start']):09d}.mov"
                    digest = old['verified'].get(name)
                    if digest:
                        reuse[item['key']] = (previous / name, digest)

        def checkpoint(name, options, expected=None, key=None):
            target = work / name
            if file_hash.matches(target, state['verified'].get(name)):
                reused.append(name)
                return
            pending = work / ('.partial' + target.suffix)
            pending.unlink(missing_ok=True)
            cached = reuse.get(key)
            if cached and cached[0].is_file():
                shutil.copyfile(cached[0], pending)
                if file_hash.matches(pending, cached[1]) and frame_count(pending) == expected:
                    os.replace(pending, target)
                    state['verified'][name] = cached[1]
                    write_state(state_path, state)
                    reused.append(name)
                    return
                pending.unlink()
            render_checkpoint(cli, project, pending, options)
            if expected is not None and frame_count(pending) != expected:
                raise ValueError(f'{name}: FilmCraft returned an unexpected number of frames')
            core.run([ffmpeg, '-v', 'error', '-xerror', '-i', pending, '-f', 'null', '-'], timeout=7200)
            digest = file_hash.sha256(pending)
            os.replace(pending, target)
            state['verified'][name] = digest
            write_state(state_path, state)
            rendered.append(name)

        names = []
        ranges = shot_ranges or [
            dict(start=i, end=min(frames, i + args.segment_frames))
            for i in range(0, frames, args.segment_frames)]
        if ranges[-1]['end'] != frames or any(
                r['start'] != (ranges[i-1]['end'] if i else 0) or r['end'] <= r['start']
                for i, r in enumerate(ranges)):
            raise ValueError('Shot ranges do not match the compiled FilmCraft sequence')
        for item in ranges:
            start, end = item['start'], item['end']
            name = f'video-{start:09d}.mov'
            checkpoint(name, ['--format', 'prores', '--no-audio', '--range', 'custom', '--start',
                              str(start * step), '--end', str(end * step), '--settings', '{"burnCaptions":true}'],
                       end - start, item.get('key'))
            names.append(name)
        checkpoint('mix.wav', ['--format', 'wav'])
        # Names are generated above; the demuxer can keep its safe-path checks enabled.
        playlist = work / 'segments.ffconcat'
        playlist.write_text('ffconcat version 1.0\n' + ''.join(f"file '{n}'\n" for n in names), encoding='ascii')
        pending = pending_final
        pending.unlink(missing_ok=True)
        video = (['-c:v', 'libx264', '-crf', '20'] if args.codec == 'h264' else
                 ['-c:v', 'libaom-av1', '-crf', '30', '-b:v', '0', '-cpu-used', '6', '-row-mt', '1'])
        pixel_format = 'yuv420p10le' if args.bit_depth == 10 else 'yuv420p'
        fps = f"{rate['num']}/{rate['den']}"
        core.run([ffmpeg, '-v', 'error', '-xerror', '-f', 'concat', '-safe', '1', '-i', playlist,
                  '-i', work / 'mix.wav', '-map', '0:v:0', '-map', '1:a:0', *video, '-pix_fmt', pixel_format,
                  '-vf', f"settb=expr={rate['den']}/{rate['num']},setpts=N", '-r', fps,
                  '-c:a', 'aac', '-movflags', '+faststart', pending],
                 timeout=7200)
        info = core.probe(pending)
        if (frame_count(pending) != frames or info['video_codec'] != args.codec or
                info['pix_fmt'] != pixel_format or info['audio_codec'] != 'aac'):
            raise ValueError('Joined output streams or frame count differ from the requested export')
        core.run([ffmpeg, '-v', 'error', '-xerror', '-i', pending, '-f', 'null', '-'], timeout=7200)
        if {str(p): file_hash.sha256(p) for p in source_files(project)} != inputs:
            # A source changed during the render. No checkpoint from this attempt may be reused.
            state['identity'] = None
            write_state(state_path, state)
            raise ValueError('Source changed during export. Start again in a new directory.')
        state['final_sha256'] = file_hash.sha256(pending)
        write_state(state_path, state)
        publish(pending, final)
        return dict(status='passed', output=str(final), frames=frames, rendered=rendered, reused=reused,
                    strict_decode='passed', sha256=state['final_sha256'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', required=True)
    parser.add_argument('--work', required=True)
    parser.add_argument('--segment-frames', type=int, default=300)
    parser.add_argument('--codec', choices=('h264', 'av1'), default='h264')
    parser.add_argument('--bit-depth', type=int, choices=(8, 10), default=8)
    try:
        core.emit(export(parser.parse_args()))
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        core.emit({'error': str(exc)})
        return 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
