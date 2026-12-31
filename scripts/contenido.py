"""Lee, revisa y convierte a HTML el contenido del día.

Claude escribe solo contenido, en contenido-AAAA-MM-DD.json. El diseño vive
en plantilla/. Todo texto que entra se escapa: lo único que se interpreta es
**negrita**. El formato completo está explicado en plantilla/CONTENIDO.md.
"""

from __future__ import annotations

import html
import json
import re
from datetime import date, timedelta
from pathlib import Path

from comun import ARCHIVO_DATOS, ARCHIVO_HISTORICO, DIR_CURVAS, DIR_DATOS

ARCHIVO_CONTENIDO = DIR_DATOS / "contenido.json"
MAX_BYTES = 80_000
ESTADOS = {"abierta": "Open", "confirmada": "Confirmed", "rota": "Broken"}
IMPORTANCIAS = ("alta", "media", "baja")
CASOS = ("A", "B", "C")
DIAS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MESES = ["January", "February", "March", "April", "May", "June", "July", "August",
         "September", "October", "November", "December"]

# config.json nombra los activos en castellano; el informe va en inglés.
INGLES = {
    "Equities US": "US equities", "Equities internacionales": "International equities",
    "Tasas US": "US rates", "Monedas": "Currencies", "Cripto": "Crypto",
    "Treasury 13 semanas": "Treasury 13-week", "Treasury 5 anios": "Treasury 5-year",
    "Treasury 10 anios": "Treasury 10-year", "Treasury 30 anios": "Treasury 30-year",
    "Oro": "Gold", "Cobre": "Copper", "Soja": "Soybeans",
}


# --------------------------------------------------------------------------
# lectura y revisión
# --------------------------------------------------------------------------
def leer_json(ruta: Path) -> dict:
    return json.loads(ruta.read_text(encoding="utf-8-sig"))


def leer_datos() -> dict:
    """Los cierres del día, o un tablero vacío si no hay archivo."""
    try:
        return leer_json(ARCHIVO_DATOS)
    except (OSError, ValueError):
        return {"filas": []}


