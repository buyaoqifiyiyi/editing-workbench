"""Passive Blender Lab MCP adapter for building standalone editable quad-cage rig .blend samples.

Never launches Blender CLI, never executes external project scripts, never calls open_mainfile,
save_as_mainfile, or read_factory_settings, and always restores the user's active Blender session.
Invoke exclusively inside official Blender Lab MCP (`execute_blender_code`) via:
    runpy.run_path(str(script_path))['build_cage_rig'](work_dir, output_blend)
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import time
from typing import Any
import uuid

import numpy as np

_CLEANUP_COLLECTIONS = (
    'scenes',
    'objects',
    'collections',
    'meshes',
    'armatures',
    'materials',
    'node_groups',
)


def _load_geometry_helper():
    helper_path = Path(__file__).resolve().with_name('modeling_geometry.py')
    spec = importlib.util.spec_from_file_location('_openedit_modeling_geometry', str(helper_path))
    if spec is None or spec.loader is None:
        raise ImportError(f'Unable to load sibling modeling_geometry.py from {helper_path}')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _check_external_output_blend(output_blend: str | Path) -> Path:
    raw = Path(os.path.expandvars(str(output_blend))).expanduser()
    if not raw.is_absolute():
        raise ValueError(f'output_blend must be an absolute path: {output_blend}')
    target = raw.resolve()
    if target.suffix.lower() != '.blend':
        raise ValueError(f'output_blend must end with .blend: {target}')
    if target.exists() or target.is_symlink():
        raise FileExistsError(f'Refusing to overwrite existing .blend: {target}')

    runtime_root = Path(__file__).resolve().parents[1]
    protected = [runtime_root.parent]
    protected.extend(Path.home() / name / 'skills' for name in ('.codex', '.dsh', '.agents', '.gemini'))
    protected.append(Path.home() / '.gemini' / 'config' / 'skills')
    protected.append(Path.home() / '.gemini' / 'config' / 'plugins')
    protected.extend(parent / 'skills' for parent in runtime_root.parents if (parent / 'skills').is_dir())
    for root in protected:
        if target.is_relative_to(root.resolve()):
            raise ValueError(f'output_blend must be outside engine, skills, and plugins directories: {target}')
    return target


def _snapshot_session(bpy) -> dict[str, Any]:
    win = bpy.context.window
    sc = win.scene if win else None
    vl = win.view_layer if win else None
    active = vl.objects.active if vl else None
    selected = sorted(o.name for o in vl.objects if o.select_get()) if vl else []
    return {
        'scene': sc.name if sc else None,
        'filepath': bpy.data.filepath,
        'is_dirty': bool(bpy.data.is_dirty),
        'mode': str(bpy.context.mode),
        'active': active.name if active else None,
        'selected': selected,
        'scene_names': sorted(s.name for s in bpy.data.scenes),
        'object_names': sorted(o.name for o in bpy.data.objects),
    }


def _snapshot_ptrs(bpy) -> dict[str, set[int]]:
    return {
        cn: {db.as_pointer() for db in getattr(bpy.data, cn)}
        for cn in _CLEANUP_COLLECTIONS
        if hasattr(bpy.data, cn)
    }


def _cleanup_new_datablocks(bpy, pre_ptrs: dict[str, set[int]], warnings: list[str]) -> None:
    for cn in _CLEANUP_COLLECTIONS:
        if not hasattr(bpy.data, cn):
            continue
        coll = getattr(bpy.data, cn)
        keep = pre_ptrs.get(cn, set())
        for db in list(coll):
            if db.as_pointer() not in keep:
                try:
                    db.use_fake_user = False
                    coll.remove(db, do_unlink=True)
                except Exception as exc:
                    warnings.append(f'cleanup {cn}.{db.name}: {exc!r}')


def _write_packed_weights_fast(obj, bidx: np.ndarray, qw: np.ndarray, bone_names: list[str], w_scale: float) -> dict[str, Any]:
    active_bids = np.unique(bidx[qw > 0])
    total_writes = 0
    for bi in active_bids:
        bi_int = int(bi)
        bname = bone_names[bi_int]
        vg = obj.vertex_groups.get(bname)
        if vg is None:
            vg = obj.vertex_groups.new(name=bname)
        rows, cols = np.where((bidx == bi_int) & (qw > 0))
        ws = qw[rows, cols]
        order = np.argsort(ws)
        ws_s = ws[order]
        vids_s = rows[order]
        splits = np.flatnonzero(np.diff(ws_s)) + 1
        starts = np.concatenate([[0], splits])
        ends = np.concatenate([splits, [len(ws_s)]])
        for s_i, e_i in zip(starts, ends):
            vg.add(vids_s[s_i:e_i].tolist(), float(ws_s[s_i]) / w_scale, 'REPLACE')
            total_writes += int(e_i - s_i)
    return {'n_groups_written': int(len(active_bids)), 'total_assignments': total_writes}


def build_cage_rig(
    work_dir: str | Path,
    output_blend: str | Path,
    *,
    scene_name: str | None = None,
) -> dict[str, Any]:
    """Assemble and reload-verify a standalone editable quad-cage rig .blend in an isolated Blender scene."""
    import bpy  # noqa: PLC0415
    from mathutils import Vector  # noqa: PLC0415

    t0 = time.time()
    mg = _load_geometry_helper()
    wdir = Path(work_dir).expanduser().resolve()
    out_path = _check_external_output_blend(output_blend)

    # Validate inputs strictly before touching Blender
    bundle = mg.validate_work_rig_bundle(wdir, include_highres=False)
    if not bundle['ok']:
        raise ValueError(f'Rig work bundle failed validation: {bundle["errors"][:5]}')

    win = bpy.context.window
    if win is None or win.scene is None or win.view_layer is None:
        raise RuntimeError('Blender active window/scene/view_layer is required for safe isolated execution')
    if bpy.context.mode != 'OBJECT':
        raise RuntimeError(f'Refusing to run while Blender is in {bpy.context.mode}; switch to OBJECT mode first')

    rig_spec = json.loads((wdir / 'rig_spec.json').read_text(encoding='utf-8-sig'))
    bone_names = [b['name'] for b in rig_spec['bones']]

    pre_session = _snapshot_session(bpy)
    orig_sc = win.scene
    orig_vl = win.view_layer
    orig_active = orig_vl.objects.active
    orig_sel = [o for o in orig_vl.objects if o.select_get()]

    pre_ptrs = _snapshot_ptrs(bpy)
    cleanup_warnings: list[str] = []
    build_summary: dict[str, Any] = {}
    run_tag = uuid.uuid4().hex[:8]
    target_scene_name = (scene_name or f"{rig_spec.get('armature_name', 'Character_Rig')}_CageSample").strip()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_blend = out_path.with_name(f'.{out_path.stem}.{run_tag}.tmp.blend')

    try:
        sc = bpy.data.scenes.new(target_scene_name)
        win.scene = sc
        vl = sc.view_layers[0]
        win.view_layer = vl

        col_rig = bpy.data.collections.new('Modeling_Rig')
        sc.collection.children.link(col_rig)

        arm_data = bpy.data.armatures.new(str(rig_spec.get('armature_name') or 'Character_Rig'))
        arm_data.display_type = 'OCTAHEDRAL'
        arm_obj = bpy.data.objects.new(str(rig_spec.get('armature_name') or 'Character_Rig'), arm_data)
        col_rig.objects.link(arm_obj)
        arm_obj.show_in_front = True

        for o in vl.objects:
            o.select_set(False)
        vl.objects.active = arm_obj
        arm_obj.select_set(True)
        bpy.ops.object.mode_set(mode='EDIT')
        try:
            bcols = {}
            for b in rig_spec['bones']:
                cname = str(b.get('collection') or 'Body')
                if cname not in bcols:
                    bcols[cname] = arm_data.collections.new(cname)

            ebs = {}
            for b in rig_spec['bones']:
                eb = arm_data.edit_bones.new(b['name'])
                eb.head = Vector(b['head_mm']) / 1000.0
                eb.tail = Vector(b['tail_mm']) / 1000.0
                eb.use_deform = bool(b.get('use_deform', True))
                eb.align_roll(Vector(b['roll_z']))
                bcols[str(b.get('collection') or 'Body')].assign(eb)
                ebs[b['name']] = eb

            for b in rig_spec['bones']:
                parent_name = b.get('parent')
                if parent_name is not None:
                    eb = ebs[b['name']]
                    eb.parent = ebs[parent_name]
                    eb.use_connect = bool(b.get('use_connect', False))
        finally:
            bpy.ops.object.mode_set(mode='OBJECT')

        # Store VRM1 map as explicit metadata only (not live VRM plugin binding)
        vrm1_map = rig_spec.get('vrm1_map') or {}
        arm_data['openedit_modeling_role'] = 'editable_quad_cage_rig_sample'
        arm_data['openedit_vrm1_metadata_only'] = True
        arm_data['openedit_vrm1_map_count'] = len(vrm1_map)
        if vrm1_map:
            arm_data['openedit_vrm1_map_json'] = json.dumps(vrm1_map, ensure_ascii=False, sort_keys=True)

        col_cages = bpy.data.collections.new('Modeling_Deform_Cages')
        sc.collection.children.link(col_cages)

        cage_stats = {}
        with np.load(wdir / 'cage_meshes.npz', allow_pickle=False) as z_cm, np.load(wdir / 'cage_weights.npz', allow_pickle=False) as z_cw:
            cage_names = sorted(k[:-len('__verts_mm')] for k in z_cm.files if k.endswith('__verts_mm'))
            for cname in cage_names:
                vs_m = (z_cm[f'{cname}__verts_mm'].astype(np.float64) / 1000.0).tolist()
                qs = z_cm[f'{cname}__quads'].tolist()
                me = bpy.data.meshes.new(cname)
                me.from_pydata(vs_m, [], qs)
                me.update(calc_edges=True)
                co = bpy.data.objects.new(cname, me)
                col_cages.objects.link(co)
                co.parent = arm_obj
                co.parent_type = 'OBJECT'
                co.display_type = 'WIRE'
                co.hide_viewport = False
                co.hide_render = False
                wstat = _write_packed_weights_fast(
                    co, z_cw[f'{cname}__bidx'], z_cw[f'{cname}__w'], bone_names, float(mg.W_SCALE)
                )
                mod = co.modifiers.new('Armature_Rig', 'ARMATURE')
                mod.object = arm_obj
                mod.use_deform_preserve_volume = True
                cage_stats[cname] = {
                    'object_name': co.name,
                    'n_verts': len(me.vertices),
                    'n_quads': len(me.polygons),
                    **wstat,
                }

        for o in vl.objects:
            o.select_set(False)
        arm_obj.select_set(True)
        vl.objects.active = arm_obj
        vl.update()

        bpy.data.libraries.write(
            str(tmp_blend),
            {sc},
            path_remap='RELATIVE_ALL',
            fake_user=True,
            compress=True,
        )
        if not tmp_blend.is_file() or tmp_blend.stat().st_size < 1024:
            raise RuntimeError(f'Written temporary .blend is incomplete: {tmp_blend}')
        tmp_blend.rename(out_path)

        build_summary = {
            'scene_name': sc.name,
            'armature_name': arm_obj.name,
            'n_bones': len(arm_data.bones),
            'bone_collections': [c.name for c in arm_data.collections],
            'n_cages': len(cage_stats),
            'cages': cage_stats,
        }
    finally:
        if tmp_blend.exists():
            try:
                tmp_blend.unlink()
            except OSError:
                pass
        try:
            if bpy.context.mode != 'OBJECT':
                bpy.ops.object.mode_set(mode='OBJECT')
        except Exception as exc:
            cleanup_warnings.append(f'restore_mode: {exc!r}')
        try:
            win.scene = orig_sc
            win.view_layer = orig_vl
            for o in orig_vl.objects:
                o.select_set(o in orig_sel)
            orig_vl.objects.active = orig_active
        except Exception as exc:
            cleanup_warnings.append(f'restore_window: {exc!r}')
        _cleanup_new_datablocks(bpy, pre_ptrs, cleanup_warnings)

    # Independent reload verification from the newly written .blend
    reload_ptrs = _snapshot_ptrs(bpy)
    reload_summary: dict[str, Any] = {}
    try:
        with bpy.data.libraries.load(str(out_path), link=False) as (df, dt):
            dt.scenes = list(df.scenes[:1])
        loaded_scenes = [s for s in bpy.data.scenes if s.as_pointer() not in reload_ptrs['scenes']]
        if not loaded_scenes:
            raise RuntimeError('Reload verification failed: no scene loaded from written .blend')
        rsc = loaded_scenes[0]
        r_arms = [o for o in rsc.objects if o.type == 'ARMATURE']
        r_meshes = [o for o in rsc.objects if o.type == 'MESH']
        if len(r_arms) != 1:
            raise RuntimeError(f'Reload verification expected 1 armature, found {len(r_arms)}')
        rarm = r_arms[0]
        r_total_verts = sum(len(o.data.vertices) for o in r_meshes)
        r_total_polys = sum(len(o.data.polygons) for o in r_meshes)
        r_all_have_arm_mod = all(
            any(md.type == 'ARMATURE' and md.object == rarm and md.use_deform_preserve_volume for md in o.modifiers)
            for o in r_meshes
        )
        r_all_visible = all((not o.hide_viewport) and (not o.hide_render) for o in r_meshes)
        r_min_vgroups = min((len(o.vertex_groups) for o in r_meshes), default=0)
        reload_summary = {
            'ok': bool(
                len(rarm.data.bones) == build_summary['n_bones']
                and len(r_meshes) == build_summary['n_cages']
                and r_all_have_arm_mod
                and r_all_visible
                and r_min_vgroups > 0
            ),
            'scene_name': rsc.name,
            'object_count': len(rsc.objects),
            'n_bones': len(rarm.data.bones),
            'n_cages': len(r_meshes),
            'total_cage_verts': r_total_verts,
            'total_cage_quads': r_total_polys,
            'all_cages_have_armature_modifier': r_all_have_arm_mod,
            'all_cages_visible': r_all_visible,
            'min_vertex_groups_per_cage': r_min_vgroups,
            'vrm1_metadata_only': bool(rarm.data.get('openedit_vrm1_metadata_only', False)),
            'vrm1_metadata_count': int(rarm.data.get('openedit_vrm1_map_count', 0)),
        }
    finally:
        try:
            win.scene = orig_sc
            win.view_layer = orig_vl
            for o in orig_vl.objects:
                o.select_set(o in orig_sel)
            orig_vl.objects.active = orig_active
        except Exception as exc:
            cleanup_warnings.append(f'reload_restore_window: {exc!r}')
        _cleanup_new_datablocks(bpy, reload_ptrs, cleanup_warnings)

    post_session = _snapshot_session(bpy)
    exact_session = pre_session == post_session
    dirty_only = (
        {k: v for k, v in pre_session.items() if k != 'is_dirty'}
        == {k: v for k, v in post_session.items() if k != 'is_dirty'}
    )

    return {
        'ok': bool(reload_summary.get('ok') and not cleanup_warnings and dirty_only),
        'capability_level': 'executable',
        'sample_scope': 'Standalone editable weighted quad-cage rig .blend sample (not high-res character mesh or live VRM export).',
        'output_blend': str(out_path),
        'output_bytes': int(out_path.stat().st_size),
        'output_sha256': mg.file_sha256(out_path),
        'work_dir': str(wdir),
        'build': build_summary,
        'reload_verification': reload_summary,
        'user_session_preserved': exact_session,
        'dirty_only_diff': (not exact_session) and dirty_only,
        'cleanup_warnings': cleanup_warnings,
        'elapsed_sec': round(time.time() - t0, 2),
    }
