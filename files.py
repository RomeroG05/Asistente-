"""Crear y abrir archivos por voz.

El cerebro escribe:
  [[archivo: crear | <carpeta> | <nombre.ext> | <contenido>]]
  [[archivo: abrir | <carpeta> | <nombre> | <app>]]

Límites de seguridad: nunca sobrescribe (añade "(2)"), sólo crea archivos de texto,
código y .docx (nada ejecutable), no escribe en Windows, Archivos de programa, AppData
ni en la carpeta de Jarvis, y al abrir con "la app de siempre" un script o ejecutable
lo abre en VS Code para verlo en vez de ejecutarlo.
"""

from __future__ import annotations

import ctypes
import difflib
import logging
import os
import re
import subprocess
import unicodedata
import uuid
import winreg
from pathlib import Path

log = logging.getLogger("clap_wake.files")

HERE = Path(__file__).resolve().parent
_CREATE_NO_WINDOW = 0x08000000

# FOLDERID de Windows: siguen a la carpeta aunque esté movida (p. ej. a OneDrive).
_KNOWN = {
    "escritorio": ("B4BFCC3A-DB2C-424C-B029-7FE99A87C641", "Desktop"),
    "descargas": ("374DE290-123F-4565-9164-39C4925E467B", "Downloads"),
    "documentos": ("FDD39AD0-238F-46AF-ADB4-6C85480369C7", "Documents"),
    "imagenes": ("33E28130-4E1E-4676-835A-98395C3BC3BB", "Pictures"),
    "musica": ("4BD8D571-6D19-48D3-BE97-422220080E43", "Music"),
    "videos": ("18989B1D-99B5-455B-841C-AB7C74E4DDFC", "Videos"),
}
_ALIASES = {
    "desktop": "escritorio", "downloads": "descargas", "documents": "documentos",
    "mis documentos": "documentos", "fotos": "imagenes", "pictures": "imagenes",
    "music": "musica", "video": "videos", "usuario": "~", "home": "~", "carpeta personal": "~",
}
_SEARCH_DEFAULT = ("escritorio", "descargas", "documentos")

# Lo que se puede crear: texto, código y documentos. Nada que Windows ejecute.
_TEXT_EXT = {
    ".txt", ".md", ".csv", ".tsv", ".json", ".xml", ".yaml", ".yml", ".ini", ".toml", ".log",
    ".html", ".htm", ".css", ".scss", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".vue", ".svelte",
    ".py", ".ipynb", ".java", ".kt", ".c", ".h", ".cpp", ".hpp", ".cs", ".go", ".rs", ".php",
    ".rb", ".swift", ".dart", ".sql", ".sh", ".lua", ".r", ".tex", ".srt",
}
_DOC_EXT = {".docx"}
# Abrirlos "con la app de siempre" los ejecutaría: se abren en VS Code para verlos.
_RUNNABLE = {
    ".exe", ".bat", ".cmd", ".com", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf",
    ".wsh", ".msi", ".msix", ".scr", ".lnk", ".url", ".py", ".pyw", ".hta", ".jar", ".reg",
    ".cpl", ".appx", ".appref-ms",
}
_SKIP_DIRS = {"node_modules", ".git", ".venv", "venv", "__pycache__", ".cache", ".next", "dist", "build"}
MAX_BYTES = 512 * 1024


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", text).strip().lower()


class _GUID(ctypes.Structure):
    _fields_ = [("d1", ctypes.c_uint32), ("d2", ctypes.c_uint16), ("d3", ctypes.c_uint16),
                ("d4", ctypes.c_ubyte * 8)]


def known_folder(key: str) -> Path:
    guid, fallback = _KNOWN[key]
    g = _GUID.from_buffer_copy(uuid.UUID(guid).bytes_le)
    out = ctypes.c_wchar_p()
    try:
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(out)) == 0:
            return Path(out.value)
    finally:
        if out:
            ctypes.windll.ole32.CoTaskMemFree(out)
    return Path.home() / fallback


