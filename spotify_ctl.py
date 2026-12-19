"""Control de Spotify para el despertar de Jarvis (Windows, sin API de Spotify).

- play_on_right_monitor(): abre Spotify, reproduce la pista y mueve la ventana
  maximizada al monitor que está más a la derecha.
  para que Jarvis pueda escuchar y hablar por encima de la música.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as W
import logging
import os
import time

# Back In Black — AC/DC (álbum "Iron Man 2")
TRACK_URI = "spotify:track:2iEGj7kAwH7HAa5epwYwLB"
TRACK_TITLE = "Back In Black"
IDLE_TITLES = {"spotify", "spotify premium", "spotify free"}

log = logging.getLogger("clap_wake.spotify")
_u = ctypes.windll.user32
_k = ctypes.windll.kernel32

# Coordenadas en píxeles reales aunque Windows use escalado (125 %, etc.).
try:
    _u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
except Exception:
    pass

SW_RESTORE, SW_MAXIMIZE = 9, 3
VK_MEDIA_PLAY_PAUSE = 0xB3


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", W.DWORD),
        ("rcMonitor", W.RECT),
        ("rcWork", W.RECT),
        ("dwFlags", W.DWORD),
    ]


def _process_path(hwnd: int) -> str:
    pid = W.DWORD()
    _u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    hp = _k.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
    if not hp:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        n = W.DWORD(520)
        if _k.QueryFullProcessImageNameW(hp, 0, buf, ctypes.byref(n)):
            return buf.value
        return ""
    finally:
        _k.CloseHandle(hp)


def spotify_window() -> tuple[int, str] | None:
    """Ventana principal de Spotify: (hwnd, título) o None."""
    found: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    def _cb(hwnd, _):
        if _u.IsWindowVisible(hwnd) and _process_path(hwnd).lower().endswith(
            "spotify.exe"
        ):
            title = ctypes.create_unicode_buffer(256)
            _u.GetWindowTextW(hwnd, title, 256)
            if title.value:
                found.append((hwnd, title.value))
        return True

    _u.EnumWindows(_cb, 0)
    return found[0] if found else None


def is_playing() -> bool:
    win = spotify_window()
    return bool(win) and win[1].strip().lower() not in IDLE_TITLES


def rightmost_monitor_work_area() -> W.RECT | None:
    monitors: list[_MONITORINFO] = []

    @ctypes.WINFUNCTYPE(W.BOOL, W.HMONITOR, W.HDC, ctypes.POINTER(W.RECT), W.LPARAM)
    def _cb(hmon, _hdc, _rect, _):
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(_MONITORINFO)
        if _u.GetMonitorInfoW(hmon, ctypes.byref(info)):
            monitors.append(info)
        return True

    _u.EnumDisplayMonitors(None, None, _cb, 0)
    if len(monitors) < 2:
        return None  # sólo hay una pantalla: se queda donde está
    return max(monitors, key=lambda m: m.rcMonitor.left).rcWork


def move_to_right_monitor(hwnd: int) -> None:
    area = rightmost_monitor_work_area()
    if area is None:
        log.info("Sólo hay un monitor; Spotify se queda en el principal")
        return
    _u.ShowWindow(hwnd, SW_RESTORE)
    _u.SetWindowPos(
        hwnd,
        None,
        area.left,
        area.top,
        area.right - area.left,
        area.bottom - area.top,
        0x0004 | 0x0010,  # SWP_NOZORDER | SWP_NOACTIVATE
    )
    _u.ShowWindow(hwnd, SW_MAXIMIZE)


def play_on_right_monitor(timeout: float = 20.0) -> bool:
    """Reproduce la pista y coloca Spotify en el monitor derecho."""
    os.startfile(TRACK_URI)  # abre Spotify si está cerrado y reproduce
    deadline = time.monotonic() + timeout
    moved = False
    pressed_play = False
    while time.monotonic() < deadline:
        win = spotify_window()
        if win:
            hwnd, title = win
            if not moved:
                time.sleep(0.5)  # deja que Chromium termine de crear la ventana
                move_to_right_monitor(hwnd)
                moved = True
            if TRACK_TITLE.lower() in title.lower():
                log.info("Spotify reproduciendo: %s", title)
                return True
            # Si a los 10 s la pista está cargada pero en pausa, pulsa play.
            if (
                not pressed_play
                and time.monotonic() > deadline - timeout / 2
                and title.strip().lower() in IDLE_TITLES
            ):
                _u.keybd_event(VK_MEDIA_PLAY_PAUSE, 0, 0, 0)
                _u.keybd_event(VK_MEDIA_PLAY_PAUSE, 0, 2, 0)
                pressed_play = True
        time.sleep(0.3)
    log.warning("Spotify no empezó a reproducir %s a tiempo", TRACK_TITLE)
    return False
