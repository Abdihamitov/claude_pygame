# -*- coding: utf-8 -*-
"""
Вертолёты в профиль (строго сбоку), в том же стиле, что и самолёты из
side_view.py.  Рисуются процедурно, без внешних ассетов.

  build_side_heli(spec, width, gear=False) -> (surface, meta)

meta содержит (координаты относительно центра картинки, нос справа):
  "nozzle"       — точка выхлопа (для дымного следа),
  "wingtip"      — носовая точка (аэронавигационный огонь),
  "fintip"       — верх киля / хвостовой балки (проблесковый маяк),
  "ground"       — расстояние от центра картинки до земли (шасси),
  "rotors"       — [(dx, dy, radius, blades, phase, direction), ...]
                   несущие винты (у CH-47 и Ка-52 их по два),
  "tail_rotors"  — [(dx, dy, radius), ...] рулевые винты,
  "scale"        — масштаб (пикселей на единицу чертежа),
  "heli": True.

Винты рисуются отдельно функцией draw_heli_rotors(...) поверх корпуса,
поэтому в ангаре, в бою и у противников они красиво вращаются.
"""

import math

import pygame

FW = 1000.0
FH = 430.0
X0 = 20.0
X1 = X0 + FW
Y0 = 10.0

TAU = math.pi * 2.0


# ------------------------------------------------------------
#  цвета и вспомогательные штуки
# ------------------------------------------------------------

def _mix(c1, c2, t):
    return tuple(int(round(a + (b - a) * t)) for a, b in zip(c1[:3], c2[:3]))


def _light(c, t):
    return _mix(c, (255, 255, 255), t)


def _dark(c, t):
    return _mix(c, (0, 0, 0), t)


def _clip_to(layer, mask_src):
    mask = mask_src.copy()
    mask.fill((255, 255, 255, 0), special_flags=pygame.BLEND_RGBA_MAX)
    layer.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    return layer


def _star_points(cx, cy, r, inner=0.40, rot=-math.pi / 2):
    out = []
    for i in range(10):
        a = rot + i * math.pi / 5
        rr = r if i % 2 == 0 else r * inner
        out.append((cx + math.cos(a) * rr, cy + math.sin(a) * rr))
    return out


def _poly(surf, color, pts, outline=None, w=2):
    pts = [(float(x), float(y)) for x, y in pts]
    if len(pts) < 3:
        return
    pygame.draw.polygon(surf, color, pts)
    if outline is not None:
        pygame.draw.polygon(surf, outline, pts, w)


def _line(surf, color, a, b, w=2):
    pygame.draw.line(surf, color, (int(a[0]), int(a[1])),
                     (int(b[0]), int(b[1])), max(1, int(w)))


def _ellipse(surf, color, x, y, rx, ry, w=0):
    rect = pygame.Rect(int(x - rx), int(y - ry), int(rx * 2), int(ry * 2))
    if rect.w < 2 or rect.h < 2:
        return
    pygame.draw.ellipse(surf, color, rect, w)


def _rrect(surf, color, x, y, w, h, radius=6, outline=None, width=2):
    rect = pygame.Rect(int(x), int(y), int(w), int(h))
    pygame.draw.rect(surf, color, rect, border_radius=int(radius))
    if outline is not None:
        pygame.draw.rect(surf, outline, rect, int(width), border_radius=int(radius))


def _star(surf, cx, cy, r, color=(214, 40, 44)):
    _poly(surf, (250, 250, 250), _star_points(cx, cy, r * 1.24, 0.42))
    _poly(surf, color, _star_points(cx, cy, r, 0.40))
    _poly(surf, _dark(color, 0.35), _star_points(cx, cy, r, 0.40),
          outline=_dark(color, 0.35), w=1)


def _number(surf, text, cx, cy, size, color, outline=(240, 244, 250)):
    try:
        font = pygame.font.SysFont("dejavusans", int(size), bold=True)
        num = font.render(str(text), True, color)
        num = pygame.transform.flip(num, True, False)   # читаемо после отражения
        if outline is not None:
            edge = font.render(str(text), True, outline)
            edge = pygame.transform.flip(edge, True, False)
            r = edge.get_rect(center=(int(cx), int(cy)))
            for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
                surf.blit(edge, r.move(dx, dy))
        surf.blit(num, num.get_rect(center=(int(cx), int(cy))))
    except Exception:
        pass


def _camo(surf, body_pts, blobs, outline=None):
    """Камуфляжные пятна, обрезанные строго по силуэту фюзеляжа."""
    mask = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
    pygame.draw.polygon(mask, (255, 255, 255, 255), body_pts)
    layer = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
    for color, pts in blobs:
        pygame.draw.polygon(layer, color, pts)
    _clip_to(layer, mask)
    surf.blit(layer, (0, 0))


