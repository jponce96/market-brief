"""Junta plantilla, cierres y contenido del día en un único HTML autocontenido.

Lo usan Claude, para publicar la página, y GitHub, para el adjunto del mail.
No necesita instalar nada.

    python scripts/armar_informe.py                              # data/contenido.json -> data/informe.html
    python scripts/armar_informe.py contenido.json salida.html
    python scripts/armar_informe.py --estricto contenido.json salida.html
                                        # no arma nada si encuentra algún problema
"""

from __future__ import annotations

import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import contenido as con
from comun import DIR_DATOS, RAIZ, log, morir

PLANTILLA = RAIZ / "plantilla" / "informe.html"
ARCHIVO_HTML = DIR_DATOS / "informe.html"


def _valor(v: float, unidad: str) -> str:
    return f"{'−' if v < 0 else ''}{abs(v):,.10g}{con.esc(unidad)}"


def grafico(g: dict) -> str:
    unidad = str(g.get("unidad") or "")
    puntos = g["datos"]
    valores = [p["valor"] for p in puntos]
    if g["tipo"] == "barras":
        piso, techo = min(0, *valores), max(0, *valores)
        ancho = (techo - piso) or 1
        cuerpo = "".join(
            f"<div>{con.esc(p['etiqueta'])}<i><u class=\"{'neg' if p['valor'] < 0 else ''}\" "
            f"style=\"left:{(min(0, p['valor']) - piso) / ancho * 100:.2f}%;"
            f"width:{max(abs(p['valor']) / ancho * 100, 0.4):.2f}%\"></u></i>"
            f"<span>{_valor(p['valor'], unidad)}</span></div>"
            for p in puntos
        )
        dibujo = f'<div class="barras">{cuerpo}</div>'
    else:
        piso, techo = min(valores), max(valores)
        alto = (techo - piso) or 1
        paso = 600 / (len(puntos) - 1)
        trazo = " ".join(f"{i * paso:.1f},{190 - (v - piso) / alto * 180:.1f}" for i, v in enumerate(valores))
        dibujo = (
            f'<div class="linea"><p class="ejes"><span>High {_valor(techo, unidad)}</span>'
            f"<span>Low {_valor(piso, unidad)}</span></p>"
            f'<svg viewBox="0 0 600 200" preserveAspectRatio="none" role="img" aria-label="{con.esc(g["titulo"])}">'
            f'<polyline points="{trazo}"/></svg>'
            f"<p class=\"ejes\"><span>{con.esc(puntos[0]['etiqueta'])}: {_valor(valores[0], unidad)}</span>"
            f"<span>{con.esc(puntos[-1]['etiqueta'])}: {_valor(valores[-1], unidad)}</span></p></div>"
        )
    return (
        f"<figure><h3>{con.esc(g['titulo'])}</h3>{dibujo}"
        f"<figcaption>{con.texto(g.get('nota') or '')} Source: {con.esc(g['fuente'])}.</figcaption></figure>"
    )


def tarjeta(b: dict, abierta: bool) -> str:
    cuerpo = "".join(f"<p>{con.texto(p)}</p>" for p in b["cuerpo"])
    if b.get("grafico"):
        cuerpo += grafico(b["grafico"])
    if b["fuentes"]:
        links = "; ".join(f'<a href="{con.esc(f["url"])}">{con.esc(f["nombre"])}</a>' for f in b["fuentes"])
        cuerpo += f'<p class="fuentes">Sources: {links}</p>'
    return (
        f'<details class="card"{" open" if abierta else ""}><summary><span class="tema">{con.esc(b["tema"])}</span>'
        f'<h2>{con.esc(b["titulo"])}</h2><p>{con.texto(b["resumen"])}</p></summary>'
        f'<div class="texto">{cuerpo}</div></details>'
    )


def lateral(c: dict) -> str:
    partes = []
    if c["datos_a_seguir"]:
        filas = "".join(
            f"<li><span>{con.esc(d['nombre'])}</span><b>{con.esc(d['valor'])}{con.flecha(d)}</b></li>"
            for d in c["datos_a_seguir"]
        )
        partes.append(f'<section class="seguir"><h3>Data to watch</h3><ul>{filas}</ul></section>')
    if c["calendario"]:
        dias = ""
        for dia in con.dias_habiles(c["fecha"]):
            eventos = "".join(
                f"<li><time>{con.esc(e.get('hora') or '—')}</time><span class=\"{e['importancia']}\">"
                f"{con.esc(e['evento'])}{' <b>●</b>' if e['importancia'] == 'alta' else ''}</span></li>"
                for e in c["calendario"] if e["fecha"] == dia
            )
            if eventos:
                dias += f'<p class="dia">{con.fecha_corta(dia)}</p><ul>{eventos}</ul>'
        partes.append(
            f'<section class="cal"><h3>Calendar, next five weekdays</h3>{dias}'
            '<p class="nota">Buenos Aires time. ● high importance.</p></section>'
        )
    if c["tesis"]:
        filas = "".join(
            f'<li><span class="marca {t["estado"]}">{con.ESTADOS[t["estado"]]}</span>{con.esc(t["titulo"])}'
            f'<small>{con.texto(t["nota"])}</small></li>'
            for t in c["tesis"]
        )
        partes.append(f'<section class="tesis"><h3>Theses under watch</h3><ul>{filas}</ul></section>')
    return "".join(partes)


