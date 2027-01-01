"""
Sindh cause list: download -> parse -> mahine-war Parquet.

    python scraper/update_sindh.py                            # pichle 3 din + aglay 3 din
    python scraper/update_sindh.py --from 2026-12-01 --to 2026-12-31
    python scraper/update_sindh.py --pdf-folder "D:/sindh_pdfs"   # pehle se maujood PDFs se
    python scraper/update_sindh.py --excel 2026-12            # us mahine ki Excel file

Har (City, Date) ka data poora replace hota hai, is liye dobara chalane se duplicate nahi bante
aur court list revise kare to naya version aa jata hai. Sirf badle hue mahine ki file likhi jati hai.
"""
import argparse
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

from sindh_parser import (ADJ_COLS, CASE_COLS, CITIES, DISCHARGED_COLS, parse_filename, parse_pdf)

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "sindh"
PDFS = ROOT / "pdfs"                     # .gitignore mein hai, repo mein nahi jati
LOG = DATA / "update_log.csv"
BASE_URL = "https://sindhhighcourt.gov.pk/causelist/causelist_files/"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
           "Referer": "https://sindhhighcourt.gov.pk/causelist.php"}
TABLES = {"cases": CASE_COLS, "discharged": DISCHARGED_COLS, "adjournments": ADJ_COLS}


def download(start, end):
    """-> (pdf paths, kitni requests network error se fail huin)"""
    PDFS.mkdir(exist_ok=True)
    session = requests.Session()
    session.headers.update(HEADERS)
    got, failed = [], 0
    day = start
    while day <= end:
        for prefix in CITIES:
            name = f"{prefix}{day:%d}{day:%b}{day:%y}.pdf".upper().replace(".PDF", ".pdf")
            content = None
            for attempt in range(3):
                try:
                    r = session.get(BASE_URL + name, timeout=60)
                    if r.status_code >= 500 or r.status_code in (403, 429):
                        raise requests.RequestException(f"HTTP {r.status_code}")
                    content = r.content if r.status_code == 200 else b""
                    break
                except requests.RequestException as e:
                    err = e
                    time.sleep(3 * (attempt + 1))
            if content is None:
                failed += 1
                print(f"[FAIL] {name}: {err}")
            elif content.startswith(b"%PDF"):            # adhoori/HTML file kabhi save nahi hoti
                tmp = PDFS / (name + ".part")
                tmp.write_bytes(content)
                os.replace(tmp, PDFS / name)
                got.append(PDFS / name)
            time.sleep(0.3)
        day += timedelta(days=1)
    return got, failed


def write_month(table, month, new, keys):
    path = DATA / table / f"{month}.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        old = pd.read_parquet(path)
        keep = ~pd.MultiIndex.from_frame(old[["City", "Date"]]).isin(keys)
        new = pd.concat([old[keep], new], ignore_index=True) if keep.any() else new
    if new.empty:
        return
    new = new.sort_values(["Date", "City", "Source_File"], kind="stable").reset_index(drop=True)
    if path.exists() and new.equals(old):
        return                                            # kuch nahi badla -> git commit bhi nahi
    tmp = path.with_suffix(".tmp")
    new.to_parquet(tmp, compression="zstd", index=False)
    os.replace(tmp, path)
    print(f"[SAVE] {table}/{path.name}: {len(new):,} rows")


def ingest(paths):
    rows, log, errors = {t: [] for t in TABLES}, [], 0
    for p in sorted(paths):
        try:
            r = parse_pdf(p)
        except Exception as e:
            errors += 1
            print(f"[ERROR] {Path(p).name}: {e}")
            continue
        city, day = parse_filename(Path(p).name)
        for w in r["warnings"]:
            print(f"[WARN] {Path(p).name} {w}")
        n = len(r["cases"]) + len(r["discharged"])
        log.append({"Date": day, "City": city, "Hearings": len(r["cases"]),
                    "Discharged": len(r["discharged"]), "Status": "blank PDF" if r["blank"] else "ok",
                    "Warnings": len(r["warnings"])})
        if n == 0:
            continue                                      # khali PDF purana data nahi mitati
        for t in TABLES:
            rows[t] += r[t]
    loaded = [(x["City"], x["Date"]) for x in log if x["Hearings"] + x["Discharged"] > 0]
    for month in sorted({d.strftime("%Y-%m") for _, d in loaded}):
        keys = [(c, d) for c, d in loaded if d.strftime("%Y-%m") == month]
        for t, cols in TABLES.items():
            df = pd.DataFrame(rows[t], columns=cols)
            if len(df):
                df["Date"] = pd.to_datetime(df["Date"]).astype("datetime64[us]")
                df = df[df["Date"].dt.strftime("%Y-%m") == month]
            write_month(t, month, df, keys)
    if log:
        new = pd.DataFrame(log)
        if LOG.exists():
            new = pd.concat([pd.read_csv(LOG, parse_dates=["Date"]), new])
        DATA.mkdir(parents=True, exist_ok=True)
        new = new.drop_duplicates(["City", "Date"], keep="last").sort_values(["Date", "City"])
        new.to_csv(LOG, index=False, date_format="%Y-%m-%d")
    return log, errors


def report(log):
    if not log:
        print("\nKoi PDF nahi mili.")
        return
    t = pd.DataFrame(log)
    t["Total"] = t["Hearings"].astype(str) + "+" + t["Discharged"].astype(str)
    print("\nHearings+discharged, har shehar ke hisab se:")
    print(t.pivot(index="Date", columns="City", values="Total").fillna("-").tail(15).to_string())
    print(f"\nKul hearings: {t.Hearings.sum():,} | discharged: {t.Discharged.sum():,}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", type=date.fromisoformat)
    ap.add_argument("--to", dest="end", type=date.fromisoformat)
    ap.add_argument("--pdf-folder")
    ap.add_argument("--excel", metavar="YYYY-MM")
    a = ap.parse_args()

    if a.excel:
        out = ROOT / f"Sindh_{a.excel}.xlsx"
        with pd.ExcelWriter(out) as xl:
            for t in TABLES:
                p = DATA / t / f"{a.excel}.parquet"
                if p.exists():
                    pd.read_parquet(p).to_excel(xl, sheet_name=t, index=False)
        print("Excel ban gayi:", out)
        return 0

    if a.pdf_folder:
        log, errors = ingest(Path(a.pdf_folder).glob("*.pdf"))
        report(log)
        return 1 if errors or not log else 0

    today = (datetime.now(timezone.utc) + timedelta(hours=5)).date()          # PKT
    start, end = a.start or today - timedelta(days=3), a.end or today + timedelta(days=3)
    paths, failed = download(start, end)
    log, errors = ingest(paths)
    report(log)
    if errors or failed:
        print(f"\n[ALERT] {failed} download aur {errors} parse fail hue.")
        return 1
    # 3+ working days mein kuch bhi na mile to site ya URL badal gaya hoga
    if not log and sum((start + timedelta(i)).weekday() < 5 for i in range((end - start).days + 1)) >= 3:
        print("\n[ALERT] Kai working days mein ek bhi PDF nahi mili.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
