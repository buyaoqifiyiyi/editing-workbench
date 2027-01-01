#!/usr/bin/env python3
"""Visual asset-change detection, canvas reverse-dependency impact, and pre-generation guards.

Stdlib + sibling runtime helpers only (no external packages, no network I/O).
Read-only for routing and impact inspection; never auto-unlocks shots, never modifies media,
and never substitutes guesses for explicit canvas bindings or human approval.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

import file_hash

AUDIO_SUFFIXES = frozenset({'.wav', '.mp3', '.m4a', '.aac', '.flac', '.ogg', '.opus'})
VISUAL_SUFFIXES = frozenset({'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp', '.tif', '.tiff'})
_MAX_CANVAS_JSON_BYTES = 8 * 1024 * 1024

# Audio/post terms that contain "背景"/"环境" but are NOT visual scene assets
_AUDIO_POST_MASK_RE = re.compile(
    r'(?:背景音乐|背景音|背景声|背景配乐|环境音|环境声|环境底噪|背景底噪|background\s+music|ambient\s+sound|room\s*tone)',
    re.IGNORECASE,
)

# Pure negation / keep-original-asset clauses that must NOT trigger redesign
_KEEP_ORIGINAL_ASSET_RE = re.compile(
    r'(?:不要|别|不用|不必|无须|无需|勿|禁止|切勿|暂不|先不|不打算|没有要|不是要)\s*'
    r'(?:换|更换|改|重做|重新做|重新设计|重画|重拍|动|替换).{0,10}'
    r'(?:场景|环境|背景|空景|室内|室外|人物|角色|演员|定妆|服装|衣服|道具|产品|包装|资产|故事|剧本)|'
    r'(?:原场景|原环境|原背景|原资产|原人物|原定妆|原道具|原故事|场景|环境|背景|资产)\s*(?:不动|不变|保留|沿用|照旧|不用改|不用换|不用重做)|'
    r'(?:只|仅|单纯|只要|仅仅)\s*(?:改|调|修|加|做|换).{0,14}'
    r'(?:字幕|调色|配色|转场|音效|配乐|音乐|响度|音量|旁白|节奏|排版|片尾|角标|时间码)|'
    r'\b(?:keep|do\s+not\s+change|don\'t\s+change|preserve)\s+(?:the\s+)?(?:scene|setting|environment|location|character|actor|cast|prop|product|asset)\b',
    re.IGNORECASE,
)

_ADVICE_ONLY_RE = re.compile(
    r'(?:仅咨询|只咨询|只给建议|仅给建议|先给建议|先不动工程|先不改|不要改文件|不要构建|不导出|先聊聊方案|大概怎么改|'
    r'\badvice\s+only\b|\bjust\s+advise\b|\bdo\s+not\s+modify\b)',
    re.IGNORECASE,
)

# Corrective contrast: "不是A 应该是B" / "不要A 要B" -> preserve the corrective positive clause B
_CORRECTIVE_SPLIT_RE = re.compile(
    r'(?:不是|并非|别用|不要再|不要在)[^，。；;！？\n]{2,40}?'
    r'(?:[\s，,；;]+)?(?:应该是|而是|改成|换成|改为|换为|要改成|要换成|最好是|要做成)',
    re.IGNORECASE,
)

_ENV_CHANGE_RE = re.compile(
    r'(?:改成|换成|换到|改到|改在|换在|搬到|改回|重做|重新做|重新设计|重设|更换|替换|换个|换一[个套张组])'
    r'[^\n，。；;]{0,14}'
    r'(?:场景|环境|空景|环境图|场景图|室内|室外|店里|店内|烧烤店|烤串店|夜市|街道|广场|房间|大厅|办公室|教室|厨房|车间|酒厂|车内|实景|大屏|广告屏|大屏幕|壁挂电视|电视|背景)|'
    r'(?:场景|环境|空景|环境图|场景图|夜市|室内|室外|户外广告屏|广告大屏|大屏幕|背景)'
    r'[^\n，。；;]{0,12}'
    r'(?:重做|重写|重画|换掉|换成|改成|搬到|移到|换室内|换回室内|换到店里|改成店里|重新设计|替换)|'
    r'(?:要不|干脆|直接|还是|应该|应该是|改为|改成|换成)'
    r'[^\n，。；;]{0,10}'
    r'(?:烧烤店里|烧烤店内|店里|店内|室内|房间里|车里|咖啡馆里|家里|厂房里|店里有个电视|墙上(?:有|挂)个?电视|店内壁挂电视)|'
    r'(?:重拍|重跑).{0,10}(?:烧烤店|店内|室内|新场景|新环境)|'
    r'\b(?:change|replace|redo|redesign|swap|move|switch)\b.{0,24}'
    r'\b(?:scene|setting|location|environment|backdrop|empty\s+plate|interior|exterior|tv|billboard)\b',
    re.IGNORECASE,
)

_CHAR_CHANGE_RE = re.compile(
    r'(?:换|更换|重做|重新做|重新设计|重画|改成|替换|换个|换一[个套位])'
    r'[^\n，。；;]{0,10}'
    r'(?:演员|角色|人物|主角|女主|男主|老板娘|配角|来客|定妆|人设|三视图|多视图|长相|脸型|发型|造型|衣服|服装|穿搭|制服|工装)|'
    r'(?:演员|角色|人物|主角|定妆|人设|三视图|多视图|服装|衣服|造型|发型)'
    r'[^\n，。；;]{0,10}'
    r'(?:换掉|重做|重画|换成|改成|重新设计|替换)|'
    r'\b(?:change|replace|redo|redesign|swap|recast)\b.{0,24}'
    r'\b(?:character|actor|cast|wardrobe|outfit|costume|turnaround|multiview)\b',
    re.IGNORECASE,
)

_PROP_CHANGE_RE = re.compile(
    r'(?:换|更换|重做|重新做|重新设计|重画|改成|替换|换个|换一[个套款])'
    r'[^\n，。；;]{0,10}'
    r'(?:产品|商品|道具|包装|瓶身|酒瓶|瓶子|礼盒|标签|酒标|包装盒|车型|手机|手表|武器|器物|产品图|道具图)|'
    r'(?:产品|商品|道具|包装|酒瓶|瓶子|礼盒|酒标|产品图|道具图)'
    r'[^\n，。；;]{0,10}'
    r'(?:换掉|重做|重画|换成|改成|重新设计|替换)|'
    r'\b(?:change|replace|redo|redesign|swap)\b.{0,24}'
    r'\b(?:product|prop|packaging|bottle|label|box)\b',
    re.IGNORECASE,
)

_STORY_CHANGE_RE = re.compile(
    r'(?:推翻|推倒|重写|重构|大改|整体改|全部重改|换个全新|换一套)'
    r'[^\n，。；;]{0,10}'
    r'(?:故事|剧本|剧情|主线|创意方向|立意|脚本)|'
    r'(?:故事|剧本|剧情|主线|创意方向)'
    r'[^\n，。；;]{0,10}'
    r'(?:推翻|推倒|重写|重来|换掉|大改|全部重改)|'
    r'\b(?:rewrite|scrap|overhaul|redo)\b.{0,24}\b(?:story|script|plot|narrative|concept)\b',
    re.IGNORECASE,
)

# Heuristics strictly for classifying whether a ref looks like a character portrait vs historical insert vs environment
_CHAR_REF_HINT_RE = re.compile(
    r'(?:角色|定妆|多视|三视|人设|character|portrait|turnaround|multiview|cast|^[Cc]\d{1,3}[_\-])',
    re.IGNORECASE,
)
_HIST_INSERT_HINT_RE = re.compile(
    r'(?:19\d\d|历史|回忆|闪回|旧照|黑白|档案|井场|flashback|archive|historical|insert)',
    re.IGNORECASE,
)
_ENV_REF_HINT_RE = re.compile(
    r'(?:环境|空景|场景|室内|主机位|反打|店|街|房|厂|env[_\-]|environment|plate|backdrop|location|^[Ee]\d{1,3}[_\-])',
    re.IGNORECASE,
)
_PROP_REF_HINT_RE = re.compile(
    r'(?:道具|产品|包装|瓶|prop[_\-]|product[_\-]|^[Pp]\d{1,3}[_\-])',
    re.IGNORECASE,
)


def _norm_path(path_val: Any, *, base_dir: str | Path | None = None) -> str:
    raw = str(path_val or '').strip()
    if not raw or '://' in raw or '\0' in raw:
        return ''
    try:
        p = Path(raw).expanduser()
        if base_dir is not None and not p.is_absolute():
            p = Path(base_dir).expanduser() / p
        return str(p.resolve()).casefold()
    except Exception:
        return raw.replace('\\', '/').casefold()


def _parse_ref(ref: Any) -> tuple[str, str]:
    if isinstance(ref, dict):
        p = str(ref.get('path') or ref.get('file') or '').strip()
        r = str(ref.get('role') or ref.get('type') or '').strip().lower()
        return p, r
    return str(ref or '').strip(), ''


def is_audio_path(path_val: Any) -> bool:
    raw = str(path_val or '').strip()
    if not raw:
        return False
    return Path(raw).suffix.lower() in AUDIO_SUFFIXES


def is_visual_asset_node(node: dict[str, Any] | None) -> bool:
    """Return True for canvas nodes representing visual assets (image or non-audio asset)."""
    if not isinstance(node, dict):
        return False
    kind = str(node.get('kind') or '').strip().lower()
    if kind == 'image':
        return True
    if kind != 'asset':
        return False
    takes = node.get('takes') or []
    for t in takes:
        lp = (t or {}).get('local_path') or ''
        if lp and is_audio_path(lp):
            return False
    return True


def _node_local_paths(node: dict[str, Any]) -> set[str]:
    paths: set[str] = set()
    for t in (node.get('takes') or []):
        if isinstance(t, dict) and t.get('local_path'):
            np = _norm_path(t['local_path'])
            if np:
                paths.add(np)
    return paths


def compute_replaces_graph(doc: dict[str, Any]) -> dict[str, dict[str, list[str]]]:
    """Return replaces, replaced_by, and approved_replaced_by mappings across canvas nodes."""
    nodes_by_id = {n['id']: n for n in (doc.get('nodes') or []) if isinstance(n, dict) and n.get('id')}
    replaces_map: dict[str, list[str]] = {}
    replaced_by: dict[str, list[str]] = {}
    approved_replaced_by: dict[str, list[str]] = {}
    for nid, node in nodes_by_id.items():
        raw_rep = node.get('replaces') or []
        if isinstance(raw_rep, str):
            raw_rep = [raw_rep]
        cleaned = [str(x).strip() for x in raw_rep if str(x).strip() and str(x).strip() != nid]
        if cleaned:
            replaces_map[nid] = list(dict.fromkeys(cleaned))
            is_approved = node.get('approved_take') is not None
            for old_id in replaces_map[nid]:
                replaced_by.setdefault(old_id, []).append(nid)
                if is_approved:
                    approved_replaced_by.setdefault(old_id, []).append(nid)
    return {
        'replaces': replaces_map,
        'replaced_by': {k: sorted(set(v)) for k, v in replaced_by.items()},
        'approved_replaced_by': {k: sorted(set(v)) for k, v in approved_replaced_by.items()},
    }


def compute_effective_approved_replacements(
    asset_id: str,
    graph: dict[str, dict[str, list[str]]],
) -> list[str]:
    """Compute directed terminal approved replacements along approved_replaced_by (cycle-safe)."""
    app_map = graph.get('approved_replaced_by') or {}
    first = [x for x in (app_map.get(asset_id) or []) if x != asset_id]
    if not first:
        return []
    visited: set[str] = {asset_id}
    reachable: list[str] = []
    terminals: list[str] = []
    stack = list(first)
    while stack:
        cur = stack.pop()
        if cur in visited:
            continue
        visited.add(cur)
        reachable.append(cur)
        nxts = [x for x in (app_map.get(cur) or []) if x not in visited]
        if nxts:
            stack.extend(nxts)
        else:
            if not any(x != cur for x in (app_map.get(cur) or [])):
                terminals.append(cur)
    return sorted(set(terminals or reachable))


def validate_replaces(
    doc: dict[str, Any],
    node_id: str,
    kind: str,
    file_path: str | None,
    replaces: list[str] | None,
    *,
    validate_id_fn=None,
) -> list[str]:
    """Validate explicit visual-asset replacement declarations and reject invalid targets or cycles."""
    if not replaces:
        return []
    if kind not in ('image', 'asset'):
        raise ValueError(f'--replaces is only allowed on visual asset nodes (image/asset), got kind={kind!r}')
    if file_path and is_audio_path(file_path):
        raise ValueError('--replaces is only allowed on visual assets, not audio files')

    nodes_by_id = {n['id']: n for n in (doc.get('nodes') or []) if isinstance(n, dict) and n.get('id')}
    cleaned: list[str] = []
    for raw in replaces:
        old_id = validate_id_fn(raw) if callable(validate_id_fn) else str(raw or '').strip()
        if not old_id:
            raise ValueError('Empty node ID in --replaces')
        if old_id == node_id:
            raise ValueError(f'Node {node_id!r} cannot replace itself')
        target = nodes_by_id.get(old_id)
        if target is None:
            raise ValueError(f'Unknown replacement target node: {old_id!r}')
        if not is_visual_asset_node(target):
            raise ValueError(f'Replacement target {old_id!r} must be a visual asset (image/asset), got {target.get("kind")!r}')
        if old_id not in cleaned:
            cleaned.append(old_id)

    # Cycle detection over existing replaces + proposed edges node_id -> cleaned
    graph = compute_replaces_graph(doc)['replaces']
    proposed = dict(graph)
    proposed[node_id] = list(dict.fromkeys(list(graph.get(node_id) or []) + cleaned))

    def _can_reach(start: str, goal: str) -> bool:
        stack = [start]
        seen: set[str] = set()
        while stack:
            cur = stack.pop()
            if cur == goal:
                return True
            if cur in seen:
                continue
            seen.add(cur)
            for nxt in proposed.get(cur, ()):
                if nxt not in seen:
                    stack.append(nxt)
        return False

    for old_id in cleaned:
        if _can_reach(old_id, node_id):
            raise ValueError(f'Replacement cycle detected: {node_id!r} cannot replace {old_id!r}')
    return cleaned


def _resolve_shot_declared_visual_deps(
    doc: dict[str, Any],
    node: dict[str, Any],
    *,
    include_edges: bool = True,
) -> tuple[list[str], dict[str, list[str]]]:
    """Resolve explicit visual asset node dependencies declared on a shot (no filename guessing)."""
    nodes_by_id = {n['id']: n for n in (doc.get('nodes') or []) if isinstance(n, dict) and n.get('id')}
    visual_ids = {nid for nid, n in nodes_by_id.items() if is_visual_asset_node(n)}
    path_to_visual: dict[str, list[str]] = {}
    for nid in visual_ids:
        for np in _node_local_paths(nodes_by_id[nid]):
            path_to_visual.setdefault(np, []).append(nid)

    sources: dict[str, list[str]] = {}

    def _add(aid: str, how: str) -> None:
        if not aid:
            return
        sources.setdefault(aid, [])
        if how not in sources[aid]:
            sources[aid].append(how)

    shot = node.get('shot') if isinstance(node.get('shot'), dict) else {}

    # 1. Explicit shot.asset_nodes (highest precision)
    has_explicit_asset_nodes = False
    raw_asset_nodes = shot.get('asset_nodes')
    if isinstance(raw_asset_nodes, list) and raw_asset_nodes:
        has_explicit_asset_nodes = True
        for raw_id in raw_asset_nodes:
            aid = str(raw_id or '').strip()
            if aid:
                _add(aid, 'shot.asset_nodes')

    # 2. Structured shot fields (environment_id / cast / prop_ids -> exact node ID or cast_bible path match)
    bible = doc.get('cast_bible') if isinstance(doc.get('cast_bible'), dict) else {}
    env_id = str(shot.get('environment_id') or '').strip()
    if env_id:
        if env_id in visual_ids:
            _add(env_id, 'shot.environment_id')
        else:
            for env_entry in (bible.get('environments') or []):
                if isinstance(env_entry, dict) and str(env_entry.get('id') or '').strip() == env_id:
                    cand_paths = [env_entry.get('empty_plate_path'), env_entry.get('ref_path')]
                    ap = env_entry.get('angle_plates')
                    if isinstance(ap, dict):
                        cand_paths.extend(ap.values())
                    elif isinstance(ap, list):
                        cand_paths.extend(ap)
                    for cp in cand_paths:
                        for matched in path_to_visual.get(_norm_path(cp), ()):
                            _add(matched, 'shot.environment_id')

    for cid in (shot.get('cast') or []):
        cid_s = str(cid or '').strip()
        if cid_s in visual_ids:
            _add(cid_s, 'shot.cast')
        elif cid_s:
            for c_entry in (bible.get('characters') or []):
                if isinstance(c_entry, dict) and str(c_entry.get('id') or '').strip() == cid_s:
                    for cp in ([c_entry.get('ref_path')] + (list(c_entry.get('ref_views').values()) if isinstance(c_entry.get('ref_views'), dict) else list(c_entry.get('ref_views') or []))):
                        for matched in path_to_visual.get(_norm_path(cp), ()):
                            _add(matched, 'shot.cast')

    for pid in (shot.get('prop_ids') or []):
        pid_s = str(pid or '').strip()
        if pid_s in visual_ids:
            _add(pid_s, 'shot.prop_ids')
        elif pid_s:
            for p_entry in (bible.get('props') or []):
                if isinstance(p_entry, dict) and str(p_entry.get('id') or '').strip() == pid_s:
                    for matched in path_to_visual.get(_norm_path(p_entry.get('ref_path')), ()):
                        _add(matched, 'shot.prop_ids')

    # 3. Exact normalized path match from shot.refs
    for ref in (shot.get('refs') or []):
        rpath, _ = _parse_ref(ref)
        if rpath:
            for matched in path_to_visual.get(_norm_path(rpath), ()):
                _add(matched, 'shot.refs')

    # 4. Canvas edges (only when requested and not overridden by explicit shot.asset_nodes)
    if include_edges and not has_explicit_asset_nodes:
        sid = node.get('id')
        for edge in (doc.get('edges') or []):
            if not isinstance(edge, dict) or edge.get('target') != sid:
                continue
            src = str(edge.get('source') or '').strip()
            if src in visual_ids:
                _add(src, 'canvas.edge')

    return sorted(sources), sources


def _snapshot_single_visual_node(
    nodes_by_id: dict[str, dict[str, Any]],
    asset_id: str,
    *,
    check_disk: bool = True,
) -> dict[str, Any]:
    node = nodes_by_id.get(asset_id)
    if node is None:
        return {
            'exists': False,
            'kind': None,
            'approved_take': None,
            'sha256': None,
            'local_path': None,
            'disk_ok': False,
        }
    chosen = node.get('approved_take')
    takes = node.get('takes') or []
    take = takes[chosen] if chosen is not None and 0 <= chosen < len(takes) else None
    lp = str((take or {}).get('local_path') or '').strip() or None
    sha = (take or {}).get('sha256')
    disk_ok = True
    if chosen is not None:
        if not lp or not Path(lp).is_file():
            disk_ok = False
        elif check_disk:
            if sha:
                disk_ok = file_hash.matches(lp, sha)
            else:
                try:
                    sha = file_hash.sha256(lp)
                except OSError:
                    disk_ok = False
    return {
        'exists': True,
        'kind': node.get('kind'),
        'approved_take': chosen,
        'sha256': sha,
        'local_path': lp,
        'disk_ok': disk_ok,
    }


def snapshot_visual_asset(
    doc: dict[str, Any],
    asset_id: str,
    *,
    check_disk: bool = True,
    replaces_graph: dict[str, dict[str, list[str]]] | None = None,
) -> dict[str, Any]:
    """Capture the exact current approved state and directed transitive replacement terminals of one visual asset."""
    nodes_by_id = {n['id']: n for n in (doc.get('nodes') or []) if isinstance(n, dict) and n.get('id')}
    graph = replaces_graph or compute_replaces_graph(doc)
    base = _snapshot_single_visual_node(nodes_by_id, asset_id, check_disk=check_disk)
    eff_reps = compute_effective_approved_replacements(asset_id, graph)
    rep_snaps = {
        rep_id: _snapshot_single_visual_node(nodes_by_id, rep_id, check_disk=check_disk)
        for rep_id in eff_reps
    }
    return {
        **base,
        'approved_replaced_by': list(graph['approved_replaced_by'].get(asset_id) or []),
        'effective_replacements': eff_reps,
        'replacement_snapshots': rep_snaps,
    }


def build_take_asset_snapshot(
    doc: dict[str, Any],
    node: dict[str, Any],
    take: dict[str, Any] | None = None,
    *,
    explicit_ref_nodes: list[str] | None = None,
    check_disk: bool = True,
) -> dict[str, dict[str, Any]]:
    """Build an asset version snapshot for a video take using its actual refs or declared deps."""
    graph = compute_replaces_graph(doc)
    if explicit_ref_nodes is not None:
        dep_ids = sorted(dict.fromkeys(str(x).strip() for x in explicit_ref_nodes if str(x).strip()))
    elif isinstance(take, dict) and isinstance(take.get('used_ref_nodes'), list):
        dep_ids = sorted(dict.fromkeys(str(x).strip() for x in take['used_ref_nodes'] if str(x).strip()))
    else:
        dep_ids, _ = _resolve_shot_declared_visual_deps(doc, node, include_edges=True)

    nodes_by_id = {n['id']: n for n in (doc.get('nodes') or []) if isinstance(n, dict) and n.get('id')}
    out: dict[str, dict[str, Any]] = {}
    for aid in dep_ids:
        target = nodes_by_id.get(aid)
        if target is not None and not is_visual_asset_node(target):
            continue
        out[aid] = snapshot_visual_asset(doc, aid, check_disk=check_disk, replaces_graph=graph)
    return out


def backfill_legacy_asset_snapshots(doc: dict[str, Any]) -> bool:
    """Before mutating any visual asset or shot reference, freeze legacy approved video baselines."""
    changed = False
    for node in (doc.get('nodes') or []):
        if not isinstance(node, dict) or node.get('kind') != 'video':
            continue
        chosen = node.get('approved_take')
        takes = node.get('takes') or []
        if chosen is None or not (0 <= chosen < len(takes)):
            continue
        take = takes[chosen]
        if isinstance(take, dict) and 'asset_snapshot' not in take:
            snap = build_take_asset_snapshot(doc, node, take, check_disk=False)
            take['asset_snapshot'] = snap
            changed = True
    return changed


def effective_shot_visual_deps(
    doc: dict[str, Any],
    node: dict[str, Any],
    *,
    take_index: int | None = None,
) -> tuple[list[str], dict[str, list[str]]]:
    """Return effective visual asset IDs for a video shot without letting old edges pollute new takes."""
    takes = node.get('takes') or []
    idx = take_index if take_index is not None else node.get('approved_take')
    take = takes[idx] if idx is not None and 0 <= idx < len(takes) else None
    nodes_by_id = {n['id']: n for n in (doc.get('nodes') or []) if isinstance(n, dict) and n.get('id')}

    # If the take itself recorded exact used_ref_nodes, prefer those + explicit shot.asset_nodes (ignore stale edges!)
    if isinstance(take, dict) and isinstance(take.get('used_ref_nodes'), list):
        sources: dict[str, list[str]] = {}
        for aid in take['used_ref_nodes']:
            a_s = str(aid or '').strip()
            if not a_s:
                continue
            target = nodes_by_id.get(a_s)
            if target is None or is_visual_asset_node(target):
                sources.setdefault(a_s, []).append('take.used_ref_nodes')
        declared_ids, declared_sources = _resolve_shot_declared_visual_deps(doc, node, include_edges=False)
        for aid in declared_ids:
            for how in declared_sources.get(aid, ()):
                sources.setdefault(aid, [])
                if how not in sources[aid]:
                    sources[aid].append(how)
        return sorted(sources), sources

    return _resolve_shot_declared_visual_deps(doc, node, include_edges=True)


def evaluate_shot_asset_freshness(
    doc: dict[str, Any],
    node: dict[str, Any],
    *,
    take_index: int | None = None,
    check_disk: bool = True,
) -> dict[str, Any]:
    """Determine whether an approved (or specified) video take is still fresh against current visual assets."""
    takes = node.get('takes') or []
    idx = take_index if take_index is not None else node.get('approved_take')
    if idx is None or not (0 <= idx < len(takes)):
        return {
            'fresh': True,
            'stale_reasons': [],
            'changed_assets': [],
            'missing_or_unapproved': [],
            'replaced_assets': {},
            'next_step': '',
        }
    take = takes[idx]
    graph = compute_replaces_graph(doc)
    shot = node.get('shot') if isinstance(node.get('shot'), dict) else {}

    reasons: list[str] = []
    changed_assets: list[str] = []
    missing_or_unapproved: list[str] = []
    replaced_assets: dict[str, list[str]] = {}

    def _mark_asset(aid: str) -> None:
        if aid not in changed_assets:
            changed_assets.append(aid)

    # Determine the authoritative baseline snapshot for this take.
    # Distinguish intentionally recorded empty dict {} from untouched legacy None!
    baseline: dict[str, dict[str, Any]] | None = None
    if isinstance(take.get('asset_review_snapshot'), dict):
        baseline = take['asset_review_snapshot']
    else:
        has_recorded = any(isinstance(take.get(k), dict) for k in ('asset_snapshot', 'used_ref_snapshots'))
        if has_recorded:
            combined: dict[str, dict[str, Any]] = {}
            if isinstance(take.get('asset_snapshot'), dict):
                combined.update(take['asset_snapshot'])
            if isinstance(take.get('used_ref_snapshots'), dict):
                # Generation-time snapshots win over approval-time snapshots so in-flight changes are caught!
                combined.update(take['used_ref_snapshots'])
            baseline = combined

    # Explicit target deps declared by storyboard (shot.asset_nodes / environment_id / cast / prop_ids / refs)
    declared_ids, _ = _resolve_shot_declared_visual_deps(doc, node, include_edges=False)
    has_explicit_asset_nodes = isinstance(shot.get('asset_nodes'), list) and bool(shot.get('asset_nodes'))

    if baseline is not None:
        # Compare every snapshotted dependency against current live state
        for aid, prev in sorted(baseline.items()):
            cur = snapshot_visual_asset(doc, aid, check_disk=check_disk, replaces_graph=graph)
            if not cur['exists']:
                _mark_asset(aid)
                missing_or_unapproved.append(aid)
                reasons.append(f'依赖资产 {aid} 已不存在')
                continue
            prev_app = prev.get('approved_take')
            cur_app = cur.get('approved_take')
            if prev_app is not None and cur_app is None:
                _mark_asset(aid)
                missing_or_unapproved.append(aid)
                reasons.append(f'依赖资产 {aid} 已取消采用')
            elif prev_app != cur_app:
                _mark_asset(aid)
                reasons.append(f'依赖资产 {aid} 采用版本已变更（{prev_app} -> {cur_app}）')
            elif cur_app is not None:
                if not cur['disk_ok']:
                    _mark_asset(aid)
                    missing_or_unapproved.append(aid)
                    reasons.append(f'依赖资产 {aid} 本地文件缺失或已被修改')
                elif prev.get('sha256') and cur.get('sha256') and prev['sha256'] != cur['sha256']:
                    _mark_asset(aid)
                    reasons.append(f'依赖资产 {aid} 文件内容已变更')
                elif prev.get('local_path') and cur.get('local_path') and _norm_path(prev['local_path']) != _norm_path(cur['local_path']):
                    _mark_asset(aid)
                    reasons.append(f'依赖资产 {aid} 路径已变更')
            prev_eff = sorted(
                prev['effective_replacements']
                if 'effective_replacements' in prev
                else (prev.get('approved_replaced_by') or [])
            )
            cur_eff = sorted(cur.get('effective_replacements') or [])
            if cur_eff != prev_eff:
                _mark_asset(aid)
                if cur_eff:
                    replaced_assets[aid] = cur_eff
                    reasons.append(f'依赖资产 {aid} 已被新版资产 {", ".join(cur_eff)} 取代')
                else:
                    reasons.append(f'依赖资产 {aid} 原确认的替代资产（{", ".join(prev_eff)}）已撤销采用')
            elif cur_eff:
                prev_rs_map = prev.get('replacement_snapshots') if isinstance(prev.get('replacement_snapshots'), dict) else {}
                cur_rs_map = cur.get('replacement_snapshots') if isinstance(cur.get('replacement_snapshots'), dict) else {}
                for rep_id in cur_eff:
                    cur_rs = cur_rs_map.get(rep_id) or {}
                    prev_rs = prev_rs_map.get(rep_id)
                    if not cur_rs.get('exists') or cur_rs.get('approved_take') is None or not cur_rs.get('disk_ok'):
                        _mark_asset(rep_id)
                        missing_or_unapproved.append(rep_id)
                        reasons.append(f'替代资产 {rep_id} 不可用或本地文件已被修改')
                    elif isinstance(prev_rs, dict):
                        if (
                            prev_rs.get('approved_take') != cur_rs.get('approved_take')
                            or (prev_rs.get('sha256') and cur_rs.get('sha256') and prev_rs['sha256'] != cur_rs['sha256'])
                            or (prev_rs.get('local_path') and cur_rs.get('local_path') and _norm_path(prev_rs['local_path']) != _norm_path(cur_rs['local_path']))
                        ):
                            _mark_asset(rep_id)
                            replaced_assets[aid] = cur_eff
                            reasons.append(f'替代资产 {rep_id} 的采用版本或文件内容已变更')

        # Check if storyboard explicitly added/switched target asset_nodes or structured refs not in this take's baseline
        for aid in declared_ids:
            if aid not in baseline:
                _mark_asset(aid)
                cur = snapshot_visual_asset(doc, aid, check_disk=check_disk, replaces_graph=graph)
                if not cur['exists'] or cur['approved_take'] is None or not cur['disk_ok']:
                    missing_or_unapproved.append(aid)
                    reasons.append(f'分镜新声明的依赖资产 {aid} 尚未采用或文件不可用')
                else:
                    reasons.append(f'分镜已切换/新增依赖资产 {aid}，当前采用视频未使用该版本')
            elif has_explicit_asset_nodes:
                cur = snapshot_visual_asset(doc, aid, check_disk=check_disk, replaces_graph=graph)
                if not cur['exists'] or cur['approved_take'] is None or not cur['disk_ok']:
                    _mark_asset(aid)
                    if aid not in missing_or_unapproved:
                        missing_or_unapproved.append(aid)
                    msg = f'分镜声明的依赖资产 {aid} 未采用或文件不可用'
                    if msg not in reasons:
                        reasons.append(msg)
    else:
        # Legacy take without asset_snapshot: do NOT falsely fail untouched legacy canvases!
        # Only flag concrete provable issues: disk tampering/missing file, approved replacement, or missing shot.asset_nodes.
        eff_ids, _ = effective_shot_visual_deps(doc, node, take_index=idx)
        for aid in eff_ids:
            cur = snapshot_visual_asset(doc, aid, check_disk=check_disk, replaces_graph=graph)
            if not cur['exists']:
                if has_explicit_asset_nodes and aid in (shot.get('asset_nodes') or []):
                    _mark_asset(aid)
                    missing_or_unapproved.append(aid)
                    reasons.append(f'分镜声明的依赖资产 {aid} 不存在')
                continue
            if cur['approved_take'] is not None and not cur['disk_ok']:
                _mark_asset(aid)
                missing_or_unapproved.append(aid)
                reasons.append(f'依赖资产 {aid} 本地文件缺失或已被修改')
            elif has_explicit_asset_nodes and aid in (shot.get('asset_nodes') or []) and cur['approved_take'] is None:
                _mark_asset(aid)
                missing_or_unapproved.append(aid)
                reasons.append(f'分镜声明的依赖资产 {aid} 尚未采用')
            cur_rep = sorted(cur.get('effective_replacements') or [])
            if cur_rep:
                _mark_asset(aid)
                replaced_assets[aid] = cur_rep
                reasons.append(f'依赖资产 {aid} 已被新版资产 {", ".join(cur_rep)} 取代')

    is_locked = bool(node.get('locked'))
    next_step = ''
    if reasons:
        if is_locked:
            next_step = '该镜头已锁定：请先决定是否解锁并按新版资产重拍，或经实看确认保留后显式解锁并 --confirm-assets 重新确认'
        elif replaced_assets:
            rep_flat = sorted({r for rs in replaced_assets.values() for r in rs})
            next_step = f'按新版资产 {", ".join(rep_flat)} 重拍并采用新 take，或实看确认保留旧版后执行 update-node --approved true --confirm-assets'
        elif missing_or_unapproved:
            next_step = f'先修复或采用依赖资产 {", ".join(sorted(set(missing_or_unapproved)))}，再决定重拍或显式重新确认该镜头'
        else:
            next_step = '按更新后的资产重拍并采用新 take，或实看确认保留旧版后执行 update-node --approved true --confirm-assets'

    return {
        'fresh': len(reasons) == 0,
        'stale_reasons': reasons,
        'changed_assets': changed_assets,
        'missing_or_unapproved': sorted(set(missing_or_unapproved)),
        'replaced_assets': replaced_assets,
        'next_step': next_step,
    }


def _collect_replacement_chain(asset_ids: list[str], graph: dict[str, dict[str, list[str]]]) -> list[str]:
    """Transitively collect related asset IDs along replaces/replaced_by without cycles."""
    queue = list(dict.fromkeys(asset_ids))
    seen: set[str] = set()
    ordered: list[str] = []
    while queue:
        cur = queue.pop(0)
        if cur in seen:
            continue
        seen.add(cur)
        ordered.append(cur)
        for nxt in list(graph['replaced_by'].get(cur) or []) + list(graph['replaces'].get(cur) or []):
            if nxt not in seen:
                queue.append(nxt)
    return ordered


def inspect_canvas_asset_impact(
    doc: dict[str, Any],
    *,
    impact_assets: list[str] | None = None,
    episode: str | None = None,
) -> dict[str, Any]:
    """Build visual-asset -> shot reverse dependency map and optional targeted blast-radius report."""
    nodes = [n for n in (doc.get('nodes') or []) if isinstance(n, dict) and n.get('id')]
    nodes_by_id = {n['id']: n for n in nodes}
    graph = compute_replaces_graph(doc)

    video_nodes = [n for n in nodes if n.get('kind') == 'video']
    # Build per-shot dependency maps across ALL episodes first
    shot_deps_all: dict[str, tuple[list[str], dict[str, list[str]]]] = {}
    asset_used_by: dict[str, list[str]] = {}
    for vnode in video_nodes:
        sid = vnode['id']
        deps, dep_sources = effective_shot_visual_deps(doc, vnode)
        # Also include declared deps when video has no approved take yet
        if not deps:
            deps, dep_sources = _resolve_shot_declared_visual_deps(doc, vnode, include_edges=True)
        shot_deps_all[sid] = (deps, dep_sources)
        for aid in deps:
            asset_used_by.setdefault(aid, [])
            if sid not in asset_used_by[aid]:
                asset_used_by[aid].append(sid)

    asset_dependencies: dict[str, dict[str, Any]] = {}
    for node in nodes:
        if not is_visual_asset_node(node):
            continue
        aid = node['id']
        asset_dependencies[aid] = {
            'id': aid,
            'kind': node.get('kind'),
            'title': node.get('title') or aid,
            'approved': node.get('approved_take') is not None,
            'approved_take': node.get('approved_take'),
            'replaces': list(graph['replaces'].get(aid) or []),
            'replaced_by': list(graph['replaced_by'].get(aid) or []),
            'approved_replaced_by': list(graph['approved_replaced_by'].get(aid) or []),
            'effective_replacements': compute_effective_approved_replacements(aid, graph),
            'used_by_shots': sorted(asset_used_by.get(aid) or []),
        }

    result: dict[str, Any] = {'asset_dependencies': asset_dependencies}
    if not impact_assets:
        return result

    queried = list(dict.fromkeys(str(a).strip() for a in impact_assets if str(a).strip()))
    for aid in queried:
        if aid not in nodes_by_id:
            raise ValueError(f'Unknown canvas node for --impact-asset: {aid!r}')

    chain = _collect_replacement_chain(queried, graph)
    chain_set = set(chain)

    affected: list[dict[str, Any]] = []
    other_ep_affected: list[dict[str, Any]] = []
    unaffected: list[str] = []
    affected_scenes: set[str] = set()
    affected_ids: set[str] = set()

    for vnode in sorted(video_nodes, key=lambda n: (n.get('shot', {}).get('order', 10**9), n['id'])):
        sid = vnode['id']
        shot = vnode.get('shot') if isinstance(vnode.get('shot'), dict) else {}
        ep = shot.get('episode') or ''
        deps, dep_sources = shot_deps_all[sid]
        via = [aid for aid in deps if aid in chain_set]
        if via:
            entry = {
                'id': sid,
                'title': vnode.get('title') or sid,
                'episode': ep,
                'locked': bool(vnode.get('locked')),
                'approved': vnode.get('approved_take') is not None,
                'scene_id': shot.get('scene_id') or None,
                'via_assets': via,
                'dependency_sources': {aid: dep_sources.get(aid, []) for aid in via},
            }
            if episode is not None and ep != episode:
                other_ep_affected.append(entry)
            else:
                affected.append(entry)
                affected_ids.add(sid)
                if shot.get('scene_id'):
                    affected_scenes.add(str(shot['scene_id']).strip())
        else:
            if episode is None or ep == episode:
                unaffected.append(sid)

    # Identify unlinked same-scene candidates (clearly marked as candidates, never false edges)
    same_scene_candidates: list[dict[str, Any]] = []
    if affected_scenes:
        for vnode in video_nodes:
            sid = vnode['id']
            if sid in affected_ids:
                continue
            shot = vnode.get('shot') if isinstance(vnode.get('shot'), dict) else {}
            sc = str(shot.get('scene_id') or '').strip()
            ep = shot.get('episode') or ''
            if sc and sc in affected_scenes and (episode is None or ep == episode):
                same_scene_candidates.append({
                    'id': sid,
                    'episode': ep,
                    'scene_id': sc,
                    'locked': bool(vnode.get('locked')),
                    'reason': f'与受影响镜头同属 scene_id={sc!r}（未显式连边，请人工确认是否同场受影响）',
                })

    ep_breakdown: dict[str, list[str]] = {}
    for item in affected + other_ep_affected:
        ep_key = item['episode'] or '(default)'
        ep_breakdown.setdefault(ep_key, []).append(item['id'])

    locked_affected = [item['id'] for item in affected if item['locked']]
    next_steps: list[str] = []
    if affected:
        next_steps.append(
            f'先重做并确认资产（{", ".join(queried)}）实图与预算，再同步重拍受影响的 {len(affected)} 个镜头：'
            f'{", ".join(item["id"] for item in affected)}'
        )
    if locked_affected:
        next_steps.append(f'以下受影响镜头处于锁定状态，未自动解锁：{", ".join(locked_affected)}')
    if other_ep_affected:
        next_steps.append(
            f'另有 {len(other_ep_affected)} 个其他集镜头引用该资产：'
            f'{", ".join(item["id"] for item in other_ep_affected)}'
        )
    if same_scene_candidates:
        next_steps.append(
            f'请额外核对同场景候选镜头：{", ".join(item["id"] for item in same_scene_candidates)}'
        )

    result['asset_impact'] = {
        'queried_assets': queried,
        'resolved_chain': chain,
        'episode_filter': episode,
        'affected_shots': affected,
        'unaffected_shots': unaffected,
        'locked_affected_shots': locked_affected,
        'other_episode_affected_shots': other_ep_affected,
        'same_scene_candidates': same_scene_candidates,
        'episode_breakdown': ep_breakdown,
        'next_step': '；'.join(next_steps) if next_steps else '当前画布未发现引用该资产的视频镜头。',
    }
    return result


# ---------------------------------------------------------------------------
# Natural-language asset change detector + scoped project canvas lookup
# ---------------------------------------------------------------------------
def _extract_positive_text_for_asset_change(brief: str) -> tuple[str, bool]:
    """Strip quoted dialogue/paths and filter negated asset-keep clauses while keeping corrective contrasts."""
    raw = str(brief or '').strip()
    if not raw:
        return '', False
    advice_only = bool(_ADVICE_ONLY_RE.search(raw))

    # Strip quoted dialogue & URLs/paths using edit_decisions helper if available
    try:
        import edit_decisions
        stripped = edit_decisions._strip_for_intent_scan(raw)
    except Exception:
        stripped = re.sub(r'「[^」]{0,160}」|“[^”]{0,160}”|"[^"\n]{0,160}"', ' ', raw)
        stripped = re.sub(r'https?://\S+|[A-Za-z]:[\\/][^\s"\'<>|]+', ' ', stripped)

    # Mask out audio/post compound terms ("背景音乐", "环境音") before scanning visual words
    masked = _AUDIO_POST_MASK_RE.sub(' ', stripped)

    # Preserve positive corrective half in "不是...应该是/而是/改成..." before polarity filtering
    # Example: "不是在店里看户外广告屏 应该是店里有个电视这样的" -> "应该是店里有个电视这样的"
    preserved_corrections: list[str] = []
    for m in _CORRECTIVE_SPLIT_RE.finditer(masked):
        tail = masked[m.end():]
        seg = re.split(r'[。；;！？\n]', tail, maxsplit=1)[0].strip()
        if seg:
            preserved_corrections.append('应该改成' + seg)

    # Split clauses and discard explicit "keep original / don't change" clauses while preserving replacement verbs
    clauses = [c.strip() for c in re.split(r'[，,。；;！？!\?\n]+', masked) if c.strip()]
    kept: list[str] = []
    for clause in clauses:
        if _CORRECTIVE_SPLIT_RE.search(clause):
            # Already extracted the positive corrective half into preserved_corrections above
            continue
        if _KEEP_ORIGINAL_ASSET_RE.search(clause):
            continue
        if re.match(r'^(?:不要|别|不用|不必|无须|无需|勿|不换|不改|不重做|no\s+|don\'t\s+|do\s+not\s+)', clause, re.I):
            continue
        kept.append(clause)

    combined = ' 。 '.join(kept + preserved_corrections).strip()
    return combined, advice_only


def _load_scoped_canvas(project_dir: str | Path | None) -> tuple[str, str | None, dict[str, Any] | None]:
    """Read ONLY <project_dir>/canvas.json or <project_dir>/canvas/canvas.json (never climbs or scans siblings)."""
    if project_dir is None or not str(project_dir).strip():
        return 'no_project_dir', None, None
    try:
        base = Path(project_dir).expanduser().resolve()
    except Exception:
        return 'unreadable', None, None
    if not base.is_dir():
        return 'not_found', None, None

    for rel in ('canvas.json', str(Path('canvas') / 'canvas.json')):
        cand = base / rel
        if cand.is_symlink() or not cand.is_file():
            continue
        try:
            resolved = cand.resolve()
            resolved.relative_to(base)
            if resolved.stat().st_size > _MAX_CANVAS_JSON_BYTES:
                return 'unreadable', str(resolved), None
            data = json.loads(resolved.read_text(encoding='utf-8'))
            if isinstance(data, dict) and isinstance(data.get('nodes'), list):
                return 'found', str(resolved), data
            return 'unreadable', str(resolved), None
        except Exception:
            return 'unreadable', str(cand), None
    return 'not_found', None, None


def _match_canvas_assets_for_brief(
    doc: dict[str, Any],
    brief_raw: str,
    change_types: list[str],
) -> dict[str, Any]:
    """Match visual assets by explicit node ID or clear title token; never fabricate certainty."""
    impact_base = inspect_canvas_asset_impact(doc)
    deps_map = impact_base['asset_dependencies']
    all_visual = list(deps_map.values())
    if not all_visual:
        return {
            'matched_assets': [],
            'candidate_assets': [],
            'affected_shots': [],
            'unaffected_shots': [],
            'needs_manual_disambiguation': True,
            'manual_check_hint': '画布中暂无登记的视觉资产节点，请先确认哪些分镜共用被改动场景/人物并登记资产节点。',
        }

    # 1. Exact node ID match in brief (word-boundary / non-alnum bounded)
    matched_ids: list[str] = []
    for aid in deps_map:
        pat = re.compile(rf'(?<![A-Za-z0-9_-]){re.escape(aid)}(?![A-Za-z0-9_-])')
        if pat.search(brief_raw):
            matched_ids.append(aid)

    # 2. If no exact ID, check clear title keyword match (only meaningful >=2-char tokens like 夜市/烧烤店/老板娘)
    if not matched_ids:
        stop_tokens = {'主机位', '反打机位', '反打', '空景', '定妆', '多视板', '三视图', '优化参考', '参考', '环境', '场景', '角色'}
        for aid, info in deps_map.items():
            title = str(info.get('title') or '')
            # Extract clean CJK or alnum chunks from title
            tokens = [t for t in re.findall(r'[\u4e00-\u9fff]{2,6}|[A-Za-z][A-Za-z0-9_-]{2,}', title) if t not in stop_tokens]
            # Also try shorter 2-char prefixes like "夜市" inside "夜市主机位"
            expanded: list[str] = []
            for tok in tokens:
                expanded.append(tok)
                for suffix in ('主机位', '反打机位', '反打', '空景', '定妆', '多视板', '场景', '环境'):
                    if tok.endswith(suffix) and len(tok) - len(suffix) >= 2:
                        expanded.append(tok[:-len(suffix)])
            if any(tok in brief_raw for tok in expanded if len(tok) >= 2 and tok not in stop_tokens):
                matched_ids.append(aid)

    matched_ids = list(dict.fromkeys(matched_ids))
    if matched_ids:
        impact = inspect_canvas_asset_impact(doc, impact_assets=matched_ids)['asset_impact']
        return {
            'matched_assets': [deps_map[aid] for aid in matched_ids],
            'candidate_assets': all_visual,
            'affected_shots': impact['affected_shots'],
            'unaffected_shots': impact['unaffected_shots'],
            'locked_affected_shots': impact['locked_affected_shots'],
            'same_scene_candidates': impact['same_scene_candidates'],
            'needs_manual_disambiguation': False,
            'manual_check_hint': impact['next_step'],
        }

    # Could not uniquely identify which canvas asset is changing -> return candidates explicitly, NEVER guess!
    return {
        'matched_assets': [],
        'candidate_assets': all_visual,
        'affected_shots': [],
        'unaffected_shots': [],
        'needs_manual_disambiguation': True,
        'manual_check_hint': (
            '无法仅凭口语描述唯一确定要替换的画布资产节点；请对照 candidate_assets 中的资产及其 used_by_shots，'
            '运行 openedit canvas progress --project <项目ID> --impact-asset <资产ID> 精确反查所有受影响镜头。'
        ),
    }


def detect_asset_change(
    brief: str | None = None,
    *,
    project_dir: str | Path | None = None,
    shots: list[dict[str, Any]] | None = None,
    board_meta: dict[str, Any] | None = None,
    canvas_doc: dict[str, Any] | None = None,
    retrieval_degraded: bool = False,
) -> dict[str, Any]:
    """Detect visual/story asset redesign requests and trace affected shots without false positives."""
    change_types: list[str] = []
    matched_signals: list[str] = []
    advice_only = False

    def _add_type(ctype: str, sig: str) -> None:
        if ctype not in change_types:
            change_types.append(ctype)
        if sig and sig not in matched_signals:
            matched_signals.append(sig)

    # 1. Explicit storyboard/meta declarations (never guesses on normal first-time boards)
    if isinstance(board_meta, dict):
        meta_ac = board_meta.get('asset_change') or board_meta.get('redesign_assets')
        if isinstance(meta_ac, str) and meta_ac.strip():
            _add_type(meta_ac.strip().lower(), f'board_meta.asset_change:{meta_ac.strip()}')
        elif isinstance(meta_ac, list):
            for item in meta_ac:
                if str(item).strip():
                    _add_type(str(item).strip().lower(), f'board_meta.asset_change:{item}')
        elif isinstance(meta_ac, dict):
            for item in (meta_ac.get('change_types') or meta_ac.get('types') or []):
                if str(item).strip():
                    _add_type(str(item).strip().lower(), f'board_meta.asset_change:{item}')

    for idx, shot in enumerate(shots or ()):
        if not isinstance(shot, dict):
            continue
        sid = str(shot.get('id') or f'shot[{idx}]')
        s_ac = shot.get('asset_change') or shot.get('redesign_scope')
        if isinstance(s_ac, str) and s_ac.strip():
            _add_type(s_ac.strip().lower(), f'{sid}.asset_change:{s_ac.strip()}')
        elif isinstance(s_ac, list):
            for item in s_ac:
                if str(item).strip():
                    _add_type(str(item).strip().lower(), f'{sid}.asset_change:{item}')
        if shot.get('replaces_assets'):
            _add_type('environment', f'{sid}.replaces_assets')

    # 2. Natural-language brief detection (polarity & dialogue-quote safe)
    raw_brief = str(brief or '').strip()
    if raw_brief:
        pos_text, advice_only = _extract_positive_text_for_asset_change(raw_brief)
        if pos_text:
            for ctype, pattern in (
                ('environment', _ENV_CHANGE_RE),
                ('character', _CHAR_CHANGE_RE),
                ('prop_product', _PROP_CHANGE_RE),
                ('story_script', _STORY_CHANGE_RE),
            ):
                m = pattern.search(pos_text)
                if m:
                    _add_type(ctype, f'brief:{m.group(0)[:40]}')

    # Normalize aliases
    alias_map = {'scene': 'environment', 'location': 'environment', 'env': 'environment',
                 'cast': 'character', 'prop': 'prop_product', 'product': 'prop_product',
                 'story': 'story_script', 'script': 'story_script'}
    norm_types: list[str] = []
    for t in change_types:
        nt = alias_map.get(t, t)
        if nt in ('environment', 'character', 'prop_product', 'story_script') and nt not in norm_types:
            norm_types.append(nt)

    detected = bool(norm_types)
    has_visual = any(t in ('environment', 'character', 'prop_product') for t in norm_types)
    has_story = 'story_script' in norm_types
    rollback_stage: int | None = 0 if has_story else (1 if has_visual else None)

    # 3. Scoped canvas lookup (ONLY when change detected or canvas_doc explicitly supplied)
    warnings: list[str] = []
    canvas_lookup: dict[str, Any] = {
        'status': 'not_checked',
        'canvas_path': None,
        'matched_assets': [],
        'candidate_assets': [],
        'affected_shots': [],
        'unaffected_shots': [],
        'needs_manual_disambiguation': False,
        'manual_check_hint': '',
    }

    if detected:
        if canvas_doc is not None:
            c_status, c_path, doc_obj = 'found', None, canvas_doc
        else:
            c_status, c_path, doc_obj = _load_scoped_canvas(project_dir)
        canvas_lookup['status'] = c_status
        canvas_lookup['canvas_path'] = c_path
        if c_status == 'found' and doc_obj is not None:
            match_info = _match_canvas_assets_for_brief(doc_obj, raw_brief, norm_types)
            canvas_lookup.update(match_info)
        elif c_status == 'unreadable':
            canvas_lookup['needs_manual_disambiguation'] = True
            canvas_lookup['manual_check_hint'] = '项目画布文件无法解析，请先核查 canvas.json 完整性并人工列出所有共用该资产的镜头。'
            warnings.append('项目画布读取失败，受影响镜头清单待人工核实。')
        else:
            canvas_lookup['needs_manual_disambiguation'] = True
            canvas_lookup['manual_check_hint'] = (
                '当前目录未找到 canvas.json；请先在画布目录运行 '
                'openedit canvas progress --project <项目ID> --impact-asset <资产ID> 反查所有共用该资产的镜头（含影片后半段同场镜头），'
                '切勿凭印象只重拍单一镜头。'
            )

    if retrieval_degraded:
        warnings.append('知识检索处于降级/待核状态，资产变更评估不可视作完整审定，请人工核对指南与关联镜头。')

    next_actions: list[str] = []
    if detected:
        if advice_only:
            next_actions.append('当前为咨询请求：仅说明需回退阶段、需重做的核心资产与受影响镜头，不改动工程或发起生图/生片。')
        if has_story:
            next_actions.append('核心故事/剧本发生调整：先回退第 0 阶段重新确认故事梗概、关键台词与创意方向，再评估受影响资产与分镜。')
        if 'environment' in norm_types:
            next_actions.append('环境/场景发生变更：必须回退第 1 阶段重做干净无人环境空景（主机位 + 必要反打/多机位），禁止直接跳过资产设计只改视频提示词。')
        if 'character' in norm_types:
            next_actions.append('人物/造型发生变更：必须回退第 1 阶段重做角色定妆/多视图并核查面部与服装统一。')
        if 'prop_product' in norm_types:
            next_actions.append('核心产品/道具发生变更：必须回退第 1 阶段重做产品/道具净图并核对包装与文字细节。')
        next_actions.append('反查画布与全片所有同场/同资产关联镜头（含后半段出场镜头），避免漏改导致前后穿帮。')
        next_actions.append('将新版核心资产实图交用户确认，并重新核算全部受影响镜头的费用与授权上限后，再批量生视频。')

    return {
        'detected': detected,
        'change_types': norm_types,
        'rollback_stage': rollback_stage,
        'requires_asset_redesign': bool(detected and has_visual and not advice_only),
        'requires_user_asset_signoff': bool(detected and has_visual),
        'requires_budget_recheck': bool(detected and not advice_only),
        'advice_only': advice_only,
        'confidence': 'high' if (detected and matched_signals) else 'none',
        'matched_signals': matched_signals[:8],
        'canvas_lookup': canvas_lookup,
        'next_actions': next_actions,
        'warnings': warnings,
        'read_only': True,
    }


# ---------------------------------------------------------------------------
# Storyboard & pre-generation asset-redesign guards
# ---------------------------------------------------------------------------
def _classify_ref_detail(
    ref: Any,
    cast_bible: dict[str, Any] | None = None,
    *,
    base_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Classify a ref with strict separation between verified role (cast_bible / explicit role) and filename hint.

    Known character/historical_insert/prop entries in cast_bible or explicit cues can NEVER be washed into environment.
    """
    rpath, explicit_role = _parse_ref(ref)
    ref_id = str(ref.get('id') or ref.get('environment_id') or ref.get('asset_id') or '').strip() if isinstance(ref, dict) else ''
    norm = _norm_path(rpath, base_dir=base_dir)

    bible_role = ''
    bible_id = ''
    if isinstance(cast_bible, dict) and norm:
        for c in (cast_bible.get('characters') or []):
            if not isinstance(c, dict):
                continue
            cpaths = [c.get('ref_path')]
            rv = c.get('ref_views')
            if isinstance(rv, dict):
                cpaths.extend(rv.values())
            elif isinstance(rv, list):
                cpaths.extend(rv)
            if any(_norm_path(cp, base_dir=base_dir) == norm for cp in cpaths if cp):
                bible_role = 'character'
                bible_id = str(c.get('id') or '').strip()
                break
        if not bible_role:
            for e in (cast_bible.get('environments') or []):
                if not isinstance(e, dict):
                    continue
                epaths = [e.get('empty_plate_path'), e.get('ref_path')]
                ap = e.get('angle_plates')
                if isinstance(ap, dict):
                    epaths.extend(ap.values())
                elif isinstance(ap, list):
                    epaths.extend(ap)
                if any(_norm_path(ep, base_dir=base_dir) == norm for ep in epaths if ep):
                    erole = str(e.get('role') or '').lower()
                    ename = f"{e.get('id', '')} {e.get('name', '')} {rpath}"
                    bible_id = str(e.get('id') or '').strip()
                    if 'hist' in erole or 'flashback' in erole or _HIST_INSERT_HINT_RE.search(ename):
                        bible_role = 'historical_insert'
                    else:
                        bible_role = 'environment'
                    break
        if not bible_role:
            for p in (cast_bible.get('props') or []):
                if isinstance(p, dict) and _norm_path(p.get('ref_path'), base_dir=base_dir) == norm:
                    bible_role = 'prop_product'
                    bible_id = str(p.get('id') or '').strip()
                    break

    exp_mapped = ''
    if explicit_role:
        if any(k in explicit_role for k in ('hist', 'flashback', 'archive', 'insert')):
            exp_mapped = 'historical_insert'
        elif any(k in explicit_role for k in ('char', 'actor', 'cast', 'portrait', 'multiview', 'turnaround')):
            exp_mapped = 'character'
        elif any(k in explicit_role for k in ('prop', 'product', 'bottle', 'packaging')):
            exp_mapped = 'prop_product'
        elif any(k in explicit_role for k in ('env', 'scene', 'location', 'backdrop', 'plate')):
            exp_mapped = 'environment'
        elif 'keyframe' in explicit_role or 'frame' in explicit_role:
            exp_mapped = 'keyframe'

    fname = Path(rpath).name if rpath else ''
    hint_role = 'unknown'
    if fname:
        if _CHAR_REF_HINT_RE.search(fname):
            hint_role = 'character'
        elif _HIST_INSERT_HINT_RE.search(fname):
            hint_role = 'historical_insert'
        elif _PROP_REF_HINT_RE.search(fname):
            hint_role = 'prop_product'
        elif _ENV_REF_HINT_RE.search(fname):
            hint_role = 'environment'

    # Known character/historical_insert/prop in cast_bible cannot be washed into environment by role/filename
    role_conflict = False
    if bible_role:
        if exp_mapped and exp_mapped != bible_role and bible_role in ('character', 'historical_insert', 'prop_product'):
            verified_role = bible_role
            role_conflict = True
        else:
            verified_role = bible_role
    elif exp_mapped:
        if exp_mapped == 'environment' and hint_role in ('character', 'historical_insert'):
            verified_role = hint_role
            role_conflict = True
        else:
            verified_role = exp_mapped
    else:
        verified_role = 'unknown'

    return {
        'path': rpath,
        'norm_path': norm,
        'verified_role': verified_role,
        'hint_role': hint_role,
        'bible_id': bible_id,
        'ref_id': ref_id,
        'role_conflict': role_conflict,
    }


