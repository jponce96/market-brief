"""Curvas soberanas desde fuentes oficiales, una por país.

    python scripts/bajar_curvas.py                 # agrega los últimos días
    python scripts/bajar_curvas.py --reconstruir   # baja de nuevo los 13 meses

Cada país se baja por separado: si uno falla, conserva lo que tenía y los demás siguen.
data/curvas/estado.json dice cómo quedó cada uno; lo leen el gráfico y la tarea de Claude.
Este script nunca corta la corrida: los problemas salen como aviso amarillo.
"""

from __future__ import annotations

import csv
import io
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from bisect import bisect_right
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import bonos
from bajar_datos import URL_BYMA, _hoy
from comun import DIR_CURVAS, log

MESES_GUARDADOS = 13
ATRASO_TOLERADO = 2  # días hábiles sin dato; más que eso se avisa
URL_ESPECIES = URL_BYMA.replace("index-historical-series", "historical-series")
CABECERAS = {"User-Agent": "Mozilla/5.0 (compatible; market-brief-bot/1.0)"}

# Una curva es {fecha: [(años, rendimiento), ...]}, o con el código del bono como tercer dato.


def _bajar(url: str, espera: int = 90) -> bytes:
    for intento in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=CABECERAS), timeout=espera) as r:
                return r.read()
        except Exception:
            if intento == 2:
                raise
            time.sleep(4 * (intento + 1))


def _csv(url: str, separador: str = ",") -> list[list[str]]:
    return list(csv.reader(io.StringIO(_bajar(url).decode("utf-8-sig", "replace")), delimiter=separador))


def _num(x) -> float | None:
    try:
        return round(float(str(x).strip().replace(",", ".")), 3)
    except ValueError:
        return None


def _puntos(anios, valores) -> list[tuple]:
    pares = ((a, _num(v)) for a, v in zip(anios, valores) if a is not None)
    return [(a, v) for a, v in pares if v is not None and -5 < v < 100]


# --------------------------------------------------------------------------
# países
# --------------------------------------------------------------------------
def _eeuu(tipo: str):
    def bajar(desde: date, hasta: date) -> dict:
        dias = {}
        for anio in range(desde.year, hasta.year + 1):
            filas = _csv(
                "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
                f"{anio}/all?type={tipo}&field_tdr_date_value={anio}&page&_format=csv")
            if not filas or filas[0][:1] != ["Date"]:
                continue  # en los primeros días de enero el año todavía no tiene archivo
            anios = [round(float(n) / (12 if u.lower().startswith("mo") else 1), 3)
                     for n, u in (c.split() for c in filas[0][1:])]
            for f in filas[1:]:
                dias[datetime.strptime(f[0], "%m/%d/%Y").date()] = _puntos(anios, f[1:])
        return {"Treasury par curve": dias}
    return bajar


def _japon(desde: date, hasta: date) -> dict:
    base, dias = "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/", {}
    for archivo in ("historical/jgbcme_all.csv", "jgbcme.csv"):
        anios = None
        for f in _csv(base + archivo):
            if f and f[0] == "Date":
                anios = [int(c[:-1]) for c in f[1:] if c.endswith("Y")]
            elif anios and f and re.fullmatch(r"\d{4}/\d{1,2}/\d{1,2}", f[0]):
                d = date(*map(int, f[0].split("/")))
                if d >= desde:
                    dias[d] = _puntos(anios, f[1:])
    return {"JGB curve": dias}


