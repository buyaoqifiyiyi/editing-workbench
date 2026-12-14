#!/usr/bin/env python3
"""Optional ACE-Step 1.5 (MIT) commercial-ready music generation via isolated local CUDA venv or Google Colab GPU."""
import argparse
import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace

_SCRIPTS_DIR = Path(__file__).resolve().parent
_SRC_DIR = Path(__file__).resolve().parents[3]
for _p in (str(_SRC_DIR), str(_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import audio_master
import colab_sr
import editor
import file_hash
import runtime_core as core
import runtime_paths

_NO_WIN = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0

MUSIC_PRESETS = {
    'tech_launch': {
        'caption': 'minimal futuristic synth pulse, crisp transient percussion, deep sub bass, clean wide stereo mix, instrumental, 120 bpm',
        'default_bpm': 120,
        'default_duration': 30,
        'description': 'Flagship hardware/SaaS product launch rhythm with clean silence/drop headroom',
    },
    'luxury_cinematic': {
        'caption': 'warm solo cello, resonant dark felt piano, atmospheric cinematic strings, slow emotional crescendo, instrumental, 84 bpm',
        'default_bpm': 84,
        'default_duration': 45,
        'description': 'Luxury brand or heritage film with wide dynamic range',
    },
    'upbeat_promo': {
        'caption': 'uplifting clean electric guitar harmonics, snappy modern pop drums, bright glockenspiel accents, commercial indie groove, instrumental, 118 bpm',
        'default_bpm': 118,
        'default_duration': 30,
        'description': 'Energetic consumer promo or fast commercial cut',
    },
    'corporate_warm': {
        'caption': 'warm acoustic fingerstyle guitar, gentle Rhodes electric piano, soft marimba, steady inspiring kick pulse, instrumental, 108 bpm',
        'default_bpm': 108,
        'default_duration': 45,
        'description': 'Modern corporate/factory showcase without heavy orchestral cliches',
    },
    'emotional_piano': {
        'caption': 'intimate upright felt piano, soft tape warmth, delicate chamber strings sustain, reflective breathing space, instrumental, 76 bpm',
        'default_bpm': 76,
        'default_duration': 45,
        'description': 'Lyrical MV, documentary underscore, or slow reflective arc',
    },
    'lo_fi_explainer': {
        'caption': 'mellow jazz lo-fi electric piano, soft brushed snare groove, warm upright bass, understated clarity behind voiceover, instrumental, 92 bpm',
        'default_bpm': 92,
        'default_duration': 30,
        'description': 'Talking-head / explainer BGM bed that leaves mid-band headroom for voice',
    },
    'guofeng_comedy': {
        'caption': 'playful Chinese traditional dizi bamboo flute, crisp plucked pipa staccato, bouncy wooden clapper percussion, warm upright bass, witty ancient comedy score, instrumental, 114 bpm',
        'default_bpm': 114,
        'default_duration': 35,
        'description': 'Guofeng historical comedy or lighthearted short-drama underscore with clear comic rests',
    },
    'epic_ancient_battle': {
        'caption': 'resonant Chinese war drums, dramatic erhu and low brass ostinato, driving plucked guzheng rhythmic pulse, urgent siege buildup, instrumental, 126 bpm',
        'default_bpm': 126,
        'default_duration': 35,
        'description': 'Ancient siege, battlefield reversal, and high-stakes strategic reveal',
    },
    'warm_nostalgia': {
        'caption': 'intimate acoustic guitar fingerpicking, warm analog tape Rhodes and soft cello swell, bittersweet 1990s hometown memory atmosphere, sparse behind dialogue, instrumental, 82 bpm',
        'default_bpm': 82,
        'default_duration': 45,
        'description': 'Nostalgic family drama, hospital-to-hometown memory, and heartfelt narrative arc',
    },
    'short_drama_tension': {
        'caption': 'tense muted pizzicato strings, low pulsing sub-bass heartbeat, subtle metallic tick, tight dramatic suspense building toward plot twist, instrumental, 106 bpm',
        'default_bpm': 106,
        'default_duration': 30,
        'description': 'Vertical micro-drama hook, confrontation standoff, and pre-reveal tension bed',
    },
    'emotional_reversal': {
        'caption': 'delicate upright felt piano starting spare and fragile, blooming into soaring warm cinematic strings and cello counterpoint, emotional catharsis, instrumental, 88 bpm',
        'default_bpm': 88,
        'default_duration': 45,
        'description': 'Turnaround climax after dramatic pause/silence drop',
    },
    'quirky_stinger': {
        'caption': 'cheeky dry pizzicato bassoon and woodblock comic stumble, snappy brass mute punchline tag, crisp clean tail ending, instrumental, 120 bpm',
        'default_bpm': 120,
        'default_duration': 15,
        'description': 'Short deadpan punchline or freeze-frame endcard musical tag',
    },
}


def _strict_decode(media_path):
    res = subprocess.run(
        [core.tool('ffmpeg'), '-hide_banner', '-v', 'error', '-xerror', '-i', str(media_path), '-f', 'null', '-'],
        capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=180, creationflags=_NO_WIN,
    )
    return 'passed' if res.returncode == 0 else 'failed', (res.stderr or '').strip()


def _resolve_caption(prompt, preset, bpm):
    base = ''
    if preset:
        base = MUSIC_PRESETS[preset]['caption']
    if prompt and prompt.strip():
        clean = prompt.strip()
        caption = f'{clean}, {base}' if base else clean
    elif base:
        caption = base
    else:
        raise ValueError('Specify --prompt or --preset for ACE-Step 1.5 music generation')
    if bpm is not None:
        if re.search(r'\b\d+\s*bpm\b', caption, flags=re.IGNORECASE):
            caption = re.sub(r'\b\d+\s*bpm\b', f'{int(bpm)} bpm', caption, flags=re.IGNORECASE)
        else:
            caption = f'{caption}, {int(bpm)} bpm'
    return caption


def _default_checkpoints_dir():
    env_dir = (os.environ.get('OPENEDIT_ACESTEP_CHECKPOINTS') or '').strip()
    if env_dir:
        return Path(env_dir).expanduser()
    vendor_dir = runtime_paths.discover_vendor_dir('ACE-Step-1.5')
    if vendor_dir is not None:
        return vendor_dir / 'checkpoints'
    return runtime_paths.openedit_tools_dir() / 'vendors' / 'ACE-Step-1.5' / 'checkpoints'


def _checkpoints_ready(ckpt_dir):
    ckpt = Path(ckpt_dir)
    return all((ckpt / name).is_dir() for name in ('acestep-v15-turbo', 'vae', 'Qwen3-Embedding-0.6B'))


def _build_local_runner_source():
    return r"""import inspect, json, os, shutil, sys, tempfile
from pathlib import Path

for _pv in ('http_proxy', 'https_proxy', 'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY'):
    os.environ.pop(_pv, None)

from acestep.handler import AceStepHandler
from acestep.llm_inference import LLMHandler
from acestep.inference import GenerationConfig, GenerationParams, generate_music

spec = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
out_audio = Path(sys.argv[2])
ckpt_dir = Path(spec['checkpoints_dir'])
(ckpt_dir / 'acestep-5Hz-lm-1.7B').mkdir(parents=True, exist_ok=True)

dit_handler = AceStepHandler()
init_msg, init_ok = dit_handler.initialize_service(
    checkpoint_dir=str(ckpt_dir),
    config_path=spec['dit_model'],
    device='cuda' if spec.get('use_cuda', True) else 'cpu',
    use_flash_attention=False,
    compile_model=False,
    offload_to_cpu=True,
    offload_dit_to_cpu=bool(spec.get('offload_dit_to_cpu', False)),
)
if not init_ok:
    raise RuntimeError(f'ACE-Step 1.5 handler initialization failed: {init_msg}')

llm_handler = LLMHandler()
gen_params_kw = dict(
    task_type='text2music',
    caption=spec['caption'],
    lyrics=spec['lyrics'],
    instrumental=(spec['lyrics'].strip() == '[Instrumental]'),
    duration=float(spec['duration']),
    inference_steps=int(spec['steps']),
    thinking=False,
    use_cot_metas=False,
    use_cot_caption=False,
    use_cot_language=False,
)
if spec.get('bpm') is not None:
    gen_params_kw['bpm'] = int(spec['bpm'])
if spec.get('seed') is not None:
    gen_params_kw['seed'] = int(spec['seed'])
params = GenerationParams(**gen_params_kw)

seed_val = spec.get('seed')
config = GenerationConfig(
    batch_size=1,
    use_random_seed=(seed_val is None),
    seeds=[int(seed_val)] if seed_val is not None else None,
    audio_format='wav',
)

with tempfile.TemporaryDirectory(prefix='acestep-out-') as save_dir:
    res = generate_music(dit_handler, llm_handler, params, config, save_dir=save_dir)
    if not getattr(res, 'success', True):
        raise RuntimeError(f'ACE-Step 1.5 failed: {getattr(res, "error", None) or getattr(res, "status_message", res)}')
    audios = getattr(res, 'audios', None) or []
    gen_path = audios[0].get('path') if audios and isinstance(audios[0], dict) else None
    if not gen_path or not Path(gen_path).is_file():
        raise RuntimeError(f'ACE-Step finished without readable audio path: {res}')
    shutil.copy2(gen_path, out_audio)
    print(json.dumps({'status': 'passed', 'raw_output': str(gen_path)}))
"""


def _build_colab_runner_source():
    return r"""import inspect, json, os, shutil, subprocess, sys
from pathlib import Path

os.environ['HF_HUB_DISABLE_XET'] = '1'
spec = json.loads(Path('/content/acestep_spec.json').read_text(encoding='utf-8'))
repo = Path('/content/ACE-Step-1.5')
if not repo.is_dir():
    subprocess.run(['git', 'clone', '--depth', '1', 'https://github.com/ACE-Music/ACE-Step-1.5.git', str(repo)], check=True)
if str(repo) not in sys.path:
    sys.path.insert(0, str(repo))
import importlib, importlib.util
_req_mods = ('acestep', 'einops', 'soundfile', 'diffusers', 'peft', 'loguru', 'vector_quantize_pytorch', 'diskcache', 'yaml', 'modelscope')
if any(importlib.util.find_spec(m) is None for m in _req_mods):
    subprocess.run([
        sys.executable, '-m', 'pip', 'install', '-q', '--upgrade-strategy', 'only-if-needed',
        'huggingface_hub', 'transformers>=4.56.0,<4.58.0', 'accelerate', 'safetensors',
        'einops', 'soundfile', 'scipy', 'loguru', 'vector-quantize-pytorch',
        'diffusers>=0.37.0', 'peft', 'toml', 'diskcache', 'pyyaml', 'modelscope', 'numba',
    ], check=True)
    for _mk in list(sys.modules):
        if _mk == 'diffusers' or _mk.startswith('diffusers.'):
            sys.modules.pop(_mk, None)
    importlib.invalidate_caches()
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
try:
    from diffusers.models import AutoencoderOobleck  # noqa: F401
except ImportError:
    subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '--force-reinstall', '--no-deps', 'diffusers==0.37.0'], check=True)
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
dit_model = spec['dit_model']
lm_model = spec.get('lm_model')
for sub_id, dst in ((f'ACE-Music/{dit_model}', ckpt_dir / dit_model),):
    if not dst.exists() or not any(dst.iterdir()):
        snapshot_download(repo_id=sub_id, local_dir=str(dst))
if lm_model and str(lm_model).lower() != 'none':
    lm_dst = ckpt_dir / str(lm_model)
    if not lm_dst.exists() or not any(lm_dst.iterdir()):
        snapshot_download(repo_id=f'ACE-Music/{lm_model}', local_dir=str(lm_dst))
for core_sub in ('vae', 'Qwen3-Embedding-0.6B'):
    if not (ckpt_dir / core_sub).is_dir():
        snapshot_download(repo_id='ACE-Music/Ace-Step1.5', local_dir=str(ckpt_dir), allow_patterns=[f'{core_sub}/*'])

from acestep.handler import AceStepHandler
from acestep.llm_inference import LLMHandler
from acestep.inference import GenerationConfig, GenerationParams, generate_music
import torch

vram_gb = (torch.cuda.get_device_properties(0).total_memory / (1024 ** 3)) if torch.cuda.is_available() else 0.0
dit_handler = AceStepHandler()
init_sig = inspect.signature(dit_handler.initialize_service).parameters
init_kw = {
    'project_root': str(repo),
    'checkpoint_dir': str(ckpt_dir),
    'config_path': dit_model,
    'device': 'cuda' if torch.cuda.is_available() else 'cpu',
    'use_flash_attention': False,
    'compile_model': False,
    'offload_to_cpu': vram_gb < 28.0,
}
init_msg, init_ok = dit_handler.initialize_service(**{k: v for k, v in init_kw.items() if k in init_sig})
if not init_ok:
    raise RuntimeError(f'ACE-Step 1.5 Colab init failed: {init_msg}')

llm_handler = LLMHandler()
lm_active = False
if lm_model and str(lm_model).lower() != 'none' and hasattr(llm_handler, 'initialize'):
    try:
        lm_sig = inspect.signature(llm_handler.initialize).parameters
        lm_kw = {'checkpoint_dir': str(ckpt_dir), 'lm_model_path': str(lm_model), 'backend': 'pt', 'device': 'cuda', 'offload_to_cpu': vram_gb < 28.0}
        lm_res = llm_handler.initialize(**{k: v for k, v in lm_kw.items() if k in lm_sig})
        lm_active = bool(lm_res[1]) if isinstance(lm_res, tuple) else True
    except Exception:
        lm_active = False

use_thinking = bool(spec.get('thinking') and lm_active)
params_kw = dict(
    task_type='text2music',
    caption=spec['caption'],
    lyrics=spec['lyrics'],
    instrumental=(spec['lyrics'].strip() == '[Instrumental]'),
    duration=float(spec['duration']),
    inference_steps=int(spec['steps']),
    thinking=use_thinking,
    use_cot_metas=use_thinking,
    use_cot_caption=False,
    use_cot_language=False,
)
if spec.get('bpm') is not None:
    params_kw['bpm'] = int(spec['bpm'])
if spec.get('seed') is not None:
    params_kw['seed'] = int(spec['seed'])
seed_val = spec.get('seed')
_orig_ta_save = getattr(_ta, 'save', None)
def _safe_ta_save(uri, src, sample_rate, *args, **kwargs):
    try:
        if _orig_ta_save is not None:
            return _orig_ta_save(uri, src, sample_rate, *args, **kwargs)
    except Exception:
        pass
    arr = src.detach().cpu().float().numpy()
    if arr.ndim == 2:
        arr = arr.T
    _sf.write(str(uri), arr, int(sample_rate))
_ta.save = _safe_ta_save
try:
    res = generate_music(
        dit_handler,
        llm_handler,
        GenerationParams(**params_kw),
        GenerationConfig(batch_size=1, use_random_seed=(seed_val is None), seeds=[int(seed_val)] if seed_val is not None else None, audio_format='wav'),
        save_dir='/content/acestep_out',
    )
finally:
    if _orig_ta_save is not None:
        _ta.save = _orig_ta_save
if not getattr(res, 'success', True):
    raise RuntimeError(f'ACE-Step 1.5 failed: {getattr(res, "error", None) or res}')
audios = getattr(res, 'audios', None) or []
gen_path = audios[0].get('path') if audios and isinstance(audios[0], dict) else None
if (not gen_path or not Path(gen_path).is_file()) and audios and isinstance(audios[0], dict) and audios[0].get('tensor') is not None:
    arr = audios[0]['tensor'].detach().cpu().float().numpy()
    if arr.ndim == 2:
        arr = arr.T
    _sf.write('/content/acestep_tensor.wav', arr, int(audios[0].get('sample_rate') or 48000))
    gen_path = '/content/acestep_tensor.wav'
if not gen_path or not Path(gen_path).is_file():
    raise RuntimeError(f'ACE-Step 1.5 produced no audio file: {res}')
shutil.copy2(gen_path, '/content/acestep_raw.wav')
print(json.dumps({'status': 'passed', 'raw_output': str(gen_path), 'lm_active': lm_active}))
"""


def _run_local_generation(acestep_py, spec, raw_audio_path, timeout):
    with tempfile.TemporaryDirectory(prefix='openedit-acestep-') as tmp_dir:
        tmp = Path(tmp_dir)
        spec_json = tmp / 'spec.json'
        runner_py = tmp / 'run_acestep.py'
        spec_json.write_text(json.dumps(spec, ensure_ascii=False), encoding='utf-8')
        runner_py.write_text(_build_local_runner_source(), encoding='utf-8')
        proc = subprocess.run(
            [str(acestep_py), str(runner_py), str(spec_json), str(raw_audio_path)],
            capture_output=True, text=True, encoding='utf-8', errors='replace',
            timeout=timeout, creationflags=_NO_WIN,
        )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or '').strip()[-1500:]
            raise RuntimeError(f'ACE-Step 1.5 local inference failed (exit {proc.returncode}): {detail}')
        return {'backend': 'local', 'python': str(acestep_py)}


def _run_colab_generation(cli_path, spec, raw_audio_path, gpu, timeout):
    env = colab_sr._load_env_overrides()
    session_name = f'oe-mgen-{os.getpid()}'[:24]
    with tempfile.TemporaryDirectory(prefix='openedit-acestep-colab-') as tmp_dir:
        tmp = Path(tmp_dir)
        spec_json = tmp / 'acestep_spec.json'
        remote_py = tmp / 'run_colab_acestep.py'
        spec_json.write_text(json.dumps(spec, ensure_ascii=False), encoding='utf-8')
        remote_py.write_text(_build_colab_runner_source(), encoding='utf-8')
        started = False
        try:
            colab_sr._run_colab(cli_path, ['new', '-s', session_name, '--gpu', gpu], env=env, timeout=180)
            started = True
            colab_sr._run_colab(cli_path, ['upload', '-s', session_name, str(spec_json), 'content/acestep_spec.json'], env=env, timeout=60)
            colab_sr._run_colab(cli_path, ['exec', '-s', session_name, '--timeout', str(int(timeout)), '-f', str(remote_py)], env=env, timeout=int(timeout) + 60)
            colab_sr._run_colab(cli_path, ['download', '-s', session_name, 'content/acestep_raw.wav', str(raw_audio_path)], env=env, timeout=180)
        finally:
            if started:
                try:
                    colab_sr._run_colab(cli_path, ['stop', '-s', session_name], env=env, timeout=90, allow_exit_codes=(0, 1, 2))
                except Exception:
                    pass
                try:
                    colab_sr._run_colab(cli_path, ['sessions'], env=env, timeout=30, allow_exit_codes=(0, 1))
                except Exception:
                    pass
    return {'backend': 'colab', 'gpu': gpu, 'session': session_name, 'cli': str(cli_path)}


def cmd_status(_args):
    acestep_py = runtime_paths.discover_acestep_python()
    vendor_dir = runtime_paths.discover_vendor_dir('ACE-Step-1.5')
    ckpt_dir = _default_checkpoints_dir()
    colab_cli = runtime_paths.discover_colab_cli()
    return {
        'status': 'ready' if (acestep_py or colab_cli) else 'unavailable',
        'available_local': acestep_py is not None,
        'checkpoints_ready': _checkpoints_ready(ckpt_dir),
        'checkpoints_dir': str(ckpt_dir),
        'available_colab': colab_cli is not None,
        'worker_python': str(acestep_py) if acestep_py else None,
        'vendor_dir': str(vendor_dir) if vendor_dir else None,
        'colab_cli': str(colab_cli) if colab_cli else None,
        'license': 'MIT (ACE-Music/ACE-Step-1.5)',
        'presets': sorted(MUSIC_PRESETS),
        'install_hint': (
            'git clone https://github.com/ACE-Music/ACE-Step-1.5.git "%LOCALAPPDATA%\\OpenEditTools\\vendors\\ACE-Step-1.5" && '
            'uv venv "%LOCALAPPDATA%\\OpenEditTools\\venvs\\acestep" --python 3.12 && '
            'uv pip install --python "%LOCALAPPDATA%\\OpenEditTools\\venvs\\acestep\\Scripts\\python.exe" '
            '-e "%LOCALAPPDATA%\\OpenEditTools\\vendors\\ACE-Step-1.5"'
        ),
    }


def cmd_presets(_args):
    return {
        'status': 'passed',
        'operation': 'music-gen',
        'presets': MUSIC_PRESETS,
        'license': 'MIT (ACE-Music/ACE-Step-1.5)',
    }


_GENRE_SCORE_MAPS = {
    'guofeng_comedy': {
        'hook': 'epic_ancient_battle',
        'trough': 'quirky_stinger',
        'mid': 'guofeng_comedy',
        'climax': 'epic_ancient_battle',
        'resolve': 'guofeng_comedy',
    },
    'short_drama': {
        'hook': 'short_drama_tension',
        'trough': 'short_drama_tension',
        'mid': 'emotional_reversal',
        'climax': 'epic_ancient_battle',
        'resolve': 'emotional_reversal',
    },
    'warm_nostalgia': {
        'hook': 'emotional_piano',
        'trough': 'warm_nostalgia',
        'mid': 'warm_nostalgia',
        'climax': 'emotional_reversal',
        'resolve': 'warm_nostalgia',
    },
    'commercial': {
        'hook': 'tech_launch',
        'trough': 'lo_fi_explainer',
        'mid': 'upbeat_promo',
        'climax': 'luxury_cinematic',
        'resolve': 'corporate_warm',
    },
}


def cmd_score(args):
    """Plan narrative BGM cues & intentional silence gaps from edit-plan emotion_curve for ACE-Step 1.5."""
    plan = editor.read_json(args.plan)
    clips = [c for c in (plan.get('clips') or []) if isinstance(c, dict)]
    total_dur = max(
        [float(c.get('start', 0.0) or 0.0) + float(c.get('duration', 0.0) or 0.0) for c in clips] or [30.0]
    )
    curve = sorted(
        [p for p in (plan.get('emotion_curve') or []) if isinstance(p, dict) and p.get('time') is not None],
        key=lambda p: float(p.get('time', 0.0)),
    )
    if not curve:
        curve = [
            {'time': 0.0, 'intensity': 3.5, 'beat': 'Opening hook'},
            {'time': round(total_dur * 0.4, 2), 'intensity': 1.8, 'beat': 'Mid trough / dramatic breath'},
            {'time': round(total_dur * 0.75, 2), 'intensity': 4.8, 'beat': 'Climax reversal'},
        ]

    palette = _GENRE_SCORE_MAPS.get(args.genre, _GENRE_SCORE_MAPS['short_drama'])
    cues = []
    silence_windows = []
    for idx, pt in enumerate(curve):
        t0 = float(pt.get('time', 0.0))
        t1 = float(curve[idx + 1]['time']) if idx + 1 < len(curve) else total_dur
        dur = max(10.0, min(60.0, round(t1 - t0, 2)))
        val = float(pt.get('intensity', 3.0) or 3.0)
        beat = str(pt.get('beat') or f'Act {idx + 1}')
        if val <= 2.0:
            win_start = round(max(0.0, t0 - 0.5), 2)
            win_dur = round(min(4.0, max(1.5, (t1 - t0) * 0.5)), 2)
            silence_windows.append({
                'start': win_start,
                'end': round(win_start + win_dur, 2),
                'duration': win_dur,
                'reason': f'Drop BGM into silence before/at emotional trough ({beat}) for dialogue/SFX punch.',
            })
            role = 'trough'
        elif idx == 0:
            role = 'hook'
        elif val >= 4.5:
            role = 'climax'
        elif idx == len(curve) - 1:
            role = 'resolve'
        else:
            role = 'mid'
        preset = palette[role]
        preset_cfg = MUSIC_PRESETS[preset]
        cues.append({
            'act': idx + 1,
            'role': role,
            'start': round(t0, 2),
            'end': round(t1, 2),
            'recommended_duration': max(10.0, round(dur, 1)),
            'intensity': val,
            'beat': beat,
            'preset': preset,
            'bpm': preset_cfg['default_bpm'],
            'caption': preset_cfg['caption'],
            'command_example': (
                f'openedit music-gen generate --preset {preset} --duration {int(max(15, min(60, round(dur))))} '
                f'--master streaming_aac --out <dir>/cue_{idx + 1}_{preset}'
            ),
        })

    result = {
        'status': 'passed',
        'operation': 'music-gen-score',
        'genre': args.genre,
        'plan': str(Path(args.plan).resolve()),
        'total_duration': round(total_dur, 3),
        'cue_count': len(cues),
        'cues': cues,
        'recommended_silence_windows': silence_windows,
        'license': 'MIT (ACE-Music/ACE-Step-1.5)',
    }
    if getattr(args, 'out', None):
        out_path = Path(args.out).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        editor.write_json(out_path, result)
        result['written_to'] = str(out_path)
    return result


def cmd_generate(args):
    duration = float(core.number(args.duration, 'duration', 10.0, 240.0))
    bpm = int(core.number(args.bpm, 'bpm', 40, 220)) if args.bpm is not None else None
    steps = int(core.number(args.steps, 'steps', 4, 100))
    timeout = int(core.number(args.timeout, 'timeout', 30, 3600))
    seed = int(args.seed) if args.seed is not None else None
    caption = _resolve_caption(args.prompt, args.preset, bpm)
    lyrics = (args.lyrics or '[Instrumental]').strip() or '[Instrumental]'

    out_resolved = runtime_paths.external_directory(args.out, 'out')
    if not args.dry_run and out_resolved.exists():
        raise ValueError(f'Output directory already exists; choose a new directory: {out_resolved}')

    local_py = runtime_paths.discover_acestep_python()
    colab_cli = runtime_paths.discover_colab_cli(args.cli) if args.cli else runtime_paths.discover_colab_cli()
    if args.backend == 'local':
        backend = 'local'
    elif args.backend == 'colab':
        backend = 'colab'
    else:
        backend = 'local' if local_py is not None else ('colab' if colab_cli is not None else 'local')

    spec = {
        'caption': caption,
        'lyrics': lyrics,
        'duration': duration,
        'bpm': bpm,
        'steps': steps,
        'seed': seed,
        'dit_model': args.dit_model,
        'lm_model': getattr(args, 'lm_model', None),
        'thinking': bool(getattr(args, 'thinking', False)),
        'checkpoints_dir': str(_default_checkpoints_dir()),
        'use_cuda': True,
    }

    if args.dry_run:
        return {
            'status': 'passed',
            'dry_run': True,
            'operation': 'music-gen',
            'backend': backend,
            'gpu': args.gpu if backend == 'colab' else 'local',
            'spec': spec,
            'master_preset': None if args.master == 'none' else args.master,
            'local_ready': local_py is not None,
            'colab_ready': colab_cli is not None,
            'planned_outputs': {
                'music_wav': str(out_resolved / 'music.wav'),
                'provenance': str(out_resolved / 'music.wav.provenance.json'),
            },
            'cost_note': (
                f'Uses user Google Colab {args.gpu} compute units; requires user approval before execution.'
                if backend == 'colab' else 'Zero cloud cost (local execution).'
            ),
            'license': 'MIT (ACE-Music/ACE-Step-1.5)',
        }

    if backend == 'local' and local_py is None:
        raise ValueError(
            'ACE-Step 1.5 local venv was not found; install under %LOCALAPPDATA%\\OpenEditTools\\venvs\\acestep '
            '(or set OPENEDIT_ACESTEP_PYTHON), or run with --backend colab if google-colab-cli is configured.'
        )
    if backend == 'colab' and colab_cli is None:
        raise ValueError('google-colab-cli was not found for --backend colab; install uv tool google-colab-cli.')

    out_resolved.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='openedit-mgen-', dir=out_resolved.parent) as tmp_dir:
        tmp = Path(tmp_dir)
        stage = tmp / 'stage'
        stage.mkdir()
        raw_audio = tmp / 'raw_generated.wav'

        if backend == 'local':
            exec_meta = _run_local_generation(local_py, spec, raw_audio, timeout)
        else:
            exec_meta = _run_colab_generation(colab_cli, spec, raw_audio, args.gpu, timeout)

        music_wav = stage / 'music.wav'
        core.run([
            core.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
            '-i', str(raw_audio), '-ar', '48000', '-ac', '2', '-c:a', 'pcm_s16le', str(music_wav),
        ], timeout=180)

        master_report = None
        if args.master != 'none':
            master_dir = tmp / 'master_tmp'
            master_report = audio_master.run_audio_master(SimpleNamespace(
                input=str(music_wav),
                out=str(master_dir),
                preset=args.master,
                target_lufs=None,
                true_peak=None,
                lra=None,
                sample_rate=48000,
                channels='stereo',
                reverb_ir=None,
                reverb_wet=0.18,
                sidechain=None,
                measure_only=False,
            ))
            shutil.copy2(Path(master_report['output_media']['path']), music_wav)

        dec_status, dec_err = _strict_decode(music_wav)
        if dec_status != 'passed':
            raise RuntimeError(f'music.wav strict decode failed: {dec_err}')

        probe_info = core.probe(music_wav)
        pcm_stats = audio_master.measure_pcm_stats(music_wav)
        out_sha = file_hash.sha256(music_wav)

        shutil.copytree(stage, out_resolved)
        final_wav = out_resolved / 'music.wav'
        prov = {
            'schema_version': 1,
            'file': str(final_wav),
            'sha256': out_sha,
            'origin': f'ace_step_1_5_{backend}',
            'source': 'ACE-Music/ACE-Step-1.5',
            'license': 'MIT',
            'license_verification': 'agent_review_recorded',
            'review_note': (
                f'Generated via ACE-Step 1.5 (MIT, {spec["dit_model"]}, {backend}); '
                f'caption={caption!r}; clear commercial license under MIT.'
            ),
            'created_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        }
        prov_path = out_resolved / 'music.wav.provenance.json'
        editor.write_json(prov_path, prov)

    report = {
        'status': 'passed',
        'operation': 'music-gen',
        'out': str(out_resolved),
        'music_wav': str(final_wav),
        'provenance': str(prov_path),
        'sha256': out_sha,
        'duration_s': round(float(probe_info.get('duration') or duration), 3),
        'sample_rate': 48000,
        'channels': 2,
        'strict_decode': dec_status,
        'pcm_stats': pcm_stats,
        'master_report': master_report,
        'execution': exec_meta,
        'spec': spec,
        'license': 'MIT (ACE-Music/ACE-Step-1.5)',
    }
    editor.write_json(out_resolved / 'music-gen-report.json', report)
    return report


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest='subcommand', required=True)

    p_st = sub.add_parser('status', help='Probe ACE-Step 1.5 local venv and Colab readiness')
    p_st.set_defaults(func=cmd_status)

    p_pr = sub.add_parser('presets', help='List commercial-ready BGM style presets')
    p_pr.set_defaults(func=cmd_presets)

    p_gen = sub.add_parser('generate', help='Generate royalty-free commercial stereo music via ACE-Step 1.5 (MIT)')
    p_gen.add_argument('--prompt', default=None, help='Music style/mood/instrument description')
    p_gen.add_argument('--preset', choices=tuple(MUSIC_PRESETS), default=None)
    p_gen.add_argument('--lyrics', default='[Instrumental]')
    p_gen.add_argument('--duration', type=float, default=30.0)
    p_gen.add_argument('--bpm', type=int, default=None)
    p_gen.add_argument('--seed', type=int, default=None)
    p_gen.add_argument('--steps', type=int, default=8)
    p_gen.add_argument('--dit-model', default='acestep-v15-turbo')
    p_gen.add_argument('--lm-model', default=None, help='Optional ACE-Step 5Hz LM model (e.g. acestep-5Hz-lm-4B for Colab XL)')
    p_gen.add_argument('--thinking', action='store_true', help='Enable 5Hz LM CoT thinking mode when LM is loaded')
    p_gen.add_argument('--backend', choices=('auto', 'local', 'colab'), default='auto')
    p_gen.add_argument('--gpu', choices=colab_sr.COLAB_GPUS, default='T4')
    p_gen.add_argument('--master', choices=('none', *audio_master.PRESETS.keys()), default='none')
    p_gen.add_argument('--cli', default=None, help='Optional google-colab-cli path')
    p_gen.add_argument('--out', required=True)
    p_gen.add_argument('--timeout', type=int, default=900)
    p_gen.add_argument('--dry-run', action='store_true')
    p_gen.set_defaults(func=cmd_generate)

    p_sc = sub.add_parser('score', help='Map edit-plan emotion_curve into ACE-Step 1.5 scoring cues & silence windows')
    p_sc.add_argument('--plan', required=True, help='Path to edit-plan JSON with emotion_curve')
    p_sc.add_argument('--genre', choices=tuple(_GENRE_SCORE_MAPS), default='short_drama')
    p_sc.add_argument('--out', default=None, help='Optional output JSON path for score plan')
    p_sc.set_defaults(func=cmd_score)

    args = parser.parse_args(argv)
    try:
        res = args.func(args)
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0
    except Exception as exc:
        print(json.dumps({'status': 'failed', 'error': str(exc)}, ensure_ascii=False, indent=1))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
