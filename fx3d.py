# -*- coding: utf-8 -*-
"""Объёмные эффекты: взрывы, облака, факелы, трассеры, ударные волны.

Взрывы и облака один раз просчитываются трассировкой объёма на видеокарте
(см. gl_core) и дальше живут обычными кадрами-спрайтами: в бою они почти
ничего не стоят.  Без OpenGL explosion_frames() и cloud_sprite() вернут
None, и игра берёт прежние эффекты из cinematic.py.

Все спрайты с предумноженной альфой — рисовать с BLEND (см. константу).
"""

from __future__ import annotations

import math
import random

import pygame

import gl_core
import jet_models as jm

BLEND = pygame.BLEND_PREMULTIPLIED

FRAMES = 28
SIZES = (84, 132, 210, 320, 460)
# палитра: цвет раскалённого газа (внешний, ядро), цвет дыма, густота дыма
KINDS = {
    "fire": ((1.0, .36, .06), (1.0, .80, .42), (.115, .105, .10), 1.0),
    "heavy": ((1.0, .27, .03), (1.0, .72, .30), (.065, .058, .055), 1.55),
    "ion": ((.10, .50, 1.0), (.66, .94, 1.0), (.16, .19, .24), .55),
    "violet": ((.62, .16, 1.0), (.96, .74, 1.0), (.15, .12, .19), .55),
    "toxic": ((.16, .95, .42), (.80, 1.0, .78), (.11, .15, .12), .60),
}

_VS = """
#version 330
in vec2 in_pos; out vec2 v;
void main(){ v = in_pos; gl_Position = vec4(in_pos, 0., 1.); }
"""

_NOISE = """
uniform sampler3D u_n; uniform float u_seed;
float n3(vec3 p){ return texture(u_n, p / 32.0).r; }
float fbm(vec3 p){ return n3(p)*.52 + n3(p*2.03+7.1)*.26 + n3(p*4.1+3.7)*.14 + n3(p*8.3+1.9)*.08; }
"""

_EXPL = """
#version 330
in vec2 v; out vec4 f;
uniform float u_t; uniform vec3 u_outer; uniform vec3 u_core; uniform vec3 u_smoke; uniform float u_dense;
""" + _NOISE + """
void main(){
    float t = u_t;
    float R = .17 + .66 * (1.0 - exp(-5.2 * t)) + .10 * t;
    vec3 ro = vec3(v, 1.0); float tr = 1.0; vec3 acc = vec3(0);
    float heatK = exp(-4.1 * t) * 1.7;
    const int N = 46; float ds = 2.0 / float(N);
    float jit = fract(sin(dot(gl_FragCoord.xy, vec2(12.98, 78.23))) * 43758.5) * ds;
    for (int i = 0; i < N; i++){
        vec3 p = ro - vec3(0, 0, float(i) * ds + jit);
        p.y -= .14 * t * t;
        float r = length(p);
        if (r > 1.0) continue;
        vec3 q = p / (.42 + .75 * R);
        float n = fbm(q * 3.3 + vec3(u_seed * 13.1, u_seed * 7.3 - t * .9, t * .7));
        n = clamp((n - .5) * 2.5 + .5, 0.0, 1.0);
        float big = (fbm(p / (.25 + R) * 1.35 + u_seed * 5.1) - .5) * 2.4;
        float b = 1.0 - abs(n * 2.0 - 1.0);               // клубы
        float s = R * (.58 + .42 * mix(n, b, .5) + .62 * big) - r;
        float d = smoothstep(0.0, .16, s);
        d *= 1.0 - smoothstep(.42, 1.0, t * 1.0 + (1.0 - n) * .42 - .08);
        d *= 1.0 - smoothstep(.78, .99, r);
        if (d < .004) continue;
        float h = clamp(s / R * 1.9, 0.0, 1.0) * heatK * (.20 + 1.45 * n * n + .35 * b);
        h += heatK * .30 * smoothstep(.62, .95, n);
        vec3 em = u_outer * smoothstep(.05, .42, h) * 2.0 + u_core * smoothstep(.34, .85, h) * 2.6
                + vec3(1.0) * smoothstep(.80, 1.35, h) * 2.4;
        // дым освещён солнцем сверху и огнём изнутри
        float lit = clamp(.5 + .7 * (p.y * .7 + p.z * .5 - (n - .5)) / max(R, .2), .10, 1.25);
        vec3 sm = u_smoke * (.5 + 2.1 * lit) + u_outer * heatK * .25 * clamp(1.0 - r / R, 0.0, 1.0);
        float a = 1.0 - exp(-d * ds * 15.0 * u_dense);
        float ae = 1.0 - exp(-d * ds * 11.0);
        acc += tr * (sm * a + em * ae);
        tr *= 1.0 - a * .96;
    }
    // начальная вспышка
    float rr = length(v);
    float fl = exp(-t * 26.0);
    acc += (u_core * .6 + .4) * fl * (exp(-rr * rr * 9.0) * 1.6 + .55 * exp(-abs(v.y) * 46.0) * exp(-v.x * v.x * 5.0));
    acc += u_outer * exp(-t * 8.0) * exp(-rr * rr * 5.0) * .42;
    float edge = 1.0 - smoothstep(.86, 1.0, rr);
    acc *= edge; float al = (1.0 - tr) * edge;
    acc = 1.0 - exp(-acc * 1.35);
    f = vec4(pow(max(acc, 0.0), vec3(.72)), al);
    f.rgb = max(f.rgb, vec3(0)); f.rgb = min(f.rgb, 1.0); f.a = min(1.0, max(f.a, max(f.r, max(f.g, f.b)) + .004));
}
"""

