"""Pure Python + NumPy geometry, GLB container, hair curve, quad cage, and sparse skinning validators.

Zero dependencies on bpy, scipy, Pillow, or openedit_engine so this module can also be imported
or run directly inside Blender's embedded Python via official Blender Lab MCP.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
from pathlib import Path
import re
import struct
from typing import Any
from urllib.parse import urlparse

import numpy as np

W_SCALE = 1000
_SAFE_PART_NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$')


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open('rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def validate_glb_container(glb_path: str | Path) -> dict[str, Any]:
    """Validate a local binary glTF 2.0 (.glb / .vrm) container without executing or fetching external URIs."""
    target = Path(glb_path).expanduser().resolve()
    if not target.is_file():
        raise FileNotFoundError(f'GLB/VRM file not found: {target}')
    size_bytes = int(target.stat().st_size)
    if size_bytes < 20:
        raise ValueError(f'File too small to be valid GLB ({size_bytes} bytes): {target.name}')

    sha256 = file_sha256(target)
    errors: list[str] = []
    warnings: list[str] = []

    with target.open('rb') as fh:
        header = fh.read(12)
        magic = header[:4]
        if magic[:2] == b'PK':
            raise ValueError(f'File is a ZIP archive (PK header), not a binary GLB: {target.name}')
        if magic != b'glTF':
            raise ValueError(f'Invalid GLB magic {magic!r}; expected b"glTF"')
        version, declared_len = struct.unpack('<II', header[4:12])
        if version != 2:
            raise ValueError(f'Unsupported glTF version {version}; expected 2')
        if declared_len != size_bytes:
            raise ValueError(f'GLB length mismatch: header={declared_len}, actual={size_bytes}')

        offset = 12
        chunks: list[dict[str, Any]] = []
        gltf_json: dict[str, Any] | None = None
        json_chunks = 0
        bin_chunk_offset: int | None = None
        bin_chunk_len = 0

        while offset + 8 <= size_bytes:
            ch_hdr = fh.read(8)
            chunk_len, chunk_type = struct.unpack('<II', ch_hdr)
            if chunk_len < 0 or offset + 8 + chunk_len > size_bytes:
                raise ValueError(f'Truncated GLB chunk at offset {offset} (declared {chunk_len} bytes)')
            chunks.append({'type': hex(chunk_type), 'length': int(chunk_len)})
            if chunk_type == 0x4E4F534A:  # JSON
                json_chunks += 1
                if json_chunks > 1:
                    raise ValueError('GLB contains duplicate JSON chunks')
                raw_json = fh.read(chunk_len)
                try:
                    gltf_json = json.loads(raw_json.decode('utf-8'))
                except Exception as exc:
                    raise ValueError(f'Invalid JSON chunk in GLB: {exc}') from exc
                if not isinstance(gltf_json, dict):
                    raise ValueError('GLB JSON chunk root must be an object')
            elif chunk_type == 0x004E4942:  # BIN
                if bin_chunk_offset is None:
                    bin_chunk_offset = offset + 8
                    bin_chunk_len = int(chunk_len)
                else:
                    warnings.append('GLB contains extra BIN chunk beyond primary buffer')
                fh.seek(chunk_len, 1)
            else:
                fh.seek(chunk_len, 1)
            offset += 8 + chunk_len

        if offset != size_bytes:
            raise ValueError(f'Trailing {size_bytes - offset} bytes after final GLB chunk')
        if gltf_json is None:
            raise ValueError('GLB missing JSON chunk')

        buffers = gltf_json.get('buffers') or []
        if not isinstance(buffers, list):
            raise ValueError('GLB buffers field must be a list')
        if buffers and isinstance(buffers[0], dict) and 'uri' not in buffers[0]:
            declared_bin = int(buffers[0].get('byteLength', 0))
            if bin_chunk_offset is None or bin_chunk_len < declared_bin:
                raise ValueError(
                    f'GLB BIN chunk shorter than buffers[0].byteLength ({bin_chunk_len} < {declared_bin})'
                )

        # Forbid all external URIs (http/https/file/relative); allow only inline data: URIs
        external_uris: list[dict[str, Any]] = []
        for section in ('buffers', 'images'):
            items = gltf_json.get(section) or []
            if not isinstance(items, list):
                errors.append(f'Section {section} must be a list')
                continue
            for idx, item in enumerate(items):
                if not isinstance(item, dict):
                    continue
                uri = item.get('uri')
                if isinstance(uri, str) and uri.strip():
                    if uri.startswith('data:'):
                        continue
                    parsed = urlparse(uri)
                    external_uris.append({
                        'section': section,
                        'index': idx,
                        'scheme': parsed.scheme or 'relative',
                    })
        if external_uris:
            raise ValueError(f'Refusing GLB with external URIs: {external_uris[:5]}')

        # Validate bufferViews bounds
        buffer_views = gltf_json.get('bufferViews') or []
        buf_lengths: list[int] = []
        for bidx, buf in enumerate(buffers):
            if not isinstance(buf, dict):
                buf_lengths.append(0)
                continue
            blen = int(buf.get('byteLength', 0))
            if bidx == 0 and 'uri' not in buf and bin_chunk_offset is not None:
                blen = min(blen, bin_chunk_len) if blen > 0 else bin_chunk_len
            elif isinstance(buf.get('uri'), str) and buf['uri'].startswith('data:') and ',' in buf['uri']:
                try:
                    decoded = base64.b64decode(buf['uri'].split(',', 1)[1], validate=False)
                    if blen > len(decoded):
                        errors.append(f'buffers[{bidx}].byteLength exceeds inline data URI length')
                    blen = len(decoded)
                except Exception:
                    errors.append(f'buffers[{bidx}] has invalid inline data URI')
            buf_lengths.append(blen)

        for bv_i, bv in enumerate(buffer_views):
            if not isinstance(bv, dict):
                errors.append(f'bufferViews[{bv_i}] is not an object')
                continue
            b_idx = bv.get('buffer')
            b_off = int(bv.get('byteOffset', 0))
            b_len = int(bv.get('byteLength', -1))
            if not isinstance(b_idx, int) or b_idx < 0 or b_idx >= len(buf_lengths):
                errors.append(f'bufferViews[{bv_i}] references invalid buffer index {b_idx}')
                continue
            if b_off < 0 or b_len < 0 or (b_off + b_len) > buf_lengths[b_idx]:
                errors.append(
                    f'bufferViews[{bv_i}] out of range ({b_off}..{b_off + b_len} > {buf_lengths[b_idx]})'
                )

        # Validate accessors & compute POSITION bbox if uncompressed float32 vec3 available
        accessors = gltf_json.get('accessors') or []
        for acc_i, acc in enumerate(accessors):
            if not isinstance(acc, dict):
                errors.append(f'accessors[{acc_i}] is not an object')
                continue
            bv_ref = acc.get('bufferView')
            if bv_ref is not None and (not isinstance(bv_ref, int) or bv_ref < 0 or bv_ref >= len(buffer_views)):
                errors.append(f'accessors[{acc_i}] references invalid bufferView {bv_ref}')
            cnt = int(acc.get('count', 0))
            if cnt <= 0:
                errors.append(f'accessors[{acc_i}] has non-positive count {cnt}')

        # Validate meshes / primitives / POSITION / UV0 / bounds
        meshes = gltf_json.get('meshes') or []
        if not isinstance(meshes, list) or len(meshes) == 0:
            raise ValueError('GLB contains no meshes')

        mesh_names: list[str] = []
        mesh_has_uv0: list[bool] = []
        total_primitives = 0
        position_primitives = 0
        pos_min: list[float] | None = None
        pos_max: list[float] | None = None

        for m_i, mesh in enumerate(meshes):
            if not isinstance(mesh, dict):
                errors.append(f'meshes[{m_i}] is not an object')
                continue
            mesh_names.append(str(mesh.get('name') or f'mesh_{m_i}'))
            prims = mesh.get('primitives') or []
            if not prims:
                errors.append(f'meshes[{m_i}] has no primitives')
            has_uv = False
            for p_i, prim in enumerate(prims):
                total_primitives += 1
                attrs = prim.get('attributes') if isinstance(prim, dict) else None
                if not isinstance(attrs, dict) or 'POSITION' not in attrs:
                    errors.append(f'meshes[{m_i}].primitives[{p_i}] missing POSITION attribute')
                    continue
                pos_idx = attrs['POSITION']
                if not isinstance(pos_idx, int) or pos_idx < 0 or pos_idx >= len(accessors):
                    errors.append(f'meshes[{m_i}].primitives[{p_i}] invalid POSITION accessor {pos_idx}')
                    continue
                position_primitives += 1
                acc = accessors[pos_idx]
                amin, amax = acc.get('min'), acc.get('max')
                if isinstance(amin, list) and len(amin) == 3 and isinstance(amax, list) and len(amax) == 3:
                    if pos_min is None:
                        pos_min = [float(x) for x in amin]
                        pos_max = [float(x) for x in amax]
                    else:
                        pos_min = [min(pos_min[k], float(amin[k])) for k in range(3)]
                        pos_max = [max(pos_max[k], float(amax[k])) for k in range(3)]
                if 'TEXCOORD_0' in attrs:
                    uv_idx = attrs['TEXCOORD_0']
                    if not isinstance(uv_idx, int) or uv_idx < 0 or uv_idx >= len(accessors):
                        errors.append(f'meshes[{m_i}].primitives[{p_i}] invalid TEXCOORD_0 accessor {uv_idx}')
                    else:
                        has_uv = True
                idx_acc = prim.get('indices')
                if idx_acc is not None and (not isinstance(idx_acc, int) or idx_acc < 0 or idx_acc >= len(accessors)):
                    errors.append(f'meshes[{m_i}].primitives[{p_i}] invalid indices accessor {idx_acc}')
            mesh_has_uv0.append(has_uv)

        if position_primitives == 0:
            raise ValueError('GLB meshes contain no valid POSITION primitives')

        images = gltf_json.get('images') or []
        image_details: list[dict[str, Any]] = []
        for i_idx, im_def in enumerate(images):
            if not isinstance(im_def, dict):
                continue
            rec: dict[str, Any] = {
                'index': i_idx,
                'name': im_def.get('name'),
                'mimeType': im_def.get('mimeType'),
                'source': 'unknown',
                'bytes': 0,
            }
            if 'bufferView' in im_def:
                bv_i = im_def['bufferView']
                if isinstance(bv_i, int) and 0 <= bv_i < len(buffer_views):
                    rec['source'] = 'bufferView'
                    rec['bytes'] = int(buffer_views[bv_i].get('byteLength', 0))
                else:
                    errors.append(f'images[{i_idx}] references invalid bufferView {bv_i}')
            elif isinstance(im_def.get('uri'), str) and im_def['uri'].startswith('data:') and ',' in im_def['uri']:
                rec['source'] = 'data_uri'
                try:
                    rec['bytes'] = len(base64.b64decode(im_def['uri'].split(',', 1)[1], validate=False))
                except Exception:
                    errors.append(f'images[{i_idx}] has invalid base64 data URI')
            image_details.append(rec)

    ext_used = list(gltf_json.get('extensionsUsed') or [])
    ext_req = list(gltf_json.get('extensionsRequired') or [])
    has_meshopt = ('EXT_meshopt_compression' in ext_used) or ('EXT_meshopt_compression' in ext_req)
    has_draco = ('KHR_draco_mesh_compression' in ext_used) or ('KHR_draco_mesh_compression' in ext_req)
    has_vrm1 = 'VRMC_vrm' in ext_used or 'VRMC_vrm' in (gltf_json.get('extensions') or {})
    has_vrm0 = 'VRM' in ext_used or 'VRM' in (gltf_json.get('extensions') or {})

    if not any(mesh_has_uv0):
        warnings.append('No TEXCOORD_0 (UV0) found on meshes; treat as geometry-only reference unless UVs are added.')
    elif not all(mesh_has_uv0):
        warnings.append('Only a subset of meshes carry TEXCOORD_0 (UV0).')
    if has_meshopt:
        warnings.append('Uses EXT_meshopt_compression; verify target importer supports meshopt.')
    if has_draco:
        warnings.append('Uses KHR_draco_mesh_compression; verify target importer supports Draco.')

    bbox_extents = (
        [round(pos_max[k] - pos_min[k], 5) for k in range(3)]
        if pos_min is not None and pos_max is not None
        else None
    )

    return {
        'ok': len(errors) == 0,
        'errors': errors,
        'warnings': warnings,
        'capability_level': 'executable',
        'scope_note': 'Self-contained glTF 2.0 container & structural preflight only; does not replace Blender visual or shading inspection.',
        'path': str(target),
        'bytes': size_bytes,
        'sha256': sha256,
        'version': version,
        'chunk_count': len(chunks),
        'chunks': chunks,
        'mesh_count': len(meshes),
        'primitive_count': total_primitives,
        'mesh_names': mesh_names[:40],
        'uv0_mesh_count': int(sum(1 for flag in mesh_has_uv0 if flag)),
        'all_meshes_have_uv0': all(mesh_has_uv0),
        'material_count': len(gltf_json.get('materials') or []),
        'skin_count': len(gltf_json.get('skins') or []),
        'node_count': len(gltf_json.get('nodes') or []),
        'image_count': len(images),
        'image_summary': image_details[:32],
        'extensions_used': ext_used,
        'extensions_required': ext_req,
        'has_meshopt': has_meshopt,
        'has_draco': has_draco,
        'vrm_extensions': {'vrm1': has_vrm1, 'vrm0': has_vrm0},
        'position_bounds_min': [round(x, 5) for x in pos_min] if pos_min is not None else None,
        'position_bounds_max': [round(x, 5) for x in pos_max] if pos_max is not None else None,
        'position_extents': bbox_extents,
        'external_uris': external_uris,
    }


def audit_quad_mesh_topology(
    name: str,
    verts_mm: np.ndarray,
    quads: np.ndarray,
    expected_open_loops: int | None = None,
) -> dict[str, Any]:
    """Executable topology audit on a pure-quad deformation cage mesh (coordinates in mm)."""
    v = np.asarray(verts_mm, dtype=np.float64)
    q = np.asarray(quads, dtype=np.int64)
    if v.ndim != 2 or v.shape[1] != 3 or len(v) == 0:
        raise ValueError(f'{name}: verts_mm must have shape (N, 3) with N > 0')
    if not np.all(np.isfinite(v)):
        raise ValueError(f'{name}: verts_mm contains NaN or infinite coordinates')
    if q.ndim != 2 or q.shape[1] != 4 or len(q) == 0:
        raise ValueError(f'{name}: quads must have shape (M, 4) with M > 0')

    n_v = int(len(v))
    n_q = int(len(q))
    out_of_range = int(np.sum((q < 0) | (q >= n_v)))
    if out_of_range > 0:
        return {
            'name': name,
            'n_verts': n_v,
            'n_quads': n_q,
            'out_of_range_indices': out_of_range,
            'passed': False,
        }

    # 1. Duplicate vertices (0.01 mm quantization)
    q_pos = np.round(v * 100.0).astype(np.int64)
    n_dup_v = int(n_v - len(np.unique(q_pos, axis=0)))

    # 2. Degenerate faces (duplicate vertex indices or area < 0.01 mm^2)
    deg_idx = 0
    deg_area = 0
    min_area = float('inf')
    p0 = v[q[:, 0]]
    p1 = v[q[:, 1]]
    p2 = v[q[:, 2]]
    p3 = v[q[:, 3]]
    areas = 0.5 * (
        np.linalg.norm(np.cross(p1 - p0, p2 - p0), axis=1)
        + np.linalg.norm(np.cross(p2 - p0, p3 - p0), axis=1)
    )
    for idx_f in range(n_q):
        row = q[idx_f]
        if len({int(row[0]), int(row[1]), int(row[2]), int(row[3])}) < 4:
            deg_idx += 1
            continue
        ar = float(areas[idx_f])
        if ar < min_area:
            min_area = ar
        if ar < 0.01:
            deg_area += 1

    # 3. Duplicate faces
    face_keys = {tuple(sorted(int(x) for x in row)) for row in q}
    n_dup_f = int(n_q - len(face_keys))

    # 4. Edge manifoldness, winding consistency & open boundary loop audit
    edge_counts: dict[tuple[int, int], int] = {}
    dir_edges: dict[tuple[int, int], int] = {}
    for row in q:
        r0, r1, r2, r3 = int(row[0]), int(row[1]), int(row[2]), int(row[3])
        for a, b in ((r0, r1), (r1, r2), (r2, r3), (r3, r0)):
            ek = (a, b) if a < b else (b, a)
            edge_counts[ek] = edge_counts.get(ek, 0) + 1
            dir_edges[(a, b)] = dir_edges.get((a, b), 0) + 1

    non_manifold_edges = sum(1 for c in edge_counts.values() if c > 2)
    boundary_edges = [e for e, c in edge_counts.items() if c == 1]
    winding_conflicts = sum(1 for c in dir_edges.values() if c > 1)

    adj: dict[int, list[int]] = {}
    for a, b in boundary_edges:
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    non_manifold_boundary_verts = sum(1 for nbrs in adj.values() if len(nbrs) != 2)

    visited: set[int] = set()
    n_loops = 0
    for node in adj:
        if node in visited:
            continue
        n_loops += 1
        stack = [node]
        while stack:
            cur = stack.pop()
            if cur in visited:
                continue
            visited.add(cur)
            for nb in adj[cur]:
                if nb not in visited:
                    stack.append(nb)

    loop_ok = True if expected_open_loops is None else (n_loops == int(expected_open_loops))
    passed = (
        out_of_range == 0
        and n_dup_v == 0
        and deg_idx == 0
        and deg_area == 0
        and n_dup_f == 0
        and non_manifold_edges == 0
        and winding_conflicts == 0
        and non_manifold_boundary_verts == 0
        and loop_ok
    )
    return {
        'name': name,
        'n_verts': n_v,
        'n_quads': n_q,
        'all_quads': True,
        'out_of_range_indices': out_of_range,
        'dup_verts': n_dup_v,
        'deg_idx_faces': deg_idx,
        'deg_area_faces': deg_area,
        'min_face_area_mm2': round(float(min_area), 3) if math.isfinite(min_area) else 0.0,
        'dup_faces': n_dup_f,
        'non_manifold_edges': non_manifold_edges,
        'winding_conflicts': winding_conflicts,
        'open_boundary_edges': len(boundary_edges),
        'open_boundary_loops': n_loops,
        'non_manifold_boundary_verts': non_manifold_boundary_verts,
        'expected_open_loops': expected_open_loops,
        'passed': passed,
    }


def loft_quad_rings(name: str, rings_mm: Any) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Loft ordered cross-section rings (n_rings >= 2, n_seg >= 3, 3) into an outward pure-quad shell."""
    if not isinstance(name, str) or not _SAFE_PART_NAME_RE.fullmatch(name.strip()):
        raise ValueError(f'Invalid cage part name (letters/digits/._- only): {name!r}')
    clean_name = name.strip()
    if not isinstance(rings_mm, (list, tuple, np.ndarray)) or len(rings_mm) < 2:
        raise ValueError('rings_mm must contain at least 2 cross-section rings')

    first_len = len(rings_mm[0]) if isinstance(rings_mm[0], (list, tuple, np.ndarray)) else 0
    if first_len < 3:
        raise ValueError(f'Each ring must contain at least 3 ordered 3D points; got {first_len}')
    for ri, ring in enumerate(rings_mm):
        if not isinstance(ring, (list, tuple, np.ndarray)) or len(ring) != first_len:
            raise ValueError(f'Ring {ri} point count does not match ring 0 ({first_len})')

    grid = np.asarray(rings_mm, dtype=np.float64)
    if grid.ndim != 3 or grid.shape[2] != 3:
        raise ValueError(f'rings_mm must have shape (n_rings, n_seg, 3); got {grid.shape}')
    if not np.all(np.isfinite(grid)):
        raise ValueError('rings_mm contains NaN or infinite coordinates')

    n_rings, n_seg, _ = grid.shape
    verts = grid.reshape(n_rings * n_seg, 3)
    quads = np.empty(((n_rings - 1) * n_seg, 4), dtype=np.int32)
    idx = 0
    for r in range(n_rings - 1):
        base0 = r * n_seg
        base1 = (r + 1) * n_seg
        for c in range(n_seg):
            c1 = (c + 1) % n_seg
            quads[idx] = (base0 + c, base0 + c1, base1 + c1, base1 + c)
            idx += 1

    # Orient outward relative to each band center
    centers = grid.mean(axis=1)
    dots: list[float] = []
    for r in range(n_rings - 1):
        cmid = 0.5 * (centers[r] + centers[r + 1])
        for c in range(n_seg):
            q = quads[r * n_seg + c]
            p0, p1, p2, p3 = verts[q[0]], verts[q[1]], verts[q[2]], verts[q[3]]
            fn = np.cross(p1 - p0, p3 - p0)
            fc = 0.25 * (p0 + p1 + p2 + p3) - cmid
            dots.append(float(np.dot(fn, fc)))
    flipped = False
    if dots and float(np.mean(dots)) < 0.0:
        quads = quads[:, [0, 3, 2, 1]].copy()
        flipped = True

    topo = audit_quad_mesh_topology(clean_name, verts, quads, expected_open_loops=2)
    topo['winding_flipped_to_outward'] = flipped
    if not topo['passed']:
        raise ValueError(f'Lofted cage topology failed audit: {topo}')
    return verts.astype(np.float32), quads.astype(np.int32), topo


