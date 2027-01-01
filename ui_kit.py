# -*- coding: utf-8 -*-
"""Единый стиль интерфейса: шрифты, панели, полосы, кнопки, иконки.

Canvas рисует в логических координатах 1200×600, а сам холст может быть
крупнее (k > 1) — тогда меню получает чёткий текст на большом мониторе.
"""

from __future__ import annotations

import math
from pathlib import Path

import pygame

W, H = 1200, 600
FONT_DIR = Path(__file__).resolve().parent / "assets" / "fonts"
FILES = {
    "title": "RussoOne-Regular.ttf",
    "ui": "FiraSansCondensed-Medium.ttf",
    "semi": "FiraSansCondensed-SemiBold.ttf",
    "bold": "FiraSansCondensed-Bold.ttf",
}

# палитра: тёмная сталь, янтарь — главное действие, голубой — данные
INK = (8, 13, 20)
STEEL = (17, 25, 36)
LINE = (70, 88, 108)
TEXT = (232, 238, 244)
MUTED = (150, 166, 184)
AMBER = (255, 178, 56)
CYAN = (112, 200, 240)
RED = (240, 84, 66)
GREEN = (116, 220, 140)

_fonts = {}
_texts = {}


def font(size, kind="ui"):
    key = (max(6, int(round(size))), kind)
    f = _fonts.get(key)
    if f is None:
        if not pygame.font.get_init():
            pygame.font.init()
        path = FONT_DIR / FILES.get(kind, FILES["ui"])
        try:
            f = pygame.font.Font(str(path), key[0])
        except (OSError, pygame.error):
            # шрифты не скопировали — берём системный с кириллицей
            f = pygame.font.SysFont("segoeui,dejavusans,arial", int(key[0] * .9),
                                    bold=kind != "ui")
        _fonts[key] = f
    return f


def text_surface(text, size, color, kind="ui"):
    key = (str(text), int(round(size)), tuple(color[:3]), kind)
    surf = _texts.get(key)
    if surf is None:
        if len(_texts) > 1500:
            _texts.clear()
        surf = font(size, kind).render(key[0], True, key[2])
        _texts[key] = surf
    return surf


