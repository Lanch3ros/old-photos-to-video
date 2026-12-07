"""recut.py : cut a few prints again from their original shot, with tighter, straighter edges.

For each crop: find where it sits in the original HEIC shot (SIFT + homography against the
existing crop), look at a slightly larger area around it, find the print's real outer edge on
the sides asked for (background - dark page or coloured table - meeting the print's light paper,
taking the edge nearest the old cut so a neighbouring print isn't mistaken for this one), and
warp the print again from the full-resolution shot with split_pages.py's own warp and sRGB
conversion. A print with cut corners is cut to the largest rectangle inside its outline.
Originals are only read; results go to _faces/recut/ for review.

    python recut.py --views     # context views only
    python recut.py             # also write the new cuts to _faces/recut/
"""
import csv
import os
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, os.environ.get("OLD_PHOTOS_REPO", os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import split_pages as sp  # noqa: E402

ROOT = Path(os.path.expanduser(os.environ.get("ALBUM_PROYECTO", "~/album-proyecto")))
CROPS, CAMERA = ROOT / "crops", ROOT / "camera"
OUT = ROOT / "_faces" / "recut"
MANIFEST = {r["file"][:-4]: r for r in csv.DictReader(open(CROPS / "manifest.csv", newline=""))}
MARGIN = 0.06       # context view: this much extra on every side, as a share of the crop size
VIEW_LONG = 1600    # context view resolution (long side)

JOBS = {   # sides to refit (t/r/b/l); span = share of each side scanned; inner = cut corners
    "A2-034-1": dict(sides="trbl"),
    "A3-014-4": dict(sides="trbl", span=0.5, inner=True),
    "A3-022-1": dict(sides="trbl"),
    "A3-016-4": dict(sides="tb"),   # asked: top strip; the bottom had a thin one too
    # asked: right strip. The bottom-left has a thin strip too, but the sweater runs to that
    # edge (no white border), so it is trimmed straight rather than refit
    "A2-051-1": dict(sides="r", trim={"b": 0.014}),
    "A3-021-3": dict(sides="t"),
}


def gray_small(rgb, long_side):
    s = long_side / max(rgb.shape[:2])
    g = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    return cv2.resize(g, None, fx=s, fy=s, interpolation=cv2.INTER_AREA), s


def locate(crop, full):
    """Homography mapping crop pixels to full-shot pixels."""
    gc, sc = gray_small(crop, 1400)
    gf, sf = gray_small(full, 2600)
    sift = cv2.SIFT_create(nfeatures=8000)
    kc, dc = sift.detectAndCompute(gc, None)
    kf, df = sift.detectAndCompute(gf, None)
    good = [m for m, n in cv2.BFMatcher().knnMatch(dc, df, k=2) if m.distance < 0.75 * n.distance]
    src = np.float32([kc[m.queryIdx].pt for m in good])
    dst = np.float32([kf[m.trainIdx].pt for m in good])
    Hs, inl = cv2.findHomography(src, dst, cv2.RANSAC, 3.0)
    return (np.linalg.inv(np.diag([sf, sf, 1.0])) @ Hs @ np.diag([sc, sc, 1.0]),
            int(inl.sum()), len(good))


def classify(view):
    """(background, paper) maps: background is dark or strongly coloured, paper light and grey."""
    lab = cv2.cvtColor(view, cv2.COLOR_RGB2Lab).astype(np.float32)
    L = lab[:, :, 0] * 100 / 255
    chroma = np.hypot(lab[:, :, 1] - 128, lab[:, :, 2] - 128)
    return (L < 38) | (chroma > 28), (L > 55) & (chroma < 22)


def crossings(bg, paper, idx, run=8, brun=3, gap=4):
    """Positions (in idx order, going inwards) where background gives way to paper."""
    res, bg_run, last_bg = [], 0, -99
    for k, i in enumerate(idx):
        if bg[i]:
            bg_run = bg_run + 1 if last_bg == k - 1 else 1
            last_bg = k
        elif (paper[i] and bg_run >= brun and k - last_bg <= gap
              and all(paper[j] for j in idx[k:k + run])):
            res.append(i)
            bg_run = 0
    return res


def side_points(maps, side, box, band, span):
    """Edge points on one side: per scan line, the crossing nearest the old cut."""
    B, P = maps
    x0, y0, x1, y1 = box
    m = (1 - span) / 2
    pts = []
    if side in "tb":
        ref = y0 if side == "t" else y1
        lo, hi = max(0, ref - band), min(B.shape[0], ref + band)
        for x in np.linspace(x0 + m * (x1 - x0), x1 - m * (x1 - x0), 80).astype(int):
            idx = list(range(lo, hi)) if side == "t" else list(range(hi - 1, lo - 1, -1))
            c = crossings(B[:, x], P[:, x], idx)
            if c:
                pts.append((x, min(c, key=lambda v: abs(v - ref))))
    else:
        ref = x0 if side == "l" else x1
        lo, hi = max(0, ref - band), min(B.shape[1], ref + band)
        for y in np.linspace(y0 + m * (y1 - y0), y1 - m * (y1 - y0), 80).astype(int):
            idx = list(range(lo, hi)) if side == "l" else list(range(hi - 1, lo - 1, -1))
            c = crossings(B[y, :], P[y, :], idx)
            if c:
                pts.append((min(c, key=lambda v: abs(v - ref)), y))
    return np.array(pts, np.float32)


def fit_line(pts):
    vx, vy, x, y = cv2.fitLine(pts, cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
    return np.array([x, y]), np.array([vx, vy])


def cross(l1, l2):
    (p, d), (q, e) = l1, l2
    t = np.linalg.solve(np.array([d, -e]).T, q - p)
    return p + t[0] * d


def old_box(view):
    vh, vw = view.shape[:2]
    w, h = vw / (1 + 2 * MARGIN), vh / (1 + 2 * MARGIN)
    x0, y0 = int(round(MARGIN * w)), int(round(MARGIN * h))
    return x0, y0, int(round(x0 + w)), int(round(y0 + h))


def refit(view, maps, sides, span, trim=None):
    x0, y0, x1, y1 = box = old_box(view)
    band = int(0.05 * max(x1 - x0, y1 - y0))
    lines = {"t": (np.array([x0, y0], float), np.array([1.0, 0])),
             "b": (np.array([x0, y1], float), np.array([1.0, 0])),
             "l": (np.array([x0, y0], float), np.array([0, 1.0])),
             "r": (np.array([x1, y0], float), np.array([0, 1.0]))}
    info = {}
    for s in sides:
        pts = side_points(maps, s, box, band, span)
        info[s] = len(pts)
        if len(pts) >= 20:
            lines[s] = fit_line(pts)
    for s, t in (trim or {}).items():   # move an old straight side inwards
        p, d = lines[s]
        shift = {"t": (0, 1), "b": (0, -1), "l": (1, 0), "r": (-1, 0)}[s]
        lines[s] = (p + np.array(shift) * t * max(x1 - x0, y1 - y0), d)
    q = np.array([cross(lines["t"], lines["l"]), cross(lines["t"], lines["r"]),
                  cross(lines["b"], lines["r"]), cross(lines["b"], lines["l"])])
    info["angles"] = {k: round(float(np.degrees(np.arctan2(d[1], d[0]))) % 180, 2)
                      for k, (p, d) in lines.items()}
    return q, info


def unit(v):
    return v / np.linalg.norm(v)


def leg(maps, a, b, inward, step_in):
    """Length of a cut corner: walk from corner a towards b along the side, just inside the
    paper edge, until the paper starts."""
    B, P = maps
    n = int(np.linalg.norm(b - a))
    u = (b - a) / n
    pts = [np.round(a + inward * step_in + u * k).astype(int) for k in range(n // 2)]
    bg = np.array([B[p[1], p[0]] for p in pts])
    pa = np.array([P[p[1], p[0]] for p in pts])
    c = crossings(bg, pa, list(range(len(pts))), brun=1)
    return c[0] if c else 0


def inner_rect(view, maps, q):
    """Rectangle (view pixels) inside an outline with cut corners, keeping the print's shape.

    The cuts are measured along the top and bottom sides, where the white border is (the
    left and right sides run into dark picture, so walking them is unreliable), taken as 45
    degree cuts plus 12%, and the largest rectangle with the print's proportions, centred on
    the print, that stays inside the outline is used."""
    tl, tr, br, bl = q
    size = max(np.linalg.norm(tr - tl), np.linalg.norm(bl - tl))
    d = 0.008 * size
    legs = {"tl": leg(maps, tl, tr, unit(bl - tl), d), "tr": leg(maps, tr, tl, unit(br - tr), d),
            "br": leg(maps, br, bl, unit(tr - br), d), "bl": leg(maps, bl, br, unit(tl - bl), d)}
    c = {k: 1.12 * v for k, v in legs.items()}
    poly = np.array([tl + unit(tr - tl) * c["tl"], tr + unit(tl - tr) * c["tr"],
                     tr + unit(br - tr) * c["tr"], br + unit(tr - br) * c["br"],
                     br + unit(bl - br) * c["br"], bl + unit(br - bl) * c["bl"],
                     bl + unit(tl - bl) * c["bl"], tl + unit(bl - tl) * c["tl"]])
    mask = np.zeros(view.shape[:2], np.uint8)
    cv2.fillPoly(mask, [np.round(poly).astype(np.int32)], 1)
    k = max(3, int(0.012 * size))
    mask = cv2.erode(mask, np.ones((k, k), np.uint8))
    x0, y0, x1, y1 = old_box(view)
    W, H = x1 - x0, y1 - y0
    cx, cy = q.mean(axis=0)

    def fits(f):
        a, b = int(cx - f * W / 2), int(cy - f * H / 2)
        e, g = int(np.ceil(cx + f * W / 2)), int(np.ceil(cy + f * H / 2))
        return a >= 0 and b >= 0 and mask[b:g, a:e].size and mask[b:g, a:e].all()
    lo, hi = 0.3, 1.0
    for _ in range(30):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if fits(mid) else (lo, mid)
    w, h = lo * W, lo * H
    rect = np.array([[cx - w / 2, cy - h / 2], [cx + w / 2, cy - h / 2],
                     [cx + w / 2, cy + h / 2], [cx - w / 2, cy + h / 2]])
    return rect, legs, poly


def largest_inner_rect(mask):
    """Largest axis-aligned rectangle of True pixels (x, y, w, h)."""
    h, w = mask.shape
    heights = np.zeros(w, int)
    best = (0, 0, 0, 0, 0)
    for y in range(h):
        heights = np.where(mask[y], heights + 1, 0)
        stack = []
        for x in range(w + 1):
            cur = heights[x] if x < w else 0
            start = x
            while stack and stack[-1][1] >= cur:
                start, hh = stack.pop()
                if hh * (x - start) > best[0]:
                    best = (hh * (x - start), start, y - hh + 1, x - start, hh)
            stack.append((start, cur))
    return best[1:]


def sheet(path, tiles, width=700, cols=4):
    out = []
    for name, im in tiles:
        s = width / max(im.shape[:2])
        im = cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        t = np.full((width + 50, width + 20, 3), 255, np.uint8)
        t[40:40 + im.shape[0], 10:10 + im.shape[1]] = im
        cv2.putText(t, name, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 0), 2)
        out.append(t)
    while len(out) % cols:
        out.append(np.full_like(out[0], 255))
    Image.fromarray(np.vstack([np.hstack(out[i:i + cols]) for i in range(0, len(out), cols)])).save(
        path, quality=85)


def main():
    views_only = "--views" in sys.argv
    OUT.mkdir(parents=True, exist_ok=True)
    views, pairs = [], []
    for f, job in JOBS.items():
        r = MANIFEST[f]
        crop = np.asarray(Image.open(CROPS / (f + ".jpg")).convert("RGB"))
        full, icc = sp.load_rgb(CAMERA / r["source_shot"])
        H, ninl, ngood = locate(crop, full)
        ch, cw = crop.shape[:2]
        scale = VIEW_LONG / (max(cw, ch) * (1 + 2 * MARGIN))
        vw, vh = int(cw * (1 + 2 * MARGIN) * scale), int(ch * (1 + 2 * MARGIN) * scale)
        V = H @ np.array([[1 / scale, 0, -MARGIN * cw], [0, 1 / scale, -MARGIN * ch], [0, 0, 1]])
        view = cv2.warpPerspective(full, V, (vw, vh), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        view = np.asarray(sp.to_srgb(view, icc))
        maps = classify(view)
        q, info = refit(view, maps, job["sides"], job.get("span", 0.84), job.get("trim"))
        dbg = view.copy()
        x0, y0, x1, y1 = old_box(view)
        cv2.rectangle(dbg, (x0, y0), (x1, y1), (255, 0, 0), 2)
        cv2.polylines(dbg, [np.round(q).astype(np.int32)], True, (0, 200, 0), 2)
        if job.get("inner"):
            q, legs, poly = inner_rect(view, maps, q)
            info["legs"] = {k: int(v) for k, v in legs.items()}
            cv2.polylines(dbg, [np.round(poly).astype(np.int32)], True, (255, 160, 0), 2)
            cv2.polylines(dbg, [np.round(q).astype(np.int32)], True, (255, 0, 255), 2)
        print(f"{f}: {ninl}/{ngood} matches; {info}")
        views.append((f, dbg))
        if views_only:
            continue
        qs = cv2.perspectiveTransform(q.reshape(-1, 1, 2), V).reshape(4, 2)
        new = np.ascontiguousarray(np.asarray(sp.to_srgb(sp.warp_print(full, qs), icc)))
        Image.fromarray(new).save(OUT / (f + ".jpg"), "JPEG", quality=sp.JPEG_QUALITY,
                                  subsampling=0, optimize=True)
        print(f"  {cw}x{ch} -> {new.shape[1]}x{new.shape[0]}")
        pairs += [(f + " antes", crop), (f + " nuevo", new)]
    sheet(OUT / "views.jpg", views)
    if pairs:
        sheet(OUT / "compare.jpg", pairs)


if __name__ == "__main__":
    main()
