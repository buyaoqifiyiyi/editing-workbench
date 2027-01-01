"""One pure open-source whitelist, schemas, backend catalog, and BM25 knowledge retrieval."""
from collections import Counter
import json
import math
from pathlib import Path
import re
import sys
import unicodedata

from .ec_motion_bindings import (
    EC_MOTION_RECIPE_BINDINGS,
    match_recipe_bindings,
)

RUNTIME = Path(__file__).resolve().parent / 'runtime'

FILMCRAFT_SEARCH_BINS_TOOL = {
    'name': 'openedit_search_bins',
    'description': 'List saved and unsaved FilmCraft search bins with IDs for project.searchBinItems.',
    'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
}

_CORE = {
    'doctor': 'Diagnose local open-source FilmCraft, EffectCraft, FFmpeg, GPU, and AI dependencies.',
    'capabilities': 'Describe open-source capabilities and optionally query live FilmCraft/EffectCraft commands.',
    'inspect': 'Probe local media, list embedded subtitle streams and extract sample frames.',
    'reference': 'Extract reference frames and scene cuts via FFmpeg.',
    'normalize-media': 'Normalize VFR or exotic-codec video to CFR H.264/AAC or ProRes for FilmCraft ingest.',
    'validate': 'Validate an open edit-plan.json (v1/v2) and probe all local media dependencies.',
    'build': 'Compile an edit plan into EffectCraft/HyperFrames/Blender ProRes 4444 overlays, a FilmCraft .fcproj project, optional previews, and optional verified export.',
    'preview': 'Render PNG review frames from a FilmCraft sequence or an EffectCraft composition.',
    'export': 'Export an existing FilmCraft .fcproj project and verify output streams with ffprobe and strict ffmpeg decode.',
    'render-overlay': 'Build and verify a standalone EffectCraft, HyperFrames, or Blender RGBA PNG and ProRes 4444 alpha .mov overlay.',
    'hyperframes-catalog': 'Search the official HyperFrames catalog (~448 blocks & components) or install items into a project directory for overlays[].html.',
    'contract-check': 'Verify live FilmCraft/EffectCraft MCP tools, required commands, and a miniature E2E strict-decode build.',
    'upstream-check': 'Review upstream Craft releases, FFmpeg, HyperFrames, scene detection and offline model revisions.',
    'upstream-upgrade': 'Download, SHA-256 verify, sandbox contract-check, and promote passing upstream Craft releases.',
    'filmcraft-exec': 'Run native FilmCraft JSON commands on the selected project.',
    'effectcraft-exec': 'Run native EffectCraft JSON commands or an AE-style JSX script.',
}

_SCRIPTS = {
    'multicam-preview': ('multicam_preview.py', 'Compare FilmCraft camera angles at one program frame in a labeled PNG grid.'),
    'effectcraft-layout': ('effectcraft_layout.py', 'Align or distribute unlocked EffectCraft layers and save a new editable project.'),
    'craft-session': ('craft_stdio.py', 'Open a native MCP stream headlessly or connect it to an existing local desktop.'),
    'craft-cli': ('craft_cli.py', 'Discover and run supported headless CLI actions including FilmCraft media probing and EffectCraft template rendering.'),
    'craft-tools': ('craft_tools.py', 'List or run native FilmCraft/EffectCraft tools headlessly or in an existing local desktop session.'),
    'caption-export': ('filmcraft_caption_export.py', 'Export FilmCraft subtitle tracks with text and frame-timing readback, including broadcast caption formats.'),
    'media-qc': ('media_qc.py', 'Find black frames, frozen video and silence in a finished media file.'),
    'voiceover': ('voiceover.py', 'Synthesize narration with a local Piper voice into a new mono PCM WAV for the timeline.'),
    'timeline': ('timeline_edit.py', 'Read tracks, clip speeds and source ranges, captions and review markers. Save edits including sequence.liftRange (leave a gap), sequence.cutRange (close it), sequence.makeCaptionedSubsequence (copy a frame range and trim its captions), clip replacement from the bin or Source Monitor including Match Frame, graphic text and character styles by layer, frame holds, color presets, LUTs, shot matches, mask tracking over a sequence frame range (masks.track), Essential Sound roles, dialogue loudness matching and music ducking, offline transcript.importWords, or captions.restoreEmbedded to recover editable source subtitles as a new project version.'),
    'resume-export': ('resume_export.py', 'Export H.264 or AV1 with verified restartable video segments and a continuous audio mix.'),
    'stabilize': ('stabilize.py', 'Two-pass local vid.stab camera stabilization with optional audio retained.'),
    'caption-review': ('caption_review.py', 'Locate a native caption or graphic text layer in the active sequence, optionally revise it in a new project, and render its composited frame.'),
    'practice-compare': ('practice_compare.py', 'Render bounded side-by-side comparison video from two local ranges.'),
    'music-fit': ('music_fit.py', 'Self-review a cut against its own music without a reference video: beat hits vs chance, cut density vs music energy, drops and ending.'),
    'mesh-avatar': ('mesh_avatar.py', 'Probe status and build/pack/render true 2D layered mesh Live2D transparent character animation (blink, hair spring physics, breathing, 2.5D head turn) via Mesh Avatar Studio.'),
    'layout-tracks': ('layout_tracks.py', 'Compact safe non-overlapping overlay video tracks while preserving layer order.'),
    'music-edit': ('music_edit.py', 'Prepare bounded media, run configured multimodal model analysis/review, and compile frame-clock open edit plans.'),
    'beats': ('beats.py', 'Detect offline candidate beats from a selected local audio interval using librosa.'),
    'beat-apply': ('beat_apply.py', 'Apply every-N candidate-beat cuts or beat marks into a new validated edit plan.'),
    'denoise-audio': ('offline_denoise.py', 'Create DeepFilterNet neural-denoised or FFT-denoised PCM audio excerpts.'),
    'reverse': ('reverse_media.py', 'Create bounded reversed video source media with explicit audio policy.'),
    'migrate': ('migrate.py', 'Diagnose and remap media root paths cleanly between devices or folders.'),
    'transcribe': ('transcribe.py', 'Offline ASR transcription with faster-whisper and optional WhisperX forced alignment / diarization.'),
    'separate': ('separate.py', 'Offline stem separation using caller-supplied Demucs ONNX weights.'),
    'ducking': ('ducking.py', 'Generate measured music ducking volume keyframes from speech/vocals.'),
    'captions': ('captions.py', 'Map transcript or SRT cues into editable captions and optional karaoke highlights.'),
    'tracking': ('tracking.py', 'Offline single-object ROI tracking via OpenCV CSRT.'),
    'tracking-apply': ('tracking_apply.py', 'Apply tracked trajectory into position keyframes on an edit plan.'),
    'mixed-media': ('mixed_media.py', 'Offline multi-track LK/homography mixed-media tracking, EffectCraft keyframe bridge, occluded compositing, and drift/diversity audit.'),
    'sam2': ('sam2_mask.py', 'Optional Meta SAM 2 (Apache-2.0) point/box arbitrary-object segmentation -> ProRes 4444 matte + tracking.json.'),
    'music-gen': ('music_gen.py', 'Optional ACE-Step 1.5 (MIT) commercial-ready BGM generation via local CUDA venv or Google Colab GPU.'),
    'auto-cut': ('auto_cut.py', 'Remove silence via Silero VAD ONNX or FFmpeg silencedetect and generate a validated rough-cut plan.'),
    'matting': ('matting.py', 'Offline non-green-screen AI video/image matting (MatAnyone 2 / RVM / BiRefNet / RMBG) -> ProRes 4444 RGBA.'),
    'auto-reframe': ('auto_reframe.py', 'Scene-aware vertical Auto-Reframe (16:9 <-> 9:16) via YuNet face / saliency tracking -> editable keyframes.'),
    'rough-cut': ('rough_cut.py', 'One-command rough cut: auto-cut silence removal -> Whisper transcription -> clip-clamped/karaoke captions.'),
    'audio-master': ('audio_master.py', 'Two-pass FFmpeg EBU R128 loudness mastering, afir convolution reverb, sidechain ducking, and PCM clipping QC.'),
    'sfx': ('sfx.py', 'Generate procedural stereo cinema SFX beds and BGM micro-ducking keyframes.'),
    'sfx-search': ('sfx_search.py', 'Offline semantic/acoustic local SFX library search via LAION CLAP ONNX or DSP fallback.'),
    'music-structure': ('music_structure.py', 'Offline music BPM, downbeat, drop point & phrase segmentation via Beat This! ONNX or allin1 CUDA.'),
    'motion-analyze': ('motion_flow.py', 'Offline NeuFlow v2 / Farneback optical-flow analysis and OpenColorIO 2.6 AgX/ACES 3D .cube LUT generation.'),
    'interpolate': ('interpolate.py', 'Offline Vulkan RIFE neural slow-motion & frame-rate interpolation with optional deband.'),
    'depth': ('depth_map.py', 'Offline temporal Video Depth Anything / Depth Anything V2 depth maps, DoF bokeh, and ProRes 4444 parallax layers.'),
    'shot-search': ('shot_search.py', 'Offline bilingual video shot search via Google SigLIP 2 ONNX or histogram fallback.'),
    'shader-fx': ('shader_fx.py', 'Headless ModernGL OpenGL 3.3 GPU shader transitions (GL-Transitions MIT) & ISF effects.'),
    'stock': ('stock.py', 'Explicit online stock media search/download with provenance (including Freesound CC0 audio).'),
    'gflow': ('gflow.py', 'Optional Google Flow (gflow-cli) AI B-roll generation, frame-bridge extraction, CFR normalization, and provenance recording.'),
    'prompt-craft': ('prompt_craft.py', 'Compile cinematic camera movements & shot specs into model-native AI video/image prompts and lint prompt/storyboard hygiene.'),
    'whitebox': ('whitebox.py', 'Live-action to 3D white-model / red-white mannequin pipeline (analyze, mannequin-prompt, assemble) and scene.json whitebox previs workbench (photo-grid, scaffold, probe, prompt, render).'),
    'modeling': ('modeling.py', '3D character modeling workflow, local GLB/VRM structural inspect, hair curve diagnostics, pure-quad cage lofting, offline rig/weight recompute, and delivery receipt verification.'),
    'colab-sr': ('colab_sr.py', 'Optional Google Colab GPU (google-colab-cli) cloud super-resolution (Real-ESRGAN / SeedVR2) with clip-first upload guard, audio remux, auto VM teardown, and provenance recording.'),
    'colab-3d': ('colab_3d.py', 'Optional Google Colab GPU (google-colab-cli) image-to-3D (Hunyuan3D-2mini), Blender 5.2 LTS Studio HDRI/.blend cloud rendering, and EL4CTEO/blender-skills remote execution with auto VM teardown and provenance recording.'),
    'manim': ('manim_render.py', 'Optional Manim Community (MIT) math/science/algorithm animation renderer -> locked ProRes 4444 RGBA .mov or CFR MP4.'),
    'blender': ('blender_backend.py', 'Optional local Blender 5.2+ headless renderer, GLB studio/turntable renderer (colab-3d local bridge), and on-demand EL4CTEO/blender-skills runner -> locked ProRes 4444 RGBA .mov or CFR MP4.'),
    'audit': ('audit_project.py', 'Audit an edit plan, optional export/overlays strict decode, source overlaps, beat alignment, loudness QC, and contact sheet.'),
    'editorial-ops': ('editorial_ops.py', 'Deterministic editorial craft ops: 36 FilmCraft editorial recipes (list-fc-recipes/try-edit/review-edit), match-cut alignment, multicam sync & switching, pause injection, and pacing reshapers.'),
    'style-profile': ('style_profiles.py', 'Inspect executable genre style profiles (13 presets including theatrical_anime) or scaffold a starter edit plan with style_profile and action_card.'),
    'bootstrap': ('bootstrap_tools.py', 'Tiered installer and readiness checker for external open-source tools and offline AI model weights.'),
    'cloud': ('cloud_runtime.py', 'Inspect 3-layer zero-compute Colab+Drive cloud readiness, manage cloud-manifest.json, stop active Colab sessions, and run rclone-backed high-VRAM cloud tasks.'),
    'extensions': ('extensions.py', 'Inspect, install, or uninstall the Antigravity Video Workbench core plugin, on-demand sub-plugins (gflow/colab/libtv/hyperframes/motion/modeling), and optional offline AI packs.'),
    'retouch-bridge': ('retouch_bridge.py', 'Exchange frames, layered .pcraft compositions, RGBA overlays, and .cube LUTs with Retouch Workbench (PS).'),
    'media-api': ('media_providers.py', 'Lightweight pluggable BYOK media API CLI (Wuwu / Orbis / UpUp UP8 / OpenAI-compatible): manage providers, sync catalogs, estimate cost, test auth, and generate media with optional auto-CFR normalization.'),
    'canvas': ('canvas_store.py', 'Lightweight multi-project visual canvas store: manage isolated projects, upsert assets/prompts/shots, generate directly via BYOK media APIs onto canvas, and export starter edit-plan.json.'),
    'checks': ('run_checks.py', 'Run registered open-source self-checks in isolated temporary directories.'),
}

_GUIDES = {
    'editing': 'guides/editing.md',
    'planning': 'guides/planning.md',
    'production': 'guides/production.md',
    'maintenance': 'guides/maintenance.md',
    'capabilities': 'references/capabilities.md',
    'plan-format': 'references/plan-format.md',
    'migration': 'references/migration.md',
}
for _path in sorted((RUNTIME / 'references').rglob('*.md')):
    _relative = _path.relative_to(RUNTIME).as_posix()
    if _relative not in _GUIDES.values():
        _GUIDES['reference/' + _path.relative_to(RUNTIME / 'references').with_suffix('').as_posix()] = _relative


def operations():
    return {**_CORE, **{name: value[1] for name, value in _SCRIPTS.items()}}


def console_python():
    python = Path(sys.executable)
    if python.name.lower() == 'pythonw.exe' and python.with_name('python.exe').is_file():
        python = python.with_name('python.exe')
    return str(python)


def craft_profile_args(backend, data_dir, bridge_port=None):
    if data_dir is None:
        return []
    if backend != 'filmcraft' or bridge_port is not None:
        raise ValueError('data_dir requires a headless FilmCraft session')
    if not str(data_dir).strip():
        raise ValueError('data_dir requires a directory path')
    directory = Path(data_dir).resolve()
    if directory.exists() and not directory.is_dir():
        raise ValueError(f'data_dir is not a directory: {directory}')
    return ['--data-dir', str(directory)]


def craft_mcp_args(backend, project=None, data_dir=None, bridge_port=None, *, autosave=False):
    if type(autosave) is not bool:
        raise ValueError('autosave must be a boolean')
    if autosave and (backend != 'effectcraft' or bridge_port is not None):
        raise ValueError('autosave requires a headless EffectCraft session')
    args = craft_profile_args(backend, data_dir, bridge_port)
    if bridge_port is not None:
        if type(bridge_port) is not int or not 1 <= bridge_port <= 65535:
            raise ValueError('bridge_port must be a local TCP port in [1, 65535]')
        if project is not None:
            raise ValueError('A bridge uses the already open project; omit project')
        address = f'127.0.0.1:{bridge_port}' if backend == 'filmcraft' else str(bridge_port)
        return [*args, 'mcp', '--bridge', address]
    if project is not None:
        path = Path(project).resolve()
        if not path.is_file():
            raise ValueError(f'Project not found: {path}')
        args.extend(['--project', str(path)])
    return [*args, 'mcp', '--autosave'] if autosave else [*args, 'mcp']


def craft_session_command(backend, project=None, data_dir=None, bridge_port=None, *, autosave=False):
    from .software_detection import effectcraft_headless_mcp_args, find_craft_cli
    cli = find_craft_cli(backend)
    args = craft_mcp_args(backend, project, data_dir, bridge_port, autosave=autosave)
    if backend == 'effectcraft' and bridge_port is None:
        tail_len = 2 if args[-2:] == ['mcp', '--autosave'] else 1
        extra = (project,) if project is not None else ()
        args = [*args[:-tail_len], *effectcraft_headless_mcp_args(cli, autosave=autosave, extra_paths=extra)]
    return [cli, *args]


def command_for(operation, arguments):
    if not isinstance(operation, str) or operation not in operations():
        raise ValueError(f'Unknown operation: {operation}')
    if not isinstance(arguments, list) or any(not isinstance(arg, str) or '\0' in arg for arg in arguments):
        raise ValueError('arguments must be an array of strings without NUL')
    script, prefix = ('open_engine.py', [operation]) if operation in _CORE else (_SCRIPTS[operation][0], [])
    path = RUNTIME / 'scripts' / script
    if not path.is_file():
        raise ValueError(f'Installed engine is incomplete: missing {script}')
    return [console_python(), str(path), *prefix, *arguments]


def _str_param(flag, *, required=False, positional=False, choices=None, description=''):
    spec = {'type': 'string', 'required': required}
    if positional:
        spec['positional'] = True
    else:
        spec['flag'] = flag
    if choices is not None:
        spec['choices'] = tuple(choices)
    if description:
        spec['description'] = description
    return spec


def _num_param(flag, kind='number', *, required=False, choices=None, description=''):
    spec = {'flag': flag, 'type': kind, 'required': required}
    if choices is not None:
        spec['choices'] = tuple(choices)
    if description:
        spec['description'] = description
    return spec


def _bool_param(flag, description=''):
    spec = {'flag': flag, 'type': 'boolean', 'required': False}
    if description:
        spec['description'] = description
    return spec


def _list_param(flag, item_type='string', *, required=False, repeat=False, length=None, description=''):
    spec = {'flag': flag, 'type': f'{item_type}_list', 'required': required}
    if repeat:
        spec['repeat'] = True
    if length is not None:
        spec['length'] = length
    if description:
        spec['description'] = description
    return spec


_PROMPT_CRAFT_GENRE_CHOICES = (
    'beauty_cosmetics', 'food_beverage', 'hardware_3c', 'fashion_luxury', 'automotive_brand',
    'short_drama', 'ai_comic_drama', 'theatrical_anime', 'ecommerce_ugc', 'corporate_promo',
    'explainer_mv_trailer', 'mixed_media', 'mixed-media', 'mixedmedia',
)
_PROMPT_CRAFT_MODEL_CHOICES = (
    'veo', 'omni', 'seedance', 'sora', 'kling', 'wan', 'runway', 'hailuo', 'happywan',
    'vidu', 'luma', 'pixverse', 'omnihuman', 'flux', 'midjourney', 'gpt_image', 'seedream',
    'nano3', 'qwen_image', 'omni-1.2', 'omni-1.2-flash', 'omni_1_2_flash', 'seedance-2.6',
    'seedance-2.5', 'happywan-prime', 'kling-o3', 'kling-v3-omni', 'kling-v4', 'kling-v4-5',
    'kling-motion', 'kling-v3-motion-control', 'mj', 'niji', 'niji6', 'niji7', 'niji8',
)
_KNOWLEDGE_STAGE_CHOICES = ('script', 'storyboard', 'prompt', 'edit', 'review')

