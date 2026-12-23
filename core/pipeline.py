"""Procesamiento: lectura del sello -> detección -> eventos -> especie."""
from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image, ImageDraw

from . import classifier as clf
from . import archivos, cloudsync, db, external, share, storage
from .detector import detect
from .media import (VideoReader, exif_datetime, file_datetime, first_frame, media_type, open_photo, video_frames,
                    video_info)
from .species import NO_IDENTIFICADO, PERSONA, VACIO, VEHICULO, load_species
from .watermark import read_stamp

Progress = Callable[[float, str], None]

COLORS = {"animal": (255, 80, 40), "persona": (40, 160, 255), "vehiculo": (255, 220, 0)}


# --------------------------------------------------------------- vistas previas
def preview_path(media_id: int, kind: str) -> Path:
    ext = "mp4" if kind == "video" else "jpg"
    return db.CACHE_DIR / f"m{media_id:07d}.{ext}"


def get_preview(media_id: int, kind: str, source: str | None = None) -> Path | None:
    """Vista previa local. Si no está: la trae de Dropbox (versión web) o, para videos
    locales, la genera en el momento a partir del original."""
    p = preview_path(media_id, kind)
    if p.exists() or cloudsync.fetch_file(f"cache/{p.name}", p):
        return p
    if kind == "video" and source and not source.startswith(("dbx:", "dbxlink:")) and Path(source).exists():
        save_video_preview(media_id, Path(source))
        if p.exists():
            return p
    return None


def poster_path(media_id: int) -> Path:
    return db.CACHE_DIR / f"m{media_id:07d}_p.jpg"


def get_poster(media_id: int) -> Path | None:
    p = poster_path(media_id)
    return p if p.exists() or cloudsync.fetch_file(f"cache/{p.name}", p) else None


def save_photo_preview(media_id: int, im: Image.Image, dets: list[dict], thr: float, out: Path | None = None) -> None:
    pv = im.copy()
    pv.thumbnail((960, 960))
    draw = ImageDraw.Draw(pv)
    W, H = pv.size
    for d in dets:
        if d["conf"] < thr:
            continue
        x, y, w, h = d["bbox"]
        c = COLORS.get(d["categoria"], (255, 255, 255))
        draw.rectangle([x * W, y * H, (x + w) * W, (y + h) * H], outline=c, width=3)
        draw.text((x * W + 4, y * H + 2), f"{d['categoria']} {d['conf']:.2f}", fill=c)
    pv.convert("RGB").save(out or preview_path(media_id, "foto"), "JPEG", quality=78)


def save_video_preview(media_id: int, src: Path) -> None:
    """Convierte el AVI a un MP4 liviano que el navegador puede reproducir."""
    import imageio_ffmpeg

    ff = imageio_ffmpeg.get_ffmpeg_exe()
    cmd = [ff, "-v", "error", "-y", "-i", str(src), "-vf", "scale=854:-2", "-c:v", "libx264",
           "-preset", "ultrafast", "-crf", "30", "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart",
           str(preview_path(media_id, "video"))]
    subprocess.run(cmd, check=False, timeout=600)


# --------------------------------------------------------------- un archivo
def _store_detections(con, media_id, dets_with_frames, thr, max_crops, images):
    """Guarda detecciones; para las mejores detecciones de animales guarda recorte + embedding."""
    animal = [(i, d) for i, d in enumerate(dets_with_frames) if d["categoria"] == "animal" and d["conf"] >= thr]
    animal.sort(key=lambda t: -t[1]["conf"])
    chosen = {i for i, _ in animal[:max_crops]}
    crops, crop_idx = [], []
    for i in sorted(chosen):
        d = dets_with_frames[i]
        crops.append(clf.crop(images[d.get("frame_key", 0)], d["bbox"]))
        crop_idx.append(i)
    embs = clf.get_model().embed_images(crops) if crops else []
    emb_of = {i: e for i, e in zip(crop_idx, embs)}
    crop_of = dict(zip(crop_idx, crops))
    for i, d in enumerate(dets_with_frames):
        if d["conf"] < 0.1:
            continue
        e = emb_of.get(i)
        con.execute(
            "INSERT INTO detections (media_id, frame_s, categoria, conf, x, y, w, h, embedding, thumb) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (media_id, d.get("frame_s"), d["categoria"], d["conf"], *d["bbox"],
             clf.emb_to_blob(e) if e is not None else None,
             clf.thumb_bytes(crop_of[i]) if i in crop_of else None),
        )


