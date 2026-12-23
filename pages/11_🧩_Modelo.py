import pandas as pd
import streamlit as st

from core import classifier as clf
from core import db, external, jobs, training
from core.pipeline import classify_events
from core.species import add_species
from core.ui import label_options, page, species

page("Modelo", "🧩")
st.markdown("Acá elegís con qué modelo se reconocen las especies. El detector, que busca si hay un animal en la imagen, es siempre el mismo.")

sp_df = species()
_, fmt = label_options()
models = external.available()
chosen = external.active()


@st.fragment(run_every=2 if training.status()["running"] else None)
def status_box():
    s = training.status()
    if s["running"]:
        st.session_state["modelo_tarea"] = True
        st.progress(s["frac"], s["msg"])
        st.caption("Podés usar las otras páginas mientras tanto.")
    elif st.session_state.pop("modelo_tarea", False):
        st.rerun()   # terminó: refresca toda la página
    elif s["error"]:
        st.error(f"No se pudo terminar: {s['error']}")
    elif "reclasificados" in (s["result"] or {}):
        st.success(f"Listo: se volvieron a clasificar {s['result']['reclasificados']} eventos pendientes.")


status_box()
busy = training.status()["running"] or jobs.status()["running"]
if jobs.status()["running"]:
    st.info("Se están procesando fotos de las cámaras. Cuando termine vas a poder cambiar de modelo.")


def reclassify():
    training.run_task(lambda prog: {"reclasificados": classify_events(None, only_unreviewed=True, progress=prog)})


# ---------------------------------------------------------------- elegir
st.subheader("Modelo en uso")
name = st.radio("Modelo", ["", *models], index=["", *models].index(chosen or ""), disabled=busy, label_visibility="collapsed",
                format_func=lambda k: f"{models[k]['nombre']} (agregado, {len(models[k]['especies'])} especies)" if k
                else "Modelo del programa: BioCLIP 2 más lo aprendido en 🧠 Entrenar")
if name != (chosen or ""):
    if st.button("Usar este modelo y volver a clasificar lo pendiente", type="primary", disabled=busy):
        external.select(name or None)
        reclassify()
        st.rerun()
st.caption("Lo que ya revisaste no cambia. Sólo se vuelven a proponer especies en los eventos pendientes.")

local = clf.LocalModel.load(db.LOCAL_MODEL_PATH)
if not name:
    if local.ready and "exactitud_cv" in local.metrics:
        st.markdown(f"Acierto estimado: **{local.metrics['exactitud_cv']:.0%}**, con {local.metrics['n_fotos']} fotos o eventos que no usó para aprender.")
else:
    m = models[name]
    resolved = external.resolve(m["especies"], sp_df)
    out = [e for e, r in zip(m["especies"], resolved) if r is None]
    st.markdown(f"Reconoce **{len(set(resolved) - {None})}** de las {len(sp_df)} especies de tu lista.")
    if out:
        with st.expander(f"⚠️ Especies del modelo que no están en tu lista: {len(out)}"):
            st.caption("Si lo más probable es una de éstas, el evento queda como «No identificado». Agregá las que puedan aparecer en tu zona.")
            sci = [e for e in (o.replace("_", " ").strip() for o in out) if training.is_scientific(e)]
            pick = st.multiselect("Especies para agregar a tu lista", sci) if sci else []
            if st.button("➕ Agregar a la lista", disabled=busy or not pick):
                add_species(pick)
                if name == chosen:
                    reclassify()
                st.rerun()
            st.dataframe(pd.DataFrame({"Especie del modelo": out}), hide_index=True, width="stretch")
    c1, c2 = st.columns(2)
    if c1.button("🎯 Medir el acierto en lo que ya revisé", disabled=busy, width="stretch"):
        training.run_task(lambda prog, k=name: {"evaluacion": external.evaluate(k, prog)})
        st.rerun()
    if c2.button("🗑️ Quitar este modelo", disabled=busy, width="stretch"):
        external.delete(name)
        if name == chosen:
            reclassify()
        st.rerun()
    r = (training.status()["result"] or {}).get("evaluacion")
    if r and r["modelo"] == name:
        if r["eventos"]:
            st.metric(f"Acierto en {r['eventos']} eventos revisados uno por uno", f"{r['aciertos'] / r['eventos']:.0%}")
            st.caption("Con menos de unos 50 eventos el porcentaje es muy poco preciso.")
        else:
            st.info("Todavía no hay eventos con animales revisados uno por uno.")

