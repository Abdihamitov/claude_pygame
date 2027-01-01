# -*- coding: utf-8 -*-
"""Процедурный звук и музыка для «НЕБЕСНОГО ШТУРМА».

Модуль не требует внешних ассетов и сторонних библиотек: музыка и эффекты
синтезируются один раз в WAV-файлы (папка .audio_cache) и дальше просто
загружаются pygame. Если аудиоустройства нет, игра продолжает работать молча.
"""

from __future__ import annotations

import math
import random
import wave
from array import array
from pathlib import Path

import pygame

SR = 22050
TAU = math.pi * 2.0
CACHE_VERSION = 3
AUDIO_DIR = Path(__file__).resolve().parent / ".audio_cache"

# Громкость по умолчанию
MUSIC_VOLUME = 0.55
SFX_VOLUME = 0.65


# ============================================================
#  СИНТЕЗ
# ============================================================

def _clamp(value, lo, hi):
    return lo if value < lo else hi if value > hi else value


def _env(i, n, attack, release, sustain=1.0):
    """Простая ADSR-огибающая: атака, полка, спад."""
    if n <= 1:
        return 0.0
    t = i / float(n - 1)
    a = min(1.0, t / attack) if attack > 0.0 else 1.0
    r = min(1.0, (1.0 - t) / release) if release > 0.0 else 1.0
    return a * r * sustain


def _tone(freq, dur, amp=0.2, kind="sine", attack=0.01, release=0.2,
          vibrato=0.0, vibrato_rate=5.0, detune=0.0):
    """Одиночная нота. Без numpy — обычный список float."""
    n = max(1, int(SR * dur))
    out = [0.0] * n
    f1 = freq
    f2 = freq * (1.0 + detune)
    ph1 = 0.0
    ph2 = 0.0
    step1 = TAU * f1 / SR
    step2 = TAU * f2 / SR
    two = TAU / SR
    for i in range(n):
        t = i / float(n - 1)
        env = _env(i, n, attack, release)
        if vibrato:
            v = 1.0 + vibrato * math.sin(TAU * vibrato_rate * t)
            ph1 += step1 * v
            ph2 += step2 * v
        else:
            ph1 += step1
            ph2 += step2
        if kind == "sine":
            s = math.sin(ph1)
        elif kind == "warm":
            s = (math.sin(ph1) * 0.72
                 + math.sin(ph1 * 2.0) * 0.20
                 + math.sin(ph1 * 3.0) * 0.08)
            if detune:
                s = s * 0.7 + math.sin(ph2) * 0.3
        elif kind == "square":
            s = (math.sin(ph1) * 0.78
                 + math.sin(ph1 * 3.0) * 0.16
                 + math.sin(ph1 * 5.0) * 0.06)
        elif kind == "saw":
            s = 0.0
            for h in range(1, 7):
                s += math.sin(ph1 * h) / h
            s *= 0.55
        elif kind == "piano":
            s = (math.sin(ph1) * 0.75
                 + math.sin(ph1 * 2.0) * 0.18
                 + math.sin(ph1 * 3.0) * 0.07)
            env *= 1.0 + 0.25 * math.sin(TAU * 2.5 * t) * (1.0 - t)
        else:
            s = math.sin(ph1)
        out[i] = s * env * amp
    return out


def _kick(dur=0.24, amp=0.55):
    n = int(SR * dur)
    out = [0.0] * n
    ph = 0.0
    rng = random.Random(77)
    for i in range(n):
        t = i / SR
        f = 155.0 * math.exp(-t * 18.0) + 43.0
        ph += TAU * f / SR
        env = math.exp(-t * 10.5)
        click = rng.uniform(-1.0, 1.0) * math.exp(-t * 90.0) * 0.25
        out[i] = (math.sin(ph) * 0.95 + click) * env * amp
    return out


