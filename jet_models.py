# -*- coding: utf-8 -*-
"""Процедурные 3D-модели авиации для «Небесного штурма».

Каждый самолёт строится из параметров реального планера: длина, размах,
стреловидность, положение крыла, тип воздухозаборника, число килей и
двигателей, ПГО, фонарь, подвески.  Одна и та же модель используется в
ангаре (вращение мышью), в заставке взлёта и в бою.

Рендер: OpenGL (gl_core) с MSAA, бликами, камуфляжем и расшивкой панелей
в шейдере; без видеокарты та же сетка рисуется программно.

Оси модели: +X — нос, +Y — вверх, +Z — к зрителю (левый борт при взгляде
на самолёт, летящий вправо, — ближний).  Единицы — метры.
"""

from __future__ import annotations

import math
from array import array

import pygame

import gl_core

TAU = math.pi * 2.0

# материалы (совпадают с номерами в шейдере)
PAINT, GLASS, METAL, DARK, GLOW, FLAT, DISC, RADOME = range(8)

FLOATS = 12        # pos3 normal3 color3 mat1 uv2


# ====================================================================
#  БАЗОВЫЕ ТИПЫ ПЛАНЕРОВ
#  Доли: продольные размеры — от длины L, размахи — от полуразмаха b/2.
# ====================================================================

_BASE = dict(
    fw=.045, fhh=.050, nl=.20, nose="cone", droop=.0, tailw=.75, tailh=.75,
    sq=2.3, intake="side", ix=.36, iw=.022, ih=.036, iy=-.004, il=.40,
    eng=1, nr=.032, es=.0, noz=.05,
    wx=.42, cr=.26, ct=.08, sw=40.0, wy=.0, dih=0.0, kink=None, tc=.045,
    lerx=None, lez=.0,
    fins=1, fx=.72, vh=.15, vc=.17, vt=.06, vs=48.0, cant=0.0, vz=.05, vy=.7,
    ventral=0.0,
    stab=True, hx=.82, hb=.36, hc=.11, ht=.045, hsw=45.0, hy=.0, hdih=0.0,
    can=None,
    cnp=(.25, .13, .020, .030), spine=.018, seats=1,
    pyl=(.42, .62), tip=False, belly=False, stores="aam",
    pods=(), prop=None, flat=False, gearx=(.22, .58), wthick=1.0,
)


def _g(**kw):
    d = dict(_BASE)
    d.update(kw)
    return d


PRESETS = {
    # поршневые: мотор в носу, прямое трапециевидное крыло
    "prop": _g(nose="prop", nl=.10, fw=.050, fhh=.066, intake=None, tailw=.15,
               tailh=.28, sq=2.1, eng=0, wx=.25, cr=.25, ct=.12, sw=4, wy=-.62,
               dih=5, tc=.13, fx=.83, vh=.13, vc=.15, vt=.08, vs=22, vy=.3,
               hx=.86, hb=.33, hc=.12, ht=.07, hsw=10, hy=.2,
               cnp=(.44, .19, .030, .040), spine=.028, pyl=(.38,), stores="rkt",
               prop=dict(r=.17, n=3), gearx=(.24, .95)),
    # первые реактивные с воздухозаборником в носу (МиГ-15, F-86)
    "sabre": _g(nose="intake", nl=.10, fw=.062, fhh=.072, intake=None, tailw=.5,
                tailh=.5, sq=2.0, nr=.034, wx=.30, cr=.25, ct=.14, sw=38, wy=-.35,
                dih=-1, tc=.10, fx=.70, vh=.21, vc=.22, vt=.09, vs=45, hx=.84,
                hb=.36, hc=.12, ht=.07, hsw=40, hy=.35, cnp=(.27, .18, .030, .040),
                spine=.022, pyl=(.45,), stores="tank"),
    # прямокрылые первого поколения (F-80, Meteor)
    "straight": _g(nose="round", nl=.16, fw=.058, fhh=.066, intake="side", ix=.30,
                   iw=.018, ih=.030, il=.35, tailw=.5, tailh=.55, sq=2.0, wx=.36,
                   cr=.26, ct=.11, sw=8, wy=-.5, dih=4, tc=.12, fx=.76, vh=.15,
                   vc=.17, vt=.09, vs=25, hx=.83, hb=.36, hc=.12, ht=.07, hsw=12,
                   hy=.35, cnp=(.30, .17, .030, .040), pyl=(.4,), stores="tank"),
    # сверхзвук второго поколения: круглая труба с конусом (МиГ-21)
    "mig21": _g(nose="intake", nl=.13, fw=.043, fhh=.047, intake=None, tailw=.85,
                tailh=.85, sq=2.0, nr=.036, wx=.38, cr=.37, ct=.03, sw=57, wy=-.05,
                dih=-2, tc=.045, fx=.66, vh=.20, vc=.24, vt=.08, vs=58, hx=.80,
                hb=.52, hc=.13, ht=.05, hsw=55, hy=-.1, ventral=.05,
                cnp=(.25, .13, .024, .028), spine=.032, pyl=(.45, .68)),
    # бесхвостая дельта (Мираж III, F-102)
    "mirage": _g(nl=.20, fw=.044, fhh=.050, ix=.33, iw=.024, ih=.034, tailw=.85,
                 tailh=.85, nr=.038, wx=.34, cr=.50, ct=.035, sw=59, wy=-.45,
                 dih=-1, tc=.04, fx=.60, vh=.19, vc=.30, vt=.07, vs=58, stab=False,
                 cnp=(.25, .12, .022, .028), spine=.026, pyl=(.40, .66)),
    # третье поколение: «Фантом»
    "phantom": _g(nl=.20, droop=-.010, fw=.050, fhh=.055, ix=.30, iw=.030, ih=.045,
                  il=.50, tailw=.55, tailh=.55, eng=2, es=.032, nr=.026, noz=.03,
                  wx=.37, cr=.38, ct=.08, sw=50, wy=-.55, dih=4, tc=.045, fx=.66,
                  vh=.13, vc=.25, vt=.08, vs=60, hx=.82, hb=.48, hc=.13, ht=.05,
                  hsw=42, hdih=-22, hy=.1, cnp=(.25, .18, .024, .030), spine=.022,
                  seats=2, pyl=(.35, .62)),
    # изменяемая стреловидность (МиГ-23, Су-24)
    "swing": _g(nl=.20, fw=.040, fhh=.050, ix=.33, iw=.024, ih=.042, il=.42,
                nr=.038, tailw=.8, tailh=.8, wx=.42, cr=.18, ct=.07, sw=46, wy=.55,
                dih=-4, tc=.05, lerx=(.16, .10), fx=.60, vh=.21, vc=.28, vt=.08,
                vs=60, hx=.80, hb=.42, hc=.18, ht=.05, hsw=55, hy=-.1, ventral=.07,
                cnp=(.24, .12, .022, .028), spine=.024, pyl=(.30, .48)),
    # лёгкий истребитель с подфюзеляжным заборником (F-16)
    "f16": _g(nl=.17, fw=.040, fhh=.044, intake="chin", ix=.30, iw=.034, ih=.026,
              il=.45, nr=.040, tailw=.9, tailh=.9, wx=.42, cr=.33, ct=.075, sw=40,
              wy=.05, tc=.04, lerx=(.20, .05), fx=.66, vh=.19, vc=.22, vt=.08,
              vs=47, hx=.84, hb=.58, hc=.16, ht=.07, hsw=40, hdih=-10, hy=-.1,
              ventral=.05, cnp=(.25, .19, .026, .040), spine=.016, pyl=(.45, .68),
              tip=True),
    # лёгкие учебно-боевые (T-50, M-346, F-5)
    "light": _g(nl=.20, fw=.036, fhh=.045, ix=.34, iw=.020, ih=.028, il=.45,
                eng=2, es=.024, nr=.020, tailw=.8, tailh=.7, wx=.42, cr=.28,
                ct=.06, sw=32, wy=-.2, tc=.045, lerx=(.14, .03), fx=.68, vh=.17,
                vc=.19, vt=.08, vs=38, hx=.84, hb=.52, hc=.14, ht=.05, hsw=35,
                hy=-.15, cnp=(.27, .18, .022, .034), pyl=(.42, .65), tip=True),
    # двухкилевые четвёртого поколения
    "flanker": _g(nl=.21, droop=-.012, fw=.042, fhh=.046, intake="under", ix=.40,
                  iw=.030, ih=.034, il=.46, eng=2, es=.062, nr=.028, noz=.06,
                  tailw=.9, tailh=.42, sq=2.4, wx=.42, cr=.26, ct=.10, sw=42,
                  wy=.05, tc=.045, lerx=(.24, .055), fins=2, fx=.66, vh=.17,
                  vc=.17, vt=.08, vs=40, vz=.098, hx=.80, hb=.64, hc=.15, ht=.06,
                  hsw=45, hy=-.1, cnp=(.245, .15, .024, .040), spine=.018,
                  pyl=(.45, .62, .78), tip=True, sting=.06),
    "mig29": _g(nl=.19, droop=-.008, fw=.042, fhh=.048, intake="under", ix=.38,
                iw=.032, ih=.032, il=.48, eng=2, es=.060, nr=.030, noz=.05,
                tailw=.9, tailh=.42, sq=2.4, wx=.42, cr=.29, ct=.08, sw=42,
                wy=.05, lerx=(.22, .060), fins=2, fx=.66, vh=.165, vc=.19, vt=.07,
                vs=47, cant=6, vz=.095, hx=.80, hb=.66, hc=.17, ht=.06, hsw=50,
                hy=-.1, cnp=(.25, .14, .024, .038), pyl=(.42, .60, .76)),
    "eagle": _g(nl=.19, fw=.044, fhh=.048, ix=.33, iw=.032, ih=.048, il=.48,
                intake="box", eng=2, es=.040, nr=.032, noz=.05, tailw=1.2,
                tailh=.55, sq=3.0, wx=.40, cr=.34, ct=.09, sw=45, wy=.45, tc=.045,
                dih=-1, fins=2, fx=.70, vh=.17, vc=.17, vt=.07, vs=37, vz=.100,
                hx=.82, hb=.66, hc=.17, ht=.06, hsw=50, hy=.0,
                cnp=(.25, .17, .026, .042), pyl=(.42, .58)),
    "hornet": _g(nl=.19, fw=.040, fhh=.050, ix=.46, iw=.026, ih=.030, il=.35,
                 eng=2, es=.030, nr=.027, noz=.05, tailw=1.1, tailh=.6, wx=.44,
                 cr=.24, ct=.10, sw=27, wy=.35, dih=-3, lerx=(.27, .065), fins=2,
                 fx=.64, vh=.155, vc=.16, vt=.07, vs=41, cant=20, vz=.055, hx=.82,
                 hb=.60, hc=.14, ht=.07, hsw=42, hdih=-2, hy=-.1,
                 cnp=(.26, .17, .024, .040), pyl=(.38, .58, .74), tip=True),
    "tomcat": _g(nl=.19, fw=.040, fhh=.050, ix=.34, iw=.034, ih=.044, il=.50,
                 intake="box", eng=2, es=.075, nr=.030, noz=.05, tailw=1.2,
                 tailh=.35, sq=3.0, wx=.42, cr=.18, ct=.07, sw=32, wy=.35, dih=-2,
                 lerx=(.20, .11), fins=2, fx=.68, vh=.145, vc=.16, vt=.06, vs=47,
                 cant=5, vz=.085, hx=.84, hb=.52, hc=.17, ht=.05, hsw=50,
                 ventral=.03, cnp=(.25, .20, .024, .040), seats=2, pyl=(.32,),
                 belly=True),
    # дельта с ПГО (Тайфун, Рафаль, Грипен, J-10)
    "canard": _g(nl=.19, fw=.040, fhh=.048, ix=.36, iw=.022, ih=.030, il=.42,
                 nr=.036, tailw=.85, tailh=.85, wx=.42, cr=.46, ct=.05, sw=50,
                 wy=-.30, tc=.04, fx=.66, vh=.19, vc=.24, vt=.08, vs=50,
                 stab=False, can=(.26, .36, .12, .035, 48, .45, 0),
                 cnp=(.25, .16, .024, .038), pyl=(.35, .55, .74), tip=True),
    # малозаметные пятого поколения
    "stealth": _g(nl=.20, fw=.046, fhh=.046, sq=2.0, intake="box", ix=.35, iw=.044,
                  ih=.036, il=.50, eng=2, es=.036, nr=.028, noz=.04, tailw=1.5,
                  tailh=.55, wx=.38, cr=.46, ct=.06, sw=42, wy=.25, dih=-3,
                  tc=.04, fins=2, fx=.66, vh=.145, vc=.21, vt=.08, vs=30, cant=28,
                  vz=.095, hx=.84, hb=.66, hc=.18, ht=.05, hsw=42, hy=.05,
                  cnp=(.25, .17, .026, .040), spine=.020, pyl=(), stores="none"),
    # тяжёлые самолёты (боссы)
    "bomber": _g(nl=.08, nose="round", fw=.042, fhh=.050, intake=None, sq=2.0,
                 tailw=.25, tailh=.35, eng=0, wx=.30, cr=.16, ct=.06, sw=35,
                 wy=.55, dih=-2, tc=.11, fx=.80, vh=.18, vc=.17, vt=.08, vs=40,
                 hx=.86, hb=.38, hc=.10, ht=.05, hsw=35, hy=.3,
                 cnp=(.085, .05, .026, .022), spine=.0, pyl=(), stores="none"),
}


