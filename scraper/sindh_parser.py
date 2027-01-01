"""
Sindh High Court cause list PDF parser (layout-based).

Har cheez ko us ki page position aur font size se pehchana jata hai, lafzon se nahi:
    12.9pt             judges
    11.0pt             section heading, ya discharged/adjourned cases ki list
    10.7pt, x < 200    case number       8.8pt: category aur note
    10.7pt, 200-390    petitioner VS respondent
    10.7pt, x > 390    petitioner ke wakeel -- respondent ke wakeel

Teen tables bante hain:
    cases         asal hearings (saath lagay/clubbed cases bhi alag row mein)
    discharged    "STAND DISCHARGED/ADJOURNED" wali list (sirf case number)
    adjournments  wakeelon ki general adjournment
"""
import re
from datetime import datetime
from pathlib import Path

import pymupdf

CITIES = {"1AD": "Karachi", "2AD": "Hyderabad", "3AD": "Sukkur",
          "4AD": "Larkana", "13AD": "Mirpurkhas"}

CASE_COLS = ["City", "Date", "Judges", "Judge_Count", "Bench_Label", "Section", "Sr_No",
             "Is_Clubbed", "Case_No", "Case_Category", "Case_Note", "Petitioner", "Respondent",
             "Petitioner_Advocate", "Respondent_Advocate", "Source_File", "Page"]
DISCHARGED_COLS = ["City", "Date", "Sr_No", "Case_No", "Source_File", "Page"]
ADJ_COLS = ["City", "Date", "Advocate", "From_Date", "To_Date", "Source_File", "Page"]

FILE_RE = re.compile(r"^(\d+AD)(\d{2}[A-Z]{3}\d{2})\.pdf$", re.I)
PAGE_DATE_RE = re.compile(r"(\d{1,2} [A-Za-z]+ \d{4}) Daily List")
SERIAL_RE = re.compile(r"^(\d+)\.\s+(.*)$")
CASE_END_RE = re.compile(r"/\s*\d{4}\b")
ADJ_RE = re.compile(r"FROM\s+(\S+)\s+TO\s+(\S+)", re.I)
JUDGE_RE = re.compile(r"JUSTICE", re.I)
LABEL_RE = re.compile(r"bench|^\(?at\s+\d|\d\s*[ap]\.?m|noon", re.I)
FLAG_RE = re.compile(r"^\(\s*(DC|PH|Stay Matter|R&Ps|Paper)", re.I)


def near(a, b, tol=0.35):
    return abs(a - b) <= tol


def squash(parts):
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def parse_filename(name):
    m = FILE_RE.match(name)
    if not m or m.group(1).upper() not in CITIES:
        raise ValueError(f"Anjaan file name: {name}")
    return CITIES[m.group(1).upper()], datetime.strptime(m.group(2).title(), "%d%b%y")


def page_lines(page):
    out = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = "".join(s["text"] for s in line["spans"]).strip()
            if text:
                out.append((line["bbox"][1], line["bbox"][0], line["spans"][0]["size"], text))
    return sorted(out, key=lambda r: (round(r[0], 1), r[1]))


def split_note(lines):
    """8.8pt text -> (category, note). Category pehli balanced bracket hai."""
    text = squash(lines)
    if not text.startswith("(") or FLAG_RE.match(text):
        return "", text
    depth = 0
    for i, ch in enumerate(text):
        depth += (ch == "(") - (ch == ")")
        if depth == 0:
            return text[1:i].strip(), text[i + 1:].strip()
    return lines[0].strip("() "), squash(lines[1:])     # bracket band hi nahi hui


def split_at(lines, marker):
    for i, t in enumerate(lines):
        if t.upper() == marker:
            return squash(lines[:i]), squash(lines[i + 1:])
    return squash(lines), ""


