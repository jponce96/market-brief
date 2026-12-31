"""Baja cierres de mercado y escribe data/market_data.json y data/historico_indices.json.

Para cada activo calcula: último cierre, variación del día, de cinco ruedas y
en lo que va del año. En los bonos del Tesoro la variación va en puntos
básicos, que es como se mira.

El Treasury a 13 semanas llega de Yahoo como tasa de descuento y se publica como
rendimiento, igual que los demás plazos. En los futuros, la variación del día y
la de cinco ruedas comparan siempre el mismo contrato: la serie continua de
Yahoo salta de un vencimiento a otro y ese salto no es una suba ni una baja.

Regla de cierres, para todo: vale el último cierre con fecha anterior a hoy en
Buenos Aires. Así Europa nunca sale con precios en vivo ni Asia con la rueda
de hoy. Un dato demasiado viejo se informa como faltante, nunca como actual.

El Merval cambió el 19/10/2026: MSCI reemplazó a S&P y arrancó en base 100.000.
Yahoo tiene la serie de MSCI hacia atrás, pero sin los feriados de EE.UU.;
esos días se completan con BYMA. Si Yahoo falla, queda BYMA sola, con los
cierres viejos llevados a la escala nueva. Fuente: MSCI y BYMA/BYMADATA.

El histórico son cinco años de cierres diarios de los índices, para el gráfico.

Corre igual en GitHub Actions que en tu PC:
    python scripts/bajar_datos.py
    python scripts/bajar_datos.py --verificar   # no baja nada: falla si el último
                                                # archivo tiene datos faltantes
"""

from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import yfinance as yf

from comun import ARCHIVO_DATOS, ARCHIVO_HISTORICO, asegurar_carpetas, cargar_config, log, morir

URL_BYMA = (
    "https://open.bymadata.com.ar/vanoms-be-core/rest/api/bymadata/free"
    "/chart/index-historical-series/history"
)


def _hoy() -> date:
    return datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date()


def _inicio() -> date:
    """Alcanza para tener el cierre del año previo, también en los primeros días de enero."""
    return date((_hoy() - timedelta(days=15)).year - 1, 12, 1)


