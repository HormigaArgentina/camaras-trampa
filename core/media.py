"""Lectura de fotos y videos de las tarjetas."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

PHOTO_EXT = {".jpg", ".jpeg", ".png"}
VIDEO_EXT = {".avi", ".mp4", ".mov", ".mkv"}


def scan_folder(folder: str | Path) -> list[Path]:
    folder = Path(folder)
    files = [p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in PHOTO_EXT | VIDEO_EXT]
    return sorted(files)


def media_type(p: Path) -> str:
    return "video" if p.suffix.lower() in VIDEO_EXT else "foto"


def open_photo(p: Path) -> Image.Image:
    im = Image.open(p)
    im = ImageOps.exif_transpose(im)
    return im.convert("RGB")


def exif_datetime(p: Path) -> datetime | None:
    try:
        ex = Image.open(p).getexif()
        v = ex.get_ifd(0x8769).get(36867) or ex.get(306)
        if v:
            return datetime.strptime(v.strip("\x00 ")[:19], "%Y:%m:%d %H:%M:%S")
    except Exception:
        pass
    return None


def file_datetime(p: Path) -> datetime:
    return datetime.fromtimestamp(p.stat().st_mtime).replace(microsecond=0)


def video_info(p: Path) -> tuple[float, float, int]:
    cap = cv2.VideoCapture(str(p))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    cap.release()
    return fps, (n / fps if fps else 0.0), n


def video_frames(p: Path, sample_fps: float = 1.0):
    """Genera (segundo, imagen PIL) muestreando `sample_fps` cuadros por segundo.
    Salta directamente a cada cuadro (no decodifica los intermedios), lo que en los
    AVI MJPEG de las cámaras es varias veces más rápido."""
    cap = cv2.VideoCapture(str(p))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    step = max(1, int(round(fps / sample_fps)))
    if n <= 0:  # sin conteo de cuadros: lectura secuencial
        i = 0
        while cap.grab():
            if i % step == 0:
                ok, frame = cap.retrieve()
                if ok:
                    yield i / fps, Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            i += 1
    else:
        for i in range(0, n, step):
            cap.set(cv2.CAP_PROP_POS_FRAMES, i)
            ok, frame = cap.read()
            if not ok:
                break
            yield i / fps, Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    cap.release()


def first_frame(p: Path) -> Image.Image | None:
    cap = cv2.VideoCapture(str(p))
    ok, frame = cap.read()
    cap.release()
    return Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)) if ok else None


class VideoReader:
    """Acceso directo a cuadros sueltos de un video (sin decodificar los intermedios)."""

    def __init__(self, p: Path):
        self.cap = cv2.VideoCapture(str(p))
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30.0
        self.n = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        self.duration = self.n / self.fps if self.n > 0 else 0.0

    def frame(self, t: float) -> Image.Image | None:
        i = min(max(0, int(round(t * self.fps))), max(0, self.n - 1))
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        ok, fr = self.cap.read()
        return Image.fromarray(cv2.cvtColor(fr, cv2.COLOR_BGR2RGB)) if ok else None

    def close(self) -> None:
        self.cap.release()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
