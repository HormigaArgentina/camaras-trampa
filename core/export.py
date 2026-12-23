"""Exportación: planilla Excel/CSV y copia ordenada de los archivos que se conservan."""
from __future__ import annotations

import shutil
from pathlib import Path

import pandas as pd

from . import analysis as A
from . import cloudsync, db, storage
from .species import common_name_map, keep_media_map, load_species


def events_table(use_predictions: bool = True) -> pd.DataFrame:
    sp = load_species()
    names = common_name_map(sp)
    grp = dict(zip(sp["cientifico"], sp["grupo"]))
    e = db.df("""SELECT e.*, c.sitio, c.lat, c.lon,
                 (SELECT GROUP_CONCAT(filename, ' ') FROM media m WHERE m.event_id=e.id) AS archivos,
                 (SELECT GROUP_CONCAT(num_registro, ' ') FROM media m WHERE m.event_id=e.id) AS num_registros
                 FROM events e LEFT JOIN cameras c ON c.id=e.camera_id ORDER BY e.camera_id, e.inicio""")
    if e.empty:
        return e
    e["especie_final"] = e["especie"].where(e["revisado"] == 1, e["pred_especie"] if use_predictions else None)
    dt = pd.to_datetime(e["inicio"])
    out = pd.DataFrame({
        "ID evento": e["id"], "Cámara": e["camera_id"], "Sitio": e["sitio"], "Latitud": e["lat"], "Longitud": e["lon"],
        "Fecha": dt.dt.date, "Hora": dt.dt.time, "Temperatura (°C)": e["temp_c"],
        "Nº de registro (sello)": e["num_registros"], "Archivos": e["archivos"],
        "Fotos": e["n_fotos"], "Videos": e["n_videos"],
        "Detector": e["md_estado"], "Confianza detector": e["md_conf"].round(3),
        "Especie (IA)": e["pred_especie"], "Confianza IA": e["pred_conf"].round(3), "Fuente IA": e["pred_fuente"],
        "Especie (validada)": e["especie"], "Nombre común": e["especie_final"].map(lambda s: names.get(s, s) if s else None),
        "Grupo": e["especie_final"].map(grp), "Individuos": e["n_individuos"],
        "Permanencia en video (s)": e["presencia_s"],
        "Pasó por área focal (REST)": e["area_focal"].map({1: "sí", 0: "no"}),
        "Permanencia REST (s)": e["permanencia_s"], "Video cortado (censurado)": e["censurado"].map({1: "sí", 0: "no"}),
        "Revisado": e["revisado"].map({1: "sí", 0: "no"}), "Revisor": e["revisor"], "Notas": e["notas"],
        "Compartido por": e["origen"],
        "Fase lunar": [A.moon_phase_name(d) for d in dt.dt.date],
    })
    return out


def record_table_camtrapr(interval_min: float) -> pd.DataFrame:
    """Tabla de registros independientes compatible con camtrapR (recordTable)."""
    ev = db.df("SELECT * FROM events")
    ind = A.independent(A.records(ev), interval_min)
    if ind.empty:
        return pd.DataFrame()
    return pd.DataFrame({"Station": ind["camera_id"], "Species": ind["sp"],
                         "DateTimeOriginal": ind["dt"].dt.strftime("%Y-%m-%d %H:%M:%S"),
                         "Date": ind["dt"].dt.date, "Time": ind["dt"].dt.strftime("%H:%M:%S"),
                         "n_individuals": ind["n_individuos"], "Temperature_C": ind["temp_c"]})


def to_excel(path: Path, use_predictions: bool = True) -> Path:
    s = db.get_settings()
    media = db.df("""SELECT camera_id AS Cámara, filename AS Archivo, tipo AS Tipo, fecha_hora AS "Fecha y hora",
                     fuente_fecha AS "Fuente fecha", temp_c AS "Temperatura (°C)", num_registro AS "Nº registro",
                     md_conf_animal AS "Conf. animal", md_conf_persona AS "Conf. persona",
                     video_presencia_s AS "Permanencia (s)", video_primera_s AS "Aparece (s)", video_ultima_s AS "Sale (s)",
                     event_id AS "ID evento", CASE WHEN path LIKE 'importado:%' THEN '(compartido, sin archivo)' ELSE path END AS Ruta FROM media ORDER BY camera_id, fecha_hora""")
    ev = db.df("SELECT * FROM events")
    ind = A.independent(A.records(ev), s["intervalo_independencia_min"])
    eff = A.effort(db.df("SELECT camera_id, fecha_hora FROM media"), db.df("SELECT * FROM cameras"))
    names = common_name_map(load_species())
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        events_table(use_predictions).to_excel(xw, sheet_name="Eventos", index=False)
        media.to_excel(xw, sheet_name="Archivos", index=False)
        record_table_camtrapr(s["intervalo_independencia_min"]).to_excel(xw, sheet_name="Independientes (camtrapR)", index=False)
        A.summary_table(ind, eff, names).to_excel(xw, sheet_name="Resumen especies", index=False)
        eff.to_excel(xw, sheet_name="Esfuerzo", index=False)
    return path


