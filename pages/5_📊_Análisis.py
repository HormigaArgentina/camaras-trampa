import hashlib
import pickle

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from core import analysis as A
from core import db, rest
from core.species import common_name_map
from core.ui import page, species

page("Análisis de biodiversidad", "📊")

names = common_name_map(species())
nm = lambda s: f"{names.get(s, s)}"
events = db.df("SELECT * FROM events")
media = db.df("SELECT camera_id, fecha_hora FROM media")
cams = db.df("SELECT * FROM cameras")
settings = db.get_settings()

if events.empty:
    st.info("Todavía no hay datos procesados.")
    st.stop()

with st.sidebar:
    st.subheader("Datos a usar")
    use_pred = st.toggle("Incluir eventos sin revisar (predicción de la IA)", value=False,
                         help="Útil para una vista preliminar. Para resultados finales usar sólo eventos revisados.")
    min_conf = st.slider("Confianza mínima de la IA", 0.5, 1.0, 0.85, 0.05, disabled=not use_pred)
    interval = st.number_input("Intervalo de independencia (min)", 1, 1440, int(settings["intervalo_independencia_min"]))
    sel_cams = st.multiselect("Cámaras", sorted(events["camera_id"].unique()), default=sorted(events["camera_id"].unique()))

rec = A.records(events[events["camera_id"].isin(sel_cams)], use_pred, min_conf)
if rec.empty:
    st.warning("No hay registros de especies con estos filtros. ¿Ya revisaste eventos? Probá activar «Incluir eventos sin revisar».")
    st.stop()
dmin, dmax = rec["dt"].min().date(), rec["dt"].max().date()
with st.sidebar:
    rng = st.date_input("Período", (dmin, dmax), min_value=dmin, max_value=dmax)
if isinstance(rng, tuple) and len(rng) == 2:
    rec = rec[(rec["dt"].dt.date >= rng[0]) & (rec["dt"].dt.date <= rng[1])]

ind = A.independent(rec, interval)
eff = A.effort(media[media["camera_id"].isin(sel_cams)], cams)
lat = cams["lat"].dropna().mean() if cams["lat"].notna().any() else None
lon = cams["lon"].dropna().mean() if cams["lon"].notna().any() else None

tabs = st.tabs(["Resumen", "Acumulación", "Ritmos de actividad", "Solapamiento", "Densidad (REST)", "Por cámara", "Temperatura y luna"])

# ------------------------------------------------------------------ resumen
with tabs[0]:
    div = A.diversity(ind["sp"].value_counts())
    cols = st.columns(len(div) + 1)
    cols[0].metric("Días-cámara", f"{eff['dias_camara'].sum():.0f}")
    for c, (k, v) in zip(cols[1:], div.items()):
        c.metric(k, v)
    tab = A.summary_table(ind, eff, names)
    st.dataframe(tab, width="stretch", hide_index=True)
    fig = px.bar(tab, x="IAR (reg/100 días-cámara)", y="Nombre común", orientation="h",
                 title="Índice de abundancia relativa", text="Registros independientes")
    fig.update_layout(yaxis={"categoryorder": "total ascending"}, height=max(300, 28 * len(tab)))
    st.plotly_chart(fig, width="stretch")
    st.caption(f"{len(rec)} registros → {len(ind)} independientes (intervalo {interval} min). "
               "IAR = registros independientes / días-cámara × 100.")
    daily = ind.assign(dia=ind["dt"].dt.date).groupby(["dia", "sp"]).size().reset_index(name="registros")
    daily["especie"] = daily["sp"].map(nm)
    st.plotly_chart(px.bar(daily, x="dia", y="registros", color="especie", title="Registros independientes por día"),
                    width="stretch")

# ------------------------------------------------------------------ acumulación
with tabs[1]:
    acc = A.accumulation(ind)
    fig = go.Figure([
        go.Scatter(x=acc["dias"], y=acc["ls"], line=dict(width=0), showlegend=False),
        go.Scatter(x=acc["dias"], y=acc["li"], fill="tonexty", line=dict(width=0), name="IC 95 %", fillcolor="rgba(46,125,50,0.2)"),
        go.Scatter(x=acc["dias"], y=acc["media"], name="Especies acumuladas", line=dict(color="#2e7d32", width=3)),
    ])
    fig.update_layout(title="Curva de acumulación de especies (100 aleatorizaciones de los días)",
                      xaxis_title="Días de muestreo", yaxis_title="Nº de especies")
    st.plotly_chart(fig, width="stretch")
    st.caption("Si la curva se aplana, el esfuerzo de muestreo fue suficiente para registrar la mayoría de las especies detectables.")

