"""Pure open-source 3D character modeling workflow, asset inspection, hair diagnostics, quad-cage lofting, and rig verification."""
from __future__ import annotations

import argparse
from fractions import Fraction
import json
import math
from pathlib import Path
import shutil
import sys
from typing import Any

import numpy as np

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import file_hash  # noqa: E402
import modeling_geometry as mg  # noqa: E402
import runtime_common  # noqa: E402
import runtime_core as core  # noqa: E402
import runtime_paths  # noqa: E402

_MAX_JSON_BYTES = 32 * 1024 * 1024

WORKFLOW_STAGES: tuple[dict[str, Any], ...] = (
    {
        'stage': 1,
        'id': 'anchors_and_protection',
        'name_zh': '视觉锚点与源资产保护',
        'capability_level': 'reference',
        'inputs': ['定稿原设主图', '正/侧/背多视图', '原始 .blend 或基线资产'],
        'actions': ['确认身份特征与静息比例', '记录只读源资产 SHA-256 基线与第三方许可来源', '全部修改在独立副本进行'],
        'outputs': ['基线哈希清单', '许可与来源记录'],
        'gate': '源工程与现役基线 100% 零覆盖',
        'next': 'openedit modeling inspect --input <part.glb>',
    },
    {
        'stage': 2,
        'id': 'glb_ingest',
        'name_zh': '分件模型入库结构预检',
        'capability_level': 'executable',
        'inputs': ['头模 / 整衣身 / 服饰鞋帽分件 .glb 或 .vrm'],
        'actions': ['执行二进制 glTF 2.0 容器、分块、外链 URI、网格与 UV0/贴图自包含检查'],
        'outputs': ['GLB 结构与 SHA-256 核验回执'],
        'gate': '零外链 URI、零截断、包含有效 POSITION 网格（无 UV 仅作几何参考）',
        'next': '在隔离 Blender 场景合体并确认朝向、尺度与分层妆容打包',
    },
    {
        'stage': 3,
        'id': 'assembly_and_layers',
        'name_zh': '分体合体、遮罩隐藏与多层妆容核验',
        'capability_level': 'approximation',
        'inputs': ['核验通过的分件网格', '多层妆容贴图与光学遮罩'],
        'actions': ['用 Mask + Keep_* 保留顶点组隐藏旧部位', '分离鞋脚与刚性饰品', '沿 user_map() 可达图与嵌套节点组递归核查全部贴图打包'],
        'outputs': ['自包含静态合体 .blend（0 外链、0 外部缓存）'],
        'gate': '全部可达贴图与嵌套妆容层打包完成，受保护形态键完整保留',
        'next': '导出分区发丝 NPZ 并运行 openedit modeling groom',
    },
    {
        'stage': 4,
        'id': 'groom_and_headwear',
        'name_zh': '原生发丝梳理诊断与帽饰避让',
        'capability_level': 'executable',
        'inputs': ['分区原生曲线 NPZ（控制线 / 求值线）', '可选基线 NPZ'],
        'actions': ['区分主束与稀疏飞丝', '检查 >65° 急折、引导自洽 (cg[cg]==cg)、跨区链接与根尖/弧长保护', 'Blender 内显式切 XYZ 摆正帽饰并做求值子发射线碰撞与正侧露眼实渲'],
        'outputs': ['发丝离线诊断回执', '多角度实渲与重载审计'],
        'gate': '零越界/非自洽引导、锁定根尖 0 漂移、正侧与后背实渲无明显穿模',
        'next': '准备截面环 rings.json 并运行 openedit modeling loft',
    },
    {
        'stage': 5,
        'id': 'quad_cage_and_skinning',
        'name_zh': '分片四边面变形笼放样与平滑传权',
        'capability_level': 'executable',
        'inputs': ['截面环 rings.json', 'rig_spec.json / cage_meshes.npz / cage_weights.npz / 可选高模 weights_packed.npz'],
        'actions': ['放样开放式纯四边笼并验外向绕序与拓扑', '保留原三角高模并经真实三角邻接测地扩散平滑腋下/裙腰/指蹼', '重算骨架父链、笼拓扑与每行 4 槽千分和 1000 权重'],
        'outputs': ['cage.obj / cage_meshes.npz', 'rig-check 离线重算回执'],
        'gate': '零重顶/退化/非流形/反绕、每行精确千分和 1000、无非法或非变形骨引用',
        'next': '通过官方 Blender Lab MCP 隔离调用 modeling_blender.py::build_cage_rig 或装配完整工程',
    },
    {
        'stage': 6,
        'id': 'isolated_blender_rig_and_reload',
        'name_zh': '官方 Blender Lab 隔离装配与独立重载测试',
        'capability_level': 'executable',
        'inputs': ['通过 rig-check 的绑定工作目录'],
        'actions': ['仅在官方 Blender Lab MCP 新建隔离场景中生成骨架与带权笼架（或绑定高模）', '带 Mask 网格将 Armature 置于 Mask 后并开启体积保持', 'libraries.write 原子导出并独立重载核查静息漂移、12 项摆姿与用户现场零污染'],
        'outputs': ['独立可编辑 .blend（默认静息 A-pose，无永久 Action）', 'rig_build_report.json / rig_reload_check.json'],
        'gate': 'user_session_preserved=true、cleanup_warnings=[]、重载回执全过',
        'next': '分批渲染连续摆姿演示并运行 openedit modeling verify 与 openedit audit',
    },
    {
        'stage': 7,
        'id': 'demo_verify_and_human_review',
        'name_zh': '演示封装、严格解码与三层验收',
        'capability_level': 'executable',
        'inputs': ['交付 .blend', '可选原稿 .blend', '可选演示 .mp4 与回执'],
        'actions': ['核验原稿/交付工程/回执哈希一致', '对演示 MP4 做 ffprobe 计数与 ffmpeg -v error -xerror 严格全解码', '配合 openedit audit 与成片解码联系表目视复核，再交用户连续播片终审'],
        'outputs': ['三层分离验收回执（技术可运行 / 实物成效 / 人工审美待审）'],
        'gate': '技术回执与严格解码全过，切点无裁边，已知视觉局限与表演边界如实披露',
        'next': '若需真人级自然表演，另行立项推进动捕重定向、IK 锁地、重心转移与物理模拟（当前标为 reference）',
    },
)

