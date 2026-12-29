"""Mock-HTTP & canvas integration tests for UpUp (UP8) Open API v1 provider."""
from __future__ import annotations

import http.server
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from urllib.parse import urlparse

ROOT_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT_DIR / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
SRC_DIR = ROOT_DIR / 'src'
for _p in (str(SRC_DIR), str(SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from openedit_engine import api
import canvas_store
import media_providers
import up8_provider


_PNG_1X1 = (
    b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
    b'\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc```\x00\x00'
    b'\x00\x04\x00\x01\xf6\x178U\x00\x00\x00\x00IEND\xaeB`\x82'
)


class _Up8MockServers:
    """Two-origin mock: API server (Bearer required) + separate CDN server (Bearer forbidden)."""

    def __init__(self):
        self.models_payload = {
            'data': [
                {
                    'id': 'mdl_img_2',
                    'displayName': 'Image 2',
                    'kind': 'IMAGE',
                    'available': True,
                    'billing': {'unit': 'REQUEST', 'points': 2, 'priceVersion': '2026-12'},
                    'constraints': {
                        'resolution': ['1K', '2K'],
                        'aspectRatio': ['1:1', '16:9'],
                        'quality': ['standard', 'high'],
                        'count': [1, 2],
                    },
                },
                {
                    'id': 'mdl_vid_25',
                    'displayName': '视频生成 2.5',
                    'kind': 'VIDEO',
                    'available': True,
                    'billing': {'unit': 'SECOND', 'points': 3, 'priceVersion': '2026-12'},
                    'constraints': {
                        'aspectRatio': ['16:9', '9:16'],
                        'durationSeconds': [5, 10],
                        'resolution': ['720p', '1080p'],
                    },
                },
                {
                    'id': 'mdl_unpriced',
                    'displayName': 'Unpriced Img',
                    'kind': 'IMAGE',
                    'available': True,
                    'billing': {},
                    'constraints': {},
                },
                {
                    'id': 'mdl_offline',
                    'displayName': 'Offline',
                    'kind': 'IMAGE',
                    'available': False,
                    'billing': {'unit': 'REQUEST', 'points': 1},
                },
                {
                    'id': 'mdl_audio_1',
                    'displayName': 'Audio',
                    'kind': 'AUDIO',
                    'available': True,
                    'billing': {'unit': 'SECOND', 'points': 1},
                },
                {
                    'id': 'mdl_text_1',
                    'displayName': 'Text',
                    'kind': 'TEXT',
                    'available': True,
                    'billing': {'unit': 'REQUEST', 'points': 1},
                },
            ]
        }
        self.account_status = 200
        self.account_payload = {
            'balancePoints': 420,
            'balanceCny': 42.0,
            'pointsPerCny': 10,
            'currency': 'CNY',
        }
        self.estimate_points = 10
        self.submit_429_once = False
        self.submit_4xx: tuple[int, str, str] | None = None
        self.poll_sequence: list[dict] = []
        self.expire_first_cdn = False
        self.refresh_410 = False

        self.uploaded_bodies: list[bytes] = []
        self.upload_auths: list[str | None] = []
        self.estimate_bodies: list[dict] = []
        self.submit_bodies: list[dict] = []
        self.submit_idem_keys: list[str | None] = []
        self.poll_count = 0
        self.refresh_auths: list[str | None] = []
        self.cdn_auths: list[str | None] = []
        self.cdn_paths: list[str] = []

        outer = self

        class CdnHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A002
                pass

            def do_GET(self):  # noqa: N802
                outer.cdn_auths.append(self.headers.get('Authorization'))
                outer.cdn_paths.append(self.path)
                if self.path.startswith('/expired'):
                    self.send_response(403)
                    self.end_headers()
                    return
                data = _PNG_1X1 if 'img' in self.path else b'\x00\x00\x00\x18ftypmp42'
                ctype = 'image/png' if 'img' in self.path else 'video/mp4'
                self.send_response(200)
                self.send_header('Content-Type', ctype)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        class ApiHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A002
                pass

            def _json(self, code: int, obj: dict, extra_headers: dict | None = None):
                raw = json.dumps(obj).encode('utf-8')
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.send_header('X-Request-Id', 'req_mock_01')
                for k, v in (extra_headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(raw)

            def _check_auth(self) -> bool:
                auth = self.headers.get('Authorization') or ''
                if not auth.startswith('Bearer upwow_sk_test_'):
                    self._json(401, {'error': {'code': 'AUTH_INVALID', 'message': 'invalid api key', 'requestId': 'req_401'}})
                    return False
                return True

            def do_GET(self):  # noqa: N802
                if not self._check_auth():
                    return
                parsed = urlparse(self.path)
                if parsed.path == '/v1/models':
                    self._json(200, outer.models_payload)
                elif parsed.path == '/v1/account':
                    if outer.account_status != 200:
                        self._json(outer.account_status, {'error': {'code': 'FORBIDDEN', 'message': 'no account scope', 'requestId': 'req_acc'}})
                    else:
                        self._json(200, outer.account_payload)
                elif parsed.path.startswith('/v1/generations/'):
                    outer.poll_count += 1
                    if outer.poll_sequence:
                        idx = min(outer.poll_count - 1, len(outer.poll_sequence) - 1)
                        self._json(200, outer.poll_sequence[idx])
                    else:
                        first_url = (
                            f'{outer.cdn_url}/expired/out1?sig=secret_old'
                            if outer.expire_first_cdn
                            else f'{outer.cdn_url}/img1?sig=secret_sig_1'
                        )
                        self._json(200, {
                            'id': 'gen_mock_1',
                            'status': 'succeeded',
                            'progress': 100,
                            'outputs': [
                                {
                                    'type': 'file',
                                    'fileId': 'file_out_001',
                                    'url': first_url,
                                    'contentType': 'image/png',
                                },
                                {
                                    'type': 'file',
                                    'fileId': 'file_out_002',
                                    'url': f'{outer.cdn_url}/img2?sig=secret_sig_2',
                                    'contentType': 'image/webp',
                                },
                            ],
                            'outputsExpired': False,
                            'error': None,
                        })
                elif parsed.path.startswith('/v1/files/') and parsed.path.endswith('/content'):
                    outer.refresh_auths.append(self.headers.get('Authorization'))
                    if outer.refresh_410:
                        self._json(410, {'error': {'code': 'FILE_EXPIRED', 'message': 'expired after 24h', 'requestId': 'req_410'}})
                        return
                    self.send_response(302)
                    self.send_header('Location', f'{outer.cdn_url}/refreshed_img?sig=fresh_token')
                    self.end_headers()
                else:
                    self._json(404, {'error': {'code': 'NOT_FOUND', 'message': 'not found'}})

            def do_POST(self):  # noqa: N802
                if not self._check_auth():
                    return
                n = int(self.headers.get('Content-Length') or '0')
                raw = self.rfile.read(n)
                if self.path == '/v1/files':
                    outer.upload_auths.append(self.headers.get('Authorization'))
                    outer.uploaded_bodies.append(raw)
                    fid = f'file_up_{len(outer.uploaded_bodies):03d}'
                    self._json(201, {'fileId': fid, 'contentType': 'image/png', 'size': len(raw)})
                    return
                body = json.loads(raw.decode('utf-8') or '{}')
                if self.path == '/v1/generations/estimate':
                    outer.estimate_bodies.append(body)
                    self._json(200, {
                        'points': outer.estimate_points,
                        'unit': 'REQUEST',
                        'priceVersion': '2026-12',
                        'breakdown': {'base': outer.estimate_points},
                    })
                    return
                if self.path == '/v1/generations':
                    outer.submit_idem_keys.append(self.headers.get('Idempotency-Key'))
                    outer.submit_bodies.append(body)
                    if outer.submit_429_once:
                        outer.submit_429_once = False
                        self._json(429, {'error': {'code': 'RATE_LIMITED', 'message': 'slow down', 'requestId': 'req_429'}},
                                   extra_headers={'Retry-After': '0'})
                        return
                    if outer.submit_4xx is not None:
                        code, err_code, msg = outer.submit_4xx
                        self._json(code, {'error': {'code': err_code, 'message': msg, 'requestId': 'req_4xx'}})
                        return
                    self._json(202, {
                        'id': 'gen_mock_1',
                        'status': 'queued',
                        'kind': body.get('kind', 'IMAGE'),
                        'billing': {'unit': 'REQUEST', 'points': outer.estimate_points, 'estimated': True},
                    })
                    return
                self._json(404, {'error': {'code': 'NOT_FOUND', 'message': 'not found'}})

        self.cdn_httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), CdnHandler)
        self.api_httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), ApiHandler)
        self.cdn_url = f'http://127.0.0.1:{self.cdn_httpd.server_port}'
        self.api_url = f'http://127.0.0.1:{self.api_httpd.server_port}'
        self._threads = [
            threading.Thread(target=self.cdn_httpd.serve_forever, daemon=True),
            threading.Thread(target=self.api_httpd.serve_forever, daemon=True),
        ]

    def __enter__(self):
        for t in self._threads:
            t.start()
        return self

    def __exit__(self, *args):
        for srv in (self.api_httpd, self.cdn_httpd):
            srv.shutdown()
            srv.server_close()