# ---------------------------------------------------------------- agregar
st.divider()
st.subheader("Agregar un modelo")
with st.expander("📋 Qué formato tiene que tener", expanded=not models):
    st.markdown("""
Hacen falta dos cosas:

1. **El modelo en formato ONNX** (`.onnx`), en un solo archivo.
2. **La lista de especies** (`.txt`), una por línea y **en el mismo orden** en que las devuelve el modelo. Conviene el nombre científico.

| | Mínimo que tiene que cumplir |
|---|---|
| Tipo | Clasificador de imágenes: dice qué especie es, no dónde está |
| Entrada | Una sola imagen en color, `float32`, N×3×alto×ancho o N×alto×ancho×3 |
| Tamaño | Cualquiera hasta 2048 píxeles. Lo habitual es 224×224 |
| Salida | Un puntaje o probabilidad por especie, N×especies |
| Especies | Al menos 2, tantas como puntajes devuelve el modelo |

El programa le pasa el **recorte del animal**, no la foto entera. Conviene que el modelo se haya entrenado con recortes.

No se aceptan `.pt`, `.pth`, `.pkl` ni `.h5`, porque al abrirlos pueden ejecutar código de quien los hizo. Se convierten así:
""")
    st.code("""# PyTorch
torch.onnx.export(modelo.eval(), torch.zeros(1, 3, 224, 224), "modelo.onnx",
                  input_names=["imagen"], output_names=["puntajes"], dynamo=False,
                  dynamic_axes={"imagen": {0: "n"}, "puntajes": {0: "n"}})""", language="python")
    st.code("""# YOLO de clasificación (elegí «0 a 1» en los colores)
yolo export model=best.pt format=onnx""", language="bash")
    st.download_button("⬇️ Ejemplo de lista de especies", "Cerdocyon thous\nLycalopex gymnocercus\nAxis axis\n", "especies.txt")

up = st.file_uploader("Modelo (.onnx)", type="onnx")
up_sp = st.file_uploader("Lista de especies (.txt)", type=["txt", "csv"])
c1, c2 = st.columns(2)
nombre = c1.text_input("Nombre del modelo", placeholder="Zorros del Litoral v1")
norm = c2.selectbox("Cómo espera los colores", list(external.NORMALIZACION),
                    help="Tiene que ser igual a como se entrenó. Lo más común en PyTorch es ImageNet; en YOLO, «0 a 1».")
if up is not None and up_sp is not None:
    try:
        names = external.parse_species(up_sp.getvalue().decode("utf-8", errors="replace"))
        rec = external.resolve(names, sp_df)
        st.dataframe(pd.DataFrame({"Orden": range(1, len(names) + 1), "En el modelo": names,
                                   "En tu lista": [fmt(r) if r else "— no está —" for r in rec]}),
                     hide_index=True, width="stretch", height=240)
        if st.button("Comprobar y agregar", type="primary", disabled=busy or not nombre.strip()):
            with st.spinner("Comprobando el modelo…"):
                external.add(up.getvalue(), names, nombre, norm)
            st.session_state["modelo_agregado"] = nombre.strip()
            st.rerun()
    except ValueError as exc:
        st.error(str(exc))
if n := st.session_state.pop("modelo_agregado", None):
    st.success(f"«{n}» quedó agregado. Elegilo arriba, en Modelo en uso.")
