import re
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from core import classifier as clf
from core import db, external, guia, jobs, training
from core.desktop import folder_input
from core.species import add_species, missing_species
from core.ui import label_options, page, species

page("Entrenar", "🧠")
st.markdown("Acá le enseñás al programa con fotos que ya tenés identificadas, y sumás lo que aprendieron otras personas. "
            "Estas fotos **no entran en los registros ni en los análisis**: sólo sirven para que la IA aprenda.")

sp_df = species()
_, fmt_lista = label_options()


def fmt(s):
    return fmt_lista(s) if s in set(sp_df["cientifico"]) else s


def show_result(s):
    if s["error"]:
        st.error(f"No se pudo terminar: {s['error']}")
        return
    r = s["result"]
    if not r:
        return
    f = r.get("fotos")
    if f:
        parts = [f"{f['nuevas']} fotos nuevas"]
        if f["repetidas"]:
            parts.append(f"{f['repetidas']} ya estaban")
        if f["corregidas"]:
            parts.append(f"{f['corregidas']} cambiaron de especie")
        if f["sin_animal"]:
            parts.append(f"en {f['sin_animal']} no se encontró ningún animal y no se usan")
        (st.warning if f["detenido"] else st.success)(
            ("Detenido. Lo aprendido hasta acá quedó guardado: " if f["detenido"] else "Fotos leídas: ") + ", ".join(parts) + ".")
        if f["errores"]:
            with st.expander(f"⚠️ {len(f['errores'])} fotos no se pudieron leer"):
                st.write(f["errores"][:200])
    m = r.get("metricas")
    if m is not None:
        if len(m.get("clases", {})) < 2:
            st.warning("Para entrenar hacen falta ejemplos de al menos 2 especies.")
        else:
            st.success(f"Modelo entrenado con {m['n_fotos']} fotos o eventos de {len(m['clases'])} especies. "
                       f"Se volvieron a clasificar {m.get('reclasificados', 0)} eventos pendientes.")


@st.fragment(run_every=2 if training.status()["running"] else None)
def status_box():
    s = training.status()
    if s["running"]:
        st.session_state["entrenando"] = True
        with st.container(border=True):
            st.progress(s["frac"], s["msg"])
            st.caption("Podés usar las otras páginas mientras tanto. Si cerrás el programa, al volver a elegir la misma "
                       "carpeta sigue desde donde quedó.")
            if st.button("⏹ Detener", disabled=s["stop"]):
                training.request_stop()
    elif st.session_state.pop("entrenando", False):
        st.rerun()   # terminó: refresca toda la página
    else:
        show_result(s)


status_box()
busy = training.status()["running"] or jobs.status()["running"]
if jobs.status()["running"]:
    st.info("Se están procesando fotos de las cámaras. Cuando termine vas a poder entrenar.")

# ---------------------------------------------------------------- cuánto acierta
model = clf.LocalModel.load(db.LOCAL_MODEL_PATH)
m = model.metrics if model.ready else {}
missing = missing_species(model.classes, sp_df["cientifico"]) if model.ready else []
if missing and not busy:
    with st.container(border=True):
        st.warning("El programa aprendió especies que no están en tu lista, y por eso **no las va a proponer** en tus cámaras. "
                   "Agregá las que puedan aparecer en tu zona.")
        chosen = st.multiselect("Especies para agregar", missing, default=missing)
        if st.button("➕ Agregar a la lista y volver a clasificar", type="primary", disabled=not chosen):
            add_species(chosen)
            training.start(None)
            st.rerun()
        st.caption("El nombre común y si se guardan sus imágenes se cambian en ⚙️ Configuración → Lista de especies.")
if external.active():
    st.info("Tus cámaras se están clasificando con un modelo agregado. Lo que entrenes acá se guarda y se usa cuando vuelvas "
            "al modelo del programa, en 🧩 Modelo.")
if "exactitud_cv" in m:
    st.subheader("Cuánto acierta")
    c = st.columns(3)
    c[0].metric("Sin entrenar", f"{m['exactitud_base']:.0%}" if "exactitud_base" in m else "–")
    c[1].metric("Con lo aprendido", f"{m['exactitud_cv']:.0%}",
                f"{(m['exactitud_cv'] - m['exactitud_base']) * 100:+.0f} puntos" if "exactitud_base" in m else None)
    c[2].metric("Fotos o eventos evaluados", m.get("n_fotos", "–"))
    st.caption("Se mide siempre con fotos que no se usaron para aprender, y las fotos tomadas en el mismo momento van juntas. "
               "En lugares nuevos, con otro fondo y otra vegetación, puede acertar menos.")
    if m.get("por_especie"):
        t = pd.DataFrame(m["por_especie"])
        t[["antes", "ahora"]] = (t[["antes", "ahora"]] * 100).round()
        t["especie"], t["confunde_con"] = t["especie"].map(fmt), t["confunde_con"].map(lambda v: fmt(v) if v else "")
        with st.expander("Ver por especie"):
            st.dataframe(t, hide_index=True, width="stretch", column_config={
                "especie": "Especie", "fotos": "Fotos o eventos",
                "antes": st.column_config.NumberColumn("Sin entrenar", format="%d %%"),
                "ahora": st.column_config.NumberColumn("Con lo aprendido", format="%d %%"),
                "confunde_con": "La confunde más con"})
            st.caption("Con menos de unas 20 fotos de una especie el porcentaje es muy poco preciso.")