# ====================================================================
#  СЕТКА
# ====================================================================

def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _norm(a):
    n = math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2]) or 1.0
    return (a[0] / n, a[1] / n, a[2] / n)


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


class Mesh:
    """Накопитель треугольников: непрозрачные отдельно от прозрачных."""

    def __init__(self):
        self.solid = array("f")
        self.glass = array("f")
        self.anchors = {"exhausts": [], "props": [], "dome": None}

    def tri(self, pts, norms, col, mat, uvs):
        out = self.glass if mat in (GLASS, DISC) else self.solid
        for p, n, uv in zip(pts, norms, uvs):
            out.extend((p[0], p[1], p[2], n[0], n[1], n[2],
                        col[0], col[1], col[2], float(mat), uv[0], uv[1]))

    def grid(self, rows, col, mat, wrap=False, flip=False, uv=None, flat=False,
             colf=None):
        """Поверхность по сетке точек rows[i][j] со сглаженными нормалями."""
        n, m = len(rows), len(rows[0])
        norms = None
        sign = -1.0 if flip else 1.0
        if not flat:
            norms = []
            for i in range(n):
                line = []
                i0, i1 = max(0, i - 1), min(n - 1, i + 1)
                for j in range(m):
                    if wrap:
                        j0, j1 = (j - 1) % m, (j + 1) % m
                    else:
                        j0, j1 = max(0, j - 1), min(m - 1, j + 1)
                    du = _sub(rows[i1][j], rows[i0][j])
                    dv = _sub(rows[i][j1], rows[i][j0])
                    c = _cross(du, dv)
                    if c[0] * c[0] + c[1] * c[1] + c[2] * c[2] < 1e-14:
                        # вырожденный полюс: берём нормаль соседнего ряда
                        k = i1 if i == 0 else i0
                        dv = _sub(rows[k][j1], rows[k][j0])
                        c = _cross(du, dv)
                    c = _norm(c)
                    line.append((c[0] * sign, c[1] * sign, c[2] * sign))
                norms.append(line)
        cols = m if wrap else m - 1
        for i in range(n - 1):
            color = colf(i) if colf else col
            for j in range(cols):
                k = (j + 1) % m
                a, b, c, d = rows[i][j], rows[i + 1][j], rows[i + 1][k], rows[i][k]
                if uv is None:
                    ua = ub = uc = ud = (-9.0, -9.0)
                else:
                    ua, ub = uv(i, j), uv(i + 1, j)
                    uc, ud = uv(i + 1, j + 1), uv(i, j + 1)
                if flat:
                    nn = _norm(_cross(_sub(b, a), _sub(d, a)))
                    if nn == (0.0, 0.0, 0.0):
                        nn = _norm(_cross(_sub(c, b), _sub(d, b)))
                    nn = (nn[0] * sign, nn[1] * sign, nn[2] * sign)
                    na = nb = nc = nd = nn
                else:
                    na, nb = norms[i][j], norms[i + 1][j]
                    nc, nd = norms[i + 1][k], norms[i][k]
                self.tri((a, b, c), (na, nb, nc), color, mat, (ua, ub, uc))
                self.tri((a, c, d), (na, nc, nd), color, mat, (ua, uc, ud))

    def fan(self, center, ring, normal, col, mat):
        m = len(ring)
        for j in range(m):
            self.tri((center, ring[j], ring[(j + 1) % m]), (normal,) * 3, col, mat,
                     ((-9, -9),) * 3)

    def tube(self, x0, x1, r0, r1, y, z, col, mat, seg=14, cap0=None, cap1=None,
             steps=1):
        """Труба вдоль X от x0 (перед) до x1 (зад)."""
        rows = []
        for s in range(steps + 1):
            t = s / steps
            x, r = x0 + (x1 - x0) * t, r0 + (r1 - r0) * t
            rows.append([(x, y + r * math.sin(TAU * j / seg),
                          z + r * math.cos(TAU * j / seg)) for j in range(seg)])
        self.grid(rows, col, mat, wrap=True)
        if cap0 is not None:
            self.fan((x0, y, z), rows[0], (1, 0, 0), cap0[0], cap0[1])
        if cap1 is not None:
            self.fan((x1, y, z), rows[-1], (-1, 0, 0), cap1[0], cap1[1])


def _section(x, w, ht, hb, yc, sq, seg, zc=0.0):
    """Кольцо фюзеляжа: суперэллипс с разной верхней и нижней высотой."""
    pts = []
    e = 2.0 / sq
    for j in range(seg):
        a = TAU * j / seg
        ca, sa = math.cos(a), math.sin(a)
        z = w * math.copysign(abs(ca) ** e, ca)
        h = ht if sa >= 0 else hb
        pts.append((x, yc + h * math.copysign(abs(sa) ** e, sa), zc + z))
    return pts


def _interp(keys, t):
    """Плавная (Эрмит) интерполяция контрольных сечений по t."""
    n = len(keys)
    if t <= keys[0][0]:
        return keys[0][1:]
    if t >= keys[-1][0]:
        return keys[-1][1:]
    for i in range(n - 1):
        t0, t1 = keys[i][0], keys[i + 1][0]
        if t <= t1:
            break
    u = (t - t0) / (t1 - t0)
    res = []
    for k in range(1, len(keys[0])):
        p0, p1 = keys[i][k], keys[i + 1][k]
        d = (p1 - p0) / (t1 - t0)

        def slope(a):
            if a <= 0 or a >= n - 1:
                return d
            s0 = (keys[a][k] - keys[a - 1][k]) / (keys[a][0] - keys[a - 1][0])
            s1 = (keys[a + 1][k] - keys[a][k]) / (keys[a + 1][0] - keys[a][0])
            if s0 * s1 <= 0:
                return 0.0
            return 2.0 * s0 * s1 / (s0 + s1)

        m0, m1 = slope(i) * (t1 - t0), slope(i + 1) * (t1 - t0)
        u2, u3 = u * u, u * u * u
        res.append((2 * u3 - 3 * u2 + 1) * p0 + (u3 - 2 * u2 + u) * m0
                   + (-2 * u3 + 3 * u2) * p1 + (u3 - u2) * m1)
    return tuple(res)


_CH = (0.0, .025, .10, .25, .45, .70, .88, 1.0)
_TH = (0.0, .34, .68, .95, 1.0, .66, .30, .03)


