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


def canonical(name: str, listed) -> str:
    """El nombre con que `name` figura en la lista. Los animales domésticos se escriben de dos formas
    (Canis lupus familiaris / Canis familiaris) y son la misma especie."""
    listed = list(listed)
    if name in listed:
        return name

    def key(s):
        w = s.split()
        return (w[0], w[-1]) if len(w) > 1 else None

    same = [s for s in listed if key(s) and key(s) == key(name)]
    return same[0] if len(same) == 1 else name


def missing_species(names, listed) -> list[str]:
    """Cuáles de `names` no están en la lista, con ningún nombre: la IA no las puede proponer."""
    listed = list(listed)
    return sorted({n for n in names if canonical(n, listed) not in listed})


def add_species(names) -> list[str]:
    """Agrega especies a la lista del proyecto, con los datos de la lista inicial si están ahí."""
    from . import cloudsync, db

    sp = pd.read_csv(species_csv_path(), dtype=str).fillna("")
    base = pd.read_csv(DEFAULT_CSV, dtype=str).fillna("").set_index("cientifico", drop=False)
    new = missing_species(names, sp["cientifico"].str.strip())
    if new:
        rows = [base.loc[n].to_dict() if n in base.index else
                {"cientifico": n, "comun": n, "grupo": "otro", "guardar_imagen": "1", "prompt": ""} for n in new]
        pd.concat([sp, pd.DataFrame(rows)], ignore_index=True).fillna("").to_csv(db.SPECIES_PATH, index=False)
        cloudsync.push_db(db.WORKSPACE, force=True)
    return new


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
