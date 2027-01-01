"""Unified CLI for pure open-source editing: FilmCraft + EffectCraft + FFmpeg."""
import argparse
import importlib.metadata
import importlib.util
import json
from pathlib import Path
import sys

import blender_backend
import cloud_runtime
import effectcraft_backend
import filmcraft_backend
import hyperframes_backend
import media_prep
import overlay_recipes
import runtime_core as core
import runtime_paths
import upstream_guard


def _build_capability_routing(
    *,
    compute_mode,
    local_models,
    sam2_ok,
    music_local_ok,
    whisperx_ok,
    blender_ok,
    core_ok,
    cloud_status,
):
    cloud_caps = cloud_status.get('capabilities') or {}
    local_ready_map = {
        'matting': bool(
            (local_models.get('matting') or {}).get('available')
            or (local_models.get('rvm') or {}).get('available')
            or (local_models.get('matanyone2') or {}).get('available')
        ),
        'sam2': bool(sam2_ok),
        'music_gen': bool(music_local_ok),
        'transcribe': bool((local_models.get('whisper') or {}).get('available') or whisperx_ok),
        'separate': bool((local_models.get('demucs') or {}).get('available')),
        'depth': bool((local_models.get('depth') or {}).get('available') or (local_models.get('depth_video') or {}).get('available')),
        'shot_search': bool((local_models.get('siglip2') or {}).get('available')),
        'interpolate': runtime_paths.discover_rife_cli() is not None,
        'sr': False,
        '3d': bool(blender_ok),
        'blender_render': bool(blender_ok),
        'vace': False,
        'vlm_review': False,
        'blooper_qc': False,
        'render_build': bool(core_ok),
    }
    local_full_map = {
        **local_ready_map,
        'matting': bool(
            (local_models.get('matting') or {}).get('full_strength')
            or (local_models.get('rvm') or {}).get('available')
            or (local_models.get('matanyone2') or {}).get('available')
        ),
        'transcribe': bool((local_models.get('whisper') or {}).get('full_strength') or whisperx_ok),
        'shot_search': bool((local_models.get('siglip2') or {}).get('full_strength')),
    }
    routing = {}
    for cap_id, cap_meta in cloud_caps.items():
        l_ok = bool(local_ready_map.get(cap_id, False))
        l_full_ok = bool(local_full_map.get(cap_id, l_ok))
        c_ok = bool(cap_meta.get('cloud_ready', False))
        if l_ok and c_ok:
            mode = 'both'
        elif c_ok:
            mode = 'cloud'
        elif l_ok:
            mode = 'local'
        else:
            mode = 'missing'

        if compute_mode == 'cloud_thin':
            if cap_id == 'render_build':
                preferred = 'local' if l_ok else ('cloud' if c_ok else 'none')
            else:
                preferred = 'cloud' if c_ok else ('local' if l_ok else 'none')
        elif compute_mode == 'hybrid':
            preferred = 'cloud' if (c_ok and not l_full_ok) else ('local' if l_ok else ('cloud' if c_ok else 'none'))
        else:
            preferred = 'local' if l_ok else ('cloud' if c_ok else 'none')

        routing[cap_id] = {
            'mode': mode,
            'preferred': preferred,
            'local_ready': l_ok,
            'local_full_strength': l_full_ok,
            'cloud_ready': c_ok,
            'cloud_model': cap_meta.get('model_id'),
            'cloud_profile': cloud_status.get('profile', {}).get('id'),
            'license': cap_meta.get('license'),
            'commercial_safe': bool(cap_meta.get('commercial_safe')),
            'manifest_verified': bool(cap_meta.get('manifest_verified')),
        }
    return routing