OPERATION_SCHEMAS = {
    'voiceover': {'params': {
        'text': _str_param('--text', required=True, description='Narration text, up to 4000 characters'),
        'model': _str_param('--model', description='Local Piper voice .onnx with adjacent .onnx.json; defaults to OPENEDIT_PIPER_MODEL'),
        'out': _str_param('--out', required=True, description='New WAV path in an existing directory'),
        'timeout': _num_param('--timeout', description='Synthesis timeout in seconds, 1..3600 (default 300)'),
    }},
    'doctor': {'params': {}},
    'capabilities': {'params': {
        'query': _str_param('--query', description='Filter live FilmCraft and EffectCraft commands and EffectCraft effects'),
        'live': _bool_param('--live', 'Probe live FilmCraft/EffectCraft CLI binaries'),
    }},
    'inspect': {'params': {
        'input': _str_param('--input', required=True, description='Source file or media folder'),
        'out': _str_param('--out', required=True, description='New probe output directory'),
        'frames': _num_param('--frames', 'integer', description='Frames per file in [1, 12]'),
        'max_files': _num_param('--max-files', 'integer', description='Max scanned media files in [1, 1000]'),
        'contact_sheet': _bool_param('--contact-sheet', 'Generate tiled contact_sheet.jpg triage overview'),
        'analyze_framing': _bool_param('--analyze-framing', 'Detect YuNet face center/headroom, internal cuts, and hard subtitle hazards'),
    }},
    'reference': {'params': {
        'input': _str_param('--input', required=True, description='Reference video path'),
        'out': _str_param('--out', required=True, description='New reference output directory'),
        'start': _num_param('--start'),
        'duration': _num_param('--duration'),
        'detector': _str_param('--detector', choices=('ffmpeg', 'pyscenedetect', 'adaptive')),
        'adaptive_threshold': _num_param('--adaptive-threshold', description='AdaptiveDetector rolling-average threshold (default 3.0)'),
        'threshold': _num_param('--threshold', description='FFmpeg scene threshold in [0.01, 1.0] (ffmpeg detector only)'),
        'content_threshold': _num_param('--content-threshold', description='PySceneDetect ContentDetector threshold (default 27.0)'),
        'min_scene_seconds': _num_param('--min-scene-seconds', description='PySceneDetect minimum scene length in seconds (default 0.3)'),
        'max_frames': _num_param('--max-frames', 'integer', description='Integer in [2, 96]'),
    }},
    'media-qc': {'params': {
        'input': _str_param('--input', required=True, description='Local media file to check'),
        'min_black': _num_param('--min-black', description='Minimum black interval in seconds'),
        'min_freeze': _num_param('--min-freeze', description='Minimum frozen interval in seconds'),
        'min_silence': _num_param('--min-silence', description='Minimum silent interval in seconds'),
        'silence_db': _num_param('--silence-db', description='Silence threshold in dB'),
        'ai_residue': _bool_param('--ai-residue', 'Scan native frames for 1-2f AI residue, blend cut frames, half-black edges, and head/tail freezes'),
    }},
    'normalize-media': {'params': {
        'input': _str_param('--input', required=True, description='Source video file or media folder for batch preparation'),
        'out': _str_param('--out', required=True, description='Output file path (single file) or new folder (batch mode)'),
        'fps': _num_param('--fps'),
        'width': _num_param('--width', 'integer'),
        'height': _num_param('--height', 'integer'),
        'codec': _str_param('--codec', choices=('h264', 'prores')),
        'crf': _num_param('--crf', 'integer'),
        'force': _bool_param('--force', 'Re-encode already-compliant 8-bit CFR files in batch directory mode'),
        'max_files': _num_param('--max-files', 'integer', description='Max video files scanned in batch directory mode (default 200)'),
    }},
    'validate': {'params': {
        'plan': _str_param('--plan', required=True, description='Edit plan JSON path'),
    }},
    'build': {'params': {
        'plan': _str_param('--plan', required=True, description='Edit plan JSON path'),
        'out': _str_param('--out', required=True, description='New project output directory'),
        'export': _str_param('--export', description='Optional final rendered media path (.mp4/.mov)'),
        'preview_times': _list_param('--preview-times', 'number', description='Optional preview timestamps in seconds'),
        'hardware_encoding': _str_param('--hardware-encoding', choices=('off', 'auto')),
        'export_scale': _num_param('--export-scale', description='Optional export resolution scale in [0.1, 1.0]'),
        'draft': _bool_param('--draft', 'Fast half-resolution draft build and overlay render'),
        'export_otio': _str_param('--export-otio', description='Optional OTIO output path'),
        'export_fcpxml': _str_param('--export-fcpxml', description='Optional FCPXML output path'),
        'no_overlay_cache': _bool_param('--no-overlay-cache', 'Disable content-addressed EffectCraft overlay cache'),
    }},
    'timeline': {'params': {
        'project': _str_param('--project', required=True),
        'edits': {'flag': '--edits', 'type': 'json_array_or_string', 'required': False,
                  'description': 'Array of edits, inline JSON or local JSON file path. Omit for a read-only timeline.'},
        'revision': _str_param('--revision', description='Source project SHA-256 from timeline read; required for edits'),
        'out': _str_param('--out', description='New version directory; required for edits'),
        'undo': _bool_param('--undo', 'Open the verified parent of this timeline revision'),
        'redo': _str_param('--redo', description='Open a verified child revision by its directory'),
    }},
    'resume-export': {'params': {
        'project': _str_param('--project', required=True),
        'work': _str_param('--work', required=True, description='Dedicated checkpoint directory; retry with this same directory'),
        'segment_frames': _num_param('--segment-frames', 'integer', description='Video frames per checkpoint (default 300)'),
        'codec': _str_param('--codec', choices=('h264', 'av1')),
        'bit_depth': _num_param('--bit-depth', 'integer', choices=(8, 10)),
    }},
    'stabilize': {'params': {
        'input': _str_param('--input', required=True),
        'out': _str_param('--out', required=True, description='New H.264 MP4 output file'),
        'smoothing': _num_param('--smoothing', 'integer', description='Radius in frames, 1..100 (default 15)'),
    }},
    'caption-review': {'params': {
        'project': _str_param('--project', required=True),
        'text': _str_param('--text', required=True, description='Exact caption text'),
        'out': _str_param('--out', required=True, description='New directory for preview and optional revised project'),
        'occurrence': _num_param('--occurrence', 'integer', description='1-based chronological occurrence for repeated text'),
        'replacement': _str_param('--replacement', description='Replace just the matched text and save a new project'),
        'start_frame': _num_param('--start-frame', 'integer', description='New first frame for a native subtitle, zero-based'),
        'end_frame': _num_param('--end-frame', 'integer', description='New exclusive end frame for a native subtitle'),
        'position': _list_param('--position', 'number', length=2, description='Graphic layer position in pixels at the sampled frame'),
    }},
    'preview': {'params': {
        'project': _str_param('--project', required=True, description='Path to .fcproj or .ecproj file'),
        'comp': _str_param('--comp', description='EffectCraft composition name, defaults to active'),
        'out': _str_param('--out', required=True, description='New preview directory'),
        'times': _list_param('--times', 'number', required=True, description='Timeline timestamps in seconds'),
        'max_side': _num_param('--max-side', 'integer', description='0 for full resolution'),
    }},
    'export': {'params': {
        'project': _str_param('--project', required=True, description='Path to .fcproj file'),
        'out': _str_param('--out', required=True, description='New output media path'),
        'format': _str_param('--format', choices=('h264', 'hevc', 'prores', 'wav', 'aac')),
        'crf': _num_param('--crf', 'integer'),
        'hardware_encoding': _str_param('--hardware-encoding', choices=('off', 'auto')),
        'gpu_rendering': _str_param('--gpu-rendering', choices=('auto', 'off')),
        'scale': _num_param('--scale', description='Optional export resolution scale in [0.1, 1.0]'),
        'draft': _bool_param('--draft', 'Fast half-resolution draft export (scale=0.5, crf=28)'),
        'no_burn_captions': _bool_param('--no-burn-captions'),
        'no_audio': _bool_param('--no-audio'),
    }},
    'render-overlay': {'params': {
        'spec': _str_param('--spec', required=True, description='JSON file path or inline overlay spec; EC target layers may use motion_track to follow a point on footage.'),
        'out': _str_param('--out', required=True, description='New overlay output directory'),
        'no_video': _bool_param('--no-video', 'Skip ProRes 4444 MOV export and emit PNG/ecproj only'),
        'preview_time': _num_param('--preview-time', description='Seconds within the overlay to sample for the RGBA preview'),
        'gpu': _bool_param('--gpu', 'Enable EffectCraft GPU flag during render'),
        'resolution': _str_param('--resolution', choices=('full', 'half', 'third', 'quarter')),
        'quality': _str_param('--quality', choices=('best', 'draft')),
        'draft': _bool_param('--draft', 'Render fast half-resolution draft overlay'),
        'no_cache': _bool_param('--no-cache', 'Disable content-addressed EffectCraft overlay cache'),
    }},
    'hyperframes-catalog': {'params': {
        'query': _str_param('--query', description='Search keywords for HyperFrames catalog blocks/components'),
        'tag': _str_param('--tag', description='Filter catalog by tag (e.g. transition, overlay, typography, webgpu-shader, 3d, product-demo, captions)'),
        'item_type': _str_param('--type', choices=('block', 'component'), description='Filter catalog item type'),
        'limit': _num_param('--limit', 'integer', description='Max catalog items to return (default 40)'),
        'add': _list_param('--add', description='One or more catalog block/component names or tags to install into --dir'),
        'dir': _str_param('--dir', description='Target HyperFrames project directory when using --add'),
        'vars': _str_param('--vars', description='Optional JSON string or JSON file path of variables for --add'),
        'force': _bool_param('--force', 'Overwrite edited block files when installing with --add'),
    }},
    'contract-check': {'params': {
        'out': _str_param('--out', description='Optional new directory to retain regression build artifacts'),
        'report': _str_param('--report', description='Write the complete JSON report in a new file and return its path'),
        'skip_e2e': _bool_param('--skip-e2e', 'Only verify MCP tool/command contracts and skip micro E2E render'),
        'inventory': _bool_param('--inventory', 'Include the installed Craft tools and native command IDs with their declared parameters'),
    }},
    'upstream-check': {'params': {
        'components': _list_param('--components', description='Groups to review: craft (default), ffmpeg, hyperframes, scenes, gflow, colab, deepfilternet, models, cloud'),
        'review_dir': _str_param('--review-dir', description='Persist release notes, per-change assessments and review progress here'),
        'verify_pair': _bool_param('--verify-pair', 'Test installed and candidate Craft pair in isolated directories, saving receipts to review_dir'),
        'state': _str_param('--state', description='Optional JSON path storing previously seen upstream release tags'),
        'save_state': _bool_param('--save-state', 'Persist updated upstream tags to --state on successful fetch'),
        'timeout': _num_param('--timeout', 'integer', description='HTTP timeout in seconds (default 15)'),
    }},
    'upstream-upgrade': {'params': {
        'review_dir': _str_param('--review-dir', description='Review ledger for verified atomic upgrades of the installed Craft pair'),
        'rollback': _bool_param('--rollback', 'Restore previous verified pair and hold the reverted tags'),
        'state': _str_param('--state', description='Optional JSON path tracking verified and blocked upstream releases'),
        'tools_dir': _str_param('--tools-dir', description='Override OpenEditTools directory (default %LOCALAPPDATA%\\OpenEditTools)'),
        'min_age_hours': _num_param('--min-age-hours', 'integer', description='Cooldown hours since release publish before auto-upgrade'),
        'keep_versions': _num_param('--keep-versions', 'integer', description='Number of installed version directories to keep per backend'),
        'dry_run': _bool_param('--dry-run', 'Only inspect eligible updates without downloading or modifying files'),
        'retry_failed': _bool_param('--retry-failed', 'Re-attempt releases previously blocked by sandbox contract-check'),
        'timeout': _num_param('--timeout', 'integer', description='HTTP timeout in seconds (default 30)'),
    }},
    'craft-cli': {'params': {
        'backend': _str_param('--backend', required=True, choices=('filmcraft', 'effectcraft')),
        'action': _str_param('--action', description='Omit to discover supported actions and arguments'),
        'project': _str_param('--project', description='Existing project for this action'),
        'args': _list_param('--arg', repeat=True, description='Native argument tokens for this action'),
    }},
    'multicam-preview': {'params': {
        'project': _str_param('--project', required=True),
        'frame': _num_param('--frame', 'integer', required=True, description='Zero-based program frame'),
        'page': _num_param('--page', 'integer', description='Zero-based native camera grid page'),
        'layout': _str_param('--layout', choices=('auto', '2x2', '3x3', '4x4'), description='Camera grid layout used for paging'),
        'cell_side': _num_param('--cell-side', 'integer', description='Maximum long side of each angle image (default 320)'),
        'out': _str_param('--out', required=True, description='New directory for the PNG and per-camera identities'),
    }},
    'effectcraft-layout': {'params': {
        'project': _str_param('--project', required=True),
        'out': _str_param('--out', required=True, description='New .ecproj path'),
        'comp': _num_param('--comp', 'integer', description='Composition ID (default: active composition)'),
        'layers': _list_param('--layer', 'integer', repeat=True, required=True, description='Layer IDs from get_comp'),
        'action': _str_param('--action', required=True, choices=('align', 'distribute')),
        'edge': _str_param('--edge', required=True, choices=('left', 'hcenter', 'right', 'top', 'vcenter', 'bottom')),
        'to': _str_param('--to', choices=('composition', 'selection'), description='Alignment reference, only for align'),
    }},
    'craft-session': {'params': {
        'backend': _str_param('--backend', required=True, choices=('filmcraft', 'effectcraft')),
        'project': _str_param('--project', description='Existing project to open in the headless MCP stream'),
        'data_dir': _str_param('--data-dir', description='Optional FilmCraft headless profile for presets and preferences'),
        'bridge_port': _num_param('--bridge-port', 'integer', description='Local control port of an already running desktop instance'),
        'autosave': _bool_param('--autosave', 'Keep recovery checkpoints in headless EffectCraft'),
    }},
    'craft-tools': {'params': {
        'backend': _str_param('--backend', required=True, choices=('filmcraft', 'effectcraft')),
        'data_dir': _str_param('--data-dir', description='Optional FilmCraft headless profile directory for presets and preferences, shared by calls using the same path.'),
        'bridge_port': _num_param('--bridge-port', 'integer', description='Local control port of an already running FC/EC desktop instance. Uses its open project.'),
        'effect_filter': _str_param('--effect-filter', description='Find effect definitions and entrypoints by ID, name, kind or category; * lists all. Omit calls.'),
        'command_filter': _str_param('--command-filter', description='Find native editing commands with input declarations and call templates; * lists all. Omit calls and effect_filter.'),
        'offset': _num_param('--offset', 'integer', description='Start at next_offset from the previous catalog page'),
        'limit': _num_param('--limit', 'integer', description='Matching entries per page, default 24 inline or all in out'),
        'project': _str_param('--project', description='Existing project to open at session start'),
        'calls': {'flag': '--calls', 'type': 'json_array_or_string', 'required': False,
                  'description': 'Array of {tool, arguments}, inline JSON or JSON file path. Optional bindings copy earlier results into null argument slots, e.g. [{"from":[1,"bin"],"to":["params","parent"]}]. Steps start at 1, array indices at 0. Set native=true for the exact wire signature. Omit calls to discover tools, including openedit_search_bins for FilmCraft.'},
        'out': _str_param('--out', description='Optional new JSON result file for large responses or PNG data'),
    }},
    'filmcraft-exec': {'params': {
        'commands': _str_param('--commands', required=True, description='JSON array [{id, params}] or file path'),
        'project': _str_param('--project'),
        'save_as': _str_param('--save-as'),
    }},
    'effectcraft-exec': {'params': {
        'commands': _str_param('--commands', description='JSON array [{command, params}] or file path'),
        'script': _str_param('--script', description='AE-style JS source string or .jsx path'),
        'project': _str_param('--project'),
        'save_as': _str_param('--save-as'),
    }},
    'caption-export': {'params': {
        'project': _str_param('--project', required=True, description='Existing FilmCraft project'),
        'out': _str_param('--out', required=True, description='New subtitle delivery directory'),
        'tracks': _list_param('--tracks', 'integer', description='Native subtitle track IDs, default all populated tracks'),
        'formats': _list_param('--formats', description='Defaults to srt, vtt, ttml. Also accepts dfxp, scc, mcc and stl.'),
    }},
    'captions': {'params': {
        'plan': _str_param(None, required=True, positional=True, description='Input edit plan JSON path'),
        'transcript': _str_param('--transcript', description='Transcript JSON path (mutually exclusive with srt)'),
        'srt': _str_param('--srt', description='Plain-text UTF-8 SRT path (mutually exclusive with transcript)'),
        'timebase': _str_param('--timebase', choices=('source', 'timeline')),
        'group': _str_param('--group', choices=('clips', 'audio')),
        'index': _list_param('--index', 'integer', required=True, description='One or more item indices'),
        'out': _str_param('--out', required=True, description='New output plan JSON path'),
        'track': _str_param('--track'),
        'karaoke_mode': _str_param('--karaoke-mode', choices=('active', 'cumulative')),
        'karaoke_color': _str_param('--karaoke-color'),
        'karaoke_size': _num_param('--karaoke-size'),
        'karaoke_max_chars': _num_param('--karaoke-max-chars', 'integer'),
        'karaoke_max_words': _num_param('--karaoke-max-words', 'integer'),
        'karaoke_max_gap': _num_param('--karaoke-max-gap'),
        'karaoke_joiner': _str_param('--karaoke-joiner'),
        'level': _str_param('--level', choices=('segment', 'word')),
        'strip_trailing_periods': _bool_param('--strip-trailing-periods', 'Strip trailing Chinese full-stop periods (。) from imported captions'),
        'stress_audio': _str_param('--stress-audio', description='Optional dialogue WAV path for 4-tier RMS stress caption sizing/color'),
        'pause_split': _num_param('--pause-split', description='Optional speech pause threshold (sec) to break cues at breath gaps'),
    }},
    'music-edit': {
        'params': {'config': _str_param('--config', description='Optional omni config JSON path')},
        'subcommands': {
            'doctor': {},
            'prepare': {
                'request': _str_param('--request', required=True),
                'out': _str_param('--out', required=True),
                'video_profile': _str_param('--video-profile', choices=('proxy', 'review')),
                'video_fps': _num_param('--video-fps', 'integer', choices=(1, 8)),
                'frame_times': _list_param('--frame-times', 'number'),
            },
            'analyze': {'bundle': _str_param('--bundle', required=True)},
            'review': {'bundle': _str_param('--bundle', required=True)},
            'compile': {
                'bundle': _str_param('--bundle', required=True),
                'out': _str_param('--out', required=True),
                'backend': _str_param('--backend', choices=('openedit', 'filmcraft')),
                'width': _num_param('--width', 'integer'),
                'height': _num_param('--height', 'integer'),
                'beats': _str_param('--beats'),
                'snap_window': _num_param('--snap-window'),
            },
        },
    },
    'practice-compare': {'params': {
        'left': _str_param('--left', required=True),
        'right': _str_param('--right', required=True),
        'left_start': _num_param('--left-start'),
        'right_start': _num_param('--right-start'),
        'duration': _num_param('--duration', required=True),
        'fps': _num_param('--fps', 'integer', choices=(15, 30)),
        'audio': _str_param('--audio', required=True, choices=('none', 'left', 'right')),
        'goal': _str_param('--goal', required=True),
        'change': _str_param('--change', required=True),
        'out': _str_param('--out', required=True),
    }},
    'music-fit': {'params': {
        'input': _str_param('--input', required=True, description='Exported cut to review'),
        'out': _str_param('--out', required=True, description='New output directory'),
        'structure': _str_param('--structure', description='Existing music-structure output (structure.json or dir) for the clean BGM; default analyzes the cut audio'),
        'music_offset': _num_param('--music-offset', description='Timeline second where --structure time 0 lands'),
        'backend': _str_param('--backend', choices=('auto', 'beat-this', 'allin1', 'spectral')),
        'threshold': _num_param('--threshold', description='FFmpeg scene threshold in [0.01, 1.0]'),
        'tolerance': _num_param('--tolerance', description='Seconds a cut may miss a beat and still count as on beat, in [0.01, 0.25]'),
        'skip_motion': _bool_param('--skip-motion', 'Skip optical-flow motion for the ending check'),
        'plan': _str_param('--plan', description='edit-plan.json that exported this cut; its main-track shot boundaries (incl. dissolves and flash-covered cuts) become the cut list, plus detected in-shot cuts'),
        'plan_track': _str_param('--plan-track', description='Main video track name in --plan (default: the plan main_track, else video)'),
    }},
    'beats': {'params': {
        'input': _str_param('--input', required=True),
        'start': _num_param('--start'),
        'duration': _num_param('--duration', required=True),
        'out': _str_param('--out', required=True),
    }},
    'beat-apply': {'params': {
        'plan': _str_param('--plan', required=True),
        'beats': _str_param('--beats', required=True),
        'every': _num_param('--every', 'integer'),
        'use_downbeats': _bool_param('--use-downbeats', 'Consume downbeats instead of all beats when --beats points to music-structure output'),
        'mark_audio': _bool_param('--mark-audio'),
        'flash_strobe': _str_param('--flash-strobe', choices=('none', 'black', 'white'), description='Inject 1..4 frame black/white strobe beat_flash overlays at cut boundaries'),
        'flash_frames': _num_param('--flash-frames', 'integer', description='Strobe duration in frames [1..4] (default 2)'),
        'peak_offsets': _str_param('--peak-offsets', description='JSON map {"clip_idx": peak_source_time} aligning in-clip peaks to outgoing beats'),
        'stride_pattern': _str_param('--stride-pattern', description='Comma-separated beat strides e.g. "4,2,1,1,0.5,0.5" cycling per clip'),
        'withhold_before_drop': _num_param('--withhold-before-drop', description='Seconds before drop_points where beat cuts are withheld to build tension'),
        'groove_mode': _str_param('--groove-mode', choices=('strict', 'tight_loose'), description='tight_loose adds a +1 beat pocket after 3 equal-stride cuts'),
        'out': _str_param('--out', required=True),
    }},
    'ducking': {'params': {
        'plan': _str_param(None, required=True, positional=True, description='Input edit plan JSON path'),
        'vocals': _str_param('--vocals'),
        'speech_json': _str_param('--speech-json'),
        'out': _str_param('--out', required=True),
        'track': _str_param('--track'),
        'duck_db': _num_param('--duck-db'),
        'attack': _num_param('--attack'),
        'release': _num_param('--release'),
        'floor_margin_db': _num_param('--floor-margin-db'),
        'threshold_floor_db': _num_param('--threshold-floor-db'),
        'min_speech': _num_param('--min-speech'),
        'merge_gap': _num_param('--merge-gap'),
        'pause_swell_db': _num_param('--pause-swell-db', description='Positive dB swell during silent speech pauses >= min_swell_gap'),
        'min_swell_gap': _num_param('--min-swell-gap', description='Minimum gap seconds before BGM swells during pauses'),
    }},
    'layout-tracks': {'params': {
        'plan': _str_param('--plan', required=True, description='Input edit plan JSON path'),
        'out': _str_param('--out', required=True, description='New compacted output plan JSON path'),
    }},
    'denoise-audio': {'params': {
        'input': _str_param('--input', required=True, description='Local audio/video source path'),
        'start': _num_param('--start'),
        'duration': _num_param('--duration', required=True),
        'backend': _str_param('--backend', choices=('auto', 'deepfilternet', 'fft'), description='Denoise backend: auto (DeepFilterNet when available), deepfilternet, or fft'),
        'noise_floor': _num_param('--noise-floor', description='FFT white-noise floor estimate in dB (-80..-20; default -40)'),
        'reduction': _num_param('--reduction', description='FFT reduction amount in dB (3..24; default 12)'),
        'post_filter': _bool_param('--post-filter', 'Enable DeepFilterNet post-filter (--pf) for heavier noise attenuation'),
        'atten_lim_db': _num_param('--atten-lim-db', description='DeepFilterNet attenuation limit in dB (0..100)'),
        'out': _str_param('--out', required=True, description='New output directory'),
    }},
    'reverse': {'params': {
        'input': _str_param('--input', required=True, description='Local video source path'),
        'start': _num_param('--start'),
        'duration': _num_param('--duration', required=True),
        'audio': _str_param('--audio', required=True, choices=('reverse', 'mute')),
        'out': _str_param('--out', required=True, description='New output directory'),
    }},
    'migrate': {'params': {
        'plan': _str_param('--plan', description='Source edit-plan.json path (optional; omit to run doctor-only check)'),
        'map': _list_param('--map', 'string', repeat=True, description='List of old_root=new_root mappings'),
        'out': _str_param('--out', description='New output edit plan JSON path'),
    }},
    'transcribe': {'params': {
        'input': _str_param('--input', required=True, description='Local media path'),
        'out': _str_param('--out', required=True, description='New output directory'),
        'model': _str_param('--model', description='Local faster-whisper model directory (else OPENEDIT_WHISPER_MODEL)'),
        'language': _str_param('--language', description="'auto' or language code such as zh / en"),
        'task': _str_param('--task', choices=('transcribe', 'translate'), description='Translate multilingual speech into English segment subtitles'),
        'beam_size': _num_param('--beam-size', 'integer'),
        'device': _str_param('--device', choices=('cpu', 'cuda', 'auto')),
        'gpu': _bool_param('--gpu', 'Prefer CUDA GPU when available'),
        'compute_type': _str_param('--compute-type', choices=('int8', 'int8_float32', 'float32', 'float16', 'int8_float16')),
        'threads': _num_param('--threads', 'integer'),
        'no_vad': _bool_param('--no-vad'),
        'word_timestamps': _bool_param('--word-timestamps'),
        'align': _bool_param('--align', 'Run WhisperX phoneme-level forced alignment (implies word_timestamps)'),
        'diarize': _bool_param('--diarize', 'Run WhisperX + pyannote speaker diarization (requires HF token env var)'),
        'align_model': _str_param('--align-model', description='Optional WhisperX alignment model name or local path'),
        'hf_token_env': _str_param('--hf-token-env', description='Env var name holding HF token for --diarize (default HF_TOKEN)'),
        'max_seconds': _num_param('--max-seconds'),
        'local_only': _bool_param('--local-only', 'Bypass cloud_thin/hybrid auto-routing and run strictly locally'),
        'verbose': _bool_param('--verbose'),
    }},
    'separate': {'params': {
        'input': _str_param('--input', required=True, description='Local media path'),
        'out': _str_param('--out', required=True, description='New output directory'),
        'model': _str_param('--model', description='Local Demucs ONNX weights path (else OPENEDIT_DEMUCS_MODEL)'),
        'stems': _str_param('--stems', choices=('pair', 'all')),
        'overlap': _num_param('--overlap'),
        'strategy': _str_param('--strategy', choices=('auto', 'surround-center', 'demucs'), description='auto uses lossless Center extraction on 5.1/7.1 surround else Demucs'),
        'device': _str_param('--device', choices=('cpu', 'cuda', 'auto')),
        'gpu': _bool_param('--gpu', 'Prefer CUDA/DirectML ORT provider when available'),
        'local_only': _bool_param('--local-only', 'Bypass cloud_thin/hybrid auto-routing and run strictly locally'),
        'verbose': _bool_param('--verbose'),
    }},
    'tracking': {'params': {
        'input': _str_param('--input', required=True, description='Local video source path'),
        'bbox': _list_param('--bbox', 'integer', required=True, length=4, description='Pixel ROI [X, Y, W, H]'),
        'start': _num_param('--start'),
        'duration': _num_param('--duration', required=True),
        'out': _str_param('--out', required=True, description='New output directory'),
    }},
    'tracking-apply': {'params': {
        'plan': _str_param(None, required=True, positional=True, description='Input edit plan JSON path'),
        'tracking': _str_param('--tracking', required=True, description='tracking.json path from tracking'),
        'source_index': _num_param('--source-index', 'integer', required=True),
        'target_index': _num_param('--target-index', 'integer', description='Target clip index (mutually exclusive with caption_index)'),
        'caption_index': _num_param('--caption-index', 'integer', description='Target caption index (mutually exclusive with target_index)'),
        'offset_x': _num_param('--offset-x'),
        'offset_y': _num_param('--offset-y'),
        'out': _str_param('--out', required=True, description='New output plan JSON path'),
    }},
    'mixed-media': {'params': {
        'spec': _str_param('--spec', required=True, description='Path to mixed-media multi-track spec JSON'),
        'out': _str_param('--out', required=True, description='New output directory for tracked JSON and diagnostic PNGs'),
    }},
    'auto-cut': {'params': {
        'input': _str_param('--input', required=True, description='Local video or audio file with an audio stream'),
        'out': _str_param('--out', required=True, description='New output directory for cuts.json and edit-plan.json'),
        'detector': _str_param('--detector', choices=('auto', 'silero', 'ffmpeg')),
        'vad_model': _str_param('--vad-model', description='Optional Silero VAD ONNX model path'),
        'threshold': _num_param('--threshold', description='Speech prob in [0.05, 0.95] for silero or dB in [-80, -5] for ffmpeg'),
        'min_silence': _num_param('--min-silence'),
        'min_speech': _num_param('--min-speech'),
        'pad': _num_param('--pad'),
        'fade': _num_param('--fade'),
        'name': _str_param('--name'),
        'width': _num_param('--width', 'integer'),
        'height': _num_param('--height', 'integer'),
        'fps': _num_param('--fps'),
        'gpu': _bool_param('--gpu', 'Prefer CUDA/DirectML ORT provider when available'),
    }},
    'matting': {'params': {
        'input': _str_param('--input', required=True, description='Local video or image file'),
        'out': _str_param('--out', required=True, description='New output directory for matte.mov and previews'),
        'backend': _str_param('--backend', choices=('auto', 'rvm', 'birefnet', 'rmbg', 'matanyone2')),
        'model': _str_param('--model', description='ONNX matting model or .pth checkpoint path (else env / auto-discovery)'),
        'mask': _str_param('--mask', description='Optional first-frame mask PNG for matanyone2 (auto-seeded via BiRefNet if omitted)'),
        'seed_model': _str_param('--seed-model', description='Optional ONNX model path used to auto-seed frame-0 mask for matanyone2'),
        'max_size': _num_param('--max-size', 'integer', description='MatAnyone 2 shortest-side cap in pixels (default 720; <=0 keeps full)'),
        'warmup': _num_param('--warmup', 'integer', description='MatAnyone 2 frame-0 warmup iterations (default 10)'),
        'decontaminate': _bool_param('--decontaminate', 'Remove background color bleed on semi-transparent edges'),
        'target_fps': _num_param('--target-fps', description='Optional output/inference FPS in [1, 120] (e.g. 30 for anime speedup)'),
        'defringe': _num_param('--defringe', 'integer', description='Anime edge defringe strength in [0, 4] (erode + decontaminate)'),
        'clean_color_holes': _str_param('--clean-color-holes', description='Enclosed chroma hole preset (blue_sky|cyan_sky|green_screen) or h_min,h_max,s_min,v_min'),
        'bottom_feather': _num_param('--bottom-feather', description='Bottom edge vertical alpha fade ratio in [0.0, 0.45]'),
        'start': _num_param('--start'),
        'duration': _num_param('--duration'),
        'max_frames': _num_param('--max-frames', 'integer'),
        'downsample_ratio': _num_param('--downsample-ratio', description='RVM downsample ratio in [0.1, 1.0]'),
        'alpha_feather': _num_param('--alpha-feather'),
        'alpha_erode': _num_param('--alpha-erode', 'integer'),
        'threshold': _num_param('--threshold'),
        'temporal_ema': _num_param('--temporal-ema'),
        'use_model_fgr': _bool_param('--use-model-fgr'),
        'keep_audio': _bool_param('--keep-audio'),
        'no_video': _bool_param('--no-video'),
        'preview_time': _num_param('--preview-time'),
        'device': _str_param('--device', choices=('cpu', 'cuda', 'auto')),
        'gpu': _bool_param('--gpu'),
        'local_only': _bool_param('--local-only', 'Bypass cloud_thin/hybrid auto-routing and run strictly locally'),
    }},
    'auto-reframe': {'params': {
        'input': _str_param('--input', required=True, description='Local video path to reframe'),
        'out': _str_param('--out', required=True, description='New output directory for edit-plan.json and reframe.json'),
        'aspect': _str_param('--aspect', description='Target aspect ratio preset (9:16, 4:5, 1:1, 16:9) or W:H'),
        'width': _num_param('--width', 'integer'),
        'height': _num_param('--height', 'integer'),
        'detector': _str_param('--detector', choices=('auto', 'yunet', 'saliency')),
        'face_model': _str_param('--face-model', description='Optional YuNet ONNX face detector model path'),
        'scene_detector': _str_param('--scene-detector', choices=('auto', 'pyscenedetect', 'ffmpeg', 'none')),
        'content_threshold': _num_param('--content-threshold'),
        'min_scene_seconds': _num_param('--min-scene-seconds'),
        'sample_fps': _num_param('--sample-fps'),
        'smoothing': _num_param('--smoothing'),
        'deadband': _num_param('--deadband'),
        'name': _str_param('--name'),
        'mute_audio': _bool_param('--mute-audio'),
    }},
    'rough-cut': {'params': {
        'input': _str_param('--input', required=True, description='Local talking/speech video path'),
        'out': _str_param('--out', required=True, description='New output directory for edit-plan.json and rough-cut.json'),
        'name': _str_param('--name'),
        'detector': _str_param('--detector', choices=('auto', 'silero', 'ffmpeg')),
        'vad_model': _str_param('--vad-model'),
        'threshold': _num_param('--threshold'),
        'min_silence': _num_param('--min-silence'),
        'min_speech': _num_param('--min-speech'),
        'pad': _num_param('--pad'),
        'fade': _num_param('--fade'),
        'skip_captions': _bool_param('--skip-captions'),
        'whisper_model': _str_param('--whisper-model'),
        'language': _str_param('--language'),
        'device': _str_param('--device', choices=('cpu', 'cuda', 'auto')),
        'gpu': _bool_param('--gpu'),
        'beam_size': _num_param('--beam-size', 'integer'),
        'compute_type': _str_param('--compute-type'),
        'caption_track': _str_param('--caption-track'),
        'karaoke_mode': _str_param('--karaoke-mode', choices=('active', 'cumulative')),
        'karaoke_color': _str_param('--karaoke-color'),
        'karaoke_max_chars': _num_param('--karaoke-max-chars', 'integer'),
        'caption_size': _num_param('--caption-size'),
        'caption_y': _num_param('--caption-y'),
        'width': _num_param('--width', 'integer'),
        'height': _num_param('--height', 'integer'),
        'fps': _num_param('--fps'),
    }},
    'audio-master': {'params': {
        'input': _str_param('--input', required=True, description='Local audio or video file with an audio stream'),
        'out': _str_param('--out', required=True, description='New output directory for mastered.wav and loudness-report.json'),
        'preset': _str_param('--preset', choices=('streaming', 'streaming_aac', 'podcast', 'broadcast')),
        'target_lufs': _num_param('--target-lufs'),
        'true_peak': _num_param('--true-peak'),
        'lra': _num_param('--lra'),
        'sample_rate': _num_param('--sample-rate', 'integer', choices=(44100, 48000)),
        'channels': _str_param('--channels', choices=('auto', 'mono', 'stereo')),
        'reverb_ir': _str_param('--reverb-ir', description='Room IR preset (room|hall|cathedral|tunnel|plate) or local impulse WAV for FFmpeg afir'),
        'reverb_wet': _num_param('--reverb-wet', description='Convolution reverb wet mix in [0, 1]'),
        'sidechain': _str_param('--sidechain', description='Voice/SFX key WAV to sidechain-duck this audio via FFmpeg sidechaincompress'),
        'sidechain_threshold': _num_param('--sidechain-threshold'),
        'sidechain_ratio': _num_param('--sidechain-ratio'),
        'sidechain_attack': _num_param('--sidechain-attack'),
        'sidechain_release': _num_param('--sidechain-release'),
        'tail_stop_at': _num_param('--tail-stop-at', description='Cut & isolate final note before timestamp (sec) and ring out cathedral reverb tail'),
        'tail_note_window': _num_param('--tail-note-window'),
        'tail_pad': _num_param('--tail-pad'),
        'tail_reverb_ir': _str_param('--tail-reverb-ir'),
        'tail_reverb_wet': _num_param('--tail-reverb-wet'),
        'drone_bridge': _str_param('--drone-bridge', description='Drone WAV to play solo first and crossfade smoothly into incoming track'),
        'drone_solo_ratio': _num_param('--drone-solo-ratio'),
        'drone_gain_db': _num_param('--drone-gain-db'),
        'sfx_hinge_splice': _str_param('--sfx-hinge-splice', description='Incoming Track B WAV spliced after --splice-at via SFX impact hinge'),
        'splice_at': _num_param('--splice-at', description='Timestamp (sec) to cut Track A and trigger --hinge-sfx'),
        'hinge_sfx': _str_param('--hinge-sfx', description='Optional impact/gunshot SFX WAV overlaid at --splice-at'),
        'splice_gap': _num_param('--splice-gap', description='Gap seconds before Track B enters after --splice-at'),
        'muffle_span': _str_param('--muffle-span', description='Optional START:END seconds for subjective low-pass muffle immersion block'),
        'muffle_hz': _num_param('--muffle-hz', description='Low-pass cutoff frequency Hz inside --muffle-span'),
        'muffle_db': _num_param('--muffle-db', description='Attenuation dB inside --muffle-span'),
        'delayed_bgm_start': _num_param('--delayed-bgm-start', description='Prepend cold-open silence (sec) before BGM fades in'),
        'bgm_fade_in': _num_param('--bgm-fade-in', description='Fade-in duration (sec) after --delayed-bgm-start'),
        'impact_dip': _num_param('--impact-dip', description='Impact timestamp (sec) for pre-hit vacuum silence dip'),
        'impact_dip_ms': _num_param('--impact-dip-ms', description='Pre-hit vacuum dip duration ms [100, 900] (default 350)'),
        'impact_dip_db': _num_param('--impact-dip-db', description='Pre-hit vacuum dip attenuation dB [-45, -4] (default -18)'),
        'sub_hit': _bool_param('--sub-hit', 'Mix clean 68->28Hz sub-bass drop at --impact-dip'),
        'eq_role': _str_param('--eq-role', choices=('bgm_under_dialogue', 'dialogue_clarity'), description='Drama mix EQ preset: bgm_under_dialogue (HPF 200Hz) or dialogue_clarity (HPF 80Hz + 3kHz clarity + light compression)'),
        'measure_only': _bool_param('--measure-only', 'Measure loudness & clipping QC without rendering WAV'),
    }},
    'sfx': {'params': {
        'cues': _str_param('--cues', description='JSON cue sheet for procedural cinema SFX synthesis'),
        'from_structure': _str_param('--from-structure', description='Optional music-structure output (structure.json or dir) to auto-generate riser/drop/whoosh cues'),
        'duration': _num_param('--duration'),
        'out': _str_param('--out', required=True, description='New output directory for sfx_bed.wav and duck keyframes'),
        'sample_rate': _num_param('--sample-rate', 'integer', choices=(44100, 48000)),
        'master_peak_db': _num_param('--master-peak-db'),
        'duck_out': _str_param('--duck-out'),
        'seed': _num_param('--seed', 'integer'),
    }},
    'sfx-search': {'params': {
        'library': _str_param('--library', required=True, description='Local folder of SFX audio files'),
        'query': _str_param('--query', required=True, description='Text description of desired sound effect'),
        'out': _str_param('--out', required=True, description='New output directory for sfx-search-report.json'),
        'top_k': _num_param('--top-k', 'integer'),
        'index_cache': _str_param('--index-cache', description='External directory to cache CLAP/acoustic embeddings'),
        'backend': _str_param('--backend', choices=('auto', 'clap', 'acoustic')),
        'gpu': _bool_param('--gpu', 'Enable CUDA GPU inference when available'),
    }},
    'music-structure': {'params': {
        'input': _str_param('--input', required=True, description='Local audio or video file with an audio stream'),
        'out': _str_param('--out', required=True, description='New output directory for structure.json'),
        'backend': _str_param('--backend', choices=('auto', 'beat-this', 'allin1', 'spectral')),
        'start': _num_param('--start'),
        'duration': _num_param('--duration'),
        'gpu': _bool_param('--gpu', 'Enable CUDA GPU inference when available'),
    }},
    'motion-analyze': {'params': {
        'input': _str_param('--input', description='Local video file or folder of clips (optional when --make-lut is set)'),
        'out': _str_param('--out', required=True, description='New output directory for motion-report.json and optional .cube LUT'),
        'sample_fps': _num_param('--sample-fps'),
        'window': _num_param('--window'),
        'backend': _str_param('--backend', choices=('auto', 'neuflow', 'farneback')),
        'gpu': _bool_param('--gpu', 'Enable CUDA GPU inference for NeuFlow v2 ONNX'),
        'make_lut': _str_param('--make-lut', choices=(
            'none', 'steel_violet', 'cinema_warm', 'teal_orange',
            'agx_base', 'agx_punchy', 'aces_cinema', 'aces_filmic_warm',
            'opendrt_filmic', 'match_reference',
            'fuji_eterna_air', 'kodak_2383_d65', 'hk_wong_green_amber', 'minidv_2004_ccd', 'oriental_ink_gotham',
            'knk_motivated_noir',
        )),
        'match_reference': _str_param('--match-reference', description='Local reference image/video for Oklab MKL color transfer (--make-lut match_reference)'),
        'match_strength': _num_param('--match-strength', description='Reference LUT blend strength in [0, 1] (default 0.85)'),
        'apply_still': _str_param('--apply-still', description='Optional still image to grade directly with the exported .cube LUT -> graded_still.png'),
        'lut_strength': _num_param('--lut-strength', description='Blend strength in [0, 1] for --apply-still (default 1.0)'),
        'lut_size': _num_param('--lut-size', 'integer'),
    }},
    'interpolate': {'params': {
        'input': _str_param('--input', required=True, description='Local video file to interpolate'),
        'out': _str_param('--out', required=True, description='New output directory for interpolated.mp4'),
        'multiplier': _num_param('--multiplier'),
        'target_fps': _num_param('--target-fps'),
        'slow_factor': _num_param('--slow-factor', description='Playback speed factor in [0.125, 1.0] (e.g. 0.5 = 2x slow-mo)'),
        'model': _str_param('--model', description='RIFE model name (e.g. auto, rife-v4.6, rife-anime)'),
        'backend': _str_param('--backend', choices=('auto', 'rife', 'minterpolate')),
        'deband': _bool_param('--deband', 'Apply FFmpeg deband filter to reduce 8-bit anime banding'),
        'gpu_id': _num_param('--gpu-id', 'integer', description='Vulkan GPU device index (-1=CPU, 0=RTX 3060)'),
        'local_only': _bool_param('--local-only', 'Bypass cloud_thin/hybrid auto-routing and run strictly locally'),
    }},
    'depth': {'params': {
        'input': _str_param('--input', required=True, description='Local video or image file'),
        'out': _str_param('--out', required=True, description='New output directory for depth map, DoF preview, and parallax layers'),
        'backend': _str_param('--backend', choices=('auto', 'video-depth-anything', 'depth-anything-v2', 'gradient')),
        'input_size': _num_param('--input-size', 'integer'),
        'max_frames': _num_param('--max-frames', 'integer'),
        'dof_focus': _num_param('--dof-focus'),
        'dof_blur': _num_param('--dof-blur'),
        'parallax_layers': _bool_param('--parallax-layers', 'Export ProRes 4444 fg/bg split and EffectCraft 3D parallax spec'),
        'gpu': _bool_param('--gpu', 'Enable CUDA GPU inference when available'),
        'local_only': _bool_param('--local-only', 'Bypass cloud_thin/hybrid auto-routing and run strictly locally'),
    }},
    'shot-search': {'params': {
        'input': _str_param('--input', required=True, description='Local video file or folder of videos'),
        'query': _str_param('--query', required=True, description='Natural-language shot search query (CN or EN)'),
        'out': _str_param('--out', required=True, description='New output directory for shot-search-report.json and thumbnails'),
        'top_k': _num_param('--top-k', 'integer'),
        'stride': _num_param('--stride'),
        'detector': _str_param('--detector', choices=('auto', 'pyscenedetect', 'adaptive', 'stride')),
        'adaptive_threshold': _num_param('--adaptive-threshold', description='Threshold for the adaptive scene detector'),
        'index_cache': _str_param('--index-cache', description='External directory to cache shot embeddings'),
        'backend': _str_param('--backend', choices=('auto', 'siglip2', 'histogram')),
        'gpu': _bool_param('--gpu', 'Enable CUDA GPU inference when available'),
        'with_motion': _bool_param('--with-motion', 'Attach optical-flow entry/exit motion & zoom trends to top-K matched shots'),
        'local_only': _bool_param('--local-only', 'Bypass cloud_thin/hybrid auto-routing and run strictly locally'),
    }},
    'shader-fx': {
        'params': {},
        'subcommands': {
            'transition': {
                'from': _str_param('--from', required=True, description='Source clip or still image A'),
                'to': _str_param('--to', required=True, description='Destination clip or still image B'),
                'out': _str_param('--out', required=True, description='New output directory for transition.mp4'),
                'preset': _str_param('--preset', choices=(
                    'directionalwarp', 'crosszoom', 'glitch_memories', 'swirl', 'radial',
                    'zoom_in_circles', 'wind', 'dreamy_zoom', 'burn', 'chromatic_split',
                    'whip_pan', 'flash_white', 'pixelize', 'ripple', 'noise_dissolve',
                    'doorway', 'slice_shift', 'circle_iris', 'venetian_blinds',
                    'luma_highlight', 'luma_shadow', 'organic_diagonal_wipe', 'crystal_prism_dissolve',
                    'anamorphic_whip', 'diagonal_slice_shear', 'suction_shake', 'rotating_jaws',
                )),
                'shader': _str_param('--shader', description='Optional custom GL-Transitions .glsl shader file'),
                'duration': _num_param('--duration'),
                'fps': _num_param('--fps'),
                'width': _num_param('--width', 'integer'),
                'height': _num_param('--height', 'integer'),
                'easing': _str_param('--easing', choices=('linear', 'ease_in_out', 'expo_in_out')),
                'params': _str_param('--params', description='Optional JSON uniform overrides'),
            },
            'effect': {
                'input': _str_param('--input', required=True, description='Local video or image file'),
                'out': _str_param('--out', required=True, description='New output directory for effect.mp4 or effect.mov'),
                'preset': _str_param('--preset', choices=(
                    'halation_bloom', 'light_leak', 'impact_shake', 'handheld_shake', 'twitch',
                    'datamosh', 'prism_chromatic', 'film_grain_vignette', 'glitch_scanline',
                    'radial_zoom_blur', 'duotone_grade', 'color_pop', 'neon_strobe',
                    'dot_grid_backdrop', 'halftone_print', 'mirror_tile', 'echo_chromatic_snap',
                    'shutter_motion_blur', 'deep_glow', 'layer_motion_blur', 'light_wrap',
                    'light_sweep', 'lens_flare', 'chroma_key', 'roughen_edges',
                    'mesh_warp', 'turbulent_displace', 'polar_warp',
                    'god_rays', 'glass_refraction',
                    'glass_swipe', 'outline_pop', 'optical_clarity', 'depth_parallax', 'alpha_rim_glow',
                    'white_mist', 'black_pro_mist', 'minidv_ccd', 'film_print_grade', 'impact_flash_invert',
                )),
                'shader': _str_param('--shader', description='Optional custom ISF .fs shader file'),
                'duration': _num_param('--duration'),
                'fps': _num_param('--fps'),
                'max_frames': _num_param('--max-frames', 'integer'),
                'params': _str_param('--params', description='Optional JSON input/uniform overrides'),
                'bg': _str_param('--bg', description='Optional background image/video for optical light_wrap'),
                'alpha': _bool_param('--alpha', 'Export RGBA ProRes 4444 (yuva444p12le) .mov'),
            },
            'chain': {
                'input': _str_param('--input', required=True, description='Local video or image file'),
                'out': _str_param('--out', required=True, description='New output directory for chain.mp4 or chain.mov'),
                'preset': _str_param('--preset', choices=(
                    'warm_cinematic', 'neon_night', 'action_impact',
                    'japanese_eterna_air', 'vintage_minidv_memory', 'kodak_2383_cinema', 'hk_neon_melancholy', 'oriental_ink_cinema',
                    'wushan_hitstop_impact', 'knk_motivated_noir',
                )),
                'duration': _num_param('--duration'),
                'fps': _num_param('--fps'),
                'max_frames': _num_param('--max-frames', 'integer'),
                'params': _str_param('--params', description='Optional JSON step uniform overrides keyed by preset name'),
                'bg': _str_param('--bg', description='Optional background file'),
                'alpha': _bool_param('--alpha', 'Export RGBA ProRes 4444 (yuva444p12le) .mov'),
            },
        },
    },
    'stock': {
        'params': {},
        'subcommands': {
            'status': {},
            'search': {
                'provider': _str_param('--provider', choices=('auto', 'pexels', 'pixabay', 'openverse', 'commons', 'freesound')),
                'kind': _str_param('--kind', choices=('image', 'video', 'audio')),
                'query': _str_param('--query', required=True),
                'orientation': _str_param('--orientation', choices=('any', 'portrait', 'landscape')),
                'lang': _str_param('--lang', choices=('en-US', 'zh-CN')),
                'limit': _num_param('--limit', 'integer'),
                'cache': _str_param('--cache'),
                'out': _str_param('--out', required=True),
            },
            'fetch': {
                'results': _str_param('--results', required=True),
                'id': _str_param('--id', required=True),
                'out': _str_param('--out', required=True),
                'max_mb': _num_param('--max-mb', 'integer'),
                'review_note': _str_param('--review-note', required=True),
                'allow_sharealike': _bool_param('--allow-sharealike'),
            },
            'register': {
                'input': _str_param('--input', required=True),
                'provider': _str_param('--provider', required=True, choices=('pexels', 'pixabay', 'openverse', 'commons', 'freesound', 'mixkit')),
                'source': _str_param('--source', required=True),
                'creator': _str_param('--creator', required=True),
                'title': _str_param('--title'),
                'license': _str_param('--license', required=True),
                'license_url': _str_param('--license-url', required=True),
                'review_note': _str_param('--review-note', required=True),
                'allow_sharealike': _bool_param('--allow-sharealike'),
            },
        },
    },
    'gflow': {
        'params': {},
        'subcommands': {
            'status': {
                'cli': _str_param('--cli'),
                'live': _bool_param('--live'),
                'profile': _str_param('--profile'),
            },
            'credits': {
                'cli': _str_param('--cli'),
                'profile': _str_param('--profile'),
                'all': _bool_param('--all'),
                'refresh': _bool_param('--refresh'),
            },
            'models': {
                'cli': _str_param('--cli'),
            },
            'lint': {
                'prompt': _str_param('--prompt'),
                'ref': _list_param('--ref', 'string', repeat=True),
                'is_video': _bool_param('--is-video'),
                'strict_richness': _bool_param('--strict-richness'),
                'cast_bible': _str_param('--cast-bible'),
                'shots': _str_param('--shots'),
                'workflow_mode': _str_param('--workflow-mode', choices=('motion_first', 'hybrid_precision', 'continuity_first', 'performance_driven')),
                'genre': _str_param('--genre', choices=_PROMPT_CRAFT_GENRE_CHOICES),
            },
            'image': {
                'prompt': _str_param('--prompt', required=True),
                'out': _str_param('--out', required=True),
                'name': _str_param('--name'),
                'ref': _list_param('--ref', 'string', repeat=True),
                'model': _str_param('--model', choices=('nano3', 'nano-3', 'nano2', 'nano21', 'nano2.1', 'nano-2.1', 'nano-pro', 'nano2-lite', 'image4', 'imagen4')),
                'aspect': _str_param('--aspect', choices=('16:9', '9:16', '1:1', '4:3', '3:4', '8:1', '4:1', '21:9', '3:2', '5:4', '1:8', '1:4', '2:3', '4:5')),
                'count': _num_param('--count', 'integer'),
                'project': _str_param('--project'),
                'profile': _str_param('--profile'),
                'browser_visibility': _str_param('--browser-visibility', choices=('auto', 'headless', 'headed')),
                'review_note': _str_param('--review-note'),
                'dry_run': _bool_param('--dry-run'),
                'cli': _str_param('--cli'),
            },
            'video': {
                'prompt': _str_param('--prompt', required=True),
                'out': _str_param('--out', required=True),
                'mode': _str_param('--mode', choices=('auto', 't2v', 'i2v', 'r2v')),
                'name': _str_param('--name'),
                'initial_frame': _str_param('--initial-frame'),
                'end_frame': _str_param('--end-frame'),
                'ref': _list_param('--ref', 'string', repeat=True),
                'model': _str_param('--model', choices=('omni-1.2', 'omni-1.2-flash', 'omni-flash', 'veo-lite', 'veo-fast', 'veo-quality', 'veo-lite-lp')),
                'aspect': _str_param('--aspect', choices=('16:9', '9:16')),
                'duration': _num_param('--duration', 'integer'),
                'resolution': _str_param('--resolution', choices=('360p', '720p')),
                'count': _num_param('--count', 'integer'),
                'max_credits': _num_param('--max-credits', 'integer'),
                'project': _str_param('--project'),
                'profile': _str_param('--profile'),
                'browser_visibility': _str_param('--browser-visibility', choices=('auto', 'headless', 'headed')),
                'normalize': _bool_param('--normalize'),
                'target_fps': _num_param('--target-fps', 'integer'),
                'review_note': _str_param('--review-note'),
                'dry_run': _bool_param('--dry-run'),
                'force': _bool_param('--force', 'Override prompt_guard hard blockers before generation'),
                'cli': _str_param('--cli'),
            },
            'bridge': {
                'from_video': _str_param('--from-video', required=True),
                'from_time': _num_param('--from-time'),
                'to_video': _str_param('--to-video'),
                'to_time': _num_param('--to-time'),
                'out': _str_param('--out', required=True),
                'name': _str_param('--name'),
                'prompt': _str_param('--prompt'),
                'model': _str_param('--model', choices=('omni-1.2', 'omni-1.2-flash', 'omni-flash', 'veo-lite', 'veo-fast', 'veo-quality', 'veo-lite-lp')),
                'aspect': _str_param('--aspect', choices=('16:9', '9:16')),
                'duration': _num_param('--duration', 'integer'),
                'resolution': _str_param('--resolution', choices=('360p', '720p')),
                'max_credits': _num_param('--max-credits', 'integer'),
                'project': _str_param('--project'),
                'profile': _str_param('--profile'),
                'browser_visibility': _str_param('--browser-visibility', choices=('auto', 'headless', 'headed')),
                'normalize': _bool_param('--normalize'),
                'target_fps': _num_param('--target-fps', 'integer'),
                'review_note': _str_param('--review-note'),
                'dry_run': _bool_param('--dry-run'),
                'cli': _str_param('--cli'),
            },
        },
    },
    'prompt-craft': {
        'params': {},
        'subcommands': {
            'list': {
                'category': _str_param('--category', choices=('all', 'camera', 'phase', 'scale', 'lens', 'lighting', 'film_stock', 'optical_filter', 'reference_strategies', 'models', 'workflows', 'genres', 'model_profiles', 'blueprints', 'prompt_blueprints')),
            },
            'route': {
                'genre': _str_param('--genre', choices=_PROMPT_CRAFT_GENRE_CHOICES, description='Optional production genre; omit when routing directly from --brief'),
                'brief': _str_param('--brief', description='Optional creative brief or scene summary for cross-genre automatic knowledge routing'),
                'stage': _str_param('--stage', choices=_KNOWLEDGE_STAGE_CHOICES, description='Workflow stage: script, storyboard, prompt, edit, or review'),
                'shot_role': _str_param('--shot-role', choices=('sensory_broll', 'product_action', 'hero_packshot', 'dialogue_continuity', 'performance_ugc', 'complex_vfx')),
                'model': _str_param('--model', choices=_PROMPT_CRAFT_MODEL_CHOICES),
                'submodel': _str_param('--submodel'),
                'medium': _str_param('--medium', choices=('live_action', '3d_animation', '2d_anime')),
                'duration': _num_param('--duration'),
                'ref': _list_param('--ref', 'string', repeat=True),
                'is_video': _bool_param('--is-video'),
                'has_initial_frame': _bool_param('--has-initial-frame'),
                'has_end_frame': _bool_param('--has-end-frame'),
                'project_dir': _str_param('--project-dir', description='Optional local project directory to read project-scoped edit review and feedback memory (read-only)'),
            },
            'compile': {
                'model': _str_param('--model', choices=_PROMPT_CRAFT_MODEL_CHOICES),
                'submodel': _str_param('--submodel'),
                'medium': _str_param('--medium', choices=('live_action', '3d_animation', '2d_anime')),
                'lang': _str_param('--lang', choices=('zh', 'en')),
                'scale': _str_param('--scale', choices=('ecu', 'cu', 'mcu', 'ms', 'mls', 'ws', 'ews', 'ots', 'pov', 'low_angle', 'high_angle', 'top_down')),
                'lens': _str_param('--lens', choices=('24mm', '35mm', '50mm', '85mm', '135mm', 'anamorphic')),
                'camera_move': _str_param('--camera-move', choices=('static_hold', 'dolly_in', 'dolly_out', 'truck_left', 'truck_right', 'pedestal_up', 'pedestal_down', 'pan_left', 'pan_right', 'tilt_up', 'tilt_down', 'tracking_follow', 'tracking_lead', 'orbit_arc', 'crane_up_reveal', 'crane_down_enter', 'handheld_intimate', 'rack_focus', 'dutch_push', 'dolly_zoom', 'whip_pan', 'fpv_flythrough')),
                'speed': _str_param('--speed', choices=('slow', 'medium', 'fast')),
                'phase': _str_param('--phase', choices=('preemptive', 'sync', 'delayed', 'refuse_follow')),
                'trigger': _str_param('--trigger'),
                'end_state': _str_param('--end-state'),
                'subject': _str_param('--subject'),
                'action': _str_param('--action'),
                'environment': _str_param('--environment'),
                'lighting': _str_param('--lighting', choices=(
                    'chiaroscuro', 'rembrandt', 'motivated_practical', 'rim_backlight', 'soft_natural', 'neon_cyber', 'cel_flat',
                    'japanese_backlight_air', 'deakins_motivated_single', 'blue_hour_melancholy', 'overcast_translucent', 'hk_fluorescent_neon', 'chinese_ink_limited_palette', 'knk_motivated_noir',
                )),
                'film_stock': _str_param('--film-stock', choices=(
                    'vision3_500t', 'cinestill_800t', 'portra_400', 'stylized_3d', 'cel_2d',
                    'fuji_eterna_250d', 'fuji_pro400h', 'kodak_2383_print', 'minidv_2004_ccd', 'ilford_hp5_bw', 'red_helium_oriental_ink',
                )),
                'optical_filter': _str_param('--optical-filter', choices=(
                    'white_mist_1_4', 'black_pro_mist_1_4', 'black_pro_mist_1_8', 'glimmerglass_1_4', 'vintage_anamorphic_flare', 'clean_prime',
                )),
                'reference_strategy': _str_param('--reference-strategy', choices=('asset_modular', 'keyframe_anchored', 'pure_t2v')),
                'prompt_template': _str_param('--prompt-template', choices=('drama_script_supervisor', 'action_physics_choreography', 'micro_insert_bridge')),
                'spatial_map': _str_param('--spatial-map'),
                'prop_ledger': _str_param('--prop-ledger'),
                'speaker_lock': _str_param('--speaker-lock'),
                'reference_authority': _str_param('--reference-authority'),
                'combat_physics': _str_param('--combat-physics'),
                'back_to_front_reveal': _bool_param('--back-to-front-reveal'),
                'dialogue': _str_param('--dialogue'),
                'sfx': _str_param('--sfx'),
                'ambient': _str_param('--ambient'),
                'duration': _num_param('--duration'),
                'aspect': _str_param('--aspect'),
                'has_initial_frame': _bool_param('--has-initial-frame'),
                'has_end_frame': _bool_param('--has-end-frame'),
                'edit_instruction': _str_param('--edit-instruction'),
                'on_screen_text': _str_param('--on-screen-text'),
                'character_orientation': _str_param('--character-orientation', choices=('video', 'image')),
                'ref': _list_param('--ref', 'string', repeat=True),
                'camera_side': _str_param('--camera-side'),
                'flow_direction': _str_param('--flow-direction'),
                'style_notes': _str_param('--style-notes'),
                'shots': _str_param('--shots'),
                'cast_bible': _str_param('--cast-bible'),
                'workflow_mode': _str_param('--workflow-mode', choices=('motion_first', 'hybrid_precision', 'continuity_first', 'performance_driven')),
                'genre': _str_param('--genre', choices=_PROMPT_CRAFT_GENRE_CHOICES),
                'quick': _bool_param('--quick', 'Skip default triad/richness/viral storyboard checks for a quick compile'),
                'out': _str_param('--out'),
            },
            'lint': {
                'prompt': _str_param('--prompt'),
                'model': _str_param('--model', choices=_PROMPT_CRAFT_MODEL_CHOICES),
                'submodel': _str_param('--submodel'),
                'medium': _str_param('--medium', choices=('live_action', '3d_animation', '2d_anime')),
                'duration': _num_param('--duration'),
                'aspect': _str_param('--aspect'),
                'has_initial_frame': _bool_param('--has-initial-frame'),
                'has_end_frame': _bool_param('--has-end-frame'),
                'is_video': _bool_param('--is-video'),
                'strict_camera': _bool_param('--strict-camera'),
                'strict_richness': _bool_param('--strict-richness'),
                'viral_discipline': _bool_param('--viral-discipline', 'Warn when a video prompt lacks empirical LibTV hygiene (no-BGM pure ambient, textless frame, anti-AI-gloss live camera cues)'),
                'ref': _list_param('--ref', 'string', repeat=True),
                'reference_strategy': _str_param('--reference-strategy', choices=('asset_modular', 'keyframe_anchored', 'pure_t2v')),
                'back_to_front_reveal': _bool_param('--back-to-front-reveal'),
                'cast_bible': _str_param('--cast-bible'),
                'shots': _str_param('--shots'),
                'audit_narrative': _bool_param('--audit-narrative', 'Run mute-pantomime event hook, ambient-density, prop-state monotonicity, and cold/warm contrast checks on --shots'),
                'viral_gate': _bool_param('--viral-gate', 'Enforce empirical LibTV viral retention gates on --shots (no black open/mid resets, <=4s opening cut, <=5s hook, CV variation, concrete anchors)'),
                'triad_gate': _bool_param('--triad-gate', 'Run pre-shoot Screenwriter + Director + Editor paper-edit triad audit on --shots'),
                'paper_edit_out': _str_param('--paper-edit-out', description='Write openedit.paper_edit.v1 pre-shoot timeline skeleton JSON from --shots'),
                'workflow_mode': _str_param('--workflow-mode', choices=('motion_first', 'hybrid_precision', 'continuity_first', 'performance_driven')),
                'genre': _str_param('--genre', choices=_PROMPT_CRAFT_GENRE_CHOICES),
                'quick': _bool_param('--quick', 'Opt out of default triad/richness/viral checks when linting --shots'),
            },
            'optimize': {
                'prompt': _str_param('--prompt', description='Single prompt text to optimize or verify (mutually exclusive with --shots)'),
                'shots': _str_param('--shots', description='Storyboard JSON path to optimize per shot (mutually exclusive with --prompt)'),
                'model': _str_param('--model', choices=_PROMPT_CRAFT_MODEL_CHOICES),
                'submodel': _str_param('--submodel'),
                'medium': _str_param('--medium', choices=('live_action', '3d_animation', '2d_anime')),
                'genre': _str_param('--genre', choices=_PROMPT_CRAFT_GENRE_CHOICES),
                'duration': _num_param('--duration'),
                'aspect': _str_param('--aspect'),
                'ref': _list_param('--ref', 'string', repeat=True),
                'is_video': _bool_param('--is-video'),
                'has_initial_frame': _bool_param('--has-initial-frame'),
                'has_end_frame': _bool_param('--has-end-frame'),
                'feedback': _str_param('--feedback', description='Free-text revision feedback for a single shot'),
                'review': _str_param('--review', description='Path to structured review JSON (issues/keep/edits/reference_checks/outcome)'),
                'media': _str_param('--media', description='Local generated image or video path for on-demand motion/visual evidence'),
                'candidate': _str_param('--candidate', description='External or hand-edited candidate prompt to verify against original constraints'),
                'record_case': _bool_param('--record-case', 'Explicitly record a reviewed outcome into the local sanitized SQLite case library'),
                'out': _str_param('--out', description='Optional new JSON output path (refuses overwrite)'),
            },
            'corpus-build': {
                'source': _str_param('--source', required=True, description='Local directory containing public canvas JSON files or research root with canvases/'),
                'out': _str_param('--out', description='Optional new JSON output path (refuses overwrite)'),
            },
            'corpus-status': {
                'out': _str_param('--out', description='Optional new JSON output path (refuses overwrite)'),
            },
            'corpus-search': {
                'brief': _str_param('--brief', required=True, description='Creative brief or shot description for similar real-work example search'),
                'model': _str_param('--model', choices=_PROMPT_CRAFT_MODEL_CHOICES),
                'submodel': _str_param('--submodel'),
                'medium': _str_param('--medium', choices=('live_action', '3d_animation', '2d_anime')),
                'genre': _str_param('--genre', choices=_PROMPT_CRAFT_GENRE_CHOICES),
                'duration': _num_param('--duration'),
                'ref': _list_param('--ref', 'string', repeat=True),
                'is_video': _bool_param('--is-video'),
                'limit': _num_param('--limit', 'integer'),
                'out': _str_param('--out', description='Optional new JSON output path (refuses overwrite)'),
            },
            'compare': {
                'input': _str_param('--input', required=True, description='Local JSON file describing base_prompt, baseline_config, and variants for A/B comparison'),
                'out': _str_param('--out', description='Optional new JSON output path (refuses overwrite)'),
            },
        },
    },
    'modeling': {
        'params': {},
        'subcommands': {
            'workflow': {
                'out': _str_param('--out', description='Optional new external directory to scaffold starter checklist and sample_rings.json'),
            },
            'inspect': {
                'input': _str_param('--input', required=True, description='Local .glb or .vrm file path'),
            },
            'groom': {
                'input': _str_param('--input', required=True, description='Partitioned hair curve .npz path'),
                'baseline': _str_param('--baseline', description='Optional baseline hair curve .npz for root/tip/length diff'),
            },
            'loft': {
                'input': _str_param('--input', required=True, description='Cross-section rings JSON ({name, rings_mm})'),
                'out': _str_param('--out', required=True, description='New external output directory for cage.obj and cage_meshes.npz'),
            },
            'rig-check': {
                'work': _str_param('--work', required=True, description='Rig work directory containing rig_spec.json, cage_meshes.npz, cage_weights.npz, and optional weights_packed.npz'),
            },
            'verify': {
                'work': _str_param('--work', required=True, description='Rig work directory containing receipts'),
                'blend': _str_param('--blend', required=True, description='Delivery .blend path'),
                'source': _str_param('--source', description='Optional source .blend path'),
                'video': _str_param('--video', description='Optional delivery .mp4 path for strict decode & receipt cross-check'),
            },
        },
    },
    'whitebox': {
        'params': {},
        'subcommands': {
            'analyze': {
                'input': _str_param('--input', required=True),
                'out': _str_param('--out', required=True),
                'detector': _str_param('--detector', choices=('auto', 'pyscenedetect', 'adaptive', 'ffmpeg', 'none')),
                'content_threshold': _num_param('--content-threshold'),
                'adaptive_threshold': _num_param('--adaptive-threshold'),
                'threshold': _num_param('--threshold'),
                'min_scene_seconds': _num_param('--min-scene-seconds'),
                'short_shot_threshold': _num_param('--short-shot-threshold'),
                'contact_fps': _num_param('--contact-fps'),
                'extract_clips': _bool_param('--extract-clips'),
            },
            'mannequin-prompt': {
                'stage': _str_param('--stage', choices=('stage1', 'stage2')),
                'preset': _str_param('--preset', choices=('blank_joint', 'single_clay', 'multi_redwhite', 'multi_white')),
                'platform': _str_param('--platform', choices=('flow', 'seedance', 'generic')),
                'background': _str_param('--background', choices=('auto', 'studio_grey', 'chroma_green', 'keep_geometry_clay')),
                'subject_count': _num_param('--subject-count', 'integer'),
                'gender': _str_param('--gender'),
                'source_duration': _num_param('--source-duration'),
                'aspect': _str_param('--aspect'),
                'hero_desc': _str_param('--hero-desc'),
                'scene_desc': _str_param('--scene-desc'),
                'keep_prop': _str_param('--keep-prop'),
                'no_clean_artifacts': _bool_param('--no-clean-artifacts'),
                'timeline_json': _str_param('--timeline-json'),
                'out': _str_param('--out'),
            },
            'assemble': {
                'clips': _list_param('--clips', 'string', required=True),
                'source': _str_param('--source', required=True),
                'durations': _list_param('--durations', 'number'),
                'fps': _num_param('--fps'),
                'width': _num_param('--width', 'integer'),
                'height': _num_param('--height', 'integer'),
                'no_audio': _bool_param('--no-audio'),
                'compare': _bool_param('--compare'),
                'contact_sheet': _bool_param('--contact-sheet'),
                'out': _str_param('--out', required=True),
            },
            'photo-grid': {
                'input': _str_param('--input', required=True),
                'out': _str_param('--out', required=True),
                'no_lines': _bool_param('--no-lines'),
            },
            'scaffold': {
                'template': _str_param('--template', choices=('multicam', 'topdown_formation', 'photo_corridor')),
                'out': _str_param('--out', required=True),
            },
            'probe': {
                'scene': _str_param('--scene', required=True),
                'verbose': _bool_param('--verbose'),
                'out': _str_param('--out'),
            },
            'prompt': {
                'scene': _str_param('--scene', required=True),
                'platform': _str_param('--platform', choices=('seedance', 'flow', 'generic')),
                'out': _str_param('--out'),
            },
            'render': {
                'scene': _str_param('--scene', required=True),
                'out': _str_param('--out', required=True),
                'mode': _str_param('--mode', choices=('build', 'preview', 'video')),
                'times': _str_param('--times'),
                'quality': _str_param('--quality', choices=('draft', 'looks', 'delivery')),
                'skip_probe': _bool_param('--skip-probe'),
                'no_fix_f0': _bool_param('--no-fix-f0'),
                'browser_gpu': _bool_param('--browser-gpu'),
            },
        },
    },
    'colab-sr': {
        'params': {},
        'subcommands': {
            'status': {
                'cli': _str_param('--cli'),
                'live': _bool_param('--live'),
            },
            'usage': {
                'cli': _str_param('--cli'),
            },
            'models': {},
            'upscale': {
                'input': _str_param('--input', required=True),
                'out': _str_param('--out', required=True),
                'name': _str_param('--name'),
                'backend': _str_param('--backend', choices=('realesrgan', 'seedvr2')),
                'model': _str_param('--model', choices=('realesrgan_x4', 'realesrgan_x2', 'realesrgan_general_x4v3', 'anime_6b', 'anime_video', 'seedvr2_3b', 'seedvr2_7b')),
                'scale': _num_param('--scale'),
                'resolution': _num_param('--resolution', 'integer'),
                'gpu': _str_param('--gpu', choices=('T4', 'L4', 'A100', 'H100', 'G4')),
                'fallback_gpu': _str_param('--fallback-gpu', choices=('T4', 'L4', 'A100', 'H100', 'G4', 'none')),
                'high_mem': _bool_param('--high-mem'),
                'start': _num_param('--start'),
                'duration': _num_param('--duration'),
                'chunk_seconds': _num_param('--chunk-seconds'),
                'max_upload_mb': _num_param('--max-upload-mb', 'integer'),
                'tile': _num_param('--tile', 'integer'),
                'batch_size': _num_param('--batch-size', 'integer'),
                'normalize': _bool_param('--normalize'),
                'target_fps': _num_param('--target-fps', 'integer'),
                'session': _str_param('--session'),
                'keep_session': _bool_param('--keep-session'),
                'review_note': _str_param('--review-note'),
                'dry_run': _bool_param('--dry-run'),
                'cli': _str_param('--cli'),
            },
        },
    },
    'colab-3d': {
        'params': {},
        'subcommands': {
            'status': {
                'cli': _str_param('--cli'),
                'live': _bool_param('--live'),
            },
            'usage': {
                'cli': _str_param('--cli'),
            },
            'presets': {},
            'shape': {
                'input': _str_param('--input', required=True),
                'out': _str_param('--out', required=True),
                'name': _str_param('--name'),
                'model': _str_param('--model', choices=('hunyuan3d_2mini',)),
                'gpu': _str_param('--gpu', choices=('T4', 'L4', 'A100', 'H100', 'G4')),
                'high_mem': _bool_param('--high-mem'),
                'steps': _num_param('--steps', 'integer'),
                'octree_resolution': _num_param('--octree-resolution', 'integer'),
                'max_upload_mb': _num_param('--max-upload-mb', 'integer'),
                'session': _str_param('--session'),
                'keep_session': _bool_param('--keep-session'),
                'review_note': _str_param('--review-note'),
                'dry_run': _bool_param('--dry-run'),
                'cli': _str_param('--cli'),
            },
            'render': {
                'out': _str_param('--out', required=True),
                'mode': _str_param('--mode', choices=('preview', 'turntable', 'blend', 'custom')),
                'mesh': _str_param('--mesh'),
                'blend': _str_param('--blend'),
                'script': _str_param('--script'),
                'skill': _str_param('--skill'),
                'skill_script': _str_param('--skill-script'),
                'script_args_json': _str_param('--script-args-json'),
                'name': _str_param('--name'),
                'hdri': _str_param('--hdri', choices=('studio_small_09', 'studio_small_08', 'photo_studio_loft_hall')),
                'backdrop': _str_param('--backdrop', choices=('dark', 'white', 'transparent')),
                'format': _str_param('--format', choices=('png', 'mp4', 'mov')),
                'engine': _str_param('--engine', choices=('cycles', 'eevee')),
                'gpu': _str_param('--gpu', choices=('T4', 'L4', 'A100', 'H100', 'G4')),
                'high_mem': _bool_param('--high-mem'),
                'frames': _num_param('--frames', 'integer'),
                'frame_start': _num_param('--frame-start', 'integer'),
                'preview_frame': _num_param('--preview-frame', 'integer'),
                'fps': _num_param('--fps', 'integer'),
                'samples': _num_param('--samples', 'integer'),
                'width': _num_param('--width', 'integer'),
                'height': _num_param('--height', 'integer'),
                'rot_x': _num_param('--rot-x'),
                'rot_y': _num_param('--rot-y'),
                'rot_z': _num_param('--rot-z'),
                'max_upload_mb': _num_param('--max-upload-mb', 'integer'),
                'normalize': _bool_param('--normalize'),
                'target_fps': _num_param('--target-fps', 'integer'),
                'session': _str_param('--session'),
                'keep_session': _bool_param('--keep-session'),
                'review_note': _str_param('--review-note'),
                'dry_run': _bool_param('--dry-run'),
                'cli': _str_param('--cli'),
            },
            'exec': {
                'out': _str_param('--out', required=True),
                'skill': _str_param('--skill'),
                'script': _str_param('--script', required=True),
                'blend': _str_param('--blend'),
                'mesh': _str_param('--mesh'),
                'args_json': _str_param('--args-json'),
                'download_blend': _bool_param('--download-blend'),
                'name': _str_param('--name'),
                'gpu': _str_param('--gpu', choices=('T4', 'L4', 'A100', 'H100', 'G4')),
                'high_mem': _bool_param('--high-mem'),
                'max_upload_mb': _num_param('--max-upload-mb', 'integer'),
                'session': _str_param('--session'),
                'keep_session': _bool_param('--keep-session'),
                'dry_run': _bool_param('--dry-run'),
                'cli': _str_param('--cli'),
            },
        },
    },
    'mesh-avatar': {
        'params': {},
        'subcommands': {
            'status': {'studio': _str_param('--studio')},
            'configure': {'studio': _str_param('--studio', required=True)},
            'inspect-video': {
                'video': _str_param('--video', required=True),
                'out': _str_param('--out', required=True),
                'start': _num_param('--start'),
                'duration': _num_param('--duration'),
                'samples': _num_param('--samples', 'integer'),
            },
            'prepare-character': {
                'studio': _str_param('--studio'),
                'image': _str_param('--image', required=True),
                'video': _str_param('--video', required=True),
                'times': _list_param('--times', 'number', required=True),
                'name': _str_param('--name'),
            },
            'prepare-variants': {
                'studio': _str_param('--studio'),
                'project': _str_param('--project', required=True),
            },
            'plan-variants': {
                'studio': _str_param('--studio'),
                'project': _str_param('--project', required=True),
                'selection': _str_param('--selection', required=True),
            },
            'build-character': {
                'studio': _str_param('--studio'),
                'project': _str_param('--project', required=True),
            },
            'pack-character': {
                'studio': _str_param('--studio'),
                'project': _str_param('--project', required=True),
                'out': _str_param('--out', required=True),
                'require_sprites': _bool_param('--require-sprites'),
            },
            'render': {
                'studio': _str_param('--studio'),
                'avatar': _str_param('--avatar', required=True),
                'out': _str_param('--out', required=True),
                'frames': _num_param('--frames', 'integer', required=True),
                'keyframes': _str_param('--keyframes'),
                'browser': _str_param('--browser'),
                'width': _num_param('--width', 'integer'),
                'height': _num_param('--height', 'integer'),
                'fps': _num_param('--fps', 'integer'),
                'codec': _str_param('--codec', choices=('png', 'prores_4444')),
                'fit': _str_param('--fit', choices=('contain', 'cover')),
            },
            'attach': {
                'plan': _str_param('--plan', required=True),
                'video': _str_param('--video', required=True),
                'out': _str_param('--out', required=True),
                'start': _num_param('--start', required=True),
                'track': _str_param('--track'),
            },
        },
    },
    'manim': {
        'params': {},
        'subcommands': {
            'status': {},
            'render': {
                'script': _str_param('--script', required=True),
                'scene': _str_param('--scene', required=True),
                'out': _str_param('--out', required=True),
                'quality': _str_param('--quality', choices=('l', 'm', 'h', 'k')),
                'width': _num_param('--width', 'integer'),
                'height': _num_param('--height', 'integer'),
                'fps': _num_param('--fps'),
                'transparent': _bool_param('--transparent'),
                'no_transparent': _bool_param('--no-transparent'),
                'bg_color': _str_param('--bg-color'),
                'timeout': _num_param('--timeout', 'integer'),
                'dry_run': _bool_param('--dry-run'),
            },
        },
    },
    'blender': {
        'params': {},
        'subcommands': {
            'status': {
                'probe_gpu': _bool_param('--probe-gpu'),
            },
            'skills': {
                'query': _str_param('--query'),
                'limit': _num_param('--limit', 'integer'),
            },
            'read-skill': {
                'name': _str_param('--name', required=True),
                'reference': _str_param('--reference'),
                'max_chars': _num_param('--max-chars', 'integer'),
            },
            'exec': {
                'skill': _str_param('--skill'),
                'script': _str_param('--script', required=True),
                'blend': _str_param('--blend'),
                'save': _str_param('--save'),
                'args_json': _str_param('--args-json'),
                'timeout': _num_param('--timeout', 'integer'),
                'dry_run': _bool_param('--dry-run'),
            },
            'render': {
                'blend': _str_param('--blend'),
                'script': _str_param('--script'),
                'out': _str_param('--out', required=True),
                'width': _num_param('--width', 'integer'),
                'height': _num_param('--height', 'integer'),
                'fps': _num_param('--fps'),
                'duration': _num_param('--duration'),
                'frames': _num_param('--frames', 'integer'),
                'frame_start': _num_param('--frame-start', 'integer'),
                'engine': _str_param('--engine', choices=('auto', 'cycles', 'eevee')),
                'samples': _num_param('--samples', 'integer'),
                'transparent': _bool_param('--transparent'),
                'no_transparent': _bool_param('--no-transparent'),
                'preview_frame': _num_param('--preview-frame', 'integer'),
                'preview_only': _bool_param('--preview-only'),
                'draft': _bool_param('--draft'),
                'params_json': _str_param('--params-json'),
                'timeout': _num_param('--timeout', 'integer'),
                'dry_run': _bool_param('--dry-run'),
            },
            'render-glb': {
                'mesh': _str_param('--mesh', required=True),
                'out': _str_param('--out', required=True),
                'mode': _str_param('--mode', choices=('preview', 'turntable', 'orbit')),
                'backdrop': _str_param('--backdrop', choices=('transparent', 'dark', 'white')),
                'hdri': _str_param('--hdri'),
                'material': _str_param('--material', choices=('keep', 'ceramic_white', 'matte_dark', 'brushed_metal')),
                'smooth': _bool_param('--smooth'),
                'no_smooth': _bool_param('--no-smooth'),
                'engine': _str_param('--engine', choices=('auto', 'cycles', 'eevee')),
                'samples': _num_param('--samples', 'integer'),
                'width': _num_param('--width', 'integer'),
                'height': _num_param('--height', 'integer'),
                'fps': _num_param('--fps'),
                'duration': _num_param('--duration'),
                'frames': _num_param('--frames', 'integer'),
                'rot_x': _num_param('--rot-x'),
                'rot_y': _num_param('--rot-y'),
                'rot_z': _num_param('--rot-z'),
                'camera_distance': _num_param('--camera-distance'),
                'camera_elevation': _num_param('--camera-elevation'),
                'lens': _num_param('--lens'),
                'draft': _bool_param('--draft'),
                'timeout': _num_param('--timeout', 'integer'),
                'dry_run': _bool_param('--dry-run'),
            },
        },
    },
    'sam2': {
        'params': {},
        'subcommands': {
            'status': {},
            'segment': {
                'input': _str_param('--input', required=True),
                'out': _str_param('--out', required=True),
                'points': _str_param('--points', description='Prompt points "x,y:1;x2,y2:0" or JSON [[x,y,label],...]'),
                'box': _list_param('--box', 'integer', length=4, description='Prompt pixel box [X, Y, W, H]'),
                'frame_idx': _num_param('--frame-idx', 'integer'),
                'start': _num_param('--start'),
                'duration': _num_param('--duration'),
                'model': _str_param('--model'),
                'model_size': _str_param('--model-size', choices=('tiny', 'small', 'base_plus', 'large')),
                'feather': _num_param('--feather'),
                'dilate': _num_param('--dilate', 'integer'),
                'erode': _num_param('--erode', 'integer'),
                'export_tracking': _bool_param('--export-tracking'),
                'device': _str_param('--device', choices=('auto', 'cuda', 'cpu')),
                'dry_run': _bool_param('--dry-run'),
            },
        },
    },
    'music-gen': {
        'params': {},
        'subcommands': {
            'status': {},
            'presets': {},
            'generate': {
                'out': _str_param('--out', required=True),
                'prompt': _str_param('--prompt'),
                'preset': _str_param('--preset', choices=('tech_launch', 'luxury_cinematic', 'upbeat_promo', 'corporate_warm', 'emotional_piano', 'lo_fi_explainer', 'guofeng_comedy', 'epic_ancient_battle', 'warm_nostalgia', 'short_drama_tension', 'emotional_reversal', 'quirky_stinger')),
                'lyrics': _str_param('--lyrics'),
                'duration': _num_param('--duration'),
                'bpm': _num_param('--bpm', 'integer'),
                'seed': _num_param('--seed', 'integer'),
                'steps': _num_param('--steps', 'integer'),
                'dit_model': _str_param('--dit-model'),
                'lm_model': _str_param('--lm-model'),
                'thinking': _bool_param('--thinking'),
                'backend': _str_param('--backend', choices=('auto', 'local', 'colab')),
                'gpu': _str_param('--gpu', choices=('T4', 'L4', 'A100', 'H100', 'G4')),
                'master': _str_param('--master', choices=('none', 'streaming', 'streaming_aac', 'podcast', 'broadcast')),
                'cli': _str_param('--cli'),
                'timeout': _num_param('--timeout', 'integer'),
                'dry_run': _bool_param('--dry-run'),
            },
            'score': {
                'plan': _str_param('--plan', required=True),
                'genre': _str_param('--genre', choices=('guofeng_comedy', 'short_drama', 'warm_nostalgia', 'commercial')),
                'out': _str_param('--out'),
            },
        },
    },
    'audit': {'params': {
        'plan': _str_param('--plan', required=True, description='Path to validated edit-plan.json'),
        'out': _str_param('--out', required=True, description='New output directory for audit-report.json and optional contact sheet'),
        'export': _str_param('--export', description='Optional exported .mp4/.mov path for strict decode, loudness QC, and contact sheet'),
        'build_dir': _str_param('--build-dir', description='Optional build output directory to verify rendered overlays/*.mov'),
        'beats': _str_param('--beats', description='Optional music-structure (structure.json or dir) or beats dir for cut alignment check'),
        'preset': _str_param('--preset', choices=('streaming', 'streaming_aac', 'podcast', 'broadcast')),
        'profile': _str_param('--profile', choices=(
            'anime_mix', 'lyrical_mv', 'vlog', 'explainer_vertical', 'explainer_horizontal',
            'commercial', 'product_promo', 'corporate_promo', 'short_drama', 'documentary', 'cinema_trailer', 'motion_showreel', 'theatrical_anime',
        ), description='Optional genre style profile override (defaults to plan.style_profile)'),
        'contact_sheet': _bool_param('--contact-sheet', 'Generate qc_contact_sheet.jpg from cut points and uniform frames'),
        'visual_qc': _bool_param('--visual-qc', 'Sample export frames for highlight blowout and near-black QC'),
        'motion_review': _bool_param('--motion-review', 'Generate compact 360p/12fps motion_review.mp4, cut_strips.jpg, and 1s/12f review_sheets'),
        'review_sheets': _bool_param('--review-sheets', 'Generate 1-second 4x3 (12fps default) contact sheets under review_sheets/sec_NNN.jpg'),
        'review_fps': _num_param('--review-fps', description='Frame rate in [1.0, 30.0] for motion_qc, motion_review.mp4, and per-second review sheets (default 12)'),
        'inspect_frames': _bool_param('--inspect-frames', 'Export full-resolution 1:1 PNG frames for anomalies or dense sampling into inspect_frames/'),
        'dense_step': _num_param('--dense-step', description='Dense sampling step in seconds [0.05, 10.0] for 1:1 inspect_frames export'),
        'inspect_max': _num_param('--inspect-max', 'integer', description='Maximum 1:1 inspect PNG frames to export in [1, 360] (default 24)'),
        'font_check': _str_param('--font-check', description='Optional TTF/OTF/TTC font path for caption/overlay glyph coverage check'),
        'blooper_report': _str_param('--blooper-report', description='Optional path to cloud blooper-qc report JSON or directory'),
        'vlm_report': _str_param('--vlm-report', description='Optional path to cloud vlm-review report JSON or directory'),
        'require_cloud_review': _bool_param('--require-cloud-review', 'Enforce 1s/12f review_sheets plus cloud blooper-qc and vlm-review reports as an audit gate'),
        'viral_pacing': _bool_param('--viral-pacing', 'Run empirical LibTV viral pacing & retention audit (black open, first cut, ASL/CV, silence%, open 3s loudness, transcript hooks) on --export'),
        'viral_style': _str_param('--viral-style', choices=('viral_narrative', 'art_festival'), description='Threshold profile for --viral-pacing (default viral_narrative)'),
        'transcript': _str_param('--transcript', description='Optional transcript JSON ([{start,end,text}]) or SRT path for --viral-pacing speech hook metrics'),
        'sheet_frames': _num_param('--sheet-frames', 'integer'),
        'overlap_tolerance': _num_param('--overlap-tolerance'),
    }},
    'editorial-ops': {
        'params': {},
        'subcommands': {
            'match-cut-align': {
                'clip_a': _str_param('--clip-a', required=True),
                'clip_b': _str_param('--clip-b', required=True),
                'out_a': _num_param('--out-a', required=True),
                'in_b': _num_param('--in-b', required=True),
                'window_frames': _num_param('--window-frames', 'integer'),
                'fps': _num_param('--fps'),
                'out': _str_param('--out'),
            },
            'multicam-sync': {
                'inputs': _list_param('--inputs', 'string', required=True),
                'camera_ids': _str_param('--camera-ids'),
                'max_search_sec': _num_param('--max-search-sec'),
                'out': _str_param('--out', required=True),
            },
            'multicam-switch': {
                'sync_json': _str_param('--sync-json', required=True),
                'segments_json': _str_param('--segments-json', required=True),
                'speaker_map': _str_param('--speaker-map', required=True),
                'audio_mode': _str_param('--audio-mode', choices=('afv', 'master_lock')),
                'min_hold': _num_param('--min-hold'),
                'master_audio': _str_param('--master-audio'),
                'width': _num_param('--width', 'integer'),
                'height': _num_param('--height', 'integer'),
                'fps': _num_param('--fps'),
                'name': _str_param('--name'),
                'out': _str_param('--out', required=True),
            },
            'inject-pause': {
                'plan': _str_param('--plan', required=True),
                'out': _str_param('--out', required=True),
                'at': _num_param('--at', required=True),
                'mode': _str_param('--mode', required=True, choices=('section_divider', 'punchline', 'pre_climax', 'micro_breather', 'sfx_masked_stop', 'audio_vacuum')),
                'duration': _num_param('--duration'),
                'track': _str_param('--track'),
                'masking_sfx': _str_param('--masking-sfx'),
            },
            'plan-pace': {
                'plan': _str_param('--plan', required=True),
                'out': _str_param('--out', required=True),
                'preset': _str_param('--preset', required=True, choices=('contrast_3s1l', 'decel_to_slowmo', 'trailer_accel_brake', 'prune_dead_process', 'scene_group_order')),
                'scale_syntax': _str_param('--scale-syntax', choices=('detail_to_reveal', 'establish_to_detail')),
            },
            'try-edit': {
                'plan': _str_param('--plan', required=True, description='Path to existing baseline edit-plan.json (never modified)'),
                'out': _str_param('--out', required=True, description='New output path for candidate edit-plan.json (refuses overwrite)'),
                'brief': _str_param('--brief', required=True, description='Natural-language viewer goal or editorial problem (no recipe flag)'),
                'clip_index': _num_param('--clip-index', 'integer', description='0-based target clip index on main_track (default 0)'),
                'inputs': _str_param('--inputs', description='Optional local JSON path or inline JSON object binding real text, media paths, window, or audio_index/offset_sec'),
            },
            'review-edit': {
                'audit': _str_param('--audit', required=True, description='Path to an existing audit-report.json with openedit.edit_review.v1'),
                'feedback': _str_param('--feedback', required=True, description='Local JSON path or inline JSON object recording verified Agent inspection or explicit user feedback'),
                'export': _str_param('--export', description='Optional exported media path to verify SHA-256 against audit-report.json before recording'),
            },
            'finalize': {
                'audit': _str_param('--audit', required=True, description='Path to an existing audit-report.json with build_verification and creative_review'),
                'export': _str_param('--export', required=True, description='Exported full-resolution media path whose SHA-256 matches audit-report.json'),
                'review': _str_param('--review', required=True, description='Local JSON path or inline JSON object containing 6-role review, visual sample & major cut checks, continuous audiovisual review, and user final acceptance'),
                'out': _str_param('--out', required=True, description='New output path for openedit.delivery_receipt.v1 JSON (refuses overwrite; written only on pass)'),
            },
            'list-fc-recipes': {
                'family': _str_param('--family', choices=('narrative', 'emotion', 'transition', 'rhythm', 'audiovisual', 'information'), description='Optional editorial family filter (6 families x 6 = 36 FC recipes)'),
            },
        },
    },
    'style-profile': {
        'params': {},
        'subcommands': {
            'list': {},
            'show': {
                'profile': _str_param('--profile', required=True, choices=(
                    'anime_mix', 'lyrical_mv', 'vlog', 'explainer_vertical', 'explainer_horizontal',
                    'commercial', 'product_promo', 'corporate_promo', 'short_drama', 'documentary', 'cinema_trailer', 'motion_showreel', 'theatrical_anime',
                )),
            },
            'scaffold': {
                'profile': _str_param('--profile', required=True, choices=(
                    'anime_mix', 'lyrical_mv', 'vlog', 'explainer_vertical', 'explainer_horizontal',
                    'commercial', 'product_promo', 'corporate_promo', 'short_drama', 'documentary', 'cinema_trailer', 'motion_showreel', 'theatrical_anime',
                )),
                'clips': _list_param('--clips', 'string', required=True),
                'out': _str_param('--out', required=True),
                'audio': _str_param('--audio'),
                'clip_duration': _num_param('--clip-duration'),
                'name': _str_param('--name'),
            },
        },
    },
    'bootstrap': {'params': {
        'tier': _str_param('--tier', choices=('core', 'ai', 'full', 'gpu-heavy'), description='Component tier to install or check'),
        'only': _list_param('--only', 'string', description='Optional subset of component IDs'),
        'tools_dir': _str_param('--tools-dir', description='Override OpenEditTools directory'),
        'engine_dir': _str_param('--engine-dir', description='Override OpenEditEngine directory'),
        'hf_endpoint': _str_param('--hf-endpoint', description='Hugging Face download base URL (e.g. https://hf-mirror.com)'),
        'torch_index_url': _str_param('--torch-index-url', description='PyTorch wheel index URL for gpu-heavy tier'),
        'dry_run': _bool_param('--dry-run', 'Detect existing components and print plan without downloading'),
        'force': _bool_param('--force', 'Re-download and overwrite existing files'),
        'keep_archives': _bool_param('--keep-archives', 'Keep downloaded zip archives'),
        'timeout': _num_param('--timeout', 'integer', description='HTTP timeout in seconds'),
    }},
    'extensions': {
        'params': {},
        'subcommands': {
            'list': {
                'plugins_dir': _str_param('--plugins-dir'),
                'tools_dir': _str_param('--tools-dir'),
                'engine_dir': _str_param('--engine-dir'),
                'no_release': _bool_param('--no-release'),
                'live_cloud': _bool_param('--live-cloud'),
            },
            'install': {
                'kind': _str_param('--kind', choices=('workbench', 'tier', 'extension', 'component')),
                'id': _str_param('--id', required=True),
                'plugins_dir': _str_param('--plugins-dir'),
                'tools_dir': _str_param('--tools-dir'),
                'engine_dir': _str_param('--engine-dir'),
                'skip_runtime': _bool_param('--skip-runtime'),
                'skip_pip': _bool_param('--skip-pip'),
                'gpu': _bool_param('--gpu'),
                'hf_mirror': _bool_param('--hf-mirror'),
                'motion_app_dir': _str_param('--motion-app-dir'),
            },
            'update-workbench': {
                'plugins_dir': _str_param('--plugins-dir'),
                'tools_dir': _str_param('--tools-dir'),
                'engine_dir': _str_param('--engine-dir'),
                'ref': _str_param('--ref'),
                'skip_pip': _bool_param('--skip-pip'),
            },
            'uninstall': {
                'id': _str_param('--id', required=True),
                'plugins_dir': _str_param('--plugins-dir'),
            },
            'install-core-plugin': {
                'plugins_dir': _str_param('--plugins-dir'),
                'python': _str_param('--python'),
                'tools_dir': _str_param('--tools-dir'),
                'engine_dir': _str_param('--engine-dir'),
                'skill_source': _str_param('--skill-source'),
                'state_dir': _str_param('--state-dir'),
            },
            'save-settings': {
                'engine_dir': _str_param('--engine-dir'),
                'proxy': _str_param('--proxy'),
                'hf_mirror': _str_param('--hf-mirror', choices=('true', 'false')),
                'compute_mode': _str_param('--compute-mode', choices=('local', 'cloud_thin', 'hybrid')),
                'cloud_profile': _str_param('--cloud-profile', choices=('t4-16g', 'l4-24g', 'a100-80g')),
                'cloud_drive_dir': _str_param('--cloud-drive-dir'),
                'commercial_only': _str_param('--commercial-only', choices=('true', 'false')),
                'models_cache': _str_param('--models-cache', choices=('auto', 'hf_only', 'drive_only', 'refresh')),
                'ego_ai_site': _str_param('--ego-ai-site'),
                'ego_custom_sites': _str_param('--ego-custom-sites'),
            },
            'open-ego': {
                'url': _str_param('--url', required=True),
                'tools_dir': _str_param('--tools-dir'),
                'engine_dir': _str_param('--engine-dir'),
            },
            'purge-local-ai': {
                'tools_dir': _str_param('--tools-dir'),
                'engine_dir': _str_param('--engine-dir'),
                'include_full': _bool_param('--include-full'),
                'no_prune_old_core': _bool_param('--no-prune-old-core'),
                'dry_run': _bool_param('--dry-run'),
            },
            'check-release': {
                'plugins_dir': _str_param('--plugins-dir'),
            },
            'login': {
                'provider': _str_param('--provider', required=True, choices=('colab', 'gflow', 'gflow-cli', 'libtv')),
                'tools_dir': _str_param('--tools-dir'),
                'engine_dir': _str_param('--engine-dir'),
            },
        },
    },
    'media-api': {
        'params': {},
        'subcommands': {
            'providers': {
                'include_models': _bool_param('--include-models'),
            },
            'add': {
                'id': _str_param('--id', required=True),
                'name': _str_param('--name'),
                'kind': _str_param('--kind', choices=('orbis', 'wuwu', 'up8', 'custom')),
                'base_url': _str_param('--base-url', required=True),
                'catalog_url': _str_param('--catalog-url'),
                'protocol': _str_param('--protocol', choices=('auto', 'openai-tasks', 'openai-images', 'wuwu-videos', 'up8-generations')),
                'download_auth': _str_param('--download-auth', choices=('same_origin', 'always', 'never')),
                'api_key': _str_param('--api-key'),
            },
            'model-rate': {
                'provider': _str_param('--provider', required=True),
                'model': _str_param('--model', required=True),
                'mode': _str_param('--mode', choices=('fixed_request', 'per_second')),
                'amount': _num_param('--amount', 'number'),
                'currency': _str_param('--currency'),
                'clear': _bool_param('--clear'),
            },
            'remove': {
                'id': _str_param('--id', required=True),
            },
            'sync-catalog': {
                'provider': _str_param('--provider'),
            },
            'test': {
                'provider': _str_param('--provider', required=True),
            },
            'estimate': {
                'provider': _str_param('--provider', required=True),
                'model': _str_param('--model', required=True),
                'offering_key': _str_param('--offering-key'),
                'duration': _num_param('--duration', 'number'),
                'resolution': _str_param('--resolution'),
                'aspect_ratio': _str_param('--aspect-ratio'),
                'prompt': _str_param('--prompt'),
            },
            'jobs': {'project_id': _str_param('--project-id'), 'engine_dir': _str_param('--engine-dir')},
            'resume': {'job_id': _str_param('--job-id', required=True), 'engine_dir': _str_param('--engine-dir')},
            'generate': {
                'project_id': _str_param('--project-id'),
                'node_id': _str_param('--node-id'),
                'engine_dir': _str_param('--engine-dir'),
                'budget': _num_param('--budget'),
                'force': _bool_param('--force'),
                'provider': _str_param('--provider', required=True),
                'model': _str_param('--model', required=True),
                'offering_key': _str_param('--offering-key'),
                'kind': _str_param('--kind', choices=('image', 'video')),
                'prompt': _str_param('--prompt', required=True),
                'out_dir': _str_param('--out-dir', required=True),
                'duration': _num_param('--duration', 'number'),
                'aspect_ratio': _str_param('--aspect-ratio'),
                'resolution': _str_param('--resolution'),
                'ref_image': _list_param('--ref-image', repeat=True),
                'style_image': _list_param('--style-image', repeat=True),
                'first_frame': _str_param('--first-frame'),
                'last_frame': _str_param('--last-frame'),
                'ref_video': _list_param('--ref-video', repeat=True),
                'ref_audio': _list_param('--ref-audio', repeat=True),
                'idempotency_key': _str_param('--idempotency-key'),
                'dry_run': _bool_param('--dry-run'),
                'auto_cfr': _bool_param('--auto-cfr'),
                'fps': _num_param('--fps', 'integer'),
            },
        },
    },
    'canvas': {
        'params': {},
        'subcommands': {
            'panel': {
                'engine_dir': _str_param('--engine-dir'),
            },
            'projects': {
                'engine_dir': _str_param('--engine-dir'),
            },
            'create-project': {
                'title': _str_param('--title', required=True),
                'id': _str_param('--id'),
                'dir': _str_param('--dir'),
                'genre': _str_param('--genre'),
                'style_profile': _str_param('--style-profile'),
                'engine_dir': _str_param('--engine-dir'),
            },
            'delete-project': {
                'project': _str_param('--project', required=True),
                'purge_files': _bool_param('--purge-files'),
                'engine_dir': _str_param('--engine-dir'),
            },
            'show': {
                'project': _str_param('--project', required=True),
                'engine_dir': _str_param('--engine-dir'),
            },
            'upsert': {
                'expected_revision': _num_param('--expected-revision', 'integer'),
                'project': _str_param('--project', required=True),
                'project_title': _str_param('--project-title'),
                'id': _str_param('--id', required=True),
                'kind': _str_param('--kind', choices=('asset', 'prompt', 'image', 'video')),
                'title': _str_param('--title'),
                'source': _str_param('--source'),
                'prompt': _str_param('--prompt'),
                'model': _str_param('--model'),
                'status': _str_param('--status', choices=('ready', 'generating', 'error')),
                'file': _str_param('--file'),
                'url': _str_param('--url'),
                'connect_from': _list_param('--connect-from', repeat=True),
                'edge_label': _str_param('--edge-label'),
                'duration': _num_param('--duration', 'number'),
                'resolution': _str_param('--resolution'),
                'aspect_ratio': _str_param('--aspect-ratio'),
                'cfr': _bool_param('--cfr'),
                'approved': _bool_param('--approved'),
                'cost': _str_param('--cost'),
                'replaces': _list_param('--replaces', repeat=True, description='Explicit old visual asset node ID(s) replaced by this visual asset node'),
                'engine_dir': _str_param('--engine-dir'),
            },
            'update-node': {
                'project': _str_param('--project', required=True),
                'id': _str_param('--id', required=True),
                'approved': _str_param('--approved', choices=('true', 'false')),
                'locked': _str_param('--locked', choices=('true', 'false')),
                'confirm_assets': _bool_param('--confirm-assets', 'Explicitly re-confirm keeping a video take after upstream visual assets changed'),
                'review_action': _str_param('--review-action', choices=('reshoot', 'post_fix'), description='Explicit review disposition for target take: reshoot (revokes approval) or post_fix'),
                'comment': _str_param('--comment'),
                'time_sec': _num_param('--time-sec', 'number'),
                'expected_revision': _num_param('--expected-revision', 'integer'),
                'active_take': _num_param('--active-take', 'integer'),
                'x': _num_param('--x', 'number'),
                'y': _num_param('--y', 'number'),
                'engine_dir': _str_param('--engine-dir'),
            },
            'resume': {
                'project': _str_param('--project', required=True),
                'job_id': _str_param('--job-id', required=True),
                'engine_dir': _str_param('--engine-dir'),
                'fps': _num_param('--fps', 'integer'),
                'no_auto_cfr': _bool_param('--no-auto-cfr'),
            },
            'generate': {
                'budget': _num_param('--budget'),
                'no_auto_cfr': _bool_param('--no-auto-cfr'),
                'from_shot': _bool_param('--from-shot'),
                'ref_node': _list_param('--ref-node', repeat=True),
                'expected_revision': _num_param('--expected-revision', 'integer'),
                'project': _str_param('--project', required=True),
                'project_title': _str_param('--project-title'),
                'id': _str_param('--id', required=True),
                'provider': _str_param('--provider', required=True),
                'model': _str_param('--model', required=True),
                'offering_key': _str_param('--offering-key'),
                'kind': _str_param('--kind', choices=('image', 'video')),
                'title': _str_param('--title'),
                'prompt': _str_param('--prompt'),
                'duration': _num_param('--duration', 'number'),
                'aspect_ratio': _str_param('--aspect-ratio'),
                'resolution': _str_param('--resolution'),
                'ref_image': _list_param('--ref-image', repeat=True),
                'style_image': _list_param('--style-image', repeat=True),
                'first_frame': _str_param('--first-frame'),
                'last_frame': _str_param('--last-frame'),
                'ref_video': _list_param('--ref-video', repeat=True),
                'ref_audio': _list_param('--ref-audio', repeat=True),
                'connect_from': _list_param('--connect-from', repeat=True),
                'edge_label': _str_param('--edge-label'),
                'idempotency_key': _str_param('--idempotency-key'),
                'dry_run': _bool_param('--dry-run'),
                'force': _bool_param('--force', 'Override prompt_guard hard blockers before paid generation'),
                'auto_cfr': _bool_param('--auto-cfr'),
                'fps': _num_param('--fps', 'integer'),
                'engine_dir': _str_param('--engine-dir'),
            },
            'extract-frame': {
                'project': _str_param('--project', required=True),
                'from_node': _str_param('--from-node', required=True),
                'id': _str_param('--id', required=True),
                'at_sec': _num_param('--at-sec', 'number'),
                'tail_offset': _num_param('--tail-offset', 'number'),
                'title': _str_param('--title'),
                'engine_dir': _str_param('--engine-dir'),
            },
            'extract-voice': {
                'project': _str_param('--project', required=True),
                'from_node': _str_param('--from-node', required=True),
                'id': _str_param('--id', required=True),
                'start': _num_param('--start', 'number'),
                'duration': _num_param('--duration', 'number'),
                'title': _str_param('--title'),
                'engine_dir': _str_param('--engine-dir'),
            },
            'export-plan': {
                'project': _str_param('--project', required=True),
                'out': _str_param('--out', required=True),
                'episode': _str_param('--episode'),
                'expected_revision': _num_param('--expected-revision', 'integer'),
                'engine_dir': _str_param('--engine-dir'),
            },
            'import-shots': {
                'project': _str_param('--project', required=True),
                'shots': _str_param('--shots', required=True),
                'episode': _str_param('--episode'),
                'expected_revision': _num_param('--expected-revision', 'integer'),
                'engine_dir': _str_param('--engine-dir'),
            },
            'produce': {
                'incremental': _bool_param('--incremental'),
                'previous': _str_param('--previous'),
                'project': _str_param('--project', required=True),
                'out': _str_param('--out', required=True),
                'episode': _str_param('--episode'),
                'expected_revision': _num_param('--expected-revision', 'integer'),
                'draft': _bool_param('--draft'),
                'engine_dir': _str_param('--engine-dir'),
            },
            'progress': {
                'project': _str_param('--project', required=True),
                'episode': _str_param('--episode'),
                'since': _num_param('--since', 'integer'),
                'impact_asset': _list_param('--impact-asset', repeat=True, description='Read-only impact query: list all shots affected by changing this visual asset ID'),
                'engine_dir': _str_param('--engine-dir'),
            },
            'history': {
                'project': _str_param('--project', required=True),
                'engine_dir': _str_param('--engine-dir'),
            },
            'restore': {
                'project': _str_param('--project', required=True),
                'revision': _num_param('--revision', 'integer', required=True),
                'expected_revision': _num_param('--expected-revision', 'integer', required=True),
                'engine_dir': _str_param('--engine-dir'),
            },
        },
    },
    'cloud': {
        'params': {},
        'subcommands': {
            'status': {
                'live': _bool_param('--live'),
                'engine_dir': _str_param('--engine-dir'),
                'tools_dir': _str_param('--tools-dir'),
                'drive_dir': _str_param('--drive-dir'),
            },
            'init-manifest': {
                'drive_dir': _str_param('--drive-dir'),
                'engine_dir': _str_param('--engine-dir'),
                'tools_dir': _str_param('--tools-dir'),
                'smoke_report': _str_param('--smoke-report'),
                'verify_sha256': _bool_param('--verify-sha256'),
                'live': _bool_param('--live'),
            },
            'bootstrap': {
                'drive_dir': _str_param('--drive-dir'),
                'engine_dir': _str_param('--engine-dir'),
                'tools_dir': _str_param('--tools-dir'),
                'skip_linux_tools': _bool_param('--skip-linux-tools'),
                'enable_thin_mode': _bool_param('--enable-thin-mode'),
                'live': _bool_param('--live'),
            },
            'sync-linux-tools': {
                'drive_dir': _str_param('--drive-dir'),
                'engine_dir': _str_param('--engine-dir'),
                'tools_dir': _str_param('--tools-dir'),
                'apps': _list_param('--apps', 'string'),
                'timeout': _num_param('--timeout', 'integer'),
            },
            'cache-clean': {
                'keys': _str_param('--keys'),
                'all': _bool_param('--all'),
                'drive_dir': _str_param('--drive-dir'),
                'engine_dir': _str_param('--engine-dir'),
                'tools_dir': _str_param('--tools-dir'),
            },
            'start': {
                'profile': _str_param('--profile', choices=('t4-16g', 'l4-24g', 'a100-80g')),
                'session': _str_param('--session'),
                'dry_run': _bool_param('--dry-run'),
                'engine_dir': _str_param('--engine-dir'),
                'tools_dir': _str_param('--tools-dir'),
            },
            'stop': {
                'session': _str_param('--session'),
                'engine_dir': _str_param('--engine-dir'),
                'tools_dir': _str_param('--tools-dir'),
            },
            'stop-all': {
                'engine_dir': _str_param('--engine-dir'),
                'tools_dir': _str_param('--tools-dir'),
            },
            'profiles': {},
            'run': {
                'task': _str_param('--task', required=True, choices=('matting-hr', 'sam2', 'music-gen-xl', 'transcribe', 'separate', 'depth', 'shot-search', 'render-build', 'vace', 'sr-upscale', 'trellis-3d', 'blender-render', 'rife-vfi', 'vlm-review', 'blooper-qc')),
                'input': _str_param('--input'),
                'out': _str_param('--out'),
                'profile': _str_param('--profile', choices=('t4-16g', 'l4-24g', 'a100-80g')),
                'models_cache': _str_param('--models-cache', choices=('auto', 'hf_only', 'drive_only', 'refresh')),
                'params': _str_param('--params'),
                'allow_non_commercial': _bool_param('--allow-non-commercial'),
                'timeout': _num_param('--timeout', 'integer'),
                'session': _str_param('--session'),
                'keep_session': _bool_param('--keep-session'),
                'ephemeral': _bool_param('--ephemeral'),
                'dry_run': _bool_param('--dry-run'),
                'engine_dir': _str_param('--engine-dir'),
                'tools_dir': _str_param('--tools-dir'),
            },
            'batch': {
                'spec': _str_param('--spec', required=True),
                'out': _str_param('--out'),
                'profile': _str_param('--profile', choices=('t4-16g', 'l4-24g', 'a100-80g')),
                'models_cache': _str_param('--models-cache', choices=('auto', 'hf_only', 'drive_only', 'refresh')),
                'allow_non_commercial': _bool_param('--allow-non-commercial'),
                'timeout': _num_param('--timeout', 'integer'),
                'session': _str_param('--session'),
                'keep_session': _bool_param('--keep-session'),
                'ephemeral': _bool_param('--ephemeral'),
                'dry_run': _bool_param('--dry-run'),
                'engine_dir': _str_param('--engine-dir'),
                'tools_dir': _str_param('--tools-dir'),
            },
        },
    },
    'retouch-bridge': {
        'params': {},
        'subcommands': {
            'status': {
                'plugins_dir': _str_param('--plugins-dir'),
            },
            'extract-frame': {
                'video': _str_param('--video', required=True),
                'time': _num_param('--time', required=True),
                'out_dir': _str_param('--out-dir', required=True),
                'intent': _str_param('--intent', choices=('cover_poster', 'i2v_keyframe', 'video_frame_retouch')),
                'notes': _str_param('--notes'),
            },
            'import-handoff': {
                'manifest': _str_param('--manifest', required=True),
                'out_dir': _str_param('--out-dir', required=True),
                'import_as': _str_param('--import-as', choices=('composition', 'compositionLayerSizes', 'footage')),
                'render_overlay': _bool_param('--render-overlay'),
                'duration': _num_param('--duration'),
                'fps': _num_param('--fps'),
            },
        },
    },
    'checks': {'params': {
        'only': _list_param('--only', 'string'),
        'keep': _str_param('--keep'),
        'timeout': _num_param('--timeout', 'integer'),
        'demucs_model': _str_param('--demucs-model'),
        'whisper_model': _str_param('--whisper-model'),
        'vad_model': _str_param('--vad-model'),
        'matting_model': _str_param('--matting-model'),
        'face_model': _str_param('--face-model'),
        'no_auto_models': _bool_param('--no-auto-models'),
    }},
}


