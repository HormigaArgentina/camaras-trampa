"""Orígenes de archivos: carpeta local o Dropbox (ruta o enlace compartido).

Cada archivo se identifica con una "clave" que se guarda en la base:
  - local:     ruta absoluta  (C:\\... o /home/...)
  - Dropbox:   dbx:/ruta/en/dropbox/archivo.jpg
  - enlace:    dbxlink:<url>|/subcarpeta/archivo.jpg
"""
from __future__ import annotations

import os
import re
import tempfile
import urllib.parse
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .media import PHOTO_EXT, VIDEO_EXT, scan_folder

MEDIA_EXT = PHOTO_EXT | VIDEO_EXT


@dataclass
class Item:
    key: str
    name: str
    size: int
    mtime: float | None = None    # fecha de modificación (sólo archivos de la PC)
    huella: str | None = None     # ver core/archivos.py; Dropbox la informa sin descargar


# ------------------------------------------------------------------ credenciales
def _secret(name: str) -> str | None:
    v = os.environ.get(name)
    if v:
        return v
    try:
        import streamlit as st

        return st.secrets.get(name)  # type: ignore[attr-defined]
    except Exception:
        return None


def dropbox_configured() -> bool:
    return bool(_secret("DROPBOX_REFRESH_TOKEN") and _secret("DROPBOX_APP_KEY"))


@lru_cache(maxsize=1)
def dbx():
    import dropbox

    if not dropbox_configured():
        raise RuntimeError("Falta configurar la conexión con Dropbox (ver página ☁️ Dropbox).")
    return dropbox.Dropbox(
        oauth2_refresh_token=_secret("DROPBOX_REFRESH_TOKEN"),
        app_key=_secret("DROPBOX_APP_KEY"),
        app_secret=_secret("DROPBOX_APP_SECRET"),
        timeout=300,
    )


def oauth_start(app_key: str, app_secret: str):
    from dropbox import DropboxOAuth2FlowNoRedirect

    flow = DropboxOAuth2FlowNoRedirect(app_key, app_secret, token_access_type="offline")
    return flow, flow.start()


# ------------------------------------------------------------------ interpretar lo que pega el usuario
def parse_location(text: str) -> tuple[str, str]:
    """Devuelve (tipo, valor): ('local', ruta) | ('dbx', /ruta) | ('dbxlink', url)."""
    t = text.strip().strip('"').strip()
    if t.startswith("dbx:"):
        return "dbx", t[4:] or "/"
    if "dropbox.com" in t:
        u = urllib.parse.urlparse(t if "://" in t else "https://" + t)
        m = re.match(r"^/home(/.*)?$", u.path)
        if m:  # enlace de la web de Dropbox a una carpeta propia: https://www.dropbox.com/home/Carpeta
            return "dbx", urllib.parse.unquote(m.group(1) or "/")
        return "dbxlink", t
    if t.startswith("/") and not Path(t).exists() and dropbox_configured():
        return "dbx", t
    return "local", t


# ------------------------------------------------------------------ listar
def _dbx_list(path: str, recursive: bool) -> list:
    from dropbox.files import FileMetadata, FolderMetadata

    p = "" if path in ("", "/") else path.rstrip("/")
    res = dbx().files_list_folder(p, recursive=recursive, limit=2000)
    entries = list(res.entries)
    while res.has_more:
        res = dbx().files_list_folder_continue(res.cursor)
        entries += res.entries
    return [e for e in entries if isinstance(e, (FileMetadata, FolderMetadata))]


def _link_list(url: str, sub: str = "") -> list:
    from dropbox.files import SharedLink

    res = dbx().files_list_folder(sub, shared_link=SharedLink(url=url), limit=2000)
    entries = list(res.entries)
    while res.has_more:
        res = dbx().files_list_folder_continue(res.cursor)
        entries += res.entries
    return entries


def local_item(p: Path) -> Item:
    st = p.stat()
    return Item(str(p.resolve()), p.name, st.st_size, st.st_mtime)