def _serie_byma(codigo: str, inicio: date) -> pd.Series | None:
    """Cierres diarios de un índice de BYMA (M = Merval)."""
    ahora = datetime.now(timezone.utc)
    desde = datetime.combine(inicio, time(), timezone.utc)
    consulta = urllib.parse.urlencode(
        {"symbol": codigo, "resolution": "D", "from": int(desde.timestamp()), "to": int(ahora.timestamp())}
    )
    pedido = urllib.request.Request(
        f"{URL_BYMA}?{consulta}",
        headers={"User-Agent": "Mozilla/5.0 (compatible; market-brief-bot/1.0)", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(pedido, timeout=60) as respuesta:
            datos = json.load(respuesta)
        fechas = pd.to_datetime(datos["t"], unit="s").normalize()
        cierres = pd.Series(datos["c"], index=fechas, dtype=float)
    except Exception as e:
        log(f"  BYMA {codigo}: error al descargar ({e})")
        return None
    cierres = cierres[cierres > 0].sort_index()  # BYMA rellena con ceros lo que no publica
    return cierres[~cierres.index.duplicated(keep="last")]


def _empalmar(cierres: pd.Series, ultimo_dia_escala_vieja: str, nivel_nuevo: float) -> pd.Series:
    """Lleva los cierres previos a un cambio de base a la escala nueva."""
    corte = pd.Timestamp(ultimo_dia_escala_vieja)
    viejos = cierres.index <= corte
    if not viejos.any():
        return cierres
    if cierres.index[viejos][-1] != corte:
        # Sin el cierre de ese día no hay factor confiable: mejor perder la
        # variación anual que mostrar una inventada.
        return cierres[~viejos]
    factor = nivel_nuevo / cierres[corte]
    return cierres.where(~viejos, cierres * factor)


def _solo_cerradas(cierres: pd.Series) -> pd.Series:
    """Aplica la regla: último cierre con fecha anterior a hoy en Buenos Aires."""
    return cierres[cierres.index < pd.Timestamp(_hoy())]


def _ruedas_de_atraso(fecha: date) -> int:
    """Días de semana completos entre la fecha del dato y hoy. Lo normal es 0."""
    return max(int(np.busday_count(fecha, _hoy())) - 1, 0)


def _serie_yahoo(ticker: str, inicio: date) -> pd.Series | None:
    try:
        df = yf.download(
            ticker,
            start=inicio.isoformat(),
            progress=False,
            auto_adjust=False,
            threads=False,
        )
    except Exception as e:
        log(f"  {ticker}: error al descargar ({e})")
        return None

    if df is None or df.empty:
        log(f"  {ticker}: sin datos")
        return None

    cierres = df["Close"]
    if isinstance(cierres, pd.DataFrame):  # yfinance a veces devuelve columnas multinivel
        cierres = cierres.iloc[:, 0]
    return cierres.dropna()


def _descongelar(ticker: str, cierres: pd.Series, max_iguales: int) -> pd.Series | None:
    """Si Yahoo repite el mismo cierre varias ruedas, usa el último precio de cada día de la serie horaria.

    Mira las últimas semanas y no solo el final: el día que el dato se destraba, la
    variación se mediría contra el precio congelado.
    """
    ultimos = cierres.iloc[-15:]
    tramo = (ultimos != ultimos.shift()).cumsum()
    largo = tramo.map(tramo.value_counts())
    iguales = ultimos.index[largo >= 3]
    if not len(iguales):
        return cierres
    try:
        horas = yf.Ticker(ticker).history(start=iguales[0].date().isoformat(), interval="1h")["Close"].dropna()
        por_dia = horas.groupby(horas.index.tz_localize(None).normalize()).last().reindex(iguales).dropna()
    except Exception as e:
        log(f"  {ticker}: sin datos por hora ({e})")
        por_dia = pd.Series(dtype=float)
    if por_dia.empty:
        # Pocas ruedas iguales pueden ser reales; muchas, sin otra fuente que lo confirme, no se publican.
        return cierres if largo.iloc[-1] <= max_iguales else None
    log(f"  {ticker}: cierre diario repetido desde {iguales[0]:%Y-%m-%d}; se usa la serie por hora")
    return pd.concat([cierres.drop(iguales), por_dia]).sort_index()


def _rendimiento_letra(descuento: pd.Series, dias: int = 91) -> pd.Series:
    """De tasa de descuento (base 360) a rendimiento equivalente de bono (base 365), en %."""
    d = descuento / 100
    return 365 * d / (360 - dias * d) * 100


def _mismo_contrato(cierres: pd.Series, raiz: str, bolsa: str) -> tuple[str, pd.Series] | None:
    """El contrato que hoy sigue la serie continua: el que tiene su mismo último cierre."""
    dia, ultimo = cierres.index[-1], float(cierres.iloc[-1])
    for i in range(6):
        anio, mes = divmod(dia.year * 12 + dia.month - 1 + i, 12)
        contrato = f"{raiz}{'FGHJKMNQUVXZ'[mes]}{anio % 100:02d}"
        serie = _serie_yahoo(f"{contrato}.{bolsa}", (dia - timedelta(days=30)).date())
        if serie is None:
            continue
        serie = serie[serie.index <= dia]
        if len(serie) >= 6 and serie.index[-1] == dia and abs(float(serie.iloc[-1]) / ultimo - 1) < 1e-5:
            return contrato, serie
    return None


def bajar_serie(ticker: str, datos: dict, inicio: date) -> pd.Series | None:
    """Cierres diarios de un activo, sin la rueda de hoy. La usan el tablero y el histórico."""
    if ticker in datos.get("indices_byma", {}):
        cambio = datos["empalmes"][ticker]
        cierres = _serie_byma(datos["indices_byma"][ticker], inicio)
        if cierres is not None:
            cierres = _empalmar(cierres, **cambio)
        larga = _serie_yahoo(datos["serie_larga"][ticker], inicio)
        if larga is not None:
            if cierres is None:
                cierres = larga
            else:
                # Antes del cambio manda MSCI entera: mezclar dos metodologías
                # distintas día por día metería saltos falsos.
                nuevos = cierres[cierres.index > pd.Timestamp(cambio["ultimo_dia_escala_vieja"])]
                cierres = larga.combine_first(nuevos)
    else:
        cierres = _serie_yahoo(ticker, inicio)
    if cierres is None:
        return None
    cierres = _solo_cerradas(cierres)
    if ticker not in datos.get("indices_byma", {}) and len(cierres):
        cierres = _descongelar(ticker, cierres, datos.get("max_ruedas_atraso", 5))
    if cierres is not None and ticker in datos.get("tasas_de_descuento", []):
        cierres = _rendimiento_letra(cierres)
    return cierres


def _cierre_ano_previo(cierres: pd.Series) -> float | None:
    # El año es el del último cierre, no el de hoy: el 1 de enero el último
    # cierre todavía es del año anterior.
    previos = cierres[cierres.index.year < cierres.index[-1].year]
    return float(previos.iloc[-1]) if len(previos) else None


def _variacion(actual: float, anterior: float | None, como_tasa: bool) -> float | None:
    if anterior is None or anterior == 0:
        return None
    if como_tasa:
        return round((actual - anterior) * 100, 1)  # puntos básicos
    return round((actual / anterior - 1) * 100, 2)  # porcentaje


def construir_filas(config: dict) -> list[dict]:
    grupos = config["datos"]["grupos"]
    como_tasa = set(config["datos"].get("tickers_como_tasa", []))
    futuros = config["datos"].get("futuros", {})
    max_atraso = config["datos"].get("max_ruedas_atraso", 5)
    filas: list[dict] = []

    for grupo, activos in grupos.items():
        log(grupo)
        for nombre, ticker in activos.items():
            cierres = bajar_serie(ticker, config["datos"], _inicio())
            if cierres is None or len(cierres) < 2:
                filas.append({"grupo": grupo, "nombre": nombre, "ticker": ticker, "error": "sin datos"})
                continue

            fecha_ultimo = cierres.index[-1].date()
            if _ruedas_de_atraso(fecha_ultimo) > max_atraso:
                log(f"  {nombre}: el último dato es del {fecha_ultimo}, demasiado viejo")
                filas.append(
                    {"grupo": grupo, "nombre": nombre, "ticker": ticker,
                     "error": f"dato viejo: la fuente no actualiza desde {fecha_ultimo}"}
                )
                continue

            es_tasa = ticker in como_tasa
            ultimo = float(cierres.iloc[-1])
            recientes, extra = cierres, {}
            if ticker in futuros:
                if hallado := _mismo_contrato(cierres, *futuros[ticker]):
                    extra["contrato"], recientes = hallado
                else:
                    log(f"  {nombre}: no se identificó el contrato, la variación puede incluir un cambio de vencimiento")
                    extra["nota"] = "contrato no identificado: var_dia y var_5_ruedas pueden incluir un cambio de vencimiento"
            previo = float(recientes.iloc[-2])
            hace_cinco = float(recientes.iloc[-6]) if len(recientes) >= 6 else None

            filas.append(
                {
                    "grupo": grupo,
                    "nombre": nombre,
                    "ticker": ticker,
                    "unidad": "tasa" if es_tasa else "precio",
                    "fecha_cierre": cierres.index[-1].strftime("%Y-%m-%d"),
                    "ultimo": round(ultimo, 4 if es_tasa or ultimo < 10 else 2),
                    "var_dia": _variacion(ultimo, previo, es_tasa),
                    "var_5_ruedas": _variacion(ultimo, hace_cinco, es_tasa),
                    "var_ytd": _variacion(ultimo, _cierre_ano_previo(cierres), es_tasa),
                    **extra,
                }
            )
            log(f"  {nombre}: {round(ultimo, 2)}")

    return filas


def _hace_cinco_anios() -> date:
    hoy = _hoy()
    # Quince días de más: el rango de 5 años parte del último cierre anterior.
    return date(hoy.year - 5, hoy.month, min(hoy.day, 28)) - timedelta(days=15)


def _merval_en_dolares(merval: pd.Series, datos: dict, inicio: date) -> pd.Series | None:
    """Merval / CCL, con CCL = GGAL en pesos x 10 / GGAL en dólares."""
    local, adr = (bajar_serie(t, datos, inicio) for t in ("GGAL.BA", "GGAL"))
    if local is None or adr is None:
        return None
    # Si un día opera un solo mercado, del otro vale el último dato disponible.
    t = pd.concat({"m": merval, "local": local, "adr": adr}, axis=1).sort_index().ffill()
    # Solo los días que tiene el Merval: en el resto se movería nada más que el CCL.
    t = t.loc[merval.index].dropna()
    return t["m"] / (t["local"] * 10 / t["adr"])


def construir_historico(config: dict) -> dict:
    """Cinco años de cierres por índice. Si uno falla, queda el histórico anterior, con su fecha."""
    datos = config["datos"]
    inicio = _hace_cinco_anios()
    try:
        anterior = json.loads(ARCHIVO_HISTORICO.read_text(encoding="utf-8"))["indices"]
    except (OSError, ValueError, KeyError):
        anterior = {}
    salida: dict[str, dict] = {}
    merval = None
    for ticker, ficha in datos["historico"].items():
        if ticker == "MERVAL_USD":
            cierres = None if merval is None else _merval_en_dolares(merval, datos, inicio)
        else:
            cierres = bajar_serie(ticker, datos, inicio)
        if ticker == "^MERV":
            merval = cierres
        problema = None
        if cierres is None or len(cierres) < 2:
            problema = "sin datos"
        elif _ruedas_de_atraso(cierres.index[-1].date()) > datos.get("max_ruedas_atraso", 5):
            problema = f"dato viejo: la fuente no actualiza desde {cierres.index[-1].date()}"
        elif (cierres.index[0].date() - inicio).days > 30:
            problema = f"historia incompleta: arranca el {cierres.index[0].date()}"
        if problema:
            log(f"  histórico {ficha['nombre']}: {problema}")
            viejo = anterior.get(ticker, {})
            salida[ticker] = {**ficha, "error": problema,
                              "fechas": viejo.get("fechas", []), "cierres": viejo.get("cierres", [])}
            continue
        salida[ticker] = {
            **ficha,
            "fechas": [f"{f:%Y-%m-%d}" for f in cierres.index],
            "cierres": [round(float(v), 2) for v in cierres],
        }
    return salida


def verificar() -> None:
    """Hace fallar la corrida si falta algún dato, para que GitHub avise por mail."""
    filas = json.loads(ARCHIVO_DATOS.read_text(encoding="utf-8"))["filas"]
    fallidos = [f"{f['nombre']} ({f['error']})" for f in filas if f.get("error")]
    indices = json.loads(ARCHIVO_HISTORICO.read_text(encoding="utf-8"))["indices"].values()
    fallidos += [f"histórico {i['nombre']} ({i['error']})" for i in indices if i.get("error")]
    if fallidos:
        morir(f"Faltan datos de {len(fallidos)} activos: {', '.join(fallidos)}")
    log(f"Los {len(filas)} activos y los {len(indices)} índices del histórico tienen datos")


def main() -> None:
    if "--verificar" in sys.argv:
        verificar()
        return

    asegurar_carpetas()
    config = cargar_config()
    log("Bajando datos de mercado")
    filas = construir_filas(config)

    generado = f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}"
    salida = {
        "generado_utc": generado,
        "nota_unidades": "var_dia, var_5_ruedas y var_ytd van en % salvo unidad='tasa', donde van en puntos básicos",
        "nota_cierres": "último cierre con fecha anterior a hoy en Buenos Aires; fecha_cierre puede variar entre mercados",
        "filas": filas,
    }
    ARCHIVO_DATOS.write_text(json.dumps(salida, ensure_ascii=False, indent=2), encoding="utf-8")

    fallidos = [f["nombre"] for f in filas if f.get("error")]
    log(f"Guardados {len(filas) - len(fallidos)} activos en {ARCHIVO_DATOS}")
    if fallidos:
        log(f"Sin datos: {', '.join(fallidos)}")

    # Después del tablero, que es lo importante: si esto falla, aquello ya está guardado.
    log("Bajando el histórico de índices")
    indices = construir_historico(config)
    ARCHIVO_HISTORICO.write_text(
        json.dumps({"generado_utc": generado, "indices": indices}, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    log(f"Histórico: {len(indices)} series, {sum(len(i['cierres']) for i in indices.values())} cierres, "
        f"{ARCHIVO_HISTORICO.stat().st_size / 1000:.0f} KB")


if __name__ == "__main__":
    main()
