"""dates.py : date, description, title and keywords of every archive photo, from the writing on it.

Inputs, both made by eye: transcription.txt (the writing on the photos) and descriptions.txt
(documents and objects). A photo with no date on it gets one from its place in the album: the
nearest dated photos before and after it in the same album; its description says so. A lab stamp
only tells when the film was developed, so it is used when the album order gives nothing better.
Notes of mine inside the transcriptions go between [square brackets] in the descriptions.

transcription.txt, one photo per line:  name | text (parts split by " / ") | date | source
    date: YYYY, YYYY-MM, YYYY-MM-DD, ~MM (only the month is written) or empty
    source: hand (handwritten on the photo), printed, page (written on the album page) or stamp
descriptions.txt:                       name | description | date | time | date source

    python dates.py              # writes _work/dates.json and archive/dates-and-texts.csv
    python dates.py --write      # and writes the whole record into the JPEGs (via people.py, so the
                                 # people in each photo are written again too, never lost)
"""
import csv
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

import classification as K

HERE = Path(os.path.dirname(os.path.abspath(__file__)))
ARCHIVE = HERE.parent
PHOTOS = ARCHIVE / "photos"
# lab stamps print the month as three letters; English and Spanish ones are both read
MONTH = {"JAN": 1, "ENE": 1, "FEB": 2, "MAR": 3, "APR": 4, "ABR": 4, "MAY": 5, "JUN": 6, "JUL": 7,
         "AUG": 8, "AGO": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12, "DIC": 12}
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December"]
# remarks of mine inside a transcription, in round brackets, become [square brackets]
NOTE = re.compile(r"\s*\(([^()]*(?:cut off|crossed out|printed card|could be|embossed|torn|reads|"
                  r"photo above|photo below|signature|covered|written over|before it|last digit)[^()]*)\)")
STAMP = re.compile(r"(lab stamp|printed by the lab|stamp):\s*(.*)")
# by eye: photos whose date comes from another item (the same card, the same studio)
FROM_OTHER = {}   # e.g. {"A1-002-3": ("1970-05", "It is the same photo as A2-004-1, which says «May 1970».")}
# the album's estimate was impossible (checked with the family); year estimated from the faces:
# the dated photos of the same people that their faces are most like (archive_names matches)
BY_FACES = {}     # e.g. {"A1-010-1": ("1979", "The date from its place in the album was wrong: ...")}
# by eye: the same photo twice in the archive (two prints, or one print in two albums)
DOUBLES = []      # e.g. [("A1-040-1", "A3-005-1")]
SOURCE = {"written": "written on the photo", "stamp": "lab stamp", "approximate": "approximate",
          "estimated": "estimated from its place in the album",
          "estimated-year": "year estimated from its place in the album",
          "shot": "date of the shot", "estimated-faces": "year estimated from the faces of the people in it"}


def sort_key(n):
    """album, page, number on the page and, for a print cut out of a crop with several, its letter"""
    a, p, k = n.split("-")
    m = re.fullmatch(r"(\d+)([a-z]?)", k)
    return a, int(p), int(m.group(1)), m.group(2)


def table(name, cols):
    out = {}
    for line in open(HERE / name, encoding="utf-8"):
        if line.startswith("#") or not line.strip():
            continue
        f = [x.strip() for x in line.rstrip("\n").split("|")]
        out[f[0]] = (f[1:] + [""] * cols)[:cols]
    return out


def parse_date(s):
    m = re.fullmatch(r"(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?", s or "")
    return tuple(int(x) if x else None for x in m.groups()) if m else None


def date_text(f):
    y, mo, d = f
    return f"{y}" + (f"-{mo:02d}" if mo else "") + (f"-{d:02d}" if mo and d else "")


def human(f):
    y, mo, d = f
    if d and mo:
        return f"{MONTHS[mo - 1]} {d}, {y}"
    return f"{MONTHS[mo - 1]} {y}" if mo else f"{y}"


