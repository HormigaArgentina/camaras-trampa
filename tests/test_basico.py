"""Pruebas rápidas (sin modelos de IA):  python -m pytest tests"""
from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from core import analysis as A
from core.watermark import parse_stamp_text


def test_sello_con_espacios():
    s = parse_stamp_text("O 0 17°℃ 62°F 2026/12/07 02:25:29 0017")
    assert s.datetime == datetime(2026, 12, 7, 2, 25, 29)
    assert s.temp_c == 17 and s.temp_f == 62 and s.seq_num == 17


def test_sello_sin_espacios_video():
    s = parse_stamp_text("OQ17℃62°F2026/12/0702:25:380020")
    assert s.datetime == datetime(2026, 12, 7, 2, 25, 38)
    assert s.temp_c == 17 and s.seq_num == 20


def test_sello_temperatura_negativa():
    s = parse_stamp_text("-3°C 27°F 2026/07/01 23:59:59 0101")
    assert s.temp_c == -3 and s.seq_num == 101


def test_independencia():
    t0 = pd.Timestamp("2026-12-01 10:00")
    rec = pd.DataFrame({"camera_id": "C1", "sp": "Axis axis",
                        "dt": [t0, t0 + pd.Timedelta(minutes=10), t0 + pd.Timedelta(minutes=45), t0 + pd.Timedelta(minutes=80)]})
    assert len(A.independent(rec, 30)) == 3


def test_solapamiento_extremos():
    rng = np.random.default_rng(0)
    x = rng.vonmises(0, 3, 80) % (2 * np.pi)
    y = rng.vonmises(0, 3, 80) % (2 * np.pi)
    z = rng.vonmises(np.pi, 3, 80) % (2 * np.pi)
    assert A.overlap(x, y)[0] > 0.8
    assert A.overlap(x, z)[0] < 0.2


def test_diversidad():
    d = A.diversity(pd.Series({"a": 10, "b": 10}))
    assert d["Riqueza (S)"] == 2 and abs(d["Shannon H'"] - np.log(2)) < 1e-3


def test_direcciones_dropbox(monkeypatch):
    from core import storage

    assert storage.parse_location("https://www.dropbox.com/home/Mi%20reserva/Campa%C3%B1a") == ("dbx", "/Mi reserva/Campaña")
    assert storage.parse_location("dbx:/Reserva/CAM01") == ("dbx", "/Reserva/CAM01")
    assert storage.parse_location("https://www.dropbox.com/scl/fo/abc/xyz?rlkey=1")[0] == "dbxlink"
    assert storage.parse_location("C:\\fotos")[0] == "local"


def test_servidor_entrega_zip_imagenes_y_videos():
    """Algunas versiones de starlette rompen las descargas y los videos de Streamlit."""
    import asyncio

    from starlette.responses import Response

    gz = pytest.importorskip("streamlit.web.server.starlette.starlette_gzip_middleware")

    async def pedir(tipo):
        out = []

        async def send(m):
            out.append(m["type"])

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        app = gz.MediaAwareGZipMiddleware(Response(b"a" * 9999, media_type=tipo))
        await app({"type": "http", "method": "GET", "path": "/x", "headers": [(b"accept-encoding", b"gzip")]}, receive, send)
        return out

    for tipo in ("application/zip", "image/jpeg", "video/mp4", "text/csv"):
        assert asyncio.run(pedir(tipo))[0] == "http.response.start", tipo
