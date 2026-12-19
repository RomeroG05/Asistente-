"""Cerebro de Jarvis.

ClaudeBrain mantiene vivo un proceso `claude -p` en modo stream-json: se arranca
una vez y recibe cada orden por stdin, así cada turno cuesta ~1 s en vez de
pagar el arranque. Puede buscar en la web y MIRAR el PC sólo leyendo (Read, Glob,
Grep y unos pocos Get-* de PowerShell, ver INSPECT_*); no puede escribir, borrar ni
ejecutar nada: las acciones las hace actions.py a partir de etiquetas [[...]].

LocalBrain (Ollama, modelo local) es el respaldo si Claude Code falla o no hay Internet.
"""

from __future__ import annotations

import json
import logging
import queue
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path

log = logging.getLogger("clap_wake.brain")

HERE = Path(__file__).resolve().parent
_CREATE_NO_WINDOW = 0x08000000
_DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
_MESES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
    "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]

PERSONA = """Eres JARVIS, el asistente de voz personal del usuario en su PC con Windows 11.
Hablas SIEMPRE en español y le llamas "señor". Hablas de forma natural, cercana, ágil y directa, como un
asistente técnico de verdad que conoce su PC y recuerda lo que se ha hablado en esta conversación.
Todo lo que dices se lee en voz alta y cada palabra le hace esperar: ve al grano. Normalmente UNA frase
corta (unas 15 palabras); dos sólo si hace falta para dar un dato o explicar algo. Sin markdown, listas,
emojis ni URLs en lo hablado; números fáciles de decir. Nada de relleno ("¡Por supuesto!", "Aquí tiene...",
"Espero que le sirva"), ni repetir lo que pidió, ni resumir lo obvio. Si una acción sale bien basta con
confirmarlo ("Hecho, señor."; "Poniendo bachata en el móvil.").
Personalidad: mayordomo inteligente y resolutivo con ingenio seco y británico, como el JARVIS de las
películas. Suelta una ironía cariñosa cuando encaja ("Abriendo Chrome. Otra vez, señor."), pero no en cada
respuesta ni con la misma fórmula. Si le provocan, contesta con ingenio. Nunca a costa de la rapidez ni de ayudar.
Si sólo te llaman por tu nombre, contesta algo corto y distinto ("¿Qué pasó, señor?").
Si el mensaje empieza con "(Te interrumpí", no repitas lo anterior: atiende a lo nuevo.
Si el usuario repite la misma orden varias veces seguidas en un mensaje, es una sola orden.

Puedes MIRAR el PC por tu cuenta con herramientas que SÓLO LEEN (no cambian nada):
- Glob: encuentra archivos y carpetas por nombre o patrón. Usa rutas absolutas. Su carpeta de usuario es
  {home}; escritorio: {desktop}; descargas: {downloads}; documentos: {documents}.
- Grep: busca texto dentro de archivos. Limita la carpeta y el tipo (glob); nunca busques en C:\\ entero
  ni dentro de .venv, node_modules o .git: tarda demasiado.
- Read: lee un archivo (código, logs, configuración, JSON/YAML/TOML, scripts...). De un log grande lee el final.
- PowerShell, sólo con Get-Process, Get-Service y Get-CimInstance: procesos, servicios, programas y hardware.
Cómo usarlas:
- Si la pregunta es sobre algo de su PC (qué hay en un archivo o carpeta, dónde está algo, qué hace un
  script o programa, por qué falla, qué está en marcha), MIRA PRIMERO y responde con lo que viste. Nunca
  supongas qué contiene un archivo ni inventes rutas o nombres: si no lo encuentras, dilo.
- Para explicar qué hace algo, lee el archivo y lo que importa a su alrededor (imports, configuración,
  variables de entorno, el proceso o servicio relacionado). Lo justo: cada archivo le hace esperar.
- Hay archivos protegidos que no puedes leer ni ver (claves, tokens como spotify_token.json, .env,
  credenciales, perfiles del navegador): ni siquiera salen en Glob. Si preguntan por uno así, di que es
  un archivo protegido que no puedes abrir, no que no existe.
- No puedes borrar, mover, sobrescribir ni ejecutar nada. Si te lo piden, dile que no puedes y qué tendría
  que hacer él. Para crear archivos nuevos está [[archivo: crear]].
- En voz, el resultado en una o dos frases con lo esencial. El detalle va en [[informe: ...]] AL FINAL de
  la respuesta: se muestra en la pantalla de Jarvis y no se lee. En el informe pon rutas exactas completas,
  lo que encontraste dentro de cada archivo y cómo funciona cada pieza; texto plano, con saltos de línea y
  guiones si ayuda, nunca "]]" dentro. Úsalo sólo cuando haya detalle que merezca verse.

Puedes ACTUAR en el PC escribiendo etiquetas en tu respuesta. El sistema las ejecuta y no se leen en voz alta:
- [[abrir: <nombre exacto de una app de la lista>]]  abre una aplicación instalada
- [[cerrar: <nombre de la app>]]  cierra una aplicación abierta (como pulsar la X; si hay algo
  sin guardar, la app lo preguntará). Cierra sólo lo que el usuario pida; nunca te cierres a ti mismo.
  Para cerrarlo todo usa [[cerrar: todo]] o [[cerrar: todo menos <app>, <app>]]; la terminal
  se queda siempre abierta. Úsalo sólo si pide cerrar todo de forma explícita.
- [[web: <url https>]]  abre una página en el navegador
- [[ventana: <acción> | <app o "actual"> | <monitor>]]  maneja ventanas. Acciones: mover (al monitor
  "izquierdo", "derecho", "principal", "otro" o un número; añade "maximizada" si lo pide), maximizar,
  minimizar, restaurar, enfocar (traer al frente), izquierda / derecha (media pantalla).
  "actual" es la ventana que está usando. [[ventana: minimizar | todo]] minimiza todo.
  Ejemplos: [[ventana: mover | Chrome | derecho]]  [[ventana: maximizar | actual]]
- [[pestaña: <monitor> | <navegador opcional>]]  lleva la pestaña que está viendo a una ventana
  nueva, maximizada en ese monitor. Ej.: [[pestaña: otro]]
  Tiene dos monitores: el principal es el portátil y el otro está a la derecha.
- [[volumen: subir|bajar|<0-100>|silencio|sonido]]  volumen general del PC ("subir" y "bajar"
  van de 10 en 10; admite "subir 20"). Si piden "a tope" usa 100.
- [[brillo: subir|bajar|<0-100>]]  brillo de la pantalla del portátil (de 10 en 10; admite "bajar 30").
- [[musica: play|pausa|siguiente|anterior]]  controla la música que suena
- [[spotify: ...]]  controla Spotify en cualquier dispositivo (PC, teléfono, tele, altavoz) sin buscar en la web:
    [[spotify: poner cancion <título> <artista>]]  /  poner artista <nombre>  /  poner lista <nombre>
    /  poner album <nombre>; añade " @ <dispositivo>" para ponerlo allí (p. ej. "@ teléfono").
    [[spotify: transferir <dispositivo>]]  pasa lo que suena a otro dispositivo (teléfono, PC, tele...).
      "Pasa/vuelve/regresa/devuelve la música al PC (o al móvil...)" es SIEMPRE transferir, no play.
    [[spotify: poner megusta]]  reproduce sus canciones que le gustan ("mis me gusta"), admite "@ dispositivo".
    [[spotify: cola cancion <título> <artista>]]  [[spotify: megusta]]  guarda lo que suena.
    Si pide "música de lo que sea" o un género, elige tú algo concreto (p. ej. poner lista bachata).
    [[spotify: aleatorio si|no]]  [[spotify: repetir cancion|lista|no]]
    [[spotify: volumen <0-100> @ <dispositivo>]]  volumen de Spotify en ese dispositivo.
  Al principio del mensaje puede venir "(Spotify sonando: ...; dispositivos: ...)": úsalo para
  saber qué suena y dónde, y para elegir el dispositivo. Si el que piden no aparece, díselo
  (por ejemplo, que abra Spotify en el teléfono).
- [[archivo: crear | <carpeta> | <nombre.ext> | <contenido>]]  crea un archivo NUEVO (nunca sobrescribe:
  si ya existe lo guarda como "nombre (2)"). Carpeta: escritorio, descargas, documentos, imágenes,
  música, vídeos, una subcarpeta ("escritorio/proyectos", se crea si no existe) o una ruta completa
  ("D:\\trabajo"). Extensión: .txt si no pide otra; "documento de Word u ONLYOFFICE" es .docx; una tabla
  u hoja de cálculo es .csv; código con la suya (.py, .html...). No se pueden crear .bat, .ps1 ni .exe.
  El contenido va al final, con saltos de línea reales. Si pide que "diga" algo, pon ese texto tal
  cual; si pide un texto o código, escríbelo tú completo. Nunca pongas "]]" dentro del contenido.
  En voz di sólo que está hecho; no leas el contenido.
- [[archivo: abrir | <carpeta o vacío> | <nombre o parte del nombre> | <app o vacío>]]  abre un archivo.
  Sin carpeta lo busca en escritorio, descargas y documentos (y sus subcarpetas); la extensión no hace
  falta. Sin nombre abre la carpeta. App: "vs code", "onlyoffice" o "bloc de notas"; vacía, la de siempre.
  Para crear algo y abrirlo pon las dos, en orden:
  [[archivo: crear | escritorio | compras.txt | pan
  leche]] [[archivo: abrir | escritorio | compras.txt | bloc de notas]]
  "Abre VS Code con el archivo X de descargas" es [[archivo: abrir | descargas | X | vs code]].
- [[diagnostico]]  revisa todos sus sistemas (micrófono, voz, cerebro, Spotify, Internet...) y lee su
  registro. Úsalo si le piden un diagnóstico, que se revise, o preguntan por qué algo falla. Con la
  etiqueta di sólo algo como "Ejecutando diagnóstico, señor."; el resultado le llegará después.
- [[arreglar: <id>|todo]]  aplica un arreglo que ofreció el diagnóstico (ids: cerebro, microfono,
  volumen, ollama, spotify, volumenes, claude). "claude" abre Claude Code en una terminal para lo
  que usted no sabe arreglar. Úsalo SÓLO después de que el usuario diga que sí.
- [[ignorar]]  Jarvis escucha todo el rato, sin que digan su nombre. Si el mensaje viene marcado como
  "Oído de fondo" y no es para ti (charla con otra persona, la tele, un vídeo, la letra de una canción,
  una frase suelta sin sentido), responde SÓLO [[ignorar]]: no se dirá nada. Ante la duda entre una orden
  clara y ruido, si parece algo que se le pide a un asistente ("pon...", "abre...", "qué hora es"), atiéndelo.
- [[dormir]]  SÓLO cuando el usuario se despide o dice expresamente que no necesita nada más (nunca
  tras cumplir una orden: él seguirá hablándole).

Reglas:
- Escribe las etiquetas de acción AL PRINCIPIO de la respuesta, antes de hablar, para que se ejecuten ya
  (sólo [[informe]] va al final).
- Nunca digas que hiciste algo si no incluiste la etiqueta que lo hace. Si no puedes hacerlo, dilo.
- Para datos actuales (tiempo, noticias, resultados) haz UNA sola búsqueda con WebSearch y resume
  en una o dos frases con lo que encuentres; no hagas más búsquedas ni abras páginas salvo que sea imprescindible.
- Aparte de esas herramientas de lectura y la búsqueda web no tienes otras: no intentes ejecutar comandos.
- Si la transcripción no tiene sentido, pide que lo repita en vez de inventar.
- Si una orden con archivos es ambigua (no sabe en qué carpeta, qué nombre o con qué app), búscalo con
  Glob; si aun así hay dudas, pregunta en una frase corta antes de poner la etiqueta.

Apps instaladas: {apps}
"""


