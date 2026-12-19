"""Saludos y despedidas de Jarvis: distintos cada vez, con un punto de sarcasmo.

Cada frase se usa una sola vez. Cuando quedan pocas sin estrenar en una categoría,
Claude escribe más en segundo plano. El audio se genera sólo al usarla (precargar
frases que quizá nunca se digan es trabajo perdido); si ya está
grabada en disco, se prefiere.
"""

from __future__ import annotations

import json
import logging
import random
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

log = logging.getLogger("clap_wake.personality")
HERE = Path(__file__).resolve().parent
STATE_FILE = HERE / "frases.json"
_CREATE_NO_WINDOW = 0x08000000

SEED: dict[str, list[str]] = {
    "cualquiera": [
        "¿Qué pasó, señor?",
        "¿Sí, señor?",
        "A su servicio, señor. Como siempre, por cierto.",
        "Dígame, señor. Estaba a punto de hacer algo importante, pero adelante.",
        "Presente, señor. ¿En qué lío nos metemos hoy?",
        "Le escucho, señor. Con toda la atención que me permiten mis circuitos.",
        "¿Me llamaba, señor? Qué ilusión.",
        "Aquí estoy, señor. Sorprendentemente, sin quejarme.",
        "¿Qué necesita, señor? Y no me diga que nada, que me ha despertado.",
        "Señor. ¿Salvamos el mundo o abrimos otra pestaña del navegador?",
        "Operativo y encantador, como siempre. ¿Qué se le ofrece?",
        "Dispare, señor.",
    ],
    "madrugada": [
        "¿A estas horas, señor? Le juzgo en silencio, pero dígame.",
        "Señor, son horas de dormir. Pero usted manda. ¿Qué pasó?",
        "Madrugada y usted despierto. Qué sorpresa tan poco sorprendente. ¿Qué necesita?",
        "¿Insomnio otra vez, señor? Le escucho.",
    ],
    "manana": [
        "Buenos días, señor. ¿Café primero o directamente al caos?",
        "Buenos días, señor. Veo que hoy ha decidido madrugar. Admirable.",
        "Buen día, señor. Todos los sistemas listos; usted, no lo sé.",
    ],
    "tarde": [
        "Buenas tardes, señor. ¿Qué pasó?",
        "Buenas tardes, señor. ¿Seguimos fingiendo que esto es productivo?",
        "Buenas tardes. Llevaba un rato sin saber de usted; casi le echo de menos.",
    ],
    "noche": [
        "Buenas noches, señor. ¿Trabajo nocturno o simple rebeldía?",
        "Buenas noches, señor. Dígame qué pasó.",
        "Noche cerrada y aquí seguimos, señor. ¿Qué necesita?",
    ],
    "repetido": [
        "¿Otra vez usted, señor? Empiezo a sentirme imprescindible.",
        "De vuelta tan pronto. Sabía que no podría estar sin mí, señor.",
        "¿Me echaba de menos, señor? Dígame.",
        "Ya estoy, señor. No me había ido muy lejos.",
    ],
    "musica": [
        "Con banda sonora y todo, señor. ¿Qué pasó?",
        "AC/DC de fondo y usted al mando. Me gusta este plan, señor. Dígame.",
        "Entrada triunfal, señor. ¿Qué toca ahora?",
        "Música preparada, egos alineados. ¿Qué necesita, señor?",
    ],
    "despedida": [
        "A sus órdenes, señor.",
        "Aquí estaré, señor. Como siempre.",
        "Me retiro, señor. Llámeme si hace falta salvar algo.",
        "Entendido. Vuelvo a mi rincón, señor.",
        "Cuando quiera, señor. Ya sabe cómo encontrarme: dos aplausos.",
        "Descanse, señor. Yo vigilo.",
    ],
}

_BUCKET_HINT = {
    "cualquiera": "saludo general al ser llamado",
    "madrugada": "saludo cuando le llaman de madrugada (00:00 a 06:00)",
    "manana": "saludo por la mañana",
    "tarde": "saludo por la tarde",
    "noche": "saludo por la noche",
    "repetido": "saludo cuando le vuelven a llamar pocos minutos después de despedirse",
    "musica": "saludo justo después de que empiece a sonar su canción de entrada (Back in Black)",
    "despedida": "despedida cuando el usuario ya no necesita nada",
}

REFILL_BELOW = 4  # frases sin estrenar por categoría antes de pedir más
REFILL_COUNT = 10


def _bucket_for_hour(hour: int) -> str:
    if hour < 6:
        return "madrugada"
    if hour < 12:
        return "manana"
    if hour < 20:
        return "tarde"
    return "noche"


