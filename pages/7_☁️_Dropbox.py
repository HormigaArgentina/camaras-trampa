import os

import streamlit as st

from core import cloudsync, storage
from core.ui import page

page("Conexión con Dropbox", "☁️")

if storage.dropbox_configured():
    try:
        acc = storage.dbx().users_get_current_account()
        st.success(f"Conectado a la cuenta de Dropbox de **{acc.name.display_name}**.")
    except Exception as exc:
        st.error(f"Las credenciales están cargadas pero Dropbox las rechaza: {exc}")
    if cloudsync.enabled():
        st.info(f"La base de datos, las vistas previas, el modelo entrenado y la lista de especies se guardan en "
                f"**{cloudsync.remote_root()}** dentro de tu Dropbox (se sincroniza cada minuto).")
        if st.button("Guardar ahora en Dropbox"):
            from core import db

            cloudsync.push_db(db.WORKSPACE, force=True)
            st.toast("Guardado")
    else:
        st.warning("Falta definir CT_DROPBOX_WORKSPACE: sin eso, la base de datos se pierde si el servidor se reinicia.")
    st.stop()

st.markdown("""
Esto se hace **una sola vez** (unos 5 minutos). Le da permiso al sistema para leer y ordenar las carpetas de tu Dropbox.

**1.** Entrá a <https://www.dropbox.com/developers/apps> y tocá **Create app**:
- *Choose an API*: **Scoped access**
- *Choose the type of access*: **Full Dropbox**
- *Name*: por ejemplo `camaras-trampa-tunombre` (tiene que ser único)

**2.** En la pestaña **Permissions** de la app tildá `files.metadata.read`, `files.content.read`,
`files.content.write` y `sharing.read`, y tocá **Submit** abajo de todo.

**3.** En la pestaña **Settings** copiá el **App key** y el **App secret** (botón *Show*) y pegalos acá:
""")
c1, c2 = st.columns(2)
key = c1.text_input("App key")
secret = c2.text_input("App secret", type="password")
if key and secret:
    if "flow" not in st.session_state or st.session_state.get("flow_key") != key:
        st.session_state["flow"], st.session_state["auth_url"] = storage.oauth_start(key, secret)
        st.session_state["flow_key"] = key
    st.markdown(f"**4.** Abrí [este enlace]({st.session_state['auth_url']}), tocá **Permitir** y copiá el código que te muestra:")
    code = st.text_input("Código de autorización")
    if code:
        try:
            res = st.session_state["flow"].finish(code.strip())
        except Exception as exc:
            st.error(f"El código no sirvió ({exc}). Volvé a abrir el enlace y pegá un código nuevo.")
            st.stop()
        os.environ.update(DROPBOX_APP_KEY=key, DROPBOX_APP_SECRET=secret, DROPBOX_REFRESH_TOKEN=res.refresh_token)
        storage.dbx.cache_clear()
        st.success("¡Conectado! Para que quede guardado de forma permanente, cargá estos 4 valores como "
                   "**Secrets** en la configuración del servidor (en Hugging Face: *Settings → Variables and secrets → New secret*):")
        st.code(f"DROPBOX_APP_KEY = {key}\nDROPBOX_APP_SECRET = {secret}\nDROPBOX_REFRESH_TOKEN = {res.refresh_token}\n"
                f"CT_DROPBOX_WORKSPACE = /Mi reserva/_sistema_camaras", language="toml")
        st.caption("CT_DROPBOX_WORKSPACE es la carpeta de tu Dropbox donde el sistema guarda su base de datos. Podés cambiarla.")
