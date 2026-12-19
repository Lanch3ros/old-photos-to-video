"""ocr_sheet.py : review sheets of every place where text was found (read or only detected), zoomed,
with what the reader made of it, so the writing can be transcribed by eye.

Regions: lines read by ocr.py (all three turns, merged when they overlap) plus text areas the
detector found but nobody read, when they are big enough to be writing. Written to the scratchpad.

    python ocr_sheet.py OUTDIR
"""
import json
import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

HERE = Path(os.path.dirname(os.path.abspath(__file__)))
PHOTOS = HERE.parent / "photos"
TILE_W, COLS, PER_SHEET = 560, 3, 30
FONT = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 17)


def overlap(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])) or 1
    return inter / small


def regions(r):
    w, h = r["w"], r["h"]
    regs = []
    for ln in sorted(r["lines"], key=lambda l: -l["conf"]):
        b = ln["box"]
        for g in regs:
            if overlap(g["box"], b) > 0.5:
                g["box"] = [min(g["box"][0], b[0]), min(g["box"][1], b[1]), max(g["box"][2], b[2]),
                            max(g["box"][3], b[3])]
                if ln["text"] not in g["texts"]:
                    g["texts"].append(ln["text"])
                break
        else:
            regs.append({"box": list(b), "texts": [ln["text"]]})
    for x0, y0, x1, y1, _ in r["rects"]:
        b = [x0, y0, x1, y1]
        if (x1 - x0) < 0.05 * w or (y1 - y0) < 0.012 * h:
            continue
        if any(overlap(g["box"], b) > 0.3 for g in regs):
            continue
        regs.append({"box": b, "texts": ["(not read)"]})
    return regs


def tile(path, reg, label):
    im = Image.open(path)
    w, h = im.size
    x0, y0, x1, y1 = reg["box"]
    pw, ph = (x1 - x0) * 0.35 + 20, (y1 - y0) * 0.6 + 20
    box = (max(0, int(x0 - pw)), max(0, int(y0 - ph)), min(w, int(x1 + pw)), min(h, int(y1 + ph)))
    c = im.crop(box)
    s = min(TILE_W / c.width, 220 / c.height, 4.0)
    c = c.resize((max(1, int(c.width * s)), max(1, int(c.height * s))), Image.LANCZOS)
    t = Image.new("RGB", (TILE_W, c.height + 48), "white")
    t.paste(c, ((TILE_W - c.width) // 2, 0))
    d = ImageDraw.Draw(t)
    d.text((6, c.height + 3), label, fill="black", font=FONT)
    d.text((6, c.height + 24), " | ".join(reg["texts"])[:70], fill=(170, 0, 0), font=FONT)
    return t


def main():
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    ocr = json.load(open(HERE / "ocr.json"))
    tiles, index = [], []
    for name in sorted(ocr):
        path = next(PHOTOS.glob(f"*/{name}.jpg"))
        for k, reg in enumerate(regions(ocr[name])):
            pos = reg["box"]
            index.append({"file": name, "k": k, "box": pos, "texts": reg["texts"]})
            tiles.append((path, reg, f"{len(index)}. {name}  [{k}]"))
    sheets = 0
    for s0 in range(0, len(tiles), PER_SHEET):
        ims = [tile(*t) for t in tiles[s0:s0 + PER_SHEET]]
        rows = [ims[i:i + COLS] for i in range(0, len(ims), COLS)]
        H = sum(max(i.height for i in r) + 8 for r in rows)
        sheet = Image.new("RGB", (COLS * (TILE_W + 8), H), (225, 225, 225))
        y = 0
        for r in rows:
            for j, i in enumerate(r):
                sheet.paste(i, (j * (TILE_W + 8), y))
            y += max(i.height for i in r) + 8
        sheets += 1
        sheet.save(out / f"text-{sheets:02d}.jpg", quality=85)
    json.dump(index, open(out / "text-index.json", "w"), ensure_ascii=False, indent=0)
    print(f"{len(index)} regions in {len({i['file'] for i in index})} photos, {sheets} sheets")


if __name__ == "__main__":
    main()
