"""restore.py : gentle, global restoration of the selected photos into <project>/restored/.

Colour prints: light noise reduction, a per-channel gain in linear light that makes the brightest
whites neutral (a yellowed print acts like a coloured filter), levels (fading), removal of the
remaining cast, a small saturation lift for faded prints and a gentle contrast curve. The remaining
cast is read from the colours nearest to neutral (white shirts, walls, grey wood, shadows) in
shadows, midtones and highlights separately, leaving out the paper border. Highlights are trusted;
shadows and midtones are corrected only as far as another tone band shows the same cast, and casts
pointing the way skin, hair and wood do count half, so faces, a pink wall or wood keep their colour,
while a print faded to magenta all over gets corrected.
Black-and-white prints: light noise reduction, levels and a gentle contrast curve, output as neutral
grey. Noise reduction keeps half of the original so the grain stays and skin does not turn waxy.
Everything is global: nothing generative, nothing local, no dust or scratch removal, faces are not
treated separately. selected/ is only read.

    python restore.py --classify     # print the colour / b&w decision for each photo
    python restore.py                # write restored/ (same folders and names); log in _faces/restore-settings.csv
"""
import csv
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(os.path.expanduser(os.environ.get("ALBUM_PROJECT", "~/album-project")))
SEL, OUT = ROOT / "selected", ROOT / "restored"
MONO_SPREAD = 7.0     # colour spread (Lab units) below which a print counts as black-and-white
FORCE = {"A3-023-2.jpg": "mono"}   # measured 8.1, but it is a yellowed b&w print (checked by eye)

STATS_LONG, MARGIN = 900, 0.08     # statistics on a small copy, without the outer 8% (paper border)
BANDS = (("s", 8, 38, 22.0), ("m", 38, 72, 55.0), ("h", 72, 96, 85.0))  # name, L range, L anchor
STRENGTH, CAP = 0.9, 18.0          # share of the cast removed; largest shift (Lab units)
WP_STRENGTH, WP_LIMIT = 0.8, (0.75, 1.33)   # white patch: share of the gain used; gain limits
COLOR_STRETCH = (28.0, 78.0)       # levels never move a black lighter than this, or a white darker
MONO_STRETCH = (0.15, 0.80)
SKIN_HUE, SKIN_TRUST = (30.0, 70.0), 0.5   # shadow/midtone casts in the skin-hair-wood hue range
                                           # (Lab degrees) are only half trusted
DENOISE_H, DENOISE_MIX = 4, 0.5    # non-local means strength; share of the filtered image kept
                                   # (the rest is the original, so grain stays and skin stays natural)


def picks():
    rows = list(csv.DictReader(open(ROOT / "review-v2.csv", newline="")))
    out = []
    for r in rows:
        ch = {"1": "1-couple", "2": "2-family", "3": "3-grandchildren"}[r["chapter"]]
        out.append((int(r["number"]), ch, r["file"]))
    return out