def _burst_context(camera_id: str, when: datetime | None, before_s: float) -> list:
    """Fotos ya guardadas de la misma cámara en los `before_s` segundos previos a `when`."""
    if when is None:
        return []
    with db.session() as con:
        return con.execute(
            "SELECT filename, fecha_hora, fuente_fecha, temp_c, num_registro, md_conf_animal, md_conf_persona, "
            "md_conf_vehiculo FROM media WHERE camera_id=? AND tipo='foto' AND fecha_hora BETWEEN ? AND ? "
            "ORDER BY fecha_hora", (camera_id, (when - timedelta(seconds=before_s)).isoformat(sep=" "),
                                    when.isoformat(sep=" "))).fetchall()


def _file_number(name: str) -> int | None:
    import re

    m = re.search(r"(\d{3,})\D*$", Path(name).stem)
    return int(m.group(1)) if m else None


class _Stamp:  # sello "heredado" de la foto anterior de la misma ráfaga
    def __init__(self, dt, temp_c, seq_num):
        self.ok, self.datetime, self.temp_c, self.seq_num, self.raw_text = True, dt, temp_c, seq_num, None


def _video_plan(settings: dict, fotos: list, thr: float) -> tuple[str, float | None]:
    """Decide cómo mirar el video según lo que mostraron las fotos del mismo disparo.
    Devuelve (modo, paso en segundos): omitido / rapido / completo."""
    full = 1.0 / float(settings["video_fps_muestreo"])
    if settings.get("video_modo", "inteligente") != "inteligente" or not fotos:
        return "completo", full
    a = max(f["md_conf_animal"] or 0 for f in fotos)
    otro = max(max(f["md_conf_persona"] or 0, f["md_conf_vehiculo"] or 0) for f in fotos)
    if a < 0.1 and otro < thr:
        return "omitido", None      # las fotos están claramente vacías: no hace falta el video
    if a >= 0.5:
        return "rapido", max(2.0, full)  # animal seguro: alcanza con un cuadro cada 2 s (+ ajuste de bordes)
    return "completo", full          # dudoso: se confirma con el video


def _scan_video(path: Path, step: float, model: str, size, thr: float):
    """Detecta cada `step` s y después afina los bordes (entrada/salida) a 1 s."""
    dets, images, hits = [], {}, {}
    with VideoReader(path) as vr:
        dur = vr.duration

        def look(t):
            if t in hits or t < 0 or t >= dur:
                return
            fr = vr.frame(t)
            if fr is None:
                hits[t] = False
                return
            fd = detect(fr, model, image_size=size)
            hits[t] = any(d["categoria"] == "animal" and d["conf"] >= thr for d in fd)
            if fd:
                images[t] = fr
            for d in fd:
                d["frame_s"], d["frame_key"] = round(t, 2), t
                dets.append(d)

        t = 0.0
        while t < dur:
            look(round(t, 2))
            t += step
        if step > 1.0 and any(hits.values()):
            pres = sorted(k for k, v in hits.items() if v)
            for b in (pres[0] - 1.0, pres[-1] + 1.0):  # un cuadro a cada lado del primer y último
                look(round(b, 2))
    pres = sorted(k for k, v in hits.items() if v)
    fine = 1.0 if step > 1.0 else step
    return dets, images, pres, dur, fine, len(hits)


