# -*- coding: utf-8 -*-
"""Трёхмерный мир игры: рельеф, вода, город, небо и HDR-постобработка.

Небо и постобработка взяты из render3d.py, а плоская «земля» заменена
настоящей сеткой высот (острова, барханы, Альпы, айсберги, кратеры) и
городом из тысячи домов.  Всё считается на видеокарте в общем потоке
gl_core и возвращается обычным Surface, поэтому остальной код игры об
OpenGL ничего не знает.

Кадр читается из видеопамяти через буфер с опозданием на один кадр:
процессор не ждёт видеокарту, и игра держит 60 кадров в секунду.

Если OpenGL нет, get_world() вернёт None, и игра рисует карты прежним
способом — через scenery.py и atmosphere.py.
"""

from __future__ import annotations

import math
import random
import time
from array import array

import pygame

import gl_core
import render3d
from render3d import clamp, rgb_lin, _vnorm

try:
    import moderngl
except Exception:  # noqa: BLE001
    moderngl = None

GRIDS = ((120, 200), (92, 150), (70, 116))      # сетка рельефа по уровням качества
NEAR_Z, FAR_Z = 130.0, 9000.0
CAM_H = 62.0                   # высота камеры над уровнем моря

# ---------------------------------------------------------------- шум ---
_NOISE_FS = """
#version 330
in vec2 v_uv; out vec4 f;
float h(vec2 p, float per, float s){ p = mod(p, per); vec3 q = fract(vec3(p.xyx) * .1031 + s * .137);
    q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
float vn(vec2 p, float per, float s){ vec2 i = floor(p), t = fract(p); t = t*t*t*(t*(t*6.-15.)+10.);
    return mix(mix(h(i,per,s), h(i+vec2(1,0),per,s), t.x), mix(h(i+vec2(0,1),per,s), h(i+vec2(1,1),per,s), t.x), t.y); }
void main(){
    float fb = 0., rg = 0., a = .5, w = 1., per = 4.;
    for (int i = 0; i < 8; i++){
        fb += a * vn(v_uv * per, per, float(i));
        float r = 1. - abs(2. * vn(v_uv * per, per, float(i) + 20.) - 1.); r *= r;
        rg += a * r * w; w = clamp(r * 1.6, 0., 1.);
        a *= .5; per *= 2.;
    }
    // кратеры: ближайшая точка на решётке
    float cr = 0.;
    for (int o = 0; o < 3; o++){
        float p2 = 6. * pow(2., float(o)); vec2 g = v_uv * p2, c = floor(g);
        for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++){
            vec2 n = c + vec2(x, y);
            vec2 ce = n + .5 + .6 * (vec2(h(n,p2,31.+float(o)), h(n,p2,47.+float(o))) - .5);
            float R = .16 + .26 * h(n,p2,61.+float(o)); float d = length(g - ce) / R;
            float bowl = d < 1. ? (d*d - 1.) * .9 + .25 : .25 * exp(-(d - 1.) * 5.);
            cr += bowl * R / (1. + float(o) * 1.4) * step(.35, h(n,p2,77.+float(o)));
        }
    }
    float det = vn(v_uv*64.,64.,90.)*.5 + vn(v_uv*128.,128.,91.)*.3 + vn(v_uv*256.,256.,92.)*.2;
    f = vec4(fb, rg, cr * .8 + .4, det);
}
"""