def _reino_unido(cual: str):
    plazos = (0.5, 1, 2, 3, 5, 7, 10, 15, 20, 25, 30, 40)

    def bajar(desde: date, hasta: date) -> dict:
        import openpyxl

        base, dias = "https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/", {}
        archivos = [("latest-yield-curve-data.zip", cual)]
        if (hasta - desde).days > 40:
            archivos.insert(0, (f"glc{cual.lower()}ddata.zip", "to present"))
        for archivo, busca in archivos:
            z = zipfile.ZipFile(io.BytesIO(_bajar(base + archivo)))
            nombre = next(n for n in z.namelist() if busca in n)
            libro = openpyxl.load_workbook(io.BytesIO(z.read(nombre)), read_only=True, data_only=True)
            columnas = None
            for f in libro["4. spot curve"].iter_rows(values_only=True):
                if f and f[0] == "years:":
                    columnas = [(i, a) for i, a in enumerate(f) if a in plazos]
                elif columnas and isinstance(f[0], datetime) and f[0].date() >= desde:
                    puntos = _puntos([a for _, a in columnas], [f[i] if i < len(f) else None for i, _ in columnas])
                    dias[f[0].date()] = puntos
        return {"Gilt spot curve": dias}
    return bajar


def _eurozona(desde: date, hasta: date) -> dict:
    plazos = {"3M": .25, "6M": .5, **{f"{n}Y": n for n in (1, 2, 3, 5, 7, 10, 15, 20, 25, 30)}}
    filas = _csv("https://data-api.ecb.europa.eu/service/data/YC/B.U2.EUR.4F.G_N_A.SV_C_YM."
                 + "+".join("SR_" + p for p in plazos) + f"?format=csvdata&detail=dataonly&startPeriod={desde}")
    i, j, k = (filas[0].index(c) for c in ("DATA_TYPE_FM", "TIME_PERIOD", "OBS_VALUE"))
    dias = defaultdict(list)
    for f in filas[1:]:
        if len(f) > k and _num(f[k]) is not None:
            dias[date.fromisoformat(f[j])].append((plazos[f[i][3:]], _num(f[k])))
    return {"AAA government spot curve": {d: sorted(p) for d, p in dias.items()}}


def _alemania(desde: date, hasta: date) -> dict:
    filas = _csv("https://api.statistiken.bundesbank.de/rest/data/BBSIS/D.I.ZST.ZI.EUR.S1311.B.A604."
                 + "+".join(f"R{n:02d}XX" for n in (1, 2, 3, 5, 7, 10, 15, 20, 25, 30))
                 + f".R.A.A._Z._Z.A?format=csv&startPeriod={desde}", ";")
    columnas = [(i, int(m[1])) for i, c in enumerate(filas[0]) if (m := re.search(r"\.R(\d\d)XX\.", c)) and "FLAGS" not in c]
    return {"Bund spot curve": {
        date.fromisoformat(f[0]): sorted(_puntos([a for _, a in columnas], [f[i] for i, _ in columnas]))
        for f in filas if f and re.fullmatch(r"\d{4}-\d\d-\d\d", f[0])}}


def _canada(desde: date, hasta: date) -> dict:
    filas = _csv(f"https://www.bankofcanada.ca/valet/observations/group/bond_yields_benchmark/csv?start_date={desde}")
    titulos = next(f for f in filas if f and f[0] == "date")
    anios = [30 if ".LONG." in c else int(m[1]) if (m := re.search(r"\.(\d+)YR\.", c)) else None for c in titulos[1:]]
    return {"Benchmark bonds": {date.fromisoformat(f[0]): _puntos(anios, f[1:])
                                for f in filas if f and re.fullmatch(r"\d{4}-\d\d-\d\d", f[0])}}


def _australia(desde: date, hasta: date) -> dict:
    dias, anios = {}, None
    for f in _csv("https://www.rba.gov.au/statistics/tables/csv/f2-data.csv"):
        if f and f[0] == "Title":
            anios = [int(m[1]) if (m := re.search(r"Government (\d+) year", c)) else None for c in f[1:]]
        elif anios and f and re.fullmatch(r"\d\d-[A-Z][a-z]{2}-\d{4}", f[0]):
            d = datetime.strptime(f[0], "%d-%b-%Y").date()
            if d >= desde:
                dias[d] = _puntos(anios, f[1:])
    return {"Government bonds": dias}


