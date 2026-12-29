"""Headless ModernGL OpenGL 3.3 GPU shader transitions (GL-Transitions MIT) & ISF effects (MIT)."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import cv2
import moderngl
import numpy as np
from PIL import Image

import file_hash
import runtime_core as core

_NO_WIN = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
_IMAGE_EXTS = {'.png', '.jpg', '.jpeg', '.bmp', '.webp', '.tif', '.tiff'}

_VERT_GLSL = """#version 330 core
in vec2 a_pos;
out vec2 v_uv;
out vec2 isf_FragNormCoord;
void main() {
    vec2 uv = a_pos * 0.5 + 0.5;
    v_uv = uv;
    isf_FragNormCoord = uv;
    gl_Position = vec4(a_pos, 0.0, 1.0);
}
"""

_GL_TRANSITION_HEADER = """#version 330 core
#define texture2D texture
in vec2 v_uv;
out vec4 fragColor;
uniform sampler2D u_from;
uniform sampler2D u_to;
uniform float progress;
uniform float ratio;
{extra_uniforms}

vec4 getFromColor(vec2 uv) {{
    return texture(u_from, clamp(uv, 0.0, 1.0));
}}

vec4 getToColor(vec2 uv) {{
    return texture(u_to, clamp(uv, 0.0, 1.0));
}}

{body}

void main() {{
    fragColor = transition(v_uv);
}}
"""

_ISF_HEADER = """#version 330 core
#define texture2D texture
in vec2 isf_FragNormCoord;
out vec4 o_fragColor;
#define gl_FragColor o_fragColor
uniform sampler2D inputImage;
uniform sampler2D prevImage;
uniform sampler2D nextImage;
uniform sampler2D bgImage;
uniform int hasBgImage;
uniform float TIME;
uniform float DURATION;
uniform vec2 RENDERSIZE;
uniform int FRAMEINDEX;
uniform int PASSINDEX;
{extra_uniforms}

vec4 IMG_NORM_PIXEL(sampler2D img, vec2 loc) {{
    return texture(img, clamp(loc, 0.0, 1.0));
}}

vec4 IMG_PIXEL(sampler2D img, vec2 loc) {{
    return texture(img, clamp(loc / max(RENDERSIZE, vec2(1.0)), 0.0, 1.0));
}}

vec4 IMG_THIS_PIXEL(sampler2D img) {{
    return texture(img, isf_FragNormCoord);
}}

vec4 IMG_THIS_NORM_PIXEL(sampler2D img) {{
    return texture(img, isf_FragNormCoord);
}}

vec2 IMG_SIZE(sampler2D img) {{
    return vec2(textureSize(img, 0));
}}

{body}
"""

TRANSITION_PRESETS = {
    'directionalwarp': {
        'defaults': {'direction': (-1.0, 0.5), 'smoothness': 0.5},
        'glsl': """
uniform vec2 direction;
uniform float smoothness;
vec4 transition(vec2 uv) {
    vec2 v = normalize(direction + vec2(1e-5, 0.0));
    vec2 center = vec2(0.5, 0.5);
    float m = smoothstep(-smoothness, 0.0, v.x * uv.x + v.y * uv.y - (progress * (1.0 + smoothness) - (sign(v.x) * 0.5 + sign(v.y) * 0.5) * 0.0));
    float d = dot(uv - center, v) + 0.5;
    float f = smoothstep(0.0, smoothness, d - progress * (1.0 + smoothness) + smoothness);
    return mix(
        getFromColor((uv - 0.5) * (1.0 - f * 0.25) + 0.5 + v * f * 0.15),
        getToColor((uv - 0.5) * (0.75 + 0.25 * f) + 0.5 - v * (1.0 - f) * 0.15),
        smoothstep(0.0, 1.0, progress * 1.15 - f * 0.15)
    );
}
""",
    },
    'crosszoom': {
        'defaults': {'strength': 0.42},
        'glsl': """
uniform float strength;
float linear_ease(float b, float c, float d, float t) { return c * t / d + b; }
float exp_ease_in_out(float b, float c, float d, float t) {
    if (t == 0.0) return b;
    if (t == d) return b + c;
    t /= d / 2.0;
    if (t < 1.0) return c / 2.0 * pow(2.0, 10.0 * (t - 1.0)) + b;
    return c / 2.0 * (-pow(2.0, -10.0 * (t - 1.0)) + 2.0) + b;
}
float sin_ease_in_out(float b, float c, float d, float t) {
    return -c / 2.0 * (cos(3.14159265 * t / d) - 1.0) + b;
}
vec4 crossFade(vec2 uv, float dissolve) {
    return mix(getFromColor(uv), getToColor(uv), dissolve);
}
vec4 transition(vec2 uv) {
    vec2 center = vec2(linear_ease(0.25, 0.5, 1.0, progress), 0.5);
    float dissolve = exp_ease_in_out(0.0, 1.0, 1.0, progress);
    float str = sin_ease_in_out(0.0, strength, 0.5, progress);
    vec3 color = vec3(0.0);
    float total = 0.0;
    vec2 toCenter = center - uv;
    float offset = fract(sin(dot(uv, vec2(12.9898, 78.233))) * 43758.5453);
    for (float t = 0.0; t <= 16.0; t += 1.0) {
        float pct = (t + offset) / 16.0;
        float weight = 4.0 * (pct - pct * pct);
        color += crossFade(uv + toCenter * pct * str, dissolve).rgb * weight;
        total += weight;
    }
    return vec4(color / max(total, 1e-4), 1.0);
}
""",
    },
    'glitch_memories': {
        'defaults': {'strength': 0.5},
        'glsl': """
uniform float strength;
vec4 transition(vec2 p) {
    vec2 block = floor(p.xy / vec2(0.06, 0.04));
    vec2 uv_noise = block / vec2(64.0);
    uv_noise += floor(vec2(progress) * vec2(1200.0, 3500.0)) / vec2(64.0);
    vec2 dist = progress > 0.0 ? (fract(uv_noise) - 0.5) * 0.3 * (1.0 - progress) : vec2(0.0);
    vec2 red = p + dist * 0.2 * strength;
    vec2 green = p + dist * 0.35 * strength;
    vec2 blue = p + dist * 0.5 * strength;
    vec4 ca = vec4(getFromColor(red).r, getFromColor(green).g, getFromColor(blue).b, 1.0);
    vec4 cb = vec4(getToColor(red).r, getToColor(green).g, getToColor(blue).b, 1.0);
    return mix(ca, cb, smoothstep(0.15, 0.85, progress));
}
""",
    },
    'swirl': {
        'defaults': {'radius': 1.0, 'rotations': 1.5},
        'glsl': """
uniform float radius;
uniform float rotations;
vec4 transition(vec2 uv) {
    vec2 p = uv - vec2(0.5);
    float dist = length(p);
    if (dist < radius) {
        float percent = (radius - dist) / radius;
        float amt = progress <= 0.5 ? mix(0.0, 1.0, progress * 2.0) : mix(1.0, 0.0, (progress - 0.5) * 2.0);
        float theta = percent * percent * amt * rotations * 8.0 * 3.14159;
        float s = sin(theta);
        float c = cos(theta);
        p = vec2(dot(p, vec2(c, -s)), dot(p, vec2(s, c)));
    }
    p += vec2(0.5);
    return mix(getFromColor(p), getToColor(p), smoothstep(0.25, 0.75, progress));
}
""",
    },
    'radial': {
        'defaults': {'smoothness': 1.0},
        'glsl': """
uniform float smoothness;
vec4 transition(vec2 p) {
    vec2 rp = p * 2.0 - 1.0;
    float angle = atan(rp.y, rp.x);
    float pa = (progress - 0.5) * 6.2831853 - 3.14159265;
    float t = smoothstep(0.0, smoothness, angle - (progress * 2.0 - 1.0) * 3.14159265);
    return mix(getToColor(p), getFromColor(p), t);
}
""",
    },
    'zoom_in_circles': {
        'defaults': {'rings': 6.0},
        'glsl': """
uniform float rings;
vec2 zoom(vec2 uv, float amount) {
    return 0.5 + ((uv - 0.5) * (1.0 - amount));
}
vec4 transition(vec2 uv) {
    vec2 r = 2.0 * ((uv - 0.5) * vec2(ratio, 1.0));
    float d = length(r);
    float t = progress;
    if (t < 0.45) {
        float z = t / 0.45;
        float band = fract(d * rings);
        return getFromColor(zoom(uv, z * (0.25 + 0.35 * band)));
    } else if (t < 0.55) {
        return mix(getFromColor(zoom(uv, 0.5)), getToColor(zoom(uv, 0.5)), (t - 0.45) / 0.10);
    }
    float z = 1.0 - ((t - 0.55) / 0.45);
    return getToColor(zoom(uv, z * 0.45));
}
""",
    },
    'wind': {
        'defaults': {'size': 0.2},
        'glsl': """
uniform float size;
float rand(vec2 co) {
    return fract(sin(dot(co, vec2(12.9898, 78.233))) * 43758.5453);
}
vec4 transition(vec2 uv) {
    float r = rand(vec2(0.0, floor(uv.y * 120.0) / 120.0));
    float m = smoothstep(0.0, -size, uv.x * (1.0 - size) + size * r - (progress * (1.0 + size)));
    return mix(getFromColor(uv), getToColor(uv), m);
}
""",
    },
    'dreamy_zoom': {
        'defaults': {'rotation': 6.0, 'scale': 1.2},
        'glsl': """
uniform float rotation;
uniform float scale;
vec4 transition(vec2 uv) {
    float phase = progress < 0.5 ? progress * 2.0 : (1.0 - progress) * 2.0;
    float angle = sin(progress * 3.14159265) * rotation * 0.05;
    vec2 centered = uv - 0.5;
    float s = sin(angle);
    float c = cos(angle);
    vec2 rot_uv = vec2(centered.x * c - centered.y * s, centered.x * s + centered.y * c);
    vec2 z_uv = rot_uv / (1.0 + phase * (scale - 1.0)) + 0.5;
    vec4 col = mix(getFromColor(z_uv), getToColor(z_uv), smoothstep(0.35, 0.65, progress));
    col.rgb += phase * 0.08 * vec3(1.0, 0.96, 0.9);
    return col;
}
""",
    },
    'burn': {
        'defaults': {'color': (0.9, 0.4, 0.2)},
        'glsl': """
uniform vec3 color;
vec4 transition(vec2 uv) {
    return mix(
        getFromColor(uv) + vec4(progress * color, 1.0),
        getToColor(uv) + vec4((1.0 - progress) * color, 1.0),
        progress
    );
}
""",
    },
    'chromatic_split': {
        'defaults': {'strength': 0.08},
        'glsl': """
uniform float strength;
vec4 transition(vec2 uv) {
    float bell = sin(clamp(progress, 0.0, 1.0) * 3.14159265);
    float shift = bell * strength;
    vec4 ca = vec4(
        getFromColor(uv + vec2(shift, 0.0)).r,
        getFromColor(uv).g,
        getFromColor(uv - vec2(shift, 0.0)).b,
        1.0
    );
    vec4 cb = vec4(
        getToColor(uv - vec2(shift, 0.0)).r,
        getToColor(uv).g,
        getToColor(uv + vec2(shift, 0.0)).b,
        1.0
    );
    return mix(ca, cb, smoothstep(0.2, 0.8, progress));
}
""",
    },
    # The presets below are original implementations written for this engine (same MIT terms as the
    # file), following the GL-Transitions `transition(uv)` contract; no third-party GLSL was copied.
    'whip_pan': {
        'defaults': {'direction': [1.0, 0.0], 'blur': 0.35},
        'glsl': """
uniform vec2 direction;
uniform float blur;
vec4 strip_wp(vec2 q, vec2 dir) {
    if (q.x >= 0.0 && q.x <= 1.0 && q.y >= 0.0 && q.y <= 1.0) return getFromColor(q);
    return getToColor(q - dir);
}
vec4 transition(vec2 uv) {
    vec2 dir = abs(direction.x) >= abs(direction.y) ? vec2(sign(direction.x + 1e-6), 0.0) : vec2(0.0, sign(direction.y));
    float p = progress;
    float e = p < 0.5 ? 4.0 * p * p * p : 1.0 - pow(-2.0 * p + 2.0, 3.0) / 2.0;
    float bell = sin(p * 3.14159265);
    // 48 taps keep the gap between ghost copies small at peak blur; interleaved gradient noise on
    // gl_FragCoord is float-precision safe (a sin() hash on large arguments collapses into stripes)
    float jit = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715))));
    vec4 acc = vec4(0.0);
    for (int i = 0; i < 48; i++) {
        float k = ((float(i) + jit) / 48.0 - 0.5) * blur * bell;
        acc += strip_wp(uv + dir * (e + k), dir);
    }
    return vec4(acc.rgb / 48.0, 1.0);
}
""",
    },
    'flash_white': {
        'defaults': {'intensity': 1.0, 'width': 6.0},
        'glsl': """
uniform float intensity;
uniform float width;
vec4 transition(vec2 uv) {
    float f = exp(-pow((progress - 0.5) * width, 2.0)) * intensity;
    vec4 c = progress < 0.5 ? getFromColor(uv) : getToColor(uv);
    return vec4(mix(c.rgb, vec3(1.0), clamp(f, 0.0, 1.0)), 1.0);
}
""",
    },
    'pixelize': {
        'defaults': {'minCells': 12.0},
        'glsl': """
uniform float minCells;
vec4 transition(vec2 uv) {
    float d = min(progress, 1.0 - progress);
    float s = pow(clamp(2.0 * d, 0.0, 1.0), 0.6);
    vec2 grid = vec2(ratio, 1.0) * mix(480.0, minCells, s);
    vec2 p = s > 0.02 ? (floor(uv * grid) + 0.5) / grid : uv;
    return mix(getFromColor(p), getToColor(p), smoothstep(0.4, 0.6, progress));
}
""",
    },
    'ripple': {
        'defaults': {'amplitude': 60.0, 'speed': 40.0, 'strength': 0.03},
        'glsl': """
uniform float amplitude;
uniform float speed;
uniform float strength;
vec4 transition(vec2 uv) {
    vec2 dir = (uv - vec2(0.5)) * vec2(ratio, 1.0);
    float dist = length(dir);
    vec2 off = dist > 1e-4 ? dir / dist * sin(dist * amplitude - progress * speed) * strength * sin(progress * 3.14159265) : vec2(0.0);
    off.x /= ratio;
    return mix(getFromColor(uv + off), getToColor(uv + off), smoothstep(0.2, 0.8, progress));
}
""",
    },
    'noise_dissolve': {
        'defaults': {'edge': 0.12, 'scale': 6.0, 'glow': 0.8},
        'glsl': """
uniform float edge;
uniform float scale;
uniform float glow;
float h_nd(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}
float vn_nd(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(h_nd(i), h_nd(i + vec2(1.0, 0.0)), f.x), mix(h_nd(i + vec2(0.0, 1.0)), h_nd(i + vec2(1.0, 1.0)), f.x), f.y);
}
vec4 transition(vec2 uv) {
    vec2 q = uv * vec2(ratio, 1.0) * scale;
    float n = 0.5 * vn_nd(q) + 0.25 * vn_nd(q * 2.03) + 0.125 * vn_nd(q * 4.01) + 0.0625 * vn_nd(q * 8.07);
    n /= 0.9375;
    float t = progress * (1.0 + edge) - edge;
    float m = smoothstep(t, t + edge, n);
    vec4 c = mix(getToColor(uv), getFromColor(uv), m);
    float rim = 1.0 - abs(m * 2.0 - 1.0);
    return vec4(clamp(c.rgb + rim * glow * vec3(1.0, 0.62, 0.28), 0.0, 1.0), 1.0);
}
""",
    },
    'doorway': {
        'defaults': {'depth': 0.75},
        'glsl': """
uniform float depth;
vec4 transition(vec2 uv) {
    float e = progress * progress * (3.0 - 2.0 * progress);
    float hw = 0.5 * e;
    if (uv.x < 0.5 - hw) return getFromColor(uv + vec2(hw, 0.0));
    if (uv.x > 0.5 + hw) return getFromColor(uv - vec2(hw, 0.0));
    float z = mix(depth, 1.0, e);
    return getToColor((uv - 0.5) * z + 0.5);
}
""",
    },
    'slice_shift': {
        'defaults': {'count': 9.0, 'stagger': 0.4},
        'glsl': """
uniform float count;
uniform float stagger;
vec4 transition(vec2 uv) {
    float band = floor(uv.y * count);
    float delay = fract(sin(band * 78.233 + 1.7) * 43758.5453) * stagger;
    float p = clamp((progress - delay) / max(1.0 - stagger, 0.05), 0.0, 1.0);
    p = p * p * (3.0 - 2.0 * p);
    float dir = mod(band, 2.0) < 1.0 ? 1.0 : -1.0;
    vec2 a = uv + vec2(dir * p, 0.0);
    if (a.x >= 0.0 && a.x <= 1.0) return getFromColor(a);
    return getToColor(a - vec2(dir, 0.0));
}
""",
    },
    'circle_iris': {
        'defaults': {'smoothness': 0.08, 'center': [0.5, 0.5]},
        'glsl': """
uniform float smoothness;
uniform vec2 center;
vec4 transition(vec2 uv) {
    vec2 d = (uv - center) * vec2(ratio, 1.0);
    // farthest corner from center (aspect-corrected), so the iris finishes exactly at progress=1
    vec2 far = max(center, 1.0 - center) * vec2(ratio, 1.0);
    float r = progress * (length(far) + smoothness);
    float m = smoothstep(r - smoothness, r, length(d));
    return mix(getToColor(uv), getFromColor(uv), m);
}
""",
    },
    'venetian_blinds': {
        'defaults': {'count': 12.0, 'smoothness': 0.08, 'vertical': 0.0},
        'glsl': """
uniform float count;
uniform float smoothness;
uniform float vertical;
vec4 transition(vec2 uv) {
    float axis = mix(uv.y, uv.x, step(0.5, vertical));
    // every slat is an identical repeating stripe 0..1; all slats wipe open in sync, classic venetian-blinds look
    float band = fract(axis * count);
    float edge = smoothstep(progress - smoothness, progress, band);
    return mix(getToColor(uv), getFromColor(uv), edge);
}
""",
    },
    'luma_highlight': {
        'defaults': {'smoothness': 0.30, 'edge_glow': 0.065, 'from_weight': 0.75},
        'glsl': """
uniform float smoothness;
uniform float edge_glow;
uniform float from_weight;
vec4 transition(vec2 uv) {
    vec4 a = getFromColor(uv);
    vec4 b = getToColor(uv);
    float la = dot(a.rgb, vec3(0.2126, 0.7152, 0.0722));
    float lb = dot(b.rgb, vec3(0.2126, 0.7152, 0.0722));
    float w = clamp(from_weight, 0.0, 1.0);
    float luma = clamp(w * la + (1.0 - w) * lb, 0.0, 1.0);
    float sm = max(smoothness, 0.01);
    float thresh = mix(1.02, -sm - 0.02, progress);
    float m = smoothstep(thresh, thresh + sm, luma);
    float band = m * (1.0 - m) * 4.0 * edge_glow * sin(clamp(progress, 0.0, 1.0) * 3.14159265);
    vec3 rgb = clamp(mix(a.rgb, b.rgb, m) + vec3(1.0, 0.96, 0.90) * band, 0.0, 1.0);
    return vec4(rgb, 1.0);
}
""",
    },
    'luma_shadow': {
        'defaults': {'smoothness': 0.32, 'from_weight': 0.70},
        'glsl': """
uniform float smoothness;
uniform float from_weight;
vec4 transition(vec2 uv) {
    vec4 a = getFromColor(uv);
    vec4 b = getToColor(uv);
    float la = dot(a.rgb, vec3(0.2126, 0.7152, 0.0722));
    float lb = dot(b.rgb, vec3(0.2126, 0.7152, 0.0722));
    float w = clamp(from_weight, 0.0, 1.0);
    float invLuma = 1.0 - clamp(w * la + (1.0 - w) * lb, 0.0, 1.0);
    float sm = max(smoothness, 0.01);
    float thresh = mix(1.02, -sm - 0.02, progress);
    float m = smoothstep(thresh, thresh + sm, invLuma);
    return vec4(mix(a.rgb, b.rgb, m), 1.0);
}
""",
    },
    'organic_diagonal_wipe': {
        'defaults': {'smoothness': 0.28, 'noise_scale': 3.4, 'noise_amp': 0.16, 'angle_x': 0.62},
        'glsl': """
uniform float smoothness;
uniform float noise_scale;
uniform float noise_amp;
uniform float angle_x;
float odw_hash(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}
float odw_noise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(
        mix(odw_hash(i), odw_hash(i + vec2(1.0, 0.0)), f.x),
        mix(odw_hash(i + vec2(0.0, 1.0)), odw_hash(i + vec2(1.0, 1.0)), f.x),
        f.y
    );
}
vec4 transition(vec2 uv) {
    vec2 q = uv * vec2(ratio, 1.0) * max(noise_scale, 0.5);
    float n = 0.65 * odw_noise(q) + 0.35 * odw_noise(q * 2.13 + 7.4);
    float ax = clamp(angle_x, 0.0, 1.0);
    float diag = uv.x * ax + (1.0 - uv.y) * (1.0 - ax);
    float field = diag + (n - 0.5) * noise_amp;
    float sm = max(smoothness, 0.01);
    float max_n = 0.5 * abs(noise_amp);
    float thresh = mix(-sm - max_n - 0.02, 1.0 + max_n + 0.02, progress);
    float m = 1.0 - smoothstep(thresh, thresh + sm, field);
    return mix(getFromColor(uv), getToColor(uv), m);
}
""",
    },
    'crystal_prism_dissolve': {
        'defaults': {'scale': 5.2, 'edge': 0.24, 'glow': 0.18, 'glow_color': (0.58, 0.86, 1.0)},
        'glsl': """
uniform float scale;
uniform float edge;
uniform float glow;
uniform vec3 glow_color;
float cpd_hash(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}
float cpd_noise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(
        mix(cpd_hash(i), cpd_hash(i + vec2(1.0, 0.0)), f.x),
        mix(cpd_hash(i + vec2(0.0, 1.0)), cpd_hash(i + vec2(1.0, 1.0)), f.x),
        f.y
    );
}
vec4 transition(vec2 uv) {
    vec2 p = uv * vec2(ratio, 1.0);
    vec2 q = mat2(0.7071, -0.7071, 0.7071, 0.7071) * p * max(scale, 0.5);
    float n = 0.50 * cpd_noise(q) + 0.28 * cpd_noise(q * 2.07 + 3.1) + 0.14 * cpd_noise(q * 4.19) + 0.08 * cpd_noise(q * 8.03);
    float ed = max(edge, 0.01);
    float thresh = mix(-ed - 0.02, 1.02, progress);
    float m = 1.0 - smoothstep(thresh, thresh + ed, n);
    vec4 a = getFromColor(uv);
    vec4 b = getToColor(uv);
    float band = m * (1.0 - m) * 4.0 * glow * sin(clamp(progress, 0.0, 1.0) * 3.14159265);
    return vec4(clamp(mix(a.rgb, b.rgb, m) + glow_color * band, 0.0, 1.0), 1.0);
}
""",
    },
    'anamorphic_whip': {
        'defaults': {
            'direction': (1.0, 0.0),
            'strength': 0.30,
            'flare_intensity': 0.45,
            'flare_color': (0.45, 0.76, 1.0),
            'chroma': 0.016,
        },
        'glsl': """
