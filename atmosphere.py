# -*- coding: utf-8 -*-
"""Атмосферное рассеивание (Rayleigh + Mie) для неба игры.

Модуль строит фон неба по упрощённой физической модели однократного
рассеивания в экспоненциальной атмосфере (Рэлей + Ми) и мягко подмешивает
палитру карты, чтобы каждая локация сохраняла свой стиль.

Используется в jet.py:
  * compute_sky_surface(theme, w, h)  — небо для атмосферных сцен;
  * horizon_color(theme)              — цвет дымки у горизонта;
  * horizon_haze_surface(theme, ...)  — полупрозрачный слой приземной дымки,
                                        который тает по мере набора высоты.
"""

from __future__ import annotations

import math

import pygame

SPACE_SCENES = ("orbit", "moon", "nebula")

# ---- параметры планеты (км) ----
R_PLANET = 6360.0
R_ATMO = 6420.0
H_RAYLEIGH = 8.0
H_MIE = 1.2
BETA_R = (5.8e-3, 13.5e-3, 33.1e-3)
BETA_M_BASE = 21e-3
SUN_INTENSITY = 20.0
MIE_G = 0.76
TWO_PI = math.pi * 2.0

# Опорная ширина экрана: солнце и фокус заданы в координатах 1200x600.
REF_WIDTH = 1200.0
WIDTH_MID = 600.0

# сцены, у которых разная запылённость и высота солнца:
# turbidity (плотность Ми) и доля палитры темы в итоговом цвете
SCENE_TURBIDITY = {
    "ocean": 1.05,
    "desert": 2.2,
    "mountains": 0.65,
    "city": 2.3,
    "arctic": 0.75,
    "winter": 0.9,
    "mars": 2.6,
}
SCENE_PALETTE_MIX = {
    "ocean": 0.42,
    "desert": 0.46,
    "mountains": 0.40,
    "city": 0.46,
    "arctic": 0.38,
    "winter": 0.42,
    "mars": 0.52,
}
SCENE_SUN_ELEV = {
    "ocean": 46.0,
    "desert": 48.0,
    "mountains": 52.0,
    "city": 21.0,
    "arctic": 34.0,
    "winter": 38.0,
    "mars": 26.0,
}


def has_atmosphere(theme):
    """Есть ли у сцены воздух (в космических сценах — нет)."""
    return theme.get("scene") not in SPACE_SCENES


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def _mix3(a, b, t):
    return (a[0] + (b[0] - a[0]) * t,
            a[1] + (b[1] - a[1]) * t,
            a[2] + (b[2] - a[2]) * t)


def _rayleigh_phase(cos_t):
    return (3.0 / (16.0 * math.pi)) * (1.0 + cos_t * cos_t)


def _mie_phase(cos_t, g=MIE_G):
    g2 = g * g
    return ((1.0 - g2) / (4.0 * math.pi)) / ((1.0 + g2 - 2.0 * g * cos_t) ** 1.5)


def _integrate_ray(elev_rad, dphi, sun_elev_rad, beta_m, n=9):
    """Однократное рассеивание вдоль луча взгляда (y — зенит, z — солнце)."""
    ce = math.cos(elev_rad)
    se = math.sin(elev_rad)
    dx = ce * math.sin(dphi)
    dy = se
    dz = ce * math.cos(dphi)
    sx = 0.0
    sy = math.sin(sun_elev_rad)
    sz = math.cos(sun_elev_rad)
    cos_t = max(-1.0, min(1.0, dx * sx + dy * sy + dz * sz))

    # пересечение луча взгляда с верхней границей атмосферы
    b = R_PLANET * dy
    c = R_ATMO * R_ATMO - R_PLANET * R_PLANET
    t_max = -b + math.sqrt(max(0.0, b * b + c))
    ds = t_max / n

    r_ph = _rayleigh_phase(cos_t)
    m_ph = _mie_phase(cos_t)
    br0, br1, br2 = BETA_R
    bm0 = bm1 = bm2 = beta_m

    acc0 = acc1 = acc2 = 0.0
    tau_v_r = tau_v_m = 0.0
    for i in range(n):
        t = (i + 0.5) * ds
        px = t * dx
        py = R_PLANET + t * dy
        pz = t * dz
        r = math.sqrt(px * px + py * py + pz * pz)
        h = r - R_PLANET
        rho_r = math.exp(-h / H_RAYLEIGH)
        rho_m = math.exp(-h / H_MIE)
        tau_v_r += rho_r * ds
        tau_v_m += rho_m * ds

        # оптическая толща от точки до Солнца (упрощённо, 4 шага)
        dot_ps = px * sx + py * sy + pz * sz
        c2 = R_ATMO * R_ATMO - r * r
        u_max = -dot_ps + math.sqrt(max(0.0, dot_ps * dot_ps + c2))
        # тень планеты
        if dot_ps < 0.0 and (r * r - dot_ps * dot_ps) < R_PLANET * R_PLANET:
            continue
        us = u_max / 4.0
        tau_s_r = tau_s_m = 0.0
        for j in range(4):
            u = (j + 0.5) * us
            qx = px + u * sx
            qy = py + u * sy
            qz = pz + u * sz
            hr = math.sqrt(qx * qx + qy * qy + qz * qz) - R_PLANET
            tau_s_r += math.exp(-hr / H_RAYLEIGH) * us
            tau_s_m += math.exp(-hr / H_MIE) * us

        tau0 = br0 * (tau_v_r + tau_s_r) + bm0 * (tau_v_m + tau_s_m)
        tau1 = br1 * (tau_v_r + tau_s_r) + bm1 * (tau_v_m + tau_s_m)
        tau2 = br2 * (tau_v_r + tau_s_r) + bm2 * (tau_v_m + tau_s_m)
        tr0 = math.exp(-tau0)
        tr1 = math.exp(-tau1)
        tr2 = math.exp(-tau2)
        step = ds * SUN_INTENSITY
        w_r = rho_r * r_ph * step
        w_m = rho_m * m_ph * step
        acc0 += tr0 * (br0 * w_r + bm0 * w_m)
        acc1 += tr1 * (br1 * w_r + bm1 * w_m)
        acc2 += tr2 * (br2 * w_r + bm2 * w_m)
    return acc0, acc1, acc2


