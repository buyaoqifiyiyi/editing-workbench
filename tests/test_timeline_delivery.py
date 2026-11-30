import asyncio
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from mcp import Client, StdioServerParameters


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
                self.assertFalse((root / 'edit').exists())
                change = await call(client, 'timeline', dict(edit, edits=json.dumps([trim, place])))
                self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), read['revision'])
                self.assertEqual(next(c['end_frame'] for t in change['tracks'] for c in t['clips'] if c['id'] == clip), 98)
                self.assertTrue(next(t['clips'] for t in change['tracks'] if t['id'] == audio))
                undo = await call(client, 'timeline', dict(project=change['project'], undo=True))
                redo = await call(client, 'timeline', dict(project=undo['project'], redo=str(root / 'edit')))
                self.assertEqual((undo['revision'], redo['revision']), (read['revision'], change['revision']))
                cut = dict(id='sequence.cutRange', params=dict(start_frame=15, end_frame=25))
                shorter = await call(client, 'timeline', dict(project=redo['project'], revision=redo['revision'],
                                     edits=json.dumps([cut]), out=str(root / 'cut')))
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