def _export_param_dict(params):
    out = {}
    for name, spec in params.items():
        copied = dict(spec)
        if 'choices' in copied:
            copied['choices'] = list(copied['choices'])
        out[name] = copied
    return out


def _export_schema(schema):
    exported = {}
    if 'params' in schema:
        exported['params'] = _export_param_dict(schema['params'])
    if 'subcommands' in schema:
        exported['subcommands'] = {sub: _export_param_dict(sub_params)
                                   for sub, sub_params in schema['subcommands'].items()}
    return exported


def operation_schemas(operation=None):
    """Return structured parameter metadata for validated operations."""
    if operation is None:
        return {name: _export_schema(schema) for name, schema in OPERATION_SCHEMAS.items()}
    if not isinstance(operation, str) or operation not in operations():
        raise ValueError(f'Unknown operation: {operation}')
    schema = OPERATION_SCHEMAS.get(operation)
    return _export_schema(schema) if schema is not None else None


def _format_scalar(name, value, spec):
    kind = spec['type']
    if kind == 'json_array_or_string' and isinstance(value, list):
        text = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    elif kind in ('string', 'json_array_or_string'):
        if not isinstance(value, str) or '\0' in value:
            raise ValueError(f'Parameter {name} must be a string without NUL')
        text = value
    elif kind == 'integer':
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(f'Parameter {name} must be an integer')
        text = str(value)
    elif kind == 'number':
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
            raise ValueError(f'Parameter {name} must be a finite number')
        text = str(value)
    else:
        raise ValueError(f'Unsupported scalar parameter type: {kind}')
    if 'choices' in spec and value not in spec['choices']:
        raise ValueError(f'Parameter {name} must be one of {list(spec["choices"])}')
    return text