def _china(desde: date, hasta: date) -> dict:
    dias, inicio = {}, desde
    while inicio <= hasta:  # el sitio acepta hasta un año por consulta
        fin = min(inicio + timedelta(300), hasta)
        pagina = _bajar("https://yield.chinabond.com.cn/cbweb-pbc-web/pbc/historyQuery?"
                        f"startDate={inicio}&endDate={fin}&gjqx=0&qxId=ycqx&locale=en_US").decode("utf-8", "replace")
        for fila in re.findall(r"<tr.*?</tr>", pagina, re.S):
            c = [re.sub(r"<[^>]+>|\s+", " ", x).strip() for x in re.findall(r"<td.*?</td>", fila, re.S)]
            if len(c) == 10 and c[0] == "ChinaBond Government Bond Yield Curve":
                dias[date.fromisoformat(c[1])] = _puntos((.25, .5, 1, 3, 5, 7, 10, 30), c[2:])
        inicio = fin + timedelta(1)
    return {"Government bond curve": dias}


_tesouro: list[list[str]] = []


def _brasil(series: dict[str, str]):
    def bajar(desde: date, hasta: date) -> dict:
        if not _tesouro:
            _tesouro.extend(_csv(
                "https://www.tesourotransparente.gov.br/ckan/dataset/df56aa42-484a-4a59-8184-7676580c81e3/resource/"
                "796d2059-14e9-44e3-80c9-2d9e30b405c1/download/precotaxatesourodireto.csv", ";"))
        salida = {nombre: defaultdict(list) for nombre in series.values()}
        dia = lambda t: date(int(t[6:]), int(t[3:5]), int(t[:2]))
        for f in _tesouro[1:]:
            if len(f) > 3 and f[0] in series and (d := dia(f[2])) >= desde:
                anios, tasa = (dia(f[1]) - d).days / 365.25, _num(f[3])
                if tasa and anios * 365 > bonos.MIN_DIAS:
                    salida[series[f[0]]][d].append((round(anios, 2), tasa, f[1][6:]))
        return {n: {d: sorted(p) for d, p in s.items()} for n, s in salida.items()}
    return bajar


_byma: dict[str, dict[date, float]] = {}


def _precios(especie: str, desde: date) -> dict[date, float]:
    if especie not in _byma:
        ahora = int(time.time())
        consulta = urllib.parse.urlencode({"symbol": especie + " 24HS", "resolution": "D", "to": ahora,
                                           "from": ahora - 86400 * (366 + 60)})
        d = json.loads(_bajar(f"{URL_ESPECIES}?{consulta}", 60))
        _byma[especie] = {datetime.fromtimestamp(t, timezone.utc).date(): c
                          for t, c, v in zip(d["t"], d["c"], d["v"]) if c and v}
    return _byma[especie]


def _ruedas(desde: date) -> list[date]:
    return sorted({d for e in ("AL30", "GD30", "TX31") for d in _precios(e, desde)})


def _curva_bonos(titulos: dict, desde: date, hasta: date, indice=None) -> dict:
    """{fecha: [(duration, TIR, código)]}. Con `indice`, precios y pagos pasan a pesos ajustados."""
    ruedas, dias, faltan = _ruedas(desde), defaultdict(list), []
    for codigo, (flujos, factor) in titulos.items():
        try:
            crudos = {d: p for d, p in _precios(codigo if indice else codigo + "D", desde).items() if d <= hasta}
            if not crudos:
                raise ValueError("sin precios")
        except Exception as e:
            faltan.append(codigo)
            log(f"    {codigo}: {e}")
            continue
        nivel = factor or (lambda d: 1.0)
        for d, p in bonos.precios_originales(crudos, flujos, ruedas, nivel).items():
            liquida = bonos.liquidacion(d, ruedas)
            r = bonos.tir(p / nivel(d), flujos, liquida)
            if r and d >= desde:
                dias[d].append((r[1], r[0], codigo))
    if len(faltan) > len(titulos) / 2:
        raise ValueError("BYMA no devolvió precios de " + ", ".join(faltan))
    if faltan:
        _avisos.append("no prices for " + ", ".join(faltan))
    return {d: sorted(p) for d, p in dias.items()}


