"""TIR y duration modificada de los bonos argentinos, a partir de los precios de BYMA.

BYMA publica precios, no rendimientos. Además corrige hacia atrás su historia cada
vez que un bono paga: antes de calcular hay que recuperar el precio original.

Condiciones de emisión: canje de 2020 (Bonares y Globales) y llamados a licitación
del Tesoro (el resto). Todo es por 100 de valor nominal original.
"""

from __future__ import annotations

import calendar
from bisect import bisect_left
from datetime import date, timedelta

MIN_DIAS = 45  # más cerca del vencimiento, la TIR se mueve por centavos y ensucia la curva


def _semestral(primera: date, ultima: date) -> list[date]:
    fechas, a, m = [], primera.year, primera.month
    while date(a, m, 1) <= ultima:
        fechas.append(date(a, m, min(primera.day, calendar.monthrange(a, m)[1])))
        a, m = (a + 1, m - 6) if m > 6 else (a, m + 6)
    return fechas


def _flujos(fechas: list[date], tasa, amortiza_desde: date, cuotas: int, por_anio: int = 2, capital: float = 100.0):
    """[(fecha, amortización, interés)]. `tasa` da la tasa anual del período que termina en esa fecha."""
    residual, salida = capital, []
    for f in fechas:
        interes = residual * tasa(f) / por_anio / 100
        amort = capital / cuotas if f >= amortiza_desde else 0.0
        salida.append((f, amort, interes))
        residual -= amort
    return salida


def _escalera(*tramos: tuple[int, float]):
    """Tasas que suben: cada tramo vale hasta el 9 de julio de ese año inclusive."""
    def tasa(f: date) -> float:
        return next(t for anio, t in tramos if f <= date(anio, 7, 9))
    return tasa


def _con_residual(flujos, residual_inicial):
    """Para bonos que ya habían amortizado antes de la primera fecha de la lista."""
    salida, residual, total = [], residual_inicial, 100.0
    for f, a, i in flujos:
        salida.append((f, min(a, residual), i * residual / total))
        total -= a
        residual -= min(a, residual)
    return salida


def _2030():
    # 13 cuotas: 4% en julio de 2024 y doce de 8%. En enero de 2025 quedaba 96.
    tasa, residual, salida = _escalera((2027, 0.75), (2030, 1.75)), 96.0, []
    for f in _semestral(date(2025, 1, 9), date(2030, 7, 9)):
        salida.append((f, 8.0, residual * tasa(f) / 200))
        residual -= 8
    return salida


_T35 = _escalera((2027, 4.125), (2028, 4.75), (2035, 5.0))
_T41 = _escalera((2029, 3.5), (2041, 4.875))
_T46 = _escalera((2027, 4.125), (2028, 4.375), (2046, 5.0))
_ENE25 = date(2025, 1, 9)

CANJE = {
    "29": _flujos(_semestral(_ENE25, date(2029, 7, 9)), lambda f: 1.0, _ENE25, 10),
    "30": _2030(),
    "35": _flujos(_semestral(_ENE25, date(2035, 7, 9)), _T35, date(2031, 1, 9), 10),
    "38": _flujos(_semestral(_ENE25, date(2038, 1, 9)), lambda f: 5.0, date(2027, 7, 9), 22),
    "41": _flujos(_semestral(_ENE25, date(2041, 7, 9)), _T41, date(2028, 1, 9), 28),
    "46": _flujos(_semestral(_ENE25, date(2046, 7, 9)), _T46, _ENE25, 44),
}


def _fin_de_mes(desde: date, hasta: date) -> list[date]:
    """Último día hábil de cada mes: así pagan AO27 y AO28. El 31/12 no hay liquidación."""
    fechas, a, m = [], desde.year, desde.month
    while (a, m) <= (hasta.year, hasta.month):
        d = date(a, m, calendar.monthrange(a, m)[1])
        while not _liquida(d):
            d -= timedelta(1)
        fechas.append(min(d, hasta))
        a, m = (a + 1, 1) if m == 12 else (a, m + 1)
    return fechas


def _liquida(d: date) -> bool:
    return d.weekday() < 5 and (d.month, d.day) not in {(1, 1), (5, 1), (11, 6), (12, 8), (12, 25), (12, 31)}


def _cero(vencimiento: date):
    return [(vencimiento, 100.0, 0.0)]


