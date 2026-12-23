"""Entrenamiento con fotos propias y archivos de aprendizaje para compartir.

Las fotos ya identificadas (código en el nombre o una carpeta por especie) se convierten en *ejemplos*: el vector
de BioCLIP de cada animal recortado más su especie. Los ejemplos se guardan en
`entrenamiento.db`, aparte de los registros de las cámaras, así que no entran en los análisis.

Un *archivo de aprendizaje* es un .zip con ejemplos y sin fotos, nombres de archivo, fechas
ni lugares. Sólo contiene CSV, JSON y una matriz numérica: abrir uno ajeno no ejecuta código.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import sqlite3
import threading
import time
import unicodedata
import zipfile
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from . import classifier as clf
from . import db
from .media import PHOTO_EXT, exif_datetime, open_photo
from .species import SPECIAL

COMUN = "Modelo común"    # `aporte` del archivo que mantiene el repositorio público
COMUN_URL = "https://raw.githubusercontent.com/HormigaArgentina/camaras-trampa/main/modelo/aprendizaje_comun.zip"
PROPIO = ""              # valor de `aporte` para los ejemplos cargados en esta PC
FORMATO = "camaras-trampa-aprendizaje"
FORMATO_VERSION = 1
MAX_EJEMPLOS = 500_000   # límites al importar un archivo ajeno
MAX_BYTES = 1_200_000_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS fotos (
    id TEXT PRIMARY KEY,              -- huella del contenido: la misma foto nunca se cuenta dos veces
    especie TEXT NOT NULL,            -- nombre científico
    grupo TEXT NOT NULL,              -- fotos tomadas juntas: se evalúan siempre en el mismo bloque
    aporte TEXT NOT NULL DEFAULT '',  -- '' = de esta PC; si no, el aporte importado
    n_recortes INTEGER NOT NULL,      -- 0 = no se encontró un animal en la foto
    agregado TEXT
);
CREATE TABLE IF NOT EXISTS recortes (foto_id TEXT NOT NULL, embedding BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS ix_recortes_foto ON recortes(foto_id);
"""


@contextmanager
def session():
    db.WORKSPACE.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db.WORKSPACE / "entrenamiento.db", timeout=30)
    con.row_factory = sqlite3.Row
    try:
        con.executescript(SCHEMA)
        yield con
        con.commit()
    finally:
        con.close()


# --------------------------------------------------------------- carpetas y especies
SIN_CODIGO = "(sin código en el nombre)"


def photo_code(name: str) -> str | None:
    """Código de especie al final del nombre: tres letras del género y tres del epíteto.
    CT4_20221110_0047_Lycgim.JPG -> Lycgim. Con dos especies devuelve "Axiaxi + Mazgou"."""
    stem = re.sub(r"[ _-]*(\(\d+\)|\d{1,3})$", "", Path(name).stem)   # "_2" o " (1)" de fotos repetidas
    codes = []
    for tok in reversed(re.split(r"[ _-]+", stem)[1:]):
        if not re.fullmatch(r"[A-Za-z]{6}", tok):
            break
        codes.insert(0, tok.capitalize())
    return " + ".join(codes) or None


def list_photos(folder: str | Path, by: str | None = None) -> tuple[str, dict[str, list[Path]]]:
    """Fotos agrupadas por especie según el código del nombre (`by="nombre"`) o la primera
    subcarpeta (`by="carpeta"`). Sin `by`, usa el nombre si al menos la mitad tiene código."""
    root = Path(folder)
    files = sorted(p for p in root.rglob("*")
                   if p.suffix.lower() in PHOTO_EXT and not p.name.startswith("._") and p.is_file())
    if by is None:
        by = "nombre" if files and 2 * sum(photo_code(f.name) is not None for f in files) >= len(files) else "carpeta"
    out: dict[str, list[Path]] = {}
    for f in files:
        parts = f.relative_to(root).parts
        if by == "nombre":
            out.setdefault(photo_code(f.name) or SIN_CODIGO, []).append(f)
        elif len(parts) > 1:
            out.setdefault(parts[0], []).append(f)
    return by, dict(sorted(out.items()))


