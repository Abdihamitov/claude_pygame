# -*- coding: utf-8 -*-
"""
Кинематографичные эффекты для «НЕБЕСНОГО ШТУРМА».

Взрыв здесь — не набор ровных кругов, а заранее собранная анимация:
раскалённая вспышка, объёмный огненный шар из десятков клубящихся
языков, тёмный дым, угли, обломки и ударная волна. Кадры готовятся
один раз при загрузке, поэтому в бою взрыв стоит один blit.

Модуль не создаёт тяжёлые текстуры при импорте: всё готовится через
prewarm()/frames_for_scale().
"""
from __future__ import annotations

import math
import random

import pygame

TAU = math.pi * 2

# 30 кадров при длительности ~0.8 с дают плавную картинку и не
# раздувают память сверх разумного.
FRAME_COUNT = 30

# Размеры кэша под три диапазона масштаба взрыва.
_BUCKETS = (320, 460, 600)

_fire_sets = None
_smoke_sets = None
_frames = {}
_streaks = {}


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _smoothstep(t):
    return t * t * (3 - 2 * t)


def _value_noise(seed, size=128, cells=8, octaves=4):
    """Фрактальный шум: несколько сеток случайных чисел с плавным переходом."""
    rng = random.Random(seed)
    grids = []
    for octave in range(octaves):
        n = cells << octave
        grids.append((n, [[rng.random() for _ in range(n)] for _ in range(n)]))
    out = [[0.0] * size for _ in range(size)]
    amps = []
    amp = 1.0
    total = 0.0
    for _ in grids:
        amps.append(amp)
        total += amp
        amp *= 0.55
    for y in range(size):
        ny = y / size
        row = out[y]
        for x in range(size):
            nx = x / size
            v = 0.0
            for (n, grid), am in zip(grids, amps):
                fx, fy = nx * n, ny * n
                ix, iy = int(fx), int(fy)
                tx = _smoothstep(fx - ix)
                ty = _smoothstep(fy - iy)
                x0 = ix % n
                y0 = iy % n
                x1 = (x0 + 1) % n
                y1 = (y0 + 1) % n
                a = grid[y0][x0] * (1 - tx) + grid[y0][x1] * tx
                b = grid[y1][x0] * (1 - tx) + grid[y1][x1] * tx
                v += (a * (1 - ty) + b * ty) * am
            row[x] = v / total
    return out


# ------------------------------------------------------------------
#  Палитры огня: чем горячее клуб, тем светлее его ядро.
# ------------------------------------------------------------------

_FIRE_STOPS = (
    # раскалённое ядро
    ((0.00, (24, 6, 4)), (0.20, (82, 18, 8)), (0.42, (172, 46, 14)),
     (0.66, (242, 102, 30)), (0.84, (255, 176, 72)),
     (0.96, (255, 236, 170)), (1.00, (255, 255, 255))),
    # основное пламя
    ((0.00, (26, 14, 11)), (0.22, (66, 22, 14)), (0.46, (140, 38, 14)),
     (0.70, (218, 78, 24)), (0.88, (255, 146, 52)),
     (0.97, (255, 212, 120)), (1.00, (255, 242, 200))),
    # остывающие края: уходя в дым, пламя сереет, а не остаётся кирпичным
    ((0.00, (26, 21, 19)), (0.28, (45, 30, 25)), (0.55, (74, 38, 30)),
     (0.78, (128, 52, 34)), (0.92, (186, 78, 44)),
     (1.00, (238, 124, 68))),
)


def _build_lut(stops):
    lut = []
    for i in range(256):
        h = i / 255.0
        col = stops[-1][1]
        for j in range(len(stops) - 1):
            h0, c0 = stops[j]
            h1, c1 = stops[j + 1]
            if h0 <= h <= h1:
                f = (h - h0) / max(1e-6, h1 - h0)
                col = tuple(int(c0[i] + (c1[i] - c0[i]) * f)
                            for i in range(3))
                break
        lut.append(col)
    return lut


_FIRE_LUTS = tuple(_build_lut(stops) for stops in _FIRE_STOPS)