def parse_pdf(path):
    """-> dict(cases, discharged, adjournments, warnings, pages, blank)"""
    path = Path(path)
    city, date = parse_filename(path.name)
    base = {"City": city, "Date": date, "Source_File": path.name}
    raw, discharged, adjournments, warnings = [], [], [], []
    bench, section, announced, serial, mode = None, "", "", None, "notes"
    any_text = False

    with pymupdf.open(path) as doc:
        n_pages = len(doc)
        for pno, page in enumerate(doc, 1):
            lines = page_lines(page)
            any_text = any_text or bool(lines)
            header = next((t for _, _, s, t in lines if near(s, 9.0, .15)), "")
            m = PAGE_DATE_RE.search(header)
            if m and datetime.strptime(m.group(1), "%d %B %Y") != date:
                warnings.append(f"p{pno}: PDF ki date ({m.group(1)}) file name se mukhtalif")
            body = [r for r in lines if r[2] < 16 and not near(r[2], 9.0, .15) and not near(r[2], 7.5)]
            body.sort(key=lambda r: (round(r[0] / 3), r[1]))

            # Bench page ke BEECH mein bhi badal sakta hai, is liye judges ko flow mein parhte hain
            if mode == "cases":
                mode = "notes"              # har page par judges ke naam dobara likhe hote hain
            heading, label = [], []         # abhi parhe ja rahe judges / bench label
            current = raw[-1] if raw else None
            last_sec_y = last_case_y = last_judge_y = -99
            col_last = {}

            for y, x, size, text in body:
                if near(size, 12.9) and JUDGE_RE.search(text):
                    # page header aur naye bench ki heading upar neeche ho sakti hain: fasla zyada = nayi heading
                    if mode != "heading" or label or y - last_judge_y > 20:
                        heading, label, mode = [], [], "heading"
                    heading.append(text)
                    last_judge_y = y
                    continue
                if near(size, 15.1) or near(size, 12.9):
                    continue                                    # DEPUTY REGISTRAR ke dastakhat
                if near(size, 10.7) and 195 < x < 300 and LABEL_RE.search(text) and mode != "cases":
                    if mode == "heading":
                        label.append(text)
                    continue
                if mode == "heading":
                    new = (tuple(heading), squash(label))
                    if new != bench:
                        bench, section, announced, current = new, "", "", None
                    mode = "cases"

                if near(size, 11.0, .2):
                    up = text.upper()
                    if "STAND DISCHARGED" in up or up.startswith("NOTE THE FOLLOWING"):
                        mode = "discharged"
                    elif up.startswith("FOLLOWING ADVOCATES"):
                        mode = "adjourn"
                    elif mode == "cases" and x < 60:
                        if up.startswith("ANNOUNCED BY"):
                            announced = text
                        elif up.startswith("FOR "):
                            section, announced = text, ""
                        elif y - last_sec_y < 18 and announced:
                            announced += " " + text
                        elif y - last_sec_y < 18:
                            section += " " + text
                        else:
                            warnings.append(f"p{pno}: anjaan heading: {text[:60]}")
                        last_sec_y, current = y, None
                    elif mode in ("discharged", "notes") and (SERIAL_RE.match(text) or col_last):
                        col = 0 if x < 150 else 1 if x < 320 else 2
                        # kabhi do column ek hi line mein jur jate hain
                        for k, item in enumerate(re.split(r"(?<=/\d{4})\s+(?=\d+\.\s)", text)):
                            m = SERIAL_RE.match(item)
                            if m:
                                mode = "discharged"
                                col_last[col + k] = {**base, "Sr_No": int(m.group(1)), "Case_No": m.group(2), "Page": pno}
                                discharged.append(col_last[col + k])
                            elif col in col_last and not CASE_END_RE.search(col_last[col]["Case_No"]):
                                col_last[col]["Case_No"] += " " + item
                            else:
                                warnings.append(f"p{pno}: list ke neeche note: {item[:60]}")
                    elif mode == "cases":
                        warnings.append(f"p{pno}: anjaan 11pt line: {text[:60]}")
                    continue

                if mode != "cases":
                    m = ADJ_RE.search(text)
                    if m:
                        name = [t for yy, xx, s, t in body if near(s, 10.7) and xx < 200 and abs(yy - y) < 3]
                        nm = SERIAL_RE.match(name[0]) if name else None
                        adjournments.append({**base, "Advocate": nm.group(2) if nm else squash(name),
                                             "From_Date": m.group(1), "To_Date": m.group(2), "Page": pno})
                    elif x >= 200 or not near(size, 10.7):
                        warnings.append(f"p{pno}: judge ke baghair line: {text[:60]}")
                    continue

                if x < 200 and near(size, 10.7):
                    m = SERIAL_RE.match(text)
                    if (not m and current and not CASE_END_RE.search(current["Case_No"])
                            and 0 < y - last_case_y < 15):
                        current["Case_No"] += " " + text        # case number do lines mein
                    else:
                        if m:
                            serial = int(m.group(1))
                        current = {**base, "Judges": " & ".join(bench[0]), "Judge_Count": len(bench[0]),
                                   "Bench_Label": re.sub(r"^\((.*)\)$", r"\1", bench[1]),
                                   "Section": section, "Sr_No": serial, "Is_Clubbed": not m,
                                   "Case_No": m.group(2) if m else text, "Page": pno,
                                   "_ann": announced, "_note": [], "_party": [], "_adv": []}
                        raw.append(current)
                    last_case_y = y
                elif current is None:
                    warnings.append(f"p{pno}: case se pehle line: {text[:60]}")
                elif x < 200:
                    current["_note"].append(text)
                elif x < 390:
                    current["_party"].append(text)
                else:
                    current["_adv"].append(text)

    cases = []
    for r in raw:
        cat, note = split_note(r.pop("_note"))
        note = " | ".join(t for t in (r.pop("_ann"), note) if t)
        pet, res = split_at(r.pop("_party"), "VS")
        pa, ra = split_at(r.pop("_adv"), "--")
        r.update(Case_Category=cat, Case_Note=note, Petitioner=pet, Respondent=res,
                 Petitioner_Advocate=pa, Respondent_Advocate=ra)
        cases.append(r)
    return dict(cases=cases, discharged=discharged, adjournments=adjournments,
                warnings=warnings, pages=n_pages, blank=not any_text)