def _build_production_profile(
    *,
    compute_mode,
    local_models,
    routing,
    cloud_ready,
    hyperframes_ok,
    blender_ok,
    deepfilter_ok,
    rife_ok,
    sam2_ok,
    music_local_ok,
    core_ok,
):
    """Build tier-adaptive filmmaking guidance so Agents tailor plans cleanly even without Colab."""
    ready_techniques = []
    if core_ok:
        ready_techniques.extend([
            '多轨专业剪辑、调色、字幕与导出 (FilmCraft)',
            '高级文字动效、表达式与透明叠加层 (EffectCraft)',
        ])
    if hyperframes_ok:
        ready_techniques.append('数据图表与 HTML/GSAP 动态包装 (HyperFrames)')
    if blender_ok:
        ready_techniques.append('本机 Blender 3D 场景与产品模型渲染')

    m_info = local_models.get('matting') or {}
    rvm_ok = bool((local_models.get('rvm') or {}).get('available'))
    m2_ok = bool((local_models.get('matanyone2') or {}).get('available'))
    if m_info.get('full_strength') or m2_ok:
        ready_techniques.append('非绿幕满血前景抠像与图层分层')
    elif rvm_ok:
        ready_techniques.append('连续人像视频抠图 (RVM)')
    elif m_info.get('available'):
        ready_techniques.append('本机基础抠像（旧轻量版，建议升级满血版或走 Colab）')

    w_info = local_models.get('whisper') or {}
    if w_info.get('full_strength'):
        ready_techniques.append('Whisper large-v3-turbo 高精度听写字幕与对齐')
    elif w_info.get('available'):
        ready_techniques.append('本机语音转写（旧轻量版，建议升级大版模型或走 Colab）')

    s_info = local_models.get('siglip2') or {}
    if s_info.get('full_strength'):
        ready_techniques.append('SigLIP 2 SO400M 中文自然语言搜镜')
    elif s_info.get('available'):
        ready_techniques.append('本机语义搜镜（旧轻量版，建议升级 SO400M）')

    if (local_models.get('demucs') or {}).get('available'):
        ready_techniques.append('Demucs 人声、鼓点与伴奏四轨分离')
    if deepfilter_ok:
        ready_techniques.append('DeepFilterNet 口播降噪')
    if (local_models.get('vad') or {}).get('available'):
        ready_techniques.append('Silero VAD 自动剪气口')
    if (local_models.get('beat_this') or {}).get('available'):
        ready_techniques.append('Beat This 自动音乐卡点')
    if (local_models.get('depth') or {}).get('available'):
        ready_techniques.append('Depth Anything V2 景深图与 2.5D 立体视差')
    if rife_ok:
        ready_techniques.append('RIFE 丝滑慢动作与高帧率补帧')
    if music_local_ok:
        ready_techniques.append('本机 ACE-Step 1.5 原创商用配乐')
    if cloud_ready:
        ready_techniques.append('Colab 云端满血套件（4K 超分 / Wan-VACE 修复 / 图生 3D / SAM 2.1 / 2K 超精抠 / AI 审片）')

    legacy_lite = []
    if w_info.get('available') and not w_info.get('full_strength'):
        legacy_lite.append('Whisper 旧轻量版（可一键升级 Whisper large-v3-turbo）')
    if m_info.get('available') and not m_info.get('full_strength'):
        legacy_lite.append('BiRefNet 旧轻量版（可一键升级 BiRefNet 满血版）')
    if s_info.get('available') and not s_info.get('full_strength'):
        legacy_lite.append('SigLIP 2 旧轻量版（可一键升级 SigLIP 2 SO400M）')

    alternatives = []
    if not cloud_ready:
        alternatives.append({
            'capability': 'SeedVR2 4K 视频超分',
            'fallback': '网页 AI 生成阶段直接选高分辨率成片，静态镜头用 2K 图做亚像素缓推保清，不靠后期超分救低清片',
        })
        alternatives.append({
            'capability': 'Wan-VACE 局部穿帮修复与扩图',
            'fallback': '抽卡多留备选镜头剪除瑕疵段，或用构图裁切与前景/字幕层自然遮挡',
        })
        alternatives.append({
            'capability': 'TRELLIS 图生 3D 模型',
            'fallback': '改用抠像 + 深度图（BiRefNet + Depth）做 2.5D 立体视差，或用本机 Blender 渲染现成 3D 资产' if blender_ok else '改用抠像 + 深度图做 2.5D 视差或 EffectCraft 空间图层',
        })
        if not music_local_ok:
            alternatives.append({
                'capability': 'ACE-Step AI 原创配乐',
                'fallback': '用商用免版税音乐与拟音素材 + Beat This 抓重拍 + Demucs 抽鼓做情绪反差',
            })
        if not sam2_ok:
            alternatives.append({
                'capability': 'SAM 2.1 任意物体点选追踪',
                'fallback': '改用 BiRefNet / RVM 前景抠像配合几何蒙版与关键帧追踪',
            })
        alternatives.append({
            'capability': 'Qwen-VL 云端 AI 导演审片',
            'fallback': '用本机 openedit audit --contact-sheet 拼图逐帧目视核查 + FFmpeg 严格解码质检代替',
        })

    if not m_info.get('available') and not rvm_ok and not m2_ok and not cloud_ready:
        alternatives.append({
            'capability': '非绿幕前景抠像',
            'fallback': '方案主走全画幅网页 AI 镜头剪辑、分屏构图与 HyperFrames 透明文字包装，不设计强依赖抠图遮罩的镜头',
        })
    if not w_info.get('available') and not cloud_ready:
        alternatives.append({
            'capability': '本机离线语音听写字幕',
            'fallback': '优先根据用户文稿/既有 SRT 直接对齐排版，或提示用户在工作台按需安装 Whisper large-v3-turbo',
        })

    if cloud_ready:
        profile_id = 'cloud_full'
        label = '云端 + 本机满血协同档（全能力开放）'
    elif sam2_ok or m2_ok or music_local_ok:
        profile_id = 'local_heavy'
        label = '本机满血 GPU 独立制作档'
    elif hyperframes_ok or m_info.get('available') or w_info.get('available') or s_info.get('available'):
        profile_id = 'local_full'
        label = '本机标准完全体（无 Colab 自动走本机替代路线）'
    else:
        profile_id = 'local_core'
        label = '本机核心剪辑轻量档（无 Colab 轻量精剪包装路线）'

    return {
        'profile_id': profile_id,
        'label': label,
        'compute_mode': compute_mode,
        'cloud_ready': bool(cloud_ready),
        'ready_techniques': ready_techniques,
        'legacy_lite_models': legacy_lite,
        'unavailable_and_alternatives': alternatives,
    }


