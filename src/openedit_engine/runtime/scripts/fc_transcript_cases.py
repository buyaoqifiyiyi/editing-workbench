"""Check native text-based edits and source-spacing import through the public workbench."""
from array import array
import json
import subprocess

from fc_speed_cases import _seed
from file_hash import sha256
from filmcraft_backend import TICKS_PER_SEC as TICKS
from filmcraft_native_cases import _call, _command, _require
import runtime_core as core


def _captions(job, run, root, media, project, item, clip):
    # Synthetic word-time fixture. Actual recognition is a separate offline-model check.
    tokens = [('有', 0, .25), ('声', .25, .5), (' AI', .5, .75), (' demo', .75, 1),
              ('，', 1, 1.25), ('真的', 1.25, 1.5), (' 再', 2.5, 2.75), ('看', 2.75, 3)]
    words = [dict(word=t, start=a, end=b, probability=.9) for t, a, b in tokens]
    report = root / 'transcript-report.json'
    report.write_text(json.dumps({'status': 'passed', 'input': str(media), 'test_fixture': 'synthetic word timings',
        'params': {'language': 'zh', 'word_timestamps': True, 'level': 'word'},
        'audio': {'sha256': sha256(media).upper(), 'bytes': media.stat().st_size, 'seconds': 4},
        'segments': [{'start': 0, 'end': 3, 'text': ''.join(t for t, _, _ in tokens), 'words': words}]}), encoding='utf-8')
    before = job('timeline', {'project': str(project)})
    edit = {'id': 'transcript.importWords', 'params': {'item': item, 'clip': clip, 'report': str(report),
                                                       'captionTrack': 'Original spacing'}}
    revised = job('timeline', {'project': str(project), 'revision': before['revision'], 'out': str(root/'captions'),
                               'edits': [edit]})
    reopened = job('timeline', {'project': revised['project']})
    cues = [(c['start'], c['end'], c['text']) for c in reopened['captions']]
    _require(cues == [(0, 1.5, '有声 AI demo，真的'), (2.5, 3, '再看')], f'Wrong subtitle boundaries or spacing: {cues}')
    movie = root / 'burned.mp4'
    native, = run('filmcraft', [_command('file.exportMedia', path=str(movie), format='h264', audio=True, wait=True,
                          hardwareEncoding='off', burnCaptions=True)], revised['project'])
    decoded = subprocess.run([core.tool('ffmpeg'), '-v', 'error', '-xerror', '-i', str(movie), '-an', '-fps_mode',
                              'passthrough', '-pix_fmt', 'gray', '-f', 'rawvideo', '-'], check=True, capture_output=True)
    stride = 160 * 96
    _require(native['result']['frames'] == 96 and len(decoded.stdout) == stride*96, 'Caption export frame count differs')
    for i in range(96):
        visible = max(decoded.stdout[i*stride:(i+1)*stride]) > 80
        _require(visible == (i < 36 or 60 <= i < 72), f'Burned subtitle visibility differs at frame {i}')
    undo = job('timeline', {'project': revised['project'], 'undo': True})
    _require(undo['revision'] == before['revision'] == sha256(project) and undo['captions'] == before['captions'],
             'Transcript revision changed the source or failed to undo')
    return revised['project'], cues


def _decoded_peak(run, root, project, frames):
    wav = root/(project.stem+'.wav')
    export, = run('filmcraft', [_command('file.exportMedia', path=str(wav), format='wav', wait=True)], project)
    pcm = subprocess.run([core.tool('ffmpeg'), '-v', 'error', '-xerror', '-i', str(wav), '-ac', '1', '-ar', '48000',
                          '-f', 's16le', '-'], check=True, capture_output=True)
    samples = array('h')
    samples.frombytes(pcm.stdout)
    _require(not export['offlineMedia'] and len(samples) == frames*2000, 'Edited audio duration differs')
    return max(map(abs, samples[124800:129600]))  # 2.60–2.70 seconds, inside the lifted span


