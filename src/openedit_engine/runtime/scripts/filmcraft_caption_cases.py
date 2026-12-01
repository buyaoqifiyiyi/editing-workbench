"""Exercise FilmCraft caption editing, navigation and text delivery on a two-second sequence at 30 fps."""
from pathlib import Path

from PIL import Image, ImageChops

from filmcraft_native_cases import _command, _require
from filmcraft_backend import TICKS_PER_SEC


def verify(job, root, source):
    tick = TICKS_PER_SEC // 30
    seed, split, final = [root / f'caption-{stage}.fcproj' for stage in ('seed', 'split', 'edited')]
    sidecar = root / 'second-track.srt'
    sidecar.write_text('1\n00:00:01,000 --> 00:00:01,500\nSecond track\n', encoding='utf-8')

    def cmd(name, /, **params):
        return _command('captions.' + name, **params)

    def save(path):
        return _command('file.saveAs', path=str(path))

    first, cue, imported, _ = job([
        cmd('newTrack', name='Review', language='zh'), cmd('add', track='C1', text='第一句', seconds=0, durationSeconds=0.5),
        cmd('import', path=str(sidecar), language='en'), save(seed),
    ], source)
    track, original, second = first['track'], cue['caption'], imported['track']
    selected, go, moved, trimmed, divided, _ = job([
        cmd('select', captions=[original]), cmd('goTo', caption=original),
        cmd('move', captions=[original], deltaFrames=3), cmd('trim', caption=original, edge='out', deltaFrames=6),
        cmd('split', caption=original, time=12 * tick), save(split),
    ], seed)
    _require(selected['captions'] == [original] and go['time'] == 0
             and moved['applied'] == 3 * tick and trimmed['applied'] == 6 * tick, 'Caption navigation/trim drift')
    right, = divided['captions']
    srt = root / 'edited-native.srt'
    steps = [cmd('list', track=track), cmd('goTo', caption=original), cmd('next'), cmd('previous'),
             cmd('setText', caption=right, text='第二句'), cmd('merge', captions=[original, right]),
             cmd('setTimes', caption=original, startFrame=6, endFrame=21),
             cmd('duplicate', captions=[original], deltaFrames=30), cmd('list', track=track),
             cmd('setTrack', track=track, name='主字幕', language='zh'), cmd('setStyle', track=track, size=36),
             cmd('hideAll'), cmd('list'), cmd('showActiveOnly', track=track), cmd('list'), cmd('showAll'), cmd('list'),
             cmd('setTrack', track=second, enabled=False), cmd('export', track=track, format='srt', path=str(srt)), save(final)]
    (split_state, _, following, previous, _, merged, _, copied, copied_state, _, _, _, hidden,
     _, solo, _, visible_tracks, _, _, _) = job(steps, split)
    cues = split_state['tracks'][0]['captions']
    _require([(v['id'], v['start'], v['end']) for v in cues] ==
             [(original, 3*tick, 12*tick), (right, 12*tick, 24*tick)], 'Split lost the original subtitle span')
    _require(following['caption'] == right and previous['caption'] == original and merged['caption'] == original,
             'Caption next, previous or merge selected the wrong cue')
    duplicate, = copied['captions']
    expected = [(original, 6*tick, 21*tick, '第一句\n第二句'), (duplicate, 36*tick, 51*tick, '第一句\n第二句')]
    def content(track_data):
        return [(v['id'], v['start'], v['end'], v['text']) for v in track_data['captions']]

    _require(content(copied_state['tracks'][0]) == expected, 'Merged or duplicated subtitle text/timing differs')
    for state, visible in [(hidden, set()), (solo, {track}), (visible_tracks, {track, second})]:
        _require({t['id'] for t in state['tracks'] if t['enabled']} == visible, 'Caption visibility differs')
    saved, _, remaining, _, retained = job([cmd('list', track=track), cmd('delete', captions=[duplicate]),
                                             cmd('list', track=track), cmd('deleteTrack', track=second), cmd('list')], final)
    saved_track = saved['tracks'][0]
    _require(content(saved_track) == expected and saved_track['name'] == '主字幕' and saved_track['style']['size'] == 36
             and content(remaining['tracks'][0]) == expected[:1] and [t['id'] for t in retained['tracks']] == [track],
             'Saved caption style, track or selective deletion differs')
    written = srt.read_text(encoding='utf-8-sig')
    _require(written.count('第一句\n第二句') == 2 and '00:00:00,200 --> 00:00:00,700' in written
             and '00:00:01,200 --> 00:00:01,700' in written, 'SRT differs from edited cue timing or text')
    return {'project': str(final), 'source': str(source), 'track': track, 'edited_text': expected[0][3], 'srt': str(srt)}