def spread(rgb):
    """How much colour varies around the print's overall tint (90th percentile, Lab units)."""
    s = 600 / max(rgb.shape[:2])
    small = cv2.resize(rgb, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    lab = cv2.cvtColor(small, cv2.COLOR_RGB2Lab).astype(np.float32)
    L, a, b = lab[:, :, 0] * 100 / 255, lab[:, :, 1] - 128, lab[:, :, 2] - 128
    m = (L > 15) & (L < 92)
    da, db = a[m] - np.median(a[m]), b[m] - np.median(b[m])
    return float(np.percentile(np.hypot(da, db), 90))


def kind(name, rgb):
    return FORCE.get(name) or ("mono" if spread(rgb) < MONO_SPREAD else "color")


def smoothstep_blend(y, amount):
    """Gentle S-curve on 0..1 values."""
    return (1 - amount) * y + amount * (y * y * (3 - 2 * y))


def inner(img):
    """Small copy without the outer margin, for statistics."""
    s = STATS_LONG / max(img.shape[:2])
    small = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    h, w = small.shape[:2]
    my, mx = int(h * MARGIN), int(w * MARGIN)
    return small[my:h - my, mx:w - mx]


def nearest_mode(ab, q=0.2, iters=60):
    """The cluster of colours nearest to neutral: start at grey, move to the mean of the nearest 20%."""
    c = np.zeros(2, np.float32)
    k = max(int(q * len(ab)), 30)
    for _ in range(iters):
        d = np.hypot(ab[:, 0] - c[0], ab[:, 1] - c[1])
        new = ab[np.argpartition(d, k)[:k]].mean(0)
        if np.hypot(*(new - c)) < 0.02:
            break
        c = new
    return c


def support(x, y):
    """How far cast y backs cast x (0..1): same direction, and at least as strong."""
    nx = float(np.hypot(*x))
    if nx < 0.5:
        return 1.0
    if y is None or float(np.hypot(*y)) < 1e-6:
        return 0.0
    ny = float(np.hypot(*y))
    return max(0.0, float(x @ y) / (nx * ny)) * min(1.0, ny / nx)


def skin_trust(v):
    """1, or SKIN_TRUST when the cast points the way skin, hair and wood do (so may not be a cast)."""
    hue = float(np.degrees(np.arctan2(v[1], v[0]))) % 360
    lo, hi = SKIN_HUE
    away = max(lo - hue, hue - hi, 0.0)                # degrees outside the range
    return SKIN_TRUST + (1 - SKIN_TRUST) * min(away / 15.0, 1.0)


def cast_shifts(lab):
    """Cast to remove at the shadow / midtone / highlight anchors, from the stats pixels (N x 3 Lab)."""
    L, ab = lab[:, 0], lab[:, 1:]
    est = {}
    for key, lo, hi, _ in BANDS:
        m = (L >= lo) & (L < hi)
        est[key] = nearest_mode(ab[m]) if m.mean() >= 0.03 else None
    s, m, h = est["s"], est["m"], est["h"]
    zero = np.zeros(2, np.float32)
    m = zero if m is None else m
    mid = m * max(support(m, s), support(m, h)) * skin_trust(m)
    shift = {"m": mid,
             "h": h if h is not None else mid,
             "s": s * max(support(s, mid), support(s, h)) * skin_trust(s) if s is not None else mid}
    for k, v in shift.items():
        v = v * STRENGTH
        n = float(np.hypot(*v))
        shift[k] = v * (CAP / n) if n > CAP else v
    return est, shift


def apply_shift(lab, shift):
    """Subtract the cast, interpolated by lightness between the anchors (in place, any shape)."""
    L = lab[..., 0]
    xs = [b[3] for b in BANDS]
    fade = np.clip(L / 12.0, 0, 1)                    # keep the deepest blacks black
    for i in (1, 2):
        lab[..., i] -= np.interp(L, xs, [shift[k][i - 1] for k in ("s", "m", "h")]) * fade


def to_linear(x):
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4).astype(np.float32)


def to_srgb(x):
    x = np.clip(x, 0, 1)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - 0.055).astype(np.float32)


def white_patch(f):
    """Per-channel gain in linear light that makes the brightest whites neutral: undoes a yellowed
    print, which acts like a coloured filter over the whole picture."""
    lin = to_linear(f)
    p = np.percentile(inner(lin).reshape(-1, 3), 99.5, axis=0)
    g = np.clip((p.mean() / np.maximum(p, 1e-4)) ** WP_STRENGTH, *WP_LIMIT)
    return to_srgb(lin * g.astype(np.float32)), g