def _fire_maps(size, seed):
    """Тепловая карта и маска прозрачности одного языка пламени."""
    n1 = _value_noise(seed, size, cells=7, octaves=5)
    n2 = _value_noise(seed + 101, size, cells=17, octaves=3)
    heat = [[0.0] * size for _ in range(size)]
    alpha = [[0] * size for _ in range(size)]
    half = size / 2.0
    for y in range(size):
        dy = (y - half + 0.5) * 2.0 / size
        hrow = heat[y]
        arow = alpha[y]
        nrow1 = n1[y]
        nrow2 = n2[y]
        for x in range(size):
            dx = (x - half + 0.5) * 2.0 / size
            v = 0.62 * nrow1[x] + 0.38 * nrow2[x]
            # Край рваный: языки пламени, а не ровный шар.
            edge = 0.40 + 0.56 * v
            r = math.hypot(dx, dy)
            q = 1.0 - r / edge
            if q <= 0.0:
                continue
            q = q if q < 1.0 else 1.0
            ridge = 1.0 - abs(2.0 * nrow2[x] - 1.0)
            # Широкое горячее тело клуба, а не одна яркая точка:
            # именно поэтому несколько клубов сливаются в объёмный шар,
            # а не в «виноградную гроздь» из белых шариков.
            h = (q ** 0.38) * (0.58 + 0.42 * v) * (0.86 + 0.14 * ridge)
            h *= 0.85 + 0.30 * nrow1[x]
            h = min(1.0, h * 1.08)
            hrow[x] = h
            # Тёмная кромка почти прозрачна: она не должна давать
            # вокруг огня грязное коричневое кольцо.
            a = int(255.0 * (q ** 0.46) * (0.58 + 0.42 * v)
                    * min(1.0, 0.20 + h * 1.30))
            arow[x] = a
    return heat, alpha


def _colorize_fire(size, heat, alpha, lut):
    surf = pygame.Surface((size, size), pygame.SRCALPHA)
    for y in range(size):
        hrow = heat[y]
        arow = alpha[y]
        for x in range(size):
            a = arow[x]
            if a:
                surf.set_at((x, y), (*lut[int(hrow[x] * 255.0)], a))
    return surf


def _smoke_maps(size, seed):
    """Плотность клуба дыма и его затенение (свет сверху)."""
    n1 = _value_noise(seed, size, cells=7, octaves=5)
    n2 = _value_noise(seed + 37, size, cells=19, octaves=3)
    density = [[0.0] * size for _ in range(size)]
    shade = [[0.0] * size for _ in range(size)]
    half = size / 2.0
    for y in range(size):
        dy = (y - half + 0.5) * 2.0 / size
        drow = density[y]
        srow = shade[y]
        nrow1 = n1[y]
        nrow2 = n2[y]
        for x in range(size):
            dx = (x - half + 0.5) * 2.0 / size
            v = 0.58 * nrow1[x] + 0.42 * nrow2[x]
            edge = 0.44 + 0.52 * v
            r = math.hypot(dx, dy)
            q = 1.0 - r / edge
            if q <= 0.0:
                continue
            q = q if q < 1.0 else 1.0
            drow[x] = min(1.0, (q ** 0.60) * (0.20 + 0.92 * v))
            # Верхние клубы светлее нижних — дым выглядит объёмным.
            srow[x] = 0.34 + 0.76 * _clamp(0.60 - dy * 0.95, 0.0, 1.0)
    return density, shade


def _make_smoke_surfaces(size, density, shade, tones):
    surfaces = []
    for tone in tones:
        surf = pygame.Surface((size, size), pygame.SRCALPHA)
        for y in range(size):
            drow = density[y]
            srow = shade[y]
            for x in range(size):
                d = drow[x]
                if d <= 0.0:
                    continue
                a = int(248.0 * (d ** 0.90))
                if a <= 0:
                    continue
                c = tone * (0.30 + 0.92 * d) * srow[x]
                col = (min(255, int(c + 7)), min(255, int(c + 2)),
                       max(0, int(c - 5)))
                surf.set_at((x, y), (*col, a))
        surfaces.append(surf)
    return surfaces


def _textures():
    global _fire_sets, _smoke_sets
    if _fire_sets is not None:
        return _fire_sets, _smoke_sets

    # Сначала считаем шумовые карты один раз, затем раскрашиваем их
    # в несколько температурных палитр. Так загрузка в разы быстрее.
    fire_maps = [_fire_maps(160, 500 + i * 17) for i in range(5)]
    fire_sets = [
        [_colorize_fire(160, heat, alpha, lut) for heat, alpha in fire_maps]
        for lut in _FIRE_LUTS
    ]

    smoke_maps = [_smoke_maps(160, 900 + i * 23) for i in range(5)]
    smoke_sets = []
    for tone in (24, 36, 48, 62):
        variants = []
        for density, shade in smoke_maps:
            variants.extend(
                _make_smoke_surfaces(160, density, shade, (tone,)))
        smoke_sets.append(variants)

    _fire_sets = fire_sets
    _smoke_sets = smoke_sets
    return _fire_sets, _smoke_sets


