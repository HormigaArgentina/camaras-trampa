"""Base de datos SQLite del proyecto (un archivo, fácil de respaldar)."""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import pandas as pd

WORKSPACE = Path(os.environ.get("CT_WORKSPACE", Path(__file__).resolve().parent.parent / "datos_proyecto"))
DB_PATH = WORKSPACE / "camaras_trampa.db"
CACHE_DIR = WORKSPACE / "cache"
LOCAL_MODEL_PATH = WORKSPACE / "modelo_local.pkl"
SPECIES_PATH = WORKSPACE / "especies.csv"   # copia editable de la lista de especies

SCHEMA = """
CREATE TABLE IF NOT EXISTS cameras (
    id TEXT PRIMARY KEY,
    sitio TEXT, lat REAL, lon REAL,
    fecha_inicio TEXT, fecha_fin TEXT,
    notas TEXT
);
CREATE TABLE IF NOT EXISTS media (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    camera_id TEXT NOT NULL,
    path TEXT NOT NULL UNIQUE,
    filename TEXT, tipo TEXT,                 -- foto | video
    size_bytes INTEGER,
    fecha_hora TEXT,                          -- ISO, hora local de la cámara
    fuente_fecha TEXT,                        -- sello | exif | archivo
    temp_c REAL, num_registro INTEGER, texto_sello TEXT,
    md_conf_animal REAL DEFAULT 0, md_conf_persona REAL DEFAULT 0, md_conf_vehiculo REAL DEFAULT 0,
    n_detecciones INTEGER DEFAULT 0,
    video_duracion_s REAL, video_presencia_s REAL,
    video_primera_s REAL, video_ultima_s REAL,
    event_id INTEGER,
    procesado_en TEXT
);
CREATE TABLE IF NOT EXISTS detections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    media_id INTEGER NOT NULL,
    frame_s REAL,                             -- segundo del video (NULL en fotos)
    categoria TEXT, conf REAL,
    x REAL, y REAL, w REAL, h REAL,
    embedding BLOB, thumb BLOB
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    camera_id TEXT NOT NULL,
    inicio TEXT, fin TEXT,
    n_fotos INTEGER, n_videos INTEGER,
    temp_c REAL,
    md_estado TEXT,                           -- animal | persona | vehiculo | vacio
    md_conf REAL,
    pred_especie TEXT, pred_conf REAL, pred_fuente TEXT, pred_top TEXT,
    especie TEXT,                             -- validada por el experto
    n_individuos INTEGER,
    revisado INTEGER DEFAULT 0,
    revisor TEXT, revisado_en TEXT, notas TEXT,
    presencia_s REAL
);
CREATE TABLE IF NOT EXISTS predicciones (    -- lo que dijo un modelo agregado (core/external.py) de cada recorte
    det_id INTEGER NOT NULL, modelo TEXT NOT NULL, probs BLOB NOT NULL, PRIMARY KEY (det_id, modelo)
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE INDEX IF NOT EXISTS ix_media_cam ON media(camera_id, fecha_hora);
CREATE INDEX IF NOT EXISTS ix_det_media ON detections(media_id);
CREATE INDEX IF NOT EXISTS ix_media_event ON media(event_id);
"""

DEFAULT_SETTINGS = {
    "umbral_deteccion": 0.20,     # confianza mínima de MegaDetector para considerar "algo"
    "gap_evento_s": 120,          # segundos máximos entre archivos de un mismo disparo
    "video_fps_muestreo": 1.0,    # cuadros por segundo analizados en los videos
    "intervalo_independencia_min": 60,  # 1 h, como en Sabattini et al. 2026
    "max_recortes_evento": 8,
    "modelo_md": "MDV5A",
    "modelo_especies": "",  # "" = el del programa; si no, el identificador de un modelo agregado
    "md_tam_foto": 960,     # lado mayor (px) con que el detector analiza las fotos (1280 = máxima precisión)
    "md_tam_video": 640,    # ídem para cada cuadro de video (1080p): 4 veces más rápido que 1280
    "video_modo": "inteligente",  # inteligente: el video se mira según lo que mostraron las fotos; completo: siempre todo
}


