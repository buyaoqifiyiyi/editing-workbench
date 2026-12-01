"""Render a FilmCraft multicamera page at one program frame in an isolated headless session."""
import argparse
import subprocess
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageFont

from caption_review import command
from craft_rpc import CraftMcpClient, extract_png_bytes
from file_hash import sha256
from filmcraft_backend import TICKS_PER_SEC, find_cli
import runtime_core as core
from runtime_paths import discover_cjk_font_file


def _check_offline_frame(client, cli, time, scale, scratch):
    # The inline renderer returns only pixels. The CLI reports if this particular
    # program frame actually drew an offline placeholder, including nested media.
    scratch.mkdir()
    snapshot = scratch / 'angle.fcproj'
    command(client, 'file.saveCopy', path=str(snapshot))
    path = scratch / 'checked.png'
    try:
        proc = subprocess.run([cli, '--project', str(snapshot), 'render', '--seconds',
                               str(time / TICKS_PER_SEC), '--scale', str(scale), '--out', str(path)],
                              capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=120)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError('FilmCraft timed out while checking this camera frame') from exc
    if proc.returncode and 'placeholder frames for offline media' not in proc.stderr:
        raise RuntimeError(proc.stderr.strip() or f'FilmCraft render exited with {proc.returncode}')
    with Image.open(path) as png:
        image = png.convert('RGB')
    return image, 'Program frame contains an offline media placeholder' if proc.returncode else None


def preview(project, frame, page, cell_side, out, layout=None):
    project = Path(project).resolve(strict=True)
    target = Path(out).resolve()
    if project.suffix.lower() != '.fcproj' or target.exists():
        raise ValueError('Supply a FilmCraft project and a new output directory')
    if frame < 0 or page < 0 or not 1 <= cell_side <= 960:
        raise ValueError('frame and page must be nonnegative; cell_side must be in 1..960')
    revision = sha256(project)
    cli = find_cli()
    with CraftMcpClient([cli, '--project', project, 'mcp']) as client, TemporaryDirectory() as scratch:
        seq = client.call_tool('sequence_inspect')
        if frame >= seq['durationFrames']:
            raise ValueError(f"Frame {frame} lies outside the {seq['durationFrames']}-frame sequence")
        time = command(client, 'playhead.set', frame=frame)['time']
        state = command(client, 'multicam.inspect', time=time)
        if not isinstance(state, dict) or not state.get('clip'):
            raise ValueError(f'No multicamera clip at frame {frame}')
        if layout is not None:
            command(client, 'multicam.gridLayout', layout=layout)
        paging = command(client, 'multicam.page', page=page)
        if paging['page'] != page:
            raise ValueError(f"Requested page {page}, available pages: {paging['pages']}")
        grid = command(client, 'multicam.grid', time=time)
        if not grid['cells'] or grid['clip'] != state['clip']:
            raise ValueError('Native camera grid is empty or refers to a different clip')
        missing = command(client, 'media.findMissing')['missing']
        scale = min(1.0, cell_side / max(seq['settings']['width'], seq['settings']['height']))
        images = []
        for cell in grid['cells']:
            command(client, 'multicam.switchAngle', angle=cell['angle'], clips=[state['clip']], videoOnly=True)
            actual = command(client, 'multicam.inspect', time=time)
            if actual['clip'] != state['clip'] or actual['angle'] != cell['angle']:
                raise ValueError(f"Could not preview camera {cell['camera']} on clip {state['clip']}")
            if missing:
                images.append(_check_offline_frame(client, cli, time, scale, Path(scratch) / str(cell['cell'])))
            else:
                data = extract_png_bytes(client.call_tool('render_frame', {'max_side': cell_side}))
                if not data:
                    raise ValueError(f"Camera {cell['camera']} returned no image")
                with Image.open(BytesIO(data)) as png:
                    images.append((png.convert('RGB'), None))
    width, height = images[0][0].size
    cell_width, row_height = max(width, 60), height + 20
    sheet = Image.new('RGB', (cell_width * grid['cols'], row_height * grid['rows']), '#202020')
    font_file = discover_cjk_font_file()
    try:
        font = ImageFont.truetype(str(font_file), 13) if font_file else ImageFont.load_default()
    except OSError:
        font = ImageFont.load_default()
    cells = []
    for cell, (image, offline_warning) in zip(grid['cells'], images):
        if image.size != (width, height):
            raise ValueError('Camera previews returned different program dimensions')
        left = (cell['cell'] % grid['cols']) * cell_width
        x = left + (cell_width - width) // 2
        y = (cell['cell'] // grid['cols']) * row_height
        if y + row_height > sheet.height:
            raise ValueError('Camera cell lies outside its grid page')
        sheet.paste(image, (x, y))
        label = f"Cam {cell['camera']}" + (' *' if cell['active'] else '')
        if offline_warning:
            label += '  OFFLINE'
        label += '  ' + ' '.join(cell['name'].split())[:cell_width]
        caption = Image.new('RGB', (cell_width, 20), '#202020')
        ImageDraw.Draw(caption).text((3, 2), label, font=font, fill='white')
        sheet.paste(caption, (left, y + height))
        cells.append({**cell, 'bounds': [x, y, x + width, y + height], 'offline_warning': offline_warning})
    if sha256(project) != revision:
        raise ValueError('Project changed during preview; reopen the current revision')
    path = target / 'cameras.png'
    report = {'project': str(project), 'revision': revision, 'sequence': seq['id'], 'clip': state['clip'],
              'frame': frame, 'time': time, 'source': state['source'], 'source_time': state['sourceTime'],
              'active_angle': state['angle'], 'audio_angle': state['audioAngle'], 'page': page,
              'pages': grid['pages'], 'layout': grid['layout'], 'missing_media': missing, 'cells': cells,
              'preview': str(path)}
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp) / 'preview'
        stage.mkdir()
        sheet.save(stage / path.name)
        core.write_json(stage / 'multicam.json', report)
        if target.exists():
            raise FileExistsError(f'Output already exists: {target}')
        stage.rename(target)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', required=True)
    parser.add_argument('--out', required=True)
    parser.add_argument('--frame', required=True, type=int)
    parser.add_argument('--page', default=0, type=int)
    parser.add_argument('--layout', choices=('auto', '2x2', '3x3', '4x4'))
    parser.add_argument('--cell-side', default=320, type=int)
    args = parser.parse_args()
    try:
        core.emit(preview(args.project, args.frame, args.page, args.cell_side, args.out, args.layout))
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        core.emit({'status': 'failed', 'error': str(exc)})
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
