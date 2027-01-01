# -*- coding: utf-8 -*-
"""Боевой интерфейс: прочность, вооружение, босс, пауза, итоги вылета."""

from __future__ import annotations

import math

import pygame

import flags
import sprites3d
import ui_kit as ui
from ui_kit import AMBER, CYAN, GREEN, MUTED, RED, TEXT, H, W

GLASS = (10, 16, 25, 176)
EDGE = (96, 118, 142, 70)

STAGES = ((0.22, "У ЗЕМЛИ"), (0.45, "АТМОСФЕРА"), (0.66, "СТРАТОСФЕРА"),
          (0.84, "ВЕРХНЯЯ АТМОСФЕРА"), (0.95, "ГРАНИЦА КОСМОСА"), (9.0, "ОРБИТА"))


def num(v):
    return f"{int(v):,}".replace(",", " ")


class Hud:
    def __init__(self, game):
        self.g = game
        self.score_shown = 0.0
        self.smooth = ui.Smooth()
        self.picker = 0.0            # показ ленты типов ракет, мс
        self.focus = 0
        self.down = None
        self.rects = []
        self.last = 0.0
        self.help = False

    # ------------------------------------------------------------ бой ---

    def draw(self, screen, api):
        g, c = self.g, ui.Canvas(screen)
        dt = max(0.0, min(60.0, g.anim_time - self.last))
        self.last = g.anim_time
        self.score_shown += (g.score - self.score_shown) * min(1.0, dt / 110.0)
        if abs(g.score - self.score_shown) < 1:
            self.score_shown = g.score
        g.hull_shown += (g.hull - g.hull_shown) * min(1.0, dt / 320.0)
        self.picker = max(0.0, self.picker - dt)
        self.top_left(c, api)
        self.top_right(c)
        self.top_center(c)
        self.status(c)
        self.arms(c, api)
        self.buffs(c, api)
        if g.anim_time < 11000 and self.picker <= 0:
            a = int(255 * min(1.0, (11000 - g.anim_time) / 900.0))
            c.panel((W / 2 - 290, H - 106, 580, 27), GLASS, None, 7, alpha=a)
            c.text("WASD — полёт    ПРОБЕЛ — пушка    X — ракеты    1–4, B — тип ракет"
                   "    V — оружие    P — пауза", 14, TEXT, (W / 2, H - 92), "center",
                   alpha=a)

    def top_left(self, c, api):
        g = self.g
        theme = api.get_theme(g.theme_index)
        c.panel((16, 14, 236, 78), GLASS, EDGE, 9)
        c.text(f"СЕКТОР {g.map_index + 1}", 12, AMBER, (28, 20), kind="bold")
        c.text(theme["name"], 15, TEXT, (28, 34), kind="semi", fit=212)
        # высота: тонкая шкала под панелью
        stage = next(name for top, name in STAGES if g.altitude < top)
        color = CYAN
        if g.climbing:
            stage, color = "НАБОР ВЫСОТЫ", AMBER
        elif g.player.rect.top <= 6 and g.altitude < .95:
            stage = "ДЕРЖИ ВВЕРХ — ПОДЪЁМ"
        elif g.player.rect.bottom >= H - 6 and g.altitude > .02:
            stage = "ДЕРЖИ ВНИЗ — СПУСК"
        c.text(num(g.altitude * 42000) + " м", 12, TEXT, (28, 62), kind="semi")
        c.text(stage, 11, color, (240, 63), "topright", kind="semi")
        c.fill((28, 81, 212, 3), (70, 84, 102), 200)
        c.fill((28, 81, max(1, 212 * g.altitude), 3), color)

    def top_right(self, c):
        g = self.g
        c.panel((W - 226, 14, 210, 54), GLASS, EDGE, 9)
        c.text(num(self.score_shown), 29, TEXT, (W - 30, 41), "midright", "title")
        c.text("ОЧКИ", 11, MUTED, (W - 214, 21), kind="semi")
        rec = g.score >= g.best_score > 0
        c.text("РЕКОРД!" if rec else "рек. " + num(g.best_score), 11, AMBER if rec else MUTED,
               (W - 214, 48), kind="semi")
        if g.combo >= 2:
            mult = 1.0 + min(3, g.combo // 5) * .5
            c.panel((W - 226, 72, 210, 32), GLASS, EDGE, 7)
            c.text(f"СЕРИЯ {g.combo}", 16, AMBER, (W - 30, 76), "topright", "bold")
            c.text(f"очки ×{mult:g}", 12, TEXT, (W - 214, 79), kind="semi")
            c.fill((W - 214, 97, 184, 3), (70, 84, 102), 200)
            c.fill((W - 214, 97, 184 * max(0.0, g.combo_timer / 3000), 3), AMBER)

    def top_center(self, c):
        g = self.g
        if g.boss is not None:
            b = g.boss
            c.panel((W / 2 - 262, 14, 524, 54), (26, 12, 14, 190), (240, 110, 90, 90), 9)
            c.text(b.config["name"], 17, TEXT, (W / 2 - 248, 20), kind="bold", fit=330)
            c.text(f"УР. {b.boss_level} · ФАЗА {b.phase} · {num(b.hp)} / {num(b.max_hp)}", 12,
                   (255, 196, 178), (W / 2 + 248, 23), "topright", "semi")
            ghost = self.smooth.to("boss", b.hp / max(1, b.max_hp), 16, 2.2)
            c.bar((W / 2 - 248, 45, 496, 12), b.hp / max(1, b.max_hp), RED, (52, 24, 24),
                  ghost, 10)
        elif g.boss_state in ("none", "warning"):
            self.smooth.v["boss"] = 1.0
            gap = max(1, g.boss_next_score - g.boss_progress_start)
            k = max(0.0, min(1.0, (g.score - g.boss_progress_start) / gap))
            c.panel((W / 2 - 166, 14, 332, 34), GLASS, EDGE, 8)
            c.text("ДО БОССА", 11, TEXT, (W / 2 - 150, 18), kind="semi")
            c.text(f"{int(k * 100)}%", 12, AMBER, (W / 2 + 150, 17), "topright", "bold")
            c.bar((W / 2 - 150, 35, 300, 6), k, AMBER, (26, 34, 46))

    def status(self, c):
        """Прочность корпуса: главный показатель, левый нижний угол."""
        g = self.g
        x, y = 16, H - 74
        k = g.hull / g.hull_max
        immortal = bool(g.spec.get("immortal"))
        low = k < .34 and not immortal
        pulse = .5 + .5 * math.sin(g.anim_time * .011)
        c.panel((x, y, 300, 58), (44, 14, 14, 190) if low and pulse > .5 else GLASS,
                (240, 90, 70, 150) if low else EDGE, 9)
        if g.spec.get("country"):
            c.image(flags.flag(g.spec["country"], 24, 16), (x + 12, y + 10))
        c.text(g.spec["name"], 14, TEXT, (x + 44, y + 9), kind="semi", fit=150)
        if immortal:
            c.text("НЕУЯЗВИМ", 15, AMBER, (x + 288, y + 8), "topright", "bold")
            c.bar((x + 12, y + 35, 276, 12), 1.0, (222, 178, 76))
            return
        color = ui.mix(RED, AMBER, k * 2) if k < .5 else ui.mix(AMBER, GREEN, k * 2 - 1)
        c.text(f"{int(math.ceil(g.hull))}", 21, color, (x + 288 - c.width(
            f" / {int(g.hull_max)}", 12), y + 17), "midright", "title")
        c.text(f" / {int(g.hull_max)}", 12, MUTED, (x + 288, y + 19), "midright")
        c.bar((x + 12, y + 35, 276, 12), k, color, (32, 40, 52), g.hull_shown / g.hull_max, 10)

    def arms(self, c, api):
        """Выбранное оружие и ракеты с остатком — правый нижний угол."""
        g = self.g
        weapon = api.WEAPONS[g.weapon_index]
        m = api.MISSILES[g.missile_index]
        color = m["color"]
        cost = api.MISSILE_SALVO.get(m["kind"], (1, 1))[0]
        salvos = api.missile_salvos(g.missile_index, g.missile_ammo)
        x, y = W - 356, H - 74
        c.panel((x, y, 340, 58), GLASS, EDGE, 9, accent=(*color, 255))
        icon = sprites3d.missile_sprite(m["kind"], -.0)
        c.image(icon, (x + 38, y + 21), "center")
        empty = salvos <= 0
        c.text(m["short"], 15, TEXT if not empty else (255, 150, 130), (x + 72, y + 7),
               kind="bold", fit=150)
        # заряды: деления подвески; пуск съедает cost делений
        n, each = g.missile_max, min(12.0, 150 / max(1, g.missile_max))
        for i in range(n):
            on = i < g.missile_ammo
            c.fill((x + 72 + i * each, y + 27, max(2, each - 2), 8),
                   color if on else (46, 56, 70))
        if g.missile_ammo < n:
            k = g.missile_reload / max(1.0, g.missile_reload_time)
            c.fill((x + 72 + g.missile_ammo * each, y + 27, max(0.0, (each - 2) * k), 8),
                   ui.mix(color, (46, 56, 70), .45))
        c.text(str(salvos), 27, color if not empty else RED, (x + 262, y + 21), "center", "title")
        c.text(f"{g.missile_ammo}/{n}", 11, MUTED, (x + 262, y + 43), "center", "semi")
        if g.missile_cd > 0:
            full = max(1.0, float(m.get("cooldown", 900)))
            note, bar = f"готовность {g.missile_cd / 1000:.1f} с", 1 - g.missile_cd / full
            c.fill((x + 72, y + 38, 150 * max(0.0, bar), 2), AMBER)
        elif empty:
            note = "нет зарядов" if g.missile_ammo <= 0 else f"нужно {cost} заряда"
        else:
            note = f"{'пуск' if cost == 1 else f'пуск — {cost} зар.'} · X"
        c.text(note, 11, MUTED, (x + 72, y + 41), kind="ui")
        # пушка
        c.line((70, 86, 104), (x + 288, y + 10), (x + 288, y + 48))
        c.text("V", 10, MUTED, (x + 314, y + 12), "center", "semi")
        acc = weapon["accent"]
        c.fill((x + 300, y + 26, 20, 3), acc)
        c.circle(weapon.get("core") or (255, 250, 230), (x + 323, y + 27.5), 2.4)
        c.text(weapon["tag"], 9, acc, (x + 314, y + 43), "center", "semi", fit=44)
        if self.picker > 0:
            self.missile_strip(c, api, min(1.0, self.picker / 300.0))

    def missile_strip(self, c, api, k):
        g = self.g
        order = api.MISSILE_ORDER
        sw = 62
        x0 = W - 16 - sw * len(order)
        y = H - 138
        a = int(255 * k)
        c.panel((x0 - 6, y, sw * len(order) + 6, 56), (10, 16, 25, 216), EDGE, 9, alpha=a)
        for i, idx in enumerate(order):
            m = api.MISSILES[idx]
            x = x0 + i * sw
            sel = idx == g.missile_index
            if sel:
                c.fill((x, y + 2, sw - 6, 52), m["color"], int(50 * k))
                c.fill((x, y + 52, sw - 6, 2), m["color"], a)
            c.image(sprites3d.missile_sprite(m["kind"], 0.0), (x + sw / 2 - 3, y + 21), "center")
            c.text(api.MISSILE_TINY[m["kind"]], 9, TEXT if sel else MUTED,
                   (x + sw / 2 - 3, y + 44), "center", "semi", alpha=a, fit=sw - 8)
            if i < 4:
                c.text(str(i + 1), 9, AMBER, (x + 4, y + 4), kind="bold", alpha=a)

    def buffs(self, c, api):
        g = self.g
        rows = []
        if g.shield_timer > 0:
            rows.append(("shield", "ЩИТ", g.shield_timer, 9000, CYAN))
        if g.double_timer > 0:
            rows.append(("double", "ДВОЙНОЙ ОГОНЬ", g.double_timer, 12000, AMBER))
        if g.rapid_timer > 0:
            rows.append(("rapid", "СКОРОСТРЕЛ", g.rapid_timer, 10000, GREEN))
        y = H - 104
        for icon, label, left, full, color in rows:
            c.panel((16, y, 190, 26), GLASS, EDGE, 6)
            c.image(api.get_scaled_icon(icon, 18, 18), (22, y + 4))
            c.text(label, 12, TEXT, (46, y + 4), kind="semi")
            c.text(f"{left / 1000:.0f} с", 12, color, (198, y + 4), "topright", "bold")
            c.fill((46, y + 20, 152 * min(1.0, left / full), 2), color)
            y -= 30
        if g.wingman is not None:
            w = g.wingman
            c.panel((16, y, 190, 26), GLASS, EDGE, 6)
            c.image(api.get_scaled_icon("wingman", 18, 18), (22, y + 4))
            c.text(f"ВЕДОМЫЙ · УР. {w.level}", 12, TEXT, (46, y + 4), kind="semi")
            c.fill((46, y + 20, 152 * w.hp / max(1, w.max_hp), 2), CYAN)

    # -------------------------------------------------- события боя ---

    def banner(self, screen, text, left):
        c = ui.Canvas(screen)
        k = ui.out_cubic(min(1.0, (2600 - left) / 320.0)) * min(1.0, left / 420.0)
        if k <= .01:
            return
        w = c.width(text, 23, "title") + 70
        c.panel((W / 2 - w / 2 * (.6 + .4 * k), 108, w * (.6 + .4 * k), 42), (10, 16, 25, 190),
                (255, 196, 90, 120), 10, alpha=int(255 * k))
        c.text(text, 23, (255, 222, 150), (W / 2, 129), "center", "title", alpha=int(255 * k))

    def boss_warning(self, screen, cfg, tier, level):
        g, c = self.g, ui.Canvas(screen)
        t = 2100 - g.warning_timer
        k = ui.out_cubic(t / 320.0) * min(1.0, g.warning_timer / 260.0)
        h = 138 * k
        y = H / 2 - 40 - h / 2
        c.fill((0, y, W, h), (16, 5, 7), 205)
        pulse = .5 + .5 * math.sin(g.anim_time * .012)
        edge = ui.mix((120, 26, 22), (255, 84, 62), pulse)
        c.fill((0, y, W, 2), edge)
        c.fill((0, y + h, W, 2), edge)
        # бегущие штрихи вдоль кромок
        off = (g.anim_time * .09) % 36
        for i in range(-1, 35):
            x = i * 36 + off
            for yy in (y + 6, y + h - 12):
                if h > 60:
                    c.poly((150, 40, 32), [(x + 8, yy), (x + 24, yy), (x + 16, yy + 6), (x, yy + 6)])
        if k < .7:
            return
        a = int(255 * (k - .7) / .3)
        c.text(f"ПРИБЛИЖАЕТСЯ БОСС · {tier} · УРОВЕНЬ {level}", 15, (255, 190, 120),
               (W / 2, y + 30), "center", "bold", alpha=a)
        c.text(cfg["name"], 42, (255, 236, 228), (W / 2 + (1 - k) * 200, y + 66), "center",
               "title", shadow=2, alpha=a, fit=1080)
        c.text(cfg["subtitle"], 15, (232, 190, 180), (W / 2, y + 102), "center", alpha=a, fit=1000)

    def victory(self, screen, next_name):
        g, c = self.g, ui.Canvas(screen)
        k = ui.out_cubic(min(1.0, (2600 - g.victory_timer) / 420.0))
        a = int(255 * k)
        c.fill((0, 208, W, 150), (8, 14, 22), int(178 * k))
        c.fill((W / 2 - 330 * k, 208, 660 * k, 2), AMBER)
        c.text("СЕКТОР ОЧИЩЕН", 50, (255, 226, 158), (W / 2, 256), "center", "title",
               shadow=3, alpha=a)
        c.text("+500 очков · ремонт корпуса", 18, TEXT, (W / 2, 300), "center", "semi", alpha=a)
        c.text(f"Дальше: сектор {g.map_index + 2} · {next_name}", 15, MUTED, (W / 2, 328),
               "center", alpha=a)
        c.fill((W / 2 - 330, 356, 660 * (1 - max(0.0, g.victory_timer) / 2600), 2), AMBER)

    # ------------------------------------------------ пауза и итоги ---

    PAUSE = (("resume", "ПРОДОЛЖИТЬ"), ("restart", "НАЧАТЬ ЗАНОВО"), ("help", "УПРАВЛЕНИЕ"),
             ("hangar", "СМЕНИТЬ САМОЛЁТ"), ("menu", "В ГЛАВНОЕ МЕНЮ"))
    OVER = (("restart", "ЕЩЁ РАЗ"), ("hangar", "СМЕНИТЬ САМОЛЁТ"), ("menu", "В ГЛАВНОЕ МЕНЮ"))

    def _buttons(self, c, items, x, y, w, h, gap):
        mouse = pygame.mouse.get_pos()
        self.rects = []
        for i, (key, label) in enumerate(items):
            r = pygame.Rect(x, y + i * (h + gap), w, h)
            if r.collidepoint(mouse) and pygame.mouse.get_focused() and mouse != self.down_pos():
                self.focus = i
            hov = self.smooth.to(key, 1.0 if i == self.focus else 0.0, 16)
            prs = self.smooth.to(key + "!", 1.0 if self.down == key else 0.0, 16, 22)
            ui.button(c, r, label, hov, prs, primary=(i == 0), size=20 if i == 0 else 17)
            self.rects.append((key, r))

    _mouse_seen = None

    def down_pos(self):
        """Мышь перехватывает выбор, только когда она действительно двигалась."""
        pos = pygame.mouse.get_pos()
        if Hud._mouse_seen == pos:
            return pos
        Hud._mouse_seen = pos
        return None

    def handle(self, event, items):
        """Событие меню паузы/итогов -> ключ действия или None."""
        if event.type == pygame.KEYDOWN:
            if event.key in (pygame.K_UP, pygame.K_w):
                self.focus = (self.focus - 1) % len(items)
            elif event.key in (pygame.K_DOWN, pygame.K_s):
                self.focus = (self.focus + 1) % len(items)
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                return items[self.focus % len(items)][0]
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            self.down = next((k for k, r in self.rects if r.collidepoint(event.pos)), None)
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            key, self.down = self.down, None
            if key and any(k == key and r.collidepoint(event.pos) for k, r in self.rects):
                return key
        return None

    def pause(self, screen):
        c = ui.Canvas(screen)
        c.fill((0, 0, W, H), (6, 10, 16), 168)
        if self.help:
            self.controls(c, 250, 96, 700)
            c.text("Нажмите любую клавишу", 15, AMBER, (W / 2, 532), "center", "semi")
            self.rects = []
            return
        c.panel((W / 2 - 180, 92, 360, 404), (12, 19, 29, 236), (96, 118, 142, 110), 14)
        c.text("ПАУЗА", 40, TEXT, (W / 2, 136), "center", "title")
        g = self.g
        c.text(f"Сектор {g.map_index + 1} · {num(g.score)} очков", 15, MUTED, (W / 2, 168),
               "center")
        self._buttons(c, self.PAUSE, W / 2 - 150, 198, 300, 44, 9)
        c.text("P — продолжить · Esc — в меню", 12, MUTED, (W / 2, 476), "center")

    def game_over(self, screen):
        g, c = self.g, ui.Canvas(screen)
        t = g.game_over_timer - 450
        k = ui.out_cubic(t / 520.0)
        c.fill((0, 0, W, H), (10, 5, 8), int(172 * k))
        y = 74 + 26 * (1 - k)
        a = int(255 * k)
        c.panel((W / 2 - 330, y, 660, 440), (14, 16, 24, 238), (240, 96, 78, 110), 16, alpha=a)
        if k < .25:
            return
        c.text("САМОЛЁТ СБИТ", 42, (255, 108, 88), (W / 2, y + 46), "center", "title",
               shadow=2, alpha=a)
        record = g.score > 0 and g.score >= g.best_score
        shown = g.score * ui.out_cubic((t - 200) / 1100.0)
        c.text(num(shown), 54, TEXT, (W / 2, y + 112), "center", "title", alpha=a)
        c.text("НОВЫЙ РЕКОРД" if record else f"рекорд {num(g.best_score)}", 16,
               AMBER if record else MUTED, (W / 2, y + 150), "center", "semi", alpha=a)
        secs = int(g.play_time / 1000)
        cells = (("СЕКТОР", g.map_index + 1), ("СБИТО", g.kills), ("БОССЫ", g.bosses_killed),
                 ("ЛУЧШАЯ СЕРИЯ", g.max_combo), ("В БОЮ", f"{secs // 60}:{secs % 60:02d}"))
        for i, (label, value) in enumerate(cells):
            x = W / 2 - 330 + 66 + i * 132
            q = ui.out_cubic((t - 350 - i * 90) / 350.0)
            c.text(str(value), 25, TEXT, (x, y + 200), "center", "title", alpha=int(255 * q))
            c.text(label, 11, MUTED, (x, y + 224), "center", "semi", alpha=int(255 * q))
        if k > .9:
            self._buttons(c, self.OVER, W / 2 - 160, y + 254, 320, 44, 9)
            c.text("R — ещё раз · Esc — в меню", 12, MUTED, (W / 2, y + 424), "center")

    @staticmethod
    def controls(c, x, y, w, alpha=255):
        """Таблица управления — общая для паузы и главного меню."""
        rows = CONTROLS
        h = 46 + len(rows) * 30 + 12
        c.panel((x, y, w, h), (12, 19, 29, 236), (96, 118, 142, 110), 14, alpha=alpha)
        c.text("УПРАВЛЕНИЕ", 22, TEXT, (x + 24, y + 14), kind="title", alpha=alpha)
        for i, (keys, what) in enumerate(rows):
            yy = y + 52 + i * 30
            if i % 2 == 0:
                c.fill((x + 12, yy - 3, w - 24, 28), (255, 255, 255), int(9 * alpha / 255))
            kx = x + 24
            for part in keys:
                pw = max(26, c.width(part, 13, "bold") + 16)
                c.panel((kx, yy, pw, 22), (34, 46, 62, 255), (110, 130, 152, 200), 5, alpha=alpha)
                c.text(part, 13, TEXT, (kx + pw / 2, yy + 11), "center", "bold", alpha=alpha)
                kx += pw + 5
            c.text(what, 15, (206, 216, 226), (x + w * .46, yy + 1), alpha=alpha,
                   fit=w * .54 - 24)
        return h


CONTROLS = (
    (("W", "A", "S", "D", "стрелки"), "Полёт; вверх у кромки экрана — набор высоты"),
    (("ПРОБЕЛ", "ЛКМ"), "Огонь из пушки"),
    (("X", "F", "ПКМ"), "Пуск выбранных ракет"),
    (("1", "2", "3", "4"), "Самонаводящаяся, ускоренная, тяжёлая, разделяющаяся"),
    (("B",), "Следующий тип ракет (всего 11)"),
    (("V",), "Сменить пушечное вооружение"),
    (("P",), "Пауза"),
    (("M",), "Музыка вкл./выкл."),
    (("N",), "Звуки вкл./выкл."),
    (("F11",), "Полный экран / окно"),
    (("ESC",), "Пауза, повторно — выход в меню"),
)
