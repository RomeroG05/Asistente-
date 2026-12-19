"""Autodiagnóstico de Jarvis: comprueba cada pieza, analiza el registro y se repara.

`Doctor.run()` hace comprobaciones reales (micrófono, altavoz, Whisper, Claude, voz,
Ollama, Spotify, Internet, sistema) y resume las últimas 24 h de clap_wake.log
(frases no entendidas, tiempos) y los errores desde el último arranque, para no volver
a avisar de fallos que ya se arreglaron antes de reiniciar. El informe completo se guarda en
diagnostico.txt y un resumen va a Claude, que se lo cuenta al usuario y le ofrece
arreglarlo. `Doctor.apply(id)` ejecuta sólo arreglos de una lista cerrada y segura.
"""

from __future__ import annotations

import logging
import re
import shutil
import statistics
import subprocess
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

log = logging.getLogger("clap_wake.diagnostics")
HERE = Path(__file__).resolve().parent
LOG_FILE = HERE / "clap_wake.log"
REPORT_FILE = HERE / "diagnostico.txt"
_CREATE_NO_WINDOW = 0x08000000

FIXES = {
    "cerebro": "reiniciar el cerebro (Claude)",
    "microfono": "reiniciar el micrófono",
    "volumen": "activar el sonido del PC y subir el volumen",
    "ollama": "arrancar Ollama (cerebro de respaldo sin Internet)",
    "spotify": "abrir la página de permiso de Spotify",
    "volumenes": "devolver su volumen a las demás apps",
    "claude": "abrir Claude Code en una terminal para que lo investigue (pide permiso antes de tocar nada)",
}

CLAUDE_PROMPT = (
    "Soy Jarvis, el asistente de voz de esta carpeta. Mi autodiagnóstico encontró problemas que no "
    "sé arreglar yo solo. Lee diagnostico.txt y el final de clap_wake.log, encuentra la causa y "
    "explícasela al usuario en español. Antes de cambiar cualquier archivo o ejecutar algo que "
    "modifique el sistema, pregúntale y espera su permiso. Si tocas Jarvis, recuerda que hay que "
    "reiniciarlo con instalar_inicio.ps1."
)


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    fix: str | None = None  # id de FIXES que lo resolvería
    warn: bool = False  # aviso (no es un fallo)


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)
    log_summary: str = ""

    @property
    def problems(self) -> list[Check]:
        return [c for c in self.checks if not c.ok or c.warn]

    @property
    def fixes(self) -> list[str]:
        return sorted({c.fix for c in self.checks if c.fix and (not c.ok or c.warn)})

    def text(self) -> str:
        lines = [f"Diagnóstico de Jarvis — {datetime.now():%d/%m/%Y %H:%M}", ""]
        for c in self.checks:
            mark = "OK " if c.ok and not c.warn else ("AVISO" if c.ok else "FALLO")
            fix = f"  [arreglo: {c.fix}]" if c.fix and (not c.ok or c.warn) else ""
            lines.append(f"[{mark}] {c.name}: {c.detail}{fix}")
        lines += ["", "Registro (últimas 24 h; errores sólo desde el último arranque):", self.log_summary]
        return "\n".join(lines)

    def prompt(self) -> str:
        """Lo que recibe Claude para explicárselo al usuario."""
        probs = "; ".join(f"{c.name}: {c.detail}" for c in self.problems) or "ninguno"
        fixes = ", ".join(f"{f} ({FIXES[f]})" for f in self.fixes) or "ninguno automático"
        return (
            f"(DIAGNÓSTICO TERMINADO. Problemas: {probs}. Arreglos que puedes hacer tú: {fixes}. "
            f"Registro de 24 h (errores sólo desde el último arranque): {self.log_summary}) "
            "Cuéntale al usuario en dos o tres frases cortas lo importante: qué falla y la causa "
            "probable según el registro. Si hay arreglos tuyos, pregúntale si lo arreglas. Si hay "
            "algo que no puedes arreglar tú (fallos repetidos en el registro, errores de código), "
            "ofrécele pedírselo a Claude Code ([[arreglar: claude]]). Si todo está bien, dilo en una "
            "frase. No uses [[arreglar]] hasta que diga que sí."
        )


