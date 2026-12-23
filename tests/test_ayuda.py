"""La ayuda y el manual."""
from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest

from core import ayuda, ui

BASE = Path(__file__).resolve().parent.parent


def test_cada_tema_tiene_texto_y_paginas_que_existen():
    temas = ayuda.temas()
    assert list(temas) == list(ayuda.PAGINAS)
    assert all(titulo and texto and "<!--" not in texto for titulo, texto in temas.values())
    assert all((BASE / p).exists() for ps in ayuda.PAGINAS.values() for p in ps)
    assert ayuda.MANUAL_PDF.read_bytes().startswith(b"%PDF")


@pytest.mark.parametrize("tema", ayuda.PAGINAS)
def test_abre_el_tema_pedido(tema):
    at = AppTest.from_file(str(BASE / "Inicio.py"), default_timeout=60).run()
    at.query_params["tema"] = tema
    at.switch_page("pages/12_❓_Ayuda.py").run()
    assert not at.exception
    assert at.radio[0].value == tema
    assert ayuda.temas()[tema][0] in [s.value for s in at.subheader]


def test_el_menu_muestra_todas_las_paginas():
    at = AppTest.from_file(str(BASE / "Inicio.py"), default_timeout=60).run()
    enlaces = at.sidebar.get("page_link")
    assert len(enlaces) == 1 + len(list((BASE / "pages").glob("*.py")))
    assert [e.proto.label for e in enlaces[:6]] == ["Inicio", *ui.A_LA_VISTA]
    assert at.sidebar.expander[0].label == "Más opciones"
