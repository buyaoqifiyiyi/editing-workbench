"""Tiered installer and readiness checker for OpenEdit external tools and offline AI models."""
import argparse
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from uuid import uuid4

import file_hash
import runtime_common
from openedit_engine import software_detection

TIERS = ('core', 'ai', 'full', 'gpu-heavy')
_TIER_RANK = {name: idx for idx, name in enumerate(TIERS)}
DEFAULT_HF_ENDPOINT = 'https://huggingface.co'
DEFAULT_TORCH_INDEX_URL = 'https://download.pytorch.org/whl/cu128'

_RIFE_URL = 'https://github.com/nihui/rife-ncnn-vulkan/releases/download/20221029/rife-ncnn-vulkan-20221029-windows.zip'
_RIFE_MACOS_URL = 'https://github.com/nihui/rife-ncnn-vulkan/releases/download/20221029/rife-ncnn-vulkan-20221029-macos.zip'
_RIFE_LINUX_URL = 'https://github.com/nihui/rife-ncnn-vulkan/releases/download/20221029/rife-ncnn-vulkan-20221029-ubuntu.zip'
_YUNET_URL = 'https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx'
_RVM_URL = 'https://github.com/PeterL1n/RobustVideoMatting/releases/download/v1.0.0/rvm_resnet50_fp32.onnx'
_MATANYONE2_URL = 'https://github.com/pq-yang/MatAnyone2/releases/download/v1.0.0/matanyone2.pth'
_DEEPFILTER_WIN_URL = 'https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/deep-filter-0.5.6-x86_64-pc-windows-msvc.exe'
_DEEPFILTER_MACOS_ARM64_URL = 'https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/deep-filter-0.5.6-aarch64-apple-darwin'
_DEEPFILTER_MACOS_X64_URL = 'https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/deep-filter-0.5.6-x86_64-apple-darwin'
_DEEPFILTER_LINUX_URL = 'https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/deep-filter-0.5.6-x86_64-unknown-linux-musl'

_ALLIN1_REPO = 'taejunkim/allinone'
_ALLIN1_REV = '379e5fd010b3fdd0ee8381ff8cbcfa51d70b5c19'
_ALLIN1_FOLDS = (
    'harmonix-fold0-0vra4ys2.pth',
    'harmonix-fold1-3ozjhtsj.pth',
    'harmonix-fold2-gmgo0nsy.pth',
    'harmonix-fold3-i92b7m8p.pth',
    'harmonix-fold4-1bql5qo0.pth',
    'harmonix-fold5-x4z5zeef.pth',
    'harmonix-fold6-x7t226rq.pth',
    'harmonix-fold7-qwwskhg6.pth',
)


def _hf_file(repo, remote_path, local_rel, *, sha256=None, size_bytes=None):
    spec = {'kind': 'hf', 'repo': repo, 'remote': remote_path, 'local': local_rel, 'sha256': sha256}
    if size_bytes is not None:
        spec['size_bytes'] = int(size_bytes)
    return spec


def _url_file(url, local_rel, *, sha256=None):
    return {'kind': 'url', 'url': url, 'local': local_rel, 'sha256': sha256}


