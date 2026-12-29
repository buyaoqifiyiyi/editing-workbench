#!/usr/bin/env python3
"""Cross-genre A/B prompt variant comparison engine (read-only analysis + paired empirical summary).

Design guarantees:
- Strictly read-only: never triggers model generation, never writes to prompt_cases.sqlite3,
  and invokes ``prompt_optimizer.analyze_prompt(..., include_cases=False)``.
- Enforces controlled-variable comparability: undeclared config/ref drift marks
  ``comparability='not_comparable_config_mismatch'`` and blocks declaring a winner.
- Never exaggerates text-only comparison into a visual quality verdict: without complete,
  comparable, paired human-reviewed runs, ``can_declare_quality_winner`` is always ``False``
  and ``winner`` is always ``None``.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
from typing import Any

# ---------------------------------------------------------------------------
# Patterns for slot, timeline, and key-element diffing
# ---------------------------------------------------------------------------
_REF_SLOT_TOKEN_RE = re.compile(
    r'(@Image\d+|@图片\d+|@Video\d+|@Audio\d+|@Element\d+|\{\{\s*(?:Mixed|Image)\s*\d+\s*\}\}|\{\{[^{}\n]{1,40}\}\})',
    re.IGNORECASE,
)
_EN_IMAGE_SLOT_RE = re.compile(r'@Image(\d+)', re.IGNORECASE)
_ZH_IMAGE_SLOT_RE = re.compile(r'@图片(\d+)')
_QUOTED_TEXT_RE = re.compile(r'[“"]([^”"\n]{1,120})[”"]|「([^」\n]{1,120})」')
_MJ_FLAG_RE = re.compile(
    r'(--(?:ar|aspect|raw|sref|oref|cref|v|niji|stylize|s|chaos|c|weird|w|seed|iw|cw|sw|ow|tile|style|no)\b(?:\s+[^\s-][^\s]*)?)',
    re.IGNORECASE,
)
_TIME_RANGE_RE = re.compile(
    r'(?:^|[。\n；;】\s\[（(])(?:00:)?(\d+(?:\.\d+)?)\s*[-–—至~]\s*(?:00:)?(\d+(?:\.\d+)?)\s*(?:sec|s(?![A-Za-z])|秒)',
    re.IGNORECASE,
)

_NO_BGM_RE = re.compile(r'(无背景音乐|无配乐|禁背景音乐|不要背景音乐|纯现场环境(?:拟)?音|no\s+bgm|no\s+background\s+music|diegetic\s+sound\s+only)', re.IGNORECASE)
_NO_SUBTITLE_RE = re.compile(r'(洁净无字|无字幕|无任何字幕|无文字|no\s+subtitles?|no\s+text|textless)', re.IGNORECASE)
_NO_DIALOGUE_RE = re.compile(r'(无对白|无台词|无旁白|no\s+dialogue|no\s+speech)', re.IGNORECASE)
_SINGLE_SHOT_RE = re.compile(r'(单镜到底|一镜到底|全程无硬切|无硬切|单镜连续|one[\s-]?take|single\s+continuous\s+shot|no\s+cuts)', re.IGNORECASE)
_RIGHT_HAND_RE = re.compile(r'(右手(?:始终)?(?:紧握|握|持|挥|甩|拿|扣紧)|right\s+hand\s+(?:holds?|grips?|swings?))', re.IGNORECASE)
_LEFT_HAND_RE = re.compile(r'(左手(?:始终)?(?:紧握|握|持|挥|甩|拿|扣紧)|left\s+hand\s+(?:holds?|grips?|swings?))', re.IGNORECASE)
_DIR_L_TO_R_RE = re.compile(r'(从左向?右|自左向?右|左→右|left\s+to\s+right|L->R)', re.IGNORECASE)
_DIR_R_TO_L_RE = re.compile(r'(从右向?左|自右向?左|右后斜射向?左前|右→左|right\s+to\s+left|R->L)', re.IGNORECASE)

_VARIABLE_ALIASES: dict[str, str] = {
    'prompt': 'prompt',
    'text': 'prompt',
    'model': 'model',
    'model_version': 'model',
    'submodel': 'submodel',
    'duration': 'duration',
    'aspect': 'aspect',
    'aspect_ratio': 'aspect',
    'refs': 'refs',
    'ref_count': 'refs',
    'references': 'refs',
    'has_initial_frame': 'has_initial_frame',
    'initial_frame': 'has_initial_frame',
    'has_end_frame': 'has_end_frame',
    'end_frame': 'has_end_frame',
    'is_video': 'is_video',
}

GENRE_SCORE_RUBRICS: dict[str, tuple[str, ...]] = {
    'action': ('tension', 'impact_physics', 'continuity', 'identity'),
    'commercial': ('selling_point_clarity', 'material_lighting', 'brand_consistency', 'pacing'),
    'drama': ('micro_expression', 'pacing', 'emotional_continuity', 'identity'),
    'image': ('composition', 'lighting_material', 'text_accuracy', 'identity_style'),
}


# ---------------------------------------------------------------------------
# Normalization & inspection helpers
# ---------------------------------------------------------------------------
def _normalize_variable_under_test(raw: Any) -> set[str]:
    if raw is None:
        return {'prompt'}
    if isinstance(raw, str):
        items = [x.strip() for x in raw.split(',') if x.strip()]
    elif isinstance(raw, (list, tuple, set)):
        items = [str(x).strip() for x in raw if str(x or '').strip()]
    else:
        items = []
    out = {_VARIABLE_ALIASES.get(x.lower(), x.lower()) for x in items}
    return out or {'prompt'}


def _normalize_refs(refs: Any) -> list[str]:
    if not isinstance(refs, (list, tuple)):
        return []
    out: list[str] = []
    for item in refs:
        if isinstance(item, dict):
            raw = str(item.get('path') or item.get('file') or item.get('id') or item.get('name') or '').strip()
        else:
            raw = str(item or '').strip()
        if raw:
            out.append(raw)
    return out


def _normalize_aspect(val: Any) -> str | None:
    s = str(val or '').strip().lower().replace('：', ':')
    return s or None


def _normalize_duration(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or str(val).strip() == '':
        return None
    try:
        f = float(val)
        return round(f, 3) if f > 0 else None
    except (TypeError, ValueError):
        return None


def _normalize_text_for_equiv(text: str) -> str:
    return re.sub(r'\s+', ' ', str(text or '').strip())


def _net_char_count(text: str) -> int:
    return len(re.sub(r'\s+', '', str(text or '')))


def _infer_rubric_category(genre: str | None, is_video: bool) -> str:
    if not is_video:
        return 'image'
    g = str(genre or '').strip().lower()
    if any(k in g for k in ('ad', 'commercial', 'product', 'ecommerce', 'tvc', '广告', '带货', '电商')):
        return 'commercial'
    if any(k in g for k in ('drama', 'dialogue', 'romance', 'wenxi', 'character', '文戏', '剧情', '情感', '对话')):
        return 'drama'
    if any(k in g for k in ('action', 'anime', 'wuxia', 'martial', 'combat', 'chase', '动作', '打斗', '追逐', '武侠')):
        return 'action'
    return 'action'


def _extract_slot_analysis(base_prompt: str, variant_prompt: str, ref_count: int | None) -> dict[str, Any]:
    base_slots = list(dict.fromkeys(_REF_SLOT_TOKEN_RE.findall(base_prompt)))
    var_slots = list(dict.fromkeys(_REF_SLOT_TOKEN_RE.findall(variant_prompt)))
    base_low = {s.lower(): s for s in base_slots}
    var_low = {s.lower(): s for s in var_slots}

    missing_slots = [orig for k, orig in base_low.items() if k not in var_low]
    added_slots = [orig for k, orig in var_low.items() if k not in base_low]

    base_en = sorted({int(m) for m in _EN_IMAGE_SLOT_RE.findall(base_prompt)})
    base_zh = sorted({int(m) for m in _ZH_IMAGE_SLOT_RE.findall(base_prompt)})
    var_en = sorted({int(m) for m in _EN_IMAGE_SLOT_RE.findall(variant_prompt)})
    var_zh = sorted({int(m) for m in _ZH_IMAGE_SLOT_RE.findall(variant_prompt)})

    mixed_styles_in_variant = bool(var_en and var_zh)
    slot_style_changed_vs_base = (
        (bool(base_en) and not base_zh and bool(var_zh))
        or (bool(base_zh) and not base_en and bool(var_en))
    )

    all_var_indices = sorted(set(var_en) | set(var_zh))
    max_slot_index = max(all_var_indices) if all_var_indices else 0
    exceeds_ref_count = bool(ref_count is not None and ref_count > 0 and max_slot_index > ref_count)

    return {
        'base_slots': base_slots,
        'variant_slots': var_slots,
        'missing_slots': missing_slots,
        'added_slots': added_slots,
        'en_image_indices': var_en,
        'zh_image_indices': var_zh,
        'mixed_slot_styles': mixed_styles_in_variant,
        'slot_style_changed_vs_base': slot_style_changed_vs_base,
        'max_slot_index': max_slot_index,
        'exceeds_ref_count': exceeds_ref_count,
    }


def _check_timeline_order(prompt: str, duration: float | None = None) -> dict[str, Any]:
    """Delegate timeline parsing & inversion checks to prompt_constraints.parse_timeline (single source of truth)."""
    import prompt_constraints
    tl = prompt_constraints.parse_timeline(str(prompt or ''), duration=duration)
    segments = [
        {'start_s': s['start_s'], 'end_s': s['end_s']}
        for s in (tl.get('all_ranges') or [])
    ]
    issues = [
        {'code': str(it.get('code') or ''), 'detail': str(it.get('detail') or '')}
        for it in (tl.get('issues') or [])
    ]
    return {
        'segments': segments,
        'has_inversion': any(i['code'] == 'timeline_inversion' for i in issues),
        'issues': issues,
    }


def _extract_key_elements(prompt: str, analysis: dict[str, Any]) -> dict[str, Any]:
    text = str(prompt or '')
    has_r = bool(_RIGHT_HAND_RE.search(text))
    has_l = bool(_LEFT_HAND_RE.search(text))
    handedness = 'both' if (has_r and has_l) else ('right' if has_r else ('left' if has_l else 'unspecified'))

    has_lr = bool(_DIR_L_TO_R_RE.search(text))
    has_rl = bool(_DIR_R_TO_L_RE.search(text))
    direction = 'both' if (has_lr and has_rl) else ('left_to_right' if has_lr else ('right_to_left' if has_rl else 'unspecified'))

    quotes = [a or b for a, b in _QUOTED_TEXT_RE.findall(text) if (a or b).strip()]
    mj_flags = list(dict.fromkeys(m.strip() for m in _MJ_FLAG_RE.findall(text)))

    return {
        'beat_count': int((analysis.get('metrics') or {}).get('beat_count') or 0),
        'chars_per_sec': (analysis.get('metrics') or {}).get('chars_per_sec'),
        'quoted_texts': quotes,
        'mj_flags': mj_flags,
        'single_shot': bool(_SINGLE_SHOT_RE.search(text)),
        'no_bgm': bool(_NO_BGM_RE.search(text)),
        'no_subtitle': bool(_NO_SUBTITLE_RE.search(text)),
        'no_dialogue': bool(_NO_DIALOGUE_RE.search(text)),
        'handedness': handedness,
        'direction': direction,
        'detected_topics': list(analysis.get('detected_topics') or []),
    }


def _inspect_run_media_safe(
    media_val: Any,
    *,
    prompt: str,
    expected_single_shot: bool,
    requested: bool,
) -> dict[str, Any]:
    if not requested:
        return {
            'status': 'not_checked',
            'reason': 'media_inspection_not_requested',
        }
    raw = str(media_val or '').strip()
    if not raw:
        return {
            'status': 'not_checked',
            'reason': 'no_media_path',
        }
    if raw.lower().startswith(('http://', 'https://', 'ftp://', 'data:', 'file://')):
        return {
            'status': 'not_checked',
            'reason': 'remote_url_not_inspected',
        }
    p = Path(os.path.expandvars(raw)).expanduser()
    if not p.is_file():
        return {
            'status': 'not_checked',
            'reason': 'media_file_missing',
        }
    try:
        import prompt_evidence
        ev = prompt_evidence.inspect_media_evidence(
            str(p),
            prompt=prompt,
            expected_single_shot=expected_single_shot,
        )
        return {
            'status': 'inspected',
            'capability_level': ev.get('capability_level', 'approximation'),
            'kind': ev.get('kind'),
            'media_name': ev.get('media_name'),
            'warnings': list(ev.get('warnings') or []),
            'human_review_required': True,
        }
    except Exception as exc:
        return {
            'status': 'not_checked',
            'reason': f'media_inspection_unavailable: {type(exc).__name__}',
        }


def _summarize_variant_runs(
    runs: Any,
    *,
    prompt: str,
    expected_single_shot: bool,
    inspect_media: bool,
) -> dict[str, Any]:
    run_list = [r for r in (runs or []) if isinstance(r, dict)]
    run_count = len(run_list)
    usable_known_count = 0
    usable_count = 0
    costs: list[float] = []
    dim_buckets: dict[str, list[float]] = {}
    per_run_score_avgs: list[float] = []
    seeds: list[str] = []
    media_evidence: list[dict[str, Any]] = []

    for idx, r in enumerate(run_list, 1):
        run_id = str(r.get('run_id') or f'run_{idx}')
        if isinstance(r.get('usable'), bool):
            usable_known_count += 1
            if r['usable']:
                usable_count += 1

        cost_val = r.get('cost')
        if isinstance(cost_val, (int, float)) and not isinstance(cost_val, bool) and cost_val >= 0:
            costs.append(float(cost_val))

        seed_val = r.get('seed')
        if seed_val is not None and str(seed_val).strip() != '':
            seeds.append(str(seed_val).strip())

        scores = r.get('manual_scores')
        if isinstance(scores, dict):
            run_vals: list[float] = []
            for k, v in scores.items():
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    fv = float(v)
                    dim_buckets.setdefault(str(k).strip(), []).append(fv)
                    run_vals.append(fv)
            if run_vals:
                per_run_score_avgs.append(sum(run_vals) / len(run_vals))

        run_inspect = inspect_media or bool(r.get('inspect_media'))
        ev = _inspect_run_media_safe(
            r.get('media'),
            prompt=prompt,
            expected_single_shot=expected_single_shot,
            requested=run_inspect,
        )
        ev['run_id'] = run_id
        media_evidence.append(ev)

    usable_rate = round(usable_count / usable_known_count, 4) if usable_known_count > 0 else None
    total_cost = round(sum(costs), 4) if costs else None
    cost_per_usable = round(total_cost / usable_count, 4) if (total_cost is not None and usable_count > 0) else None
    manual_score_means = {
        k: round(sum(vals) / len(vals), 3)
        for k, vals in sorted(dim_buckets.items())
        if vals
    }
    overall_score = round(sum(per_run_score_avgs) / len(per_run_score_avgs), 3) if per_run_score_avgs else None

    return {
        'run_count': run_count,
        'usable_known_count': usable_known_count,
        'usable_count': usable_count,
        'usable_rate': usable_rate,
        'total_cost': total_cost,
        'cost_per_usable_shot': cost_per_usable,
        'manual_score_means': manual_score_means,
        'overall_manual_score_mean': overall_score,
        'seeds': seeds,
        'seeds_list': list(seeds),
        'unique_seeds': sorted(set(seeds)),
        'media_evidence': media_evidence,
    }


# ---------------------------------------------------------------------------
# Public API: compare_variants
# ---------------------------------------------------------------------------
def compare_variants(
    payload: dict[str, Any],
    *,
    engine_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Compare >=2 prompt variants across text, constraints, comparability, and optional empirical runs."""
    if not isinstance(payload, dict):
        raise ValueError('compare_variants expects a structured dict payload.')

    raw_variants = payload.get('variants')
    if not isinstance(raw_variants, list) or len(raw_variants) < 2:
        raise ValueError('compare_variants requires a "variants" list with at least 2 variants.')

    import prompt_optimizer

    base_cfg_in = payload.get('baseline_config') if isinstance(payload.get('baseline_config'), dict) else {}
    top_genre = payload.get('genre') or base_cfg_in.get('genre')
    top_medium = payload.get('medium') or base_cfg_in.get('medium')
    allowed_vars = _normalize_variable_under_test(base_cfg_in.get('variable_under_test') or payload.get('variable_under_test'))
    keep_phrases = payload.get('keep_phrases') if isinstance(payload.get('keep_phrases'), list) else None
    inspect_media_global = bool(payload.get('inspect_media') or payload.get('analyze_media'))
    min_runs_per_variant = max(1, int(payload.get('min_runs_per_variant') or 2))

    base_model_raw = base_cfg_in.get('model') if 'model' in base_cfg_in else payload.get('model')
    base_submodel_raw = base_cfg_in.get('submodel') if 'submodel' in base_cfg_in else payload.get('submodel')
    base_is_video_raw = base_cfg_in.get('is_video') if 'is_video' in base_cfg_in else payload.get('is_video')
    base_ident = prompt_optimizer.resolve_model_identity(
        base_model_raw, base_submodel_raw, is_video=base_is_video_raw,
    )
    baseline_cfg = {
        'model': base_ident['model_version'],
        'model_family': base_ident['model_family'],
        'submodel': base_ident['submodel'],
        'medium': str(top_medium or '').strip() or None,
        'genre': str(top_genre or '').strip() or None,
        'duration': _normalize_duration(base_cfg_in.get('duration')),
        'aspect': _normalize_aspect(base_cfg_in.get('aspect')),
        'is_video': bool(base_ident['is_video']),
        'refs': _normalize_refs(base_cfg_in.get('refs')),
        'has_initial_frame': bool(base_cfg_in.get('has_initial_frame', False)),
        'has_end_frame': bool(base_cfg_in.get('has_end_frame', False)),
        'variable_under_test': sorted(allowed_vars),
    }

    explicit_base = payload.get('base_prompt') if payload.get('base_prompt') is not None else payload.get('original_prompt')
    if explicit_base is not None and str(explicit_base).strip():
        base_prompt = str(explicit_base).strip()
        base_prompt_source = 'explicit'
    else:
        first_v = raw_variants[0] if isinstance(raw_variants[0], dict) else {}
        base_prompt = str(first_v.get('prompt') or '').strip()
        base_prompt_source = 'first_variant'

    base_norm_equiv = _normalize_text_for_equiv(base_prompt)
    base_char_count = len(base_prompt)
    base_net_chars = _net_char_count(base_prompt)

    mismatch_reasons: list[dict[str, Any]] = []
    warnings: list[str] = []
    variant_reports: list[dict[str, Any]] = []
    norm_text_to_ids: dict[str, list[str]] = {}
    changed_config_fields_across_variants: set[str] = set()

    for idx, raw_v in enumerate(raw_variants, 1):
        if not isinstance(raw_v, dict):
            raise ValueError(f'Variant at index {idx - 1} must be a dict.')
        vid = str(raw_v.get('id') or f'variant_{idx}').strip()
        label = str(raw_v.get('label') or vid).strip()
        v_prompt = str(raw_v.get('prompt') or '').strip()

        # Resolve effective config for this variant
        v_model_in = raw_v['model'] if 'model' in raw_v else base_model_raw
        v_submodel_in = raw_v['submodel'] if 'submodel' in raw_v else base_submodel_raw
        v_is_video_in = raw_v['is_video'] if 'is_video' in raw_v else base_is_video_raw
        v_ident = prompt_optimizer.resolve_model_identity(v_model_in, v_submodel_in, is_video=v_is_video_in)

        v_duration = _normalize_duration(raw_v['duration']) if 'duration' in raw_v else baseline_cfg['duration']
        v_aspect = _normalize_aspect(raw_v['aspect']) if 'aspect' in raw_v else baseline_cfg['aspect']
        v_refs = _normalize_refs(raw_v['refs']) if 'refs' in raw_v else list(baseline_cfg['refs'])
        v_has_init = bool(raw_v['has_initial_frame']) if 'has_initial_frame' in raw_v else baseline_cfg['has_initial_frame']
        v_has_end = bool(raw_v['has_end_frame']) if 'has_end_frame' in raw_v else baseline_cfg['has_end_frame']
        v_medium = str(raw_v.get('medium') or baseline_cfg['medium'] or '').strip() or None
        v_genre = str(raw_v.get('genre') or baseline_cfg['genre'] or '').strip() or None

        eff_cfg = {
            'model': v_ident['model_version'],
            'model_family': v_ident['model_family'],
            'submodel': v_ident['submodel'],
            'medium': v_medium,
            'genre': v_genre,
            'duration': v_duration,
            'aspect': v_aspect,
            'is_video': bool(v_ident['is_video']),
            'refs': v_refs,
            'ref_count': len(v_refs),
            'has_initial_frame': v_has_init,
            'has_end_frame': v_has_end,
        }

        # Controlled-variable comparability checks against baseline_cfg
        # Compare explicit submodel inputs so switching model (e.g. seedance-2.5 -> seedance-2.6)
        # does not double-count auto-derived submodel aliases as a second undeclared variable.
        norm_base_sub_raw = str(base_submodel_raw or '').strip().lower() or None
        norm_var_sub_raw = str(v_submodel_in or '').strip().lower() or None
        field_checks = [
            ('model', str(baseline_cfg['model'] or '').lower(), str(eff_cfg['model'] or '').lower()),
            ('submodel', norm_base_sub_raw, norm_var_sub_raw),
            ('duration', baseline_cfg['duration'], eff_cfg['duration']),
            ('aspect', baseline_cfg['aspect'], eff_cfg['aspect']),
            ('is_video', baseline_cfg['is_video'], eff_cfg['is_video']),
            ('has_initial_frame', baseline_cfg['has_initial_frame'], eff_cfg['has_initial_frame']),
            ('has_end_frame', baseline_cfg['has_end_frame'], eff_cfg['has_end_frame']),
        ]
        for field_name, base_val, var_val in field_checks:
            if base_val != var_val:
                changed_config_fields_across_variants.add(field_name)
                if field_name not in allowed_vars:
                    mismatch_reasons.append({
                        'variant_id': vid,
                        'field': field_name,
                        'baseline': base_val,
                        'variant': var_val,
                        'detail': f'Variant "{vid}" changed "{field_name}" ({base_val!r} -> {var_val!r}) without declaring it in variable_under_test.',
                    })

        if len(v_refs) != len(baseline_cfg['refs']) or v_refs != baseline_cfg['refs']:
            changed_config_fields_across_variants.add('refs')
            if 'refs' not in allowed_vars:
                mismatch_reasons.append({
                    'variant_id': vid,
                    'field': 'refs',
                    'baseline_ref_count': len(baseline_cfg['refs']),
                    'variant_ref_count': len(v_refs),
                    'detail': f'Variant "{vid}" changed reference list/count ({len(baseline_cfg["refs"])} -> {len(v_refs)}) without declaring refs in variable_under_test.',
                })

        # Read-only analysis (strictly include_cases=False)
        analysis = prompt_optimizer.analyze_prompt(
            v_prompt,
            model=v_model_in,
            submodel=v_submodel_in,
            medium=v_medium,
            genre=v_genre,
            duration=v_duration,
            aspect=v_aspect,
            is_video=eff_cfg['is_video'],
            refs=v_refs,
            has_initial_frame=v_has_init,
            has_end_frame=v_has_end,
            engine_dir=engine_dir,
            include_cases=False,
        )
        constraints = prompt_optimizer.verify_semantic_constraints(
            base_prompt,
            v_prompt,
            refs=v_refs,
            is_video=eff_cfg['is_video'],
            model=v_model_in,
            medium=v_medium,
            duration=v_duration,
            aspect=v_aspect,
            keep_phrases=keep_phrases,
        )

        slot_diff = _extract_slot_analysis(base_prompt, v_prompt, len(v_refs) if ('refs' in raw_v or 'refs' in base_cfg_in) else None)
        timeline = _check_timeline_order(v_prompt, duration=v_duration)
        violations = list(constraints.get('violations') or [])
        seen_v_keys = {(str(v.get('code') or ''), str(v.get('detail') or '')) for v in violations}

        for tl_issue in timeline['issues']:
            if tl_issue['code'] == 'timeline_inversion':
                k = (tl_issue['code'], tl_issue['detail'])
                if k not in seen_v_keys:
                    seen_v_keys.add(k)
                    violations.append({
                        'code': 'timeline_inversion',
                        'detail': tl_issue['detail'],
                    })

        if slot_diff['exceeds_ref_count']:
            mismatch_reasons.append({
                'variant_id': vid,
                'field': 'ref_slot_count',
                'configured_ref_count': len(v_refs),
                'max_slot_index': slot_diff['max_slot_index'],
                'detail': f'Variant "{vid}" references @Image{slot_diff["max_slot_index"]} but only {len(v_refs)} refs are configured.',
            })

        v_norm = _normalize_text_for_equiv(v_prompt)
        norm_text_to_ids.setdefault(v_norm, []).append(vid)

        key_elements = _extract_key_elements(v_prompt, analysis)
        emp = _summarize_variant_runs(
            raw_v.get('runs'),
            prompt=v_prompt,
            expected_single_shot=key_elements['single_shot'],
            inspect_media=inspect_media_global or bool(raw_v.get('inspect_media')),
        )

        variant_reports.append({
            'id': vid,
            'label': label,
            'effective_config': eff_cfg,
            'text_metrics': {
                'char_count': len(v_prompt),
                'net_char_count': _net_char_count(v_prompt),
                'char_delta_vs_base': len(v_prompt) - base_char_count,
                'net_char_delta_vs_base': _net_char_count(v_prompt) - base_net_chars,
                'equivalent_to_base': bool(v_norm and v_norm == base_norm_equiv),
                'equivalent_to': [],  # populated after loop
            },
            'slot_diff': slot_diff,
            'timeline_check': timeline,
            'constraints': {
                'passed': len(violations) == 0,
                'violations': violations,
                'violation_codes': sorted({str(v.get('code') or '') for v in violations if v.get('code')}),
                'scope_note': constraints.get('scope_note'),
            },
            'analysis': {
                'model_version': analysis.get('model_version'),
                'model_family': analysis.get('model_family'),
                'generation_mode': analysis.get('generation_mode'),
                'risks': list(analysis.get('risks') or []),
                'risk_codes': [str(r.get('code') or '') for r in (analysis.get('risks') or [])],
                'strategies': list(analysis.get('strategies') or []),
                'warnings': list(analysis.get('warnings') or []),
            },
            'key_elements': key_elements,
            'empirical': emp,
            '_norm_text': v_norm,
        })

    # Detect multi-variable drift (changing >=2 distinct config variables simultaneously, or config + prompt without clean isolation)
    non_prompt_changes = {f for f in changed_config_fields_across_variants if f != 'prompt'}
    if len(non_prompt_changes) >= 2:
        mismatch_reasons.append({
            'variant_id': '*',
            'field': 'multi_variable_drift',
            'changed_fields': sorted(non_prompt_changes),
            'detail': f'Multiple configuration variables changed simultaneously ({", ".join(sorted(non_prompt_changes))}); cannot isolate causal effect.',
        })

    # Populate equivalent_to across variants (and base_prompt)
    for rep in variant_reports:
        eq_list: list[str] = []
        if rep['text_metrics']['equivalent_to_base']:
            eq_list.append('base_prompt')
        peers = [other_id for other_id in norm_text_to_ids.get(rep['_norm_text'], []) if other_id != rep['id']]
        eq_list.extend(peers)
        rep['text_metrics']['equivalent_to'] = eq_list
        rep.pop('_norm_text', None)

    for norm_txt, ids in norm_text_to_ids.items():
        if norm_txt and len(ids) >= 2:
            warnings.append(f'Variants {", ".join(ids)} are textually equivalent; A/B text difference is zero.')

    comparability = 'not_comparable_config_mismatch' if mismatch_reasons else 'comparable'

    # Paired seed coverage & empirical readiness (checks actual per-run seed counts, missing seeds, and duplicates)
    total_runs = sum(r['empirical']['run_count'] for r in variant_reports)
    seed_sets = [set(r['empirical']['unique_seeds']) for r in variant_reports]
    all_seeds = set().union(*seed_sets) if seed_sets else set()
    shared_seeds = set.intersection(*seed_sets) if (seed_sets and all(seed_sets)) else set()
    paired_seed_coverage = round(len(shared_seeds) / len(all_seeds), 4) if all_seeds else 0.0
    every_run_has_unique_seed = all(
        len(r['empirical'].get('seeds_list') or []) == r['empirical']['run_count']
        and len(r['empirical']['unique_seeds']) == r['empirical']['run_count']
        for r in variant_reports
        if r['empirical']['run_count'] > 0
    )
    seed_multisets = [sorted(r['empirical'].get('seeds_list') or []) for r in variant_reports if r['empirical']['run_count'] > 0]
    multisets_equal = bool(seed_multisets) and all(ms == seed_multisets[0] for ms in seed_multisets)
    paired_complete = bool(all_seeds) and len(shared_seeds) == len(all_seeds) and every_run_has_unique_seed and multisets_equal

    for r in variant_reports:
        r['empirical'].pop('seeds_list', None)

    pairing_summary = {
        'total_runs': total_runs,
        'runs_per_variant': {r['id']: r['empirical']['run_count'] for r in variant_reports},
        'shared_seeds': sorted(shared_seeds),
        'all_seeds': sorted(all_seeds),
        'paired_seed_coverage': paired_seed_coverage,
        'paired_complete': paired_complete,
    }

    rubric_category = _infer_rubric_category(baseline_cfg['genre'], baseline_cfg['is_video'])

    # Verdict computation with strict anti-overclaim guardrails
    blocking_reasons: list[str] = []
    empirical_ranking: list[dict[str, Any]] = []
    winner: str | None = None
    can_declare_winner = False
    tie_between: list[str] = []

    if total_runs == 0:
        verdict_scope = 'text_and_constraint_only'
        verdict_note = (
            '仅完成了文本、约束与风险对照，未实拍验证，不能判定成片质量胜负。'
        )
        if comparability != 'comparable':
            blocking_reasons.append('config_mismatch')
    elif comparability != 'comparable':
        verdict_scope = 'blocked_config_mismatch'
        blocking_reasons.append('config_mismatch')
        verdict_note = (
            '存在未声明的配置或参考图变量漂移，对照不可比，拒绝判定成片胜负。'
        )
    else:
        run_counts = [r['empirical']['run_count'] for r in variant_reports]
        if any(c == 0 for c in run_counts):
            blocking_reasons.append('missing_runs_on_some_variants')
        if len(set(run_counts)) > 1:
            blocking_reasons.append('unequal_sample_sizes')
        if any(c < min_runs_per_variant for c in run_counts):
            blocking_reasons.append(f'insufficient_runs_below_{min_runs_per_variant}')
        if any(r['empirical']['usable_known_count'] < r['empirical']['run_count'] for r in variant_reports):
            blocking_reasons.append('missing_human_usable_labels')
        if all_seeds and not pairing_summary['paired_complete']:
            blocking_reasons.append('incomplete_seed_pairing')
        elif not all_seeds and bool(payload.get('require_paired_seeds')):
            blocking_reasons.append('missing_paired_seeds')

        if blocking_reasons:
            verdict_scope = 'empirical_incomplete'
            verdict_note = (
                f'试拍数据不完整或未对齐（{", ".join(blocking_reasons)}），暂不能判定成片质量胜负。'
            )
        else:
            verdict_scope = 'empirical_paired_comparison'
            ranked_rows = []
            for r in variant_reports:
                emp = r['empirical']
                ranked_rows.append({
                    'variant_id': r['id'],
                    'label': r['label'],
                    'usable_rate': emp['usable_rate'],
                    'usable_count': emp['usable_count'],
                    'run_count': emp['run_count'],
                    'overall_manual_score_mean': emp['overall_manual_score_mean'],
                    'manual_score_means': emp['manual_score_means'],
                    'total_cost': emp['total_cost'],
                    'cost_per_usable_shot': emp['cost_per_usable_shot'],
                    'constraint_passed': r['constraints']['passed'],
                    'risk_count': len(r['analysis']['risks']),
                })

            def _rank_key(row: dict[str, Any]) -> tuple[float, float, float, int]:
                ur = float(row['usable_rate']) if row['usable_rate'] is not None else -1.0
                ms = float(row['overall_manual_score_mean']) if row['overall_manual_score_mean'] is not None else -1.0
                cpus = -float(row['cost_per_usable_shot']) if row['cost_per_usable_shot'] is not None else -1e9
                cp = 1 if row['constraint_passed'] else 0
                return (ur, ms, cpus, cp)

            ranked_rows.sort(key=_rank_key, reverse=True)
            for rank_idx, row in enumerate(ranked_rows, 1):
                row['rank'] = rank_idx
            empirical_ranking = ranked_rows

            top_key = _rank_key(ranked_rows[0])
            tied = [row['variant_id'] for row in ranked_rows if _rank_key(row) == top_key]
            if len(tied) > 1:
                tie_between = tied
                winner = None
                can_declare_winner = False
                verdict_note = (
                    f'配对试拍结果持平（{", ".join(tied)}），需人工复核成片细节后决策。'
                )
            else:
                winner = ranked_rows[0]['variant_id']
                can_declare_winner = True
                verdict_note = (
                    f'基于同配置配对试拍与人工评审统计，当前领先变体为 "{winner}"（仍需人工最终复核；未自动写入成功案例库）。'
                )

    return {
        'experiment_id': payload.get('experiment_id'),
        'title': payload.get('title'),
        'genre': baseline_cfg['genre'],
        'medium': baseline_cfg['medium'],
        'rubric_category': rubric_category,
        'recommended_score_dimensions': list(GENRE_SCORE_RUBRICS.get(rubric_category, ())),
        'base_prompt_source': base_prompt_source,
        'baseline_config': baseline_cfg,
        'comparability': comparability,
        'mismatch_reasons': mismatch_reasons,
        'pairing_summary': pairing_summary,
        'variants': variant_reports,
        'verdict': {
            'verdict_scope': verdict_scope,
            'winner': winner,
            'can_declare_quality_winner': can_declare_winner,
            'tie_between': tie_between,
            'blocking_reasons': blocking_reasons,
            'empirical_ranking': empirical_ranking,
            'human_review_required': True,
            'auto_generation_triggered': False,
            'auto_recorded_to_case_library': False,
            'note': verdict_note,
        },
        'warnings': warnings,
    }
