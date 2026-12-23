"""Arma recursos/manual_de_usuario.pdf a partir de recursos/manual.md y las imágenes de herramientas/manual/.
Uso: pip install markdown playwright;  python herramientas/manual_pdf.py"""
import base64
import os
import re
import sys
from pathlib import Path

import markdown
from playwright.sync_api import sync_playwright

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
from core.ayuda import MANUAL_MD, MANUAL_PDF, temas  # noqa: E402

CSS = """
body{font:10pt/1.45 'Segoe UI','DejaVu Sans',Arial,'Noto Color Emoji',sans-serif;color:#222;margin:0}
h1{font-size:23pt;color:#2e7d32;margin:0 0 2pt;line-height:1.2}
.sub{color:#555;margin:0 0 16pt}
h2{font-size:15pt;color:#2e7d32;border-bottom:1.5pt solid #2e7d32;padding-bottom:3pt;margin:22pt 0 8pt;break-after:avoid}
#datos-nuevos{break-before:page}
p{margin:0 0 7pt} ul,ol{margin:0 0 8pt;padding-left:18pt} li{margin-bottom:3pt;break-inside:avoid}
pre{background:#f1f5f1;padding:8pt;border-radius:4pt;font-size:9.5pt;break-inside:avoid}
code{font-family:Consolas,'DejaVu Sans Mono',monospace;font-size:9.5pt}
table{break-inside:avoid;border-collapse:collapse;width:100%;font-size:9.5pt} td,th{border:.5pt solid #bbb;padding:4pt 6pt;text-align:left;vertical-align:top}
tr{break-inside:avoid} td:first-child{white-space:nowrap}
figure{margin:8pt 0 12pt;break-inside:avoid} figure img{width:100%;border:.5pt solid #bbb;border-radius:4pt}
figcaption{font-size:9pt;color:#555;margin-top:3pt}
.indice{background:#f1f5f1;border-radius:4pt;padding:9pt 12pt;break-inside:avoid} .indice a{color:#2e7d32}
.indice ul{margin:4pt 0 0;list-style:none;padding:0}
"""


def figura(m):
    b64 = base64.b64encode((BASE / "herramientas" / "manual" / m[1]).read_bytes()).decode()
    return f'\n<figure><img src="data:image/png;base64,{b64}"><figcaption>{m[2].strip()}</figcaption></figure>\n'


def main():
    text = re.sub(r"<!-- imagen: (\S+) \| (.+?) -->", figura, MANUAL_MD.read_text(encoding="utf-8"))
    # Python-Markdown pide una línea en blanco antes de cada lista
    text = re.sub(r"^((?!- |\d+\. |\s).+)\n(- |\d+\. )", r"\1\n\n\2", text, flags=re.M)
    body = markdown.markdown(text, extensions=["tables", "attr_list", "fenced_code"])
    indice = "".join(f'<li><a href="#{k}">{t}</a></li>' for k, (t, _) in temas().items())
    html = (f'<!doctype html><html lang="es"><meta charset="utf-8"><title>Manual de usuario · Cámaras Trampa</title>'
            f"<style>{CSS}</style><h1>Cámaras Trampa</h1><p class='sub'>Manual de usuario</p>"
            f'<div class="indice"><b>¿Qué querés hacer?</b><ul>{indice}</ul></div>{body}</html>')
    with sync_playwright() as p:
        br = p.chromium.launch(executable_path=os.environ.get("CHROMIUM"))  # sin la variable, el de Playwright
        pg = br.new_page()
        pg.set_content(html)
        pg.pdf(path=str(MANUAL_PDF), format="A4", display_header_footer=True, header_template="<span></span>",
               footer_template='<div style="font-size:8px;width:100%;text-align:center;color:#777">'
                               'Página <span class="pageNumber"></span> de <span class="totalPages"></span></div>',
               margin={"top": "17mm", "bottom": "17mm", "left": "18mm", "right": "18mm"})
        br.close()
    print(MANUAL_PDF, MANUAL_PDF.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
