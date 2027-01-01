"""Offline unit tests for the 3D character modeling workbench extension (GLB, hair, loft, rig-check, verify, lifecycle)."""
from __future__ import annotations

import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace as Args
import unittest
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
for _p in (str(ROOT / 'src'), str(SCRIPTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from openedit_engine import api  # noqa: E402
import extensions  # noqa: E402
import file_hash  # noqa: E402
import modeling  # noqa: E402
import modeling_geometry as mg  # noqa: E402
import runtime_core as core  # noqa: E402
import runtime_paths  # noqa: E402


def _build_glb(path: Path, *, include_uv: bool = True, extra_buf_uri: str | None = None, meshes_override=None) -> Path:
    verts = np.array([[0.0, 0.0, 0.0], [0.5, 0.0, 0.0], [0.0, 0.5, 0.0]], dtype='<f4').tobytes()
    uvs = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]], dtype='<f4').tobytes()
    bin_blob = verts + (uvs if include_uv else b'')
    while len(bin_blob) % 4:
        bin_blob += b'\x00'
    buf0 = {'byteLength': len(bin_blob)}
    if extra_buf_uri is not None:
        buf0['uri'] = extra_buf_uri
    bvs = [{'buffer': 0, 'byteOffset': 0, 'byteLength': len(verts)}]
    accs = [{'bufferView': 0, 'componentType': 5126, 'count': 3, 'type': 'VEC3', 'min': [0, 0, 0], 'max': [0.5, 0.5, 0]}]
    attrs = {'POSITION': 0}
    if include_uv:
        bvs.append({'buffer': 0, 'byteOffset': len(verts), 'byteLength': len(uvs)})
        accs.append({'bufferView': 1, 'componentType': 5126, 'count': 3, 'type': 'VEC2'})
        attrs['TEXCOORD_0'] = 1
    gltf = {
        'asset': {'version': '2.0'},
        'buffers': [buf0],
        'bufferViews': bvs,
        'accessors': accs,
        'meshes': [{'name': 'part_a', 'primitives': [{'attributes': attrs}]}] if meshes_override is None else meshes_override,
        'nodes': [{'mesh': 0}],
    }
    jbytes = json.dumps(gltf, separators=(',', ':')).encode('utf-8')
    while len(jbytes) % 4:
        jbytes += b' '
    chunks = struct.pack('<II', len(jbytes), 0x4E4F534A) + jbytes
    if extra_buf_uri is None:
        chunks += struct.pack('<II', len(bin_blob), 0x004E4942) + bin_blob
    path.write_bytes(struct.pack('<4sII', b'glTF', 2, 12 + len(chunks)) + chunks)
    return path