def _snare(dur=0.2, amp=0.3, seed=3):
    n = int(SR * dur)
    rng = random.Random(seed)
    out = [0.0] * n
    lp = 0.0
    for i in range(n):
        t = i / SR
        nz = rng.uniform(-1.0, 1.0)
        lp += (nz - lp) * 0.35
        hp = nz - lp
        env = math.exp(-t * 22.0)
        body = math.sin(TAU * 185.0 * t) * math.exp(-t * 28.0) * 0.35
        out[i] = (hp * 0.65 + body) * env * amp
    return out


def _hat(dur=0.06, amp=0.14, seed=5):
    n = int(SR * dur)
    rng = random.Random(seed)
    out = [0.0] * n
    prev = 0.0
    for i in range(n):
        t = i / SR
        nz = rng.uniform(-1.0, 1.0)
        hp = nz - prev
        prev = nz
        out[i] = hp * math.exp(-t * 70.0) * amp
    return out


def _noise(dur, amp=0.4, decay=3.0, lowpass=0.2, seed=1, attack=0.004,
           sweep=0.0):
    n = max(1, int(SR * dur))
    rng = random.Random(seed)
    out = [0.0] * n
    lp = 0.0
    alpha = lowpass
    for i in range(n):
        t = i / float(n - 1)
        a = _clamp(alpha + sweep * t, 0.01, 0.95)
        lp += (rng.uniform(-1.0, 1.0) - lp) * a
        env = min(1.0, t / attack) * math.exp(-decay * t)
        out[i] = lp * env * amp
    return out


# ============================================================
#  СБОРКА ТРЕКОВ
# ============================================================

class _Buffer:
    def __init__(self, seconds):
        self.n = max(1, int(SR * seconds))
        self.data = [0.0] * self.n

    def add(self, start, samples, gain=1.0):
        if not samples:
            return
        pos = int(start * SR)
        if pos < 0:
            pos = 0
        end = min(self.n, pos + len(samples))
        data = self.data
        for i in range(pos, end):
            data[i] += samples[i - pos] * gain


def _echo(buf, delay=0.3, decay=0.25, repeats=2):
    step = int(delay * SR)
    if step <= 0:
        return
    data = buf.data
    n = len(data)
    for rep in range(1, repeats + 1):
        gain = decay ** rep
        shift = step * rep
        for i in range(shift, n):
            data[i] += data[i - shift] * gain


def _write_wav(path, data, peak=0.88):
    hi = max(1e-6, max(abs(v) for v in data))
    scale = 32767.0 * peak / hi
    frames = array("h", (int(_clamp(v * scale, -32767, 32767)) for v in data))
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(frames.tobytes())


def _build_menu_music():
    """Спокойная кинематографичная тема ангара (бесшовный цикл)."""
    bpm = 74.0
    beat = 60.0 / bpm
    bar = beat * 4.0
    bars = 8
    buf = _Buffer(bar * bars)

    chords = [
        (110.00, (220.00, 261.63, 329.63)),   # Am
        (87.31, (174.61, 220.00, 261.63)),    # F
        (130.81, (261.63, 329.63, 392.00)),   # C
        (98.00, (196.00, 246.94, 293.66)),    # G
        (110.00, (220.00, 261.63, 329.63)),   # Am
        (87.31, (174.61, 220.00, 261.63)),    # F
        (130.81, (261.63, 329.63, 392.00)),   # C
        (82.41, (164.81, 207.65, 246.94)),    # E
    ]

    for index, (root, triad) in enumerate(chords):
        start = index * bar
        # мягкая подушка
        for tone in triad:
            buf.add(start, _tone(tone, bar * 0.99, amp=0.050, kind="warm",
                                 attack=0.55, release=0.85, detune=0.004))
        # низкий бас
        buf.add(start, _tone(root * 0.5, bar * 0.96, amp=0.085,
                             kind="sine", attack=0.25, release=0.7))
        # фортепианное арпеджио
        pattern = (0, 1, 2, 1, 2, 0, 1, 2)
        for step, note in enumerate(pattern):
            freq = triad[note] * (2.0 if step >= 4 else 1.0)
            when = start + step * (bar / 8.0)
            buf.add(when, _tone(freq, bar / 8.0 * 1.9, amp=0.042,
                                kind="piano", attack=0.008, release=0.75))
        # далёкий колокольчик
        if index % 2 == 0:
            buf.add(start + bar * 0.5,
                    _tone(triad[2] * 4.0, bar * 0.5, amp=0.012,
                          kind="sine", attack=0.02, release=0.9))
        if index % 4 == 3:
            buf.add(start, _noise(bar, amp=0.012, decay=2.2,
                                  lowpass=0.05, seed=40 + index))

    _echo(buf, delay=0.41, decay=0.19, repeats=2)
    return buf.data


