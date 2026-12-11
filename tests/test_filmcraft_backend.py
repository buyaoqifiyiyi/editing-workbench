import json
import math
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import wave
import xml.etree.ElementTree as ET

from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1] / 'src/openedit_engine/runtime/scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import captions
import filmcraft_backend
import open_engine


class FilmCraftCaptionTracksTests(unittest.TestCase):
    def test_build_keeps_named_subtitle_tracks_and_styles_separate(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            image = root / 'background.png'
            Image.new('RGB', (320, 180), '#172340').save(image)
            plan = root / 'plan.json'
            plan.write_text(json.dumps({
                'schema_version': 2,
                'name': 'caption-tracks',
                'canvas': {'width': 320, 'height': 180, 'fps': 30},
                'clips': [{'path': str(image), 'start': 0, 'duration': 2}],
                'captions': [
                    {'kind': 'subtitle', 'track': 'English', 'text': 'Hello',
                     'start': 0.2, 'duration': 0.2, 'size': 24},
                    {'kind': 'subtitle', 'track': '中文字幕', 'text': '你好',
                     'start': 0.5, 'duration': 0.2, 'size': 32},
                    {'kind': 'subtitle', 'track': 'English', 'text': 'World',
                     'start': 0.8, 'duration': 0.2, 'size': 24},
                ],
            }), encoding='utf-8')

            report = open_engine.build(plan, root / 'build')
            readback = filmcraft_backend.exec_commands(
                [{'id': 'captions.list'}], project=report['project'],
            )
            tracks = readback['results'][0]['result']['tracks']
            self.assertEqual(
                {track['name']: (track['style']['size'], [cue['text'] for cue in track['captions']])
                 for track in tracks},
                {'English': (24, ['Hello', 'World']), '中文字幕': (32, ['你好'])},
            )
            self.assertNotIn('interchange_subtitles', report)

    def test_exchange_build_exports_caption_sidecars_without_overwriting(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            image = root / 'background.png'
            Image.new('RGB', (320, 180), '#172340').save(image)
            plan = root / 'plan.json'
            plan.write_text(json.dumps({
                'schema_version': 2,
                'name': 'caption-exchange',
                'canvas': {'width': 320, 'height': 180, 'fps': 30},
                'clips': [{'path': str(image), 'start': 0, 'duration': 2}],
                'captions': [
                    {'kind': 'subtitle', 'track': '中/文', 'text': '第一行\n第二行',
                     'start': 1, 'duration': 0.2},
                    {'kind': 'subtitle', 'track': '中:文', 'text': '另一轨',
                     'start': 0.2, 'duration': 0.4},
                    {'kind': 'subtitle', 'track': '中/文', 'text': '更早',
                     'start': 0.1, 'duration': 0.3},
                    {'kind': 'graphic', 'text': '色彩标题', 'highlights': [{'start': 0, 'end': 2, 'color': '#FACC15'}],
                     'start': 0.6, 'duration': 0.4},
                ],
            }), encoding='utf-8')
            existing = root / 'captions-cut-subtitle-中_文.srt'
            existing.write_bytes(b'user subtitle')
            otio = root / 'cut.otio'
            fcpxml = root / 'cut.fcpxml'

            out = root / 'build'
            report = open_engine.build(plan, out, export_otio=otio, export_fcpxml=fcpxml)
            self.assertEqual(report['interchange'], {'otio': str(otio), 'fcpxml': str(fcpxml)})
            self.assertTrue(json.loads(otio.read_text(encoding='utf-8'))['OTIO_SCHEMA'].startswith('Timeline.'))
            self.assertEqual(ET.parse(fcpxml).getroot().tag, 'fcpxml')
            manifest = json.loads((out / 'build-report.json').read_text(encoding='utf-8'))
            sidecars = manifest['interchange_subtitles']
            self.assertEqual(sidecars, report['interchange_subtitles'])
            self.assertEqual(sidecars['otio'], sidecars['fcpxml'])
            self.assertEqual(existing.read_bytes(), b'user subtitle')
            rows = sidecars['otio']
            self.assertEqual(len(rows), 3)
            self.assertEqual(len({row['track_id'] for row in rows}), 3)
            self.assertEqual(len({row['path'] for row in rows}), 3)
            project = Path(report['project'])
            self.assertEqual(filmcraft_backend.file_hash.sha256(project), report['project_sha256'])
            readback = filmcraft_backend.exec_commands([{'id': 'captions.list'}], project=project)
            self.assertEqual({t['name'] for t in readback['results'][0]['result']['tracks']}, {'中/文', '中:文'})

            actual = {}
            for row in rows:
                path = Path(row['path'])
                self.assertEqual(path.parent, root)
                self.assertEqual(path.suffix, '.srt')
                self.assertNotEqual(path, existing)
                cues = captions.read_srt(path)
                self.assertEqual(len(cues), row['cue_count'])
                key = row['track_name'] if row['kind'] == 'subtitle' else row['kind']
                actual[key] = [(cue['text'], cue['start'], cue['end']) for cue in cues]
            self.assertEqual(actual, {
                '中/文': [('更早', 0.1, 0.4), ('第一行\n第二行', 1.0, 1.2)],
                '中:文': [('另一轨', 0.2, 0.6)],
                'graphic': [('色彩标题', 0.6, 1.0)],
            })
            original_otio = otio.read_bytes()
            with self.assertRaises(FileExistsError):
                open_engine.build(plan, root / 'rebuild', export_otio=otio)
            self.assertEqual(otio.read_bytes(), original_otio)

    def test_build_applies_standalone_audio_speed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            image = root / 'background.png'
            Image.new('RGB', (320, 180), '#172340').save(image)
            wav = root / 'tone.wav'
            sr = 48000
            samples = [int(12000 * math.sin(2 * math.pi * 440 * i / sr)) for i in range(sr * 4)]
            with wave.open(str(wav), 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(struct.pack('<' + 'h' * len(samples), *samples))

            plan = root / 'plan.json'
            plan.write_text(json.dumps({
                'schema_version': 2,
                'name': 'audio-speed',
                'canvas': {'width': 320, 'height': 180, 'fps': 30},
                'clips': [{'path': str(image), 'start': 0, 'duration': 2}],
                'audio': [
                    {'path': str(wav), 'track': 'voice', 'start': 0.2, 'duration': 1.5, 'source_in': 0.5, 'speed': 2.0},
                    {'path': str(wav), 'track': 'music', 'start': 0.0, 'duration': 1.0, 'source_in': 0.0, 'speed': 1.0},
                ],
            }), encoding='utf-8')

            report = open_engine.build(plan, root / 'build')
            fcproj = json.loads(Path(report['project']).read_text(encoding='utf-8'))
            audio_items = []
            for item in fcproj['project']['items'].values():
                seq = item.get('kind', {}).get('Sequence')
                if seq:
                    for trk in seq.get('audio_tracks', []):
                        audio_items.extend(trk.get('items', []))

            tol = filmcraft_backend.TICKS_PER_SEC / 30.0 + 1.0
            fast = [a for a in audio_items if abs(a['start'] - round(0.2 * filmcraft_backend.TICKS_PER_SEC)) <= tol]
            ctrl = [a for a in audio_items if abs(a['start']) <= tol]
            self.assertEqual(len(fast), 1, audio_items)
            self.assertEqual(len(ctrl), 1, audio_items)
            self.assertAlmostEqual(fast[0]['speed'], 2.0, places=3)
            self.assertAlmostEqual(fast[0]['duration'], 1.5 * filmcraft_backend.TICKS_PER_SEC, delta=tol)
            self.assertAlmostEqual(ctrl[0]['speed'], 1.0, places=3)
            self.assertAlmostEqual(ctrl[0]['duration'], 1.0 * filmcraft_backend.TICKS_PER_SEC, delta=tol)