def suggest_code(code: str, names) -> tuple[str | None, bool]:
    """(especie, segura) para un código. Si difiere en una sola letra de una única especie
    (Lycgim / Lycgym) la propone como no segura, para que la confirme una persona."""
    codes: dict[str, set[str]] = {}
    for n in names:
        w = n.split()
        if len(w) >= 2:
            codes.setdefault((w[0][:3] + w[1][:3]).lower(), set()).add(n)
    c = code.lower()
    if c in codes:
        return (next(iter(codes[c])), True) if len(codes[c]) == 1 else (None, False)
    near = {n for k, v in codes.items() if len(k) == len(c) and sum(a != b for a, b in zip(k, c)) == 1 for n in v}
    return (near.pop(), False) if len(near) == 1 else (None, False)


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    words = re.sub(r"[^a-z]+", " ", s).split()
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words)


def suggest_species(name: str, species_df) -> str | None:
    """Especie que corresponde al nombre de una carpeta, o None si no es claro."""
    n = _norm(name)
    if not n or n in {_norm(s) for s in SPECIAL}:
        return None
    for col in ("cientifico", "comun"):
        for sci, value in zip(species_df["cientifico"], species_df[col]):
            if _norm(value) == n:
                return sci
    # "Lycalopex gymnocercus - zorro gris": el nombre científico aparece entero
    hits = [s for s in species_df["cientifico"] if " " in s and _norm(s) in n]
    if len(hits) == 1:
        return hits[0]
    if is_scientific(name):   # especie de otro lugar, que no está en la lista
        return name.strip()
    return None


def is_scientific(name: str) -> bool:
    return re.fullmatch(r"[A-Z][a-z]{2,} [a-z]{3,}( [a-z]{3,})?", name.strip()) is not None


