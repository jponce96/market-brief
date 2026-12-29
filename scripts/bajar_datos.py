"""Baja cierres de mercado con yfinance y escribe data/market_data.json.

Para cada activo calcula: último cierre, variación del día, de cinco ruedas y
en lo que va del año. En los bonos del Tesoro la variación va en puntos
básicos, que es como se mira.

Solo cuenta ruedas terminadas: si un mercado está abierto al momento de la
corrida, el precio del día se descarta y queda el último cierre completo.
Un dato demasiado viejo se informa como faltante, nunca como si fuera actual.

El Merval sale de BYMA: Yahoo dejó de actualizarlo cuando MSCI reemplazó a S&P,
el 19/10/2026. Ese día el índice arrancó de nuevo en base 100.000, así que los
cierres anteriores se llevan a la escala nueva. Fuente: BYMA/BYMADATA.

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

from comun import ARCHIVO_DATOS, asegurar_carpetas, cargar_config, log, morir

URL_BYMA = (
    "https://open.bymadata.com.ar/vanoms-be-core/rest/api/bymadata/free"
    "/chart/index-historical-series/history"
)


def _inicio() -> date:
    """Alcanza para tener el cierre del año previo, también en los primeros días de enero."""
    return date((date.today() - timedelta(days=15)).year - 1, 12, 1)


def _serie_byma(codigo: str) -> pd.Series | None:
    """Cierres diarios de un índice de BYMA (M = Merval)."""
    ahora = datetime.now(timezone.utc)
    desde = datetime.combine(_inicio(), time(), timezone.utc)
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


def _solo_cerradas(cierres: pd.Series, zona: str, hora: str) -> pd.Series:
    """Saca la rueda en curso: deja solo las que ya terminaron en su propio mercado."""
    ahora = datetime.now(ZoneInfo(zona))
    ultima = ahora.date()
    if ahora.time() < time.fromisoformat(hora):
        ultima -= timedelta(days=1)
    return cierres[[f.date() <= ultima for f in cierres.index]]


def _ruedas_de_atraso(fecha: date) -> int:
    """Días de semana completos entre la fecha del dato y hoy. Lo normal es 0."""
    return max(int(np.busday_count(fecha, date.today())) - 1, 0)


def _serie_yahoo(ticker: str) -> pd.Series | None:
    inicio = _inicio()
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
    por_defecto = config["datos"]["cierre_por_defecto"]
    horarios = config["datos"].get("cierres", {})
    byma = config["datos"].get("indices_byma", {})
    empalmes = config["datos"].get("empalmes", {})
    max_atraso = config["datos"].get("max_ruedas_atraso", 5)
    filas: list[dict] = []

    for grupo, activos in grupos.items():
        log(grupo)
        for nombre, ticker in activos.items():
            cierres = _serie_byma(byma[ticker]) if ticker in byma else _serie_yahoo(ticker)
            if cierres is not None and ticker in empalmes:
                cierres = _empalmar(cierres, **empalmes[ticker])
            if cierres is not None:
                cierres = _solo_cerradas(cierres, *horarios.get(ticker, por_defecto))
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
            previo = float(cierres.iloc[-2])
            hace_cinco = float(cierres.iloc[-6]) if len(cierres) >= 6 else None

            filas.append(
                {
                    "grupo": grupo,
                    "nombre": nombre,
                    "ticker": ticker,
                    "unidad": "tasa" if es_tasa else "precio",
                    "fecha_cierre": cierres.index[-1].strftime("%Y-%m-%d"),
                    "ultimo": round(ultimo, 4 if es_tasa else 2),
                    "var_dia": _variacion(ultimo, previo, es_tasa),
                    "var_5_ruedas": _variacion(ultimo, hace_cinco, es_tasa),
                    "var_ytd": _variacion(ultimo, _cierre_ano_previo(cierres), es_tasa),
                }
            )
            log(f"  {nombre}: {round(ultimo, 2)}")

    return filas


def verificar() -> None:
    """Hace fallar la corrida si falta algún dato, para que GitHub avise por mail."""
    filas = json.loads(ARCHIVO_DATOS.read_text(encoding="utf-8"))["filas"]
    fallidos = [f"{f['nombre']} ({f['error']})" for f in filas if f.get("error")]
    if fallidos:
        morir(f"Faltan datos de {len(fallidos)} activos: {', '.join(fallidos)}")
    log(f"Los {len(filas)} activos tienen datos")


def main() -> None:
    if "--verificar" in sys.argv:
        verificar()
        return

    asegurar_carpetas()
    config = cargar_config()
    log("Bajando datos de mercado")
    filas = construir_filas(config)

    salida = {
        "generado_utc": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        "nota_unidades": "var_dia, var_5_ruedas y var_ytd van en % salvo unidad='tasa', donde van en puntos básicos",
        "nota_cierres": "todos los valores son de ruedas terminadas; fecha_cierre puede variar entre mercados",
        "filas": filas,
    }
    ARCHIVO_DATOS.write_text(json.dumps(salida, ensure_ascii=False, indent=2), encoding="utf-8")

    fallidos = [f["nombre"] for f in filas if f.get("error")]
    log(f"Guardados {len(filas) - len(fallidos)} activos en {ARCHIVO_DATOS}")
    if fallidos:
        log(f"Sin datos: {', '.join(fallidos)}")


if __name__ == "__main__":
    main()