def verify(job, run, root, inspect_models):
    root.mkdir()
    media, project, talk = root/'tone.mp4', root/'seed.fcproj', root/'talk.fcproj'
    subprocess.run([core.tool('ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i', 'color=s=160x96:r=24:d=4',
                    '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=4', '-c:v', 'libx264',
                    '-c:a', 'aac', str(media)], check=True, capture_output=True)
    _seed(run, media, project)
    models, seq = run('filmcraft', [inspect_models, _call('sequence_inspect')], project)
    _require(isinstance(models['available'], bool) and models['default'] in {m['id'] for m in models['models']},
             'Incomplete native recognition model catalog')
    clip = seq['audio'][0]['items'][0]
    item = clip['item']
    captions, cues = _captions(job, run, root, media, project, item, seq['video'][0]['items'][0]['clip'])
    original, = run('filmcraft', [_command('transcript.inspect')], captions)
    _require([w['text'] for w in original['words']] == ['有', '声', 'AI', 'demo', '，', '真的', '再', '看']
             and all(abs(w['confidence']-.9) < 1e-5 for w in original['words']), 'Source transcript differs')

    tokens = [('Start', 0, .4, 0), ('um', .5, .75, 0), ('here', 1, 1.4, 0), ('Next', 2.4, 2.8, 1), ('shot', 3, 3.5, 1)]
    words = [{'text': t, 'start': round(a*TICKS), 'end': round(b*TICKS), 'speaker': s} for t,a,b,s in tokens]
    transcript = {'language': 'en', 'speakers': [{'name': 'One'}, {'name': 'Two'}], 'words': words}
    selected_words = {'from': 3, 'to': 4}
    saved, found, selected, state, renamed, english, _ = run('filmcraft', [
        _command('transcript.set', item=item, transcript=transcript), _command('transcript.search', query='Next'),
        _command('transcript.select', **selected_words), _call('sequence_inspect'),
        _command('transcript.renameSpeaker', item=item, speaker=1, name='Editor'),
        _command('transcript.createCaptions', maxChars=16, lines=1, name='English'),
        _command('file.saveAs', path=str(talk))], project)
    match, = found['matches']
    _require(saved['words']==5 and match['from']==match['to']==3 and state['in']==selected['start']
             and state['out']+TICKS//24==selected['end'] and renamed['renamed']==1 and english['captions']==2,
             'Phrase search, sequence marks, speaker edit or English captions differ')
    native, subtitles = run('filmcraft', [_command('transcript.inspect'), _command('captions.list')], talk)
    _require(native['speakers']==['One','Editor'] and [c['text'] for c in subtitles['tracks'][0]['captions']]
             == ['Start um here','Next shot'], 'Saved English transcript or captions differ')
    edits = {}
    full = ['Start','um','here','Next','shot']
    for name, params, frames, texts in [
            ('lift', selected_words, 96, full[:3]), ('extract', selected_words, 69, full[:3]),
            ('removeFillers', {'fillers':['um']}, 90, ['Start','here','Next','shot']),
            ('removePauses', {'minSeconds':.8,'keepSeconds':.125}, 79, full), ('delete', {'items':[item]}, 96, [])]:
        copy = root/(name+'.fcproj')
        run('filmcraft', [_command('transcript.'+name, **params), _command('file.saveAs', path=str(copy))], talk)
        info, tracks = run('filmcraft', [_command('transcript.inspect'), _call('sequence_inspect')], copy)
        _require(tracks['durationFrames']==frames and [w['text'] for w in info['words']]==texts, f'Wrong saved {name} result')
        edits[name] = {'frames': frames, 'words': texts}
        if name in ('lift','extract'):
            peak = _decoded_peak(run, root, copy, frames)
            _require(peak==0 if name=='lift' else peak>500, f'{name} did not deliver the expected audible gap or cut')
            edits[name]['decoded_peak'] = peak
    return {'status':'passed','source_caption_project':captions,'cues':cues,'edits':edits,
            'native_recognizer_available':models['available'],'english_project':str(talk)}