# общая функция высоты — одинакова в вершинном и пиксельном шейдерах
_HEIGHT = """
uniform sampler2D u_map; uniform int u_scene; uniform float u_lod;
float far01(float z){ return smoothstep(700.0, 4200.0, z); }
vec4 mp(vec2 p){ return texture(u_map, p); }
float height(vec2 w){            // w.x — мировая координата с прокруткой, w.y — дальность
    float z = w.y, F = far01(z);
    vec2 a = w / 5200.0, b = w / 1870.0 + .37;
    if (u_scene == 0){           // острова
        float n = mp(a * .9).r * .62 + mp(b * .8).r * .38;
        float k = smoothstep(.57, .80, n) * smoothstep(900.0, 2000.0, z);
        float r = mp(w / 1400.0).g;
        return k * (60.0 + 760.0 * F) * (.35 + .9 * r) - 9.0 + 13.0 * smoothstep(.53, .60, n) * smoothstep(420.0, 1100.0, z);
    } else if (u_scene == 1){    // барханы и столовые горы
        float wv = mp(a * 1.1).r;
        wv = textureLod(u_map, a * .8, 4.0).r; float x = w.x / 420.0 + z / 300.0 + wv * 7.0;
        float s = fract(x); float d = s < .72 ? s / .72 : (1.0 - s) / .28;
        d = d * d * (3.0 - 2.0 * d);
        float h = d * (7.0 + 30.0 * textureLod(u_map, b * .5, 3.0).r) * smoothstep(60.0, 800.0, z) * (1.0 + F * 1.2) + 6.0 * textureLod(u_map, b * .4, 3.0).r;
        float m = smoothstep(.56, .61, mp(a * .62 + .2).r) * smoothstep(1700.0, 2900.0, z);
        return h + m * (250.0 + 170.0 * mp(a * 1.7).g + 60.0 * mp(b * 2.0).r);
    } else if (u_scene == 2 || u_scene == 6){ // горы
        float r = mp(a * .85).g * .72 + mp(b * .9).g * .22 + mp(b * 3.1).g * .06;
        float n = mp(a * .7 + .4).r;
        float peaks = pow(r, 1.35) * (.35 + 1.5 * smoothstep(.36, .66, n));
        float hi = (u_scene == 2) ? 1700.0 : 1150.0;
        float h = 34.0 * mp(b * .8).r + 14.0 * mp(b * 2.3).g - 20.0;
        return (h + peaks * 46.0) * (1.0 + F) * smoothstep(60.0, 900.0, z) + peaks * hi * smoothstep(1000.0, 5200.0, z);
    } else if (u_scene == 3){    // город: ровная площадка, далёкие холмы
        float h = (mp(a).r - .34) * 8.0;
        return h * .2 + 620.0 * smoothstep(5200.0, 8200.0, z) * mp(a * .8).g;
    } else if (u_scene == 4){    // льды и айсберги
        float n = mp(b * 1.15).r * .7 + mp(b * 3.4).r * .3;
        float ice = smoothstep(.53, .545, n) * 3.2;
        float t = smoothstep(.57, .60, mp(a * 1.5 + .13).r);
        float berg = t * (20.0 + 250.0 * F) * (.55 + textureLod(u_map, w / 1900.0, 2.0).g * .9) * smoothstep(500.0, 1100.0, z);
        return max(ice, berg) - 1.6;
    } else if (u_scene == 7){    // Луна
        float c = mp(b * .62).b * 90.0 + mp(b * 2.1).b * 26.0 - 46.0;
        float r = pow(mp(a * .6).r, 2.0) * 1500.0 * smoothstep(1700.0, 6000.0, z);
        return (c * (1.0 + F) + 10.0 * mp(b * 3.0).r) * smoothstep(40.0, 700.0, z) + r;
    } else {                     // Марс
        float c = mp(b * .55).b * 50.0 - 24.0;
        float n = mp(a * .7 + .1).r + .05 * mp(b * 2.0).g;
        float m = smoothstep(.52, .56, n) * .6 + smoothstep(.60, .63, n) * .4;
        return (c + 26.0 * mp(b * 1.6).g) * smoothstep(40.0, 700.0, z) + m * 620.0 * smoothstep(1300.0, 3600.0, z);
    }
}
"""

_TER_VS = """
#version 330
in vec2 in_g;
uniform mat4 u_vp; uniform float u_scroll; uniform float u_drop; uniform float u_cols;
out vec3 v_w; out float v_z;
""" + _HEIGHT + """
void main(){
    float z = in_g.y;
    float dx = z * 2.3 / u_cols;
    // узлы сетки закреплены за миром, поэтому склоны не «плывут» при полёте
    float x = (in_g.x + 1.0 - fract(u_scroll / dx)) * dx - z * 1.15;
    vec2 w = vec2(x + u_scroll, z);
    float h = height(w);
    if (u_scene == 0 || u_scene == 4) h = max(h, 0.0);
    v_w = vec3(w.x, h, z); v_z = z;
    gl_Position = u_vp * vec4(x, h - %.1f - u_drop, -z, 1.0);
}
""" % CAM_H

