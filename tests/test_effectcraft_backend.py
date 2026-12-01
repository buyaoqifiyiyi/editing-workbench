import json
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image
from openedit_engine import api

SCRIPTS = str(api.RUNTIME / 'scripts')
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import effectcraft_backend as ec
import file_hash
import runtime_core as core


class EffectCraftNativeOverlay(unittest.TestCase):
    def test_focus_target_resolves_forward_reference_and_rejects_ambiguous_bindings(self):
        camera = {'type': 'camera', 'name': 'Lens', 'focus_target': 'Subject'}
        target = {'name': 'Subject'}
        self.assertEqual(core.effectcraft_focus_targets([camera, target]), [(0, 1)])
        for layers in ([camera], [camera, target, target], [{**camera, 'focus_target': 'Lens'}],
                       [dict(target, focus_target='Lens'), camera]):
            with self.subTest(layers=layers), self.assertRaises(ValueError):
                core.effectcraft_focus_targets(layers)

    def test_key_curve_fields_validate_handles_and_native_target(self):
        valid = {'ease': [{'side': 'out', 'speed': 0, 'influence': 75, 'dim': 0}],
                 'spatial_tangents': {'out': [0, -40], 'break': True}}
        self.assertEqual(list(ec._key_curve_options(valid)),
                         [('keys.setSpatialTangents', valid['spatial_tangents']), ('keys.setEase', valid['ease'][0])])
        for key in ({'spatial_tangents': {}}, {'spatial_tangents': {'out': [0]}},
                    {'ease': [{'side': 'in', 'influence': 0}]}, {'ease': [{'side': 'in', 'influence': 101}]},
                    {'ease': [{'side': 'in', 'path': 'other'}]}):
            with self.subTest(key=key), self.assertRaises(ValueError):
                list(ec._key_curve_options(key))

    def test_2d_scale_easing_refuses_nonexistent_axis(self):
        handle = {'side': 'out', 'dim': 1, 'influence': 40}
        layer = {'type': 'null', 'keyframes': [{'path': 'scale', 'keys': [
            {'time': 0, 'value': [100, 100], 'ease': [handle]}, {'time': 1, 'value': [50, 75]}]}]}
        spec = {'name': 'Two axes', 'width': 160, 'height': 96, 'fps': 8, 'duration': 2, 'layers': [layer]}
        with tempfile.TemporaryDirectory() as folder:
            ec.build_overlay(spec, Path(folder) / 'valid', render_video=False, use_cache=False)
            handle['dim'] = 2
            with self.assertRaisesRegex(ValueError, '2 easing dimensions'):
                ec.build_overlay(spec, Path(folder) / 'invalid', render_video=False, use_cache=False)

    def test_parenting_resolves_forward_references_and_rejects_cycles(self):
        child = {'name': 'Child', 'parent': {'layer': 'Arm'}}
        arm = {'name': 'Arm', 'parent': {'layer': 'Root', 'compensate': False}}
        root = {'name': 'Root'}
        self.assertEqual(core.effectcraft_parents([child, arm, root]), [(1, 2, False), (0, 1, True)])
        for layers in ([child], [child, arm, root, root], [child, {'name': 'Arm', 'parent': {'layer': 'Child'}}],
                       [{'name': 'Only', 'parent': {'layer': 'Only'}}],
                       [{'parent': {'layer': 'Root', 'compensate': 1}}, root]):
            with self.subTest(layers=layers), self.assertRaises(ValueError):
                core.effectcraft_parents(layers)

    def test_vertex_masks_reject_ambiguous_shapes_and_partial_tangents(self):
        for mask, error in [
            ({'vertices': [], 'closed': True}, 'vertices'),
            ({'vertices': [[1, 2]], 'rect': [0, 0, 4, 4]}, 'preset'),
            ({'vertices': [[1, 2]], 'inTangents': []}, 'per vertex'),
            ({'vertices': [[1, 2]], 'outTangents': [[0, float('nan')]]}, 'finite'),
            ({'vertices': [[1, 2]], 'closed': 'false'}, 'boolean'),
            ({'feather': -3}, 'feather'),
            ({'opacity': 101}, 'opacity'),
            ({'expansion': False}, 'expansion'),
            ({'featherFalloff': 'fast'}, 'featherFalloff'),
        ]:
            with self.subTest(mask=mask), self.assertRaisesRegex(ValueError, error):
                core.validate_effectcraft_masks({'masks': [mask]}, 'overlay.layers[0]')

    def test_real_project_reuse_and_exact_source_frame(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            original = ec.build_overlay({
                'name': 'Motion', 'width': 160, 'height': 96, 'fps': 24, 'duration': 1,
                'layers': [{
                    'type': 'shape', 'kind': 'rect', 'size': [28, 24], 'fill': '#EE2211',
                    'keyframes': [{'path': 'position', 'interpolation': 'hold',
                                   'keys': [{'time': 0, 'value': [35, 48]},
                                            {'time': 0.5, 'value': [120, 48]}]}],
                }],
            }, root / 'original', render_video=False, use_cache=False)
            source = Path(original['project'])
            source_hash = file_hash.sha256(source)
            spec = {'project': source.relative_to(root).as_posix(), 'comp': 'Motion', 'duration': 0.75}
            earlier = ec.build_overlay({**spec, 'preview_frame': 11}, root / 'left',
                                       base_dir=root, render_video=False)
            later = ec.build_overlay({**spec, 'preview_frame': 12}, root / 'right', base_dir=root)
            self.assertEqual((later['comp'], later['fps'], later['width'], later['height']), ('Motion', 24, 160, 96))
            self.assertEqual((later['preview_frame'], later['preview_time'], later['duration']), (12, 0.5, 0.75))
            self.assertEqual(file_hash.sha256(source), source_hash)
            self.assertEqual(later['source_project_sha256'], source_hash)
            self.assertTrue(Path(later['project']).is_file())
            self.assertNotEqual(Path(later['project']), source)
            self.assertEqual(later['cache']['reason'], 'linked-project-media')
            self.assertEqual(later['overlay_video']['pix_fmt'], 'yuva444p12le')
            self.assertEqual(later['overlay_video']['strict_decode'], 'passed')
            with Image.open(earlier['preview_png']) as left, Image.open(later['preview_png']) as right:
                self.assertEqual(left.getpixel((35, 48))[3], 255)
                self.assertEqual(left.getpixel((120, 48))[3], 0)
                self.assertEqual(right.getpixel((35, 48))[3], 0)
                self.assertEqual(right.getpixel((120, 48))[3], 255)
            with self.assertRaisesRegex(ValueError, 'within the overlay'):
                ec.build_overlay({**spec, 'preview_frame': 18}, root / 'past-end', base_dir=root)
            with self.assertRaisesRegex(ValueError, 'mutually exclusive'):
                ec.build_overlay({**spec, 'preview_frame': 0}, root / 'two-times', base_dir=root, preview_time=0)
            self.assertFalse((root / 'past-end').exists())
            self.assertFalse((root / 'two-times').exists())

    def test_plan_resolves_relative_project_and_refuses_invalid_modes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            image = root / 'base.png'
            Image.new('RGB', (160, 96)).save(image)
            source = root / 'source.ecproj'
            source.write_text('{}', encoding='utf-8')
            base = {'schema_version': 2, 'name': 'ec-test', 'canvas': {'width': 160, 'height': 96, 'fps': 24},
                    'clips': [{'path': image.name, 'start': 0, 'duration': 1}]}
            overlay = {'start': 0, 'duration': 1, 'project': source.name, 'comp': 1, 'preview_frame': 0}
            path = root / 'plan.json'

            def validate(spec):
                path.write_text(json.dumps({**base, 'overlays': [spec]}), encoding='utf-8')
                return core.validate_plan(path)[0]

            normalized = validate(overlay)
            self.assertEqual(normalized['overlays'][0]['project'], str(source))
            self.assertIn(str(source), {record['local_path'] for record in core.provenance(normalized)})
            for change, error in (
                ({'layers': []}, 'cannot be combined'),
                ({'preview_frame': True}, 'nonnegative integer'),
                ({'comp': 0}, 'positive composition ID'),
                ({'backend': 'hyperframes'}, 'only supported with backend="effectcraft"'),
            ):
                with self.subTest(change=change), self.assertRaisesRegex(ValueError, error):
                    validate({**overlay, **change})


class EffectCraftMotionTrack(unittest.TestCase):
    def test_resolves_forward_reference_and_backward_seed_range(self):
        track = {'layer': 'Plate', 'center': [40, 30], 'direction': 'backward', 'start_frame': 2, 'end_frame': 6}
        layers = [{'name': 'Follower', 'type': 'shape', 'motion_track': track}, {'name': 'Plate', 'type': 'footage'}]
        self.assertEqual(core.effectcraft_motion_tracks(layers, 1, 8),
                         [(0, 1, {'center': [40, 30]}, 2, 6, 'backward')])
        for changes in ({'start_frame': True}, {'end_frame': 8}, {'end_frame': 1}, {'layer': 'Follower'},
                        {'center': [float('nan'), 4]}, {'search_size': [0, 15]}, {'direction': 'left'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                core.effectcraft_motion_tracks([{**layers[0], 'motion_track': {**track, **changes}}, layers[1]], 1, 8)
        with self.assertRaisesRegex(ValueError, 'same property'):
            core.effectcraft_motion_tracks([{**layers[0], 'expressions': {'transform/position': 'value'}}, layers[1]], 1, 8)


class EffectCraftTrackMatte(unittest.TestCase):
    def test_real_named_shape_masks_target_even_when_listed_after_it(self):
        spec = {'name': 'Matte', 'width': 160, 'height': 96, 'fps': 24, 'duration': 0.25,
                'layers': [
                    {'type': 'footage', 'path': 'subject.png', 'track_matte': {'layer': 'Gate'}},
                    {'type': 'shape', 'name': 'Gate', 'kind': 'ellipse', 'position': [42, 48],
                     'size': [38, 20], 'fill': '#FFFFFF'},
                ]}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            Image.new('RGB', (160, 96), (233, 33, 21)).save(root / 'subject.png')
            result = ec.build_overlay(spec, root / 'out', base_dir=root, render_video=False, use_cache=False)
            with Image.open(result['preview_png']) as frame:
                self.assertEqual(frame.getpixel((42, 48)), (233, 33, 21, 255))
                self.assertEqual(frame.getpixel((90, 48))[3], 0)
            readback = ec.exec_commands(project=result['project'])['comp']
            target = next(layer for layer in readback['layers'] if layer['name'] == 'subject.png')
            self.assertEqual(target['trackMatte']['kind'], 'Alpha Matte')

    def test_matte_reference_must_name_one_other_layer(self):
        target = {'name': 'Subject', 'track_matte': {'layer': 'Gate', 'kind': 'lumaInverted'}}
        gate = {'name': 'Gate'}
        self.assertEqual(core.effectcraft_track_mattes([target, gate]), [(0, 1, 'lumaInverted')])
        for layers in ([target], [target, gate, gate], [{**target, 'name': 'Gate'}]):
            with self.subTest(layers=layers), self.assertRaisesRegex(ValueError, 'one other layer'):
                core.effectcraft_track_mattes(layers)