def _blocked_roots() -> list[Path]:
    env = os.environ
    roots = [env.get("SystemRoot", r"C:\Windows"), env.get("ProgramFiles", r"C:\Program Files"),
             env.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
             env.get("ProgramData", r"C:\ProgramData"), str(Path.home() / "AppData"), str(HERE)]
    return [Path(r).resolve() for r in roots if r]


def _is_blocked(path: Path) -> bool:
    p = path.resolve()
    return any(p == r or p.is_relative_to(r) for r in _blocked_roots())


def _child(folder: Path, name: str, dirs_only: bool = True) -> Path | None:
    """Busca `name` dentro de `folder` sin importar mayúsculas, tildes ni pequeños errores."""
    try:
        kids = [k for k in folder.iterdir() if not dirs_only or k.is_dir()]
    except OSError:
        return None
    by_norm = {_norm(k.name): k for k in kids}
    key = _norm(name)
    if key in by_norm:
        return by_norm[key]
    close = difflib.get_close_matches(key, list(by_norm), n=1, cutoff=0.8)
    return by_norm[close[0]] if close else None


def resolve_folder(text: str, create: bool = False) -> Path:
    """"escritorio", "descargas/proyectos", "C:\\trabajo", "proyectos"... -> carpeta real."""
    t = text.strip().strip("\"'").strip()
    if re.match(r"^[a-zA-Z]:[\\/]?", t) or t.startswith("\\\\"):
        base, rest = Path(t), []
    else:
        parts = [p.strip() for p in re.split(r"[\\/]+", t) if p.strip()]
        head = re.sub(r"^(?:la |el |mi |mis )?(?:carpeta (?:de |del )?)?(?:la |el |mis? )?", "",
                      _norm(parts[0])) if parts else "escritorio"
        head = _ALIASES.get(head, head)
        if head == "~":
            base, rest = Path.home(), parts[1:]
        elif head in _KNOWN:
            base, rest = known_folder(head), parts[1:]
        else:  # "proyectos": se busca en la carpeta personal y en las habituales
            for root in (Path.home(), *(known_folder(k) for k in _SEARCH_DEFAULT)):
                hit = _child(root, parts[0])
                if hit is not None:
                    base, rest = hit, parts[1:]
                    break
            else:
                if not create:
                    raise LookupError(f"no encuentro la carpeta {parts[0]}")
                base, rest = known_folder("escritorio"), parts
    for part in rest:
        hit = _child(base, part)
        if hit is None:
            if not create:
                raise LookupError(f"no encuentro la carpeta {part}")
            hit = base / part
        base = hit
    if _is_blocked(base):
        raise PermissionError("esa carpeta está protegida")
    if create:
        base.mkdir(parents=True, exist_ok=True)
    elif not base.is_dir():
        raise LookupError(f"no encuentro la carpeta {t}")
    return base


def _clean_name(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name.strip().strip("\"'")).strip(" .")
    name = re.sub(r"\s+punto\s+([a-z0-9]{1,5})$", r".\1", name, flags=re.I)  # "nota punto txt"
    if not name:
        raise ValueError("falta el nombre del archivo")
    if not Path(name).suffix:
        name += ".txt"
    return name


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(2, 1000):
        cand = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not cand.exists():
            return cand
    raise FileExistsError("demasiados archivos con ese nombre")


def _strip_fences(content: str) -> str:
    m = re.match(r"^\s*```[\w+-]*\n(.*?)\n?```\s*$", content, re.S)
    return m.group(1) if m else content


# -- apps ----------------------------------------------------------------------
def _app_path(exe: str) -> str | None:
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as k:
                val = winreg.QueryValue(k, None)
                if val and Path(val.strip('"')).exists():
                    return val.strip('"')
        except OSError:
            continue
    return None