def _selected_events(include_unreviewed: bool, min_conf: float, keep_wanted: bool) -> pd.DataFrame:
    keep = keep_media_map(load_species())
    ev = db.df("SELECT * FROM events")
    ev["sp"] = ev["especie"].where(ev["revisado"] == 1)
    if include_unreviewed:
        mask = (ev["revisado"] == 0) & (ev["pred_conf"] >= min_conf)
        ev.loc[mask, "sp"] = ev.loc[mask, "pred_especie"]
    ev = ev[ev["sp"].notna()]
    return ev[ev["sp"].map(lambda s: keep.get(s, True) == keep_wanted)]


def _media_of(ev: pd.DataFrame) -> pd.DataFrame:
    if ev.empty:
        return pd.DataFrame(columns=["id", "path", "filename", "camera_id", "fecha_hora", "event_id", "size_bytes", "eliminado_en"])
    return db.df("SELECT * FROM media WHERE eliminado_en IS NULL AND path NOT LIKE 'importado:%%' AND event_id IN (%s)" % ",".join(str(int(i)) for i in ev["id"]))


def copy_selected(dest: str, include_unreviewed: bool = False, min_conf: float = 0.9, progress=None) -> dict:
    """Copia (nunca mueve ni borra) los archivos de eventos cuya especie se conserva.
    Destino local o de Dropbox (dbx:/ruta o https://www.dropbox.com/home/...).
    Estructura: destino/Cámara/Especie/CAM_fecha_hora_especie_archivo"""
    kind, root = storage.parse_location(dest)
    if kind == "dbxlink":
        raise ValueError("El destino tiene que ser una carpeta de tu Dropbox, no un enlace compartido.")
    ev = _selected_events(include_unreviewed, min_conf, keep_wanted=True)
    media = _media_of(ev)
    sp_of = dict(zip(ev["id"], ev["sp"]))
    copied, skipped, missing, size = 0, 0, [], 0
    for i, (_, m) in enumerate(media.iterrows()):
        sp = sp_of[m["event_id"]].replace(" ", "_")
        stamp = str(m["fecha_hora"]).replace("-", "").replace(":", "").replace(" ", "_")
        rel = f"{m['camera_id']}/{sp}/{m['camera_id']}_{stamp}_{sp}_{m['filename']}"
        if progress:
            progress(i / max(1, len(media)), m["filename"])
        try:
            if kind == "dbx":
                ok = storage.copy_to_dropbox(m["path"], f"{root.rstrip('/')}/{rel}")
            else:
                target = Path(root) / rel
                if target.exists():
                    ok = False
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with storage.local_copy(m["path"]) as src:
                        shutil.copy2(src, target)
                    ok = True
        except Exception as exc:
            missing.append(f"{m['filename']}: {exc}")
            continue
        if ok:
            copied += 1
            size += int(m["size_bytes"] or 0)
        else:
            skipped += 1
    n_total = int(db.df("SELECT COALESCE(SUM(size_bytes),0) s FROM media")["s"][0])
    return {"copiados": copied, "ya_existian": skipped, "faltantes": missing, "gb_copiados": size / 1e9,
            "gb_total_tarjetas": n_total / 1e9, "eventos": len(ev)}


def deletable() -> pd.DataFrame:
    """Archivos en Dropbox de eventos YA REVISADOS cuya imagen no se conserva
    (vacíos, ganado, personas, vehículos…)."""
    ev = _selected_events(False, 1.0, keep_wanted=False)
    m = _media_of(ev)
    return m[m["path"].astype(str).str.startswith("dbx:")]


def free_space(progress=None) -> dict:
    """Borra de Dropbox los archivos de deletable(). Quedan en la papelera de Dropbox
    (recuperables unos 30 días) y el registro sigue en la base y la planilla."""
    from datetime import datetime

    m = deletable()
    done, gb, errors = 0, 0.0, []
    for i, (_, r) in enumerate(m.iterrows()):
        if progress:
            progress(i / max(1, len(m)), r["filename"])
        try:
            storage.dbx().files_delete_v2(r["path"][4:])
        except Exception as exc:
            if "not_found" not in str(exc):
                errors.append(f"{r['filename']}: {exc}")
                continue
        with db.session() as con:
            con.execute("UPDATE media SET eliminado_en=? WHERE id=?", (datetime.now().isoformat(timespec="seconds"), int(r["id"])))
        done += 1
        gb += (r["size_bytes"] or 0) / 1e9
    cloudsync.push_db(db.WORKSPACE, force=True)
    return {"borrados": done, "gb": gb, "errores": errors}