def stamp_date(text):
    m = re.search(r"lab stamp:\s*([A-Z]{3})[A-Z]*\s*\(?(\d{4}|\d{2})\b", text)
    if not m or m.group(1) not in MONTH:
        return None
    y = int(m.group(2))
    return (y + 1900 if y < 100 else y), MONTH[m.group(1)], None


def sentence(text, source):
    """'Written on the photo: «...».' plus stamps and described things, from one transcription."""
    texts, others = [], []
    for p in text.split(" / "):
        p = p.strip()
        m = STAMP.match(p)
        if m:
            others.append(f"{m.group(1)[0].upper() + m.group(1)[1:]}: «{m.group(2)}».")
        elif p.startswith("receipt"):
            others.append(f"There is also a {p}.")
        elif p:
            texts.append(NOTE.sub(lambda q: " [" + q.group(1) + "]", p).strip())
    verb = {"printed": "Printed on the photo", "hand": "Written on the photo",
            "page": "Written on the album page, above this photo and the others on the page"}.get(source, "Text on the photo")
    return " ".join(([f"{verb}: «{' / '.join(texts)}»."] if texts else []) + others)


def years_in(text):
    ys = {int(a + b + c) for a, b, c in re.findall(r"\b([12])\.?(\d)(\d\d)\b", text)}
    ys |= {1900 + int(y) for y in re.findall(r"/\s?([4-9]\d)\b", text)}
    return {y for y in ys if 1930 <= y <= 2030}


