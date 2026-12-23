"""La pantalla de inicio carga con y sin los datos institucionales."""
from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest

from core import ui

INICIO = str(Path(__file__).resolve().parent.parent / "Inicio.py")


def _texto(at):
    return " ".join(e.value for e in [*at.markdown, *at.header, *at.caption])


def test_inicio_con_datos_institucionales():
    at = AppTest.from_file(INICIO, default_timeout=60).run()
    assert not at.exception
    assert "contacto@anplaesmeralda.com.ar" in _texto(at)
    assert ui.institucional.LOGO.exists()


def test_inicio_neutro(monkeypatch):
    monkeypatch.setattr(ui, "institucional", None)
    at = AppTest.from_file(INICIO, default_timeout=60).run()
    assert not at.exception
    assert "contacto@" not in _texto(at)
    assert len(at.metric) == 5
