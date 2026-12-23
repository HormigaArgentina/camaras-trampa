import json
from datetime import datetime

import streamlit as st

from core import db
from core.desktop import is_desktop, open_original
from core.pipeline import get_poster, get_preview
from core.species import NO_IDENTIFICADO, VACIO
from core.ui import conf_badge, label_options, page

page("Revisión experta", "🔍")

opts, fmt = label_options()
cams = db.df("SELECT id FROM cameras ORDER BY id")["id"].tolist()

with st.sidebar:
    st.subheader("Filtros")
    estado = st.radio("Mostrar", ["Pendientes", "Revisados", "Todos"], index=0)
    f_cam = st.multiselect("Cámaras", cams)
    f_md = st.multiselect("Detector dice", ["animal", "persona", "vehiculo", "vacio"], default=["animal", "persona", "vehiculo"])
    f_sp = st.multiselect("Especie propuesta", opts, format_func=fmt)
    conf_rng = st.slider("Confianza de la IA", 0.0, 1.0, (0.0, 1.0), 0.05)
    orden = st.selectbox("Orden", ["Menor confianza primero", "Cronológico"])
    por_pag = st.select_slider("Eventos por página", [5, 10, 20, 50], 10)
    revisor = st.text_input("Revisor/a", value=st.session_state.get("revisor", ""))
    st.session_state["revisor"] = revisor

where, params = [], []
if estado == "Pendientes":
    where.append("revisado=0")
elif estado == "Revisados":
    where.append("revisado=1")
if f_cam:
    where.append(f"camera_id IN ({','.join('?' * len(f_cam))})"); params += f_cam
if f_md:
    where.append(f"md_estado IN ({','.join('?' * len(f_md))})"); params += f_md
if f_sp:
    where.append(f"pred_especie IN ({','.join('?' * len(f_sp))})"); params += f_sp
where.append("COALESCE(pred_conf,0) BETWEEN ? AND ?"); params += list(conf_rng)
q = "SELECT * FROM events" + (" WHERE " + " AND ".join(where) if where else "")
q += " ORDER BY pred_conf ASC, inicio" if orden.startswith("Menor") else " ORDER BY camera_id, inicio"
ev = db.df(q, params)

n_pend = int(db.df("SELECT COUNT(*) n FROM events WHERE revisado=0")["n"][0])
st.caption(f"{len(ev)} eventos con estos filtros · {n_pend} pendientes en total")

# --- acciones masivas
with st.expander("⚡ Acciones masivas (usar con criterio)"):
    c1, c2 = st.columns(2)
    vacios = db.df("SELECT COUNT(*) n FROM events WHERE revisado=0 AND md_estado='vacio'")["n"][0]
    if c1.button(f"Confirmar como vacíos los {vacios} eventos pendientes sin detección"):
        with db.session() as con:
            con.execute("UPDATE events SET revisado=1, especie=?, n_individuos=0, revisor=?, revisado_en=? "
                        "WHERE revisado=0 AND md_estado='vacio'", (VACIO, revisor, datetime.now().isoformat(timespec="seconds")))
        st.rerun()
    thr = c2.slider("Aceptar predicciones de especie con confianza ≥", 0.80, 1.0, 0.97, 0.01)
    n_hi = db.df("SELECT COUNT(*) n FROM events WHERE revisado=0 AND md_estado='animal' AND pred_conf>=?", (thr,))["n"][0]
    if c2.button(f"Aceptar {n_hi} predicciones de alta confianza"):
        with db.session() as con:
            con.execute("UPDATE events SET revisado=1, especie=pred_especie, n_individuos=COALESCE(n_individuos,1), revisor=?, "
                        "revisado_en=?, notas=COALESCE(notas,'') || '[aceptado en bloque]' "
                        "WHERE revisado=0 AND md_estado='animal' AND pred_conf>=?",
                        (revisor + " (bloque)", datetime.now().isoformat(timespec="seconds"), thr))
        st.rerun()
    st.caption("Los eventos aceptados en bloque quedan marcados en las notas, y no se usan para medir la precisión de la IA.")

if ev.empty:
    st.success("No hay eventos para revisar con estos filtros. 🎉")
    st.stop()

n_pages = (len(ev) - 1) // por_pag + 1
pg = st.number_input("Página", 1, n_pages, 1) if n_pages > 1 else 1
chunk = ev.iloc[(pg - 1) * por_pag: pg * por_pag]


def save(eid, especie, n_ind, notas, focal=None, perm=None, cens=None):
    with db.session() as con:
        con.execute("UPDATE events SET revisado=1, especie=?, n_individuos=?, notas=?, revisor=?, revisado_en=?, "
                    "area_focal=?, permanencia_s=?, censurado=? WHERE id=?",
                    (especie, int(n_ind), notas, st.session_state.get("revisor", ""),
                     datetime.now().isoformat(timespec="seconds"), focal, perm, cens, int(eid)))


def show_img(c, path, caption, big=False):
    """Miniatura incrustada en la página (data URI): no depende del servidor de archivos de
    Streamlit, que en la ventana del programa de Windows a veces deja la imagen en blanco."""
    import base64
    import io

    from PIL import Image

    try:
        with Image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((960, 960) if big else (480, 480))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=75)
        b64 = base64.b64encode(buf.getvalue()).decode()
        cap = f'<div style="font-size:0.8em;color:gray">{caption}</div>' if caption else ""
        c.markdown(f'<img src="data:image/jpeg;base64,{b64}" style="width:100%;border-radius:4px">{cap}',
                   unsafe_allow_html=True)
    except Exception as exc:
        c.warning(f"No se pudo mostrar la imagen ({path}): {exc}")


