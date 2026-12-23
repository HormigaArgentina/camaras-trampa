import pandas as pd
import streamlit as st

from core import db
from core.species import species_csv_path
from core.ui import page

page("Configuración", "⚙️")

tab1, tab2, tab3 = st.tabs(["📷 Cámaras", "🐾 Lista de especies", "🔧 Parámetros"])

with tab1:
    st.caption("Las fechas de instalación y retiro definen el esfuerzo de muestreo (días-cámara). "
               "Si se dejan vacías, se usa el primer y último archivo de cada cámara. "
               "Las coordenadas (grados decimales, ej. -30.25) permiten calcular amanecer y atardecer.")
    cams = db.df("SELECT id, sitio, lat, lon, area_focal_m2, fecha_inicio, fecha_fin, notas FROM cameras ORDER BY id")
    for c in ("fecha_inicio", "fecha_fin"):
        cams[c] = pd.to_datetime(cams[c], errors="coerce")
    edited = st.data_editor(
        cams, num_rows="dynamic", width="stretch", key="cams",
        column_config={
            "id": st.column_config.TextColumn("ID cámara", required=True),
            "sitio": "Sitio / ambiente",
            "lat": st.column_config.NumberColumn("Latitud", format="%.5f"),
            "lon": st.column_config.NumberColumn("Longitud", format="%.5f"),
            "area_focal_m2": st.column_config.NumberColumn(
                "Área focal (m²)", format="%.2f", min_value=0.0,
                help="Superficie del área focal delante de la cámara, para la densidad por el modelo REST"),
            "fecha_inicio": st.column_config.DatetimeColumn("Instalación"),
            "fecha_fin": st.column_config.DatetimeColumn("Retiro"),
            "notas": "Notas",
        })
    if st.button("💾 Guardar cámaras", type="primary"):
        for _, r in edited.dropna(subset=["id"]).iterrows():
            f = lambda v: None if pd.isna(v) else str(v)
            db.upsert_camera(str(r["id"]).strip(), f(r["sitio"]) or "", None if pd.isna(r["lat"]) else float(r["lat"]),
                             None if pd.isna(r["lon"]) else float(r["lon"]), f(r["fecha_inicio"]), f(r["fecha_fin"]),
                             f(r["notas"]) or "")
            with db.session() as con:
                con.execute("UPDATE cameras SET area_focal_m2=? WHERE id=?",
                            (None if pd.isna(r["area_focal_m2"]) else float(r["area_focal_m2"]), str(r["id"]).strip()))
        st.success("Cámaras guardadas.")

with tab2:
    st.caption("Esta lista es la que usa la IA para reconocer. Agregá las especies esperables en el lugar. "
               "**guardar_imagen = 0** → la especie se registra en la planilla pero sus imágenes no se exportan "
               "(ganado, perros, etc.). La columna *prompt* es opcional (texto en inglés para el modelo).")
    sp = pd.read_csv(species_csv_path(), dtype=str).fillna("")
    sp["guardar_imagen"] = sp["guardar_imagen"].isin(["1", "si", "sí", "true", "True"])
    sp_ed = st.data_editor(sp, num_rows="dynamic", width="stretch", key="sp",
                           column_config={"guardar_imagen": st.column_config.CheckboxColumn("guardar_imagen"),
                                          "grupo": st.column_config.SelectboxColumn(
                                              "grupo", options=["nativa", "exotica", "domestica", "otro"])})
    if st.button("💾 Guardar lista de especies", type="primary"):
        out = sp_ed.dropna(subset=["cientifico"]).copy()
        out = out[out["cientifico"].str.strip() != ""]
        out["guardar_imagen"] = out["guardar_imagen"].map(lambda v: "1" if v else "0")
        out.to_csv(db.SPECIES_PATH, index=False)
        from core import cloudsync
        cloudsync.push_db(db.WORKSPACE, force=True)
        st.cache_data.clear()
        st.success(f"{len(out)} especies guardadas. Para que la IA use la lista nueva en eventos ya procesados, "
                   "usá «Re-clasificar» en la página de Precisión y entrenamiento.")

with tab3:
    s = db.get_settings()
    c1, c2 = st.columns(2)
    thr = c1.slider("Umbral de detección de MegaDetector", 0.05, 0.9, float(s["umbral_deteccion"]), 0.05,
                    help="Confianza mínima para considerar que hay algo en la imagen. Más bajo = menos animales perdidos pero más falsos positivos.")
    gap = c1.number_input("Segundos máximos entre archivos de un mismo disparo", 10, 600, int(s["gap_evento_s"]))
    fps = c2.number_input("Cuadros por segundo analizados en video", 0.25, 5.0, float(s["video_fps_muestreo"]), 0.25,
                          help="1 cuadro/s es un buen equilibrio. Más cuadros = tiempo de permanencia más preciso, pero más lento.")
    ind = c2.number_input("Intervalo de independencia entre registros (min)", 1, 1440, int(s["intervalo_independencia_min"]))
    md = c1.selectbox("Modelo de detección", ["MDV5A", "MDV5B"], index=0 if s["modelo_md"] == "MDV5A" else 1)
    modos = {"Rápido (recomendado)": (960, 640), "Preciso (unas 3 veces más lento)": (1280, 1280)}
    actual = next((k for k, v in modos.items() if v == (s["md_tam_foto"], s["md_tam_video"])), "Rápido (recomendado)")
    modo = c2.radio("Velocidad del detector", list(modos), index=list(modos).index(actual),
                    help="Rápido analiza las fotos a 960 px y los cuadros de video a 640 px. "
                         "Preciso usa 1280 px: puede encontrar animales muy chicos o lejanos, pero tarda mucho más.")
    vmodos = {"inteligente": "Inteligente (recomendado): según lo que muestren las fotos",
              "completo": "Completo: analizar siempre todo el video"}
    vmodo = c1.radio("Análisis de los videos", list(vmodos), format_func=vmodos.get,
                     index=list(vmodos).index(s.get("video_modo", "inteligente")),
                     help="Inteligente: si las 3 fotos están claramente vacías, el video no se mira; si hay un animal seguro, "
                          "se mira un cuadro cada 2 s (y se afinan la entrada y la salida para la permanencia); "
                          "sólo si hay dudas se mira el video completo.")
    if st.button("💾 Guardar parámetros", type="primary"):
        db.set_setting("video_modo", vmodo)
        db.set_setting("umbral_deteccion", thr)
        db.set_setting("gap_evento_s", gap)
        db.set_setting("video_fps_muestreo", fps)
        db.set_setting("intervalo_independencia_min", ind)
        db.set_setting("modelo_md", md)
        db.set_setting("md_tam_foto", modos[modo][0])
        db.set_setting("md_tam_video", modos[modo][1])
        st.success("Parámetros guardados.")