_CLOUD = """
#version 330
in vec2 v; out vec4 f;
uniform vec3 u_light; uniform vec3 u_dark; uniform float u_flat;
""" + _NOISE + """
float dens(vec3 p){
    float e = 1.0 - length(p * vec3(1.06, 1.35 + .7 * step(p.y, -.15), 1.5));
    float n = fbm(p * vec3(3.1, 3.9, 3.1) + u_seed * 17.3);
    return clamp((e * .92 + (n - .56) * 1.55) * 3.0, 0.0, 1.0);
}
void main(){
    float tr = 1.0; vec3 acc = vec3(0);
    const int N = 44; float ds = 1.5 / float(N);
    float jit = fract(sin(dot(gl_FragCoord.xy, vec2(12.98, 78.23))) * 43758.5) * ds;
    for (int i = 0; i < N; i++){
        vec3 p = vec3(v.x, v.y * .9, .75 - float(i) * ds - jit);
        float d = dens(p); if (d < .01) continue;
        vec3 L = normalize(vec3(.35, .85, .35));
        float sh = dens(p + L * .07) + dens(p + L * .17) * 1.3 + dens(p + L * .32) * 1.5;
        float l = exp(-sh * .85);
        vec3 c = mix(u_dark, u_light, clamp(l * 1.15 + .10, 0.0, 1.0));
        float a = 1.0 - exp(-d * ds * 13.0);
        acc += tr * a * c; tr *= 1.0 - a;
        if (tr < .01) break;
    }
    float e = (1.0 - smoothstep(.80, 1.0, abs(v.x))) * (1.0 - smoothstep(.78, 1.0, abs(v.y)));
    f = vec4(acc * e, (1.0 - tr) * e);
}
"""


class _Gen:
    def __init__(self):
        import moderngl
        from array import array
        self.mgl = moderngl
        ctx = self.ctx = gl_core.context()
        rnd = random.Random(5)
        self.noise = ctx.texture3d((32, 32, 32), 1, rnd.randbytes(32 ** 3))
        self.noise.repeat_x = self.noise.repeat_y = self.noise.repeat_z = True
        self.noise.filter = (moderngl.LINEAR, moderngl.LINEAR)
        self.vbo = ctx.buffer(array("f", (-1, -1, 1, -1, -1, 1, 1, 1)).tobytes())
        self.progs = {k: ctx.program(vertex_shader=_VS, fragment_shader=fs)
                      for k, fs in (("expl", _EXPL), ("cloud", _CLOUD))}
        self.vaos = {k: ctx.vertex_array(p, [(self.vbo, "2f", "in_pos")])
                     for k, p in self.progs.items()}

    def render(self, which, size, frames):
        """frames — список наборов uniform; возвращает список байтовых кадров."""
        ctx, prog = self.ctx, self.progs[which]
        tex = ctx.texture(size, 4)
        fbo = ctx.framebuffer([tex])
        fbo.use()
        ctx.viewport = (0, 0, *size)
        ctx.disable(self.mgl.BLEND)
        ctx.disable(self.mgl.DEPTH_TEST)
        self.noise.use(0)
        out = []
        for uni in frames:
            for name, value in uni.items():
                if name in prog:
                    prog[name].value = value
            self.vaos[which].render(self.mgl.TRIANGLE_STRIP)
            out.append(fbo.read(components=4, alignment=1))
        fbo.release()
        tex.release()
        return out


_gen = None
_frames = {}
_clouds = {}


def _render(which, size, frames):
    global _gen
    if _gen is None:
        _gen = gl_core.run(_Gen)
    return [jm.screen_format(pygame.image.frombytes(d, size, "RGBA", True))
            for d in gl_core.run(_gen.render, which, size, frames)]


def _size_index(scale):
    want = 150 * max(.2, scale)
    return min(range(len(SIZES)), key=lambda i: abs(SIZES[i] - want))


