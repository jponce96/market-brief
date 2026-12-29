"""Arma el PDF simple que va adjunto al mail.

Toma el contenido del día y lo pone en texto corrido: titular, tablero, todas
las noticias y, al final, tablas con datos a seguir, calendario y tesis. Sin
gráficos. Si solo está el informe en el formato anterior, imprime ese.

Usa el Chrome que ya viene instalado en las máquinas de GitHub, así que no
hay nada que instalar. Si no encuentra ningún navegador, avisa y sigue sin
PDF: el mail igual sale con el HTML adjunto.

    python scripts/armar_pdf.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

import contenido as con
from comun import DIR_DATOS, asegurar_carpetas, log

ARCHIVO_HTML = DIR_DATOS / "informe.html"
CANDIDATOS = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"]


def buscar_navegador() -> str | None:
    for nombre in CANDIDATOS:
        ruta = shutil.which(nombre)
        if ruta:
            return ruta
    return None


ESTILO_PDF = """
@page { size: A4; margin: 15mm 14mm; }
body { margin: 0; font: 10.5pt/1.5 system-ui, sans-serif; color: #12120f; }
h1 { font: 600 20pt/1.15 Georgia, serif; margin: 4pt 0 6pt; }
h2 { font: 600 13.5pt/1.25 Georgia, serif; margin: 16pt 0 3pt; break-after: avoid; }
h3 { font-size: 10.5pt; margin: 12pt 0 4pt; break-after: avoid; }
p { margin: 5pt 0; orphans: 3; widows: 3; }
.meta, .nota, footer { font-size: 8.5pt; color: #6a6962; }
.meta { margin: 0; }
.resumen { color: #4a4945; font-style: italic; }
.aviso { background: #fdf4e3; padding: 6pt 8pt; }
table { border-collapse: collapse; width: 100%; font-size: 8.5pt; }
th, td { padding: 1.7pt 5pt; text-align: right; border-top: 0.5pt solid #d8d7cf; vertical-align: top; }
th:first-child, td:first-child, .izq td, .izq th { text-align: left; }
thead th { border-top: 0; color: #6a6962; }
.grupo th { background: #e9f0fa; }
tr { break-inside: avoid; }
.up { color: #006300; } .down { color: #b52b2b; }
* { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
"""


def _tabla(encabezados: list[str], filas: list[list[str]]) -> str:
    cabeza = "".join(f"<th>{e}</th>" for e in encabezados)
    cuerpo = "".join("<tr>" + "".join(f"<td>{celda}</td>" for celda in fila) + "</tr>" for fila in filas)
    return f'<table class="izq"><thead><tr>{cabeza}</tr></thead><tbody>{cuerpo}</tbody></table>'


def html_simple(c: dict, datos: dict) -> str:
    """El informe en texto, desde el mismo contenido que la página."""
    e, t = con.esc, con.texto
    partes = [f'<p class="meta">Market Brief · {con.fecha_larga(c["fecha"])}</p><h1>{e(c["titular"])}</h1>']
    if c["bajada"]:
        partes.append(f"<p>{t(c['bajada'])}</p>")
    if c["aviso_datos"]:
        partes.append(f'<p class="aviso">{t(c["aviso_datos"])}</p>')
    partes.append(f"<h2>Closing board</h2>{con.tablero(c, datos)}")
    for b in c["bloques"]:
        partes.append(
            f'<h2>{e(b["titulo"])}</h2><p class="meta">{e(b["tema"])}</p><p class="resumen">{t(b["resumen"])}</p>'
            + "".join(f"<p>{t(p)}</p>" for p in b["cuerpo"])
        )
        if b["fuentes"]:
            links = "; ".join(f'<a href="{e(f["url"])}">{e(f["nombre"])}</a>' for f in b["fuentes"])
            partes.append(f'<p class="meta">Sources: {links}</p>')
    if c["datos_a_seguir"]:
        partes.append("<h2>Data to watch</h2>" + _tabla(
            ["Data", "Last", "Change"],
            [[e(d["nombre"]), e(d["valor"]), con.flecha(d) + (" bp" if d["unidad"] == "bp" else "")]
             for d in c["datos_a_seguir"]]))
    if c["calendario"]:
        nivel = {"alta": "High", "media": "Medium", "baja": "Low"}
        partes.append("<h2>Calendar (Buenos Aires time)</h2>" + _tabla(
            ["Day", "Time", "Event", "Importance"],
            [[con.fecha_corta(x["fecha"]), e(x.get("hora") or "—"), e(x["evento"]), nivel[x["importancia"]]]
             for x in c["calendario"]]))
    if c["tesis"]:
        partes.append("<h2>Theses under watch</h2>" + _tabla(
            ["Status", "Thesis", "Today"],
            [[con.ESTADOS[x["estado"]], e(x["titulo"]), t(x["nota"])] for x in c["tesis"]]))
    partes.append(f"<footer>{con.faltantes(c)}{con.LEGAL}</footer>")
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Market Brief</title>'
            f"<style>{ESTILO_PDF}</style></head><body>{''.join(partes)}</body></html>")


def documento() -> str | None:
    """El HTML a imprimir: el contenido nuevo si sirve; si no, el informe armado."""
    if con.ARCHIVO_CONTENIDO.exists():
        try:
            c, _ = con.revisar(con.leer_json(con.ARCHIVO_CONTENIDO), hoy=date.today())
            return html_simple(c, con.leer_datos())
        except ValueError as error:
            log(f"El contenido no sirve para el PDF: {error}")
    if ARCHIVO_HTML.exists():
        return envolver(ARCHIVO_HTML.read_text(encoding="utf-8"))
    return None


def envolver(html: str) -> str:
    """El informe viene sin cabecera porque así lo publica la plataforma.

    Para imprimirlo hace falta un documento completo, con los fondos de color
    forzados: si no, Chrome imprime las tablas y los recuadros en blanco.
    """
    return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<style>
  :root {{ color-scheme: light; }}
  body {{ margin: 0; font: 14px system-ui, sans-serif; background: #f6f6f2; }}
  img {{ max-width: 100%; }}
  * {{ -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }}
  @page {{ size: A4; margin: 14mm 12mm; }}
  section, figure, .step {{ break-inside: avoid; }}
  h2 {{ break-after: avoid; }}
</style>
</head><body>{html}</body></html>"""


def main() -> None:
    asegurar_carpetas()

    html = documento()
    if html is None:
        log("No hay informe para convertir. Salteo el PDF.")
        return

    navegador = buscar_navegador()
    if not navegador:
        log("No encontré Chrome ni Chromium. El mail va a ir solo con el HTML adjunto.")
        return

    destino = DIR_DATOS / f"market-brief-{date.today():%Y-%m-%d}.pdf"

    with tempfile.TemporaryDirectory() as tmp:
        fuente = Path(tmp) / "informe.html"
        fuente.write_text(html, encoding="utf-8")

        comando = [
            navegador,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--virtual-time-budget=10000",
            "--no-pdf-header-footer",
            f"--print-to-pdf={destino}",
            fuente.as_uri(),
        ]
        log("Generando el PDF")
        resultado = subprocess.run(comando, capture_output=True, text=True, timeout=180)

    if not destino.exists() or destino.stat().st_size < 10_000:
        log(f"El PDF no salió bien, sigo sin él. Salida del navegador: {resultado.stderr[-400:]}")
        destino.unlink(missing_ok=True)
        return

    log(f"PDF listo: {destino.name} ({destino.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    try:
        main()
    except subprocess.TimeoutExpired:
        log("El navegador tardó demasiado. Sigo sin PDF.")
    sys.exit(0)
