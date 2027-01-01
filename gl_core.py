# -*- coding: utf-8 -*-
"""Единый OpenGL-контекст игры.

Все модули, рисующие на видеокарте (мир, модели самолётов, частицы,
взрывы), работают через один offscreen-контекст, который живёт в
отдельном потоке.  Это принципиально: «текущий контекст» в OpenGL —
свойство потока, а окно Pygame (SDL_Renderer) держит в главном потоке
свой собственный.  Если их смешать, драйвер X11/GLX роняет процесс
(BadAccess в glXMakeCurrent), а на других системах гаснет окно.

    import gl_core
    if gl_core.available():
        surface = gl_core.run(func, *args)   # func выполнится в GL-потоке

Если OpenGL 3.3 или moderngl нет, available() вернёт False и вся игра
переходит на программную отрисовку.  SKY_NO_GL=1 отключает GPU вручную.
"""

from __future__ import annotations

import atexit
import os
import queue
import sys
import threading

try:
    import moderngl
except Exception:  # noqa: BLE001
    moderngl = None

_lock = threading.Lock()
_worker = None
_failed = False
error = None
renderer_name = ""


class _Job:
    __slots__ = ("func", "args", "kwargs", "result", "exc", "done")

    def __init__(self, func, args, kwargs):
        self.func, self.args, self.kwargs = func, args, kwargs
        self.result = None
        self.exc = None
        self.done = threading.Event()


class _Worker(threading.Thread):
    def __init__(self):
        super().__init__(name="sky-gl", daemon=True)
        self.jobs = queue.SimpleQueue()
        self.ready = threading.Event()
        self.ctx = None
        self.error = None
        self.name_str = ""

    def _create(self):
        if sys.platform.startswith("linux"):
            attempts = ({"backend": "egl"}, {})
        else:
            attempts = ({},)
        last = None
        for kwargs in attempts:
            try:
                return moderngl.create_standalone_context(require=330, **kwargs)
            except Exception as exc:  # noqa: BLE001
                last = exc
        raise RuntimeError("OpenGL 3.3 недоступен: %r" % (last,))

    def run(self):
        try:
            self.ctx = self._create()
            self.name_str = str(self.ctx.info.get("GL_RENDERER", ""))
        except Exception as exc:  # noqa: BLE001
            self.error = repr(exc)
            self.ready.set()
            return
        self.ready.set()
        while True:
            job = self.jobs.get()
            if job is None:
                break
            try:
                job.result = job.func(*job.args, **job.kwargs)
            except BaseException as exc:  # noqa: BLE001
                job.exc = exc
            job.done.set()
        try:
            self.ctx.release()
        except Exception:  # noqa: BLE001
            pass


def _start():
    global _worker, _failed, error, renderer_name
    with _lock:
        if _worker is not None or _failed:
            return
        if moderngl is None or os.environ.get("SKY_NO_GL") == "1":
            _failed = True
            error = "moderngl недоступен или отключён"
            return
        worker = _Worker()
        worker.start()
        worker.ready.wait(15)
        if worker.ctx is None:
            _failed = True
            error = worker.error or "таймаут создания контекста"
            return
        soft = any(s in worker.name_str.lower()
                   for s in ("llvmpipe", "softpipe", "swiftshader", "gdi generic"))
        if soft and os.environ.get("SKY_FORCE_GL") != "1":
            # программный OpenGL медленнее нашего собственного 2D-режима
            _failed = True
            error = "программный OpenGL: " + worker.name_str
            worker.jobs.put(None)
            return
        renderer_name = worker.name_str
        _worker = worker


def available():
    if _worker is None and not _failed:
        _start()
    return _worker is not None


def context():
    """Контекст moderngl. Обращаться к нему можно только внутри run()."""
    return _worker.ctx if available() else None


def run(func, *args, **kwargs):
    """Выполняет func в GL-потоке и возвращает результат."""
    if not available():
        raise RuntimeError("OpenGL недоступен: %s" % (error,))
    if threading.current_thread() is _worker:
        return func(*args, **kwargs)
    job = _Job(func, args, kwargs)
    _worker.jobs.put(job)
    while not job.done.wait(5.0):
        if not _worker.is_alive():
            raise RuntimeError("GL-поток остановлен")
    if job.exc is not None:
        raise job.exc
    return job.result


def shutdown():
    global _worker, _failed
    if _worker is not None:
        _worker.jobs.put(None)
        _worker.join(2.0)
        _worker = None
        _failed = True


atexit.register(shutdown)


_flush = None


def flush():
    """Отправляет накопленные команды видеокарте, не дожидаясь результата.

    Без этого драйвер держит их у себя до первого чтения, и весь кадр
    считается уже тогда, когда его ждёт процессор. Вызывать в GL-потоке.
    """
    global _flush
    if _flush is None:
        import ctypes
        import sys
        _flush = lambda: None                                 # noqa: E731
        try:
            if sys.platform == "win32":
                lib = ctypes.WinDLL("opengl32")
            else:
                lib = ctypes.CDLL("/System/Library/Frameworks/OpenGL.framework/OpenGL"
                                  if sys.platform == "darwin" else "libGL.so.1")
            func = lib.glFlush
            func.restype, func.argtypes = None, []
            _flush = func
        except (OSError, AttributeError):
            pass
    _flush()
