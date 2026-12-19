"""Audio de Jarvis: micrófono continuo, Whisper en GPU y voz de Microsoft en streaming."""

from __future__ import annotations

import glob
import hashlib
import logging
import os
import queue
import re
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import sounddevice as sd

from clap import ClapDetector

log = logging.getLogger("clap_wake.voice")
HERE = Path(__file__).resolve().parent

MIC_RATE = 16000
MIC_BLOCK = 256  # 16 ms
TTS_RATE = 24000


# --- Whisper -----------------------------------------------------------------
def _add_cuda_dlls() -> None:
    """cuBLAS/cuDNN vienen como paquetes pip: hay que exponer sus DLL."""
    base = Path(np.__file__).resolve().parents[1] / "nvidia"
    for d in glob.glob(str(base / "*" / "bin")):
        os.add_dll_directory(d)
        os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")


# Frases que Whisper "alucina" con ruido o música.
_HALLUCINATIONS = re.compile(
    r"suscr[ií]bete|gracias por ver|subt[ií]tulos (realizados|por)|amara\.org|"
    r"nos vemos en el pr[oó]ximo|dale like",
    re.IGNORECASE,
)


class STT:
    def __init__(self) -> None:
        from faster_whisper import WhisperModel

        _add_cuda_dlls()
        try:
            self.model = WhisperModel("large-v3-turbo", device="cuda", compute_type="int8_float16")
            self.device = "cuda"
        except Exception:
            log.exception("Whisper en GPU no disponible; uso CPU (más lento)")
            self.model = WhisperModel("small", device="cpu", compute_type="int8")
            self.device = "cpu"
        self._lock = threading.Lock()  # la escucha de "levántate" y la conversación comparten modelo
        self.transcribe(np.zeros(MIC_RATE, dtype=np.float32))  # calienta kernels
        log.info("Whisper listo en %s", self.device)

    def transcribe(self, audio: np.ndarray, hotwords: str = "Jarvis", max_tokens: int | None = None) -> str:
        extra = {"max_new_tokens": max_tokens, "without_timestamps": True} if max_tokens else {}
        # Voz baja: se sube el volumen (hasta x8) para que Whisper y su VAD la entiendan.
        peak = float(np.percentile(np.abs(audio), 99.9)) if len(audio) else 0.0
        if 0.0005 < peak < 0.5:
            audio = np.clip(audio * min(8.0, 0.5 / peak), -1.0, 1.0).astype(np.float32)
        with self._lock:
            segments, _ = self.model.transcribe(
                audio,
                language="es",
                beam_size=1,
                vad_filter=True,
                vad_parameters={"threshold": 0.4},
                # Sin reintentos a otras temperaturas: con música de fondo Whisper repetía
                # la transcripción hasta 6 veces (4-6 s para entender un "Jarvis").
                temperature=0.0,
                condition_on_previous_text=False,
                hotwords=hotwords,
                **extra,
            )
            text = " ".join(s.text.strip() for s in segments).strip()
        if _HALLUCINATIONS.search(text):
            log.info("Descartada alucinación de Whisper: %s", text)
            return ""
        return text


# --- Cancelación de eco (WebRTC AEC3, vía livekit) ---------------------------------
AEC_FRAME = 160  # 10 ms a 16 kHz
REF_FRAME = TTS_RATE // 100  # 10 ms de la voz de Jarvis


