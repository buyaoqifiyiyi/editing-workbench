"""Check EffectCraft video/telemetry alignment through the public Craft runner."""
from ec_layer_timing_cases import _render, make_color_steps
from ec_precomp_cases import _rgba
from effectcraft_native_cases import _command, _require, _tool


def verify(run, root):
    root.mkdir()
    video, data, project = root / 'steps.mp4', root / 'telemetry.csv', root / 'aligned.ecproj'
    make_color_steps(video)
    data.write_text('clock,speed\n10:00:00.0,10\n10:00:00.5,20\n'
                    '10:00:01.0,30\n10:00:01.5,40\n', encoding='utf-8')

    def capture(replies, frames, label):
        pixels = []
        for frame, reply in zip(frames, replies[:len(frames)], strict=True):
            image = _rgba(reply)
            pixels.append(image.getpixel((80, 48)))
            image.save(root / f'{label}-frame-{frame}.png')
        return pixels
    expression = 'footage("telemetry.csv").sourceData[Math.floor((time - 0.5) * 2)].speed'
    clock_expression = ('footage("telemetry.csv").sourceData[Math.floor((time - 0.5) * 2)].clock == '
                        '["10:00:00.0", "10:00:00.5", "10:00:01.0", "10:00:01.5"]'
                        '[Math.floor((time - 0.5) * 2)] ? 1 : 0')
    results = run('effectcraft', [
        _command('comp.new', name='Telemetry', width=160, height=96, frameRate=24, duration=5),
        _command('file.import', paths=[str(video), str(data)]),
        {**_command('layer.addItem', item=None),
         'bindings': [{'from': [2, 'items', 0], 'to': ['params', 'item']}]},
        {**_command('layer.alignVideoToData', layer=None, data=None, key='clock',
                    videoStart='10:00:00.5', dataStart=.5),
         'bindings': [{'from': [3, 'layer'], 'to': ['params', 'layer']},
                      {'from': [2, 'items', 1], 'to': ['params', 'data']}]},
        _command('layer.newShape', name='DataMarker', kind='rect', size=[10, 10], position=[10, 10]),
        _command('prop.setExpression', layer='DataMarker', path='transform/opacity', expression=expression),
        _command('prop.setExpression', layer='DataMarker', path='transform/rotation', expression=clock_expression),
        _tool('save_project', path=str(project)),
    ])
    aligned, saved = results[3], results[-1]
    _require(aligned['key'] == 'clock' and aligned['samples'] == 4 and
             aligned['firstSample'] == 36000 and aligned['videoStart'] == 36000.5 and
             aligned['dataStart'] == .5 and aligned['startTime'] == aligned['shift'] == 1 and
             not saved['dirty'], 'Alignment result or project save differs')

    frames = [18, 27, 39, 51, 63, 75]
    times = [1.125, 1.625, 2.125]
    comp, state, *replies = run('effectcraft', [
        _tool('get_comp'), _tool('get_state'), *[_render(frame) for frame in frames],
        *[_tool('get_property', layer='DataMarker', path='transform/opacity', time=t) for t in times],
        *[_tool('get_property', layer='DataMarker', path='transform/rotation', time=t) for t in times],
        _command('expr.errors', time=times[0]),
    ], project)
    layer = next(row for row in comp['layers'] if row['id'] == aligned['layer'])
    _require((layer['start'], layer['in'], layer['out']) == (1, 1, 3),
             'Reopened video timing differs')
    pixels = capture(replies, frames, 'delayed')
    transparent, red, green, blue, yellow, after = pixels
    _require(transparent[3] == after[3] == 0 and red[0] > 200 and red[1] < 30 and
             green[1] > 200 and green[0] < 30 and blue[2] > 200 and blue[0] < 30 and
             yellow[0] > 200 and yellow[1] > 200 and yellow[2] < 30,
             f'Reopened video pixels differ at frames {frames}: {pixels}')
    values = [reply['evaluated'] for reply in replies[len(frames):len(frames) + len(times)]]
    clock_matches = [reply['evaluated'] for reply in replies[len(frames) + len(times):-1]]
    _require(values == [20, 30, 40] and clock_matches == [1, 1, 1] and replies[-1]['count'] == 0,
             f'Reopened data values or timestamps differ: {values}, {clock_matches}')
    early_project = root / 'early.ecproj'
    early, _, _, saved = run('effectcraft', [
        _command('layer.alignVideoToData', layer=aligned['layer'], data='telemetry.csv', key='clock',
                 videoStart='09:59:59.5', dataStart=0),
        _command('prop.setExpression', layer='DataMarker', path='transform/opacity',
                 expression=expression.replace('time - 0.5', 'time - 0')),
        _command('prop.setExpression', layer='DataMarker', path='transform/rotation',
                 expression=clock_expression.replace('time - 0.5', 'time - 0')),
        _tool('save_project', path=str(early_project)),
    ], project)
    _require(early['startTime'] == -.5 and early['shift'] == -1.5 and not saved['dirty'],
             'Video earlier than the data did not align')
    early_frames = [3, 15, 27, 39]
    early_times = [.125, .625, 1.125]
    early_comp, *early_replies = run('effectcraft', [
        _tool('get_comp'), *[_render(frame) for frame in early_frames],
        *[_tool('get_property', layer='DataMarker', path='transform/opacity', time=t) for t in early_times],
        *[_tool('get_property', layer='DataMarker', path='transform/rotation', time=t) for t in early_times],
        _command('expr.errors', time=early_times[0]),
    ], early_project)
    early_layer = next(row for row in early_comp['layers'] if row['id'] == aligned['layer'])
    early_pixels = capture(early_replies, early_frames, 'early')
    early_values = [reply['evaluated'] for reply in early_replies[len(early_frames):len(early_frames) + len(early_times)]]
    early_clock = [reply['evaluated'] for reply in early_replies[len(early_frames) + len(early_times):-1]]
    _require((early_layer['start'], early_layer['in'], early_layer['out']) == (-.5, -.5, 1.5) and
             early_pixels == [green, blue, yellow, after] and early_values == [10, 20, 30] and
             early_clock == [1, 1, 1] and early_replies[-1]['count'] == 0,
             f'Reopened early video or data differs: {early_pixels}, {early_values}, {early_clock}')
    return {'status': 'passed', 'version': state['app']['version'], 'project': str(project), 'video_start': layer['start'],
            'video_in': layer['in'], 'video_out': layer['out'], 'frames': frames,
            'pixels': pixels, 'data_times': times, 'data_values': values, 'clock_matches': clock_matches,
            'alignment': aligned, 'early_alignment': early, 'early_frames': early_frames,
            'early_pixels': early_pixels, 'early_data_times': early_times, 'early_data_values': early_values,
            'early_clock_matches': early_clock}
