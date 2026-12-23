"""Modelos de reconocimiento de especies que agrega el usuario.

Un modelo son dos cosas: un archivo ONNX que recibe la imagen recortada de un animal y devuelve un puntaje
por especie, y la lista de esas especies en el mismo orden. ONNX describe sólo cuentas: a diferencia de un .pt
o un .pkl, abrirlo no ejecuta código de quien lo hizo.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

from . import db
from .species import NO_IDENTIFICADO, canonical

MAX_CLASES = 20_000
# cómo se preparan los colores: (media, desvío) sobre valores de 0 a 1
NORMALIZACION = {
    "ImageNet": ((0.485, 0.456, 0.406), (0.229, 0.224, 0.225)),
    "0 a 1": ((0.0, 0.0, 0.0), (1.0, 1.0, 1.0)),
    "-1 a 1": ((0.5, 0.5, 0.5), (0.5, 0.5, 0.5)),
}


class ExternalModel:
    def __init__(self, onnx: bytes, info: dict):
        import onnxruntime as ort

        so = ort.SessionOptions()
        so.log_severity_level = 3
        try:
            # desde memoria: un modelo no puede hacer referencia a otros archivos de la computadora
            self.session = ort.InferenceSession(onnx, so, providers=["CPUExecutionProvider"])
        except Exception as exc:
            raise ValueError("No se pudo abrir el modelo. Tiene que ser un .onnx completo, en un solo archivo.") from exc
        self.info = info
        self.especies: list[str] = info["especies"]
        inputs, outputs = self.session.get_inputs(), self.session.get_outputs()
        if len(inputs) != 1 or inputs[0].type != "tensor(float)" or len(inputs[0].shape) != 4:
            raise ValueError("El modelo tiene que recibir una sola imagen en color (float32, 4 dimensiones: N×3×alto×ancho o N×alto×ancho×3).")
        self.input = inputs[0].name
        shape = inputs[0].shape
        if shape[1] == 3 or shape[3] != 3:
            self.channels_first, (h, w) = True, shape[2:]
            if isinstance(shape[1], int) and shape[1] != 3:
                raise ValueError(f"El modelo recibe {shape[1]} canales y tienen que ser 3 (rojo, verde, azul).")
        else:
            self.channels_first, (h, w) = False, shape[1:3]
        # si el modelo acepta cualquier tamaño, el habitual
        self.size = (h if isinstance(h, int) and h > 0 else 224, w if isinstance(w, int) and w > 0 else 224)
        self.batch = shape[0] if isinstance(shape[0], int) and shape[0] > 0 else None
        if max(self.size) > 2048 or (self.batch or 1) > 256:
            raise ValueError("El modelo pide imágenes demasiado grandes.")
        self.output = outputs[0].name
        try:
            out = self._run(np.zeros((1, 3, *self.size), np.float32))
        except Exception as exc:
            raise ValueError(f"El modelo se abre pero no funciona con una imagen de prueba: {str(exc)[:200]}") from exc
        if out.ndim != 2 or len(out) != 1 or not np.isfinite(out).all():
            raise ValueError("El modelo tiene que devolver un puntaje por especie para cada imagen (N×especies).")
        if out.shape[1] != len(self.especies):
            raise ValueError(f"El modelo devuelve {out.shape[1]} puntajes y la lista tiene {len(self.especies)} especies. "
                             "Tiene que haber una especie por línea, en el mismo orden que el modelo.")

    def _prepare(self, im: Image.Image) -> np.ndarray:
        h, w = self.size
        im = im.convert("RGB")
        k = max(h / im.height, w / im.width)   # se achica y se recorta el centro, sin deformar
        im = im.resize((max(w, round(im.width * k)), max(h, round(im.height * k))), Image.BICUBIC)
        x, y = (im.width - w) // 2, (im.height - h) // 2
        a = np.asarray(im.crop((x, y, x + w, y + h)), np.float32) / 255
        mean, std = NORMALIZACION[self.info["normalizacion"]]
        return ((a - np.array(mean, np.float32)) / np.array(std, np.float32)).transpose(2, 0, 1)

    def _run(self, x: np.ndarray) -> np.ndarray:
        n, size = len(x), self.batch or 16
        if not self.channels_first:
            x = x.transpose(0, 2, 3, 1)
        out = []
        for i in range(0, n, size):
            part = x[i:i + size]
            if self.batch and len(part) < size:   # el modelo exige siempre la misma cantidad
                part = np.concatenate([part, np.zeros((size - len(part), *part.shape[1:]), np.float32)])
            out.append(np.asarray(self.session.run([self.output], {self.input: part})[0]))
        return np.concatenate(out)[:n]

    def predict(self, images: list[Image.Image]) -> np.ndarray:
        """Probabilidades (imágenes × especies del modelo)."""
        z = self._run(np.stack([self._prepare(im) for im in images])).astype(np.float64)
        if (z >= 0).all() and np.allclose(z.sum(1), 1, atol=0.01):
            return z.astype(np.float32)
        z = np.exp(z - z.max(1, keepdims=True))
        return (z / z.sum(1, keepdims=True)).astype(np.float32)


# ---------------------------------------------------------------- especies
def parse_species(text: str) -> list[str]:
    """Una especie por línea, en el orden del modelo."""
    names = [ln.strip().strip('"').strip() for ln in text.lstrip("\ufeff").splitlines()]
    names = [n for n in names if n]
    if len(names) < 2:
        raise ValueError("La lista tiene que tener al menos 2 especies, una por línea.")
    if len(names) > MAX_CLASES or max(map(len, names)) > 200:
        raise ValueError("La lista de especies es demasiado larga.")
    return names


def resolve(names: list[str], species_df) -> list[str | None]:
    """Con qué especie de la lista del proyecto se corresponde cada una del modelo (None si no está)."""
    from .training import suggest_species

    listed = species_df["cientifico"].tolist()
    out = []
    for n in names:
        clean = n.replace("_", " ").strip()
        sp = canonical(clean, listed)
        if sp not in listed:
            sp = suggest_species(clean, species_df)
            sp = canonical(sp, listed) if sp else None
        out.append(sp if sp in listed else None)
    return out


def to_list(p: np.ndarray, resolved: list[str | None], order: list[str]) -> np.ndarray:
    """Pasa las probabilidades al orden de la lista del proyecto. Las especies del modelo que no están en la
    lista quedan en columnas aparte, al final: así un 95 % para otra especie no se convierte en certeza."""
    idx = {s: i for i, s in enumerate(order)}
    out = np.zeros((len(p), len(order)))
    for j, sp in enumerate(resolved):
        if sp is not None:
            out[:, idx[sp]] += p[:, j]
    return np.concatenate([out, p[:, [sp is None for sp in resolved]]], axis=1)


# ---------------------------------------------------------------- modelos guardados
def folder() -> Path:
    return db.WORKSPACE / "modelos_especies"


def add(onnx: bytes, especies: list[str], nombre: str, normalizacion: str) -> str:
    """Valida y guarda un modelo. Devuelve su identificador; ValueError con un mensaje claro si no sirve."""
    nombre = nombre.strip()[:60]
    if not nombre:
        raise ValueError("Falta el nombre del modelo.")
    if normalizacion not in NORMALIZACION:
        raise ValueError("Forma de preparar los colores desconocida.")
    info = {"nombre": nombre, "especies": especies, "normalizacion": normalizacion,
            "agregado": datetime.now().isoformat(timespec="seconds")}
    model = ExternalModel(onnx, info)
    info["tamano"] = list(model.size)
    mid = hashlib.sha256(onnx + json.dumps([especies, normalizacion]).encode()).hexdigest()[:16]
    d = folder() / mid
    d.mkdir(parents=True, exist_ok=True)
    (d / "modelo.onnx").write_bytes(onnx)
    (d / "modelo.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")   # al final: sin él no cuenta
    return mid


def available() -> dict[str, dict]:
    out = {}
    for f in sorted(folder().glob("*/modelo.json")):
        if re.fullmatch(r"[0-9a-f]{16}", f.parent.name) and (f.parent / "modelo.onnx").exists():
            out[f.parent.name] = json.loads(f.read_text(encoding="utf-8"))
    return out


def active() -> str | None:
    """Identificador del modelo elegido, o None si se usa el del programa."""
    mid = db.get_settings().get("modelo_especies") or None
    return mid if mid in available() else None


def select(mid: str | None) -> None:
    db.set_setting("modelo_especies", mid or "")


def delete(mid: str) -> None:
    if mid not in available():
        return
    if active() == mid:
        select(None)
    load.cache_clear()
    shutil.rmtree(folder() / mid)
    with db.session() as con:
        con.execute("DELETE FROM predicciones WHERE modelo=?", (mid,))


@lru_cache(maxsize=1)
def load(mid: str, _folder: str = "") -> ExternalModel:
    d = folder() / mid
    return ExternalModel((d / "modelo.onnx").read_bytes(), json.loads((d / "modelo.json").read_text(encoding="utf-8")))


def predict_event(con, eid: int, mid: str, resolved, order: list[str], kmax: int) -> tuple[str, float, list]:
    """(especie, confianza, las 3 primeras) de un evento, con lo que ya calculó `pipeline.predict_external`."""
    from .classifier import aggregate

    rows = con.execute("SELECT d.conf, p.probs FROM detections d JOIN media m ON m.id=d.media_id "
                       "JOIN predicciones p ON p.det_id=d.id AND p.modelo=? WHERE m.event_id=? "
                       "ORDER BY d.conf DESC LIMIT ?", (mid, eid, kmax)).fetchall()
    if not rows:
        return NO_IDENTIFICADO, 0.0, []
    P = to_list(np.stack([np.frombuffer(r["probs"], np.float32) for r in rows]), resolved, order)
    p = aggregate(P, np.array([r["conf"] for r in rows]))
    top = [(order[i], round(float(p[i]), 3)) for i in np.argsort(-p[:len(order)])[:3]]
    if p.argmax() >= len(order):   # lo más probable es algo que no está en la lista
        return NO_IDENTIFICADO, round(float(p.max()), 3), top
    return top[0][0], top[0][1], top


def evaluate(mid: str, progress=None) -> dict:
    """Acierto de un modelo en los eventos que el experto revisó uno por uno."""
    from .pipeline import predict_external
    from .species import SPECIAL, load_species

    sp = load_species()
    order = sp["cientifico"].tolist()
    kmax = int(db.get_settings()["max_recortes_evento"])
    ev = db.df("SELECT id, especie FROM events WHERE revisado=1 AND origen IS NULL AND md_estado='animal' "
               "AND COALESCE(revisor,'') NOT LIKE '%(bloque)%' AND especie IS NOT NULL")
    ev = ev[~ev["especie"].isin(SPECIAL)]
    predict_external(ev["id"].tolist(), mid, progress)
    resolved = resolve(load(mid, str(folder())).especies, sp)
    with db.session() as con:
        ok = sum(predict_event(con, int(e), mid, resolved, order, kmax)[0] == canonical(s, order)
                 for e, s in zip(ev["id"], ev["especie"]))
    return {"modelo": mid, "eventos": len(ev), "aciertos": int(ok)}
