#!/usr/bin/env python3
"""Copy a list of photos into a folder, in order, and make a captioned contact sheet.

    python selection_sheet.py JOBS.csv [--out-dir DIR] [--sheet SHEET.jpg]
                              [--columns 6] [--thumb 380] [--title TEXT] [--legend TEXT]

JOBS.csv has one row per photo, in the order they should appear:

| Column    | Meaning |
| ---       | --- |
| `src`     | the photo (only ever read) |
| `name`    | optional: the file name for its copy in `--out-dir` |
| `caption` | text under the thumbnail; the first line is bold; new lines start at line breaks or ` | ` |
| `mark`    | optional: a short badge, such as a clip number; marked photos also get a coloured frame |
| `group`   | optional: a heading; a new row under this heading starts whenever it changes |

The copies are byte for byte (nothing is re-encoded) and never overwrite a
source photo. Thumbnails honour the EXIF orientation and are made in parallel
on all cores; there are no network calls.
"""
from __future__ import annotations

import argparse
import csv
import os
import shutil
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

BG = (246, 244, 240)
INK = (30, 30, 30)
SOFT = (95, 95, 95)
MARK = (230, 120, 20)
GAP = 22
MARGIN = 40

FONT_DIRS = ["/System/Library/Fonts/Supplemental", "/Library/Fonts",
             "/usr/share/fonts/truetype/dejavu", "C:/Windows/Fonts"]


def font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    names = (["Arial Bold.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"] if bold
             else ["Arial.ttf", "arial.ttf", "DejaVuSans.ttf"])
    for folder in FONT_DIRS:
        for name in names:
            path = Path(folder) / name
            if path.exists():
                return ImageFont.truetype(str(path), size)
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def thumbnail(job: tuple[str, int]) -> tuple[str, tuple[int, int], bytes]:
    src, side = job
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((side, side), Image.LANCZOS)
        return im.mode, im.size, im.tobytes()


def wrap(text: str, fnt, width: int) -> list[str]:
    lines = []
    for part in text.replace(" | ", "\n").split("\n"):
        words, line = part.split(), ""
        for word in words:
            trial = f"{line} {word}".strip()
            if fnt.getlength(trial) <= width or not line:
                line = trial
            else:
                lines.append(line)
                line = word
        lines.append(line)
    return lines


def badge(draw: ImageDraw.ImageDraw, x: int, y: int, text: str, fnt) -> None:
    """A filled tag with a play triangle and the mark text, its top left at (x, y)."""
    pad, tri = 10, int(fnt.size * 0.75)
    w = pad + tri + 8 + int(fnt.getlength(text)) + pad
    h = int(fnt.size * 1.5)
    draw.rounded_rectangle((x, y, x + w, y + h), radius=h // 3, fill=MARK)
    ty = y + (h - tri) // 2
    draw.polygon([(x + pad, ty), (x + pad, ty + tri), (x + pad + tri, ty + tri // 2)], fill="white")
    draw.text((x + pad + tri + 8, y + h / 2), text, fill="white", font=fnt, anchor="lm")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("jobs", type=Path, help="CSV with src and the optional columns")
    ap.add_argument("--out-dir", type=Path, help="copy each photo here under its `name`")
    ap.add_argument("--sheet", type=Path, help="write the contact sheet to this JPG")
    ap.add_argument("--columns", type=int, default=6)
    ap.add_argument("--thumb", type=int, default=380, help="thumbnail box side in px")
    ap.add_argument("--title", default="")
    ap.add_argument("--legend", default="", help="a line under the title, e.g. what the marks mean")
    args = ap.parse_args()

    with open(args.jobs, newline="", encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if (r.get("src") or "").strip()]
    if not rows:
        sys.exit("no rows")
    for r in rows:
        if not Path(r["src"]).expanduser().is_file():
            sys.exit(f"missing photo: {r['src']}")

    if args.out_dir:
        names = [r["name"].strip() for r in rows if (r.get("name") or "").strip()]
        if len(names) != len(set(names)):
            sys.exit("two rows have the same name")
        args.out_dir.mkdir(parents=True, exist_ok=True)
        for r in rows:
            name = (r.get("name") or "").strip()
            if not name:
                continue
            src, dest = Path(r["src"]).expanduser(), args.out_dir / name
            if dest.resolve() == src.resolve():
                sys.exit(f"refusing to overwrite the source photo: {src}")
            shutil.copyfile(src, dest)
        print(f"copied {len(names)} photos to {args.out_dir}")

    if not args.sheet:
        return
    side = args.thumb
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as ex:
        thumbs = [Image.frombytes(m, s, b) for m, s, b in
                  ex.map(thumbnail, [(str(Path(r["src"]).expanduser()), side) for r in rows])]

    f_bold, f_text = font(22, bold=True), font(19)
    f_head, f_title, f_badge = font(30, bold=True), font(40, bold=True), font(20, bold=True)
    cell_w = side + GAP
    line_h = 25
    captions = [wrap(r.get("caption") or "", f_text, side) for r in rows]
    cap_lines = max(len(c) for c in captions)
    cell_h = side + 12 + cap_lines * line_h + GAP

    # lay the cells out in rows, starting a new row under a heading when the group changes
    layout, y, col, group = [], MARGIN, 0, None
    if args.title:
        y += 56
    if args.legend:
        y += 36
    for i, r in enumerate(rows):
        g = (r.get("group") or "").strip()
        if i == 0 or g != group:
            if i:
                y += cell_h if col else 0
            col = 0
            if g:
                layout.append(("head", g, MARGIN, y + 10))
                y += 58
            group = g
        elif col == args.columns:
            col, y = 0, y + cell_h
        layout.append(("cell", i, MARGIN + col * cell_w, y))
        col += 1
    height = y + cell_h + MARGIN
    width = MARGIN * 2 + args.columns * cell_w - GAP

    sheet = Image.new("RGB", (width, height), BG)
    d = ImageDraw.Draw(sheet)
    ty = MARGIN
    if args.title:
        d.text((MARGIN, ty), args.title, fill=INK, font=f_title)
        ty += 56
    if args.legend:
        d.text((MARGIN, ty), args.legend, fill=SOFT, font=f_text)
    for kind, what, x, y in layout:
        if kind == "head":
            d.text((x, y), what, fill=INK, font=f_head)
            d.line((x, y + 42, width - MARGIN, y + 42), fill=(200, 196, 188), width=2)
            continue
        im, r = thumbs[what], rows[what]
        px, py = x + (side - im.width) // 2, y + (side - im.height) // 2
        mark = (r.get("mark") or "").strip()
        if mark:
            d.rectangle((px - 7, py - 7, px + im.width + 6, py + im.height + 6), fill=MARK)
        sheet.paste(im, (px, py))
        if mark:
            badge(d, px + 8, py + 8, mark, f_badge)
        cy = y + side + 12
        for k, line in enumerate(captions[what]):
            d.text((x, cy), line, fill=INK if k == 0 else SOFT, font=f_bold if k == 0 else f_text)
            cy += line_h
    args.sheet.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(args.sheet, "JPEG", quality=90)
    print(f"sheet: {args.sheet} ({width}x{height}, {len(rows)} photos)")


if __name__ == "__main__":
    main()
