"""Listado archivo por archivo y cálculo REST (sin modelos de IA)."""
import numpy as np
import pandas as pd
import pytest
from scipy import stats

from core import db, export, rest


@pytest.fixture
def base(tmp_path, monkeypatch):
    for k, v in {"WORKSPACE": tmp_path, "DB_PATH": tmp_path / "t.db", "CACHE_DIR": tmp_path / "cache",
                 "SPECIES_PATH": tmp_path / "especies.csv"}.items():
        monkeypatch.setattr(db, k, v)


def _evento(con, pred, especie=None, revisor=None, archivos=()):
    e = con.execute("INSERT INTO events (camera_id, inicio, pred_especie, pred_conf, especie, revisado, revisor) VALUES "
                    "('C1','2026-12-01 10:00:00',?,0.9,?,?,?)", (pred, especie, int(especie is not None), revisor)).lastrowid
    for name, conf, an in archivos:
        con.execute("INSERT INTO media (camera_id, path, filename, tipo, fecha_hora, md_conf_animal, video_analisis, event_id) "
                    "VALUES ('C1',?,?,'foto','2026-12-01 10:00:00',?,?,?)", (name, name, conf, an, e))


def test_listado_incluye_todo_y_distingue_quien_decidio(base):
    with db.session() as con:
        _evento(con, "Vacío", archivos=[("a1", 0.01, None), ("a2", 0, "omitido")])
        _evento(con, "Axis axis", "Axis axis", "Ana", [("b1", 0.8, None), ("b2", 0.05, None)])
        _evento(con, "Axis axis", "Vacío", "Ana", [("c1", 0.3, None)])
        _evento(con, "Axis axis", "Axis axis", "Ana (bloque)", [("d1", 0.8, None)])
        _evento(con, None, archivos=[("e1", 0, None)])
        con.execute("INSERT INTO media (camera_id, path, filename, tipo, fecha_hora) VALUES ('C1','f1','f1','foto','2026-12-01 11:00:00')")
    t = export.files_table().set_index("Archivo")
    assert sorted(t.index) == ["a1", "a2", "b1", "b2", "c1", "d1", "e1", "f1"]
    assert t.loc["a1", "Asignado"] == export.SIN_NADA and t.loc["a1", "Quién lo decidió"] == "Propuesta de la IA, sin revisar"
    assert t.loc["a2", "En este archivo"].startswith("Video no analizado")
    assert t.loc["b1", "Nombre científico"] == "Axis axis" and t.loc["b1", "Quién lo decidió"] == "Confirmado en la revisión"
    assert "animal" in t.loc["b1", "En este archivo"] and t.loc["b2", "En este archivo"] == "No se detectó nada"
    assert t.loc["c1", "Asignado"] == export.SIN_NADA and t.loc["c1", "Quién lo decidió"] == "Corregido en la revisión"
    assert t.loc["d1", "Quién lo decidió"] == "Aceptado en bloque"
    assert t.loc["e1", "Asignado"] == t.loc["f1", "Asignado"] == export.SIN_CLASIFICAR


def test_listado_sin_datos(base):
    assert export.files_table().empty


@pytest.mark.parametrize("name, theta", [("exponencial", [1.9]), ("Weibull", [0.3, 1.9]), ("gamma", [0.4, 1.2]), ("lognormal", [-0.3, 1.8])])
def test_verosimilitud_igual_a_scipy(name, theta):
    t, tc, th = np.array([1.0, 3.5, 7, 12]), np.array([15.0, 17]), np.array(theta)
    d = rest._make(name, th)
    assert rest._loglik(name, th, t, tc) == pytest.approx(d.logpdf(t).sum() + d.logsf(tc).sum(), rel=1e-10)


def test_rest_informa_avance():
    t = np.minimum(stats.lognorm(0.7, scale=6).rvs(15, random_state=1), 17)
    seen = []
    r = rest.density(pd.DataFrame({"camera_id": ["a", "b"], "n": [8, 7]}), pd.DataFrame({"t": t, "censurado": (t >= 17).astype(int)}),
                     pd.DataFrame({"camera_id": ["a", "b"], "s_m2": 10.0, "H_s": 1e6}), n_boot=30, progress=seen.append)
    assert seen == sorted(seen) and len(seen) == 3
    assert r["IC_inf"] <= r["D_km2"] <= r["IC_sup"]