CATALOG = (
    {
        'id': 'filmcraft',
        'tier': 'core',
        'kind': 'github_craft_release',
        'repo': 'storytold/filmcraft',
        'app_id': 'filmcraft',
        'version': software_detection.VERIFIED_BASELINES['filmcraft']['baseline'],
        'portable_sha256': {
            'x64': 'f30e9b77f48a443ad7a226b2a61e7eae12cb72a7cfa242213a768f46f6a14890',
            'arm64': '2b9a8466bf4b1710b3a3729a2426036050f550fac41f2a0481790a37a314484d',
            'macos-universal': '97580c16a9ec5f45ca2748fd5d59d689317f947a4776b17a7e236401db877b75',
            'linux-x64': '899e882e0b09ecbb7f3903b3babc61e774fb9c517074e3f0c47afb1b91b9a172',
            'linux-arm64': '1d4904136260dc566dc7335a7d7f2c101ba52f455aca1e43f45c2651dc296432',
        },
        'license': 'MIT OR Apache-2.0',
        'size_mb': 214,
        'description': 'ArtCraft FilmCraft multitrack timeline, Lumetri grading, captions, and MP4/OTIO/FCPXML exporter.',
    },
    {
        'id': 'effectcraft',
        'tier': 'core',
        'kind': 'github_craft_release',
        'repo': 'storytold/effectcraft',
        'app_id': 'effectcraft',
        'version': software_detection.VERIFIED_BASELINES['effectcraft']['baseline'],
        'portable_sha256': {
            'x64': '304bb6a717a4776baaa6aebe8356d669fae64ba3e029f831bec70584c08bcb23',
            'arm64': '888bed2ac19c6301531060c3c8d4c932f97a7f34e7bfb7b5f90729a723397a8b',
            'macos-universal': 'b09123f6c7e2e2a1fcc43ce07b43ea93b2a79948e531b61f0f531d587a1c49d6',
            'linux-x64': 'dc9374a70cc151a4a00ceea2dbfa0e90181c6fa89d74d111890794a62c0cb285',
            'linux-arm64': '68d91e20820680220d8d4a90dbd1f7d54fbe3a2b7387e457b4aa7b22baec42d4',
        },
        'license': 'MIT OR Apache-2.0',
        'size_mb': 216,
        'description': 'ArtCraft EffectCraft motion graphics, 308 VFX, and ProRes 4444 alpha overlay renderer.',
    },
    {
        'id': 'ffmpeg',
        'tier': 'core',
        'kind': 'system_ffmpeg',
        'license': 'LGPL / GPL',
        'size_mb': 120,
        'description': 'System FFmpeg and FFprobe binaries used for media inspection, CFR transcoding, audio master, and strict decode.',
    },
    {
        'id': 'rife',
        'tier': 'ai',
        'kind': 'zip_bundle',
        'url': _RIFE_URL,
        'urls_by_platform': {'darwin': _RIFE_MACOS_URL, 'linux': _RIFE_LINUX_URL},
        'target_dir': 'rife-ncnn-vulkan',
        'exe': 'rife-ncnn-vulkan.exe' if os.name == 'nt' else 'rife-ncnn-vulkan',
        'license': 'MIT',
        'size_mb': 448,
        'display_name': 'RIFE 补帧',
        'hw_req': '8G 内存 + 4G 显存',
        'plain_func': '丝滑慢动作、把视频补到高帧率',
        'min_ram_gb': 8,
        'min_vram_gb': 3.5,
        'user_facing': True,
        'description': 'Vulkan RIFE optical-flow frame interpolation and slow-motion CLI.',
    },
    {
        'id': 'pyscenedetect',
        'tier': 'ai',
        'kind': 'pip_no_deps_target',
        'package': 'scenedetect==0.7.4',
        'target_subdir': 'optional/pyscenedetect-0.7.4',
        'license': 'BSD-3-Clause',
        'size_mb': 1,
        'user_facing': False,
        'description': 'Optional PySceneDetect cut detector installed without opencv-python to protect headless CSRT tracking.',
    },
    {
        'id': 'demucs',
        'tier': 'ai',
        'kind': 'files',
        'files': (
            _hf_file(
                'StemSplitio/htdemucs-onnx',
                'htdemucs_fp16weights.onnx',
                'models/demucs/htdemucs_fp16weights.onnx',
                sha256='d05c269d0178d2a72ad484b10b11dd370193fc923201c3b27a99f848745db70a',
                size_bytes=165612636,
            ),
        ),
        'license': 'MIT',
        'size_mb': 158,
        'display_name': 'Demucs 人声分轨',
        'hw_req': '8G 内存 + 2G 显存（核显可跑）',
        'plain_func': '把人声、鼓点、伴奏干净拆开',
        'min_ram_gb': 8,
        'min_vram_gb': 0,
        'user_facing': True,
        'description': 'Hybrid Transformer Demucs ONNX weights for 4-stem vocal/accompaniment separation.',
    },
    {
        'id': 'whisper',
        'tier': 'ai',
        'kind': 'files',
        'files': (
            _hf_file('deepdml/faster-whisper-large-v3-turbo-ct2', 'config.json', 'models/faster-whisper-large-v3-turbo/config.json'),
            _hf_file(
                'deepdml/faster-whisper-large-v3-turbo-ct2',
                'model.bin',
                'models/faster-whisper-large-v3-turbo/model.bin',
                sha256='e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da',
                size_bytes=1617884929,
            ),
            _hf_file('deepdml/faster-whisper-large-v3-turbo-ct2', 'preprocessor_config.json', 'models/faster-whisper-large-v3-turbo/preprocessor_config.json'),
            _hf_file('deepdml/faster-whisper-large-v3-turbo-ct2', 'tokenizer.json', 'models/faster-whisper-large-v3-turbo/tokenizer.json'),
            _hf_file('deepdml/faster-whisper-large-v3-turbo-ct2', 'vocabulary.json', 'models/faster-whisper-large-v3-turbo/vocabulary.json'),
        ),
        'legacy_paths': (
            'models/faster-whisper-base',
            'models/faster-whisper-tiny',
            'models/faster-whisper-small',
        ),
        'license': 'MIT',
        'size_mb': 1547,
        'display_name': 'Whisper large-v3-turbo',
        'hw_req': '16G 内存 + 4G 显存',
        'plain_func': '高精度听写字幕、自动对齐时间轴',
        'min_ram_gb': 12,
        'min_vram_gb': 4.0,
        'user_facing': True,
        'description': 'Full-strength CTranslate2 faster-whisper-large-v3-turbo weights for high-accuracy offline ASR.',
    },
    {
        'id': 'vad',
        'tier': 'ai',
        'kind': 'files',
        'files': (
            _hf_file(
                'onnx-community/silero-vad',
                'onnx/model.onnx',
                'models/vad/silero_vad.onnx',
                sha256='a4a068cd6cf1ea8355b84327595838ca748ec29a25bc91fc82e6c299ccdc5808',
                size_bytes=2243022,
            ),
        ),
        'license': 'MIT',
        'size_mb': 2,
        'display_name': 'Silero VAD',
        'hw_req': '8G 内存（无需独显）',
        'plain_func': '自动找说话停顿和静音，一键剪气口',
        'min_ram_gb': 8,
        'min_vram_gb': 0,
        'user_facing': True,
        'description': 'Silero VAD ONNX model for auto-cut silence removal.',
    },
    {
        'id': 'face',
        'tier': 'ai',
        'kind': 'files',
        'files': (_url_file(_YUNET_URL, 'models/face/face_detection_yunet_2023mar.onnx'),),
        'license': 'MIT',
        'size_mb': 1,
        'display_name': 'YuNet 人脸追踪',
        'hw_req': '8G 内存（无需独显）',
        'plain_func': '横屏改竖屏时自动居中跟拍人脸',
        'min_ram_gb': 8,
        'min_vram_gb': 0,
        'user_facing': True,
        'description': 'OpenCV Zoo YuNet ONNX face detector for vertical Auto-Reframe tracking.',
    },
    {
        'id': 'birefnet',
        'tier': 'ai',
        'kind': 'files',
        'files': (
            _hf_file(
                'onnx-community/BiRefNet-ONNX',
                'onnx/model_fp16.onnx',
                'models/matting/birefnet_fp16.onnx',
                sha256='3654c741eb80bd926ada8fed1713b506ccf8d30eb1f6487e87eb9f234f33df09',
                size_bytes=489666272,
            ),
        ),
        'legacy_paths': (
            'models/matting/birefnet_lite.onnx',
            'models/matting/birefnet_lite_fp16.onnx',
        ),
        'license': 'MIT',
        'size_mb': 467,
        'display_name': 'BiRefNet 满血版',
        'hw_req': '16G 内存 + 6G 显存',
        'plain_func': '无绿幕抠人像、抠商品、做前后景分层',
        'min_ram_gb': 12,
        'min_vram_gb': 5.5,
        'user_facing': True,
        'description': 'Full-strength 1024px BiRefNet FP16 ONNX weights for commercial-safe matting.',
    },
    {
        'id': 'rvm',
        'tier': 'ai',
        'kind': 'files',
        'files': (_url_file(_RVM_URL, 'models/matting/rvm/rvm_resnet50_fp32.onnx'),),
        'license': 'GPL-3.0',
        'size_mb': 103,
        'display_name': 'RVM 视频人像抠图',
        'hw_req': '8G 内存 + 4G 显存',
        'plain_func': '连续画面抠人像，动态边缘更稳不闪',
        'min_ram_gb': 8,
        'min_vram_gb': 3.5,
        'user_facing': True,
        'description': 'RobustVideoMatting ONNX recurrent portrait matting weights.',
    },
    {
        'id': 'beat_this',
        'tier': 'ai',
        'kind': 'files',
        'files': (
            _hf_file(
                'nilsbc/beat-this-onnx', 'beat_this_final0.onnx', 'models/beats/beat_this_final0.onnx',
                sha256='a7e2c68b27f9db6a73416017f784ea8551a01373f4955a98db018827760c4a14',
                size_bytes=83162700,
            ),
            _hf_file(
                'nilsbc/beat-this-onnx', 'logmel.onnx', 'models/beats/logmel.onnx',
                sha256='f5afa499f5a42b05ea89a214561170cd4b76f92d67d3227f7c9833e8d79bbb43',
                size_bytes=4468830,
            ),
            _hf_file('nilsbc/beat-this-onnx', 'SHA256SUMS.txt', 'models/beats/SHA256SUMS.txt'),
        ),
        'license': 'MIT',
        'size_mb': 84,
        'display_name': 'Beat This 节拍识别',
        'hw_req': '8G 内存（无需独显）',
        'plain_func': '自动抓音乐重拍和鼓点来卡点切镜',
        'min_ram_gb': 8,
        'min_vram_gb': 0,
        'user_facing': True,
        'description': 'CP-JKU Beat This! ONNX beat and downbeat tracker.',
    },
    {
        'id': 'clap',
        'tier': 'ai',
        'kind': 'files',
        'files': (
            _hf_file('Xenova/clap-htsat-unfused', 'config.json', 'models/clap/config.json'),
            _hf_file('Xenova/clap-htsat-unfused', 'preprocessor_config.json', 'models/clap/preprocessor_config.json'),
            _hf_file('Xenova/clap-htsat-unfused', 'tokenizer.json', 'models/clap/tokenizer.json'),
            _hf_file(
                'Xenova/clap-htsat-unfused',
                'onnx/audio_model_fp16.onnx',
                'models/clap/onnx/audio_model_fp16.onnx',
                sha256='65963cfa5e903e0a8df475137252d618663df88ecf0b55a3fb327e6c1ca63a97',
                size_bytes=60414065,
            ),
            _hf_file(
                'Xenova/clap-htsat-unfused',
                'onnx/text_model_fp16.onnx',
                'models/clap/onnx/text_model_fp16.onnx',
                sha256='c1fd1e4cdd02acbcacaafe7a8e608dcfc8f84a00bfea3e2ca7df710957b4c3a5',
                size_bytes=251029088,
            ),
        ),
        'license': 'Apache-2.0',
        'size_mb': 299,
        'display_name': 'CLAP 音效搜索',
        'hw_req': '8G 内存 + 2G 显存（核显可跑）',
        'plain_func': '用大白话搜本地音效库',
        'min_ram_gb': 8,
        'min_vram_gb': 0,
        'user_facing': True,
        'description': 'LAION CLAP HTSAT FP16 ONNX models for semantic SFX search.',
    },
    {
        'id': 'flow',
        'tier': 'ai',
        'kind': 'files',
        'files': (
            _hf_file(
                'bukuroo/NeuFlowV2-ONNX',
                'neuflow_mixed.onnx',
                'models/flow/neuflow_mixed.onnx',
                sha256='7a07929423133f9267e33aec322873ef1dfcb17224020f30c794e569d353624d',
                size_bytes=42202229,
            ),
        ),
        'license': 'Apache-2.0',
        'size_mb': 40,
        'display_name': 'NeuFlow 光流分析',
        'hw_req': '8G 内存 + 2G 显存（核显可跑）',
        'plain_func': '分析镜头运动快慢，辅助切点和防抖',
        'min_ram_gb': 8,
        'min_vram_gb': 0,
        'user_facing': True,
        'description': 'NeuFlow v2 ONNX optical-flow estimator for shot motion analysis.',
    },
    {
        'id': 'depth',
        'tier': 'ai',
        'kind': 'files',
        'files': (
            _hf_file('onnx-community/depth-anything-v2-small', 'config.json', 'models/depth/depth-anything-v2-small/config.json'),
            _hf_file('onnx-community/depth-anything-v2-small', 'preprocessor_config.json', 'models/depth/depth-anything-v2-small/preprocessor_config.json'),
            _hf_file(
                'onnx-community/depth-anything-v2-small',
                'onnx/model_fp16.onnx',
                'models/depth/depth-anything-v2-small/onnx/model_fp16.onnx',
                sha256='2df6223f206b5164e21f664ace61dabeb9bb6a49b8b5a3e00510b4807d0f5b04',
                size_bytes=49642442,
            ),
        ),
        'license': 'Apache-2.0',
        'size_mb': 48,
        'display_name': 'Depth Anything V2',
        'hw_req': '8G 内存 + 2G 显存（核显可跑）',
        'plain_func': '算画面远近景深，做虚化和 2.5D 立体感',
        'min_ram_gb': 8,
        'min_vram_gb': 0,
        'user_facing': True,
        'description': 'Depth Anything V2 Small ONNX weights for DoF bokeh and 2.5D parallax.',
    },
    {
        'id': 'siglip2',
        'tier': 'ai',
        'kind': 'files',
        'files': (
            _hf_file('onnx-community/siglip2-so400m-patch16-384-ONNX', 'config.json', 'models/siglip2-so400m/config.json'),
            _hf_file('onnx-community/siglip2-so400m-patch16-384-ONNX', 'preprocessor_config.json', 'models/siglip2-so400m/preprocessor_config.json'),
            _hf_file('onnx-community/siglip2-so400m-patch16-384-ONNX', 'special_tokens_map.json', 'models/siglip2-so400m/special_tokens_map.json'),
            _hf_file('onnx-community/siglip2-so400m-patch16-384-ONNX', 'tokenizer_config.json', 'models/siglip2-so400m/tokenizer_config.json'),
            _hf_file(
                'onnx-community/siglip2-so400m-patch16-384-ONNX',
                'tokenizer.json',
                'models/siglip2-so400m/tokenizer.json',
                sha256='cb9140fae3ac5122c972d37adf83e1248471a38147ad76f8215c8872c6fd8322',
                size_bytes=34363039,
            ),
            _hf_file(
                'onnx-community/siglip2-so400m-patch16-384-ONNX',
                'onnx/text_model_fp16.onnx',
                'models/siglip2-so400m/onnx/text_model_fp16.onnx',
                sha256='6aed8a7f6fbfbbc1464e57ac7dc3582557bd9da8d7abe761163e2eaf7ad66994',
                size_bytes=1416135143,
            ),
            _hf_file(
                'onnx-community/siglip2-so400m-patch16-384-ONNX',
                'onnx/vision_model_fp16.onnx',
                'models/siglip2-so400m/onnx/vision_model_fp16.onnx',
                sha256='7a8059233d8076973f8f754b8bf588674baa3ac4982bd605bd1f25986e85096a',
                size_bytes=857096382,
            ),
        ),
        'legacy_paths': ('models/siglip2',),
        'license': 'Apache-2.0',
        'size_mb': 2201,
        'display_name': 'SigLIP 2 SO400M',
        'hw_req': '16G 内存 + 6G 显存',
        'plain_func': '直接用中文搜索素材里的画面镜头',
        'min_ram_gb': 12,
        'min_vram_gb': 5.5,
        'user_facing': True,
        'description': 'Full-strength Google SigLIP 2 SO400M (384px) ONNX encoders for bilingual shot search.',
    },
    {
        'id': 'deepfilternet',
        'tier': 'ai',
        'kind': 'platform_binary',
        'target_rel': 'deepfilternet/deep-filter.exe' if os.name == 'nt' else 'deepfilternet/deep-filter',
        'urls_by_platform': {
            'win32': _DEEPFILTER_WIN_URL,
            'darwin-arm64': _DEEPFILTER_MACOS_ARM64_URL,
            'darwin-x64': _DEEPFILTER_MACOS_X64_URL,
            'linux': _DEEPFILTER_LINUX_URL,
        },
        'license': 'MIT / Apache-2.0',
        'size_mb': 26,
        'display_name': 'DeepFilterNet 降噪',
        'hw_req': '8G 内存（无需独显）',
        'plain_func': '去掉口播里的环境杂音和电流声',
        'min_ram_gb': 8,
        'min_vram_gb': 0,
        'user_facing': True,
        'description': 'DeepFilterNet portable CLI for offline 48kHz neural speech denoising.',
    },
    {
        'id': 'hyperframes',
        'tier': 'full',
        'kind': 'npm_hyperframes',
        'packages': ('hyperframes@0.10.67', 'gsap@3.15.1'),
        'license': 'Apache-2.0',
        'size_mb': 112,
        'display_name': 'HyperFrames 动态排版',
        'hw_req': '16G 内存（无需独显）',
        'plain_func': '做数据图表动效、文字动画与透明叠层',
        'min_ram_gb': 12,
        'min_vram_gb': 0,
        'user_facing': True,
        'description': 'Headless HyperFrames + GSAP data-motion overlay backend (requires Node.js >=22.19 + Chrome/Edge).',
    },
    {
        'id': 'blender_skills',
        'tier': 'full',
        'kind': 'git_clone',
        'repo_url': 'https://github.com/EL4CTEO/blender-skills.git',
        'git_tag': 'v2.1.2',
        'pinned_revision': '04fbfe6f4e93a9c9df623144e4ba64e43645a58b',
        'target_dir': 'blender-skills',
        'license': 'MIT',
        'size_mb': 5,
        'display_name': 'Blender 3D 技能库',
        'hw_req': '16G 内存（3D 渲染建议独显）',
        'plain_func': '本机渲染 3D 产品镜头与立体场景',
        'min_ram_gb': 12,
        'min_vram_gb': 0,
        'user_facing': True,
        'description': '28 isolated EL4CTEO/blender-skills workflow modules for headless Blender 5.2+ 3D rendering.',
    },
    {
        'id': 'matanyone2_vendor',
        'tier': 'gpu-heavy',
        'kind': 'git_clone',
        'repo_url': 'https://github.com/pq-yang/MatAnyone2.git',
        'target_dir': 'vendors/MatAnyone2',
        'license': 'NTU S-Lab License 1.0 (non-commercial default)',
        'size_mb': 33,
        'user_facing': False,
        'description': 'MatAnyone 2 vendor source code for temporal-consistent video matting.',
    },
    {
        'id': 'matanyone2',
        'tier': 'gpu-heavy',
        'kind': 'files',
        'files': (_url_file(_MATANYONE2_URL, 'models/matting/matanyone2.pth'),),
        'auto_deps': ('matanyone2_vendor', 'torch_worker'),
        'license': 'NTU S-Lab License 1.0 (non-commercial default)',
        'size_mb': 135,
        'display_name': 'MatAnyone 2 精抠',
        'hw_req': '16G 内存 + 8G 显存',
        'plain_func': '复杂长镜头的精细抠像（边缘更稳）',
        'min_ram_gb': 16,
        'min_vram_gb': 7.5,
        'user_facing': True,
        'description': 'MatAnyone 2 temporal video matting checkpoint.',
    },
    {
        'id': 'video_depth_anything_vendor',
        'tier': 'gpu-heavy',
        'kind': 'git_clone',
        'repo_url': 'https://github.com/DepthAnything/Video-Depth-Anything.git',
        'target_dir': 'vendors/Video-Depth-Anything',
        'license': 'Apache-2.0',
        'size_mb': 16,
        'user_facing': False,
        'description': 'Video Depth Anything vendor source code for temporal video depth.',
    },
    {
        'id': 'depth_video',
        'tier': 'gpu-heavy',
        'kind': 'files',
        'files': (_hf_file('depth-anything/Video-Depth-Anything-Small', 'video_depth_anything_vits.pth', 'models/depth/video_depth_anything_vits.pth'),),
        'auto_deps': ('video_depth_anything_vendor', 'torch_worker'),
        'license': 'Apache-2.0',
        'size_mb': 111,
        'display_name': 'Video Depth 视频景深',
        'hw_req': '16G 内存 + 8G 显存',
        'plain_func': '连续画面不闪烁的稳定景深图',
        'min_ram_gb': 16,
        'min_vram_gb': 7.5,
        'user_facing': True,
        'description': 'Video Depth Anything Small temporal depth weights.',
    },
    {
        'id': 'allin1',
        'tier': 'gpu-heavy',
        'kind': 'files',
        'files': tuple(
            _hf_file(
                _ALLIN1_REPO,
                fn,
                f'models/allin1/hub/models--taejunkim--allinone/snapshots/{_ALLIN1_REV}/{fn}',
            )
            for fn in _ALLIN1_FOLDS
        ),
        'auto_deps': ('torch_worker',),
        'license': 'MIT',
        'size_mb': 11,
        'display_name': 'allin1 音乐段落分析',
        'hw_req': '16G 内存 + 8G 显存',
        'plain_func': '自动识别歌曲前奏、副歌和高潮段落',
        'min_ram_gb': 16,
        'min_vram_gb': 7.5,
        'user_facing': True,
        'description': 'allin1 music phrase structure analyzer checkpoints (harmonix-fold0..7).',
    },
    {
        'id': 'torch_worker',
        'tier': 'gpu-heavy',
        'kind': 'torch_venv',
        'venv_rel': 'venvs/matanyone2',
        'license': 'BSD-3-Clause / Apache-2.0 / MIT',
        'size_mb': 4950,
        'user_facing': False,
        'description': 'Isolated PyTorch CUDA worker venv for MatAnyone 2, Video Depth Anything, and allin1.',
    },
    {
        'id': 'acestep',
        'tier': 'gpu-heavy',
        'kind': 'acestep_venv',
        'venv_rel': 'venvs/acestep',
        'checkpoints_rel': 'vendors/ACE-Step-1.5/checkpoints',
        'license': 'MIT',
        'size_mb': 7200,
        'display_name': 'ACE-Step 1.5 原创配乐',
        'hw_req': '16G 内存 + 8G 显存（或 Colab）',
        'plain_func': '一键生成商用免费原创背景音乐',
        'min_ram_gb': 16,
        'min_vram_gb': 7.5,
        'user_facing': True,
        'description': 'Isolated ACE-Step 1.5 (MIT) local music generation venv (PyTorch 2.6 cu124/MPS + torchao==0.9.0) and MIT checkpoints.',
    },
)