def format_quad_obj_meters(name: str, verts_mm: np.ndarray, quads: np.ndarray) -> str:
    """Format a quad cage in meters as Wavefront OBJ ready for Blender import."""
    verts_m = np.asarray(verts_mm, dtype=np.float64) / 1000.0
    lines = [
        f'# OpenEdit Modeling Quad Cage (meters): {name}',
        f'o {name}',
    ]
    for x, y, z in verts_m:
        lines.append(f'v {x:.6f} {y:.6f} {z:.6f}')
    for a, b, c, d in np.asarray(quads, dtype=np.int64):
        lines.append(f'f {int(a) + 1} {int(b) + 1} {int(c) + 1} {int(d) + 1}')
    return '\n'.join(lines) + '\n'


def compute_curve_arc_and_kinks(
    pos: np.ndarray,
    offs: np.ndarray,
    *,
    kink_threshold_deg: float = 65.0,
    min_seg_m: float = 1e-4,
) -> dict[str, Any]:
    """Compute per-curve arc length and internal kink statistics (within-curve only)."""
    p = np.asarray(pos, dtype=np.float64)
    o = np.asarray(offs, dtype=np.int64)
    if p.ndim != 2 or p.shape[1] != 3 or len(p) == 0:
        raise ValueError('Curve positions must have shape (N, 3) with N > 0')
    if not np.all(np.isfinite(p)):
        raise ValueError('Curve positions contain NaN or infinite coordinates')
    if o.ndim != 1 or len(o) < 2:
        raise ValueError('Curve offsets must be 1D with length >= 2')
    if int(o[0]) != 0 or int(o[-1]) != len(p):
        raise ValueError(f'Curve offsets must start at 0 and end at {len(p)}; got {int(o[0])}..{int(o[-1])}')
    counts = np.diff(o)
    if np.any(counts < 2):
        raise ValueError('Every curve must have at least 2 points')

    nc = int(len(counts))
    n_pts = int(len(p))
    seg_v = np.zeros((n_pts, 3), dtype=np.float64)
    if n_pts > 1:
        seg_v[1:] = p[1:] - p[:-1]
    seg_v[o[:-1]] = 0.0
    seg_l = np.linalg.norm(seg_v, axis=1)
    csum = np.cumsum(seg_l)
    base = np.repeat(csum[o[:-1]], counts)
    arc = csum - base
    tot_len = arc[o[1:] - 1]

    is_root = np.zeros(n_pts, dtype=bool)
    is_root[o[:-1]] = True
    is_tip = np.zeros(n_pts, dtype=bool)
    is_tip[o[1:] - 1] = True
    internal = (~is_root) & (~is_tip)

    idx = np.flatnonzero(internal)
    pt_kink = np.zeros(n_pts, dtype=np.float64)
    cid = np.repeat(np.arange(nc, dtype=np.int32), counts)
    max_kink = np.zeros(nc, dtype=np.float64)
    kink_pts = 0
    kink_strands = 0

    if len(idx) > 0:
        l_prev = seg_l[idx]
        l_next = seg_l[idx + 1]
        valid = np.minimum(l_prev, l_next) > min_seg_m
        idx_v = idx[valid]
        if len(idx_v) > 0:
            du0 = seg_v[idx_v] / seg_l[idx_v, None]
            du1 = seg_v[idx_v + 1] / seg_l[idx_v + 1, None]
            angs = np.degrees(np.arccos(np.clip(np.sum(du0 * du1, axis=1), -1.0, 1.0)))
            pt_kink[idx_v] = angs
            np.maximum.at(max_kink, cid[idx_v], angs)
            over = angs > kink_threshold_deg
            kink_pts = int(np.sum(over))
            kink_strands = int(len(np.unique(cid[idx_v[over]]))) if kink_pts > 0 else 0

    return {
        'n_curves': nc,
        'n_points': n_pts,
        'tot_len_m': tot_len,
        'kink_points_gt65': kink_pts,
        'kink_strands_gt65': kink_strands,
        'kink_deg_p50_90_99': [round(float(x), 2) for x in np.percentile(max_kink, [50, 90, 99])],
        'len_mm_p10_50_90': [round(float(x), 2) for x in np.percentile(tot_len * 1000.0, [10, 50, 90])],
    }