class Up8ProviderTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix='openedit-up8-')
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

    def _add_and_sync(self, api_url: str, *, key: str = 'upwow_sk_test_valid_12345', suffix: str = '/v1'):
        media_providers.update_providers_config({
            'providers': [{
                'id': 'up8',
                'name': 'UpUp（UP8）',
                'kind': 'up8',
                'base_url': f'{api_url}{suffix}',
                'api_key': key,
            }]
        }, self.engine_dir)
        return media_providers.sync_provider_catalog('up8', engine_dir=self.engine_dir)

    def test_template_schema_masking_and_cache_isolation(self):
        # Defaults remain empty; template includes up8; API schema exposes up8 & up8-generations.
        self.assertEqual(media_providers.load_config(self.engine_dir)['providers'], {})
        masked = media_providers.mask_provider_config(engine_dir=self.engine_dir)
        up8_tpl = next((t for t in masked['templates'] if t.get('id') == 'up8'), None)
        self.assertIsNotNone(up8_tpl)
        self.assertEqual(up8_tpl['kind'], 'up8')
        self.assertEqual(up8_tpl['protocol'], 'up8-generations')
        self.assertEqual(up8_tpl['download_auth'], 'never')

        add_schema = api.OPERATION_SCHEMAS['media-api']['subcommands']['add']
        self.assertIn('up8', add_schema['kind']['choices'])
        self.assertIn('up8-generations', add_schema['protocol']['choices'])

        # Missing API key cannot sync or pass connectivity test anonymously.
        media_providers.update_providers_config({
            'providers': [{'id': 'up8', 'kind': 'up8', 'base_url': 'https://api.up8.me/v1'}]
        }, self.engine_dir)
        saved = media_providers.load_config(self.engine_dir)['providers']['up8']
        self.assertEqual(saved['base_url'], 'https://api.up8.me')
        self.assertEqual(saved['protocol'], 'up8-generations')
        self.assertEqual(saved['download_auth'], 'never')
        sync_no_key = media_providers.sync_provider_catalog('up8', engine_dir=self.engine_dir)
        self.assertEqual(sync_no_key['results']['up8']['status'], 'failed')
        test_no_key = media_providers.test_provider_connection('up8', engine_dir=self.engine_dir)
        self.assertEqual(test_no_key['status'], 'failed')
        self.assertFalse(test_no_key['auth_ok'])

        with _Up8MockServers() as srv:
            sync_res = self._add_and_sync(srv.api_url, key='upwow_sk_test_secret_9876')
            self.assertEqual(sync_res['results']['up8']['status'], 'ok')
            self.assertEqual(sync_res['results']['up8']['model_count'], 3)
            masked_after = media_providers.mask_provider_config(engine_dir=self.engine_dir)
            self.assertNotIn('upwow_sk_test_secret_9876', json.dumps(masked_after))
            prov_out = masked_after['providers'][0]
            ids = [m['id'] for m in prov_out['models']]
            self.assertEqual(ids, ['mdl_img_2', 'mdl_vid_25', 'mdl_unpriced'])
            unpriced = next(m for m in prov_out['models'] if m['id'] == 'mdl_unpriced')
            self.assertIsNone(unpriced['offerings'][0]['pricing']['base'])
            self.assertEqual(unpriced['offerings'][0]['pricing']['mode'], 'unknown')

            # Changing API key invalidates private cached catalog instead of reusing stale models.
            media_providers.update_providers_config({
                'providers': [{'id': 'up8', 'api_key': 'upwow_sk_test_other_0000'}]
            }, self.engine_dir)
            after_key_change = media_providers.mask_provider_config(engine_dir=self.engine_dir)
            self.assertEqual(after_key_change['providers'][0]['models'], [])
            self.assertIsNone(after_key_change['providers'][0]['catalog_synced_at'])

    def test_connectivity_distinguishes_auth_and_account_balance(self):
        with _Up8MockServers() as srv:
            self._add_and_sync(srv.api_url)
            ok = media_providers.test_provider_connection('up8', engine_dir=self.engine_dir)
            self.assertEqual(ok['status'], 'ok')
            self.assertTrue(ok['auth_ok'])
            self.assertTrue(ok['account_ok'])
            self.assertEqual(ok['balance_points'], 420)

            srv.account_status = 403
            partial = media_providers.test_provider_connection('up8', engine_dir=self.engine_dir)
            self.assertEqual(partial['status'], 'ok')
            self.assertTrue(partial['auth_ok'])
            self.assertFalse(partial['account_ok'])

    def test_payload_constraints_dry_run_and_offline_guarantees(self):
        local_ref = self.root / 'hero.png'
        local_ref.write_bytes(_PNG_1X1)
        with _Up8MockServers() as srv:
            self._add_and_sync(srv.api_url)
            _, _, img_off = media_providers.resolve_model_offering('up8', 'mdl_img_2', engine_dir=self.engine_dir)
            _, _, vid_off = media_providers.resolve_model_offering('up8', 'mdl_vid_25', engine_dir=self.engine_dir)

            # Long prompt > 8000 chars is allowed for UpUp (no platform limit).
            long_prompt = 'cinematic portrait ' * 500
            pre_img = media_providers.generation_preflight(
                img_off, kind='image', prompt=long_prompt,
                params={'aspect_ratio': '16:9', 'resolution': '2K', 'quality': 'high', 'n': 2},
                ref_images=[str(local_ref), 'file_existing_123'],
                dry_run=True,
            )
            self.assertEqual(pre_img['endpoint'], '/v1/generations')
            self.assertEqual(pre_img['payload_preview']['kind'], 'IMAGE')
            self.assertEqual(pre_img['payload_preview']['parameters'], {
                'aspectRatio': '16:9', 'resolution': '2K', 'quality': 'high', 'count': 2,
            })
            self.assertEqual(pre_img['payload_preview']['references'], [
                {'fileId': '<pending-upload:hero.png>'}, {'fileId': 'file_existing_123'},
            ])
            self.assertEqual(pre_img['cost_estimate']['amount'], 4.0)
            self.assertEqual(pre_img['cost_estimate']['source'], 'local_catalog')
            # Dry-run made zero upload/estimate/submit requests.
            self.assertEqual(srv.uploaded_bodies, [])
            self.assertEqual(srv.estimate_bodies, [])
            self.assertEqual(srv.submit_bodies, [])

            # Video payload & constraints.
            pre_vid = media_providers.generation_preflight(
                vid_off, kind='video', prompt='Slow dolly in on neon street',
                params={'duration': 10, 'aspect_ratio': '16:9', 'resolution': '1080p'},
                dry_run=True,
            )
            self.assertEqual(pre_vid['payload_preview']['parameters'], {
                'aspectRatio': '16:9', 'resolution': '1080p', 'durationSeconds': 10,
            })
            self.assertEqual(pre_vid['cost_estimate']['amount'], 30.0)

            # Reject unsupported semantics, bad kind, bad constraints, external URLs, raw paths on real build.
            with self.assertRaisesRegex(ValueError, 'MODEL_KIND_MISMATCH|不一致'):
                media_providers.build_provider_payload(img_off, prompt='x', kind='video')
            with self.assertRaisesRegex(ValueError, '首尾帧'):
                media_providers.build_provider_payload(vid_off, prompt='x', kind='video', first_frame='file_abc123')
            with self.assertRaisesRegex(ValueError, '风格参考'):
                media_providers.build_provider_payload(img_off, prompt='x', kind='image', style_images=['file_abc123'])
            with self.assertRaisesRegex(ValueError, '外部 URL'):
                media_providers.build_provider_payload(img_off, prompt='x', kind='image', ref_images=['https://example.com/a.png'])
            with self.assertRaisesRegex(ValueError, 'fileId'):
                media_providers.build_provider_payload(img_off, prompt='x', kind='image', ref_images=[str(local_ref)])
            with self.assertRaisesRegex(ValueError, 'durationSeconds'):
                media_providers.build_provider_payload(vid_off, prompt='x', kind='video', params={'duration': 7})
            with self.assertRaisesRegex(ValueError, '50'):
                media_providers.build_provider_payload(
                    img_off, prompt='x', kind='image',
                    ref_images=[f'file_ref_{i:03d}' for i in range(51)],
                )

    def test_live_estimate_budget_gate_and_idempotency_validation(self):
        local_ref = self.root / 'ref.png'
        local_ref.write_bytes(_PNG_1X1)
        with _Up8MockServers() as srv:
            self._add_and_sync(srv.api_url)
            prov, _, vid_off = media_providers.resolve_model_offering('up8', 'mdl_vid_25', engine_dir=self.engine_dir)

            # Short or too-long explicit Idempotency-Key must be rejected without truncation.
            with self.assertRaisesRegex(ValueError, '8..128'):
                media_providers.execute_generation(
                    prov, vid_off, kind='video', prompt='Wide shot over harbor',
                    out_dir=self.root / 'out', params={'duration': 5},
                    idempotency_key='short', engine_dir=self.engine_dir,
                )
            with self.assertRaisesRegex(ValueError, '8..128'):
                media_providers.execute_generation(
                    prov, vid_off, kind='video', prompt='Wide shot over harbor',
                    out_dir=self.root / 'out', params={'duration': 5},
                    idempotency_key='k' * 129, engine_dir=self.engine_dir,
                )

            # Live estimate (25 pts) exceeds single budget (20 pts) even though catalog local quote was 15 pts.
            srv.estimate_points = 25
            with self.assertRaisesRegex(ValueError, 'exceeds the budget'):
                media_providers.execute_generation(
                    prov, vid_off, kind='video', prompt='Wide shot over harbor',
                    out_dir=self.root / 'out', params={'duration': 5},
                    ref_images=[str(local_ref)], budget=20, engine_dir=self.engine_dir,
                )
            self.assertEqual(srv.submit_bodies, [])
            self.assertEqual(media_providers.generation_jobs(engine_dir=self.engine_dir), [])

            # Live estimate exceeds project budget -> released, zero submit.
            with self.assertRaisesRegex(ValueError, 'cumulative generation cost'):
                media_providers.execute_generation(
                    prov, vid_off, kind='video', prompt='Wide shot over harbor',
                    out_dir=self.root / 'out', params={'duration': 5},
                    project_id='p1', node_id='s1', project_budget={'credits': 20},
                    engine_dir=self.engine_dir,
                )
            self.assertEqual(srv.submit_bodies, [])
            self.assertEqual(media_providers.generation_jobs('p1', engine_dir=self.engine_dir), [])

    def test_upload_429_retry_multi_output_302_no_auth_leak_and_resume(self):
        local_ref = self.root / 'hero.png'
        local_ref.write_bytes(_PNG_1X1)
        with _Up8MockServers() as srv:
            self._add_and_sync(srv.api_url)
            prov, _, img_off = media_providers.resolve_model_offering('up8', 'mdl_img_2', engine_dir=self.engine_dir)
            srv.estimate_points = 4
            srv.submit_429_once = True
            srv.expire_first_cdn = True
            progress_events: list[tuple] = []

            res = media_providers.execute_generation(
                prov, img_off, kind='image', prompt='Studio portrait on soft backdrop',
                out_dir=self.root / 'out_img', params={'aspect_ratio': '1:1', 'resolution': '2K', 'n': 2},
                ref_images=[str(local_ref), 'file_preexisting_99'],
                idempotency_key='take-up8-0001',
                project_id='proj_up8', node_id='shot_1',
                project_budget={'credits': 10},
                poll_intervals=(0.01,),
                on_progress=lambda s, p, d: progress_events.append((s, p, d)),
                engine_dir=self.engine_dir,
            )

            # Local file uploaded once via /v1/files with purpose=reference; preexisting fileId reused.
            self.assertEqual(len(srv.uploaded_bodies), 1)
            self.assertIn(b'name="purpose"\r\n\r\nreference', srv.uploaded_bodies[0])
            self.assertIn(b'name="file"; filename="hero.png"', srv.uploaded_bodies[0])
            self.assertEqual(srv.upload_auths, ['Bearer upwow_sk_test_valid_12345'])

            # 429 retry reused the exact same Idempotency-Key & payload; idempotency_key NOT in JSON body.
            self.assertEqual(len(srv.submit_bodies), 2)
            self.assertEqual(srv.submit_idem_keys, ['take-up8-0001', 'take-up8-0001'])
            self.assertNotIn('idempotency_key', srv.submit_bodies[0])
            self.assertEqual(srv.submit_bodies[0]['references'], [
                {'fileId': 'file_up_001'}, {'fileId': 'file_preexisting_99'},
            ])

            # Multi-output saved with extensions derived from contentType (.png & .webp).
            self.assertEqual(len(res['local_paths']), 2)
            self.assertTrue(res['local_paths'][0].endswith('.png'))
            self.assertTrue(res['local_paths'][1].endswith('.webp'))
            self.assertTrue(all(Path(p).is_file() for p in res['local_paths']))

            # First CDN URL 403 triggered /v1/files/{id}/content (with Bearer) -> 302 -> CDN (WITHOUT Bearer).
            self.assertEqual(srv.refresh_auths, ['Bearer upwow_sk_test_valid_12345'])
            self.assertTrue(all(a is None for a in srv.cdn_auths), f'Leaked auth to CDN: {srv.cdn_auths}')
            self.assertIn('/refreshed_img?sig=fresh_token', srv.cdn_paths)
            # Signed URLs are never persisted in local job output.
            self.assertIsNone(res['remote_url'])

            # Duplicate call & resume must NOT re-upload, re-estimate, or re-submit.
            uploads_before = len(srv.uploaded_bodies)
            submits_before = len(srv.submit_bodies)
            dup = media_providers.execute_generation(
                prov, img_off, kind='image', prompt='Studio portrait on soft backdrop',
                out_dir=self.root / 'out_img', params={'aspect_ratio': '1:1', 'resolution': '2K', 'n': 2},
                ref_images=[str(local_ref), 'file_preexisting_99'],
                idempotency_key='take-up8-0001',
                project_id='proj_up8', node_id='shot_1',
                engine_dir=self.engine_dir,
            )
            resumed = media_providers.resume_generation(res['job_id'], engine_dir=self.engine_dir)
            self.assertEqual(dup['job_id'], res['job_id'])
            self.assertEqual(resumed['primary_path'], res['primary_path'])
            self.assertEqual(len(srv.uploaded_bodies), uploads_before)
            self.assertEqual(len(srv.submit_bodies), submits_before)

    def test_4xx_rejection_and_expired_outputs_handling(self):
        with _Up8MockServers() as srv:
            self._add_and_sync(srv.api_url)
            prov, _, img_off = media_providers.resolve_model_offering('up8', 'mdl_img_2', engine_dir=self.engine_dir)
            srv.estimate_points = 2

            # Definite 402 rejection releases unsubmitted slot and surfaces redacted code/requestId.
            srv.submit_4xx = (402, 'INSUFFICIENT_BALANCE', 'not enough points for upwow_sk_test_valid_12345')
            with self.assertRaisesRegex(RuntimeError, 'INSUFFICIENT_BALANCE') as raised:
                media_providers.execute_generation(
                    prov, img_off, kind='image', prompt='Red apple on table',
                    out_dir=self.root / 'out_402', engine_dir=self.engine_dir,
                )
            self.assertNotIn('upwow_sk_test_valid_12345', str(raised.exception))
            self.assertEqual(media_providers.generation_jobs(engine_dir=self.engine_dir), [])

            # outputsExpired=true gives explicit 410 FILE_EXPIRED failure.
            srv.submit_4xx = None
            srv.poll_sequence = [{'id': 'gen_mock_1', 'status': 'succeeded', 'outputs': [], 'outputsExpired': True}]
            with self.assertRaisesRegex(RuntimeError, 'FILE_EXPIRED|24'):
                media_providers.execute_generation(
                    prov, img_off, kind='image', prompt='Red apple on table',
                    out_dir=self.root / 'out_exp', poll_intervals=(0.01,), engine_dir=self.engine_dir,
                )

    def test_canvas_generate_uses_up8_native_file_upload_without_third_party_uploader(self):
        hero = self.root / 'hero.png'
        hero.write_bytes(_PNG_1X1)
        with _Up8MockServers() as srv:
            self._add_and_sync(srv.api_url)
            # Confirm third-party uploader remains strictly disabled ('none').
            self.assertEqual(media_providers.load_config(self.engine_dir)['uploader']['mode'], 'none')
            canvas_store.upsert_node(
                'up8-canvas', 'hero', kind='asset', title='主角定妆',
                file_path=str(hero), approved=True, engine_dir=self.engine_dir,
            )
            res = canvas_store.generate_to_canvas(
                'up8-canvas', 'shot1',
                provider_id='up8', model_id='mdl_img_2', kind='image',
                prompt='主角立于雨夜街头霓虹灯下', aspect_ratio='16:9', resolution='2K',
                ref_nodes=['hero'], engine_dir=self.engine_dir,
            )
            self.assertEqual(res['node']['status'], 'ready')
            self.assertEqual(len(srv.uploaded_bodies), 1)
            self.assertEqual(srv.submit_bodies[0]['references'], [{'fileId': 'file_up_001'}])
            self.assertTrue(all(a is None for a in srv.cdn_auths))


if __name__ == '__main__':
    unittest.main()
