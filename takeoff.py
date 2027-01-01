# -*- coding: utf-8 -*-
"""Заставка взлёта одним непрерывным планом: ангар или палуба авианосца.

Камера едет за самолётом: створки открываются, машина разгоняется, земля
кончается — и шасси убираются уже в небе первого сектора.  За стенами тот
же трёхмерный мир, что и в бою; без видеокарты он заменяется градиентом.
"""

from __future__ import annotations

import math
import random

import pygame

import flags
import fx3d
import sprites3d
import ui_kit as ui

W, H = 1200, 600
DECK_Y = 446            # дальняя кромка полосы
WHEEL_Y = 520           # где стоят колёса
RUN_T = 1700.0          # начало разбега, мс
LIFT_T = 3700.0         # отрыв
LIFT_X = 2500.0         # длина разбега, пиксели
WALL_END = 1560         # где кончается ангар
GATE = pygame.Rect(560, 150, 430, 250)


def _clamp(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, v))


def _vgrad(size, top, bottom):
    strip = pygame.Surface((1, 64))
    for y in range(64):
        strip.set_at((0, y), ui.mix(top, bottom, y / 63))
    return pygame.transform.smoothscale(strip, size)


_glows = {}


def _glow(radius, color, strength):
    """Мягкое пятно света для аддитивного наложения."""
    key = (int(radius), tuple(color), int(strength * 20))
    surf = _glows.get(key)
    if surf is None:
        if len(_glows) > 120:
            _glows.clear()
        small = pygame.Surface((32, 32))
        for y in range(32):
            for x in range(32):
                d = math.hypot(x - 15.5, y - 15.5) / 15.5
                k = max(0.0, 1 - d) ** 2 * strength
                small.set_at((x, y), tuple(min(255, int(c * k)) for c in color))
        r = max(2, int(radius))
        surf = _glows[key] = pygame.transform.smoothscale(small, (r * 2, r * 2))
    return surf


