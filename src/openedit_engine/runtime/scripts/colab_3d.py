#!/usr/bin/env python3
"""Optional Google Colab GPU (google-colab-cli) image-to-3D (Hunyuan3D-2mini) and Blender 5.2 LTS Studio HDRI / .blend / blender-skills cloud runner."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

import colab_sr
import editor
import file_hash
import media_prep
import runtime_paths

SHAPE_MODELS = {
    'hunyuan3d_2mini': {
        'backend': 'hunyuan3d',
        'repo': 'tencent/Hunyuan3D-2mini',
        'subfolder': 'hunyuan3d-dit-v2-mini',
        'vae_subfolder': 'hunyuan3d-vae-v2-mini',
        'label': 'Hunyuan3D-2mini (shape-only .glb, ~5-6 GB VRAM)',
        'default_gpu': 'L4',
        'fallback_gpus': ('T4', 'A100'),
        'pinned_packages': (
            'diffusers==0.32.2',
            'transformers==4.48.3',
            'huggingface-hub==0.28.1',
        ),
        'weights': (
            ('hunyuan3d-dit-v2-mini/config.yaml', 'https://huggingface.co/tencent/Hunyuan3D-2mini/resolve/main/hunyuan3d-dit-v2-mini/config.yaml'),
            ('hunyuan3d-dit-v2-mini/model.fp16.safetensors', 'https://huggingface.co/tencent/Hunyuan3D-2mini/resolve/main/hunyuan3d-dit-v2-mini/model.fp16.safetensors'),
            ('hunyuan3d-vae-v2-mini/config.yaml', 'https://huggingface.co/tencent/Hunyuan3D-2mini/resolve/main/hunyuan3d-vae-v2-mini/config.yaml'),
            ('hunyuan3d-vae-v2-mini/model.fp16.safetensors', 'https://huggingface.co/tencent/Hunyuan3D-2mini/resolve/main/hunyuan3d-vae-v2-mini/model.fp16.safetensors'),
        ),
        'license': 'Tencent Hunyuan3D-2 Community License (derived geometry)',
    },
}

HDRI_PRESETS = runtime_paths.HDRI_PRESETS

BLENDER_VERSION = '5.2.3'
BLENDER_URL = 'https://download.blender.org/release/Blender5.2/blender-5.2.3-linux-x64.tar.xz'
BLENDER_SKILLS_REPO = 'https://github.com/EL4CTEO/blender-skills.git'
BACKDROPS = ('dark', 'white', 'transparent')
RENDER_MODES = ('preview', 'turntable', 'blend', 'custom')
RENDER_FORMATS = ('png', 'mp4', 'mov')
ENGINES = ('cycles', 'eevee')
COLAB_GPUS = colab_sr.COLAB_GPUS

_SAFE_SKILL_NAME_RE = re.compile(r'^blender-[a-z0-9-]+$')
_SAFE_REL_TOKEN_RE = re.compile(r'^[A-Za-z0-9._-]+$')

DEFAULT_SHAPE_REVIEW_NOTE = (
    'Generated 3D .glb geometry from local reference image via Hunyuan3D-2mini on user Google Colab GPU; '
    'visual geometry and orientation check required before final render'
)
DEFAULT_RENDER_REVIEW_NOTE = (
    'Rendered on user Google Colab GPU with Blender 5.2 Cycles and Poly Haven CC0 HDRI; '
    'visual lighting and continuity review required before final release'
)


def _write_provenance_entry(staged, destination, entry):
    destination = Path(destination).resolve()
    sidecar_path = destination.with_name(destination.name + '.provenance.json')
    if sidecar_path.exists():
        raise FileExistsError(f'Provenance sidecar already exists: {sidecar_path}')
    if staged is not None and destination.exists():
        raise FileExistsError(f'Output file already exists: {destination}')

    temp_sidecar = None
    try:
        with tempfile.NamedTemporaryFile(
            'w', encoding='utf-8', dir=destination.parent, prefix='.colab3d-prov-', suffix='.tmp', delete=False
        ) as handle:
            temp_sidecar = Path(handle.name)
            json.dump(entry, handle, ensure_ascii=False, indent=2)
        colab_sr._place(temp_sidecar, sidecar_path)
    finally:
        if temp_sidecar is not None:
            temp_sidecar.unlink(missing_ok=True)

    if staged is not None:
        staged_path = Path(staged).resolve()
        try:
            colab_sr._place(staged_path, destination)
        except BaseException:
            sidecar_path.unlink(missing_ok=True)
            raise
    return sidecar_path


def write_glb_provenance(
    staged,
    destination,
    *,
    model_id,
    colab_gpu,
    source_media,
    source_sha256,
    steps,
    octree_resolution,
    review_note=None,
):
    """Verify binary glTF magic header and atomically write a .glb.provenance.json sidecar."""
    destination = Path(destination).resolve()
    staged_path = Path(staged).resolve() if staged is not None else destination
    if not staged_path.is_file() or staged_path.stat().st_size < 12:
        raise ValueError(f'Generated GLB mesh is missing or too small: {staged_path}')
    with staged_path.open('rb') as fh:
        if fh.read(4) != b'glTF':
            raise ValueError(f'Invalid GLB header (expected glTF magic): {staged_path}')

    digest = file_hash.sha256(staged_path)
    spec = SHAPE_MODELS[model_id]
    entry = {
        'provider': 'google_colab',
        'generator': 'google-colab-cli',
        'pipeline': 'colab-3d-shape',
        'model': model_id,
        'model_repo': spec['repo'],
        'colab_gpu': colab_gpu,
        'source_media': str(source_media),
        'source_sha256': source_sha256,
        'steps': int(steps),
        'octree_resolution': int(octree_resolution),
        'local_path': str(destination),
        'sha256': digest,
        'bytes': staged_path.stat().st_size,
        'license': spec['license'],
        'license_verification': 'agent_review_recorded',
        'attribution': f'Google Colab 3D Shape ({spec["repo"]}, {colab_gpu})',
        'review_note': (review_note or '').strip() or DEFAULT_SHAPE_REVIEW_NOTE,
        'reviewed_at': int(time.time()),
        'rights_clearance': 'not_a_legal_guarantee',
    }
    sidecar = _write_provenance_entry(staged, destination, entry)
    return {
        'mesh': str(destination),
        'provenance': str(sidecar),
        'sha256': digest,
        'bytes': entry['bytes'],
    }


def write_render_provenance(
    staged,
    destination,
    *,
    expected_kind,
    mode,
    hdri_id,
    backdrop,
    colab_gpu,
    source_mesh=None,
    source_mesh_sha256=None,
    source_blend=None,
    source_blend_sha256=None,
    custom_script=None,
    skill=None,
    engine='cycles',
    normalized_from=None,
    review_note=None,
):
    """Probe rendered image/video via ffprobe and atomically write a .provenance.json sidecar."""
    destination = Path(destination).resolve()
    staged_path = Path(staged).resolve() if staged is not None else destination
    info = dict(editor.probe(staged_path), path=str(destination))
    if info['kind'] != expected_kind:
        raise ValueError(f'Rendered media kind {info["kind"]} differs from expected {expected_kind}')

    digest = file_hash.sha256(staged_path)
    hdri_spec = HDRI_PRESETS[hdri_id]
    entry = {
        'provider': 'google_colab',
        'generator': 'google-colab-cli',
        'pipeline': 'colab-3d-render',
        'render_mode': mode,
        'renderer': f'blender-{BLENDER_VERSION}-{engine}',
        'hdri_id': hdri_id,
        'hdri_url': hdri_spec['url'],
        'backdrop': backdrop,
        'colab_gpu': colab_gpu,
        'local_path': str(destination),
        'sha256': digest,
        'media_probe': info,
        'license': f'self_created_with_{hdri_spec["license"]}',
        'license_verification': 'agent_review_recorded',
        'attribution': f'Blender {BLENDER_VERSION} ({engine}) + Poly Haven {hdri_id} ({hdri_spec["license"]}) on {colab_gpu}',
        'review_note': (review_note or '').strip() or DEFAULT_RENDER_REVIEW_NOTE,
        'reviewed_at': int(time.time()),
        'rights_clearance': 'self_created_cc0',
    }
    if source_mesh is not None:
        entry['source_mesh'] = str(source_mesh)
    if source_mesh_sha256 is not None:
        entry['source_mesh_sha256'] = source_mesh_sha256
    if source_blend is not None:
        entry['source_blend'] = str(source_blend)
    if source_blend_sha256 is not None:
        entry['source_blend_sha256'] = source_blend_sha256
    if custom_script is not None:
        entry['custom_script'] = str(custom_script)
    if skill is not None:
        entry['skill'] = str(skill)
    if normalized_from is not None:
        entry['normalized_from'] = str(normalized_from)

    sidecar = _write_provenance_entry(staged, destination, entry)
    return {
        'media': str(destination),
        'provenance': str(sidecar),
        'kind': info['kind'],
        'sha256': digest,
        'probe': info,
    }


def build_hy3d_pin_script():
    """Generate a pure-ASCII Colab setup script that removes hf-xet and pins compatible diffusers/transformers."""
    return """import os
