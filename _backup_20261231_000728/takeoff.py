# -*- coding: utf-8 -*-
"""Кинематографичные заставки взлёта: ангар или авианосец.

Не использует внешних ассетов. Самолёт строится тем же профилем, что и в
игре, но заставка не меняет саму модель/спрайт истребителя — только камера,
свет, перспектива, пар, дым и скорость вокруг него.
"""

from __future__ import annotations

import math
import random

import pygame

from side_view import build_side_plane
from heli_view import build_side_heli, draw_heli_rotors

TAU = math.pi * 2.0
W, H = 1200, 600

_FONTS: dict = {}


def _font(size, bold=False):
    key = (int(size), bool(bold))
    if key not in _FONTS:
        if not pygame.font.get_init():
            pygame.font.init()
        path = None
        for name in ("DejaVu Sans", "Liberation Sans", "Segoe UI",
                     "Trebuchet MS", "Verdana", "Arial"):
            try:
                path = pygame.font.match_font(name, bold=bold)
            except Exception:
                path = None
            if path:
                break
        try:
            _FONTS[key] = (pygame.font.Font(path, int(size)) if path
                           else pygame.font.SysFont(None, int(size), bold=bold))
        except Exception:
            _FONTS[key] = pygame.font.SysFont(None, int(size), bold=bold)
    return _FONTS[key]


def _text(target, text, size, color, pos, anchor="center", bold=False,
          shadow=None):
    surf = _font(size, bold).render(str(text), True, color)
    rect = surf.get_rect(**{anchor: pos})
    if shadow is not None:
        target.blit(_font(size, bold).render(str(text), True, shadow),
                    rect.move(2, 2))
    target.blit(surf, rect)
    return rect


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def _lerp(a, b, t):
    return a + (b - a) * _clamp(t, 0.0, 1.0)


def _ease(t):
    t = _clamp(t, 0.0, 1.0)
    return 1.0 - (1.0 - t) ** 3


def _mix(c1, c2, t):
    t = _clamp(t, 0.0, 1.0)
    return (int(c1[0] + (c2[0] - c1[0]) * t),
            int(c1[1] + (c2[1] - c1[1]) * t),
            int(c1[2] + (c2[2] - c1[2]) * t))


_GLOW_CACHE = {}


def _glow(radius, color, alpha=90):
    radius = max(2, int(radius))
    key = (radius, tuple(color[:3]), int(alpha))
    cached = _GLOW_CACHE.get(key)
    if cached is not None:
        return cached
    surf = pygame.Surface((radius * 2, radius * 2), pygame.SRCALPHA)
    for r in range(radius, 0, -1):
        k = r / radius
        a = int(alpha * (1.0 - k) ** 1.7)
        if a > 0:
            pygame.draw.circle(surf, (*color[:3], a), (radius, radius), r)
    _GLOW_CACHE[key] = surf
    return surf


def _vgrad(surface, rect, top, bottom, alpha=255):
    x, y, w, h = rect
    if w <= 0 or h <= 0:
        return
    sub = pygame.Surface((max(1, w), max(1, h)), pygame.SRCALPHA)
    for i in range(max(1, h)):
        c = _mix(top, bottom, i / max(1, h - 1))
        pygame.draw.line(sub, (*c, alpha), (0, i), (w, i))
    surface.blit(sub, (x, y))


