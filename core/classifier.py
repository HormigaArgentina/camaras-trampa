"""Reconocimiento de especies.

Dos niveles:
1. BioCLIP (modelo de fauna entrenado con el "árbol de la vida"): clasifica sin
   entrenamiento previo ("zero-shot") contra la lista de especies del lugar.
2. Modelo local: una regresión logística sobre los vectores (embeddings) de BioCLIP,
   entrenada con los eventos que el experto ya revisó y con fotos propias (core/training.py).
   Cuantos más ejemplos hay, más pesa el modelo local en la predicción final.
"""
from __future__ import annotations

import io
import pickle
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

from .species import canonical, prompt_for

BIOCLIP_ID = "hf-hub:imageomics/bioclip-2"
DIM = 768   # largo de los vectores de BIOCLIP_ID


class _Model:
    def __init__(self, model_id: str = BIOCLIP_ID):
        import open_clip
        import torch

        self.torch = torch
        # open_clip, si no logra descargar los pesos, inicializa al azar y sólo avisa.
        # Lo detectamos para no clasificar con un modelo vacío.
        import logging

        records: list[str] = []

        class _Catch(logging.Handler):
            def emit(self, record):
                records.append(record.getMessage())

        for name in ("open_clip", "httpx", "huggingface_hub", "root"):
            logging.getLogger(name).setLevel(logging.WARNING)
        h = _Catch()
        logging.getLogger().addHandler(h)
        try:
            self.model, _, self.preprocess = open_clip.create_model_and_transforms(model_id)
        finally:
            logging.getLogger().removeHandler(h)
        if any("initialized randomly" in r or "Could not find/download" in r for r in records):
            raise RuntimeError(
                "No se pudieron descargar los pesos de BioCLIP desde Hugging Face. "
                "Revisá la conexión a internet y volvé a intentar."
            )
        self.tokenizer = open_clip.get_tokenizer(model_id)
        self.model.eval()
        self._text_cache: dict[tuple, np.ndarray] = {}

    def embed_images(self, images: list[Image.Image], batch: int = 16) -> np.ndarray:
        out = []
        with self.torch.no_grad():
            for i in range(0, len(images), batch):
                x = self.torch.stack([self.preprocess(im.convert("RGB")) for im in images[i : i + batch]])
                f = self.model.encode_image(x)
                f = f / f.norm(dim=-1, keepdim=True)
                out.append(f.cpu().numpy().astype(np.float32))
        return np.concatenate(out) if out else np.zeros((0, DIM), np.float32)

    def embed_texts(self, prompts: list[str]) -> np.ndarray:
        key = tuple(prompts)
        if key not in self._text_cache:
            with self.torch.no_grad():
                t = self.model.encode_text(self.tokenizer(prompts))
                t = t / t.norm(dim=-1, keepdim=True)
            self._text_cache[key] = t.cpu().numpy().astype(np.float32)
        return self._text_cache[key]


@lru_cache(maxsize=1)
def get_model() -> _Model:
    return _Model()


def emb_to_blob(v: np.ndarray) -> bytes:
    return v.astype(np.float16).tobytes()


def blob_to_emb(b: bytes) -> np.ndarray:
    return np.frombuffer(b, dtype=np.float16).astype(np.float32)


def zero_shot_probs(embs: np.ndarray, species_df) -> np.ndarray:
    """Probabilidades por especie para cada recorte (filas)."""
    prompts = [prompt_for(r) for _, r in species_df.iterrows()]
    t = get_model().embed_texts(prompts)
    logits = 100.0 * embs @ t.T
    logits -= logits.max(axis=1, keepdims=True)
    p = np.exp(logits)
    return p / p.sum(axis=1, keepdims=True)


def aggregate(probs: np.ndarray, weights: np.ndarray | None = None) -> np.ndarray:
    """Combina las predicciones de varios recortes de un mismo evento."""
    if len(probs) == 0:
        return probs
    w = np.ones(len(probs)) if weights is None else np.asarray(weights, float)
    # media geométrica ponderada: premia el acuerdo entre recortes
    logp = np.log(np.clip(probs, 1e-9, 1.0))
    m = (w[:, None] * logp).sum(0) / w.sum()
    p = np.exp(m - m.max())
    return p / p.sum()


