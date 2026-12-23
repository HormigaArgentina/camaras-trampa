"""Utilidades compartidas por las páginas de la interfaz web."""
from __future__ import annotations

import streamlit as st

from . import db
from .species import SPECIAL, common_name_map, load_species

APP_NAME = "Cámaras Trampa"


def page(title: str, icon: str = "🦌") -> None:
    st.set_page_config(page_title=f"{title} · {APP_NAME}", page_icon=icon, layout="wide")
    st.sidebar.markdown(f"### 🦌 {APP_NAME}")
    from ._version import __version__

    st.sidebar.caption(f"Versión {__version__}  \nDatos: `{db.WORKSPACE}`")
    st.title(f"{icon} {title}")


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