def _build_combat_music():
    """Боевая тема: барабаны, бас, тревожные стабы (цикл)."""
    bpm = 138.0
    beat = 60.0 / bpm
    bar = beat * 4.0
    bars = 8
    buf = _Buffer(bar * bars)

    progression = [
        (73.42, (146.83, 174.61, 220.00)),    # Dm
        (58.27, (116.54, 146.83, 174.61)),    # Bb
        (87.31, (174.61, 220.00, 261.63)),    # F
        (65.41, (130.81, 164.81, 196.00)),    # C
        (73.42, (146.83, 174.61, 220.00)),    # Dm
        (58.27, (116.54, 146.83, 174.61)),    # Bb
        (87.31, (174.61, 220.00, 261.63)),    # F
        (82.41, (164.81, 207.65, 246.94)),    # E
    ]

    for index, (root, triad) in enumerate(progression):
        start = index * bar
        # бас восьмыми
        for step in range(8):
            f = root * (2.0 if step % 4 == 3 else 1.0)
            buf.add(start + step * (bar / 8.0),
                    _tone(f, bar / 8.0 * 0.92, amp=0.11, kind="saw",
                          attack=0.004, release=0.35))
        # грозный аккорд-стаб на 1 и 3 доле
        for step in (0, 2):
            for tone in triad:
                buf.add(start + step * beat,
                        _tone(tone, beat * 0.72, amp=0.055, kind="square",
                              attack=0.005, release=0.5))
        # тревожный арпеджио-риф
        arp = (0, 1, 2, 1, 2, 0, 2, 1)
        for step in range(16):
            tone = triad[arp[step % len(arp)]] * 2.0
            buf.add(start + step * (bar / 16.0),
                    _tone(tone, bar / 16.0 * 1.1, amp=0.020,
                          kind="sine", attack=0.004, release=0.55))
        # барабаны
        for step in (0, 2):
            buf.add(start + step * beat, _kick(amp=0.62))
        for step in (1, 3):
            buf.add(start + step * beat, _snare(amp=0.30,
                                                seed=10 + index * 8 + step))
        for step in range(8):
            buf.add(start + step * (bar / 8.0),
                    _hat(amp=0.115 if step % 2 else 0.07,
                         seed=30 + index * 10 + step))
        # сирена-намёк на каждый второй такт
        if index % 4 == 2:
            buf.add(start + bar * 0.5,
                    _tone(triad[0] * 2.0, bar * 0.4, amp=0.018,
                          kind="square", attack=0.02, release=0.4,
                          vibrato=0.006, vibrato_rate=7.0))

    _echo(buf, delay=0.28, decay=0.14, repeats=2)
    return buf.data