CLOUD_EXCLUSIVE_MODELS = (
    {
        'id': 'cloud_sr',
        'display_name': 'SeedVR2 4K 超分',
        'hw_req': '需 Colab 云端（16G–80G 显存）',
        'plain_func': '把模糊/低分辨率视频和 AI 成片修复放大到 4K',
    },
    {
        'id': 'cloud_vace',
        'display_name': 'Wan-VACE 修复重绘',
        'hw_req': '需 Colab 云端（16G–80G 显存）',
        'plain_func': '局部消除穿帮、智能补全画面边缘、转场桥接',
    },
    {
        'id': 'cloud_3d',
        'display_name': 'TRELLIS 图生 3D',
        'hw_req': '需 Colab 云端（16G–80G 显存）',
        'plain_func': '把一张产品图直接生成带材质贴图的 3D 模型',
    },
    {
        'id': 'cloud_sam2',
        'display_name': 'SAM 2.1 物体点选追踪',
        'hw_req': '需 Colab 云端（16G–80G 显存）',
        'plain_func': '点选任意物体全程精准追踪抠像',
    },
    {
        'id': 'cloud_birefnet_hr',
        'display_name': 'BiRefNet HR 2K 超精抠',
        'hw_req': '需 Colab 云端（16G–80G 显存）',
        'plain_func': '发丝级 2048px 超高精度抠像',
    },
    {
        'id': 'cloud_vlm',
        'display_name': 'Qwen-VL AI 导演审片',
        'hw_req': '需 Colab 云端（16G–80G 显存）',
        'plain_func': '自动查成片物理穿帮、节奏观感并给修改建议',
    },
)