def explosion_frames(scale, kind="fire", seed=0.0):
    """Кадры взрыва подходящего размера или None, если GPU нет."""
    if not gl_core.available():
        return None
    if kind not in KINDS:
        kind = "fire"
    index = _size_index(scale)
    variant = int(seed * 10) % 2 if index < 3 else 0
    key = (kind, index, variant)
    frames = _frames.get(key)
    if frames is None:
        outer, core, smoke, dense = KINDS[kind]
        size = (SIZES[index],) * 2
        try:
            frames = _render("expl", size, [
                dict(u_t=(i / (FRAMES - 1)) ** 1.25, u_outer=outer, u_core=core, u_smoke=smoke,
                     u_dense=dense, u_seed=1.0 + variant * 2.7 + index * .6)
                for i in range(FRAMES)])
        except Exception as exc:  # noqa: BLE001
            print("[fx3d] объёмные взрывы недоступны:", exc)
            frames = []
        _frames[key] = frames
    return frames or None


def cloud_sprite(width, tint=(255, 255, 255), shade=(150, 165, 190), seed=0):
    """Объёмное облако заданной ширины или None без GPU."""
    if not gl_core.available():
        return None
    width = max(60, int(width) // 40 * 40)
    key = (width, tuple(tint), tuple(shade), int(seed) % 6)
    surf = _clouds.get(key)
    if surf is None:
        if len(_clouds) > 60:
            _clouds.clear()
        try:
            surf = _render("cloud", (width, int(width * .55)), [dict(
                u_light=tuple(c / 255 for c in tint), u_dark=tuple(c / 255 for c in shade),
                u_seed=1.7 + (int(seed) % 6) * 1.31)])[0]
        except Exception as exc:  # noqa: BLE001
            print("[fx3d] объёмные облака недоступны:", exc)
            return None
        _clouds[key] = surf
    return surf


def prewarm():
    """Готовит самые частые взрывы на экране загрузки."""
    for scale in (.8, 1.4, 2.1, 3.0):
        for seed in (0.0, .1):
            explosion_frames(scale, "fire", seed)
    for kind in ("heavy", "ion", "violet"):
        explosion_frames(3.0 if kind == "heavy" else 1.4, kind)
        explosion_frames(2.1 if kind == "heavy" else .8, kind)


# ====================================================================
#  ПОПИКСЕЛЬНЫЕ СПРАЙТЫ (процессор, один раз на вид)
# ====================================================================

def _pixels(w, h, func):
    data = bytearray(w * h * 4)
    i = 0
    for y in range(h):
        for x in range(w):
            r, g, b, a = func(x + .5, y + .5)
            # альфа не меньше яркости: иначе сложение с фоном переполнится
            a = max(a, r + .004, g + .004, b + .004) if a > 0 else 0.0
            a = 0.0 if a < 0 else 1.0 if a > 1 else a
            data[i] = min(255, max(0, int(r * 255)))
            data[i + 1] = min(255, max(0, int(g * 255)))
            data[i + 2] = min(255, max(0, int(b * 255)))
            data[i + 3] = max(int(a * 255), 0)
            i += 4
    return jm.screen_format(pygame.image.frombytes(bytes(data), (w, h), "RGBA"))


_flames = {}


def _flame_base(length, half, outer, inner, phase):
    key = (length, half, outer, inner, phase)
    surf = _flames.get(key)
    if surf is None:
        if len(_flames) > 500:
            _flames.clear()
        pad = half * 2 + 3
        w, h = length + pad * 2, pad * 2
        o = [c / 255 for c in outer]
        n = [c / 255 for c in inner]

        def px(x, y):
            u = (x - pad) / length                       # 0 у сопла, 1 — хвост
            v = (y - pad) / half
            if u < 0:
                d = math.hypot(u * length / half, v)
                g = math.exp(-d * d * .9) * .55
                return o[0] * g, o[1] * g, o[2] * g, g * .6
            wid = max(0.0, 1.0 - u) ** .55 * (1.0 + .12 * math.sin(u * 9 + phase * 1.9)) * 1.05 + .12
            body = math.exp(-(v / wid) ** 2 * 1.7) * max(0.0, 1 - u) ** .9
            core = math.exp(-(v / (wid * .48)) ** 2 * 2.0) * max(0.0, 1 - u * 1.5) ** .8
            core *= .74 + .26 * math.cos(u * 26 - phase * .8)   # диски Маха
            r, g, b = (min(1.0, o[i] * body * 1.15 + n[i] * core * .95) for i in range(3))
            return r, g, b, min(1.0, body * .62 + core * .5)
        surf = _pixels(w, h, px)
        _flames[key] = surf
    return surf, half * 2 + 3


def draw_flame(target, x, y, angle, size, time_ms, outer=(255, 130, 40),
               inner=(255, 245, 190), power=1.0):
    """Факел двигателя: мягкий градиент, диски Маха, дрожание длины."""
    wave = .80 + .14 * math.sin(time_ms * .045 + x * .3) + .06 * math.sin(time_ms * .11)
    length = max(6, int(size * (4.4 + 3.4 * wave) * power) // 3 * 3)
    half = max(2, int(round(size * .62)))
    phase = int(time_ms / 45) % 4
    surf, pad = _flame_base(length, half, tuple(outer[:3]), tuple(inner[:3]), phase)
    deg = int(round(-math.degrees(angle) / 6.0)) * 6 % 360
    if deg:
        key = (length, half, tuple(outer[:3]), tuple(inner[:3]), phase, deg)
        rot = _flames.get(key)
        if rot is None:
            rot = _flames[key] = pygame.transform.rotozoom(surf, deg, 1.0)
        surf = rot
    off = length * .5
    rect = surf.get_rect(center=(int(round(x + math.cos(angle) * off)),
                                 int(round(y + math.sin(angle) * off))))
    target.blit(surf, rect, special_flags=BLEND)


_shots = {}


def tracer(style, color, core, length, half, angle=0.0):
    """Спрайт снаряда: острая светящаяся трасса или сгусток плазмы."""
    deg = int(round(-math.degrees(angle) / 5.0)) * 5 % 360
    key = (style, tuple(color[:3]), tuple(core[:3]), int(length), round(half, 1), deg)
    surf = _shots.get(key)
    if surf is not None:
        return surf
    if len(_shots) > 400:
        _shots.clear()
    c = [v / 255 for v in color[:3]]
    k = [v / 255 for v in core[:3]]
    glow = half * 3.2
    w, h = int(length + glow * 2), int(glow * 2)
    w, h = w + w % 2, h + h % 2
    orb = style in ("plasma", "pulse", "orb")

    def px(x, y):
        dx, dy = x - w / 2, y - h / 2
        if orb:
            d = math.hypot(dx, dy) / half
            body = math.exp(-d * d * .55)
            hot = math.exp(-d * d * 2.6)
            ring = math.exp(-((d - 1.55) * 3.2) ** 2) * (.5 if style == "plasma" else .0)
            a = body * .75 + ring
        else:
            u = (dx + length / 2) / length               # 0 хвост, 1 нос
            over = max(0.0, abs(dx) - length / 2)
            taper = (.25 + .75 * max(0.0, min(1.0, u)) ** .8)
            d = math.hypot(dy / (half * taper), over / (half * .9))
            fade = max(0.0, min(1.0, u * 1.15)) ** 1.25
            body = math.exp(-d * d * .55) * (.15 + .85 * fade)
            hot = math.exp(-d * d * 3.0) * fade
            a = body * .7
        rim = max(0.0, 1 - math.hypot(dx / (w / 2), dy / (h / 2)) ** 4)
        body, hot, a = body * rim, hot * rim, a * rim
        r, g, b = (min(1.0, c[i] * (body if not orb else a) * 1.05 + k[i] * hot) for i in range(3))
        return r, g, b, min(1.0, a + hot * .5)
    surf = _pixels(w, h, px)
    if deg:
        surf = pygame.transform.rotozoom(surf, deg, 1.0)
    _shots[key] = surf
    return surf


_rings = {}


def _ring_base(color):
    base = _rings.get(color)
    if base is None:
        c = [v / 255 for v in color]

        def px(x, y):
            d = math.hypot(x - 64, y - 64) / 62
            if d > 1:
                return 0, 0, 0, 0
            e = math.exp(-((d - .90) * 15) ** 2) + .30 * max(0.0, d) ** 7 * (1 if d < .9 else 0)
            return c[0] * e, c[1] * e, c[2] * e, e * .55
        base = _rings[color] = _pixels(128, 128, px)
    return base


def draw_ring(target, x, y, radius, color, alpha):
    """Ударная волна: тонкий светящийся фронт с прозрачным «стеклом» внутри."""
    radius = max(3, int(radius) // 5 * 5)
    level = max(1, min(10, int(alpha / 20)))
    key = (tuple(color[:3]), radius, level)
    surf = _rings.get(key)
    if surf is None:
        if len(_rings) > 420:
            _rings.clear()
        surf = pygame.transform.smoothscale(_ring_base(tuple(color[:3])), (radius * 2, radius * 2))
        v = int(level * 22)
        surf.fill((v, v, v, v), special_flags=pygame.BLEND_RGBA_MULT)
        _rings[key] = surf
    target.blit(surf, (int(x) - radius, int(y) - radius), special_flags=BLEND)
