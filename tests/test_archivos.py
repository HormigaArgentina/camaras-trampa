"""Cada archivo se reconoce por su contenido, no por su nombre ni su ubicación (sin modelos de IA)."""
import os
import shutil
from datetime import datetime, timedelta

import pytest
from PIL import Image

from core import archivos, classifier, db, detector, pipeline

T0 = datetime(2026, 12, 7, 2, 25, 29)


@pytest.fixture(autouse=True)
def base(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    for k, v in {"WORKSPACE": ws, "DB_PATH": ws / "t.db", "CACHE_DIR": ws / "cache", "SPECIES_PATH": ws / "especies.csv",
                 "LOCAL_MODEL_PATH": ws / "modelo.pkl"}.items():
        monkeypatch.setattr(db, k, v)
    monkeypatch.setattr(pipeline, "detect", lambda *a, **k: [])
    monkeypatch.setattr(pipeline, "read_stamp", lambda im: None)
    monkeypatch.setattr("core.watermark.read_stamp", lambda im: None)
    monkeypatch.setattr(detector, "get_detector", lambda *a: None)
    monkeypatch.setattr(classifier, "get_model", lambda: None)


def tarjeta(folder, semilla, dia=0, n=3):
    """Fotos con los nombres de siempre. Son BMP con extensión .jpg: distinto contenido, igual tamaño."""
    folder.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        p = folder / f"DSCF{i:04d}.JPG"
        Image.new("RGB", (40, 30), (semilla, i, 0)).save(p, "BMP")
        t = (T0 + timedelta(days=dia, hours=i)).timestamp()
        os.utime(p, (t, t))
    return folder


def medias():
    return db.df("SELECT * FROM media ORDER BY id")


def como_antes():
    """Deja la base como la dejaba la versión anterior."""
    with db.session() as con:
        con.execute("UPDATE media SET huella=NULL, mtime=NULL")


def test_huella_igual_a_la_de_dropbox(tmp_path):
    import hashlib

    data = os.urandom((4 << 20) + 10)
    (tmp_path / "a").write_bytes(data)
    bloques = hashlib.sha256(data[:4 << 20]).digest() + hashlib.sha256(data[4 << 20:]).digest()
    assert archivos.huella(tmp_path / "a") == hashlib.sha256(bloques).hexdigest()


@pytest.mark.parametrize("anterior", [False, True])
def test_otra_tarjeta_en_la_misma_ubicacion(tmp_path, anterior):
    sd = tarjeta(tmp_path / "sd", 1)
    assert pipeline.process_folder(sd, "CAM01")["nuevos"] == 3
    if anterior:
        como_antes()
    antes = medias()
    shutil.rmtree(sd)
    tarjeta(sd, 2, dia=20)
    r = pipeline.process_folder(sd, "CAM01")
    assert (r["nuevos"], r["ya_procesados"], r["errores"]) == (3, 0, [])
    m = medias()
    assert len(m) == 6 and list(m["fecha_hora"][:3]) == list(antes["fecha_hora"])
    assert m["path"][:3].str.startswith(archivos.REEMPLAZADO).all() and m["path"][3] == str(sd / "DSCF0000.JPG")
    # la primera tarjeta, copiada después a la PC: se reconoce y vuelve a apuntar a su archivo
    pc = tarjeta(tmp_path / "pc", 1)
    r = pipeline.process_folder(pc, "CAM01")
    assert r["nuevos"] == (3 if anterior else 0)   # sin huella guardada y ya sin el archivo no hay con qué compararla
    if not anterior:
        assert medias()["path"][0] == str(pc / "DSCF0000.JPG")


@pytest.mark.parametrize("anterior", [False, True])
def test_carpeta_movida_no_duplica(tmp_path, anterior):
    a = tarjeta(tmp_path / "a", 1)
    pipeline.process_folder(a, "CAM01")
    with db.session() as con:
        con.execute("UPDATE events SET revisado=1, especie='Axis axis'")
    if anterior:
        como_antes()
    ev = db.df("SELECT * FROM events")
    b = tmp_path / "b"
    shutil.move(a, b)
    r = pipeline.process_folder(b, "CAM01")
    assert (r["nuevos"], r["ya_procesados"]) == (0, 3)
    assert db.df("SELECT * FROM events").equals(ev)
    assert list(medias()["path"]) == [str(b / f"DSCF{i:04d}.JPG") for i in range(3)]
    assert medias()["huella"].notna().all()
    assert pipeline.process_folder(b, "CAM01")["ya_procesados"] == 3


def test_base_anterior_en_su_lugar_no_se_toca(tmp_path):
    a = tarjeta(tmp_path / "a", 1)
    pipeline.process_folder(a, "CAM01")
    como_antes()
    antes = medias()
    assert pipeline.process_folder(a, "CAM01")["ya_procesados"] == 3
    assert medias().equals(antes)


def test_copias_y_camara_equivocada(tmp_path):
    a = tarjeta(tmp_path / "a", 1)
    tarjeta(a / "copia", 1)
    r = pipeline.process_folder(a, "CAM01")
    assert (r["nuevos"], r["ya_procesados"]) == (3, 3)
    r = pipeline.process_folder(tarjeta(tmp_path / "c", 1), "CAM02")
    assert r["nuevos"] == 0 and r["en_otra_camara"] == {"CAM01": 3}
    assert all(archivos.Path(p).parent != tmp_path / "c" for p in medias()["path"])   # el original sigue en su lugar