def process_file(path: Path, camera_id: str, settings: dict, item: storage.Item | None = None) -> int:
    """Procesa un archivo local. `item` dice de dónde salió (ruta o dbx:/...) y su huella, si ya se calculó."""
    import time

    t0 = time.perf_counter()
    item = item or storage.local_item(path)
    item.huella = item.huella or archivos.huella(path)
    thr = float(settings["umbral_deteccion"])
    model = settings["modelo_md"]
    kind = media_type(path)
    row = {"camera_id": camera_id, "path": item.key, "filename": path.name, "tipo": kind,
           "size_bytes": path.stat().st_size, "huella": item.huella, "mtime": item.mtime}
    log = []

    if kind == "foto":
        im = open_photo(path)
        log.append(f"abrir {time.perf_counter() - t0:.1f}s")
        stamp = None
        # En una ráfaga (3 fotos seguidas) el sello sólo se lee en la primera: las otras
        # toman la hora del EXIF y la temperatura de la anterior.
        ex = exif_datetime(path)
        prev = [f for f in _burst_context(camera_id, ex, 10) if f["fuente_fecha"] in ("sello", "rafaga")]
        if ex is not None and prev and prev[-1]["temp_c"] is not None:
            p = prev[-1]
            seq = None
            if p["num_registro"] is not None and _file_number(p["filename"]) == p["num_registro"]:
                seq = _file_number(path.name)
            stamp = _Stamp(ex, p["temp_c"], seq)
            src_override = "rafaga"
        else:
            t1 = time.perf_counter()
            stamp = read_stamp(im)
            src_override = None
            log.append(f"sello {time.perf_counter() - t1:.1f}s")
        t1 = time.perf_counter()
        dets = detect(im, model, image_size=settings.get("md_tam_foto"))
        log.append(f"detector {time.perf_counter() - t1:.1f}s")
        images = {0: im}
        for d in dets:
            d["frame_key"] = 0
    else:
        src_override = None
        ff = first_frame(path)
        log.append(f"abrir {time.perf_counter() - t0:.1f}s")
        t1 = time.perf_counter()
        stamp = read_stamp(ff) if ff is not None else None
        log.append(f"sello {time.perf_counter() - t1:.1f}s")
        when = stamp.datetime if stamp is not None and stamp.ok else file_datetime(path)
        modo, step = _video_plan(settings, _burst_context(camera_id, when, 60), thr)
        dets, images, present = [], {}, []
        fine = step
        if modo == "omitido":
            dur = video_info(path)[1]
            nfr = 0
        else:
            t1 = time.perf_counter()
            dets, images, present, dur, fine, nfr = _scan_video(path, step, model, settings.get("md_tam_video"), thr)
            log.append(f"detector {time.perf_counter() - t1:.1f}s ({nfr} cuadros)")
        if ff is not None and not images:
            images = {0.0: ff}
        log.append(f"video {modo}")
        first, last = (min(present), max(present)) if present else (None, None)
        row.update({"video_duracion_s": round(dur, 2),
                    "video_presencia_s": (round(last - first + fine, 1) if present else 0.0) if modo != "omitido" else None,
                    "video_primera_s": first, "video_ultima_s": last,
                    "video_paso_s": fine, "video_analisis": modo})

    dt, src = None, None
    if stamp is not None and stamp.ok:
        dt, src = stamp.datetime, src_override or "sello"
    elif kind == "foto" and (e := exif_datetime(path)):
        dt, src = e, "exif"
    else:
        dt, src = file_datetime(path), "archivo"
    row.update({"fecha_hora": dt.isoformat(sep=" "), "fuente_fecha": src,
                "temp_c": stamp.temp_c if stamp else None,
                "num_registro": stamp.seq_num if stamp else None,
                "texto_sello": stamp.raw_text if stamp else None})
    for cat, col in (("animal", "md_conf_animal"), ("persona", "md_conf_persona"), ("vehiculo", "md_conf_vehiculo")):
        row[col] = max([d["conf"] for d in dets if d["categoria"] == cat], default=0.0)
    row["n_detecciones"] = sum(d["conf"] >= thr for d in dets)
    row["procesado_en"] = datetime.now().isoformat(timespec="seconds")

    with db.session() as con:
        share.replace_imported(con, row)
        cols = ",".join(row)
        cur = con.execute(f"INSERT INTO media ({cols}) VALUES ({','.join('?' * len(row))})", list(row.values()))
        media_id = cur.lastrowid
        _store_detections(con, media_id, dets, thr, 3 if kind == "foto" else 5, images)

    if kind == "foto":
        save_photo_preview(media_id, im, dets, thr)
    else:
        # miniatura del video: el cuadro con el animal más claro (o el primero)
        best = max((d for d in dets if d["categoria"] == "animal"), key=lambda d: d["conf"], default=None)
        fr = images.get(best["frame_key"]) if best else next(iter(images.values()), None)
        if fr is not None:
            save_photo_preview(media_id, fr, [d for d in dets if best and d["frame_key"] == best["frame_key"]],
                               thr, poster_path(media_id))
            cloudsync.push_file(poster_path(media_id), f"cache/{poster_path(media_id).name}")
    if kind == "video" and item.key.startswith(("dbx:", "dbxlink:")):
        # desde Dropbox (por internet) el archivo ya está descargado: se convierte ahora
        save_video_preview(media_id, path)
    # videos locales: la vista previa se arma recién cuando alguien abre el evento en Revisar
    # (la mayoría de los disparos están vacíos y nunca se miran)
    pv = preview_path(media_id, kind)
    if pv.exists():
        cloudsync.push_file(pv, f"cache/{pv.name}")
    print(f"{path.name}: {', '.join(log)} · total {time.perf_counter() - t0:.1f}s", flush=True)
    return media_id


