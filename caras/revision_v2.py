"""revision_v2.py : numbered revision sheets of the v2 picks (20 per image), each with its file name
and how it was confirmed, plus revision-v2.csv. Marks are read back from tags.csv."""
import csv
import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from picks_v2 import OLD, PICKS, U  # noqa: E402

ROOT = Path(os.path.expanduser(os.environ.get("ALBUM_PROYECTO", "~/album-proyecto")))
CROPS = ROOT / "crops"
CH = {1: "1 · Ellos", 2: "2 · La familia crece", 3: "3 · Los nietos"}
TURN = {90: Image.ROTATE_270, 180: Image.ROTATE_180, 270: Image.ROTATE_90}  # clockwise degrees
HOW = {"abuela": (30, 140, 60), "abuelo": (30, 140, 60), "abuelos": (30, 140, 60),
       "familia": (40, 90, 180), "contexto": (215, 120, 10), "revisada": (120, 60, 160)}
SUP = "/System/Library/Fonts/Supplemental/"
font = lambda bold, size: ImageFont.truetype(SUP + ("Arial Bold.ttf" if bold else "Arial.ttf"), size)
F_NUM, F_TXT, F_SMALL, F_BAN, F_TAG, F_HOW = (font(1, 44), font(0, 21), font(0, 17), font(1, 30),
                                              font(1, 26), font(1, 19))

tags = {r["file"]: r for r in csv.DictReader(open(CROPS / "tags.csv", newline=""))}
source = {r["file"]: r["source_shot"] for r in csv.DictReader(open(CROPS / "manifest.csv", newline=""))}
faces = {r["file"]: r["main"] for r in csv.DictReader(open(ROOT / "_faces" / "photos.csv", newline=""))}


def wrap(draw, text, fnt, width, lines=2):
    out, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=fnt) <= width:
            cur = t
        else:
            out.append(cur)
            cur = w
    out.append(cur)
    if len(out) > lines:
        out = out[:lines]
        out[-1] = out[-1].rstrip(" ,·") + "…"
    return out


rows = []
for i, (f, ch, a, c, k, u, how, note) in enumerate(PICKS, 1):
    t = tags[f + ".jpg"]  # marks as saved in tags.csv
    rows.append({"number": i, "file": f + ".jpg", "chapter": int(t["chapter"]), "confirmed": how,
                 "unsure": int(t["note"].endswith(U)), "animate": int(t["animate"]),
                 "colorize": int(t["colorize"]), "kid": int(t["kid"]), "rotate": int(t["rotate"]),
                 "note": t["note"], "faces": faces[f].replace(":", " "),
                 "v1_number": OLD[f]["number"] if f in OLD else "", "source_shot": source[f + ".jpg"]})

cols, per, cw, ih, cap, gap, ban = 5, 20, 480, 440, 128, 12, 70
pages = (len(rows) + per - 1) // per
for p in range(pages):
    group = rows[p * per:(p + 1) * per]
    nr = (len(group) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cw, ban + nr * (ih + cap + gap)), "white")
    d = ImageDraw.Draw(sheet)
    d.text((20, 18), f"Revisión v2 · {p + 1} de {pages} · fotos {group[0]['number']}–{group[-1]['number']}"
                     "   ·   verde/azul = reconocido por la cara · naranja = por contexto · morado = revisada por ti",
           font=F_BAN, fill="black")
    for j, r in enumerate(group):
        x, y = (j % cols) * cw, ban + (j // cols) * (ih + cap + gap)
        with Image.open(CROPS / r["file"]) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            if r["rotate"] in TURN:
                im = im.transpose(TURN[r["rotate"]])
            im.thumbnail((cw - 16, ih - 8), Image.LANCZOS)
        ox, oy = x + (cw - im.width) // 2, y + (ih - im.height) // 2
        sheet.paste(im, (ox, oy))
        wedding = r["note"].startswith("MATRIMONIO")
        if wedding:
            d.rectangle([ox - 6, oy - 6, ox + im.width + 5, oy + im.height + 5], outline=(200, 30, 30), width=6)
            tw = d.textlength("MATRIMONIO", font=F_TAG)
            d.rectangle([ox, oy, ox + tw + 20, oy + 40], fill=(200, 30, 30))
            d.text((ox + 10, oy + 6), "MATRIMONIO", font=F_TAG, fill="white")
        if r["unsure"]:
            d.ellipse([ox + im.width - 58, oy + 6, ox + im.width - 8, oy + 56], fill=(220, 30, 30))
            d.text((ox + im.width - 33, oy + 31), "?", font=F_NUM, fill="white", anchor="mm")
        cy = y + ih + 4
        num = str(r["number"])
        d.text((x + 12, cy), num, font=F_NUM, fill="black")
        nx = x + 12 + d.textlength(num, font=F_NUM) + 10
        if r["unsure"]:
            d.text((nx, cy), "?", font=F_NUM, fill=(220, 30, 30))
            nx += d.textlength("?", font=F_NUM) + 10
        d.text((nx, cy + 4), CH[r["chapter"]], font=F_SMALL, fill=(90, 90, 90))
        before = f"   (antes #{r['v1_number']})" if r["v1_number"] else "   (nueva)"
        d.text((nx, cy + 25), r["file"][:-4] + before, font=F_SMALL, fill=(120, 120, 120))
        col = HOW[r["confirmed"]]
        bw = d.textlength(r["confirmed"], font=F_HOW) + 20
        d.rounded_rectangle([x + 12, cy + 54, x + 12 + bw, cy + 80], radius=6, fill=col)
        d.text((x + 22, cy + 57), r["confirmed"], font=F_HOW, fill="white")
        text = "MATRIMONIO (foto principal)" if wedding else r["note"].removesuffix(U)
        for li, line in enumerate(wrap(d, text, F_TXT, cw - 24, 2)):
            d.text((x + 12, cy + 84 + li * 22), line, font=F_TXT, fill=(200, 30, 30) if wedding else "black")
    out = ROOT / f"revision-v2-{p + 1}.jpg"
    sheet.save(out, quality=88)
    print("wrote", out, sheet.size)
with open(ROOT / "revision-v2.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
print("wrote", ROOT / "revision-v2.csv", len(rows), "rows")