CATALOG_BY_ID = {entry['id']: entry for entry in CATALOG}
CRAFT_APPS = ('filmcraft', 'effectcraft')
CRAFT_RECEIPT = '.openedit-release.json'


def default_tools_dir():
    return (Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'OpenEditTools').resolve()


def default_engine_dir():
    return (Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'OpenEditEngine').resolve()


def normalize_hf_endpoint(endpoint=None):
    raw = endpoint if endpoint is not None else os.environ.get('HF_ENDPOINT')
    cleaned = str(raw or DEFAULT_HF_ENDPOINT).strip().rstrip('/')
    if not cleaned.startswith(('https://', 'http://')):
        raise ValueError(f'hf_endpoint must start with https:// or http://: {cleaned}')
    return cleaned


def resolve_download_url(file_spec, hf_endpoint):
    if file_spec['kind'] == 'url':
        return file_spec['url']
    if file_spec['kind'] == 'hf':
        return f"{hf_endpoint}/{file_spec['repo']}/resolve/main/{file_spec['remote']}"
    raise ValueError(f"Unsupported file_spec kind: {file_spec['kind']}")


def download_file(url, dest_path, *, expected_sha256=None, timeout=120, progress_label=None):
    """Stream download to a .part file, verify non-empty + optional SHA-256, and replace atomically."""
    dest = Path(dest_path).resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + '.part')
    if part.exists():
        part.unlink()
    expected_lower = expected_sha256.lower() if expected_sha256 else None
    req = urllib.request.Request(url, headers={'User-Agent': 'openedit-engine-bootstrap/1.0'})
    hasher = hashlib.sha256()
    total = 0
    try:
        with urllib.request.urlopen(req, timeout=int(timeout)) as resp, part.open('wb') as handle:
            headers = getattr(resp, 'headers', None)
            raw_len = headers.get('Content-Length') if headers is not None and hasattr(headers, 'get') else None
            try:
                expected_total = int(raw_len) if raw_len is not None and int(raw_len) > 0 else None
            except (TypeError, ValueError):
                expected_total = None
            started = time.monotonic()
            last_emit = started
            while True:
                chunk = resp.read(262144)
                if not chunk:
                    break
                hasher.update(chunk)
                handle.write(chunk)
                total += len(chunk)
                if progress_label:
                    now = time.monotonic()
                    if (now - last_emit) >= 1.5:
                        done_mb = total / 1048576.0
                        speed_mbs = done_mb / max(0.05, now - started)
                        if expected_total:
                            total_mb = expected_total / 1048576.0
                            pct = min(99, int((total * 100) / expected_total))
                            print(
                                f'[OpenEdit:progress] {progress_label} | {done_mb:.1f}/{total_mb:.1f} MB ({pct}%) | {speed_mbs:.1f} MB/s',
                                file=sys.stderr,
                                flush=True,
                            )
                        else:
                            print(
                                f'[OpenEdit:progress] {progress_label} | 已下载 {done_mb:.1f} MB | {speed_mbs:.1f} MB/s',
                                file=sys.stderr,
                                flush=True,
                            )
                        last_emit = now
        if total == 0:
            raise RuntimeError(f'Downloaded 0 bytes from {url}')
        actual = hasher.hexdigest().lower()
        if expected_lower and actual != expected_lower:
            raise RuntimeError(f'SHA-256 mismatch for {dest.name}: expected {expected_lower}, got {actual}')
        os.replace(part, dest)
        return {'path': str(dest), 'bytes': total, 'sha256': actual}
    except Exception:
        if part.exists():
            try:
                part.unlink()
            except OSError:
                pass
        raise


def _has_whisper_dir(models_dir, *, full_only=False):
    for parent in (models_dir, models_dir / 'whisper'):
        if not parent.is_dir():
            continue
        for child in sorted(parent.iterdir()):
            low = child.name.lower()
            if not child.is_dir() or 'whisper' not in low:
                continue
            if full_only and 'large-v3' not in low:
                continue
            if (child / 'model.bin').is_file():
                return child.resolve()
            snapshots = child / 'snapshots'
            if snapshots.is_dir():
                for snap in sorted(snapshots.iterdir()):
                    if snap.is_dir() and (snap / 'model.bin').is_file():
                        return child.resolve()
    return None


def detect_legacy_component(entry, tools_dir):
    """Return existing crippled/legacy model path for upgrade prompts when full model is missing."""
    tools_root = Path(tools_dir).resolve()
    new_paths = {
        (tools_root / f['local']).resolve()
        for f in entry.get('files', ())
        if isinstance(f, dict) and f.get('local')
    }
    for rel in entry.get('legacy_paths', ()):
        cand = (tools_root / rel).resolve()
        if not cand.is_relative_to(tools_root) or cand in new_paths:
            continue
        if cand.is_file() and cand.stat().st_size > 0:
            return str(cand)
        if cand.is_dir():
            if entry['id'] == 'whisper':
                if (cand / 'model.bin').is_file() and (cand / 'model.bin').stat().st_size > 0:
                    return str(cand)
            elif any(cand.rglob('*')):
                return str(cand)
    return None


def _system_ffmpeg_status():
    suffix = '.exe' if os.name == 'nt' else ''
    found = {}
    for tool_name in ('ffmpeg', 'ffprobe'):
        override = os.environ.get('OPENEDIT_' + tool_name.upper(), '').strip()
        cand = Path(os.path.expandvars(override)).expanduser().resolve() if override else None
        if cand and cand.is_file():
            found[tool_name] = str(cand)
        else:
            located = shutil.which(tool_name) or shutil.which(tool_name + suffix)
            if located and Path(located).is_file():
                found[tool_name] = str(Path(located).resolve())
    return found


def _refresh_windows_path():
    if os.name != 'nt':
        return
    try:
        import winreg
    except ImportError:
        return
    extra_dirs = []
    for root, subkey in (
        (winreg.HKEY_CURRENT_USER, r'Environment'),
        (winreg.HKEY_LOCAL_MACHINE, r'SYSTEM\CurrentControlSet\Control\Session Manager\Environment'),
    ):
        try:
            with winreg.OpenKey(root, subkey) as key:
                raw, _ = winreg.QueryValueEx(key, 'Path')
        except OSError:
            continue
        for part in str(raw or '').split(os.pathsep):
            expanded = os.path.expandvars(part).strip()
            if expanded and expanded not in extra_dirs:
                extra_dirs.append(expanded)
    if not extra_dirs:
        return
    current = [p for p in os.environ.get('PATH', '').split(os.pathsep) if p]
    seen = {os.path.normcase(os.path.normpath(p)) for p in current}
    for d in extra_dirs:
        norm = os.path.normcase(os.path.normpath(d))
        if norm not in seen:
            current.append(d)
            seen.add(norm)
    os.environ['PATH'] = os.pathsep.join(current)


def _try_install_system_ffmpeg(timeout=300):
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    if os.name == 'nt':
        winget = shutil.which('winget')
        if not winget:
            return None
        subprocess.run(
            [
                winget, 'install', '--id', 'Gyan.FFmpeg', '--exact', '--source', 'winget',
                '--scope', 'user', '--accept-package-agreements', '--accept-source-agreements',
            ],
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=timeout,
            check=False,
            creationflags=flags,
        )
        _refresh_windows_path()
        found = _system_ffmpeg_status()
        if 'ffmpeg' in found and 'ffprobe' in found:
            return found
        return None
    if sys.platform == 'darwin':
        brew = shutil.which('brew')
        if not brew:
            return None
        subprocess.run(
            [brew, 'install', 'ffmpeg'],
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=timeout,
            check=False,
        )
        found = _system_ffmpeg_status()
        if 'ffmpeg' in found and 'ffprobe' in found:
            return found
    return None


