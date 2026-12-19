"""Control de Spotify por su API oficial (Spotify Connect): cualquier dispositivo.

Pasar la música al teléfono, poner algo en la tele o el altavoz, cola, me gusta,
aleatorio, repetir y volumen del dispositivo. Requiere Spotify Premium y una app de
desarrollador (sólo su Client ID: flujo PKCE, sin secreto). El permiso se da una vez
en el navegador y vuelve a la interfaz de Jarvis (/spotify/callback).
"""

from __future__ import annotations

import logging
import os
import re
import secrets
import socket
import threading
import time
import unicodedata
from pathlib import Path

log = logging.getLogger("clap_wake.spotify_api")
HERE = Path(__file__).resolve().parent

CLIENT_ID = os.environ.get("SPOTIFY_CLIENT_ID", "").strip()
CLIENT_ID_FILE = HERE / "spotify_client_id.txt"
if not CLIENT_ID and CLIENT_ID_FILE.is_file():
    CLIENT_ID = CLIENT_ID_FILE.read_text(encoding="utf-8-sig").strip()
REDIRECT_URI = "http://127.0.0.1:8765/spotify/callback"
SCOPES = " ".join([
    "user-read-playback-state", "user-modify-playback-state", "user-read-currently-playing",
    "user-library-read", "user-library-modify", "playlist-read-private",
])
TOKEN_FILE = HERE / "spotify_token.json"
ASKED_FILE = HERE / "spotify_permiso_pedido.txt"

_URI = re.compile(r"^spotify:(track|album|playlist|artist):[A-Za-z0-9]{22}$")
_KIND = {  # palabra en la etiqueta -> tipo de búsqueda de la API
    "cancion": "track", "tema": "track", "track": "track",
    "artista": "artist", "grupo": "artist", "artist": "artist",
    "lista": "playlist", "playlist": "playlist",
    "album": "album", "disco": "album",
}
_DEVICE_WORDS = {
    "Smartphone": ("telefono", "movil", "celular", "smartphone", "iphone", "android"),
    "Computer": ("pc", "ordenador", "computadora", "computador", "compu", "portatil", "laptop", "este equipo"),
    "TV": ("tele", "television", "tv", "televisor"),
    "Speaker": ("altavoz", "bocina", "parlante", "speaker"),
    "Tablet": ("tablet", "tableta", "ipad"),
    "GameConsole": ("consola", "xbox", "playstation", "ps5", "ps4"),
}
_TYPE_ES = {"Smartphone": "teléfono", "Computer": "ordenador", "TV": "tele",
            "Speaker": "altavoz", "Tablet": "tablet", "GameConsole": "consola"}


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", text).strip().lower()


