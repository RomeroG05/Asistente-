"""Jarvis: se despierta con dos aplausos, pone música y conversa por voz.

Piezas:
  clap.py        detector de doble aplauso
  voice.py       micrófono, Whisper (GPU) y voz de Microsoft en streaming
  brain.py       Claude Code persistente (respaldo: Ollama local)
  actions.py     acciones reales: abrir/cerrar apps, webs, música, volumen, brillo
  personality.py saludos y despedidas distintos cada vez (Claude repone nuevos)
  spotify_ctl.py Spotify en el monitor derecho al despertar
  spotify_api.py Spotify Connect: teléfono, tele, altavoces...
  windows_ctl.py ventanas y pestañas entre monitores
  ducking.py     baja el volumen de las demás apps sólo mientras Jarvis habla
  hub.py         interfaz gráfica (ui/dist) + WebSocket en http://127.0.0.1:8765

Uso (con el Python de ~/Jarvis/.venv):
    pythonw clap_wake.py              # modo normal (sin ventana)
    python  clap_wake.py --calibrate  # muestra niveles para ajustar umbrales
    python  clap_wake.py --test       # despierta una vez sin aplausos
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import queue
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import spotify_ctl  # noqa: E402
from actions import Actions, TagFilter  # noqa: E402

LOG_FILE = HERE / "clap_wake.log"
LOCK_FILE = HERE / "clap_wake.lock"
SETTINGS_FILE = HERE / "ajustes.json"  # modo aplausos (se recuerda entre arranques)
UI_DIR = HERE / "ui" / "dist"

# Interrumpir hablando encima: desactivado (saltaba con la música y con frases largas).
# Se interrumpe con la tecla Esc o el botón de parar de la interfaz.
BARGE_IN_VOICE = False
CLAUDE_MODEL = "haiku"  # "sonnet" es más listo pero algo más lento
PLAY_MUSIC_ON_WAKE = True
MUSIC_INTRO_SECONDS = 6.0  # s a todo volumen antes de que Jarvis hable
OPEN_UI_ON_WAKE = True
COOLDOWN = 1.5
ARMED_S = 8.0  # tras "Jarvis" a secas o una pregunta suya, la siguiente frase no necesita el nombre
# Qué muestra la interfaz mientras el cerebro usa cada herramienta.
TOOL_LABELS = {"read": "leyendo archivos", "glob": "buscando rutas", "grep": "buscando en archivos",
               "powershell": "revisando el sistema", "websearch": "buscando en la web",
               "webfetch": "leyendo una web"}
# Configuración básica (interfaz > Configuración). Los valores por defecto son los de siempre.
SENSITIVITY = {"baja": 0.008, "normal": 0.005, "alta": 0.0035}  # nivel mínimo de voz
VOICES = {
    "es-ES-AlvaroNeural": "Álvaro (España)", "es-ES-ElviraNeural": "Elvira (España)",
    "es-MX-JorgeNeural": "Jorge (México)", "es-MX-DaliaNeural": "Dalia (México)",
    "es-CO-GonzaloNeural": "Gonzalo (Colombia)", "es-AR-TomasNeural": "Tomás (Argentina)",
}
RATES = ("-10%", "+0%", "+5%", "+15%", "+25%")
DUCK_LEVELS = (0.1, 0.2, 0.35, 0.5, 1.0)
CONFIG_DEFAULTS = {
    "sensitivity": "normal", "voice": "es-ES-AlvaroNeural", "rate": "+5%", "duck": 0.2,
    "hotkey_mute": "Ctrl+Alt+J", "hotkey_power": "",
}


def _valid_config(key: str, value) -> bool:
    from hotkeys import parse

    if key == "sensitivity":
        return value in SENSITIVITY
    if key == "voice":
        return value in VOICES
    if key == "rate":
        return value in RATES
    if key == "duck":
        return value in DUCK_LEVELS
    if key.startswith("hotkey_"):
        return isinstance(value, str) and (value == "" or parse(value) is not None)
    return False


# Lo que dice al momento cuando Claude usa una herramienta (buscar en la web tarda varios s)
FILLERS = {
    "websearch": ("Lo busco, señor.", "Un segundo, lo busco.", "Buscándolo, señor."),
    "webfetch": ("Lo consulto, señor.", "Un segundo, señor."),
    "": ("Un momento, señor.", "Déjeme mirarlo, señor.", "Lo miro, señor."),
}
AMBIENT_HINT = (
    "(Oído de fondo sin decir «Jarvis». Si no te lo dicen a ti —charla con otra persona, la tele, "
    "un vídeo, la letra de una canción, una frase a medias— responde SÓLO [[ignorar]] y nada más. "
    "Si es una orden o pregunta para su asistente, atiéndela normal.) "
)
SORRY = "Lo siento, señor, ahora mismo no puedo pensar con claridad."
ACTION_FAIL = "Señor, no he podido {what}."
STOP_WORDS = (
    "nada", "gracias", "muchas gracias", "adios", "adiós", "duerme", "a dormir",
    "eso es todo", "no gracias", "cancela", "cancelar",
)

log = logging.getLogger("clap_wake")


def _clean(text: str) -> str:
    return text.lower().strip(" .,!¡?¿")


def _plain(text: str) -> str:
    """Minúsculas y sin tildes."""
    import unicodedata

    t = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


# "Jarvis, levántate" (y variantes): la entrada con música, como dos aplausos.
WAKE_WORDS = re.compile(r"\blevant(a|e)te\b|\bdespiertate\b|\barriba jarvis\b")
# "Jarvis" al principio de cualquier frase del texto ("Ya está. Jarvis, abre Chrome").
SENTENCE_CALL = re.compile(
    r"(?:^|[.!?;:¡¿]\s*|\b(?:oye|hey|ey|hola|bueno|vale|venga)\W+)\W*(?:jarvis|yarvis|jarvi|charvis|harvis)\b\W*"
)


# "Jarvis" al empezar la frase: lo único que hace que se transcriba lo demás.
CALL_START = re.compile(
    r"^\W*(?:(?:oye|hey|ey|hola|bueno|vale|venga)\W+)?(?:jarvis|yarvis|jarvi|charvis|harvis)\b"
)
_NAME = re.compile(r"\b(?:jarvis|yarvis|jarvi|charvis|harvis)\b")
HEAD_S = 3.0  # para saber si le hablan basta con los primeros segundos
NAME_WAIT_S = 2.0  # tras un "Jarvis" suelto, espera la orden este silencio antes de contestar
# Una frase que acaba en estas palabras está a medias: se espera a que siga.
_DANGLING = set(
    "y o u e ni de del la el los las lo le les un una unos unas a al en con para por que pon ponme "
    "abre cierra mi mis tu tus su sus se me te nos si pero como cuando donde porque sin sobre entre "
    "hasta desde hacia muy mas este esta ese esa sube baja pasa busca dime quiero puedes podrias "
    "hazme crea escribe mueve lleva the and of to".split()
)


def _looks_complete(text: str) -> bool:
    """¿La frase transcrita parece terminada? (para cortar la escucha sin esperar más)"""
    t = text.strip()
    if not t or t.endswith(("...", "…", ",")):
        return False
    words = re.findall(r"\w+", _plain(t))
    return bool(words) and words[-1] not in _DANGLING


def _command(text: str, armed: bool) -> str | None:
    """La orden que sigue a "Jarvis" ("" si sólo dijo su nombre); None si no le hablaban."""
    plain = _plain(text)
    m = SENTENCE_CALL.search(plain)
    if m is None:
        return text.strip(" .,!¡?¿") if armed else None
    rest = text[m.end():]
    # Whisper a veces repite la frase ("Jarvis abre Docker Jarvis abre Docker"): sólo la primera
    if (again := _NAME.search(plain, m.end())) is not None and again.start() > m.end():
        rest = text[m.end():again.start()]
    return rest.strip(" .,!¡?¿")


class Jarvis:
    def __init__(self) -> None:
        from hub import Hub, stats_loop
        from personality import Personality
        from voice import STT, TTS, BargeIn, Echo, Mic, Speaker

        # Encendido con el botón "Iniciar" de la interfaz (arranca apagado, micro cerrado).
        # Se crea antes que la interfaz: pulsar Iniciar mientras carga ya cuenta.
        self.active = threading.Event()
        settings = self._load_settings()
        self.claps_mode = settings.get("claps", False)
        self.wake_word = settings.get("wake_word", False)  # ¿hace falta decir "Jarvis"?
        # Configuración básica (interfaz > Configuración); lo que falte, por defecto.
        self.cfg = {k: settings.get(k, v) for k, v in CONFIG_DEFAULTS.items()}
        self.muted = False  # micrófono silenciado (no se guarda: al arrancar oye)
        self.hotkey_errors: dict[str, str] = {}
        self.typed: queue.Queue[str] = queue.Queue()  # lo escrito en la interfaz
        self.hub = Hub(UI_DIR, self.on_command)
        self.hub.start()
        threading.Thread(target=stats_loop, args=(self.hub,), daemon=True).start()
        self.state("starting")

        self.actions = Actions()
        self.spotify_api = self._spotify_api()
        self.fallback = None
        self.brain = self._make_brain()
        self.stt = STT()
        self.tts = TTS()
        self.interrupt = threading.Event()  # botón, Esc o voz: Jarvis se calla ya
        self.echo = Echo(enabled=BARGE_IN_VOICE)
        self.speaker = Speaker(self.tts, lambda v: self.level(v, "out"), self.interrupt, self.echo)
        self.mic = Mic(lambda v: self.level(v, "in"), self.echo)
        self.barge = BargeIn(self.mic, self.speaker, self.interrupt)
        self.personality = Personality(self.tts)
        from ducking import Ducker

        self.ducker = Ducker()  # baja las demás apps durante la conversación
        self.speaker.ducker = self.ducker
        from diagnostics import Doctor

        self.doctor = Doctor(self)
        self.last_answer = ""
        self.busy = threading.Lock()
        self.stop_requested = False
        self.was_interrupted = False
        for phrase in (SORRY, *self.ACKS):
            try:
                self.tts.cached(phrase)
            except Exception:
                log.exception("No se pudo precargar la frase: %s", phrase)
        threading.Thread(target=self._music_watch, daemon=True).start()
        from hotkeys import Hotkeys

        self.hotkeys = Hotkeys()
        self.apply_config()
        self.tts.on_status = lambda st: self.hub.emit({"type": "action", "kind": "voz", "label": st,
                                                       "ok": st == "Microsoft", "detail": st})

    def _spotify_api(self):
        """Spotify Connect (teléfono, tele, altavoces...) si está configurado."""
        try:
            from spotify_api import CLIENT_ID, SpotifyAPI

            if not CLIENT_ID:
                return None
            api = SpotifyAPI()
        except Exception:
            log.exception("Spotify API no disponible")
            return None

        def page(action: str, query: dict) -> tuple[int, str]:
            if action == "login":
                return 302, api.login_url()
            if action == "callback":
                ok, msg = api.callback(query)
                return (200 if ok else 400), msg
            return 404, "No existe"

        self.hub.pages["spotify"] = page
        self.actions.spotify_api = api
        threading.Thread(target=api.poll_forever, daemon=True).start()
        if api.should_ask():  # primera vez: abre la página de permiso de Spotify
            log.info("Pidiendo permiso a Spotify en el navegador")
            os.startfile(self.hub.url + "spotify/login")
        return api

    def _make_brain(self):
        from brain import ClaudeBrain

        brain = ClaudeBrain(self.actions.app_names(), model=CLAUDE_MODEL)
        if brain.available():
            try:
                brain.start()
                return brain
            except Exception:
                log.exception("No se pudo arrancar Claude Code")
        return self._local_brain()

    def _local_brain(self):
        from brain import LocalBrain

        if self.fallback is None:
            self.fallback = LocalBrain(self.actions.app_names())
        return self.fallback

    # -- eventos para la interfaz ---------------------------------------------
    _last_state = ("", "")

    def state(self, value: str, detail: str = "") -> None:
        if (value, detail) != self._last_state:  # sin repetir "listening" cada 5 s
            self._last_state = (value, detail)
            log.info("Estado: %s %s", value, detail)
        self.hub.emit({"type": "state", "state": value, "detail": detail,
                       "brain": getattr(getattr(self, "brain", None), "name", "")})

    _last_level = 0.0

    def level(self, value: float, source: str) -> None:
        self.hub.emit({"type": "level", "value": round(value, 3), "source": source})

    def _music_watch(self) -> None:
        last = None
        while True:
            try:
                win = spotify_ctl.spotify_window()
                title = win[1] if win else ""
                playing = spotify_ctl.is_playing()
                self.mic.detector.strict = playing  # la batería no cuenta como aplausos
                device = ""
                api = self.spotify_api
                np_ = api.now_playing() if api is not None and api.authorized() else None
                if np_:  # con la API: también lo que suena en el teléfono o la tele
                    title, device = np_["title"], np_["device"]
                    playing = playing or np_["playing"]
                    shown = title
                else:
                    shown = title if playing else ""
                if (shown, playing, device) != last:
                    last = (shown, playing, device)
                    self.hub.emit({"type": "music", "title": shown, "device": device,
                                   "open": bool(win) or bool(np_), "playing": playing})
            except Exception:
                log.debug("music watch", exc_info=True)
            time.sleep(1)

    def on_command(self, cmd: dict) -> None:
        kind = cmd.get("type")
        if kind == "interrupt":
            log.info("Interrupción desde la interfaz")
            self.interrupt.set()
        elif kind == "sleep":  # Jarvis ya no se duerme: sólo se calla
            self.interrupt.set()
        elif kind == "media":
            res = self.actions.media(str(cmd.get("cmd", "")))
            if not res.ok:
                log.info("Orden de música rechazada: %s", res.detail)
        elif kind == "power":  # botón Iniciar / Apagar
            if cmd.get("on"):
                log.info("Encendido desde la interfaz")
                self.active.set()
            else:
                log.info("Apagado desde la interfaz")
                self.active.clear()
                if hasattr(self, "mic"):  # (si aún está cargando, no hay nada que cortar)
                    self.interrupt.set()
                    self.mic._rec_done.set()  # corta la escucha en curso
            self.emit_settings()
        elif kind == "claps":  # interruptor "Modo aplausos"
            self.claps_mode = bool(cmd.get("on"))
            log.info("Modo aplausos: %s", "sí" if self.claps_mode else "no")
            self._save_settings()
            self.emit_settings()
        elif kind == "wake_word":  # interruptor "Decir «Jarvis»"
            self.wake_word = bool(cmd.get("on"))
            log.info("Hace falta decir «Jarvis»: %s", "sí" if self.wake_word else "no")
            self._save_settings()
            self.emit_settings()
        elif kind == "mute":  # botón "Silenciar micrófono"
            self.set_muted(bool(cmd.get("on")))
        elif kind == "config":  # Configuración: {"key": ..., "value": ...}
            key, value = str(cmd.get("key", "")), cmd.get("value")
            if key in CONFIG_DEFAULTS and _valid_config(key, value):
                self.cfg[key] = value
                log.info("Configuración: %s = %s", key, value)
                self._save_settings()
                if hasattr(self, "hotkeys"):  # (si aún está cargando, se aplica al terminar)
                    self.apply_config()
            self.emit_settings()
        elif kind == "text" and str(cmd.get("text", "")).strip():
            self.typed.put(str(cmd["text"]).strip()[:2000])
            if hasattr(self, "mic"):
                self.mic._rec_done.set()  # corta la escucha para atenderlo ya

    def run_exclusive(self, fn, *args, **kwargs) -> None:
        if not self.busy.acquire(blocking=False):
            log.info("Ocupado; se ignora la orden")
            return
        try:
            self.mic.set_mode("off")
            self.stop_requested = False
            fn(*args, **kwargs)
        except Exception:
            log.exception("Error atendiendo la orden")
        finally:
            time.sleep(0.3)
            self.mic.set_mode("clap")
            self.state("sleeping")
            self.busy.release()

    def _load_settings(self) -> dict:
        try:
            return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save_settings(self) -> None:
        SETTINGS_FILE.write_text(json.dumps({"claps": self.claps_mode, "wake_word": self.wake_word,
                                             **self.cfg}, ensure_ascii=False, indent=1),
                                 encoding="utf-8")

    def emit_settings(self) -> None:
        self.hub.emit({"type": "settings", "active": self.active.is_set(), "claps": self.claps_mode,
                       "wake_word": self.wake_word, "muted": self.muted, "config": self.cfg,
                       "hotkey_errors": self.hotkey_errors, "voices": VOICES})

    def set_muted(self, on: bool, beep: bool = False) -> None:
        """Silencia el micrófono (Jarvis sigue encendido, pero no oye nada) o lo reactiva."""
        self.muted = on
        if hasattr(self, "mic"):
            self.mic.muted = on
        log.info("Micrófono %s", "silenciado" if on else "activo")
        if beep:  # con el atajo la ventana puede no estar a la vista: un tono lo confirma
            import winsound

            threading.Thread(target=winsound.Beep, args=(440 if on else 880, 120), daemon=True).start()
        self.emit_settings()

    def apply_config(self) -> None:
        """Aplica la configuración al momento (sin reiniciar)."""
        import ducking
        import voice

        c = self.cfg
        self.mic.muted = self.muted
        if "JARVIS_MIC_MIN" not in os.environ:
            voice.SPEECH_MIN = SENSITIVITY[c["sensitivity"]]
        self.tts.voice = c["voice"]
        self.tts.rate = c["rate"]
        ducking.SPEAK = float(c["duck"])
        self.hotkey_errors = self.hotkeys.set({
            "silenciar": (c["hotkey_mute"], lambda: self.set_muted(not self.muted, beep=True)),
            "encender": (c["hotkey_power"], lambda: self.on_command({"type": "power", "on": not self.active.is_set()})),
        })
        for name, err in self.hotkey_errors.items():
            log.warning("Atajo %s no disponible: %s", name, err)

    def _wait_for_power(self) -> None:
        """Apagado: micro cerrado. Sólo atiende lo que se escribe en la interfaz."""
        if self.mic.stream.active:
            self.mic.stream.stop()
        self.ducker.hold = False
        self._user_ducked = False
        self.speaker.duck_to(None)  # apagado: la música vuelve a su volumen sí o sí
        self.state("sleeping")
        while not self.active.wait(0.2):
            while not self.typed.empty():
                self.text_turn(self.typed.get())
                self.state("sleeping")
        self.mic.set_mode("off")
        self.mic.stream.start()
        log.info("Jarvis escuchando: %s%s", "«Jarvis» + orden" if self.wake_word else "cualquier orden",
                 "; dos aplausos para la música" if self.claps_mode else "")

    def loop(self) -> None:
        self.emit_settings()
        self.open_ui()
        log.info("Jarvis listo y apagado: pulse Iniciar en la interfaz")
        while True:
            self.run_exclusive(self.listen_forever)
            time.sleep(1)  # sólo si algo falló: vuelve a escuchar

    def listen_forever(self) -> None:
        """Escucha sin dormirse nunca. Sólo obedece frases que empiezan por "Jarvis"."""
        self.ducker.hold = False  # la música baja mientras habla Jarvis o el usuario
        self._user_ducked = False
        self.mic.on_speech = lambda: self._user_duck(True)
        armed_until = 0.0
        while True:
            if not self.active.is_set():
                self._wait_for_power()
                self.mic.clap_event.clear()
                armed_until = 0.0
            if self.mic.clap_event.is_set():
                self.mic.clap_event.clear()
                if self.claps_mode:  # modo aplausos: música y saludo
                    log.info("¡Doble aplauso!")
                    self.ritual()
                    self._user_ducked = False  # el saludo ya devolvió la música
                    armed_until = time.monotonic() + ARMED_S
            while not self.typed.empty():
                self.text_turn(self.typed.get())
            self.state("listening")
            self.interrupt.clear()
            self._armed = time.monotonic() < armed_until
            self._early, self._name_heard = None, False
            audio = self.mic.record(max_wait=5.0, early=self._early_check)
            if audio is None or not self.active.is_set():
                self._user_duck(False)
                continue
            armed = time.monotonic() < armed_until
            t = time.monotonic()
            head = audio[: int(HEAD_S * 16000)]
            head_text = ""
            early_text = self._early_text(audio)  # ya transcrito durante la pausa
            if not self.wake_word:  # sin palabra clave: todo lo que oye puede ser una orden
                self.state("transcribing")
                text = early_text if early_text is not None else self.stt.transcribe(audio)
                log.info("Oído (%.2fs STT%s): %s", time.monotonic() - t,
                         ", ya transcrito" if early_text is not None else "", text or "(nada)")
                if self.free_turn(text, armed):
                    armed_until = time.monotonic() + ARMED_S
                else:
                    self._user_duck(False)
                continue
            if early_text is not None:  # ya se sabe qué dijo: no hace falta transcribir más
                if not armed and not CALL_START.match(_plain(early_text)):
                    self._user_duck(False)
                    continue
            if not armed and early_text is None:
                # Comprobación rápida y en silencio: ¿empieza por "Jarvis"? Si no, se
                # descarta sin transcribir el resto, sin guardarla y sin mostrarla.
                head_text = self.stt.transcribe(head, max_tokens=12)
                if not CALL_START.match(_plain(head_text)):
                    self._user_duck(False)  # no era para Jarvis: la música vuelve ya
                    continue
            self.state("transcribing")
            if early_text is not None:
                text = early_text
            else:
                text = head_text if not armed and len(audio) <= len(head) else self.stt.transcribe(audio)
            log.info("Usuario (%.2fs STT): %s", time.monotonic() - t, text or "(nada)")
            if not text:
                self._user_duck(False)
                continue
            command = _command(text, armed=True)  # ya sabemos que le hablaban
            if not command:  # "Jarvis" a secas: "¿Sí, señor?" y escucha la orden
                self.acknowledge()
                armed_until = time.monotonic() + ARMED_S
                continue
            armed_until = 0.0
            if WAKE_WORDS.search(_plain(command)) or _plain(command).strip(" .!") in ("levanta", "despierta"):  # "Jarvis, levántate": música y saludo
                self.ritual()
                self._user_ducked = False
                continue
            if self.quick(command):
                self._user_duck(False)
                continue
            self.answer(command, show_user=command)  # despedidas y [[dormir]] ya no lo duermen
            self._user_ducked = False  # al terminar de hablar Jarvis ya devolvió la música
            if self.last_answer.rstrip().endswith("?"):  # le ha preguntado algo:
                armed_until = time.monotonic() + ARMED_S  # puede contestar sin decir "Jarvis"

    def _early_check(self, audio):
        """Durante una pausa al hablar: transcribe lo oído y decide si la frase ha
        terminado (True: no esperar más), si falta la orden tras un "Jarvis" suelto (un
        silencio mayor que esperar) o si hay que seguir escuchando (None)."""
        t = time.monotonic()
        text = self.stt.transcribe(audio)
        if text and self._name_heard and SENTENCE_CALL.search(_plain(text)) is None:
            text = "Jarvis, " + text  # Whisper a veces omite el "Jarvis" que dijo antes de la pausa
        self._early = (len(audio), text)
        log.debug("Pausa: %.2fs STT -> %s", time.monotonic() - t, text)
        if not text:
            return None
        named = SENTENCE_CALL.search(_plain(text)) is not None
        if named and not _command(text, armed=True):
            self._name_heard = True
            return NAME_WAIT_S  # "Jarvis" y una pausa: seguro que viene la orden
        if self.wake_word and not self._armed and not CALL_START.match(_plain(text)):
            return True  # no empieza por "Jarvis": se descarta ya
        return True if _looks_complete(text) else None

    def _early_text(self, audio) -> str | None:
        """El texto de la comprobación anticipada si cubre toda la voz grabada."""
        early, self._early = self._early, None
        if early is None:
            return None
        n, text = early
        return text if n == len(audio) or n >= self.mic.last_loud else None

    def free_turn(self, text: str, armed: bool) -> bool:
        """Sin palabra clave: decide qué hacer con una frase oída. True si Jarvis respondió
        (la siguiente frase cuenta como parte de la conversación)."""
        if not text:
            return False
        named = SENTENCE_CALL.search(_plain(text)) is not None  # dijo "Jarvis"
        command = _command(text, armed=True)
        if named and not command:  # "Jarvis" a secas
            self.acknowledge()
            return True
        if WAKE_WORDS.search(_plain(command)) or (named and _plain(command).strip(" .!") in ("levanta", "despierta")):
            self.ritual()
            self._user_ducked = False
            return True
        if self.quick(command):
            return False
        addressed = named or armed
        if not addressed:
            words = _plain(command).split()
            if len(words) < 2 or _clean(command) in STOP_WORDS:
                return False  # "gracias", "vale", una palabra suelta de la tele...
        self.answer(command, ambient=not addressed, show_user=command)
        self.music_back()  # si no contestó (no era para él), la música vuelve
        return bool(self.last_answer)

    ACKS = ("¿Sí, señor?", "Dígame, señor.", "Le escucho, señor.", "¿Qué necesita, señor?")

    def acknowledge(self) -> None:
        """Respuesta al "Jarvis" a secas: corta, para que sepa que ya puede hablar."""
        import random

        line = random.choice(self.ACKS)
        self.hub.emit({"type": "assistant_done", "text": line})
        self.state("speaking")
        self.speaker.say_cached(line)
        self._user_ducked = False

    QUICK_LINES = {"abrir": ("Abriendo {}, señor.", "{} en camino.", "Abriendo {}."),
                   "cerrar": ("Cerrando {}, señor.", "{} cerrado.")}

    def quick(self, command: str) -> bool:
        """Órdenes instantáneas (música, volumen, brillo, abrir/cerrar apps) sin pasar por
        Claude. False si no es una de ellas o si falló (entonces la piensa Claude)."""
        import random

        import quick

        found = quick.match(command, self.actions.find_app)
        if found is None:
            return False
        verb, arg = found
        t = time.monotonic()
        res = self.actions.run(verb, arg)
        log.info("Orden rápida «%s»: %s %s -> %s %s (%.2fs)", command, verb, arg,
                 "OK" if res.ok else "FALLÓ", res.detail or res.label, time.monotonic() - t)
        if not res.ok:
            return False
        self.hub.emit({"type": "user", "text": command, "via": "voz"})
        self.hub.emit({"type": "action", "kind": res.kind, "label": res.label, "ok": True, "detail": res.detail})
        if verb in self.QUICK_LINES:
            line = random.choice(self.QUICK_LINES[verb]).format(res.label)
            line = line[0].upper() + line[1:]
            self.hub.emit({"type": "assistant_done", "text": line})
            self.state("speaking")
            self.speaker.say_cached(line)
        else:  # música, volumen, brillo: el cambio ya se nota; basta un pitido
            self.hub.emit({"type": "assistant_done", "text": f"Hecho: {res.label}."})
            self.speaker.chime()
        self.last_answer = ""
        self.music_back()
        return True

    def music_back(self) -> None:
        """La música vuelve a su volumen (si estaba bajada)."""
        self._user_ducked = False
        self.speaker.duck_to(None)

    def _user_duck(self, on: bool) -> None:
        """Baja la música a la mitad mientras el usuario habla (y la devuelve)."""
        from ducking import USER

        if on != self._user_ducked:
            self._user_ducked = on
            self.speaker.duck_to(USER if on else None)

    def ritual(self) -> None:
        """La entrada de los aplausos: Back In Black y un saludo."""
        self.open_ui()
        if PLAY_MUSIC_ON_WAKE:
            try:
                win = spotify_ctl.spotify_window()
                already = win and spotify_ctl.TRACK_TITLE.lower() in win[1].lower()
                if not already and spotify_ctl.play_on_right_monitor():
                    time.sleep(MUSIC_INTRO_SECONDS)
            except Exception:
                log.exception("No se pudo lanzar Spotify")
        greeting = self.personality.greeting(with_music=PLAY_MUSIC_ON_WAKE and spotify_ctl.is_playing())
        log.info("Saludo: %s", greeting)
        self.hub.emit({"type": "assistant_done", "text": greeting})
        self.state("speaking")
        self.speaker.say_cached(greeting)

    def open_ui(self) -> None:
        if not OPEN_UI_ON_WAKE or self.hub.clients or not (UI_DIR / "index.html").exists():
            return
        edge = Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft/Edge/Application/msedge.exe"
        if edge.exists():
            subprocess.Popen([str(edge), f"--app={self.hub.url}", "--start-maximized"])
        else:
            os.startfile(self.hub.url)

    def _barge_watch(self):
        from contextlib import nullcontext

        return self.barge.watch() if BARGE_IN_VOICE else nullcontext()

    def answer(self, text: str, ambient: bool = False, show_user: str | None = None) -> bool:
        """Responde una frase. True si la conversación debe terminar.

        `ambient`: se oyó sin "Jarvis"; Claude decide si iba para él ([[ignorar]] si no).
        `show_user`: la frase se muestra en la interfaz sólo si Jarvis contesta."""
        if _clean(text) in STOP_WORDS:
            if show_user:
                self.hub.emit({"type": "user", "text": show_user, "via": "voz"})
            farewell = self.personality.farewell()
            self.hub.emit({"type": "assistant_done", "text": farewell})
            self.state("speaking")
            self.speaker.say_cached(farewell)
            return True
        with self._barge_watch():
            done = self.reply(text, ambient=ambient, show_user=show_user)
        return done and not self.was_interrupted  # Claude pidió [[dormir]]

    def text_turn(self, text: str) -> None:
        self.hub.emit({"type": "user", "text": text, "via": "texto"})
        self.reply(text)

    def say_line(self, text: str) -> None:
        """Una frase suelta de Jarvis (resultados de arreglos, avisos)."""
        self.hub.emit({"type": "assistant_done", "text": text})
        self.state("speaking")
        self.speaker.say_stream([text])

    def reply(self, text: str, _nested: bool = False, ambient: bool = False,
              show_user: str | None = None) -> bool:
        """Pregunta al cerebro, habla la respuesta y ejecuta sus etiquetas.

        Devuelve True si el cerebro pidió terminar la conversación.
        """
        self.state("thinking")
        self.interrupt.clear()
        if self.was_interrupted:
            text = "(Te interrumpí mientras hablabas.) " + text
        if self.spotify_api is not None:
            ctx = self.spotify_api.context_line()
            if ctx:
                text = f"({ctx}) {text}"
        self.was_interrupted = False
        if ambient:
            text = AMBIENT_HINT + text
        shown_user = [show_user is None]
        ignored = False

        def show() -> None:  # la frase del usuario aparece al contestar (no si era ruido)
            if not shown_user[0]:
                shown_user[0] = True
                self.hub.emit({"type": "user", "text": show_user, "via": "voz"})

        tags_filter = TagFilter()
        full: list[str] = []
        sleep_after = False
        diagnose = False
        fixes: list[str] = []
        failures: list[str] = []
        reports: list[str] = []  # [[informe: ...]]: se muestra en la interfaz y no se lee
        t0 = time.monotonic()
        first = [True]

        filler = [""]  # herramienta en marcha: decir "un momento" mientras trabaja

        def on_tool(name: str) -> None:
            self.state("thinking", TOOL_LABELS.get(name.lower(), name))
            if filler[0] == "":
                filler[0] = name.lower()

        def pieces(brain):
            gen = brain.ask(text, on_tool=on_tool, cancel=self.interrupt)
            try:
                yield from body(gen)
            finally:
                gen.close()  # si se interrumpió, Claude recibe la orden de parar

        def body(gen):
            nonlocal sleep_after, diagnose, ignored
            for chunk in gen:
                if filler[0] not in ("", "dicho") and first[0] and not ignored:
                    import random

                    tool, filler[0] = filler[0], "dicho"
                    line = random.choice(FILLERS.get(tool, FILLERS[""])) + " "
                    show()
                    full.append(line)
                    self.hub.emit({"type": "assistant_delta", "text": line})
                    log.info("Aviso mientras trabaja (%s): %s", tool, line.strip())
                    yield line
                spoken, tags = tags_filter.feed(chunk)
                for verb, arg in tags:
                    v = _plain(verb)
                    if v == "ignorar":  # no era para Jarvis: silencio
                        ignored = True
                        continue
                    show()
                    if v == "dormir":
                        sleep_after = True
                        continue
                    if v in ("diagnostico", "diagnosticar"):
                        diagnose = True  # se hace al terminar de hablar
                        continue
                    if v == "arreglar":
                        fixes.append(arg or "todo")
                        continue
                    if v == "informe":
                        if arg.strip():
                            reports.append(arg.strip())
                            self.hub.emit({"type": "assistant_delta", "text": "\n\n" + arg.strip()})
                        continue
                    res = self.actions.run(verb, arg)
                    shown = arg if len(arg) <= 200 else arg[:200] + "…"
                    log.info("Acción %s: %s -> %s %s", verb, shown, "OK" if res.ok else "FALLÓ", res.detail or res.label)
                    self.hub.emit({"type": "action", "kind": res.kind, "label": res.label,
                                   "ok": res.ok, "detail": res.detail})
                    if not res.ok:  # un archivo no se lee entero: su nombre y el motivo
                        failures.append(f"{res.label}: {res.detail}" if res.kind == "archivo"
                                        else f"{verb} {arg}".strip())
                if spoken and first[0] and not spoken.strip():
                    continue  # espacios antes de la respuesta (o tras [[ignorar]])
                if spoken:
                    show()
                    if first[0]:
                        first[0] = False
                        log.info("Primer texto del cerebro en %.2fs", time.monotonic() - t0)
                        self.state("speaking")
                    full.append(spoken)
                    self.hub.emit({"type": "assistant_delta", "text": spoken})
                    yield spoken
            rest = tags_filter.flush()
            if rest:
                full.append(rest)
                self.hub.emit({"type": "assistant_delta", "text": rest})
                yield rest

        try:
            self.speaker.say_stream(pieces(self.brain))
        except Exception:
            log.exception("El cerebro %s falló", getattr(self.brain, "name", "?"))
            if self.interrupt.is_set():
                pass
            elif not full and getattr(self.brain, "name", "") == "claude":
                try:
                    self.speaker.say_stream(pieces(self._local_brain()))
                except Exception:
                    log.exception("El respaldo local también falló")
                    self.speaker.say_cached(SORRY)
            elif not full:
                self.speaker.say_cached(SORRY)
        answer = "".join(full).strip()
        self.last_answer = answer
        if ignored and not answer and shown_user[0] is False:
            log.info("Ignorado (no era para Jarvis): %s", show_user)
            self.state("listening")
            return False
        show()
        cut = self.interrupt.is_set()
        self.was_interrupted = cut
        log.info("JARVIS (%.2fs)%s: %s", time.monotonic() - t0, " [interrumpido]" if cut else "", answer)
        for report in reports:
            log.info("Informe en pantalla:\n%s", report)
        shown = "\n\n".join([answer, *reports]).strip()
        self.hub.emit({"type": "assistant_done", "text": shown, "interrupted": cut})
        if cut:
            self.state("listening")
            return sleep_after
        if failures:
            self.speaker.say_stream([ACTION_FAIL.format(what=" ni ".join(failures))])
        if diagnose and not _nested:
            self.state("thinking", "diagnóstico")
            report = self.doctor.run()
            self.hub.emit({"type": "action", "kind": "diagnostico", "ok": not report.problems,
                           "label": f"{len(report.problems)} problemas" if report.problems else "todo en orden",
                           "detail": str(self.doctor_report_path())})
            return self.reply(report.prompt(), _nested=True) or sleep_after
        for fix in fixes:
            self.state("thinking", "arreglando")
            ok, label, detail = self.doctor.apply(fix)
            log.info("Arreglo %s: %s %s %s", fix, "OK" if ok else "FALLÓ", label, detail)
            self.hub.emit({"type": "action", "kind": "arreglar", "label": label, "ok": ok, "detail": detail})
            self.say_line(f"Listo: {label}." if ok else f"No pude con {label}: {detail}.")
        return sleep_after

    @staticmethod
    def doctor_report_path():
        from diagnostics import REPORT_FILE

        return REPORT_FILE


def calibrate() -> None:
    import numpy as np
    import sounddevice as sd

    from clap import FLOOR_RATIO, HF_RATIO_MIN, PEAK_MIN, ClapDetector, block_stats

    print("Calibración: aplaude, habla, golpea la mesa... (Ctrl+C para salir)")
    print(f"Umbrales: pico>={PEAK_MIN}  agudos>={HF_RATIO_MIN}  ruido x{FLOOR_RATIO}")
    detector = ClapDetector()
    with sd.InputStream(samplerate=16000, channels=1, dtype="float32", blocksize=256) as s:
        while True:
            data, _ = s.read(256)
            x = data[:, 0]
            rms, peak, hf = block_stats(x)
            if detector.feed(x, time.monotonic()):
                print(">>> ¡DOBLE APLAUSO DETECTADO! <<<")
            elif peak > 0.08:
                print(f"pico={peak:.2f} rms={rms:.3f} agudos={hf:.2f} ruido={detector.floor:.4f}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--calibrate", action="store_true")
    parser.add_argument("--test", action="store_true")
    args = parser.parse_args()

    handlers: list[logging.Handler] = [logging.FileHandler(LOG_FILE, encoding="utf-8")]
    if sys.stdout is not None:
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=handlers)
    for noisy in ("httpx", "faster_whisper", "aiohttp.access"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    if args.calibrate:
        try:
            calibrate()
        except KeyboardInterrupt:
            pass
        return 0

    from filelock import FileLock, Timeout

    lock = FileLock(str(LOCK_FILE))
    try:
        lock.acquire(timeout=0)
    except Timeout:
        log.info("Jarvis ya estaba abierto: muestro la interfaz")
        edge = Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft/Edge/Application/msedge.exe"
        url = "http://127.0.0.1:8765/"
        if edge.exists():
            subprocess.Popen([str(edge), f"--app={url}", "--start-maximized"])
        else:
            os.startfile(url)
        return 0

    jarvis = Jarvis()
    if args.test:
        jarvis.mic.start()
        jarvis.run_exclusive(jarvis.ritual)
        return 0
    try:
        jarvis.loop()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