class _Builder:
    def __init__(self, geom, colors):
        self.g = geom
        self.c = colors
        self.m = Mesh()
        self.L = float(geom["L"])
        self.hb = float(geom["b"]) * 0.5
        self.seg = 6 if geom["flat"] else 26

    def X(self, frac):
        """Доля длины от носа -> координата X."""
        return self.L * (0.5 - frac)

    # ---------------- несущие поверхности ----------------

    def surface(self, stations, tc, mat=PAINT, col=None, tag=0.0):
        """Крыло/киль по сечениям: (передняя кромка xyz, хорда, нормаль толщины)."""
        col = col or self.c["top"]
        top, bot = [], []
        fine = []
        for k in range(len(stations) - 1):
            a, b = stations[k], stations[k + 1]
            steps = 3
            for s in range(steps):
                t = s / steps
                fine.append((tuple(a[0][i] + (b[0][i] - a[0][i]) * t for i in range(3)),
                             a[1] + (b[1] - a[1]) * t, a[2]))
        fine.append(stations[-1])
        for le, chord, nv in fine:
            h = tc * chord * 0.5
            top.append([(le[0] - c * chord, le[1] + nv[1] * h * th, le[2] + nv[2] * h * th)
                        for c, th in zip(_CH, _TH)])
            bot.append([(le[0] - c * chord, le[1] - nv[1] * h * th, le[2] - nv[2] * h * th)
                        for c, th in zip(_CH, _TH)])
        n = len(fine) - 1

        def uv(i, j):
            return (_CH[j], tag + i / n)

        # ориентация нормали: «верх» обязан смотреть вдоль nv
        nv = fine[0][2]
        du, dv = _sub(top[1][3], top[0][3]), _sub(top[0][4], top[0][2])
        c = _cross(du, dv)
        flip = (c[1] * nv[1] + c[2] * nv[2]) < 0
        self.m.grid(top, col, mat, flip=flip, uv=uv, flat=self.g["flat"])
        self.m.grid(bot, col, mat, flip=not flip, uv=uv, flat=self.g["flat"])
        # законцовка
        tt, bb = top[-1], bot[-1]
        self.m.grid([tt, bb], col, mat, flat=True)

    def wing(self, side, root_z, x_le, y, half, cr, ct, sweep, dih, tc,
             kink=None, tag=0.0):
        """Консоль: side=+1 ближняя, -1 дальняя. Возвращает точку законцовки."""
        d = math.radians(dih)
        sl = math.tan(math.radians(sweep))
        nv = (0.0, math.cos(d), -math.sin(d) * side)
        span = half - root_z
        st = [((x_le, y, side * root_z), cr, nv)]
        if kink:
            kz, kc = kink[:2]      # доля полуразмаха и хорда излома (доля корневой)
            z = span * kz
            st.append(((x_le - sl * z, y + math.tan(d) * z, side * (root_z + z)),
                       cr * kc, nv))
            if len(kink) > 2:
                sl2 = math.tan(math.radians(kink[2]))
            else:
                sl2 = sl
            x_tip = x_le - sl * z - sl2 * (span - z)
        else:
            x_tip = x_le - sl * span
        tip = (x_tip, y + math.tan(d) * span, side * half)
        st.append((tip, ct, nv))
        self.surface(st, tc, tag=tag)
        self.stations = st
        return tip

    def wing_at(self, z):
        """Точка на передней кромке и хорда на расстоянии z от оси."""
        st = self.stations
        for a, b in zip(st, st[1:]):
            za, zb = abs(a[0][2]), abs(b[0][2])
            if z <= zb or b is st[-1]:
                t = (z - za) / max(1e-6, zb - za)
                t = max(0.0, min(1.0, t))
                return (tuple(a[0][i] + (b[0][i] - a[0][i]) * t for i in range(3)),
                        a[1] + (b[1] - a[1]) * t)
        return st[-1][0], st[-1][1]

    # ---------------- фюзеляж ----------------

    def fuselage(self):
        g, L, c, m = self.g, self.L, self.c, self.m
        fw, fh = g["fw"] * L, g["fhh"] * L
        nl, nose = g["nl"], g["nose"]
        sq = g["sq"]
        dy = g["droop"] * L
        twin = g["eng"] == 2
        end = 1.0 - g["noz"] if g["eng"] else 1.0
        tw, th = g["tailw"] * fw, g["tailh"] * fh
        if nose == "intake":
            r = .62
            keys = [(0.0, fw * r, fh * r, fh * r, 0, 2.0),
                    (.02, fw * (r + .05), fh * (r + .05), fh * (r + .05), 0, 2.0),
                    (nl, fw * .88, fh * .88, fh * .88, 0, sq)]
        elif nose == "prop":
            r = g.get("cowl", .80)
            keys = [(g.get("spin", .05), fw * r * .80, fh * r * .74, fh * r * .74, 0, 2.0),
                    (g.get("spin", .05) + .012, fw * r, fh * r * .9, fh * r * .9, 0, 2.0),
                    (nl + .10, fw * (r + .1), fh * .92, fh * .95, 0, sq)]
        elif nose == "round":
            keys = [(0.0, .001, .001, .001, dy, 2.0),
                    (nl * .10, fw * .40, fh * .38, fh * .40, dy * .9, 2.0),
                    (nl * .35, fw * .70, fh * .66, fh * .72, dy * .6, 2.0),
                    (nl, fw * .96, fh * .95, fh * .98, 0, sq)]
        else:
            keys = [(0.0, .001, .001, .001, dy, 2.0),
                    (nl * .12, fw * .17, fh * .16, fh * .16, dy * .93, 2.0),
                    (nl * .45, fw * .52, fh * .50, fh * .50, dy * .65, 2.0),
                    (nl, fw * .86, fh * .84, fh * .84, dy * .15, 2.0 + (sq - 2) * .4)]
        keys += [(.34 if nl < .30 else nl + .05, fw, fh, fh, 0, sq),
                 (.58, fw * 1.02, fh * (1.0 if not twin else .92), fh * .98, 0, sq),
                 (.80, fw * .55 + tw * .5, fh * .5 + th * .5, fh * .45 + th * .5, 0, sq),
                 (end, tw, th, th, g.get("taily", 0.0) * L, sq)]
        keys.sort(key=lambda k: k[0])
        count = 46
        t0 = keys[0][0]
        ts = []
        for i in range(count + 1):
            u = i / count
            # гуще у носа, чтобы оживало было гладким
            ts.append(t0 + (end - t0) * (u * .55 + .45 * u * u))
        rows = []
        for t in ts:
            w, ht_, hb_, yc, s = _interp(keys, t)
            rows.append(_section(self.X(t), max(.001, w), max(.001, ht_),
                                 max(.001, hb_), yc, s, self.seg))
        rad = nl * (.55 if nose == "cone" else -1)
        seg = self.seg

        def uv(i, j):
            return (10.0 + self.X(ts[i]) + L, j / seg)

        cut = 0
        if nose == "cone" and g.get("radome", True):
            while ts[cut] < rad:
                cut += 1
            m.grid(rows[:cut + 1], c["radome"], RADOME, wrap=True, flip=True,
                   flat=g["flat"])
        m.grid(rows[cut:], c["top"], PAINT, wrap=True, flip=True,
               uv=lambda i, j: uv(i + cut, j), flat=g["flat"])
        # хвостовой торец
        tail = rows[-1]
        cx = sum(p[1] for p in tail) / len(tail)
        m.fan((self.X(end), cx, 0.0), tail, (-1, 0, 0), (.10, .10, .11), DARK)
        self.keys = keys

        if nose == "intake":
            ring = rows[0]
            inner = [(p[0] - .25, p[1] * .90, p[2] * .90) for p in ring]
            m.grid([ring, [(p[0] + .02, p[1] * .95, p[2] * .95) for p in ring]],
                   c["metal"], METAL, wrap=True)
            m.fan((self.X(.0) - .4, 0, 0), inner, (1, 0, 0), (.02, .02, .025), DARK)
            cone = g.get("cone", .55)
            if cone > 0:
                r = fh * .62 * cone
                m.tube(self.X(0) + r * 1.5, self.X(0) - .5, .01, r, 0, 0,
                       c["radome"], RADOME, seg=16)
            else:
                m.tri(((self.X(0) + .02, fh * .58, 0), (self.X(0) + .02, -fh * .58, 0),
                       (self.X(.04), 0, .01)), ((0, 0, 1),) * 3, c["metal"], METAL,
                      ((-9, -9),) * 3)
        if nose in ("cone", "intake") and g.get("pitot", True):
            y0 = dy if nose == "cone" else -fh * .55
            m.tube(self.X(0) + L * .045, self.X(.012), .012, .035, y0, 0,
                   (.25, .26, .28), DARK, seg=6)
        self.m.anchors["nose"] = (self.X(0), dy, 0)

    def body_half(self, t):
        w, ht_, hb_, yc, _ = _interp(self.keys, t)
        return w, ht_, hb_, yc

    # ---------------- воздухозаборники ----------------

    def intakes(self):
        g, L, c, m = self.g, self.L, self.c, self.m
        kind = g["intake"]
        if not kind:
            return
        ix, iw, ih, il = g["ix"], g["iw"] * L, g["ih"] * L, g["il"]
        fw, fh = g["fw"] * L, g["fhh"] * L
        iy = g["iy"] * L
        if kind == "chin":
            specs = [(0.0, -fh * .95, iw, ih, 3.2, 0)]
        elif kind == "under":
            z = max(g["es"] * L, fw + iw * .55)
            specs = [(s * z, -fh * .62, iw, ih, 5.0, s) for s in (1, -1)]
        elif kind == "box":
            specs = [(s * (fw + iw * .45), iy, iw, ih, 5.0, s) for s in (1, -1)]
        else:
            specs = [(s * (fw + iw * .15), iy, iw, ih, 2.8, s) for s in (1, -1)]
        for z, y, w, h, sq, s in specs:
            rows = []
            steps = 14
            rake = .035 * L if kind in ("box", "under") else .012 * L
            for i in range(steps + 1):
                u = i / steps
                t = ix + il * u
                # к хвосту канал растворяется в фюзеляже
                k = 1.0 if u < .45 else 1.0 - .55 * ((u - .45) / .55) ** 1.6
                zz = z
                hh = h * (.92 + .08 * min(1, u * 8)) * (1.0 - .25 * max(0, u - .5))
                yy = y
                if kind in ("side", "box"):
                    zz = z * (1.0 - .28 * max(0.0, u - .4))
                elif kind == "chin":
                    yy = y + h * .75 * max(0.0, u - .3)
                elif g["eng"] == 2:
                    # «Фланкер»: канал переходит в мотогондолу
                    e = g["es"] * L
                    zz = s * (abs(z) + (e - abs(z)) * u)
                    yy = y + (-.10 * fh - y) * u * .8
                    k = 1.0 + (g["nr"] * L * 1.12 / w - 1.0) * u
                    hh = h + (g["nr"] * L * 1.12 - h) * u
                ring = _section(self.X(t), w * (k if kind != "under" else k), hh, hh,
                                yy, sq + (2.4 - sq) * u if kind != "box" else sq,
                                20, zz)
                if i == 0:
                    # скошенная кромка: верхняя губа впереди
                    ring = [(p[0] + rake * (p[1] - yy) / hh, p[1], p[2]) for p in ring]
                rows.append(ring)
            base = ix

            def uv(i, j):
                return (10.0 + self.X(base + il * i / steps) + L, j / 20 + .5)

            m.grid(rows, c["top"], PAINT, wrap=True, flip=True, uv=uv)
            lip = rows[0]
            cy = sum(p[1] for p in lip) / 20
            cz = sum(p[2] for p in lip) / 20
            inner = [(p[0] - .10, cy + (p[1] - cy) * .84, cz + (p[2] - cz) * .80)
                     for p in lip]
            m.grid([lip, inner], tuple(v * .45 for v in c["metal"]), DARK, wrap=True)
            deep = (sum(p[0] for p in lip) / 20 - .9, cy, cz)
            m.fan(deep, inner, (1, 0, 0), (.015, .016, .02), DARK)

    # ---------------- двигатели ----------------

    def engines(self):
        g, L, m, c = self.g, self.L, self.m, self.c
        if g["eng"]:
            nr = g["nr"] * L
            x0 = self.X(1.0 - g["noz"] - .015)
            x1 = self.X(1.0)
            zs = (0.0,) if g["eng"] == 1 else (g["es"] * L, -g["es"] * L)
            y = (g.get("taily", 0.0) - (.10 * g["fhh"] if g["intake"] == "under" else 0)) * L
            for z in zs:
                if g["intake"] == "under" and g["eng"] == 2:
                    m.tube(self.X(g["ix"] + g["il"] - .02), x0, nr * 1.12, nr * 1.12, y, z,
                           tuple(.35 * a + .20 for a in c["metal"]), METAL, seg=20)
                m.tube(x0 + .25, x0 - (x0 - x1) * .35, nr * 1.08, nr * 1.06, y, z,
                       c["metal"], METAL, seg=20)
                m.tube(x0 - (x0 - x1) * .35, x1, nr * 1.04, nr * .78, y, z,
                       (.20, .20, .22), METAL, seg=20, steps=2)
                m.tube(x1, x1 + .5, nr * .76, nr * .55, y, z, (.05, .045, .045), DARK,
                       seg=20, cap1=((.95, .42, .12), GLOW))
                m.anchors["exhausts"].append((x1, y, z))
        for pod in g["pods"]:
            self.pod(pod)
        if g["prop"] and g["nose"] == "prop":
            p = g["prop"]
            spin = g.get("spin", .05)
            r = g["fhh"] * L * g.get("cowl", .80) * p.get("sp", .55)
            x = self.X(spin)
            m.tube(x + L * .055, x, .02, r, 0, 0, c.get("spin", c["radome"]), RADOME,
                   seg=16, steps=3)
            self.blades(x + L * .018, 0, 0, p["r"] * L, p["n"])
            m.anchors["exhausts"].append((self.X(spin + .10), .2 * g["fhh"] * L,
                                          g["fw"] * L))
            if g.get("radial"):
                m.tube(x + .06, x - .1, r * 1.02, g["fhh"] * L * g.get("cowl", .8) * .8,
                       0, 0, (.03, .03, .035), DARK, seg=20)
            else:
                for i in range(6):        # выхлопные патрубки
                    for s in (1, -1):
                        m.tube(self.X(spin + .05 + i * .017), self.X(spin + .06 + i * .017),
                               .05, .06, g["fhh"] * L * .35, s * g["fw"] * L * .84,
                               (.12, .09, .07), DARK, seg=6)

    def blades(self, x, y, z, r, n):
        m = self.m
        m.anchors["props"].append((x, y, z, r))
        ring = [(x, y + r * math.sin(TAU * j / 32), z + r * math.cos(TAU * j / 32))
                for j in range(32)]
        m.fan((x, y, z), ring, (1, 0, 0), (.55, .56, .58), DISC)
        for k in range(n):
            a = TAU * k / n + .5
            ca, sa = math.cos(a), math.sin(a)
            w = r * .075
            pts = [(x + .03, y + sa * r * .12 - ca * w, z + ca * r * .12 + sa * w),
                   (x - .03, y + sa * r * .12 + ca * w, z + ca * r * .12 - sa * w),
                   (x - .02, y + sa * r * .97 + ca * w * .6, z + ca * r * .97 - sa * w * .6),
                   (x + .02, y + sa * r * .97 - ca * w * .6, z + ca * r * .97 + sa * w * .6)]
            m.tri((pts[0], pts[1], pts[2]), ((1, 0, 0),) * 3, (.06, .06, .065), DARK,
                  ((-9, -9),) * 3)
            m.tri((pts[0], pts[2], pts[3]), ((1, 0, 0),) * 3, (.06, .06, .065), DARK,
                  ((-9, -9),) * 3)

    def pod(self, p):
        """Мотогондола: (x доля, y, z в метрах, радиус, длина, винт)."""
        m, c = self.m, self.c
        x, y, z, r, ln = p[:5]
        prop = p[5] if len(p) > 5 else 0
        for s in (1, -1):
            x0 = self.X(x)
            if prop:
                m.tube(x0 + r, x0, .05, r * .55, y, s * z, (.3, .3, .32), METAL, seg=12,
                       steps=2)
                self.blades(x0 + r * .5, y, s * z, prop, 4)
                rows = [(0, .6), (.1, .95), (.45, 1.0), (.8, .6), (1, .15)]
            else:
                rows = [(0, .88), (.06, 1.0), (.5, 1.0), (.85, .78), (1, .62)]
            rr = [[(x0 - t * ln, y + r * k * math.sin(TAU * j / 18),
                    s * z + r * k * math.cos(TAU * j / 18)) for j in range(18)]
                  for t, k in rows]
            m.grid(rr, c["top"], PAINT, wrap=True)
            if not prop:
                m.fan((x0 - r * .6, y, s * z), rr[0], (1, 0, 0), (.02, .02, .025), DARK)
                m.fan((x0 - ln, y, s * z), rr[-1], (-1, 0, 0), (.9, .4, .12), GLOW)
                m.anchors["exhausts"].append((x0 - ln, y, s * z))
            # пилон
            if y < 0 or p[-1] == "pylon":
                py = y + r * .9
                self.surface([((x0 - ln * .15, py, s * z), ln * .6, (0, 0, 1)),
                              ((x0 - ln * .30, py + r * .9, s * z), ln * .6, (0, 0, 1))],
                             .08)

    # ---------------- фонарь ----------------

    def canopy(self):
        g, L, m, c = self.g, self.L, self.m, self.c
        cx, cl, cw, ch = g["cnp"]
        if cl <= 0:
            return
        w, ht_, _, yc = self.body_half(cx)
        cw, ch = cw * L, ch * L
        base = yc + ht_ * .62
        rows = []
        n = 16
        for i in range(n + 1):
            u = i / n
            # каплевидный профиль: крутой козырёк, пологий сход
            prof = math.sin(math.pi * min(1.0, u ** .78)) ** .62 if 0 < u < 1 else .0
            x = self.X(cx - cl * .5 + cl * u)
            _, h2, _, y2 = self.body_half(cx - cl * .5 + cl * u)
            floor = y2 + h2 * .60
            rows.append([(x, floor + (h2 * .40 + ch) * prof * math.sin(math.pi * j / 14)
                          if prof else floor,
                          cw * (prof ** .8) * math.cos(math.pi * j / 14))
                         for j in range(15)])
        m.grid(rows, c["glass"], GLASS, flip=True,
               uv=lambda i, j: (i / n * (2 if g["seats"] == 2 else 1), j / 14))
        # силуэт кресла и пилота под стеклом
        for k in range(g["seats"] if g["cnp"][3] > .022 else 0):
            px = self.X(cx - cl * .05 + (k - (g["seats"] - 1) * .5) * cl * .36)
            r = ch * .36
            py = base + ht_ * .25 + ch * .30
            m.tube(px - r * .9, px - r * 1.5, r * .9, r * .9, py, 0, (.06, .06, .07), DARK,
                   seg=10, cap0=((.07, .07, .08), DARK))
            head = [[(px + r * .8 * math.cos(math.pi * i / 6),
                      py + r * .8 * math.sin(math.pi * i / 6) * math.sin(TAU * j / 10),
                      r * .8 * math.sin(math.pi * i / 6) * math.cos(TAU * j / 10))
                     for j in range(10)] for i in range(7)]
            m.grid(head, (.55, .57, .58), FLAT, wrap=True)
        # гаргрот
        sp = g["spine"] * L
        if sp > 0:
            x0, x1 = cx + cl * .22, min(.86, cx + cl * .5 + .42)
            rows = []
            for i in range(13):
                u = i / 12
                t = x0 + (x1 - x0) * u
                ww, h2, _, y2 = self.body_half(t)
                k = (1.0 - u) ** .55 if u < 1 else 0.0
                k *= min(1.0, .72 + u * 2)
                rows.append([(self.X(t), y2 + h2 * .72 + (h2 * .28 * min(1, k * 2) + sp * 1.25 * k)
                              * math.sin(math.pi * j / 12),
                              min(cw * 1.02, ww * .8) * (.35 + .65 * k)
                              * math.cos(math.pi * j / 12)) for j in range(13)])
            m.grid(rows, c["top"], PAINT, flip=True,
                   uv=lambda i, j: (10.0 + L + self.X(x0 + (x1 - x0) * i / 12), j / 24))

    # ---------------- подвески ----------------

    def missile(self, x, y, z, ln, r, col=(.86, .87, .88), tip=(.55, .57, .60)):
        m = self.m
        rows = [(0, .02), (.05, .6), (.12, 1.0), (.97, 1.0), (1.0, .7)]
        rr = [[(x - t * ln, y + r * k * math.sin(TAU * j / 8),
                z + r * k * math.cos(TAU * j / 8)) for j in range(8)] for t, k in rows]
        m.grid(rr[:3], tip, FLAT, wrap=True)
        m.grid(rr[2:], col, FLAT, wrap=True)
        for fx, fs in ((.28, 2.6), (.84, 3.4)):
            for a in (math.pi * .25, math.pi * .75, math.pi * 1.25, math.pi * 1.75):
                ca, sa = math.cos(a), math.sin(a)
                p0 = (x - fx * ln, y + sa * r, z + ca * r)
                p1 = (x - (fx + .12) * ln, y + sa * r, z + ca * r)
                p2 = (x - (fx + .12) * ln, y + sa * r * fs, z + ca * r * fs)
                n = (0, ca, -sa)
                m.tri((p0, p1, p2), (n, n, n), col, FLAT, ((-9, -9),) * 3)

    def stores(self):
        g, L = self.g, self.L
        kind = g["stores"]
        if kind == "none":
            return
        tc = g["tc"]
        for zf in g["pyl"]:
            z = self.hb * zf
            le, chord = self.wing_at(z)
            drop = tc * chord * .5
            for s in (1, -1):
                y = le[1] - drop
                if kind == "tank":
                    r = L * .021
                    rows = [(0, .03), (.12, .6), (.3, 1), (.65, .95), (1, .05)]
                    ln = L * .28
                    rr = [[(le[0] + .3 - t * ln, y - r * 1.5 + r * k * math.sin(TAU * j / 12),
                            s * z + r * k * math.cos(TAU * j / 12)) for j in range(12)]
                          for t, k in rows]
                    self.m.grid(rr, self.c["belly"], PAINT, wrap=True)
                elif kind == "rkt":
                    for q in (-.35, .35):
                        self.missile(le[0] + .1, y - .22, s * (z + q), 1.5, .06,
                                     (.35, .37, .30), (.45, .40, .25))
                else:
                    big = zf < .5
                    ln = 3.6 if big else 2.9
                    r = .11 if big else .085
                    self.surface([((le[0] - chord * .15, y, s * z), chord * .45, (0, 0, 1)),
                                  ((le[0] - chord * .2, y - .34, s * z), chord * .42, (0, 0, 1))],
                                 .07)
                    self.missile(le[0] + .25, y - .42, s * z, ln, r)
        if g["tip"]:
            le, chord = self.stations[-1][0], self.stations[-1][1]
            for s in (1, -1):
                self.missile(le[0] + .9, le[1], s * (abs(le[2]) + .09), 2.9, .075)
        if g["belly"]:
            for z in (-.7, .7):
                self.missile(self.X(.42), -g["fhh"] * L - .35, z, 4.0, .18)

    # ---------------- опознавательные знаки ----------------

    def insignia(self, origin, ax, ay, nrm, size):
        """Знак ВВС в плоскости (ax, ay) с центром origin."""
        rings = self.c.get("roundel")
        if not rings:
            return
        m = self.m
        for k, item in enumerate(rings):
            kind, rr, col = item[0], item[1] * size, item[2]
            off = .012 + .006 * k
            o = tuple(origin[i] + nrm[i] * off for i in range(3))

            def P(u, v):
                return tuple(o[i] + ax[i] * u + ay[i] * v for i in range(3))

            if kind == "disc":
                pts = [(rr * math.cos(TAU * j / 20), rr * math.sin(TAU * j / 20))
                       for j in range(20)]
                cen = (0, 0)
            elif kind in ("star", "star6"):
                n = 5 if kind == "star" else 6
                inner = .382 if kind == "star" else .577
                pts = []
                for j in range(n * 2):
                    r = rr if j % 2 == 0 else rr * inner
                    a = math.pi / 2 + math.pi * j / n
                    pts.append((r * math.cos(a), r * math.sin(a)))
                cen = (0, 0)
            elif kind == "bar":              # горизонтальные полосы ВВС США и др.
                pts = [(-rr, -rr * item[3]), (rr, -rr * item[3]), (rr, rr * item[3]),
                       (-rr, rr * item[3])]
                cen = (0, 0)
            elif kind == "cross":
                t = rr * item[3]
                pts = [(-t, -rr), (t, -rr), (t, -t), (rr, -t), (rr, t), (t, t), (t, rr),
                       (-t, rr), (-t, t), (-rr, t), (-rr, -t), (-t, -t)]
                cen = (0, 0)
            elif kind == "leaf":             # кленовый лист
                half = ((0, 1), (.18, .62), (.42, .74), (.36, .30), (.62, .52), (.70, .34),
                        (.98, .36), (.86, .12), (.95, .02), (.46, -.36), (.50, -.52),
                        (.06, -.46), (.06, -.95))
                pts = [(x * rr, y * rr) for x, y in half]
                pts += [(-x * rr, y * rr) for x, y in reversed(half[1:])]
                cen = (0, 0)
            elif kind == "moon":
                pts = []
                for j in range(13):
                    a = math.radians(50 + j * (260 / 12))
                    pts.append((rr * math.cos(a), rr * math.sin(a)))
                for j in range(13):
                    a = math.radians(310 - j * (260 / 12))
                    pts.append((rr * (.22 + .80 * math.cos(a)) * .98,
                                rr * .80 * math.sin(a)))
                cen = (-rr * .78, 0)
            else:
                continue
            m.fan(P(*cen), [P(*p) for p in pts], nrm, [c / 255 for c in col], FLAT)

    # ---------------- шасси ----------------

    def gear(self):
        g, L = self.g, self.L
        m = self.m
        fh = g["fhh"] * L
        ground = -(fh + L * (.065 if not g["prop"] else .075))
        nx, mx = g["gearx"]
        legs = [(self.X(mx if not g["prop"] else nx), s * max(.9, self.hb * .22)) for s in (1, -1)]
        legs.append((self.X(nx if not g["prop"] else mx), 0.0))
        for k, (x, z) in enumerate(legs):
            main = k < 2
            r = L * (.020 if main else .014)
            if g["prop"] and not main:
                top, wheel = -.1, ground * .45
            else:
                top, wheel = -fh * .5, ground + r
            for dz in (0,):
                a = (x + .1, top, z * (.8 if main else 1))
                b = (x, wheel, z)
                n = 6
                ra = .07
                rows = [[(p[0] + ra * math.cos(TAU * j / n), p[1], p[2] + ra * math.sin(TAU * j / n))
                         for j in range(n)] for p in (a, b)]
                m.grid(rows, (.75, .77, .79), FLAT, wrap=True)
            w = r * .42
            ring = lambda rad, zz: [(x + rad * math.cos(TAU * j / 18),
                                     wheel + rad * math.sin(TAU * j / 18), zz)
                                    for j in range(18)]
            m.grid([ring(r, z - w), ring(r, z + w)], (.05, .05, .055), DARK, wrap=True,
                   flip=True)
            for s in (1, -1):
                m.fan((x, wheel, z + s * w), ring(r, z + s * w), (0, 0, s), (.05, .05, .055), DARK)
                m.fan((x, wheel, z + s * (w + .01)), ring(r * .5, z + s * (w + .01)), (0, 0, s),
                      (.62, .64, .66), FLAT)
        m.anchors["ground"] = (0, ground, 0)

    # ---------------- сборка ----------------

    def build(self, gear=False, stores=True):
        g, L, c, m = self.g, self.L, self.c, self.m
        fw, fh = g["fw"] * L, g["fhh"] * L
        if g.get("plan"):
            self.flying_wing()
        else:
            self.fuselage()
            self.intakes()
            # крыло
            y = g["wy"] * fh
            rz = fw * .45 + g["lez"] * L
            kink = g["kink"]
            tip = None
            for s in (-1, 1):
                tip = self.wing(s, rz, self.X(g["wx"]), y, self.hb, g["cr"] * L, g["ct"] * L,
                                g["sw"], g["dih"], g["tc"], kink, tag=2.0)
            m.anchors["wingtip"] = tip
            if g["lerx"]:
                ln, wd = g["lerx"][0] * L, g["lerx"][1] * L
                x = self.X(g["wx"])
                sl = math.tan(math.radians(g["sw"]))
                for s in (-1, 1):
                    zz = fw * .7 + wd
                    nv = (0.0, 1.0, 0.0)
                    st = [((x + ln, y, s * fw * .55), ln + g["cr"] * L * .9, nv),
                          ((x + ln * .55, y, s * (fw * .62 + wd * .30)),
                           ln * .55 + g["cr"] * L * .85, nv),
                          ((x - sl * (zz - rz) + .05, y, s * zz), g["cr"] * L * .75, nv)]
                    self.surface(st, .018)
                    # surface() не трогает self.stations
            # хвост
            vy = g["vy"] * fh
            fx = self.X(g["fx"])
            vh, vc, vt = g["vh"] * L, g["vc"] * L, g["vt"] * L
            sl = math.tan(math.radians(g["vs"]))
            fins = ((0.0, 0),) if g["fins"] == 1 else ((g["vz"] * L, 1), (-g["vz"] * L, -1))
            if g["fins"] == 0:
                fins = ()
            for z, s in fins:
                ct = math.radians(g["cant"]) * s
                dy, dz = math.cos(ct), math.sin(ct)
                nv = (0.0, -dz, dy)
                w, ht_, _, yc = self.body_half(min(.9, g["fx"] + .1))
                y0 = yc + (ht_ * .55 if g["fins"] == 1 else min(vy, ht_ * .7))
                st = [((fx, y0, z), vc, nv),
                      ((fx - sl * vh, y0 + dy * vh, z + dz * vh), vt, nv)]
                self.surface(st, .05, tag=4.0)
                m.anchors["fintip"] = (fx - sl * vh - vt * .5, y0 + dy * vh, z + dz * vh)
                # знак на обеих сторонах киля
                k = .46
                cx = fx - sl * vh * k - (vc + (vt - vc) * k) * .52
                size = min(vh * .20, (vc + (vt - vc) * k) * .26)
                if any(r[0] == "bar" and r[1] > 1.2 for r in (c.get("roundel") or ())):
                    size *= .72
                for side in (1, -1):
                    h = .05 * (vc + (vt - vc) * k) * .5
                    nn = (0, nv[1] * side, nv[2] * side)
                    o = (cx, y0 + dy * vh * k + nn[1] * h, z + dz * vh * k + nn[2] * h)
                    self.insignia(o, (1, 0, 0), (0, dy, dz), nn, size)
                if g["ventral"] > 0:
                    v = g["ventral"] * L
                    for q in ((1, -1) if g["fins"] == 1 and g["ventral"] < .065 else (1,)):
                        zz = z + (q * fw * .5 if g["fins"] == 1 and g["ventral"] < .065 else 0)
                        yb = yc - self.body_half(.85)[2] * .6
                        st = [((fx - vc * .25, yb, zz), vc * .6, (0, 0, 1)),
                              ((fx - vc * .25 - v * .9, yb - v, zz), vc * .30, (0, 0, 1))]
                        self.surface(st, .05)
            if g["stab"]:
                hy = g["hy"]
                if hy == "T":
                    y0 = m.anchors["fintip"][1] - vh * .03
                    hx = fx - sl * vh * .98
                    rz2 = .05
                elif isinstance(hy, tuple):
                    y0 = self.body_half(.9)[3] + vh * hy[0]
                    hx = self.X(g["hx"])
                    rz2 = .05
                else:
                    y0 = self.body_half(.92)[3] + hy * fh
                    hx = self.X(g["hx"])
                    rz2 = max(.1, self.body_half(.92)[0] * .6)
                    if g["fins"] == 2:
                        rz2 = max(rz2, g["vz"] * L * .8)
                keep = self.stations
                for s in (-1, 1):
                    self.wing(s, rz2, hx, y0, self.hb * g["hb"], g["hc"] * L, g["ht"] * L,
                              g["hsw"], g["hdih"], .05, tag=4.0)
                self.stations = keep
            if g["can"]:
                kx, kb, kc, kt, ksw, ky, kd = g["can"]
                keep = self.stations
                for s in (-1, 1):
                    self.wing(s, fw * .6, self.X(kx), ky * fh, self.hb * kb + fw * .2,
                              kc * L, kt * L, ksw, kd, .045, tag=4.0)
                self.stations = keep
            # знаки на крыле
            z = self.hb * .66
            le, chord = self.wing_at(z)
            size = min(chord * .24, self.hb * .13)
            h = g["tc"] * chord * .5
            d = math.radians(g["dih"])
            for s in (1, -1):
                o = (le[0] - chord * .47, le[1] + h * 1.02, s * z)
                self.insignia(o, (0, 0, -1), (1, 0, 0),
                              (0, math.cos(d), -s * math.sin(d)), size)
            if g.get("sting"):
                m.tube(self.X(.84), self.X(1.0 + g["sting"] * .7), fh * .50, fh * .14, 0, 0,
                       c["top"], PAINT, seg=14, steps=3, cap1=((.2, .2, .2), DARK))
            if g.get("dome"):
                dx, dy, dr = g["dome"]
                rows = [[(self.X(dx) + dr * math.cos(TAU * j / 28) * k, dy + yy, dr * math.sin(TAU * j / 28) * k)
                         for j in range(28)] for k, yy in
                        ((.01, .55), (.55, .5), (.92, .25), (1.0, 0), (.92, -.25), (.01, -.4))]
                m.grid(rows, c["belly"], PAINT, wrap=True)
                for s in (1, -1):
                    self.surface([((self.X(dx) + 1.2, fh * .8, s * .9), 2.2, (0, 0, 1)),
                                  ((self.X(dx) + .8, dy - .3, s * .5), 1.5, (0, 0, 1))], .15)
                m.anchors["dome"] = (self.X(dx), dy, dr, .6)
        self.engines()
        self.canopy()
        if stores and not g.get("plan"):
            self.stores()
        if gear:
            self.gear()
        m.anchors.setdefault("wingtip", (0, 0, self.hb))
        m.anchors.setdefault("fintip", (self.X(1), fh, 0))
        if m.anchors["exhausts"]:
            e = m.anchors["exhausts"]
            m.anchors["nozzle"] = (e[0][0], e[0][1], 0.0)
        else:
            m.anchors["nozzle"] = (self.X(1.0), 0, 0)
        return m

    def flying_wing(self):
        """Летающее крыло: план (z, x_передней, x_задней, толщина)."""
        g, L = self.g, self.L
        plan = g["plan"]
        nv = (0.0, 1.0, 0.0)
        self.keys = [(0.0, g["fw"] * L, .001, .001, 0, 2.0),
                     (.25, g["fw"] * L, g["fhh"] * L, g["fhh"] * L * .5, 0, 2.0),
                     (.6, g["fw"] * L, g["fhh"] * L * .9, g["fhh"] * L * .5, 0, 2.0),
                     (1.0, g["fw"] * L * .8, .05, .05, 0, 2.0)]
        for s in (1, -1):
            st = []
            for z, xl, xt, th in plan:
                st.append(((L * (.5 - xl), 0, s * max(.01, z * self.hb)), (xt - xl) * L, nv))
            self.stations = st
            # толщина меняется вдоль размаха — строим посекционно
            for a, b, pa in zip(st, st[1:], plan):
                self.surface([a, b], pa[3], tag=2.0)
        # центральный горб
        rows = []
        for i in range(25):
            t = i / 24 * .93 + .02
            w, ht_, hb_, yc, sq = _interp(self.keys, t)
            rows.append(_section(self.X(t), w * (.35 + .65 * min(1, t * 2.2)), max(.01, ht_),
                                 max(.01, hb_), 0, 2.1, self.seg))
        self.m.grid(rows, self.c["top"], PAINT, wrap=True, flip=True, flat=g["flat"],
                    uv=lambda i, j: (10 + L + self.X(i / 24), j / self.seg))
        for s in (1, -1):
            for z in g.get("humps", ()):
                rr = []
                for i in range(13):
                    t = .24 + .5 * i / 12
                    k = math.sin(math.pi * i / 12) ** .6 if 0 < i < 12 else .0
                    rr.append(_section(self.X(t), .9 * (.5 + .5 * k), .15 + 1.0 * k, .2, .2, 2.4,
                                       14, s * z))
                self.m.grid(rr, self.c["top"], PAINT, wrap=True, flip=True)
                self.m.tube(self.X(.245), self.X(.26), .55, .5, .75, s * z, (.02, .02, .03),
                            DARK, seg=12, cap0=((.02, .02, .03), DARK))
                self.m.anchors["exhausts"].append((self.X(.78), .4, s * z))
        self.m.anchors["nose"] = (L * .5, 0, 0)
        tip = st[-1][0]
        self.m.anchors["wingtip"] = (tip[0], tip[1], self.hb)
        self.m.anchors["fintip"] = (self.X(.5), g["fhh"] * L, 0)