def _compile_param_specs(values, specs):
    unknown = sorted(set(values) - set(specs))
    if unknown:
        raise ValueError(f'Unknown parameters: {", ".join(unknown)}')
    positionals, flagged = [], []
    for name, spec in specs.items():
        present = name in values and values[name] is not None
        if not present:
            if spec.get('required'):
                raise ValueError(f'Missing required parameter: {name}')
            continue
        val = values[name]
        kind = spec['type']
        if spec.get('positional'):
            positionals.append(_format_scalar(name, val, spec))
        elif kind == 'boolean':
            if not isinstance(val, bool):
                raise ValueError(f'Parameter {name} must be a boolean')
            if val:
                flagged.append(spec['flag'])
        elif kind.endswith('_list'):
            item_kind = kind[:-5]
            if not isinstance(val, list) or not val:
                raise ValueError(f'Parameter {name} must be a non-empty list')
            if 'length' in spec and len(val) != spec['length']:
                raise ValueError(f'Parameter {name} must contain exactly {spec["length"]} items')
            item_spec = {'type': item_kind}
            if 'choices' in spec:
                item_spec['choices'] = spec['choices']
            if spec.get('repeat'):
                for item in val:
                    text = _format_scalar(name, item, item_spec)
                    if text.startswith('-'):
                        flagged.append(f"{spec['flag']}={text}")
                    else:
                        flagged.extend([spec['flag'], text])
            else:
                flagged.append(spec['flag'])
                flagged.extend(_format_scalar(name, item, item_spec) for item in val)
        else:
            text = _format_scalar(name, val, spec)
            if text.startswith('-'):
                flagged.append(f"{spec['flag']}={text}")
            else:
                flagged.extend([spec['flag'], text])
    return [*positionals, *flagged]


