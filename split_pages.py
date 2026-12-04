#!/usr/bin/env python3
"""Cut individual prints out of photos of album pages and loose prints.

    python split_pages.py IN_DIR OUT_DIR [--debug]

Each input shot (HEIC or JPG) shows either a whole album page (dark paper with
prints glued on it, or a light magnetic-album page) or a few loose prints,
lying on a bright green paper background or on the table. For every print
found, the script saves a
perspective-corrected, upright JPG to OUT_DIR named

    {album}-{page:03d}-{n}.jpg

where `album` is the name of the folder holding the shot, `page` is the shot's
position in that folder by capture time, and `n` numbers the prints on the
shot in reading order. Crops that look like blank white paper (album
separator sheets) go to OUT_DIR/_review instead. OUT_DIR/manifest.csv lists
every crop; with --debug, OUT_DIR/_debug gets one overlay per shot showing
what was detected.

Everything runs locally (no network access) and the input files are only
ever opened for reading.
"""

from __future__ import annotations

import argparse
import csv
import io
import math
import os
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

import cv2
import numpy as np
import pillow_heif
from PIL import Image, ImageCms, ImageOps

pillow_heif.register_heif_opener()
pillow_heif.options.DEPTH_IMAGES = False
pillow_heif.options.AUX_IMAGES = False
pillow_heif.options.THUMBNAILS = False

IMAGE_EXTS = {".heic", ".heif", ".jpg", ".jpeg"}
DET_LONG_SIDE = 2000      # detection runs on a copy of the shot this size
TRIM = 0.005              # trimmed from each side of a corrected print
PAPER_STEP = 6            # brightness step (0-255) that stops the album-paper flood fill
JPEG_QUALITY = 95
FACE_LONG_SIDE = 1280     # face detection runs on a copy of the crop this size
DEBUG_LONG_SIDE = 1600
MANIFEST_FIELDS = ["file", "source_shot", "album", "page", "n",
                   "width", "height", "rotation", "flags"]


# --------------------------------------------------------------------------
# Input
# --------------------------------------------------------------------------

def find_shots(in_dir: Path) -> list[Path]:
    shots = []
    for root, dirs, files in os.walk(in_dir):
        dirs[:] = sorted(d for d in dirs if not d.startswith((".", "_")))
        for name in sorted(files):
            if not name.startswith(".") and Path(name).suffix.lower() in IMAGE_EXTS:
                shots.append(Path(root) / name)
    return shots


def capture_time(path: Path) -> float:
    """EXIF DateTimeOriginal (+ sub-seconds) as a sortable number; mtime as fallback."""
    try:
        with Image.open(path) as im:
            exif = im.getexif()
            sub = exif.get_ifd(0x8769)
            stamp = sub.get(36867) or sub.get(36868) or exif.get(306)
            if stamp:
                t = datetime.strptime(str(stamp).strip().rstrip("\x00"), "%Y:%m:%d %H:%M:%S")
                frac = str(sub.get(37521) or sub.get(37522) or "").strip().rstrip("\x00")
                return t.timestamp() + (float("0." + frac) if frac.isdigit() else 0.0)
    except Exception:
        pass
    return path.stat().st_mtime


def load_rgb(path: Path) -> tuple[np.ndarray, bytes | None]:
    """Full-resolution RGB pixels in display orientation, plus the ICC profile."""
    with Image.open(path) as im:
        icc = im.info.get("icc_profile")
        im = ImageOps.exif_transpose(im)
        if im.mode != "RGB":
            im = im.convert("RGB")
        return np.asarray(im), icc


_SRGB_TRANSFORMS: dict[bytes, object] = {}


def to_srgb(rgb: np.ndarray, icc: bytes | None) -> Image.Image:
    """Convert pixels tagged with `icc` (iPhone shots are Display P3) to sRGB."""
    img = Image.fromarray(rgb)
    if not icc:
        return img
    tf = _SRGB_TRANSFORMS.get(icc)
    if tf is None:
        try:
            src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            if "srgb" in ImageCms.getProfileDescription(src).lower():
                tf = False
            else:
                tf = ImageCms.buildTransform(
                    src, ImageCms.createProfile("sRGB"), "RGB", "RGB",
                    renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC)
        except Exception:
            tf = False
        _SRGB_TRANSFORMS[icc] = tf
    return ImageCms.applyTransform(img, tf) if tf else img


# --------------------------------------------------------------------------
# Geometry helpers
# --------------------------------------------------------------------------

def order_corners(pts: np.ndarray) -> np.ndarray:
    """Order 4 points as top-left, top-right, bottom-right, bottom-left."""
    pts = np.asarray(pts, dtype=np.float64).reshape(4, 2)
    c = pts.mean(axis=0)
    ang = np.arctan2(pts[:, 1] - c[1], pts[:, 0] - c[0])
    return pts[np.argsort(ang)]


def poly_area(q: np.ndarray) -> float:
    x, y = q[:, 0], q[:, 1]
    return 0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def quad_aspect(q: np.ndarray) -> float:
    """Long side over short side, each averaged over its two opposite sides."""
    e = [np.linalg.norm(q[(i + 1) % 4] - q[i]) for i in range(4)]
    a, b = e[0] + e[2], e[1] + e[3]
    return float(max(a, b) / max(min(a, b), 1e-9))


def is_convex(q: np.ndarray) -> bool:
    signs = []
    for i in range(4):
        a, b, c = q[i], q[(i + 1) % 4], q[(i + 2) % 4]
        d1, d2 = b - a, c - b
        signs.append(d1[0] * d2[1] - d1[1] * d2[0] > 0)
    return all(signs) or not any(signs)


def intersect(l1, l2):
    (p, u), (q, v) = l1, l2
    den = u[0] * v[1] - u[1] * v[0]
    if abs(den) < 1e-9:
        return None
    t = ((q[0] - p[0]) * v[1] - (q[1] - p[1]) * v[0]) / den
    return p + t * u


def ransac_line(pts: np.ndarray, direction: np.ndarray, rng, tol: float = 2.0):
    """Line through the largest set of nearly collinear points, roughly along `direction`.

    Returns (point, unit direction, inlier mask) or None.
    """
    n = len(pts)
    if n < 8:
        return None
    best_count, best = 0, None
    pairs = rng.integers(0, n, size=(150, 2))
    for i, j in pairs:
        d = pts[j] - pts[i]
        length = np.hypot(*d)
        if length < 10:
            continue
        u = d / length
        if abs(u @ direction) < math.cos(math.radians(8)):
            continue
        dist = np.abs((pts - pts[i]) @ np.array([-u[1], u[0]]))
        inl = dist < tol
        count = int(inl.sum())
        if count > best_count:
            best_count, best = count, inl
    if best is None or best_count < 8:
        return None
    vx, vy, x0, y0 = cv2.fitLine(pts[best].astype(np.float32), cv2.DIST_L2, 0, 0.01, 0.01).ravel()
    return np.array([x0, y0], np.float64), np.array([vx, vy], np.float64), best


