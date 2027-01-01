# -*- coding: utf-8 -*-
"""GPU-частицы для «Небесного штурма».

Если в окружении доступен moderngl, все эффекты частиц (взрывы, дым,
искры, обломки, следы ракет и атмосферная пыль/снег/угли/ледяная крошка)
рисуются на видеокарте: инстансинг квадов + процедурные шейдеры в один
FBO и один blit на кадр.  Если moderngl недоступен или контекст не
создался, используется программный рендер на кэшированных спрайтах с
той же математикой затухания — игра работает как прежде.

Использование:

    fx = get_particle_renderer(WIDTH, HEIGHT)
    fx.draw(screen, particles, ox, oy, ambient=weights,
            time_s=..., scroll=...)
"""

from __future__ import annotations

import math
import os
import random
import time
from array import array

import pygame

import gl_core

MAX_PARTICLES = 512
AMBIENT_INSTANCES = 192

# --------------------------------------------------------------------
#  GLSL
# --------------------------------------------------------------------

_QUAD_VS = """
#version 330
uniform vec2 u_res;
in vec2 in_corner;
in vec2 in_pos;
in vec2 in_size;
in vec2 in_dir;
in vec4 in_color;
in vec4 in_meta;
out vec2 v_px;
flat out vec4 v_color;
flat out vec4 v_meta;
void main() {
    vec2 local = in_corner;
    vec2 off = vec2(local.x * in_size.x, local.y * in_size.y);
    vec2 world = in_pos + vec2(off.x * in_dir.x - off.y * in_dir.y,
                               off.x * in_dir.y + off.y * in_dir.x);
    vec2 clip = vec2(world.x / u_res.x * 2.0 - 1.0,
                     1.0 - world.y / u_res.y * 2.0);
    gl_Position = vec4(clip, 0.0, 1.0);
    v_px = off;
    v_color = in_color;
    v_meta = in_meta;
}
"""

_PARTICLE_FS = """
#version 330
in vec2 v_px;
flat in vec4 v_color;
flat in vec4 v_meta;
out vec4 f_color;

float soft(float k, float p) {
    return pow(max(k, 0.0), p);
}

void main() {
    int mode = int(v_meta.x + 0.5);
    float t = v_meta.y;
    float p1 = v_meta.z;
    float p2 = v_meta.w;
    vec3 C = v_color.rgb;
    vec4 out_col = vec4(0.0);

    if (mode == 0) {
        // мягкое свечение (glow)
        float r = length(v_px) / max(p1, 1.0);
        float k = 1.0 - r;
        if (k <= 0.0) discard;
        float a = soft(k, 2.0) * 0.42 * v_color.a;
        out_col = vec4(C * a, a * 0.55);
    } else if (mode == 1) {
        // огненный шар: ореол + тёплое ядро + белый центр
        float rad = length(v_px);
        float R = max(p1, 1.0);          // полный радиус ореола
        float R0 = max(p2, 1.0);         // базовый радиус огня
        float ko = 1.0 - rad / R;
        if (ko <= 0.0) discard;
        float a_out = soft(ko, 2.0) * 0.50;
        vec3 col = C * a_out;
        float a_all = a_out * 0.55;

        float ki = 1.0 - rad / (R0 * 0.62);
        if (ki > 0.0) {
            float ai = soft(ki, 1.7) * (170.0 * (0.35 + 0.65 * t) / 255.0);
            vec3 inner = mix(C, vec3(1.0), 0.35);
            col += inner * ai;
            a_all += ai * 0.80;
        }
        if (t > 0.5) {
            float kc = 1.0 - rad / (R0 * 0.30);
            if (kc > 0.0) {
                float ac = soft(kc, 1.5) * (210.0 * (t - 0.5) / 0.5 / 255.0);
                col += vec3(1.0, 0.99, 0.86) * ac;
                a_all += ac * 0.70;
            }
        }
        out_col = vec4(col, clamp(a_all, 0.0, 1.0));
    } else if (mode == 2) {
        // дым: мягкий клуб
        float r = length(v_px) / max(p1, 1.0);
        float k = 1.0 - r;
        if (k <= 0.0) discard;
        float a = clamp(soft(k, 1.6) * 1.55 * v_color.a, 0.0, 1.0);
        out_col = vec4(C * a, a);
    } else if (mode == 3) {
        // след ракеты: серый шлейф + белое ядро у сопла
        float rad = length(v_px);
        float R = max(p1, 1.0);
        float k = 1.0 - rad / R;
        if (k <= 0.0) discard;
        float a = clamp(soft(k, 1.6) * 1.55 * v_color.a, 0.0, 1.0);
        vec3 col = C * a;
        float a_all = a;
        if (t > 0.55) {
            float kc = 1.0 - rad / (R * 0.36);
            if (kc > 0.0) {
                float ac = soft(kc, 1.5) * (110.0 * (t - 0.55) / 0.45 / 255.0);
                col += vec3(1.0, 1.0, 0.98) * ac;
                a_all = clamp(a_all + ac * 0.65, 0.0, 1.0);
            }
        }
        out_col = vec4(col, a_all);
    } else if (mode == 4) {
        // обломок: тёмная капсула + яркая грань
        float L = p1;
        float thick = max(p2, 1.5);
        float half_t = thick * 0.5;
        vec2 q = vec2(max(abs(v_px.x) - L, 0.0), v_px.y);
        float d = length(q);
        if (d > half_t + 1.2) discard;
        float body = clamp(half_t + 0.6 - d, 0.0, 1.0);
        vec3 dark = C * 0.62;
        float x1 = v_px.x / L;
        float bright = 0.0;
        if (x1 > -0.4 && x1 < 0.6) {
            bright = clamp(1.35 - abs(v_px.y), 0.0, 1.0);
        }
        vec3 col = mix(dark, C, bright * 0.85);
        float a = body * 0.95;
        out_col = vec4(col * a, a);
    } else {
        // искра: сужающийся хвост по скорости + яркая точка в голове
        float L = p1;
        float dotR = max(p2, 1.0);
        float thick = max(1.0, dotR * 1.8);
        float along = (v_px.x + L) / max(2.0 * L, 0.001);
        vec3 col = vec3(0.0);
        float a_all = 0.0;
        if (along >= 0.0 && along <= 1.0) {
            float th = thick * (0.35 + 0.65 * along);
            float edge = clamp(th - abs(v_px.y) + 0.6, 0.0, 1.0);
            float tail = pow(along, 0.8);
            float a = edge * tail * 0.95;
            col += mix(C, vec3(1.0), 0.35) * a;
            a_all += a * 0.7;
        }
        float hd = length(vec2(v_px.x - L, v_px.y));
        if (hd < dotR + 1.0) {
            float ha = clamp(dotR + 0.5 - hd, 0.0, 1.0) * 0.95;
            col += vec3(1.0, 0.98, 0.86) * ha;
            a_all += ha * 0.75;
        }
        if (a_all <= 0.0) discard;
        out_col = vec4(col, clamp(a_all, 0.0, 1.0));
    }
    // swizzle BGR, чтобы кадр сразу читался как BGRA-поверхность pygame
    f_color = vec4(out_col.bgr, out_col.a);
}
"""