def _radial_ball(size, color_outer, color_inner, alpha=255, power=1.9,
                 falloff=0.55):
    surf = pygame.Surface((size, size), pygame.SRCALPHA)
    half = size // 2
    for r in range(half, 0, -1):
        q = r / half
        col = [int(color_outer[i] + (color_inner[i] - color_outer[i])
                   * (1 - q) ** power) for i in range(3)]
        a = int(alpha * (1 - q) ** falloff)
        if a > 0:
            pygame.draw.circle(surf, (*col, a), (half, half), r)
    return surf


def _make_streak(size):
    """Горизонтальный блик объектива — как в настоящем экшене."""
    streak = _streaks.get(size)
    if streak is not None:
        return streak
    w = max(80, int(size * 0.94))
    h = max(6, size // 34)
    surf = pygame.Surface((w, h), pygame.SRCALPHA)
    for x in range(w):
        k = 1.0 - abs(x - w / 2.0) / (w / 2.0)
        a = int(120.0 * (k ** 2.8))
        if a <= 0:
            continue
        for y in range(h):
            ky = 1.0 - abs(y - h / 2.0) / (h / 2.0)
            aa = int(a * (ky ** 0.7))
            if aa > 0:
                surf.set_at((x, y), (255, 246, 220, aa))
    _streaks[size] = surf
    return surf


def _make_puffs(size, rng):
    origin = (size / 2.0, size / 2.0 + size * 0.035)

    smoke = []
    for _ in range(28):
        smoke.append({
            "ang": rng.uniform(0, TAU),
            "dist": rng.uniform(0.02, 0.24) * size,
            "rise": rng.uniform(0.12, 0.40) * size,
            "size": rng.uniform(0.18, 0.38) * size,
            "birth": rng.uniform(0.02, 0.20),
            "puff": rng.randrange(5),
            "tone": rng.randrange(4),
            "alpha": rng.uniform(54, 122),
            "spin": rng.uniform(-0.35, 0.35),
            "stretch": rng.uniform(0.82, 1.18),
        })

    smoke_front = []
    for _ in range(10):
        smoke_front.append({
            "ang": rng.uniform(0, TAU),
            "dist": rng.uniform(0.04, 0.20) * size,
            "rise": rng.uniform(0.04, 0.22) * size,
            "size": rng.uniform(0.12, 0.24) * size,
            "birth": rng.uniform(0.07, 0.25),
            "puff": rng.randrange(5),
            "tone": rng.randrange(4),
            "alpha": rng.uniform(48, 104),
            "spin": rng.uniform(-0.3, 0.3),
            "stretch": rng.uniform(0.82, 1.18),
        })

    fire = []
    for i in range(36):
        if i < 15:
            dist = rng.uniform(0.0, 0.10) * size
            size_k = rng.uniform(0.22, 0.34)
            birth = rng.uniform(0.030, 0.070)
        elif i < 28:
            dist = rng.uniform(0.09, 0.23) * size
            size_k = rng.uniform(0.10, 0.20)
            birth = rng.uniform(0.050, 0.130)
        else:
            dist = rng.uniform(0.20, 0.34) * size
            size_k = rng.uniform(0.055, 0.115)
            birth = rng.uniform(0.110, 0.210)
        fire.append({
            "ang": rng.uniform(0, TAU),
            "dist": dist,
            "size": size_k * size,
            "birth": birth,
            "puff": rng.randrange(5),
            "rise": rng.uniform(0.02, 0.12) * size,
            "spin": rng.uniform(-0.6, 0.6),
            "stretch": rng.uniform(0.78, 1.22),
        })

    embers = []
    for _ in range(16):
        embers.append({
            "ang": rng.uniform(0, TAU),
            "speed": rng.uniform(0.18, 0.52) * size,
            "size": rng.uniform(0.004, 0.011) * size,
            "birth": rng.uniform(0.0, 0.12),
            "life": rng.uniform(0.30, 0.72),
            "fall": rng.uniform(0.12, 0.36) * size,
        })
    return origin, smoke, smoke_front, fire, embers


def _build_frames(size):
    fire_sets, smoke_sets = _textures()
    rng = random.Random(size * 31 + 19)
    origin, smoke, smoke_front, fire, embers = _make_puffs(size, rng)
    streak = _make_streak(size)
    frames = []

    for frame in range(FRAME_COUNT):
        t = frame / (FRAME_COUNT - 1)
        surf = pygame.Surface((size, size), pygame.SRCALPHA)
        ox, oy = origin

        # ---- дальний дым: тёмная масса, на фоне которой горит огонь ----
        for p in smoke:
            if t < p["birth"]:
                continue
            age = _clamp((t - p["birth"]) / (1.0 - p["birth"] + 0.001),
                         0.0, 1.0)
            grow = 0.34 + 1.62 * (1.0 - (1.0 - age) ** 2.1)
            alpha = p["alpha"] * (1.0 - age) ** 1.1
            alpha *= min(1.0, age * 9.0)
            alpha *= _clamp((1.0 - t) / 0.30, 0.0, 1.0)
            if alpha <= 1.0:
                continue
            d = max(14, int(p["size"] * grow))
            img = pygame.transform.smoothscale(
                smoke_sets[p["tone"]][p["puff"]],
                (d, max(10, int(d * p["stretch"]))))
            img.set_alpha(int(alpha))
            ang = p["ang"] + age * p["spin"]
            dist = p["dist"] * (0.72 + age * 0.95)
            px = ox + math.cos(ang) * dist
            py = oy + math.sin(ang) * dist * 0.72 - p["rise"] * age
            surf.blit(img, img.get_rect(center=(int(px), int(py))))

        # ---- плотная основа огненного шара ----
        if t < 0.42:
            k = _clamp(t / 0.42, 0.0, 1.0)
            grow = 0.64 + 0.52 * (1.0 - (1.0 - k) ** 2.0)
            fade = (1.0 - k) ** 0.50 * min(1.0, t * 55.0)
            d = max(18, int(size * 0.56 * grow))
            base = pygame.transform.smoothscale(fire_sets[0][1], (d, d))
            base.set_alpha(int(240 * fade))
            surf.blit(base, base.get_rect(center=(int(ox), int(oy))))

        # ---- раскалённое ядро: аддитивное свечение внутри шара ----
        if t < 0.50:
            k = _clamp(t / 0.50, 0.0, 1.0)
            r = int(size * (0.09 + 0.15 * (1.0 - (1.0 - k) ** 2.0)))
            a = int(145 * (1.0 - k) ** 1.6)
            if a > 2 and r > 2:
                core = _radial_ball(r * 2, (255, 110, 18), (255, 252, 228),
                                    alpha=a, power=1.4, falloff=0.46)
                surf.blit(core, core.get_rect(center=(int(ox), int(oy))),
                          special_flags=pygame.BLEND_RGBA_ADD)

        # ---- клубы пламени ----
        for p in fire:
            if t < p["birth"]:
                continue
            age = _clamp((t - p["birth"]) / 0.58, 0.0, 1.0)
            if age >= 1.0:
                continue
            fade_in = min(1.0, age * 26.0)
            fade_out = (1.0 - age) ** 0.48
            global_fade = _clamp(1.0 - (t - 0.38) / 0.34, 0.0, 1.0)
            if global_fade <= 0.0:
                continue
            alpha = 250.0 * fade_in * fade_out * global_fade
            if alpha <= 1.0:
                continue
            grow = 0.36 + 1.66 * (1.0 - (1.0 - age) ** 2.3)
            d = max(9, int(p["size"] * grow))
            # Температура клуба: сначала белый, потом оранжевый, к концу красный.
            temp = _clamp(1.10 - age * 0.48 - t * 1.10, 0.0, 1.0)
            heat = fire_sets[0] if temp > 0.60 else (
                fire_sets[1] if temp > 0.26 else fire_sets[2])
            img = pygame.transform.smoothscale(
                heat[p["puff"]], (d, max(8, int(d * p["stretch"]))))
            img.set_alpha(int(alpha))
            ang = p["ang"] + age * p["spin"]
            dist = p["dist"] * (0.30 + age * 1.18)
            px = ox + math.cos(ang) * dist
            py = oy + math.sin(ang) * dist * 0.88 - p["rise"] * age
            surf.blit(img, img.get_rect(center=(int(px), int(py))))

        # ---- раскалённое ядро ----
        if t < 0.20:
            k = _clamp(t / 0.20, 0.0, 1.0)
            q = (1.0 - k) ** 1.15
            r = max(3, int(size * (0.030 + 0.060 * _smoothstep(k))))
            core = _radial_ball(r * 2, (255, 150, 40), (255, 255, 252),
                                alpha=int(245 * q), power=1.7, falloff=0.28)
            surf.blit(core, core.get_rect(center=(int(ox), int(oy))),
                      special_flags=pygame.BLEND_RGBA_ADD)

        # ---- передний дым: клочья наползают на огонь ----
        for p in smoke_front:
            if t < p["birth"]:
                continue
            age = _clamp((t - p["birth"]) / (1.0 - p["birth"] + 0.001),
                         0.0, 1.0)
            grow = 0.42 + 1.48 * (1.0 - (1.0 - age) ** 2.0)
            alpha = p["alpha"] * (1.0 - age) ** 0.85
            alpha *= min(1.0, age * 11.0)
            alpha *= _clamp((1.0 - t) / 0.30, 0.0, 1.0)
            if alpha <= 1.0:
                continue
            d = max(12, int(p["size"] * grow))
            img = pygame.transform.smoothscale(
                smoke_sets[p["tone"]][p["puff"]],
                (d, max(9, int(d * p["stretch"]))))
            img.set_alpha(int(alpha))
            ang = p["ang"] + age * p["spin"]
            dist = p["dist"] * (0.58 + age * 0.92)
            px = ox + math.cos(ang) * dist
            py = oy + math.sin(ang) * dist * 0.60 - p["rise"] * age
            surf.blit(img, img.get_rect(center=(int(px), int(py))))

        # ---- угли: разлетаются, тормозят и падают ----
        for e in embers:
            if t < e["birth"]:
                continue
            age = (t - e["birth"]) / e["life"]
            if age <= 0.0 or age >= 1.0:
                continue
            q = 1.0 - age
            travel = e["speed"] * (1.0 - (1.0 - age) ** 1.6)
            px = ox + math.cos(e["ang"]) * travel
            py = (oy + math.sin(e["ang"]) * travel * 0.72
                  + e["fall"] * age * age)
            r = max(1, int(e["size"] * (0.45 + 0.55 * q)))
            a = int(210 * (q ** 1.25))
            glow = _radial_ball(max(4, r * 3), (255, 86, 26), (255, 244, 190),
                                alpha=a, power=1.3, falloff=0.55)
            surf.blit(glow, glow.get_rect(center=(int(px), int(py))),
                      special_flags=pygame.BLEND_RGBA_ADD)

        # ---- стартовая вспышка ----
        # Никаких нарисованных лучей: только раскалённый шар и
        # горизонтальный блик, как у настоящего источника света.
        if t < 0.12:
            k = _clamp(t / 0.12, 0.0, 1.0)
            q = (1.0 - k) ** 1.25
            r = max(4, int(size * (0.062 + 0.120 * (1.0 - (1.0 - k) ** 2.0))))
            ball = _radial_ball(r * 2, (255, 190, 110), (255, 255, 255),
                                alpha=int(255 * q), power=1.45, falloff=0.42)
            surf.blit(ball, ball.get_rect(center=(int(ox), int(oy))),
                      special_flags=pygame.BLEND_RGBA_ADD)
            # мягкое широкое свечение вокруг вспышки — как bloom в кино
            bloom = _radial_ball(r * 4, (255, 150, 70), (255, 236, 190),
                                 alpha=int(80 * q), power=1.15, falloff=0.85)
            surf.blit(bloom, bloom.get_rect(center=(int(ox), int(oy))),
                      special_flags=pygame.BLEND_RGBA_ADD)

        # ---- горизонтальный блик объектива ----
        if t < 0.10:
            k = _clamp(t / 0.10, 0.0, 1.0)
            sw = max(8, int(streak.get_width() * (0.35 + 0.65 * (1.0 - k))))
            sh = max(3, int(streak.get_height() * (1.0 - k * 0.5)))
            flare = pygame.transform.smoothscale(streak, (sw, sh))
            surf.blit(flare, flare.get_rect(center=(int(ox), int(oy))),
                      special_flags=pygame.BLEND_RGBA_ADD)

        frames.append(surf)
    return frames


def _bucket_for_scale(scale):
    if scale <= 1.15:
        return 0
    if scale <= 1.8:
        return 1
    return 2


def frames_for_scale(scale):
    """Возвращает список кадров взрыва для нужного масштаба."""
    index = _bucket_for_scale(scale)
    frames = _frames.get(index)
    if frames is None:
        frames = _build_frames(_BUCKETS[index])
        _frames[index] = frames
    return frames


def ready():
    """Все ли ресурсы эффектов уже подготовлены."""
    return (_fire_sets is not None
            and all(index in _frames for index in range(len(_BUCKETS))))


def prewarm():
    """Готовит текстуры и кадры всех масштабов (для экрана загрузки)."""
    _textures()
    for index in range(len(_BUCKETS)):
        if index not in _frames:
            _frames[index] = _build_frames(_BUCKETS[index])
