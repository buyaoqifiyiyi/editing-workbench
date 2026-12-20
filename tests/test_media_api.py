"""Unit & mock-HTTP tests for standalone pluggable media-api (media_providers.py)."""
from __future__ import annotations

import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import media_providers
import runtime_core


def _make_sample_video(dst: Path, *, fps: int = 24, duration: float = 1.0):
    ffmpeg = runtime_core.tool('ffmpeg')
    subprocess.run(
        [
            ffmpeg, '-y', '-v', 'error',
            '-f', 'lavfi', '-i', f'testsrc=size=320x180:rate={fps}:duration={duration}',
            '-f', 'lavfi', '-i', f'sine=frequency=440:duration={duration}',
            '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac',
            '-shortest', str(dst),
        ],
        check=True,
    )


class _MockServer:
    def __init__(self, video_bytes: bytes):
        self.video_bytes = video_bytes
        self.cdn_auth: list[str | None] = []
        self.wuwu_auth: list[str | None] = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A002
                pass

            def _json(self, code: int, obj: dict):
                raw = json.dumps(obj).encode('utf-8')
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):  # noqa: N802
                n = int(self.headers.get('Content-Length') or '0')
                body = json.loads(self.rfile.read(n).decode('utf-8') or '{}')
                if self.path == '/v1/tasks':
                    self._json(200, {'id': 't_orbis', 'status': 'queued'})
                elif self.path == '/v1/videos':
                    self._json(200, {'id': 'v_wuwu', 'status': 'queued', 'model': body.get('model')})
                else:
                    self._json(404, {'error': 'nope'})

            def do_GET(self):  # noqa: N802
                if self.path == '/v1/tasks/t_orbis':
                    self._json(200, {'id': 't_orbis', 'status': 'completed', 'metadata': {'url': f'http://localhost:{self.server.server_port}/cdn/o.mp4'}})
                elif self.path == '/v1/videos/v_wuwu':
                    self._json(200, {'id': 'v_wuwu', 'status': 'completed', 'url': f'http://127.0.0.1:{self.server.server_port}/v1/videos/v_wuwu/content'})
                elif self.path == '/v1/videos/v_wuwu/content':
                    outer.wuwu_auth.append(self.headers.get('Authorization'))
                    self.send_response(200)
                    self.send_header('Content-Type', 'video/mp4')
                    self.send_header('Content-Length', str(len(outer.video_bytes)))
                    self.end_headers()
                    self.wfile.write(outer.video_bytes)
                elif self.path == '/cdn/o.mp4':
                    outer.cdn_auth.append(self.headers.get('Authorization'))
                    self.send_response(200)
                    self.send_header('Content-Type', 'video/mp4')
                    self.send_header('Content-Length', str(len(outer.video_bytes)))
                    self.end_headers()
                    self.wfile.write(outer.video_bytes)
                else:
                    self._json(404, {'error': 'nope'})

        self.httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.base_url = f'http://127.0.0.1:{self.httpd.server_port}'
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.httpd.shutdown()
        self.httpd.server_close()


class MediaApiTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix='openedit-media-api-')
        self.root = Path(self._tmp.name)
        self.engine_dir = self.root / 'engine'
        self.engine_dir.mkdir()
        self._prev_env = os.environ.get('OPENEDIT_ENGINE_DIR')
        os.environ['OPENEDIT_ENGINE_DIR'] = str(self.engine_dir)

    def tearDown(self):
        if self._prev_env is None:
            os.environ.pop('OPENEDIT_ENGINE_DIR', None)
        else:
            os.environ['OPENEDIT_ENGINE_DIR'] = self._prev_env
        self._tmp.cleanup()

    def test_zero_hardcoded_defaults_and_full_crud(self):
        self.assertEqual(media_providers.load_config(self.engine_dir)['providers'], {})
        masked = media_providers.mask_provider_config(engine_dir=self.engine_dir)
        self.assertEqual(masked['providers'], [])
        self.assertTrue(len(masked['templates']) >= 3)

        media_providers.update_providers_config({
            'providers': [
                {'id': 'wuwu', 'name': 'Wuwu', 'kind': 'wuwu', 'base_url': 'https://wuwu055.top', 'api_key': 'wwu_abc123456789'},
                {'id': 'orbis', 'name': 'Orbis', 'kind': 'orbis', 'base_url': 'https://api.orbiorbi.com', 'api_key': 'sk-xyz987654321'},
            ]
        }, self.engine_dir)
        listed = media_providers.mask_provider_config(engine_dir=self.engine_dir)
        self.assertEqual(len(listed['providers']), 2)
        self.assertNotIn('wwu_abc123456789', json.dumps(listed))
        media_providers.update_providers_config({'remove_ids': ['orbis', 'wuwu']}, self.engine_dir)
        self.assertEqual(media_providers.mask_provider_config(engine_dir=self.engine_dir)['providers'], [])

    def test_payload_rules_auth_isolation_and_privacy_guard(self):
        sample = self.root / 's.mp4'
        _make_sample_video(sample, fps=24, duration=1.0)
        with self.assertRaisesRegex(ValueError, '不会擅自上传'):
            media_providers.stage_reference_media(sample, project_dir=self.root, uploader_config={'mode': 'none'})

        with _MockServer(sample.read_bytes()) as srv:
            media_providers.update_providers_config({
                'providers': [
                    {'id': 'orbis', 'kind': 'orbis', 'base_url': srv.base_url, 'api_key': 'sk-o1', 'download_auth': 'same_origin'},
                    {'id': 'wuwu', 'kind': 'wuwu', 'base_url': srv.base_url, 'api_key': 'wwu_w1', 'download_auth': 'always'},
                ]
            }, self.engine_dir)
            mj = media_providers.normalize_orbis_model_detail({'data': {'model': {
                'configured_model_id': 'seedance-2.6', 'model_key': 'seedance/2.6', 'name': 'SD26', 'modality': 'video',
                'offerings': [{'offering_key': 'zc/sd26', 'invocation_id': 'seedance-2.6', 'access': [{'protocols': ['openai-video']}],
                               'spec': {'items': [{'key': 'duration', 'field': 'duration_sec', 'type': 'range', 'min': 4, 'max': 30, 'default': 4},
                                                  {'key': 'reference_images', 'field': 'reference_images', 'type': 'max', 'max': 30}]}}],
            }}})
            media_providers.save_cached_catalog('orbis', {'provider_id': 'orbis', 'synced_at': 'now', 'models': [mj]}, self.engine_dir)
            wcat = media_providers.normalize_wuwu_catalog({'data': [{
                'id': 'wan4-prime', 'display_name': 'Wan 4', 'capability': 'video',
                'operations': ['text_to_video', 'image_to_video'],
                'durations': {'min': 4, 'max': 45, 'default': 5}, 'ratios': ['16:9'], 'resolutions': ['720p'],
                'max_reference_images': 10, 'frame_mode': 'first_last',
                'price': {'currency': 'credits', 'unit_credits': 60, 'billing_mode': 'fixed_request'}, 'available': True,
            }]})
            media_providers.save_cached_catalog('wuwu', wcat, self.engine_dir)

            p_w, _, o_w = media_providers.resolve_model_offering('wuwu', 'wan4-prime', engine_dir=self.engine_dir)
            with self.assertRaisesRegex(ValueError, '不可与首尾帧'):
                media_providers.build_provider_payload(o_w, prompt='x', ref_images=['https://ex.com/a.png'], first_frame='https://ex.com/f.png')

            r_w = media_providers.execute_generation(p_w, o_w, kind='video', prompt='test', out_dir=self.root / 'out_w', poll_intervals=(0.05,))
            self.assertTrue(Path(r_w['primary_path']).is_file())
            self.assertEqual(srv.wuwu_auth, ['Bearer wwu_w1'])

            p_o, _, o_o = media_providers.resolve_model_offering('orbis', 'seedance-2.6', engine_dir=self.engine_dir)
            r_o = media_providers.execute_generation(p_o, o_o, kind='video', prompt='test', out_dir=self.root / 'out_o', poll_intervals=(0.05,))
            self.assertTrue(Path(r_o['primary_path']).is_file())
            self.assertEqual(srv.cdn_auth, [None])


if __name__ == '__main__':
    unittest.main()