def _glass(surf, pts, glass, line_c, frames=(), highlight=True):
    layer = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
    pygame.draw.polygon(layer, glass + (238,), pts)
    ys = [p[1] for p in pts]
    top, bottom = min(ys), max(ys)
    grad = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
    for y in range(int(top), int(bottom) + 1):
        t = max(0.0, min(1.0, (y - top) / max(1.0, bottom - top)))
        pygame.draw.line(grad, (0, 16, 44, int(120 * t)), (0, y),
                         (surf.get_width(), y))
    layer.blit(_clip_to(grad, layer), (0, 0))
    surf.blit(layer, (0, 0))
    pygame.draw.polygon(surf, _dark(glass, 0.2), pts, 1)
    pygame.draw.polygon(surf, line_c, pts, 2)
    for seg in frames:
        _line(surf, line_c, seg[0], seg[1], 3)
    if highlight:
        xs = [p[0] for p in pts]
        top_pts = sorted(pts, key=lambda p: p[1])[:3]
        top_pts.sort()
        if len(top_pts) >= 2:
            _line(surf, _light(glass, 0.65),
                  (top_pts[0][0] + 6, top_pts[0][1] + 6),
                  (top_pts[-1][0] - 6, top_pts[-1][1] + 6), 2)


def _wheel(surf, body_pt, wx, wy, r, hub_color, strut=(70, 76, 82),
           tire=(26, 28, 30)):
    _line(surf, (18, 20, 22), body_pt, (wx, wy), 7)
    _line(surf, strut, body_pt, (wx, wy), 4)
    _line(surf, (150, 156, 162), body_pt, (wx, wy), 1)
    pygame.draw.circle(surf, tire, (int(wx), int(wy)), int(r))
    pygame.draw.circle(surf, hub_color, (int(wx), int(wy)), int(r * 0.55))
    pygame.draw.circle(surf, _dark(hub_color, 0.4), (int(wx), int(wy)),
                       int(r * 0.55), 2)
    pygame.draw.circle(surf, _light(hub_color, 0.35), (int(wx), int(wy)),
                       int(r * 0.2))
    pygame.draw.circle(surf, (64, 68, 72), (int(wx), int(wy)), int(r), 2)