class Doctor:
    def __init__(self, jarvis) -> None:
        self.j = jarvis

    # -- comprobaciones -------------------------------------------------------------
    def run(self) -> Report:
        rep = Report()
        for check in (self._mic, self._speaker, self._whisper, self._brain, self._voice,
                      self._ollama, self._spotify, self._internet, self._system, self._ducking):
            try:
                result = check()
                if result:
                    rep.checks.append(result)
            except Exception as exc:
                log.exception("Comprobación %s falló", check.__name__)
                rep.checks.append(Check(check.__name__.strip("_"), False, f"no se pudo comprobar ({exc})"))
        rep.log_summary = self._log_summary()
        REPORT_FILE.write_text(rep.text(), encoding="utf-8")
        log.info("Diagnóstico: %d comprobaciones, %d problemas", len(rep.checks), len(rep.problems))
        return rep

    def _mic(self) -> Check:
        import sounddevice as sd

        if not self.j.active.is_set():
            return Check("Micrófono", True, "cerrado: Jarvis está apagado (pulse Iniciar)")
        mic = self.j.mic
        name = sd.query_devices(kind="input")["name"]
        recent = list(mic.recent)
        age = time.monotonic() - recent[-1][0] if recent else 99
        if not mic.stream.active or age > 1.5:
            return Check("Micrófono", False, f"{name}: no llega audio", fix="microfono")
        floor = mic.floor()
        if floor > 0.03:
            return Check("Micrófono", True, f"{name}: mucho ruido de fondo ({floor:.3f})", warn=True)
        return Check("Micrófono", True, f"{name}: recibe audio, ruido de fondo {floor:.3f}")

    def _speaker(self) -> Check:
        import comtypes
        import sounddevice as sd
        from pycaw.pycaw import AudioUtilities

        comtypes.CoInitialize()
        name = sd.query_devices(kind="output")["name"]
        ep = AudioUtilities.GetSpeakers().EndpointVolume
        vol = round(ep.GetMasterVolumeLevelScalar() * 100)
        if ep.GetMute():
            return Check("Altavoz", False, f"{name}: silenciado", fix="volumen")
        if vol < 10:
            return Check("Altavoz", False, f"{name}: volumen muy bajo ({vol} %)", fix="volumen")
        return Check("Altavoz", True, f"{name}: volumen {vol} %")

    def _whisper(self) -> Check:
        import numpy as np

        t = time.monotonic()
        self.j.stt.transcribe(np.zeros(16000, dtype=np.float32))
        ms = (time.monotonic() - t) * 1000
        if self.j.stt.device != "cuda":
            return Check("Reconocimiento de voz", True, f"Whisper en CPU ({ms:.0f} ms), más lento", warn=True)
        return Check("Reconocimiento de voz", True, f"Whisper en la GPU, {ms:.0f} ms")

    def _brain(self) -> Check:
        b = self.j.brain
        if getattr(b, "name", "") != "claude":
            return Check("Cerebro", False, "usando el respaldo local, Claude no arrancó", fix="cerebro")
        alive = b.proc is not None and b.proc.poll() is None
        if not alive:
            return Check("Cerebro", True, "Claude en reposo; se arranca en la próxima pregunta")
        return Check("Cerebro", True, f"Claude ({b.model}) activo")

    def _voice(self) -> Check:
        tts = self.j.tts
        t = time.monotonic()
        try:
            pcm = b"".join(tts._trim(tts._edge_stream("Prueba.")))
        except Exception as exc:
            return Check("Voz", True, f"la voz de Microsoft no responde ({exc}); hablo con la de Windows", warn=True)
        ms = (time.monotonic() - t) * 1000
        if len(pcm) < 2000:
            return Check("Voz", False, "la voz de Microsoft devolvió audio vacío")
        return Check("Voz", True, f"voz de Microsoft ({tts.voice}), {ms:.0f} ms por frase", warn=ms > 2500)

    def _ollama(self) -> Check:
        import httpx

        try:
            r = httpx.get("http://127.0.0.1:11434/api/tags", timeout=2)
            models = [m["name"] for m in r.json().get("models", [])]
        except Exception:
            return Check("Respaldo sin Internet", False, "Ollama no está en marcha", fix="ollama")
        from brain import LocalBrain

        if not any(m.startswith(LocalBrain.MODEL) for m in models):
            return Check("Respaldo sin Internet", False, f"falta el modelo {LocalBrain.MODEL} en Ollama")
        return Check("Respaldo sin Internet", True, f"Ollama con {LocalBrain.MODEL}")

    def _spotify(self) -> Check | None:
        api = self.j.spotify_api
        if api is None:
            return None
        if not api.authorized():
            return Check("Spotify", False, "sin permiso o permiso caducado", fix="spotify")
        api.refresh()
        names = ", ".join(d["name"] for d in api.devices) or "ninguno abierto"
        return Check("Spotify", True, f"conectado; dispositivos: {names}")

    def _internet(self) -> Check:
        import httpx

        t = time.monotonic()
        try:
            httpx.get("https://www.google.com/generate_204", timeout=4)
        except Exception:
            return Check("Internet", False, "sin conexión (Claude y la voz dependen de ella)")
        ms = (time.monotonic() - t) * 1000
        return Check("Internet", True, f"conectado ({ms:.0f} ms)", warn=ms > 1500)

    def _system(self) -> Check:
        import psutil

        ram = psutil.virtual_memory().percent
        disk = shutil.disk_usage(HERE.anchor).free / 1e9
        parts = [f"CPU {psutil.cpu_percent(interval=0.3):.0f} %", f"RAM {ram:.0f} %", f"{disk:.0f} GB libres"]
        try:
            import pynvml

            pynvml.nvmlInit()
            h = pynvml.nvmlDeviceGetHandleByIndex(0)
            temp = pynvml.nvmlDeviceGetTemperature(h, 0)
            parts.append(f"GPU {temp} °C")
        except Exception:
            temp = 0
        warn = ram > 90 or disk < 5 or temp > 85
        return Check("Sistema", True, ", ".join(parts) + (" (al límite)" if warn else ""), warn=warn)

    def _ducking(self) -> Check | None:
        d = getattr(self.j, "ducker", None)
        if d is None or d.hold or not d.saved:
            return None
        return Check("Volumen de las apps", False, "se quedó bajado", fix="volumenes")

    # -- registro -----------------------------------------------------------------------
    def _log_summary(self) -> str:
        if not LOG_FILE.exists():
            return "sin registro"
        with LOG_FILE.open("rb") as f:
            f.seek(max(0, LOG_FILE.stat().st_size - 3_000_000))
            text = f.read().decode("utf-8", "replace")
        since = datetime.now() - timedelta(hours=24)
        try:  # los errores de antes del arranque ya pueden estar arreglados
            import psutil

            started = datetime.fromtimestamp(psutil.Process().create_time())
        except Exception:
            started = since
        rx = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ (\w+) (.*)$")
        errors: Counter = Counter()
        stt, first, total = [], [], []
        heard = empty = halluc = interrupted = claps = busy = 0
        for line in text.splitlines():
            m = rx.match(line)
            if not m:
                continue
            try:
                when = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
            if when < since:
                continue
            level, msg = m.group(2), m.group(3)
            if level in ("ERROR", "WARNING") and when >= started and "ElevenLabs" not in msg:  # ya no se usa
                key = msg.split(" con: ")[0].split(" with Params")[0]  # sin la frase ni la URL
                key = re.sub(r"\d+(\.\d+)?", "#", key)[:90]
                errors[key] += 1
            if (u := re.match(r"Usuario \(([\d.]+)s STT\): (.*)", msg)):
                heard += 1
                stt.append(float(u.group(1)))
                empty += u.group(2) == "(nada)"
            elif (p := re.match(r"Primer texto del cerebro en ([\d.]+)s", msg)):
                first.append(float(p.group(1)))
            elif (r := re.match(r"JARVIS \(([\d.]+)s\)", msg)):
                total.append(float(r.group(1)))
            halluc += msg.startswith("Descartada alucinación")
            interrupted += "[interrumpido]" in msg
            claps += msg.startswith("¡Doble aplauso!")
            busy += msg.startswith("Ocupado")

        def avg(xs: list[float]) -> str:
            return f"{statistics.mean(xs):.1f} s" if xs else "sin datos"

        parts = [
            f"{claps} despertares, {heard} frases escuchadas ({empty} vacías, {halluc} ruido descartado)",
            f"tiempo medio: transcribir {avg(stt)}, primera palabra del cerebro {avg(first)}, respuesta completa {avg(total)}",
            f"{interrupted} respuestas interrumpidas, {busy} órdenes ignoradas por estar ocupado",
        ]
        if errors:
            top = "; ".join(f"{n}× {k}" for k, n in errors.most_common(6))
            parts.append(f"errores y avisos desde el arranque ({started:%d/%m %H:%M}): {top}")
        else:
            parts.append(f"sin errores desde el arranque ({started:%d/%m %H:%M})")
        return ". ".join(parts)

    # -- arreglos -----------------------------------------------------------------------
    def apply(self, fix: str) -> tuple[bool, str, str]:
        """Ejecuta un arreglo de FIXES (o "todo": los que hagan falta ahora)."""
        key = re.sub(r"[^a-z]", "", fix.lower().replace("ó", "o").replace("í", "i"))
        if key == "todo":
            needed = self.run().fixes
            if not needed:
                return True, "nada que arreglar", ""
            results = [self.apply(f) for f in needed]
            failed = [label for ok, label, _ in results if not ok]
            return not failed, f"{len(needed) - len(failed)} de {len(needed)} arreglos", ", ".join(failed)
        try:
            return getattr(self, f"_fix_{key}")()
        except AttributeError:
            return False, fix, "no sé arreglar eso"
        except Exception as exc:
            log.exception("Arreglo %s falló", key)
            return False, FIXES.get(key, fix), str(exc)

    def _fix_cerebro(self) -> tuple[bool, str, str]:
        from brain import ClaudeBrain

        old = self.j.brain
        if isinstance(old, ClaudeBrain):
            old.stop()
            old.start()
        else:
            self.j.brain = self.j._make_brain()
        ok = getattr(self.j.brain, "name", "") == "claude"
        return ok, "cerebro reiniciado", "" if ok else "Claude no arrancó; sigo con el respaldo"

    def _fix_microfono(self) -> tuple[bool, str, str]:
        self.j.mic.restart()
        time.sleep(0.5)
        ok = self.j.mic.stream.active
        return ok, "micrófono reiniciado", "" if ok else "Windows no lo deja abrir"

    def _fix_volumen(self) -> tuple[bool, str, str]:
        import comtypes
        from pycaw.pycaw import AudioUtilities

        comtypes.CoInitialize()
        ep = AudioUtilities.GetSpeakers().EndpointVolume
        ep.SetMute(0, None)
        if ep.GetMasterVolumeLevelScalar() < 0.3:
            ep.SetMasterVolumeLevelScalar(0.5, None)
        return True, "sonido activado", ""

    def _fix_ollama(self) -> tuple[bool, str, str]:
        exe = shutil.which("ollama")
        if not exe:
            return False, "Ollama", "no está instalado"
        subprocess.Popen([exe, "serve"], creationflags=_CREATE_NO_WINDOW | 0x00000008,  # DETACHED
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        import httpx

        for _ in range(20):
            time.sleep(0.5)
            try:
                httpx.get("http://127.0.0.1:11434/api/tags", timeout=1)
                return True, "Ollama en marcha", ""
            except Exception:
                pass
        return False, "Ollama", "no arrancó a tiempo"

    def _fix_spotify(self) -> tuple[bool, str, str]:
        import os

        os.startfile(self.j.hub.url + "spotify/login")
        return True, "permiso de Spotify abierto en el navegador", ""

    def _fix_claude(self) -> tuple[bool, str, str]:
        """Abre Claude Code interactivo: él pregunta antes de cada cambio."""
        claude = shutil.which("claude") or str(Path.home() / ".local/bin/claude.exe")
        if not Path(claude).exists():
            return False, "Claude Code", "no está instalado"
        if not REPORT_FILE.exists():
            self.run()
        wt = shutil.which("wt")
        if wt:  # Windows Terminal ("--" para que no interprete el texto de la petición)
            cmd = [wt, "-w", "new", "--title", "Jarvis -> Claude Code", "-d", str(HERE), "--", claude, CLAUDE_PROMPT]
            subprocess.Popen(cmd, cwd=HERE)
        else:
            subprocess.Popen([claude, CLAUDE_PROMPT], cwd=HERE, creationflags=0x00000010)  # consola nueva
        return True, "Claude Code abierto en una terminal; le pedirá permiso antes de cambiar nada", ""

    def _fix_volumenes(self) -> tuple[bool, str, str]:
        self.j.ducker.restore()
        return True, "volumen de las apps restaurado", ""