def _classify_ref_role(
    ref: Any,
    cast_bible: dict[str, Any] | None = None,
    *,
    base_dir: str | Path | None = None,
) -> str:
    """Return strictly verified ref role (character | environment | historical_insert | prop_product | keyframe | unknown)."""
    return _classify_ref_detail(ref, cast_bible, base_dir=base_dir)['verified_role']


def _resolve_local_ref_str(val: Any, base_dir: Path | None) -> Any:
    if base_dir is None or not isinstance(val, str):
        return val
    raw = val.strip()
    if not raw or '://' in raw or '\0' in raw:
        return val
    p = Path(raw).expanduser()
    if p.is_absolute():
        return val
    return str((base_dir / p).resolve())


def resolve_board_relative_paths(
    *,
    refs: list[Any] | None = None,
    cast_bible: dict[str, Any] | None = None,
    base_dir: str | Path | None = None,
) -> tuple[list[Any] | None, dict[str, Any] | None]:
    """Resolve relative local ref paths on supported shot.refs and cast_bible fields against base_dir."""
    bdir = Path(base_dir).expanduser().resolve() if base_dir is not None else None
    out_refs = refs
    if bdir is not None and isinstance(refs, list):
        resolved_list: list[Any] = []
        for item in refs:
            if isinstance(item, str):
                resolved_list.append(_resolve_local_ref_str(item, bdir))
            elif isinstance(item, dict):
                cp = dict(item)
                for pk in ('path', 'file'):
                    if pk in cp and isinstance(cp[pk], str):
                        cp[pk] = _resolve_local_ref_str(cp[pk], bdir)
                resolved_list.append(cp)
            else:
                resolved_list.append(item)
        out_refs = resolved_list

    out_bible = cast_bible
    if bdir is not None and isinstance(cast_bible, dict):
        nb = dict(cast_bible)
        if isinstance(nb.get('characters'), list):
            new_chars = []
            for c in nb['characters']:
                if not isinstance(c, dict):
                    new_chars.append(c)
                    continue
                nc = dict(c)
                if 'ref_path' in nc:
                    nc['ref_path'] = _resolve_local_ref_str(nc['ref_path'], bdir)
                if isinstance(nc.get('ref_views'), dict):
                    nc['ref_views'] = {k: _resolve_local_ref_str(v, bdir) for k, v in nc['ref_views'].items()}
                elif isinstance(nc.get('ref_views'), list):
                    nc['ref_views'] = [_resolve_local_ref_str(v, bdir) for v in nc['ref_views']]
                new_chars.append(nc)
            nb['characters'] = new_chars
        if isinstance(nb.get('environments'), list):
            new_envs = []
            for e in nb['environments']:
                if not isinstance(e, dict):
                    new_envs.append(e)
                    continue
                ne = dict(e)
                for ek in ('empty_plate_path', 'ref_path'):
                    if ek in ne:
                        ne[ek] = _resolve_local_ref_str(ne[ek], bdir)
                if isinstance(ne.get('angle_plates'), dict):
                    ne['angle_plates'] = {k: _resolve_local_ref_str(v, bdir) for k, v in ne['angle_plates'].items()}
                elif isinstance(ne.get('angle_plates'), list):
                    ne['angle_plates'] = [_resolve_local_ref_str(v, bdir) for v in ne['angle_plates']]
                new_envs.append(ne)
            nb['environments'] = new_envs
        if isinstance(nb.get('props'), list):
            new_props = []
            for p_item in nb['props']:
                if not isinstance(p_item, dict):
                    new_props.append(p_item)
                    continue
                np_item = dict(p_item)
                if 'ref_path' in np_item:
                    np_item['ref_path'] = _resolve_local_ref_str(np_item['ref_path'], bdir)
                new_props.append(np_item)
            nb['props'] = new_props
        out_bible = nb
    return out_refs, out_bible