# ------------------------------------------------------------------ actividad
grid = np.linspace(0, 2 * np.pi, 289)
hours_grid = grid / (2 * np.pi) * 24
counts = ind["sp"].value_counts()
with tabs[2]:
    opts = counts.index.tolist()
    s_sel = st.selectbox("Especie", opts, format_func=lambda s: f"{nm(s)} (n={counts[s]})")
    g = ind[ind["sp"] == s_sel]
    x = A.to_radians(g["dt"])
    c1, c2 = st.columns(2)
    hist = np.bincount(g["dt"].dt.hour, minlength=24)
    fig = go.Figure(go.Barpolar(r=hist, theta=np.arange(24) * 15 + 7.5, width=[15] * 24,
                                marker_color="#2e7d32", opacity=0.85))
    fig.update_layout(title=f"Reloj de actividad · {nm(s_sel)}",
                      polar=dict(angularaxis=dict(direction="clockwise", rotation=90, tickmode="array",
                                                  tickvals=np.arange(0, 360, 45), ticktext=[f"{h:02d}:00" for h in range(0, 24, 3)])))
    c1.plotly_chart(fig, width="stretch")
    if len(x) >= 2:
        dens = A.kde(x, grid) * 2 * np.pi / 24  # densidad por hora
        fig = go.Figure(go.Scatter(x=hours_grid, y=dens, fill="tozeroy", line=dict(color="#2e7d32")))
        fig.add_trace(go.Scatter(x=g["dt"].dt.hour + g["dt"].dt.minute / 60, y=np.zeros(len(g)), mode="markers",
                                 marker=dict(symbol="line-ns-open", size=12, color="black"), name="registros"))
        sr, ss = A.sun_times([d for d in g["dt"].dt.date], lat, lon)
        if not np.isnan(np.nanmean(sr)):
            fig.add_vrect(x0=0, x1=np.nanmean(sr), fillcolor="gray", opacity=0.15, line_width=0)
            fig.add_vrect(x0=np.nanmean(ss), x1=24, fillcolor="gray", opacity=0.15, line_width=0)
        fig.update_layout(title="Densidad de actividad (kernel circular)", xaxis=dict(range=[0, 24], dtick=3, title="Hora"),
                          yaxis_title="Densidad", showlegend=False)
        c2.plotly_chart(fig, width="stretch")
    # categorías
    all_sr, all_ss = A.sun_times(list(ind["dt"].dt.date), lat, lon)
    ind = ind.assign(hora=ind["dt"].dt.hour + ind["dt"].dt.minute / 60, amanecer=all_sr, atardecer=all_ss)
    ind["periodo"] = A.activity_category(ind["hora"], ind["amanecer"], ind["atardecer"])
    per = pd.crosstab(ind["sp"].map(nm), ind["periodo"], normalize="index").mul(100).round(0)
    st.markdown("**Distribución de registros por período del día (%)**" +
                ("" if lat is not None else " — cargá coordenadas de las cámaras para usar amanecer/atardecer reales (ahora 7–19 h)."))
    st.dataframe(per, width="stretch")