class Echo:
    """Resta del micrófono lo que Jarvis está diciendo por los altavoces.

    El reproductor le pasa cada trozo que suena (`reverse`) y el micrófono recibe el
    audio limpio (`process`). Sin livekit devuelve el audio tal cual.
    """

    def __init__(self, enabled: bool = True) -> None:
        self.lock = threading.Lock()
        self._carry = np.zeros(0, dtype=np.float32)
        self._rcarry = np.zeros(0, dtype=np.int16)
        self.apm = None
        if not enabled:
            return  # el micro pasa tal cual (sin cancelación de eco ni supresión de ruido)
        try:
            import livekit.rtc as rtc

            self._rtc = rtc
            self.apm = rtc.AudioProcessingModule(
                echo_cancellation=True, noise_suppression=True, high_pass_filter=True
            )
        except Exception:
            log.warning("Sin cancelación de eco (instala livekit); interrumpir hablando costará más")
            self.apm = None

    def process(self, x: np.ndarray) -> list[np.ndarray]:
        buf = np.concatenate([self._carry, x]) if len(self._carry) else x
        out = []
        while len(buf) >= AEC_FRAME:
            f, buf = buf[:AEC_FRAME], buf[AEC_FRAME:]
            if self.apm is not None:
                pcm = (np.clip(f, -1, 1) * 32767).astype(np.int16)
                frame = self._rtc.AudioFrame(pcm.tobytes(), MIC_RATE, 1, AEC_FRAME)
                with self.lock:
                    self.apm.process_stream(frame)
                f = np.frombuffer(frame.data, dtype=np.int16).astype(np.float32) / 32768
            out.append(f)
        self._carry = buf
        return out

    def reverse(self, part: np.ndarray) -> None:
        if self.apm is None:
            return
        pcm = (np.clip(part, -1, 1) * 32767).astype(np.int16)
        buf = np.concatenate([self._rcarry, pcm]) if len(self._rcarry) else pcm
        while len(buf) >= REF_FRAME:
            f, buf = buf[:REF_FRAME], buf[REF_FRAME:]
            frame = self._rtc.AudioFrame(f.tobytes(), TTS_RATE, 1, REF_FRAME)
            with self.lock:
                self.apm.process_reverse_stream(frame)
        self._rcarry = buf


# --- Micrófono ----------------------------------------------------------------
# Sensibilidad: hay voz cuando el nivel supera SPEECH_K veces el ruido de fondo
# (y nunca por debajo de SPEECH_MIN). Más bajo = oye hablando más flojo.
SPEECH_MIN = float(os.environ.get("JARVIS_MIC_MIN", "0.005"))
SPEECH_K = 2.5
# Tope: con música alta (o un golpe de batería al calibrar) el umbral se disparaba hasta
# 0.15 y había que gritar; la voz normal llega al micro del portátil a 0.10-0.20.
SPEECH_MAX = float(os.environ.get("JARVIS_MIC_MAX", "0.06"))