def make_geom(preset, **over):
    """Полная геометрия: базовый тип + параметры конкретной машины."""
    g = dict(PRESETS[preset])
    g.update(over)
    return g


def missile_mesh(kind):
    """Модель ракеты игрока крупным планом (длина 1.0)."""
    b = Mesh()
    white, steel = (.86, .87, .88), (.55, .57, .60)
    shapes = {
        "homing": dict(r=.050, nose=.14, body=(.88, .89, .90), band=(1.0, .72, .18),
                       fins=((.30, .09, .055), (.84, .15, .085)), seeker=(.10, .12, .16)),
        "sprint": dict(r=.038, nose=.30, body=(.20, .34, .46), band=(.25, .85, 1.0),
                       fins=((.80, .19, .060),), seeker=(.85, .95, 1.0), boost=.055),
        "heavy": dict(r=.088, nose=.16, body=(.36, .38, .33), band=(1.0, .30, .16),
                      fins=((.36, .22, .10), (.82, .18, .14)), seeker=(.70, .16, .10)),
        "mirv": dict(r=.070, nose=.22, body=(.80, .84, .80), band=(.55, .30, .95),
                     fins=((.80, .18, .09),), seeker=(.42, .22, .75), petals=True),
        "mini": dict(r=.075, nose=.30, body=(.75, .60, .95), band=(.95, .85, 1.0),
                     fins=((.74, .24, .10),), seeker=(.45, .25, .80)),
        "atgm": dict(r=.060, nose=.20, body=(.42, .46, .38), band=(1.0, .55, .25),
                     fins=((.45, .10, .08), (.80, .16, .11)), seeker=(.15, .15, .17)),
        "nurs": dict(r=.050, nose=.22, body=(.50, .52, .48), band=(1.0, .85, .40),
                     fins=((.86, .13, .07),), seeker=(.75, .62, .25)),
        "cluster": dict(r=.074, nose=.20, body=(.50, .60, .54), band=(.45, 1.0, .65),
                        fins=((.80, .17, .09),), seeker=(.20, .40, .28)),
        "hellfire": dict(r=.060, nose=.14, body=(.30, .32, .28), band=(1.0, .70, .35),
                         fins=((.34, .07, .06), (.78, .19, .10)), seeker=(.55, .70, .85)),
        "swarm": dict(r=.065, nose=.25, body=(.80, .86, .90), band=(.45, .90, 1.0),
                      fins=((.78, .18, .08),), seeker=(.12, .30, .40)),
        "cruise": dict(r=.058, nose=.12, body=(.72, .74, .76), band=(1.0, .55, .25),
                       fins=((.84, .12, .09),), seeker=(.30, .32, .35), wings=True),
        "torpedo": dict(r=.062, nose=.10, body=(.30, .36, .40), band=(.35, .85, 1.0),
                        fins=((.86, .11, .07),), seeker=(.20, .50, .62)),
        "enemy": dict(r=.060, nose=.20, body=(.84, .84, .82), band=(.85, .12, .10),
                      fins=((.34, .12, .08), (.82, .17, .12)), seeker=(.75, .10, .08)),
    }
    s = shapes.get(kind, shapes["homing"])
    r = s["r"]
    prof = []
    nl = s["nose"]
    for i in range(9):
        u = i / 8
        prof.append((u * nl, r * math.sin(u * math.pi / 2) ** .8 if u else .001))
    n = 20

    def ring(t, k):
        return [(.5 - t, k * math.sin(TAU * j / n), k * math.cos(TAU * j / n)) for j in range(n)]

    b.grid([ring(t, k) for t, k in prof], s["seeker"], GLASS if kind == "hellfire" else FLAT,
           wrap=True, flip=True)
    b.grid([ring(nl, r), ring(nl + .05, r)], s["band"], FLAT, wrap=True, flip=True)
    b.grid([ring(nl + .05, r), ring(.60, r)], s["body"], FLAT, wrap=True, flip=True)
    b.grid([ring(.60, r * 1.01), ring(.64, r * 1.01)], s["band"], FLAT, wrap=True, flip=True)
    b.grid([ring(.64, r), ring(.96, r)], s["body"], FLAT, wrap=True, flip=True)
    b.grid([ring(.96, r * .95), ring(1.0, r * .70)], steel, METAL, wrap=True, flip=True)
    b.fan((-.5, 0, 0), ring(1.0, r * .68), (-1, 0, 0), (1.0, .55, .2), GLOW)
    if s.get("boost"):
        br = s["boost"]
        b.grid([ring(.58, r), ring(.64, br), ring(.97, br), ring(1.0, br * .8)], (.75, .77, .80),
               METAL, wrap=True, flip=True)
    if s.get("petals"):
        for k in range(4):
            a = TAU * k / 4
            ca, sa = math.cos(a), math.sin(a)
            p = [(.28, sa * r * 1.02, ca * r * 1.02), (-.10, sa * r * 1.02, ca * r * 1.02),
                 (-.10, sa * r * 1.25, ca * r * 1.25), (.20, sa * r * 1.25, ca * r * 1.25)]
            nn = (0, ca, -sa)
            b.tri((p[0], p[1], p[2]), (nn,) * 3, s["band"], FLAT, ((-9, -9),) * 3)
            b.tri((p[0], p[2], p[3]), (nn,) * 3, s["band"], FLAT, ((-9, -9),) * 3)
    if s.get("wings"):
        for sgn in (1, -1):
            p = [(.06, 0, sgn * r * .8), (-.10, 0, sgn * r * .8), (-.14, 0, sgn * .30),
                 (-.06, 0, sgn * .30)]
            b.tri((p[0], p[1], p[2]), ((0, 1, 0),) * 3, s["body"], FLAT, ((-9, -9),) * 3)
            b.tri((p[0], p[2], p[3]), ((0, 1, 0),) * 3, s["body"], FLAT, ((-9, -9),) * 3)
    for fx, fl, fh in s["fins"]:
        for k in range(4):
            a = TAU * k / 4 + math.pi / 4
            ca, sa = math.cos(a), math.sin(a)
            p = [(.5 - fx, sa * r, ca * r), (.5 - fx - fl, sa * r, ca * r),
                 (.5 - fx - fl, sa * (r + fh), ca * (r + fh)),
                 (.5 - fx - fl * .55, sa * (r + fh), ca * (r + fh))]
            nn = (0, ca, -sa)
            b.tri((p[0], p[1], p[2]), (nn,) * 3, s["band"] if kind != "homing" else white,
                  FLAT, ((-9, -9),) * 3)
            b.tri((p[0], p[2], p[3]), (nn,) * 3, s["band"] if kind != "homing" else white,
                  FLAT, ((-9, -9),) * 3)
    b.anchors.update(nozzle=(-.5, 0, 0), nose=(.5, 0, 0))
    return b


