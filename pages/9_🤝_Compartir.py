import hashlib
import io

import pandas as pd
import streamlit as st

from core import db, guia, jobs, share
from core.desktop import is_desktop, open_original
from core.ui import page

page("Compartir registros", "🤝")
st.markdown("Pasale a otra persona **lo procesado, sin las fotos**: cámaras, registros, especies y revisiones en un solo archivo. "
            "Ella lo abre en esta misma página de su programa y puede ver los registros, el análisis y la planilla.")

tab_exp, tab_imp, tab_unir = st.tabs(["📤 Exportar", "📥 Importar", "🔗 Unir cámaras"],
                                     default=guia.pestana({"exportar": "📤 Exportar", "importar": "📥 Importar"}))
procesando = jobs.status()["running"]


def show_distintas(rows):
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def show_fechas(cams):
    if cams:
        st.warning("Hay registros fuera de las fechas de instalación y retiro de: " + ", ".join(cams) +
                   ". Corregilas en ⚙️ Configuración para que los días-cámara den bien.")


# ------------------------------------------------------------------ exportar
with tab_exp:
    cams = db.df("""SELECT c.id, c.uid, c.sitio, c.origen, COUNT(e.id) eventos, COALESCE(SUM(e.revisado),0) revisados
                    FROM cameras c LEFT JOIN events e ON e.camera_id=c.id GROUP BY c.id ORDER BY c.id""")
    if cams.empty:
        st.info("Todavía no hay cámaras cargadas.")
    else:
        autor = st.text_input("Tu nombre", value=db.get_settings().get("autor_compartir", ""),
                              help="Le aparece a la otra persona para saber de quién son los registros.")
        sel = st.multiselect("Cámaras", cams["id"].tolist(), default=cams["id"].tolist())
        coord = st.checkbox("Incluir las coordenadas de las cámaras", value=True)
        v = cams[cams["id"].isin(sel)]
        st.dataframe(pd.DataFrame({"Cámara": v["id"], "Identificador único": v["uid"].str[:8], "Sitio": v["sitio"],
                                   "Registros": v["eventos"], "Revisados": v["revisados"],
                                   "Compartida por": v["origen"].fillna("")}), hide_index=True, width="stretch")
        if st.button("📤 Crear archivo", type="primary", disabled=not sel or not autor.strip()):
            db.set_setting("autor_compartir", autor.strip())
            with st.spinner("Creando el archivo…"):
                data = share.export_data(autor, sel, coord)
                st.session_state["camtrap_out"] = share.write_file(
                    data, db.WORKSPACE / "compartidos" / share.default_filename(autor))
        if not autor.strip():
            st.caption("Escribí tu nombre para poder crear el archivo.")
        out = st.session_state.get("camtrap_out")
        if out is not None and out.exists():
            st.success(f"Listo: **{out.name}** ({out.stat().st_size / 1e6:.2f} MB). Mandáselo por mail, WhatsApp o Dropbox.")
            if is_desktop():
                st.caption(f"Está guardado en `{out.parent}`")
                if st.button("📂 Abrir la carpeta"):
                    open_original(str(out.parent))
            else:
                st.download_button("⬇️ Descargar", out.read_bytes(), out.name, "application/octet-stream")

