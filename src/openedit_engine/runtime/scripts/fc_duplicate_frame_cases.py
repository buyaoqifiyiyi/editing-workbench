"""Verify FilmCraft duplicate source frames before and after a gap edit and reopening."""
from craft_session_cases import _text_json, headless_session
from file_hash import sha256
from filmcraft_native_cases import _require
import runtime_core as core


def verify(call, root):
    root.mkdir()
    source, project = root / 'reference.mp4', root / 'duplicate-frames.fcproj'
    core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
              'testsrc2=size=160x96:rate=24:duration=2', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', source])
    source_hash = sha256(source)
    tick = core.TICKS_PER_SEC // 24

    def command(native, name, /, **params):
        return _text_json(native('command_run', id=name, params=params))

    def summary(native):
        return {row['clip']: [(r['start'] // tick, r['end'] // tick) for r in row['ranges']]
                for row in command(native, 'sequence.duplicateFrames')}

    with headless_session(call, 'filmcraft') as native:
        command(native, 'file.newSequence', name='Duplicate frames', width=160, height=96, fps=24)
        item, = _text_json(native('media_import', paths=[str(source)]))['items']
        clips = []
        for frame, source_frame, duration in ((0, 0, 12), (18, 6, 12), (36, 18, 6)):
            row = command(native, 'timeline.place', item=item, track='V1', frame=frame,
                          sourceIn={'frame': source_frame}, duration={'frame': duration})
            clips.extend(row['clips'])
        before = summary(native)
        _require(before == {clips[0]: [(6, 12)], clips[1]: [(18, 24)]},
                 f'Wrong duplicated source frames or clip IDs before closing the gap: {before}')
        shown = command(native, 'sequence.showDuplicateFrameMarkers', on=True)
        _require(shown['showDuplicateFrameMarkers'] and summary(native) == before,
                 'Enabling duplicate-frame markers changed the duplicate ranges')
        command(native, 'sequence.closeGap', track='V1', time=14 * tick)
        after = summary(native)
        _require(after == {clips[0]: [(6, 12)], clips[1]: [(12, 18)]},
                 f'Duplicate ranges did not follow the clip after closing the gap: {after}')
        command(native, 'file.saveAs', path=str(project))
    with headless_session(call, 'filmcraft', project) as native:
        reopened = summary(native)
        _require(reopened == after and sha256(source) == source_hash,
                 'Reopening changed the duplicate ranges or source media')
        clear = command(native, 'sequence.showDuplicateFrameMarkers', on=False)
        _require(clear['showDuplicateFrameMarkers'] is False and summary(native) == reopened,
                 'Disabling duplicate-frame markers changed the duplicate ranges')
    return {'status': 'passed', 'before_program_ranges': before, 'after_program_ranges': after,
            'reopened_program_ranges': reopened, 'clip_without_duplicate': clips[2], 'source_sha256': source_hash}