class SpotifyAPI:
    def __init__(self) -> None:
        import spotipy
        from spotipy.cache_handler import CacheFileHandler
        from spotipy.oauth2 import SpotifyPKCE

        self.auth = SpotifyPKCE(
            client_id=CLIENT_ID, redirect_uri=REDIRECT_URI, scope=SCOPES, open_browser=False,
            cache_handler=CacheFileHandler(cache_path=str(TOKEN_FILE)),
        )
        self.sp = spotipy.Spotify(auth_manager=self.auth, requests_timeout=8, retries=1)
        self._state = ""  # anti-CSRF del flujo de permiso
        self.lock = threading.Lock()
        self.playback: dict | None = None
        self.devices: list[dict] = []
        self.updated = 0.0

    # -- permiso ---------------------------------------------------------------
    def authorized(self) -> bool:
        try:
            token = self.auth.validate_token(self.auth.cache_handler.get_cached_token())
            return token is not None
        except Exception:
            return False

    def login_url(self) -> str:
        self._state = secrets.token_urlsafe(16)
        return self.auth.get_authorize_url(state=self._state)

    def callback(self, query: dict) -> tuple[bool, str]:
        if query.get("error"):
            return False, "Spotify no dio permiso (" + query["error"] + ")."
        if not self._state or query.get("state") != self._state:
            return False, "Enlace caducado. Vuelva a abrir /spotify/login."
        try:
            self.auth.get_access_token(code=query.get("code", ""), check_cache=False)
        except Exception as exc:
            log.exception("Fallo al canjear el código de Spotify")
            return False, f"Spotify rechazó el permiso: {exc}"
        self._state = ""
        self.refresh()
        log.info("Spotify autorizado")
        return True, "Jarvis ya puede controlar Spotify en todos sus dispositivos."

    def should_ask(self) -> bool:
        """Pide el permiso al arrancar como mucho una vez al día."""
        if self.authorized():
            return False
        try:
            if time.time() - float(ASKED_FILE.read_text()) < 86400:
                return False
        except Exception:
            pass
        ASKED_FILE.write_text(str(time.time()))
        return True

    # -- estado ----------------------------------------------------------------
    def refresh(self) -> None:
        if not self.authorized():
            return
        try:
            playback = self.sp.current_playback(additional_types="episode")
            devices = self.sp.devices().get("devices", [])
            with self.lock:
                self.playback, self.devices, self.updated = playback, devices, time.monotonic()
        except Exception:
            log.debug("No se pudo leer el estado de Spotify", exc_info=True)

    def poll_forever(self, every: float = 3.0) -> None:
        while True:
            self.refresh()
            time.sleep(every)

    def now_playing(self) -> dict | None:
        """{'title': 'Artista - Canción', 'playing': bool, 'device': str} o None."""
        with self.lock:
            pb = self.playback
        if not pb or not pb.get("item"):
            return None
        item = pb["item"]
        artists = ", ".join(a["name"] for a in item.get("artists", [])) or item.get("show", {}).get("name", "")
        dev = pb.get("device") or {}
        return {"title": f"{artists} - {item.get('name', '')}".strip(" -"),
                "playing": bool(pb.get("is_playing")), "device": dev.get("name", ""),
                "device_type": _TYPE_ES.get(dev.get("type", ""), dev.get("type", "").lower())}

    def context_line(self) -> str:
        """Resumen para el cerebro: qué suena, dónde y qué dispositivos hay."""
        if not self.authorized():
            return ""
        np_ = self.now_playing()  # del sondeo en segundo plano: no hace esperar
        with self.lock:
            devs = list(self.devices)
        parts = []
        if np_:
            verb = "sonando" if np_["playing"] else "en pausa"
            parts.append(f"Spotify {verb}: {np_['title']} en {np_['device']} ({np_['device_type']})")
        else:
            parts.append("Spotify: nada sonando")
        if devs:
            parts.append("dispositivos: " + ", ".join(
                f"{d['name']} ({_TYPE_ES.get(d['type'], d['type'].lower())})" for d in devs))
        else:
            parts.append("ningún dispositivo con Spotify abierto")
        return "; ".join(parts)

    # -- dispositivos ------------------------------------------------------------
    def find_device(self, name: str) -> dict | None:
        key = _norm(name)
        self.refresh()
        with self.lock:
            devs = list(self.devices)
        if not devs:
            return None
        for d in devs:  # nombre exacto primero
            if key and key == _norm(d["name"]):
                return d
        for d in devs:  # luego parte del nombre
            if key and key in _norm(d["name"]):
                return d
        for dtype, words in _DEVICE_WORDS.items():  # por tipo ("el teléfono")
            if any(w in key for w in words):
                same = [d for d in devs if d["type"] == dtype]
                if dtype == "Computer":
                    host = _norm(socket.gethostname())
                    same.sort(key=lambda d: _norm(d["name"]) != host)
                if same:
                    return same[0]
        return None

    def _device_or_default(self, name: str) -> tuple[str | None, str]:
        if name:
            d = self.find_device(name)
            if d is None:
                raise LookupError(self._missing(name))
            return d["id"], d["name"]
        with self.lock:
            active = next((d for d in self.devices if d.get("is_active")), None)
        if active:  # donde ya está sonando
            return active["id"], active["name"]
        pc = self._pc_device() or self._open_pc_app()  # si no, siempre este PC
        return (pc["id"], pc["name"]) if pc else (None, "")

    def _pc_device(self) -> dict | None:
        host = _norm(socket.gethostname())
        with self.lock:
            devs = list(self.devices)
        return next((d for d in devs if d["type"] == "Computer" and _norm(d["name"]) == host), None)

    def _open_pc_app(self) -> dict | None:
        """Abre Spotify en el PC y espera (hasta 12 s) a que aparezca como dispositivo."""
        log.info("Abriendo Spotify en el PC para reproducir")
        os.startfile("spotify:")
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            time.sleep(1)
            self.refresh()
            pc = self._pc_device()
            if pc:
                return pc
        return None

    @staticmethod
    def _missing(name: str) -> str:
        key = _norm(name)
        if any(w in key for w in _DEVICE_WORDS["Smartphone"]):
            return "no veo el teléfono: abra Spotify en él"
        return f"no veo «{name}» con Spotify abierto"

    # -- órdenes ---------------------------------------------------------------------
    def command(self, arg: str) -> tuple[bool, str, str]:
        """Ejecuta una orden de la etiqueta [[spotify: ...]] -> (ok, etiqueta, detalle)."""
        arg = arg.strip()
        target, _, where = arg.partition("@")
        target, where = target.strip(), where.strip()
        if _URI.match(target):
            return self.play_uri(target, where)
        verb, _, rest = target.partition(" ")
        verb, rest = _norm(verb), rest.strip()
        if verb in ("transferir", "pasar", "mover"):
            return self.transfer(rest or where)
        if verb in ("poner", "reproducir", "play") and _norm(rest) in (
            "megusta", "me gusta", "mis me gusta", "favoritos", "canciones que me gustan"
        ):
            return self.play_liked(where)
        if verb in ("poner", "reproducir", "play"):
            kind, _, query = rest.partition(" ")
            return self.play_search(_KIND.get(_norm(kind), "track"),
                                    query if _norm(kind) in _KIND else rest, where)
        if verb == "cola":
            kind, _, query = rest.partition(" ")
            return self.queue(query if _norm(kind) in _KIND else rest)
        if verb in ("megusta", "guardar"):
            return self.like()
        if verb == "aleatorio":
            on = _norm(rest) not in ("no", "off", "quitar", "desactivar")
            self.sp.shuffle(on)
            return True, "aleatorio " + ("sí" if on else "no"), ""
        if verb == "repetir":
            mode = {"cancion": "track", "tema": "track", "lista": "context", "album": "context",
                    "no": "off", "off": "off"}.get(_norm(rest), "track")
            self.sp.repeat(mode)
            return True, "repetir " + {"track": "canción", "context": "lista", "off": "no"}[mode], ""
        if verb == "volumen":
            m = re.search(r"\d{1,3}", rest)
            if not m:
                return False, "volumen", "falta el número"
            dev_id, dev_name = self._device_or_default(where)
            self.sp.volume(min(100, int(m.group(0))), device_id=dev_id)
            return True, f"volumen {m.group(0)} % en {dev_name}", ""
        return False, arg, "orden de Spotify no válida"

    def media(self, cmd: str) -> tuple[bool, str]:
        try:
            if cmd == "play":
                self.sp.start_playback()
            elif cmd == "pausa":
                self.sp.pause_playback()
            elif cmd == "siguiente":
                self.sp.next_track()
            elif cmd == "anterior":
                self.sp.previous_track()
            self.updated = 0
            return True, ""
        except Exception as exc:
            return False, _explain(exc)

    def transfer(self, name: str) -> tuple[bool, str, str]:
        d = self.find_device(name)
        if d is None:
            return False, f"pasar a {name}", self._missing(name)
        self.sp.transfer_playback(d["id"], force_play=True)
        self.updated = 0
        return True, f"música a {d['name']}", ""

    def _search(self, kind: str, query: str) -> tuple[str, str] | None:
        if kind == "playlist":  # primero sus propias listas
            mine = self.sp.current_user_playlists(limit=50).get("items", [])
            key = _norm(query)
            hit = next((p for p in mine if p and key and key in _norm(p["name"])), None)
            if hit:
                return hit["uri"], hit["name"]
        # limit=1 devuelve a veces resultados raros: pide 5 y elige el que mejor encaja.
        res = self.sp.search(q=query, type=kind, limit=5)
        items = [i for i in (res.get(kind + "s") or {}).get("items") or [] if i]
        if not items:
            return None
        words = set(_norm(query).split())

        def score(i: dict) -> int:
            text = _norm(i.get("name", "") + " " + " ".join(a["name"] for a in i.get("artists", [])))
            return sum(w in text for w in words)

        it = max(items, key=lambda i: (score(i), -items.index(i)))
        label = it["name"]
        if kind in ("track", "album") and it.get("artists"):
            label = f"{it['artists'][0]['name']} - {it['name']}"
        return it["uri"], label

    def play_search(self, kind: str, query: str, where: str) -> tuple[bool, str, str]:
        found = self._search(kind, query)
        if not found:
            return False, query, "no lo encuentro en Spotify"
        uri, label = found
        ok, _, detail = self.play_uri(uri, where)
        return ok, label, detail

    def play_uri(self, uri: str, where: str) -> tuple[bool, str, str]:
        dev_id, dev_name = self._device_or_default(where)
        if dev_id is None:  # la app del PC no llegó a conectarse: que la abra con la canción
            os.startfile(uri)
            return True, uri, "abriendo Spotify en el PC"
        if uri.startswith("spotify:track:"):
            self.sp.start_playback(device_id=dev_id, uris=[uri])
        else:
            self.sp.start_playback(device_id=dev_id, context_uri=uri)
        self.updated = 0
        return True, uri, f"en {dev_name}"

    def play_liked(self, where: str) -> tuple[bool, str, str]:
        """Sus «Me gusta» (no son una lista normal: se mandan sus canciones, mezcladas)."""
        import random

        first = self.sp.current_user_saved_tracks(limit=50)
        total = first.get("total", 0)
        if not total:
            return False, "me gusta", "no tiene canciones guardadas"
        items = list(first["items"])
        if total > 50:  # otra página al azar para que no sean siempre las mismas
            off = random.randrange(50, total, 50) if total > 100 else 50
            items += self.sp.current_user_saved_tracks(limit=50, offset=off)["items"]
        uris = [i["track"]["uri"] for i in items if i.get("track")]
        random.shuffle(uris)
        dev_id, dev_name = self._device_or_default(where)
        if dev_id is None:
            return False, "me gusta", "no hay ningún dispositivo con Spotify abierto"
        self.sp.start_playback(device_id=dev_id, uris=uris[:100])
        self.updated = 0
        return True, "sus me gusta", f"en {dev_name}"

    def queue(self, query: str) -> tuple[bool, str, str]:
        found = self._search("track", query)
        if not found:
            return False, query, "no lo encuentro en Spotify"
        self.sp.add_to_queue(found[0])
        return True, f"a la cola: {found[1]}", ""

    def like(self) -> tuple[bool, str, str]:
        with self.lock:
            pb = self.playback
        if not pb or not pb.get("item"):
            self.refresh()
            with self.lock:
                pb = self.playback
        item = (pb or {}).get("item")
        if not item:
            return False, "me gusta", "no suena nada"
        self.sp.current_user_saved_tracks_add([item["id"]])
        return True, f"me gusta: {item['name']}", ""


def _explain(exc: Exception) -> str:
    """Errores de la API en palabras para decirlas en voz alta."""
    from spotipy.exceptions import SpotifyException

    if isinstance(exc, SpotifyException):
        reason = (getattr(exc, "reason", "") or "").upper()
        if exc.http_status == 404 or "NO_ACTIVE_DEVICE" in reason:
            return "no hay ningún dispositivo con Spotify activo"
        if exc.http_status == 403 and "PREMIUM" in reason:
            return "Spotify exige Premium para esto"
        if exc.http_status == 403:
            return "Spotify no lo permite en este dispositivo"
        if exc.http_status == 401:
            return "hay que volver a dar permiso a Jarvis en Spotify"
    if isinstance(exc, LookupError):
        return str(exc)
    return type(exc).__name__