def audit_hair_npz(
    input_npz: str | Path,
    baseline_npz: str | Path | None = None,
    *,
    max_endpoint_drift_mm: float = 0.05,
    max_shortened_pct: float = 10.0,
) -> dict[str, Any]:
    """Audit partitioned raw control curves and/or evaluated hair curves in NPZ format (allow_pickle=False)."""
    in_path = Path(input_npz).expanduser().resolve()
    if not in_path.is_file():
        raise FileNotFoundError(f'Hair NPZ not found: {in_path}')
    base_path = Path(baseline_npz).expanduser().resolve() if baseline_npz is not None else None
    if base_path is not None and not base_path.is_file():
        raise FileNotFoundError(f'Baseline hair NPZ not found: {base_path}')

    errors: list[str] = []
    warnings: list[str] = []
    raw_parts: dict[str, dict[str, Any]] = {}
    eval_parts: dict[str, dict[str, Any]] = {}

    with np.load(in_path, allow_pickle=False) as z_in:
        keys = set(z_in.files)
        raw_prefixes = sorted(k[:-len('__raw_pos')] for k in keys if k.endswith('__raw_pos'))
        eval_prefixes = sorted(k[:-len('__eval_pos')] for k in keys if k.endswith('__eval_pos'))
        if not raw_prefixes and not eval_prefixes:
            raise ValueError('NPZ contains neither <part>__raw_pos nor <part>__eval_pos curve arrays')

        base_ctx = np.load(base_path, allow_pickle=False) if base_path is not None else None
        try:
            base_keys = set(base_ctx.files) if base_ctx is not None else set()

            for pref in raw_prefixes:
                offs_k = f'{pref}__raw_offs'
                if offs_k not in keys:
                    errors.append(f'{pref}: missing {offs_k}')
                    continue
                pos = z_in[f'{pref}__raw_pos']
                offs = z_in[offs_k]
                try:
                    stats = compute_curve_arc_and_kinks(pos, offs)
                except ValueError as exc:
                    errors.append(f'{pref}: {exc}')
                    continue

                nc = stats['n_curves']
                p_rep: dict[str, Any] = {
                    'evidence_layer': 'control_curves',
                    'n_curves': nc,
                    'n_points': stats['n_points'],
                    'kink_points_gt65': stats['kink_points_gt65'],
                    'kink_strands_gt65': stats['kink_strands_gt65'],
                    'kink_deg_p50_90_99': stats['kink_deg_p50_90_99'],
                    'len_mm_p10_50_90': stats['len_mm_p10_50_90'],
                }
                if stats['kink_points_gt65'] > 0:
                    warnings.append(
                        f'{pref}: diagnostic detected {stats["kink_points_gt65"]} sharp kink points (>65 deg) '
                        f'across {stats["kink_strands_gt65"]} strands (inspect visually before smoothing).'
                    )

                cg_k = f'{pref}__raw_cg'
                cg_valid = False
                cg_arr = None
                if cg_k in keys:
                    cg_arr = np.asarray(z_in[cg_k], dtype=np.int64)
                    if cg_arr.ndim != 1 or len(cg_arr) != nc:
                        errors.append(f'{pref}: {cg_k} length {cg_arr.shape} != {nc}')
                    else:
                        oob = int(np.sum((cg_arr < 0) | (cg_arr >= nc)))
                        if oob > 0:
                            errors.append(f'{pref}: {oob} out-of-range clump guide indices in {cg_k}')
                            p_rep['guide_out_of_range'] = oob
                        else:
                            cg_valid = True
                            non_idem = int(np.sum(cg_arr[cg_arr] != cg_arr))
                            p_rep['guide_out_of_range'] = 0
                            p_rep['non_idempotent_guides'] = non_idem
                            p_rep['unique_guides'] = int(len(np.unique(cg_arr)))
                            if non_idem > 0:
                                errors.append(f'{pref}: {non_idem} non-idempotent guide links (cg[cg] != cg)')

                fg_k = f'{pref}__fringe_mask'
                if fg_k in keys:
                    fg = np.asarray(z_in[fg_k]).astype(bool)
                    if fg.ndim != 1 or len(fg) != nc:
                        errors.append(f'{pref}: {fg_k} length {fg.shape} != {nc}')
                    else:
                        p_rep['fringe_curves'] = int(np.sum(fg))
                        if cg_valid and cg_arr is not None:
                            cross_fg = int(np.sum(fg != fg[cg_arr]))
                            p_rep['cross_fringe_guide_links'] = cross_fg
                            if cross_fg > 0:
                                errors.append(f'{pref}: {cross_fg} guide links cross fringe_mask boundary')

                wisp_k = f'{pref}__a2_wisp'
                if wisp_k in keys:
                    wisp = np.asarray(z_in[wisp_k], dtype=np.float64)
                    if wisp.ndim != 1 or len(wisp) != nc:
                        errors.append(f'{pref}: {wisp_k} length {wisp.shape} != {nc}')
                    else:
                        w_cnt = int(np.sum(wisp > 0.5))
                        p_rep['wisp_curves'] = w_cnt
                        p_rep['wisp_pct'] = round(w_cnt / float(nc) * 100.0, 2)

                if base_ctx is not None:
                    b_pos_k, b_off_k = f'{pref}__raw_pos', f'{pref}__raw_offs'
                    if b_pos_k not in base_keys or b_off_k not in base_keys:
                        errors.append(f'{pref}: missing matching raw partition in baseline NPZ')
                    else:
                        b_pos = np.asarray(base_ctx[b_pos_k], dtype=np.float64)
                        b_offs = np.asarray(base_ctx[b_off_k], dtype=np.int64)
                        if b_pos.shape != np.asarray(pos).shape or not np.array_equal(b_offs, np.asarray(offs, dtype=np.int64)):
                            errors.append(f'{pref}: curve topology/offsets differ from baseline NPZ')
                        else:
                            b_stats = compute_curve_arc_and_kinks(b_pos, b_offs)
                            p64 = np.asarray(pos, dtype=np.float64)
                            o64 = np.asarray(offs, dtype=np.int64)
                            root_drift = float(np.linalg.norm(p64[o64[:-1]] - b_pos[o64[:-1]], axis=1).max() * 1000.0)
                            tip_drift = float(np.linalg.norm(p64[o64[1:] - 1] - b_pos[o64[1:] - 1], axis=1).max() * 1000.0)
                            ratios = stats['tot_len_m'] / np.maximum(b_stats['tot_len_m'], 1e-7)
                            min_ratio = float(ratios.min())
                            cutoff = 1.0 - (max_shortened_pct / 100.0)
                            gt_short = int(np.sum(ratios < cutoff))
                            p_rep['baseline_diff'] = {
                                'root_drift_max_mm': round(root_drift, 4),
                                'tip_drift_max_mm': round(tip_drift, 4),
                                'min_len_ratio': round(min_ratio, 4),
                                'shortened_over_10pct_curves': gt_short,
                                'kink_points_gt65_before': b_stats['kink_points_gt65'],
                                'kink_points_gt65_after': stats['kink_points_gt65'],
                            }
                            if root_drift > max_endpoint_drift_mm:
                                errors.append(f'{pref}: locked root drift {root_drift:.4f} mm > {max_endpoint_drift_mm} mm')
                            if tip_drift > max_endpoint_drift_mm:
                                errors.append(f'{pref}: locked tip drift {tip_drift:.4f} mm > {max_endpoint_drift_mm} mm')
                            if gt_short > 0:
                                errors.append(f'{pref}: {gt_short} curves shortened by >{max_shortened_pct:.0f}% vs baseline')

                raw_parts[pref] = p_rep

            for pref in eval_prefixes:
                offs_k = f'{pref}__eval_offs'
                if offs_k not in keys:
                    errors.append(f'{pref}: missing {offs_k}')
                    continue
                pos = z_in[f'{pref}__eval_pos']
                offs = z_in[offs_k]
                try:
                    stats = compute_curve_arc_and_kinks(pos, offs)
                except ValueError as exc:
                    errors.append(f'{pref} (eval): {exc}')
                    continue
                e_rep: dict[str, Any] = {
                    'evidence_layer': 'evaluated_curves',
                    'n_curves': stats['n_curves'],
                    'n_points': stats['n_points'],
                    'kink_points_gt65': stats['kink_points_gt65'],
                    'kink_strands_gt65': stats['kink_strands_gt65'],
                    'kink_deg_p50_90_99': stats['kink_deg_p50_90_99'],
                    'len_mm_p10_50_90': stats['len_mm_p10_50_90'],
                }
                ew_k = f'{pref}__eval_wisp'
                if ew_k in keys:
                    ew = np.asarray(z_in[ew_k], dtype=np.float64)
                    if ew.ndim == 1 and len(ew) == stats['n_curves']:
                        w_cnt = int(np.sum(ew > 0.5))
                        e_rep['wisp_curves'] = w_cnt
                        e_rep['wisp_pct'] = round(w_cnt / float(stats['n_curves']) * 100.0, 2)
                eval_parts[pref] = e_rep
        finally:
            if base_ctx is not None:
                base_ctx.close()

    return {
        'ok': len(errors) == 0,
        'errors': errors,
        'warnings': warnings,
        'capability_level': 'executable',
        'scope_note': (
            'Offline curve diagnostics only (control_curves vs evaluated_curves kept separate); '
            'does not replace Blender Geometry Nodes evaluation, accessory raycast collision checks, or multi-angle renders.'
        ),
        'input': str(in_path),
        'input_sha256': file_sha256(in_path),
        'baseline': str(base_path) if base_path is not None else None,
        'baseline_sha256': file_sha256(base_path) if base_path is not None else None,
        'total_raw_curves': sum(p['n_curves'] for p in raw_parts.values()),
        'total_eval_curves': sum(p['n_curves'] for p in eval_parts.values()),
        'raw_partitions': raw_parts,
        'eval_partitions': eval_parts,
    }