def arguments_from_params(operation, params):
    """Compile validated structured params into safe CLI argument tokens."""
    if not isinstance(operation, str) or operation not in operations():
        raise ValueError(f'Unknown operation: {operation}')
    if operation not in OPERATION_SCHEMAS:
        raise ValueError(f'No structured parameter schema for operation: {operation}; pass CLI arguments')
    if not isinstance(params, dict):
        raise ValueError('params must be an object')
    schema = OPERATION_SCHEMAS[operation]
    if 'subcommands' in schema:
        subcommand = params.get('subcommand')
        if not isinstance(subcommand, str) or subcommand not in schema['subcommands']:
            raise ValueError(f'Parameter subcommand must be one of {list(schema["subcommands"])}')
        top_specs = schema.get('params', {})
        sub_specs = schema['subcommands'][subcommand]
        allowed = {'subcommand', *top_specs, *sub_specs}
        unknown = sorted(set(params) - allowed)
        if unknown:
            raise ValueError(f'Unknown parameters for {operation} {subcommand}: {", ".join(unknown)}')
        top_values = {k: params[k] for k in top_specs if k in params}
        sub_values = {k: params[k] for k in sub_specs if k in params}
        tokens = _compile_param_specs(top_values, top_specs)
        tokens.append(subcommand)
        tokens.extend(_compile_param_specs(sub_values, sub_specs))
        return tokens
    return _compile_param_specs(params, schema.get('params', {}))


