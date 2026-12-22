"""Exercise the public production workflow without calling paid services."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from openedit_engine import api
from openedit_engine.runtime.scripts import canvas_store as canvas
import runtime_core as core


class ProductionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.project = canvas.create_project('回归', project_id='film', engine_dir=self.root)['project']
        self.path = Path(self.project['dir']) / 'canvas.json'
        self.plan = self.root / 'edit-plan.json'

    def board(self, shots, episode='E1', **extra):
        path = self.root / 'shots.json'
        path.write_text(json.dumps(dict(shots=shots, episode=episode, **extra)), encoding='utf-8')
        return canvas.import_storyboard('film', path, engine_dir=self.root)

    def take(self, name, filename, approved=None):
        path = self.root / filename
        path.write_bytes(filename.encode())
        return canvas.upsert_node('film', name, kind='video', file_path=str(path),
                                  approved=approved, engine_dir=self.root)

    def edit(self, **fields):
        return canvas.update_node('film', 'S1', engine_dir=self.root, **fields)

    def test_patch_episode_and_repeatable_arguments(self):
        self.board([{'id': 'S1', 'duration': 2, 'audio_bridge': 'room'}], budget={'credits': 5})
        before = self.board([{'id': 'S1', 'script': '改台词'}])
        shot = canvas.load_canvas('film', engine_dir=self.root)['canvas']['nodes'][0]['shot']
        self.assertEqual((shot['audio_bridge'], shot['duration_sec']), ('room', 2))
        latest = self.board([{'id': 'ep2-s1', 'duration': 1}], episode='E2', budget={'credits': 1})
        canvas.restore('film', before['revision'], expected_revision=latest['revision'], engine_dir=self.root)
        self.assertEqual(canvas.production_progress('film', engine_dir=self.root)['budget'], {'CREDITS': 1})
        for operation in ('canvas', 'media-api'):
            params = dict(subcommand='generate', provider='p', model='m', kind='video', prompt='test',
                          ref_image=['a', 'b'], ref_video=['c', 'd'], ref_audio=['e', 'f'])
            if operation == 'canvas':
                params.update(project='film', id='S1', ref_node=['x', 'y'], connect_from=['x', 'y'])
            else:
                params.update(out_dir=str(self.root))
            args = api.arguments_from_params(operation, params)
            for key in params:
                if isinstance(params[key], list):
                    self.assertEqual(args.count('--' + key.replace('_', '-')), 2)

    def test_panel_generation_with_cross_episode_reference_and_stale_quote(self):
        self.board([{'id': 'S1', 'duration': 2}])
        self.take('S1', 'one.mp4', True)
        rev = self.board([{'id': 'S2', 'duration': 2, 'script': '湖面的小舟'}], episode='E2',
                         budget={'credits': 9}, canvas={'width': 640, 'height': 360, 'fps': 30})['revision']
        request = dict(project='film', id='S2', provider='mock', model='demo', refs=['S1'], expected_revision=rev)
        media = canvas.media_providers
        provider = {'id': 'mock', 'base_url': 'https://example.test', 'api_key': 'test'}
        offering = {'offering_key': 'test', 'invocation_id': 'demo', 'protocol': 'wuwu-videos',
                    'max_ref_videos': 2, 'capabilities': ['reference-to-video'],
                    'durations': {'min': 1, 'max': 10, 'default': 2}, 'duration_field': 'duration',
                    'pricing': {'base': 2, 'currency': 'credits', 'mode': 'per_second'}}
        self.enterContext(patch.object(media, 'resolve_model_offering', return_value=(provider, {'id': 'demo'}, offering)))
        stage = self.enterContext(patch.object(media, 'stage_reference_media', return_value={'url': 'https://example.test/ref.mp4'}))
        submit = self.enterContext(patch.object(media, '_http_json', return_value={
            'status': 'completed', 'url': 'https://example.test/result.mp4?token=test'}))
        def download(url, dest, **kwargs):
            dest.write_bytes(b'video')
        self.enterContext(patch.object(media, '_http_download', side_effect=download))
        import media_prep
        normalize = self.enterContext(patch.object(media_prep, 'normalize_media', side_effect=lambda src, dst, **kw: shutil.copyfile(src, dst)))
        def panel(action, **fields):
            return canvas.panel_action(dict(request, action=action, **fields), engine_dir=self.root)
        quote = panel('quote')
        self.assertIn('湖面的小舟', quote['prompt'])
        self.assertEqual(quote['quote']['amount'], 8)
        self.assertFalse(quote['blockers'])
        with self.assertRaisesRegex(ValueError, 'quote'):
            panel('generate', ticket='stale')
        stage.assert_not_called()
        submit.assert_not_called()
        request['expected_revision'] = panel('generate', ticket=quote['ticket'])['revision']
        self.assertEqual(normalize.call_args.kwargs['fps'], 30)
        self.assertNotIn('token=test', self.path.read_text(encoding='utf-8'))
        quote = panel('quote')
        with self.assertRaisesRegex(ValueError, 'budget'):
            panel('generate', ticket=quote['ticket'], new_take='paid-second')
        stage.assert_called_once()
        submit.assert_called_once()
        self.assertEqual(canvas.production_progress('film', engine_dir=self.root, episode='E2')['pending'][0]['action'], 'review')

    def test_sound_version_and_subtitle_revisions(self):
        self.board([{'id': 'S1', 'duration': 2, 'subtitle': 'One', 'voice_node': 'voice'}])
        self.take('S1', 'one.mp4', True)
        self.assertEqual(canvas.production_progress('film', engine_dir=self.root)['pending'][0]['action'], 'review_audio')
        for name in ('a.wav', 'b.wav'):
            media = self.root / name
            media.write_bytes(name.encode())
            result = canvas.upsert_node('film', 'voice', kind='asset', file_path=str(media), approved=True, engine_dir=self.root)
            if name == 'a.wav':
                first = result['revision']
        self.assertEqual(canvas.production_progress('film', since=first, engine_dir=self.root)['changed'], ['S1'])
        with patch.object(core, 'probe', return_value={'kind': 'video', 'duration': 3, 'has_audio': True}):
            canvas.export_edit_plan('film', self.plan, engine_dir=self.root)
        plan = json.loads(self.plan.read_text(encoding='utf-8'))
        self.assertEqual(plan['captions'][0]['text'], 'One')
        self.assertEqual(plan['audio'][0]['track'], 'voice')
        self.assertEqual(Path(plan['audio'][0]['path']).name, 'b.wav')

    def test_review_maps_cut_boundary_without_changing_approvals(self):
        self.board([{'id': 'S1', 'duration': 1}, {'id': 'S2', 'duration': 1}])
        self.take('S1', 'one.mp4', True)
        self.take('S2', 'two.mp4', True)
        rev = self.take('S2', 'unused.mp4')['revision']
        path = self.root / 'draft.mp4'
        path.write_bytes(b'review')
        report = dict(project='film', revision=rev, episode='E1', draft=True,
                      export={'path': str(path), 'sha256': 'test'}, ranges=[
                          dict(id='S1', start=0, end=24, source_in=0),
                          dict(id='S2', start=24, end=48, source_in=0.25)])
        canvas._publish_review(report, 24, engine_dir=self.root)
        def load():
            return canvas.load_canvas('film', engine_dir=self.root)['canvas']
        review = load()['review']
        self.assertEqual(load()['revision'], rev)
        self.assertEqual(canvas.resolve_authorized_media_path('film', str(path), engine_dir=self.root), path)
        body = dict(action='feedback', project='film', review_id=review['id'], expected_revision=rev,
                    comment='切得太早', time_sec=1.0)
        result = canvas.panel_action(body, engine_dir=self.root)
        self.assertEqual(result['id'], 'S2')
        self.assertEqual(result['comment']['time_sec'], 0.25)
        self.assertEqual(result['comment']['take'], 0)
        self.assertEqual(load()['nodes'][1]['active_take'], 1)
        self.assertEqual(load()['nodes'][1]['approved_take'], 0)
        self.assertEqual(canvas.production_progress('film', engine_dir=self.root)['comments']['S2'][0]['timeline_sec'], 1)
        report['revision'] = result['revision']
        canvas._publish_review(report, 24, engine_dir=self.root)
        with self.assertRaisesRegex(ValueError, '审片版本'):
            canvas.panel_action(body, engine_dir=self.root)
        path.unlink()
        self.assertIsNone(load()['review'])
        self.assertEqual(len(load()['nodes'][1]['comments']), 1)

    def test_cut_identity_and_review_mapping(self):
        plan = {'canvas': {'fps': 24}, 'clips': [
            {'path': 'a', 'start': 0, 'duration': 1, 'source_in': 0.5},
            {'path': 'b', 'start': 1, 'duration': 2, 'source_in': 0.25}]}
        def ranges(key):
            return canvas._cut_ranges(plan, {'shots': ['one', 'two']}, {'a': key, 'b': 'same'})
        old, new = ranges('old'), ranges('new')
        self.assertNotEqual(old[0]['key'], new[0]['key'])
        self.assertEqual(old[1], new[1])
        actions = canvas._review_actions({'triage': {'trim': [{'time_s': 1}, {'kind': 'tail_freeze'}],
                                                    'post_fix': [{'kind': 'loudness'}]}}, new, 24)
        self.assertEqual((actions[0]['shot'], actions[0]['source_sec']), ('two', 0.25))
        self.assertEqual(actions[1]['timeline_frame'], 71)
        self.assertEqual(actions[2]['scope'], 'sequence')

    def test_approval_revision_lock_comments_and_restore(self):
        self.board([{'id': 'S1', 'duration': 2, 'script': '开场'}])
        first = self.take('S1', 'one.mp4', True)['revision']
        second = self.take('S1', 'two.mp4')
        self.assertEqual(second['node']['approved_take'], 0)
        self.assertEqual(second['node']['active_take'], 1)
        self.assertFalse(canvas.production_progress('film', since=first, engine_dir=self.root)['changed'])
        with self.assertRaisesRegex(ValueError, 'revision'):
            self.edit(approved=True, expected_revision=first)
        locked = self.edit(locked=True, comment='第十二帧', time_sec=0.5)
        self.assertEqual(locked['node']['comments'][0]['take'], 1)
        with self.assertRaisesRegex(ValueError, 'Locked'):
            self.take('S1', 'three.mp4')
        with self.assertRaisesRegex(ValueError, 'Unlock'):
            self.edit(approved=False)
        self.edit(locked=False)
        revision = self.edit(approved=True)['revision']
        self.assertEqual(canvas.production_progress('film', since=first, engine_dir=self.root)['changed'], ['S1'])
        restored = canvas.restore('film', first, expected_revision=revision, engine_dir=self.root)
        self.assertGreater(restored['revision'], revision)
        self.assertIn(revision, canvas.history('film', engine_dir=self.root)['revisions'])
        self.assertEqual(len(self.edit(approved=False)['node']['takes']), 1)
        with self.assertRaisesRegex(ValueError, 'No approved'):
            canvas.export_edit_plan('film', self.plan, engine_dir=self.root)

    def test_multi_writer_and_corrupt_canvas(self):
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = [pool.submit(canvas.upsert_node, 'film', f'n{i}', engine_dir=self.root) for i in range(6)]
            self.assertEqual(len({f.result()['revision'] for f in futures}), 6)
        self.assertEqual(len(json.loads(self.path.read_text(encoding='utf-8'))['nodes']), 6)
        self.path.write_text('{bad', encoding='utf-8')
        with self.assertRaises(ValueError):
            self.take('S1', 'one.mp4')
        self.assertEqual(self.path.read_text(encoding='utf-8'), '{bad')
        self.assertIn('error', canvas.list_projects(self.root)['projects'][0])
        history = canvas.history('film', engine_dir=self.root)
        latest = history['last_saved_revision']
        with self.assertRaisesRegex(ValueError, 'revision'):
            canvas.restore('film', history['revisions'][0], expected_revision=latest - 1, engine_dir=self.root)
        result = canvas.restore('film', history['revisions'][0], expected_revision=latest, engine_dir=self.root)
        self.assertEqual(Path(result['damaged_backup']).read_text(encoding='utf-8'), '{bad')
        self.assertEqual(canvas.load_canvas('film', engine_dir=self.root)['canvas']['revision'], latest + 1)

    def test_merge_episodes_and_export_validated_plan(self):
        self.board([{'id': 'S2', 'duration': 1.5, 'order': 2},
                    {'id': 'S1', 'duration': 1, 'source_in': 0.25, 'order': 1}])
        self.board([{'id': 'S3', 'duration': 3}], episode='E2')
        self.take('S2', 'two.mp4', True)
        self.take('S1', 'one.mp4', True)
        self.take('S1', 'unused.mp4')
        with self.assertRaisesRegex(ValueError, 'unique'):
            self.board([{'id': 'S1'}], episode='E2')
        with self.assertRaisesRegex(ValueError, 'pending'):
            canvas.produce('film', self.root / 'delivery', engine_dir=self.root)
        with patch.object(core, 'probe', return_value={'kind': 'video', 'duration': 2, 'has_audio': True}):
            receipt = canvas.export_edit_plan('film', self.plan, episode='E1', engine_dir=self.root)
            plan, _, _ = core.validate_plan(self.plan)
        self.assertEqual(receipt['shots'], ['S1', 'S2'])
        self.assertEqual([Path(c['path']).name for c in plan['clips']], ['one.mp4', 'two.mp4'])
        self.assertEqual(plan['clips'][1]['start'], 1)
        self.assertEqual(plan['clips'][0]['source_in'], 0.25)
        (self.root / 'one.mp4').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'changed'):
            canvas.export_edit_plan('film', self.plan, engine_dir=self.root)

    def test_recover_after_download_failure_and_apply_project_budget(self):
        self.board([{'id': 'S1', 'duration': 2}], budget={'credits': 4})
        media = canvas.media_providers
        provider = {'id': 'mock', 'base_url': 'https://provider.example', 'api_key': 'not-a-real-key'}
        offering = {'offering_key': 'test', 'invocation_id': 'demo', 'protocol': 'wuwu-videos',
                    'durations': {'min': 1, 'max': 10, 'default': 2}, 'duration_field': 'duration',
                    'pricing': {'base': 2, 'currency': 'credits', 'mode': 'per_second'}}
        media.save_config({'providers': {'mock': provider}}, self.root)
        self.enterContext(patch.object(media, 'resolve_model_offering', return_value=(provider, {'id': 'demo'}, offering)))
        submit = self.enterContext(patch.object(media, '_http_json', return_value={
            'id': 'task', 'status': 'completed', 'url': 'https://provider.example/clip.mp4'}))
        def generate(prompt):
            return canvas.generate_to_canvas('film', 'S1', provider_id='mock', model_id='demo',
                                             prompt=prompt, duration=2, engine_dir=self.root)
        with patch.object(media, '_http_download', side_effect=TimeoutError):
            with self.assertRaises((RuntimeError, TimeoutError)):
                generate('A single camera move')
        jobs = canvas.load_canvas('film', engine_dir=self.root)['canvas']['jobs']
        def download(url, dest, **kwargs):
            dest.write_bytes(b'video')
        with patch.object(media, '_http_download', side_effect=download):
            for _ in range(2):
                result = canvas.resume_to_canvas('film', jobs[0]['id'], auto_cfr=False, engine_dir=self.root)
            self.assertEqual(len(result['node']['takes']), 1)
            with self.assertRaisesRegex(ValueError, 'budget'):
                generate('A different camera move')
        self.assertEqual([call.kwargs.get('method', 'GET') for call in submit.call_args_list], ['POST', 'GET'])
        self.assertEqual(canvas.production_progress('film', engine_dir=self.root)['estimated_project_cost'], {'credits': 4})

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'requires FFmpeg')
    def test_real_cli_paper_edit_to_validate(self):
        def run(operation, **params):
            command = api.command_for(operation, api.arguments_from_params(operation, params))
            proc = subprocess.run(command, capture_output=True, timeout=30)
            self.assertEqual(proc.returncode, 0, (proc.stderr + proc.stdout)[-900:])
            return json.loads(proc.stdout)
        media = self.root / 'test.mp4'
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=blue:s=320x180:r=24:d=1',
                        '-c:v', 'mpeg4', str(media)], check=True, timeout=15)
        paper = self.root / 'paper.json'
        paper.write_text(json.dumps({'schema': 'openedit.paper_edit.v1', 'timeline_beats': [
            {'id': 'S1', 'duration_sec': 0.75, 'audio_bridge': 'rain'}]}), encoding='utf-8')
        base = dict(project='film', engine_dir=str(self.root))
        run('canvas', subcommand='import-shots', shots=str(paper), **base)
        run('canvas', subcommand='upsert', id='S1', kind='video', file=str(media), approved=True, **base)
        run('canvas', subcommand='export-plan', out=str(self.plan), **base)
        self.assertEqual(run('validate', plan=str(self.plan))['status'], 'valid')
