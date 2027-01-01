import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from openedit_engine import api


class EngineInterfaceTests(unittest.TestCase):
    def test_rejects_non_operations_and_invalid_tokens(self):
        for operation in ('python', '../editor.py', 'doctor; echo unsafe', []):
            with self.assertRaises(ValueError):
                api.command_for(operation, [])
        for tokens in ('--help', [None], ['x\0y']):
            with self.assertRaises(ValueError):
                api.command_for('doctor', tokens)
        with self.assertRaises(ValueError):
            api.read_guide('../../config.env')

    def test_local_resources_are_complete(self):
        for name in api.operations():
            command = api.command_for(name, ['--help'])
            self.assertEqual(command[0], sys.executable)
            self.assertTrue(Path(command[1]).is_file(), name)
        for name in ('reference/styles/anime-mix', 'reference/music-edit', 'production', 'reference/colab-3d'):
            self.assertIn(name, api.paths()['guides'])
            self.assertTrue(api.read_guide(name).strip(), name)

    def test_cli_from_unrelated_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            good = subprocess.run([sys.executable, '-m', 'openedit_engine', 'doctor'], cwd=directory,
                                  text=True, encoding='utf-8', capture_output=True)
            self.assertEqual(good.returncode, 0, good.stderr)
            result = json.loads(good.stdout)
            self.assertEqual(Path(result['runtime_root']), api.RUNTIME)
            self.assertEqual(set(result['backends']), {'filmcraft', 'effectcraft', 'ffmpeg'})
            self.assertIsInstance(result.get('mesh_avatar'), dict)
            bad = subprocess.run([sys.executable, '-m', 'openedit_engine', '../editor.py'], cwd=directory,
                                 text=True, encoding='utf-8', capture_output=True)
            self.assertEqual(bad.returncode, 2)
            self.assertEqual(json.loads(bad.stderr)['status'], 'failed')

    def test_operation_schemas_and_arguments_from_params(self):
        schemas = api.operation_schemas()
        self.assertTrue(set(schemas).issubset(api.operations()))
        for name in ('validate', 'build', 'preview', 'export', 'render-overlay',
                     'filmcraft-exec', 'effectcraft-exec', 'captions', 'music-edit', 'ducking',
                     'layout-tracks', 'denoise-audio', 'reverse', 'migrate', 'transcribe',
                     'separate', 'tracking', 'tracking-apply', 'mixed-media', 'auto-cut', 'matting',
                     'auto-reframe', 'rough-cut', 'audio-master', 'sfx', 'sfx-search',
                     'music-structure', 'motion-analyze', 'interpolate', 'depth',
                     'shot-search', 'shader-fx', 'stock', 'gflow', 'prompt-craft', 'whitebox', 'modeling', 'colab-sr', 'colab-3d', 'cloud', 'mesh-avatar', 'audit', 'bootstrap', 'extensions',
                     'music-fit', 'timeline', 'resume-export', 'stabilize', 'voiceover', 'craft-tools', 'craft-cli', 'craft-session', 'effectcraft-layout', 'hyperframes-catalog', 'manim', 'blender', 'sam2', 'music-gen', 'editorial-ops', 'style-profile', 'retouch-bridge', 'media-api', 'canvas'):
            self.assertIn(name, schemas)
        self.assertEqual(set(schemas), set(api.operations()))
        self.assertEqual(len(schemas), 79)
        self.assertEqual(api.arguments_from_params('craft-session', {'backend': 'effectcraft', 'project': 'cut.ecproj'}),
                         ['--backend', 'effectcraft', '--project', 'cut.ecproj'])
        self.assertEqual(api.arguments_from_params('craft-session', {'backend': 'effectcraft', 'bridge_port': 9278}),
                         ['--backend', 'effectcraft', '--bridge-port', '9278'])
        self.assertEqual(api.arguments_from_params('craft-session', {'backend': 'effectcraft', 'autosave': True}),
                         ['--backend', 'effectcraft', '--autosave'])
        self.assertEqual(api.craft_mcp_args('effectcraft', autosave=True), ['mcp', '--autosave'])
        for backend, port in (('filmcraft', None), ('effectcraft', 9278)):
            with self.assertRaisesRegex(ValueError, 'headless EffectCraft'):
                api.craft_mcp_args(backend, bridge_port=port, autosave=True)
        self.assertEqual(api.operation_schemas('validate'), schemas['validate'])
        with self.assertRaises(ValueError):
            api.operation_schemas('nonexistent-op')

        cap_tokens = api.arguments_from_params('captions', {
            'plan': 'p.json', 'srt': 's.srt', 'timebase': 'timeline', 'index': [0, 1], 'out': 'out.json',
        })
        self.assertEqual(cap_tokens[0], 'p.json')
        self.assertEqual(cap_tokens[cap_tokens.index('--index') + 1:cap_tokens.index('--index') + 3], ['0', '1'])
        self.assertTrue(api.command_for('captions', cap_tokens))

        duck_tokens = api.arguments_from_params('ducking', {
            'plan': 'p.json', 'vocals': 'v.wav', 'out': 'd.json', 'duck_db': -12,
        })
        self.assertEqual(duck_tokens[0], 'p.json')
        self.assertIn('--duck-db=-12', duck_tokens)

        me_tokens = api.arguments_from_params('music-edit', {
            'config': 'cfg.json', 'subcommand': 'compile', 'bundle': 'b',
            'out': 'o.json', 'backend': 'filmcraft', 'width': 1920,
        })
        self.assertEqual(me_tokens, ['--config', 'cfg.json', 'compile', '--bundle', 'b',
                                     '--out', 'o.json', '--backend', 'filmcraft', '--width', '1920'])

        valid_cases = [
            ('media-qc', {'input': 'cut.mp4', 'min_freeze': 1, 'silence_db': -45, 'ai_residue': True},
             ['--input', 'cut.mp4', '--min-freeze', '1', '--silence-db=-45', '--ai-residue']),
            ('layout-tracks', {'plan': 'p.json', 'out': 'out.json'},
             ['--plan', 'p.json', '--out', 'out.json']),
            ('denoise-audio', {'input': 'in.wav', 'duration': 2.5, 'noise_floor': -45, 'reduction': 12, 'out': 'o'},
             ['--input', 'in.wav', '--duration', '2.5', '--noise-floor=-45', '--reduction', '12', '--out', 'o']),
            ('reverse', {'input': 'a.mp4', 'duration': 1.0, 'audio': 'mute', 'out': 'o'},
             ['--input', 'a.mp4', '--duration', '1.0', '--audio', 'mute', '--out', 'o']),
            ('migrate', {'plan': 'p.json', 'map': ['D:/a=E:/a', 'D:/b=E:/b'], 'out': 'm.json'},
             ['--plan', 'p.json', '--map', 'D:/a=E:/a', '--map', 'D:/b=E:/b', '--out', 'm.json']),
            ('transcribe', {'input': 'a.wav', 'out': 'o', 'compute_type': 'int8', 'word_timestamps': True},
             ['--input', 'a.wav', '--out', 'o', '--compute-type', 'int8', '--word-timestamps']),
            ('separate', {'input': 'a.wav', 'out': 'o', 'stems': 'pair', 'overlap': 0.25},
             ['--input', 'a.wav', '--out', 'o', '--stems', 'pair', '--overlap', '0.25']),
            ('tracking', {'input': 'a.mp4', 'bbox': [10, 20, 100, 120], 'duration': 2.0, 'out': 'o'},
             ['--input', 'a.mp4', '--bbox', '10', '20', '100', '120', '--duration', '2.0', '--out', 'o']),
            ('tracking-apply', {'plan': 'p.json', 'tracking': 't.json', 'source_index': 0,
                                'caption_index': 0, 'offset_x': -12.5, 'out': 'o.json'},
             ['p.json', '--tracking', 't.json', '--source-index', '0', '--caption-index', '0', '--offset-x=-12.5', '--out', 'o.json']),
            ('mixed-media', {'spec': 'mm.json', 'out': 'mm_out'},
             ['--spec', 'mm.json', '--out', 'mm_out']),
            ('stock', {'subcommand': 'search', 'provider': 'openverse', 'kind': 'audio', 'query': 'rain', 'limit': 5, 'out': 's.json'},
             ['search', '--provider', 'openverse', '--kind', 'audio', '--query', 'rain', '--limit', '5', '--out', 's.json']),
            ('mesh-avatar', {'subcommand': 'attach', 'plan': 'p.json', 'video': 'v.mov', 'out': 'o.json', 'start': 1.25},
             ['attach', '--plan', 'p.json', '--video', 'v.mov', '--out', 'o.json', '--start', '1.25']),
            ('reference', {'input': 'r.mp4', 'out': 'o', 'detector': 'pyscenedetect', 'content_threshold': 27, 'min_scene_seconds': 0.3},
             ['--input', 'r.mp4', '--out', 'o', '--detector', 'pyscenedetect', '--content-threshold', '27', '--min-scene-seconds', '0.3']),
            ('build', {'plan': 'p.json', 'out': 'o', 'no_overlay_cache': True},
             ['--plan', 'p.json', '--out', 'o', '--no-overlay-cache']),
            ('retouch-bridge', {'subcommand': 'extract-frame', 'video': 'v.mp4', 'time': 1.5, 'out_dir': 'o', 'intent': 'i2v_keyframe'},
             ['extract-frame', '--video', 'v.mp4', '--time', '1.5', '--out-dir', 'o', '--intent', 'i2v_keyframe']),
            ('render-overlay', {'spec': 's.json', 'out': 'o', 'no_cache': True},
             ['--spec', 's.json', '--out', 'o', '--no-cache']),
            ('normalize-media', {'input': 'clips_dir', 'out': 'prep_out', 'force': True, 'max_files': 50},
             ['--input', 'clips_dir', '--out', 'prep_out', '--force', '--max-files', '50']),
            ('auto-cut', {'input': 'talk.mp4', 'out': 'ac_out', 'detector': 'silero', 'threshold': 0.5, 'min_silence': 0.4, 'gpu': True},
             ['--input', 'talk.mp4', '--out', 'ac_out', '--detector', 'silero', '--threshold', '0.5', '--min-silence', '0.4', '--gpu']),
            ('matting', {'input': 'fg.mp4', 'out': 'm_out', 'backend': 'birefnet', 'alpha_feather': 0.5, 'alpha_erode': -1, 'keep_audio': True, 'device': 'cuda'},
             ['--input', 'fg.mp4', '--out', 'm_out', '--backend', 'birefnet', '--alpha-feather', '0.5', '--alpha-erode=-1', '--keep-audio', '--device', 'cuda']),
            ('matting', {'input': 'fg.mp4', 'out': 'm2_out', 'backend': 'matanyone2', 'mask': 'seed.png', 'max_size': 720, 'warmup': 6, 'decontaminate': True, 'gpu': True},
             ['--input', 'fg.mp4', '--out', 'm2_out', '--backend', 'matanyone2', '--mask', 'seed.png', '--max-size', '720', '--warmup', '6', '--decontaminate', '--gpu']),
            ('auto-reframe', {'input': 'w.mp4', 'out': 'rf_out', 'aspect': '9:16', 'detector': 'yunet', 'smoothing': 0.6},
             ['--input', 'w.mp4', '--out', 'rf_out', '--aspect', '9:16', '--detector', 'yunet', '--smoothing', '0.6']),
            ('rough-cut', {'input': 't.mp4', 'out': 'rc_out', 'language': 'zh', 'gpu': True, 'karaoke_mode': 'active'},
             ['--input', 't.mp4', '--out', 'rc_out', '--language', 'zh', '--gpu', '--karaoke-mode', 'active']),
            ('audio-master', {'input': 'a.wav', 'out': 'am_out', 'preset': 'podcast', 'sample_rate': 48000, 'reverb_ir': 'plate', 'reverb_wet': 0.25, 'sidechain': 'vox.wav', 'sidechain_ratio': 8.0},
             ['--input', 'a.wav', '--out', 'am_out', '--preset', 'podcast', '--sample-rate', '48000', '--reverb-ir', 'plate', '--reverb-wet', '0.25', '--sidechain', 'vox.wav', '--sidechain-ratio', '8.0']),
            ('music-structure', {'input': 'bgm.mp3', 'out': 'ms_out', 'backend': 'beat-this', 'start': 10.0, 'duration': 30.0, 'gpu': True},
             ['--input', 'bgm.mp3', '--out', 'ms_out', '--backend', 'beat-this', '--start', '10.0', '--duration', '30.0', '--gpu']),
            ('sfx-search', {'library': 'sfx_dir', 'query': 'cinematic whoosh', 'out': 'ss_out', 'top_k': 3, 'backend': 'clap', 'gpu': True},
             ['--library', 'sfx_dir', '--query', 'cinematic whoosh', '--out', 'ss_out', '--top-k', '3', '--backend', 'clap', '--gpu']),
            ('sfx', {'cues': 'cues.json', 'duration': 32.2, 'out': 'sfx_out', 'sample_rate': 48000, 'duck_out': 'duck.json'},
             ['--cues', 'cues.json', '--duration', '32.2', '--out', 'sfx_out', '--sample-rate', '48000', '--duck-out', 'duck.json']),
            ('sfx', {'from_structure': 'struct_dir', 'out': 'sfx_st_out'},
             ['--from-structure', 'struct_dir', '--out', 'sfx_st_out']),
            ('beat-apply', {'plan': 'p.json', 'beats': 'struct_dir', 'every': 1, 'use_downbeats': True, 'out': 'ba_out.json'},
             ['--plan', 'p.json', '--beats', 'struct_dir', '--every', '1', '--use-downbeats', '--out', 'ba_out.json']),
            ('motion-analyze', {'out': 'lut_out', 'make_lut': 'agx_punchy', 'lut_size': 33},
             ['--out', 'lut_out', '--make-lut', 'agx_punchy', '--lut-size', '33']),
            ('motion-analyze', {'input': 'clips_dir', 'out': 'mf_out', 'backend': 'neuflow', 'gpu': True, 'make_lut': 'steel_violet'},
             ['--input', 'clips_dir', '--out', 'mf_out', '--backend', 'neuflow', '--gpu', '--make-lut', 'steel_violet']),
            ('interpolate', {'input': 'a.mp4', 'out': 'in_out', 'target_fps': 60, 'slow_factor': 0.5, 'model': 'rife-v4.6', 'backend': 'rife', 'deband': True, 'gpu_id': 0},
             ['--input', 'a.mp4', '--out', 'in_out', '--target-fps', '60', '--slow-factor', '0.5', '--model', 'rife-v4.6', '--backend', 'rife', '--deband', '--gpu-id', '0']),
            ('depth', {'input': 'a.mp4', 'out': 'dp_out', 'backend': 'video-depth-anything', 'dof_blur': 8.0, 'parallax_layers': True, 'gpu': True},
             ['--input', 'a.mp4', '--out', 'dp_out', '--backend', 'video-depth-anything', '--dof-blur', '8.0', '--parallax-layers', '--gpu']),
            ('shot-search', {'input': 'clips_dir', 'query': '蓝色大海', 'out': 'sh_out', 'top_k': 5, 'backend': 'siglip2', 'gpu': True, 'with_motion': True},
             ['--input', 'clips_dir', '--query', '蓝色大海', '--out', 'sh_out', '--top-k', '5', '--backend', 'siglip2', '--gpu', '--with-motion']),
            ('audit', {'plan': 'p.json', 'out': 'au_out', 'export': 'final.mp4', 'build_dir': 'b_dir', 'beats': 'ms_dir', 'preset': 'streaming', 'contact_sheet': True, 'sheet_frames': 12},
             ['--plan', 'p.json', '--out', 'au_out', '--export', 'final.mp4', '--build-dir', 'b_dir', '--beats', 'ms_dir', '--preset', 'streaming', '--contact-sheet', '--sheet-frames', '12']),
            ('shader-fx', {'subcommand': 'transition', 'from': 'a.mp4', 'to': 'b.mp4', 'out': 'tr_out', 'preset': 'crosszoom', 'duration': 0.5, 'easing': 'ease_in_out'},
             ['transition', '--from', 'a.mp4', '--to', 'b.mp4', '--out', 'tr_out', '--preset', 'crosszoom', '--duration', '0.5', '--easing', 'ease_in_out']),
            ('shader-fx', {'subcommand': 'effect', 'input': 'a.mp4', 'out': 'fx_out', 'preset': 'halation_bloom', 'alpha': True},
             ['effect', '--input', 'a.mp4', '--out', 'fx_out', '--preset', 'halation_bloom', '--alpha']),
            ('stock', {'subcommand': 'search', 'provider': 'freesound', 'kind': 'audio', 'query': 'whoosh', 'out': 'fs.json'},
             ['search', '--provider', 'freesound', '--kind', 'audio', '--query', 'whoosh', '--out', 'fs.json']),
            ('build', {'plan': 'p.json', 'out': 'bo', 'draft': True, 'export_scale': 0.5},
             ['--plan', 'p.json', '--out', 'bo', '--export-scale', '0.5', '--draft']),
            ('export', {'project': 'p.fcproj', 'out': 'e.mp4', 'draft': True, 'scale': 0.5, 'gpu_rendering': 'off'},
             ['--project', 'p.fcproj', '--out', 'e.mp4', '--gpu-rendering', 'off', '--scale', '0.5', '--draft']),
            ('checks', {'only': ['auto_cut', 'matting', 'auto_reframe', 'rough_cut', 'audio_master'], 'no_auto_models': True},
             ['--only', 'auto_cut', 'matting', 'auto_reframe', 'rough_cut', 'audio_master', '--no-auto-models']),
            ('inspect', {'input': 'clips_dir', 'out': 'insp_out', 'frames': 4, 'contact_sheet': True, 'analyze_framing': True},
             ['--input', 'clips_dir', ' --out'.strip(), 'insp_out', '--frames', '4', '--contact-sheet', '--analyze-framing']),
            ('matting', {'input': 'fg.mp4', 'out': 'm3_out', 'target_fps': 30, 'defringe': 1, 'clean_color_holes': 'blue_sky', 'bottom_feather': 0.12},
             ['--input', 'fg.mp4', '--out', 'm3_out', '--target-fps', '30', '--defringe', '1', '--clean-color-holes', 'blue_sky', '--bottom-feather', '0.12']),
            ('shader-fx', {'subcommand': 'effect', 'input': 'a.mp4', 'out': 'fx2_out', 'preset': 'echo_chromatic_snap', 'alpha': True},
             ['effect', '--input', 'a.mp4', '--out', 'fx2_out', '--preset', 'echo_chromatic_snap', '--alpha']),
            ('shader-fx', {'subcommand': 'effect', 'input': 'a.mp4', 'out': 'fx3_out', 'preset': 'deep_glow', 'alpha': True},
             ['effect', '--input', 'a.mp4', '--out', 'fx3_out', '--preset', 'deep_glow', '--alpha']),
            ('shader-fx', {'subcommand': 'effect', 'input': 'a.mp4', 'out': 'fx4_out', 'preset': 'shutter_motion_blur'},
             ['effect', '--input', 'a.mp4', '--out', 'fx4_out', '--preset', 'shutter_motion_blur']),
            ('mesh-avatar', {'subcommand': 'status'}, ['status']),
            ('mesh-avatar', {'subcommand': 'render', 'avatar': 'char.mavatar', 'out': 'ma_out', 'frames': 150, 'width': 1920, 'height': 1080, 'fps': 30, 'codec': 'prores_4444', 'fit': 'contain'},
             ['render', '--avatar', 'char.mavatar', '--out', 'ma_out', '--frames', '150', '--width', '1920', '--height', '1080', '--fps', '30', '--codec', 'prores_4444', '--fit', 'contain']),
            ('shader-fx', {'subcommand': 'effect', 'input': 'fg.mov', 'out': 'fx6_out', 'preset': 'light_wrap', 'bg': 'bg.mp4', 'alpha': True},
             ['effect', '--input', 'fg.mov', '--out', 'fx6_out', '--preset', 'light_wrap', '--bg', 'bg.mp4', '--alpha']),
            ('shader-fx', {'subcommand': 'effect', 'input': 'fg.mov', 'out': 'fx7_out', 'preset': 'layer_motion_blur', 'alpha': True},
             ['effect', '--input', 'fg.mov', '--out', 'fx7_out', '--preset', 'layer_motion_blur', '--alpha']),
            ('motion-analyze', {'out': 'lut2_out', 'make_lut': 'opendrt_filmic', 'lut_size': 33},
             ['--out', 'lut2_out', '--make-lut', 'opendrt_filmic', '--lut-size', '33']),
            ('motion-analyze', {'out': 'lut3_out', 'make_lut': 'match_reference', 'match_reference': 'ref.png', 'match_strength': 0.8},
             ['--out', 'lut3_out', '--make-lut', 'match_reference', '--match-reference', 'ref.png', '--match-strength', '0.8']),
            ('audit', {'plan': 'p.json', 'out': 'au2_out', 'export': 'final.mp4', 'visual_qc': True, 'motion_review': True, 'review_sheets': True, 'review_fps': 12, 'inspect_frames': True, 'dense_step': 0.25, 'inspect_max': 12, 'font_check': 'simhei.ttf'},
             ['--plan', 'p.json', '--out', 'au2_out', '--export', 'final.mp4', '--visual-qc', '--motion-review', '--review-sheets', '--review-fps', '12', '--inspect-frames', '--dense-step', '0.25', '--inspect-max', '12', '--font-check', 'simhei.ttf']),
            ('shader-fx', {'subcommand': 'transition', 'from': 'a.mp4', 'to': 'b.mp4', 'out': 'tr_lh', 'preset': 'luma_highlight', 'duration': 0.8},
             ['transition', '--from', 'a.mp4', '--to', 'b.mp4', '--out', 'tr_lh', '--preset', 'luma_highlight', '--duration', '0.8']),
            ('shader-fx', {'subcommand': 'transition', 'from': 'a.mp4', 'to': 'b.mp4', 'out': 'tr_cpd', 'preset': 'crystal_prism_dissolve', 'duration': 0.9},
             ['transition', '--from', 'a.mp4', '--to', 'b.mp4', '--out', 'tr_cpd', '--preset', 'crystal_prism_dissolve', '--duration', '0.9']),
            ('shader-fx', {'subcommand': 'transition', 'from': 'a.mp4', 'to': 'b.mp4', 'out': 'tr_vb', 'preset': 'venetian_blinds', 'duration': 0.6},
             ['transition', '--from', 'a.mp4', '--to', 'b.mp4', '--out', 'tr_vb', '--preset', 'venetian_blinds', '--duration', '0.6']),
            ('shader-fx', {'subcommand': 'transition', 'from': 'a.mp4', 'to': 'b.mp4', 'out': 'tr_aw', 'preset': 'anamorphic_whip', 'duration': 0.5},
             ['transition', '--from', 'a.mp4', '--to', 'b.mp4', '--out', 'tr_aw', '--preset', 'anamorphic_whip', '--duration', '0.5']),
            ('shader-fx', {'subcommand': 'effect', 'input': 'a.mp4', 'out': 'fx_gr', 'preset': 'god_rays', 'alpha': True},
             ['effect', '--input', 'a.mp4', '--out', 'fx_gr', '--preset', 'god_rays', '--alpha']),
            ('shader-fx', {'subcommand': 'effect', 'input': 'a.mp4', 'out': 'fx_gl', 'preset': 'glass_refraction', 'alpha': True},
             ['effect', '--input', 'a.mp4', '--out', 'fx_gl', '--preset', 'glass_refraction', '--alpha']),
            ('gflow', {'subcommand': 'status', 'live': True}, ['status', '--live']),
            ('gflow', {'subcommand': 'image', 'prompt': 'neon street', 'out': 'img_out', 'ref': ['a.png', 'b.png'], 'model': 'nano2', 'aspect': '16:9', 'count': 2, 'dry_run': True},
             ['image', '--prompt', 'neon street', '--out', 'img_out', '--ref', 'a.png', '--ref', 'b.png', '--model', 'nano2', '--aspect', '16:9', '--count', '2', '--dry-run']),
            ('gflow', {'subcommand': 'image', 'prompt': 'studio bottle', 'out': 'img_nano3', 'model': 'nano3', 'aspect': '16:9', 'count': 1, 'dry_run': True},
             ['image', '--prompt', 'studio bottle', '--out', 'img_nano3', '--model', 'nano3', '--aspect', '16:9', '--count', '1', '--dry-run']),
            ('gflow', {'subcommand': 'image', 'prompt': 'ultrawide banner', 'out': 'img_21_9', 'model': 'nano-pro', 'aspect': '21:9', 'count': 1, 'dry_run': True},
             ['image', '--prompt', 'ultrawide banner', '--out', 'img_21_9', '--model', 'nano-pro', '--aspect', '21:9', '--count', '1', '--dry-run']),
            ('gflow', {'subcommand': 'video', 'prompt': 'camera dolly', 'out': 'vid_out', 'model': 'veo-lite', 'aspect': '16:9', 'duration': 4, 'max_credits': 20, 'normalize': True, 'dry_run': True},
             ['video', '--prompt', 'camera dolly', '--out', 'vid_out', '--model', 'veo-lite', '--aspect', '16:9', '--duration', '4', '--max-credits', '20', '--normalize', '--dry-run']),
            ('gflow', {'subcommand': 'bridge', 'from_video': 'a.mp4', 'to_video': 'b.mp4', 'out': 'br_out', 'prompt': 'smooth match', 'normalize': True},
             ['bridge', '--from-video', 'a.mp4', '--to-video', 'b.mp4', '--out', 'br_out', '--prompt', 'smooth match', '--normalize']),
            ('prompt-craft', {'subcommand': 'list', 'category': 'camera'}, ['list', '--category', 'camera']),
            ('prompt-craft', {'subcommand': 'route', 'genre': 'beauty_cosmetics', 'shot_role': 'product_action'},
             ['route', '--genre', 'beauty_cosmetics', '--shot-role', 'product_action']),
            ('prompt-craft', {'subcommand': 'compile', 'model': 'veo', 'medium': '2d_anime', 'camera_move': 'dolly_in', 'phase': 'preemptive', 'has_initial_frame': True},
             ['compile', '--model', 'veo', '--medium', '2d_anime', '--camera-move', 'dolly_in', '--phase', 'preemptive', '--has-initial-frame']),
            ('prompt-craft', {'subcommand': 'lint', 'prompt': 'slow dolly in', 'model': 'veo', 'is_video': True, 'strict_camera': True, 'strict_richness': True},
             ['lint', '--prompt', 'slow dolly in', '--model', 'veo', '--is-video', '--strict-camera', '--strict-richness']),
            ('gflow', {'subcommand': 'lint', 'genre': 'beauty_cosmetics', 'shots': 'shots.json', 'is_video': True, 'strict_richness': True},
             ['lint', '--is-video', '--strict-richness', '--shots', 'shots.json', '--genre', 'beauty_cosmetics']),
            ('whitebox', {'subcommand': 'analyze', 'input': 'src.mp4', 'out': 'wb_an', 'short_shot_threshold': 1.5, 'extract_clips': True},
             ['analyze', '--input', 'src.mp4', '--out', 'wb_an', '--short-shot-threshold', '1.5', '--extract-clips']),
            ('whitebox', {'subcommand': 'mannequin-prompt', 'stage': 'stage1', 'preset': 'blank_joint', 'platform': 'flow', 'subject_count': 2, 'source_duration': 14.25},
             ['mannequin-prompt', '--stage', 'stage1', '--preset', 'blank_joint', '--platform', 'flow', '--subject-count', '2', '--source-duration', '14.25']),
            ('whitebox', {'subcommand': 'probe', 'scene': 'scene.json', 'verbose': True},
             ['probe', '--scene', 'scene.json', '--verbose']),
            ('whitebox', {'subcommand': 'render', 'scene': 'scene.json', 'out': 'wb_rnd', 'mode': 'preview', 'times': '0,4,8'},
             ['render', '--scene', 'scene.json', '--out', 'wb_rnd', '--mode', 'preview', '--times', '0,4,8']),
            ('colab-sr', {'subcommand': 'status', 'live': True}, ['status', '--live']),
            ('colab-sr', {'subcommand': 'upscale', 'input': 'blurry.mp4', 'out': 'sr_out', 'backend': 'seedvr2', 'model': 'seedvr2_3b', 'resolution': 1080, 'gpu': 'L4', 'start': 1.5, 'duration': 4.0, 'normalize': True, 'dry_run': True},
             ['upscale', '--input', 'blurry.mp4', '--out', 'sr_out', '--backend', 'seedvr2', '--model', 'seedvr2_3b', '--resolution', '1080', '--gpu', 'L4', '--start', '1.5', '--duration', '4.0', '--normalize', '--dry-run']),
            ('colab-3d', {'subcommand': 'presets'}, ['presets']),
            ('colab-3d', {'subcommand': 'shape', 'input': 'solo.png', 'out': 'shape_out', 'gpu': 'L4', 'steps': 30, 'octree_resolution': 320, 'dry_run': True},
             ['shape', '--input', 'solo.png', '--out', 'shape_out', '--gpu', 'L4', '--steps', '30', '--octree-resolution', '320', '--dry-run']),
            ('colab-3d', {'subcommand': 'render', 'out': 'r_out', 'mode': 'turntable', 'mesh': 'a.glb', 'hdri': 'studio_small_09', 'backdrop': 'dark', 'frames': 60, 'normalize': True, 'dry_run': True},
             ['render', '--out', 'r_out', '--mode', 'turntable', '--mesh', 'a.glb', '--hdri', 'studio_small_09', '--backdrop', 'dark', '--frames', '60', '--normalize', '--dry-run']),
            ('colab-3d', {'subcommand': 'render', 'out': 'rb_out', 'mode': 'blend', 'blend': 's.blend', 'backdrop': 'transparent', 'format': 'mov', 'engine': 'cycles', 'dry_run': True},
             ['render', '--out', 'rb_out', '--mode', 'blend', '--blend', 's.blend', '--backdrop', 'transparent', '--format', 'mov', '--engine', 'cycles', '--dry-run']),
            ('colab-3d', {'subcommand': 'exec', 'out': 'ce_out', 'skill': 'blender-core', 'script': 'env_report.py', 'blend': 's.blend', 'download_blend': True, 'dry_run': True},
             ['exec', '--out', 'ce_out', '--skill', 'blender-core', '--script', 'env_report.py', '--blend', 's.blend', '--download-blend', '--dry-run']),
            ('manim', {'subcommand': 'status'}, ['status']),
            ('manim', {'subcommand': 'render', 'script': 's.py', 'scene': 'Demo', 'out': 'm_out', 'quality': 'h', 'fps': 30, 'transparent': True, 'dry_run': True},
             ['render', '--script', 's.py', '--scene', 'Demo', '--out', 'm_out', '--quality', 'h', '--fps', '30', '--transparent', '--dry-run']),
            ('blender', {'subcommand': 'status'}, ['status']),
            ('blender', {'subcommand': 'skills', 'query': 'lighting', 'limit': 10}, ['skills', '--query', 'lighting', '--limit', '10']),
            ('blender', {'subcommand': 'read-skill', 'name': 'blender-lighting-lookdev'}, ['read-skill', '--name', 'blender-lighting-lookdev']),
            ('blender', {'subcommand': 'render-glb', 'mesh': 'hero.glb', 'out': 'bl_out', 'mode': 'turntable', 'backdrop': 'transparent', 'hdri': 'none', 'frames': 24, 'dry_run': True},
             ['render-glb', '--mesh', 'hero.glb', '--out', 'bl_out', '--mode', 'turntable', '--backdrop', 'transparent', '--hdri', 'none', '--frames', '24', '--dry-run']),
            ('captions', {'plan': 'p.json', 'srt': 'c.srt', 'timebase': 'source', 'index': [0], 'strip_trailing_periods': True, 'out': 'cap_plan.json'},
             ['p.json', '--srt', 'c.srt', '--timebase', 'source', '--index', '0', '--out', 'cap_plan.json', '--strip-trailing-periods']),
            ('audio-master', {'input': 'a.wav', 'out': 'am_aac_out', 'preset': 'streaming_aac'},
             ['--input', 'a.wav', '--out', 'am_aac_out', '--preset', 'streaming_aac']),
            ('audit', {'plan': 'p.json', 'out': 'au_aac_out', 'preset': 'streaming_aac'},
             ['--plan', 'p.json', '--out', 'au_aac_out', '--preset', 'streaming_aac']),
            ('denoise-audio', {'input': 'talk.wav', 'duration': 5.0, 'backend': 'deepfilternet', 'post_filter': True, 'atten_lim_db': 80, 'out': 'dn_out'},
             ['--input', 'talk.wav', '--duration', '5.0', '--backend', 'deepfilternet', '--post-filter', '--atten-lim-db', '80', '--out', 'dn_out']),
            ('transcribe', {'input': 'talk.wav', 'out': 'tr_wx', 'language': 'zh', 'align': True, 'diarize': True, 'hf_token_env': 'HF_TOKEN'},
             ['--input', 'talk.wav', '--out', 'tr_wx', '--language', 'zh', '--align', '--diarize', '--hf-token-env', 'HF_TOKEN']),
            ('sam2', {'subcommand': 'status'}, ['status']),
            ('sam2', {'subcommand': 'segment', 'input': 'clip.mp4', 'out': 'sam_out', 'points': '100,120:1', 'model_size': 'tiny', 'dry_run': True},
             ['segment', '--input', 'clip.mp4', '--out', 'sam_out', '--points', '100,120:1', '--model-size', 'tiny', '--dry-run']),
            ('music-gen', {'subcommand': 'presets'}, ['presets']),
            ('music-gen', {'subcommand': 'generate', 'out': 'mg_out', 'preset': 'tech_launch', 'duration': 20, 'bpm': 124, 'backend': 'colab', 'dry_run': True},
             ['generate', '--out', 'mg_out', '--preset', 'tech_launch', '--duration', '20', '--bpm', '124', '--backend', 'colab', '--dry-run']),
        ]
        for op, params, expected_tokens in valid_cases:
            with self.subTest(op=op):
                tokens = api.arguments_from_params(op, params)
                self.assertEqual(tokens, expected_tokens)
                self.assertTrue(api.command_for(op, tokens))

        bad_cases = [
            ('unknown-op', {}),
            ('reverse', {}),
            ('tracking', {'input': 'a.mp4', 'bbox': [1, 2, 3], 'duration': 1.0, 'out': 'o'}),
            ('stock', {'subcommand': 'search'}),
            ('gflow', {'subcommand': 'unknown'}),
            ('gflow', {'subcommand': 'image', 'out': 'o'}),
            ('gflow', {'subcommand': 'video', 'prompt': 'x', 'out': 'o', 'aspect': '1:1'}),
            ('colab-sr', {'subcommand': 'unknown'}),
            ('colab-sr', {'subcommand': 'upscale', 'out': 'o'}),
            ('colab-sr', {'subcommand': 'upscale', 'input': 'a.mp4', 'out': 'o', 'gpu': 'RTX4090'}),
            ('colab-3d', {'subcommand': 'unknown'}),
            ('colab-3d', {'subcommand': 'shape', 'out': 'o'}),
            ('colab-3d', {'subcommand': 'render', 'out': 'o', 'hdri': 'bogus_hdr'}),
            ('mesh-avatar', {'subcommand': 'unknown'}),
            ('validate', 'not-a-dict'),
            ('validate', {}),
            ('validate', {'plan': 'p.json', 'extra': '1'}),
            ('validate', {'plan': 'p\x00.json'}),
            ('denoise-audio', {'input': 'a.wav', 'duration': 2.0, 'backend': 'invalid', 'out': 'o'}),
            ('sam2', {'subcommand': 'unknown'}),
            ('sam2', {'subcommand': 'segment', 'out': 'o'}),
            ('music-gen', {'subcommand': 'unknown'}),
            ('music-gen', {'subcommand': 'generate', 'out': 'o', 'backend': 'bogus'}),
            ('inspect', {'input': 'a', 'out': 'b', 'frames': 1.5}),
            ('reference', {'input': 'a', 'out': 'b', 'start': float('nan')}),
            ('preview', {'project': 'p.fcproj', 'out': 'o', 'times': []}),
            ('music-edit', {'subcommand': 'configure'}),
            ('auto-cut', {'input': 'talk.mp4', 'out': 'o', 'detector': 'bogus'}),
            ('matting', {'input': 'fg.mp4', 'out': 'o', 'backend': 'bogus'}),
            ('auto-reframe', {'input': 'w.mp4', 'out': 'o', 'detector': 'bogus'}),
            ('audio-master', {'input': 'a.wav', 'out': 'o', 'preset': 'bogus'}),
            ('music-structure', {'input': 'a.mp3', 'out': 'o', 'backend': 'bogus'}),
            ('sfx-search', {'library': 'lib', 'query': 'hit', 'out': 'o', 'backend': 'bogus'}),
            ('interpolate', {'input': 'a.mp4', 'out': 'o', 'backend': 'bogus'}),
            ('depth', {'input': 'a.mp4', 'out': 'o', 'backend': 'bogus'}),
            ('shot-search', {'input': 'a.mp4', 'query': 'sky', 'out': 'o', 'backend': 'bogus'}),
            ('shader-fx', {'subcommand': 'bogus'}),
            ('shader-fx', {'subcommand': 'transition', 'from': 'a.mp4', 'to': 'b.mp4', 'out': 'o', 'preset': 'bogus'}),
            ('shader-fx', {'subcommand': 'effect', 'input': 'fg.mov', 'out': 'o', 'preset': 'character_live25d'}),
            ('audit', {'plan': 'p.json', 'out': 'o', 'preset': 'bogus'}),
        ]
        for op, params in bad_cases:
            with self.subTest(op=op, params=params):
                with self.assertRaises(ValueError):
                    api.arguments_from_params(op, params)

    def test_backends_catalog_and_cli_from_unrelated_directory(self):
        static = api.backends(detect=False)
        self.assertFalse(static['detected'])
        self.assertTrue(static['read_only'])
        self.assertTrue(static['roles'])
        self.assertEqual({b['id'] for b in static['backends']},
                         {'filmcraft', 'effectcraft', 'ffmpeg'})
        with tempfile.TemporaryDirectory() as directory:
            run = subprocess.run([sys.executable, '-m', 'openedit_engine', 'backends', '--no-detect'],
                                 cwd=directory, text=True, encoding='utf-8', capture_output=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            payload = json.loads(run.stdout)
            self.assertEqual({b['id'] for b in payload['backends']},
                             {'filmcraft', 'effectcraft', 'ffmpeg'})


if __name__ == '__main__':
    unittest.main()