def fit_quad(contour: np.ndarray) -> tuple[np.ndarray, float]:
    """Quadrilateral around a print outline, and how well the outline backs it.

    Starts from the minimum-area rectangle, then finds the straightest edge
    along the middle of each side (RANSAC: the line with the most outline
    points within 2 px) and intersects neighbouring lines. This follows mild
    perspective and ignores torn or hidden corners, scraps of paper stuck to
    an edge and the scallops of deckled edges. Of the rectangle and the
    refined quads, the one whose sides the outline follows best wins.
    """
    pts = contour.reshape(-1, 2).astype(np.float64)
    box = order_corners(cv2.boxPoints(cv2.minAreaRect(contour.astype(np.float32))))
    sides = [np.linalg.norm(box[(i + 1) % 4] - box[i]) for i in range(4)]
    short = max(min(sides), 1.0)
    rng = np.random.default_rng(0)
    best, best_support = box, outline_support(contour, box)
    quad = box
    for _ in range(2):
        lines = []
        for i in range(4):
            p, q = quad[i], quad[(i + 1) % 4]
            d = q - p
            length = np.linalg.norm(d)
            if length < 1:
                return best, best_support
            u = d / length
            nrm = np.array([-u[1], u[0]])
            rel = pts - p
            t, s = rel @ u, rel @ nrm
            band = max(6.0, 0.2 * short)
            sel = (t > 0.1 * length) & (t < 0.9 * length) & (np.abs(s) < band)
            fit = ransac_line(pts[sel], u, rng)
            lines.append(fit[:2] if fit is not None else (p, u))
        new = [intersect(lines[i - 1], lines[i]) for i in range(4)]
        if any(c is None for c in new):
            break
        new = order_corners(np.array(new))
        if (not is_convex(new)
                or not 0.6 < poly_area(new) / max(poly_area(box), 1) < 1.2
                or np.abs(new - box).max() > 0.3 * short + 3):
            break
        quad = new
        support = outline_support(contour, new)
        if support >= best_support - 0.02:
            best, best_support = new, support
    return best, best_support


def outline_support(contour: np.ndarray, quad: np.ndarray, tol: float = 3.0) -> float:
    """Share of the quad's sides (corners excluded) with the region's outline within `tol` px."""
    pts = contour.reshape(-1, 2).astype(np.float32)
    samples = []
    for i in range(4):
        a, b = quad[i], quad[(i + 1) % 4]
        n = max(2, int(np.linalg.norm(b - a) / 3))
        samples.append(a + (b - a) * np.linspace(0.1, 0.9, n)[:, None])
    samples = np.concatenate(samples).astype(np.float32)
    canvas_pts = np.round(pts).astype(np.int32)
    x0, y0 = canvas_pts.min(axis=0) - 8
    w, h = canvas_pts.max(axis=0) - (x0, y0) + 9
    canvas = np.zeros((int(h), int(w)), np.uint8)
    canvas[canvas_pts[:, 1] - y0, canvas_pts[:, 0] - x0] = 1
    dist = cv2.distanceTransform(1 - canvas, cv2.DIST_L2, 3)
    sx = np.clip(np.round(samples[:, 0] - x0).astype(int), 0, int(w) - 1)
    sy = np.clip(np.round(samples[:, 1] - y0).astype(int), 0, int(h) - 1)
    return float((dist[sy, sx] <= tol).mean())


# --------------------------------------------------------------------------
# Detection (on the downscaled copy)
# --------------------------------------------------------------------------

@dataclass
class Candidate:
    quad: np.ndarray          # 4x2, detection-scale coordinates, TL TR BR BL
    area: float               # mask pixels
    fill: float               # mask area / quad area
    kind: str                 # "page" (glued on a page) or "loose" (on the green)
    paper: str = ""           # for "page": "dark", "sheet" or "spread" (see prints_on_page)
    support: float = 1.0      # share of the quad's outline backed by the region's edge
    flags: list = field(default_factory=list)
    reject: str = ""


@dataclass
class Detection:
    candidates: list
    bg: np.ndarray            # green background mask
    pages: list               # page masks
    bright: np.ndarray        # "brighter than the page" mask, all pages
    shot_flags: list


def mk(mask: np.ndarray) -> np.ndarray:
    return mask.astype(np.uint8) * 255


def fill_holes(mask: np.ndarray) -> np.ndarray:
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = np.zeros_like(mask)
    cv2.drawContours(out, cnts, -1, 255, thickness=cv2.FILLED)
    return out


def green_background(lab: np.ndarray) -> np.ndarray:
    """Pixels whose chroma points the same way as the dominant bright green.

    Chroma direction survives shadows on the paper, so they stay background;
    greys, blacks, whites and sepia never match.
    """
    L = lab[..., 0].astype(np.float32)
    a = lab[..., 1].astype(np.float32) - 128
    b = lab[..., 2].astype(np.float32) - 128
    seed = (a < -18) & (L > 50)
    if seed.mean() < 0.01:
        return np.zeros(L.shape, bool)
    a0, b0 = float(np.median(a[seed])), float(np.median(b[seed]))
    c0 = math.hypot(a0, b0)
    along = (a * a0 + b * b0) / c0
    across = np.abs(a * b0 - b * a0) / c0
    return (along > 0.35 * c0) & (across < 0.5 * along)


def border_background(lab: np.ndarray, green: np.ndarray) -> np.ndarray:
    """Background that isn't the green paper: the table, or a shadow, at the image border.

    The commonest colour along the image border (green excluded) is taken as
    background wherever it forms large regions touching the border, as long
    as it looks like a table or a shadow (coloured, or dark) and not like a
    document or print that fills the frame (light and nearly grey).
    """
    h, w = green.shape
    none = np.zeros((h, w), bool)
    m = max(4, int(0.015 * min(h, w)))
    band = np.zeros((h, w), bool)
    band[:m], band[-m:], band[:, :m], band[:, -m:] = True, True, True, True
    cand = band & ~green
    if cand.sum() < 0.1 * band.sum():
        return none
    f = cv2.GaussianBlur(lab, (0, 0), 2).astype(np.float32)
    L, a, b = f[..., 0], f[..., 1] - 128, f[..., 2] - 128
    edges = np.arange(-64, 65, 4)
    hist, _, _ = np.histogram2d(a[cand], b[cand], bins=[edges, edges])
    i, j = np.unravel_index(np.argmax(hist), hist.shape)
    a0, b0 = edges[i] + 2.0, edges[j] + 2.0
    dist = np.hypot(a - a0, b - b0)
    near = cand & (dist < 8)
    if near.sum() < 0.05 * band.sum():
        return none
    lo, mid, hi = np.percentile(L[near], [2, 50, 98])
    if math.hypot(a0, b0) < 12 and mid > 80:
        return none
    like = mk((dist < 8) & (L > lo - 15) & (L < hi + 15) & ~green)
    like = cv2.morphologyEx(like, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, labels, st, _ = cv2.connectedComponentsWithStats(like, connectivity=8)
    keep = np.zeros(n, bool)
    for i in set(np.unique(labels[band]).tolist()) - {0}:
        keep[i] = st[i, cv2.CC_STAT_AREA] >= 0.005 * h * w
    out = keep[labels]
    if out.mean() > 0.45:
        return none
    return cv2.morphologyEx(mk(out), cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8)) > 0


def largest_patch_share(mask: np.ndarray, inside: np.ndarray) -> float:
    """Share of `inside` covered by the largest solid patch of `mask` within it."""
    ys, xs = np.nonzero(inside)
    if len(xs) == 0:
        return 0.0
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    m = mk(mask[y0:y1, x0:x1] & (inside[y0:y1, x0:x1] > 0))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
    n, _, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    return float(st[1:, cv2.CC_STAT_AREA].max()) / len(xs) if n > 1 else 0.0


def component_masks(mask: np.ndarray, min_area: float):
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] >= min_area:
            yield labels == i, stats[i]


def largest_contour(mask: np.ndarray):
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    return max(cnts, key=cv2.contourArea) if cnts else None


def measure(mask: np.ndarray, kind: str) -> Candidate | None:
    c = largest_contour(mask)
    if c is None or len(c) < 8:
        return None
    quad, support = fit_quad(c)
    area = float(np.count_nonzero(mask))
    return Candidate(quad=quad, area=area, fill=area / max(poly_area(quad), 1.0), kind=kind,
                     support=support)