def file_id(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def name_datetime(name: str) -> datetime | None:
    """Fecha y hora escritas en el nombre: CT4_20221110_0047_Lycgim.JPG"""
    m = re.search(r"(?<!\d)(\d{8})[_-](\d{4})(?!\d)", name)
    try:
        return datetime.strptime("".join(m.groups()), "%Y%m%d%H%M") if m else None
    except ValueError:
        return None


def burst_groups(files: list[Path], gap_min: int = 30) -> list[list[Path]]:
    """Junta las fotos de una misma carpeta tomadas con menos de `gap_min` minutos de diferencia.
    Sin fecha en la foto, junta de a 10 en orden de nombre. Sirve para no medir el acierto
    con una foto casi igual a otra que se usó para aprender."""
    by_dir: dict[Path, list[Path]] = {}
    for f in files:
        by_dir.setdefault(f.parent, []).append(f)
    groups = []
    for fs in by_dir.values():
        dated, undated = [], []
        for f in fs:
            t = exif_datetime(f) or name_datetime(f.name)
            if t is None:
                undated.append(f)
            else:
                dated.append((t, f))
        last = None
        for t, f in sorted(dated):
            if last is None or t - last > timedelta(minutes=gap_min):
                groups.append([])
            groups[-1].append(f)
            last = t
        groups += [undated[i:i + 10] for i in range(0, len(undated), 10)]
    return groups


# --------------------------------------------------------------- aprender de las fotos
def add_photo(path: Path, fid: str, especie: str, grupo: str, settings: dict) -> int:
    from .detector import detect

    im = open_photo(path)
    thr = float(settings["umbral_deteccion"])
    dets = [d for d in detect(im, settings["modelo_md"], image_size=settings.get("md_tam_foto"))
            if d["categoria"] == "animal" and d["conf"] >= thr]
    dets.sort(key=lambda d: -d["conf"])
    crops = [clf.crop(im, d["bbox"]) for d in dets[:3]]
    embs = clf.get_model().embed_images(crops) if crops else []
    with session() as con:
        con.execute("INSERT INTO fotos VALUES (?,?,?,?,?,?)",
                    (fid, especie, grupo, PROPIO, len(crops), datetime.now().isoformat(timespec="seconds")))
        con.executemany("INSERT INTO recortes VALUES (?,?)", [(fid, clf.emb_to_blob(e)) for e in embs])
    return len(crops)


def learn_folder(folder: str | Path, mapping: dict[str, str], progress=None, stop=None, by: str | None = None) -> dict:
    """Aprende de una carpeta de fotos ya identificadas. `mapping`: código o subcarpeta -> nombre científico.
    Se puede cortar y retomar: las fotos ya vistas se saltean."""
    progress = progress or (lambda f, m: None)
    progress(0.0, "Leyendo las fechas de las fotos…")
    plan = [(sp, g) for name, files in list_photos(folder, by)[1].items() if (sp := mapping.get(name))
            for g in burst_groups(files)]
    total = sum(len(g) for _, g in plan)
    r = {"total": total, "nuevas": 0, "repetidas": 0, "corregidas": 0, "sin_animal": 0, "errores": [], "detenido": False}
    settings = db.get_settings()
    if total:
        from .detector import get_detector

        progress(0.0, "Cargando los modelos de IA (la primera vez se descargan ~2 GB)…")
        get_detector(settings["modelo_md"])
        clf.get_model()
    t0, i = time.perf_counter(), 0
    for sp, files in plan:
        grupo = None
        for f in files:
            if stop and stop():
                r["detenido"] = True
                return r
            eta = f" · faltan unos {timedelta(seconds=int((time.perf_counter() - t0) / i * (total - i)))}" if i > 4 else ""
            progress(i / total, f"{i + 1} de {total}{eta}")
            i += 1
            try:
                fid = file_id(f)
                with session() as con:
                    old = con.execute("SELECT especie, grupo, aporte FROM fotos WHERE id=?", (fid,)).fetchone()
                    if old and old["aporte"] == PROPIO and old["especie"] != sp:
                        con.execute("UPDATE fotos SET especie=? WHERE id=?", (sp, fid))
                        r["corregidas"] += 1
                grupo = grupo or (old["grupo"] if old else fid[:16])
                if old:
                    r["repetidas"] += 1
                    continue
                n = add_photo(f, fid, sp, grupo, settings)
                r["nuevas"] += 1
                r["sin_animal"] += n == 0
            except Exception as exc:   # una foto dañada no debe frenar todo
                r["errores"].append(f"{f.name}: {exc}")
    return r


# --------------------------------------------------------------- ejemplos disponibles
def summary():
    """Fotos con animal por especie y por aporte."""
    import pandas as pd

    with session() as con:
        return pd.read_sql_query("SELECT aporte, especie, COUNT(*) fotos, SUM(n_recortes) recortes FROM fotos "
                                 "WHERE n_recortes>0 GROUP BY aporte, especie ORDER BY aporte, fotos DESC", con)


def delete_contribution(aporte: str) -> int:
    with session() as con:
        con.execute("DELETE FROM recortes WHERE foto_id IN (SELECT id FROM fotos WHERE aporte=?)", (aporte,))
        return con.execute("DELETE FROM fotos WHERE aporte=?", (aporte,)).rowcount


def _photo_examples(only_own: bool = False) -> list[tuple]:
    """(foto, especie, grupo, embedding) de cada recorte."""
    with session() as con:
        return [tuple(r) for r in con.execute(
            "SELECT f.id, f.especie, f.grupo, r.embedding FROM recortes r JOIN fotos f ON f.id=r.foto_id"
            + (" WHERE f.aporte=''" if only_own else "") + " ORDER BY f.id, r.rowid")]


def _event_examples(only_expert: bool = False) -> list[tuple]:
    """Ejemplos de los eventos revisados. `only_expert` deja afuera los aceptados en bloque."""
    q = """SELECT e.id eid, e.especie, d.embedding FROM detections d JOIN media m ON m.id=d.media_id
           JOIN events e ON e.id=m.event_id
           WHERE e.revisado=1 AND length(d.embedding)=? AND e.especie IS NOT NULL"""
    if only_expert:
        q += " AND COALESCE(e.revisor,'') NOT LIKE '%(bloque)%'"
    events: dict[int, tuple[str, list[bytes]]] = {}
    with db.session() as con:
        for r in con.execute(q + " ORDER BY e.id, d.id", (clf.DIM * 2,)):
            if r["especie"] not in SPECIAL:
                events.setdefault(r["eid"], (r["especie"], []))[1].append(r["embedding"])
    out = []
    for sp, blobs in events.values():
        # identificador que depende sólo del contenido: igual en cualquier PC
        uid = hashlib.sha256(b"evento" + b"".join(sorted(blobs))).hexdigest()
        out += [(uid, sp, uid[:16], b) for b in blobs]
    return out


def gather(only_own: bool = False, only_expert: bool = False) -> list[tuple]:
    """Todos los ejemplos sin repetir. Si un recorte está dos veces vale el de Revisar,
    que es donde el experto pudo haberlo corregido."""
    from .species import canonical, load_species

    listed = load_species()["cientifico"].tolist()
    names: dict[str, str] = {}
    seen, out = set(), []
    for fid, sp, grupo, blob in _event_examples(only_expert) + _photo_examples(only_own):
        if blob not in seen:
            seen.add(blob)
            if sp not in names:
                names[sp] = canonical(sp, listed)
            out.append((fid, names[sp], grupo, blob))
    return out


def _upgrade_reviewed(progress=None) -> None:
    from .pipeline import upgrade_embeddings

    with db.session() as con:
        ids = [r[0] for r in con.execute("SELECT id FROM events WHERE revisado=1")]
    upgrade_embeddings(ids, progress)


def train(progress=None) -> dict:
    """Entrena con las revisiones, las fotos propias y los aportes importados, y vuelve a
    proponer especie en los eventos pendientes."""
    from . import cloudsync
    from .pipeline import classify_events
    from .species import load_species

    _upgrade_reviewed(progress)
    if progress:
        progress(1.0, "Entrenando y midiendo el acierto…")
    ex = gather()
    if not ex:
        return {"n_recortes": 0, "clases": {}}
    model, metrics = clf.train_local(np.stack([clf.blob_to_emb(e[3]) for e in ex]), [e[1] for e in ex],
                                     [e[2] for e in ex], [e[0] for e in ex], load_species())
    if model.ready:
        model.save(db.LOCAL_MODEL_PATH)
        metrics["reclasificados"] = classify_events(None, only_unreviewed=True, progress=progress)
        cloudsync.push_db(db.WORKSPACE, force=True)
    return metrics


# --------------------------------------------------------------- archivo de aprendizaje
def export_package(autor: str, include_imported: bool = False) -> tuple[bytes, dict]:
    """Arma el archivo para compartir. Sólo lleva lo confirmado por una persona."""
    _upgrade_reviewed()
    ex = gather(only_own=not include_imported, only_expert=True)
    if not ex:
        raise ValueError("Todavía no hay ejemplos para compartir.")
    info = {"formato": FORMATO, "version": FORMATO_VERSION, "modelo_base": clf.BIOCLIP_ID,
            "autor": autor.strip(), "creado": datetime.now().isoformat(timespec="seconds"),
            "fotos": len({e[0] for e in ex}), "recortes": len(ex), "especies": len({e[1] for e in ex})}
    rows = io.StringIO()
    w = csv.writer(rows, lineterminator="\n")
    w.writerow(["foto", "especie", "grupo"])
    w.writerows(e[:3] for e in ex)
    mat = io.BytesIO()
    np.save(mat, np.stack([np.frombuffer(e[3], np.float16) for e in ex]), allow_pickle=False)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("info.json", json.dumps(info, ensure_ascii=False, indent=1))
        z.writestr("ejemplos.csv", rows.getvalue())
        z.writestr("vectores.npy", mat.getvalue())
    return buf.getvalue(), info


def read_package(data: bytes) -> tuple[dict, list[list[str]], np.ndarray]:
    """Lee y valida un archivo de aprendizaje; ValueError con un mensaje claro si no sirve."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(z.getinfo(n).file_size for n in ("info.json", "ejemplos.csv", "vectores.npy")) > MAX_BYTES:
                raise ValueError("El archivo es demasiado grande.")
            info = json.loads(z.read("info.json"))
            rows = list(csv.reader(io.StringIO(z.read("ejemplos.csv").decode("utf-8"))))
            X = np.load(io.BytesIO(z.read("vectores.npy")), allow_pickle=False)
    except (zipfile.BadZipFile, KeyError, UnicodeDecodeError, json.JSONDecodeError, csv.Error, EOFError) as exc:
        raise ValueError("No es un archivo de aprendizaje de este programa.") from exc
    if not isinstance(info, dict) or info.get("formato") != FORMATO:
        raise ValueError("No es un archivo de aprendizaje de este programa.")
    if info.get("version") != FORMATO_VERSION:
        raise ValueError("El archivo es de otra versión del programa. Actualizá el programa y volvé a probar.")
    if info.get("modelo_base") != clf.BIOCLIP_ID:
        raise ValueError(f"El archivo se hizo con otra versión de la IA ({info.get('modelo_base')}) y no se puede combinar.")
    header, rows = (rows[0] if rows else []), rows[1:]
    ok = (header == ["foto", "especie", "grupo"] and 0 < len(rows) <= MAX_EJEMPLOS
          and X.dtype == np.float16 and X.shape == (len(rows), clf.DIM)
          and all(len(r) == 3 and re.fullmatch(r"[0-9a-f]{64}", r[0]) and re.fullmatch(r"[0-9a-f]{16}", r[2])
                  and 0 < len(r[1].strip()) <= 100 and r[1] not in SPECIAL for r in rows))
    if not ok or not np.isfinite(X).all() or np.abs(np.linalg.norm(X.astype(np.float32), axis=1) - 1).max() > 0.05:
        raise ValueError("El archivo está dañado o incompleto.")
    return info, rows, X


def import_package(data: bytes, aporte: str | None = None) -> dict:
    """Suma los ejemplos de otra persona. Las fotos que ya estaban no se duplican ni se pisan.
    Con `aporte` reemplaza lo que hubiera con ese nombre."""
    info, rows, X = read_package(data)
    if aporte is None:
        autor = str(info.get("autor") or "Sin nombre")[:60]
        aporte = f"{autor} · {str(info.get('creado'))[:10]} · {hashlib.sha256(data).hexdigest()[:6]}"
    else:
        delete_contribution(aporte)
    photos: dict[str, tuple[str, str, list[bytes]]] = {}
    for (fid, sp, grupo), x in zip(rows, X):
        photos.setdefault(fid, (sp.strip(), grupo, []))[2].append(x.tobytes())
    known = {e[0]: e[1] for e in _event_examples()}
    r = {"aporte": aporte, "nuevas": 0, "repetidas": 0, "en_desacuerdo": 0}
    now = datetime.now().isoformat(timespec="seconds")
    with session() as con:
        known.update((x["id"], x["especie"]) for x in con.execute("SELECT id, especie FROM fotos"))
        for fid, (sp, grupo, blobs) in photos.items():
            if fid in known:
                r["repetidas"] += 1
                r["en_desacuerdo"] += known[fid] != sp
                continue
            con.execute("INSERT INTO fotos VALUES (?,?,?,?,?,?)", (fid, sp, grupo, aporte, len(blobs), now))
            con.executemany("INSERT INTO recortes VALUES (?,?)", [(fid, b) for b in blobs])
            r["nuevas"] += 1
    return r


def update_common() -> dict:
    """Baja el modelo común del repositorio público y reemplaza la copia anterior."""
    import urllib.error
    import urllib.request

    try:
        with urllib.request.urlopen(COMUN_URL, timeout=60) as r:
            data = r.read(MAX_BYTES)
    except urllib.error.HTTPError as exc:
        raise ValueError("Todavía no hay un modelo común publicado." if exc.code == 404
                         else f"GitHub respondió con un error ({exc.code}). Probá más tarde.") from exc
    except OSError as exc:
        raise ValueError("No se pudo conectar con GitHub. Revisá la conexión a internet.") from exc
    return import_package(data, COMUN)


# --------------------------------------------------------------- en segundo plano
_state = {"running": False, "stop": False, "frac": 0.0, "msg": "", "result": None, "error": None}
_lock = threading.Lock()


def status() -> dict:
    with _lock:
        return dict(_state)


def request_stop() -> None:
    with _lock:
        _state["stop"] = True


def start(folder: str | Path | None, mapping: dict[str, str] | None = None, by: str | None = None) -> bool:
    """Aprende de `folder` (si se indica) y entrena. False si ya hay un entrenamiento en marcha."""
    def task(prog):
        res = {"fotos": learn_folder(folder, mapping or {}, prog, lambda: _state["stop"], by) if folder else None}
        if not (res["fotos"] or {}).get("detenido"):
            res["metricas"] = train(prog)
        return res

    return run_task(task)


def run_task(task) -> bool:
    """Corre `task(progress)` en segundo plano. Hay un solo lugar para esto: dos tareas a la vez
    escribirían las mismas propuestas. False si ya hay una en marcha."""
    with _lock:
        if _state["running"]:
            return False
        _state.update(running=True, stop=False, frac=0.0, msg="Iniciando…", result=None, error=None)

    def prog(f, msg):
        with _lock:
            _state.update(frac=min(1.0, f), msg=msg)

    def run():
        try:
            res = task(prog)
            with _lock:
                _state["result"] = res
        except Exception as exc:
            import traceback

            print(traceback.format_exc(), flush=True)
            with _lock:
                _state["error"] = str(exc)
        finally:
            with _lock:
                _state["running"] = False

    threading.Thread(target=run, daemon=True, name="entrenamiento").start()
    return True