tab_fotos, tab_compartir, tab_sumar = st.tabs(
    ["📷 Enseñarle con mis fotos", "📤 Compartir lo aprendido", "📥 Sumar lo de otros"],
    default=guia.pestana({"fotos": "📷 Enseñarle con mis fotos", "compartir": "📤 Compartir lo aprendido"}))

# ---------------------------------------------------------------- fotos propias
with tab_fotos:
    st.markdown("Elegí una carpeta con fotos ya identificadas. La especie puede estar:\n"
                "- en el **nombre de cada foto**, con tres letras del género y tres del epíteto: `CT4_20221110_0047_Lycgym.JPG`\n"
                "- o en una **subcarpeta por especie**, con el nombre común o el científico: `Carpincho`")
    loc = folder_input("Carpeta con las fotos", "loc_train", placeholder="D:\\Fotos identificadas")
    extra = st.session_state.setdefault("especies_extra", [])
    if loc and not Path(loc).is_dir():
        st.error("No encuentro esa carpeta.")
    elif loc:
        with st.spinner("Revisando la carpeta…"):
            auto, found = training.list_photos(loc)
        modes = {"nombre": "En el nombre de cada foto", "carpeta": "En el nombre de la subcarpeta"}
        by = st.radio("¿Dónde está la especie?", list(modes), index=list(modes).index(auto), format_func=modes.get,
                      horizontal=True, key=f"by_{loc}")
        if by != auto:
            _, found = training.list_photos(loc, by)
        if not found:
            st.warning("No encontré fotos identificadas de esa forma.")
        else:
            in_list = sp_df["cientifico"].tolist()
            known = in_list + sorted((set(training.summary()["especie"]) | set(extra)) - set(in_list))
            suggested, notes = {}, {}
            for n in found:
                if by == "carpeta":
                    suggested[n] = training.suggest_species(n, sp_df)
                    sure = True
                else:
                    suggested[n], sure = training.suggest_code(n, known)
                notes[n] = ("⚠️ Sin reconocer: elegí la especie" if suggested[n] is None
                            else "✅ Reconocida" if sure else "⚠️ Parecida: confirmá si es ésta")
            options = ["No usar"] + known + sorted({s for s in suggested.values() if s} - set(known))
            col = "Código" if by == "nombre" else "Carpeta"
            st.markdown(f"**Revisá qué especie es cada {col.lower()}**, sobre todo las marcadas con ⚠️. "
                        "Las que quedan en «No usar» se saltean.")
            order = sorted(found, key=lambda n: (notes[n].startswith("✅"), n))
            table = st.data_editor(
                pd.DataFrame({col: order, "Fotos": [len(found[n]) for n in order],
                              "Especie": [suggested[n] or "No usar" for n in order], "Estado": [notes[n] for n in order]}),
                hide_index=True, width="stretch", disabled=[col, "Fotos", "Estado"], key=f"map_{loc}_{by}",
                column_config={"Especie": st.column_config.SelectboxColumn("Especie", options=options, required=True)})
            with st.expander("¿Falta una especie en las opciones?"):
                c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
                new = c1.text_input("Nombre científico", placeholder="Tapirus terrestris")
                if c2.button("Agregar a las opciones", width="stretch"):
                    if training.is_scientific(new):
                        if new.strip() not in options:
                            extra.append(new.strip())
                        st.rerun()
                    else:
                        st.warning("Escribí género y especie, con mayúscula sólo en el género.")
                st.caption("La IA sólo propone en tus cámaras las especies de tu lista. Al terminar de entrenar vas a poder agregar "
                           "las que falten.")
            mapping = {r[col]: r["Especie"] for _, r in table.iterrows() if r["Especie"] != "No usar"}
            n = sum(len(found[k]) for k in mapping)
            st.caption(f"{n} fotos de {len(set(mapping.values()))} especies. Sin placa de video tarda entre 1 y 3 segundos "
                       f"por foto: entre {max(1, n // 60)} y {max(1, n * 3 // 60)} minutos.")
            if st.button("🧠 Aprender de estas fotos", type="primary", disabled=busy or not n):
                training.start(loc, mapping, by)
                st.rerun()

    own = training.summary().query("aporte == ''")
    if len(own):
        with st.expander(f"Lo que ya le enseñaste: {own['fotos'].sum()} fotos de {len(own)} especies"):
            st.dataframe(own.assign(especie=own["especie"].map(fmt))[["especie", "fotos"]], hide_index=True, width="stretch",
                         column_config={"especie": "Especie", "fotos": "Fotos"})

