"""Compartir lo procesado entre computadoras, sin fotos ni videos.

Un archivo .camtrap es un zip con un solo datos.json: cámaras, eventos (con sus revisiones) y la
ficha de cada archivo (nombre, hora, temperatura, detecciones). No lleva imágenes, recortes ni rutas.

Cómo se evita duplicar al importar:
  1. por identificador único (uid) de cámara, evento y archivo;
  2. dentro de una misma cámara, por nombre + tamaño + hora del archivo, para el caso en que dos
     personas procesaron la misma tarjeta cada una por su lado.
"""
from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import zipfile
from collections import Counter
from contextlib import closing
from datetime import datetime
from pathlib import Path

import pandas as pd

from . import db

FORMATO = "camtrap-esmeralda"
VERSION = 1
MAX_BYTES = 1_000_000_000  # tope al descomprimir un archivo recibido
NUEVA = "nueva"            # decisión: la cámara del archivo no es ninguna de las que ya tengo
IMPORTADO = "importado:"   # prefijo de media.path cuando el archivo original no está en esta PC

CAM_COLS = {"sitio": str, "lat": float, "lon": float, "area_focal_m2": float, "fecha_inicio": "fecha",
            "fecha_fin": "fecha", "notas": "texto"}
AI_COLS = {"md_estado": str, "md_conf": float, "pred_especie": str, "pred_conf": float, "pred_fuente": str,
           "pred_top": "top"}
REVIEW_COLS = {"especie": str, "n_individuos": int, "revisado": int, "revisor": str, "revisado_en": "fecha",
               "notas": "texto", "area_focal": int, "permanencia_s": float, "censurado": int}
EVENT_COLS = {"inicio": "fecha", "fin": "fecha", "n_fotos": int, "n_videos": int, "temp_c": float,
              "presencia_s": float, "origen": str, **AI_COLS, **REVIEW_COLS}
MEDIA_COLS = {"filename": str, "tipo": str, "size_bytes": int, "fecha_hora": "fecha", "fuente_fecha": str,
              "temp_c": float, "num_registro": int, "md_conf_animal": float, "md_conf_persona": float,
              "md_conf_vehiculo": float, "n_detecciones": int, "video_duracion_s": float, "video_presencia_s": float,
              "video_primera_s": float, "video_ultima_s": float, "video_paso_s": float, "video_analisis": str,
              "procesado_en": "fecha"}
SPECIES_COLS = ["cientifico", "comun", "grupo", "guardar_imagen", "prompt"]


# ---------------------------------------------------------------- exportar
def export_data(autor: str, cameras: list[str] | None = None, coordenadas: bool = True) -> dict:
    """Arma el contenido a compartir. `cameras` = IDs visibles; None = todas."""
    from .species import species_csv_path

    autor = (autor or "").strip()
    with db.session() as con:
        con.execute("BEGIN")  # foto consistente aunque se esté procesando
        cams = [dict(r) for r in con.execute("SELECT * FROM cameras ORDER BY id")
                if cameras is None or r["id"] in cameras]
        uid_of = {c["id"]: c["uid"] for c in cams}
        alias: dict[str, list[str]] = {}
        for r in con.execute("SELECT uid, camera_uid FROM camera_alias ORDER BY uid"):
            alias.setdefault(r["camera_uid"], []).append(r["uid"])
        out_c = [{"uid": c["uid"], "id": c["id"], "alias": alias.get(c["uid"], []), "origen": c["origen"] or autor,
                  **{k: c[k] for k in CAM_COLS if coordenadas or k not in ("lat", "lon")}} for c in cams]
        out_e, ev_uid = [], {}
        for e in con.execute("SELECT * FROM events ORDER BY camera_id, inicio"):
            if e["camera_id"] in uid_of:
                ev_uid[e["id"]] = e["uid"]
                out_e.append({"uid": e["uid"], "camara": uid_of[e["camera_id"]], **{k: e[k] for k in EVENT_COLS},
                              "origen": e["origen"] or autor})
        out_m = [{"uid": m["uid"], "evento": ev_uid[m["event_id"]], **{k: m[k] for k in MEDIA_COLS}}
                 for m in con.execute("SELECT * FROM media ORDER BY id") if m["event_id"] in ev_uid]
    usadas = {e["especie"] for e in out_e} | {e["pred_especie"] for e in out_e}
    sp = pd.read_csv(species_csv_path(), dtype=str).fillna("")
    especies = sp[sp["cientifico"].isin(usadas)].reindex(columns=SPECIES_COLS, fill_value="").to_dict("records")
    return {"formato": FORMATO, "version": VERSION, "autor": autor,
            "creado": datetime.now().isoformat(timespec="seconds"),
            "camaras": out_c, "eventos": out_e, "archivos": out_m, "especies": especies}