class Mic:
    """Un único stream de entrada que alimenta al detector o a la grabación."""

    def __init__(self, on_level: Callable[[float], None], echo: Echo) -> None:
        self.on_level = on_level
        self.echo = echo
        self.detector = ClapDetector()
        self.clap_event = threading.Event()
        self.mode = "clap"  # clap | record | off
        self.muted = False  # silenciado desde la interfaz o con el atajo: no oye nada
        self._last_level = 0.0
        self._rec_done = threading.Event()
        self.on_speech: Callable[[], None] | None = None  # al empezar a hablar el usuario
        # Audio ya sin eco, en tramos de 10 ms:
        self.recent: deque[tuple[float, float]] = deque(maxlen=600)  # (t, rms) 6 s
        self.ring: deque[np.ndarray] = deque(maxlen=120)  # último 1,2 s
        self.stream = self._open()
        self._started = time.monotonic()

    def _open(self):
        return sd.InputStream(
            samplerate=MIC_RATE,
            channels=1,
            dtype="float32",
            blocksize=MIC_BLOCK,
            callback=self._callback,
        )

    def start(self) -> None:
        self.stream.start()

    def restart(self) -> None:
        """Vuelve a abrir el micrófono (p. ej. si Windows lo cambió o dejó de mandar audio)."""
        try:
            self.stream.stop()
            self.stream.close()
        except Exception:
            log.debug("cerrando micro", exc_info=True)
        self.stream = self._open()
        self.stream.start()
        log.info("Micrófono reiniciado")

    def set_mode(self, mode: str) -> None:
        if mode == "clap":
            self.detector.reset()
            self.clap_event.clear()
            self._started = time.monotonic()
        self.mode = mode

    def _callback(self, indata, frames, t, status) -> None:  # noqa: ARG002
        x = indata[:, 0].copy()
        if self.muted:
            x[:] = 0.0  # como si no hubiera sonido: ni voz ni aplausos
        now = time.monotonic()
        rms = float(np.sqrt(np.mean(x * x)))
        if now - self._last_level > 0.05:
            self._last_level = now
            self.on_level(min(1.0, rms * 12))
        if self.mode in ("clap", "record"):  # aplausos sobre el audio original (también escuchando)
            if now - self._started > 0.5 and self.detector.feed(x, now):
                self.clap_event.set()
        for f in self.echo.process(x):
            r = float(np.sqrt(np.mean(f * f)))
            self.recent.append((now, r))
            self.ring.append(f)
            if self.mode == "record":
                self._rec_feed(f, r, now)

    def floor(self, seconds: float = 3.0, pct: float = 20) -> float:
        """Ruido de fondo: percentil `pct` del nivel reciente (20 = pausas entre palabras;
        50 = ambiente típico, música incluida)."""
        now = time.monotonic()
        vals = [r for t, r in list(self.recent) if t >= now - seconds]
        return max(0.003, float(np.percentile(vals, pct))) if vals else 0.004

    def snapshot(self, seconds: float) -> np.ndarray:
        blocks = list(self.ring)[-max(1, int(seconds * MIC_RATE / AEC_FRAME)):]
        return np.concatenate(blocks) if blocks else np.zeros(0, dtype=np.float32)

    # Grabación con detección de fin de frase adaptativa al ruido ambiente.
    # Con `prebuffer` (el usuario ya está hablando: interrupción) no espera a que empiece.
    def record(
        self, max_wait: float = 6.0, max_len: float = 15.0, end_silence: float = 1.1,
        prebuffer: np.ndarray | None = None, floor: float | None = None,
        early: Callable[[np.ndarray], object] | None = None, early_silence: float = 0.45,
    ) -> np.ndarray | None:
        """Graba una frase. Termina tras `end_silence` s de silencio.

        Con `early`, en cuanto hay `early_silence` s de pausa se le pasa lo grabado (para
        transcribirlo ya): si devuelve True la frase está completa y termina en ese momento
        (si no se volvió a hablar mientras tanto); si devuelve un número, ése pasa a ser el
        silencio que se espera (p. ej. más tras un "Jarvis" suelto); None, sigue igual.
        """
        self._frames: list[np.ndarray] = [prebuffer] if prebuffer is not None and len(prebuffer) else []
        self._rec_samples = sum(len(f) for f in self._frames)
        self.last_loud = 0  # muestras grabadas cuando se oyó voz por última vez
        self._noise: list[float] = [floor] if floor else []
        self._calib = 0.0 if prebuffer is not None else 0.25
        self._loud = 0
        self._speech = prebuffer is not None
        self._quiet_since: float | None = None
        self._rec_start = time.monotonic()
        self._max_wait, self._max_len, self._end_silence = max_wait, max_len, end_silence
        self._rec_done.clear()
        self.mode = "record"
        deadline = time.monotonic() + max_wait + max_len + 2
        checked = None  # pausa que ya se comprobó
        while not self._rec_done.wait(0.03) and time.monotonic() < deadline:
            qs = self._quiet_since
            if early is None or not self._speech or qs is None or qs == checked:
                continue
            if time.monotonic() - qs < early_silence:
                continue
            checked = qs
            n = len(self._frames)
            audio = np.concatenate(self._frames[:n])
            verdict = early(audio)
            if verdict is True and self._quiet_since == qs:  # completa y no volvió a hablar
                self.mode = "off"
                return audio
            if not isinstance(verdict, bool) and isinstance(verdict, (int, float)):
                self._end_silence = float(verdict)
        self.mode = "off"
        if not self._speech or not self._frames:
            return None
        return np.concatenate(self._frames)

    def _rec_feed(self, x: np.ndarray, rms: float, now: float) -> None:
        self._frames.append(x)
        self._rec_samples += len(x)
        elapsed = now - self._rec_start
        if elapsed < self._calib:
            self._noise.append(rms)
            return
        thr = min(SPEECH_MAX, max(SPEECH_MIN, SPEECH_K * float(np.median(self._noise or [0.003]))))
        if rms > thr:
            self._loud += 1
            if self._loud >= 4:  # 40 ms seguidos
                if not self._speech and self.on_speech is not None:
                    self.on_speech()
                self._speech = True
            if self._loud >= 3:  # un clic suelto no alarga la frase
                self._quiet_since = None
                self.last_loud = self._rec_samples
        else:
            self._loud = 0
            if self._speech:
                if self._quiet_since is None:
                    self._quiet_since = now
                elif now - self._quiet_since > self._end_silence:
                    self._rec_done.set()
        if (not self._speech and elapsed > self._max_wait) or elapsed > self._max_len:
            self._rec_done.set()