def connect() -> sqlite3.Connection:
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    from . import cloudsync

    cloudsync.pull_once(WORKSPACE)
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(media)")}
    if "eliminado_en" not in cols:  # migración: archivos borrados para liberar espacio
        con.execute("ALTER TABLE media ADD COLUMN eliminado_en TEXT")
    for col, typ in (("video_paso_s", "REAL"), ("video_analisis", "TEXT")):
        if col not in cols:  # cómo se analizó cada video (modo inteligente)
            con.execute(f"ALTER TABLE media ADD COLUMN {col} {typ}")
    for col, typ in (("huella", "TEXT"), ("mtime", "REAL")):
        if col not in cols:  # para reconocer cada archivo por su contenido (core/archivos.py)
            con.execute(f"ALTER TABLE media ADD COLUMN {col} {typ}")
    # migraciones para el modelo REST (densidad)
    ecols = {r[1] for r in con.execute("PRAGMA table_info(events)")}
    for col, typ in (("area_focal", "INTEGER"), ("permanencia_s", "REAL"), ("censurado", "INTEGER")):
        if col not in ecols:
            con.execute(f"ALTER TABLE events ADD COLUMN {col} {typ}")
    ccols = {r[1] for r in con.execute("PRAGMA table_info(cameras)")}
    if "area_focal_m2" not in ccols:
        con.execute("ALTER TABLE cameras ADD COLUMN area_focal_m2 REAL")
    if "uid" not in ccols:
        _add_uids(con)
    return con


def _add_uids(con: sqlite3.Connection) -> None:
    """Migración: identificador único al azar para cada cámara, evento y archivo, que permite
    compartir registros entre computadoras sin duplicarlos (core/share.py).

    Los registros nuevos lo reciben solos por un trigger, así que el resto del programa no
    tiene que ocuparse. Todo va en una transacción: si se corta la luz, no queda a medias."""
    con.commit()
    con.execute("BEGIN IMMEDIATE")
    try:
        if "uid" not in {r[1] for r in con.execute("PRAGMA table_info(cameras)")}:  # otro proceso llegó antes
            for t, key in (("cameras", "id"), ("events", "id"), ("media", "id")):
                con.execute(f"ALTER TABLE {t} ADD COLUMN uid TEXT")
                con.execute(f"UPDATE {t} SET uid=lower(hex(randomblob(16)))")
                con.execute(f"CREATE UNIQUE INDEX ux_{t}_uid ON {t}(uid)")
                con.execute(f"CREATE TRIGGER tr_{t}_uid AFTER INSERT ON {t} WHEN NEW.uid IS NULL BEGIN "
                            f"UPDATE {t} SET uid=lower(hex(randomblob(16))) WHERE {key}=NEW.{key}; END")
            # quién compartió el registro (NULL = procesado en esta computadora)
            con.execute("ALTER TABLE cameras ADD COLUMN origen TEXT")
            con.execute("ALTER TABLE events ADD COLUMN origen TEXT")
            # otros identificadores de la misma cámara (cámaras unidas)
            con.execute("CREATE TABLE camera_alias (uid TEXT PRIMARY KEY, camera_uid TEXT NOT NULL)")
        con.commit()
    except BaseException:
        con.rollback()
        raise


@contextmanager
def session():
    con = connect()
    try:
        yield con
        con.commit()
    finally:
        con.close()


def get_settings() -> dict:
    s = dict(DEFAULT_SETTINGS)
    with session() as con:
        for r in con.execute("SELECT key, value FROM settings"):
            s[r["key"]] = json.loads(r["value"])
    return s


def set_setting(key: str, value) -> None:
    with session() as con:
        con.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, json.dumps(value)))


def df(query: str, params=()) -> pd.DataFrame:
    with session() as con:
        return pd.read_sql_query(query, con, params=params)


def upsert_camera(cid, sitio="", lat=None, lon=None, fecha_inicio=None, fecha_fin=None, notas=""):
    with session() as con:
        con.execute(
            """INSERT INTO cameras (id, sitio, lat, lon, fecha_inicio, fecha_fin, notas)
               VALUES (?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET sitio=excluded.sitio, lat=excluded.lat, lon=excluded.lon,
               fecha_inicio=excluded.fecha_inicio, fecha_fin=excluded.fecha_fin, notas=excluded.notas""",
            (cid, sitio, lat, lon, fecha_inicio, fecha_fin, notas),
        )
