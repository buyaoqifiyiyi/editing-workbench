"""Shared 7-pass revision & editorial review engine for route, validate/build, audit, and finalize.

Deterministic checks cover what code can honestly prove (still-image action conflicts, long-hold
info/action density, on-screen cue clear-window alignment, export-observed untransitioned cuts,
ambience waveform periodicity, declared revision_checks & same-directory prior rejected feedback,
and anti-fake-evidence validation). Subjective aesthetics, tone, lip-sync, and real subject motion
always stay explicitly marked unverified until human continuous watch/listen.
"""
from __future__ import annotations

import math
from pathlib import Path
import re
from typing import Any

import numpy as np

import runtime_common

REVISION_REVIEW_SCHEMA = 'openedit.revision_review.v1'
LONG_HOLD_WARNING_S = 6.0
COMMERCIAL_PROFILES: frozenset[str] = frozenset({
    'commercial',
    'product_promo',
    'corporate_promo',
})

SEVEN_PASS_SPECS: tuple[tuple[str, str, str], ...] = (
    ('narrative_emotion', '第一轮：叙事与情绪', '核对故事主线、重点信息与情绪推进是否连贯，局部改动未挤占相邻叙事段。'),
    ('shot_density_motion', '第二轮：镜头密度与真实主体动作', '核对正文无静图推拉充数，信息/动作镜头有新动作或新信息增量，无无效长停留。'),
    ('continuity', '第三轮：人物、环境与道具连续性', '核对角色、服装、场景、光线与道具跨镜一致，无结构性穿帮或群演突变。'),
    ('av_alignment', '第四轮：台词首字与动作落点对位', '核对出镜台词首字与关键动作落在目标镜清晰画面窗内，不被前场过渡或大字遮挡。'),
    ('cuts_transitions', '第五轮：所有切镜与前后接点', '同时核对时间线切点与成片/源片内部跳变，不被角标叠层或同源切片遮蔽。'),
    ('audio_voice_mix', '第六轮：音色、原速、分轨与总混', '核对配音符合人物情境与情绪、人声守 1.0x 原速、环境声无重复循环且分轨/总混平衡。'),
    ('final_playback_history', '第七轮：最终导出连续视听与历史反馈复核', '连续播放实导成片并逐条复查本次改动关联段与历次反馈，严格区分实看/实听与机器指标。'),
)

_STRIP_SPEECH_PUNCT_RE = re.compile(r'[\s\u3000，。！？、；：""\'\'「」『』（）()【】\[\],.!?;:\-_·—…]+')

REVISION_CHECK_ATTENTION_PREFIX = '历史/返工必查项待复核：'
PRIOR_FEEDBACK_ATTENTION_PREFIX = '同目录历史未闭环反馈待再核（'


def format_revision_check_warning(item: str) -> str:
    return f'{REVISION_CHECK_ATTENTION_PREFIX}{item}'


# Shared anti-fake-evidence guard (imported by creative_review & edit_review).
BINARY_ONLY_EVIDENCE_RE = re.compile(
    r'(?:^\s*image/[a-z0-9.+-]+\s*[。.!！,，;；:：]?\s*$'
    r'|Showing\s+binary\s+file\s+of\s+type\s+image/[a-z0-9.+-]+'
    r'|(?<!不)(?:只|仅)(?:拿到|返回|看到|读到)(?:了)?\s*(?:binary|二进制|文件类型|文件存在|image/[a-z0-9.+-]+)'
    r'|(?:凭|靠|(?<!不)仅)(?:有)?\s*binary\s*(?:回执|提示|类型))',
    re.IGNORECASE,
)
CONTRADICTORY_EVIDENCE_RE = re.compile(
    r'(?:^\s*image/[a-z0-9.+-]+\s*[。.!！,，;；:：]?\s*$'
    r'|Showing\s+binary\s+file\s+of\s+type\s+image/[a-z0-9.+-]+'
    r'|(?<!不)(?:仅|只)(?:靠|凭|跑|做|通过|依赖|看|核对|检查|查|验|审|用)?(?:了|过)?\s*(?:ASR|转写|语音转写|波形|光流|SigLIP|CLAP|技术质检|机器检测|退出码)'
    r'|(?:尚未|还未|还没|未|无法|不能|没有)(?:实际|真正|亲自)?(?:实听|听音|听取音频|完整听音|观看|看片|目视|实看|完整观看|审看成片)'
    r'|(?<!不)(?:只|仅)(?:拿到|返回|看到|读到)(?:了)?\s*(?:binary|二进制|文件类型|文件存在|image/[a-z0-9.+-]+))',
    re.IGNORECASE,
)
_PLACEHOLDER_REVISION_CHECK_RE = re.compile(
    r'^(?:ok|okay|pass|passed|good|fine|yes|true|skip|skipped|none|n/?a|tbd|todo|'
    r'通过|已通过|可以|没问题|已解决|已修复|无|略|行|好|同意|确认)\s*[。.!！]?$',
    re.IGNORECASE,
)

_INTENTIONAL_STILL_RE = re.compile(
    r'(?:静态展示|定格展示|静帧展示|图文展板|片尾名片|静态片尾|落版名片|海报定格|'
    r'\b(?:static_showcase|intentional_still|endcard|freeze_frame)\b)',
    re.IGNORECASE,
)
_INTENTIONAL_HARD_CUT_RE = re.compile(
    r'(?:刻意硬切|有意硬切|硬切节奏|快切节奏|闪白硬切|\b(?:hard_cut_only|intentional_hard_cut|jump_cut_style)\b)',
    re.IGNORECASE,
)
_AUDIO_LEAD_HINT_RE = re.compile(
    r'(?:声先入|先响|提前入声|声音先行|声桥|\b(?:j[\s-]?cut|l[\s-]?cut|pre[\s-]?lap|audio[\s-]?lead)\b)',
    re.IGNORECASE,
)
_ON_CAMERA_SPEECH_HINT_RE = re.compile(
    r'(?:口型|开口|出镜|露脸|正面说|面对镜头(?:说|讲|开口|讲话)?|同期声|\bon[\s-]?camera\b|\blip[\s-]?sync\b)',
    re.IGNORECASE,
)
_CONTINUOUS_DIALOGUE_HINT_RE = re.compile(
    r'(?:连续对白|全程对白|同步对白|连续口播|多镜合入|\bcontinuous[\s_]?dialogue\b)',
    re.IGNORECASE,
)

_AMBIENCE_TRACK_INCLUDE_RE = re.compile(
    r'(?:ambien|atmo|room_?tone|room_?bridge|bg_?noise|crowd|env(?:ironment)?|field_?rec|环境|底噪|现场声|氛围)',
    re.IGNORECASE,
)
_AMBIENCE_TRACK_EXCLUDE_RE = re.compile(
    r'(?:music|bgm|score|soundtrack|backing|voice|dialogue|vocal|narration|speech|slogan|\bvo\b|\bdub\b|'
    r'配乐|音乐|人声|旁白|对白|口播|口号)',
    re.IGNORECASE,
)

_BRIEF_SIGNAL_RULES: tuple[tuple[str, re.Pattern[str], str, str], ...] = (
    (
        'shot_density_motion',
        re.compile(r'(?:补镜|动态|静图|以次充好|信息密度|长镜头|太长|冗长|停留太久|推拉)', re.IGNORECASE),
        '将需要真实主体动作的补镜写入 clips[].editorial.action_beat，并在 plan.revision_checks 登记动态密度复查（禁止正文静图推拉充数）。',
        'clips[].editorial.action_beat + plan.revision_checks',
    ),
    (
        'av_alignment',
        re.compile(r'(?:出镜|开口|对位|对应的?画面|画面还是|口型|同步|露脸|声画|声先入)', re.IGNORECASE),
        '将必须露脸/对位动作的首句写入 clips[].editorial.on_screen_cue，核查首字落在该镜转场完全清晰后的窗口内。',
        'clips[].editorial.on_screen_cue + plan.revision_checks',
    ),
    (
        'cuts_transitions',
        re.compile(r'(?:硬切|转场|跳切|生硬|衔接|突兀|漏.*转场)', re.IGNORECASE),
        '审片时核查时间线切点及成片实测 export_observed_cuts（含源片内部跳变与角标下硬切），确认每处切镜过渡自然。',
        'audit connection_qc.export_observed_cuts + plan.revision_checks',
    ),
    (
        'audio_voice_mix',
        re.compile(r'(?:配音|音色|人机|播报|情绪|笑声|环境声|背景.*声|循环|杂声|杂音|底噪)', re.IGNORECASE),
        '为关键配音镜写入 clips[].editorial.voice_direction（注明人物身份、情境与语气），运行 audit 环境声循环检测并做分轨与总混实听。',
        'clips[].editorial.voice_direction + audit ambience_loop_qc + plan.revision_checks',
    ),
    (
        'captions_punctuation',
        re.compile(r'(?:标点|句号|字幕)', re.IGNORECASE),
        '检查 audit caption_qc 的句末句号与高密度标点提示，按成片观看场景精简字幕标点（不自动篡改原文）。',
        'audit caption_qc + plan.revision_checks',
    ),
)