_AMBIENT_VS = """
#version 330
uniform vec2 u_res;
uniform float u_time;
uniform float u_scroll;
uniform vec4 u_weights;   // пыль, снег, угли, ледяная крошка
in vec2 in_corner;
in vec4 in_seed;          // x0, y0, speed, parallax
in vec4 in_shape;         // size, kind(0..3), phase, brightness
out vec2 v_px;
flat out vec4 v_color;
flat out vec4 v_meta;
void main() {
    float kind = in_shape.y;
    float w = kind < 0.5 ? u_weights.x :
              kind < 1.5 ? u_weights.y :
              kind < 2.5 ? u_weights.z : u_weights.w;
    if (w <= 0.002) {
        gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
        v_px = vec2(0.0);
        v_color = vec4(0.0);
        v_meta = vec4(0.0);
        return;
    }
    float margin = 48.0;
    float W = u_res.x + margin * 2.0;
    float H = u_res.y + margin * 2.0;
    float t = u_time;
    float speed = in_seed.z;
    vec2 p;
    float size = in_shape.x;
    if (kind < 0.5) {
        // пыль/брызги: медленно дрейфуют влево, слегка покачиваясь
        p.x = mod(in_seed.x * W - t * speed * 34.0 - u_scroll * in_seed.w, W) - margin;
        p.y = in_seed.y * H + sin(t * speed * 1.7 + in_shape.z) * 9.0;
    } else if (kind < 1.5) {
        // снег: падает вниз и уносится влево
        p.x = mod(in_seed.x * W - t * speed * 22.0 - u_scroll * in_seed.w, W) - margin;
        p.y = mod(in_seed.y * H + t * speed * 62.0, H) - margin;
        p.x += sin(t * 0.9 + in_shape.z) * 14.0;
    } else if (kind < 2.5) {
        // угли/искры: поднимаются вверх
        p.x = mod(in_seed.x * W - t * speed * 26.0 - u_scroll * in_seed.w, W) - margin;
        p.y = mod(in_seed.y * H - t * speed * 78.0, H) - margin;
        p.x += sin(t * 2.1 + in_shape.z) * 7.0;
    } else {
        // ледяная крошка на высоте: быстрый косой поток
        p.x = mod(in_seed.x * W - t * speed * 190.0 - u_scroll * in_seed.w, W) - margin;
        p.y = mod(in_seed.y * H + t * speed * 22.0, H) - margin;
    }
    float flicker = 0.72 + 0.28 * sin(t * (1.3 + speed) + in_shape.z * 3.1);
    float bright = in_shape.w * w * flicker;
    vec2 off = in_corner * size * 4.0;
    vec2 world = p + off;
    vec2 clip = vec2(world.x / u_res.x * 2.0 - 1.0,
                     1.0 - world.y / u_res.y * 2.0);
    gl_Position = vec4(clip, 0.0, 1.0);
    v_px = in_corner;
    if (kind < 0.5) {
        v_color = vec4(1.0, 0.93, 0.80, bright * 0.42);   // тёплая пыль
    } else if (kind < 1.5) {
        v_color = vec4(0.93, 0.97, 1.0, bright * 0.85);   // снежинки
    } else if (kind < 2.5) {
        v_color = vec4(1.0, 0.62, 0.24, bright * 0.95);   // угли
    } else {
        v_color = vec4(0.78, 0.88, 1.0, bright * 0.75);   // ледяная крошка
    }
    v_meta = vec4(kind, 0.0, 0.0, 0.0);
}
"""

