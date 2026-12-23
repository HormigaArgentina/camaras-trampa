"""Reconoce si un archivo ya se procesó por su contenido, no por su nombre ni su ubicación.

Dos tarjetas distintas pueden tener archivos con el mismo nombre en la misma ruta (E:\\DCIM\\DSCF0001.JPG), y una misma
carpeta puede cambiar de lugar. Por eso cada archivo procesado guarda su huella (media.huella) y la fecha en que se
modificó (media.mtime). Los registros anteriores a este cambio no las tienen: se completan la primera vez que se vuelve
a encontrar el archivo, sin tocar nada más del registro.
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path

from . import db, storage
from .media import exif_datetime, file_datetime, first_frame, media_type, open_photo

REEMPLAZADO = "reemplazado:"   # prefijo de media.path cuando otro archivo ocupó esa ubicación
SIN_ARCHIVO = (REEMPLAZADO, "importado:")
DIA = 86400


def huella(path: str | Path) -> str:
    """La misma que calcula Dropbox (content_hash): así se compara sin descargar.
    https://www.dropbox.com/developers/reference/content-hash"""
    total = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(4 << 20):
            total.update(hashlib.sha256(block).digest())
    return total.hexdigest()


def _es_el_mismo(item: storage.Item, row: dict) -> bool:
    """¿El archivo que está hoy en la ubicación de `row` es el que se procesó? Sin abrirlo."""
    if row["size_bytes"] is not None and row["size_bytes"] != item.size:
        return False
    if item.huella and row["huella"]:
        return item.huella == row["huella"]
    if item.mtime is None:
        return True   # Dropbox, en un registro anterior a las huellas
    if row["mtime"] is not None:
        return abs(row["mtime"] - item.mtime) <= 2   # las tarjetas guardan la hora de a 2 segundos
    # Registro anterior: no se guardaba la fecha del archivo. Se la compara con la del disparo; si no coincide,
    # no se lo da por procesado y process_folder lo comprueba abriéndolo.
    return bool(row["fecha_hora"]) and abs(item.mtime - datetime.fromisoformat(row["fecha_hora"]).timestamp()) <= DIA


def _misma_fecha(row: dict, p: Path) -> bool:
    """¿El archivo es del mismo momento que el registro? Para registros sin huella."""
    if not row["fecha_hora"]:
        return False
    ref = datetime.fromisoformat(row["fecha_hora"])

    def cerca(t, seg):
        return t is not None and abs((t - ref).total_seconds()) <= seg

    if cerca(file_datetime(p), 120):
        return True
    foto = media_type(p) == "foto"
    if foto and cerca(exif_datetime(p), 5):
        return True
    from .watermark import read_stamp

    im = open_photo(p) if foto else first_frame(p)
    stamp = read_stamp(im) if im is not None else None
    return stamp is not None and stamp.ok and cerca(stamp.datetime, 5)


class Registro:
    """Los archivos ya procesados, para buscar en ellos."""

    def __init__(self):
        with db.session() as con:
            rows = [dict(r) for r in con.execute(
                "SELECT id, camera_id, path, filename, size_bytes, fecha_hora, huella, mtime, eliminado_en FROM media ORDER BY id")]
        self.por_ruta = {r["path"]: r for r in rows}
        self.por_huella: dict[str, dict] = {}
        self.sin_huella: dict[tuple, list[dict]] = {}
        for r in rows:
            if r["huella"]:
                self.por_huella.setdefault(r["huella"], r)
            elif not r["path"].startswith(SIN_ARCHIVO):
                self.sin_huella.setdefault((r["filename"], r["size_bytes"]), []).append(r)
        self.tamanos = {r["size_bytes"] for r in rows if r["huella"]}

    def procesado(self, item: storage.Item) -> bool:
        """Ya se procesó y sigue en el mismo lugar. No abre el archivo."""
        r = self.por_ruta.get(item.key)
        return r is not None and _es_el_mismo(item, r)

    def parecido(self, item: storage.Item) -> bool:
        """Puede ser uno ya procesado que cambió de lugar: hay que comprobarlo."""
        return item.size in self.tamanos or (item.name, item.size) in self.sin_huella

    def buscar(self, item: storage.Item) -> dict | None:
        """El registro que tiene el mismo contenido, esté donde esté. Puede abrir el archivo."""
        if item.size in self.tamanos:
            if item.huella is None:
                with storage.local_copy(item.key) as p:
                    item.huella = huella(p)
            if item.huella in self.por_huella:
                return self.por_huella[item.huella]
        viejos = self.sin_huella.get((item.name, item.size), [])
        if viejos:
            with storage.local_copy(item.key) as p:
                for r in sorted(viejos, key=lambda r: r["path"] != item.key):
                    if _misma_fecha(r, p):
                        self._completar(r, item, item.huella or huella(p))
                        return r
        return None

    def _completar(self, r: dict, item: storage.Item, h: str) -> None:
        item.huella = r["huella"] = h
        with db.session() as con:
            con.execute("UPDATE media SET huella=? WHERE id=?", (h, r["id"]))
        self.sin_huella[(r["filename"], r["size_bytes"])].remove(r)
        self.por_huella.setdefault(h, r)
        self.tamanos.add(r["size_bytes"])

    def ubicar(self, r: dict, item: storage.Item) -> None:
        """Anota dónde está ahora un archivo ya procesado, si ya no está donde estaba."""
        if r["eliminado_en"] or r["path"].startswith("importado:"):
            return
        if r["path"] != item.key:
            if self._sigue(r):
                return   # es una copia: el original sigue en su lugar
            self.liberar(item)
        with db.session() as con:
            con.execute("UPDATE media SET path=?, mtime=? WHERE id=?", (item.key, item.mtime, r["id"]))
        self.por_ruta.pop(r["path"], None)
        r.update(path=item.key, mtime=item.mtime)
        self.por_ruta[item.key] = r

    def _sigue(self, r: dict) -> bool:
        if r["path"].startswith(REEMPLAZADO):
            return False
        if r["path"].startswith(("dbx:", "dbxlink:")):
            return storage.exists(r["path"])
        p = Path(r["path"])
        return p.is_file() and _es_el_mismo(storage.local_item(p), r)

    def liberar(self, item: storage.Item) -> None:
        """Otro archivo ocupa la ubicación de uno ya procesado (otra tarjeta con los mismos nombres): el registro
        anterior se conserva, pero deja de apuntar a un archivo que no es el suyo."""
        r = self.por_ruta.pop(item.key, None)
        if r is None:
            return
        nuevo = f"{REEMPLAZADO}{r['id']}:{item.key}"
        with db.session() as con:
            con.execute("UPDATE media SET path=? WHERE id=?", (nuevo, r["id"]))
        r["path"] = nuevo
        self.por_ruta[nuevo] = r

    def agregar(self, media_id: int, camera_id: str, item: storage.Item) -> None:
        r = {"id": media_id, "camera_id": camera_id, "path": item.key, "filename": item.name, "size_bytes": item.size,
             "fecha_hora": None, "huella": item.huella, "mtime": item.mtime, "eliminado_en": None}
        self.por_ruta[item.key] = self.por_huella[item.huella] = r
        self.tamanos.add(item.size)