def verify_review(job, root, captions):
    """Retime the second occurrence and verify the saved project through the public caption exporter."""
    review = job('caption-review', {'project': captions['project'], 'text': captions['edited_text'],
                 'occurrence': 2, 'replacement': '已校对', 'start_frame': 39, 'end_frame': 48, 'out': str(root / 'timed-review')})
    _require((review['start'], review['end'], review['frame']) == (1.3, 1.6, 43), 'Retimed preview frame differs')
    exported = job('caption-export', {'project': review['revised_project'], 'out': str(root / 'timed-sidecars'),
                                      'tracks': [captions['track']]})
    files = exported['tracks'][0]['files']
    text = Path(files['srt']['path']).read_text(encoding='utf-8-sig')
    _require('00:00:01,300 --> 00:00:01,600\n已校对' in text and '00:00:00,200 --> 00:00:00,700' in text,
             'Public export did not preserve the revised cue and its unchanged neighbor')
    frames = [38, 39, 47, 48]
    previews = []
    for label, project in [('base', captions['source']), ('edited', review['revised_project'])]:
        preview = job('preview', {'project': project, 'times': [frame / 30 for frame in frames],
                                  'out': str(root / ('caption-frames-' + label))})
        previews.append(preview['frames'])
    bounds = {}
    for frame, original, edited in zip(frames, *previews):
        with Image.open(original['path']) as a, Image.open(edited['path']) as b:
            box = ImageChops.difference(a.convert('RGB'), b.convert('RGB')).getbbox()
        _require(bool(box) == (39 <= frame < 48), f'Caption pixels have the wrong visibility at frame {frame}')
        bounds[str(frame)] = box
    return {'status': 'passed', 'preview': review['preview'], 'project': review['revised_project'],
            'files': files, 'caption_pixel_bounds': bounds, 'broadcast': _broadcast_delivery(job, root)}


def _broadcast_delivery(job, root):
    project = root / 'broadcast.fcproj'
    calls = [_command('file.newSequence', name='Broadcast', fps=30000 / 1001),
             _command('captions.newTrack', language='en'),
             _command('captions.add', track='C1', text='Caption test', seconds=1.001, durationSeconds=1.001),
             _command('captions.newTrack', language='zh'),
             _command('captions.add', text='字幕校对', seconds=3.003, durationSeconds=1.001),
             _command('file.saveAs', path=str(project))]
    _, english, _, chinese, _, _ = job('craft-tools', {'backend': 'filmcraft', 'calls': calls})['results']
    params = {'project': str(project), 'tracks': [english['track']], 'formats': ['dfxp', 'scc', 'mcc', 'stl']}
    exported = job('caption-export', dict(params, out=str(root / 'broadcast-sidecars')))
    files = exported['tracks'][0]['files']
    _require(exported['sequence']['frame_rate'] == {'num': 30000, 'den': 1001}, 'Broadcast sequence rate differs')
    for fmt, signature in [('scc', b'Scenarist_SCC'), ('mcc', b'File Format=MacCaption_MCC'), ('stl', b'850STL30')]:
        _require(Path(files[fmt]['path']).read_bytes().startswith(signature), f'{fmt} container signature differs')
    xml = job('caption-export', dict(params, out=str(root / 'chinese-dfxp'), tracks=[chinese['track']], formats=['dfxp']))
    _require('字幕校对' in Path(xml['tracks'][0]['files']['dfxp']['path']).read_text(encoding='utf-8'),
             'Chinese DFXP text differs')
    rejected = {}
    for fmt in ('scc', 'mcc', 'stl'):
        out = root / ('lossy-' + fmt)
        try:
            job('caption-export', dict(params, out=str(out), tracks=[chinese['track']], formats=['dfxp', fmt]))
        except RuntimeError as exc:
            reason = str(exc)
            _require('round-trip' in reason and not out.exists(), f'{fmt}: unexpected failure or partial delivery: {reason}')
            rejected[fmt] = 'unrepresentable characters'
        else:
            raise ValueError(f'{fmt} delivered unsupported Chinese text without detecting the loss')
    return {'project': str(project), 'files': files, 'rejected_lossy_exports': rejected}