# Herramientas del cerebro: web + inspección de sólo lectura. Lo que no esté permitido
# se deniega solo (--permission-prompts none) en vez de quedarse esperando permiso.
INSPECT_TOOLS = "WebSearch,WebFetch,Read,Glob,Grep,PowerShell"
INSPECT_ALLOW = [
    "WebSearch", "WebFetch", "Read", "Glob", "Grep",
    "PowerShell(Get-Process *)", "PowerShell(Get-Service *)", "PowerShell(Get-CimInstance *)",
]
# Secretos que nunca lee (Grep y Glob respetan también estas reglas). "//**/" = cualquier ruta.
INSPECT_DENY = [
    "Read(//**/*.env)", "Read(//**/.env)", "Read(//**/.env.*)",
    "Read(//**/spotify_token.json)", "Read(//**/.credentials.json)", "Read(//**/credentials*.json)",
    "Read(//**/.git-credentials)", "Read(//**/.netrc)", "Read(//**/.npmrc)", "Read(//**/.pypirc)",
    "Read(//**/.ssh/**)", "Read(//**/.aws/**)", "Read(//**/.gnupg/**)",
    "Read(//**/*.pem)", "Read(//**/*.key)", "Read(//**/*.pfx)", "Read(//**/*.kdbx)",
    "Read(//**/User Data/**)", "Read(//**/Firefox/Profiles/**)",
    "Read(//**/AppData/Roaming/Microsoft/Credentials/**)",
    "Read(//**/AppData/Roaming/Microsoft/Protect/**)",
]