# ------------------------------------------------------------------ solapamiento
# Solapamiento y densidad tardan: van en funciones que se llaman al final de la página, para no demorar las otras
# pestañas. Con st.fragment, elegir algo adentro recalcula sólo esa pestaña.
@st.fragment
def tab_solapamiento():
    elig = counts[counts >= 5].index.tolist()
    if len(elig) < 2:
        st.info("Se necesitan al menos 2 especies con 5 o más registros independientes.")
    else:
        c1, c2 = st.columns(2)
        a = c1.selectbox("Especie A", elig, format_func=nm)
        b = c2.selectbox("Especie B", [e for e in elig if e != a], format_func=nm)
        xa, xb = A.to_radians(ind.loc[ind["sp"] == a, "dt"]), A.to_radians(ind.loc[ind["sp"] == b, "dt"])
        with st.spinner("Calculando el solapamiento y su intervalo de confianza…"):
            est, lo, hi, kind = A.overlap_ci(xa, xb, n_boot=200)
        st.metric(f"Coeficiente de solapamiento Δ ({kind})", f"{est:.2f}", help="0 = no se solapan · 1 = actividad idéntica")
        st.caption(f"IC 95 % bootstrap: {lo:.2f} – {hi:.2f} · n = {len(xa)} y {len(xb)}")
        fa, fb = A.kde(xa, grid) * 2 * np.pi / 24, A.kde(xb, grid) * 2 * np.pi / 24
        fig = go.Figure([
            go.Scatter(x=hours_grid, y=np.minimum(fa, fb), fill="tozeroy", line=dict(width=0), name="Solapamiento",
                       fillcolor="rgba(120,120,120,0.35)"),
            go.Scatter(x=hours_grid, y=fa, name=nm(a), line=dict(color="#2e7d32", width=3)),
            go.Scatter(x=hours_grid, y=fb, name=nm(b), line=dict(color="#c62828", width=3, dash="dash")),
        ])
        fig.update_layout(xaxis=dict(range=[0, 24], dtick=3, title="Hora"), yaxis_title="Densidad")
        st.plotly_chart(fig, width="stretch")
        if st.checkbox("Calcular matriz de solapamiento entre todas las especies (sin IC)"):
            M = pd.DataFrame(index=[nm(s) for s in elig], columns=[nm(s) for s in elig], dtype=float)
            with st.spinner("Calculando la matriz de solapamiento…"):
                for i, s1 in enumerate(elig):
                    for s2 in elig[i:]:
                        v = 1.0 if s1 == s2 else A.overlap(A.to_radians(ind.loc[ind["sp"] == s1, "dt"]),
                                                           A.to_radians(ind.loc[ind["sp"] == s2, "dt"]))[0]
                        M.loc[nm(s1), nm(s2)] = M.loc[nm(s2), nm(s1)] = round(v, 2)
            st.plotly_chart(px.imshow(M, text_auto=True, color_continuous_scale="Greens", zmin=0, zmax=1), width="stretch")

# ------------------------------------------------------------------ densidad REST
def densidades(trabajos: list[tuple], n_boot: int) -> list[dict]:
    """Calcula rest.density para cada (nombre, pasos, tiempos, cámaras) mostrando una barra de avance.
    Lo ya calculado se guarda mientras el programa está abierto: volver a una especie es inmediato."""
    cache = st.session_state.setdefault("rest_cache", {})
    keys = [hashlib.sha1(pickle.dumps([n_boot] + [d.to_dict("list") for d in t[1:]])).hexdigest() for t in trabajos]
    bar = None
    for i, (k, (name, passes, times, cam)) in enumerate(zip(keys, trabajos)):
        if k in cache:
            continue
        txt = f"⏳ Calculando la densidad: {name}" + (f" ({i + 1} de {len(trabajos)})" if len(trabajos) > 1 else "")
        bar = bar or st.progress(0.0)

        def avance(f, i=i, txt=txt):
            total = (i + f) / len(trabajos)
            bar.progress(total, f"{txt} · {total:.0%}")

        cache[k] = rest.density(passes, times, cam, n_boot=n_boot, progress=avance)
    if bar is not None:
        bar.empty()
    return [cache[k] for k in keys]


