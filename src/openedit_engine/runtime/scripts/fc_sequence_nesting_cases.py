"""Validate FilmCraft nested sequences: selection, nesting, child edits, reveal, persistence, edges and exports."""
from array import array
from io import BytesIO
from math import cos, pi, sqrt
from pathlib import Path
import wave

from PIL import Image, ImageChops

from craft_rpc import extract_png_bytes
from file_hash import sha256
from filmcraft_backend import TICKS_PER_SEC
from filmcraft_native_cases import _call, _command, _require
import runtime_core as core

WIDTH, HEIGHT, FPS = 320, 180, 30
TICK = TICKS_PER_SEC // FPS
RATE = 48000
SAMPLES_PER_FRAME = RATE // FPS
LEADER, RED_START, BLUE_START, END = 0, 10, 40, 70


def _make_media(work):
    green, yellow = work / 'green.png', work / 'yellow.png'
    Image.new('RGB', (WIDTH, HEIGHT), (0, 255, 0)).save(green)
    Image.new('RGB', (WIDTH, HEIGHT), (255, 255, 0)).save(yellow)
    for name, color, freq in (('red', 'red', 1000), ('blue', 'blue', 600)):
        core.run([core.tool('ffmpeg'), '-y', '-v', 'error',
                  '-f', 'lavfi', '-i', f'color=c={color}:s={WIDTH}x{HEIGHT}:r={FPS}:d=2',
                  '-f', 'lavfi', '-i', f'sine=frequency={freq}:sample_rate={RATE}:duration=2',
                  '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest',
                  str(work / f'{name}.mp4')])
    return [green, work / 'red.mp4', work / 'blue.mp4', yellow]


def _render(result, path):
    payload = extract_png_bytes(result)
    _require(payload is not None, 'render_frame returned no inline PNG')
    with Image.open(BytesIO(payload)) as image:
        _require(image.format == 'PNG' and image.size == (WIDTH, HEIGHT),
                 f'Unexpected render format or size: {image.format} {image.size}')
        pixels = image.convert('RGB')
    path.write_bytes(payload)
    return pixels


