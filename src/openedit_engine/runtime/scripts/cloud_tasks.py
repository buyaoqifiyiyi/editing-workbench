#!/usr/bin/env python3
"""Modular high-VRAM Colab remote task catalog, validation, and batch script compiler."""
import json
import re

PARTIAL_BATCH_EXIT = 3
INTERMEDIATE_VIDEO_EXTS = ('.mp4', '.mov', '.mkv', '.avi', '.webm')
REVIEW_REPORT_FILES = {
    'blooper-qc': 'blooper_qc.json',
    'vlm-review': 'vlm_review.json',
}

_SAFE_TASK_ID_RE = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9_-]{0,31}$')

CLOUD_TASK_CATALOG = {
    'matting-hr': {
        'cap_key': 'matting',
        'default_model': 'ZhengPeng7/BiRefNet_HR',
        'license': 'MIT',
        'commercial_safe': True,
        'min_vram_gb': 8,
        'verified_key': 'birefnet_hr',
        'requires_input': True,
        'non_commercial_models': ('MatAnyone2',),
    },
    'sam2': {
        'cap_key': 'sam2',
        'default_model': 'facebook/sam2.1-hiera-large',
        'license': 'Apache-2.0',
        'commercial_safe': True,
        'min_vram_gb': 12,
        'verified_key': 'sam2_large',
        'requires_input': True,
        'non_commercial_models': (),
    },
    'music-gen-xl': {
        'cap_key': 'music_gen',
        'default_model': 'acestep-v15-xl-turbo',
        'default_lm_model': 'acestep-5Hz-lm-4B',
        'license': 'MIT',
        'commercial_safe': True,
        'min_vram_gb': 16,
        'verified_key': 'acestep_xl',
        'requires_input': False,
        'non_commercial_models': (),
    },
    'transcribe': {
        'cap_key': 'transcribe',
        'default_model': 'openai/whisper-large-v3',
        'license': 'MIT',
        'commercial_safe': True,
        'min_vram_gb': 8,
        'verified_key': 'whisper_large_v3',
        'requires_input': True,
        'non_commercial_models': (),
    },
    'separate': {
        'cap_key': 'separate',
        'default_model': 'htdemucs_ft',
        'license': 'MIT',
        'commercial_safe': True,
        'min_vram_gb': 6,
        'verified_key': 'separate',
        'requires_input': True,
        'non_commercial_models': ('bs-roformer', 'BS-Roformer'),
    },
    'depth': {
        'cap_key': 'depth',
        'default_model': 'depth-anything/Depth-Anything-V2-Small-hf',
        'license': 'Apache-2.0',
        'commercial_safe': True,
        'min_vram_gb': 6,
        'verified_key': 'depth_vits',
        'requires_input': True,
        'non_commercial_models': (
            'depth-anything/Depth-Anything-V2-Large-hf',
            'depth-anything/Depth-Anything-V2-Base-hf',
            'depth-anything/Video-Depth-Anything-Large',
            'microsoft/moge-2-vitl',
            'depth-v2-large',
        ),
    },
    'shot-search': {
        'cap_key': 'shot_search',
        'default_model': 'google/siglip2-so400m-patch16-384',
        'license': 'Apache-2.0',
        'commercial_safe': True,
        'min_vram_gb': 8,
        'verified_key': 'siglip2_so400m',
        'requires_input': True,
        'non_commercial_models': (),
    },
    'render-build': {
        'cap_key': 'render_build',
        'default_model': 'filmcraft-0.21.1 + effectcraft-0.27.0',
        'license': 'MIT / Apache-2.0',
        'commercial_safe': True,
        'min_vram_gb': 0,
        'verified_key': 'render_build',
        'requires_input': True,
        'non_commercial_models': (),
    },
    'vace': {
        'cap_key': 'vace',
        'default_model': 'Wan-AI/Wan2.1-VACE-1.3B-diffusers',
        'license': 'Apache-2.0',
        'commercial_safe': True,
        'min_vram_gb': 16,
        'verified_key': 'wan21_vace',
        'requires_input': False,
        'non_commercial_models': ('propainter', 'diffueraser'),
        'cache_tier': 'drive_lazy',
    },
    'sr-upscale': {
        'cap_key': 'sr',
        'default_model': 'seedvr2_3b',
        'license': 'Apache-2.0 / BSD-3-Clause',
        'commercial_safe': True,
        'min_vram_gb': 16,
        'verified_key': 'seedvr2',
        'requires_input': True,
        'non_commercial_models': ('propainter', 'diffueraser'),
        'cache_tier': 'drive_lazy',
    },
    'trellis-3d': {
        'cap_key': '3d',
        'default_model': 'microsoft/TRELLIS-image-large',
        'license': 'MIT',
        'commercial_safe': True,
        'min_vram_gb': 16,
        'verified_key': 'trellis_3d',
        'requires_input': True,
        'non_commercial_models': (),
        'cache_tier': 'drive_lazy',
    },
    'blender-render': {
        'cap_key': 'blender_render',
        'default_model': 'blender-5.2.6-cycles-optix',
        'license': 'GPL-3.0 + CC0 HDRI',
        'commercial_safe': True,
        'min_vram_gb': 8,
        'verified_key': 'blender_render',
        'requires_input': True,
        'non_commercial_models': (),
        'cache_tier': 'drive_lazy',
    },
    'rife-vfi': {
        'cap_key': 'interpolate',
        'default_model': 'rife-v4.26',
        'license': 'MIT',
        'commercial_safe': True,
        'min_vram_gb': 6,
        'verified_key': 'rife_vfi',
        'requires_input': True,
        'non_commercial_models': ('gimm-vfi', 'gimm_vfi'),
        'cache_tier': 'drive_lazy',
    },
    'vlm-review': {
        'cap_key': 'vlm_review',
        'default_model': 'Qwen/Qwen2.5-VL-7B-Instruct',
        'license': 'Apache-2.0',
        'commercial_safe': True,
        'min_vram_gb': 12,
        'verified_key': 'qwen_vl_review',
        'requires_input': True,
        'non_commercial_models': (),
        'cache_tier': 'drive_lazy',
    },
    'blooper-qc': {
        'cap_key': 'blooper_qc',
        'default_model': 'Qwen/Qwen3-VL-8B-Instruct',
        'default_physics_model': 'TIGER-Lab/VideoScore2',
        'default_detector_model': 'IDEA-Research/grounding-dino-base',
        'license': 'Apache-2.0 / MIT',
        'commercial_safe': True,
        'out_of_box': True,
        'min_vram_gb': 12,
        'verified_key': 'blooper_qc',
        'requires_input': True,
        'non_commercial_models': ('insightface', 'buffalo_l', 'visionreward', 'zai-org/visionreward-video'),
        'cache_tier': 'drive_lazy',
    },
}

PINNED_CLOUD_REPOS = {
    'seedvr2': ('https://github.com/numz/ComfyUI-SeedVR2_VideoUpscaler.git', 'f7362118d67db1045f4374428a0f5c814c7d0b7a'),
    'trellis': ('https://github.com/microsoft/TRELLIS.git', '193e0502b5cb3eb5997ec457d5340e95d09b158e'),
    'trellis2': ('https://github.com/microsoft/TRELLIS.2.git', '75fbf0183001ed9876c8dbb35de6b68552ee08bd'),
    'acestep': ('https://github.com/ACE-Music/ACE-Step-1.5.git', '2e59c9d00d62c86ddb3d3b779203a20663f001f7'),
    'nvdiffrast': ('https://github.com/NVlabs/nvdiffrast.git', '253ac4fcea7de5f396371124af597e6cc957bfae'),
    'diffoctreerast': ('https://github.com/JeffreyXiang/diffoctreerast.git', 'b09c20b84ec3aace4729e6e18a613112320eca3a'),
    'mip_splatting': ('https://github.com/autonomousvision/mip-splatting.git', 'dda02ab5ecf45d6edb8c540d9bb65c7e451345a9'),
    'practical_rife': ('https://github.com/hzwer/Practical-RIFE.git', '0ad9b77d61b63121219e605f0c00649ad05aeab0'),
}

TRELLIS_WHEELS_RELEASE_BASE = (
    'https://github.com/buyaoqifiyiyi/editing-workbench/releases/download/cloud-wheels-py311-cu124'
)
TRELLIS_WHEELS_SHA256 = {
    'diff_gaussian_rasterization-0.0.0-cp311-cp311-linux_x86_64.whl': 'f2d943b28dc6b953ce78233a676f3d2f70d50aa5b6c4df439ae6f4a32283f52a',
    'diffoctreerast-0.0.0-cp311-cp311-linux_x86_64.whl': '5cd3966c6dbefcbcb2363b6edfd863b9fe23473c7fa851c5cbc8be6be7b17eeb',
    'nvdiffrast-0.4.0-cp311-cp311-linux_x86_64.whl': '7eabba7d7bc9e8b3d17dd5ee032b4abd04bafeb3039bf6396a93ac847ec1fc75',
}

_VLM_MODEL_ALIASES = {
    '3b': 'Qwen/Qwen2.5-VL-3B-Instruct',
    'qwen2.5-vl-3b': 'Qwen/Qwen2.5-VL-3B-Instruct',
    '7b': 'Qwen/Qwen2.5-VL-7B-Instruct',
    'qwen2.5-vl-7b': 'Qwen/Qwen2.5-VL-7B-Instruct',
    '32b': 'Qwen/Qwen2.5-VL-32B-Instruct',
    'qwen2.5-vl-32b': 'Qwen/Qwen2.5-VL-32B-Instruct',
    'qwen3-8b': 'Qwen/Qwen3-VL-8B-Instruct',
    'qwen3-vl-8b': 'Qwen/Qwen3-VL-8B-Instruct',
    'qwen3-32b': 'Qwen/Qwen3-VL-32B-Instruct',
    'qwen3-vl-32b': 'Qwen/Qwen3-VL-32B-Instruct',
}

_VACE_MODEL_ALIASES = {
    '1.3b': 'Wan-AI/Wan2.1-VACE-1.3B-diffusers',
    'vace-1.3b': 'Wan-AI/Wan2.1-VACE-1.3B-diffusers',
    'wan2.1-vace-1.3b': 'Wan-AI/Wan2.1-VACE-1.3B-diffusers',
    '14b': 'Wan-AI/Wan2.1-VACE-14B-diffusers',
    'vace-14b': 'Wan-AI/Wan2.1-VACE-14B-diffusers',
    'wan2.1-vace-14b': 'Wan-AI/Wan2.1-VACE-14B-diffusers',
}

_SR_ALLOWED_MODELS = {
    'seedvr2_3b', 'seedvr2_7b',
    'realesrgan_x4', 'realesrgan_x2', 'realesrgan_general_x4v3', 'anime_6b', 'anime_video',
}

_GATED_NON_OOB_TOKENS = ('busterx', 'flux.1-dev', 'meta-llama', 'llama-3')

_BLOOPER_PHYSICS_ALIASES = {
    'videoscore2': 'TIGER-Lab/VideoScore2',
    'vs2': 'TIGER-Lab/VideoScore2',
}

_BLOOPER_DETECTOR_ALIASES = {
    'grounding-dino-base': 'IDEA-Research/grounding-dino-base',
    'gdino-base': 'IDEA-Research/grounding-dino-base',
    'grounding-dino-tiny': 'IDEA-Research/grounding-dino-tiny',
    'gdino-tiny': 'IDEA-Research/grounding-dino-tiny',
}

_BLOOPER_ALLOWED_STAGES = ('physics', 'face', 'objects', 'continuity')

_BLOOPER_ALLOWED_MODES = ('auto', 'raw_clip', 'continuity_drama', 'commercial_montage')

_BLOOPER_FORBIDDEN_PRESETS = {
    'general': (),
    'ancient_china': (
        'wristwatch', 'smartphone', 'eyeglasses', 'streetlamp', 'power line',
        'air conditioner', 'modern car', 'traffic sign', 'plastic bottle', 'microphone', 'camera crew',
    ),
    'historical': (
        'wristwatch', 'smartphone', 'streetlamp', 'power line',
        'air conditioner', 'modern car', 'plastic bottle', 'microphone', 'camera crew',
    ),
    'period_1980s': (
        'smartphone', 'tablet', 'flat screen tv', 'modern suv', 'led billboard',
        'airpods', 'microphone', 'camera crew',
    ),
    'studio_clean': (
        'boom microphone', 'light stand', 'tripod', 'camera crew', 'green screen edge', 'watermark',
    ),
}


def parse_videoscore2_scores(raw_text):
    """Extract (visual_quality, text_alignment, physical_consistency) integers 1..5 from VideoScore2 output."""
    text = str(raw_text or '')
    tail = text.rsplit('</think>', 1)[-1] if '</think>' in text else text
    patterns = (
        r'visual\s+quality[^0-9\n]{0,72}?([1-5])(?:\s*/\s*5)?\b',
        r'text[- ]to[- ]video\s+alignment[^0-9\n]{0,72}?([1-5])(?:\s*/\s*5)?\b',
        r'physical(?:/common[- ]?sense)?\s+consistency[^0-9\n]{0,72}?([1-5])(?:\s*/\s*5)?\b',
    )
    scores = []
    for pat in patterns:
        m = re.search(pat, tail, re.IGNORECASE)
        if m is None and tail is not text:
            m = re.search(pat, text, re.IGNORECASE)
        scores.append(int(m.group(1)) if m else None)
    return tuple(scores)


def validate_task_spec(raw_spec, *, idx=0, commercial_only=True, require_inputs=True):
    """Normalize and validate one cloud task specification, enforcing license and parameter guards."""
    if not isinstance(raw_spec, dict):
        raise ValueError(f'Task #{idx} must be a JSON object')
    task = str(raw_spec.get('task') or '').strip().lower()
    if task not in CLOUD_TASK_CATALOG:
        raise ValueError(f'Unsupported cloud task: {task!r}; choose from {tuple(CLOUD_TASK_CATALOG)}')
    meta = CLOUD_TASK_CATALOG[task]

    task_id = str(raw_spec.get('id') or f't{idx + 1}_{task.replace("-", "_")}').strip()
    if not _SAFE_TASK_ID_RE.fullmatch(task_id):
        raise ValueError(f'Invalid task id {task_id!r}')

    params = dict(raw_spec.get('params') or {})
    model = str(raw_spec.get('model') or params.get('model') or meta['default_model']).strip()
    if task == 'vace':
        model = _VACE_MODEL_ALIASES.get(model.lower(), model)
    elif task == 'vlm-review':
        model = _VLM_MODEL_ALIASES.get(model.lower(), model)
    elif task == 'blooper-qc':
        raw_vlm = str(params.get('vlm_model') or raw_spec.get('model') or params.get('model') or meta['default_model']).strip()
        model = _VLM_MODEL_ALIASES.get(raw_vlm.lower(), raw_vlm)
        params['vlm_model'] = model
        raw_phy = str(params.get('physics_model') or meta['default_physics_model']).strip()
        params['physics_model'] = _BLOOPER_PHYSICS_ALIASES.get(raw_phy.lower(), raw_phy)
        raw_det = str(params.get('detector_model') or meta['default_detector_model']).strip()
        params['detector_model'] = _BLOOPER_DETECTOR_ALIASES.get(raw_det.lower(), raw_det)
    if task == 'sr-upscale' and model not in _SR_ALLOWED_MODELS and not (
        model.lower().startswith('seedvr2_') and model.lower().endswith('.safetensors')
    ):
        raise ValueError(f'Unsupported sr-upscale model {model!r}; choose from {sorted(_SR_ALLOWED_MODELS)}')

    _model_candidates = [model]
    for _mk in ('vlm_model', 'physics_model', 'detector_model'):
        _mv = params.get(_mk)
        if isinstance(_mv, str) and _mv.strip():
            _model_candidates.append(_mv.strip())
    for _cand in _model_candidates:
        if any(tok in _cand.lower() for tok in _GATED_NON_OOB_TOKENS):
            raise ValueError(
                f'Task {task} with model {_cand!r} is blocked: gated or non-out-of-the-box models '
                '(requiring manual approval or mandatory HF_TOKEN) are disallowed.'
            )

    non_comm = {m.lower() for m in meta.get('non_commercial_models') or ()}
    _non_comm_tokens = (
        'by-nc', 'matanyone', 'roformer', 'moge', 'propainter', 'diffueraser',
        'insightface', 'buffalo_l', 'visionreward',
    )
    is_non_comm_model = any(
        (c.lower() in non_comm) or any(tok in c.lower() for tok in _non_comm_tokens)
        for c in _model_candidates
    )
    if commercial_only and (not meta['commercial_safe'] or is_non_comm_model):
        raise ValueError(
            f'Task {task} with model {model!r} is blocked by commercial_only license guard '
            '(pass --allow-non-commercial only for non-commercial testing).'
        )

    if task == 'blooper-qc':
        raw_stages = params.get('stages')
        if raw_stages is None:
            stages = list(_BLOOPER_ALLOWED_STAGES)
        else:
            if isinstance(raw_stages, str):
                raw_stages = [s.strip() for s in raw_stages.split(',') if s.strip()]
            if not isinstance(raw_stages, list) or not raw_stages:
                raise ValueError(f'Task {task_id!r} (blooper-qc) params.stages must be a non-empty list')
            stages = []
            for st in raw_stages:
                st_norm = str(st).strip().lower()
                if st_norm not in _BLOOPER_ALLOWED_STAGES:
                    raise ValueError(f'Task {task_id!r} (blooper-qc) invalid stage {st!r}; choose from {_BLOOPER_ALLOWED_STAGES}')
                if st_norm not in stages:
                    stages.append(st_norm)
        params['stages'] = stages

        preset = str(params.get('preset') or 'general').strip().lower()
        if preset not in _BLOOPER_FORBIDDEN_PRESETS:
            raise ValueError(f'Task {task_id!r} (blooper-qc) invalid preset {preset!r}; choose from {tuple(_BLOOPER_FORBIDDEN_PRESETS)}')
        params['preset'] = preset

        custom_objs = params.get('forbidden_objects')
        if custom_objs is None:
            custom_list = []
        elif isinstance(custom_objs, str):
            custom_list = [x.strip() for x in custom_objs.split(',') if x.strip()]
        elif isinstance(custom_objs, list) and all(isinstance(x, str) and x.strip() for x in custom_objs):
            custom_list = [x.strip() for x in custom_objs]
        else:
            raise ValueError(f'Task {task_id!r} (blooper-qc) params.forbidden_objects must be a list of strings')

        resolved_objs = []
        seen_objs = set()
        for obj in (*_BLOOPER_FORBIDDEN_PRESETS[preset], *custom_list):
            low = obj.lower()
            if low not in seen_objs:
                seen_objs.add(low)
                resolved_objs.append(obj)
        params['resolved_forbidden_objects'] = resolved_objs

        for list_key in ('reference_names', 'shot_prompts'):
            if list_key in params and params[list_key] is not None:
                lv = params[list_key]
                if isinstance(lv, str):
                    lv = [lv]
                if not isinstance(lv, list) or not all(isinstance(x, str) for x in lv):
                    raise ValueError(f'Task {task_id!r} (blooper-qc) params.{list_key} must be a list of strings')
                params[list_key] = [x.strip() for x in lv]

        _num_bounds = {
            'scene_threshold': (0.05, 0.95),
            'min_shot_sec': (0.2, 30.0),
            'max_shots': (1, 32),
            'physics_threshold': (1.0, 5.0),
            'face_threshold': (0.05, 0.99),
            'box_threshold': (0.05, 0.95),
            'text_threshold': (0.05, 0.95),
        }
        for nk, (lo, hi) in _num_bounds.items():
            if nk in params and params[nk] is not None:
                try:
                    val = int(params[nk]) if nk == 'max_shots' else float(params[nk])
                except (TypeError, ValueError) as exc:
                    raise ValueError(f'Task {task_id!r} (blooper-qc) params.{nk} must be numeric') from exc
                if not (lo <= val <= hi):
                    raise ValueError(f'Task {task_id!r} (blooper-qc) params.{nk}={val} out of range [{lo}, {hi}]')
                params[nk] = val

        mode = str(params.get('mode') or 'auto').strip().lower()
        if mode not in _BLOOPER_ALLOWED_MODES:
            raise ValueError(f'Task {task_id!r} (blooper-qc) invalid mode {mode!r}; choose from {_BLOOPER_ALLOWED_MODES}')
        params['mode'] = mode

        single_shot = bool(params.get('single_shot', False)) or (mode == 'raw_clip')
        params['single_shot'] = single_shot

        raw_cuts = params.get('cut_times')
        if raw_cuts is None:
            cut_times = []
        else:
            if isinstance(raw_cuts, str):
                raw_cuts = [c.strip() for c in raw_cuts.split(',') if c.strip()]
            if not isinstance(raw_cuts, list):
                raise ValueError(f'Task {task_id!r} (blooper-qc) params.cut_times must be a list of positive seconds')
            parsed_cuts = []
            for ct in raw_cuts:
                if isinstance(ct, bool):
                    raise ValueError(f'Task {task_id!r} (blooper-qc) params.cut_times entries must be numeric')
                try:
                    ct_val = float(ct)
                except (TypeError, ValueError) as exc:
                    raise ValueError(f'Task {task_id!r} (blooper-qc) params.cut_times entry {ct!r} must be numeric') from exc
                if ct_val <= 0.0:
                    raise ValueError(f'Task {task_id!r} (blooper-qc) params.cut_times entry {ct_val} must be > 0')
                parsed_cuts.append(round(ct_val, 3))
            cut_times = sorted(set(parsed_cuts))
        params['cut_times'] = cut_times

        if single_shot and cut_times:
            raise ValueError(f'Task {task_id!r} (blooper-qc) params.single_shot cannot be combined with non-empty params.cut_times')

    input_path = raw_spec.get('input')
    input_from_task = raw_spec.get('input_from_task')
    extra_inputs = {}
    for slot in ('end_frame', 'mask', 'hdri', 'pre_script'):
        val = params.get(slot)
        if isinstance(val, str) and val.strip():
            extra_inputs[slot] = val.strip()
    if 'reference_images' in params and params['reference_images'] is not None:
        refs = params['reference_images']
        if isinstance(refs, str):
            refs = [refs]
        if not isinstance(refs, list) or not all(isinstance(r, str) and r.strip() for r in refs):
            raise ValueError(f'Task {task_id!r} params.reference_images must be a path string or list of paths')
        extra_inputs['reference_images'] = [r.strip() for r in refs]

    if require_inputs and meta['requires_input'] and not input_path and not input_from_task:
        raise ValueError(f'Task {task_id!r} ({task}) requires "input" or "input_from_task"')

    if task == 'vace':
        mode = str(params.get('mode') or '').strip().lower()
        if not mode:
            if extra_inputs.get('end_frame'):
                mode = 'flf2v'
            elif extra_inputs.get('mask') or params.get('box'):
                mode = 'inpaint'
            elif params.get('target_width') or params.get('target_height'):
                mode = 'outpaint'
            elif extra_inputs.get('reference_images'):
                mode = 'r2v'
            else:
                mode = 'flf2v' if extra_inputs.get('end_frame') else 'inpaint'
        if mode not in ('flf2v', 'inpaint', 'outpaint', 'r2v'):
            raise ValueError(f'Task {task_id!r} (vace) invalid params.mode={mode!r}; expected flf2v/inpaint/outpaint/r2v')
        params['mode'] = mode
        if require_inputs:
            if not (params.get('prompt') or '').strip():
                raise ValueError(f'Task {task_id!r} (vace) requires non-empty params.prompt')
            if mode == 'flf2v' and (not (input_path or input_from_task) or not extra_inputs.get('end_frame')):
                raise ValueError(f'Task {task_id!r} (vace flf2v) requires input (first frame) and params.end_frame')
            if mode in ('inpaint', 'outpaint') and not (input_path or input_from_task):
                raise ValueError(f'Task {task_id!r} (vace {mode}) requires input or input_from_task')
            if mode == 'r2v' and not (input_path or input_from_task or extra_inputs.get('reference_images')):
                raise ValueError(f'Task {task_id!r} (vace r2v) requires reference_images or input')

    if require_inputs:
        if task == 'sam2' and not params.get('points') and not params.get('box'):
            raise ValueError(f'Task {task_id!r} (sam2) requires params.points or params.box')
        if task == 'shot-search':
            queries = params.get('queries')
            if not isinstance(queries, list) or not [str(q).strip() for q in queries if str(q).strip()]:
                raise ValueError(f'Task {task_id!r} (shot-search) requires non-empty params.queries list')
        if task == 'music-gen-xl':
            if not (params.get('prompt') or params.get('preset')):
                raise ValueError(f'Task {task_id!r} (music-gen-xl) requires params.prompt or params.preset')

    return {
        'id': task_id,
        'task': task,
        'cap_key': meta['cap_key'],
        'verified_key': meta['verified_key'],
        'model': model,
        'license': meta['license'],
        'commercial_safe': meta['commercial_safe'] and not is_non_comm_model,
        'input': str(input_path) if input_path else None,
        'input_filename': raw_spec.get('input_filename'),
        'input_from_task': str(input_from_task).strip() if input_from_task else None,
        'keep_intermediate': bool(raw_spec.get('keep_intermediate') or params.get('keep_intermediate', False)),
        'extra_inputs': extra_inputs,
        'params': params,
    }