def mix(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def out_cubic(t):
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


_panels = {}
_widths = {}
_alpha_buf = {}


def _chamfer(w, h, c):
    return [(c, 0), (w - 1, 0), (w - 1, h - 1 - c), (w - 1 - c, h - 1), (0, h - 1), (0, c)]


def panel_surface(w, h, fill, border, cut, accent=None):
    key = (w, h, tuple(fill), tuple(border) if border else None, cut, accent)
    surf = _panels.get(key)
    if surf is None:
        if len(_panels) > 260:
            _panels.clear()
        ss = 2 if w * h < 500000 else 1
        big = pygame.Surface((w * ss, h * ss), pygame.SRCALPHA)
        # вертикальный градиент — верх чуть светлее, как матовый металл
        top = mix(fill, (255, 255, 255), .055)
        for y in range(h * ss):
            c = mix(top, fill, y / (h * ss * .6))
            pygame.draw.line(big, (*c, fill[3]), (0, y), (w * ss, y))
        pts = _chamfer(w * ss, h * ss, cut * ss)
        mask = pygame.Surface(big.get_size(), pygame.SRCALPHA)
        pygame.draw.polygon(mask, (255, 255, 255, 255), pts)
        big.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
        if border:
            pygame.draw.polygon(big, border if len(border) == 4 else (*border, 255), pts, ss)
        if accent:
            pygame.draw.rect(big, accent, (0, cut * ss, 3 * ss, (h - cut) * ss))
        surf = pygame.transform.smoothscale(big, (w, h)) if ss > 1 else big
        _panels[key] = surf
    return surf


class Canvas:
    def __init__(self, surface, k=1.0):
        self.s = surface
        self.k = k

    # ------------------------------------------------ перевод единиц ---
    def px(self, v):
        return int(round(v * self.k))

    def R(self, r):
        r = pygame.Rect(r)
        return pygame.Rect(self.px(r.x), self.px(r.y), self.px(r.w), self.px(r.h))

    def font(self, size, kind="ui"):
        return font(size * self.k, kind)

    def width(self, text, size, kind="ui"):
        key = (str(text), round(size * self.k, 1), kind)
        w = _widths.get(key)
        if w is None:
            if len(_widths) > 3000:
                _widths.clear()
            w = _widths[key] = self.font(size, kind).size(key[0])[0]
        return w / self.k

    # ------------------------------------------------ примитивы ---
    def text(self, text, size, color, pos, anchor="topleft", kind="ui", shadow=0,
             alpha=255, fit=None):
        """fit — наибольшая ширина: длинная строка уменьшается, но не вылезает."""
        if fit:
            while size > 7 and self.width(text, size, kind) > fit:
                size -= .5
        surf = text_surface(text, size * self.k, color, kind)
        rect = surf.get_rect(**{anchor: (self.px(pos[0]), self.px(pos[1]))})
        if shadow:
            sh = text_surface(text, size * self.k, (0, 0, 0), kind)
            sh.set_alpha(int(150 * alpha / 255))
            self.s.blit(sh, rect.move(0, self.px(shadow)))
            sh.set_alpha(255)
        if alpha < 255:
            surf.set_alpha(max(0, int(alpha)))
            self.s.blit(surf, rect)
            surf.set_alpha(255)
        else:
            self.s.blit(surf, rect)
        return rect.w / self.k

    def wrap(self, text, size, color, pos, width, lead=1.28, kind="ui", lines=99):
        """Абзац с переносом по ширине; возвращает y под последней строкой."""
        f = self.font(size, kind)
        x, y = pos
        row, out = "", []
        for word in str(text).split():
            probe = (row + " " + word).strip()
            if row and f.size(probe)[0] > width * self.k:
                out.append(row)
                row = word
            else:
                row = probe
        out.append(row)
        for line in out[:lines]:
            self.text(line, size, color, (x, y), kind=kind)
            y += size * lead
        return y

    def panel(self, rect, fill=(*STEEL, 214), border=(*LINE, 110), cut=10, accent=None,
              alpha=255):
        r = self.R(rect)
        if r.w < 2 or r.h < 2:
            return
        surf = panel_surface(r.w, r.h, fill, border, self.px(cut), accent)
        if alpha < 255:
            surf.set_alpha(max(0, int(alpha)))
            self.s.blit(surf, r)
            surf.set_alpha(255)
        else:
            self.s.blit(surf, r)

    def fill(self, rect, color, alpha=255):
        r = self.R(rect)
        if alpha >= 255:
            self.s.fill(color, r)
            return
        key = (r.w, r.h)
        buf = _alpha_buf.get(key)
        if buf is None:
            if len(_alpha_buf) > 60:
                _alpha_buf.clear()
            buf = _alpha_buf[key] = pygame.Surface((max(1, r.w), max(1, r.h)))
        buf.fill(color)
        buf.set_alpha(max(0, int(alpha)))
        self.s.blit(buf, r)

    def line(self, color, a, b, w=1):
        pygame.draw.line(self.s, color, (self.px(a[0]), self.px(a[1])),
                         (self.px(b[0]), self.px(b[1])), max(1, self.px(w)))

    def aaline(self, color, a, b):
        pygame.draw.aaline(self.s, color, (a[0] * self.k, a[1] * self.k),
                           (b[0] * self.k, b[1] * self.k))

    def poly(self, color, pts, w=0):
        pygame.draw.polygon(self.s, color, [(self.px(x), self.px(y)) for x, y in pts],
                            max(1, self.px(w)) if w else 0)

    def circle(self, color, c, r, w=0):
        pygame.draw.circle(self.s, color, (self.px(c[0]), self.px(c[1])), max(1, self.px(r)),
                           max(1, self.px(w)) if w else 0)

    def bar(self, rect, ratio, color, back=(30, 40, 54), ghost=None, ticks=0):
        """Полоса показателя; ghost — догоняющий след недавнего урона."""
        x, y, w, h = rect
        ratio = max(0.0, min(1.0, ratio))
        self.s.fill(back, self.R(rect))
        if ghost is not None and ghost > ratio:
            self.s.fill((226, 222, 210), self.R((x, y, w * min(1.0, ghost), h)))
        if ratio > 0:
            r = self.R((x, y, w * ratio, h))
            self.s.fill(color, r)
            self.s.fill(mix(color, (255, 255, 255), .38), (r.x, r.y, r.w, max(1, r.h // 4)))
        for i in range(1, ticks):
            tx = self.px(x + w * i / ticks)
            pygame.draw.line(self.s, INK, (tx, self.px(y)), (tx, self.px(y + h) - 1))

    def image(self, surf, pos, anchor="topleft", flags=0):
        rect = surf.get_rect(**{anchor: (self.px(pos[0]), self.px(pos[1]))})
        self.s.blit(surf, rect, special_flags=flags)
        return rect


def button(c, rect, label, hover=0.0, press=0.0, primary=False, size=18, icon=None,
           enabled=True, align="center", alpha=255, sub=None):
    """Кнопка: hover и press — плавные значения 0..1."""
    r = pygame.Rect(rect)
    grow = 2.0 * hover - 3.0 * press
    x, y, w, h = r.x - grow, r.y - grow * .5, r.w + grow * 2, r.h + grow
    if primary:
        base = mix((214, 128, 20), (255, 176, 52), hover)
        base = mix(base, (168, 92, 10), press)
        c.panel((x, y, w, h), (*base, 250), (255, 226, 160, 235), 11, alpha=alpha)
        color = (26, 16, 4)
    else:
        base = mix(STEEL, (44, 64, 88), hover)
        base = mix(base, INK, press)
        edge = mix(LINE, AMBER, hover)
        c.panel((x, y, w, h), (*base, 226), (*edge, 130 + int(110 * hover)), 9,
                alpha=alpha)
        if hover > .02:
            c.fill((x, y + 9, 3, (h - 9)), AMBER, int(alpha * hover))
        color = mix((206, 216, 226), (255, 255, 255), hover)
        if not enabled:
            color = (96, 108, 122)
    kind = "title" if size >= 20 else "bold"
    cy = y + h / 2
    if align == "left":
        tx = x + 22 + 6 * hover
        if icon:
            icon(c, (tx + 8, cy), color)
            tx += 30
        c.text(label, size, color, (tx, cy - (7 if sub else 0)), "midleft", kind, alpha=alpha)
        if sub:
            c.text(sub, 11, mix(MUTED, color, .3), (tx, cy + 11), "midleft", alpha=alpha)
    else:
        c.text(label, size, color, (x + w / 2, cy), "center", kind, alpha=alpha, fit=w - 16)


class Smooth:
    """Плавные значения интерфейса: hover, нажатие, выбранность."""

    def __init__(self):
        self.v = {}

    def to(self, key, target, dt, speed=12.0):
        cur = self.v.get(key, 0.0)
        cur += (target - cur) * min(1.0, dt / 1000.0 * speed)
        if abs(cur - target) < .004:
            cur = float(target)
        self.v[key] = cur
        return cur

    def get(self, key, default=0.0):
        return self.v.get(key, default)


_shade = {}


def vignette(target, strength=150):
    """Затемнение краёв меню: картинка в центре, текст читается у края."""
    size = target.get_size()
    key = (size, strength)
    surf = _shade.get(key)
    if surf is None:
        small = pygame.Surface((96, 48), pygame.SRCALPHA)
        for y in range(48):
            for x in range(96):
                d = math.hypot((x - 47.5) / 48 * .9, (y - 23.5) / 24 * .9)
                small.set_at((x, y), (4, 8, 14, int(strength * max(0.0, min(1.0, d - .35)) ** 1.3)))
        surf = _shade[key] = pygame.transform.smoothscale(small, size)
    target.blit(surf, (0, 0))


def side_shade(target, x_from, x_to, alpha, color=(5, 9, 15)):
    """Горизонтальный градиент затемнения под колонкой текста."""
    size = target.get_size()
    key = (size, x_from, x_to, alpha)
    surf = _shade.get(key)
    if surf is None:
        strip = pygame.Surface((256, 1), pygame.SRCALPHA)
        for i in range(256):
            t = (i / 255 - x_from) / ((x_to - x_from) or 1e-6)
            strip.set_at((i, 0), (*color, int(alpha * (1 - ease(t)))))
        surf = _shade[key] = pygame.transform.smoothscale(strip, size)
    target.blit(surf, (0, 0))
