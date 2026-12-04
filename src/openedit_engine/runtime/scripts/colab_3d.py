#!/usr/bin/env python3
"""Optional Google Colab GPU (google-colab-cli) image-to-3D (Hunyuan3D-2mini) and Blender 4.2 Poly Haven CC0 Studio HDRI rendering."""
import argparse
import json
import os
from pathlib import Path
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

BLENDER_VERSION = '4.2.3'
BLENDER_URL = 'https://download.blender.org/release/Blender4.2/blender-4.2.3-linux-x64.tar.xz'
BACKDROPS = ('dark', 'white')
RENDER_MODES = ('preview', 'turntable', 'custom')
COLAB_GPUS = colab_sr.COLAB_GPUS

DEFAULT_SHAPE_REVIEW_NOTE = (
    'Generated 3D .glb geometry from local reference image via Hunyuan3D-2mini on user Google Colab GPU; '
    'visual geometry and orientation check required before final render'
)
DEFAULT_RENDER_REVIEW_NOTE = (
    'Rendered on user Google Colab GPU with Blender 4.2 Cycles and Poly Haven CC0 HDRI; '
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
    custom_script=None,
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
        'renderer': f'blender-{BLENDER_VERSION}-cycles',
        'hdri_id': hdri_id,
        'hdri_url': hdri_spec['url'],
        'backdrop': backdrop,
        'colab_gpu': colab_gpu,
        'local_path': str(destination),
        'sha256': digest,
        'media_probe': info,
        'license': f'self_created_with_{hdri_spec["license"]}',
        'license_verification': 'agent_review_recorded',
        'attribution': f'Blender {BLENDER_VERSION} Cycles + Poly Haven {hdri_id} ({hdri_spec["license"]}) on {colab_gpu}',
        'review_note': (review_note or '').strip() or DEFAULT_RENDER_REVIEW_NOTE,
        'reviewed_at': int(time.time()),
        'rights_clearance': 'self_created_cc0',
    }
    if source_mesh is not None:
        entry['source_mesh'] = str(source_mesh)
    if source_mesh_sha256 is not None:
        entry['source_mesh_sha256'] = source_mesh_sha256
    if custom_script is not None:
        entry['custom_script'] = str(custom_script)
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


