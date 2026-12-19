"""Órdenes instantáneas: las más comunes se ejecutan al momento, sin consultar a Claude.

`match(texto, app_conocida)` devuelve (verbo, argumento) con las mismas etiquetas que usa el
cerebro ([[musica: pausa]], [[volumen: subir]], [[abrir: Chrome]]...) o None si la frase no es
una orden sencilla y debe pensarla Claude. Sólo se aceptan frases que son la orden entera:
"pausa" sí, "pausa la música y pon algo de rock" no (eso lo entiende mejor Claude).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable


def plain(text: str) -> str:
    t = unicodedata.normalize("NFD", text.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"[^\w\s%]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"^(?:(?:oye|porfa|por favor|venga|vale|ahora)\s+)+", "", t)
    t = re.sub(r"(?:\s+(?:por favor|porfa|gracias|ya))+$", "", t)
    return t


_MUSIC = "(?: (?:la|de) (?:musica|cancion|tema|spotify))?"
_RULES: list[tuple[re.Pattern[str], str, str]] = [
    # música
    (re.compile(rf"^(?:pausa|pausar|pon(?:le)? pausa|para{_MUSIC}|parala|deten{_MUSIC}|stop|quita{_MUSIC}|pausa{_MUSIC})$"), "musica", "pausa"),
    (re.compile(rf"^(?:play|dale(?: play)?|reanuda{_MUSIC}|reanudar|continua{_MUSIC}|quita la pausa|pon(?:le)? play|sigue con la musica|vuelve a poner la musica)$"), "musica", "play"),
    (re.compile(rf"^(?:siguiente(?: cancion| tema)?|la siguiente|pasa(?:la|{_MUSIC}| de cancion)?|salta(?:la|{_MUSIC})?|otra(?: cancion)?|cambia(?:la|{_MUSIC}| de cancion)|next|pon(?: la)? siguiente)$"), "musica", "siguiente"),
    (re.compile(rf"^(?:anterior|la anterior|(?:cancion|tema) anterior|pon(?: la)? anterior|la de antes|vuelve a la anterior|atras)$"), "musica", "anterior"),
    # volumen general
    (re.compile(r"^(?:silencio|silencia(?:lo| el pc| todo)?|mute|quita el sonido)$"), "volumen", "silencio"),
    (re.compile(r"^(?:quita el silencio|activa el sonido|pon(?: el)? sonido)$"), "volumen", "sonido"),
]
_LEVEL = re.compile(
    r"^(?P<dir>sube(?:le)?|subir|baja(?:le)?|bajar)(?: (?:el|al|la))? (?P<what>volumen|sonido|brillo)"
    r"(?: (?P<how>un poco|mas|bastante|mucho|(?:a|al|en) \d{1,3}(?: ?%| por ciento)?|\d{1,3}))?$"
)
_SET = re.compile(
    r"^(?:pon(?:me)? |deja |ajusta )?(?:el )?(?P<what>volumen|brillo) (?:a|al|en) (?P<n>\d{1,3})(?: ?%| por ciento)?$"
)
_OPEN = re.compile(r"^(?:abre(?:me)?|abrir|ejecuta|lanza|inicia|arranca) (?:el |la |los |las )?(?:programa |aplicacion |app )?(?P<app>.+)$")
_CLOSE = re.compile(r"^(?:cierra(?:me)?|cerrar) (?:el |la )?(?:programa |aplicacion |app )?(?P<app>.+)$")
# Frases que parecen "abre X" pero necesitan a Claude (archivos, webs, ventanas...)
_NOT_APP = re.compile(r"\b(?:archivo|carpeta|documento|pagina|web|pestana|ventana|todo|todas|con|en|y|de)\b")


# Spotify: "pasa la música al móvil", "devuélvela al PC"...
_DEVICES = (r"pc|ordenador|computadora|computador|compu|portatil|laptop|telefono|movil|celular|"
            r"tele|television|tv|televisor|altavoz|bocina|parlante")
_TRANSFER = re.compile(
    r"^(?:pasa|pon|vuelve|devuelve|lleva|manda|regresa|cambia|transfiere)(?:me|la|lo|mela|melo)? "
    r"(?:(?:la musica|spotify|la cancion|lo que suena|lo que esta sonando) )?"
    r"(?:a|al|a la|en el|en la|en mi|a mi|para el|para la) (?P<dev>" + _DEVICES + r")$"
)
# Ventanas: "pasa WhatsApp al monitor 2 y maximízalo", "maximiza Chrome", "minimiza todo"
_MONITOR = (r"(?:(?:el |la )?(?:monitor|pantalla) )?(?P<where>otro|otra|siguiente|principal|izquierd[oa]|derech[oa]|"
            r"secundari[oa]|externo|primer|primero|primera|segundo|segunda|tercer|tercero|uno|dos|tres|\d)"
            r"(?: (?:monitor|pantalla))?")
_MOVE = re.compile(
    r"^(?:pasa|mueve|lleva|manda|pon)(?:me|lo|la)? (?P<app>.+?) (?:al|a la|en el|en la) " + _MONITOR
    + r"(?P<max>(?: y)? maximiza(?:lo|la|da|do)?| en grande| maximizad[oa])?$"
)
_SHOW = re.compile(r"^(?P<act>maximiza|minimiza|restaura)(?:lo|la|me)?(?: (?P<app>.+))?$")
_WIN_ORDINAL = {"primer": "1", "primero": "1", "primera": "1", "uno": "1", "segundo": "2", "segunda": "2",
                "dos": "2", "tercer": "3", "tercero": "3", "tres": "3", "otra": "otro"}
_THIS = {"", "esto", "eso", "esta", "esa", "esta ventana", "la ventana", "esa ventana", "la ventana actual", "actual"}


def _window_app(name: str, app: Callable[[str], str | None]) -> str | None:
    name = re.sub(r"^(?:el|la|los|las) ", "", name.strip())
    return "actual" if name in _THIS else app(name)


def match(text: str, app: Callable[[str], str | None]) -> tuple[str, str] | None:
    """(verbo, argumento) si es una orden instantánea. `app(nombre)` da el nombre exacto de
    una app instalada (o None si no está clara)."""
    t = plain(text)
    if not t:
        return None
    for rx, verb, arg in _RULES:
        if rx.match(t):
            return verb, arg
    if m := _LEVEL.match(t):
        verb = "brillo" if m["what"] == "brillo" else "volumen"
        up = m["dir"].startswith("sub")
        how = m["how"] or ""
        if n := re.search(r"\d{1,3}", how):
            return verb, n.group() if " " in how and how.split()[0] in ("a", "al", "en") else f"{'subir' if up else 'bajar'} {n.group()}"
        step = " 20" if how in ("bastante", "mucho") else ""
        return verb, ("subir" if up else "bajar") + step
    if m := _SET.match(t):
        return ("brillo" if m["what"] == "brillo" else "volumen"), str(min(100, int(m["n"])))
    if m := _TRANSFER.match(t):
        return "spotify", f"transferir {m['dev']}"
    if m := _MOVE.match(t):
        target = _window_app(m["app"], app)
        if target:
            where = _WIN_ORDINAL.get(m["where"], m["where"])
            return "ventana", f"mover | {target} | {where}{' maximizada' if m['max'] else ''}"
        return None
    if m := _SHOW.match(t):
        what = (m["app"] or "").strip()
        verb = {"maximiza": "maximizar", "minimiza": "minimizar", "restaura": "restaurar"}[m["act"]]
        if verb == "minimizar" and what in ("todo", "todas", "todas las ventanas"):
            return "ventana", "minimizar | todo"
        target = _window_app(what, app)
        return ("ventana", f"{verb} | {target}") if target else None
    for rx, verb in ((_OPEN, "abrir"), (_CLOSE, "cerrar")):
        if (m := rx.match(t)) and not _NOT_APP.search(m["app"]):
            label = app(m["app"])
            if label:
                return verb, label
    return None
