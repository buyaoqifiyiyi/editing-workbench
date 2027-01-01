"""Offline self-check for the 3D character modeling workbench extension (real geometry/curve/rig/GLB/verify checks)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import struct
from types import SimpleNamespace as Args

import numpy as np

import file_hash
import modeling
import runtime_core as core


def _make_valid_glb(path: Path) -> Path:
    verts = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype='<f4').tobytes()
    uvs = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]], dtype='<f4').tobytes()
    bin_blob = verts + uvs
    while len(bin_blob) % 4:
        bin_blob += b'\x00'
    gltf = {
        'asset': {'version': '2.0'},
        'buffers': [{'byteLength': len(bin_blob)}],
        'bufferViews': [
            {'buffer': 0, 'byteOffset': 0, 'byteLength': len(verts)},
            {'buffer': 0, 'byteOffset': len(verts), 'byteLength': len(uvs)},
        ],
        'accessors': [
            {'bufferView': 0, 'componentType': 5126, 'count': 3, 'type': 'VEC3', 'min': [0, 0, 0], 'max': [1, 1, 0]},
            {'bufferView': 1, 'componentType': 5126, 'count': 3, 'type': 'VEC2'},
        ],
        'meshes': [{'name': 'tri', 'primitives': [{'attributes': {'POSITION': 0, 'TEXCOORD_0': 1}}]}],
        'nodes': [{'mesh': 0}],
    }
    jbytes = json.dumps(gltf, separators=(',', ':')).encode('utf-8')
    while len(jbytes) % 4:
        jbytes += b' '
    total = 12 + 8 + len(jbytes) + 8 + len(bin_blob)
    data = (
        struct.pack('<4sII', b'glTF', 2, total)
        + struct.pack('<II', len(jbytes), 0x4E4F534A) + jbytes
        + struct.pack('<II', len(bin_blob), 0x004E4942) + bin_blob
    )
    path.write_bytes(data)
    return path


def _make_ext_uri_glb(path: Path) -> Path:
    gltf = {
        'asset': {'version': '2.0'},
        'buffers': [{'byteLength': 12, 'uri': 'http://example.com/evil.bin'}],
        'meshes': [{'primitives': [{'attributes': {'POSITION': 0}}]}],
        'accessors': [{'count': 1}],
    }
    jbytes = json.dumps(gltf).encode('utf-8')
    while len(jbytes) % 4:
        jbytes += b' '
    data = struct.pack('<4sII', b'glTF', 2, 12 + 8 + len(jbytes)) + struct.pack('<II', len(jbytes), 0x4E4F534A) + jbytes
    path.write_bytes(data)
    return path


def check(root: str | Path) -> dict:
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    checks: list[str] = []

    # 1. workflow + starter scaffold + no-overwrite guard
    wf = modeling.cmd_workflow(Args(out=None))
    assert wf['status'] == 'passed' and len(wf['stages']) == 7 and wf['scaffold'] is None, wf
    sc_dir = root / 'starter_工程'
    wf_out = modeling.cmd_workflow(Args(out=str(sc_dir)))
    assert wf_out['status'] == 'passed' and (sc_dir / 'sample_rings.json').is_file(), wf_out
    try:
        modeling.cmd_workflow(Args(out=str(sc_dir)))
        raise AssertionError('Expected overwrite refusal')
    except FileExistsError:
        pass
    checks.append('workflow + starter scaffold + no-overwrite guard verified')

    # 2. GLB inspect happy + external URI refusal
    good_glb = _make_valid_glb(root / '角色部件.glb')
    ins_ok = modeling.cmd_inspect(Args(input=str(good_glb)))
    assert ins_ok['status'] == 'passed' and ins_ok['mesh_count'] == 1 and ins_ok['all_meshes_have_uv0'], ins_ok
    bad_glb = _make_ext_uri_glb(root / 'bad_ext.glb')
    try:
        modeling.cmd_inspect(Args(input=str(bad_glb)))
        raise AssertionError('Expected external URI refusal')
    except ValueError:
        pass
    checks.append('glb inspect happy path and external URI rejection verified')

    # 3. loft from generated sample_rings.json -> OBJ + NPZ + topology pass
    loft_dir = root / 'loft_out'
    lf = modeling.cmd_loft(Args(input=str(sc_dir / 'sample_rings.json'), out=str(loft_dir)))
    assert lf['status'] == 'passed' and lf['topology']['passed'] and lf['topology']['open_boundary_loops'] == 2, lf
    assert (loft_dir / 'cage.obj').is_file() and (loft_dir / 'cage_meshes.npz').is_file()
    checks.append('quad-cage lofting and topology audit verified')

    # 4. groom happy vs non-idempotent guide detection
    pos = np.array([
        [0.0, 0.0, 1.5], [0.0, 0.0, 1.4], [0.0, 0.0, 1.3],
        [0.02, 0.0, 1.5], [0.02, 0.0, 1.4], [0.02, 0.0, 1.3],
    ], dtype=np.float32)
    offs = np.array([0, 3, 6], dtype=np.int32)
    good_npz = root / 'hair_ok.npz'
    bad_npz = root / 'hair_bad.npz'
    np.savez(good_npz, Front__raw_pos=pos, Front__raw_offs=offs, Front__raw_cg=np.array([0, 0], dtype=np.int32))
    np.savez(bad_npz, Front__raw_pos=pos, Front__raw_offs=offs, Front__raw_cg=np.array([1, 0], dtype=np.int32))
    gr_ok = modeling.cmd_groom(Args(input=str(good_npz), baseline=str(good_npz)))
    gr_bad = modeling.cmd_groom(Args(input=str(bad_npz), baseline=None))
    assert gr_ok['status'] == 'passed' and gr_bad['status'] == 'failed', (gr_ok, gr_bad)
    checks.append('hair curve diagnostics and non-idempotent guide detection verified')

    # 5. rig-check + verify happy & hash-mismatch refusal
    wdir = root / 'rig_work'
    wdir.mkdir()
    with np.load(loft_dir / 'cage_meshes.npz', allow_pickle=False) as z:
        v_mm = z['Sample_Cage_Torso__verts_mm']
        quads = z['Sample_Cage_Torso__quads']
    n_v = len(v_mm)
    spec = {
        'armature_name': 'SelfCheck_Rig',
        'n_bones': 2,
        'n_vrm1_mapped': 1,
        'bone_names': ['root', 'hips'],
        'deform_bones': ['hips'],
        'vrm1_map': {'hips': 'hips'},
        'bones': [
            {'name': 'root', 'head_mm': [0, 0, 0], 'tail_mm': [0, 0, 100], 'parent': None, 'use_connect': False, 'use_deform': False, 'roll_z': [0, -1, 0], 'collection': 'Body', 'vrm1': None},
            {'name': 'hips', 'head_mm': [0, 0, 900], 'tail_mm': [0, 0, 1200], 'parent': 'root', 'use_connect': False, 'use_deform': True, 'roll_z': [0, -1, 0], 'collection': 'Body', 'vrm1': 'hips'},
        ],
    }
    (wdir / 'rig_spec.json').write_text(json.dumps(spec), encoding='utf-8')
    np.savez(wdir / 'cage_meshes.npz', Sample_Cage_Torso__verts_mm=v_mm, Sample_Cage_Torso__quads=quads)
    bidx = np.full((n_v, 4), -1, dtype=np.int16)
    bidx[:, 0] = 1
    qw = np.zeros((n_v, 4), dtype=np.uint16)
    qw[:, 0] = 1000
    np.savez(wdir / 'cage_weights.npz', Sample_Cage_Torso__bidx=bidx, Sample_Cage_Torso__w=qw)
    rc = modeling.cmd_rig_check(Args(work=str(wdir)))
    assert rc['status'] == 'passed' and rc['cages']['count'] == 1, rc

    fake_blend = root / 'delivery.blend'
    fake_blend.write_bytes(b'BLENDER-v502-selfcheck-stub')
    bsha = file_hash.sha256(fake_blend)
    (wdir / 'rig_build_report.json').write_text(json.dumps({
        'ok': True, 'out_blend_sha256': bsha, 'user_session_preserved': True, 'cleanup_warnings': [],
    }), encoding='utf-8')
    (wdir / 'rig_reload_check.json').write_text(json.dumps({
        'all_checks_passed': True, 'failed_checks': [], 'blend_sha256': bsha,
        'user_session_preserved': True, 'cleanup_warnings': [], 'images_count': 0,
        'images_all_packed': True, 'linked_libraries': [], 'cache_files': [],
        'n_bones': 2, 'cages_ok': True,
        'vrm1_reload': {'present': True, 'mapped_match_count': 1, 'expected_mapped': 1, 'bones_are_correctly_assigned': True, 'error_messages': []},
        'pose_tests': {'test1_hips': {'ok': True}},
    }), encoding='utf-8')
    vf_ok = modeling.cmd_verify(Args(work=str(wdir), blend=str(fake_blend), source=None, video=None))
    assert vf_ok['status'] == 'passed' and vf_ok['three_layer_verdict']['human_aesthetic_and_acting'] == 'pending_user_review', vf_ok

    fake_blend.write_bytes(b'BLENDER-v502-mutated')
    vf_bad = modeling.cmd_verify(Args(work=str(wdir), blend=str(fake_blend), source=None, video=None))
    assert vf_bad['status'] == 'failed', vf_bad
    checks.append('rig-check and delivery verify hash-guard verified')

    return {'status': 'passed', 'checks': checks}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True)
    args = parser.parse_args(argv)
    try:
        core.emit(check(args.out))
        return 0
    except Exception as exc:
        core.emit({'status': 'failed', 'error': str(exc)})
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
