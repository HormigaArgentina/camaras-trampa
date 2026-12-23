"""Lee recursos/manual.md, el texto que comparten la página Ayuda y el manual en PDF."""
from __future__ import annotations

import re
from pathlib import Path

RECURSOS = Path(__file__).resolve().parent.parent / "recursos"
MANUAL_MD = RECURSOS / "manual.md"
MANUAL_PDF = RECURSOS / "manual_de_usuario.pdf"

# Páginas que abre cada tema, en el orden en que se usan
PAGINAS = {
    "primera-vez": ["pages/2_📥_Procesar.py"],
    "datos-nuevos": ["pages/2_📥_Procesar.py", "pages/1_⚙️_Configuración.py"],
    "revisar": ["pages/3_🔍_Revisar.py"],
    "resultados": ["pages/5_📊_Análisis.py", "pages/6_💾_Exportar.py", "pages/10_📋_Listado_de_archivos.py"],
    "ensenar": ["pages/4_🎯_Precisión_y_entrenamiento.py", "pages/8_🧠_Entrenar.py"],
    "compartir": ["pages/9_🤝_Compartir.py"],
    "problemas": [],
}


def temas() -> dict[str, tuple[str, str]]:
    """{tema: (título, texto)}, en el orden del manual."""
    text = re.sub(r"<!--.*?-->\n?", "", MANUAL_MD.read_text(encoding="utf-8"), flags=re.S)
    parts = re.split(r"^## (.+?) \{#([\w-]+)\}\s*$", text, flags=re.M)
    return {parts[i + 1]: (parts[i], parts[i + 2].strip()) for i in range(1, len(parts), 3)}