CAPABILITY_MATRIX: dict[str, list[str]] = {
    'executable': [
        'openedit modeling workflow [--out <新外部目录>]',
        'openedit modeling inspect --input <本地 GLB/VRM>',
        'openedit modeling groom --input <NPZ> [--baseline <NPZ>]',
        'openedit modeling loft --input <rings.json> --out <新外部目录>',
        'openedit modeling rig-check --work <离线绑定目录>',
        'openedit modeling verify --work <目录> --blend <交付.blend> [--source <原稿.blend>] [--video <演示.mp4>]',
        'modeling_blender.py::build_cage_rig(work_dir, output_blend)（仅经官方 Blender Lab MCP 隔离调用）',
    ],
    'approximation': [
        '保留原三角高模 + 分片四边面传权笼（非整模全四边面重拓扑，改笼后需重传权重）',
        '参数化 FK 连续摆姿演示（仅验证骨骼权重能否正确带动，不代表真人自然表演）',
    ],
    'reference': [
        '真人动捕（BVH/FBX/视频动捕）重定向',
        '全身 IK 脚底锁地与防滑步、骨盆重心自动转移',
        '自动布料与长发物理碰撞模拟、面部表演控制器',
        '整模全四边面重拓扑、通用任意新角色全自动绑骨、VRM 文件正式导出',
    ],
}


def _blender_adapter_info() -> dict[str, str]:
    adapter_path = (_SCRIPTS_DIR / 'modeling_blender.py').resolve()
    return {
        'path': str(adapter_path),
        'entry': 'build_cage_rig(work_dir, output_blend)',
        'official_mcp_snippet': (
            "import runpy; result = runpy.run_path(r'<modeling_blender.py>')"
            "['build_cage_rig'](r'<work_dir>', r'<new_external_output.blend>')"
        ),
        'safety_note': (
            'Invoke strictly inside official Blender Lab MCP (execute_blender_code) in OBJECT mode; '
            'never launch Blender CLI or call open_mainfile/save_as_mainfile/read_factory_settings.'
        ),
    }


