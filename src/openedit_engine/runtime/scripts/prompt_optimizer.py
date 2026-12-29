#!/usr/bin/env python3
"""AIGC prompt optimization, semantic constraint verification, feedback revision, and local case library.

Three-layer design (creative intent -> model adaptation -> generation feedback):
- Pure local analysis & safe rewrites (no network, no paid retries, no silent payload overwrite).
- Exact model-version awareness across T2I/I2I/T2V/I2V/R2V aligned with prompt_craft without circular imports.
- Boundary-preserving timeline validation & merging, zero sample-specific hardcoding, surgical edits,
  and reverse semantic constraint verification via prompt_constraints.
- Lazy delegation to prompt_feedback (local SQLite case library) and prompt_direction (director brief).
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
from typing import Any

import knowledge_router
import prompt_constraints
import prompt_guard

# Re-export verification & key constraint patterns for backward compatibility
verify_semantic_constraints = prompt_constraints.verify_semantic_constraints
_COUNT_LOCK_RE = prompt_constraints._COUNT_LOCK_RE
_QUOTED_TEXT_RE = prompt_constraints._QUOTED_TEXT_RE
_MJ_FLAG_RE = prompt_constraints._MJ_FLAG_RE
_SINGLE_SHOT_RE = prompt_constraints._SINGLE_SHOT_RE
_HARD_CUT_WORD_RE = prompt_constraints._HARD_CUT_WORD_RE

# ---------------------------------------------------------------------------
# Single-source-of-truth explainable heuristics (NOT platform hard limits)
# ---------------------------------------------------------------------------
OPTIMIZATION_THRESHOLDS = {
    'short_clip_sec': 6.0,
    'short_clip_max_beats': 3,
    'medium_clip_sec': 10.0,
    'medium_clip_max_beats': 5,
    'short_clip_chars_per_sec_warn': 95.0,
    'r2v_static_clause_warn_chars': 95,
    'r2v_total_warn_chars': 520,
    'i2v_static_clause_warn_chars': 90,
    'image_buzzword_warn_count': 2,
    'max_prompt_chars': 16000,
    'max_review_bytes': 256 * 1024,
}

VIDEO_MODEL_FAMILIES = frozenset({
    'veo', 'omni', 'seedance', 'sora', 'kling', 'wan', 'runway', 'hailuo', 'happywan',
    'vidu', 'luma', 'pixverse', 'omnihuman',
})
IMAGE_MODEL_FAMILIES = frozenset({
    'flux', 'midjourney', 'gpt_image', 'seedream', 'nano3', 'qwen_image',
})

# Exact model-version & family profiles aligned with prompt_craft.MODEL_ALIASES / MODEL_PROFILES
MODEL_VERSION_PROFILES: dict[str, dict[str, Any]] = {
    'seedance': {
        'family': 'seedance',
        'kind': 'video',
        'prefer_continuous_motion': True,
        'max_safe_beats_5s': 2,
        'ref_tag_style': '@ImageN',
        'notes': 'All-modal reference family (@Image/@Video/@Audio); keep concise ref roles and continuous motion arcs.',
    },
    'seedance-2.6': {
        'family': 'seedance',
        'kind': 'video',
        'prefer_continuous_motion': True,
        'max_safe_beats_5s': 2,
        'ref_tag_style': '@ImageN',
        'notes': 'Keep 5s action clips to 2 continuous motion arcs; avoid multi-frame stall directives and long static ref restatements.',
    },
    'seedance-2.5': {
        'family': 'seedance',
        'kind': 'video',
        'prefer_continuous_motion': True,
        'max_safe_beats_5s': 2,
        'ref_tag_style': '@ImageN',
        'notes': 'Keep single camera trajectory and concise ref responsibilities; avoid repeating dialogue outside quotes.',
    },
    'omni': {
        'family': 'omni',
        'kind': 'video',
        'prefer_continuous_motion': True,
        'max_safe_beats_5s': 2,
        'ref_tag_style': '@Name / ref',
        'notes': 'All-positive phrasing without NEG blocks; explicitly lock single continuous shot and clean audio.',
    },
    'omni-1.2-flash': {
        'family': 'omni',
        'kind': 'video',
        'prefer_continuous_motion': True,
        'max_safe_beats_5s': 2,
        'ref_tag_style': '@Name / ref',
        'notes': 'Fast all-positive omni profile; keep motion direct, lock no-cuts and audio explicitly.',
    },
    'veo': {
        'family': 'veo',
        'kind': 'video',
        'prefer_continuous_motion': True,
        'max_safe_beats_5s': 2,
        'ref_tag_style': 'Ingredients',
        'notes': 'Concise physical verbs and clear sound cues; avoid over-packing sub-second choreography.',
    },
    'kling': {
        'family': 'kling',
        'kind': 'video',
        'prefer_continuous_motion': True,
        'max_safe_beats_5s': 3,
        'ref_tag_style': '@ElementN',
        'notes': 'Keep one dominant motion and camera axis; avoid restating static I2V appearance.',
    },
    'kling-v4-5': {
        'family': 'kling',
        'kind': 'video',
        'prefer_continuous_motion': True,
        'max_safe_beats_5s': 3,
        'ref_tag_style': '@ElementN',
        'notes': 'Strong anime/performance continuity; keep subject/prop continuity explicit without conflicting camera moves.',
    },
    'kling-v4': {
        'family': 'kling',
        'kind': 'video',
        'prefer_continuous_motion': True,
        'max_safe_beats_5s': 3,
        'ref_tag_style': '@ElementN',
        'notes': 'High audiovisual fidelity; keep single clear motion arc and lighting continuity.',
    },
    'kling-o3': {
        'family': 'kling',
        'kind': 'video',
        'prefer_continuous_motion': True,
        'max_safe_beats_5s': 2,
        'ref_tag_style': '@ElementN',
        'notes': '2000-char prompt budget; concise shot beats and explicit subject anchoring.',
    },
    'kling-motion': {
        'family': 'kling',
        'kind': 'video',
        'prefer_continuous_motion': True,
        'max_safe_beats_5s': 2,
        'ref_tag_style': '@ElementN',
        'notes': 'Motion control profile (2000-char budget); align framing with driving video.',
    },
    'wan': {
        'family': 'wan',
        'kind': 'video',
        'prefer_continuous_motion': True,
        'max_safe_beats_5s': 2,
        'ref_tag_style': 'ref_image',
        'notes': 'Use simple direct motion verbs and natural secondary motion; avoid repeating static I2V visual details.',
    },
    'happywan': {
        'family': 'happywan',
        'kind': 'video',
        'prefer_continuous_motion': True,
        'max_safe_beats_5s': 3,
        'ref_tag_style': '@图N',
        'notes': 'Long-horizon audiovisual sync; keep inline tail constraints consistent with reference tags.',
    },
    'runway': {
        'family': 'runway',
        'kind': 'video',
        'prefer_continuous_motion': True,
        'max_safe_beats_5s': 2,
        'ref_tag_style': 'ref',
        'notes': 'All-positive physical motion and lighting phrasing without negative prompt blocks.',
    },
    'hailuo': {
        'family': 'hailuo',
        'kind': 'video',
        'prefer_continuous_motion': True,
        'max_safe_beats_5s': 2,
        'ref_tag_style': 'ref',
        'notes': 'Micro-expression and three-part cinematic structure; declare non-diegetic music cleanly.',
    },
    'vidu': {
        'family': 'vidu',
        'kind': 'video',
        'prefer_continuous_motion': True,
        'max_safe_beats_5s': 2,
        'ref_tag_style': '@Subject',
        'notes': 'Strong subject consistency; keep spatial facing clear across multi-subject beats.',
    },
    'luma': {
        'family': 'luma',
        'kind': 'video',
        'prefer_continuous_motion': True,
        'max_safe_beats_5s': 2,
        'ref_tag_style': 'keyframes',
        'notes': 'Natural physical state and lighting description without negative prompt clutter.',
    },
    'pixverse': {
        'family': 'pixverse',
        'kind': 'video',
        'prefer_continuous_motion': True,
        'max_safe_beats_5s': 3,
        'ref_tag_style': 'ref',
        'notes': 'Rhythm-aware camera motion; keep transitions clean without edge artifacts.',
    },
    'omnihuman': {
        'family': 'omnihuman',
        'kind': 'video',
        'prefer_continuous_motion': True,
        'max_safe_beats_5s': 2,
        'ref_tag_style': 'avatar',
        'notes': 'Audio-driven performance direction; keep natural breathing and micro-expression cues.',
    },
    'sora': {
        'family': 'sora',
        'kind': 'video',
        'prefer_continuous_motion': True,
        'max_safe_beats_5s': 2,
        'ref_tag_style': 'ref',
        'notes': 'Legacy discontinued baseline kept for compatibility only.',
    },
    'midjourney': {
        'family': 'midjourney',
        'kind': 'image',
        'preserve_flags': True,
        'notes': 'Keep native flags (--ar/--raw/--sref/--oref/--v/--niji) intact; trim generic quality buzzwords.',
    },
    'nano3': {
        'family': 'nano3',
        'kind': 'image',
        'preserve_flags': False,
        'notes': 'For I2I local edits, state exact target region change and explicitly lock all untouched areas.',
    },
    'flux': {
        'family': 'flux',
        'kind': 'image',
        'preserve_flags': False,
        'notes': 'Clear visual hierarchy, concrete lighting/material terms, exact quoted in-frame typography.',
    },
    'seedream': {
        'family': 'seedream',
        'kind': 'image',
        'preserve_flags': False,
        'notes': 'Concise composition + exact quoted text + clean material separation.',
    },
    'qwen_image': {
        'family': 'qwen_image',
        'kind': 'image',
        'preserve_flags': False,
        'notes': 'Strong Chinese/English typography; keep quoted text exact and avoid buzzword clutter.',
    },
    'gpt_image': {
        'family': 'gpt_image',
        'kind': 'image',
        'preserve_flags': False,
        'notes': 'Structured composition with clear foreground/background separation and exact quoted copy.',
    },
}

_NEUTRAL_VIDEO_PROFILE = {
    'family': 'unknown',
    'kind': 'video',
    'prefer_continuous_motion': True,
    'max_safe_beats_5s': 2,
    'ref_tag_style': 'ref',
    'notes': 'Neutral video strategy: concise direct motion verbs, single camera track, minimal static restatement when references exist.',
}
_NEUTRAL_IMAGE_PROFILE = {
    'family': 'unknown',
    'kind': 'image',
    'preserve_flags': False,
    'notes': 'Neutral image strategy: clear subject hierarchy, concrete lighting/materials, preserve exact text and local-edit boundaries.',
}

# ---------------------------------------------------------------------------
# Generic domain-agnostic regex patterns (zero sample-specific words)
# ---------------------------------------------------------------------------
_STOP_MOTION_OR_INTENTIONAL_PAUSE_RE = re.compile(
    r'(定格动画|黏土定格|粘土动画|偶动画|stop[\s-]?motion|claymation|'
    r'刻意停顿|故意停顿|明确节奏|呼吸停顿|留白停顿|静止画面|慢动作|升格|'
    r'slow[\s-]?motion|bullet\s*time|freeze[\s-]?frame\s+effect|deliberate\s+pause|intentional\s+pause)',
    re.IGNORECASE,
)
_EXPLICIT_RHYTHM_RE = re.compile(
    r'(明确节奏|精准卡点|音乐踩点|节拍卡点|刻意快剪|beat[\s-]?synced|montage\s+rhythm|deliberate\s+pacing)',
    re.IGNORECASE,
)
_FX_IMPACT_FRAME_RE = re.compile(
    r'(冲击帧|闪白帧|特效帧|反色帧|剪影帧|高反差[^\n，。]{0,6}帧|黑白[^\n，。]{0,6}帧|'
    r'impact\s+frames?|flash\s+frames?|accent\s+frames?)',
    re.IGNORECASE,
)
_MICRO_FREEZE_RE = re.compile(
    r'(?:定格(?:微停)?|微停|咬住|停顿|暂停|僵停|微颤|静止)(?:约)?(?:一|两|二|三|1|2|3|1[-–]2|2[-–]3)\s*(?:帧|frame|frames)|'
    r'(?:hold|freeze|pause)\s*(?:for\s*)?(?:1|2|3|1[-–]2|2[-–]3)\s*frames?',
    re.IGNORECASE,
)
_CAMERA_CONFLICT_PAIRS = (
    (re.compile(r'(固定机位|静止机位|static\s+hold|locked[\s-]?off)', re.IGNORECASE),
     re.compile(r'(高速跟拍|疯狂甩摇|疾速推进|大幅环绕|whip\s+pan|fpv\s+flythrough|快速弧移)', re.IGNORECASE)),
    (re.compile(r'(匀速平稳|匀速平滑|完全平稳|smooth\s+steady\s+glide)', re.IGNORECASE),
     re.compile(r'(猛烈震镜|剧烈手持|过冲回拉|滞后急追|violently\s+shaky)', re.IGNORECASE)),
)
_STATIC_APPEARANCE_SECTION_RE = re.compile(
    r'(【(?:参考图主责|光色与材质分层|材质与光影|外观设定)[^】]*】[^【]{80,})',
)
_STATIC_DESC_CUES_RE = re.compile(
    r'(五官|发型|服饰|服装|衣着|鞋履|配饰|外貌|面料|材质|反光|高光|哑光|色块|纹理|剪裁|轮廓|质感|涂装|花纹|'
    r'outfit|costume|garment|hairstyle|fabric|texture|specular|appearance|material)',
    re.IGNORECASE,
)
_CAUSAL_SPATIAL_CUES_RE = re.compile(
    r'(冲刺|狂奔|急刹|蹬地|转髋|拧腰|挥|迎击|格挡|格开|碰撞|撞击|反震|反作用|滑退|失衡|缓冲|惯性|滞后|飞溅|炸开|'
    r'右后|左前|从左向右|从右向左|不越轴|跟拍|弧移|低位|重心|屈膝|受力|推进|切入|追击|'
    r'sprint|skid|recoil|impact|inertia|follow-?through|tracking|orbit|left\s+to\s+right|right\s+to\s+left)',
    re.IGNORECASE,
)
_IMAGE_BUZZWORD_RE = re.compile(
    r'(超高清|8K|4K\s*超清|电影大片质感|顶级画质|极致细节|大师级杰作|史诗级大片|'
    r'masterpiece|best\s+quality|ultra[\s-]?detailed|8k\s+uhd|photorealistic\s+masterpiece)',
    re.IGNORECASE,
)
_LOCAL_EDIT_INTENT_RE = re.compile(r'(仅将|只将|只把|仅把|局部修改|局部替换|移除|去掉|替换为|改为|only\s+change|replace\s+only|remove\s+the)', re.IGNORECASE)
_LOCAL_EDIT_LOCK_RE = re.compile(r'(其余.*不变|其余.*一致|其他区域.*不变|保持.*不变|keep\s+everything\s+else|leave\s+the\s+rest\s+unchanged)', re.IGNORECASE)
_URL_OR_PATH_RE = re.compile(r'(?:https?://\S+|[A-Za-z]:\\[^\s"\']+|/(?:Users|home|var|opt|tmp|etc)/\S+)', re.IGNORECASE)
_SECRET_TOKEN_RE = re.compile(r'(?:sig=|token=|api[_-]?key=|bearer\s+)[A-Za-z0-9._~:/?#\[\]@!$&\'()*+,;=-]+', re.IGNORECASE)


# ---------------------------------------------------------------------------
# Model & mode normalization (aligned with prompt_craft without circular import)
# ---------------------------------------------------------------------------
def resolve_model_identity(
    model: str | None = None,
    submodel: str | None = None,
    *,
    is_video: bool | None = None,
) -> dict[str, Any]:
    """Normalize model family while preserving exact raw provider/version ID and never guessing versions."""
    raw = str(model or '').strip()
    low = raw.lower()
    sub = str(submodel or '').strip().lower() or None

    tail = low.split('/')[-1] if '/' in low else low
    family = 'unknown'
    profile_key: str | None = None

    # Exact alias alignment (check kling before omni so kling-v3-omni stays kling!)
    if 'seedance' in low:
        family = 'seedance'
        if re.search(r'(?:^|[-_/])2[._]?6(?:\b|[-_])|seedance[_-]?26', low) or sub == 'seedance_26':
            profile_key = 'seedance-2.6'
            sub = sub or 'seedance_26'
        elif re.search(r'(?:^|[-_/])2[._]?5(?:\b|[-_])|seedance[_-]?25', low) or sub == 'seedance_25':
            profile_key = 'seedance-2.5'
            sub = sub or 'seedance_25'
        else:
            profile_key = 'seedance'
    elif 'kling' in low:
        family = 'kling'
        if 'motion' in low or sub == 'kling_motion':
            profile_key = 'kling-motion'
            sub = sub or 'kling_motion'
        elif 'o3' in low or 'v3-omni' in low or 'v3_omni' in low or sub == 'kling_o3':
            profile_key = 'kling-o3'
            sub = sub or 'kling_o3'
        elif re.search(r'(?:v?4[-._]5|45\b)', low) or sub == 'kling_45':
            profile_key = 'kling-v4-5'
            sub = sub or 'kling_45'
        elif re.search(r'(?:v?4(?:\.0)?\b)', low) or sub == 'kling_40':
            profile_key = 'kling-v4'
            sub = sub or 'kling_40'
        else:
            profile_key = 'kling'
    elif 'omnihuman' in low:
        family = 'omnihuman'
        profile_key = 'omnihuman'
    elif 'omni' in low:
        family = 'omni'
        if 'flash' in low:
            profile_key = 'omni-1.2-flash'
        else:
            profile_key = 'omni'
    elif 'veo' in low:
        family = 'veo'
        profile_key = 'veo'
    elif 'happywan' in low:
        family = 'happywan'
        profile_key = 'happywan'
        if 'prime' in low:
            sub = sub or 'happywan_prime'
    elif re.search(r'(?:^|[-_/])wan(?:\b|[-_0-9])', low):
        family = 'wan'
        profile_key = 'wan'
    elif 'runway' in low:
        family = 'runway'
        profile_key = 'runway'
    elif 'hailuo' in low:
        family = 'hailuo'
        profile_key = 'hailuo'
    elif 'vidu' in low:
        family = 'vidu'
        profile_key = 'vidu'
    elif 'luma' in low:
        family = 'luma'
        profile_key = 'luma'
    elif 'pixverse' in low:
        family = 'pixverse'
        profile_key = 'pixverse'
    elif 'sora' in low:
        family = 'sora'
        profile_key = 'sora'
    elif tail in ('mj', 'midjourney') or tail.startswith('niji') or 'midjourney' in low:
        family = 'midjourney'
        profile_key = 'midjourney'
        if tail.startswith('niji'):
            sub = sub or tail
    elif 'nano3' in low or 'nano-3' in low or 'nano_3' in low or 'nano2' in low or 'nano-banana' in low:
        family = 'nano3'
        profile_key = 'nano3'
    elif 'seedream' in low:
        family = 'seedream'
        profile_key = 'seedream'
    elif 'qwen' in low and 'image' in low:
        family = 'qwen_image'
        profile_key = 'qwen_image'
    elif 'gpt' in low and 'image' in low:
        family = 'gpt_image'
        profile_key = 'gpt_image'
    elif 'flux' in low:
        family = 'flux'
        profile_key = 'flux'
    elif tail in VIDEO_MODEL_FAMILIES:
        family = tail
        profile_key = tail if tail in MODEL_VERSION_PROFILES else None
    elif tail in IMAGE_MODEL_FAMILIES:
        family = tail
        profile_key = tail if tail in MODEL_VERSION_PROFILES else None

    if is_video is None:
        if family in IMAGE_MODEL_FAMILIES:
            resolved_video = False
        elif family in VIDEO_MODEL_FAMILIES:
            resolved_video = True
        else:
            resolved_video = False
    else:
        resolved_video = bool(is_video)

    if profile_key and profile_key in MODEL_VERSION_PROFILES:
        prof = dict(MODEL_VERSION_PROFILES[profile_key])
    else:
        prof = dict(_NEUTRAL_VIDEO_PROFILE if resolved_video else _NEUTRAL_IMAGE_PROFILE)

    return {
        'raw_model': raw or None,
        'model_version': raw or (profile_key or family),
        'model_family': family,
        'submodel': sub,
        'is_video': resolved_video,
        'profile_key': profile_key or 'neutral',
        'profile': prof,
    }


def detect_generation_mode(
    *,
    is_video: bool,
    refs: list[Any] | None = None,
    has_initial_frame: bool = False,
    has_end_frame: bool = False,
) -> str:
    ref_count = len([r for r in (refs or []) if (isinstance(r, dict) and (r.get('path') or r.get('file'))) or str(r or '').strip()])
    if is_video:
        if has_initial_frame or has_end_frame:
            return 'i2v'
        if ref_count > 0:
            return 'r2v'
        return 't2v'
    return 'i2i' if ref_count > 0 else 't2i'


def _strip_quoted_dialogue(text: str) -> str:
    return prompt_constraints.strip_quoted_dialogue(text)


def _extract_slot_hints(prompt: str) -> dict[int, str]:
    """Extract concise declared responsibility text per @ImageN / @图片N slot."""
    out: dict[int, str] = {}
    pat = re.compile(r'(?<![A-Za-z0-9_])(?:@Image|@图片)(\d+)(?!\d)\s*([^；;。\n【]{4,220})', re.IGNORECASE)
    for m in pat.finditer(str(prompt or '')):
        idx = int(m.group(1))
        if idx not in out:
            out[idx] = m.group(2).strip(' ：:，,')
    return out


def _find_actionable_micro_freezes(unquoted_text: str) -> list[re.Match[str]]:
    """Find frame-level stall/micro-freeze matches while protecting FX impact frames."""
    hits: list[re.Match[str]] = []
    for m in _MICRO_FREEZE_RE.finditer(unquoted_text):
        ctx = unquoted_text[max(0, m.start() - 18):min(len(unquoted_text), m.end() + 18)]
        if _FX_IMPACT_FRAME_RE.search(ctx):
            continue
        hits.append(m)
    return hits


# ---------------------------------------------------------------------------
# Shared lightweight analysis (zero file/DB/media/network I/O when include_cases=False)
# ---------------------------------------------------------------------------
def analyze_prompt(
    prompt: str,
    *,
    model: str | None = None,
    submodel: str | None = None,
    medium: str | None = None,
    genre: str | None = None,
    duration: float | None = None,
    aspect: str | None = None,
    is_video: bool | None = None,
    refs: list[Any] | None = None,
    has_initial_frame: bool = False,
    has_end_frame: bool = False,
    engine_dir: str | Path | None = None,
    include_cases: bool = True,
) -> dict[str, Any]:
    """Analyze a prompt for model-executability risks without performing media I/O."""
    text = str(prompt or '').strip()
    ident = resolve_model_identity(model, submodel, is_video=is_video)
    video_mode = ident['is_video']
    mode = detect_generation_mode(
        is_video=video_mode,
        refs=refs,
        has_initial_frame=has_initial_frame,
        has_end_frame=has_end_frame,
    )
    risks: list[dict[str, Any]] = []
    strategies: list[str] = []
    warnings: list[str] = []

    if not text:
        return {
            'model_version': ident['model_version'],
            'model_family': ident['model_family'],
            'generation_mode': mode,
            'is_video': video_mode,
            'model_version_profile': ident['profile'],
            'detected_topics': [],
            'metrics': {'char_count': 0, 'beat_count': 0, 'ref_count': len(refs or [])},
            'timeline': {'segments': [], 'points': [], 'issues': []},
            'risks': [],
            'strategies': [],
            'warnings': [],
            'matched_cases': [],
        }

    unquoted = _strip_quoted_dialogue(text)
    dur_val = float(duration) if duration is not None and float(duration) > 0 else None
    timeline = prompt_constraints.parse_timeline(text, duration=dur_val)
    beat_count = len(timeline['segments'])
    ref_list = list(refs or [])
    ref_count = len(ref_list)
    chars_per_sec = round(len(text) / dur_val, 1) if dur_val else None

    topics, _, _ = knowledge_router._detect_content_topics(unquoted)
    is_action_heavy = ('action_kinetics' in topics) or bool(knowledge_router._ACTION_EVENT_RE.search(unquoted))
    is_stop_motion_or_intentional = bool(_STOP_MOTION_OR_INTENTIONAL_PAUSE_RE.search(unquoted))
    is_explicit_rhythm = bool(_EXPLICIT_RHYTHM_RE.search(unquoted))

    def _add_risk(code: str, severity: str, message: str, strategy: str, *, basis: str = 'heuristic') -> None:
        risks.append({
            'code': code,
            'severity': severity,
            'basis': basis,
            'message': message,
            'strategy': strategy,
        })
        strategies.append(strategy)
        warnings.append(f'Prompt optimization ({code}): {message}')

    if video_mode:
        # 0. Deterministic timeline checks (inversion / overlap / out-of-bounds)
        for tl_issue in timeline['issues']:
            code = tl_issue['code']
            _add_risk(
                code,
                'high',
                f"时间轴校验异常：{tl_issue['detail']}",
                '修正冲突的时间段或时间锚点，确保各分段与内部锚点严格单调且处于设定时长范围内。',
                basis='deterministic',
            )

        # 1. Heuristic short-duration beat density & static-heavy copy density
        static_cue_hits = len(_STATIC_DESC_CUES_RE.findall(unquoted))
        causal_spatial_hits = len(_CAUSAL_SPATIAL_CUES_RE.findall(unquoted))
        if dur_val is not None:
            if dur_val <= OPTIMIZATION_THRESHOLDS['short_clip_sec']:
                max_beats = int(ident['profile'].get('max_safe_beats_5s') or OPTIMIZATION_THRESHOLDS['short_clip_max_beats'])
                if not is_explicit_rhythm and (beat_count >= max_beats + 2 or (beat_count >= max_beats + 1 and is_action_heavy)):
                    _add_risk(
                        'short_duration_beat_overload',
                        'high',
                        f'启发式提示：{dur_val:g}s 短镜切分了 {beat_count} 个分段节拍，动作事件密度偏高，可能增加动作衔接压缩或连贯性下降风险。',
                        f'建议按既有分段边界将 {dur_val:g}s 内相近拍归并为 2 个连续主动作弧，保留核心因果与时间顺序。',
                        basis='heuristic',
                    )
                elif (
                    chars_per_sec is not None
                    and chars_per_sec > OPTIMIZATION_THRESHOLDS['short_clip_chars_per_sec_warn']
                    and is_action_heavy
                    and static_cue_hits >= 8
                    and static_cue_hits > causal_spatial_hits
                ):
                    _add_risk(
                        'short_duration_copy_density',
                        'low',
                        f'启发式提示：{dur_val:g}s 动作镜静态修饰占比较高（{len(text)} 字，约 {chars_per_sec} 字/秒），可酌情精简重复静态描写以突出主动作因果。',
                        '仅精简重复静态修饰，不机械删减有效动作、空间轴线与物理因果信息。',
                        basis='heuristic',
                    )
            elif dur_val <= OPTIMIZATION_THRESHOLDS['medium_clip_sec'] and not is_explicit_rhythm and beat_count > OPTIMIZATION_THRESHOLDS['medium_clip_max_beats']:
                _add_risk(
                    'short_duration_beat_overload',
                    'medium',
                    f'启发式提示：{dur_val:g}s 镜头切分了 {beat_count} 个时间段，节拍偏碎，可能压缩每段有效运动空间。',
                    '可按既有边界合并相邻过渡拍，为主要运动留足连贯演进时间。',
                    basis='heuristic',
                )

        # 2. Micro-freeze / frame-count stall risk (protects stop-motion, slow-mo, deliberate pause, dialogue, FX impact frames)
        micro_hits = _find_actionable_micro_freezes(unquoted)
        if micro_hits and not is_stop_motion_or_intentional:
            _add_risk(
                'micro_freeze_stall_risk',
                'high',
                f'启发式风险提示：检测到 {len(micro_hits)} 处逐帧微停/定格表述，部分视频生成模型对极短帧级停顿指令控制不稳定，可能放大为非预期停滞。',
                '若非刻意停顿或特效帧，建议将逐帧停顿表述改为连续运动中的“瞬时受阻→骤然释放”速度反差。',
                basis='heuristic',
            )

        # 3. Reference-driven static appearance over-description (heuristic)
        if mode in ('r2v', 'i2v'):
            static_blocks = _STATIC_APPEARANCE_SECTION_RE.findall(text)
            if (static_blocks and sum(len(b) for b in static_blocks) >= OPTIMIZATION_THRESHOLDS['r2v_static_clause_warn_chars'] * 2) or (
                len(text) >= OPTIMIZATION_THRESHOLDS['r2v_total_warn_chars'] and static_cue_hits >= 10
            ):
                _add_risk(
                    'reference_static_overdescription',
                    'medium',
                    f'启发式提示：{mode.upper()} 模式已附参考图（{ref_count} 张），正文静态外貌与材质篇幅较长，可能与动态因果描述竞争注意力权重。',
                    '保留参考槽职责、身份/道具防漂移锚点与空间轴线，适度压缩已由参考图承载的静态复述。',
                    basis='heuristic',
                )

        # 4. Single-shot vs cut / conflicting camera directives
        if _SINGLE_SHOT_RE.search(unquoted) and _HARD_CUT_WORD_RE.search(unquoted):
            _add_risk(
                'single_shot_cut_contradiction',
                'high',
                '提示词同时要求单镜到底/无硬切，又包含“切至/硬切”类切镜措辞，存在中途跳切风险。',
                '删除单镜内的切镜动词，改为连续视点移动或景别渐进过渡。',
                basis='deterministic',
            )
        for p_a, p_b in _CAMERA_CONFLICT_PAIRS:
            if p_a.search(unquoted) and p_b.search(unquoted):
                _add_risk(
                    'conflicting_camera_directives',
                    'medium',
                    '同一镜头内并存互斥运镜要求（如固定/匀速平稳与高速甩摇/剧烈过冲并存）。',
                    '收束为单一主导视点运动策略。',
                    basis='heuristic',
                )
                break
    else:
        # Image (T2I / I2I) checks — never apply video-only rules
        buzz = _IMAGE_BUZZWORD_RE.findall(unquoted)
        if len(buzz) >= OPTIMIZATION_THRESHOLDS['image_buzzword_warn_count']:
            _add_risk(
                'image_buzzword_clutter',
                'low',
                f'启发式提示：生图提示词包含 {len(buzz)} 处泛化画质口号（如 8K/超高清/大片质感），对画面结构信息贡献有限。',
                '删除无效画质口号，保留主体构图、具体光线材质与画内精确文字。',
                basis='heuristic',
            )
        if mode == 'i2i' and _LOCAL_EDIT_INTENT_RE.search(unquoted) and not _LOCAL_EDIT_LOCK_RE.search(unquoted):
            _add_risk(
                'i2i_local_edit_scope_unlocked',
                'medium',
                'I2I 局部编辑未明确声明“其余区域保持不变”，模型易重绘无关背景或主体特征。',
                '补充“其余构图、主体特征与未提及区域保持完全一致”的局部编辑边界。',
                basis='heuristic',
            )

    # 5. Declared ref metadata conflicts (zero I/O)
    for idx, entry in enumerate(ref_list, 1):
        if isinstance(entry, dict):
            conflict_txt = str(entry.get('conflict') or entry.get('known_conflict') or '').strip()
            if conflict_txt:
                _add_risk(
                    'declared_reference_conflict',
                    'high',
                    f'参考图 @Image{idx} 声明存在已知资产冲突（{conflict_txt[:80]}），仅靠文本提示难以根治。',
                    f'优先清理或替换 @Image{idx} 参考资产后再生成。',
                    basis='deterministic',
                )

    matched_cases: list[dict[str, Any]] = []
    if include_cases:
        matched_cases = query_cases(
            model=ident['model_version'],
            generation_mode=mode,
            topics=topics,
            engine_dir=engine_dir,
            limit=3,
        )

    return {
        'model_version': ident['model_version'],
        'model_family': ident['model_family'],
        'generation_mode': mode,
        'is_video': video_mode,
        'medium': medium,
        'model_version_profile': ident['profile'],
        'detected_topics': topics,
        'metrics': {
            'char_count': len(text),
            'beat_count': beat_count,
            'ref_count': ref_count,
            'duration_s': dur_val,
            'chars_per_sec': chars_per_sec,
        },
        'timeline': {
            'segment_count': beat_count,
            'point_count': len(timeline['points']),
            'start_s': timeline['start_s'],
            'end_s': timeline['end_s'],
            'issues': timeline['issues'],
        },
        'risks': risks,
        'strategies': list(dict.fromkeys(strategies)),
        'warnings': list(dict.fromkeys(warnings)),
        'matched_cases': matched_cases,
    }


# ---------------------------------------------------------------------------
# Local privacy-sanitized SQLite case library (lazy-delegated to prompt_feedback)
# ---------------------------------------------------------------------------
def _try_import_prompt_feedback():
    try:
        import prompt_feedback
        return prompt_feedback
    except ImportError:
        return None


def _default_cases_db_path(engine_dir: str | Path | None = None) -> Path:
    pf = _try_import_prompt_feedback()
    if pf is not None:
        fn = getattr(pf, '_default_cases_db_path', None) or getattr(pf, 'default_cases_db_path', None)
        if callable(fn):
            return Path(fn(engine_dir))
    if engine_dir is not None:
        base = Path(os.path.expandvars(str(engine_dir))).expanduser().resolve()
    else:
        env_override = os.environ.get('OPENEDIT_ENGINE_DIR', '').strip()
        if env_override:
            base = Path(os.path.expandvars(env_override)).expanduser().resolve()
        else:
            import bootstrap_tools
            base = bootstrap_tools.default_engine_dir()
    return base / 'prompt_cases.sqlite3'


def _sanitize_case_text(text: str, max_len: int = 120) -> str:
    pf = _try_import_prompt_feedback()
    if pf is not None:
        fn = getattr(pf, '_sanitize_case_text', None) or getattr(pf, 'sanitize_case_text', None)
        if callable(fn):
            return str(fn(text, max_len=max_len))
    s = str(text or '').strip()
    s = _URL_OR_PATH_RE.sub('[redacted_path]', s)
    s = _SECRET_TOKEN_RE.sub('[redacted_secret]', s)
    s = _QUOTED_TEXT_RE.sub('[redacted_quote]', s)
    s = re.sub(r'\s+', ' ', s).strip()
    return s[:max_len]


def record_case(
    *,
    prompt: str,
    model: str | None,
    generation_mode: str,
    medium: str | None = None,
    genre: str | None = None,
    topics: list[str] | None = None,
    review: dict[str, Any] | None = None,
    evidence: dict[str, Any] | None = None,
    engine_dir: str | Path | None = None,
    submodel: str | None = None,
) -> dict[str, Any]:
    """Explicitly record a reviewed case into local SQLite via prompt_feedback."""
    pf = _try_import_prompt_feedback()
    if pf is None or not callable(getattr(pf, 'record_case', None)):
        raise RuntimeError('prompt_feedback module is unavailable; cannot record case.')
    return pf.record_case(
        prompt=prompt,
        model=model,
        submodel=submodel,
        generation_mode=generation_mode,
        medium=medium,
        genre=genre,
        topics=topics,
        review=review,
        evidence=evidence,
        engine_dir=engine_dir,
    )


def query_cases(
    *,
    model: str | None = None,
    submodel: str | None = None,
    generation_mode: str | None = None,
    medium: str | None = None,
    genre: str | None = None,
    topics: list[str] | None = None,
    engine_dir: str | Path | None = None,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """Query local reviewed cases without creating a DB file if absent via prompt_feedback."""
    pf = _try_import_prompt_feedback()
    if pf is None or not callable(getattr(pf, 'query_cases', None)):
        return []
    return pf.query_cases(
        model=model,
        submodel=submodel,
        generation_mode=generation_mode,
        medium=medium,
        genre=genre,
        topics=topics,
        engine_dir=engine_dir,
        limit=limit,
    )


def _build_director_brief(
    prompt: str,
    *,
    model: str | None,
    submodel: str | None,
    medium: str | None,
    genre: str | None,
    duration: float | None,
    refs: list[Any] | None,
    is_video: bool,
    has_initial_frame: bool,
    has_end_frame: bool,
    topics: list[str],
    engine_dir: str | Path | None,
) -> dict[str, Any] | None:
    """Lazy-delegate to prompt_direction.director_brief when available."""
    try:
        import prompt_direction
    except ImportError:
        return None
    fn = getattr(prompt_direction, 'director_brief', None)
    if not callable(fn):
        return None
    try:
        return fn(
            prompt,
            model=model,
            submodel=submodel,
            medium=medium,
            genre=genre,
            duration=duration,
            refs=refs,
            is_video=is_video,
            has_initial_frame=has_initial_frame,
            has_end_frame=has_end_frame,
            topics=topics,
            engine_dir=engine_dir,
        )
    except Exception as exc:
        return {'status': 'unavailable', 'reason': str(exc)}


# ---------------------------------------------------------------------------
# Generic domain-agnostic rewrite engine (surgical & boundary-preserving)
# ---------------------------------------------------------------------------
_GENERIC_REF_ANCHOR_RE = re.compile(
    r'(唯一锁定|锁定|仅参考|仅作|参考|正面|背影|侧面|三视图|主体|主角|角色|人物|道具|环境|场景|空间|结构|纵深|'
    r'外观|姿态|动作|演进|左手|右手|手持|紧握|不重复|不含|无多余|不换手|不镜像|干净|唯一|仅一|只有一)',
)


def _contains_protected(segment: str, protected_phrases: list[str]) -> bool:
    for p in protected_phrases:
        if p and p in segment:
            return True
    if prompt_constraints._COUNT_LOCK_RE.search(segment):
        return True
    if prompt_constraints._NUM_CLASSIFIER_RE.search(segment) or prompt_constraints._ORDINAL_CLASSIFIER_RE.search(segment):
        return True
    if prompt_constraints._RIGHT_HAND_HOLD_RE.search(segment) or prompt_constraints._LEFT_HAND_HOLD_RE.search(segment):
        return True
    if prompt_constraints._QUOTED_TEXT_RE.search(segment):
        return True
    return False


def _compact_static_ref_section(text: str, *, protected_phrases: list[str] | None = None) -> tuple[str, bool]:
    """Conservatively remove only clearly redundant static material elaboration while preserving ALL identity/landmark/lock details.

    Never drops positionally-late identity markers, landmarks, directions, or negations.
    If safe deterministic trimming is unclear, leaves text untouched and lets risks/director tasks guide human/Agent edits.
    """
    changed = False
    prot = [p for p in (protected_phrases or []) if p]

    # 1. In 【光色与材质分层】, drop only secondary per-material specular sub-clauses that repeat static texture already in refs,
    #    while strictly preserving lighting direction, silhouette rim, dark-area separation, accent saturation, and protected clauses.
    m_light = re.search(r'(【(?:光色与材质分层|材质与光影)[^】]*】)([^【]+)', text)
    if m_light and len(m_light.group(2)) > 120:
        body = m_light.group(2)
        sents = [s.strip() for s in re.split(r'[；;。]', body) if s.strip()]
        if len(sents) > 3:
            kept: list[str] = []
            for idx, s in enumerate(sents):
                if idx == 0 or _contains_protected(s, prot) or re.search(r'(光源|轮廓光|补光|暗部|留边|剪影|唯一高饱和|主色|色温)', s):
                    kept.append(s)
            if len(kept) < len(sents):
                new_block = m_light.group(1) + '；'.join(kept) + '。'
                if len(new_block) < len(m_light.group(0)) - 20:
                    text = text[:m_light.start()] + new_block + text[m_light.end():]
                    changed = True

    return text, changed


def _replace_micro_freeze_phrases(text: str) -> tuple[str, list[str]]:
    """Replace frame-exact stall instructions with continuous speed-contrast phrasing (protects quotes & FX frames)."""
    changes: list[str] = []
    # Protect quoted text spans by temporary placeholder substitution
    quote_stash: list[str] = []

    def _stash_quote(m: re.Match[str]) -> str:
        quote_stash.append(m.group(0))
        return f'__QT_STASH_{len(quote_stash) - 1}__'

    cur = _QUOTED_TEXT_RE.sub(_stash_quote, text)

    # Guard each regex substitution so FX impact frames are never modified
    def _guarded_sub(pat: re.Pattern[str], repl: str, src: str) -> tuple[str, int]:
        count = 0

        def _cb(m: re.Match[str]) -> str:
            nonlocal count
            ctx = src[max(0, m.start() - 18):min(len(src), m.end() + 18)]
            if _FX_IMPACT_FRAME_RE.search(ctx):
                return m.group(0)
            count += 1
            return repl

        return pat.sub(_cb, src), count

    # Minimal surgical replacements: avoid injecting duplicate "蓄力/爆开" or swallowing parenthetical lighting notes
    replacements = [
        (re.compile(r'并?在接触前(?:定格微停|定格|微停)(?:约)?(?:一|两|二|三|1|2|3|1[-–]2|2[-–]3)\s*帧'), '后不停顿顺势爆发'),
        (re.compile(r'并?(?:定格微停|定格|微停)(?:约)?(?:一|两|二|三|1|2|3|1[-–]2|2[-–]3)\s*帧'), '不停顿顺势衔接'),
        (re.compile(r'在接触点咬住(?:约)?(?:一|两|二|三|1|2|3|1[-–]2|2[-–]3)\s*帧'), '在接触点瞬时受阻压紧'),
        (re.compile(r'咬住(?:约)?(?:一|两|二|三|1|2|3|1[-–]2|2[-–]3)\s*帧'), '瞬时受阻压紧'),
        (re.compile(r'(?:高频)?微颤(?:约)?(?:一|两|二|三|1|2|3|1[-–]2|2[-–]3)\s*帧'), '随反震弹颤'),
        (re.compile(r'[，,]?视点随撞击微震位移(?:一|1)\s*帧即稳'), ''),
        (re.compile(r'\b(?:hold|freeze|pause)\s+(?:for\s+)?(?:1|2|3|1[-–]2|2[-–]3)\s*frames?\b', re.IGNORECASE), 'brief dynamic compression into immediate release'),
    ]

    total_replaced = 0
    for pat, repl in replacements:
        new_cur, n = _guarded_sub(pat, repl, cur)
        if n > 0:
            cur = new_cur
            total_replaced += n

    # Only soften "第 2/3 帧" follow-up reference if an adjacent frame-hold phrase was actually removed
    if total_replaced > 0:
        cur, n_ord = _guarded_sub(re.compile(r'第\s*[23]\s*帧'), '撞击刹那', cur)
        total_replaced += n_ord

    if total_replaced > 0:
        changes.append(f'去除易诱发非预期停滞的逐帧停顿表述（{total_replaced} 处），改为连续受阻→释放动态')

    cur = re.sub(r'，{2,}', '，', cur)
    for idx, q in enumerate(quote_stash):
        cur = cur.replace(f'__QT_STASH_{idx}__', q)
    return cur, changes


def _consolidate_overloaded_short_beats(text: str, duration: float | None) -> tuple[str, bool, dict[str, Any] | None]:
    """Safely merge 4+ dense beats in <=6s clip along EXISTING segment boundaries without inventing timestamps.

    Preserves preceding brackets (e.g. '】'), sentence-ending punctuation, non-zero start times,
    and all internal absolute time anchors. If the existing timeline has non-monotonic anchors,
    overlaps, or non-contiguous gaps, leaves the timeline untouched and returns a director revision task.
    """
    if duration is None or duration > OPTIMIZATION_THRESHOLDS['short_clip_sec']:
        return text, False, None

    tl = prompt_constraints.parse_timeline(text, duration=duration)
    # Only merge contiguous header segments belonging to a single clean action timeline track (never parallel/mm:ss/bracketed tracks)
    segs = [
        s for s in tl['segments']
        if s.get('has_colon') and not s.get('is_bracketed') and not s.get('is_mmss')
    ]
    if len(segs) < 4 or len({s['track_index'] for s in segs}) != 1:
        return text, False, None

    # Abort safely if timeline already has anomalies (inversions / overlaps / out-of-bounds)
    if tl['issues']:
        return text, False, {
            'code': 'timeline_rewrite_required',
            'action': 'director_rewrite_timeline',
            'detail': '检测到原稿时间轴存在非单调、重叠或越界锚点，已保持原时间轴不动，交由导演/Agent 重写节拍。',
            'issues': tl['issues'],
        }

    # Verify segments are strictly contiguous along existing boundaries
    for idx in range(1, len(segs)):
        if abs(segs[idx]['start_s'] - segs[idx - 1]['end_s']) > 0.05:
            return text, False, {
                'code': 'timeline_rewrite_required',
                'action': 'director_rewrite_timeline',
                'detail': '原稿分段存在非连续时间间隔，无法按既有边界安全合并，已保持原时间轴不动，交由导演/Agent 重排。',
            }

    # Choose split point along an EXISTING boundary closest to midpoint (start_0 + end_last) / 2
    t_first = segs[0]['start_s']
    t_last = segs[-1]['end_s']
    midpoint = (t_first + t_last) / 2.0
    best_split = min(
        range(1, len(segs)),
        key=lambda i: abs(segs[i - 1]['end_s'] - midpoint),
    )

    def _join_seg_bodies(group: list[dict[str, Any]]) -> str:
        pieces: list[str] = []
        for s in group:
            body = s['body'].strip()
            if not body:
                continue
            if pieces and not pieces[-1].endswith(('。', '！', '!', '？', '?', '；', ';', '\n')):
                pieces[-1] += '。'
            pieces.append(body)
        return ''.join(pieces)

    arc1_segs = segs[:best_split]
    arc2_segs = segs[best_split:]
    arc1_body = _join_seg_bodies(arc1_segs)
    arc2_body = _join_seg_bodies(arc2_segs)
    if not arc1_body or not arc2_body:
        return text, False, None

    # Preserve exact original boundary formatting (start_str, end_str, separator, unit, colon)
    sep = segs[0]['sep']
    unit = segs[0]['unit'] or 's'
    colon = segs[0]['colon'].strip() or '：'
    arc1_hdr = f"{arc1_segs[0]['start_str']}{sep}{arc1_segs[-1]['end_str']}{unit}{colon}"
    arc2_hdr = f"{arc2_segs[0]['start_str']}{sep}{arc2_segs[-1]['end_str']}{unit}{colon}"

    if not arc1_body.endswith(('。', '！', '!', '？', '?', '\n')):
        arc1_body += '。'
    if not arc2_body.endswith(('。', '！', '!', '？', '?', '\n')):
        arc2_body += '。'

    prefix = text[:segs[0]['header_start']]
    suffix = text[tl['tail_boundary']:]
    candidate = f'{prefix}{arc1_hdr}{arc1_body}{arc2_hdr}{arc2_body}{suffix}'

    # Post-validate merged timeline; never output a broken/inverted timeline
    post_tl = prompt_constraints.parse_timeline(candidate, duration=duration)
    if post_tl['issues']:
        return text, False, {
            'code': 'timeline_rewrite_required',
            'action': 'director_rewrite_timeline',
            'detail': '合并后时间轴未能通过单调与边界校验，已回退保留原时间轴，交由导演/Agent 重写。',
            'issues': post_tl['issues'],
        }

    return candidate, True, None


def _extract_asset_actions(
    *,
    review: dict[str, Any] | None = None,
    feedback: str | None = None,
    ref_evidence: dict[str, Any] | None = None,
    refs: list[Any] | None = None,
) -> list[dict[str, Any]]:
    """Extract reference asset actions unconditionally (works in both optimize and external candidate modes)."""
    actions: list[dict[str, Any]] = []
    rev = review if isinstance(review, dict) else {}

    for item in (rev.get('issues') or []):
        if not isinstance(item, dict):
            continue
        code = str(item.get('code') or '').strip().lower()
        detail = str(item.get('detail') or '').strip()
        ridx = item.get('ref_index')
        if code in ('duplicate_prop_asset', 'reference_asset_conflict', 'asset_conflict', 'ref_conflict') or ridx is not None:
            actions.append({
                'ref_index': int(ridx) if ridx is not None else None,
                'action': 'clean_or_replace_reference_asset' if ridx is not None else 'audit_reference_assets_for_conflict',
                'reason': detail or (f'Reference @Image{ridx} conflicts with prompt requirements.' if ridx is not None else 'Reference asset conflict reported.'),
                'note': '文本改写无法根治参考图自带的多余物件或外观冲突，须先清理或替换对应参考图。',
            })

    for idx, entry in enumerate(refs or [], 1):
        if isinstance(entry, dict):
            conflict_txt = str(entry.get('conflict') or entry.get('known_conflict') or '').strip()
            if conflict_txt:
                actions.append({
                    'ref_index': idx,
                    'action': 'clean_or_replace_reference_asset',
                    'reason': conflict_txt,
                    'note': '参考图元数据声明存在资产冲突，请先清理或替换该参考图。',
                })

    if isinstance(ref_evidence, dict):
        for chk in (ref_evidence.get('checks') or []):
            if chk.get('clue') == 'conflict_stronger':
                actions.append({
                    'ref_index': int(chk['ref_index']),
                    'action': 'inspect_and_clean_reference_asset',
                    'reason': f"SigLIP 2 clue: '{chk.get('conflict')}' scored higher than '{chk.get('expected')}'.",
                    'note': '本地视觉近似线索提示该参考图存在冲突元素，请目视确认并处理参考图。',
                })

    fb = str(feedback or '').strip()
    if fb and re.search(r'(多余道具|重复道具|第二把|参考图.*冲突|reference.*conflict|duplicate\s*prop)', fb, re.IGNORECASE):
        if not actions:
            actions.append({
                'ref_index': None,
                'action': 'audit_reference_assets_for_duplicate_prop',
                'reason': f'Feedback reported potential reference/prop conflict: {fb[:80]}',
                'note': '若某张参考图本身带有多余道具，仅靠文字提示难以彻底消除，须检查并清理对应参考图。',
            })

    dedup: list[dict[str, Any]] = []
    seen: set[tuple[Any, Any]] = set()
    for a in actions:
        key = (a.get('ref_index'), a.get('action'))
        if key not in seen:
            seen.add(key)
            dedup.append(a)
    return dedup


def _apply_review_edits(
    text: str,
    review: dict[str, Any] | None,
) -> tuple[str, list[str], list[str], list[dict[str, str]]]:
    """Apply explicit review.edits (before -> after) strictly on unique matches; record missing/ambiguous."""
    cur = text
    changes: list[str] = []
    unresolved: list[str] = []
    applied_edits: list[dict[str, str]] = []
    rev = review if isinstance(review, dict) else {}

    for ed in (rev.get('edits') or []):
        if not isinstance(ed, dict):
            continue
        before = str(ed.get('before') or '')
        after = str(ed.get('after') or '')
        if not before:
            continue
        count = cur.count(before)
        if count == 1:
            cur = cur.replace(before, after, 1)
            changes.append(f'按审片 edits 精准局部替换原句（{len(before)}→{len(after)} 字）')
            applied_edits.append({'before': before, 'after': after})
        elif count == 0:
            unresolved.append(f'review.edits 未找到精确原句，已跳过：{before[:40]}')
        else:
            unresolved.append(f'review.edits 匹配到 {count} 处重复片段（多义命中），为防误改已跳过：{before[:40]}')

    return cur, changes, unresolved, applied_edits


def _apply_feedback_and_review(
    text: str,
    *,
    is_video: bool,
    generation_mode: str,
    feedback: str | None = None,
    review: dict[str, Any] | None = None,
    media_evidence: dict[str, Any] | None = None,
    ref_evidence: dict[str, Any] | None = None,
) -> tuple[str, list[str], list[str], list[dict[str, Any]]]:
    """Apply only safe local mechanical fixes; hand choreography/staging/creative feedback to director tasks."""
    cur = text
    changes: list[str] = []
    unresolved: list[str] = []
    director_tasks: list[dict[str, Any]] = []
    rev = review if isinstance(review, dict) else {}

    # Collect structured issues
    issue_items: list[dict[str, Any]] = [
        item for item in (rev.get('issues') or []) if isinstance(item, dict)
    ]
    issue_codes: set[str] = {
        str(item.get('code') or '').strip().lower()
        for item in issue_items if str(item.get('code') or '').strip()
    }

    if isinstance(media_evidence, dict) and media_evidence.get('kind') == 'video':
        if media_evidence.get('low_motion_windows'):
            issue_codes.add('freeze_stall')
            spans = ', '.join(f"{w['start_s']}-{w['end_s']}s" for w in media_evidence['low_motion_windows'][:4])
            director_tasks.append({
                'code': 'freeze_stall',
                'target': spans,
                'action': 'rewrite_motion_continuity',
                'detail': f'本地视频运动线索在 {spans} 检测到中心区域低动量窗口，请由导演层核查并在必要时重写该段动态衔接。',
            })
        if media_evidence.get('expected_single_shot') and (
            media_evidence.get('visual_jump_clues')
            or (media_evidence.get('ai_residue_summary') or {}).get('internal_cuts')
        ):
            issue_codes.add('hard_cut')
            director_tasks.append({
                'code': 'hard_cut',
                'action': 'simplify_camera_and_beat_flow',
                'detail': '本地视频检测到疑似硬切/画面跳变线索，建议由导演层精简该段动作转折并统一连续运镜路径。',
            })

    # Safe mechanical local fixes ONLY (never inject hardcoded sample clauses or contradictory tail posture)
    if is_video:
        if 'freeze_stall' in issue_codes:
            cur, mf_changes = _replace_micro_freeze_phrases(cur)
            changes.extend(mf_changes)
        if 'hard_cut' in issue_codes:
            new_cur = _HARD_CUT_WORD_RE.sub('平滑连续移向', cur)
            if new_cur != cur:
                cur = new_cur
                changes.append('清理易诱发中途硬切的切镜动词')

    # Emit clean director_revision_tasks for structured issues that require holistic choreography/staging rewrite
    _director_guidance = {
        'freeze_stall': ('rewrite_motion_continuity', '在原动作段落内部消除停滞节拍，改写为连续受力与速度反差（不在文末堆砌套话）。'),
        'hard_cut': ('simplify_single_shot_staging', '在原分段内部收束视点运动与动作过渡，避免超出单镜承载引发中途跳切。'),
        'no_recoil_slide': ('frontload_recoil_in_beat', '在受击动作段落内部前置可见位移、受力反作用与与既有姿态一致的重心变化，避免文末追加互斥姿态。'),
        'handedness_flip': ('simplify_rotation_for_handedness', '在动作段落内部简化大幅转身与遮挡交错，保持单一持握侧清晰可见。'),
        'trajectory_conflict': ('unify_spatial_trajectory', '核对所有分段中的来袭/运动与飞溅方向，统一为单一空间轴线矢量。'),
    }
    for item in issue_items:
        code = str(item.get('code') or '').strip().lower()
        if code in ('duplicate_prop_asset', 'reference_asset_conflict', 'asset_conflict', 'ref_conflict'):
            continue
        detail = str(item.get('detail') or '').strip()
        start_s = item.get('start_s')
        end_s = item.get('end_s')
        target = f'{start_s}-{end_s}s' if (start_s is not None and end_s is not None) else None
        action, default_msg = _director_guidance.get(
            code,
            ('director_targeted_revision', '需结合原镜上下文由导演/Agent 做局部结构化改写。'),
        )
        task: dict[str, Any] = {
            'code': code or 'review_issue',
            'action': action,
            'detail': detail or default_msg,
            'guidance': default_msg,
        }
        if target:
            task['target'] = target
        director_tasks.append(task)

    # Free-text feedback: only run safe mechanical cleanups if directly applicable; otherwise hand cleanly to unresolved_feedback + director_tasks
    fb = str(feedback or '').strip()
    if fb:
        did_mechanical = False
        if is_video and re.search(r'(冻结|僵直|卡顿|停顿|定格|freeze|stall)', fb, re.IGNORECASE):
            cur, mf_changes = _replace_micro_freeze_phrases(cur)
            if mf_changes:
                changes.extend(mf_changes)
                did_mechanical = True
        if is_video and re.search(r'(硬切|跳切|切镜|hard\s*cut|jump\s*cut)', fb, re.IGNORECASE):
            new_cur = _HARD_CUT_WORD_RE.sub('平滑连续移向', cur)
            if new_cur != cur:
                cur = new_cur
                changes.append('清理易诱发中途硬切的切镜动词')
                did_mechanical = True
        if not did_mechanical:
            unresolved.append(f'自由反馈含需结合上下文定向改写的诉求，已交由导演/Agent 层处理（未盲目追加尾句）：{fb[:100]}')
            director_tasks.append({
                'code': 'free_text_feedback',
                'action': 'director_creative_revision',
                'detail': fb[:200],
                'guidance': '请在保持未提及区域与硬约束不变的前提下，由导演/Agent 将反馈融入对应段落。',
            })

    # Deduplicate director_tasks by (code, target, detail)
    dedup_tasks: list[dict[str, Any]] = []
    seen_t: set[tuple[Any, Any, Any]] = set()
    for t in director_tasks:
        key = (t.get('code'), t.get('target'), t.get('detail'))
        if key not in seen_t:
            seen_t.add(key)
            dedup_tasks.append(t)

    return cur, list(dict.fromkeys(changes)), list(dict.fromkeys(unresolved)), dedup_tasks


def _clean_image_buzzwords(text: str) -> tuple[str, bool]:
    flags = _MJ_FLAG_RE.findall(text)
    core_text = _MJ_FLAG_RE.sub('', text).strip()
    cleaned, n = _IMAGE_BUZZWORD_RE.subn('', core_text)
    if n == 0:
        return text, False
    cleaned = re.sub(r'^[，,、。\s]+', '', cleaned)
    cleaned = re.sub(r'[，,、]{2,}', '，', cleaned)
    cleaned = re.sub(r'\s{2,}', ' ', cleaned).strip()
    if flags:
        cleaned = f"{cleaned} {' '.join(flags)}".strip()
    return cleaned, True


# ---------------------------------------------------------------------------
# Public single-shot & storyboard optimization entry points
# ---------------------------------------------------------------------------
def optimize_prompt(
    prompt: str,
    *,
    model: str | None = None,
    submodel: str | None = None,
    medium: str | None = None,
    genre: str | None = None,
    duration: float | None = None,
    aspect: str | None = None,
    is_video: bool | None = None,
    refs: list[Any] | None = None,
    has_initial_frame: bool = False,
    has_end_frame: bool = False,
    feedback: str | None = None,
    review: dict[str, Any] | None = None,
    media: str | None = None,
    candidate: str | None = None,
    record_case_flag: bool = False,
    engine_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Optimize a single image/video prompt or verify an external candidate with full evidence & constraint guards."""
    orig = str(prompt or '').strip()
    if not orig:
        raise ValueError('Prompt cannot be empty.')
    if len(orig) > OPTIMIZATION_THRESHOLDS['max_prompt_chars']:
        raise ValueError(f'Prompt exceeds maximum supported length ({OPTIMIZATION_THRESHOLDS["max_prompt_chars"]} chars).')

    rev = review if isinstance(review, dict) else {}
    keep_phrases = [str(x).strip() for x in (rev.get('keep') or []) if str(x or '').strip()]

    analysis = analyze_prompt(
        orig,
        model=model,
        submodel=submodel,
        medium=medium,
        genre=genre,
        duration=duration,
        aspect=aspect,
        is_video=is_video,
        refs=refs,
        has_initial_frame=has_initial_frame,
        has_end_frame=has_end_frame,
        engine_dir=engine_dir,
        include_cases=True,
    )
    video_mode = analysis['is_video']
    mode = analysis['generation_mode']
    before_risks = list(analysis['risks'])
    risk_codes = {r['code'] for r in before_risks}

    # On-demand local media & reference vision evidence (preserves original 1-based ref slot indices!)
    evidence: dict[str, Any] = {}
    ref_paths = [
        str((r.get('path') or r.get('file')) if isinstance(r, dict) else r).strip()
        for r in (refs or [])
    ]
    ref_checks = rev.get('reference_checks') if isinstance(rev.get('reference_checks'), list) else None
    gen_checks = rev.get('media_checks') if isinstance(rev.get('media_checks'), list) else (
        rev.get('image_checks') if isinstance(rev.get('image_checks'), list) else None
    )

    if media or (ref_paths and ref_checks):
        import prompt_evidence
        if media:
            expected_single = bool(_SINGLE_SHOT_RE.search(orig))
            evidence['media'] = prompt_evidence.inspect_media_evidence(
                media,
                prompt=orig if not video_mode else None,
                expected_single_shot=expected_single,
                checks=gen_checks if not video_mode else None,
            )
        if ref_paths and (ref_checks or media):
            slot_hints = _extract_slot_hints(orig) if len(ref_paths) >= 2 else None
            evidence['references'] = prompt_evidence.inspect_reference_images(
                ref_paths,
                checks=ref_checks,
                prompt_slot_hints=slot_hints,
            )

    # Extract asset_actions in ALL modes (including external candidate verification!)
    asset_actions = _extract_asset_actions(
        review=rev,
        feedback=feedback,
        ref_evidence=evidence.get('references'),
        refs=refs,
    )

    changes: list[str] = []
    unresolved_feedback: list[str] = []
    director_revision_tasks: list[dict[str, Any]] = []
    applied_edits: list[dict[str, str]] = []
    candidate_mode = candidate is not None

    if candidate_mode:
        working = str(candidate or '').strip()
        changes.append('对外部/宿主提供的候选稿执行语义约束反向验证与护栏复核')
    else:
        working = orig
        # 1. Apply explicit review.edits first so exact 'before' text matches the original prompt
        if rev.get('edits'):
            working, ed_changes, ed_unresolved, applied_edits = _apply_review_edits(working, rev)
            changes.extend(ed_changes)
            unresolved_feedback.extend(ed_unresolved)

        protected_for_compact = list(keep_phrases) + [e['after'] for e in applied_edits if e.get('after')]

        if video_mode:
            if 'reference_static_overdescription' in risk_codes:
                working, did_compact = _compact_static_ref_section(working, protected_phrases=protected_for_compact)
                if did_compact:
                    changes.append('压缩 R2V/I2V 参考图已承载的重复静态外貌与材质描写，保留硬约束与动态因果权重')
            if 'micro_freeze_stall_risk' in risk_codes:
                working, mf_changes = _replace_micro_freeze_phrases(working)
                changes.extend(mf_changes)
            if 'short_duration_beat_overload' in risk_codes:
                working, did_merge, tl_task = _consolidate_overloaded_short_beats(working, analysis['metrics']['duration_s'])
                if did_merge:
                    changes.append('按既有分段边界将短时长多段碎片节拍归并为两大连续动作弧，完整保留绝对时间锚点与顺序')
                if tl_task is not None:
                    director_revision_tasks.append(tl_task)
            if 'single_shot_cut_contradiction' in risk_codes:
                new_w = _HARD_CUT_WORD_RE.sub('平滑移向', working)
                if new_w != working:
                    working = new_w
                    changes.append('替换单镜内的切镜动词，消除单镜到底与切镜的冲突')
        else:
            if 'image_buzzword_clutter' in risk_codes:
                working, did_clean = _clean_image_buzzwords(working)
                if did_clean:
                    changes.append('清除生图泛化画质口号，保留主体构图、精确引语与原生参数')
            if 'i2i_local_edit_scope_unlocked' in risk_codes:
                working = working.rstrip('。 ') + '。其余未提及区域、背景与主体特征保持完全一致。'
                changes.append('补充 I2I 局部编辑未改区域锁定声明')

        # 2. Apply safe feedback/review revisions and collect director_revision_tasks
        if feedback or rev or evidence:
            working, fb_changes, fb_unresolved, fb_tasks = _apply_feedback_and_review(
                working,
                is_video=video_mode,
                generation_mode=mode,
                feedback=feedback,
                review=rev,
                media_evidence=evidence.get('media'),
                ref_evidence=evidence.get('references'),
            )
            changes.extend(fb_changes)
            unresolved_feedback.extend(fb_unresolved)
            director_revision_tasks.extend(fb_tasks)

    # Strict feedback authorization parsing (prevents negation trap like "不要换手/别改方向")
    auth = prompt_constraints.parse_feedback_authorizations(feedback=feedback, review=rev)

    verification = verify_semantic_constraints(
        orig,
        working,
        refs=refs,
        is_video=video_mode,
        model=model,
        medium=medium,
        duration=duration,
        aspect=aspect,
        keep_phrases=keep_phrases,
        allow_direction_change=auth['allow_direction_change'],
        allow_handedness_change=auth['allow_handedness_change'],
        authorized_edits=applied_edits,
    )

    candidate_accepted = verification['passed']
    if candidate_accepted:
        final_prompt = working
        status = 'passed'
    else:
        final_prompt = orig
        status = 'rejected'

    # Re-analyze final_prompt with zero I/O to produce independent after_risks
    after_analysis = analyze_prompt(
        final_prompt,
        model=model,
        submodel=submodel,
        medium=medium,
        genre=genre,
        duration=duration,
        aspect=aspect,
        is_video=is_video,
        refs=refs,
        has_initial_frame=has_initial_frame,
        has_end_frame=has_end_frame,
        engine_dir=engine_dir,
        include_cases=False,
    )
    after_risks = list(after_analysis['risks'])

    final_guard = prompt_guard.lint_generation_blockers(
        final_prompt,
        refs=refs,
        is_video=video_mode,
        model=model,
        medium=medium,
        duration=duration,
        aspect=aspect,
        has_initial_frame=has_initial_frame,
        has_end_frame=has_end_frame,
        genre=genre,
    )

    director_info = _build_director_brief(
        orig,
        model=model,
        submodel=submodel,
        medium=medium,
        genre=genre,
        duration=duration,
        refs=refs,
        is_video=video_mode,
        has_initial_frame=has_initial_frame,
        has_end_frame=has_end_frame,
        topics=analysis['detected_topics'],
        engine_dir=engine_dir,
    )

    case_record_result = None
    if record_case_flag:
        if not candidate_accepted:
            case_record_result = {
                'recorded': False,
                'deduped': False,
                'skipped_reason': 'candidate_rejected',
                'note': '候选稿未通过反向约束校验（status=rejected），拒绝将未通过方案写入案例库。',
            }
        else:
            case_record_result = record_case(
                prompt=orig,
                model=model,
                submodel=submodel,
                generation_mode=mode,
                medium=medium,
                genre=genre,
                topics=analysis['detected_topics'],
                review=rev,
                evidence=evidence,
                engine_dir=engine_dir,
            )

    all_warnings = list(dict.fromkeys(
        list(analysis['warnings'])
        + list((evidence.get('media') or {}).get('warnings') or [])
        + list((evidence.get('references') or {}).get('warnings') or [])
        + list(final_guard.get('warnings') or [])
    ))

    return {
        'status': status,
        'generation_executed': False,
        'human_review_required': True,
        'model_version': analysis['model_version'],
        'model_family': analysis['model_family'],
        'generation_mode': mode,
        'is_video': video_mode,
        'original_prompt': orig,
        'candidate_prompt': working if candidate_mode else None,
        'optimized_prompt': final_prompt,
        'candidate_accepted': candidate_accepted,
        'length_delta': {
            'original_chars': len(orig),
            'optimized_chars': len(final_prompt),
            'delta_chars': len(final_prompt) - len(orig),
        },
        'changes': list(dict.fromkeys(changes)),
        'risks': before_risks,
        'before_risks': before_risks,
        'after_risks': after_risks,
        'asset_actions': asset_actions,
        'unresolved_feedback': list(dict.fromkeys(unresolved_feedback)),
        'director_revision_tasks': director_revision_tasks,
        'director': director_info,
        'constraint_verification': verification,
        'final_guard': {
            'status': final_guard.get('status'),
            'blockers': final_guard.get('blockers') or [],
            'warnings': final_guard.get('warnings') or [],
        },
        'evidence': evidence,
        'matched_cases': analysis['matched_cases'],
        'case_record': case_record_result,
        'warnings': all_warnings,
    }