_FOG = """
uniform vec3 u_sky_top; uniform vec3 u_sky_bot; uniform vec3 u_haze; uniform float u_fog;
uniform vec3 u_sun; uniform vec3 u_sun_col; uniform vec3 u_sun_vis; uniform float u_night;
uniform float u_drop;
vec3 hor(){ return mix(u_sky_bot, u_haze, .55); }
vec3 fogged(vec3 c, float d, vec3 rd, float h){
    float f = 1.0 - exp(-pow(d * u_fog, 1.35) * mix(1.0, .55, clamp(h / 900.0, 0.0, 1.0)));
    vec3 fc = hor() + u_sun_col * pow(max(dot(rd, u_sun_vis), 0.0), 9.0) * .10;
    return mix(c, fc, clamp(f, 0.0, 1.0));
}
"""

_TER_FS = """
#version 330
in vec3 v_w; in float v_z; out vec4 f_color;
uniform float u_scroll; uniform float u_time; uniform float u_vis; uniform int u_rays;
uniform vec3 u_water_a; uniform vec3 u_water_b;
""" + _HEIGHT + _FOG + """
vec3 skyc(vec3 d){ float u = clamp(d.y, 0.0, 1.0);
    return mix(hor(), u_sky_top, pow(u, .55)); }
float hh(vec2 p){ p = fract(p * vec2(127.13, 311.71)); p += dot(p, p + 34.27); return fract(p.x * p.y); }
void main(){
    vec2 w = v_w.xz;
    vec3 P = vec3(w.x - u_scroll, v_w.y - %.1f - u_drop, -v_z);
    float D = length(P); vec3 rd = P / D;
    float h = height(w);
    float e = max(1.5, v_z * .0032);
    float hx = height(w + vec2(e, 0)), hz = height(w + vec2(0, e));
    vec3 N = normalize(vec3(h - hx, e, hz - h));     // z направлена на камеру
    vec4 d1 = mp(w / 260.0), d2 = mp(w / 71.0);
    float nearK = 1.0 - smoothstep(500.0, 2600.0, v_z);
    N = normalize(N + vec3(d2.a - .5, 0, d1.a - .5) * .55 * nearK);
    // мягкая тень от рельефа
    vec2 sd = vec2(u_sun.x, -u_sun.z); float sl = u_sun.y / max(length(sd), .05); sd = normalize(sd);
    float sh = 1.0;
    for (int i = 1; i <= u_rays; i++){ float s = e * (5.0 * float(i * i));
        sh = min(sh, 1.0 - smoothstep(0.0, .35, (height(w + sd * s) - h) / s - sl)); }
    float slope = 1.0 - N.y;
    float ndl = max(dot(N, u_sun), 0.0) * mix(.25, 1.0, sh);
    vec3 alb = vec3(.3); vec3 col; float water = 0.0;
    if (u_scene == 0){
        float gr = smoothstep(10.0, 24.0, h + d1.r * 16.0);
        vec3 sand = vec3(.62,.50,.32), grass = mix(vec3(.045,.11,.03), vec3(.13,.20,.06), d1.r), rock = mix(vec3(.20,.18,.15), vec3(.34,.31,.27), d2.a);
        grass *= .6 + .7 * d2.a;
        alb = mix(sand, grass, gr); alb = mix(alb, rock, smoothstep(.28, .50, slope));
        water = 1.0 - smoothstep(-.4, .6, h);
    } else if (u_scene == 1){
        alb = mix(vec3(.58,.33,.14), vec3(.80,.55,.29), d1.r * .8 + .15);
        float rip = sin(w.x * .55 + d1.r * 24.0 + w.y * .12) * .5 + .5;
        alb *= mix(1.0, .90 + .16 * rip, nearK);
        float m = smoothstep(.30, .60, slope);
        float str = sin(h * .11 + d1.r * 5.0) * .5 + .5;
        alb = mix(alb, mix(vec3(.38,.17,.09), vec3(.60,.33,.18), str), m);
    } else if (u_scene == 2 || u_scene == 6){
        vec3 grass = mix(vec3(.07,.13,.035), vec3(.17,.23,.07), d1.r);
        float tree = smoothstep(.46, .56, mp(w / 800.0).r + (d2.a - .5) * .30);
        tree *= (1.0 - smoothstep(260.0, 420.0, h)); if (u_scene == 6) tree *= smoothstep(.50, .58, mp(w / 1300.0 + .2).r);
        vec3 forest = vec3(.018,.050,.026) * (.5 + 1.3 * d2.a);
        vec3 rock = mix(vec3(.15,.15,.165), vec3(.34,.33,.33), d1.a);
        float sn = (u_scene == 6) ? 1.0 : smoothstep(330.0, 560.0, h + (d1.r - .5) * 320.0);
        vec3 snow = vec3(.80,.86,.95);
        alb = mix(grass, forest, tree);
        alb = mix(alb, rock, smoothstep(.34, .56, slope) );
        if (u_scene == 6){ alb = mix(snow * (.86 + .14 * d1.r), rock, smoothstep(.42, .62, slope)); alb = mix(alb, forest * 1.3 + .03, tree * .85); }
        else alb = mix(alb, snow, sn * (1.0 - smoothstep(.42, .66, slope)));
        float lake = 1.0 - smoothstep(-6.0, -5.0, h);
        if (u_scene == 2) water = lake * step(v_z, 1500.0);
    } else if (u_scene == 3){
        vec2 c = vec2(w.x / 96.0, w.y / 120.0); vec2 f = abs(fract(c) - .5);
        float road = smoothstep(.40, .42, max(f.x, f.y));
        alb = mix(vec3(.050,.055,.072), vec3(.028,.030,.040), road);
        alb = mix(alb, vec3(.02,.04,.03), step(.86, hh(floor(c))) * (1.0 - road));
    } else if (u_scene == 4){
        water = 1.0 - smoothstep(-.25, .05, h);
        alb = mix(vec3(.70,.80,.90), vec3(.88,.93,.98), d1.r);
        alb = mix(alb, vec3(.24,.50,.68), smoothstep(.35, .75, slope) * .75);
    } else if (u_scene == 7){
        alb = vec3(.23,.225,.22) * (.62 + .55 * d1.r + .25 * d2.a);
    } else {
        alb = mix(vec3(.36,.13,.055), vec3(.62,.29,.13), d1.r * .8 + .1);
        float str = sin(h * .07 + d1.r * 3.0) * .5 + .5;
        alb = mix(alb, mix(vec3(.27,.10,.06), vec3(.52,.24,.13), str), smoothstep(.28, .55, slope));
    }
    vec3 amb = mix(u_sky_bot * .38, u_sky_top * .9 + u_sky_bot * .25, N.y * .5 + .5) * .62;
    if (u_scene == 7) amb = vec3(.030,.034,.045);
    col = alb * (amb + u_sun_col * ndl);
    if (u_scene == 1) col += u_sun_col * alb * pow(1.0 - max(dot(N, -rd), 0.0), 4.0) * .12;
    if (u_scene == 4 || u_scene == 6) col += u_sun_col * smoothstep(.93, 1.0, d2.a * .5 + hh(floor(w * .8)) * .5) * .30 * nearK * sh;
    if (u_scene == 3){
        // уличные огни и поток машин
        vec2 c = vec2(w.x / 96.0, w.y / 120.0); vec2 f = fract(c) - .5; vec2 af = abs(f);
        float la = exp(-pow((.46 - max(af.x, af.y)) * 15.0, 2.0));
        float dash = pow(.5 + .5 * cos((af.x > af.y ? w.y : w.x) * .42), 6.0);
        col += vec3(1.0,.56,.22) * la * (.05 + .55 * dash) * u_night;
        float car = step(.80, hh(vec2(floor(w.x * .09 - u_time * .010), floor(c.y + .5)))) * smoothstep(.478, .490, af.y);
        col += mix(vec3(1.0,.16,.08), vec3(1.0,.95,.8), step(0.0, f.y)) * car * .9 * u_night;
    }
    if (water > .001){
        float t = u_time * .001;
        vec2 q = w + vec2(t * 7.0, t * 3.0);
        vec4 a = mp(q / 170.0), b = mp(w / 61.0 - vec2(t * .05, 0)), c = mp(q / 23.0 + .3);
        vec2 g = vec2(mp(q / 170.0 + vec2(.006, 0)).r - a.r, mp(q / 170.0 + vec2(0, .006)).r - a.r) * 3.2
               + (vec2(b.a, c.a) - .5) * .20 * nearK + (vec2(b.r, a.a) - .5) * .09;
        float calm = (u_scene == 2) ? .25 : 1.0;
        vec3 n = normalize(vec3(g.x * calm, 1.0, g.y * calm));
        vec3 r = reflect(rd, n); r.y = abs(r.y);
        float fr = .03 + .97 * pow(1.0 - max(dot(-rd, n), 0.0), 5.0) * .80;
        float deep = clamp(-h / 8.0, 0.0, 1.0);
        vec3 body = mix(u_water_b * 1.5 + vec3(.0,.05,.05), mix(u_water_a, u_water_b, a.r * .9), (u_scene == 0) ? deep : .8);
        vec3 wc = mix(body * (.5 + .5 * u_sun_col * .5), skyc(r), fr);
        float s = max(dot(r, u_sun_vis), 0.0);
        wc += u_sun_col * (pow(s, 260.0) * 2.6 + pow(s, 30.0) * .10);
        float fm = smoothstep(.60, .74, b.r + (c.a - .5) * .35) * .22 * nearK * calm;
        fm += (u_scene == 0) ? smoothstep(-2.6, -.4, h + sin(t * 1.4 + a.r * 14.0) * 1.1) * (.35 + .5 * c.a) : 0.0;
        wc = mix(wc, (u_sky_bot + u_sun_col) * .36, clamp(fm, 0.0, .85));
        col = mix(col, wc, water);
    }
    col = fogged(col, D, rd, v_w.y);
    // бегущие тени облаков
    f_color = vec4(max(col, 0.0), 1.0);
}
""" % CAM_H

