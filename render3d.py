# -*- coding: utf-8 -*-
"""Современный 3D-рендерер для «Небесного штурма».

Полноценный конвейер рендера на OpenGL 3.3 (moderngl, offscreen FBO):
  * процедурное небо с рассеиванием, объёмными облаками, звёздами,
    Землёй на орбите, туманностями и закатом;
  * трёхмерный рельеф/океан с волнами, отражениями, бликами и туманом;
  * трёхмерные PBR-модели самолётов, кораблей, ракет и боссов;
  * динамические тени, отражения на воде, аддитивные огни;
  * HDR-пайплайн: bloom, ACES-тонмаппинг, цветокоррекция, виньетка,
    зерно, хроматические аберрации и FXAA.

Рендер идёт в offscreen-буфер и отдаётся в Pygame как Surface, поэтому
вся игровая логика, физика, коллизии и управление остаются прежними.
Если moderngl/OpenGL недоступны, модуль возвращает пустой рендерер —
игра автоматически использует прежнюю 2D-отрисовку.
"""

from __future__ import annotations

import math
import os
import random
from array import array

import pygame

try:
    import moderngl
except Exception:  # noqa: BLE001
    moderngl = None

WIDTH = 1200
HEIGHT = 600
TAU = math.pi * 2.0

_VERTS_FMT = "3f 3f 4f 4f"
_ATTRS = ("in_pos", "in_norm", "in_col", "in_mat")
_VERT_FLOATS = 14


# ====================================================================
#  МАТЕМАТИКА
# ====================================================================

def m4_identity():
    return [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0,
            0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]


def m4_mul(a, b):
    r = [0.0] * 16
    for c in range(4):
        b0, b1, b2, b3 = b[c * 4], b[c * 4 + 1], b[c * 4 + 2], b[c * 4 + 3]
        r[c * 4] = a[0] * b0 + a[4] * b1 + a[8] * b2 + a[12] * b3
        r[c * 4 + 1] = a[1] * b0 + a[5] * b1 + a[9] * b2 + a[13] * b3
        r[c * 4 + 2] = a[2] * b0 + a[6] * b1 + a[10] * b2 + a[14] * b3
        r[c * 4 + 3] = a[3] * b0 + a[7] * b1 + a[11] * b2 + a[15] * b3
    return r


def m4_translate(x, y, z):
    return [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0,
            0.0, 0.0, 1.0, 0.0, float(x), float(y), float(z), 1.0]


def m4_scale(x, y, z):
    return [float(x), 0.0, 0.0, 0.0, 0.0, float(y), 0.0, 0.0,
            0.0, 0.0, float(z), 0.0, 0.0, 0.0, 0.0, 1.0]


def m4_rot_x(a):
    c, s = math.cos(a), math.sin(a)
    return [1.0, 0.0, 0.0, 0.0, 0.0, c, s, 0.0,
            0.0, -s, c, 0.0, 0.0, 0.0, 0.0, 1.0]


def m4_rot_y(a):
    c, s = math.cos(a), math.sin(a)
    return [c, 0.0, -s, 0.0, 0.0, 1.0, 0.0, 0.0,
            s, 0.0, c, 0.0, 0.0, 0.0, 0.0, 1.0]


def m4_rot_z(a):
    c, s = math.cos(a), math.sin(a)
    return [c, s, 0.0, 0.0, -s, c, 0.0, 0.0,
            0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]


