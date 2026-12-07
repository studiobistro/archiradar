#!/usr/bin/env python3
"""
One-off / occasional: build the list of contracting-authority profiles (profily zadavatelů)
from ISVZ open data (Registr veřejných zakázek, monthly ZIP files with JSON).

Output (in this folder):
  profily_isvz.csv     one row per profile URL: platform, buyer, IČO, number of tenders,
                       number of tenders in our field (CPV 71... / design keywords), last date
  isvz_struktura.txt   key paths seen in the data (for tuning this script)

Run:  python3 isvz_profily.py            (last 6 published months)
"""
import csv
import io
import json
import os
import re
import sys
import time
import urllib.request
import zipfile
from collections import Counter, defaultdict
from datetime import date
from urllib.parse import urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import archiradar as a  # noqa: E402  (passes_filter, norm)

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = "https://isvz.nipez.cz/sites/default/files/content/opendata-rvz/"
OUT = os.path.join(HERE, "profily_isvz.csv")
STRUCT = os.path.join(HERE, "isvz_struktura.txt")


def files(months=6):
    """Monthly files for the last `months` published months (data are published by the 5th of next month)."""
    today = date.today()
    y, m = today.year, today.month - (1 if today.day >= 6 else 2)
    names = []
    for _ in range(months):
        if m < 1:
            y, m = y - 1, m + 12
        names.append(f"VZ-{m:02d}-{y}.zip")
        m -= 1
    return names


def download(name):
    req = urllib.request.Request(BASE + name, headers={"User-Agent": a.UA})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            print(f"  {name}: {e}", flush=True)
            time.sleep(5)
    return None


def records(blob):
    """Yield JSON records from every .json file in the ZIP (array, {"..": [..]} or JSON lines)."""
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        for info in z.infolist():
            if not info.filename.lower().endswith(".json"):
                continue
            raw = z.read(info).decode("utf-8-sig")
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                for line in raw.splitlines():
                    line = line.strip().rstrip(",")
                    if line.startswith("{"):
                        try:
                            yield json.loads(line)
                        except json.JSONDecodeError:
                            pass
                continue
            if isinstance(data, list):
                yield from data
            elif isinstance(data, dict):
                lists = [v for v in data.values() if isinstance(v, list)]
                if lists:
                    for lst in lists:
                        yield from lst
                else:
                    yield data


def walk(obj, path="", out=None):
    """Flatten to (path, value) pairs for leaf strings/numbers."""
    if out is None:
        out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            walk(v, f"{path}.{k}" if path else k, out)
    elif isinstance(obj, list):
        for v in obj:
            walk(v, path + "[]", out)
    elif obj is not None:
        out.append((path, str(obj)))
    return out


def platform(url):
    host = urlsplit(url).netloc.lower()
    if "profile_display" in url.lower():
        return "E-ZAK"
    for key, name in (("nen.nipez", "NEN"), ("tenderarena", "Tender arena"), ("tendermarket", "TENDERMARKET"),
                      ("ezak", "E-ZAK"), ("e-zakazky", "E-ZAKÁZKY"), ("eveza", "eVeza"), ("vhodne-uverejneni", "PVU"),
                      ("profily.proebiz", "PROEBIZ"), ("josephine", "JOSEPHINE"), ("gemin", "GEMIN"),
                      ("fen.cz", "FEN"), ("rts", "RTS"), ("zakazky.", "jiný (zakazky.*)")):
        if key in host:
            return name
    return "jiný"


def main():
    key_counter = Counter()
    profiles = defaultdict(lambda: {"buyer": "", "ico": "", "n": 0, "n_obor": 0, "last": ""})
    n_records = 0
    for name in files():
        print(f"Stahuji {name}…", flush=True)
        blob = download(name)
        if not blob:
            continue
        print(f"  {len(blob) / 1e6:.0f} MB", flush=True)
        for rec in records(blob):
            n_records += 1
            flat = walk(rec)
            if n_records <= 300:
                key_counter.update(p for p, _ in flat)
            urls = {v.strip() for p, v in flat if "profil" in p.lower() and v.strip().lower().startswith("http")}
            if not urls:
                continue
            buyer = next((v for p, v in flat if re.search(r"zadavatel.*(nazev|name|jmeno)|nazevzadavatele", p.lower())), "")
            ico = next((v for p, v in flat if re.search(r"zadavatel.*ico|^ico|\.ico$", p.lower())), "")
            title = next((v for p, v in flat if re.search(r"nazev.*(zakazk|vz)|^nazev$", p.lower())), "")
            cpv = [m for p, v in flat if "cpv" in p.lower() for m in re.findall(r"\d{8}", v)]
            datum = max((v[:10] for p, v in flat if "datum" in p.lower() and re.match(r"\d{4}-\d{2}-\d{2}", v)), default="")
            obor = a.passes_filter({"title": title, "cpv": cpv, "source": "ISVZ"})
            for u in urls:
                u = u.rstrip("/")
                pr = profiles[u]
                pr["buyer"] = pr["buyer"] or buyer
                pr["ico"] = pr["ico"] or ico
                pr["n"] += 1
                pr["n_obor"] += int(obor)
                pr["last"] = max(pr["last"], datum)
        print(f"  záznamů celkem: {n_records}, profilů: {len(profiles)}", flush=True)

    with open(STRUCT, "w", encoding="utf-8") as f:
        f.write(f"Záznamů: {n_records}\nKlíče (prvních 300 záznamů, počet výskytů):\n")
        for k, c in key_counter.most_common():
            f.write(f"{c:6d}  {k}\n")

    rows = sorted(profiles.items(), key=lambda kv: (-kv[1]["n_obor"], -kv[1]["n"]))
    with open(OUT, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["profil", "platforma", "zadavatel", "ico", "zakazek", "zakazek_v_oboru", "posledni_datum"])
        for u, p in rows:
            w.writerow([u, platform(u), p["buyer"], p["ico"], p["n"], p["n_obor"], p["last"]])
    plat = Counter(platform(u) for u in profiles)
    print(f"Hotovo: {len(profiles)} profilů ({sum(1 for _, p in rows if p['n_obor'])} s aspoň 1 zakázkou v oboru)")
    print("Platformy:", dict(plat.most_common()))


if __name__ == "__main__":
    main()