def _build_launch_music():
    """Короткая тема взлёта: гул, разгон и удар форсажа."""
    duration = 8.2
    buf = _Buffer(duration)

    # низкий гул двигателей
    for f, a in ((41.2, 0.12), (55.0, 0.07), (82.4, 0.04)):
        buf.add(0.0, _tone(f, duration, amp=a, kind="warm",
                           attack=0.8, release=1.8, detune=0.01))
    buf.add(0.0, _noise(duration, amp=0.045, decay=0.0,
                        lowpass=0.035, seed=90, attack=0.6, sweep=0.10))

    # нарастающий рокот
    for start, amp in ((0.0, 0.05), (2.0, 0.09), (4.0, 0.15)):
        buf.add(start, _noise(duration - start, amp=amp, decay=0.02,
                              lowpass=0.06, seed=91 + int(start),
                              attack=0.25, sweep=0.16))

    # тревожный ритм
    beat = 60.0 / 128.0
    for i in range(int(6.4 / beat)):
        if i % 2 == 0:
            buf.add(i * beat, _kick(amp=0.4))
        if i % 4 == 3:
            buf.add(i * beat, _snare(amp=0.18, seed=200 + i))
        buf.add(i * beat, _hat(amp=0.08, seed=300 + i))

    # подъём тона
    buf.add(0.0, _tone(110.0, 6.4, amp=0.06, kind="saw",
                       attack=0.1, release=0.15, vibrato=0.02,
                       vibrato_rate=3.0))
    buf.add(1.6, _tone(220.0, 4.8, amp=0.045, kind="warm",
                       attack=0.5, release=0.2))
    buf.add(3.2, _tone(329.63, 3.2, amp=0.05, kind="warm",
                       attack=0.4, release=0.2))
    # финальный удар
    buf.add(6.55, _noise(1.5, amp=0.5, decay=4.5, lowpass=0.12,
                         seed=777, attack=0.002))
    buf.add(6.55, _kick(0.6, amp=0.7))
    buf.add(6.55, _tone(82.4, 1.4, amp=0.18, kind="warm",
                        attack=0.002, release=1.0))

    _echo(buf, delay=0.36, decay=0.2, repeats=2)
    return buf.data


# ============================================================
#  ЗВУКОВЫЕ ЭФФЕКТЫ
# ============================================================

def _sfx_shot(kind="light"):
    if kind == "heavy":
        dur, amp, base = 0.16, 0.72, 190.0
    elif kind == "rail":
        dur, amp, base = 0.22, 0.7, 1500.0
    elif kind == "plasma":
        dur, amp, base = 0.16, 0.55, 620.0
    else:
        dur, amp, base = 0.09, 0.55, 310.0
    n = int(SR * dur)
    rng = random.Random(11 if kind == "light" else 12)
    out = [0.0] * n
    ph = 0.0
    lp = 0.0
    for i in range(n):
        t = i / SR
        f = base * (1.0 + 1.8 * math.exp(-t * 55.0))
        ph += TAU * f / SR
        nz = rng.uniform(-1.0, 1.0)
        lp += (nz - lp) * 0.35
        env = math.exp(-t * (34.0 if kind != "heavy" else 20.0))
        s = math.sin(ph) * 0.8 + lp * 0.55
        if kind == "rail":
            s += math.sin(ph * 2.4) * 0.2
        out[i] = s * env * amp
    return out


def _sfx_explosion(big=False):
    dur = 1.6 if big else 0.8
    amp = 0.9 if big else 0.72
    n = int(SR * dur)
    rng = random.Random(21 if big else 22)
    out = [0.0] * n
    lp = 0.0
    ph = 0.0
    for i in range(n):
        t = i / SR
        nz = rng.uniform(-1.0, 1.0)
        lp += (nz - lp) * (0.13 if big else 0.2)
        f = 62.0 * math.exp(-t * 2.0) + 32.0
        ph += TAU * f / SR
        rumble = math.sin(ph) * math.exp(-t * 2.4) * 0.75
        crack = nz * math.exp(-t * 45.0) * 0.4
        env = min(1.0, t / 0.004)
        out[i] = (lp * 1.15 + rumble + crack) * env * amp
    if big:
        second = _sfx_explosion(False)
        start = int(0.24 * SR)
        for i, v in enumerate(second):
            if start + i < n:
                out[start + i] += v * 0.55
    return out


def _sfx_missile():
    n = int(SR * 0.75)
    rng = random.Random(31)
    out = [0.0] * n
    lp = 0.0
    ph = 0.0
    for i in range(n):
        t = i / SR
        nz = rng.uniform(-1.0, 1.0)
        lp += (nz - lp) * (0.08 + 0.25 * t)
        f = 180.0 + 640.0 * t
        ph += TAU * f / SR
        env = min(1.0, t / 0.02) * math.exp(-t * 2.6)
        out[i] = (lp * 0.9 + math.sin(ph) * 0.2) * env * 0.55
    return out