def paths():
    return {
        'python': console_python(),
        'runtime': str(RUNTIME),
        'guides': {name: str(RUNTIME / relative) for name, relative in _GUIDES.items()},
    }


def backends(detect=True):
    """Return open-source software backend catalog and optional read-only local installation detection."""
    from . import software_backends, software_detection
    availability = software_detection.detect_backends() if detect else None
    return {
        'roles': software_backends.roles(),
        'backends': software_backends.catalog(availability),
        'detected': bool(detect),
        'read_only': True,
        'scope': 'open-source runtime discovery (FilmCraft, EffectCraft, FFmpeg); no proprietary hosts',
    }


def read_guide(name):
    if not isinstance(name, str) or name not in _GUIDES:
        raise ValueError(f'Unknown guide: {name}; choose from {", ".join(_GUIDES)}')
    return (RUNTIME / _GUIDES[name]).read_text(encoding='utf-8-sig')


_KNOWLEDGE_SYNONYMS = (
    (('剧情', '故事', '叙事', '因果', '人物动机'), ('剧情', '故事', '叙事', '人物', '目标', '障碍', '因果')),
    (('追逐', '跑酷', '踩踏', '蹬跳', '格挡', '闪避', '蓄力', '受力', '反作用力', '动力链', '打击感', '动作设计', '软绵绵'),
     ('动作', '追逐', '蓄力', '受力', '重心', '预备动作', '跟随', '动力链', '打击感', '失衡')),
    (('平淡', '太平', '节奏', '拖沓', '卡点', '拍点'), ('节奏', '反差', '重音', '动作', '停留', '拍点')),
    (('转场', '接管', '换场', '镜头连接', '画面切换'), ('连接', '转场', '接管', '遮挡', '锚点', '画面')),
    (('小窗', '分屏', '画中画', '蒙版'), ('分层', '分屏', '窗口', '蒙版', '主体', '接管')),
    (('全画幅', '全幅接管', '接管全屏'), ('接管', '新场景', '小窗', '源时钟', '全幅')),
    (('对白', '台词', '人声', '声音', '说话'), ('对白', '人声', '声音', '原声', '分离', '语音')),
    (('音画', '声画', '不同步', '对不上', '口型'), ('声画', '音画', '同步', '源时间', '对白', '口型')),
    (('j-cut', 'l-cut', 'j剪', 'l剪', '声桥', '声音先入'), ('声桥', '声音', '先入', '延续', '画面', '边界')),
    (('音乐', '配乐', '背景乐', 'bgm'), ('音乐', '配乐', 'bgm', '乐句', '重音', '声音')),
    (('字幕', '文字', '排版', '标题'), ('字幕', '文字', '排版', '阅读', '标题', '字体')),
    (('动效', '特效', '透明', 'overlay', 'effectcraft'), ('动效', '特效', '透明', 'prores', 'effectcraft')),
    (('配方', 'recipe', '标题卡', '下三分之一', '闪白', '遮幅', '进度条', 'chapter_opener', 'pip_card', 'split_screen_frame', 'wipe_transition', 'frosted_glass_tag', 'portal_mirror_composite', 'ghost_clone_echo', 'match_cut_mask_wipe', '穿镜', '残影分身', '遮挡转场', '抽卡'),
     ('配方', 'recipe', '标题卡', '下三分之一', 'effectcraft', 'overlays', 'chapter_opener', 'pip_card', 'split_screen_frame', 'wipe_transition', 'frosted_glass_tag', 'portal_mirror_composite', 'ghost_clone_echo', 'match_cut_mask_wipe', '手搓')),
    (('绿幕', '抠像', '色键', 'ultra_key', 'color_key'), ('绿幕', '抠像', '色键', 'ultra_key', 'color_key')),
    (('人像抠像', '非绿幕', '背景分离', 'matting', 'matanyone2', 'rvm', 'birefnet', 'rmbg'), ('matting', 'matanyone2', 'prores', 'alpha', 'rvm', 'birefnet', '背景分离')),
    (('气口', '粗剪', '静音剪辑', 'silero', 'auto-cut', 'autocut', 'vad'), ('auto-cut', '静音', 'silero', 'vad', 'edit-plan')),
    (('一键粗剪', 'rough-cut', '口播粗剪', '快速草稿', 'draft'), ('rough-cut', 'auto-cut', 'draft', 'edit-plan')),
    (('竖屏重构图', '横转竖', 'auto-reframe', 'yunet', '跟拍'), ('auto-reframe', '9:16', 'yunet', 'cover')),
    (('响度母带', 'loudnorm', 'ebu r128', 'lufs', 'audio-master', '混响', 'afir', 'sidechain', '卷积'), ('audio-master', 'loudnorm', 'lufs', 'afir', 'sidechain', '混响')),
    (('音乐结构', 'beat this', 'allin1', 'drop点', '乐段', 'downbeat', 'music-structure'), ('music-structure', 'beat-this', 'allin1', 'downbeat', 'chorus', 'bpm')),
    (('无参考', '没有参考', '自审', '自查', 'music-fit', '卡没卡拍', '结尾泄气', '高潮对不上'), ('music-fit', '自审', '卡拍', '乐段', '爆点', '结尾')),
    (('音效检索', 'sfx-search', 'clap', 'freesound', '拟音库'), ('sfx-search', 'clap', 'freesound', '本地音效')),
    (('补帧', '升格', '慢动作', 'rife', 'interpolate', 'deband'), ('interpolate', 'rife', 'vulkan', 'deband', 'slow_factor')),
    (('景深', '深度', '视差', 'depth', 'video depth anything', 'bokeh', 'parallax'), ('depth', 'depth_map', 'parallax', 'bokeh', 'effectcraft')),
    (('搜镜', '找画面', 'siglip', 'shot-search', '语义检索'), ('shot-search', 'siglip2', 'pyscenedetect', '镜头')),
    (('shader', 'glsl', 'isf', 'moderngl', 'gl-transitions', 'halation', 'shader-fx', 'light_wrap', 'layer_motion_blur', '边缘包裹', '方向模糊', '亮度蒙版', '不规则转场', '抒情', 'luma_highlight', 'luma_shadow', 'organic_diagonal_wipe', 'crystal_prism_dissolve', 'anamorphic_whip', 'god_rays', 'glass_refraction', '丁达尔光束', '体积光', '长虹玻璃', '玻璃折射', '宽银幕甩镜', 'white_mist', 'black_pro_mist', 'minidv_ccd', 'film_print_grade', '白柔', '黑柔', '柔光镜', '扩散滤镜'),
     ('shader-fx', 'gl-transitions', 'isf', 'moderngl', 'halation', 'light_wrap', 'layer_motion_blur', 'luma_highlight', 'luma_shadow', 'organic_diagonal_wipe', 'crystal_prism_dissolve', 'anamorphic_whip', 'god_rays', 'glass_refraction', 'white_mist', 'black_pro_mist', 'minidv_ccd', 'film_print_grade', 'japanese_eterna_air')),
    (('mesh-avatar', 'mesh_avatar', 'live2d', '立绘动起来', '眨眼', '发丝', '头发飘动', '呼吸', '骨骼', '网格立绘', '虚拟形象', '角色绑定', 'mavatar'),
     ('mesh-avatar', 'live2d', 'mavatar', '眨眼', '发丝', '头发', '弹簧', '呼吸', 'mesh', 'rig')),
    (('opencolorio', 'agx', 'aces', 'neuflow', 'lut', 'eterna', '2383', 'fuji_eterna_air', 'kodak_2383_d65', '日系空气感', '胶片调色'),
     ('motion-analyze', 'agx', 'aces', 'opencolorio', 'neuflow', 'cube', 'lut', 'fuji_eterna_air', 'kodak_2383_d65', 'eterna', 'japanese_eterna_air')),
    (('光影', '今村圭佑', '迪金斯', '狄金斯', 'white mist', 'black pro-mist', 'glimmerglass', '白柔镜', '黑柔镜', '光学滤镜', '胶片仿真', '日系逆光', '空气感', 'negative fill', '负补光', '有限色谱', '水墨电影', '哥谭滤镜', '不烤胶片颗粒', 'oriental_ink_gotham', 'red_helium_oriental_ink'),
     ('光影', '滤镜', '白柔', '黑柔', 'eterna', '2383', 'white_mist', 'black_pro_mist', 'japanese_backlight_air', 'deakins_motivated_single', 'cinematography', 'lut', '有限色谱', '水墨', 'oriental_ink_gotham', 'oriental_ink_cinema', 'chinese_ink_limited_palette', 'red_helium_oriental_ink', '胶片颗粒')),
    (('角色多视图', '三视图', '空景', '环境资产', 'env_', 'asset_modular', 'keyframe_anchored', '双表冲突', '三脚架入画', '棚拍平光', 'back_to_front_reveal', '30s长段多切'),
     ('asset_modular', 'keyframe_anchored', '空景', '环境', '三视图', '多视图', '关键帧', 'R2V', 'I2V', '三脚架', '棚拍', '参考资产', '长段多切', 'Seedance')),
    (('静音哑剧测试', '过度文艺', '哑剧测试', '太文艺', '冷暖对撞', 'audit_narrative', '道具单调性', '自拍视角穿帮', '叙事自查', '声画因果'),
     ('静音哑剧', '哑剧', '过度文艺', '冷暖', 'audit-narrative', '钩子', '硬事件', '剧作', '叙事自查', '声画协同', '道具单调性')),
    (('全网爆款', 'viral_gate', 'viral_pacing', 'viral_discipline', '黑场开场', '节奏方差', '去ai光滑', '无背景音乐', '爆款门禁', '留存率'),
     ('全网爆款', '爆款', 'viral-gate', 'viral-pacing', 'viral-discipline', '黑场', 'CV', '节奏离散', '去AI光滑', '无BGM', '无字幕', '42部', '22份画布')),
    (('libtv', '创作精选', '画布工作流', '九宫格', '宫格拆帧', '音色锚定', '干声回灌', '草稿转正', '重抽改词', '断链引用', '辅助板泄漏', 'canvas blueprint', 'blueprints', 'mixed2video', 'kling-v4-5', 'seedream-5-5'),
     ('libtv', '创作精选', '画布', 'blueprints', '九宫格', '宫格', '音色锚定', '干声', '草稿转正', '重抽', '断链', 'bgm冲突', 'mixed2video', 'kling-v4-5', 'seedream-5-5', '340份', '6011部', 'libtv-canvas-workflows')),
    (('三脑门禁', 'triad-gate', 'triad_gate', '纸面粗剪', '编剧导演剪辑', 'handles_sec', 'cut_motivation', '30度跳切'),
     ('三脑', 'triad-gate', 'triad_gate', '纸面粗剪', 'paper_edit', '编剧', '导演', '剪辑', 'handles_sec', 'cut_motivation', '30度跳切', 'emotion_level', 'beat_change', 'screenwriting-craft')),
    (('剧场版双极', 'theatrical_anime', '空之境界', '雾山五行', 'knk_motivated_noir', 'wushan_hitstop_impact', 'impact_flash_invert', '顿帧', 'hitstop', '真空静音', 'impact-dip', 'sub-hit', '次低音重锤'),
     ('theatrical_anime', '空之境界', '雾山五行', 'knk_motivated_noir', 'wushan_hitstop_impact', 'impact_flash_invert', 'hitstop', '顿帧', '真空静音', 'impact-dip', 'sub-hit', 'anime-mix', 'cinematography-lighting-filters')),
    (('默认生效', '必经路口', '开工行动卡', 'action_card', '新知识接线', '防学了不用'),
     ('默认生效', '必经路口', '开工行动卡', 'action_card', 'maintenance', 'lint_generation_blockers', 'style_profile', 'quick', 'force')),
    (('穿帮审查', 'blooper-qc', 'vlm-review', '1s12帧', '1s/12帧', 'review_sheets', '云端审片', '云端审查', 'flagged_review_sheets'),
     ('blooper-qc', 'vlm-review', 'review_sheets', '1s/12帧', '12fps', 'cloud batch', 'flagged_review_sheets', '审片')),
    (('蒙版', 'mask', '嵌套', 'composites'), ('蒙版', 'mask', '嵌套', 'composites')),
    (('调色', 'lumetri', '曲线', '色轮', 'hsl'), ('调色', 'lumetri', 'hsl', '曲线', '色轮')),
    (('混合模式', 'blend', '滤色', '正片叠底', '叠加'), ('混合模式', 'blend', '滤色', '正片叠底')),
    (('变速', '倒放', 'speed'), ('变速', '倒放', 'speed')),
    (('跟踪', '追踪', 'roi', 'tracking'), ('跟踪', '轨迹', 'roi', 'tracking')),
    (('降噪', '响度', '闪避', 'ducking', 'denoise'), ('降噪', '响度', '闪避', 'ducking', 'denoise')),
    (('重点词', '逐词高亮', 'karaoke', 'highlights'), ('重点词', 'highlights', '逐词', 'karaoke')),
    (('互操作', 'otio', 'fcpxml', 'aaf', 'filmcraft'), ('otio', 'fcpxml', 'aaf', 'filmcraft')),
    (('预览', '审片', '导出', '验收'), ('预览', '审片', '导出', '验证', 'decode')),
    (('动漫排版', '人物重影', '双层立体字', '错峰入场', '立体字'), ('动漫人物', '透明前景', '重影', '双层偏移', '错峰', '排版', 'matting')),
    (('超燃卡点', '四角小窗', '穿屏', '照片墙', '轮播'), ('超燃卡点', '四角', '窄条', '闪白', '穿屏', '照片墙', '轮播', 'beat_flash')),
    (('关键帧曲线', '缓动', '贝塞尔', '挤压拉伸', '弹跳', 'bezier'), ('关键帧曲线', '斜率', '挤压', '拉伸', '弹跳', 'easeout', 'bezier')),
    (('字中视频', '局部调色', '三色轮', '四角透视', '3d运镜'), ('字中', 'local_circle', 'wheels', 'composites', '透视', '3d')),
    (('分流', '决策层', '共同决策', '方向建议', '短段对照', '同款参考', '主动创造转场'),
     ('分流', '决策层', '剧情', '剪辑', '同款', '短段', '对照', '转场')),
    (('轨道复用', 'layout-tracks', '安全轨道复用', '整理轨道'),
     ('layout-tracks', '轨道复用', 'layer_order', '复用叠层')),
    (('gflow', 'google flow', 'veo', 'omni', 'nano banana', 'ai补镜头', 'ai生成素材', '首尾帧桥接', '抽帧桥接'),
     ('gflow', 'google flow', 'veo', 'omni', 'nano', 'b-roll', 'bridge', 'ai补镜头', '首尾帧', 'provenance')),
    (('colab', 'colab-sr', '超分', '清晰度提升', '画质增强', 'realesrgan', 'seedvr2', '模糊素材修复'),
     ('colab', 'colab-sr', '超分', '画质', '清晰度', 'realesrgan', 'seedvr2', 't4', 'l4', 'a100', 'provenance')),
    (('colab-3d', 'colab_3d', 'hunyuan3d', '图生3d', '3d外壳', 'blender', 'hdri', '棚拍光追', '3d拆解', '3d渲染', 'poly haven', 'glb'),
     ('colab-3d', 'hunyuan3d', 'blender', 'hdri', 'studio_small_09', 'glb', 'cycles', '3d渲染', '棚拍', 'provenance')),
    (('blender-skills', 'blender-3d', '本机blender', '本机3d', 'render-glb', '3d透明叠层', 'blender渲染', 'blender脚本'),
     ('blender', 'blender-skills', 'render-glb', 'eevee', 'cycles', 'prores', 'glb', 'blender-3d')),
    (('视频制作', '全链路制片', '从零做视频', '原创制片', '产品片制片', 'production'),
     ('production', '视频制作', '全链路', 'gflow', 'colab-3d', 'stock', 'matting', 'rife', 'velocity_cut', 'hyperframes')),
    (('企业宣传片', '公司宣传片', '品牌形象片', '宣传片制作', '宣传片全流程', '宣传片脚本'),
     ('企业宣传片', '宣传片', '形象片', '分镜', '旁白', 'b-roll', 'corporate-promo')),
    (('产品宣传片', '产品广告', '产品发布片', '苹果风', '苹果广告', '3c广告', '硬件广告', 'tvc', '声音设计', '匹配剪辑', 'product-promo'),
     ('产品宣传片', '产品广告', '硬件', '3c', 'tvc', 'match', 'foley', '拟音', '节奏', 'product-promo')),
    (('短剧', '竖屏短剧', '微短剧', '短剧全流程', '短剧剪辑', '爽剧', 'ai短剧', '漫剧', '正反打', '付费卡点', 'short-drama'),
     ('短剧', '竖屏短剧', '微短剧', '爽剧', 'ai短剧', '漫剧', '正反打', '付费卡点', '安全区', 'short-drama')),
    (('ai提示词', '视频提示词', 'seedance', 'veo3', 'sora2', 'kling', 'wan2.2', 'runway', '防穿帮', '多手', '悬空', '遮挡穿帮', '夹帧', '成片吸引力', '物理三问', '救片', 'mmaudio', 'ace-step', 'vbench', 'vimax', 'ai-video-prompting'),
     ('提示词', 'seedance', 'veo', 'sora', 'kling', 'wan', 'runway', '防穿帮', '穿帮', '多手', '悬空', '遮挡', '夹帧', '吸引力', '声场', '拟音', 'mmaudio', 'ace-step', 'vbench', 'vimax', '救片', '审片', 'ai-video-prompting-and-appeal')),
    (('manim', '数学动画', '公式推导', '算法动画', '几何科普', '3b1b', 'manim-animation'),
     ('manim', '数学', '公式', '算法', '几何', 'prores', 'manim-animation')),
    (('magic ui', 'magic_bento_beam', 'animated beam', 'border beam', 'bento', 'spotlight_reveal', '聚光灯', 'candlestick_chart', 'k线', '蜡烛图', 'editorial_collage_card', '报纸拼贴', '半调拼贴', 'collage', 'collage-broll', '三闸门', '发布片编排', 'hyperframes-launches', 'launch-choreography'),
     ('magic', 'bento', 'beam', 'spotlight', 'candlestick', 'k线', 'collage', '拼贴', '三闸门', 'hyperframes', '发布片', '编排', 'launch-choreography', 'collage-broll')),
    (('证据型b-roll', '网页证据', '口播精剪', '两两对比', 'pairwise', '先样片后全片', 'seecut'),
     ('口播', '证据', '截图', '样片', '对比', 'pairwise', 'practice-compare', 'explainer', 'creative-review')),
    (('复盘', '三层消化', '案例库', '标杆拉片', 'streaming_aac', 'caption_qc', '去句号', 'strip_trailing_periods'),
     ('复盘', '三层消化', '案例', '标杆', 'streaming_aac', 'caption_qc', '句号', 'maintenance', 'cases')),
    (('sam2', 'sam2-segmentation', '任意物体抠像', '物体追踪', '点选蒙版', 'mask追踪'),
     ('sam2', '物体', '蒙版', '追踪', 'prores', 'tracking', 'sam2-segmentation')),
    (('music-gen', 'ace-step', 'acestep', '原创配乐', '生成配乐', 'bgm生成'),
     ('music-gen', 'ace-step', '配乐', '生成', 'bgm', 'mit', 'provenance')),
    (('deepfilternet', 'deep-filter', '神经降噪', '人声降噪', '去底噪'),
     ('deepfilternet', '神经降噪', '降噪', 'denoise', 'offline-denoise')),
    (('whisperx', '强制对齐', '说话人分离', 'diarize', '多人访谈字幕'),
     ('whisperx', '对齐', '说话人', 'diarize', 'transcribe', 'transcription')),
    (('剧本', '编剧', '剧作', '三幕', '潜台词', '对白', '遮名测试', '互换测试', '行动测试', '人物弧', 'misbelief', '可失败门', '商业事实', '纪录片硬门', '故事解剖', '四角对抗', '故事圈', 'story circle', '起承转合', 'kishotenketsu', '救猫咪', '桌下炸弹', '三拍法则', 'straight man', '双栏脚本', 'av script', 'paper edit', 'fountain', 'pas', 'bab', 'video essay', 'screenwriting-craft'),
     ('剧本', '编剧', '剧作', '对白', '潜台词', '人物', '场景', '冲突', '商业事实', '非虚构', '故事圈', '起承转合', 'av', 'script', 'screenwriting-craft')),
    (('类型片', '悬疑', '惊悚', '动作片', '爱情片', '喜剧', '恐怖片', '犯罪片', '类型承诺', '导演风格', '王家卫', '诺兰', '黑泽明', '芬奇', '库布里克', '维伦纽瓦', '奉俊昊', '科幻', '奇幻', '冰山法则', '武侠', '成龙动作', '埃德加赖特', '桌面广告', '探针镜头', 'probe lens', '高速升格', '双倍速对口型', 'mv分镜', 'genre-playbooks'),
     ('类型', '悬疑', '动作', '爱情', '喜剧', '恐怖', '犯罪', '科幻', '武侠', '探针', '升格', '承诺', '导演', '视觉风格', 'genre-playbooks')),
    (('分镜', '故事板', '场面调度', 'blocking', '180度轴线', '越轴', '姿态继承', '运镜时相', '运动能量', '动作预演', 'action previs', '触发词', '竖屏构图', '2d动画', '绘制媒介', '赛璐璐', '停格', 'impact frame', 'smear', '视觉故事', '对比亲和', '三角形机位', '30度原则', 'short-siding', 'bbc五镜头', '5-shot', '匹配切', 'match cut', '焦段心理', 'ekonte', '一拍二', '迪士尼十二法则', 'staging', 'anticipation', 'storyboard-blocking-camera'),
     ('分镜', '调度', '轴线', 'blocking', '姿态', '运镜', '时相', '预演', '竖屏', '绘制', '版面', '2d_anime', '视觉', '机位', '匹配切', 'ekonte', 'storyboard-blocking-camera')),
    (('提示词编译', 'source carries state', '增量delta', 'clip防火墙', '负面词散布', '海螺', 'minimax', 'h3', 'gpt image', 'midjourney', 'seedream', '生图母版', '审美判据', '视觉重心', '字数预算', 'flux', '无负向词', 'oref', 'sref', '伦勃朗光', 'rembrandt', '明暗对照', 'chiaroscuro', 'practical light', 'cinestill', 'vision3', 'portra', 'prompt-compilation-craft'),
     ('提示词', '编译', 'delta', 'minimax', 'h3', 'veo', 'sora', 'kling', 'wan', 'runway', 'flux', 'gpt-image', 'midjourney', 'oref', 'sref', '生图', '母版', '布光', '胶片', '审美', '判据', 'prompt-compilation-craft')),
    (('midjourney', 'mj', 'niji', 'niji 6', 'niji 7', 'niji 8', 'midjourney.com', 'ego-browser', '艺术总监', '灵魂初脸', '定调图', 'look frame', '--raw', '--sref', '--oref'),
     ('midjourney', 'mj', 'niji', 'ego-browser', 'midjourney.com', 'sref', 'oref', 'raw', '艺术总监', '审美母图', 'look', 'reference/midjourney')),
    (('prompt-craft', '运镜提示词', '电影运镜', '分镜编译', '镜头语言编译', 'dolly_in', 'rack_focus', 'prompt_guard', '媒介防泄漏', '多轨冲突运镜',
      'director-prompt-architecture', 'prompt_blueprints', '空间坐标系', '空间基准', '道具账本', '口型锁', 'speaker lock', '参考图权限', 'reference authority',
      '俯视图', '多角度分镜', '破站桩', '微距补镜', '局部重拍', '立意反差', '反轮流摆姿势', '微表演',
      '提示词优化', 'prompt-optimization', '反馈修订', '反向验证', '语义约束', '案例库', 'scmapr', 'rapo',
      '真实作品检索', '相似案例', 'corpus-build', 'corpus-search', 'corpus-status', '导演转译', '资产适用性', '知识完整性', 'ab对照', 'compare'),
     ('prompt-craft', '运镜', '提示词', '编译', 'dolly_in', 'rack_focus', 'lint', 'optimize', 'prompt_guard', '2d_anime', '3d_animation',
      'director-prompt-architecture', 'prompt-optimization', '空间基准', '道具账本', 'speaker lock', '多角度分镜', '微距补镜', '立意反差', '反馈修订', '案例库',
      'corpus-build', 'corpus-search', 'corpus-status', 'compare', '相似案例', '导演转译', '资产适用性', '知识完整性')),
    (('白模', '白膜', '红白模', '素体', '球关节', '白盒', '预演', '照片反解', '渲染前体检', 'whitebox', 'mannequin', 'video-to-mannequin', 'scene.json', 'photo-grid'),
     ('whitebox', '白模', '红白模', '白盒', '预演', '照片反解', 'probe', 'scene.json', 'mannequin', 'whitebox-mannequin')),
    (('角色建模', '人物建模', '布线绑骨', '四边面变形笼', '传权笼', 'anyhair', '原生发丝梳理', '发束梳理', 'vrm1人形骨', '3d角色绑定', 'character-modeling', 'modeling-workbench', 'rig-check'),
     ('character-modeling', '角色建模', '布线绑骨', '四边面变形笼', 'anyhair', '发丝梳理', 'vrm1', 'rig-check', 'modeling', 'modeling-workbench')),
    (('aigc工作流', '动势优先', 'motion_first', '美妆', '化妆品', '护肤', '香氛', '死板', '不用关键帧', 'r2v', 't2v', 'i2v', 'v2v', 'ingredients', '多图参考', '全能参考', '动作迁移', '产品替换', '重打光'),
     ('aigc', '动势优先', 'motion_first', '美妆', '化妆品', 'r2v', 't2v', 'i2v', 'v2v', 'ingredients', '多图参考', '产品替换', 'aigc-production-workflows', 'product-promo')),
    (('vidu', 'luma', 'ray 3', 'pixverse', 'omnihuman', 'aleph', 'vace', 'ltx-2', 'hunyuanvideo', 'qwen image', 'qwen-image', 'flux.2', 'kling 3.0', 'kling 4.0', 'wan 2.6', 'wan 2.7', 'wan 3.0', 'seedance 2.5', 'sora停服', '漫剧', 'ugc带货'),
     ('vidu', 'luma', 'pixverse', 'omnihuman', 'aleph', 'vace', 'ltx-2', 'hunyuanvideo', 'qwen', 'flux', 'kling', 'wan', 'seedance', 'sora', 'aigc-production-workflows', 'prompt-compilation-craft')),
    (('mixed-media', '混合媒介', '动作匹配', '遮挡转场', '拔刀变装', '掌心接物', '手机边框', '虚实合成', '虚实互动', '机位配准', '平面单应', '接触阴影', '规则反转'),
     ('mixed-media', 'mixed-media-direction', '动作匹配', '遮挡转场', '拼贴', '拔刀变装', '掌心接物', '虚实合成', '机位配准', 'blender', 'effectcraft', 'filmcraft')),
    (('主体穿插', '图文穿插', '前后穿插', '标题遮挡', '主体遮挡', '人物遮挡文字', 'subject_interleave_stage'),
     ('subject_interleave_stage', '主体', '穿插', '遮挡', 'headline_image', 'headline_image_y', 'interleave', 'matting')),
    (('字内视频', '字中视频', '字中画', '文字镂空', '镂空文字', '文字遮罩', 'text_video_knockout'),
     ('text_video_knockout', '字内', '字中', '镂空', '遮罩', 'track_matte', 'alpha', 'video')),
)
_KNOWLEDGE_STOP = frozenset(('如何', '怎么', '这个', '那个', '一个', '我们', '需要', '可以', '应该', '一下', '问题', '什么'))
_ANCHOR_RE = re.compile(r'^<a\s+id=["\']([^"\']+)["\']\s*>\s*</a>\s*$')