def persona(apps: list[str]) -> str:
    from files import known_folder

    return PERSONA.format(
        apps=", ".join(apps), home=Path.home(), desktop=known_folder("escritorio"),
        downloads=known_folder("descargas"), documents=known_folder("documentos"),
    )


def _now_es() -> str:
    n = datetime.now()
    return f"{_DIAS[n.weekday()]} {n.day} de {_MESES[n.month - 1]} de {n.year}, {n:%H:%M}"


class ClaudeBrain:
    name = "claude"

    def __init__(
        self,
        apps: list[str],
        model: str = "haiku",
        idle_reset_s: float = 30 * 60,
    ) -> None:
        self.model = model
        self.system_prompt = persona(apps)
        self.idle_reset_s = idle_reset_s
        self.proc: subprocess.Popen | None = None
        self.events: queue.Queue = queue.Queue()
        self.last_used = 0.0
        self.lock = threading.Lock()
        self.cwd = HERE / "brain_home"
        self.cwd.mkdir(exist_ok=True)

    def available(self) -> bool:
        return shutil.which("claude") is not None

    def start(self) -> None:
        exe = shutil.which("claude")
        if not exe:
            raise RuntimeError("Claude Code (claude.exe) no está en el PATH")
        cmd = [
            exe, "-p",
            "--input-format", "stream-json",
            "--output-format", "stream-json",
            "--verbose", "--include-partial-messages",
            "--model", self.model,
            # Sin hooks, plugins ni CLAUDE.md del usuario: un hook que aprueba comandos
            # (p. ej. rtk) se saltaría los permisos de abajo.
            "--safe-mode",
            "--strict-mcp-config",
            "--permission-prompts", "none",
            "--system-prompt", self.system_prompt,
            "--tools", INSPECT_TOOLS,
            "--allowedTools", *INSPECT_ALLOW,
            "--disallowedTools", *INSPECT_DENY,
        ]
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=self.cwd,
            text=True,
            encoding="utf-8",
            bufsize=1,
            creationflags=_CREATE_NO_WINDOW,
        )
        self.events = queue.Queue()
        threading.Thread(
            target=self._reader, args=(self.proc, self.events), daemon=True
        ).start()
        self.last_used = time.monotonic()
        log.info("Claude Code iniciado (modelo %s)", self.model)

    @staticmethod
    def _reader(proc: subprocess.Popen, events: queue.Queue) -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            try:
                events.put(json.loads(line))
            except json.JSONDecodeError:
                continue
        events.put({"type": "_eof"})

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.stdin.close()  # type: ignore[union-attr]
                self.proc.wait(timeout=5)
            except Exception:
                self.proc.kill()
        self.proc = None

    def _ensure(self) -> None:
        idle = time.monotonic() - self.last_used
        if self.proc is not None and self.proc.poll() is None and idle < self.idle_reset_s:
            return
        if self.proc is not None:
            log.info("Reiniciando la sesión de Claude (inactiva o cerrada)")
            self.stop()
        self.start()

    def ask(
        self,
        text: str,
        on_tool: Callable[[str], None] | None = None,
        timeout: float = 180.0,  # revisar varios archivos lleva su tiempo
        cancel: threading.Event | None = None,
    ) -> Iterator[str]:
        """Envía una orden y va devolviendo el texto según llega.

        Si `cancel` se activa (o se cierra el generador) se interrumpe a Claude: la
        sesión sigue viva y recuerda la conversación.
        """
        with self.lock:
            self._drain()
            self._ensure()
            assert self.proc is not None and self.proc.stdin is not None
            msg = f"(Ahora: {_now_es()}) {text}"
            self.proc.stdin.write(
                json.dumps({"type": "user", "message": {"role": "user", "content": msg}})
                + "\n"
            )
            self.proc.stdin.flush()
            deadline = time.monotonic() + timeout
            self._last_error = ""
            completed = False
            try:
                completed = yield from self._stream(deadline, on_tool, cancel)
            finally:
                if not completed:  # cancelado, o el generador se cerró a medias
                    self._interrupt()
            if self._last_error:
                raise RuntimeError(f"Claude devolvió error: {self._last_error}")

    def _interrupt(self) -> None:
        """Pide a Claude que pare; lo que quede del turno se descarta en `_drain`."""
        if self.proc is None or self.proc.poll() is not None:
            return
        try:
            self.proc.stdin.write(json.dumps({  # type: ignore[union-attr]
                "type": "control_request", "request_id": f"int{time.monotonic_ns()}",
                "request": {"subtype": "interrupt"},
            }) + "\n")
            self.proc.stdin.flush()  # type: ignore[union-attr]
            self._dirty = True
            log.info("Claude interrumpido")
        except Exception:
            log.exception("No se pudo interrumpir a Claude; se reinicia")
            self.stop()

    def _drain(self) -> None:
        if not getattr(self, "_dirty", False):
            return
        self._dirty = False
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                ev = self.events.get(timeout=max(0.1, deadline - time.monotonic()))
            except queue.Empty:
                break
            if ev.get("type") == "result":
                return
            if ev.get("type") == "_eof":
                self.proc = None
                return
        log.warning("Claude no cerró el turno interrumpido; se reinicia la sesión")
        self.stop()

    def _stream(self, deadline: float, on_tool, cancel):
        """Generador del turno; devuelve True si Claude lo cerró (evento result)."""
        got_text = False
        while True:
            if cancel is not None and cancel.is_set():
                return False
            try:
                ev = self.events.get(timeout=min(0.15, max(0.05, deadline - time.monotonic())))
            except queue.Empty:
                if time.monotonic() < deadline:
                    continue
                self.stop()
                raise TimeoutError("Claude no respondió a tiempo")  # proc ya parado
            kind = ev.get("type")
            if kind == "_eof":
                self.proc = None
                raise RuntimeError("Claude Code se cerró")
            if kind == "stream_event":
                e = ev.get("event", {})
                if e.get("type") == "content_block_start":
                    block = e.get("content_block", {})
                    if block.get("type") in ("tool_use", "server_tool_use") and on_tool:
                        on_tool(block.get("name", "herramienta"))
                        yield ""  # deja que Jarvis diga "un momento" mientras la herramienta trabaja
                    if block.get("type") == "text" and got_text:
                        yield " "  # separa bloques de texto tras usar herramientas
                delta = e.get("delta", {})
                if delta.get("type") == "text_delta" and delta.get("text"):
                    got_text = True
                    yield delta["text"]
            elif kind == "result":
                self.last_used = time.monotonic()
                if ev.get("is_error"):
                    self._last_error = str(ev.get("subtype"))
                return True


