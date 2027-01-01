# -*- coding: utf-8 -*-
"""Флаги стран, нарисованные кодом: чёткие при любом размере."""

from __future__ import annotations

import math

import pygame

_cache = {}
RED, WHITE, BLUE = (206, 32, 44), (250, 250, 250), (20, 52, 120)


def _star(s, c, r, color, n=5, rot=-90.0, inner=.382):
    pts = []
    for i in range(n * 2):
        a = math.radians(rot + 180.0 / n * i)
        k = r if i % 2 == 0 else r * inner
        pts.append((c[0] + math.cos(a) * k, c[1] + math.sin(a) * k))
    pygame.draw.polygon(s, color, pts)


def _h(s, w, h, *cols):
    total = sum(k for _, k in cols)
    y = 0.0
    for col, k in cols:
        pygame.draw.rect(s, col, (0, round(y), w, math.ceil(h * k / total) + 1))
        y += h * k / total


def _v(s, w, h, *cols):
    x = 0.0
    for col in cols:
        pygame.draw.rect(s, col, (round(x), 0, math.ceil(w / len(cols)) + 1, h))
        x += w / len(cols)


def _cross(s, w, h, cx, cy, t, color):
    pygame.draw.rect(s, color, (cx - t / 2, 0, t, h))
    pygame.draw.rect(s, color, (0, cy - t / 2, w, t))


def _band(s, a, b, t, color):
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = math.hypot(dx, dy)
    px, py = -dy / n * t / 2, dx / n * t / 2
    pygame.draw.polygon(s, color, [(a[0] + px, a[1] + py), (b[0] + px, b[1] + py),
                                   (b[0] - px, b[1] - py), (a[0] - px, a[1] - py)])


def _us(s, w, h):
    for i in range(13):
        pygame.draw.rect(s, (178, 34, 52) if i % 2 == 0 else WHITE,
                         (0, h * i / 13, w, h / 13 + 1))
    cw, ch = w * .40, h * 7 / 13
    pygame.draw.rect(s, (50, 48, 104), (0, 0, cw, ch))
    for r in range(9):
        n = 6 if r % 2 == 0 else 5
        for c in range(n):
            x = cw * ((c * 2 + (1 if n == 6 else 2)) / 12)
            _star(s, (x, ch * (r + 1) / 10), h * .031, WHITE)


def _cn(s, w, h):
    s.fill((222, 41, 16))
    u, yel = h / 20, (255, 222, 0)
    _star(s, (5 * u, 5 * u), 3 * u, yel)
    for x, y in ((10, 2), (12, 4), (12, 7), (10, 9)):
        _star(s, (x * u, y * u), u, yel, rot=math.degrees(math.atan2(5 - y, 5 - x)))


def _gb(s, w, h):
    s.fill((1, 33, 105))
    for a, b in (((0, 0), (w, h)), ((w, 0), (0, h))):
        _band(s, a, b, h * .2, WHITE)
    c = (w / 2, h / 2)
    t, o = h * .066, h * .034
    for p, side in (((0, 0), 1), ((w, h), 1), ((w, 0), 1), ((0, h), 1)):
        dx, dy = c[0] - p[0], c[1] - p[1]
        n = math.hypot(dx, dy)
        ox, oy = -dy / n * o * side, dx / n * o * side
        _band(s, (p[0] + ox, p[1] + oy), (c[0] + ox, c[1] + oy), t, (200, 16, 46))
    _cross(s, w, h, w / 2, h / 2, h / 3, WHITE)
    _cross(s, w, h, w / 2, h / 2, h / 5, (200, 16, 46))


def _il(s, w, h):
    s.fill(WHITE)
    b = (0, 56, 184)
    pygame.draw.rect(s, b, (0, h * .09, w, h * .155))
    pygame.draw.rect(s, b, (0, h * .755, w, h * .155))
    for rot in (-90, 90):
        pts = [(w / 2 + math.cos(math.radians(rot + 120 * i)) * h * .19,
                h / 2 + math.sin(math.radians(rot + 120 * i)) * h * .19) for i in range(3)]
        pygame.draw.polygon(s, b, pts, max(1, int(h * .034)))


def _in(s, w, h):
    _h(s, w, h, ((255, 153, 51), 1), (WHITE, 1), ((19, 136, 8), 1))
    b, c, r = (0, 0, 128), (w / 2, h / 2), h * .145
    pygame.draw.circle(s, b, c, r, max(1, int(h * .02)))
    pygame.draw.circle(s, b, c, max(1, h * .026))
    for i in range(24):
        a = math.tau * i / 24
        pygame.draw.line(s, b, c, (c[0] + math.cos(a) * r, c[1] + math.sin(a) * r),
                         max(1, int(h * .007)))


def _kr(s, w, h):
    s.fill(WHITE)
    red, blue, c, r = (205, 46, 58), (0, 71, 160), (w / 2, h / 2), h / 4
    a = math.atan2(2, 3)
    ca, sa = math.cos(a), math.sin(a)

    def P(x, y):
        return (c[0] + x * ca - y * sa, c[1] + x * sa + y * ca)
    pygame.draw.circle(s, blue, c, r)
    pts = [P(math.cos(math.pi + math.pi * i / 40) * r, math.sin(math.pi + math.pi * i / 40) * r)
           for i in range(41)]
    pygame.draw.polygon(s, red, pts)
    pygame.draw.circle(s, red, P(-r / 2, 0), r / 2)
    pygame.draw.circle(s, blue, P(r / 2, 0), r / 2)
    # триграммы: 1 — сплошная черта, 0 — разорванная
    for sx, sy, bars in ((-1, -1, (1, 1, 1)), (1, 1, (0, 0, 0)), (1, -1, (0, 1, 0)),
                         (-1, 1, (1, 0, 1))):
        ang = math.atan2(sy * 2, sx * 3)
        ux, uy = math.cos(ang), math.sin(ang)
        vx, vy = -uy, ux
        for i, full in enumerate(bars):
            d = h * (.36 + .0625 * i)
            m = (c[0] + ux * d * 1.0, c[1] + uy * d * 1.0)
            half = h / 8
            segs = ((-half, half),) if full else ((-half, -half * .09), (half * .09, half))
            for q0, q1 in segs:
                _band(s, (m[0] + vx * q0, m[1] + vy * q0), (m[0] + vx * q1, m[1] + vy * q1),
                      h / 24, (16, 16, 18))


