# -*- coding: utf-8 -*-
"""Главное меню и ангар: страны → дерево истребителей → карточка → «В БОЙ».

Модуль не импортирует jet.py: всё нужное приходит в объекте api, поэтому
меню работает и при запуске main.py, и при запуске jet.py.

Интерфейс «немедленный»: каждая страница каждый кадр сама объявляет свои
кнопки через self.hit(), поэтому область нажатия всегда совпадает с тем,
что нарисовано, а стрелки клавиатуры находят соседнюю кнопку по экрану.
"""

from __future__ import annotations

import math

import pygame

import aircraft_db as db
import flags
import fx3d
import jet_models as jm
import sprites3d
import ui_kit as ui
import world3d
from hud import Hud, num
from ui_kit import AMBER, CYAN, GREEN, LINE, MUTED, STEEL, TEXT, H, W

LIGHT_SUNSET = dict(sun=(.62, .30, .72), sun_col=(2.0, 1.22, .74), sky=(.56, .36, .40),
                    gnd=(.24, .14, .12))
LIGHT_STUDIO = dict(sun=(.30, .70, .65), sun_col=(1.55, 1.50, 1.42), sky=(.42, .50, .62),
                    gnd=(.16, .18, .22))
HD = (1800, 900)
LAUNCH = ("ИЗ АНГАРА", "С АВИАНОСЦА")
DIFF_NOTE = {1: "враги стреляют реже", 2: "сбалансированный бой", 3: "плотный огонь, умные враги"}


