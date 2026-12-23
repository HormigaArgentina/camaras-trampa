"""Lista de especies editable (especies.csv)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

DEFAULT_CSV = Path(__file__).resolve().parent.parent / "especies.csv"

# Categorías especiales que no son especies pero se registran.
VACIO = "Vacío"
PERSONA = "Persona"
VEHICULO = "Vehículo"
NO_IDENTIFICADO = "No identificado"
SPECIAL = [VACIO, PERSONA, VEHICULO, NO_IDENTIFICADO]


def species_csv_path() -> Path:
    """La lista editada se guarda en la carpeta de trabajo (y así se sincroniza con Dropbox)."""
    from . import db

    db.connect().close()  # asegura que se haya traído la copia de Dropbox
    return db.SPECIES_PATH if db.SPECIES_PATH.exists() else DEFAULT_CSV


def load_species(csv_path: str | Path | None = None) -> pd.DataFrame:
    df = pd.read_csv(csv_path or species_csv_path(), dtype=str).fillna("")
    df["cientifico"] = df["cientifico"].str.strip()
    df["comun"] = df["comun"].str.strip()
    df["guardar_imagen"] = df["guardar_imagen"].map(lambda v: str(v).strip() in ("1", "si", "sí", "true", "True"))
    df["etiqueta"] = df["comun"] + " (" + df["cientifico"] + ")"
    return df


def prompt_for(row) -> str:
    """Texto que se le pasa a BioCLIP para cada especie."""
    if row.get("prompt"):
        return row["prompt"]
    return f"a camera trap photo of {row['cientifico']}"


def keep_media_map(df: pd.DataFrame) -> dict[str, bool]:
    m = dict(zip(df["cientifico"], df["guardar_imagen"]))
    m.update({VACIO: False, PERSONA: False, VEHICULO: False, NO_IDENTIFICADO: True})
    return m


def common_name_map(df: pd.DataFrame) -> dict[str, str]:
    m = dict(zip(df["cientifico"], df["comun"]))
    for s in SPECIAL:
        m[s] = s
    return m
