"""Self-check for manim_render: status probe, AST scene validation, dry-run, and optional live render."""
import argparse
from pathlib import Path

import manim_render
import runtime_core as core
import runtime_paths

_SAMPLE_SCENE = '''from manim import *


class SampleVectorScene(Scene):
    def construct(self):
        title = Text("OpenEdit Manim Check", font_size=42)
        box = SurroundingRectangle(title, buff=0.3)
        self.play(Write(title))
        self.play(Create(box))
        self.wait(0.2)
'''

_SAMPLE_TEX_SCENE = '''from manim import *


class FormulaScene(Scene):
    def construct(self):
        eq = MathTex(r"E = mc^2")
        self.play(Write(eq))
'''


def check(root):
    root.mkdir(parents=True, exist_ok=False)
    status_rep = manim_render.cmd_status(argparse.Namespace())
    assert status_rep['license'] == 'MIT'
    assert isinstance(status_rep['available'], bool)

    scene_py = root / 'sample_scene.py'
    scene_py.write_text(_SAMPLE_SCENE, encoding='utf-8')
    meta = manim_render._inspect_scene_script(scene_py, 'SampleVectorScene')
    assert meta['scene'] == 'SampleVectorScene' and not meta['uses_tex']

    tex_py = root / 'tex_scene.py'
    tex_py.write_text(_SAMPLE_TEX_SCENE, encoding='utf-8')
    tex_meta = manim_render._inspect_scene_script(tex_py, 'FormulaScene')
    assert tex_meta['uses_tex']

    try:
        manim_render._inspect_scene_script(scene_py, 'MissingScene')
        raise AssertionError('Expected missing scene error')
    except ValueError as exc:
        assert 'MissingScene' in str(exc)

    dry_args = argparse.Namespace(
        script=str(scene_py), scene='SampleVectorScene', out=str(root / 'dry_out'),
        quality='h', width=1920, height=1080, fps=30.0,
        transparent=True, bg_color=None, timeout=120, dry_run=True,
    )
    dry_rep = manim_render.cmd_render(dry_args)
    assert dry_rep['status'] == 'dry_run'
    assert '-t' in dry_rep['planned_command']
    assert dry_rep['planned_output'].endswith('SampleVectorScene_rgba.mov')

    live_result = None
    if runtime_paths.discover_manim_cli() is not None:
        live_args = argparse.Namespace(
            script=str(scene_py), scene='SampleVectorScene', out=str(root / 'live_out'),
            quality='l', width=320, height=180, fps=15.0,
            transparent=True, bg_color=None, timeout=180, dry_run=False,
        )
        live_result = manim_render.cmd_render(live_args)
        assert live_result['status'] == 'passed'
        assert live_result['pix_fmt'] == 'yuva444p12le'
        assert live_result['strict_decode'] == 'passed'

    return {
        'status': 'passed',
        'manim_available': status_rep['available'],
        'latex_available': status_rep['can_render_tex'],
        'dry_run_verified': True,
        'live_render_verified': live_result is not None,
        'live_render_skipped': None if live_result is not None else 'manim CLI not installed locally',
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(argv)
    core.emit(check(args.out.resolve()))


if __name__ == '__main__':
    main()