_OPTICAL_TRANSITION_MEANS = frozenset({'transition', 'shader_transition', 'overlay_transition'})


def _norm_speech(text: str) -> str:
    return _STRIP_SPEECH_PUNCT_RE.sub('', str(text or '')).lower()


def _clip_label(clip: dict[str, Any], idx: int) -> str:
    ed = clip.get('editorial') if isinstance(clip.get('editorial'), dict) else {}
    if ed.get('shot_id'):
        return str(ed['shot_id']).strip()
    for note in (clip.get('notes') or []):
        if isinstance(note, str) and '/' in note and len(note.strip()) <= 40:
            return note.strip().split('/')[0].strip()
    return f'clip[{idx}]'


def _clip_motivation_text(clip: dict[str, Any]) -> str:
    ed = clip.get('editorial') if isinstance(clip.get('editorial'), dict) else {}
    parts = [
        str(ed.get('cut_motivation') or '').strip(),
        str(ed.get('entry_bridge') or '').strip(),
        str(clip.get('reason') or '').strip(),
    ]
    for note in (clip.get('notes') or []):
        if isinstance(note, str) and note.strip():
            parts.append(note.strip())
    return ' '.join(p for p in parts if p)


def contradictory_evidence_reason(text: Any, *, binary_only_only: bool = False) -> str | None:
    """Return a concise rejection reason when review text contradicts visual/listening verification."""
    if not isinstance(text, str) or not text.strip():
        return None
    if BINARY_ONLY_EVIDENCE_RE.search(text):
        return '不能以仅返回文件类型的 binary 提示（如 Showing binary file of type image/...）充当真实目视核验依据'
    if not binary_only_only and CONTRADICTORY_EVIDENCE_RE.search(text):
        return '评语或观察记录包含与已实看/已实听相矛盾的表述（如仅跑了 ASR/波形/退出码或未实看/未实听）'
    return None


def validate_revision_checks(raw: Any, label: str = 'plan.revision_checks') -> list[str]:
    """Validate optional bounded plain-text revision_checks list (rejects empty/chat-paste/fake-pass)."""
    if not isinstance(raw, list) or not (1 <= len(raw) <= 32):
        raise ValueError(f'{label} must be a non-empty array of 1..32 short plain-text items')
    out: list[str] = []
    seen: set[str] = set()
    for idx, item in enumerate(raw):
        txt = runtime_common.check_text(item, f'{label}[{idx}]', 200).strip()
        if _PLACEHOLDER_REVISION_CHECK_RE.match(txt):
            raise ValueError(f'{label}[{idx}] must describe a concrete item to verify, not a placeholder pass value')
        key = re.sub(r'\s+', ' ', txt).casefold()
        if key not in seen:
            seen.add(key)
            out.append(txt)
    return out