_avisos: list[str] = []


def _argentina_usd(desde: date, hasta: date) -> dict:
    return {nombre: _curva_bonos({c: (f, None) for c, f in titulos.items()}, desde, hasta)
            for nombre, titulos in (("Bonares (local law)", bonos.BONARES), ("Globales (New York law)", bonos.GLOBALES))}


def _argentina_cer(desde: date, hasta: date) -> dict:
    serie = {}
    for _ in range(3):  # la respuesta viene de lo más nuevo a lo más viejo, con un tope por página
        r = json.loads(_bajar("https://api.bcra.gob.ar/estadisticas/v4.0/Monetarias/30?desde=2020-08-01"
                              f"&limit=1000&offset={len(serie)}"))["results"][0]["detalle"]
        serie |= {date.fromisoformat(x["fecha"]): x["valor"] for x in r}
        if len(r) < 1000:
            break
    ruedas = _ruedas(desde)

    def cer(d: date) -> float:
        """CER de 10 días hábiles antes de liquidar, que es 9 ruedas antes de operar."""
        i = bisect_right(ruedas, d) - 1
        dia = ruedas[i - 9] if i >= 9 else ruedas[0] - timedelta(round((9 - i) * 1.45))
        return serie[dia]

    titulos = {c: (f, lambda d, b=(base if isinstance(base, float) else serie[base]): cer(d) / b)
               for c, (base, f) in bonos.CER.items()}
    return {"CER bonds": _curva_bonos(titulos, desde, hasta, indice=True)}


PLAZO, RENDIMIENTO = "Years to maturity", "Yield, %"
PAISES = {
    "us": ("United States", "US Treasury", [
        ("nominal", "Nominal", PLAZO, RENDIMIENTO, _eeuu("daily_treasury_yield_curve")),
        ("real", "Real (TIPS)", PLAZO, "Real yield, %", _eeuu("daily_treasury_real_yield_curve"))]),
    "ar": ("Argentina", "Prices from BYMA, CER from BCRA; yields calculated by Market Brief", [
        ("usd", "USD", "Modified duration, years", RENDIMIENTO, _argentina_usd),
        ("cer", "CER", "Modified duration, years", "Real yield over CER, %", _argentina_cer)]),
    "br": ("Brazil", "Tesouro Direto (retail rates)", [
        ("ipca", "IPCA+", PLAZO, "Real yield over IPCA, %", _brasil(
            {"Tesouro IPCA+": "Zero coupon", "Tesouro IPCA+ com Juros Semestrais": "With coupons"})),
        ("nominal", "Nominal", PLAZO, RENDIMIENTO, _brasil(
            {"Tesouro Prefixado": "Zero coupon", "Tesouro Prefixado com Juros Semestrais": "With coupons"}))]),
    "ea": ("Euro area (AAA)", "European Central Bank", [("nominal", "Nominal", PLAZO, RENDIMIENTO, _eurozona)]),
    "de": ("Germany", "Deutsche Bundesbank", [("nominal", "Nominal", PLAZO, RENDIMIENTO, _alemania)]),
    "uk": ("United Kingdom", "Bank of England", [
        ("nominal", "Nominal", PLAZO, RENDIMIENTO, _reino_unido("Nominal")),
        ("real", "Real (RPI)", PLAZO, "Real yield, %", _reino_unido("Real"))]),
    "jp": ("Japan", "Ministry of Finance Japan", [("nominal", "Nominal", PLAZO, RENDIMIENTO, _japon)]),
    "cn": ("China", "ChinaBond", [("nominal", "Nominal", PLAZO, RENDIMIENTO, _china)]),
    "ca": ("Canada", "Bank of Canada", [("nominal", "Nominal", PLAZO, RENDIMIENTO, _canada)]),
    "au": ("Australia", "Reserve Bank of Australia", [("nominal", "Nominal", PLAZO, RENDIMIENTO, _australia)]),
}