# ====================================================================
#  РЕНДЕР
# ====================================================================

_VS = """
#version 330
uniform mat3 u_rot;
uniform vec2 u_scale;
uniform vec2 u_shift;
uniform float u_persp;
uniform float u_zs;
in vec3 in_pos; in vec3 in_norm; in vec3 in_col; in float in_mat; in vec2 in_uv;
out vec3 v_obj; out vec3 v_on; out vec3 v_norm; out vec3 v_col; out vec2 v_uv; out vec3 v_w;
flat out int v_mat;
void main() {
    vec3 p = u_rot * in_pos;
    float w = 1.0 - p.z * u_persp;
    gl_Position = vec4((p.xy * u_scale + u_shift * w), -p.z * u_zs * w, w);
    v_obj = in_pos; v_on = in_norm; v_norm = u_rot * in_norm; v_col = in_col;
    v_uv = in_uv; v_mat = int(in_mat + 0.5); v_w = p;
}
"""

_FS = """
#version 330
in vec3 v_obj; in vec3 v_on; in vec3 v_norm; in vec3 v_col; in vec2 v_uv; in vec3 v_w;
flat in int v_mat;
uniform vec3 u_sun; uniform vec3 u_sun_col; uniform vec3 u_sky; uniform vec3 u_gnd;
uniform vec3 u_top; uniform vec3 u_cam2; uniform vec3 u_cam3; uniform vec3 u_belly;
uniform int u_pattern; uniform float u_len; uniform float u_detail; uniform float u_burn;
uniform float u_gloss;
out vec4 f_color;

float h3(vec3 p){ p = fract(p * vec3(.1031,.1030,.0973)); p += dot(p, p.yxz + 33.33);
    return fract((p.x + p.y) * p.z); }
float n3(vec3 x){ vec3 i = floor(x), f = fract(x); f = f*f*(3.0-2.0*f);
    return mix(mix(mix(h3(i),h3(i+vec3(1,0,0)),f.x), mix(h3(i+vec3(0,1,0)),h3(i+vec3(1,1,0)),f.x),f.y),
               mix(mix(h3(i+vec3(0,0,1)),h3(i+vec3(1,0,1)),f.x), mix(h3(i+vec3(0,1,1)),h3(i+vec3(1,1,1)),f.x),f.y),f.z); }
float line1(float d, float w){ float a = fwidth(d) * .9; return 1.0 - smoothstep(w, w + a, abs(d)); }
vec3 env(vec3 r){
    float u = r.y;
    vec3 c = mix(u_gnd, u_sky, smoothstep(-.25, .25, u));
    c = mix(c, u_sky * .55, smoothstep(.3, 1.0, u));
    c += vec3(1.0, .96, .88) * exp(-u * u * 26.0) * .30;
    return c;
}
void main() {
    vec3 N = normalize(v_norm);
    vec3 V = vec3(0.0, 0.0, 1.0);
    if (dot(N, V) < 0.0 && v_mat != 1) N = -N;
    vec3 base = v_col; float rough = .48, metal = 0.0, alpha = 1.0, ao = 1.0; vec3 emit = vec3(0);
    float S = 20.0 / u_len;
    vec3 P = v_obj * S;
    if (v_mat == 0) {
        // --- окраска: камуфляж верха и светлый низ ---
        vec3 q = P * vec3(.30, .16, .34);
        float a = n3(q + 3.7) * .68 + n3(q * 2.3 + 9.1) * .32;
        float b = n3(q * .92 + 41.3) * .7 + n3(q * 2.7 + 17.0) * .3;
        base = u_top;
        if (u_pattern == 1) {
            float e = .012;
            base = mix(base, u_cam2, smoothstep(.50 - e, .50 + e, a));
            base = mix(base, u_cam3, smoothstep(.56 - e, .56 + e, b));
        } else if (u_pattern == 2) {
            float s1 = fract(dot(P, vec3(.23, .11, .37)) + floor(dot(P, vec3(.31,-.2,-.23))) * .37);
            base = s1 < .34 ? u_top : (s1 < .67 ? u_cam2 : u_cam3);
        } else if (u_pattern == 3) {
            vec3 d = floor(P * 2.6) / 2.6;
            float k = n3(d * .34 + 5.0) * .65 + h3(floor(P * 2.6)) * .35;
            base = k < .40 ? u_top : (k < .58 ? u_cam2 : u_cam3);
        } else {
            base = mix(u_top, u_cam2, smoothstep(.45, .60, a) * .8);
        }
        float up = v_on.y;
        float side = smoothstep(.10, -.16, up + v_obj.y * S * .10);
        base = mix(base, u_belly, side);
        // --- износ и подтёки ---
        float grime = n3(P * vec3(.7, 2.2, 2.2)) * .6 + n3(P * vec3(2.4, 7.0, 7.0)) * .4;
        base *= .90 + .18 * grime;
        // --- расшивка панелей ---
        float ln = 0.0, riv = 0.0;
        if (v_uv.x > 5.0) {
            float x = (v_uv.x - 10.0) * S;
            float band = floor(v_uv.y * 6.0);
            float cell = 2.3;
            float xs = x / cell + h3(vec3(band, 3.0, 7.0)) * .8;
            ln = line1(fract(xs) - .5, .0022) * .75;
            ln = max(ln, line1(fract(v_uv.y * 6.0 + .5) - .5, .0045) * step(.35, h3(vec3(floor(xs), band, 1.0))) * .55);
            base *= .965 + .07 * h3(vec3(floor(xs + .5), band, 5.0));
            riv = step(.95, sin(x * 42.0)) * line1(fract(v_uv.y * 6.0 + .5) - .5, .03);
        } else if (v_uv.x > -1.0) {
            float u = v_uv.x, v = fract(v_uv.y);
            ln = max(line1(u - .12, .0012) * .7, line1(u - .76, .0018));
            ln = max(ln, line1(u - .46, .001) * .45);
            ln = max(ln, line1(fract(v * 3.0) - .5, .003) * .45 * step(.12, u));
            if (v_uv.y > 1.5 && v_uv.y < 3.5)
                ln = max(ln, line1(v - .52, .004) * step(.74, u));
        }
        base *= 1.0 - u_detail * (.48 * ln + .12 * riv);
        rough = mix(.52, .30, u_gloss) + .12 * grime;
        // закопчённый хвост у сопла
        float back = smoothstep(-.36, -.50, v_obj.x / u_len);
        base = mix(base, base * .62 + vec3(.01,.008,.006), back * .6);
    } else if (v_mat == 7) {
        rough = .42; base *= .95 + .1 * n3(P * 3.0);
    } else if (v_mat == 1) {
        rough = .06; alpha = .62;
        float fr = max(line1(fract(v_uv.x + .02) - .22, .010), line1(fract(v_uv.x) - .985, .02));
        fr = max(fr, max(line1(v_uv.y - .0, .05), line1(v_uv.y - 1.0, .05)));
        base = mix(base, vec3(.10,.11,.12), fr); alpha = mix(alpha, 1.0, fr); rough = mix(rough, .5, fr);
    } else if (v_mat == 2) { metal = .85; rough = .34; base *= .8 + .4 * n3(P * vec3(1.0, 9.0, 9.0));
    } else if (v_mat == 3) { rough = .75;
    } else if (v_mat == 4) { emit = base * (1.2 + 1.8 * u_burn);
    } else if (v_mat == 6) { f_color = vec4(vec3(.62,.63,.66) * .16, .16); return; }

    vec3 albedo = pow(base, vec3(2.2));
    albedo /= 1.0 + .55 * albedo;   // белые машины не должны выгорать
    float ndl = max(dot(N, u_sun), 0.0);
    vec3 H = normalize(u_sun + V);
    float ndh = max(dot(N, H), 0.0), ndv = max(dot(N, V), .04);
    float a2 = rough * rough; a2 *= a2;
    float d = ndh * ndh * (a2 - 1.0) + 1.0;
    float D = a2 / (3.14159 * d * d + 1e-5);
    float k = rough * .5;
    float G = 1.0 / ((ndl * (1.0 - k) + k) * (ndv * (1.0 - k) + k) * 4.0);
    vec3 F0 = mix(vec3(.04), albedo, metal);
    vec3 F = F0 + (1.0 - F0) * pow(1.0 - max(dot(H, V), 0.0), 5.0);
    vec3 Fe = F0 + (max(vec3(1.0 - rough), F0) - F0) * pow(1.0 - ndv, 5.0);
    vec3 R = reflect(-V, N);
    ao = .62 + .38 * smoothstep(-.8, .5, N.y);
    vec3 amb = mix(u_gnd, u_sky, N.y * .5 + .5);
    vec3 col = albedo * (1.0 - metal) * (amb * ao + u_sun_col * ndl);
    col += u_sun_col * ndl * min(D * G, 9.0) * F;
    col += env(R) * Fe * ao * (v_mat == 1 ? 1.5 : 1.0);
    // контровой свет отделяет машину от фона
    col += u_sky * pow(1.0 - ndv, 3.5) * .30 * smoothstep(-.3, .6, N.y);
    col += emit;
    col = (col * (2.51 * col + .03)) / (col * (2.43 * col + .59) + .14);
    col = pow(clamp(col, 0.0, 1.0), vec3(1.0 / 2.2));
    if (v_mat == 1) alpha = clamp(alpha + dot(Fe, vec3(.5)) + D * G * ndl * .02, 0.0, 1.0);
    f_color = vec4(col * alpha, alpha);
}
"""