def _sfx_hit():
    n = int(SR * 0.25)
    out = [0.0] * n
    for i in range(n):
        t = i / SR
        env = math.exp(-t * 26.0)
        s = (math.sin(TAU * 720.0 * t) * 0.4
             + math.sin(TAU * 1180.0 * t) * 0.25
             + math.sin(TAU * 320.0 * t) * 0.3)
        out[i] = s * env * 0.55
    return out


def _sfx_pickup():
    notes = (523.25, 659.25, 783.99, 1046.5)
    out = []
    for i, f in enumerate(notes):
        out += _tone(f, 0.12, amp=0.35, kind="sine", attack=0.004,
                     release=0.6)
        out += [0.0] * int(SR * 0.025)
    return out


def _sfx_shield():
    n = int(SR * 0.55)
    out = [0.0] * n
    ph = 0.0
    rng = random.Random(44)
    lp = 0.0
    for i in range(n):
        t = i / SR
        f = 220.0 + 900.0 * t
        ph += TAU * f / SR
        lp += (rng.uniform(-1.0, 1.0) - lp) * 0.2
        env = min(1.0, t / 0.03) * math.exp(-t * 4.0)
        out[i] = (math.sin(ph) * 0.5 + lp * 0.4) * env * 0.4
    return out


def _sfx_warning():
    n = int(SR * 1.35)
    out = [0.0] * n
    for i in range(n):
        t = i / SR
        f = 620.0 if int(t * 5.5) % 2 == 0 else 880.0
        env = min(1.0, (n - i) / (SR * 0.12)) * min(1.0, i / (SR * 0.06))
        out[i] = math.sin(TAU * f * t) * env * 0.3
    return out


def _sfx_click():
    return _tone(880.0, 0.05, amp=0.25, kind="square",
                 attack=0.002, release=0.5)


def _sfx_door():
    dur = 1.6
    n = int(SR * dur)
    rng = random.Random(55)
    out = [0.0] * n
    lp = 0.0
    ph = 0.0
    for i in range(n):
        t = i / SR
        nz = rng.uniform(-1.0, 1.0)
        lp += (nz - lp) * 0.08
        f = 70.0 + 45.0 * math.sin(TAU * 0.7 * t)
        ph += TAU * f / SR
        env = min(1.0, t / 0.2) * min(1.0, (dur - t) / 0.4)
        out[i] = (math.sin(ph) * 0.30 + lp * 0.55) * env * 0.5
    return out


def _sfx_catapult():
    dur = 1.5
    n = int(SR * dur)
    rng = random.Random(66)
    out = [0.0] * n
    lp = 0.0
    ph = 0.0
    for i in range(n):
        t = i / SR
        nz = rng.uniform(-1.0, 1.0)
        lp += (nz - lp) * (0.3 * (1.0 - t / dur) + 0.03)
        f = 45.0 + 35.0 * math.exp(-t * 2.0)
        ph += TAU * f / SR
        env = min(1.0, t / 0.01) * math.exp(-t * 1.7)
        out[i] = (lp * 0.9 + math.sin(ph) * 0.5) * env * 0.9
    return out


def _sfx_engine_start():
    dur = 1.8
    n = int(SR * dur)
    rng = random.Random(77)
    out = [0.0] * n
    lp = 0.0
    ph = 0.0
    for i in range(n):
        t = i / SR
        nz = rng.uniform(-1.0, 1.0)
        lp += (nz - lp) * 0.035
        f = 34.0 + 38.0 * (t / dur)
        ph += TAU * f / SR
        env = min(1.0, t / 0.5) * min(1.0, (dur - t) / 0.2)
        out[i] = (math.sin(ph) * 0.4 + lp * 0.6) * env * 0.55
    return out


def _sfx_whoosh():
    return _noise(0.9, amp=0.6, decay=2.4, lowpass=0.12, seed=88,
                  attack=0.05, sweep=0.20)