def validate_rig_spec(rig_spec: dict[str, Any]) -> dict[str, Any]:
    """Validate rig_spec.json bone hierarchy, lengths, deform flags, collections, and optional VRM1 mapping."""
    errors: list[str] = []
    if not isinstance(rig_spec, dict):
        raise ValueError('rig_spec.json must be a JSON object')
    bones = rig_spec.get('bones')
    if not isinstance(bones, list) or len(bones) == 0:
        raise ValueError('rig_spec.json must contain a non-empty bones list')

    arm_name = str(rig_spec.get('armature_name') or 'Character_Rig').strip()
    if not arm_name:
        errors.append('armature_name must be non-empty')

    bone_names: list[str] = []
    bone_map: dict[str, dict[str, Any]] = {}
    deform_bones: list[str] = []
    collections: set[str] = set()
    min_len_mm = float('inf')

    for idx, b in enumerate(bones):
        if not isinstance(b, dict):
            errors.append(f'bones[{idx}] is not an object')
            continue
        bname = str(b.get('name') or '').strip()
        if not bname:
            errors.append(f'bones[{idx}] missing name')
            continue
        if bname in bone_map:
            errors.append(f'Duplicate bone name: {bname}')
            continue
        bone_names.append(bname)
        bone_map[bname] = b

        for vec_key in ('head_mm', 'tail_mm', 'roll_z'):
            vec = b.get(vec_key)
            if not isinstance(vec, list) or len(vec) != 3 or not all(isinstance(x, (int, float)) and math.isfinite(x) for x in vec):
                errors.append(f'Bone {bname} has invalid 3D vector {vec_key}')
        if (
            isinstance(b.get('head_mm'), list) and len(b['head_mm']) == 3
            and isinstance(b.get('tail_mm'), list) and len(b['tail_mm']) == 3
        ):
            blen = float(np.linalg.norm(np.asarray(b['tail_mm'], dtype=np.float64) - np.asarray(b['head_mm'], dtype=np.float64)))
            if blen < 1e-3:
                errors.append(f'Bone {bname} has near-zero length ({blen:.6f} mm)')
            if blen < min_len_mm:
                min_len_mm = blen
        if isinstance(b.get('roll_z'), list) and len(b['roll_z']) == 3:
            if float(np.linalg.norm(np.asarray(b['roll_z'], dtype=np.float64))) < 1e-6:
                errors.append(f'Bone {bname} has zero roll_z axis')
        if bool(b.get('use_deform')):
            deform_bones.append(bname)
        col = str(b.get('collection') or 'Body').strip()
        if not col:
            errors.append(f'Bone {bname} has empty collection')
        else:
            collections.add(col)

    # Parent existence & cycle detection
    for bname, b in bone_map.items():
        parent = b.get('parent')
        if parent is None:
            continue
        if parent == bname:
            errors.append(f'Bone {bname} cannot be its own parent')
            continue
        if parent not in bone_map:
            errors.append(f'Bone {bname} references unknown parent {parent!r}')
            continue
        seen = {bname}
        cur = parent
        while cur is not None:
            if cur in seen:
                errors.append(f'Cycle detected in bone hierarchy involving {bname}')
                break
            seen.add(cur)
            cur = bone_map[cur].get('parent') if cur in bone_map else None

    if 'bone_names' in rig_spec and rig_spec['bone_names'] != bone_names:
        errors.append('rig_spec.bone_names does not match bones list order')
    if 'deform_bones' in rig_spec and rig_spec['deform_bones'] != deform_bones:
        errors.append('rig_spec.deform_bones does not match use_deform flags')
    if 'n_bones' in rig_spec and int(rig_spec['n_bones']) != len(bone_names):
        errors.append(f'rig_spec.n_bones ({rig_spec["n_bones"]}) != {len(bone_names)}')

    vrm1_map = rig_spec.get('vrm1_map')
    vrm1_count = 0
    if vrm1_map is not None:
        if not isinstance(vrm1_map, dict):
            errors.append('rig_spec.vrm1_map must be an object when present')
        else:
            vrm1_count = len(vrm1_map)
            used_targets: dict[str, str] = {}
            for vkey, target_bone in vrm1_map.items():
                if not isinstance(vkey, str) or not vkey.strip():
                    errors.append('vrm1_map contains empty slot key')
                if target_bone not in bone_map:
                    errors.append(f'vrm1_map[{vkey!r}] references unknown bone {target_bone!r}')
                elif target_bone in used_targets:
                    errors.append(f'vrm1_map maps both {used_targets[target_bone]!r} and {vkey!r} to {target_bone!r}')
                else:
                    used_targets[target_bone] = vkey
            if 'n_vrm1_mapped' in rig_spec and int(rig_spec['n_vrm1_mapped']) != vrm1_count:
                errors.append(f'rig_spec.n_vrm1_mapped ({rig_spec["n_vrm1_mapped"]}) != {vrm1_count}')
            bone_vrm = {b['vrm1']: b['name'] for b in bones if isinstance(b, dict) and b.get('vrm1')}
            if bone_vrm and bone_vrm != vrm1_map:
                errors.append('Per-bone vrm1 annotations do not match rig_spec.vrm1_map')

    return {
        'ok': len(errors) == 0,
        'errors': errors,
        'armature_name': arm_name,
        'n_bones': len(bone_names),
        'n_deform_bones': len(deform_bones),
        'n_vrm1_mapped': vrm1_count,
        'collections': sorted(collections),
        'min_bone_length_mm': round(min_len_mm, 3) if math.isfinite(min_len_mm) else 0.0,
        'bone_names': bone_names,
        'deform_mask': [bool(bone_map[bn].get('use_deform')) for bn in bone_names],
    }