def split_necks(mask: np.ndarray, min_area: float) -> list[np.ndarray]:
    """Separate prints joined by a narrow bridge (glare, a fibre, touching corners).

    Erode deeper and deeper (via the distance transform) until the region
    falls apart into several sizeable cores, then give every pixel to its
    nearest core. Only narrow bridges count: a wide connection is more likely
    a print with a bite out of it than two prints.
    """
    dist = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    dmax = float(dist.max())
    for frac in (0.06, 0.1, 0.15, 0.2):
        cores = mk(dist > frac * dmax)
        n, lab, st, _ = cv2.connectedComponentsWithStats(cores, connectivity=8)
        big = [i for i in range(1, n) if st[i, cv2.CC_STAT_AREA] >= 0.15 * min_area]
        if len(big) < 2:
            continue
        core_lab = np.zeros(mask.shape, np.int32)
        for j, i in enumerate(big, 1):
            core_lab[lab == i] = j
        # Label every pixel with its nearest core pixel, then map labels to core ids
        # (at a core pixel the label is its own, so the mapping is read off there).
        _, nearest = cv2.distanceTransformWithLabels(
            mk(core_lab == 0), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
        on_core = core_lab > 0
        ids = np.zeros(int(nearest.max()) + 1, np.int32)
        ids[nearest[on_core]] = core_lab[on_core]
        owner = ids[nearest]
        pieces = [mk((owner == j) & (mask > 0)) for j in range(1, len(big) + 1)]
        return [p for p in pieces if np.count_nonzero(p) >= 0.5 * min_area]
    return [mask]


def trim_spurs(mask: np.ndarray, min_area: float) -> list[np.ndarray]:
    """Cut thin attachments off a print.

    A crease, a strip of tape or a scuff line on the page that the paper
    fill couldn't enter can hang off a print and spoil its outline. An
    opening with a disc about 3% of the print's size removes anything that
    thin; the sizeable parts left are returned.
    """
    r = max(3, int(0.03 * math.sqrt(np.count_nonzero(mask))))
    disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    opened = cv2.morphologyEx(mask, cv2.MORPH_OPEN, disc)
    return [mk(p) for p, _ in component_masks(opened, 0.5 * min_area)]


class Evidence(NamedTuple):
    strong: float    # share of the line on background or along a dark line
    any: float       # ... or along a brightness step
    ends: float      # `any` at the worse of the two end tenths
    on_gap: float    # share on background alone
    run: int         # longest unbroken stretch on background, px (ends left out)
    thin: tuple      # (strong, any, ends) counting hairlines, not wider gaps


def line_support(gap: np.ndarray, L: np.ndarray, a: np.ndarray, b: np.ndarray,
                 paper: np.ndarray | None = None, region: np.ndarray | None = None) -> Evidence:
    """How well the segment a-b follows a boundary between two prints.

    Wherever the segment is outside `region` (the prints being split) counts
    as background. Returns an `Evidence`: the share of the segment that runs
    over background (within 2 px) or along a coherent thin dark line; the
    share that is that or a consistent brightness step across the line; the
    latter share at the worse of its two end tenths; the share over
    background alone; the longest unbroken stretch over background; and the
    first three again counting only hairlines as dark lines. Valley and step
    contrast are averaged over 15 px along the line, so scattered image
    texture doesn't count, only real straight edges do. On a dark page
    (`paper` gives the paper's brightness nearby) a dark line may also be a
    gap up to about 20 px wide, and it only counts if at least a quarter of
    it is as dark as the paper, as a gap between prints is: a wire, a crane
    boom or a row of mortar inside a picture is lighter than the page.
    """
    h, w = gap.shape
    d = b - a
    length = float(np.linalg.norm(d))
    if length < 20:
        return Evidence(0.0, 0.0, 0.0, 0.0, 0, (0.0, 0.0, 0.0))
    u = d / length
    nrm = np.array([-u[1], u[0]])
    t = np.arange(0.0, length, 1.0)
    pts = a[None, :] + t[:, None] * u[None, :]

    def sample(img, off):
        q = np.rint(pts + off * nrm).astype(int)
        return img[np.clip(q[:, 1], 0, h - 1), np.clip(q[:, 0], 0, w - 1)]

    def smooth(x):
        return np.convolve(x, np.ones(15) / 15, mode="same")

    on_gap = np.zeros(len(t), bool)
    for off in range(-2, 3):
        on_gap |= sample(gap, off)
    if region is not None:
        on_gap |= sample(region, 0) == 0
    Lf = L.astype(np.float32)
    centre = np.minimum.reduce([sample(Lf, o) for o in (-1, 0, 1)])

    def valley(offsets):
        return smooth(np.maximum.reduce([np.minimum(sample(Lf, o), sample(Lf, -o)) - centre
                                         for o in offsets]))

    thin = valley((3, 5)) > 25
    # On a dark page the gap can also be a little wider than a hairline.
    hair = valley((3, 5, 8, 12)) > 25 if paper is not None else thin
    if paper is not None and np.percentile(smooth(centre) - smooth(sample(paper, 0)), 25) > 10:
        thin, hair = np.zeros_like(thin), np.zeros_like(hair)
    step = np.abs(smooth(sample(Lf, 3) - sample(Lf, -3))) > 20
    k = max(3, len(t) // 10)

    def shares(dark_line):
        strong = on_gap | dark_line
        either = strong | step
        return (float(strong.mean()), float(either.mean()),
                float(min(either[:k].mean(), either[-k:].mean())))

    # Background right at the ends may only be a wavy or worn edge.
    inner = np.concatenate([[0], on_gap[12:-12] if len(on_gap) > 48 else on_gap, [0]]).astype(np.int8)
    starts, stops = np.flatnonzero(np.diff(inner) == 1), np.flatnonzero(np.diff(inner) == -1)
    run = int((stops - starts).max()) if len(starts) else 0
    return Evidence(*shares(hair), float(on_gap.mean()), run, shares(thin))


def split_on_gap(region: np.ndarray, gap: np.ndarray, valley: np.ndarray, L: np.ndarray,
                 quad: np.ndarray, min_area: float, kind: str, paper: np.ndarray | None = None,
                 wide: np.ndarray | None = None):
    """Cut a region apart along a straight gap between two prints.

    Neighbouring prints can touch at a point or along most of a hairline
    gap, so their masks merge. `gap` marks background showing between prints
    (album paper, or green for loose prints); `valley` marks strong thin
    dark lines (a hairline gap too narrow to show background); `wide`, on a
    dark page, marks gaps a little wider than that, as dark as the paper,
    which the paper fill couldn't get into. A coarse search in the region's
    own rectangle proposes near-straight lines (up to 6 degrees off the
    sides). Checked at full detection resolution, a proposal is accepted if
    at least 90% of it lies on such evidence, or if at least half does (both
    ends included) and the rest follows a sharp brightness step, as where
    one print's edge lies directly against another. A crease or a horizon
    inside a single print has no background along it, so it never
    qualifies. A line that only the wider gaps vouch for must, short of 90%
    evidence, also cross 30 px of background in one stretch. A cut that
    would leave a long thin piece (more than 3:1) also needs background
    along half its length: a line inside a picture tends to run close to one
    side of it. Returns the pieces, one mask per connected print (two or
    more), or None.
    """
    tl, tr, br, bl = quad
    W = max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl))
    H = max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr))
    s = min(1.0, 400.0 / max(W, H, 1.0))
    Wr, Hr = max(int(W * s), 8), max(int(H * s), 8)
    rect = np.float32([[0, 0], [Wr - 1, 0], [Wr - 1, Hr - 1], [0, Hr - 1]])
    M = cv2.getPerspectiveTransform(quad.astype(np.float32), rect)
    Minv = np.linalg.inv(M)
    k = np.ones((3, 3), np.uint8)

    def warped(mask):
        return cv2.dilate(cv2.warpPerspective(cv2.dilate(mk(mask), k), M, (Wr, Hr),
                                              flags=cv2.INTER_NEAREST), k) > 0

    E = warped(gap | valley)
    E_wide = warped(gap | valley | wide) if wide is not None else E
    proposals = []
    for axis in (0, 1):                        # 0: cut across x, 1: cut across y
        A, A_wide = (E, E_wide) if axis == 0 else (E.T, E_wide.T)
        h_, w_ = A.shape
        lo, hi = int(0.2 * w_), int(0.8 * w_)
        if hi <= lo:
            continue
        ys = np.arange(h_)[:, None]
        for deg in range(-6, 7):
            tan = math.tan(math.radians(deg))
            xs = np.round(np.arange(lo, hi)[None, :] + (ys - h_ / 2) * tan).astype(int)
            valid = (xs >= 0) & (xs < w_)
            at = (np.broadcast_to(ys, xs.shape), np.clip(xs, 0, w_ - 1))
            n = np.maximum(valid.sum(axis=0), 1)
            support = (A[at] & valid).sum(axis=0) / n
            support_wide = (A_wide[at] & valid).sum(axis=0) / n
            for j in np.flatnonzero(support_wide >= 0.5):
                x0 = lo + j
                ends = [(x0 + (y - h_ / 2) * tan, float(y)) for y in (0, h_ - 1)]
                if axis == 1:
                    ends = [(y, x) for x, y in ends]
                proposals.append((float(support_wide[j]), ends, bool(support[j] < 0.5)))
    proposals.sort(key=lambda pr: -pr[0])
    # Lines found only by the search for wider gaps get their own budget, so
    # they never crowd out the others.
    picked = [pr for pr in proposals if not pr[2]][:60] + [pr for pr in proposals if pr[2]][:30]
    checked = []
    for _, ends, wide_only in picked:
        a, b = cv2.perspectiveTransform(np.float32([ends]), Minv)[0].astype(np.float64)
        checked.append((line_support(gap, L, a, b, paper, region), a, b, wide_only))
    # The coarse search is a few pixels off at best; slide the ends of the
    # most promising lines across the seam to find where the evidence lies.
    promising = []
    for group in (False, True):
        promising += sorted((c for c in checked if c[3] == group and c[0].any >= 0.7),
                            key=lambda c: -(c[0].strong + c[0].any))[:8]
    for (_, a, b, wide_only) in promising:
        d = (b - a) / max(np.linalg.norm(b - a), 1e-9)
        nrm = np.array([-d[1], d[0]])
        for da in range(-6, 7, 2):
            for db in range(-6, 7, 2):
                if da or db:
                    a2, b2 = a + da * nrm, b + db * nrm
                    checked.append((line_support(gap, L, a2, b2, paper, region), a2, b2, wide_only))

    def passes(strong, any_, worst_end):
        return worst_end >= 0.5 and (strong >= 0.9 or (strong >= 0.5 and any_ >= 0.9))

    # What background and hairlines vouch for is accepted as it stands. A
    # line found by the search for wider gaps, or that needs them to pass,
    # must also cross an unbroken stretch of paper unless it is dark nearly
    # all along: prints that merged leave a notch of paper showing along
    # their seam, while a dark band inside one picture is enclosed by the
    # print's border, and a tear only lets the page show through in specks.
    good = [(e.strong + e.any, e.on_gap, a, b) for e, a, b, wide_only in checked
            if (not wide_only and passes(*e.thin))
            or (passes(e.strong, e.any, e.ends) and (e.strong >= 0.9 or e.run >= 30))]
    good.sort(key=lambda g: -g[0])
    yy, xx = np.nonzero(region)
    for _, on_gap, p, q in good[:3]:
        v = q - p
        side = (xx - p[0]) * v[1] - (yy - p[1]) * v[0] > 0
        pieces, ok = [], True
        for sel in (side, ~side):
            part = np.zeros_like(region)
            part[yy[sel], xx[sel]] = 255
            part = cv2.morphologyEx(part, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
            # Prints that only touched through the other side fall apart here:
            # each is kept on its own, and crumbs left by the cut are dropped.
            # The main piece must be print-shaped; the others at least
            # roughly (a print the paper fill has bitten into is still kept).
            comps = [mk(c) for c, _ in component_masks(part, 0.5 * min_area)]
            ms = [measure(c, kind) for c in comps]
            ok = bool(ms) and all(m is not None for m in ms)
            if ok:
                main = max(ms, key=lambda m: m.area)
                ok = (main.area >= min_area and main.fill >= 0.75
                      and all(m.fill >= 0.6 and (on_gap >= 0.5 or quad_aspect(m.quad) <= 3) for m in ms))
            if not ok:
                break
            pieces += comps
        if ok:
            return pieces
    return None


def regions_to_candidates(mask: np.ndarray, kind: str, min_area: float,
                          gap: np.ndarray, valley: np.ndarray, L: np.ndarray,
                          paper: np.ndarray | None = None,
                          wide: np.ndarray | None = None) -> list[Candidate]:
    """Turn a binary mask of print-like regions into measured candidates."""
    out = []
    todo = [(mk(comp), [], 0) for comp, _ in component_masks(mask, 0.5 * min_area)]
    while todo:
        comp, flags, depth = todo.pop()
        cand = measure(comp, kind)
        if cand is None:
            continue
        if depth < 4 and cand.area >= 2 * min_area:
            pieces = split_on_gap(comp, gap, valley, L, cand.quad, min_area, kind, paper, wide)
            if pieces is not None:
                todo += [(p, flags + ["split"], depth + 1) for p in pieces]
                continue
        if cand.fill < 0.9 and "split_neck" not in flags:
            pieces = split_necks(comp, min_area)
            if len(pieces) > 1:
                sub = [measure(p, kind) for p in pieces]
                if all(x is not None for x in sub) and min(x.fill for x in sub) > max(cand.fill, 0.8):
                    todo += [(p, flags + ["split", "split_neck"], depth + 1) for p in pieces]
                    continue
        if cand.fill < 0.75 and "trimmed" not in flags:
            pieces = trim_spurs(comp, min_area)
            sub = [measure(p, kind) for p in pieces]
            if pieces and all(x is not None and x.fill >= max(cand.fill + 0.1, 0.75) for x in sub):
                todo += [(p, flags + ["trimmed"], depth + 1) for p in pieces]
                continue
        cand.flags += [f for f in dict.fromkeys(flags) if f not in ("split_neck", "trimmed")]
        out.append(cand)
    return out


def smooth_surface(mask: np.ndarray, values: np.ndarray, degree: int) -> np.ndarray | None:
    """Robust low-order polynomial fit of `values` over the pixels in `mask`.

    Used for the paper's brightness, which drifts across a page with the
    lighting (a lamp makes one end of a black page much lighter than the
    other). Outliers, such as print pixels, are dropped by iterative trimming.
    """
    h, w = mask.shape
    ys, xs = np.nonzero(mask)
    if len(xs) < 30:
        return None
    if len(xs) > 20000:
        pick = np.random.default_rng(0).choice(len(xs), 20000, replace=False)
        ys, xs = ys[pick], xs[pick]

    def design(u, v):
        terms = [np.ones_like(u), u, v]
        if degree >= 2:
            terms += [u * u, u * v, v * v]
        return np.stack(terms, axis=-1)

    A = design(xs / w * 2 - 1.0, ys / h * 2 - 1.0)
    z = values[ys, xs].astype(np.float64)
    keep = np.ones(len(z), bool)
    coef = None
    for _ in range(5):
        if keep.sum() < A.shape[1] * 5:
            break
        coef, *_ = np.linalg.lstsq(A[keep], z[keep], rcond=None)
        r = z - A @ coef
        scale = 1.4826 * float(np.median(np.abs(r[keep])))
        keep = np.abs(r) < max(3.0 * scale, 6.0)
    if coef is None:
        return None
    u = (np.arange(w) / w * 2 - 1.0)[None, :]
    v = (np.arange(h) / h * 2 - 1.0)[:, None]
    u, v = np.broadcast_to(u, (h, w)), np.broadcast_to(v, (h, w))
    return (design(u, v) @ coef).astype(np.float32)


def prints_on_page(lab: np.ndarray, page: np.ndarray, bg: np.ndarray, ring: np.ndarray,
                   paper_kind: str):
    """Mask of everything on an album page that isn't the page paper itself.

    `paper_kind` is "dark" (black or charcoal paper), "sheet" (a light page
    lying on the background, its paper showing along its outline) or
    "spread" (a light album open on the table, filling the frame, its
    outline lined with the cover and shadows).

    The paper is found by region growing from seeds of paper: a flood fill
    that follows the paper's slow brightness drift (lighting, sheen) but
    stops at any step in brightness. It never enters a print, whether the
    print's edge is lighter than the paper (white borders) or darker (glossy
    blacks, film-edge bands), and it does run into gaps between neighbouring
    prints, keeping them apart. The fill may also only visit pixels that
    look like paper: close to the paper's colour, and within 20 levels of
    the paper brightness nearby, so it cannot creep across a soft gradient
    into a dark print. Everything the fill does not reach is print; dark
    areas enclosed by a print are filled in.

    Also returns where background shows (paper or green) and, on a dark
    page, the paper's brightness nearby, both for splitting prints that touch.
    """
    L = lab[..., 0]
    h, w = L.shape
    k3 = np.ones((3, 3), np.uint8)
    nothing = np.zeros((h, w), np.uint8), np.zeros((h, w), bool), None
    # Green inside the page is grass or foliage in a print (or a binder hole),
    # not background: only green outside the page counts as such.
    page_in = cv2.erode(mk(page), k3, iterations=3) > 0
    edge = ring & page_in & ~bg
    if edge.sum() < 50:
        return nothing
    spread = paper_kind == "spread"
    ribbed = np.ones((h, w), bool)
    if spread:
        # These albums have ribbed magnetic pages. A grey closing wider than
        # the ribs flattens them to the paper's own brightness, while a
        # print's darker areas, and so its edges, stay where they are. What
        # the closing filled in tells ribbed paper from the smooth white of a
        # print's border or of a white wall or sky in a picture.
        closed = cv2.morphologyEx(L, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
        smooth = cv2.medianBlur(closed, 5)
        ribbed = cv2.blur(cv2.subtract(closed, L).astype(np.float32), (9, 9)) > 6
    else:
        # A light sheet has a grainy surface; smooth it more.
        smooth = cv2.medianBlur(L, 5 if paper_kind == "sheet" else 3)
    sm = smooth.astype(np.float32)
    ab = cv2.blur(lab[..., 1:].astype(np.float32), (5, 5)) - 128

    # Paper seeds. On a dark page take the darker side (Otsu split) of the
    # outline, which prints may partly cover; on a light sheet its commonest
    # light tone. In an open album the paper often shows only in narrow
    # gaps, so seed from flat (once closed), light, neutral, ribbed areas
    # anywhere on it: the commonest such tone is the paper.
    if spread:
        blur = cv2.GaussianBlur(sm, (0, 0), 2)
        flat = cv2.magnitude(cv2.Sobel(blur, cv2.CV_32F, 1, 0, ksize=3),
                             cv2.Sobel(blur, cv2.CV_32F, 0, 1, ksize=3)) / 8 < 2
        cand = (page_in & ~bg & flat & ribbed & (smooth > 140)
                & (np.hypot(ab[..., 0], ab[..., 1]) < 20))
    elif paper_kind == "sheet":
        cand = edge & (smooth > 140)
    if paper_kind == "dark":
        otsu, _ = cv2.threshold(smooth[edge].reshape(-1, 1), 0, 255,
                                cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        seeds = edge & (smooth <= otsu)
    else:
        if cand.sum() < 50:
            return nothing
        hist = np.convolve(np.bincount(smooth[cand] // 4, minlength=64), np.ones(3), mode="same")
        seeds = cand & (np.abs(sm - (4.0 * int(np.argmax(hist)) + 2)) < 15)
    # The paper's brightness drifts across the page with the lighting: fit a
    # tilted plane through the seeds and keep those close to it.
    plane = smooth_surface(seeds, sm, 1)
    if plane is None:
        return nothing
    seeds &= np.abs(sm - plane) < 15
    if seeds.sum() < 20:
        return nothing
    a0, b0 = np.median(ab[..., 0][seeds]), np.median(ab[..., 1][seeds])
    dist = np.hypot(ab[..., 0] - a0, ab[..., 1] - b0)
    paper_colour = ribbed & (dist < (18 if spread else 12))

    flags = 4 | cv2.FLOODFILL_MASK_ONLY | (255 << 8)

    def grow(allowed, img):
        ff = np.ones((h + 2, w + 2), np.uint8)
        ff[1:-1, 1:-1][page_in & allowed] = 0     # the fill may only visit these
        ys, xs = np.nonzero(seeds & allowed)
        for y, x in zip(ys[::7], xs[::7]):
            if ff[y + 1, x + 1] == 0:
                cv2.floodFill(img, ff, (int(x), int(y)), 0, (PAPER_STEP,), (PAPER_STEP,), flags)
        return ff[1:-1, 1:-1] == 255

    # First pass: follow the paper's sheen and shading, but never across an
    # edge, to learn how bright the paper is in each part of the page.
    blur = cv2.GaussianBlur(sm, (0, 0), 1.5)
    grad = cv2.magnitude(cv2.Sobel(blur, cv2.CV_32F, 1, 0, ksize=3),
                         cv2.Sobel(blur, cv2.CV_32F, 0, 1, ksize=3)) / 8
    soft = np.clip(blur + 0.5, 0, 255).astype(np.uint8)
    paper = grow(paper_colour & (np.abs(sm - plane) < 100) & (grad < 5), soft)
    ref = paper.astype(np.float32)
    num = cv2.boxFilter(sm * ref, -1, (151, 151), normalize=False)
    den = cv2.boxFilter(ref, -1, (151, 151), normalize=False)
    local = np.where(den > 200, num / np.maximum(den, 1.0), plane)
    # Second pass: anything close to the local paper brightness (in an open
    # album, or lighter: the prints' white borders go with the paper, so the
    # pictures come apart even where their borders touch), including the
    # narrow gaps between prints. The paper's grain gets coarser where sheen
    # brightens it, so also fill on the smoothed copy there.
    near = paper_colour & ((sm - local > -20) if spread else (np.abs(sm - local) < 20))
    paper = grow(near, smooth) | grow(near, soft)

    mask = mk(page_in & ~paper)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, k3, iterations=2)
    mask = fill_holes(mask)
    if spread:
        # Patches the fill couldn't reach but that are paper all the same: as
        # light as the paper once closed, its colour, and ribbed. A print,
        # even a washed-out one, is darker, coloured or smooth.
        n, labels, _, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        for i in range(1, n):
            part = labels == i
            if (np.mean(sm[part] - local[part]) > -15 and np.median(dist[part]) < 8
                    and ribbed[part].mean() > 0.5):
                mask[part] = 0
                paper |= part
    return mask, paper | (bg & ~page), (local if paper_kind == "dark" else None)


def detect(det_rgb: np.ndarray) -> Detection:
    h, w = det_rgb.shape[:2]
    img_area = float(h * w)
    lab = cv2.cvtColor(det_rgb, cv2.COLOR_RGB2LAB)
    L = lab[..., 0]
    k3 = np.ones((3, 3), np.uint8)

    green = green_background(lab)
    table = border_background(lab, green)
    bg = green | table
    # Thin dark lines, e.g. a hairline gap between two prints that touch.
    valley = cv2.morphologyEx(L, cv2.MORPH_BLACKHAT, np.ones((9, 9), np.uint8)) > 60
    wide_valley = None
    fg = cv2.morphologyEx(mk(~bg), cv2.MORPH_OPEN, k3)
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))

    min_print = 0.002 * img_area
    candidates: list[Candidate] = []
    pages: list[np.ndarray] = []
    bright_all = np.zeros((h, w), np.uint8)
    shot_flags: list[str] = []
    chroma = np.hypot(lab[..., 1].astype(np.float32) - 128, lab[..., 2].astype(np.float32) - 128)

    for comp, st in component_masks(fill_holes(fg), min_print):
        comp_u8 = mk(comp)
        area = float(st[cv2.CC_STAT_AREA])
        bw, bh = st[cv2.CC_STAT_WIDTH], st[cv2.CC_STAT_HEIGHT]
        k = max(5, int(0.015 * min(bw, bh)))
        inner = cv2.erode(comp_u8, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1)))
        ring = comp & (inner == 0)
        Lr = L[ring]
        dark90 = float((Lr < 90).mean()) if Lr.size else 0.0
        dark130 = float((Lr < 130).mean()) if Lr.size else 0.0
        light = float(((Lr > 140) & (chroma[ring] < 35)).mean()) if Lr.size else 0.0
        # A dark album page shows its paper along most of its outline (glare
        # and prints reaching the edge allowed for on big pages), and so does
        # a big light sheet lying on the background. An album open on the
        # table runs off the frame, its outline lined with the cover and
        # shadows: try reading it as light paper when the dark reading finds
        # hardly any paper. A loose print shows its border or content along
        # its outline.
        big = area > 0.25 * img_area
        frame = np.ones((h, w), bool)
        frame[2:-2, 2:-2] = False
        around = (cv2.dilate(comp_u8, np.ones((31, 31), np.uint8)) > 0) & ~comp
        attempts = []
        if area > 0.06 * img_area and (dark90 > 0.8 or (big and dark130 > 0.6)):
            attempts.append("dark")
        if (big and np.count_nonzero(comp & frame) > 0.1 * np.count_nonzero(frame)
                and around.any() and table[around].mean() > 0.2):
            attempts.append("spread")
        elif big and light > 0.6:
            attempts.append("sheet")
        accepted = False
        for paper_kind in attempts:
            on_page, gap, paper = prints_on_page(lab, comp, bg, ring, paper_kind)
            if paper_kind == "dark" and len(attempts) > 1 and np.count_nonzero(gap & comp) < 0.1 * area:
                continue
            wide = None
            if paper is not None:
                # On a dark page, also gaps a little wider than a hairline: as
                # dark as the paper nearby, between brighter edges.
                if wide_valley is None:
                    wide_valley = cv2.morphologyEx(L, cv2.MORPH_BLACKHAT, np.ones((25, 25), np.uint8)) > 60
                wide = wide_valley & (L <= paper + 20)
            page_cands = regions_to_candidates(on_page, "page", min_print, gap, valley, L, paper, wide)
            for c in page_cands:
                c.paper = paper_kind
            good = [c for c in page_cands if c.area >= min_print and c.fill >= 0.6]
            # A loose print can pass for a page: a large dark one, or one whose
            # white border reads as light page paper around a single "print".
            # If nothing print-like turns up, or (on light paper) only one
            # print filling most of it, treat the component as a loose print.
            if good and not (paper_kind != "dark" and len(good) == 1 and good[0].area > 0.6 * area):
                pages.append(comp)
                bright_all |= on_page
                candidates += page_cands
                accepted = True
                break
        if not accepted:
            candidates += regions_to_candidates(comp_u8, "loose", min_print, bg, valley, L)

    # Judge candidates.
    for c in candidates:
        x, y = c.quad[:, 0], c.quad[:, 1]
        sides = [np.linalg.norm(c.quad[(i + 1) % 4] - c.quad[i]) for i in range(4)]
        short, long_ = min(sides), max(sides)
        at_edge = x.min() < 3 or y.min() < 3 or x.max() > w - 4 or y.max() > h - 4
        near_edge = (x.min() < 0.06 * w or y.min() < 0.06 * h
                     or x.max() > 0.94 * w or y.max() > 0.94 * h)
        inside = np.zeros((h, w), np.uint8)
        cv2.fillPoly(inside, [np.round(c.quad).astype(np.int32)], 1)
        bg_share = float(bg[inside > 0].mean()) if inside.any() else 0.0
        if c.area < min_print or short < 30:
            c.reject = "small"
        elif (c.paper == "dark" and c.area < 3 * min_print) or (
                c.area < 2 * min_print and (bg_share > 0.02 or c.fill < 0.8 or c.support < 0.7)):
            c.reject = "small"        # a torn binder hole, a scrap, a stain
        elif c.fill < 0.6:
            c.reject = "shape"
        elif bg_share > 0.6 or largest_patch_share(green, inside) > 0.45:
            # The green sheet itself, enclosed by an album or lying next to
            # one (with table around it): one solid block of the key colour.
            c.reject = "background"
        elif c.kind == "loose" and ((near_edge and (short < 0.08 * min(h, w) or long_ / short > 4))
                                    or (at_edge and c.fill < 0.75)):
            c.reject = "border"       # a strip of table or shadow along the image edge
        else:
            # Dark patches inside a print don't matter as long as its outline is
            # clean; flag crops whose quad isn't backed by a straight edge.
            if c.fill < 0.75 or c.support < 0.7:
                c.flags.append("irregular")
            if long_ / max(short, 1) > 2.3:
                c.flags.append("strip")
            if at_edge:
                c.flags.append("edge")

    kept = [c for c in candidates if not c.reject]
    # Overlapping quads usually mean a bad split or a print lying on another one.
    for i, a in enumerate(kept):
        for b in kept[i + 1:]:
            inter, _ = cv2.intersectConvexConvex(a.quad.astype(np.float32), b.quad.astype(np.float32))
            if inter > 0.08 * min(poly_area(a.quad), poly_area(b.quad)):
                for c in (a, b):
                    if "overlap" not in c.flags:
                        c.flags.append("overlap")

    # A print-sized patch of page that is neither paper nor a kept print may be
    # a missed print (strips of tape or torn paper along the edges don't count).
    if pages:
        covered = np.zeros((h, w), np.uint8)
        for c in kept:
            cv2.fillPoly(covered, [np.round(c.quad).astype(np.int32)], 255)
        leftover = cv2.morphologyEx(mk((bright_all > 0) & (covered == 0)), cv2.MORPH_OPEN,
                                    np.ones((25, 25), np.uint8))
        if any(True for _ in component_masks(leftover, min_print)):
            shot_flags.append("unassigned_bright_area")

    return Detection(candidates=candidates, bg=bg, pages=pages, bright=bright_all,
                     shot_flags=shot_flags)


