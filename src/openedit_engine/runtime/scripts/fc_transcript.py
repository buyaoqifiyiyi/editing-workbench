"""Import a verified offline word transcript into FilmCraft and caption one timeline placement."""
import math
from pathlib import Path

from caption_review import command
import filmcraft_backend as film
import runtime_core as core
import transcribe


def _caption_groups(mapped, words, max_chars, gap_seconds):
    groups = []
    current = None
    previous_index = None
    for row in mapped:
        index = int(row['text'])
        if not 0 <= index < len(words):
            raise ValueError('Projected source word index is outside the verified report')
        word = words[index]
        text = word['text']
        if (current is None or current['segment'] != word['segment_index'] or previous_index + 1 != index
                or (row['start'] - current['end']) / film.TICKS_PER_SEC >= gap_seconds
                or len((current['text'] + text).strip()) > max_chars):
            current = {'segment': word['segment_index'], 'start': row['start'], 'end': row['end'], 'text': text}
            groups.append(current)
        else:
            current['text'] += text
            current['end'] = row['end']
        previous_index = index
    return groups


def import_words(client, params):
    if not isinstance(params, dict) or set(params) - {'item', 'report', 'captionTrack', 'clip', 'maxChars', 'maxGapSeconds'}:
        raise ValueError('transcript.importWords requires item and report; optional captionTrack, clip and maxChars')
    item = params.get('item')
    if type(item) is not int or item <= 0 or not isinstance(params.get('report'), str):
        raise ValueError('Specify a source item ID and transcript-report.json path')
    captioning = 'captionTrack' in params
    clip = params.get('clip')
    limit = params.get('maxChars', 32)
    gap = params.get('maxGapSeconds', .5)
    if captioning:
        if (type(clip) is not int or clip <= 0 or not isinstance(params['captionTrack'], str)
                or not params['captionTrack'].strip() or type(limit) is not int or limit < 1
                or type(gap) not in (float, int) or not math.isfinite(gap) or gap <= 0):
            raise ValueError('Caption output requires a clip ID, new track name, positive maxChars and positive finite maxGapSeconds')
    elif set(params) & {'clip', 'maxChars', 'maxGapSeconds'}:
        raise ValueError('Specify captionTrack to create subtitles from a timeline clip')

    report = core.read_json(params['report'], unique_keys=True)
    options = report.get('params') if isinstance(report, dict) else None
    if (not isinstance(options, dict) or report.get('status') != 'passed' or options.get('word_timestamps') is not True
            or options.get('level') != 'word' or not isinstance(report.get('segments'), list)):
        raise ValueError('Provide a passed transcribe --word-timestamps report')
    sources = command(client, 'media.status', item=item)
    if len(sources) != 1 or sources[0]['item'] != item or sources[0]['status'] != 'online':
        raise ValueError('The transcript target must be an online source item')
    media = Path(sources[0]['path']).resolve(strict=True)
    recorded = report.get('input')
    audio = report.get('audio')
    if (not isinstance(recorded, str) or not Path(recorded).is_absolute() or Path(recorded).resolve() != media
            or not isinstance(audio, dict) or audio.get('bytes') != media.stat().st_size
            or transcribe.sha256(media) != str(audio.get('sha256')).upper()):
        raise ValueError('Transcript source path, byte size or SHA256 does not match the FilmCraft item')
    words = transcribe.word_cues(report['segments'], audio.get('seconds'))
    if not words:
        raise ValueError('Report contains no timed words')
    language = (report.get('info') or {}).get('language') or options.get('language') or 'und'
    native_words = []
    for w in words:
        model = report['segments'][w['segment_index']]['words'][w['word_index']]
        native_words.append({'text': w['text'], 'start': film._ticks(w['start']), 'end': film._ticks(w['end']),
                             'confidence': model['probability']})

    def store(rows):
        return command(client, 'transcript.set', item=item, transcript={'language': language, 'speakers': [], 'words': rows})

    if captioning:
        # FC trims token separators and exposes sequence times without source word indices.
        # Project indices in the unsaved session, then replace them with the real transcript before saving.
        store([dict(w, text=str(i)) for i, w in enumerate(native_words)])
        projected = [r for r in command(client, 'transcript.inspect')['words'] if r['item'] == item]
        mapped = [r for r in projected if r['clip'] == clip]
        if not mapped:
            seq = client.call_tool('sequence_inspect')
            picture = next((c for t in seq['video'] for c in t['items'] if c['clip'] == clip and c['item'] == item), None)
            if picture and picture.get('link') is not None:
                fields = ('link', 'item', 'startFrame', 'endFrame', 'sourceIn', 'sourceOut')
                partners = [c['clip'] for t in seq['audio'] for c in t['items'] if all(c[k] == picture[k] for k in fields)]
                if len(partners) == 1:
                    mapped = [r for r in projected if r['clip'] == partners[0]]
        if not mapped:
            raise ValueError('No transcript words on that timeline placement; use the audio clip ID for linked media')
        groups = _caption_groups(mapped, words, limit, gap)
    stored = store(native_words)
    if stored['words'] != len(native_words):
        raise ValueError('FilmCraft did not accept every source word')
    if captioning:
        track = command(client, 'captions.newTrack', format='Subtitle', language=language, name=params['captionTrack'])['track']
        for g in groups:
            command(client, 'captions.add', track=track, text=g['text'].strip(), time=g['start'],
                    durationSeconds=(g['end'] - g['start']) / film.TICKS_PER_SEC)