def audit_sparse_weights(
    name: str,
    bidx: np.ndarray,
    qw: np.ndarray,
    n_bones: int,
    deform_mask: np.ndarray,
    *,
    orig_vid: np.ndarray | None = None,
    n_raw: int | None = None,
    n_vis: int | None = None,
    chunk_size: int = 200_000,
) -> tuple[dict[str, Any], np.ndarray]:
    """Chunked vectorized audit of packed (N, 4) sparse quantized skinning weights (sum == 1000)."""
    errors: list[str] = []
    bi = np.asarray(bidx)
    wt = np.asarray(qw)
    cov = np.zeros(n_bones, dtype=np.int64)

    if bi.ndim != 2 or wt.ndim != 2 or bi.shape != wt.shape or bi.shape[1] != 4 or bi.shape[0] == 0:
        errors.append(f'{name}: bidx/w must share shape (N, 4) with N > 0; got {bi.shape} / {wt.shape}')
        return {'name': name, 'ok': False, 'errors': errors}, cov
    if not np.issubdtype(bi.dtype, np.integer) or not np.issubdtype(wt.dtype, np.integer):
        errors.append(f'{name}: bidx and w must be integer arrays')
        return {'name': name, 'ok': False, 'errors': errors}, cov

    n_verts = int(bi.shape[0])
    if n_vis is not None and n_verts != int(n_vis):
        errors.append(f'{name}: vertex count {n_verts} != probe n_vis {n_vis}')

    if orig_vid is not None:
        ov = np.asarray(orig_vid)
        if ov.ndim != 1 or len(ov) != n_verts or not np.issubdtype(ov.dtype, np.integer):
            errors.append(f'{name}: orig_vid must be 1D int array of length {n_verts}')
        else:
            ov_min = int(ov.min())
            ov_max = int(ov.max())
            if ov_min < 0:
                errors.append(f'{name}: orig_vid contains negative index {ov_min}')
            if n_raw is not None and ov_max >= int(n_raw):
                errors.append(f'{name}: orig_vid max {ov_max} >= n_raw {n_raw}')
            if len(np.unique(ov)) != n_verts:
                errors.append(f'{name}: orig_vid contains duplicate vertex IDs')

    bad_neg_w = 0
    bad_sum = 0
    bad_sentinel = 0
    bad_oob_bone = 0
    bad_non_deform = 0
    bad_dup_slots = 0
    min_inf = 4
    max_inf = 0

    for start in range(0, n_verts, chunk_size):
        end = min(n_verts, start + chunk_size)
        b_c = bi[start:end].astype(np.int32, copy=False)
        w_c = wt[start:end].astype(np.int32, copy=False)

        bad_neg_w += int(np.sum(w_c < 0))
        sums = w_c.sum(axis=1)
        bad_sum += int(np.sum(sums != W_SCALE))

        zero_m = w_c == 0
        pos_m = w_c > 0
        bad_sentinel += int(np.sum(zero_m & (b_c != -1)))

        if np.any(pos_m):
            b_pos = b_c[pos_m]
            oob_m = (b_pos < 0) | (b_pos >= n_bones)
            bad_oob_bone += int(np.sum(oob_m))
            valid_b = b_pos[~oob_m]
            if len(valid_b) > 0:
                bad_non_deform += int(np.sum(~deform_mask[valid_b]))
                cov += np.bincount(valid_b, minlength=n_bones)

        # Check pairwise duplicate active bones across the 4 slots
        dup_row = np.zeros(end - start, dtype=bool)
        for c0 in range(4):
            for c1 in range(c0 + 1, 4):
                dup_row |= pos_m[:, c0] & pos_m[:, c1] & (b_c[:, c0] == b_c[:, c1])
        bad_dup_slots += int(np.sum(dup_row))

        inf_cnt = pos_m.sum(axis=1)
        min_inf = min(min_inf, int(inf_cnt.min()))
        max_inf = max(max_inf, int(inf_cnt.max()))

    if bad_neg_w:
        errors.append(f'{name}: {bad_neg_w} negative quantized weights')
    if bad_sum:
        errors.append(f'{name}: {bad_sum} rows do not sum to {W_SCALE}')
    if bad_sentinel:
        errors.append(f'{name}: {bad_sentinel} zero-weight slots do not use sentinel -1')
    if bad_oob_bone:
        errors.append(f'{name}: {bad_oob_bone} active bone indices out of [0, {n_bones})')
    if bad_non_deform:
        errors.append(f'{name}: {bad_non_deform} active weights reference non-deform bones')
    if bad_dup_slots:
        errors.append(f'{name}: {bad_dup_slots} vertices repeat the same bone across slots')

    rep = {
        'name': name,
        'ok': len(errors) == 0,
        'errors': errors,
        'n_verts': n_verts,
        'min_influences': min_inf,
        'max_influences': max_inf,
        'all_sum_exact_1000': bad_sum == 0,
        'dup_bone_slots': bad_dup_slots,
    }
    return rep, cov