def doctor():
    """Diagnose open-source FilmCraft, EffectCraft, FFmpeg, GPU, and optional AI tools."""
    from openedit_engine import software_detection

    backends = software_detection.detect_backends()
    gpu = software_detection.detect_gpu()
    optional = {}
    for pkg, mod in (
        ('faster_whisper', 'faster_whisper'),
        ('onnxruntime', 'onnxruntime'),
        ('librosa', 'librosa'),
        ('opencv_contrib', 'cv2'),
        ('opentimelineio', 'opentimelineio'),
        ('mcp', 'mcp'),
        ('av', 'av'),
        ('opencolorio', 'PyOpenColorIO'),
        ('moderngl', 'moderngl'),
    ):
        found = importlib.util.find_spec(mod) is not None
        ver = None
        if found:
            for dist_name in (pkg.replace('_', '-'), f'{pkg.replace("_", "-")}-gpu'):
                try:
                    ver = importlib.metadata.version(dist_name)
                    break
                except importlib.metadata.PackageNotFoundError:
                    pass
        optional[pkg] = {'available': found, 'version': ver}

    fc_ok = backends['filmcraft']['installed']
    ec_ok = backends['effectcraft']['installed']
    ff_ok = backends['ffmpeg']['installed']
    ready = bool(fc_ok and ec_ok and ff_ok)
    instructions = []
    if not fc_ok:
        instructions.append('缺少 filmcraft-cli；请安装 ArtCraft FilmCraft 或设置 OPENEDIT_FILMCRAFT_CLI。')
    if not ec_ok:
        instructions.append('缺少 effectcraft-cli；请安装 ArtCraft EffectCraft 或设置 OPENEDIT_EFFECTCRAFT_CLI。')
    if not ff_ok:
        instructions.append('缺少 ffmpeg/ffprobe；请将其加入 PATH 或设置 OPENEDIT_FFMPEG / OPENEDIT_FFPROBE。')

    warnings = [backends[name]['warning'] for name in ('filmcraft', 'effectcraft') if backends[name].get('warning')]

    ort_providers = []
    if optional['onnxruntime']['available']:
        try:
            import onnxruntime as ort
            ort_providers = list(ort.get_available_providers())
        except Exception:
            pass
    ct2_cuda = 0
    try:
        import ctranslate2
        ct2_cuda = int(ctranslate2.get_cuda_device_count())
    except Exception:
        pass
    gpu_accel = {
        'onnxruntime_providers': ort_providers,
        'cuda_provider_available': 'CUDAExecutionProvider' in ort_providers,
        'ctranslate2_cuda_devices': ct2_cuda,
    }
    rife_exe = runtime_paths.discover_rife_cli()
    hf_exe = runtime_paths.discover_hyperframes_cli()
    hf_gsap = runtime_paths.discover_hyperframes_gsap(hf_exe)
    hf_font = runtime_paths.discover_cjk_font_file()
    hf_browser = runtime_paths.discover_chromium_browser()
    mesh_avatar_info = runtime_paths.discover_mesh_avatar_studio()
    manim_exe = runtime_paths.discover_manim_cli()
    latex_info = runtime_paths.discover_latex_tools()
    df_exe = runtime_paths.discover_deepfilter_cli()
    sam2_py = runtime_paths.discover_sam2_python()
    sam2_ckpt = runtime_paths.discover_model('sam2')
    sam2_ckpt_ok = bool(sam2_ckpt is not None and sam2_ckpt.is_file())
    acestep_py = runtime_paths.discover_acestep_python()
    colab_exe = runtime_paths.discover_colab_cli()
    whisperx_py = runtime_paths.discover_whisperx_python()
    local_models = runtime_paths.discover_local_models()
    cloud_status = cloud_runtime.probe_cloud_status(live=False)
    compute_mode = cloud_status.get('compute_mode') or 'local'
    blender_info = blender_backend.probe_status(probe_gpu=False)
    sam2_ready = bool(sam2_py and sam2_ckpt_ok)
    music_local_ok = acestep_py is not None
    blender_ok = bool(blender_info.get('available'))
    capability_routing = _build_capability_routing(
        compute_mode=compute_mode,
        local_models=local_models,
        sam2_ok=sam2_ready,
        music_local_ok=music_local_ok,
        whisperx_ok=whisperx_py is not None,
        blender_ok=blender_ok,
        core_ok=ready,
        cloud_status=cloud_status,
    )
    production_profile = _build_production_profile(
        compute_mode=compute_mode,
        local_models=local_models,
        routing=capability_routing,
        cloud_ready=bool(cloud_status.get('ready')),
        hyperframes_ok=hf_exe is not None,
        blender_ok=blender_ok,
        deepfilter_ok=df_exe is not None,
        rife_ok=rife_exe is not None,
        sam2_ok=sam2_ready,
        music_local_ok=music_local_ok,
        core_ok=ready,
    )

    return {
        'python': core.py(),
        'python_version': sys.version.split()[0],
        'runtime_root': str(core.SKILL_ROOT),
        'compute_mode': compute_mode,
        'thin_client_active': compute_mode == 'cloud_thin',
        'backends': backends,
        'gpu': gpu,
        'gpu_acceleration': gpu_accel,
        'rife_vulkan': {'available': rife_exe is not None, 'path': str(rife_exe) if rife_exe else None},
        'hyperframes': {
            'available': hf_exe is not None,
            'path': str(hf_exe) if hf_exe else None,
            'gsap_available': hf_gsap is not None,
            'cjk_font': str(hf_font) if hf_font else None,
            'browser': str(hf_browser) if hf_browser else None,
            'license': 'Apache-2.0',
        },
        'mesh_avatar': mesh_avatar_info,
        'manim': {
            'available': manim_exe is not None,
            'path': str(manim_exe) if manim_exe else None,
            'latex_available': latex_info['available'],
            'license': 'MIT',
        },
        'blender': blender_info,
        'deepfilternet': {
            'available': df_exe is not None,
            'path': str(df_exe) if df_exe else None,
            'license': 'MIT / Apache-2.0',
        },
        'sam2': {
            'available': bool(sam2_py and sam2_ckpt_ok),
            'worker_python': str(sam2_py) if sam2_py else None,
            'checkpoint': str(sam2_ckpt) if sam2_ckpt_ok else None,
            'license': 'Apache-2.0 (facebookresearch/sam2)',
        },
        'music_gen': {
            'available_local': acestep_py is not None,
            'available_colab': bool(colab_exe is not None or cloud_status.get('ready')),
            'worker_python': str(acestep_py) if acestep_py else None,
            'license': 'MIT (ACE-Music/ACE-Step-1.5)',
        },
        'whisperx': {
            'available': whisperx_py is not None,
            'worker_python': str(whisperx_py) if whisperx_py else None,
            'license': 'BSD-2-Clause (alignment) + CC-BY-4.0 optional pyannote diarization',
        },
        'local_models': local_models,
        'cloud': {
            'ready': cloud_status.get('ready'),
            'profile': cloud_status.get('profile'),
            'commercial_only': cloud_status.get('commercial_only'),
            'summary_line': cloud_status.get('summary_line'),
            'warnings': cloud_status.get('warnings'),
            'layer1_checks': (cloud_status.get('layer1') or {}).get('checks'),
            'manifest_present': (cloud_status.get('layer2') or {}).get('present'),
            'verified_models': (cloud_status.get('layer2') or {}).get('verified_models'),
            'live': cloud_status.get('live'),
        },
        'capability_routing': capability_routing,
        'production_profile': production_profile,
        'optional_ai_packages': optional,
        'instructions': instructions,
        'warnings': warnings,
        'status': 'ready' if ready else 'incomplete',
        'ready': ready,
        'license_profile': 'open_source_only (core); optional tools and weights use their respective licenses',
    }


