"""Ayudas para la versión de escritorio (elegir carpetas con el diálogo del sistema)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import streamlit as st


def is_desktop() -> bool:
    return os.environ.get("CT_DESKTOP") == "1"


def _pick() -> str:
    frozen = getattr(sys, "frozen", False)
    launcher = Path(__file__).resolve().parent.parent / "escritorio.py"
    cmd = [sys.executable, "--elegir-carpeta"] if frozen else [sys.executable, str(launcher), "--elegir-carpeta"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600,
                       creationflags=0x08000000 if os.name == "nt" else 0)
    lines = [l for l in r.stdout.splitlines() if l.strip()]
    return lines[-1].strip() if lines else ""


def folder_input(label: str, key: str, placeholder: str = "") -> str:
    """Campo de texto con botón «Elegir carpeta…» en la versión de escritorio."""
    if is_desktop():
        c1, c2 = st.columns([5, 1])
        if c2.button("📁 Elegir…", key=f"{key}_btn", width="stretch"):
            p = _pick()
            if p:
                st.session_state[key] = str(Path(p))
        return c1.text_input(label, key=key, placeholder=placeholder)
    return st.text_input(label, key=key, placeholder=placeholder)


def open_original(path: str) -> None:
    """Abre el archivo original con el programa predeterminado del sistema (visor de fotos, reproductor)."""
    if not Path(path).exists():
        st.warning("El archivo original ya no está en esa ubicación.")
        return
    if os.name == "nt":
        os.startfile(path)  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", path])
