"""Utilidades compartidas por las páginas de la interfaz web."""
from __future__ import annotations

from pathlib import Path
from urllib.parse import unquote, urlsplit

import streamlit as st

from . import db
from .species import SPECIAL, common_name_map, load_species

try:  # logo, presentación y contacto; una copia con nombre neutro no los lleva
    from . import institucional
except ImportError:
    institucional = None

BASE = Path(__file__).resolve().parent.parent
APP_NAME = "Cámaras Trampa"


# Las páginas de todos los días. Las demás van en «Más opciones»
A_LA_VISTA = ("Procesar", "Revisar", "Análisis", "Exportar", "Ayuda")


def _pagina_abierta() -> str:
    url = st.context.url or ""
    return unquote(urlsplit(url).path).rsplit("/", 1)[-1].replace("_", " ")


def menu() -> None:
    """Menú de la barra lateral. El de Streamlit está apagado en .streamlit/config.toml: con más de 12 páginas
    esconde las últimas detrás de un botón en inglés."""
    paginas = {}
    for p in sorted((BASE / "pages").glob("*.py"), key=lambda p: int(p.name.split("_")[0])):
        _, icono, nombre = p.stem.split("_", 2)
        paginas[nombre.replace("_", " ")] = (f"pages/{p.name}", icono)

    def enlace(nombre):
        ruta, icono = paginas[nombre]
        st.page_link(ruta, label=nombre, icon=icono)

    otras = [n for n in paginas if n not in A_LA_VISTA]
    with st.sidebar.container(gap="xsmall"):
        st.page_link("Inicio.py", label="Inicio", icon="🏠")
        for nombre in A_LA_VISTA:
            enlace(nombre)
        abierta = _pagina_abierta() in otras
        # la clave cambia para que se abra solo al entrar a una de esas páginas por un botón
        with st.expander("Más opciones", expanded=abierta, key=f"mas_opciones_{abierta}"), st.container(gap="xsmall"):
            for nombre in otras:
                enlace(nombre)
    st.sidebar.divider()


def page(title: str, icon: str = "🦌", encabezado: bool = True) -> None:
    st.set_page_config(page_title=f"{title} · {APP_NAME}", page_icon=icon, layout="wide")
    menu()
    st.sidebar.markdown(f"### 🦌 {APP_NAME}")
    from ._version import __version__

    st.sidebar.caption(f"Versión {__version__}  \nDatos: `{db.WORKSPACE}`")
    if institucional:
        institucional.barra_lateral()
    if encabezado:   # el inicio arma el suyo
        from . import guia

        st.title(f"{icon} {title}")
        guia.franja(title)


def species():
    return load_species()


def label_options():
    sp = species()
    opts = SPECIAL + sp["cientifico"].tolist()
    names = common_name_map(sp)

    def fmt(v):
        if v in SPECIAL:
            return f"— {v} —"
        return f"{names.get(v, v)} ({v})"

    return opts, fmt


def conf_badge(conf: float | None) -> str:
    if conf is None:
        return "–"
    if conf >= 0.85:
        return f":green[**{conf:.0%}**]"
    if conf >= 0.6:
        return f":orange[**{conf:.0%}**]"
    return f":red[**{conf:.0%}**]"
