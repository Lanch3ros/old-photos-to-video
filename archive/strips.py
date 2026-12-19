"""strips.py : look for strips of album page or table left along the sides of the finished photos.

The edge check in geometry.py compares the inside of the cut with what lies just outside it, so a
black page strip that ends on the green cloth went unseen. This looks at the finished photo alone:
from each side inwards, lines where nearly every pixel is page-black or table-green, and how deep
that run goes. Candidates are checked by eye before anything is cut. Writes _trabajo/franjas.json.
"""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(os.path.dirname(os.path.abspath(__file__)))
PHOTOS = HERE.parent / "photos"
LONG = 900


def side_lines(a, s):
    """Lines parallel to side s, from the outside in (array: depth x length x channels)."""
    if s == "t":
        return a
    if s == "b":
        return a[::-1]
    if s == "l":
        return a.transpose(1, 0, 2)
    return a.transpose(1, 0, 2)[::-1]


def strip_depth(lines):
    rgb = lines.astype(np.int16)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    gray = (r * 3 + g * 6 + b) / 10
    dark = gray < 48
    green = (g > r + 25) & (g > b + 25)
    n = lines.shape[1]
    lo, hi = int(0.04 * n), int(0.96 * n)            # corners are often torn or rounded
    frac = np.maximum(dark[:, lo:hi].mean(1), green[:, lo:hi].mean(1))
    d = 0
    while d < len(frac) * 0.25 and frac[d] >= 0.85:
        d += 1
    return d, frac


def check(path):
    im = Image.open(path).convert("RGB")
    s = LONG / max(im.size)
    a = np.asarray(im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.BILINEAR))
    out = {}
    for side in "tblr":
        lines = side_lines(a, side)
        d, frac = strip_depth(lines)
        dim = lines.shape[0]
        if d >= max(3, 0.006 * dim):
            out[side] = round(d / dim, 4)
    return path.stem, out


def main():
    files = sorted(PHOTOS.glob("*/*.jpg"))
    with ThreadPoolExecutor(max_workers=os.cpu_count()) as ex:
        res = dict(ex.map(check, files))
    found = {k: v for k, v in res.items() if v}
    json.dump(found, open(HERE / "franjas.json", "w"), indent=0)
    print(len(found), "photos with a possible strip")
    for k, v in sorted(found.items()):
        print(k, v)


if __name__ == "__main__":
    main()