uniform vec2 direction;
uniform float strength;
uniform float flare_intensity;
uniform vec3 flare_color;
uniform float chroma;
vec4 transition(vec2 uv) {
    float p = clamp(progress, 0.0, 1.0);
    float vel = pow(sin(p * 3.14159265), 1.6);
    vec2 dir = normalize(direction + vec2(1e-5, 0.0));
    vec2 step_uv = dir * strength * vel * 0.25;
    vec3 accA = vec3(0.0);
    vec3 accB = vec3(0.0);
    float wsum = 0.0;
    for (int i = -4; i <= 4; i++) {
        float fi = float(i) / 4.0;
        float w = 1.0 - abs(fi) * 0.65;
        vec2 off = step_uv * fi;
        vec2 chr = dir * (chroma * vel * (1.0 + abs(fi) * 0.5));
        float rA = getFromColor(uv + off + chr).r;
        float gA = getFromColor(uv + off).g;
        float bA = getFromColor(uv + off - chr).b;
        accA += vec3(rA, gA, bA) * w;
        float rB = getToColor(uv - step_uv * 0.45 + off + chr).r;
        float gB = getToColor(uv - step_uv * 0.45 + off).g;
        float bB = getToColor(uv - step_uv * 0.45 + off - chr).b;
        accB += vec3(rB, gB, bB) * w;
        wsum += w;
    }
    vec3 colA = accA / wsum;
    vec3 colB = accB / wsum;
    float m = smoothstep(0.28, 0.72, p);
    vec3 baseCol = mix(colA, colB, m);
    float streak = 0.0;
    for (int k = -3; k <= 3; k++) {
        float fk = float(k) / 3.0;
        vec2 s_uv = vec2(clamp(uv.x + fk * 0.14 * vel, 0.0, 1.0), uv.y);
        vec3 s = mix(getFromColor(s_uv).rgb, getToColor(s_uv).rgb, m);
        float br = max(s.r, max(s.g, s.b));
        streak += smoothstep(0.55, 0.98, br) * (1.0 - abs(fk) * 0.45);
    }
    streak = (streak / 7.0) * flare_intensity * vel;
    return vec4(clamp(baseCol + flare_color * streak, 0.0, 1.0), 1.0);
}
""",
    },
    'diagonal_slice_shear': {
        'defaults': {
            'angleDeg': 6.5,
            'cutY': 0.50,
            'feather': 0.008,
            'shiftAmount': 0.55,
            'blurSamples': 9.0,
            'blurStrength': 0.045,
        },
        'glsl': """
uniform float angleDeg;
uniform float cutY;
uniform float feather;
uniform float shiftAmount;
uniform float blurSamples;
uniform float blurStrength;
vec2 _mirror_uv(vec2 p) {
    return 1.0 - abs(mod(p, 2.0) - 1.0);
}
vec4 transition(vec2 uv) {
    float p = clamp(progress, 0.0, 1.0);
    float rad = radians(angleDeg);
    vec2 dir = vec2(cos(rad), sin(rad));
    vec2 nrm = vec2(-dir.y, dir.x);
    float sd = dot(uv - vec2(0.5, cutY), nrm);
    float side = smoothstep(-max(feather, 1e-4), max(feather, 1e-4), sd);
    float sgn = side * 2.0 - 1.0;
    bool is_out = (p < 0.5);
    float local_t = is_out ? (p * 2.0) : ((1.0 - p) * 2.0);
    float disp_curve = pow(clamp(local_t, 0.0, 1.0), 2.6);
    float vel = 2.6 * pow(clamp(local_t, 0.001, 1.0), 1.6);
    float shift = (is_out ? 1.0 : -1.0) * sgn * shiftAmount * disp_curve;
    vec2 base_uv = uv - dir * shift;
    int taps = int(clamp(blurSamples, 3.0, 15.0));
    float half_t = 0.5 * float(taps - 1);
    vec2 blur_vec = dir * blurStrength * clamp(vel * 0.65, 0.0, 1.5);
    vec4 acc = vec4(0.0);
    float wsum = 0.0;
    for (int i = 0; i < 15; i++) {
        if (i >= taps) break;
        float fi = (float(i) - half_t) / max(half_t, 1.0);
        float w = 1.0 - abs(fi) * 0.45;
        vec2 suv = _mirror_uv(base_uv + blur_vec * fi);
        acc += (is_out ? getFromColor(suv) : getToColor(suv)) * w;
        wsum += w;
    }
    return acc / max(wsum, 1e-5);
}
""",
    },
    'suction_shake': {
        'defaults': {
            'bend': -0.80,
            'shakeAmp': 0.065,
            'shakeFreq': 48.0,
            'blurSamples': 9.0,
            'cutPoint': 0.50,
        },
        'glsl': """
uniform float bend;
uniform float shakeAmp;
uniform float shakeFreq;
uniform float blurSamples;
uniform float cutPoint;
vec2 _mirror_uv_s(vec2 p) {
    return 1.0 - abs(mod(p, 2.0) - 1.0);
}
vec4 transition(vec2 uv) {
    float p = clamp(progress, 0.0, 1.0);
    float cp = clamp(cutPoint, 0.2, 0.8);
    if (p < cp) {
        float u = clamp(p / cp, 0.0, 1.0);
        float k = u * u * (3.0 - 2.0 * u);
        k = mix(k, u * u * u, 0.45);
        vec2 d = uv - vec2(0.5);
        float r2 = dot(d, d) * 2.0;
        vec2 suv = vec2(0.5) + d * (1.0 + (-bend) * k * max(1.0 - r2, 0.0));
        return getFromColor(_mirror_uv_s(suv));
    }
    float t2 = clamp((p - cp) / max(1.0 - cp, 1e-4), 0.0, 1.0);
    float env = exp(-5.5 * t2);
    float dx = env * sin(t2 * shakeFreq) * shakeAmp;
    vec2 center_uv = uv + vec2(dx, 0.0);
    int taps = int(clamp(blurSamples, 3.0, 15.0));
    float half_t = 0.5 * float(taps - 1);
    vec2 blur_v = vec2(shakeAmp * env * 0.85, 0.0);
    vec4 acc = vec4(0.0);
    float wsum = 0.0;
    for (int i = 0; i < 15; i++) {
        if (i >= taps) break;
        float fi = (float(i) - half_t) / max(half_t, 1.0);
        float w = 1.0 - abs(fi) * 0.45;
        acc += getToColor(_mirror_uv_s(center_uv + blur_v * fi)) * w;
        wsum += w;
    }
    return acc / max(wsum, 1e-5);
}
""",
    },
    'rotating_jaws': {
        'defaults': {
            'minOpen': 0.25,
            'startAngle': 0.0,
            'midAngle': 90.0,
            'endAngle': 150.0,
            'flashWhite': 1.0,
            'barColor': (0.0, 0.0, 0.0),
            'peakColor': (1.0, 1.0, 1.0),
        },
        'glsl': """