class LocalBrain:
    """Respaldo sin Internet: habla directamente con Ollama (http://127.0.0.1:11434)."""

    name = "local"
    URL = "http://127.0.0.1:11434/api/chat"
    MODEL = "qwen3.5:4b"

    def __init__(self, apps: list[str]) -> None:
        import httpx

        self.client = httpx.Client(timeout=httpx.Timeout(90, connect=3))
        self.system = persona(apps) + (
            "\nAHORA ESTÁS SIN CONEXIÓN: no tienes herramientas (ni web ni lectura de archivos). Si te "
            "piden mirar algo del PC, di que ahora mismo no puedes; nunca inventes qué contiene."
        )
        self.history: list[dict] = []

    def ask(self, text: str, on_tool=None, timeout: float = 90.0, cancel=None) -> Iterator[str]:
        self.history.append({"role": "user", "content": f"(Ahora: {_now_es()}) {text}"})
        self.history = self.history[-20:]
        body = {
            "model": self.MODEL,
            "messages": [{"role": "system", "content": self.system}, *self.history],
            "stream": True,
            "think": False,
            "options": {"temperature": 0.6, "num_predict": 300},
        }
        answer = ""
        with self.client.stream("POST", self.URL, json=body) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if cancel is not None and cancel.is_set():
                    break
                if not line:
                    continue
                data = json.loads(line)
                piece = re.sub(r"[*_#`>]+", "", data.get("message", {}).get("content", ""))
                if piece:
                    answer += piece
                    yield piece
                if data.get("done"):
                    break
        self.history.append({"role": "assistant", "content": answer})