_REMOTE_HELPERS = r"""import gc, hashlib, importlib.util, inspect, json, math, os, queue, shutil, subprocess, sys, tarfile, threading, time, requests
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

os.environ['HF_HUB_DISABLE_XET'] = '1'
os.environ['TOKENIZERS_PARALLELISM'] = 'false'
os.environ['MPLBACKEND'] = 'Agg'
os.environ.setdefault('PYTORCH_CUDA_ALLOC_CONF', 'expandable_segments:True')

if shutil.which('ffmpeg') is None:
    subprocess.run(['apt-get', 'update', '-qq'], check=True)
    subprocess.run(['apt-get', 'install', '-y', '-qq', 'ffmpeg'], check=True)

import torch
gpu_name = torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU'
vram_gb = round((torch.cuda.get_device_properties(0).total_memory / (1024 ** 3)), 2) if torch.cuda.is_available() else 0.0
device = 'cuda' if torch.cuda.is_available() else 'cpu'
print(f'[openedit-cloud] device={device} gpu={gpu_name} vram_gb={vram_gb} torch={torch.__version__}', flush=True)


class _RangeUnsupportedError(Exception):
    pass


class _DriveV3:
    _FOLDER_MIME = 'application/vnd.google-apps.folder'
    _RETRY_STATUSES = (408, 429, 500, 502, 503, 504)

    def __init__(self, auth_file='/content/oe_drive_auth.json'):
        p = Path(auth_file)
        if not p.is_file():
            raise RuntimeError(f'Missing Drive OAuth payload: {auth_file}')
        try:
            data = json.loads(p.read_text(encoding='utf-8'))
            hf_tok = (data.get('hf_token') or '').strip()
            if hf_tok and not os.environ.get('HF_TOKEN'):
                os.environ['HF_TOKEN'] = hf_tok
        finally:
            p.unlink(missing_ok=True)
        self.client_id = data['client_id']
        self.client_secret = data['client_secret']
        self.refresh_token = data['refresh_token']
        self.access_token = None
        self.expires_at = 0.0
        self.session = requests.Session()
        _adapter = requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=16)
        self.session.mount('https://', _adapter)
        self.session.mount('http://', _adapter)
        self._auth_lock = threading.Lock()
        self._folder_lock = threading.Lock()
        self._folder_cache = {}
        self._refresh()

    def _refresh(self, prev_token=None):
        with self._auth_lock:
            if (
                prev_token is not None
                and self.access_token
                and self.access_token != prev_token
                and (self.expires_at - time.monotonic()) >= 120
            ):
                return
            last_exc = None
            for attempt in range(4):
                try:
                    resp = self.session.post(
                        'https://oauth2.googleapis.com/token',
                        data={
                            'client_id': self.client_id,
                            'client_secret': self.client_secret,
                            'refresh_token': self.refresh_token,
                            'grant_type': 'refresh_token',
                        },
                        timeout=(15, 30),
                    )
                    if resp.ok:
                        tok = resp.json()
                        self.access_token = tok['access_token']
                        self.expires_at = time.monotonic() + float(tok.get('expires_in') or 3500)
                        return
                    if resp.status_code not in self._RETRY_STATUSES or attempt == 3:
                        raise RuntimeError(f'Google OAuth refresh failed ({resp.status_code}): {resp.text[:400]}')
                    last_exc = RuntimeError(f'OAuth HTTP {resp.status_code}')
                except requests.RequestException as exc:
                    last_exc = exc
                    if attempt == 3:
                        raise RuntimeError(f'Google OAuth refresh network error: {exc}') from exc
                time.sleep(min(12.0, 2.0 ** attempt))
            raise RuntimeError(f'Google OAuth refresh failed: {last_exc}')

    def _headers(self, extra=None):
        if not self.access_token or (self.expires_at - time.monotonic()) < 120:
            self._refresh()
        tok = self.access_token
        hdrs = {'Authorization': f'Bearer {tok}'}
        if extra:
            hdrs.update(extra)
        return hdrs

    def _request_with_retry(self, method, url, *, extra_headers=None, attempts=5, timeout=(20, 60), **kwargs):
        refreshed = False
        last_err = None
        for attempt in range(attempts):
            try:
                cur_tok = self.access_token
                resp = self.session.request(
                    method, url, headers=self._headers(extra_headers), timeout=timeout, **kwargs,
                )
                if resp.status_code == 401 and not refreshed:
                    refreshed = True
                    self._refresh(prev_token=cur_tok)
                    continue
                if resp.ok or resp.status_code not in self._RETRY_STATUSES or attempt == attempts - 1:
                    return resp
                last_err = f'HTTP {resp.status_code}: {resp.text[:240]}'
            except requests.RequestException as exc:
                last_err = str(exc)
                if attempt == attempts - 1:
                    raise RuntimeError(f'Drive request error after {attempts} attempts: {last_err}') from exc
            time.sleep(min(20.0, 2.0 ** attempt))
        raise RuntimeError(f'Drive request failed after {attempts} attempts: {last_err}')

    @staticmethod
    def _q_esc(val):
        return str(val).replace('\\', '\\\\').replace("'", "\\'")

    def find_child(self, parent_id, name, mime_type=None):
        q = f"'{self._q_esc(parent_id)}' in parents and name='{self._q_esc(name)}' and trashed=false"
        if mime_type:
            q += f" and mimeType='{self._q_esc(mime_type)}'"
        resp = self._request_with_retry(
            'GET',
            'https://www.googleapis.com/drive/v3/files',
            params={
                'q': q,
                'fields': 'files(id,name,mimeType,size)',
                'spaces': 'drive',
                'supportsAllDrives': 'true',
                'includeItemsFromAllDrives': 'true',
                'pageSize': 10,
            },
            timeout=(20, 30),
        )
        if not resp.ok:
            raise RuntimeError(f'Drive query failed ({resp.status_code}): {resp.text[:400]}')
        files = resp.json().get('files') or []
        return files[0] if files else None

    def resolve_folder(self, rel_path):
        segs = ['OpenEditCloud', *[s for s in str(rel_path).replace('\\', '/').split('/') if s]]
        with self._folder_lock:
            cur_id = 'root'
            acc = []
            for seg in segs:
                acc.append(seg)
                key = '/'.join(acc)
                if key in self._folder_cache:
                    cur_id = self._folder_cache[key]
                    continue
                hit = self.find_child(cur_id, seg, self._FOLDER_MIME)
                if not hit:
                    return None
                cur_id = hit['id']
                self._folder_cache[key] = cur_id
            return cur_id

    def ensure_folder(self, rel_path):
        segs = ['OpenEditCloud', *[s for s in str(rel_path).replace('\\', '/').split('/') if s]]
        with self._folder_lock:
            cur_id = 'root'
            acc = []
            for seg in segs:
                acc.append(seg)
                key = '/'.join(acc)
                if key in self._folder_cache:
                    cur_id = self._folder_cache[key]
                    continue
                hit = self.find_child(cur_id, seg, self._FOLDER_MIME)
                if hit:
                    cur_id = hit['id']
                else:
                    created = self._request_with_retry(
                        'POST',
                        'https://www.googleapis.com/drive/v3/files',
                        extra_headers={'Content-Type': 'application/json; charset=UTF-8'},
                        params={'supportsAllDrives': 'true', 'fields': 'id,name'},
                        json={'name': seg, 'mimeType': self._FOLDER_MIME, 'parents': [cur_id]},
                        timeout=(20, 30),
                    )
                    if not created.ok:
                        raise RuntimeError(f'Drive folder create failed ({created.status_code}): {created.text[:400]}')
                    cur_id = created.json()['id']
                self._folder_cache[key] = cur_id
            return cur_id

    def _list_children(self, folder_id):
        out = []
        page_token = None
        while True:
            params = {
                'q': f"'{self._q_esc(folder_id)}' in parents and trashed=false",
                'fields': 'nextPageToken,files(id,name,mimeType,size)',
                'spaces': 'drive',
                'supportsAllDrives': 'true',
                'includeItemsFromAllDrives': 'true',
                'pageSize': 200,
            }
            if page_token:
                params['pageToken'] = page_token
            resp = self._request_with_retry('GET', 'https://www.googleapis.com/drive/v3/files', params=params, timeout=(20, 30))
            if not resp.ok:
                raise RuntimeError(f'Drive list failed ({resp.status_code}): {resp.text[:400]}')
            payload = resp.json()
            out.extend(payload.get('files') or [])
            page_token = payload.get('nextPageToken')
            if not page_token:
                break
        return out

    def _download_item_single(self, file_id, name, total_sz, dst):
        part = dst.with_name(f'.{dst.name}.part')
        dst.parent.mkdir(parents=True, exist_ok=True)
        for attempt in range(4):
            try:
                done_bytes = 0
                next_log = 64 * 1024 * 1024
                cur_tok = self.access_token
                with self.session.get(
                    f'https://www.googleapis.com/drive/v3/files/{file_id}',
                    headers=self._headers(),
                    params={'alt': 'media', 'supportsAllDrives': 'true'},
                    stream=True,
                    timeout=(30, 300),
                ) as resp:
                    if resp.status_code == 401 and attempt == 0:
                        self._refresh(prev_token=cur_tok)
                        continue
                    if not resp.ok:
                        if resp.status_code in self._RETRY_STATUSES and attempt < 3:
                            time.sleep(min(15.0, 2.0 ** attempt))
                            continue
                        raise RuntimeError(f'Drive download failed for {name} ({resp.status_code}): {resp.text[:400]}')
                    with open(part, 'wb') as fh:
                        for chunk in resp.iter_content(chunk_size=4 * 1024 * 1024):
                            if chunk:
                                fh.write(chunk)
                                done_bytes += len(chunk)
                                if total_sz >= 32 * 1024 * 1024 and done_bytes >= next_log:
                                    print(
                                        f'[openedit-cloud] drive download {name}: '
                                        f'{done_bytes / (1024*1024):.1f}/{total_sz / (1024*1024):.1f} MB',
                                        flush=True,
                                    )
                                    next_log += 64 * 1024 * 1024
                os.replace(part, dst)
                if total_sz >= 32 * 1024 * 1024:
                    print(f'[openedit-cloud] drive download {name}: {done_bytes / (1024*1024):.1f} MB done', flush=True)
                return dst
            except requests.RequestException as exc:
                part.unlink(missing_ok=True)
                if attempt == 3:
                    raise RuntimeError(f'Drive download failed for {name} after retries: {exc}') from exc
                time.sleep(min(15.0, 2.0 ** attempt))
        return dst

    def _download_item_to(self, file_id, name, total_sz, dst, *, range_workers=4):
        if not (total_sz >= 64 * 1024 * 1024 and int(range_workers) > 1):
            return self._download_item_single(file_id, name, total_sz, dst)
        n_parts = min(int(range_workers), max(2, int(total_sz // (32 * 1024 * 1024))))
        part = dst.with_name(f'.{dst.name}.part')
        dst.parent.mkdir(parents=True, exist_ok=True)
        with open(part, 'wb') as fh:
            fh.truncate(total_sz)
        span = total_sz // n_parts
        ranges = []
        for idx in range(n_parts):
            r_start = idx * span
            r_end = (total_sz - 1) if idx == n_parts - 1 else ((idx + 1) * span - 1)
            ranges.append((r_start, r_end))
        prog_lock = threading.Lock()
        done = [0]
        next_log = [256 * 1024 * 1024]
        t0 = time.monotonic()

        def _fetch_range(r_start, r_end):
            expected = r_end - r_start + 1
            for attempt in range(4):
                got = 0
                try:
                    cur_tok = self.access_token
                    with self.session.get(
                        f'https://www.googleapis.com/drive/v3/files/{file_id}',
                        headers=self._headers({'Range': f'bytes={r_start}-{r_end}'}),
                        params={'alt': 'media', 'supportsAllDrives': 'true'},
                        stream=True,
                        timeout=(30, 300),
                    ) as resp:
                        if resp.status_code == 401 and attempt == 0:
                            self._refresh(prev_token=cur_tok)
                            continue
                        if resp.status_code == 200:
                            raise _RangeUnsupportedError()
                        if resp.status_code != 206:
                            if resp.status_code in self._RETRY_STATUSES and attempt < 3:
                                time.sleep(min(15.0, 2.0 ** attempt))
                                continue
                            raise RuntimeError(f'Drive range download failed for {name} ({resp.status_code}): {resp.text[:400]}')
                        with open(part, 'r+b') as fh:
                            fh.seek(r_start)
                            for chunk in resp.iter_content(chunk_size=2 * 1024 * 1024):
                                if not chunk:
                                    continue
                                remain = expected - got
                                if remain <= 0:
                                    break
                                if len(chunk) > remain:
                                    chunk = chunk[:remain]
                                fh.write(chunk)
                                got += len(chunk)
                                with prog_lock:
                                    done[0] += len(chunk)
                                    if total_sz >= 128 * 1024 * 1024 and done[0] >= next_log[0]:
                                        print(
                                            f'[openedit-cloud] drive range download {name}: '
                                            f'{done[0] / (1024*1024):.1f}/{total_sz / (1024*1024):.1f} MB ({n_parts}x)',
                                            flush=True,
                                        )
                                        next_log[0] += 256 * 1024 * 1024
                    if got == expected:
                        return got
                    if attempt == 3:
                        raise RuntimeError(f'Drive range incomplete for {name} ({r_start}-{r_end}): {got}/{expected}')
                    with prog_lock:
                        done[0] = max(0, done[0] - got)
                    time.sleep(min(15.0, 2.0 ** attempt))
                except _RangeUnsupportedError:
                    raise
                except requests.RequestException as exc:
                    if got:
                        with prog_lock:
                            done[0] = max(0, done[0] - got)
                    if attempt == 3:
                        raise RuntimeError(f'Drive range download failed for {name}: {exc}') from exc
                    time.sleep(min(15.0, 2.0 ** attempt))
            return 0

        try:
            with ThreadPoolExecutor(max_workers=n_parts) as pool:
                futs = [pool.submit(_fetch_range, s, e) for s, e in ranges]
                for f in futs:
                    f.result()
            if not part.is_file() or part.stat().st_size != total_sz:
                raise RuntimeError(f'Drive range size mismatch for {name}: {part.stat().st_size if part.is_file() else -1}/{total_sz}')
            os.replace(part, dst)
            dt = max(0.01, time.monotonic() - t0)
            mbps = (total_sz / (1024 * 1024)) / dt
            print(f'[openedit-cloud] drive range download {name}: {total_sz / (1024*1024):.1f} MB in {dt:.1f}s ({mbps:.1f} MB/s, {n_parts}x)', flush=True)
            return dst
        except _RangeUnsupportedError:
            part.unlink(missing_ok=True)
            return self._download_item_single(file_id, name, total_sz, dst)
        except Exception:
            part.unlink(missing_ok=True)
            raise

    def download_dir(self, remote_rel_path, local_dir, *, skip_if_same_size=False):
        folder_id = self.resolve_folder(remote_rel_path)
        if not folder_id:
            raise RuntimeError(f'Remote Drive folder not found: OpenEditCloud/{remote_rel_path}')
        self._download_folder_id(folder_id, Path(local_dir), skip_if_same_size=skip_if_same_size)

    def download_file(self, remote_rel_path, local_path, *, skip_if_same_size=True):
        norm = str(remote_rel_path).replace('\\', '/').strip('/')
        parent_rel, _, fname = norm.rpartition('/')
        folder_id = self.resolve_folder(parent_rel) if parent_rel else self.resolve_folder('')
        if not folder_id:
            return False
        hit = self.find_child(folder_id, fname)
        if not hit:
            return False
        dst = Path(local_path)
        total_sz = int(hit.get('size') or 0)
        if skip_if_same_size and dst.is_file() and total_sz > 0 and dst.stat().st_size == total_sz:
            return True
        self._download_item_to(hit['id'], fname, total_sz, dst, range_workers=6)
        return True

    def _collect_folder_files(self, folder_id, local_dir, *, skip_if_same_size=False):
        local_dir.mkdir(parents=True, exist_ok=True)
        files = []
        for item in self._list_children(folder_id):
            if item.get('mimeType') == self._FOLDER_MIME:
                files.extend(self._collect_folder_files(item['id'], local_dir / item['name'], skip_if_same_size=skip_if_same_size))
            elif not str(item.get('mimeType') or '').startswith('application/vnd.google-apps.'):
                dst = local_dir / item['name']
                total_sz = int(item.get('size') or 0)
                if skip_if_same_size and dst.is_file() and total_sz > 0 and dst.stat().st_size == total_sz:
                    continue
                files.append((item['id'], item['name'], total_sz, dst))
        return files

    def _download_folder_id(self, folder_id, local_dir, *, skip_if_same_size=False):
        files = self._collect_folder_files(folder_id, Path(local_dir), skip_if_same_size=skip_if_same_size)
        if not files:
            return
        small = [f for f in files if f[2] < 64 * 1024 * 1024]
        large = [f for f in files if f[2] >= 64 * 1024 * 1024]
        if small:
            with ThreadPoolExecutor(max_workers=min(6, len(small))) as pool:
                futs = [pool.submit(self._download_item_to, fid, nm, sz, dst, range_workers=1) for fid, nm, sz, dst in small]
                for f in futs:
                    f.result()
        if large:
            if len(large) == 1:
                file_workers, r_workers = 1, 6
            elif len(large) == 2:
                file_workers, r_workers = 2, 4
            else:
                file_workers, r_workers = 4, 2
            with ThreadPoolExecutor(max_workers=file_workers) as pool:
                futs = [pool.submit(self._download_item_to, fid, nm, sz, dst, range_workers=r_workers) for fid, nm, sz, dst in large]
                for f in futs:
                    f.result()

    def _query_resumable_offset(self, upload_url, total_size):
        resp = self.session.put(
            upload_url,
            headers={'Content-Length': '0', 'Content-Range': f'bytes */{total_size}'},
            timeout=(20, 30),
        )
        if resp.status_code == 308:
            rng = resp.headers.get('Range') or ''
            if '-' in rng:
                last_byte = int(rng.split('-')[-1])
                return last_byte + 1
            return 0
        if resp.status_code in (200, 201):
            return total_size
        return None

    def upload_file(self, local_path, remote_dir_rel, *, skip_if_same_size=False):
        p = Path(local_path)
        folder_id = self.ensure_folder(remote_dir_rel)
        existing = self.find_child(folder_id, p.name)
        existing_id = existing['id'] if existing else None
        fsize = p.stat().st_size
        if skip_if_same_size and existing and int(existing.get('size') or -1) == fsize:
            return existing
        if fsize <= 4 * 1024 * 1024:
            meta = {'name': p.name}
            if not existing_id:
                meta['parents'] = [folder_id]
            boundary = ('oe_drive_' + os.urandom(8).hex()).encode('ascii')
            body = (
                b'--' + boundary + b'\r\n'
                b'Content-Type: application/json; charset=UTF-8\r\n\r\n'
                + json.dumps(meta, ensure_ascii=False).encode('utf-8') + b'\r\n'
                b'--' + boundary + b'\r\n'
                b'Content-Type: application/octet-stream\r\n\r\n'
                + p.read_bytes() + b'\r\n'
                b'--' + boundary + b'--\r\n'
            )
            url = (
                f'https://www.googleapis.com/upload/drive/v3/files/{existing_id}'
                if existing_id else 'https://www.googleapis.com/upload/drive/v3/files'
            )
            method = 'PATCH' if existing_id else 'POST'
            resp = self._request_with_retry(
                method,
                url,
                extra_headers={'Content-Type': f'multipart/related; boundary={boundary.decode("ascii")}'},
                params={'uploadType': 'multipart', 'supportsAllDrives': 'true', 'fields': 'id,name,size'},
                data=body,
                timeout=(30, 120),
            )
            if not resp.ok:
                raise RuntimeError(f'Drive upload failed for {p.name} ({resp.status_code}): {resp.text[:400]}')
            return resp.json()

        meta = {'name': p.name}
        if not existing_id:
            meta['parents'] = [folder_id]
        init_url = (
            f'https://www.googleapis.com/upload/drive/v3/files/{existing_id}'
            if existing_id else 'https://www.googleapis.com/upload/drive/v3/files'
        )
        init_method = 'PATCH' if existing_id else 'POST'
        init_resp = self._request_with_retry(
            init_method,
            init_url,
            extra_headers={
                'Content-Type': 'application/json; charset=UTF-8',
                'X-Upload-Content-Type': 'application/octet-stream',
                'X-Upload-Content-Length': str(fsize),
            },
            params={'uploadType': 'resumable', 'supportsAllDrives': 'true'},
            data=json.dumps(meta, ensure_ascii=False).encode('utf-8'),
            timeout=(20, 60),
        )
        if not init_resp.ok or 'Location' not in init_resp.headers:
            raise RuntimeError(f'Drive resumable init failed for {p.name} ({init_resp.status_code}): {init_resp.text[:400]}')
        upload_url = init_resp.headers['Location']
        chunk_sz = 32 * 1024 * 1024
        next_log = 64 * 1024 * 1024
        with open(p, 'rb') as fh:
            offset = 0
            while offset < fsize:
                fh.seek(offset)
                chunk = fh.read(chunk_sz)
                if not chunk:
                    break
                end = offset + len(chunk) - 1
                uploaded_meta = None
                for attempt in range(5):
                    try:
                        put_resp = self.session.put(
                            upload_url,
                            headers={
                                'Content-Length': str(len(chunk)),
                                'Content-Range': f'bytes {offset}-{end}/{fsize}',
                            },
                            data=chunk,
                            timeout=(30, 300),
                        )
                        if put_resp.status_code in (200, 201):
                            uploaded_meta = put_resp.json()
                            offset = fsize
                            break
                        if put_resp.status_code == 308:
                            rng = put_resp.headers.get('Range') or ''
                            if '-' in rng:
                                offset = int(rng.split('-')[-1]) + 1
                            else:
                                offset += len(chunk)
                            break
                        if put_resp.status_code not in self._RETRY_STATUSES or attempt == 4:
                            raise RuntimeError(f'Drive chunk upload failed for {p.name} ({put_resp.status_code}): {put_resp.text[:400]}')
                    except requests.RequestException as exc:
                        if attempt == 4:
                            raise RuntimeError(f'Drive chunk upload failed for {p.name}: {exc}') from exc
                    time.sleep(min(20.0, 2.0 ** attempt))
                    try:
                        confirmed = self._query_resumable_offset(upload_url, fsize)
                        if confirmed is not None:
                            if confirmed >= fsize:
                                return {'name': p.name}
                            offset = confirmed
                            break
                    except Exception:
                        pass
                if uploaded_meta is not None:
                    if fsize >= 32 * 1024 * 1024:
                        print(f'[openedit-cloud] drive upload {p.name}: {fsize / (1024*1024):.1f} MB done', flush=True)
                    return uploaded_meta
                if fsize >= 32 * 1024 * 1024 and offset >= next_log:
                    print(
                        f'[openedit-cloud] drive upload {p.name}: {offset / (1024*1024):.1f}/{fsize / (1024*1024):.1f} MB',
                        flush=True,
                    )
                    next_log += 64 * 1024 * 1024
        return {'name': p.name}

    def upload_dir(self, local_dir, remote_dir_rel, *, skip_if_same_size=False, max_workers=4, skip_exts=None):
        root_p = Path(local_dir)
        skip_suffixes = {s.lower() for s in (skip_exts or ())}
        jobs = []
        folders = set()

        def _walk(cur_dir, cur_rel):
            self.ensure_folder(cur_rel)
            folders.add(cur_rel)
            for entry in sorted(cur_dir.iterdir()):
                if entry.name.startswith(('_tmp', '_sam2_', '_dep_', '_siglip_', '_acestep_', '_demucs_', '_asr_', '_vace_', '_sr_', '_trellis_', '_blender_', '.cache', '.locks', '.huggingface')) or entry.name.endswith(('.part', '.lock')):
                    continue
                if entry.is_dir():
                    _walk(entry, f'{cur_rel}/{entry.name}')
                elif entry.is_file():
                    if skip_suffixes and entry.suffix.lower() in skip_suffixes:
                        continue
                    jobs.append((entry, cur_rel))

        _walk(root_p, remote_dir_rel)
        if not jobs:
            return
        if len(jobs) == 1 or int(max_workers) <= 1:
            for entry, target_rel in jobs:
                self.upload_file(entry, target_rel, skip_if_same_size=skip_if_same_size)
            return
        with ThreadPoolExecutor(max_workers=min(int(max_workers), len(jobs))) as pool:
            futs = [pool.submit(self.upload_file, entry, target_rel, skip_if_same_size=skip_if_same_size) for entry, target_rel in jobs]
            for f in futs:
                f.result()


_drive = _DriveV3('/content/oe_drive_auth.json')
print('[openedit-cloud] Google Drive REST v3 API ready', flush=True)
CACHED_MODELS_REPORT = {}


class _ModelCache:
    _SKIP_DIRS = {'.cache', '.locks', '.huggingface', '__pycache__'}

    def __init__(self, drive, mode='auto', local_root='/content/oe_models'):
        self.drive = drive
        self.mode = mode if mode in ('auto', 'hf_only', 'drive_only', 'refresh') else 'auto'
        self.local_root = Path(local_root)
        self.local_root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _is_valid_rel(rel_parts):
        return not any(p in _ModelCache._SKIP_DIRS or p.startswith('.') for p in rel_parts)

    def _scan_files(self, local_dir, only_suffixes=None):
        files = []
        total_bytes = 0
        for fp in sorted(Path(local_dir).rglob('*')):
            if not fp.is_file():
                continue
            rel = fp.relative_to(local_dir)
            if rel.name in ('_ready.json', '_ready.json.remote') or rel.name.endswith(('.part', '.lock', '.tmp')):
                continue
            if not self._is_valid_rel(rel.parts[:-1]):
                continue
            if only_suffixes and fp.suffix.lower() not in only_suffixes:
                continue
            sz = fp.stat().st_size
            files.append({'path': rel.as_posix(), 'size': sz})
            total_bytes += sz
        return files, total_bytes

    @staticmethod
    def _verify_ready(local_dir):
        ready_p = Path(local_dir) / '_ready.json'
        if not ready_p.is_file():
            return None
        try:
            meta = json.loads(ready_p.read_text(encoding='utf-8'))
        except Exception:
            return None
        files = meta.get('files') or []
        if not files:
            return None
        for entry in files:
            fp = Path(local_dir) / entry['path']
            if not fp.is_file() or fp.stat().st_size != int(entry.get('size', -1)):
                return None
        return meta

    def _try_restore_from_drive(self, cache_key, local_dir):
        local_dir = Path(local_dir)
        ready_remote = f'models/{cache_key}/_ready.json'
        remote_tmp = local_dir / '_ready.json.remote'
        local_dir.mkdir(parents=True, exist_ok=True)
        if not self.drive.download_file(ready_remote, remote_tmp, skip_if_same_size=False):
            return None
        try:
            meta = json.loads(remote_tmp.read_text(encoding='utf-8'))
        except Exception:
            return None
        if not (meta.get('files') or []):
            return None
        print(f'[openedit-cloud] restoring {cache_key} from 30TB Drive OpenEditCloud/models/{cache_key}...', flush=True)
        self.drive.download_dir(f'models/{cache_key}', local_dir, skip_if_same_size=True)
        for entry in meta['files']:
            fp = local_dir / entry['path']
            if not fp.is_file() or fp.stat().st_size != int(entry.get('size', -1)):
                return None
        os.replace(remote_tmp, local_dir / '_ready.json')
        return meta

    def publish_dir(self, cache_key, local_dir, *, source_repo='', only_suffixes=None):
        local_dir = Path(local_dir)
        files, total_bytes = self._scan_files(local_dir, only_suffixes=only_suffixes)
        if not files:
            return {'cache_key': cache_key, 'cache_status': 'empty', 'total_bytes': 0, 'file_count': 0}
        meta = {
            'cache_key': cache_key,
            'source_repo': source_repo,
            'cached_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
            'total_bytes': total_bytes,
            'file_count': len(files),
            'files': files,
        }
        ready_p = local_dir / '_ready.json'
        ready_p.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding='utf-8')
        status = 'local_only'
        if self.mode in ('auto', 'refresh'):
            try:
                print(f'[openedit-cloud] lazy-caching {cache_key} ({total_bytes / (1024**3):.2f} GB, {len(files)} files) to Drive...', flush=True)
                upload_jobs = []
                unique_dirs = set()
                for entry in files:
                    rel_p = Path(entry['path'])
                    parent_posix = rel_p.parent.as_posix()
                    remote_sub = f'models/{cache_key}' if parent_posix in ('', '.') else f'models/{cache_key}/{parent_posix}'
                    unique_dirs.add(remote_sub)
                    upload_jobs.append((local_dir / rel_p, remote_sub))
                for d in sorted(unique_dirs):
                    self.drive.ensure_folder(d)
                if len(upload_jobs) == 1:
                    self.drive.upload_file(upload_jobs[0][0], upload_jobs[0][1], skip_if_same_size=True)
                else:
                    with ThreadPoolExecutor(max_workers=min(4, len(upload_jobs))) as pool:
                        futs = [pool.submit(self.drive.upload_file, lp, rs, skip_if_same_size=True) for lp, rs in upload_jobs]
                        for f in futs:
                            f.result()
                self.drive.upload_file(ready_p, f'models/{cache_key}', skip_if_same_size=False)
                status = 'hf_downloaded_and_cached'
            except Exception as exc:
                print(f'[openedit-cloud] drive model cache upload warning ({cache_key}): {exc}', flush=True)
                status = 'hf_downloaded_cache_warn'
        info = {
            'cache_key': cache_key,
            'source_repo': source_repo,
            'cache_status': status,
            'total_bytes': total_bytes,
            'file_count': len(files),
            'cached_at': meta['cached_at'],
        }
        CACHED_MODELS_REPORT[cache_key] = info
        return info

    def restore_if_present(self, cache_key, local_dir):
        local_dir = Path(local_dir)
        local_meta = self._verify_ready(local_dir) if self.mode != 'refresh' else None
        if local_meta is not None:
            info = {'cache_key': cache_key, 'source_repo': local_meta.get('source_repo', ''), 'cache_status': 'local_hit', 'total_bytes': local_meta.get('total_bytes', 0), 'file_count': len(local_meta.get('files') or []), 'cached_at': local_meta.get('cached_at')}
            CACHED_MODELS_REPORT[cache_key] = info
            return info
        if self.mode in ('auto', 'drive_only'):
            drive_meta = self._try_restore_from_drive(cache_key, local_dir)
            if drive_meta is not None:
                info = {'cache_key': cache_key, 'source_repo': drive_meta.get('source_repo', ''), 'cache_status': 'drive_hit', 'total_bytes': drive_meta.get('total_bytes', 0), 'file_count': len(drive_meta.get('files') or []), 'cached_at': drive_meta.get('cached_at')}
                CACHED_MODELS_REPORT[cache_key] = info
                return info
            if self.mode == 'drive_only':
                raise RuntimeError(f'Model cache {cache_key!r} not found in Drive OpenEditCloud/models/{cache_key}')
        return None

    def ensure_dir(self, cache_key, download_fn, *, source_repo='', local_dir=None, only_suffixes=None):
        dst = Path(local_dir) if local_dir else (self.local_root / cache_key)
        hit = self.restore_if_present(cache_key, dst)
        if hit is not None:
            print(f'[openedit-cloud] model cache hit ({cache_key}: {hit["cache_status"]})', flush=True)
            return dst, hit
        _enable_hf_transfer()
        dst.mkdir(parents=True, exist_ok=True)
        download_fn(dst)
        info = self.publish_dir(cache_key, dst, source_repo=source_repo, only_suffixes=only_suffixes)
        return dst, info

    def ensure_drive_file(self, remote_rel_path, local_path, download_fn):
        lp = Path(local_path)
        if lp.is_file() and lp.stat().st_size > 0 and self.mode != 'refresh':
            return lp, 'local_hit'
        if self.mode in ('auto', 'drive_only'):
            if self.drive.download_file(remote_rel_path, lp, skip_if_same_size=True) and lp.is_file() and lp.stat().st_size > 0:
                print(f'[openedit-cloud] restored {lp.name} from Drive OpenEditCloud/{remote_rel_path}', flush=True)
                return lp, 'drive_hit'
            if self.mode == 'drive_only':
                raise RuntimeError(f'Cached file not found in Drive: OpenEditCloud/{remote_rel_path}')
        lp.parent.mkdir(parents=True, exist_ok=True)
        download_fn(lp)
        if self.mode in ('auto', 'refresh') and lp.is_file():
            norm = str(remote_rel_path).replace('\\', '/').strip('/')
            parent_rel = norm.rpartition('/')[0]
            try:
                self.drive.upload_file(lp, parent_rel, skip_if_same_size=True)
                return lp, 'downloaded_and_cached'
            except Exception as exc:
                print(f'[openedit-cloud] drive file cache warning ({norm}): {exc}', flush=True)
        return lp, 'downloaded'


_model_cache = _ModelCache(_drive, mode=MODELS_CACHE_MODE)

_UV_BIN = None
_NVENC_AVAILABLE = None
_BATCH_MODEL_CACHE = {}

def _clear_batch_model_cache():
    _BATCH_MODEL_CACHE.clear()

def _ensure_uv():
    global _UV_BIN
    if _UV_BIN and Path(_UV_BIN).is_file():
        return _UV_BIN
    cand = shutil.which('uv') or str(Path(sys.executable).parent / 'uv')
    if cand and Path(cand).is_file():
        _UV_BIN = cand
        return _UV_BIN
    proc = subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', 'uv'], capture_output=True, text=True)
    if proc.returncode == 0:
        cand = shutil.which('uv') or str(Path(sys.executable).parent / 'uv')
        if cand and Path(cand).is_file():
            _UV_BIN = cand
            return _UV_BIN
    return None

def _pip_install(*pkgs):
    norm_pkgs = ['transformers>=4.56.0,<4.58.0' if p == 'transformers' else str(p) for p in pkgs]
    uv_exe = _ensure_uv()
    if uv_exe:
        uv_args = ['--reinstall' if p == '--force-reinstall' else p for p in norm_pkgs]
        print(f'[openedit-cloud] uv pip install: {" ".join(norm_pkgs)}', flush=True)
        proc = subprocess.run(
            [uv_exe, 'pip', 'install', '--system', '--quiet', *uv_args],
            capture_output=True, text=True,
        )
        if proc.returncode == 0:
            return
        uv_tail = ((proc.stderr or '') + '\n' + (proc.stdout or '')).strip()[-400:]
        print(f'[openedit-cloud] uv pip install fallback to pip: {uv_tail}', flush=True)
    else:
        print(f'[openedit-cloud] pip install fallback: {" ".join(norm_pkgs)}', flush=True)
    pip_cmd = [sys.executable, '-m', 'pip', 'install', '-q']
    if '--no-deps' not in norm_pkgs:
        pip_cmd.extend(['--upgrade-strategy', 'only-if-needed'])
    pip_cmd.extend(norm_pkgs)
    proc = subprocess.run(pip_cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        tail = ((proc.stderr or '') + '\n' + (proc.stdout or '')).strip()[-1200:]
        raise RuntimeError(f'pip install failed for {norm_pkgs} (exit {proc.returncode}): {tail}')

def _enable_hf_transfer():
    if os.environ.get('OPENEDIT_DISABLE_HF_TRANSFER') == '1':
        return False
    if importlib.util.find_spec('hf_transfer') is None:
        try:
            _pip_install('hf_transfer')
        except Exception:
            return False
    if importlib.util.find_spec('hf_transfer') is not None:
        os.environ['HF_HUB_ENABLE_HF_TRANSFER'] = '1'
        return True
    return False

def _has_h264_nvenc():
    global _NVENC_AVAILABLE
    if _NVENC_AVAILABLE is not None:
        return _NVENC_AVAILABLE
    if not torch.cuda.is_available():
        _NVENC_AVAILABLE = False
        return False
    try:
        proc = subprocess.run(
            [
                'ffmpeg', '-hide_banner', '-loglevel', 'error',
                '-f', 'lavfi', '-i', 'color=c=black:s=256x256:d=0.1',
                '-frames:v', '1', '-c:v', 'h264_nvenc', '-preset', 'p5',
                '-rc', 'vbr', '-cq', '16', '-b:v', '0', '-pix_fmt', 'yuv420p',
                '-f', 'null', '-',
            ],
            capture_output=True, text=True, timeout=15,
        )
        _NVENC_AVAILABLE = (proc.returncode == 0)
    except Exception:
        _NVENC_AVAILABLE = False
    print(f'[openedit-cloud] video encoder: {"h264_nvenc (GPU)" if _NVENC_AVAILABLE else "libx264 (CPU)"}', flush=True)
    return _NVENC_AVAILABLE

def _h264_encode_args(*, crf=16, preset='medium', width=0, height=0):
    if _has_h264_nvenc() and max(int(width or 0), int(height or 0)) <= 4096:
        return ['-c:v', 'h264_nvenc', '-preset', 'p5', '-rc', 'vbr', '-cq', str(int(crf)), '-b:v', '0', '-pix_fmt', 'yuv420p']
    return ['-c:v', 'libx264', '-preset', str(preset), '-crf', str(int(crf)), '-pix_fmt', 'yuv420p']

def _start_async_raw_pipe(dec, enc, frame_bytes, *, read_qsize=8, write_qsize=12):
    read_q = queue.Queue(maxsize=read_qsize)
    write_q = queue.Queue(maxsize=write_qsize)
    errs = []

    def _reader():
        try:
            while True:
                buf = dec.stdout.read(frame_bytes)
                if not buf or len(buf) < frame_bytes:
                    break
                read_q.put(buf)
        except Exception as exc:
            errs.append(exc)
        finally:
            try:
                dec.stdout.close()
            except Exception:
                pass
            while True:
                try:
                    read_q.put(None, timeout=0.5)
                    break
                except queue.Full:
                    if errs:
                        break

    def _writer():
        try:
            while True:
                payload = write_q.get()
                if payload is None:
                    break
                enc.stdin.write(payload)
        except Exception as exc:
            errs.append(exc)
        finally:
            try:
                enc.stdin.close()
            except Exception:
                pass

    rt = threading.Thread(target=_reader, daemon=True)
    wt = threading.Thread(target=_writer, daemon=True)
    rt.start()
    wt.start()
    return read_q, write_q, errs, rt, wt

def _finish_async_raw_pipe(read_q, write_q, errs, rt, wt, *, failed=False):
    if failed:
        try:
            while not read_q.empty():
                read_q.get_nowait()
        except Exception:
            pass
    while True:
        try:
            write_q.put(None, timeout=0.5)
            break
        except queue.Full:
            if not wt.is_alive():
                break
            if failed:
                try:
                    write_q.get_nowait()
                except Exception:
                    pass
    rt.join(timeout=30)
    wt.join(timeout=30)
    if errs and not failed:
        raise errs[0]

def _reset_peak():
    if torch.cuda.is_available():
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()

def _peak_gb():
    if torch.cuda.is_available():
        torch.cuda.synchronize()
        return round(torch.cuda.max_memory_allocated() / (1024 ** 3), 3)
    return 0.0

def _cleanup_cuda():
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

def _resolve_input_file(task_item, work, task_outputs):
    tid = task_item['id']
    if task_item.get('input_from_task'):
        src_tid = task_item['input_from_task']
        if not any(t['id'] == src_tid and t['status'] == 'passed' for t in task_outputs):
            raise RuntimeError(f'Upstream task {src_tid} did not pass')
        cand_dir = work / 'out' / src_tid
        for preferred in (
            'model.glb', 'vace_output.mp4', 'upscaled.mp4', 'upscaled.png',
            'turntable.mp4', 'turntable.mov', 'preview.png',
            'music.wav', 'accompaniment.wav', 'vocals.wav', 'matte.mov', 'depth.mp4',
        ):
            p = cand_dir / preferred
            if p.is_file():
                return p
        for p in sorted(cand_dir.glob('*')):
            if p.is_file() and p.suffix.lower() in ('.glb', '.wav', '.mp3', '.flac', '.mp4', '.mov', '.png', '.jpg', '.jpeg', '.webp'):
                return p
        raise RuntimeError(f'No usable output artifact from upstream task {src_tid} in {cand_dir}')
    in_dir = work / 'in' / tid
    fname = task_item.get('input_filename')
    if fname and (in_dir / fname).is_file():
        return in_dir / fname
    files = sorted([p for p in in_dir.glob('*') if p.is_file()])
    if not files:
        raise RuntimeError(f'No staged input file in {in_dir}')
    return files[0]

def _review_provenance(item, in_file):
    with in_file.open('rb') as stream:
        reviewed_sha = hashlib.file_digest(stream, 'sha256').hexdigest()
    expected_sha = item.get('staged_sha256')
    if expected_sha is not None and reviewed_sha != expected_sha:
        raise RuntimeError(f'Staged review input SHA-256 mismatch for {in_file.name}')
    is_image = in_file.suffix.lower() in ('.png', '.jpg', '.jpeg', '.webp', '.bmp')
    return {
        'report_type': item['task'],
        'source_sha256': item.get('source_sha256') or reviewed_sha,
        'reviewed_sha256': reviewed_sha,
        'input_kind': 'image' if is_image else 'video',
    }

def _resolve_extra_file(task_item, work, slot):
    staged = (task_item.get('staged_extra_inputs') or {}).get(slot)
    if staged:
        p = work / 'in' / task_item['id'] / staged
        if p.is_file():
            return p
    raw = (task_item.get('extra_inputs') or {}).get(slot)
    if isinstance(raw, str) and raw:
        cand_dir = work / 'in' / task_item['id'] / 'extra' / slot
        if cand_dir.is_dir():
            files = sorted([x for x in cand_dir.glob('*') if x.is_file()])
            if files:
                return files[0]
    return None

def _resolve_extra_list(task_item, work, slot):
    staged = (task_item.get('staged_extra_inputs') or {}).get(slot)
    if isinstance(staged, list) and staged:
        out = [work / 'in' / task_item['id'] / s for s in staged if (work / 'in' / task_item['id'] / s).is_file()]
        if out:
            return out
    cand_dir = work / 'in' / task_item['id'] / 'extra' / slot
    if cand_dir.is_dir():
        return sorted([x for x in cand_dir.glob('*') if x.is_file()])
    return []

def _fmt_srt_ts(sec):
    ms = max(0, int(round(float(sec) * 1000.0)))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms_rem = divmod(rem, 1000)
    return f'{h:02d}:{m:02d}:{s:02d},{ms_rem:03d}'

def _encode_pngs_to_prores_alpha(rgba_dir, fps, out_mov):
    subprocess.run([
        'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
        '-framerate', str(fps), '-i', str(Path(rgba_dir) / '%05d.png'),
        '-c:v', 'prores_ks', '-profile:v', '4', '-pix_fmt', 'yuva444p12le',
        '-alpha_bits', '16', str(out_mov),
    ], check=True)

def _encode_pngs_to_mp4(img_dir, fps, out_mp4):
    subprocess.run([
        'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
        '-framerate', str(fps), '-i', str(Path(img_dir) / '%05d.png'),
        *_h264_encode_args(crf=18, preset='fast'),
        str(out_mp4),
    ], check=True)

def _probe_fps_and_dims(media_path):
    res = subprocess.run([
        'ffprobe', '-v', 'error', '-select_streams', 'v:0',
        '-show_entries', 'stream=width,height,r_frame_rate',
        '-of', 'json', str(media_path),
    ], capture_output=True, text=True, check=True)
    st = (json.loads(res.stdout).get('streams') or [{}])[0]
    w, h = int(st.get('width', 0)), int(st.get('height', 0))
    rate = st.get('r_frame_rate', '30/1')
    num, _, den = rate.partition('/')
    fps = float(num) / float(den) if den and float(den) else float(num or 30.0)
    return w, h, round(fps, 3)

def _git_clone_pinned(repo_key, dst_dir, *, recurse_submodules=False):
    repo_url, commit_sha = PINNED_REPOS[repo_key]
    dst = Path(dst_dir)
    if (dst / '.git').is_dir():
        return dst
    dst.mkdir(parents=True, exist_ok=True)
    fetched = False
    try:
        subprocess.run(['git', 'init'], cwd=str(dst), check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(['git', 'remote', 'add', 'origin', repo_url], cwd=str(dst), check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(['git', 'fetch', '--depth', '1', 'origin', commit_sha], cwd=str(dst), check=True)
        subprocess.run(['git', 'checkout', '--detach', 'FETCH_HEAD'], cwd=str(dst), check=True, stdout=subprocess.DEVNULL)
        fetched = True
    except Exception:
        shutil.rmtree(dst, ignore_errors=True)
    if not fetched:
        subprocess.run(['git', 'clone', repo_url, str(dst)], check=True)
        subprocess.run(['git', 'checkout', '--detach', commit_sha], cwd=str(dst), check=True)
    if recurse_submodules:
        subprocess.run(['git', 'submodule', 'update', '--init', '--recursive', '--depth', '1'], cwd=str(dst), check=True)
    return dst

def _run_matting_hr(item, in_file, out_dir):
    _pip_install('transformers', 'timm', 'einops', 'kornia', 'pillow', 'torchvision')
    from PIL import Image
    from torchvision import transforms
    from transformers import AutoModelForImageSegmentation

    model_id = item.get('model') or 'ZhengPeng7/BiRefNet_HR'
    params = item.get('params') or {}
    max_frames = int(params.get('max_frames') or 90)
    model = AutoModelForImageSegmentation.from_pretrained(model_id, trust_remote_code=True).to(device).eval()
    if device == 'cuda':
        model.half()
    tfm = transforms.Compose([
        transforms.Resize((2048, 2048)),
        transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])
    suffix = in_file.suffix.lower()
    outputs = []
    if suffix in ('.png', '.jpg', '.jpeg', '.webp'):
        orig = Image.open(in_file).convert('RGB')
        x = tfm(orig).unsqueeze(0).to(device)
        if device == 'cuda':
            x = x.half()
        with torch.no_grad():
            pred = model(x)[-1].sigmoid().float().cpu()[0].squeeze()
        mask = transforms.ToPILImage()(pred).resize(orig.size)
        rgba = orig.copy()
        rgba.putalpha(mask)
        out_png = out_dir / f'{in_file.stem}_hr_rgba.png'
        rgba.save(out_png)
        outputs.append(out_png.name)
    else:
        _, _, fps = _probe_fps_and_dims(in_file)
        frames_dir = out_dir / '_tmp_frames'
        rgba_dir = out_dir / '_tmp_rgba'
        frames_dir.mkdir(parents=True, exist_ok=True)
        rgba_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run([
            'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
            '-i', str(in_file), '-frames:v', str(max_frames),
            '-start_number', '0', str(frames_dir / '%05d.png'),
        ], check=True)
        frames = sorted(frames_dir.glob('*.png'))
        total_f = len(frames)
        for idx, fp in enumerate(frames):
            orig = Image.open(fp).convert('RGB')
            x = tfm(orig).unsqueeze(0).to(device)
            if device == 'cuda':
                x = x.half()
            with torch.no_grad():
                pred = model(x)[-1].sigmoid().float().cpu()[0].squeeze()
            mask = transforms.ToPILImage()(pred).resize(orig.size)
            rgba = orig.copy()
            rgba.putalpha(mask)
            rgba.save(rgba_dir / f'{idx:05d}.png')
            if (idx + 1) % 15 == 0 or (idx + 1) == total_f:
                print(f'[openedit-cloud] matting-hr frame {idx + 1}/{total_f}', flush=True)
        out_mov = out_dir / 'matte.mov'
        _encode_pngs_to_prores_alpha(rgba_dir, fps, out_mov)
        outputs.append(out_mov.name)
        if frames:
            mid = rgba_dir / f'{len(frames) // 2:05d}.png'
            shutil.copy2(mid, out_dir / 'preview_mid.png')
            outputs.append('preview_mid.png')
        shutil.rmtree(frames_dir, ignore_errors=True)
        shutil.rmtree(rgba_dir, ignore_errors=True)
    del model
    return {'model_id': model_id, 'outputs': outputs}

def _run_sam2(item, in_file, out_dir):
    _pip_install('transformers', 'accelerate', 'pillow', 'numpy')
    import numpy as np
    from PIL import Image
    import transformers

    model_id = item.get('model') or 'facebook/sam2.1-hiera-large'
    params = item.get('params') or {}
    max_frames = int(params.get('max_frames') or 60)
    w, h, fps = _probe_fps_and_dims(in_file)

    frames_dir = out_dir / '_sam2_frames'
    masks_dir = out_dir / '_sam2_masks'
    rgba_dir = out_dir / '_sam2_rgba'
    for d in (frames_dir, masks_dir, rgba_dir):
        d.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
        '-i', str(in_file), '-frames:v', str(max_frames),
        '-start_number', '0', str(frames_dir / '%05d.png'),
    ], check=True)
    frame_paths = sorted(frames_dir.glob('*.png'))
    if not frame_paths:
        raise RuntimeError(f'No frames decoded from {in_file}')
    pil_frames = [Image.open(p).convert('RGB') for p in frame_paths]

    raw_points = params.get('points') or []
    if isinstance(raw_points, str):
        raw_points = [raw_points]
    in_pts, in_lbls = [], []
    for spec in raw_points:
        xy, _, lbl = str(spec).partition(':')
        px, py = [float(v.strip()) for v in xy.split(',', 1)]
        in_pts.append([px, py])
        in_lbls.append(int(lbl) if lbl.strip() else 1)
    box_spec = params.get('box')
    in_box = None
    if box_spec and len(box_spec) == 4:
        bx, by, bw, bh = [float(v) for v in box_spec]
        in_box = [bx, by, bx + bw, by + bh]

    Sam2VideoModel = getattr(transformers, 'Sam2VideoModel', None)
    Sam2VideoProcessor = getattr(transformers, 'Sam2VideoProcessor', None)
    Sam2Model = getattr(transformers, 'Sam2Model', None)
    Sam2Processor = getattr(transformers, 'Sam2Processor', None)

    mask_arrays = []
    backend_used = 'transformers_sam2_video'
    if Sam2VideoModel is not None and Sam2VideoProcessor is not None:
        try:
            dtype = torch.bfloat16 if device == 'cuda' else torch.float32
            proc = Sam2VideoProcessor.from_pretrained(model_id)
            mdl = Sam2VideoModel.from_pretrained(model_id).to(device, dtype=dtype).eval()
            sess = proc.init_video_session(video=pil_frames, inference_device=device, dtype=dtype)
            ann_idx = int(params.get('frame_idx') or 0)
            prompt_kw = dict(inference_session=sess, frame_idx=ann_idx, obj_ids=1)
            if in_pts:
                prompt_kw['input_points'] = [[in_pts]]
                prompt_kw['input_labels'] = [[in_lbls]]
            if in_box:
                prompt_kw['input_boxes'] = [[in_box]]
            proc.add_inputs_to_inference_session(**prompt_kw)
            with torch.no_grad():
                mdl(inference_session=sess, frame_idx=ann_idx)
                for out_obj in mdl.propagate_in_video_iterator(inference_session=sess):
                    masks = proc.post_process_masks(
                        [out_obj.pred_masks], original_sizes=[[sess.video_height, sess.video_width]], binarize=True
                    )[0]
                    m0 = masks[0]
                    m2d = m0[0] if m0.ndim == 3 else m0
                    arr = (m2d.detach().cpu().numpy() > 0).astype(np.uint8) * 255
                    mask_arrays.append(arr)
            del mdl
        except Exception as vid_exc:
            print(f'[sam2] video session fallback to per-frame Sam2Model: {vid_exc}')
            mask_arrays = []

    if not mask_arrays:
        if Sam2Model is None or Sam2Processor is None:
            raise RuntimeError('transformers Sam2VideoModel/Sam2Model unavailable in installed transformers version')
        backend_used = 'transformers_sam2_image_seed'
        dtype = torch.bfloat16 if device == 'cuda' else torch.float32
        proc = Sam2Processor.from_pretrained(model_id)
        mdl = Sam2Model.from_pretrained(model_id).to(device, dtype=dtype).eval()
        cur_pts = [[in_pts]] if in_pts else None
        cur_lbls = [[in_lbls]] if in_pts else None
        cur_box = [[in_box]] if in_box else None
        for idx, img in enumerate(pil_frames):
            pk = {'images': img, 'return_tensors': 'pt'}
            if cur_pts:
                pk['input_points'] = cur_pts
                pk['input_labels'] = cur_lbls
            if cur_box:
                pk['input_boxes'] = cur_box
            inp = proc(**pk).to(device)
            if device == 'cuda' and 'pixel_values' in inp:
                inp['pixel_values'] = inp['pixel_values'].to(dtype)
            with torch.no_grad():
                outputs = mdl(**inp)
            masks = proc.post_process_masks(outputs.pred_masks.cpu(), inp['original_sizes'])[0]
            m0 = masks[0]
            m2d = m0[0] if m0.ndim == 3 else m0
            arr = (m2d.numpy() > 0).astype(np.uint8) * 255
            mask_arrays.append(arr)
        del mdl

    samples = []
    for idx, (img, arr) in enumerate(zip(pil_frames, mask_arrays)):
        Image.fromarray(arr, mode='L').save(masks_dir / f'{idx:05d}.png')
        rgba = img.copy()
        rgba.putalpha(Image.fromarray(arr, mode='L'))
        rgba.save(rgba_dir / f'{idx:05d}.png')
        ys, xs = np.where(arr > 0)
        area = int(xs.size)
        cx = round(float(xs.mean()), 2) if area else round(w / 2.0, 2)
        cy = round(float(ys.mean()), 2) if area else round(h / 2.0, 2)
        samples.append({'frame': idx, 'time_s': round(idx / max(fps, 1.0), 4), 'x': cx, 'y': cy, 'area_px': area})

    out_mov = out_dir / 'matte.mov'
    out_mask = out_dir / 'mask.mp4'
    _encode_pngs_to_prores_alpha(rgba_dir, fps, out_mov)
    _encode_pngs_to_mp4(masks_dir, fps, out_mask)
    mid_idx = len(pil_frames) // 2
    shutil.copy2(rgba_dir / f'{mid_idx:05d}.png', out_dir / 'preview_mid.png')
    tracking_path = out_dir / 'tracking.json'
    tracking_path.write_text(json.dumps({
        'method': 'sam2_mask_centroid',
        'backend': backend_used,
        'model': model_id,
        'fps': fps,
        'width': w,
        'height': h,
        'frames': len(samples),
        'samples': samples,
    }, ensure_ascii=False, indent=2), encoding='utf-8')
    for d in (frames_dir, masks_dir, rgba_dir):
        shutil.rmtree(d, ignore_errors=True)
    return {'model_id': model_id, 'backend': backend_used, 'frames': len(samples), 'outputs': ['matte.mov', 'mask.mp4', 'preview_mid.png', 'tracking.json']}

def _run_music_gen_xl(item, _in_file, out_dir):
    params = item.get('params') or {}
    dit_model = item.get('model') or 'acestep-v15-xl-turbo'
    lm_model = str(params.get('lm_model') or 'acestep-5Hz-lm-4B').strip()
    caption = str(params.get('prompt') or 'cinematic trailer synth pulse, epic orchestral hybrid strings and deep taiko drums, 120 bpm').strip()
    lyrics = str(params.get('lyrics') or '[Instrumental]').strip() or '[Instrumental]'
    duration = float(params.get('duration') or 20.0)
    steps = int(params.get('steps') or (8 if 'turbo' in dit_model else 32))
    thinking = bool(params.get('thinking', True))

    repo = Path('/content/ACE-Step-1.5')
    if not repo.is_dir():
        _git_clone_pinned('acestep', repo)
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    import importlib, importlib.util
    _req_mods = ('acestep', 'einops', 'soundfile', 'diffusers', 'peft', 'loguru', 'vector_quantize_pytorch', 'diskcache', 'yaml', 'modelscope')
    if any(importlib.util.find_spec(m) is None for m in _req_mods):
        _pip_install(
            'huggingface_hub', 'transformers>=4.56.0,<4.58.0', 'accelerate', 'safetensors',
            'einops', 'soundfile', 'scipy', 'loguru', 'vector-quantize-pytorch',
            'diffusers>=0.37.0', 'peft', 'toml', 'diskcache', 'pyyaml', 'modelscope', 'numba',
        )
        for _mk in list(sys.modules):
            if _mk == 'diffusers' or _mk.startswith('diffusers.'):
                sys.modules.pop(_mk, None)
        importlib.invalidate_caches()
        if str(repo) not in sys.path:
            sys.path.insert(0, str(repo))
    try:
        from diffusers.models import AutoencoderOobleck  # noqa: F401
    except ImportError:
        _pip_install('--force-reinstall', '--no-deps', 'diffusers==0.37.0')
        for _mk in list(sys.modules):
            if _mk == 'diffusers' or _mk.startswith('diffusers.'):
                sys.modules.pop(_mk, None)
        importlib.invalidate_caches()
        from diffusers.models import AutoencoderOobleck  # noqa: F401

    from huggingface_hub import snapshot_download
    import soundfile as _sf
    import torchaudio as _ta
    ckpt_dir = repo / 'checkpoints'
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    os.environ['ACESTEP_CHECKPOINTS_DIR'] = str(ckpt_dir)
    dl_targets = [('ACE-Music/Ace-Step1.5', ckpt_dir), (f'ACE-Music/{dit_model}', ckpt_dir / dit_model)]
    if lm_model and lm_model.lower() != 'none':
        dl_targets.append((f'ACE-Music/{lm_model}', ckpt_dir / lm_model))

    # Ensure core + XL DiT + LM checkpoints exist on disk
    for repo_id, dst in dl_targets:
        if not dst.exists() or not any(dst.iterdir()):
            allow = ['vae/*', 'Qwen3-Embedding-0.6B/*'] if repo_id == 'ACE-Music/Ace-Step1.5' else None
            snapshot_download(repo_id=repo_id, local_dir=str(dst), allow_patterns=allow)
    for core_sub in ('vae', 'Qwen3-Embedding-0.6B'):
        if not (ckpt_dir / core_sub).is_dir():
            snapshot_download(repo_id='ACE-Music/Ace-Step1.5', local_dir=str(ckpt_dir), allow_patterns=[f'{core_sub}/*'])

    from acestep.handler import AceStepHandler
    from acestep.llm_inference import LLMHandler
    from acestep.inference import GenerationConfig, GenerationParams, generate_music

    dit_handler = AceStepHandler()
    init_sig = inspect.signature(dit_handler.initialize_service).parameters
    init_kw = {'config_path': dit_model, 'device': device, 'use_flash_attention': False, 'compile_model': False, 'offload_to_cpu': vram_gb < 28.0}
    if 'project_root' in init_sig:
        init_kw['project_root'] = str(repo)
    if 'checkpoint_dir' in init_sig:
        init_kw['checkpoint_dir'] = str(ckpt_dir)
    filtered_init_kw = {k: v for k, v in init_kw.items() if k in init_sig}
    init_msg, init_ok = dit_handler.initialize_service(**filtered_init_kw)
    if not init_ok:
        raise RuntimeError(f'ACE-Step 1.5 XL init failed: {init_msg}')

    llm_handler = LLMHandler()
    lm_active = False
    if lm_model and lm_model.lower() != 'none' and (ckpt_dir / lm_model).is_dir() and hasattr(llm_handler, 'initialize'):
        try:
            lm_sig = inspect.signature(llm_handler.initialize).parameters
            lm_kw = {'checkpoint_dir': str(ckpt_dir), 'lm_model_path': lm_model, 'backend': 'pt', 'device': device, 'offload_to_cpu': vram_gb < 28.0}
            lm_res = llm_handler.initialize(**{k: v for k, v in lm_kw.items() if k in lm_sig})
            if isinstance(lm_res, tuple):
                lm_msg, lm_active = lm_res[0], bool(lm_res[1])
                if not lm_active:
                    print(f'[music-gen-xl] LM init warning: {lm_msg}', flush=True)
            else:
                lm_active = True
        except Exception as lm_exc:
            print(f'[music-gen-xl] LM fallback (no thinking): {lm_exc}', flush=True)
            lm_active = False

    gen_sig = inspect.signature(GenerationParams).parameters
    p_kw = {
        'task_type': 'text2music',
        'caption': caption,
        'lyrics': lyrics,
        'instrumental': (lyrics == '[Instrumental]'),
        'duration': duration,
        'inference_steps': steps,
        'thinking': bool(thinking and lm_active),
        'use_cot_metas': bool(thinking and lm_active),
        'use_cot_caption': False,
        'use_cot_language': False,
    }
    if params.get('bpm') is not None:
        p_kw['bpm'] = int(params['bpm'])
    if params.get('seed') is not None:
        p_kw['seed'] = int(params['seed'])
    g_params = GenerationParams(**{k: v for k, v in p_kw.items() if k in gen_sig})
    seed_val = params.get('seed')
    g_cfg = GenerationConfig(
        batch_size=1,
        use_random_seed=(seed_val is None),
        seeds=[int(seed_val)] if seed_val is not None else None,
        audio_format='wav',
    )
    save_tmp = out_dir / '_acestep_raw'
    save_tmp.mkdir(parents=True, exist_ok=True)
    _orig_ta_save = getattr(_ta, 'save', None)
    def _safe_ta_save(uri, src, sample_rate, *args, **kwargs):
        try:
            if _orig_ta_save is not None:
                return _orig_ta_save(uri, src, sample_rate, *args, **kwargs)
        except Exception as _ta_exc:
            print(f'[music-gen-xl] torchaudio.save fallback to soundfile: {_ta_exc}', flush=True)
        arr = src.detach().cpu().float().numpy()
        if arr.ndim == 2:
            arr = arr.T
        _sf.write(str(uri), arr, int(sample_rate))
    _ta.save = _safe_ta_save
    try:
        res = generate_music(dit_handler, llm_handler, g_params, g_cfg, save_dir=str(save_tmp))
    finally:
        if _orig_ta_save is not None:
            _ta.save = _orig_ta_save
    if not getattr(res, 'success', True):
        raise RuntimeError(f'ACE-Step 1.5 XL failed: {getattr(res, "error", None) or getattr(res, "status_message", res)}')
    audios = getattr(res, 'audios', None) or []
    gen_path = audios[0].get('path') if audios and isinstance(audios[0], dict) else None
    if (not gen_path or not Path(gen_path).is_file()) and audios and isinstance(audios[0], dict) and audios[0].get('tensor') is not None:
        arr = audios[0]['tensor'].detach().cpu().float().numpy()
        if arr.ndim == 2:
            arr = arr.T
        sr_out = int(audios[0].get('sample_rate') or 48000)
        fallback_raw = save_tmp / 'raw_tensor.wav'
        _sf.write(str(fallback_raw), arr, sr_out)
        gen_path = str(fallback_raw)
    if not gen_path or not Path(gen_path).is_file():
        raise RuntimeError(f'ACE-Step XL produced no audio path: {res}')
    out_wav = out_dir / 'music.wav'
    subprocess.run([
        'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
        '-i', str(gen_path), '-ar', '48000', '-ac', '2', '-c:a', 'pcm_s16le', str(out_wav),
    ], check=True)
    shutil.rmtree(save_tmp, ignore_errors=True)
    del dit_handler, llm_handler
    return {'model_id': f'{dit_model}+{lm_model if lm_active else "no-lm"}', 'lm_active': lm_active, 'outputs': ['music.wav']}

def _fmt_ass_ts(sec):
    cs = max(0, int(round(float(sec) * 100.0)))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, cs_rem = divmod(rem, 100)
    return f'{h:d}:{m:02d}:{s:02d}.{cs_rem:02d}'

def _write_karaoke_ass(segments, out_path):
    hdr = (
        '[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\n\n'
        '[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, '
        'Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, '
        'MarginL, MarginR, MarginV, Encoding\n'
        'Style: Karaoke,Noto Sans CJK SC,58,&H0000E5FF,&H00FFFFFF,&H0010141A,&H80000000,-1,0,0,0,100,100,0,0,1,3,1,2,40,40,72,1\n\n'
        '[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
    )
    lines = [hdr]
    for seg in segments:
        words = seg.get('words') or []
        if not words:
            continue
        s0 = float(seg.get('start') or words[0].get('start') or 0.0)
        s1 = float(seg.get('end') or words[-1].get('end') or s0 + 1.0)
        body = ''
        for w in words:
            ws = float(w.get('start') or s0)
            we = float(w.get('end') or ws + 0.1)
            dur_cs = max(1, int(round((we - ws) * 100.0)))
            tok = str(w.get('word') or '').replace('{', '').replace('}', '')
            body += f'{{\\kf{dur_cs}}}{tok} '
        lines.append(f'Dialogue: 0,{_fmt_ass_ts(s0)},{_fmt_ass_ts(s1)},Karaoke,,0,0,0,,{body.strip()}\n')
    Path(out_path).write_text(''.join(lines), encoding='utf-8')

def _run_transcribe(item, in_file, out_dir):
    params = item.get('params') or {}
    lang = params.get('language')
    if isinstance(lang, str) and lang.strip().lower() in ('', 'auto'):
        lang = None
    word_align = bool(params.get('word_align', True))
    diarize = bool(params.get('diarize', False))
    emit_karaoke = bool(params.get('emit_karaoke_ass', word_align))
    backend_pref = str(params.get('backend') or 'auto').strip().lower()
    audio_wav = out_dir / '_asr_16k.wav'
    subprocess.run([
        'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
        '-i', str(in_file), '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', str(audio_wav),
    ], check=True)

    segments = []
    model_id = item.get('model') or 'openai/whisper-large-v3'
    pt_id = 'openai/whisper-large-v3' if model_id == 'Systran/faster-whisper-large-v3' else model_id
    backend_used = None
    align_warning = None
    diarize_warning = None
    detected_lang = lang

    if (word_align or diarize) and backend_pref != 'transformers':
        try:
            uv_exe = _ensure_uv()
            if not uv_exe:
                raise RuntimeError('uv executable unavailable for WhisperX venv')
            wx_venv = Path('/content/oe_venvs/whisperx')
            wx_py = wx_venv / 'bin' / 'python'
            wx_marker = wx_venv / '.wx_ready_v2'
            if wx_venv.is_dir() and not wx_marker.is_file():
                shutil.rmtree(wx_venv, ignore_errors=True)
            if not wx_py.is_file():
                wx_venv.parent.mkdir(parents=True, exist_ok=True)
                subprocess.run([uv_exe, 'venv', '--python', '3.11', '--seed', str(wx_venv)], check=True)
            site_pkgs = next(wx_venv.glob('lib/python3.*/site-packages'), None)
            if not wx_marker.is_file() and site_pkgs is not None and MODELS_CACHE_MODE in ('auto', 'drive_only'):
                tmp_env_tar = Path('/tmp/oe_wx_site_packages.tar')
                try:
                    if _drive.download_file('models/env_whisperx_py311_v2/site_packages.tar', tmp_env_tar, skip_if_same_size=False):
                        print('[openedit-cloud] restoring WhisperX venv from Drive cache...', flush=True)
                        with tarfile.open(tmp_env_tar, 'r') as _tf:
                            _tf.extractall(site_pkgs)
                        tmp_env_tar.unlink(missing_ok=True)
                        chk_nv_libs = [str(p) for p in wx_venv.glob('lib/python*/site-packages/nvidia/*/lib') if p.is_dir()]
                        chk_ld_cur = os.environ.get('LD_LIBRARY_PATH', '')
                        chk_ld = ':'.join([*chk_nv_libs, *([chk_ld_cur] if chk_ld_cur else [])])
                        chk_env = {**os.environ, 'MPLBACKEND': 'Agg'}
                        chk_env.pop('HF_HUB_ENABLE_HF_TRANSFER', None)
                        if chk_ld:
                            chk_env['LD_LIBRARY_PATH'] = chk_ld
                        chk = subprocess.run(
                            [str(wx_py), '-c', 'import whisperx, torch, soundfile'],
                            env=chk_env,
                            capture_output=True, text=True,
                        )
                        if chk.returncode == 0:
                            wx_marker.touch()
                            print('[openedit-cloud] restored WhisperX venv from Drive cache', flush=True)
                        else:
                            print('[openedit-cloud] cached WhisperX venv check failed; rebuilding cleanly...', flush=True)
                            shutil.rmtree(site_pkgs, ignore_errors=True)
                            site_pkgs.mkdir(parents=True, exist_ok=True)
                except Exception as _env_exc:
                    tmp_env_tar.unlink(missing_ok=True)
                    print(f'[openedit-cloud] WhisperX venv cache restore warning: {_env_exc}', flush=True)
            if not wx_marker.is_file():
                print('[openedit-cloud] setting up isolated WhisperX venv...', flush=True)
                subprocess.run([uv_exe, 'pip', 'install', '--python', str(wx_py), '-q', 'whisperx', 'torchvision', 'soundfile'], check=True)
                wx_marker.touch()
                site_pkgs = site_pkgs or next(wx_venv.glob('lib/python3.*/site-packages'), None)
                if site_pkgs is not None and MODELS_CACHE_MODE in ('auto', 'refresh'):
                    tmp_env_tar = Path('/tmp/oe_wx_site_packages.tar')
                    try:
                        def _wx_venv_filter(ti):
                            nm = ti.name.replace('\\', '/')
                            if '/__pycache__' in nm or nm.endswith('.pyc'):
                                return None
                            return ti
                        print('[openedit-cloud] caching WhisperX venv to Drive...', flush=True)
                        with tarfile.open(tmp_env_tar, 'w') as _tf:
                            _tf.add(site_pkgs, arcname='.', filter=_wx_venv_filter)
                        _drive.upload_file(tmp_env_tar, 'models/env_whisperx_py311_v2', skip_if_same_size=False)
                    except Exception as _up_env_exc:
                        print(f'[openedit-cloud] WhisperX venv cache upload warning: {_up_env_exc}', flush=True)
                    finally:
                        tmp_env_tar.unlink(missing_ok=True)

            wx_models_dir = _model_cache.local_root / 'whisperx_models_v1'
            wx_models_marker = wx_models_dir / '.extracted_v1'
            tmp_mdl_tar = Path('/tmp/oe_wx_models.tar')
            wx_models_restored = wx_models_marker.is_file()
            if not wx_models_restored and MODELS_CACHE_MODE in ('auto', 'drive_only'):
                try:
                    if _drive.download_file('models/whisperx_models_v1/wx_models.tar', tmp_mdl_tar, skip_if_same_size=False):
                        wx_models_dir.mkdir(parents=True, exist_ok=True)
                        with tarfile.open(tmp_mdl_tar, 'r') as _tf:
                            _tf.extractall(wx_models_dir)
                        tmp_mdl_tar.unlink(missing_ok=True)
                        wx_models_marker.touch()
                        wx_models_restored = True
                        print('[openedit-cloud] restored WhisperX models from Drive cache', flush=True)
                except Exception as _mdl_exc:
                    tmp_mdl_tar.unlink(missing_ok=True)
                    print(f'[openedit-cloud] WhisperX models restore warning: {_mdl_exc}', flush=True)
            for _sub_d in ('hf', 'torch', 'xdg'):
                (wx_models_dir / _sub_d).mkdir(parents=True, exist_ok=True)

            def _dir_real_bytes(root_p):
                tot = 0
                if root_p.is_dir():
                    for _p in root_p.rglob('*'):
                        if not _p.is_symlink() and _p.is_file():
                            try:
                                tot += _p.stat().st_size
                            except OSError:
                                pass
                return tot

            before_bytes = _dir_real_bytes(wx_models_dir)
            wx_out = out_dir / '_wx_result.json'
            wx_script = out_dir / '_wx_worker.py'
            wx_script.write_text('''import json, os, sys
os.environ['MPLBACKEND'] = 'Agg'
import torch
try:
    import omegaconf
    if hasattr(torch.serialization, "add_safe_globals"):
        torch.serialization.add_safe_globals([omegaconf.listconfig.ListConfig, omegaconf.dictconfig.DictConfig])
except Exception:
    pass
import whisperx

cfg = json.loads(open(sys.argv[1], encoding="utf-8").read())
dev = "cuda" if torch.cuda.is_available() else "cpu"
ctype = "float16" if dev == "cuda" else "int8"
audio = whisperx.load_audio(cfg["audio"])
mdl_name = "large-v3" if "large-v3" in cfg["model"] else cfg["model"]
model = whisperx.load_model(mdl_name, dev, compute_type=ctype, language=cfg.get("language"))
res = model.transcribe(audio, batch_size=16 if dev == "cuda" else 4)
lang_code = res.get("language") or cfg.get("language") or "en"
diarize_warn = None
if cfg.get("word_align"):
    model_a, metadata = whisperx.load_align_model(language_code=lang_code, device=dev)
    res = whisperx.align(res["segments"], model_a, metadata, audio, dev, return_char_alignments=False)
if cfg.get("diarize"):
    hf_tok = (os.environ.get("HF_TOKEN") or "").strip()
    if not hf_tok:
        diarize_warn = "diarize skipped: HF_TOKEN not set"
        if cfg.get("require_diarize"):
            raise RuntimeError("WhisperX diarization requires HF_TOKEN")
    else:
        DiarizeCls = getattr(whisperx, "DiarizationPipeline", None)
        if DiarizeCls is None:
            from whisperx.diarize import DiarizationPipeline as DiarizeCls
        dp = DiarizeCls(use_auth_token=hf_tok, device=dev)
        dkw = {}
        if cfg.get("min_speakers") is not None:
            dkw["min_speakers"] = int(cfg["min_speakers"])
        if cfg.get("max_speakers") is not None:
            dkw["max_speakers"] = int(cfg["max_speakers"])
        diarize_segs = dp(audio, **dkw)
        res = whisperx.assign_word_speakers(diarize_segs, res)
segs = []
for s in res.get("segments") or []:
    words = [
        {"word": str(w.get("word") or "").strip(), "start": round(float(w.get("start", s["start"])), 3), "end": round(float(w.get("end", s["end"])), 3)}
        for w in (s.get("words") or []) if "start" in w and "end" in w
    ]
    item_out = {"start": round(float(s["start"]), 3), "end": round(float(s["end"]), 3), "text": str(s.get("text") or "").strip(), "words": words}
    if s.get("speaker"):
        item_out["speaker"] = s["speaker"]
    segs.append(item_out)
with open(sys.argv[2], "w", encoding="utf-8") as fh:
    json.dump({"language": lang_code, "segments": segs, "diarize_warning": diarize_warn}, fh, ensure_ascii=False)
''', encoding='utf-8')
            wx_cfg = out_dir / '_wx_cfg.json'
            wx_cfg.write_text(json.dumps({
                'audio': str(audio_wav), 'model': model_id, 'language': lang,
                'word_align': word_align, 'diarize': diarize,
                'require_diarize': bool(params.get('require_diarize', False)),
                'min_speakers': params.get('min_speakers'), 'max_speakers': params.get('max_speakers'),
            }), encoding='utf-8')
            wx_nv_libs = [str(p) for p in wx_venv.glob('lib/python*/site-packages/nvidia/*/lib') if p.is_dir()]
            cur_ld = os.environ.get('LD_LIBRARY_PATH', '')
            joined_ld = ':'.join([*wx_nv_libs, *([cur_ld] if cur_ld else [])])
            wx_env = {**os.environ, 'TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD': '1', 'MPLBACKEND': 'Agg'}
            wx_env.pop('HF_HUB_ENABLE_HF_TRANSFER', None)
            wx_env['HF_HOME'] = str(wx_models_dir / 'hf')
            wx_env['TORCH_HOME'] = str(wx_models_dir / 'torch')
            wx_env['XDG_CACHE_HOME'] = str(wx_models_dir / 'xdg')
            if joined_ld:
                wx_env['LD_LIBRARY_PATH'] = joined_ld
            subprocess.run([str(wx_py), str(wx_script), str(wx_cfg), str(wx_out)], env=wx_env, check=True)
            after_bytes = _dir_real_bytes(wx_models_dir)
            if MODELS_CACHE_MODE in ('auto', 'refresh') and (not wx_models_restored or (after_bytes - before_bytes) > 10 * 1024 * 1024):
                try:
                    def _wx_mdl_filter(ti):
                        nm = ti.name.replace('\\', '/')
                        if '/.locks' in nm or nm.endswith('/.locks') or nm.endswith('.extracted_v1'):
                            return None
                        return ti
                    print('[openedit-cloud] caching WhisperX models to Drive...', flush=True)
                    with tarfile.open(tmp_mdl_tar, 'w') as _tf:
                        _tf.add(wx_models_dir, arcname='.', filter=_wx_mdl_filter)
                    _drive.upload_file(tmp_mdl_tar, 'models/whisperx_models_v1', skip_if_same_size=False)
                    wx_models_marker.touch()
                except Exception as _up_mdl_exc:
                    print(f'[openedit-cloud] WhisperX models cache upload warning: {_up_mdl_exc}', flush=True)
                finally:
                    tmp_mdl_tar.unlink(missing_ok=True)
            wx_data = json.loads(wx_out.read_text(encoding='utf-8'))
            segments = wx_data.get('segments') or []
            detected_lang = wx_data.get('language') or detected_lang
            diarize_warning = wx_data.get('diarize_warning')
            backend_used = 'whisperx:large-v3'
            wx_out.unlink(missing_ok=True)
            wx_script.unlink(missing_ok=True)
            wx_cfg.unlink(missing_ok=True)
        except Exception as wx_exc:
            if backend_pref == 'whisperx':
                raise
            align_warning = f'WhisperX fallback to transformers: {str(wx_exc)[:260]}'

    if backend_used is None:
        _pip_install('transformers>=4.56.0,<4.58.0', 'accelerate', 'soundfile')
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, pipeline
        torch_dtype = torch.float16 if device == 'cuda' else torch.float32
        mdl = AutoModelForSpeechSeq2Seq.from_pretrained(pt_id, torch_dtype=torch_dtype, low_cpu_mem_usage=True).to(device)
        proc = AutoProcessor.from_pretrained(pt_id)
        pipe = pipeline(
            'automatic-speech-recognition',
            model=mdl,
            tokenizer=proc.tokenizer,
            feature_extractor=proc.feature_extractor,
            torch_dtype=torch_dtype,
            device=0 if device == 'cuda' else -1,
        )
        gen_kw = {'language': lang, 'task': 'transcribe'} if lang else {'task': 'transcribe'}
        out = pipe(str(audio_wav), chunk_length_s=30, return_timestamps=True, generate_kwargs=gen_kw)
        chunks = out.get('chunks') or [{'timestamp': (0.0, 5.0), 'text': out.get('text', '')}]
        for ch in chunks:
            ts = ch.get('timestamp') or (0.0, 0.0)
            s0 = float(ts[0] or 0.0)
            s1 = float(ts[1] if ts[1] is not None else s0 + 2.0)
            segments.append({'start': round(s0, 3), 'end': round(s1, 3), 'text': str(ch.get('text') or '').strip()})
        backend_used = f'transformers:{pt_id}'
        del pipe, mdl

    text_all = ' '.join(s['text'] for s in segments if s.get('text')).strip()
    (out_dir / 'transcript.json').write_text(
        json.dumps({
            'segments': segments, 'textAll': text_all, 'language': detected_lang,
            'model': model_id, 'backend': backend_used,
            'align_warning': align_warning, 'diarize_warning': diarize_warning,
        }, ensure_ascii=False, indent=2),
        encoding='utf-8',
    )
    txt_lines = [
        f"[{s['start']:.2f}->{s['end']:.2f}] " + (f"{s['speaker']}: " if s.get('speaker') else '') + s['text']
        for s in segments
    ]
    (out_dir / 'transcript.txt').write_text('\n'.join(txt_lines) + '\n', encoding='utf-8')
    srt_lines = []
    for idx, s in enumerate(segments, 1):
        prefix = f"[{s['speaker']}] " if s.get('speaker') else ''
        srt_lines.extend([str(idx), f"{_fmt_srt_ts(s['start'])} --> {_fmt_srt_ts(s['end'])}", prefix + s['text'], ''])
    (out_dir / '字幕.srt').write_text('\n'.join(srt_lines), encoding='utf-8')
    outputs = ['transcript.json', 'transcript.txt', '字幕.srt']
    if emit_karaoke and any(s.get('words') for s in segments):
        _write_karaoke_ass(segments, out_dir / 'karaoke.ass')
        outputs.append('karaoke.ass')
    audio_wav.unlink(missing_ok=True)
    word_count = sum(len(s.get('words') or []) for s in segments)
    return {
        'model_id': model_id, 'backend': backend_used, 'language': detected_lang,
        'segments': len(segments), 'words': word_count,
        'align_warning': align_warning, 'diarize_warning': diarize_warning, 'outputs': outputs,
    }

def _run_separate(item, in_file, out_dir):
    try:
        _pip_install('demucs-infer', 'soundfile')
        from demucs_infer.pretrained import get_model
        from demucs_infer.apply import apply_model
    except Exception as _di_exc:
        print(f'[separate] demucs-infer fallback to demucs --no-deps: {_di_exc}', flush=True)
        _pip_install('dora-search', 'einops', 'julius', 'openunmix', 'pyyaml', 'tqdm', 'soundfile')
        _pip_install('--no-deps', 'demucs')
        from demucs.pretrained import get_model
        from demucs.apply import apply_model
    import soundfile as _sf

    model_id = item.get('model') or 'htdemucs_ft'
    in_wav = out_dir / '_sep_in.wav'
    subprocess.run([
        'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
        '-i', str(in_file), '-ar', '44100', '-ac', '2', '-c:a', 'pcm_s16le', str(in_wav),
    ], check=True)
    mdl = get_model(model_id)
    mdl.to(device).eval()
    wav_np, sr_in = _sf.read(str(in_wav), dtype='float32', always_2d=True)
    ref = torch.from_numpy(wav_np.T.copy()).unsqueeze(0).to(device)
    with torch.no_grad():
        sources = apply_model(mdl, ref, device=device, shifts=1, split=True, overlap=0.25)[0].detach().cpu()
    stem_names = list(getattr(mdl, 'sources', ('drums', 'bass', 'other', 'vocals')))
    sep_tmp = out_dir / '_demucs_raw'
    sep_tmp.mkdir(parents=True, exist_ok=True)
    outputs = []
    non_vocal = []
    for stem_name, tensor in zip(stem_names, sources):
        raw_stem = sep_tmp / f'{stem_name}.wav'
        _sf.write(str(raw_stem), tensor.float().numpy().T, int(sr_in))
        dst = out_dir / f'{stem_name}.wav'
        subprocess.run([
            'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
            '-i', str(raw_stem), '-ar', '48000', '-ac', '2', '-c:a', 'pcm_s16le', str(dst),
        ], check=True)
        outputs.append(dst.name)
        if stem_name != 'vocals':
            non_vocal.append(dst)
    if non_vocal:
        acc_out = out_dir / 'accompaniment.wav'
        if len(non_vocal) == 1:
            shutil.copy2(non_vocal[0], acc_out)
        else:
            cmd = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y']
            for p in non_vocal:
                cmd.extend(['-i', str(p)])
            cmd.extend(['-filter_complex', f'amix=inputs={len(non_vocal)}:normalize=0', '-ar', '48000', '-ac', '2', '-c:a', 'pcm_s16le', str(acc_out)])
            subprocess.run(cmd, check=True)
            outputs.append('accompaniment.wav')
    del mdl, ref, sources
    in_wav.unlink(missing_ok=True)
    shutil.rmtree(sep_tmp, ignore_errors=True)
    return {'model_id': model_id, 'outputs': outputs}

def _run_depth(item, in_file, out_dir):
    _pip_install('transformers', 'accelerate', 'pillow', 'numpy')
    import numpy as np
    from PIL import Image
    from transformers import AutoImageProcessor, AutoModelForDepthEstimation

    model_id = item.get('model') or 'depth-anything/Depth-Anything-V2-Small-hf'
    params = item.get('params') or {}
    max_frames = int(params.get('max_frames') or 60)
    _, _, fps = _probe_fps_and_dims(in_file)
    frames_dir = out_dir / '_dep_frames'
    depth_dir = out_dir / '_dep_out'
    frames_dir.mkdir(parents=True, exist_ok=True)
    depth_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
        '-i', str(in_file), '-frames:v', str(max_frames),
        '-start_number', '0', str(frames_dir / '%05d.png'),
    ], check=True)
    frame_paths = sorted(frames_dir.glob('*.png'))
    proc = AutoImageProcessor.from_pretrained(model_id)
    dtype = torch.float16 if device == 'cuda' else torch.float32
    mdl = AutoModelForDepthEstimation.from_pretrained(model_id, torch_dtype=dtype).to(device).eval()

    for idx, fp in enumerate(frame_paths):
        img = Image.open(fp).convert('RGB')
        inputs = proc(images=img, return_tensors='pt').to(device)
        if device == 'cuda' and 'pixel_values' in inputs:
            inputs['pixel_values'] = inputs['pixel_values'].to(dtype)
        with torch.no_grad():
            pred = mdl(**inputs).predicted_depth
        interp = torch.nn.functional.interpolate(
            pred.unsqueeze(1).float(), size=img.size[::-1], mode='bicubic', align_corners=False
        ).squeeze().cpu().numpy()
        dmin, dmax = float(interp.min()), float(interp.max())
        norm = ((interp - dmin) / (dmax - dmin) * 255.0) if dmax > dmin else np.zeros_like(interp)
        Image.fromarray(norm.clip(0, 255).astype(np.uint8), mode='L').save(depth_dir / f'{idx:05d}.png')

    out_mp4 = out_dir / 'depth.mp4'
    _encode_pngs_to_mp4(depth_dir, fps, out_mp4)
    shutil.copy2(depth_dir / f'{len(frame_paths) // 2:05d}.png', out_dir / 'depth_preview.png')
    shutil.rmtree(frames_dir, ignore_errors=True)
    shutil.rmtree(depth_dir, ignore_errors=True)
    del mdl
    return {'model_id': model_id, 'frames': len(frame_paths), 'outputs': ['depth.mp4', 'depth_preview.png']}

def _run_shot_search(item, in_file, out_dir):
    _pip_install('transformers', 'accelerate', 'pillow', 'numpy')
    from PIL import Image
    from transformers import AutoModel, AutoProcessor

    model_id = item.get('model') or 'google/siglip2-so400m-patch16-384'
    params = item.get('params') or {}
    queries = [str(q).strip() for q in (params.get('queries') or []) if str(q).strip()]
    sample_fps = float(params.get('sample_fps') or 1.0)
    max_frames = int(params.get('max_frames') or 60)

    frames_dir = out_dir / '_siglip_frames'
    frames_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
        '-i', str(in_file), '-vf', f'fps={sample_fps}', '-frames:v', str(max_frames),
        '-start_number', '0', str(frames_dir / '%05d.png'),
    ], check=True)
    frame_paths = sorted(frames_dir.glob('*.png'))
    if not frame_paths:
        raise RuntimeError('No frames sampled for shot-search')

    dtype = torch.bfloat16 if device == 'cuda' else torch.float32
    mdl = AutoModel.from_pretrained(model_id, torch_dtype=dtype).to(device).eval()
    proc = AutoProcessor.from_pretrained(model_id)

    imgs = [Image.open(p).convert('RGB') for p in frame_paths]
    img_inputs = proc(images=imgs, return_tensors='pt').to(device)
    if device == 'cuda' and 'pixel_values' in img_inputs:
        img_inputs['pixel_values'] = img_inputs['pixel_values'].to(dtype)
    txt_inputs = proc(text=queries, padding='max_length', max_length=64, return_tensors='pt').to(device)
    with torch.no_grad():
        img_feat = mdl.get_image_features(**img_inputs)
        if not isinstance(img_feat, torch.Tensor):
            img_feat = getattr(img_feat, 'pooler_output', None) or img_feat[0]
        txt_feat = mdl.get_text_features(**txt_inputs)
        if not isinstance(txt_feat, torch.Tensor):
            txt_feat = getattr(txt_feat, 'pooler_output', None) or txt_feat[0]
        img_feat = img_feat / img_feat.norm(dim=-1, keepdim=True)
        txt_feat = txt_feat / txt_feat.norm(dim=-1, keepdim=True)
        sims = (txt_feat.float() @ img_feat.float().T).cpu().tolist()

    matches = []
    for q_idx, query_text in enumerate(queries):
        scored = sorted(
            [{'frame': f_idx, 'time_s': round(f_idx / max(sample_fps, 0.01), 2), 'score': round(float(sc), 4)} for f_idx, sc in enumerate(sims[q_idx])],
            key=lambda x: x['score'],
            reverse=True,
        )
        matches.append({'query': query_text, 'top_matches': scored[:5]})
    (out_dir / 'matches.json').write_text(json.dumps({'model': model_id, 'matches': matches}, ensure_ascii=False, indent=2), encoding='utf-8')
    shutil.rmtree(frames_dir, ignore_errors=True)
    del mdl
    return {'model_id': model_id, 'frames_indexed': len(frame_paths), 'outputs': ['matches.json']}

def _run_render_build(item, in_file, out_dir):
    tools_dir = Path('/tmp/oe_cloud_tools')
    tools_dir.mkdir(parents=True, exist_ok=True)
    _drive.download_dir('linux-tools', tools_dir)
    subprocess.run(['apt-get', 'update', '-qq'], check=True)
    subprocess.run(['apt-get', 'install', '-y', '-qq', 'fonts-noto-cjk'], check=True)
    env = os.environ.copy()
    for app in ('filmcraft', 'effectcraft'):
        tars = sorted(tools_dir.glob(f'{app}-*-linux-*.tar.gz'))
        if tars:
            dest = tools_dir / app
            dest.mkdir(parents=True, exist_ok=True)
            with tarfile.open(tars[-1], 'r:gz') as tf:
                tf.extractall(dest, filter='data')
            bins = list(dest.rglob(f'{app}-cli'))
            if bins:
                env[f'OPENEDIT_{app.upper()}_CLI'] = str(bins[0])
    build_out = out_dir / 'build'
    subprocess.run(['openedit', 'build', '--plan', str(in_file), '--out', str(build_out), '--export'], env=env, check=True)
    return {'model_id': item.get('model'), 'outputs': ['build']}

def _load_frames_pil(path, max_frames, size_wh=None, mode='RGB'):
    from PIL import Image
    p = Path(path)
    if p.suffix.lower() in ('.png', '.jpg', '.jpeg', '.webp', '.bmp'):
        im = Image.open(p).convert(mode)
        if size_wh:
            resample = Image.NEAREST if mode == 'L' else Image.LANCZOS
            im = im.resize(size_wh, resample)
        return [im]
    tmp_dir = Path(f'/tmp/oe_dec_{int(time.monotonic() * 1000)}_{os.getpid()}')
    tmp_dir.mkdir(parents=True, exist_ok=True)
    try:
        cmd = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-i', str(p)]
        if max_frames:
            cmd.extend(['-frames:v', str(int(max_frames))])
        cmd.extend(['-start_number', '0', str(tmp_dir / '%05d.png')])
        subprocess.run(cmd, check=True)
        out = []
        resample = Image.NEAREST if mode == 'L' else Image.LANCZOS
        for fp in sorted(tmp_dir.glob('*.png')):
            im = Image.open(fp).convert(mode)
            if size_wh:
                im = im.resize(size_wh, resample)
            out.append(im)
        if not out:
            raise RuntimeError(f'No video frames decoded from {p}')
        return out
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

def _run_vace(item, in_file, out_dir):
    _pip_install('diffusers>=0.35.0', 'transformers>=4.56.0,<4.58.0', 'accelerate', 'safetensors', 'huggingface_hub', 'ftfy', 'sentencepiece', 'imageio', 'imageio-ffmpeg', 'pillow')
    import importlib
    for _mk in list(sys.modules):
        if _mk == 'diffusers' or _mk.startswith('diffusers.'):
            sys.modules.pop(_mk, None)
    importlib.invalidate_caches()

    import numpy as np
    from PIL import Image, ImageDraw
    from diffusers import AutoencoderKLWan, WanVACEPipeline
    from diffusers.schedulers.scheduling_unipc_multistep import UniPCMultistepScheduler
    from huggingface_hub import snapshot_download

    params = item.get('params') or {}
    model_id = item.get('model') or 'Wan-AI/Wan2.1-VACE-1.3B-diffusers'
    mode = str(params.get('mode') or 'flf2v').lower()
    prompt = str(params.get('prompt') or 'smooth natural cinematic motion').strip()
    negative_prompt = str(params.get('negative_prompt') or 'Bright tones, overexposed, static, blurred details, ugly, artifacts, watermark').strip()
    width = max(256, int(params.get('width') or params.get('target_width') or 480) // 16 * 16)
    height = max(256, int(params.get('height') or params.get('target_height') or 480) // 16 * 16)
    raw_frames = max(5, int(params.get('num_frames') or 17))
    num_frames = ((raw_frames - 1) // 4) * 4 + 1
    steps = int(params.get('num_inference_steps') or params.get('steps') or 20)
    guidance = float(params.get('guidance_scale') or 5.0)
    fps = int(params.get('fps') or 16)
    cond_scale = params.get('conditioning_scale', 1.0)

    cache_key = 'wan21_vace_14b' if '14b' in model_id.lower() else 'wan21_vace_1_3b'
    model_dir, cache_meta = _model_cache.ensure_dir(
        cache_key,
        lambda dst: snapshot_download(repo_id=model_id, local_dir=str(dst), ignore_patterns=['*.md', '.gitattributes']),
        source_repo=model_id,
    )

    ram_gb = (os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES')) / (1024 ** 3) if hasattr(os, 'sysconf') else 64.0
    prompt_embeds = None
    negative_prompt_embeds = None
    if ram_gb < 28.0:
        print(f'[openedit-cloud] low host RAM ({ram_gb:.1f} GB): two-stage UMT5 prompt pre-encoding...', flush=True)
        from transformers import AutoTokenizer, UMT5EncoderModel
        tok = AutoTokenizer.from_pretrained(str(model_dir), subfolder='tokenizer')
        te = UMT5EncoderModel.from_pretrained(str(model_dir), subfolder='text_encoder', torch_dtype=torch.bfloat16, low_cpu_mem_usage=True).to(device).eval()
        def _enc_t5(txt):
            ti = tok(txt, padding='max_length', max_length=512, truncation=True, add_special_tokens=True, return_attention_mask=True, return_tensors='pt')
            ids = ti.input_ids.to(device)
            amask = ti.attention_mask.to(device)
            slens = amask.gt(0).sum(dim=1).long()
            with torch.no_grad():
                emb = te(ids, amask).last_hidden_state.to(dtype=torch.bfloat16)
            trimmed = [u[:v] for u, v in zip(emb, slens)]
            padded = [torch.cat([u, u.new_zeros(512 - u.size(0), u.size(1))]) for u in trimmed]
            return torch.stack(padded, dim=0).cpu()
        prompt_embeds = _enc_t5(prompt)
        negative_prompt_embeds = _enc_t5(negative_prompt)
        del te, tok
        _cleanup_cuda()

    vae = AutoencoderKLWan.from_pretrained(str(model_dir), subfolder='vae', torch_dtype=torch.float32)
    if prompt_embeds is not None:
        pipe = WanVACEPipeline.from_pretrained(str(model_dir), text_encoder=None, tokenizer=None, vae=vae, torch_dtype=torch.bfloat16, low_cpu_mem_usage=True)
    else:
        pipe = WanVACEPipeline.from_pretrained(str(model_dir), vae=vae, torch_dtype=torch.bfloat16, low_cpu_mem_usage=True)
    flow_shift = 5.0 if max(width, height) >= 960 else 3.0
    pipe.scheduler = UniPCMultistepScheduler.from_config(pipe.scheduler.config, flow_shift=flow_shift)
    if hasattr(pipe, 'vae'):
        if hasattr(pipe.vae, 'enable_tiling'):
            pipe.vae.enable_tiling()
        if hasattr(pipe.vae, 'enable_slicing'):
            pipe.vae.enable_slicing()

    use_offload = ('14b' in model_id.lower() and vram_gb < 45.0) or (prompt_embeds is None and vram_gb < 36.0)
    if device == 'cuda':
        if use_offload:
            pipe.enable_model_cpu_offload()
        else:
            pipe.to('cuda')

    video_frames = None
    mask_frames = None
    ref_images = None
    black = Image.new('L', (width, height), 0)
    white = Image.new('L', (width, height), 255)
    gray = Image.new('RGB', (width, height), (128, 128, 128))

    if mode == 'flf2v':
        end_p = _resolve_extra_file(item, work, 'end_frame')
        if not in_file or not end_p:
            raise RuntimeError('vace flf2v requires input and params.end_frame')
        src_list = _load_frames_pil(in_file, None if params.get('input_frame') == 'last' else 1, (width, height))
        first_img = src_list[-1] if params.get('input_frame') == 'last' else src_list[0]
        last_img = _load_frames_pil(end_p, 1, (width, height))[0]
        video_frames = [first_img] + [gray.copy() for _ in range(num_frames - 2)] + [last_img]
        mask_frames = [black] + [white] * (num_frames - 2) + [black]
    elif mode == 'inpaint':
        src_list = _load_frames_pil(in_file, num_frames, (width, height))
        while len(src_list) < num_frames:
            src_list.append(src_list[-1].copy())
        src_list = src_list[:num_frames]
        mask_p = _resolve_extra_file(item, work, 'mask')
        if mask_p:
            m_list = _load_frames_pil(mask_p, num_frames, (width, height), mode='L')
            while len(m_list) < num_frames:
                m_list.append(m_list[-1].copy())
            m_list = [Image.fromarray(((np.asarray(m) > 127).astype(np.uint8) * 255), mode='L') for m in m_list[:num_frames]]
        else:
            box = params.get('box')
            if not box or len(box) != 4:
                raise RuntimeError('vace inpaint requires params.mask or params.box=[x,y,w,h]')
            bx, by, bw, bh = [float(v) for v in box]
            if max(abs(bx), abs(by), abs(bw), abs(bh)) <= 1.0:
                bx, by, bw, bh = bx * width, by * height, bw * width, bh * height
            x0 = max(0, min(width - 1, int(round(bx))))
            y0 = max(0, min(height - 1, int(round(by))))
            x1 = max(x0 + 1, min(width, int(round(bx + bw))))
            y1 = max(y0 + 1, min(height, int(round(by + bh))))
            base_m = Image.new('L', (width, height), 0)
            ImageDraw.Draw(base_m).rectangle([x0, y0, x1, y1], fill=255)
            m_list = [base_m] * num_frames
        video_frames = []
        for f, m in zip(src_list, m_list):
            arr = np.asarray(f).copy()
            m_arr = np.asarray(m) > 127
            arr[m_arr] = 128
            video_frames.append(Image.fromarray(arr, mode='RGB'))
        mask_frames = m_list
    elif mode == 'outpaint':
        src_list = _load_frames_pil(in_file, num_frames, None)
        while len(src_list) < num_frames:
            src_list.append(src_list[-1].copy())
        src_list = src_list[:num_frames]
        sw, sh = src_list[0].size
        inner_scale = float(params.get('inner_scale') or 0.65)
        fit = min(width / max(sw, 1), height / max(sh, 1)) * max(0.2, min(0.95, inner_scale))
        rw = max(16, int(round(sw * fit)))
        rh = max(16, int(round(sh * fit)))
        ox = (width - rw) // 2
        oy = (height - rh) // 2
        m_out = Image.new('L', (width, height), 255)
        ImageDraw.Draw(m_out).rectangle([ox, oy, ox + rw - 1, oy + rh - 1], fill=0)
        video_frames = []
        for f in src_list:
            canvas = gray.copy()
            canvas.paste(f.resize((rw, rh), Image.LANCZOS), (ox, oy))
            video_frames.append(canvas)
        mask_frames = [m_out] * num_frames
    else:
        ref_paths = _resolve_extra_list(item, work, 'reference_images')
        if not ref_paths and in_file:
            ref_paths = [in_file]
        if not ref_paths:
            raise RuntimeError('vace r2v requires params.reference_images or input image')
        ref_images = [Image.open(rp).convert('RGB') for rp in ref_paths]
        if in_file and params.get('reference_images'):
            src_list = _load_frames_pil(in_file, num_frames, (width, height))
            while len(src_list) < num_frames:
                src_list.append(src_list[-1].copy())
            video_frames = src_list[:num_frames]
            mask_frames = [black] * num_frames

    call_sig = inspect.signature(pipe.__call__).parameters
    call_kw = {
        'height': height,
        'width': width,
        'num_frames': num_frames,
        'num_inference_steps': steps,
        'guidance_scale': guidance,
    }
    if prompt_embeds is not None and 'prompt_embeds' in call_sig:
        call_kw['prompt_embeds'] = prompt_embeds.to(device=device, dtype=torch.bfloat16)
        if negative_prompt_embeds is not None and 'negative_prompt_embeds' in call_sig:
            call_kw['negative_prompt_embeds'] = negative_prompt_embeds.to(device=device, dtype=torch.bfloat16)
    else:
        call_kw['prompt'] = prompt
        call_kw['negative_prompt'] = negative_prompt
    if video_frames is not None and 'video' in call_sig:
        call_kw['video'] = video_frames
    if mask_frames is not None and 'mask' in call_sig:
        call_kw['mask'] = mask_frames
    if ref_images is not None and 'reference_images' in call_sig:
        call_kw['reference_images'] = ref_images
    if cond_scale is not None and 'conditioning_scale' in call_sig:
        call_kw['conditioning_scale'] = cond_scale
    if params.get('seed') is not None and 'generator' in call_sig:
        call_kw['generator'] = torch.Generator(device='cpu').manual_seed(int(params['seed']))

    print(f'[openedit-cloud] running Wan2.1-VACE ({mode}, {width}x{height}, {num_frames}f, steps={steps}, offload={use_offload})...', flush=True)
    with torch.no_grad():
        res_frames = pipe(**call_kw).frames[0]

    tmp_png = out_dir / '_vace_frames'
    tmp_png.mkdir(parents=True, exist_ok=True)
    for idx, fr in enumerate(res_frames):
        if isinstance(fr, Image.Image):
            im = fr.convert('RGB')
        else:
            arr = np.asarray(fr)
            if arr.dtype != np.uint8:
                arr = np.clip(arr * 255.0 if arr.max() <= 1.5 else arr, 0, 255).astype(np.uint8)
            im = Image.fromarray(arr).convert('RGB')
        im.save(tmp_png / f'{idx:05d}.png')

    out_mp4 = out_dir / 'vace_output.mp4'
    subprocess.run([
        'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
        '-framerate', str(fps), '-i', str(tmp_png / '%05d.png'),
        *_h264_encode_args(crf=16, preset='medium', width=width, height=height), '-movflags', '+faststart',
        str(out_mp4),
    ], check=True)
    mid_idx = max(0, len(res_frames) // 2)
    shutil.copy2(tmp_png / f'{mid_idx:05d}.png', out_dir / 'preview_mid.png')
    shutil.rmtree(tmp_png, ignore_errors=True)
    (out_dir / 'vace_meta.json').write_text(json.dumps({
        'model': model_id,
        'mode': mode,
        'width': width,
        'height': height,
        'num_frames': len(res_frames),
        'fps': fps,
        'steps': steps,
        'offload': use_offload,
        'cache': cache_meta,
    }, ensure_ascii=False, indent=2), encoding='utf-8')
    del pipe, vae
    return {'model_id': model_id, 'mode': mode, 'frames': len(res_frames), 'cache': cache_meta, 'outputs': ['vace_output.mp4', 'preview_mid.png', 'vace_meta.json']}

def _has_audio_stream(media_path):
    res = subprocess.run([
        'ffprobe', '-v', 'error', '-select_streams', 'a:0',
        '-show_entries', 'stream=codec_type', '-of', 'json', str(media_path),
    ], capture_output=True, text=True)
    if res.returncode != 0:
        return False
    return bool(json.loads(res.stdout or '{}').get('streams'))

def _probe_video_codec(media_path):
    res = subprocess.run([
        'ffprobe', '-v', 'error', '-select_streams', 'v:0',
        '-show_entries', 'stream=codec_name', '-of', 'csv=p=0', str(media_path),
    ], capture_output=True, text=True, check=False)
    return (res.stdout or '').strip().lower()

def _ensure_h264_and_remux(src_media, video_file, final_video):
    has_audio = _has_audio_stream(src_media)
    codec = _probe_video_codec(video_file)
    if codec == 'h264' and not has_audio:
        if Path(video_file) != Path(final_video):
            shutil.move(str(video_file), str(final_video))
        return False
    tmp_v = Path(final_video).with_name('.h264_' + Path(final_video).name)
    if codec == 'h264':
        v_args = ['-c:v', 'copy']
    else:
        try:
            vw, vh, _ = _probe_fps_and_dims(video_file)
        except Exception:
            vw, vh = 0, 0
        v_args = _h264_encode_args(crf=16, preset='medium', width=vw, height=vh)
    cmd = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-i', str(video_file)]
    if has_audio:
        cmd.extend(['-i', str(src_media), '-map', '0:v:0', '-map', '1:a:0', *v_args, '-c:a', 'aac', '-b:a', '192k', '-shortest', '-movflags', '+faststart', str(tmp_v)])
    else:
        cmd.extend(['-map', '0:v:0', *v_args, '-an', '-movflags', '+faststart', str(tmp_v)])
    subprocess.run(cmd, check=True)
    os.replace(tmp_v, final_video)
    return has_audio

def _remux_audio_if_present(src_media, silent_video, final_video):
    if _has_audio_stream(src_media):
        tmp_v = Path(final_video).with_name('.remux_' + Path(final_video).name)
        subprocess.run([
            'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
            '-i', str(silent_video), '-i', str(src_media),
            '-map', '0:v:0', '-map', '1:a:0',
            '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', '-shortest', '-movflags', '+faststart',
            str(tmp_v),
        ], check=True)
        os.replace(tmp_v, final_video)
        return True
    return False

def _run_sr_upscale(item, in_file, out_dir):
    params = item.get('params') or {}
    model_key = str(item.get('model') or 'seedvr2_3b').strip()
    is_img = in_file.suffix.lower() in ('.png', '.jpg', '.jpeg', '.webp', '.bmp')

    _ESRG_SPECS = {
        'realesrgan_x4': ('RealESRGAN_x4plus.pth', 'https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/RealESRGAN_x4plus.pth', 4),
        'realesrgan_x2': ('RealESRGAN_x2plus.pth', 'https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.1/RealESRGAN_x2plus.pth', 2),
        'realesrgan_general_x4v3': ('realesr-general-x4v3.pth', 'https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-general-x4v3.pth', 4),
        'anime_6b': ('RealESRGAN_x4plus_anime_6B.pth', 'https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.2.4/RealESRGAN_x4plus_anime_6B.pth', 4),
        'anime_video': ('realesr-animevideov3.pth', 'https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-animevideov3.pth', 4),
    }
    if model_key in _ESRG_SPECS:
        _pip_install('spandrel', 'pillow', 'numpy')
        import numpy as np
        from PIL import Image
        import torch.nn.functional as F
        from spandrel import ModelLoader

        wname, wurl, nat_scale = _ESRG_SPECS[model_key]
        req_scale = float(params.get('scale') or nat_scale)
        if params.get('tile') is not None:
            tile = max(256, int(params['tile']))
        elif vram_gb >= 32.0:
            tile = 1920
        elif vram_gb >= 20.0:
            tile = 1280
        elif vram_gb >= 12.0:
            tile = 768
        else:
            tile = 512
        import urllib.request
        w_dir, cache_meta = _model_cache.ensure_dir(
            f'realesrgan_{model_key}',
            lambda d: urllib.request.urlretrieve(wurl, str(d / wname)),
            source_repo='xinntao/Real-ESRGAN',
        )
        m_cache_key = f'esrgan:{model_key}'
        cached_entry = _BATCH_MODEL_CACHE.get(m_cache_key)
        if cached_entry is not None:
            mdl = cached_entry
        else:
            mdl = ModelLoader().load_from_file(str(w_dir / wname)).model.to(device).eval()
            if device == 'cuda':
                mdl = mdl.half()
            if item.get('_keep_model_warm'):
                _BATCH_MODEL_CACHE[m_cache_key] = mdl

        def _up_arr(arr, target_hw=None):
            nonlocal tile
            h, w, _ = arr.shape
            t = torch.from_numpy(arr).permute(2, 0, 1).unsqueeze(0).to(device=device, dtype=(torch.float16 if device == 'cuda' else torch.float32)) / 255.0
            while True:
                try:
                    if max(h, w) <= tile:
                        with torch.no_grad():
                            out_t = mdl(t)
                    else:
                        ov = 32
                        out_t = torch.zeros((1, 3, h * nat_scale, w * nat_scale), device=device, dtype=t.dtype)
                        for y in range(0, h, tile):
                            for x in range(0, w, tile):
                                x0, y0 = max(x - ov, 0), max(y - ov, 0)
                                x1, y1 = min(x + tile + ov, w), min(y + tile + ov, h)
                                with torch.no_grad():
                                    po = mdl(t[:, :, y0:y1, x0:x1])
                                ox0, oy0 = (x - x0) * nat_scale, (y - y0) * nat_scale
                                ox1, oy1 = ox0 + (min(x + tile, w) - x) * nat_scale, oy0 + (min(y + tile, h) - y) * nat_scale
                                out_t[:, :, y * nat_scale:min(y + tile, h) * nat_scale, x * nat_scale:min(x + tile, w) * nat_scale] = po[:, :, oy0:oy1, ox0:ox1]
                    break
                except torch.cuda.OutOfMemoryError:
                    if tile <= 256:
                        raise
                    torch.cuda.empty_cache()
                    tile = max(256, tile // 2)
                    print(f'[openedit-cloud] Real-ESRGAN OOM fallback tile={tile}', flush=True)
            if target_hw and (out_t.shape[2], out_t.shape[3]) != target_hw:
                out_t = F.interpolate(out_t.float(), size=target_hw, mode='bicubic', align_corners=False, antialias=True)
            return out_t.squeeze(0).clamp(0, 1).mul(255.0).add(0.5).to(torch.uint8).permute(1, 2, 0).contiguous().cpu().numpy()

        if is_img:
            im = Image.open(in_file).convert('RGB')
            tw = max(2, int(round(im.width * req_scale)))
            th = max(2, int(round(im.height * req_scale)))
            thw = (th, tw) if abs(req_scale - nat_scale) > 1e-3 else None
            out_im = Image.fromarray(_up_arr(np.asarray(im), thw))
            out_png = out_dir / 'upscaled.png'
            out_im.save(out_png)
            shutil.copy2(out_png, out_dir / 'preview_mid.png')
            outs = ['upscaled.png', 'preview_mid.png', 'sr_meta.json']
            out_w, out_h, frames_done = out_im.width, out_im.height, 1
        else:
            w, h, fps = _probe_fps_and_dims(in_file)
            out_w = int(round(w * req_scale)) // 2 * 2
            out_h = int(round(h * req_scale)) // 2 * 2
            thw = (out_h, out_w) if abs(req_scale - nat_scale) > 1e-3 or out_w != w * nat_scale or out_h != h * nat_scale else None
            dec = subprocess.Popen(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-i', str(in_file), '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], stdout=subprocess.PIPE)
            out_mp4 = out_dir / 'upscaled.mp4'
            enc = subprocess.Popen([
                'ffmpeg', '-y', '-hide_banner', '-loglevel', 'error',
                '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{out_w}x{out_h}', '-r', str(fps), '-i', '-',
                *_h264_encode_args(crf=14, preset='medium', width=out_w, height=out_h), '-movflags', '+faststart', str(out_mp4),
            ], stdin=subprocess.PIPE)
            fbytes = w * h * 3
            frames_done = 0
            mid_saved = False
            read_q, write_q, pipe_errs, rt, wt = _start_async_raw_pipe(dec, enc, fbytes)
            pipe_failed = False
            try:
                while True:
                    if pipe_errs:
                        raise pipe_errs[0]
                    buf = read_q.get()
                    if buf is None:
                        break
                    up = _up_arr(np.frombuffer(buf, dtype=np.uint8).reshape((h, w, 3)), thw)
                    write_q.put(up.tobytes())
                    frames_done += 1
                    if not mid_saved and frames_done >= 2:
                        Image.fromarray(up).save(out_dir / 'preview_mid.png')
                        mid_saved = True
            except Exception:
                pipe_failed = True
                raise
            finally:
                _finish_async_raw_pipe(read_q, write_q, pipe_errs, rt, wt, failed=pipe_failed)
            if dec.wait() != 0 or enc.wait() != 0:
                raise RuntimeError('FFmpeg pipe failed during Real-ESRGAN upscale')
            _remux_audio_if_present(in_file, out_mp4, out_mp4)
            outs = ['upscaled.mp4', 'sr_meta.json']
            if (out_dir / 'preview_mid.png').is_file():
                outs.append('preview_mid.png')
        if not item.get('_keep_model_warm'):
            _BATCH_MODEL_CACHE.pop(m_cache_key, None)
            del mdl
        (out_dir / 'sr_meta.json').write_text(json.dumps({'model': model_key, 'width': out_w, 'height': out_h, 'frames': frames_done, 'cache': cache_meta}, ensure_ascii=False, indent=2), encoding='utf-8')
        return {'model_id': model_key, 'width': out_w, 'height': out_h, 'cache': cache_meta, 'outputs': outs}

    # SeedVR2 Diffusion Upscaler (3B / 7B)
    dit_map = {
        'seedvr2_3b': ('seedvr2_ema_3b_fp8_e4m3fn.safetensors', 'seedvr2_3b'),
        'seedvr2_7b': ('seedvr2_ema_7b_fp8_e4m3fn.safetensors', 'seedvr2_7b'),
    }
    if model_key in dit_map:
        dit_model, cache_key = dit_map[model_key]
    else:
        dit_model = model_key
        cache_key = 'seedvr2_7b' if '7b' in dit_model.lower() else 'seedvr2_3b'

    repo_dir = Path('/content/oe_repos/seedvr2')
    if not (repo_dir / '.git').is_dir():
        _git_clone_pinned('seedvr2', repo_dir)
    marker = repo_dir / '.deps_ready'
    if not marker.is_file():
        req = repo_dir / 'requirements.txt'
        if req.is_file():
            _pip_install('-r', str(req))
        _pip_install('einops', 'rotary_embedding_torch', 'safetensors', 'huggingface_hub', 'omegaconf')
        marker.touch()

    model_dir = _model_cache.local_root / cache_key
    model_dir.mkdir(parents=True, exist_ok=True)
    hit = _model_cache.restore_if_present(cache_key, model_dir)
    if hit is None:
        _enable_hf_transfer()

    help_proc = subprocess.run([sys.executable, str(repo_dir / 'inference_cli.py'), '--help'], capture_output=True, text=True, cwd=str(repo_dir))
    help_txt = (help_proc.stdout or '') + (help_proc.stderr or '')

    resolution = int(params.get('resolution') or 1080)
    if is_img:
        batch_size = 1
    else:
        if params.get('batch_size') is not None:
            raw_bs = int(params['batch_size'])
        elif vram_gb >= 36.0:
            raw_bs = 9 if '7b' in cache_key else 17
        elif vram_gb >= 20.0:
            raw_bs = 5 if '7b' in cache_key else 9
        else:
            raw_bs = 5
        batch_size = max(5, raw_bs)
        batch_size = ((batch_size - 1) // 4) * 4 + 1 if batch_size > 1 else 5
    raw_out = out_dir / '_seedvr2_raw'
    shutil.rmtree(raw_out, ignore_errors=True)
    raw_out.mkdir(parents=True, exist_ok=True)
    out_fmt = 'png' if is_img else 'mp4'
    cmd = [
        sys.executable, str(repo_dir / 'inference_cli.py'), str(in_file),
        '--output', str(raw_out),
        '--output_format', out_fmt,
        '--dit_model', dit_model,
        '--resolution', str(resolution),
        '--batch_size', str(batch_size),
    ]
    if '--model_dir' in help_txt:
        cmd.extend(['--model_dir', str(model_dir)])
    if '--vae_encode_tiled' in help_txt:
        cmd.append('--vae_encode_tiled')
    if '--vae_decode_tiled' in help_txt:
        cmd.append('--vae_decode_tiled')
    if '--color_correction' in help_txt:
        cmd.extend(['--color_correction', str(params.get('color_correction') or 'lab')])
    if ('7b' in cache_key and vram_gb < 36.0) or vram_gb < 20.0:
        if '--blocks_to_swap' in help_txt:
            cmd.extend(['--blocks_to_swap', str(params.get('blocks_to_swap') or 24)])
        if '--dit_offload_device' in help_txt:
            cmd.extend(['--dit_offload_device', 'cpu'])
        if '--vae_offload_device' in help_txt:
            cmd.extend(['--vae_offload_device', 'cpu'])
        if '--swap_io_components' in help_txt:
            cmd.append('--swap_io_components')
        tile_sz = str(params.get('tile_size') or 512)
        tile_ov = str(params.get('tile_overlap') or 64)
        for flg, val in (
            ('--vae_encode_tile_size', tile_sz),
            ('--vae_encode_tile_overlap', tile_ov),
            ('--vae_decode_tile_size', tile_sz),
            ('--vae_decode_tile_overlap', tile_ov),
        ):
            if flg in help_txt:
                cmd.extend([flg, val])

    print(f'[openedit-cloud] running SeedVR2 ({dit_model}, res={resolution}, batch={batch_size})...', flush=True)
    subprocess.run(cmd, cwd=str(repo_dir), check=True)
    if hit is None:
        cache_meta = _model_cache.publish_dir(cache_key, model_dir, source_repo='Comfy-Org/SeedVR2', only_suffixes={'.safetensors'})
    else:
        cache_meta = hit

    cands = sorted(raw_out.rglob(f'*.{out_fmt}'))
    if not cands:
        raise RuntimeError(f'SeedVR2 produced no *.{out_fmt} output')
    if is_img:
        dst_file = out_dir / 'upscaled.png'
        shutil.move(str(cands[0]), str(dst_file))
        shutil.copy2(dst_file, out_dir / 'preview_mid.png')
        w_out, h_out, _ = _probe_fps_and_dims(dst_file)
        audio_remuxed = False
        outs = ['upscaled.png', 'preview_mid.png', 'sr_meta.json']
    else:
        dst_file = out_dir / 'upscaled.mp4'
        shutil.move(str(cands[0]), str(dst_file))
        audio_remuxed = _ensure_h264_and_remux(in_file, dst_file, dst_file)
        w_out, h_out, _ = _probe_fps_and_dims(dst_file)
        subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-i', str(dst_file), '-frames:v', '1', str(out_dir / 'preview_mid.png')], check=True)
        outs = ['upscaled.mp4', 'preview_mid.png', 'sr_meta.json']
    shutil.rmtree(raw_out, ignore_errors=True)
    (out_dir / 'sr_meta.json').write_text(json.dumps({
        'model': dit_model, 'resolution': resolution, 'width': w_out, 'height': h_out, 'audio_remuxed': audio_remuxed, 'cache': cache_meta,
    }, ensure_ascii=False, indent=2), encoding='utf-8')
    return {'model_id': dit_model, 'width': w_out, 'height': h_out, 'audio_remuxed': audio_remuxed, 'cache': cache_meta, 'outputs': outs}

def _run_trellis_3d(item, in_file, out_dir):
    params = item.get('params') or {}
    model_id = str(item.get('model') or 'microsoft/TRELLIS-image-large').strip()
    is_v2 = 'trellis.2' in model_id.lower()
    if shutil.which('libGL.so.1') is None and not Path('/usr/lib/x86_64-linux-gnu/libGL.so.1').exists():
        subprocess.run(['apt-get', 'update', '-qq'], check=True)
        subprocess.run(['apt-get', 'install', '-y', '-qq', 'libgl1', 'libegl1', 'libglib2.0-0', 'ninja-build'], check=True)

    uv_exe = shutil.which('uv')
    if not uv_exe:
        _pip_install('uv')
        uv_exe = shutil.which('uv') or str(Path(sys.executable).parent / 'uv')

    venv_dir = Path('/content/oe_venvs/trellis311')
    venv_py = venv_dir / 'bin' / 'python'
    if not venv_py.is_file():
        venv_dir.parent.mkdir(parents=True, exist_ok=True)
        print('[openedit-cloud] creating isolated Python 3.11 venv for TRELLIS...', flush=True)
        subprocess.run([uv_exe, 'venv', '--python', '3.11', '--seed', str(venv_dir)], check=True)

    repo_key = 'trellis2' if is_v2 else 'trellis'
    repo_url, _ = PINNED_REPOS[repo_key]
    repo_dir = Path('/content/oe_repos/' + ('TRELLIS.2' if is_v2 else 'TRELLIS'))
    if not (repo_dir / '.git').is_dir():
        _git_clone_pinned(repo_key, repo_dir, recurse_submodules=True)

    deps_marker = venv_dir / ('.deps_v2_ready' if is_v2 else '.deps_v1_ready')
    wheel_cache_meta = None
    if not deps_marker.is_file():
        print('[openedit-cloud] installing PyTorch 2.5.1+cu124, xformers & TRELLIS Python 3.11 deps...', flush=True)
        subprocess.run([uv_exe, 'pip', 'install', '--python', str(venv_py), '-q', 'torch==2.5.1', 'torchvision==0.20.1', 'xformers==0.0.28.post3', '--index-url', 'https://download.pytorch.org/whl/cu124'], check=True)
        subprocess.run([
            uv_exe, 'pip', 'install', '--python', str(venv_py), '-q',
            'pillow', 'imageio', 'imageio-ffmpeg', 'tqdm', 'easydict', 'opencv-python-headless', 'scipy',
            'trimesh', 'open3d', 'plyfile', 'xatlas', 'pyvista', 'pymeshfix', 'igraph', 'rembg', 'onnxruntime-gpu',
            'transformers==4.48.3', 'huggingface_hub', 'timm', 'einops', 'safetensors', 'omegaconf',
            'spconv-cu120', 'ninja', 'setuptools', 'wheel',
        ], check=True)
        subprocess.run([uv_exe, 'pip', 'install', '--python', str(venv_py), '-q', 'kaolin', '-f', 'https://nvidia-kaolin.s3.us-east-2.amazonaws.com/torch-2.5.1_cu124.html'], check=True)
        subprocess.run([uv_exe, 'pip', 'install', '--python', str(venv_py), '-q', 'git+https://github.com/EasternJournalist/utils3d.git@9a4eb15e4021b67b12c460c7057d642626897ec8'], check=True)

        def _resolve_cuda12_home():
            for cand in ('/usr/local/cuda-12.4', '/usr/local/cuda-12.6', '/usr/local/cuda-12.5', '/usr/local/cuda-12.8', '/usr/local/cuda-12.1', '/usr/local/cuda-12'):
                if Path(cand, 'bin', 'nvcc').is_file():
                    return cand
            for c in sorted(Path('/usr/local').glob('cuda-12*'), reverse=True):
                if (c / 'bin' / 'nvcc').is_file():
                    return str(c)
            subprocess.run(['apt-get', 'update', '-qq'], check=False)
            for ver_tag in ('12-6', '12-8', '12-4'):
                rc = subprocess.run([
                    'apt-get', 'install', '-y', '-qq',
                    f'cuda-minimal-build-{ver_tag}', f'cuda-libraries-dev-{ver_tag}', 'ninja-build',
                ], check=False).returncode
                if rc == 0:
                    break
            for c in sorted(Path('/usr/local').glob('cuda-12*'), reverse=True):
                if (c / 'bin' / 'nvcc').is_file():
                    return str(c)
            return '/usr/local/cuda'

        def _download_prebuilt_trellis_wheels(wdir):
            if is_v2:
                return False
            import hashlib
            wdir = Path(wdir)
            base_url = (os.environ.get('OPENEDIT_TRELLIS_WHEELS_URL') or TRELLIS_WHEELS_BASE).rstrip('/')
            try:
                for fname, exp_sha in TRELLIS_WHEELS_SHA256.items():
                    dst_whl = wdir / fname
                    url = f'{base_url}/{fname}'
                    print(f'[openedit-cloud] downloading prebuilt wheel {fname}...', flush=True)
                    with requests.get(url, stream=True, timeout=(20, 120)) as r:
                        r.raise_for_status()
                        h = hashlib.sha256()
                        with dst_whl.open('wb') as fh:
                            for chunk in r.iter_content(chunk_size=1024 * 1024):
                                if chunk:
                                    h.update(chunk)
                                    fh.write(chunk)
                        if h.hexdigest().lower() != exp_sha.lower():
                            raise RuntimeError(f'SHA-256 mismatch for {fname}')
                return True
            except Exception as dl_exc:
                print(f'[openedit-cloud] prebuilt wheels unavailable ({dl_exc}); falling back to CUDA compile...', flush=True)
                for fname in TRELLIS_WHEELS_SHA256:
                    (wdir / fname).unlink(missing_ok=True)
                return False

        def _build_trellis_wheels(wdir):
            wdir = Path(wdir)
            if _download_prebuilt_trellis_wheels(wdir):
                return
            cuda_home = _resolve_cuda12_home()
            print(f'[openedit-cloud] building TRELLIS CUDA wheels with CUDA_HOME={cuda_home}...', flush=True)
            b_env = {
                **os.environ,
                'CUDA_HOME': cuda_home,
                'PATH': f"{venv_dir / 'bin'}:{cuda_home}/bin:{os.environ.get('PATH', '')}",
                'TORCH_CUDA_ARCH_LIST': '7.5;8.0;8.6;8.9;9.0',
                'MAX_JOBS': '4',
            }
            src_tmp = Path('/tmp/oe_trellis_ext_src')
            shutil.rmtree(src_tmp, ignore_errors=True)
            src_tmp.mkdir(parents=True, exist_ok=True)
            _git_clone_pinned('nvdiffrast', src_tmp / 'nvdiffrast')
            subprocess.run([str(venv_py), '-m', 'pip', 'wheel', '--no-deps', '--no-build-isolation', '-w', str(wdir), str(src_tmp / 'nvdiffrast')], env=b_env, check=True)
            if is_v2:
                if (repo_dir / 'extensions' / 'o-voxel').is_dir():
                    subprocess.run([str(venv_py), '-m', 'pip', 'wheel', '--no-deps', '--no-build-isolation', '-w', str(wdir), str(repo_dir / 'extensions' / 'o-voxel')], env=b_env, check=True)
            else:
                _git_clone_pinned('diffoctreerast', src_tmp / 'diffoctreerast', recurse_submodules=True)
                subprocess.run([str(venv_py), '-m', 'pip', 'wheel', '--no-deps', '--no-build-isolation', '-w', str(wdir), str(src_tmp / 'diffoctreerast')], env=b_env, check=True)
                _git_clone_pinned('mip_splatting', src_tmp / 'mip-splatting', recurse_submodules=True)
                subprocess.run([str(venv_py), '-m', 'pip', 'wheel', '--no-deps', '--no-build-isolation', '-w', str(wdir), str(src_tmp / 'mip-splatting' / 'submodules' / 'diff-gaussian-rasterization')], env=b_env, check=True)
                if (repo_dir / 'extensions' / 'vox2seq').is_dir():
                    subprocess.run([str(venv_py), '-m', 'pip', 'wheel', '--no-deps', '--no-build-isolation', '-w', str(wdir), str(repo_dir / 'extensions' / 'vox2seq')], env=b_env, check=True)
            shutil.rmtree(src_tmp, ignore_errors=True)

        wkey = 'trellis2_py311_cu124_wheels' if is_v2 else 'trellis_py311_cu124_wheels'
        wheel_dir, wheel_cache_meta = _model_cache.ensure_dir(wkey, _build_trellis_wheels, source_repo=repo_url, only_suffixes={'.whl'})
        wheels = sorted(str(p) for p in Path(wheel_dir).glob('*.whl'))
        if not wheels:
            raise RuntimeError(f'No CUDA extension wheels found in {wheel_dir}')
        subprocess.run([uv_exe, 'pip', 'install', '--python', str(venv_py), '-q', *wheels], check=True)
        deps_marker.touch()

    extra_marker = venv_dir / '.deps_extra_v1_ready'
    if not extra_marker.is_file():
        subprocess.run([uv_exe, 'pip', 'install', '--python', str(venv_py), '-q', 'open3d', 'plyfile', 'timm', 'einops', 'safetensors', 'omegaconf'], check=True)
        extra_marker.touch()

    mkey = 'trellis2_4b' if is_v2 else 'trellis_image_large'
    if is_v2 and not (_model_cache.local_root / mkey / '_ready.json').is_file():
        # Check if cached on Drive first; only require HF_TOKEN on Drive miss
        hit_v2 = _model_cache.restore_if_present(mkey, _model_cache.local_root / mkey)
        if hit_v2 is None and not os.environ.get('HF_TOKEN'):
            raise RuntimeError('microsoft/TRELLIS.2-4B requires gated DINOv3 access (set HF_TOKEN or pre-cache OpenEditCloud/models/trellis2_4b on Drive)')

    def _dl_trellis_weights(dst):
        subprocess.run([
            str(venv_py), '-c',
            'import sys; from huggingface_hub import snapshot_download; '
            'snapshot_download(repo_id=sys.argv[1], local_dir=sys.argv[2], ignore_patterns=["*.md",".gitattributes"])',
            model_id, str(dst),
        ], check=True)

    model_dir, cache_meta = _model_cache.ensure_dir(mkey, _dl_trellis_weights, source_repo=model_id)
    out_glb = out_dir / 'model.glb'
    meta_out = out_dir / 'trellis_meta.json'
    runner_py = out_dir / '_trellis_infer.py'
    cfg = {
        'repo_dir': str(repo_dir),
        'model_dir': str(model_dir),
        'in_file': str(in_file),
        'out_glb': str(out_glb),
        'meta_out': str(meta_out),
        'seed': int(params.get('seed') or 1),
        'simplify': float(params.get('simplify') or 0.95),
        'texture_size': int(params.get('texture_size') or 1024),
        'is_v2': is_v2,
    }
    runner_code = '''import importlib.util, json, os, sys
os.environ['ATTN_BACKEND'] = 'xformers' if importlib.util.find_spec('xformers') is not None else 'sdpa'
os.environ['SPCONV_ALGO'] = 'native'
os.environ['TORCH_HOME'] = '/content/oe_models/torch_hub'
cfg = json.loads(sys.argv[1])
sys.path.insert(0, cfg['repo_dir'])
from PIL import Image
import trimesh
im = Image.open(cfg['in_file'])
if cfg['is_v2']:
    from trellis2.pipelines import Trellis2ImageTo3DPipeline
    import o_voxel
    pipe = Trellis2ImageTo3DPipeline.from_pretrained(cfg['model_dir'])
    pipe.cuda()
    mesh = pipe.run(im, seed=cfg['seed'])[0]
    glb = o_voxel.postprocess.to_glb(
        vertices=mesh.vertices, faces=mesh.faces, attr_volume=mesh.attrs,
        coords=mesh.coords, attr_layout=mesh.layout, voxel_size=mesh.voxel_size,
        texture_size=cfg['texture_size'],
    )
    glb.export(cfg['out_glb'])
else:
    from trellis.pipelines import TrellisImageTo3DPipeline
    from trellis.utils import postprocessing_utils
    pipe = TrellisImageTo3DPipeline.from_pretrained(cfg['model_dir'])
    pipe.cuda()
    outputs = pipe.run(im, seed=cfg['seed'])
    glb = postprocessing_utils.to_glb(
        outputs['gaussian'][0],
        outputs['mesh'][0],
        simplify=cfg['simplify'],
        texture_size=cfg['texture_size'],
    )
    glb.export(cfg['out_glb'])

scene = trimesh.load(cfg['out_glb'], force='scene')
verts, faces, mats, tex_count = 0, 0, set(), 0
for geom in scene.geometry.values():
    verts += int(len(getattr(geom, 'vertices', [])))
    faces += int(len(getattr(geom, 'faces', [])))
    vis = getattr(geom, 'visual', None)
    mat = getattr(vis, 'material', None)
    if mat is not None:
        mats.add(type(mat).__name__)
        if getattr(mat, 'baseColorTexture', None) is not None or getattr(mat, 'image', None) is not None:
            tex_count += 1
with open(cfg['meta_out'], 'w', encoding='utf-8') as fh:
    json.dump({'verts': verts, 'faces': faces, 'materials': sorted(mats), 'textures': tex_count, 'texture_size': cfg['texture_size']}, fh, indent=2)
print(f'[trellis-3d] exported {cfg["out_glb"]}: verts={verts} faces={faces} textures={tex_count}', flush=True)
'''
    runner_py.write_text(runner_code, encoding='utf-8')
    try:
        subprocess.run([str(venv_py), str(runner_py), json.dumps(cfg)], check=True)
    finally:
        runner_py.unlink(missing_ok=True)
    with out_glb.open('rb') as fh:
        if fh.read(4) != b'glTF':
            raise RuntimeError(f'Invalid GLB output generated at {out_glb}')
    tmeta = json.loads(meta_out.read_text(encoding='utf-8'))
    tmeta['model'] = model_id
    tmeta['cache'] = cache_meta
    if wheel_cache_meta:
        tmeta['wheels_cache'] = wheel_cache_meta
    meta_out.write_text(json.dumps(tmeta, ensure_ascii=False, indent=2), encoding='utf-8')
    return {'model_id': model_id, 'verts': tmeta.get('verts'), 'faces': tmeta.get('faces'), 'textures': tmeta.get('textures'), 'cache': cache_meta, 'outputs': ['model.glb', 'trellis_meta.json']}

def _run_blender_render(item, in_file, out_dir):
    params = item.get('params') or {}
    if Path('/usr/lib/x86_64-linux-gnu/libXi.so.6').exists() is False:
        subprocess.run(['apt-get', 'update', '-qq'], check=True)
        subprocess.run(['apt-get', 'install', '-y', '-qq', 'libxi6', 'libxrender1', 'libxxf86vm1', 'libxfixes3', 'libxkbcommon0', 'libsm6', 'libgl1', 'libegl1'], check=True)

    blender_url = 'https://download.blender.org/release/Blender5.2/blender-5.2.6-linux-x64.tar.xz'
    blender_dir = Path('/content/oe_tools/blender-5.2.6')
    blender_bin = blender_dir / 'blender'
    if not blender_bin.is_file():
        tbz = Path('/tmp/blender-5.2.6-linux-x64.tar.xz')
        _model_cache.ensure_drive_file(
            'linux-tools/blender-5.2.6-linux-x64.tar.xz', tbz,
            lambda lp: subprocess.run(['curl', '-fL', '--retry', '3', '-o', str(lp), blender_url], check=True),
        )
        blender_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(['tar', '-xf', str(tbz), '-C', str(blender_dir), '--strip-components=1'], check=True)
        tbz.unlink(missing_ok=True)

    hdri_p = _resolve_extra_file(item, work, 'hdri')
    if not hdri_p:
        hdri_id = str(params.get('hdri') or 'studio_small_09').strip()
        hdri_urls = {
            'studio_small_09': 'https://dl.polyhaven.org/file/ph-assets/HDRIs/hdr/2k/studio_small_09_2k.hdr',
            'studio_small_08': 'https://dl.polyhaven.org/file/ph-assets/HDRIs/hdr/2k/studio_small_08_2k.hdr',
            'photo_studio_loft_hall': 'https://dl.polyhaven.org/file/ph-assets/HDRIs/hdr/2k/photo_studio_loft_hall_2k.hdr',
        }
        hurl = hdri_urls.get(hdri_id, hdri_urls['studio_small_09'])
        hfile = _model_cache.local_root / 'studio_hdri' / f'{hdri_id}_2k.hdr'
        hdri_p, _ = _model_cache.ensure_drive_file(
            f'models/studio_hdri/{hdri_id}_2k.hdr', hfile,
            lambda lp: subprocess.run(['curl', '-fL', '--retry', '3', '-o', str(lp), hurl], check=True),
        )

    mode = str(params.get('mode') or 'preview').lower()
    backdrop = str(params.get('backdrop') or 'dark').lower()
    engine = str(params.get('engine') or 'cycles').lower()
    material_mode = str(params.get('material_mode') or 'auto').lower()
    width = int(params.get('width') or 1280)
    height = int(params.get('height') or 720)
    samples = int(params.get('samples') or 32)
    frames = int(params.get('frames') or 48)
    fps = int(params.get('fps') or 24)
    rot_x, rot_y, rot_z = float(params.get('rot_x') or 0.0), float(params.get('rot_y') or 0.0), float(params.get('rot_z') or 0.0)

    bpy_script = '''import argparse, json, math, os, sys
import bpy
from mathutils import Euler, Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
p = argparse.ArgumentParser()
p.add_argument("--input", required=True)
p.add_argument("--hdri", required=True)
p.add_argument("--out-dir", required=True)
p.add_argument("--mode", choices=("preview", "turntable", "blend"), default="preview")
p.add_argument("--backdrop", choices=("dark", "white", "transparent"), default="dark")
p.add_argument("--engine", choices=("cycles", "eevee"), default="cycles")
p.add_argument("--material-mode", choices=("auto", "keep", "ceramic"), default="auto")
p.add_argument("--frames", type=int, default=48)
p.add_argument("--samples", type=int, default=32)
p.add_argument("--width", type=int, default=1280)
p.add_argument("--height", type=int, default=720)
p.add_argument("--rot-x", type=float, default=0.0)
p.add_argument("--rot-y", type=float, default=0.0)
p.add_argument("--rot-z", type=float, default=0.0)
args = p.parse_args(argv)

if args.mode == "blend" or args.input.lower().endswith(".blend"):
    bpy.ops.wm.open_mainfile(filepath=args.input)
else:
    bpy.ops.wm.read_factory_settings(use_empty=True)

scene = bpy.context.scene
ver = getattr(bpy.app, "version", (5, 2, 0))
eevee_id = "BLENDER_EEVEE" if ver >= (5, 0, 0) else "BLENDER_EEVEE_NEXT"
dev_type = "NONE"
if args.engine == "eevee":
    scene.render.engine = eevee_id
    if hasattr(scene.eevee, "taa_render_samples"):
        scene.eevee.taa_render_samples = max(8, args.samples)
else:
    scene.render.engine = "CYCLES"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for cand in ("OPTIX", "CUDA"):
        try:
            prefs.compute_device_type = cand
            if hasattr(prefs, "refresh_devices"):
                prefs.refresh_devices()
            else:
                prefs.get_devices()
            gpus = [d for d in prefs.devices if d.type == cand]
            if gpus:
                for d in prefs.devices:
                    d.use = (d.type == cand)
                scene.cycles.device = "GPU"
                dev_type = cand
                break
        except Exception:
            pass
    if dev_type == "NONE":
        scene.cycles.device = "CPU"
    scene.cycles.samples = args.samples
    scene.cycles.use_denoising = True

is_trans = (args.backdrop == "transparent")
scene.render.resolution_x = args.width
scene.render.resolution_y = args.height
scene.render.resolution_percentage = 100
scene.render.film_transparent = is_trans
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA" if is_trans else "RGB"
scene.view_settings.view_transform = "AgX"
scene.view_settings.exposure = 0.08

preserved_materials = True
if args.mode != "blend" and not args.input.lower().endswith(".blend"):
    world = bpy.data.worlds.new("StudioHDRI")
    scene.world = world
    if getattr(world, "node_tree", None) is None:
        world.use_nodes = True
    wnt = world.node_tree
    wnt.nodes.clear()
    wout = wnt.nodes.new("ShaderNodeOutputWorld")
    wmix = wnt.nodes.new("ShaderNodeMixShader")
    wlp = wnt.nodes.new("ShaderNodeLightPath")
    wb_hdr = wnt.nodes.new("ShaderNodeBackground")
    wb_hdr.inputs["Strength"].default_value = 1.35
    wenv = wnt.nodes.new("ShaderNodeTexEnvironment")
    wenv.image = bpy.data.images.load(args.hdri)
    wb_cam = wnt.nodes.new("ShaderNodeBackground")
    wb_cam.inputs["Color"].default_value = (0.935, 0.929, 0.941, 1.0) if args.backdrop == "white" else ((0.0, 0.0, 0.0, 1.0) if is_trans else (0.012, 0.014, 0.018, 1.0))
    wb_cam.inputs["Strength"].default_value = 1.0
    wnt.links.new(wenv.outputs["Color"], wb_hdr.inputs["Color"])
    wnt.links.new(wlp.outputs["Is Camera Ray"], wmix.inputs["Fac"])
    wnt.links.new(wb_hdr.outputs["Background"], wmix.inputs[1])
    wnt.links.new(wb_cam.outputs["Background"], wmix.inputs[2])
    wnt.links.new(wmix.outputs["Shader"], wout.inputs["Surface"])

    bpy.ops.import_scene.gltf(filepath=args.input)
    meshes = [o for o in scene.objects if o.type == "MESH"]
    if not meshes:
        raise RuntimeError("No mesh objects imported from GLB")
    has_existing_mats = any(len(o.data.materials) > 0 for o in meshes)
    use_ceramic = (args.material_mode == "ceramic") or (args.material_mode == "auto" and not has_existing_mats)
    preserved_materials = not use_ceramic

    root_empty = bpy.data.objects.new("HeroRoot", None)
    bpy.context.collection.objects.link(root_empty)
    min_v = Vector((1e9, 1e9, 1e9))
    max_v = Vector((-1e9, -1e9, -1e9))
    for m in meshes:
        for co in m.bound_box:
            wc = m.matrix_world @ Vector(co)
            min_v.x, min_v.y, min_v.z = min(min_v.x, wc.x), min(min_v.y, wc.y), min(min_v.z, wc.z)
            max_v.x, max_v.y, max_v.z = max(max_v.x, wc.x), max(max_v.y, wc.y), max(max_v.z, wc.z)
    center = 0.5 * (min_v + max_v)
    span = max(1e-4, max_v.x - min_v.x, max_v.y - min_v.y, max_v.z - min_v.z)
    sf = 2.25 / span
    for m in meshes:
        m.parent = root_empty
    root_empty.scale = (sf, sf, sf)
    root_empty.location = (-center.x * sf, -center.y * sf, -center.z * sf)
    root_empty.rotation_euler = Euler((math.radians(args.rot_x), math.radians(args.rot_y), math.radians(args.rot_z)), "XYZ")

    if use_ceramic:
        mat = bpy.data.materials.new("StudioCeramicWhite")
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes["Principled BSDF"]
        bsdf.inputs["Base Color"].default_value = (0.915, 0.918, 0.930, 1.0)
        bsdf.inputs["Coat Weight"].default_value = 1.0
        for m in meshes:
            m.data.materials.clear()
            m.data.materials.append(mat)

    target = bpy.data.objects.new("CamTarget", None)
    bpy.context.collection.objects.link(target)
    cam_data = bpy.data.cameras.new("MainCamera")
    cam_data.lens = 52.0
    cam = bpy.data.objects.new("MainCamera", cam_data)
    cam.location = (0.0, -5.8, 1.15)
    bpy.context.collection.objects.link(cam)
    scene.camera = cam
    tt = cam.constraints.new("TRACK_TO")
    tt.target = target
    tt.track_axis = "TRACK_NEGATIVE_Z"
    tt.up_axis = "UP_Y"

if args.mode == "preview":
    scene.render.filepath = os.path.join(args.out_dir, "preview.png")
    bpy.ops.render.render(write_still=True)
else:
    fdir = os.path.join(args.out_dir, "_turntable_frames")
    os.makedirs(fdir, exist_ok=True)
    root_obj = bpy.data.objects.get("HeroRoot")
    for f in range(args.frames):
        if root_obj is not None:
            root_obj.rotation_euler = (math.radians(args.rot_x), math.radians(args.rot_y), math.radians(args.rot_z) + 2.0 * math.pi * (f / max(1, args.frames)))
        else:
            scene.frame_set(f + 1)
        scene.render.filepath = os.path.join(fdir, f"{f:05d}.png")
        bpy.ops.render.render(write_still=True)

with open(os.path.join(args.out_dir, "_bpy_meta.json"), "w", encoding="utf-8") as fh:
    json.dump({"cycles_device": dev_type, "preserved_materials": preserved_materials, "blender_version": list(ver)}, fh)
'''
    bpy_py = out_dir / '_blender_run.py'
    bpy_py.write_text(bpy_script, encoding='utf-8')
    try:
        print(f'[openedit-cloud] running Blender 5.2 ({mode}, engine={engine}, material_mode={material_mode}, samples={samples})...', flush=True)
        subprocess.run([
            str(blender_bin), '-b', '--factory-startup', '--python', str(bpy_py), '--',
            '--input', str(in_file), '--hdri', str(hdri_p), '--out-dir', str(out_dir),
            '--mode', mode, '--backdrop', backdrop, '--engine', engine, '--material-mode', material_mode,
            '--frames', str(frames), '--samples', str(samples), '--width', str(width), '--height', str(height),
            '--rot-x', str(rot_x), '--rot-y', str(rot_y), '--rot-z', str(rot_z),
        ], check=True)
    finally:
        bpy_py.unlink(missing_ok=True)

    bmeta_p = out_dir / '_bpy_meta.json'
    bmeta = json.loads(bmeta_p.read_text(encoding='utf-8')) if bmeta_p.is_file() else {}
    bmeta_p.unlink(missing_ok=True)
    outputs = ['render_meta.json']
    if mode == 'preview':
        if not (out_dir / 'preview.png').is_file():
            raise RuntimeError('Blender preview.png not generated')
        outputs.insert(0, 'preview.png')
    else:
        fdir = out_dir / '_turntable_frames'
        if backdrop == 'transparent':
            out_vid = out_dir / 'turntable.mov'
            _encode_pngs_to_prores_alpha(fdir, fps, out_vid)
        else:
            out_vid = out_dir / 'turntable.mp4'
            _encode_pngs_to_mp4(fdir, fps, out_vid)
        shutil.copy2(fdir / '00000.png', out_dir / 'preview.png')
        shutil.rmtree(fdir, ignore_errors=True)
        outputs = [out_vid.name, 'preview.png', 'render_meta.json']
    bmeta.update({'mode': mode, 'engine': engine, 'material_mode': material_mode})
    (out_dir / 'render_meta.json').write_text(json.dumps(bmeta, ensure_ascii=False, indent=2), encoding='utf-8')
    return {'model_id': f"blender-5.2.6-{bmeta.get('cycles_device', engine).lower()}", 'preserved_materials': bmeta.get('preserved_materials'), 'outputs': outputs}

def _run_rife_vfi(item, in_file, out_dir):
    import numpy as np
    import torch.nn.functional as F
    params = item.get('params') or {}
    model_name = str(item.get('model') or 'rife-v4.26').strip().lower()
    ver_tag = '4.25' if '4.25' in model_name else '4.26'
    cache_key = 'rife_v4_25' if ver_tag == '4.25' else 'rife_v4_26'

    multiplier = max(1.0, min(8.0, float(params.get('multiplier') or 2.0)))
    target_fps = float(params['target_fps']) if params.get('target_fps') is not None else None
    slow_factor = max(0.125, min(1.0, float(params.get('slow_factor') or 1.0)))
    deband = bool(params.get('deband', False))
    explicit_scene_thresh = ('scene_threshold' in params and params.get('scene_threshold') is not None)
    scene_thresh = float(params.get('scene_threshold') if explicit_scene_thresh else 0.32)

    rife_repo_sha = PINNED_REPOS['practical_rife'][1]
    repo_dir = Path('/content/oe_repos') / f'Practical-RIFE-{rife_repo_sha[:12]}'
    _git_clone_pinned('practical_rife', repo_dir)
    actual_repo_sha = subprocess.run(
        ['git', '-C', str(repo_dir), 'rev-parse', 'HEAD'],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    if actual_repo_sha != rife_repo_sha:
        raise RuntimeError(f'Practical-RIFE SHA mismatch: expected {rife_repo_sha}, got {actual_repo_sha}')

    _gate_path = repo_dir / 'model' / 'frame_gate.py'
    if not _gate_path.is_file():
        raise RuntimeError(f'Practical-RIFE frame_gate.py missing: {_gate_path}')
    if importlib.util.find_spec('cv2') is None:
        _pip_install('opencv-python-headless')
    _gspec = importlib.util.spec_from_file_location('oe_rife_frame_gate', str(_gate_path))
    if not (_gspec and _gspec.loader):
        raise RuntimeError(f'Failed to load spec for Practical-RIFE frame_gate.py: {_gate_path}')
    _gmod = importlib.util.module_from_spec(_gspec)
    _gspec.loader.exec_module(_gmod)
    _gate_classify = getattr(_gmod, 'classify', None)
    if not callable(_gate_classify):
        raise RuntimeError(f'Practical-RIFE frame_gate.classify is not callable: {_gate_path}')

    def _download_rife(dst):
        import zipfile
        from huggingface_hub import hf_hub_download
        dst = Path(dst)
        dst.mkdir(parents=True, exist_ok=True)
        try:
            zpath = hf_hub_download('anon0077/RIFE-Models', f'RIFE_v{ver_tag}.zip')
            with zipfile.ZipFile(zpath, 'r') as zf:
                for m in zf.infolist():
                    b = Path(m.filename).name
                    if b in ('flownet.pkl', 'IFNet_HDv3.py', 'RIFE_HDv3.py') and not m.is_dir():
                        with zf.open(m, 'r') as s, (dst / b).open('wb') as d:
                            shutil.copyfileobj(s, d)
        except Exception:
            try:
                for fn in ('train_log/flownet.pkl', 'train_log/IFNet_HDv3.py'):
                    p = hf_hub_download('daydreamlive/RIFE', fn)
                    shutil.copy2(p, dst / Path(fn).name)
            except Exception:
                for fn in ('4.25/train_log/flownet.pkl', '4.25/train_log/IFNet_HDv3.py'):
                    p = hf_hub_download('Isi99999/Frame_Interpolation_Models', fn)
                    shutil.copy2(p, dst / Path(fn).name)
        for rep_f in ('RIFE_HDv3.py', 'IFNet_HDv3.py'):
            if not (dst / rep_f).is_file():
                for cand in (repo_dir / 'train_log' / rep_f, repo_dir / 'model' / rep_f):
                    if cand.is_file():
                        shutil.copy2(cand, dst / rep_f)
                        break

    model_dir, cache_meta = _model_cache.ensure_dir(cache_key, _download_rife, source_repo='hzwer/Practical-RIFE')
    model_dir = Path(model_dir)
    train_log_dir = repo_dir / 'train_log'
    train_log_dir.mkdir(parents=True, exist_ok=True)
    if not (train_log_dir / '__init__.py').is_file():
        (train_log_dir / '__init__.py').touch()
    for rep_f in ('RIFE_HDv3.py', 'IFNet_HDv3.py'):
        if not (model_dir / rep_f).is_file():
            for cand in (train_log_dir / rep_f, repo_dir / 'model' / rep_f):
                if cand.is_file():
                    shutil.copy2(cand, model_dir / rep_f)
                    break
        if (model_dir / rep_f).is_file():
            shutil.copy2(model_dir / rep_f, train_log_dir / rep_f)

    if str(repo_dir) not in sys.path:
        sys.path.insert(0, str(repo_dir))
    if str(model_dir) not in sys.path:
        sys.path.insert(0, str(model_dir))
    m_cache_key = f'rife:{cache_key}'
    rife_model = _BATCH_MODEL_CACHE.get(m_cache_key)
    if rife_model is None:
        try:
            from train_log.RIFE_HDv3 import Model as RifeModel
        except Exception:
            from model.RIFE_HDv3 import Model as RifeModel
        rife_model = RifeModel()
        rife_model.load_model(str(model_dir), -1)
        rife_model.eval()
        rife_model.device()
        if item.get('_keep_model_warm'):
            _BATCH_MODEL_CACHE[m_cache_key] = rife_model

    w, h, src_fps = _probe_fps_and_dims(in_file)
    if w <= 0 or h <= 0:
        raise RuntimeError(f'Invalid video dimensions for RIFE: {w}x{h}')
    multi = max(2, int(round((target_fps / src_fps) if target_fps else multiplier)))
    out_fps = round(float(target_fps if target_fps else (src_fps * multi)), 4)
    scale = float(params.get('scale') or (0.5 if max(w, h) >= 2560 else 1.0))
    tmp = max(64, int(64 / max(0.25, scale)))
    pw = ((w - 1) // tmp + 1) * tmp
    ph = ((h - 1) // tmp + 1) * tmp
    pad = (0, pw - w, 0, ph - h)

    silent_mp4 = out_dir / '_rife_silent.mp4'
    dec = subprocess.Popen([
        'ffmpeg', '-hide_banner', '-loglevel', 'error', '-i', str(in_file),
        '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-',
    ], stdout=subprocess.PIPE)
    vf_chain = 'deband,' if deband else ''
    enc_cmd = [
        'ffmpeg', '-y', '-hide_banner', '-loglevel', 'error',
        '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{w}x{h}', '-r', str(out_fps), '-i', '-',
        *(['-vf', f'{vf_chain[:-1]}'] if vf_chain else []),
        *_h264_encode_args(crf=16, preset='medium', width=w, height=h), '-movflags', '+faststart',
        str(silent_mp4),
    ]
    enc = subprocess.Popen(enc_cmd, stdin=subprocess.PIPE)
    use_fp16 = bool(params.get('fp16', True)) and (device == 'cuda')

    def _to_rgb_and_tensor(raw_buf):
        arr = np.frombuffer(raw_buf, dtype=np.uint8).reshape(h, w, 3).copy()
        t = torch.from_numpy(arr).to(device).permute(2, 0, 1).unsqueeze(0).float() / 255.0
        return arr, F.pad(t, pad)

    def _pair_decision(prev_rgb, nxt_rgb, t0, t1):
        gate_action = _gate_classify(prev_rgb, nxt_rgb)['action']
        if gate_action == 'exact_duplicate':
            return 'duplicate'
        diff_val = float((t0 - t1).abs().mean().item())
        if explicit_scene_thresh:
            return 'cut' if diff_val > scene_thresh else 'interpolate'
        if gate_action == 'confirmed_cut_candidate' or diff_val > scene_thresh:
            return 'cut'
        return 'interpolate'

    def _infer_mid(a, b, ts):
        nonlocal use_fp16
        if use_fp16:
            try:
                with torch.autocast('cuda', dtype=torch.float16):
                    return rife_model.inference(a, b, timestep=ts, scale=scale).float()
            except RuntimeError as _fp16_exc:
                use_fp16 = False
                print(f'[openedit-cloud] RIFE FP16 autocast fallback to FP32: {_fp16_exc}', flush=True)
        return rife_model.inference(a, b, timestep=ts, scale=scale)

    def _write_tensor(t, write_q):
        out_arr = (t[0, :, :h, :w].clamp(0.0, 1.0) * 255.0).byte().permute(1, 2, 0).contiguous().cpu().numpy()
        write_q.put(out_arr.tobytes())

    fbytes = w * h * 3
    src_frames = 0
    out_frames = 0
    skipped_duplicates = 0
    skipped_cuts = 0
    interpolated_pairs = 0
    read_q, write_q, pipe_errs, rt, wt = _start_async_raw_pipe(dec, enc, fbytes)
    pipe_failed = False
    try:
        prev_raw = read_q.get()
        if prev_raw is not None:
            src_frames = 1
            prev_rgb, I0 = _to_rgb_and_tensor(prev_raw)
            with torch.inference_mode():
                while True:
                    if pipe_errs:
                        raise pipe_errs[0]
                    nxt_raw = read_q.get()
                    if nxt_raw is None:
                        _write_tensor(I0, write_q)
                        out_frames += 1
                        break
                    src_frames += 1
                    nxt_rgb, I1 = _to_rgb_and_tensor(nxt_raw)
                    decision = _pair_decision(prev_rgb, nxt_rgb, I0, I1)
                    _write_tensor(I0, write_q)
                    out_frames += 1
                    if decision == 'duplicate':
                        skipped_duplicates += 1
                        for _ in range(multi - 1):
                            _write_tensor(I0, write_q)
                            out_frames += 1
                    elif decision == 'cut':
                        skipped_cuts += 1
                        for _ in range(multi - 1):
                            _write_tensor(I0, write_q)
                            out_frames += 1
                    else:
                        interpolated_pairs += 1
                        for m_i in range(1, multi):
                            timestep = m_i / float(multi)
                            mid = _infer_mid(I0, I1, timestep)
                            _write_tensor(mid, write_q)
                            out_frames += 1
                    prev_rgb = nxt_rgb
                    I0 = I1
    except Exception:
        pipe_failed = True
        raise
    finally:
        _finish_async_raw_pipe(read_q, write_q, pipe_errs, rt, wt, failed=pipe_failed)
    if dec.wait() != 0 or enc.wait() != 0:
        raise RuntimeError('FFmpeg pipe failed during Practical-RIFE interpolation')

    out_mp4 = out_dir / 'interpolated.mp4'
    has_audio = _has_audio_stream(in_file)
    if has_audio:
        if slow_factor < 0.999:
            pts_scale = round(1.0 / slow_factor, 6)
            atempo = []
            rem = slow_factor
            while rem < 0.5:
                atempo.append('atempo=0.5')
                rem *= 2.0
            atempo.append(f'atempo={rem:.4f}')
            subprocess.run([
                'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
                '-i', str(silent_mp4), '-i', str(in_file),
                '-filter_complex', f'[0:v]setpts={pts_scale}*PTS[v];[1:a]{",".join(atempo)}[a]',
                '-map', '[v]', '-map', '[a]', *_h264_encode_args(crf=16, preset='medium', width=w, height=h),
                '-c:a', 'aac', '-b:a', '192k', '-shortest', '-movflags', '+faststart', str(out_mp4),
            ], check=True)
            silent_mp4.unlink(missing_ok=True)
        else:
            _remux_audio_if_present(in_file, silent_mp4, out_mp4)
            silent_mp4.unlink(missing_ok=True)
    else:
        shutil.move(str(silent_mp4), str(out_mp4))
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-i', str(out_mp4), '-frames:v', '1', str(out_dir / 'preview_mid.png')], check=True)
    if not item.get('_keep_model_warm'):
        _BATCH_MODEL_CACHE.pop(m_cache_key, None)
        del rife_model
    report = {
        'model': f'rife-v{ver_tag}', 'repo_sha': actual_repo_sha,
        'frame_gate_enabled': True,
        'skipped_duplicates': skipped_duplicates, 'skipped_cuts': skipped_cuts,
        'interpolated_pairs': interpolated_pairs,
        'multiplier': multi, 'src_fps': src_fps, 'out_fps': out_fps,
        'src_frames': src_frames, 'out_frames': out_frames, 'slow_factor': slow_factor,
        'deband': deband, 'fp16': use_fp16, 'audio_preserved': has_audio, 'cache': cache_meta,
    }
    (out_dir / 'interpolate-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return {
        'model_id': f'rife-v{ver_tag}', 'repo_sha': actual_repo_sha,
        'frame_gate_enabled': True,
        'skipped_duplicates': skipped_duplicates, 'skipped_cuts': skipped_cuts,
        'interpolated_pairs': interpolated_pairs,
        'out_fps': out_fps, 'out_frames': out_frames, 'cache': cache_meta,
        'outputs': ['interpolated.mp4', 'preview_mid.png', 'interpolate-report.json'],
    }

def _run_vlm_review(item, in_file, out_dir):
    params = item.get('params') or {}
    model_id = str(item.get('model') or 'Qwen/Qwen2.5-VL-7B-Instruct').strip()
    cache_key = model_id.split('/')[-1].lower().replace('-', '_').replace('.', '_')
    focus = str(params.get('focus') or 'general').strip()
    max_frames = max(2, min(24, int(params.get('max_frames') or 12)))
    custom_prompt = (params.get('prompt') or '').strip()

    _pip_install('transformers>=4.57.0,<4.58.0', 'accelerate', 'qwen-vl-utils', 'pillow')
    use_4bit = vram_gb < 20.0 and '3b' not in model_id.lower()
    if use_4bit:
        print('[openedit-cloud] upgrading bitsandbytes for 4-bit NF4 VLM inference...', flush=True)
        _pip_install('-U', 'bitsandbytes>=0.45.0')

    frames_dir = out_dir / '_vlm_frames'
    shutil.rmtree(frames_dir, ignore_errors=True)
    frames_dir.mkdir(parents=True, exist_ok=True)
    is_img = in_file.suffix.lower() in ('.png', '.jpg', '.jpeg', '.webp', '.bmp')
    if is_img:
        shutil.copy2(in_file, frames_dir / '00001.jpg')
        dur = 0.0
    else:
        pr = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(in_file)], capture_output=True, text=True)
        try:
            dur = max(0.5, float((pr.stdout or '2.0').strip()))
        except ValueError:
            dur = 2.0
        sample_fps = max(0.25, min(2.0, float(params.get('fps') or (max_frames / dur))))
        subprocess.run([
            'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-i', str(in_file),
            '-vf', f'fps={sample_fps:.3f},scale=640:-2:flags=lanczos',
            '-frames:v', str(max_frames), '-q:v', '3', str(frames_dir / '%05d.jpg'),
        ], check=True)
    frames = sorted(frames_dir.glob('*.jpg'))
    if not frames:
        raise RuntimeError(f'No frames extracted for VLM review from {in_file}')

    cols = min(4, len(frames))
    rows = max(1, math.ceil(len(frames) / cols))
    subprocess.run([
        'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
        '-pattern_type', 'glob', '-i', str(frames_dir / '*.jpg'),
        '-vf', f'tile={cols}x{rows}:margin=4:padding=4:color=black',
        '-frames:v', '1', str(out_dir / 'contact_sheet.jpg'),
    ], check=False)

    from huggingface_hub import snapshot_download
    def _dl_vlm(dst):
        snapshot_download(repo_id=model_id, local_dir=str(dst))
    local_dir, cache_meta = _model_cache.ensure_dir(cache_key, _dl_vlm, source_repo=model_id)

    from transformers import AutoModelForImageTextToText, AutoProcessor
    from qwen_vl_utils import process_vision_info
    load_kw = {'device_map': 'auto', 'attn_implementation': 'sdpa'}
    if use_4bit:
        from transformers import BitsAndBytesConfig
        load_kw['quantization_config'] = BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type='nf4', bnb_4bit_compute_dtype=torch.float16,
        )
    else:
        load_kw['torch_dtype'] = torch.bfloat16

    processor = AutoProcessor.from_pretrained(str(local_dir))
    model = AutoModelForImageTextToText.from_pretrained(str(local_dir), **load_kw)
    review_prompt = custom_prompt or (
        f'You are a senior film director and finishing colorist reviewing sampled frames of a cut (focus={focus}). '
        'Inspect continuity, visual artifacts, framing/composition, subtitle legibility, and exposure consistency. '
        'Reply ONLY with valid JSON: {"summary": str, "overall_score_10": number, "issues": [{"frame_idx": int, "category": str, "severity": "low|medium|high", "observation": str, "suggestion": str}]}.'
    )
    content = [{'type': 'image', 'image': str(p)} for p in frames]
    content.append({'type': 'text', 'text': review_prompt})
    messages = [{'role': 'user', 'content': content}]
    text = processor.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    image_inputs, video_inputs = process_vision_info(messages)
    inputs = processor(text=[text], images=image_inputs, videos=video_inputs, padding=True, return_tensors='pt').to('cuda' if device == 'cuda' else 'cpu')
    with torch.inference_mode():
        gen_ids = model.generate(**inputs, max_new_tokens=int(params.get('max_new_tokens') or 512))
    trimmed = [out_ids[len(in_ids):] for in_ids, out_ids in zip(inputs.input_ids, gen_ids)]
    raw_reply = processor.batch_decode(trimmed, skip_special_tokens=True, clean_up_tokenization_spaces=False)[0].strip()
    del model, processor

    parsed = {'raw_text': raw_reply}
    cleaned = raw_reply
    if '```json' in cleaned:
        cleaned = cleaned.split('```json', 1)[1].split('```', 1)[0].strip()
    elif '```' in cleaned:
        cleaned = cleaned.split('```', 1)[1].split('```', 1)[0].strip()
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            parsed = obj
    except Exception:
        pass

    review_payload = {
        'model_id': model_id, 'quantized_4bit': use_4bit, 'focus': focus,
        'frames_sampled': len(frames), 'duration_sec': round(dur, 2),
        'review': parsed, 'raw_reply': raw_reply, 'cache': cache_meta,
    }
    (out_dir / 'vlm_review.json').write_text(json.dumps(review_payload, ensure_ascii=False, indent=2), encoding='utf-8')
    md_lines = [f'# VLM Director Review ({model_id})', '', f"- Frames sampled: {len(frames)} (4-bit: {use_4bit})", '']
    if isinstance(parsed, dict) and 'summary' in parsed:
        md_lines.extend([f"**Summary:** {parsed.get('summary')}", f"**Score:** {parsed.get('overall_score_10', 'N/A')}/10", ''])
        for iss in parsed.get('issues') or []:
            md_lines.append(f"- [{iss.get('severity', '?')}] Frame {iss.get('frame_idx', '?')} ({iss.get('category', '')}): {iss.get('observation', '')} -> {iss.get('suggestion', '')}")
    else:
        md_lines.append(raw_reply)
    (out_dir / 'vlm_review.md').write_text('\n'.join(md_lines) + '\n', encoding='utf-8')
    shutil.rmtree(frames_dir, ignore_errors=True)
    outs = ['vlm_review.json', 'vlm_review.md']
    if (out_dir / 'contact_sheet.jpg').is_file():
        outs.append('contact_sheet.jpg')
    return {'model_id': model_id, 'quantized_4bit': use_4bit, 'frames_sampled': len(frames), 'cache': cache_meta, 'outputs': outs}

def _run_blooper_qc(item, in_file, out_dir):
    import re
    params = item.get('params') or {}
    stages = list(params.get('stages') or ('physics', 'face', 'objects', 'continuity'))
    vlm_model = str(params.get('vlm_model') or item.get('model') or 'Qwen/Qwen3-VL-8B-Instruct').strip()
    physics_model = str(params.get('physics_model') or 'TIGER-Lab/VideoScore2').strip()
    detector_model = str(params.get('detector_model') or 'IDEA-Research/grounding-dino-base').strip()
    preset = str(params.get('preset') or 'general').strip().lower()
    forbidden_objects = [str(x).strip() for x in (params.get('resolved_forbidden_objects') or params.get('forbidden_objects') or ()) if str(x).strip()]
    shot_prompts = [str(x).strip() for x in (params.get('shot_prompts') or ()) if str(x).strip()]
    global_prompt = str(params.get('prompt') or '').strip()
    ref_names = [str(x).strip() for x in (params.get('reference_names') or ()) if str(x).strip()]

    scene_threshold = float(params.get('scene_threshold') if params.get('scene_threshold') is not None else 0.22)
    min_shot_sec = float(params.get('min_shot_sec') if params.get('min_shot_sec') is not None else 0.6)
    max_shots = max(1, min(32, int(params.get('max_shots') or 12)))
    physics_threshold = float(params.get('physics_threshold') if params.get('physics_threshold') is not None else 2.5)
    face_threshold = float(params.get('face_threshold') if params.get('face_threshold') is not None else 0.363)
    box_threshold = float(params.get('box_threshold') if params.get('box_threshold') is not None else 0.35)
    text_threshold = float(params.get('text_threshold') if params.get('text_threshold') is not None else 0.25)
    mode = str(params.get('mode') or 'auto').strip().lower()
    single_shot = bool(params.get('single_shot', False)) or (mode == 'raw_clip')
    explicit_cuts = [float(x) for x in (params.get('cut_times') or ()) if float(x) > 0]

    _pip_install('transformers>=4.57.0,<4.58.0', 'accelerate', 'qwen-vl-utils>=0.0.14', 'pillow', 'opencv-python-headless')
    if vram_gb < 20.0:
        print('[openedit-cloud] upgrading bitsandbytes for 4-bit NF4 blooper-qc inference...', flush=True)
        _pip_install('-U', 'bitsandbytes>=0.45.0')

    import cv2
    import numpy as np
    from PIL import Image, ImageDraw
    from huggingface_hub import hf_hub_download, snapshot_download

    qc_tmp = out_dir / '_blooper_tmp'
    shutil.rmtree(qc_tmp, ignore_errors=True)
    shots_dir = qc_tmp / 'shots'
    crops_dir = qc_tmp / 'crops'
    vlm_ev_dir = qc_tmp / 'vlm_evidence'
    shots_dir.mkdir(parents=True, exist_ok=True)
    crops_dir.mkdir(parents=True, exist_ok=True)
    vlm_ev_dir.mkdir(parents=True, exist_ok=True)

    is_img = in_file.suffix.lower() in ('.png', '.jpg', '.jpeg', '.webp', '.bmp')
    dur = 0.0
    src_w, src_h, src_fps = 0, 0, 30.0
    shots = []
    cut_source = 'single_image'
    if is_img:
        with Image.open(in_file) as im:
            im_rgb = im.convert('RGB')
            src_w, src_h = im_rgb.size
            p_shot = shots_dir / 'shot_001_mid.jpg'
            im_rgb.save(p_shot, quality=95)
        shots.append({
            'shot_idx': 1, 'start_s': 0.0, 'end_s': 0.0, 'duration_s': 0.0,
            'frames': {'mid': p_shot},
        })
    else:
        src_w, src_h, src_fps = _probe_fps_and_dims(in_file)
        pr = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(in_file)], capture_output=True, text=True)
        try:
            dur = max(0.5, float((pr.stdout or '2.0').strip()))
        except ValueError:
            dur = 2.0

        if single_shot:
            cuts = []
            cut_source = 'single_shot'
        elif explicit_cuts:
            cuts = sorted({round(ct, 3) for ct in explicit_cuts if 0.05 < ct < (dur - 0.05)})
            cut_source = 'explicit_cut_times'
        else:
            cut_source = 'scene_detect'
            sc_proc = subprocess.run([
                'ffmpeg', '-hide_banner', '-loglevel', 'info', '-i', str(in_file),
                '-vf', f"select='gt(scene,{scene_threshold:.3f})',showinfo",
                '-f', 'null', '-',
            ], capture_output=True, text=True)
            raw_cuts = [float(m.group(1)) for m in re.finditer(r'pts_time:([0-9]+(?:\.[0-9]+)?)', sc_proc.stderr or '')]
            cuts = []
            last_t = 0.0
            for ct in sorted(raw_cuts):
                if ct >= min_shot_sec and (dur - ct) >= min_shot_sec and (ct - last_t) >= min_shot_sec:
                    cuts.append(round(ct, 3))
                    last_t = ct
        bounds = [0.0] + cuts + [round(dur, 3)]
        for i in range(len(bounds) - 1):
            s_t = bounds[i]
            e_t = bounds[i + 1]
            d_t = max(0.05, e_t - s_t)
            s_idx = i + 1
            t_map = {
                'start': min(e_t, s_t + min(0.15, d_t * 0.15)),
                'mid': s_t + d_t * 0.5,
                'end': max(s_t, e_t - min(0.15, d_t * 0.15)),
            }
            f_map = {}
            for tag, ts in t_map.items():
                out_jpg = shots_dir / f'shot_{s_idx:03d}_{tag}.jpg'
                subprocess.run([
                    'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
                    '-ss', f'{ts:.3f}', '-i', str(in_file),
                    '-frames:v', '1', '-vf', "scale='min(1280,iw)':-2:flags=lanczos",
                    '-q:v', '2', str(out_jpg),
                ], check=False)
                if out_jpg.is_file():
                    f_map[tag] = out_jpg
            if not f_map:
                fallback_jpg = shots_dir / f'shot_{s_idx:03d}_mid.jpg'
                subprocess.run([
                    'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
                    '-i', str(in_file), '-frames:v', '1', '-vf', "scale='min(1280,iw)':-2:flags=lanczos",
                    '-q:v', '2', str(fallback_jpg),
                ], check=True)
                f_map['mid'] = fallback_jpg
            shots.append({
                'shot_idx': s_idx,
                'start_s': round(s_t, 3),
                'end_s': round(e_t, 3),
                'duration_s': round(d_t, 3),
                'frames': f_map,
            })

    if not shots:
        raise RuntimeError(f'No shots or frames extracted for blooper-qc from {in_file}')

    if len(shots) <= max_shots:
        eval_shots = list(shots)
    else:
        idxs = sorted({int(round(i * (len(shots) - 1) / (max_shots - 1))) for i in range(max_shots)})
        eval_shots = [shots[i] for i in idxs]

    mid_paths = [s['frames'].get('mid') or next(iter(s['frames'].values())) for s in shots]
    if mid_paths:
        cols = min(4, len(mid_paths))
        rows = max(1, math.ceil(len(mid_paths) / cols))
        tiles = []
        tw, th = 480, 270
        for p in mid_paths:
            with Image.open(p) as im:
                im_r = im.convert('RGB')
                im_r.thumbnail((tw, th), Image.LANCZOS)
                tile = Image.new('RGB', (tw, th), (16, 16, 16))
                tile.paste(im_r, ((tw - im_r.width) // 2, (th - im_r.height) // 2))
                tiles.append(tile)
        sheet = Image.new('RGB', (cols * tw, rows * th), (10, 10, 10))
        for idx, tl in enumerate(tiles):
            sheet.paste(tl, ((idx % cols) * tw, (idx // cols) * th))
        sheet.save(out_dir / 'contact_sheet.jpg', quality=90)

    cut_pair_paths = []
    if len(shots) > 1:
        pair_imgs = []
        pw, ph = 640, 360
        for idx in range(len(shots) - 1):
            sa, sb = shots[idx], shots[idx + 1]
            pa = sa['frames'].get('end') or sa['frames'].get('mid') or next(iter(sa['frames'].values()))
            pb = sb['frames'].get('start') or sb['frames'].get('mid') or next(iter(sb['frames'].values()))
            with Image.open(pa) as ia, Image.open(pb) as ib:
                ia_r = ia.convert('RGB')
                ib_r = ib.convert('RGB')
                ia_r.thumbnail((pw, ph), Image.LANCZOS)
                ib_r.thumbnail((pw, ph), Image.LANCZOS)
                pair_canvas = Image.new('RGB', (pw * 2 + 12, ph + 32), (18, 18, 18))
                pair_canvas.paste(ia_r, ((pw - ia_r.width) // 2, 32 + (ph - ia_r.height) // 2))
                pair_canvas.paste(ib_r, (pw + 12 + (pw - ib_r.width) // 2, 32 + (ph - ib_r.height) // 2))
                dr = ImageDraw.Draw(pair_canvas)
                dr.text((10, 8), f'Cut {sa["shot_idx"]}->{sb["shot_idx"]} @ {sa["end_s"]:.2f}s | Left: Shot {sa["shot_idx"]} end', fill=(255, 220, 100))
                dr.text((pw + 22, 8), f'Right: Shot {sb["shot_idx"]} start', fill=(120, 230, 255))
                pair_p = crops_dir / f'cut_pair_{sa["shot_idx"]:03d}_{sb["shot_idx"]:03d}.jpg'
                pair_canvas.save(pair_p, quality=92)
                cut_pair_paths.append(pair_p)
                pair_imgs.append(pair_canvas)
        if pair_imgs:
            total_h = sum(im.height + 8 for im in pair_imgs[:12])
            max_w = max(im.width for im in pair_imgs[:12])
            cp_sheet = Image.new('RGB', (max_w, total_h), (8, 8, 8))
            y_off = 0
            for im in pair_imgs[:12]:
                cp_sheet.paste(im, (0, y_off))
                y_off += im.height + 8
            cp_sheet.save(out_dir / 'cut_pairs.jpg', quality=90)

    issues = []
    suspect_crop_entries = []
    cache_reports = {}
    models_used = {}
    physics_reviews = []
    face_checks = {'references': [], 'shots': [], 'anomalies': [], 'cross_shot_changes': []}
    object_detections = []
    vace_fix_suggestions = []
    continuity_review = {}

    def _parse_vs2_scores(raw_text):
        text = str(raw_text or '')
        tail = text.rsplit('</think>', 1)[-1] if '</think>' in text else text
        patterns = (
            r'visual\s+quality[^0-9\n]{0,72}?([1-5])(?:\s*/\s*5)?\b',
            r'text[- ]to[- ]video\s+alignment[^0-9\n]{0,72}?([1-5])(?:\s*/\s*5)?\b',
            r'physical(?:/common[- ]?sense)?\s+consistency[^0-9\n]{0,72}?([1-5])(?:\s*/\s*5)?\b',
        )
        out_sc = []
        for pat in patterns:
            m = re.search(pat, tail, re.IGNORECASE)
            if m is None and tail is not text:
                m = re.search(pat, text, re.IGNORECASE)
            out_sc.append(int(m.group(1)) if m else None)
        return tuple(out_sc)

    def _save_suspect_crop(src_img_path, box_norm, tag, label_text):
        with Image.open(src_img_path) as im:
            im_rgb = im.convert('RGB')
            iw, ih = im_rgb.size
            if box_norm is not None:
                bx, by, bw, bh = box_norm
                x0 = max(0, int(round(bx * iw)))
                y0 = max(0, int(round(by * ih)))
                x1 = min(iw, max(x0 + 16, int(round((bx + bw) * iw))))
                y1 = min(ih, max(y0 + 16, int(round((by + bh) * ih))))
                dr = ImageDraw.Draw(im_rgb)
                dr.rectangle([x0, y0, x1, y1], outline=(255, 64, 64), width=max(3, iw // 320))
                px0 = max(0, x0 - int(iw * 0.08))
                py0 = max(0, y0 - int(ih * 0.08))
                px1 = min(iw, x1 + int(iw * 0.08))
                py1 = min(ih, y1 + int(ih * 0.08))
                crop = im_rgb.crop((px0, py0, px1, py1))
            else:
                crop = im_rgb
            crop.thumbnail((640, 480), Image.LANCZOS)
            out_cp = crops_dir / f'{tag}.jpg'
            crop.save(out_cp, quality=92)
            suspect_crop_entries.append((out_cp, label_text))
            return out_cp

    # Stage 1: Single-shot physics & artifact evaluation (TIGER-Lab/VideoScore2)
    if (not is_img) and ('physics' in stages):
        phy_cache_key = physics_model.split('/')[-1].lower().replace('-', '_').replace('.', '_')
        def _dl_phy(dst):
            snapshot_download(repo_id=physics_model, local_dir=str(dst))
        phy_dir, phy_cache_meta = _model_cache.ensure_dir(phy_cache_key, _dl_phy, source_repo=physics_model)
        cache_reports['physics'] = phy_cache_meta
        phy_4bit = vram_gb < 20.0
        models_used['physics'] = {'model_id': physics_model, 'quantized_4bit': phy_4bit}

        from transformers import AutoModelForImageTextToText, AutoProcessor
        from qwen_vl_utils import process_vision_info
        phy_kw = {'device_map': 'auto', 'attn_implementation': 'sdpa'}
        if phy_4bit:
            from transformers import BitsAndBytesConfig
            phy_kw['quantization_config'] = BitsAndBytesConfig(
                load_in_4bit=True, bnb_4bit_quant_type='nf4', bnb_4bit_compute_dtype=torch.float16,
            )
        else:
            phy_kw['torch_dtype'] = torch.bfloat16

        phy_proc = AutoProcessor.from_pretrained(str(phy_dir))
        phy_mod = AutoModelForImageTextToText.from_pretrained(str(phy_dir), **phy_kw)
        try:
            for e_idx, sh in enumerate(eval_shots):
                s_idx = sh['shot_idx']
                print(f'[openedit-cloud] blooper-qc Stage 1/4 (VideoScore2): shot {s_idx}/{len(shots)}...', flush=True)
                vs_dir = qc_tmp / f'vs2_s{s_idx:03d}'
                vs_dir.mkdir(parents=True, exist_ok=True)
                subprocess.run([
                    'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
                    '-ss', f'{sh["start_s"]:.3f}', '-t', f'{max(0.4, sh["duration_s"]):.3f}',
                    '-i', str(in_file),
                    '-vf', "fps=2.0,scale='min(640,iw)':-2:flags=lanczos",
                    '-frames:v', '10', '-q:v', '3', str(vs_dir / '%05d.jpg'),
                ], check=False)
                vs_frames = sorted(vs_dir.glob('*.jpg'))
                if len(vs_frames) < 2:
                    vs_frames = [sh['frames'][k] for k in ('start', 'mid', 'end') if k in sh['frames']]
                if len(vs_frames) == 1:
                    vs_frames = [vs_frames[0], vs_frames[0]]
                t2v_prompt = (shot_prompts[e_idx] if e_idx < len(shot_prompts) else global_prompt) or 'A coherent, physically realistic video shot.'
                vs_prompt = (
                    'You are an expert for evaluating AI-generated videos from three dimensions: '
                    '(1) visual quality – clarity, smoothness, artifacts; '
                    '(2) text-to-video alignment – fidelity to the prompt; '
                    '(3) physical/common-sense consistency – naturalness and physics plausibility.\n'
                    f'Video prompt: {t2v_prompt}\n'
                    'Please output in this format: visual quality: <v_score>; text-to-video alignment: <t_score>, physical/common-sense consistency: <p_score>'
                )
                msgs = [{'role': 'user', 'content': [
                    {'type': 'video', 'video': [str(p) for p in vs_frames], 'fps': 2.0},
                    {'type': 'text', 'text': vs_prompt},
                ]}]
                txt = phy_proc.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
                im_in, vid_in, vid_kw = process_vision_info(msgs, return_video_kwargs=True)
                inp = phy_proc(text=[txt], images=im_in, videos=vid_in, padding=True, return_tensors='pt', **(vid_kw or {})).to('cuda' if device == 'cuda' else 'cpu')
                with torch.inference_mode():
                    g_ids = phy_mod.generate(**inp, max_new_tokens=384)
                trimmed = [o[len(i):] for i, o in zip(inp.input_ids, g_ids)]
                raw_vs = phy_proc.batch_decode(trimmed, skip_special_tokens=True, clean_up_tokenization_spaces=False)[0].strip()
                vq, ta, pc = _parse_vs2_scores(raw_vs)
                flagged = bool((vq is not None and vq <= physics_threshold) or (pc is not None and pc <= physics_threshold))
                rec = {
                    'shot_idx': s_idx,
                    'time_range_s': [sh['start_s'], sh['end_s']],
                    'visual_quality': vq,
                    'text_alignment': ta,
                    'physical_consistency': pc,
                    'flagged': flagged,
                    'reasoning': raw_vs,
                }
                physics_reviews.append(rec)
                if flagged:
                    sev = 'high' if ((vq is not None and vq <= 1) or (pc is not None and pc <= 1)) else 'medium'
                    mid_p = sh['frames'].get('mid') or next(iter(sh['frames'].values()))
                    _save_suspect_crop(mid_p, None, f'phy_s{s_idx:03d}', f'Shot {s_idx} Physics/Artifact VQ={vq} PC={pc}')
                    issues.append({
                        'stage': 'physics',
                        'shot_idx': s_idx,
                        'time_s': sh['start_s'],
                        'category': 'physics_or_artifact',
                        'severity': sev,
                        'observation': f'VideoScore2 flagged Shot {s_idx} ({sh["start_s"]:.2f}s-{sh["end_s"]:.2f}s): visual_quality={vq}/5, physical={pc}/5. {raw_vs[:280]}',
                        'suggestion': 'Inspect motion/hand/object integrity and regenerate or repair segment if distortion is visible.',
                    })
                shutil.rmtree(vs_dir, ignore_errors=True)
        finally:
            del phy_mod, phy_proc
            _cleanup_cuda()

    # Stage 2a: OpenCV YuNet + SFace identity continuity (MIT + Apache-2.0)
    ref_paths = _resolve_extra_list(item, work, 'reference_images')
    if 'face' in stages:
        print(f'[openedit-cloud] blooper-qc Stage 2a/4 (YuNet+SFace): checking {len(shots)} shots against {len(ref_paths)} refs...', flush=True)
        face_dir = _model_cache.local_root / 'opencv_face'
        face_dir.mkdir(parents=True, exist_ok=True)
        yunet_p, yunet_st = _model_cache.ensure_drive_file(
            'models/opencv_face/face_detection_yunet_2023mar.onnx',
            face_dir / 'face_detection_yunet_2023mar.onnx',
            lambda dst: shutil.copy2(
                hf_hub_download(repo_id='opencv/face_detection_yunet', filename='face_detection_yunet_2023mar.onnx'),
                dst,
            ),
        )
        sface_p, sface_st = _model_cache.ensure_drive_file(
            'models/opencv_face/face_recognition_sface_2021dec.onnx',
            face_dir / 'face_recognition_sface_2021dec.onnx',
            lambda dst: shutil.copy2(
                hf_hub_download(repo_id='opencv/face_recognition_sface', filename='face_recognition_sface_2021dec.onnx'),
                dst,
            ),
        )
        cache_reports['face'] = {'yunet': yunet_st, 'sface': sface_st}
        models_used['face'] = {
            'detector': 'opencv/face_detection_yunet (MIT)',
            'recognizer': 'opencv/face_recognition_sface (Apache-2.0)',
        }
        detector = cv2.FaceDetectorYN.create(str(yunet_p), '', (320, 320), 0.6, 0.3, 5000)
        recognizer = cv2.FaceRecognizerSF.create(str(sface_p), '')

        def _extract_primary_face(img_p):
            bgr = cv2.imread(str(img_p))
            if bgr is None:
                return None
            ih, iw = bgr.shape[:2]
            scale = min(1.0, 1280.0 / max(iw, ih, 1))
            if scale < 1.0:
                proc_bgr = cv2.resize(bgr, (max(32, int(round(iw * scale))), max(32, int(round(ih * scale)))), interpolation=cv2.INTER_AREA)
            else:
                proc_bgr = bgr
            ph, pw = proc_bgr.shape[:2]
            detector.setInputSize((pw, ph))
            _, faces = detector.detect(proc_bgr)
            if faces is None or len(faces) == 0:
                return None
            best = None
            best_rank = -1.0
            for f in faces:
                fw, fh, fscore = float(f[2]), float(f[3]), float(f[14])
                if fscore < 0.6 or fw < 24 or fh < 24:
                    continue
                rank = fw * fh * fscore
                if rank > best_rank:
                    best_rank = rank
                    best = f
            if best is None:
                return None
            aligned = recognizer.alignCrop(proc_bgr, best)
            feat = recognizer.feature(aligned)
            box_norm = [
                round(max(0.0, float(best[0]) / pw), 4),
                round(max(0.0, float(best[1]) / ph), 4),
                round(min(1.0, float(best[2]) / pw), 4),
                round(min(1.0, float(best[3]) / ph), 4),
            ]
            return {'feat': feat, 'score': round(float(best[14]), 4), 'box_norm': box_norm}

        ref_feats = []
        for r_idx, rp in enumerate(ref_paths):
            rf = _extract_primary_face(rp)
            r_name = ref_names[r_idx] if r_idx < len(ref_names) else rp.stem
            face_checks['references'].append({'name': r_name, 'file': rp.name, 'face_found': rf is not None})
            if rf is not None:
                ref_feats.append({'name': r_name, 'feat': rf['feat']})

        prev_mid_feat = None
        prev_shot_idx = None
        for sh in shots:
            s_idx = sh['shot_idx']
            frame_feats = {}
            for tag in ('start', 'mid', 'end'):
                fp = sh['frames'].get(tag)
                if fp:
                    fd = _extract_primary_face(fp)
                    if fd is not None:
                        frame_feats[tag] = (fp, fd)
            shot_entry = {'shot_idx': s_idx, 'faces_detected': sorted(frame_feats.keys())}
            rep_pair = frame_feats.get('mid') or (next(iter(frame_feats.values())) if frame_feats else None)
            if rep_pair is not None and ref_feats:
                rep_fp, rep_fd = rep_pair
                sims = []
                for rf in ref_feats:
                    cos = float(recognizer.match(rf['feat'], rep_fd['feat'], cv2.FaceRecognizerSF_FR_COSINE))
                    sims.append((rf['name'], round(cos, 4)))
                best_name, best_cos = max(sims, key=lambda x: x[1])
                shot_entry['best_ref_match'] = best_name
                shot_entry['best_ref_cosine'] = best_cos
                if best_cos < face_threshold:
                    sev = 'high' if best_cos < (face_threshold - 0.12) else 'medium'
                    _save_suspect_crop(rep_fp, rep_fd['box_norm'], f'face_ref_s{s_idx:03d}', f'Shot {s_idx} Face Drift cos={best_cos:.3f}')
                    anom = {
                        'type': 'reference_mismatch', 'shot_idx': s_idx, 'cosine': best_cos, 'threshold': face_threshold, 'best_ref': best_name,
                    }
                    face_checks['anomalies'].append(anom)
                    issues.append({
                        'stage': 'face',
                        'shot_idx': s_idx,
                        'time_s': sh['start_s'],
                        'category': 'face_identity_drift',
                        'severity': sev,
                        'observation': f'Shot {s_idx} primary face cosine={best_cos:.3f} vs reference {best_name} (< {face_threshold}).',
                        'suggestion': 'Check character facial identity consistency against cast-bible reference image.',
                    })
            if len(frame_feats) >= 2:
                f_items = list(frame_feats.items())
                intra_min = 1.0
                for a_i in range(len(f_items)):
                    for b_i in range(a_i + 1, len(f_items)):
                        c_val = float(recognizer.match(f_items[a_i][1][1]['feat'], f_items[b_i][1][1]['feat'], cv2.FaceRecognizerSF_FR_COSINE))
                        if c_val < intra_min:
                            intra_min = c_val
                shot_entry['intra_shot_min_cosine'] = round(intra_min, 4)
                if intra_min < face_threshold:
                    anom = {'type': 'intra_shot_face_morph', 'shot_idx': s_idx, 'cosine': round(intra_min, 4), 'threshold': face_threshold}
                    face_checks['anomalies'].append(anom)
                    if rep_pair is not None:
                        _save_suspect_crop(rep_pair[0], rep_pair[1]['box_norm'], f'face_intra_s{s_idx:03d}', f'Shot {s_idx} Intra-Face cos={intra_min:.3f}')
                    issues.append({
                        'stage': 'face',
                        'shot_idx': s_idx,
                        'time_s': sh['start_s'],
                        'category': 'intra_shot_face_morph',
                        'severity': 'medium',
                        'observation': f'Shot {s_idx} face embedding drifts inside the same shot (min cosine={intra_min:.3f} < {face_threshold}).',
                        'suggestion': 'Inspect start/mid/end frames of this shot for facial warping or morphing.',
                    })
            if rep_pair is not None:
                cur_fp, cur_fd = rep_pair
                if (not ref_feats) and prev_mid_feat is not None:
                    cross_cos = float(recognizer.match(prev_mid_feat, cur_fd['feat'], cv2.FaceRecognizerSF_FR_COSINE))
                    shot_entry['prev_shot_cosine'] = round(cross_cos, 4)
                    if cross_cos < face_threshold:
                        change_rec = {
                            'type': 'cross_shot_face_change', 'from_shot': prev_shot_idx, 'to_shot': s_idx, 'cosine': round(cross_cos, 4),
                        }
                        face_checks['cross_shot_changes'].append(change_rec)
                        if mode == 'continuity_drama':
                            face_checks['anomalies'].append(change_rec)
                            issues.append({
                                'stage': 'face',
                                'shot_idx': s_idx,
                                'time_s': sh['start_s'],
                                'category': 'cross_shot_face_change',
                                'severity': 'low',
                                'observation': f'Dominant face changed between Shot {prev_shot_idx} and Shot {s_idx} (cosine={cross_cos:.3f}); verify if intentional dialogue cut or identity drift.',
                                'suggestion': 'Provide reference_images to distinguish cast members from unintended face swap.',
                            })
                prev_mid_feat = cur_fd['feat']
                prev_shot_idx = s_idx
            else:
                prev_mid_feat = None
                prev_shot_idx = None
            face_checks['shots'].append(shot_entry)

    # Stage 2b: Open-vocabulary forbidden / anachronistic object localization (Grounding DINO, Apache-2.0)
    if ('objects' in stages) and forbidden_objects:
        print(f'[openedit-cloud] blooper-qc Stage 2b/4 (Grounding DINO): scanning {len(shots)} shots for {len(forbidden_objects)} terms...', flush=True)
        det_cache_key = detector_model.split('/')[-1].lower().replace('-', '_').replace('.', '_')
        def _dl_det(dst):
            snapshot_download(repo_id=detector_model, local_dir=str(dst))
        det_dir, det_cache_meta = _model_cache.ensure_dir(det_cache_key, _dl_det, source_repo=detector_model)
        cache_reports['objects'] = det_cache_meta
        models_used['objects'] = {'model_id': detector_model, 'preset': preset, 'terms_count': len(forbidden_objects)}

        from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor
        det_proc = AutoProcessor.from_pretrained(str(det_dir))
        det_mod = AutoModelForZeroShotObjectDetection.from_pretrained(str(det_dir)).to('cuda' if device == 'cuda' else 'cpu')
        det_query = '. '.join(obj.lower() for obj in forbidden_objects) + '.'
        pp_sig = inspect.signature(det_proc.post_process_grounded_object_detection).parameters
        try:
            for sh in shots:
                s_idx = sh['shot_idx']
                best_by_label = {}
                for tag in ('start', 'mid', 'end'):
                    fp = sh['frames'].get(tag)
                    if not fp:
                        continue
                    with Image.open(fp) as im:
                        im_rgb = im.convert('RGB')
                        iw, ih = im_rgb.size
                        dinp = det_proc(images=im_rgb, text=det_query, return_tensors='pt').to('cuda' if device == 'cuda' else 'cpu')
                        with torch.inference_mode():
                            dout = det_mod(**dinp)
                        pp_kw = {'outputs': dout, 'input_ids': dinp.input_ids, 'target_sizes': [(ih, iw)]}
                        if 'threshold' in pp_sig:
                            pp_kw['threshold'] = box_threshold
                        elif 'box_threshold' in pp_sig:
                            pp_kw['box_threshold'] = box_threshold
                        if 'text_threshold' in pp_sig:
                            pp_kw['text_threshold'] = text_threshold
                        res_list = det_proc.post_process_grounded_object_detection(**pp_kw)
                    if not res_list:
                        continue
                    r0 = res_list[0]
                    lbls = r0.get('text_labels') if 'text_labels' in r0 else r0.get('labels')
                    for sc, lbl, bx in zip(r0['scores'], lbls or [], r0['boxes']):
                        score_v = round(float(sc.item()), 4)
                        lbl_s = str(lbl).strip()
                        if not lbl_s:
                            continue
                        x1, y1, x2, y2 = [float(v) for v in bx.tolist()]
                        nx = max(0.0, (x1 / max(iw, 1)) - 0.04)
                        ny = max(0.0, (y1 / max(ih, 1)) - 0.04)
                        nx2 = min(1.0, (x2 / max(iw, 1)) + 0.04)
                        ny2 = min(1.0, (y2 / max(ih, 1)) + 0.04)
                        box_norm = [round(nx, 4), round(ny, 4), round(max(0.02, nx2 - nx), 4), round(max(0.02, ny2 - ny), 4)]
                        prev = best_by_label.get(lbl_s.lower())
                        if prev is None or score_v > prev['score']:
                            best_by_label[lbl_s.lower()] = {
                                'shot_idx': s_idx, 'frame_tag': tag, 'frame_path': fp,
                                'label': lbl_s, 'score': score_v, 'box_norm': box_norm,
                            }
                for hit in best_by_label.values():
                    object_detections.append({
                        'shot_idx': hit['shot_idx'],
                        'time_s': sh['start_s'],
                        'frame_tag': hit['frame_tag'],
                        'label': hit['label'],
                        'score': hit['score'],
                        'box_norm': hit['box_norm'],
                    })
                    _save_suspect_crop(
                        hit['frame_path'], hit['box_norm'],
                        f'obj_s{s_idx:03d}_{re.sub(r"[^a-zA-Z0-9]+", "_", hit["label"])[:16]}',
                        f'Shot {s_idx} Object: {hit["label"]} ({hit["score"]:.2f})',
                    )
                    issues.append({
                        'stage': 'objects',
                        'shot_idx': s_idx,
                        'time_s': sh['start_s'],
                        'category': 'forbidden_or_anachronistic_object',
                        'severity': 'high' if hit['score'] >= 0.50 else 'medium',
                        'observation': f'Detected {hit["label"]!r} (conf={hit["score"]:.2f}) in Shot {s_idx} ({hit["frame_tag"]}) at box={hit["box_norm"]}.',
                        'suggestion': f'Remove {hit["label"]!r} via VACE inpaint or re-crop/regenerate Shot {s_idx}.',
                    })
                    vace_fix_suggestions.append({
                        'id': f'fix_s{s_idx:02d}_{len(vace_fix_suggestions) + 1}',
                        'task': 'vace',
                        'shot_idx': s_idx,
                        'time_range_s': [sh['start_s'], sh['end_s']],
                        'detected_label': hit['label'],
                        'confidence': hit['score'],
                        'params': {
                            'mode': 'inpaint',
                            'box': hit['box_norm'],
                            'prompt': f'clean natural background without {hit["label"]}, consistent scene lighting and texture',
                        },
                    })
        finally:
            del det_mod, det_proc
            _cleanup_cuda()

    # Stage 3: High-res cross-shot continuity & semantic blooper review (Qwen3-VL / Qwen2.5-VL)
    if 'continuity' in stages:
        print(f'[openedit-cloud] blooper-qc Stage 3/4 ({vlm_model}): loading continuity VLM...', flush=True)
        vlm_cache_key = vlm_model.split('/')[-1].lower().replace('-', '_').replace('.', '_')
        def _dl_vlm(dst):
            snapshot_download(repo_id=vlm_model, local_dir=str(dst))
        vlm_model_dir, vlm_cache_meta = _model_cache.ensure_dir(vlm_cache_key, _dl_vlm, source_repo=vlm_model)
        cache_reports['continuity'] = vlm_cache_meta
        vlm_4bit = vram_gb < 20.0 and '3b' not in vlm_model.lower()
        models_used['continuity'] = {'model_id': vlm_model, 'quantized_4bit': vlm_4bit}

        max_ev_imgs = 10 if vram_gb < 28.0 else 16
        evidence_items = []
        def _add_ev(src_p, tag):
            if len(evidence_items) >= max_ev_imgs or not src_p or not Path(src_p).is_file():
                return
            dst_p = vlm_ev_dir / f'{len(evidence_items) + 1:02d}_{tag}.jpg'
            with Image.open(src_p) as im:
                im_rgb = im.convert('RGB')
                if vram_gb < 28.0:
                    max_box = (896, 512) if tag.startswith('cut_pair_') else (768, 768)
                else:
                    max_box = (1024, 1024)
                im_rgb.thumbnail(max_box, Image.LANCZOS)
                im_rgb.save(dst_p, quality=92)
            evidence_items.append((tag, dst_p))

        for r_i, rp in enumerate(ref_paths[:4]):
            rn = ref_names[r_i] if r_i < len(ref_names) else rp.stem
            _add_ev(rp, f'ref_{r_i + 1}_{re.sub(r"[^a-zA-Z0-9_-]+", "_", rn)[:16]}')
        for c_i, cp in enumerate(cut_pair_paths[:5]):
            _add_ev(cp, f'cut_pair_{c_i + 1}')
        for sh in eval_shots[:4]:
            mp = sh['frames'].get('mid') or next(iter(sh['frames'].values()))
            _add_ev(mp, f'shot_{sh["shot_idx"]:03d}_mid')
        for sc_i, (scp, _lbl) in enumerate(suspect_crop_entries[:3]):
            _add_ev(scp, f'suspect_{sc_i + 1}')

        from transformers import AutoModelForImageTextToText, AutoProcessor
        vlm_kw = {'device_map': 'auto', 'attn_implementation': 'sdpa'}
        if vlm_4bit:
            from transformers import BitsAndBytesConfig
            vlm_kw['quantization_config'] = BitsAndBytesConfig(
                load_in_4bit=True, bnb_4bit_quant_type='nf4', bnb_4bit_compute_dtype=torch.float16,
            )
        else:
            vlm_kw['torch_dtype'] = torch.bfloat16

        vlm_proc = AutoProcessor.from_pretrained(str(vlm_model_dir))
        vlm_mod = AutoModelForImageTextToText.from_pretrained(str(vlm_model_dir), **vlm_kw)
        try:
            ev_desc = ', '.join(f'Image {i + 1}={t}' for i, (t, _p) in enumerate(evidence_items))
            pre_summary = json.dumps({
                'mode': mode,
                'single_shot': single_shot,
                'cut_source': cut_source,
                'preset': preset,
                'shots_count': len(shots),
                'physics_flagged': [r['shot_idx'] for r in physics_reviews if r.get('flagged')],
                'face_anomalies': face_checks['anomalies'][:6],
                'object_detections': object_detections[:8],
            }, ensure_ascii=False)
            if mode == 'raw_clip' or len(shots) == 1:
                focus_instr = (
                    'Inspect this single clip for: (1) anatomical/hand/face/object clipping artifacts; '
                    '(2) physics anomalies or background warping; (3) garbled/corrupted on-screen text and anachronistic props. '
                    'Skip cross-cut transition commentary. '
                )
            elif mode == 'commercial_montage':
                focus_instr = (
                    'Note that different people, outfits, and scenes across cuts are NORMAL in a commercial montage. '
                    'Inspect for: (1) intra-shot face/hand/object warping or physics errors; '
                    '(2) garbled/corrupted on-screen text; (3) genuine visual artifacts or unintended objects. '
                )
            else:
                focus_instr = (
                    'Inspect for: (1) cross-shot wardrobe/prop/lighting/axis/background continuity errors between cut_pair images and reference images; '
                    '(2) anatomical/hand/face/object clipping artifacts; (3) anachronistic props or garbled/corrupted on-screen text. '
                )
            cont_prompt = (
                f'You are a strict film script supervisor and AI-video continuity auditor (mode={mode}, preset={preset}). '
                f'Provided evidence images ({len(evidence_items)}): {ev_desc}. '
                f'Automated pre-checks summary: {pre_summary}. '
                + focus_instr
                + 'IMPORTANT: Automated pre-checks (`face_anomalies`, `object_detections`) are CANDIDATES ONLY and may be false positives '
                '(e.g., normal subtitles/titles mistaken for watermarks, green walls/posters mistaken for green screen edges, or normal different people across commercial cuts). '
                'Visually verify each candidate against the actual pixels: ONLY include verified issues in `issues`, and briefly note dismissed false positives in `summary`. '
                'Reply ONLY with valid JSON: {"summary": str, "overall_score_10": number, "pass_recommended": bool, '
                '"issues": [{"shot_idx": int, "category": str, "severity": "low|medium|high", "observation": str, "suggestion": str}]}.'
            )
            msgs = [{'role': 'user', 'content': [{'type': 'image'} for _ in evidence_items] + [{'type': 'text', 'text': cont_prompt}]}]
            txt = vlm_proc.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
            ev_pil_imgs = []
            for _t, p in evidence_items:
                with Image.open(p) as im:
                    ev_pil_imgs.append(im.convert('RGB'))
            inp = vlm_proc(text=[txt], images=ev_pil_imgs, padding=True, return_tensors='pt').to('cuda' if device == 'cuda' else 'cpu')
            with torch.inference_mode():
                g_ids = vlm_mod.generate(**inp, max_new_tokens=int(params.get('max_new_tokens') or 768))
            trimmed = [o[len(i):] for i, o in zip(inp.input_ids, g_ids)]
            raw_cont = vlm_proc.batch_decode(trimmed, skip_special_tokens=True, clean_up_tokenization_spaces=False)[0].strip()

            cleaned = raw_cont
            if '```json' in cleaned:
                cleaned = cleaned.split('```json', 1)[1].split('```', 1)[0].strip()
            elif '```' in cleaned:
                cleaned = cleaned.split('```', 1)[1].split('```', 1)[0].strip()
            parsed_cont = {'raw_text': raw_cont}
            try:
                obj = json.loads(cleaned)
                if isinstance(obj, dict):
                    parsed_cont = obj
            except Exception:
                pass
            continuity_review = {'evidence_tags': [t for t, _p in evidence_items], 'review': parsed_cont, 'raw_reply': raw_cont}
            if isinstance(parsed_cont, dict) and isinstance(parsed_cont.get('issues'), list):
                for iss in parsed_cont['issues']:
                    if not isinstance(iss, dict):
                        continue
                    issues.append({
                        'stage': 'continuity',
                        'shot_idx': iss.get('shot_idx'),
                        'time_s': None,
                        'category': str(iss.get('category') or 'continuity_or_semantic'),
                        'severity': str(iss.get('severity') or 'medium').lower(),
                        'observation': str(iss.get('observation') or ''),
                        'suggestion': str(iss.get('suggestion') or ''),
                    })
        finally:
            del vlm_mod, vlm_proc
            _cleanup_cuda()

    if suspect_crop_entries:
        shown = suspect_crop_entries[:12]
        cw, ch = 640, 512
        sc_cols = min(2, len(shown))
        sc_rows = max(1, math.ceil(len(shown) / sc_cols))
        sc_sheet = Image.new('RGB', (sc_cols * cw, sc_rows * ch), (12, 12, 12))
        for idx, (cp_p, lbl_t) in enumerate(shown):
            with Image.open(cp_p) as cim:
                cr = cim.convert('RGB')
                cr.thumbnail((cw - 16, ch - 44), Image.LANCZOS)
                tile = Image.new('RGB', (cw, ch), (22, 22, 22))
                tile.paste(cr, ((cw - cr.width) // 2, 36 + (ch - 44 - cr.height) // 2))
                ImageDraw.Draw(tile).text((12, 10), lbl_t[:64], fill=(255, 220, 120))
                sc_sheet.paste(tile, ((idx % sc_cols) * cw, (idx // sc_cols) * ch))
        sc_sheet.save(out_dir / 'suspect_crops.jpg', quality=90)

    issue_counts = {'high': 0, 'medium': 0, 'low': 0}
    for iss in issues:
        sv = str(iss.get('severity') or 'medium').lower()
        if sv not in issue_counts:
            sv = 'medium'
        issue_counts[sv] += 1
    if issue_counts['high'] > 0:
        verdict = 'fail'
    elif issue_counts['medium'] > 0:
        verdict = 'warn'
    else:
        verdict = 'pass'

    shots_summary = [
        {'shot_idx': s['shot_idx'], 'start_s': s['start_s'], 'end_s': s['end_s'], 'duration_s': s['duration_s']}
        for s in shots
    ]
    report_payload = {
        'status': 'completed',
        'verdict': verdict,
        'mode': mode,
        'single_shot': single_shot,
        'cut_source': cut_source,
        'preset': preset,
        'stages_executed': stages,
        'models_used': models_used,
        'media': {'is_image': is_img, 'width': src_w, 'height': src_h, 'fps': src_fps, 'duration_sec': round(dur, 2)},
        'shots_count': len(shots),
        'shots': shots_summary,
        'issue_counts': issue_counts,
        'issues': issues,
        'physics_reviews': physics_reviews,
        'face_checks': face_checks,
        'object_detections': object_detections,
        'continuity_review': continuity_review,
        'vace_fix_suggestions_count': len(vace_fix_suggestions),
        'cache': cache_reports,
    }
    (out_dir / 'blooper_qc.json').write_text(json.dumps(report_payload, ensure_ascii=False, indent=2), encoding='utf-8')
    (out_dir / 'vace_fix_suggestions.json').write_text(json.dumps({'tasks': vace_fix_suggestions}, ensure_ascii=False, indent=2), encoding='utf-8')

    md_lines = [
        f'# Blooper & Continuity QC Report ({verdict.upper()})',
        '',
        f'- Mode: `{mode}` (`cut_source={cut_source}`) | Preset: `{preset}` | Stages: `{", ".join(stages)}` | Shots: {len(shots)} | Duration: {round(dur, 2)}s',
        f'- Issue counts: high={issue_counts["high"]}, medium={issue_counts["medium"]}, low={issue_counts["low"]}',
        '',
    ]
    cont_rev = continuity_review.get('review') if isinstance(continuity_review, dict) else None
    if isinstance(cont_rev, dict) and 'summary' in cont_rev:
        md_lines.extend([
            f"**Continuity Summary:** {cont_rev.get('summary')}",
            f"**Score:** {cont_rev.get('overall_score_10', 'N/A')}/10 (pass_recommended={cont_rev.get('pass_recommended')})",
            '',
        ])
    if issues:
        md_lines.append('## Detected Issues')
        for iss in issues:
            t_str = f' @ {iss["time_s"]:.2f}s' if iss.get('time_s') is not None else ''
            md_lines.append(f'- [{iss.get("severity", "?").upper()}] [{iss.get("stage", "")}] Shot {iss.get("shot_idx", "?")}{t_str} ({iss.get("category", "")}): {iss.get("observation", "")} -> {iss.get("suggestion", "")}')
    else:
        md_lines.append('No blooper or continuity anomalies flagged.')
    (out_dir / 'blooper_qc.md').write_text('\n'.join(md_lines) + '\n', encoding='utf-8')

    shutil.rmtree(qc_tmp, ignore_errors=True)
    outs = ['blooper_qc.json', 'blooper_qc.md', 'vace_fix_suggestions.json']
    for extra_img in ('contact_sheet.jpg', 'cut_pairs.jpg', 'suspect_crops.jpg'):
        if (out_dir / extra_img).is_file():
            outs.append(extra_img)
    return {
        'model_id': vlm_model,
        'verdict': verdict,
        'issue_counts': issue_counts,
        'shots_analyzed': len(shots),
        'models_used': models_used,
        'cache': cache_reports,
        'outputs': outs,
    }

TASK_HANDLERS = {
    'matting-hr': _run_matting_hr,
    'sam2': _run_sam2,
    'music-gen-xl': _run_music_gen_xl,
    'transcribe': _run_transcribe,
    'separate': _run_separate,
    'depth': _run_depth,
    'shot-search': _run_shot_search,
    'render-build': _run_render_build,
    'vace': _run_vace,
    'sr-upscale': _run_sr_upscale,
    'trellis-3d': _run_trellis_3d,
    'blender-render': _run_blender_render,
    'rife-vfi': _run_rife_vfi,
    'vlm-review': _run_vlm_review,
    'blooper-qc': _run_blooper_qc,
}
"""


