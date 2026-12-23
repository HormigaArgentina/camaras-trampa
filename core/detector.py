"""Detección de animales, personas y vehículos con MegaDetector."""
from __future__ import annotations

from functools import lru_cache

CATEGORIES = {"1": "animal", "2": "persona", "3": "vehiculo"}


def _ensure_model_file(model: str) -> None:
    """Guarda el modelo en la carpeta de modelos del sistema (no en la carpeta temporal,
    que Windows limpia) y le indica a MegaDetector dónde está mediante una variable de entorno."""
    import os
    import urllib.request
    from pathlib import Path

    if os.environ.get(model):
        return
    from megadetector.detection.run_detector import known_models, model_string_to_model_version

    from . import db

    name = model_string_to_model_version.get(model.lower(), model.lower())
    if name not in known_models:
        return
    url = known_models[name]["url"]
    folder = Path(os.environ.get("CT_MODELS_DIR", db.WORKSPACE / "modelos"))
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / url.split("/")[-1]
    if not dest.exists() or dest.stat().st_size < 1_000_000:
        tmp = dest.with_suffix(".descargando")
        urllib.request.urlretrieve(url, tmp)
        tmp.replace(dest)
    os.environ[model] = str(dest)


@lru_cache(maxsize=2)
def get_detector(model: str = "MDV5A"):
    import sys

    import torchvision  # noqa: F401  registra operadores (nms) necesarios en el programa empaquetado
    from megadetector.detection.run_detector import load_detector

    # El OCR (rapidocr) agrega su carpeta al sys.path y su módulo "utils" tapa al
    # paquete "utils" de YOLOv5. Lo quitamos mientras se carga el detector.
    _ensure_model_file(model)
    saved_path = list(sys.path)
    saved_utils = sys.modules.pop("utils", None)
    sys.path[:] = [p for p in sys.path if "rapidocr" not in p]
    try:
        return load_detector(model)
    finally:
        sys.path[:] = saved_path
        if saved_utils is not None and "utils" not in sys.modules:
            sys.modules["utils"] = saved_utils


def detect(image, model: str = "MDV5A", threshold: float = 0.1, image_size: int | None = None) -> list[dict]:
    """Devuelve una lista de detecciones: categoria, conf, bbox (x, y, w, h normalizado).
    `image_size`: lado mayor con el que se analiza la imagen (más chico = más rápido)."""
    det = get_detector(model)
    kw = {"image_size": int(image_size)} if image_size else {}
    r = det.generate_detections_one_image(image, "img", detection_threshold=threshold, **kw)
    out = []
    for d in r.get("detections") or []:
        out.append({"categoria": CATEGORIES.get(str(d["category"]), str(d["category"])),
                    "conf": float(d["conf"]), "bbox": [float(v) for v in d["bbox"]]})
    return out
