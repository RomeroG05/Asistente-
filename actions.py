"""Acciones reales que Jarvis puede ejecutar en el PC.

El cerebro (Claude) no ejecuta nada por sí mismo: escribe etiquetas como
[[abrir: Visual Studio Code]] en su respuesta y este módulo las ejecuta con una
lista cerrada de operaciones seguras (abrir y cerrar apps, abrir URLs
http/https, teclas multimedia, pistas de Spotify, volumen general, brillo y crear/abrir
archivos con los límites de files.py). Cerrar es siempre amable
(WM_CLOSE, como pulsar la X): si hay algo sin guardar, la app pregunta.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import difflib
import json
import logging
import os
import re
import subprocess
import unicodedata
from dataclasses import dataclass

import psutil

import spotify_ctl
from files import Files

log = logging.getLogger("clap_wake.actions")

TAG_RE = re.compile(r"\[\[\s*([a-záéíóúñ]+)\s*(?::\s*(.*?))?\s*\]\]", re.IGNORECASE | re.S)
_SPOTIFY_URI = re.compile(r"^spotify:(track|album|playlist|artist):[A-Za-z0-9]{22}$")
_CREATE_NO_WINDOW = 0x08000000

WM_CLOSE = 0x0010
# Nunca se cierran: el escritorio/barra de tareas, Jarvis y su intérprete.
_PROTECTED_EXE = {"explorer", "python", "pythonw", "claude", "dwm", "searchhost",
                  "startmenuexperiencehost", "shellexperiencehost", "textinputhost",
                  "lockapp", "systemsettingsadminflows"}
_SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}
_HUD_TITLE = "jarvis"
# "Cerrar todo" nunca toca las terminales (ahí corren Claude Code y tus sesiones).
_TERMINAL_EXE = {"windowsterminal", "openconsole", "conhost", "cmd", "powershell", "pwsh",
                 "wezterm-gui", "alacritty", "mintty", "wt"}
_ALL_RE = re.compile(r"^(?:todo|todas|todas las (?:apps|aplicaciones|ventanas)|todo lo abierto)"
                     r"(?:\s+(?:menos|excepto|salvo|excepto a|menos a)\s+(.+))?$")
_VENDOR = re.compile(r"^(microsoft|google|adobe|mozilla)\s+")

VK = {"play": 0xB3, "pausa": 0xB3, "siguiente": 0xB0, "anterior": 0xB1}


@dataclass
class ActionResult:
    kind: str
    label: str
    ok: bool
    detail: str = ""


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", text).strip().lower()


class Actions:
    def __init__(self) -> None:
        self.apps: dict[str, tuple[str, str]] = {}  # norm -> (nombre, AppID)
        self.spotify_api = None  # spotify_api.SpotifyAPI cuando hay permiso (Connect)
        self.files = Files()
        self.reload_apps()

    def reload_apps(self) -> None:
        try:
            out = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
                    "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress",
                ],
                capture_output=True,
                timeout=30,
                creationflags=_CREATE_NO_WINDOW,
            ).stdout.decode("utf-8", "replace")
            items = json.loads(out or "[]")
        except Exception:
            log.exception("No se pudo listar las apps del menú Inicio")
            items = []
        self.apps = {
            _norm(i["Name"]): (i["Name"], i["AppID"])
            for i in items
            if i.get("Name") and i.get("AppID")
        }
        log.info("Apps del menú Inicio: %d", len(self.apps))

    def app_names(self) -> list[str]:
        return sorted(name for name, _ in self.apps.values())

    def find_app(self, name: str) -> str | None:
        """Nombre exacto de una app instalada si `name` la identifica sin dudas (para las
        órdenes instantáneas; lo dudoso lo decide Claude)."""
        key = _norm(name)
        if not key:
            return None
        if key in self.apps:
            return self.apps[key][0]
        if len(key) >= 4:  # "chrome" -> "Google Chrome", si sólo hay una app con esas palabras
            words = [k for k in self.apps if re.search(rf"(?:^|\s){re.escape(key)}(?:\s|$)", k)]
            if len(words) == 1:
                return self.apps[words[0]][0]
            if words:
                return None
        close = difflib.get_close_matches(key, list(self.apps), n=2, cutoff=0.88)
        return self.apps[close[0]][0] if len(close) == 1 else None

    # -- ejecutores -----------------------------------------------------------
    def run(self, verb: str, arg: str) -> ActionResult:
        verb = _norm(verb)
        arg = (arg or "").strip()
        try:
            if verb == "abrir":
                return self.open_app(arg)
            if verb == "cerrar":
                return self.close_app(arg)
            if verb == "ventana":
                return self.window(arg)
            if verb == "pestana":
                return self.tab(arg)
            if verb == "volumen":
                return self.volume(_norm(arg))
            if verb == "brillo":
                return self.brightness(_norm(arg))
            if verb == "web":
                return self.open_url(arg)
            if verb == "musica":
                return self.media(_norm(arg))
            if verb == "spotify":
                return self.spotify(arg)
            if verb == "archivo":
                ok, label, detail = self.files.run(arg)
                return ActionResult("archivo", label, ok, detail)
        except Exception as exc:
            log.exception("Acción %s falló", verb)
            return ActionResult(verb, arg, False, type(exc).__name__)
        return ActionResult(verb, arg, False, "acción desconocida")

    def open_app(self, name: str) -> ActionResult:
        key = _norm(name)
        match = self.apps.get(key)
        if match is None:
            contains = [k for k in self.apps if key and (key in k or k in key)]
            if contains:
                match = self.apps[min(contains, key=len)]
        if match is None:
            close = difflib.get_close_matches(key, list(self.apps), n=1, cutoff=0.6)
            if close:
                match = self.apps[close[0]]
        if match is None:
            return ActionResult("abrir", name, False, "no está instalada")
        label, app_id = match
        if re.match(r"^https?://", app_id):
            os.startfile(app_id)
        else:
            subprocess.Popen(
                ["explorer.exe", f"shell:AppsFolder\\{app_id}"],
                creationflags=_CREATE_NO_WINDOW,
            )
        log.info("Abriendo %s (%s)", label, app_id)
        return ActionResult("abrir", label, True)

    @staticmethod
    def _windows() -> list[tuple[int, str, str]]:
        """Ventanas principales visibles: (hwnd, título normalizado, exe sin extensión)."""
        u = ctypes.windll.user32
        me = os.getpid()
        found: list[tuple[int, str, str]] = []
        exe_of: dict[int, str] = {}

        @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        def cb(hwnd, _):
            if not u.IsWindowVisible(hwnd) or u.GetWindow(hwnd, 4):  # GW_OWNER
                return True
            if u.GetWindowLongW(hwnd, -20) & 0x80:  # WS_EX_TOOLWINDOW
                return True
            cls = ctypes.create_unicode_buffer(64)
            u.GetClassNameW(hwnd, cls, 64)
            if cls.value in _SHELL_CLASSES:
                return True
            n = u.GetWindowTextLengthW(hwnd)
            if not n:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(hwnd, buf, n + 1)
            pid = wt.DWORD()
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == me:
                return True
            if pid.value not in exe_of:
                try:
                    exe_of[pid.value] = _norm(os.path.splitext(psutil.Process(pid.value).name())[0])
                except Exception:
                    exe_of[pid.value] = ""
            exe = exe_of[pid.value]
            if exe == "explorer" and cls.value == "CabinetWClass":
                exe = "explorador"  # carpetas del Explorador: se pueden cerrar; el escritorio no
            found.append((hwnd, _norm(buf.value), exe))
            return True

        u.EnumWindows(cb, 0)
        return found

    @staticmethod
    def _app_part(title: str) -> str:  # "documento - Visual Studio Code" -> "visual studio code"
        return re.split(r"\s[-—–|]\s", title)[-1]

    def _find(self, name: str, wins: list[tuple[int, str, str]]) -> list[tuple[int, str, str]]:
        """Ventanas de `wins` que corresponden a la app `name` (exe, título o parecido)."""
        key = _norm(name)
        short = _VENDOR.sub("", key)
        if not short:
            return []
        part = self._app_part
        tiers = [
            lambda t, e: e in (key, short) or (len(short) >= 3 and short in e),
            lambda t, e: t in (key, short) or part(t) in (key, short),
            lambda t, e: len(short) >= 4 and (part(t).endswith(short) or t.startswith(short)),
        ]
        for match in tiers:
            hits = [w for w in wins if match(w[1], w[2])]
            if hits:
                return hits
        pool = {w[2]: w for w in wins} | {part(w[1]): w for w in wins}
        close = difflib.get_close_matches(short, list(pool), n=1, cutoff=0.75)
        if close:
            exe = pool[close[0]][2]
            return [w for w in wins if w[2] == exe]
        return []

    @staticmethod
    def _post_close(hits: list[tuple[int, str, str]]) -> None:
        for hwnd, _, _ in hits:
            ctypes.windll.user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)

    def close_app(self, name: str) -> ActionResult:
        key = _norm(name)
        if not key:
            return ActionResult("cerrar", name, False, "falta el nombre")
        m = _ALL_RE.match(key)
        if m:
            return self.close_all(m.group(1) or "")
        if _VENDOR.sub("", key) in ("jarvis", "interfaz"):
            return ActionResult("cerrar", name, False, "no puedo cerrarme a mí mismo")
        wins = [w for w in self._windows()
                if w[2] not in _PROTECTED_EXE and w[1] != _HUD_TITLE]
        hits = self._find(name, wins)
        if not hits:
            return ActionResult("cerrar", name, False, "no está abierta")
        self._post_close(hits)
        log.info("Cerrando %s: %d ventana(s) de %s", name, len(hits), hits[0][2])
        detail = f"{len(hits)} ventanas" if len(hits) > 1 else ""
        return ActionResult("cerrar", name, True, detail)

    # -- ventanas y monitores ---------------------------------------------------
    _NOT_APPS = {"textinputhost", "searchhost", "startmenuexperiencehost", "shellexperiencehost",
                 "lockapp", "systemsettingsadminflows"}
    _CURRENT = {"", "actual", "esta", "esta ventana", "la actual", "la ventana", "ventana actual"}

    def _app_windows(self) -> list[tuple[int, str, str]]:
        return [w for w in self._windows() if w[2] not in self._NOT_APPS]

    def _targets(self, app: str, wins: list[tuple[int, str, str]]) -> list[tuple[int, str, str]]:
        key = _norm(app)
        if key in ("jarvis", "interfaz", "la interfaz"):
            return [w for w in wins if w[1] == _HUD_TITLE]
        others = [w for w in wins if w[1] != _HUD_TITLE]
        if key in self._CURRENT:  # la de más arriba que no sea la interfaz de Jarvis
            return others[:1]
        return self._find(app, others)

    def window(self, arg: str) -> ActionResult:
        import windows_ctl as wc

        parts = [p.strip() for p in arg.split("|")]
        action = _norm(parts[0]) if parts else ""
        app = parts[1] if len(parts) > 1 else ""
        where = parts[2] if len(parts) > 2 else ""
        wins = self._app_windows()
        mons = wc.monitors()
        if action in ("minimizar todo", "minimizar") and _norm(app) in ("todo", "todas"):
            for w in wins:
                if w[1] != _HUD_TITLE:
                    ctypes.windll.user32.ShowWindow(w[0], wc.SW_MINIMIZE)
            return ActionResult("ventana", "minimizar todo", True)
        targets = self._targets(app, wins)
        label = f"{action} {app}".strip()
        if not targets:
            return ActionResult("ventana", label, False, "no encuentro esa ventana")
        hwnd = targets[0][0]
        if action in ("maximizar", "minimizar", "restaurar"):
            sw = {"maximizar": wc.SW_MAXIMIZE, "minimizar": wc.SW_MINIMIZE, "restaurar": wc.SW_RESTORE}[action]
            for w in targets:
                ctypes.windll.user32.ShowWindow(w[0], sw)
            return ActionResult("ventana", label, True)
        if action in ("izquierda", "derecha"):  # media pantalla
            wc.snap(hwnd, action, mons)
            wc.focus(hwnd)
            return ActionResult("ventana", f"{app or 'ventana'} a la {action}", True)
        if action in ("enfocar", "frente", "mostrar"):
            ok = wc.focus(hwnd)
            return ActionResult("ventana", label, ok, "" if ok else "Windows no la dejó delante")
        if action == "mover":
            idx = wc.resolve_monitor(where, wc.monitor_of(hwnd, mons), mons)
            if idx is None:
                return ActionResult("ventana", label, False, "no sé qué monitor es ese")
            if len(mons) < 2:
                return ActionResult("ventana", label, False, "sólo hay un monitor")
            wc.move_to_monitor(hwnd, idx, mons, maximize=True if "maxim" in _norm(where) else None)
            return ActionResult("ventana", f"{app or 'ventana'} al monitor {idx + 1}", True)
        return ActionResult("ventana", label, False, "acción de ventana no válida")

    def tab(self, arg: str) -> ActionResult:
        import windows_ctl as wc

        parts = [p.strip() for p in arg.split("|")]
        where = parts[0] if parts else ""
        browser = parts[1] if len(parts) > 1 else ""
        wins = [w for w in self._app_windows() if w[2] in wc.BROWSERS and w[1] != _HUD_TITLE]
        if browser:
            wins = self._find(browser, wins) or wins
        if not wins:
            return ActionResult("pestaña", where, False, "no hay ningún navegador abierto")
        hwnd, _, exe = wins[0]
        mons = wc.monitors()
        if len(mons) < 2:
            return ActionResult("pestaña", where, False, "sólo hay un monitor")
        idx = wc.resolve_monitor(where, wc.monitor_of(hwnd, mons), mons)
        if idx is None:
            return ActionResult("pestaña", where, False, "no sé qué monitor es ese")
        err = wc.tab_to_monitor(hwnd, exe, idx, mons, self._app_windows)
        return ActionResult("pestaña", f"pestaña al monitor {idx + 1}", not err, err)

    def close_all(self, except_text: str) -> ActionResult:
        """Cierra todas las apps con ventana salvo las terminales y las excepciones pedidas."""
        wins = [w for w in self._windows()
                if w[2] not in _PROTECTED_EXE and w[1] != _HUD_TITLE and w[2] not in _TERMINAL_EXE]
        keep: set[int] = set()
        kept_names: list[str] = []
        for name in filter(None, (n.strip() for n in re.split(r",|\sy\s|\se\s", except_text))):
            if _norm(name) in ("terminal", "la terminal", "mi terminal", "consola"):
                continue  # las terminales ya se quedan siempre
            found = self._find(name, wins)
            if found:
                keep.update(h for h, _, _ in found)
                kept_names.append(name)
        targets = [w for w in wins if w[0] not in keep]
        if not targets:
            return ActionResult("cerrar", "todo", True, "no había nada que cerrar")
        self._post_close(targets)
        apps = sorted({w[1] for w in targets})  # títulos distintos ~ apps distintas
        log.info("Cerrando todo (%d ventanas: %s); se quedan terminal%s", len(targets),
                 ", ".join(apps), "".join(f", {k}" for k in kept_names))
        detail = f"{len(apps)} apps; quedan la terminal" + "".join(f" y {k}" for k in kept_names)
        return ActionResult("cerrar", "todo", True, detail)

    @staticmethod
    def _level_change(cmd: str, current: int, step: int = 10) -> int | None:
        """'subir', 'bajar 20', '40' o 'maximo' -> nivel 0-100 nuevo (None si no se entiende)."""
        m = re.fullmatch(r"(subir|sube|bajar|baja|al?)?\s*(\d{1,3})?\s*%?", cmd)
        cmd = re.sub(r"^(al?|el)\s+", "", cmd) if not re.fullmatch(r"al?\s*\d+.*", cmd) else cmd
        if cmd in ("maximo", "max", "tope", "todo", "100%"):
            return 100
        if cmd in ("minimo", "min", "bajo del todo"):
            return 5
        if not m or not (m.group(1) or m.group(2)):
            return None
        verb, num = m.group(1) or "", m.group(2)
        n = int(num) if num else step
        if verb.startswith("sub"):
            return min(100, current + n)
        if verb.startswith("baj"):
            return max(0, current - n)
        return max(0, min(100, n))

    def volume(self, cmd: str) -> ActionResult:
        import comtypes
        from pycaw.pycaw import AudioUtilities

        comtypes.CoInitialize()
        ep = AudioUtilities.GetSpeakers().EndpointVolume
        if cmd in ("silencio", "silenciar", "mute", "quitar sonido"):
            ep.SetMute(1, None)
            return ActionResult("volumen", "silencio", True)
        current = round(ep.GetMasterVolumeLevelScalar() * 100)
        if cmd in ("sonido", "activar", "quitar silencio", "unmute"):
            ep.SetMute(0, None)
            return ActionResult("volumen", f"sonido al {current} %", True)
        new = self._level_change(cmd, current)
        if new is None:
            return ActionResult("volumen", cmd, False, "orden no válida")
        ep.SetMute(0, None)
        ep.SetMasterVolumeLevelScalar(new / 100, None)
        return ActionResult("volumen", f"{new} %", True)

    def brightness(self, cmd: str) -> ActionResult:
        import screen_brightness_control as sbc

        # Sólo la pantalla del portátil: el monitor externo no admite DDC/CI.
        try:
            current = sbc.get_brightness(display=0, method="wmi")[0]
        except Exception:
            return ActionResult("brillo", cmd, False, "esta pantalla no permite cambiarlo")
        new = self._level_change(cmd, current)
        if new is None:
            return ActionResult("brillo", cmd, False, "orden no válida")
        sbc.set_brightness(max(new, 5), display=0, method="wmi")  # nunca a negro total
        return ActionResult("brillo", f"{max(new, 5)} %", True)

    def open_url(self, url: str) -> ActionResult:
        if not re.match(r"^https?://[^\s\"'<>]+$", url):
            return ActionResult("web", url, False, "URL no válida")
        os.startfile(url)
        return ActionResult("web", url, True)

    def _api(self):
        api = self.spotify_api
        return api if api is not None and api.authorized() else None

    def media(self, cmd: str) -> ActionResult:
        if cmd not in VK:
            return ActionResult("musica", cmd, False, "orden no válida")
        api = self._api()
        if api is not None:  # funciona en cualquier dispositivo (teléfono, tele...)
            ok, detail = api.media(cmd)
            if ok or "dispositivo" not in detail:
                return ActionResult("musica", cmd, ok, detail)
        playing = spotify_ctl.is_playing()
        if (cmd == "play" and playing) or (cmd == "pausa" and not playing):
            return ActionResult("musica", cmd, True, "ya estaba así")
        if not spotify_ctl.spotify_window():
            return ActionResult("musica", cmd, False, "Spotify está cerrado")
        u = ctypes.windll.user32
        u.keybd_event(VK[cmd], 0, 0, 0)
        u.keybd_event(VK[cmd], 0, 2, 0)
        return ActionResult("musica", cmd, True)

    def spotify(self, arg: str) -> ActionResult:
        api = self._api()
        if api is not None:
            from spotify_api import _explain

            try:
                ok, label, detail = api.command(arg)
            except Exception as exc:
                log.info("Spotify: %s", exc)
                ok, label, detail = False, arg, _explain(exc)
            return ActionResult("spotify", label, ok, detail)
        uri = arg.split("@")[0].strip()
        if not _SPOTIFY_URI.match(uri):
            return ActionResult("spotify", arg, False, "falta dar permiso a Jarvis en Spotify")
        os.startfile(uri)
        kind = uri.split(":")[1]
        return ActionResult("spotify", {"track": "canción", "album": "álbum",
                                        "playlist": "lista", "artist": "artista"}[kind], True)


class TagFilter:
    """Separa, en un flujo de texto, lo que se dice de las etiquetas [[...]]."""

    def __init__(self) -> None:
        self.buf = ""

    def feed(self, chunk: str) -> tuple[str, list[tuple[str, str]]]:
        self.buf += chunk
        spoken, tags = "", []
        while True:
            start = self.buf.find("[[")
            if start == -1:
                # Retén un "[" final por si es el inicio de una etiqueta.
                cut = len(self.buf) - (1 if self.buf.endswith("[") else 0)
                spoken += self.buf[:cut]
                self.buf = self.buf[cut:]
                break
            spoken += self.buf[:start]
            end = self.buf.find("]]", start)
            if end == -1:
                self.buf = self.buf[start:]
                break
            m = TAG_RE.match(self.buf[start : end + 2])
            if m:
                tags.append((m.group(1), m.group(2) or ""))
            self.buf = self.buf[end + 2 :]
        return spoken, tags

    def flush(self) -> str:
        rest, self.buf = self.buf, ""
        return "" if rest.startswith("[[") else rest
