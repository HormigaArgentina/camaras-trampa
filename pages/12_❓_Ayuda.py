import streamlit as st

from core import ayuda
from core.desktop import is_desktop, open_original
from core.ui import page

page("Ayuda", "❓")

temas = ayuda.temas()
claves = list(temas)
# «?tema=revisar» abre directamente ese tema: sirve para enlazar desde otras páginas
pedido = st.query_params.get("tema")
tema = st.radio("**¿Qué querés hacer?**", claves, index=claves.index(pedido) if pedido in claves else 0,
                format_func=lambda k: temas[k][0], key=f"tema_{pedido}")

with st.container(border=True):
    titulo, texto = temas[tema]
    st.subheader(titulo, anchor=False)
    st.markdown(texto)
    if ayuda.PAGINAS[tema]:
        with st.container(horizontal=True):
            for p in ayuda.PAGINAS[tema]:
                icono, nombre = p.removeprefix("pages/").removesuffix(".py").split("_", 2)[1:]
                st.page_link(p, label=f"Ir a {nombre.replace('_', ' ')}", icon=icono)

st.subheader("📄 Manual de usuario", anchor=False)
st.markdown("Todo lo de esta página, con imágenes, en un PDF para imprimir o mandar.")
with st.container(horizontal=True):
    if is_desktop() and st.button("Abrir el manual", type="primary"):
        open_original(str(ayuda.MANUAL_PDF))
    st.download_button("⬇️ Descargar el manual (PDF)", ayuda.MANUAL_PDF.read_bytes(), "Manual de usuario - Cámaras Trampa.pdf",
                       "application/pdf")