uniform float minOpen;
uniform float startAngle;
uniform float midAngle;
uniform float endAngle;
uniform float flashWhite;
uniform vec3 barColor;
uniform vec3 peakColor;
vec4 transition(vec2 uv) {
    float p = clamp(progress, 0.0, 1.0);
    float half_u = (p < 0.5) ? (p * 2.0) : ((1.0 - p) * 2.0);
    float ease_u = half_u * half_u * (3.0 - 2.0 * half_u);
    float open_amt = mix(1.0, clamp(minOpen, 0.02, 0.9), ease_u);
    float deg = (p < 0.5)
        ? mix(startAngle, midAngle, ease_u)
        : mix(midAngle, endAngle, 1.0 - ease_u);
    float rad = radians(deg);
    vec2 nrm = vec2(cos(rad), sin(rad));
    vec2 aspect_uv = vec2((uv.x - 0.5) * ratio, uv.y - 0.5);
    float d = abs(dot(aspect_uv, nrm));
    float thresh = open_amt * 0.5 * mix(1.0, ratio, abs(nrm.x));
    float aa = 0.004;
    float bar_mask = smoothstep(thresh - aa, thresh + aa, d);
    vec4 scene = (p < 0.5) ? getFromColor(uv) : getToColor(uv);
    float cusp = pow(max(1.0 - abs(p - 0.5) * 2.0, 0.0), 3.0) * clamp(flashWhite, 0.0, 1.0);
    vec3 col_bar = mix(barColor, peakColor, cusp);
    return vec4(mix(scene.rgb, col_bar, bar_mask), 1.0);
}
""",
    },
}

ISF_PRESETS = {
    'halation_bloom': """/*{
  "DESCRIPTION": "Warm 35mm film halation & soft specular bloom (ISF MIT)",
  "INPUTS": [
    {"NAME": "intensity", "TYPE": "float", "DEFAULT": 0.65, "MIN": 0.0, "MAX": 2.0},
    {"NAME": "threshold", "TYPE": "float", "DEFAULT": 0.8, "MIN": 0.1, "MAX": 0.98},
    {"NAME": "radius", "TYPE": "float", "DEFAULT": 8.0, "MIN": 0.5, "MAX": 32.0},
    {"NAME": "tint_red", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.0, "MAX": 1.5}
  ]
}*/
// Highlight extraction: soft knee above threshold, squared so mid-bright skin
// barely contributes while speculars / light sources dominate.
float bright_mask(vec3 s) {
    float luma = max(dot(s, vec3(0.2126, 0.7152, 0.0722)), max(s.r, max(s.g, s.b)) * 0.85);
    float k = clamp((luma - threshold) / max(1.0 - threshold, 1e-3), 0.0, 1.0);
    return k * k;
}
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 base = IMG_NORM_PIXEL(inputImage, uv);
    // radius = spread unit in pixels; halo reaches ~6x radius (48px at default)
    vec2 px = 1.0 / max(RENDERSIZE, vec2(1.0));
    float reach = radius * 6.0;
    vec3 glow = vec3(0.0);
    float wsum = 0.0;
    // 48-tap golden-angle spiral: wide, smooth falloff in a single pass
    for (int i = 0; i < 48; i++) {
        float fi = float(i) + 0.5;
        float r = sqrt(fi / 48.0);
        float a = fi * 2.39996323;
        vec2 o = vec2(cos(a), sin(a)) * r * reach;
        float w = exp(-2.2 * r * r);
        vec3 s = IMG_NORM_PIXEL(inputImage, uv + o * px).rgb;
        glow += s * bright_mask(s) * w;
        wsum += w;
    }
    glow /= max(wsum, 1e-4);
    vec3 halation = clamp(glow * vec3(1.15 * tint_red + 0.15, 0.52, 0.24) * intensity * 1.6, 0.0, 1.0);
    // screen blend: lifts dark surroundings into a glow, never clips bright skin to white
    vec3 out_rgb = 1.0 - (1.0 - clamp(base.rgb, 0.0, 1.0)) * (1.0 - halation);
    float halo_alpha = clamp(max(base.a, dot(halation, vec3(0.3333)) * 1.4), 0.0, 1.0);
    gl_FragColor = vec4(out_rgb, halo_alpha);
}
""",
    'light_leak': """/*{
  "DESCRIPTION": "Organic film light leak: drifting warm edge blobs with flicker and streaks, screen-blended",
  "INPUTS": [
    {"NAME": "intensity", "TYPE": "float", "DEFAULT": 0.6, "MIN": 0.0, "MAX": 1.5},
    {"NAME": "speed", "TYPE": "float", "DEFAULT": 0.35, "MIN": 0.0, "MAX": 3.0},
    {"NAME": "seed", "TYPE": "float", "DEFAULT": 3.0, "MIN": 0.0, "MAX": 100.0},
    {"NAME": "warmth", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "flash", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0}
  ]
}*/
float hash_ll(float n) {
    return fract(sin(n * 91.345 + seed * 17.13) * 43758.5453);
}
float noise_ll(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float n = i.x + i.y * 57.0;
    return mix(mix(hash_ll(n), hash_ll(n + 1.0), f.x), mix(hash_ll(n + 57.0), hash_ll(n + 58.0), f.x), f.y);
}
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 base = IMG_NORM_PIXEL(inputImage, uv);
    float aspect = RENDERSIZE.x / max(RENDERSIZE.y, 1.0);
    float t = TIME * speed;
    vec3 leak = vec3(0.0);
    for (int i = 0; i < 3; i++) {
        float fi = float(i);
        vec2 c = vec2(hash_ll(fi * 3.1) * 1.4 - 0.2 + 0.35 * sin(t * (0.6 + 0.3 * fi) + fi * 2.0),
                      hash_ll(fi * 7.7) * 1.2 - 0.1 + 0.25 * cos(t * (0.5 + 0.2 * fi) + fi));
        // leaks live near the frame edges, like light entering at the film gate
        c.x = mix(c.x, step(0.5, c.x) * 1.1 - 0.05, 0.6);
        vec2 d = (uv - c) * vec2(aspect, 1.0);
        float r = 0.35 + 0.25 * hash_ll(fi * 11.0);
        float blob = exp(-dot(d, d) / (r * r));
        vec3 warm = mix(vec3(1.0, 0.35, 0.08), vec3(1.0, 0.78, 0.38), hash_ll(fi * 5.3));
        leak += mix(vec3(1.0, 0.45, 0.75), warm, warmth) * blob;
    }
    float flick = 0.75 + 0.25 * noise_ll(vec2(t * 3.0, seed));
    float streak = noise_ll(vec2(uv.x * 3.0 + t, uv.y * 0.6)) * 0.5 + 0.5;
    leak = clamp(leak * flick * streak * intensity + vec3(1.0, 0.85, 0.7) * flash, 0.0, 1.0);
    vec3 o = 1.0 - (1.0 - clamp(base.rgb, 0.0, 1.0)) * (1.0 - leak);
    gl_FragColor = vec4(o, max(base.a, dot(leak, vec3(0.3333))));
}
""",
    'impact_shake': """/*{
  "DESCRIPTION": "Decaying impact camera shake (position + roll) with shutter motion blur and edge-safe overscan",
  "INPUTS": [
    {"NAME": "amplitude", "TYPE": "float", "DEFAULT": 28.0, "MIN": 0.0, "MAX": 120.0},
    {"NAME": "frequency", "TYPE": "float", "DEFAULT": 24.0, "MIN": 1.0, "MAX": 60.0},
    {"NAME": "decay", "TYPE": "float", "DEFAULT": 0.35, "MIN": 0.05, "MAX": 5.0},
    {"NAME": "start", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 30.0},
    {"NAME": "rotation", "TYPE": "float", "DEFAULT": 1.2, "MIN": 0.0, "MAX": 8.0},
    {"NAME": "blur", "TYPE": "float", "DEFAULT": 0.6, "MIN": 0.0, "MAX": 1.5}
  ]
}*/
float h_sk(float n) {
    return fract(sin(n * 12.9898) * 43758.5453) * 2.0 - 1.0;
}
float n_sk(float x, float s) {
    float i = floor(x);
    float f = fract(x);
    f = f * f * (3.0 - 2.0 * f);
    return mix(h_sk(i + s), h_sk(i + 1.0 + s), f);
}
float env_sk(float t) {
    float lt = t - start;
    if (lt < 0.0) return 0.0;
    float e = max(0.0, 1.0 - lt / decay);
    return e * e;
}
vec3 shake_at(float t) {
    float lt = max(t - start, 0.0) * frequency;
    float e = env_sk(t);
    return vec3(n_sk(lt, 3.7) * amplitude * e, n_sk(lt, 91.1) * amplitude * e, n_sk(lt * 0.7, 47.3) * radians(rotation) * e);
}
vec2 warp_sk(vec2 uv, vec3 s, float zoom) {
    vec2 p = (uv - 0.5) * RENDERSIZE;
    float cs = cos(s.z);
    float sn = sin(s.z);
    p = vec2(cs * p.x - sn * p.y, sn * p.x + cs * p.y) / zoom - s.xy;
    return p / max(RENDERSIZE, vec2(1.0)) + 0.5;
}
void main() {
    vec2 uv = isf_FragNormCoord;
    float e = env_sk(TIME);
    // overscan just enough to hide the frame edge at the current shake strength
    float zoom = 1.0 + e * (amplitude * 2.2 / max(min(RENDERSIZE.x, RENDERSIZE.y), 1.0) + radians(rotation) * 0.6);
    vec4 acc = vec4(0.0);
    float shutter = blur / 48.0;
    for (int i = 0; i < 6; i++) {
        float k = float(i) / 5.0;
        acc += IMG_NORM_PIXEL(inputImage, warp_sk(uv, shake_at(TIME - shutter * k), zoom));
    }
    gl_FragColor = acc / 6.0;
}
""",
    'handheld_shake': """/*{
  "DESCRIPTION": "Continuous handheld camera life (multi-octave smooth noise on position + roll, S_Shake style); decay>0 fades it out after start. Pixel amplitude is at 1080p and auto-scaled",
  "INPUTS": [
    {"NAME": "amplitude", "TYPE": "float", "DEFAULT": 9.0, "MIN": 0.0, "MAX": 80.0},
    {"NAME": "frequency", "TYPE": "float", "DEFAULT": 2.2, "MIN": 0.2, "MAX": 12.0},
    {"NAME": "rotation", "TYPE": "float", "DEFAULT": 0.35, "MIN": 0.0, "MAX": 5.0},
    {"NAME": "start", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 30.0},
    {"NAME": "decay", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 10.0},
    {"NAME": "seed", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.0, "MAX": 100.0}
  ]
}*/
float h_hh(float n) {
    return fract(sin(n * 12.9898) * 43758.5453) * 2.0 - 1.0;
}
float n_hh(float x, float s) {
    float i = floor(x);
    float f = fract(x);
    f = f * f * (3.0 - 2.0 * f);
    return mix(h_hh(i + s), h_hh(i + 1.0 + s), f);
}
float fbm_hh(float x, float s) {
    return n_hh(x, s) * 0.6 + n_hh(x * 2.07, s + 17.0) * 0.28 + n_hh(x * 4.13, s + 41.0) * 0.12;
}
void main() {
    vec2 uv = isf_FragNormCoord;
    float lt = TIME - start;
    float e = 0.0;
    if (lt >= 0.0) {
        e = decay <= 0.001 ? 1.0 : pow(max(0.0, 1.0 - lt / decay), 2.0);
    }
    float minrs = max(min(RENDERSIZE.x, RENDERSIZE.y), 1.0);
    float k = minrs / 1080.0;
    float ph = max(lt, 0.0) * frequency;
    float sd = seed * 7.0;
    vec2 off = vec2(fbm_hh(ph, sd), fbm_hh(ph, sd + 53.0)) * amplitude * k * e;
    float rot = fbm_hh(ph * 0.8, sd + 101.0) * radians(rotation) * e;
    float zoom = 1.0 + e * (amplitude * k * 2.2 / minrs + radians(rotation) * 0.6);
    vec2 p = (uv - 0.5) * RENDERSIZE;
    float cs = cos(rot);
    float sn = sin(rot);
    p = vec2(cs * p.x - sn * p.y, sn * p.x + cs * p.y) / zoom - off;
    gl_FragColor = IMG_NORM_PIXEL(inputImage, p / max(RENDERSIZE, vec2(1.0)) + 0.5);
}
""",
    'twitch': """/*{
  "DESCRIPTION": "Twitch-style random per-step glitch jumps: position snap, zoom kick, RGB split and exposure flash; decay=0 runs continuously (7.11 reference), decay>0 fades after a hit (frieren 80->0 in 0.42s). Pixel sizes at 1080p, auto-scaled",
  "INPUTS": [
    {"NAME": "amount", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.0, "MAX": 1.5},
    {"NAME": "rate", "TYPE": "float", "DEFAULT": 12.0, "MIN": 1.0, "MAX": 30.0},
    {"NAME": "chance", "TYPE": "float", "DEFAULT": 0.7, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "shift", "TYPE": "float", "DEFAULT": 24.0, "MIN": 0.0, "MAX": 200.0},
    {"NAME": "zoomKick", "TYPE": "float", "DEFAULT": 0.06, "MIN": 0.0, "MAX": 0.4},
    {"NAME": "rgbSplit", "TYPE": "float", "DEFAULT": 10.0, "MIN": 0.0, "MAX": 60.0},
    {"NAME": "flash", "TYPE": "float", "DEFAULT": 0.35, "MIN": 0.0, "MAX": 1.5},
    {"NAME": "start", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 30.0},
    {"NAME": "decay", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 10.0},
    {"NAME": "seed", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.0, "MAX": 100.0}
  ]
}*/
float h_tw(float n) {
    return fract(sin(n * 78.233 + seed * 13.17) * 43758.5453);
}
void main() {
    vec2 uv = isf_FragNormCoord;
    float lt = TIME - start;
    float e = 0.0;
    if (lt >= 0.0) {
        e = decay <= 0.001 ? 1.0 : pow(max(0.0, 1.0 - lt / decay), 2.0);
    }
    float stp = floor(max(lt, 0.0) * rate);
    float hit = h_tw(stp * 1.7 + 3.1) < chance ? 1.0 : 0.0;
    float a = amount * e * hit;
    float minrs = max(min(RENDERSIZE.x, RENDERSIZE.y), 1.0);
    float k = minrs / 1080.0;
    vec2 off = (vec2(h_tw(stp + 11.0), h_tw(stp + 29.0)) * 2.0 - 1.0) * shift * k * a;
    float z = 1.0 + zoomKick * a * h_tw(stp + 47.0) + 2.0 * shift * k * a / minrs;
    vec2 q = ((uv - 0.5) * RENDERSIZE / z - off) / max(RENDERSIZE, vec2(1.0)) + 0.5;
    vec2 dir = normalize(vec2(h_tw(stp + 61.0) * 2.0 - 1.0, (h_tw(stp + 73.0) * 2.0 - 1.0) * 0.35) + vec2(1e-4));
    vec2 sp = dir * rgbSplit * k * a / max(RENDERSIZE, vec2(1.0));
    vec4 c = IMG_NORM_PIXEL(inputImage, q);
    float r = IMG_NORM_PIXEL(inputImage, q + sp).r;
    float b = IMG_NORM_PIXEL(inputImage, q - sp).b;
    vec3 col = vec3(r, c.g, b);
    float fl = flash * a * step(0.55, h_tw(stp + 89.0));
    col = col + (1.0 - col) * fl * 0.6 + col * fl * 0.4;
    gl_FragColor = vec4(clamp(col, 0.0, 1.0), c.a);
}
""",
    # Rendered by the stateful CPU path `_run_datamosh` (needs an accumulation buffer + dense optical flow,
    # which a single-pass shader with only prevImage cannot do); this header supplies defaults/ranges.
    'datamosh': """/*{
  "DESCRIPTION": "Datamosh P-frame smear: an accumulated frame is dragged along macroblock optical flow without residual, pixels bloom along motion and only slowly refresh",
  "INPUTS": [
    {"NAME": "amount", "TYPE": "float", "DEFAULT": 0.85, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "blockSize", "TYPE": "float", "DEFAULT": 16.0, "MIN": 4.0, "MAX": 64.0},
    {"NAME": "start", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 30.0},
    {"NAME": "drift", "TYPE": "float", "DEFAULT": 1.4, "MIN": 0.2, "MAX": 4.0},
    {"NAME": "refresh", "TYPE": "float", "DEFAULT": 0.03, "MIN": 0.0, "MAX": 0.5},
    {"NAME": "chroma", "TYPE": "float", "DEFAULT": 2.0, "MIN": 0.0, "MAX": 12.0}
  ]
}*/
void main() {
    gl_FragColor = IMG_NORM_PIXEL(inputImage, isf_FragNormCoord);
}
""",
    'prism_chromatic': """/*{
  "DESCRIPTION": "Radial optical prism chromatic aberration & refraction",
  "INPUTS": [
    {"NAME": "aberration", "TYPE": "float", "DEFAULT": 0.025, "MIN": 0.0, "MAX": 0.12},
    {"NAME": "center", "TYPE": "point2D", "DEFAULT": [0.5, 0.5]},
    {"NAME": "falloff", "TYPE": "float", "DEFAULT": 1.5, "MIN": 0.5, "MAX": 4.0}
  ]
}*/
void main() {
    vec2 uv = isf_FragNormCoord;
    vec2 delta = uv - center;
    float dist = length(delta);
    float mag = aberration * pow(dist * 1.414, falloff);
    vec2 dir = dist > 1e-5 ? delta / dist : vec2(0.0);
    float r = IMG_NORM_PIXEL(inputImage, uv + dir * mag).r;
    float g = IMG_NORM_PIXEL(inputImage, uv).g;
    float b = IMG_NORM_PIXEL(inputImage, uv - dir * mag).b;
    float a = IMG_NORM_PIXEL(inputImage, uv).a;
    gl_FragColor = vec4(r, g, b, a);
}
""",
    'film_grain_vignette': """/*{
  "DESCRIPTION": "Time-seeded organic film grain and lens vignette",
  "INPUTS": [
    {"NAME": "grain", "TYPE": "float", "DEFAULT": 0.055, "MIN": 0.0, "MAX": 0.25},
    {"NAME": "vignette", "TYPE": "float", "DEFAULT": 0.42, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "softness", "TYPE": "float", "DEFAULT": 0.48, "MIN": 0.1, "MAX": 1.0}
  ]
}*/
float hash12(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 src = IMG_NORM_PIXEL(inputImage, uv);
    float n = hash12(uv * RENDERSIZE + vec2(TIME * 61.3, float(FRAMEINDEX) * 17.1)) - 0.5;
    vec3 rgb = src.rgb + n * grain * 2.0;
    float d = length(uv - vec2(0.5)) * 1.4142135;
    float vig = 1.0 - vignette * smoothstep(1.0 - softness, 1.05, d);
    gl_FragColor = vec4(clamp(rgb * vig, 0.0, 1.0), src.a);
}
""",
    'glitch_scanline': """/*{
  "DESCRIPTION": "Cyber scanline jitter, block tear & RGB phase shift",
  "INPUTS": [
    {"NAME": "amount", "TYPE": "float", "DEFAULT": 0.45, "MIN": 0.0, "MAX": 1.5},
    {"NAME": "scanlines", "TYPE": "float", "DEFAULT": 160.0, "MIN": 20.0, "MAX": 600.0},
    {"NAME": "speed", "TYPE": "float", "DEFAULT": 1.5, "MIN": 0.0, "MAX": 8.0}
  ]
}*/
float h11(float x) {
    return fract(sin(x * 127.1 + TIME * speed * 19.7) * 43758.5453);
}
void main() {
    vec2 uv = isf_FragNormCoord;
    float band = floor(uv.y * 24.0);
    float trig = step(0.76, h11(band));
    float offset = (h11(band + 13.7) - 0.5) * 0.08 * amount * trig;
    vec2 u = uv + vec2(offset, 0.0);
    float sep = 0.008 * amount * (0.35 + trig);
    float r = IMG_NORM_PIXEL(inputImage, u + vec2(sep, 0.0)).r;
    float g = IMG_NORM_PIXEL(inputImage, u).g;
    float b = IMG_NORM_PIXEL(inputImage, u - vec2(sep, 0.0)).b;
    float line_mod = 1.0 - 0.14 * amount * (0.5 + 0.5 * sin(uv.y * scanlines * 3.14159265));
    float a = IMG_NORM_PIXEL(inputImage, u).a;
    gl_FragColor = vec4(clamp(vec3(r, g, b) * line_mod, 0.0, 1.0), a);
}
""",
    'radial_zoom_blur': """/*{
  "DESCRIPTION": "Directional radial motion zoom blur",
  "INPUTS": [
    {"NAME": "strength", "TYPE": "float", "DEFAULT": 0.22, "MIN": 0.0, "MAX": 0.8},
    {"NAME": "center", "TYPE": "point2D", "DEFAULT": [0.5, 0.5]},
    {"NAME": "samples", "TYPE": "float", "DEFAULT": 14.0, "MIN": 4.0, "MAX": 24.0}
  ]
}*/
void main() {
    vec2 uv = isf_FragNormCoord;
    vec2 dir = center - uv;
    int n = int(clamp(samples, 4.0, 24.0));
    vec4 acc = vec4(0.0);
    for (int i = 0; i < 24; i++) {
        if (i >= n) break;
        float t = float(i) / max(float(n - 1), 1.0);
        acc += IMG_NORM_PIXEL(inputImage, uv + dir * t * strength);
    }
    gl_FragColor = acc / float(n);
}
""",
    'duotone_grade': """/*{
  "DESCRIPTION": "3-stop editorial duotone grade with highlight cap and subtle film grain",
  "INPUTS": [
    {"NAME": "shadowColor", "TYPE": "vec3", "DEFAULT": [0.05, 0.03, 0.10]},
    {"NAME": "midColor", "TYPE": "vec3", "DEFAULT": [0.48, 0.40, 0.72]},
    {"NAME": "highlightColor", "TYPE": "vec3", "DEFAULT": [0.95, 0.93, 0.99]},
    {"NAME": "gamma", "TYPE": "float", "DEFAULT": 1.15, "MIN": 0.5, "MAX": 2.5},
    {"NAME": "highlightCap", "TYPE": "float", "DEFAULT": 0.94, "MIN": 0.5, "MAX": 1.0},
    {"NAME": "mixAmount", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "grain", "TYPE": "float", "DEFAULT": 0.025, "MIN": 0.0, "MAX": 0.15}
  ]
}*/
float hash_dg(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 src = IMG_NORM_PIXEL(inputImage, uv);
    float raw_luma = dot(src.rgb, vec3(0.2126, 0.7152, 0.0722));
    float luma = pow(clamp(raw_luma, 0.0, 1.0), gamma);
    luma = min(luma, highlightCap);
    vec3 duo = luma < 0.5
        ? mix(shadowColor, midColor, smoothstep(0.0, 0.5, luma))
        : mix(midColor, highlightColor, smoothstep(0.5, 1.0, luma));
    float n = (hash_dg(uv * RENDERSIZE + vec2(TIME * 53.7, float(FRAMEINDEX) * 19.3)) - 0.5) * 2.0 * grain;
    vec3 out_rgb = clamp(mix(src.rgb, duo, mixAmount) + n, 0.0, 1.0);
    gl_FragColor = vec4(out_rgb, src.a);
}
""",
    'color_pop': """/*{
  "DESCRIPTION": "Selective HSV hue color-pop over tinted monochrome backdrop",
  "INPUTS": [
    {"NAME": "targetHue", "TYPE": "float", "DEFAULT": 0.76, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "hueTolerance", "TYPE": "float", "DEFAULT": 0.10, "MIN": 0.01, "MAX": 0.45},
    {"NAME": "minSaturation", "TYPE": "float", "DEFAULT": 0.16, "MIN": 0.0, "MAX": 0.9},
    {"NAME": "popBoost", "TYPE": "float", "DEFAULT": 1.25, "MIN": 0.5, "MAX": 2.0},
    {"NAME": "desatTint", "TYPE": "vec3", "DEFAULT": [0.88, 0.85, 0.95]},
    {"NAME": "desatContrast", "TYPE": "float", "DEFAULT": 1.08, "MIN": 0.6, "MAX": 1.8}
  ]
}*/
vec3 rgb2hsv_cp(vec3 c) {
    vec4 K = vec4(0.0, -1.0 / 3.0, 2.0 / 3.0, -1.0);
    vec4 p = mix(vec4(c.bg, K.wz), vec4(c.gb, K.xy), step(c.b, c.g));
    vec4 q = mix(vec4(p.xyw, c.r), vec4(c.r, p.yzx), step(p.x, c.r));
    float d = q.x - min(q.w, q.y);
    float e = 1.0e-10;
    return vec3(abs(q.z + (q.w - q.y) / (6.0 * d + e)), d / (q.x + e), q.x);
}
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 src = IMG_NORM_PIXEL(inputImage, uv);
    vec3 hsv = rgb2hsv_cp(src.rgb);
    float dh = abs(hsv.x - targetHue);
    float hue_dist = min(dh, 1.0 - dh);
    float hue_mask = 1.0 - smoothstep(hueTolerance * 0.6, hueTolerance * 1.4, hue_dist);
    float sat_mask = smoothstep(minSaturation * 0.7, minSaturation + 0.12, hsv.y);
    float keep = clamp(hue_mask * sat_mask, 0.0, 1.0);
    float luma = dot(src.rgb, vec3(0.2126, 0.7152, 0.0722));
    float mono_l = clamp((luma - 0.5) * desatContrast + 0.5, 0.0, 1.0);
    vec3 mono = clamp(vec3(mono_l) * desatTint, 0.0, 1.0);
    vec3 popped = clamp(mix(vec3(luma), src.rgb, popBoost), 0.0, 1.0);
    gl_FragColor = vec4(mix(mono, popped, keep), src.a);
}
""",
    'neon_strobe': """/*{
  "DESCRIPTION": "Inverted Sobel wireframe and rhythmic neon color strobe",
  "INPUTS": [
    {"NAME": "neonColor", "TYPE": "vec3", "DEFAULT": [0.22, 1.0, 0.35]},
    {"NAME": "strobeHz", "TYPE": "float", "DEFAULT": 8.0, "MIN": 0.5, "MAX": 30.0},
    {"NAME": "duty", "TYPE": "float", "DEFAULT": 0.5, "MIN": 0.05, "MAX": 1.0},
    {"NAME": "invertMix", "TYPE": "float", "DEFAULT": 0.85, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "edgeStrength", "TYPE": "float", "DEFAULT": 1.6, "MIN": 0.0, "MAX": 4.0},
    {"NAME": "staticMode", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0}
  ]
}*/
float luma_ns(vec2 p) {
    vec3 c = IMG_NORM_PIXEL(inputImage, p).rgb;
    return dot(c, vec3(0.2126, 0.7152, 0.0722));
}
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 src = IMG_NORM_PIXEL(inputImage, uv);
    vec2 px = 1.0 / max(RENDERSIZE, vec2(1.0));
    float tl = luma_ns(uv + vec2(-px.x, px.y));
    float tc = luma_ns(uv + vec2(0.0, px.y));
    float tr = luma_ns(uv + vec2(px.x, px.y));
    float ml = luma_ns(uv + vec2(-px.x, 0.0));
    float mr = luma_ns(uv + vec2(px.x, 0.0));
    float bl = luma_ns(uv + vec2(-px.x, -px.y));
    float bc = luma_ns(uv + vec2(0.0, -px.y));
    float br = luma_ns(uv + vec2(px.x, -px.y));
    float gx = -tl - 2.0 * ml - bl + tr + 2.0 * mr + br;
    float gy = tl + 2.0 * tc + tr - bl - 2.0 * bc - br;
    float edge = clamp(length(vec2(gx, gy)) * edgeStrength, 0.0, 1.0);
    vec3 inv = mix(src.rgb, vec3(1.0) - src.rgb, invertMix);
    vec3 fx = clamp(mix(inv, inv * neonColor + neonColor * edge * 0.75, 0.82), 0.0, 1.0);
    float gate = (staticMode > 0.5 || fract(TIME * strobeHz) < duty) ? 1.0 : 0.0;
    gl_FragColor = vec4(mix(src.rgb, fx, gate), src.a);
}
""",
    'dot_grid_backdrop': """/*{
  "DESCRIPTION": "Drifting halftone dot-grid editorial MG canvas backdrop",
  "INPUTS": [
    {"NAME": "bgColor", "TYPE": "vec3", "DEFAULT": [0.05, 0.04, 0.09]},
    {"NAME": "dotColor", "TYPE": "vec3", "DEFAULT": [0.38, 0.32, 0.58]},
    {"NAME": "spacingPx", "TYPE": "float", "DEFAULT": 28.0, "MIN": 8.0, "MAX": 120.0},
    {"NAME": "dotRadius", "TYPE": "float", "DEFAULT": 1.7, "MIN": 0.5, "MAX": 12.0},
    {"NAME": "driftSpeed", "TYPE": "float", "DEFAULT": 18.0, "MIN": -120.0, "MAX": 120.0},
    {"NAME": "vignette", "TYPE": "float", "DEFAULT": 0.35, "MIN": 0.0, "MAX": 0.9},
    {"NAME": "blendInput", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0}
  ]
}*/
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 src = IMG_NORM_PIXEL(inputImage, uv);
    vec2 p = uv * RENDERSIZE + vec2(TIME * driftSpeed, TIME * driftSpeed * 0.55);
    float sp = max(spacingPx, 4.0);
    vec2 cell = mod(p, sp) - 0.5 * sp;
    float d = length(cell);
    float dot_mask = 1.0 - smoothstep(dotRadius - 0.65, dotRadius + 0.65, d);
    float r = length(uv - vec2(0.5)) * 1.4142135;
    float vig = 1.0 - vignette * smoothstep(0.35, 1.1, r);
    vec3 canvas = clamp(mix(bgColor, dotColor, dot_mask) * vig, 0.0, 1.0);
    vec3 out_rgb = mix(canvas, src.rgb, clamp(blendInput, 0.0, 1.0));
    gl_FragColor = vec4(out_rgb, blendInput > 0.0 ? src.a : 1.0);
}
""",
    'halftone_print': """/*{
  "DESCRIPTION": "Luminance-driven rotated halftone print screen on footage (AE CC Ball Action / Color Halftone look)",
  "INPUTS": [
    {"NAME": "cellPx", "TYPE": "float", "DEFAULT": 9.0, "MIN": 3.0, "MAX": 80.0},
    {"NAME": "angleDeg", "TYPE": "float", "DEFAULT": 45.0, "MIN": -180.0, "MAX": 180.0},
    {"NAME": "inkColor", "TYPE": "vec3", "DEFAULT": [0.06, 0.05, 0.08]},
    {"NAME": "paperColor", "TYPE": "vec3", "DEFAULT": [0.96, 0.94, 0.88]},
    {"NAME": "keepColor", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "contrast", "TYPE": "float", "DEFAULT": 1.15, "MIN": 0.3, "MAX": 3.0},
    {"NAME": "mixAmt", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.0, "MAX": 1.0}
  ]
}*/
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 src = IMG_NORM_PIXEL(inputImage, uv);
    float a = radians(angleDeg);
    mat2 rot = mat2(cos(a), -sin(a), sin(a), cos(a));
    vec2 p = rot * (uv * RENDERSIZE);
    float sp = max(cellPx, 2.0);
    vec2 cell_id = floor(p / sp);
    vec2 center_px = transpose(rot) * ((cell_id + 0.5) * sp);
    vec4 samp = IMG_NORM_PIXEL(inputImage, clamp(center_px / max(RENDERSIZE, vec2(1.0)), 0.0, 1.0));
    float lum = dot(samp.rgb, vec3(0.299, 0.587, 0.114));
    lum = clamp((lum - 0.5) * contrast + 0.5, 0.0, 1.0);
    float radius = sqrt(1.0 - lum) * sp * 0.72;
    float d = length(mod(p, sp) - 0.5 * sp);
    float ink = 1.0 - smoothstep(radius - 0.8, radius + 0.8, d);
    vec3 ink_rgb = mix(inkColor, samp.rgb * 0.85, clamp(keepColor, 0.0, 1.0));
    vec3 fx = mix(paperColor, ink_rgb, ink);
    gl_FragColor = vec4(mix(src.rgb, fx, clamp(mixAmt, 0.0, 1.0)), src.a);
}
""",
    'mirror_tile': """/*{
  "DESCRIPTION": "AE Motion Tile with mirror edges: shrink/offset/drift footage with seamless mirrored borders (no black edges on whip/shake)",
  "INPUTS": [
    {"NAME": "tiles", "TYPE": "float", "DEFAULT": 1.0, "MIN": 1.0, "MAX": 8.0},
    {"NAME": "offsetX", "TYPE": "float", "DEFAULT": 0.0, "MIN": -4.0, "MAX": 4.0},
    {"NAME": "offsetY", "TYPE": "float", "DEFAULT": 0.0, "MIN": -4.0, "MAX": 4.0},
    {"NAME": "driftX", "TYPE": "float", "DEFAULT": 0.0, "MIN": -4.0, "MAX": 4.0},
    {"NAME": "driftY", "TYPE": "float", "DEFAULT": 0.0, "MIN": -4.0, "MAX": 4.0},
    {"NAME": "mirror", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.0, "MAX": 1.0}
  ]
}*/
float fold_mt(float u, float m) {
    float r = mod(u, 2.0);
    float mirrored = r < 1.0 ? r : 2.0 - r;
    return m > 0.5 ? mirrored : fract(u);
}
void main() {
    vec2 uv = isf_FragNormCoord;
    vec2 q = (uv - 0.5) * max(tiles, 1.0) + 0.5 + vec2(offsetX + driftX * TIME, offsetY + driftY * TIME);
    vec2 t = vec2(fold_mt(q.x, mirror), fold_mt(q.y, mirror));
    gl_FragColor = IMG_NORM_PIXEL(inputImage, clamp(t, 0.0, 1.0));
}
""",
    'echo_chromatic_snap': """/*{
  "DESCRIPTION": "Motion-coupled ghost echo and RGB chromatic aberration (zero on static frames)",
  "INPUTS": [
    {"NAME": "echoMix", "TYPE": "float", "DEFAULT": 0.38, "MIN": 0.0, "MAX": 0.85},
    {"NAME": "chromaPx", "TYPE": "float", "DEFAULT": 6.0, "MIN": 0.0, "MAX": 28.0},
    {"NAME": "motionGain", "TYPE": "float", "DEFAULT": 4.5, "MIN": 0.5, "MAX": 15.0},
    {"NAME": "motionThreshold", "TYPE": "float", "DEFAULT": 0.03, "MIN": 0.0, "MAX": 0.4},
    {"NAME": "grain", "TYPE": "float", "DEFAULT": 0.02, "MIN": 0.0, "MAX": 0.12}
  ]
}*/
float hash_ec(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 cur = IMG_NORM_PIXEL(inputImage, uv);
    vec4 prv = IMG_NORM_PIXEL(prevImage, uv);
    vec2 tx = 2.0 / max(RENDERSIZE, vec2(1.0));
    float m = length(cur.rgb - prv.rgb);
    m += length(IMG_NORM_PIXEL(inputImage, uv + vec2(tx.x, 0.0)).rgb - IMG_NORM_PIXEL(prevImage, uv + vec2(tx.x, 0.0)).rgb);
    m += length(IMG_NORM_PIXEL(inputImage, uv - vec2(tx.x, 0.0)).rgb - IMG_NORM_PIXEL(prevImage, uv - vec2(tx.x, 0.0)).rgb);
    m += length(IMG_NORM_PIXEL(inputImage, uv + vec2(0.0, tx.y)).rgb - IMG_NORM_PIXEL(prevImage, uv + vec2(0.0, tx.y)).rgb);
    m += length(IMG_NORM_PIXEL(inputImage, uv - vec2(0.0, tx.y)).rgb - IMG_NORM_PIXEL(prevImage, uv - vec2(0.0, tx.y)).rgb);
    m /= 5.0;
    float dyn = smoothstep(motionThreshold, motionThreshold + 0.18, m * motionGain);
    float shift = (chromaPx / max(RENDERSIZE.x, 1.0)) * dyn;
    vec3 chroma = vec3(
        IMG_NORM_PIXEL(inputImage, uv + vec2(shift, 0.0)).r,
        cur.g,
        IMG_NORM_PIXEL(inputImage, uv - vec2(shift, 0.0)).b
    );
    vec3 echoed = mix(chroma, prv.rgb, clamp(echoMix * dyn, 0.0, 0.9));
    float n = (hash_ec(uv * RENDERSIZE + vec2(TIME * 47.1, float(FRAMEINDEX) * 13.7)) - 0.5) * 2.0 * grain;
    gl_FragColor = vec4(clamp(echoed + n, 0.0, 1.0), cur.a);
}
""",
    'shutter_motion_blur': """/*{
  "DESCRIPTION": "Temporal shutter-angle directional motion blur across prev/input/next frames (zero on static pixels)",
  "INPUTS": [
    {"NAME": "shutterAngle", "TYPE": "float", "DEFAULT": 180.0, "MIN": 0.0, "MAX": 360.0},
    {"NAME": "samples", "TYPE": "float", "DEFAULT": 8.0, "MIN": 2.0, "MAX": 16.0},
    {"NAME": "maxVelocityPx", "TYPE": "float", "DEFAULT": 18.0, "MIN": 1.0, "MAX": 64.0},
    {"NAME": "motionThreshold", "TYPE": "float", "DEFAULT": 0.03, "MIN": 0.0, "MAX": 0.30},
    {"NAME": "strength", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.0, "MAX": 2.0}
  ]
}*/
float luma_smb(sampler2D img, vec2 uv) {
    vec3 c = IMG_NORM_PIXEL(img, uv).rgb;
    return dot(c, vec3(0.2126, 0.7152, 0.0722));
}
float patch_err_smb(vec2 uv, vec2 shift, vec2 px) {
    float err = 0.0;
    for (int j = -1; j <= 1; j++) {
        for (int i = -1; i <= 1; i++) {
            vec2 off = vec2(float(i), float(j)) * px * 2.0;
            float a = luma_smb(prevImage, uv - shift + off);
            float b = luma_smb(nextImage, uv + shift + off);
            err += abs(a - b);
        }
    }
    return err / 9.0;
}
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 cur = IMG_NORM_PIXEL(inputImage, uv);
    vec2 px = 1.0 / max(RENDERSIZE, vec2(1.0));
    float temporal_diff = 0.0;
    temporal_diff += length(IMG_NORM_PIXEL(prevImage, uv).rgb - IMG_NORM_PIXEL(nextImage, uv).rgb);
    temporal_diff += length(IMG_NORM_PIXEL(prevImage, uv + vec2(px.x * 2.0, 0.0)).rgb - IMG_NORM_PIXEL(nextImage, uv + vec2(px.x * 2.0, 0.0)).rgb);
    temporal_diff += length(IMG_NORM_PIXEL(prevImage, uv - vec2(px.x * 2.0, 0.0)).rgb - IMG_NORM_PIXEL(nextImage, uv - vec2(px.x * 2.0, 0.0)).rgb);
    temporal_diff += length(IMG_NORM_PIXEL(prevImage, uv + vec2(0.0, px.y * 2.0)).rgb - IMG_NORM_PIXEL(nextImage, uv + vec2(0.0, px.y * 2.0)).rgb);
    temporal_diff += length(IMG_NORM_PIXEL(prevImage, uv - vec2(0.0, px.y * 2.0)).rgb - IMG_NORM_PIXEL(nextImage, uv - vec2(0.0, px.y * 2.0)).rgb);
    temporal_diff /= 5.0;

    float moving = smoothstep(motionThreshold, motionThreshold + 0.14, temporal_diff);
    float shutter_frac = clamp(shutterAngle / 360.0, 0.0, 1.0) * strength * moving;
    if (shutter_frac <= 0.002) {
        gl_FragColor = cur;
        return;
    }

    vec2 best_shift = vec2(0.0);
    float best_err = patch_err_smb(uv, vec2(0.0), px);
    for (int ring = 1; ring <= 2; ring++) {
        float rad = maxVelocityPx * (float(ring) / 2.0) * 0.5;
        for (int k = 0; k < 8; k++) {
            float ang = float(k) * 0.78539816339;
            vec2 cand = vec2(cos(ang), sin(ang)) * rad * px;
            float e = patch_err_smb(uv, cand, px);
            if (e < best_err * 0.92) {
                best_err = e;
                best_shift = cand;
            }
        }
    }
    if (length(best_shift) < px.x * 0.4) {
        vec2 grad = vec2(
            luma_smb(inputImage, uv + vec2(px.x, 0.0)) - luma_smb(inputImage, uv - vec2(px.x, 0.0)),
            luma_smb(inputImage, uv + vec2(0.0, px.y)) - luma_smb(inputImage, uv - vec2(0.0, px.y))
        );
        float dt = luma_smb(nextImage, uv) - luma_smb(prevImage, uv);
        float g2 = dot(grad, grad) + 1e-4;
        best_shift = clamp(-dt * grad / g2 * px * maxVelocityPx * 0.35, -maxVelocityPx * px, maxVelocityPx * px);
    }

    vec2 blur_vec = best_shift * shutter_frac;
    int taps = int(clamp(samples, 2.0, 16.0));
    vec4 acc = vec4(0.0);
    for (int i = 0; i < 16; i++) {
        if (i >= taps) break;
        float t = (float(i) / max(float(taps - 1), 1.0)) - 0.5;
        acc += IMG_NORM_PIXEL(inputImage, uv + blur_vec * t);
    }
    gl_FragColor = clamp(acc / float(taps), 0.0, 1.0);
}
""",
    'deep_glow': """/*{
  "DESCRIPTION": "Multi-pass 5-level Mipmap Bloom optical Deep Glow (pmndrs/postprocessing algorithm)",
  "INPUTS": [
    {"NAME": "threshold", "TYPE": "float", "DEFAULT": 0.58, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "softKnee", "TYPE": "float", "DEFAULT": 0.45, "MIN": 0.01, "MAX": 1.0},
    {"NAME": "intensity", "TYPE": "float", "DEFAULT": 0.85, "MIN": 0.0, "MAX": 3.0},
    {"NAME": "radius", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.2, "MAX": 2.5},
    {"NAME": "exposure", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.2, "MAX": 2.5},
    {"NAME": "tint", "TYPE": "vec3", "DEFAULT": [1.0, 0.96, 1.0]},
    {"NAME": "highlightCap", "TYPE": "float", "DEFAULT": 0.98, "MIN": 0.7, "MAX": 1.0}
  ]
}*/
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 src = IMG_NORM_PIXEL(inputImage, uv);
    float lum = dot(src.rgb, vec3(0.2126, 0.7152, 0.0722));
    float w = smoothstep(threshold - softKnee, threshold + softKnee, lum);
    vec3 glow = src.rgb * w * intensity * exposure * tint;
    vec3 combined = src.rgb + glow;
    combined = min(vec3(highlightCap), combined / (1.0 + max(vec3(0.0), combined - 0.85) * 1.4));
    gl_FragColor = vec4(clamp(combined, 0.0, 1.0), src.a);
}
""",
    'layer_motion_blur': """/*{
  "DESCRIPTION": "Premultiplied alpha-safe directional & zoom motion blur for animated foreground layers on entry/exit",
  "INPUTS": [
    {"NAME": "inDuration", "TYPE": "float", "DEFAULT": 0.18, "MIN": 0.0, "MAX": 2.0},
    {"NAME": "inAngleDeg", "TYPE": "float", "DEFAULT": 0.0, "MIN": -360.0, "MAX": 360.0},
    {"NAME": "inBlurPx", "TYPE": "float", "DEFAULT": 36.0, "MIN": 0.0, "MAX": 120.0},
    {"NAME": "inZoom", "TYPE": "float", "DEFAULT": 0.04, "MIN": -0.35, "MAX": 0.35},
    {"NAME": "outDuration", "TYPE": "float", "DEFAULT": 0.16, "MIN": 0.0, "MAX": 2.0},
    {"NAME": "outAngleDeg", "TYPE": "float", "DEFAULT": 180.0, "MIN": -360.0, "MAX": 360.0},
    {"NAME": "outBlurPx", "TYPE": "float", "DEFAULT": 30.0, "MIN": 0.0, "MAX": 120.0},
    {"NAME": "outZoom", "TYPE": "float", "DEFAULT": 0.0, "MIN": -0.35, "MAX": 0.35},
    {"NAME": "samples", "TYPE": "float", "DEFAULT": 16.0, "MIN": 2.0, "MAX": 24.0}
  ]
}*/
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 base = IMG_NORM_PIXEL(inputImage, uv);
    float dur = max(DURATION, 0.05);
    float w_in = (inDuration > 0.001 && TIME < inDuration)
        ? pow(clamp(1.0 - TIME / inDuration, 0.0, 1.0), 2.1)
        : 0.0;
    float out_start = dur - outDuration;
    float w_out = (outDuration > 0.001 && TIME > out_start)
        ? pow(clamp((TIME - out_start) / outDuration, 0.0, 1.0), 2.1)
        : 0.0;

    float a_in = radians(inAngleDeg);
    float a_out = radians(outAngleDeg);
    vec2 px = 1.0 / max(RENDERSIZE, vec2(1.0));
    vec2 dir_vec = vec2(cos(a_in), sin(a_in)) * (inBlurPx * w_in) * px
                 + vec2(cos(a_out), sin(a_out)) * (outBlurPx * w_out) * px;
    float zoom_amt = inZoom * w_in + outZoom * w_out;
    vec2 rad_vec = (uv - vec2(0.5)) * zoom_amt;
    vec2 total_vec = dir_vec + rad_vec;

    if (length(total_vec) < max(px.x, px.y) * 0.35) {
        gl_FragColor = base;
        return;
    }

    int taps = int(clamp(samples, 2.0, 24.0));
    vec4 acc = vec4(0.0);
    for (int i = 0; i < 24; i++) {
        if (i >= taps) break;
        float t = (float(i) / max(float(taps - 1), 1.0)) - 0.5;
        vec2 suv = uv + total_vec * t;
        if (suv.x < 0.0 || suv.x > 1.0 || suv.y < 0.0 || suv.y > 1.0) continue;
        vec4 c = IMG_NORM_PIXEL(inputImage, suv);
        acc += vec4(c.rgb * c.a, c.a);
    }
    acc /= float(taps);
    vec3 out_rgb = acc.a > 1e-4 ? clamp(acc.rgb / acc.a, 0.0, 1.0) : base.rgb;
    gl_FragColor = vec4(out_rgb, clamp(acc.a, 0.0, 1.0));
}
""",
    'light_wrap': """/*{
  "DESCRIPTION": "Optical background edge light-wrap for natural anime cutout integration",
  "INPUTS": [
    {"NAME": "wrapRadiusPx", "TYPE": "float", "DEFAULT": 14.0, "MIN": 1.0, "MAX": 48.0},
    {"NAME": "intensity", "TYPE": "float", "DEFAULT": 0.65, "MIN": 0.0, "MAX": 2.0},
    {"NAME": "lumaThreshold", "TYPE": "float", "DEFAULT": 0.42, "MIN": 0.0, "MAX": 0.95},
    {"NAME": "softKnee", "TYPE": "float", "DEFAULT": 0.25, "MIN": 0.02, "MAX": 0.8},
    {"NAME": "wrapTint", "TYPE": "vec3", "DEFAULT": [1.0, 0.96, 0.92]},
    {"NAME": "highlightCap", "TYPE": "float", "DEFAULT": 0.98, "MIN": 0.7, "MAX": 1.0},
    {"NAME": "outerHalo", "TYPE": "float", "DEFAULT": 0.12, "MIN": 0.0, "MAX": 0.6}
  ]
}*/
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 fg = IMG_NORM_PIXEL(inputImage, uv);
    vec2 px = wrapRadiusPx / max(RENDERSIZE, vec2(1.0));

    float inv_a_sum = 0.0;
    float fg_a_sum = 0.0;
    vec3 bg_sum = vec3(0.0);
    for (int ring = 1; ring <= 2; ring++) {
        float r = float(ring) * 0.5;
        for (int k = 0; k < 8; k++) {
            float ang = float(k) * 0.78539816339 + float(ring) * 0.392699;
            vec2 suv = clamp(uv + vec2(cos(ang), sin(ang)) * px * r, 0.0, 1.0);
            float sa = IMG_NORM_PIXEL(inputImage, suv).a;
            inv_a_sum += (1.0 - sa);
            fg_a_sum += sa;
            if (hasBgImage > 0) {
                bg_sum += texture(bgImage, suv).rgb;
            } else {
                bg_sum += wrapTint;
            }
        }
    }
    float inv_a_blur = inv_a_sum / 16.0;
    float outer_fg = fg_a_sum / 16.0;
    vec3 bg_blur = bg_sum / 16.0;

    float bg_luma = dot(bg_blur, vec3(0.2126, 0.7152, 0.0722));
    float hl_weight = hasBgImage > 0
        ? smoothstep(lumaThreshold - softKnee, lumaThreshold + softKnee, bg_luma)
        : 1.0;

    float inner_rim = clamp(inv_a_blur * 1.8, 0.0, 1.0) * fg.a;
    vec3 wrap_col = clamp(bg_blur * wrapTint * hl_weight * inner_rim * intensity, 0.0, 0.85);
    vec3 screened = 1.0 - (1.0 - fg.rgb) * (1.0 - wrap_col);
    screened = min(vec3(highlightCap), clamp(screened, 0.0, 1.0));

    float halo_mask = clamp(outer_fg * (1.0 - fg.a) * hl_weight * intensity * outerHalo, 0.0, 0.55);
    vec3 out_rgb = mix(screened, clamp(bg_blur * wrapTint, 0.0, highlightCap), halo_mask * (1.0 - fg.a));
    float out_a = clamp(max(fg.a, halo_mask), 0.0, 1.0);
    gl_FragColor = vec4(out_rgb, out_a);
}
""",
    'light_sweep': """/*{
  "DESCRIPTION": "CC Light Sweep style directional light band sweeping once across the frame, additively blended",
  "INPUTS": [
    {"NAME": "center", "TYPE": "point2D", "DEFAULT": [0.5, 0.5]},
    {"NAME": "direction", "TYPE": "float", "DEFAULT": 115.0, "MIN": 0.0, "MAX": 360.0},
    {"NAME": "width", "TYPE": "float", "DEFAULT": 0.12, "MIN": 0.01, "MAX": 0.6},
    {"NAME": "sharpness", "TYPE": "float", "DEFAULT": 0.55, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "intensity", "TYPE": "float", "DEFAULT": 1.5, "MIN": 0.0, "MAX": 4.0},
    {"NAME": "color", "TYPE": "vec3", "DEFAULT": [1.0, 0.97, 0.88]},
    {"NAME": "start", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 30.0},
    {"NAME": "duration", "TYPE": "float", "DEFAULT": 0.6, "MIN": 0.05, "MAX": 6.0},
    {"NAME": "travel", "TYPE": "float", "DEFAULT": 1.5, "MIN": 0.5, "MAX": 3.0}
  ]
}*/
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 base = IMG_NORM_PIXEL(inputImage, uv);
    float aspect = RENDERSIZE.x / max(RENDERSIZE.y, 1.0);
    float lt = clamp((TIME - start) / max(duration, 0.0001), 0.0, 1.0);
    float ang = radians(direction);
    vec2 dir = vec2(cos(ang), sin(ang));
    vec2 p = (uv - center) * vec2(aspect, 1.0);
    float along = dot(p, dir);
    float offset = mix(-travel, travel, lt);
    float d = abs(along - offset);
    float soft = mix(width * 1.6, width * 0.22, sharpness);
    float band = exp(-(d * d) / max(soft * soft, 1e-5));
    float env = smoothstep(0.0, 0.12, lt) * (1.0 - smoothstep(0.85, 1.0, lt));
    vec3 add = color * band * intensity * env;
    vec3 o = clamp(base.rgb + add, 0.0, 1.0);
    gl_FragColor = vec4(o, max(base.a, clamp(band * env, 0.0, 1.0)));
}
""",
    'lens_flare': """/*{
  "DESCRIPTION": "Optical Flares style point-source lens flare: core glow, horizontal anamorphic streak, and ghost rings travelling along the axis through frame center",
  "INPUTS": [
    {"NAME": "source", "TYPE": "point2D", "DEFAULT": [0.5, 0.5]},
    {"NAME": "brightness", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.0, "MAX": 3.0},
    {"NAME": "coreSize", "TYPE": "float", "DEFAULT": 0.05, "MIN": 0.005, "MAX": 0.3},
    {"NAME": "streakLength", "TYPE": "float", "DEFAULT": 0.8, "MIN": 0.0, "MAX": 2.0},
    {"NAME": "streakWidth", "TYPE": "float", "DEFAULT": 0.004, "MIN": 0.0005, "MAX": 0.03},
    {"NAME": "ringCount", "TYPE": "float", "DEFAULT": 4.0, "MIN": 0.0, "MAX": 8.0},
    {"NAME": "ringSpread", "TYPE": "float", "DEFAULT": 0.5, "MIN": 0.0, "MAX": 1.5},
    {"NAME": "color", "TYPE": "vec3", "DEFAULT": [1.0, 0.93, 0.78]},
    {"NAME": "ringColor", "TYPE": "vec3", "DEFAULT": [0.5, 0.75, 1.0]}
  ]
}*/
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 base = IMG_NORM_PIXEL(inputImage, uv);
    float aspect = RENDERSIZE.x / max(RENDERSIZE.y, 1.0);
    vec2 p = (uv - source) * vec2(aspect, 1.0);
    float r2 = dot(p, p);
    float core = exp(-r2 / (coreSize * coreSize)) * brightness;
    float streak = exp(-(p.y * p.y) / max(streakWidth * streakWidth, 1e-6)) * exp(-abs(p.x) / max(streakLength, 1e-4)) * brightness * 0.8;
    vec3 col = color * (core + streak);
    vec2 axis = vec2(0.5) - source;
    vec3 rings = vec3(0.0);
    for (int i = 1; i <= 8; i++) {
        if (float(i) > ringCount) break;
        float t = float(i) / 8.0 * ringSpread + 0.15;
        vec2 gpos = source + axis * (1.0 + t);
        vec2 gd = (uv - gpos) * vec2(aspect, 1.0);
        float ring = exp(-dot(gd, gd) / 0.0225) * (0.5 / float(i));
        rings += mix(color, ringColor, fract(float(i) * 0.37)) * ring;
    }
    vec3 add = clamp(col + rings * brightness, 0.0, 4.0);
    vec3 o = clamp(base.rgb + add, 0.0, 1.0);
    gl_FragColor = vec4(o, max(base.a, clamp(core + streak, 0.0, 1.0)));
}
""",
    'chroma_key': """/*{
  "DESCRIPTION": "Green/blue screen chroma key: YUV-chroma distance matte with spill suppression. Use --alpha to export the cut-out as ProRes 4444",
  "INPUTS": [
    {"NAME": "keyColor", "TYPE": "vec3", "DEFAULT": [0.0, 0.694, 0.251]},
    {"NAME": "tolerance", "TYPE": "float", "DEFAULT": 0.12, "MIN": 0.0, "MAX": 0.6},
    {"NAME": "softness", "TYPE": "float", "DEFAULT": 0.10, "MIN": 0.01, "MAX": 0.6},
    {"NAME": "edgeShift", "TYPE": "float", "DEFAULT": 0.0, "MIN": -0.3, "MAX": 0.3},
    {"NAME": "spillSuppress", "TYPE": "float", "DEFAULT": 0.85, "MIN": 0.0, "MAX": 1.5},
    {"NAME": "shadowsRecover", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0}
  ]
}*/
float luma_ck(vec3 c) { return dot(c, vec3(0.299, 0.587, 0.114)); }
vec2 chroma_ck(vec3 c) {
    float y = luma_ck(c);
    return vec2((c.b - y) * 0.565, (c.r - y) * 0.713);
}
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 base = IMG_NORM_PIXEL(inputImage, uv);
    vec3 rgb = clamp(base.rgb, 0.0, 1.0);
    vec2 uvP = chroma_ck(rgb);
    vec2 uvK = chroma_ck(clamp(keyColor, 0.0, 1.0));
    float dist = length(uvP - uvK);
    float lo = max(tolerance + edgeShift, 0.0);
    float hi = max(lo + softness, lo + 1e-4);
    float a = clamp(smoothstep(lo, hi, dist), 0.0, 1.0);
    float spillFactor = (1.0 - a) * spillSuppress;
    float kr = keyColor.r, kg = keyColor.g, kb = keyColor.b;
    vec3 despilled = rgb;
    if (kg >= kr && kg >= kb) {
        float spill = max(rgb.g - max(rgb.r, rgb.b), 0.0);
        despilled.g -= spill * spillFactor;
        despilled.r += spill * spillFactor * 0.08;
        despilled.b += spill * spillFactor * 0.08;
    } else if (kb >= kr && kb >= kg) {
        float spill = max(rgb.b - max(rgb.r, rgb.g), 0.0);
        despilled.b -= spill * spillFactor;
        despilled.r += spill * spillFactor * 0.08;
        despilled.g += spill * spillFactor * 0.08;
    } else {
        float spill = max(rgb.r - max(rgb.g, rgb.b), 0.0);
        despilled.r -= spill * spillFactor;
        despilled.g += spill * spillFactor * 0.08;
        despilled.b += spill * spillFactor * 0.08;
    }
    despilled = clamp(despilled, 0.0, 1.0);
    float shadow_lift = shadowsRecover * (1.0 - luma_ck(despilled)) * 0.25;
    despilled = clamp(despilled + shadow_lift, 0.0, 1.0);
    gl_FragColor = vec4(despilled, a * base.a);
}
""",
    'roughen_edges': """/*{
  "DESCRIPTION": "AE Roughen Edges style: noise-displaced ragged alpha boundary for a hand-cut / weathered cutout look",
  "INPUTS": [
    {"NAME": "border", "TYPE": "float", "DEFAULT": 6.0, "MIN": 0.0, "MAX": 60.0},
    {"NAME": "scale", "TYPE": "float", "DEFAULT": 40.0, "MIN": 2.0, "MAX": 200.0},
    {"NAME": "complexity", "TYPE": "float", "DEFAULT": 3.0, "MIN": 1.0, "MAX": 5.0},
    {"NAME": "rate", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 3.0},
    {"NAME": "seed", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.0, "MAX": 100.0}
  ]
}*/
float hash_re(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}
float noise_re(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = hash_re(i + seed);
    float b = hash_re(i + vec2(1.0, 0.0) + seed);
    float c = hash_re(i + vec2(0.0, 1.0) + seed);
    float d = hash_re(i + vec2(1.0, 1.0) + seed);
    return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}
