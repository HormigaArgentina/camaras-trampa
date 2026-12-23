"""Pruebas del entrenamiento y de los archivos de aprendizaje (sin modelos de IA)."""
import io
import json
import urllib.error
import zipfile
from datetime import datetime

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from core import classifier as clf
from core import db, training
from core.species import DEFAULT_CSV, add_species, canonical, load_species, missing_species


@pytest.fixture
def ws(tmp_path, monkeypatch):
    """Carpeta de trabajo vacía; `ws("otra")` cambia a la de otra persona."""
    def use(name):
        w = tmp_path / name
        for attr, f in (("WORKSPACE", ""), ("DB_PATH", "camaras_trampa.db"), ("CACHE_DIR", "cache"),
                        ("LOCAL_MODEL_PATH", "modelo_local.pkl"), ("SPECIES_PATH", "especies.csv")):
            monkeypatch.setattr(db, attr, w / f)
    use("ana")
    monkeypatch.setattr(clf, "zero_shot_probs", lambda X, sp: np.full((len(X), len(sp)), 1 / len(sp)))
    return use


def vec(axis, rng):
    v = rng.normal(0, 0.02, clf.DIM)
    v[axis] += 1
    return (v / np.linalg.norm(v)).astype(np.float32)


def add(con, k, especie, axis, rng):
    fid = f"{k:064x}"
    con.execute("INSERT INTO fotos VALUES (?,?,?,?,1,'')", (fid, especie, f"{k // 2:016x}", training.PROPIO))
    con.execute("INSERT INTO recortes VALUES (?,?)", (fid, clf.emb_to_blob(vec(axis, rng))))


def fill(start, spp, n=12):
    rng = np.random.default_rng(start)
    with training.session() as con:
        for i in range(n * len(spp)):
            add(con, start + i, spp[i % len(spp)], i % len(spp), rng)


def test_nombres_de_carpeta():
    sp = load_species(DEFAULT_CSV)
    assert training.suggest_species("Carpinchos", sp) == "Hydrochoerus hydrochaeris"
    assert training.suggest_species("puma concolor", sp) == "Puma concolor"
    assert training.suggest_species("Lycalopex gymnocercus - zorro gris", sp) == "Lycalopex gymnocercus"
    assert training.suggest_species("Tapirus terrestris", sp) == "Tapirus terrestris"   # no está en la lista
    assert training.suggest_species("Vacío", sp) is None
    assert training.suggest_species("zorros", sp) is None                               # ambiguo


def test_especie_en_el_nombre(tmp_path):
    names = load_species(DEFAULT_CSV)["cientifico"].tolist()
    assert training.photo_code("CT4_20221110_0047_Lycgim.JPG") == "Lycgim"
    assert training.photo_code("CT4_20221110_0047_axiaxi (2).JPG") == "Axiaxi"
    assert training.photo_code("CT4_20221110_0047_Axiaxi_Mazgou.JPG") == "Axiaxi + Mazgou"
    assert training.photo_code("DSCF0017.JPG") is None and training.photo_code("CT4_20221110_0047.JPG") is None
    assert training.suggest_code("Axiaxi", names) == ("Axis axis", True)
    assert training.suggest_code("Lycgim", names) == ("Lycalopex gymnocercus", False)   # a confirmar
    assert training.suggest_code("Axiaxi + Mazgou", names) == (None, False)
    assert training.suggest_code("Xxxyyy", names) == (None, False)
    assert training.name_datetime("CT4_20221110_0047_Lycgim.JPG") == datetime(2022, 11, 10, 0, 47)
    for n in ("CT4_20221110_0047_Lycgim.JPG", "CT4_20221110_0050_Lycgim.JPG", "CT4_20221110_0900_Lycgim.JPG", "IMG_1.JPG"):
        Image.new("RGB", (9, 9)).save(tmp_path / n)
    by, found = training.list_photos(tmp_path)
    assert by == "nombre" and {k: len(v) for k, v in found.items()} == {"Lycgim": 3, training.SIN_CODIGO: 1}
    assert [len(g) for g in training.burst_groups(found["Lycgim"])] == [2, 1]


