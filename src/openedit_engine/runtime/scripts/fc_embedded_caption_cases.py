"""Restore container text subtitles through the public timeline job and reopen the project."""
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageChops

from craft_rpc import extract_png_bytes
from filmcraft_backend import TICKS_PER_SEC
from filmcraft_native_cases import _call, _command, _require
import runtime_core as core


def verify(job, run_native, root):
    root.mkdir()
    choices = root / 'sources.srt'
    choices.write_text('1\n00:00:00,250 --> 00:00:00,750\n前半\n\n'
                       '2\n00:00:01,250 --> 00:00:01,750\n后半\n', encoding='utf-8')
    delayed = root / 'delayed.srt'
    delayed.write_text('1\n00:00:00,250 --> 00:00:00,750\n先于视频\n\n'
                       '2\n00:00:01,250 --> 00:00:01,750\n前半\n\n'
                       '3\n00:00:02,250 --> 00:00:02,750\n后半\n', encoding='utf-8')
    read = lambda path: job('timeline', {'project': str(path)})
    reports = {}
    for suffix, codec, rate, reverse in (('mp4', 'mov_text', 24, False), ('mkv', 'srt', 30000 / 1001, True)):
        media = root / f'media.{suffix}'
        video_offset = ['-itsoffset', '1'] if reverse else []
        core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', *video_offset, '-f', 'lavfi',
                  '-i', 'color=c=#992222:s=320x180:r=24:d=3', '-i', delayed if reverse else choices,
                  '-map', '0:v:0', '-map', '1:s:0', '-map', '1:s:0',
                  '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:s', codec,
                  '-metadata:s:s:0', 'language=eng', '-metadata:s:s:1', 'language=zho', media])
        expected_codec = 'subrip' if reverse else 'mov_text'
        inspected = job('inspect', {'input': str(media), 'out': str(root / f'{suffix}-inspect'), 'frames': 1})
        streams = inspected['items'][0]['subtitle_streams']
        _require([(s['index'], s['codec'], s['language']) for s in streams]
                 == [(1, expected_codec, 'eng'), (2, expected_codec, 'zho')],
                 f'Public inspect listed the wrong subtitle streams: {streams}')
        base = root / f'{suffix}.fcproj'
        calls = [
            _command('file.newSequence', name='Embedded subtitles', width=320, height=180, fps=rate),
            _call('media_import', paths=[str(media)]),
            {**_command('timeline.place', item=None, track='V1', time=TICKS_PER_SEC // 2,
                        sourceIn=TICKS_PER_SEC // 2, duration=TICKS_PER_SEC),
             'bindings': [{'from': [2, 'items', 0], 'to': ['params', 'item']}]},
            {**_command('clip.speedDuration', clips=None, speed=200, reverse=reverse),
             'bindings': [{'from': [3, 'clips'], 'to': ['params', 'clips']}]},
            _command('file.saveAs', path=str(base)),
        ]
        _, _, placement, _, _ = run_native('filmcraft', calls)
        before = read(base)
        clip = placement['clips'][0]
        options = dict(project=str(base), revision=before['revision'])
        params = {'clip': clip, 'stream': 2, 'name': '源字幕'}
        if suffix == 'mp4':
            try:
                job('timeline', dict(options, out=str(root / 'ambiguous'),
                                     edits=[{'id': 'captions.restoreEmbedded', 'params': {'clip': clip}}]))
            except RuntimeError as exc:
                _require('Choose a subtitle stream index' in str(exc)
                         and not (root / 'ambiguous').exists(), 'Ambiguous subtitle stream left an output')
            else:
                raise ValueError('Ambiguous subtitle stream was picked silently')
        result = job('timeline', dict(options, out=str(root / f'{suffix}-version'),
                                      edits=[{'id': 'captions.restoreEmbedded', 'params': params}]))
        replay = read(result['project'])
        actual_rate = replay['rate']
        _require(actual_rate == ({'num': 30000, 'den': 1001} if reverse else {'num': 24, 'den': 1}),
                 'Sequence frame rate did not match the fixture')
        row, = result['embedded_captions']
        _require(row['codec'] == expected_codec
                 and row['stream'] == 2 and row['language'] == 'zho' and row['cues'] == 2,
                 'Subtitle stream selection or metadata differs')
        frame_ticks = TICKS_PER_SEC * actual_rate['den'] // actual_rate['num']
        expected = ([('后半', 15, 19), ('前半', 26, 30)] if reverse
                    else [('前半', 12, 15), ('后半', 21, 24)])
        actual = [(cue['text'], round(cue['start'] * TICKS_PER_SEC / frame_ticks),
                   round(cue['end'] * TICKS_PER_SEC / frame_ticks)) for cue in replay['captions']]
        _require(actual == expected and replay['captions'] == result['captions'] and read(base) == before,
                 f'Reopened subtitle text and frames, or source project, differ: {actual}')
        samples = [actual[0][1], actual[0][2]]
        renders = [_call('render_frame', seconds=frame * frame_ticks / TICKS_PER_SEC) for frame in samples]
        original = run_native('filmcraft', renders, base)
        revised = run_native('filmcraft', renders, Path(result['project']))
        boxes = []
        for first, second in zip(original, revised):
            before_png, after_png = extract_png_bytes(first), extract_png_bytes(second)
            _require(before_png is not None and after_png is not None, 'FilmCraft omitted a subtitle comparison PNG')
            with Image.open(BytesIO(before_png)) as a, Image.open(BytesIO(after_png)) as b:
                boxes.append(ImageChops.difference(a.convert('RGB'), b.convert('RGB')).getbbox())
        _require(boxes[0] is not None and boxes[1] is None, f'Subtitle pixels differ at the wrong frames: {boxes}')
        (root / f'{suffix}-caption.png').write_bytes(extract_png_bytes(revised[0]))
        reports[suffix] = dict(row, timeline_rows=actual, frame_rate=actual_rate, compared_frames=samples,
                               caption_pixel_bounds=boxes[0], source_video_start_seconds=1 if reverse else 0,
                               discovered_subtitle_streams=streams)
    placements = _verify_source_placements(job, run_native, root)
    return {'status': 'passed', 'containers': reports, 'source_placements': placements}


def _verify_source_placements(job, run_native, root):
    media = root / 'media.mp4'
    tick = TICKS_PER_SEC // 24
    base = root / 'subclip.fcproj'
    seed = [
        _command('file.newSequence', name='Caption subclip', width=320, height=180, fps=24),
        _call('media_import', paths=[str(media)]),
        {**_command('clip.makeSubclip', item=None, name='Select', startFrame=12, endFrame=36, restrictTrims=True),
         'bindings': [{'from': [2, 'items', 0], 'to': ['params', 'item']}]},
        {**_command('timeline.place', item=None, track='V1', frame=12, duration={'frame': 24}),
         'bindings': [{'from': [3, 'item'], 'to': ['params', 'item']}]},
        _command('file.saveAs', path=str(base)),
    ]
    _, _, item, clip, _ = run_native('filmcraft', seed)
    cid, = clip['clips']

    def read(path):
        return job('timeline', {'project': str(path)})

    def exercise(source, label, expected):
        before = read(source)
        output = job('timeline', {'project': str(source), 'revision': before['revision'],
                                   'out': str(root / label),
                                   'edits': [{'id': 'captions.restoreEmbedded',
                                              'params': {'clip': cid, 'stream': 2}}]})
        reopened = read(output['project'])
        spans = [(caption['text'], round(caption['start'] * 24), round(caption['end'] * 24))
                 for caption in reopened['captions']]
        _require(spans == expected and read(source) == before
                 and reopened['tracks'][0]['clips'][0]['item'] == item['item'],
                 f'Wrong captions for {label}, or source project changed: {spans}')
        return spans

    subclip = exercise(base, 'subclip-captions', [('前半', 12, 18), ('后半', 30, 36)])
    held = root / 'held.fcproj'
    hold, _ = run_native('filmcraft', [
        _command('clip.frameHoldOptions', clips=[cid], holdOn='sourceTimecode', time=32 * tick),
        _command('file.saveAs', path=str(held)),
    ], base)
    _require(hold['clips'] == [{'clip': cid, 'hold': 32 * tick}], f'FilmCraft held the wrong source frame: {hold}')
    frame_hold = exercise(held, 'held-captions', [('后半', 12, 36)])
    no_cue = root / 'held-without-cue.fcproj'
    run_native('filmcraft', [
        _command('clip.frameHoldOptions', clips=[cid], holdOn='sourceTimecode', time=20 * tick),
        _command('file.saveAs', path=str(no_cue)),
    ], base)
    before = read(no_cue)
    out = root / 'no-cue-captions'
    try:
        job('timeline', {'project': str(no_cue), 'revision': before['revision'], 'out': str(out),
                         'edits': [{'id': 'captions.restoreEmbedded', 'params': {'clip': cid, 'stream': 2}}]})
    except RuntimeError as exc:
        _require('No embedded subtitle cue covers a frame' in str(exc) and not out.exists(),
                 f'Hold outside the subtitle cues created a revision or returned the wrong error: {exc}')
    else:
        raise ValueError('A hold outside the subtitle cues unexpectedly produced captions')
    return {'subclip': subclip, 'frame_hold': frame_hold, 'hold_without_cue': 'rejected_without_revision'}
