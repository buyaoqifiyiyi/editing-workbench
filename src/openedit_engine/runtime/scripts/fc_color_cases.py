"""Exercise FilmCraft shot matching, reversible clip grades and LUT interchange via public workbench calls."""
from io import BytesIO
from pathlib import Path
import subprocess

from PIL import Image, ImageChops, ImageStat

from craft_rpc import extract_png_bytes
from fc_speed_cases import _seed
from file_hash import sha256
from filmcraft_native_cases import _call, _command, _require
import runtime_core as core


SIZE = (160, 96)


def _two_shots(run, root):
    dark, bright = (Image.new('RGB', SIZE) for _ in range(2))
    for x in range(SIZE[0]):
        for y in range(SIZE[1]):
            dark.putpixel((x, y), (25+x//2, 15+y, 30+y//2))
            bright.putpixel((x, y), (85+x//2, 50+y, 55+y//2))
    media, base, project = (root / name for name in ('plates.mp4', 'seed.fcproj', 'two-shots.fcproj'))
    subprocess.run([core.tool('ffmpeg'), '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', '160x96',
                    '-r', '24', '-i', '-', '-c:v', 'libx264', '-crf', '10', '-pix_fmt', 'yuv420p', str(media)],
                   input=dark.tobytes()*24 + bright.tobytes()*24, check=True, capture_output=True)
    cid = _seed(run, media, base)
    _, sequence, _ = run('filmcraft', [_command('timeline.razor', clip=cid, time=254016000000),
                          _call('sequence_inspect'), _command('file.saveAs', path=str(project))], base)
    shots = sequence['video'][0]['items']
    _require([(s['startFrame'], s['endFrame']) for s in shots] == [(0, 24), (24, 48)], 'Expected two distinct shots')
    return project, shots[0]['clip']


def _difference(a, b):
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean)/3


def _preview(run, project, *frames):
    replies = run('filmcraft', [_call('render_frame', seconds=f/24, max_side=160) for f in frames], project)
    return [Image.open(BytesIO(extract_png_bytes(r))).convert('RGB') for r in replies]


def _export(run, project, out, target, reference):
    result, = run('filmcraft', [_command('file.exportMedia', path=str(out), format='h264', audio=False,
                          hardwareEncoding='off', bitrateMode='crf', crf=12, wait=True)], project)
    _require(result['result']['frames'] == 48 and not result['offlineMedia'], 'Expected 48 online frames')
    data = subprocess.run([core.tool('ffmpeg'), '-v', 'error', '-xerror', '-i', str(out), '-an', '-fps_mode',
                           'passthrough', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'], check=True, capture_output=True).stdout
    stride = SIZE[0]*SIZE[1]*3
    _require(len(data) == 48*stride, 'Decoded frame count differs')
    errors = [_difference(Image.frombytes('RGB', SIZE, data[i*stride:(i+1)*stride]), target if i < 24 else reference)
              for i in range(48)]
    _require(max(errors) < 5, f'Encoded color differs from reopened preview by {max(errors):.2f} RGB levels')
    return max(errors)


def _library(run, project, root, cube, clip, expected):
    library, removed = root/'library.fcproj', root/'removed.fcproj'
    before, imported, _ = run('filmcraft', [_command('lut.list'), _command('lut.import', name='Neutral round trip',
                              path=str(cube)), _command('file.saveAs', path=str(library))], project)
    unchanged = before['library']
    listed, = run('filmcraft', [_command('lut.list')], library)
    entry = next(row for row in listed['library'] if row['id'] == imported['id'])
    _require(entry['format'] == 'cube' and entry['ref'] == imported['ref'] and entry['name'] == 'Neutral round trip'
             and Path(entry['source']) == cube and imported['lut']['size3d'] == 17,
             'Imported 17-point cube missing from reopened library')
    for fmt in ('cube', '3dl'):
        out, copy = root/f'library.{fmt}', root/f'roundtrip-{fmt}.fcproj'
        exported, = run('filmcraft', [_command('lut.export', lut=imported['ref'], path=str(out), format=fmt)], library)
        loaded, _ = run('filmcraft', [_command('lumetri.setInputLut', clip=clip, path=str(out)),
                        _command('file.saveAs', path=str(copy))], project)
        grade, = _preview(run, copy, 6)
        _require(exported['bytes'] == out.stat().st_size and loaded['clip'] == clip and _difference(expected, grade) < 1.5,
                 f'{fmt} re-import changed the saved grade')
    run('filmcraft', [_command('lut.remove', id=imported['id']), _command('file.saveAs', path=str(removed))], library)
    final, = run('filmcraft', [_command('lut.list')], removed)
    _require(final['library'] == unchanged and final['builtin'] == before['builtin'], 'Removed LUT remained in library')
    return imported['ref']


def verify(job, run, root, list_presets):
    root.mkdir()
    project, clip = _two_shots(run, root)
    original = sha256(project)
    source, reference = _preview(run, project, 6, 30)
    invoked = set()

    def edit(parent, label, command, **params):
        reply = job('timeline', {'project': str(parent), 'revision': sha256(parent), 'out': str(root/label),
                                 'edits': [{'id': command, 'params': params}]})
        _require(reply['native_clip_commands'] == [command], f'{label}: native color command missing')
        invoked.update(reply['native_clip_commands'])
        return Path(reply['project'])

    presets, = run('filmcraft', [list_presets], project)
    chosen = next(p for p in presets['presets'] if p['name'] == 'Neutral Mono')
    sheet, cube = root/'presets.png', root/'mono.cube'
    thumb, = run('filmcraft', [_command('lumetri.presetThumbnails', folder=chosen['folder'], names=[chosen['name']],
                             width=160, columns=1, path=str(sheet))], project)
    with Image.open(sheet) as png:
        _require(thumb['presets'] == [chosen['name']] and png.size == (thumb['width'], thumb['height'])
                 and max(ImageStat.Stat(png.convert('RGB')).stddev) > 5, 'Preset contact sheet is blank or incomplete')
    mono = edit(project, 'monochrome', 'lumetri.applyPreset', clips=[clip], name=chosen['name'])
    neutral, other = _preview(run, mono, 6, 30)
    red, green, blue = neutral.split()
    _require(red.tobytes() == green.tobytes() == blue.tobytes() and _difference(source, neutral) > 5
             and _difference(other, reference) == 0, 'Preset affected the wrong shot or failed to desaturate')
    baked, = run('filmcraft', [_command('lumetri.exportCube', clip=clip, path=str(cube), size=17)], mono)
    _require(not baked['leftOut'] and baked['bytes'] == cube.stat().st_size, 'Grade was only partially baked')
    for cmd, section in [('setInputLut', 'basic'), ('setLook', 'creative')]:
        graded = edit(project, cmd, 'lumetri.'+cmd, clip=clip, path=str(cube))
        off = edit(graded, section+'-off', 'lumetri.setSection', clip=clip, section=section, on=False)
        applied, = _preview(run, graded, 6)
        cleared, = _preview(run, off, 6)
        _require(_difference(applied, neutral) < 1.5 and _difference(source, cleared) == 0,
                 f'{section}: toggling the LUT section did not restore the source pixels')
    lut_ref = _library(run, project, root, cube, clip, neutral)
    matched = edit(project, 'matched', 'lumetri.applyMatch', clip=clip, referenceFrame=30, faceDetection=False)
    fixed, unchanged = _preview(run, matched, 6, 30)
    before, after = _difference(source, reference), _difference(fixed, reference)
    _require(before > 30 and after < before/5 and _difference(unchanged, reference) == 0, 'Shot match failed')
    for name, im in [('source', source), ('reference', reference), ('matched', fixed), ('neutral', neutral)]:
        im.save(root/(name+'.png'))
    errors = {name: _export(run, path, root/(name+'.mp4'), im, reference)
              for name, path, im in [('matched', matched, fixed), ('monochrome', mono, neutral)]}
    undo = job('timeline', {'project': str(matched), 'undo': True})
    _require(undo['revision'] == original == sha256(project), 'Undo did not restore original project')
    return {'status': 'passed', 'source': str(project), 'matched': str(matched), 'lut': lut_ref,
            'match_error_before': before, 'match_error_after': after, 'max_export_error': errors,
            'strict_decode': 'passed', 'frames_per_export': 48, 'native_clip_commands': sorted(invoked)}
