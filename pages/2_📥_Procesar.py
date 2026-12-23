import time
from datetime import timedelta

import streamlit as st

from core import archivos, db, external, guia, jobs, storage
from core.desktop import folder_input
from core.ui import page

page("Procesar fotos y videos", "📥")

# En el recorrido guiado la franja ya dice qué hacer: el detalle queda plegado
(st.expander("Otras formas de indicar las fotos, como Dropbox") if guia.actual() else st).markdown(
    "Indicá dónde están las fotos y videos. Puede ser:\n"
    "- una **carpeta de tu Dropbox**: copiá la dirección desde dropbox.com (ej. `https://www.dropbox.com/home/Mi reserva/Campaña 2026-12`) "
    "o escribí la ruta (ej. `/Mi reserva/Campaña 2026-12`),\n"
    "- un **enlace compartido** de Dropbox (`https://www.dropbox.com/scl/fo/…`),\n"
    "- o una carpeta de la computadora donde corre el sistema.\n\n"
    "Los archivos ya procesados se saltean, aunque los hayas cambiado de carpeta, así que se puede cortar y retomar. "
    "El procesamiento **sigue en el servidor aunque cierres el navegador**.")


@st.fragment(run_every=3)
def status_box():
    s = jobs.status()
    if not s["running"] and not s["log"]:
        return
    with st.container(border=True):
        if s["running"]:
            el = timedelta(seconds=int(time.time() - (s["started"] or time.time())))
            st.progress(s["frac"], f"Cámara {s['current']}: {s['msg']}  ·  {el} transcurrido")
            n = db.df("SELECT COUNT(*) n FROM media WHERE camera_id=?", (s["current"],))["n"][0] if s["current"] else 0
            st.caption(f"💾 Archivos de la cámara {s['current']} ya guardados en la base: **{n}**. "
                       "Si cerrás el programa, la próxima vez sigue desde ahí.")
            if st.button("⏹ Detener al terminar el archivo actual"):
                jobs.request_stop()
            st.caption("Podés ir revisando en 🔍 Revisar los eventos que ya están listos.")
        else:
            st.success(f"Procesamiento {s['msg'].lower()}.")
        for line in s["log"]:
            st.write(line)


status_box()

loc = folder_input("Carpeta o enlace", "loc_proc", placeholder="D:\\Campaña 2026-12   o   https://www.dropbox.com/home/Mi reserva/Campaña 2026-12")
mode = st.radio("¿Cómo se identifica la cámara?", ["Cada subcarpeta es una cámara (nombre = ID)", "Toda la carpeta es de una cámara"],
                horizontal=True)
cams = db.df("SELECT id FROM cameras ORDER BY id")["id"].tolist()
cam_id = None
if mode.startswith("Toda"):
    cam_id = st.selectbox("Cámara", cams + ["(nueva)"]) if cams else "(nueva)"
    if cam_id == "(nueva)":
        cam_id = st.text_input("ID de la cámara nueva", placeholder="CAM01")

if loc:
    kind, value = storage.parse_location(loc)
    if kind != "local" and not storage.dropbox_configured():
        st.error("Todavía no está conectada la cuenta de Dropbox. Andá a la página ☁️ Dropbox.")
        st.stop()
    if kind == "local" and not __import__("pathlib").Path(value).is_dir():
        st.error("No encuentro esa carpeta. Si es de Dropbox, pegá la dirección completa que ves en dropbox.com.")
        st.stop()
    try:
        with st.spinner("Revisando la carpeta…"):
            if mode.startswith("Toda"):
                items = storage.list_media(kind, value)
                plan = [(loc if kind == "local" else ("dbx:" + value if kind == "dbx" else "dbxlink:" + value), cam_id, items)]
            else:
                plan = []
                for name, sub in storage.list_subfolders(kind, value):
                    items = storage.list_media_at(kind, sub)
                    if items:
                        plan.append((sub if kind == "local" else ("dbx:" + sub if kind == "dbx" else "dbxlink:" + sub), name, items))
    except Exception as exc:
        st.error(f"No pude leer esa ubicación: {exc}")
        st.stop()
    reg = archivos.Registro()
    rows = [{"Cámara": c, "Archivos": len(it), "Ya procesados": sum(reg.procesado(i) for i in it),
             "GB": round(sum(i.size for i in it) / 1e9, 2)} for _, c, it in plan]
    if not rows:
        st.warning("No encontré fotos ni videos ahí (¿elegiste bien si hay subcarpetas por cámara?).")
        st.stop()
    st.dataframe(rows, hide_index=True)
    pend = sum(r["Archivos"] - r["Ya procesados"] for r in rows)
    st.caption(f"{pend} archivos por procesar. Sin placa de video: ~3 s por foto y ~25 s por video de 15 s.")
    movidos = sum(reg.parecido(i) and not reg.procesado(i) for _, _, it in plan for i in it)
    if movidos:
        st.info(f"{movidos} archivos pueden ser los mismos que ya procesaste desde otra carpeta. Al procesar, el programa "
                "compara el contenido: los que ya estaban no se repiten.")
    if mid := external.active():
        st.caption(f"Especies: se reconocen con el modelo agregado **{external.available()[mid]['nombre']}** (se cambia en 🧩 Modelo).")
    if st.button("▶️ Procesar", type="primary", disabled=jobs.status()["running"] or pend == 0
                 or (mode.startswith("Toda") and not cam_id)):
        jobs.start([(l, c) for l, c, _ in plan])
        st.rerun()