def _prepare_new_external_dir(raw_out: str, label: str = '--out') -> Path:
    abs_out = Path(raw_out).expanduser().resolve()
    safe_dir = runtime_paths.external_directory(str(abs_out), label)
    if safe_dir.exists() or safe_dir.is_symlink():
        raise FileExistsError(f'Output directory already exists; choose a fresh directory: {safe_dir}')
    return safe_dir


def _sample_cylinder_rings() -> dict[str, Any]:
    """Generate a clean synthetic 3-ring open-ended tube example for new character onboarding."""
    n_seg = 12
    rings = []
    for z_mm, rx, ry in ((900.0, 120.0, 90.0), (1050.0, 112.0, 84.0), (1200.0, 128.0, 94.0)):
        ring = []
        for idx in range(n_seg):
            ang = 2.0 * math.pi * idx / n_seg
            ring.append([round(rx * math.sin(ang), 3), round(-ry * math.cos(ang), 3), z_mm])
        rings.append(ring)
    return {
        'example_only': True,
        'note': '示例截面环（毫米），请按目标角色实际人体截面坐标替换后再放样。',
        'name': 'Sample_Cage_Torso',
        'rings_mm': rings,
    }


def cmd_workflow(args: argparse.Namespace) -> dict[str, Any]:
    out_dir_raw = getattr(args, 'out', None)
    payload: dict[str, Any] = {
        'status': 'passed',
        'operation': 'modeling',
        'subcommand': 'workflow',
        'capability_level': 'executable',
        'guides': {
            'primary': 'reference/character-modeling',
            'case_study': 'reference/cases/character-modeling-a2',
            'related_boundaries': {
                'whitebox_previs': 'reference/whitebox-mannequin',
                'blender_headless_overlays': 'reference/blender',
                'live2d_2d_avatar': 'reference/mesh-avatar',
            },
        },
        'stages': list(WORKFLOW_STAGES),
        'capabilities': CAPABILITY_MATRIX,
        'blender_adapter': _blender_adapter_info(),
        'performance_boundary_note': (
            '当前已验证流程覆盖资产预检、发丝诊断、纯四边笼放样、稀疏权重重算与纯手动 FK 绑骨；'
            'FK 演示通过不等于真人自然表演（如用户反馈 A2 样片偏僵硬）。'
            '重心先转移、骨盆位移、脚底 IK 锁地、肩胯反向联动、发裙真实物理与呼吸/眼神微表演均标为待验证参考项。'
        ),
        'scaffold': None,
    }

    if out_dir_raw:
        out_dir = _prepare_new_external_dir(out_dir_raw, '--out')
        created = False
        try:
            out_dir.mkdir(parents=True, exist_ok=False)
            created = True
            checklist_fp = out_dir / 'workflow_checklist.json'
            rings_fp = out_dir / 'sample_rings.json'
            cmds_fp = out_dir / 'README_commands.txt'

            checklist = {
                'schema': 'openedit.modeling.checklist.v1',
                'example_starter': True,
                'stages': [
                    {
                        'stage': st['stage'],
                        'id': st['id'],
                        'name_zh': st['name_zh'],
                        'capability_level': st['capability_level'],
                        'status': 'not_started',
                        'gate': st['gate'],
                    }
                    for st in WORKFLOW_STAGES
                ],
                'three_layer_verdict': {
                    'technical_runnable': 'not_started',
                    'visible_artifacts_checked': 'not_started',
                    'human_aesthetic_and_acting': 'pending_user_review',
                },
            }
            runtime_common.write_json_atomic(checklist_fp, checklist)
            runtime_common.write_json_atomic(rings_fp, _sample_cylinder_rings())
            cmds_fp.write_text(
                '\n'.join([
                    '# OpenEdit 3D 角色建模插件起步命令示例（按需替换为您自己的外部路径）',
                    'openedit modeling workflow',
                    'openedit modeling inspect --input "<绝对路径/角色部件.glb>"',
                    'openedit modeling groom --input "<绝对路径/hair_curves.npz>" --baseline "<绝对路径/baseline_hair.npz>"',
                    f'openedit modeling loft --input "{rings_fp}" --out "<新的外部输出目录/cage_out>"',
                    'openedit modeling rig-check --work "<离线绑定工作目录>"',
                    'openedit modeling verify --work "<离线绑定工作目录>" --blend "<交付.blend>" --video "<演示.mp4>"',
                ]) + '\n',
                encoding='utf-8',
            )
            payload['scaffold'] = {
                'out_dir': str(out_dir),
                'files': [str(checklist_fp), str(rings_fp), str(cmds_fp)],
                'note': '已生成未开工起步清单与示例 rings.json（不含已完成假标记）。',
            }
        except BaseException:
            if created and out_dir.exists():
                shutil.rmtree(out_dir, ignore_errors=True)
            raise
    return payload