LIGHT_DAY = dict(sun=(.34, .64, .70), sun_col=(1.55, 1.46, 1.32), sky=(.50, .60, .74),
                 gnd=(.30, .31, .33))
LIGHT_HANGAR = dict(sun=(.28, .66, .72), sun_col=(1.5, 1.44, 1.35), sky=(.44, .53, .68),
                    gnd=(.20, .22, .26))


def _rot(yaw, pitch, roll, tilt):
    """Матрица модель -> камера (строки): крен, тангаж, рысканье, наклон камеры."""
    def mul(a, b):
        return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)]
                for i in range(3)]
    y, p, r, t = (math.radians(v) for v in (yaw, pitch, roll, tilt))
    rx = [[1, 0, 0], [0, math.cos(r), -math.sin(r)], [0, math.sin(r), math.cos(r)]]
    rz = [[math.cos(p), -math.sin(p), 0], [math.sin(p), math.cos(p), 0], [0, 0, 1]]
    ry = [[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]]
    tx = [[1, 0, 0], [0, math.cos(t), -math.sin(t)], [0, math.sin(t), math.cos(t)]]
    # тангаж применяется в плоскости экрана, чтобы нос точно смотрел по курсу
    return mul(rz, mul(tx, mul(ry, rx)))


class _GLModels:
    """Живёт в GL-потоке."""

    SAMPLES = 4

    def __init__(self):
        self.ctx = gl_core.context()
        self.mgl = gl_core.moderngl
        self.prog = self.ctx.program(vertex_shader=_VS, fragment_shader=_FS)
        self.buffers = {}
        self.fbos = {}
        self.samples = min(self.SAMPLES, int(self.ctx.max_samples or 0))

    def _mesh(self, key, mesh):
        item = self.buffers.get(key)
        if item is None:
            if len(self.buffers) > 48:          # держим в памяти последние модели
                old = next(iter(self.buffers))
                for o in self.buffers.pop(old):
                    if o is not None:
                        o[1].release()
                        o[0].release()
            item = []
            for data in (mesh.solid, mesh.glass):
                if not len(data):
                    item.append(None)
                    continue
                vbo = self.ctx.buffer(data.tobytes())
                vao = self.ctx.vertex_array(
                    self.prog, [(vbo, "3f 3f 3f 1f 2f", "in_pos", "in_norm", "in_col",
                                 "in_mat", "in_uv")], skip_errors=True)
                item.append((vbo, vao))
            item = tuple(item)
            self.buffers[key] = item
        return item

    def _fbo(self, w, h):
        key = (w, h)
        item = self.fbos.get(key)
        if item is None:
            if len(self.fbos) > 6:
                old = next(iter(self.fbos))
                for o in self.fbos.pop(old):
                    o.release()
            c = self.ctx
            col = c.renderbuffer((w, h), 4, samples=self.samples)
            dep = c.depth_renderbuffer((w, h), samples=self.samples)
            ms = c.framebuffer([col], dep)
            tex = c.texture((w, h), 4)
            out = c.framebuffer([tex])
            item = (ms, out, col, dep, tex)
            self.fbos[key] = item
        return item

    def render(self, key, mesh, size, rot, scale, shift, persp, look, light, burn,
               live=False):
        w, h = size
        c, mgl, p = self.ctx, self.mgl, self.prog
        solid, glass = self._mesh(key, mesh)
        ms, out = self._fbo(w, h)[:2]
        ms.use()
        c.viewport = (0, 0, w, h)
        c.depth_mask = True
        c.enable_only(mgl.DEPTH_TEST)
        c.depth_func = "<"
        ms.clear(0, 0, 0, 0, depth=1.0)

        def s(name, value):
            if name in p:
                p[name].value = value

        s("u_rot", tuple(rot[i][j] for j in range(3) for i in range(3)))
        s("u_scale", (scale * 2.0 / w, scale * 2.0 / h))
        s("u_shift", (shift[0] * 2.0 / w, -shift[1] * 2.0 / h))
        s("u_persp", persp)
        s("u_zs", 1.0 / 90.0)
        sun = _norm(light["sun"])
        s("u_sun", sun)
        for n in ("sun_col", "sky", "gnd"):
            s("u_" + n, light[n])
        for n in ("top", "cam2", "cam3", "belly"):
            s("u_" + n, look[n])
        s("u_pattern", look["pattern"])
        s("u_gloss", look.get("gloss", .3))
        s("u_len", look["len"])
        s("u_detail", 1.0 if scale * look["len"] > 220 else .35)
        s("u_burn", burn)
        if solid:
            solid[1].render(mgl.TRIANGLES)
        if glass:
            c.enable(mgl.BLEND)
            c.blend_func = (mgl.ONE, mgl.ONE_MINUS_SRC_ALPHA)
            c.depth_mask = False
            glass[1].render(mgl.TRIANGLES)
            c.depth_mask = True
            c.disable(mgl.BLEND)
        c.copy_framebuffer(out, ms)
        c.disable(mgl.DEPTH_TEST)
        if not live:
            return out.read(components=4, alignment=1)
        # Живой просмотр: берём предыдущий кадр, не дожидаясь текущего.
        n = w * h * 4
        if self._live is None or self._live[0] != n:
            for b in (self._live or (0, ()))[1]:
                b.release()
            self._live = [n, [c.buffer(reserve=n, dynamic=True) for _ in range(2)],
                          [None, None], 0]
        _, bufs, keys, i = self._live
        out.read_into(bufs[i], components=4, alignment=1)
        gl_core.flush()
        keys[i] = (key, w, h)
        self._live[3] = 1 - i
        return bufs[1 - i if keys[1 - i] == keys[i] else i].read(n)

    _live = None


