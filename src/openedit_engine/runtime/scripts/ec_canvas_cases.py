"""Check editable canvas changes and verify each exported PSD/EXR layer against the source artwork."""
import subprocess

from PIL import Image

from effectcraft_native_cases import _command, _require, _tool
from ec_precomp_cases import _frames, _rgba, _same
import runtime_core as core


def verify(run, seed, root, frame_template):
    root.mkdir()

    def call(steps, project=seed):
        return run('effectcraft', steps, project)

    render = _frames('Main', [18])[0]
    reply, = call([render])
    reference = _rgba(reply)
    _, copied = call([_command('time.set', time=.75), frame_template])
    _require(_same([reference], [_rgba(copied)]), 'Inline frame ignored the composition playhead')
    for anchor in range(9):
        _, rendered = call([_command('comp.settings', width=192, height=120, anchor=anchor), render])
        expected = Image.new('RGBA', (192, 120))
        expected.paste(reference, ((anchor % 3) * 16, (anchor // 3) * 12))
        _require(_same([expected], [_rgba(rendered)]), f'Canvas resize misplaced artwork for anchor {anchor}')
    dimensions = {}
    for name, setup, expected in [
            ('bounds', [_command('time.set', time=.75), _command('comp.cropToLayerBounds', layers=['Red', 'Blue'])],
             reference.crop((22, 28, 70, 52))),
            ('roi', [_command('view.setRegionOfInterest', rect=[16, 8, 96, 64]), _command('comp.cropToRegionOfInterest')],
             reference.crop((16, 8, 112, 72))),
            ('scale', [_command('comp.scale', factor=2)], reference.resize((320, 192), Image.Resampling.NEAREST))]:
        project = root / (name + '.ecproj')
        call([*setup, _tool('save_project', path=str(project))])
        rendered, = call([render], project)
        _require(_same([expected], [_rgba(rendered)]), f'Saved {name} canvas differs from expected pixels')
        dimensions[name] = list(expected.size)
    cropped = root / 'trim-work-area.ecproj'
    call([_command('comp.workArea', start=.25, end=1.25), _command('comp.trimToWorkArea'),
          _tool('save_project', path=str(cropped))])
    info, *trimmed = call([_tool('get_comp'), *_frames('Main', [0, 5, 6, 23])], cropped)
    original = call(_frames('Main', [6, 11, 12, 29]))
    _require(info['duration'] == 1 and _same(list(map(_rgba, trimmed)), list(map(_rgba, original))),
             'Trimming the work area did not preserve the corresponding source frames')

    png, psd, exr = [root / ('layers.' + ext) for ext in ('png', 'psd', 'exr')]
    _, still, layers, hdr = call([_command('time.set', time=.75), _command('comp.saveFrameAs', path=str(png)),
                                  _command('comp.saveFrameAsPsd', path=str(psd)),
                                  _command('comp.saveFrameAsExr', path=str(exr))])
    with Image.open(png) as frame:
        _require(still['time'] == .75 and _same([frame.convert('RGBA')], [reference]), 'Native PNG export differs')
    imported, comp, rebuilt, _, uncovered = call([
        _command('file.import', paths=[str(psd)], importAs='composition', newComp=True), _tool('get_comp'),
        _tool('render_frame', transparent=True), _command('layer.setSwitch', layers=['Blue'], switch='video', value=False),
        _tool('render_frame', transparent=True)], None)
    _require(layers['layers'] == 2 and not imported['errors'] and [l['name'] for l in comp['layers']] == ['Blue', 'Red']
             and _same([reference], [_rgba(rebuilt)]) and _rgba(uncovered).getpixel((46, 40)) == (255, 0, 0, 255),
             'PSD lost a layer, the hidden red content or its composite')
    prefixes = ('', 'Red', 'Blue')
    expected_channels = {prefix + channel for prefix in ('', 'Red.', 'Blue.') for channel in 'RGBA'}
    _require(set(hdr['channels']) == expected_channels, 'Native EXR channel inventory differs')
    for prefix in prefixes:
        args = ['-layer', prefix] if prefix else []
        data = subprocess.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', *args, '-i', str(exr),
                               '-pix_fmt', 'rgba', '-f', 'rawvideo', '-'], capture_output=True, check=True).stdout
        _require(len(data) == reference.width * reference.height * 4, 'EXR frame dimensions differ')
        frame = Image.frombytes('RGBA', reference.size, data)
        if prefix:
            _, source = call([_command('layer.setSwitch', layers=['Blue' if prefix == 'Red' else 'Red'],
                                       switch='video', value=False), render])
            expected = _rgba(source)
        else:
            expected = reference
        _require(_same([expected], [frame]), f'EXR decode differs for {prefix or "composite"}')
    return {'status': 'passed', 'canvas': dimensions, 'png': str(png), 'psd': str(psd), 'exr': str(exr),
            'decoded_exr_layers': ['composite', 'Red', 'Blue'], 'psd_layers': ['Blue', 'Red']}