def validate_work_rig_bundle(
    work_dir: str | Path,
    *,
    include_highres: bool = True,
) -> dict[str, Any]:
    """Recompute and verify rig_spec.json, cage_meshes.npz, cage_weights.npz, and optional high-res weights."""
    wdir = Path(work_dir).expanduser().resolve()
    if not wdir.is_dir():
        raise FileNotFoundError(f'Rig work directory not found: {wdir}')

    spec_fp = wdir / 'rig_spec.json'
    cages_fp = wdir / 'cage_meshes.npz'
    cw_fp = wdir / 'cage_weights.npz'
    for req_fp in (spec_fp, cages_fp, cw_fp):
        if not req_fp.is_file():
            raise FileNotFoundError(f'Missing required rig prep file: {req_fp.name}')

    rig_spec = json.loads(spec_fp.read_text(encoding='utf-8-sig'))
    spec_rep = validate_rig_spec(rig_spec)
    errors = list(spec_rep['errors'])

    # Optional expected open loops per cage from cage_topology_report.json
    expected_loops_map: dict[str, int] = {}
    topo_ref_fp = wdir / 'cage_topology_report.json'
    if topo_ref_fp.is_file():
        topo_ref = json.loads(topo_ref_fp.read_text(encoding='utf-8-sig'))
        for item in topo_ref.get('cages') or []:
            if isinstance(item, dict) and item.get('name') and item.get('expected_open_loops') is not None:
                expected_loops_map[str(item['name'])] = int(item['expected_open_loops'])

    deform_mask = np.asarray(spec_rep['deform_mask'], dtype=bool)
    n_bones = int(spec_rep['n_bones'])
    cage_reports: dict[str, Any] = {}
    cage_total_verts = 0
    cage_total_quads = 0

    with np.load(cages_fp, allow_pickle=False) as z_cm, np.load(cw_fp, allow_pickle=False) as z_cw:
        cm_keys = set(z_cm.files)
        cw_keys = set(z_cw.files)
        cage_names = sorted(k[:-len('__verts_mm')] for k in cm_keys if k.endswith('__verts_mm'))
        if not cage_names:
            errors.append('cage_meshes.npz contains no <cage>__verts_mm entries')

        for cname in cage_names:
            q_k = f'{cname}__quads'
            bi_k = f'{cname}__bidx'
            w_k = f'{cname}__w'
            if q_k not in cm_keys:
                errors.append(f'{cname}: missing {q_k} in cage_meshes.npz')
                continue
            if bi_k not in cw_keys or w_k not in cw_keys:
                errors.append(f'{cname}: missing {bi_k}/{w_k} in cage_weights.npz')
                continue

            v_mm = z_cm[f'{cname}__verts_mm']
            quads = z_cm[q_k]
            topo = audit_quad_mesh_topology(
                cname, v_mm, quads, expected_open_loops=expected_loops_map.get(cname)
            )
            if not topo['passed']:
                errors.append(f'{cname}: quad topology check failed')

            w_rep, _ = audit_sparse_weights(
                cname, z_cw[bi_k], z_cw[w_k], n_bones, deform_mask, n_vis=len(v_mm)
            )
            if not w_rep['ok']:
                errors.extend(w_rep['errors'])

            cage_total_verts += int(topo['n_verts'])
            cage_total_quads += int(topo['n_quads'])
            cage_reports[cname] = {'topology': topo, 'weights': w_rep}

    # Optional high-res packed weights & probe summary
    probe_fp = wdir / 'probe_summary.json'
    probe_skin: dict[str, Any] = {}
    if probe_fp.is_file():
        probe_doc = json.loads(probe_fp.read_text(encoding='utf-8-sig'))
        probe_skin = probe_doc.get('skin_export_summary') or {}

    highres_fp = wdir / 'weights_packed.npz'
    highres_checked = False
    highres_reports: dict[str, Any] = {}
    highres_total_verts = 0
    highres_cov = np.zeros(n_bones, dtype=np.int64)

    if include_highres and highres_fp.is_file():
        highres_checked = True
        with np.load(highres_fp, allow_pickle=False) as z_hr:
            hr_keys = set(z_hr.files)
            mesh_names = sorted(k[:-len('__bidx')] for k in hr_keys if k.endswith('__bidx'))
            if not mesh_names:
                errors.append('weights_packed.npz contains no <mesh>__bidx entries')
            for mname in mesh_names:
                w_k = f'{mname}__w'
                ov_k = f'{mname}__orig_vid'
                if w_k not in hr_keys or ov_k not in hr_keys:
                    errors.append(f'{mname}: missing {w_k} or {ov_k} in weights_packed.npz')
                    continue
                p_meta = probe_skin.get(mname) if isinstance(probe_skin, dict) else None
                n_raw = int(p_meta['n_raw']) if isinstance(p_meta, dict) and p_meta.get('n_raw') is not None else None
                n_vis = int(p_meta['n_vis']) if isinstance(p_meta, dict) and p_meta.get('n_vis') is not None else None
                m_rep, m_cov = audit_sparse_weights(
                    mname,
                    z_hr[f'{mname}__bidx'],
                    z_hr[w_k],
                    n_bones,
                    deform_mask,
                    orig_vid=z_hr[ov_k],
                    n_raw=n_raw,
                    n_vis=n_vis,
                )
                if not m_rep['ok']:
                    errors.extend(m_rep['errors'])
                highres_total_verts += int(m_rep.get('n_verts', 0))
                highres_cov += m_cov
                highres_reports[mname] = m_rep

    file_hashes = {
        'rig_spec.json': file_sha256(spec_fp),
        'cage_meshes.npz': file_sha256(cages_fp),
        'cage_weights.npz': file_sha256(cw_fp),
    }
    if highres_checked:
        file_hashes['weights_packed.npz'] = file_sha256(highres_fp)

    return {
        'ok': len(errors) == 0,
        'errors': errors,
        'capability_level': 'executable',
        'work_dir': str(wdir),
        'file_hashes': file_hashes,
        'rig_spec': {k: v for k, v in spec_rep.items() if k not in ('bone_names', 'deform_mask')},
        'cages': {
            'count': len(cage_reports),
            'total_verts': cage_total_verts,
            'total_quads': cage_total_quads,
            'expected_open_loops_checked': bool(expected_loops_map),
            'items': cage_reports,
        },
        'highres_weights': {
            'checked': highres_checked,
            'status': 'checked' if highres_checked else 'not_checked',
            'probe_summary_checked': bool(probe_skin) and highres_checked,
            'mesh_count': len(highres_reports),
            'total_verts': highres_total_verts,
            'covered_deform_bones': int(np.sum((highres_cov > 0) & deform_mask)) if highres_checked else 0,
            'items': highres_reports,
        },
    }