def _plate(pixels, expected, label):
    rgb = pixels.getpixel((WIDTH // 2, HEIGHT // 2))
    red, green, blue = rgb
    ok = {
        'green': green > 200 and red < 60 and blue < 60,
        'red': red > 200 and green < 60 and blue < 60,
        'blue': blue > 200 and red < 60 and green < 60,
        'yellow': red > 200 and green > 200 and blue < 60,
        'black': max(rgb) < 24,
    }[expected]
    _require(ok, f'{label}: expected {expected} at frame center, got {rgb}')
    return list(rgb)


def _spans(sequence):
    return {track['name']: [(item['clip'], item['item'], item['startFrame'], item['endFrame'])
                            for item in track['items']]
            for track in sequence['video'] + sequence['audio']}


def _decode_wav(path, exported, frames):
    native = exported['result']
    _require(native['frames'] == frames and not exported['offlineMedia'] and path.is_file()
             and native['bytes'] == path.stat().st_size,
             f'Native export did not produce {frames} online audio frames: {exported}')
    info = core.probe(path)
    _require(info['audio_codec'] == 'pcm_s16le' and info['channels'] == 2 and info['sample_rate'] == RATE,
             f'Wrong exported WAV format: {info}')
    core.run([core.tool('ffmpeg'), '-v', 'error', '-xerror', '-nostdin',
              '-i', path, '-map', '0:a:0', '-f', 'null', '-'])
    samples = array('h')
    with wave.open(str(path), 'rb') as stream:
        samples.frombytes(stream.readframes(frames))
    _require(len(samples) == 2 * frames, 'Decoded audio sample count differs from the export')
    return samples, {'wav': str(path), 'sha256': sha256(path), 'strict_decode': 'passed',
                     'sample_frames': frames, 'warnings': exported['warnings']}


def _left(samples, start_frame, end_frame):
    return samples[2 * start_frame * SAMPLES_PER_FRAME:2 * end_frame * SAMPLES_PER_FRAME:2]


def _rms(segment):
    return sqrt(sum(value * value for value in segment) / len(segment)) if segment else 0.0


def _tone(segment, freq):
    coeff = 2 * cos(2 * pi * freq / RATE)
    prev = before = 0.0
    for value in segment:
        prev, before = value + coeff * prev - before, prev
    return sqrt(max(0.0, prev * prev + before * before - coeff * prev * before)) / len(segment)


def _export_wav(project, output):
    return [_command('sequence.open', item=project['parent']),
            _command('file.exportMedia', path=str(output), format='wav', wait=True)]


def verify(run, root):
    """Run the nesting checks via run('filmcraft', steps, project=None), writing evidence to root."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    checks = {}
    state = {}
    render = lambda frame: _call('render_frame', seconds=frame / FPS, max_side=WIDTH)

    def job(steps, project=None):
        results = run('filmcraft', steps, project=str(project) if project is not None else None)
        _require(isinstance(results, list) and len(results) == len(steps),
                 'Native runner must return one ordered result per call')
        return results

    def check(name, action, *dependencies):
        blocked = [key for key in dependencies if checks[key]['status'] != 'passed']
        if blocked:
            checks[name] = {'status': 'blocked', 'blocked_by': blocked}
            return None
        try:
            evidence = action()
        except Exception as exc:
            checks[name] = {'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'}
            return None
        checks[name] = {'status': 'passed', **evidence}
        return evidence

    def expect_failure(name, steps, fragment, project_key, *dependencies):
        def action():
            try:
                job(steps, state[project_key])
            except RuntimeError as exc:
                _require(fragment in str(exc), f'{name}: unexpected refusal {exc}')
                return {'refusal': str(exc), 'expected_fragment': fragment}
            raise AssertionError(f'{name} unexpectedly succeeded')
        return check(name, action, *dependencies)

    def create_seed():
        media = _make_media(root)
        seed = root / 'nesting-seed.fcproj'
        _, seq, imported, _ = job([
            _command('file.newProject', name='Nesting regression'),
            _command('file.newSequence', name='Parent', width=WIDTH, height=HEIGHT, fps=FPS, video=1, audio=1),
            _call('media_import', paths=[str(path) for path in media]),
            _command('file.saveAs', path=str(seed)),
        ])
        _require(not imported['errors'] and len(imported['items']) == 4, f'Media import failed: {imported}')
        items = imported['items']
        green, red_v, blue_v, _ = job([
            _command('timeline.place', item=items[0], track='V1', frame=LEADER, duration={'frame': 10}),
            _command('timeline.place', item=items[1], track='V1', frame=RED_START, duration={'frame': 30}),
            _command('timeline.place', item=items[2], track='V1', frame=BLUE_START, duration={'frame': 30}),
            _command('file.saveAs', path=str(seed)),
        ], seed)
        inspected, leader, red_frame, blue_frame = job([_call('sequence_inspect'),
                                                        render(5), render(20), render(50)], seed)
        spans = _spans(inspected)
        _require([row[2:] for row in spans['Video 1']] == [(0, 10), (10, 40), (40, 70)]
                 and [row[2:] for row in spans['Audio 1']] == [(10, 40), (40, 70)],
                 f'Fixture placement differs: {spans}')
        links = {item['link'] for track in inspected['video'] + inspected['audio']
                 for item in track['items'] if item['link'] is not None}
        _require(len(links) == 2, 'Fixture A/V clips are not linked pairs')
        plates = {'leader': _plate(_render(leader, root / 'seed-leader.png'), 'green', 'seed leader'),
                  'red': _plate(_render(red_frame, root / 'seed-red.png'), 'red', 'seed red'),
                  'blue': _plate(_render(blue_frame, root / 'seed-blue.png'), 'blue', 'seed blue')}
        state.update(seed=seed, items=items, parent=seq['sequence'],
                     clips=[green['clips'][0], red_v['clips'][0], blue_v['clips'][0]],
                     revision=sha256(seed))
        return {'project': str(seed), 'parent': seq['sequence'], 'spans': spans, 'plates': plates}

    fixture = check('fixture.seed', create_seed)
    if fixture is None:
        return {'status': 'failed', 'backend': 'filmcraft', 'cases': checks}

    def nest_create():
        nested = root / 'nesting-nested.fcproj'
        selected, nested_result, inspected, _ = job([
            _command('timeline.select', clips=state['clips'][1:], add=False, toggle=False),
            _command('clip.nest', name='Inner nest'),
            _call('sequence_inspect'), _command('file.saveAs', path=str(nested)),
        ], state['seed'])
        child = nested_result['sequence']
        nest_video, nest_audio = nested_result['clips']
        _require(set(state['clips'][1:]) <= set(selected['selection']) and inspected['selection'] == [],
                 f'Nest did not consume the selection or left clips selected: {selected}')
        spans = _spans(inspected)
        _require([row[1:] for row in spans['Video 1']] == [(state['items'][0], 0, 10), (child, 10, 70)]
                 and [row[1:] for row in spans['Audio 1']] == [(child, 10, 70)],
                 f'Parent did not replace the selection with one nested clip: {spans}')
        pair = [item for track in inspected['video'] + inspected['audio']
                for item in track['items'] if item['clip'] in (nest_video, nest_audio)]
        _require(len(pair) == 2 and pair[0]['link'] == pair[1]['link'] is not None
                 and all(item['name'] == 'Inner nest' for item in pair),
                 f'Nest is not a linked picture+sound pair: {pair}')
        opened, child_seq, red_frame, blue_frame = job([
            _command('sequence.open', item=child), _call('sequence_inspect'), render(20), render(50)], nested)
        _require(opened is None and child_seq['id'] == child and child_seq['name'] == 'Inner nest',
                 f'sequence.open did not activate the child: {child_seq["id"]}')
        child_spans = _spans(child_seq)
        _require([row[2:] for row in child_spans['Video 1']] == [(0, 30), (30, 60)]
                 and [row[2:] for row in child_spans['Audio 1']] == [(0, 30), (30, 60)],
                 f'Child did not rebase the nested clips to zero: {child_spans}')
        _plate(_render(red_frame, root / 'nested-red.png'), 'red', 'nested red')
        _plate(_render(blue_frame, root / 'nested-blue.png'), 'blue', 'nested blue')
        state.update(nested=nested, child=child, nest_video=nest_video, nest_audio=nest_audio,
                     child_red_audio=child_spans['Audio 1'][0][0])
        return {'project': str(nested), 'child': child, 'clips': nested_result['clips'],
                'parent_spans': spans, 'child_spans': child_spans}

    check('nest.create', nest_create, 'fixture.seed')

    def default_name():
        unnamed = root / 'nesting-unnamed.fcproj'
        _, nested_result, _ = job([
            _command('timeline.select', clips=state['clips'][1:], add=False, toggle=False),
            _command('clip.nest'), _command('file.saveAs', path=str(unnamed)),
        ], state['seed'])
        _, child_seq = job([_command('sequence.open', item=nested_result['sequence']),
                            _call('sequence_inspect')], unnamed)
        _require(child_seq['name'] == 'Nested Sequence 01',
                 f'Unnamed nest did not receive the default name: {child_seq["name"]}')
        return {'project': str(unnamed), 'child': nested_result['sequence'], 'name': child_seq['name']}

    check('nest.default_name', default_name, 'fixture.seed')

    def dry_audio():
        output = root / 'nesting-dry.wav'
        _, exported = job(_export_wav(state, output), state['nested'])
        samples, audio = _decode_wav(output, exported, END * SAMPLES_PER_FRAME)
        leader = _rms(_left(samples, LEADER, RED_START))
        red = _left(samples, RED_START, BLUE_START)
        blue = _left(samples, BLUE_START, END)
        red_rms, blue_rms = _rms(red), _rms(blue)
        red_tone, blue_tone = _tone(red, 1000), _tone(blue, 600)
        _require(leader < 100 and red_rms > 500 and blue_rms > 500
                 and red_tone > 5 * _tone(red, 600) and blue_tone > 5 * _tone(blue, 1000),
                 f'Dry nest mix lost the tone layout: leader={leader}, red={red_rms}, blue={blue_rms}')
        state.update(dry={'leader_rms': leader, 'red_rms': red_rms, 'blue_rms': blue_rms,
                          'red_tone': red_tone, 'blue_tone': blue_tone})
        return {**audio, 'leader_rms_pcm16': round(leader, 3), 'red_rms_pcm16': round(red_rms, 3),
                'blue_rms_pcm16': round(blue_rms, 3), 'red_1000hz_amplitude': round(red_tone, 3),
                'blue_600hz_amplitude': round(blue_tone, 3),
                'check': 'silence before the nest, 1 kHz then 600 Hz inside it'}

    check('audio.dry_reference', dry_audio, 'nest.create')

    def video_overlay():
        edited = root / 'nesting-edited.fcproj'
        _, _, _, _, parent_seq, yellow_frame, blue_frame, _ = job([
            _command('sequence.open', item=state['child']),
            _command('sequence.addTracks', video=1),
            _command('timeline.place', item=state['items'][3], track='V2', frame=0, duration={'frame': 30}),
            _command('sequence.open', item=state['parent']),
            _call('sequence_inspect'), render(20), render(50),
            _command('file.saveAs', path=str(edited)),
        ], state['nested'])
        _require(parent_seq['id'] == state['parent'], 'Returning to the parent opened the wrong sequence')
        overlay = _spans(parent_seq)
        _require(overlay['Video 1'] == [(state['clips'][0], state['items'][0], 0, 10),
                                        (state['nest_video'], state['child'], 10, 70)],
                 f'Child edit disturbed the parent timeline: {overlay}')
        yellow = _plate(_render(yellow_frame, root / 'child-overlay-parent.png'), 'yellow', 'overlay through nest')
        blue = _plate(_render(blue_frame, root / 'child-overlay-blue.png'), 'blue', 'untouched half through nest')
        state.update(edited=edited)
        return {'project': str(edited), 'overlay_track': 'V2', 'overlay_span': [0, 30],
                'parent_yellow_rgb': yellow, 'parent_blue_rgb': blue,
                'preview': str(root / 'child-overlay-parent.png'),
                'check': 'child V2 overlay recolors only the first half of the parent nest'}

    check('child.video_overlay', video_overlay, 'nest.create')

    def audio_gain():
        final = root / 'nesting-final.fcproj'
        output = root / 'nesting-edited.wav'
        _, gained, child_seq, _, exported, _ = job([
            _command('sequence.open', item=state['child']),
            _command('clip.audioGain', clips=[state['child_red_audio']], mode='set', db=-60.0),
            _call('sequence_inspect'),
            *_export_wav(state, output),
            _command('file.saveAs', path=str(final)),
        ], state['edited'])
        red_clip = next(item for item in child_seq['audio'][0]['items']
                        if item['clip'] == state['child_red_audio'])
        samples, audio = _decode_wav(output, exported, END * SAMPLES_PER_FRAME)
        red = _left(samples, RED_START, BLUE_START)
        blue = _left(samples, BLUE_START, END)
        red_rms, blue_rms = _rms(red), _rms(blue)
        dry = state['dry']
        _require(red_rms < dry['red_rms'] * 0.05 and abs(blue_rms - dry['blue_rms']) < dry['blue_rms'] * 0.02
                 and _tone(red, 1000) < dry['red_tone'] * 0.05,
                 f'Child gain edit did not reach the parent mix: red={red_rms}, blue={blue_rms}, dry={dry}')
        state.update(final=final)
        return {**audio, 'project': str(final), 'child_clip_gain_db': red_clip['gainDb'],
                'gained': gained, 'red_rms_pcm16': round(red_rms, 3), 'blue_rms_pcm16': round(blue_rms, 3),
                'check': 'child -60 dB on the red sound attenuates only that half of the parent export'}

    check('child.audio_gain', audio_gain, 'child.video_overlay', 'audio.dry_reference')

    def save_reopen():
        output = root / 'nesting-reopened.wav'
        parent_seq, yellow_frame, blue_frame, exported, _, child_seq = job([
            _call('sequence_inspect'), render(20), render(50),
            _command('file.exportMedia', path=str(output), format='wav', wait=True),
            _command('sequence.open', item=state['child']), _call('sequence_inspect'),
        ], state['final'])
        _require(parent_seq['id'] == state['parent']
                 and _spans(parent_seq)['Video 1'] == [(state['clips'][0], state['items'][0], 0, 10),
                                                       (state['nest_video'], state['child'], 10, 70)],
                 f'Reopened parent lost the nest: {_spans(parent_seq)}')
        _require(child_seq['id'] == state['child']
                 and [row[2:] for row in _spans(child_seq)['Video 2']] == [(0, 30)],
                 f'Reopened child lost the overlay: {_spans(child_seq)}')
        gain = next(item['gainDb'] for item in child_seq['audio'][0]['items']
                    if item['clip'] == state['child_red_audio'])
        _require(gain == -60.0, f'Reopened child lost the clip gain: {gain}')
        before_yellow = Image.open(root / 'child-overlay-parent.png').convert('RGB')
        before_blue = Image.open(root / 'child-overlay-blue.png').convert('RGB')
        after_yellow = _render(yellow_frame, root / 'reopened-yellow.png')
        after_blue = _render(blue_frame, root / 'reopened-blue.png')
        _require(ImageChops.difference(before_yellow, after_yellow).getbbox() is None
                 and ImageChops.difference(before_blue, after_blue).getbbox() is None,
                 'Reopened parent render differs from the pre-save render')
        samples, audio = _decode_wav(output, exported, END * SAMPLES_PER_FRAME)
        dry = state['dry']
        _require(_rms(_left(samples, RED_START, BLUE_START)) < dry['red_rms'] * 0.05
                 and abs(_rms(_left(samples, BLUE_START, END)) - dry['blue_rms']) < dry['blue_rms'] * 0.02,
                 'Reopened export lost the child gain edit')
        _require(sha256(state['seed']) == state['revision'], 'The seed project changed during the nesting run')
        return {**audio, 'child_gain_db': gain, 'frames_identical': True,
                'preview': str(root / 'reopened-yellow.png')}

    check('persist.save_reopen', save_reopen, 'child.audio_gain')

    def frame_edges():
        frames = (9, 10, 39, 40, 69, 70)
        expected = ('green', 'yellow', 'yellow', 'blue', 'blue', 'black')
        _, *images = job([_command('sequence.open', item=state['parent']),
                          *[render(frame) for frame in frames]], state['final'])
        plates = {}
        for frame, want, image in zip(frames, expected, images):
            path = root / f'edge-{frame:03d}.png'
            plates[str(frame)] = {'expected': want,
                                  'rgb': _plate(_render(image, path), want, f'edge frame {frame}'),
                                  'preview': str(path)}
        return {'frames': plates, 'check': 'nest spans frames 10-69 inclusive; 70 is past the timeline end'}

    check('edges.frames', frame_edges, 'child.audio_gain')

    def mp4_export():
        output = root / 'nesting-final.mp4'
        _, exported = job([_command('sequence.open', item=state['parent']),
                           _command('file.exportMedia', path=str(output), format='h264', hardwareEncoding='off',
                                    bitrateMode='crf', crf=20, audio=True, wait=True)], state['final'])
        info = core.probe(output)
        _require(info['has_video'] and info['has_audio'] and info['video_codec'] == 'h264'
                 and info['audio_codec'] == 'aac' and (info['width'], info['height']) == (WIDTH, HEIGHT)
                 and info['fps'] == FPS and info['duration_us'] == 2_333_333,
                 f'Wrong exported MP4: {info}')
        core.run([core.tool('ffmpeg'), '-v', 'error', '-xerror', '-nostdin', '-i', output, '-f', 'null', '-'])
        frames = {9: 'green', 10: 'yellow', 40: 'blue', 69: 'blue'}
        plates = {}
        for frame, want in frames.items():
            path = root / f'export-edge-{frame:03d}.png'
            core.run([core.tool('ffmpeg'), '-y', '-v', 'error', '-i', output,
                      '-vf', f'select=eq(n\\,{frame})', '-fps_mode', 'passthrough', '-frames:v', '1', str(path)])
            with Image.open(path) as image:
                pixels = image.convert('RGB')
            plates[str(frame)] = {'expected': want, 'rgb': _plate(pixels, want, f'exported frame {frame}'),
                                  'preview': str(path)}
        return {'mp4': str(output), 'sha256': sha256(output), 'strict_decode': 'passed', 'probe': info,
                'render': exported.get('result'), 'frames': plates}

    check('export.mp4_strict', mp4_export, 'child.audio_gain')

    def reveal_selected():
        _, _, revealed, inspected = job([
            _command('playhead.set', frame=55),
            _command('timeline.select', clips=[state['nest_video']], add=False, toggle=False),
            _command('sequence.revealNested'), _call('sequence_inspect'),
        ], state['nested'])
        _require(revealed == {'sequence': state['child'], 'time': 45 * TICK}
                 and inspected['id'] == state['child'] and inspected['playhead'] == 45 * TICK,
                 f'revealNested did not map parent frame 55 to child frame 45: {revealed}, {inspected["playhead"]}')
        return {'parent_frame': 55, 'child_frame': 45, 'result': revealed}

    check('reveal.selected', reveal_selected, 'nest.create')

    def reveal_fallback():
        _, revealed, inspected = job([
            _command('playhead.set', frame=25), _command('sequence.revealNested'),
            _call('sequence_inspect'),
        ], state['nested'])
        _require(revealed == {'sequence': state['child'], 'time': 15 * TICK}
                 and inspected['id'] == state['child'] and inspected['playhead'] == 15 * TICK,
                 f'Playhead fallback reveal differs: {revealed}')
        return {'parent_frame': 25, 'child_frame': 15, 'selection': 'none', 'result': revealed}

    check('reveal.playhead_fallback', reveal_fallback, 'nest.create')

    expect_failure('failures.reveal_plain_clip',
                   [_command('timeline.select', clips=[state['clips'][0]], add=False, toggle=False),
                    _command('sequence.revealNested')],
                   'select a nested sequence clip', 'nested', 'nest.create')
    expect_failure('failures.nest_no_selection', [_command('clip.nest')], 'no clips selected',
                   'seed', 'fixture.seed')
    expect_failure('failures.open_media_item',
                   [_command('sequence.open', item=state['items'][1])], 'not a sequence',
                   'seed', 'fixture.seed')

    def selection_scope():
        selected, = job([_command('timeline.select', clips=state['clips'][1:], add=False, toggle=False)],
                        state['seed'])
        try:
            job([_command('clip.nest')], state['seed'])
        except RuntimeError as exc:
            _require('no clips selected' in str(exc), f'Unexpected cross-job refusal: {exc}')
            refusal = str(exc)
        else:
            raise AssertionError('Selection survived into a separate one-shot job')
        _, nested_result = job([
            _command('timeline.select', clips=state['clips'][1:], add=False, toggle=False),
            _command('clip.nest', name='Same-job nest'),
        ], state['seed'])
        return {'cross_job_refusal': refusal, 'selected_in_first_job': selected['selection'],
                'native_alternative': 'timeline.select and clip.nest in one craft-tools call list',
                'same_job_child': nested_result['sequence']}

    check('failures.selection_scope', selection_scope, 'fixture.seed')

    def close_fallback():
        _, _, inspected = job([_command('sequence.open', item=state['child']),
                               _command('sequence.close'), _call('sequence_inspect')], state['nested'])
        _require(inspected['id'] == state['parent'],
                 f'Closing the child did not fall back to the parent: {inspected["id"]}')
        return {'closed_child': state['child'], 'active_after_close': inspected['id']}

    check('open.close_fallback', close_fallback, 'nest.create')

    def outer_level():
        outer_project = root / 'nesting-outer.fcproj'
        _, nested_result, parent_seq, _ = job([
            _command('timeline.select', clips=[state['nest_video']], add=False, toggle=False),
            _command('clip.nest', name='Outer nest'), _call('sequence_inspect'),
            _command('file.saveAs', path=str(outer_project)),
        ], state['final'])
        outer, outer_clip = nested_result['sequence'], nested_result['clips'][0]
        _require([row[1:] for row in _spans(parent_seq)['Video 1']]
                 == [(state['items'][0], 0, 10), (outer, 10, 70)],
                 f'Outer nest did not wrap the inner nest: {_spans(parent_seq)}')
        _, outer_seq = job([_command('sequence.open', item=outer), _call('sequence_inspect')], outer_project)
        inner_rows = _spans(outer_seq)['Video 1']
        _require(len(inner_rows) == 1 and inner_rows[0][1:] == (state['child'], 0, 60),
                 f'Outer child does not contain the inner nest at 0-60: {inner_rows}')
        inner_clip = inner_rows[0][0]
        _, _, _, revealed, inspected = job([
            _command('sequence.open', item=outer), _command('playhead.set', frame=20),
            _command('timeline.select', clips=[inner_clip], add=False, toggle=False),
            _command('sequence.revealNested'), _call('sequence_inspect'),
        ], outer_project)
        _require(revealed == {'sequence': state['child'], 'time': 20 * TICK}
                 and inspected['id'] == state['child'],
                 f'Reveal through two nest levels differs: {revealed}')
        _, yellow_frame = job([_command('sequence.open', item=state['parent']), render(20)], outer_project)
        rgb = _plate(_render(yellow_frame, root / 'outer-yellow.png'), 'yellow', 'two-level nest render')
        return {'project': str(outer_project), 'outer': outer, 'outer_clip': outer_clip,
                'inner': state['child'], 'inner_clip': inner_clip, 'reveal': revealed,
                'parent_yellow_rgb': rgb, 'preview': str(root / 'outer-yellow.png'),
                'check': 'nesting a nest keeps pixels and reveal mapping through both levels'}

    check('nest.outer_level', outer_level, 'child.audio_gain')

    def toggle_modes():
        consumer = root / 'nesting-consumer.fcproj'
        _, as_nest, placed_nest, nest_seq, frame15, frame45, as_clips, placed_clips, clip_seq, frame75, frame105, _ = job([
            _command('file.newSequence', name='Consumer', width=WIDTH, height=HEIGHT, fps=FPS, video=1, audio=1),
            _command('sequence.nestSequences', on=True),
            _command('timeline.place', item=state['child'], track='V1', frame=0, duration={'frame': 60}),
            _call('sequence_inspect'), render(15), render(45),
            _command('sequence.nestSequences', on=False),
            _command('timeline.place', item=state['child'], track='V1', frame=60, duration={'frame': 60}),
            _call('sequence_inspect'), render(75), render(105),
            _command('file.saveAs', path=str(consumer)),
        ], state['final'])
        _require(as_nest == {'nest': True} and as_clips == {'nest': False},
                 f'nestSequences did not report the requested mode: {as_nest}, {as_clips}')
        nest_rows = _spans(nest_seq)['Video 1']
        _require(nest_rows == [(placed_nest['clips'][0], state['child'], 0, 60)],
                 f'Nest mode did not place one nested clip: {nest_rows}')
        clip_rows = _spans(clip_seq)['Video 1'][1:]
        _require([row[1:] for row in clip_rows]
                 == [(state['items'][1], 60, 90), (state['items'][2], 90, 120)],
                 f'Individual-clip mode did not expand the source tracks: {clip_rows}')
        overlay_rows = _spans(clip_seq).get('Video 2', [])
        _require([row[1:] for row in overlay_rows] == [(state['items'][3], 60, 90)],
                 f'Individual-clip mode dropped the child overlay track: {overlay_rows}')
        plates = {'15': _plate(_render(frame15, root / 'consumer-nest-15.png'), 'yellow', 'nest mode frame 15'),
                  '45': _plate(_render(frame45, root / 'consumer-nest-45.png'), 'blue', 'nest mode frame 45'),
                  '75': _plate(_render(frame75, root / 'consumer-clips-75.png'), 'yellow', 'clip mode frame 75'),
                  '105': _plate(_render(frame105, root / 'consumer-clips-105.png'), 'blue', 'clip mode frame 105')}
        return {'project': str(consumer), 'nest_mode_rows': nest_rows, 'clip_mode_rows': clip_rows,
                'overlay_rows': overlay_rows, 'plates': plates,
                'check': 'nest mode places one sequence clip; individual-clip mode expands every child track'}

    check('toggle.nest_sequences', toggle_modes, 'child.audio_gain')

    def toggle_default():
        _, flag, _, inspected = job([
            _command('file.newSequence', name='Default toggle', width=WIDTH, height=HEIGHT, fps=FPS,
                     video=1, audio=1),
            _command('sequence.nestSequences'),
            _command('timeline.place', item=state['child'], track='V1', frame=0, duration={'frame': 60}),
            _call('sequence_inspect'),
        ], state['nested'])
        rows = _spans(inspected)['Video 1']
        if flag['nest']:
            _require(len(rows) == 1 and rows[0][1] == state['child'],
                     f'Default toggle reported nest but placed {rows}')
        else:
            _require([row[1] for row in rows] == state['items'][1:3],
                     f'Default toggle reported clips but placed {rows}')
        return {'reported': flag, 'placed_items': [row[1] for row in rows],
                'check': 'parameterless toggle report matches the placement it produces'}

    check('toggle.default_report', toggle_default, 'nest.create')

    failed = any(row['status'] != 'passed' for row in checks.values())
    return {'status': 'failed' if failed else 'passed', 'backend': 'filmcraft', 'cases': checks}