_AMBIENT_FS = """
#version 330
in vec2 v_px;
flat in vec4 v_color;
flat in vec4 v_meta;
out vec4 f_color;
void main() {
    float kind = v_meta.x;
    float a;
    if (kind < 1.5) {
        float r = length(v_px);
        float k = 1.0 - r;
        if (k <= 0.0) discard;
        a = pow(k, 2.4) * v_color.a;
    } else if (kind < 2.5) {
        // уголёк: маленькое горячее ядро
        float r = length(v_px);
        float k = 1.0 - r;
        if (k <= 0.0) discard;
        a = pow(k, 1.6) * v_color.a;
    } else {
        // ледяная крошка: вытянутая искорка по диагонали
        vec2 q = vec2(v_px.x * 0.55 + v_px.y * 0.85,
                      -v_px.x * 0.85 + v_px.y * 0.55);
        q.y *= 3.2;
        float r = length(q);
        float k = 1.0 - r;
        if (k <= 0.0) discard;
        a = pow(k, 1.8) * v_color.a;
    }
    vec3 C = v_color.rgb;
    f_color = vec4((C * a).bgr, a * 0.55);
}
"""


def _make_ambient_seeds(count=AMBIENT_INSTANCES):
    """Детерминированные стартовые параметры фоновых частиц."""
    rng = random.Random(20261230)
    seeds = array("f")
    for i in range(count):
        kind = i % 4
        x0 = rng.random()
        y0 = rng.random()
        speed = 0.55 + rng.random() * 0.9
        parallax = 0.15 + rng.random() * 0.5
        size = (0.7 + rng.random() * 1.1) if kind != 1 else (1.0 + rng.random() * 1.5)
        phase = rng.random() * 6.283
        brightness = 0.55 + rng.random() * 0.45
        seeds.extend((x0, y0, speed, parallax, size, float(kind), phase, brightness))
    return seeds


def _clamp01(v):
    return 0.0 if v < 0.0 else 1.0 if v > 1.0 else v


def _lighten(color, amount):
    return tuple(min(255, int(c + (255 - c) * amount)) for c in color[:3])


# --------------------------------------------------------------------
#  GPU-рендер (moderngl)
# --------------------------------------------------------------------

