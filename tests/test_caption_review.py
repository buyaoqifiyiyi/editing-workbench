import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from mcp import Client, StdioServerParameters


class CaptionReviewTest(unittest.IsolatedAsyncioTestCase):
    async def test_revise_repeated_text_and_preview_saved_project(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            media = root / 'base.mp4'
            subprocess.run([os.environ.get('OPENEDIT_FFMPEG') or 'ffmpeg', '-v', 'error', '-f', 'lavfi',
                            '-i', 'color=c=navy:s=640x360:r=25:d=2', '-pix_fmt', 'yuv420p', str(media)], check=True)
            plan = dict(schema_version=2, name='review', canvas=dict(width=640, height=360, fps=25),
                        clips=[dict(path=str(media), start=0, duration=2)],
                        captions=[dict(kind='subtitle', track='C1', start=0, duration=1, text='同一句'),
                                  dict(kind='graphic', start=1, duration=1, text='同一句')])
            (root / 'plan.json').write_text(json.dumps(plan), encoding='utf-8')
            subprocess.run([sys.executable, '-m', 'openedit_engine', 'build', '--plan', str(root / 'plan.json'),
                            '--out', str(root / 'build')], check=True, stdout=subprocess.DEVNULL)
            project = next((root / 'build').glob('*.fcproj'))
            original = hashlib.sha256(project.read_bytes()).digest()
            timeline = subprocess.check_output([sys.executable, '-m', 'openedit_engine', 'timeline',
                                                '--project', str(project)], encoding='utf8')
            cues = json.loads(timeline)['captions']
            self.assertEqual([(cue['kind'], cue['text'], cue['occurrence']) for cue in cues],
                             [('subtitle', '同一句', 1), ('graphic', '同一句', 2)])
            params = StdioServerParameters(command=sys.executable,
                                          env={k: os.environ[k] for k in ('LOCALAPPDATA', 'PATH', 'USERPROFILE',
                                               'SYSTEMROOT', 'TEMP', 'TMP') if k in os.environ},
                                          args=['-m', 'openedit_engine.mcp_server', '--no-release-check', '--state-dir', str(root / 'jobs')])
            async with Client(params) as client:
                args = dict(project=str(project), text='同一句', out=str(root / 'edit'))
                ambiguous = await client.call_tool('caption_review', args)
                self.assertTrue(ambiguous.is_error)
                self.assertIn('2 matches', ambiguous.content[0].text)
                self.assertFalse((root / 'edit').exists())
                for occurrence, kind in [(1, 'subtitle'), (2, 'graphic')]:
                    edit = dict(args, occurrence=occurrence, replacement='已校对', out=str(root / kind))
                    if kind == 'graphic':
                        edit['position'] = [120, 100]
                    else:
                        edit.update(start_frame=5, end_frame=20)
                    result = await client.call_tool('caption_review', edit)
                    self.assertFalse(result.is_error, result.content[0])
                    info = json.loads(result.content[0].text)
                    self.assertEqual(info['kind'], kind)
                    if kind == 'graphic':
                        self.assertEqual(info['position'], [120, 100])
                    else:
                        self.assertEqual((info['start'], info['end'], info['frame']), (0.2, 0.8, 12))
                        for field, value, interval in [('start_frame', 6, (0.24, 0.8)), ('end_frame', 15, (0.2, 0.6))]:
                            partial = await client.call_tool('caption_review', {'project': info['revised_project'],
                                'text': '已校对', 'out': str(root / field), field: value})
                            self.assertFalse(partial.is_error, partial.content[0])
                            retimed = json.loads(partial.content[0].text)
                            self.assertEqual((retimed['start'], retimed['end']), interval)
                    reopened = await client.call_tool('caption_review', dict(project=info['revised_project'],
                                                      text='已校对', out=str(root / f'check-{kind}')))
                    self.assertFalse(reopened.is_error, reopened.content[0])
                    self.assertEqual(reopened.content[1].data, result.content[1].data)
                    viewed = await client.call_tool('preview_frame', dict(project=info['revised_project'],
                                                    seconds=info['seconds'], out=str(root / f'frame-{kind}')))
                    self.assertFalse(viewed.is_error, viewed.content[0])
                    self.assertEqual(base64.b64decode(viewed.content[1].data), Path(info['preview']).read_bytes())
                for occurrence, params in [(1, {'end_frame': 0}), (2, {'start_frame': 10})]:
                    invalid = await client.call_tool('caption_review', dict(args, occurrence=occurrence, **params))
                    self.assertTrue(invalid.is_error)
                    self.assertFalse((root / 'edit').exists())
                self.assertEqual(hashlib.sha256(project.read_bytes()).digest(), original)