def test_aprender_de_carpeta(ws, tmp_path, monkeypatch):
    root = tmp_path / "fotos"
    for i, name in enumerate(["Carpincho", "Puma", "Varios"]):
        (root / name / "CAM1").mkdir(parents=True)
        for k in range(3):
            Image.new("RGB", (40, 30), (i * 50, k * 50, 9)).save(root / name / "CAM1" / f"{k}.png")
    (root / "Puma" / "rota.jpg").write_bytes(b"no es una foto")
    calls = []

    def fake(path, fid, especie, grupo, settings):
        with Image.open(path):
            calls.append(path)
        with training.session() as con:
            con.execute("INSERT INTO fotos VALUES (?,?,?,'',1,'')", (fid, especie, grupo))
        return 1

    monkeypatch.setattr(training, "add_photo", fake)
    monkeypatch.setattr(clf, "get_model", lambda: None)
    monkeypatch.setattr("core.detector.get_detector", lambda m: None)
    mapping = {"Carpincho": "Hydrochoerus hydrochaeris", "Puma": "Puma concolor"}
    r = training.learn_folder(root, mapping)
    assert (r["nuevas"], r["repetidas"], len(r["errores"])) == (6, 0, 1)
    assert not any("Varios" in str(p) for p in calls)
    # al retomar no repite el trabajo, y una carpeta reasignada corrige la especie
    r = training.learn_folder(root, {**mapping, "Puma": "Puma yagouaroundi"})
    assert (r["nuevas"], r["repetidas"], r["corregidas"]) == (0, 6, 3)


def test_entrenar_y_medir(ws):
    fill(1, ["Puma concolor", "Axis axis", "Tapirus terrestris"])
    m = training.train()
    assert m["n_fotos"] == 36
    assert m["exactitud_cv"] > 0.95 > 0.5 > m["exactitud_base"]
    assert {r["especie"] for r in m["por_especie"]} == {"Puma concolor", "Axis axis", "Tapirus terrestris"}
    assert clf.LocalModel.load(db.LOCAL_MODEL_PATH).ready


def test_especie_sin_ejemplos_se_puede_proponer():
    seen = np.array([True, True, False])
    p = clf.combine(np.array([0.0, 0.0, 1.0]), np.array([0.4, 0.6, 0.0]), seen, 100_000)
    assert p.argmax() == 2 and p.sum() == pytest.approx(1)
    p = clf.combine(np.array([0.3, 0.3, 0.4]), np.array([0.05, 0.95, 0.0]), seen, 100_000)
    assert p.argmax() == 1


def test_compartir_entre_dos_personas(ws):
    fill(1, ["Puma concolor", "Axis axis"])
    data, info = training.export_package("Ana")
    assert info["fotos"] == 24
    ws("beto")
    fill(20, ["Sus scrofa", "Puma concolor"])     # 5 fotos en común (20 a 24)
    r = training.import_package(data)
    assert (r["nuevas"], r["repetidas"]) == (19, 5) and r["en_desacuerdo"] > 0
    assert training.import_package(data)["nuevas"] == 0
    assert training.export_package("Beto")[1]["fotos"] == 24                          # sólo lo suyo
    assert training.export_package("Beto", include_imported=True)[1]["fotos"] == 43   # archivo común
    assert training.delete_contribution(r["aporte"]) == 19
    assert len(training.gather()) == 24


def test_modelo_comun(ws, monkeypatch):
    fill(1, ["Puma concolor", "Axis axis"])
    v1 = training.export_package("Todos")[0]
    fill(100, ["Sus scrofa"])
    v2 = training.export_package("Todos")[0]
    ws("beto")
    for data, n in ((v1, 24), (v2, 36)):   # la versión nueva reemplaza a la anterior
        monkeypatch.setattr("urllib.request.urlopen", lambda *a, data=data, **k: io.BytesIO(data))
        training.update_common()
        s = training.summary()
        assert set(s["aporte"]) == {training.COMUN} and s["fotos"].sum() == n

    def falla(*a, **k):
        raise urllib.error.HTTPError(training.COMUN_URL, 404, "", {}, None)

    monkeypatch.setattr("urllib.request.urlopen", falla)
    with pytest.raises(ValueError, match="Todavía no hay"):
        training.update_common()
    assert training.summary()["fotos"].sum() == 36


def test_el_archivo_no_lleva_datos_de_las_fotos(ws):
    fill(1, ["Puma concolor", "Axis axis"])
    data, _ = training.export_package("Ana")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert sorted(z.namelist()) == ["ejemplos.csv", "info.json", "vectores.npy"]
        assert z.read("ejemplos.csv").decode().splitlines()[0] == "foto,especie,grupo"