# --------------------------------------------------------------- carpeta
def process_folder(location: str | Path, camera_id: str, progress: Progress | None = None,
                   stop_flag: Callable[[], bool] | None = None) -> dict:
    """Procesa una carpeta local, una carpeta de Dropbox (dbx:/ruta o enlace) de una cámara."""
    settings = db.get_settings()
    loc = str(location)
    kind, value = ("dbxlink", loc[8:]) if loc.startswith("dbxlink:") else storage.parse_location(loc)
    if progress:
        progress(0.0, "Listando archivos…")
    items = storage.list_media_at(kind, value)
    with db.session() as con:
        if not con.execute("SELECT 1 FROM cameras WHERE id=?", (camera_id,)).fetchone():
            con.execute("INSERT INTO cameras (id) VALUES (?)", (camera_id,))
    reg = archivos.Registro()
    errors, new_ids, all_ev, ya, otras, todo = [], [], set(), 0, {}, []

    def ya_estaba(it, r):
        nonlocal ya
        ya += 1
        reg.ubicar(r, it)
        if r["camera_id"] != camera_id:
            otras[r["camera_id"]] = otras.get(r["camera_id"], 0) + 1

    # Primero se separa lo ya procesado, aunque haya cambiado de carpeta. Sólo se abren los que pueden ser repetidos.
    for i, it in enumerate(items):
        if stop_flag and stop_flag():
            break
        if reg.procesado(it):
            ya += 1
            continue
        try:
            if reg.parecido(it):
                if progress:
                    progress(0.0, f"Comprobando si ya estaban procesados: {i + 1}/{len(items)}  {it.name}")
                if (r := reg.buscar(it)) is not None:
                    ya_estaba(it, r)
                    continue
        except Exception as exc:
            errors.append(f"{it.name}: {exc}")
            continue
        todo.append(it)
    if todo:
        # Cargar (y la primera vez descargar) los modelos antes de empezar: si falla,
        # se informa una sola vez en lugar de un error por cada archivo.
        if progress:
            progress(0.0, "Cargando modelos de IA (la primera vez se descargan ~2 GB)…")
        from .detector import get_detector

        try:
            get_detector(settings["modelo_md"])
            clf.get_model()
        except Exception as exc:
            raise RuntimeError(f"No se pudieron cargar los modelos de IA: {exc}. "
                               "Revisá la conexión a internet y volvé a intentar.") from exc
    import time as _time

    t_start = _time.perf_counter()
    for i, it in enumerate(todo):
        if stop_flag and stop_flag():
            break
        if progress:
            msg = f"{i + 1}/{len(todo)}  {it.name}  ·  guardados: {len(new_ids)}"
            if i:
                msg += f"  ·  {(_time.perf_counter() - t_start) / i:.0f} s por archivo"
            progress(i / max(1, len(todo)), msg + (f"  ·  ⚠️ con error: {len(errors)}" if errors else ""))
        try:
            with storage.local_copy(it.key) as p:
                it.huella = it.huella or archivos.huella(p)
                if (r := reg.por_huella.get(it.huella)) is not None:   # está dos veces en la misma carpeta
                    ya_estaba(it, r)
                    continue
                reg.liberar(it)
                new_ids.append(process_file(p, camera_id, settings, it))
                reg.agregar(new_ids[-1], camera_id, it)
        except Exception as exc:  # un archivo dañado no debe frenar todo
            errors.append(f"{it.name}: {exc}")
            import traceback

            print(f"ERROR procesando {it.key}:\n{traceback.format_exc()}", flush=True)
        if new_ids and len(new_ids) % 4 == 0:
            # se van armando eventos para poder empezar a revisar mientras procesa
            part = build_events(camera_id, settings)
            classify_events(part)
            all_ev.update(part)
            cloudsync.push_db(db.WORKSPACE)
    if progress:
        progress(1.0, "Agrupando eventos y reconociendo especies…")
    ev = build_events(camera_id, settings)
    classify_events(ev)
    all_ev.update(ev)
    cloudsync.push_db(db.WORKSPACE, force=True)
    return {"archivos": len(items), "ya_procesados": ya, "en_otra_camara": otras, "nuevos": len(new_ids),
            "eventos_nuevos": len(all_ev), "errores": errors}