# --- Voz (Microsoft Edge, neuronal y gratuita) --------------------------------------
VOICE = os.environ.get("JARVIS_VOICE", "es-ES-AlvaroNeural")
VOICE_RATE = "+5%"  # un pelín más ágil que la velocidad por defecto
_SILENCE = 0.006  # nivel por debajo del cual se considera silencio
_KEEP_TAIL = int(TTS_RATE * 0.12)  # pausa natural que se deja al final de cada frase


class TTS:
    """Voz neuronal de Microsoft (edge-tts) en streaming; sin Internet, la voz de Windows.

    `stream(text)` entrega PCM de 16 bits a 24 kHz a medida que llega, sin el silencio
    inicial ni el casi segundo de silencio final que trae cada frase.
    """

    def __init__(self, voice: str = VOICE) -> None:
        self.voice = voice
        self.rate = VOICE_RATE  # se puede cambiar desde Configuración
        self.cache_dir = HERE / "cache"
        self.cache_dir.mkdir(exist_ok=True)
        self.status = "Microsoft"
        self.last_error = ""
        self.on_status: Callable[[str], None] | None = None  # aviso a la interfaz

    # -- Microsoft ---------------------------------------------------------------------
    def _mp3_chunks(self, text: str) -> Iterator[bytes]:
        """Trozos de MP3 tal como llegan del servicio (la descarga corre en otro hilo)."""
        import asyncio

        import edge_tts

        q: queue.Queue = queue.Queue()

        def run() -> None:
            async def go() -> None:
                async for c in edge_tts.Communicate(text, self.voice, rate=self.rate).stream():
                    if c["type"] == "audio":
                        q.put(c["data"])

            try:
                asyncio.run(go())
                q.put(None)
            except Exception as exc:
                q.put(exc)

        threading.Thread(target=run, daemon=True).start()
        while True:
            item = q.get(timeout=15)
            if item is None:
                return
            if isinstance(item, Exception):
                raise item
            yield item

    def _edge_stream(self, text: str) -> Iterator[np.ndarray]:
        """Decodifica el MP3 sobre la marcha a int16 mono 24 kHz."""
        import av

        codec = av.CodecContext.create("mp3", "r")
        rs = av.AudioResampler(format="s16", layout="mono", rate=TTS_RATE)

        def frames(packets):
            for pkt in packets:
                for frame in codec.decode(pkt):
                    for f2 in rs.resample(frame):
                        # to_ndarray respeta el nº real de muestras (planes[0] trae relleno
                        # al final de cada trozo: eso eran los chasquidos)
                        yield f2.to_ndarray().reshape(-1)

        for data in self._mp3_chunks(text):
            yield from frames(codec.parse(data))
        yield from frames(codec.parse(b""))
        for frame in codec.decode(None):
            for f2 in rs.resample(frame):
                yield f2.to_ndarray().reshape(-1)
        for f2 in rs.resample(None):
            yield f2.to_ndarray().reshape(-1)

    @staticmethod
    def _trim(chunks: Iterable[np.ndarray]) -> Iterator[bytes]:
        """Quita el silencio inicial y deja sólo una pausa corta al final."""
        started = False
        pending: list[np.ndarray] = []  # silencio que sólo sale si luego hay voz
        for x in chunks:
            if not len(x):
                continue
            loud = np.flatnonzero(np.abs(x) > _SILENCE * 32768)
            if not started:
                if not len(loud):
                    continue
                started = True
                x = x[max(0, loud[0] - int(TTS_RATE * 0.02)):]
                loud = loud - loud[0]
            if len(loud):
                cut = loud[-1] + 1
                for p in pending:
                    yield p.tobytes()
                pending = []
                yield x[:cut].tobytes()
                if cut < len(x):
                    pending.append(x[cut:])
            else:
                pending.append(x)
        tail = np.concatenate(pending) if pending else np.zeros(0, dtype=np.int16)
        if len(tail):
            yield tail[:_KEEP_TAIL].tobytes()

    # -- Windows (sin Internet) ---------------------------------------------------------------
    @staticmethod
    def _sapi(text: str) -> bytes:
        """Voz de Windows, sin Internet (calidad básica)."""
        import tempfile
        import wave

        import comtypes.client

        comtypes.CoInitialize()
        voice = comtypes.client.CreateObject("SAPI.SpVoice")
        for v in voice.GetVoices():
            if any(w in v.GetDescription() for w in ("Spanish", "Español", "español")):
                voice.Voice = v
                break
        stream = comtypes.client.CreateObject("SAPI.SpFileStream")
        fmt = comtypes.client.CreateObject("SAPI.SpAudioFormat")
        fmt.Type = 26  # SAFT24kHz16BitMono
        stream.Format = fmt
        path = Path(tempfile.gettempdir()) / f"jarvis_sapi_{threading.get_ident()}.wav"
        stream.Open(str(path), 3)  # SSFMCreateForWrite
        voice.AudioOutputStream = stream
        voice.Speak(text)
        stream.Close()
        with wave.open(str(path), "rb") as w:
            data = w.readframes(w.getnframes())
        path.unlink(missing_ok=True)
        return data

    def _set_status(self, status: str) -> None:
        if status != self.status:
            self.status = status
            log.warning("Voz: %s", status)
            if self.on_status:
                self.on_status(status)

    # -- API ------------------------------------------------------------------------------------
    def stream(self, text: str) -> Iterator[bytes]:
        """PCM a medida que llega. Si Microsoft falla antes de empezar, usa la voz de Windows."""
        sent = False
        try:
            for pcm in self._trim(self._edge_stream(text)):
                sent = True
                yield pcm
            self._set_status("Microsoft")
            return
        except GeneratorExit:
            raise
        except Exception as exc:
            self.last_error = f"voz de Microsoft no disponible ({exc})"
            if sent:  # ya sonó parte de la frase: no la repite con otra voz
                log.warning("La voz se cortó a media frase: %s", exc)
                return
        log.warning("%s; uso la voz de Windows", self.last_error)
        self._set_status("voz básica de Windows (sin Internet)")
        yield self._sapi(text)

    def synth(self, text: str) -> bytes:
        return b"".join(self.stream(text))

    def _cache_path(self, text: str) -> Path:
        key = hashlib.sha1(f"{self.voice}|{self.rate}|{text}".encode()).hexdigest()[:16]
        return self.cache_dir / f"{key}.pcm"

    def is_cached(self, text: str) -> bool:
        return self._cache_path(text).exists()

    def cached(self, text: str) -> bytes:
        path = self._cache_path(text)
        if path.exists():
            return path.read_bytes()
        pcm = self.synth(text)
        if self.status == "Microsoft":  # la voz de Windows no se guarda
            path.write_bytes(pcm)
        return pcm


