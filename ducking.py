"""Baja el volumen de las demás apps durante la conversación y lo devuelve después.

Actúa sobre el mezclador de Windows (volumen por aplicación): Spotify, el
navegador, juegos... Nunca toca a Jarvis. Niveles, como fracción del volumen que
tenía cada app:
  - mientras Jarvis habla:      SPEAK (se le oye bien)
  - mientras escucha al usuario: LISTEN / USER (Whisper entiende mejor sin música alta)
  - al terminar: vuelve exactamente al volumen original.

El volumen original de cada app se recuerda aunque la app desaparezca un rato del
mezclador (p. ej. al pasar la música al móvil y volver) y nunca se toma un volumen que
haya puesto Jarvis por el original: así no se va hundiendo poco a poco. Sólo se
actualiza si el usuario cambia el volumen a mano. Se guarda en disco: si Jarvis se
cerrase a mitad, al arrancar lo restaura.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path

log = logging.getLogger("clap_wake.ducking")
STATE_FILE = Path(__file__).resolve().parent / "volumenes_guardados.json"

SPEAK = 0.20
LISTEN = 0.35
USER = 0.50    # mientras el usuario habla: la mitad, para entenderle mejor
DOWN_S = 0.25  # bajada rápida, para que la primera palabra ya se oiga clara
UP_S = 0.8     # subida suave
SAME = 0.02    # diferencia por debajo de la cual el volumen "no lo ha tocado nadie"


def _sessions():
    """(app, ISimpleAudioVolume) de cada sesión de audio, excepto Jarvis."""
    from pycaw.pycaw import AudioUtilities

    me = os.getpid()
    out = []
    for s in AudioUtilities.GetAllSessions():
        if s.Process is None or s.ProcessId == me:
            continue  # sonidos del sistema y el propio Jarvis
        try:
            name = s.Process.name()
        except Exception:
            continue  # el proceso acaba de cerrarse
        if name.lower().startswith("python"):
            continue  # otra copia de Jarvis (el lanzador del venv tiene otro PID)
        out.append((name, s.SimpleAudioVolume))
    return out


class Ducker:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.saved: dict[str, float] = {}  # volumen original de cada app (lo que puso el usuario)
        self.mine: dict[str, float] = {}   # último volumen que puso Jarvis en cada app
        self.ducked = False
        self.hold = False  # conversación en curso: entre frases queda en LISTEN
        self.restore_leftovers()

    @staticmethod
    def _ramp(pairs: list[tuple[object, float, float]], seconds: float) -> None:
        steps = max(1, int(seconds / 0.04))
        for i in range(1, steps + 1):
            for vol, a, b in pairs:
                try:
                    vol.SetMasterVolume(a + (b - a) * i / steps, None)
                except Exception:
                    pass  # la app se cerró a mitad
            time.sleep(seconds / steps)

    def _save(self) -> None:
        try:
            STATE_FILE.write_text(
                json.dumps({"saved": self.saved, "mine": self.mine, "ducked": self.ducked}),
                encoding="utf-8",
            )
        except Exception:
            log.debug("No se pudo guardar volumenes_guardados.json", exc_info=True)

    def _original(self, app: str, current: float) -> float:
        """Volumen original de `app`. Si el que tiene ahora lo puso Jarvis, se mantiene
        el recordado; si es distinto, lo ha cambiado el usuario y ése es el nuevo."""
        if app in self.saved:
            if self.ducked or abs(current - self.mine.get(app, self.saved[app])) <= SAME:
                return self.saved[app]
        self.saved[app] = current
        return current

    def level(self, fraction: float) -> None:
        """Pone cada app a `fraction` de su volumen original."""
        with self.lock:
            try:
                import comtypes

                comtypes.CoInitialize()
                pairs = []
                for app, vol in _sessions():
                    current = vol.GetMasterVolume()
                    target = self._original(app, current) * fraction
                    self.mine[app] = target
                    if abs(current - target) > 0.01:
                        pairs.append((vol, current, target))
                self.ducked = True
                self._save()
                going_down = any(b < a for _, a, b in pairs)
                self._ramp(pairs, DOWN_S if going_down else UP_S)
            except Exception:
                log.debug("No se pudo ajustar el volumen", exc_info=True)

    def restore(self) -> None:
        with self.lock:
            if not self.ducked:
                return
            try:
                import comtypes

                comtypes.CoInitialize()
                pairs = []
                for app, vol in _sessions():
                    if app in self.saved:
                        pairs.append((vol, vol.GetMasterVolume(), self.saved[app]))
                        self.mine[app] = self.saved[app]
                # Una app que ahora no está (p. ej. la música pasó al móvil) conserva su
                # original: cuando vuelva, no se confundirá el volumen bajo con el suyo.
                self._ramp(pairs, UP_S)
            except Exception:
                log.debug("No se pudo restaurar el volumen", exc_info=True)
            finally:
                self.ducked = False
                self._save()

    def restore_leftovers(self) -> None:
        """Recupera los originales recordados y, si se cerró con la música bajada, la sube."""
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            return
        if "saved" not in data:  # formato antiguo: {"app|pid": volumen}, siempre bajado
            data = {"saved": {k.split("|")[0]: v for k, v in data.items()}, "mine": {}, "ducked": True}
        self.saved = {k: float(v) for k, v in data.get("saved", {}).items()}
        self.mine = {k: float(v) for k, v in data.get("mine", {}).items()}
        self.ducked = bool(data.get("ducked"))
        if self.ducked:
            log.info("Restaurando volúmenes que quedaron bajados: %d apps", len(self.saved))
            self.restore()