class TakeoffSequence:
    """Заставка около семи секунд; пробел, Enter, Esc или щелчок — пропуск."""

    DURATION = 7000.0
    WIDTH = 232

    def __init__(self, screen, plane_spec, mode=0, audio=None, clock=None,
                 world=None, theme=None, theme_index=0):
        self.screen = screen
        self.spec = plane_spec
        self.mode = 1 if int(mode) == 1 else 0      # 0 — ангар, 1 — авианосец
        self.audio = audio
        self.clock = clock or pygame.time.Clock()
        self.world, self.theme, self.theme_index = world, theme, theme_index
        self.elapsed = 0.0
        self.done = False
        self.rng = random.Random(7)
        self._cues = set()
        self.title = "ВЗЛЁТ С АВИАНОСЦА" if self.mode else "ВЗЛЁТ ИЗ АНГАРА"
        _, meta = self.plane(0, True)
        self.stand = WHEEL_Y - meta["ground"][1]
        self.nose = meta["nose"]
        self.props = bool(meta["props"])
        self.sky = None
        self.ground = self._make_ground()
        self.wall = self._make_island() if self.mode else self._make_hangar()
        self.smoke = []                              # x, y, радиус, возраст, срок, яркость
        self.streaks = [(self.rng.uniform(0, W), self.rng.uniform(40, H - 60),
                         self.rng.uniform(.5, 1.5)) for _ in range(20)]

    def plane(self, pitch, gear):
        return sprites3d.build_side_plane(self.spec, self.WIDTH, gear=gear, pitch=pitch)

    # ------------------------------------------------- декорации ---

    def _make_ground(self):
        """Плитка покрытия 400 пикселей, бесшовная по горизонтали."""
        h = H - DECK_Y
        top, bot = ((74, 80, 86), (42, 47, 53)) if self.mode else ((88, 90, 90), (52, 54, 56))
        s = _vgrad((400, h), top, bot).convert()
        for _ in range(420):
            x, y = self.rng.randrange(400), self.rng.randrange(h)
            base = s.get_at((x, y))
            k = self.rng.uniform(.86, 1.10)
            pygame.draw.line(s, tuple(min(255, int(c * k)) for c in base[:3]), (x, y),
                             (min(399, x + self.rng.randrange(3, 18)), y))
        for x in (0, 200):
            pygame.draw.line(s, (36, 40, 45), (x, 0), (x, h))
        for y in (16, 46, 104):
            pygame.draw.line(s, (40, 44, 50), (0, y), (400, y))
        pygame.draw.rect(s, (150, 156, 160), (0, 0, 400, 2))
        pygame.draw.rect(s, (205, 198, 170), (40, 86, 150, 5))
        pygame.draw.rect(s, (205, 198, 170), (240, 86, 150, 5))
        if self.mode:
            pygame.draw.rect(s, (22, 25, 29), (0, WHEEL_Y - DECK_Y - 2, 400, 4))
            pygame.draw.rect(s, (112, 120, 126), (0, WHEEL_Y - DECK_Y + 2, 400, 1))
            for x in range(0, 400, 40):
                pygame.draw.rect(s, (204, 160, 52), (x, 10, 20, 3))
        return s

    def _make_hangar(self):
        """Задняя стена с воротами; за воротами прозрачно — виден мир."""
        w = WALL_END + 400
        s = pygame.Surface((w, DECK_Y), pygame.SRCALPHA)
        s.blit(_vgrad((w, DECK_Y), (20, 27, 36), (46, 56, 68)), (0, 0))
        for x in range(0, w, 26):                       # профлист
            pygame.draw.line(s, (30, 39, 49), (x, 96), (x, DECK_Y))
            pygame.draw.line(s, (58, 70, 84), (x + 2, 96), (x + 2, DECK_Y))
        pygame.draw.rect(s, (14, 19, 26), (0, 0, w, 88))
        for x in range(0, w, 90):                       # фермы крыши
            pygame.draw.aaline(s, (72, 86, 102), (x, 84), (x + 45, 26))
            pygame.draw.aaline(s, (72, 86, 102), (x + 45, 26), (x + 90, 84))
        pygame.draw.rect(s, (62, 75, 90), (0, 22, w, 5))
        pygame.draw.rect(s, (62, 75, 90), (0, 82, w, 7))
        for x in range(120, w, 360):                    # колонны
            if not GATE.inflate(60, 0).collidepoint(x + 15, GATE.centery):
                s.blit(_vgrad((30, DECK_Y - 88), (72, 86, 102), (44, 54, 66)), (x, 88))
                pygame.draw.rect(s, (28, 36, 46), (x + 24, 88, 6, DECK_Y - 88))
                for y in range(DECK_Y - 60, DECK_Y, 20):
                    pygame.draw.polygon(s, (206, 160, 44), [(x, y + 10), (x + 30, y), (x + 30, y + 10),
                                                            (x, y + 20)])
        # щиты, стеллажи и контейнеры вдоль стены
        for x, y, bw, bh, col in ((190, 380, 120, 66, (70, 84, 62)), (214, 332, 80, 48, (84, 98, 74)),
                                  (1030, 366, 96, 80, (86, 74, 54)), (1136, 396, 70, 50, (64, 78, 92)),
                                  (1300, 376, 130, 70, (70, 84, 62)), (30, 350, 84, 96, (92, 52, 46))):
            s.blit(_vgrad((bw, bh), ui.mix(col, (255, 255, 255), .14), ui.mix(col, (0, 0, 0), .4)), (x, y))
            pygame.draw.rect(s, (24, 30, 36), (x, y, bw, bh), 1)
            for i in range(1, 4):
                pygame.draw.line(s, ui.mix(col, (0, 0, 0), .35), (x + bw * i // 4, y + 4),
                                 (x + bw * i // 4, y + bh - 4))
        ui.Canvas(s).text("АНГАР 04", 40, (104, 120, 138), (170, 190), kind="title")
        # мрак к полу и свет ламп на стене
        for x in range(150, w, 300):
            s.blit(_glow(210, (255, 226, 170), .42), (x - 210, 10), special_flags=pygame.BLEND_RGB_ADD)
            pygame.draw.rect(s, (255, 244, 214), (x - 34, 88, 68, 5))
        s.fill((0, 0, 0, 0), GATE)
        s.fill((0, 0, 0, 0), (WALL_END, 0, 400, DECK_Y))
        pygame.draw.rect(s, (110, 124, 138), GATE.inflate(12, 12), 6)
        for x in range(GATE.x, GATE.right, 28):
            pygame.draw.polygon(s, (222, 176, 48), [(x, GATE.bottom + 6), (x + 14, GATE.bottom + 6),
                                                    (x + 8, GATE.bottom), (x - 6, GATE.bottom)])
        # торец здания
        s.blit(_vgrad((34, DECK_Y), (96, 110, 124), (58, 68, 80)), (WALL_END - 34, 0))
        pygame.draw.rect(s, (28, 35, 44), (WALL_END - 36, 0, 3, DECK_Y))
        self.door = _vgrad((GATE.w // 2, GATE.h), (74, 88, 102), (48, 58, 70)).convert()
        for y in range(0, GATE.h, 25):
            pygame.draw.line(self.door, (36, 45, 55), (0, y), (GATE.w, y))
            pygame.draw.line(self.door, (92, 107, 122), (0, y + 2), (GATE.w, y + 2))
        pygame.draw.rect(self.door, (30, 38, 47), self.door.get_rect(), 3)
        return s.convert_alpha() if pygame.display.get_surface() else s

    def _make_island(self):
        """Надстройка авианосца с мачтами, мостиком и флагом страны."""
        s = pygame.Surface((560, DECK_Y), pygame.SRCALPHA)

        def block(x, y, w, h, tone=0.0):
            s.blit(_vgrad((w, h), ui.mix((138, 148, 158), (255, 255, 255), tone),
                          ui.mix((84, 94, 104), (255, 255, 255), tone)), (x, y))
            pygame.draw.rect(s, (172, 182, 190), (x, y, w, 2))
            pygame.draw.rect(s, (54, 62, 72), (x + w - max(6, w // 9), y + 2, max(6, w // 9), h - 2))

        def glass(x, y, w, n):
            pygame.draw.rect(s, (26, 36, 46), (x, y, w, 13))
            for i in range(n):
                pygame.draw.rect(s, (92, 146, 172), (x + 3 + i * w / n, y + 3, w / n - 4, 6))
        pygame.draw.rect(s, (80, 90, 100), (262, 60, 10, 160))
        for y, half in ((70, 46), (98, 62), (128, 40)):
            pygame.draw.rect(s, (96, 106, 116), (267 - half, y, half * 2, 4))
        block(246, 44, 42, 18, .1)
        pygame.draw.circle(s, (188, 196, 204), (330, 168), 17)
        pygame.draw.circle(s, (220, 226, 232), (325, 163), 8)
        block(318, 182, 24, 30)
        block(150, 210, 240, 54)
        glass(160, 222, 196, 12)
        block(110, 262, 320, 66, .04)
        glass(122, 276, 250, 15)
        block(70, 326, 420, DECK_Y - 326)
        for x in range(96, 350, 56):
            pygame.draw.rect(s, (70, 80, 90), (x, 372, 22, 46))
            pygame.draw.rect(s, (112, 122, 132), (x, 372, 22, 46), 1)
        block(392, 238, 52, 90, .06)
        pygame.draw.rect(s, (40, 46, 54), (392, 238, 52, 8))
        pygame.draw.line(s, (120, 130, 140), (182, 212), (182, 132), 2)
        code = self.spec.get("country")
        if code:
            s.blit(flags.flag(code, 60, 38), (122, 134))
        ui.Canvas(s).text("80", 52, (226, 232, 238), (452, 334), "topright", "title")
        return s

    # ------------------------------------------------- движение ---

    def travel(self, t):
        """Пройденный путь: разгон до отрыва, дальше — ровная скорость."""
        if t <= RUN_T:
            return 0.0
        k = (t - RUN_T) / (LIFT_T - RUN_T)
        if k <= 1:
            return LIFT_X * k ** 2.3
        return LIFT_X * (1 + 2.3 * (k - 1))

    def run(self):
        if self.audio:
            try:
                self.audio.play_music("launch", loop=False, fade_ms=350)
            except Exception:  # noqa: BLE001
                pass
            self.audio.play("engine_start", volume=.8)
        while not self.done:
            dt = min(50.0, float(self.clock.tick(60)))
            self.elapsed += dt
            if self.elapsed >= self.DURATION:
                break
            self._cue_sounds()
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return "quit"
                skip = (event.type == pygame.KEYDOWN and event.key in
                        (pygame.K_SPACE, pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_ESCAPE)
                        or event.type == pygame.MOUSEBUTTONDOWN and event.button == 1)
                if skip and self.elapsed > 380:
                    self.done = True
            if self.done:
                break
            self.draw_frame(self.elapsed, dt)
            pygame.display.flip()
        return "done"

    def _cue_sounds(self):
        if not self.audio:
            return
        for name, when in (("door", 320.0), ("catapult", RUN_T), ("whoosh", LIFT_T - 400),
                           ("whoosh", LIFT_T + 250), ("pickup", 6000.0)):
            if self.elapsed >= when and (name, when) not in self._cues:
                self._cues.add((name, when))
                self.audio.play(name, volume=.7)

    # ------------------------------------------------- кадр ---

    def background(self, t, path, climb):
        if self.world is not None and self.theme is not None:
            try:
                self.screen.blit(self.world.scene(self.theme, self.theme_index, path * .35, t,
                                                  climb * .10), (0, 0))
                return
            except Exception as exc:  # noqa: BLE001
                print("[takeoff] 3D-мир недоступен:", exc)
                self.world = None
        if self.sky is None:
            self.sky = pygame.Surface((W, H)).convert()
            self.sky.blit(_vgrad((W, 430), (34, 104, 184), (186, 220, 238)), (0, 0))
            self.sky.blit(_vgrad((W, H - 430), (58, 128, 164), (14, 56, 92)), (0, 430))
            self.sky.blit(_glow(170, (255, 236, 190), .9), (770, 20), special_flags=pygame.BLEND_RGB_ADD)
        self.screen.blit(self.sky, (0, 0))

    def draw_frame(self, t, dt=16.7):
        s = self.screen
        path = self.travel(t)
        fly = _clamp((t - LIFT_T) / (self.DURATION - LIFT_T))
        air = max(0.0, t - LIFT_T) / 1000.0
        drop = 95 * air ** 1.7                          # земля уходит вниз
        self.background(t, path, fly)

        # ---- стена или надстройка, затем полоса ----
        wall_x = int(-path * (.82 if self.mode else 1.0))
        if self.mode:
            wall_x += 560
        if wall_x + self.wall.get_width() > 0 and drop < H:
            if not self.mode:
                opened = ui.ease((t - 350) / 1150.0)
                half = GATE.w // 2
                shift = int(half * opened)
                gate = pygame.Rect(wall_x + GATE.x, GATE.y + drop, GATE.w, GATE.h)
                old = s.get_clip()
                s.set_clip(gate.clip(s.get_rect()))
                s.blit(self.door, (gate.x - shift, gate.y))
                s.blit(self.door, (gate.x + half + shift, gate.y))
                s.set_clip(old)
            s.blit(self.wall, (wall_x, int(drop)))
        ground_y = int(DECK_Y + drop)
        end = int(LIFT_X + 560 - path)                  # конец палубы / полосы
        if ground_y < H and end > 0:
            old = s.get_clip()
            s.set_clip(pygame.Rect(0, ground_y, min(W, end), H - ground_y))
            x = -int(path) % 400 - 400
            while x < min(W, end):
                s.blit(self.ground, (x, ground_y))
                x += 400
            if not self.mode and wall_x + WALL_END > 0:
                # в ангаре темнее; из ворот на пол падает свет
                c = ui.Canvas(s)
                c.fill((0, ground_y, max(1, wall_x + WALL_END), H - ground_y), (8, 11, 16), 118)
                opened = ui.ease((t - 350) / 1150.0)
                if opened > .02:
                    gx = wall_x + GATE.centerx
                    s.blit(_glow(300, (255, 226, 176), .42 * opened), (gx - 300, ground_y - 250),
                           special_flags=pygame.BLEND_RGB_ADD)
            s.set_clip(old)
            if end < W:
                pygame.draw.rect(s, (30, 35, 41), (end - 8, ground_y, 8, H - ground_y))

        if self.mode and drop < 200:
            self._deck_crew(t, path, drop)

        # ---- самолёт ----
        rate = _clamp((t - LIFT_T + 250) / 500.0)
        pitch = round(9 * ui.ease(rate) * (1 - .6 * ui.ease((fly - .35) / .65)))
        gear = air < .75
        surf, meta = self.plane(pitch, gear)
        x = 330 + 190 * ui.ease((t - RUN_T) / 4600.0)
        y = self.stand - 210 * ui.ease(fly * 1.15) + (4 * math.sin(t * .004) * fly)
        run = _clamp((t - RUN_T) / (LIFT_T - RUN_T))
        if 0 < run < 1:
            y += math.sin(t * .11) * run * .9
        if not gear:
            x += self.nose[0] - meta["nose"][0]
            y += min(8.0, self.nose[1] - meta["nose"][1])
        if drop < 120 and end > x + 60:
            k = _clamp(1 - air * 1.4)
            sh = pygame.transform.smoothscale(self._shadow(), (int(250 * (1 + air * .2)), 24))
            sh.set_alpha(int(255 * k))
            s.blit(sh, sh.get_rect(center=(int(x), int(WHEEL_Y + 2 + drop))))

        self._smoke(t, dt, x, y, meta, run, path, drop)
        thrust = _clamp((t - 700) / 900.0) * (.45 + .55 * ui.ease(run * 3))
        if thrust > .05 and not self.props:
            ang = math.pi - math.radians(pitch)
            for ex, ey in meta["exhausts"]:
                fx3d.draw_flame(s, x + ex, y + ey, ang, 2.2 + 2.6 * thrust, t,
                                (255, 138, 58), (255, 244, 205), .55 + .5 * thrust)
        s.blit(surf, surf.get_rect(center=(int(x), int(y))))
        if int(t / 420) % 2 == 0:
            tx, ty = meta["fintip"]
            s.blit(_glow(11, (255, 70, 60), 1.0), (x + tx - 11, y + ty - 11),
                   special_flags=pygame.BLEND_RGB_ADD)
        if run > .55 and fly < 1:
            k = (run - .55) / .45
            for sx, sy, depth in self.streaks:
                ln = int(50 + 120 * depth * k)
                px = (sx - path * (.6 + depth * .5)) % (W + 240) - 200
                col = int(34 * k * depth)
                pygame.draw.line(s, ui.mix(s.get_at((int(_clamp(px, 0, W - 1)), int(sy)))[:3],
                                           (255, 255, 255), col / 100), (px, sy), (px + ln, sy))
        self._hud(t, run, fly)

    _shade = None

    def _shadow(self):
        if self._shade is None:
            small = pygame.Surface((64, 16), pygame.SRCALPHA)
            for y in range(16):
                for x in range(64):
                    d = math.hypot((x - 31.5) / 32, (y - 7.5) / 8)
                    small.set_at((x, y), (0, 0, 0, int(190 * max(0.0, 1 - d) ** .8)))
            self._shade = pygame.transform.smoothscale(small, (250, 24))
        return self._shade

    def _deck_crew(self, t, path, drop):
        s = self.screen
        # газоотбойный щит за хвостом
        bx, by = int(140 - path), int(WHEEL_Y + drop)
        if bx > -120:
            pygame.draw.polygon(s, (92, 100, 108), [(bx, by), (bx + 46, by), (bx + 12, by - 74),
                                                    (bx - 22, by - 74)])
            pygame.draw.polygon(s, (54, 61, 69), [(bx, by), (bx + 46, by), (bx + 12, by - 74),
                                                  (bx - 22, by - 74)], 2)
        for i, (px, vest) in enumerate(((640, (232, 190, 52)), (700, (70, 190, 110)),
                                        (980, (232, 190, 52)))):
            x, y = int(px - path), int(DECK_Y + 24 + drop)
            if -20 < x < W + 20:
                wave = math.sin(t * .006 + i) * 5 if t < RUN_T + 500 else -9
                pygame.draw.line(s, (34, 40, 50), (x - 2, y - 11), (x - 3, y), 3)
                pygame.draw.line(s, (34, 40, 50), (x + 2, y - 11), (x + 3, y), 3)
                pygame.draw.rect(s, vest, (x - 4, y - 24, 9, 14), border_radius=2)
                pygame.draw.line(s, vest, (x + 4, y - 22), (x + 12, y - 22 + wave), 3)
                pygame.draw.circle(s, ui.mix(vest, (255, 255, 255), .3), (x, y - 28), 4)

    def _smoke(self, t, dt, x, y, meta, run, path, drop):
        """Пар катапульты, дым выхлопа и пыль из-под колёс."""
        s, rng = self.screen, self.rng
        on_ground = run < 1
        if on_ground and t > 700 and len(self.smoke) < 60:
            nx, ny = meta["nozzle"]
            if self.mode and rng.random() < .8:
                self.smoke.append([path + x + rng.uniform(-70, 60), WHEEL_Y - 3, rng.uniform(16, 30), 0.0,
                                   rng.uniform(700, 1300), .26])
            elif not self.props and rng.random() < .35 + .4 * run:
                self.smoke.append([path + x + nx - 24, y + ny + rng.uniform(-4, 8),
                                   rng.uniform(9, 15), 0.0, rng.uniform(500, 1000), .16])
        keep = []
        for p in self.smoke:
            p[3] += dt
            k = p[3] / p[4]
            if k >= 1:
                continue
            p[1] -= dt * .018
            r = p[2] * (1 + 2.2 * k)
            px, py = p[0] - path, p[1] + drop
            if px > -r:
                g = _glow(int(r) // 3 * 3 + 3, (190, 198, 206), round(p[5] * (1 - k), 2))
                s.blit(g, g.get_rect(center=(int(px), int(py))), special_flags=pygame.BLEND_RGB_ADD)
                keep.append(p)
        self.smoke = keep

    def _hud(self, t, run, fly):
        c = ui.Canvas(self.screen)
        c.fill((0, 0, W, 40), (4, 7, 12), 205)          # киношные поля
        c.fill((0, H - 40, W, 40), (4, 7, 12), 205)
        c.text(self.title, 17, ui.TEXT, (28, 20), "midleft", "title")
        c.text(self.spec["name"], 16, ui.AMBER, (W - 28, 20), "midright", "bold")
        if fly > 0:
            stage = "ШАССИ УБРАНЫ · КУРС НА СЕКТОР 1" if t > LIFT_T + 750 else "ОТРЫВ"
        elif run > 0:
            stage = "ПОЛНЫЙ ГАЗ" if self.props else "ФОРСАЖ"
        else:
            stage = ("КАТАПУЛЬТА ГОТОВА" if t > 1000 else "ПАР В КАТАПУЛЬТУ") if self.mode else \
                ("ВОРОТА ОТКРЫТЫ" if t > 1400 else "ОТКРЫТИЕ ВОРОТ")
        c.text(stage, 15, ui.TEXT, (28, H - 20), "midleft", "semi")
        speed = int(290 * run ** 1.3 + 330 * ui.ease(fly))
        c.text(f"{speed} км/ч", 18, ui.AMBER, (W / 2 - 14, H - 20), "midright", "bold")
        c.text(f"{int(900 * fly ** 1.5)} м", 18, ui.CYAN, (W / 2 + 14, H - 20), "midleft", "bold")
        c.text("Пробел — пропустить", 14, ui.MUTED, (W - 28, H - 20), "midright")
        dark = max(1 - t / 420.0, (t - self.DURATION + 320) / 320.0)
        if dark > 0:
            c.fill((0, 0, W, H), (4, 7, 12), int(255 * _clamp(dark)))


__all__ = ["TakeoffSequence"]
