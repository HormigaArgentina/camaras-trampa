"""Página de inicio. Ejecutar con:  streamlit run Inicio.py"""
import streamlit as st

from core import db, guia
from core.ui import institucional, page

page("Inicio", "🦌", encabezado=False)

if institucional:
    institucional.encabezado()
else:
    st.title("🦌 Cámaras Trampa")

guia.pregunta()
st.divider()

ev = db.df("SELECT md_estado, revisado, especie FROM events")
media = db.df("SELECT tipo, size_bytes FROM media")
cams = db.df("SELECT id FROM cameras")

c = st.columns(5)
c[0].metric("Cámaras", len(cams))
c[1].metric("Archivos procesados", len(media))
c[2].metric("Eventos (disparos)", len(ev))
c[3].metric("Con animal (detector)", int((ev["md_estado"] == "animal").sum()) if len(ev) else 0)
c[4].metric("Revisados por experto", int(ev["revisado"].sum()) if len(ev) else 0)

if institucional:
    institucional.mision()

with st.expander("Qué hace cada página del menú"):
    st.markdown(
        """
1. **⚙️ Configuración**: cargá las cámaras (ID, sitio, coordenadas, fechas de instalación y retiro) y la lista de especies.
   En la lista se indica qué especies **no** guardan imagen (vacas, caballos, ovejas…): se registran en la planilla pero sus fotos no se copian.
2. **📥 Procesar**: indicá la carpeta de la tarjeta SD (o una carpeta con una subcarpeta por cámara). El sistema:
   - lee el **sello** de cada foto/video (temperatura, fecha, hora, número de registro),
   - detecta si hay **animal, persona o vehículo** con *MegaDetector* (descarta los vacíos),
   - agrupa las 3 fotos + video de un mismo disparo en un **evento**,
   - mide cuántos **segundos permanece el animal** en el video,
   - propone la **especie** con *BioCLIP* y un % de confianza.
3. **🔍 Revisar**: el reconocedor experto confirma o corrige cada evento (especie y nº de individuos).
4. **🎯 Precisión y entrenamiento**: muestra qué tan bien acierta el sistema y lo **re-entrena** con las correcciones.
5. **📊 Análisis**: abundancia relativa (IAR), ocupación, diversidad, curvas de acumulación, ritmos de actividad (relojes), solapamiento.
6. **💾 Exportar**: planilla Excel/CSV y copia ordenada (por cámara y especie) de las imágenes que valen la pena, por ejemplo a Dropbox.
"""
    )

if institucional:
    institucional.contacto()