def _default_torch_index_url():
    return '' if sys.platform == 'darwin' else DEFAULT_TORCH_INDEX_URL


def _zip_bundle_url(entry):
    platform_urls = entry.get('urls_by_platform') or {}
    if sys.platform in platform_urls:
        return platform_urls[sys.platform]
    if sys.platform.startswith('linux') and 'linux' in platform_urls:
        return platform_urls['linux']
    return entry['url']


def _platform_binary_url(entry):
    platform_urls = entry.get('urls_by_platform') or {}
    if sys.platform == 'darwin':
        arch = 'arm64' if platform.machine().lower() in ('arm64', 'aarch64') else 'x64'
        return platform_urls[f'darwin-{arch}']
    if sys.platform.startswith('linux'):
        return platform_urls['linux']
    return platform_urls['win32']


def _craft_archive(entry):
    if sys.platform == 'darwin':
        filename = f"{entry['app_id']}-cli-{entry['version']}-macos-universal.zip"
        return filename, entry['portable_sha256']['macos-universal']
    if sys.platform.startswith('linux'):
        is_arm64 = platform.machine().lower() in ('arm64', 'aarch64')
        arch = 'aarch64' if is_arm64 else 'x86_64'
        key = 'linux-arm64' if is_arm64 else 'linux-x64'
        digest = (entry.get('portable_sha256') or {}).get(key)
        if not digest:
            raise ValueError(f"Missing pinned Linux SHA-256 ({key}) for {entry['app_id']} {entry['version']}")
        filename = f"{entry['app_id']}-{entry['version']}-linux-{arch}.tar.gz"
        return filename, digest
    arch = 'arm64' if platform.machine().lower() in ('arm64', 'aarch64') else 'x64'
    filename = f"{entry['app_id']}-{entry['version']}-windows-{arch}-portable.zip"
    return filename, entry['portable_sha256'][arch]


def _extract_craft_archive(archive_path, extract_dir):
    import upstream_guard

    name_low = Path(archive_path).name.lower()
    if name_low.endswith(('.tar.gz', '.tgz')):
        dest_root = Path(extract_dir).resolve()
        dest_root.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archive_path, 'r:gz') as tf:
            for member in tf.getmembers():
                if member.issym() or member.islnk():
                    raise RuntimeError(f'压缩包包含非法符号链接: {member.name}')
                if not member.name or member.name.startswith(('/', '\\')) or Path(member.name).drive:
                    raise RuntimeError(f'压缩包包含非法绝对路径: {member.name}')
                target = (dest_root / member.name).resolve()
                if target != dest_root and not target.is_relative_to(dest_root):
                    raise RuntimeError(f'压缩包存在路径穿越风险: {member.name}')
            tf.extractall(dest_root, filter='data')
        return
    upstream_guard._safe_extract_zip(archive_path, extract_dir)


def _cached_craft_cli(entry, tools_root, preferred=None):
    app_id = entry['app_id']
    _, digest = _craft_archive(entry)
    release_root = software_detection._workbench_craft_dir(tools_root, app_id)
    folders = sorted(release_root.glob(f"{entry['version']}-{digest[:16]}-*"))
    if preferred is not None:
        folders.sort(key=lambda folder: not preferred.is_relative_to(folder))
    for folder in folders:
        try:
            receipt = json.loads((folder / CRAFT_RECEIPT).read_text(encoding='utf-8'))
            if receipt['zip_sha256'] != digest:
                continue
            cli = software_detection._resolve_pair_cli(tools_root, app_id, receipt['cli'])
            if folder.resolve() == folder and cli.is_relative_to(folder) and file_hash.matches(cli, receipt['cli_sha256']):
                return cli
        except (KeyError, TypeError, ValueError, OSError):
            continue
    return None


def _verified_active_craft_cli(entry, tools_root, state=None):
    app_id = entry['app_id']
    tools_path = Path(tools_root).resolve()
    if state is None:
        try:
            state = software_detection._read_upstream_state(tools_path / 'upstream-state.json')
        except ValueError:
            return None, None
    pair = state.get('active_pair') if isinstance(state, dict) else None
    verified = state.get('verified_versions') if isinstance(state, dict) else None
    if not isinstance(pair, dict) or not isinstance(verified, dict):
        return None, None
    rel = pair.get(app_id)
    info = verified.get(app_id)
    if not isinstance(rel, str) or not rel.strip() or not isinstance(info, dict):
        return None, None
    if info.get('release_verified') is False:
        return None, None
    ver = info.get('version')
    zip_sha = info.get('zip_sha256')
    cli_sha = info.get('cli_sha256')
    if not all(isinstance(val, str) and val.strip() for val in (ver, zip_sha, cli_sha)):
        return None, None
    parsed_ver = software_detection.parse_semver(ver)
    pinned_ver = software_detection.parse_semver(entry['version'])
    if parsed_ver is None or pinned_ver is None or parsed_ver < pinned_ver:
        return None, None
    if parsed_ver == pinned_ver:
        try:
            _, expected_digest = _craft_archive(entry)
        except (KeyError, TypeError, ValueError):
            return None, None
        if zip_sha.strip().lower() != expected_digest.lower():
            return None, None
    try:
        cli = software_detection._resolve_pair_cli(tools_path, app_id, rel)
    except ValueError:
        return None, None
    if not file_hash.matches(cli, cli_sha):
        return None, None
    return cli, info


def detect_component(entry, tools_dir, engine_dir, *, preferred=None):
    """Check strictly within tools_dir / engine_dir (except ffmpeg system check) if component is present."""
    cid = entry['id']
    kind = entry['kind']
    if kind == 'github_craft_release':
        verified_cli, _ = _verified_active_craft_cli(entry, tools_dir)
        if verified_cli is not None:
            return True, str(verified_cli)
        cli = _cached_craft_cli(entry, tools_dir, preferred)
        return (cli is not None, str(cli) if cli else None)
    if kind == 'system_ffmpeg':
        found = _system_ffmpeg_status()
        if 'ffmpeg' in found and 'ffprobe' in found:
            return True, found['ffmpeg']
        return False, None
    if kind == 'zip_bundle':
        exe_name = entry['exe']
        for folder in sorted(tools_dir.glob(f"{entry['target_dir']}*"), reverse=True):
            if folder.is_dir():
                direct = folder / exe_name
                if direct.is_file():
                    return True, str(direct.resolve())
                for hit in sorted(folder.rglob(exe_name)):
                    if hit.is_file():
                        return True, str(hit.resolve())
        return False, None
    if kind == 'pip_no_deps_target':
        opt_dir = engine_dir / entry['target_subdir']
        init_py = opt_dir / 'scenedetect' / '__init__.py'
        return (init_py.is_file(), str(init_py.resolve()) if init_py.is_file() else None)
    if cid == 'whisper':
        hit = _has_whisper_dir(tools_dir / 'models', full_only=True)
        return (hit is not None, str(hit) if hit else None)
    if cid == 'allin1':
        allin1_dir = tools_dir / 'models' / 'allin1'
        if allin1_dir.is_dir():
            hits = sorted(allin1_dir.rglob('harmonix-fold0*.pth'))
            if hits:
                return True, str(hits[0].resolve())
        return False, None
    if kind == 'files':
        paths = [tools_dir / f['local'] for f in entry['files']]
        ok = all(p.is_file() and p.stat().st_size > 0 for p in paths)
        return ok, (str(paths[0].resolve()) if ok else None)
    if kind == 'npm_hyperframes':
        hf_root = tools_dir / 'hyperframes'
        mjs = hf_root / 'node_modules' / 'hyperframes' / 'bin' / 'hyperframes.mjs'
        gsap = hf_root / 'node_modules' / 'gsap' / 'dist' / 'gsap.min.js'
        ok = mjs.is_file() and gsap.is_file()
        return ok, (str(mjs.resolve()) if ok else None)
    if kind == 'git_clone':
        dst = tools_dir / entry['target_dir']
        has_py = dst.is_dir() and any(dst.iterdir())
        return has_py, (str(dst.resolve()) if has_py else None)
    if kind == 'torch_venv':
        for name in ('matanyone2', 'music_ai'):
            for rel in ('Scripts/python.exe', 'bin/python'):
                cand = tools_dir / 'venvs' / name / rel
                if cand.is_file():
                    return True, str(cand.resolve())
        return False, None
    if kind == 'platform_binary':
        dest = tools_dir / entry['target_rel']
        ok = dest.is_file() and dest.stat().st_size > 0
        return ok, (str(dest.resolve()) if ok else None)
    if kind == 'acestep_venv':
        rel = 'Scripts/python.exe' if os.name == 'nt' else 'bin/python'
        py_cand = tools_dir / entry['venv_rel'] / rel
        if not py_cand.is_file():
            for alt_rel in ('Scripts/python.exe', 'bin/python'):
                alt = tools_dir / entry['venv_rel'] / alt_rel
                if alt.is_file():
                    py_cand = alt
                    break
        ckpt_dir = tools_dir / entry['checkpoints_rel']
        ckpts_ok = all((ckpt_dir / name).is_dir() for name in ('acestep-v15-turbo', 'vae', 'Qwen3-Embedding-0.6B'))
        ok = py_cand.is_file() and ckpts_ok
        return ok, (str(py_cand.resolve()) if ok else None)
    raise ValueError(f'Unknown catalog kind: {kind}')


