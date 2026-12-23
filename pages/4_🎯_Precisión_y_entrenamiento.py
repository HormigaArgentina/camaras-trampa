import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st

from core import classifier as clf
from core import db, training
from core.species import SPECIAL, VACIO
from core.ui import label_options, page

page("Precisión y entrenamiento", "🎯")
PAGINA_ENTRENAR = "pages/8_🧠_Entrenar.py"
_, fmt = label_options()

st.markdown("La precisión se mide comparando lo que propuso la IA **antes** de la revisión con lo que decidió el experto. "
            "No se cuentan los eventos aceptados en bloque (serían una comparación de la IA consigo misma).")

ev = db.df("SELECT * FROM events WHERE revisado=1 AND COALESCE(revisor,'') NOT LIKE '%(bloque)%'")
if ev.empty:
    st.info("Todavía no hay eventos revisados uno por uno. Revisá algunos en la página 🔍 Revisar y volvé.")
else:
    # ---------- detector
    st.subheader("1 · Detección: ¿hay algo en el evento?")
    truth = ev["especie"] != VACIO
    pred = ev["md_estado"] != "vacio"
    tp, fp = int((truth & pred).sum()), int((~truth & pred).sum())
    fn, tn = int((truth & ~pred).sum()), int((~truth & ~pred).sum())
    c = st.columns(4)
    c[0].metric("Eventos evaluados", len(ev))
    c[1].metric("Sensibilidad", f"{tp / (tp + fn):.0%}" if tp + fn else "–",
                help="De los eventos que tenían algo, qué proporción detectó el sistema (lo importante: no perder registros).")
    c[2].metric("Precisión", f"{tp / (tp + fp):.0%}" if tp + fp else "–",
                help="De los eventos que el sistema marcó con algo, cuántos realmente tenían algo.")
    c[3].metric("Registros perdidos", fn, help="Eventos con animal que el detector marcó como vacíos. Bajar el umbral si son muchos.")

    # ---------- especies
    st.subheader("2 · Reconocimiento de especie")
    sp = ev[(ev["md_estado"] == "animal") & ~ev["especie"].isin(SPECIAL)].copy()
    if sp.empty:
        st.info("Aún no hay eventos con especie confirmada.")
    else:
        sp["acierto"] = sp["pred_especie"] == sp["especie"]
        c = st.columns(3)
        c[0].metric("Eventos con especie", len(sp))
        c[1].metric("Exactitud global", f"{sp['acierto'].mean():.0%}")
        hi = sp[sp["pred_conf"] >= 0.85]
        c[2].metric("Exactitud cuando la IA dice ≥85 %", f"{hi['acierto'].mean():.0%}" if len(hi) else "–",
                    help=f"Basado en {len(hi)} eventos")

        st.markdown("**¿Se puede confiar en el % que muestra la IA?** (calibración)")
        bins = [0, 0.5, 0.7, 0.85, 0.95, 1.0001]
        sp["rango"] = pd.cut(sp["pred_conf"], bins, labels=["<50 %", "50–70 %", "70–85 %", "85–95 %", "≥95 %"], right=False)
        cal = sp.groupby("rango", observed=False).agg(eventos=("acierto", "size"), aciertos=("acierto", "sum"))
        cal["exactitud real"] = (cal["aciertos"] / cal["eventos"]).map(lambda v: f"{v:.0%}" if v == v else "–")
        st.dataframe(cal, width="stretch")

        rows = []
        for s in sorted(set(sp["especie"]) | set(sp["pred_especie"])):
            t, p = sp["especie"] == s, sp["pred_especie"] == s
            tp_ = int((t & p).sum())
            rows.append({"Especie": fmt(s), "Eventos reales": int(t.sum()), "Propuestos por IA": int(p.sum()),
                         "Precisión": tp_ / p.sum() if p.sum() else np.nan, "Sensibilidad": tp_ / t.sum() if t.sum() else np.nan})
        st.dataframe(pd.DataFrame(rows).style.format({"Precisión": "{:.0%}", "Sensibilidad": "{:.0%}"}, na_rep="–"),
                     width="stretch", hide_index=True)
        cm = pd.crosstab(sp["especie"].map(fmt), sp["pred_especie"].map(fmt))
        fig = px.imshow(cm, text_auto=True, color_continuous_scale="Greens", aspect="auto",
                        labels={"x": "Propuesta de la IA", "y": "Decisión del experto", "color": "eventos"})
        st.plotly_chart(fig, width="stretch")

st.divider()
st.subheader("3 · Entrenamiento")
local = clf.LocalModel.load(db.LOCAL_MODEL_PATH)
if local.ready:
    m = local.metrics
    st.success(f"Modelo entrenado con {m.get('n_fotos', local.n_train)} fotos o eventos de {len(local.classes)} especies."
               + (f" Acierto estimado con fotos que no usó para aprender: **{m['exactitud_cv']:.0%}**." if "exactitud_cv" in m else ""))
else:
    st.info("Todavía no hay modelo entrenado, o se entrenó con una versión anterior del programa. "
            "Hacen falta ejemplos de al menos 2 especies.")
st.page_link(PAGINA_ENTRENAR, label="Entrenar con fotos propias, compartir o sumar aportes", icon="🧠")
busy = training.status()["running"]
if busy:
    st.info("Hay un entrenamiento en marcha.")

c1, c2 = st.columns(2)
if c1.button("🧠 Re-entrenar con lo revisado", type="primary", disabled=busy):
    training.start(None)
    st.switch_page(PAGINA_ENTRENAR)   # ahí se ve el avance y el resultado
if c2.button("🔄 Re-clasificar eventos pendientes", disabled=busy):
    from core.pipeline import classify_events

    with st.spinner("Re-clasificando…"):
        n = classify_events(None, only_unreviewed=True)
    st.success(f"{n} eventos re-clasificados.")
