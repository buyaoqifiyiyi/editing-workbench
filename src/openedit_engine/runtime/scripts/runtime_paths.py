"""Portable runtime resources and external state paths; never reads credentials."""
import json
import os
from pathlib import Path
import re
import shutil
import site
import sys

RUNTIME_ROOT = Path(__file__).resolve().parents[1]
RAW_ROOT = Path(__file__).absolute().parents[1]
_CUDA_DLL_HANDLES = []
_CUDA_PRELOADED = False

HDRI_PRESETS = {
    'studio_small_09': {
        'label': 'Studio Small 09 (CC0 2K dual octabox studio wrap)',
        'url': 'https://dl.polyhaven.org/file/ph-assets/HDRIs/hdr/2k/studio_small_09_2k.hdr',
        'license': 'CC0 1.0 (Poly Haven)',
    },
    'studio_small_08': {
        'label': 'Studio Small 08 (CC0 2K balanced product softbox)',
        'url': 'https://dl.polyhaven.org/file/ph-assets/HDRIs/hdr/2k/studio_small_08_2k.hdr',
        'license': 'CC0 1.0 (Poly Haven)',
    },
    'photo_studio_loft_hall': {
        'label': 'Photo Studio Loft Hall (CC0 2K broad loft reflections)',
        'url': 'https://dl.polyhaven.org/file/ph-assets/HDRIs/hdr/2k/photo_studio_loft_hall_2k.hdr',
        'license': 'CC0 1.0 (Poly Haven)',
    },
}


def external_directory(value, label):
    path = Path(os.path.expandvars(str(value))).expanduser()
    if not path.is_absolute():
        raise ValueError(f'{label} must be an absolute directory')
    resolved = path.resolve()
    protected = [RUNTIME_ROOT.parent]
    protected.extend(Path.home() / name / 'skills' for name in ('.codex', '.dsh', '.agents', '.gemini'))
    protected.append(Path.home() / '.gemini' / 'config' / 'skills')
    if os.environ.get('CODEX_HOME'):
        protected.append(Path(os.environ['CODEX_HOME']) / 'skills')
    # Source checkouts can keep thin Skills beside the engine; wheel installs have no such sibling.
    protected.extend(parent / 'skills' for parent in RUNTIME_ROOT.parents if (parent / 'skills').is_dir())
    if any(resolved.is_relative_to(root.resolve()) or path.absolute().is_relative_to(root.absolute())
           for root in protected):
        raise ValueError(f'{label} must be outside the engine package and Skills directories')
    return resolved


_MODEL_ENV_VARS = {
    'demucs': ('OPENEDIT_DEMUCS_MODEL',),
    'whisper': ('OPENEDIT_WHISPER_MODEL',),
    'vad': ('OPENEDIT_VAD_MODEL',),
    'matting': ('OPENEDIT_MATTING_MODEL',),
    'matanyone2': ('OPENEDIT_MATANYONE2_MODEL',),
    'rvm': ('OPENEDIT_RVM_MODEL',),
    'face': ('OPENEDIT_FACE_MODEL',),
    'beat_this': ('OPENEDIT_BEAT_THIS_MODEL',),
    'clap': ('OPENEDIT_CLAP_MODEL',),
    'flow': ('OPENEDIT_FLOW_MODEL',),
    'depth': ('OPENEDIT_DEPTH_MODEL',),
    'depth_video': ('OPENEDIT_DEPTH_VIDEO_MODEL',),
    'siglip2': ('OPENEDIT_SIGLIP2_MODEL',),
    'sam2': ('OPENEDIT_SAM2_MODEL',),
}


def discover_matanyone2_python():
    """Locate isolated MatAnyone 2 CUDA Python interpreter (OPENEDIT_MATANYONE2_PYTHON or LocalAppData)."""
    explicit = os.environ.get('OPENEDIT_MATANYONE2_PYTHON', '').strip()
    if explicit:
        cand = Path(os.path.expandvars(explicit)).expanduser().resolve()
        return cand if cand.is_file() else None
    disabled = os.environ.get('OPENEDIT_NO_AUTO_MODELS', '').strip().lower()
    if disabled in ('1', 'true', 'yes'):
        return None
    base = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'OpenEditTools' / 'venvs' / 'matanyone2'
    for rel in ('Scripts/python.exe', 'bin/python'):
        cand = base / rel
        if cand.is_file():
            return cand.resolve()
    return None


def discover_torch_worker_python():
    """Locate isolated CUDA PyTorch Python interpreter (music_ai / matanyone2)."""
    for env_key in ('OPENEDIT_TORCH_PYTHON', 'OPENEDIT_MATANYONE2_PYTHON'):
        explicit = os.environ.get(env_key, '').strip()
        if explicit:
            cand = Path(os.path.expandvars(explicit)).expanduser().resolve()
            return cand if cand.is_file() else None
    disabled = os.environ.get('OPENEDIT_NO_AUTO_MODELS', '').strip().lower()
    if disabled in ('1', 'true', 'yes'):
        return None
    venvs_root = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'OpenEditTools' / 'venvs'
    for name in ('music_ai', 'matanyone2'):
        for rel in ('Scripts/python.exe', 'bin/python'):
            cand = venvs_root / name / rel
            if cand.is_file():
                return cand.resolve()
    return None


def discover_vendor_dir(name):
    """Locate external vendor repository under %LOCALAPPDATA%\\OpenEditTools\\vendors."""
    disabled = os.environ.get('OPENEDIT_NO_AUTO_MODELS', '').strip().lower()
    if disabled in ('1', 'true', 'yes'):
        return None
    cand = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'OpenEditTools' / 'vendors' / str(name)
    return cand.resolve() if cand.is_dir() else None


def discover_rife_cli():
    """Locate rife-ncnn-vulkan portable executable (OPENEDIT_RIFE_CLI, OpenEditTools, or PATH)."""
    explicit = os.environ.get('OPENEDIT_RIFE_CLI', '').strip()
    if explicit:
        cand = Path(os.path.expandvars(explicit)).expanduser().resolve()
        return cand if cand.is_file() else None
    disabled = os.environ.get('OPENEDIT_NO_AUTO_MODELS', '').strip().lower()
    if disabled in ('1', 'true', 'yes'):
        return None
    tools_root = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'OpenEditTools'
    if tools_root.is_dir():
        exe_names = ('rife-ncnn-vulkan.exe', 'rife-ncnn-vulkan') if os.name == 'nt' else ('rife-ncnn-vulkan',)
        for folder in sorted(tools_root.glob('rife-ncnn-vulkan*'), reverse=True):
            if folder.is_dir():
                for exe_name in exe_names:
                    cand = folder / exe_name
                    if cand.is_file():
                        return cand.resolve()
    found = shutil.which('rife-ncnn-vulkan')
    return Path(found).resolve() if found else None


