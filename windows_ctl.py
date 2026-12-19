"""Ventanas y monitores: mover entre pantallas, maximizar, minimizar, media pantalla
y llevar la pestaña actual del navegador a otro monitor.

Las ventanas llegan como (hwnd, título normalizado, exe) en orden Z (la primera es la
que está más arriba), tal como las da Actions._windows().
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as W
import logging
import subprocess
import time

log = logging.getLogger("clap_wake.windows")
_u = ctypes.windll.user32
_k = ctypes.windll.kernel32

try:  # coordenadas en píxeles reales aunque Windows escale (125 %...)
    _u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    pass

SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE = 3, 6, 9
SWP_NOZORDER, SWP_NOACTIVATE = 0x0004, 0x0010
BROWSERS = {"chrome", "msedge", "brave", "firefox", "opera", "vivaldi"}

_u.GetClipboardData.restype = W.HANDLE
_u.SetClipboardData.argtypes = [W.UINT, W.HANDLE]
_u.SetClipboardData.restype = W.HANDLE
_k.GlobalAlloc.restype = W.HGLOBAL
_k.GlobalAlloc.argtypes = [W.UINT, ctypes.c_size_t]
_k.GlobalLock.restype = W.LPVOID
_k.GlobalLock.argtypes = [W.HGLOBAL]
_k.GlobalUnlock.argtypes = [W.HGLOBAL]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", W.DWORD), ("rcMonitor", W.RECT), ("rcWork", W.RECT), ("dwFlags", W.DWORD)]


# --- monitores -------------------------------------------------------------------
def monitors() -> list[dict]:
    """Pantallas de izquierda a derecha: {'work': (l, t, r, b), 'primary': bool, 'h': HMONITOR}."""
    found: list[dict] = []

    @ctypes.WINFUNCTYPE(W.BOOL, W.HMONITOR, W.HDC, ctypes.POINTER(W.RECT), W.LPARAM)
    def cb(hmon, _hdc, _rect, _):
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(_MONITORINFO)
        if _u.GetMonitorInfoW(hmon, ctypes.byref(info)):
            w = info.rcWork
            found.append({"work": (w.left, w.top, w.right, w.bottom),
                          "primary": bool(info.dwFlags & 1), "h": hmon})
        return True

    _u.EnumDisplayMonitors(None, None, cb, 0)
    return sorted(found, key=lambda m: m["work"][0])


def monitor_of(hwnd: int, mons: list[dict]) -> int:
    h = _u.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
    return next((i for i, m in enumerate(mons) if m["h"] == h), 0)


def resolve_monitor(spec: str, current: int, mons: list[dict]) -> int | None:
    """'izquierdo', 'derecho', 'principal', 'secundario', '2', 'otro'... -> índice."""
    s = spec.strip().lower()
    n = len(mons)
    if n == 0:
        return None
    if any(w in s for w in ("izquierd", "left")):
        return 0
    if any(w in s for w in ("derech", "right")):
        return n - 1
    if any(w in s for w in ("principal", "portatil", "laptop", "primario")):
        return next((i for i, m in enumerate(mons) if m["primary"]), 0)
    if any(w in s for w in ("secundari", "externo", "segundo")):
        return next((i for i, m in enumerate(mons) if not m["primary"]), (current + 1) % n)
    digits = "".join(c for c in s if c.isdigit())
    if digits:
        i = int(digits) - 1
        return i if 0 <= i < n else None
    if not s or any(w in s for w in ("otro", "siguiente", "cambia", "next")):
        return (current + 1) % n
    return None


# --- ventanas ------------------------------------------------------------------------
def _rect(hwnd: int) -> tuple[int, int, int, int]:
    r = W.RECT()
    _u.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def _place(hwnd: int, x: int, y: int, w: int, h: int) -> None:
    _u.SetWindowPos(hwnd, None, x, y, w, h, SWP_NOZORDER | SWP_NOACTIVATE)


def move_to_monitor(hwnd: int, index: int, mons: list[dict], maximize: bool | None = None) -> None:
    """Lleva la ventana a otra pantalla conservando su tamaño relativo (o maximizada)."""
    was_max = bool(_u.IsZoomed(hwnd))
    src = mons[monitor_of(hwnd, mons)]["work"]
    dst = mons[index]["work"]
    _u.ShowWindow(hwnd, SW_RESTORE)
    l, t, r, b = _rect(hwnd)
    sw, sh = src[2] - src[0], src[3] - src[1]
    dw, dh = dst[2] - dst[0], dst[3] - dst[1]
    # Misma posición y tamaño proporcionales en la pantalla de destino.
    x = dst[0] + int((l - src[0]) * dw / max(1, sw))
    y = dst[1] + int((t - src[1]) * dh / max(1, sh))
    w = min(dw, int((r - l) * dw / max(1, sw)))
    h = min(dh, int((b - t) * dh / max(1, sh)))
    _place(hwnd, max(dst[0], min(x, dst[2] - w)), max(dst[1], min(y, dst[3] - h)), w, h)
    if maximize or (maximize is None and was_max):
        _u.ShowWindow(hwnd, SW_MAXIMIZE)


def snap(hwnd: int, side: str, mons: list[dict]) -> None:
    """Media pantalla izquierda o derecha en la pantalla donde esté."""
    l, t, r, b = mons[monitor_of(hwnd, mons)]["work"]
    _u.ShowWindow(hwnd, SW_RESTORE)
    half = (r - l) // 2
    _place(hwnd, l if side == "izquierda" else l + half, t, half, b - t)


def focus(hwnd: int) -> bool:
    if _u.IsIconic(hwnd):
        _u.ShowWindow(hwnd, SW_RESTORE)
    # Windows sólo deja cambiar el foco a quien acaba de recibir una pulsación: Alt vacío.
    _u.keybd_event(0x12, 0, 0, 0)
    _u.keybd_event(0x12, 0, 2, 0)
    _u.SetForegroundWindow(hwnd)
    time.sleep(0.25)
    return _u.GetForegroundWindow() == hwnd


# --- pestaña del navegador a otro monitor -----------------------------------------------
def _get_clipboard() -> str | None:
    if not _u.OpenClipboard(None):
        return None
    try:
        h = _u.GetClipboardData(13)  # CF_UNICODETEXT
        if not h:
            return None
        p = _k.GlobalLock(h)
        try:
            return ctypes.wstring_at(p)
        finally:
            _k.GlobalUnlock(h)
    finally:
        _u.CloseClipboard()


def _clear_clipboard() -> None:
    if _u.OpenClipboard(None):
        _u.EmptyClipboard()
        _u.CloseClipboard()


def _set_clipboard(text: str) -> None:
    if not _u.OpenClipboard(None):
        return
    try:
        _u.EmptyClipboard()
        data = ctypes.create_unicode_buffer(text)
        size = ctypes.sizeof(data)
        h = _k.GlobalAlloc(0x0002, size)  # GMEM_MOVEABLE
        p = _k.GlobalLock(h)
        ctypes.memmove(p, data, size)
        _k.GlobalUnlock(h)
        _u.SetClipboardData(13, h)
    finally:
        _u.CloseClipboard()


def _keys(*vks: int) -> None:
    for vk in vks:
        _u.keybd_event(vk, 0, 0, 0)
    for vk in reversed(vks):
        _u.keybd_event(vk, 0, 2, 0)
    time.sleep(0.12)


def _exe_path(hwnd: int) -> str:
    pid = W.DWORD()
    _u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    hp = _k.OpenProcess(0x1000, False, pid.value)
    if not hp:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        n = W.DWORD(520)
        return buf.value if _k.QueryFullProcessImageNameW(hp, 0, buf, ctypes.byref(n)) else ""
    finally:
        _k.CloseHandle(hp)


def tab_to_monitor(hwnd: int, exe: str, index: int, mons: list[dict], list_windows) -> str:
    """Lleva la pestaña activa de un navegador a una ventana nueva en otra pantalla.

    Copia su dirección (Ctrl+L, Ctrl+C), cierra la pestaña (Ctrl+W) y la abre en una
    ventana nueva, maximizada en el destino. El portapapeles del usuario se restaura.
    Devuelve "" si fue bien o el motivo del fallo.
    """
    path = _exe_path(hwnd)  # antes de nada: si la pestaña era la única, la ventana desaparece
    if not path:
        return "no encuentro el ejecutable del navegador"
    if not focus(hwnd):
        return "no pude poner el navegador delante"
    saved = _get_clipboard()
    _set_clipboard("")
    try:
        _keys(0x11, 0x4C)  # Ctrl+L: barra de direcciones
        _keys(0x11, 0x43)  # Ctrl+C
        time.sleep(0.15)
        url = (_get_clipboard() or "").strip()
        _keys(0x1B)  # Esc: deja la barra como estaba
        if not url or " " in url or len(url) > 4000:
            return "no pude leer la dirección de la pestaña"
        if _u.GetForegroundWindow() != hwnd:
            return "el navegador perdió el foco"
        _keys(0x11, 0x57)  # Ctrl+W: cierra la pestaña
    finally:
        _set_clipboard(saved) if saved is not None else _clear_clipboard()
    before = {w[0] for w in list_windows() if w[2] == exe}
    flag = "-new-window" if exe == "firefox" else "--new-window"
    subprocess.Popen([path, flag, url], creationflags=0x08000000)
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        time.sleep(0.25)
        new = [w[0] for w in list_windows() if w[2] == exe and w[0] not in before]
        if new:
            time.sleep(0.3)
            move_to_monitor(new[0], index, mons, maximize=True)
            focus(new[0])
            return ""
    return "el navegador no abrió la ventana nueva"
