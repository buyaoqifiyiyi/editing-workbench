import asyncio
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock

from mcp import Client, StdioServerParameters
from openedit_engine import api

sys.path.insert(0, str(api.RUNTIME / 'scripts'))
import timeline_edit
import fc_transcript


class TranscriptImportTests(unittest.TestCase):
    def test_changed_media_rejected_before_touching_transcript(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            media, report = root / 'source.wav', root / 'report.json'
            media.write_bytes(b'new audio')
            report.write_text(json.dumps({'input': str(media), 'status': 'passed', 'segments': [],
                'params': {'word_timestamps': True, 'level': 'word'}, 'audio': {
                    'bytes': media.stat().st_size, 'sha256': hashlib.sha256(b'old audio').hexdigest()}}), encoding='utf-8')
            client = Mock()
            client.call_tool.return_value = [{'item': 4, 'status': 'online', 'path': str(media)}]
            with self.assertRaisesRegex(ValueError, 'SHA256'):
                fc_transcript.import_words(client, {'item': 4, 'report': str(report)})
            client.call_tool.assert_called_once_with('command_run', {'id': 'media.status', 'params': {'item': 4}})


class ClipTimingTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.call_tool.return_value = {
            'settings': {'frame_rate': {'num': 30000, 'den': 1001}},
            'video': [{'locked': False, 'items': [{'clip': 4, 'link': 8}]}],
            'audio': [{'locked': True, 'items': [{'clip': 5, 'link': 8}]}],
        }

    def test_graphic_edit_requires_the_requested_layer_and_character_range(self):
        rows = {'clip': 4, 'layers': [{'layer': 0, 'kind': 'text', 'text': 'A🚲好'}]}
        self.client.call_tool.return_value = rows
        for options in ({'layer': True}, {'layer': -1}, {'layer': 1}, {'layer': 0, 'start': 1, 'end': 4}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                timeline_edit.edit_graphic(self.client, 'graphics.setCharStyle',
                                           {'clip': 4, 'style': {'bold': True}, **options})
        with self.assertRaisesRegex(ValueError, 'requested clip'):
            timeline_edit.edit_graphic(self.client, 'graphics.fontSizeUp', {'clip': 7, 'layer': 0})
        self.assertTrue(all(call.args[1]['id'] == 'graphics.list' for call in self.client.call_tool.call_args_list))

    def test_hold_uses_sequence_rate_and_does_not_change_input(self):
        params = {'clips': [4], 'frame': 23}
        name = 'clip.frameHoldOptions'
        self.assertEqual(timeline_edit.apply(self.client, [{'id': name, 'params': params}]), [name])
        self.client.call_tool.assert_called_with('command_run', {'id': name, 'params': {
            'clips': [4], 'holdOn': 'sequenceTime', 'time': 23 * 254016000000 * 1001 // 30000}})
        self.assertEqual(params, {'clips': [4], 'frame': 23})

    def test_mask_tracking_stops_at_clip_end_and_restores_an_unset_playhead(self):
        seq = {'video': [{'items': [{'clip': 4, 'startFrame': 4, 'endFrame': 20}]}], 'playhead': None}
        params = {'clip': 4, 'effect': 'opacity', 'mask': 0, 'startFrame': 4, 'endFrame': 20}
        with self.assertRaisesRegex(ValueError, 'inside the target'):
            timeline_edit.track_mask(self.client, seq, params)
        self.client.call_tool.assert_not_called()
        rows = {'masks': [{'effect': 1, 'effectId': 'opacity', 'mask': 0}]}
        self.client.call_tool.side_effect = [rows, None, {'status': {'finished': True, 'result': {'frames': 8}}}, None]
        timeline_edit.track_mask(self.client, seq, {**params, 'endFrame': 12})
        self.client.call_tool.assert_called_with('command_run', {'id': 'playhead.set', 'params': {'time': 0}})
        self.client.call_tool.side_effect = [rows, None, {'status': {'finished': True, 'result': {'frames': 3}}}]
        with self.assertRaisesRegex(ValueError, 'did not finish'):
            timeline_edit.track_mask(self.client, seq, {**params, 'endFrame': 12})

    def test_audio_analysis_requires_audio_and_all_requested_results(self):
        edit = {'id': 'essentialSound.autoMatch', 'params': {'clips': [4]}}
        with self.assertRaisesRegex(ValueError, 'requires audio clip IDs'):
            timeline_edit.apply(self.client, [edit])
        sequence = {'video': [], 'audio': [{'locked': False, 'items': [{'clip': 4}, {'clip': 5}]}]}
        self.client.call_tool.side_effect = [sequence, {'clips': [{'clip': 4}]}]
        edit['params']['clips'] = [4, 5]
        analysis = []
        with self.assertRaisesRegex(ValueError, 'did not process'):
            timeline_edit.apply(self.client, [edit], audio_analysis=analysis)
        self.assertEqual(analysis, [])

    def test_rate_stretch_respects_locked_link(self):
        name = 'timeline.rateStretch'
        params = {'clip': 4, 'edge': 'out', 'deltaFrames': 8}
        with self.assertRaisesRegex(ValueError, 'linked clip is on a locked track'):
            timeline_edit.apply(self.client, [{'id': name, 'params': params}])
        self.client.call_tool.assert_called_once_with('sequence_inspect')
        self.assertEqual(timeline_edit.apply(self.client, [{'id': name, 'params': {**params, 'linked': False}}]), [name])


class TimelineDelivery(unittest.IsolatedAsyncioTestCase):
    async def test_edit_history_and_cancelled_export(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            video = root / 'source.mp4'
            subprocess.run([os.getenv('OPENEDIT_FFMPEG') or 'ffmpeg', '-v', 'error',
                            '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=4', '-f', 'lavfi', '-i',
                            'sine=frequency=413:duration=4', '-c:v', 'libx264', '-c:a', 'aac', str(video)], check=True)
            plan = root / 'plan.json'
            plan.write_text(json.dumps(dict(schema_version=2, name='batch', canvas=dict(width=320, height=180, fps=25),
                                          clips=[dict(path=str(video), start=0, duration=4)],
                                          captions=[dict(kind='subtitle', track='C1', text='after', start=2, duration=1)])),
                            encoding='utf-8')
            subprocess.run([sys.executable, '-m', 'openedit_engine', 'build', '--plan', str(plan),
                            '--out', str(root / 'build')], check=True, stdout=subprocess.DEVNULL)
            source = next((root / 'build').glob('*.fcproj'))
            env = {k: os.environ[k] for k in ('LOCALAPPDATA', 'PATH', 'SYSTEMROOT', 'USERPROFILE', 'TEMP', 'TMP')
                   if k in os.environ}
            for key in ('OPENEDIT_FILMCRAFT_CLI', 'OPENEDIT_EFFECTCRAFT_CLI', 'OPENEDIT_FFMPEG', 'OPENEDIT_FFPROBE'):
                if key in os.environ:
                    env[key] = os.environ[key]
            server = StdioServerParameters(command=sys.executable, env=env, args=['-m', 'openedit_engine.mcp_server',
                                                                                 '--no-release-check', '--state-dir', str(root / 'jobs')])

            async def call(client, operation, params, *, cancel_at=None, expected='succeeded'):
                started = (await client.call_tool('start_job', dict(operation=operation, params=params))).structured_content
                job = dict(job_id=started['job_id'])
                async with asyncio.timeout(90):
                    while True:
                        status = (await client.call_tool('job_status', job)).structured_content
                        if status['finished'] is not None:
                            break
                        if cancel_at and cancel_at.exists():
                            stopped = (await client.call_tool('cancel_job', job)).structured_content
                            self.assertEqual(stopped['state'], 'cancelled')
                            return
                        await asyncio.sleep(0.04)
                self.assertEqual(status['state'], expected, status)
                return json.loads((await client.call_tool('read_job_output', job)).structured_content['text'])

            work = root / 'checkpoints'
            async with Client(server) as client:
                read = await call(client, 'timeline', dict(project=str(source)))
                clip = next(t['clips'][0]['id'] for t in read['tracks'] if t['kind'] == 'video' and t['clips'])
                audio = next(t['id'] for t in read['tracks'] if t['kind'] == 'audio' and not t['clips'])
                trim = dict(id='timeline.trim', params=dict(clip=clip, edge='out', mode='regular', deltaFrames=-2))
                place = dict(id='audio.placeFile', params=dict(path=str(video), track=audio, frame=0))
                edit = dict(project=str(source), revision=read['revision'], out=str(root / 'edit'))
                await call(client, 'timeline', dict(edit, revision='wrong', edits=json.dumps([trim])), expected='failed')
                await call(client, 'timeline', dict(edit, edits=json.dumps([trim, dict(id='file.save')])), expected='failed')
                note = {'id': 'markers.addRange', 'params': {'frame': 2, 'durationFrames': 4, 'comment': 'review'}}
                for bad in [{'id': 'markers.delete', 'params': {'marker': -1}},
                            {'id': 'markers.add', 'params': {'name': 'no explicit frame'}},
                            {'id': 'markers.edit', 'params': {'marker': 1, 'target': 'source'}},
                            {'id': 'clip.frameHold', 'params': {'clips': [clip], 'frame': 1, 'time': 0}},
                            {'id': 'clip.frameHoldOptions', 'params': {'clips': [clip], 'frame': 1, 'holdOn': 'out'}},
                            {'id': 'lumetri.applyMatch', 'params': {'clip': clip, 'referenceFrame': 1}},
                            {'id': 'lumetri.applyPreset', 'params': {'clips': [clip]}},
                            {'id': 'lumetri.setLook', 'params': {'clip': clip, 'path': 'grade.cube', 'lut': ''}},
                            {'id': 'timeline.rateStretch', 'params': {'clip': clip, 'edge': 'out'}}]:
                    await call(client, 'timeline', dict(edit, edits=json.dumps([note, bad])), expected='failed')
                self.assertFalse((root / 'edit').exists())
                change = await call(client, 'timeline', dict(edit, edits=[trim, place]))
                self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), read['revision'])
                self.assertEqual(next(c['end_frame'] for t in change['tracks'] for c in t['clips'] if c['id'] == clip), 98)
                self.assertTrue(next(t['clips'] for t in change['tracks'] if t['id'] == audio))
                undo = await call(client, 'timeline', dict(project=change['project'], undo=True))
                redo = await call(client, 'timeline', dict(project=undo['project'], redo=str(root / 'edit')))
                self.assertEqual((undo['revision'], redo['revision']), (read['revision'], change['revision']))
                lift = dict(id='sequence.liftRange', params=dict(start_frame=15, end_frame=25))
                lifted = await call(client, 'timeline', dict(project=redo['project'], revision=redo['revision'],
                                    edits=[lift], out=str(root / 'lift')))
                reopened = await call(client, 'timeline', dict(project=lifted['project']))
                self.assertEqual(lifted['native_commands'], ['sequence.lift'])
                self.assertEqual(reopened['frames'], redo['frames'])
                self.assertEqual(reopened['captions'], redo['captions'])
                picture = next(t for t in reopened['tracks'] if t['kind'] == 'video' and t['clips'])
                self.assertEqual([(c['start_frame'], c['end_frame']) for c in picture['clips']], [(0, 15), (25, 98)])
                self.assertEqual(hashlib.sha256(Path(redo['project']).read_bytes()).hexdigest(), redo['revision'])
                empty = await call(client, 'timeline', dict(project=lifted['project'], revision=lifted['revision'],
                                   edits=[lift], out=str(root / 'empty-lift')), expected='failed')
                self.assertIn('No targeted media', empty['error'])
                self.assertFalse((root / 'empty-lift').exists())
                cut = dict(id='sequence.cutRange', params=dict(start_frame=15, end_frame=25))
                cut_file = root / 'cut.json'
                cut_file.write_text(json.dumps([cut]), encoding='utf-8')
                shorter = await call(client, 'timeline', dict(project=redo['project'], revision=redo['revision'],
                                     edits=str(cut_file), out=str(root / 'cut')))
                self.assertEqual(shorter['native_commands'], ['sequence.extract'])
                self.assertEqual(shorter['frames'], redo['frames'] - 10)
                self.assertAlmostEqual(shorter['captions'][0]['start'], 1.6)
                export = dict(project=shorter['project'], work=str(work), segment_frames=12)
                await call(client, 'resume-export', export, cancel_at=work / 'video-000000012.mov')
            async with Client(server) as restarted:
                done = await call(restarted, 'resume-export', export)
                self.assertIn('video-000000000.mov', done['reused'])
                self.assertTrue(done['rendered'])
                self.assertEqual(done['frames'], shorter['frames'])
                self.assertEqual(done['strict_decode'], 'passed')
                again = await call(restarted, 'resume-export', export)
                self.assertTrue(again['already_complete'])
                with video.open('ab') as stream:
                    stream.write(b'changed')
                refusal = await call(restarted, 'resume-export', export, expected='failed')
                self.assertIn('changed', refusal['error'])