def discover_hyperframes_cli():
    """Locate HyperFrames CLI entry (OPENEDIT_HYPERFRAMES_CLI, OpenEditTools, or PATH)."""
    explicit = os.environ.get('OPENEDIT_HYPERFRAMES_CLI', '').strip()
    if explicit:
        cand = Path(os.path.expandvars(explicit)).expanduser().resolve()
        return cand if cand.is_file() else None
    disabled = os.environ.get('OPENEDIT_NO_AUTO_MODELS', '').strip().lower()
    if disabled in ('1', 'true', 'yes'):
        return None
    tools_root = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'OpenEditTools'
    if tools_root.is_dir():
        rel_cands = (
            ('node_modules/hyperframes/bin/hyperframes.mjs', 'node_modules/.bin/hyperframes.cmd')
            if os.name == 'nt'
            else ('node_modules/hyperframes/bin/hyperframes.mjs', 'node_modules/.bin/hyperframes')
        )
        for folder in sorted(tools_root.glob('hyperframes*'), reverse=True):
            if folder.is_dir() and not folder.name.startswith('hyperframes-poc'):
                for rel in rel_cands:
                    cand = folder / rel
                    if cand.is_file():
                        return cand.resolve()
    found = shutil.which('hyperframes')
    return Path(found).resolve() if found else None


def discover_hyperframes_gsap(cli_path=None):
    """Locate local gsap.min.js bundled alongside HyperFrames for offline renders."""
    roots = []
    if cli_path:
        p = Path(cli_path).resolve()
        for parent in (p.parent, *p.parents):
            if parent.name == 'node_modules':
                roots.append(parent)
                break
            nm = parent / 'node_modules'
            if nm.is_dir():
                roots.append(nm)
                break
    disabled = os.environ.get('OPENEDIT_NO_AUTO_MODELS', '').strip().lower()
    if disabled not in ('1', 'true', 'yes'):
        tools_root = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'OpenEditTools'
        if tools_root.is_dir():
            for folder in sorted(tools_root.glob('hyperframes*'), reverse=True):
                if folder.is_dir() and not folder.name.startswith('hyperframes-poc'):
                    nm = folder / 'node_modules'
                    if nm.is_dir():
                        roots.append(nm)
    for nm in roots:
        cand = nm / 'gsap' / 'dist' / 'gsap.min.js'
        if cand.is_file():
            return cand.resolve()
    return None


def discover_cjk_font_file(explicit=None):
    """Locate a standalone CJK TTF/OTF font file for deterministic offline @font-face (modern sans first)."""
    if explicit:
        cand = Path(os.path.expandvars(str(explicit))).expanduser().resolve()
        if not cand.is_file():
            raise ValueError(f'CJK font file not found: {explicit}')
        return cand
    env_font = os.environ.get('OPENEDIT_CJK_FONT_PATH', '').strip()
    if env_font:
        cand = Path(os.path.expandvars(env_font)).expanduser().resolve()
        if cand.is_file():
            return cand
    win_fonts = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts'
    user_fonts = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'Microsoft' / 'Windows' / 'Fonts'
    cands = [
        user_fonts / 'NotoSansSC-VF.ttf',
        win_fonts / 'NotoSansSC-VF.ttf',
        win_fonts / 'NotoSansSC-Regular.ttf',
        win_fonts / 'Deng.ttf',
        Path('/System/Library/Fonts/PingFang.ttc'),
        Path('/System/Library/Fonts/Hiragino Sans GB.ttc'),
        Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'),
        Path('/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc'),
        Path('/usr/share/fonts/truetype/noto/NotoSansSC-Regular.ttf'),
        win_fonts / 'simhei.ttf',
        Path('/System/Library/Fonts/STHeiti Medium.ttc'),
    ]
    for cand in cands:
        if cand.is_file():
            return cand.resolve()
    return None


def discover_font_pack(explicit_cjk=None):
    """Discover curated local typography files by editorial role (sans/serif/display/brush/mono)."""
    win_fonts = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts'
    user_fonts = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'Microsoft' / 'Windows' / 'Fonts'

    def _first(paths):
        for p in paths:
            if p is not None and p.is_file():
                return p.resolve()
        return None

    sans = discover_cjk_font_file(explicit_cjk)
    serif = _first([
        user_fonts / 'NotoSerifSC-VF.ttf',
        win_fonts / 'NotoSerifSC-VF.ttf',
        win_fonts / 'STZHONGS.TTF',
        win_fonts / 'STSONG.TTF',
        win_fonts / 'GARA.TTF',
        Path('/System/Library/Fonts/Songti.ttc'),
        Path('/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc'),
        Path('/usr/share/fonts/truetype/noto/NotoSerifSC-Regular.ttf'),
    ])
    display = _first([
        win_fonts / 'bahnschrift.ttf',
        win_fonts / 'ariblk.ttf',
        win_fonts / 'GOTHICB.TTF',
        win_fonts / 'impact.ttf',
        Path('/System/Library/Fonts/Supplemental/DIN Alternate Bold.ttf'),
        Path('/System/Library/Fonts/Supplemental/Futura.ttc'),
        Path('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'),
    ])
    brush = _first([
        user_fonts / 'LongCang-Regular.ttf',
        user_fonts / 'ZhiMangXing-Regular.ttf',
        win_fonts / 'STXINGKA.TTF',
        win_fonts / 'STXINWEI.TTF',
        win_fonts / 'STKAITI.TTF',
        Path('/System/Library/Fonts/STHeiti Medium.ttc'),
    ])
    mono = discover_mono_font_file()
    return {
        'sans': sans,
        'serif': serif or sans,
        'display': display or sans,
        'brush': brush or serif or sans,
        'mono': mono or sans,
    }


def discover_mono_font_file():
    """Locate a monospace font file across Windows, macOS, and Linux for audit/contact-sheet HUDs."""
    cands = [
        Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts' / 'consola.ttf',
        Path('/System/Library/Fonts/Menlo.ttc'),
        Path('/System/Library/Fonts/Monaco.ttf'),
        Path('/System/Library/Fonts/SFNSMono.ttf'),
        Path('/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf'),
    ]
    for cand in cands:
        if cand.is_file():
            return cand.resolve()
    return None