import subprocess
import sys

# Avoid Hugging Face Xet deadlock in unauthenticated Colab runtimes
subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", "hf-xet"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

repo_dir = "/content/Hunyuan3D-2"
if not os.path.isdir(repo_dir):
    subprocess.check_call(["git", "clone", "--depth", "1", "https://github.com/Tencent/Hunyuan3D-2.git", repo_dir])

pkgs = [
    ("trimesh", "trimesh"),
    ("einops", "einops"),
    ("omegaconf", "omegaconf"),
    ("accelerate", "accelerate"),
    ("pygltflib", "pygltflib"),
    ("pymeshlab", "pymeshlab"),
    ("timm", "timm"),
    ("scikit-image", "skimage"),
    ("opencv-python-headless", "cv2"),
]
missing = []
for pkg_name, mod_name in pkgs:
    try:
        __import__(mod_name)
    except ImportError:
        missing.append(pkg_name)
if missing:
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-q"] + missing)

subprocess.check_call([
    sys.executable, "-m", "pip", "install", "-q",
    "--force-reinstall", "--no-deps",
    "diffusers==0.32.2",
    "transformers==4.48.3",
    "huggingface-hub==0.28.1",
])
print("COLAB_3D_PIN_DONE", flush=True)
"""


def build_hy3d_shape_script(*, remote_input, remote_output, model_id='hunyuan3d_2mini', steps=30, octree_resolution=320):
    """Generate a pure-ASCII Colab script that downloads weights via curl and extracts a shape-only .glb."""
    spec = SHAPE_MODELS[model_id]
    cfg = {
        'remote_input': remote_input,
        'remote_output': remote_output,
        'repo': spec['repo'],
        'subfolder': spec['subfolder'],
        'weights': spec['weights'],
        'steps': int(steps),
        'octree_resolution': int(octree_resolution),
    }
    cfg_json = json.dumps(cfg, ensure_ascii=True)
    return f"""import json
import os
import subprocess
import sys

CFG = json.loads({cfg_json!r})
os.environ["HF_HUB_DISABLE_XET"] = "1"
if "/content/Hunyuan3D-2" not in sys.path:
    sys.path.insert(0, "/content/Hunyuan3D-2")