def optimize_storyboard(
    shots_payload: dict[str, Any] | list[dict[str, Any]],
    *,
    model: str | None = None,
    submodel: str | None = None,
    medium: str | None = None,
    genre: str | None = None,
    aspect: str | None = None,
    is_video: bool | None = None,
    feedback: str | None = None,
    review: dict[str, Any] | None = None,
    media: str | None = None,
    candidate: str | None = None,
    record_case_flag: bool = False,
    engine_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Optimize one or more shots from a storyboard JSON with strict per-shot binding."""
    if isinstance(shots_payload, dict):
        shots_list = shots_payload.get('shots')
        top_model = model or shots_payload.get('model')
        top_submodel = submodel or shots_payload.get('submodel')
        top_medium = medium or shots_payload.get('medium')
        top_genre = genre or shots_payload.get('genre')
        top_aspect = aspect or shots_payload.get('aspect')
        top_is_video = is_video if is_video is not None else shots_payload.get('is_video')
    elif isinstance(shots_payload, list):
        shots_list = shots_payload
        top_model, top_submodel, top_medium, top_genre, top_aspect, top_is_video = (
            model, submodel, medium, genre, aspect, is_video
        )
    else:
        raise ValueError('Storyboard payload must be a JSON object with "shots" or a list of shot objects.')

    if not isinstance(shots_list, list) or not shots_list:
        raise ValueError('Storyboard contains no shots to optimize.')

    rev = review if isinstance(review, dict) else {}
    per_shot_reviews = rev.get('shots') if isinstance(rev.get('shots'), dict) else None

    if len(shots_list) > 1:
        if feedback or candidate or media:
            raise ValueError(
                'Ambiguous multi-shot optimization rejected: global --feedback/--candidate/--media cannot be applied '
                'to multiple shots without shot-id binding. Use --review with per-shot "shots": {"<id>": {...}} or optimize a single shot.'
            )
        if rev and per_shot_reviews is None:
            raise ValueError(
                'Ambiguous multi-shot review rejected: bind review entries by shot id under "shots": {"<id>": {...}}.'
            )

    results = []
    any_rejected = False
    for idx, raw in enumerate(shots_list):
        if not isinstance(raw, dict):
            raise ValueError(f'shot[{idx}] must be a JSON object')
        sid = str(raw.get('id') or f'shot[{idx}]')
        shot_prompt = str(raw.get('prompt') or '').strip()
        if not shot_prompt:
            raise ValueError(f'shot {sid!r} is missing non-empty "prompt" text')
        shot_rev = per_shot_reviews.get(sid) if per_shot_reviews is not None else (rev if len(shots_list) == 1 else None)
        shot_fb = feedback if len(shots_list) == 1 else (shot_rev.get('feedback') if isinstance(shot_rev, dict) else None)
        shot_media = media if len(shots_list) == 1 else (shot_rev.get('media') if isinstance(shot_rev, dict) else None)
        shot_cand = candidate if len(shots_list) == 1 else (shot_rev.get('candidate') if isinstance(shot_rev, dict) else None)

        res = optimize_prompt(
            shot_prompt,
            model=raw.get('model') or top_model,
            submodel=raw.get('submodel') or top_submodel,
            medium=raw.get('medium') or top_medium,
            genre=raw.get('genre') or top_genre,
            duration=raw.get('duration'),
            aspect=raw.get('aspect') or top_aspect,
            is_video=raw.get('is_video') if raw.get('is_video') is not None else top_is_video,
            refs=raw.get('refs'),
            has_initial_frame=bool(raw.get('has_initial_frame') or raw.get('initial_frame') or raw.get('start_frame_from')),
            has_end_frame=bool(raw.get('has_end_frame') or raw.get('end_frame') or raw.get('end_frame_from')),
            feedback=shot_fb,
            review=shot_rev,
            media=shot_media,
            candidate=shot_cand,
            record_case_flag=bool(record_case_flag and shot_rev),
            engine_dir=engine_dir,
        )
        if res['status'] != 'passed':
            any_rejected = True
        results.append({'id': sid, **res})

    return {
        'status': 'rejected' if any_rejected else 'passed',
        'generation_executed': False,
        'human_review_required': True,
        'shots_optimized': len(results),
        'shots': results,
    }


def summarize_optimization_for_embed(analysis: dict[str, Any]) -> dict[str, Any]:
    """Return a compact, non-bloated summary for lint/compile/preflight embedding."""
    return {
        'model_version': analysis.get('model_version'),
        'generation_mode': analysis.get('generation_mode'),
        'metrics': analysis.get('metrics'),
        'risk_codes': [r['code'] for r in (analysis.get('risks') or [])],
        'strategies': list(analysis.get('strategies') or [])[:4],
        'matched_cases': [
            {
                'model_version': c.get('model_version'),
                'outcome': c.get('outcome'),
                'issue_codes': c.get('issue_codes'),
                'verified_actions': c.get('verified_actions'),
            }
            for c in (analysis.get('matched_cases') or [])[:2]
        ],
    }