# ------------------------------------------------------------------ importar
with tab_imp:
    if (r := st.session_state.get("camtrap_res")) is not None:
        st.success(f"Importado: {r['eventos_nuevos']} registros nuevos, {r['eventos_ya_estaban']} ya estaban, "
                   f"{r['revisiones_nuevas']} revisiones agregadas.")
        if r["especies_nuevas"]:
            st.info("Se agregaron a tu lista de especies: " + ", ".join(r["especies_nuevas"]))
        show_fechas(r["fuera_de_fechas"])
        st.caption(f"Antes de importar se guardó una copia de tu base en `{r['respaldo']}`")
    n_up = st.session_state.setdefault("camtrap_n", 0)
    up = st.file_uploader("Archivo que te pasaron (.camtrap)", key=f"camtrap_up{n_up}")
    if up is not None:
        st.session_state.pop("camtrap_res", None)
        raw = up.getvalue()
        key = hashlib.sha256(raw).hexdigest()
        if st.session_state.get("camtrap_key") != key:
            try:
                st.session_state["camtrap_data"] = share.read_file(io.BytesIO(raw))
                st.session_state["camtrap_key"] = key
            except ValueError as exc:
                st.error(str(exc))
                st.stop()
        data = st.session_state["camtrap_data"]
        st.markdown(f"**De {data['autor'] or 'autor sin nombre'}** · creado el {(data['creado'] or '')[:10]} · "
                    f"{len(data['camaras'])} cámaras · {len(data['eventos'])} registros")
        local = db.df("SELECT id FROM cameras ORDER BY id")["id"].tolist()
        dec = {}
        for c in share.suggest_cameras(data):
            if c["conocida"]:
                st.markdown(f"📷 **{c['id']}** · {c['eventos']} registros · ya la tenés como **{c['conocida']}**, se actualiza")
                continue
            ops = [share.NUEVA] + local
            dec[c["uid"]] = st.selectbox(
                f"📷 {c['id']} · {c['eventos']} registros", ops, index=ops.index(c["sugerida"]) if c["sugerida"] else 0,
                format_func=lambda o: "Es una cámara nueva para mí" if o == share.NUEVA else f"Es la misma que mi cámara {o}",
                key=f"cam_{key[:8]}_{c['uid']}")
            if c["sugerida"]:
                st.caption(f"Parece la misma que {c['sugerida']}: {c['motivo']}.")
            elif c["motivo"]:
                st.caption(f"Ya tenés una {c['id']}: {c['motivo']}. Si es otra, queda aparte con el nombre de quien la compartió.")
        modos = {"reciente": "La más reciente", "mio": "La mía", "archivo": "La del archivo"}
        modo = st.radio("Si un registro está revisado en los dos lados y no coincide, ¿cuál queda?", list(modos),
                        format_func=modos.get, horizontal=True)
        try:
            p = share.preview(data, dec, modo)
        except ValueError as exc:
            st.error(str(exc))
            st.stop()
        c = st.columns(4)
        c[0].metric("Registros nuevos", p["eventos_nuevos"])
        c[1].metric("Ya los tenías", p["eventos_ya_estaban"])
        c[2].metric("Revisiones que se agregan", p["revisiones_nuevas"])
        c[3].metric("Revisiones que no coinciden", len(p["distintas"]))
        show_distintas(p["distintas"])
        if procesando:
            st.warning("Esperá a que termine el procesamiento en curso para importar.")
        if st.button("📥 Importar", type="primary", disabled=procesando):
            with st.spinner("Importando los registros…"):
                st.session_state["camtrap_res"] = share.import_data(data, dec, modo)
            st.session_state["camtrap_n"] += 1
            st.session_state.pop("camtrap_key", None)
            st.rerun()

# ------------------------------------------------------------------ unir
with tab_unir:
    st.markdown("Si la misma cámara quedó cargada dos veces con nombres distintos, unilas. "
                "Los disparos que estén en las dos quedan una sola vez.")
    if (r := st.session_state.pop("unir_res", None)) is not None:
        st.success(f"Cámaras unidas: {r['eventos_movidos']} registros pasados, {r['eventos_repetidos']} estaban repetidos. "
                   f"Copia anterior de la base: `{r['respaldo']}`")
        show_distintas(r["distintas"])
        show_fechas(r["fuera_de_fechas"])
    ids = db.df("SELECT id FROM cameras ORDER BY id")["id"].tolist()
    if len(ids) < 2:
        st.info("Se necesitan al menos dos cámaras.")
    else:
        c1, c2 = st.columns(2)
        keep = c1.selectbox("Cámara que queda", ids)
        drop = c2.selectbox("Cámara que se une a ella y desaparece", [i for i in ids if i != keep])
        ok = st.checkbox(f"Confirmo que «{keep}» y «{drop}» son la misma cámara")
        if st.button("🔗 Unir", type="primary", disabled=not ok or procesando):
            with st.spinner("Uniendo las cámaras…"):
                st.session_state["unir_res"] = share.merge_cameras(keep, drop)
            st.rerun()