def build_blender_driver_script(
    *,
    mode,
    hdri_id,
    hdri_url,
    backdrop,
    remote_mesh=None,
    remote_custom_script=None,
    remote_output,
    frames=60,
    fps=30,
    samples=40,
    width=1920,
    height=1080,
    rot_x=0.0,
    rot_y=0.0,
    rot_z=0.0,
):
    """Generate a pure-ASCII Colab driver that caches Blender 4.2 + Poly Haven HDRI and rendersCycles output."""
    cfg = {
        'mode': mode,
        'hdri_id': hdri_id,
        'hdri_url': hdri_url,
        'backdrop': backdrop,
        'remote_mesh': remote_mesh,
        'remote_custom_script': remote_custom_script,
        'remote_output': remote_output,
        'frames': int(frames),
        'fps': int(fps),
        'samples': int(samples),
        'width': int(width),
        'height': int(height),
        'rot_x': float(rot_x),
        'rot_y': float(rot_y),
        'rot_z': float(rot_z),
        'blender_url': BLENDER_URL,
        'blender_dir': '/content/blender_42',
    }
    cfg_json = json.dumps(cfg, ensure_ascii=True)
    return f"""import json
import os
import shutil
import subprocess
import sys

CFG = json.loads({cfg_json!r})
bdir = CFG["blender_dir"]
blender_bin = os.path.join(bdir, "blender")
if not os.path.isfile(blender_bin):
    tbz = "/content/blender42.tar.xz"
    subprocess.check_call(["curl", "-fL", "--retry", "3", "-o", tbz, CFG["blender_url"]])
    os.makedirs(bdir, exist_ok=True)
    subprocess.check_call(["tar", "-xf", tbz, "-C", bdir, "--strip-components=1"])
    os.remove(tbz)

hdri_cache = "/content/hdri_cache"
os.makedirs(hdri_cache, exist_ok=True)
hdri_path = os.path.join(hdri_cache, CFG["hdri_id"] + ".hdr")
if not os.path.isfile(hdri_path) or os.path.getsize(hdri_path) == 0:
    subprocess.check_call(["curl", "-fL", "--retry", "3", "-o", hdri_path, CFG["hdri_url"]])

work_dir = os.path.dirname(CFG["remote_output"])
os.makedirs(work_dir, exist_ok=True)

builtin_blender_script = r'''import argparse, math, os, sys
import bpy
from mathutils import Euler, Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
p = argparse.ArgumentParser()
p.add_argument("--mesh", required=True)
p.add_argument("--hdri", required=True)
p.add_argument("--out", required=True)
p.add_argument("--mode", choices=("preview", "turntable"), required=True)
p.add_argument("--backdrop", choices=("dark", "white"), default="dark")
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
scene.render.engine = "CYCLES"
prefs = bpy.context.preferences.addons["cycles"].preferences
dev_type = "NONE"
for candidate in ("OPTIX", "CUDA"):
    try:
        prefs.compute_device_type = candidate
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
scene.render.resolution_x = args.width
scene.render.resolution_y = args.height
scene.view_settings.view_transform = "AgX"
try:
    scene.view_settings.look = "AgX - Medium High Contrast"
except Exception:
    pass
scene.view_settings.exposure = 0.08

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
wb_cam.inputs["Color"].default_value = (0.935, 0.929, 0.941, 1.0) if args.backdrop == "white" else (0.002, 0.002, 0.003, 1.0)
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
        scene.render.filepath = os.path.join(fdir, f"frame_{{f:04d}}.png")
        bpy.ops.render.render(write_still=True)
'''

if CFG["mode"] == "custom":
    script_file = CFG["remote_custom_script"]
    cmd = [
        blender_bin, "-b", "-P", script_file, "--",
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
    ]
    if CFG["remote_mesh"]:
        cmd.extend(["--mesh", CFG["remote_mesh"]])
    subprocess.check_call(cmd)
else:
    script_file = os.path.join(work_dir, "_builtin_hdri_render.py")
    with open(script_file, "w", encoding="ascii") as fh:
        fh.write(builtin_blender_script)
    target_path = CFG["remote_output"] if CFG["mode"] == "preview" else os.path.join(work_dir, "_frames_placeholder.png")
    cmd = [
        blender_bin, "-b", "-P", script_file, "--",
        "--mesh", CFG["remote_mesh"],
        "--hdri", hdri_path,
        "--out", target_path,
        "--mode", CFG["mode"],
        "--backdrop", CFG["backdrop"],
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
        subprocess.check_call([
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-framerate", str(CFG["fps"]), "-i", fpattern,
            "-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            CFG["remote_output"],
        ])

print("COLAB_3D_DONE:" + json.dumps({{"output": CFG["remote_output"], "mode": CFG["mode"]}}), flush=True)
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
        'gpus': list(COLAB_GPUS),
        'blender_version': BLENDER_VERSION,
        'guidance': {
            'shape': 'L4 recommended (~30s/mesh); T4 works identically at ~1.5x runtime (~5-6 GB VRAM).',
            'render': 'Always inspect preview PNG orientation and scale before launching full frame sequences.',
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

    gpu = getattr(args, 'gpu', None) or 'L4'
    if gpu not in COLAB_GPUS:
        raise ValueError(f'Unsupported GPU preset: {gpu}')

    mesh_arg = getattr(args, 'mesh', None)
    script_arg = getattr(args, 'script', None)
    if mode in ('preview', 'turntable') and not mesh_arg:
        raise ValueError(f'--mesh is required when --mode is {mode}')
    if mode == 'custom' and not script_arg:
        raise ValueError('--script is required when --mode is custom')

    mesh_path = Path(mesh_arg).expanduser().resolve() if mesh_arg else None
    if mesh_path is not None and not mesh_path.is_file():
        raise FileNotFoundError(f'Mesh file not found: {mesh_path}')
    custom_script_path = Path(script_arg).expanduser().resolve() if script_arg else None
    if custom_script_path is not None and not custom_script_path.is_file():
        raise FileNotFoundError(f'Custom Blender script not found: {custom_script_path}')

    max_upload_mb = int(editor.number(getattr(args, 'max_upload_mb', 64) or 64, '--max-upload-mb', 1, 512))
    upload_bytes = (mesh_path.stat().st_size if mesh_path else 0) + (custom_script_path.stat().st_size if custom_script_path else 0)
    if upload_bytes > max_upload_mb * 1024 * 1024:
        raise ValueError(
            f'Prepared upload payload ({upload_bytes / (1024 * 1024):.1f} MiB) exceeds --max-upload-mb ({max_upload_mb} MiB).'
        )

    out_fmt = getattr(args, 'format', None) or ('png' if mode == 'preview' else 'mp4')
    if out_fmt not in ('png', 'mp4'):
        raise ValueError(f'Unsupported render format: {out_fmt}')
    expected_kind = 'image' if out_fmt == 'png' else 'video'
    out_ext = f'.{out_fmt}'

    frames = int(editor.number(getattr(args, 'frames', 60) or 60, '--frames', 1, 600))
    fps = int(editor.number(getattr(args, 'fps', 30) or 30, '--fps', 12, 60))
    samples = int(editor.number(getattr(args, 'samples', 40) or 40, '--samples', 8, 512))
    width = int(editor.number(getattr(args, 'width', 1920) or 1920, '--width', 320, 3840))
    height = int(editor.number(getattr(args, 'height', 1080) or 1080, '--height', 240, 2160))
    rot_x = float(getattr(args, 'rot_x', 0.0) or 0.0)
    rot_y = float(getattr(args, 'rot_y', 0.0) or 0.0)
    rot_z = float(getattr(args, 'rot_z', 0.0) or 0.0)

    default_stem = f'{mesh_path.stem if mesh_path else custom_script_path.stem}-{mode}'
    stem = colab_sr._sanitize_stem(getattr(args, 'name', None), default_stem)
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
            'hdri': hdri_id,
            'backdrop': backdrop,
            'format': out_fmt,
            'frames': frames if out_fmt == 'mp4' else 1,
            'samples': samples,
            'resolution': f'{width}x{height}',
            'upload_bytes': upload_bytes,
            'planned_output': str(final_path),
            'normalize': bool(getattr(args, 'normalize', False)),
        }

    cli_path = colab_sr._require_cli(getattr(args, 'cli', None))
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.colab-3d-render-', dir=out_dir) as temp:
        temp_dir = Path(temp)
        remote_mesh_rel = f'content/c3d_run_{tag}/asset{mesh_path.suffix.lower() or ".glb"}' if mesh_path else None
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
                remote_custom_script=('/' + remote_script_rel) if remote_script_rel else None,
                remote_output='/' + remote_out_rel,
                frames=frames,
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
            editor.run([editor.tool('ffmpeg'), '-v', 'error', '-xerror', '-i', str(dl_path), '-f', 'null', '-'], timeout=180)

        mesh_sha = file_hash.sha256(mesh_path) if mesh_path else None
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
            custom_script=custom_script_path,
            review_note=getattr(args, 'review_note', None),
        )

        if expected_kind == 'video' and getattr(args, 'normalize', False):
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
                custom_script=custom_script_path,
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
        'hdri': hdri_id,
        'backdrop': backdrop,
        'output': rec,
        'warnings': warnings,
    }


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

    p_render = sub.add_parser('render', help='Render a .glb mesh or custom Blender script on Colab with Studio HDRI lighting')
    p_render.add_argument('--out', required=True)
    p_render.add_argument('--mode', choices=RENDER_MODES, default='preview')
    p_render.add_argument('--mesh')
    p_render.add_argument('--script')
    p_render.add_argument('--name')
    p_render.add_argument('--hdri', choices=tuple(HDRI_PRESETS), default='studio_small_09')
    p_render.add_argument('--backdrop', choices=BACKDROPS, default='dark')
    p_render.add_argument('--format', choices=('png', 'mp4'))
    p_render.add_argument('--gpu', choices=COLAB_GPUS, default='L4')
    p_render.add_argument('--high-mem', action='store_true')
    p_render.add_argument('--frames', type=int, default=60)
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

    args = parser.parse_args()
    try:
        dispatch = {
            'status': cmd_status,
            'usage': cmd_usage,
            'presets': cmd_presets,
            'shape': cmd_shape,
            'render': cmd_render,
        }
        result = dispatch[args.command](args)
        editor.emit(result)
        return 2 if isinstance(result, dict) and result.get('status') == 'failed' else 0
    except (ValueError, OSError, KeyError, subprocess.TimeoutExpired) as exc:
        editor.emit({'status': 'failed', 'error': str(exc)})
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
