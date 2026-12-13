#!/usr/bin/env python3
"""Crop photos to 16:9 around the faces, ready for an image-to-video tool.

    python crop_16x9.py JOBS.csv [--debug DIR] [--only NAME ...]

JOBS.csv has one row per photo:

| Column  | Meaning |
| ---     | --- |
| `src`   | the photo to crop (only ever read) |
| `dest`  | the JPG to write |
| `avoid` | optional: areas to keep out of the frame, such as a handwritten date or a stamp, as `left,top,right,bottom` fractions of the photo; several separated by `;` |
| `box`   | optional: a fixed frame instead of the automatic one (same format); it is widened or narrowed to 16:9 around its centre |
| `zoom`  | optional: above 1 frames tighter, below 1 looser (default 1) |
| `faces` | optional: how many of the largest faces must be whole in the frame (default: every face at least 40% the height of the largest one) |

The frame:

- keeps every main face whole, with room above the hair and below the chin;
- stays inside the picture: white print borders and dark edges are found and
  left out, and so are the `avoid` areas;
- is centred on the faces, a little above the middle, and avoids cutting
  through the other faces;
- is never upscaled unless it is narrower than 1280 px; then it is resized to
  1280x720 (Lanczos).

A row that can't be framed without cutting a main face is reported and
skipped. Faces, and where the hair ends above them, are found with Apple's
on-device Vision framework on macOS (face rectangles and person segmentation);
elsewhere OpenCV's Haar cascade and a typical head size are used. Rows run in parallel on all cores; there
are no network calls, and the source photos are never written to.
"""
from __future__ import annotations

import argparse
import csv
import math
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageOps

ASPECT = 16 / 9
MIN_W, MIN_H = 1280, 720
MAIN_FACE = 0.40          # faces at least this share of the largest face's height must fit
AIR = 0.10                # least free room kept above the top of each head, in face heights
CHIN = 0.20               # room kept below each face box (the chin), in face heights
SIDE = 0.35               # room kept on each side of each face box, in face widths
FILL = 0.62               # the heads' block fills about this share of the frame height


# ---------------------------------------------------------------- faces

def vision_faces(rgb: np.ndarray) -> list[tuple[float, float, float, float]]:
    import Foundation
    import objc
    import Vision
    h, w = rgb.shape[:2]
    ok, buf = cv2.imencode(".jpg", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR),
                           [cv2.IMWRITE_JPEG_QUALITY, 95])
    boxes = []
    with objc.autorelease_pool():
        data = Foundation.NSData.dataWithBytes_length_(buf.tobytes(), buf.size)
        handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(data, None)
        req = Vision.VNDetectFaceRectanglesRequest.alloc().init()
        ok, _ = handler.performRequests_error_([req], None)
        for obs in (req.results() or []) if ok else []:
            if float(obs.confidence()) < 0.5:
                continue
            bb = obs.boundingBox()           # normalised, origin at the bottom left
            x, y = bb.origin.x, bb.origin.y
            bw, bh = bb.size.width, bb.size.height
            boxes.append((x * w, (1 - y - bh) * h, (x + bw) * w, (1 - y) * h))
    return boxes