# Cross-workbench unified capability grading levels.
_CAPABILITY_LEVELS = frozenset({'executable', 'approximation', 'reference'})

_EXECUTABLE_RECIPE_BINDINGS = (
    {
        'recipe': 'subject_interleave_stage',
        'status': 'executable',
        'guide': 'reference/subject-graphic-interleave',
        'guides': ('reference/subject-graphic-interleave', 'reference/layered-reveal', 'reference/recipes'),
        'triggers': (
            'subject_interleave_stage',
            '主体穿插', '图文穿插', '前后穿插', '标题遮挡', '主体遮挡',
            '人物遮挡文字', '大字在主体背后', '文字在人物后面', '破框穿插',
        ),
        'key_param_names': (
            'foreground', 'background', 'headline_image', 'headline_image_x', 'headline_image_y',
            'headline', 'headline_y', 'fg_scale', 'parallax_depth', 'ring_count', 'interleave_split',
            'camera_motion', 'kicker',
        ),
        'verification': (
            'openedit render-overlay --spec <overlay.json> --out <dir> --no-video',
            'openedit audit --plan <edit-plan.json> --out <dir> (editorial_qc.interleave_qc)',
        ),
        'limitations': (
            '默认 audit 仅对静态本地 RGBA 前景图与 headline_image 按计划变换做 plan_transform_estimate 估算；'
            '纯原生 headline 文本、视频前景或无 Alpha 通道素材返回 unverifiable，须实渲染抽帧复核；'
            '非绿幕复杂背景人物须先经 openedit matting 输出透明 Alpha。'
        ),
        'overlay_template': {
            'name': 'subject_interleave',
            'track': 'overlay',
            'start': 0.0,
            'duration': 3.0,
            'recipe': 'subject_interleave_stage',
            'params': {
                'foreground': '<local-rgba-cutout-or-prores4444>',
                'headline_image': '<local-rgba-headline-plate>',
                'headline_image_x': 0.5,
                'headline_image_y': 0.42,
                'fg_scale': 100.0,
                'parallax_depth': 0.35,
                'ring_count': 0,
            },
        },
    },
    {
        'recipe': 'text_video_knockout',
        'status': 'executable',
        'guide': 'reference/text-in-scene',
        'guides': ('reference/text-in-scene', 'reference/recipes', 'reference/course-techniques-openedit'),
        'triggers': (
            'text_video_knockout',
            '字内视频', '字中视频', '字中画', '文字镂空', '镂空文字', '文字遮罩', '字形内放活视频',
        ),
        'key_param_names': (
            'video', 'text', 'subtitle', 'bg_color', 'bg_opacity',
            'stroke_color', 'stroke_width', 'size', 'zoom_start', 'zoom_end', 'position_y',
        ),
        'verification': (
            'openedit render-overlay --spec <overlay.json> --out <dir> --no-video',
            'openedit preview / openedit audit --plan <edit-plan.json> --out <dir>',
        ),
        'limitations': (
            '依赖 EffectCraft 文本 Alpha 轨道遮罩实时透视下方视频；细笔划字体或高光过曝素材会降低可读性，'
            'bg_opacity=0 透明直叠主轨时须实渲染抽帧核验反差。'
        ),
        'overlay_template': {
            'name': 'text_knockout',
            'track': 'overlay',
            'start': 0.0,
            'duration': 2.5,
            'recipe': 'text_video_knockout',
            'params': {
                'video': '<local-fill-video>',
                'text': '<DISPLAY TEXT>',
                'bg_opacity': 0.0,
                'stroke_width': 2.0,
                'position_y': 0.5,
            },
        },
    },
) + EC_MOTION_RECIPE_BINDINGS

_OVERLAY_RECIPES_META_CACHE = None


def _load_overlay_recipes_metadata():
    global _OVERLAY_RECIPES_META_CACHE
    if _OVERLAY_RECIPES_META_CACHE is not None:
        return _OVERLAY_RECIPES_META_CACHE
    scripts_dir = str((RUNTIME / 'scripts').resolve())
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import overlay_recipes
    _OVERLAY_RECIPES_META_CACHE = {
        'recipes': overlay_recipes.list_recipes(),
        'path_params': {k: tuple(v) for k, v in overlay_recipes.RECIPE_PATH_PARAMS.items()},
    }
    return _OVERLAY_RECIPES_META_CACHE


def _executable_recipe_entries(bindings):
    """Assemble live structured executable recipe entries for explicit binding dicts."""
    if not bindings:
        return [], {}
    meta_bundle = _load_overlay_recipes_metadata()
    recipes_meta = meta_bundle['recipes']
    path_params = meta_bundle['path_params']
    entries = []
    by_guide = {}
    for binding in bindings:
        rname = binding['recipe']
        rmeta = recipes_meta.get(rname)
        if not rmeta:
            continue
        params_meta = rmeta.get('params') or {}
        required_inputs = [
            k for k, desc in params_meta.items()
            if str(desc).strip().lower().startswith('required')
        ]
        ordered_keys = [k for k in binding['key_param_names'] if k in params_meta]
        for k in params_meta:
            if k not in ordered_keys:
                ordered_keys.append(k)
        entry = {
            'status': binding['status'],
            'recipe': rname,
            'description': rmeta.get('description', ''),
            'required_inputs': required_inputs,
            'path_inputs': list(path_params.get(rname, ())),
            'key_params': {k: params_meta[k] for k in ordered_keys},
            'overlay_template': json.loads(json.dumps(binding['overlay_template'])),
            'verification': list(binding['verification']),
            'limitations': binding['limitations'],
            'guide': binding['guide'],
        }
        if binding.get('source_slug'):
            entry['source_slug'] = binding['source_slug']
        if binding.get('source_fidelity'):
            entry['source_fidelity'] = binding['source_fidelity']
        entries.append(entry)
        for gname in binding['guides']:
            by_guide.setdefault(gname, []).append(entry)
    return entries, by_guide


def _matching_executable_recipes(query_norm):
    """Assemble live structured executable recipe entries from overlay_recipes.py for explicit recipe topic queries."""
    matched_bindings, _ = match_recipe_bindings(query_norm, _EXECUTABLE_RECIPE_BINDINGS)
    return _executable_recipe_entries(matched_bindings)


def _section_matches_recipe(sec, entry):
    """Return True if a guide section heading or body explicitly mentions the recipe ID or source_slug."""
    head_norm = sec['head_norm']
    body_norm = sec['body_norm']
    rname = str(entry.get('recipe') or '').casefold()
    slug = str(entry.get('source_slug') or '').casefold()
    if rname and (_knowledge_match(rname, head_norm) or _knowledge_match(rname, body_norm)):
        return True
    if slug and (_knowledge_match(slug, head_norm) or _knowledge_match(slug, body_norm)):
        return True
    return False