def _vscode() -> str | None:
    cands = [_app_path("Code.exe"),
             os.path.expandvars(r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe"),
             os.path.expandvars(r"%ProgramFiles%\Microsoft VS Code\Code.exe")]
    return next((c for c in cands if c and Path(c).exists()), None)


def _onlyoffice() -> str | None:
    cands = [_app_path("DesktopEditors.exe"),
             os.path.expandvars(r"%ProgramFiles%\ONLYOFFICE\DesktopEditors\DesktopEditors.exe"),
             os.path.expandvars(r"%ProgramFiles(x86)%\ONLYOFFICE\DesktopEditors\DesktopEditors.exe")]
    return next((c for c in cands if c and Path(c).exists()), None)


_APP_WORDS = [  # (palabras que lo nombran, app)
    (("visual studio code", "visual studio", "vs code", "vscode", "code", "editor de codigo"), "vscode"),
    (("onlyoffice", "only office", "office", "word", "excel", "powerpoint", "hoja de calculo"),
     "onlyoffice"),
    (("bloc de notas", "bloc", "notepad", "notas"), "notepad"),
    (("explorador", "explorer", "explorador de archivos"), "explorer"),
]


def _which_app(text: str) -> str | None:
    t = re.sub(r"^(?:con|en|usando)\s+(?:el |la )?", "", _norm(text))
    if not t or t in ("predeterminada", "la de siempre", "normal", "defecto"):
        return None
    for words, app in _APP_WORDS:
        if t in words or any(w in t for w in words if len(w) > 4):
            return app
    return "?"


def _launch(target: Path, app: str | None) -> str:
    """Abre `target` y devuelve con qué."""
    if app is None:
        if target.is_dir():
            os.startfile(target)
            return "explorador"
        if target.suffix.lower() in _RUNNABLE:  # no se ejecuta: se abre para verlo
            app = "vscode" if _vscode() else "notepad"
        else:
            os.startfile(target)
            return "app predeterminada"
    if app == "vscode":
        exe = _vscode()
        if exe is None:
            raise FileNotFoundError("VS Code no está instalado")
        subprocess.Popen([exe, str(target)], creationflags=_CREATE_NO_WINDOW)
        return "VS Code"
    if app == "onlyoffice":
        exe = _onlyoffice()
        if exe is None:
            raise FileNotFoundError("ONLYOFFICE no está instalado")
        if target.is_dir():
            raise IsADirectoryError("ONLYOFFICE abre archivos, no carpetas")
        subprocess.Popen([exe, str(target)])
        return "ONLYOFFICE"
    if app == "notepad":
        if target.is_dir():
            raise IsADirectoryError("el Bloc de notas abre archivos, no carpetas")
        subprocess.Popen(["notepad.exe", str(target)])
        return "Bloc de notas"
    if app == "explorer":
        subprocess.Popen(["explorer.exe", f"/select,{target}"] if target.is_file() else ["explorer.exe", str(target)])
        return "explorador"
    raise ValueError("no conozco esa aplicación")


# -- búsqueda ------------------------------------------------------------------
def _walk(root: Path, max_depth: int = 3, limit: int = 20000):
    stack, seen = [(root, 0)], 0
    while stack and seen < limit:
        folder, depth = stack.pop(0)
        try:
            kids = list(os.scandir(folder))
        except OSError:
            continue
        for k in kids:
            seen += 1
            yield Path(k.path), depth
            if k.is_dir(follow_symlinks=False) and depth < max_depth and k.name not in _SKIP_DIRS \
                    and not k.name.startswith("."):
                stack.append((Path(k.path), depth + 1))


def find(folders: list[Path], name: str) -> Path:
    key = _norm(name.strip().strip("\"'"))
    key = re.sub(r"\s+punto\s+([a-z0-9]{1,5})$", r".\1", key)
    scored: list[tuple[int, int, float, Path]] = []  # (calidad, profundidad, -mtime, ruta)
    for root in folders:
        for path, depth in _walk(root):
            n = _norm(path.name)
            stem = _norm(path.stem) if path.is_file() else n
            if n == key:
                q = 0
            elif stem == key:
                q = 1
            elif n.startswith(key) or stem.startswith(key):
                q = 2
            elif key in n:
                q = 3
            elif difflib.SequenceMatcher(None, key, stem).ratio() >= 0.75:
                q = 4
            else:
                continue
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            scored.append((q, depth, -mtime, path))
    if not scored:
        raise LookupError(f"no encuentro {name}")
    return min(scored)[3]


# -- acción --------------------------------------------------------------------
class Files:
    def __init__(self) -> None:
        self.last_created: dict[str, Path] = {}  # nombre pedido -> archivo creado de verdad

    def run(self, arg: str) -> tuple[bool, str, str]:
        """Devuelve (ok, etiqueta corta, detalle)."""
        op, _, rest = arg.partition("|")
        op = _norm(op)
        if op in ("crear", "nuevo", "escribir", "guardar"):
            return self.create(rest)
        if op in ("abrir", "ver", "mostrar", "editar"):
            return self.open(rest)
        return False, "usar archivos", "orden no válida (crear o abrir)"

    def create(self, rest: str) -> tuple[bool, str, str]:
        parts = rest.split("|", 2)
        if len(parts) == 3:
            folder_text, name, content = parts
        elif len(parts) == 2:  # sin carpeta: el escritorio
            folder_text, (name, content) = "", parts
        else:
            return False, "crear el archivo", "falta el nombre o el contenido"
        try:
            name = _clean_name(name)
        except ValueError as exc:
            return False, "crear el archivo", str(exc)
        label = f"crear {name}"
        ext = Path(name).suffix.lower()
        if ext not in _TEXT_EXT | _DOC_EXT:
            return False, label, f"no creo archivos {ext}"
        content = _strip_fences(content.removeprefix(" ").rstrip()) + "\n"
        if len(content.encode("utf-8")) > MAX_BYTES:
            return False, label, "el contenido es demasiado largo"
        try:
            folder = resolve_folder(folder_text or "escritorio", create=True)
            path = _unique(folder / name)
            if ext == ".docx":
                import docx  # python-docx

                doc = docx.Document()
                for line in content.rstrip("\n").split("\n"):
                    doc.add_paragraph(line)
                doc.save(path)
            else:
                path.write_text(content, encoding="utf-8")
        except ImportError:
            return False, label, "falta instalar python-docx"
        except (LookupError, PermissionError, OSError) as exc:
            return False, label, str(exc)
        self.last_created[_norm(name)] = path
        self.last_created[_norm(Path(name).stem)] = path
        log.info("Archivo creado: %s (%d bytes)", path, path.stat().st_size)
        return True, f"creado {path.name}", str(path)

    def open(self, rest: str) -> tuple[bool, str, str]:
        parts = [p.strip() for p in rest.split("|")] + ["", "", ""]
        folder_text, name, app_text = parts[0], parts[1], parts[2]
        label = f"abrir {name or folder_text or 'el archivo'}"
        app = _which_app(app_text)
        if app == "?":
            return False, label, f"no conozco la aplicación {app_text}"
        try:
            target = self.last_created.get(_norm(name)) if name else None
            if target is None or not target.exists():
                if name:
                    folders = ([resolve_folder(folder_text)] if folder_text
                               else [known_folder(k) for k in _SEARCH_DEFAULT])
                    target = find(folders, name)
                else:
                    target = resolve_folder(folder_text or "escritorio")
            used = _launch(target, app)
        except (LookupError, PermissionError, OSError, ValueError) as exc:
            return False, label, str(exc)
        log.info("Abriendo %s con %s", target, used)
        return True, f"{target.name} en {used}", str(target)