def _make_sample_rig_work(wdir: Path) -> tuple[Path, np.ndarray, np.ndarray]:
    wdir.mkdir(parents=True, exist_ok=True)
    rings = modeling._sample_cylinder_rings()['rings_mm']
    v_mm, quads, _ = mg.loft_quad_rings('Cage_Torso', rings)
    n_v = len(v_mm)
    spec = {
        'armature_name': 'Unit_Rig',
        'n_bones': 3,
        'n_vrm1_mapped': 2,
        'bone_names': ['root', 'hips', 'spine'],
        'deform_bones': ['hips', 'spine'],
        'vrm1_map': {'hips': 'hips', 'spine': 'spine'},
        'bones': [
            {'name': 'root', 'head_mm': [0, 0, 0], 'tail_mm': [0, 0, 120], 'parent': None, 'use_connect': False, 'use_deform': False, 'roll_z': [0, -1, 0], 'collection': 'Body', 'vrm1': None},
            {'name': 'hips', 'head_mm': [0, 0, 900], 'tail_mm': [0, 0, 1050], 'parent': 'root', 'use_connect': False, 'use_deform': True, 'roll_z': [0, -1, 0], 'collection': 'Body', 'vrm1': 'hips'},
            {'name': 'spine', 'head_mm': [0, 0, 1050], 'tail_mm': [0, 0, 1200], 'parent': 'hips', 'use_connect': True, 'use_deform': True, 'roll_z': [0, -1, 0], 'collection': 'Body', 'vrm1': 'spine'},
        ],
    }
    (wdir / 'rig_spec.json').write_text(json.dumps(spec, indent=2), encoding='utf-8')
    np.savez(wdir / 'cage_meshes.npz', Cage_Torso__verts_mm=v_mm, Cage_Torso__quads=quads)
    bidx = np.full((n_v, 4), -1, dtype=np.int16)
    bidx[:, 0] = 1
    bidx[:, 1] = 2
    qw = np.zeros((n_v, 4), dtype=np.uint16)
    qw[:, 0] = 600
    qw[:, 1] = 400
    np.savez(wdir / 'cage_weights.npz', Cage_Torso__bidx=bidx, Cage_Torso__w=qw)
    np.savez(
        wdir / 'weights_packed.npz',
        Body_HighRes__orig_vid=np.arange(n_v, dtype=np.int32) * 2,
        Body_HighRes__bidx=bidx,
        Body_HighRes__w=qw,
    )
    (wdir / 'probe_summary.json').write_text(
        json.dumps({'skin_export_summary': {'Body_HighRes': {'n_raw': n_v * 2 + 5, 'n_vis': n_v}}}),
        encoding='utf-8',
    )
    (wdir / 'cage_topology_report.json').write_text(
        json.dumps({'cages': [{'name': 'Cage_Torso', 'expected_open_loops': 2}]}),
        encoding='utf-8',
    )
    return wdir, v_mm, quads