def write_file(data: dict, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("datos.json", json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    os.replace(tmp, path)
    return path


def default_filename(autor: str) -> str:
    who = re.sub(r"[^\w-]+", "_", autor.strip()).strip("_") or "registros"
    return f"camaras_{who}_{datetime.now():%Y%m%d_%H%M}.camtrap"


# ---------------------------------------------------------------- leer y validar
def _clean(v, kind):
    """El archivo viene de otra persona: cada valor se convierte al tipo esperado o se rechaza."""
    if v is None:
        return None
    if kind is str:
        # sin < ni >: algunos textos se muestran en la página como HTML
        return re.sub(r"[<>\x00-\x08\x0b-\x1f]", " ", str(v))[:5000]
    if kind == "texto":  # notas: se muestran como texto común
        return str(v)[:5000]
    if kind == "fecha":
        if datetime.fromisoformat(v).tzinfo is not None:
            raise ValueError("fecha con huso horario")
        return v
    if kind == "top":
        return json.dumps([[_clean(s, str), float(p)] for s, p in json.loads(v)][:10])
    f = float(v)
    if not math.isfinite(f) or abs(f) > 1e15:
        return None
    return int(f) if kind is int else f


def _uid(v) -> str:
    if not isinstance(v, str) or not re.fullmatch(r"[0-9a-f]{32}", v):
        raise ValueError("identificador inválido")
    return v


def read_file(source) -> dict:
    """Lee un .camtrap (ruta o archivo abierto). Lanza ValueError con un mensaje claro si no sirve."""
    try:
        with zipfile.ZipFile(source) as z:
            if z.getinfo("datos.json").file_size > MAX_BYTES:
                raise ValueError("El archivo es demasiado grande.")
            raw = json.loads(z.read("datos.json"))
        if not isinstance(raw, dict) or raw.get("formato") != FORMATO:
            raise KeyError("formato")
        version = int(raw["version"])
    except (zipfile.BadZipFile, KeyError, TypeError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError("Este archivo no es un archivo .camtrap válido, o está dañado.") from exc
    if version > VERSION:
        raise ValueError("Este archivo se hizo con una versión más nueva del programa. Actualizá el tuyo para abrirlo.")
    try:
        cams = [{"uid": _uid(c["uid"]), "id": _clean(c["id"], str).strip() or "Cámara", "alias": [_uid(a) for a in c.get("alias", [])],
                 "origen": _clean(c.get("origen"), str), **{k: _clean(c.get(k), t) for k, t in CAM_COLS.items()}}
                for c in raw["camaras"]]
        cu = {c["uid"] for c in cams}
        evs = [{"uid": _uid(e["uid"]), "camara": _uid(e["camara"]), **{k: _clean(e.get(k), t) for k, t in EVENT_COLS.items()}}
               for e in raw["eventos"]]
        eu = {e["uid"] for e in evs}
        med = [{"uid": _uid(m["uid"]), "evento": _uid(m["evento"]), **{k: _clean(m.get(k), t) for k, t in MEDIA_COLS.items()}}
               for m in raw["archivos"]]
        if any(e["camara"] not in cu or not e["inicio"] for e in evs) or any(m["evento"] not in eu or not m["fecha_hora"] for m in med):
            raise ValueError("faltan datos")
        if len(cu) != len(cams) or len(eu) != len(evs) or len({m["uid"] for m in med}) != len(med):
            raise ValueError("identificadores repetidos")
        esp = [{k: _clean(s.get(k), str) or "" for k in SPECIES_COLS} for s in raw.get("especies", [])]
        return {"autor": (_clean(raw.get("autor"), str) or "").strip(), "creado": _clean(raw.get("creado"), "fecha"),
                "camaras": cams, "eventos": evs, "archivos": med, "especies": [s for s in esp if s["cientifico"]]}
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError(f"El archivo está incompleto o dañado ({exc}).") from exc


# ---------------------------------------------------------------- reconocer lo que ya está
def _camera_index(con) -> dict[str, str]:
    """uid (propio o de cámaras unidas) -> ID visible."""
    idx = {r["uid"]: r["id"] for r in con.execute("SELECT uid, id FROM cameras")}
    for r in con.execute("SELECT uid, camera_uid FROM camera_alias"):
        if r["camera_uid"] in idx:
            idx.setdefault(r["uid"], idx[r["camera_uid"]])
    return idx


def _known(cam: dict, idx: dict[str, str]) -> str | None:
    return next((idx[u] for u in [cam["uid"], *cam["alias"]] if u in idx), None)


class _MediaIndex:
    """Busca un archivo de una cámara por nombre, tamaño y hora (±2 min: la hora puede venir del
    sello o del EXIF). La hora hace falta porque la cámara vuelve a DSCF0001 al formatear la tarjeta."""

    def __init__(self, con, camera_id: str):
        self.d: dict = {}
        for r in con.execute("SELECT * FROM media WHERE camera_id=?", (camera_id,)):
            self.add(r)

    def add(self, r) -> None:
        self.d.setdefault((r["filename"], r["size_bytes"]), []).append(r)

    def find(self, m):
        t = datetime.fromisoformat(m["fecha_hora"])
        return next((r for r in self.d.get((m["filename"], m["size_bytes"]), [])
                     if abs((datetime.fromisoformat(r["fecha_hora"]) - t).total_seconds()) <= 120), None)


def suggest_cameras(data: dict) -> list[dict]:
    """Para cada cámara del archivo: si ya se la conoce y, si no, a cuál se parece."""
    by_cam: dict[str, list] = {}
    cam_of = {e["uid"]: e["camara"] for e in data["eventos"]}
    for m in data["archivos"]:
        by_cam.setdefault(cam_of[m["evento"]], []).append(m)
    n_ev = Counter(cam_of.values())
    out = []
    with db.session() as con:
        idx = _camera_index(con)
        local = con.execute("SELECT id, lat, lon FROM cameras ORDER BY id").fetchall()
        medias = {}
        for c in data["camaras"]:
            row = {"uid": c["uid"], "id": c["id"], "eventos": n_ev[c["uid"]], "conocida": _known(c, idx),
                   "sugerida": None, "motivo": ""}
            if row["conocida"] is None:
                for l in local:
                    mi = medias.get(l["id"]) or medias.setdefault(l["id"], _MediaIndex(con, l["id"]))
                    n = sum(mi.find(m) is not None for m in by_cam.get(c["uid"], []))
                    if n:
                        row.update(sugerida=l["id"], motivo=f"tienen {n} archivos en común")
                        break
                    if None not in (c["lat"], c["lon"], l["lat"], l["lon"]) and _meters(c, l) < 30 and not row["sugerida"]:
                        row.update(sugerida=l["id"], motivo="están en las mismas coordenadas")
                same = next((l for l in local if l["id"].strip().lower() == c["id"].strip().lower()), None)
                if same is not None and not row["sugerida"]:
                    if None in (c["lat"], c["lon"], same["lat"], same["lon"]) or _meters(c, same) < 300:
                        row.update(sugerida=same["id"], motivo="tienen el mismo nombre")
                    else:
                        row["motivo"] = f"se llaman igual, pero están a {_meters(c, same) / 1000:.1f} km"
            out.append(row)
    return out


def _meters(a, b) -> float:
    dx = (a["lon"] - b["lon"]) * math.cos(math.radians(a["lat"]))
    return math.hypot(dx, a["lat"] - b["lat"]) * 111_320


# ---------------------------------------------------------------- unir revisiones
def _in_bulk(e) -> bool:
    return "(bloque)" in (e["revisor"] or "")


def _merge_review(con, local, other, modo: str, stats: dict) -> None:
    """Lleva la revisión de `other` al evento `local` si corresponde.
    modo: 'reciente' | 'mio' | 'archivo' (qué hacer si los dos lo revisaron y no coinciden)."""
    if not other["revisado"]:
        return
    if not local["revisado"]:
        gana = True
        stats["revisiones_nuevas"] += 1
    else:
        if all((local[k] if local[k] != "" else None) == (other[k] if other[k] != "" else None)
               for k in REVIEW_COLS if k not in ("revisor", "revisado_en")):
            return
        if modo == "reciente":
            # una revisión hecha a mano vale más que una aceptación en bloque
            gana = (not _in_bulk(other), other["revisado_en"] or "") > (not _in_bulk(local), local["revisado_en"] or "")
        else:
            gana = modo == "archivo"
        stats["distintas"].append({
            "Cámara": local["camera_id"], "Fecha y hora": local["inicio"],
            "Acá": f"{local['especie']} × {local['n_individuos']}", "Revisó acá": local["revisor"] or "",
            "En el archivo": f"{other['especie']} × {other['n_individuos']}", "Revisó en el archivo": other["revisor"] or "",
            "Queda": "la del archivo" if gana else "la de acá"})
    if gana:
        con.execute(f"UPDATE events SET {','.join(k + '=?' for k in REVIEW_COLS)} WHERE id=?",
                    [*(other[k] for k in REVIEW_COLS), local["id"]])


def _insert(con, table: str, row: dict) -> int:
    return con.execute(f"INSERT INTO {table} ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values())).lastrowid


def _free_name(con, name: str, autor: str) -> str:
    used = {r[0] for r in con.execute("SELECT id FROM cameras")}
    if name in used:
        name = f"{name} ({autor or 'compartida'})"
    base, n = name, 2
    while name in used:
        name, n = f"{base} {n}", n + 1
    return name


# ---------------------------------------------------------------- importar
def _apply(con, data: dict, decisiones: dict[str, str], modo: str) -> dict:
    stats = {"camaras_nuevas": [], "camaras_unidas": [], "eventos_nuevos": 0, "eventos_ya_estaban": 0, "archivos_nuevos": 0,
             "revisiones_nuevas": 0, "distintas": [], "recalcular": set(), "camaras": set()}
    idx = _camera_index(con)
    cam_id = {}
    for c in data["camaras"]:
        cid = _known(c, idx)
        if cid is None and decisiones.get(c["uid"], NUEVA) != NUEVA:
            cid = decisiones[c["uid"]]
            if not con.execute("SELECT 1 FROM cameras WHERE id=?", (cid,)).fetchone():
                raise ValueError(f"La cámara {cid} ya no existe en esta computadora.")
            stats["camaras_unidas"].append(f"{c['id']} → {cid}")
        if cid is None:
            cid = _free_name(con, c["id"], c["origen"] or data["autor"])
            _insert(con, "cameras", {"id": cid, "uid": c["uid"], "origen": c["origen"] or data["autor"] or "otra PC",
                                     **{k: c[k] for k in CAM_COLS}})
            stats["camaras_nuevas"].append(cid)
        else:
            _fill_camera(con, cid, c)
        own = con.execute("SELECT uid FROM cameras WHERE id=?", (cid,)).fetchone()[0]
        for u in {c["uid"], *c["alias"]} - {own}:
            if u not in idx:
                con.execute("INSERT OR IGNORE INTO camera_alias VALUES (?,?)", (u, own))
        idx.update({u: cid for u in [c["uid"], *c["alias"]] if u not in idx})
        cam_id[c["uid"]] = cid
        stats["camaras"].add(cid)

    files: dict[str, list] = {}
    for m in data["archivos"]:
        files.setdefault(m["evento"], []).append(m)
    known_m = {r["uid"]: r for r in con.execute("SELECT * FROM media")}
    known_e = {r["uid"]: r["id"] for r in con.execute("SELECT uid, id FROM events")}
    index = {cid: _MediaIndex(con, cid) for cid in stats["camaras"]}
    for e in data["eventos"]:
        cid = cam_id[e["camara"]]
        same = {}
        for m in files.get(e["uid"], []):
            hit = known_m.get(m["uid"]) or index[cid].find(m)
            if hit is not None:
                same[m["uid"]] = hit
        eid = known_e.get(e["uid"])
        if eid is None:
            cand = Counter(h["event_id"] for h in same.values() if h["event_id"] is not None)
            eid = cand.most_common(1)[0][0] if cand else None
        nuevo = eid is None
        if nuevo:
            eid = _insert(con, "events", {"uid": e["uid"], "camera_id": cid, **{k: e[k] for k in EVENT_COLS},
                                          "revisado": int(bool(e["revisado"])),
                                          "origen": e["origen"] or data["autor"] or "otra PC"})
            stats["eventos_nuevos"] += 1
        else:
            stats["eventos_ya_estaban"] += 1
            local = con.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
            cid = local["camera_id"]
            if local["origen"] and not local["revisado"]:  # propuesta de la IA más nueva
                con.execute(f"UPDATE events SET {','.join(k + '=?' for k in AI_COLS)} WHERE id=?",
                            [*(e[k] for k in AI_COLS), eid])
            _merge_review(con, local, e, modo, stats)
        for m in files.get(e["uid"], []):
            if m["uid"] in same:
                if same[m["uid"]]["event_id"] is None:  # procesado acá pero todavía sin agrupar
                    con.execute("UPDATE media SET event_id=? WHERE id=?", (eid, same[m["uid"]]["id"]))
                    con.execute("UPDATE events SET origen=NULL WHERE id=?", (eid,))
                continue
            _insert(con, "media", {"uid": m["uid"], "camera_id": cid, "event_id": eid, "path": IMPORTADO + m["uid"],
                                   **{k: m[k] for k in MEDIA_COLS}})
            stats["archivos_nuevos"] += 1
            if not nuevo:
                stats["recalcular"].add(eid)
    return stats


def _fill_camera(con, cid: str, new) -> None:
    """Datos de una cámara que ya existe: en las propias sólo se completan los vacíos; en las
    recibidas, el archivo actualiza lo que trae."""
    old = con.execute("SELECT * FROM cameras WHERE id=?", (cid,)).fetchone()
    for k in CAM_COLS:
        if new[k] not in (None, "") and (old[k] in (None, "") or old["origen"]):
            con.execute(f"UPDATE cameras SET {k}=? WHERE id=?", (new[k], cid))


def preview(data: dict, decisiones: dict[str, str] | None = None, modo: str = "reciente") -> dict:
    """Qué pasaría al importar, sin guardar nada."""
    with closing(db.connect()) as con:
        try:
            return _apply(con, data, decisiones or {}, modo)
        finally:
            con.rollback()


def import_data(data: dict, decisiones: dict[str, str] | None = None, modo: str = "reciente") -> dict:
    """Importa todo o nada. Antes guarda una copia de la base."""
    respaldo = backup("antes_de_importar")
    with db.session() as con:
        stats = _apply(con, data, decisiones or {}, modo)
    stats["respaldo"] = respaldo
    stats["especies_nuevas"] = _add_species(data["especies"])
    _after_change(stats["recalcular"])
    stats["fuera_de_fechas"] = out_of_dates(stats["camaras"])
    return stats


def _after_change(events: set[int]) -> None:
    from . import cloudsync

    if events:
        from .pipeline import _update_event_summaries

        _update_event_summaries(sorted(events))
    cloudsync.push_db(db.WORKSPACE, force=True)


def _add_species(rows: list[dict]) -> list[str]:
    """Agrega a la lista las especies que usan los registros recibidos y acá no estaban."""
    from .species import species_csv_path

    sp = pd.read_csv(species_csv_path(), dtype=str).fillna("")
    new = [r for r in rows if r["cientifico"] not in set(sp["cientifico"].str.strip())]
    if new:
        pd.concat([sp, pd.DataFrame(new)], ignore_index=True).fillna("").to_csv(db.SPECIES_PATH, index=False)
    return [r["comun"] or r["cientifico"] for r in new]


def out_of_dates(cameras) -> list[str]:
    """Cámaras con registros fuera de las fechas de instalación y retiro cargadas: el esfuerzo
    (días-cámara) quedaría mal calculado."""
    out = []
    with db.session() as con:
        for cid in sorted(cameras):
            r = con.execute("SELECT c.fecha_inicio a, c.fecha_fin b, MIN(m.fecha_hora) x, MAX(m.fecha_hora) y "
                            "FROM cameras c JOIN media m ON m.camera_id=c.id WHERE c.id=?", (cid,)).fetchone()
            if r["x"] and ((r["a"] and r["x"][:10] < r["a"][:10]) or (r["b"] and r["y"][:10] > r["b"][:10])):
                out.append(cid)
    return out


def backup(motivo: str, keep: int = 5) -> Path:
    """Copia de la base en la carpeta `respaldos` (quedan las últimas `keep`)."""
    folder = db.WORKSPACE / "respaldos"
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / f"{datetime.now():%Y%m%d_%H%M%S_%f}_{motivo}.db"
    with closing(db.connect()) as src, closing(sqlite3.connect(p)) as dst:
        src.backup(dst)
    for old in sorted(folder.glob("*.db"))[:-keep]:
        old.unlink(missing_ok=True)
    return p


# ---------------------------------------------------------------- unir dos cámaras de esta PC
def merge_cameras(keep: str, drop: str) -> dict:
    """Pasa todo lo de `drop` a `keep` y elimina `drop`. Los disparos que estaban en las dos quedan una vez."""
    if keep == drop:
        raise ValueError("Elegí dos cámaras distintas.")
    respaldo = backup("antes_de_unir")
    stats = {"eventos_movidos": 0, "eventos_repetidos": 0, "revisiones_nuevas": 0, "distintas": [], "recalcular": set(),
             "respaldo": respaldo}
    with db.session() as con:
        cams = {r["id"]: r for r in con.execute("SELECT * FROM cameras WHERE id IN (?,?)", (keep, drop))}
        if len(cams) != 2:
            raise ValueError("No encuentro esas cámaras.")
        mi = _MediaIndex(con, keep)
        for e in con.execute("SELECT * FROM events WHERE camera_id=?", (drop,)).fetchall():
            files = con.execute("SELECT * FROM media WHERE event_id=?", (e["id"],)).fetchall()
            same = {m["id"]: h for m in files if (h := mi.find(m)) is not None}
            cand = Counter(h["event_id"] for h in same.values() if h["event_id"] is not None)
            if not cand:
                con.execute("UPDATE events SET camera_id=? WHERE id=?", (keep, e["id"]))
                stats["eventos_movidos"] += 1
                continue
            eid = cand.most_common(1)[0][0]
            local = con.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
            _merge_review(con, local, e, "reciente", stats)
            for m in files:
                h = same.get(m["id"])
                gone = None
                if h is not None:  # de los dos repetidos queda el que tiene la foto en esta PC
                    gone = h if h["path"].startswith(IMPORTADO) and not m["path"].startswith(IMPORTADO) else m
                    con.execute("DELETE FROM detections WHERE media_id=?", (gone["id"],))
                    con.execute("DELETE FROM media WHERE id=?", (gone["id"],))
                if gone is None or gone["id"] != m["id"]:
                    con.execute("UPDATE media SET event_id=? WHERE id=?", (h["event_id"] if h is not None and h["event_id"] else eid, m["id"]))
            if not e["origen"]:
                con.execute("UPDATE events SET origen=NULL WHERE id=?", (eid,))
            con.execute("DELETE FROM events WHERE id=?", (e["id"],))
            stats["eventos_repetidos"] += 1
            stats["recalcular"].add(eid)
        con.execute("UPDATE media SET camera_id=? WHERE camera_id=?", (keep, drop))
        for k in CAM_COLS:
            if cams[keep][k] in (None, "") and cams[drop][k] not in (None, ""):
                con.execute(f"UPDATE cameras SET {k}=? WHERE id=?", (cams[drop][k], keep))
        con.execute("UPDATE camera_alias SET camera_uid=? WHERE camera_uid=?", (cams[keep]["uid"], cams[drop]["uid"]))
        con.execute("INSERT OR REPLACE INTO camera_alias VALUES (?,?)", (cams[drop]["uid"], cams[keep]["uid"]))
        con.execute("DELETE FROM cameras WHERE id=?", (drop,))
    _after_change(stats["recalcular"])
    stats["fuera_de_fechas"] = out_of_dates([keep])
    return stats


# ---------------------------------------------------------------- al procesar fotos que ya se habían recibido
def replace_imported(con, row: dict) -> None:
    """Si se procesa un archivo cuyo registro ya se había recibido de otra persona, la ficha local
    toma su lugar en el mismo evento (así no se cuenta dos veces)."""
    t = datetime.fromisoformat(row["fecha_hora"])
    for r in con.execute("SELECT id, uid, event_id, fecha_hora FROM media WHERE camera_id=? AND filename=? AND size_bytes=? "
                         "AND path LIKE 'importado:%'", (row["camera_id"], row["filename"], row["size_bytes"])).fetchall():
        if abs((datetime.fromisoformat(r["fecha_hora"]) - t).total_seconds()) <= 120:
            con.execute("DELETE FROM media WHERE id=?", (r["id"],))
            con.execute("UPDATE events SET origen=NULL WHERE id=?", (r["event_id"],))
            row.update(uid=r["uid"], event_id=r["event_id"])
            return