class _GLRenderer:
    name = "GPU (moderngl / OpenGL)"

    def __init__(self, width, height):
        import moderngl
        self.mgl = moderngl
        self.width = int(width)
        self.height = int(height)
        self.ctx = None
        self.prog = None
        self.amb_prog = None
        self.fbo = None
        self.surface = None
        self._need_convert = None
        self._pbo = None
        self._frame_no = 0
        self._last_read = -1.0
        self._init_context()
        self._init_resources()

    # -- инициализация ------------------------------------------------

    def _init_context(self):
        # общий контекст игры; сам рендер всегда выполняется в потоке gl_core
        self.ctx = gl_core.context()
        if self.ctx is None:
            raise RuntimeError("OpenGL недоступен: %s" % (gl_core.error,))

    def _init_resources(self):
        ctx = self.ctx
        self.prog = ctx.program(vertex_shader=_QUAD_VS,
                                fragment_shader=_PARTICLE_FS)
        self.amb_prog = ctx.program(vertex_shader=_AMBIENT_VS,
                                    fragment_shader=_AMBIENT_FS)

        quad = ctx.buffer(array("f", (-1.0, -1.0, 1.0, -1.0,
                                      -1.0, 1.0, 1.0, 1.0)).tobytes())
        self.quad_vbo = quad

        # 14 float на частицу: pos(2) size(2) dir(2) color(4) meta(4)
        self.inst_vbo = ctx.buffer(reserve=MAX_PARTICLES * 14 * 4,
                                   dynamic=True)
        self.particles_vao = ctx.vertex_array(self.prog, [])
        loc = self._locations(self.prog)
        stride = 14 * 4
        self.particles_vao.bind(loc["in_corner"], "f", quad, "2f", 0, 0, 0)
        self.particles_vao.bind(loc["in_pos"], "f", self.inst_vbo, "2f",
                                0, stride, 1)
        self.particles_vao.bind(loc["in_size"], "f", self.inst_vbo, "2f",
                                8, stride, 1)
        self.particles_vao.bind(loc["in_dir"], "f", self.inst_vbo, "2f",
                                16, stride, 1)
        self.particles_vao.bind(loc["in_color"], "f", self.inst_vbo, "4f",
                                24, stride, 1)
        self.particles_vao.bind(loc["in_meta"], "f", self.inst_vbo, "4f",
                                40, stride, 1)

        self.amb_vbo = ctx.buffer(_make_ambient_seeds().tobytes())
        self.amb_vao = ctx.vertex_array(self.amb_prog, [])
        aloc = self._locations(self.amb_prog)
        self.amb_vao.bind(aloc["in_corner"], "f", quad, "2f", 0, 0, 0)
        self.amb_vao.bind(aloc["in_seed"], "f", self.amb_vbo, "4f",
                          0, 32, 1)
        self.amb_vao.bind(aloc["in_shape"], "f", self.amb_vbo, "4f",
                          16, 32, 1)

        self.tex = ctx.texture((self.width, self.height), 4)
        self.fbo = ctx.framebuffer(color_attachments=[self.tex])
        self.fbo.use()
        ctx.viewport = (0, 0, self.width, self.height)

    @staticmethod
    def _locations(prog):
        result = {}
        fallback = None
        for name in ("in_corner", "in_pos", "in_size", "in_dir",
                     "in_color", "in_meta", "in_seed", "in_shape"):
            try:
                attr = prog[name]
                loc = attr.location
            except Exception:  # noqa: BLE001
                if fallback is None:
                    fallback = getattr(prog, "_attribute_locations", {})
                loc = fallback.get(name)
            if loc is not None:
                result[name] = int(loc)
        return result

    # -- упаковка частиц ----------------------------------------------

    def _pack(self, particles, ox, oy):
        buf = array("f")
        n = 0
        for p in particles:
            if p.life <= 0:
                continue
            if n >= MAX_PARTICLES:
                break
            t = _clamp01(p.life / p.max_life)
            col = p.color
            r = col[0] / 255.0
            g = col[1] / 255.0
            b = col[2] / 255.0
            cx = p.x + ox
            cy = p.y + oy
            kind = p.kind
            dirx, diry = 1.0, 0.0
            if kind == "glow":
                rad = max(2.0, p.size * (0.35 + 0.65 * t))
                hw = hh = rad
                a = 1.0
                meta = (0.0, t, rad, 0.0)
            elif kind == "fire":
                r0 = max(3.0, p.size * (0.45 + 0.75 * t))
                rad = r0 + 6.0
                hw = hh = rad
                a = 1.0
                meta = (1.0, t, rad, r0)
            elif kind == "smoke":
                rad = max(2.0, p.size * (1.5 - 0.5 * t))
                hw = hh = rad
                a = 55.0 * t / 255.0
                meta = (2.0, t, rad, 0.0)
            elif kind == "trail":
                rad = max(2.0, p.size * (1.15 + 0.75 * (1.0 - t)))
                hw = hh = rad
                a = 105.0 * (t ** 0.55) / 255.0
                meta = (3.0, t, rad, 0.0)
            elif kind == "debris":
                length = max(2.0, p.size * (0.7 + 0.5 * t))
                thick = max(2.0, p.size * 0.45)
                ang = p.rot
                dirx, diry = math.cos(ang), math.sin(ang)
                hw = length + thick * 0.5 + 2.0
                hh = thick * 0.5 + 2.0
                a = 1.0
                meta = (4.0, t, length, thick)
            elif kind == "spark":
                sp = math.hypot(p.vx, p.vy)
                if sp > 1e-4:
                    dirx = p.vx / sp
                    diry = p.vy / sp
                length = 1.5 + min(10.0, sp * 1.4)
                dot_r = max(1.0, p.size * 0.18)
                thick = max(1.0, min(3.0, p.size * 0.35))
                half_len = max(length * 0.5, dot_r * 0.6 + 1.0)
                # голова искры — в точке частицы, хвост тянется против скорости
                cx -= dirx * half_len
                cy -= diry * half_len
                hw = half_len + dot_r + 2.0
                hh = max(dot_r, thick * 0.5) + 2.5
                a = 1.0
                meta = (5.0, t, half_len, dot_r)
            else:
                continue
            buf.extend((cx, cy, hw, hh, dirx, diry,
                        r, g, b, a,
                        meta[0], meta[1], meta[2], meta[3]))
            n += 1
        return buf, n

    # -- рендер -------------------------------------------------------

    def draw(self, screen, particles, ox, oy, ambient, time_s, scroll):
        w_dust, w_snow, w_ember, w_ice = ambient
        has_ambient = max(w_dust, w_snow, w_ember, w_ice) > 0.002
        if not particles and not has_ambient:
            return
        data = gl_core.run(self._render, particles, ox, oy,
                           (w_dust, w_snow, w_ember, w_ice), has_ambient,
                           time_s, scroll)
        surf = pygame.image.frombuffer(data, (self.width, self.height), "BGRA")
        if self._need_convert is None:
            try:
                self._need_convert = (tuple(screen.get_masks()[:3])
                                      != tuple(surf.get_masks()[:3]))
            except Exception:  # noqa: BLE001
                self._need_convert = False
        if self._need_convert:
            surf = surf.convert_alpha()
        screen.blit(surf, (0, 0), special_flags=pygame.BLEND_PREMULTIPLIED)

    def _render(self, particles, ox, oy, ambient, has_ambient, time_s, scroll):
        """Рисует частицы в буфер; выполняется в GL-потоке."""
        w_dust, w_snow, w_ember, w_ice = ambient
        ctx = self.ctx
        ctx.viewport = (0, 0, self.width, self.height)
        self.fbo.use()
        ctx.clear(0.0, 0.0, 0.0, 0.0)
        ctx.enable(ctx.BLEND)
        ctx.blend_func = (self.mgl.ONE, self.mgl.ONE_MINUS_SRC_ALPHA)
        ctx.disable(ctx.DEPTH_TEST)
        ctx.disable(ctx.CULL_FACE)

        # --- атмосферная пыль / снег / угли / лёд ---
        if has_ambient:
            prog = self.amb_prog
            prog["u_res"].value = (float(self.width), float(self.height))
            prog["u_time"].value = float(time_s)
            prog["u_scroll"].value = float(scroll)
            prog["u_weights"].value = (float(w_dust), float(w_snow),
                                       float(w_ember), float(w_ice))
            self.amb_vao.render(self.mgl.TRIANGLE_STRIP, vertices=4,
                                instances=AMBIENT_INSTANCES)

        # --- частицы ---
        if particles:
            buf, n = self._pack(particles, ox, oy)
            if n > 0:
                self.inst_vbo.write(buf.tobytes())
                self.prog["u_res"].value = (float(self.width),
                                            float(self.height))
                self.particles_vao.render(self.mgl.TRIANGLE_STRIP,
                                          vertices=4, instances=n)

        ctx.disable(ctx.BLEND)
        # Чтение через два буфера: кадр частиц отстаёт на 1/60 с, зато
        # процессор не простаивает, пока видеокарта дорисовывает мир.
        size = self.width * self.height * 4
        if self._pbo is None:
            self._pbo = [ctx.buffer(reserve=size, dynamic=True) for _ in range(2)]
        now, self._frame_no = time.perf_counter(), self._frame_no + 1
        i = self._frame_no % 2
        self.fbo.read_into(self._pbo[i], components=4, alignment=1)
        gl_core.flush()
        fresh, self._last_read = now - self._last_read < .12, now
        return self._pbo[1 - i if fresh else i].read(size)

    def release(self):
        try:
            gl_core.run(self._free)
        except Exception:  # noqa: BLE001
            pass

    def _free(self):
        for buf in self._pbo or ():
            buf.release()
        self._pbo = None
        for name in ("particles_vao", "amb_vao", "prog", "amb_prog",
                     "inst_vbo", "amb_vbo", "quad_vbo", "fbo", "tex"):
            obj = getattr(self, name, None)
            if obj is not None:
                try:
                    obj.release()
                except Exception:  # noqa: BLE001
                    pass
                setattr(self, name, None)


