"""Lectura de la marca de agua (sello de datos) impresa por la cámara.

Ejemplo de sello:  "◯ 🌡 17 °C 62 °F 2026/12/07 02:25:29 0017"
De ahí se extrae: temperatura (°C y °F), fecha, hora y número de registro.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache

import numpy as np
from PIL import Image

# Franja inferior donde las cámaras imprimen el sello (fracción de la altura).
STRIP_FRACTION = 0.08
# Parte derecha del sello (el ícono de luna y el termómetro quedan a la izquierda).
STRIP_LEFT = 0.30

_RE_DATETIME = re.compile(
    r"(\d{4})\s*[/\-.]\s*(\d{1,2})\s*[/\-.]\s*(\d{1,2})\s*"
    r"(\d{1,2})\s*:\s*(\d{2})\s*:\s*(\d{2})\s*(\d{3,5})?"
)
_RE_TEMP_C = re.compile(r"(-?\d{1,2})\s*°?\s*(?:℃|C)")
_RE_TEMP_F = re.compile(r"(-?\d{1,3})\s*°?\s*(?:℉|F)")


@dataclass
class Stamp:
    raw_text: str = ""
    datetime: datetime | None = None
    temp_c: float | None = None
    temp_f: float | None = None
    seq_num: int | None = None

    @property
    def ok(self) -> bool:
        return self.datetime is not None


@lru_cache(maxsize=1)
def _engine():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR()


def parse_stamp_text(text: str) -> Stamp:
    """Interpreta el texto leído del sello. Tolera espacios faltantes."""
    st = Stamp(raw_text=text)
    m = _RE_DATETIME.search(text)
    if m:
        y, mo, d, h, mi, s, seq = m.groups()
        try:
            st.datetime = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s))
        except ValueError:
            st.datetime = None
        if seq:
            st.seq_num = int(seq)
        before = text[: m.start()]
    else:
        before = text
    mc = _RE_TEMP_C.search(before)
    mf = _RE_TEMP_F.search(before)
    if mc:
        st.temp_c = float(mc.group(1))
    if mf:
        st.temp_f = float(mf.group(1))
    # Si sólo se leyó °F, convertir.
    if st.temp_c is None and st.temp_f is not None:
        st.temp_c = round((st.temp_f - 32) * 5 / 9, 1)
    # Control de coherencia entre °C y °F (descarta lecturas erróneas del OCR).
    if st.temp_c is not None and st.temp_f is not None:
        if abs(st.temp_c * 9 / 5 + 32 - st.temp_f) > 2.5:
            st.temp_c = round((st.temp_f - 32) * 5 / 9, 1)
    return st


def _bar_top(gray: np.ndarray) -> int | None:
    """Encuentra el borde superior de la barra negra del sello (si la hay)."""
    h = gray.shape[0]
    med = np.median(gray[:, ::4], axis=1)
    top = h
    for y in range(h - 1, int(h * 0.85), -1):
        if med[y] < 45:
            top = y
        elif top < h and y < top - 2:
            break
    return top if h - top >= 8 else None


def _ocr(strip: Image.Image, max_w: int | None) -> Stamp:
    if max_w and strip.width > max_w:
        ratio = max_w / strip.width
        strip = strip.resize((max_w, max(1, int(strip.height * ratio))))
    result, _ = _engine()(np.array(strip))
    return parse_stamp_text(" ".join(r[1] for r in (result or [])))


def read_stamp(image: Image.Image) -> Stamp:
    """Recorta la franja del sello y la lee con OCR, probando varios recortes."""
    w, h = image.size
    gray = np.asarray(image.convert("L").crop((0, int(h * 0.85), w, h)))
    top = _bar_top(gray)
    tops = []
    if top is not None:
        tops.append(int(h * 0.85) + max(0, top - 3))
    tops += [int(h * (1 - f)) for f in (STRIP_FRACTION, 0.05, 0.065)]
    best = Stamp()
    for y0 in tops:
        strip = image.crop((int(w * STRIP_LEFT), y0, w, h)).convert("L")
        for max_w in (1600, None, 2400):  # 1600 px de ancho alcanza y es lo más rápido
            st = _ocr(strip, max_w)
            if st.ok and st.temp_c is not None:
                return st
            if st.ok and not best.ok:
                best = st
    return best