def list_media(kind: str, value: str) -> list[Item]:
    from dropbox.files import FileMetadata, FolderMetadata

    if kind == "local":
        return [local_item(p) for p in scan_folder(value)]
    if kind == "dbx":
        out = [Item("dbx:" + e.path_display, e.name, e.size, huella=e.content_hash) for e in _dbx_list(value, True)
               if isinstance(e, FileMetadata) and Path(e.name).suffix.lower() in MEDIA_EXT]
        return sorted(out, key=lambda i: i.key.lower())
    # enlace compartido: recorrer subcarpetas a mano
    out, stack = [], [""]
    while stack:
        sub = stack.pop()
        for e in _link_list(value, sub):
            rel = f"{sub}/{e.name}"
            if isinstance(e, FolderMetadata):
                stack.append(rel)
            elif isinstance(e, FileMetadata) and Path(e.name).suffix.lower() in MEDIA_EXT:
                out.append(Item(f"dbxlink:{value}|{rel}", e.name, e.size, huella=e.content_hash))
    return sorted(out, key=lambda i: i.key.lower())


def list_subfolders(kind: str, value: str) -> list[tuple[str, str]]:
    """[(nombre, ubicación)] de las subcarpetas inmediatas (una por cámara)."""
    from dropbox.files import FolderMetadata

    if kind == "local":
        return [(d.name, str(d)) for d in sorted(Path(value).iterdir()) if d.is_dir()]
    if kind == "dbx":
        return sorted((e.name, e.path_display) for e in _dbx_list(value, False) if isinstance(e, FolderMetadata))
    return sorted((e.name, f"{value}|/{e.name}") for e in _link_list(value) if isinstance(e, FolderMetadata))


def list_media_at(kind: str, value: str) -> list[Item]:
    """Como list_media pero acepta 'url|/sub' para subcarpetas de enlaces."""
    if kind == "dbxlink" and "|" in value:
        url, sub = value.split("|", 1)
        return [i for i in list_media("dbxlink", url) if i.key.split("|", 1)[1].startswith(sub + "/")]
    return list_media(kind, value)


# ------------------------------------------------------------------ descargar
@contextmanager
def local_copy(key: str):
    """Entrega una ruta local del archivo (descargándolo a un temporal si está en Dropbox)."""
    if not key.startswith(("dbx:", "dbxlink:")):
        yield Path(key)
        return
    name = key.rsplit("/", 1)[-1]
    with tempfile.TemporaryDirectory() as td:
        dst = Path(td) / name
        if key.startswith("dbx:"):
            dbx().files_download_to_file(str(dst), key[4:])
        else:
            url, rel = key[8:].split("|", 1)
            _, resp = dbx().sharing_get_shared_link_file(url, path=rel)
            with open(dst, "wb") as f:
                for chunk in resp.iter_content(1 << 20):
                    f.write(chunk)
        yield dst


def exists(key: str) -> bool:
    if key.startswith("dbx:"):
        try:
            dbx().files_get_metadata(key[4:])
            return True
        except Exception:
            return False
    if key.startswith("dbxlink:"):
        return True
    return Path(key).exists()


# ------------------------------------------------------------------ subir / copiar
CHUNK = 64 << 20


def upload_file(local: Path, dest: str, overwrite: bool = True) -> None:
    from dropbox.files import CommitInfo, UploadSessionCursor, WriteMode

    mode = WriteMode.overwrite if overwrite else WriteMode.add
    size = local.stat().st_size
    with open(local, "rb") as f:
        if size <= CHUNK:
            dbx().files_upload(f.read(), dest, mode=mode, mute=True)
            return
        start = dbx().files_upload_session_start(f.read(CHUNK))
        cur = UploadSessionCursor(session_id=start.session_id, offset=f.tell())
        commit = CommitInfo(path=dest, mode=mode, mute=True)
        while f.tell() < size:
            if size - f.tell() <= CHUNK:
                dbx().files_upload_session_finish(f.read(CHUNK), cur, commit)
            else:
                dbx().files_upload_session_append_v2(f.read(CHUNK), cur)
                cur.offset = f.tell()


def copy_to_dropbox(key: str, dest: str) -> bool:
    """Copia un archivo a una ruta de Dropbox. Si ya está en el mismo Dropbox, la copia es
    instantánea (no se descarga). Devuelve False si el destino ya existía."""
    from dropbox.exceptions import ApiError

    try:
        dbx().files_get_metadata(dest)
        return False
    except ApiError:
        pass
    if key.startswith("dbx:"):
        dbx().files_copy_v2(key[4:], dest, autorename=False)
    else:
        with local_copy(key) as p:
            upload_file(p, dest, overwrite=False)
    return True