BONARES = {
    "AL29": CANJE["29"], "AL30": CANJE["30"], "AL35": CANJE["35"], "AE38": CANJE["38"], "AL41": CANJE["41"],
    "AN29": _flujos(_semestral(date(2026, 5, 30), date(2029, 11, 30)), lambda f: 6.5, date(2029, 11, 30), 1),
    "AO27": _flujos(_fin_de_mes(date(2026, 3, 1), date(2027, 10, 29)), lambda f: 6.0, date(2027, 10, 29), 1, 12),
    "AO28": _flujos(_fin_de_mes(date(2026, 4, 1), date(2028, 10, 31)), lambda f: 6.0, date(2028, 10, 31), 1, 12),
}
GLOBALES = {"GD" + k: v for k, v in CANJE.items()}

# código -> (fecha del CER inicial, o su valor si es anterior a la serie; flujos sin ajustar)
CER = {
    "TZXM7": (date(2024, 5, 6), _cero(date(2027, 3, 31))),
    "TZXY7": (date(2025, 11, 28), _cero(date(2027, 5, 31))),
    "TZX27": (date(2024, 1, 18), _cero(date(2027, 6, 30))),
    "TZXO7": (date(2026, 6, 16), _cero(date(2027, 10, 29))),
    "TZXD7": (date(2024, 3, 1), _cero(date(2027, 12, 15))),
    "TZXM8": (date(2026, 3, 16), _cero(date(2028, 3, 31))),
    "TZX28": (date(2024, 1, 18), _cero(date(2028, 6, 30))),
    "TZXD8": (date(2026, 6, 16), _cero(date(2028, 12, 15))),
    # TX28 amortiza en 10 cuotas desde mayo de 2024; en noviembre de 2025 quedaba 70.
    "TX28": (date(2020, 8, 21), _con_residual(
        _flujos(_semestral(date(2025, 11, 9), date(2028, 11, 9)), lambda f: 2.25, date(2025, 11, 9), 7), 70.0)),
    "TX31": (date(2022, 5, 16), _flujos(_semestral(date(2025, 11, 30), date(2031, 11, 30)), lambda f: 2.5,
                                        date(2027, 5, 30), 10)),
    # Discount: 127,09 por capitalización; 20 cuotas desde junio de 2024. En diciembre de 2025 quedaban 17.
    "DICP": (1.4563, _flujos(_semestral(date(2025, 12, 31), date(2033, 12, 31)), lambda f: 5.83,
                             date(2025, 12, 31), 17, capital=127.09 * 17 / 20)),
}


def liquidacion(dia: date, ruedas: list[date]) -> date:
    """24 horas: el próximo día de rueda en el que además haya liquidación."""
    for d in ruedas[bisect_left(ruedas, dia) + 1:]:
        if _liquida(d):
            return d
    d = dia + timedelta(1)
    while not _liquida(d):
        d += timedelta(1)
    return d


def precios_originales(ajustados: dict[date, float], flujos, ruedas: list[date], indice=lambda d: 1.0) -> dict[date, float]:
    """Deshace la corrección de BYMA. En cada pago multiplicó lo anterior por (P − pago) / P,
    donde P es el último precio con cupón. `indice` lleva el pago a pesos en los bonos CER."""
    dias = sorted(ajustados)
    precios = dict(ajustados)
    for f, amort, interes in sorted(flujos, reverse=True):
        previos = [d for d in dias if liquidacion(d, ruedas) < f]
        if not previos or len(previos) == len(dias):
            continue  # todavía no se pagó, o se pagó antes de la primera fecha
        pago = (amort + interes) * indice(previos[-1])
        ultimo = precios[previos[-1]]
        for d in previos:
            precios[d] *= (ultimo + pago) / ultimo
    return precios


def tir(precio: float, flujos, liquida: date) -> tuple[float, float] | None:
    """TIR efectiva anual en % y duration modificada en años."""
    futuros = [((f - liquida).days / 365, a + i) for f, a, i in flujos if f > liquida]
    if not futuros or precio <= 0 or futuros[-1][0] * 365 < MIN_DIAS:
        return None
    valor = lambda r: sum(c / (1 + r) ** t for t, c in futuros)
    bajo, alto = -0.9, 5.0
    if not valor(alto) < precio < valor(bajo):
        return None
    for _ in range(80):
        medio = (bajo + alto) / 2
        bajo, alto = (medio, alto) if valor(medio) > precio else (bajo, medio)
    r = (bajo + alto) / 2
    macaulay = sum(t * c / (1 + r) ** t for t, c in futuros) / precio
    return round(r * 100, 2), round(macaulay / (1 + r), 2)
