from datetime import datetime
from pathlib import Path

import streamlit as st

from core import db, export
from core.desktop import folder_input
from core.ui import page

page("Exportar", "💾")

st.subheader("📄 Planilla")
use_pred = st.checkbox("Incluir la propuesta de la IA en los eventos no revisados", value=True)
c1, c2 = st.columns(2)
if c1.button("Generar planilla Excel", type="primary"):
    path = db.WORKSPACE / f"planilla_camaras_trampa_{datetime.now():%Y%m%d_%H%M}.xlsx"
    with st.spinner("Armando la planilla…"):
        export.to_excel(path, use_pred)
    st.session_state["xlsx"] = path
    from core import cloudsync
    if cloudsync.enabled():
        cloudsync.push_file(path, f"planillas/{path.name}")
        c1.caption(f"También se guardó en Dropbox: {cloudsync.remote_root()}/planillas/{path.name}")
if "xlsx" in st.session_state and Path(st.session_state["xlsx"]).exists():
    p = Path(st.session_state["xlsx"])
    c1.download_button("⬇️ Descargar " + p.name, p.read_bytes(), file_name=p.name,
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
tab = export.events_table(use_pred)
c2.download_button("⬇️ Descargar eventos (CSV)", tab.to_csv(index=False).encode("utf-8-sig"), "eventos.csv", "text/csv")
st.caption("Hojas: Eventos, Archivos, Independientes (formato camtrapR para análisis en R), Resumen especies, Esfuerzo.")
st.page_link("pages/10_📋_Listado_de_archivos.py", label="Ver el listado archivo por archivo, con la especie asignada", icon="📋")
st.dataframe(tab.head(200), width="stretch", hide_index=True)

st.divider()
st.subheader("📦 Copiar a una carpeta ordenada las imágenes que se conservan")
st.markdown("Copia sólo los eventos de especies con **guardar_imagen = 1** (ver Configuración), en subcarpetas por cámara y especie. "
            "Si el destino está en el mismo Dropbox, la copia es instantánea (no se descarga nada).")
dest = folder_input("Carpeta destino", "dest_exp", placeholder="https://www.dropbox.com/home/Mi reserva/Fauna por especie")
inc = st.checkbox("Incluir también eventos sin revisar cuando la IA tiene alta confianza")
mc = st.slider("Confianza mínima", 0.5, 1.0, 0.9, 0.05, disabled=not inc)
if st.button("Copiar", disabled=not dest):
    bar = st.progress(0.0)
    try:
        r = export.copy_selected(dest, inc, mc, progress=lambda f, m: bar.progress(f, m))
    except Exception as exc:
        st.error(str(exc))
        st.stop()
    bar.progress(1.0, "Listo")
    st.success(f"{r['copiados']} archivos copiados ({r['gb_copiados']:.2f} GB), {r['ya_existian']} ya estaban.")
    if r["faltantes"]:
        with st.expander(f"⚠️ {len(r['faltantes'])} archivos no se pudieron copiar"):
            st.write(r["faltantes"])

st.divider()
st.subheader("🧹 Liberar espacio en Dropbox")
cand = export.deletable()
gb = cand["size_bytes"].fillna(0).sum() / 1e9 if len(cand) else 0
st.markdown(
    "Borra de Dropbox las fotos y videos de eventos **ya revisados por el experto** cuya imagen no se conserva: "
    "vacíos, ganado y demás especies con *guardar_imagen = 0*, personas y vehículos. "
    "**El registro queda** en la base y en la planilla (fecha, hora, temperatura, especie, individuos), y también "
    "queda una vista previa liviana para poder consultarlo. Lo borrado va a la papelera de Dropbox, "
    "de donde se puede recuperar durante unos 30 días.")
st.metric("Espacio que se libera", f"{gb:.2f} GB", f"{len(cand)} archivos")
if len(cand):
    with st.expander("Ver la lista"):
        st.dataframe(cand[["camera_id", "filename", "fecha_hora", "path"]], hide_index=True)
    ok = st.checkbox("Entiendo que estos archivos se borran de Dropbox y queda sólo el registro")
    if st.button("🧹 Borrar y liberar espacio", disabled=not ok, type="primary"):
        bar = st.progress(0.0)
        r = export.free_space(progress=lambda f, m: bar.progress(f, m))
        st.success(f"Listo: {r['borrados']} archivos borrados, {r['gb']:.2f} GB liberados.")
        if r["errores"]:
            st.warning(r["errores"][:20])
st.caption("Sólo se borran archivos que se procesaron desde una carpeta de tu Dropbox. Nunca se borran archivos locales ni de enlaces compartidos.")