_SENTENCE_END = re.compile(r"(?<=[.!?…:;])\s+")


class Speaker:
    """Habla un flujo de texto frase a frase: sintetiza la siguiente mientras suena."""

    def __init__(
        self, tts: TTS, on_level: Callable[[float], None], stop: threading.Event, echo: Echo
    ) -> None:
        self.tts = tts
        self.echo = echo
        self.on_level = on_level
        self.stop = stop  # al activarse, se calla en menos de 50 ms
        self.out_hist: deque[tuple[float, float]] = deque(maxlen=200)
        self.ducker = None  # baja las demás apps mientras habla (ducking.Ducker)
        self._ducked = False  # chime() puede sonar antes que cualquier play_pcm()

    def duck_to(self, fraction: float | None) -> None:
        """Ajusta las demás apps (None = volumen original), en segundo plano para no
        retrasar la voz y en un solo hilo para que los cambios se apliquen en orden."""
        if self.ducker is None:
            return
        if not hasattr(self, "_duck_pool"):
            from concurrent.futures import ThreadPoolExecutor

            self._duck_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="duck")
        if fraction is None:
            self._duck_pool.submit(self.ducker.restore)
        else:
            self._duck_pool.submit(self.ducker.level, fraction)

    def _duck(self, speaking: bool) -> None:
        from ducking import LISTEN, SPEAK

        if speaking:
            self.duck_to(SPEAK)
        else:  # en conversación se queda bajo para escuchar; si no, vuelve al original
            self.duck_to(LISTEN if self.ducker is not None and self.ducker.hold else None)

    RESTORE_AFTER_S = 0.5  # la música vuelve medio segundo después de que Jarvis calle

    def play_pcm(self, chunks: Iterable[bytes]) -> None:
        """Reproduce y baja las demás apps sólo mientras suena algo.

        `chunks` puede entregar b"" mientras espera (Claude aún piensa o ejecuta una
        acción): si el silencio pasa de RESTORE_AFTER_S, la música vuelve ya.
        """
        self._ducked = False
        try:
            self._play(chunks)
        finally:
            if self._ducked:
                self._duck(False)

    def _play(self, chunks: Iterable[bytes], duck: bool = True) -> None:
        busy_until = 0.0  # cuándo termina de sonar lo ya enviado a la tarjeta
        with sd.OutputStream(samplerate=TTS_RATE, channels=1, dtype="float32", latency=0.25) as out:
            for pcm in chunks:
                if self.stop.is_set():
                    break
                if not pcm:  # esperando: ¿devolvemos ya la música?
                    if self._ducked and time.monotonic() > busy_until + self.RESTORE_AFTER_S:
                        self._duck(False)
                        self._ducked = False
                    continue
                if duck and not self._ducked:
                    self._duck(True)
                    self._ducked = True
                busy_until = max(busy_until, time.monotonic()) + len(pcm) / 2 / TTS_RATE
                data = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768
                for i in range(0, len(data), 1200):  # 50 ms
                    if self.stop.is_set():
                        out.abort()  # descarta lo que quedaba en el búfer
                        break
                    part = data[i : i + 1200]
                    self.echo.reverse(part)  # referencia para cancelar su eco
                    out.write(part.reshape(-1, 1))
                    r = float(np.sqrt(np.mean(part * part)))
                    self.out_hist.append((time.monotonic(), r))
                    self.on_level(min(1.0, r * 5))
        self.on_level(0.0)

    def chime(self) -> None:
        """Dos notas cortas: "le escucho"."""
        t = np.arange(int(TTS_RATE * 0.09)) / TTS_RATE
        env = np.minimum(1, np.minimum(t, t[::-1]) / 0.01)  # sin chasquidos al empezar/acabar
        notes = [np.sin(2 * np.pi * f * t) * env * 0.18 for f in (880, 1320)]
        tone = np.concatenate([notes[0], np.zeros(int(TTS_RATE * 0.03)), notes[1]])
        # Sin tocar el volumen de las demás apps: es un pitido corto y no hay nada que
        # devuelva la música después (antes la dejaba bajada).
        self._play([(tone * 32767).astype(np.int16).tobytes()], duck=False)

    def say_cached(self, text: str) -> None:
        self.play_pcm([self.tts.cached(text)])

    def say_stream(self, pieces: Iterable[str]) -> None:
        """`pieces` son fragmentos de texto ya sin etiquetas."""
        sentences: queue.Queue = queue.Queue()
        order: queue.Queue = queue.Queue()  # una cola de audio por frase, en orden

        def fill(sentence: str, out: queue.Queue) -> None:
            try:
                for pcm in self.tts.stream(sentence):
                    if self.stop.is_set():
                        break
                    out.put(pcm)
            except Exception:
                log.exception("La voz falló con: %s", sentence)
            out.put(None)

        def synth_worker() -> None:
            # Cada frase se descarga en cuanto llega (en paralelo con las demás) y suena
            # a medida que llega: no hay que esperar a que termine la anterior.
            while (s := sentences.get()) is not None:
                if self.stop.is_set():
                    continue  # no sintetiza lo que ya no se dirá
                out: queue.Queue = queue.Queue()
                threading.Thread(target=fill, args=(s, out), daemon=True).start()
                order.put(out)
            order.put(None)

        def audio_iter():
            # b"" = "sigo esperando": el reproductor lo usa para devolver la música a tiempo
            q = None
            while not self.stop.is_set():
                try:
                    if q is None:
                        q = order.get(timeout=0.1)
                        if q is None:
                            return
                        continue
                    pcm = q.get(timeout=0.1)
                except queue.Empty:
                    yield b""
                    continue
                if pcm is None:
                    q = None
                else:
                    yield pcm

        threading.Thread(target=synth_worker, daemon=True).start()
        player = threading.Thread(target=lambda: self.play_pcm(audio_iter()), daemon=True)
        player.start()

        buf = ""
        try:
            for piece in pieces:
                if self.stop.is_set():
                    buf = ""
                    break
                buf += piece
                parts = _SENTENCE_END.split(buf)
                # Envía frases completas; la primera puede ser corta para empezar antes.
                while len(parts) > 1 and len(parts[0]) >= 12:
                    sentences.put(parts.pop(0).strip())
                buf = " ".join(parts) if len(parts) > 1 else parts[0]
        finally:
            if hasattr(pieces, "close"):
                pieces.close()  # corta también al cerebro si se interrumpió
            if buf.strip() and not self.stop.is_set():
                sentences.put(buf.strip())
            sentences.put(None)
            player.join()