local_root = "/content/hy3d_local"
for rel, url in CFG["weights"]:
    dst = os.path.join(local_root, rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if not os.path.isfile(dst) or os.path.getsize(dst) == 0:
        subprocess.check_call(["curl", "-fL", "--retry", "3", "-o", dst, url])

import numpy as np
from PIL import Image
import torch

if not torch.cuda.is_available():
    raise RuntimeError("Colab CUDA GPU not available")

im = Image.open(CFG["remote_input"]).convert("RGBA")
alpha = np.array(im.getchannel("A"))
ys, xs = np.where(alpha > 12)
if len(xs) > 0 and len(ys) > 0:
    pad = int(0.08 * max(im.width, im.height))
    x0 = max(0, int(xs.min()) - pad)
    y0 = max(0, int(ys.min()) - pad)
    x1 = min(im.width, int(xs.max()) + pad + 1)
    y1 = min(im.height, int(ys.max()) + pad + 1)
    crop = im.crop((x0, y0, x1, y1))
else:
    crop = im

side = max(crop.width, crop.height, 768)
canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
canvas.paste(crop, ((side - crop.width) // 2, (side - crop.height) // 2), crop)
prep_path = CFG["remote_input"] + ".prep.png"
canvas.save(prep_path)

from hy3dgen.shapgen import Hunyuan3DDiTFlowMatchingPipeline

pipe = Hunyuan3DDiTFlowMatchingPipeline.from_pretrained(
    local_root,
    subfolder=CFG["subfolder"],
    local_files_only=True,
)
mesh = pipe(
    image=prep_path,
    num_inference_steps=CFG["steps"],
    octree_resolution=CFG["octree_resolution"],
)[0]
os.makedirs(os.path.dirname(CFG["remote_output"]), exist_ok=True)
mesh.export(CFG["remote_output"])
verts = int(len(mesh.vertices)) if hasattr(mesh, "vertices") else 0
faces = int(len(mesh.faces)) if hasattr(mesh, "faces") else 0
print("COLAB_3D_DONE:" + json.dumps({{"output": CFG["remote_output"], "verts": verts, "faces": faces}}), flush=True)
"""


def _validate_skill_spec(skill, skill_script):
    if not skill and not skill_script:
        return None, None
    if not skill or not skill_script:
        raise ValueError('--skill and --skill-script must be provided together')
    s_name = str(skill).strip()
    s_script = str(skill_script).strip()
    if not _SAFE_SKILL_NAME_RE.fullmatch(s_name):
        raise ValueError(f'Invalid --skill name (expected blender-*): {skill!r}')
    if not _SAFE_REL_TOKEN_RE.fullmatch(s_script):
        raise ValueError(f'Invalid --skill-script filename: {skill_script!r}')
    if not s_script.endswith('.py'):
        s_script += '.py'
    return s_name, s_script


def _normalize_script_args(raw_args):
    if raw_args is None:
        return []
    if isinstance(raw_args, str):
        stripped = raw_args.strip()
        if not stripped:
            return []
        try:
            raw_args = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ValueError(f'Invalid JSON for script args: {exc}') from exc
    if isinstance(raw_args, list):
        tokens = []
        for idx, item in enumerate(raw_args):
            if not isinstance(item, (str, int, float, bool)) or '\0' in str(item):
                raise ValueError(f'script_args[{idx}] must be a safe scalar')
            tokens.append(str(item))
        return tokens
    if isinstance(raw_args, dict):
        tokens = []
        for k, v in raw_args.items():
            if not isinstance(k, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', k):
                raise ValueError(f'Invalid script_args key: {k!r}')
            flag = k if k.startswith('--') else f'--{k.replace("_", "-")}'
            if isinstance(v, bool):
                if v:
                    tokens.append(flag)
            elif isinstance(v, (list, tuple)):
                tokens.append(flag)
                for elem in v:
                    if not isinstance(elem, (str, int, float)) or '\0' in str(elem):
                        raise ValueError(f'script_args.{k} elements must be safe scalars')
                    tokens.append(str(elem))
            elif isinstance(v, (str, int, float)):
                if '\0' in str(v):
                    raise ValueError(f'script_args.{k} must not contain NUL')
                tokens.extend([flag, str(v)])
            else:
                raise ValueError(f'Unsupported script_args.{k} type')
        return tokens
    raise ValueError('script args must be a JSON array or object')


def _builtin_hdri_render_script():
    """Return pure-ASCII Blender 5.2+ compatible studio HDRI preview/turntable script."""
    return r'''import argparse, math, os, sys
import bpy
from mathutils import Euler, Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
p = argparse.ArgumentParser()
p.add_argument("--mesh", required=True)
p.add_argument("--hdri", required=True)
p.add_argument("--out", required=True)
p.add_argument("--mode", choices=("preview", "turntable"), required=True)
p.add_argument("--backdrop", choices=("dark", "white", "transparent"), default="dark")
p.add_argument("--engine", choices=("cycles", "eevee"), default="cycles")
p.add_argument("--frames", type=int, default=60)
p.add_argument("--samples", type=int, default=40)
p.add_argument("--width", type=int, default=1920)
p.add_argument("--height", type=int, default=1080)
p.add_argument("--rot-x", type=float, default=0.0)
p.add_argument("--rot-y", type=float, default=0.0)
p.add_argument("--rot-z", type=float, default=0.0)
args = p.parse_args(argv)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
ver = getattr(bpy.app, "version", (5, 2, 0))
eevee_id = "BLENDER_EEVEE" if ver >= (5, 0, 0) else "BLENDER_EEVEE_NEXT"

if args.engine == "eevee":
    scene.render.engine = eevee_id
    if hasattr(scene.eevee, "taa_render_samples"):
        scene.eevee.taa_render_samples = max(8, args.samples)
else:
    scene.render.engine = "CYCLES"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    dev_type = "NONE"
    for candidate in ("OPTIX", "CUDA"):
        try:
            prefs.compute_device_type = candidate
            if hasattr(prefs, "refresh_devices"):
                prefs.refresh_devices()
            else:
                prefs.get_devices()
            gpus = [d for d in prefs.devices if d.type == candidate]
            if gpus:
                for d in prefs.devices:
                    d.use = (d.type == candidate)
                scene.cycles.device = "GPU"
                dev_type = candidate
                break
        except Exception:
            pass
    if dev_type == "NONE":
        scene.cycles.device = "CPU"
    scene.cycles.samples = args.samples
    scene.cycles.use_denoising = True

is_transparent = (args.backdrop == "transparent")
scene.render.resolution_x = args.width
scene.render.resolution_y = args.height
scene.render.resolution_percentage = 100
scene.render.film_transparent = is_transparent
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA" if is_transparent else "RGB"
scene.render.image_settings.color_depth = "8"
scene.view_settings.view_transform = "AgX"
try:
    scene.view_settings.look = "AgX - Medium High Contrast"
except Exception:
    pass
scene.view_settings.exposure = 0.08

if not is_transparent:
    if ver >= (5, 0, 0):
        cnt = bpy.data.node_groups.new("StudioComp", "CompositorNodeTree")
        scene.compositing_node_group = cnt
        cnt.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
        rl = cnt.nodes.new("CompositorNodeRLayers")
        glare = cnt.nodes.new("CompositorNodeGlare")
        glare.inputs["Type"].default_value = "Fog Glow"
        glare.inputs["Quality"].default_value = "High"
        glare.inputs["Threshold"].default_value = 1.15
        glare.inputs["Size"].default_value = 0.7
        glare.inputs["Strength"].default_value = 0.35
        lens = cnt.nodes.new("CompositorNodeLensdist")
        lens.inputs["Dispersion"].default_value = 0.002
        comp_out = cnt.nodes.new("NodeGroupOutput")
        cnt.links.new(rl.outputs["Image"], glare.inputs["Image"])
        cnt.links.new(glare.outputs["Image"], lens.inputs["Image"])
        cnt.links.new(lens.outputs["Image"], comp_out.inputs["Image"])
    else:
        scene.use_nodes = True
        cnt = scene.node_tree
        cnt.nodes.clear()
        rl = cnt.nodes.new("CompositorNodeRLayers")
        glare = cnt.nodes.new("CompositorNodeGlare")
        glare.glare_type = "FOG_GLOW"
        glare.quality = "HIGH"
        glare.threshold = 1.15
        glare.size = 7
        glare.mix = -0.35
        lens = cnt.nodes.new("CompositorNodeLensdist")
        lens.inputs["Dispersion"].default_value = 0.002
        comp = cnt.nodes.new("CompositorNodeComposite")
        cnt.links.new(rl.outputs["Image"], glare.inputs["Image"])
        cnt.links.new(glare.outputs["Image"], lens.inputs["Image"])
        cnt.links.new(lens.outputs["Image"], comp.inputs["Image"])

world = bpy.data.worlds.new("StudioHDRI")
scene.world = world
if getattr(world, "node_tree", None) is None:
    world.use_nodes = True
wnt = world.node_tree
wnt.nodes.clear()
wout = wnt.nodes.new("ShaderNodeOutputWorld")
wmix = wnt.nodes.new("ShaderNodeMixShader")
wlp = wnt.nodes.new("ShaderNodeLightPath")
wb_hdr = wnt.nodes.new("ShaderNodeBackground")
wb_hdr.inputs["Strength"].default_value = 1.35
wenv = wnt.nodes.new("ShaderNodeTexEnvironment")
wenv.image = bpy.data.images.load(args.hdri)
wtc = wnt.nodes.new("ShaderNodeTexCoord")
wmp = wnt.nodes.new("ShaderNodeMapping")
wmp.inputs["Rotation"].default_value = (0.0, 0.0, math.radians(-35.0))
wnt.links.new(wtc.outputs["Generated"], wmp.inputs["Vector"])
wnt.links.new(wmp.outputs["Vector"], wenv.inputs["Vector"])
wnt.links.new(wenv.outputs["Color"], wb_hdr.inputs["Color"])
wb_cam = wnt.nodes.new("ShaderNodeBackground")
if args.backdrop == "white":
    wb_cam.inputs["Color"].default_value = (0.935, 0.929, 0.941, 1.0)
elif args.backdrop == "transparent":
    wb_cam.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)
else:
    wb_cam.inputs["Color"].default_value = (0.002, 0.002, 0.003, 1.0)
wb_cam.inputs["Strength"].default_value = 1.0
wnt.links.new(wlp.outputs["Is Camera Ray"], wmix.inputs["Fac"])
wnt.links.new(wb_hdr.outputs["Background"], wmix.inputs[1])
wnt.links.new(wb_cam.outputs["Background"], wmix.inputs[2])
wnt.links.new(wmix.outputs["Shader"], wout.inputs["Surface"])

bpy.ops.import_scene.gltf(filepath=args.mesh)
meshes = [o for o in scene.objects if o.type == "MESH"]
if not meshes:
    raise RuntimeError("No mesh objects imported from GLB")
bpy.ops.object.select_all(action="DESELECT")
for m in meshes:
    m.select_set(True)
bpy.context.view_layer.objects.active = meshes[0]
if len(meshes) > 1:
    bpy.ops.object.join()
obj = bpy.context.view_layer.objects.active
obj.name = "HeroAsset"
obj.rotation_euler = Euler((math.radians(args.rot_x), math.radians(args.rot_y), math.radians(args.rot_z)), "XYZ")
bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

vs = [obj.matrix_world @ v.co for v in obj.data.vertices]
xs = [v.x for v in vs]; ys = [v.y for v in vs]; zs = [v.z for v in vs]
cx, cy, cz = 0.5 * (min(xs) + max(xs)), 0.5 * (min(ys) + max(ys)), 0.5 * (min(zs) + max(zs))
max_span = max(1e-4, max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))
sf = 2.25 / max_span
for v in obj.data.vertices:
    v.co = Vector(((v.co.x - cx) * sf, (v.co.y - cy) * sf, (v.co.z - cz) * sf))
obj.data.update()
for poly in obj.data.polygons:
    poly.use_smooth = True
sm = obj.modifiers.new("GentleSmooth", "SMOOTH")
sm.factor = 0.50
sm.iterations = 18
bpy.ops.object.modifier_apply(modifier="GentleSmooth")

mat = bpy.data.materials.new("StudioCeramicWhite")
if getattr(mat, "node_tree", None) is None:
    mat.use_nodes = True
mnt = mat.node_tree
bsdf = mnt.nodes["Principled BSDF"]
bsdf.inputs["Base Color"].default_value = (0.915, 0.918, 0.930, 1.0)
bsdf.inputs["Coat Weight"].default_value = 1.0
bsdf.inputs["Coat Roughness"].default_value = 0.025
tc = mnt.nodes.new("ShaderNodeTexCoord")
ns = mnt.nodes.new("ShaderNodeTexNoise")
ns.inputs["Scale"].default_value = 380.0
ns.inputs["Detail"].default_value = 4.0
mnt.links.new(tc.outputs["Object"], ns.inputs["Vector"])
mr = mnt.nodes.new("ShaderNodeMapRange")
mr.inputs["From Min"].default_value = 0.35
mr.inputs["From Max"].default_value = 0.65
mr.inputs["To Min"].default_value = 0.06
mr.inputs["To Max"].default_value = 0.11
mnt.links.new(ns.outputs["Fac"], mr.inputs["Value"])
mnt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])
obj.data.materials.clear()
obj.data.materials.append(mat)

target = bpy.data.objects.new("CamTarget", None)
bpy.context.collection.objects.link(target)
cam_data = bpy.data.cameras.new("MainCamera")
cam_data.lens = 52.0
cam_data.dof.use_dof = True
cam_data.dof.focus_object = target
cam_data.dof.aperture_fstop = 4.8
cam = bpy.data.objects.new("MainCamera", cam_data)
cam.location = (0.0, -6.6, 0.75)
bpy.context.collection.objects.link(cam)
scene.camera = cam
tt = cam.constraints.new("TRACK_TO")
tt.target = target
tt.track_axis = "TRACK_NEGATIVE_Z"
tt.up_axis = "UP_Y"

if args.mode == "preview":
    scene.render.filepath = args.out
    bpy.ops.render.render(write_still=True)
else:
    fdir = os.path.join(os.path.dirname(args.out), "turntable_frames")
    os.makedirs(fdir, exist_ok=True)
    for f in range(args.frames):
        u = f / max(1, args.frames)
        obj.rotation_euler = (0.0, 0.0, 2.0 * math.pi * u)
        scene.render.filepath = os.path.join(fdir, f"frame_{f:04d}.png")
        bpy.ops.render.render(write_still=True)
'''


def _blend_file_render_script():
    """Return pure-ASCII Blender 5.2+ compatible script for rendering an uploaded .blend file."""
    return r'''import argparse, json, os, sys
import bpy

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
p = argparse.ArgumentParser()
p.add_argument("--blend", required=True)
p.add_argument("--out", required=True)
p.add_argument("--frames-dir", required=True)
p.add_argument("--is-still", action="store_true")
p.add_argument("--backdrop", choices=("dark", "white", "transparent"), default="dark")
p.add_argument("--engine", choices=("cycles", "eevee"), default="cycles")
p.add_argument("--frames", type=int, default=60)
p.add_argument("--frame-start", type=int, default=1)
p.add_argument("--preview-frame", type=int, default=1)
p.add_argument("--fps", type=int, default=30)
p.add_argument("--samples", type=int, default=40)
p.add_argument("--width", type=int, default=1920)
p.add_argument("--height", type=int, default=1080)
p.add_argument("--pre-script", default=None)
p.add_argument("--script-args-json", default="[]")
args = p.parse_args(argv)

bpy.ops.wm.open_mainfile(filepath=args.blend)

if args.pre_script:
    script_path = os.path.abspath(args.pre_script)
    sys.path.insert(0, os.path.dirname(script_path))
    extra = json.loads(args.script_args_json)
    old_argv = sys.argv
    sys.argv = [script_path, "--", *extra]
    ns = {"__file__": script_path, "__name__": "__main__"}
    try:
        with open(script_path, "r", encoding="utf-8") as fh:
            exec(compile(fh.read(), script_path, "exec"), ns)
    finally:
        sys.argv = old_argv

scene = bpy.context.scene
ver = getattr(bpy.app, "version", (5, 2, 0))
eevee_id = "BLENDER_EEVEE" if ver >= (5, 0, 0) else "BLENDER_EEVEE_NEXT"

if args.engine == "eevee":
    scene.render.engine = eevee_id
    if hasattr(scene.eevee, "taa_render_samples"):
        scene.eevee.taa_render_samples = max(8, args.samples)
else:
    scene.render.engine = "CYCLES"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    dev_type = "NONE"
    for candidate in ("OPTIX", "CUDA"):
        try:
            prefs.compute_device_type = candidate
            if hasattr(prefs, "refresh_devices"):
                prefs.refresh_devices()
            else:
                prefs.get_devices()
            gpus = [d for d in prefs.devices if d.type == candidate]
            if gpus:
                for d in prefs.devices:
                    d.use = (d.type == candidate)
                scene.cycles.device = "GPU"
                dev_type = candidate
                break
        except Exception:
            pass
    if dev_type == "NONE":
        scene.cycles.device = "CPU"
    scene.cycles.samples = args.samples
    scene.cycles.use_denoising = True

is_transparent = (args.backdrop == "transparent")
scene.render.resolution_x = args.width
scene.render.resolution_y = args.height
scene.render.resolution_percentage = 100
scene.render.fps = max(1, args.fps)
scene.render.film_transparent = is_transparent
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA" if is_transparent else "RGB"
scene.render.image_settings.color_depth = "8"

if args.is_still:
    scene.frame_set(args.preview_frame)
    scene.render.filepath = args.out
    bpy.ops.render.render(write_still=True)
else:
    os.makedirs(args.frames_dir, exist_ok=True)
    for idx in range(args.frames):
        scene.frame_set(args.frame_start + idx)
        scene.render.filepath = os.path.join(args.frames_dir, f"frame_{idx + 1:04d}.png")
        bpy.ops.render.render(write_still=True)
'''


def _remote_ensure_blender_and_skills_lines():
    return """bdir = CFG["blender_dir"]
blender_bin = os.path.join(bdir, "blender")
if not os.path.isfile(blender_bin):
    tbz = "/content/blender52.tar.xz"
    subprocess.check_call(["curl", "-fL", "--retry", "3", "-o", tbz, CFG["blender_url"]])
    os.makedirs(bdir, exist_ok=True)
    subprocess.check_call(["tar", "-xf", tbz, "-C", bdir, "--strip-components=1"])
    os.remove(tbz)

if CFG.get("skill"):
    sdir = CFG["skills_dir"]
    if not os.path.isfile(os.path.join(sdir, "skills", "blender-core", "SKILL.md")):
        if os.path.exists(sdir):
            shutil.rmtree(sdir)
        subprocess.check_call(["git", "clone", "--depth", "1", CFG["skills_repo"], sdir])
"""


def build_blender_driver_script(
    *,
    mode,
    hdri_id,
    hdri_url,
    backdrop,
    remote_mesh=None,
    remote_blend=None,
    remote_custom_script=None,
    skill=None,
    skill_script=None,
    script_args=None,
    remote_output,
    out_format=None,
    engine='cycles',
    frames=60,
    frame_start=1,
    preview_frame=None,
    fps=30,
    samples=40,
    width=1920,
    height=1080,
    rot_x=0.0,
    rot_y=0.0,
    rot_z=0.0,
):
    """Generate a pure-ASCII Colab driver that caches Blender 5.2.3 + blender-skills + Poly Haven HDRI and renders."""
    eff_fmt = out_format or ('png' if mode == 'preview' else ('mov' if backdrop == 'transparent' else 'mp4'))
    cfg = {
        'mode': mode,
        'hdri_id': hdri_id,
        'hdri_url': hdri_url,
        'backdrop': backdrop,
        'remote_mesh': remote_mesh,
        'remote_blend': remote_blend,
        'remote_custom_script': remote_custom_script,
        'skill': skill,
        'skill_script': skill_script,
        'script_args': list(script_args or []),
        'remote_output': remote_output,
        'out_format': eff_fmt,
        'engine': engine,
        'frames': int(frames),
        'frame_start': int(frame_start),
        'preview_frame': int(preview_frame if preview_frame is not None else frame_start),
        'fps': int(fps),
        'samples': int(samples),
        'width': int(width),
        'height': int(height),
        'rot_x': float(rot_x),
        'rot_y': float(rot_y),
        'rot_z': float(rot_z),
        'blender_url': BLENDER_URL,
        'blender_dir': '/content/blender_52',
        'skills_repo': BLENDER_SKILLS_REPO,
        'skills_dir': '/content/blender-skills',
    }
    cfg_json = json.dumps(cfg, ensure_ascii=True)
    hdri_src_json = json.dumps(_builtin_hdri_render_script(), ensure_ascii=True)
    blend_src_json = json.dumps(_blend_file_render_script(), ensure_ascii=True)
    return f"""import json
import os
import shutil
import subprocess
import sys

CFG = json.loads({cfg_json!r})
{_remote_ensure_blender_and_skills_lines()}
hdri_cache = "/content/hdri_cache"
os.makedirs(hdri_cache, exist_ok=True)
hdri_path = os.path.join(hdri_cache, CFG["hdri_id"] + ".hdr")
if not os.path.isfile(hdri_path) or os.path.getsize(hdri_path) == 0:
    subprocess.check_call(["curl", "-fL", "--retry", "3", "-o", hdri_path, CFG["hdri_url"]])

work_dir = os.path.dirname(CFG["remote_output"])
os.makedirs(work_dir, exist_ok=True)

pre_script = CFG["remote_custom_script"]
if not pre_script and CFG.get("skill") and CFG.get("skill_script"):
    pre_script = os.path.join(CFG["skills_dir"], "skills", CFG["skill"], "scripts", CFG["skill_script"])

def _encode_frames(fpattern, out_path, fps_val, out_fmt):
    if out_fmt == "mov":
        subprocess.check_call([
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-framerate", str(fps_val), "-i", fpattern,
            "-an", "-c:v", "prores_ks", "-profile:v", "4444",
            "-pix_fmt", "yuva444p12le", "-vendor", "apl0",
            out_path,
        ])
    else:
        subprocess.check_call([
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-framerate", str(fps_val), "-i", fpattern,
            "-an", "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            out_path,
        ])

if CFG["mode"] == "custom":
    if not pre_script:
        raise RuntimeError("custom mode requires --script or --skill + --skill-script")
    cmd = [blender_bin, "-b", "--factory-startup"]
    if CFG.get("remote_blend"):
        cmd.append(CFG["remote_blend"])
    cmd.extend([
        "--python-exit-code", "1", "-P", pre_script, "--",
        "--hdri", hdri_path,
        "--out", CFG["remote_output"],
        "--backdrop", CFG["backdrop"],
        "--frames", str(CFG["frames"]),
        "--fps", str(CFG["fps"]),
        "--samples", str(CFG["samples"]),
        "--width", str(CFG["width"]),
        "--height", str(CFG["height"]),
        "--rot-x", str(CFG["rot_x"]),
        "--rot-y", str(CFG["rot_y"]),
        "--rot-z", str(CFG["rot_z"]),
    ])
    if CFG.get("remote_mesh"):
        cmd.extend(["--mesh", CFG["remote_mesh"]])
    if CFG.get("script_args"):
        cmd.extend(CFG["script_args"])
    subprocess.check_call(cmd)
elif CFG["mode"] == "blend":
    script_file = os.path.join(work_dir, "_blend_file_render.py")
    with open(script_file, "w", encoding="ascii") as fh:
        fh.write(json.loads({blend_src_json!r}))
    frames_dir = os.path.join(work_dir, "blend_frames")
    is_still = (CFG["out_format"] == "png")
    cmd = [
        blender_bin, "-b", "--factory-startup", "--python-exit-code", "1", "-P", script_file, "--",
        "--blend", CFG["remote_blend"],
        "--out", CFG["remote_output"],
        "--frames-dir", frames_dir,
        "--backdrop", CFG["backdrop"],
        "--engine", CFG["engine"],
        "--frames", str(CFG["frames"]),
        "--frame-start", str(CFG["frame_start"]),
        "--preview-frame", str(CFG["preview_frame"]),
        "--fps", str(CFG["fps"]),
        "--samples", str(CFG["samples"]),
        "--width", str(CFG["width"]),
        "--height", str(CFG["height"]),
        "--script-args-json", json.dumps(CFG.get("script_args") or []),
    ]
    if is_still:
        cmd.append("--is-still")
    if pre_script:
        cmd.extend(["--pre-script", pre_script])
    subprocess.check_call(cmd)
    if not is_still:
        _encode_frames(os.path.join(frames_dir, "frame_%04d.png"), CFG["remote_output"], CFG["fps"], CFG["out_format"])
else:
    script_file = os.path.join(work_dir, "_builtin_hdri_render.py")
    with open(script_file, "w", encoding="ascii") as fh:
        fh.write(json.loads({hdri_src_json!r}))
    target_path = CFG["remote_output"] if CFG["mode"] == "preview" else os.path.join(work_dir, "_frames_placeholder.png")
    cmd = [
        blender_bin, "-b", "--factory-startup", "--python-exit-code", "1", "-P", script_file, "--",
        "--mesh", CFG["remote_mesh"],
        "--hdri", hdri_path,
        "--out", target_path,
        "--mode", CFG["mode"],
        "--backdrop", CFG["backdrop"],
        "--engine", CFG["engine"],
        "--frames", str(CFG["frames"]),
        "--samples", str(CFG["samples"]),
        "--width", str(CFG["width"]),
        "--height", str(CFG["height"]),
        "--rot-x", str(CFG["rot_x"]),
        "--rot-y", str(CFG["rot_y"]),
        "--rot-z", str(CFG["rot_z"]),
    ]
    subprocess.check_call(cmd)
    if CFG["mode"] == "turntable":
        fpattern = os.path.join(work_dir, "turntable_frames", "frame_%04d.png")
        _encode_frames(fpattern, CFG["remote_output"], CFG["fps"], CFG["out_format"])

print("COLAB_3D_DONE:" + json.dumps({{"output": CFG["remote_output"], "mode": CFG["mode"]}}), flush=True)
"""


def build_blender_exec_script(
    *,
    remote_script=None,
    skill=None,
    skill_script=None,
    remote_blend=None,
    remote_mesh=None,
    remote_save_blend=None,
    script_args=None,
):
    """Generate a pure-ASCII Colab script that caches Blender 5.2.3 + blender-skills and runs a script headless."""
    cfg = {
        'remote_script': remote_script,
        'skill': skill,
        'skill_script': skill_script,
        'remote_blend': remote_blend,
        'remote_mesh': remote_mesh,
        'remote_save_blend': remote_save_blend,
        'script_args': list(script_args or []),
        'blender_url': BLENDER_URL,
        'blender_dir': '/content/blender_52',
        'skills_repo': BLENDER_SKILLS_REPO,
        'skills_dir': '/content/blender-skills',
    }
    cfg_json = json.dumps(cfg, ensure_ascii=True)
    return f"""import json
import os
import shutil
import subprocess

CFG = json.loads({cfg_json!r})
{_remote_ensure_blender_and_skills_lines()}
target_script = CFG["remote_script"]
if not target_script and CFG.get("skill") and CFG.get("skill_script"):
    target_script = os.path.join(CFG["skills_dir"], "skills", CFG["skill"], "scripts", CFG["skill_script"])
if not target_script or not os.path.isfile(target_script):
    raise RuntimeError(f"Blender script not found on Colab: {{target_script}}")

cmd = [blender_bin, "-b", "--factory-startup"]
if CFG.get("remote_blend"):
    cmd.append(CFG["remote_blend"])
cmd.extend(["--python-exit-code", "1", "-P", target_script])

extra = list(CFG.get("script_args") or [])
if CFG.get("remote_mesh") and "--mesh" not in extra:
    extra.extend(["--mesh", CFG["remote_mesh"]])
if CFG.get("remote_save_blend") and "--save" not in extra:
    os.makedirs(os.path.dirname(CFG["remote_save_blend"]), exist_ok=True)
    extra.extend(["--save", CFG["remote_save_blend"]])
if extra:
    cmd.append("--")
    cmd.extend(extra)

done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
if done.returncode != 0:
    tail = ((done.stderr or "") + "\\n" + (done.stdout or "")).strip()[-2000:]
    raise RuntimeError(f"Blender exec failed (exit {{done.returncode}}): {{tail}}")

results = []
for line in (done.stdout or "").splitlines():
    if line.startswith("@@JSON@@"):
        results.append(json.loads(line[len("@@JSON@@"):]))

payload = {{
    "results": results,
    "result": results[-1] if len(results) == 1 else None,
    "saved_blend": CFG["remote_save_blend"] if (CFG.get("remote_save_blend") and os.path.isfile(CFG["remote_save_blend"])) else None,
}}
print("COLAB_3D_DONE:" + json.dumps(payload), flush=True)
"""


def cmd_status(args):
    return colab_sr.cmd_status(args)


def cmd_usage(args):
    return colab_sr.cmd_usage(args)


def cmd_presets(_args):
    return {
        'status': 'ok',
        'shape_models': SHAPE_MODELS,
        'hdri_presets': HDRI_PRESETS,
        'backdrops': list(BACKDROPS),
        'render_modes': list(RENDER_MODES),
        'formats': list(RENDER_FORMATS),
        'engines': list(ENGINES),
        'gpus': list(COLAB_GPUS),
        'blender_version': BLENDER_VERSION,
        'blender_skills_repo': BLENDER_SKILLS_REPO,
        'guidance': {
            'shape': 'L4 recommended (~30s/mesh); T4 works identically at ~1.5x runtime (~5-6 GB VRAM).',
            'render': 'Use mode=blend to upload a local Blender 5.2 .blend for cloud Cycles rendering, or backdrop=transparent for ProRes 4444 .mov.',
            'exec': 'Use colab-3d exec to run EL4CTEO/blender-skills or custom scripts on Colab GPU and optionally pull back the saved .blend.',
        },
    }


def _create_ephemeral_session(cli_path, session_name, gpu, *, high_mem, env):
    new_args = ['new', '-s', session_name, '--gpu', gpu]
    if high_mem:
        new_args.append('--high-mem')
    colab_sr._run_colab(cli_path, new_args, env=env, timeout=180)


def _stop_ephemeral_session(cli_path, session_name, *, env):
    try:
        colab_sr._run_colab(cli_path, ['stop', '-s', session_name], env=env, timeout=90)
        return None
    except Exception as exc:
        return f'Failed to stop ephemeral Colab session {session_name}: {exc}'


def cmd_shape(args):
    out_dir = runtime_paths.external_directory(args.out, '--out')
    src_path = Path(args.input).expanduser().resolve()
    info = editor.probe(src_path)
    if info.get('kind') != 'image':
        raise ValueError(f'colab-3d shape supports image inputs, got {info.get("kind")}: {src_path}')

    model_id = getattr(args, 'model', None) or 'hunyuan3d_2mini'
    if model_id not in SHAPE_MODELS:
        raise ValueError(f'Unknown 3D shape model: {model_id}')
    spec = SHAPE_MODELS[model_id]
    gpu = getattr(args, 'gpu', None) or spec['default_gpu']
    if gpu not in COLAB_GPUS:
        raise ValueError(f'Unsupported GPU preset: {gpu}')
    steps = int(editor.number(getattr(args, 'steps', 30) or 30, '--steps', 5, 100))
    octree_resolution = int(editor.number(getattr(args, 'octree_resolution', 320) or 320, '--octree-resolution', 128, 512))
    max_upload_mb = int(editor.number(getattr(args, 'max_upload_mb', 32) or 32, '--max-upload-mb', 1, 256))

    upload_bytes = src_path.stat().st_size
    if upload_bytes > max_upload_mb * 1024 * 1024:
        raise ValueError(
            f'Input image ({upload_bytes / (1024 * 1024):.1f} MiB) exceeds --max-upload-mb ({max_upload_mb} MiB).'
        )

    stem = colab_sr._sanitize_stem(getattr(args, 'name', None), f'{src_path.stem}-{model_id}')
    final_path = out_dir / f'{stem}.glb'
    sidecar_path = final_path.with_name(final_path.name + '.provenance.json')
    if final_path.exists() or sidecar_path.exists():
        raise FileExistsError(f'Target output or provenance already exists: {final_path}')

    env = colab_sr._load_env_overrides()
    cli_path = runtime_paths.discover_colab_cli(getattr(args, 'cli', None))
    tag = f'{int(time.time())}_{os.getpid()}'
    session_name = getattr(args, 'session', None) or f'3d-shape-{tag}'
    ephemeral = not bool(getattr(args, 'session', None))

    if getattr(args, 'dry_run', False):
        return {
            'status': 'dry_run',
            'cli_path': str(cli_path) if cli_path else None,
            'session': session_name,
            'ephemeral_session': ephemeral,
            'gpu': gpu,
            'model': model_id,
            'steps': steps,
            'octree_resolution': octree_resolution,
            'upload_bytes': upload_bytes,
            'planned_output': str(final_path),
        }

    cli_path = colab_sr._require_cli(getattr(args, 'cli', None))
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.colab-3d-shape-', dir=out_dir) as temp:
        temp_dir = Path(temp)
        remote_in_rel = f'content/c3d_in_{tag}{src_path.suffix.lower() or ".png"}'
        remote_out_rel = f'content/c3d_mesh_{tag}.glb'
        pin_path = temp_dir / 'pin_hy3d.py'
        shape_path = temp_dir / 'run_hy3d_shape.py'
        pin_path.write_text(build_hy3d_pin_script(), encoding='ascii')
        shape_path.write_text(
            build_hy3d_shape_script(
                remote_input='/' + remote_in_rel,
                remote_output='/' + remote_out_rel,
                model_id=model_id,
                steps=steps,
                octree_resolution=octree_resolution,
            ),
            encoding='ascii',
        )

        if ephemeral:
            _create_ephemeral_session(cli_path, session_name, gpu, high_mem=bool(getattr(args, 'high_mem', False)), env=env)

        dl_path = temp_dir / 'dl.glb'
        stop_warning = None
        try:
            colab_sr._run_colab(cli_path, ['upload', '-s', session_name, str(src_path), remote_in_rel], env=env, timeout=300)
            colab_sr._run_colab(cli_path, ['exec', '-s', session_name, '--timeout', '600', '-f', str(pin_path)], env=env, timeout=660)
            colab_sr._run_colab(cli_path, ['restart-kernel', '-s', session_name], env=env, timeout=120)
            exec_proc = colab_sr._run_colab(
                cli_path, ['exec', '-s', session_name, '--timeout', '900', '-f', str(shape_path)], env=env, timeout=960
            )
            if 'COLAB_3D_DONE:' not in (exec_proc.stdout or ''):
                detail = ((exec_proc.stderr or '') + '\n' + (exec_proc.stdout or '')).strip()[-2000:]
                raise ValueError(f'Colab 3D shape generation did not finish cleanly: {detail}')
            colab_sr._run_colab(cli_path, ['download', '-s', session_name, remote_out_rel, str(dl_path)], env=env, timeout=300)
        finally:
            if ephemeral and not getattr(args, 'keep_session', False):
                stop_warning = _stop_ephemeral_session(cli_path, session_name, env=env)

        source_digest = file_hash.sha256(src_path)
        rec = write_glb_provenance(
            dl_path,
            final_path,
            model_id=model_id,
            colab_gpu=gpu,
            source_media=src_path,
            source_sha256=source_digest,
            steps=steps,
            octree_resolution=octree_resolution,
            review_note=getattr(args, 'review_note', None),
        )

    warnings = [stop_warning] if stop_warning else []
    return {
        'status': 'passed',
        'session': session_name,
        'ephemeral_stopped': bool(ephemeral and not getattr(args, 'keep_session', False) and not stop_warning),
        'gpu': gpu,
        'model': model_id,
        'output': rec,
        'warnings': warnings,
    }


def cmd_render(args):
    out_dir = runtime_paths.external_directory(args.out, '--out')
    mode = getattr(args, 'mode', None) or 'preview'
    if mode not in RENDER_MODES:
        raise ValueError(f'Unsupported render mode: {mode}')

    hdri_id = getattr(args, 'hdri', None) or 'studio_small_09'
    if hdri_id not in HDRI_PRESETS:
        raise ValueError(f'Unknown HDRI preset: {hdri_id}')
    backdrop = getattr(args, 'backdrop', None) or 'dark'
    if backdrop not in BACKDROPS:
        raise ValueError(f'Unsupported backdrop preset: {backdrop}')
    engine = getattr(args, 'engine', None) or 'cycles'
    if engine not in ENGINES:
        raise ValueError(f'Unsupported render engine: {engine}')

    gpu = getattr(args, 'gpu', None) or 'L4'
    if gpu not in COLAB_GPUS:
        raise ValueError(f'Unsupported GPU preset: {gpu}')

    mesh_arg = getattr(args, 'mesh', None)
    blend_arg = getattr(args, 'blend', None)
    script_arg = getattr(args, 'script', None)
    skill_name, skill_script = _validate_skill_spec(getattr(args, 'skill', None), getattr(args, 'skill_script', None))
    script_args = _normalize_script_args(getattr(args, 'script_args_json', None))

    if mode in ('preview', 'turntable') and not mesh_arg:
        raise ValueError(f'--mesh is required when --mode is {mode}')
    if mode == 'blend' and not blend_arg:
        raise ValueError('--blend is required when --mode is blend')
    if mode == 'custom' and not script_arg and not skill_name:
        raise ValueError('--script or --skill + --skill-script is required when --mode is custom')
    if script_arg and skill_name:
        raise ValueError('Specify either --script or --skill + --skill-script, not both')

    mesh_path = Path(mesh_arg).expanduser().resolve() if mesh_arg else None
    if mesh_path is not None and not mesh_path.is_file():
        raise FileNotFoundError(f'Mesh file not found: {mesh_path}')
    blend_path = Path(blend_arg).expanduser().resolve() if blend_arg else None
    if blend_path is not None and not blend_path.is_file():
        raise FileNotFoundError(f'Blend file not found: {blend_path}')
    if blend_path is not None and blend_path.suffix.lower() != '.blend':
        raise ValueError(f'--blend must be a .blend file: {blend_path.name}')
    custom_script_path = Path(script_arg).expanduser().resolve() if script_arg else None
    if custom_script_path is not None and not custom_script_path.is_file():
        raise FileNotFoundError(f'Custom Blender script not found: {custom_script_path}')

    max_upload_mb = int(editor.number(getattr(args, 'max_upload_mb', 64) or 64, '--max-upload-mb', 1, 1024))
    upload_bytes = (
        (mesh_path.stat().st_size if mesh_path else 0)
        + (blend_path.stat().st_size if blend_path else 0)
        + (custom_script_path.stat().st_size if custom_script_path else 0)
    )
    if upload_bytes > max_upload_mb * 1024 * 1024:
        raise ValueError(
            f'Prepared upload payload ({upload_bytes / (1024 * 1024):.1f} MiB) exceeds --max-upload-mb ({max_upload_mb} MiB).'
        )

    default_fmt = 'png' if mode == 'preview' else ('mov' if backdrop == 'transparent' else 'mp4')
    out_fmt = getattr(args, 'format', None) or default_fmt
    if out_fmt not in RENDER_FORMATS:
        raise ValueError(f'Unsupported render format: {out_fmt}')
    expected_kind = 'image' if out_fmt == 'png' else 'video'
    out_ext = f'.{out_fmt}'

    frames = int(editor.number(getattr(args, 'frames', 60) or 60, '--frames', 1, 600))
    frame_start = int(editor.number(getattr(args, 'frame_start', 1) or 1, '--frame-start', 0, 1000000))
    preview_frame_raw = getattr(args, 'preview_frame', None)
    preview_frame = int(editor.number(preview_frame_raw, '--preview-frame', 0, 1000000)) if preview_frame_raw is not None else frame_start
    fps = int(editor.number(getattr(args, 'fps', 30) or 30, '--fps', 12, 60))
    samples = int(editor.number(getattr(args, 'samples', 40) or 40, '--samples', 8, 512))
    width = int(editor.number(getattr(args, 'width', 1920) or 1920, '--width', 320, 3840))
    height = int(editor.number(getattr(args, 'height', 1080) or 1080, '--height', 240, 2160))
    rot_x = float(getattr(args, 'rot_x', 0.0) or 0.0)
    rot_y = float(getattr(args, 'rot_y', 0.0) or 0.0)
    rot_z = float(getattr(args, 'rot_z', 0.0) or 0.0)

    source_stem = (
        mesh_path.stem if mesh_path else (
            blend_path.stem if blend_path else (
                custom_script_path.stem if custom_script_path else f'{skill_name}-{Path(skill_script).stem}'
            )
        )
    )
    stem = colab_sr._sanitize_stem(getattr(args, 'name', None), f'{source_stem}-{mode}')
    final_path = out_dir / f'{stem}{out_ext}'
    sidecar_path = final_path.with_name(final_path.name + '.provenance.json')
    if final_path.exists() or sidecar_path.exists():
        raise FileExistsError(f'Target output or provenance already exists: {final_path}')

    env = colab_sr._load_env_overrides()
    cli_path = runtime_paths.discover_colab_cli(getattr(args, 'cli', None))
    tag = f'{int(time.time())}_{os.getpid()}'
    session_name = getattr(args, 'session', None) or f'3d-render-{tag}'
    ephemeral = not bool(getattr(args, 'session', None))

    if getattr(args, 'dry_run', False):
        return {
            'status': 'dry_run',
            'cli_path': str(cli_path) if cli_path else None,
            'session': session_name,
            'ephemeral_session': ephemeral,
            'gpu': gpu,
            'mode': mode,
            'engine': engine,
            'blender_version': BLENDER_VERSION,
            'hdri': hdri_id,
            'backdrop': backdrop,
            'format': out_fmt,
            'frames': 1 if out_fmt == 'png' else frames,
            'frame_start': frame_start,
            'samples': samples,
            'resolution': f'{width}x{height}',
            'skill': skill_name,
            'skill_script': skill_script,
            'upload_bytes': upload_bytes,
            'planned_output': str(final_path),
            'normalize': bool(getattr(args, 'normalize', False)),
        }

    cli_path = colab_sr._require_cli(getattr(args, 'cli', None))
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.colab-3d-render-', dir=out_dir) as temp:
        temp_dir = Path(temp)
        remote_mesh_rel = f'content/c3d_run_{tag}/asset{mesh_path.suffix.lower() or ".glb"}' if mesh_path else None
        remote_blend_rel = f'content/c3d_run_{tag}/scene.blend' if blend_path else None
        remote_script_rel = f'content/c3d_run_{tag}/custom.py' if custom_script_path else None
        remote_out_rel = f'content/c3d_run_{tag}/render_out{out_ext}'

        driver_path = temp_dir / 'run_blender_driver.py'
        driver_path.write_text(
            build_blender_driver_script(
                mode=mode,
                hdri_id=hdri_id,
                hdri_url=HDRI_PRESETS[hdri_id]['url'],
                backdrop=backdrop,
                remote_mesh=('/' + remote_mesh_rel) if remote_mesh_rel else None,
                remote_blend=('/' + remote_blend_rel) if remote_blend_rel else None,
                remote_custom_script=('/' + remote_script_rel) if remote_script_rel else None,
                skill=skill_name,
                skill_script=skill_script,
                script_args=script_args,
                remote_output='/' + remote_out_rel,
                out_format=out_fmt,
                engine=engine,
                frames=frames,
                frame_start=frame_start,
                preview_frame=preview_frame,
                fps=fps,
                samples=samples,
                width=width,
                height=height,
                rot_x=rot_x,
                rot_y=rot_y,
                rot_z=rot_z,
            ),
            encoding='ascii',
        )

        if ephemeral:
            _create_ephemeral_session(cli_path, session_name, gpu, high_mem=bool(getattr(args, 'high_mem', False)), env=env)

        dl_path = temp_dir / f'dl{out_ext}'
        stop_warning = None
        try:
            if mesh_path is not None:
                colab_sr._run_colab(cli_path, ['upload', '-s', session_name, str(mesh_path), remote_mesh_rel], env=env, timeout=300)
            if blend_path is not None:
                colab_sr._run_colab(cli_path, ['upload', '-s', session_name, str(blend_path), remote_blend_rel], env=env, timeout=600)
            if custom_script_path is not None:
                colab_sr._run_colab(
                    cli_path, ['upload', '-s', session_name, str(custom_script_path), remote_script_rel], env=env, timeout=180
                )
            exec_proc = colab_sr._run_colab(
                cli_path, ['exec', '-s', session_name, '--timeout', '1800', '-f', str(driver_path)], env=env, timeout=1860
            )
            if 'COLAB_3D_DONE:' not in (exec_proc.stdout or ''):
                detail = ((exec_proc.stderr or '') + '\n' + (exec_proc.stdout or '')).strip()[-2000:]
                raise ValueError(f'Colab 3D Blender render did not finish cleanly: {detail}')
            colab_sr._run_colab(cli_path, ['download', '-s', session_name, remote_out_rel, str(dl_path)], env=env, timeout=600)
        finally:
            if ephemeral and not getattr(args, 'keep_session', False):
                stop_warning = _stop_ephemeral_session(cli_path, session_name, env=env)

        if not dl_path.is_file() or dl_path.stat().st_size == 0:
            raise ValueError('Downloaded Colab 3D render output is missing or empty')

        if expected_kind == 'video':
            dl_info = editor.probe(dl_path)
            if out_fmt == 'mov' and backdrop == 'transparent' and not dl_info.get('has_alpha'):
                raise ValueError(f'Downloaded Colab 3D MOV lacks alpha channel (pix_fmt={dl_info.get("pix_fmt")})')
            editor.run([editor.tool('ffmpeg'), '-v', 'error', '-xerror', '-i', str(dl_path), '-f', 'null', '-'], timeout=180)

        mesh_sha = file_hash.sha256(mesh_path) if mesh_path else None
        blend_sha = file_hash.sha256(blend_path) if blend_path else None
        rec = write_render_provenance(
            dl_path,
            final_path,
            expected_kind=expected_kind,
            mode=mode,
            hdri_id=hdri_id,
            backdrop=backdrop,
            colab_gpu=gpu,
            source_mesh=mesh_path,
            source_mesh_sha256=mesh_sha,
            source_blend=blend_path,
            source_blend_sha256=blend_sha,
            custom_script=custom_script_path,
            skill=f'{skill_name}/{skill_script}' if skill_name else None,
            engine=engine,
            review_note=getattr(args, 'review_note', None),
        )

        if expected_kind == 'video' and out_fmt == 'mp4' and getattr(args, 'normalize', False):
            target_fps = int(getattr(args, 'target_fps', 30) or 30)
            norm_path = out_dir / 'normalized' / f'{final_path.stem}-cfr{target_fps}fps.mp4'
            norm_res = media_prep.normalize_media(rec['media'], norm_path, fps=target_fps)
            rec['normalized'] = write_render_provenance(
                None,
                norm_res['output'],
                expected_kind='video',
                mode=mode,
                hdri_id=hdri_id,
                backdrop=backdrop,
                colab_gpu=gpu,
                source_mesh=mesh_path,
                source_mesh_sha256=mesh_sha,
                source_blend=blend_path,
                source_blend_sha256=blend_sha,
                custom_script=custom_script_path,
                skill=f'{skill_name}/{skill_script}' if skill_name else None,
                engine=engine,
                normalized_from=rec['media'],
                review_note=getattr(args, 'review_note', None),
            )

    warnings = [stop_warning] if stop_warning else []
    return {
        'status': 'passed',
        'session': session_name,
        'ephemeral_stopped': bool(ephemeral and not getattr(args, 'keep_session', False) and not stop_warning),
        'gpu': gpu,
        'mode': mode,
        'engine': engine,
        'blender_version': BLENDER_VERSION,
        'hdri': hdri_id,
        'backdrop': backdrop,
        'format': out_fmt,
        'output': rec,
        'warnings': warnings,
    }


def cmd_exec(args):
    out_dir = runtime_paths.external_directory(args.out, '--out')
    gpu = getattr(args, 'gpu', None) or 'L4'
    if gpu not in COLAB_GPUS:
        raise ValueError(f'Unsupported GPU preset: {gpu}')

    skill_arg = getattr(args, 'skill', None)
    script_arg = getattr(args, 'script', None)
    if not script_arg:
        raise ValueError('--script is required (either a filename with --skill or a local .py path)')

    skill_name = None
    skill_script = None
    local_script_path = None
    if skill_arg:
        skill_name, skill_script = _validate_skill_spec(skill_arg, script_arg)
    else:
        local_script_path = Path(script_arg).expanduser().resolve()
        if not local_script_path.is_file():
            raise FileNotFoundError(f'Blender script not found: {local_script_path}')
        if local_script_path.suffix.lower() != '.py':
            raise ValueError(f'--script must be a .py file: {local_script_path.name}')

    blend_arg = getattr(args, 'blend', None)
    mesh_arg = getattr(args, 'mesh', None)
    blend_path = Path(blend_arg).expanduser().resolve() if blend_arg else None
    if blend_path is not None and not blend_path.is_file():
        raise FileNotFoundError(f'Blend file not found: {blend_path}')
    if blend_path is not None and blend_path.suffix.lower() != '.blend':
        raise ValueError(f'--blend must be a .blend file: {blend_path.name}')
    mesh_path = Path(mesh_arg).expanduser().resolve() if mesh_arg else None
    if mesh_path is not None and not mesh_path.is_file():
        raise FileNotFoundError(f'Mesh file not found: {mesh_path}')

    script_args = _normalize_script_args(getattr(args, 'args_json', None))
    max_upload_mb = int(editor.number(getattr(args, 'max_upload_mb', 64) or 64, '--max-upload-mb', 1, 1024))
    upload_bytes = (
        (blend_path.stat().st_size if blend_path else 0)
        + (mesh_path.stat().st_size if mesh_path else 0)
        + (local_script_path.stat().st_size if local_script_path else 0)
    )
    if upload_bytes > max_upload_mb * 1024 * 1024:
        raise ValueError(
            f'Prepared upload payload ({upload_bytes / (1024 * 1024):.1f} MiB) exceeds --max-upload-mb ({max_upload_mb} MiB).'
        )

    download_blend = bool(getattr(args, 'download_blend', False))
    default_stem = blend_path.stem if blend_path else (
        Path(skill_script).stem if skill_script else local_script_path.stem
    )
    stem = colab_sr._sanitize_stem(getattr(args, 'name', None), f'{default_stem}-exec')
    saved_blend_local = (out_dir / f'{stem}.blend') if download_blend else None
    if saved_blend_local is not None and saved_blend_local.exists():
        raise FileExistsError(f'Target .blend output already exists: {saved_blend_local}')

    env = colab_sr._load_env_overrides()
    cli_path = runtime_paths.discover_colab_cli(getattr(args, 'cli', None))
    tag = f'{int(time.time())}_{os.getpid()}'
    session_name = getattr(args, 'session', None) or f'3d-exec-{tag}'
    ephemeral = not bool(getattr(args, 'session', None))

    if getattr(args, 'dry_run', False):
        return {
            'status': 'dry_run',
            'cli_path': str(cli_path) if cli_path else None,
            'session': session_name,
            'ephemeral_session': ephemeral,
            'gpu': gpu,
            'blender_version': BLENDER_VERSION,
            'skill': skill_name,
            'skill_script': skill_script,
            'script': str(local_script_path) if local_script_path else None,
            'blend': str(blend_path) if blend_path else None,
            'mesh': str(mesh_path) if mesh_path else None,
            'script_args': script_args,
            'upload_bytes': upload_bytes,
            'download_blend': download_blend,
            'planned_output': str(saved_blend_local) if saved_blend_local else None,
        }

    cli_path = colab_sr._require_cli(getattr(args, 'cli', None))
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.colab-3d-exec-', dir=out_dir) as temp:
        temp_dir = Path(temp)
        remote_blend_rel = f'content/c3d_exec_{tag}/scene.blend' if blend_path else None
        remote_mesh_rel = f'content/c3d_exec_{tag}/asset{mesh_path.suffix.lower() or ".glb"}' if mesh_path else None
        remote_script_rel = f'content/c3d_exec_{tag}/run_target.py' if local_script_path else None
        remote_save_rel = f'content/c3d_exec_{tag}/saved.blend' if download_blend else None

        driver_path = temp_dir / 'run_blender_exec.py'
        driver_path.write_text(
            build_blender_exec_script(
                remote_script=('/' + remote_script_rel) if remote_script_rel else None,
                skill=skill_name,
                skill_script=skill_script,
                remote_blend=('/' + remote_blend_rel) if remote_blend_rel else None,
                remote_mesh=('/' + remote_mesh_rel) if remote_mesh_rel else None,
                remote_save_blend=('/' + remote_save_rel) if remote_save_rel else None,
                script_args=script_args,
            ),
            encoding='ascii',
        )

        if ephemeral:
            _create_ephemeral_session(cli_path, session_name, gpu, high_mem=bool(getattr(args, 'high_mem', False)), env=env)

        dl_blend = temp_dir / 'saved.blend'
        stop_warning = None
        done_payload = {}
        try:
            if blend_path is not None:
                colab_sr._run_colab(cli_path, ['upload', '-s', session_name, str(blend_path), remote_blend_rel], env=env, timeout=600)
            if mesh_path is not None:
                colab_sr._run_colab(cli_path, ['upload', '-s', session_name, str(mesh_path), remote_mesh_rel], env=env, timeout=300)
            if local_script_path is not None:
                colab_sr._run_colab(cli_path, ['upload', '-s', session_name, str(local_script_path), remote_script_rel], env=env, timeout=180)
            exec_proc = colab_sr._run_colab(
                cli_path, ['exec', '-s', session_name, '--timeout', '1800', '-f', str(driver_path)], env=env, timeout=1860
            )
            stdout_text = exec_proc.stdout or ''
            marker_lines = [ln for ln in stdout_text.splitlines() if ln.startswith('COLAB_3D_DONE:')]
            if not marker_lines:
                detail = ((exec_proc.stderr or '') + '\n' + stdout_text).strip()[-2000:]
                raise ValueError(f'Colab 3D Blender exec did not finish cleanly: {detail}')
            done_payload = json.loads(marker_lines[-1][len('COLAB_3D_DONE:'):])
            if download_blend:
                colab_sr._run_colab(cli_path, ['download', '-s', session_name, remote_save_rel, str(dl_blend)], env=env, timeout=600)
        finally:
            if ephemeral and not getattr(args, 'keep_session', False):
                stop_warning = _stop_ephemeral_session(cli_path, session_name, env=env)

        if download_blend:
            if not dl_blend.is_file() or dl_blend.stat().st_size == 0:
                raise ValueError('Downloaded Colab 3D saved .blend is missing or empty')
            colab_sr._place(dl_blend, saved_blend_local)

    result_file = out_dir / f'{stem}.result.json'
    report = {
        'status': 'passed',
        'session': session_name,
        'ephemeral_stopped': bool(ephemeral and not getattr(args, 'keep_session', False) and not stop_warning),
        'gpu': gpu,
        'blender_version': BLENDER_VERSION,
        'skill': skill_name,
        'skill_script': skill_script,
        'results': done_payload.get('results') or [],
        'result': done_payload.get('result'),
        'saved_blend': str(saved_blend_local) if saved_blend_local else None,
        'warnings': [stop_warning] if stop_warning else [],
    }
    editor.write_json(result_file, report)
    report['result_file'] = str(result_file)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    p_status = sub.add_parser('status', help='Check google-colab-cli discovery, version, and optional live usage')
    p_status.add_argument('--cli')
    p_status.add_argument('--live', action='store_true')

    p_usage = sub.add_parser('usage', help='Query Colab compute-unit balance and active sessions')
    p_usage.add_argument('--cli')

    sub.add_parser('presets', help='List supported 3D shape models and Poly Haven CC0 studio HDRIs')

    p_shape = sub.add_parser('shape', help='Generate 1:1 shape-only .glb mesh from a clean image via Hunyuan3D-2mini on Colab')
    p_shape.add_argument('--input', required=True)
    p_shape.add_argument('--out', required=True)
    p_shape.add_argument('--name')
    p_shape.add_argument('--model', choices=tuple(SHAPE_MODELS), default='hunyuan3d_2mini')
    p_shape.add_argument('--gpu', choices=COLAB_GPUS)
    p_shape.add_argument('--high-mem', action='store_true')
    p_shape.add_argument('--steps', type=int, default=30)
    p_shape.add_argument('--octree-resolution', type=int, default=320)
    p_shape.add_argument('--max-upload-mb', type=int, default=32)
    p_shape.add_argument('--session')
    p_shape.add_argument('--keep-session', action='store_true')
    p_shape.add_argument('--review-note')
    p_shape.add_argument('--dry-run', action='store_true')
    p_shape.add_argument('--cli')

    p_render = sub.add_parser('render', help='Render a .glb, .blend, custom script, or blender-skills script on Colab (Blender 5.2 LTS)')
    p_render.add_argument('--out', required=True)
    p_render.add_argument('--mode', choices=RENDER_MODES, default='preview')
    p_render.add_argument('--mesh')
    p_render.add_argument('--blend')
    p_render.add_argument('--script')
    p_render.add_argument('--skill')
    p_render.add_argument('--skill-script')
    p_render.add_argument('--script-args-json')
    p_render.add_argument('--name')
    p_render.add_argument('--hdri', choices=tuple(HDRI_PRESETS), default='studio_small_09')
    p_render.add_argument('--backdrop', choices=BACKDROPS, default='dark')
    p_render.add_argument('--format', choices=RENDER_FORMATS)
    p_render.add_argument('--engine', choices=ENGINES, default='cycles')
    p_render.add_argument('--gpu', choices=COLAB_GPUS, default='L4')
    p_render.add_argument('--high-mem', action='store_true')
    p_render.add_argument('--frames', type=int, default=60)
    p_render.add_argument('--frame-start', type=int, default=1)
    p_render.add_argument('--preview-frame', type=int)
    p_render.add_argument('--fps', type=int, default=30)
    p_render.add_argument('--samples', type=int, default=40)
    p_render.add_argument('--width', type=int, default=1920)
    p_render.add_argument('--height', type=int, default=1080)
    p_render.add_argument('--rot-x', type=float, default=0.0)
    p_render.add_argument('--rot-y', type=float, default=0.0)
    p_render.add_argument('--rot-z', type=float, default=0.0)
    p_render.add_argument('--max-upload-mb', type=int, default=64)
    p_render.add_argument('--normalize', action='store_true')
    p_render.add_argument('--target-fps', type=int, default=30)
    p_render.add_argument('--session')
    p_render.add_argument('--keep-session', action='store_true')
    p_render.add_argument('--review-note')
    p_render.add_argument('--dry-run', action='store_true')
    p_render.add_argument('--cli')

    p_exec = sub.add_parser('exec', help='Run EL4CTEO/blender-skills or a custom .py script on Colab Blender 5.2 LTS')
    p_exec.add_argument('--out', required=True)
    p_exec.add_argument('--skill')
    p_exec.add_argument('--script', required=True)
    p_exec.add_argument('--blend')
    p_exec.add_argument('--mesh')
    p_exec.add_argument('--args-json')
    p_exec.add_argument('--download-blend', action='store_true')
    p_exec.add_argument('--name')
    p_exec.add_argument('--gpu', choices=COLAB_GPUS, default='L4')
    p_exec.add_argument('--high-mem', action='store_true')
    p_exec.add_argument('--max-upload-mb', type=int, default=64)
    p_exec.add_argument('--session')
    p_exec.add_argument('--keep-session', action='store_true')
    p_exec.add_argument('--dry-run', action='store_true')
    p_exec.add_argument('--cli')

    args = parser.parse_args()
    try:
        dispatch = {
            'status': cmd_status,
            'usage': cmd_usage,
            'presets': cmd_presets,
            'shape': cmd_shape,
            'render': cmd_render,
            'exec': cmd_exec,
        }
        result = dispatch[args.command](args)
        editor.emit(result)
        return 2 if isinstance(result, dict) and result.get('status') == 'failed' else 0
    except (ValueError, OSError, KeyError, subprocess.TimeoutExpired) as exc:
        editor.emit({'status': 'failed', 'error': str(exc)})
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
