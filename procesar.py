"""Procesamiento por línea de comandos (ideal para tandas grandes o para dejar corriendo de noche).

Ejemplos:
    python procesar.py "E:\\DCIM\\100MEDIA" --camara CAM01
    python procesar.py "D:\\Campaña_2026" --subcarpetas          (cada subcarpeta = una cámara)
"""
import argparse
import sys
import time
from pathlib import Path

from core.media import scan_folder
from core.pipeline import process_folder


def main():
    ap = argparse.ArgumentParser(description="Procesa fotos y videos de cámaras trampa.")
    ap.add_argument("carpeta")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--camara", help="ID de la cámara (si toda la carpeta es de una cámara)")
    g.add_argument("--subcarpetas", action="store_true", help="cada subcarpeta es una cámara")
    a = ap.parse_args()
    root = Path(a.carpeta)
    if not root.is_dir():
        sys.exit(f"No existe la carpeta {root}")
    jobs = [(root, a.camara)] if a.camara else [(d, d.name) for d in sorted(root.iterdir()) if d.is_dir() and scan_folder(d)]
    t0 = time.time()
    for folder, cid in jobs:
        print(f"\n=== Cámara {cid}: {folder}")

        def prog(f, msg):
            el = time.time() - t0
            print(f"\r  [{f:5.1%}] {msg[:70]:<70} ({el / 60:.0f} min)", end="", flush=True)

        r = process_folder(folder, cid, progress=prog)
        print(f"\n  {r['nuevos']} nuevos, {r['ya_procesados']} ya procesados, {r['eventos_nuevos']} eventos")
        for e in r["errores"]:
            print("  ERROR:", e)
    print(f"\nTerminado en {(time.time() - t0) / 60:.1f} min. Abrí la app para revisar:  streamlit run Inicio.py")


if __name__ == "__main__":
    main()