def capabilities(query=None, live=False):
    """Describe verified open-source capabilities and optionally probe live tool inventories."""
    caps = {
        'status': 'open_source_native',
        'constraints_removed': [
            'No 640x360/720p/320x180 resolution locks (supports 64..7680 width, 64..4320 height, 1..120fps)',
            'No 2s/4s/20s duration caps or single-track restrictions',
            'No discrete effect/grading/keyframe value whitelists',
            'No proprietary cloud cache, draft encryption, or version-requalification drift',
        ],
        'filmcraft': {
            'project_format': '.fcproj (plaintext JSON)',
            'editing': 'Multi-track V/A timeline, ripple/insert/overwrite, transitions (Cross Dissolve, wipes, etc.), speed/reverse, camera_motion AE Graph-Editor curve & cross-cut momentum compiler',
            'color_grading': 'Lumetri exposure/contrast/saturation/curves (Luma + RGB)/wheels/HSL/3D LUT',
            'blend_modes_and_effects': '26 blend modes, motion position/scale/rotation/opacity/interpolation, 90+ effects',
            'text_and_captions': 'Graphical text and highlights, native subtitle tracks, caption review and per-track SRT/WebVTT/TTML delivery via caption-export',
            'audio_and_interchange': 'Multi-track volume/keyframes/EBU R128 loudness, OTIO / FCPXML / FCP7 XML / AAF / EDL',
            'export': 'H.264/HEVC/ProRes/AAC, optional GPU & NVENC hardware encoding',
        },
        'effectcraft': {
            'project_format': '.ecproj (plaintext JSON)',
            'features': '308 effects, 9 layer styles, shape/solid/text/footage layers, CJK fonts, text animators, masks, expressions, 3D camera/lights, motion blur, timeRemap & footage timing, AE-style JS scripting',
            'overlay_recipes': sorted(overlay_recipes.RECIPES),
            'project_reuse': 'Select a saved .ecproj composition for transparent preview, overlay rendering and timeline compilation; declare track mattes between named layers',
            'alpha_overlay_export': 'ProRes 4444 RGBA (.mov, yuva444p12le) -> direct composite onto FilmCraft V2+',
            'caveat': 'WebM VP9 default CLI export drops alpha; ProRes 4444 (.mov) is locked as the verified alpha interchange',
        },
        'hyperframes': {
            'license': 'Apache-2.0',
            'available': runtime_paths.discover_hyperframes_cli() is not None,
            'recipes': sorted(hyperframes_backend.RECIPES),
            'catalog_operation': 'hyperframes-catalog',
            'supports_custom_html': True,
            'supports_live_video_containers': True,
            'alpha_overlay_export': 'ProRes 4444 RGBA (.mov, yuva444p12le) -> direct composite onto FilmCraft V2+',
            'caveat': 'Supports 10 built-in offline recipes + 448+ official HyperFrames catalog blocks/components (via hyperframes-catalog) + custom HTML/GSAP/Shader/3D compositions (set backend="hyperframes" in overlays[] or render-overlay spec); requires Node.js >=22.19 + local Chromium/Chrome.',
        },
        'blender': (lambda st: {
            'license': st['license'],
            'available': st['available'],
            'compatible_5_2_plus': st['compatible_5_2_plus'],
            'version': st['version'],
            'skills_dir': st['skills_dir'],
            'skills_count': st['skills_count'],
            'hdri_presets': sorted(blender_backend.HDRI_PRESETS),
            'supports_glb_bridge': True,
            'alpha_overlay_export': 'ProRes 4444 RGBA (.mov, yuva444p12le) -> direct composite onto FilmCraft V2+',
            'caveat': 'Requires Blender 5.2 LTS+; runs headless via openedit blender (status/skills/read-skill/exec/render/render-glb) or overlays[].backend="blender" with EL4CTEO/blender-skills loaded on demand from OpenEditTools.',
        })(blender_backend.probe_status(probe_gpu=False)),
        'mesh_avatar': (lambda ma: {
            'license': 'MIT (Mesh Avatar Studio runtime)',
            'configured': ma['configured'],
            'available': ma['available'],
            'studio_path': ma['studio_path'],
            'features': 'True 2D layered mesh Live2D rigging (split eyes/lashes + skin inpaint, 4-node root-locked damped spring hair chains, neck-pivot 2.5D head turn, slow chest breathing)',
            'alpha_overlay_export': 'PNG RGBA or ProRes 4444 RGBA (.mov, yuva444p12le) at configurable width/height/fps -> direct composite onto FilmCraft V2+',
            'caveat': 'Intended for frontal / near-frontal transparent portraits; keep 90-degree pure side profiles as rigid cutouts with layer_motion_blur + light_wrap.',
        })(runtime_paths.discover_mesh_avatar_studio()),
        'offline_ai_and_media': [
            'mesh-avatar (Mesh Avatar Studio WebGL2: true 2D layered mesh Live2D blink/hair spring physics/breathing/2.5D head turn -> PNG RGBA or ProRes 4444 .mov)',
            'music-structure (Beat This! ONNX / allin1 CUDA / spectral: BPM, downbeats, drop points, phrase segments)',
            'sfx-search (LAION CLAP HTSAT ONNX / acoustic DSP: offline zero-shot local SFX search)',
            'interpolate (rife-ncnn-vulkan Vulkan slow-mo/interpolation & FFmpeg minterpolate + deband)',
            'depth (Video Depth Anything CUDA / Depth Anything V2 ONNX: depth maps, DoF bokeh, ProRes 4444 parallax layers)',
            'shot-search (Google SigLIP 2 ONNX / histogram: offline bilingual CN/EN natural-language video shot search)',
            'shader-fx (headless ModernGL OpenGL 3.3: 24 GL-Transitions MIT & 30 ISF shaders incl. luma_highlight/luma_shadow/organic_diagonal_wipe/crystal_prism_dissolve/anamorphic_whip/god_rays/glass_refraction/halftone_print/mirror_tile/light_wrap/layer_motion_blur/deep_glow/shutter_motion_blur/duotone_grade/color_pop/neon_strobe/dot_grid_backdrop/echo_chromatic_snap -> MP4 or ProRes 4444 .mov)',
            'auto-reframe (PySceneDetect + OpenCV YuNet face / saliency smooth pan -> editable 9:16 plan)',
            'rough-cut (one-command auto-cut -> faster-whisper -> clip-clamped/karaoke captions)',
            'audio-master (two-pass FFmpeg EBU R128 loudnorm + afir convolution reverb + sidechaincompress + clipping QC)',
            'sfx (procedural 8-type stereo 48kHz Foley/SFX bed + soft-knee limiter + BGM ducking keyframes)',
            'motion-analyze (NeuFlow v2 ONNX / OpenCV Farneback active-flow + OpenColorIO 2.6 AgX/ACES/OpenDRT/Oklab-MKL match_reference 3D .cube LUTs)',
            'auto-cut (Silero VAD ONNX + FFmpeg silencedetect rough cut, optional --gpu)',
            'matting (MatAnyone 2 temporal / RVM / BiRefNet / RMBG ONNX -> ProRes 4444 RGBA .mov, optional --gpu/--target-fps/--defringe/--clean-color-holes/--bottom-feather)',
            'sam2 (Meta SAM 2 Apache-2.0 point/box arbitrary-object video segmentation -> ProRes 4444 RGBA .mov + mask.mp4 + tracking.json)',
            'music-gen (ACE-Step 1.5 MIT commercial-ready royalty-free music generation via local CUDA venv or Google Colab GPU)',
            'beats / beat-apply (librosa)', 'transcribe (faster-whisper CPU/CUDA + optional WhisperX --align forced alignment & --diarize speaker labels)', 'separate (Demucs ONNX CPU/CUDA)',
            'denoise-audio (DeepFilterNet neural speech denoise + FFT fallback)', 'ducking', 'captions / karaoke', 'tracking / tracking-apply (OpenCV CSRT)',
            'reverse', 'practice-compare', 'inspect (--contact-sheet --analyze-framing shot_scale/aesthetic_score/rule_of_thirds_crop/trim_suggestion)', 'reference (editing_rhythm ASL/palette/shot_scale)', 'normalize-media (FFmpeg single & batch VFR/Hi10P -> CFR)',
            'audit (end-to-end project QA: overlap check, strict decode, EBU R128 loudness QC, visual_qc blowout/black/Oklab continuity/font glyph gate, pacing_qc, motion_qc 12fps frozen-span/cut-continuity telemetry, --motion-review 360p/12fps HUD + cut_strips.jpg + 1s/12f review_sheets, beat delta, contact sheet)',
        ],
    }
    if live:
        try:
            ec_cli = effectcraft_backend.find_cli()
            fc_cli = filmcraft_backend.find_cli()
            caps['live_probe'] = {
                'filmcraft_cli': fc_cli,
                'effectcraft_cli': ec_cli,
            }
            if query:
                import craft_rpc
                with craft_rpc.CraftMcpClient([fc_cli, 'mcp']) as fc:
                    caps['live_probe']['filmcraft_commands'] = fc.call_tool('command_list', {'filter': query})
                with craft_rpc.CraftMcpClient([ec_cli, 'mcp']) as ec:
                    caps['live_probe']['effectcraft_effects'] = ec.call_tool('list_effects', {'filter': query, 'compact': True})
                    caps['live_probe']['effectcraft_commands'] = ec.call_tool('list_commands', {'filter': query})
            else:
                report = upstream_guard.contract_check(skip_e2e=True)
                caps['live_probe']['contracts'] = {name: report[name] for name in ('filmcraft', 'effectcraft')}
        except (ValueError, RuntimeError) as exc:
            caps['live_probe_error'] = str(exc)
    return caps