def select_components(*, tier='ai', only=None):
    if tier not in _TIER_RANK:
        raise ValueError(f'Unknown tier: {tier}; choose from {", ".join(TIERS)}')
    if only:
        unknown = [item for item in only if item not in CATALOG_BY_ID]
        if unknown:
            raise ValueError(f'Unknown component(s): {", ".join(unknown)}; valid: {", ".join(CATALOG_BY_ID)}')
        wanted = set(only)
        return [entry for entry in CATALOG if entry['id'] in wanted]
    max_rank = _TIER_RANK[tier]
    return [entry for entry in CATALOG if _TIER_RANK[entry['tier']] <= max_rank]


def _install_craft_release(entry, tools_dir, *, keep_archives=False, timeout=120):
    import upstream_guard

    app_id = entry['app_id']
    version = entry['version']
    filename, expected_sha = _craft_archive(entry)
    url = f"https://github.com/{entry['repo']}/releases/download/v{version}/{filename}"
    release_root = software_detection._workbench_craft_dir(tools_dir, app_id)
    if release_root.resolve() != release_root:
        raise ValueError(f'Craft release directory redirects elsewhere: {release_root}')
    # Each extraction gets its own path so even --force cannot overwrite an
    # active installation or its rollback copy before the pair is committed.
    dest_dir = release_root / f'{version}-{expected_sha[:16]}-{uuid4().hex}'
    with tempfile.TemporaryDirectory(prefix=f'.bootstrap-{app_id}-', dir=tools_dir) as stage:
        stage_root = Path(stage)
        zip_path = stage_root / filename
        upstream_guard._download_verified_zip(url, zip_path, expected_sha, entry['repo'], timeout=timeout)
        extract_dir = stage_root / 'extracted'
        _extract_craft_archive(zip_path, extract_dir)
        staged_cli = Path(upstream_guard._find_staged_cli(extract_dir, app_id))
        if not staged_cli.stat().st_size:
            raise ValueError(f'Empty Craft CLI in {filename}')
        if os.name != 'nt':
            os.chmod(staged_cli, 0o755)
        cli = dest_dir / staged_cli.relative_to(extract_dir)
        runtime_common.write_json_atomic(extract_dir / CRAFT_RECEIPT, {
            'cli': cli.relative_to(tools_dir).as_posix(),
            'zip_sha256': expected_sha,
            'cli_sha256': file_hash.sha256(staged_cli),
        })
        if keep_archives:
            arch_dir = tools_dir / '_archives'
            arch_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(zip_path, arch_dir / filename)
        release_root.mkdir(exist_ok=True)
        extract_dir.rename(dest_dir)
    return {'action': 'installed', 'path': str(cli), 'version': version}


def _previous_craft_pair(tools_root, state):
    if 'active_pair' in state:
        pair = state['active_pair']
    else:
        pair = {}
        for app in CRAFT_APPS:
            cli = next((p for p in software_detection._legacy_craft_candidates(tools_root, app) if p.is_file()), None)
            if cli is None:
                return None
            pair[app] = cli.relative_to(tools_root).as_posix()
    try:
        paths = software_detection.resolve_active_pair(tools_root, pair)
    except ValueError:
        return None
    old_verified = state.get('verified_versions')
    verified = {}
    for app, cli in paths.items():
        info = old_verified.get(app) if isinstance(old_verified, dict) else None
        digest = file_hash.sha256(cli)
        version = software_detection._query_cli_version(cli)
        if not isinstance(info, dict) or info.get('version') != version:
            info = {'release_verified': False}
        if info.get('cli_sha256') not in (None, digest):
            return None
        verified[app] = dict(info, version=version, tag='v' + version, cli_sha256=digest)
    return pair, verified


def _activate_craft_release(tools_root, state_path, state, components, before_switch):
    craft = {item['id']: item for item in components if item['id'] in CRAFT_APPS}
    pair = {app: Path(craft[app]['path']).relative_to(tools_root).as_posix() for app in CRAFT_APPS}
    paths = software_detection.resolve_active_pair(tools_root, pair)
    old_pair = state.get('active_pair') if isinstance(state.get('active_pair'), dict) else {}
    verified = {}
    preserved_all = True
    for app, cli in paths.items():
        entry = CATALOG_BY_ID[app]
        existing_cli, existing_info = _verified_active_craft_cli(entry, tools_root, state)
        if existing_cli is not None and existing_cli == cli and old_pair.get(app) == pair[app]:
            verified[app] = dict(existing_info)
            continue
        preserved_all = False
        version = entry['version']
        _, digest = _craft_archive(entry)
        verified[app] = dict(version=version, tag='v' + version, zip_sha256=digest, cli_sha256=file_hash.sha256(cli))
    if preserved_all and old_pair == pair:
        if before_switch is not None:
            before_switch()
        return {app: str(path) for app, path in paths.items()}
    old_verified = state.get('verified_versions')
    same_release = state.get('workbench_release') is True and isinstance(old_verified, dict) and all(
        isinstance(old_verified.get(app), dict)
        and old_verified[app].get('zip_sha256') == verified[app]['zip_sha256']
        for app in CRAFT_APPS
    )
    updated = dict(state, schema_version=1, workbench_release=True, active_pair=pair, verified_versions=verified)
    if state.get('active_pair') != pair and not same_release:
        previous = _previous_craft_pair(tools_root, state)
        if previous:
            updated['previous_pair'], updated['previous_verified_versions'] = previous
    if before_switch is not None:
        before_switch()
    if updated != state:
        runtime_common.write_json_atomic(state_path, updated)
    return {app: str(path) for app, path in paths.items()}


def _install_zip_bundle(entry, tools_dir, *, keep_archives=False, timeout=120):
    import upstream_guard

    dest_dir = (tools_dir / entry['target_dir']).resolve()
    bundle_url = _zip_bundle_url(entry)
    display_label = entry.get('display_name') or entry['id']
    with tempfile.TemporaryDirectory(prefix=f"openedit-bootstrap-{entry['id']}-", dir=str(tools_dir)) as stage:
        stage_root = Path(stage)
        zip_name = Path(bundle_url.split('?')[0]).name
        zip_path = stage_root / zip_name
        download_file(bundle_url, zip_path, expected_sha256=entry.get('sha256'), timeout=timeout, progress_label=display_label)
        extract_dir = stage_root / 'extracted'
        upstream_guard._safe_extract_zip(zip_path, extract_dir)
        children = list(extract_dir.iterdir())
        source_dir = children[0] if len(children) == 1 and children[0].is_dir() else extract_dir
        if keep_archives:
            arch_dir = tools_dir / '_archives'
            arch_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(zip_path, arch_dir / zip_name)
        if dest_dir.exists():
            shutil.rmtree(dest_dir)
        shutil.move(str(source_dir), str(dest_dir))
    exe = dest_dir / entry['exe']
    if not exe.is_file():
        matches = list(dest_dir.rglob(entry['exe']))
        if not matches:
            raise RuntimeError(f"Expected binary {entry['exe']} not found after extracting {entry['id']}")
        exe = matches[0]
    if os.name != 'nt':
        os.chmod(exe, 0o755)
    return {'action': 'installed', 'path': str(exe.resolve())}


def _install_files(entry, tools_dir, hf_endpoint, *, force=False, timeout=120):
    tools_root = Path(tools_dir).resolve()
    downloaded = []
    new_paths = set()
    display = entry.get('display_name') or entry['id']
    multi = len(entry['files']) > 1
    for spec in entry['files']:
        dest = (tools_root / spec['local']).resolve()
        new_paths.add(dest)
        if not force and dest.is_file() and dest.stat().st_size > 0:
            downloaded.append({'path': str(dest), 'skipped': True})
            continue
        url = resolve_download_url(spec, hf_endpoint)
        progress_label = f'{display}（{dest.name}）' if multi else display
        downloaded.append(download_file(url, dest, expected_sha256=spec.get('sha256'), timeout=timeout, progress_label=progress_label))

    cleaned_legacy = []
    for rel in entry.get('legacy_paths', ()):
        cand = (tools_root / rel).resolve()
        if not cand.is_relative_to(tools_root) or cand in new_paths:
            continue
        if any(np == cand or np.is_relative_to(cand) for np in new_paths):
            continue
        try:
            if cand.is_file() or cand.is_symlink():
                cand.unlink()
                cleaned_legacy.append(str(cand))
            elif cand.is_dir():
                shutil.rmtree(cand)
                cleaned_legacy.append(str(cand))
        except OSError:
            pass
    out = {'action': 'installed', 'path': str((tools_root / entry['files'][0]['local']).resolve()), 'files': len(downloaded)}
    if cleaned_legacy:
        out['cleaned_legacy'] = cleaned_legacy
    return out