# ---------------------------------------------------------------- modelo local
class LocalModel:
    """Regresión logística entrenada con las etiquetas del experto."""

    def __init__(self, clf=None, classes=None, n_train=0, metrics=None):
        self.clf = clf
        self.classes = list(classes or [])
        self.n_train = n_train
        self.metrics = metrics or {}

    @property
    def ready(self) -> bool:
        return self.clf is not None and len(self.classes) >= 2

    def seen(self, species_order: list[str]) -> np.ndarray:
        """Qué especies de la lista tienen ejemplos."""
        return np.isin(species_order, [canonical(c, species_order) for c in self.classes])

    def predict(self, embs: np.ndarray, species_order: list[str]) -> np.ndarray:
        """Probabilidades reordenadas según species_order (0 para clases no vistas)."""
        p = self.clf.predict_proba(embs)
        out = np.zeros((len(embs), len(species_order)))
        idx = {s: i for i, s in enumerate(species_order)}
        for j, c in enumerate(self.clf.classes_):
            c = canonical(c, species_order)
            if c in idx:
                out[:, idx[c]] += p[:, j]
        s = out.sum(1, keepdims=True)
        s[s == 0] = 1
        return out / s

    def save(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as f:
            pickle.dump(self.__dict__, f)

    @classmethod
    def load(cls, path: Path) -> "LocalModel":
        if not Path(path).exists():
            return cls()
        with open(path, "rb") as f:
            d = pickle.load(f)
        m = cls()
        m.__dict__.update(d)
        if m.clf is not None and m.clf.n_features_in_ != DIM:
            return cls()   # se entrenó con otra versión de BioCLIP: hay que volver a entrenar
        return m


def blend_weight(n_class_examples: int, half: int = 20) -> float:
    """Peso del modelo local: 0 sin ejemplos, 0.5 con `half` ejemplos, →1 con muchos."""
    return n_class_examples / (n_class_examples + half)


def combine(pz: np.ndarray, pl: np.ndarray, seen: np.ndarray, n_train: int) -> np.ndarray:
    """Une BioCLIP (`pz`) con el modelo local (`pl`). `seen`: especies con ejemplos.

    El modelo local no puede proponer especies que nunca vio. Para ésas se conserva la mitad
    de lo que diga BioCLIP: con todo su peso taparía aciertos del modelo local, y con cero
    una especie sin ejemplos no se propondría nunca."""
    if not seen.any():
        return pz
    a = blend_weight(n_train, half=60)
    new = np.where(seen, 0.0, 0.5 * pz)
    trained = pl * (1 - new.sum(-1, keepdims=True)) + new
    return (1 - a) * pz + a * trained


def _fit(X, y):
    from sklearn.linear_model import LogisticRegression

    # C=30: el que mejor calibra el % sobre vectores de BioCLIP 2 (probado con fotos de cámaras trampa)
    return LogisticRegression(C=30, max_iter=2000, class_weight="balanced").fit(X, y)


def train_local(X: np.ndarray, y: list[str], groups: list, fotos: list, species_df):
    """Entrena la regresión logística y estima cuánto acierta el sistema completo.

    `groups`: recortes tomados juntos, que nunca se reparten entre aprender y evaluar.
    `fotos`: foto o evento de cada recorte; el acierto se cuenta por foto, no por recorte."""
    import pandas as pd
    from sklearn.model_selection import GroupKFold

    y, groups, fotos = np.asarray(y), np.asarray(groups), np.asarray(fotos)
    classes, counts = np.unique(y, return_counts=True)
    metrics: dict = {"n_recortes": int(len(y)), "n_fotos": int(len(np.unique(fotos))),
                     "clases": dict(zip(classes.tolist(), counts.tolist()))}
    if len(classes) < 2:
        return LocalModel(), metrics
    n_groups = len(np.unique(groups))
    if n_groups >= 5:
        # se evalúa contra la lista de especies más las que sólo están en los ejemplos
        extra = [s for s in classes if s not in set(species_df["cientifico"])]
        cand = pd.concat([species_df, pd.DataFrame({"cientifico": extra})], ignore_index=True).fillna("")
        order = cand["cientifico"].tolist()
        pz = zero_shot_probs(X, cand)
        after = pz.copy()
        for tr, te in GroupKFold(n_splits=5).split(X, y, groups):
            if len(np.unique(y[tr])) < 2:
                continue
            m = LocalModel(_fit(X[tr], y[tr]), np.unique(y[tr]).tolist(), len(tr))
            after[te] = combine(pz[te], m.predict(X[te], order), m.seen(order), len(tr))
        units = pd.Series(np.arange(len(y))).groupby(fotos).apply(np.array)
        r = pd.DataFrame({"especie": [y[u[0]] for u in units],
                          "p_antes": [order[int(aggregate(pz[u]).argmax())] for u in units],
                          "p_ahora": [order[int(aggregate(after[u]).argmax())] for u in units]})
        r["antes"], r["ahora"] = r["p_antes"] == r["especie"], r["p_ahora"] == r["especie"]
        metrics["exactitud_base"], metrics["exactitud_cv"] = float(r["antes"].mean()), float(r["ahora"].mean())
        rows = []
        for s, d in r.groupby("especie"):
            wrong = d.loc[~d["ahora"], "p_ahora"]
            rows.append({"especie": s, "fotos": len(d), "antes": float(d["antes"].mean()), "ahora": float(d["ahora"].mean()),
                         "confunde_con": wrong.mode().iloc[0] if len(wrong) else ""})
        metrics["por_especie"] = sorted(rows, key=lambda d: -d["fotos"])
    return LocalModel(_fit(X, y), classes.tolist(), int(len(y)), metrics), metrics


def crop(image: Image.Image, bbox, pad: float = 0.1, min_side: int = 64) -> Image.Image:
    """Recorta la caja de MegaDetector (x, y, w, h normalizados) con un margen."""
    W, H = image.size
    x, y, w, h = bbox
    px, py = w * pad, h * pad
    x0, y0 = max(0, (x - px) * W), max(0, (y - py) * H)
    x1, y1 = min(W, (x + w + px) * W), min(H, (y + h + py) * H)
    if x1 - x0 < min_side:
        c = (x0 + x1) / 2
        x0, x1 = max(0, c - min_side / 2), min(W, c + min_side / 2)
    if y1 - y0 < min_side:
        c = (y0 + y1) / 2
        y0, y1 = max(0, c - min_side / 2), min(H, c + min_side / 2)
    return image.crop((int(x0), int(y0), int(x1), int(y1)))


def thumb_bytes(img: Image.Image, size: int = 224) -> bytes:
    im = img.convert("RGB").copy()
    im.thumbnail((size, size))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=80)
    return b.getvalue()
