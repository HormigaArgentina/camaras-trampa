"""Programa de escritorio: abre el sistema en una ventana propia, sin navegador ni Python instalado.

Al compilarlo con PyInstaller (ver CamarasTrampa.spec) queda un único programa que:
  - sin argumentos: muestra la ventana y arranca el servidor interno,
  - con --servidor PUERTO: es el servidor interno (Streamlit),
  - con --elegir-carpeta: muestra el diálogo de Windows para elegir una carpeta.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

APP_TITLE = "Cámaras Trampa"
FROZEN = getattr(sys, "frozen", False)
BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
_DOCS = Path.home() / "Documents"
_ANTERIOR = _DOCS / "CamarasTrampa_Esmeralda"   # nombre que usaban las primeras versiones: se respeta si ya existe
DATA = Path(os.environ.get("CT_HOME") or (_ANTERIOR if _ANTERIOR.exists() else _DOCS / "CamarasTrampa"))


def _setup_env() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    # Un programa con ventana (sin consola) no tiene stdout/stderr: algunas librerías
    # (barras de progreso de descargas) fallan al escribir ahí. Se redirigen al registro.
    if sys.stdout is None or sys.stderr is None:
        logf = open(DATA / "registro.log", "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = logf
        if sys.stderr is None:
            sys.stderr = logf
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    sys.path.insert(0, str(BASE))
    import core  # noqa: F401  activa los certificados del sistema (truststore) para HTTPS
    os.environ.setdefault("CT_WORKSPACE", str(DATA / "datos_proyecto"))
    os.environ.setdefault("CT_MODELS_DIR", str(DATA / "modelos"))
    os.environ.setdefault("HF_HOME", str(DATA / "modelos" / "huggingface"))
    os.environ["CT_DESKTOP"] = "1"


def _self_cmd(*args: str) -> list[str]:
    return [sys.executable, *args] if FROZEN else [sys.executable, str(Path(__file__).resolve()), *args]


def _no_window() -> int:
    return 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW


# ------------------------------------------------------------------ modos
def run_server(port: int) -> None:
    from streamlit.web import cli as stcli

    os.chdir(BASE)
    sys.argv = ["streamlit", "run", str(BASE / "Inicio.py"), "--global.developmentMode=false",
                f"--server.port={port}", "--server.address=127.0.0.1", "--server.headless=true",
                "--browser.gatherUsageStats=false", "--server.fileWatcherType=none"]
    sys.exit(stcli.main())


def pick_folder() -> None:
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    path = filedialog.askdirectory(title="Elegí la carpeta")
    print(path or "", flush=True)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_ready(url: str, proc, timeout: float = 180) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        if proc.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(url + "/_stcore/health", timeout=2) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.5)
    return False


LOADING = """<html><body style="font-family:Segoe UI,Arial;background:#f4f7f4;display:flex;align-items:center;
justify-content:center;height:100vh;margin:0;color:#2e7d32"><div style="text-align:center">
<div style="font-size:64px">🦌</div><h2>Cámaras Trampa</h2>
<p style="color:#555">Iniciando… (la primera vez puede tardar un minuto)</p></div></body></html>"""


def main() -> None:
    _setup_env()
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    log = open(DATA / "registro.log", "a", encoding="utf-8")
    proc = subprocess.Popen(_self_cmd("--servidor", str(port)), stdout=log, stderr=subprocess.STDOUT,
                            creationflags=_no_window(), env=os.environ.copy())
    try:
        import webview
    except Exception:
        webview = None

    if webview is None:  # sin ventana propia: usar el navegador
        import webbrowser

        if _wait_ready(url, proc):
            webbrowser.open(url)
        proc.wait()
        return

    window = webview.create_window(APP_TITLE, html=LOADING, width=1400, height=900, min_size=(900, 600),
                                   confirm_close=True)

    def boot():
        if _wait_ready(url, proc):
            window.load_url(url)
        else:
            window.load_html(LOADING.replace("Iniciando… (la primera vez puede tardar un minuto)",
                                             f"No se pudo iniciar. Revisá el archivo {DATA / 'registro.log'}"))

    threading.Thread(target=boot, daemon=True).start()
    webview.settings["ALLOW_DOWNLOADS"] = True
    if os.environ.get("CT_PUERTO_PRUEBA"):  # sólo para las pruebas automáticas (tests/ventana.py)
        webview.settings["REMOTE_DEBUGGING_PORT"] = int(os.environ["CT_PUERTO_PRUEBA"])
    try:
        webview.start(localization={
            "global.quitConfirmation": "¿Cerrar el programa? Si está procesando, se detiene y retoma la próxima vez que lo abras.",
            "global.ok": "Cerrar", "global.cancel": "Cancelar"})
    except Exception as exc:  # sin motor de ventanas (p. ej. falta WebView2): usar el navegador
        import webbrowser

        log.write(f"Ventana no disponible ({exc}); se abre el navegador.\n")
        log.flush()
        if _wait_ready(url, proc):
            webbrowser.open(url)
        proc.wait()
        return
    proc.terminate()
    try:
        proc.wait(10)
    except Exception:
        proc.kill()


def _hidden_imports():  # nunca se llama: le indica a PyInstaller qué módulos empaquetar
    import core.analysis, core.classifier, core.cloudsync, core.db, core.detector, core.export  # noqa
    import core.jobs, core.media, core.pipeline, core.share, core.species, core.storage, core.ui, core.watermark  # noqa
    import plotly.express, plotly.graph_objects, sklearn.linear_model, sklearn.model_selection  # noqa
    import truststore, certifi  # noqa
    import core.archivos, core.ayuda, core.external, core.guia, core.institucional, core.training, onnxruntime  # noqa
    import openpyxl, astral.sun, astral.moon, imageio_ffmpeg, dropbox, open_clip, rapidocr_onnxruntime  # noqa
    import megadetector.detection.run_detector, megadetector.detection.pytorch_detector  # noqa


if __name__ == "__main__":
    if "--servidor" in sys.argv:
        _setup_env()
        run_server(int(sys.argv[sys.argv.index("--servidor") + 1]))
    elif "--elegir-carpeta" in sys.argv:
        pick_folder()
    elif "--procesar" in sys.argv:  # uso por consola: CamarasTrampa --procesar CARPETA CAMARA
        _setup_env()
        os.chdir(BASE)
        sys.path.insert(0, str(BASE))
        import torchvision  # noqa: F401  (registra los operadores de torchvision antes que YOLOv5)
        from core.pipeline import process_folder

        i = sys.argv.index("--procesar")
        res = process_folder(sys.argv[i + 1], sys.argv[i + 2], progress=lambda f, m: print(f"[{f:5.1%}] {m}", flush=True))
        print(res, flush=True)
        (DATA / "ultimo_procesamiento.txt").write_text(str(res), encoding="utf-8")
        sys.exit(1 if res["errores"] or res["nuevos"] + res["ya_procesados"] == 0 else 0)
    else:
        main()