for _, e in chunk.iterrows():
    media = db.df("SELECT * FROM media WHERE event_id=? ORDER BY fecha_hora, filename", (int(e["id"]),))
    top = json.loads(e["pred_top"] or "[]")
    with st.container(border=True):
        h1, h2 = st.columns([3, 2])
        h1.markdown(f"#### Evento {e['id']} · {e['camera_id']} · {e['inicio']}")
        temp = f"{e['temp_c']:.0f} °C" if e["temp_c"] == e["temp_c"] and e["temp_c"] is not None else "s/d"
        pres = f" · animal en video **{e['presencia_s']:.0f} s**" if e["presencia_s"] else ""
        h1.caption(f"🌡 {temp} · {int(e['n_fotos'] or 0)} fotos, {int(e['n_videos'] or 0)} videos{pres} · "
                   f"registros: {', '.join(str(int(x)) for x in media['num_registro'].dropna())}")
        h2.markdown(f"IA: **{fmt(e['pred_especie'])}** {conf_badge(e['pred_conf'])}  \n"
                    f"<small>{e['pred_fuente'] or ''} · otras: "
                    + ", ".join(f"{fmt(s)} {p:.0%}" for s, p in top[1:]) + "</small>", unsafe_allow_html=True)
        if e["revisado"]:
            h2.markdown(f"✅ Revisado: **{fmt(e['especie'])}** × {e['n_individuos']} ({e['revisor'] or ''})")

        sin_foto = media["path"].astype(str).str.startswith("importado:")
        if sin_foto.any():
            st.info(f"🤝 Registro compartido{' por ' + e['origen'] if e['origen'] else ''}, sin imágenes. "
                    f"Archivos: {', '.join(media.loc[sin_foto, 'filename'].astype(str))}")
        media = media[~sin_foto]
        cols = st.columns(max(1, len(media)))
        for c, (_, m) in zip(cols, media.iterrows()):
            if m.get("eliminado_en"):
                c.caption("🗑 original borrado de Dropbox (se conserva esta vista previa)")
            if m["tipo"] == "video":
                # miniatura liviana; el video se convierte sólo si se pide verlo
                vkey = f"vv{m['id']}"
                pv = get_preview(int(m["id"]), "video") if st.session_state.get(vkey) else None
                if pv is None and st.session_state.get(vkey):
                    with st.spinner("Preparando el video…"):
                        pv = get_preview(int(m["id"]), "video", m["path"])
                if pv is not None:
                    c.video(str(pv))
                else:
                    poster = get_poster(int(m["id"]))
                    if poster is not None:
                        show_img(c, poster, None)
                    if c.button("▶ Ver video", key=f"b{vkey}", width="stretch"):
                        st.session_state[vkey] = True
                        st.rerun()
                an = m.get("video_analisis")
                if an == "omitido":
                    c.caption(f"{m['filename']} · no se analizó (las fotos estaban vacías)")
                elif m["video_presencia_s"] is not None and m["video_presencia_s"] == m["video_presencia_s"]:
                    c.caption(f"{m['filename']} · animal visible {m['video_presencia_s']:.0f} de {m['video_duracion_s']:.0f} s")
            else:
                pv = get_preview(int(m["id"]), m["tipo"], m["path"])
                if pv is None:
                    c.warning(f"Sin vista previa: {m['filename']}")
                    continue
                show_img(c, pv, f"{m['filename']} · animal {m['md_conf_animal']:.0%}")
            if is_desktop() and not m.get("eliminado_en") and not str(m["path"]).startswith("dbx"):
                if c.button("🔎 Abrir original", key=f"orig{m['id']}", width="stretch"):
                    open_original(m["path"])

        with st.form(f"f{e['id']}", border=False):
            f1, f2, f3, f4 = st.columns([3, 1, 3, 1])
            default = e["especie"] if e["revisado"] else e["pred_especie"]
            idx = opts.index(default) if default in opts else opts.index(NO_IDENTIFICADO)
            sp = f1.selectbox("Especie", opts, index=idx, format_func=fmt, key=f"sp{e['id']}")
            n_def = int(e["n_individuos"]) if e["n_individuos"] == e["n_individuos"] and e["n_individuos"] is not None else (0 if default == VACIO else 1)
            n_ind = f2.number_input("Individuos", 0, 500, n_def, key=f"n{e['id']}")
            notas = f3.text_input("Notas", value=e["notas"] or "", key=f"no{e['id']}")
            focal = perm = cens = None
            if int(e["n_videos"] or 0) > 0 or e["permanencia_s"] == e["permanencia_s"] and e["permanencia_s"] is not None:
                r1, r2, r3 = st.columns([2, 1, 2])
                focal = int(r1.checkbox("Pasó por el área focal (REST)", value=e["area_focal"] != 0, key=f"fo{e['id']}"))
                p0 = float(e["permanencia_s"]) if e["permanencia_s"] == e["permanencia_s"] and e["permanencia_s"] is not None else 0.0
                perm = r2.number_input("Permanencia (s)", 0.0, 600.0, p0, 1.0, key=f"pe{e['id']}",
                                       help="Tiempo en el área focal. Se propone desde la primera foto con el animal hasta el último cuadro de video en que se lo ve.")
                cens = int(r3.checkbox("El video terminó con el animal todavía en el área", value=bool(e["censurado"]), key=f"ce{e['id']}"))
            f4.write("")
            if f4.form_submit_button("✅ Guardar", type="primary", width="stretch"):
                save(e["id"], sp, n_ind, notas, focal, perm, cens)
                st.toast(f"Evento {e['id']} guardado como {fmt(sp)}")
                st.rerun()