def reading_order(cands: list[Candidate]) -> list[Candidate]:
    """Rows top to bottom, then left to right within a row."""
    boxes = [(c, c.quad[:, 1].min(), c.quad[:, 1].max(), c.quad[:, 0].mean()) for c in cands]
    rows: list[list] = []
    for item in sorted(boxes, key=lambda b: (b[1] + b[2]) / 2):
        cy = (item[1] + item[2]) / 2
        for row in rows:
            if row[0] <= cy <= row[1]:
                row[2].append(item)
                break
        else:
            rows.append([item[1], item[2], [item]])
    rows.sort(key=lambda r: r[0])
    return [it[0] for r in rows for it in sorted(r[2], key=lambda b: b[3])]


# --------------------------------------------------------------------------
# Cropping
# --------------------------------------------------------------------------

def warp_print(full: np.ndarray, quad: np.ndarray) -> np.ndarray:
    """Perspective-correct one print from the full-resolution shot, trimmed by TRIM."""
    tl, tr, br, bl = quad
    w = (np.linalg.norm(tr - tl) + np.linalg.norm(br - bl)) / 2
    h = (np.linalg.norm(bl - tl) + np.linalg.norm(br - tr)) / 2
    tx, ty = TRIM * w, TRIM * h
    out_w, out_h = max(1, int(round(w - 2 * tx))), max(1, int(round(h - 2 * ty)))
    H, W = full.shape[:2]
    x0 = max(int(math.floor(quad[:, 0].min())) - 2, 0)
    y0 = max(int(math.floor(quad[:, 1].min())) - 2, 0)
    x1 = min(int(math.ceil(quad[:, 0].max())) + 3, W)
    y1 = min(int(math.ceil(quad[:, 1].max())) + 3, H)
    src = (quad - [x0, y0]).astype(np.float32)
    dst = np.float32([[-tx, -ty], [w - tx, -ty], [w - tx, h - ty], [-tx, h - ty]])
    M = cv2.getPerspectiveTransform(src, dst)
    return cv2.warpPerspective(full[y0:y1, x0:x1], M, (out_w, out_h),
                               flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def looks_like_blank_paper(rgb: np.ndarray) -> bool:
    """Mostly blank white paper (e.g. a handwritten album separator).

    A very bright colour photo (a pool, snow) is just as white overall, but
    some of it is clearly coloured.
    """
    small = cv2.resize(rgb, (300, 300), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV)
    v, s = hsv[..., 2].astype(np.float32), hsv[..., 1]
    paper = float(np.percentile(v, 75))
    if paper < 150 or np.percentile(s, 95) >= 80:
        return False
    blank = ((v > 0.8 * paper) & (s < 60)).mean()
    ink = (v < 0.55 * paper).mean()
    return blank > 0.85 and ink < 0.05


# --------------------------------------------------------------------------
# Orientation from faces
# --------------------------------------------------------------------------

class VisionFaces:
    """Apple's on-device Vision face detector (macOS)."""
    name = "Apple Vision"

    def __init__(self):
        import Foundation  # noqa: F401  (pyobjc)
        import objc
        import Vision
        self.Foundation, self.objc, self.Vision = Foundation, objc, Vision

    def score(self, rgb: np.ndarray) -> float:
        ok, buf = cv2.imencode(".jpg", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR),
                               [cv2.IMWRITE_JPEG_QUALITY, 92])
        total = 0.0
        with self.objc.autorelease_pool():
            data = self.Foundation.NSData.dataWithBytes_length_(buf.tobytes(), buf.size)
            handler = self.Vision.VNImageRequestHandler.alloc().initWithData_options_(data, None)
            req = self.Vision.VNDetectFaceRectanglesRequest.alloc().init()
            ok, _ = handler.performRequests_error_([req], None)
            for obs in (req.results() or []) if ok else []:
                roll = obs.roll()
                roll = abs(float(roll)) if roll is not None else 0.0
                conf = float(obs.confidence())
                # Vision also finds sideways faces and reports their roll; only
                # faces that are upright in this orientation count.
                if roll <= math.radians(45) and conf >= 0.5:
                    total += conf
        return total