def indices(historico: dict) -> str:
    """El histórico en JSON compacto: primera fecha y, después, cuántos días pasan entre cierres."""
    series = []
    for i in historico.values():
        dias = [date.fromisoformat(f).toordinal() for f in i["fechas"]]
        series.append({"n": i["nombre"], "t": i["descripcion"], "d": i["fechas"][0],
                       "p": [b - a for a, b in zip(dias, dias[1:])], "v": i["cierres"]})
    return _json(series)


def _json(x) -> str:
    # Dentro de <script> no se escapan entidades: alcanza con que no aparezca "<".
    return json.dumps(x, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def _fechas(series: list[dict], hoy: date) -> list[str]:
    """La última curva y la del primer día con datos de cada uno de los 12 meses anteriores."""
    con_datos = [set(s["dias"]) for s in series if s["dias"]]
    if not con_datos:
        return []
    # Se prefieren los días en que están todas las series; si no hay ninguno, los que haya.
    dias = sorted(d for d in (set.intersection(*con_datos) or set.union(*con_datos)) if d < hoy.isoformat())
    if not dias:
        return []
    meses = {}
    for d in dias:
        meses.setdefault(d[:7], d)
    n = hoy.year * 12 + hoy.month - 1
    anteriores = (f"{m // 12}-{m % 12 + 1:02d}" for m in range(n - 1, n - 13, -1))
    return [dias[-1]] + [meses[m] for m in anteriores if m in meses and meses[m] != dias[-1]]


def curvas(paises: list[dict], hoy: date) -> str:
    """Solo las fechas que se pueden mostrar, y un aviso por cada país atrasado o caído."""
    salida = []
    for p in paises:
        tipos, ultimos = [], []
        for t in p["tipos"]:
            if fechas := _fechas(t["series"], hoy):
                ultimos.append(date.fromisoformat(fechas[0]))
                tipos.append({"n": t["nombre"], "x": t["x"], "y": t["y"], "s": [s["nombre"] for s in t["series"]],
                              "c": [{"d": f, "p": [s["dias"].get(f, []) for s in t["series"]]} for f in fechas]})
        if not tipos:
            continue
        ultimo = min(ultimos)
        atraso = sum((ultimo + timedelta(i)).weekday() < 5 for i in range(1, (hoy - ultimo).days))
        aviso = ""
        if p["estado"] == "fallo":
            aviso = f"The source could not be read today. Latest curve available: {con.fecha_corta(ultimo)}."
        elif atraso > 2:
            aviso = f"The source is publishing late. Latest curve available: {con.fecha_corta(ultimo)}."
        elif p["estado"] == "incompleto":
            aviso = "Some bonds have no price today and are missing from the curve."
        salida.append({"n": p["pais"], "f": p["fuente"], "a": aviso, "t": tipos})
    return _json(salida)


def armar(c: dict, datos: dict, historico: dict, paises: list[dict]) -> str:
    generado = str(datos.get("generado_utc", ""))
    piezas = {
        "FECHA": con.fecha_larga(c["fecha"]),
        "TITULAR": con.esc(c["titular"]),
        "BAJADA": f'<p class="bajada">{con.texto(c["bajada"])}</p>' if c["bajada"] else "",
        "AVISO": f'<p class="aviso" role="note">{con.texto(c["aviso_datos"])}</p>' if c["aviso_datos"] else "",
        "PANEL_NOTA": "Last completed closes",
        "TABLERO": con.tablero(c, datos),
        "INDICES": indices(historico),
        "CURVAS": curvas(paises, c["fecha"]),
        "LATERAL": lateral(c),
        "TARJETAS": "".join(tarjeta(b, i == 0) for i, b in enumerate(c["bloques"])),
        "PIE": con.faltantes(c)
        + (f"<p>Closing data generated {con.esc(generado)}.</p>" if generado and c["caso"] != "C" else "")
        + con.LEGAL,
    }
    # Una sola pasada: un texto que contenga {{ALGO}} no se vuelve a reemplazar.
    return re.sub(r"\{\{(\w+)\}\}", lambda m: piezas[m[1]], PLANTILLA.read_text(encoding="utf-8"))


def main() -> None:
    rutas = [a for a in sys.argv[1:] if not a.startswith("--")]
    estricto = "--estricto" in sys.argv
    origen = Path(rutas[0]) if rutas else con.ARCHIVO_CONTENIDO
    destino = Path(rutas[1]) if len(rutas) > 1 else ARCHIVO_HTML

    if not origen.exists():
        # Mientras convive con el formato viejo, el informe ya viene armado.
        log(f"No hay {origen.name}. No armo el informe.")
        return
    try:
        c, problemas = con.revisar(con.leer_json(origen), hoy=date.today() if not rutas else None)
    except ValueError as e:
        morir(f"El contenido no sirve: {e}")
    if origen.stat().st_size > con.MAX_BYTES:
        problemas.append(f"pesa {origen.stat().st_size / 1000:.0f} KB; el máximo es {con.MAX_BYTES / 1000:.0f} KB")
    for p in problemas:
        log(f"  problema: {p}")
    if problemas and estricto:
        morir(f"{len(problemas)} problemas en el contenido. Corregilos y volvé a correr.")

    destino.write_text(armar(c, con.leer_datos(), con.leer_historico(), con.leer_curvas()), encoding="utf-8")
    log(f"Informe armado: {destino} ({destino.stat().st_size / 1024:.0f} KB, {len(c['bloques'])} noticias)")


if __name__ == "__main__":
    main()