_BLD_VS = """
#version 330
in vec3 in_p; in vec3 in_n; in vec4 in_i; in vec2 in_j;
uniform mat4 u_vp; uniform float u_scroll; uniform float u_span; uniform float u_drop;
out vec3 v_p; out vec3 v_n; flat out vec4 v_i; flat out vec2 v_j; out vec3 v_c;
void main(){
    float x = mod(in_i.x - u_scroll + u_span * .5, u_span) - u_span * .5;
    vec3 p = in_p * vec3(in_i.z, in_i.w, in_i.z * .8);
    v_p = p; v_n = in_n; v_i = in_i; v_j = in_j;
    vec3 c = vec3(x + p.x, p.y - %.1f - u_drop, -in_i.y + p.z);
    v_c = c; gl_Position = u_vp * vec4(c, 1.0);
}
""" % CAM_H

_BLD_FS = """
#version 330
in vec3 v_p; in vec3 v_n; flat in vec4 v_i; flat in vec2 v_j; in vec3 v_c; out vec4 f_color;
uniform float u_time;
""" + _FOG + """
float hh(vec2 p){ p = fract(p * vec2(127.13, 311.71)); p += dot(p, p + 34.27); return fract(p.x * p.y); }
void main(){
    vec3 N = v_n; float D = length(v_c); vec3 rd = v_c / D;
    vec3 base = mix(vec3(.060,.070,.095), vec3(.16,.155,.17), v_j.x);
    float u = abs(N.x) > .5 ? v_p.z : v_p.x; vec2 g = vec2(u / 3.6, v_p.y / 4.4);
    vec2 f = abs(fract(g) - .5); float side = 1.0 - step(.5, N.y);
    float fade = 1.0 - smoothstep(700.0, 2400.0, D);
    float win = (1.0 - smoothstep(.26, .34, f.x)) * (1.0 - smoothstep(.24, .34, f.y)) * side;
    float k = hh(floor(g) + v_j * 41.0); float on = step(.50 - .12 * v_j.y, k);
    vec3 wc = mix(vec3(1.0,.66,.32), vec3(.62,.80,1.0), step(.72, hh(v_j * 9.1 + floor(g.y * .25))));
    float ndl = max(dot(N, u_sun), 0.0);
    vec3 col = base * (u_sky_bot * .34 + u_sky_top * .5 + u_sun_col * ndl * .75);
    vec3 R = reflect(rd, N);
    col += mix(hor(), u_sky_top, clamp(R.y, 0.0, 1.0)) * side * (.07 + .22 * v_j.y) * pow(1.0 - abs(dot(rd, N)), 2.0);
    col += wc * u_night * mix(.17, win * on * (.35 + .9 * k), fade) * side * step(3.0, v_p.y);
    col *= mix(.55, 1.0, clamp(v_p.y / 26.0, 0.0, 1.0));
    // красный заградительный огонь на высотках
    float top = smoothstep(v_i.w * .985 - .6, v_i.w, v_p.y) * step(170.0, v_i.w);
    col += vec3(1.0,.06,.03) * top * (.35 + .65 * step(.5, fract(u_time * .0007 + v_j.x))) * 2.2;
    f_color = vec4(fogged(col, D, rd, v_p.y), 1.0);
}
"""