def _plan_content_sha256(plan):
    import edit_review
    return edit_review.plan_content_sha256(plan)


def _safe_plan_decisions(plan, probes, plan_path):
    try:
        import edit_decisions
    except ImportError:
        return []
    try:
        return edit_decisions.for_plan(plan, probes, plan_path=plan_path)
    except (OSError, ValueError):
        return []


def _safe_creative_review(plan, probes, plan_path, *, build_dir=None, build_previews=None, is_draft=False, export_scale=None):
    try:
        import creative_review
        return creative_review.build_creative_review(
            plan, probes, plan_path=plan_path, build_dir=build_dir, build_previews=build_previews,
            profile_name=plan.get('style_profile'), is_draft=is_draft, export_scale=export_scale,
        )
    except Exception as exc:
        return {
            'schema': 'openedit.creative_review.v1',
            'status': 'degraded',
            'delivery_ready': False,
            'release_stage': 'blocked',
            'error': type(exc).__name__,
            'hard_blockers': [f'creative_review 降级失败：{type(exc).__name__}'],
        }


def build(
    plan_path,
    out_dir,
    *,
    export_path=None,
    preview_times=None,
    hardware_encoding='off',
    export_scale=None,
    draft=False,
    export_otio=None,
    export_fcpxml=None,
    use_overlay_cache=True,
):
    plan, probes, warnings = core.validate_plan(plan_path)
    plan_sha256 = _plan_content_sha256(plan)
    plan_decisions = _safe_plan_decisions(plan, probes, plan_path)
    report = filmcraft_backend.build_project(
        plan,
        out_dir,
        probes=probes,
        preview_times=preview_times,
        export_path=export_path,
        hardware_encoding=hardware_encoding,
        export_scale=export_scale,
        draft=draft,
        export_otio=export_otio,
        export_fcpxml=export_fcpxml,
        use_overlay_cache=use_overlay_cache,
    )
    report['plan_sha256'] = plan_sha256
    report['edit_decisions'] = plan_decisions
    exp_scale = (report.get('export') or {}).get('scale') if isinstance(report.get('export'), dict) else export_scale
    cr = _safe_creative_review(
        plan, probes, plan_path, build_dir=Path(out_dir).resolve(), build_previews=report.get('previews'),
        is_draft=bool(draft), export_scale=exp_scale,
    )
    if cr is not None:
        report['creative_review'] = cr
        report['delivery_ready'] = False
        report['release_stage'] = cr['release_stage']
    if warnings:
        report['warnings'] = warnings
    core.write_json(Path(out_dir).resolve() / 'build-report.json', report)
    return report