def _pylon_pod(surf, x, y, length, thick, body, dark, accent=None, kind="pod"):
    """Подвесное вооружение: блок НУРС или ПТУР на пилоне."""
    _rrect(surf, dark, x, y, length, thick, radius=thick // 2,
           outline=_dark(dark, 0.3), width=2)
    _rrect(surf, body, x + 3, y + 2, length - 6, max(2, thick // 3),
           radius=max(1, thick // 5))
    if kind == "pod":
        for i in range(3):
            cx = x + length * (0.28 + i * 0.2)
            pygame.draw.circle(surf, (20, 22, 26), (int(cx), int(y + thick // 2)),
                               max(2, thick // 5))
            if accent is not None:
                pygame.draw.circle(surf, accent, (int(cx), int(y + thick // 2)),
                                   max(1, thick // 10))
    else:
        tip = accent or (230, 70, 60)
        pygame.draw.polygon(surf, tip, [(x, y + thick // 2), (x - thick * 0.55, y + thick * 0.25),
                                        (x - thick * 0.55, y + thick * 0.75)])


def _mast(surf, x, top_y, base_y, hub_r=14, dark=(40, 44, 50)):
    _rrect(surf, (52, 56, 62), x - 9, top_y, 18, base_y - top_y + 4, radius=4)
    _rrect(surf, (120, 126, 132), x - 5, top_y, 5, base_y - top_y, radius=2)
    pygame.draw.circle(surf, dark, (int(x), int(top_y)), int(hub_r))
    pygame.draw.circle(surf, (150, 156, 164), (int(x), int(top_y)),
                       int(hub_r * 0.45))


# ------------------------------------------------------------
#  ПРОФИЛИ ВЕРТОЛЁТОВ (нос слева, ось Y вниз)
# ------------------------------------------------------------

def _draw_mi8(surf, c, gear, plain):
    """Ми-8 / Ми-17: оливковый камуфляж, красная звезда, синий «59»."""
    body, wing, dark, accent, glass = c
    line = _dark(body, 0.45)
    # фюзеляж
    hull = [(270, 256), (276, 226), (300, 204), (350, 192), (420, 186),
            (520, 184), (590, 188), (640, 200), (690, 216), (750, 228),
            (860, 238), (930, 244), (940, 254), (934, 268), (860, 282),
            (760, 288), (700, 298), (620, 310), (420, 312), (340, 310),
            (296, 296), (274, 278)]
    _poly(surf, body, hull)
    # камуфляж
    _camo(surf, hull, [
        ((72, 88, 54), [(292, 270), (336, 222), (380, 204), (410, 224), (392, 258),
                        (340, 286), (300, 294)]),
        ((116, 106, 70), [(420, 188), (520, 186), (590, 192), (640, 206), (604, 232),
                          (520, 222), (452, 226)]),
        ((72, 88, 54), [(600, 262), (672, 240), (742, 262), (704, 292), (624, 300)]),
        ((116, 106, 70), [(700, 232), (790, 244), (862, 250), (844, 268), (760, 264)]),
        ((72, 88, 54), [(388, 300), (462, 268), (548, 284), (540, 308), (430, 310)]),
    ])
    # нижний обтекатель и брюхо
    _poly(surf, _dark(body, 0.22),
          [(430, 292), (620, 290), (700, 280), (740, 286), (660, 304), (520, 312),
           (430, 310)])
    _poly(surf, line, hull, outline=line, w=3)
    # двигатели наверху
    eng = [(424, 186), (438, 164), (478, 154), (534, 152), (574, 160),
           (602, 176), (606, 190), (540, 190), (470, 190)]
    _poly(surf, _light(body, 0.12), eng, outline=line, w=2)
    # воздухозаборник
    _poly(surf, (24, 28, 32), [(436, 170), (452, 164), (466, 172), (462, 186),
                               (440, 186)])
    _poly(surf, (74, 80, 86), [(444, 166), (458, 164), (460, 176), (448, 178)])
    # выхлоп
    _poly(surf, (44, 44, 46), [(560, 166), (604, 172), (608, 186), (566, 182)])
    _poly(surf, (96, 84, 72), [(575, 170), (602, 174), (604, 182), (580, 180)])
    # кабина (стеклянный нос)
    cpts = [(276, 262), (282, 232), (304, 212), (350, 202), (398, 200),
            (414, 216), (416, 246), (360, 254), (306, 262), (284, 266)]
    _glass(surf, cpts, glass, line, frames=[((330, 204), (336, 256)),
                                            ((368, 200), (374, 252))])
    # иллюминаторы
    for wx in (446, 502, 558):
        _rrect(surf, (26, 34, 42), wx - 4, 208, 44, 38, radius=8)
        _rrect(surf, glass, wx, 212, 36, 30, radius=7)
        _line(surf, _light(glass, 0.6), (wx + 6, 218), (wx + 26, 218), 2)
    # двери / швы
    _line(surf, _dark(body, 0.35), (432, 254), (432, 304), 2)
    _line(surf, _dark(body, 0.3), (618, 202), (618, 304), 2)
    _line(surf, _light(body, 0.22), (350, 192), (690, 216), 2)
    # хвостовая балка и киль
    boom = [(690, 220), (760, 232), (870, 242), (934, 248), (936, 270),
            (860, 280), (760, 286), (700, 294)]
    _poly(surf, wing, boom, outline=line, w=2)
    fin = [(880, 250), (928, 164), (962, 148), (976, 162), (950, 252),
           (932, 270)]
    _poly(surf, wing, fin, outline=line, w=3)
    _poly(surf, accent, [(944, 172), (960, 156), (968, 164), (950, 196)])
    # стабилизатор
    stab = [(868, 254), (948, 244), (1004, 232), (1008, 242), (952, 256),
            (900, 264)]
    _poly(surf, _dark(wing, 0.1), stab, outline=line, w=2)
    # звезда и номер
    if not plain:
        _star(surf, 630, 260, 25, (212, 38, 44))
        _number(surf, "59", 356, 282, 46, (44, 108, 196))
    # подвесное вооружение
    _line(surf, _dark(body, 0.35), (486, 296), (590, 300), 8)
    _pylon_pod(surf, 512, 302, 62, 22, _dark(body, 0.1), dark, accent, "pod")
    _pylon_pod(surf, 580, 288, 62, 12, (200, 204, 210), dark, (224, 70, 60),
               "atgm")
    # подвесные топливные баки
    _rrect(surf, _light(body, 0.06), 420, 300, 118, 26, radius=13,
           outline=line, width=2)
    _line(surf, _dark(body, 0.3), (458, 300), (458, 326), 3)
    _line(surf, _dark(body, 0.3), (500, 300), (500, 326), 3)
    _line(surf, _light(body, 0.35), (432, 306), (520, 306), 2)
    # несущий винт (втулка) и рулевой винт
    _mast(surf, 470, 146, 188, 15, dark)
    pygame.draw.circle(surf, _dark(wing, 0.35), (936, 210), 11)
    pygame.draw.circle(surf, (160, 168, 176), (936, 210), 5)
    if gear:
        _wheel(surf, (330, 306), 326, 394, 23, (150, 156, 162), (186, 192, 198))
        _wheel(surf, (520, 310), 520, 394, 26, (150, 156, 162), (186, 192, 198))


def _draw_chinook(surf, c, gear, plain):
    """CH-47 Chinook: тандемная схема, длинный фюзеляж, рампa."""
    body, wing, dark, accent, glass = c
    line = _dark(body, 0.45)
    hull = [(176, 266), (184, 238), (212, 216), (272, 202), (360, 196),
            (520, 198), (660, 198), (748, 206), (820, 220), (890, 232),
            (950, 242), (994, 254), (998, 266), (972, 276), (890, 278),
            (820, 292), (764, 304), (700, 314), (430, 314), (300, 310),
            (240, 302), (198, 288)]
    _poly(surf, body, hull)
    _camo(surf, hull, [
        ((66, 82, 56), [(196, 280), (220, 226), (300, 206), (350, 218), (332, 256),
                        (270, 286), (214, 294)]),
        ((112, 114, 78), [(392, 198), (520, 198), (610, 202), (650, 226), (560, 234),
                          (470, 224), (400, 226)]),
        ((66, 82, 56), [(520, 266), (610, 250), (720, 258), (752, 292), (640, 304),
                        (540, 302)]),
        ((112, 114, 78), [(770, 226), (860, 238), (940, 250), (930, 264), (830, 258),
                          (770, 270)]),
    ])
    _poly(surf, line, hull, outline=line, w=3)
    # кабина
    cpts = [(182, 266), (188, 240), (214, 220), (268, 208), (304, 208),
            (316, 228), (318, 258), (270, 264), (220, 272), (192, 272)]
    _glass(surf, cpts, glass, line, frames=[((236, 212), (242, 266)),
                                            ((282, 208), (288, 262))])
    # ряд иллюминаторов
    for wx in (348, 398, 448, 498, 548, 598):
        _rrect(surf, (26, 34, 42), wx - 4, 218, 36, 30, radius=7)
        _rrect(surf, glass, wx, 222, 28, 22, radius=6)
    # швы и рампa
    _line(surf, _dark(body, 0.3), (668, 206), (668, 304), 2)
    _poly(surf, _dark(body, 0.18), [(700, 298), (764, 284), (820, 282), (768, 304)])
    _line(surf, _dark(body, 0.35), (700, 314), (772, 282), 3)
    # двигательные гондолы (передняя и задняя)
    for ex, ey, w, h in ((426, 168, 84, 32), (640, 164, 98, 36)):
        _rrect(surf, _light(body, 0.12), ex, ey, w, h, radius=12,
               outline=line, width=2)
        _rrect(surf, (24, 28, 32), ex - 8, ey + 6, 22, h - 10, radius=6)
        _poly(surf, (52, 50, 50), [(ex + w - 6, ey + 6), (ex + w + 22, ey + 12),
                                   (ex + w + 22, ey + h - 8), (ex + w - 6, ey + h - 8)])
        _line(surf, _light(body, 0.3), (ex + 8, ey + 5), (ex + w - 12, ey + 5), 2)
    # хвостовая балка и киль
    boom = [(748, 208), (820, 222), (890, 234), (950, 244), (994, 256),
            (996, 266), (960, 274), (890, 278), (820, 288), (760, 296)]
    _poly(surf, wing, boom, outline=line, w=2)
    fin = [(900, 256), (938, 150), (968, 128), (986, 140), (964, 244),
           (950, 274)]
    _poly(surf, wing, fin, outline=line, w=3)
    _poly(surf, accent, [(952, 160), (970, 138), (976, 146), (958, 188)])
    # горизонтальный стабилизатор
    stab = [(880, 256), (960, 248), (1012, 242), (1014, 252), (962, 262),
            (900, 268)]
    _poly(surf, _dark(wing, 0.1), stab, outline=line, w=2)
    if not plain:
        # низковизная звезда США и надпись
        _poly(surf, _dark(body, 0.35), _star_points(790, 254, 22, 0.42))
        _number(surf, "CH-47", 500, 286, 30, (228, 232, 236), (30, 36, 40))
    # пилоны с блоками НУРС
    _line(surf, _dark(body, 0.35), (420, 300), (560, 304), 8)
    _pylon_pod(surf, 438, 306, 60, 22, _dark(body, 0.08), dark, accent, "pod")
    _pylon_pod(surf, 512, 290, 58, 12, (200, 204, 210), dark, (224, 70, 60),
               "atgm")
    # втулки двух несущих винтов
    _mast(surf, 360, 142, 198, 15, dark)
    _mast(surf, 700, 134, 198, 15, dark)
    if gear:
        _wheel(surf, (300, 306), 300, 394, 21, (150, 156, 162), (186, 192, 198))
        _wheel(surf, (460, 312), 460, 394, 22, (150, 156, 162), (186, 192, 198))
        _wheel(surf, (640, 312), 640, 394, 23, (150, 156, 162), (186, 192, 198))
        _wheel(surf, (800, 286), 800, 394, 20, (150, 156, 162), (186, 192, 198))


def _draw_mi24(surf, c, gear, plain):
    """Ми-24 «Крокодил»: ударный вертолёт, тандемная кабина, крылья."""
    body, wing, dark, accent, glass = c
    line = _dark(body, 0.45)
    hull = [(158, 274), (170, 252), (210, 238), (256, 226), (300, 214),
            (360, 202), (430, 194), (520, 194), (580, 200), (640, 212),
            (700, 224), (760, 234), (840, 240), (902, 246), (912, 258),
            (880, 272), (800, 284), (700, 296), (630, 308), (540, 314),
            (420, 312), (330, 302), (290, 292), (242, 292), (206, 288),
            (170, 284)]
    _poly(surf, body, hull)
    _camo(surf, hull, [
        ((84, 100, 64), [(190, 276), (230, 240), (292, 220), (330, 224), (310, 252),
                         (258, 274), (212, 286)]),
        ((128, 114, 78), [(350, 204), (450, 196), (530, 196), (580, 206), (544, 230),
                          (462, 228), (390, 232)]),
        ((84, 100, 64), [(500, 266), (590, 244), (676, 252), (690, 284), (600, 300),
                         (516, 300)]),
        ((128, 114, 78), [(700, 230), (790, 242), (870, 250), (862, 264), (772, 260)]),
    ])
    _poly(surf, line, hull, outline=line, w=3)
    # передняя кабина
    c1 = [(170, 270), (178, 250), (210, 238), (250, 232), (272, 238),
          (282, 258), (282, 278), (238, 284), (198, 282), (178, 278)]
    _glass(surf, c1, glass, line, frames=[((226, 234), (230, 282))])
    # задняя приподнятая кабина
    c2 = [(292, 226), (318, 206), (352, 198), (380, 196), (396, 206),
          (398, 228), (356, 240), (308, 248)]
    _glass(surf, c2, glass, line, frames=[((340, 200), (338, 244))])
    # воздухозаборники и гондолы двигателей
    _rrect(surf, _light(body, 0.14), 398, 198, 112, 34, radius=12,
           outline=line, width=2)
    _poly(surf, (24, 28, 32), [(396, 204), (418, 204), (422, 226), (400, 228)])
    _poly(surf, (58, 52, 48), [(500, 208), (546, 214), (546, 228), (504, 224)])
    # швы
    _line(surf, _dark(body, 0.3), (560, 208), (586, 304), 2)
    _line(surf, _light(body, 0.2), (300, 214), (640, 212), 2)
    # хвостовая балка и киль
    boom = [(700, 224), (760, 236), (840, 242), (902, 248), (910, 260),
            (880, 272), (800, 282), (700, 294)]
    _poly(surf, wing, boom, outline=line, w=2)
    fin = [(852, 254), (892, 158), (932, 128), (960, 138), (952, 176),
           (930, 252), (906, 276)]
    _poly(surf, wing, fin, outline=line, w=3)
    _poly(surf, accent, [(924, 150), (946, 136), (952, 148), (934, 178)])
    # стабилизатор
    stab = [(876, 258), (950, 248), (1010, 238), (1014, 250), (956, 264),
            (900, 270)]
    _poly(surf, _dark(wing, 0.1), stab, outline=line, w=2)
    # крыло с пилонами
    _poly(surf, _dark(wing, 0.08), [(430, 268), (520, 262), (640, 266),
                                    (650, 282), (530, 284), (434, 284)],
          outline=line, w=2)
    _pylon_pod(surf, 468, 288, 64, 24, _dark(body, 0.1), dark, accent, "pod")
    _pylon_pod(surf, 548, 286, 72, 14, (204, 208, 214), dark, (228, 72, 60),
               "atgm")
    _pylon_pod(surf, 548, 304, 72, 14, (204, 208, 214), dark, (228, 72, 60),
               "atgm")
    # пушка под носом
    _rrect(surf, (44, 48, 54), 190, 288, 26, 14, radius=5)
    _line(surf, (70, 74, 80), (194, 296), (142, 304), 5)
    _line(surf, (150, 156, 162), (192, 294), (144, 302), 1)
    if not plain:
        _star(surf, 678, 260, 24, (214, 40, 44))
        _number(surf, "59", 690, 222, 26, (200, 216, 232), (24, 30, 36))
    # втулки винтов
    _mast(surf, 470, 150, 196, 15, dark)
    pygame.draw.circle(surf, _dark(dark, 0.1), (922, 204), 11)
    pygame.draw.circle(surf, (156, 164, 172), (922, 204), 5)
    if gear:
        _wheel(surf, (292, 294), 292, 394, 20, (150, 156, 162), (186, 192, 198))
        _wheel(surf, (544, 310), 544, 394, 25, (150, 156, 162), (186, 192, 198))
        _wheel(surf, (584, 308), 590, 394, 25, (150, 156, 162), (186, 192, 198))


def _draw_ka52(surf, c, gear, plain):
    """Ка-52 «Аллигатор»: соосные винты, два киля, ударный вертолёт."""
    body, wing, dark, accent, glass = c
    line = _dark(body, 0.45)
    hull = [(120, 272), (132, 248), (170, 232), (240, 216), (320, 202),
            (410, 190), (500, 186), (580, 192), (650, 206), (720, 222),
            (800, 232), (880, 240), (940, 250), (952, 262), (900, 274),
            (820, 286), (730, 298), (640, 310), (480, 312), (360, 304),
            (270, 294), (200, 286), (150, 282)]
    _poly(surf, body, hull)
    _camo(surf, hull, [
        ((48, 56, 66), [(160, 268), (190, 238), (260, 220), (310, 224), (296, 256),
                        (226, 280), (176, 282)]),
        ((92, 104, 116), [(360, 204), (450, 192), (540, 190), (590, 198), (552, 224),
                          (462, 224), (390, 228)]),
        ((48, 56, 66), [(470, 272), (560, 246), (660, 252), (716, 286), (620, 304),
                        (500, 306)]),
        ((92, 104, 116), [(720, 228), (800, 238), (900, 250), (890, 264), (780, 262)]),
    ])
    _poly(surf, line, hull, outline=line, w=3)
    # боковая кабина (двухместная, широкая)
    cpts = [(134, 266), (146, 244), (186, 230), (256, 214), (326, 204),
            (376, 202), (392, 220), (394, 246), (352, 268), (272, 278),
            (196, 280), (152, 276)]
    _glass(surf, cpts, glass, line, frames=[((204, 226), (212, 278)),
                                            ((272, 212), (280, 274)),
                                            ((326, 204), (332, 268))])
    # боковые воздухозаборники
    _rrect(surf, _light(body, 0.14), 414, 194, 94, 40, radius=13,
           outline=line, width=2)
    _poly(surf, (22, 26, 30), [(408, 204), (432, 204), (436, 226), (412, 228)])
    _line(surf, _dark(body, 0.3), (470, 200), (476, 234), 2)
    # крыло с пилонами
    _poly(surf, _dark(wing, 0.06), [(424, 262), (520, 256), (640, 260),
                                    (650, 278), (530, 280), (428, 280)],
          outline=line, w=2)
    _pylon_pod(surf, 456, 286, 68, 14, (204, 208, 214), dark, (228, 72, 60),
               "atgm")
    _pylon_pod(surf, 456, 304, 68, 14, (204, 208, 214), dark, (228, 72, 60),
               "atgm")
    _pylon_pod(surf, 548, 286, 66, 24, _dark(body, 0.1), dark, accent, "pod")
    # пушка
    _rrect(surf, (40, 44, 50), 210, 280, 24, 14, radius=5)
    _line(surf, (70, 74, 80), (212, 290), (170, 300), 5)
    # хвостовая балка, два киля, стабилизатор
    boom = [(660, 210), (720, 224), (800, 234), (880, 242), (940, 252),
            (950, 264), (900, 274), (820, 284), (730, 296), (660, 300)]
    _poly(surf, wing, boom, outline=line, w=2)
    _poly(surf, _dark(wing, 0.18), [(872, 244), (930, 134), (964, 112),
                                    (976, 128), (952, 228), (930, 266)],
          outline=line, w=2)
    fin = [(886, 252), (938, 146), (972, 122), (986, 140), (960, 244),
           (936, 272)]
    _poly(surf, wing, fin, outline=line, w=3)
    _poly(surf, accent, [(950, 160), (972, 134), (980, 146), (958, 190)])
    stab = [(884, 254), (956, 248), (1014, 250), (1014, 260), (958, 264),
            (900, 268)]
    _poly(surf, _dark(wing, 0.1), stab, outline=line, w=2)
    _poly(surf, accent, [(1004, 241), (1014, 241), (1014, 270), (1004, 270)])
    if not plain:
        _star(surf, 690, 258, 24, (214, 40, 44))
        _number(surf, "52", 572, 226, 26, (200, 216, 232), (24, 30, 36))
    # два соосных винта
    _mast(surf, 478, 140, 188, 16, dark)
    _mast(surf, 478, 158, 188, 12, dark)
    if gear:
        _wheel(surf, (300, 296), 300, 394, 19, (150, 156, 162), (186, 192, 198))
        _wheel(surf, (540, 310), 536, 394, 24, (150, 156, 162), (186, 192, 198))
        _wheel(surf, (585, 310), 588, 394, 24, (150, 156, 162), (186, 192, 198))


def _draw_ah64(surf, c, gear, plain):
    """AH-64 Apache: тандемная кабина, радар Longbow, цепная пушка."""
    body, wing, dark, accent, glass = c
    line = _dark(body, 0.45)
    hull = [(136, 276), (144, 252), (172, 236), (212, 226), (252, 226),
            (272, 240), (286, 268), (330, 282), (400, 290), (470, 288),
            (540, 282), (620, 276), (690, 268), (760, 252), (840, 246),
            (900, 250), (926, 260), (900, 274), (830, 286), (760, 300),
            (690, 312), (580, 318), (470, 314), (380, 302), (310, 290),
            (250, 288), (190, 288), (150, 286)]
    _poly(surf, body, hull)
    _camo(surf, hull, [
        ((64, 76, 56), [(170, 272), (184, 242), (232, 228), (262, 238), (254, 272),
                        (208, 284), (176, 284)]),
        ((98, 100, 72), [(320, 286), (392, 292), (470, 290), (540, 284), (560, 306),
                         (440, 312), (348, 302)]),
        ((64, 76, 56), [(600, 280), (680, 268), (760, 262), (820, 272), (760, 296),
                        (668, 308), (600, 310)]),
    ])
    _poly(surf, line, hull, outline=line, w=3)
    # передняя кабина
    c1 = [(174, 252), (196, 232), (232, 224), (258, 228), (268, 244),
          (264, 262), (230, 268), (194, 266)]
    _glass(surf, c1, glass, line, frames=[((232, 226), (230, 266))],
           highlight=False)
    # задняя кабина
    c2 = [(278, 224), (296, 202), (332, 194), (360, 198), (370, 214),
          (360, 234), (322, 244), (288, 240)]
    _glass(surf, c2, glass, line, frames=[((332, 196), (328, 244))],
           highlight=False)
    # двигатели
    _rrect(surf, _light(body, 0.12), 386, 188, 158, 36, radius=15,
           outline=line, width=2)
    _poly(surf, (22, 26, 30), [(380, 198), (404, 198), (408, 220), (384, 222)])
    for x in (438, 478, 518):
        _line(surf, _dark(body, 0.3), (x, 194), (x + 4, 220), 2)
    _poly(surf, (54, 52, 50), [(544, 198), (572, 204), (572, 218), (544, 216)])
    # хвостовая балка, киль, стабилизатор
    boom = [(700, 268), (760, 256), (840, 250), (900, 252), (924, 262),
            (898, 274), (830, 284), (760, 296), (700, 304)]
    _poly(surf, wing, boom, outline=line, w=2)
    fin = [(846, 256), (892, 160), (930, 138), (948, 152), (926, 244),
           (900, 280)]
    _poly(surf, wing, fin, outline=line, w=3)
    _poly(surf, accent, [(914, 166), (932, 146), (940, 156), (922, 196)])
    stab = [(864, 262), (940, 254), (1002, 250), (1004, 260), (944, 268),
            (886, 274)]
    _poly(surf, _dark(wing, 0.1), stab, outline=line, w=2)
    # крыло с четырьмя пилонами
    _poly(surf, _dark(wing, 0.06), [(424, 272), (520, 266), (628, 270),
                                    (638, 286), (528, 288), (430, 288)],
          outline=line, w=2)
    _pylon_pod(surf, 446, 292, 62, 24, _dark(body, 0.1), dark, accent, "pod")
    _pylon_pod(surf, 530, 290, 68, 14, (204, 208, 214), dark, (228, 72, 60),
               "atgm")
    _pylon_pod(surf, 530, 308, 68, 14, (204, 208, 214), dark, (228, 72, 60),
               "atgm")
    # цепная пушка
    _rrect(surf, (44, 48, 54), 176, 288, 32, 16, radius=6)
    _line(surf, (76, 80, 86), (182, 298), (116, 308), 6)
    _line(surf, (160, 166, 172), (180, 296), (118, 306), 1)
    if not plain:
        _poly(surf, _dark(body, 0.35), _star_points(690, 268, 18, 0.42))
        _number(surf, "64", 614, 248, 26, (200, 216, 232), (24, 30, 36))
    # втулка, надвтулочный радар и рулевой винт
    _mast(surf, 468, 150, 190, 15, dark)
    _line(surf, (58, 62, 68), (468, 152), (468, 130), 12)
    _line(surf, (110, 116, 122), (462, 150), (462, 132), 3)
    pygame.draw.circle(surf, (52, 56, 62), (468, 112), 38)
    pygame.draw.circle(surf, _light(body, 0.1), (468, 112), 32)
    _line(surf, (150, 156, 162), (444, 100), (488, 100), 2)
    _ellipse(surf, _dark(body, 0.3), 468, 112, 32, 10, 2)
    pygame.draw.circle(surf, _dark(dark, 0.1), (920, 202), 12)
    pygame.draw.circle(surf, (156, 164, 172), (920, 202), 5)
    if gear:
        _wheel(surf, (540, 314), 540, 394, 24, (150, 156, 162), (186, 192, 198))
        _wheel(surf, (588, 312), 588, 394, 24, (150, 156, 162), (186, 192, 198))
        _wheel(surf, (850, 278), 850, 394, 15, (150, 156, 162), (186, 192, 198))


_DRAWERS = {
    "mi8": _draw_mi8,
    "chinook": _draw_chinook,
    "mi24": _draw_mi24,
    "ka52": _draw_ka52,
    "ah64": _draw_ah64,
}

# геометрия винтов и точек (в координатах чертежа)
_META = {
    "mi8": {
        "rotors": [(470, 146, 300, 5, 0.0, 1)],
        "tail_rotors": [(936, 210, 60)],
        "nozzle": (610, 178), "wingtip": (286, 238), "fintip": (968, 152),
    },
    "chinook": {
        "rotors": [(360, 142, 252, 3, 0.0, 1), (700, 134, 262, 3, 1.1, -1)],
        "tail_rotors": [],
        "nozzle": (740, 182), "wingtip": (192, 242), "fintip": (976, 134),
    },
    "mi24": {
        "rotors": [(470, 150, 296, 5, 0.0, 1)],
        "tail_rotors": [(922, 204, 56)],
        "nozzle": (546, 220), "wingtip": (168, 258), "fintip": (952, 134),
    },
    "ka52": {
        "rotors": [(478, 140, 300, 3, 0.0, 1), (478, 158, 288, 3, 0.6, -1)],
        "tail_rotors": [],
        "nozzle": (476, 224), "wingtip": (132, 258), "fintip": (978, 126),
    },
    "ah64": {
        "rotors": [(468, 150, 286, 4, 0.0, 1)],
        "tail_rotors": [(920, 202, 54)],
        "nozzle": (570, 210), "wingtip": (146, 260), "fintip": (942, 144),
    },
}
_META["phenix"] = _META["ka52"]
_DRAWERS["phenix"] = _draw_ka52


def build_side_heli(spec, width, gear=False):
    """Строит спрайт вертолёта в профиль (нос справа) и метаданные."""
    style = spec.get("style", "mi8")
    if style not in _DRAWERS:
        style = "mi8"
    plain = bool(spec.get("plain", False))
    colors = (tuple(spec.get("body", (98, 112, 72))),
              tuple(spec.get("wing", (78, 92, 60))),
              tuple(spec.get("dark", (40, 48, 36))),
              tuple(spec.get("accent", (214, 56, 48))),
              tuple(spec.get("glass", (118, 190, 214))))
    surf = pygame.Surface((int(FW), int(FH)), pygame.SRCALPHA)
    _DRAWERS[style](surf, colors, bool(gear), plain)
    if spec.get("immortal"):
        # золотое сияние по контуру для бессмертной машины
        glow = pygame.Surface((int(FW), int(FH)), pygame.SRCALPHA)
        pygame.draw.rect(glow, (255, 214, 100, 0), glow.get_rect())
        surf.blit(glow, (0, 0))
    surf = pygame.transform.flip(surf, True, False)
    width = max(16, int(round(width)))
    out_h = max(8, int(round(FH * width / FW)))
    surf = pygame.transform.smoothscale(surf, (width, out_h))
    scale = width / FW

    def M(p):
        x = (X1 - p[0]) * scale - width / 2.0
        y = (p[1] - Y0) * scale - out_h / 2.0
        return (x, y)

    md = _META[style]
    meta = {
        "rotors": [(*M((rx, ry)), rr * scale, blades, phase, direction)
                   for rx, ry, rr, blades, phase, direction in md["rotors"]],
        "tail_rotors": [(*M((tx, ty)), tr * scale)
                        for tx, ty, tr in md["tail_rotors"]],
        "nozzle": M(md["nozzle"]),
        "exhausts": [M(md["nozzle"])],
        "wingtip": M(md["wingtip"]),
        "fintip": M(md["fintip"]),
        "ground": (394.0 - Y0) * scale - out_h / 2.0,
        "scale": scale,
        "heli": True,
        "style": style,
    }
    return surf, meta


# ------------------------------------------------------------
#  АНИМАЦИЯ ВИНТОВ
# ------------------------------------------------------------

_DISC_CACHE = {}


def _disc_surface(rx, ry, color, alpha):
    key = (int(rx), int(ry), tuple(color[:3]), int(alpha))
    surf = _DISC_CACHE.get(key)
    if surf is not None:
        return surf
    w = max(4, int(rx * 2 + 6))
    h = max(4, int(ry * 2 + 6))
    surf = pygame.Surface((w, h), pygame.SRCALPHA)
    rect = pygame.Rect(3, 3, max(2, int(rx * 2)), max(2, int(ry * 2)))
    a = max(4, int(alpha * 0.30))
    pygame.draw.ellipse(surf, (*color[:3], a), rect)
    pygame.draw.ellipse(surf, (*color[:3], min(255, int(alpha * 0.55))),
                        rect, 2)
    if len(_DISC_CACHE) > 96:
        _DISC_CACHE.clear()
    _DISC_CACHE[key] = surf
    return surf


def draw_heli_rotors(target, center, meta, time_ms, ox=0, oy=0, alpha=255,
                     speed=1.0, scale=1.0, blur=True, blade_color=None,
                     accent=None):
    """Рисует вращающиеся несущие и рулевые винты поверх корпуса.

    center — центр картинки на экране (уже без ox/oy); ox/oy — сдвиг тряски.
    meta   — словарь из build_side_heli.  scale — дополнительный масштаб
    (например, при отрисовке в бою, если спрайт уже нужного размера — 1.0).
    """
    cx, cy = center
    a = max(0, min(255, int(alpha)))
    if a <= 6:
        return
    blade = blade_color or (26, 30, 34)
    tip = accent or (250, 214, 96)
    disc_col = (196, 208, 220)
    if a < 250:
        # призрачный режим (неуязвимость) — рисуем на промежуточном слое
        return draw_heli_rotors(target, center, meta, time_ms, ox, oy,
                                255, speed, scale, blur, blade, accent)
    for rot in meta.get("rotors", []):
        dx, dy, r, blades, phase, direction = rot[:6]
        r = r * scale
        rx = cx + dx + ox
        ry = cy + dy + oy
        ry_axis = r * 0.40
        if blur:
            disc = _disc_surface(r, ry_axis, disc_col, 95)
            target.blit(disc, (int(rx - disc.get_width() / 2),
                               int(ry - disc.get_height() / 2)))
        # лопасти: три кадра «смаза» для ощущения вращения
        spin = time_ms * 0.0028 * speed * direction
        for ghost, ga in ((0.0, 210), (-0.22, 95), (0.18, 70)):
            for i in range(int(blades)):
                ang = phase + spin * 2.0 + ghost + i * TAU / max(1, int(blades))
                ex = rx + math.cos(ang) * r
                ey = ry + math.sin(ang) * ry_axis
                col = blade if ghost == 0.0 else (72, 78, 86)
                pygame.draw.line(target, col, (int(rx), int(ry)),
                                 (int(ex), int(ey)), 3 if ghost == 0.0 else 2)
                if ghost == 0.0:
                    # жёлтые/красные законцовки лопастей
                    mx = rx + math.cos(ang) * r * 0.92
                    my = ry + math.sin(ang) * r * 0.92 * 0.98
                    pygame.draw.line(target, tip, (int(mx), int(my)),
                                     (int(ex), int(ey)), 3)
        # втулка
        pygame.draw.circle(target, (44, 48, 54), (int(rx), int(ry)), 6)
        pygame.draw.circle(target, (150, 156, 164), (int(rx), int(ry)), 3)
    for trot in meta.get("tail_rotors", []):
        tx, ty, tr = trot[:3]
        tr = tr * scale
        rx = cx + tx + ox
        ry = cy + ty + oy
        ry_axis = tr
        rx_axis = tr * 0.30
        disc = _disc_surface(rx_axis, ry_axis, disc_col, 80)
        if blur:
            target.blit(disc, (int(rx - disc.get_width() / 2),
                               int(ry - disc.get_height() / 2)))
        spin = time_ms * 0.006 * speed
        for i in range(2):
            ang = spin + i * math.pi
            ex = rx + math.sin(ang) * rx_axis
            ey = ry - math.cos(ang) * ry_axis
            pygame.draw.line(target, blade, (int(rx), int(ry)),
                             (int(ex), int(ey)), 2)
            if i == 0:
                pygame.draw.line(target, tip, (int(rx), int(ry)),
                                 (int(ex), int(ey)), 1)
        pygame.draw.circle(target, (46, 50, 56), (int(rx), int(ry)), 3)


__all__ = ["build_side_heli", "draw_heli_rotors"]
