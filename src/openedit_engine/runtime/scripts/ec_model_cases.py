"""Verify imported 3D mesh, lighting and alpha export through EffectCraft MCP."""
import json

from PIL import Image

from ec_precomp_cases import _rgba
from effectcraft_native_cases import _command, _require, _tool
from file_hash import sha256
import runtime_core as core


def verify(run, root):
    root.mkdir()
    obj, material = root / 'plate.obj', root / 'plate.mtl'
    material.write_text('newmtl Red\nKd 0.95 0.05 0.03\nKa 0.2 0.1 0.1\nNs 20\n', encoding='utf-8')
    obj.write_text('mtllib plate.mtl\no Plate\nv -35 -28 0\nv 35 -28 0\nv 35 28 0\nv -35 28 0\n'
                   'vn 0 0 1\nusemtl Red\nf 1//1 2//1 3//1\nf 1//1 3//1 4//1\n', encoding='utf-8')
    comp = 'Imported mesh'
    original, edited = root / 'model.ecproj', root / 'moved-and-lit.ecproj'
    before = {path.name: sha256(path) for path in (obj, material)}

    def ec(calls, project=None):
        return run('effectcraft', calls, project)

    def save(path):
        return _tool('save_project', path=str(path))

    frame = _tool('render_frame', time=.125, transparent=True)
    _, model, lamp, _ = ec([
        _command('comp.new', name=comp, width=160, height=96, frameRate=24, duration=1),
        _command('layer.newModel', path=str(obj), name='Plate', position=[80, 48]),
        _command('layer.newLight', name='Rig', kind='Ambient', color='#FFFFFF'),
        save(original),
    ])
    _require(model['advanced3d'], 'Importing a model did not switch the composition to Advanced 3D')
    original_hash = sha256(original)
    project, composition, initial = ec([_tool('get_project'), _tool('get_comp'), frame], original)
    item, = (row for row in project['items'] if row['id'] == model['item'])
    layer, = (row for row in composition['layers'] if row['id'] == model['layer'])
    _require(item['type'] == layer['type'] == '3D Model' and layer['switches']['three_d'] and not item['missing'],
             'The reopened project did not preserve the 3D source and layer')
    initial = _rgba(initial)
    initial.save(root / 'original.png')
    first = initial.getpixel((80, 48))
    _require(first[0] > 180 and max(first[1:3]) < 45 and first[3] == 255 and initial.getpixel((4, 4))[3] == 0,
             'Original material or transparent background is missing')

    ec([
        _command('layer.lightSettings', layer=lamp['layer'], color='#00FF00', intensity=90),
        _tool('set_property', layer=model['layer'], path='transform/position', value=[110, 48, 0]),
        save(edited),
    ], original)
    movie = root / 'lit-model.mov'
    position, lit, queued, rendered = ec([
        _tool('get_property', layer='Plate', path='transform/position'), frame,
        _command('renderQueue.add', comp=comp, format='prores', output=str(movie), timeSpan='custom',
                 start=0, end=.25, proresProfile='4444', audio='off', channels='rgba'),
        _command('renderQueue.render', wait=True),
    ], edited)
    lit = _rgba(lit)
    lit.save(root / 'moved-and-lit.png')
    moved = lit.getpixel((110, 48))
    _require(position['value'] == [110, 48, 0] and lit.getpixel((80, 48))[3] == 0
             and moved[1] > 8 and max(moved[0], moved[2]) < 4 and moved[3] == 255,
             'The edited model position or ambient light did not survive reopening')
    _require(queued['frames'] == 6 and rendered['failed'] == 0 and rendered['items'][0]['status'] == 'Done',
             'Native model render queue did not complete the requested six frames')

    ffmpeg = core.tool('ffmpeg')
    core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', movie, '-f', 'null', '-'])
    probe = core.run([core.tool('ffprobe'), '-v', 'error', '-count_frames', '-show_entries',
                      'stream=codec_name,profile,pix_fmt,nb_read_frames', '-of', 'json', str(movie)])
    streams = json.loads(probe.stdout)['streams']
    _require(streams == [{'codec_name': 'prores', 'profile': '4444', 'pix_fmt': 'yuva444p12le',
                          'nb_read_frames': '6'}], f'Incorrect model output alpha format or duration: {streams}')
    first_frame = root / 'encoded.png'
    core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', movie, '-frames:v', '1',
              '-pix_fmt', 'rgba', '-threads:v', '1', first_frame])
    with Image.open(first_frame) as image:
        encoded = image.getpixel((110, 48))
        _require(encoded[1] > 7 and encoded[3] == 255 and image.getpixel((80, 48))[3] == 0,
                 'Decoded model lost lighting or alpha')
    _require(sha256(original) == original_hash and before == {path.name: sha256(path) for path in (obj, material)},
             'Editing the model modified a source asset or project')
    return {'status': 'passed', 'original_rgba': first, 'moved_and_lit_rgba': moved,
            'encoded_rgba': encoded, 'source_sha256': before, 'frames': 6,
            'overlay_pix_fmt': streams[0]['pix_fmt'], 'movie_sha256': sha256(movie), 'strict_decode': 'passed'}
