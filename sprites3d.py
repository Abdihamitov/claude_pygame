# -*- coding: utf-8 -*-
"""Спрайты из 3D-моделей.

build_side_plane() повторяет интерфейс одноимённой функции side_view.py
(surface, meta), поэтому подходит игроку, ведомому, противникам, боссам и
сцене взлёта.  Машина снимается камерой чуть спереди и сверху — видны
крыло, фонарь и борт, но силуэт остаётся «боковым».
"""

from __future__ import annotations

import math

import pygame

import aircraft_db
import gl_core
import jet_models as jm

YAW, TILT = -24.0, 15.0
_cache = {}


def plane_id(spec):
    """Идентификатор модели для описания самолёта из jet.PLANES и врагов."""
    pid = spec.get("model")
    if pid:
        return pid
    style = spec.get("style", "mig29")
    return aircraft_db.STYLE_TO_ID.get(style, style)


def _render(model, size, **kw):
    """Рендер с обычной (не предумноженной) альфой; без GPU — со сглаживанием."""
    if gl_core.available():
        surf = model.render(size, **kw)
    else:
        kw["scale"] *= 2
        if "shift" in kw:
            kw["shift"] = tuple(v * 2 for v in kw["shift"])
        surf = model.render((size[0] * 2, size[1] * 2), **kw)
        surf = pygame.transform.smoothscale(surf, size)
    return jm.straight_alpha(surf)


def _scale_for(model, width):
    """Пикселей на метр, чтобы длина машины на экране была width."""
    length = model.look["len"] * math.cos(math.radians(YAW))
    return width / length


def _points(model, scale, yaw, pitch, roll, dx, dy):
    a = model.mesh.anchors

    def pr(p):
        x, y = model.project(p, yaw, pitch, roll, TILT, scale)
        return (x - dx, y - dy)
    meta = {k: pr(a[k]) for k in ("nozzle", "nose", "wingtip", "fintip")}
    meta["exhausts"] = [pr(p) for p in a["exhausts"]]
    meta["props"] = [(*pr(p), p[3] * scale) for p in a.get("props") or ()]
    dome = a.get("dome")
    meta["dome"] = None
    if dome:
        x, y = pr(dome)
        r = dome[3] * scale if len(dome) > 3 else 4 * scale
        meta["dome"] = (x, y, r, r * .25)
    if a.get("ground"):
        meta["ground"] = pr(a["ground"])
    return meta


def build_side_plane(spec, width, gear=False, pitch=0.0, roll=0.0):
    """Машина носом вправо: (surface, meta); точки meta — от центра surface."""
    pid = plane_id(spec)
    tint = spec.get("tint")
    key = (pid, tint, int(width), gear, pitch, roll)
    hit = _cache.get(key)
    if hit is not None:
        return hit
    model = aircraft_db.model(pid, gear=gear, tint=tint)
    scale = _scale_for(model, width)
    size = (int(width * 1.5) + 8, int(width * 1.15) + 8)
    surf = _render(model, size, yaw=YAW, pitch=pitch, roll=roll, tilt=TILT, scale=scale)
    box = surf.get_bounding_rect(min_alpha=8).inflate(2, 2).clip(surf.get_rect())
    out = surf.subsurface(box).copy()
    dx, dy = box.centerx - size[0] / 2, box.centery - size[1] / 2
    meta = _points(model, scale, YAW, pitch, roll, dx, dy)
    if len(_cache) > 220:
        _cache.pop(next(iter(_cache)))
    _cache[key] = (out, meta)
    return out, meta


def bank_frames(spec, width, steps=8, pitch_k=.9, roll_k=3.4):
    """Кадры манёвра {-steps..steps: (surface, meta)}.

    Нос поднимается — машина кренится и показывает верх крыла, опускается —
    низ.  Все кадры одного размера и с общим центром, поэтому их можно
    переключать без рывков.
    """
    pid = plane_id(spec)
    model = aircraft_db.model(pid, tint=spec.get("tint"))
    scale = _scale_for(model, width)
    base, _ = build_side_plane(spec, width)
    size = (int(width * 1.5) + 8, int(width * 1.15) + 8)
    probe = _render(model, size, yaw=YAW, tilt=TILT, scale=scale)
    box = probe.get_bounding_rect(min_alpha=8).inflate(2, 2).clip(probe.get_rect())
    dx, dy = box.centerx - size[0] / 2, box.centery - size[1] / 2
    frames = {}
    for a in range(-steps, steps + 1):
        pitch, roll = a * pitch_k, a * roll_k
        surf = _render(model, size, yaw=YAW, pitch=pitch, roll=roll, tilt=TILT,
                       scale=scale, shift=(0, 0))
        frame = pygame.Surface(size, pygame.SRCALPHA)
        frame.blit(surf, (-int(round(dx)), -int(round(dy))))
        frames[a] = (frame, _points(model, scale, YAW, pitch, roll, dx, dy))
    return frames, base.get_size()


_missiles = {}
# размер каждого типа на экране, пиксели
MISSILE_LEN = {
    "homing": 32, "sprint": 30, "heavy": 46, "mirv": 40, "mini": 17, "atgm": 36,
    "nurs": 24, "cluster": 36, "hellfire": 30, "swarm": 22, "cruise": 44, "enemy": 38, "torpedo": 42,
}


def missile_sprite(kind, angle, roll=0.0):
    """Ракета под углом полёта angle (рад) с поворотом вокруг оси roll."""
    deg = int(round(-math.degrees(angle) / 4.0)) * 4 % 360
    spin = int(roll / 15.0) % 6 * 15          # оперение симметрично через 90°
    key = (kind, deg, spin)
    surf = _missiles.get(key)
    if surf is None:
        if len(_missiles) > 1400:
            _missiles.clear()
        length = MISSILE_LEN.get(kind, 30)
        base_key = (kind, None, spin)
        base = _missiles.get(base_key)
        if base is None:
            model = jm.build_missile(kind)
            base = _render(model, (length + 12, max(22, length // 2 + 10)), yaw=-20,
                           roll=spin, tilt=14, scale=length / math.cos(math.radians(20)))
            _missiles[base_key] = base
        surf = pygame.transform.rotozoom(base, deg, 1.0) if deg else base
        _missiles[key] = surf
    return surf