@st.fragment
def tab_densidad():
    st.markdown("**Modelo REST** (Random Encounter and Staying Time; Nakashima et al. 2018): "
                "D = Y · E[T] / (s · H). No requiere reconocer individuos. Usa **todos** los pasos por el área focal "
                "(no sólo los independientes) y el tiempo de permanencia medido en los videos.")
    cam_s = cams[cams["id"].isin(sel_cams)][["id", "area_focal_m2"]].rename(columns={"id": "camera_id", "area_focal_m2": "s_m2"})
    cam_s = cam_s.merge(eff[["camera_id", "dias_camara"]], on="camera_id", how="left")
    cam_s["H_s"] = cam_s["dias_camara"] * 86400
    falta = cam_s[cam_s["s_m2"].isna() | (cam_s["s_m2"] <= 0)]["camera_id"].tolist()
    if falta:
        st.warning("Cargá el **área focal (m²)** de estas cámaras en ⚙️ Configuración → Cámaras: " + ", ".join(falta))
    focal = rec[rec["area_focal"].fillna(1) == 1]
    cand = focal["sp"].value_counts()
    if cand.empty or cam_s["s_m2"].fillna(0).le(0).all():
        st.info("Se necesitan eventos revisados y el área focal de al menos una cámara.")
    else:
        sp_d = st.selectbox("Especie", cand.index.tolist(), format_func=lambda s: f"{nm(s)} ({cand[s]} pasos)", key="rest_sp")
        g = focal[focal["sp"] == sp_d]
        times = g.dropna(subset=["permanencia_s"])
        times = times[times["permanencia_s"] > 0]
        passes = g.assign(n=g["n_individuos"].clip(lower=1))[["camera_id", "n"]]
        if len(times) < 2:
            st.info("Se necesitan al menos 2 eventos con tiempo de permanencia medido en video.")
        else:
            tdf = pd.DataFrame({"t": times["permanencia_s"], "censurado": times["censurado"].fillna(0)})
            r = densidades([(nm(sp_d), passes, tdf, cam_s)], n_boot=300)[0]
            c = st.columns(4)
            c[0].metric("Densidad (ind/ha)", f"{r['D_km2'] / 100:.3f}", help=f"{r['D_km2']:.2f} ind/km²")
            c[1].metric("IC 95 % (ind/ha)", f"{r['IC_inf'] / 100:.3f} – {r['IC_sup'] / 100:.3f}" if r["IC_inf"] == r["IC_inf"] else "–")
            c[2].metric("Pasos (Y)", r["Y"])
            c[3].metric("Permanencia media E[T]", f"{r['E[T]']:.1f} s")
            st.caption(f"Distribución elegida por AIC: {r['dist']} · {r['n_tiempos']} tiempos de permanencia "
                       f"({r['censurados']} con el video cortado, tratados como censurados) · {r['camaras']} cámaras · "
                       f"CV bootstrap {r['CV']:.0%}" if r["CV"] == r["CV"] else "")
            if len(r["ajustes"]):
                st.dataframe(r["ajustes"].round(2), hide_index=True)
            fig = px.histogram(times, x="permanencia_s", color=times["censurado"].fillna(0).map({0: "completo", 1: "video cortado"}),
                               nbins=20, labels={"permanencia_s": "Permanencia (s)", "color": ""}, title="Tiempos de permanencia")
            st.plotly_chart(fig, width="stretch")
            if r["camaras"] < 5:
                st.caption("⚠️ Con pocas cámaras el intervalo de confianza es poco confiable: el bootstrap remuestrea cámaras.")
            # por sitio/ambiente o por mes, como en el artículo (el tiempo de permanencia se toma de toda la especie)
            por = st.radio("Calcular también por", ["Nada más", "Sitio / ambiente", "Mes"], horizontal=True, key="rest_por")
            if por != "Nada más":
                rows, trabajos, dias = [], [], []
                if por == "Mes":
                    em = A.effort_by_month(eff[eff["camera_id"].isin(sel_cams)])
                    gm = g.assign(mes=g["dt"].dt.to_period("M").astype(str))
                    groups = [(m, gm[gm["mes"] == m], em[em["mes"] == m]) for m in sorted(em["mes"].unique())]
                else:
                    sitio = cams.set_index("id")["sitio"].fillna("").replace("", "(sin sitio)")
                    groups = [(si, g[g["camera_id"].map(sitio) == si], eff[eff["camera_id"].map(sitio) == si])
                              for si in sorted(sitio[sitio.index.isin(sel_cams)].unique())]
                for name, gp, ef in groups:
                    cs = cam_s.drop(columns=["dias_camara", "H_s"]).merge(
                        ef.groupby("camera_id", as_index=False)["dias_camara"].sum(), on="camera_id")
                    cs["H_s"] = cs["dias_camara"] * 86400
                    if cs.empty or cs["s_m2"].fillna(0).le(0).all():
                        continue
                    pp = gp.assign(n=gp["n_individuos"].clip(lower=1))[["camera_id", "n"]]
                    trabajos.append((name, pp, tdf, cs))
                    dias.append(cs["dias_camara"].sum())
                for (name, *_), d, rg in zip(trabajos, dias, densidades(trabajos, n_boot=200)):
                    rows.append({por: name, "Días-cámara": round(d, 1), "Pasos (Y)": rg["Y"],
                                 "Densidad (ind/ha)": round(rg["D_km2"] / 100, 3),
                                 "IC inf": round(rg["IC_inf"] / 100, 3), "IC sup": round(rg["IC_sup"] / 100, 3),
                                 "Densidad (ind/km²)": round(rg["D_km2"], 2)})
                tb = pd.DataFrame(rows)
                st.dataframe(tb, hide_index=True)
                if len(tb):
                    fig = go.Figure(go.Bar(x=tb[por], y=tb["Densidad (ind/ha)"], marker_color="#2e7d32",
                                           error_y=dict(type="data", symmetric=False,
                                                        array=(tb["IC sup"] - tb["Densidad (ind/ha)"]).clip(lower=0),
                                                        arrayminus=(tb["Densidad (ind/ha)"] - tb["IC inf"]).clip(lower=0))))
                    fig.update_layout(title=f"Densidad de {nm(sp_d)} por {por.lower()} (REST, IC 95 %)",
                                      yaxis_title="ind/ha", xaxis_title="")
                    st.plotly_chart(fig, width="stretch")
                st.caption("Para cada grupo se usan sus pasos y sus días-cámara; el tiempo de permanencia se estima con "
                           "todos los eventos de la especie, para que sea estable aun con pocos datos por grupo.")
        if st.checkbox("Calcular para todas las especies"):
            rows, trabajos = [], []
            for sp_i in cand.index:
                gi = focal[focal["sp"] == sp_i]
                ti = gi.dropna(subset=["permanencia_s"])
                ti = ti[ti["permanencia_s"] > 0]
                if len(ti) < 2:
                    continue
                trabajos.append((nm(sp_i), gi.assign(n=gi["n_individuos"].clip(lower=1))[["camera_id", "n"]],
                                 pd.DataFrame({"t": ti["permanencia_s"], "censurado": ti["censurado"].fillna(0)}), cam_s))
            for (name, *_), ri in zip(trabajos, densidades(trabajos, n_boot=200)):
                rows.append({"Especie": name, "Pasos (Y)": ri["Y"], "E[T] (s)": round(ri["E[T]"], 1), "Distribución": ri["dist"],
                             "Densidad (ind/ha)": round(ri["D_km2"] / 100, 3), "IC inf": round(ri["IC_inf"] / 100, 3),
                             "IC sup": round(ri["IC_sup"] / 100, 3), "Densidad (ind/km²)": round(ri["D_km2"], 2)})
            st.dataframe(pd.DataFrame(rows), hide_index=True)

