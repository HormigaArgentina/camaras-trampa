"""Inicio guiado: «¿Qué querés hacer hoy?» y los recorridos paso a paso.

Un recorrido es una lista de pasos, y cada paso es una página que ya existe. Mientras hay uno en
marcha, core/ui.page() muestra arriba de la página una franja con la pregunta del paso, lo que
falta y los botones para avanzar. El menú completo sigue disponible siempre.

El manual y la Ayuda usan estos mismos textos (RECORRIDOS).
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable

import streamlit as st

from . import db, jobs, training

INICIO = "Inicio.py"
CONFIGURACION = "pages/1_⚙️_Configuración.py"
PROCESAR = "pages/2_📥_Procesar.py"
REVISAR = "pages/3_🔍_Revisar.py"
ANALISIS = "pages/5_📊_Análisis.py"
EXPORTAR = "pages/6_💾_Exportar.py"
ENTRENAR = "pages/8_🧠_Entrenar.py"
COMPARTIR = "pages/9_🤝_Compartir.py"
AYUDA = "pages/12_❓_Ayuda.py"
RAIZ = Path(__file__).resolve().parent.parent

# Título con que cada página llama a ui.page(): así se sabe si la persona está en la página del paso
TITULOS = {
    CONFIGURACION: "Configuración", PROCESAR: "Procesar fotos y videos", REVISAR: "Revisión experta",
    ANALISIS: "Análisis de biodiversidad", EXPORTAR: "Exportar", ENTRENAR: "Entrenar", COMPARTIR: "Compartir registros",
}


# ------------------------------------------------------------------ situación del proyecto
def situacion() -> dict:
    """Lo que hay hecho y lo que falta, en números."""
    e = db.df("""SELECT COUNT(*) eventos, COALESCE(SUM(revisado),0) revisados,
                 COALESCE(SUM(revisado=0 AND COALESCE(md_estado,'')<>'vacio'),0) pendientes,
                 COALESCE(SUM(revisado=0 AND md_estado='vacio'),0) vacios FROM events""").iloc[0]
    cams = db.df("SELECT id, fecha_inicio, fecha_fin, lat, lon FROM cameras ORDER BY id")
    sin_datos = cams[cams[["fecha_inicio", "fecha_fin", "lat", "lon"]].isna().any(axis=1)]["id"].tolist()
    return {**{k: int(v) for k, v in e.items()},
            "archivos": int(db.df("SELECT COUNT(*) n FROM media")["n"][0]),
            "camaras": len(cams), "camaras_sin_datos": sin_datos,
            "procesando": jobs.status()["running"], "entrenando": training.status()["running"]}


@lru_cache
def _svg(nombre: str) -> str:
    return base64.b64encode((RAIZ / "recursos" / "dibujos" / f"{nombre}.svg").read_bytes()).decode()


def dibujo(nombre: str) -> None:
    """Va incrustado en la página: en la ventana de Windows los archivos servidos aparte a veces no se ven."""
    st.markdown(f'<img src="data:image/svg+xml;base64,{_svg(nombre)}" alt="" style="width:100%;display:block">',
                unsafe_allow_html=True)


def cuantos(n: int, uno: str, varios: str) -> str:
    return f"{n} {uno if n == 1 else varios}"


# Cada función devuelve (estado, mensaje). Estados: "falta", "espera", "listo", "nota".
def _procesar(s, guardado):
    if s["procesando"]:
        return "espera", "Se están procesando las fotos. Podés seguir al próximo paso mientras tanto."
    nuevos = s["archivos"] - guardado.get("archivos", 0)
    if nuevos > 0:
        return "listo", f"Listo: {cuantos(nuevos, 'archivo nuevo', 'archivos nuevos')}."
    return "falta", "Todavía no procesaste fotos nuevas."


def _camaras(s, guardado):
    if not s["camaras"]:
        return "falta", "Todavía no hay cámaras cargadas."
    if faltan := s["camaras_sin_datos"]:
        lista = ", ".join(faltan[:5]) + (f" y {len(faltan) - 5} más" if len(faltan) > 5 else "")
        return "falta", f"Faltan fechas o coordenadas en: {lista}."
    return "listo", "Todas las cámaras tienen sus fechas y coordenadas."


def _revisar(s, guardado):
    vacios = (f" Además hay {cuantos(s['vacios'], 'disparo vacío', 'disparos vacíos')}: se confirman juntos en "
              "«Acciones masivas».") if s["vacios"] else ""
    if s["pendientes"]:
        return "falta", f"Te {'queda' if s['pendientes'] == 1 else 'quedan'} " \
                        f"{cuantos(s['pendientes'], 'disparo', 'disparos')} por revisar.{vacios}"
    if not s["eventos"]:
        return "falta", "Todavía no hay nada para revisar."
    return "listo", f"No queda ningún disparo con animales por revisar.{vacios}"


def _aprender(s, guardado):
    if s["entrenando"]:
        return "espera", "El programa está aprendiendo. Podés seguir mientras tanto."
    return "nota", f"Llevás {cuantos(s['revisados'], 'disparo revisado', 'disparos revisados')}."


def _resultados(s, guardado):
    if not s["revisados"]:
        return "falta", "Los resultados salen de lo revisado, y todavía no revisaste ningún disparo."
    if s["pendientes"]:
        return "nota", f"Hay {cuantos(s['pendientes'], 'disparo', 'disparos')} sin revisar que no entran en los resultados."
    return "listo", "Está todo revisado."


def _entrenar(s, guardado):
    if s["entrenando"]:
        return "espera", "El programa está aprendiendo de tus fotos. Podés seguir mientras tanto."
    r = training.status()["result"] or {}
    if r.get("fotos"):
        return "listo", "Terminó. El resultado está acá abajo."
    return "nota", "El tiempo que tarda aparece antes de empezar."


# ------------------------------------------------------------------ recorridos
@dataclass(frozen=True)
class Paso:
    nombre: str                       # corto, para la lista de pasos
    pregunta: str
    ayuda: str                        # qué hacer en la página
    pagina: str
    dibujo: str                       # recursos/dibujos/<dibujo>.svg
    estado: Callable | None = None
    accion: str | None = None         # botón propio del paso: aprender de lo revisado
    pestana: str | None = None        # pestaña con que abre la página


@dataclass(frozen=True)
class Recorrido:
    dibujo: str
    titulo: str
    descripcion: str
    pasos: tuple[Paso, ...]


P_CAMARAS = Paso("Cámaras", "¿Dónde y cuándo estuvo cada cámara?",
                 "En la tabla de cámaras completá el sitio, las coordenadas y las fechas de instalación y retiro. "
                 "Después tocá **Guardar cámaras**.", CONFIGURACION, "camaras", _camaras)
P_REVISAR = Paso("Revisar", "¿Qué animal es?",
                 "Mirá cada disparo. Si la especie propuesta está bien, tocá **Guardar**. Si no, elegí la correcta antes de guardar.",
                 REVISAR, "revisar", _revisar)
P_RESULTADOS = Paso("Resultados", "¿Qué encontraste?",
                    "Empezá por la pestaña **Resumen**. Las demás son análisis más detallados.", ANALISIS, "resultados", _resultados)
P_PLANILLA = Paso("Planilla", "¿Querés guardar los datos en Excel?",
                  "Tocá **Generar planilla Excel** y después **Descargar**.", EXPORTAR, "planilla")

RECORRIDOS: dict[str, Recorrido] = {
    "campo": Recorrido("campo", "Volví del campo con fotos nuevas", "De las tarjetas a los resultados.", (
        Paso("Fotos", "¿Dónde están las fotos?",
             "Copiá cada tarjeta a la computadora, en una carpeta con el nombre de la cámara (CAM01, CAM02…), todas dentro de "
             "una misma carpeta, por ejemplo `Campaña 2026-12`. Elegí esa carpeta acá abajo y tocá **Procesar**.", PROCESAR, "campo", _procesar),
        P_CAMARAS, P_REVISAR, P_RESULTADOS, P_PLANILLA)),
    "revisar": Recorrido("revisar", "Seguir revisando", "Confirmar o corregir lo que propuso la IA.", (
        P_REVISAR,
        Paso("Aprender", "¿Querés que el programa aprenda de tus correcciones?",
             "Tocá **Aprender de lo que revisé**. Con eso propone mejor la próxima vez. Es opcional.",
             ENTRENAR, "entrenar", _aprender, accion="Aprender de lo que revisé"),
        P_RESULTADOS)),
    "resultados": Recorrido("resultados", "Ver resultados", "Abundancia, horarios de actividad, densidad y planilla.", (
        P_CAMARAS, P_RESULTADOS, P_PLANILLA)),
    "entrenar": Recorrido("entrenar", "Entrenar el modelo", "Enseñarle con fotos que ya identificaste.", (
        Paso("Enseñar", "¿Dónde están las fotos identificadas?",
             "Elegí la carpeta, confirmá qué especie es cada grupo y tocá **Aprender de estas fotos**.",
             ENTRENAR, "entrenar", _entrenar, pestana="fotos"),
        P_REVISAR)),
    # Los tres siguientes son las respuestas de «Compartir con alguien»
    "mandar": Recorrido("compartir", "Mandar mis registros", "Un archivo con lo procesado, sin las fotos.", (
        Paso("Mandar", "¿Qué cámaras querés compartir?",
             "Escribí tu nombre, elegí las cámaras y tocá **Crear archivo**. Después mandalo por mail o WhatsApp.",
             COMPARTIR, "compartir", pestana="exportar"),)),
    "abrir": Recorrido("compartir", "Abrir registros que me pasaron", "Sumar a mi programa lo que procesó otra persona.", (
        Paso("Abrir", "¿Dónde está el archivo que te pasaron?",
             "Cargá el archivo `.camtrap`, revisá el resumen y tocá **Importar**.", COMPARTIR, "compartir", pestana="importar"),
        P_RESULTADOS)),
    "aprendido": Recorrido("compartir", "Compartir lo que aprendió el programa", "Para que el de otra persona reconozca mejor.", (
        Paso("Compartir", "¿A nombre de quién va el archivo?",
             "Escribí tu nombre o institución, tocá **Generar archivo** y después **Descargar**. No lleva fotos ni lugares.",
             ENTRENAR, "compartir", pestana="compartir"),)),
}
COMPARTIR_OPCIONES = ("mandar", "abrir", "aprendido")
PRINCIPALES = tuple(k for k in RECORRIDOS if k not in COMPARTIR_OPCIONES)


# ------------------------------------------------------------------ recorrido en marcha
def actual() -> dict | None:
    """{'id', 'paso', 'archivos'} del recorrido en marcha en esta ventana, o None."""
    g = st.session_state.get("guia")
    return g if g and g["id"] in RECORRIDOS else None


def guardado() -> dict | None:
    """El último recorrido sin terminar: sobrevive al cierre del programa."""
    g = db.get_settings().get("recorrido")
    ok = isinstance(g, dict) and g.get("id") in RECORRIDOS and 0 <= g.get("paso", -1) < len(RECORRIDOS[g["id"]].pasos)
    return g if ok else None


def _fijar(g: dict | None) -> None:
    st.session_state["guia"] = g
    db.set_setting("recorrido", g)


def ir(g: dict) -> None:
    """Pone en marcha (o mueve) un recorrido y abre la página del paso."""
    _fijar(g)
    st.switch_page(RECORRIDOS[g["id"]].pasos[g["paso"]].pagina)


def empezar(rid: str) -> None:
    ir({"id": rid, "paso": 0, "archivos": situacion()["archivos"]})


def terminar(completo: bool) -> None:
    g = actual()
    if completo:
        _fijar(None)
        st.session_state["guia_terminado"] = RECORRIDOS[g["id"]].titulo
    else:
        st.session_state["guia"] = None   # queda guardado: el inicio ofrece retomarlo
    st.switch_page(INICIO)


def pestana(opciones: dict[str, str]) -> str | None:
    """Pestaña con que tiene que abrir la página, según el paso. opciones = {clave: nombre de la pestaña}."""
    g = actual()
    return opciones.get(RECORRIDOS[g["id"]].pasos[g["paso"]].pestana) if g else None


def franja(titulo_pagina: str) -> None:
    """Lo que ui.page() muestra debajo del título cuando hay un recorrido en marcha."""
    g = actual()
    if not g:
        return
    paso = RECORRIDOS[g["id"]].pasos[g["paso"]]
    if TITULOS[paso.pagina] != titulo_pagina:   # se fue a otra página por el menú
        if st.sidebar.button(f"Volver al paso «{paso.nombre}»", icon=":material/undo:", type="primary", width="stretch"):
            ir(g)
        return
    trabajando = jobs.status()["running"] or training.status()["running"]
    st.fragment(_franja, run_every=3 if trabajando else None)(g)


def _franja(g: dict) -> None:
    r = RECORRIDOS[g["id"]]
    k, n = g["paso"], len(r.pasos)
    paso = r.pasos[k]
    with st.container(border=True, horizontal=True, gap="medium"):
        with st.container(width=190):
            dibujo(paso.dibujo)
        # Ancho mínimo cómodo: en una ventana angosta el texto baja debajo del dibujo
        _paso(g, r, paso, k, n)


def _paso(g: dict, r: Recorrido, paso: Paso, k: int, n: int) -> None:
    with st.container(width="stretch"):
        if n > 1:
            nombres = [f"**{i + 1}. {p.nombre}**" if i == k else f":gray[{i + 1}. {p.nombre}]" for i, p in enumerate(r.pasos)]
            st.markdown(f"{r.titulo}: " + " → ".join(nombres))
        else:
            st.markdown(r.titulo)
        st.subheader(paso.pregunta, anchor=False)
        st.markdown(paso.ayuda)
        s = situacion()
        estado = "nota"
        if paso.estado:
            estado, msg = paso.estado(s, g)
            {"falta": st.warning, "espera": st.info, "listo": st.success, "nota": st.caption}[estado](msg)
        with st.container(horizontal=True):
            if k and st.button("Atrás", icon=":material/arrow_back:", key="guia_atras"):
                ir({**g, "paso": k - 1})
            if paso.accion and st.button(paso.accion, icon="🧠", key="guia_accion",
                                         disabled=s["entrenando"] or s["procesando"] or not s["revisados"]):
                training.start(None)
                st.rerun()   # toda la página: ahí se ve el avance
            if k + 1 < n:
                saltear = estado == "falta"
                if st.button(f"{'Saltear' if saltear else 'Siguiente'}: {r.pasos[k + 1].nombre}", key="guia_sig",
                             icon=":material/arrow_forward:", type="secondary" if saltear else "primary"):
                    ir({**g, "paso": k + 1})
            elif st.button("Terminar", icon=":material/check:", type="primary", key="guia_fin"):
                terminar(True)
            if st.button("Salir", type="tertiary", key="guia_salir", help="Volver al inicio. Podés retomar después donde quedaste."):
                terminar(False)


# ------------------------------------------------------------------ pantalla de inicio
def _detalle(rid: str, s: dict) -> str:
    """Lo pendiente que se ve al lado de cada opción."""
    if rid == "campo" and s["procesando"]:
        return "Hay fotos procesándose en este momento."
    if rid in ("revisar", "resultados") and not s["eventos"]:
        return "Primero hay que procesar fotos."
    if rid == "revisar":
        return _revisar(s, {})[1].split(" Además")[0]
    if rid == "resultados":
        return f"{cuantos(s['revisados'], 'disparo revisado', 'disparos revisados')} de {s['eventos']}."
    return RECORRIDOS[rid].descripcion


def pregunta() -> None:
    """«¿Qué querés hacer hoy?», con lo pendiente de cada opción."""
    s = situacion()
    if t := st.session_state.pop("guia_terminado", None):
        st.success(f"Terminaste «{t}».")
    st.header("¿Qué querés hacer hoy?", anchor=False)
    if (g := guardado()) and not (g["paso"] == 0 and len(RECORRIDOS[g["id"]].pasos) == 1):
        r = RECORRIDOS[g["id"]]
        with st.container(border=True):
            c1, c2 = st.columns([2, 3], vertical_alignment="center")
            if c1.button("Seguir donde quedé", icon=":material/play_arrow:", type="primary", width="stretch"):
                ir(g)
            c2.markdown(f"{r.titulo}, paso {g['paso'] + 1} de {len(r.pasos)}: **{r.pasos[g['paso']].nombre}**")
    sin_datos = not s["eventos"]
    with st.container(horizontal=True, gap="small"):
        for rid in PRINCIPALES:
            r = RECORRIDOS[rid]
            if _tarjeta(rid, r.dibujo, r.titulo, _detalle(rid, s), sin_datos and rid in ("revisar", "resultados")):
                empezar(rid)
        if _tarjeta("compartir", "compartir", "Compartir con alguien", "Mandar registros o abrir los que te pasaron."):
            _elegir_compartir(sin_datos)
        if (RAIZ / AYUDA).exists() and _tarjeta("primera", "primera", "Es la primera vez que lo uso",
                                                "Cómo funciona, de principio a fin."):
            st.switch_page(AYUDA, query_params={"tema": "primera-vez"})


def _tarjeta(clave: str, imagen: str, titulo: str, detalle: str, apagada: bool = False) -> bool:
    with st.container(border=True, width=294):
        dibujo(imagen)
        tocada = st.button(titulo, key=f"ir_{clave}", width="stretch", disabled=apagada)
        st.caption(detalle)
    return tocada


@st.dialog("¿Qué querés compartir?")
def _elegir_compartir(sin_datos: bool) -> None:
    for rid in COMPARTIR_OPCIONES:
        r = RECORRIDOS[rid]
        if st.button(r.titulo, key=f"ir_{rid}", width="stretch", disabled=sin_datos and rid == "mandar"):
            empezar(rid)
        st.caption(r.descripcion)