_CAPABILITY_TOPIC_ANCHORS = (
    ('filmcraft-editing', ('剪辑', '时间轴', '多轨', '转场', 'filmcraft')),
    ('effectcraft-overlays', ('动效', '特效', '透明', 'prores', 'effectcraft', 'overlay', '配方', 'recipe', '标题卡', '下三分之一', '闪白', '遮幅', '进度条', '四角透视', '3d运镜', '双层立体字', 'frosted_glass_tag', 'portal_mirror_composite', 'ghost_clone_echo', 'match_cut_mask_wipe', '穿镜', '残影分身', '遮挡转场')),
    ('hyperframes-data-motion', ('hyperframes', '数据动画', '图表', '柱状图', 'kpi', '对比表', '里程碑', '广告数据', 'html动效', 'catalog', '组件库', 'shader', 'webgpu', '3d', '动效字幕', 'mock-ui', 'typography', 'transition', 'mg动画', 'hyperframes-catalog', 'magic ui', 'magic_bento_beam', 'animated beam', 'border beam', 'bento', 'spotlight_reveal', '聚光灯', 'candlestick_chart', 'k线', '蜡烛图', 'editorial_collage_card', '报纸拼贴', '半调拼贴', 'collage', '发布片编排', 'hyperframes-launches')),
    ('filmcraft-grading', ('调色', 'lumetri', 'hsl', '曲线', 'lut', '三色轮', '局部调色', 'local_circle', 'wheels')),
    ('filmcraft-blend', ('混合模式', 'blend', 'mix_mode', '绿幕', '抠像', '色键', 'ultra_key', 'color_key', '蒙版', 'mask', '嵌套', 'composites')),
    ('text-highlights', ('重点词', 'highlights', '逐词高亮', 'karaoke', '字幕')),
    ('media-prep', ('vfr', '转码', 'normalize', 'ffmpeg')),
    ('transcription', ('转写', 'whisper', 'transcribe', 'whisperx', '强制对齐', '说话人分离', 'diarize')),
    ('separation', ('人声分离', 'separate', 'demucs', '分离人声')),
    ('ducking', ('闪避', 'ducking')),
    ('offline-denoise', ('降噪', 'denoise', 'deepfilternet', 'deep-filter', '神经降噪')),
    ('beat-editing', ('按拍切镜', 'beats', 'beat-apply')),
    ('offline-tracking', ('单目标跟踪', 'tracking')),
    ('mixed-media', ('mixed-media', '混合媒介', '虚实合成', '动作匹配', '拔刀变装', '掌心接物', '平面单应', '单应追踪', '机位配准', 'camera solver', 'homography', '接触阴影', 'contact shadow', 'shadow catcher')),
    ('sam2-segmentation', ('sam2', 'sam2-segmentation', '任意物体蒙版', '物体抠像', '点选追踪')),
    ('music-gen', ('music-gen', 'ace-step', '原创配乐', '生成配乐', 'mit bgm')),
    ('auto-cut', ('气口', '粗剪', '静音', 'auto-cut', 'silero', 'vad')),
    ('ai-matting', ('人像抠像', 'matting', 'matanyone2', 'rvm', 'birefnet', 'rmbg', '非绿幕', '人物重影', '穿屏')),
    ('auto-reframe', ('竖屏重构图', '横转竖', 'auto-reframe', 'yunet')),
    ('rough-cut', ('一键粗剪', 'rough-cut', '快速草稿', 'draft')),
    ('audio-master', ('响度母带', 'loudnorm', 'lufs', 'audio-master', 'afir', '混响', 'sidechain', '侧链', 'bgm_under_dialogue', 'dialogue_clarity', '短剧混音')),
    ('music-structure', ('music-structure', 'beat this', 'beat-this', 'allin1', '乐段', '副歌', 'downbeat', 'drop')),
    ('sfx-design', ('音效', 'sfx', 'whoosh', 'riser', 'sub_drop', 'katana_draw', '拟音', '音频床')),
    ('sfx-search', ('sfx-search', 'clap', 'freesound', '音效检索', '零样本')),
    ('motion-flow', ('光流', 'motion-analyze', 'farneback', 'neuflow', 'cube', 'lut', 'agx', 'aces', 'opencolorio', '运动方向', '视线轨迹')),
    ('interpolate', ('interpolate', 'rife', '补帧', '慢动作', 'deband', '光流补帧')),
    ('depth-parallax', ('depth', 'video depth anything', 'depth anything', '景深', '深度', '视差', 'bokeh', 'parallax')),
    ('shot-search', ('shot-search', 'siglip', 'siglip2', '以文搜镜', '搜镜', '语义搜镜')),
    ('shader-fx', ('shader-fx', 'gl-transitions', 'isf', 'moderngl', 'shader', 'glsl', 'halation', '滤镜', '转场', 'light_wrap', 'layer_motion_blur', '边缘包裹', '亮度蒙版', '不规则转场', 'luma_highlight', 'luma_shadow', 'organic_diagonal_wipe', 'crystal_prism_dissolve', 'anamorphic_whip', 'god_rays', 'glass_refraction', '丁达尔光束', '长虹玻璃', '折射', '宽银幕甩镜', 'impact_flash_invert', 'wushan_hitstop_impact', 'knk_motivated_noir')),
    ('mesh-avatar', ('mesh-avatar', 'mesh_avatar', 'live2d', '立绘动起来', '眨眼', '发丝', '头发飘动', '呼吸', '骨骼', '网格立绘', '虚拟形象', 'mavatar')),
    ('gflow-media', ('gflow', 'google flow', 'veo', 'omni', 'nano banana', 'ai补镜头', 'ai生成素材', '首尾帧桥接', '抽帧桥接')),
    ('prompt-craft', ('prompt-craft', '运镜提示词', '电影运镜', '分镜编译', '镜头语言编译', 'dolly_in', 'rack_focus', 'prompt_guard', '媒介防泄漏', '多轨冲突运镜', 'viral_gate', 'viral_discipline', '去ai光滑', '无背景音乐', 'canvas blueprint', 'blueprints', '画布蓝图', '断链引用', 'bgm冲突', '辅助板泄漏', 'libtv-canvas-workflows', 'triad-gate', 'triad_gate', '三脑门禁', '纸面粗剪', 'handles_sec', 'cut_motivation', '30度跳切', 'midjourney', 'niji', 'midjourney.com', '--sref', '--oref', 'director-prompt-architecture', 'prompt_blueprints', '空间坐标系', '空间基准', '道具账本', '口型锁', 'speaker lock', '参考图权限', 'reference authority', '俯视图', '多角度分镜', '破站桩', '微距补镜', '局部重拍', '立意反差', '反轮流摆姿势', '微表演', '提示词优化', 'prompt-optimization', '反馈修订', '语义约束', '案例库', 'corpus-build', 'corpus-status', 'corpus-search', 'compare', '相似案例', '导演转译', '资产适用性', '知识完整性', 'ab对照')),
    ('whitebox-previs', ('whitebox', '白模', '白膜', '红白模', '白盒', '素体', '球关节', '照片反解', '渲染前体检', 'mannequin', 'scene.json', 'photo-grid')),
    ('colab-sr', ('colab', 'colab-sr', '超分', '画质增强', '清晰度', 'realesrgan', 'seedvr2', '模糊素材', '视频超分')),
    ('colab-3d', ('colab-3d', 'colab_3d', 'hunyuan3d', '图生3d', 'blender', 'hdri', '3d渲染', '3d拆解', 'poly haven', 'glb')),
    ('blender-3d', ('blender-3d', 'blender-skills', '本机blender', '本机3d', 'render-glb', '3d透明叠层', 'blender渲染', 'blender脚本')),
    ('character-modeling', ('角色建模', '人物建模', '布线绑骨', '四边面变形笼', '传权笼', 'anyhair', '原生发丝梳理', '发束梳理', 'vrm1人形骨', '3d角色绑定', 'character-modeling', 'modeling-workbench', 'rig-check')),
    ('manim-animation', ('manim', '数学动画', '公式推导', '算法动画', '几何科普', '3b1b', 'manim-animation')),
    ('project-audit', ('audit', '质检', '联系表', 'source_overlaps', '去重审计', 'viral_pacing', '节奏方差', '黑场开场')),
    ('media-api', ('media-api', 'wuwu', 'orbis', 'up8', 'upup', 'upwow', 'openai-video', 'media_providers', 'byok', 'canvas', '制片画布', '多项目画布', 'extract-frame', 'extract-voice', '音色自回灌', '截帧补镜')),
)


def _tokenize_text(text, *, split_hyphens=True):
    normalized = unicodedata.normalize('NFKC', text).casefold()
    tokens = []
    hyphen_parts = []
    for tok in re.findall(r'[a-z0-9]+(?:[-_][a-z0-9]+)*', normalized):
        tokens.append(tok)
        if '-' in tok:
            parts = [part for part in tok.split('-') if part]
            if split_hyphens:
                tokens.extend(parts)
            else:
                hyphen_parts.extend(part for part in parts if len(part) >= 2)
    for run in re.findall(r'[\u3400-\u9fff]+', normalized):
        if 2 <= len(run) <= 6:
            tokens.append(run)
        for idx in range(len(run) - 1):
            tokens.append(run[idx:idx + 2])
    return (normalized, tokens) if split_hyphens else (normalized, tokens, hyphen_parts)


def _knowledge_terms(query):
    normalized, tokens, hyphen_parts = _tokenize_text(query, split_hyphens=False)
    terms, seen = [], set()
    for term in tokens:
        if term in _KNOWLEDGE_STOP or term in seen:
            continue
        seen.add(term)
        terms.append(term)
    groups = [targets for triggers, targets in _KNOWLEDGE_SYNONYMS
              if any(_knowledge_match(trigger, normalized) for trigger in triggers)]
    return normalized, terms, groups, hyphen_parts


def _knowledge_match(term, text):
    if re.fullmatch(r'[a-z0-9]+(?:[-_][a-z0-9]+)*', term):
        return re.search(r'(?<![a-z0-9_])' + re.escape(term) + r'(?![a-z0-9_])', text) is not None
    return term in text


def _parse_guide_sections(name, lines):
    sections, anchors_by_id = [], {}
    heading, start, raw_head, section_anchor, body = name, 1, name, None, []
    inline_anchors = []
    pending_anchor, fenced, include_fence = None, False, False
    for line_number, line in enumerate(lines, 1):
        stripped = line.strip()
        if stripped.startswith('```'):
            pending_anchor = None
            if fenced:
                fenced, include_fence = False, False
            else:
                fenced = True
                language = stripped[3:].strip().casefold()
                include_fence = language in ('text', 'plaintext', 'json', 'jsonc') and not (
                    name == 'reference/creative-knowledge' and heading == '如何调用')
            continue
        if fenced and not include_fence:
            continue
        anchor_match = None if fenced else _ANCHOR_RE.match(stripped)
        if anchor_match:
            pending_anchor = anchor_match.group(1)
            continue
        match = None if fenced else re.match(r'^(#{1,3})\s+(.+?)\s*$', line)
        if match:
            if body or section_anchor:
                sections.append({
                    'guide': name, 'heading': heading, 'start': start,
                    'raw_head': raw_head, 'anchor': section_anchor,
                    'inline_anchors': inline_anchors, 'body': body,
                })
            heading, start, raw_head = match.group(2), line_number, stripped
            section_anchor = pending_anchor
            pending_anchor = None
            inline_anchors = []
            body = []
            if section_anchor:
                anchors_by_id[section_anchor] = {
                    'guide': name, 'anchor': section_anchor, 'section': heading, 'line': line_number,
                }
        else:
            if pending_anchor:
                inline_anchors.append((line_number, pending_anchor))
                anchors_by_id[pending_anchor] = {
                    'guide': name, 'anchor': pending_anchor, 'section': heading, 'line': line_number,
                }
                pending_anchor = None
            body.append((line_number, line))
    if body or section_anchor:
        sections.append({
            'guide': name, 'heading': heading, 'start': start,
            'raw_head': raw_head, 'anchor': section_anchor,
            'inline_anchors': inline_anchors, 'body': body,
        })
    return sections, anchors_by_id


def _build_section_context(section, hit_line, hit_text):
    body = section['body']
    hit_idx = next((idx for idx, (n, _) in enumerate(body) if n == hit_line), None)
    if hit_idx is None:
        snippet = hit_text
    else:
        window = []
        for _, raw in body[max(0, hit_idx - 1):hit_idx + 4]:
            text = raw.strip()
            if not text or text.startswith(('```', '|---')) or _ANCHOR_RE.match(text):
                continue
            window.append(text)
        snippet = '\n'.join(window) if window else hit_text
    prefixed = f"[{section['heading']}] {snippet}" if snippet != section['heading'] else snippet
    return prefixed[:900]


def _matching_capability_hints(query_norm, section_norm, capability_index):
    if not capability_index:
        return []
    matched, seen = [], set()
    for text_scope in (query_norm, section_norm):
        for anchor_id, triggers in _CAPABILITY_TOPIC_ANCHORS:
            if anchor_id in seen or anchor_id not in capability_index:
                continue
            if any(_knowledge_match(trigger, text_scope) for trigger in triggers):
                seen.add(anchor_id)
                matched.append(dict(capability_index[anchor_id]))
                if len(matched) == 3:
                    return matched
    return matched


_KNOWLEDGE_CORPUS_CACHE = None


def _get_knowledge_corpus():
    """Load and tokenize registered bundled guides with safe stat-fingerprinted read-only caching."""
    global _KNOWLEDGE_CORPUS_CACHE
    allowed = RUNTIME.resolve()
    fingerprint = []
    valid_entries = []
    for name, rel in _GUIDES.items():
        path = RUNTIME / rel
        try:
            resolved = path.resolve(strict=True)
            if not resolved.is_relative_to(allowed) or path.is_symlink():
                continue
            st = path.stat()
            if st.st_size > 262144:
                continue
        except OSError:
            continue
        fingerprint.append((name, str(resolved), st.st_mtime_ns, st.st_size))
        valid_entries.append((name, path))
    fp_key = tuple(fingerprint)
    cached = _KNOWLEDGE_CORPUS_CACHE
    if cached is not None and cached[0] == fp_key:
        return cached[1]

    all_sections, capability_index = [], {}
    for name, path in valid_entries:
        try:
            lines = path.read_text(encoding='utf-8-sig').splitlines()
        except (OSError, UnicodeError):
            continue
        parsed, anchors = _parse_guide_sections(name, lines)
        all_sections.extend(parsed)
        if name == 'capabilities':
            capability_index.update(anchors)

    df = Counter()
    total_body_len, total_head_len = 0, 0
    for sec in all_sections:
        head_norm, head_tokens = _tokenize_text(sec['heading'])
        body_norm, body_tokens = _tokenize_text('\n'.join(s for _, s in sec['body']))
        sec['head_norm'], sec['body_norm'] = head_norm, body_norm
        sec['head_counts'], sec['body_counts'] = Counter(head_tokens), Counter(body_tokens)
        sec['head_len'], sec['body_len'] = max(1, len(head_tokens)), max(1, len(body_tokens))
        total_head_len += sec['head_len']
        total_body_len += sec['body_len']
        for tok in set(head_tokens) | set(body_tokens):
            df[tok] += 1

    num_docs = len(all_sections)
    corpus = (
        all_sections,
        capability_index,
        df,
        max(1.0, total_body_len / num_docs) if num_docs else 1.0,
        max(1.0, total_head_len / num_docs) if num_docs else 1.0,
    )
    _KNOWLEDGE_CORPUS_CACHE = (fp_key, corpus)
    return corpus


def search_knowledge(query, limit=5):
    """Search registered bundled Markdown using section BM25, anchors, and capability hints."""
    if not isinstance(query, str) or not query.strip() or len(query) > 256:
        raise ValueError('query must be non-empty text of at most 256 characters')
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError('limit must be an integer from 1 to 20')
    normalized, terms, groups, hyphen_parts = _knowledge_terms(query.strip())
    if not terms and not groups:
        return {'query': query, 'results': [], 'executable_recipes': [], 'scope': 'bundled editing guides only'}

    executable_recipes, recipes_by_guide = _matching_executable_recipes(normalized)
    from . import fc_editorial as _fc_ed
    from openedit_engine.runtime.scripts import edit_decisions as _ed_mod
    fc_recipes, _fc_neg = _ed_mod.match_fc_intents_for_query(query.strip(), limit=6)
    fc_recipe_intents = {r['intent'] for r in fc_recipes}
    fc_recipe_anchors = {
        str(r.get('guide') or '').split('#', 1)[1]
        for r in fc_recipes if '#' in str(r.get('guide') or '')
    }
    fc_has_audiovisual = any(r.get('family') == 'audiovisual' for r in fc_recipes)
    legacy_primary_guides = {
        entry['guide'] for entry in executable_recipes if not entry.get('source_slug')
    }
    legacy_recipes_by_guide = {
        gname: [r for r in entries if not r.get('source_slug')]
        for gname, entries in recipes_by_guide.items()
    }

    all_sections, capability_index, df, avg_body_len, avg_head_len = _get_knowledge_corpus()

    if not all_sections:
        return {'query': query, 'results': [], 'executable_recipes': executable_recipes, 'scope': 'bundled editing guides only'}

    query_syn_terms, seen_syn = [], set(terms)
    for tok in hyphen_parts:
        if tok not in _KNOWLEDGE_STOP and tok not in seen_syn:
            seen_syn.add(tok)
            query_syn_terms.append(tok)
    for group in groups:
        for candidate in group:
            _, syn_tokens = _tokenize_text(candidate)
            for tok in syn_tokens:
                if tok not in seen_syn:
                    seen_syn.add(tok)
                    query_syn_terms.append(tok)

    num_docs = len(all_sections)
    k1, b = 1.2, 0.35

    def _idf(tok):
        doc_freq = df.get(tok, 0)
        return math.log(1.0 + (num_docs - doc_freq + 0.5) / (doc_freq + 0.5))

    found = []
    for sec in all_sections:
        name, head_norm = sec['guide'], sec['head_norm']
        head_counts, body_counts = sec['head_counts'], sec['body_counts']
        direct_hits = sum(1 for t in terms if head_counts.get(t, 0) or body_counts.get(t, 0))
        guide_name_hits = sum(1 for t in terms if len(t) >= 3 and _knowledge_match(t, name.casefold()))
        syn_hits = max((sum(1 for candidate in group if candidate in head_norm or candidate in sec['body_norm'])
                        for group in groups), default=0)
        exact_section_recipes = [
            r for r in executable_recipes if _section_matches_recipe(sec, r)
        ] if executable_recipes else []
        fc_section_match = (
            bool(fc_recipe_intents)
            and name == _fc_ed.FC_GUIDE
            and (
                (sec.get('anchor') in fc_recipe_anchors)
                or any(_knowledge_match(fid, sec['body_norm']) for fid in fc_recipe_intents)
            )
        )
        fc_av_companion = (
            fc_has_audiovisual
            and name in ('reference/creative-knowledge-audio', 'reference/creative-knowledge-techniques')
            and (direct_hits > 0 or syn_hits >= 1)
            and any(k in head_norm or k in sec['body_norm'] for k in ('声画', '声音', '原声', 'j-cut', 'l-cut', '声桥', '桥接'))
        )
        if not (direct_hits or guide_name_hits or syn_hits >= 2 or exact_section_recipes or fc_section_match or fc_av_companion):
            continue

        score = 0.0
        for tok in terms:
            idf = _idf(tok)
            tf_b, tf_h = body_counts.get(tok, 0), head_counts.get(tok, 0)
            if tf_b:
                score += idf * (tf_b * (k1 + 1.0)) / (tf_b + k1 * (1.0 - b + b * (sec['body_len'] / avg_body_len)))
            if tf_h:
                score += 2.2 * idf * (tf_h * (k1 + 1.0)) / (tf_h + k1 * (1.0 - b + b * (sec['head_len'] / avg_head_len)))
        if direct_hits and terms:
            score += 4.5 * (direct_hits / len(terms))
        for tok in query_syn_terms:
            idf = _idf(tok)
            tf_b, tf_h = body_counts.get(tok, 0), head_counts.get(tok, 0)
            if tf_b:
                score += 0.35 * idf * (tf_b * (k1 + 1.0)) / (tf_b + k1 * (1.0 - b + b * (sec['body_len'] / avg_body_len)))
            if tf_h:
                score += 0.8 * idf * (tf_h * (k1 + 1.0)) / (tf_h + k1 * (1.0 - b + b * (sec['head_len'] / avg_head_len)))
        for group in groups:
            score += min(4.0, sum(1.5 if candidate in head_norm else 0.7 if candidate in sec['body_norm'] else 0.0
                                  for candidate in group))
        if len(normalized) >= 2 and _knowledge_match(normalized, head_norm):
            score += 6.0
        if guide_name_hits:
            score += 5.0 * min(2, guide_name_hits)
        if name == 'reference/creative-knowledge-sources' and not any(
                marker in normalized for marker in ('来源', '出处', '证据', 'source', 'license')):
            score -= 4.0
        recipe_boost = 0.0
        if exact_section_recipes:
            for r in exact_section_recipes:
                rname = str(r.get('recipe') or '').casefold()
                slug = str(r.get('source_slug') or '').casefold()
                in_head = (bool(rname) and _knowledge_match(rname, head_norm)) or (
                    bool(slug) and _knowledge_match(slug, head_norm)
                )
                is_primary = (name == r['guide'])
                if in_head:
                    cand = 14.0 if is_primary else 7.5
                else:
                    cand = 6.0 if is_primary else 3.5
                if cand > recipe_boost:
                    recipe_boost = cand
        if fc_section_match:
            recipe_boost = max(recipe_boost, 6.5)
        if fc_av_companion:
            recipe_boost = max(recipe_boost, 5.0)
        if not exact_section_recipes and not fc_section_match and not fc_av_companion and score < 1.2:
            continue
        score += recipe_boost
        if name.startswith('reference/creative-knowledge') and not (
                name == 'reference/creative-knowledge' and sec['heading'] == '如何调用'):
            score += 1.5
        if name in legacy_primary_guides and not exact_section_recipes:
            score += 3.5

        body = sec['body']
        excerpt_line = next(
            ((n, s.strip()) for n, s in body
             if s.strip() and not s.lstrip().startswith(('```', '|---')) and not _ANCHOR_RE.match(s.strip())
             and (any(_knowledge_match(t, unicodedata.normalize('NFKC', s).casefold()) for t in terms)
                  or any(candidate in unicodedata.normalize('NFKC', s).casefold()
                         for group in groups for candidate in group)
                  or any(_knowledge_match(tok, unicodedata.normalize('NFKC', s).casefold())
                         for r in exact_section_recipes
                         for tok in (str(r.get('recipe') or '').casefold(), str(r.get('source_slug') or '').casefold())
                         if tok))),
            None,
        )
        if excerpt_line is None:
            excerpt_line = next(
                ((n, s.strip()) for n, s in body if s.strip() and not _ANCHOR_RE.match(s.strip())),
                (sec['start'], sec['raw_head']),
            )
        hit_line, hit_text = excerpt_line
        nearest_inline = max((aid for ln, aid in sec['inline_anchors'] if ln <= hit_line), default=None)
        anchor = nearest_inline or sec['anchor']
        context = _build_section_context(sec, hit_line, hit_text)
        hints = ([] if name == 'capabilities'
                 else _matching_capability_hints(normalized, f"{head_norm}\n{context.casefold()}", capability_index))
        item_recipes = []
        seen_item_recipes = set()
        for r in legacy_recipes_by_guide.get(name, ()):
            if r['recipe'] not in seen_item_recipes:
                seen_item_recipes.add(r['recipe'])
                item_recipes.append(json.loads(json.dumps(r)))
        for r in exact_section_recipes:
            if r['recipe'] not in seen_item_recipes:
                seen_item_recipes.add(r['recipe'])
                item_recipes.append(json.loads(json.dumps(r)))
        hit_payload = {
            'guide': name,
            'section': sec['heading'],
            'section_start_line': sec['start'],
            'line': hit_line,
            'anchor': anchor,
            'excerpt': hit_text[:320],
            'context': context,
            'capability_hints': hints,
            '_score': score,
        }
        if item_recipes:
            hit_payload['executable_recipes'] = item_recipes
        found.append(hit_payload)

    found.sort(key=lambda item: (-item['_score'], item['guide'], item['line']))
    results, per_guide = [], {}
    for item in found:
        if per_guide.get(item['guide'], 0) >= 2:
            continue
        item.pop('_score')
        results.append(item)
        per_guide[item['guide']] = per_guide.get(item['guide'], 0) + 1
        if len(results) == limit:
            break
    return {
        'query': query,
        'results': results,
        'executable_recipes': executable_recipes,
        'fc_recipes': fc_recipes,
        'scope': 'bundled editing guides only; results are leads, not proof of capability or quality',
    }