_LEAF = [(0, -1.0), (.17, -.66), (.40, -.77), (.30, -.24), (.60, -.56), (.67, -.40),
         (.97, -.46), (.87, -.17), (1.0, -.07), (.53, .32), (.60, .50), (.06, .44),
         (.045, .98)]


def leaf(s, c, r, color):
    pts = [(c[0] + x * r, c[1] + y * r) for x, y in _LEAF]
    pts += [(c[0] - x * r, c[1] + y * r) for x, y in reversed(_LEAF)]
    pygame.draw.polygon(s, color, pts)


def _ca(s, w, h):
    s.fill(WHITE)
    red = (216, 6, 33)
    pygame.draw.rect(s, red, (0, 0, w / 4, h))
    pygame.draw.rect(s, red, (w * .75, 0, w / 4 + 1, h))
    leaf(s, (w / 2, h / 2), h * .39, red)


def _tr(s, w, h):
    red = (227, 10, 23)
    s.fill(red)
    pygame.draw.circle(s, WHITE, (h * .5, h / 2), h * .25)
    pygame.draw.circle(s, red, (h * .5625, h / 2), h * .20)
    _star(s, (h * .80, h / 2), h * .125, WHITE, rot=180)


def _tw(s, w, h):
    s.fill((254, 0, 0))
    b = (0, 0, 149)
    pygame.draw.rect(s, b, (0, 0, w / 2, h / 2))
    c, r = (w / 4, h / 4), h * .185
    _star(s, c, r, WHITE, n=12, inner=.60)
    pygame.draw.circle(s, b, c, r * .60)
    pygame.draw.circle(s, WHITE, c, r * .51)


def _pk(s, w, h):
    g = (1, 65, 28)
    s.fill(g)
    pygame.draw.rect(s, WHITE, (0, 0, w / 4, h))
    c = (w * .625, h / 2)
    pygame.draw.circle(s, WHITE, c, h * .30)
    pygame.draw.circle(s, g, (c[0] + h * .09, c[1] - h * .085), h * .275)
    _star(s, (c[0] + h * .17, c[1] - h * .16), h * .10, WHITE, rot=-50)


def _x(s, w, h):
    for i in range(int(h)):
        k = i / h
        pygame.draw.line(s, (30 + int(24 * k), 26 + int(16 * k), 18), (0, i), (w, i))
    gold = (232, 186, 84)
    _star(s, (w / 2, h * .47), h * .27, gold)
    for side in (-1, 1):
        for i in range(3):
            y = h * (.38 + .10 * i)
            pygame.draw.polygon(s, gold, [(w / 2 + side * h * .32, y),
                                          (w / 2 + side * h * (.78 - .13 * i), y - h * .05),
                                          (w / 2 + side * h * .34, y + h * .05)])


def _nordic(s, w, h):
    s.fill((0, 82, 155))
    _cross(s, w, h, w * .375, h / 2, h * .2, (255, 205, 0))


DRAW = {
    "us": _us, "cn": _cn, "gb": _gb, "il": _il, "in": _in, "kr": _kr, "ca": _ca,
    "tr": _tr, "tw": _tw, "pk": _pk, "x": _x, "se": _nordic,
    "ru": lambda s, w, h: _h(s, w, h, (WHITE, 1), ((0, 57, 166), 1), ((213, 43, 30), 1)),
    "de": lambda s, w, h: _h(s, w, h, ((16, 16, 18), 1), ((221, 0, 0), 1), ((255, 206, 0), 1)),
    "fr": lambda s, w, h: _v(s, w, h, (0, 38, 100), WHITE, (206, 17, 38)),
    "it": lambda s, w, h: _v(s, w, h, (0, 140, 69), (244, 249, 255), (205, 33, 42)),
    "jp": lambda s, w, h: (s.fill(WHITE), pygame.draw.circle(s, (188, 0, 45), (w / 2, h / 2), h * .3)),
}


def flag(code, w, h, cloth=True):
    """Флаг страны; cloth добавляет складки ткани и мягкий свет."""
    w, h = int(w), int(h)
    key = (code, w, h, cloth)
    surf = _cache.get(key)
    if surf is None:
        ss = 3
        big = pygame.Surface((w * ss, h * ss))
        DRAW[code](big, w * ss, h * ss)
        surf = pygame.transform.smoothscale(big, (w, h)).convert_alpha() \
            if pygame.display.get_surface() else pygame.transform.smoothscale(big, (w, h))
        if cloth:
            shade = pygame.Surface((w, h), pygame.SRCALPHA)
            for x in range(w):
                k = math.sin(x / w * 7.5 + .6) * .6 + math.sin(x / w * 13 + 2.0) * .25
                a = int(abs(k) * 34)
                pygame.draw.line(shade, (255, 255, 255, a) if k > 0 else (0, 0, 20, int(a * 1.35)),
                                 (x, 0), (x, h))
            surf.blit(shade, (0, 0))
        _cache[key] = surf
    return surf