def restore_color(rgb):
    den = cv2.fastNlMeansDenoisingColored(rgb, None, h=DENOISE_H, hColor=DENOISE_H,
                                          templateWindowSize=7, searchWindowSize=21)
    den = DENOISE_MIX * den.astype(np.float32) + (1 - DENOISE_MIX) * rgb.astype(np.float32)
    f, gains = white_patch(den / 255)
    lab = cv2.cvtColor(f, cv2.COLOR_RGB2Lab)          # L 0..100, a/b signed
    small = inner(lab).reshape(-1, 3).copy()
    lo, hi = np.percentile(small[:, 0], [0.5, 99.5])
    lo, hi = min(lo, COLOR_STRETCH[0]), max(hi, COLOR_STRETCH[1])
    for x in (lab, small):                             # levels on lightness only: fading, no colour change
        x[..., 0] = np.clip((x[..., 0] - lo) * (100.0 / (hi - lo)), 0, 100)
    est, shift = cast_shifts(small)
    apply_shift(lab, shift)
    apply_shift(small, shift)
    c90 = float(np.percentile(np.hypot(small[:, 1], small[:, 2]), 90))
    gain = float(np.clip(30.0 / max(c90, 1e-3), 1.0, 1.25))   # faded prints get a little colour back
    lab[..., 1:] *= gain
    lab[..., 0] = smoothstep_blend(lab[..., 0] / 100, 0.12) * 100
    out = np.clip(cv2.cvtColor(lab, cv2.COLOR_Lab2RGB), 0, 1)
    fmt = lambda v: "-" if v is None else f"{v[0]:+.1f}/{v[1]:+.1f}"
    info = {"gains": "/".join(f"{x:.2f}" for x in gains), "levels": f"{lo:.0f}-{hi:.0f}",
            "saturation": f"{gain:.2f}",
            **{f"cast_{k}": fmt(est[k]) for k in ("s", "m", "h")},
            **{f"fix_{k}": fmt(shift[k]) for k in ("s", "m", "h")}}
    return (out * 255 + 0.5).astype(np.uint8), info


def restore_mono(rgb):
    y = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    den = cv2.fastNlMeansDenoising(y, None, h=DENOISE_H, templateWindowSize=7, searchWindowSize=21)
    f = (DENOISE_MIX * den.astype(np.float32) + (1 - DENOISE_MIX) * y.astype(np.float32)) / 255
    lo, hi = np.percentile(f, 0.3), np.percentile(f, 99.7)
    lo, hi = min(lo, MONO_STRETCH[0]), max(hi, MONO_STRETCH[1])   # never stretch harder than this
    f = np.clip((f - lo) / (hi - lo), 0, 1)
    f = smoothstep_blend(f, 0.25)
    g = (f * 255 + 0.5).astype(np.uint8)
    return np.dstack([g, g, g]), {"levels": f"{lo * 100:.0f}-{hi * 100:.0f}"}


def work(job):
    n, ch, name = job
    cv2.setNumThreads(1)
    rgb = np.asarray(Image.open(SEL / ch / name).convert("RGB"))
    k = kind(name, rgb)
    res, info = restore_mono(rgb) if k == "mono" else restore_color(rgb)
    dst = OUT / ch / name
    dst.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(res).save(dst, "JPEG", quality=95, subsampling=0, optimize=True)
    return {"number": n, "file": name, "chapter": ch, "kind": k, **info}


def main():
    jobs = picks()
    if "--classify" in sys.argv:
        for n, ch, name in jobs:
            rgb = np.asarray(Image.open(SEL / ch / name).convert("RGB"))
            print(f"#{n:<3} {name:14s} spread {spread(rgb):5.1f}  {kind(name, rgb)}")
        return
    only = set(a for a in sys.argv[1:] if a.endswith(".jpg"))   # optional: restore just these files
    if only:
        jobs = [j for j in jobs if j[2] in only]
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as ex:
        rows = list(ex.map(work, jobs))
    cols = ["number", "file", "chapter", "kind", "gains", "levels", "saturation",
            "cast_s", "cast_m", "cast_h", "fix_s", "fix_m", "fix_h"]
    for r in rows:
        print(" ".join(f"{r.get(c, ''):>11}" if c not in ("file", "chapter") else f"{r[c]:<13}"
                       for c in cols if c != "chapter"))
    if not only:
        with open(ROOT / "_faces" / "restore-settings.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols, restval="")
            w.writeheader()
            w.writerows(rows)


if __name__ == "__main__":
    main()