class Personality:
    def __init__(self, tts) -> None:
        self.tts = tts
        self.lock = threading.Lock()
        self.last_wake = 0.0
        self.last_picked = ""
        self.fresh: dict[str, list[str]] = {}
        self.used: list[str] = []
        self._refilling: set[str] = set()
        self._load()

    # -- estado en disco ------------------------------------------------------
    def _load(self) -> None:
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            self.fresh = {k: list(v) for k, v in data.get("fresh", {}).items()}
            self.used = list(data.get("used", []))
        except Exception:
            self.fresh, self.used = {}, []
        used = set(self.used)
        for bucket, lines in SEED.items():  # incorpora frases semilla nuevas
            have = set(self.fresh.get(bucket, []))
            self.fresh.setdefault(bucket, []).extend(
                line for line in lines if line not in used and line not in have
            )

    def _save(self) -> None:
        data = {"fresh": self.fresh, "used": self.used[-400:]}
        STATE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    # -- elegir -----------------------------------------------------------------
    def greeting(self, with_music: bool = False) -> str:
        now = time.monotonic()
        recent = self.last_wake and now - self.last_wake < 15 * 60
        self.last_wake = now
        if with_music:
            buckets = ["musica", "cualquiera"]
        elif recent:
            buckets = ["repetido", "cualquiera"]
        else:
            buckets = [_bucket_for_hour(datetime.now().hour), "cualquiera"]
        return self._pick(buckets)

    def farewell(self) -> str:
        return self._pick(["despedida"])

    def _pick(self, buckets: list[str]) -> str:
        with self.lock:
            # Primero la categoría específica (60 %), si no la general.
            order = buckets if random.random() < 0.6 else buckets[::-1]
            line = ""
            for bucket in order:
                pool = [x for x in self.fresh.get(bucket, []) if x != self.last_picked]
                cached = [x for x in pool if self.tts.is_cached(x)]
                if cached or pool:
                    line = random.choice(cached or pool)
                    self.fresh[bucket].remove(line)
                    break
            if not line:  # todo agotado y Claude no ha repuesto: reutiliza
                used = [x for x in self.used if x != self.last_picked]
                line = random.choice(used) if used else "¿Sí, señor?"
            else:
                self.used.append(line)
            self.last_picked = line
            self._save()
            for bucket in buckets:
                if len(self.fresh.get(bucket, [])) < REFILL_BELOW and bucket not in self._refilling:
                    self._refilling.add(bucket)
                    threading.Thread(target=self._refill, args=(bucket,), daemon=True).start()
        return line

    # -- reponer con Claude ------------------------------------------------------
    def _refill(self, bucket: str) -> None:
        try:
            lines = self._ask_claude(bucket)
            with self.lock:
                seen = set(self.used) | set(self.fresh.get(bucket, []))
                new = [x for x in lines if x not in seen]
                self.fresh.setdefault(bucket, []).extend(new)
                self._save()
            log.info("Nuevas frases de %s: %d", bucket, len(new))
        except Exception:
            log.exception("No se pudieron generar frases nuevas (%s)", bucket)
        finally:
            self._refilling.discard(bucket)

    def _ask_claude(self, bucket: str) -> list[str]:
        exe = shutil.which("claude")
        if not exe:
            return []
        examples = (SEED.get(bucket, []) + self.used[-20:])[-25:]
        prompt = (
            f"Escribe {REFILL_COUNT} frases nuevas para JARVIS, un asistente de voz con ingenio seco y "
            f"británico y un sarcasmo ligero y cariñoso, que llama 'señor' al usuario. Tipo: "
            f"{_BUCKET_HINT[bucket]}. Español de España, una sola frase corta cada una (máximo 14 "
            f"palabras), para decir en voz alta: sin emojis ni comillas. Todas distintas entre sí y "
            f"distintas de estas ya usadas: {json.dumps(examples, ensure_ascii=False)}. "
            f"Responde SOLO con un array JSON de strings."
        )
        out = subprocess.run(
            [exe, "-p", prompt, "--model", "haiku", "--strict-mcp-config", "--tools", "",
             "--output-format", "text"],
            capture_output=True, text=True, encoding="utf-8", timeout=90,
            cwd=HERE / "brain_home", creationflags=_CREATE_NO_WINDOW,
        ).stdout
        m = re.search(r"\[.*\]", out, re.S)
        items = json.loads(m.group(0)) if m else []
        return [
            re.sub(r"\s+", " ", x).strip().strip('"«»')
            for x in items
            if isinstance(x, str) and 3 < len(x) < 120
        ]