def build():
    names = sorted((r["file"] for r in json.load(open(HERE / "build.json"))), key=sort_key)
    tr, de = table("transcription.txt", 3), table("descriptions.txt", 4)
    assert not set(tr) & set(de) and set(tr) | set(de) <= set(names)
    info = {}
    for n in names:
        r = {"file": n}
        if n in de:
            d, f, h, src = de[n]
            r["base"] = d
            if f:
                r["date"], r["date_source"] = parse_date(f), src
            if h:
                r["time"] = h
        if n in tr:
            text, f, source = tr[n]
            r["text"], r["source"] = text, source
            if f.startswith("~"):
                r["month"] = int(f[1:])
            elif f:
                r["date"], r["date_source"] = parse_date(f), ("stamp" if source == "stamp" else "written")
            elif source == "stamp":
                r["stamp"] = stamp_date(text)
        if n in FROM_OTHER:
            r["date"], r["date_source"], r["note"] = parse_date(FROM_OTHER[n][0]), "approximate", FROM_OTHER[n][1]
        if n in BY_FACES:
            r["date"], r["date_source"], r["note"] = parse_date(BY_FACES[n][0]), "estimated-faces", BY_FACES[n][1]
        info[n] = r

    pos = {n: i for i, n in enumerate(names)}
    fixed = [n for n in names if info[n].get("date") and info[n]["date_source"] not in ("shot", "estimated-faces")]

    def neighbours(n):
        before = [m for m in fixed if m[:2] == n[:2] and pos[m] < pos[n]]
        after = [m for m in fixed if m[:2] == n[:2] and pos[m] > pos[n]]
        return (before[-1] if before else None), (after[0] if after else None)

    def estimate(n):
        P, N = neighbours(n)
        same_page = lambda m: m.rsplit("-", 1)[0] == n.rsplit("-", 1)[0]  # noqa: E731
        fp, fn = (info[P]["date"] if P else None), (info[N]["date"] if N else None)
        if fp and fn:
            hp, hn = human(fp), human(fn)
            where = f"next to photos from {hp}" if hp == hn else f"between photos from {hp} and {hn}"
            if fp[0] == fn[0]:
                mo = fp[1] if fp[1] and fp[1] == fn[1] and same_page(P) and same_page(N) else None
                return (fp[0], mo, None), where
            if same_page(P) != same_page(N):
                chosen = fp if same_page(P) else fn
            else:
                chosen = fp if pos[n] - pos[P] <= pos[N] - pos[n] else fn
            return (chosen[0], None, None), where
        f = fp or fn
        return ((f[0], None, None), f"next to photos from {human(f)}") if f else (None, "")

    for n in names:
        r = info[n]
        if r.get("date"):
            continue
        est, where = estimate(n)
        if r.get("stamp"):
            s = r["stamp"]
            if est and s[0] - 1 <= est[0] <= s[0]:
                if est[0] == s[0] and est[1] and est[1] > s[1]:
                    est = (est[0], None, None)
                r["date"], r["date_source"], r["where"] = est, "estimated", where
            else:
                r["date"], r["date_source"] = s, "stamp"
        elif r.get("month"):
            r["date"], r["date_source"], r["where"] = (est[0], r["month"], None), "estimated-year", where
        else:
            r["date"], r["date_source"], r["where"] = est, "estimated", where

    # time of day: noon, then a minute more for each photo of the same day, in album order
    k = defaultdict(int)
    for n in names:
        r = info[n]
        if "time" not in r:
            y, mo, d = r["date"]
            i = k[(y, mo or 1, d or 1)]
            k[(y, mo or 1, d or 1)] += 1
            r["time"] = f"{12 + i // 60:02d}:{i % 60:02d}:00"

    out = {}
    for n in names:
        r = info[n]
        a, p, q, letter = sort_key(n)
        parts = []
        if r.get("base"):
            parts.append(r["base"])
        if r.get("text"):
            parts.append(sentence(r["text"], r["source"]))
        if r.get("note"):
            parts.append(r["note"])
        other = [b if a == n else a for a, b in DOUBLES if n in (a, b)]
        if other and not r.get("note"):
            parts.append(f"There is another copy of this photo in the archive: {other[0]}.")
        o = r["date_source"]
        if o == "stamp" and not (r.get("text") or "").startswith(("lab stamp", "printed by the lab")):
            parts.append("Approximate date: the lab stamp's.")
        elif o == "stamp":
            parts.append("Approximate date: when the film was developed, according to the lab.")
        elif o == "estimated":
            parts.append(f"Date estimated from its place in the album, {r['where']}.")
        elif o == "estimated-year":
            parts.append(f"The year is estimated from its place in the album, {r['where']}.")
        extra = years_in(r["text"]) - {r["date"][0]} if r.get("text") else set()
        if n in K.MULTI and o == "written" and len(years_in(r["text"]) | {r["date"][0]}) > 1:
            parts.append("There are several photos in this crop: the date is the oldest of those written.")
        keywords = [f"Album {a[1]}", str(r["date"][0])] + [str(y) for y in sorted(extra)]
        keywords += ["document"] if n in K.DOCUMENT else ["object"] if n in K.OBJECT else []
        keywords += ["estimated date"] if o.startswith("estimated") else []
        y = r["date"][0]
        out[n] = {"year": y, "label": ("≈" if o.startswith("estimated") else "") + str(y),
                  "date": date_text(r["date"]), "time": r["time"], "date_source": o,
                  "text": r.get("text", ""), "description": " ".join(parts),
                  "title": f"Album {a[1]}, page {p}, photo {q}{letter}", "keywords": keywords}
    return names, out


def main():
    names, out = build()
    json.dump(out, open(HERE / "dates.json", "w"), ensure_ascii=False, indent=0)
    with open(ARCHIVE / "dates-and-texts.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["file", "album", "date", "date_source", "text_on_photo", "description", "keywords"])
        for n in names:
            r = out[n]
            w.writerow([n, n[:2], r["date"], SOURCE[r["date_source"]], r["text"], r["description"],
                        "; ".join(r["keywords"])])
    count = defaultdict(int)
    for r in out.values():
        count[r["date_source"]] += 1
    print(len(out), "photos:", dict(count))
    if "--write" in sys.argv:           # the whole record, the people in each photo included
        import people
        people.main()


if __name__ == "__main__":
    main()
