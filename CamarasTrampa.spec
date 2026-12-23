# -*- mode: python ; coding: utf-8 -*-
# Compilar:  pyinstaller CamarasTrampa.spec --noconfirm
import sys
from PyInstaller.utils.hooks import collect_all, collect_data_files, copy_metadata

datas, binaries, hiddenimports = [], [], []
for pkg in ("streamlit", "torchvision", "megadetector", "yolov5", "open_clip", "rapidocr_onnxruntime", "imageio_ffmpeg",
            "astral", "plotly", "webview", "dropbox", "pythonnet", "clr_loader"):
    try:
        d, b, h = collect_all(pkg)
        datas += d; binaries += b; hiddenimports += h
    except Exception as exc:
        print("aviso:", pkg, exc)
for pkg in ("streamlit", "torch", "torchvision", "open_clip_torch", "megadetector", "yolov5", "pandas", "numpy",
            "huggingface_hub", "safetensors", "tokenizers", "tqdm", "regex", "requests", "filelock",
            "packaging", "timm", "ultralytics", "dropbox", "plotly", "pywebview"):
    try:
        datas += copy_metadata(pkg)
    except Exception:
        pass

# Archivos de la aplicación (Streamlit los lee desde el disco)
datas += [("Inicio.py", "."), ("pages", "pages"), ("core", "core"), ("especies.csv", "."), (".streamlit", ".streamlit"),
          ("recursos", "recursos")]
hiddenimports += ["sklearn.linear_model", "sklearn.model_selection", "sklearn.metrics", "openpyxl",
                  "scipy.special", "scipy.optimize", "cv2", "PIL.ImageDraw"]

a = Analysis(["escritorio.py"], pathex=["."], binaries=binaries, datas=datas, hiddenimports=hiddenimports,
             excludes=["matplotlib.tests", "torch.utils.tensorboard", "IPython", "jupyter"], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="CamarasTrampa", console=False,
          icon="recursos/icono.ico" if sys.platform == "win32" else None)
coll = COLLECT(exe, a.binaries, a.datas, name="CamarasTrampa")