def m4_perspective(fovy, aspect, near, far):
    f = 1.0 / math.tan(fovy * 0.5)
    m = [0.0] * 16
    m[0] = f / aspect
    m[5] = f
    m[10] = (far + near) / (near - far)
    m[11] = -1.0
    m[14] = (2.0 * far * near) / (near - far)
    return m


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def smoothstep(a, b, x):
    if b <= a:
        return 0.0 if x < a else 1.0
    t = clamp((x - a) / (b - a), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def mix3(a, b, t):
    return (a[0] + (b[0] - a[0]) * t,
            a[1] + (b[1] - a[1]) * t,
            a[2] + (b[2] - a[2]) * t)


def srgb_to_lin(c):
    out = []
    for v in c[:3]:
        x = max(0.0, min(1.0, v / 255.0))
        out.append(x ** 2.2)
    return tuple(out)


def rgb_lin(r, g, b):
    return ((r / 255.0) ** 2.2, (g / 255.0) ** 2.2, (b / 255.0) ** 2.2)


def transform_point(m, p):
    x, y, z = p
    return (m[0] * x + m[4] * y + m[8] * z + m[12],
            m[1] * x + m[5] * y + m[9] * z + m[13],
            m[2] * x + m[6] * y + m[10] * z + m[14])


# ====================================================================
#  ПРОЦЕДУРНЫЙ ШУМ (текстура для облаков, воды, туманностей)
# ====================================================================

_NOISE_BYTES = None


def _noise_rgba(size=128):
    global _NOISE_BYTES
    if _NOISE_BYTES is not None:
        return _NOISE_BYTES
    rng = random.Random(91027)

    def make_fbm(base, octaves, persistence):
        layers = []
        amp = 1.0
        norm = 0.0
        for o in range(octaves):
            freq = base * (2 ** o)
            grid = [rng.random() for _ in range(freq * freq)]
            layers.append((freq, grid, amp))
            norm += amp
            amp *= persistence
        return layers, norm

    funcs = [
        make_fbm(3, 5, 0.55),    # R — облака
        make_fbm(8, 4, 0.52),    # G — мелкая деталь
        make_fbm(2, 3, 0.5),     # B — крупные пятна/звёзды
        make_fbm(4, 3, 0.6),     # A — маска
    ]
    data = bytearray(size * size * 4)
    for yi in range(size):
        fy = yi / size
        for xi in range(size):
            fx = xi / size
            for ch, (layers, norm) in enumerate(funcs):
                acc = 0.0
                for freq, grid, amp in layers:
                    gx = fx * freq
                    gy = fy * freq
                    x0 = int(math.floor(gx)) % freq
                    y0 = int(math.floor(gy)) % freq
                    x1 = (x0 + 1) % freq
                    y1 = (y0 + 1) % freq
                    tx = gx - math.floor(gx)
                    ty = gy - math.floor(gy)
                    tx = tx * tx * (3.0 - 2.0 * tx)
                    ty = ty * ty * (3.0 - 2.0 * ty)
                    v00 = grid[y0 * freq + x0]
                    v10 = grid[y0 * freq + x1]
                    v01 = grid[y1 * freq + x0]
                    v11 = grid[y1 * freq + x1]
                    v0 = v00 + (v10 - v00) * tx
                    v1 = v01 + (v11 - v01) * tx
                    acc += (v0 + (v1 - v0) * ty) * amp
                val = int(clamp(acc / norm, 0.0, 1.0) * 255.0)
                data[(yi * size + xi) * 4 + ch] = val
    _NOISE_BYTES = bytes(data)
    return _NOISE_BYTES


# ====================================================================
#  ШЕЙДЕРЫ
# ====================================================================

_FS_VS = """
#version 330
in vec2 in_pos;
out vec2 v_uv;
void main() {
    v_uv = in_pos * 0.5 + 0.5;
    gl_Position = vec4(in_pos, 0.0, 1.0);
}
"""

_SKY_FS = """
#version 330
uniform vec2 u_res;
uniform float u_time;
uniform float u_scroll;
uniform float u_alt;
uniform float u_focal;
uniform float u_pitch;
uniform float u_star_amt;
uniform float u_cloud_amt;
uniform float u_show_sun;
uniform float u_sun_cos;
uniform int u_scene;
uniform vec3 u_sky_top;
uniform vec3 u_sky_bot;
uniform vec3 u_sun_col;
uniform vec3 u_sun_dir;
uniform vec3 u_haze;
uniform sampler2D u_noise;
out vec4 f_color;

float hash21(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}

vec3 starfield(vec3 rd, float dens) {
    vec2 sph = vec2(atan(rd.z, rd.x), asin(clamp(rd.y, -1.0, 1.0)));
    vec2 sp = sph * vec2(130.0, 74.0);
    vec2 cell = floor(sp);
    vec2 f = fract(sp) - 0.5;
    float h = hash21(cell);
    vec2 off = (vec2(hash21(cell + 7.1), hash21(cell + 13.7)) - 0.5) * 0.7;
    float d = length(f - off);
    float size = 0.035 + 0.045 * hash21(cell + 3.3);
    float core = smoothstep(size, 0.0, d);
    float glow = smoothstep(size * 3.0, 0.0, d) * 0.25;
    float tw = 0.72 + 0.28 * sin(u_time * 0.0024 + h * 64.0);
    float bright = step(1.0 - dens, h) * (0.45 + 0.85 * fract(h * 31.7));
    vec3 tint = mix(vec3(0.72, 0.84, 1.0), vec3(1.0, 0.86, 0.68),
                    fract(h * 17.3));
    return mix(vec3(1.0), tint, 0.55) * (core + glow) * bright * tw;
}

float ridge_h(float az, float seed, float scale, float amp) {
    float x = az * scale + seed;
    float n1 = textureLod(u_noise, vec2(x, 0.21 + seed * 0.07), 1.2).r;
    float n2 = textureLod(u_noise, vec2(x * 2.35 + 0.37, 0.53), 1.2).g;
    float n3 = textureLod(u_noise, vec2(x * 5.3 + 0.11, 0.77), 1.2).a;
    float r = n1 * 0.60 + n2 * 0.28 + n3 * 0.12;
    return amp * (0.22 + 0.78 * smoothstep(0.28, 0.80, r)) + amp * 0.16 * (r - 0.5);
}

void mountain_range(vec3 rd, inout vec3 col, float seed, float scale, float amp,
                    vec3 base, vec3 snow_col, float snow_amt) {
    float tan_el = rd.y / max(length(rd.xz), 1e-4);
    if (tan_el < -0.01) return;
    float az = atan(rd.x, -rd.z);
    float h = ridge_h(az, seed, scale, amp);
    float aa = max(fwidth(tan_el), 0.0) * 1.1 + 0.0012;
    float m = smoothstep(h + aa, h - aa, tan_el);
    if (m <= 0.003) return;
    float rel = clamp(tan_el / max(h, 1e-4), 0.0, 1.0);
    float h2 = ridge_h(az + 0.02, seed, scale, amp);
    float slope = clamp((h2 - h) * 34.0 + 0.5, 0.0, 1.0);
    vec3 c = base * (0.68 + 0.62 * slope) + u_haze * 0.14;
    float snow = smoothstep(1.0 - snow_amt, 1.0 - snow_amt + 0.20, rel)
               * smoothstep(0.035, 0.09, h);
    c = mix(c, snow_col, snow * 0.9);
    c = mix(c, u_haze, clamp(1.0 - rel * 0.95, 0.0, 1.0) * 0.42);
    col = mix(col, c, m * 0.97);
}

void city_skyline(vec3 rd, inout vec3 col) {
    float tan_el = rd.y / max(length(rd.xz), 1e-4);
    if (tan_el < 0.0 || tan_el > 0.17) return;
    float az = atan(rd.x, -rd.z);
    float u = az * 30.0 + 60.0;
    float ci = floor(u);
    float fu = fract(u);
    float h1 = hash21(vec2(ci, 3.1));
    float h2 = hash21(vec2(ci, 8.7));
    float bh = 0.022 + 0.115 * pow(h1, 1.6) + 0.022 * step(0.86, h2);
    float aa = max(fwidth(tan_el), 0.0) * 1.1 + 0.0008;
    float sil = smoothstep(bh + aa, bh - aa, tan_el) * step(0.03, fu) * step(fu, 0.97);
    if (sil <= 0.003) return;
    vec3 bcol = mix(u_haze * 0.36, u_haze * 0.15, h2);
    vec2 wuv = vec2(fu * 8.0, tan_el / max(bh, 1e-3) * 15.0);
    vec2 wf = abs(fract(wuv) - 0.5);
    float win = step(wf.x, 0.27) * step(wf.y, 0.27);
    float lit = step(0.55, hash21(floor(wuv) + ci * 4.3 + 2.0));
    vec3 wcol = mix(vec3(1.0, 0.64, 0.28), vec3(0.62, 0.82, 1.0),
                    step(0.78, hash21(floor(wuv) * 1.7 + ci)));
    float wfade = clamp(1.0 - tan_el / (bh * 0.96), 0.0, 1.0);
    col = mix(col, bcol, sil * 0.94);
    col += wcol * win * lit * sil * wfade * 1.5;
}

vec3 space_earth_limb(vec3 rd, float strength) {
    // Земля на орбите: дуга в нижней части экрана
    vec2 p = (gl_FragCoord.xy / u_res) * 2.0 - 1.0;
    float curve = -0.30 + 0.26 * p.x * p.x;
    vec3 col = vec3(0.0);
    if (p.y < curve) {
        float depth = curve - p.y;
        vec3 earth = mix(vec3(0.025, 0.16, 0.36), vec3(0.008, 0.03, 0.10),
                         clamp(depth * 1.5, 0.0, 1.0));
        vec2 euv = vec2(p.x * 0.55 + u_scroll * 0.00025, depth * 0.8);
        float c1 = texture(u_noise, euv * 0.65 + vec2(u_time * 0.000004, 0.0)).r;
        float c2 = texture(u_noise, euv * 1.8 + 0.31).g;
        float cl = c1 * 0.72 + c2 * 0.28;
        float clouds = smoothstep(0.52, 0.74, cl) * smoothstep(0.0, 0.06, depth);
        earth = mix(earth, vec3(0.82, 0.87, 0.95), clouds * 0.72);
        float day = smoothstep(-0.7, 0.8, p.x * 0.9 + 0.35);
        earth *= 0.42 + 0.78 * day;
        col = earth * strength;
    }
    float rim = exp(-max(0.0, p.y - curve) * 34.0) * step(curve - 0.01, p.y);
    col += vec3(0.22, 0.50, 1.0) * rim * 1.15 * strength;
    return col;
}

void main() {
    vec2 p = (gl_FragCoord.xy - 0.5 * u_res) / (0.5 * u_res.y);
    vec3 rdv = normalize(vec3(p.x / u_focal, p.y / u_focal, -1.0));
    float cps = cos(u_pitch), sps = sin(u_pitch);
    vec3 rd = normalize(vec3(rdv.x, cps * rdv.y - sps * rdv.z, sps * rdv.y + cps * rdv.z));
    float sd = max(dot(rd, u_sun_dir), 0.0);

    // ---- базовое небо ----
    float e = clamp(rd.y, -0.25, 1.0);
    float t = pow(clamp(e, 0.0, 1.0), 0.52);
    vec3 col = mix(u_sky_bot, u_sky_top, t);
    float hband = exp(-max(e, 0.0) * 13.0);
    col = mix(col, u_haze, hband * 0.55);
    if (rd.y < 0.0) {
        col = mix(col, u_haze, clamp(-rd.y * 3.2, 0.0, 1.0));
    }

    // ---- солнце ----
    if (u_show_sun > 0.01) {
        float disc = smoothstep(u_sun_cos - 0.00025, u_sun_cos + 0.00035, sd);
        float halo = pow(sd, 900.0) * 1.6 + pow(sd, 90.0) * 0.32 + pow(sd, 12.0) * 0.07;
        vec3 sun = u_sun_col * (disc * 7.0 + halo);
        // тёплый ореол у горизонта
        sun += u_sun_col * pow(sd, 4.0) * hband * 0.45;
        col += sun * u_show_sun;
    }

    // ---- звёзды у земли / в космосе ----
    float base_stars = u_star_amt;
    if (u_scene <= 4 || u_scene == 6 || u_scene == 8 || u_scene == 10) {
        base_stars *= smoothstep(0.0, 0.25, rd.y);
    }
    if (base_stars > 0.01) {
        col += starfield(rd, 0.10) * base_stars;
    }

    // ---- объёмные облака (перспективная пелена над камерой) ----
    if (u_cloud_amt > 0.01 && u_scene != 5 && u_scene != 7 && u_scene != 9) {
        float fade_alt = 1.0 - smoothstep(0.26, 0.62, u_alt);
        if (rd.y > 0.012 && fade_alt > 0.01) {
            float tcl = 560.0 / rd.y;
            vec2 cp = rd.xz * tcl * 0.00105;
            cp += vec2(u_scroll * 0.00055 + u_time * 0.000018, u_time * 0.000008);
            float n1 = texture(u_noise, cp).r;
            float n2 = texture(u_noise, cp * 2.7 + vec2(u_time * 0.00002, 0.37)).g;
            float n = n1 * 0.74 + n2 * 0.26;
            float cov = clamp(u_cloud_amt, 0.05, 1.0);
            float mask = smoothstep(0.62 - cov * 0.20, 0.82 - cov * 0.13, n);
            float hfade = smoothstep(0.012, 0.17, rd.y);
            float a = mask * hfade * fade_alt;
            vec2 so = normalize(u_sun_dir.xz + vec2(1e-4, 1e-4)) * 0.05;
            float nsh = texture(u_noise, cp + so).r * 0.74
                      + texture(u_noise, (cp + so) * 2.7).g * 0.26;
            float lit = smoothstep(0.40, 0.84, nsh);
            vec3 shadow_col = mix(u_sky_top * 0.38, u_sky_bot * 0.62, 0.55)
                            + u_haze * 0.22;
            vec3 lit_col = u_sun_col * (0.82 + 0.38 * pow(sd, 3.0))
                         + u_sky_bot * 0.22;
            vec3 cl = mix(shadow_col, lit_col, 0.22 + 0.68 * lit);
            cl += u_sun_col * pow(sd, 14.0) * 0.55 * mask;
            cl *= mix(0.62, 1.05, smoothstep(0.0, 0.55, rd.y));
            col = mix(col, cl, clamp(a * 0.88, 0.0, 1.0));
        }
    }

    // ---- сцены ----
    if (u_scene == 5) {
        // ОРБИТА: тёмный космос + Земля внизу
        col = mix(vec3(0.003, 0.005, 0.016), u_sky_top * 0.45,
                  smoothstep(-0.3, 0.9, rd.y) * 0.4);
        col += starfield(rd, 0.42);
        col += space_earth_limb(rd, 1.0);
        float sd2 = max(dot(rd, u_sun_dir), 0.0);
        col += u_sun_col * (pow(sd2, 1800.0) * 5.0 + pow(sd2, 80.0) * 0.22);
    } else if (u_scene == 7) {
        // ЛУНА: чёрное небо, Земля в небе
        col = vec3(0.004, 0.005, 0.011);
        col += starfield(rd, 0.46);
        vec2 ep = vec2(p.x + 0.52, p.y - 0.38);
        float er = length(ep);
        float R = 0.085;
        if (er < R) {
            float z = sqrt(max(0.0, R * R - er * er));
            vec3 n = normalize(vec3(ep.x, ep.y, z));
            float lit = clamp(dot(n, normalize(vec3(-0.62, 0.42, 0.66))) * 1.25 + 0.30, 0.0, 1.0);
            vec2 euv = ep / R * 0.55;
            float c = texture(u_noise, euv * 0.9 + 0.2).r * 0.68
                    + texture(u_noise, euv * 2.2 + 0.13).g * 0.32;
            float clouds = smoothstep(0.46, 0.70, c);
            float land = smoothstep(0.50, 0.62, texture(u_noise, euv * 1.4 + 0.57).a);
            vec3 ocean = vec3(0.05, 0.24, 0.66);
            vec3 ground = vec3(0.36, 0.40, 0.24);
            vec3 ecol = mix(mix(ocean, ground, land * 0.55), vec3(0.86, 0.90, 0.96), clouds * 0.85);
            float limb = smoothstep(0.55, 1.0, er / R);
            ecol = mix(ecol, vec3(0.32, 0.55, 1.0), limb * 0.55);
            float rim = smoothstep(R - 0.018, R, er) * 0.35;
            col = mix(col, ecol * (0.07 + 0.93 * lit) + vec3(0.20, 0.45, 0.95) * rim, smoothstep(R + 0.0015, R - 0.0025, er));
        } else {
            col += vec3(0.15, 0.38, 0.9) * exp(-(er - R) * 60.0) * 0.35;
        }
        float sd2 = max(dot(rd, u_sun_dir), 0.0);
        col += u_sun_col * pow(sd2, 3000.0) * 6.0 * u_show_sun;
    } else if (u_scene == 8) {
        // МАРС: пыльная красная атмосфера
        col = mix(vec3(0.16, 0.055, 0.035), vec3(0.42, 0.19, 0.10),
                  pow(clamp(rd.y, 0.0, 1.0), 0.5));
        col = mix(col, vec3(0.72, 0.38, 0.20) * 0.75, exp(-max(rd.y, 0.0) * 6.0) * 0.55);
        col += starfield(rd, 0.07) * (1.0 - smoothstep(0.0, 0.5, rd.y));
        float sd2 = max(dot(rd, u_sun_dir), 0.0);
        col += u_sun_col * (pow(sd2, 1200.0) * 2.6 + pow(sd2, 35.0) * 0.16);
    } else if (u_scene == 9) {
        // ТУМАННОСТЬ: газовые облака, звёздные скопления
        vec3 base = vec3(0.005, 0.004, 0.018);
        vec2 sph = vec2(atan(rd.z, rd.x), asin(clamp(rd.y, -1.0, 1.0)));
        vec2 nuv = sph * vec2(0.55, 1.2) + vec2(u_scroll * 0.00008, 0.0);
        float g1 = texture(u_noise, nuv * 0.9 + vec2(u_time * 0.000004, 0.0)).r;
        float g2 = texture(u_noise, nuv * 1.9 + 0.33).g;
        float g3 = texture(u_noise, nuv * 0.6 + 0.71).a;
        float gas = pow(clamp(g1 * 1.15 + g3 * 0.35 - 0.25, 0.0, 1.0), 1.6);
        vec3 neb = mix(vec3(0.10, 0.06, 0.42), vec3(0.72, 0.16, 0.55),
                       smoothstep(0.25, 0.78, g3 * 0.7 + g2 * 0.5));
        neb = mix(neb, vec3(0.15, 0.55, 0.85), smoothstep(0.55, 0.9, g2) * 0.55);
        col = base + neb * gas * 0.95;
        // тёмные пылевые прожилки
        col *= 1.0 - 0.45 * smoothstep(0.55, 0.85, g2) * (1.0 - gas * 0.5);
        col += starfield(rd, 0.5) * 1.15;
        col += vec3(0.8, 0.75, 1.0) * pow(max(dot(rd, normalize(vec3(0.4, 0.2, -1.0))), 0.0), 60.0) * 0.25;
    } else if (u_scene == 10) {
        // ЗАКАТНЫЙ ФОН МЕНЮ
        float sd2 = max(dot(rd, u_sun_dir), 0.0);
        col += u_sun_col * (pow(sd2, 420.0) * 4.2 + pow(sd2, 45.0) * 0.5 + pow(sd2, 6.0) * 0.14);
    } else if (u_scene == 2) {
        mountain_range(rd, col, 0.17, 0.78, 0.150, vec3(0.085, 0.125, 0.185), vec3(0.86, 0.90, 0.96), 0.30);
        mountain_range(rd, col, 3.41, 1.55, 0.092, vec3(0.040, 0.085, 0.070), vec3(0.80, 0.86, 0.92), 0.16);
    } else if (u_scene == 6) {
        mountain_range(rd, col, 1.93, 0.70, 0.140, vec3(0.10, 0.13, 0.20), vec3(0.93, 0.96, 1.0), 0.44);
        mountain_range(rd, col, 5.12, 1.40, 0.082, vec3(0.065, 0.10, 0.16), vec3(0.90, 0.94, 1.0), 0.30);
    } else if (u_scene == 4) {
        mountain_range(rd, col, 2.57, 0.62, 0.118, vec3(0.11, 0.18, 0.25), vec3(0.88, 0.94, 0.99), 0.55);
    } else if (u_scene == 3) {
        city_skyline(rd, col);
    }

    // ---- набор высоты: атмосфера -> космос ----
    if (u_scene <= 4 || u_scene == 6 || u_scene == 8) {
        float sp = smoothstep(0.40, 0.92, u_alt);
        vec3 space = vec3(0.002, 0.004, 0.014);
        col = mix(col, space + col * 0.02, sp * 0.985);
        col += starfield(rd, 0.42) * smoothstep(0.26, 0.72, u_alt);
        float band = exp(-abs(rd.y) * 34.0) * sp * (1.0 - smoothstep(0.62, 0.80, u_alt));
        col += vec3(0.14, 0.36, 0.95) * band * 0.55;
        if (u_alt > 0.72) {
            vec2 pp = (gl_FragCoord.xy / u_res) * 2.0 - 1.0;
            float curve = -0.82 + 0.35 * pp.x * pp.x;
            float rim = exp(-max(0.0, pp.y - curve) * 38.0) * step(curve - 0.02, pp.y) * 0.0;
            // мягкая дымка планеты внизу
            if (pp.y < curve) {
                col = mix(col, mix(vec3(0.03, 0.14, 0.34), vec3(0.01, 0.04, 0.12), clamp((curve - pp.y) * 2.5, 0.0, 1.0)),
                          smoothstep(0.0, 0.03, curve - pp.y) * smoothstep(0.72, 0.95, u_alt));
            }
            float limb = exp(-abs(pp.y - curve) * 60.0)
                       * smoothstep(0.72, 0.95, u_alt);
            col += vec3(0.22, 0.52, 1.0) * limb * 0.75;
        }
    }

    f_color = vec4(max(col, 0.0), 1.0);
}
"""

_GROUND_FS = """
#version 330
uniform vec2 u_res;
uniform float u_focal;
uniform float u_cam_z;
uniform float u_plane_y;
uniform float u_pitch;
uniform float u_time;
uniform float u_scroll;
uniform float u_alt;
uniform float u_vis;
uniform int u_scene;
uniform vec3 u_sun_dir;
uniform vec3 u_sun_col;
uniform vec3 u_sky_top;
uniform vec3 u_sky_bot;
uniform vec3 u_haze;
uniform vec3 u_ground_col;
uniform vec3 u_water_a;
uniform vec3 u_water_b;
uniform sampler2D u_noise;
out vec4 f_color;

vec3 env_sky(vec3 d) {
    float up = clamp(d.y, 0.0, 1.0);
    vec3 col = mix(u_sky_bot, u_sky_top, pow(up, 0.5));
    col = mix(col, u_haze, exp(-up * 10.0) * 0.55);
    return col;
}

float hash_city(vec2 p) {
    p = fract(p * vec2(127.13, 311.71));
    p += dot(p, p + 34.27);
    return fract(p.x * p.y);
}

void main() {
    if (u_vis <= 0.002) discard;
    vec2 p = (gl_FragCoord.xy - 0.5 * u_res) / (0.5 * u_res.y);
    vec3 rdv = normalize(vec3(p.x / u_focal, p.y / u_focal, -1.0));
    float cp = cos(u_pitch), sp = sin(u_pitch);
    vec3 rd = normalize(vec3(rdv.x, cp * rdv.y - sp * rdv.z, sp * rdv.y + cp * rdv.z));
    if (rd.y >= -0.002) discard;
    vec3 ro = vec3(0.0, 0.0, 0.0);
    float t = (u_plane_y - ro.y) / rd.y;
    if (t <= 0.0) discard;
    vec3 wp = ro + rd * t;
    float tm = u_time * 0.001;
    float dist_fog = 1.0 - exp(-max(0.0, t - 620.0) * 0.00055);
    vec3 col = vec3(0.0);
    vec3 sun = u_sun_col;

    if (u_scene == 0 || u_scene == 4) {
        // ОКЕАН / АРКТИКА
        vec2 w = wp.xz;
        float flow = u_scroll * 0.016 + tm * 0.42;
        vec2 uv1 = vec2(w.x * 0.0045 + flow, w.y * 0.006 + tm * 0.02);
        vec2 uv2 = vec2(w.x * 0.013 + flow * 2.2, w.y * 0.018 - tm * 0.05);
        float n0 = texture(u_noise, uv1).r;
        float nx = texture(u_noise, uv1 + vec2(0.012, 0.0)).r;
        float nz = texture(u_noise, uv1 + vec2(0.0, 0.012)).r;
        float d0 = texture(u_noise, uv2).g;
        float dx = texture(u_noise, uv2 + vec2(0.02, 0.0)).g;
        float dz = texture(u_noise, uv2 + vec2(0.0, 0.02)).g;
        float swell = sin(w.x * 0.015 + flow * 0.9 + sin(w.y * 0.021 + flow) * 1.1);
        float swell2 = sin(w.x * 0.031 - flow * 1.6 + w.y * 0.024);
        float amp = (u_scene == 4) ? 0.45 : 1.0;
        float far_fade = 1.0 - smoothstep(0.55, 0.95, dist_fog);
        vec3 N = normalize(vec3(
            ((nx - n0) * 13.0 + (dx - d0) * 7.0) * amp * far_fade + swell * 0.10 * amp,
            1.0,
            ((nz - n0) * 13.0 + (dz - d0) * 7.0) * amp * far_fade + swell2 * 0.09 * amp
        ));
        vec3 V = normalize(ro - wp);
        vec3 R = reflect(-V, N);
        float ndv = clamp(dot(N, V), 0.0, 1.0);
        float fres = 0.025 + 0.975 * pow(1.0 - ndv, 5.0);
        vec3 refl = env_sky(R);
        float sdot = max(dot(R, normalize(u_sun_dir)), 0.0);
        float spec = pow(sdot, 340.0) * 2.1 + pow(sdot, 48.0) * 0.16;
        float glit = texture(u_noise, w.xy * 0.09 + vec2(flow * 4.0, tm * 0.2)).g;
        spec *= 0.55 + 0.85 * smoothstep(0.45, 0.8, glit);
        vec3 deep = u_water_a;
        vec3 shallow = u_water_b;
        float depth_mix = clamp(0.5 + 0.5 * swell * 0.5 + (n0 - 0.5) * 0.8, 0.0, 1.0);
        col = mix(deep, shallow, depth_mix * 0.72);
        col = mix(col, refl, fres * 0.88);
        col += sun * spec;
        // белые гребни волн
        float foam = smoothstep(1.25, 1.42, swell + swell2 * 0.45 + n0 * 0.6)
                   * 0.35 * far_fade * amp;
        col += vec3(0.65, 0.78, 0.88) * foam;
        if (u_scene == 4) {
            // ледяные поля
            vec2 iuv = w * 0.0021 + vec2(flow * 0.15, 0.37);
            float ice_n = texture(u_noise, iuv).r * 0.7 + texture(u_noise, iuv * 2.6).g * 0.3;
            float ice = smoothstep(0.60, 0.65, ice_n);
            float cracks = smoothstep(0.50, 0.52, texture(u_noise, w * 0.012 + 0.21).g)
                         * (1.0 - smoothstep(0.52, 0.56, texture(u_noise, w * 0.012 + 0.21).g));
            vec3 ice_col = mix(vec3(0.42, 0.60, 0.72), vec3(0.82, 0.92, 0.97),
                               texture(u_noise, w * 0.017).a);
            ice_col += sun * pow(max(dot(R, normalize(u_sun_dir)), 0.0), 90.0) * 0.5;
            col = mix(col, ice_col, ice * 0.88);
            col += vec3(0.75, 0.9, 1.0) * cracks * ice * 0.25;
        }
    } else if (u_scene == 1) {
        // ПУСТЫНЯ
        vec2 w = wp.xz;
        vec2 uv = w * 0.0032 + vec2(u_scroll * 0.004, 0.0);
        float dune = texture(u_noise, uv).r;
        float n1 = texture(u_noise, uv * 2.6 + 0.17).g;
        float dune_h = sin(w.x * 0.007 + sin(w.y * 0.004) * 1.6 + dune * 3.0);
        vec3 N = normalize(vec3(
            cos(w.x * 0.007 + sin(w.y * 0.004) * 1.6 + dune * 3.0) * 0.22 + (n1 - 0.5) * 0.3,
            1.0,
            (n1 - 0.5) * 0.35
        ));
        vec3 base = mix(vec3(0.42, 0.22, 0.085), vec3(0.83, 0.55, 0.27),
                        clamp(dune * 0.7 + n1 * 0.35 + 0.1, 0.0, 1.0));
        float light = 0.55 + 0.55 * max(dot(N, normalize(u_sun_dir)), 0.0);
        float crest = smoothstep(0.55, 0.95, dune_h * 0.5 + 0.5);
        col = base * light + vec3(0.18, 0.10, 0.04) * (1.0 - crest) * 0.25;
        col += sun * pow(max(dot(reflect(-normalize(ro - wp), N), normalize(u_sun_dir)), 0.0), 18.0) * 0.07;
    } else if (u_scene == 2) {
        // АЛЬПЫ (долина)
        vec2 w = wp.xz;
        vec2 uv = w * 0.004 + vec2(u_scroll * 0.005, 0.0);
        float n = texture(u_noise, uv).r;
        float g = texture(u_noise, uv * 3.1 + 0.2).g;
        vec3 N = normalize(vec3((g - 0.5) * 0.5, 1.0, (n - 0.5) * 0.4));
        vec3 grass = mix(vec3(0.06, 0.15, 0.055), vec3(0.20, 0.30, 0.11), n);
        vec3 rock = mix(vec3(0.16, 0.16, 0.17), vec3(0.36, 0.34, 0.32), g);
        col = mix(grass, rock, smoothstep(0.58, 0.75, n + g * 0.2));
        col *= 0.55 + 0.55 * max(dot(N, normalize(u_sun_dir)), 0.0);
    } else if (u_scene == 3) {
        // МЕГАПОЛИС с высоты: кварталы с огнями окон, авеню и мокрые крыши
        vec2 w = wp.xz;
        vec2 cell = w / vec2(46.0, 62.0) + vec2(0.5, 0.5);
        vec2 cid = floor(cell);
        vec2 cf = fract(cell);
        float city_fade = exp(-t * 0.0011);
        float block = smoothstep(0.0, 0.07, cf.x) * smoothstep(1.0, 0.93, cf.x)
                    * smoothstep(0.0, 0.09, cf.y) * smoothstep(1.0, 0.91, cf.y);
        float bh = hash_city(cid);
        vec2 wuv = (cf - 0.5) * vec2(3.2, 4.4) + bh * 17.0;
        vec2 wg = abs(fract(wuv) - 0.5);
        float win = step(0.30, wuv.x) * step(wuv.x, 0.72) * step(0.30, wuv.y) * step(wuv.y, 0.70);
        float light_on = step(0.52, hash_city(floor(wuv) + cid * 3.7));
        vec3 win_col = mix(vec3(1.0, 0.62, 0.28), vec3(0.55, 0.78, 1.0), step(0.7, hash_city(cid + 5.1)));
        vec3 roof = mix(vec3(0.034, 0.042, 0.065), vec3(0.095, 0.110, 0.150), bh);
        col = mix(vec3(0.022, 0.028, 0.045), roof, block);
        col += win_col * win * light_on * block * (0.55 + 0.9 * hash_city(cid + 9.3)) * 1.35 * (0.35 + 0.65 * city_fade);
        // редкие огни авеню вдоль сетки
        vec2 ave = abs(fract(cell) - 0.5);
        float ave_l = smoothstep(0.48, 0.497, max(ave.x, ave.y));
        col += vec3(0.95, 0.58, 0.26) * ave_l * 0.14 * city_fade * (0.4 + 0.6 * smoothstep(0.0, 0.5, max(ave.x, ave.y)));
        // мокрые блики
        float n = texture(u_noise, w * 0.011 + vec2(u_scroll * 0.01, 0.0)).r;
        vec3 N = normalize(vec3((n - 0.5) * 0.18, 1.0, (n - 0.5) * 0.18));
        vec3 V = normalize(ro - wp);
        vec3 R = reflect(-V, N);
        vec3 refl = env_sky(R) * 0.42;
        float puddle = smoothstep(0.48, 0.68, n) * (1.0 - block * 0.85);
        col = mix(col, col * 0.5 + refl, puddle * 0.62);
        float spec = pow(max(dot(R, normalize(u_sun_dir)), 0.0), 120.0);
        col += sun * spec * 0.35 * puddle;
    } else if (u_scene == 6) {
        // ЗИМА
        vec2 w = wp.xz;
        float n = texture(u_noise, w * 0.0045 + vec2(u_scroll * 0.004, 0.0)).r;
        float d = texture(u_noise, w * 0.017 + 0.4).g;
        vec3 N = normalize(vec3((d - 0.5) * 0.55, 1.0, (n - 0.5) * 0.4));
        vec3 snow = mix(vec3(0.40, 0.53, 0.68), vec3(0.88, 0.94, 1.0),
                        clamp(0.35 + n * 0.5 + d * 0.2, 0.0, 1.0));
        col = snow * (0.48 + 0.62 * max(dot(N, normalize(u_sun_dir)), 0.0));
        float sp = texture(u_noise, w * 0.11 + 0.7).b;
        col += sun * smoothstep(0.94, 0.99, sp) * 0.55;
        // редкие проталины/дорога
        float road = smoothstep(0.80, 0.83, texture(u_noise, vec2(w.y * 0.002, 0.13)).a);
        col = mix(col, vec3(0.16, 0.20, 0.26), road * 0.35);
    } else if (u_scene == 7) {
        // ЛУНА
        vec2 w = wp.xz;
        float n = texture(u_noise, w * 0.0032 + vec2(u_scroll * 0.003, 0.0)).r;
        float c1 = texture(u_noise, w * 0.012 + 0.27).g;
        float c2 = texture(u_noise, w * 0.027 + 0.61).a;
        float crater = smoothstep(0.60, 0.70, c1) * (1.0 - smoothstep(0.70, 0.82, c1));
        float crater2 = smoothstep(0.62, 0.72, c2) * (1.0 - smoothstep(0.72, 0.84, c2));
        vec3 N = normalize(vec3((c1 - 0.5) * 0.45, 1.0, (n - 0.5) * 0.35));
        vec3 reg = mix(vec3(0.055, 0.055, 0.062), vec3(0.21, 0.205, 0.21),
                       clamp(n * 0.6 + c1 * 0.35, 0.0, 1.0));
        reg *= 0.70 + 0.55 * max(dot(N, normalize(u_sun_dir)), 0.0);
        reg -= crater * 0.05 + crater2 * 0.045;
        reg += vec3(0.10, 0.11, 0.13) * pow(max(dot(reflect(-normalize(ro - wp), N), normalize(u_sun_dir)), 0.0), 8.0) * 0.5;
        col = reg;
    } else if (u_scene == 8) {
        // МАРС
        vec2 w = wp.xz;
        float n = texture(u_noise, w * 0.0035 + vec2(u_scroll * 0.004, 0.0)).r;
        float d = texture(u_noise, w * 0.015 + 0.3).g;
        vec3 N = normalize(vec3((d - 0.5) * 0.5, 1.0, (n - 0.5) * 0.4));
        vec3 base = mix(vec3(0.25, 0.09, 0.045), vec3(0.66, 0.30, 0.14),
                        clamp(n * 0.65 + d * 0.4, 0.0, 1.0));
        float light = 0.5 + 0.6 * max(dot(N, normalize(u_sun_dir)), 0.0);
        col = base * light;
        col -= smoothstep(0.60, 0.72, d) * (1.0 - smoothstep(0.72, 0.84, d)) * 0.07;
    } else {
        discard;
    }

    col = mix(col, u_ground_col, 0.12);
    col = mix(col, u_haze, clamp(dist_fog, 0.0, 1.0));
    col = mix(col, u_haze, (1.0 - u_vis) * 0.85);
    f_color = vec4(max(col, 0.0), 1.0);
}
"""


_FS_FLIP_VS = """
#version 330
in vec2 in_pos;
out vec2 v_uv;
void main() {
    vec2 uv = in_pos * 0.5 + 0.5;
    v_uv = vec2(uv.x, 1.0 - uv.y);
    gl_Position = vec4(in_pos, 0.0, 1.0);
}
"""

_BRIGHT_FS = """
#version 330
uniform sampler2D u_tex;
uniform vec2 u_texel;
in vec2 v_uv;
out vec4 f_color;
void main() {
    vec3 c = vec3(0.0);
    c += texture(u_tex, v_uv + u_texel * vec2(-1.0, -1.0)).rgb;
    c += texture(u_tex, v_uv + u_texel * vec2( 1.0, -1.0)).rgb;
    c += texture(u_tex, v_uv + u_texel * vec2(-1.0,  1.0)).rgb;
    c += texture(u_tex, v_uv + u_texel * vec2( 1.0,  1.0)).rgb;
    c *= 0.25;
    float l = dot(c, vec3(0.2126, 0.7152, 0.0722));
    float k = smoothstep(1.05, 3.0, l);
    f_color = vec4(min(c * k, vec3(24.0)), 1.0);
}
"""

_BLUR_FS = """
#version 330
uniform sampler2D u_tex;
uniform vec2 u_dir;
in vec2 v_uv;
out vec4 f_color;
void main() {
    vec3 c = texture(u_tex, v_uv).rgb * 0.227027;
    c += texture(u_tex, v_uv + u_dir * 1.3846).rgb * 0.316216;
    c += texture(u_tex, v_uv - u_dir * 1.3846).rgb * 0.316216;
    c += texture(u_tex, v_uv + u_dir * 3.2308).rgb * 0.070270;
    c += texture(u_tex, v_uv - u_dir * 3.2308).rgb * 0.070270;
    f_color = vec4(c, 1.0);
}
"""

_FINAL_FS = """
#version 330
uniform sampler2D u_scene;
uniform sampler2D u_bloom;
uniform float u_time;
uniform float u_exposure;
uniform float u_bloom_amt;
uniform float u_fade;      // 1 = normal, 0 = black
uniform vec3 u_tint;
uniform float u_vignette;
uniform float u_grain;
uniform float u_aberration;
uniform float u_saturation;
uniform float u_contrast;
in vec2 v_uv;
out vec4 f_color;

vec3 aces(vec3 x) {
    const float a = 2.51, b = 0.03, c = 2.43, d = 0.59, e = 0.14;
    return clamp((x * (a * x + b)) / (x * (c * x + d) + e), 0.0, 1.0);
}

float hash12(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}

void main() {
    vec2 uv = v_uv;
    vec2 q = uv - 0.5;
    float r2 = dot(q, q);
    vec2 ca = q * r2 * u_aberration;
    vec3 col;
    col.r = texture(u_scene, uv + ca).r;
    col.g = texture(u_scene, uv).g;
    col.b = texture(u_scene, uv - ca).b;

    vec3 bloom = texture(u_bloom, uv).rgb;
    col += bloom * u_bloom_amt;
    col *= u_exposure;

    // лёгкая кинематографическая тоно-коррекция до ACES
    col = max(col, vec3(0.0));
    col = aces(col * 1.05);

    // насыщенность и контраст
    float l = dot(col, vec3(0.2126, 0.7152, 0.0722));
    col = mix(vec3(l), col, u_saturation);
    col = mix(col, col * col * (3.0 - 2.0 * col), (u_contrast - 1.0) * 3.0);

    // цветовой баланс: холодные тени / тёплые света
    col = mix(col, col * u_tint, 0.35);
    col += vec3(0.0012, 0.0018, 0.0040) * (1.0 - l);
    col *= mix(vec3(1.0), vec3(1.045, 1.0, 0.94), smoothstep(0.5, 1.0, l));

    // виньетка
    float vig = smoothstep(0.82, 0.22, sqrt(r2));
    col *= mix(1.0, vig, u_vignette);
    // едва заметные полосы кинокадра
    // зерно
    float n = hash12(uv * vec2(1920.0, 1080.0) + u_time * 0.37);
    col += (n - 0.5) * u_grain;
    // sRGB
    col = pow(clamp(col, 0.0, 1.0), vec3(1.0 / 2.2));
    col *= u_fade;
    f_color = vec4(col, 1.0);
}
"""

_MESH_VS = """
#version 330
uniform mat4 u_model;
uniform mat4 u_viewproj;
in vec3 in_pos;
in vec3 in_norm;
in vec2 in_uv;
in vec4 in_col;
in vec4 in_mat;
out vec3 v_wpos;
out vec3 v_wnorm;
out vec4 v_col;
out vec4 v_mat;
void main() {
    vec4 wp = u_model * vec4(in_pos, 1.0);
    v_wpos = wp.xyz;
    v_wnorm = mat3(u_model) * in_norm;
    v_col = in_col;
    v_mat = in_mat;
    gl_Position = u_viewproj * wp;
}
"""

_MESH_FS = """
#version 330
uniform vec3 u_cam;
uniform vec3 u_sun_dir;
uniform vec3 u_sun_col;
uniform vec3 u_sky_top;
uniform vec3 u_sky_bot;
uniform vec3 u_haze;
uniform vec3 u_rim_col;
uniform float u_fog;
uniform float u_flash;
uniform float u_alpha;
uniform float u_time;
uniform float u_clip_y;
uniform float u_clip_on;
uniform float u_emissive;
uniform float u_glow_boost;

in vec3 v_wpos;
in vec3 v_wnorm;
in vec4 v_col;
in vec4 v_mat;
in vec2 v_uv;
out vec4 f_color;

const float PI = 3.14159265;

float d_ggx(float ndh, float a) {
    float a2 = a * a;
    float d = ndh * ndh * (a2 - 1.0) + 1.0;
    return a2 / (PI * d * d + 1e-5);
}

float v_smith(float ndv, float ndl, float a) {
    float k = a * 0.5;
    float g1 = ndv / (ndv * (1.0 - k) + k + 1e-5);
    float g2 = ndl / (ndl * (1.0 - k) + k + 1e-5);
    return g1 * g2;
}

vec3 env_color(vec3 d) {
    float up = clamp(d.y, -1.0, 1.0);
    vec3 sky = mix(u_sky_bot, u_sky_top, pow(clamp(up, 0.0, 1.0), 0.5));
    vec3 ground = u_haze * 0.42;
    return mix(ground, sky, smoothstep(-0.12, 0.08, up));
}

void main() {
    if (u_clip_on > 0.5 && v_wpos.y > u_clip_y) discard;
    vec3 N = normalize(v_wnorm);
    vec3 V = normalize(u_cam - v_wpos);
    if (dot(N, V) < 0.0) N = -N;
    vec3 L = normalize(u_sun_dir);
    vec3 H = normalize(L + V);
    vec3 albedo = v_col.rgb;
    float metallic = clamp(v_mat.x, 0.0, 1.0);
    float rough = clamp(v_mat.y, 0.045, 1.0);
    float emissive = v_mat.z * u_emissive;
    float paint_glow = v_mat.w;

    float ndl = max(dot(N, L), 0.0);
    float ndv = max(dot(N, V), 0.001);
    float ndh = max(dot(N, H), 0.0);
    float vdh = max(dot(V, H), 0.0);

    vec3 F0 = mix(vec3(0.04), albedo, metallic);
    vec3 F = F0 + (1.0 - F0) * pow(1.0 - vdh, 5.0);
    float a = rough * rough;
    float D = d_ggx(ndh, a);
    float G = v_smith(ndv, ndl, a);
    vec3 spec = F * (D * G) / (4.0 * ndv * ndl + 1e-4);
    vec3 kd = (1.0 - F) * (1.0 - metallic);
    vec3 sun = u_sun_col * (kd * albedo / PI + spec) * ndl;

    // полусферический ambient + отражение окружения
    float up = N.y * 0.5 + 0.5;
    vec3 amb_col = mix(u_haze * 0.55, u_sky_top * 0.55 + u_sky_bot * 0.42, up);
    vec3 amb = amb_col * albedo * (1.0 - metallic) * 0.72;
    vec3 R = reflect(-V, N);
    vec3 env = env_color(R);
    vec3 env_spec = env * F0 * (1.0 - rough) * (1.0 - rough) * (0.25 + 0.75 * metallic);
    // дополнительный блик от солнца в отражении
    float rl = max(dot(R, L), 0.0);
    env_spec += u_sun_col * pow(rl, mix(80.0, 8.0, rough)) * (1.0 - rough) * 0.55;

    // контровой свет (rim) для чтения силуэта
    float rim = pow(1.0 - ndv, 3.0);
    vec3 rimc = u_rim_col * rim * (0.35 + 0.65 * smoothstep(-0.2, 0.8, N.y));

    vec3 col = sun + amb + env_spec + rimc;
    col += albedo * emissive * 3.2 * (0.85 + 0.3 * u_glow_boost);
    col += mix(albedo, u_sun_col, 0.35) * paint_glow * (1.6 + u_glow_boost);

    // дымка/туман по глубине
    float dist = length(u_cam - v_wpos);
    float fog = 1.0 - exp(-dist * u_fog);
    col = mix(col, u_haze, clamp(fog, 0.0, 0.82));

    // вспышка попадания
    col = mix(col, vec3(2.6, 2.1, 1.5), clamp(u_flash, 0.0, 1.0));
    f_color = vec4(max(col, 0.0), u_alpha * v_col.a);
}
"""

_PARTICLE_VS = """
#version 330
uniform mat4 u_viewproj;
in vec3 in_pos;
in vec2 in_uv;
in vec4 in_col;
out vec2 v_uv;
out vec4 v_col;
void main() {
    v_uv = in_uv;
    v_col = in_col;
    gl_Position = u_viewproj * vec4(in_pos, 1.0);
}
"""

_GLOW_FS = """
#version 330
in vec2 v_uv;
in vec4 v_col;
out vec4 f_color;
void main() {
    vec2 p = v_uv * 2.0 - 1.0;
    float d = length(p);
    float a = pow(max(0.0, 1.0 - d), 2.2);
    a += pow(max(0.0, 1.0 - abs(p.x) * 1.1), 3.0) * pow(max(0.0, 1.0 - abs(p.y)), 1.4) * 0.7;
    f_color = vec4(v_col.rgb * v_col.a * a, 1.0);
}
"""

_DECAL_FS = """
#version 330
in vec2 v_uv;
in vec4 v_col;
out vec4 f_color;
void main() {
    vec2 p = v_uv * 2.0 - 1.0;
    float d = dot(p, p);
    float a = pow(max(0.0, 1.0 - d), 1.6);
    f_color = vec4(v_col.rgb, v_col.a * a);
}
"""


# ====================================================================
#  ГЕНЕРАТОР ПРОЦЕДУРНЫХ 3D-МЕШЕЙ
# ====================================================================

def _vsub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _vadd(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _vmul(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def _vcross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _vdot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _vnorm(a):
    l = math.sqrt(_vdot(a, a)) or 1.0
    return (a[0] / l, a[1] / l, a[2] / l)


def _lin_col(rgb):
    if isinstance(rgb, tuple) and len(rgb) == 4:
        return rgb
    r, g, b = rgb[:3]
    return ((max(0, min(255, r)) / 255.0) ** 2.2,
            (max(0, min(255, g)) / 255.0) ** 2.2,
            (max(0, min(255, b)) / 255.0) ** 2.2, 1.0)


def _shade(col, k):
    return (col[0] * k, col[1] * k, col[2] * k, col[3])


def _mixcol(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t,
            a[2] + (b[2] - a[2]) * t, a[3] + (b[3] - a[3]) * t)


class MeshBuilder:
    """Сборщик треугольного меша в формате in_pos/in_norm/in_uv/in_col/in_mat."""

    def __init__(self):
        self.buf = array("f")

    def vt(self, p, n, col, mat, uv=(0.0, 0.0)):
        self.buf.extend((p[0], p[1], p[2], n[0], n[1], n[2],
                         col[0], col[1], col[2], col[3],
                         mat[0], mat[1], mat[2], mat[3]))

    def tri(self, a, b, c, col, mat, n=None):
        if n is None:
            n = _vnorm(_vcross(_vsub(b, a), _vsub(c, a)))
        self.vt(a, n, col, mat)
        self.vt(b, n, col, mat)
        self.vt(c, n, col, mat)

    def quad(self, a, b, c, d, col, mat, n=None):
        if n is None:
            n = _vnorm(_vcross(_vsub(b, a), _vsub(c, a)))
        self.tri(a, b, c, col, mat, n)
        self.tri(a, c, d, col, mat, n)

    def box(self, cx, cy, cz, sx, sy, sz, col, mat, top_col=None):
        x0, x1 = cx - sx * 0.5, cx + sx * 0.5
        y0, y1 = cy - sy * 0.5, cy + sy * 0.5
        z0, z1 = cz - sz * 0.5, cz + sz * 0.5
        tc = top_col or col
        self.quad((x0, y1, z0), (x0, y1, z1), (x1, y1, z1), (x1, y1, z0), tc, mat, (0, 1, 0))
        self.quad((x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1), col, mat, (0, -1, 0))
        self.quad((x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1), col, mat, (1, 0, 0))
        self.quad((x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0), col, mat, (-1, 0, 0))
        self.quad((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1), col, mat, (0, 0, 1))
        self.quad((x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0), col, mat, (0, 0, -1))

    def ellipsoid(self, cx, cy, cz, rx, ry, rz, col, mat, segs=16, rings=9):
        for r in range(rings):
            t0 = math.pi * r / rings
            t1 = math.pi * (r + 1) / rings
            for s in range(segs):
                p0 = TAU * s / segs
                p1 = TAU * (s + 1) / segs
                def pt(t, p):
                    st, ct = math.sin(t), math.cos(t)
                    return (cx + rx * st * math.cos(p), cy + ry * ct,
                            cz + rz * st * math.sin(p))
                def nm(t, p):
                    st, ct = math.sin(t), math.cos(t)
                    return _vnorm((st * math.cos(p) / max(rx, 1e-3),
                                   ct / max(ry, 1e-3),
                                   st * math.sin(p) / max(rz, 1e-3)))
                a = pt(t0, p0); b = pt(t0, p1); c = pt(t1, p1); d = pt(t1, p0)
                na = nm(t0, p0); nb = nm(t0, p1); nc = nm(t1, p1); nd = nm(t1, p0)
                self.vt(a, na, col, mat); self.vt(b, nb, col, mat); self.vt(c, nc, col, mat)
                self.vt(a, na, col, mat); self.vt(c, nc, col, mat); self.vt(d, nd, col, mat)

    def loft(self, sections, col, mat, segs=18, cap=True):
        """sections: (x, cy, cz, ry, rz[, col][, mat]) — эллиптические сечения вдоль X."""
        rings = []
        for s in sections:
            x, cy, cz, ry, rz = s[:5]
            c = s[5] if len(s) > 5 and s[5] is not None else col
            m = s[6] if len(s) > 6 and s[6] is not None else mat
            ring = []
            for i in range(segs):
                th = TAU * i / segs
                cs, sn = math.cos(th), math.sin(th)
                p = (x, cy + ry * cs, cz + rz * sn)
                n = _vnorm((0.0, cs / max(ry, 1e-3), sn / max(rz, 1e-3)))
                ring.append((p, n, c, m))
            rings.append((x, cy, cz, ring))
        for (xa, cya, cza, a), (xb, cyb, czb, b) in zip(rings, rings[1:]):
            for i in range(segs):
                j = (i + 1) % segs
                p1, n1, c1, m1 = a[i]; p2, n2, c2, m2 = a[j]
                p3, n3, c3, m3 = b[j]; p4, n4, c4, m4 = b[i]
                self.vt(p1, n1, c1, m1); self.vt(p2, n2, c2, m2); self.vt(p3, n3, c3, m3)
                self.vt(p1, n1, c1, m1); self.vt(p3, n3, c3, m3); self.vt(p4, n4, c4, m4)
        if cap:
            for (x, cy, cz, ring), sx in ((rings[0], -1.0), (rings[-1], 1.0)):
                c = ring[0][2]; m = ring[0][3]
                n = (sx, 0.0, 0.0)
                center = (x, cy, cz)
                for i in range(segs):
                    j = (i + 1) % segs
                    self.vt(center, n, c, m)
                    self.vt(ring[i][0], n, c, m)
                    self.vt(ring[j][0], n, c, m)

    def cylinder(self, p1, p2, r1, r2, col, mat, segs=14, col2=None, mat2=None):
        axis = _vsub(p2, p1)
        L = math.sqrt(_vdot(axis, axis)) or 1.0
        ax = _vmul(axis, 1.0 / L)
        up = (0.0, 1.0, 0.0) if abs(ax[1]) < 0.95 else (1.0, 0.0, 0.0)
        u = _vnorm(_vcross(ax, up))
        v = _vnorm(_vcross(ax, u))
        c2 = col2 or col
        m2 = mat2 or mat
        for i in range(segs):
            a0 = TAU * i / segs; a1 = TAU * (i + 1) / segs
            def pt(base, r, a):
                return _vadd(base, _vadd(_vmul(u, math.cos(a) * r), _vmul(v, math.sin(a) * r)))
            def nm(a):
                return _vnorm(_vadd(_vmul(u, math.cos(a)), _vmul(v, math.sin(a))))
            q1 = pt(p1, r1, a0); q2 = pt(p1, r1, a1)
            q3 = pt(p2, r2, a1); q4 = pt(p2, r2, a0)
            n1 = nm(a0); n2 = nm(a1)
            self.vt(q1, n1, col, mat); self.vt(q2, n2, col, mat); self.vt(q3, n2, c2, m2)
            self.vt(q1, n1, col, mat); self.vt(q3, n2, c2, m2); self.vt(q4, n1, c2, m2)
        for base, r, sign, cc, mm in ((p1, r1, -1.0, col, mat), (p2, r2, 1.0, c2, m2)):
            n = _vmul(ax, sign)
            center = base
            for i in range(segs):
                a0 = TAU * i / segs; a1 = TAU * (i + 1) / segs
                def ptb(a):
                    return _vadd(base, _vadd(_vmul(u, math.cos(a) * r), _vmul(v, math.sin(a) * r)))
                self.vt(center, n, cc, mm)
                self.vt(ptb(a0), n, cc, mm)
                self.vt(ptb(a1), n, cc, mm)

    def slab(self, quad, thick, col, mat, top_col=None, bottom_col=None):
        """Плоская панель (крыло/киль): quad из 4 точек срединной плоскости."""
        a, b, c, d = quad
        n = _vnorm(_vcross(_vsub(b, a), _vsub(c, a)))
        h = _vmul(n, thick * 0.5)
        ta, tb, tc, td = (_vadd(p, h) for p in (a, b, c, d))
        ba, bb, bc, bd = (_vsub(p, h) for p in (a, b, c, d))
        self.quad(ta, tb, tc, td, top_col or col, mat, n)
        self.quad(ba, bb, bc, bd, bottom_col or col, mat, _vmul(n, -1.0))
        self.quad(ta, tb, bb, ba, col, mat)
        self.quad(tb, tc, bc, bb, col, mat)
        self.quad(tc, td, bd, bc, col, mat)
        self.quad(td, ta, ba, bd, col, mat)

    def torus(self, cx, cy, cz, R, r, col, mat, seg_major=28, seg_minor=8, axis="z"):
        for i in range(seg_major):
            a0 = TAU * i / seg_major; a1 = TAU * (i + 1) / seg_major
            for j in range(seg_minor):
                b0 = TAU * j / seg_minor; b1 = TAU * (j + 1) / seg_minor
                def pt(a, b):
                    rr = R + r * math.cos(b)
                    if axis == "z":
                        return (cx + rr * math.cos(a), cy + rr * math.sin(a), cz + r * math.sin(b))
                    if axis == "y":
                        return (cx + rr * math.cos(a), cy + r * math.sin(b), cz + rr * math.sin(a))
                    return (cx + r * math.sin(b), cy + rr * math.cos(a), cz + rr * math.sin(a))
                def nm(a, b):
                    if axis == "z":
                        return _vnorm((math.cos(b) * math.cos(a), math.cos(b) * math.sin(a), math.sin(b)))
                    if axis == "y":
                        return _vnorm((math.cos(b) * math.cos(a), math.sin(b), math.cos(b) * math.sin(a)))
                    return _vnorm((math.sin(b), math.cos(b) * math.cos(a), math.cos(b) * math.sin(a)))
                p1 = pt(a0, b0); p2 = pt(a1, b0); p3 = pt(a1, b1); p4 = pt(a0, b1)
                n1 = nm(a0, b0); n2 = nm(a1, b0); n3 = nm(a1, b1); n4 = nm(a0, b1)
                self.vt(p1, n1, col, mat); self.vt(p2, n2, col, mat); self.vt(p3, n3, col, mat)
                self.vt(p1, n1, col, mat); self.vt(p3, n3, col, mat); self.vt(p4, n4, col, mat)

    def cone(self, base, tip, r, col, mat, segs=10):
        self.cylinder(base, tip, r, 0.015, col, mat, segs=segs)


# --------------------------------------------------------------------
#  ПАРАМЕТРЫ СТИЛЕЙ САМОЛЁТОВ
# --------------------------------------------------------------------

JET_STYLES = {
    "su57": dict(span=1.30, rx=0.50, tx=-0.80, rc=1.55, tc=0.42, twin=1, ttail=1, canard=0,
                 tailcant=0.55, nose=2.35, tailx=-2.0, fat=1.08, wingy=-0.04),
    "f22": dict(span=1.28, rx=0.32, tx=-0.92, rc=1.72, tc=0.50, twin=1, ttail=1, canard=0,
                tailcant=0.45, nose=2.3, tailx=-2.0, fat=1.06, wingy=-0.02),
    "mig29": dict(span=1.20, rx=0.15, tx=-0.72, rc=1.30, tc=0.34, twin=1, ttail=1, canard=0,
                  tailcant=0.22, nose=2.3, tailx=-2.0, fat=0.96, wingy=0.02),
    "f35": dict(span=1.16, rx=0.22, tx=-0.78, rc=1.5, tc=0.40, twin=0, ttail=0, canard=0,
                tailcant=0.0, nose=2.3, tailx=-2.0, fat=1.02, wingy=-0.02),
    "su35": dict(span=1.32, rx=0.10, tx=-0.82, rc=1.48, tc=0.40, twin=1, ttail=1, canard=0,
                 tailcant=0.40, nose=2.35, tailx=-2.0, fat=1.02, wingy=0.0),
    "su30": dict(span=1.34, rx=0.15, tx=-0.82, rc=1.50, tc=0.42, twin=1, ttail=1, canard=1,
                 tailcant=0.40, nose=2.3, tailx=-2.0, fat=1.0, wingy=0.0),
    "f15": dict(span=1.30, rx=0.22, tx=-0.78, rc=1.55, tc=0.42, twin=1, ttail=1, canard=0,
                tailcant=0.12, nose=2.3, tailx=-2.0, fat=1.06, wingy=0.0),
    "fa18": dict(span=1.18, rx=0.05, tx=-0.68, rc=1.30, tc=0.42, twin=1, ttail=1, canard=0,
                 tailcant=0.55, nose=2.25, tailx=-1.95, fat=0.98, wingy=0.0),
    "typhoon": dict(span=1.12, rx=0.62, tx=-0.92, rc=1.85, tc=0.22, twin=1, ttail=0, canard=1,
                    tailcant=0.0, nose=2.25, tailx=-1.95, fat=0.95, wingy=0.02),
    "rafale": dict(span=1.10, rx=0.58, tx=-0.88, rc=1.72, tc=0.20, twin=1, ttail=0, canard=1,
                   tailcant=0.0, nose=2.25, tailx=-1.95, fat=0.94, wingy=0.03),
    "j20": dict(span=1.28, rx=0.68, tx=-0.88, rc=1.88, tc=0.24, twin=1, ttail=1, canard=1,
                tailcant=0.55, nose=2.4, tailx=-2.05, fat=1.08, wingy=0.0),
    "f16": dict(span=1.06, rx=0.12, tx=-0.72, rc=1.30, tc=0.30, twin=0, ttail=0, canard=0,
                tailcant=0.0, nose=2.25, tailx=-1.95, fat=0.96, wingy=0.02),
    "mig31": dict(span=1.24, rx=0.08, tx=-0.72, rc=1.50, tc=0.38, twin=1, ttail=1, canard=0,
                  tailcant=0.16, nose=2.4, tailx=-2.05, fat=1.0, wingy=0.0),
    "f14": dict(span=1.36, rx=0.05, tx=-0.62, rc=1.60, tc=0.46, twin=1, ttail=1, canard=0,
                tailcant=0.38, nose=2.3, tailx=-2.0, fat=1.04, wingy=0.0),
    "gripen": dict(span=1.0, rx=0.52, tx=-0.82, rc=1.58, tc=0.20, twin=0, ttail=0, canard=1,
                   tailcant=0.0, nose=2.2, tailx=-1.9, fat=0.92, wingy=0.03),
    "su34": dict(span=1.30, rx=0.22, tx=-0.78, rc=1.52, tc=0.42, twin=1, ttail=1, canard=1,
                 tailcant=0.22, nose=2.35, tailx=-2.0, fat=1.1, wingy=0.0),
}
JET_STYLES["su57"] = dict(JET_STYLES["su57"], canard=1)
JET_STYLES["f22"] = dict(JET_STYLES["f22"])


def _build_jet(style="su35", colors=None, length_scale=1.0):
    """Собирает 3D-модель истребителя. Нос смотрит в +X, вверх +Y, размах по Z."""
    colors = colors or {}
    p = JET_STYLES.get(style, JET_STYLES["su35"])
    body = _lin_col(colors.get("body", (140, 156, 172)))
    wingc = _lin_col(colors.get("wing", (100, 116, 134)))
    dark = _lin_col(colors.get("dark", (46, 54, 66)))
    accent = _lin_col(colors.get("accent", (255, 120, 90)))
    glass = _lin_col(colors.get("glass", (130, 224, 248)))
    mb = MeshBuilder()

    mat_skin = (0.62, 0.34, 0.0, 0.0)
    mat_wing = (0.55, 0.42, 0.0, 0.0)
    mat_dark = (0.72, 0.40, 0.0, 0.0)
    mat_engine = (0.88, 0.26, 0.0, 0.0)
    mat_glass = (0.92, 0.045, 0.14, 0.0)
    mat_accent = (0.58, 0.30, 0.20, 0.0)
    mat_burn = (0.0, 0.9, 1.6, 0.0)

    nx = p["nose"]
    fat = p["fat"]
    # ---- фюзеляж ----
    secs = [
        (nx, 0.0, 0.0, 0.025, 0.025, dark),
        (nx - 0.18, 0.0, 0.0, 0.12, 0.13, dark),
        (nx - 0.55, -0.01, 0.0, 0.24 * fat, 0.26 * fat, body),
        (nx - 1.05, 0.0, 0.0, 0.36 * fat, 0.40 * fat, body),
        (nx - 1.55, 0.02, 0.0, 0.46 * fat, 0.52 * fat, body),
        (0.25, 0.02, 0.0, 0.50 * fat, 0.58 * fat, body),
        (-0.45, 0.0, 0.0, 0.50 * fat, 0.56 * fat, body),
        (-1.05, 0.0, 0.0, 0.44 * fat, 0.48 * fat, body),
        (-1.55, 0.0, 0.0, 0.38, 0.42, body),
        (p["tailx"] + 0.25, 0.0, 0.0, 0.30, 0.34, dark),
    ]
    mb.loft(secs, body, mat_skin, segs=20)

    # ---- фонарь кабины ----
    canopy_x = nx - 1.0
    mb.loft([
        (canopy_x + 0.42, 0.16, 0.0, 0.02, 0.03, glass),
        (canopy_x + 0.24, 0.25, 0.0, 0.15, 0.17, glass),
        (canopy_x - 0.08, 0.30, 0.0, 0.19, 0.21, glass),
        (canopy_x - 0.38, 0.27, 0.0, 0.14, 0.17, glass),
        (canopy_x - 0.55, 0.20, 0.0, 0.02, 0.03, glass),
    ], glass, mat_glass, segs=14)
    # рама фонаря
    mb.box(canopy_x - 0.10, 0.47, 0.0, 0.07, 0.03, 0.36, dark, mat_dark)

    # ---- воздухозаборники ----
    if p["twin"]:
        for z in (-0.40, 0.40):
            mb.loft([
                (0.35, -0.24, z * 0.92, 0.16, 0.15, body),
                (-0.5, -0.26, z, 0.18, 0.16, dark),
                (-1.1, -0.20, z * 0.95, 0.14, 0.12, dark),
            ], dark, mat_dark, segs=10)
    else:
        mb.loft([
            (0.55, -0.30, 0.0, 0.17, 0.28, body),
            (-0.35, -0.32, 0.0, 0.19, 0.30, dark),
            (-0.95, -0.24, 0.0, 0.12, 0.20, dark),
        ], dark, mat_dark, segs=12)

    # ---- двигатели и сопла ----
    if p["twin"]:
        eng_z = (-0.31, 0.31)
        for z in eng_z:
            mb.cylinder((-1.05, 0.0, z), (p["tailx"] - 0.02, 0.0, z), 0.27, 0.23,
                        dark, mat_engine, segs=16)
            # внешняя кромка сопла
            mb.cylinder((p["tailx"] - 0.02, 0.0, z), (p["tailx"] - 0.20, 0.0, z),
                        0.24, 0.20, accent, mat_accent, segs=16,
                        col2=dark, mat2=mat_engine)
            # раскалённая внутренняя часть
            mb.cylinder((p["tailx"] - 0.17, 0.0, z), (p["tailx"] - 0.205, 0.0, z),
                        0.165, 0.13, (1.0, 0.45, 0.12, 1.0), mat_burn, segs=14)
    else:
        mb.cylinder((-1.05, 0.0, 0.0), (p["tailx"] - 0.02, 0.0, 0.0), 0.31, 0.26,
                    dark, mat_engine, segs=18)
        mb.cylinder((p["tailx"] - 0.02, 0.0, 0.0), (p["tailx"] - 0.20, 0.0, 0.0),
                    0.27, 0.22, accent, mat_accent, segs=18, col2=dark, mat2=mat_engine)
        mb.cylinder((p["tailx"] - 0.17, 0.0, 0.0), (p["tailx"] - 0.205, 0.0, 0.0),
                    0.19, 0.15, (1.0, 0.45, 0.12, 1.0), mat_burn, segs=14)

    # ---- крылья ----
    wy = p["wingy"]
    rx, tx, rc, tc, span = p["rx"], p["tx"], p["rc"], p["tc"], p["span"]
    for s in (-1.0, 1.0):
        root_le = (rx, wy, 0.36 * s)
        root_te = (rx - rc, wy, 0.36 * s)
        tip_le = (tx, wy - 0.05, span * s)
        tip_te = (tx - tc, wy - 0.05, span * s)
        mb.slab((root_le, root_te, tip_te, tip_le), 0.085,
                wingc, mat_wing, top_col=_mixcol(wingc, body, 0.35))
        # законцовка/пилон с ракетой
        mb.cylinder((tip_le[0] + 0.12, tip_le[1] - 0.09, tip_le[2]),
                    (tip_te[0] - 0.55, tip_te[1] - 0.09, tip_te[2]),
                    0.042, 0.042, accent, mat_accent, segs=8)
        mb.cone((tip_le[0] + 0.12, tip_le[1] - 0.09, tip_le[2]),
                (tip_le[0] + 0.34, tip_le[1] - 0.09, tip_le[2]), 0.042,
                accent, mat_accent, segs=8)
        # яркая полоса на крыле
        mb.slab(((rx - 0.12, wy + 0.052, 0.42 * s),
                 (rx - 0.22, wy + 0.052, 0.42 * s),
                 (rx - 0.22, wy + 0.052, 0.92 * s),
                 (rx - 0.12, wy + 0.052, 0.92 * s)), 0.012, accent, mat_accent)

    # ---- подкрыльевые пилоны ----
    for s in (-1.0, 1.0):
        for fz, fx in ((0.72, 0.05), (0.95, -0.15)):
            if fz > span - 0.1:
                continue
            mb.box(fx - 0.15, wy - 0.10, fz * s, 0.42, 0.055, 0.05, dark, mat_dark)
            mb.cylinder((fx + 0.45, wy - 0.17, fz * s), (fx - 0.55, wy - 0.17, fz * s),
                        0.036, 0.036, wingc, mat_accent, segs=7)
            mb.cone((fx + 0.45, wy - 0.17, fz * s), (fx + 0.68, wy - 0.17, fz * s),
                    0.036, accent, mat_accent, segs=7)

    # ---- кили ----
    if p["ttail"]:
        cant = p["tailcant"]
        for s in (-1.0, 1.0):
            zr = 0.36 * s
            zt = (0.36 + cant * 0.55) * s
            mb.slab(((-1.10, 0.36, zr), (-1.82, 0.36, zr),
                     (-2.02, 1.34, zt), (-1.56, 1.34, zt)),
                    0.075, wingc, mat_wing, top_col=_mixcol(wingc, dark, 0.25))
            # цветной гребень на киле
            mb.slab(((-1.62, 0.86, zr + (zt - zr) * 0.48),
                     (-1.86, 0.86, zr + (zt - zr) * 0.48),
                     (-1.94, 1.20, zr + (zt - zr) * 0.86),
                     (-1.74, 1.20, zr + (zt - zr) * 0.86)),
                    0.085, accent, mat_accent)
    else:
        mb.slab(((-1.18, 0.34, 0.0), (-1.88, 0.34, 0.0),
                 (-2.02, 1.38, 0.0), (-1.58, 1.38, 0.0)),
                0.085, wingc, mat_wing, top_col=_mixcol(wingc, dark, 0.25))
        mb.slab(((-1.64, 0.80, 0.0), (-1.86, 0.80, 0.0),
                 (-1.94, 1.24, 0.0), (-1.74, 1.24, 0.0)),
                0.095, accent, mat_accent)

    # ---- передние крылышки (ПГО) ----
    if p["canard"]:
        for s in (-1.0, 1.0):
            mb.slab(((1.08, 0.05, 0.34 * s), (0.62, 0.05, 0.34 * s),
                     (0.40, 0.0, 0.72 * s), (0.74, 0.0, 0.72 * s)),
                    0.055, wingc, mat_wing)

    # ---- руль направления / гребни на фюзеляже ----
    if p["twin"]:
        mb.box(-1.35, 0.46, 0.0, 0.75, 0.10, 0.42, body, mat_skin)

    return mb.buf


def _build_bomber(body_rgb, accent_rgb, engines=4, span=3.1, length=6.2, awacs=False,
                  gunship=False, prop=False):
    """Тяжёлый бомбардировщик/ганшип/ДРЛО для боссов и космических bombardier'ов."""
    body = _lin_col(body_rgb)
    accent = _lin_col(accent_rgb)
    dark = _shade(body, 0.38)
    glass = _lin_col((130, 210, 240))
    mat_skin = (0.66, 0.36, 0.0, 0.0)
    mat_wing = (0.58, 0.44, 0.0, 0.0)
    mat_dark = (0.75, 0.38, 0.0, 0.0)
    mat_engine = (0.86, 0.28, 0.0, 0.0)
    mat_glass = (0.92, 0.05, 0.15, 0.0)
    mat_accent = (0.6, 0.3, 0.25, 0.0)
    mat_burn = (0.0, 0.85, 1.7, 0.0)
    nx = length * 0.5
    R = 0.48 if not gunship else 0.62
    mb = MeshBuilder()
    secs = [
        (nx, 0.0, 0.0, 0.04, 0.05, dark),
        (nx - 0.3, -0.02, 0.0, 0.24, 0.26, body),
        (nx - 0.9, 0.0, 0.0, 0.40, 0.42, body),
        (nx - 1.6, 0.02, 0.0, R * 0.95, R * 0.92, body),
        (0.2, 0.02, 0.0, R, R * 0.9, body),
        (-1.4, 0.02, 0.0, R, R * 0.9, body),
        (-2.1, 0.04, 0.0, R * 0.94, R * 0.8, body),
        (nx - 0.25 - length * 0.22, 0.10, 0.0, R * 0.55, R * 0.45, body),
        (-nx + 0.3, 0.16, 0.0, 0.14, 0.20, dark),
    ]
    mb.loft(secs, body, mat_skin, segs=22)
    # кабина
    mb.loft([
        (nx - 0.55, 0.24, 0.0, 0.03, 0.14, glass),
        (nx - 0.85, 0.34, 0.0, 0.16, 0.27, glass),
        (nx - 1.35, 0.30, 0.0, 0.17, 0.30, glass),
        (nx - 1.55, 0.24, 0.0, 0.03, 0.15, glass),
    ], glass, mat_glass, segs=14)

    # центроплан / крыло
    wy = -0.10
    root_le = (1.0 if not gunship else 1.2, wy, R * 0.45)
    root_te = (root_le[0] - 3.5, wy, R * 0.45)
    tip_le = (-0.9, wy - 0.08, span)
    tip_te = (-2.0, wy - 0.08, span)
    for s in (-1.0, 1.0):
        mb.slab(((root_le[0], wy, root_le[2] * s), (root_te[0], wy, root_te[2] * s),
                 (tip_te[0], tip_te[1], tip_te[2] * s), (tip_le[0], tip_le[1], tip_le[2] * s)),
                0.14, _mixcol(body, dark, 0.25), mat_wing, top_col=body)
    # двигатели
    if engines == 4:
        zs = (0.95, 1.95) if span > 2.6 else (0.85, 1.65)
        for s in (-1.0, 1.0):
            for zi in zs:
                z = zi * s
                mb.cylinder((0.55, -0.28, z), (-1.55, -0.22, z), 0.34, 0.27,
                            dark, mat_engine, segs=14)
                mb.cylinder((0.95, -0.30, z), (0.35, -0.28, z), 0.30, 0.36,
                            body, mat_skin, segs=14)
                mb.cylinder((-1.55, -0.22, z), (-1.78, -0.21, z), 0.29, 0.24,
                            accent, mat_accent, segs=14, col2=dark, mat2=mat_engine)
                mb.cylinder((-1.75, -0.215, z), (-1.80, -0.21, z), 0.20, 0.16,
                            (1.0, 0.42, 0.10, 1.0), mat_burn, segs=12)
    else:
        for s in (-1.0, 1.0):
            z = 0.45 * s
            mb.cylinder((0.4, -0.25, z), (-1.5, -0.2, z), 0.28, 0.24,
                        dark, mat_engine, segs=14)

    # киль
    mb.slab(((-1.8, 0.42, 0.0), (-2.8, 0.48, 0.0), (-3.05, 1.65, 0.0), (-2.35, 1.65, 0.0)),
            0.12, body, mat_wing, top_col=_mixcol(body, dark, 0.3))
    mb.slab(((-2.42, 0.95, 0.0), (-2.76, 0.98, 0.0), (-2.90, 1.45, 0.0), (-2.62, 1.45, 0.0)),
            0.135, accent, mat_accent)
    # горизонтальный стабилизатор
    for s in (-1.0, 1.0):
        mb.slab(((-2.2, 0.25, 0.2 * s), (-3.05, 0.25, 0.2 * s),
                 (-3.15, 0.28, 1.05 * s), (-2.6, 0.28, 1.05 * s)),
                0.075, body, mat_wing)

    if awacs:
        # вращающийся обтекатель РЛС на пилонах
        mb.box(-0.4, 0.62, 0.0, 1.6, 0.28, 0.22, dark, mat_dark)
        mb.box(-0.4, 0.86, 0.0, 0.5, 0.22, 0.16, dark, mat_dark)
        mb.cylinder((-1.25, 1.18, 0.0), (0.45, 1.18, 0.0), 0.52, 0.52,
                    body, mat_skin, segs=22)
        mb.cylinder((-1.27, 1.18, 0.0), (-1.25, 1.18, 0.0), 0.53, 0.53,
                    accent, mat_accent, segs=22)
        mb.cylinder((0.45, 1.18, 0.0), (0.47, 1.18, 0.0), 0.53, 0.53,
                    dark, mat_dark, segs=22)
    if gunship:
        # пушки и сенсоры по левому борту
        for gx in (0.6, 0.0, -0.6):
            mb.cylinder((gx, -0.18, -0.55), (gx, -0.18, -1.15), 0.055, 0.045,
                        dark, mat_dark, segs=8)
        mb.ellipsoid(nx - 0.95, -0.45, 0.0, 0.42, 0.34, 0.42, dark, mat_skin, 14, 8)
        mb.box(nx - 0.95, -0.45, -0.35, 0.3, 0.24, 0.22, glass, mat_glass)
    return mb.buf


def _build_flying_wing(color_rgb, accent_rgb):
    """B-2 Spirit: летающее крыло с изломом задней кромки."""
    body = _lin_col(color_rgb)
    accent = _lin_col(accent_rgb)
    dark = _shade(body, 0.34)
    mb = MeshBuilder()
    mat = (0.55, 0.40, 0.0, 0.0)
    # верхняя поверхность из нескольких панелей (треугольники/квадраты)
    L = 3.6  # полуразмах
    pts = [
        (0.0, 0.0, 3.9),     # нос
        (0.55, 0.0, 1.6),
        (0.95, 0.0, 0.42),
        (-0.85, 0.0, 0.42),
        (-0.72, 0.0, 1.75),
        (-0.20, 0.0, 3.9),   # задняя точка ("хвост-зубец")
    ]
    # проще: два больших треугольных крыла + центральный зуб
    for s in (-1.0, 1.0):
        a = (0.0, 0.0, 0.5 * s)
        b = (-0.95, 0.0, 0.42 * s)
        c = (-0.10, 0.0, 3.95 * s)
        mb.slab((a, b, c, (0.15, 0.0, 2.0 * s)), 0.22, body, mat,
                top_col=_mixcol(body, dark, 0.12))
        # двигательные горбы
        mb.loft([(0.3, 0.10, 0.9 * s, 0.02, 0.02, dark),
                 (0.0, 0.18, 0.9 * s, 0.14, 0.20, dark),
                 (-0.55, 0.20, 0.9 * s, 0.16, 0.22, dark),
                 (-0.82, 0.16, 0.9 * s, 0.10, 0.16, dark)], dark, mat, segs=10)
    # кабина
    mb.ellipsoid(0.75, 0.20, 0.0, 0.55, 0.16, 0.38, _lin_col((120, 180, 220)),
                 (0.9, 0.07, 0.15, 0.0), 12, 6)
    # центральный зуб сзади
    mb.slab(((-0.95, 0.0, 0.42), (-0.95, 0.0, -0.42),
             (-1.35, 0.0, -0.30), (-1.35, 0.0, 0.30)), 0.20, dark, mat)
    return mb.buf


def _build_stealth(color_rgb, accent_rgb):
    """F-117: гранёный чёрный стелс."""
    body = _lin_col(color_rgb)
    accent = _lin_col(accent_rgb)
    dark = _shade(body, 0.45)
    mb = MeshBuilder()
    mat = (0.48, 0.46, 0.0, 0.0)
    # грани: пирамидальные плоскости
    nose = (2.4, 0.0, 0.0)
    for s in (-1.0, 1.0):
        # верхние панели
        mb.slab(((nose[0], 0.05, 0.0), (-2.0, 0.05, 0.55 * s), (-1.0, 0.05, 1.5 * s),
                 (0.8, 0.05, 0.60 * s)), 0.16, body, mat, top_col=body)
        mb.slab(((-2.0, 0.05, 0.55 * s), (-2.2, 0.05, 0.2 * s), (-2.0, 0.05, 0.0),
                 (-1.0, 0.05, 1.5 * s)), 0.14, dark, mat)
        # кили V-образные
        mb.slab(((-1.15, 0.12, 0.55 * s), (-2.0, 0.12, 0.6 * s),
                 (-2.15, 0.95, 1.05 * s), (-1.6, 0.95, 0.95 * s)),
                0.08, dark, mat)
    # центральный фюзеляж-клин
    mb.slab(((2.4, 0.05, 0.0), (-2.2, 0.05, 0.0), (-2.1, 0.55, 0.0), (0.9, 0.42, 0.0)),
            0.62, body, mat, top_col=body)
    # кабина
    mb.ellipsoid(0.9, 0.42, 0.0, 0.48, 0.13, 0.26, _lin_col((120, 160, 190)),
                 (0.9, 0.07, 0.12, 0.0), 10, 6)
    # решётки и акценты
    for s in (-1.0, 1.0):
        mb.box(-0.2, 0.38, 0.28 * s, 0.9, 0.03, 0.22, dark, mat)
        mb.box(-1.9, 0.02, 0.42 * s, 0.35, 0.16, 0.34, (0.02, 0.02, 0.02, 1.0), mat)
    return mb.buf


def _build_ship(key, colors):
    """3D-модель боевого корабля. Нос смотрит в -X (корабль идёт навстречу),
    якорь модели — ватерлиния по центру."""
    hull = _lin_col(colors.get("hull", (84, 96, 106)))
    deck = _lin_col(colors.get("deck", (58, 70, 80)))
    sup = _lin_col(colors.get("super", (132, 142, 152)))
    dark = _lin_col(colors.get("dark", (24, 30, 38)))
    accent = _lin_col(colors.get("accent", (240, 84, 70)))
    glass = _lin_col(colors.get("glass", (130, 214, 236)))
    mat_hull = (0.45, 0.50, 0.0, 0.0)
    mat_metal = (0.60, 0.38, 0.0, 0.0)
    mat_dark = (0.55, 0.55, 0.0, 0.0)
    mat_glass = (0.9, 0.06, 0.22, 0.0)
    mat_accent = (0.5, 0.32, 0.25, 0.0)
    mb = MeshBuilder()
    if key == "boat":
        L = 3.2; W = 0.72; H = 0.55
    elif key == "corvette":
        L = 4.2; W = 0.86; H = 0.66
    else:
        L = 5.4; W = 1.0; H = 0.74
    # корпус: набор сечений вдоль X (нос -X)
    secs = [
        (-L * 0.52, 0.05, 0.0, 0.02, 0.04, hull),
        (-L * 0.42, 0.0, 0.0, H * 0.30, W * 0.36, hull),
        (-L * 0.22, -0.02, 0.0, H * 0.45, W * 0.5, hull),
        (0.0, -0.03, 0.0, H * 0.50, W * 0.5, hull),
        (L * 0.32, -0.02, 0.0, H * 0.50, W * 0.46, hull),
        (L * 0.50, 0.0, 0.0, H * 0.44, W * 0.40, deck),
    ]
    mb.loft(secs, hull, mat_hull, segs=14)
    # палуба
    mb.box(L * 0.02, H * 0.42, 0.0, L * 0.92, 0.08, W * 0.80, deck,
           (0.5, 0.6, 0.0, 0.0), top_col=_shade(deck, 1.15))
    # ватерлиния
    mb.box(L * 0.02, -H * 0.02, 0.0, L * 0.96, 0.05, W * 0.94, accent, mat_accent)
    # надстройка
    if key == "boat":
        mb.box(-0.25, H * 0.62, 0.0, 0.95, 0.34, 0.52, sup, mat_metal)
        mb.box(-0.38, H * 0.92, 0.0, 0.42, 0.26, 0.38, sup, mat_metal, top_col=_shade(sup, 1.2))
        mb.box(-0.38, H * 1.00, 0.0, 0.46, 0.07, 0.42, glass, mat_glass)
        mb.box(-0.1, H * 1.05, 0.0, 0.06, 0.5, 0.06, dark, mat_dark)
        mb.cylinder((0.75, H * 0.50, 0.0), (1.35, H * 0.50, 0.0), 0.20, 0.16, sup, mat_metal, segs=10)
        mb.box(0.2, H * 0.55, 0.0, 0.55, 0.14, 0.42, accent, mat_accent)
        for s in (-1, 1):
            mb.cylinder((-0.1, H * 0.52, 0.36 * s), (0.5, H * 0.58, 0.36 * s), 0.065, 0.065,
                        dark, mat_dark, segs=8)
            mb.cone((0.5, H * 0.58, 0.36 * s), (0.72, H * 0.60, 0.36 * s), 0.065, accent, mat_accent, 8)
    else:
        # мостик и надстройка
        mb.box(-L * 0.06, H * 0.65, 0.0, L * 0.34, H * 0.38, W * 0.52, sup, mat_metal)
        mb.box(-L * 0.08, H * 0.92, 0.0, L * 0.18, H * 0.24, W * 0.40, sup, mat_metal, top_col=_shade(sup, 1.2))
        mb.box(-L * 0.08, H * 1.00, 0.0, L * 0.19, 0.07, W * 0.43, glass, mat_glass)
        mb.box(-L * 0.14, H * 1.22, 0.0, 0.06, H * 0.62, 0.06, dark, mat_dark)
        mb.box(-L * 0.14, H * 1.32, 0.0, 0.42, 0.04, 0.04, dark, mat_dark)
        mb.box(-L * 0.14, H * 1.12, 0.0, 0.30, 0.03, 0.03, dark, mat_dark)
        # труба
        mb.loft([(-L * 0.02, H * 0.70, 0.0, H * 0.22, W * 0.16, dark),
                 (-L * 0.04, H * 1.02, 0.0, H * 0.20, W * 0.14, dark),
                 (-L * 0.05, H * 1.18, 0.0, H * 0.17, W * 0.12, dark)], dark, mat_dark, segs=10)
        # носовая артустановка
        mb.box(-L * 0.30, H * 0.52, 0.0, 0.44, 0.20, 0.36, sup, mat_metal)
        for s in (-1, 1):
            mb.cylinder((-L * 0.30, H * 0.54, 0.10 * s), (-L * 0.50, H * 0.56, 0.10 * s),
                        0.035, 0.03, dark, mat_dark, 8)
        # кормовая установка / вертолётная площадка
        mb.box(L * 0.34, H * 0.50, 0.0, L * 0.20, 0.10, W * 0.42, deck, mat_hull)
        mb.box(L * 0.34, H * 0.58, 0.0, 0.05, 0.03, W * 0.34, accent, mat_accent)
        # ракетные контейнеры по бортам
        for s in (-1, 1):
            for k in (-1, 1):
                mb.cylinder((0.3 + k * 0.15, H * 0.58, W * 0.38 * s),
                            (0.95 + k * 0.15, H * 0.64, W * 0.38 * s), 0.07, 0.07,
                            accent, mat_accent, segs=8)
                mb.cone((0.95 + k * 0.15, H * 0.64, W * 0.38 * s),
                        (1.18 + k * 0.15, H * 0.66, W * 0.38 * s), 0.07, accent, mat_accent, 8)
        if key == "destroyer":
            mb.box(L * 0.14, H * 0.72, 0.0, L * 0.14, H * 0.30, W * 0.34, sup, mat_metal)
            mb.box(L * 0.14, H * 0.96, 0.0, L * 0.10, 0.06, W * 0.30, glass, mat_glass)
    return mb.buf


def _build_asteroid(seed=1):
    rng = random.Random(seed)
    base = _lin_col((124, 106, 92))
    dark = _shade(base, 0.5)
    mb = MeshBuilder()
    segs, rings = 14, 9
    rx = 1.0 + rng.uniform(-0.2, 0.2)
    ry = 0.85 + rng.uniform(-0.15, 0.15)
    rz = 0.9 + rng.uniform(-0.2, 0.2)
    jitter = [0.72 + rng.random() * 0.55 for _ in range(segs * (rings + 1))]
    def pt(i, j):
        t = math.pi * i / rings
        p = TAU * j / segs
        k = jitter[(i * segs + j) % len(jitter)]
        return (rx * math.sin(t) * math.cos(p) * k,
                ry * math.cos(t) * k,
                rz * math.sin(t) * math.sin(p) * k)
    for i in range(rings):
        for j in range(segs):
            a = pt(i, j); b = pt(i, j + 1); c = pt(i + 1, j + 1); d = pt(i + 1, j)
            shade = 0.72 + 0.28 * ((j * 7 + i * 3) % 5) / 4.0
            col = _mixcol(dark, base, shade)
            mb.tri(a, b, c, col, (0.05, 0.86, 0.0, 0.0))
            mb.tri(a, c, d, col, (0.05, 0.86, 0.0, 0.0))
    return mb.buf


def _build_kamikaze():
    mb = MeshBuilder()
    body = _lin_col((168, 76, 60))
    dark = _lin_col((48, 36, 40))
    glow = _lin_col((255, 150, 60))
    mat = (0.6, 0.35, 0.0, 0.0)
    mb.loft([
        (1.25, 0.0, 0.0, 0.02, 0.02, glow),
        (0.85, 0.0, 0.0, 0.16, 0.18, dark),
        (0.15, 0.0, 0.0, 0.28, 0.32, body),
        (-0.65, 0.0, 0.0, 0.24, 0.28, body),
        (-1.05, 0.0, 0.0, 0.14, 0.16, dark),
    ], body, mat, segs=12)
    for s in (-1, 1):
        mb.slab(((0.45, 0.0, 0.22 * s), (-0.55, 0.0, 0.22 * s),
                 (-0.85, 0.08, 0.95 * s), (-0.35, 0.08, 0.95 * s)), 0.07, body, mat,
                top_col=dark)
        mb.slab(((-0.55, 0.16, 0.18 * s), (-1.0, 0.2, 0.18 * s),
                 (-1.05, 0.7, 0.3 * s), (-0.75, 0.7, 0.3 * s)), 0.05, dark, mat)
    mb.ellipsoid(0.55, 0.18, 0.0, 0.30, 0.11, 0.16, glow, (0.4, 0.1, 1.8, 0.0), 10, 6)
    # шипы-инициаторы
    mb.cone((0.15, 0.35, 0.0), (0.15, 0.95, 0.0), 0.12, glow, (0.3, 0.2, 2.0, 0.0), 8)
    return mb.buf


def _build_shield_drone():
    mb = MeshBuilder()
    body = _lin_col((86, 110, 140))
    dark = _lin_col((32, 44, 62))
    accent = _lin_col((96, 224, 255))
    mb.ellipsoid(0.0, 0.0, 0.0, 0.66, 0.54, 0.56, body, (0.75, 0.24, 0.0, 0.0), 18, 10)
    mb.ellipsoid(0.0, 0.0, 0.0, 0.36, 0.30, 0.52, dark, (0.6, 0.3, 0.0, 0.0), 14, 8)
    mb.torus(0.0, 0.0, 0.0, 0.92, 0.085, accent, (0.85, 0.14, 0.9, 0.0), 32, 8, "z")
    mb.torus(0.0, 0.0, 0.0, 0.92, 0.04, _lin_col((255, 255, 255)), (0.2, 0.2, 1.5, 0.0), 32, 6, "z")
    for k in range(4):
        a = TAU * k / 4 + 0.4
        mb.ellipsoid(0.86 * math.cos(a), 0.86 * math.sin(a), 0.1, 0.16, 0.16, 0.16,
                     accent, (0.3, 0.2, 1.4, 0.0), 8, 5)
    return mb.buf


def _build_boss_mine():
    mb = MeshBuilder()
    body = _lin_col((90, 70, 88))
    dark = _lin_col((38, 28, 42))
    glow = _lin_col((255, 90, 120))
    mb.ellipsoid(0.0, 0.0, 0.0, 0.85, 0.85, 0.85, body, (0.65, 0.32, 0.0, 0.0), 18, 10)
    rng = random.Random(77)
    for k in range(14):
        a = TAU * k / 14 * 1.7 + 0.2
        lat = -0.9 + 1.8 * ((k * 0.618) % 1.0)
        cy = math.sin(lat)
        rr = math.cos(lat)
        n = (rr * math.cos(a), cy, rr * math.sin(a))
        base = _vmul(n, 0.72)
        tip = _vmul(n, 1.42)
        mb.cone(base, tip, 0.17, dark if k % 3 else glow,
                (0.55, 0.35, 0.1, 0.0) if k % 3 else (0.2, 0.2, 1.4, 0.0), 8)
    mb.torus(0.0, 0.0, 0.0, 1.25, 0.06, glow, (0.2, 0.2, 1.6, 0.0), 30, 6, "x")
    mb.torus(0.0, 0.0, 0.0, 1.05, 0.045, glow, (0.2, 0.2, 1.4, 0.0), 28, 6, "y")
    # "глаз"
    mb.ellipsoid(0.55, 0.30, 0.68, 0.22, 0.22, 0.10, glow, (0.25, 0.2, 2.4, 0.0), 12, 6)
    return mb.buf


# ====================================================================
#  ПАРАМЕТРЫ СЦЕН
# ====================================================================

SCENE_IDS = {
    "ocean": 0, "desert": 1, "mountains": 2, "city": 3, "arctic": 4,
    "orbit": 5, "winter": 6, "moon": 7, "mars": 8, "nebula": 9,
}

_ENV_TWEAK = {
    0: dict(cloud=0.80, stars=0.0, fog=0.0020, water=((0.004, 0.035, 0.10), (0.016, 0.15, 0.27))),
    1: dict(cloud=0.42, stars=0.0, fog=0.0026),
    2: dict(cloud=0.85, stars=0.0, fog=0.0022),
    3: dict(cloud=0.85, stars=0.30, fog=0.0030),
    4: dict(cloud=0.60, stars=0.0, fog=0.0024, water=((0.010, 0.050, 0.080), (0.085, 0.24, 0.32))),
    5: dict(cloud=0.0, stars=1.0, fog=0.0006),
    6: dict(cloud=0.90, stars=0.0, fog=0.0028),
    7: dict(cloud=0.0, stars=1.0, fog=0.0008),
    8: dict(cloud=0.32, stars=0.10, fog=0.0030),
    9: dict(cloud=0.0, stars=1.0, fog=0.0005),
    10: dict(cloud=0.88, stars=0.22, fog=0.0018,
             water=((0.020, 0.022, 0.050), (0.15, 0.085, 0.085))),
}

FOV_Y = math.radians(50.0)
CAM_PITCH = 0.24
GROUND_Y = -3.0
WATER_SCENES = (0, 4)
SOLID_GROUND_SCENES = (0, 1, 2, 3, 4, 6, 7, 8)


def _jet_key(style, colors):
    def t(k, default):
        v = colors.get(k, default)
        return (int(v[0]), int(v[1]), int(v[2]))
    return ("jet", str(style), t("body", (140, 156, 172)),
            t("wing", (100, 116, 134)), t("dark", (46, 54, 66)),
            t("accent", (255, 120, 90)), t("glass", (130, 224, 248)))


def _mesh_data_for(key):
    kind = key[0]
    if kind == "jet":
        _, style, body, wing, dark, accent, glass = key
        buf = _build_jet(style, {"body": body, "wing": wing, "dark": dark,
                                 "accent": accent, "glass": glass})
        p = JET_STYLES.get(style, JET_STYLES["su35"])
        nozzles = [(-2.38, 0.0, -0.31), (-2.38, 0.0, 0.31)] if p["twin"] else [(-2.38, 0.0, 0.0)]
        return buf, {"len": 4.80, "nozzles": nozzles, "flame": None}
    if kind == "bomber":
        _, body, accent, engines, span10, length10, awacs, gunship = key
        span = span10 / 10.0
        length = length10 / 10.0
        buf = _build_bomber(body, accent, engines=engines, span=span, length=length,
                            awacs=bool(awacs), gunship=bool(gunship))
        nx = length * 0.5
        zs = (0.95, 1.95) if span > 2.6 else (0.85, 1.65)
        nozzles = []
        for s in (-1.0, 1.0):
            for zi in zs:
                nozzles.append((-nx - 2.0, -0.22, zi * s))
        return buf, {"len": length + 0.55, "nozzles": nozzles, "flame": None}
    if kind == "fwing":
        _, body, accent = key
        return _build_flying_wing(body, accent), {"len": 4.75, "nozzles": [(-1.25, 0.16, -0.85), (-1.25, 0.16, 0.85)], "flame": None}
    if kind == "stealth":
        _, body, accent = key
        return _build_stealth(body, accent), {"len": 4.85, "nozzles": [(-1.95, 0.05, -0.3), (-1.95, 0.05, 0.3)], "flame": None}
    if kind == "ship":
        _, skey, variant = key
        colors = {k: tuple(variant[i * 3:i * 3 + 3])
                  for i, k in enumerate(("hull", "deck", "super", "dark", "accent", "glass"))}
        buf = _build_ship(skey, colors)
        L = {"boat": 3.7, "corvette": 4.7, "destroyer": 5.9}.get(skey, 4.0)
        return buf, {"len": L, "nozzles": [], "flame": None}
    if kind == "asteroid":
        return _build_asteroid(key[1]), {"len": 2.15, "nozzles": [], "flame": None}
    if kind == "kamikaze":
        return _build_kamikaze(), {"len": 2.65, "nozzles": [(-1.05, 0.0, 0.0)], "flame": None}
    if kind == "shield":
        return _build_shield_drone(), {"len": 2.15, "nozzles": [], "flame": None}
    if kind == "mine":
        return _build_boss_mine(), {"len": 2.95, "nozzles": [], "flame": None}
    raise KeyError(kind)


class Render3D:
    """OpenGL 3.3 рендерер: HDR-сцена -> bloom -> ACES -> поверхность Pygame."""

    def __init__(self, width=WIDTH, height=HEIGHT):
        self.w = int(width)
        self.h = int(height)
        self.aspect = self.w / float(self.h)
        self.focal = 1.0 / math.tan(FOV_Y * 0.5)
        self.ok = False
        self.error = None
        self.ctx = None
        self._surf = None
        self._surf_id = None
        self._meshes = {}
        self._time = 0.0
        self._gy = GROUND_Y
        self._cp = math.cos(CAM_PITCH)
        self._sp = math.sin(CAM_PITCH)
        self._env = None
        self._init_gl()

    # ------------------------------------------------------------------
    #  ИНИЦИАЛИЗАЦИЯ OPENGL
    # ------------------------------------------------------------------

    def _init_gl(self):
        if moderngl is None:
            self.error = "moderngl not installed"
            return
        try:
            try:
                self.ctx = moderngl.create_standalone_context(require=330)
            except Exception:
                self.ctx = moderngl.create_standalone_context()
        except Exception as exc:  # noqa: BLE001
            self.error = repr(exc)
            return
        try:
            self._setup()
            self.ok = True
        except Exception as exc:  # noqa: BLE001
            self.error = repr(exc)
            self.ok = False
            import traceback
            traceback.print_exc()

    def _prog(self, vs, fs):
        return self.ctx.program(vertex_shader=vs, fragment_shader=fs)

    def _setup(self):
        ctx = self.ctx
        self.prog_sky = self._prog(_FS_VS, _SKY_FS)
        self.prog_ground = self._prog(_FS_VS, _GROUND_FS)
        self.prog_mesh = self._prog(_MESH_VS, _MESH_FS)
        self.prog_glow_vs = self._prog(_PARTICLE_VS, _GLOW_FS)
        self.prog_decal = self._prog(_PARTICLE_VS, _DECAL_FS)
        self.prog_bright = self._prog(_FS_VS, _BRIGHT_FS)
        self.prog_blur = self._prog(_FS_VS, _BLUR_FS)
        self.prog_final = self._prog(_FS_FLIP_VS, _FINAL_FS)

        # ---- полноэкранный квад ----
        quad = array("f", (-1.0, -1.0, 1.0, -1.0, -1.0, 1.0, 1.0, 1.0))
        self.fs_vbo = ctx.buffer(quad.tobytes())
        self.fs_vao = {
            "sky": ctx.vertex_array(self.prog_sky, [(self.fs_vbo, "2f", "in_pos")]),
            "ground": ctx.vertex_array(self.prog_ground, [(self.fs_vbo, "2f", "in_pos")]),
            "bright": ctx.vertex_array(self.prog_bright, [(self.fs_vbo, "2f", "in_pos")]),
            "blur": ctx.vertex_array(self.prog_blur, [(self.fs_vbo, "2f", "in_pos")]),
            "final": ctx.vertex_array(self.prog_final, [(self.fs_vbo, "2f", "in_pos")]),
        }

        # ---- шум ----
        ns = 128
        self.noise_tex = ctx.texture((ns, ns), 4, _noise_rgba(ns))
        self.noise_tex.repeat_x = True
        self.noise_tex.repeat_y = True
        self.noise_tex.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR)
        try:
            self.noise_tex.build_mipmaps()
        except Exception:
            pass
        self.noise_tex.use(0)

        # ---- FBO ----
        w, h = self.w, self.h
        self.scene_tex = ctx.texture((w, h), 4, dtype="f2")
        self.scene_tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
        self.scene_tex.repeat_x = False
        self.scene_tex.repeat_y = False
        self.depth_rb = ctx.depth_renderbuffer((w, h))
        self.scene_fbo = ctx.framebuffer([self.scene_tex], self.depth_rb)

        bw, bh = max(1, w // 2), max(1, h // 2)
        self.bloom_a = ctx.texture((bw, bh), 4, dtype="f2")
        self.bloom_b = ctx.texture((bw, bh), 4, dtype="f2")
        for t in (self.bloom_a, self.bloom_b):
            t.filter = (moderngl.LINEAR, moderngl.LINEAR)
            t.repeat_x = False
            t.repeat_y = False
        self.fbo_a = ctx.framebuffer([self.bloom_a])
        self.fbo_b = ctx.framebuffer([self.bloom_b])

        self.final_tex = ctx.texture((w, h), 4, dtype="f1")
        self.final_fbo = ctx.framebuffer([self.final_tex])

        # ---- динамические буферы ----
        self.glow_vbo = ctx.buffer(reserve=262144)
        self.glow_vao = ctx.vertex_array(
            self.prog_glow_vs, [(self.glow_vbo, "3f 2f 4f", "in_pos", "in_uv", "in_col")])
        self.decal_vbo = ctx.buffer(reserve=131072)
        self.decal_vao = ctx.vertex_array(
            self.prog_decal, [(self.decal_vbo, "3f 2f 4f", "in_pos", "in_uv", "in_col")])

        ctx.disable(moderngl.CULL_FACE)
        ctx.disable(moderngl.DEPTH_TEST)
        ctx.depth_mask = False

    # ------------------------------------------------------------------
    #  ВСПОМОГАТЕЛЬНОЕ
    # ------------------------------------------------------------------

    @staticmethod
    def _set(prog, name, value):
        try:
            prog[name].value = value
        except Exception:
            pass

    def _get_mesh(self, key):
        mesh = self._meshes.get(key)
        if mesh is not None:
            return mesh
        try:
            buf, meta = _mesh_data_for(key)
        except Exception as exc:  # noqa: BLE001
            print("[render3d] mesh error", key, exc)
            self._meshes[key] = None
            return None
        vbo = self.ctx.buffer(buf.tobytes())
        vao = self.ctx.vertex_array(self.prog_mesh, [(vbo, _VERTS_FMT, *_ATTRS)])
        mesh = (vbo, vao, len(buf) // _VERT_FLOATS, meta)
        self._meshes[key] = mesh
        return mesh

    def _world(self, px, py, depth):
        nx = px / self.w * 2.0 - 1.0
        ny = 1.0 - py / self.h * 2.0
        qx = nx * depth * self.aspect / self.focal
        qy = ny * depth / self.focal
        qz = -depth
        wy = self._cp * qy - self._sp * qz
        wz = self._sp * qy + self._cp * qz
        return (qx, wy, wz)

    def _screen_of_ground(self, depth):
        # экранная y-координата точки на плоскости земли для данной глубины
        qy = (self._gy - self._sp * depth) / max(1e-4, self._cp)
        ny = qy * self.focal / depth
        return self.h * 0.5 * (1.0 - ny)

    def _viewproj(self):
        proj = m4_perspective(FOV_Y, self.aspect, 0.08, 260.0)
        return m4_mul(proj, m4_rot_x(-CAM_PITCH))

    def _emit_glow(self, buf, cx, cy, cz, ux, uy, px, py, hl, hh, col, inten):
        r, g, b = col[0] * inten, col[1] * inten, col[2] * inten
        z = cz
        ax, ay = ux * hl, uy * hl
        bx, by = px * hh, py * hh
        pts = (
            (cx - ax - bx, cy - ay - by, z, 0.0, 0.0),
            (cx + ax - bx, cy + ay - by, z, 1.0, 0.0),
            (cx + ax + bx, cy + ay + by, z, 1.0, 1.0),
            (cx - ax - bx, cy - ay - by, z, 0.0, 0.0),
            (cx + ax + bx, cy + ay + by, z, 1.0, 1.0),
            (cx - ax + bx, cy - ay + by, z, 0.0, 1.0),
        )
        for x, y, zz, u, v in pts:
            buf.extend((x, y, zz, u, v, r, g, b, 1.0))

    def _emit_decal(self, buf, cx, cz, hx, hz, alpha):
        gy = self._gy + 0.04
        pts = (
            (cx - hx, gy, cz - hz, 0.0, 0.0),
            (cx + hx, gy, cz - hz, 1.0, 0.0),
            (cx + hx, gy, cz + hz, 1.0, 1.0),
            (cx - hx, gy, cz - hz, 0.0, 0.0),
            (cx + hx, gy, cz + hz, 1.0, 1.0),
            (cx - hx, gy, cz + hz, 0.0, 1.0),
        )
        for x, y, z, u, v in pts:
            buf.extend((x, y, z, u, v, 0.0, 0.0, 0.0, alpha))

    # ------------------------------------------------------------------
    #  ОКРУЖЕНИЕ
    # ------------------------------------------------------------------

    def _env_from_theme(self, theme, altitude=0.0, scroll=0.0, time_ms=0.0):
        scene = theme.get("scene", "ocean")
        sid = SCENE_IDS.get(scene, 0)
        tw = _ENV_TWEAK.get(sid, _ENV_TWEAK[0])
        top = rgb_lin(*theme.get("top", (24, 106, 196)))
        bot = rgb_lin(*theme.get("bottom", (180, 232, 248)))
        sun_rgb = theme.get("sun", (255, 246, 196))
        sl = rgb_lin(*sun_rgb)
        sun_col = (sl[0] * 2.7, sl[1] * 2.7, sl[2] * 2.7)
        haze = (min(2.0, bot[0] * 0.66 + top[0] * 0.14 + sun_col[0] * 0.045),
                min(2.0, bot[1] * 0.66 + top[1] * 0.14 + sun_col[1] * 0.045),
                min(2.0, bot[2] * 0.66 + top[2] * 0.14 + sun_col[2] * 0.045))
        sun_pos = theme.get("sun_pos", (880, 140))
        show_sun = bool(theme.get("show_sun", True))
        sx = (sun_pos[0] / self.w * 2.0 - 1.0) * self.aspect / self.focal
        sy = (1.0 - sun_pos[1] / self.h * 2.0) / self.focal
        if abs(sx) < 1e-3 and abs(sy) < 1e-3:
            sx, sy = 0.42, 0.30
        cp, sp = self._cp, self._sp
        sd = _vnorm((sx, cp * sy - sp * (-1.0), sp * sy + cp * (-1.0)))
        angle = math.radians(clamp(theme.get("sun_radius", 30) * 0.045, 0.5, 3.4))
        sun_cos = math.cos(angle)
        sun_light = _vnorm((sd[0] * 0.8 + 0.10, abs(sd[1]) * 0.35 + 0.50, 0.72))
        # для космических сцен свет чуть холоднее
        if sid in (5, 7, 9):
            sun_col_m = (sl[0] * 1.5, sl[1] * 1.6, sl[2] * 1.9)
        else:
            sun_col_m = (sun_col[0] * 0.78, sun_col[1] * 0.76, sun_col[2] * 0.72)
        rim = (min(1.5, top[0] * 0.8 + sun_col[0] * 0.25),
               min(1.5, top[1] * 0.8 + sun_col[1] * 0.25),
               min(1.5, top[2] * 0.8 + sun_col[2] * 0.25))
        water_a, water_b = tw.get("water", ((0.004, 0.035, 0.10), (0.016, 0.15, 0.27)))
        env = {
            "sky_id": sid, "gnd_id": sid, "sid": sid,
            "top": top, "bot": bot, "sun_col": sun_col, "sun_col_m": sun_col_m,
            "haze": haze, "rim": rim, "sun_dir": sd, "sun_light": sun_light,
            "show_sun": 1.0 if show_sun else 0.0, "sun_cos": sun_cos,
            "cloud": tw["cloud"], "stars": tw["stars"],
            "fog": tw["fog"], "water_a": water_a, "water_b": water_b,
            "ground_col": (bot[0] * 0.4, bot[1] * 0.4, bot[2] * 0.4),
            "alt": clamp(altitude, 0.0, 1.0), "scroll": scroll, "time": time_ms,
            "gy": GROUND_Y, "ground_vis": 1.0,
            "exposure": 1.0, "bloom": 0.60, "tint": (1.0, 1.0, 1.0),
            "vignette": 0.55, "grain": 0.028, "aberration": 0.012,
            "saturation": 1.10, "contrast": 1.045, "fade": 1.0,
        }
        if sid in (5, 7, 9):
            env["ground_vis"] = 0.0 if sid in (5, 9) else 1.0
            env["stars"] = 1.0
        return env

    def _render_env(self, env):
        ctx = self.ctx
        w, h = self.w, self.h
        self.scene_fbo.use()
        ctx.viewport = (0, 0, w, h)
        ctx.depth_mask = True
        ctx.clear(0.0, 0.0, 0.0, 1.0, depth=1.0)
        ctx.disable(moderngl.DEPTH_TEST)
        ctx.depth_mask = False
        ctx.disable(moderngl.BLEND)

        # ---- небо ----
        p = self.prog_sky
        self._set(p, "u_res", (float(w), float(h)))
        self._set(p, "u_time", float(env["time"]))
        self._set(p, "u_scroll", float(env["scroll"]))
        self._set(p, "u_alt", float(env["alt"]))
        self._set(p, "u_focal", float(self.focal))
        self._set(p, "u_pitch", float(CAM_PITCH))
        self._set(p, "u_star_amt", float(env["stars"]))
        self._set(p, "u_cloud_amt", float(env["cloud"]))
        self._set(p, "u_show_sun", float(env["show_sun"]))
        self._set(p, "u_sun_cos", float(env["sun_cos"]))
        self._set(p, "u_scene", int(env["sky_id"]))
        self._set(p, "u_sky_top", env["top"])
        self._set(p, "u_sky_bot", env["bot"])
        self._set(p, "u_sun_col", env["sun_col"])
        self._set(p, "u_sun_dir", env["sun_dir"])
        self._set(p, "u_haze", env["haze"])
        self.noise_tex.use(0)
        self._set(p, "u_noise", 0)
        self.fs_vao["sky"].render(moderngl.TRIANGLE_STRIP)

        # ---- земля/вода ----
        if env["gnd_id"] in SOLID_GROUND_SCENES and env["ground_vis"] > 0.002:
            p = self.prog_ground
            self._set(p, "u_res", (float(w), float(h)))
            self._set(p, "u_focal", float(self.focal))
            self._set(p, "u_cam_z", 0.0)
            self._set(p, "u_plane_y", float(env["gy"]))
            self._set(p, "u_pitch", float(CAM_PITCH))
            self._set(p, "u_time", float(env["time"]))
            self._set(p, "u_scroll", float(env["scroll"]))
            self._set(p, "u_alt", float(env["alt"]))
            self._set(p, "u_vis", float(env["ground_vis"]))
            self._set(p, "u_scene", int(env["gnd_id"]))
            self._set(p, "u_sun_dir", env["sun_light"])
            self._set(p, "u_sun_col", env["sun_col_m"])
            self._set(p, "u_sky_top", env["top"])
            self._set(p, "u_sky_bot", env["bot"])
            self._set(p, "u_haze", env["haze"])
            self._set(p, "u_ground_col", env["ground_col"])
            self._set(p, "u_water_a", env["water_a"])
            self._set(p, "u_water_b", env["water_b"])
            self.noise_tex.use(0)
            self._set(p, "u_noise", 0)
            self.fs_vao["ground"].render(moderngl.TRIANGLE_STRIP)

    # ------------------------------------------------------------------
    #  МОДЕЛИ
    # ------------------------------------------------------------------

    def _set_mesh_globals(self, env, vp):
        p = self.prog_mesh
        self._set(p, "u_viewproj", vp)
        self._set(p, "u_cam", (0.0, 0.0, 0.0))
        self._set(p, "u_sun_dir", env["sun_light"])
        self._set(p, "u_sun_col", env["sun_col_m"])
        self._set(p, "u_sky_top", env["top"])
        self._set(p, "u_sky_bot", env["bot"])
        self._set(p, "u_haze", env["haze"])
        self._set(p, "u_rim_col", env["rim"])
        self._set(p, "u_fog", float(env["fog"]))
        self._set(p, "u_time", float(env["time"]))
        for attr in ("prog_glow_vs", "prog_decal"):
            self._set(getattr(self, attr), "u_viewproj", vp)

    def _entry_matrix(self, e, reflect=False):
        depth = e["depth"]
        wpp = depth / ((self.h * 0.5) * self.focal)
        mesh = self._get_mesh(e["key"])
        if mesh is None:
            return None, None, None
        _vbo, _vao, _count, meta = mesh
        s = e["width"] * wpp / meta["len"]
        pos = self._world(e["px"], e["py"], depth)
        M = m4_mul(m4_translate(pos[0], pos[1], pos[2]),
                   m4_mul(m4_rot_z(e["zroll"]),
                          m4_mul(m4_rot_y(e["yaw"]),
                                 m4_mul(m4_rot_x(e["bank"]),
                                        m4_scale(s, s, s)))))
        if reflect:
            M = m4_mul(m4_scale(1.0, -1.0, 1.0),
                       m4_mul(m4_translate(0.0, -2.0 * self._gy, 0.0), M))
        return M, mesh, s

    def _draw_model(self, e, reflect=False, alpha_mul=1.0, glow_buf=None, decal_buf=None):
        M, mesh, s = self._entry_matrix(e, reflect=reflect)
        if M is None:
            return
        _vbo, vao, count, meta = mesh
        p = self.prog_mesh
        self._set(p, "u_model", M)
        flash = e["flash"]
        if reflect:
            flash *= 0.6
        self._set(p, "u_flash", float(clamp(flash, 0.0, 1.0)))
        self._set(p, "u_alpha", float(clamp(e["alpha"] * alpha_mul, 0.0, 1.0)))
        self._set(p, "u_emissive", float(e["emissive"]))
        self._set(p, "u_glow_boost", float(e["glow_boost"]))
        self._set(p, "u_clip_on", 1.0 if reflect else 0.0)
        self._set(p, "u_clip_y", float(self._gy))
        vao.render(moderngl.TRIANGLES)

        if reflect:
            return
        pos = self._world(e["px"], e["py"], e["depth"])
        # мягкая тень на земле/воде
        if decal_buf is not None and e["shadow"] > 0.0 and not e.get("no_shadow"):
            wpp = e["depth"] / ((self.h * 0.5) * self.focal)
            sw = max(0.25, e["width"] * wpp * 0.48)
            sd = max(0.15, sw * 0.62)
            self._emit_decal(decal_buf, pos[0] + sw * 0.35, pos[2] + 0.2, sw, sd,
                             e["shadow"])
        # факелы двигателей
        if glow_buf is not None and meta.get("nozzles") and e["flame"] > 0.01:
            fl = e["flame"]
            for idx, nz in enumerate(meta["nozzles"]):
                p0 = transform_point(M, nz)
                pback = transform_point(M, (nz[0] - 1.2, nz[1], nz[2]))
                dx = pback[0] - p0[0]
                dy = pback[1] - p0[1]
                L = math.hypot(dx, dy)
                if L < 1e-5:
                    continue
                ux, uy = dx / L, dy / L
                px_, py_ = -uy, ux
                flick = 0.86 + 0.22 * math.sin(self._time * 0.031 + idx * 2.1 + e["px"] * 0.01)
                flen = s * 2.25 * fl * flick
                fh = s * 0.46 * fl
                col = e.get("flame_col") or meta.get("flame") or (1.0, 0.52, 0.20)
                col = (col[0] / 255.0, col[1] / 255.0, col[2] / 255.0)
                col = (col[0] ** 2.2, col[1] ** 2.2, col[2] ** 2.2)
                col = (col[0] * 1.45 + 0.26, col[1] * 1.05 + 0.12, col[2] * 0.85 + 0.05)
                z = p0[2] + 0.02
                self._emit_glow(glow_buf, p0[0] + ux * flen * 0.36, p0[1] + uy * flen * 0.36,
                                z, ux, uy, px_, py_, flen * 0.44, fh, col, 0.62)
                self._emit_glow(glow_buf, p0[0] + ux * flen * 0.09, p0[1] + uy * flen * 0.09,
                                z + 0.01, ux, uy, px_, py_, flen * 0.16, fh * 0.36,
                                (0.82, 0.64, 0.42), 0.95)

    # ------------------------------------------------------------------
    #  ПОСТ-ОБРАБОТКА
    # ------------------------------------------------------------------

    def _post(self, env):
        self._compose(env)
        data = self.final_fbo.read(components=3, alignment=1)
        return pygame.image.frombytes(data, (self.w, self.h), "RGB")

    def _compose(self, env):
        """Bloom, тонмаппинг и цветокоррекция: scene_tex -> final_fbo."""
        ctx = self.ctx
        w, h = self.w, self.h
        bw, bh = self.bloom_a.size
        ctx.disable(moderngl.DEPTH_TEST)
        ctx.depth_mask = False
        ctx.disable(moderngl.BLEND)

        # ---- bright pass ----
        self.fbo_a.use()
        ctx.viewport = (0, 0, bw, bh)
        p = self.prog_bright
        self.scene_tex.use(0)
        self._set(p, "u_tex", 0)
        self._set(p, "u_texel", (1.0 / w, 1.0 / h))
        self.fs_vao["bright"].render(moderngl.TRIANGLE_STRIP)

        # ---- blur x2 ----
        p = self.prog_blur
        self._set(p, "u_tex", 0)
        for _ in range(2):
            # H: A -> B
            self.fbo_b.use()
            ctx.viewport = (0, 0, bw, bh)
            self.bloom_a.use(0)
            self._set(p, "u_dir", (1.15 / bw, 0.0))
            self.fs_vao["blur"].render(moderngl.TRIANGLE_STRIP)
            # V: B -> A
            self.fbo_a.use()
            self.bloom_b.use(0)
            self._set(p, "u_dir", (0.0, 1.15 / bh))
            self.fs_vao["blur"].render(moderngl.TRIANGLE_STRIP)

        # ---- финальная композиция ----
        self.final_fbo.use()
        ctx.viewport = (0, 0, w, h)
        p = self.prog_final
        self.scene_tex.use(0)
        self.bloom_a.use(1)
        self._set(p, "u_scene", 0)
        self._set(p, "u_bloom", 1)
        self._set(p, "u_time", float(env["time"]) * 0.001)
        self._set(p, "u_exposure", float(env["exposure"]))
        self._set(p, "u_bloom_amt", float(env["bloom"]))
        self._set(p, "u_fade", float(env["fade"]))
        self._set(p, "u_tint", env["tint"])
        self._set(p, "u_vignette", float(env["vignette"]))
        self._set(p, "u_grain", float(env["grain"]))
        self._set(p, "u_aberration", float(env["aberration"]))
        self._set(p, "u_saturation", float(env["saturation"]))
        self._set(p, "u_contrast", float(env["contrast"]))
        self.fs_vao["final"].render(moderngl.TRIANGLE_STRIP)

    def _render_scene(self, env, entries):
        ctx = self.ctx
        self._env = env
        self._time = env["time"]
        self._gy = env["gy"]
        self._render_env(env)
        vp = self._viewproj()
        self._set_mesh_globals(env, vp)

        glow = array("f")
        decal = array("f")
        water = env["gnd_id"] in WATER_SCENES and env["ground_vis"] > 0.002

        # ---- отражения на воде ----
        if water:
            ctx.enable(moderngl.BLEND)
            ctx.blend_func = (moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA)
            ctx.disable(moderngl.DEPTH_TEST)
            ctx.depth_mask = False
            for e in entries:
                if e.get("reflect"):
                    self._draw_model(e, reflect=True, alpha_mul=0.36)
            ctx.disable(moderngl.BLEND)

        # ---- сбор теней ----
        if env["gnd_id"] in SOLID_GROUND_SCENES and env["ground_vis"] > 0.002:
            for e in entries:
                if e["shadow"] > 0.0:
                    pos = self._world(e["px"], e["py"], e["depth"])
                    wpp = e["depth"] / ((self.h * 0.5) * self.focal)
                    sw = max(0.25, e["width"] * wpp * 0.48)
                    sd = max(0.15, sw * 0.62)
                    self._emit_decal(decal, pos[0] + sw * 0.35, pos[2] + 0.2, sw, sd, e["shadow"])
            if decal:
                ctx.enable(moderngl.BLEND)
                ctx.blend_func = (moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA)
                ctx.disable(moderngl.DEPTH_TEST)
                self.decal_vbo.write(decal.tobytes())
                self.decal_vao.render(moderngl.TRIANGLES, vertices=len(decal) // 9)
                ctx.disable(moderngl.BLEND)

        # ---- модели ----
        ctx.enable(moderngl.DEPTH_TEST)
        ctx.depth_func = "<"
        ctx.depth_mask = True
        ctx.disable(moderngl.BLEND)
        for e in entries:
            if e["alpha"] >= 0.999:
                self._draw_model(e, glow_buf=glow)
        ctx.enable(moderngl.BLEND)
        ctx.blend_func = (moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA)
        ctx.depth_mask = False
        for e in entries:
            if e["alpha"] < 0.999:
                self._draw_model(e, glow_buf=glow)
        ctx.disable(moderngl.BLEND)
        ctx.disable(moderngl.DEPTH_TEST)
        ctx.depth_mask = False

        # ---- ореолы щита/бонусов вокруг игрока ----
        for e in entries:
            halo = e.get("halo")
            if not halo:
                continue
            pos = self._world(e["px"], e["py"], e["depth"])
            wpp = e["depth"] / ((self.h * 0.5) * self.focal)
            for col, mult, alpha in halo:
                half = e["width"] * wpp * mult * 0.5
                self._emit_glow(glow, pos[0], pos[1], pos[2] - 0.05, 1.0, 0.0, 0.0, 1.0,
                                half, half, col, alpha)

        # ---- аддитивные огни ----
        if glow:
            ctx.enable(moderngl.BLEND)
            ctx.blend_func = (moderngl.ONE, moderngl.ONE)
            self.glow_vbo.write(glow.tobytes())
            self.glow_vao.render(moderngl.TRIANGLES, vertices=len(glow) // 9)
            ctx.disable(moderngl.BLEND)

        return self._post(env)

    # ------------------------------------------------------------------
    #  СБОРКА СЦЕНЫ ИГРЫ
    # ------------------------------------------------------------------

    @staticmethod
    def _entry(key, px, py, depth, width, yaw=0.0, zroll=0.0, bank=0.0, flash=0.0,
               alpha=1.0, emissive=1.0, glow_boost=0.0, flame=1.0, flame_col=None,
               reflect=False, shadow=0.32):
        return {
            "key": key, "px": float(px), "py": float(py), "depth": float(depth),
            "width": float(width), "yaw": float(yaw), "zroll": float(zroll),
            "bank": float(bank), "flash": float(flash), "alpha": float(alpha),
            "emissive": float(emissive), "glow_boost": float(glow_boost),
            "flame": float(flame), "flame_col": flame_col, "reflect": bool(reflect),
            "shadow": float(shadow),
        }

    def _jet_entry(self, key, px, py, depth, width, facing_right=True, yaw_bias=0.34,
                   zroll=0.0, bank=0.0, flash=0.0, alpha=1.0, emissive=1.0,
                   glow_boost=0.0, flame=1.0, flame_col=None, reflect=False,
                   shadow=0.30, no_shadow=False):
        yaw = (0.0 if facing_right else math.pi) + (-yaw_bias if facing_right else yaw_bias)
        e = self._entry(key, px, py, depth, width, yaw=yaw, zroll=zroll, bank=bank,
                        flash=flash, alpha=alpha, emissive=emissive,
                        glow_boost=glow_boost, flame=flame, flame_col=flame_col,
                        reflect=reflect, shadow=shadow)
        if no_shadow:
            e["no_shadow"] = True
        return e

    def _boss_key(self, boss):
        cfg = boss.config
        kind = int(boss.kind) % 12
        col = tuple(int(c) for c in cfg.get("color", (140, 150, 164))[:3])
        acc = tuple(int(c) for c in cfg.get("accent", (255, 190, 90))[:3])
        if kind == 0:
            return ("bomber", col, acc, 4, 32, 64, 0, 0)
        if kind == 4:
            return ("bomber", col, acc, 4, 29, 68, 0, 0)
        if kind == 8:
            return ("bomber", col, acc, 4, 34, 66, 0, 0)
        if kind == 9:
            return ("bomber", col, acc, 4, 35, 66, 0, 0)
        if kind == 7:
            return ("bomber", col, acc, 4, 34, 62, 1, 0)
        if kind == 2:
            return ("bomber", tuple(int(c * 0.8) for c in col), acc, 4, 33, 60, 0, 1)
        if kind == 1:
            return ("fwing", col, acc)
        if kind == 5:
            return ("stealth", col, acc)
        styles = {3: "su57", 6: "mig31", 10: "f16", 11: "su34"}
        style = styles.get(kind, "su35")
        colors = {"body": col, "wing": tuple(int(c * 0.72) for c in col),
                  "dark": tuple(int(c * 0.34) for c in col), "accent": acc,
                  "glass": (116, 214, 246)}
        return _jet_key(style, colors)

    def _build_entries(self, game, ox, oy):
        entries = []
        t = game.anim_time
        time_ms = t

        # ---- игрок ----
        if not game.game_over:
            p = game.player
            spec = p.spec
            key = _jet_key(spec.get("style", "su35"), spec)
            inv = self.invuln_blink(game)
            alpha = 1.0
            if getattr(game, "invuln_timer", 0.0) > 0:
                alpha = 0.72 + 0.28 * abs(math.sin(time_ms * 0.02))
            bank = math.radians(p.pitch) * 0.5 + 0.04 * math.sin(time_ms * 0.002)
            flame = 1.0 + min(0.45, max(0.0, game.fly_forward) * 0.02)
            e = self._jet_entry(
                key, p.rect.centerx + ox, p.rect.centery + oy, 9.6,
                p.rect.w * 1.25, True, yaw_bias=0.36,
                zroll=math.radians(p.pitch) * 0.55, bank=bank,
                flash=0.25 if getattr(p, "hit_cd", 0) > 0 and False else 0.0,
                alpha=alpha, emissive=1.15, flame=flame,
                flame_col=spec.get("gun", {}).get("color"),
                shadow=0.34)
            entries.append(e)
            self._extra_player_glows(e, game)

        # ---- ведомый ----
        wm = getattr(game, "wingman", None)
        if wm is not None and not game.game_over:
            spec = getattr(wm, "spec", game.player.spec)
            key = _jet_key(spec.get("style", "su35"), spec)
            e = self._jet_entry(
                key, wm.rect.centerx + ox, wm.rect.centery + oy, 11.2,
                wm.rect.w * 1.3, True, yaw_bias=0.38,
                bank=0.10 * math.sin(getattr(wm, "bob", 0.0)),
                flash=0.85 if getattr(wm, "hit_cd", 0.0) > 650 else 0.0,
                emissive=1.05, glow_boost=0.1, shadow=0.24)
            entries.append(e)

        # ---- противники ----
        for idx, e in enumerate(game.enemies):
            ent = self._enemy_entry(game, e, ox, oy, idx, time_ms)
            if ent is not None:
                entries.append(ent)

        # ---- босс ----
        boss = getattr(game, "boss", None)
        if boss is not None:
            cfg = boss.config
            key = self._boss_key(boss)
            flash = clamp(getattr(boss, "hit_flash", 0.0) / 150.0, 0.0, 1.0) * 0.85
            boost = 0.55 if boss.phase >= 2 else 0.15
            e = self._jet_entry(
                key, boss.rect.centerx + ox, boss.rect.centery + oy, 13.6,
                boss.rect.w * 1.02, True, yaw_bias=0.26,
                zroll=math.radians(getattr(boss, "pitch", 0.0)) * 0.7,
                bank=0.05 * math.sin(time_ms * 0.0012),
                flash=flash, emissive=1.10, glow_boost=boost,
                flame=1.15, shadow=0.40)
            entries.append(e)

        return entries

    def invuln_blink(self, game):
        return 1.0

    def _extra_player_glows(self, e, game):
        # щит / двойной огонь / бессмертие — мягкие ореолы вокруг машины
        glows = []
        if getattr(game, "shield_timer", 0.0) > 0:
            glows.append(((0.10, 0.34, 0.85), 2.6, 0.55))
        if getattr(game, "double_timer", 0.0) > 0:
            glows.append(((0.75, 0.42, 0.10), 1.9, 0.42))
        if game.player.spec.get("immortal"):
            glows.append(((0.62, 0.42, 0.12), 2.2, 0.30))
        e["halo"] = glows
        return glows

    def _enemy_entry(self, game, e, ox, oy, idx, time_ms):
        cls = type(e).__name__
        cx = e.rect.centerx + ox
        cy = e.rect.centery + oy
        w = e.rect.w
        flash = clamp(getattr(e, "hit_flash", 0.0) / 130.0, 0.0, 1.0) * 0.85
        drift = ((idx * 37) % 7) / 7.0

        if cls == "EnemyShip":
            v = e.variant
            vk = ("hull", "deck", "super", "dark", "accent", "glass")
            vflat = []
            for k in vk:
                c = v.get(k, (90, 100, 110))
                vflat.extend((int(c[0]), int(c[1]), int(c[2])))
            key = ("ship", e.key, tuple(vflat))
            depth = 17.5
            # якорь — ватерлиния: ставим на экранную линию воды у этой глубины
            wy = self._screen_of_ground(depth)
            py = wy + 2.0
            if getattr(e, "wreck", False):
                py += 6.0 + getattr(e, "sink", 0.0) * 0.2
            zr = 0.022 * math.sin(time_ms * 0.0016 + getattr(e, "phase", 0.0))
            ent = self._entry(key, cx, py, depth, w * 1.08, yaw=-0.30,
                              zroll=zr, bank=0.05 * math.sin(time_ms * 0.001 + idx),
                              flash=flash, emissive=0.9, flame=0.0, reflect=True,
                              shadow=0.0)
            return ent

        if cls in ("Fighter", "StealthFighter", "ShrinkingFighter"):
            if cls == "Fighter":
                v = e.variant
                colors = v.get("colors", {})
                style = v.get("jet_style", "su35")
                key = _jet_key(style, colors)
                factor = 1.18
                flcol = v.get("flame")
                alpha = 1.0
                hd = getattr(e, "heading", math.pi)
                facing = math.cos(hd) > 0.0
                zr = clamp(math.sin(hd), -0.5, 0.5) * (0.6 if facing else -0.6)
                fl = 0.92
            elif cls == "StealthFighter":
                key = ("stealth", (36, 40, 54), (150, 255, 170))
                factor = 1.18
                flcol = (150, 120, 255)
                visible = bool(getattr(e, "visible", True)) or getattr(e, "hit_flash", 0) > 0
                if not visible:
                    return None
                alpha = 1.0
                facing = True
                zr = 0.04 * math.sin(time_ms * 0.002 + idx)
                fl = 0.9
            else:
                key = _jet_key("f16", {"body": (74, 82, 98), "wing": (54, 62, 78),
                                       "dark": (20, 24, 34), "accent": (104, 220, 255),
                                       "glass": (176, 236, 255)})
                factor = 1.16
                flcol = (104, 200, 255)
                if getattr(e, "state", "visible") == "hidden":
                    return None
                alpha = clamp(getattr(e, "alpha", 255) / 255.0, 0.0, 1.0)
                sc = getattr(e, "scale", 1.0)
                if alpha <= 0.02:
                    return None
                facing = True
                zr = 0.05 * math.sin(time_ms * 0.002 + idx)
                fl = 0.9
            depth = 12.6 + drift * 1.6
            return self._jet_entry(
                key, cx, cy, depth, w * factor * (sc if cls == "ShrinkingFighter" else 1.0),
                facing, yaw_bias=0.36, zroll=zr,
                bank=0.20 * math.sin(time_ms * 0.0019 + idx * 1.3),
                flash=flash, alpha=alpha, emissive=1.0, glow_boost=0.0,
                flame=fl, flame_col=flcol, shadow=0.20)

        if cls == "SpaceBomber":
            key = ("bomber", (128, 138, 154), (100, 190, 255), 2, 26, 52, 0, 0)
            depth = 13.2 + drift * 1.2
            ent = self._jet_entry(key, cx, cy, depth, w * 1.16, True, yaw_bias=0.30,
                                  zroll=0.02 * math.sin(time_ms * 0.001 + idx),
                                  bank=0.10 * math.sin(time_ms * 0.0015 + idx * 2.0),
                                  flash=flash, emissive=1.0, glow_boost=0.2,
                                  flame=1.1, flame_col=(110, 200, 255), shadow=0.22)
            return ent

        if cls == "Asteroid":
            key = ("asteroid", (getattr(e, "seed", idx) or idx) % 5 + 1)
            depth = 13.0 + drift * 1.5
            spin = time_ms * 0.00035 + idx
            ent = self._entry(key, cx, cy, depth, w * 1.18, yaw=spin,
                              zroll=spin * 0.6, bank=spin * 0.4, flash=flash,
                              emissive=0.7, flame=0.0, shadow=0.22)
            return ent

        if cls == "Kamikaze":
            key = ("kamikaze",)
            # камикадзе идёт на игрока: разворот по скорости
            hd = getattr(e, "heading", math.pi)
            facing = math.cos(hd) > 0.0
            zr = clamp(math.sin(hd), -0.6, 0.6) * (0.6 if facing else -0.6)
            ent = self._jet_entry(key, cx, cy, 12.4 + drift * 0.8, w * 1.22, facing,
                                  yaw_bias=0.32, zroll=zr,
                                  bank=0.15 * math.sin(time_ms * 0.004 + idx),
                                  flash=flash, emissive=1.25, glow_boost=0.3,
                                  flame=1.1, flame_col=(255, 130, 60), shadow=0.2)
            return ent

        if cls == "ShieldDrone":
            key = ("shield",)
            ent = self._entry(key, cx, cy, 12.9 + drift * 0.8, w * 1.16,
                              yaw=0.0, zroll=time_ms * 0.0012 * (1 if idx % 2 else -1) + idx,
                              bank=0.10 * math.sin(time_ms * 0.002 + idx),
                              flash=flash, emissive=1.15, glow_boost=0.25, flame=0.0,
                              shadow=0.18)
            ent["_ring"] = True
            return ent

        if cls == "BossMine":
            key = ("mine",)
            spin = time_ms * 0.0008 * (1 if idx % 2 else -1) + idx
            ent = self._entry(key, cx, cy, 12.8 + drift * 0.8, w * 1.16,
                              yaw=spin, zroll=spin * 0.7, bank=0.2 * math.sin(time_ms * 0.001 + idx),
                              flash=flash, emissive=1.2, glow_boost=0.45, flame=0.0,
                              shadow=0.18)
            return ent

        return None

    # ------------------------------------------------------------------
    #  ПУБЛИЧНОЕ API
    # ------------------------------------------------------------------

    def draw_game(self, game, theme, ox=0, oy=0):
        if not self.ok:
            return None
        env = self._env_from_theme(theme, getattr(game, "altitude", 0.0),
                                   getattr(game, "camera_x", 0.0),
                                   getattr(game, "anim_time", 0.0))
        entries = self._build_entries(game, ox, oy)
        ocean_scene = env["gnd_id"] in WATER_SCENES
        for e in entries:
            e["reflect"] = bool(e.get("reflect")) or (ocean_scene and e["py"] > self.h * 0.72)
        surf = self._render_scene(env, entries)
        # дополнительные ореолы игрока
        self._last_entries = entries
        return surf

    def _menu_env(self, time_ms):
        top = rgb_lin(20, 28, 74)
        bot = rgb_lin(250, 136, 84)
        sl = rgb_lin(255, 186, 104)
        sun_col = (sl[0] * 2.3, sl[1] * 2.2, sl[2] * 2.0)
        haze = (min(1.6, bot[0] * 0.55 + sun_col[0] * 0.08),
                min(1.6, bot[1] * 0.50 + sun_col[1] * 0.07),
                min(1.6, bot[2] * 0.46 + sun_col[2] * 0.06))
        cp, sp = self._cp, self._sp
        vx, vy = 0.404, -0.096
        sd = _vnorm((vx, cp * vy - sp * (-1.0), sp * vy + cp * (-1.0)))
        env = {
            "sky_id": 10, "gnd_id": 0, "sid": 10,
            "top": top, "bot": bot, "sun_col": sun_col,
            "sun_col_m": (sun_col[0] * 0.62, sun_col[1] * 0.55, sun_col[2] * 0.52),
            "haze": haze,
            "rim": (min(1.6, top[0] + sun_col[0] * 0.30),
                    min(1.6, top[1] + sun_col[1] * 0.26),
                    min(1.6, top[2] + sun_col[2] * 0.22)),
            "sun_dir": sd, "sun_light": _vnorm((0.58, 0.40, 0.70)),
            "show_sun": 1.0, "sun_cos": math.cos(math.radians(2.6)),
            "cloud": 0.92, "stars": 0.20, "fog": 0.0018,
            "water_a": (0.014, 0.016, 0.040), "water_b": (0.11, 0.060, 0.055),
            "ground_col": (0.08, 0.045, 0.06),
            "alt": 0.0, "scroll": time_ms * 0.045, "time": time_ms,
            "gy": GROUND_Y, "ground_vis": 1.0,
            "exposure": 1.0, "bloom": 0.50, "tint": (1.03, 0.99, 0.94),
            "vignette": 0.62, "grain": 0.024, "aberration": 0.014,
            "saturation": 1.12, "contrast": 1.05, "fade": 1.0,
        }
        return env

    def draw_menu(self, time_ms, spec, panel_focus=0.0):
        """Кинематографичный фон меню: закат над океаном и герой в 3/4 ракурсе."""
        if not self.ok:
            return None
        env = self._menu_env(time_ms)
        t = time_ms * 0.001
        key = _jet_key(spec.get("style", "su57"), spec)
        noclip = ("hull", "deck", "super", "dark", "accent", "glass")
        entries = []
        # герой — чуть левее витрины, парит над водой
        hx = self.w * 0.578 + 12.0 * math.sin(t * 0.35)
        hy = self.h * 0.560 + 6.0 * math.sin(t * 0.62 + 0.8)
        e = self._jet_entry(
            key, hx, hy, 26.0, 355.0, True,
            yaw_bias=0.50 + 0.09 * math.sin(t * 0.31),
            zroll=0.05 * math.cos(t * 0.52), bank=0.20 * math.sin(t * 0.47 + 0.4),
            emissive=1.15, glow_boost=0.35, flame=0.62,
            flame_col=spec.get("gun", {}).get("color"), shadow=0.0,
            reflect=True, no_shadow=True)
        entries.append(e)
        # ведомый вдалеке
        e2 = self._jet_entry(
            key, self.w * 0.470 + 40.0 * math.sin(t * 0.22 + 1.2),
            self.h * 0.335 + 7.0 * math.sin(t * 0.5), 40.0, 125.0, True,
            yaw_bias=0.44, zroll=0.04 * math.sin(t * 0.4),
            bank=-0.16, emissive=1.1, flame=0.60,
            flame_col=spec.get("gun", {}).get("color"), reflect=True,
            shadow=0.0, no_shadow=True)
        entries.append(e2)
        surf = self._render_scene(env, entries)
        self._last_entries = entries
        return surf

    def release(self):
        ctx = self.ctx
        if ctx is not None:
            try:
                for mesh in self._meshes.values():
                    if mesh:
                        try:
                            mesh[1].release()
                        except Exception:
                            pass
                        try:
                            mesh[0].release()
                        except Exception:
                            pass
                self._meshes.clear()
                ctx.release()
            except Exception:
                pass
        self.ctx = None
        self.ok = False


# ====================================================================
#  ОБЩИЙ ЭКЗЕМПЛЯР (один контекст на игру и меню)
# ====================================================================

_SHARED = None
_SHARED_FAILED = False


def create_renderer(width=WIDTH, height=HEIGHT, prefer_gpu=True):
    global _SHARED, _SHARED_FAILED
    if not prefer_gpu or moderngl is None:
        return None
    if _SHARED is not None:
        return _SHARED
    if _SHARED_FAILED:
        return None
    r = Render3D(width, height)
    if r.ok:
        _SHARED = r
        return r
    _SHARED_FAILED = True
    print("[render3d] 3D-рендер недоступен, используется 2D-режим:", r.error)
    return None


def release_shared():
    global _SHARED
    if _SHARED is not None:
        _SHARED.release()
        _SHARED = None
