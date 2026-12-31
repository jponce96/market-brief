"""Segunda prueba: formatos exactos. Solo lee e imprime."""
import io
import re
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor

UA = {"User-Agent": "Mozilla/5.0 (compatible; market-brief-bot/1.0)"}


def bajar(url, t=60):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=t) as r:
        return r.read()


def texto(url):
    return bajar(url).decode("utf-8", "replace")


def china():
    h = texto("https://yield.chinabond.com.cn/cbweb-pbc-web/pbc/historyQuery?startDate=2026-12-20&endDate=2026-12-31&gjqx=0&qxId=ycqx&locale=en_US")
    filas = re.findall(r"<tr.*?</tr>", h, re.S)
    return "\n".join(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "|", f))[:300] for f in filas[:12])


def bundesbank():
    p = "+".join(f"R{n:02d}XX" for n in (1, 2, 5, 10, 30))
    return texto(f"https://api.statistiken.bundesbank.de/rest/data/BBSIS/D.I.ZST.ZI.EUR.S1311.B.A604.{p}.R.A.A._Z._Z.A?format=csv&startPeriod=2026-12-28")[:1500]


def bce():
    p = "+".join(["SR_3M", "SR_6M", "SR_1Y", "SR_30Y"])
    return texto(f"https://data-api.ecb.europa.eu/service/data/YC/B.U2.EUR.4F.G_N_A.SV_C_YM.{p}?format=csvdata&startPeriod=2026-12-28&detail=dataonly")[:1500]


def canada():
    return texto("https://www.bankofcanada.ca/valet/observations/group/bond_yields_benchmark/csv?start_date=2025-11-28")[-900:]


def australia():
    l = [x for x in texto("https://www.rba.gov.au/statistics/tables/csv/f2-data.csv").splitlines() if x.strip(", ")]
    return "\n".join(x[:200] for x in l[3:12] + l[-3:])


def inglaterra():
    import openpyxl
    out = []
    z = zipfile.ZipFile(io.BytesIO(bajar("https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/latest-yield-curve-data.zip")))
    for n in z.namelist():
        if "Nominal" in n or "Real" in n:
            wb = openpyxl.load_workbook(io.BytesIO(z.read(n)), read_only=True, data_only=True)
            out.append(f"{n} {wb.sheetnames}")
            hoja = [s for s in wb.sheetnames if "spot curve" in s][-1]
            filas = list(wb[hoja].iter_rows(values_only=True))
            out += [str(f[:12]) + " ... " + str(f[-2:]) for f in filas[:7] + filas[-3:]]
    for n in ("glcnominalddata.zip", "glcrealddata.zip"):
        b = bajar("https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/" + n)
        out.append(f"{n} {len(b)} {zipfile.ZipFile(io.BytesIO(b)).namelist()}")
    return "\n".join(out)


def cer():
    out = []
    for d in ("2020-08-20", "2022-05-16", "2024-01-15", "2024-01-18", "2024-02-28", "2024-03-01", "2024-05-06", "2026-12-15"):
        out.append(d + " " + texto(f"https://api.bcra.gob.ar/estadisticas/v4.0/Monetarias/30?desde={d}&hasta={d}")[-90:])
    out.append(texto("https://api.bcra.gob.ar/estadisticas/v4.0/Monetarias/30?desde=2025-11-01&limit=3000")[:300])
    return "\n".join(out)


def iamc():
    h = texto("https://www.iamc.com.ar/informediario/")
    out = [str(len(h))]
    for t in ("AL30", "GD35", "AE38", "TZX28", "TX28", "TX31", "DICP", "TZXD7"):
        for m in list(re.finditer(rf"\b{t}D?\b", h))[:3]:
            out.append(t + ": " + re.sub(r"\s+", " ", h[max(0, m.start() - 60):m.end() + 260]))
    return "\n".join(out)


def esperar(f):
    try:
        return f.__name__, f()
    except Exception as e:
        return f.__name__, f"FALLA {type(e).__name__} {e}"


with ThreadPoolExecutor(8) as ex:
    for n, r in ex.map(esperar, [china, bundesbank, bce, canada, australia, inglaterra, cer, iamc]):
        print(f"\n=== {n}\n{r}")