def _repack(data, **changes):
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as z, zipfile.ZipFile(out, "w") as w:
        for n in z.namelist():
            w.writestr(n, changes.get(n.split(".")[0], z.read(n)))
    return out.getvalue()


def test_rechaza_archivos_malos(ws):
    fill(1, ["Puma concolor", "Axis axis"])
    data, info = training.export_package("Ana")
    peligroso = io.BytesIO()
    np.save(peligroso, np.array([{"x": 1}], dtype=object), allow_pickle=True)
    bad = [b"hola", data[:200],
           _repack(data, info=json.dumps({**info, "modelo_base": "otro"})),
           _repack(data, info="[]"),
           _repack(data, vectores=peligroso.getvalue()),
           _repack(data, ejemplos="foto,especie,grupo\n../../x,Puma,1\n")]
    for b in bad:
        with pytest.raises(ValueError):
            training.read_package(b)


def test_eventos_revisados(ws, monkeypatch):
    rng = np.random.default_rng(0)
    old = np.ones(512, np.float32)   # vector de la versión anterior de BioCLIP
    thumb = clf.thumb_bytes(Image.new("RGB", (50, 50)))
    with db.session() as con:
        for i, (sp, revisor) in enumerate([("Puma concolor", "Ana"), ("Axis axis", "Ana (bloque)"), ("Vacío", "Ana")], 1):
            con.execute("INSERT INTO events (id, camera_id, especie, revisado, revisor) VALUES (?,?,?,1,?)", (i, "C1", sp, revisor))
            con.execute("INSERT INTO media (id, camera_id, path, event_id) VALUES (?,?,?,?)", (i, "C1", str(i), i))
            con.execute("INSERT INTO detections (media_id, conf, embedding, thumb) VALUES (?,?,?,?)", (i, 0.9, clf.emb_to_blob(old), thumb))

    class Fake:
        def embed_images(self, ims):
            return np.stack([vec(i, rng) for i, _ in enumerate(ims)])

    monkeypatch.setattr(clf, "get_model", lambda: Fake())
    assert training.gather() == []
    data, info = training.export_package("Ana")   # adapta los vectores viejos desde la miniatura
    assert info["fotos"] == 1                        # ni el vacío ni el aceptado en bloque
    assert len(training.gather()) == 2
    assert training.import_package(data)["repetidas"] == 1


def test_agregar_a_la_lista_las_especies_aprendidas(ws):
    fill(1, ["Puma concolor", "Tapirus terrestris", "Zenaida auriculata"])
    lista = load_species(DEFAULT_CSV)
    db.WORKSPACE.mkdir(parents=True, exist_ok=True)
    pd.read_csv(DEFAULT_CSV, dtype=str).query("cientifico != 'Zenaida auriculata'").to_csv(db.SPECIES_PATH, index=False)
    training.train()
    model = clf.LocalModel.load(db.LOCAL_MODEL_PATH)
    faltan = missing_species(model.classes, load_species()["cientifico"])
    assert faltan == ["Tapirus terrestris", "Zenaida auriculata"]
    x = vec(1, np.random.default_rng(5))[None]
    assert add_species(faltan) == faltan and add_species(faltan) == []
    sp = load_species()
    order = sp["cientifico"].tolist()
    assert missing_species(model.classes, order) == [] and len(order) == len(lista) + 1
    assert order[int(model.predict(x, order).argmax())] == "Tapirus terrestris"
    assert sp.set_index("cientifico").loc["Zenaida auriculata", "comun"] == "Torcaza"


def test_perro_con_sus_dos_nombres(ws):
    lista = load_species(DEFAULT_CSV)["cientifico"].tolist()
    assert canonical("Canis lupus familiaris", lista) == "Canis familiaris"
    assert canonical("Sus scrofa", lista) == "Sus scrofa" and canonical("Lycalopex griseus", lista) == "Lycalopex griseus"
    fill(1, ["Puma concolor", "Canis lupus familiaris"])
    assert {e[1] for e in training.gather()} == {"Puma concolor", "Canis familiaris"}
    # un modelo entrenado con el nombre largo también sirve
    X = np.stack([clf.blob_to_emb(e[3]) for e in training.gather()])
    y = [e[1].replace("Canis familiaris", "Canis lupus familiaris") for e in training.gather()]
    m = clf.LocalModel(clf._fit(X, y), sorted(set(y)), len(y))
    assert m.seen(lista).sum() == 2
    assert lista[int(m.predict(vec(1, np.random.default_rng(5))[None], lista).argmax())] == "Canis familiaris"
