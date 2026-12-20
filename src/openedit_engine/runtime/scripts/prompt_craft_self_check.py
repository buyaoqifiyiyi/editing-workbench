"""Offline self-check for prompt_craft taxonomy, model compilers, medium safety, and prompt_guard lint."""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace as Args

import editor
import prompt_craft
import prompt_guard


def check(root):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    checks = []

    # 1. Catalog coverage
    cat = prompt_craft.list_catalog('all')
    assert len(cat['camera']) == 22, len(cat['camera'])
    assert len(cat['phase']) == 4
    assert len(cat['scale']) == 12
    assert len(cat['lens']) == 6
    assert len(cat['lighting']) == 13
    assert len(cat['film_stock']) == 11
    assert len(cat['optical_filter']) == 6
    assert len(cat['workflows']) == 4
    assert len(cat['genres']) == 10
    assert cat['model_profiles']['sora']['status'] == 'discontinued_2026_09'
    checks.append('catalog exposes full camera/phase/scale/lens/lighting/film_stock/models/workflows/genres taxonomy')

    # 2. Compile across veo, kling, wan, flux + 2d_anime / 3d_animation
    veo_res = prompt_craft.compile_shot_prompt({
        'model': 'veo', 'medium': 'live_action', 'lang': 'en',
        'scale': 'mcu', 'lens': '35mm', 'camera_move': 'dolly_in', 'phase': 'preemptive',
        'trigger': 'door creaks open', 'end_state': 'her eyes widening',
        'subject': 'a detective in a wool coat', 'action': 'turns toward the hallway',
        'environment': 'rain-streaked corridor', 'lighting': 'chiaroscuro',
        'film_stock': 'vision3_500t', 'sfx': 'hinge creak', 'duration': 6,
    })
    assert veo_res['status'] == 'passed' and not veo_res['warnings'], veo_res
    assert 'SFX:' in veo_res['prompt'] and 'no background music' in veo_res['prompt']

    kling_res = prompt_craft.compile_shot_prompt({
        'model': 'kling', 'medium': 'live_action', 'lang': 'zh',
        'camera_move': 'tracking_follow', 'subject': '黑衣剑客', 'action': '疾步穿过竹林',
        'lighting': 'rim_backlight',
    })
    assert kling_res['status'] == 'passed' and not kling_res['warnings'], kling_res

    wan_static = prompt_craft.compile_shot_prompt({
        'model': 'wan', 'medium': 'live_action', 'lang': 'en',
        'camera_move': 'static_hold', 'subject': 'steaming ceramic teapot',
        'environment': 'wooden counter',
    })
    assert 'unmoving shot' in wan_static['prompt']

    flux_res = prompt_craft.compile_shot_prompt({
        'model': 'flux', 'medium': 'live_action', 'lang': 'en',
        'scale': 'ws', 'lens': '24mm', 'camera_move': 'static_hold',
        'subject': 'cyclist paused at crossroads', 'lighting': 'soft_natural',
    })
    assert flux_res['negative_prompt'] == '' and not flux_res['warnings'], flux_res

    anime_res = prompt_craft.compile_shot_prompt({
        'model': 'veo', 'medium': '2d_anime', 'lang': 'zh',
        'scale': 'cu', 'lens': '85mm', 'camera_move': 'dolly_in',
        'lighting': 'chiaroscuro', 'film_stock': 'cel_2d',
        'subject': '少女抬眸望向窗外', 'duration': 4,
    })
    assert not anime_res['warnings'], anime_res
    assert 'mm' not in anime_res['prompt'].lower() and '浅景深' not in anime_res['prompt']

    anim3d_res = prompt_craft.compile_shot_prompt({
        'model': 'happywan', 'medium': '3d_animation', 'lang': 'en',
        'camera_move': 'pedestal_up', 'film_stock': 'vision3_500t',
        'subject': 'stylized tiny robot lifting a lantern',
    })
    assert 'stylized 3D animated' in anim3d_res['prompt'] and not anim3d_res['warnings'], anim3d_res

    omni_res = prompt_craft.compile_shot_prompt({
        'model': 'omni', 'medium': 'live_action', 'lang': 'zh',
        'scale': 'mcu', 'camera_move': 'dolly_in', 'subject': '咖啡师手冲咖啡',
        'on_screen_text': '晨间手冲', 'duration': 6,
    })
    assert omni_res['negative_prompt'] == '' and '无切镜' in omni_res['prompt'] and not omni_res['warnings'], omni_res
    checks.append('model compilers and 2d_anime / 3d_animation medium safeguards verified')

    # 3. Lint catches multi-axis camera, 2D optical leakage, Veo dialogue overflow, literal metaphor, buzzwords, and model contracts
    assert any('Multi-axis camera conflict' in w for w in prompt_guard.lint_prompt(
        'pan left while tilting up and pushing dolly in and orbiting 360', is_video=True
    ))
    assert any('2D medium optical-leakage' in w for w in prompt_guard.lint_prompt(
        '85mm shallow depth of field bokeh shot', medium='2d_anime'
    ))
    assert any('Veo dialogue budget' in w for w in prompt_guard.lint_prompt(
        '"一二三四五六七八九十一二三四五六"', model='veo', duration=4, is_video=True
    ))
    assert any('Omni 1.2 end-frame duration limit' in w for w in prompt_guard.lint_prompt(
        'slow dolly in', model='omni', duration=12, has_end_frame=True, is_video=True
    ))
    assert any('Seedance subtitle-leak' in w for w in prompt_guard.lint_prompt(
        '她说：“你好世界再见”，屏幕重复你好世界再见', model='seedance', duration=6, is_video=True
    ))
    assert any('HappyWan frame/reference conflict' in w for w in prompt_guard.lint_prompt(
        'slow dolly in', model='happywan', has_initial_frame=True, refs=['a.png'], is_video=True
    ))
    assert any('Kling O3 / Motion Control prompt length' in w for w in prompt_guard.lint_prompt(
        'X' * 2050, model='kling', submodel='kling_o3', is_video=True
    ))
    assert any('Literal-metaphor hazard' in w for w in prompt_guard.lint_prompt(
        '她像美人鱼般游过客厅', is_video=True
    ))
    assert any('Vague buzzword' in w for w in prompt_guard.lint_prompt('高级感电影感大片感画面'))
    checks.append('prompt_guard catches multi-axis camera, 2D leakage, Veo/Omni/Seedance/HappyWan/Kling rules, metaphor, and buzzwords')

    # 4. Batch shots compilation via CLI cmd_compile
    shots_file = root / 'shots.json'
    out_file = root / 'compiled_shots.json'
    shots_file.write_text(json.dumps({
        'shots': [
            {
                'id': 'S1', 'scene_id': 'hall', 'lighting': 'motivated_practical', 'model': 'veo',
                'camera_move': 'dolly_in', 'subject': '主角推开木门', 'duration': 4,
            },
            {
                'id': 'S2', 'scene_id': 'hall', 'lighting': 'motivated_practical', 'model': 'veo',
                'start_frame_from': 's1_tail.png', 'camera_move': 'rack_focus',
                'subject': '桌上的信封显露火漆印', 'duration': 4,
            },
        ]
    }, ensure_ascii=False), encoding='utf-8')
    batch_res = prompt_craft.cmd_compile(Args(
        shots=str(shots_file), cast_bible=None, out=str(out_file),
        model=None, medium=None, lang=None, scale=None, lens=None, camera_move=None,
        speed=None, phase=None, trigger=None, end_state=None, subject=None, action=None,
        environment=None, lighting=None, film_stock=None, dialogue=None, sfx=None,
        ambient=None, duration=None, aspect=None, has_initial_frame=False, ref=[],
        camera_side=None, flow_direction=None, style_notes=None,
    ))
    assert batch_res['status'] == 'passed' and out_file.is_file(), batch_res
    assert len(batch_res['shots']) == 2
    checks.append('batch storyboard compilation writes verified JSON output')

    # 5. Genre route & motion_first anti-stiff-I2V check
    cos_route = prompt_craft.recommend_workflow('beauty_cosmetics', shot_role='sensory_broll')
    assert cos_route['workflow_mode'] == 'motion_first'
    cos_stiff = prompt_guard.validate_cast_and_blocking({}, [
        {'id': 'C1', 'scene_id': 's', 'shot_role': 'sensory_broll', 'initial_frame': 'k1.png'},
        {'id': 'C2', 'scene_id': 's', 'shot_role': 'product_action', 'initial_frame': 'k2.png'},
    ], genre='beauty_cosmetics')
    assert cos_stiff['status'] == 'passed'
    assert any('Stiff I2V overlock warning' in w for w in cos_stiff['warnings'])
    assert 'asset_pack_checklist' in cos_route and 'reference_routes' in cos_route
    assert any('Camera-gear noun leakage' in w for w in prompt_guard.lint_prompt(
        '三脚架固定广角全景', model='seedance-2.5', is_video=True,
    ))
    assert any('Reference role collision' in w for w in prompt_guard.lint_prompt(
        '缓慢前推', refs=['look_scene.png', 'ref_hero_front.png'], model='seedance-2.6', is_video=True,
    ))
    assert any('Viral clean-audio discipline' in w for w in prompt_guard.lint_prompt(
        '缓慢前推少女抬头', model='seedance-2.6', is_video=True, viral_discipline=True,
    ))
    viral_bad = prompt_guard.audit_storyboard_narrative([
        {'id': 'V1', 'duration': 6, 'prompt': '黑屏淡入片名卡。'},
        {'id': 'V2', 'duration': 6, 'prompt': '冷灰空景微风飘落。'},
        {'id': 'V3', 'duration': 6, 'prompt': '黑场转场后空景静止。'},
        {'id': 'V4', 'duration': 6, 'prompt': '远景两人站立沉默。'},
    ], genre='short_drama', viral_gate=True)
    assert any('black-card' in w for w in viral_bad['warnings']), viral_bad
    assert any('concrete-anchor' in w for w in viral_bad['warnings']), viral_bad
    checks.append('genre routing, asset_modular/keyframe_anchored gates, rig-noun guard, anti-stiff-I2V, and viral discipline/gate checks verified')

    return {'status': 'passed', 'checks': checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    editor.emit(check(args.out))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
