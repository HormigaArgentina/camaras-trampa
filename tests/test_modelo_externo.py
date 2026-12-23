"""Pruebas de los modelos que agrega el usuario (sin modelos de IA)."""
import base64
import io

import numpy as np
import pytest
from PIL import Image

from core import classifier as clf
from core import db, external
from core.pipeline import classify_events, predict_external
from core.species import DEFAULT_CSV, NO_IDENTIFICADO, load_species

# Modelos mínimos: el puntaje de cada una de las 3 clases es el promedio de rojo, verde y azul.
RGB = base64.b64decode(   # entrada N×3×8×8
    "CAgSADpgCjIKAXgSAXkiClJlZHVjZU1lYW4qDQoEYXhlc0ACQAOgAQcqDwoIa2VlcGRpbXMYAKABAhIBZ1ocCgF4EhcKFQgBEhEKAxIBbgoCCAMKAggICgIICGIJCgF5EgQKAggBQgQKABAN")
RGB_NHWC = base64.b64decode(   # entrada 1×8×8×3, de a una imagen
    "CAgSADpfCjIKAXgSAXkiClJlZHVjZU1lYW4qDQoEYXhlc0ABQAKgAQcqDwoIa2VlcGRpbXMYAKABAhIBZ1obCgF4EhYKFAgBEhAKAggBCgIICAoCCAgKAggDYgkKAXkSBAoCCAFCBAoAEA0=")
AFUERA = base64.b64decode(   # pide leer sus pesos de ../../etc/passwd
    "CAg6mwEKMgoBeBIBeiIKUmVkdWNlTWVhbioNCgRheGVzQAJAA6ABByoPCghrZWVwZGltcxgAoAECCg4KAXoKAXcSAXkiA0FkZBIBZyopCAEIAxABQgF3ahwKCGxvY2F0aW9uEhAuLi8uLi9ldGMvcGFzc3dkcAFaHAoBeBIXChUIARIRCgMSAW4KAggDCgIICAoCCAhiCQoBeRIECgIIAUIECgAQDQ==")
ESPECIES = ["Puma concolor", "Axis axis", "Panthera onca"]   # la última no está en la lista inicial
ROJO, VERDE, AZUL = ((255, 0, 0), (0, 255, 0), (0, 0, 255))


@pytest.fixture
def ws(tmp_path, monkeypatch):
    for attr, f in (("WORKSPACE", ""), ("DB_PATH", "camaras_trampa.db"), ("CACHE_DIR", "cache"),
                    ("LOCAL_MODEL_PATH", "modelo_local.pkl"), ("SPECIES_PATH", "especies.csv")):
        monkeypatch.setattr(db, attr, tmp_path / "ws" / f)
    monkeypatch.setattr(clf, "zero_shot_probs", lambda X, sp: np.full((len(X), len(sp)), 1 / len(sp)))
    external.load.cache_clear()


def evento(i, color, especie=None):
    b = io.BytesIO()
    Image.new("RGB", (60, 40), color).save(b, "PNG")
    with db.session() as con:
        con.execute("INSERT INTO events (id, camera_id, especie, revisado, md_estado) VALUES (?,?,?,?,'animal')",
                    (i, "C1", especie, int(especie is not None)))
        con.execute("INSERT INTO media (id, camera_id, path, event_id, md_conf_animal) VALUES (?,?,?,?,0.9)", (i, "C1", f"no/{i}", i))
        con.execute("INSERT INTO detections (media_id, conf, embedding, thumb) VALUES (?,?,?,?)",
                    (i, 0.9, clf.emb_to_blob(np.ones(clf.DIM, np.float32)), b.getvalue()))


def pred(i):
    return tuple(db.df("SELECT pred_especie, pred_fuente FROM events WHERE id=?", (i,)).iloc[0])


@pytest.mark.parametrize("onnx", [RGB, RGB_NHWC])
def test_predice(ws, onnx):
    m = external.ExternalModel(onnx, {"especies": ESPECIES, "normalizacion": "ImageNet"})
    p = m.predict([Image.new("RGB", (50, 30), c) for c in (ROJO, VERDE, AZUL)] * 7)
    assert p.shape == (21, 3) and np.allclose(p.sum(1), 1)
    assert p.argmax(1).tolist() == [0, 1, 2] * 7


def test_elegir_un_modelo(ws):
    for i, c in enumerate((ROJO, VERDE, AZUL), 1):
        evento(i, c)
    evento(4, ROJO, "Puma concolor")
    evento(5, VERDE, "Puma concolor")
    classify_events()
    assert pred(1)[1] == "BioCLIP"
    mid = external.add(RGB, ESPECIES, "Prueba", "0 a 1")
    assert external.active() is None            # agregar no cambia el modelo en uso
    external.select(mid)
    assert classify_events() == 3               # lo revisado no se toca
    fuente = "Modelo agregado: Prueba"
    assert pred(1) == ("Puma concolor", fuente) and pred(2) == ("Axis axis", fuente)
    assert pred(3) == (NO_IDENTIFICADO, fuente)   # el modelo dice una especie que no está en la lista
    assert predict_external([1, 2, 3], mid) == 0  # lo ya calculado no se repite
    assert external.evaluate(mid) == {"modelo": mid, "eventos": 2, "aciertos": 1}
    external.delete(mid)
    assert external.active() is None and external.available() == {}
    classify_events()
    assert pred(1)[1] == "BioCLIP"


def test_si_falta_el_archivo_usa_el_del_programa(ws):
    evento(1, ROJO)
    external.select("0123456789abcdef")
    classify_events()
    assert pred(1)[1] == "BioCLIP"


def test_rechaza_modelos_que_no_sirven(ws):
    for onnx, especies, msg in ((b"no es un modelo", ESPECIES, "No se pudo abrir"), (RGB, ESPECIES[:2], "3 puntajes"),
                                (AFUERA, ESPECIES, "No se pudo abrir")):
        with pytest.raises(ValueError, match=msg):
            external.add(onnx, especies, "Malo", "ImageNet")
    with pytest.raises(ValueError, match="Falta el nombre"):
        external.add(RGB, ESPECIES, " ", "ImageNet")
    with pytest.raises(ValueError, match="al menos 2"):
        external.parse_species("Puma concolor\n")
    assert external.available() == {}


def test_nombres_de_especies():
    names = external.parse_species("\ufeffPuma_concolor\r\nCarpincho\n\nCanis lupus familiaris\nTapirus terrestris\n")
    assert external.resolve(names, load_species(DEFAULT_CSV)) == ["Puma concolor", "Hydrochoerus hydrochaeris", "Canis familiaris", None]
