import io
from datetime import date

import pandas as pd
import streamlit as st

from core import export
from core.ui import page

page("Listado de archivos", "📋")
st.markdown("Todos los archivos procesados de las cámaras, uno por fila, con lo que se le asignó a cada uno. "
            "**También figuran los que no tenían nada.**")

tab = export.files_table()
if tab.empty:
    st.info("Todavía no hay archivos procesados.")
    st.stop()

c1, c2, c3, c4 = st.columns(4)
f_cam = c1.multiselect("Cámara", sorted(tab["Cámara"].unique()), placeholder="Todas")
f_sp = c2.multiselect("Asignado", tab["Asignado"].value_counts().index.tolist(), placeholder="Todo")
f_or = c3.multiselect("Quién lo decidió", [o for o in export.ORIGENES if (tab["Quién lo decidió"] == o).any()], placeholder="Todos")
buscar = c4.text_input("Buscar por nombre de archivo", placeholder="DSCF0017").strip()

v = tab
if f_cam:
    v = v[v["Cámara"].isin(f_cam)]
if f_sp:
    v = v[v["Asignado"].isin(f_sp)]
if f_or:
    v = v[v["Quién lo decidió"].isin(f_or)]
if buscar:
    v = v[v["Archivo"].fillna("").str.contains(buscar, case=False, regex=False)]

vacios = v["Asignado"] == export.SIN_NADA
sin_clasificar = v["Asignado"] == export.SIN_CLASIFICAR
sin_revisar = v["Quién lo decidió"].isin(export.ORIGENES[3:])
c = st.columns(4)
c[0].metric("Archivos", len(v))
c[1].metric("Con algo asignado", int((~vacios & ~sin_clasificar).sum()))
c[2].metric("Sin nada", int(vacios.sum()))
c[3].metric("Falta revisar", int(sin_revisar.sum()))

st.dataframe(v, width="stretch", hide_index=True, height=560,
             column_config={"Confianza de la IA (%)": st.column_config.NumberColumn(format="%d %%")})
st.caption("La especie se asigna al disparo completo (sus fotos y su video). Por eso un archivo puede tener especie aunque en ése "
           "no se vea el animal: la columna «En este archivo» lo aclara. Los archivos que no se pudieron leer no aparecen acá: "
           "se avisan en 📥 Procesar.")


@st.cache_data(show_spinner="Preparando la descarga…", max_entries=3)
def excel(df: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        df.to_excel(xw, sheet_name="Listado", index=False)
        ws = xw.sheets["Listado"]
        ws.freeze_panes, ws.auto_filter.ref = "A2", ws.dimensions
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = min(45, 2 + max(len(str(x.value or "")) for x in col[:200]))
    return buf.getvalue()


d1, d2, _ = st.columns([1, 1, 2])
nombre = f"listado_archivos_{date.today():%Y%m%d}"
d1.download_button("⬇️ Descargar en Excel", lambda: excel(v), f"{nombre}.xlsx", width="stretch", type="primary",
                   mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
d2.download_button("⬇️ Descargar en CSV", v.to_csv(index=False).encode("utf-8-sig"), f"{nombre}.csv", "text/csv", width="stretch")
st.caption("Se descarga lo que muestra la tabla, con los filtros que elegiste.")