class Hangar:
    def __init__(self, screen, save_data, audio, api, page="main"):
        self.api = api
        self.audio = audio
        self.save_data = save_data
        g = save_data.get
        self.plane_index = int(g("plane", 0)) % len(api.PLANES)
        self.weapon_index = int(g("weapon", 0)) % len(api.WEAPONS)
        self.missile_index = int(g("missile", 0)) % len(api.MISSILES)
        self.launch_mode = 1 if int(g("launch_mode", 0)) == 1 else 0
        self.difficulty = max(1, min(3, int(g("difficulty", 1))))
        self.fullscreen = bool(g("fullscreen", True))
        self.music_enabled = bool(g("music", True))
        self.sfx_enabled = bool(g("sfx", True))
        self.music_vol = max(0.0, min(1.0, float(g("music_vol", .55))))
        self.sfx_vol = max(0.0, min(1.0, float(g("sfx_vol", .65))))
        self.gpu_particles = bool(g("gpu_particles", True))
        self.world_enabled = bool(g("world3d", True))
        self.shake_enabled = bool(g("shake", True))
        if audio is not None:
            audio.music_enabled = self.music_enabled
            audio.sfx_enabled = self.sfx_enabled
            if hasattr(audio, "set_music_volume"):
                audio.set_music_volume(self.music_vol)
                audio.set_sfx_volume(self.sfx_vol)

        self.clock = pygame.time.Clock()
        self.time = 0.0
        self.page_time = 0.0
        self.page = page
        self.country = self.row()["country"]
        self.smooth = ui.Smooth()
        self.hits = []               # (id, rect, action) последнего кадра
        self.focus = None
        self.pressed = None
        self.keys_mode = False       # выбор стрелками, а не мышью
        self.mouse = (-1, -1)
        self.snapshot = None
        self.fade = 0.0
        self.leaving = None          # (результат, прошедшее время)
        self.result = None
        self.done = False
        self.cursor = None
        # просмотр модели
        self.yaw, self.tilt, self.zoom = -32.0, 13.0, 1.0
        self.spin = 0.0
        self.idle = 9999.0
        self.drag = None
        self.slider = None
        self.gear = False
        self.thumbs = {}
        self.backdrop = None
        self.screen = screen
        self.hd = False
        self.k = 1.0
        self.use_hd()

    # ------------------------------------------------- экран и холст ---

    def use_hd(self):
        """На большом мониторе меню рисуется крупнее — текст остаётся чётким."""
        want = False
        if self.fullscreen and pygame.display.get_driver() != "dummy":
            try:
                want = pygame.display.get_desktop_sizes()[0][0] >= HD[0]
            except (pygame.error, IndexError, AttributeError):
                want = False
        size = HD if want else self.api.SIZE
        if self.screen.get_size() != size:
            self.screen = self.api.create_display(self.fullscreen, size)
        self.k = self.screen.get_width() / W
        self.hd = want
        self.thumbs.clear()
        self.backdrop = None
        self.snapshot = None

    def restore_display(self):
        if self.screen.get_size() != self.api.SIZE:
            size = self.screen.get_size()
            self.screen = self.api.create_display(self.fullscreen, self.api.SIZE)
            world3d.release_world(size)

    # ------------------------------------------------------ состояние ---

    def spec(self):
        return self.api.PLANES[self.plane_index]

    def row(self, index=None):
        spec = self.api.PLANES[self.plane_index if index is None else index]
        return db.BY_ID[spec["id"]]

    def save_settings(self):
        d = self.save_data
        d.update(kind="plane", plane=self.plane_index, plane_id=self.spec()["id"],
                 difficulty=self.difficulty, weapon=self.weapon_index,
                 missile=self.missile_index, launch_mode=self.launch_mode,
                 music=self.music_enabled, sfx=self.sfx_enabled,
                 music_vol=round(self.music_vol, 3), sfx_vol=round(self.sfx_vol, 3),
                 gpu_particles=self.gpu_particles, world3d=self.world_enabled,
                 shake=self.shake_enabled, fullscreen=self.fullscreen)
        d.pop("heli", None)
        self.api.write_save(d)

    def click(self):
        if self.audio is not None:
            self.audio.play("click", volume=.7)

    def go(self, page):
        if page == self.page:
            return
        self.snapshot = self.screen.copy()
        self.fade = 1.0
        self.page = page
        self.page_time = 0.0
        self.focus = None
        self.hits = []
        if page == "card":
            self.yaw, self.tilt, self.zoom, self.spin, self.idle = -32.0, 13.0, 1.0, 0.0, 9999.0

    def back(self):
        target = {"countries": "main", "tree": "countries", "card": "tree"}.get(self.page, "main")
        if self.page == "main":
            self.leaving = [None, 0.0]
        else:
            self.go(target)

    def choose_country(self, cc):
        self.country = cc
        self.go("tree")

    def choose_plane(self, pid):
        self.plane_index = self.api.PLANE_INDEX[pid]
        self.country = self.row()["country"]
        self.save_settings()
        self.go("card")

    def step_plane(self, step):
        """Соседняя машина в дереве той же страны."""
        ids = [r["id"] for _, rows in db.tree(self.country) for r in rows]
        i = (ids.index(self.spec()["id"]) + step) % len(ids)
        self.plane_index = self.api.PLANE_INDEX[ids[i]]
        self.page_time = 200.0
        self.save_settings()

    def start(self):
        self.save_settings()
        self.leaving = [{
            "kind": "plane", "index": self.plane_index, "difficulty": self.difficulty,
            "weapon": self.weapon_index, "launch": self.launch_mode,
            "missile": self.missile_index}, 0.0]

    def toggle(self, name):
        setattr(self, name, not getattr(self, name))
        a = self.audio
        if name == "music_enabled" and a is not None:
            a.music_enabled = self.music_enabled
            if self.music_enabled:
                a.play_music("menu", loop=True, fade_ms=450)
            else:
                a.stop_music(300)
        elif name == "sfx_enabled" and a is not None:
            a.set_sfx_enabled(self.sfx_enabled)
        elif name == "fullscreen":
            self.screen = self.api.create_display(self.fullscreen, self.api.SIZE)
            self.use_hd()
        self.save_settings()

    def cycle(self, name, step):
        if name == "missile":
            order = self.api.MISSILE_ORDER
            self.missile_index = order[(order.index(self.missile_index) + step) % len(order)]
        elif name == "weapon":
            self.weapon_index = (self.weapon_index + step) % len(self.api.WEAPONS)
        elif name == "launch":
            self.launch_mode = 1 - self.launch_mode
        else:
            self.difficulty = (self.difficulty - 1 + step) % 3 + 1
        self.save_settings()

    # -------------------------------------------------- элементы ввода ---

    def hit(self, key, rect, action, dt=16.0):
        """Регистрирует кнопку; возвращает плавные (hover, press)."""
        rect = pygame.Rect(rect)
        self.hits.append((key, rect, action))
        hov = self.smooth.to(key, 1.0 if self.focus == key else 0.0, self.dt, 13)
        prs = self.smooth.to(key + "!", 1.0 if self.pressed == key else 0.0, self.dt, 24)
        return hov, prs

    def btn(self, c, key, rect, label, action, **kw):
        hov, prs = self.hit(key, rect, action)
        ui.button(c, rect, label, hov, prs, **kw)

    def move_focus(self, dx, dy):
        self.keys_mode = True
        cur = next((r for k, r, _ in self.hits if k == self.focus), None)
        if cur is None:
            self.focus = self.default_focus()
            return
        best, pick = 1e9, None
        for key, r, _ in self.hits:
            if key == self.focus:
                continue
            ax, ay = r.centerx - cur.centerx, r.centery - cur.centery
            along, across = (ax * dx, abs(ay)) if dx else (ay * dy, abs(ax))
            if along <= 4:
                continue
            cost = along + across * 2.4
            if cost < best:
                best, pick = cost, key
        if pick:
            self.focus = pick

    def default_focus(self):
        prefer = {"main": "play", "countries": "c:" + self.country,
                  "tree": "a:" + self.spec()["id"], "card": "fight"}.get(self.page, "back")
        keys = [k for k, _, _ in self.hits]
        if prefer in keys:
            return prefer
        return keys[0] if keys else None

    def handle(self, e):
        k = self.k
        if e.type == pygame.QUIT:
            self.leaving = [None, 999.0]
        elif e.type == pygame.KEYDOWN:
            if e.key == pygame.K_ESCAPE:
                self.click()
                self.back()
            elif e.key == pygame.K_F11:
                self.toggle("fullscreen")
            elif e.key == pygame.K_m:
                self.toggle("music_enabled")
            elif e.key == pygame.K_n:
                self.toggle("sfx_enabled")
            elif e.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                key = self.focus or self.default_focus()
                for name, _, action in self.hits:
                    if name == key:
                        self.click()
                        action()
                        break
            elif self.page == "card" and e.key in (pygame.K_q, pygame.K_e):
                self.click()
                self.step_plane(1 if e.key == pygame.K_e else -1)
            elif self.page == "card" and e.key == pygame.K_b:
                self.cycle("missile", 1)
            elif self.page == "card" and e.key == pygame.K_v:
                self.cycle("weapon", 1)
            else:
                d = {pygame.K_LEFT: (-1, 0), pygame.K_RIGHT: (1, 0), pygame.K_UP: (0, -1),
                     pygame.K_DOWN: (0, 1), pygame.K_a: (-1, 0), pygame.K_d: (1, 0),
                     pygame.K_w: (0, -1), pygame.K_s: (0, 1)}.get(e.key)
                if d:
                    self.move_focus(*d)
        elif e.type == pygame.MOUSEMOTION:
            self.mouse = (e.pos[0] / k, e.pos[1] / k)
            self.keys_mode = False
            if self.drag:
                self.yaw += e.rel[0] / k * .45
                self.tilt = max(-35.0, min(75.0, self.tilt + e.rel[1] / k * .35))
                self.spin = e.rel[0] / k * .45
                self.idle = 0.0
            elif self.slider:
                self.set_slider()
            else:
                self.focus = next((key for key, r, _ in reversed(self.hits)
                                   if r.collidepoint(self.mouse)), None)
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            self.mouse = (e.pos[0] / k, e.pos[1] / k)
            self.pressed = next((key for key, r, _ in reversed(self.hits)
                                 if r.collidepoint(self.mouse)), None)
            self.focus = self.pressed
            if self.pressed is None and self.page == "card" and VIEW.collidepoint(self.mouse):
                self.drag = True
            if self.pressed in ("music_vol", "sfx_vol"):
                self.slider = self.pressed
                self.set_slider()
        elif e.type == pygame.MOUSEBUTTONUP and e.button == 1:
            self.drag = None
            if self.slider:
                self.slider = None
                self.save_settings()
                self.click()
            pos = (e.pos[0] / k, e.pos[1] / k)
            key, self.pressed = self.pressed, None
            for name, r, action in reversed(self.hits):
                if name == key and r.collidepoint(pos):
                    self.click()
                    action()
                    break
        elif e.type == pygame.MOUSEWHEEL and self.page == "card":
            self.zoom = max(.7, min(2.6, self.zoom * 1.12 ** e.y))

    def set_slider(self):
        r = next((r for key, r, _ in self.hits if key == self.slider), None)
        if r is None:
            return
        v = max(0.0, min(1.0, (self.mouse[0] - r.x) / r.w))
        setattr(self, self.slider, v)
        if self.audio is not None:
            (self.audio.set_music_volume if self.slider == "music_vol"
             else self.audio.set_sfx_volume)(v)

    # ------------------------------------------------------ фоны ---

    def world_background(self):
        world = world3d.get_world(self.screen.get_size()) if self.world_enabled else None
        if world is not None:
            try:
                self.screen.blit(world.menu(self.time), (0, 0))
                return
            except Exception as exc:  # noqa: BLE001
                print("[hangar] 3D-фон недоступен:", exc)
                self.world_enabled = False
        sky = self.api.build_sky(3)
        if sky.get_size() != self.screen.get_size():
            sky = pygame.transform.smoothscale(sky.convert(), self.screen.get_size())
        self.screen.blit(sky, (0, 0))

    def studio(self):
        """Тёмный ангар: пол с отражением света, свет прожекторов на стене."""
        if self.backdrop is None:
            sw, sh = 240, 120
            small = pygame.Surface((sw, sh))
            hor = int(sh * .60)
            for y in range(sh):
                for x in range(sw):
                    nx = (x - sw * .32) / sw
                    if y < hor:
                        d = math.hypot(nx * 1.5, (y - hor * .62) / sh * 1.6)
                        v = math.exp(-d * d * 7.0)
                        col = ui.mix((9, 13, 19), (52, 68, 86), v)
                    else:
                        t = (y - hor) / (sh - hor)
                        d = math.hypot(nx * 1.7, (t - .22) * .9)
                        v = math.exp(-d * d * 5.0)
                        col = ui.mix((8, 11, 16), (62, 70, 80), v * .85)
                    small.set_at((x, y), col)
            big = pygame.transform.smoothscale(small, self.screen.get_size())
            c = ui.Canvas(big, self.k)
            # фермы стены и стыки плит пола — в перспективе от центра сцены
            for i in range(-9, 10):
                x = W * .32 + i * 92
                c.aaline((30, 40, 52), (x, 60), (x, H * .60))
                c.aaline((36, 44, 55), (x, H * .60), (W * .32 + i * 210, H))
            for t in (.0, .10, .26, .52, .9):
                y = H * (.60 + .40 * t)
                c.aaline((36, 44, 55), (0, y), (W, y))
            self.backdrop = big
        self.screen.blit(self.backdrop, (0, 0))

    def header(self, c, title, note=""):
        self.btn(c, "back", (16, 14, 118, 34), "‹  НАЗАД", self.back, size=15)
        c.text(title, 25, TEXT, (152, 31), "midleft", "title", shadow=2)
        if note:
            x = 152 + c.width(title, 25, "title") + 16
            c.text(note, 15, MUTED, (x, 33), "midleft")

    # ------------------------------------------------- модель на экране ---

    def model(self, pid, gear=False):
        return db.model(pid, gear=gear)

    def draw_model(self, c, rect, yaw, tilt, scale, light, roll=0.0, pitch=0.0, gear=False,
                   burn=.5, flame=0.0, shift=(0, 0), behind=None):
        r = c.R(rect)
        m = self.model(self.spec()["id"], gear)
        surf = m.render(r.size, yaw=yaw, pitch=pitch, roll=roll, tilt=tilt,
                        scale=scale * c.k, light=light, burn=burn, persp=.012,
                        live=True)
        if behind:
            behind()          # фон после модели: так не ждём видеокарту дважды
        cx, cy = r.centerx + shift[0] * c.k, r.centery + shift[1] * c.k

        def flames():
            if flame <= 0 or m.mesh.anchors["props"]:
                return
            for p in m.mesh.anchors["exhausts"]:
                x, y = m.project(p, yaw, pitch, roll, tilt, scale * c.k)
                x2, y2 = m.project((p[0] - 1, p[1], p[2]), yaw, pitch, roll, tilt, scale * c.k)
                fx3d.draw_flame(self.screen, cx + x, cy + y, math.atan2(y2 - y, x2 - x),
                                flame * c.k, self.time, (255, 128, 50), (255, 240, 200))
        flames()
        self.screen.blit(surf, (r.x + shift[0] * c.k, r.y + shift[1] * c.k),
                         special_flags=fx3d.BLEND)
        return m

    def thumb(self, pid, width):
        """Миниатюра; не более двух новых за кадр, чтобы меню не дёргалось."""
        key = (pid, int(width * self.k))
        surf = self.thumbs.get(key)
        if surf is None and self.budget > 0:
            self.budget -= 1
            m = self.model(pid)
            w = key[1]
            b = m.bounds
            scale = w / (m.look["len"] * .93 + (b[5] - b[4]) * .18)
            surf = m.render((w + 6, int(w * .46)), yaw=-24, tilt=15, scale=scale,
                            light=LIGHT_STUDIO)
            self.thumbs[key] = surf
        return surf

    # ------------------------------------------------------ страницы ---

    def page_main(self, c):
        t = self.page_time
        sway = self.time * .001
        row = self.row()
        size = max(row["L"], row["b"] * 1.05)
        enter = 1 - ui.out_cubic(t / 1100.0)

        def behind():
            self.world_background()
            ui.side_shade(self.screen, .10, .58, 225)
        self.draw_model(c, (430, 70, 760, 440), -38 + 5 * math.sin(sway * .31),
                        10 + 3 * math.sin(sway * .43), 500 / size, LIGHT_SUNSET,
                        roll=9 * math.sin(sway * .52), pitch=3 + 2 * math.sin(sway * .6),
                        burn=.9, flame=8.0, shift=(-260 * enter, 60 * enter + 5 * math.sin(sway)),
                        behind=behind)

        k = ui.out_cubic(t / 620.0)
        a = int(255 * k)
        x = 64
        c.text("НЕБЕСНЫЙ", 56, TEXT, (x - 40 * (1 - k), 66), kind="title", shadow=3, alpha=a)
        c.text("ШТУРМ", 56, AMBER, (x - 70 * (1 - k), 120), kind="title", shadow=3, alpha=a)
        items = (("play", "ИГРАТЬ", lambda: self.go("countries")),
                 ("settings", "НАСТРОЙКИ", lambda: self.go("settings")),
                 ("controls", "УПРАВЛЕНИЕ", lambda: self.go("controls")),
                 ("stats", "СТАТИСТИКА", lambda: self.go("stats")),
                 ("exit", "ВЫХОД", self.back))
        y = 214
        for i, (key, label, action) in enumerate(items):
            q = ui.out_cubic((t - 180 - i * 75) / 420.0)
            h = 58 if i == 0 else 44
            if q > .01:
                rect = (x - 60 * (1 - q), y, 310, h)
                self.btn(c, key, rect, label, action, primary=i == 0, size=26 if i == 0 else 18,
                         align="center" if i == 0 else "left", alpha=int(255 * q))
            y += h + 10

        q = ui.out_cubic((t - 700) / 500.0)
        if q > .01:
            rx, ry, al = 824, 500, int(255 * q)
            c.panel((rx, ry, 360, 78), (10, 15, 23, 205), (*LINE, 120), 12, alpha=al)
            c.image(flags.flag(row["country"], 42 * c.k, 28 * c.k), (rx + 16, ry + 14))
            c.text(row["name"], 18, TEXT, (rx + 70, ry + 10), kind="bold", fit=150, alpha=al)
            c.text(row["role"].capitalize(), 12, MUTED, (rx + 70, ry + 32), fit=150, alpha=al)
            c.text(f"Рекорд {num(self.save_data.get('best_score', 0))}", 13, AMBER,
                   (rx + 16, ry + 52), kind="semi", alpha=al)
            self.btn(c, "quick", (rx + 232, ry + 14, 114, 50), "В БОЙ", self.start, size=18,
                     alpha=al)

    def page_countries(self, c):
        self.studio()
        self.header(c, "ВЫБЕРИТЕ СТРАНУ", "у каждой — собственное дерево истребителей")
        cols, tw, th = 6, 184, 158
        gap = 12
        x0 = (W - cols * tw - (cols - 1) * gap) / 2
        for i, (cc, name, force) in enumerate(db.COUNTRIES):
            q = ui.out_cubic((self.page_time - i * 22) / 320.0)
            if q <= .01:
                continue
            x, y = x0 + i % cols * (tw + gap), 70 + i // cols * (th + gap) + 24 * (1 - q)
            hov, prs = self.hit("c:" + cc, (x, y, tw, th), lambda cc=cc: self.choose_country(cc))
            cur = cc == self.row()["country"]
            edge = ui.mix(LINE, AMBER, max(hov, .55 if cur else 0))
            lift = 4 * hov - 3 * prs
            fill = ui.mix(STEEL, (40, 56, 76), hov)
            al = int(255 * q)
            c.panel((x, y - lift, tw, th), (*fill, 235), (*edge, 120 + int(130 * hov)), 12, alpha=al)
            fw, fh = 156, 98
            f = flags.flag(cc, fw * c.k, fh * c.k)
            f.set_alpha(int(al * (.86 + .14 * hov)))
            c.image(f, (x + (tw - fw) / 2, y + 13 - lift))
            f.set_alpha(255)
            n = sum(r["country"] == cc for r in db.AIRCRAFT)
            c.text(name, 16, ui.mix(TEXT, (255, 224, 160), hov), (x + tw / 2, y + 126 - lift),
                   "center", "bold", alpha=al, fit=tw - 16)
            word = "машина" if n % 10 == 1 and n % 100 != 11 else \
                "машины" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "машин"
            c.text(f"{n} {word}" + (" · выбрана" if cur else ""), 12, AMBER if cur else MUTED,
                   (x + tw / 2, y + 143 - lift), "center", alpha=al)

    def page_tree(self, c):
        self.studio()
        cc = self.country
        name = db.COUNTRY_NAMES[cc]
        self.header(c, name)
        c.image(flags.flag(cc, 48 * c.k, 32 * c.k), (152 + c.width(name, 25, "title") + 16, 15))
        force = next(f for code, _, f in db.COUNTRIES if code == cc)
        c.text(force, 15, MUTED, (152 + c.width(name, 25, "title") + 78, 33), "midleft")
        eras = db.tree(cc)
        n = len(eras)
        gap = 12
        cw = min(196, (W - 32 - (n - 1) * gap) / n)
        x0 = (W - n * cw - (n - 1) * gap) / 2
        most = max(len(rows) for _, rows in eras)
        ch = min(112, (H - 148 - (most - 1) * 12) / most)
        top = 122
        prev = None
        for i, (gen, rows) in enumerate(eras):
            x = x0 + i * (cw + gap)
            q = ui.out_cubic((self.page_time - i * 55) / 340.0)
            al = int(255 * q)
            title, years = db.ERAS[gen]
            c.fill((x, 66, cw, 42), (24, 34, 48), int(al * .85))
            c.fill((x, 106, cw, 2), AMBER if gen == self.row()["gen"] and
                   cc == self.row()["country"] else (92, 112, 134), al)
            c.text(title, 14, TEXT, (x + cw / 2, 78), "center", "bold", fit=cw - 8, alpha=al)
            c.text(years, 12, MUTED, (x + cw / 2, 95), "center", alpha=al, fit=cw - 8)
            # ветви дерева: от эпохи к эпохе и вниз по колонке
            if prev is not None and q > .6:
                y = top + ch / 2
                c.line((96, 118, 142), (prev, y), (x, y), 2)
                c.poly((96, 118, 142), [(x, y), (x - 6, y - 4), (x - 6, y + 4)])
            prev = x + cw
            for j, r in enumerate(rows):
                y = top + j * (ch + 12) + 20 * (1 - q)
                if j and q > .6:
                    c.line((96, 118, 142), (x + cw / 2, y - 12), (x + cw / 2, y), 2)
                self.tree_card(c, r, (x, y, cw, ch), al)

    def tree_card(self, c, r, rect, al):
        x, y, w, h = rect
        hov, prs = self.hit("a:" + r["id"], rect, lambda: self.choose_plane(r["id"]))
        cur = r["id"] == self.spec()["id"]
        fill = ui.mix((16, 24, 35), (42, 58, 80), hov)
        if cur:
            fill = ui.mix(fill, (92, 66, 22), .55)
        edge = AMBER if cur else ui.mix(LINE, AMBER, hov)
        grow = 2 * hov - 2 * prs
        c.panel((x - grow, y - grow, w + grow * 2, h + grow * 2), (*fill, 240),
                (*edge, 235 if cur else 110 + int(130 * hov)), 9, alpha=al)
        tw = min(w - 22, (h - 30) / .46)
        img = self.thumb(r["id"], tw)
        if img is not None:
            c.image(img, (x + w / 2, y + (h - 30) / 2 + 3), "center", fx3d.BLEND)
        else:
            c.text("· · ·", 14, MUTED, (x + w / 2, y + h / 2 - 12), "center")
        c.text(r["name"], 14, TEXT, (x + 9, y + h - 22), "midleft", "bold", alpha=al, fit=w - 18)
        c.text(str(r["year"]), 11, MUTED, (x + 9, y + h - 9), "midleft", alpha=al)
        c.text("опытный" if r["proto"] else f"{num(r['vmax'])} км/ч", 11,
               AMBER if r["proto"] else MUTED, (x + w - 9, y + h - 9), "midright", alpha=al)

    def page_card(self, c):
        self.studio()
        r, spec = self.row(), self.spec()
        self.header(c, r["name"])
        x = 152 + c.width(r["name"], 25, "title") + 16
        c.image(flags.flag(r["country"], 45 * c.k, 30 * c.k), (x, 16))
        c.text(r["role"].capitalize(), 15, MUTED, (x + 58, 33), "midleft")
        # ---- модель ----
        if not self.drag:
            self.idle += self.dt
            self.spin *= .93 ** (self.dt / 16.67)
            auto = .012 * self.dt * ui.ease((self.idle - 1500) / 1500.0)
            self.yaw += self.spin * .5 + auto
        size = max(r["L"], r["b"])
        scale = 560 / size * self.zoom
        cx, cy = VIEW.centerx, VIEW.centery
        m = self.model(r["id"], self.gear)
        if self.tilt > -4:
            # мягкая тень на полу
            sw, sh = 430 * min(1.3, self.zoom), 52 * min(1.3, self.zoom)
            sh_surf = self.shadow(int(sw * c.k), int(sh * c.k))
            c.image(sh_surf, (cx, VIEW.bottom - 42), "center")
        self.screen.set_clip(c.R(VIEW))
        surf = m.render(c.R(VIEW).size, yaw=self.yaw, tilt=self.tilt, scale=scale * c.k,
                        light=LIGHT_STUDIO, persp=.014, live=True)
        self.screen.blit(surf, c.R(VIEW), special_flags=fx3d.BLEND)
        self.screen.set_clip(None)
        for key, dx, sign in (("prev", VIEW.x + 2, -1), ("next", VIEW.right - 38, 1)):
            self.btn(c, key, (dx, cy - 30, 36, 60), "‹" if sign < 0 else "›",
                     lambda s=sign: self.step_plane(s), size=24)
        self.btn(c, "gear", (VIEW.x + 6, VIEW.bottom - 34, 132, 28),
                 "УБРАТЬ ШАССИ" if self.gear else "ВЫПУСТИТЬ ШАССИ",
                 lambda: setattr(self, "gear", not self.gear), size=12)
        c.text("Вращайте мышью · колесо — масштаб", 13, MUTED, (VIEW.right - 8, VIEW.bottom - 20),
               "midright")
        # ---- данные ----
        px, py, pw = 744, 62, 440
        c.panel((px, py, pw, 368), (11, 17, 26, 222), (*LINE, 130), 14)
        facts = (("СТРАНА", db.COUNTRY_NAMES[r["country"]].capitalize()
                  if len(db.COUNTRY_NAMES[r["country"]]) > 3 else db.COUNTRY_NAMES[r["country"]]),
                 ("ГОД" if not r["proto"] else "ПЕРВЫЙ ПОЛЁТ",
                  str(r["year"]) if r["gen"] != 9 else "вымысел"),
                 ("ПОКОЛЕНИЕ", db.gen_label(r["gen"])))
        for i, (label, value) in enumerate(facts):
            fx = px + 18 + i * 138
            c.text(label, 11, MUTED, (fx, py + 14), kind="semi")
            c.text(value, 16, TEXT, (fx, py + 28), kind="semi", fit=130)
        bars = (("Макс. скорость", r["vmax"] / 3000, f"{num(r['vmax'])} км/ч", CYAN),
                ("Манёвренность", r["agility"] / 100, str(r["agility"]), AMBER),
                ("Прочность", r["hull"] / 100, str(spec["hull"]), GREEN))
        if spec.get("immortal"):
            bars = bars[:2] + (("Прочность", 1.0, "неуязвим", GREEN),)
        for i, (label, v, value, color) in enumerate(bars):
            by = py + 62 + i * 31
            v = self.smooth.to("bar%d" % i, v, self.dt, 7)
            c.text(label, 14, (206, 216, 226), (px + 18, by))
            c.text(value, 15, TEXT, (px + pw - 18, by - 1), "topright", "bold")
            c.bar((px + 18, by + 19, pw - 36, 5), v, color, (34, 44, 58))
        c.text("манёвренность и прочность — игровые оценки", 11, (116, 132, 150),
               (px + 18, py + 156))
        y = py + 178
        missiles = spec["missile_ammo"] + spec.get("extra_missiles", 0)
        for label, value in (("Пушки", r["guns"]), ("Ракеты", r["missiles"])):
            c.text(label, 13, MUTED, (px + 18, y))
            y = max(y + 19, c.wrap(value, 14, TEXT, (px + 88, y - 1), pw - 106, 1.2, "semi", 2) + 2)
        c.text("Боезапас", 13, MUTED, (px + 18, y))
        c.text(f"{missiles} ракетных зарядов", 14, AMBER, (px + 88, y - 1), kind="semi")
        y += 19
        if r["gen"] != 9:
            metres = lambda v: f"{v:.1f}".replace(".", ",")
            c.text("Размеры", 13, MUTED, (px + 18, y))
            c.text(f"длина {metres(r['L'])} м, размах {metres(r['b'])} м", 14, TEXT,
                   (px + 88, y - 1), kind="semi")
            y += 19
        y += 5
        c.fill((px + 18, y, pw - 36, 1), (54, 68, 86))
        c.wrap(r["desc"], 14, (206, 216, 226), (px + 18, y + 8), pw - 36, 1.28, lines=4)

        # ---- снаряжение ----
        w = self.api.WEAPONS[self.weapon_index]
        mi = self.api.MISSILES[self.missile_index]
        d = self.difficulty
        self.selector(c, "weapon", 0, "ПУШКА", w["name"], w["desc"], w["accent"])
        self.selector(c, "missile", 1, "РАКЕТЫ", mi["name"], mi["desc"], mi["color"],
                      sprites3d.missile_sprite(mi["kind"], 0.0))
        self.selector(c, "launch", 2, "ВЗЛЁТ", LAUNCH[self.launch_mode],
                      "палуба и катапульта" if self.launch_mode else "рулёжка и разбег", CYAN)
        self.selector(c, "difficulty", 3, "СЛОЖНОСТЬ", self.api.DIFFICULTY_NAMES[d],
                      DIFF_NOTE[d], (GREEN, AMBER, ui.RED)[d - 1])
        # ---- главная кнопка ----
        rect = (W / 2 - 190, 520, 380, 62)
        hov, prs = self.hit("fight", rect, self.start)
        glow = .5 + .5 * math.sin(self.time * .004)
        for i in range(3):
            g = 5 + i * 6
            c.panel((rect[0] - g, rect[1] - g, rect[2] + g * 2, rect[3] + g * 2),
                    (255, 160, 40, int((20 - i * 6) * (.5 + .5 * glow + hov))), None, 14 + i * 2)
        ui.button(c, rect, "В БОЙ", hov, prs, primary=True, size=34)

    def selector(self, c, name, i, label, value, note, color, icon=None):
        x, y, w, h = 16 + i * 295, 440, 283, 66
        hov, _ = self.hit("s:" + name, (x + 30, y, w - 60, h), lambda: self.cycle(name, 1))
        c.panel((x, y, w, h), (*ui.mix((13, 20, 30), (34, 48, 66), hov), 235),
                (*ui.mix(LINE, AMBER, hov), 130), 10)
        for key, dx, step, mark in (("<", x + 2, -1, "‹"), (">", x + w - 30, 1, "›")):
            hv, _ = self.hit("s:" + name + key, (dx, y, 28, h), lambda s=step: self.cycle(name, s))
            c.text(mark, 26, ui.mix(MUTED, AMBER, hv), (dx + 14, y + h / 2 - 3), "center", "bold")
        c.text(label, 11, MUTED, (x + 34, y + 8), kind="semi")
        c.text(value, 15, color, (x + 34, y + 21), kind="bold",
               fit=w - 68 - (44 if icon else 0))
        if icon is not None:
            c.image(icon, (x + w - 54, y + 20), "center")
        c.wrap(note, 11, MUTED, (x + 34, y + 41), w - 66, 1.05, lines=2)

    _shadow_cache = {}

    def shadow(self, w, h):
        s = self._shadow_cache.get((w // 8, h // 8))
        if s is None:
            if len(self._shadow_cache) > 30:
                self._shadow_cache.clear()
            small = pygame.Surface((64, 24), pygame.SRCALPHA)
            for yy in range(24):
                for xx in range(64):
                    d = math.hypot((xx - 31.5) / 32, (yy - 11.5) / 12)
                    small.set_at((xx, yy), (0, 0, 0, int(165 * max(0.0, 1 - d) ** .9)))
            s = pygame.transform.smoothscale(small, (max(8, w), max(6, h)))
            self._shadow_cache[(w // 8, h // 8)] = s
        return s

    # ---- настройки ----

    def page_settings(self, c):
        self.studio()
        self.header(c, "НАСТРОЙКИ")
        # две колонки: звук и игра слева, изображение справа
        for x, title, h in ((70, "ЗВУК", 226), (620, "ИЗОБРАЖЕНИЕ", 226), (70, "БОЙ", 194)):
            y = 80 if title != "БОЙ" else 322
            w = 510 if title != "БОЙ" else 1060
            c.panel((x, y, w, h), (11, 17, 26, 224), (*LINE, 120), 14)
            c.text(title, 18, TEXT, (x + 24, y + 16), kind="title")
        self.switch(c, "music_enabled", 94, 128, 462, "Музыка")
        self.slide(c, "music_vol", 94, 174, 462, self.music_enabled)
        self.switch(c, "sfx_enabled", 94, 206, 462, "Звуковые эффекты")
        self.slide(c, "sfx_vol", 94, 252, 462, self.sfx_enabled)
        rows = (("fullscreen", "Полный экран"), ("world_enabled", "Трёхмерный мир"),
                ("gpu_particles", "Частицы на видеокарте"), ("shake_enabled", "Тряска камеры"))
        for i, (key, label) in enumerate(rows):
            self.switch(c, key, 644, 126 + i * 43, 462, label)
        c.text("Сложность", 15, (206, 216, 226), (94, 378), "midleft")
        for i in range(3):
            self.choice(c, f"d{i}", (230 + i * 190, 360, 180, 38), self.api.DIFFICULTY_NAMES[i + 1],
                        self.difficulty == i + 1, lambda i=i: self.set_value("difficulty", i + 1))
        c.text(DIFF_NOTE[self.difficulty], 13, MUTED, (812, 379), "midleft")
        c.text("Взлёт", 15, (206, 216, 226), (94, 430), "midleft")
        for i in range(2):
            self.choice(c, f"l{i}", (230 + i * 190, 412, 180, 38), LAUNCH[i],
                        self.launch_mode == i, lambda i=i: self.set_value("launch_mode", i))
        c.text("Настройки сохраняются сразу. Если видеокарта слабая, выключите трёхмерный мир.",
               13, MUTED, (94, 482), "midleft")

    def set_value(self, name, value):
        setattr(self, name, value)
        self.save_settings()

    def switch(self, c, key, x, y, w, label):
        on = getattr(self, key)
        hov, _ = self.hit(key, (x, y, w, 36), lambda: self.toggle(key))
        c.fill((x, y, w, 36), (255, 255, 255), int(7 + 14 * hov))
        c.text(label, 16, ui.mix((206, 216, 226), (255, 255, 255), hov), (x + 12, y + 18), "midleft")
        k = self.smooth.to(key + "~", 1.0 if on else 0.0, self.dt, 14)
        sx, sy = x + w - 58, y + 9
        c.panel((sx, sy, 46, 18), (*ui.mix((44, 54, 68), (150, 102, 24), k), 255),
                (*ui.mix(LINE, AMBER, k), 220), 4)
        c.panel((sx + 3 + 22 * k, sy + 3, 18, 12), (*ui.mix((130, 144, 160), AMBER, k), 255), None, 3)
        c.text("вкл." if on else "выкл.", 13, AMBER if on else MUTED, (sx - 10, y + 18), "midright")

    def slide(self, c, key, x, y, w, enabled):
        v = getattr(self, key)
        hov, _ = self.hit(key, (x + 12, y - 2, w - 80, 24), lambda: None)
        color = ui.mix(AMBER, (255, 224, 160), hov) if enabled else (90, 100, 114)
        bx, bw = x + 12, w - 80
        c.fill((bx, y + 8, bw, 4), (44, 56, 72))
        c.fill((bx, y + 8, max(1, bw * v), 4), color)
        c.panel((bx + bw * v - 6, y + 1, 12, 18), (*color, 255), None, 3)
        c.text(f"{int(v * 100)}%", 14, TEXT if enabled else MUTED, (x + w - 12, y + 10),
               "midright", "semi")

    def choice(self, c, key, rect, label, selected, action):
        hov, prs = self.hit(key, rect, action)
        x, y, w, h = rect
        base = (96, 66, 18) if selected else ui.mix(STEEL, (44, 62, 84), hov)
        c.panel(rect, (*ui.mix(base, (0, 0, 0), prs * .3), 245),
                (*(AMBER if selected else ui.mix(LINE, AMBER, hov)), 220 if selected else 130), 8)
        c.text(label, 15, (255, 232, 190) if selected else TEXT, (x + w / 2, y + h / 2), "center",
               "bold", fit=w - 12)

    def page_controls(self, c):
        self.studio()
        self.header(c, "УПРАВЛЕНИЕ")
        Hud.controls(c, 200, 92, 800)
        c.text("В меню работают мышь и стрелки; Enter — выбрать, Esc — назад.", 14, MUTED,
               (W / 2, 516), "center")

    def page_stats(self, c):
        self.studio()
        self.header(c, "СТАТИСТИКА")
        d = self.save_data
        runs = int(d.get("runs", 0))
        total = int(d.get("total_score", 0))
        cells = (("Лучший результат", d.get("best_score", 0)), ("Последний вылет", d.get("last_score", 0)),
                 ("Всего очков", total), ("Вылетов", runs), ("Сбито боссов", d.get("bosses", 0)),
                 ("В среднем за вылет", total // runs if runs else 0))
        for i, (label, value) in enumerate(cells):
            x, y = 70 + i % 3 * 360, 84 + i // 3 * 96
            c.panel((x, y, 340, 84), (11, 17, 26, 224), (*LINE, 110), 12)
            shown = int(value) * ui.out_cubic((self.page_time - i * 60) / 700.0)
            c.text(num(shown), 31, AMBER if i == 0 else TEXT, (x + 22, y + 14), kind="title", fit=296)
            c.text(label, 14, MUTED, (x + 22, y + 55))
        c.panel((70, 284, 1060, 256), (11, 17, 26, 224), (*LINE, 110), 14)
        c.text("ЛУЧШИЕ СЕКТОРА", 18, TEXT, (94, 298), kind="title")
        best = sorted(d.get("map_best", {}).items(), key=lambda kv: -kv[1])[:12]
        if not best:
            c.text("Пока пусто. Слетайте в бой — здесь появятся рекорды по картам.", 15, MUTED,
                   (94, 340))
        top = max((v for _, v in best), default=1) or 1
        for i, (name, value) in enumerate(best):
            x, y = 94 + i // 6 * 520, 334 + i % 6 * 32
            c.text(name, 14, TEXT, (x, y), fit=250)
            c.bar((x + 262, y + 7, 150, 5), value / top, CYAN, (34, 44, 58))
            c.text(num(value), 14, AMBER, (x + 492, y), "topright", "semi")

    # ------------------------------------------------------- цикл ---

    def draw(self):
        c = ui.Canvas(self.screen, self.k)
        self.budget = 2
        self.hits = []
        getattr(self, "page_" + self.page)(c)
        if self.keys_mode and self.focus is None:
            self.focus = self.default_focus()
        if self.fade > 0 and self.snapshot is not None:
            self.fade = max(0.0, self.fade - self.dt / 240.0)
            if self.fade > 0:
                self.snapshot.set_alpha(int(255 * ui.ease(self.fade)))
                self.screen.blit(self.snapshot, (0, 0))
            else:
                self.snapshot = None
        if self.leaving is not None:
            c.fill((0, 0, W, H), (4, 7, 12), int(255 * ui.ease(self.leaving[1] / 320.0)))

    def tick(self, dt):
        """Один кадр меню: время, события, рисование."""
        self.dt = dt
        self.time += dt
        self.page_time += dt
        for event in pygame.event.get():
            if self.leaving is None or event.type == pygame.QUIT:
                self.handle(event)
        if self.leaving is not None:
            self.leaving[1] += dt
            if self.leaving[1] >= 340:
                self.result, self.done = self.leaving[0], True
        self.draw()

    def update_cursor(self):
        hand = self.focus is not None and not self.keys_mode or bool(self.drag)
        if hand != self.cursor:
            self.cursor = hand
            try:
                pygame.mouse.set_cursor(pygame.SYSTEM_CURSOR_HAND if hand
                                        else pygame.SYSTEM_CURSOR_ARROW)
            except (pygame.error, AttributeError):
                pass

    def run(self):
        if self.audio is not None and self.music_enabled:
            self.audio.play_music("menu", loop=True, fade_ms=800)
        while not self.done:
            self.tick(min(50.0, float(self.clock.tick(self.api.FPS))))
            self.update_cursor()
            pygame.display.flip()
        self.save_settings()
        if self.audio is not None and self.result is not None:
            self.audio.stop_music(450)
        self.restore_display()
        try:
            pygame.mouse.set_cursor(pygame.SYSTEM_CURSOR_ARROW)
        except (pygame.error, AttributeError):
            pass
        return self.result


VIEW = pygame.Rect(16, 62, 716, 368)
