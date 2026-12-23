"""Identidad del ANP La Esmeralda: logo, presentación y contacto.

Todo lo institucional está acá y en recursos/logo_anp.png. El programa funciona igual
sin este archivo: así una copia con nombre neutro sólo tiene que omitir los dos.
Los textos se basan en lo que publica https://anplaesmeralda.com.ar
"""
from __future__ import annotations

import base64
from pathlib import Path

import streamlit as st

NOMBRE = "ANP La Esmeralda"
SITIO = "https://www.anplaesmeralda.com.ar"
EMAIL = "contacto@anplaesmeralda.com.ar"
INSTAGRAM = "https://www.instagram.com/anplaesmeralda/"
YOUTUBE = "https://www.youtube.com/@anplaesmeralda"
UBICACION = "Departamento La Paz, Entre Ríos, Argentina"
LOGO = Path(__file__).resolve().parent.parent / "recursos" / "logo_anp.png"

PRESENTACION = (
    "Creemos que producir alimentos y cuidar la naturaleza pueden ir de la mano. Desde hace más de "
    "60 años combinamos la producción ganadera y agrícola sostenible con la conservación de los "
    "bosques nativos y la biodiversidad local."
)
EDUCACION = (
    "Nuestro compromiso es compartir conocimiento y fomentar la educación ambiental. Cada sendero y "
    "cada actividad invitan a reflexionar sobre la relación entre el ser humano y su entorno, y "
    "también trabajamos con escuelas rurales, municipios y productores."
)
INNOVACION = (
    "Usamos cámaras trampa y sistemas automatizados de observación alimentados por energía solar. "
    "Este programa suma inteligencia artificial para identificar la fauna en esos registros, "
    "siempre con la revisión de una persona experta."
)
APORTE = (
    "Registramos de manera continua especies clave del Espinal entrerriano, como el gato montés, "
    "zorros, pumas, corzuelas y aves silvestres, y evaluamos la incidencia de especies exóticas o "
    "domésticas. Somos uno de los sitios modelo del Geoffroy’s Cat Working Group."
)


def encabezado() -> None:
    """Logo, nombre y enlace al sitio: arriba de todo en la pantalla de inicio."""
    izq, der = st.columns([1, 7], vertical_alignment="center")
    if LOGO.exists():
        # Incrustado: en la ventana de Windows las imágenes servidas aparte a veces quedan en blanco
        b64 = base64.b64encode(LOGO.read_bytes()).decode()
        izq.markdown(f'<img src="data:image/png;base64,{b64}" alt="{NOMBRE}" style="width:100%;max-width:110px">',
                     unsafe_allow_html=True)
    with der:
        st.title("Área Natural Protegida La Esmeralda", anchor=False)
        st.markdown(f"Monitoreo de fauna con cámaras trampa · [Visitar el sitio web]({SITIO})")


def mision() -> None:
    """Presentación del ANP, debajo de «¿Qué querés hacer hoy?»."""
    with st.container(border=True):
        st.markdown(PRESENTACION)
        # Ancho fijo: en una ventana angosta los bloques bajan de renglón en vez de apretarse
        with st.container(horizontal=True, horizontal_alignment="distribute", gap="medium"):
            for titulo, texto in (
                ("Educación ambiental", EDUCACION),
                ("Innovación", INNOVACION),
                ("Monitoreo de fauna", APORTE),
            ):
                st.container(width=275).markdown(f"**{titulo}**\n\n{texto}")


def contacto() -> None:
    """Pie de la pantalla de inicio."""
    st.divider()
    izq, der = st.columns(2, gap="large")
    izq.markdown(f"**Desarrollado por {NOMBRE}**  \n{UBICACION}")
    der.markdown(
        f"**Contacto**  \n[{EMAIL}](mailto:{EMAIL})  \n"
        f"[Sitio web]({SITIO}) · [Instagram]({INSTAGRAM}) · [YouTube]({YOUTUBE})"
    )


def barra_lateral() -> None:
    """Crédito breve, visible en todas las páginas."""
    st.sidebar.caption(f"Desarrollado por [{NOMBRE}]({SITIO})  \n[{EMAIL}](mailto:{EMAIL})")
