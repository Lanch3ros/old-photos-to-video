"""antes_despues.py : before/after sheets of the restoration, 8 photos per sheet, numbered as in
revision-v2 (selected/ on the left, restored/ on the right). Writes <proyecto>/antes-despues-N.jpg."""
import csv
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from restore import OUT, ROOT, SEL, kind, picks  # noqa: E402

SUP = "/System/Library/Fonts/Supplemental/"
font = lambda bold, size: ImageFont.truetype(SUP + ("Arial Bold.ttf" if bold else "Arial.ttf"), size)
F_BAN, F_HEAD, F_SIDE = font(1, 30), font(1, 26), font(0, 21)
CH = {"1-ellos": "1 · Ellos", "2-familia": "2 · La familia crece", "3-nietos": "3 · Los nietos"}
KIND = {"color": "color", "mono": "blanco y negro"}

CELL, GAP, HEAD, SIDE, BAN, PER = 620, 14, 44, 30, 70, 8
PAIR_W = 2 * CELL + GAP
cols, rows_per = 2, PER // 2
W = cols * PAIR_W + (cols + 1) * 40
ROW_H = HEAD + CELL + SIDE + 26


def thumb(path):
    with Image.open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((CELL, CELL), Image.LANCZOS)
        return im


jobs = picks()
pages = (len(jobs) + PER - 1) // PER
for p in range(pages):
    group = jobs[p * PER:(p + 1) * PER]
    nrows = (len(group) + cols - 1) // cols
    sheet = Image.new("RGB", (W, BAN + nrows * ROW_H + 20), "white")
    d = ImageDraw.Draw(sheet)
    d.text((40, 20), f"Antes / después · hoja {p + 1} de {pages} · fotos {group[0][0]}–{group[-1][0]}"
                     "   ·   solo niveles, color y un poco de ruido · polvo y rayones sin tocar",
           font=F_BAN, fill="black")
    for j, (n, ch, name) in enumerate(group):
        x = 40 + (j % cols) * (PAIR_W + 40)
        y = BAN + (j // cols) * ROW_H
        before = thumb(SEL / ch / name)
        after = thumb(OUT / ch / name)
        k = kind(name, np.asarray(Image.open(SEL / ch / name).convert("RGB")))
        d.text((x, y + 6), f"#{n}  {name[:-4]}", font=F_HEAD, fill="black")
        d.text((x + d.textlength(f"#{n}  {name[:-4]}", font=F_HEAD) + 18, y + 10),
               f"{CH[ch]} · {KIND[k]}", font=F_SIDE, fill=(110, 110, 110))
        for i, (im, label) in enumerate([(before, "antes"), (after, "después")]):
            cx = x + i * (CELL + GAP)
            cy = y + HEAD
            d.rectangle([cx, cy, cx + CELL - 1, cy + CELL - 1], fill=(238, 238, 238))
            sheet.paste(im, (cx + (CELL - im.width) // 2, cy + (CELL - im.height) // 2))
            d.text((cx + CELL // 2, cy + CELL + 4), label, font=F_SIDE,
                   fill=(40, 40, 40) if i else (130, 130, 130), anchor="ma")
    out = ROOT / f"antes-despues-{p + 1}.jpg"
    sheet.save(out, quality=90)
    print("wrote", out, sheet.size)