class HaarFaces:
    """OpenCV's bundled frontal-face cascade (fallback off macOS)."""
    name = "OpenCV Haar cascade"

    def __init__(self):
        path = os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml")
        self.cc = cv2.CascadeClassifier(path)
        if self.cc.empty():
            raise RuntimeError("Haar cascade not found")

    def score(self, rgb: np.ndarray) -> float:
        gray = cv2.equalizeHist(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY))
        side = min(gray.shape)
        _, _, weights = self.cc.detectMultiScale3(
            gray, scaleFactor=1.08, minNeighbors=6, minSize=(max(20, side // 40),) * 2,
            outputRejectLevels=True)
        return float(sum(w for w in np.ravel(weights) if w > 2.0)) / 4.0


_FACES = None


def face_detector():
    global _FACES
    if _FACES is None:
        try:
            _FACES = VisionFaces()
        except Exception:
            _FACES = HaarFaces()
    return _FACES


def choose_rotation(rgb: np.ndarray) -> tuple[int, list[str], list[float]]:
    """Clockwise rotation (0/90/180/270) that makes the faces upright."""
    h, w = rgb.shape[:2]
    s = min(1.0, FACE_LONG_SIDE / max(h, w))
    small = cv2.resize(rgb, (max(1, round(w * s)), max(1, round(h * s))),
                       interpolation=cv2.INTER_AREA) if s < 1 else rgb
    det = face_detector()
    scores = [det.score(np.ascontiguousarray(np.rot90(small, -k))) for k in range(4)]
    best = int(np.argmax(scores))
    if scores[best] < 0.5:
        return 0, ["no_faces"], scores
    flags = []
    if sorted(scores)[-2] > 0.6 * scores[best]:
        flags.append("rotation_uncertain")
    return 90 * best, flags, scores


# --------------------------------------------------------------------------
# Per-shot processing (runs in worker processes)
# --------------------------------------------------------------------------

def _init_worker():
    cv2.setNumThreads(1)


def draw_debug(det_rgb, detection, kept, results, title, path):
    vis = cv2.cvtColor(det_rgb, cv2.COLOR_RGB2BGR)
    tint = vis.copy()
    for pm in detection.pages:
        tint[pm] = (255, 90, 0)
    tint[detection.bright > 0] = (0, 215, 255)
    tint[detection.bg] = (80, 80, 80)
    vis = cv2.addWeighted(tint, 0.3, vis, 0.7, 0)
    for c in detection.candidates:
        if c.reject:
            cv2.polylines(vis, [np.round(c.quad).astype(np.int32)], True, (0, 140, 255), 2)
            cx, cy = c.quad.mean(axis=0).astype(int)
            cv2.putText(vis, c.reject, (cx - 20, cy), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 140, 255), 2)
    for c, res in zip(kept, results):
        bad = [f for f in res["flags"] if f not in ("split",)]
        color = (0, 0, 255) if bad else (0, 220, 0)
        q = np.round(c.quad).astype(np.int32)
        cv2.polylines(vis, [q], True, color, 4)
        cv2.circle(vis, tuple(q[0]), 8, color, -1)  # top-left corner of the crop
        label = f"{res['n']} r{res['rotation']}" + (" " + ",".join(bad) if bad else "")
        cx, cy = c.quad.mean(axis=0).astype(int)
        for col, th in (((0, 0, 0), 6), ((255, 255, 255), 2)):
            cv2.putText(vis, label, (cx - 60, cy), cv2.FONT_HERSHEY_SIMPLEX, 0.9, col, th)
    for col, th in (((0, 0, 0), 6), ((255, 255, 255), 2)):
        cv2.putText(vis, title, (15, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.1, col, th)
    s = DEBUG_LONG_SIDE / max(vis.shape[:2])
    if s < 1:
        vis = cv2.resize(vis, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(path), vis, [cv2.IMWRITE_JPEG_QUALITY, 82])


def process_shot(job: dict) -> dict:
    path, album, page = Path(job["path"]), job["album"], job["page"]
    out_dir, debug = Path(job["out_dir"]), job["debug"]
    stem = f"{album}-{page:03d}"
    info = {"shot": job["rel"], "album": album, "page": page, "crops": [],
            "shot_flags": [], "kind": "", "error": ""}
    try:
        full, icc = load_rgb(path)
        H, W = full.shape[:2]
        s = min(1.0, DET_LONG_SIDE / max(H, W))
        det_w, det_h = round(W * s), round(H * s)
        det = cv2.resize(full, (det_w, det_h), interpolation=cv2.INTER_AREA)
        sx, sy = W / det_w, H / det_h

        detection = detect(det)
        kept = reading_order([c for c in detection.candidates if not c.reject])
        kinds = sorted({c.kind for c in kept})
        info["kind"] = "+".join(kinds) if kinds else ("page" if detection.pages else "none")
        info["shot_flags"] = list(detection.shot_flags)
        if not kept:
            info["shot_flags"].append("no_prints")
        elif len(kept) > (10 if detection.pages else 6):
            info["shot_flags"].append("many_prints")

        results = []
        for n, c in enumerate(kept, 1):
            quad_full = (c.quad + 0.5) * [sx, sy] - 0.5
            crop = np.asarray(to_srgb(warp_print(full, quad_full), icc))
            flags = list(c.flags)
            rotation = 0
            if looks_like_blank_paper(crop):
                flags.append("separator")
                rel = Path("_review") / f"{stem}-{n}.jpg"
            else:
                rotation, rflags, _ = choose_rotation(crop)
                flags += rflags
                if rotation:
                    crop = np.ascontiguousarray(np.rot90(crop, -rotation // 90))
                rel = Path(f"{stem}-{n}.jpg")
            dest = out_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            # A fresh image carries no EXIF/GPS/ICC; the pixels are already sRGB.
            Image.fromarray(crop).save(dest, "JPEG", quality=JPEG_QUALITY,
                                       subsampling=0, optimize=True)
            res = {"file": rel.as_posix(), "source_shot": job["rel"], "album": album,
                   "page": page, "n": n, "width": crop.shape[1], "height": crop.shape[0],
                   "rotation": rotation, "flags": flags}
            results.append(res)
        info["crops"] = results
        if debug:
            dbg = out_dir / "_debug"
            dbg.mkdir(parents=True, exist_ok=True)
            title = f"{stem}  {job['rel']}  {len(kept)} print(s)"
            if info["shot_flags"]:
                title += "  [" + ",".join(info["shot_flags"]) + "]"
            draw_debug(det, detection, kept, results, title, dbg / f"{stem}.jpg")
        info["detector"] = face_detector().name if any(
            "separator" not in r["flags"] for r in results) else ""
    except Exception as exc:  # keep going; report at the end
        info["error"] = f"{type(exc).__name__}: {exc}"
        traceback.print_exc()
    return info


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def remove_previous_outputs(out_dir: Path) -> None:
    """Delete crops listed in a previous manifest so stale files don't linger."""
    manifest = out_dir / "manifest.csv"
    if not manifest.exists():
        return
    root = out_dir.resolve()
    with open(manifest, newline="") as fh:
        for row in csv.DictReader(fh):
            f = (out_dir / row.get("file", "")).resolve()
            if f.suffix.lower() == ".jpg" and root in f.parents and f.is_file():
                f.unlink()
    for f in (out_dir / "_debug").glob("*.jpg"):
        f.unlink()


def flag_large_crops(results: list[dict]) -> None:
    """Flag crops far bigger than the album's typical print.

    Prints that touch without a visible seam stay together as one crop,
    which then looks like a clean rectangle; its size gives it away.
    """
    sizes: dict[str, list[int]] = {}
    for r in results:
        for c in r["crops"]:
            if "separator" not in c["flags"]:
                sizes.setdefault(r["album"], []).append(c["width"] * c["height"])
    for r in results:
        album = sizes.get(r["album"], [])
        if len(album) < 10:
            continue
        typical = float(np.median(album))
        for c in r["crops"]:
            if "separator" not in c["flags"] and c["width"] * c["height"] > 2.5 * typical:
                c["flags"].append("large")


def summarize(results: list[dict], elapsed: float, out_dir: Path) -> str:
    lines = []
    ok = [r for r in results if not r["error"]]
    crops = [c for r in ok for c in r["crops"]]
    prints = [c for c in crops if "separator" not in c["flags"]]
    albums = sorted({r["album"] for r in results})
    detectors = sorted({r.get("detector") for r in ok if r.get("detector")})
    lines.append(f"Shots processed: {len(ok)} of {len(results)} in {elapsed:.0f}s"
                 f" (face detector: {', '.join(detectors) or 'n/a'})")
    lines.append(f"Prints saved: {len(prints)}   separators to _review: {len(crops) - len(prints)}")
    lines.append("")
    lines.append(f"{'album':8s}{'shots':>7s}{'prints':>8s}{'pages':>7s}{'loose':>7s}")
    for a in albums:
        rs = [r for r in ok if r["album"] == a]
        n_pr = sum(1 for r in rs for c in r["crops"] if "separator" not in c["flags"])
        n_pg = sum(1 for r in rs if "page" in r["kind"])
        n_lo = sum(1 for r in rs if r["kind"] == "loose")
        lines.append(f"{a:8s}{len(rs):7d}{n_pr:8d}{n_pg:7d}{n_lo:7d}")

    def shot_name(r):
        return f"{r['album']}-{r['page']:03d} ({r['shot']})"

    zero = [r for r in ok if not r["crops"]]
    lines.append("")
    lines.append(f"Shots with 0 prints: {len(zero)}")
    for r in zero:
        lines.append(f"  {shot_name(r)}")

    noteworthy = {"irregular", "overlap", "edge", "strip", "large"}
    sus = []
    for r in ok:
        if not r["crops"]:
            continue
        reasons = [f for f in r["shot_flags"]]
        for c in r["crops"]:
            for f in c["flags"]:
                if f in noteworthy:
                    reasons.append(f"#{c['n']} {f}")
        if reasons:
            sus.append((r, reasons))
    lines.append(f"Shots with suspicious detections: {len(sus)}")
    for r, reasons in sus:
        lines.append(f"  {shot_name(r)}: {', '.join(reasons)}")

    seps = [c for c in crops if "separator" in c["flags"]]
    lines.append(f"Separators / blank paper (in _review): {len(seps)}")
    for c in seps:
        lines.append(f"  {c['file']}  from {c['source_shot']}")

    nof = [c for c in prints if "no_faces" in c["flags"]]
    unc = [c for c in prints if "rotation_uncertain" in c["flags"]]
    rot = [c for c in prints if c["rotation"]]
    lines.append(f"Crops rotated by face detection: {len(rot)}")
    lines.append(f"Crops flagged for orientation: {len(nof) + len(unc)}"
                 f" ({len(nof)} no faces, left as is; {len(unc)} uncertain)")
    for tag, group in (("no_faces", nof), ("rotation_uncertain", unc)):
        if group:
            lines.append(f"  {tag}: " + ", ".join(Path(c["file"]).stem for c in group))

    errs = [r for r in results if r["error"]]
    if errs:
        lines.append(f"Errors: {len(errs)}")
        for r in errs:
            lines.append(f"  {r['shot']}: {r['error']}")
    lines.append("")
    lines.append(f"Manifest: {out_dir / 'manifest.csv'}")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("in_dir", type=Path, help="folder of shots (one subfolder per album)")
    ap.add_argument("out_dir", type=Path, help="where crops and manifest.csv are written")
    ap.add_argument("--debug", action="store_true", help="save an overlay per shot in OUT_DIR/_debug")
    args = ap.parse_args(argv)

    in_dir = args.in_dir.expanduser().resolve()
    out_dir = args.out_dir.expanduser().resolve()
    if not in_dir.is_dir():
        ap.error(f"{in_dir} is not a folder")
    if out_dir == in_dir or in_dir in out_dir.parents:
        ap.error("OUT_DIR must not be inside IN_DIR (the originals are never written to)")

    shots = find_shots(in_dir)
    if not shots:
        ap.error(f"no .heic/.jpg files under {in_dir}")

    # Pages are numbered by capture time within each album (= parent folder).
    by_album: dict[str, list[tuple[float, str, Path]]] = {}
    for p in shots:
        by_album.setdefault(p.parent.name, []).append((capture_time(p), p.name, p))
    jobs = []
    for album, items in sorted(by_album.items()):
        for page, (_, _, p) in enumerate(sorted(items), 1):
            jobs.append({"path": str(p), "rel": p.relative_to(in_dir).as_posix(),
                         "album": album, "page": page, "out_dir": str(out_dir),
                         "debug": args.debug})

    out_dir.mkdir(parents=True, exist_ok=True)
    remove_previous_outputs(out_dir)

    workers = os.cpu_count() or 1
    print(f"{len(jobs)} shots in {len(by_album)} album(s); using {workers} processes", flush=True)
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker) as pool:
        futures = [pool.submit(process_shot, j) for j in jobs]
        for i, fut in enumerate(as_completed(futures), 1):
            r = fut.result()
            results.append(r)
            note = r["error"] or f"{len(r['crops'])} crop(s), {r['kind']}"
            print(f"[{i:3d}/{len(jobs)}] {r['album']}-{r['page']:03d} {r['shot']}: {note}", flush=True)

    results.sort(key=lambda r: (r["album"], r["page"]))
    flag_large_crops(results)
    with open(out_dir / "manifest.csv", "w", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=MANIFEST_FIELDS)
        wr.writeheader()
        for r in results:
            for c in r["crops"]:
                wr.writerow({**c, "flags": ";".join(c["flags"])})

    summary = summarize(results, time.time() - t0, out_dir)
    (out_dir / "summary.txt").write_text(summary + "\n")
    print()
    print(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