_gl = None


def _gl_models():
    global _gl
    if _gl is None:
        _gl = gl_core.run(_GLModels)
    return _gl


def _soft_color(v, look, light, sun):
    """Освещение одного треугольника для программного рендера."""
    nx, ny, nz, mat = v[3], v[4], v[5], int(v[9] + .5)
    return nx, ny, nz, mat


def _render_soft(mesh, size, rot, scale, shift, look, light):
    """Программный запасной рендер: сортировка по глубине + плоское освещение."""
    ss = 2
    w, h = size[0] * ss, size[1] * ss
    surf = pygame.Surface((w, h), pygame.SRCALPHA)
    sun = _norm(light["sun"])
    k = scale * ss
    cx, cy = w * .5 + shift[0] * ss, h * .5 + shift[1] * ss
    faces = []
    for data, alpha in ((mesh.solid, 255), (mesh.glass, 190)):
        for i in range(0, len(data), FLOATS * 3):
            pts, z = [], 0.0
            for q in range(3):
                x, y, zz = data[i + q * 12], data[i + q * 12 + 1], data[i + q * 12 + 2]
                pts.append((cx + k * (rot[0][0] * x + rot[0][1] * y + rot[0][2] * zz),
                            cy - k * (rot[1][0] * x + rot[1][1] * y + rot[1][2] * zz)))
                z += rot[2][0] * x + rot[2][1] * y + rot[2][2] * zz
            nx = data[i + 3] + data[i + 15] + data[i + 27]
            ny = data[i + 4] + data[i + 16] + data[i + 28]
            nz = data[i + 5] + data[i + 17] + data[i + 29]
            n = (rot[0][0] * nx + rot[0][1] * ny + rot[0][2] * nz,
                 rot[1][0] * nx + rot[1][1] * ny + rot[1][2] * nz,
                 rot[2][0] * nx + rot[2][1] * ny + rot[2][2] * nz)
            n = _norm(n)
            if n[2] < 0:
                n = (-n[0], -n[1], -n[2])
            mat = int(data[i + 9] + .5)
            base = (data[i + 6], data[i + 7], data[i + 8])
            if mat == PAINT:
                base = look["belly"] if ny < -.5 else look["top"]
                if look["pattern"] and ny >= -.5:
                    q = math.sin(data[i] * 1.1 + data[i + 2] * .9) + math.sin(data[i] * .6 - 2)
                    base = look["cam2"] if q > .5 else (look["cam3"] if q < -.8 else base)
            li = .46 + .18 * n[1] + .62 * max(0.0, n[0] * sun[0] + n[1] * sun[1] + n[2] * sun[2])
            if mat == GLOW:
                li = 1.3
            if mat == DISC:
                continue
            col = tuple(min(255, int(255 * c * li)) for c in base)
            faces.append((z, pts, (*col, alpha)))
    faces.sort(key=lambda f: f[0])
    for _, pts, col in faces:
        pygame.draw.polygon(surf, col, pts)
    return pygame.transform.smoothscale(surf, size)