def leer_historico() -> dict:
    """Los índices del gráfico que tienen datos. Vacío si no hay archivo: la pestaña no aparece."""
    try:
        indices = leer_json(ARCHIVO_HISTORICO)["indices"]
        return {k: i for k, i in indices.items() if len(i["fechas"]) > 1 and len(i["fechas"]) == len(i["cierres"])}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def leer_curvas() -> list[dict]:
    """Una curva por país, con su estado. Un archivo que falta o está roto no frena a los demás."""
    try:
        estados = leer_json(DIR_CURVAS / "estado.json")["paises"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    paises = []
    for clave, estado in estados.items():
        try:
            paises.append({**leer_json(DIR_CURVAS / f"{clave}.json"), "estado": estado["estado"]})
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return paises


def _dia(texto) -> date | None:
    try:
        return date.fromisoformat(str(texto))
    except ValueError:
        return None


def _numero(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def dias_habiles(desde: date, cantidad: int = 5) -> list[date]:
    """Los próximos días de lunes a viernes, contando el de partida."""
    dias, d = [], desde
    while len(dias) < cantidad:
        if d.weekday() < 5:
            dias.append(d)
        d += timedelta(days=1)
    return dias


def _faltan(item, campos: tuple[str, ...]) -> list[str]:
    if not isinstance(item, dict):
        return ["todo: tiene que ser un objeto"]
    return [c for c in campos if not isinstance(item.get(c), str) or not item[c].strip()]


def _problema_grafico(g) -> str | None:
    if not isinstance(g, dict) or g.get("tipo") not in ("barras", "linea"):
        return "el tipo tiene que ser 'barras' o 'linea'"
    if _faltan(g, ("titulo", "fuente")):
        return "necesita titulo y fuente"
    datos = g.get("datos")
    if not isinstance(datos, list) or not 2 <= len(datos) <= 400:
        return "datos tiene que ser una lista de 2 a 400 puntos"
    if not all(isinstance(d, dict) and d.get("etiqueta") and _numero(d.get("valor")) for d in datos):
        return "cada punto necesita etiqueta y un valor numérico"
    return None


def revisar(c: dict, hoy: date | None = None) -> tuple[dict, list[str]]:
    """Devuelve el contenido utilizable y la lista de problemas encontrados.

    Lo que está mal formado se descarta pieza por pieza, para que un error en
    una fila del calendario no deje al informe sin salir. Solo la falta de
    fecha, titular o noticias es fatal.
    """
    if not isinstance(c, dict):
        raise ValueError("el contenido tiene que ser un objeto JSON")
    fecha = _dia(c.get("fecha"))
    if not fecha:
        raise ValueError("falta la fecha, con formato AAAA-MM-DD")
    if hoy and fecha != hoy:
        raise ValueError(f"el contenido es del {fecha} y hoy es {hoy}")
    if _faltan(c, ("titular",)):
        raise ValueError("falta el titular")

    malos: list[str] = []
    r = {"fecha": fecha, "titular": c["titular"], "bajada": c.get("bajada") or ""}

    def lista(clave: str) -> list:
        valor = c.get(clave) or []
        if not isinstance(valor, list):
            malos.append(f"{clave}: tiene que ser una lista")
            return []
        return valor

    r["caso"] = c.get("caso_datos", "A")
    if r["caso"] not in CASOS:
        malos.append("caso_datos: tiene que ser A, B o C")
        r["caso"] = "B"
    r["aviso_datos"] = c.get("aviso_datos") or ""
    if r["caso"] != "A" and not r["aviso_datos"]:
        malos.append("aviso_datos: es obligatorio en los casos B y C")
        r["aviso_datos"] = "Today's closing data could not be fully verified. See the data notes at the end."
    r["nota_tablero"] = c.get("nota_tablero") or ""

    r["cierres_verificados"] = []
    for i, f in enumerate(lista("cierres_verificados"), 1):
        faltan = _faltan(f, ("nombre", "ultimo", "variacion", "fecha", "fuente"))
        if faltan:
            malos.append(f"cierres_verificados {i}: falta {', '.join(faltan)}")
        else:
            r["cierres_verificados"].append(f)

    r["bloques"] = []
    for i, b in enumerate(lista("bloques"), 1):
        faltan = _faltan(b, ("tema", "titulo", "resumen"))
        cuerpo = b.get("cuerpo") if isinstance(b, dict) else None
        if not isinstance(cuerpo, list) or not cuerpo or not all(isinstance(p, str) for p in cuerpo):
            faltan.append("cuerpo (lista de párrafos)")
        if faltan:
            malos.append(f"bloque {i}: falta {', '.join(faltan)}")
            continue
        b = dict(b)
        if b.get("grafico") is not None:
            problema = _problema_grafico(b["grafico"])
            if problema:
                malos.append(f"bloque {i}, gráfico: {problema}")
                b["grafico"] = None
        fuentes = b.get("fuentes") if isinstance(b.get("fuentes"), list) else []
        buenas = [f for f in fuentes if not _faltan(f, ("nombre", "url")) and re.match(r"https?://", f["url"])]
        if not buenas or len(buenas) != len(fuentes):
            malos.append(f"bloque {i}: necesita fuentes, cada una con nombre y url http(s)")
        b["fuentes"] = buenas
        r["bloques"].append(b)
    if not r["bloques"]:
        raise ValueError("no hay ninguna noticia utilizable: " + "; ".join(malos))

    r["datos_a_seguir"] = []
    for i, d in enumerate(lista("datos_a_seguir"), 1):
        faltan = _faltan(d, ("nombre", "valor"))
        if isinstance(d, dict) and not (_numero(d.get("variacion")) and d.get("unidad") in ("bp", "%")):
            faltan.append("variacion numérica con unidad 'bp' o '%'")
        if faltan:
            malos.append(f"datos_a_seguir {i}: falta {', '.join(faltan)}")
        elif d.get("contra") is not None and (not isinstance(d["contra"], str) or len(d["contra"]) > 20):
            malos.append(f"datos_a_seguir {i}: contra tiene que ser un texto de hasta 20 caracteres")
        else:
            r["datos_a_seguir"].append(d)
    if not 6 <= len(r["datos_a_seguir"]) <= 8:
        malos.append(f"datos_a_seguir: hay {len(r['datos_a_seguir'])}, tienen que ser de 6 a 8")

    ventana = dias_habiles(fecha)
    r["calendario"] = []
    for i, e in enumerate(lista("calendario"), 1):
        faltan = _faltan(e, ("evento",))
        dia = _dia(e.get("fecha")) if isinstance(e, dict) else None
        if dia not in ventana:
            faltan.append(f"fecha entre {ventana[0]} y {ventana[-1]}, de lunes a viernes")
        if isinstance(e, dict):
            if e.get("hora") and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(e["hora"])):
                faltan.append("hora HH:MM de Buenos Aires")
            if e.get("importancia") not in IMPORTANCIAS:
                faltan.append("importancia alta, media o baja")
        if faltan:
            malos.append(f"calendario {i}: falta {', '.join(faltan)}")
        else:
            r["calendario"].append({**e, "fecha": dia})
    r["calendario"].sort(key=lambda e: (e["fecha"], e.get("hora") or ""))

    r["tesis"] = []
    for i, t in enumerate(lista("tesis"), 1):
        faltan = _faltan(t, ("titulo", "nota"))
        if isinstance(t, dict) and t.get("estado") not in ESTADOS:
            faltan.append("estado abierta, confirmada o rota")
        if faltan:
            malos.append(f"tesis {i}: falta {', '.join(faltan)}")
        else:
            r["tesis"].append(t)
    if not 4 <= len(r["tesis"]) <= 6:
        malos.append(f"tesis: hay {len(r['tesis'])}, tienen que ser de 4 a 6")

    r["datos_faltantes"] = []
    for i, d in enumerate(lista("datos_faltantes"), 1):
        faltan = _faltan(d, ("dato", "motivo"))
        if faltan:
            malos.append(f"datos_faltantes {i}: falta {', '.join(faltan)}")
        else:
            r["datos_faltantes"].append(d)
    return r, malos


# --------------------------------------------------------------------------
# piezas de HTML, compartidas por la página y el PDF
# --------------------------------------------------------------------------
def esc(x) -> str:
    return html.escape(str(x), quote=True)


def texto(x) -> str:
    """Escapa y convierte **negrita**."""
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", esc(x))


def fecha_larga(d: date) -> str:
    return f"{DIAS[d.weekday()]}, {MESES[d.month - 1]} {d.day}, {d.year}"


def fecha_corta(d: date) -> str:
    return f"{DIAS[d.weekday()][:3]}, {MESES[d.month - 1][:3]} {d.day}"


def _variacion(v, es_tasa: bool) -> str:
    if not _numero(v):
        return "—"
    signo = "+" if v > 0 else "−" if v < 0 else ""
    if es_tasa:
        return f"{signo}{abs(v):.1f} bp"
    clase = "up" if v > 0 else "down" if v < 0 else ""
    return f'<span class="{clase}">{signo}{abs(v):.2f}%</span>'


def tabla_cierres(filas: list[dict]) -> str:
    if not filas:
        return "<p>No closing data available today.</p>"
    partes, grupo = [], None
    for f in filas:
        if f["grupo"] != grupo:
            grupo = f["grupo"]
            partes.append(f'<tr class="grupo"><th colspan="6" scope="colgroup">{esc(INGLES.get(grupo, grupo))}</th></tr>')
        nombre = esc(INGLES.get(f["nombre"], f["nombre"]))
        if f.get("error"):
            partes.append(f"<tr><td>{nombre}</td><td>—</td><td>—</td><td>—</td><td>—</td><td>no data</td></tr>")
            continue
        tasa = f.get("unidad") == "tasa"
        ultimo = f"{f['ultimo']:.3f}%" if tasa else f"{f['ultimo']:,.{4 if f['ultimo'] < 10 else 2}f}"
        cierre = _dia(f["fecha_cierre"])
        partes.append(
            f"<tr><td>{nombre}</td><td>{ultimo}</td><td>{_variacion(f.get('var_dia'), tasa)}</td>"
            f"<td>{_variacion(f.get('var_5_ruedas'), tasa)}</td><td>{_variacion(f.get('var_ytd'), tasa)}</td>"
            f"<td>{MESES[cierre.month - 1][:3]} {cierre.day}</td></tr>"
        )
    return (
        '<div class="scroll"><table><thead><tr><th scope="col">Asset</th><th scope="col">Last</th>'
        '<th scope="col">Day</th><th scope="col">5 sessions</th><th scope="col">YTD</th>'
        f'<th scope="col">Close</th></tr></thead><tbody>{"".join(partes)}</tbody></table></div>'
    )


def tablero(c: dict, datos: dict) -> str:
    """Tablero según el caso: C no muestra los datos automáticos; B y C suman los verificados."""
    partes = []
    if c["caso"] != "C":
        partes.append(tabla_cierres(datos.get("filas", [])))
    if c["cierres_verificados"]:
        filas = "".join(
            f"<tr><td>{esc(f['nombre'])}</td><td>{esc(f['ultimo'])}</td><td>{esc(f['variacion'])}</td>"
            f"<td>{esc(f['fecha'])}</td><td>{esc(f['fuente'])}</td></tr>"
            for f in c["cierres_verificados"]
        )
        partes.append(
            "<h3>Verified closes (these prevail)</h3>"
            '<div class="scroll"><table><thead><tr><th scope="col">Asset</th><th scope="col">Last</th>'
            '<th scope="col">Day</th><th scope="col">Close</th><th scope="col">Source</th></tr></thead>'
            f"<tbody>{filas}</tbody></table></div>"
        )
    if c["nota_tablero"]:
        partes.append(f'<p class="nota">{texto(c["nota_tablero"])}</p>')
    return "".join(partes) or "<p>No closing data available today.</p>"


def flecha(d: dict, bp: str = "") -> str:
    v = d["variacion"]
    signo = "▲" if v > 0 else "▼" if v < 0 else "="
    numero = f"{abs(v):g}{bp}" if d["unidad"] == "bp" else f"{abs(v):.2f}%"
    contra = f" {esc(d['contra'])}" if d.get("contra") else ""
    clase = "" if d["unidad"] == "bp" or not v else "up" if v > 0 else "down"
    return f'<small class="{clase}">{signo}{numero}{contra}</small>'


def faltantes(c: dict) -> str:
    if not c["datos_faltantes"]:
        return ""
    filas = "".join(f"<li><b>{esc(d['dato'])}:</b> {texto(d['motivo'])}</li>" for d in c["datos_faltantes"])
    return f"<p><b>Not verified today</b></p><ul>{filas}</ul>"


LEGAL = ("<p>This brief is written with Claude, an AI model made by Anthropic. "
         "It is analysis, not investment advice.</p>")