def _sfx_gameover():
    out = []
    for f in (392.0, 329.63, 261.63, 196.0):
        out += _tone(f, 0.35, amp=0.3, kind="warm", attack=0.01,
                     release=0.7)
    return out


def _sfx_victory():
    out = []
    for f, d in ((523.25, 0.18), (659.25, 0.18), (783.99, 0.18),
                 (1046.5, 0.5)):
        out += _tone(f, d, amp=0.3, kind="warm", attack=0.005,
                     release=0.5)
    return out


def _sfx_bomb():
    out = _sfx_explosion(big=True)
    out += _noise(0.6, amp=0.3, decay=3.0, lowpass=0.2, seed=99,
                  attack=0.2)
    return out


def _sfx_no_ammo():
    return _tone(180.0, 0.1, amp=0.18, kind="square",
                 attack=0.002, release=0.6)


def _sfx_enemy_shot():
    return [v * 0.45 for v in _sfx_shot("light")]


# имя -> (функция, длительность цикла, громкость)
SFX_BUILDERS = {
    "shot": (lambda: _sfx_shot("light"), 0, 0.55),
    "shot_heavy": (lambda: _sfx_shot("heavy"), 0, 0.7),
    "shot_rail": (lambda: _sfx_shot("rail"), 0, 0.75),
    "shot_plasma": (lambda: _sfx_shot("plasma"), 0, 0.55),
    "enemy_shot": (_sfx_enemy_shot, 0, 0.35),
    "explosion": (lambda: _sfx_explosion(False), 0, 0.75),
    "explosion_big": (lambda: _sfx_explosion(True), 0, 0.9),
    "missile": (_sfx_missile, 0, 0.6),
    "hit": (_sfx_hit, 0, 0.65),
    "pickup": (_sfx_pickup, 0, 0.6),
    "shield": (_sfx_shield, 0, 0.55),
    "warning": (_sfx_warning, 0, 0.55),
    "click": (_sfx_click, 0, 0.4),
    "door": (_sfx_door, 0, 0.55),
    "catapult": (_sfx_catapult, 0, 0.8),
    "engine_start": (_sfx_engine_start, 0, 0.65),
    "whoosh": (_sfx_whoosh, 0, 0.5),
    "gameover": (_sfx_gameover, 0, 0.6),
    "victory": (_sfx_victory, 0, 0.6),
    "bomb": (_sfx_bomb, 0, 0.95),
    "no_ammo": (_sfx_no_ammo, 0, 0.45),
}

MUSIC_BUILDERS = {
    "menu": (_build_menu_music, True),
    "combat": (_build_combat_music, True),
    "launch": (_build_launch_music, False),
}


def _asset_path(name, ext="wav"):
    return AUDIO_DIR / f"{name}_v{CACHE_VERSION}.{ext}"


def ensure_assets(force=False):
    """Создаёт недостающие wav-файлы. Возвращает True, если всё на месте."""
    try:
        AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False

    ok = True
    for name, (builder, loop) in MUSIC_BUILDERS.items():
        path = _asset_path(name)
        if force or not path.exists():
            try:
                data = builder()
                _write_wav(path, data, peak=0.82)
            except Exception:
                ok = False
    for name, (builder, loops, volume) in SFX_BUILDERS.items():
        path = _asset_path(name)
        if force or not path.exists():
            try:
                data = builder()
                _write_wav(path, data, peak=0.9)
            except Exception:
                ok = False
    return ok


def cache_ready():
    """True, если все звуковые файлы уже синтезированы и лежат в кэше."""
    try:
        for name in MUSIC_BUILDERS:
            if not _asset_path(name).exists():
                return False
        for name in SFX_BUILDERS:
            if not _asset_path(name).exists():
                return False
    except OSError:
        return False
    return True


# ============================================================
#  ДВИЖОК
# ============================================================