def _load_json_spec(arg_value):
    candidate = Path(arg_value)
    if candidate.is_file():
        return core.read_json(candidate)
    return json.loads(arg_value, parse_constant=core.reject_constant)


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)

    sub.add_parser('doctor', help='Diagnose local open-source FilmCraft, EffectCraft, FFmpeg, GPU, and AI deps')

    c_cap = sub.add_parser('capabilities', help='Describe open-source capabilities and optionally filter live commands')
    c_cap.add_argument('--query', help='Filter live FilmCraft commands, EffectCraft commands and effects')
    c_cap.add_argument('--live', action='store_true', help='Query live CLI/MCP backends')

    c_insp = sub.add_parser('inspect', help='Probe local media file/folder, extract sample frames, and optionally triage framing/contact sheet')
    c_insp.add_argument('--input', required=True)
    c_insp.add_argument('--out', required=True)
    c_insp.add_argument('--frames', type=int, default=3)
    c_insp.add_argument('--max-files', type=int, default=200)
    c_insp.add_argument('--contact-sheet', action='store_true', help='Generate tiled contact_sheet.jpg across probed clips')
    c_insp.add_argument('--analyze-framing', action='store_true', help='Detect YuNet face center/headroom, internal cuts, and subtitle hazards')

    c_ref = sub.add_parser('reference', help='Extract scene-change reference frames via FFmpeg or PySceneDetect')
    c_ref.add_argument('--input', required=True)
    c_ref.add_argument('--out', required=True)
    c_ref.add_argument('--start', type=float, default=0.0)
    c_ref.add_argument('--duration', type=float)
    c_ref.add_argument('--detector', choices=('ffmpeg', 'pyscenedetect', 'adaptive'), default='ffmpeg')
    c_ref.add_argument('--adaptive-threshold', type=float)
    c_ref.add_argument('--threshold', type=float, default=None)
    c_ref.add_argument('--content-threshold', type=float, default=None)
    c_ref.add_argument('--min-scene-seconds', type=float, default=None)
    c_ref.add_argument('--max-frames', type=int, default=24)

    c_norm = sub.add_parser('normalize-media', help='Normalize single file or batch folder of VFR/Hi10P media to CFR H.264/AAC or ProRes')
    c_norm.add_argument('--input', required=True)
    c_norm.add_argument('--out', required=True)
    c_norm.add_argument('--fps', type=float, default=30.0)
    c_norm.add_argument('--width', type=int)
    c_norm.add_argument('--height', type=int)
    c_norm.add_argument('--codec', choices=('h264', 'prores'), default='h264')
    c_norm.add_argument('--crf', type=int, default=16)
    c_norm.add_argument('--force', action='store_true', help='Re-encode compliant CFR clips too in batch directory mode')
    c_norm.add_argument('--max-files', type=int, default=200, help='Maximum scanned video files in batch directory mode')

    c_val = sub.add_parser('validate', help='Validate an open edit-plan.json and probe media')
    c_val.add_argument('--plan', required=True)

    c_build = sub.add_parser('build', help='Compile edit-plan.json to EffectCraft overlays + FilmCraft .fcproj')
    c_build.add_argument('--plan', required=True)
    c_build.add_argument('--out', required=True)
    c_build.add_argument('--export', dest='export_path', help='Optional immediate final media export path')
    c_build.add_argument('--preview-times', type=float, nargs='+', help='Optional preview frame times in seconds')
    c_build.add_argument('--hardware-encoding', choices=('off', 'auto'), default='off')
    c_build.add_argument('--export-scale', type=float, default=None, help='Optional export resolution scale in [0.1, 1.0]')
    c_build.add_argument('--draft', action='store_true', help='Fast half-resolution/draft build for quick iteration')
    c_build.add_argument('--export-otio', help='Optional OTIO interchange output path')
    c_build.add_argument('--export-fcpxml', help='Optional FCPXML interchange output path')
    c_build.add_argument('--no-overlay-cache', action='store_true', help='Disable EffectCraft overlay cache')

    c_prev = sub.add_parser('preview', help='Render PNG review frames from a saved FilmCraft sequence or EffectCraft composition')
    c_prev.add_argument('--project', required=True)
    c_prev.add_argument('--out', required=True)
    c_prev.add_argument('--times', type=float, nargs='+', required=True)
    c_prev.add_argument('--max-side', type=int, default=0)
    c_prev.add_argument('--comp', help='EffectCraft composition name (default active composition)')

    c_exp = sub.add_parser('export', help='Export an existing .fcproj and run strict FFmpeg decode verification')
    c_exp.add_argument('--project', required=True)
    c_exp.add_argument('--out', required=True)
    c_exp.add_argument('--format', dest='fmt', choices=('h264', 'hevc', 'prores', 'wav', 'aac'), default='h264')
    c_exp.add_argument('--crf', type=int, default=None)
    c_exp.add_argument('--hardware-encoding', choices=('off', 'auto'), default='off')
    c_exp.add_argument('--gpu-rendering', choices=('auto', 'off'), default='auto')
    c_exp.add_argument('--scale', type=float, default=None, help='Optional export resolution scale in [0.1, 1.0]')
    c_exp.add_argument('--draft', action='store_true', help='Fast half-resolution draft export (scale=0.5, crf=28)')
    c_exp.add_argument('--no-burn-captions', action='store_true')
    c_exp.add_argument('--no-audio', action='store_true')

    c_ov = sub.add_parser('render-overlay', help='Build and verify a standalone EffectCraft ProRes 4444 RGBA overlay')
    c_ov.add_argument('--spec', required=True, help='JSON file path or inline JSON string')
    c_ov.add_argument('--out', required=True)
    c_ov.add_argument('--no-video', action='store_true')
    c_ov.add_argument('--preview-time', type=float, help='Time in seconds within the overlay for its RGBA preview')
    c_ov.add_argument('--gpu', action='store_true')
    c_ov.add_argument('--resolution', choices=('full', 'half', 'third', 'quarter'), default='full')
    c_ov.add_argument('--quality', choices=('best', 'draft'), default='best')
    c_ov.add_argument('--draft', action='store_true', help='Render fast half-resolution draft overlay')
    c_ov.add_argument('--no-cache', action='store_true', help='Disable content-addressed overlay cache')

    c_hf = sub.add_parser('hyperframes-catalog', help='Search or install official HyperFrames catalog blocks & components')
    c_hf.add_argument('--query', help='Search keywords')
    c_hf.add_argument('--tag', help='Filter by tag')
    c_hf.add_argument('--type', dest='item_type', choices=('block', 'component'), help='Filter by type')
    c_hf.add_argument('--limit', type=int, default=40, help='Maximum items to return')
    c_hf.add_argument('--add', nargs='+', help='Catalog block/component names or tags to install into --dir')
    c_hf.add_argument('--dir', help='Target HyperFrames project directory when using --add')
    c_hf.add_argument('--vars', help='Optional JSON string or file path of variables for --add')
    c_hf.add_argument('--force', action='store_true', help='Overwrite edited files when installing with --add')

    c_fce = sub.add_parser('filmcraft-exec', help='Direct JSON command escape hatch to FilmCraft engine')
    c_fce.add_argument('--commands', required=True, help='JSON array [{id, params}] or JSON file path')
    c_fce.add_argument('--project', help='Optional existing .fcproj to open')
    c_fce.add_argument('--save-as', help='Optional destination .fcproj path')

    c_ece = sub.add_parser('effectcraft-exec', help='Direct JSON/JSX escape hatch to EffectCraft engine')
    c_ece.add_argument('--commands', default='[]', help='JSON array [{command, params}] or JSON file path')
    c_ece.add_argument('--script', help='Optional AE-style JS script string or .jsx path')
    c_ece.add_argument('--project', help='Optional existing .ecproj to open')
    c_ece.add_argument('--save-as', help='Optional destination .ecproj path')

    c_cc = sub.add_parser('contract-check', help='Verify live Craft MCP contracts and micro E2E strict-decode build')
    c_cc.add_argument('--out', help='Optional new directory to retain regression build artifacts')
    c_cc.add_argument('--skip-e2e', action='store_true', help='Skip micro E2E render and check MCP contracts only')
    c_cc.add_argument('--inventory', action='store_true', help='Include the installed native tool and command catalogs')
    c_cc.add_argument('--report', help='Write the complete check and inventory to a new JSON file and return its path')

    c_uc = sub.add_parser('upstream-check', help='Review upstream component releases, model files and workbench compatibility')
    c_uc.add_argument('--components', nargs='+', choices=('craft', 'ffmpeg', 'hyperframes', 'scenes', 'gflow', 'colab', 'deepfilternet', 'models', 'cloud'), default=['craft'])
    c_uc.add_argument('--review-dir', help='Directory for persistent change assessments and validation receipts')
    c_uc.add_argument('--verify-pair', action='store_true', help='Stage official candidates and compare real renders in review directory')
    c_uc.add_argument('--state', help='Optional JSON state file for previously seen upstream tags')
    c_uc.add_argument('--save-state', action='store_true', help='Persist fetched upstream tags into --state')
    c_uc.add_argument('--timeout', type=int, default=15, help='HTTP timeout seconds (default 15)')

    c_uu = sub.add_parser('upstream-upgrade', help='Safely stage, verify, and promote passing upstream Craft releases')
    c_uu.add_argument('--review-dir', help='Use release review, old-project playback and decoded media comparison before activation')
    c_uu.add_argument('--rollback', action='store_true', help='Restore the previous verified pair and hold the reverted releases')
    c_uu.add_argument('--state', help='Optional JSON state file tracking verified/blocked releases')
    c_uu.add_argument('--tools-dir', help='Override OpenEditTools destination directory')
    c_uu.add_argument('--min-age-hours', type=int, default=0, help='Minimum release age in hours before upgrading')
    c_uu.add_argument('--keep-versions', type=int, default=2, help='Versions per tool to retain for rollback')
    c_uu.add_argument('--dry-run', action='store_true', help='Check eligibility without downloading or writing files')
    c_uu.add_argument('--retry-failed', action='store_true', help='Retry releases previously blocked by contract-check')
    c_uu.add_argument('--timeout', type=int, default=30, help='HTTP timeout seconds (default 30)')

    args = parser.parse_args(argv)
    exit_code = 0
    try:
        if args.action == 'doctor':
            result = doctor()
        elif args.action == 'capabilities':
            result = capabilities(query=args.query, live=args.live or bool(args.query))
        elif args.action == 'inspect':
            result = media_prep.inspect_media(
                args.input, args.out, frames=args.frames, max_files=args.max_files,
                contact_sheet=args.contact_sheet, analyze_framing=args.analyze_framing,
            )
        elif args.action == 'reference':
            result = media_prep.extract_reference(
                args.input, args.out, start=args.start, duration=args.duration,
                detector=args.detector, threshold=args.threshold,
                adaptive_threshold=args.adaptive_threshold,
                content_threshold=args.content_threshold, min_scene_seconds=args.min_scene_seconds,
                max_frames=args.max_frames,
            )
        elif args.action == 'normalize-media':
            result = media_prep.normalize_media(
                args.input, args.out, fps=args.fps, width=args.width, height=args.height,
                codec=args.codec, crf=args.crf, force=args.force, max_files=args.max_files,
            )
        elif args.action == 'validate':
            plan, probes, warnings = core.validate_plan(args.plan)
            cr = _safe_creative_review(plan, probes, args.plan)
            result = {'status': 'valid', 'name': plan['name'], 'canvas': plan['canvas'],
                      'clips': len(plan['clips']), 'audio': len(plan['audio']),
                      'captions': len(plan['captions']), 'overlays': len(plan['overlays']),
                      'probes': probes, 'warnings': warnings,
                      'edit_decisions': _safe_plan_decisions(plan, probes, args.plan),
                      'delivery_ready': False,
                      'release_stage': cr['release_stage'] if cr else 'review_only',
                      **({'creative_review': cr} if cr else {})}
        elif args.action == 'build':
            result = build(args.plan, args.out, export_path=args.export_path, preview_times=args.preview_times,
                           hardware_encoding=args.hardware_encoding, export_scale=args.export_scale, draft=args.draft,
                           export_otio=args.export_otio, export_fcpxml=args.export_fcpxml,
                           use_overlay_cache=not args.no_overlay_cache)
        elif args.action == 'preview':
            if Path(args.project).suffix.lower() == '.ecproj':
                result = effectcraft_backend.preview_project(args.project, args.out, args.times, max_side=args.max_side, comp=args.comp)
            elif args.comp is not None:
                raise ValueError('--comp requires an EffectCraft project')
            else:
                result = filmcraft_backend.preview_project(args.project, args.out, args.times, max_side=args.max_side)
        elif args.action == 'export':
            result = filmcraft_backend.export_project(args.project, args.out, fmt=args.fmt, crf=args.crf,
                                                      hardware_encoding=args.hardware_encoding,
                                                      burn_captions=not args.no_burn_captions, audio=not args.no_audio,
                                                      gpu_rendering=args.gpu_rendering, scale=args.scale, draft=args.draft)
        elif args.action == 'render-overlay':
            spec = _load_json_spec(args.spec)
            if not isinstance(spec, dict):
                raise ValueError('render-overlay spec must be a JSON object')
            spec_cand = Path(args.spec)
            spec_base = spec_cand.resolve().parent if spec_cand.is_file() else Path.cwd()
            ov_backend = spec.get('backend', 'effectcraft')
            if args.preview_time is not None:
                core.number(args.preview_time, '--preview-time', 0)
                if 'duration' in spec and args.preview_time >= core.number(spec['duration'], 'overlay.duration', 0):
                    raise ValueError('--preview-time must be earlier than the overlay duration')
            if ov_backend not in ('effectcraft', 'hyperframes', 'blender'):
                raise ValueError('overlay.backend must be effectcraft, hyperframes, or blender')
            if ov_backend == 'hyperframes':
                for bad_key in sorted(blender_backend.BLENDER_ONLY_KEYS & set(spec)):
                    raise ValueError(f'overlay.{bad_key} is only supported with backend="blender"')
                result = hyperframes_backend.build_overlay(
                    spec, args.out, render_video=not args.no_video, gpu=args.gpu,
                    resolution=args.resolution, quality=args.quality, draft=args.draft,
                    use_cache=not args.no_cache, base_dir=spec_base, preview_time=args.preview_time,
                )
            elif ov_backend == 'blender':
                result = blender_backend.build_overlay(
                    spec, args.out, render_video=not args.no_video, gpu=args.gpu,
                    resolution=args.resolution, quality=args.quality, draft=args.draft,
                    use_cache=not args.no_cache, base_dir=spec_base, preview_time=args.preview_time,
                )
            else:
                for bad_key in sorted(hyperframes_backend.HYPERFRAMES_ONLY_KEYS & set(spec)):
                    raise ValueError(f'overlay.{bad_key} is only supported with backend="hyperframes"')
                for bad_key in sorted(blender_backend.BLENDER_ONLY_KEYS & set(spec)):
                    raise ValueError(f'overlay.{bad_key} is only supported with backend="blender"')
                result = effectcraft_backend.build_overlay(
                    spec, args.out, render_video=not args.no_video, gpu=args.gpu,
                    resolution=args.resolution, quality=args.quality, draft=args.draft,
                    use_cache=not args.no_cache, preview_time=args.preview_time, base_dir=spec_base,
                )
        elif args.action == 'hyperframes-catalog':
            if args.add:
                if not args.dir:
                    raise ValueError('--dir is required when using --add')
                result = hyperframes_backend.catalog_add(
                    args.add, args.dir, variables=args.vars, force=args.force,
                )
            else:
                result = hyperframes_backend.catalog_search(
                    query=args.query, tag=args.tag, item_type=args.item_type, limit=args.limit,
                )
        elif args.action == 'filmcraft-exec':
            cmds = _load_json_spec(args.commands)
            result = filmcraft_backend.exec_commands(cmds, project=args.project, save_as=args.save_as)
        elif args.action == 'effectcraft-exec':
            cmds = _load_json_spec(args.commands)
            script_code = Path(args.script).read_text(encoding='utf-8') if args.script and Path(args.script).is_file() else args.script
            result = effectcraft_backend.exec_commands(cmds, project=args.project, save_as=args.save_as, script=script_code)
        elif args.action == 'contract-check':
            report_path = Path(args.report).resolve() if args.report else None
            if report_path and (report_path.exists() or not report_path.parent.is_dir()):
                raise ValueError(f'Report must be a new file in an existing directory: {report_path}')
            result = upstream_guard.contract_check(out_dir=args.out, skip_e2e=args.skip_e2e, inventory=args.inventory)
            if result.get('status') != 'passed':
                exit_code = 1
            if report_path:
                from tempfile import TemporaryDirectory
                from resume_export import publish
                with TemporaryDirectory(dir=report_path.parent) as temp:
                    staged = Path(temp) / 'report.json'
                    staged.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
                    publish(staged, report_path)
                result = {'status': result['status'], 'report': str(report_path),
                          'e2e_status': result['e2e']['status'], 'e2e_error': result['e2e'].get('error')}
        elif args.action == 'upstream-check':
            if args.verify_pair and not args.review_dir:
                raise ValueError('--verify-pair requires --review-dir')
            if 'craft' in args.components:
                result = upstream_guard.upstream_check(state_path=args.state, save_state=args.save_state, timeout=args.timeout)
                if args.review_dir:
                    import craft_review
                    result['review'] = craft_review.review(result, args.review_dir, verify=args.verify_pair, timeout=args.timeout)
                if result.get('status') == 'failed' or (args.review_dir and result['review']['status'] != 'passed'):
                    exit_code = 1
            else:
                if args.verify_pair or args.state or args.save_state:
                    raise ValueError('--verify-pair, --state and --save-state require the craft component')
                result = {'status': 'ok'}
            groups = [name for name in args.components if name != 'craft']
            if groups:
                import component_review
                report = component_review.scan(groups, args.review_dir, args.timeout)
                result['component_review'] = report
                if report['status'] != 'passed':
                    result['status'] = 'failed'
                    exit_code = 1
        else:
            result = upstream_guard.upstream_upgrade(
                review_dir=args.review_dir, rollback=args.rollback,
                state_path=args.state,
                tools_dir=args.tools_dir,
                min_age_hours=args.min_age_hours,
                keep_versions=args.keep_versions,
                dry_run=args.dry_run,
                retry_failed=args.retry_failed,
                timeout=args.timeout,
            )
            if result.get('status') in ('failed', 'blocked', 'needs-review'):
                exit_code = 1
        core.emit(result)
        return exit_code
    except (ValueError, RuntimeError, OSError, KeyError, TypeError) as exc:
        core.emit({'status': 'failed', 'error': str(exc)})
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