def discover_chromium_browser():
    """Locate a local Chromium-based browser executable without downloading on first use."""
    for var in ('HYPERFRAMES_BROWSER_PATH', 'OPENEDIT_BROWSER_PATH'):
        raw = os.environ.get(var, '').strip()
        if raw:
            cand = Path(os.path.expandvars(raw)).expanduser().resolve()
            if cand.is_file():
                return cand
    fixed = (
        Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe'),
        Path(r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'),
        Path(r'C:\Program Files\Microsoft\Edge\Application\msedge.exe'),
        Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'),
        Path('/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge'),
    )
    for cand in fixed:
        if cand.is_file():
            return cand.resolve()
    for name in ('chrome', 'google-chrome', 'chromium', 'chromium-browser', 'msedge'):
        found = shutil.which(name)
        if found:
            return Path(found).resolve()
    return None
_WHISPER_PREFERRED = (
    'faster-whisper-large-v3-turbo',
    'faster-whisper-large-v3',
    'faster-whisper-medium',
    'faster-whisper-small',
    'faster-whisper-base',
    'faster-whisper-tiny',
)


def openedit_tools_dir():
    """Return the local OpenEditTools root directory."""
    return (Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'OpenEditTools').resolve()


def models_root():
    """Return local offline models directory, or None when auto-discovery is disabled."""
    disabled = os.environ.get('OPENEDIT_NO_AUTO_MODELS', '').strip().lower()
    if disabled in ('1', 'true', 'yes'):
        return None
    if 'OPENEDIT_MODELS_DIR' in os.environ:
        raw = os.environ['OPENEDIT_MODELS_DIR'].strip()
        if not raw:
            return None
        return Path(os.path.expandvars(raw)).expanduser().resolve()
    return (Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'OpenEditTools' / 'models').resolve()


def _is_whisper_dir(path):
    if not path.is_dir():
        return False
    if (path / 'model.bin').is_file():
        return True
    snapshots = path / 'snapshots'
    return snapshots.is_dir() and any((snap / 'model.bin').is_file() for snap in snapshots.iterdir() if snap.is_dir())


def _whisper_rank(name):
    lower = name.lower()
    for idx, tag in enumerate(('large-v3-turbo', 'large-v3', 'medium', 'small', 'base', 'tiny')):
        if tag in lower:
            return (0, idx, lower)
    return (1, 99, lower)


def _discover_whisper(root):
    candidates = []
    for parent in (root, root / 'whisper'):
        if not parent.is_dir():
            continue
        for child in parent.iterdir():
            if child.is_dir() and 'whisper' in child.name.lower() and _is_whisper_dir(child):
                pref = _WHISPER_PREFERRED.index(child.name) if child.name in _WHISPER_PREFERRED else len(_WHISPER_PREFERRED)
                layout = 0 if not child.name.startswith('models--') else 1
                candidates.append((_whisper_rank(child.name), layout, pref, child.name, child))
    if candidates:
        candidates.sort(key=lambda item: item[:4])
        return candidates[0][4].resolve()
    return root.resolve() if _is_whisper_dir(root) else None


def _discover_onnx_patterns(root, subdirs, patterns, *, fallback_subdir=None, exclude_substring=None):
    for sub in subdirs:
        base = (root / sub) if sub else root
        if not base.is_dir():
            continue
        for pat in patterns:
            matches = sorted(
                p for p in base.glob(pat)
                if p.is_file() and (not exclude_substring or exclude_substring not in p.name.lower())
            )
            if matches:
                return matches[0].resolve()
    if fallback_subdir:
        sub_dir = root / fallback_subdir
        if sub_dir.is_dir():
            any_onnx = sorted(
                p for p in sub_dir.glob('*.onnx')
                if p.is_file() and (not exclude_substring or exclude_substring not in p.name.lower())
            )
            if any_onnx:
                return any_onnx[0].resolve()
    return None


def _bundle_has_files(bundle_dir, required_groups):
    """Return True if bundle_dir contains at least one matching file for every glob group."""
    if not bundle_dir or not bundle_dir.is_dir():
        return False
    for group in required_groups:
        if not any(bundle_dir.glob(pat) for pat in group):
            return False
    return True


def _discover_bundle_dir(root, subdirs, required_groups):
    for sub in subdirs:
        base = (root / sub) if sub else root
        if _bundle_has_files(base, required_groups):
            return base.resolve()
    return None


def _bundle_onnx_bytes(bundle_dir):
    if not bundle_dir or not bundle_dir.is_dir():
        return None
    total = sum(p.stat().st_size for p in bundle_dir.rglob('*.onnx') if p.is_file() and '.cache' not in p.parts)
    return total or None


def discover_model(kind, *, include_env=True, prefer_fp16=False):
    """Resolve an explicit env override or auto-discover local offline AI weights; never downloads."""
    if kind not in _MODEL_ENV_VARS:
        raise ValueError(f'Unknown model kind: {kind}')
    if include_env:
        for env_key in _MODEL_ENV_VARS[kind]:
            raw = os.environ.get(env_key)
            if raw and raw.strip():
                return Path(os.path.expandvars(raw.strip())).expanduser().resolve()
    root = models_root()
    if root is None or not root.is_dir():
        return None
    if kind == 'whisper':
        return _discover_whisper(root)
    if kind == 'demucs':
        return _discover_onnx_patterns(
            root, ('demucs', ''), ('htdemucs_fp16weights.onnx', '*demucs*.onnx'), fallback_subdir='demucs',
        )
    if kind == 'vad':
        return _discover_onnx_patterns(
            root, ('vad', ''), ('silero_vad.onnx', '*silero*vad*.onnx'), fallback_subdir='vad',
        )
    if kind == 'face':
        return _discover_onnx_patterns(
            root, ('face', ''), ('*yunet*.onnx', '*face*.onnx'), fallback_subdir='face',
        )
    if kind == 'beat_this':
        return _discover_onnx_patterns(
            root, ('beats', 'beat_this', ''), ('beat_this_final*.onnx', 'beat_this_*.onnx'),
        )
    if kind == 'clap':
        return _discover_bundle_dir(
            root, ('clap', ''), (
                ('onnx/audio_model*.onnx', 'audio_model*.onnx'),
                ('onnx/text_model*.onnx', 'text_model*.onnx'),
                ('tokenizer.json',),
            ),
        )
    if kind == 'flow':
        return _discover_onnx_patterns(
            root, ('flow', 'optical_flow', ''), ('neuflow_mixed.onnx', 'neuflow*.onnx'), fallback_subdir='flow',
        )
    if kind == 'depth_video':
        return _discover_onnx_patterns(
            root, ('depth', 'depth_video', ''), ('video_depth_anything*.pth', '*video_depth*.pth'),
        )
    if kind == 'depth':
        if prefer_fp16:
            fp16 = _discover_onnx_patterns(
                root, ('depth/depth-anything-v2-small/onnx', 'depth/onnx', 'depth'), ('model_fp16.onnx', '*depth*fp16*.onnx'),
            )
            if fp16 is not None:
                return fp16
        return _discover_onnx_patterns(
            root,
            ('depth/depth-anything-v2-small/onnx', 'depth/onnx', 'depth'),
            ('model_fp16.onnx', 'model*.onnx', '*depth*v2*.onnx', '*depth*.onnx'),
            fallback_subdir='depth',
        )
    if kind == 'siglip2':
        return _discover_bundle_dir(
            root, ('siglip2-so400m', 'siglip2-large', 'siglip2', ''), (
                ('onnx/vision_model*.onnx', 'vision_model*.onnx'),
                ('onnx/text_model*.onnx', 'text_model*.onnx'),
                ('tokenizer.json',),
            ),
        )
    if kind == 'sam2':
        return _discover_onnx_patterns(
            root, ('sam2', ''), ('sam2.1_hiera_tiny.pt', 'sam2.1_hiera_small.pt', 'sam2.1_hiera_*.pt', '*sam2*.pt'),
        )
    if kind == 'matanyone2':
        return _discover_onnx_patterns(
            root, ('matting', 'matanyone2', ''), ('matanyone2*.pth', '*matanyone2*.pth'),
        )
    if kind == 'rvm':
        if prefer_fp16:
            fp16 = _discover_onnx_patterns(
                root, ('matting/rvm', 'matting', 'rvm'), ('*rvm*fp16*.onnx',),
            )
            if fp16 is not None:
                return fp16
        return _discover_onnx_patterns(
            root, ('matting/rvm', 'matting', 'rvm'), ('rvm*.onnx', '*rvm*.onnx'),
            exclude_substring='fp16',
        )
    if prefer_fp16:
        fp16 = _discover_onnx_patterns(
            root, ('matting', ''), ('birefnet_fp16.onnx', '*birefnet_general*fp16*.onnx', '*birefnet*fp16*.onnx', '*fp16*.onnx'), fallback_subdir=None,
        )
        if fp16 is not None:
            return fp16
    non_fp16 = _discover_onnx_patterns(
        root,
        ('matting', ''),
        ('rvm*.onnx', '*rvm*.onnx', 'birefnet*.onnx', '*birefnet*.onnx', 'rmbg*.onnx', '*rmbg*.onnx'),
        fallback_subdir='matting',
        exclude_substring='fp16',
    )
    if non_fp16 is not None:
        return non_fp16
    return _discover_onnx_patterns(
        root, ('matting', ''), ('birefnet_fp16.onnx', '*birefnet*fp16*.onnx'), fallback_subdir=None,
    )


def is_full_strength_local_model(kind, path):
    """Return True only when the discovered local weights match a full-strength (non-lite/base) model."""
    if path is None:
        return False
    p = Path(path)
    low = p.name.lower()
    if kind == 'whisper':
        return 'large-v3' in low
    if kind == 'matting':
        return 'lite' not in low
    if kind == 'siglip2':
        if 'so400m' in low or 'large' in low or '384' in low:
            return True
        cfg_file = p / 'config.json'
        if cfg_file.is_file():
            try:
                cfg = json.loads(cfg_file.read_text(encoding='utf-8'))
                img_sz = int(((cfg.get('vision_config') or {}).get('image_size')) or 0)
                return img_sz >= 384
            except Exception:
                return False
        return False
    return True


def model_license_note(kind, path):
    """Describe known license boundaries for auto-discovered offline ONNX/CT2 weights."""
    if kind == 'demucs':
        return 'MIT (htdemucs ONNX)'
    if kind == 'whisper':
        return 'MIT (faster-whisper CTranslate2)'
    if kind == 'vad':
        return 'MIT (Silero VAD ONNX)'
    if kind == 'face':
        return 'MIT (OpenCV Zoo YuNet ONNX)'
    if kind == 'beat_this':
        return 'MIT (Beat This! CP-JKU ONNX)'
    if kind == 'clap':
        return 'Apache-2.0 / CC0-derived (LAION CLAP HTSAT ONNX)'
    if kind == 'flow':
        return 'Apache-2.0 (NeuFlow v2 ONNX)'
    if kind == 'depth':
        return 'Apache-2.0 (Depth Anything V2 Small ONNX)'
    if kind == 'depth_video':
        return 'Apache-2.0 (Video Depth Anything Small)'
    if kind == 'siglip2':
        return 'Apache-2.0 (Google SigLIP 2 ONNX)'
    if kind == 'sam2':
        return 'Apache-2.0 (Meta SAM 2)'
    if kind == 'matanyone2':
        return 'NTU S-Lab License 1.0 (MatAnyone 2, non-commercial default; commercial use requires author permission)'
    if kind == 'rvm':
        return 'GPL-3.0 (RobustVideoMatting ONNX)'
    if kind == 'matting':
        stem = Path(path).stem.lower() if path else ''
        if 'rmbg' in stem:
            return 'BRIA RMBG-1.4 non-commercial only (swap in MIT BiRefNet or GPL-3.0 RVM for commercial delivery)'
        if 'matanyone' in stem:
            return 'NTU S-Lab License 1.0 (MatAnyone 2, non-commercial default; commercial use requires author permission)'
        if 'birefnet' in stem:
            return 'MIT (BiRefNet ONNX)'
        if 'rvm' in stem:
            return 'GPL-3.0 (RobustVideoMatting ONNX)'
        return 'caller-supplied ONNX matting weights'
    return 'caller-supplied weights'


def _whisper_model_bin_bytes(path):
    if (path / 'model.bin').is_file():
        return (path / 'model.bin').stat().st_size
    snapshots = path / 'snapshots'
    if snapshots.is_dir():
        bins = sorted((s / 'model.bin' for s in snapshots.iterdir() if (s / 'model.bin').is_file()))
        if bins:
            return bins[-1].stat().st_size
    return None


def discover_local_models():
    """Return read-only inventory of offline AI weights detected on disk."""
    inventory = {}
    kinds = (
        'demucs', 'whisper', 'vad', 'matting', 'face', 'matanyone2', 'rvm',
        'beat_this', 'clap', 'flow', 'depth', 'depth_video', 'siglip2',
    )
    for kind in kinds:
        cand = discover_model(kind)
        if kind == 'whisper':
            ok = bool(cand is not None and _is_whisper_dir(cand))
            size_bytes = _whisper_model_bin_bytes(cand) if ok else None
        elif kind in ('clap', 'siglip2'):
            ok = bool(cand is not None and cand.is_dir())
            size_bytes = _bundle_onnx_bytes(cand) if ok else None
        else:
            ok = bool(cand is not None and cand.is_file())
            size_bytes = cand.stat().st_size if ok else None
        entry = {
            'available': ok,
            'full_strength': is_full_strength_local_model(kind, cand) if ok else False,
            'path': str(cand) if ok else None,
            'size_bytes': size_bytes,
            'license_note': model_license_note(kind, cand) if ok else None,
        }
        if kind == 'matanyone2':
            py = discover_matanyone2_python()
            entry['worker_python'] = str(py) if py else None
            entry['weights_available'] = ok
            entry['available'] = bool(ok and py is not None)
        inventory[kind] = entry
    return inventory


def prepare_cuda_dlls():
    """Register pip-installed nvidia CUDA/cuDNN DLL folders and preload onnxruntime CUDA shared libraries."""
    global _CUDA_PRELOADED
    if _CUDA_PRELOADED:
        return
    dll_dirs = []
    candidates = [Path(sys.prefix) / 'Lib' / 'site-packages', Path(sys.prefix) / 'lib' / 'site-packages']
    try:
        candidates.extend(Path(p) for p in site.getsitepackages())
    except Exception:
        pass
    seen_roots = set()
    for sp in candidates:
        nv = sp / 'nvidia'
        if not nv.is_dir():
            continue
        r = str(nv.resolve())
        if r in seen_roots:
            continue
        seen_roots.add(r)
        for dll in nv.rglob('*.dll' if os.name == 'nt' else '*.so*'):
            p = str(dll.parent.resolve())
            if p not in dll_dirs:
                dll_dirs.append(p)
    if dll_dirs:
        if hasattr(os, 'add_dll_directory'):
            for d in dll_dirs:
                try:
                    _CUDA_DLL_HANDLES.append(os.add_dll_directory(d))
                except OSError:
                    pass
        cur_path = os.environ.get('PATH', '')
        existing = set(cur_path.split(os.pathsep)) if cur_path else set()
        missing = [d for d in dll_dirs if d not in existing]
        if missing:
            os.environ['PATH'] = os.pathsep.join(missing + ([cur_path] if cur_path else []))
    try:
        import onnxruntime as ort
        preload = getattr(ort, 'preload_dlls', None)
        if callable(preload):
            preload()
    except Exception:
        pass
    _CUDA_PRELOADED = True


def _provider_entry(name):
    if name == 'CUDAExecutionProvider':
        # Avoid ORT's EXHAUSTIVE cuDNN search & greedy power-of-two arena that can exhaust 6 GB VRAM.
        return (
            'CUDAExecutionProvider',
            {'cudnn_conv_algo_search': 'HEURISTIC', 'arena_extend_strategy': 'kSameAsRequested'},
        )
    return name


def resolve_ort_providers(available_providers, *, device='cpu', gpu=False):
    """Select deterministic onnxruntime execution providers from explicit device/gpu flags."""
    req = (device or 'cpu').strip().lower()
    if req not in ('cpu', 'cuda', 'dml', 'auto'):
        raise ValueError(f'Unsupported execution device: {device}; choose cpu, cuda, dml, or auto')
    if gpu and req == 'cpu':
        req = 'auto'
    avail = list(available_providers or [])
    if req == 'cpu':
        return ['CPUExecutionProvider']
    if req == 'cuda':
        if 'CUDAExecutionProvider' not in avail:
            raise ValueError('CUDAExecutionProvider is unavailable in onnxruntime; install onnxruntime-gpu[cuda,cudnn] or use --device cpu')
        names = ['CUDAExecutionProvider', 'CPUExecutionProvider'] if 'CPUExecutionProvider' in avail else ['CUDAExecutionProvider']
        return [_provider_entry(n) for n in names]
    if req == 'dml':
        if 'DmlExecutionProvider' not in avail:
            raise ValueError('DmlExecutionProvider is unavailable in onnxruntime; use --device cpu or cuda')
        return ['DmlExecutionProvider', 'CPUExecutionProvider'] if 'CPUExecutionProvider' in avail else ['DmlExecutionProvider']
    preferred = [p for p in ('CUDAExecutionProvider', 'DmlExecutionProvider', 'CPUExecutionProvider') if p in avail]
    names = preferred or ['CPUExecutionProvider']
    return [_provider_entry(n) for n in names]


def stock_config():
    explicit = os.environ.get('OPENEDIT_STOCK_CONFIG')
    if explicit:
        path = Path(os.path.expandvars(explicit)).expanduser()
        if not path.is_absolute() or not path.is_file():
            raise ValueError('OPENEDIT_STOCK_CONFIG must name an existing absolute file')
        return path.resolve()
    base = Path(os.environ.get('LOCALAPPDATA') or Path.home())
    return base / 'OpenEditEngine' / 'config.env'


def discover_mesh_avatar_studio(explicit=None):
    """Read-only probe of configured Mesh Avatar Studio installation and headless render dependencies."""
    cfg_file = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'OpenEditEngine' / 'mesh-avatar.json'
    raw_studio = explicit
    source = 'explicit' if explicit else None
    node = shutil.which('node')
    browser = discover_chromium_browser()
    if raw_studio is None:
        env_studio = os.environ.get('OPENEDIT_MESH_AVATAR_STUDIO', '').strip()
        if env_studio:
            raw_studio = env_studio
            source = 'env'
        elif cfg_file.is_file():
            source = 'config'
            try:
                data = json.loads(cfg_file.read_text(encoding='utf-8-sig'))
                if isinstance(data, dict) and data.get('studio'):
                    raw_studio = str(data['studio'])
            except Exception as exc:
                return {
                    'configured': True,
                    'available': False,
                    'source': source,
                    'config_path': str(cfg_file),
                    'studio_path': None,
                    'runtime_built': False,
                    'playwright_installed': False,
                    'node': node,
                    'browser': str(browser) if browser else None,
                    'license': 'MIT (Mesh Avatar Studio runtime)',
                    'error': f'Invalid mesh-avatar config JSON: {exc}',
                }
    if not raw_studio:
        return {
            'configured': False,
            'available': False,
            'source': None,
            'config_path': str(cfg_file),
            'studio_path': None,
            'runtime_built': False,
            'playwright_installed': False,
            'node': node,
            'browser': str(browser) if browser else None,
            'license': 'MIT (Mesh Avatar Studio runtime)',
            'error': None,
        }
    studio_cand = Path(os.path.expandvars(str(raw_studio))).expanduser()
    exists = studio_cand.is_dir()
    studio_res = str(studio_cand.resolve()) if exists else str(studio_cand)
    runtime_built = bool(exists and (studio_cand / 'packages' / 'runtime' / 'dist' / 'index.js').is_file())
    playwright_installed = bool(exists and (studio_cand / 'node_modules' / 'playwright').is_dir())
    err = None
    if not exists:
        err = f'Mesh Avatar Studio directory not found: {studio_cand}'
    elif not runtime_built or not playwright_installed:
        err = 'studio requires built runtime and installed Playwright'
    elif not node:
        err = 'node must be available on PATH'
    elif not browser:
        err = 'no local Chrome/Edge Chromium browser found'
    available = bool(exists and runtime_built and playwright_installed and node and browser)
    return {
        'configured': True,
        'available': available,
        'source': source,
        'config_path': str(cfg_file),
        'studio_path': studio_res,
        'runtime_built': runtime_built,
        'playwright_installed': playwright_installed,
        'node': node,
        'browser': str(browser) if browser else None,
        'license': 'MIT (Mesh Avatar Studio runtime)',
        'error': err,
    }


def _discover_uv_cli(cmd_name, env_var, explicit=None):
    """Locate an optional CLI executable (explicit path, env var, PATH, or uv tool bin)."""
    exe_name = f'{cmd_name}.exe' if os.name == 'nt' else cmd_name
    for value, label in ((explicit, '--cli'), (os.environ.get(env_var, '').strip() or None, env_var)):
        if value is None:
            continue
        text = str(value)
        if not text or '\x00' in text:
            raise ValueError(f'{label} must be a valid executable path')
        cand = Path(os.path.expandvars(text)).expanduser()
        if not cand.is_absolute():
            raise ValueError(f'{label} must be an absolute path: {text}')
        if not cand.is_file():
            raise ValueError(f'{label} executable not found: {cand}')
        return cand.resolve()

    on_path = shutil.which(cmd_name)
    if on_path:
        cand = Path(on_path)
        if cand.is_file():
            return cand.resolve()

    candidates = [Path.home() / '.local' / 'bin' / exe_name]
    if os.name == 'nt':
        userprofile = os.environ.get('USERPROFILE', '').strip()
        if userprofile:
            candidates.append(Path(userprofile) / '.local' / 'bin' / exe_name)
        appdata = os.environ.get('APPDATA', '').strip()
        if appdata:
            candidates.append(Path(appdata) / 'uv' / 'bin' / exe_name)
    for cand in candidates:
        if cand.is_file():
            return cand.resolve()
    return None


def discover_gflow_cli(explicit=None):
    """Locate optional gflow-cli executable (explicit path, OPENEDIT_GFLOW_CLI, PATH, or uv tool bin)."""
    return _discover_uv_cli('gflow', 'OPENEDIT_GFLOW_CLI', explicit=explicit)


def discover_ego_browser_cli(explicit=None):
    """Locate ego-browser CLI executable (explicit path, OPENEDIT_EGO_BROWSER, PATH, or ego local share)."""
    for cand_val in (explicit, os.environ.get('OPENEDIT_EGO_BROWSER', '').strip() or None):
        if cand_val:
            cand = Path(os.path.expandvars(str(cand_val))).expanduser()
            if cand.is_file():
                return cand.resolve()

    on_path = shutil.which('ego-browser')
    if on_path:
        cand = Path(on_path)
        if cand.is_file():
            return cand.resolve()

    if os.name == 'nt':
        candidates = (
            Path.home() / '.local' / 'share' / 'ego' / 'active_version_dir' / 'ego-browser.exe',
            Path.home() / '.local' / 'bin' / 'ego-browser.exe',
        )
    else:
        candidates = (
            Path.home() / '.local' / 'bin' / 'ego-browser',
            Path.home() / '.local' / 'share' / 'ego' / 'active_version_dir' / 'ego-browser',
            Path('/usr/local/bin/ego-browser'),
        )
    for cand in candidates:
        if cand.is_file():
            return cand.resolve()
    return None


def discover_ego_app_exe(explicit=None):
    """Locate ego lite GUI browser binary or macOS .app bundle without launching it."""
    for cand_val in (explicit, os.environ.get('OPENEDIT_EGO_EXE', '').strip() or None):
        if cand_val:
            cand = Path(os.path.expandvars(str(cand_val))).expanduser()
            if cand.is_file() or (sys.platform == 'darwin' and cand.is_dir()):
                return cand.resolve()

    if os.name == 'nt':
        local_app = Path(os.environ.get('LOCALAPPDATA') or (Path.home() / 'AppData' / 'Local'))
        prog_files = Path(os.environ.get('ProgramFiles', r'C:\Program Files'))
        prog_x86 = Path(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)'))
        for cand in (
            local_app / 'Citro Labs' / 'ego lite' / 'Application' / 'ego.exe',
            prog_files / 'Citro Labs' / 'ego lite' / 'Application' / 'ego.exe',
            prog_x86 / 'Citro Labs' / 'ego lite' / 'Application' / 'ego.exe',
        ):
            if cand.is_file():
                return cand.resolve()
        return None

    if sys.platform == 'darwin':
        for cand in (
            Path('/Applications/ego lite.app'),
            Path.home() / 'Applications' / 'ego lite.app',
        ):
            if cand.is_dir():
                return cand.resolve()
        return None

    for name in ('ego-lite', 'ego'):
        found = shutil.which(name)
        if found:
            cand = Path(found)
            if cand.is_file():
                return cand.resolve()
    return None


def discover_colab_cli(explicit=None):
    """Locate optional google-colab-cli executable (explicit path, OPENEDIT_COLAB_CLI, PATH, or uv tool bin)."""
    return _discover_uv_cli('colab', 'OPENEDIT_COLAB_CLI', explicit=explicit)


def discover_rclone_cli(explicit=None):
    """Locate optional rclone executable (explicit path, OPENEDIT_RCLONE_CLI, PATH, WinGet, or OpenEditTools)."""
    exe_name = 'rclone.exe' if os.name == 'nt' else 'rclone'
    for value, label in ((explicit, '--rclone-cli'), (os.environ.get('OPENEDIT_RCLONE_CLI', '').strip() or None, 'OPENEDIT_RCLONE_CLI')):
        if value is None:
            continue
        text = str(value)
        if not text or '\x00' in text:
            raise ValueError(f'{label} must be a valid executable path')
        cand = Path(os.path.expandvars(text)).expanduser()
        if not cand.is_absolute():
            raise ValueError(f'{label} must be an absolute path: {text}')
        if not cand.is_file():
            raise ValueError(f'{label} executable not found: {cand}')
        return cand.resolve()

    on_path = shutil.which('rclone')
    if on_path:
        cand = Path(on_path)
        if cand.is_file():
            return cand.resolve()

    candidates = []
    if os.name == 'nt':
        local_app = Path(os.environ.get('LOCALAPPDATA') or (Path.home() / 'AppData' / 'Local'))
        candidates.append(local_app / 'Microsoft' / 'WinGet' / 'Links' / 'rclone.exe')
        pkg_root = local_app / 'Microsoft' / 'WinGet' / 'Packages'
        if pkg_root.is_dir():
            candidates.extend(sorted(pkg_root.glob('Rclone.Rclone*/*/rclone.exe'), reverse=True))
        tools_root = local_app / 'OpenEditTools'
        if tools_root.is_dir():
            candidates.extend(sorted(tools_root.glob('rclone*/rclone.exe'), reverse=True))
        candidates.append(Path.home() / '.local' / 'bin' / exe_name)
    else:
        local_app = Path(os.environ.get('LOCALAPPDATA') or (Path.home() / 'AppData' / 'Local'))
        tools_root = (local_app / 'OpenEditTools') if sys.platform == 'darwin' else (Path.home() / '.local' / 'share' / 'OpenEditTools')
        for root_cand in (tools_root, local_app / 'OpenEditTools'):
            if root_cand.is_dir():
                candidates.extend(sorted(root_cand.glob('rclone*/rclone'), reverse=True))
        candidates.extend([
            Path('/usr/local/bin/rclone'),
            Path('/usr/bin/rclone'),
            Path.home() / '.local' / 'bin' / 'rclone',
        ])
    for cand in candidates:
        if cand.is_file():
            return cand.resolve()
    return None


def discover_rclone_config(explicit=None):
    """Return existing rclone.conf Path or the default expected path for the current platform."""
    for raw in (explicit, os.environ.get('RCLONE_CONFIG', '').strip() or None):
        if raw:
            return Path(os.path.expandvars(str(raw))).expanduser().resolve()
    candidates = []
    if os.name == 'nt':
        appdata = os.environ.get('APPDATA', '').strip()
        if appdata:
            candidates.append(Path(appdata) / 'rclone' / 'rclone.conf')
    candidates.append(Path.home() / '.config' / 'rclone' / 'rclone.conf')
    for cand in candidates:
        if cand.is_file():
            return cand.resolve()
    return candidates[0].resolve()


def discover_cloud_drive_dir(explicit=None, config_value=None):
    """Locate optional local OpenEditCloud stream/mounted Google Drive folder without network I/O."""
    for raw in (
        explicit,
        os.environ.get('OPENEDIT_CLOUD_DRIVE_DIR', '').strip() or None,
        (str(config_value).strip() if config_value else None),
    ):
        if raw:
            cand = Path(os.path.expandvars(str(raw))).expanduser()
            if cand.is_dir():
                return cand.resolve()
            return None

    if os.name == 'nt':
        drive_letters = ['G', *list('DEFHIJKLMNOPQRSTUVWXYZ')]
        for letter in drive_letters:
            root = Path(f'{letter}:\\')
            for sub in ('我的云端硬盘', 'My Drive'):
                cand = root / sub / 'OpenEditCloud'
                try:
                    if cand.is_dir():
                        return cand.resolve()
                except OSError:
                    continue
    elif sys.platform == 'darwin':
        cloud_storage = Path.home() / 'Library' / 'CloudStorage'
        if cloud_storage.is_dir():
            for base in sorted(cloud_storage.glob('GoogleDrive-*')):
                for sub in ('My Drive', '我的云端硬盘'):
                    cand = base / sub / 'OpenEditCloud'
                    if cand.is_dir():
                        return cand.resolve()
    return None


def discover_manim_cli():
    """Locate optional Manim Community CLI (OPENEDIT_MANIM_CLI, OpenEditTools venv, or PATH)."""
    explicit = os.environ.get('OPENEDIT_MANIM_CLI', '').strip()
    if explicit:
        cand = Path(os.path.expandvars(explicit)).expanduser().resolve()
        return cand if cand.is_file() else None
    disabled = os.environ.get('OPENEDIT_NO_AUTO_MODELS', '').strip().lower()
    if disabled not in ('1', 'true', 'yes'):
        base = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'OpenEditTools' / 'venvs' / 'manim'
        for rel in ('Scripts/manim.exe', 'Scripts/manim', 'bin/manim'):
            cand = base / rel
            if cand.is_file():
                return cand.resolve()
    found = shutil.which('manim')
    return Path(found).resolve() if found else None


def discover_latex_tools():
    """Probe optional LaTeX + dvisvgm binaries needed only for Manim Tex/MathTex formulas."""
    latex = shutil.which('latex')
    xelatex = shutil.which('xelatex')
    pdflatex = shutil.which('pdflatex')
    dvisvgm = shutil.which('dvisvgm')
    return {
        'available': bool((latex or xelatex or pdflatex) and dvisvgm),
        'latex': str(Path(latex).resolve()) if latex else None,
        'xelatex': str(Path(xelatex).resolve()) if xelatex else None,
        'pdflatex': str(Path(pdflatex).resolve()) if pdflatex else None,
        'dvisvgm': str(Path(dvisvgm).resolve()) if dvisvgm else None,
    }


def _discover_isolated_venv_python(venv_name, env_var, required_pkg=None):
    explicit = os.environ.get(env_var, '').strip()
    if explicit:
        cand = Path(os.path.expandvars(explicit)).expanduser().resolve()
        return cand if cand.is_file() else None
    disabled = os.environ.get('OPENEDIT_NO_AUTO_MODELS', '').strip().lower()
    if disabled in ('1', 'true', 'yes'):
        return None
    base = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'OpenEditTools' / 'venvs' / str(venv_name)
    for rel in ('Scripts/python.exe', 'bin/python'):
        cand = base / rel
        if cand.is_file():
            if required_pkg:
                sp_dirs = (base / 'Lib' / 'site-packages', *base.glob('lib/python*/site-packages'))
                if not any((sp / required_pkg).is_dir() or (sp / f'{required_pkg}.py').is_file() for sp in sp_dirs):
                    continue
            return cand.resolve()
    return None


def discover_deepfilter_cli(explicit=None):
    """Locate DeepFilterNet portable CLI executable (OPENEDIT_DEEPFILTER_CLI, OpenEditTools, or PATH)."""
    exe_names = ('deep-filter.exe', 'deep-filter') if os.name == 'nt' else ('deep-filter',)
    for cand_val in (explicit, os.environ.get('OPENEDIT_DEEPFILTER_CLI', '').strip() or None):
        if cand_val:
            cand = Path(os.path.expandvars(str(cand_val))).expanduser()
            if cand.is_file():
                return cand.resolve()
    disabled = os.environ.get('OPENEDIT_NO_AUTO_MODELS', '').strip().lower()
    if disabled not in ('1', 'true', 'yes'):
        tools_root = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'OpenEditTools'
        if tools_root.is_dir():
            for folder in sorted(tools_root.glob('deepfilternet*'), reverse=True):
                if folder.is_dir():
                    for exe_name in exe_names:
                        cand = folder / exe_name
                        if cand.is_file():
                            return cand.resolve()
    for exe_name in exe_names:
        found = shutil.which(exe_name)
        if found:
            return Path(found).resolve()
    return None


def discover_sam2_python():
    """Locate isolated PyTorch CUDA Python with sam2 installed."""
    py = _discover_isolated_venv_python('sam2', 'OPENEDIT_SAM2_PYTHON', required_pkg='sam2')
    if py is not None:
        return py
    if os.environ.get('OPENEDIT_NO_AUTO_MODELS', '').strip().lower() not in ('1', 'true', 'yes'):
        base = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'OpenEditTools' / 'venvs' / 'matanyone2'
        sp = base / 'Lib' / 'site-packages'
        for rel in ('Scripts/python.exe', 'bin/python'):
            cand = base / rel
            if cand.is_file() and (sp / 'sam2').is_dir():
                return cand.resolve()
    return None


def discover_acestep_python():
    """Locate isolated PyTorch CUDA Python with ACE-Step 1.5 installed."""
    return _discover_isolated_venv_python('acestep', 'OPENEDIT_ACESTEP_PYTHON', required_pkg='acestep')


def discover_whisperx_python():
    """Locate isolated PyTorch CUDA Python with whisperx installed (or current interpreter)."""
    py = _discover_isolated_venv_python('whisperx', 'OPENEDIT_WHISPERX_PYTHON', required_pkg='whisperx')
    if py is not None:
        return py
    if os.environ.get('OPENEDIT_NO_AUTO_MODELS', '').strip().lower() not in ('1', 'true', 'yes'):
        import importlib.util
        if importlib.util.find_spec('whisperx') is not None:
            return Path(sys.executable).resolve()
    return None


def _blender_version_key(path):
    m = re.search(r'(\d+)\.(\d+)(?:\.(\d+))?', str(path))
    if not m:
        return (0, 0, 0)
    return tuple(int(x or 0) for x in m.groups())


def discover_blender_exe(explicit=None):
    """Locate local Blender (>=5.2) executable without starting any GUI."""
    for raw in (
        explicit,
        os.environ.get('OPENEDIT_BLENDER_EXE', '').strip() or None,
        os.environ.get('BLENDER_EXE', '').strip() or None,
        os.environ.get('BLENDER_PATH', '').strip() or None,
    ):
        if raw:
            cand = Path(os.path.expandvars(str(raw))).expanduser()
            if cand.is_file():
                return cand.resolve()
    which_bin = shutil.which('blender')
    if which_bin:
        return Path(which_bin).resolve()

    candidates = []
    if os.name == 'nt':
        try:
            import winreg
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                for subkey in (
                    r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall',
                    r'SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall',
                ):
                    try:
                        with winreg.OpenKey(hive, subkey) as root_key:
                            count = winreg.QueryInfoKey(root_key)[0]
                            for idx in range(count):
                                try:
                                    name = winreg.EnumKey(root_key, idx)
                                    with winreg.OpenKey(root_key, name) as item:
                                        disp, _ = winreg.QueryValueEx(item, 'DisplayName')
                                        if 'blender' in str(disp).lower():
                                            loc, _ = winreg.QueryValueEx(item, 'InstallLocation')
                                            exe = Path(str(loc)) / 'blender.exe'
                                            if exe.is_file():
                                                candidates.append(exe.resolve())
                                except OSError:
                                    continue
                    except OSError:
                        continue
        except Exception:
            pass

        roots = [
            Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'OpenEditTools',
            Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'Blender Foundation',
            Path(r'D:\Program Files\Blender Foundation'),
            Path(r'D:\HRSoftstore\Install\Blender'),
        ]
        for root_dir in roots:
            if not root_dir.is_dir():
                continue
            direct = root_dir / 'blender.exe'
            if direct.is_file():
                candidates.append(direct.resolve())
            for folder in root_dir.glob('Blender*'):
                exe = folder / 'blender.exe'
                if exe.is_file():
                    candidates.append(exe.resolve())
    else:
        for cand_path in (
            Path('/Applications/Blender.app/Contents/MacOS/Blender'),
            Path('/usr/local/bin/blender'),
            Path('/usr/bin/blender'),
        ):
            if cand_path.is_file():
                candidates.append(cand_path.resolve())

    unique = list(dict.fromkeys(candidates))
    if not unique:
        return None
    return max(unique, key=_blender_version_key)


def _normalize_blender_skills_dir(path):
    cand = Path(os.path.expandvars(str(path))).expanduser().resolve()
    if (cand / 'blender-core' / 'SKILL.md').is_file():
        return cand
    sub = cand / 'skills'
    if (sub / 'blender-core' / 'SKILL.md').is_file():
        return sub
    return None


def discover_blender_skills_dir(explicit=None):
    """Locate isolated EL4CTEO/blender-skills directory (prefers OpenEditTools over global dirs)."""
    for raw in (
        explicit,
        os.environ.get('OPENEDIT_BLENDER_SKILLS_DIR', '').strip() or None,
    ):
        if raw:
            found = _normalize_blender_skills_dir(raw)
            if found is not None:
                return found

    tools_root = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'OpenEditTools' / 'blender-skills'
    found = _normalize_blender_skills_dir(tools_root)
    if found is not None:
        return found

    for fallback in (Path.home() / '.agents' / 'skills', Path.home() / '.claude' / 'skills'):
        found = _normalize_blender_skills_dir(fallback)
        if found is not None:
            return found
    return None

