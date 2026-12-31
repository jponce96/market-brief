"""Prueba qué fuentes oficiales de curvas responden desde GitHub. Solo lee e imprime."""
import json
import ssl
import urllib.request
from datetime import date, timedelta

A = date.today()
FUENTES = [
    ("EEUU nominal", "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/2026/all?type=daily_treasury_yield_curve&field_tdr_date_value=2026&page&_format=csv"),
    ("EEUU real", "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/2026/all?type=daily_treasury_real_yield_curve&field_tdr_date_value=2026&page&_format=csv"),
    ("Japon mes", "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/jgbcme.csv"),
    ("Japon historia", "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/historical/jgbcme_all.csv"),
    ("Reino Unido", "https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/latest-yield-curve-data.zip"),
    ("Zona euro AAA", "https://data-api.ecb.europa.eu/service/data/YC/B.U2.EUR.4F.G_N_A.SV_C_YM.SR_2Y+SR_10Y?format=csvdata&lastNObservations=2"),
    ("Alemania", "https://api.statistiken.bundesbank.de/rest/data/BBSIS/D.I.ZST.ZI.EUR.S1311.B.A604.R10XX.R.A.A._Z._Z.A?format=csv&lastNObservations=3"),
    ("Canada", "https://www.bankofcanada.ca/valet/observations/group/bond_yields_benchmark/csv?recent=2"),
    ("Australia", "https://www.rba.gov.au/statistics/tables/csv/f2-data.csv"),
    ("China", f"https://yield.chinabond.com.cn/cbweb-pbc-web/pbc/historyQuery?startDate={A - timedelta(days=10)}&endDate={A}&gjqx=0&qxId=ycqx&locale=en_US"),
    ("Brasil Tesouro Direto", "https://www.tesourotransparente.gov.br/ckan/dataset/df56aa42-484a-4a59-8184-7676580c81e3/resource/796d2059-14e9-44e3-80c9-2d9e30b405c1/download/precotaxatesourodireto.csv"),
    ("Brasil ANBIMA", "https://www.anbima.com.br/informacoes/est-termo/CZ.asp"),
    ("Argentina IAMC", "https://www.iamc.com.ar/informediario/"),
    ("Argentina CER (BCRA)", "https://api.bcra.gob.ar/estadisticas/v4.0/Monetarias/30?limit=3"),
]
for nombre, url in FUENTES:
    print(f"\n=== {nombre}")
    try:
        p = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; market-brief-bot/1.0)"})
        with urllib.request.urlopen(p, timeout=60, context=ssl.create_default_context()) as r:
            crudo = r.read(40_000_000)
            print("OK", r.status, r.headers.get("Content-Type"), len(crudo), "bytes")
        if crudo[:2] == b"PK":
            import io, zipfile
            print(zipfile.ZipFile(io.BytesIO(crudo)).namelist())
            continue
        lineas = crudo.decode("utf-8", "replace").splitlines()
        if nombre.startswith("Brasil Tesouro"):
            cab = lineas[0]
            filas = [l.split(";") for l in lineas[1:] if l]
            clave = lambda f: f[2][6:] + f[2][3:5] + f[2][:2]
            ult = max(map(clave, filas))
            print(cab)
            for f in filas:
                if clave(f) == ult:
                    print(";".join(f))
            continue
        for l in lineas[:4] + ["..."] + lineas[-3:]:
            print(l[:400])
    except Exception as e:
        print("FALLA", type(e).__name__, str(e)[:200])