def _board_meta_applies_to_shot(shot: dict[str, Any], board_meta: dict[str, Any] | None) -> bool:
    """Check whether board-level redesign metadata scopes to this shot without leaking across episodes/shots."""
    if not isinstance(board_meta, dict):
        return False
    b_ep = str(board_meta.get('episode') or '').strip()
    s_ep = str(shot.get('episode') or '').strip()
    if b_ep and s_ep and b_ep != s_ep:
        return False
    for scope_key in ('asset_change', 'redesign_scope'):
        raw = board_meta.get(scope_key)
        if not isinstance(raw, dict):
            continue
        eps = raw.get('episodes')
        if isinstance(eps, list) and eps and s_ep and s_ep not in {str(x).strip() for x in eps}:
            return False
        sids = raw.get('shots') or raw.get('affected_shots')
        if isinstance(sids, list) and sids:
            sid = str(shot.get('id') or '').strip()
            allowed_sids = {
                str(x.get('id') if isinstance(x, dict) else x).strip()
                for x in sids
                if (isinstance(x, dict) and str(x.get('id') or '').strip()) or (not isinstance(x, dict) and str(x).strip())
            }
            if sid and allowed_sids and sid not in allowed_sids:
                return False
        scids = raw.get('scene_ids')
        if isinstance(scids, list) and scids:
            sc = str(shot.get('scene_id') or '').strip()
            if sc not in {str(x).strip() for x in scids}:
                return False
    return True