class ModelingPluginTests(unittest.TestCase):
    def test_workflow_scaffold_protected_and_no_overwrite_guards(self):
        wf = modeling.cmd_workflow(Args(out=None))
        self.assertEqual(wf['status'], 'passed')
        self.assertEqual(len(wf['stages']), 7)
        self.assertIn('reference/character-modeling', wf['guides']['primary'])
        self.assertIn('modeling_blender.py', wf['blender_adapter']['path'])

        with tempfile.TemporaryDirectory(prefix='oe-mod-wf-') as tmp:
            out_dir = Path(tmp) / '角色建模_起步'
            res = modeling.cmd_workflow(Args(out=str(out_dir)))
            self.assertEqual(res['status'], 'passed')
            chk = json.loads((out_dir / 'workflow_checklist.json').read_text(encoding='utf-8'))
            self.assertTrue(all(st['status'] == 'not_started' for st in chk['stages']))
            rings = json.loads((out_dir / 'sample_rings.json').read_text(encoding='utf-8'))
            self.assertTrue(rings['example_only'])

            with self.assertRaises(FileExistsError):
                modeling.cmd_workflow(Args(out=str(out_dir)))

        for forbidden in (runtime_paths.RUNTIME_ROOT / 'forbidden_out', Path.home() / '.agents' / 'skills' / 'forbidden_out'):
            with self.assertRaises(ValueError):
                modeling.cmd_workflow(Args(out=str(forbidden)))

    def test_glb_inspect_happy_nouv_and_bad_containers(self):
        with tempfile.TemporaryDirectory(prefix='oe-mod-glb-') as tmp:
            root = Path(tmp)
            ok_glb = _build_glb(root / '头模_测试.glb', include_uv=True)
            r_ok = modeling.cmd_inspect(Args(input=str(ok_glb)))
            self.assertEqual(r_ok['status'], 'passed')
            self.assertTrue(r_ok['all_meshes_have_uv0'])
            self.assertEqual(r_ok['mesh_count'], 1)

            nouv_glb = _build_glb(root / '几何参考.glb', include_uv=False)
            r_nouv = modeling.cmd_inspect(Args(input=str(nouv_glb)))
            self.assertEqual(r_nouv['status'], 'passed')
            self.assertFalse(r_nouv['all_meshes_have_uv0'])
            self.assertTrue(any('TEXCOORD_0' in w for w in r_nouv['warnings']))

            zip_fake = root / 'fake.glb'
            zip_fake.write_bytes(b'PK\x03\x04' + b'\x00' * 32)
            with self.assertRaisesRegex(ValueError, 'ZIP'):
                modeling.cmd_inspect(Args(input=str(zip_fake)))

            trunc_glb = root / 'trunc.glb'
            trunc_glb.write_bytes(ok_glb.read_bytes()[:-8])
            with self.assertRaisesRegex(ValueError, 'length mismatch'):
                modeling.cmd_inspect(Args(input=str(trunc_glb)))

            ext_glb = _build_glb(root / 'ext.glb', extra_buf_uri='https://example.com/a.bin')
            with self.assertRaisesRegex(ValueError, 'external URIs'):
                modeling.cmd_inspect(Args(input=str(ext_glb)))

            rel_glb = _build_glb(root / 'rel.glb', extra_buf_uri='textures/diffuse.png')
            with self.assertRaisesRegex(ValueError, 'external URIs'):
                modeling.cmd_inspect(Args(input=str(rel_glb)))

            nomesh_glb = _build_glb(root / 'nomesh.glb', meshes_override=[])
            with self.assertRaisesRegex(ValueError, 'no meshes'):
                modeling.cmd_inspect(Args(input=str(nomesh_glb)))

    def test_groom_diagnostics_and_guards(self):
        with tempfile.TemporaryDirectory(prefix='oe-mod-groom-') as tmp:
            root = Path(tmp)
            # Curve 0 straight, Curve 1 has a 90-degree sharp kink (>65 deg diagnostic)
            pos_base = np.array([
                [0.0, 0.0, 1.5], [0.0, 0.0, 1.4], [0.0, 0.0, 1.3],
                [0.02, 0.0, 1.5], [0.02, 0.0, 1.4], [0.02, 0.1, 1.4],
            ], dtype=np.float32)
            offs = np.array([0, 3, 6], dtype=np.int32)
            base_fp = root / 'base.npz'
            np.savez(
                base_fp,
                Front__raw_pos=pos_base,
                Front__raw_offs=offs,
                Front__raw_cg=np.array([0, 0], dtype=np.int32),
                Front__fringe_mask=np.array([1, 1], dtype=np.uint8),
                Front__a2_wisp=np.array([0.0, 1.0], dtype=np.float32),
            )
            ok_rep = modeling.cmd_groom(Args(input=str(base_fp), baseline=str(base_fp)))
            self.assertEqual(ok_rep['status'], 'passed')
            self.assertEqual(ok_rep['raw_partitions']['Front']['kink_points_gt65'], 1)
            self.assertEqual(ok_rep['raw_partitions']['Front']['wisp_curves'], 1)
            self.assertTrue(ok_rep['warnings'])

            # Out-of-range guide index fails
            oob_fp = root / 'oob.npz'
            np.savez(oob_fp, Front__raw_pos=pos_base, Front__raw_offs=offs, Front__raw_cg=np.array([0, 99], dtype=np.int32))
            self.assertEqual(modeling.cmd_groom(Args(input=str(oob_fp), baseline=None))['status'], 'failed')

            # Non-idempotent guide fails
            ni_fp = root / 'ni.npz'
            np.savez(ni_fp, Front__raw_pos=pos_base, Front__raw_offs=offs, Front__raw_cg=np.array([1, 0], dtype=np.int32))
            self.assertEqual(modeling.cmd_groom(Args(input=str(ni_fp), baseline=None))['status'], 'failed')

            # Cross fringe_mask guide fails
            cf_fp = root / 'cf.npz'
            np.savez(
                cf_fp,
                Front__raw_pos=pos_base,
                Front__raw_offs=offs,
                Front__raw_cg=np.array([0, 0], dtype=np.int32),
                Front__fringe_mask=np.array([1, 0], dtype=np.uint8),
            )
            self.assertEqual(modeling.cmd_groom(Args(input=str(cf_fp), baseline=None))['status'], 'failed')

            # Root drift fails baseline guard
            drifted = pos_base.copy()
            drifted[0, 2] += 0.005  # 5 mm root shift
            dr_fp = root / 'drift.npz'
            np.savez(dr_fp, Front__raw_pos=drifted, Front__raw_offs=offs, Front__raw_cg=np.array([0, 0], dtype=np.int32))
            dr_rep = modeling.cmd_groom(Args(input=str(dr_fp), baseline=str(base_fp)))
            self.assertEqual(dr_rep['status'], 'failed')
            self.assertTrue(any('root drift' in e for e in dr_rep['errors']))

            # Evaluated curves kept separate from control curves
            ev_fp = root / 'eval.npz'
            np.savez(ev_fp, Front__eval_pos=pos_base, Front__eval_offs=offs, Front__eval_wisp=np.array([0.0, 1.0], dtype=np.float32))
            ev_rep = modeling.cmd_groom(Args(input=str(ev_fp), baseline=None))
            self.assertEqual(ev_rep['status'], 'passed')
            self.assertEqual(ev_rep['total_raw_curves'], 0)
            self.assertEqual(ev_rep['total_eval_curves'], 2)
            self.assertEqual(ev_rep['eval_partitions']['Front']['evidence_layer'], 'evaluated_curves')

    def test_loft_winding_and_bad_rings(self):
        with tempfile.TemporaryDirectory(prefix='oe-mod-loft-') as tmp:
            root = Path(tmp)
            rings_doc = modeling._sample_cylinder_rings()
            # Reverse ring order to verify outward orientation auto-flip
            rings_doc['rings_mm'] = [list(reversed(r)) for r in rings_doc['rings_mm']]
            in_fp = root / 'rings.json'
            in_fp.write_text(json.dumps(rings_doc), encoding='utf-8')
            out_dir = root / 'cage_输出'
            res = modeling.cmd_loft(Args(input=str(in_fp), out=str(out_dir)))
            self.assertEqual(res['status'], 'passed')
            self.assertTrue(res['topology']['passed'])
            self.assertEqual(res['topology']['open_boundary_loops'], 2)
            self.assertIn('f 1 ', (out_dir / 'cage.obj').read_text(encoding='utf-8'))

            # Refuse overwrite
            with self.assertRaises(FileExistsError):
                modeling.cmd_loft(Args(input=str(in_fp), out=str(out_dir)))

            # Reject bad part name & degenerate rings
            bad_name = root / 'bad_name.json'
            bad_name.write_text(json.dumps({'name': '../escape', 'rings_mm': rings_doc['rings_mm']}), encoding='utf-8')
            with self.assertRaises(ValueError):
                modeling.cmd_loft(Args(input=str(bad_name), out=str(root / 'out_bad1')))

            deg_rings = root / 'deg.json'
            deg_rings.write_text(json.dumps({'name': 'Deg', 'rings_mm': [[[0, 0, 0]] * 3, [[0, 0, 100]] * 3]}), encoding='utf-8')
            with self.assertRaises(ValueError):
                modeling.cmd_loft(Args(input=str(deg_rings), out=str(root / 'out_bad2')))
            self.assertFalse((root / 'out_bad2').exists())

    def test_rig_check_happy_and_failure_modes(self):
        with tempfile.TemporaryDirectory(prefix='oe-mod-rig-') as tmp:
            root = Path(tmp)
            wdir, v_mm, quads = _make_sample_rig_work(root / 'work_ok')
            res = modeling.cmd_rig_check(Args(work=str(wdir)))
            self.assertEqual(res['status'], 'passed')
            self.assertEqual(res['cages']['count'], 1)
            self.assertEqual(res['highres_weights']['status'], 'checked')

            # Cyclic bone parent fails
            bad_cycle = root / 'work_cycle'
            _make_sample_rig_work(bad_cycle)
            sp = json.loads((bad_cycle / 'rig_spec.json').read_text(encoding='utf-8'))
            sp['bones'][0]['parent'] = 'spine'
            (bad_cycle / 'rig_spec.json').write_text(json.dumps(sp), encoding='utf-8')
            r_cyc = modeling.cmd_rig_check(Args(work=str(bad_cycle)))
            self.assertEqual(r_cyc['status'], 'failed')
            self.assertTrue(any('Cycle' in e for e in r_cyc['errors']))

            # Bad weight sum & non-deform bone reference fails
            bad_w = root / 'work_badw'
            _make_sample_rig_work(bad_w)
            n_v = len(v_mm)
            bi = np.full((n_v, 4), -1, dtype=np.int16)
            bi[:, 0] = 0  # non-deform root!
            qw = np.zeros((n_v, 4), dtype=np.uint16)
            qw[:, 0] = 999  # sum != 1000!
            np.savez(bad_w / 'cage_weights.npz', Cage_Torso__bidx=bi, Cage_Torso__w=qw)
            r_bw = modeling.cmd_rig_check(Args(work=str(bad_w)))
            self.assertEqual(r_bw['status'], 'failed')
            self.assertTrue(any('do not sum to 1000' in e for e in r_bw['errors']))
            self.assertTrue(any('non-deform' in e for e in r_bw['errors']))

            # Bad cage expected_open_loops mismatch fails
            bad_loop = root / 'work_loop'
            _make_sample_rig_work(bad_loop)
            (bad_loop / 'cage_topology_report.json').write_text(
                json.dumps({'cages': [{'name': 'Cage_Torso', 'expected_open_loops': 10}]}),
                encoding='utf-8',
            )
            self.assertEqual(modeling.cmd_rig_check(Args(work=str(bad_loop)))['status'], 'failed')

    def test_verify_with_real_ffmpeg_decode_and_hash_guards(self):
        with tempfile.TemporaryDirectory(prefix='oe-mod-ver-') as tmp:
            root = Path(tmp)
            wdir, _, _ = _make_sample_rig_work(root / 'work')
            src_blend = root / 'src.blend'
            src_blend.write_bytes(b'BLENDER-v502-src')
            out_blend = root / 'out.blend'
            out_blend.write_bytes(b'BLENDER-v502-out')
            src_sha = file_hash.sha256(src_blend)
            out_sha = file_hash.sha256(out_blend)

            # Generate tiny real H.264 MP4 via FFmpeg
            mp4 = root / 'demo.mp4'
            ffmpeg = core.tool('ffmpeg')
            core.run([
                ffmpeg, '-v', 'error', '-nostdin', '-y',
                '-f', 'lavfi', '-i', 'color=c=0x334455:s=160x200:r=16:d=0.5',
                '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-an', str(mp4),
            ], timeout=60)
            mp4_sha = file_hash.sha256(mp4)

            (wdir / 'rig_build_report.json').write_text(json.dumps({
                'ok': True, 'src_sha256': src_sha, 'out_blend_sha256': out_sha,
                'user_session_preserved': True, 'cleanup_warnings': [],
            }), encoding='utf-8')
            (wdir / 'rig_reload_check.json').write_text(json.dumps({
                'all_checks_passed': True, 'failed_checks': [], 'blend_sha256': out_sha,
                'user_session_preserved': True, 'cleanup_warnings': [], 'images_count': 2,
                'images_all_packed': True, 'linked_libraries': [], 'cache_files': [],
                'n_bones': 3, 'cages_ok': True,
                'vrm1_reload': {'present': True, 'mapped_match_count': 2, 'expected_mapped': 2, 'bones_are_correctly_assigned': True, 'error_messages': []},
                'pose_tests': {'test1': {'ok': True}},
            }), encoding='utf-8')
            vdir = wdir / 'video'
            (vdir / 'audit-v1').mkdir(parents=True)
            (vdir / 'video_receipt.json').write_text(json.dumps({
                'mp4_sha256': mp4_sha, 'blend_sha256': out_sha, 'fps': 16,
                'n_frames': 8, 'duration_sec': 0.5, 'resolution': [160, 200],
                'ffmpeg_decode_ok': True, 'openedit_audit_ok': True,
            }), encoding='utf-8')
            (vdir / 'frames_manifest.json').write_text(json.dumps({
                'blend_sha256': out_sha, 'fps': 16, 'total_frames': 8, 'rx': 160, 'ry': 200,
            }), encoding='utf-8')
            (vdir / 'audit-v1' / 'audit-report.json').write_text(json.dumps({
                'status': 'passed', 'export_probe': {'sha256': mp4_sha}, 'review_gate': {'pass_gate': True, 'flagged_seconds': []},
            }), encoding='utf-8')

            ok = modeling.cmd_verify(Args(work=str(wdir), blend=str(out_blend), source=str(src_blend), video=str(mp4)))
            self.assertEqual(ok['status'], 'passed', ok)
            self.assertEqual(ok['three_layer_verdict']['human_aesthetic_and_acting'], 'pending_user_review')
            self.assertTrue(ok['video_check']['probe']['ffmpeg_decode_ok'])

            # Mutated source fails
            src_blend.write_bytes(b'BLENDER-v502-src-mutated')
            bad_src = modeling.cmd_verify(Args(work=str(wdir), blend=str(out_blend), source=str(src_blend), video=str(mp4)))
            self.assertEqual(bad_src['status'], 'failed')
            self.assertTrue(any('src_sha256' in e for e in bad_src['errors']))

    def test_modeling_extension_install_partial_probe_and_unmanaged_guard(self):
        with tempfile.TemporaryDirectory(prefix='oe-mod-ext-') as tmp:
            root = Path(tmp)
            plug_dir = root / 'plugins'
            tools_dir = root / 'tools'
            eng_dir = root / 'engine'

            st0 = extensions.list_state(plugins_dir=plug_dir, tools_dir=tools_dir, engine_dir=eng_dir, include_release=False)
            m0 = next(e for e in st0['extensions'] if e['id'] == 'modeling')
            self.assertFalse(m0['installed'])
            self.assertFalse(m0['runtime_ready'])
            self.assertFalse(m0['ready'])

            inst = extensions.install_extension('modeling', plugins_dir=plug_dir, tools_dir=tools_dir, engine_dir=eng_dir)
            self.assertEqual(inst['status'], 'installed')
            self.assertTrue(inst['runtime']['installed'])

            st1 = extensions.list_state(plugins_dir=plug_dir, tools_dir=tools_dir, engine_dir=eng_dir, include_release=False)
            m1 = next(e for e in st1['extensions'] if e['id'] == 'modeling')
            self.assertTrue(m1['installed'] and m1['managed'] and m1['runtime_ready'] and m1['ready'])

            # Break SKILL.md -> must NOT report false green!
            (plug_dir / 'modeling-workbench' / 'skills' / 'modeling-workbench' / 'SKILL.md').unlink()
            st_broken = extensions.list_state(plugins_dir=plug_dir, tools_dir=tools_dir, engine_dir=eng_dir, include_release=False)
            mb = next(e for e in st_broken['extensions'] if e['id'] == 'modeling')
            self.assertTrue(mb['configured'])
            self.assertFalse(mb['runtime_ready'])
            self.assertFalse(mb['ready'])

            un = extensions.uninstall_extension('modeling', plugins_dir=plug_dir)
            self.assertEqual(un['status'], 'uninstalled')

            # Unmanaged directory must be protected from overwrite on install
            unmanaged = plug_dir / 'modeling-workbench'
            unmanaged.mkdir(parents=True)
            (unmanaged / 'custom.txt').write_text('keep', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'unmanaged'):
                extensions.install_extension('modeling', plugins_dir=plug_dir, tools_dir=tools_dir, engine_dir=eng_dir)
            self.assertTrue((unmanaged / 'custom.txt').is_file())

    def test_modeling_extension_optional_character_mcp_binding(self):
        with tempfile.TemporaryDirectory(prefix='oe-mod-mcp-') as tmp:
            root = Path(tmp)
            plug_dir = root / 'plugins'
            tools_dir = root / 'tools'
            eng_dir = root / 'engine'

            # 1) Standalone runtime absent -> installed with base fallback, no stale mcp_config.json
            with mock.patch.object(extensions, '_discover_character_workbench_mcp', return_value=None):
                inst_no = extensions.install_extension('modeling', plugins_dir=plug_dir, tools_dir=tools_dir, engine_dir=eng_dir)
            self.assertEqual(inst_no['status'], 'installed')
            self.assertFalse(inst_no['runtime'].get('character_mcp_configured'))
            self.assertFalse((plug_dir / 'modeling-workbench' / 'mcp_config.json').exists())

            # 2) Standalone runtime present -> binds character-engine MCP with exact isolated args & no stage path
            fake_scripts = root / 'CharacterWorkbench' / 'venv' / 'Scripts'
            fake_scripts.mkdir(parents=True)
            fake_py = fake_scripts / 'python.exe'
            fake_py.write_bytes(b'stub')
            with mock.patch.object(extensions, '_discover_character_workbench_mcp', return_value=fake_py):
                inst_yes = extensions.install_extension('modeling', plugins_dir=plug_dir, tools_dir=tools_dir, engine_dir=eng_dir)
            self.assertEqual(inst_yes['status'], 'installed')
            self.assertTrue(inst_yes['runtime'].get('character_mcp_configured'))
            mcp_file = plug_dir / 'modeling-workbench' / 'mcp_config.json'
            self.assertTrue(mcp_file.is_file())
            cfg = json.loads(mcp_file.read_text(encoding='utf-8'))
            srv = cfg['mcpServers']['character-engine']
            self.assertEqual(srv['command'], str(fake_py))
            self.assertEqual(srv['args'], ['-X', 'utf8', '-I', '-B', '-m', 'character_workbench.mcp_server'])
            self.assertNotIn('.stage-', srv['command'])

            # 3) skip_runtime=True -> does not generate mcp_config.json even if runtime exists
            with mock.patch.object(extensions, '_discover_character_workbench_mcp', return_value=fake_py):
                inst_skip = extensions.install_extension(
                    'modeling', plugins_dir=plug_dir, tools_dir=tools_dir, engine_dir=eng_dir, skip_runtime=True
                )
            self.assertEqual(inst_skip['status'], 'installed')
            self.assertEqual(inst_skip['runtime']['status'], 'skipped')
            self.assertFalse((plug_dir / 'modeling-workbench' / 'mcp_config.json').exists())

    def test_cli_and_structured_params(self):
        tokens = api.arguments_from_params('modeling', {'subcommand': 'verify', 'work': 'w', 'blend': 'b.blend', 'video': 'v.mp4'})
        self.assertEqual(tokens, ['verify', '--work', 'w', '--blend', 'b.blend', '--video', 'v.mp4'])
        done = subprocess.run(
            [sys.executable, '-I', '-B', '-m', 'openedit_engine', 'modeling', 'workflow'],
            capture_output=True, text=True, encoding='utf-8', check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        data = json.loads(done.stdout)
        self.assertEqual(data['status'], 'passed')
        self.assertEqual(data['subcommand'], 'workflow')


if __name__ == '__main__':
    unittest.main()
