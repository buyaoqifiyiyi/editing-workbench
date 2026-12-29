#!/usr/bin/env python3
"""Model-specific real-generation feedback library (SQLite, privacy-sanitized, evidence-graded).

Design guarantees:
- Backward-compatible with legacy ``prompt_cases`` SQLite tables via lossless ``ALTER TABLE`` migration.
- Legacy rows are permanently labeled ``legacy_unverified`` and never promoted to verified successes.
- ``query_cases`` is strictly read-only: never creates a missing DB file and degrades safely on corrupt DB/JSON.
- Strict four-tier evidence separation: observed issues, verified post-generation successes,
  unverified hypotheses (demoted when lacking real generation verification), and failed actions.
- Privacy-sanitized storage: never stores raw prompts, URLs, local paths, secrets/tokens, emails, or quoted dialogue.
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

# ---------------------------------------------------------------------------
# Structured issue whitelist & privacy redaction patterns
# ---------------------------------------------------------------------------
OBSERVED_ISSUE_CODES: frozenset[str] = frozenset({
    'freeze_stall',
    'hard_cut',
    'no_recoil_slide',
    'duplicate_prop_asset',
    'handedness_flip',
    'trajectory_conflict',
    'identity_drift',
    'pacing_drag',
    'lighting_mismatch',
    'text_corruption',
    'composition_break',
    'camera_drift',
    'audio_bleed',
    'physics_break',
    'artifact_flicker',
    'anatomy_distortion',
    'style_drift',
    'ref_slot_conflict',
    'other_issue',
})

_ISSUE_CODE_ALIASES: dict[str, str] = {
    'freeze': 'freeze_stall',
    'stall': 'freeze_stall',
    'character_freeze': 'freeze_stall',
    'cut': 'hard_cut',
    'jump_cut': 'hard_cut',
    'unexpected_cut': 'hard_cut',
    'no_recoil': 'no_recoil_slide',
    'slide_missing': 'no_recoil_slide',
    'duplicate_prop': 'duplicate_prop_asset',
    'extra_prop': 'duplicate_prop_asset',
    'handedness_drift': 'handedness_flip',
    'hand_flip': 'handedness_flip',
    'direction_drift': 'trajectory_conflict',
    'direction_flip': 'trajectory_conflict',
    'camera_conflict': 'camera_drift',
    'face_drift': 'identity_drift',
    'character_drift': 'identity_drift',
    'text_garble': 'text_corruption',
    'garbled_text': 'text_corruption',
    'bad_text': 'text_corruption',
    'flicker': 'artifact_flicker',
    'issue': 'other_issue',
}

_URL_RE = re.compile(
    r'(?:https?://\S+|ftp://\S+|file://\S+|data:[^\s,;]+|\bwww\.[^\s,;]+)',
    re.IGNORECASE,
)
_LOCAL_PATH_RE = re.compile(
    r'(?:[A-Za-z]:[\\/][^\s"\'<>|]+|\\\\[^\s"\'<>|]+|/(?:Users|home|var|opt|tmp|etc|mnt|Volumes)/\S+)',
    re.IGNORECASE,
)
_SECRET_TOKEN_RE = re.compile(
    r'(?:'
    r'\bsk-[A-Za-z0-9_-]{6,}'
    r'|\bpk-[A-Za-z0-9_-]{6,}'
    r'|\bgh[pousr]_[A-Za-z0-9]{10,}'
    r'|\bAKIA[0-9A-Z]{16}\b'
    r'|\bAIza[0-9A-Za-z_-]{16,}'
    r'|\bxox[baprs]-[A-Za-z0-9-]{8,}'
    r'|\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]{6,}'
    r'|\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|secret[_-]?key|client[_-]?secret|sig|signature|token|password|passwd|pwd|auth(?:orization)?|cookie)\s*[:=]\s*[^\s,;\'"&]+'
    r')',
    re.IGNORECASE,
)
_EMAIL_RE = re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b')
_QUOTED_TEXT_RE = re.compile(
    r'[“"]([^”"\n]{1,240})[”"]|「([^」\n]{1,240})」|『([^』\n]{1,240})』|\'([^\'\n]{4,240})\'',
)

_MIGRATION_COLUMNS: tuple[tuple[str, str], ...] = (
    ('submodel', "TEXT NOT NULL DEFAULT ''"),
    ('verification_level', "TEXT NOT NULL DEFAULT 'legacy_unverified'"),
    ('verified_success_actions_json', "TEXT NOT NULL DEFAULT '[]'"),
    ('unverified_hypotheses_json', "TEXT NOT NULL DEFAULT '[]'"),
    ('failed_actions_json', "TEXT NOT NULL DEFAULT '[]'"),
    ('evidence_summary_json', "TEXT NOT NULL DEFAULT '{}'"),
)

_RECOMMENDATION_GUARDS: dict[str, str] = {
    'verified_after_generation': (
        'verified_after_generation: backed by post-generation review or local media evidence; '
        'still confirm fit with current prompt, model version, and assets.'
    ),
    'observed_unverified': (
        'unverified_hypothesis_only: not verified after real generation; '
        'treat as hypothesis only and do not cite as proven success.'
    ),
    'failed_experiment': (
        'failed_experiment_warning: recorded as a failed generation attempt; '
        'use as a negative pitfall warning rather than a proven recipe.'
    ),
    'legacy_unverified': (
        'legacy_unverified: migrated from legacy schema without post-generation verification metadata; '
        'do not treat as verified success.'
    ),
}


# ---------------------------------------------------------------------------
# Path, identity, and sanitization helpers
# ---------------------------------------------------------------------------
def _default_cases_db_path(engine_dir: str | Path | None = None) -> Path:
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


def _resolve_identity(model: str | None, submodel: str | None = None) -> dict[str, Any]:
    """Delegate model identity normalization to prompt_optimizer with a safe local fallback."""
    try:
        import prompt_optimizer
        if hasattr(prompt_optimizer, 'resolve_model_identity'):
            return prompt_optimizer.resolve_model_identity(model, submodel)
    except Exception:
        pass
    raw = str(model or '').strip()
    low = raw.lower()
    sub = str(submodel or '').strip().lower() or None
    family = 'unknown'
    for fam in (
        'seedance', 'omni', 'veo', 'kling', 'happywan', 'wan', 'sora', 'runway', 'hailuo',
        'vidu', 'luma', 'pixverse', 'midjourney', 'nano3', 'seedream', 'qwen_image', 'gpt_image', 'flux',
    ):
        if fam in low:
            family = fam
            break
    if family == 'unknown' and (low in ('mj',) or low.startswith('niji')):
        family = 'midjourney'
    return {
        'raw_model': raw or None,
        'model_version': raw or family,
        'model_family': family,
        'submodel': sub,
    }


def _sanitize_case_text(text: str, max_len: int = 120) -> str:
    """Strip URLs, local paths, secrets/tokens, emails, and quoted dialogue before persistence."""
    s = str(text or '').strip()
    if not s:
        return ''
    s = _URL_RE.sub('[redacted_url]', s)
    s = _LOCAL_PATH_RE.sub('[redacted_path]', s)
    s = _SECRET_TOKEN_RE.sub('[redacted_secret]', s)
    s = _EMAIL_RE.sub('[redacted_email]', s)
    s = _QUOTED_TEXT_RE.sub('[redacted_quote]', s)
    s = re.sub(r'\s+', ' ', s).strip()
    limit = max(1, int(max_len))
    return s[:limit]


def _sanitize_tag(value: Any, *, max_len: int = 48, default: str = 'unspecified') -> str:
    s = _sanitize_case_text(str(value or ''), max_len=max_len).lower()
    s = re.sub(r'\[redacted_[a-z]+\]', '', s)
    s = re.sub(r'[^a-z0-9_\u4e00-\u9fff-]+', '_', s).strip('_')
    return s[:max_len] or default


def _normalize_issue_code(raw_code: Any) -> str:
    """Map observed issue code to strict whitelist; unknown/unsafe codes normalize to other_issue."""
    raw = str(raw_code or '').strip()
    if not raw:
        return ''
    cleaned = _sanitize_case_text(raw, max_len=64).lower()
    if '[redacted_' in cleaned:
        return 'other_issue'
    token = re.sub(r'[\s-]+', '_', cleaned)
    token = re.sub(r'[^a-z0-9_]', '', token).strip('_')
    if not token:
        return 'other_issue'
    if token in OBSERVED_ISSUE_CODES:
        return token
    mapped = _ISSUE_CODE_ALIASES.get(token)
    if mapped in OBSERVED_ISSUE_CODES:
        return mapped
    return 'other_issue'


def _sanitize_action_list(items: Any, *, max_items: int = 8, max_len: int = 120) -> list[str]:
    if not isinstance(items, (list, tuple)):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        s = _sanitize_case_text(str(item or ''), max_len=max_len)
        if not s:
            continue
        if s not in seen:
            seen.add(s)
            out.append(s)
        if len(out) >= max_items:
            break
    return out


def _is_remote_ref(val: Any) -> bool:
    s = str(val or '').strip().lower()
    return s.startswith(('http://', 'https://', 'ftp://', 'data:', 'file://'))


def _summarize_local_evidence(evidence: Any) -> tuple[bool, dict[str, Any]]:
    """Extract privacy-safe evidence metadata and verify whether real local evidence is present."""
    if not isinstance(evidence, dict) or not evidence:
        return False, {}

    summary: dict[str, Any] = {}
    has_local = False

    kind = str(evidence.get('kind') or '').strip().lower()
    if kind in ('video', 'image', 'audio', 'frames', 'contact_sheet'):
        summary['kind'] = kind
        has_local = True

    media_val = evidence.get('media') or evidence.get('media_path') or evidence.get('file')
    if isinstance(media_val, (str, Path)) and str(media_val).strip():
        media_str = str(media_val).strip()
        if not _is_remote_ref(media_str):
            ext = Path(media_str).suffix.lower()
            summary['has_local_media'] = True
            if ext and len(ext) <= 10:
                summary['media_ext'] = ext
            has_local = True

    if evidence.get('media_name') and not _is_remote_ref(evidence.get('media_name')):
        ext = Path(str(evidence.get('media_name'))).suffix.lower()
        summary['has_local_media'] = True
        if ext and len(ext) <= 10:
            summary['media_ext'] = ext
        has_local = True

    if evidence.get('capability_level'):
        summary['capability_level'] = _sanitize_tag(evidence.get('capability_level'), max_len=32, default='approximation')
        has_local = True

    for num_key in ('duration_s', 'scanned_frames', 'width', 'height'):
        val = evidence.get(num_key)
        if isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0:
            summary[num_key] = round(float(val), 3) if isinstance(val, float) else int(val)
            has_local = True

    if isinstance(evidence.get('low_motion_windows'), list):
        summary['low_motion_window_count'] = len(evidence['low_motion_windows'])
        has_local = True
    if isinstance(evidence.get('visual_jump_clues'), list):
        summary['visual_jump_clue_count'] = len(evidence['visual_jump_clues'])
        has_local = True
    if evidence.get('verified_by_human') is True or evidence.get('visual_review') is True:
        summary['human_visual_review'] = True
        has_local = True

    return has_local, summary


def _safe_json_list(raw: Any) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw) if isinstance(raw, (str, bytes, bytearray)) else raw
    except Exception:
        return []
    if not isinstance(parsed, list):
        return []
    return [str(x) for x in parsed if str(x or '').strip()]


def _safe_json_dict(raw: Any) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw) if isinstance(raw, (str, bytes, bytearray)) else raw
    except Exception:
        return {}
    return parsed if isinstance(parsed, dict) else {}


# ---------------------------------------------------------------------------
# Schema initialization & lossless migration
# ---------------------------------------------------------------------------
def _init_and_migrate_db(conn: sqlite3.Connection) -> None:
    conn.execute(
        '''
        CREATE TABLE IF NOT EXISTS prompt_cases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fingerprint TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            model_version TEXT NOT NULL,
            model_family TEXT NOT NULL,
            submodel TEXT NOT NULL DEFAULT '',
            generation_mode TEXT NOT NULL,
            medium TEXT NOT NULL,
            genre TEXT NOT NULL,
            outcome TEXT NOT NULL,
            verification_level TEXT NOT NULL DEFAULT 'legacy_unverified',
            topics_json TEXT NOT NULL,
            issue_codes_json TEXT NOT NULL,
            verified_actions_json TEXT NOT NULL,
            verified_success_actions_json TEXT NOT NULL DEFAULT '[]',
            unverified_hypotheses_json TEXT NOT NULL DEFAULT '[]',
            failed_actions_json TEXT NOT NULL DEFAULT '[]',
            evidence_summary_json TEXT NOT NULL DEFAULT '{}',
            source_summary TEXT NOT NULL
        )
        '''
    )
    existing_cols = {
        str(row[1]).lower()
        for row in conn.execute('PRAGMA table_info(prompt_cases)').fetchall()
    }
    added_any = False
    for col_name, col_ddl in _MIGRATION_COLUMNS:
        if col_name.lower() not in existing_cols:
            conn.execute(f'ALTER TABLE prompt_cases ADD COLUMN {col_name} {col_ddl}')
            added_any = True

    if added_any:
        # Preserve legacy rows losslessly without ever promoting their actions to verified_success_actions.
        legacy_rows = conn.execute(
            '''
            SELECT id, outcome, verified_actions_json, unverified_hypotheses_json, failed_actions_json
            FROM prompt_cases
            WHERE verification_level = 'legacy_unverified'
            '''
        ).fetchall()
        for row_id, outcome, old_actions_json, hyp_json, fail_json in legacy_rows:
            old_actions = _sanitize_action_list(_safe_json_list(old_actions_json))
            existing_hyp = _safe_json_list(hyp_json)
            existing_fail = _safe_json_list(fail_json)
            if not old_actions or existing_hyp or existing_fail:
                continue
            if str(outcome or '').strip().lower() == 'failure':
                conn.execute(
                    'UPDATE prompt_cases SET failed_actions_json = ?, verified_success_actions_json = ? WHERE id = ?',
                    (json.dumps(old_actions, ensure_ascii=False), '[]', row_id),
                )
            else:
                conn.execute(
                    'UPDATE prompt_cases SET unverified_hypotheses_json = ?, verified_success_actions_json = ? WHERE id = ?',
                    (json.dumps(old_actions, ensure_ascii=False), '[]', row_id),
                )
    conn.commit()


# ---------------------------------------------------------------------------
# Public API: record_case & query_cases
# ---------------------------------------------------------------------------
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
    """Record a privacy-sanitized, evidence-graded generation feedback case into local SQLite.

    Never persists raw prompt text, URLs, local paths, secrets/tokens, emails, or quoted dialogue.
    Unverified or non-success actions are automatically demoted to ``unverified_hypotheses`` or
    ``failed_actions`` and never stored as ``verified_success_actions``.
    """
    _ = prompt  # Intentionally never stored to prevent prompt/PII/dialogue leakage.
    rev = review if isinstance(review, dict) else {}
    outcome = str(rev.get('outcome') or '').strip().lower()
    if outcome not in ('success', 'failure', 'mixed'):
        raise ValueError('Recording a case requires an explicit reviewed outcome: success, failure, or mixed.')

    raw_issues: list[Any] = []
    if isinstance(rev.get('issues'), list):
        raw_issues.extend(rev['issues'])
    if isinstance(rev.get('observed_issues'), list):
        raw_issues.extend(rev['observed_issues'])

    observed_issues_set: set[str] = set()
    for item in raw_issues:
        if isinstance(item, dict):
            code = _normalize_issue_code(item.get('code'))
        else:
            code = _normalize_issue_code(item)
        if code:
            observed_issues_set.add(code)
    observed_issues = sorted(observed_issues_set)

    raw_verified_input: list[Any] = []
    if isinstance(rev.get('verified_actions'), list):
        raw_verified_input.extend(rev['verified_actions'])
    if isinstance(rev.get('verified_success_actions'), list):
        raw_verified_input.extend(rev['verified_success_actions'])

    raw_hyp_input: list[Any] = []
    if isinstance(rev.get('hypotheses'), list):
        raw_hyp_input.extend(rev['hypotheses'])
    if isinstance(rev.get('unverified_hypotheses'), list):
        raw_hyp_input.extend(rev['unverified_hypotheses'])

    raw_failed_input: list[Any] = []
    if isinstance(rev.get('failed_actions'), list):
        raw_failed_input.extend(rev['failed_actions'])

    sanitized_verified_in = _sanitize_action_list(raw_verified_input)
    sanitized_hyp_in = _sanitize_action_list(raw_hyp_input)
    sanitized_failed_in = _sanitize_action_list(raw_failed_input)

    has_local_evidence, evidence_summary = _summarize_local_evidence(evidence)
    explicit_gen_verified = (
        rev.get('generation_verified') is True
        or rev.get('verified_after_generation') is True
    )
    has_generation_proof = explicit_gen_verified or has_local_evidence

    if not observed_issues and not sanitized_verified_in and not sanitized_hyp_in and not sanitized_failed_in and not has_local_evidence:
        raise ValueError('Recording a case requires observed issues, actions/hypotheses, or local media evidence.')

    # Strict four-tier grading
    demoted_unverified_actions = False
    if outcome == 'success' and has_generation_proof:
        verification_level = 'verified_after_generation'
        verified_success_actions = sanitized_verified_in
        unverified_hypotheses = sanitized_hyp_in
        failed_actions = sanitized_failed_in
    elif outcome == 'failure':
        verification_level = 'failed_experiment'
        verified_success_actions = []
        failed_actions = _sanitize_action_list(sanitized_failed_in + sanitized_verified_in)
        unverified_hypotheses = sanitized_hyp_in
        demoted_unverified_actions = bool(sanitized_verified_in)
    else:
        # outcome == 'mixed' OR outcome == 'success' without post-generation verification proof
        verification_level = 'observed_unverified'
        verified_success_actions = []
        unverified_hypotheses = _sanitize_action_list(sanitized_verified_in + sanitized_hyp_in)
        failed_actions = sanitized_failed_in
        demoted_unverified_actions = bool(sanitized_verified_in)

    ident = _resolve_identity(model, submodel)
    model_version = _sanitize_case_text(str(ident.get('model_version') or 'unknown'), 64) or 'unknown'
    model_family = _sanitize_tag(ident.get('model_family'), max_len=32, default='unknown')
    norm_submodel = _sanitize_tag(submodel if submodel is not None else ident.get('submodel'), max_len=48, default='')
    norm_mode = _sanitize_tag(generation_mode, max_len=32, default='unknown')
    norm_medium = _sanitize_tag(medium, max_len=32, default='unspecified')
    norm_genre = _sanitize_tag(genre, max_len=32, default='unspecified')
    norm_topics = sorted({
        _sanitize_tag(t, max_len=48, default='')
        for t in (topics or [])
        if _sanitize_tag(t, max_len=48, default='')
    })[:6]

    src_parts = ['human_review']
    if explicit_gen_verified:
        src_parts.append('generation_verified')
    if has_local_evidence:
        src_parts.append('local_media_evidence')
    source_summary = '+'.join(src_parts)

    fp_payload = json.dumps({
        'model_version': model_version.lower(),
        'model_family': model_family,
        'submodel': norm_submodel,
        'generation_mode': norm_mode,
        'medium': norm_medium,
        'genre': norm_genre,
        'outcome': outcome,
        'verification_level': verification_level,
        'topics': norm_topics,
        'observed_issues': observed_issues,
        'verified_success_actions': verified_success_actions,
        'unverified_hypotheses': unverified_hypotheses,
        'failed_actions': failed_actions,
    }, ensure_ascii=False, sort_keys=True)
    fp = hashlib.sha256(fp_payload.encode('utf-8')).hexdigest()[:32]

    db_path = _default_cases_db_path(engine_dir)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        _init_and_migrate_db(conn)
        existing = conn.execute('SELECT id FROM prompt_cases WHERE fingerprint = ?', (fp,)).fetchone()
        if existing is not None:
            return {
                'recorded': False,
                'deduped': True,
                'fingerprint': fp,
                'db_path': str(db_path),
                'outcome': outcome,
                'verification_level': verification_level,
                'demoted_unverified_actions': demoted_unverified_actions,
                'observed_issues': observed_issues,
                'verified_success_actions': verified_success_actions,
                'unverified_hypotheses': unverified_hypotheses,
                'failed_actions': failed_actions,
            }

        conn.execute(
            '''
            INSERT INTO prompt_cases (
                fingerprint, created_at, model_version, model_family, submodel,
                generation_mode, medium, genre, outcome, verification_level,
                topics_json, issue_codes_json, verified_actions_json,
                verified_success_actions_json, unverified_hypotheses_json,
                failed_actions_json, evidence_summary_json, source_summary
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''',
            (
                fp,
                datetime.now(timezone.utc).isoformat(),
                model_version,
                model_family,
                norm_submodel,
                norm_mode,
                norm_medium,
                norm_genre,
                outcome,
                verification_level,
                json.dumps(norm_topics, ensure_ascii=False),
                json.dumps(observed_issues, ensure_ascii=False),
                json.dumps(verified_success_actions, ensure_ascii=False),
                json.dumps(verified_success_actions, ensure_ascii=False),
                json.dumps(unverified_hypotheses, ensure_ascii=False),
                json.dumps(failed_actions, ensure_ascii=False),
                json.dumps(evidence_summary, ensure_ascii=False),
                source_summary,
            ),
        )
        conn.commit()
        return {
            'recorded': True,
            'deduped': False,
            'fingerprint': fp,
            'db_path': str(db_path),
            'outcome': outcome,
            'verification_level': verification_level,
            'demoted_unverified_actions': demoted_unverified_actions,
            'observed_issues': observed_issues,
            'verified_success_actions': verified_success_actions,
            'unverified_hypotheses': unverified_hypotheses,
            'failed_actions': failed_actions,
        }
    finally:
        conn.close()


def _connect_readonly(db_path: Path) -> sqlite3.Connection:
    uri = f'{db_path.resolve().as_uri()}?mode=ro'
    return sqlite3.connect(uri, uri=True)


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
    include_unverified: bool = True,
) -> list[dict[str, Any]]:
    """Query model-specific feedback cases strictly read-only with relevance & version guards."""
    db_path = _default_cases_db_path(engine_dir)
    if not db_path.is_file():
        return []

    has_model_filter = bool(str(model or '').strip())
    ident = _resolve_identity(model, submodel) if has_model_filter else {
        'model_version': '',
        'model_family': '',
        'submodel': str(submodel or '').strip().lower(),
    }
    target_ver = str(ident.get('model_version') or '').strip().lower()
    target_fam = str(ident.get('model_family') or '').strip().lower()
    target_sub = _sanitize_tag(submodel if submodel is not None else ident.get('submodel'), max_len=48, default='')
    target_mode = _sanitize_tag(generation_mode, max_len=32, default='') if generation_mode else ''
    target_medium = _sanitize_tag(medium, max_len=32, default='') if medium else ''
    if target_medium == 'unspecified':
        target_medium = ''
    target_genre = _sanitize_tag(genre, max_len=32, default='') if genre else ''
    if target_genre == 'unspecified':
        target_genre = ''
    target_topics = {
        _sanitize_tag(t, max_len=48, default='')
        for t in (topics or [])
        if _sanitize_tag(t, max_len=48, default='')
    }

    conn: sqlite3.Connection | None = None
    try:
        conn = _connect_readonly(db_path)
        table_info = conn.execute('PRAGMA table_info(prompt_cases)').fetchall()
        if not table_info:
            return []
        cols = {str(r[1]).lower() for r in table_info}
        required_legacy = {
            'fingerprint', 'created_at', 'model_version', 'model_family', 'generation_mode',
            'medium', 'genre', 'outcome', 'topics_json', 'issue_codes_json',
            'verified_actions_json', 'source_summary',
        }
        if not required_legacy.issubset(cols):
            return []

        select_cols = [
            'fingerprint',
            'created_at',
            'model_version',
            'model_family',
            "submodel" if 'submodel' in cols else "'' AS submodel",
            'generation_mode',
            'medium',
            'genre',
            'outcome',
            "verification_level" if 'verification_level' in cols else "'legacy_unverified' AS verification_level",
            'topics_json',
            'issue_codes_json',
            'verified_actions_json',
            "verified_success_actions_json" if 'verified_success_actions_json' in cols else "'[]' AS verified_success_actions_json",
            "unverified_hypotheses_json" if 'unverified_hypotheses_json' in cols else "'[]' AS unverified_hypotheses_json",
            "failed_actions_json" if 'failed_actions_json' in cols else "'[]' AS failed_actions_json",
            "evidence_summary_json" if 'evidence_summary_json' in cols else "'{}' AS evidence_summary_json",
            'source_summary',
        ]
        sql = f"SELECT {', '.join(select_cols)} FROM prompt_cases ORDER BY id DESC LIMIT 300"
        rows = conn.execute(sql).fetchall()
    except (sqlite3.DatabaseError, sqlite3.OperationalError, OSError):
        return []
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    has_semantic_filter = bool(target_topics or target_genre)
    scored: list[tuple[float, dict[str, Any]]] = []

    for r in rows:
        (
            fp, created_at, r_ver_raw, r_fam_raw, r_sub_raw,
            r_mode_raw, r_medium_raw, r_genre_raw, r_outcome_raw, r_vlevel_raw,
            r_topics_raw, r_issues_raw, r_legacy_actions_raw,
            r_vsuccess_raw, r_hyp_raw, r_failed_raw, r_ev_raw, r_source,
        ) = r

        r_ver = str(r_ver_raw or '').strip()
        r_ver_low = r_ver.lower()
        r_fam = str(r_fam_raw or '').strip().lower()
        r_sub = _sanitize_tag(r_sub_raw, max_len=48, default='')
        r_mode = _sanitize_tag(r_mode_raw, max_len=32, default='')
        r_medium = _sanitize_tag(r_medium_raw, max_len=32, default='unspecified')
        r_genre = _sanitize_tag(r_genre_raw, max_len=32, default='unspecified')
        r_outcome = str(r_outcome_raw or '').strip().lower()
        vlevel = str(r_vlevel_raw or 'legacy_unverified').strip().lower()
        if vlevel not in _RECOMMENDATION_GUARDS:
            vlevel = 'legacy_unverified'

        if not include_unverified and vlevel != 'verified_after_generation':
            continue

        r_topics_list = sorted({_sanitize_tag(t, max_len=48, default='') for t in _safe_json_list(r_topics_raw) if _sanitize_tag(t, max_len=48, default='')})
        r_topics_set = set(r_topics_list)
        r_issues = sorted({_normalize_issue_code(c) for c in _safe_json_list(r_issues_raw) if _normalize_issue_code(c)})

        # Never treat legacy_unverified rows as verified successes
        if vlevel == 'verified_after_generation':
            verified_success = _sanitize_action_list(_safe_json_list(r_vsuccess_raw))
            unverified_hyps = _sanitize_action_list(_safe_json_list(r_hyp_raw))
            failed_acts = _sanitize_action_list(_safe_json_list(r_failed_raw))
        elif vlevel == 'legacy_unverified':
            legacy_actions = _sanitize_action_list(_safe_json_list(r_legacy_actions_raw))
            verified_success = []
            if r_outcome == 'failure':
                failed_acts = _sanitize_action_list(_safe_json_list(r_failed_raw) or legacy_actions)
                unverified_hyps = _sanitize_action_list(_safe_json_list(r_hyp_raw))
            else:
                unverified_hyps = _sanitize_action_list(_safe_json_list(r_hyp_raw) or legacy_actions)
                failed_acts = _sanitize_action_list(_safe_json_list(r_failed_raw))
        elif vlevel == 'failed_experiment':
            verified_success = []
            failed_acts = _sanitize_action_list(_safe_json_list(r_failed_raw))
            unverified_hyps = _sanitize_action_list(_safe_json_list(r_hyp_raw))
        else:
            verified_success = []
            unverified_hyps = _sanitize_action_list(_safe_json_list(r_hyp_raw))
            failed_acts = _sanitize_action_list(_safe_json_list(r_failed_raw))

        # 1. Version boundary & model family check
        version_match = 'unspecified'
        version_warning: str | None = None
        model_score = 0.0
        if has_model_filter:
            if target_ver and r_ver_low == target_ver:
                if target_sub and r_sub and target_sub == r_sub:
                    version_match = 'exact_submodel'
                    model_score = 10.0
                elif target_sub and r_sub and target_sub != r_sub:
                    version_match = 'same_version_diff_submodel'
                    version_warning = f'Submodel differs ({r_sub} vs {target_sub}); verify motion/style behavior.'
                    model_score = 6.0
                else:
                    version_match = 'exact_version'
                    model_score = 8.0
            elif target_fam and target_fam != 'unknown' and r_fam == target_fam:
                version_match = 'cross_version'
                version_warning = (
                    f'Cross-version match within family "{target_fam}" ({r_ver} vs {ident.get("model_version")}); '
                    'model behavior may differ across versions.'
                )
                model_score = 3.0
            else:
                # Strict model-family boundary: do not recall unrelated model families
                continue

        # 2. Mode check
        mode_score = 0.0
        if target_mode:
            if r_mode == target_mode:
                mode_score = 3.0
            elif r_mode and r_mode != 'unknown':
                mode_score = -1.0

        # 3. Topic / genre / medium relevance gate
        topic_overlap = target_topics & r_topics_set
        genre_matched = bool(target_genre and r_genre != 'unspecified' and r_genre == target_genre)
        genre_conflict = bool(target_genre and r_genre != 'unspecified' and r_genre != target_genre)
        medium_matched = bool(target_medium and r_medium != 'unspecified' and r_medium == target_medium)
        medium_conflict = bool(target_medium and r_medium != 'unspecified' and r_medium != target_medium)

        if has_semantic_filter:
            # Reject irrelevant cases: when topics or genre are requested, model/mode alone must never recall
            if topic_overlap or genre_matched:
                pass
            elif medium_matched and not genre_conflict and not (target_topics and r_topics_set):
                pass
            else:
                continue

        if target_medium:
            if medium_matched:
                medium_match_label = 'exact'
            elif medium_conflict:
                medium_match_label = 'mismatch'
            else:
                medium_match_label = 'unspecified'
        else:
            medium_match_label = 'unspecified'

        if target_genre:
            if genre_matched:
                genre_match_label = 'exact'
            elif genre_conflict:
                genre_match_label = 'mismatch'
            else:
                genre_match_label = 'unspecified'
        else:
            genre_match_label = 'unspecified'

        # 4. Composite relevance score
        score = model_score + mode_score
        score += len(topic_overlap) * 4.0
        if genre_matched:
            score += 3.5
        elif genre_conflict:
            score -= 1.5
        if medium_matched:
            score += 2.5
        elif medium_conflict:
            score -= 1.0

        if vlevel == 'verified_after_generation':
            score += 3.0
        elif vlevel == 'observed_unverified':
            score += 0.5
        elif vlevel == 'failed_experiment':
            score += 0.5

        if score <= 0:
            continue

        scored.append((score, {
            'fingerprint': str(fp),
            'created_at': str(created_at),
            'model_version': r_ver,
            'model_family': r_fam,
            'submodel': r_sub or None,
            'generation_mode': r_mode,
            'medium': r_medium,
            'genre': r_genre,
            'outcome': r_outcome,
            'verification_level': vlevel,
            'version_match': version_match,
            'version_warning': version_warning,
            'medium_match': medium_match_label,
            'genre_match': genre_match_label,
            'topics': r_topics_list,
            'observed_issues': r_issues,
            'issue_codes': list(r_issues),
            'verified_success_actions': verified_success,
            'unverified_hypotheses': unverified_hyps,
            'failed_actions': failed_acts,
            'verified_actions': list(verified_success),
            'recommendation_guard': _RECOMMENDATION_GUARDS[vlevel],
            'evidence_summary': _safe_json_dict(r_ev_raw),
            'source': str(r_source or ''),
        }))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in scored[:max(1, int(limit))]]