def cmd_inspect(args: argparse.Namespace) -> dict[str, Any]:
    res = mg.validate_glb_container(args.input)
    return {
        'status': 'passed' if res['ok'] else 'failed',
        'operation': 'modeling',
        'subcommand': 'inspect',
        **res,
    }


def cmd_groom(args: argparse.Namespace) -> dict[str, Any]:
    res = mg.audit_hair_npz(args.input, getattr(args, 'baseline', None))
    return {
        'status': 'passed' if res['ok'] else 'failed',
        'operation': 'modeling',
        'subcommand': 'groom',
        **res,
    }


def cmd_loft(args: argparse.Namespace) -> dict[str, Any]:
    in_path = Path(args.input).expanduser().resolve()
    if not in_path.is_file():
        raise FileNotFoundError(f'Rings JSON not found: {in_path}')
    out_dir = _prepare_new_external_dir(args.out, '--out')
    if in_path == out_dir or out_dir in in_path.parents:
        raise ValueError(f'--out cannot overwrite or wrap --input path: {out_dir}')

    doc = core.read_json(in_path, unique_keys=True, max_bytes=_MAX_JSON_BYTES)
    if not isinstance(doc, dict):
        raise ValueError('rings.json root must be an object with {name, rings_mm}')
    name = doc.get('name')
    rings_mm = doc.get('rings_mm')
    verts_mm, quads, topo = mg.loft_quad_rings(name, rings_mm)
    clean_name = str(name).strip()

    created = False
    try:
        out_dir.mkdir(parents=True, exist_ok=False)
        created = True
        obj_fp = out_dir / 'cage.obj'
        npz_fp = out_dir / 'cage_meshes.npz'
        rep_fp = out_dir / 'loft_report.json'

        obj_fp.write_text(mg.format_quad_obj_meters(clean_name, verts_mm, quads), encoding='utf-8')
        np.savez(
            npz_fp,
            **{
                f'{clean_name}__verts_mm': verts_mm,
                f'{clean_name}__quads': quads,
            },
        )
        rep = {
            'status': 'passed',
            'operation': 'modeling',
            'subcommand': 'loft',
            'capability_level': 'executable',
            'scope_note': 'Standalone editable pure-quad deformation cage (meters in OBJ, mm in NPZ); does not auto-retopologize high-res meshes.',
            'input': str(in_path),
            'input_sha256': file_hash.sha256(in_path),
            'name': clean_name,
            'topology': topo,
            'outputs': {
                'obj': str(obj_fp),
                'obj_sha256': file_hash.sha256(obj_fp),
                'npz': str(npz_fp),
                'npz_sha256': file_hash.sha256(npz_fp),
                'report': str(rep_fp),
            },
        }
        runtime_common.write_json_atomic(rep_fp, rep)
        return rep
    except BaseException:
        if created and out_dir.exists():
            shutil.rmtree(out_dir, ignore_errors=True)
        raise


def cmd_rig_check(args: argparse.Namespace) -> dict[str, Any]:
    res = mg.validate_work_rig_bundle(args.work, include_highres=True)
    return {
        'status': 'passed' if res['ok'] else 'failed',
        'operation': 'modeling',
        'subcommand': 'rig-check',
        **res,
        'blender_adapter': _blender_adapter_info(),
    }