def build_batch_remote_script(remote_name, remote_scratch_dir, tasks_manifest, *, models_cache_mode='auto'):
    """Compile ONE self-contained Colab Python script to run all queued tasks sequentially with per-task Drive sync."""
    manifest_json = json.dumps(tasks_manifest, ensure_ascii=False)
    pinned_json = json.dumps(PINNED_CLOUD_REPOS, ensure_ascii=False)
    wheels_sha_json = json.dumps(TRELLIS_WHEELS_SHA256, ensure_ascii=False)
    cache_mode = models_cache_mode if models_cache_mode in ('auto', 'hf_only', 'drive_only', 'refresh') else 'auto'
    return (
        f"REMOTE_NAME = {remote_name!r}\n"
        f"REMOTE_SCRATCH = {remote_scratch_dir!r}\n"
        f"TASKS_MANIFEST = {manifest_json!r}\n"
        f"MODELS_CACHE_MODE = {cache_mode!r}\n"
        f"PINNED_REPOS = {pinned_json}\n"
        f"TRELLIS_WHEELS_BASE = {TRELLIS_WHEELS_RELEASE_BASE!r}\n"
        f"TRELLIS_WHEELS_SHA256 = {wheels_sha_json}\n"
        f"REVIEW_REPORT_FILES = {REVIEW_REPORT_FILES!r}\n"
        f"PARTIAL_BATCH_EXIT = {PARTIAL_BATCH_EXIT}\n"
        f"_INTERMEDIATE_VIDEO_EXTS = {INTERMEDIATE_VIDEO_EXTS!r}\n"
        + _REMOTE_HELPERS
        + r"""
_batch_slug = ''.join(c if (c.isalnum() or c in '-_') else '_' for c in (Path(REMOTE_SCRATCH).name or 'batch'))[:48] or 'batch'
work = Path('/tmp/oe_cloud_batch') / _batch_slug
shutil.rmtree(work, ignore_errors=True)
(work / 'in').mkdir(parents=True, exist_ok=True)
(work / 'out').mkdir(parents=True, exist_ok=True)

tasks = json.loads(TASKS_MANIFEST)
import importlib.metadata, re
_TRANSFORMERS_TASKS = {'matting-hr', 'sam2', 'music-gen-xl', 'transcribe', 'depth', 'shot-search', 'vace'}
if any(t.get('task') in _TRANSFORMERS_TASKS for t in tasks):
    _need_tfm = False
    try:
        _ver = importlib.metadata.version('transformers')
        _m = re.match(r'^(\d+)\.(\d+)', _ver or '')
        if not _m:
            _need_tfm = True
        else:
            _maj, _min = int(_m.group(1)), int(_m.group(2))
            if (_maj, _min) < (4, 56) or (_maj, _min) >= (4, 58):
                _need_tfm = True
                print(f'[openedit-cloud] pre-flight transformers={_ver} outside [4.56, 4.58); pinning...', flush=True)
    except importlib.metadata.PackageNotFoundError:
        _need_tfm = True
    if _need_tfm:
        _pip_install('transformers>=4.56.0,<4.58.0', 'accelerate', 'safetensors', 'huggingface_hub')

if any(t.get('task') for t in tasks) and any(
    t.get('input') or t.get('extra_inputs') or t.get('drive_input_rel') or t.get('drive_input_striped') or t.get('drive_extra_inputs')
    for t in tasks
):
    print('[openedit-cloud] downloading staged batch inputs via Drive REST API...', flush=True)
    import hashlib as _hashlib
    from concurrent.futures import ThreadPoolExecutor as _TPE
    _input_cache = Path('/tmp/oe_input_cache')
    _input_cache.mkdir(parents=True, exist_ok=True)
    _fetched_rel = {}
    def _link_or_copy(cached_file, dst_path):
        dst_path.parent.mkdir(parents=True, exist_ok=True)
        if dst_path.exists() or dst_path.is_symlink():
            dst_path.unlink()
        try:
            os.symlink(cached_file, dst_path)
        except OSError:
            shutil.copy2(cached_file, dst_path)
    def _fetch_cached_input(rel_path, dst_path):
        norm_rel = str(rel_path).replace('\\', '/').strip('/')
        cached = _fetched_rel.get(norm_rel)
        if cached is None:
            cached = _input_cache / norm_rel
            ok = _drive.download_file(norm_rel, cached, skip_if_same_size=True)
            if not ok:
                raise RuntimeError(f'Staged Drive input not found: OpenEditCloud/{norm_rel}')
            _fetched_rel[norm_rel] = cached
        _link_or_copy(cached, dst_path)
    def _fetch_striped_input(striped_rel, dst_path):
        norm_rel = str(striped_rel).replace('\\', '/').strip('/')
        cached = _fetched_rel.get(norm_rel)
        if cached is None:
            stripe_dir = _input_cache / norm_rel
            manifest_p = stripe_dir / 'manifest.json'
            if not _drive.download_file(f'{norm_rel}/manifest.json', manifest_p, skip_if_same_size=False):
                raise RuntimeError(f'Staged striped manifest not found: OpenEditCloud/{norm_rel}/manifest.json')
            manifest = json.loads(manifest_p.read_text(encoding='utf-8'))
            cached = stripe_dir / manifest['filename']
            expected_bytes = int(manifest['total_bytes'])
            expected_sha = str(manifest['sha256'])
            if not (cached.is_file() and cached.stat().st_size == expected_bytes):
                parts = list(manifest['parts'])
                def _dl_part(pm):
                    p_local = stripe_dir / pm['name']
                    if not _drive.download_file(f'{norm_rel}/{pm["name"]}', p_local, skip_if_same_size=True):
                        raise RuntimeError(f'Missing striped part: OpenEditCloud/{norm_rel}/{pm["name"]}')
                    return p_local, int(pm['bytes'])
                with _TPE(max_workers=min(4, len(parts))) as pool:
                    dl_results = list(pool.map(_dl_part, parts))
                part_tmp = cached.with_name(f'.{cached.name}.reasm')
                h = _hashlib.sha256()
                written = 0
                with open(part_tmp, 'wb') as out_fh:
                    for p_local, _p_sz in dl_results:
                        with open(p_local, 'rb') as pf:
                            while True:
                                blk = pf.read(1024 * 1024)
                                if not blk:
                                    break
                                out_fh.write(blk)
                                h.update(blk)
                                written += len(blk)
                        p_local.unlink(missing_ok=True)
                if written != expected_bytes or h.hexdigest() != expected_sha:
                    part_tmp.unlink(missing_ok=True)
                    raise RuntimeError(f'Striped input integrity mismatch for {manifest["filename"]}')
                os.replace(part_tmp, cached)
            _fetched_rel[norm_rel] = cached
        _link_or_copy(cached, dst_path)
    for _t in tasks:
        _tid = _t['id']
        if _t.get('drive_input_striped'):
            _fname = _t.get('input_filename') or Path(_t['drive_input_striped']).name
            _fetch_striped_input(_t['drive_input_striped'], work / 'in' / _tid / _fname)
        elif _t.get('drive_input_rel'):
            _fname = _t.get('input_filename') or Path(_t['drive_input_rel']).name
            _dst = work / 'in' / _tid / _fname
            if _t['task'] in REVIEW_REPORT_FILES:
                if not _drive.download_file(_t['drive_input_rel'], _dst, skip_if_same_size=False):
                    raise RuntimeError(f'Staged Drive review input not found: {_t["drive_input_rel"]}')
            else:
                _fetch_cached_input(_t['drive_input_rel'], _dst)
        for _sub_rel, _ex_drive_rel in (_t.get('drive_extra_inputs') or {}).items():
            _fetch_cached_input(_ex_drive_rel, work / 'in' / _tid / _sub_rel)
    if _drive.resolve_folder(f'{REMOTE_SCRATCH}/in'):
        _drive.download_dir(f'{REMOTE_SCRATCH}/in', work / 'in')

results = []
overall_ok = True
_total_tasks = len(tasks)
_consumed_upstream = {t.get('input_from_task') for t in tasks if t.get('input_from_task')}
_skipped_intermediate = {}
for _idx, item in enumerate(tasks, 1):
    tid = item['id']
    tname = item['task']
    next_item = tasks[_idx] if _idx < _total_tasks else None
    item['_keep_model_warm'] = bool(
        next_item is not None
        and next_item.get('task') == tname
        and next_item.get('model') == item.get('model')
        and tname in ('rife-vfi', 'sr-upscale')
    )
    print(f'[openedit-cloud] [{_idx}/{_total_tasks}] START {tid} ({tname}, model={item.get("model")})', flush=True)
    t_out = work / 'out' / tid
    t_out.mkdir(parents=True, exist_ok=True)
    _reset_peak()
    t0 = time.monotonic()
    entry = {
        'id': tid,
        'task': tname,
        'verified_key': item.get('verified_key'),
        'license': item.get('license'),
        'commercial_safe': item.get('commercial_safe', True),
        'gpu': gpu_name,
        'vram_total_gb': vram_gb,
        'status': 'failed',
    }
    try:
        has_input = any(item.get(k) for k in ('input', 'input_from_task', 'drive_input_rel', 'drive_input_striped'))
        in_file = _resolve_input_file(item, work, results) if has_input else None
        handler = TASK_HANDLERS[tname]
        review_name = REVIEW_REPORT_FILES.get(tname)
        provenance = _review_provenance(item, in_file) if review_name else None
        meta = handler(item, in_file, t_out)
        if review_name:
            review_path = t_out / review_name
            review = json.loads(review_path.read_text(encoding='utf-8'))
            review.update(provenance)
            review_path.write_text(json.dumps(review, ensure_ascii=False, indent=2), encoding='utf-8')
        entry.update(meta or {})
        entry['status'] = 'passed'
    except Exception as exc:
        import traceback
        overall_ok = False
        entry['error'] = str(exc)
        entry['traceback'] = traceback.format_exc()[-1800:]
    finally:
        entry['elapsed_sec'] = round(time.monotonic() - t0, 2)
        entry['peak_vram_gb'] = _peak_gb()
        print(
            f'[openedit-cloud] [{_idx}/{_total_tasks}] DONE {tid} status={entry["status"]} '
            f'elapsed={entry["elapsed_sec"]}s peak_vram={entry["peak_vram_gb"]}GB',
            flush=True,
        )
        if entry.get('error'):
            print(f'[openedit-cloud] [{tid}] ERROR: {entry["error"]}', flush=True)
        t_out.mkdir(parents=True, exist_ok=True)
        skip_interm_media = (
            entry['status'] == 'passed'
            and tid in _consumed_upstream
            and not item.get('keep_intermediate')
        )
        if skip_interm_media:
            entry['intermediate_media_skipped'] = True
            print(f'[openedit-cloud] [{tid}] intermediate task consumed downstream: skipping heavy video upload', flush=True)
        (t_out / 'cloud_report.json').write_text(json.dumps(entry, ensure_ascii=False, indent=2), encoding='utf-8')
        try:
            if skip_interm_media:
                _drive.upload_dir(t_out, f'{REMOTE_SCRATCH}/out/{tid}', skip_exts=_INTERMEDIATE_VIDEO_EXTS)
                _skipped_intermediate[tid] = t_out
            else:
                _drive.upload_dir(t_out, f'{REMOTE_SCRATCH}/out/{tid}')
                if entry['status'] != 'passed':
                    src_tid = item.get('input_from_task')
                    if src_tid and src_tid in _skipped_intermediate:
                        src_out = _skipped_intermediate.pop(src_tid)
                        print(f'[openedit-cloud] [{tid}] downstream failed; salvage-uploading {src_tid} outputs to Drive...', flush=True)
                        try:
                            _drive.upload_dir(src_out, f'{REMOTE_SCRATCH}/out/{src_tid}', skip_if_same_size=True)
                        except Exception as salv_exc:
                            print(f'[openedit-cloud] [{src_tid}] salvage upload warning: {salv_exc}', flush=True)
        except Exception as up_exc:
            overall_ok = False
            entry['status'] = 'failed'
            entry['upload_error'] = str(up_exc)
            t_out.mkdir(parents=True, exist_ok=True)
            (t_out / 'cloud_report.json').write_text(json.dumps(entry, ensure_ascii=False, indent=2), encoding='utf-8')
            print(f'[openedit-cloud] [{tid}] Drive upload error: {up_exc}', flush=True)
        if not item.get('_keep_model_warm'):
            _clear_batch_model_cache()
            _cleanup_cuda()
    results.append(entry)

batch_report = {
    'batch_id': _batch_slug,
    'status': 'passed' if overall_ok else 'partial_or_failed',
    'device': device,
    'gpu': gpu_name,
    'vram_total_gb': vram_gb,
    'torch_version': torch.__version__,
    'models_cache_mode': MODELS_CACHE_MODE,
    'cached_models': list(CACHED_MODELS_REPORT.values()),
    'tasks': results,
}
(work / 'out' / 'batch_report.json').write_text(json.dumps(batch_report, ensure_ascii=False, indent=2), encoding='utf-8')
_drive.upload_file(work / 'out' / 'batch_report.json', f'{REMOTE_SCRATCH}/out')
shutil.rmtree(work, ignore_errors=True)
print(json.dumps(batch_report, ensure_ascii=False))
if not overall_ok:
    sys.exit(PARTIAL_BATCH_EXIT)
"""
    )
