"""Tercera prueba: ficha y TIR de cada bono según IAMC, para contrastar el cálculo propio."""
import json
import urllib.request

h = urllib.request.urlopen(urllib.request.Request(
    "https://www.iamc.com.ar/informediario/",
    headers={"User-Agent": "Mozilla/5.0 (compatible; market-brief-bot/1.0)"}), timeout=90).read().decode("utf-8", "replace")
dec = json.JSONDecoder()
print("fecha", [h[i - 40:i + 60].replace("\n", " ") for i in [h.find('"embi"')]])
for t in "AL29 AL30 AL35 AE38 AL41 AN29 AO27 AO28 GD29 GD30 GD35 GD38 GD41 GD46 TZXM7 TZXY7 TZX27 TZXO7 TZXD7 TZXM8 TZX28 TZXD8 TX28 TX31 DICP".split():
    for tk in (t, t + "D"):
        i, n = 0, 0
        while (i := h.find('{"tk":"%s",' % tk, i)) >= 0 and n < 3:
            try:
                r, _ = dec.raw_decode(h, i)
                if n == 0 or "ytm" in r:
                    r = {k: v for k, v in r.items() if k not in ("em", "de", "sec", "mto", "isin", "adtve", "adtvp", "fxi")}
                    for k, v in r.items():
                        if isinstance(v, list) and len(v) > 34:
                            r[k] = v[:34] + ["..."]
                    print(json.dumps(r, separators=(",", ":"))[:1500])
            except ValueError as e:
                print(tk, "ERR", e)
            i += 5
            n += 1