with tabs[3]:
    caja_solapamiento = st.empty()
    caja_solapamiento.info("⏳ Preparando el cálculo…")
with tabs[4]:
    caja_densidad = st.empty()
    caja_densidad.info("⏳ Preparando el cálculo…")

# ------------------------------------------------------------------ por cámara
with tabs[5]:
    mat = pd.crosstab(ind["sp"].map(nm), ind["camera_id"])
    st.plotly_chart(px.imshow(mat, text_auto=True, color_continuous_scale="Greens", aspect="auto",
                              title="Registros independientes por cámara"), width="stretch")
    per_cam = []
    for cid, g in ind.groupby("camera_id"):
        d = A.diversity(g["sp"].value_counts())
        d["Cámara"] = cid
        d["Días-cámara"] = float(eff.loc[eff["camera_id"] == cid, "dias_camara"].sum())
        per_cam.append(d)
    st.dataframe(pd.DataFrame(per_cam).set_index("Cámara"), width="stretch")

# ------------------------------------------------------------------ temperatura y luna
with tabs[6]:
    t = ind.dropna(subset=["temp_c"])
    if len(t):
        st.plotly_chart(px.box(t.assign(especie=t["sp"].map(nm)), x="especie", y="temp_c", points="all",
                               title="Temperatura registrada por la cámara en cada evento", labels={"temp_c": "°C"}),
                        width="stretch")
    noct = ind[ind["periodo"] == "nocturno"].copy()
    if len(noct):
        noct["Fase lunar"] = [A.moon_phase_name(d) for d in noct["dt"].dt.date]
        noct["Iluminación"] = [A.moon_illumination(d) for d in noct["dt"].dt.date]
        tabm = pd.crosstab(noct["sp"].map(nm), noct["Fase lunar"]).reindex(columns=["Nueva", "Creciente", "Llena", "Menguante"], fill_value=0)
        st.markdown("**Registros nocturnos según fase lunar**")
        st.dataframe(tabm, width="stretch")
        st.caption("Para comparar, tené en cuenta cuántas noches de cada fase abarcó el muestreo.")

# ------------------------------------------------------------------ cálculos largos, al final
with caja_solapamiento.container():
    tab_solapamiento()
with caja_densidad.container():
    tab_densidad()