# --------------------------------------------------------------------------
# guardado y estado
# --------------------------------------------------------------------------
def _leer(clave: str) -> dict:
    try:
        return {t["id"]: t for t in json.loads((DIR_CURVAS / f"{clave}.json").read_text(encoding="utf-8"))["tipos"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _habiles_sin_dato(ultimo: date, hoy: date) -> int:
    return sum((ultimo + timedelta(i)).weekday() < 5 for i in range(1, (hoy - ultimo).days))


def _pais(clave: str, hoy: date, reconstruir: bool) -> dict:
    nombre, fuente, tipos = PAISES[clave]
    previos, salida, problemas = _leer(clave), [], []
    limite = hoy - timedelta(round(MESES_GUARDADOS * 30.5))
    estado, ultimos = "ok", []
    for id_, titulo, eje_x, eje_y, bajar in tipos:
        series = {s["nombre"]: s["dias"] for s in previos.get(id_, {}).get("series", [])}
        viejo = max((d for s in series.values() for d in s), default=None)
        desde = limite if reconstruir or not viejo else max(limite, date.fromisoformat(viejo) - timedelta(10))
        try:
            nuevas = {n: {d.isoformat(): p for d, p in s.items() if desde <= d < hoy and len(p) > 1}
                      for n, s in bajar(desde, hoy - timedelta(1)).items()}
            if not any(nuevas.values()):
                raise ValueError(f"la fuente respondió sin datos desde {desde}")
            series = {n: {**({} if reconstruir else series.get(n, {})), **s} for n, s in nuevas.items()}
        except Exception as e:
            estado = "fallo"
            problemas.append(f"{titulo}: {type(e).__name__}: {str(e)[:160]}")
        series = {n: {d: s[d] for d in sorted(s) if d >= limite.isoformat()} for n, s in series.items()}
        ultimo = max((d for s in series.values() for d in s), default=None)
        if not ultimo:
            continue
        ultimos.append(ultimo)
        if (n := _habiles_sin_dato(date.fromisoformat(ultimo), hoy)) > ATRASO_TOLERADO:
            estado = "atrasado" if estado == "ok" else estado
            problemas.append(f"{titulo}: último dato {ultimo}, {n} días hábiles de atraso")
        salida.append({"id": id_, "nombre": titulo, "x": eje_x, "y": eje_y,
                       "series": [{"nombre": n, "dias": s} for n, s in series.items()]})
    if clave == "ar" and _avisos:
        problemas += sorted(set(_avisos))
        estado = "incompleto" if estado == "ok" else estado
    if salida:
        (DIR_CURVAS / f"{clave}.json").write_text(json.dumps(
            {"pais": nombre, "fuente": fuente, "tipos": salida}, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8")
    return {"nombre": nombre, "estado": estado, "ultimo": max(ultimos, default=None),
            "problemas": problemas}


def main() -> None:
    reconstruir = "--reconstruir" in sys.argv
    DIR_CURVAS.mkdir(parents=True, exist_ok=True)
    hoy = _hoy()
    log("Bajando curvas soberanas" + (" (historia completa)" if reconstruir else ""))
    with ThreadPoolExecutor(5) as grupo:
        estados = dict(zip(PAISES, grupo.map(lambda p: _pais(p, hoy, reconstruir), PAISES)))
    for clave, e in estados.items():
        log(f"  {e['nombre']}: {e['estado']}, último dato {e['ultimo']}")
        for p in e["problemas"]:
            print(f"::warning title=Curva {e['nombre']}::{p}", flush=True)
    (DIR_CURVAS / "estado.json").write_text(json.dumps(
        {"generado_utc": f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}", "paises": estados},
        ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