class Model:
    """Готовая к показу модель: сетка + окраска."""

    def __init__(self, key, mesh, look):
        self.key = key
        self.mesh = mesh
        self.look = look
        xs, ys, zs = mesh.solid[0::12], mesh.solid[1::12], mesh.solid[2::12]
        self.bounds = (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs))

    def render(self, size, yaw=0.0, pitch=0.0, roll=0.0, tilt=0.0, scale=10.0,
               shift=(0, 0), persp=0.0, light=LIGHT_DAY, burn=.5, live=False):
        """Surface с прозрачным фоном; scale — пикселей на метр.

        live=True — для непрерывной анимации: кадр отстаёт на один, зато
        процессор не ждёт видеокарту.
        """
        size = (max(4, int(size[0])), max(4, int(size[1])))
        rot = _rot(yaw, pitch, roll, tilt)
        if gl_core.available():
            try:
                gl = _gl_models()
                data = gl_core.run(gl.render, self.key, self.mesh, size, rot, scale,
                                   shift, persp, self.look, light, burn, live)
                # строки OpenGL идут снизу вверх; альфа предумножена
                surf = pygame.image.frombytes(data, size, "RGBA", True)
                # порядок каналов как у экрана: иначе наложение в разы дольше
                return screen_format(surf)
            except Exception as exc:  # noqa: BLE001
                if not getattr(Model, "_warned", False):
                    Model._warned = True
                    print("[jet_models] GPU-рендер модели не удался:", exc)
        return _premul(_render_soft(self.mesh, size, rot, scale, shift, self.look, light))

    def project(self, point, yaw, pitch, roll, tilt, scale):
        """Точка модели -> смещение в пикселях от центра кадра."""
        r = _rot(yaw, pitch, roll, tilt)
        x, y, z = point[:3]
        return (scale * (r[0][0] * x + r[0][1] * y + r[0][2] * z),
                -scale * (r[1][0] * x + r[1][1] * y + r[1][2] * z))


def screen_format(surf):
    return surf.convert_alpha() if pygame.display.get_surface() else surf


def _premul(surf):
    try:
        return surf.premul_alpha()
    except AttributeError:
        return surf


def straight_alpha(surf):
    """Предумноженная альфа -> обычная (для set_alpha, rotozoom и масок).

    Деление на альфу делается через палитру из 255 уровней без numpy.
    """
    w, h = surf.get_size()
    data = bytearray(pygame.image.tobytes(surf, "RGBA"))
    alpha = data[3::4]
    for ch in range(3):
        plane = data[ch::4]
        data[ch::4] = bytes(
            c if a == 255 or a == 0 else min(255, c * 255 // a)
            for c, a in zip(plane, alpha))
    return screen_format(pygame.image.frombytes(bytes(data), (w, h), "RGBA"))


def build_model(key, geom, look, gear=False, stores=True):
    colors = {
        "top": look["top"], "belly": look["belly"], "radome": look["radome"],
        "metal": look.get("metal", (.55, .56, .58)), "glass": look["glass"],
        "roundel": look.get("roundel"), "spin": look.get("spin", look["radome"]),
    }
    mesh = _Builder(geom, colors).build(gear=gear, stores=stores)
    lk = dict(look)
    lk["len"] = float(geom["L"])
    return Model(key, mesh, lk)


def build_missile(kind):
    look = dict(top=(.8, .8, .8), cam2=(.8, .8, .8), cam3=(.8, .8, .8), belly=(.8, .8, .8),
                pattern=0, len=1.0, gloss=.5)
    return Model("missile:" + kind, missile_mesh(kind), look)