def _tone(c):
    """Плёночное тонмаппирование + гамма."""
    v = 1.0 - math.exp(-c)
    if v <= 0.0:
        return 0.0
    return v ** (1.0 / 2.2)


def _scene_params(theme):
    """Возвращает (turbidity, доля палитры, высота солнца в радианах)."""
    scene = theme.get("scene", "ocean")
    turb = SCENE_TURBIDITY.get(scene, 1.25)
    pmix = SCENE_PALETTE_MIX.get(scene, 0.45)
    elev = SCENE_SUN_ELEV.get(scene)
    sy = theme.get("sun_pos", (WIDTH_MID, 170))[1]
    if elev is None:
        # для процедурных секторов — по высоте солнца на экране
        elev = _clamp((600.0 - sy) / 600.0 * 62.0, 6.0, 64.0)
    elif scene in ("ocean", "desert", "mountains", "winter"):
        # чуть опускаем солнце, если на картинке оно низко
        elev = min(elev, _clamp((600.0 - sy) / 600.0 * 80.0, 8.0, 70.0))
    return turb, pmix, math.radians(elev)


def horizon_color(theme):
    """Цвет дымки у горизонта (для перспективной дымки сцены)."""
    turb, pmix, sun_elev = _scene_params(theme)
    beta_m = BETA_M_BASE * turb
    elev = math.radians(2.5)
    dphi = math.radians(55.0)
    a0, a1, a2 = _integrate_ray(elev, dphi, sun_elev, beta_m)
    phys = (_tone(a0), _tone(a1), _tone(a2))
    top = tuple(c / 255.0 for c in theme["top"][:3])
    bot = tuple(c / 255.0 for c in theme["bottom"][:3])
    pal = _mix3(top, bot, 0.94)
    # приблизительная яркость горизонта
    lum = 0.2126 * phys[0] + 0.7152 * phys[1] + 0.0722 * phys[2]
    ratio = _clamp(0.55 + lum * 0.9, 0.55, 1.35)
    graded = tuple(_clamp(c * ratio, 0.0, 1.0) for c in pal)
    out = _mix3(phys, graded, pmix)
    return tuple(int(_clamp(c, 0.0, 1.0) * 255.0) for c in out)