def haar_faces(rgb: np.ndarray) -> list[tuple[float, float, float, float]]:
    cc = cv2.CascadeClassifier(os.path.join(cv2.data.haarcascades,
                                            "haarcascade_frontalface_default.xml"))
    gray = cv2.equalizeHist(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY))
    side = min(gray.shape)
    found = cc.detectMultiScale(gray, scaleFactor=1.08, minNeighbors=6,
                                minSize=(max(20, side // 40),) * 2)
    return [(x, y, x + w, y + h) for x, y, w, h in found]


def find_faces(rgb: np.ndarray) -> list[tuple[float, float, float, float]]:
    try:
        return vision_faces(rgb)
    except ImportError:
        return haar_faces(rgb)


def person_mask(rgb: np.ndarray) -> np.ndarray | None:
    """Apple Vision's person segmentation (hair included), 0..1 at the photo's size."""
    try:
        import Foundation
        import objc
        import Quartz
        import Vision
        make = Vision.VNGeneratePersonSegmentationRequest
    except (ImportError, AttributeError):
        return None
    h, w = rgb.shape[:2]
    ok, buf = cv2.imencode(".jpg", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR),
                           [cv2.IMWRITE_JPEG_QUALITY, 95])
    with objc.autorelease_pool():
        data = Foundation.NSData.dataWithBytes_length_(buf.tobytes(), buf.size)
        handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(data, None)
        req = make.alloc().initWithCompletionHandler_(None)
        req.setQualityLevel_(Vision.VNGeneratePersonSegmentationRequestQualityLevelAccurate)
        req.setOutputPixelFormat_(0x4C303038)            # one 8-bit channel ('L008')
        ok, _ = handler.performRequests_error_([req], None)
        if not ok or not req.results():
            return None
        pb = req.results()[0].pixelBuffer()
        Quartz.CVPixelBufferLockBaseAddress(pb, 1)       # read only
        try:
            mw, mh = Quartz.CVPixelBufferGetWidth(pb), Quartz.CVPixelBufferGetHeight(pb)
            row = Quartz.CVPixelBufferGetBytesPerRow(pb)
            raw = Quartz.CVPixelBufferGetBaseAddress(pb).as_buffer(row * mh)
            mask = np.frombuffer(raw, np.uint8).reshape(mh, row)[:, :mw].copy()
        finally:
            Quartz.CVPixelBufferUnlockBaseAddress(pb, 1)
    # the mask covers the whole photo, at its own resolution and aspect
    return cv2.resize(mask, (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float32) / 255


def head_top(face, mask) -> float:
    """Where the hair ends above a face box: followed up the person mask when
    it shows a clear end, otherwise a typical head."""
    x1, y1, x2, y2 = face
    fw, fh = x2 - x1, y2 - y1
    typical = y1 - 0.65 * fh
    if mask is None:
        return typical
    a, b = int(x1 + 0.2 * fw), max(int(x1 + 0.2 * fw) + 1, int(x2 - 0.2 * fw))
    if mask[int(y1):int(y2), a:b].mean() < 0.3:        # the mask missed this person
        return typical
    # just above the brow the mask should be about one head wide; much wider
    # means it runs into people or things behind
    level = int(y1 - 0.4 * fh)
    centre = int((x1 + x2) / 2)
    if 0 <= level < mask.shape[0] and 0 <= centre < mask.shape[1] and mask[level, centre] >= 0.5:
        row = mask[level] >= 0.5
        left = centre
        while left > 0 and row[left - 1]:
            left -= 1
        right = centre
        while right < len(row) - 1 and row[right + 1]:
            right += 1
        if right - left > 1.8 * fw:
            return typical
    highest = y1 - 1.4 * fh                             # more than this: merged with something
    y = int(y1 + 0.25 * fh)
    while y > highest and y > 0 and mask[y - 1, a:b].mean() >= 0.25:
        y -= 1
    if y <= highest:
        return typical
    if y <= 0:
        return 0.0                                      # the hair runs off the photo
    return min(y - 0.05 * fh, y1 - 0.30 * fh)


# ---------------------------------------------------------------- picture area

def edge_run(profile: np.ndarray, limit: float, need: float, gap: float) -> int:
    """How many lines from the start of `profile` belong to a border: lines at
    least `need` border-like, with breaks up to `gap` of the length (writing)."""
    n = len(profile)
    gap_px = max(2, int(gap * n))
    last = -1
    for i in range(int(n * limit)):
        if profile[i] >= need:
            last = i
        elif i - last > gap_px:
            break
    return last + 1


def picture_area(rgb: np.ndarray) -> tuple[int, int, int, int]:
    """The part of the photo inside its white print border or dark edges."""
    h, w = rgb.shape[:2]
    scale = min(1.0, 1000 / max(h, w))
    small = cv2.resize(rgb, (max(1, round(w * scale)), max(1, round(h * scale))),
                       interpolation=cv2.INTER_AREA).astype(np.float32)
    v = small.max(axis=2)
    s = (v - small.min(axis=2)) / np.maximum(v, 1)
    paper = (v >= 180) & (s <= 0.22)
    dark = v <= 45
    sh, sw = v.shape
    rows = slice(int(sh * 0.03), int(sh * 0.97))
    cols = slice(int(sw * 0.03), int(sw * 0.97))

    def side(paper_profile, dark_profile):
        return max(edge_run(paper_profile, 0.10, 0.85, 0.04),
                   edge_run(dark_profile, 0.04, 0.85, 0.01))

    top = side(paper[:, cols].mean(1), dark[:, cols].mean(1))
    bottom = side(paper[::-1, cols].mean(1), dark[::-1, cols].mean(1))
    left = side(paper[rows, :].mean(0), dark[rows, :].mean(0))
    right = side(paper[rows, ::-1].mean(0), dark[rows, ::-1].mean(0))
    inset_x, inset_y = 0.003 * w, 0.003 * h
    return (int(math.ceil(left / scale + inset_x)), int(math.ceil(top / scale + inset_y)),
            int(math.floor(w - right / scale - inset_x)), int(math.floor(h - bottom / scale - inset_y)))


# ---------------------------------------------------------------- framing

def parse_rects(text: str, w: int, h: int) -> list[tuple[float, float, float, float]]:
    rects = []
    for part in (text or "").split(";"):
        part = part.strip()
        if not part:
            continue
        x1, y1, x2, y2 = (float(v) for v in part.split(","))
        rects.append((x1 * w, y1 * h, x2 * w, y2 * h))
    return rects


def overlaps(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def cuts(frame, box) -> bool:
    """True if the frame's edge runs through the box (partly in, partly out)."""
    inside = frame[0] <= box[0] and frame[1] <= box[1] and box[2] <= frame[2] and box[3] <= frame[3]
    return overlaps(frame, box) and not inside


def head_box(f, top):
    fw, fh = f[2] - f[0], f[3] - f[1]
    return (f[0] - SIDE * fw, top - AIR * fh, f[2] + SIDE * fw, f[3] + CHIN * fh)


def choose_frame(area, faces, tops, n_main, avoid, zoom):
    """Best 16:9 frame inside `area` that holds the main faces, or None."""
    order = sorted(faces, key=lambda f: f[3] - f[1], reverse=True)
    if n_main:
        main = order[:n_main]
    else:
        tallest = order[0][3] - order[0][1]
        main = [f for f in order if f[3] - f[1] >= MAIN_FACE * tallest]
    others = [f for f in faces if f not in main]
    heads = [head_box(f, tops[faces.index(f)]) for f in main]
    need = (min(b[0] for b in heads), min(b[1] for b in heads),
            max(b[2] for b in heads), max(b[3] for b in heads))
    need_w, need_h = need[2] - need[0], need[3] - need[1]
    ax1, ay1, ax2, ay2 = area
    h_max = min(ay2 - ay1, (ax2 - ax1) / ASPECT)
    h_min = max(need_h, need_w / ASPECT)
    if h_min > h_max:
        return None, main, need
    ideal = max(need_h / FILL, need_w / 0.80 / ASPECT) / zoom
    ideal = max(ideal, min(MIN_H, h_max))             # don't upscale if the photo allows
    ideal = min(max(ideal, h_min), h_max)
    cx = (need[0] + need[2]) / 2
    best, best_score = None, math.inf
    sizes = set(np.geomspace(h_min, h_max, 40).tolist()) | {ideal}
    for fh in sorted(sizes):
        fw = fh * ASPECT
        x_lo, x_hi = max(ax1, need[2] - fw), min(ax2 - fw, need[0])
        y_lo, y_hi = max(ay1, need[3] - fh), min(ay2 - fh, need[1])
        if x_lo > x_hi + 1e-6 or y_lo > y_hi + 1e-6:
            continue
        top_ideal = need[1] - 0.20 * (fh - need_h)
        xs = set(np.linspace(x_lo, x_hi, 25).tolist()) | {min(max(cx - fw / 2, x_lo), x_hi)}
        ys = set(np.linspace(y_lo, y_hi, 25).tolist()) | {min(max(top_ideal, y_lo), y_hi)}
        for x in xs:
            for y in ys:
                frame = (x, y, x + fw, y + fh)
                if any(overlaps(frame, r) for r in avoid):
                    continue
                score = (3 * abs(math.log(fh / ideal))
                         + 2 * abs(x + fw / 2 - cx) / fw
                         + 2 * abs(y - top_ideal) / fh
                         + 0.6 * sum(cuts(frame, f) for f in others))
                if score < best_score:
                    best, best_score = frame, score
    return best, main, need


def fixed_frame(box, w, h):
    """A given box, made 16:9 around its centre and kept inside the photo."""
    x1, y1, x2, y2 = box
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    bw, bh = x2 - x1, y2 - y1
    if bw / bh > ASPECT:
        bh = bw / ASPECT
    else:
        bw = bh * ASPECT
    scale = min(1.0, w / bw, h / bh)
    bw, bh = bw * scale, bh * scale
    x = min(max(cx - bw / 2, 0), w - bw)
    y = min(max(cy - bh / 2, 0), h - bh)
    return (x, y, x + bw, y + bh)


# ---------------------------------------------------------------- one job

def run_job(job: dict) -> dict:
    src, dest = Path(job["src"]).expanduser(), Path(job["dest"]).expanduser()
    out = {"dest": str(dest), "ok": False, "notes": []}
    with Image.open(src) as im:
        icc = im.info.get("icc_profile")
        img = ImageOps.exif_transpose(im).convert("RGB")
    rgb = np.asarray(img)
    h, w = rgb.shape[:2]
    faces = find_faces(rgb)
    mask = person_mask(rgb) if faces else None
    tops = [head_top(f, mask) for f in faces]
    area = picture_area(rgb)
    avoid = parse_rects(job.get("avoid", ""), w, h)
    zoom = float(job.get("zoom") or 1)
    n_main = int(job["faces"]) if (job.get("faces") or "").strip() else 0
    main, need = [], None
    if (job.get("box") or "").strip():
        frame = fixed_frame(parse_rects(job["box"], w, h)[0], w, h)
        out["notes"].append("fixed frame")
        if faces:
            _, main, need = choose_frame(area, faces, tops, n_main, [], zoom)
            if not all(frame[0] <= f[0] and frame[1] <= f[1] and f[2] <= frame[2] and f[3] <= frame[3]
                       for f in main):
                out["notes"].append("WARNING: a main face is not whole in the fixed frame")
    elif not faces:
        out["notes"].append("no faces found: give a box")
        frame = None
    else:
        frame, main, need = choose_frame(area, faces, tops, n_main, avoid, zoom)
        if frame is None:
            out["notes"].append("can't hold every main face at 16:9 inside the picture")
    out.update(faces=len(faces), main=len(main), size=f"{w}x{h}", area=area)

    if job.get("debug"):
        draw_debug(img, area, faces, tops, main, need, avoid, frame, Path(job["debug"]) / (dest.stem + ".jpg"))
    if frame is None:
        return out

    fw = int((frame[2] - frame[0]) // 16 * 16)
    fh = fw * 9 // 16
    cx, cy = (frame[0] + frame[2]) / 2, (frame[1] + frame[3]) / 2
    x = int(round(min(max(cx - fw / 2, 0), w - fw)))
    y = int(round(min(max(cy - fh / 2, 0), h - fh)))
    crop = img.crop((x, y, x + fw, y + fh))
    if fw < MIN_W:
        crop = crop.resize((MIN_W, MIN_H), Image.LANCZOS)
        out["notes"].append(f"upscaled from {fw}x{fh}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    kw = {"quality": 95, "subsampling": 0}
    if icc:
        kw["icc_profile"] = icc
    crop.save(dest, "JPEG", **kw)
    out.update(ok=True, frame=(x, y, x + fw, y + fh), out_size=f"{crop.width}x{crop.height}")
    return out


def draw_debug(img, area, faces, tops, main, need, avoid, frame, path: Path):
    scale = min(1.0, 1400 / max(img.size))
    im = img.resize((round(img.width * scale), round(img.height * scale)))
    d = ImageDraw.Draw(im)
    s = lambda r: [v * scale for v in r]   # noqa: E731
    d.rectangle(s(area), outline=(40, 120, 255), width=3)
    for r in avoid:
        d.rectangle(s(r), outline=(255, 40, 40), width=3)
    for f, top in zip(faces, tops):
        d.rectangle(s(f), outline=(0, 220, 0) if f in main else (160, 160, 160), width=3)
        d.line(s((f[0], top, f[2], top)), fill=(0, 230, 255), width=3)
    if need:
        d.rectangle(s(need), outline=(255, 210, 0), width=2)
    if frame:
        d.rectangle(s(frame), outline=(255, 255, 255), width=5)
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, quality=85)


# ---------------------------------------------------------------- main

def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("jobs", type=Path, help="CSV with src, dest and the optional columns")
    ap.add_argument("--debug", type=Path, help="also write an overlay per photo to this folder")
    ap.add_argument("--only", nargs="+", help="only the rows whose dest file name contains one of these")
    args = ap.parse_args()

    with open(args.jobs, newline="", encoding="utf-8-sig") as f:
        jobs = [r for r in csv.DictReader(f) if (r.get("src") or "").strip()]
    if args.only:
        jobs = [j for j in jobs if any(o in Path(j["dest"]).name for o in args.only)]
    for j in jobs:
        if Path(j["dest"]).expanduser().resolve() == Path(j["src"]).expanduser().resolve():
            sys.exit(f"refusing to overwrite the source photo: {j['src']}")
        if args.debug:
            j["debug"] = str(args.debug)

    failed = 0
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as ex:
        for job, res in zip(jobs, ex.map(run_job, jobs)):
            name = Path(res["dest"]).name
            if res["ok"]:
                x1, y1, x2, y2 = res["frame"]
                print(f"{name}: {res['out_size']} from {x2 - x1}x{y2 - y1} at ({x1},{y1}) of {res['size']}"
                      f"; {res['main']}/{res['faces']} faces" + "".join(f"; {n}" for n in res["notes"]))
            else:
                failed += 1
                print(f"{name}: SKIPPED; " + "; ".join(res["notes"]))
    print(f"{len(jobs) - failed} of {len(jobs)} cropped")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
