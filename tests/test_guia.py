"""Inicio guiado: cada recorrido lleva a páginas que existen y dice lo que falta."""
from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest

from core import db, guia

RAIZ = Path(__file__).resolve().parent.parent
TODOS = [(rid, k) for rid, r in guia.RECORRIDOS.items() for k in range(len(r.pasos))]


@pytest.fixture
def base(tmp_path, monkeypatch):
    for k, v in {"WORKSPACE": tmp_path, "DB_PATH": tmp_path / "t.db", "CACHE_DIR": tmp_path / "cache",
                 "SPECIES_PATH": tmp_path / "especies.csv"}.items():
        monkeypatch.setattr(db, k, v)


def _datos():
    with db.session() as con:
        con.execute("INSERT INTO cameras (id) VALUES ('C1')")
        for n, (md, rev) in enumerate([("animal", 1), ("animal", 0), ("persona", 0), ("vacio", 0)]):
            e = con.execute("INSERT INTO events (camera_id, inicio, md_estado, pred_especie, pred_conf, especie, revisado) "
                            "VALUES ('C1','2026-12-01 10:00:00',?,'Axis axis',0.9,?,?)",
                            (md, "Axis axis" if rev else None, rev)).lastrowid
            con.execute("INSERT INTO media (camera_id, path, filename, tipo, fecha_hora, event_id) VALUES "
                        "('C1',?,?,'foto','2026-12-01 10:00:00',?)", (f"f{n}", f"f{n}", e))


def test_situacion(base):
    _datos()
    s = guia.situacion()
    assert (s["archivos"], s["eventos"], s["revisados"], s["pendientes"], s["vacios"]) == (4, 4, 1, 2, 1)
    assert s["camaras_sin_datos"] == ["C1"]


def test_estados(base):
    s = guia.situacion()
    assert guia._procesar(s, {"archivos": 0})[0] == guia._revisar(s, {})[0] == guia._resultados(s, {})[0] == "falta"
    _datos()
    s = guia.situacion()
    assert guia._procesar(s, {"archivos": 0})[0] == "listo"
    assert guia._procesar(s, {"archivos": 4})[0] == "falta"   # lo de campañas anteriores no cuenta
    assert "2 disparos" in guia._revisar(s, {})[1]


@pytest.mark.parametrize("pagina, titulo", guia.TITULOS.items())
def test_titulos_iguales_a_los_de_las_paginas(pagina, titulo):
    assert f'page("{titulo}"' in (RAIZ / pagina).read_text(encoding="utf-8")


@pytest.mark.parametrize("rid, k", TODOS)
def test_cada_paso_muestra_su_franja(base, rid, k):
    _datos()
    paso = guia.RECORRIDOS[rid].pasos[k]
    assert (RAIZ / "recursos" / "dibujos" / f"{paso.dibujo}.svg").exists()
    at = AppTest.from_file(str(RAIZ / "Inicio.py"), default_timeout=60).switch_page(paso.pagina)
    at.session_state["guia"] = {"id": rid, "paso": k, "archivos": 0}
    at.run()
    assert not at.exception
    assert paso.pregunta in [h.value for h in at.subheader]


def test_inicio_ofrece_retomar(base):
    _datos()
    db.set_setting("recorrido", {"id": "campo", "paso": 2, "archivos": 0})
    at = AppTest.from_file(str(RAIZ / "Inicio.py"), default_timeout=60).run()
    assert not at.exception
    assert "Seguir donde quedé" in [b.label for b in at.button]
    db.set_setting("recorrido", {"id": "ya_no_existe", "paso": 9})   # de otra versión: se ignora
    at.run()
    assert not at.exception and "Seguir donde quedé" not in [b.label for b in at.button]


def test_inicio_sin_datos(base):
    at = AppTest.from_file(str(RAIZ / "Inicio.py"), default_timeout=60).run()
    assert not at.exception
    apagados = {b.label for b in at.button if b.disabled}
    assert apagados == {"Seguir revisando", "Ver resultados"}