def compute_sky_surface(theme, width, height):
    """Карта неба по модели рассеивания (низкое разрешение + LUT).

    Возвращает поверхность (width x height); в игре она сглаженно
    растягивается до 1200x600 — так расчёт остаётся быстрым.
    """
    w = max(24, int(width))
    h = max(18, int(height))
    turb, pmix, sun_elev = _scene_params(theme)
    beta_m = BETA_M_BASE * turb

    top = tuple(c / 255.0 for c in theme["top"][:3])
    bot = tuple(c / 255.0 for c in theme["bottom"][:3])

    sun_x = float(theme.get("sun_pos", (REF_WIDTH * 0.73, 600 * 0.28))[0])
    if sun_x < 0 or sun_x > REF_WIDTH:
        sun_x = REF_WIDTH * 0.73
    max_elev = math.radians(74.0)

    # ---- LUT по (высота, азимут относительно солнца) ----
    n_elev, n_az = 28, 33
    az_max = math.radians(85.0)
    lut_e = []
    lums = []
    for ie in range(n_elev):
        v = 1.0 - ie / (n_elev - 1)           # 1 — зенит, 0 — горизонт
        elev = max_elev * (v ** 1.15)
        row = []
        for ia in range(n_az):
            dphi = (ia / (n_az - 1) * 2.0 - 1.0) * az_max
            a0, a1, a2 = _integrate_ray(elev, dphi, sun_elev, beta_m)
            c = (_tone(a0), _tone(a1), _tone(a2))
            row.append(c)
            if 4 < ie < n_elev - 4:
                lums.append(0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2])
        lut_e.append(row)
    mean_lum = (sum(lums) / len(lums)) if lums else 1.0
    mean_lum = max(0.05, mean_lum)

    # фокусное расстояние задано в экранных координатах 1200x600,
    # чтобы солнце на небе совпадало с sun_pos темы
    focal = REF_WIDTH * 0.36

    buf = bytearray(w * h * 3)
    inv_az = 1.0 / (2.0 * az_max)
    for py in range(h):
        v = py / (h - 1)
        # высота луча: сверху — почти зенит, снизу — горизонт
        ef = _clamp(v ** 1.12, 0.0, 1.0) * (n_elev - 1)
        ie0 = min(n_elev - 2, int(ef))
        fe = ef - ie0
        row0 = lut_e[ie0]
        row1 = lut_e[ie0 + 1]
        # палитра по вертикали
        tv = v ** 1.08
        pal = (top[0] + (bot[0] - top[0]) * tv,
               top[1] + (bot[1] - top[1]) * tv,
               top[2] + (bot[2] - top[2]) * tv)
        base = py * w * 3
        for px in range(w):
            dx = (px + 0.5) * (REF_WIDTH / w) - sun_x
            dphi = math.atan2(dx, focal)
            af = (dphi * inv_az + 1.0) * 0.5 * (n_az - 1)
            af = _clamp(af, 0.0, n_az - 1.001)
            ia0 = int(af)
            fa = af - ia0
            c00 = row0[ia0]
            c01 = row0[ia0 + 1]
            c10 = row1[ia0]
            c11 = row1[ia0 + 1]
            p0 = _mix3(c00, c01, fa)
            p1 = _mix3(c10, c11, fa)
            phys = _mix3(p0, p1, fe)
            lum = 0.2126 * phys[0] + 0.7152 * phys[1] + 0.0722 * phys[2]
            ratio = _clamp(0.42 + 0.92 * (lum / mean_lum), 0.30, 1.85)
            gr = _clamp(pal[0] * ratio, 0.0, 1.0)
            gg = _clamp(pal[1] * ratio, 0.0, 1.0)
            gb = _clamp(pal[2] * ratio, 0.0, 1.0)
            r = phys[0] * (1.0 - pmix) + gr * pmix
            g = phys[1] * (1.0 - pmix) + gg * pmix
            b = phys[2] * (1.0 - pmix) + gb * pmix
            i = base + px * 3
            buf[i] = int(_clamp(r, 0.0, 1.0) * 255.0)
            buf[i + 1] = int(_clamp(g, 0.0, 1.0) * 255.0)
            buf[i + 2] = int(_clamp(b, 0.0, 1.0) * 255.0)
    return pygame.image.frombytes(bytes(buf), (w, h), "RGB")


def horizon_haze_surface(theme, width, height):
    """Полупрозрачный слой приземной дымки у горизонта.

    Прозрачен в верхней части неба, сгущается к линии горизонта и остаётся
    плотным чуть ниже неё.  В игре слой кладётся поверх неба и сцены под
    ней и плавно растворяется при наборе высоты.
    """
    width = int(width)
    height = int(height)
    surf = pygame.Surface((width, height), pygame.SRCALPHA)
    if not has_atmosphere(theme):
        return surf
    r, g, b = horizon_color(theme)
    horizon_y = int(height * 0.74)
    top_y = max(0, int(height * 0.34))
    span = max(1, horizon_y - top_y)
    below = max(1, height - horizon_y)
    for y in range(top_y, height):
        if y < horizon_y:
            k = (y - top_y) / float(span)
            a = int(96 * (k ** 2.2))
        else:
            k = (y - horizon_y) / float(below)
            a = int(96 * (1.0 - 0.45 * k))
        if a > 0:
            pygame.draw.line(surf, (r, g, b, a), (0, y), (width, y))
    return surf