def _install_pyscenedetect(entry, engine_dir):
    target_dir = (engine_dir / entry['target_subdir']).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [sys.executable, '-m', 'pip', 'install', '--no-deps', '--upgrade', '--target', str(target_dir), entry['package']],
        check=True,
    )
    return {'action': 'installed', 'path': str(target_dir)}


def _install_npm_hyperframes(entry, tools_dir, *, env=None, ignore_scripts=False, capture_output=False, timeout=None):
    npm = shutil.which('npm.cmd') or shutil.which('npm')
    if not npm:
        raise RuntimeError('npm not found in PATH; install Node.js >=22.19 and re-run bootstrap --tier full')
    hf_dir = (tools_dir / 'hyperframes').resolve()
    hf_dir.mkdir(parents=True, exist_ok=True)
    pkg_json = hf_dir / 'package.json'
    if not pkg_json.is_file():
        pkg_json.write_text(json.dumps({'name': 'hyperframes', 'version': '1.0.0', 'private': True}, indent=2), encoding='utf-8')
    cmd = [npm, 'install', '--prefix', str(hf_dir), '--save-exact']
    if ignore_scripts:
        cmd.extend(['--ignore-scripts', '--no-audit', '--no-fund'])
    cmd.extend(entry['packages'])
    subprocess.run(
        cmd,
        env=env,
        capture_output=capture_output,
        text=capture_output,
        encoding='utf-8' if capture_output else None,
        errors='replace' if capture_output else None,
        timeout=timeout,
        check=True,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )
    return {'action': 'installed', 'path': str(hf_dir)}


def _rmtree_force(path):
    def _handle_err(func, p, _exc):
        os.chmod(p, 0o700)
        func(p)
    shutil.rmtree(path, onexc=_handle_err)


def _install_git_clone(entry, tools_dir):
    git = shutil.which('git')
    if not git:
        raise RuntimeError('git not found in PATH; install Git and re-run')
    dest = (tools_dir / entry['target_dir']).resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    git_tag = entry.get('git_tag')
    expected_rev = entry.get('pinned_revision')
    if not git_tag and not expected_rev:
        if dest.exists():
            _rmtree_force(dest)
        subprocess.run([git, 'clone', '--depth', '1', entry['repo_url'], str(dest)], check=True)
        return {'action': 'installed', 'path': str(dest)}

    stage_root = Path(tempfile.mkdtemp(prefix=f'.{dest.name}-stage-', dir=str(dest.parent)))
    backup = None
    try:
        stage = stage_root / dest.name
        clone_cmd = [git, 'clone', '--depth', '1']
        if git_tag:
            clone_cmd.extend(['--branch', git_tag])
        clone_cmd.extend([entry['repo_url'], str(stage)])
        subprocess.run(clone_cmd, check=True)
        if expected_rev:
            actual_rev = subprocess.run(
                [git, '-C', str(stage), 'rev-parse', 'HEAD'],
                capture_output=True, text=True, check=True,
            ).stdout.strip()
            if actual_rev != expected_rev:
                raise RuntimeError(
                    f"Git revision mismatch for {entry['id']}: expected {expected_rev}, got {actual_rev}"
                )
        if dest.exists():
            backup = dest.with_name(f'.{dest.name}.bak.{uuid4().hex[:8]}')
            dest.rename(backup)
        try:
            stage.rename(dest)
        except Exception:
            if backup is not None and backup.exists() and not dest.exists():
                backup.rename(dest)
            raise
        if backup is not None and backup.exists():
            _rmtree_force(backup)
    finally:
        if stage_root.exists():
            _rmtree_force(stage_root)
    return {'action': 'installed', 'path': str(dest)}


def _install_torch_venv(entry, tools_dir, torch_index_url):
    venv_dir = (tools_dir / entry['venv_rel']).resolve()
    py_exe = venv_dir / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    if not py_exe.is_file():
        venv_dir.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([sys.executable, '-m', 'venv', str(venv_dir)], check=True)
    torch_cmd = [str(py_exe), '-m', 'pip', 'install', 'torch', 'torchvision', 'torchaudio']
    if torch_index_url:
        torch_cmd.extend(['--index-url', torch_index_url])
    subprocess.run(torch_cmd, check=True)
    subprocess.run(
        [
            str(py_exe), '-m', 'pip', 'install',
            'hydra-core', 'omegaconf', 'einops', 'scipy', 'opencv-python-headless', 'huggingface-hub',
        ],
        check=True,
    )
    return {'action': 'installed', 'path': str(py_exe)}


def _install_platform_binary(entry, tools_dir, *, force=False, timeout=120):
    dest = (tools_dir / entry['target_rel']).resolve()
    if force or not dest.is_file() or dest.stat().st_size <= 0:
        download_file(
            _platform_binary_url(entry),
            dest,
            expected_sha256=entry.get('sha256'),
            timeout=timeout,
            progress_label=entry.get('display_name') or entry['id'],
        )
    if os.name != 'nt':
        os.chmod(dest, 0o755)
    return {'action': 'installed', 'path': str(dest)}


def _install_acestep_venv(entry, tools_dir, hf_endpoint, torch_index_url):
    venv_dir = (tools_dir / entry['venv_rel']).resolve()
    py_exe = venv_dir / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    if not py_exe.is_file():
        venv_dir.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([sys.executable, '-m', 'venv', str(venv_dir)], check=True)

    china_mirror = (
        'hf-mirror' in (hf_endpoint or '').lower()
        or 'modelscope' in (hf_endpoint or '').lower()
        or os.environ.get('OPENEDIT_CHINA_MIRROR') == '1'
    )
    pypi_args = ['-i', 'https://mirrors.aliyun.com/pypi/simple/'] if china_mirror else []

    if sys.platform == 'darwin':
        torch_cmd = [str(py_exe), '-m', 'pip', 'install', *pypi_args, 'torch==2.6.0', 'torchvision==0.21.0', 'torchaudio==2.6.0']
    else:
        idx_args = (
            ['-i', 'https://mirrors.aliyun.com/pypi/simple/', '--find-links', 'https://mirrors.aliyun.com/pytorch-wheels/cu124/']
            if china_mirror
            else ['--index-url', torch_index_url if (torch_index_url and torch_index_url != DEFAULT_TORCH_INDEX_URL) else 'https://download.pytorch.org/whl/cu124']
        )
        torch_cmd = [
            str(py_exe), '-m', 'pip', 'install', *idx_args,
            'torch==2.6.0+cu124', 'torchvision==0.21.0+cu124', 'torchaudio==2.6.0+cu124',
        ]
    subprocess.run(torch_cmd, check=True)
    # torchao==0.9.0 avoids torch 2.6 pytree.register_constant AttributeError in diffusers.
    subprocess.run([str(py_exe), '-m', 'pip', 'install', *pypi_args, 'torchao==0.9.0'], check=True)
    subprocess.run([str(py_exe), '-m', 'pip', 'install', *pypi_args, '--no-deps', 'ace-step15-fork'], check=True)
    subprocess.run(
        [
            str(py_exe), '-m', 'pip', 'install', *pypi_args,
            'accelerate>=1.12.0', 'diffusers', 'diskcache', 'einops>=0.8.1', 'loguru>=0.7.3',
            'matplotlib>=3.7.5', 'modelscope', 'numba>=0.63.1', 'scipy>=1.10.1', 'soundfile>=0.13.1',
            'transformers>=4.51.0,<4.58.0', 'vector-quantize-pytorch>=1.27.15', 'huggingface-hub',
        ],
        check=True,
    )

    ckpt_dir = (tools_dir / entry['checkpoints_rel']).resolve()
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    if not all((ckpt_dir / name).is_dir() for name in ('acestep-v15-turbo', 'vae', 'Qwen3-Embedding-0.6B')):
        dl_script = (
            'import os, sys\n'
            'from pathlib import Path\n'
            'ckpt_dir = sys.argv[1]\n'
            'use_ms = sys.argv[2] == "1"\n'
            'hf_ep = sys.argv[3]\n'
            'patterns = ["acestep-v15-turbo/**", "vae/**", "Qwen3-Embedding-0.6B/**", "config.json", "configuration.json"]\n'
            'if use_ms:\n'
            '    from modelscope import snapshot_download\n'
            '    snapshot_download("ACE-Step/Ace-Step1.5", local_dir=ckpt_dir, allow_patterns=patterns)\n'
            'else:\n'
            '    os.environ["HF_ENDPOINT"] = hf_ep\n'
            '    try:\n'
            '        from huggingface_hub import snapshot_download\n'
            '        snapshot_download("ACE-Step/Ace-Step1.5", local_dir=ckpt_dir, allow_patterns=patterns)\n'
            '    except Exception:\n'
            '        from modelscope import snapshot_download\n'
            '        snapshot_download("ACE-Step/Ace-Step1.5", local_dir=ckpt_dir, allow_patterns=patterns)\n'
        )
        subprocess.run([str(py_exe), '-c', dl_script, str(ckpt_dir), '1' if china_mirror else '0', hf_endpoint or DEFAULT_HF_ENDPOINT], check=True)
    # Placeholder marker enables 6GB VRAM DiT-only execution in AceStepHandler.check_main_model_exists.
    (ckpt_dir / 'acestep-5Hz-lm-1.7B').mkdir(parents=True, exist_ok=True)
    return {'action': 'installed', 'path': str(py_exe), 'checkpoints_dir': str(ckpt_dir)}