def _probe_and_strict_decode_video(video_path: Path) -> dict[str, Any]:
    ffprobe = core.tool('ffprobe')
    ffmpeg = core.tool('ffmpeg')
    pr = core.run([
        ffprobe, '-v', 'error', '-count_frames',
        '-show_entries', 'stream=codec_name,codec_type,width,height,r_frame_rate,pix_fmt,nb_read_frames:format=duration',
        '-of', 'json', str(video_path),
    ], timeout=120)
    pdata = json.loads(pr.stdout)
    streams = pdata.get('streams') or []
    vstreams = [s for s in streams if s.get('codec_type') == 'video']
    astreams = [s for s in streams if s.get('codec_type') == 'audio']
    if len(vstreams) != 1:
        raise ValueError(f'Expected 1 video stream, found {len(vstreams)}')
    vs = vstreams[0]
    raw_rate = str(vs.get('r_frame_rate') or '0/1')
    fps_val = float(Fraction(raw_rate)) if '/' in raw_rate else float(raw_rate)
    dur_val = float((pdata.get('format') or {}).get('duration') or 0.0)
    n_frames = int(vs.get('nb_read_frames') or 0)

    dec_ok = False
    dec_err = ''
    try:
        dec = core.run([ffmpeg, '-v', 'error', '-xerror', '-nostdin', '-i', str(video_path), '-f', 'null', '-'], timeout=180)
        dec_ok = (dec.stderr.strip() == '')
        if not dec_ok:
            dec_err = dec.stderr.strip()[:400]
    except ValueError as exc:
        dec_ok = False
        dec_err = str(exc)[:400]

    return {
        'codec_name': vs.get('codec_name'),
        'width': int(vs.get('width') or 0),
        'height': int(vs.get('height') or 0),
        'r_frame_rate': raw_rate,
        'fps': round(fps_val, 4),
        'pix_fmt': vs.get('pix_fmt'),
        'nb_read_frames': n_frames,
        'duration_sec': round(dur_val, 4),
        'audio_streams': len(astreams),
        'ffmpeg_decode_ok': dec_ok,
        'ffmpeg_decode_error': dec_err or None,
    }


