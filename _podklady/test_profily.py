#!/usr/bin/env python3
"""Reachability test: ask ~20 contracting-authority profiles for XMLdataVZ from this machine."""
import csv, os, re, time, urllib.request, urllib.error
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
rows = []
for line in open(os.path.join(HERE, "profily_isvz.csv"), encoding="utf-8-sig").read().splitlines()[1:]:
    f = line.split(";")  # some names contain ';' - take profile from the left, counts from the right
    if len(f) >= 8 and f[-2].isdigit() and int(f[-2]) > 0:
        rows.append({"profil": f[0]})
pick = {"E-ZAK": [], "NEN": [], "TA": [], "jiné": []}
for r in rows:
    u = r["profil"]
    k = "NEN" if "nen.nipez" in u else "TA" if ("tenderarena" in u or "egordion" in u) else "E-ZAK" if ("profile_display" in u or "ezak" in u or "zakazky." in u) else "jiné"
    if len(pick[k]) < (8 if k == "E-ZAK" else 4):
        pick[k].append(u)
pick["E-ZAK"].append("https://zakazky.mukolin.cz/profile_display_2.html")
od = (date.today() - timedelta(days=30)).strftime("%d%m%Y")
do = date.today().strftime("%d%m%Y")
out = []
for k, urls in pick.items():
    for u in urls:
        url = u.rstrip("/") + f"/XMLdataVZ?od={od}&do={do}"
        t0 = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Archiradar/0.1 (archiradar.cz)"})
            with urllib.request.urlopen(req, timeout=30) as r:
                body = r.read().decode("utf-8", "replace")
                st = r.status
        except urllib.error.HTTPError as e:
            st, body = e.code, e.read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            st, body = "ERR", f"{type(e).__name__}: {e}"
        n = len(re.findall(r"<zakazka>", body))
        line = f"{k:6} {str(st):4} {time.time()-t0:5.1f}s  {n:3} zakázek  {u}  {'' if n else body[:90]!r}"
        print(line, flush=True)
        out.append(line)
open(os.path.join(HERE, "test_profily.txt"), "w", encoding="utf-8").write("\n".join(out) + "\n")