def run_bootstrap(*, tier='ai', only=None, tools_dir=None, engine_dir=None, hf_endpoint=None,
                  torch_index_url=None, dry_run=False, force=False,
                  keep_archives=False, timeout=120, _before_switch=None):
    resolved_torch_index = _default_torch_index_url() if torch_index_url is None else torch_index_url
    tools_root = (
        Path(os.path.expandvars(str(tools_dir))).expanduser().resolve()
        if tools_dir is not None else default_tools_dir()
    )
    engine_root = (
        Path(os.path.expandvars(str(engine_dir))).expanduser().resolve()
        if engine_dir is not None else default_engine_dir()
    )
    endpoint = normalize_hf_endpoint(hf_endpoint)
    selected = select_components(tier=tier, only=only)
    selected_craft = {entry['id'] for entry in selected if entry['kind'] == 'github_craft_release'}
    full_pair = selected_craft == set(CRAFT_APPS)
    state_path = tools_root / 'upstream-state.json'
    if not dry_run:
        tools_root.mkdir(parents=True, exist_ok=True)
        engine_root.mkdir(parents=True, exist_ok=True)

    summary = {'installed': 0, 'already_installed': 0, 'planned': 0, 'skipped': 0, 'failed': 0}
    items = []
    manual_hints = []

    def _run_install(state):
        try:
            active_paths = software_detection.resolve_active_pair(tools_root, state.get('active_pair'))
        except ValueError:
            active_paths = {}
        total = len(selected)
        for idx, entry in enumerate(selected, start=1):
            existing_cli, existing_info = (
                _verified_active_craft_cli(entry, tools_root, state if full_pair else None)
                if entry['id'] in selected_craft and not force
                else (None, None)
            )
            if existing_cli is not None:
                present, found_path = True, str(existing_cli)
            else:
                present, found_path = detect_component(entry, tools_root, engine_root, preferred=active_paths.get(entry['id']))
            rec = {
                'id': entry['id'],
                'tier': entry['tier'],
                'license': entry['license'],
                'approx_size_mb': entry['size_mb'],
            }
            if entry['id'] in selected_craft:
                rec['version'] = (
                    existing_info['version']
                    if present and not force and existing_info and existing_info.get('version')
                    else entry['version']
                )
            if present and not (force and entry['kind'] != 'system_ffmpeg'):
                rec.update(status='already_installed', path=found_path)
                summary['already_installed'] += 1
                items.append(rec)
                continue
            if entry['kind'] == 'system_ffmpeg':
                if dry_run:
                    install_hint = 'brew install ffmpeg' if sys.platform == 'darwin' else 'winget install Gyan.FFmpeg'
                    msg = f'Install FFmpeg & FFprobe (e.g. `{install_hint}`) or set OPENEDIT_FFMPEG/OPENEDIT_FFPROBE.'
                    manual_hints.append(msg)
                    rec.update(status='planned', hint=msg)
                    summary['planned'] += 1
                    items.append(rec)
                    continue
                print(f'[OpenEdit {idx}/{total}] 正在自动检查/安装 FFmpeg 与 FFprobe...', file=sys.stderr, flush=True)
                found_ff = None
                try:
                    found_ff = _try_install_system_ffmpeg(timeout=max(timeout, 300))
                except Exception:
                    found_ff = None
                if found_ff and 'ffmpeg' in found_ff and 'ffprobe' in found_ff:
                    rec.update(status='installed', path=found_ff['ffmpeg'])
                    summary['installed'] += 1
                    items.append(rec)
                    continue
                install_hint = 'brew install ffmpeg' if sys.platform == 'darwin' else 'winget install Gyan.FFmpeg'
                msg = f'Install FFmpeg & FFprobe (e.g. `{install_hint}`) or set OPENEDIT_FFMPEG/OPENEDIT_FFPROBE.'
                manual_hints.append(msg)
                rec.update(status='skipped', hint=msg)
                summary['skipped'] += 1
                items.append(rec)
                continue
            if dry_run:
                rec.update(status='planned', action='install')
                summary['planned'] += 1
                items.append(rec)
                continue
            label = entry.get('display_name') or entry['id']
            print(f'[OpenEdit {idx}/{total}] 正在下载/安装 {label} ({entry["id"]}, ~{entry["size_mb"]} MB)...', file=sys.stderr, flush=True)
            try:
                kind = entry['kind']
                if kind == 'github_craft_release':
                    res = _install_craft_release(entry, tools_root, keep_archives=keep_archives, timeout=timeout)
                elif kind == 'zip_bundle':
                    res = _install_zip_bundle(entry, tools_root, keep_archives=keep_archives, timeout=timeout)
                elif kind == 'files':
                    res = _install_files(entry, tools_root, endpoint, force=force, timeout=timeout)
                elif kind == 'pip_no_deps_target':
                    res = _install_pyscenedetect(entry, engine_root)
                elif kind == 'npm_hyperframes':
                    res = _install_npm_hyperframes(entry, tools_root)
                elif kind == 'git_clone':
                    res = _install_git_clone(entry, tools_root)
                elif kind == 'torch_venv':
                    res = _install_torch_venv(entry, tools_root, resolved_torch_index)
                elif kind == 'platform_binary':
                    res = _install_platform_binary(entry, tools_root, force=force, timeout=timeout)
                elif kind == 'acestep_venv':
                    res = _install_acestep_venv(entry, tools_root, endpoint, resolved_torch_index)
                else:
                    raise ValueError(f'Unsupported installer kind: {kind}')
                rec.update(status='installed', path=res.get('path'))
                summary['installed'] += 1
                print(f'[OpenEdit:done] {label} ({entry["id"]}) 安装完成', file=sys.stderr, flush=True)
            except Exception as exc:
                rec.update(status='failed', error=str(exc))
                summary['failed'] += 1
                print(f'[OpenEdit:error] {label} ({entry["id"]}) 安装失败: {exc}', file=sys.stderr, flush=True)
            items.append(rec)

    craft_pair = None
    if dry_run:
        _run_install(software_detection._read_upstream_state(state_path) if full_pair else {})
    else:
        with runtime_common.file_lock(
            tools_root / '.bootstrap.lock', blocking=False, pad_empty=False,
            busy_message='Another openedit bootstrap task is already running',
        ):
            craft_lock = runtime_common.file_lock(
                tools_root / '.upstream-upgrade.lock', busy_message='Another OpenEdit Craft upgrade is running',
            ) if selected_craft else nullcontext()
            with craft_lock:
                state = software_detection._read_upstream_state(state_path) if full_pair else {}
                _run_install(state)
                if full_pair and not summary['failed']:
                    craft_pair = _activate_craft_release(tools_root, state_path, state, items, _before_switch)

    status = 'failed' if summary['failed'] > 0 else 'passed'
    return {
        'status': status,
        'tier': tier,
        'dry_run': bool(dry_run),
        'tools_dir': str(tools_root),
        'engine_dir': str(engine_root),
        'hf_endpoint': endpoint,
        'summary': summary,
        'components': items,
        'craft_pair': craft_pair,
        'manual_hints': manual_hints,
    }


def main(argv=None, *, _before_switch=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tier', default='ai', choices=TIERS, help='Component tier to install or check')
    parser.add_argument('--only', nargs='+', help='Install/check only the listed component IDs')
    parser.add_argument('--tools-dir', help='Override %%LOCALAPPDATA%%\\OpenEditTools destination')
    parser.add_argument('--engine-dir', help='Override %%LOCALAPPDATA%%\\OpenEditEngine destination')
    parser.add_argument('--hf-endpoint', help='Hugging Face base URL (default HF_ENDPOINT or https://huggingface.co)')
    parser.add_argument('--torch-index-url', default=None, help='PyTorch wheel index URL for gpu-heavy tier')
    parser.add_argument('--dry-run', action='store_true', help='Detect existing tools/models and report install plan without downloading')
    parser.add_argument('--force', action='store_true', help='Re-download and overwrite already installed files')
    parser.add_argument('--keep-archives', action='store_true', help='Keep downloaded zip archives instead of removing them')
    parser.add_argument('--timeout', type=int, default=120, help='HTTP timeout in seconds (default 120)')
    args = parser.parse_args(argv)
    try:
        report = run_bootstrap(
            tier=args.tier,
            only=args.only,
            tools_dir=args.tools_dir,
            engine_dir=args.engine_dir,
            hf_endpoint=args.hf_endpoint,
            torch_index_url=args.torch_index_url,
            dry_run=args.dry_run,
            force=args.force,
            keep_archives=args.keep_archives,
            timeout=args.timeout,
            _before_switch=_before_switch,
        )
    except Exception as exc:
        print(json.dumps({'status': 'failed', 'error': str(exc)}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