def _shot_declared_redesign_types(shot: dict[str, Any], board_meta: dict[str, Any] | None = None) -> list[str]:
    """Identify explicit asset-redesign types for a storyboard shot without false positives or cross-episode leaks."""
    found: list[str] = []

    def _add(t: str) -> None:
        alias = {'scene': 'environment', 'location': 'environment', 'env': 'environment',
                 'cast': 'character', 'prop': 'prop_product', 'product': 'prop_product'}
        nt = alias.get(t.strip().lower(), t.strip().lower())
        if nt in ('environment', 'character', 'prop_product') and nt not in found:
            found.append(nt)

    sources = [shot]
    if _board_meta_applies_to_shot(shot, board_meta):
        sources.insert(0, board_meta)

    for src in sources:
        if not isinstance(src, dict):
            continue
        raw = src.get('asset_change') or src.get('redesign_assets') or src.get('redesign_scope')
        if isinstance(raw, str) and raw.strip():
            _add(raw)
        elif isinstance(raw, list):
            for x in raw:
                if str(x).strip():
                    _add(str(x))
        elif isinstance(raw, dict):
            for x in (raw.get('change_types') or raw.get('types') or []):
                if str(x).strip():
                    _add(str(x))
        if src.get('replaces_assets'):
            _add('environment')

    title = str(shot.get('title') or '')
    meta_intent = (
        str((board_meta or {}).get('director_intent') or '')
        if _board_meta_applies_to_shot(shot, board_meta)
        else ''
    )
    retake_probe = f'{title} {meta_intent}'.strip()
    if retake_probe and re.search(r'(重拍|重做|换景|换场|改成|换成|替代|redesign|retake|replace)', retake_probe, re.I):
        det = detect_asset_change(f'{title} {shot.get("script") or ""} {meta_intent}')
        for t in det['change_types']:
            _add(t)

    return found


