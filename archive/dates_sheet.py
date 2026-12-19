"""dates_sheet.py : review sheets for the writing on the photos (dates, captions).

From ocr.json, the places where text was read that look like a date (digits, a month name) or that
sit near a border (handwriting usually does); scene text in the middle of a photo is left out.
Each tile shows the place zoomed, what the reader made of it and a first guess at the date, so it
can be transcribed by eye. Documents and objects are left out (described separately).

    python dates_sheet.py OUTDIR
"""
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import classification as K
from ocr_sheet import regions

HERE = Path(os.path.dirname(os.path.abspath(__file__)))
PHOTOS = HERE.parent / "photos"
# month names and abbreviations, Spanish (as on these albums) and English
MONTHS = {"january": 1, "february": 2, "march": 3, "april": 4, "june": 6, "july": 7, "august": 8,
          "september": 9, "october": 10, "november": 11, "december": 12, "dec": 12, "aug": 8, "jan": 1,
          "apr": 4,
          "enero": 1, "ene": 1, "febrero": 2, "feb": 2, "febr": 2, "marzo": 3, "mar": 3, "abril": 4, "abr": 4,
          "mayo": 5, "may": 5, "junio": 6, "jun": 6, "julio": 7, "jul": 7, "agosto": 8, "ago": 8, "agto": 8,
          "septiembre": 9, "setiembre": 9, "sep": 9, "sept": 9, "set": 9, "octubre": 10, "oct": 10,
          "noviembre": 11, "nov": 11, "diciembre": 12, "dic": 12}
FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"
TILE_W, COLS, PER_SHEET = 470, 3, 36


def plain(s):
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


def edits(a, b):
    d = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        prev, d[0] = d[0], i
        for j, cb in enumerate(b, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (ca != cb))
    return d[-1]


def month_of(text):
    best = None
    for tok in re.findall(r"[a-zñ]{3,}", plain(text)):
        for k, v in MONTHS.items():
            e = edits(tok, k)
            lim = 0 if len(k) <= 3 else 1 if len(k) <= 5 else 2
            if e <= lim and (best is None or e < best[0]):
                best = (e, v)
    return best[1] if best else None


def guess(texts):
    """First guess (year, month, day) from the reader's text; checked by eye afterwards."""
    for t in texts:
        s = re.sub(r"(?<=\d)\s*[.,·'`]\s*(?=\d)", "", t)          # 1.977 -> 1977
        s = re.sub(r"\b1\s*-\s*(9\d\d)\b", r"1\1", s)               # 1-967 -> 1967
        y = re.search(r"19([4-9]\d)", s)
        year = 1900 + int(y.group(1)) if y else None
        if not year:
            y2 = re.search(r"(?:[/\-]\s*|\s)([4-9]\d)\s*$", s.strip()) or re.search(r"[/\-]\s*([4-9]\d)\b", s)
            year = 1900 + int(y2.group(1)) if y2 else None
        if not year:
            continue
        month = month_of(s)
        d = re.search(r"\b([0-3]?\d)\s*[/\-]\s*(?:19)?[4-9]\d\b", s)
        day = int(d.group(1)) if d and 1 <= int(d.group(1)) <= 31 and month else None
        return year, month, day
    return None


def wanted(reg, w, h):
    texts = " ".join(reg["texts"])
    x0, y0, x1, y1 = reg["box"]
    near = y0 < 0.15 * h or y1 > 0.85 * h or x0 < 0.10 * w or x1 > 0.90 * w
    return bool(re.search(r"\d", texts) or month_of(texts) or near)


def tile(path, reg, label, hint):
    im = Image.open(path)
    w, h = im.size
    x0, y0, x1, y1 = reg["box"]
    pw, ph = (x1 - x0) * 0.25 + 0.03 * w, (y1 - y0) * 0.5 + 0.02 * h
    c = im.crop((max(0, int(x0 - pw)), max(0, int(y0 - ph)), min(w, int(x1 + pw)), min(h, int(y1 + ph))))
    s = min(TILE_W / c.width, 150 / c.height, 3.0)
    c = c.resize((max(1, int(c.width * s)), max(1, int(c.height * s))), Image.LANCZOS).convert("RGB")
    f = ImageFont.truetype(FONT, 15)
    t = Image.new("RGB", (TILE_W, c.height + 42), "white")
    t.paste(c, ((TILE_W - c.width) // 2, 0))
    d = ImageDraw.Draw(t)
    d.text((4, c.height + 2), label, fill="black", font=f)
    d.text((4, c.height + 21), hint[:62], fill=(170, 0, 0), font=f)
    return t


def main():
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    ocr = json.load(open(HERE / "ocr.json"))
    items = []
    for name in sorted(ocr):
        if name in K.OBJECT or name in K.DOCUMENT:
            continue
        r = ocr[name]
        regs = [g for g in regions({"w": r["w"], "h": r["h"], "lines": r["lines"], "rects": []})
                if wanted(g, r["w"], r["h"])]
        for k, g in enumerate(regs):
            gu = guess(g["texts"])
            hint = ("→ " + "-".join(str(v) for v in gu if v) if gu else "→ ?") + "   " + " | ".join(g["texts"])
            items.append({"n": len(items) + 1, "file": name, "k": k, "box": g["box"], "texts": g["texts"],
                          "guess": gu})
    sheets = 0
    for s0 in range(0, len(items), PER_SHEET):
        tl = []
        for it in items[s0:s0 + PER_SHEET]:
            path = next(PHOTOS.glob(f"*/{it['file']}.jpg"))
            gu = it["guess"]
            hint = ("→ " + "-".join(str(v) for v in gu if v) if gu else "→ ?") + "  " + " | ".join(it["texts"])
            tl.append(tile(path, it, f"{it['n']}. {it['file']}", hint))
        rows = [tl[i:i + COLS] for i in range(0, len(tl), COLS)]
        H = sum(max(i.height for i in r) + 6 for r in rows)
        sheet = Image.new("RGB", (COLS * (TILE_W + 6), H), (205, 205, 205))
        y = 0
        for r in rows:
            for j, i in enumerate(r):
                sheet.paste(i, (j * (TILE_W + 6), y))
            y += max(i.height for i in r) + 6
        sheets += 1
        sheet.save(out / f"dates-{sheets:02d}.jpg", quality=86)
    json.dump(items, open(HERE / "date_regions.json", "w"), ensure_ascii=False, indent=0)
    print(f"{len(items)} places in {len({i['file'] for i in items})} photos, {sheets} sheets")


if __name__ == "__main__":
    main()