float fbm_re(vec2 p) {
    float v = 0.0;
    float amp = 0.5;
    int oct = int(clamp(complexity, 1.0, 5.0));
    for (int i = 0; i < 5; i++) {
        if (i >= oct) break;
        v += noise_re(p) * amp;
        p *= 2.03;
        amp *= 0.55;
    }
    return v;
}
void main() {
    vec2 uv = isf_FragNormCoord;
    float aspect = RENDERSIZE.x / max(RENDERSIZE.y, 1.0);
    vec2 pxy = uv * vec2(aspect, 1.0) * scale + vec2(TIME * rate, 0.0);
    float n1 = fbm_re(pxy) - 0.5;
    float n2 = fbm_re(pxy + vec2(17.0, 31.0)) - 0.5;
    vec2 disp = vec2(n1, n2) * (border / max(RENDERSIZE.y, 1.0));
    vec4 c = IMG_NORM_PIXEL(inputImage, clamp(uv + disp, 0.0, 1.0));
    gl_FragColor = c;
}
""",
    'mesh_warp': """/*{
  "DESCRIPTION": "Puppet-Pin / Mesh-Warp style local image drag: up to 3 soft-falloff pins, each with a static pose offset (animate via keyframes to pose, like dragging a Puppet Pin) plus an optional continuous sway for hair/cloth/ear-flap life. Offsets and radius are in normalized frame units (0..1)",
  "INPUTS": [
    {"NAME": "pin1Pos", "TYPE": "point2D", "DEFAULT": [0.5, 0.25]},
    {"NAME": "pin1Offset", "TYPE": "point2D", "DEFAULT": [0.0, 0.0]},
    {"NAME": "pin1Radius", "TYPE": "float", "DEFAULT": 0.20, "MIN": 0.02, "MAX": 0.8},
    {"NAME": "pin2Pos", "TYPE": "point2D", "DEFAULT": [0.32, 0.55]},
    {"NAME": "pin2Offset", "TYPE": "point2D", "DEFAULT": [0.0, 0.0]},
    {"NAME": "pin2Radius", "TYPE": "float", "DEFAULT": 0.18, "MIN": 0.02, "MAX": 0.8},
    {"NAME": "pin3Pos", "TYPE": "point2D", "DEFAULT": [0.68, 0.55]},
    {"NAME": "pin3Offset", "TYPE": "point2D", "DEFAULT": [0.0, 0.0]},
    {"NAME": "pin3Radius", "TYPE": "float", "DEFAULT": 0.18, "MIN": 0.02, "MAX": 0.8},
    {"NAME": "swayAmp", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 0.12},
    {"NAME": "swayFreq", "TYPE": "float", "DEFAULT": 1.2, "MIN": 0.05, "MAX": 6.0},
    {"NAME": "seed", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.0, "MAX": 100.0}
  ]
}*/
vec2 pin_weight_disp(vec2 p, vec2 pinPos, vec2 pinOffset, float radius, float phase, vec2 aspectv) {
    vec2 d = (p - pinPos) * aspectv;
    float w = exp(-dot(d, d) / max(radius * radius, 1e-5));
    vec2 sway = vec2(sin(TIME * swayFreq * 6.28318 + phase), cos(TIME * swayFreq * 6.28318 * 0.77 + phase * 1.7)) * swayAmp * w;
    return (pinOffset + sway) * w;
}
void main() {
    vec2 uv = isf_FragNormCoord;
    float aspect = RENDERSIZE.x / max(RENDERSIZE.y, 1.0);
    vec2 av = vec2(aspect, 1.0);
    float ph1 = seed * 7.0;
    float ph2 = seed * 7.0 + 97.0;
    float ph3 = seed * 7.0 + 193.0;
    vec2 d1v = (uv - pin1Pos) * av;
    vec2 d2v = (uv - pin2Pos) * av;
    vec2 d3v = (uv - pin3Pos) * av;
    float w1 = exp(-dot(d1v, d1v) / max(pin1Radius * pin1Radius, 1e-5));
    float w2 = exp(-dot(d2v, d2v) / max(pin2Radius * pin2Radius, 1e-5));
    float w3 = exp(-dot(d3v, d3v) / max(pin3Radius * pin3Radius, 1e-5));
    vec2 sway1 = vec2(sin(TIME * swayFreq * 6.28318 + ph1), cos(TIME * swayFreq * 6.28318 * 0.77 + ph1 * 1.7)) * swayAmp;
    vec2 sway2 = vec2(sin(TIME * swayFreq * 6.28318 + ph2), cos(TIME * swayFreq * 6.28318 * 0.77 + ph2 * 1.7)) * swayAmp;
    vec2 sway3 = vec2(sin(TIME * swayFreq * 6.28318 + ph3), cos(TIME * swayFreq * 6.28318 * 0.77 + ph3 * 1.7)) * swayAmp;
    vec2 dispSum = w1 * (pin1Offset + sway1) + w2 * (pin2Offset + sway2) + w3 * (pin3Offset + sway3);
    float wsum = max(w1 + w2 + w3, 1e-5);
    vec2 disp = (dispSum / wsum) * clamp(wsum, 0.0, 1.0);
    vec2 sampleUv = clamp(uv - disp / av, 0.0, 1.0);
    gl_FragColor = IMG_NORM_PIXEL(inputImage, sampleUv);
}
""",
    'turbulent_displace': """/*{
  "DESCRIPTION": "Continuous turbulent-flow displacement (AE Turbulent Displace style): multi-octave noise field warps the whole frame, evolving over time. Meant to stay mounted on footage for the full clip duration, not just at a cut. amount is in pixels at 1080p and auto-scaled",
  "INPUTS": [
    {"NAME": "amount", "TYPE": "float", "DEFAULT": 18.0, "MIN": 0.0, "MAX": 120.0},
    {"NAME": "scale", "TYPE": "float", "DEFAULT": 3.0, "MIN": 0.2, "MAX": 20.0},
    {"NAME": "complexity", "TYPE": "float", "DEFAULT": 2.0, "MIN": 1.0, "MAX": 4.0},
    {"NAME": "evolution", "TYPE": "float", "DEFAULT": 0.25, "MIN": 0.0, "MAX": 3.0},
    {"NAME": "seed", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.0, "MAX": 100.0}
  ]
}*/
float hash_td(vec2 p) {
    return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453);
}
float noise_td(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = hash_td(i), b = hash_td(i + vec2(1.0, 0.0)), c = hash_td(i + vec2(0.0, 1.0)), d = hash_td(i + vec2(1.0, 1.0));
    return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}