# ---------------------------------------------------------------- compartir
with tab_compartir:
    st.markdown("Genera un archivo con lo que aprendió el programa. Lleva la especie y una descripción numérica de cada animal. "
                "**No lleva las fotos, ni los nombres de archivo, ni las fechas, ni los lugares.**")
    st.caption("Incluye tus fotos de entrenamiento y los eventos que revisaste uno por uno. Los aceptados en bloque quedan afuera.")
    autor = st.text_input("Tu nombre o institución", help="Va dentro del archivo, para saber de quién es cada aporte.")
    todo = st.checkbox("Incluir también lo que sumé de otras personas",
                       help="Marcalo para armar un archivo común con los aportes de todos. Si es para mandar sólo tu aporte, dejalo sin marcar.")
    if st.button("Generar archivo", type="primary", disabled=not autor.strip()):
        try:
            st.session_state["paquete"] = training.export_package(autor, todo)
        except ValueError as exc:
            st.session_state.pop("paquete", None)
            st.warning(str(exc))
    if "paquete" in st.session_state:
        data, info = st.session_state["paquete"]
        name = re.sub(r"\W+", "_", info["autor"]).strip("_") or "aporte"
        st.download_button(f"⬇️ Descargar ({len(data) / 1e6:.1f} MB)", data, f"aprendizaje_{name}_{date.today():%Y%m%d}.zip",
                           "application/zip")
        st.caption(f"{info['fotos']} fotos o eventos de {info['especies']} especies, a nombre de {info['autor']}.")

# ---------------------------------------------------------------- sumar
with tab_sumar:
    st.markdown("**Modelo común.** Lo que aprendió el programa con los aportes de todos, publicado en GitHub.")
    if st.button("⬇️ Bajar la última versión y entrenar", disabled=busy):
        try:
            with st.spinner("Bajando…"):
                st.session_state["sumado"] = training.update_common()
            training.start(None)
            st.rerun()
        except ValueError as exc:
            st.warning(str(exc))
    st.markdown("**Aporte de una persona.** Cargá el archivo de aprendizaje que te pasó otra persona. Se suma a lo tuyo y no reemplaza nada. "
                "Si después no te convence, lo podés quitar.")
    up = st.file_uploader("Archivo de aprendizaje (.zip)", type="zip")
    if up is not None:
        try:
            info, rows, _ = training.read_package(up.getvalue())
            tab = pd.DataFrame(rows, columns=["foto", "especie", "grupo"]).groupby("especie")["foto"].nunique()
            st.write(f"Aporte de **{info.get('autor') or 'Sin nombre'}**: {tab.sum()} fotos o eventos de {len(tab)} especies.")
            st.dataframe(tab.sort_values(ascending=False).rename("Fotos o eventos").rename_axis("Especie").rename(index=fmt))
            if st.button("📥 Sumar y entrenar", type="primary", disabled=busy):
                r = training.import_package(up.getvalue())
                st.session_state["sumado"] = r
                if r["nuevas"]:
                    training.start(None)
                st.rerun()
        except ValueError as exc:
            st.error(str(exc))
    if r := st.session_state.get("sumado"):
        st.info(f"{r['nuevas']} ejemplos nuevos, {r['repetidas']} ya los tenías."
                + (f" En {r['en_desacuerdo']} la especie no coincide con la tuya: quedó la tuya." if r["en_desacuerdo"] else ""))
    others = training.summary().query("aporte != ''").groupby("aporte").agg(fotos=("fotos", "sum"), especies=("especie", "nunique"))
    if len(others):
        st.markdown("**Aportes sumados**")
        for name, row in others.iterrows():
            c1, c2 = st.columns([5, 1], vertical_alignment="center")
            c1.write(f"{name}: {row['fotos']} fotos o eventos de {row['especies']} especies")
            if c2.button("Quitar", key=f"del_{name}", disabled=busy, width="stretch"):
                training.delete_contribution(name)
                st.session_state.pop("sumado", None)
                training.start(None)
                st.rerun()