def build_events(camera_id: str, settings: dict | None = None) -> list[int]:
    """Agrupa archivos de la misma cámara separados por menos de `gap_evento_s` (3 fotos + video = 1 evento)."""
    settings = settings or db.get_settings()
    gap = timedelta(seconds=float(settings["gap_evento_s"]))
    new_events: list[int] = []
    with db.session() as con:
        rows = con.execute(
            "SELECT id, fecha_hora, tipo, event_id FROM media WHERE camera_id=? ORDER BY fecha_hora, num_registro, filename",
            (camera_id,)).fetchall()
        current_ev, last_t = None, None
        for r in rows:
            t = datetime.fromisoformat(r["fecha_hora"])
            if r["event_id"] is not None:
                current_ev, last_t = r["event_id"], t
                continue
            if current_ev is None or last_t is None or t - last_t > gap:
                cur = con.execute("INSERT INTO events (camera_id, inicio) VALUES (?, ?)", (camera_id, r["fecha_hora"]))
                current_ev = cur.lastrowid
                new_events.append(current_ev)
            elif current_ev not in new_events:
                new_events.append(current_ev)  # evento existente que recibió archivos nuevos
            con.execute("UPDATE media SET event_id=? WHERE id=?", (current_ev, r["id"]))
            last_t = t
    _update_event_summaries(new_events)
    return new_events


def staying_time(con, eid: int) -> tuple[float | None, int | None]:
    """Tiempo de permanencia del animal (modelo REST) estimado de los archivos del evento.

    Las fotos se disparan antes que el video: si el animal ya aparece en la primera foto,
    se suma el tiempo desde esa foto hasta el inicio del video. Se marca "censurado" si
    el animal sigue visible al final del video (su permanencia real es mayor)."""
    thr = float(db.get_settings()["umbral_deteccion"])
    rows = con.execute("SELECT tipo, fecha_hora, md_conf_animal, video_duracion_s, video_primera_s, video_ultima_s, "
                       "video_paso_s FROM media WHERE event_id=? ORDER BY fecha_hora", (eid,)).fetchall()
    vids = [r for r in rows if r["tipo"] == "video" and r["video_ultima_s"] is not None]
    if not vids:
        return None, None
    v = vids[0]
    step = v["video_paso_s"] or 1.0 / float(db.get_settings()["video_fps_muestreo"])
    t_video = datetime.fromisoformat(v["fecha_hora"])
    fotos = [datetime.fromisoformat(r["fecha_hora"]) for r in rows
             if r["tipo"] == "foto" and (r["md_conf_animal"] or 0) >= thr and datetime.fromisoformat(r["fecha_hora"]) <= t_video]
    if fotos and (v["video_primera_s"] or 0) <= step:
        perm = (t_video - min(fotos)).total_seconds() + v["video_ultima_s"] + step
    else:
        perm = v["video_ultima_s"] - (v["video_primera_s"] or 0) + step
    cens = int(v["video_ultima_s"] + step >= (v["video_duracion_s"] or 0) - 0.01)
    return round(perm, 1), cens


