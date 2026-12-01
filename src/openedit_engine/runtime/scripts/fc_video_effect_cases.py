"""Apply each FilmCraft video effect independently, reopen its project and decode a program frame."""
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw

from craft_rpc import extract_png_bytes
from file_hash import sha256
from filmcraft_native_cases import _call, _command


def verify(run, work_dir, catalog):
    root = Path(work_dir) / 'video-effects'
    root.mkdir()
    source = root / 'color-target.png'
    plate = Image.new('RGB', (128, 72), (190, 40, 20))
    draw = ImageDraw.Draw(plate)
    draw.rectangle((64, 0, 127, 71), fill=(20, 95, 210))
    draw.rectangle((20, 15, 45, 38), fill=(40, 220, 60))
    plate.save(source)
    seed = root / 'source.fcproj'
    base = root / 'base.fcproj'
    frame = _call('render_frame', seconds=0.25, max_side=128)

    def execute(calls, project=None):
        return run('filmcraft', calls, project=project)

    _, _, media, _ = execute([_command('file.newProject', name='Effect catalog'),
                              _command('file.newSequence', name='Effects', width=128, height=72, fps=24, video=2, audio=1),
                              _call('media_import', paths=[str(source)]), _command('file.saveAs', path=str(seed))])
    placed, _, original = execute([_command('timeline.place', item=media['items'][0], track='V1', frame=0,
                                            duration={'frame': 24}), _command('file.saveAs', path=str(base)), frame], seed)
    clip = placed['clips'][0]
    with Image.open(BytesIO(extract_png_bytes(original))) as png:
        reference = png.convert('RGB')
    if reference.getpixel((10, 10)) == reference.getpixel((117, 10)):
        raise ValueError('FilmCraft did not render the asymmetric source plate')

    intrinsic = {'motion': ('scale', 50.0), 'opacity': ('opacity', 50.0), 'time_remap': ('speed', 75.0)}

    def edit(effect):
        if effect == 'graphic_text':
            return _command('graphics.newText', text='FC', size=22, position=[28, 40], track=1, newClip=True, time=0)
        if effect == 'graphic_shape':
            return _command('graphics.newShape', shape='ellipse', size=[40, 30], position=[52, 40], track=1, time=0)
        if effect in intrinsic:
            param, value = intrinsic[effect]
            return _command('effects.setParam', clip=clip, effect=effect, param=param, value=value)
        return _command('effects.apply', clips=[clip], effect=effect)

    def check_group(group):
        calls = []
        for index, effect in group:
            project = root / f'{index:03}.fcproj'
            calls.extend([_command('file.open', path=str(base)), edit(effect), _command('file.saveAs', path=str(project)),
                          _command('file.open', path=str(project)), _call('sequence_inspect'), frame])
        responses = iter(execute(calls))
        for index, effect in group:
            next(responses)  # open the original for this effect
            target = clip
            change = next(responses)
            if effect in ('graphic_text', 'graphic_shape'):
                target = change['clip']
            elif effect in intrinsic:
                if (change['param'], change['value']) != intrinsic[effect]:
                    raise ValueError(f'{effect} intrinsic parameter edit differs')
            elif not any(row['effect'] == effect and row['clip'] == clip for row in change['applied']):
                raise ValueError(f'{effect} was not applied to the source clip')
            next(responses)  # save
            next(responses)  # reopen
            sequence, result = next(responses), next(responses)
            saved = next(item for track in sequence['video'] for item in track['items'] if item['clip'] == target)
            by_id = {item['effect']: item for item in saved['effects']}
            if effect not in by_id:
                raise ValueError(f'{effect} missing from reopened project')
            if effect in intrinsic:
                param, value = intrinsic[effect]
                if by_id[effect]['params'][param]['value'] != f'Float({value})':
                    raise ValueError(f'{effect} parameter changed after reopening')
            payload = extract_png_bytes(result)
            with Image.open(BytesIO(payload)) as image:
                image.load()
                if image.format != 'PNG' or image.size != reference.size:
                    raise ValueError(f'{effect} returned an invalid program frame')
                pixel = image.convert('RGB').getpixel((10, 10))
                if effect == 'horizontal_flip' and pixel != reference.getpixel((117, 10)):
                    raise ValueError(f'{effect} did not swap source colors')
                if effect == 'motion' and pixel != (0, 0, 0):
                    raise ValueError('Scaling did not expose the black background')
                if effect == 'opacity' and not 0 < pixel[0] < reference.getpixel((10, 10))[0]:
                    raise ValueError('Lower opacity did not darken the source plate')
            preview = root / f'{index:03}.png'
            preview.write_bytes(payload)
            cases[effect] = {'status': 'passed', 'project': str(preview.with_suffix('.fcproj')),
                             'preview': str(preview), 'sha256': sha256(preview)}

    cases = {}
    ids = [row['id'] for row in catalog if row['kind'] == 'Video']
    for start in range(0, len(ids), 6):
        group = list(enumerate(ids[start:start + 6], start))
        try:
            check_group(group)
        except Exception:
            # Isolate the failing ID so a candidate change does not hide the rest of the catalog.
            for item in group:
                try:
                    check_group([item])
                except Exception as exc:
                    cases[item[1]] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
    return {'status': 'passed' if cases and all(row['status'] == 'passed' for row in cases.values()) else 'failed',
            'cases': cases}
