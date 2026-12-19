"""Servidor local de la interfaz: sirve ui/dist y un WebSocket de eventos.

Sólo escucha en 127.0.0.1. Eventos que envía (JSON):
  state, level, user, assistant_delta, assistant_done, action, music, stats, hello
Órdenes que recibe:
  {"type": "wake"} | {"type": "text", "text": "..."} | {"type": "sleep"}
  {"type": "media", "cmd": "play|pausa|siguiente|anterior"} | {"type": "interrupt"} | {"type": "power", "on": bool} | {"type": "claps", "on": bool} | {"type": "wake_word", "on": bool} | {"type": "mute", "on": bool} | {"type": "config", "key": str, "value": ...}
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

from aiohttp import WSMsgType, web

log = logging.getLogger("clap_wake.hub")
HOST, PORT = "127.0.0.1", 8765


class Hub:
    def __init__(self, static_dir: Path, on_command: Callable[[dict], None]) -> None:
        self.static_dir = static_dir
        self.on_command = on_command
        self.clients: set[web.WebSocketResponse] = set()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.snapshot: dict[str, dict] = {}
        self.history: deque = deque(maxlen=40)
        self._ready = threading.Event()
        # Páginas de integraciones, p. ej. pages["spotify"]("callback", query) -> (status, html|url)
        self.pages: dict[str, Callable[[str, dict], tuple[int, str]]] = {}

    @property
    def url(self) -> str:
        return f"http://{HOST}:{PORT}/"

    def start(self) -> None:
        threading.Thread(target=self._run, name="hub", daemon=True).start()
        self._ready.wait(10)

    def _run(self) -> None:
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        app = web.Application()
        app.router.add_get("/ws", self._ws)
        app.router.add_get("/", self._index)
        app.router.add_get("/{service:spotify}/{action}", self._page)
        if (self.static_dir / "assets").exists():
            app.router.add_static("/assets", self.static_dir / "assets")
        app.router.add_get("/{name}", self._file)
        runner = web.AppRunner(app, access_log=None)
        self.loop.run_until_complete(runner.setup())
        self.loop.run_until_complete(web.TCPSite(runner, HOST, PORT).start())
        log.info("Interfaz en %s", self.url)
        self._ready.set()
        self.loop.run_forever()

    async def _index(self, _req: web.Request) -> web.StreamResponse:
        index = self.static_dir / "index.html"
        if not index.exists():
            return web.Response(text="Interfaz no compilada (npm run build en ui/)", status=503)
        return web.FileResponse(index, headers={"Cache-Control": "no-cache"})

    async def _page(self, req: web.Request) -> web.StreamResponse:
        handler = self.pages.get(req.match_info["service"])
        if handler is None:
            raise web.HTTPNotFound()
        status, body = await asyncio.to_thread(handler, req.match_info["action"], dict(req.query))
        if status in (301, 302):
            raise web.HTTPFound(body)
        return web.Response(text=_page_html(body, ok=status == 200), status=status,
                            content_type="text/html", charset="utf-8")

    async def _file(self, req: web.Request) -> web.StreamResponse:
        path = (self.static_dir / req.match_info["name"]).resolve()
        if self.static_dir.resolve() not in path.parents or not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path)

    async def _ws(self, req: web.Request) -> web.WebSocketResponse:
        # Sólo la propia interfaz: evita que otra web abierta en el navegador nos hable.
        origin = req.headers.get("Origin", "")
        if origin and origin.rstrip("/") not in (f"http://{HOST}:{PORT}", f"http://localhost:{PORT}",
                                                 "http://127.0.0.1:5173", "http://localhost:5173"):
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(heartbeat=20)
        await ws.prepare(req)
        self.clients.add(ws)
        await ws.send_str(json.dumps({"type": "hello", "history": list(self.history),
                                      **{"snapshot": self.snapshot}}))
        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    try:
                        cmd = json.loads(msg.data)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(cmd, dict) and cmd.get("type") in ("wake", "text", "sleep", "media", "interrupt", "power", "claps", "wake_word", "mute", "config"):
                        threading.Thread(target=self.on_command, args=(cmd,), daemon=True).start()
        finally:
            self.clients.discard(ws)
        return ws

    async def _broadcast(self, data: str) -> None:
        for ws in list(self.clients):
            try:
                await ws.send_str(data)
            except Exception:
                self.clients.discard(ws)

    def emit(self, event: dict) -> None:
        kind = event.get("type")
        if kind in ("state", "music", "stats", "settings"):
            self.snapshot[kind] = event
        if kind in ("user", "assistant_done", "action"):
            self.history.append({**event, "t": time.time()})
        if self.loop is not None and self.clients:
            asyncio.run_coroutine_threadsafe(self._broadcast(json.dumps(event)), self.loop)


def _page_html(message: str, ok: bool) -> str:
    import html

    color = "#59d6ff" if ok else "#ff6b5e"
    return f"""<!doctype html><html lang="es"><meta charset="utf-8"><title>JARVIS</title>
<meta name="color-scheme" content="dark">
<body style="margin:0;min-height:100vh;display:grid;place-items:center;background:#03070c;
color:#cfefff;font:18px/1.5 system-ui,sans-serif;text-align:center">
<main><p style="letter-spacing:.4em;color:{color};font-weight:700">J.A.R.V.I.S.</p>
<p>{html.escape(message)}</p><p style="color:#7fa6bb">Puede cerrar esta pestaña.</p></main>"""


def stats_loop(hub: Hub) -> None:
    """CPU, RAM y GPU cada 2 s para el panel del HUD."""
    import psutil

    try:
        import pynvml

        pynvml.nvmlInit()
        gpu = pynvml.nvmlDeviceGetHandleByIndex(0)
        gpu_name = pynvml.nvmlDeviceGetName(gpu)
    except Exception:
        gpu = None
        gpu_name = ""
    psutil.cpu_percent(None)
    while True:
        time.sleep(2)
        vm = psutil.virtual_memory()
        ev = {"type": "stats", "cpu": psutil.cpu_percent(None), "ram": vm.percent,
              "ram_used": round(vm.used / 2**30, 1), "ram_total": round(vm.total / 2**30, 1)}
        if gpu is not None:
            try:
                util = pynvml.nvmlDeviceGetUtilizationRates(gpu)
                mem = pynvml.nvmlDeviceGetMemoryInfo(gpu)
                ev.update(gpu=util.gpu, vram=round(100 * mem.used / mem.total),
                          gpu_temp=pynvml.nvmlDeviceGetTemperature(gpu, 0), gpu_name=gpu_name)
            except Exception:
                pass
        bat = psutil.sensors_battery()
        if bat is not None:
            ev.update(battery=round(bat.percent), plugged=bat.power_plugged)
        hub.emit(ev)
