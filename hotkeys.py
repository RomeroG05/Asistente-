"""Atajos de teclado globales (funcionan aunque la ventana de Jarvis no esté delante).

Usa RegisterHotKey de Windows en un hilo propio. Los atajos se escriben como en la
interfaz: "Ctrl+Alt+M", "Ctrl+Shift+F9", "F8"... Si Windows u otro programa ya usa una
combinación, `set()` devuelve el error para mostrarlo en Configuración.
"""

from __future__ import annotations

import ctypes
import logging
import queue
import threading
from collections.abc import Callable
from ctypes import wintypes as wt

log = logging.getLogger("clap_wake.hotkeys")

_MODS = {"ctrl": 0x2, "alt": 0x1, "shift": 0x4, "win": 0x8}
_NOREPEAT = 0x4000
_NAMED = {
    "space": 0x20, "espacio": 0x20, "pause": 0x13, "pausa": 0x13, "insert": 0x2D, "delete": 0x2E,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "up": 0x26, "down": 0x28,
    "left": 0x25, "right": 0x27, "scrolllock": 0x91,
}
WM_HOTKEY = 0x0312


def parse(combo: str) -> tuple[int, int] | None:
    """("Ctrl+Alt+M") -> (modificadores, tecla virtual); None si no es válido."""
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    if not parts:
        return None
    mods = 0
    for p in parts[:-1]:
        if p not in _MODS:
            return None
        mods |= _MODS[p]
    key = parts[-1]
    if len(key) == 1 and (key.isalpha() or key.isdigit()):
        vk = ord(key.upper())
    elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x6F + int(key[1:])
    elif key in _NAMED:
        vk = _NAMED[key]
    else:
        return None
    if not mods and not (0x70 <= vk <= 0x87 or vk in (0x13, 0x91)):
        return None  # una letra sola sin Ctrl/Alt se dispararía al escribir
    return mods, vk


class Hotkeys:
    def __init__(self) -> None:
        self._actions: dict[int, Callable[[], None]] = {}
        self._jobs: queue.Queue = queue.Queue()
        self._thread_id = 0
        threading.Thread(target=self._run, daemon=True, name="hotkeys").start()

    def set(self, bindings: dict[str, tuple[str, Callable[[], None]]]) -> dict[str, str]:
        """Cambia todos los atajos. `bindings`: nombre -> (combinación, acción).
        Devuelve nombre -> error para los que no se pudieron registrar."""
        done = threading.Event()
        result: dict[str, str] = {}
        self._jobs.put((bindings, result, done))
        ctypes.windll.user32.PostThreadMessageW(self._thread_id, 0x0400, 0, 0)  # despierta el hilo
        done.wait(3)
        return result

    def _run(self) -> None:
        u = ctypes.windll.user32
        self._thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        msg = wt.MSG()
        while True:
            while not self._jobs.empty():
                self._apply(*self._jobs.get())
            if u.MsgWaitForMultipleObjects(0, None, False, 200, 0x04FF) == 0x102:  # timeout
                continue
            while u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                if msg.message == WM_HOTKEY and (fn := self._actions.get(msg.wParam)):
                    try:
                        fn()
                    except Exception:
                        log.exception("Atajo de teclado")

    def _apply(self, bindings, result: dict[str, str], done: threading.Event) -> None:
        u = ctypes.windll.user32
        for hid in list(self._actions):
            u.UnregisterHotKey(None, hid)
        self._actions.clear()
        used: dict[tuple[int, int], str] = {}
        for i, (name, (combo, fn)) in enumerate(bindings.items(), start=1):
            if not combo:
                continue
            parsed = parse(combo)
            if parsed is None:
                result[name] = "combinación no válida"
                continue
            if parsed in used:
                result[name] = f"ya se usa para {used[parsed]}"
                continue
            if u.RegisterHotKey(None, i, parsed[0] | _NOREPEAT, parsed[1]):
                self._actions[i] = fn
                used[parsed] = name
                log.info("Atajo %s: %s", combo, name)
            else:
                result[name] = "otro programa ya usa esa combinación"
        done.set()