float fbm_td(vec2 p, float oct) {
    float v = 0.0;
    float amp = 0.5;
    for (int i = 0; i < 4; i++) {
        if (float(i) >= oct) break;
        v += amp * (noise_td(p) * 2.0 - 1.0);
        p *= 2.07;
        amp *= 0.55;
    }
    return v;
}
void main() {
    vec2 uv = isf_FragNormCoord;
    float aspect = RENDERSIZE.x / max(RENDERSIZE.y, 1.0);
    vec2 av = vec2(aspect, 1.0);
    float minrs = max(min(RENDERSIZE.x, RENDERSIZE.y), 1.0);
    float k = minrs / 1080.0;
    vec2 p = uv * av * scale + vec2(seed * 13.0, seed * 7.0);
    float t = TIME * evolution;
    float dx = fbm_td(p + vec2(t, 0.0), complexity);
    float dy = fbm_td(p + vec2(0.0, t) + 17.0, complexity);
    vec2 disp = vec2(dx, dy) * (amount * k / minrs);
    vec2 sampleUv = clamp(uv + disp / av, 0.0, 1.0);
    gl_FragColor = IMG_NORM_PIXEL(inputImage, sampleUv);
}
""",
    'polar_warp': """/*{
  "DESCRIPTION": "Continuous polar-coordinates warp (AE Polar Coordinates style): remaps the frame between rectangular and polar space, with optional spin over time. interpolation 0=rectangular (no effect), 1=full polar/tunnel (extreme, use only for deliberate 'little planet' shots). Default is a mild lens-like distortion meant to stay mounted on footage for the full clip duration",
  "INPUTS": [
    {"NAME": "interpolation", "TYPE": "float", "DEFAULT": 0.15, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "zoom", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.1, "MAX": 4.0},
    {"NAME": "spin", "TYPE": "float", "DEFAULT": 0.0, "MIN": -3.0, "MAX": 3.0},
    {"NAME": "center", "TYPE": "point2D", "DEFAULT": [0.5, 0.5]}
  ]
}*/
void main() {
    vec2 uv = isf_FragNormCoord;
    float aspect = RENDERSIZE.x / max(RENDERSIZE.y, 1.0);
    vec2 av = vec2(aspect, 1.0);
    vec2 d = (uv - center) * av;
    float r = length(d) * zoom;
    float a = atan(d.y, d.x) + TIME * spin;
    // Polar target: angle maps to x (wrapped to the frame width), radius maps to y.
    vec2 polar_uv = vec2(fract(a / 6.28318530718 + 0.5), r);
    vec2 rect_uv = uv;
    vec2 mixed = mix(rect_uv, polar_uv, clamp(interpolation, 0.0, 1.0));
    gl_FragColor = IMG_NORM_PIXEL(inputImage, clamp(mixed, 0.0, 1.0));
}
""",
    'god_rays': """/*{
  "DESCRIPTION": "Screen-space volumetric light scattering (Tyndall / God Rays ISF): radiates directional light beams from lightPos out of bright highlights while preserving source alpha",
  "INPUTS": [
    {"NAME": "lightPos", "TYPE": "point2D", "DEFAULT": [0.5, 0.15]},
    {"NAME": "threshold", "TYPE": "float", "DEFAULT": 0.52, "MIN": 0.0, "MAX": 0.98},
    {"NAME": "density", "TYPE": "float", "DEFAULT": 0.85, "MIN": 0.1, "MAX": 1.5},
    {"NAME": "decay", "TYPE": "float", "DEFAULT": 0.93, "MIN": 0.75, "MAX": 0.99},
    {"NAME": "exposure", "TYPE": "float", "DEFAULT": 0.42, "MIN": 0.0, "MAX": 2.0},
    {"NAME": "rayColor", "TYPE": "color", "DEFAULT": [1.0, 0.94, 0.82, 1.0]},
    {"NAME": "samples", "TYPE": "float", "DEFAULT": 24.0, "MIN": 8.0, "MAX": 36.0}
  ]
}*/
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 orig = IMG_NORM_PIXEL(inputImage, uv);
    float n_s = clamp(samples, 8.0, 36.0);
    vec2 delta = (uv - lightPos) * (density / n_s);
    vec2 tc = uv;
    float illum_decay = 1.0;
    vec3 acc = vec3(0.0);
    for (int i = 0; i < 36; i++) {
        if (float(i) >= n_s) break;
        tc -= delta;
        vec4 s = IMG_NORM_PIXEL(inputImage, clamp(tc, 0.0, 1.0));
        float br = max(s.r, max(s.g, s.b));
        float w = smoothstep(threshold, threshold + 0.18, br) * s.a;
        acc += (s.rgb * w) * illum_decay;
        illum_decay *= decay;
    }
    vec3 rays = (acc / n_s) * exposure * rayColor.rgb;
    vec3 combined = orig.rgb + rays;
    float peak = max(combined.r, max(combined.g, combined.b));
    if (peak > 0.88) {
        float mapped = 0.88 + (peak - 0.88) / (1.0 + (peak - 0.88) * 1.5);
        combined *= (mapped / max(peak, 1e-5));
    }
    float out_a = clamp(max(orig.a, max(rays.r, max(rays.g, rays.b)) * 0.9), 0.0, 1.0);
    gl_FragColor = vec4(clamp(combined, 0.0, 1.0), out_a);
}
""",
    'glass_refraction': """/*{
  "DESCRIPTION": "Architectural fluted & frosted optical glass refraction (ISF): cylindrical rib refraction with chromatic dispersion, frosted blur, and Fresnel specular ridge highlights",
  "INPUTS": [
    {"NAME": "flutes", "TYPE": "float", "DEFAULT": 16.0, "MIN": 1.0, "MAX": 64.0},
    {"NAME": "angle", "TYPE": "float", "DEFAULT": 0.0, "MIN": -90.0, "MAX": 90.0},
    {"NAME": "refract", "TYPE": "float", "DEFAULT": 0.022, "MIN": 0.0, "MAX": 0.08},
    {"NAME": "dispersion", "TYPE": "float", "DEFAULT": 0.007, "MIN": 0.0, "MAX": 0.03},
    {"NAME": "frost", "TYPE": "float", "DEFAULT": 0.22, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "specular", "TYPE": "float", "DEFAULT": 0.26, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "tint", "TYPE": "color", "DEFAULT": [0.88, 0.95, 1.0, 1.0]},
    {"NAME": "drift", "TYPE": "float", "DEFAULT": 0.12, "MIN": 0.0, "MAX": 2.0}
  ]
}*/
void main() {
    vec2 uv = isf_FragNormCoord;
    float rad = radians(angle);
    vec2 axis = vec2(cos(rad), sin(rad));
    vec2 ortho = vec2(-axis.y, axis.x);
    float aspect = RENDERSIZE.x / max(RENDERSIZE.y, 1.0);
    float coord = dot((uv - 0.5) * vec2(aspect, 1.0), axis);
    float phase = coord * flutes * 6.2831853 + TIME * drift * 3.14159265;
    float slope = cos(phase);
    float ridge = pow(max(0.0, abs(sin(phase))), 6.0);
    vec2 r_vec = axis / vec2(aspect, 1.0);
    vec2 disp_uv = r_vec * (refract * slope);
    vec2 chr_uv = r_vec * (dispersion * slope);
    vec2 uvR = clamp(uv + disp_uv + chr_uv, 0.0, 1.0);
    vec2 uvG = clamp(uv + disp_uv, 0.0, 1.0);
    vec2 uvB = clamp(uv + disp_uv - chr_uv, 0.0, 1.0);
    vec4 sG = IMG_NORM_PIXEL(inputImage, uvG);
    float r_ch = IMG_NORM_PIXEL(inputImage, uvR).r;
    float b_ch = IMG_NORM_PIXEL(inputImage, uvB).b;
    vec3 sharp = vec3(r_ch, sG.g, b_ch);
    vec2 blur_d = (vec2(1.0) / max(RENDERSIZE, vec2(1.0))) * (1.0 + frost * 6.5);
    vec4 b1 = IMG_NORM_PIXEL(inputImage, clamp(uvG + blur_d, 0.0, 1.0));
    vec4 b2 = IMG_NORM_PIXEL(inputImage, clamp(uvG - blur_d, 0.0, 1.0));
    vec4 b3 = IMG_NORM_PIXEL(inputImage, clamp(uvG + vec2(blur_d.x, -blur_d.y), 0.0, 1.0));
    vec4 b4 = IMG_NORM_PIXEL(inputImage, clamp(uvG + vec2(-blur_d.x, blur_d.y), 0.0, 1.0));
    vec3 frosted = (sharp + b1.rgb + b2.rgb + b3.rgb + b4.rgb) * 0.2;
    vec3 glass_col = mix(sharp, frosted, clamp(frost, 0.0, 1.0));
    glass_col = mix(glass_col, glass_col * tint.rgb + tint.rgb * 0.08, 0.28);
    float a_avg = (sG.a * 2.0 + b1.a + b2.a + b3.a + b4.a) / 6.0;
    vec3 final_rgb = clamp(glass_col + vec3(ridge * specular) * a_avg, 0.0, 1.0);
    gl_FragColor = vec4(final_rgb, clamp(sG.a * 0.7 + a_avg * 0.3, 0.0, 1.0));
}
""",
    'glass_swipe': """/*{
  "DESCRIPTION": "Diagonal refractive magnified glass bar sweep with white rim and drop shadow (ISF MIT)",
  "INPUTS": [
    {"NAME": "angleDeg", "TYPE": "float", "DEFAULT": 22.0, "MIN": -75.0, "MAX": 75.0},
    {"NAME": "stripWidth", "TYPE": "float", "DEFAULT": 0.22, "MIN": 0.05, "MAX": 0.6},
    {"NAME": "magnify", "TYPE": "float", "DEFAULT": 1.25, "MIN": 1.0, "MAX": 2.2},
    {"NAME": "contrast", "TYPE": "float", "DEFAULT": 0.26, "MIN": -0.5, "MAX": 0.8},
    {"NAME": "tintStrength", "TYPE": "float", "DEFAULT": 0.16, "MIN": 0.0, "MAX": 0.6},
    {"NAME": "rimWidth", "TYPE": "float", "DEFAULT": 0.012, "MIN": 0.0, "MAX": 0.05},
    {"NAME": "rimOpacity", "TYPE": "float", "DEFAULT": 0.95, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "shadowDist", "TYPE": "float", "DEFAULT": 0.022, "MIN": 0.0, "MAX": 0.08},
    {"NAME": "shadowSoft", "TYPE": "float", "DEFAULT": 0.032, "MIN": 0.002, "MAX": 0.1},
    {"NAME": "shadowOpacity", "TYPE": "float", "DEFAULT": 0.50, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "start", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 30.0},
    {"NAME": "span", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.1, "MAX": 10.0}
  ]
}*/
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 base = IMG_NORM_PIXEL(inputImage, uv);
    float u = clamp((TIME - start) / max(span, 1e-4), 0.0, 1.0);
    float ease_u = 1.0 - pow(1.0 - u, 2.8);
    float center_x = mix(-0.35, 1.35, ease_u);
    float rad = radians(angleDeg);
    vec2 nrm = vec2(cos(rad), sin(rad));
    float d = abs(dot(uv - vec2(center_x, 0.5), nrm));
    float half_w = stripWidth * 0.5;
    float strip_mask = 1.0 - smoothstep(half_w - 0.003, half_w + 0.003, d);

    vec2 sh_off = vec2(-0.7071, 0.7071) * shadowDist;
    float d_sh = abs(dot((uv + sh_off) - vec2(center_x, 0.5), nrm));
    float sh_mask = (1.0 - smoothstep(half_w - 0.002, half_w + shadowSoft, d_sh)) * (1.0 - strip_mask);

    vec2 zoom_uv = clamp((uv - 0.5) / max(magnify, 1.0) + 0.5, 0.0, 1.0);
    vec3 inner = IMG_NORM_PIXEL(inputImage, zoom_uv).rgb;
    inner = clamp((inner - 0.5) * (1.0 + contrast) + 0.5, 0.0, 1.0);
    inner = mix(inner, inner * vec3(1.06, 0.93, 1.08) + vec3(0.03, 0.0, 0.04), tintStrength);

    float rim_dist = abs(d - half_w);
    float rim = (1.0 - smoothstep(0.0, max(rimWidth, 1e-4), rim_dist)) * rimOpacity;

    vec3 out_rgb = base.rgb * (1.0 - sh_mask * shadowOpacity);
    out_rgb = mix(out_rgb, inner, strip_mask);
    out_rgb = mix(out_rgb, vec3(1.0), clamp(rim * 0.9, 0.0, 1.0));
    gl_FragColor = vec4(clamp(out_rgb, 0.0, 1.0), base.a);
}
""",
    'outline_pop': """/*{
  "DESCRIPTION": "Additive zooming neon edge-outline shockwave burst with multi-echo stagger (ISF MIT)",
  "INPUTS": [
    {"NAME": "start", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 30.0},
    {"NAME": "span", "TYPE": "float", "DEFAULT": 0.67, "MIN": 0.1, "MAX": 10.0},
    {"NAME": "maxScale", "TYPE": "float", "DEFAULT": 1.80, "MIN": 1.05, "MAX": 3.0},
    {"NAME": "edgeGain", "TYPE": "float", "DEFAULT": 2.2, "MIN": 0.5, "MAX": 6.0},
    {"NAME": "edgeThreshold", "TYPE": "float", "DEFAULT": 0.12, "MIN": 0.0, "MAX": 0.6},
    {"NAME": "echoCount", "TYPE": "float", "DEFAULT": 1.0, "MIN": 1.0, "MAX": 4.0},
    {"NAME": "stagger", "TYPE": "float", "DEFAULT": 0.08, "MIN": 0.01, "MAX": 0.4},
    {"NAME": "blurTaps", "TYPE": "float", "DEFAULT": 7.0, "MIN": 1.0, "MAX": 11.0},
    {"NAME": "tintR", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.0, "MAX": 1.5},
    {"NAME": "tintG", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.0, "MAX": 1.5},
    {"NAME": "tintB", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.0, "MAX": 1.5},
    {"NAME": "mixAmount", "TYPE": "float", "DEFAULT": 0.95, "MIN": 0.0, "MAX": 2.0}
  ]
}*/
float _luma_op(vec3 c) {
    return dot(c, vec3(0.2126, 0.7152, 0.0722));
}
float _sobel_edge(vec2 uv, vec2 px) {
    float tl = _luma_op(IMG_NORM_PIXEL(inputImage, uv + vec2(-px.x, -px.y)).rgb);
    float tc = _luma_op(IMG_NORM_PIXEL(inputImage, uv + vec2(0.0,   -px.y)).rgb);
    float tr = _luma_op(IMG_NORM_PIXEL(inputImage, uv + vec2(px.x,  -px.y)).rgb);
    float ml = _luma_op(IMG_NORM_PIXEL(inputImage, uv + vec2(-px.x,  0.0)).rgb);
    float mr = _luma_op(IMG_NORM_PIXEL(inputImage, uv + vec2(px.x,   0.0)).rgb);
    float bl = _luma_op(IMG_NORM_PIXEL(inputImage, uv + vec2(-px.x,  px.y)).rgb);
    float bc = _luma_op(IMG_NORM_PIXEL(inputImage, uv + vec2(0.0,    px.y)).rgb);
    float br = _luma_op(IMG_NORM_PIXEL(inputImage, uv + vec2(px.x,   px.y)).rgb);
    float gx = -tl - 2.0 * ml - bl + tr + 2.0 * mr + br;
    float gy = -tl - 2.0 * tc - tr + bl + 2.0 * bc + br;
    return length(vec2(gx, gy));
}
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 base = IMG_NORM_PIXEL(inputImage, uv);
    vec2 px = 1.0 / max(RENDERSIZE, vec2(1.0));
    int n_echo = int(clamp(echoCount, 1.0, 4.0));
    int taps = int(clamp(blurTaps, 1.0, 11.0));
    vec3 accum = vec3(0.0);
    vec3 tint_col = vec3(tintR, tintG, tintB);
    for (int k = 0; k < 4; k++) {
        if (k >= n_echo) break;
        float t_local = TIME - start - float(k) * stagger;
        if (t_local < 0.0 || t_local > span) continue;
        float u = clamp(t_local / max(span, 1e-4), 0.0, 1.0);
        float ease_u = 1.0 - pow(1.0 - u, 3.0);
        float sc = mix(1.0, maxScale, ease_u);
        float env = smoothstep(0.0, 0.22, u) * (1.0 - smoothstep(0.25, 1.0, u));
        float edge_sum = 0.0;
        for (int i = 0; i < 11; i++) {
            if (i >= taps) break;
            float fi = (taps > 1) ? (float(i) / float(taps - 1) - 0.5) : 0.0;
            float s_tap = max(sc * (1.0 + fi * 0.06), 1.0);
            vec2 suv = (uv - 0.5) / s_tap + 0.5;
            if (suv.x >= 0.0 && suv.x <= 1.0 && suv.y >= 0.0 && suv.y <= 1.0) {
                edge_sum += _sobel_edge(suv, px);
            }
        }
        float e = max(edge_sum / float(taps) * edgeGain - edgeThreshold, 0.0);
        accum += tint_col * clamp(e, 0.0, 1.5) * env;
    }
    vec3 out_rgb = clamp(base.rgb + accum * mixAmount, 0.0, 1.0);
    gl_FragColor = vec4(out_rgb, base.a);
}
""",
    'optical_clarity': """/*{
  "DESCRIPTION": "Idol-stage S-curve contrast, overhead spotlight, highlight diffusion & multiscale clarity (ISF MIT)",
  "INPUTS": [
    {"NAME": "contrast", "TYPE": "float", "DEFAULT": 1.22, "MIN": 0.6, "MAX": 2.0},
    {"NAME": "spotStops", "TYPE": "float", "DEFAULT": 0.55, "MIN": -1.5, "MAX": 2.0},
    {"NAME": "spotCenterY", "TYPE": "float", "DEFAULT": 0.12, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "diffusionDensity", "TYPE": "float", "DEFAULT": 0.26, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "diffusionRadius", "TYPE": "float", "DEFAULT": 0.024, "MIN": 0.002, "MAX": 0.08},
    {"NAME": "highlightThresh", "TYPE": "float", "DEFAULT": 0.58, "MIN": 0.2, "MAX": 0.95},
    {"NAME": "sharpenAmp", "TYPE": "float", "DEFAULT": 0.32, "MIN": 0.0, "MAX": 1.2},
    {"NAME": "unsharpRadius", "TYPE": "float", "DEFAULT": 0.008, "MIN": 0.001, "MAX": 0.03},
    {"NAME": "rosyTint", "TYPE": "float", "DEFAULT": 0.18, "MIN": 0.0, "MAX": 0.8}
  ]
}*/
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 src = IMG_NORM_PIXEL(inputImage, uv);
    vec2 px = 1.0 / max(RENDERSIZE, vec2(1.0));
    vec3 c = src.rgb;

    vec3 lo = IMG_NORM_PIXEL(inputImage, uv + vec2(px.x * 2.0, 0.0)).rgb
            + IMG_NORM_PIXEL(inputImage, uv - vec2(px.x * 2.0, 0.0)).rgb
            + IMG_NORM_PIXEL(inputImage, uv + vec2(0.0, px.y * 2.0)).rgb
            + IMG_NORM_PIXEL(inputImage, uv - vec2(0.0, px.y * 2.0)).rgb;
    lo *= 0.25;
    vec3 wide = IMG_NORM_PIXEL(inputImage, uv + vec2(unsharpRadius, 0.0)).rgb
              + IMG_NORM_PIXEL(inputImage, uv - vec2(unsharpRadius, 0.0)).rgb
              + IMG_NORM_PIXEL(inputImage, uv + vec2(0.0, unsharpRadius)).rgb
              + IMG_NORM_PIXEL(inputImage, uv - vec2(0.0, unsharpRadius)).rgb;
    wide *= 0.25;
    c = c + (c - lo) * sharpenAmp + (c - wide) * (sharpenAmp * 0.45);

    vec3 diff = vec3(0.0);
    for (int i = 0; i < 8; i++) {
        float ang = float(i) * 0.78539816;
        vec2 off = vec2(cos(ang), sin(ang)) * diffusionRadius;
        vec3 s = IMG_NORM_PIXEL(inputImage, uv + off).rgb;
        float br = max(s.r, max(s.g, s.b));
        float gate = smoothstep(highlightThresh, 1.0, br);
        diff += s * gate;
    }
    diff *= 0.125;
    c = c + diff * diffusionDensity;

    vec2 sp = (uv - vec2(0.5, spotCenterY)) * vec2(0.55, 1.25);
    float spot = exp(-dot(sp, sp) * 2.4);
    c *= pow(2.0, spotStops * spot);

    c = clamp((c - 0.5) * contrast + 0.5, 0.0, 1.0);
    c = mix(c, c * vec3(1.08, 0.90, 1.04), rosyTint);
    gl_FragColor = vec4(clamp(c, 0.0, 1.0), src.a);
}
""",
    'depth_parallax': """/*{
  "DESCRIPTION": "2.5D depth-map camera parallax shift with depth-edge softening and edge-safe overscan (ISF MIT)",
  "INPUTS": [
    {"NAME": "shiftX", "TYPE": "float", "DEFAULT": 0.020, "MIN": -0.08, "MAX": 0.08},
    {"NAME": "shiftY", "TYPE": "float", "DEFAULT": 0.004, "MIN": -0.08, "MAX": 0.08},
    {"NAME": "zoom", "TYPE": "float", "DEFAULT": 0.04, "MIN": 0.0, "MAX": 0.25},
    {"NAME": "focusDepth", "TYPE": "float", "DEFAULT": 0.5, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "depthSoften", "TYPE": "float", "DEFAULT": 0.004, "MIN": 0.0, "MAX": 0.025},
    {"NAME": "motionMode", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 2.0}
  ]
}*/
float _sample_depth(vec2 uv, float soft) {
    if (hasBgImage > 0) {
        float d0 = IMG_NORM_PIXEL(bgImage, uv).r;
        if (soft <= 1e-5) return d0;
        float d1 = IMG_NORM_PIXEL(bgImage, uv + vec2(soft, 0.0)).r;
        float d2 = IMG_NORM_PIXEL(bgImage, uv - vec2(soft, 0.0)).r;
        float d3 = IMG_NORM_PIXEL(bgImage, uv + vec2(0.0, soft)).r;
        float d4 = IMG_NORM_PIXEL(bgImage, uv - vec2(0.0, soft)).r;
        return (d0 * 2.0 + d1 + d2 + d3 + d4) / 6.0;
    }
    vec3 rgb = IMG_NORM_PIXEL(inputImage, uv).rgb;
    return dot(rgb, vec3(0.2126, 0.7152, 0.0722));
}
void main() {
    vec2 uv = isf_FragNormCoord;
    float prog = clamp(TIME / max(DURATION, 1e-4), 0.0, 1.0);
    float d = _sample_depth(uv, depthSoften);
    float rel = d - focusDepth;
    vec2 delta = vec2(0.0);
    if (motionMode < 0.5) {
        float s = sin((prog - 0.5) * 3.14159265);
        delta = vec2(shiftX * s, shiftY * s);
    } else if (motionMode < 1.5) {
        float ang = prog * 6.2831853;
        delta = vec2(shiftX * cos(ang), shiftY * sin(ang));
    } else {
        delta = (uv - 0.5) * (-zoom * prog * 1.5);
    }
    float safe_zoom = 1.0 + max(abs(shiftX), abs(shiftY)) * 1.4 + zoom;
    vec2 suv = (uv - 0.5) / safe_zoom + 0.5 - delta * rel;
    gl_FragColor = IMG_NORM_PIXEL(inputImage, clamp(suv, 0.0, 1.0));
}
""",
    'alpha_rim_glow': """/*{
  "DESCRIPTION": "Silhouette or full-color RGBA subject with neon inner/outer edge rim and soft outer bloom (ISF MIT)",
  "INPUTS": [
    {"NAME": "silhouetteMix", "TYPE": "float", "DEFAULT": 0.85, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "edgeThickness", "TYPE": "float", "DEFAULT": 4.0, "MIN": 0.5, "MAX": 16.0},
    {"NAME": "edgeIntensity", "TYPE": "float", "DEFAULT": 2.4, "MIN": 0.0, "MAX": 6.0},
    {"NAME": "glowRadius", "TYPE": "float", "DEFAULT": 14.0, "MIN": 1.0, "MAX": 48.0},
    {"NAME": "glowIntensity", "TYPE": "float", "DEFAULT": 0.75, "MIN": 0.0, "MAX": 3.0},
    {"NAME": "rimR", "TYPE": "float", "DEFAULT": 0.22, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "rimG", "TYPE": "float", "DEFAULT": 0.74, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "rimB", "TYPE": "float", "DEFAULT": 0.97, "MIN": 0.0, "MAX": 1.0}
  ]
}*/
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 src = IMG_NORM_PIXEL(inputImage, uv);
    vec2 px = (1.0 / max(RENDERSIZE, vec2(1.0))) * (RENDERSIZE.y / 1080.0);
    float inner_min = src.a;
    float outer_max = src.a;
    for (int i = 0; i < 8; i++) {
        float ang = float(i) * 0.78539816;
        vec2 off = vec2(cos(ang), sin(ang)) * px * edgeThickness;
        float a_s = IMG_NORM_PIXEL(inputImage, uv + off).a;
        inner_min = min(inner_min, a_s);
        outer_max = max(outer_max, a_s);
    }
    float rim_band = clamp(src.a - inner_min, 0.0, 1.0) * edgeIntensity;
    float outer_ring = clamp(outer_max - src.a, 0.0, 1.0);
    float glow_acc = 0.0;
    for (int i = 0; i < 12; i++) {
        float ang = float(i) * 0.52359878;
        vec2 off1 = vec2(cos(ang), sin(ang)) * px * (glowRadius * 0.45);
        vec2 off2 = vec2(cos(ang), sin(ang)) * px * glowRadius;
        float a1 = IMG_NORM_PIXEL(inputImage, uv + off1).a;
        float a2 = IMG_NORM_PIXEL(inputImage, uv + off2).a;
        glow_acc += (a1 * 0.65 + a2 * 0.35);
    }
    glow_acc /= 12.0;
    float halo = clamp(glow_acc * (1.0 - src.a * 0.65) + outer_ring * 0.5, 0.0, 1.0) * glowIntensity;
    vec3 rim_col = vec3(rimR, rimG, rimB);
    vec3 body_col = mix(src.rgb, vec3(0.0), clamp(silhouetteMix, 0.0, 1.0));
    vec3 combined = body_col * src.a + rim_col * (rim_band * src.a + halo);
    float out_a = clamp(max(src.a, halo * 0.9), 0.0, 1.0);
    vec3 straight_rgb = out_a > 1e-4 ? clamp(combined / out_a, 0.0, 1.0) : vec3(0.0);
    gl_FragColor = vec4(straight_rgb, out_a);
}
""",
    'white_mist': """/*{
  "DESCRIPTION": "Optical White Mist diffusion with airy veiling glare lifting adjacent shadows (MIT)",
  "INPUTS": [
    {"NAME": "strength", "TYPE": "float", "DEFAULT": 0.36, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "radius", "TYPE": "float", "DEFAULT": 14.0, "MIN": 2.0, "MAX": 48.0},
    {"NAME": "veil_lift", "TYPE": "float", "DEFAULT": 0.085, "MIN": 0.0, "MAX": 0.25},
    {"NAME": "warmth", "TYPE": "float", "DEFAULT": 0.06, "MIN": -0.3, "MAX": 0.3}
  ]
}*/
float luma_wm(vec3 c) {
    return dot(c, vec3(0.2126, 0.7152, 0.0722));
}
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 base = IMG_NORM_PIXEL(inputImage, uv);
    vec2 px = (1.0 / max(RENDERSIZE, vec2(1.0))) * (RENDERSIZE.y / 1080.0);
    vec3 acc_mid = vec3(0.0);
    vec3 acc_wide = vec3(0.0);
    vec3 acc_veil = vec3(0.0);
    float w_mid = 0.0;
    float w_wide = 0.0;
    float w_veil = 0.0;
    for (int i = 0; i < 16; i++) {
        float ang = float(i) * 0.39269908;
        vec2 dir = vec2(cos(ang), sin(ang));
        vec3 s1 = IMG_NORM_PIXEL(inputImage, uv + dir * px * (radius * 0.42)).rgb;
        vec3 s2 = IMG_NORM_PIXEL(inputImage, uv + dir * px * radius).rgb;
        vec3 s3 = IMG_NORM_PIXEL(inputImage, uv + dir * px * (radius * 2.15)).rgb;
        acc_mid += s1 * 0.55 + s2 * 0.45;
        w_mid += 1.0;
        acc_wide += s2 * 0.38 + s3 * 0.62;
        w_wide += 1.0;
        // 4th ultra-wide optical veiling-glare ring (8 taps each at 4.5x & 8.0x)
        float far_mul = (mod(float(i), 2.0) < 0.5) ? 4.5 : 8.0;
        vec3 s4 = IMG_NORM_PIXEL(inputImage, uv + dir * px * (radius * far_mul)).rgb;
        acc_veil += s3 * 0.32 + s4 * 0.68;
        w_veil += 1.0;
    }
    vec3 scatter_mid = acc_mid / max(w_mid, 1e-4);
    vec3 scatter_wide = acc_wide / max(w_wide, 1e-4);
    vec3 scatter_veil = mix(scatter_wide, acc_veil / max(w_veil, 1e-4), 0.65);
    vec3 tint = vec3(1.0 + warmth * 0.45, 1.0 + warmth * 0.12, 1.0 - warmth * 0.35);
    float hi_mask = smoothstep(0.32, 0.96, luma_wm(scatter_mid));
    vec3 bloom = scatter_mid * (0.28 + 0.72 * hi_mask) * tint;
    float veil_l = luma_wm(scatter_veil);
    // Scale veiling glare by wide ambient luminance so pure-dark scenes stay un-washed
    vec3 veil = scatter_veil * tint * veil_lift * (0.45 + 0.95 * veil_l);
    vec3 soft_base = mix(base.rgb, 1.0 - (1.0 - clamp(base.rgb, 0.0, 1.0)) * (1.0 - clamp(bloom * strength * 0.72, 0.0, 1.0)), 0.92);
    vec3 out_rgb = clamp(soft_base + veil * (1.0 - clamp(base.rgb, 0.0, 1.0)) * (1.0 + strength * 0.65), 0.0, 1.0);
    out_rgb = mix(out_rgb, scatter_mid, strength * 0.10);
    gl_FragColor = vec4(clamp(out_rgb, 0.0, 1.0), base.a);
}
""",
    'black_pro_mist': """/*{
  "DESCRIPTION": "Tiffen-inspired Black Pro-Mist highlight-only optical diffusion keeping deep shadows intact (MIT)",
  "INPUTS": [
    {"NAME": "strength", "TYPE": "float", "DEFAULT": 0.30, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "threshold", "TYPE": "float", "DEFAULT": 0.62, "MIN": 0.1, "MAX": 0.95},
    {"NAME": "radius", "TYPE": "float", "DEFAULT": 12.0, "MIN": 2.0, "MAX": 42.0}
  ]
}*/
float luma_bpm(vec3 c) {
    return dot(c, vec3(0.2126, 0.7152, 0.0722));
}
vec3 gated_hi(vec3 c, float thr) {
    float l = luma_bpm(c);
    float m = smoothstep(thr, min(1.0, thr + 0.28), l);
    return c * m;
}
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 base = IMG_NORM_PIXEL(inputImage, uv);
    vec2 px = (1.0 / max(RENDERSIZE, vec2(1.0))) * (RENDERSIZE.y / 1080.0);
    vec3 glow = vec3(0.0);
    float wsum = 0.0;
    for (int i = 0; i < 16; i++) {
        float ang = float(i) * 0.39269908;
        vec2 dir = vec2(cos(ang), sin(ang));
        vec3 s1 = gated_hi(IMG_NORM_PIXEL(inputImage, uv + dir * px * (radius * 0.35)).rgb, threshold);
        vec3 s2 = gated_hi(IMG_NORM_PIXEL(inputImage, uv + dir * px * radius).rgb, threshold);
        vec3 s3 = gated_hi(IMG_NORM_PIXEL(inputImage, uv + dir * px * (radius * 1.85)).rgb, threshold);
        glow += s1 * 0.50 + s2 * 0.34 + s3 * 0.16;
        wsum += 1.0;
    }
    glow /= max(wsum, 1e-4);
    vec3 added = clamp(glow * strength * 0.95, 0.0, 1.0);
    vec3 out_rgb = 1.0 - (1.0 - clamp(base.rgb, 0.0, 1.0)) * (1.0 - added);
    gl_FragColor = vec4(clamp(out_rgb, 0.0, 1.0), base.a);
}
""",
    'minidv_ccd': """/*{
  "DESCRIPTION": "Early-2000s 3CCD MiniDV optical shader: vertical highlight smear, chroma softness, faint edge CA, grain (MIT)",
  "INPUTS": [
    {"NAME": "bloom", "TYPE": "float", "DEFAULT": 0.28, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "chroma_soft", "TYPE": "float", "DEFAULT": 0.45, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "aberration", "TYPE": "float", "DEFAULT": 0.0022, "MIN": 0.0, "MAX": 0.015},
    {"NAME": "grain", "TYPE": "float", "DEFAULT": 0.032, "MIN": 0.0, "MAX": 0.15}
  ]
}*/
float hash_dv(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}
vec3 rgb_to_yc(vec3 c) {
    float y = dot(c, vec3(0.299, 0.587, 0.114));
    return vec3(y, c.b - y, c.r - y);
}
vec3 yc_to_rgb(vec3 yc) {
    return vec3(yc.x + yc.z, yc.x - 0.1942 * yc.y - 0.5094 * yc.z, yc.x + yc.y);
}
void main() {
    vec2 uv = isf_FragNormCoord;
    vec2 px = 1.0 / max(RENDERSIZE, vec2(1.0));
    vec2 off_ca = (uv - 0.5) * aberration;
    vec3 c_r = IMG_NORM_PIXEL(inputImage, uv + off_ca).rgb;
    vec4 base = IMG_NORM_PIXEL(inputImage, uv);
    vec3 c_b = IMG_NORM_PIXEL(inputImage, uv - off_ca).rgb;
    vec3 rgb = vec3(c_r.r, base.g, c_b.b);
    vec3 yc0 = rgb_to_yc(rgb);
    float c_off = 2.5 * px.x * (0.5 + chroma_soft);
    vec3 ycl = rgb_to_yc(IMG_NORM_PIXEL(inputImage, uv - vec2(c_off, 0.0)).rgb);
    vec3 ycr = rgb_to_yc(IMG_NORM_PIXEL(inputImage, uv + vec2(c_off, 0.0)).rgb);
    vec3 yc_soft = vec3(yc0.x, mix(yc0.y, (ycl.y + yc0.y + ycr.y) / 3.0, chroma_soft), mix(yc0.z, (ycl.z + yc0.z + ycr.z) / 3.0, chroma_soft));
    rgb = clamp(yc_to_rgb(yc_soft), 0.0, 1.0);
    vec3 vbloom = vec3(0.0);
    for (int i = -3; i <= 3; i++) {
        vec3 s = IMG_NORM_PIXEL(inputImage, uv + vec2(0.0, float(i) * px.y * 4.5)).rgb;
        float hi = smoothstep(0.68, 0.99, dot(s, vec3(0.2126, 0.7152, 0.0722)));
        vbloom += s * hi;
    }
    vbloom /= 7.0;
    rgb = 1.0 - (1.0 - rgb) * (1.0 - clamp(vbloom * bloom * 0.72, 0.0, 1.0));
    float n = (hash_dv(uv * RENDERSIZE + vec2(TIME * 37.3, float(FRAMEINDEX) * 13.7)) - 0.5) * 2.0 * grain;
    rgb = clamp(rgb + vec3(n), 0.0, 1.0);
    gl_FragColor = vec4(rgb, base.a);
}
""",
    'film_print_grade': """/*{
  "DESCRIPTION": "3-zone cinema film print grade with lifted toe, subtractive saturation, highlight desaturation, and organic grain (MIT)",
  "INPUTS": [
    {"NAME": "toe_lift", "TYPE": "float", "DEFAULT": 0.038, "MIN": 0.0, "MAX": 0.16},
    {"NAME": "contrast", "TYPE": "float", "DEFAULT": 0.96, "MIN": 0.6, "MAX": 1.6},
    {"NAME": "saturation", "TYPE": "float", "DEFAULT": 0.88, "MIN": 0.0, "MAX": 1.6},
    {"NAME": "hi_desat", "TYPE": "float", "DEFAULT": 0.25, "MIN": 0.0, "MAX": 0.8},
    {"NAME": "shadow_tint", "TYPE": "color", "DEFAULT": [0.02, 0.048, 0.068, 1.0]},
    {"NAME": "mid_tint", "TYPE": "color", "DEFAULT": [0.50, 0.50, 0.50, 1.0]},
    {"NAME": "hi_tint", "TYPE": "color", "DEFAULT": [1.0, 0.975, 0.945, 1.0]},
    {"NAME": "grain", "TYPE": "float", "DEFAULT": 0.018, "MIN": 0.0, "MAX": 0.12}
  ]
}*/
float hash_fp(vec2 p) {
    p = fract(p * vec2(234.34, 435.345));
    p += dot(p, p + 34.23);
    return fract(p.x * p.y);
}
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 src = IMG_NORM_PIXEL(inputImage, uv);
    vec3 c = clamp(src.rgb, 0.0, 1.0);
    c = clamp((c - 0.45) * contrast + 0.45, 0.0, 1.0);
    float l = dot(c, vec3(0.2126, 0.7152, 0.0722));
    vec3 shoulder = c / (vec3(1.0) + max(c - 0.65, vec3(0.0)) * 0.42);
    c = mix(c, shoulder, 0.55);
    float sh_w = exp(-pow((l - 0.16) / 0.24, 2.0));
    float hi_w = exp(-pow((l - 0.84) / 0.22, 2.0));
    float mid_w = clamp(1.0 - sh_w - hi_w, 0.0, 1.0);
    vec3 sh_shift = (shadow_tint.rgb - vec3(0.03)) * 0.85;
    vec3 mid_shift = (mid_tint.rgb - vec3(0.5)) * 0.30;
    vec3 hi_mult = mix(vec3(1.0), hi_tint.rgb, 0.55);
    c = clamp(c + sh_shift * sh_w + mid_shift * mid_w, 0.0, 1.0);
    c = mix(c, c * hi_mult, hi_w);
    c = toe_lift + (1.0 - toe_lift * 1.15) * c;
    float y = dot(c, vec3(0.2126, 0.7152, 0.0722));
    float eff_sat = saturation * (1.0 - hi_desat * hi_w);
    c = clamp(mix(vec3(y), c, eff_sat), 0.0, 1.0);
    float n = (hash_fp(uv * RENDERSIZE + vec2(TIME * 41.9, float(FRAMEINDEX) * 17.1)) - 0.5) * 2.0 * grain;
    float grain_mask = 0.45 + 0.55 * (1.0 - abs(y - 0.45) * 1.6);
    c = clamp(c + vec3(n * clamp(grain_mask, 0.2, 1.0)), 0.0, 1.0);
    gl_FragColor = vec4(c, src.a);
}
""",
    'impact_flash_invert': """/*{
  "DESCRIPTION": "Action anime hitstop impact combo: pure-black frame -> pure-white flash -> high-contrast B&W jagged invert frame with subtle RGB split (MIT)",
  "INPUTS": [
    {"NAME": "at", "TYPE": "float", "DEFAULT": 0.125, "MIN": 0.0, "MAX": 30.0},
    {"NAME": "fps", "TYPE": "float", "DEFAULT": 24.0, "MIN": 1.0, "MAX": 120.0},
    {"NAME": "black_frames", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.0, "MAX": 3.0},
    {"NAME": "white_frames", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.0, "MAX": 3.0},
    {"NAME": "invert_frames", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.0, "MAX": 3.0},
    {"NAME": "sawtooth_strength", "TYPE": "float", "DEFAULT": 0.75, "MIN": 0.0, "MAX": 1.0},
    {"NAME": "chroma_split", "TYPE": "float", "DEFAULT": 0.012, "MIN": 0.0, "MAX": 0.05}
  ]
}*/
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 src = IMG_NORM_PIXEL(inputImage, uv);
    float ef = (TIME - at) * max(fps, 1.0);
    float b_end = black_frames;
    float w_end = b_end + white_frames;
    float i_end = w_end + invert_frames;
    if (ef >= 0.0 && ef < b_end) {
        gl_FragColor = vec4(vec3(0.008), src.a);
        return;
    }
    if (ef >= b_end && ef < w_end) {
        gl_FragColor = vec4(vec3(0.996), src.a);
        return;
    }
    if (ef >= w_end && ef < i_end) {
        vec2 px = 1.0 / max(RENDERSIZE, vec2(1.0));
        vec2 off = vec2(chroma_split, 0.0);
        float cr = IMG_NORM_PIXEL(inputImage, uv + off).r;
        float cg = src.g;
        float cb = IMG_NORM_PIXEL(inputImage, uv - off).b;
        float y = dot(vec3(cr, cg, cb), vec3(0.2126, 0.7152, 0.0722));
        // Gamma-lift dark anime scenes before thresholding so silhouettes & sparks stay razor-crisp
        float y_lift = pow(clamp(y, 0.0, 1.0), 0.52);
        float y_r = pow(clamp(dot(IMG_NORM_PIXEL(inputImage, uv + vec2(px.x * 2.0, 0.0)).rgb, vec3(0.2126, 0.7152, 0.0722)), 0.0, 1.0), 0.52);
        float y_u = pow(clamp(dot(IMG_NORM_PIXEL(inputImage, uv + vec2(0.0, px.y * 2.0)).rgb, vec3(0.2126, 0.7152, 0.0722)), 0.0, 1.0), 0.52);
        float edge = smoothstep(0.06, 0.22, length(vec2(y_r - y_lift, y_u - y_lift)));
        // Graphic B&W invert: bright sparks/backlight snap to stark black ink, silhouettes pop in white/black
        float bw = 1.0 - smoothstep(0.22, 0.44, y_lift);
        bw = mix(bw, 1.0 - bw, edge * 0.85);
        // Straight irregular outer manga speed-lines only (ZERO spiral twist, clean center for characters)
        vec2 d = (uv - 0.5) * vec2(RENDERSIZE.x / max(RENDERSIZE.y, 1.0), 1.0);
        float ang = atan(d.y, abs(d.x) < 1e-5 ? 1e-5 : d.x);
        float rad = length(d);
        float burst = abs(sin(ang * 37.0) * sin(ang * 61.0 + 1.3) * sin(ang * 19.0 - 0.7));
        float streak = smoothstep(0.26, 0.52, burst) * smoothstep(0.36, 0.68, rad);
        float inv_v = mix(bw, bw * (1.0 - streak * 0.92), sawtooth_strength);
        vec3 col = vec3(inv_v);
        col.r = clamp(col.r + edge * chroma_split * 18.0, 0.0, 1.0);
        col.b = clamp(col.b + edge * chroma_split * 14.0, 0.0, 1.0);
        gl_FragColor = vec4(col, src.a);
        return;
    }
    gl_FragColor = src;
}
""",
}

_DEEP_GLOW_PREFILTER_GLSL = """#version 330 core
in vec2 isf_FragNormCoord;
out vec4 o_fragColor;
uniform sampler2D u_src;
uniform float threshold;
uniform float softKnee;
uniform int useAlpha;
void main() {
    vec4 src = texture(u_src, clamp(isf_FragNormCoord, 0.0, 1.0));
    vec3 c = src.rgb * (useAlpha > 0 ? src.a : 1.0);
    float br = max(c.r, max(c.g, c.b));
    float knee = max(threshold * softKnee, 1e-4);
    float soft = clamp(br - threshold + knee, 0.0, 2.0 * knee);
    soft = (soft * soft) / (4.0 * knee + 1e-4);
    float contrib = max(soft, br - threshold) / max(br, 1e-4);
    o_fragColor = vec4(c * max(contrib, 0.0), 1.0);
}
"""

_DEEP_GLOW_DOWN_GLSL = """#version 330 core
in vec2 isf_FragNormCoord;
out vec4 o_fragColor;
uniform sampler2D u_src;
uniform vec2 texelSize;
float luma_karis(vec3 c) {
    return dot(c, vec3(0.2126, 0.7152, 0.0722));
}
vec4 karis_sample(vec2 uv) {
    vec3 c = texture(u_src, clamp(uv, 0.0, 1.0)).rgb;
    float w = 1.0 / (1.0 + luma_karis(c));
    return vec4(c * w, w);
}
void main() {
    vec2 uv = isf_FragNormCoord;
    vec2 d = texelSize * 1.0;
    vec4 s = karis_sample(uv) * 0.4;
    s += karis_sample(uv + vec2(-d.x, -d.y)) * 0.15;
    s += karis_sample(uv + vec2( d.x, -d.y)) * 0.15;
    s += karis_sample(uv + vec2(-d.x,  d.y)) * 0.15;
    s += karis_sample(uv + vec2( d.x,  d.y)) * 0.15;
    o_fragColor = vec4(s.rgb / max(s.a, 1e-5), 1.0);
}
"""

_DEEP_GLOW_UP_GLSL = """#version 330 core
in vec2 isf_FragNormCoord;
out vec4 o_fragColor;
uniform sampler2D u_low;
uniform sampler2D u_curr;
uniform vec2 texelSize;
uniform float radius;
uniform float decayWeight;
void main() {
    vec2 uv = isf_FragNormCoord;
    vec2 d = texelSize * radius * 1.15;
    vec3 tent = texture(u_low, clamp(uv, 0.0, 1.0)).rgb * 4.0;
    tent += (texture(u_low, clamp(uv + vec2(-d.x, 0.0), 0.0, 1.0)).rgb
           + texture(u_low, clamp(uv + vec2( d.x, 0.0), 0.0, 1.0)).rgb
           + texture(u_low, clamp(uv + vec2(0.0, -d.y), 0.0, 1.0)).rgb
           + texture(u_low, clamp(uv + vec2(0.0,  d.y), 0.0, 1.0)).rgb) * 2.0;
    tent += (texture(u_low, clamp(uv + vec2(-d.x, -d.y), 0.0, 1.0)).rgb
           + texture(u_low, clamp(uv + vec2( d.x, -d.y), 0.0, 1.0)).rgb
           + texture(u_low, clamp(uv + vec2(-d.x,  d.y), 0.0, 1.0)).rgb
           + texture(u_low, clamp(uv + vec2( d.x,  d.y), 0.0, 1.0)).rgb);
    tent /= 16.0;
    vec3 curr = texture(u_curr, clamp(uv, 0.0, 1.0)).rgb;
    o_fragColor = vec4(curr + tent * decayWeight, 1.0);
}
"""

_DEEP_GLOW_COMP_GLSL = """#version 330 core
in vec2 isf_FragNormCoord;
out vec4 o_fragColor;
uniform sampler2D u_orig;
uniform sampler2D u_bloom;
uniform float intensity;
uniform float exposure;
uniform vec3 tint;
uniform float highlightCap;
uniform int useAlpha;
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 orig = texture(u_orig, clamp(uv, 0.0, 1.0));
    vec3 bloom = texture(u_bloom, clamp(uv, 0.0, 1.0)).rgb;
    vec3 glow = bloom * intensity * exposure * tint;
    vec3 combined = orig.rgb + glow;
    float peak = max(combined.r, max(combined.g, combined.b));
    if (peak > 0.85) {
        float mapped = 0.85 + (peak - 0.85) / (1.0 + (peak - 0.85) * 1.6);
        mapped = min(highlightCap, mapped);
        combined *= (mapped / max(peak, 1e-5));
    }
    combined = min(vec3(highlightCap), clamp(combined, 0.0, 1.0));
    float out_a = orig.a;
    if (useAlpha > 0) {
        float g_peak = max(glow.r, max(glow.g, glow.b));
        out_a = clamp(max(orig.a, g_peak * 0.9), 0.0, 1.0);
    }
    o_fragColor = vec4(combined, out_a);
}
"""


def _run_deep_glow_multipass(ctx, frames, tw, th, comps, uniforms):
    """Render 5-level Mipmap Bloom (pmndrs/postprocessing style) cleanly on ModernGL."""
    quad = np.array([-1.0, -1.0, 1.0, -1.0, -1.0, 1.0, 1.0, 1.0], dtype='f4')
    vbo = ctx.buffer(quad.tobytes())
    p_pre = p_down = p_up = p_comp = None
    vaos = []
    textures = []
    fbos = []
    tex_in = tex_out = fbo_out = None
    rendered = []

    def _make_tex(w, h, channels=4, dtype='f2'):
        t = ctx.texture((w, h), channels, dtype=dtype)
        t.repeat_x = False
        t.repeat_y = False
        t.filter = (moderngl.LINEAR, moderngl.LINEAR)
        textures.append(t)
        return t

    try:
        p_pre = ctx.program(vertex_shader=_VERT_GLSL, fragment_shader=_DEEP_GLOW_PREFILTER_GLSL)
        p_down = ctx.program(vertex_shader=_VERT_GLSL, fragment_shader=_DEEP_GLOW_DOWN_GLSL)
        p_up = ctx.program(vertex_shader=_VERT_GLSL, fragment_shader=_DEEP_GLOW_UP_GLSL)
        p_comp = ctx.program(vertex_shader=_VERT_GLSL, fragment_shader=_DEEP_GLOW_COMP_GLSL)

        vao_pre = ctx.simple_vertex_array(p_pre, vbo, 'a_pos')
        vao_down = ctx.simple_vertex_array(p_down, vbo, 'a_pos')
        vao_up = ctx.simple_vertex_array(p_up, vbo, 'a_pos')
        vao_comp = ctx.simple_vertex_array(p_comp, vbo, 'a_pos')
        vaos.extend([vao_pre, vao_down, vao_up, vao_comp])

        tex_in = ctx.texture((tw, th), comps)
        tex_in.repeat_x = False
        tex_in.repeat_y = False
        tex_in.filter = (moderngl.LINEAR, moderngl.LINEAR)

        tex_out = ctx.texture((tw, th), comps)
        fbo_out = ctx.framebuffer(color_attachments=[tex_out])

        dims = [(max(4, tw >> lvl), max(4, th >> lvl)) for lvl in range(5)]
        # Verify f2 float attachment works on active GL driver, otherwise fall back to f4.
        hdr_dtype = 'f2'
        probe_t = ctx.texture(dims[0], 4, dtype='f2')
        try:
            probe_f = ctx.framebuffer(color_attachments=[probe_t])
            probe_f.release()
        except Exception:
            hdr_dtype = 'f4'
        finally:
            probe_t.release()

        down_tex = [_make_tex(w, h, 4, hdr_dtype) for (w, h) in dims]
        down_fbo = [ctx.framebuffer(color_attachments=[t]) for t in down_tex]
        fbos.extend(down_fbo)
        # Upsample chain targets (L3..L0) kept separate from down_tex so no feedback hazard.
        up_tex = [_make_tex(w, h, 4, hdr_dtype) for (w, h) in dims[:4]]
        up_fbo = [ctx.framebuffer(color_attachments=[t]) for t in up_tex]
        fbos.extend(up_fbo)

        threshold = float(uniforms.get('threshold', 0.58))
        soft_knee = max(0.01, float(uniforms.get('softKnee', 0.45)))
        intensity = float(uniforms.get('intensity', 0.85))
        radius = float(uniforms.get('radius', 1.0))
        exposure = float(uniforms.get('exposure', 1.0))
        tint_raw = uniforms.get('tint', [1.0, 0.96, 1.0])
        tint = (float(tint_raw[0]), float(tint_raw[1]), float(tint_raw[2]))
        highlight_cap = float(uniforms.get('highlightCap', 0.98))
        use_alpha = 1 if comps == 4 else 0

        p_pre['u_src'].value = 0
        p_pre['threshold'].value = threshold
        p_pre['softKnee'].value = soft_knee
        p_pre['useAlpha'].value = use_alpha

        p_down['u_src'].value = 0
        p_up['u_low'].value = 0
        p_up['u_curr'].value = 1
        p_up['radius'].value = radius

        p_comp['u_orig'].value = 0
        p_comp['u_bloom'].value = 1
        p_comp['intensity'].value = intensity
        p_comp['exposure'].value = exposure
        p_comp['tint'].value = tint
        p_comp['highlightCap'].value = highlight_cap
        p_comp['useAlpha'].value = use_alpha

        for fr in frames:
            tex_in.write(np.ascontiguousarray(fr[::-1]).tobytes())

            # 1. Prefilter bright pass -> down_fbo[0]
            down_fbo[0].use()
            ctx.viewport = (0, 0, dims[0][0], dims[0][1])
            tex_in.use(0)
            ctx.clear(0.0, 0.0, 0.0, 0.0)
            vao_pre.render(moderngl.TRIANGLE_STRIP)

            # 2. Downsample L0 -> L1 -> L2 -> L3 -> L4
            for lvl in range(1, 5):
                prev_w, prev_h = dims[lvl - 1]
                cur_w, cur_h = dims[lvl]
                down_fbo[lvl].use()
                ctx.viewport = (0, 0, cur_w, cur_h)
                p_down['texelSize'].value = (1.0 / prev_w, 1.0 / prev_h)
                down_tex[lvl - 1].use(0)
                ctx.clear(0.0, 0.0, 0.0, 0.0)
                vao_down.render(moderngl.TRIANGLE_STRIP)

            # 3. Upsample L4 -> up[3] -> up[2] -> up[1] -> up[0]
            low_t = down_tex[4]
            low_dim = dims[4]
            for idx, weight in ((3, 0.85), (2, 0.82), (1, 0.78), (0, 0.74)):
                cur_w, cur_h = dims[idx]
                up_fbo[idx].use()
                ctx.viewport = (0, 0, cur_w, cur_h)
                p_up['texelSize'].value = (1.0 / low_dim[0], 1.0 / low_dim[1])
                p_up['decayWeight'].value = weight
                low_t.use(0)
                down_tex[idx].use(1)
                ctx.clear(0.0, 0.0, 0.0, 0.0)
                vao_up.render(moderngl.TRIANGLE_STRIP)
                low_t = up_tex[idx]
                low_dim = (cur_w, cur_h)

            # 4. Composite orig + up[0] -> fbo_out
            fbo_out.use()
            ctx.viewport = (0, 0, tw, th)
            tex_in.use(0)
            up_tex[0].use(1)
            ctx.clear(0.0, 0.0, 0.0, 0.0)
            vao_comp.render(moderngl.TRIANGLE_STRIP)

            raw_out = fbo_out.read(components=comps)
            rendered.append(np.frombuffer(raw_out, dtype=np.uint8).reshape(th, tw, comps)[::-1].copy())
        return rendered
    finally:
        for obj in [*vaos, *fbos, *textures, fbo_out, tex_out, tex_in, vbo, p_pre, p_down, p_up, p_comp]:
            if obj is not None:
                try:
                    obj.release()
                except Exception:
                    pass


def _run_datamosh(frames, fps, uniforms):
    """Stateful datamosh: accumulate a frame and push it along block-quantized Farneback flow (no residual).

    Before `start` the clip plays clean (that frame acts as the last I-frame). After it, every frame
    re-predicts from the accumulator, so old pixels bloom along the new motion; `refresh` leaks the true
    frame back in so the smear eventually heals, and static blocks heal faster than moving ones.
    """
    amount = float(np.clip(uniforms.get('amount', 0.85), 0.0, 1.0))
    bs = int(np.clip(round(float(uniforms.get('blockSize', 16.0))), 4, 64))
    start = float(uniforms.get('start', 0.0))
    drift = float(np.clip(uniforms.get('drift', 1.4), 0.2, 4.0))
    refresh = float(np.clip(uniforms.get('refresh', 0.03), 0.0, 0.5))
    chroma = float(np.clip(uniforms.get('chroma', 2.0), 0.0, 12.0))
    h, w = frames[0].shape[:2]
    gx, gy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    bw, bh = max(1, w // bs), max(1, h // bs)
    acc = frames[0][..., :3].astype(np.float32)
    prev_gray = cv2.cvtColor(np.ascontiguousarray(frames[0][..., :3]), cv2.COLOR_RGB2GRAY)
    out = [frames[0].copy()]
    for idx in range(1, len(frames)):
        cur = frames[idx]
        cur_rgb = cur[..., :3].astype(np.float32)
        gray = cv2.cvtColor(np.ascontiguousarray(cur[..., :3]), cv2.COLOR_RGB2GRAY)
        small = (max(16, w // 2), max(16, h // 2))
        flow = cv2.calcOpticalFlowFarneback(cv2.resize(prev_gray, small), cv2.resize(gray, small),
                                            None, 0.5, 3, 21, 3, 5, 1.2, 0) * 2.0
        # macroblock motion vectors, like a P-frame
        blocks = cv2.resize(flow, (bw, bh), interpolation=cv2.INTER_AREA)
        flow = cv2.resize(blocks, (w, h), interpolation=cv2.INTER_NEAREST)
        mag = np.linalg.norm(cv2.resize(blocks, (w, h), interpolation=cv2.INTER_NEAREST), axis=-1)
        prev_gray = gray
        if idx / fps < start:
            acc = cur_rgb
            out.append(cur.copy())
            continue
        pred = cv2.remap(acc, gx - flow[..., 0] * drift, gy - flow[..., 1] * drift,
                         interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        # static blocks heal quickly; moving blocks keep the smear and only leak `refresh` of the truth
        heal = np.where(mag < 0.4, 0.35, refresh)[..., None].astype(np.float32)
        acc = pred * (1.0 - heal) + cur_rgb * heal
        mosh = acc.copy()
        if chroma > 0:
            shift = np.float32(chroma)
            mosh[..., 0] = cv2.remap(acc[..., 0], gx + shift, gy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
            mosh[..., 2] = cv2.remap(acc[..., 2], gx - shift, gy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        rgb = np.clip(cur_rgb * (1.0 - amount) + mosh * amount, 0, 255).astype(np.uint8)
        frame = cur.copy()
        frame[..., :3] = rgb
        out.append(frame)
    return out


def _ease(t, kind):
    t = max(0.0, min(1.0, float(t)))
    if kind == 'linear':
        return t
    if kind == 'ease_in_out':
        return t * t * (3.0 - 2.0 * t)
    if kind == 'expo_in_out':
        if t <= 0.0:
            return 0.0
        if t >= 1.0:
            return 1.0
        if t < 0.5:
            return 0.5 * math.pow(2.0, 20.0 * t - 10.0)
        return 1.0 - 0.5 * math.pow(2.0, -20.0 * t + 10.0)
    raise ValueError(f'Unknown easing curve: {kind}')


def _read_media_frames(path, target_w=0, target_h=0, max_frames=900, default_fps=30.0, still_frames=1, want_alpha=False):
    src = Path(path).resolve()
    if not src.is_file():
        raise ValueError(f'Media file not found: {path}')
    channels = 4 if want_alpha else 3
    if src.suffix.lower() in _IMAGE_EXTS:
        with Image.open(src) as img:
            arr = np.asarray(img.convert('RGBA' if want_alpha else 'RGB'), dtype=np.uint8)
        h, w = arr.shape[:2]
        tw = target_w or max(2, w // 2 * 2)
        th = target_h or max(2, h // 2 * 2)
        if (w, h) != (tw, th):
            arr = cv2.resize(arr, (tw, th), interpolation=cv2.INTER_AREA)
        frames = [arr] * max(1, int(still_frames))
        return np.stack(frames, axis=0), float(default_fps), tw, th, False, False

    info = core.probe(src)
    has_audio = bool(info.get('has_audio'))
    if want_alpha and info.get('has_alpha'):
        sw = int(info.get('width') or 0)
        sh = int(info.get('height') or 0)
        if sw <= 0 or sh <= 0:
            raise ValueError(f'Failed to probe video dimensions: {path}')
        tw = target_w or max(2, sw // 2 * 2)
        th = target_h or max(2, sh // 2 * 2)
        fps = float(info.get('fps') or default_fps) or default_fps
        cmd = [
            core.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin',
            '-i', str(src), '-frames:v', str(int(max_frames)),
        ]
        if (sw, sh) != (tw, th):
            cmd.extend(['-vf', f'scale={tw}:{th}:flags=area'])
        cmd.extend(['-f', 'rawvideo', '-pix_fmt', 'rgba', '-'])
        proc = subprocess.run(cmd, capture_output=True, timeout=600, creationflags=_NO_WIN)
        if proc.returncode != 0:
            raise RuntimeError(f'FFmpeg RGBA decode failed: {proc.stderr.decode("utf-8", "replace")[-1200:]}')
        frame_bytes = tw * th * 4
        n_frames = len(proc.stdout) // frame_bytes
        if n_frames <= 0:
            raise ValueError(f'Decoded 0 RGBA video frames from {path}')
        arr = np.frombuffer(proc.stdout[:n_frames * frame_bytes], dtype=np.uint8).reshape(n_frames, th, tw, 4).copy()
        return arr, round(fps, 4), tw, th, True, has_audio

    cap = cv2.VideoCapture(str(src))
    if not cap.isOpened():
        raise ValueError(f'Failed to open video: {path}')
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or default_fps) or default_fps
        raw = []
        while len(raw) < max_frames:
            ok, bgr = cap.read()
            if not ok:
                break
            raw.append(bgr)
    finally:
        cap.release()
    if not raw:
        raise ValueError(f'Decoded 0 video frames from {path}')

    sh, sw = raw[0].shape[:2]
    tw = target_w or max(2, sw // 2 * 2)
    th = target_h or max(2, sh // 2 * 2)
    out = []
    for bgr in raw:
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        if rgb.shape[1] != tw or rgb.shape[0] != th:
            rgb = cv2.resize(rgb, (tw, th), interpolation=cv2.INTER_AREA)
        if channels == 4:
            alpha = np.full((th, tw, 1), 255, dtype=np.uint8)
            rgb = np.concatenate([rgb, alpha], axis=-1)
        out.append(rgb)
    return np.stack(out, axis=0), round(fps, 4), tw, th, True, has_audio


def _dilate_field(val_arr, fg_mask, sigmas=(1.5, 5.0, 15.0, 42.0)):
    """Fill transparent/background pixels by progressive normalized Gaussian diffusion from foreground."""
    fg_f = fg_mask.astype(np.float32)
    cur = val_arr.astype(np.float32).copy()
    if float(fg_f.max()) <= 1e-6 or float(fg_f.min()) >= 1.0 - 1e-6:
        return cur
    unfilled = fg_f < 0.5
    is_color = cur.ndim == 3
    src_vals = cur * (fg_f[..., None] if is_color else fg_f)
    for sig in sigmas:
        if not unfilled.any():
            break
        w_blur = cv2.GaussianBlur(fg_f, (0, 0), sigmaX=sig, sigmaY=sig)
        v_blur = cv2.GaussianBlur(src_vals, (0, 0), sigmaX=sig, sigmaY=sig)
        valid = unfilled & (w_blur > 1e-4)
        if valid.any():
            denom = w_blur[valid][..., None] if is_color else w_blur[valid]
            cur[valid] = v_blur[valid] / denom
            unfilled[valid] = False
    if unfilled.any():
        cur[unfilled] = float(np.mean(cur[~unfilled])) if (~unfilled).any() else 0.0
    return cur


def _edge_extend_rgba(frames_rgba, static_single=False):
    """Extend foreground RGB colors smoothly into transparent border pixels to prevent dark fringe halos."""
    limit = 1 if static_single else len(frames_rgba)
    out = frames_rgba.copy()
    for i in range(limit):
        f = frames_rgba[i]
        fg = f[..., 3] > 20
        if fg.any() and not fg.all():
            ext = np.clip(_dilate_field(f[..., :3], fg, sigmas=(1.4, 4.0, 10.0)), 0.0, 255.0).round().astype(np.uint8)
            # Keep original sharp interior RGB intact; replace only transparent exterior RGB.
            inv = ~fg
            out[i, inv, :3] = ext[inv]
    if static_single and len(out) > 1:
        out[1:] = out[0]
    return out


def _parse_params_json(raw):
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f'Invalid --params JSON: {exc}') from exc
    if not isinstance(parsed, dict):
        raise ValueError('--params must decode to a JSON object')
    return parsed


def _parse_gl_transition(glsl_text, defaults=None):
    lines = []
    for line in glsl_text.splitlines():
        st = line.strip()
        if st.startswith('#version') or st.startswith('precision '):
            continue
        lines.append(line)
    body = '\n'.join(lines)
    if 'transition(' not in body:
        raise ValueError('Custom GL-Transition .glsl must define vec4 transition(vec2 uv)')
    declared = set(re.findall(r'\buniform\s+\w+\s+(\w+)', body))
    merged = dict(defaults or {})
    extra_lines = []
    for name, val in merged.items():
        if name in declared or name in ('progress', 'ratio', 'u_from', 'u_to'):
            continue
        if isinstance(val, (tuple, list)):
            gtype = f'vec{len(val)}'
        elif isinstance(val, bool):
            gtype = 'bool'
        elif isinstance(val, int):
            gtype = 'int'
        else:
            gtype = 'float'
        extra_lines.append(f'uniform {gtype} {name};')
    src = _GL_TRANSITION_HEADER.format(extra_uniforms='\n'.join(extra_lines), body=body)
    return src, merged


def _parse_isf_shader(isf_text):
    m = re.match(r'\s*/\*\s*(\{.*?\})\s*\*/', isf_text, flags=re.S)
    meta = {}
    body = isf_text
    if m:
        try:
            meta = json.loads(m.group(1))
        except json.JSONDecodeError as exc:
            raise ValueError(f'Invalid ISF JSON header: {exc}') from exc
        body = isf_text[m.end():]
    lines = []
    for line in body.splitlines():
        st = line.strip()
        if st.startswith('#version') or st.startswith('precision '):
            continue
        lines.append(line)
    clean_body = '\n'.join(lines)
    declared = set(re.findall(r'\buniform\s+\w+\s+(\w+)', clean_body))

    defaults = {}
    extra_lines = []
    type_map = {
        'float': 'float',
        'bool': 'bool',
        'long': 'int',
        'int': 'int',
        'point2D': 'vec2',
        'vec2': 'vec2',
        'vec3': 'vec3',
        'color': 'vec4',
        'vec4': 'vec4',
    }
    for inp in meta.get('INPUTS') or []:
        name = inp.get('NAME')
        kind = inp.get('TYPE', 'float')
        if not name or kind in ('image', 'audio', 'audioFFT'):
            continue
        glsl_t = type_map.get(kind, 'float')
        if name not in declared:
            extra_lines.append(f'uniform {glsl_t} {name};')
        if 'DEFAULT' in inp:
            defaults[name] = inp['DEFAULT']
    src = _ISF_HEADER.format(extra_uniforms='\n'.join(extra_lines), body=clean_body)
    return src, defaults, meta


def _apply_uniforms(prog, values):
    for key, raw in values.items():
        if key not in prog:
            continue
        val = raw
        if isinstance(val, list):
            val = tuple(float(x) for x in val)
        elif isinstance(val, tuple):
            val = tuple(float(x) for x in val)
        prog[key].value = val


def _encode_frames(frames, fps, out_path, *, alpha=False, audio_src=None):
    _, h, w, _ = frames.shape
    ffmpeg = core.tool('ffmpeg')
    pix_in = 'rgba' if alpha else 'rgb24'
    cmd = [
        ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
        '-f', 'rawvideo', '-pix_fmt', pix_in, '-s', f'{w}x{h}', '-r', f'{fps:.6f}', '-i', '-',
    ]
    if audio_src is not None:
        cmd.extend(['-protocol_whitelist', 'file,pipe', '-i', str(audio_src), '-map', '0:v:0', '-map', '1:a:0'])
    else:
        cmd.extend(['-map', '0:v:0'])

    if alpha:
        cmd.extend([
            '-c:v', 'prores_ks', '-profile:v', '4444', '-pix_fmt', 'yuva444p12le',
        ])
    else:
        cmd.extend([
            '-c:v', 'libx264', '-preset', 'medium', '-crf', '14', '-pix_fmt', 'yuv420p',
            '-movflags', '+faststart',
        ])
    if audio_src is not None:
        cmd.extend(['-c:a', 'pcm_s16le' if alpha else 'aac', '-shortest'])
    cmd.extend(['-map_metadata', '-1', str(out_path)])
    proc = subprocess.run(
        cmd, input=np.ascontiguousarray(frames).tobytes(), capture_output=True, timeout=900, creationflags=_NO_WIN,
    )
    if proc.returncode != 0:
        raise RuntimeError(f'FFmpeg shader encode failed: {proc.stderr.decode("utf-8", "replace")[-1500:]}')
    core.run([ffmpeg, '-hide_banner', '-v', 'error', '-xerror', '-nostdin', '-i', str(out_path), '-f', 'null', '-'], timeout=300)


def _create_gl_context():
    if sys.platform.startswith('linux') and not os.environ.get('DISPLAY'):
        try:
            return moderngl.create_standalone_context(backend='egl')
        except Exception:
            pass
    return moderngl.create_standalone_context()


def run_transition(args):
    src_a = Path(args.from_media).resolve()
    src_b = Path(args.to_media).resolve()
    if not src_a.is_file():
        raise ValueError(f'--from media not found: {args.from_media}')
    if not src_b.is_file():
        raise ValueError(f'--to media not found: {args.to_media}')

    duration = core.number(args.duration, 'duration', 0.1, 10.0)
    fps = core.number(args.fps, 'fps', 1.0, 120.0)
    req_w = int(args.width)
    req_h = int(args.height)
    if req_w < 0 or req_h < 0 or (req_w and not 64 <= req_w <= 4096) or (req_h and not 64 <= req_h <= 4096):
        raise ValueError('--width and --height must be 0 (auto) or in [64, 4096]')
    if req_w:
        req_w = req_w // 2 * 2
    if req_h:
        req_h = req_h // 2 * 2

    out_cand = Path(args.out).resolve()
    if out_cand.exists() or out_cand.is_symlink():
        raise ValueError(f'Output directory already exists; choose a new directory: {args.out}')

    total_frames = max(2, int(round(duration * fps)))
    frames_a, _, tw, th, _, _ = _read_media_frames(src_a, target_w=req_w, target_h=req_h, still_frames=total_frames)
    frames_b, _, _, _, _, _ = _read_media_frames(src_b, target_w=tw, target_h=th, still_frames=total_frames)

    if len(frames_a) >= total_frames:
        seq_a = frames_a[-total_frames:]
    else:
        pad = np.repeat(frames_a[-1:], total_frames - len(frames_a), axis=0)
        seq_a = np.concatenate([frames_a, pad], axis=0)
    if len(frames_b) >= total_frames:
        seq_b = frames_b[:total_frames]
    else:
        pad = np.repeat(frames_b[-1:], total_frames - len(frames_b), axis=0)
        seq_b = np.concatenate([frames_b, pad], axis=0)

    user_params = _parse_params_json(args.params)
    if args.shader:
        sp = Path(args.shader).resolve()
        if not sp.is_file():
            raise ValueError(f'Custom GL-Transition shader not found: {args.shader}')
        glsl_src, defaults = _parse_gl_transition(sp.read_text(encoding='utf-8-sig'))
        preset_name = f'custom:{sp.name}'
    else:
        spec = TRANSITION_PRESETS[args.preset]
        glsl_src, defaults = _parse_gl_transition(spec['glsl'], spec['defaults'])
        preset_name = args.preset
    uniforms = {**defaults, **user_params}

    rendered = []
    renderer_name = None
    gl_ver = None
    ctx = _create_gl_context()
    prog = vbo = vao = fbo = tex_a = tex_b = tex_out = None
    try:
        renderer_name = ctx.info.get('GL_RENDERER')
        gl_ver = ctx.info.get('GL_VERSION')
        prog = ctx.program(vertex_shader=_VERT_GLSL, fragment_shader=glsl_src)
        quad = np.array([-1.0, -1.0, 1.0, -1.0, -1.0, 1.0, 1.0, 1.0], dtype='f4')
        vbo = ctx.buffer(quad.tobytes())
        vao = ctx.simple_vertex_array(prog, vbo, 'a_pos')
        tex_a = ctx.texture((tw, th), 3)
        tex_b = ctx.texture((tw, th), 3)
        tex_out = ctx.texture((tw, th), 3)
        for tex in (tex_a, tex_b):
            tex.repeat_x = False
            tex.repeat_y = False
            tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
        fbo = ctx.framebuffer(color_attachments=[tex_out])
        fbo.use()

        if 'u_from' in prog:
            prog['u_from'].value = 0
        if 'u_to' in prog:
            prog['u_to'].value = 1
        if 'ratio' in prog:
            prog['ratio'].value = float(tw) / float(th)
        _apply_uniforms(prog, uniforms)

        for idx in range(total_frames):
            # Flip Y vertically before upload and after readback so UV y=1 stays top row
            tex_a.write(np.ascontiguousarray(seq_a[idx][::-1]).tobytes())
            tex_b.write(np.ascontiguousarray(seq_b[idx][::-1]).tobytes())
            tex_a.use(0)
            tex_b.use(1)
            raw_t = idx / float(total_frames - 1) if total_frames > 1 else 0.5
            if 'progress' in prog:
                prog['progress'].value = _ease(raw_t, args.easing)
            ctx.clear(0.0, 0.0, 0.0, 1.0)
            vao.render(moderngl.TRIANGLE_STRIP)
            out_rgb = np.frombuffer(fbo.read(components=3), dtype=np.uint8).reshape(th, tw, 3)[::-1].copy()
            rendered.append(out_rgb)
    finally:
        for obj in (vao, vbo, fbo, tex_a, tex_b, tex_out, prog, ctx):
            if obj is not None:
                try:
                    obj.release()
                except Exception:
                    pass

    out_frames = np.stack(rendered, axis=0)
    out_dir = core.new_directory(out_cand)
    out_mp4 = out_dir / 'transition.mp4'
    preview_png = out_dir / 'preview_mid.png'
    mid_idx = len(out_frames) // 2
    Image.fromarray(out_frames[mid_idx], mode='RGB').save(preview_png)
    _encode_frames(out_frames, fps, out_mp4, alpha=False, audio_src=None)

    report = {
        'status': 'passed',
        'operation': 'shader-fx',
        'mode': 'transition',
        'preset': preset_name,
        'easing': args.easing,
        'renderer': renderer_name,
        'opengl_version': gl_ver,
        'width': tw,
        'height': th,
        'fps': round(fps, 4),
        'frames': int(len(out_frames)),
        'duration': round(len(out_frames) / fps, 4),
        'from_sha256': file_hash.sha256(src_a),
        'to_sha256': file_hash.sha256(src_b),
        'output': str(out_mp4),
        'preview_png': str(preview_png),
        'strict_decode': 'passed',
    }
    core.write_json(out_dir / 'shader-fx-report.json', report)
    return report


def run_effect(args):
    src = Path(args.input).resolve()
    if not src.is_file():
        raise ValueError(f'--input media not found: {args.input}')

    duration = core.number(args.duration, 'duration', 0.1, 30.0)
    fps = core.number(args.fps, 'fps', 1.0, 120.0)
    max_frames = int(args.max_frames)
    if not 1 <= max_frames <= 3600:
        raise ValueError(f'--max-frames must be in [1, 3600], got {max_frames}')

    out_cand = Path(args.out).resolve()
    if out_cand.exists() or out_cand.is_symlink():
        raise ValueError(f'Output directory already exists; choose a new directory: {args.out}')

    want_alpha = bool(args.alpha)
    still_count = max(1, int(round(duration * fps)))
    frames, src_fps, tw, th, is_video, has_audio = _read_media_frames(
        src, max_frames=max_frames, default_fps=fps, still_frames=still_count, want_alpha=want_alpha,
    )
    use_fps = src_fps if is_video else fps
    comps = 4 if want_alpha else 3

    user_params = _parse_params_json(args.params)
    if args.shader:
        sp = Path(args.shader).resolve()
        if not sp.is_file():
            raise ValueError(f'Custom ISF .fs shader not found: {args.shader}')
        glsl_src, defaults, isf_meta = _parse_isf_shader(sp.read_text(encoding='utf-8-sig'))
        preset_name = f'custom:{sp.name}'
    else:
        glsl_src, defaults, isf_meta = _parse_isf_shader(ISF_PRESETS[args.preset])
        preset_name = args.preset

    uniforms = {**defaults, **user_params}

    bg_frames = None
    if getattr(args, 'bg', None):
        bg_path = Path(args.bg).resolve()
        if not bg_path.is_file():
            raise ValueError(f'--bg media not found: {args.bg}')
        bg_frames, _, _, _, _, _ = _read_media_frames(
            bg_path, target_w=tw, target_h=th, max_frames=max(len(frames), 1),
            default_fps=use_fps, still_frames=len(frames), want_alpha=False,
        )

    if want_alpha and preset_name == 'layer_motion_blur':
        frames = _edge_extend_rgba(frames, static_single=not is_video)

    rendered = []
    renderer_name = None
    gl_ver = None
    ctx = _create_gl_context()
    prog = vbo = vao = fbo = tex_in = tex_prev = tex_next = tex_bg = tex_out = None
    try:
        renderer_name = ctx.info.get('GL_RENDERER')
        gl_ver = ctx.info.get('GL_VERSION')
        if preset_name == 'deep_glow' and not args.shader:
            rendered = _run_deep_glow_multipass(ctx, frames, tw, th, comps, uniforms)
        elif preset_name == 'datamosh' and not args.shader:
            rendered = _run_datamosh(frames, float(use_fps), uniforms)
        else:
            prog = ctx.program(vertex_shader=_VERT_GLSL, fragment_shader=glsl_src)
            quad = np.array([-1.0, -1.0, 1.0, -1.0, -1.0, 1.0, 1.0, 1.0], dtype='f4')
            vbo = ctx.buffer(quad.tobytes())
            vao = ctx.simple_vertex_array(prog, vbo, 'a_pos')
            tex_in = ctx.texture((tw, th), comps)
            tex_out = ctx.texture((tw, th), comps)
            for t_obj in (tex_in,):
                t_obj.repeat_x = False
                t_obj.repeat_y = False
                t_obj.filter = (moderngl.LINEAR, moderngl.LINEAR)
            uses_prev = 'prevImage' in prog
            uses_next = 'nextImage' in prog
            uses_bg = bg_frames is not None and 'bgImage' in prog
            if uses_prev:
                tex_prev = ctx.texture((tw, th), comps)
                tex_prev.repeat_x = False
                tex_prev.repeat_y = False
                tex_prev.filter = (moderngl.LINEAR, moderngl.LINEAR)
            if uses_next:
                tex_next = ctx.texture((tw, th), comps)
                tex_next.repeat_x = False
                tex_next.repeat_y = False
                tex_next.filter = (moderngl.LINEAR, moderngl.LINEAR)
            if uses_bg:
                tex_bg = ctx.texture((tw, th), 3)
                tex_bg.repeat_x = False
                tex_bg.repeat_y = False
                tex_bg.filter = (moderngl.LINEAR, moderngl.LINEAR)
            fbo = ctx.framebuffer(color_attachments=[tex_out])
            fbo.use()

            if 'inputImage' in prog:
                prog['inputImage'].value = 0
            if uses_prev:
                prog['prevImage'].value = 1
            if uses_next:
                prog['nextImage'].value = 2
            if uses_bg:
                prog['bgImage'].value = 3
            if 'hasBgImage' in prog:
                prog['hasBgImage'].value = 1 if uses_bg else 0
            if 'DURATION' in prog:
                prog['DURATION'].value = float(len(frames)) / float(use_fps)
            if 'RENDERSIZE' in prog:
                prog['RENDERSIZE'].value = (float(tw), float(th))
            if 'PASSINDEX' in prog:
                prog['PASSINDEX'].value = 0
            _apply_uniforms(prog, uniforms)

            for idx in range(len(frames)):
                if is_video or idx == 0:
                    tex_in.write(np.ascontiguousarray(frames[idx][::-1]).tobytes())
                tex_in.use(0)
                if uses_prev:
                    prev_src = frames[idx - 1] if idx > 0 else frames[0]
                    tex_prev.write(np.ascontiguousarray(prev_src[::-1]).tobytes())
                    tex_prev.use(1)
                if uses_next:
                    next_src = frames[idx + 1] if idx + 1 < len(frames) else frames[-1]
                    tex_next.write(np.ascontiguousarray(next_src[::-1]).tobytes())
                    tex_next.use(2)
                if uses_bg:
                    bg_src = bg_frames[idx % len(bg_frames)]
                    tex_bg.write(np.ascontiguousarray(bg_src[::-1]).tobytes())
                    tex_bg.use(3)
                if 'TIME' in prog:
                    prog['TIME'].value = float(idx) / float(use_fps)
                if 'FRAMEINDEX' in prog:
                    prog['FRAMEINDEX'].value = int(idx)
                ctx.clear(0.0, 0.0, 0.0, 0.0)
                vao.render(moderngl.TRIANGLE_STRIP)
                raw_out = fbo.read(components=comps)
                out_img = np.frombuffer(raw_out, dtype=np.uint8).reshape(th, tw, comps)[::-1].copy()
                rendered.append(out_img)
    finally:
        for obj in (vao, vbo, fbo, tex_in, tex_prev, tex_next, tex_bg, tex_out, prog, ctx):
            if obj is not None:
                try:
                    obj.release()
                except Exception:
                    pass

    out_frames = np.stack(rendered, axis=0)
    out_dir = core.new_directory(out_cand)
    out_media = out_dir / ('effect.mov' if want_alpha else 'effect.mp4')
    preview_png = out_dir / 'preview_mid.png'
    mid_idx = len(out_frames) // 2
    Image.fromarray(out_frames[mid_idx], mode='RGBA' if want_alpha else 'RGB').save(preview_png)
    _encode_frames(
        out_frames, use_fps, out_media, alpha=want_alpha, audio_src=src if (is_video and has_audio) else None,
    )

    pix_fmt = None
    if want_alpha:
        pr = core.probe(out_media)
        pix_fmt = pr.get('pix_fmt')
    else:
        pix_fmt = 'yuv420p'

    report = {
        'status': 'passed',
        'operation': 'shader-fx',
        'mode': 'effect',
        'preset': preset_name,
        'isf_description': isf_meta.get('DESCRIPTION'),
        'renderer': renderer_name,
        'opengl_version': gl_ver,
        'width': tw,
        'height': th,
        'fps': round(use_fps, 4),
        'frames': int(len(out_frames)),
        'alpha': want_alpha,
        'pix_fmt': pix_fmt,
        'has_bg': bg_frames is not None,
        'input_sha256': file_hash.sha256(src),
        'output': str(out_media),
        'preview_png': str(preview_png),
        'strict_decode': 'passed',
    }
    core.write_json(out_dir / 'shader-fx-report.json', report)
    return report


CHAIN_PRESETS = {
    'warm_cinematic': [
        {
            'preset': 'duotone_grade',
            'params': {
                'shadowColor': [0.06, 0.04, 0.04],
                'midColor': [0.62, 0.42, 0.28],
                'highlightColor': [1.0, 0.94, 0.84],
                'gamma': 1.05,
                'highlightCap': 0.98,
                'mixAmount': 0.35,
                'grain': 0.03,
            },
        },
        {
            'preset': 'light_sweep',
            'params': {
                'direction': 115.0,
                'width': 0.10,
                'intensity': 1.1,
                'color': [1.0, 0.92, 0.75],
                'start': 0.1,
                'duration': 0.9,
                'travel': 1.4,
            },
        },
        {
            'preset': 'lens_flare',
            'params': {
                'source': [0.82, 0.80],
                'brightness': 0.75,
                'coreSize': 0.06,
                'streakLength': 0.45,
                'ringCount': 3.0,
                'color': [1.0, 0.85, 0.55],
                'ringColor': [1.0, 0.72, 0.38],
            },
        },
    ],
    'neon_night': [
        {
            'preset': 'duotone_grade',
            'params': {
                'shadowColor': [0.04, 0.05, 0.16],
                'midColor': [0.16, 0.36, 0.62],
                'highlightColor': [0.72, 0.96, 1.0],
                'gamma': 1.2,
                'highlightCap': 0.98,
                'mixAmount': 0.45,
                'grain': 0.025,
            },
        },
        {
            'preset': 'light_sweep',
            'params': {
                'direction': 70.0,
                'width': 0.08,
                'intensity': 1.6,
                'color': [0.68, 0.95, 1.0],
                'start': 0.1,
                'duration': 0.7,
                'travel': 1.5,
            },
        },
        {
            'preset': 'lens_flare',
            'params': {
                'source': [0.78, 0.78],
                'brightness': 0.82,
                'coreSize': 0.055,
                'streakLength': 0.55,
                'ringCount': 5.0,
                'color': [0.55, 0.92, 1.0],
                'ringColor': [0.72, 0.45, 1.0],
            },
        },
    ],
    'action_impact': [
        {
            'preset': 'duotone_grade',
            'params': {
                'shadowColor': [0.04, 0.04, 0.05],
                'midColor': [0.46, 0.46, 0.48],
                'highlightColor': [0.98, 0.96, 0.92],
                'gamma': 0.85,
                'highlightCap': 0.97,
                'mixAmount': 0.30,
                'grain': 0.035,
            },
        },
        {
            'preset': 'light_sweep',
            'params': {
                'direction': 95.0,
                'width': 0.14,
                'intensity': 2.0,
                'color': [1.0, 0.96, 0.88],
                'start': 0.05,
                'duration': 0.4,
                'travel': 1.6,
            },
        },
        {
            'preset': 'lens_flare',
            'params': {
                'source': [0.76, 0.76],
                'brightness': 0.88,
                'coreSize': 0.065,
                'streakLength': 0.65,
                'ringCount': 4.0,
                'color': [1.0, 0.92, 0.80],
                'ringColor': [1.0, 0.58, 0.25],
            },
        },
    ],
    'japanese_eterna_air': [
        {
            'preset': 'film_print_grade',
            'params': {
                'toe_lift': 0.042,
                'contrast': 0.94,
                'saturation': 0.86,
                'hi_desat': 0.30,
                'shadow_tint': [0.015, 0.052, 0.078, 1.0],
                'mid_tint': [0.495, 0.502, 0.508, 1.0],
                'hi_tint': [1.0, 0.985, 0.96, 1.0],
                'grain': 0.018,
            },
        },
        {
            'preset': 'white_mist',
            'params': {
                'strength': 0.36,
                'radius': 15.0,
                'veil_lift': 0.055,
                'warmth': 0.04,
            },
        },
        {
            'preset': 'halation_bloom',
            'params': {
                'intensity': 0.14,
                'threshold': 0.78,
                'radius': 10.0,
            },
        },
    ],
    'vintage_minidv_memory': [
        {
            'preset': 'minidv_ccd',
            'params': {
                'bloom': 0.30,
                'chroma_soft': 0.48,
                'aberration': 0.0024,
                'grain': 0.032,
            },
        },
        {
            'preset': 'film_print_grade',
            'params': {
                'toe_lift': 0.048,
                'contrast': 0.92,
                'saturation': 0.90,
                'hi_desat': 0.24,
                'shadow_tint': [0.025, 0.048, 0.064, 1.0],
                'mid_tint': [0.515, 0.508, 0.488, 1.0],
                'hi_tint': [1.0, 0.965, 0.915, 1.0],
                'grain': 0.012,
            },
        },
    ],
    'kodak_2383_cinema': [
        {
            'preset': 'film_print_grade',
            'params': {
                'toe_lift': 0.012,
                'contrast': 1.14,
                'saturation': 0.98,
                'hi_desat': 0.22,
                'shadow_tint': [0.010, 0.038, 0.058, 1.0],
                'mid_tint': [0.508, 0.500, 0.490, 1.0],
                'hi_tint': [1.0, 0.945, 0.855, 1.0],
                'grain': 0.022,
            },
        },
        {
            'preset': 'black_pro_mist',
            'params': {
                'strength': 0.28,
                'threshold': 0.64,
                'radius': 12.0,
            },
        },
        {
            'preset': 'halation_bloom',
            'params': {
                'intensity': 0.26,
                'threshold': 0.72,
                'radius': 12.0,
            },
        },
    ],
    'hk_neon_melancholy': [
        {
            'preset': 'film_print_grade',
            'params': {
                'toe_lift': 0.016,
                'contrast': 1.12,
                'saturation': 0.94,
                'hi_desat': 0.16,
                'shadow_tint': [0.008, 0.068, 0.052, 1.0],
                'mid_tint': [0.515, 0.492, 0.470, 1.0],
                'hi_tint': [1.0, 0.915, 0.785, 1.0],
                'grain': 0.028,
            },
        },
        {
            'preset': 'black_pro_mist',
            'params': {
                'strength': 0.32,
                'threshold': 0.58,
                'radius': 14.0,
            },
        },
        {
            'preset': 'halation_bloom',
            'params': {
                'intensity': 0.40,
                'threshold': 0.66,
                'radius': 14.0,
            },
        },
    ],
    'oriental_ink_cinema': [
        {
            'preset': 'film_print_grade',
            'params': {
                'toe_lift': 0.010,
                'contrast': 1.12,
                'saturation': 0.68,
                'hi_desat': 0.36,
                'shadow_tint': [0.012, 0.022, 0.032, 1.0],
                'mid_tint': [0.496, 0.498, 0.502, 1.0],
                'hi_tint': [0.975, 0.968, 0.955, 1.0],
                'grain': 0.012,
            },
        },
        {
            'preset': 'black_pro_mist',
            'params': {
                'strength': 0.18,
                'threshold': 0.68,
                'radius': 10.0,
            },
        },
    ],
    'wushan_hitstop_impact': [
        {
            'preset': 'impact_flash_invert',
            'params': {
                'at': 0.125,
                'fps': 24.0,
                'black_frames': 1.0,
                'white_frames': 1.0,
                'invert_frames': 1.0,
                'sawtooth_strength': 0.78,
                'chroma_split': 0.012,
            },
        },
        {
            'preset': 'impact_shake',
            'params': {
                'amplitude': 32.0,
                'frequency': 30.0,
                'decay': 0.28,
                'start': 0.16,
                'rotation': 1.8,
                'blur': 0.75,
            },
        },
    ],
    'knk_motivated_noir': [
        {
            'preset': 'film_print_grade',
            'params': {
                'toe_lift': 0.004,
                'contrast': 1.24,
                'saturation': 0.84,
                'hi_desat': 0.26,
                'shadow_tint': [0.008, 0.026, 0.044, 1.0],
                'mid_tint': [0.492, 0.498, 0.506, 1.0],
                'hi_tint': [0.995, 0.960, 0.910, 1.0],
                'grain': 0.014,
            },
        },
        {
            'preset': 'black_pro_mist',
            'params': {
                'strength': 0.22,
                'threshold': 0.68,
                'radius': 10.0,
            },
        },
        {
            'preset': 'halation_bloom',
            'params': {
                'intensity': 0.20,
                'threshold': 0.76,
                'radius': 9.0,
                'tint_red': 0.85,
            },
        },
    ],
    'editorial_portra_film': [
        {
            'preset': 'film_print_grade',
            'params': {
                'toe_lift': 0.018,
                'contrast': 1.06,
                'saturation': 0.96,
                'hi_desat': 0.20,
                'shadow_tint': [0.014, 0.016, 0.018, 1.0],
                'mid_tint': [0.506, 0.502, 0.494, 1.0],
                'hi_tint': [1.0, 0.972, 0.925, 1.0],
                'grain': 0.016,
            },
        },
        {
            'preset': 'black_pro_mist',
            'params': {
                'strength': 0.16,
                'threshold': 0.72,
                'radius': 10.0,
            },
        },
        {
            'preset': 'halation_bloom',
            'params': {
                'intensity': 0.12,
                'threshold': 0.80,
                'radius': 8.0,
            },
        },
    ],
    'luxury_obsidian_sheen': [
        {
            'preset': 'film_print_grade',
            'params': {
                'toe_lift': 0.006,
                'contrast': 1.12,
                'saturation': 0.92,
                'hi_desat': 0.22,
                'shadow_tint': [0.006, 0.008, 0.012, 1.0],
                'mid_tint': [0.498, 0.498, 0.500, 1.0],
                'hi_tint': [0.992, 0.985, 0.970, 1.0],
                'grain': 0.010,
            },
        },
        {
            'preset': 'black_pro_mist',
            'params': {
                'strength': 0.14,
                'threshold': 0.76,
                'radius': 9.0,
            },
        },
    ],
    'brutalist_chrome_punch': [
        {
            'preset': 'duotone_grade',
            'params': {
                'shadowColor': [0.03, 0.03, 0.035],
                'midColor': [0.48, 0.48, 0.49],
                'highlightColor': [0.96, 0.955, 0.94],
                'gamma': 0.92,
                'highlightCap': 0.98,
                'mixAmount': 0.22,
                'grain': 0.024,
            },
        },
        {
            'preset': 'prism_chromatic',
            'params': {
                'aberration': 0.006,
                'falloff': 1.8,
            },
        },
    ],
}


def run_chain(args):
    """Execute a curated 3-step shader effect chain (grade -> sweep -> flare)."""
    chain_name = args.preset
    if chain_name not in CHAIN_PRESETS:
        raise ValueError(f'Unknown chain preset: {chain_name}')
    src = Path(args.input).resolve()
    if not src.is_file():
        raise ValueError(f'--input media not found: {args.input}')
    out_dir = core.new_directory(args.out)
    want_alpha = bool(args.alpha)
    extra = json.loads(args.params) if args.params else {}
    if not isinstance(extra, dict):
        raise ValueError('--params must decode to a JSON object keyed by step preset name')

    steps_meta = []
    cur_input = src
    last_report = None
    with tempfile.TemporaryDirectory(prefix='oe_shader_chain_') as tmp:
        tmp_root = Path(tmp)
        for idx, step in enumerate(CHAIN_PRESETS[chain_name]):
            preset = step['preset']
            merged_params = {**step['params'], **(extra.get(preset, {}) if isinstance(extra.get(preset), dict) else {})}
            step_out = tmp_root / f'step_{idx + 1}_{preset}'
            step_args = argparse.Namespace(
                input=str(cur_input),
                out=str(step_out),
                preset=preset,
                shader=None,
                duration=args.duration,
                fps=args.fps,
                max_frames=args.max_frames,
                params=json.dumps(merged_params, ensure_ascii=False),
                bg=args.bg,
                alpha=want_alpha,
            )
            last_report = run_effect(step_args)
            cur_input = Path(last_report['output'])
            steps_meta.append({
                'step': idx + 1,
                'preset': preset,
                'params': merged_params,
                'frames': last_report['frames'],
            })

        ext = '.mov' if want_alpha else '.mp4'
        final_media = out_dir / f'chain{ext}'
        final_preview = out_dir / 'preview_mid.png'
        shutil.copy2(last_report['output'], final_media)
        shutil.copy2(last_report['preview_png'], final_preview)

    report = {
        'status': 'passed',
        'operation': 'shader-fx',
        'mode': 'chain',
        'preset': chain_name,
        'renderer': last_report['renderer'],
        'opengl_version': last_report['opengl_version'],
        'width': last_report['width'],
        'height': last_report['height'],
        'fps': last_report['fps'],
        'frames': last_report['frames'],
        'alpha': want_alpha,
        'pix_fmt': last_report['pix_fmt'],
        'steps': steps_meta,
        'input_sha256': file_hash.sha256(src),
        'output': str(final_media),
        'preview_png': str(final_preview),
        'strict_decode': 'passed',
    }
    core.write_json(out_dir / 'shader-fx-report.json', report)
    return report


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest='subcommand', required=True)

    p_tr = sub.add_parser('transition', help='Render GPU GL-Transitions transition between two clips/images')
    p_tr.add_argument('--from', dest='from_media', required=True, help='Source clip/image A')
    p_tr.add_argument('--to', dest='to_media', required=True, help='Destination clip/image B')
    p_tr.add_argument('--out', required=True, help='New output directory for transition.mp4')
    p_tr.add_argument('--preset', choices=tuple(TRANSITION_PRESETS), default='directionalwarp')
    p_tr.add_argument('--shader', default=None, help='Optional custom GL-Transitions .glsl file')
    p_tr.add_argument('--duration', type=float, default=0.6)
    p_tr.add_argument('--fps', type=float, default=30.0)
    p_tr.add_argument('--width', type=int, default=0)
    p_tr.add_argument('--height', type=int, default=0)
    p_tr.add_argument('--easing', choices=('linear', 'ease_in_out', 'expo_in_out'), default='ease_in_out')
    p_tr.add_argument('--params', default=None, help='Optional JSON uniform overrides')

    p_fx = sub.add_parser('effect', help='Render GPU ISF shader effect onto video/image (optional ProRes 4444 alpha)')
    p_fx.add_argument('--input', required=True, help='Input video or image file')
    p_fx.add_argument('--out', required=True, help='New output directory for effect.mp4 or effect.mov')
    p_fx.add_argument('--preset', choices=tuple(ISF_PRESETS), default='halation_bloom')
    p_fx.add_argument('--shader', default=None, help='Optional custom ISF .fs shader file')
    p_fx.add_argument('--duration', type=float, default=2.0)
    p_fx.add_argument('--fps', type=float, default=30.0)
    p_fx.add_argument('--max-frames', type=int, default=900)
    p_fx.add_argument('--params', default=None, help='Optional JSON input/uniform overrides')
    p_fx.add_argument('--bg', default=None, help='Optional background image/video for optical light_wrap')
    p_fx.add_argument('--alpha', action='store_true', help='Export RGBA ProRes 4444 (yuva444p12le) .mov')

    p_ch = sub.add_parser('chain', help='Render curated 3-step shader chain (duotone_grade -> light_sweep -> lens_flare)')
    p_ch.add_argument('--input', required=True, help='Input video or image file')
    p_ch.add_argument('--out', required=True, help='New output directory for chain.mp4 or chain.mov')
    p_ch.add_argument('--preset', choices=tuple(CHAIN_PRESETS), default='warm_cinematic')
    p_ch.add_argument('--duration', type=float, default=2.0)
    p_ch.add_argument('--fps', type=float, default=30.0)
    p_ch.add_argument('--max-frames', type=int, default=900)
    p_ch.add_argument('--params', default=None, help='Optional JSON step uniform overrides keyed by preset name')
    p_ch.add_argument('--bg', default=None, help='Optional background file')
    p_ch.add_argument('--alpha', action='store_true', help='Export RGBA ProRes 4444 (yuva444p12le) .mov')

    args = parser.parse_args(argv)
    try:
        if args.subcommand == 'transition':
            report = run_transition(args)
        elif args.subcommand == 'chain':
            report = run_chain(args)
        else:
            report = run_effect(args)
    except Exception as exc:
        print(json.dumps({'status': 'failed', 'error': str(exc)}, ensure_ascii=False, indent=1))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
