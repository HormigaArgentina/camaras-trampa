"""Compartir registros entre dos computadoras (dos bases distintas), sin modelos de IA."""
import json
import sqlite3
import zipfile
from datetime import datetime, timedelta

import pytest

from core import db, export, share
from core.pipeline import build_events, classify_events

T0 = datetime(2026, 12, 7, 2, 25, 29)


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """pc("ana") hace que el programa trabaje con la base de esa computadora."""
    def use(name):
        ws = tmp_path / name
        monkeypatch.setattr(db, "WORKSPACE", ws)
        monkeypatch.setattr(db, "DB_PATH", ws / "camaras_trampa.db")
        monkeypatch.setattr(db, "CACHE_DIR", ws / "cache")
        monkeypatch.setattr(db, "LOCAL_MODEL_PATH", ws / "modelo_local.pkl")
        monkeypatch.setattr(db, "SPECIES_PATH", ws / "especies.csv")
    return use


def shoot(cam, k, sp="Axis axis", folder="C:/privado"):
    """Un disparo (3 fotos + video) a las T0 + k horas."""
    with db.session() as con:
        con.execute("INSERT OR IGNORE INTO cameras (id) VALUES (?)", (cam,))
        for i in range(4):
            tipo = "video" if i == 3 else "foto"
            n = k * 4 + i
            row = {"camera_id": cam, "path": f"{folder}/{cam}/{n}", "filename": f"DSCF{n:04d}.{'AVI' if i == 3 else 'JPG'}",
                   "tipo": tipo, "size_bytes": 1000 + n, "fecha_hora": (T0 + timedelta(hours=k, seconds=i)).isoformat(sep=" "),
                   "md_conf_animal": 0.9, "num_registro": n}
            share.replace_imported(con, row)
            con.execute(f"INSERT INTO media ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
    for e in build_events(cam):
        with db.session() as con:
            con.execute("UPDATE events SET md_estado='animal', md_conf=.9, pred_especie=?, pred_conf=.8, pred_top=? WHERE id=?",
                        (sp, json.dumps([[sp, 0.8]]), e))


def review(sp, when, cam=None, quien="Ana", n=1):
    with db.session() as con:
        con.execute("UPDATE events SET revisado=1, especie=?, n_individuos=?, revisor=?, revisado_en=? "
                    "WHERE id=(SELECT MIN(id) FROM events WHERE camera_id=COALESCE(?, camera_id))", (sp, n, quien, when, cam))


def count(t):
    return int(db.df(f"SELECT COUNT(*) n FROM {t}")["n"][0])


def send(tmp_path, autor="Ana", **kw):
    return share.read_file(share.write_file(share.export_data(autor, **kw), tmp_path / f"{autor}.camtrap"))


def test_base_anterior_se_conserva(pc):
    pc("vieja")
    db.WORKSPACE.mkdir(parents=True)
    con = sqlite3.connect(db.DB_PATH)
    con.executescript(db.SCHEMA)
    con.execute("INSERT INTO cameras (id, sitio) VALUES ('CAM01','monte'), ('CAM02','río')")
    con.execute("INSERT INTO events (camera_id, inicio, especie, revisado) VALUES ('CAM01','2026-12-07 02:25:29','Axis axis',1)")
    con.execute("INSERT INTO media (camera_id, path, event_id) VALUES ('CAM01','C:/a.jpg',1)")
    con.commit()
    con.close()
    cams = db.df("SELECT * FROM cameras")
    assert cams["sitio"].tolist() == ["monte", "río"] and cams["uid"].nunique() == 2
    assert db.df("SELECT especie, revisado FROM events").iloc[0].tolist() == ["Axis axis", 1]
    assert db.df("SELECT * FROM cameras")["uid"].tolist() == cams["uid"].tolist()  # no cambia al reabrir
    db.upsert_camera("CAM01", "monte nuevo")
    db.upsert_camera("CAM03")
    after = db.df("SELECT * FROM cameras ORDER BY id")
    assert after["uid"][0] == cams["uid"][0] and len(after["uid"][2]) == 32


def test_ida_vuelta_sin_duplicar(pc, tmp_path):
    pc("ana")
    db.upsert_camera("CAM01", "monte", -30.2, -60.9, notas="a <2 m del arroyo")
    shoot("CAM01", 0); shoot("CAM01", 5, "Sus scrofa")
    review("Axis axis", "2026-12-20T10:00:00", quien="Ana", n=2)
    data = send(tmp_path)

    pc("amiga")
    p = share.preview(data)
    assert p["eventos_nuevos"] == 2 and count("events") == 0  # la vista previa no guarda
    r = share.import_data(data)
    assert r["camaras_nuevas"] == ["CAM01"] and (count("events"), count("media")) == (2, 8)
    assert db.df("SELECT notas FROM cameras")["notas"][0] == "a <2 m del arroyo"
    r = share.import_data(data)
    assert r["eventos_nuevos"] == r["archivos_nuevos"] == 0 and not r["distintas"]
    assert (count("cameras"), count("events"), count("media")) == (1, 2, 8)
    # reclasificar no borra la propuesta recibida, y lo recibido no se intenta copiar
    classify_events(None)
    assert set(db.df("SELECT pred_especie FROM events")["pred_especie"]) == {"Axis axis", "Sus scrofa"}
    assert export.copy_selected(str(tmp_path / "copia"))["faltantes"] == []
    assert (export.events_table()["Compartido por"] == "Ana").all()
    # ella corrige y lo devuelve
    review("Mazama gouazoubira", "2026-12-21T10:00:00")
    vuelta = send(tmp_path, "Ana")

    pc("ana")
    assert share.suggest_cameras(vuelta)[0]["conocida"] == "CAM01"
    assert len(share.preview(vuelta, modo="mio")["distintas"]) == 1
    share.import_data(vuelta, modo="mio")
    assert db.df("SELECT especie FROM events ORDER BY id")["especie"][0] == "Axis axis"
    share.import_data(vuelta)
    e = db.df("SELECT * FROM events ORDER BY id")
    assert e["especie"][0] == "Mazama gouazoubira" and e["origen"].isna().all() and count("media") == 8
    assert not share.import_data(vuelta)["distintas"]


def test_archivo_sin_fotos_ni_rutas(pc, tmp_path):
    pc("ana")
    db.upsert_camera("CAM01", "monte", -30.2, -60.9)
    shoot("CAM01", 0)
    p = share.write_file(share.export_data("J", coordenadas=False), tmp_path / "a.camtrap")
    with zipfile.ZipFile(p) as z:
        assert z.namelist() == ["datos.json"]
        txt = z.read("datos.json").decode()
    assert "privado" not in txt and "-30.2" not in txt and "thumb" not in txt


def test_mismo_nombre_otra_camara(pc, tmp_path):
    pc("ana")
    shoot("CAM01", 0)
    data = send(tmp_path)
    pc("amiga")
    shoot("CAM01", 100)
    r = share.import_data(data)
    assert r["camaras_nuevas"] == ["CAM01 (Ana)"] and count("cameras") == 2 and count("events") == 2


def test_mismo_nombre_se_propone_como_la_misma(pc, tmp_path):
    pc("ana")
    db.upsert_camera("CAM01", "monte", -30.2, -60.9)
    db.upsert_camera("CAM02", "monte", -30.2, -60.8)
    data = send(tmp_path)
    pc("amiga")
    db.upsert_camera("cam01")
    db.upsert_camera("CAM02", "otro campo", -30.4, -60.8)
    a, b = share.suggest_cameras(data)
    assert a["sugerida"] == "cam01" and "nombre" in a["motivo"]
    assert b["sugerida"] is None and "km" in b["motivo"]


def test_misma_tarjeta_en_dos_pc(pc, tmp_path):
    pc("ana")
    shoot("CAM01", 0); shoot("CAM01", 5)
    review("Axis axis", "2026-12-20T10:00:00")
    data = send(tmp_path)
    pc("amiga")
    shoot("Arroyo", 0)
    s = share.suggest_cameras(data)[0]
    assert s["conocida"] is None and s["sugerida"] == "Arroyo"
    r = share.import_data(data, {s["uid"]: "Arroyo"})
    assert (r["eventos_nuevos"], r["eventos_ya_estaban"], r["revisiones_nuevas"]) == (1, 1, 1)
    assert (count("cameras"), count("events"), count("media")) == (1, 2, 8)
    vuelta = send(tmp_path, "Ana")
    assert share.suggest_cameras(data)[0]["conocida"] == "Arroyo"  # queda recordado
    pc("ana")
    r = share.import_data(vuelta)
    assert r["eventos_nuevos"] == 0 and (count("cameras"), count("events"), count("media")) == (1, 2, 8)


def test_unir_despues(pc, tmp_path):
    pc("ana")
    shoot("CAM01", 0); shoot("CAM01", 5)
    review("Axis axis", "2026-12-20T10:00:00")
    data = send(tmp_path)
    pc("amiga")
    shoot("Arroyo", 0)
    share.import_data(data)
    assert count("events") == 3
    r = share.merge_cameras("CAM01", "Arroyo")
    assert (r["eventos_movidos"], r["eventos_repetidos"]) == (0, 1)
    assert (count("cameras"), count("events"), count("media")) == (1, 2, 8)
    # del disparo repetido quedan los archivos que sí están en esta PC, y la revisión
    assert int(db.df("SELECT COUNT(*) n FROM media WHERE path LIKE 'importado:%'")["n"][0]) == 4
    e = db.df("SELECT * FROM events ORDER BY inicio")
    assert e["especie"][0] == "Axis axis" and e["n_fotos"][0] == 3 and e["origen"].isna().tolist() == [True, False]
    assert count("media WHERE event_id NOT IN (SELECT id FROM events)") == 0
    assert share.import_data(data)["eventos_nuevos"] == 0


def test_procesar_fotos_ya_recibidas(pc, tmp_path):
    pc("ana")
    shoot("CAM01", 0)
    review("Axis axis", "2026-12-20T10:00:00")
    data = send(tmp_path)
    pc("amiga")
    share.import_data(data)
    shoot("CAM01", 0, folder="D:/tarjeta")
    e = db.df("SELECT * FROM events")
    assert len(e) == 1 and count("media") == 4 and e["especie"][0] == "Axis axis" and e["origen"][0] is None


def test_archivo_ampliado_y_especie_nueva(pc, tmp_path):
    pc("ana")
    shoot("CAM01", 0)
    d1 = send(tmp_path)
    shoot("CAM01", 9, "Chrysocyon brachyurus")
    from core.species import species_csv_path
    txt = species_csv_path().read_text(encoding="utf-8").rstrip() + "\nChrysocyon brachyurus,Aguará guazú,nativa,1,\n"
    db.SPECIES_PATH.write_text(txt, encoding="utf-8")
    d2 = send(tmp_path)
    pc("amiga")
    share.import_data(d1)
    r = share.import_data(d2)
    assert (r["eventos_nuevos"], r["eventos_ya_estaban"]) == (1, 1) and r["especies_nuevas"] == ["Aguará guazú"]


def test_archivos_malos(pc, tmp_path):
    pc("ana")
    shoot("CAM01", 0)
    good = share.export_data("J")
    bad = tmp_path / "x.camtrap"
    bad.write_text("hola")
    with pytest.raises(ValueError, match="válido"):
        share.read_file(bad)
    for change, msg in (({"version": 99}, "más nueva"), ({"eventos": [{}]}, "dañado"), ({"camaras": []}, "dañado")):
        with pytest.raises(ValueError, match=msg):
            share.read_file(share.write_file({**good, **change}, bad))
    good["eventos"][0]["pred_fuente"] = "<script>x</script>"
    assert "<" not in share.read_file(share.write_file(good, bad))["eventos"][0]["pred_fuente"]