class AudioEngine:
    def __init__(self, save_data=None):
        self.available = False
        self.music_enabled = True
        self.sfx_enabled = True
        if isinstance(save_data, dict):
            self.music_enabled = bool(save_data.get("music", True))
            self.sfx_enabled = bool(save_data.get("sfx", True))

        self.current_music = None
        self.loaded_music = None
        self.music_volume = MUSIC_VOLUME
        self.sfx_volume = SFX_VOLUME
        if isinstance(save_data, dict):
            try:
                self.music_volume = _clamp(
                    float(save_data.get("music_vol", MUSIC_VOLUME)), 0.0, 1.0)
                self.sfx_volume = _clamp(
                    float(save_data.get("sfx_vol", SFX_VOLUME)), 0.0, 1.0)
            except (TypeError, ValueError):
                self.music_volume = MUSIC_VOLUME
                self.sfx_volume = SFX_VOLUME
        self._last_play = {}
        self._sounds = {}
        self._channels = 24

        try:
            if pygame.mixer.get_init() is None:
                pygame.mixer.init(frequency=SR, size=-16, channels=1,
                                  buffer=512)
            pygame.mixer.set_num_channels(self._channels)
            self.available = ensure_assets()
        except (pygame.error, OSError):
            self.available = False
            return

        if not self.available:
            return

        for name in SFX_BUILDERS:
            path = _asset_path(name)
            try:
                self._sounds[name] = pygame.mixer.Sound(str(path))
            except pygame.error:
                continue

    # ---------- музыка ----------

    def play_music(self, name, loop=True, fade_ms=550):
        self.current_music = name
        if not self.available or not self.music_enabled:
            return
        path = _asset_path(name)
        if not path.exists():
            return
        try:
            if self.loaded_music != name:
                pygame.mixer.music.load(str(path))
                self.loaded_music = name
            pygame.mixer.music.set_volume(self.music_volume)
            pygame.mixer.music.play(-1 if loop else 0, fade_ms=fade_ms)
        except pygame.error:
            self.available = False

    def stop_music(self, fade_ms=300):
        if not self.available:
            return
        try:
            if fade_ms:
                pygame.mixer.music.fadeout(fade_ms)
            else:
                pygame.mixer.music.stop()
        except pygame.error:
            pass

    def set_music_enabled(self, enabled):
        self.music_enabled = bool(enabled)
        if not self.available:
            return
        if self.music_enabled:
            if self.current_music:
                self.play_music(self.current_music, fade_ms=300)
        else:
            self.stop_music(250)

    def toggle_music(self):
        self.set_music_enabled(not self.music_enabled)
        return self.music_enabled

    def set_sfx_enabled(self, enabled):
        self.sfx_enabled = bool(enabled)

    def set_music_volume(self, value):
        self.music_volume = _clamp(float(value), 0.0, 1.0)
        if self.available:
            try:
                pygame.mixer.music.set_volume(self.music_volume)
            except pygame.error:
                pass

    def set_sfx_volume(self, value):
        self.sfx_volume = _clamp(float(value), 0.0, 1.0)

    def toggle_sfx(self):
        self.sfx_enabled = not self.sfx_enabled
        return self.sfx_enabled

    # ---------- эффекты ----------

    def play(self, name, volume=1.0, loops=0, throttle=True):
        if not self.available or not self.sfx_enabled:
            return None
        sound = self._sounds.get(name)
        if sound is None:
            return None
        if throttle and loops == 0:
            now = pygame.time.get_ticks()
            interval = 35 if name in ("shot", "shot_heavy", "shot_rail",
                                      "shot_plasma", "enemy_shot") else 55
            if name in ("explosion", "explosion_big"):
                interval = 90
            if now - self._last_play.get(name, -100000) < interval:
                return None
            self._last_play[name] = now
        try:
            channel = sound.play(loops=loops)
            if channel is not None:
                channel.set_volume(_clamp(self.sfx_volume * volume, 0.0, 1.0))
            return channel
        except pygame.error:
            return None

    def stop_all_sfx(self):
        if not self.available:
            return
        try:
            pygame.mixer.stop()
        except pygame.error:
            pass