_TWEAK = {        # плотность дымки, сила солнца, огни, экспозиция
    0: (1 / 5600., 1.00, 0., 1.00), 1: (1 / 6200., .80, 0., .80), 2: (1 / 7600., 1.00, 0., 1.0),
    3: (1 / 4300., .75, 1., 1.05), 4: (1 / 5600., .95, 0., 1.0), 5: (1 / 9000., 1., 0., 1.),
    6: (1 / 5600., .85, 0., .94), 7: (1 / 60000., 1.3, 0., .9), 8: (1 / 4700., 1.0, 0., 1.0),
    9: (1 / 9000., 1., 0., 1.),
}


class World(render3d.Render3D):
    """Мир + пост-обработка. Все методы с подчёркиванием — только в GL-потоке."""

    def _init_gl(self):
        self._pbo = None
        try:
            self.ctx = gl_core.context()
            self._setup()
            self._setup_world()
            self.ok = True
        except Exception as exc:  # noqa: BLE001
            self.error = repr(exc)
            self.ok = False

    def _setup_world(self):
        ctx = self.ctx
        self.map_tex = ctx.texture((1024, 1024), 4, dtype="f2")
        fbo = ctx.framebuffer([self.map_tex])
        prog = ctx.program(vertex_shader=render3d._FS_VS, fragment_shader=_NOISE_FS)
        vao = ctx.vertex_array(prog, [(self.fs_vbo, "2f", "in_pos")])
        fbo.use()
        ctx.viewport = (0, 0, 1024, 1024)
        ctx.disable(moderngl.BLEND)
        vao.render(moderngl.TRIANGLE_STRIP)
        vao.release(), prog.release(), fbo.release()
        self.map_tex.repeat_x = self.map_tex.repeat_y = True
        self.map_tex.build_mipmaps()
        self.map_tex.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR)
        self.map_tex.anisotropy = 4.0

        self.prog_ter = ctx.program(vertex_shader=_TER_VS, fragment_shader=_TER_FS)
        self.ter_vao = []
        for rows, cols in GRIDS:
            verts, idx = array("f"), array("I")
            for r in range(rows + 1):
                z = NEAR_Z * (FAR_Z / NEAR_Z) ** (r / rows)
                for c in range(cols + 1):
                    verts.extend((float(c) - 1.0, z))
            n = cols + 1
            for r in range(rows):
                for c in range(cols):
                    a = r * n + c
                    idx.extend((a, a + 1, a + n, a + 1, a + n + 1, a + n))
            self.ter_vao.append(ctx.vertex_array(
                self.prog_ter, [(ctx.buffer(verts.tobytes()), "2f", "in_g")],
                ctx.buffer(idx.tobytes())))

        # --- город ---
        self.prog_bld = ctx.program(vertex_shader=_BLD_VS, fragment_shader=_BLD_FS)
        cube = array("f")
        for nrm, a, b in (((1, 0, 0), (0, 1, 0), (0, 0, 1)), ((-1, 0, 0), (0, 1, 0), (0, 0, 1)),
                          ((0, 0, 1), (1, 0, 0), (0, 1, 0)), ((0, 1, 0), (1, 0, 0), (0, 0, 1))):
            for s, t in ((-1, -1), (1, -1), (1, 1), (-1, -1), (1, 1), (-1, 1)):
                p = [.5 * (nrm[i] + a[i] * s + b[i] * t) for i in range(3)]
                cube.extend((p[0], p[1] + .5, p[2], *map(float, nrm)))
        rnd = random.Random(77)
        self.city_span = 96.0 * 84
        inst = array("f")
        for gz in range(3, 40):
            z = 120.0 * (gz + .5)
            for gx in range(84):
                if rnd.random() < .14:
                    continue
                cx = 96.0 * (gx + .5)
                down = math.exp(-((gz - 17) / 9.0) ** 2) * (.5 + .5 * math.sin(gx * .15 + 1.0))
                for ox, oz in ((-20, 0), (20, 0)):
                    if rnd.random() < .12:
                        continue
                    ht = 14 + 26 * rnd.random() + 330 * down * rnd.random() ** 2.2
                    if gz < 6:
                        ht = min(ht, 10 + 22 * rnd.random())
                    inst.extend((cx + ox, z + oz + rnd.uniform(-20, 20), 20 + 15 * rnd.random(), ht,
                                 rnd.random(), rnd.random()))
        self.bld_n = len(inst) // 6
        self.bld_vbo = ctx.buffer(cube.tobytes())
        self.bld_ibo = ctx.buffer(inst.tobytes())
        self.bld_vao = ctx.vertex_array(self.prog_bld, [
            (self.bld_vbo, "3f 3f", "in_p", "in_n"), (self.bld_ibo, "4f 2f/i", "in_i", "in_j")])
        self._pbo = [ctx.buffer(reserve=self.w * self.h * 4, dynamic=True) for _ in range(2)]
        self._pbo_i = 0
        self._pbo_key = [None, None]
        # Внутреннее разрешение сцены. На слабой видеокарте оно снижается
        # само (см. _watch), картинка при этом лишь чуть мягче.
        self._level = 0 if self.w <= 1200 else 1
        self._slow = self._seen = 0
        self._full = (self.w, self.h)
        self._resize_scene()

    LEVELS = (1.0, .78, .6)

    def _resize_scene(self):
        k = self.LEVELS[self._level]
        size = (int(self._full[0] * k), int(self._full[1] * k))
        if self.scene_tex.size == size:
            return
        for obj in (self.scene_fbo, self.scene_tex, self.depth_rb):
            obj.release()
        ctx = self.ctx
        self.scene_tex = ctx.texture(size, 4, dtype="f2")
        self.scene_tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
        self.scene_tex.repeat_x = self.scene_tex.repeat_y = False
        self.depth_rb = ctx.depth_renderbuffer(size)
        self.scene_fbo = ctx.framebuffer([self.scene_tex], self.depth_rb)

    def _watch(self, ms):
        """Долгое ожидание готового кадра — видеокарта не успевает."""
        self._seen += 1
        self._slow += ms > 7.0
        if self._seen >= 45:
            if self._slow > 20 and self._level + 1 < len(self.LEVELS):
                self._level += 1
                self._resize_scene()
            self._seen = self._slow = 0

    # ---------------------------------------------------------- кадр ---

    def _render_env(self, env):
        ground, env["ground_vis"] = env["ground_vis"], 0.0
        super()._render_env(env)
        env["ground_vis"] = ground
        sid = env["gnd_id"]
        drop = 2600.0 * env["alt"] ** 1.7
        if ground < .01 or sid in (5, 9) or env["alt"] > .80:
            return
        ctx = self.ctx
        fog, sun_k, night, _ = _TWEAK.get(sid, _TWEAK[0])
        sd = env["sun_dir"]
        sun = _vnorm((clamp(sd[0] * 1.5, -.75, .75), .52, .42))
        sc = env["sun_col"]
        sun_col = tuple(v * .62 * sun_k for v in sc)
        proj = render3d.m4_perspective(render3d.FOV_Y, self.aspect, 40.0, 16000.0)
        vp = render3d.m4_mul(proj, render3d.m4_rot_x(render3d.CAM_PITCH * -1.0))
        scroll = env["scroll"]
        ctx.enable(moderngl.DEPTH_TEST)
        ctx.depth_func = "<"
        ctx.depth_mask = True
        self.map_tex.use(0)
        for prog in ((self.prog_ter, self.prog_bld) if sid == 3 else (self.prog_ter,)):
            s = self._set
            prog["u_vp"].write(array("f", vp).tobytes())
            s(prog, "u_map", 0)
            s(prog, "u_scene", sid)
            s(prog, "u_scroll", float(scroll))
            s(prog, "u_time", float(env["time"]))
            s(prog, "u_drop", float(drop))
            s(prog, "u_fog", fog / (1.0 + env["alt"] * 3.0))
            s(prog, "u_sun", sun)
            s(prog, "u_sun_vis", sd)
            s(prog, "u_sun_col", sun_col)
            s(prog, "u_sky_top", env["top"])
            s(prog, "u_sky_bot", env["bot"])
            s(prog, "u_haze", env["haze"])
            s(prog, "u_night", night)
            s(prog, "u_water_a", env["water_a"])
            s(prog, "u_water_b", env["water_b"])
            s(prog, "u_span", self.city_span)
        self._set(self.prog_ter, "u_cols", float(GRIDS[self._level][1]))
        self._set(self.prog_ter, "u_rays", (3, 2, 1)[self._level])
        self.ter_vao[self._level].render(moderngl.TRIANGLES)
        if sid == 3:
            self.bld_vao.render(moderngl.TRIANGLES, instances=self.bld_n)
        ctx.disable(moderngl.DEPTH_TEST)
        ctx.depth_mask = False

    def _read_final(self, key, wait):
        """Читает кадр; без wait — с опозданием на один кадр, через буфер."""
        size = self.w * self.h * 4
        if wait:
            return self.final_fbo.read(components=4, alignment=1)
        i = self._pbo_i
        self.final_fbo.read_into(self._pbo[i], components=4, alignment=1)
        gl_core.flush()
        self._pbo_key[i] = key
        self._pbo_i = 1 - i
        if self._pbo_key[1 - i] != key:
            return self.final_fbo.read(components=4, alignment=1)
        start = time.perf_counter()
        data = self._pbo[1 - i].read(size)
        self._watch((time.perf_counter() - start) * 1000.0)
        return data

    def _frame(self, env, key, wait):
        self._env = env
        self._gy = env["gy"]
        self.w, self.h = self.scene_tex.size
        try:
            self._render_env(env)
        finally:
            self.w, self.h = self._full
        self._compose(env)
        return self._read_final(key, wait)

    def draw(self, env, key, wait=False):
        # Далёкий фон движется медленно: в меню и на самом экономном уровне
        # он обновляется через кадр, а самолёты и ракеты — каждый кадр.
        self._tick = getattr(self, "_tick", 0) + 1
        half = key == "menu" or self._level == len(self.LEVELS) - 1
        last = getattr(self, "_last", None)
        if half and not wait and self._tick % 2 and last and last[0] == key:
            return last[1]
        data = gl_core.run(self._frame, env, key, wait)
        surf = pygame.image.frombuffer(data, self._full, "RGBX")
        if pygame.display.get_surface():
            surf = surf.convert()
        self._last = (key, surf)
        return surf

    # ------------------------------------------------------ сцены игры ---

    def scene(self, theme, index, scroll, time_ms, altitude=0.0, wait=False):
        """Фон боя: карта theme, прокрутка scroll, высота altitude 0..1."""
        env = self._env_from_theme(theme, altitude, scroll * .55, time_ms)
        # прокрутка держится в пределах, где float не теряет точность
        env["exposure"] = _TWEAK.get(env["sid"], _TWEAK[0])[3]
        env["vignette"] = .30
        env["grain"] = .012
        env["aberration"] = .004
        env["bloom"] = .45
        return self.draw(env, ("scene", index), wait)

    def menu(self, time_ms, wait=False):
        """Закат над архипелагом — фон главного меню."""
        env = self._menu_env(time_ms)
        env["scroll"] = time_ms * .022
        env["vignette"] = .50
        env["aberration"] = .004
        env["grain"] = .012
        return self.draw(env, "menu", wait)

    def release(self):
        if self.ctx is None:
            return

        def free():
            for obj in list(self.__dict__.values()) + list(self.fs_vao.values()) + self._pbo + self.ter_vao:
                if hasattr(obj, "release") and hasattr(obj, "glo"):
                    obj.release()
        try:
            gl_core.run(free)
        except Exception:  # noqa: BLE001
            pass
        self.ctx = None
        self.ok = False


_worlds = {}


def get_world(size=(1200, 600)):
    """Общий экземпляр мира нужного размера или None, если GPU недоступен."""
    size = (int(size[0]), int(size[1]))
    if size not in _worlds:
        world = None
        if gl_core.available():
            world = gl_core.run(World, *size)
            if not world.ok:
                print("[world3d] 3D-мир недоступен, рисую карты в 2D:", world.error)
                world = None
        _worlds[size] = world
    return _worlds[size]


def release_world(size):
    world = _worlds.pop((int(size[0]), int(size[1])), None)
    if world is not None:
        world.release()