class TakeoffSequence:
    """Короткая интерактивная сцена взлёта (около 8 секунд)."""

    DURATION = 8200.0

    def __init__(self, screen, plane_spec, mode=0, audio=None, clock=None):
        self.screen = screen
        self.spec = plane_spec
        self.mode = 1 if int(mode) == 1 else 0   # 0 — ангар, 1 — авианосец
        self.audio = audio
        self.clock = clock or pygame.time.Clock()
        self.elapsed = 0.0
        self.done = False

        self.is_heli = bool(plane_spec.get("heli"))
        if self.is_heli:
            gear_w, fly_w = 290, 270
            self.jet_gear, self.meta_gear = build_side_heli(
                plane_spec, gear_w, gear=True)
            self.jet_fly, self.meta_fly = build_side_heli(
                plane_spec, fly_w, gear=False)
        else:
            # истребитель стал чуть компактнее
            self.jet_gear, self.meta_gear = build_side_plane(
                plane_spec, 300, gear=True)
            self.jet_fly, self.meta_fly = build_side_plane(
                plane_spec, 280, gear=False)
        self._rot_cache = {}

        self.rng = random.Random(202604)
        self.clouds = []
        self.streams = []
        self._make_clouds()
        self._cues = set()

        self.sky_patch = pygame.Surface((300, 282), pygame.SRCALPHA)
        _vgrad(self.sky_patch, (0, 0, 300, 282), (40, 118, 205),
               (205, 230, 242))

        if self.is_heli:
            self.title = "ВЗЛЁТ ВЕРТОЛЁТА"
            self.subtitle = (
                "ПАЛУБНЫЙ ВЕРТОЛЁТ · ВЗЛЁТ С ПАЛУБЫ" if self.mode
                else "ВИСЕНИЕ И НАБОР ВЫСОТЫ · СЕКТОР 1")
            self.mode_color = tuple(plane_spec.get("accent", (255, 198, 92)))
        else:
            self.title = ("ВЗЛЁТ С АВИАНОСЦА" if self.mode
                          else "ВЗЛЁТ ИЗ АНГАРА")
            self.subtitle = ("ПАЛУБНЫЙ ИСТРЕБИТЕЛЬ · КАТАПУЛЬТА" if self.mode
                             else "БОЕВОЙ ВЫЛЕТ · СЕКТОР 1")
            self.mode_color = ((255, 198, 92) if self.mode == 0
                               else (120, 210, 255))

    # ------------------------------------------------------------------
    #  ресурсы
    # ------------------------------------------------------------------

    def _make_clouds(self):
        for i in range(9):
            width = self.rng.randint(150, 330)
            height = self.rng.randint(38, 90)
            surf = pygame.Surface((width, height), pygame.SRCALPHA)
            for _ in range(self.rng.randint(7, 13)):
                cx = self.rng.randint(width // 5, width * 4 // 5)
                cy = self.rng.randint(height // 3, height * 2 // 3)
                rx = self.rng.randint(width // 6, width // 3)
                ry = self.rng.randint(height // 4, height // 2)
                a = self.rng.randint(45, 95)
                pygame.draw.ellipse(surf, (238, 245, 255, a),
                                    (cx - rx, cy - ry, rx * 2, ry * 2))
            self.clouds.append({
                "surf": surf,
                "x": self.rng.uniform(-200, W + 200),
                "y": self.rng.uniform(30, H - 200),
                "speed": self.rng.uniform(0.15, 0.85),
                "depth": self.rng.uniform(0.35, 1.0),
            })
        for _ in range(26):
            self.streams.append([
                self.rng.uniform(0, W),
                self.rng.uniform(0, H),
                self.rng.uniform(0.4, 1.4),
            ])

    def _rotated_jet(self, angle):
        key = int(round(angle / 2.0)) * 2
        surf = self._rot_cache.get(key)
        if surf is None:
            surf = pygame.transform.rotozoom(self.jet_fly, -key, 1.0)
            self._rot_cache[key] = surf
        return surf

    # ------------------------------------------------------------------
    #  запуск
    # ------------------------------------------------------------------

    def run(self):
        self._play_music()
        if self.audio:
            self.audio.play("engine_start", volume=0.8)
        while not self.done:
            dt = min(50.0, float(self.clock.tick(60)))
            self.elapsed += dt
            if self.elapsed >= self.DURATION:
                self.done = True
                break
            self._cue_sounds()
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return "quit"
                if event.type == pygame.KEYDOWN:
                    if event.key in (pygame.K_SPACE, pygame.K_RETURN,
                                     pygame.K_KP_ENTER, pygame.K_ESCAPE):
                        if self.elapsed > 380:
                            self.done = True
                if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    if self.elapsed > 380:
                        self.done = True
            if self.done:
                break
            self.draw_frame(self.elapsed)
            pygame.display.flip()
        return "done"

    def _play_music(self):
        if not self.audio:
            return
        try:
            self.audio.play_music("launch", loop=False, fade_ms=350)
        except Exception:
            pass

    def _cue_sounds(self):
        if not self.audio:
            return
        cues = (
            ("door", 320.0),
            ("catapult", 1350.0 if self.mode else 1750.0),
            ("whoosh", 2700.0),
            ("whoosh", 3150.0),
            ("pickup", 6900.0),
        )
        for name, when in cues:
            key = (name, when)
            if self.elapsed >= when and key not in self._cues:
                self._cues.add(key)
                self.audio.play(name, volume=0.7)

    # ------------------------------------------------------------------
    #  кадр
    # ------------------------------------------------------------------

    def draw_frame(self, t):
        if t < 3000.0:
            if self.mode:
                self._draw_carrier(t)
            else:
                self._draw_hangar(t)
            # перед переходом в небо — световая вспышка
            if t > 2680.0:
                a = int(255 * _clamp((t - 2680.0) / 320.0, 0, 1))
                flash = pygame.Surface((W, H), pygame.SRCALPHA)
                flash.fill((240, 248, 255, a))
                self.screen.blit(flash, (0, 0))
        else:
            self._draw_airborne(t)
            if t < 3450.0:
                a = int(210 * _clamp((3450.0 - t) / 450.0, 0, 1))
                flash = pygame.Surface((W, H), pygame.SRCALPHA)
                flash.fill((245, 250, 255, a))
                self.screen.blit(flash, (0, 0))

        self._draw_hud(t)

    # ---------------- АНГАР ----------------

    def _draw_hangar(self, t):
        s = self.screen
        s.fill((7, 10, 14))

        # стены и потолок
        _vgrad(s, (0, 0, W, 430), (16, 22, 30), (7, 10, 14))
        vp = (790, 345)
        # перспективные рёбра
        for i in range(-6, 15):
            xb = 80 + i * 95
            pygame.draw.line(s, (30, 38, 47), (xb, H), vp, 1)
        for i in range(-4, 9):
            xb = -300 + i * 210
            pygame.draw.line(s, (24, 31, 39), (xb, 0), vp, 1)
        # балки потолка
        for k in range(8):
            y = 40 + k * 34
            width = int(_lerp(1100, 190, k / 7.0))
            x0 = (W - width) // 2
            pygame.draw.line(s, (36, 44, 54), (x0, y), (x0 + width, y), 2)
            pygame.draw.line(s, (20, 27, 34), (x0, y + 4), (x0 + width, y + 4), 1)
        # пол
        pygame.draw.polygon(s, (21, 25, 30),
                            [(0, 402), (W, 402), (W, H), (0, H)])
        # бетонная разметка
        for k in range(13):
            depth = ((t * 0.00023 + k / 13.0) % 1.0)
            y = 402 + 198 * (depth ** 1.9)
            w_line = int(20 + 250 * depth)
            x = int(_lerp(vp[0] - 80, 380, depth))
            col = (150, 132, 58) if k % 2 else (96, 86, 48)
            pygame.draw.line(s, col, (x - w_line // 2, y),
                             (x + w_line // 2, y), max(1, int(1 + 3 * depth)))
        # боковые стены/стеллажи
        pygame.draw.polygon(s, (18, 23, 30), [(0, 0), (80, 0), (0, 600)])
        pygame.draw.polygon(s, (14, 19, 25), [(W, 0), (1120, 0), (W, 600)])
        for k in range(4):
            x = 26 + k * 22
            y = 120 + k * 90
            pygame.draw.rect(s, (32, 39, 47), (x, y, 48, 54), border_radius=3)
            pygame.draw.line(s, (60, 72, 84), (x, y), (x + 48, y), 2)
            pygame.draw.circle(s, (210, 180, 80), (x + 24, y + 12), 3)
        # ящики
        for x, y, w, h, c in ((120, 470, 92, 56, (44, 48, 42)),
                              (210, 485, 66, 42, (50, 54, 48)),
                              (980, 455, 110, 70, (40, 45, 42))):
            pygame.draw.rect(s, c, (x, y, w, h), border_radius=3)
            pygame.draw.rect(s, (70, 76, 68), (x, y, w, h), 1, border_radius=3)
            pygame.draw.line(s, (85, 90, 80), (x + 8, y + 12),
                             (x + w - 8, y + 12), 1)

        # ворота ангара
        door = pygame.Rect(842, 196, 300, 282)
        open_p = _ease(_clamp((t - 380.0) / 1250.0, 0, 1))
        # свет снаружи
        s.blit(self.sky_patch, door.topleft)
        pygame.draw.circle(s, (255, 246, 200), (door.x + 222, door.y + 84), 22)
        pygame.draw.circle(s, (255, 252, 230), (door.x + 222, door.y + 84), 12)
        # горизонт за воротами
        pygame.draw.rect(s, (96, 126, 120),
                         (door.x, door.y + 170, door.w, door.h - 170))
        pygame.draw.rect(s, (74, 86, 78),
                         (door.x, door.y + 196, door.w, door.h - 196))
        for i in range(5):
            x = door.x + 16 + i * 58
            pygame.draw.line(s, (160, 168, 150),
                             (x, door.bottom - 14), (x + 32, door.bottom - 14), 2)
        # створки
        half = door.w // 2
        shift = int(half * open_p)
        left_panel = pygame.Rect(door.x, door.y, half - shift, door.h)
        right_panel = pygame.Rect(door.x + half + shift, door.y,
                                  half - shift, door.h)
        for panel in (left_panel, right_panel):
            pygame.draw.rect(s, (39, 46, 54), panel)
            pygame.draw.rect(s, (82, 94, 104), panel, 2)
            for yy in range(panel.y + 18, panel.bottom, 34):
                pygame.draw.line(s, (54, 63, 72), (panel.x + 6, yy),
                                 (panel.right - 6, yy), 1)
        pygame.draw.rect(s, (126, 140, 150), door, 3)
        # предупреждающие полосы
        for i in range(10):
            x = door.x + i * 31
            pygame.draw.polygon(s, (230, 190, 54), [
                (x, door.bottom + 2), (x + 14, door.bottom + 2),
                (x + 4, door.bottom + 12), (x - 10, door.bottom + 12),
            ])
        # световой конус
        if open_p > 0.05:
            beam = pygame.Surface((W, H), pygame.SRCALPHA)
            a = int(50 * open_p)
            pygame.draw.polygon(beam, (255, 244, 205, a), [
                (door.x + 26, door.y + 40),
                (door.right - 26, door.y + 40),
                (door.right + 40, H), (door.x - 80, H),
            ])
            s.blit(beam, (0, 0))
        # лампы
        for x in (120, 330, 560, 760):
            pygame.draw.circle(s, (255, 232, 160), (x, 74), 7)
            s.blit(_glow(36, (255, 220, 130), 60), (x - 36, 38))
        # прожектор
        pygame.draw.rect(s, (30, 36, 43), (1044, 86, 54, 24), border_radius=3)
        pygame.draw.circle(s, (254, 232, 164), (1071, 108), 9)
        s.blit(_glow(60, (255, 230, 160), 45), (1011, 48))

        # самолёт
        speed_p = _ease(_clamp((t - 1450.0) / 1300.0, 0, 1))
        engine_p = _clamp((t - 850.0) / 800.0, 0, 1)
        shake = speed_p * 2.2
        sx = 322 + int(math.sin(t * 0.09) * shake)
        ground_y = 506
        cy = int(ground_y - self.meta_gear["ground"])
        # тень
        shadow = pygame.Surface((340, 26), pygame.SRCALPHA)
        pygame.draw.ellipse(shadow, (0, 0, 0, 120), shadow.get_rect())
        s.blit(shadow, (sx - 170, ground_y - 12))
        # сдвиг фона на разгоне
        # (фон уже содержит анимацию разметки; добавляем лёгкий наклон камеры)
        if not self.is_heli and engine_p > 0:
            nx, ny = self.meta_gear["nozzle"]
            self._draw_flame(s, sx + int(nx), cy + int(ny), 2.6 + 3.5 * engine_p,
                             t, (255, 156, 74), (255, 246, 190))
        jet_rect = self.jet_gear.get_rect(center=(sx, cy))
        s.blit(self.jet_gear, jet_rect)
        if self.is_heli:
            # винты раскручиваются по мере прогрева
            spin = 0.35 + 1.0 * engine_p
            draw_heli_rotors(s, (sx, cy), self.meta_gear, t, 0, 0,
                             speed=spin,
                             accent=self.spec.get("accent"))
            # пыль от несущего винта у земли
            if engine_p > 0.2:
                for i in range(4):
                    px = sx + int(math.sin(t * 0.01 + i * 1.7) * (60 + i * 16))
                    py = ground_y - 6 - (i % 2) * 5
                    rr = int(18 + 10 * engine_p + (i % 3) * 4)
                    s.blit(_glow(rr, (176, 164, 140), int(34 * engine_p)),
                           (px - rr, py - rr))
        # блики/навигационные огни
        blink = int(t / 300) % 2 == 0
        if blink:
            pygame.draw.circle(s, (255, 80, 70), (jet_rect.left + 38,
                                                   jet_rect.centery - 3), 3)
        # выхлопная волна жара (только у реактивного самолёта)
        if not self.is_heli and engine_p > 0.4:
            for i in range(3):
                px = jet_rect.left + 14 - i * 16
                py = jet_rect.centery + 8 + math.sin(t * 0.04 + i) * 3
                s.blit(_glow(16 + i * 4, (255, 180, 90), 18),
                       (px - 16, py - 16))

        _text(s, "ГЛАВНЫЕ ВОРОТА ОТКРЫТЫ" if open_p > 0.65
              else "ОТКРЫТИЕ ГЛАВНЫХ ВОРОТ", 13,
              (255, 214, 120) if open_p > 0.65 else (180, 194, 210),
              (door.centerx, door.y - 24), bold=True)
        if self.is_heli:
            status = ("ОБОРОТЫ 60% · РАСКРУТКА ВИНТА" if speed_p < 0.15
                      else "ОБОРОТЫ 100% · ОТРЫВ ОТ ЗЕМЛИ")
        else:
            status = ("ТЯГА 78% · ЗАКРЫЛКИ 15°" if speed_p < 0.15
                      else "ТЯГА 100% · ФОРСАЖ")
        _text(s, status, 12, (255, 208, 120), (sx, ground_y + 18))

    # ---------------- АВИАНОСЕЦ ----------------

    def _draw_carrier(self, t):
        s = self.screen
        # небо
        _vgrad(s, (0, 0, W, 440), (18, 54, 104), (152, 196, 228))
        # солнце
        pygame.draw.circle(s, (255, 246, 200), (986, 116), 24)
        s.blit(_glow(120, (255, 238, 180), 55), (866, -4))
        # море
        _vgrad(s, (0, 376, W, H - 376), (36, 104, 142), (10, 48, 80))
        for i in range(16):
            y = 392 + i * 13
            phase = t * 0.0018 + i
            for k in range(3):
                x = int((k * 380 + math.sin(phase + k) * 40 + i * 22) % W)
                pygame.draw.line(s, (160, 205, 226),
                                 (x, y), (x + 40 + i * 3, y), 1)
        # облака
        for cloud in self.clouds[:5]:
            cloud["x"] -= cloud["speed"] * 0.35
            if cloud["x"] < -cloud["surf"].get_width():
                cloud["x"] = W + 40
            s.blit(cloud["surf"], (int(cloud["x"]), int(cloud["y"])))

        # палуба авианосца (перспектива)
        deck_top = 412
        pygame.draw.polygon(s, (68, 72, 76), [
            (0, deck_top), (W, deck_top), (W, H), (0, H),
        ])
        pygame.draw.polygon(s, (83, 87, 91), [
            (0, deck_top), (W, deck_top), (W, deck_top + 24), (0, deck_top + 24),
        ])
        pygame.draw.line(s, (196, 200, 204), (0, deck_top), (W, deck_top), 3)
        # разметка палубы
        speed_p = _ease(_clamp((t - 650.0) / 1500.0, 0, 1))
        for i in range(18):
            x = int((i * 82 - (t * 0.16 * (0.25 + speed_p * 1.9))) % (W + 200) - 100)
            pygame.draw.line(s, (226, 220, 190), (x, deck_top + 18),
                             (x + 44, deck_top + 18), 3)
        # продольные направляющие
        pygame.draw.line(s, (120, 126, 130), (0, deck_top + 46), (W, deck_top + 46), 2)
        pygame.draw.line(s, (150, 156, 160), (0, deck_top + 130), (W, deck_top + 130), 1)
        # остров авианосца
        pygame.draw.polygon(s, (49, 56, 62), [
            (0, deck_top), (196, deck_top), (180, 280), (150, 252),
            (122, 260), (96, 300), (58, 320), (0, 310),
        ])
        pygame.draw.rect(s, (36, 42, 48), (34, 246, 122, 86))
        pygame.draw.rect(s, (62, 70, 78), (26, 238, 138, 12))
        pygame.draw.line(s, (200, 206, 210), (96, 244), (96, 130), 3)
        pygame.draw.circle(s, (180, 220, 240), (96, 126), 5)
        pygame.draw.line(s, (90, 100, 110), (44, 280), (150, 280), 1)
        for y in (296, 312):
            pygame.draw.line(s, (92, 102, 112), (52, y), (142, y), 1)
        _text(s, "CVN-80", 11, (210, 218, 226), (84, 354), bold=True)
        # ограждение палубы справа
        for x in range(0, W, 46):
            pygame.draw.line(s, (90, 96, 100), (x, deck_top - 10), (x, deck_top), 2)
        pygame.draw.line(s, (120, 126, 130), (0, deck_top - 10), (W, deck_top - 10), 2)

        # паровая завеса и катапульта
        launch_p = _ease(_clamp((t - 1100.0) / 1150.0, 0, 1))
        if t > 780:
            for i in range(12):
                px = 214 + i * 18 + math.sin(t * 0.004 + i) * 10
                py = deck_top - 6 - (i % 4) * 10 - launch_p * 34
                radius = max(5, int(8 + launch_p * 16 + (i % 3) * 3))
                puff = _glow(radius, (238, 244, 250), 55)
                s.blit(puff, (int(px - radius), int(py - radius)))
        # катапультная дорожка
        pygame.draw.line(s, (190, 194, 198), (120, deck_top + 36), (900, deck_top + 36), 2)
        for i in range(12):
            x = 140 + i * 62 - int(t * 0.25 * (0.2 + launch_p * 2.4)) % 62
            pygame.draw.line(s, (255, 198, 70), (x, deck_top + 34),
                             (x + 18, deck_top + 34), 2)

        # самолёт
        sx = 292 + int(launch_p * 260)
        ground_y = 478
        cy = int(ground_y - self.meta_gear["ground"])
        vib = launch_p * 3.0
        sx += int(math.sin(t * 0.16) * vib)
        cy += int(math.cos(t * 0.19) * vib * 0.45)
        shadow = pygame.Surface((340, 24), pygame.SRCALPHA)
        pygame.draw.ellipse(shadow, (0, 0, 0, 125), shadow.get_rect())
        s.blit(shadow, (sx - 170, ground_y - 10))
        engine = 0.65 + launch_p * 1.3
        if not self.is_heli:
            nx, ny = self.meta_gear["nozzle"]
            self._draw_flame(s, sx + int(nx), cy + int(ny), 2.6 + 3.0 * engine,
                             t, (255, 150, 68), (255, 246, 190))
        s.blit(self.jet_gear, self.jet_gear.get_rect(center=(sx, cy)))
        if self.is_heli:
            draw_heli_rotors(s, (sx, cy), self.meta_gear, t, 0, 0,
                             speed=0.7 + launch_p * 0.8,
                             accent=self.spec.get("accent"))
        # пар из катапульты у шасси
        if launch_p > 0.08:
            for i in range(6):
                px = sx - 70 + i * 22
                py = ground_y - 12 - i * 5
                radius = 12 + i * 2
                puff = _glow(radius, (235, 242, 248), 40)
                s.blit(puff, (int(px - radius), int(py - radius)))

        # персонал палубы (маленькие силуэты в жилетах)
        for x, vest in ((742, (240, 200, 60)), (790, (80, 220, 120)),
                        (690, (240, 200, 60))):
            pygame.draw.circle(s, (180, 160, 140), (x, deck_top - 18), 5)
            pygame.draw.rect(s, vest, (x - 5, deck_top - 12, 10, 12),
                             border_radius=2)
            pygame.draw.line(s, (40, 44, 50), (x - 4, deck_top),
                             (x - 4, deck_top + 12), 2)
            pygame.draw.line(s, (40, 44, 50), (x + 4, deck_top),
                             (x + 4, deck_top + 12), 2)

        if self.is_heli:
            status = ("ВИНТ РАСКРУЧЕН · ВЗЛЁТ С ПАЛУБЫ" if t < 1100
                      else "ОТРЫВ ОТ ПАЛУБЫ · НАБОР ВЫСОТЫ")
        else:
            status = ("КАТАПУЛЬТА ГОТОВА" if t < 1100
                      else "ПОЛНЫЙ ХОД · ПАЛУБА СВОБОДНА")
        _text(s, status, 13, (255, 214, 120), (sx, ground_y + 20), bold=True)
        _text(s, "УПРАВЛЕНИЕ ВЗЛЁТОМ · CVN-80", 11, (200, 220, 235),
              (1050, deck_top + 20), anchor="topright", bold=True)

    # ---------------- В ВОЗДУХЕ ----------------

    def _draw_airborne(self, t):
        s = self.screen
        # небо
        _vgrad(s, (0, 0, W, 470), (18, 62, 126), (170, 214, 244))
        # солнце и блики
        sun = (930, 120)
        s.blit(_glow(170, (255, 238, 190), 70), (sun[0] - 170, sun[1] - 170))
        pygame.draw.circle(s, (255, 250, 220), sun, 30)
        pygame.draw.circle(s, (255, 255, 245), sun, 19)
        # облака с параллаксом
        for cloud in self.clouds:
            cloud["x"] -= cloud["speed"] * (1.0 + cloud["depth"] * 2.2)
            if cloud["x"] + cloud["surf"].get_width() < -40:
                cloud["x"] = W + self.rng.randint(20, 280)
                cloud["y"] = self.rng.uniform(30, H - 200)
            s.blit(cloud["surf"], (int(cloud["x"]), int(cloud["y"])))
        # море
        _vgrad(s, (0, 468, W, H - 468), (28, 98, 144), (8, 42, 74))
        for i in range(18):
            y = 480 + i * 7
            phase = t * 0.003 + i
            x = int((math.sin(phase) * 120 + i * 50) % W)
            pygame.draw.line(s, (155, 202, 226), (x, y), (x + 32 + i * 2, y), 1)
        pygame.draw.line(s, (206, 228, 242), (0, 468), (W, 468), 2)

        # скорость
        fly_p = _clamp((t - 3000.0) / 4300.0, 0, 1)
        for sx0, sy0, depth in self.streams:
            x = (sx0 - t * (0.5 + depth * 2.6)) % (W + 200) - 100
            ln = 20 + depth * 70 + fly_p * 80
            a = int(40 + 120 * fly_p)
            col = (230, 245, 255, a)
            line = pygame.Surface((int(ln), 2), pygame.SRCALPHA)
            line.fill(col)
            s.blit(line, (x, sy0))

        # самолёт/вертолёт: подъём и лёгкий крен
        progress = _ease(fly_p)
        cx = int(_lerp(380, 560, progress))
        cy = int(_lerp(420, 236, progress) + math.sin(t * 0.004) * 4)
        if self.is_heli:
            # вертолёт взлетает почти без тангажа, с лёгким покачиванием
            angle = math.sin(t * 0.0022) * 2.5
            surf = self.jet_fly
        else:
            angle = _lerp(-13.0, -5.0, progress)
            surf = self._rotated_jet(angle)
        rect = surf.get_rect(center=(cx, cy))
        if self.is_heli:
            # нисходящий поток от винта: пыль/брызги и лёгкая дымка
            for i in range(10):
                px = rect.centerx + int(math.sin(t * 0.006 + i * 0.9) * 56)
                py = rect.bottom + 6 + (i % 4) * 12 + int((t * 0.03 + i * 9) % 24)
                rr = 8 + (i % 3) * 4
                s.blit(_glow(rr, (226, 238, 250), 26),
                       (px - rr, py - rr))
            s.blit(surf, rect)
            draw_heli_rotors(s, (cx, cy), self.meta_fly, t, 0, 0,
                             speed=1.2, accent=self.spec.get("accent"))
        else:
            # конденсационный след
            trail_start = rect.left + 30
            for i in range(18):
                px = trail_start - i * 24
                py = cy + 16 - i * 1.8 + math.sin(t * 0.006 + i * 0.7) * 3
                alpha = max(0, 70 - i * 4)
                puff = _glow(8 + i // 2, (240, 246, 255), alpha)
                s.blit(puff, (int(px - 10), int(py - 10)))
            # форсаж
            nx, ny = self.meta_fly["nozzle"]
            th = math.radians(-angle)
            fx = nx * math.cos(th) + ny * math.sin(th)
            fy = -nx * math.sin(th) + ny * math.cos(th)
            self._draw_flame(s, int(cx + fx), int(cy + fy),
                             5.0 + 2.0 * math.sin(t * 0.03),
                             t, (255, 156, 70), (255, 248, 205))
            s.blit(surf, rect)
            # блик на фонаре
            pygame.draw.arc(s, (240, 252, 255), rect.inflate(-140, -36),
                            0.4, 1.6, 2)

        # подпись «ВЗЛЁТ ВЫПОЛНЕН» к концу
        if t > 6100:
            a = int(255 * _clamp((t - 6100) / 550, 0, 1))
            title = _font(28, True).render("ВЗЛЁТ ВЫПОЛНЕН · КУРС НА СЕКТОР 1",
                                           True, (255, 232, 160))
            shadow = _font(28, True).render("ВЗЛЁТ ВЫПОЛНЕН · КУРС НА СЕКТОР 1",
                                            True, (10, 22, 38))
            surf_a = title.copy()
            surf_a.set_alpha(a)
            sh_a = shadow.copy()
            sh_a.set_alpha(a // 2)
            r = surf_a.get_rect(center=(W // 2, 150))
            s.blit(sh_a, r.move(2, 2))
            s.blit(surf_a, r)

    # ---------------- HUD ----------------

    def _draw_hud(self, t):
        s = self.screen
        # верхняя плашка
        panel = pygame.Surface((W - 60, 74), pygame.SRCALPHA)
        pygame.draw.rect(panel, (6, 14, 26, 170), panel.get_rect(),
                         border_radius=12)
        pygame.draw.rect(panel, (*self.mode_color, 90), panel.get_rect(), 1,
                         border_radius=12)
        s.blit(panel, (30, 22))
        _text(s, self.title, 18, self.mode_color, (48, 38),
              anchor="topleft", bold=True)
        _text(s, self.subtitle, 12, (160, 186, 210), (48, 62),
              anchor="topleft")
        _text(s, "ВЫСОТА", 11, (140, 170, 196), (W - 400, 36),
              anchor="topleft")
        _text(s, "СКОРОСТЬ", 11, (140, 170, 196), (W - 240, 36),
              anchor="topleft")

        progress = _clamp(t / self.DURATION, 0, 1)
        alt = int(_clamp((t - 2800.0) / 5400.0, 0, 1) * 4200)
        if self.is_heli:
            max_spd = 300.0
            spd = int(_clamp(t / 3000.0, 0, 1) * 90
                      + _clamp((t - 3000.0) / 5200.0, 0, 1) * 210)
        else:
            max_spd = 920.0
            spd = int(_clamp(t / 3000.0, 0, 1) * 300
                      + _clamp((t - 3000.0) / 5200.0, 0, 1) * 620)
        _text(s, f"{alt:,} М".replace(",", " "), 22, (225, 240, 255),
              (W - 400, 52), anchor="topleft", bold=True)
        _text(s, f"{spd} КМ/Ч", 22, (255, 232, 170),
              (W - 240, 52), anchor="topleft", bold=True)
        # полоски
        for x, y, w, ratio, col in (
            (W - 400, 80, 130, _clamp(t / self.DURATION, 0, 1), self.mode_color),
            (W - 240, 80, 130, _clamp(spd / max_spd, 0, 1), (255, 206, 110)),
        ):
            pygame.draw.rect(s, (16, 28, 44), (x, y, w, 5), border_radius=3)
            pygame.draw.rect(s, col, (x, y, int(w * ratio), 5), border_radius=3)

        # нижний прогресс и подсказка
        bar_x, bar_y, bar_w = 260, H - 34, W - 520
        pygame.draw.rect(s, (10, 20, 34), (bar_x, bar_y, bar_w, 6),
                         border_radius=3)
        pygame.draw.rect(s, self.mode_color,
                         (bar_x, bar_y, int(bar_w * progress), 6),
                         border_radius=3)
        pygame.draw.rect(s, (140, 170, 200), (bar_x, bar_y, bar_w, 6), 1,
                         border_radius=3)
        _text(s, "SPACE / ENTER — ПРОПУСТИТЬ", 12, (200, 216, 232),
              (W // 2, H - 52))
        # рамки-уголки
        for x, y, sx, sy in ((18, 18, 1, 1), (W - 18, 18, -1, 1),
                             (18, H - 18, 1, -1), (W - 18, H - 18, -1, -1)):
            pygame.draw.line(s, (*self.mode_color, 150), (x, y), (x + 26 * sx, y), 2)
            pygame.draw.line(s, (*self.mode_color, 150), (x, y), (x, y + 22 * sy), 2)

    # ---------------- эффекты ----------------

    def _draw_flame(self, screen, x, y, size, t, outer, inner):
        flicker = 0.8 + 0.2 * math.sin(t * 0.055) + 0.08 * math.sin(t * 0.17)
        length = max(8, int(26 * size * 0.5 * flicker))
        width = max(4, int(8 * size * 0.5))
        px = int(x - length)
        py = int(y)
        surf = pygame.Surface((length + 16, width * 3), pygame.SRCALPHA)
        cx = length + 8
        cy = width * 3 // 2
        for i in range(6):
            k = i / 6.0
            a = int(150 * (1.0 - k) + 40)
            r = int(width * (1.0 - k * 0.6))
            pygame.draw.ellipse(surf, (*outer, a),
                                (int(cx - length * (1.0 - k * 0.35)) - r,
                                 cy - r, r * 2, r * 2))
        pygame.draw.ellipse(surf, (*inner, 220),
                            (cx - length // 2 - width // 2, cy - width // 3,
                             width, max(2, width // 1.5)))
        screen.blit(surf, (px - 8, py - width * 3 // 2))
        glow = _glow(max(10, int(size * 7)), outer, 45)
        screen.blit(glow, (int(x - glow.get_width() / 2),
                           int(y - glow.get_height() / 2)))


__all__ = ["TakeoffSequence"]