def _update_event_summaries(event_ids: list[int]) -> None:
    with db.session() as con:
        for eid in event_ids:
            m = con.execute(
                """SELECT MIN(fecha_hora) a, MAX(fecha_hora) b, SUM(tipo='foto') nf, SUM(tipo='video') nv,
                          AVG(temp_c) t, SUM(COALESCE(video_presencia_s,0)) pres,
                          MAX(md_conf_animal) ca, MAX(md_conf_persona) cp, MAX(md_conf_vehiculo) cv
                   FROM media WHERE event_id=?""", (eid,)).fetchone()
            con.execute(
                "UPDATE events SET inicio=?, fin=?, n_fotos=?, n_videos=?, temp_c=?, presencia_s=? WHERE id=?",
                (m["a"], m["b"], m["nf"], m["nv"], m["t"], m["pres"], eid))
            perm, cens = staying_time(con, eid)
            # no pisar lo que el experto ya corrigió
            con.execute("UPDATE events SET permanencia_s=?, censurado=? WHERE id=? AND revisado=0",
                        (perm, cens, eid))


def classify_events(event_ids: list[int] | None = None, only_unreviewed: bool = True,
                    progress: Progress | None = None) -> int:
    """Calcula estado (vacío/animal/persona/vehículo) y especie probable de cada evento."""
    settings = db.get_settings()
    thr = float(settings["umbral_deteccion"])
    kmax = int(settings["max_recortes_evento"])
    species = load_species()
    order = species["cientifico"].tolist()
    chosen = external.active()   # modelo agregado por el usuario, si eligió uno
    local = clf.LocalModel.load(db.LOCAL_MODEL_PATH)
    seen = local.seen(order) if local.ready else np.zeros(len(order), bool)
    alpha = clf.blend_weight(local.n_train, half=60) if seen.any() else 0.0
    n = 0
    with db.session() as con:
        q = "SELECT id FROM events"
        # los eventos compartidos por otra persona no traen recortes: se conserva su propuesta original
        cond = ["origen IS NULL"]
        if event_ids is not None:
            if not event_ids:
                return 0
            cond.append(f"id IN ({','.join(str(int(e)) for e in event_ids)})")
        if only_unreviewed:
            cond.append("revisado=0")
        if cond:
            q += " WHERE " + " AND ".join(cond)
        ids = [r[0] for r in con.execute(q)]
    if chosen:
        predict_external(ids, chosen, progress)
        ext = external.load(chosen, str(external.folder()))
        resolved = external.resolve(ext.especies, species)
    else:
        upgrade_embeddings(ids, progress)
    with db.session() as con:
        for eid in ids:
            m = con.execute("SELECT MAX(md_conf_animal) a, MAX(md_conf_persona) p, MAX(md_conf_vehiculo) v FROM media WHERE event_id=?", (eid,)).fetchone()
            a, p, v = (m["a"] or 0), (m["p"] or 0), (m["v"] or 0)
            top = []
            if a >= thr:
                estado, md_conf = "animal", a
                dets = [] if chosen else con.execute(
                    """SELECT d.conf, d.embedding FROM detections d JOIN media mm ON mm.id=d.media_id
                       WHERE mm.event_id=? AND length(d.embedding)=? ORDER BY d.conf DESC LIMIT ?""",
                    (eid, clf.DIM * 2, kmax)).fetchall()
                if chosen:
                    pred, conf, top = external.predict_event(con, eid, chosen, resolved, order, kmax)
                    fuente = f"Modelo agregado: {ext.info['nombre']}"
                elif dets:
                    E = np.stack([clf.blob_to_emb(d["embedding"]) for d in dets])
                    w = np.array([d["conf"] for d in dets])
                    pz = clf.aggregate(clf.zero_shot_probs(E, species), w)
                    if alpha > 0:
                        pl = clf.aggregate(local.predict(E, order), w)
                        prob = clf.combine(pz, pl, seen, local.n_train)
                        fuente = f"BioCLIP + modelo local ({alpha:.0%})"
                    else:
                        prob, fuente = pz, "BioCLIP"
                    idx = np.argsort(-prob)[:3]
                    top = [(order[i], round(float(prob[i]), 3)) for i in idx]
                    pred, conf = top[0]
                else:
                    pred, conf, fuente = NO_IDENTIFICADO, 0.0, "-"
            elif p >= thr:
                estado, md_conf, pred, conf, fuente = "persona", p, PERSONA, p, "MegaDetector"
            elif v >= thr:
                estado, md_conf, pred, conf, fuente = "vehiculo", v, VEHICULO, v, "MegaDetector"
            else:
                estado, md_conf = "vacio", max(a, p, v)
                pred, conf, fuente = VACIO, round(1 - md_conf, 3), "MegaDetector"
            con.execute(
                "UPDATE events SET md_estado=?, md_conf=?, pred_especie=?, pred_conf=?, pred_fuente=?, pred_top=? WHERE id=?",
                (estado, md_conf, pred, conf, fuente, json.dumps(top), eid))
            n += 1
    return n