def collect_revision_history(
    plan: dict[str, Any] | None = None,
    *,
    plan_path: str | Path | None = None,
    project_dir: str | Path | None = None,
    memory: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Collect explicit plan.revision_checks and same-directory rejected/needs_revision feedback."""
    declared: list[str] = []
    if isinstance(plan, dict) and isinstance(plan.get('revision_checks'), list):
        seen_d: set[str] = set()
        for item in plan['revision_checks']:
            if isinstance(item, str) and item.strip():
                t = item.strip()
                k = re.sub(r'\s+', ' ', t).casefold()
                if k not in seen_d:
                    seen_d.add(k)
                    declared.append(t)

    mem_doc = memory
    target_dir: Path | None = None
    if plan_path is not None:
        try:
            target_dir = Path(plan_path).expanduser().resolve().parent
        except Exception:
            target_dir = None
    elif project_dir is not None:
        try:
            target_dir = Path(project_dir).expanduser().resolve()
        except Exception:
            target_dir = None

    if mem_doc is None and target_dir is not None and target_dir.is_dir():
        try:
            import edit_review
            mem_doc = edit_review.load_project_memory(target_dir)
        except Exception:
            mem_doc = None

    prior_issues: list[dict[str, Any]] = []
    seen_prior: set[tuple[str, str, str]] = set()
    mem_status = str((mem_doc or {}).get('status') or 'empty')
    for ent in ((mem_doc or {}).get('feedback_entries') or []):
        if not isinstance(ent, dict):
            continue
        outcome = str(ent.get('outcome') or '').strip()
        if outcome not in ('rejected', 'needs_revision'):
            continue
        obs = str(ent.get('observation') or '').strip()
        hint = str(ent.get('next_hint') or '').strip()
        ncode = str(ent.get('next_action_code') or '').strip()
        ctag = str(ent.get('condition_tag') or '').strip()
        if not obs:
            continue
        dedup_key = (obs.casefold(), ncode, ctag)
        if dedup_key in seen_prior:
            continue
        seen_prior.add(dedup_key)
        prior_issues.append({
            'source': str(ent.get('source') or ''),
            'outcome': outcome,
            'recorded_at': str(ent.get('recorded_at') or ''),
            'intent': str(ent.get('intent') or ''),
            'observation': obs,
            'next_hint': hint,
            'prior_reference_condition': str(ent.get('condition') or ''),
            'coordinate_scope': 'prior_reference_only',
        })
        if len(prior_issues) >= 16:
            break

    return {
        'declared_revision_checks': declared,
        'same_dir_prior_issues': prior_issues,
        'same_dir_memory_status': mem_status,
        'scope_note': (
            '同目录仅只读加载当前项目目录下 audit* 中经校验的 rejected/needs_revision 反馈（不把 accepted 当问题，也不跨父目录扫描）；'
            '跨版本独立目录（如新建 cut-vXX 目录）须由执行者在 plan.revision_checks 显式承接上一轮问题。'
        ),
    }


def build_route_revision_review(
    brief: str | None,
    *,
    stage: str = 'edit',
    style_profile: str | None = None,
    project_dir: str | Path | None = None,
    memory: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build actionable 7-pass revision planning checklist for prompt-craft route (--stage edit/review)."""
    brief_text = str(brief or '').strip()
    brief_checks: list[dict[str, Any]] = []
    matched_domains: set[str] = set()
    for domain, pat, action_zh, target_fields in _BRIEF_SIGNAL_RULES:
        if brief_text and pat.search(brief_text):
            matched_domains.add(domain)
            brief_checks.append({
                'domain': domain,
                'action': action_zh,
                'suggested_fields': target_fields,
            })

    hist = collect_revision_history(None, project_dir=project_dir, memory=memory)
    passes = []
    for key, title_zh, focus_zh in SEVEN_PASS_SPECS:
        passes.append({
            'id': key,
            'title': title_zh,
            'status': 'focus_from_brief' if key in matched_domains else 'pending_plan_or_review',
            'focus': focus_zh,
        })

    plan_hints: list[str] = []
    if hist['same_dir_prior_issues']:
        plan_hints.append(
            f'同目录发现 {len(hist["same_dir_prior_issues"])} 条历史未闭环反馈（rejected/needs_revision），请逐条复查并在新计划写入 plan.revision_checks。'
        )
    if brief_checks:
        plan_hints.append(
            '本次简述涉及定向返工或质量要求，请把具体旧问题与受影响邻近段一并登记到制片单和 plan.revision_checks，不沿用上一版通过状态。'
        )
    if style_profile in COMMERCIAL_PROFILES:
        plan_hints.append(
            '当前为商业/宣传片型：正文补镜须使用真实主体动作视频（勿用静图推拉充数），并检查信息/动作镜头长停留与片尾转场。'
        )

    return {
        'schema': REVISION_REVIEW_SCHEMA,
        'stage': stage,
        'style_profile': style_profile,
        'seven_pass_checklist': passes,
        'brief_derived_checks': brief_checks,
        'prior_project_feedback': hist['same_dir_prior_issues'],
        'plan_hints': plan_hints,
        'scope_note': hist['scope_note'],
    }


def analyze_shot_density_and_motion(
    plan: dict[str, Any],
    v1_clips: list[dict[str, Any]],
    probes: dict[str, Any] | None = None,
    *,
    profile_name: str | None = None,
) -> dict[str, Any]:
    """Audit main-track still-image action conflicts, commercial body stills, and info/action long holds."""
    import runtime_core as core

    probe_map = probes if isinstance(probes, dict) else {}
    eff_profile = profile_name or plan.get('style_profile')
    is_commercial = eff_profile in COMMERCIAL_PROFILES

    action_beat_still_conflicts: list[dict[str, Any]] = []
    body_still_clips: list[dict[str, Any]] = []
    body_still_raw_total_s = 0.0
    long_hold_density_risks: list[dict[str, Any]] = []
    hard_blockers: list[str] = []
    warnings: list[str] = []

    for idx, clip in enumerate(v1_clips):
        p = str(clip.get('path') or '')
        pinfo = probe_map.get(p) or {}
        pkind = str(pinfo.get('kind') or '').strip().lower()
        is_still = (pkind == 'image') if pkind else (Path(p).suffix.lower() in core.IMAGE_EXT)
        ed = clip.get('editorial') if isinstance(clip.get('editorial'), dict) else {}
        role = str(ed.get('role') or '').strip()
        action_beat = str(ed.get('action_beat') or '').strip()
        sid = _clip_label(clip, idx)
        raw_s0 = float(clip.get('start', 0.0))
        raw_dur = float(clip.get('duration', 0.0))
        s0 = round(raw_s0, 3)
        dur = round(raw_dur, 3)
        e0 = round(raw_s0 + raw_dur, 3)
        fname = Path(p).name if p else ''
        mot_text = _clip_motivation_text(clip)
        has_cam_motion = bool(clip.get('camera_motion'))

        if is_still:
            if action_beat:
                conflict = {
                    'clip_index': idx,
                    'shot': sid,
                    'window': [s0, e0],
                    'duration_s': dur,
                    'file': fname,
                    'action_beat': action_beat,
                    'has_camera_motion': has_cam_motion,
                }
                action_beat_still_conflicts.append(conflict)
                hard_blockers.append(
                    f'{sid} ({s0:.2f}–{e0:.2f}s): 声明了真实主体动作 action_beat={action_beat!r}，'
                    f'但素材 {fname} 为静态图片（即使加 camera_motion 推拉也不构成真实主体动作）。'
                )
            else:
                is_tail_endcard = (
                    role == 'finale'
                    or (
                        idx == len(v1_clips) - 1
                        and role not in ('action', 'prep', 'info')
                        and (
                            bool(_INTENTIONAL_STILL_RE.search(f'{fname} {sid} {mot_text}'))
                            or (not role and len(v1_clips) > 1)
                        )
                    )
                )
                is_declared_static = bool(_INTENTIONAL_STILL_RE.search(f'{sid} {mot_text}'))
                if not is_tail_endcard and not is_declared_static and (is_commercial or role in ('action', 'prep')):
                    body_still_raw_total_s += raw_dur
                    body_still_clips.append({
                        'clip_index': idx,
                        'shot': sid,
                        'window': [s0, e0],
                        'duration_s': dur,
                        'file': fname,
                        'role': role or 'undeclared',
                        'has_camera_motion': has_cam_motion,
                    })

        # Long-hold density check (single threshold shared with pacing_qc: LONG_HOLD_WARNING_S)
        if raw_dur > LONG_HOLD_WARNING_S and not is_still:
            has_dialogue_guard = bool(ed.get('on_screen_cue')) or bool(_CONTINUOUS_DIALOGUE_HINT_RE.search(mot_text))
            target_role = role in ('info', 'action', 'prep') or (
                bool(action_beat) and role not in ('reaction', 'emotion', 'finale')
            )
            if (is_commercial or bool(action_beat)) and target_role and not has_dialogue_guard:
                long_hold_density_risks.append({
                    'clip_index': idx,
                    'shot': sid,
                    'window': [s0, e0],
                    'duration_s': dur,
                    'role': role or 'undeclared',
                    'action_beat': action_beat or None,
                    'file': fname,
                })

    body_still_total_s = round(body_still_raw_total_s, 3)
    if body_still_clips:
        sample_str = ', '.join(
            f'{c["shot"]}@{c["window"][0]:.2f}s({c["duration_s"]:.2f}s)'
            for c in body_still_clips[:5]
        )
        warnings.append(
            f'主轨正文检出 {len(body_still_clips)} 处静态图片（合计 {body_still_total_s:.2f}s，含推拉运镜仍属静图），'
            f'请核对是否应替换为真实动态视频补镜：{sample_str}。'
        )
    if long_hold_density_risks:
        sample_lh = ', '.join(
            f'{c["shot"]}@{c["window"][0]:.2f}s({c["duration_s"]:.2f}s,{c["role"]})'
            for c in long_hold_density_risks[:5]
        )
        warnings.append(
            f'主轨检出 {len(long_hold_density_risks)} 处超过 {LONG_HOLD_WARNING_S:g}s 的信息/动作长停留镜头'
            f'（{sample_lh}），请复核镜头内是否持续产生新动作或新信息增量。'
        )

    status = 'blocked' if hard_blockers else ('attention' if warnings else 'ok')
    return {
        'status': status,
        'profile_checked': eff_profile,
        'long_hold_threshold_s': LONG_HOLD_WARNING_S,
        'action_beat_still_conflicts': action_beat_still_conflicts,
        'body_still_clips': body_still_clips,
        'body_still_count': len(body_still_clips),
        'body_still_total_s': body_still_total_s,
        'long_hold_density_risks': long_hold_density_risks,
        'hard_blockers': hard_blockers,
        'warnings': warnings,
        'human_verification_note': '视频容器格式与相邻帧差均不能证明画面主体发生了与旁白相符的真实动作，仍须人工目视核查。',
    }


def _transition_duration_s(tr: Any, fps: float) -> tuple[float, bool]:
    """Match filmcraft_backend.py L1150 transition duration logic: duration -> frames -> uncertain."""
    if not tr:
        return 0.0, False
    if isinstance(tr, dict):
        if 'duration' in tr and tr['duration'] is not None:
            frames = max(1, round(float(tr['duration']) * fps))
            return frames / fps, False
        if 'frames' in tr and tr['frames'] is not None:
            return int(tr['frames']) / fps, False
        return 0.0, True
    if isinstance(tr, str) and tr.strip():
        return 0.0, True
    return 0.0, False


def _compute_clear_windows(v1_clips: list[dict[str, Any]], fps: float) -> list[dict[str, Any]]:
    """Compute [clear_start, clear_end] for each main-track clip after incoming/outgoing transitions."""
    fps = max(1.0, float(fps or 24.0))
    windows = []
    for c in v1_clips:
        s0 = float(c.get('start', 0.0))
        e0 = s0 + float(c.get('duration', 0.0))
        windows.append({
            'start': s0,
            'end': e0,
            'clear_start': s0,
            'clear_end': e0,
            'uncertain': False,
        })

    for i, clip in enumerate(v1_clips):
        tr = clip.get('transition')
        if not tr:
            continue
        edge = tr.get('edge') if isinstance(tr, dict) else None
        if edge is None:
            edge = 'in' if i > 0 else 'out'
        align = (tr.get('align') if isinstance(tr, dict) else None) or 'center'
        dur_s, uncertain = _transition_duration_s(tr, fps)

        if edge == 'in':
            t_b = windows[i]['start']
            if uncertain:
                windows[i]['uncertain'] = True
                if i > 0:
                    windows[i - 1]['uncertain'] = True
            else:
                if align == 'center':
                    tr_lo, tr_hi = t_b - dur_s * 0.5, t_b + dur_s * 0.5
                elif align == 'start':
                    tr_lo, tr_hi = t_b, t_b + dur_s
                else:  # 'end'
                    tr_lo, tr_hi = t_b - dur_s, t_b
                windows[i]['clear_start'] = max(windows[i]['clear_start'], tr_hi)
                if i > 0:
                    windows[i - 1]['clear_end'] = min(windows[i - 1]['clear_end'], tr_lo)
        elif edge == 'out':
            t_b = windows[i]['end']
            if uncertain:
                windows[i]['uncertain'] = True
                if i + 1 < len(windows):
                    windows[i + 1]['uncertain'] = True
            else:
                if align == 'center':
                    tr_lo, tr_hi = t_b - dur_s * 0.5, t_b + dur_s * 0.5
                elif align == 'start':
                    tr_lo, tr_hi = t_b, t_b + dur_s
                else:  # 'end'
                    tr_lo, tr_hi = t_b - dur_s, t_b
                windows[i]['clear_end'] = min(windows[i]['clear_end'], tr_lo)
                if i + 1 < len(windows):
                    windows[i + 1]['clear_start'] = max(windows[i + 1]['clear_start'], tr_hi)

    for w in windows:
        w['clear_start'] = round(min(w['clear_start'], w['end']), 4)
        w['clear_end'] = round(max(w['clear_end'], w['start']), 4)
    return windows


def _locate_active_clip(v1_clips: list[dict[str, Any]], t: float) -> tuple[int | None, dict[str, Any] | None]:
    for idx, c in enumerate(v1_clips):
        s0 = float(c.get('start', 0.0))
        e0 = s0 + float(c.get('duration', 0.0))
        if s0 - 1e-4 <= t < e0 - 1e-4:
            return idx, c
    if v1_clips:
        last = v1_clips[-1]
        if abs(t - (float(last.get('start', 0.0)) + float(last.get('duration', 0.0)))) <= 0.05:
            return len(v1_clips) - 1, last
    return None, None


def _match_cue_in_items(cue_norm: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Find unambiguous onset timestamps for cue_norm in transcript segments or captions."""
    matches: list[dict[str, Any]] = []
    if not cue_norm:
        return matches
    for item in items:
        txt = str(item.get('text') or '')
        norm_txt = _norm_speech(txt)
        if not norm_txt or cue_norm not in norm_txt:
            continue
        seg_start = float(item.get('start', 0.0))
        seg_end = float(item.get('end', seg_start))
        lo_bound = max(0.0, seg_start - 0.5)
        hi_bound = (seg_end + 0.5) if seg_end >= seg_start else float('inf')

        words = item.get('words') if isinstance(item.get('words'), list) else None
        if words:
            built = ''
            exact_starts: dict[int, float] = {}
            for w in words:
                if not isinstance(w, dict):
                    continue
                wn = _norm_speech(str(w.get('word') or w.get('text') or ''))
                if not wn:
                    continue
                w_start = w.get('start')
                if isinstance(w_start, (int, float)) and not isinstance(w_start, bool):
                    ws_f = float(w_start)
                    if math.isfinite(ws_f) and lo_bound <= ws_f <= hi_bound:
                        exact_starts[len(built)] = ws_f
                built += wn
            if built and cue_norm in built:
                search_from = 0
                found_any = False
                while True:
                    pos = built.find(cue_norm, search_from)
                    if pos < 0:
                        break
                    found_any = True
                    search_from = pos + 1
                    if pos in exact_starts:
                        matches.append({
                            'start': round(exact_starts[pos], 4),
                            'end': round(seg_end, 4),
                            'leading_word_verified': True,
                            'text': txt.strip()[:80],
                        })
                    else:
                        matches.append({
                            'start': round(seg_start, 4),
                            'end': round(seg_end, 4),
                            'leading_word_verified': (pos == 0 and norm_txt.startswith(cue_norm)),
                            'text': txt.strip()[:80],
                        })
                if found_any:
                    continue

        search_from = 0
        while True:
            pos = norm_txt.find(cue_norm, search_from)
            if pos < 0:
                break
            search_from = pos + 1
            matches.append({
                'start': round(seg_start, 4),
                'end': round(seg_end, 4),
                'leading_word_verified': (pos == 0),
                'text': txt.strip()[:80],
            })
    return matches


def _extract_transcript_items_with_words(tr_info: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Return already-verified in-memory transcript cues (including words loaded during SHA-256 binding)."""
    if not isinstance(tr_info, dict) or tr_info.get('binding') != 'matched_export_sha256':
        return []
    return [dict(c) for c in (tr_info.get('cues') or []) if isinstance(c, dict)]


def analyze_av_alignment(
    plan: dict[str, Any],
    v1_clips: list[dict[str, Any]],
    probes: dict[str, Any] | None = None,
    *,
    verified_transcript: dict[str, Any] | None = None,
    fps: float | None = None,
) -> dict[str, Any]:
    """Check explicit on_screen_cue clear-window alignment, legacy cross-scene leads, and voice direction."""
    eff_fps = max(1.0, float(fps or (plan.get('canvas') or {}).get('fps') or 24.0))
    tol_s = 0.5 / eff_fps
    clear_wins = _compute_clear_windows(v1_clips, eff_fps)

    tr_items = _extract_transcript_items_with_words(verified_transcript)
    tr_bound = bool(isinstance(verified_transcript, dict) and verified_transcript.get('binding') == 'matched_export_sha256')
    cap_items = [
        {
            'start': float(c.get('start', 0.0)),
            'end': float(c.get('start', 0.0)) + float(c.get('duration', 0.0)),
            'text': str(c.get('text') or '').strip(),
        }
        for c in (plan.get('captions') or [])
        if isinstance(c, dict) and str(c.get('text') or '').strip()
    ]

    cue_checks: list[dict[str, Any]] = []
    warnings: list[str] = []
    for idx, clip in enumerate(v1_clips):
        ed = clip.get('editorial') if isinstance(clip.get('editorial'), dict) else {}
        cue_text = str(ed.get('on_screen_cue') or '').strip()
        if not cue_text:
            continue
        sid = _clip_label(clip, idx)
        cw = clear_wins[idx]
        cue_norm = _norm_speech(cue_text)

        if tr_bound:
            ev_source = 'bound_transcript'
            matches = _match_cue_in_items(cue_norm, tr_items)
        else:
            ev_source = 'caption_proxy'
            matches = _match_cue_in_items(cue_norm, cap_items)

        entry: dict[str, Any] = {
            'clip_index': idx,
            'shot': sid,
            'on_screen_cue': cue_text,
            'clear_window': [cw['clear_start'], cw['clear_end']],
            'clip_window': [round(cw['start'], 4), round(cw['end'], 4)],
            'transition_window_uncertain': cw['uncertain'],
            'evidence_source': ev_source,
            'listening_verified': False,
        }

        if len(matches) == 0:
            entry['status'] = 'cue_not_found_in_transcript' if tr_bound else 'cue_unverified_no_timing'
            warnings.append(
                f'{sid} 声明了出镜台词锚点 on_screen_cue={cue_text!r}，但未能从{"绑定转写" if tr_bound else "字幕时间代理"}定位首字时间，请人工实看核对对位。'
            )
        elif len(matches) > 1:
            entry['status'] = 'ambiguous_duplicate_cue'
            entry['candidate_times'] = [m['start'] for m in matches[:6]]
            warnings.append(
                f'{sid} 的出镜台词锚点 on_screen_cue={cue_text!r} 在时间线上命中多处（{entry["candidate_times"]}），存在同名歧义保持未核，请人工实看核对。'
            )
        else:
            m = matches[0]
            t_cue = float(m['start'])
            entry['cue_start_s'] = t_cue
            entry['leading_word_verified'] = bool(m['leading_word_verified'])
            act_idx, act_clip = _locate_active_clip(v1_clips, t_cue)
            if act_clip is not None and act_idx is not None:
                act_ed = act_clip.get('editorial') if isinstance(act_clip.get('editorial'), dict) else {}
                entry['actual_shot_at_cue'] = _clip_label(act_clip, act_idx)
                entry['actual_scene_at_cue'] = str(act_ed.get('scene_id') or '').strip() or None

            if not m['leading_word_verified']:
                entry['status'] = 'segment_not_leading_word'
                warnings.append(
                    f'{sid} 的出镜台词锚点 on_screen_cue={cue_text!r} 位于整段中后部且无词级首字时间戳（段起点 {t_cue:.3f}s），无法仅凭段起点确认首字对位，请实看核查。'
                )
            elif cw['uncertain']:
                entry['status'] = 'transition_window_uncertain'
                warnings.append(
                    f'{sid} 的出镜台词锚点 on_screen_cue={cue_text!r}（{t_cue:.3f}s）相邻转场未写明帧数/时长，清晰画面起点未确定，请实看核对。'
                )
            elif t_cue < cw['clear_start'] - tol_s:
                early_s = round(cw['clear_start'] - t_cue, 3)
                entry['status'] = 'misaligned_early' if tr_bound else 'misaligned_early_caption_proxy'
                entry['early_by_s'] = early_s
                act_desc = f'此时画面在 {entry.get("actual_shot_at_cue")}({entry.get("actual_scene_at_cue") or "未标场景"})' if entry.get('actual_shot_at_cue') else ''
                src_tag = '绑定转写' if tr_bound else '字幕代理(非实听)'
                warnings.append(
                    f'声画对位风险：{sid} 出镜句 {cue_text!r} 在 {t_cue:.3f}s 起声（{src_tag}），早于目标镜清晰画面窗起点 {cw["clear_start"]:.3f}s 约 {early_s:.3f}s'
                    f'{("，" + act_desc) if act_desc else ""}；请提前切入目标镜并实看首字与动作落点。'
                )
            elif t_cue > cw['clear_end'] + tol_s:
                late_s = round(t_cue - cw['clear_end'], 3)
                entry['status'] = 'misaligned_late' if tr_bound else 'misaligned_late_caption_proxy'
                entry['late_by_s'] = late_s
                src_tag = '绑定转写' if tr_bound else '字幕代理(非实听)'
                warnings.append(
                    f'声画对位风险：{sid} 出镜句 {cue_text!r} 在 {t_cue:.3f}s 起声（{src_tag}），晚于目标镜清晰画面窗终点 {cw["clear_end"]:.3f}s 约 {late_s:.3f}s；请核对切出时机。'
                )
            else:
                entry['status'] = 'timing_aligned_transcript' if tr_bound else 'aligned_caption_proxy_unverified_audio'
        cue_checks.append(entry)

    # Per-cue scene & next-cut locator map (auxiliary review locator; never claims visual/audio proof!)
    declared_cue_norms = {
        _norm_speech(c['on_screen_cue'])
        for c in cue_checks
        if c.get('on_screen_cue')
    }
    ev_source_map = 'bound_transcript' if tr_bound else 'caption_proxy'
    dialogue_cue_scene_map: list[dict[str, Any]] = []
    cross_scene_lead_advisories: list[dict[str, Any]] = []
    probe_cues = tr_items if tr_bound else cap_items
    for cue in probe_cues:
        raw_t = float(cue['start'])
        t_c = round(raw_t, 3)
        cue_txt = str(cue.get('text') or '').strip()[:32]
        act_idx, act_clip = _locate_active_clip(v1_clips, raw_t)
        if act_idx is None or act_clip is None:
            dialogue_cue_scene_map.append({
                'time_s': t_c,
                'text': cue_txt,
                'shot': None,
                'scene_id': None,
                'evidence_source': ev_source_map,
                'next_shot': None,
                'next_scene': None,
                'next_cut_s': None,
                'next_clear_s': None,
            })
            continue
        act_ed = act_clip.get('editorial') if isinstance(act_clip.get('editorial'), dict) else {}
        act_scene = str(act_ed.get('scene_id') or '').strip()
        nxt_shot = None
        nxt_scene = ''
        nxt_cut_s = None
        nxt_clear_s = None
        nxt_uncertain = False
        nxt_clip = None
        if act_idx + 1 < len(v1_clips):
            nxt_clip = v1_clips[act_idx + 1]
            nxt_ed = nxt_clip.get('editorial') if isinstance(nxt_clip.get('editorial'), dict) else {}
            nxt_shot = _clip_label(nxt_clip, act_idx + 1)
            nxt_scene = str(nxt_ed.get('scene_id') or '').strip()
            nxt_start = float(nxt_clip.get('start', 0.0))
            nxt_cut_s = round(nxt_start, 3)
            nxt_uncertain = bool(clear_wins[act_idx + 1]['uncertain'])
            nxt_clear_s = None if nxt_uncertain else round(clear_wins[act_idx + 1]['clear_start'], 3)
        row = {
            'time_s': t_c,
            'text': cue_txt,
            'shot': _clip_label(act_clip, act_idx),
            'scene_id': act_scene or None,
            'evidence_source': ev_source_map,
            'next_shot': nxt_shot,
            'next_scene': nxt_scene or None,
            'next_cut_s': nxt_cut_s,
            'next_clear_s': nxt_clear_s,
        }
        dialogue_cue_scene_map.append(row)

        cue_norm_row = _norm_speech(str(cue.get('text') or ''))
        already_declared = any(dn and dn in cue_norm_row for dn in declared_cue_norms)
        if not already_declared and nxt_clip is not None:
            nxt_start = float(nxt_clip.get('start', 0.0))
            if act_scene and nxt_scene and act_scene != nxt_scene and 0.05 < (nxt_start - raw_t) <= 2.5:
                act_mot = _clip_motivation_text(act_clip)
                nxt_mot = _clip_motivation_text(nxt_clip)
                if _AUDIO_LEAD_HINT_RE.search(act_mot) or _ON_CAMERA_SPEECH_HINT_RE.search(nxt_mot):
                    ref_target_s = nxt_start if nxt_uncertain else float(clear_wins[act_idx + 1]['clear_start'])
                    adv = {
                        'time_s': t_c,
                        'text': cue_txt,
                        'active_shot': row['shot'],
                        'active_scene': act_scene,
                        'next_shot': nxt_shot,
                        'next_scene': nxt_scene,
                        'next_cut_s': nxt_cut_s,
                        'next_clear_s': nxt_clear_s,
                        'lead_gap_s': round(ref_target_s - raw_t, 3),
                        'evidence_source': ev_source_map,
                        'listening_verified': False,
                        'basis': 'heuristic_locator_not_visual_proof',
                    }
                    cross_scene_lead_advisories.append(adv)

    if cross_scene_lead_advisories:
        first_adv = cross_scene_lead_advisories[0]
        src_desc = '绑定转写' if tr_bound else '字幕时间代理、非实听'
        target_ts = (
            f'{first_adv["next_clear_s"]:.2f}s 清晰切入'
            if first_adv.get('next_clear_s') is not None
            else f'{first_adv["next_cut_s"]:.2f}s 切入（转场清晰窗未明）'
        )
        warnings.append(
            f'跨场起声复查定位（{src_desc}，共 {len(cross_scene_lead_advisories)} 处，如 {first_adv["time_s"]:.2f}s「{first_adv["text"][:18]}」'
            f'起声时在 {first_adv["active_scene"]}，直到 {target_ts} {first_adv["next_scene"]}）：'
            '请实看确认该句是否应露脸/对位动作，勿将必须见人的对白误作跨场声桥。'
        )

    # Voice direction & audible voice-track listening reminders (even without required_speech!)
    import runtime_core as core
    probe_map = probes if isinstance(probes, dict) else {}
    audible_voice_tracks = [
        {
            'track': str(a.get('track') or 'voice'),
            'file': Path(str(a.get('path') or '')).name,
            'window': [round(float(a.get('start', 0.0)), 3), round(float(a.get('start', 0.0)) + float(a.get('duration', 0.0)), 3)],
        }
        for a in (plan.get('audio') or [])
        if isinstance(a, dict) and core.is_speech_audio_track(a)
    ]
    audible_voice_clips = [
        {
            'shot': _clip_label(c, idx),
            'window': [round(float(c.get('start', 0.0)), 3), round(float(c.get('start', 0.0)) + float(c.get('duration', 0.0)), 3)],
        }
        for idx, c in enumerate(v1_clips)
        if core.is_speech_video_clip(c, probe_map.get(c.get('path')))
    ]
    declared_voice_directions = [
        {
            'shot': _clip_label(c, idx),
            'voice_direction': str((c.get('editorial') or {}).get('voice_direction') or '').strip(),
        }
        for idx, c in enumerate(v1_clips)
        if isinstance(c.get('editorial'), dict) and str(c['editorial'].get('voice_direction') or '').strip()
    ]
    voice_review_required = bool(audible_voice_tracks or audible_voice_clips or declared_voice_directions)
    voice_casting_note = (
        '检测到可听人声/配音轨：音色是否符合人物身份与场景情绪、是否带播报/人机腔及口型自然度无法由机器判定，须分轨并入总混实听确认。'
        if voice_review_required else '本计划未检出可听独立人声轨。'
    )

    has_misalign = any(
        c['status'] in ('misaligned_early', 'misaligned_early_caption_proxy', 'misaligned_late', 'misaligned_late_caption_proxy')
        for c in cue_checks
    )
    status = 'attention' if (has_misalign or warnings) else ('ok_timing_proxy' if cue_checks else 'unverified_no_anchors')
    return {
        'status': status,
        'transcript_bound': tr_bound,
        'on_screen_cue_checks': cue_checks,
        'cross_scene_lead_advisories': cross_scene_lead_advisories,
        'dialogue_cue_scene_map': dialogue_cue_scene_map,
        'dialogue_cue_scene_map_count': len(dialogue_cue_scene_map),
        'voice_casting_review': {
            'required': voice_review_required,
            'audible_voice_tracks': audible_voice_tracks,
            'audible_voice_clips_count': len(audible_voice_clips),
            'declared_voice_directions': declared_voice_directions,
            'human_listening_status': 'unverified',
            'note': voice_casting_note,
        },
        'warnings': warnings,
        'limitation_note': '时码对位与跨场定位仅核验时间窗关系，不代表程序理解画面动作或已实听核验口型与音色情绪。',
    }


def analyze_export_observed_cuts(
    plan: dict[str, Any],
    v1_clips: list[dict[str, Any]],
    per_cut: list[dict[str, Any]],
    ai_residue_qc: dict[str, Any] | None,
) -> dict[str, Any]:
    """Reconcile export-observed cuts from media_qc.scan_ai_residue against main-track optical transitions."""
    if not isinstance(ai_residue_qc, dict) or ai_residue_qc.get('status') == 'not_applicable':
        return {
            'status': 'not_run',
            'sampled_at_native_fps': False,
            'scan_fps': None,
            'scanned_frames': 0,
            'cuts': [],
            'timeline_boundary_cuts': [],
            'inside_clip_cuts': [],
            'untransitioned_review_cuts': [],
            'warnings': [],
            'note': '未执行导出视频帧差扫描，无法核验成片实测跳变。',
        }

    scan_fps = float(ai_residue_qc.get('scan_fps') or (plan.get('canvas') or {}).get('fps') or 24.0)
    sampled_native = bool(ai_residue_qc.get('sampled_at_native_fps', False))
    scanned_frames = int(ai_residue_qc.get('scanned_frames') or 0)
    frame_tol = max(1.5 / max(1.0, scan_fps), 0.08)

    fps_plan = float((plan.get('canvas') or {}).get('fps') or scan_fps or 24.0)

    per_cut_by_time = {
        round(float(item['time']), 3): item
        for item in (per_cut or [])
        if isinstance(item, dict) and 'time' in item
    }
    boundary_meta: list[dict[str, Any]] = []
    for idx in range(1, len(v1_clips)):
        prev_c = v1_clips[idx - 1]
        curr_c = v1_clips[idx]
        t_cut = round(float(curr_c.get('start', 0.0)), 3)
        pc = per_cut_by_time.get(t_cut) or {}
        means = set(pc.get('means') or [])
        has_optical = bool(means & _OPTICAL_TRANSITION_MEANS)
        mot = f'{_clip_motivation_text(prev_c)} {_clip_motivation_text(curr_c)}'
        intentional_hard = bool(_INTENTIONAL_HARD_CUT_RE.search(mot))
        boundary_meta.append({
            'cut_index': idx,
            'time_s': t_cut,
            'prev_shot': _clip_label(prev_c, idx - 1),
            'curr_shot': _clip_label(curr_c, idx),
            'same_source_file': str(prev_c.get('path') or '') == str(curr_c.get('path') or ''),
            'means': sorted(means),
            'has_optical_transition': has_optical,
            'masked_by_carried_element': (not has_optical) and ('carried_element' in means),
            'intentional_hard_cut': intentional_hard,
        })

    # Active optical transition spans (so dissolve midpoints aren't misclassified as inside-clip hard cuts)
    optical_spans: list[tuple[float, float]] = []
    for i, clip in enumerate(v1_clips):
        tr = clip.get('transition')
        if not tr:
            continue
        dur_s, _ = _transition_duration_s(tr, fps_plan)
        if dur_s <= 0.0:
            dur_s = 0.25
        edge = (tr.get('edge') if isinstance(tr, dict) else None) or ('in' if i > 0 else 'out')
        align = (tr.get('align') if isinstance(tr, dict) else None) or 'center'
        t_b = float(clip.get('start', 0.0)) if edge == 'in' else (float(clip.get('start', 0.0)) + float(clip.get('duration', 0.0)))
        if align == 'center':
            optical_spans.append((t_b - dur_s * 0.5 - 0.04, t_b + dur_s * 0.5 + 0.04))
        elif align == 'start':
            optical_spans.append((t_b - 0.04, t_b + dur_s + 0.04))
        else:
            optical_spans.append((t_b - dur_s - 0.04, t_b + 0.04))

    impact_spans = [
        (float(w['start']) - 0.12, float(w['end']) + 0.12)
        for w in (plan.get('impact_flash_windows') or [])
        if isinstance(w, dict) and 'start' in w and 'end' in w
    ]

    all_cuts: list[dict[str, Any]] = []
    timeline_cuts: list[dict[str, Any]] = []
    inside_cuts: list[dict[str, Any]] = []
    review_cuts: list[dict[str, Any]] = []

    for ic in (ai_residue_qc.get('internal_cuts') or []):
        if not isinstance(ic, dict) or ic.get('time_s') is None:
            continue
        t_obs = round(float(ic['time_s']), 3)
        diff_val = round(float(ic.get('diff') or 0.0), 2)
        fr_idx = int(ic.get('frame') or 0)
        in_impact = any(lo <= t_obs <= hi for lo, hi in impact_spans)

        matched_b = min(
            (b for b in boundary_meta if abs(b['time_s'] - t_obs) <= frame_tol),
            key=lambda b: abs(b['time_s'] - t_obs),
            default=None,
        )
        if matched_b is not None:
            needs_rev = (not matched_b['has_optical_transition']) and (not in_impact) and (not matched_b['intentional_hard_cut'])
            rec = {
                'kind': 'timeline_boundary',
                'time_s': t_obs,
                'boundary_time_s': matched_b['time_s'],
                'frame': fr_idx,
                'diff': diff_val,
                'prev_shot': matched_b['prev_shot'],
                'curr_shot': matched_b['curr_shot'],
                'same_source_file': matched_b['same_source_file'],
                'plan_means': matched_b['means'],
                'has_optical_transition': matched_b['has_optical_transition'],
                'masked_by_carried_element': matched_b['masked_by_carried_element'],
                'in_impact_flash_window': in_impact,
                'intentional_hard_cut': matched_b['intentional_hard_cut'],
                'needs_transition_review': needs_rev,
            }
            timeline_cuts.append(rec)
        else:
            in_opt = any(lo <= t_obs <= hi for lo, hi in optical_spans)
            act_idx, act_clip = _locate_active_clip(v1_clips, t_obs)
            act_shot = _clip_label(act_clip, act_idx) if (act_clip is not None and act_idx is not None) else 'unknown'
            act_mot = _clip_motivation_text(act_clip) if act_clip is not None else ''
            intentional_hard = bool(_INTENTIONAL_HARD_CUT_RE.search(act_mot))
            needs_rev = (not in_opt) and (not in_impact) and (not intentional_hard)
            rec = {
                'kind': 'inside_clip',
                'time_s': t_obs,
                'frame': fr_idx,
                'diff': diff_val,
                'shot': act_shot,
                'clip_index': act_idx,
                'in_optical_transition': in_opt,
                'in_impact_flash_window': in_impact,
                'intentional_hard_cut': intentional_hard,
                'needs_transition_review': needs_rev,
            }
            inside_cuts.append(rec)

        all_cuts.append(rec)
        if rec['needs_transition_review']:
            review_cuts.append(rec)

    warnings: list[str] = []
    if review_cuts:
        # Deliberately avoid substrings 'hard cut', 'cut-boundary', 'cut_jump' so finalize_delivery
        # never auto-skips these export-observed transition reviews under legacy is_cut_attn matching.
        samples = ', '.join(
            f'{c["time_s"]:.2f}s({"源片内" if c["kind"] == "inside_clip" else "切点"},diff={c["diff"]:.1f})'
            for c in review_cuts[:6]
        )
        warnings.append(
            f'成片实测检出 {len(review_cuts)} 处无光学转场跳变（{samples}），'
            '须复核是否为有意切镜或补齐转场过渡（角标叠层、常驻字幕与同源切片不遮蔽成片跳变）。'
        )
    if not sampled_native and scanned_frames > 0:
        sampling_note = f'已按降采样 {scan_fps:.2f}fps 扫描 {scanned_frames} 帧（长片未逐原帧扫描，极短切点可能遗漏）。'
    else:
        sampling_note = f'已按原帧率 {scan_fps:.2f}fps 扫描 {scanned_frames} 帧。'

    return {
        'status': 'attention' if review_cuts else 'ok',
        'sampled_at_native_fps': sampled_native,
        'scan_fps': round(scan_fps, 3),
        'scanned_frames': scanned_frames,
        'cuts': all_cuts,
        'timeline_boundary_cuts': timeline_cuts,
        'inside_clip_cuts': inside_cuts,
        'untransitioned_review_cuts': review_cuts,
        'warnings': warnings,
        'note': sampling_note,
    }


def _is_ambience_audio_item(item: dict[str, Any]) -> bool:
    if not isinstance(item, dict) or float(item.get('volume', 1.0)) <= 0.0:
        return False
    track = str(item.get('track') or '').strip()
    if not track:
        return False
    if _AMBIENCE_TRACK_EXCLUDE_RE.search(track):
        return False
    return bool(_AMBIENCE_TRACK_INCLUDE_RE.search(track))


def _verify_adjacent_cycles(x: np.ndarray, period_samples: int) -> tuple[int, float, float]:
    """Verify >=3 consecutive cycles with micro-shift +-2 sample alignment; return (cycles, min_corr, median_corr)."""
    n = len(x)
    max_cycles = min(8, n // period_samples)
    if max_cycles < 3:
        return max_cycles, 0.0, 0.0
    pair_corrs: list[float] = []
    for c_idx in range(max_cycles - 1):
        s0 = c_idx * period_samples
        s1 = (c_idx + 1) * period_samples
        a = x[s0:s0 + period_samples]
        a_norm = float(np.linalg.norm(a))
        if a_norm <= 1e-12:
            pair_corrs.append(0.0)
            continue
        best = -1.0
        for shift in (-2, -1, 0, 1, 2):
            b0 = s1 + shift
            b1 = b0 + period_samples
            if b0 < 0 or b1 > n:
                continue
            b = x[b0:b1]
            b_norm = float(np.linalg.norm(b))
            if b_norm <= 1e-12:
                continue
            corr = float(np.dot(a, b) / (a_norm * b_norm))
            if corr > best:
                best = corr
        pair_corrs.append(best)
    if len(pair_corrs) < 2:
        return max_cycles, 0.0, 0.0
    # Find longest run of consecutive pairs >= 0.90
    best_run: list[float] = []
    cur_run: list[float] = []
    for val in pair_corrs:
        if val >= 0.90:
            cur_run.append(val)
            if len(cur_run) > len(best_run):
                best_run = list(cur_run)
        else:
            cur_run = []
    if len(best_run) >= 2:
        return len(best_run) + 1, round(min(best_run), 4), round(float(np.median(best_run)), 4)
    return max_cycles, round(min(pair_corrs), 4), round(float(np.median(pair_corrs)), 4)


def analyze_ambience_loop_qc(
    plan: dict[str, Any],
    probes: dict[str, Any] | None = None,
    *,
    export_probe: dict[str, Any] | None = None,
    sr: int = 4000,
    max_analyze_s: float = 120.0,
) -> dict[str, Any]:
    """Detect repeated waveform periodicity (0.7-10s, >=3 consecutive cycles) on dedicated ambience tracks."""
    _ = probes
    export_cfg = plan.get('export') if isinstance(plan.get('export'), dict) else {}
    export_audio_enabled = (export_cfg.get('audio', True) is not False) and (
        (export_probe or {}).get('has_audio', True) is not False
    )
    if not export_audio_enabled:
        return {
            'status': 'not_applicable',
            'checked_tracks': 0,
            'flagged_tracks': [],
            'tracks': [],
            'warnings': [],
            'note': '当前导出未启用音频，不适用环境声循环检测。',
        }

    audios = [a for a in (plan.get('audio') or []) if isinstance(a, dict)]
    candidates = [a for a in audios if _is_ambience_audio_item(a)]
    if not candidates:
        has_any_audio = bool(audios) or bool((export_probe or {}).get('has_audio'))
        return {
            'status': 'no_dedicated_ambience_track' if has_any_audio else 'not_applicable',
            'checked_tracks': 0,
            'flagged_tracks': [],
            'tracks': [],
            'warnings': [],
            'note': (
                '未检出独立环境声轨（可能为预混或原片同期声），程序未对总混做循环分析，仍须分轨与总混实听确认无重复底噪。'
                if has_any_audio else '计划未含音轨，不适用环境声循环检测。'
            ),
        }

    import editorial_ops

    track_reports: list[dict[str, Any]] = []
    flagged: list[dict[str, Any]] = []
    warnings: list[str] = []
    decode_errors = 0

    for idx, item in enumerate(candidates):
        ap = str(item.get('path') or '')
        fname = Path(ap).name if ap else f'ambience[{idx}]'
        tr_name = str(item.get('track') or 'ambience')
        start_tl = round(float(item.get('start', 0.0)), 3)
        dur_tl = round(float(item.get('duration', 0.0)), 3)
        speed = max(0.05, float(item.get('speed', 1.0)))
        src_in = max(0.0, float(item.get('source_in', 0.0)))
        src_span = dur_tl * speed
        decode_src_s = min(src_span, float(max_analyze_s))

        base_rec: dict[str, Any] = {
            'track': tr_name,
            'file': fname,
            'timeline_window': [start_tl, round(start_tl + dur_tl, 3)],
            'source_in_s': round(src_in, 3),
            'speed': round(speed, 4),
            'requested_src_s': round(src_span, 3),
        }
        if src_span < 2.2:
            track_reports.append({**base_rec, 'status': 'too_short', 'analyzed_src_s': 0.0, 'coverage_ratio': 0.0})
            continue

        try:
            arr = editorial_ops._decode_mono_audio(ap, decode_src_s, sr=sr, start_s=src_in)
        except Exception as exc:
            decode_errors += 1
            err_msg = f'环境声轨 {tr_name}({fname}) 解码读取失败（{type(exc).__name__}），循环检测未核，请实听复查。'
            warnings.append(err_msg)
            track_reports.append({
                **base_rec,
                'status': 'unverified_decode_error',
                'error': type(exc).__name__,
                'analyzed_src_s': 0.0,
                'coverage_ratio': 0.0,
            })
            continue

        n = len(arr)
        actual_src_s = round(n / float(sr), 3)
        cov = round(min(1.0, actual_src_s / max(1e-6, src_span)), 4)
        base_rec['analyzed_src_s'] = actual_src_s
        base_rec['coverage_ratio'] = cov

        if n < int(round(2.1 * sr)):
            track_reports.append({**base_rec, 'status': 'too_short'})
            continue

        x = arr - float(np.mean(arr))
        rms = float(np.sqrt(np.mean(x * x)))
        if rms < 1e-4 or float(np.std(x)) < 1e-4:
            track_reports.append({**base_rec, 'status': 'near_silent_skipped', 'rms': round(rms, 6)})
            continue

        k_min = max(1, int(round(0.7 * sr)))
        k_max = min(int(round(10.0 * sr)), n // 3)
        if k_max <= k_min:
            track_reports.append({**base_rec, 'status': 'too_short'})
            continue

        nfft = 1 << (2 * n - 1).bit_length()
        spec = np.fft.rfft(x, n=nfft)
        ac = np.fft.irfft(spec.real * spec.real + spec.imag * spec.imag, n=nfft)[:n]
        cs = np.concatenate(([0.0], np.cumsum(x * x)))
        ks = np.arange(k_min, k_max + 1)
        denom = np.sqrt(np.maximum(cs[n - ks] * (cs[n] - cs[ks]), 1e-24))
        scores = ac[ks] / denom

        bg_p75 = float(np.percentile(np.abs(scores), 75))
        if bg_p75 > 0.45:
            track_reports.append({
                **base_rec,
                'status': 'stationary_tone_skipped',
                'bg_p75_abs_corr': round(bg_p75, 4),
            })
            continue

        # Additional flat-envelope check for pure/constant synthetic hums.
        win_env = max(16, int(round(0.025 * sr)))
        n_env = n // win_env
        if n_env >= 20 and bg_p75 > 0.20:
            env = np.sqrt(np.mean(x[:n_env * win_env].reshape(n_env, win_env) ** 2, axis=1))
            env_mean = float(np.mean(env))
            if env_mean > 1e-6 and (float(np.std(env)) / env_mean) < 0.03 and float(np.percentile(np.abs(scores), 90)) > 0.55:
                track_reports.append({
                    **base_rec,
                    'status': 'stationary_tone_skipped',
                    'bg_p75_abs_corr': round(bg_p75, 4),
                })
                continue

        # Locate contiguous candidate regions above threshold and pick shortest verified period.
        high_mask = (scores >= 0.90) & ((scores - bg_p75) >= 0.50)
        peak_lags: list[tuple[int, float]] = []
        if np.any(high_mask):
            idxs = np.flatnonzero(high_mask)
            splits = np.where(np.diff(idxs) > max(4, int(round(0.05 * sr))))[0] + 1
            for group in np.split(idxs, splits):
                best_pos = int(group[int(np.argmax(scores[group]))])
                peak_lags.append((int(ks[best_pos]), float(scores[best_pos])))

        detected: dict[str, Any] | None = None
        for k_cand, peak_val in peak_lags[:12]:
            cycles, min_adj, med_adj = _verify_adjacent_cycles(x, k_cand)
            if cycles >= 3 and min_adj >= 0.90 and med_adj >= 0.88:
                src_period_s = round(k_cand / float(sr), 3)
                tl_period_s = round(src_period_s / speed, 3)
                detected = {
                    **base_rec,
                    'status': 'loop_detected',
                    'period_s': tl_period_s,
                    'source_period_s': src_period_s,
                    'autocorr_peak': round(peak_val, 4),
                    'adjacent_cycle_corr_min': min_adj,
                    'adjacent_cycle_corr_median': med_adj,
                    'cycles_observed': cycles,
                    'bg_p75_abs_corr': round(bg_p75, 4),
                    'note': '仅代表分轨波形自相关周期重复，不代表自动识别出笑声或具体人声，须单轨并入总混实听确认。',
                }
                break

        if detected is not None:
            track_reports.append(detected)
            flagged.append(detected)
            warnings.append(
                f'环境声循环风险：轨道 {tr_name}({fname}, {start_tl:.2f}–{start_tl + dur_tl:.2f}s) '
                f'检出约 {detected["period_s"]:.2f}s 周期波形高度重复（自相关 {detected["autocorr_peak"]:.3f}，'
                f'连续 {detected["cycles_observed"]} 周期最小相邻相关 {detected["adjacent_cycle_corr_min"]:.3f}）；'
                '仅代表分轨波形周期重复，不代表识别出特定语义声源，请分轨与总混实听确认是否替换为一次性自然环境声。'
            )
        else:
            max_idx = int(np.argmax(scores))
            track_reports.append({
                **base_rec,
                'status': 'ok',
                'max_autocorr': round(float(scores[max_idx]), 4),
                'max_lag_s': round(float(ks[max_idx]) / float(sr) / speed, 3),
                'bg_p75_abs_corr': round(bg_p75, 4),
            })

    if flagged:
        status = 'attention'
    elif decode_errors:
        status = 'unverified_error'
    else:
        status = 'ok'

    return {
        'status': status,
        'checked_tracks': len(candidates),
        'flagged_tracks': flagged,
        'tracks': track_reports,
        'warnings': warnings,
        'note': '环境声循环检测仅基于独立环境声轨的 4kHz 单声道波形自相关，不替代单轨与总混实听，也不声称识别声音语义。',
    }


def build_revision_review(
    plan: dict[str, Any],
    v1_clips: list[dict[str, Any]],
    probes: dict[str, Any] | None = None,
    *,
    plan_path: str | Path | None = None,
    profile_name: str | None = None,
    verified_transcript: dict[str, Any] | None = None,
    connection_qc: dict[str, Any] | None = None,
    caption_qc: dict[str, Any] | None = None,
    ambience_loop_qc: dict[str, Any] | None = None,
    has_export: bool = False,
) -> dict[str, Any]:
    """Assemble the unified 7-pass revision review attached to creative_review."""
    fps = float((plan.get('canvas') or {}).get('fps') or 24.0)
    history = collect_revision_history(plan, plan_path=plan_path)
    shot_density = analyze_shot_density_and_motion(plan, v1_clips, probes, profile_name=profile_name)
    av_align = analyze_av_alignment(
        plan, v1_clips, probes,
        verified_transcript=verified_transcript,
        fps=fps,
    )

    exp_cuts = (
        connection_qc.get('export_observed_cuts')
        if isinstance(connection_qc, dict) and isinstance(connection_qc.get('export_observed_cuts'), dict)
        else None
    )
    if not has_export or exp_cuts is None:
        exp_cuts_summary: dict[str, Any] = {
            'status': 'not_run',
            'untransitioned_count': 0,
            'times_s': [],
        }
    else:
        rev_c = exp_cuts.get('untransitioned_review_cuts') or []
        exp_cuts_summary = {
            'status': exp_cuts.get('status', 'ok'),
            'untransitioned_count': len(rev_c),
            'times_s': [c['time_s'] for c in rev_c[:12]],
            'sampled_at_native_fps': bool(exp_cuts.get('sampled_at_native_fps', False)),
        }

    if not has_export and ambience_loop_qc is None:
        amb_summary: dict[str, Any] = {'status': 'not_run', 'flagged_count': 0}
    elif isinstance(ambience_loop_qc, dict):
        fl = ambience_loop_qc.get('flagged_tracks') or []
        amb_summary = {
            'status': ambience_loop_qc.get('status', 'not_run'),
            'checked_tracks': int(ambience_loop_qc.get('checked_tracks') or 0),
            'flagged_count': len(fl),
            'flagged_periods_s': [t.get('period_s') for t in fl[:6]],
        }
    else:
        amb_summary = {'status': 'not_run', 'flagged_count': 0}

    # Aggregate attention warnings & hard blockers
    hard_blockers = list(shot_density['hard_blockers'])
    warnings: list[str] = []
    warnings.extend(shot_density['warnings'])
    warnings.extend(av_align['warnings'])
    if isinstance(exp_cuts, dict):
        warnings.extend(exp_cuts.get('warnings') or [])
    if isinstance(ambience_loop_qc, dict):
        warnings.extend(ambience_loop_qc.get('warnings') or [])
    for item in history['declared_revision_checks']:
        warnings.append(format_revision_check_warning(item))
    for pi in history['same_dir_prior_issues']:
        warnings.append(f'{PRIOR_FEEDBACK_ATTENTION_PREFIX}{pi["outcome"]}）：{pi["observation"][:100]}')
    warnings = list(dict.fromkeys(warnings))

    # Build compact 7-pass status table (subjective passes always keep unverified human status)
    cap_punct_advisories = []
    if isinstance(caption_qc, dict):
        if caption_qc.get('trailing_period_count'):
            cap_punct_advisories.append(f'句末句号 {caption_qc["trailing_period_count"]} 条')
        if caption_qc.get('excess_punctuation_count'):
            cap_punct_advisories.append(f'多标点字幕 {caption_qc["excess_punctuation_count"]} 条')

    seven_passes = [
        {
            'id': 'narrative_emotion',
            'title': SEVEN_PASS_SPECS[0][1],
            'machine_status': 'unverified_subjective',
            'human_status': 'unverified',
            'focus': SEVEN_PASS_SPECS[0][2],
        },
        {
            'id': 'shot_density_motion',
            'title': SEVEN_PASS_SPECS[1][1],
            'machine_status': shot_density['status'],
            'human_status': 'unverified',
            'focus': SEVEN_PASS_SPECS[1][2],
            'findings_count': len(shot_density['action_beat_still_conflicts']) + len(shot_density['body_still_clips']) + len(shot_density['long_hold_density_risks']),
        },
        {
            'id': 'continuity',
            'title': SEVEN_PASS_SPECS[2][1],
            'machine_status': 'unverified_subjective',
            'human_status': 'unverified',
            'focus': SEVEN_PASS_SPECS[2][2],
        },
        {
            'id': 'av_alignment',
            'title': SEVEN_PASS_SPECS[3][1],
            'machine_status': av_align['status'],
            'human_status': 'unverified',
            'focus': SEVEN_PASS_SPECS[3][2],
            'findings_count': len(av_align['warnings']),
        },
        {
            'id': 'cuts_transitions',
            'title': SEVEN_PASS_SPECS[4][1],
            'machine_status': exp_cuts_summary['status'],
            'human_status': 'unverified',
            'focus': SEVEN_PASS_SPECS[4][2],
            'findings_count': exp_cuts_summary['untransitioned_count'],
        },
        {
            'id': 'audio_voice_mix',
            'title': SEVEN_PASS_SPECS[5][1],
            'machine_status': amb_summary['status'],
            'human_status': 'unverified',
            'focus': SEVEN_PASS_SPECS[5][2],
            'findings_count': amb_summary['flagged_count'],
        },
        {
            'id': 'final_playback_history',
            'title': SEVEN_PASS_SPECS[6][1],
            'machine_status': 'attention' if (history['declared_revision_checks'] or history['same_dir_prior_issues']) else 'unverified_human_required',
            'human_status': 'unverified',
            'focus': SEVEN_PASS_SPECS[6][2],
            'declared_checks_count': len(history['declared_revision_checks']),
            'same_dir_prior_issues_count': len(history['same_dir_prior_issues']),
            **({'caption_punctuation_notes': cap_punct_advisories} if cap_punct_advisories else {}),
        },
    ]

    overall_status = 'blocked' if hard_blockers else ('attention' if warnings else 'review_required')
    return {
        'schema': REVISION_REVIEW_SCHEMA,
        'status': overall_status,
        'seven_passes': seven_passes,
        'shot_density_motion': shot_density,
        'av_alignment': av_align,
        'export_observed_cuts_summary': exp_cuts_summary,
        'ambience_loop_summary': amb_summary,
        'revision_history': history,
        'hard_blockers': hard_blockers,
        'warnings': warnings,
    }