# --------------------------------------------------------------------
#  Программный fallback (без moderngl)
# --------------------------------------------------------------------

class _SoftRenderer:
    """CPU-рендер на premultiplied-спрайтах с той же математикой, что в шейдере."""

    name = "CPU fallback (pygame)"

    def __init__(self, width, height):
        self.width = int(width)
        self.height = int(height)
        self._base_cache = {}
        self._scaled_cache = {}
        self._ice_cache = {}
        self._motes = _make_ambient_seeds()

    # -- спрайты ------------------------------------------------------

    @staticmethod
    def _rad_bucket(radius):
        rad = max(2, int(round(radius)))
        if rad <= 6:
            return rad
        if rad <= 16:
            return int(round(rad / 2.0)) * 2
        if rad <= 32:
            return int(round(rad / 4.0)) * 4
        return int(round(rad / 6.0)) * 6

    @staticmethod
    def _qcolor(color):
        # 5 бит на канал: убирает десятки почти одинаковых цветов,
        # из-за которых раньше распухали и сбрасывались кэши спрайтов
        return tuple(min(255, ((int(v) + 4) // 8) * 8) for v in color[:3])

    def _base(self, color, radius, power, rgb_max, alpha_max):
        rad = self._rad_bucket(radius)
        color = self._qcolor(color)
        key = (color, rad, power,
               int(round(rgb_max * 255)), int(round(alpha_max * 255)))
        spr = self._base_cache.get(key)
        if spr is None:
            if len(self._base_cache) > 1500:
                self._base_cache.clear()
                self._scaled_cache.clear()
            size = rad * 2
            spr = pygame.Surface((size, size), pygame.SRCALPHA)
            cr, cg, cb = color
            for r in range(rad, 0, -1):
                k = 1.0 - r / rad
                f = k ** power
                rr = int(cr * rgb_max * f)
                gg = int(cg * rgb_max * f)
                bb = int(cb * rgb_max * f)
                aa = int(255.0 * alpha_max * f)
                if aa > 0 or rr > 0:
                    pygame.draw.circle(spr, (rr, gg, bb, aa), (rad, rad), r)
            self._base_cache[key] = spr
        return spr, rad, key

    _SCALE_BUCKETS = 16

    def _scaled(self, base, key, rad, scale):
        scale = _clamp01(scale)
        if scale >= 0.985:
            return base, rad
        nb = self._SCALE_BUCKETS
        bucket = max(1, min(nb, int(round(scale * float(nb)))))
        skey = (key, bucket)
        spr = self._scaled_cache.get(skey)
        if spr is None:
            if len(self._scaled_cache) > 6000:
                self._scaled_cache.clear()
            spr = base.copy()
            v = int(round(255.0 * bucket / float(nb)))
            spr.fill((v, v, v, v), special_flags=pygame.BLEND_RGBA_MULT)
            self._scaled_cache[skey] = spr
        return spr, rad

    def _blit(self, screen, color, cx, cy, radius, power, rgb_max,
              alpha_max, scale=1.0):
        if scale <= 0.004 or radius < 0.5:
            return
        base, rad, key = self._base(color, radius, power, rgb_max, alpha_max)
        spr, rad = self._scaled(base, key, rad, scale)
        screen.blit(spr, (int(round(cx - rad)), int(round(cy - rad))),
                    special_flags=pygame.BLEND_PREMULTIPLIED)

    # -- частицы ------------------------------------------------------

    def draw(self, screen, particles, ox, oy, ambient, time_s, scroll):
        self._draw_ambient(screen, ambient, time_s, scroll)
        if not particles:
            return
        for p in particles:
            if p.life <= 0:
                continue
            t = _clamp01(p.life / p.max_life)
            cx = p.x + ox
            cy = p.y + oy
            col = p.color[:3]
            kind = p.kind
            if kind == "glow":
                rad = max(2.0, p.size * (0.35 + 0.65 * t))
                self._blit(screen, col, cx, cy, rad, 2.0, 0.42, 0.231)
            elif kind == "fire":
                r0 = max(3.0, p.size * (0.45 + 0.75 * t))
                self._blit(screen, col, cx, cy, r0 + 6.0, 2.0, 0.50, 0.275)
                self._blit(screen, _lighten(col, 0.35), cx, cy, r0 * 0.62,
                           1.7, 170.0 / 255.0, 170.0 / 255.0 * 0.80,
                           0.35 + 0.65 * t)
                if t > 0.5:
                    self._blit(screen, (255, 252, 224), cx, cy, r0 * 0.30,
                               1.5, 210.0 / 255.0, 210.0 / 255.0 * 0.70,
                               (t - 0.5) / 0.5)
            elif kind == "smoke":
                rad = max(2.0, p.size * (1.5 - 0.5 * t))
                lvl = min(1.0, 1.55 * 55.0 / 255.0)
                self._blit(screen, col, cx, cy, rad, 1.6, lvl, lvl, t)
            elif kind == "trail":
                rad = max(2.0, p.size * (1.15 + 0.75 * (1.0 - t)))
                lvl = min(1.0, 1.55 * 105.0 / 255.0)
                self._blit(screen, col, cx, cy, rad, 1.6, lvl, lvl,
                           t ** 0.55)
                if t > 0.55:
                    self._blit(screen, (255, 255, 250), cx, cy, rad * 0.36,
                               1.5, 110.0 / 255.0, 110.0 / 255.0 * 0.65,
                               (t - 0.55) / 0.45)
            elif kind == "debris":
                self._draw_debris(screen, p, col, cx, cy, t)
            elif kind == "spark":
                self._draw_spark(screen, p, col, cx, cy)

    def _draw_debris(self, screen, p, col, cx, cy, t):
        length = max(2.0, p.size * (0.7 + 0.5 * t))
        ang = p.rot
        dx = math.cos(ang) * length
        dy = math.sin(ang) * length
        dark = (int(col[0] * 0.62), int(col[1] * 0.62), int(col[2] * 0.62))
        thick = max(2, int(p.size * 0.45))
        pygame.draw.line(screen, dark,
                         (int(round(cx - dx)), int(round(cy - dy))),
                         (int(round(cx + dx)), int(round(cy + dy))), thick)
        pygame.draw.line(screen, col,
                         (int(round(cx - dx * 0.4)), int(round(cy - dy * 0.4))),
                         (int(round(cx + dx * 0.6)), int(round(cy + dy * 0.6))),
                         max(1, thick // 2))

    def _draw_spark(self, screen, p, col, cx, cy):
        sp = math.hypot(p.vx, p.vy)
        length = 1.5 + min(10.0, sp * 1.4)
        if sp > 1e-4:
            ux, uy = p.vx / sp, p.vy / sp
        else:
            ux, uy = 1.0, 0.0
        w = max(1, min(3, int(p.size * 0.35)))
        hx, hy = int(round(cx)), int(round(cy))
        pygame.draw.line(screen, col, (hx, hy),
                         (int(round(cx - ux * length)),
                          int(round(cy - uy * length))), w)
        pygame.draw.circle(screen, (255, 250, 220), (hx, hy),
                           max(1, int(p.size * 0.18)))

    # -- фоновая взвесь -----------------------------------------------

    def _draw_ambient(self, screen, weights, time_s, scroll):
        w_dust, w_snow, w_ember, w_ice = weights
        if max(w_dust, w_snow, w_ember, w_ice) <= 0.002:
            return
        seeds = self._motes
        W = self.width
        H = self.height
        m = 48.0
        WW = W + m * 2.0
        HH = H + m * 2.0
        t = time_s
        for i in range(AMBIENT_INSTANCES):
            base = i * 8
            x0 = seeds[base]
            y0 = seeds[base + 1]
            speed = seeds[base + 2]
            par = seeds[base + 3]
            size = seeds[base + 4]
            kind = int(seeds[base + 5] + 0.5)
            phase = seeds[base + 6]
            bright = seeds[base + 7]
            w = weights[kind]
            if w <= 0.002:
                continue
            if kind == 0:
                px = (x0 * WW - t * speed * 34.0 - scroll * par) % WW - m
                py = y0 * HH + math.sin(t * speed * 1.7 + phase) * 9.0
            elif kind == 1:
                px = (x0 * WW - t * speed * 22.0 - scroll * par) % WW - m
                py = (y0 * HH + t * speed * 62.0) % HH - m
                px += math.sin(t * 0.9 + phase) * 14.0
            elif kind == 2:
                px = (x0 * WW - t * speed * 26.0 - scroll * par) % WW - m
                py = (y0 * HH - t * speed * 78.0) % HH - m
                px += math.sin(t * 2.1 + phase) * 7.0
            else:
                px = (x0 * WW - t * speed * 190.0 - scroll * par) % WW - m
                py = (y0 * HH + t * speed * 22.0) % HH - m
            flick = 0.72 + 0.28 * math.sin(t * (1.3 + speed) + phase * 3.1)
            s = bright * w * flick
            if s <= 0.008:
                continue
            if kind == 0:
                self._blit(screen, (255, 237, 204), px, py, size * 4.0,
                           2.4, 0.42, 0.231, s)
            elif kind == 1:
                self._blit(screen, (237, 247, 255), px, py, size * 4.0,
                           2.4, 0.85, 0.4675, s)
            elif kind == 2:
                self._blit(screen, (255, 158, 61), px, py, size * 4.0,
                           1.6, 0.95, 0.5225, s)
            else:
                self._blit_ice(screen, px, py, size * 4.0, min(1.0, s))

    def _blit_ice(self, screen, px, py, radius, scale):
        rad = self._rad_bucket(radius)
        bucket = max(1, min(16, int(round(_clamp01(scale) * 16.0))))
        key = (rad, bucket)
        spr = self._ice_cache.get(key)
        if spr is None:
            if len(self._ice_cache) > 2000:
                self._ice_cache.clear()
            surf = pygame.Surface((rad * 2, rad * 2), pygame.SRCALPHA)
            s = bucket / 16.0
            rr = int(199 * 0.75 * s)
            gg = int(224 * 0.75 * s)
            bb = int(255 * 0.75 * s)
            aa = int(255 * 0.4125 * s)
            ax, ay = 0.55, 0.85
            bx, by = -0.85, 0.55
            a_len = rad * 0.95
            b_len = rad * 0.30
            pts = []
            for i in range(14):
                ang = i * (math.pi * 2.0) / 14.0
                ca, sa = math.cos(ang), math.sin(ang)
                pts.append((int(round(rad + ca * a_len * ax + sa * b_len * bx)),
                            int(round(rad + ca * a_len * ay + sa * b_len * by))))
            pygame.draw.polygon(surf, (rr, gg, bb, aa), pts)
            # мягкое ядро
            pygame.draw.circle(surf, (min(255, rr + 40), min(255, gg + 30),
                                      min(255, bb + 15), min(255, aa + 30)),
                               (rad, rad), max(1, rad // 4))
            self._ice_cache[key] = surf
            spr = surf
        screen.blit(spr, (int(round(px - rad)), int(round(py - rad))),
                    special_flags=pygame.BLEND_PREMULTIPLIED)


# --------------------------------------------------------------------
#  Публичный интерфейс
# --------------------------------------------------------------------

class _BenchParticle:
    __slots__ = ("x", "y", "vx", "vy", "life", "max_life", "color", "size",
                 "kind", "rot")

    def __init__(self, x, y, vx, vy, life, color, size, kind, rot=0.0):
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy
        self.life = life
        self.max_life = float(life)
        self.color = color
        self.size = size
        self.kind = kind
        self.rot = rot


def _bench_particles(n=72):
    # Небольшой стабильный набор эффектов всех типов для честного замера
    out = []
    kinds = ("trail", "trail", "fire", "glow", "smoke", "spark", "debris")
    cols = ((255, 236, 190), (232, 240, 248), (255, 150, 60),
            (255, 120, 220), (120, 180, 255), (255, 255, 240))
    for i in range(n):
        kind = kinds[i % len(kinds)]
        life = 200 + (i * 37) % 500
        out.append(_BenchParticle(
            80 + (i * 53) % 1040, 60 + (i * 41) % 480,
            -0.4 + (i % 7) * 0.12, 0.3 - (i % 5) * 0.15,
            life, cols[i % len(cols)], 4 + (i % 9),
            kind, rot=(i * 0.37) % 6.283))
    return out


class ParticleRenderer:
    """Фасад: GPU-рендер с автоматическим выбором/откатом на программный.

    Даже если GPU-частицы включены в настройках, при создании рендера
    замеряется реальная скорость обоих путей на этом компьютере.  На
    программном OpenGL (llvmpipe и т.п.) GPU-путь с readback'ом кадра
    оказывается медленнее спрайтового CPU-рендера — тогда автоматически
    выбирается CPU, а moderngl-контекст освобождается.
    """

    def __init__(self, width=1200, height=600, prefer_gpu=True):
        self.width = int(width)
        self.height = int(height)
        self.prefer_gpu = bool(prefer_gpu)
        self._gl = None
        self._soft = None
        self.last_error = None
        self.auto_cpu = False
        force_soft = os.environ.get("SKY_NO_GPU_PARTICLES", "") == "1"
        if prefer_gpu and not force_soft:
            try:
                gl = gl_core.run(_GLRenderer, self.width, self.height)
            except Exception as exc:  # noqa: BLE001
                gl = None
                self.last_error = repr(exc)
            if gl is not None:
                soft = _SoftRenderer(self.width, self.height)
                if self._gl_wins(gl, soft):
                    self._gl = gl
                else:
                    gl.release()
                    self._gl = None
                    self._soft = soft
                    self.auto_cpu = True
                    self.last_error = "GPU slow on this system: CPU selected"
        if self._gl is None and self._soft is None:
            self._soft = _SoftRenderer(self.width, self.height)

    def _gl_wins(self, gl, soft):
        """Быстрый замер: окупается ли GPU-рендер с readback на этой машине."""
        try:
            surf = pygame.Surface((self.width, self.height))
            try:
                surf = surf.convert()
            except Exception:  # noqa: BLE001
                pass
            parts = _bench_particles()
            amb = (0.25, 0.25, 0.25, 0.25)
            for _ in range(2):
                gl.draw(surf, parts, 0, 0, amb, 1234.0, 0.0)
                soft.draw(surf, parts, 0, 0, amb, 1234.0, 0.0)
            times = {}
            for label, renderer in (("gpu", gl), ("cpu", soft)):
                best = 1e9
                for _ in range(3):
                    t0 = time.perf_counter()
                    renderer.draw(surf, parts, 0, 0, amb, 1234.0, 0.0)
                    dt = (time.perf_counter() - t0) * 1000.0
                    if dt < best:
                        best = dt
                times[label] = best
            # GPU должен быть заметно быстрее, иначе смысла в readback нет
            return times["gpu"] < times["cpu"] * 0.85
        except Exception as exc:  # noqa: BLE001
            self.last_error = repr(exc)
            return False

    @property
    def uses_gpu(self):
        return self._gl is not None

    @property
    def name(self):
        if self._gl is not None:
            return self._gl.name
        if self._soft is not None:
            return self._soft.name
        return "disabled"

    def draw(self, screen, particles, ox=0, oy=0, ambient=(0.0, 0.0, 0.0, 0.0),
             time_s=0.0, scroll=0.0):
        """Рисует фоновую взвесь и частицы на экран."""
        if self._gl is not None:
            try:
                self._gl.draw(screen, particles, ox, oy, ambient, time_s, scroll)
                return
            except Exception as exc:  # noqa: BLE001
                # контекст мог потеряться (драйвер/сон/смена GPU) —
                # молча уходим на программный рендер до конца сессии
                self.last_error = repr(exc)
                self._gl.release()
                self._gl = None
                self._soft = _SoftRenderer(self.width, self.height)
        if self._soft is not None:
            self._soft.draw(screen, particles, ox, oy, ambient, time_s, scroll)

    def release(self):
        if self._gl is not None:
            self._gl.release()
            self._gl = None
        self._soft = None


_singleton = None


def get_particle_renderer(width=1200, height=600, prefer_gpu=True):
    global _singleton
    if (_singleton is None or _singleton.width != int(width)
            or _singleton.height != int(height)
            or _singleton.prefer_gpu != bool(prefer_gpu)):
        if _singleton is not None:
            _singleton.release()
        _singleton = ParticleRenderer(width, height, prefer_gpu=prefer_gpu)
    return _singleton


def release_particle_renderer():
    global _singleton
    if _singleton is not None:
        _singleton.release()
        _singleton = None