# --------------------------------------------------------------- cambio de modelo
def _crops(rows):
    """Recorte de cada detección: del archivo original si sigue en la PC; si no, la miniatura
    guardada, que es menos precisa. `rows` tiene que venir ordenado por archivo y cuadro."""
    import io

    last_key, last_im = None, None
    for r in rows:
        key = (r["media_id"], r["frame_s"])
        if key != last_key:
            last_key, last_im = key, None
            p = Path(r["path"])
            try:
                if p.is_file() and r["tipo"] == "foto":
                    last_im = open_photo(p)
                elif p.is_file() and r["frame_s"] is not None:
                    with VideoReader(p) as vr:
                        last_im = vr.frame(r["frame_s"])
            except Exception as exc:
                print(f"No se pudo abrir {p}: {exc}", flush=True)
        if last_im is not None:
            yield clf.crop(last_im, (r["x"], r["y"], r["w"], r["h"]))
        else:
            with db.session() as con:
                yield Image.open(io.BytesIO(con.execute("SELECT thumb FROM detections WHERE id=?", (r["id"],)).fetchone()[0]))


def _recompute(event_ids: list[int], cond: str, params: tuple, compute, save: str, progress, msg: str) -> int:
    """Aplica `compute` a los recortes de esos eventos que cumplen `cond` y guarda cada resultado."""
    want = set(event_ids)
    with db.session() as con:
        rows = [r for r in con.execute(
            "SELECT d.id, d.frame_s, d.x, d.y, d.w, d.h, m.id media_id, m.path, m.tipo, m.event_id "
            "FROM detections d JOIN media m ON m.id=d.media_id "
            f"WHERE d.embedding IS NOT NULL AND d.thumb IS NOT NULL AND {cond} ORDER BY m.id, d.frame_s", params)
            if r["event_id"] in want]
    crops = _crops(rows)
    for i in range(0, len(rows), 16):
        if progress:
            progress(i / len(rows), f"{msg}: {i} de {len(rows)} (se hace una sola vez)")
        part = rows[i:i + 16]
        blobs = compute([next(crops) for _ in part])
        with db.session() as con:   # se guarda de a poco: si se corta, sigue desde ahí
            con.executemany(save, [(b, r["id"]) for b, r in zip(blobs, part)])
    return len(rows)


def upgrade_embeddings(event_ids: list[int], progress: Progress | None = None) -> int:
    """Recalcula los vectores hechos con una versión anterior de BioCLIP, sin repetir la detección."""
    return _recompute(event_ids, "length(d.embedding)<>?", (clf.DIM * 2,),
                      lambda ims: [clf.emb_to_blob(e) for e in clf.get_model().embed_images(ims)],
                      "UPDATE detections SET embedding=? WHERE id=?", progress, "Adaptando lo ya procesado a la IA nueva")


def predict_external(event_ids: list[int], model_id: str, progress: Progress | None = None) -> int:
    """Pasa por un modelo agregado los recortes que todavía no vio."""
    model = external.load(model_id, str(external.folder()))
    # el identificador es hexadecimal (lo valida external.available)
    return _recompute(event_ids, "NOT EXISTS (SELECT 1 FROM predicciones p WHERE p.det_id=d.id AND p.modelo=?)", (model_id,),
                      lambda ims: [p.astype(np.float32).tobytes() for p in model.predict(ims)],
                      f"INSERT OR REPLACE INTO predicciones (probs, det_id, modelo) VALUES (?, ?, '{model_id}')",
                      progress, "Reconociendo con el modelo elegido")


# --------------------------------------------------------------- entrenamiento
def retrain() -> dict:
    from . import training

    return training.train()