def cmd_verify(args: argparse.Namespace) -> dict[str, Any]:
    wdir = Path(args.work).expanduser().resolve()
    blend_path = Path(args.blend).expanduser().resolve()
    source_path = Path(args.source).expanduser().resolve() if getattr(args, 'source', None) else None
    video_path = Path(args.video).expanduser().resolve() if getattr(args, 'video', None) else None

    if not wdir.is_dir():
        raise FileNotFoundError(f'Work directory not found: {wdir}')
    if not blend_path.is_file():
        raise FileNotFoundError(f'Delivery .blend not found: {blend_path}')
    if source_path is not None and not source_path.is_file():
        raise FileNotFoundError(f'Source .blend not found: {source_path}')
    if video_path is not None and not video_path.is_file():
        raise FileNotFoundError(f'Delivery video not found: {video_path}')

    errors: list[str] = []
    warnings: list[str] = []

    rig_bundle = mg.validate_work_rig_bundle(wdir, include_highres=True)
    if not rig_bundle['ok']:
        errors.extend(f'rig_bundle: {e}' for e in rig_bundle['errors'])

    blend_sha = file_hash.sha256(blend_path)
    source_sha = file_hash.sha256(source_path) if source_path is not None else None

    # 1. rig_build_report.json (strictly relative to wdir; never follow paths inside JSON)
    build_fp = wdir / 'rig_build_report.json'
    build_summary: dict[str, Any] = {'present': build_fp.is_file()}
    if not build_fp.is_file():
        errors.append('Missing rig_build_report.json in work directory')
    else:
        brep = core.read_json(build_fp, max_bytes=_MAX_JSON_BYTES)
        build_summary.update({
            'ok': bool(brep.get('ok')),
            'out_blend_sha256_match': brep.get('out_blend_sha256') == blend_sha,
            'src_sha256_match': (brep.get('src_sha256') == source_sha) if source_sha is not None else 'not_checked',
            'user_session_preserved': bool(brep.get('user_session_preserved')),
            'cleanup_warnings_count': len(brep.get('cleanup_warnings') or []),
        })
        if not brep.get('ok'):
            errors.append('rig_build_report.json reports ok != true')
        if brep.get('out_blend_sha256') != blend_sha:
            errors.append('rig_build_report.json out_blend_sha256 does not match delivery .blend')
        if source_sha is not None and brep.get('src_sha256') != source_sha:
            errors.append('rig_build_report.json src_sha256 does not match --source .blend')
        if not brep.get('user_session_preserved'):
            errors.append('rig_build_report.json user_session_preserved is false')
        if brep.get('cleanup_warnings'):
            errors.append(f'rig_build_report.json has non-empty cleanup_warnings ({len(brep["cleanup_warnings"])})')

    # 2. rig_reload_check.json
    reload_fp = wdir / 'rig_reload_check.json'
    reload_summary: dict[str, Any] = {'present': reload_fp.is_file()}
    expected_bones = int(rig_bundle['rig_spec']['n_bones'])
    expected_vrm1 = int(rig_bundle['rig_spec']['n_vrm1_mapped'])
    if not reload_fp.is_file():
        errors.append('Missing rig_reload_check.json in work directory')
    else:
        rrep = core.read_json(reload_fp, max_bytes=_MAX_JSON_BYTES)
        vrm = rrep.get('vrm1_reload') if isinstance(rrep.get('vrm1_reload'), dict) else {}
        pose_tests = rrep.get('pose_tests') if isinstance(rrep.get('pose_tests'), dict) else {}
        reload_summary.update({
            'all_checks_passed': bool(rrep.get('all_checks_passed')),
            'failed_checks': list(rrep.get('failed_checks') or []),
            'blend_sha256_match': rrep.get('blend_sha256') == blend_sha,
            'user_session_preserved': bool(rrep.get('user_session_preserved')),
            'cleanup_warnings_count': len(rrep.get('cleanup_warnings') or []),
            'images_count': rrep.get('images_count'),
            'images_all_packed': bool(rrep.get('images_all_packed')),
            'linked_libraries_count': len(rrep.get('linked_libraries') or []),
            'cache_files_count': len(rrep.get('cache_files') or []),
            'n_bones': rrep.get('n_bones'),
            'cages_ok': bool(rrep.get('cages_ok')),
            'pose_tests_count': len(pose_tests),
            'pose_test_names': sorted(pose_tests.keys()),
            'vrm1_reload': {
                'present': bool(vrm.get('present')),
                'mapped_match_count': vrm.get('mapped_match_count'),
                'expected_mapped': vrm.get('expected_mapped'),
                'bones_are_correctly_assigned': bool(vrm.get('bones_are_correctly_assigned')),
                'error_count': len(vrm.get('error_messages') or []),
            },
        })
        if not rrep.get('all_checks_passed'):
            errors.append(f'rig_reload_check.json failed: {rrep.get("failed_checks")}')
        if rrep.get('blend_sha256') != blend_sha:
            errors.append('rig_reload_check.json blend_sha256 does not match delivery .blend')
        if not rrep.get('user_session_preserved'):
            errors.append('rig_reload_check.json user_session_preserved is false')
        if rrep.get('cleanup_warnings'):
            errors.append('rig_reload_check.json has non-empty cleanup_warnings')
        if not rrep.get('images_all_packed'):
            errors.append('rig_reload_check.json reports unpacked images')
        if rrep.get('linked_libraries'):
            errors.append('rig_reload_check.json reports external linked_libraries')
        if rrep.get('cache_files'):
            errors.append('rig_reload_check.json reports external cache_files')
        if rrep.get('n_bones') != expected_bones:
            errors.append(f'rig_reload_check.json n_bones ({rrep.get("n_bones")}) != rig_spec ({expected_bones})')
        if not rrep.get('cages_ok'):
            errors.append('rig_reload_check.json cages_ok is false')
        if expected_vrm1 > 0:
            if (
                not vrm.get('present')
                or vrm.get('mapped_match_count') != vrm.get('expected_mapped')
                or vrm.get('mapped_match_count') != expected_vrm1
                or not vrm.get('bones_are_correctly_assigned')
                or vrm.get('error_messages')
            ):
                errors.append(f'rig_reload_check.json vrm1_reload check failed: {vrm}')
        if len(pose_tests) == 0:
            errors.append('rig_reload_check.json has no pose_tests entries')

    # 3. Optional final_rig_verification.json cross-check (relative to wdir only)
    final_ver_fp = wdir / 'final_rig_verification.json'
    final_ver_summary: dict[str, Any] | str = 'not_checked'
    if final_ver_fp.is_file():
        fver = core.read_json(final_ver_fp, max_bytes=_MAX_JSON_BYTES)
        final_ver_summary = {
            'all_passed': bool(fver.get('all_passed')),
            'out_blend_sha256_match': fver.get('out_blend_sha256') == blend_sha,
            'baseline_44_ok': fver.get('baseline_44_ok'),
            'errors_count': len(fver.get('errors') or []),
        }
        if not fver.get('all_passed'):
            errors.append('final_rig_verification.json reports all_passed != true')
        if fver.get('out_blend_sha256') != blend_sha:
            errors.append('final_rig_verification.json out_blend_sha256 mismatch')

    # 4. Optional video strict decode + receipt + manifest + OpenEdit audit cross-check
    video_summary: dict[str, Any] | str = 'not_checked'
    if video_path is not None:
        v_sha = file_hash.sha256(video_path)
        probe_res = _probe_and_strict_decode_video(video_path)
        if not probe_res['ffmpeg_decode_ok']:
            errors.append(f'Video strict decode failed: {probe_res.get("ffmpeg_decode_error")}')

        vdir = wdir / 'video'
        vrec_fp = vdir / 'video_receipt.json'
        man_fp = vdir / 'frames_manifest.json'
        audit_fp = vdir / 'audit-v1' / 'audit-report.json'

        vrec_info: dict[str, Any] | str = 'not_checked'
        if vrec_fp.is_file():
            vrec = core.read_json(vrec_fp, max_bytes=_MAX_JSON_BYTES)
            res_pair = vrec.get('resolution')
            vrec_info = {
                'mp4_sha256_match': vrec.get('mp4_sha256') == v_sha,
                'blend_sha256_match': vrec.get('blend_sha256') == blend_sha,
                'fps_match': abs(float(vrec.get('fps') or 0) - probe_res['fps']) < 0.05,
                'frames_match': int(vrec.get('n_frames') or 0) == probe_res['nb_read_frames'],
                'resolution_match': res_pair == [probe_res['width'], probe_res['height']],
                'duration_match': abs(float(vrec.get('duration_sec') or 0) - probe_res['duration_sec']) < 0.05,
                'receipt_ffmpeg_decode_ok': bool(vrec.get('ffmpeg_decode_ok')),
                'receipt_openedit_audit_ok': bool(vrec.get('openedit_audit_ok')),
            }
            for k_ok, passed in vrec_info.items():
                if not passed:
                    errors.append(f'video_receipt.json mismatch on {k_ok}')
        else:
            errors.append('Missing work/video/video_receipt.json while --video was supplied')

        man_info: dict[str, Any] | str = 'not_checked'
        if man_fp.is_file():
            man = core.read_json(man_fp, max_bytes=_MAX_JSON_BYTES)
            man_info = {
                'blend_sha256_match': man.get('blend_sha256') == blend_sha,
                'fps_match': abs(float(man.get('fps') or 0) - probe_res['fps']) < 0.05,
                'frames_match': int(man.get('total_frames') or 0) == probe_res['nb_read_frames'],
                'resolution_match': [man.get('rx'), man.get('ry')] == [probe_res['width'], probe_res['height']],
            }
            for k_ok, passed in man_info.items():
                if not passed:
                    errors.append(f'frames_manifest.json mismatch on {k_ok}')
        else:
            warnings.append('work/video/frames_manifest.json not present; skipped manifest cross-check')

        audit_info: dict[str, Any] | str = 'not_checked'
        if audit_fp.is_file():
            aud = core.read_json(audit_fp, max_bytes=_MAX_JSON_BYTES)
            exp_probe = aud.get('export_probe') if isinstance(aud.get('export_probe'), dict) else {}
            rgate = aud.get('review_gate') if isinstance(aud.get('review_gate'), dict) else {}
            audit_info = {
                'status': aud.get('status'),
                'export_sha256_match': exp_probe.get('sha256') == v_sha,
                'pass_gate': bool(rgate.get('pass_gate')),
                'flagged_seconds': list(rgate.get('flagged_seconds') or []),
            }
            if aud.get('status') != 'passed' or not rgate.get('pass_gate'):
                errors.append('work/video/audit-v1/audit-report.json did not pass')
            if exp_probe.get('sha256') != v_sha:
                errors.append('audit-report.json export_probe.sha256 does not match --video')
        else:
            warnings.append('work/video/audit-v1/audit-report.json not present; run `openedit audit` for full video QC')

        video_summary = {
            'path': str(video_path),
            'bytes': int(video_path.stat().st_size),
            'sha256': v_sha,
            'probe': probe_res,
            'video_receipt': vrec_info,
            'frames_manifest': man_info,
            'openedit_audit': audit_info,
        }

    ok = len(errors) == 0
    return {
        'status': 'passed' if ok else 'failed',
        'operation': 'modeling',
        'subcommand': 'verify',
        'capability_level': 'executable',
        'ok': ok,
        'errors': errors,
        'warnings': warnings,
        'blend': {
            'path': str(blend_path),
            'bytes': int(blend_path.stat().st_size),
            'sha256': blend_sha,
        },
        'source_check': (
            {'status': 'checked', 'path': str(source_path), 'sha256': source_sha}
            if source_path is not None
            else 'not_checked'
        ),
        'rig_bundle_summary': {
            'ok': rig_bundle['ok'],
            'n_bones': rig_bundle['rig_spec']['n_bones'],
            'n_vrm1_mapped': rig_bundle['rig_spec']['n_vrm1_mapped'],
            'cages_count': rig_bundle['cages']['count'],
            'cages_total_quads': rig_bundle['cages']['total_quads'],
            'highres_status': rig_bundle['highres_weights']['status'],
            'highres_total_verts': rig_bundle['highres_weights']['total_verts'],
        },
        'rig_build_report': build_summary,
        'rig_reload_check': reload_summary,
        'final_rig_verification': final_ver_summary,
        'video_check': video_summary,
        'three_layer_verdict': {
            'technical_runnable': 'passed' if ok else 'failed',
            'visible_artifacts_checked': (
                'receipts_and_decode_verified_require_visual_review'
                if ok else 'failed_technical_gate'
            ),
            'human_aesthetic_and_acting': 'pending_user_review',
            'note': (
                'Technical verification never grants human aesthetic approval; '
                'FK rig checks do not establish lifelike human motion.'
            ),
        },
    }


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')

    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='subcommand', required=True)

    p_wf = sub.add_parser('workflow', help='Print verified 3D character modeling stages, gates, and optional starter scaffold')
    p_wf.add_argument('--out', default=None, help='Optional new external directory to scaffold starter checklist and sample_rings.json')

    p_in = sub.add_parser('inspect', help='Validate a local self-contained binary GLB/VRM asset container')
    p_in.add_argument('--input', required=True, help='Path to local .glb or .vrm file')

    p_gr = sub.add_parser('groom', help='Diagnose partitioned raw/evaluated hair curve NPZ and optional baseline diff')
    p_gr.add_argument('--input', required=True, help='Path to partitioned hair curve .npz')
    p_gr.add_argument('--baseline', default=None, help='Optional baseline hair curve .npz for endpoint and length guard diff')

    p_lf = sub.add_parser('loft', help='Loft ordered cross-section rings JSON into an outward pure-quad cage OBJ + NPZ')
    p_lf.add_argument('--input', required=True, help='Path to rings JSON ({name, rings_mm})')
    p_lf.add_argument('--out', required=True, help='New external output directory for cage.obj, cage_meshes.npz, and loft_report.json')

    p_rc = sub.add_parser('rig-check', help='Recompute and verify rig_spec.json, quad cages, and packed sparse skinning weights')
    p_rc.add_argument('--work', required=True, help='Directory containing rig_spec.json, cage_meshes.npz, cage_weights.npz, and optional weights_packed.npz')

    p_vf = sub.add_parser('verify', help='Read-only verification of delivery .blend, rig receipts, optional source .blend, and optional demo MP4')
    p_vf.add_argument('--work', required=True, help='Rig work directory containing receipts')
    p_vf.add_argument('--blend', required=True, help='Delivery .blend path')
    p_vf.add_argument('--source', default=None, help='Optional source .blend path to check src_sha256')
    p_vf.add_argument('--video', default=None, help='Optional delivery .mp4 path for ffprobe + ffmpeg strict decode and receipt check')

    args = parser.parse_args(argv)
    dispatch = {
        'workflow': cmd_workflow,
        'inspect': cmd_inspect,
        'groom': cmd_groom,
        'loft': cmd_loft,
        'rig-check': cmd_rig_check,
        'verify': cmd_verify,
    }
    try:
        res = dispatch[args.subcommand](args)
        core.emit(res)
        return 0 if res.get('status') == 'passed' else 1
    except Exception as exc:
        core.emit({'status': 'failed', 'operation': 'modeling', 'subcommand': args.subcommand, 'error': str(exc)})
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