def check_storyboard_asset_redesign(
    shots: list[dict[str, Any]] | None,
    *,
    board_meta: dict[str, Any] | None = None,
    cast_bible: dict[str, Any] | None = None,
    base_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Ensure shots declaring an asset redesign attach a real verified matching new asset."""
    errors: list[str] = []
    warnings: list[str] = []
    checked_shots: list[dict[str, Any]] = []

    bible = cast_bible if isinstance(cast_bible, dict) else (
        board_meta.get('cast_bible') if isinstance(board_meta, dict) and isinstance(board_meta.get('cast_bible'), dict) else {}
    )
    envs_by_id = {
        str(e.get('id')).strip(): e
        for e in (bible.get('environments') or [])
        if isinstance(e, dict) and e.get('id')
    }
    chars_by_id = {
        str(c.get('id')).strip(): c
        for c in (bible.get('characters') or [])
        if isinstance(c, dict) and c.get('id')
    }
    props_by_id = {
        str(p.get('id')).strip(): p
        for p in (bible.get('props') or [])
        if isinstance(p, dict) and p.get('id')
    }

    for idx, shot in enumerate(shots or ()):
        if not isinstance(shot, dict):
            continue
        gen_mode = str(shot.get('generation_mode') or '').strip().lower()
        ref_strategy = str(shot.get('reference_strategy') or '').strip().lower()
        has_bound_refs = bool(shot.get('refs') or shot.get('asset_nodes') or shot.get('replaces_assets'))
        if (gen_mode == 't2v' or ref_strategy == 'pure_t2v') and not has_bound_refs:
            continue
        redesign_types = _shot_declared_redesign_types(shot, board_meta)
        if not redesign_types:
            continue
        sid = str(shot.get('id') or f'shot[{idx}]')
        refs = list(shot.get('refs') or [])
        details = [_classify_ref_detail(r, bible, base_dir=base_dir) for r in refs]
        roles = [d['verified_role'] for d in details]

        # Reject refs matching explicitly replaced old assets
        replaced_old_ids = {
            str(x).strip()
            for x in (shot.get('replaces_assets') if isinstance(shot.get('replaces_assets'), list) else ([shot['replaces_assets']] if shot.get('replaces_assets') else []))
            if str(x).strip()
        }
        for d in details:
            if d['role_conflict']:
                errors.append(
                    f'{sid}: 参考图 {Path(d["path"]).name or d["path"]} 与已知 {d["verified_role"]} 分类冲突，禁止伪装为新主景环境。'
                )
            if replaced_old_ids and (d['bible_id'] in replaced_old_ids or d['ref_id'] in replaced_old_ids):
                errors.append(
                    f'{sid}: 参考图仍引用已被替换的旧资产 {d["bible_id"] or d["ref_id"]}，请移除旧图仅保留新版参考。'
                )

        shot_missing: list[str] = []
        if 'environment' in redesign_types:
            env_id = str(shot.get('environment_id') or '').strip()
            valid_env_refs = [
                d for d in details
                if d['verified_role'] == 'environment'
                and (not replaced_old_ids or (d['bible_id'] not in replaced_old_ids and d['ref_id'] not in replaced_old_ids))
            ]
            if env_id:
                if env_id in envs_by_id:
                    matched_target = [
                        d for d in valid_env_refs
                        if d['bible_id'] == env_id or (not d['bible_id'] and d['ref_id'] == env_id)
                    ]
                else:
                    matched_target = [
                        d for d in valid_env_refs
                        if (not d['bible_id']) and (not d['ref_id'] or d['ref_id'] == env_id)
                    ]
                has_main_env = bool(matched_target)
            else:
                has_main_env = bool(valid_env_refs)

            if not has_main_env:
                shot_missing.append('environment')
                only_kinds = sorted({d['verified_role'] if d['verified_role'] != 'unknown' else f'hint:{d["hint_role"]}' for d in details})
                if any(d['verified_role'] == 'unknown' and d['hint_role'] == 'environment' for d in details):
                    warnings.append(
                        f'{sid}: 文件名仅作建议提示不能自动认定为新主景；请在 cast_bible.environments 登记该图路径或使用 {{"path": "...", "role": "environment"}} 显式声明。'
                    )
                errors.append(
                    f'{sid}: 已声明/涉及环境场景重做，但缺少可核验的新主景无人空景参考图'
                    + (f'（目标 environment_id={env_id!r}）' if env_id else '')
                    + f'（当前参考分类：{only_kinds or ["无"]}；人物图、历史闪回图、未登记路径或其他场景不得冒充）。'
                )

        if 'character' in redesign_types:
            target_cast = [str(c).strip() for c in (shot.get('cast') or []) if str(c).strip()]
            valid_char_refs = [
                d for d in details
                if d['verified_role'] == 'character'
                and (not replaced_old_ids or (d['bible_id'] not in replaced_old_ids and d['ref_id'] not in replaced_old_ids))
            ]
            if target_cast and any(c in chars_by_id for c in target_cast):
                has_char = any(d['bible_id'] in target_cast or (not d['bible_id'] and d['ref_id'] in target_cast) for d in valid_char_refs)
            else:
                has_char = bool(valid_char_refs)
            if not has_char:
                shot_missing.append('character')
                errors.append(f'{sid}: 已声明/涉及人物造型重做，但缺少在 refs 中实际传入并可核验的新版角色定妆/多视图参考（仅填 cast ID 不放行）。')

        if 'prop_product' in redesign_types:
            target_props = [str(p).strip() for p in (shot.get('prop_ids') or []) if str(p).strip()]
            valid_prop_refs = [
                d for d in details
                if d['verified_role'] == 'prop_product'
                and (not replaced_old_ids or (d['bible_id'] not in replaced_old_ids and d['ref_id'] not in replaced_old_ids))
            ]
            if target_props and any(p in props_by_id for p in target_props):
                has_prop = any(d['bible_id'] in target_props or (not d['bible_id'] and d['ref_id'] in target_props) for d in valid_prop_refs)
            else:
                has_prop = bool(valid_prop_refs)
            if not has_prop:
                shot_missing.append('prop_product')
                errors.append(f'{sid}: 已声明/涉及核心产品/道具重做，但缺少在 refs 中实际传入并可核验的新版产品/道具净图参考（仅填 prop_ids 不放行）。')

        checked_shots.append({
            'id': sid,
            'redesign_types': redesign_types,
            'ref_roles': roles,
            'missing_asset_types': shot_missing,
        })

    return {
        'status': 'failed' if errors else 'passed',
        'errors': list(dict.fromkeys(errors)),
        'warnings': list(dict.fromkeys(warnings)),
        'checked_shots': checked_shots,
    }


def _approved_visual_take(node: dict[str, Any] | None) -> tuple[str, str, bool]:
    """Return (normalized_local_path, sha256, disk_ok) strictly for a node's CURRENT approved take."""
    if not isinstance(node, dict) or not is_visual_asset_node(node):
        return '', '', False
    chosen = node.get('approved_take')
    takes = node.get('takes') or []
    if chosen is None or not (0 <= chosen < len(takes)):
        return '', '', False
    take = takes[chosen]
    lp = str((take or {}).get('local_path') or '').strip()
    sha = str((take or {}).get('sha256') or '').strip().lower()
    if not lp or not Path(lp).is_file():
        return _norm_path(lp), sha, False
    if sha:
        ok = file_hash.matches(lp, sha)
    else:
        try:
            sha = file_hash.sha256(lp).lower()
            ok = True
        except OSError:
            ok = False
    return _norm_path(lp), sha, ok


def match_approved_visual_nodes_for_images(
    doc: dict[str, Any],
    ref_images: list[str] | None,
) -> list[str]:
    """Match passed ref_images strictly against CURRENT approved visual takes (never unapproved takes)."""
    if not isinstance(doc, dict) or not ref_images:
        return []
    matched: list[str] = []
    nodes_map = {n['id']: n for n in (doc.get('nodes') or []) if isinstance(n, dict) and n.get('id') and is_visual_asset_node(n)}
    approved_index: list[tuple[str, str, str, bool]] = []
    for aid, anode in nodes_map.items():
        np_a, sha_a, ok_a = _approved_visual_take(anode)
        if np_a or sha_a:
            approved_index.append((aid, np_a, sha_a, ok_a))
    for img in ref_images:
        np_img = _norm_path(img)
        img_sha = ''
        p = Path(str(img)).expanduser()
        if p.is_file():
            try:
                img_sha = file_hash.sha256(p).lower()
            except OSError:
                pass
        for aid, np_a, sha_a, ok_a in approved_index:
            if not ok_a:
                continue
            if (np_img and np_a and np_img == np_a) or (img_sha and sha_a and img_sha == sha_a):
                if aid not in matched:
                    matched.append(aid)
    return matched


def _classify_canvas_visual_node_role(
    doc: dict[str, Any],
    node_id: str,
    *,
    shot: dict[str, Any] | None = None,
    graph: dict[str, dict[str, list[str]]] | None = None,
    _visited: set[str] | None = None,
) -> tuple[str, str]:
    """Strictly classify an approved canvas visual asset node using ONLY explicit verifiable bindings."""
    visited = set(_visited or ())
    if node_id in visited:
        return 'unknown', ''
    visited.add(node_id)

    nodes_by_id = {n['id']: n for n in (doc.get('nodes') or []) if isinstance(n, dict) and n.get('id')}
    anode = nodes_by_id.get(node_id)
    if not anode or not is_visual_asset_node(anode):
        return 'unknown', ''
    bible = doc.get('cast_bible') if isinstance(doc.get('cast_bible'), dict) else {}
    chosen = anode.get('approved_take')
    takes = anode.get('takes') or []
    lp = str((takes[chosen] if chosen is not None and 0 <= chosen < len(takes) else {}).get('local_path') or '')
    np_lp = _norm_path(lp)

    det = _classify_ref_detail({'path': lp, 'role': str(anode.get('asset_role') or '')}, bible)
    if det['verified_role'] != 'unknown':
        return det['verified_role'], det['bible_id'] or node_id

    # Negative guard: historical insert markers can never be promoted to main environment
    label = f"{node_id} {anode.get('title', '')} {Path(lp).name if lp else ''}"
    is_hist_marker = bool(_HIST_INSERT_HINT_RE.search(label))
    if is_hist_marker:
        return 'historical_insert', ''

    # Explicit role declaration on shot.refs whose path matches this approved node's local_path
    s_obj = shot if isinstance(shot, dict) else {}
    if np_lp:
        for ref in (s_obj.get('refs') or []):
            rdet = _classify_ref_detail(ref, bible)
            if rdet['norm_path'] == np_lp and rdet['verified_role'] != 'unknown' and not rdet['role_conflict']:
                return rdet['verified_role'], rdet['bible_id'] or rdet['ref_id'] or node_id

    # Exact explicit shot target ID bindings (environment_id / cast / prop_ids)
    s_env = str(s_obj.get('environment_id') or '').strip()
    if s_env and node_id == s_env and not _CHAR_REF_HINT_RE.search(label):
        return 'environment', node_id
    if node_id in {str(c).strip() for c in (s_obj.get('cast') or []) if str(c).strip()}:
        return 'character', node_id
    if node_id in {str(p).strip() for p in (s_obj.get('prop_ids') or []) if str(p).strip()}:
        return 'prop_product', node_id

    # Explicit --replaces chain: only inherit a strictly verified role from the replaced target!
    g = graph or compute_replaces_graph(doc)
    for old_id in list(g.get('replaces', {}).get(node_id) or []):
        old_role, old_target = _classify_canvas_visual_node_role(
            doc, old_id, shot=shot, graph=g, _visited=visited,
        )
        if old_role in ('environment', 'character', 'prop_product'):
            return old_role, old_target or old_id
    return 'unknown', ''


def check_canvas_generation_asset_blockers(
    doc: dict[str, Any],
    node_id: str,
    *,
    kind: str,
    prompt: str = '',
    ref_nodes: list[str] | None = None,
    ref_images: list[str] | None = None,
    connect_from: list[str] | None = None,
) -> list[str]:
    """Return hard, non-force-bypassable asset blockers before staging or submitting paid canvas generation."""
    if kind != 'video' or not isinstance(doc, dict):
        return []
    nodes_by_id = {n['id']: n for n in (doc.get('nodes') or []) if isinstance(n, dict) and n.get('id')}
    node = nodes_by_id.get(node_id)
    shot = node.get('shot') if isinstance(node, dict) and isinstance(node.get('shot'), dict) else {}
    graph = compute_replaces_graph(doc)

    passed_ref_nodes = [str(r).strip() for r in (ref_nodes or []) if str(r).strip()]
    passed_ref_node_set = set(passed_ref_nodes)
    linked_deps, _ = _resolve_shot_declared_visual_deps(doc, node, include_edges=True) if node is not None else ([], {})
    has_existing_visual_bindings = bool(
        passed_ref_nodes
        or ref_images
        or shot.get('asset_nodes')
        or any(compute_effective_approved_replacements(aid, graph) for aid in linked_deps)
    )
    gen_mode = str(shot.get('generation_mode') or '').strip().lower()
    ref_strategy = str(shot.get('reference_strategy') or '').strip().lower()
    if (gen_mode == 't2v' or ref_strategy == 'pure_t2v') and not has_existing_visual_bindings:
        return []

    blockers: list[str] = []

    # Map passed ref_images to normalized paths & file SHA-256
    passed_img_entries: list[tuple[str, str, str]] = []
    for img in (ref_images or []):
        np = _norm_path(img)
        sha = ''
        p = Path(str(img)).expanduser()
        if p.is_file():
            try:
                sha = file_hash.sha256(p).lower()
            except OSError:
                pass
        if np or sha:
            passed_img_entries.append((str(img), np, sha))

    # Inspect passed ref_images against all visual asset nodes (reject superseded & tampered sources)
    verified_passed_nodes: set[str] = set()
    for rid in passed_ref_nodes:
        anode = nodes_by_id.get(rid)
        if not anode or not is_visual_asset_node(anode):
            continue
        eff_reps = compute_effective_approved_replacements(rid, graph)
        if eff_reps:
            blockers.append(
                f'参考资产 {rid} 已被已采用的新版资产 {", ".join(eff_reps)} 取代；'
                f'请移除旧资产并仅传新版 --ref-node ({", ".join(eff_reps)})（禁止新旧混传或继续沿用旧版）。'
            )
            continue
        _, _, ok_a = _approved_visual_take(anode)
        if ok_a:
            verified_passed_nodes.add(rid)

    visual_nodes = {aid: n for aid, n in nodes_by_id.items() if is_visual_asset_node(n)}
    for raw_img, np_img, img_sha in passed_img_entries:
        for aid, anode in visual_nodes.items():
            eff_reps = compute_effective_approved_replacements(aid, graph)
            all_take_paths = _node_local_paths(anode)
            all_take_shas = {
                str((t or {}).get('sha256') or '').strip().lower()
                for t in (anode.get('takes') or [])
                if isinstance(t, dict) and (t or {}).get('sha256')
            }
            matches_any_take = bool((np_img and np_img in all_take_paths) or (img_sha and img_sha in all_take_shas))
            if eff_reps and matches_any_take:
                blockers.append(
                    f'传入参考图 {Path(raw_img).name} 对应已被新版 {", ".join(eff_reps)} 取代的旧资产 {aid}；'
                    f'请改传新版实图并移除旧资产（禁止旧路径/拷贝图绕过或新旧混传）。'
                )
                continue
            np_app, sha_app, ok_app = _approved_visual_take(anode)
            matches_approved = bool((np_img and np_app and np_img == np_app) or (img_sha and sha_app and img_sha == sha_app))
            if matches_approved:
                if not ok_app:
                    blockers.append(
                        f'参考图 {Path(raw_img).name} 对应的源资产 {aid} 未采用或原磁盘文件已损坏/被修改，禁止借拷贝图绕过核验。'
                    )
                else:
                    verified_passed_nodes.add(aid)
            elif anode.get('approved_take') is not None and matches_any_take:
                blockers.append(
                    f'传入参考图 {Path(raw_img).name} 对应资产 {aid} 的旧版/未采用版本；'
                    f'请仅传当前已采用版本（禁止旧版本或新旧混传）。'
                )

    def _asset_is_actually_passed(aid: str) -> bool:
        return aid in verified_passed_nodes

    # 2. Check explicit shot.asset_nodes AND linked deps with transitive approved replacements
    explicit_asset_nodes = [str(a).strip() for a in (shot.get('asset_nodes') or []) if str(a).strip()]
    superseded_declared: set[str] = set()
    for aid_s in explicit_asset_nodes:
        anode = nodes_by_id.get(aid_s)
        if anode is None or not is_visual_asset_node(anode):
            blockers.append(f'{node_id}: 分镜声明的依赖资产 {aid_s} 不存在或不是视觉资产，禁止直接生片。')
            continue
        eff_reps = compute_effective_approved_replacements(aid_s, graph)
        if eff_reps:
            superseded_declared.add(aid_s)
            blockers.append(
                f'{node_id}: shot.asset_nodes 仍声明已过期的旧资产 {aid_s}（已被新版 {", ".join(eff_reps)} 取代）；'
                f'请先更新分镜 asset_nodes 为新版 {", ".join(eff_reps)} 后再仅传新版实图发起生片。'
            )
            continue
        snap = snapshot_visual_asset(doc, aid_s, check_disk=True, replaces_graph=graph)
        if snap['approved_take'] is None or not snap['disk_ok']:
            blockers.append(f'{node_id}: 分镜声明的依赖资产 {aid_s} 尚未采用或本地文件损坏，请先完成实图确认。')
        elif not _asset_is_actually_passed(aid_s):
            blockers.append(
                f'{node_id}: 分镜声明的已采用资产 {aid_s} 未传入 --ref-node / --ref-image（仅写进提示词或 connect_from 不算绑定），'
                '请将该资产实图实际传入生成参考。'
            )

    required_new_assets: list[str] = []
    for aid in linked_deps:
        if aid in superseded_declared:
            continue
        for rep_id in compute_effective_approved_replacements(aid, graph):
            if rep_id not in required_new_assets:
                required_new_assets.append(rep_id)
    for rep_id in required_new_assets:
        if not _asset_is_actually_passed(rep_id):
            blockers.append(
                f'{node_id}: 关联旧资产已有已采用新版 {rep_id}，但本次生片未将 {rep_id} 实际传入 --ref-node / --ref-image'
                '（仅改提示词或连线不放行）；请传入新版实图后再提交。'
            )

    # 3. Redesign check from shot metadata (scoped, never inheriting global doc.director_intent) OR explicit prompt verbs
    scoped_doc_meta = {k: doc[k] for k in ('asset_change', 'redesign_scope', 'episode') if k in doc}
    redesign_types = list(_shot_declared_redesign_types(shot, scoped_doc_meta or None))
    if prompt and prompt.strip():
        pos_prompt, _ = _extract_positive_text_for_asset_change(prompt)
        if pos_prompt and re.search(
            r'(?:换景|换场|更换|替换|重做|重新做|重新设计|重设|改成|换成|搬到|换到|改到|redesign|replace|swap|redo)',
            pos_prompt,
            re.IGNORECASE,
        ):
            p_det = detect_asset_change(prompt)
            for ct in p_det['change_types']:
                if ct in ('environment', 'character', 'prop_product') and ct not in redesign_types:
                    redesign_types.append(ct)

    if redesign_types:
        # Strictly verify ONLY from actually-passed APPROVED canvas nodes (unmatched raw_img never bypasses!)
        passed_role_pairs: list[tuple[str, str]] = []
        for aid in sorted(verified_passed_nodes):
            passed_role_pairs.append(_classify_canvas_visual_node_role(doc, aid, shot=shot, graph=graph))

        found_roles = {r for r, _ in passed_role_pairs}
        if 'environment' in redesign_types:
            target_env = str(shot.get('environment_id') or '').strip()
            env_matches = [bid for r, bid in passed_role_pairs if r == 'environment']
            if target_env:
                target_terms = set(compute_effective_approved_replacements(target_env, graph)) | {target_env}
                env_ok = any(bid in target_terms for bid in env_matches)
            else:
                env_ok = bool(env_matches)
            if not env_ok:
                shown = sorted(found_roles) or ['无已采用且可核验的目标资产']
                blockers.append(
                    f'{node_id}: 镜头涉及环境场景重做，必须实际传入已采用并可核验的新主景环境参考'
                    + (f'（目标 environment_id={target_env!r}）' if target_env else '')
                    + f'；当前实传参考仅核验出 {shown}（未采用图、未知图、人物图、历史插入图或 connect_from 连线均不放行）。'
                )
        if 'character' in redesign_types and 'character' not in found_roles:
            blockers.append(f'{node_id}: 镜头涉及人物造型重做，但未实际传入已采用且可核验的新版角色参考。')
        if 'prop_product' in redesign_types and 'prop_product' not in found_roles:
            blockers.append(f'{node_id}: 镜头涉及核心产品/道具重做，但未实际传入已采用且可核验的新版产品/道具参考。')

    _ = connect_from
    return list(dict.fromkeys(blockers))
