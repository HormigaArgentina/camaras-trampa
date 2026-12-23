"""Guarda la carpeta de trabajo del sistema (base de datos, vistas previas, modelo
entrenado y lista de especies) dentro de Dropbox, para que la versión web no pierda
nada aunque el servidor se reinicie.

Se activa definiendo CT_DROPBOX_WORKSPACE (p. ej. "/Mi reserva/_sistema_camaras")
y las credenciales de Dropbox.
"""
from __future__ import annotations

import os
import sqlite3
import tempfile
import threading
import time
from pathlib import Path

from . import storage

_lock = threading.Lock()
_pulled = False
_last_push_sig = None


def remote_root() -> str | None:
    r = os.environ.get("CT_DROPBOX_WORKSPACE") or storage._secret("CT_DROPBOX_WORKSPACE")
    if r and storage.dropbox_configured():
        return "/" + r.strip("/")
    return None


def enabled() -> bool:
    return remote_root() is not None


def _download(remote: str, local: Path) -> bool:
    from dropbox.exceptions import ApiError

    try:
        local.parent.mkdir(parents=True, exist_ok=True)
        storage.dbx().files_download_to_file(str(local), remote)
        return True
    except ApiError:
        return False


def pull_once(workspace: Path) -> None:
    """Al arrancar: trae la base, el modelo y la lista de especies desde Dropbox."""
    global _pulled
    if _pulled or not enabled():
        _pulled = True
        return
    with _lock:
        if _pulled:
            return
        root = remote_root()
        for name in ("camaras_trampa.db", "modelo_local.pkl", "especies.csv"):
            if not (workspace / name).exists():
                _download(f"{root}/{name}", workspace / name)
        _pulled = True
        _start_autosync(workspace)


def push_db(workspace: Path, force: bool = False) -> bool:
    """Sube una copia consistente de la base (sólo si cambió)."""
    global _last_push_sig
    if not enabled():
        return False
    dbp = workspace / "camaras_trampa.db"
    if not dbp.exists():
        return False
    with _lock:
        src = sqlite3.connect(dbp, timeout=30)
        sig = src.execute("PRAGMA data_version").fetchone()[0], src.total_changes, \
            src.execute("SELECT (SELECT COUNT(*) FROM events WHERE revisado=1), (SELECT COUNT(*) FROM media), "
                        "(SELECT MAX(COALESCE(revisado_en,'')) FROM events)").fetchone()
        if not force and sig == _last_push_sig:
            src.close()
            return False
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td) / "db.sqlite"
            dst = sqlite3.connect(tmp)
            src.backup(dst)
            dst.close()
            src.close()
            storage.upload_file(tmp, f"{remote_root()}/camaras_trampa.db")
        _last_push_sig = sig
        for name in ("modelo_local.pkl", "especies.csv"):
            p = workspace / name
            if p.exists():
                storage.upload_file(p, f"{remote_root()}/{name}")
    return True


def push_file(local: Path, rel: str) -> None:
    if enabled():
        try:
            storage.upload_file(local, f"{remote_root()}/{rel}")
        except Exception:
            pass  # una vista previa que no subió no debe frenar el procesamiento


def fetch_file(rel: str, local: Path) -> bool:
    return enabled() and _download(f"{remote_root()}/{rel}", local)


def _start_autosync(workspace: Path) -> None:
    def loop():
        while True:
            time.sleep(60)
            try:
                push_db(workspace)
            except Exception:
                pass

    threading.Thread(target=loop, daemon=True, name="autosync-dropbox").start()