# --- Interrupción por voz ---------------------------------------------------------
class BargeIn:
    """Detecta que el usuario habla mientras Jarvis piensa o habla.

    Trabaja sobre el micro ya limpio por la cancelación de eco (Echo). Aun así queda
    algo de eco residual: se aprende cuánto (acoplamiento) y sólo cuenta como
    interrupción la energía que lo supera, sostenida y con forma de voz (Silero VAD).
    """

    WINDOW = 0.35   # s de voz sostenida necesarios
    NEED = 0.7      # fracción de bloques por encima del umbral en la ventana
    K = 2.2         # margen sobre el eco estimado
    WARMUP = 0.5    # s iniciales de cada respuesta: sólo aprende el eco

    def __init__(self, mic: Mic, speaker: Speaker, interrupt: threading.Event) -> None:
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        self.mic, self.speaker, self.interrupt = mic, speaker, interrupt
        self._vad = get_speech_timestamps
        self._vad_opts = VadOptions(threshold=0.5, min_speech_duration_ms=150,
                                    min_silence_duration_ms=100)
        self._vad(np.zeros(MIC_RATE // 2, dtype=np.float32), self._vad_opts)  # carga el modelo
        self.coupling: float | None = None
        self.audio: np.ndarray | None = None

    def take(self) -> np.ndarray | None:
        audio, self.audio = self.audio, None
        return audio

    @contextmanager
    def watch(self):
        done = threading.Event()
        th = threading.Thread(target=self._run, args=(done,), daemon=True)
        th.start()
        try:
            yield
        finally:
            done.set()
            th.join(timeout=1)

    def _run(self, done: threading.Event) -> None:
        t0 = time.monotonic()
        floor = self.mic.floor()
        ratios: list[float] = []
        first_out: float | None = None
        while not done.wait(0.03):
            now = time.monotonic()
            blocks = [(t, r) for t, r in list(self.mic.recent) if t >= max(t0, now - self.WINDOW)]
            outs = [(t, r) for t, r in list(self.speaker.out_hist) if t >= max(t0, now - self.WINDOW - 0.6)]
            if outs and first_out is None:
                first_out = outs[0][0]
            # Primer medio segundo de su voz: sólo aprende cuánto eco le llega.
            learning = first_out is not None and now - first_out < self.WARMUP
            if len(blocks) < 15:
                continue
            if self.coupling is not None:
                c = self.coupling
            else:
                c = 1.5  # prudente hasta conocer el eco de esta sala
            if len(ratios) >= 10:
                c = max(self.coupling or 0.0, float(np.percentile(ratios, 90)))
            loud = 0
            for t, r in blocks:
                ref = max((o for to, o in outs if t - 0.5 <= to <= t + 0.05), default=0.0)
                if learning:
                    if ref > 0.02:
                        ratios.append(max(0.0, r - floor) / ref)
                    continue
                thr = max(0.012, 3 * floor) + self.K * c * ref
                if r > thr:
                    loud += 1
                elif ref > 0.02:
                    ratios.append(max(0.0, r - floor) / ref)
            if learning or loud < self.NEED * len(blocks):
                continue
            audio = self.mic.snapshot(0.5)
            if not self._vad(audio, self._vad_opts):
                continue
            log.info("Interrupción por voz (eco x%.2f, ruido %.4f)", c, floor)
            self.audio = self.mic.snapshot(0.8)
            self.interrupt.set()
            break
        if len(ratios) >= 20:  # recuerda el acoplamiento para la próxima vez
            p90 = float(np.percentile(ratios, 90))
            self.coupling = p90 if self.coupling is None else 0.7 * self.coupling + 0.3 * p90
