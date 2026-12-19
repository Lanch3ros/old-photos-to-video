"""geometry.py : check every crop's edges against its original shot and plan the fixes.

For each crop: find it in its HEIC shot (SIFT + homography), look at a slightly larger area,
and on each side look for the print's real edge (background giving way to paper, nearest the
old cut), as recut.py does. A side is moved only when the evidence is clear: most scan lines
agree on a straight edge, the tilt stays small, and what gets cut away is background (a side may
move out a little to straighten a tilted print, but only over the print's own paper). Afterwards
each side of the result is checked for background still showing inside it.
Originals and crops are only read. Writes geometry.json and, for crops that change or need a
look, a small debug view (old cut blue, new cut green, sides with background left red).

    python geometry.py              # all crops
    python geometry.py A2-034-1 ... # just these (printed, json not written)
"""
import csv
import json
import os
import sys
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, os.environ.get("OLD_PHOTOS_REPO", os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.expanduser(os.environ.get("ALBUM_PROJECT", "~/album-project") + "/_faces"))
import split_pages as sp  # noqa: E402
import recut as rc  # noqa: E402

ROOT = Path(os.path.expanduser(os.environ.get("ALBUM_PROJECT", "~/album-project")))
CROPS, CAMERA = ROOT / "crops", ROOT / "camera"
WORK = ROOT / "archive" / "_work"
DEBUG = WORK / "geometry"
VIDEO_RECUT = {"A2-034-1", "A3-014-4", "A3-022-1", "A3-016-4", "A2-051-1", "A3-021-3"}  # done by hand

MIN_INLIERS = 25      # SIFT matches that must agree for the crop to count as found in its shot
MIN_SUPPORT = 40      # scan lines (of 80) that must find the edge
MAX_RESID = 2.0       # median distance of the edge points from their line (view px)
MAX_TILT = 4.0        # degrees between the old side and the new one
MIN_MOVE = 2.5        # view px (about 0.15 % of the print); smaller moves are left alone
MAX_OUT = 0.015       # share of the print a side may move outwards (only to straighten)
SMALL_OUT = 8.0       # view px a side may move out without checks (the 0.5 % trim of the warp
                      # takes that much off again; dark picture near the edge reads as background)
MIN_BG_CUT = 0.45     # share of background in what gets cut away
LEFT_BG = 0.30        # share of a side that may still show background before it is listed


def shot_features(full):
    g, s = rc.gray_small(full, 2600)
    k, d = cv2.SIFT_create(nfeatures=8000).detectAndCompute(g, None)
    return k, d, s


def locate(crop, feats):
    """Homography from crop pixels to full-shot pixels, with the shot's SIFT done once."""
    kf, df, sf = feats
    gc, sc = rc.gray_small(crop, 1400)
    kc, dc = cv2.SIFT_create(nfeatures=8000).detectAndCompute(gc, None)
    if dc is None or len(kc) < 10:
        return None, 0
    good = [m for m, n in cv2.BFMatcher().knnMatch(dc, df, k=2) if m.distance < 0.75 * n.distance]
    if len(good) < 10:
        return None, 0
    src = np.float32([kc[m.queryIdx].pt for m in good])
    dst = np.float32([kf[m.trainIdx].pt for m in good])
    Hs, inl = cv2.findHomography(src, dst, cv2.RANSAC, 3.0)
    if Hs is None:
        return None, 0
    return np.linalg.inv(np.diag([sf, sf, 1.0])) @ Hs @ np.diag([sc, sc, 1.0]), int(inl.sum())


def old_lines(box):
    x0, y0, x1, y1 = box
    return {"t": (np.array([x0, y0], float), np.array([1.0, 0])),
            "b": (np.array([x0, y1], float), np.array([1.0, 0])),
            "l": (np.array([x0, y0], float), np.array([0, 1.0])),
            "r": (np.array([x1, y0], float), np.array([0, 1.0]))}


def evaluate(maps, s, box, band):
    """Evidence for one side: support, straightness, tilt, how far it moves, what it cuts."""
    B, P = maps
    pts = rc.side_points(maps, s, box, band, 0.84)
    x0, y0, x1, y1 = box
    ev = {"n": len(pts)}
    if len(pts) < 20:
        return ev, None
    p, d = rc.fit_line(pts)
    if (s in "tb" and abs(d[0]) < 0.5) or (s in "lr" and abs(d[1]) < 0.5):
        ev["tilt"] = 90.0
        return ev, None
    nrm = np.array([-d[1], d[0]])
    ev["resid"] = round(float(np.median(np.abs((pts - p) @ nrm))), 2)
    ang = float(np.degrees(np.arctan2(d[1], d[0]))) % 180
    ev["tilt"] = round((ang - (0 if s in "tb" else 90) + 90) % 180 - 90, 2)
    if s in "tb":
        xs = np.array([x0, x1], float)
        ys = p[1] + (xs - p[0]) * d[1] / d[0]
        disp = ys - y0 if s == "t" else y1 - ys
        poly = [(x0, y0 if s == "t" else y1), (x1, y0 if s == "t" else y1), (x1, ys[1]), (x0, ys[0])]
    else:
        ys = np.array([y0, y1], float)
        xs = p[0] + (ys - p[1]) * d[0] / d[1]
        disp = xs - x0 if s == "l" else x1 - xs
        poly = [(x0 if s == "l" else x1, y0), (x0 if s == "l" else x1, y1), (xs[1], y1), (xs[0], y0)]
    ev["disp"] = [round(float(v), 1) for v in disp]
    ev["line"] = [[round(float(v), 3) for v in p], [round(float(v), 5) for v in d]]
    mask = np.zeros(B.shape, np.uint8)
    cv2.fillPoly(mask, [np.round(np.array(poly)).astype(np.int32)], 1)
    inside = np.zeros_like(mask)
    inside[y0:y1, x0:x1] = 1
    cut, added = (mask == 1) & (inside == 1), (mask == 1) & (inside == 0)
    ev["bg_cut"] = round(float(B[cut].mean()), 2) if cut.sum() > 30 else None
    ev["bg_added"] = round(float(B[added].mean()), 2) if added.sum() > 30 else None
    return ev, (p, d)


def accept(ev, size):
    """Move this side? ("yes" / "no" / "review" = strong evidence but tilted or moving out a lot,
    which a true wedge and a false edge along dark clothes both do: decided by eye), reason."""
    if ev["n"] < MIN_SUPPORT:
        return "no", "too little evidence"
    if ev.get("resid", 99) > MAX_RESID or abs(ev.get("tilt", 99)) > 10:
        return "no", "edge not straight"
    din, dout = max(ev["disp"]), min(ev["disp"])
    if max(abs(din), abs(dout)) < MIN_MOVE:
        return "no", "already right"
    if din < MIN_MOVE:
        return "no", "cut inside the paper"
    if ev["bg_cut"] is None or ev["bg_cut"] < MIN_BG_CUT:
        return "no", "what is cut is not background"
    big_out = dout < -SMALL_OUT and (ev["bg_added"] is None or ev["bg_added"] > 0.3)
    if abs(ev["tilt"]) > MAX_TILT or dout < -MAX_OUT * size or big_out:
        strong = ev["n"] >= 60 and ev["resid"] <= 1.6 and ev["bg_cut"] >= 0.6
        return ("review" if strong else "no"), "tilted or moving out"
    return "yes", "fixed"


def corner_angles(q):
    out = []
    for i in range(4):
        a, b, c = q[i - 1], q[i], q[(i + 1) % 4]
        u, v = a - b, c - b
        out.append(float(np.degrees(np.arccos(np.clip(u @ v / np.linalg.norm(u) / np.linalg.norm(v), -1, 1)))))
    return out


def background_left(view, maps, q):
    """Per side of quad q: share of positions where the strip just inside the cut is background
    and looks like what lies just outside it (so the page or table shows inside the print)."""
    B, _ = maps
    lab = cv2.cvtColor(view, cv2.COLOR_RGB2Lab).astype(np.float32)
    h, w = B.shape
    c = q.mean(axis=0)
    res = {}
    for name, (a, b) in zip("trbl", [(q[0], q[1]), (q[1], q[2]), (q[2], q[3]), (q[3], q[0])]):
        u = (b - a) / np.linalg.norm(b - a)
        n = np.array([-u[1], u[0]])
        if (c - a) @ n < 0:
            n = -n                                        # n points into the print
        hits = tot = 0
        for t in np.linspace(0.05, 0.95, 60):
            base = a + (b - a) * t
            pin = [np.round(base + n * k).astype(int) for k in (9, 12, 15)]
            pout = np.round(base - n * 10).astype(int)
            if not all(0 <= p[0] < w and 0 <= p[1] < h for p in pin + [pout]):
                continue
            tot += 1
            inner_bg = all(B[p[1], p[0]] for p in pin)
            close = np.linalg.norm(lab[pin[0][1], pin[0][0]] - lab[pout[1], pout[0]]) < 18
            hits += inner_bg and close
        res[name] = round(hits / tot, 2) if tot else 0.0
    return res


def plan(crop, full, feats, icc, name):
    H, ninl = locate(crop, feats)
    out = {"file": name, "inliers": ninl}
    if H is None or ninl < MIN_INLIERS:
        out["status"] = "no ubicada"
        return out, None
    ch, cw = crop.shape[:2]
    corners = cv2.perspectiveTransform(np.float32([[0, 0], [cw, 0], [cw, ch], [0, ch]]).reshape(-1, 1, 2),
                                       H).reshape(4, 2)
    area = cv2.contourArea(corners.astype(np.float32))
    if not (0.8 < area / (cw * ch) < 1.25) or not cv2.isContourConvex(corners.astype(np.float32)):
        out["status"] = "no ubicada"
        return out, None
    scale = rc.VIEW_LONG / (max(cw, ch) * (1 + 2 * rc.MARGIN))
    vw, vh = int(cw * (1 + 2 * rc.MARGIN) * scale), int(ch * (1 + 2 * rc.MARGIN) * scale)
    V = H @ np.array([[1 / scale, 0, -rc.MARGIN * cw], [0, 1 / scale, -rc.MARGIN * ch], [0, 0, 1]])
    view = cv2.warpPerspective(full, V, (vw, vh), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    view = np.asarray(sp.to_srgb(view, icc))
    maps = rc.classify(view)
    box = rc.old_box(view)
    size = max(box[2] - box[0], box[3] - box[1])
    band = int(0.05 * size)
    lines, sides, moved, check = old_lines(box), {}, [], []
    for s in "tblr":
        ev, line = evaluate(maps, s, box, band)
        ok, why = accept(ev, size) if line is not None else ("no", "too little evidence")
        ev["decision"] = why
        sides[s] = ev
        if ok == "yes":
            lines[s] = line
            moved.append(s)
        elif ok == "review":
            check.append(s)
    q = np.array([rc.cross(lines["t"], lines["l"]), rc.cross(lines["t"], lines["r"]),
                  rc.cross(lines["b"], lines["r"]), rc.cross(lines["b"], lines["l"])])
    old_area = (box[2] - box[0]) * (box[3] - box[1])
    if moved:
        ang = corner_angles(q)
        ratio = cv2.contourArea(q.astype(np.float32)) / old_area
        if not (0.8 < ratio < 1.02) or max(abs(a - 90) for a in ang) > 6:
            out["undone"] = f"area {ratio:.2f}, corners {[round(a) for a in ang]}"
            moved, q = [], np.array([[box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]]],
                                    float)
    left = background_left(view, maps, q)
    out.update(sides=sides, moved="".join(moved), check="".join(check), left=left, V=V.tolist(),
               q=q.tolist(), box=list(box), status="review" if check else "fix" if moved else "same")
    out["left_sides"] = "".join(s for s, v in left.items() if v > LEFT_BG)
    return out, (view, box, q)


def debug_view(path, view, box, q, info):
    dbg = view.copy()
    cv2.rectangle(dbg, box[:2], box[2:], (40, 90, 255), 2)
    cv2.polylines(dbg, [np.round(q).astype(np.int32)], True, (0, 200, 0), 2)
    for s, (a, b) in zip("trbl", [(q[0], q[1]), (q[1], q[2]), (q[2], q[3]), (q[3], q[0])]):
        if s in info.get("left_sides", ""):
            cv2.line(dbg, tuple(np.round(a).astype(int)), tuple(np.round(b).astype(int)), (255, 0, 0), 5)
    s = 900 / max(dbg.shape[:2])
    Image.fromarray(cv2.resize(dbg, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)).save(path, quality=80)


def do_shot(job):
    shot, names = job
    cv2.setNumThreads(1)
    full, icc = sp.load_rgb(CAMERA / shot)
    feats = shot_features(full)
    res = []
    for name in names:
        crop = np.asarray(Image.open(CROPS / (name + ".jpg")).convert("RGB"))   # raw pixels, no EXIF turn
        try:
            info, vis = plan(crop, full, feats, icc, name)
        except Exception as e:                       # keep going; the crop is listed instead
            info, vis = {"file": name, "status": "error", "error": repr(e)}, None
        if vis is not None and (info["status"] != "same" or info["left_sides"]):
            debug_view(DEBUG / (name + ".jpg"), *vis, info)
        res.append(info)
    return res


def main():
    manifest = list(csv.DictReader(open(CROPS / "manifest.csv", newline="")))
    only = [a for a in sys.argv[1:] if not a.startswith("-")]
    by_shot = defaultdict(list)
    for r in manifest:
        if "/" in r["file"]:             # _review/ (letters, scraps): not among the 761
            continue
        name = r["file"][:-4]
        if (only and name in only) or (not only and name not in VIDEO_RECUT):
            by_shot[r["source_shot"]].append(name)
    DEBUG.mkdir(parents=True, exist_ok=True)
    t, out = time.time(), []
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as ex:
        for k, res in enumerate(ex.map(do_shot, sorted(by_shot.items())), 1):
            out += res
            if k % 25 == 0:
                print(f"{k}/{len(by_shot)} shots, {len(out)} crops, {time.time() - t:.0f}s", flush=True)
    if only:
        for r in out:
            print(r["file"], r["status"], "moved:", r.get("moved"), "check:", r.get("check"),
                  "left:", r.get("left_sides"),
                  r.get("undone", ""))
            for s, ev in r.get("sides", {}).items():
                print("   ", s, {k: v for k, v in ev.items() if k != "line"})
        return
    for name in sorted(VIDEO_RECUT):
        out.append({"file": name, "status": "video"})
    out.sort(key=lambda r: r["file"])
    json.dump(out, open(WORK / "geometry.json", "w"), indent=0)
    from collections import Counter
    print("done", len(out), "crops,", f"{time.time() - t:.0f}s", dict(Counter(r["status"] for r in out)),
          "| with background left:", sum(1 for r in out if r.get("left_sides")))


if __name__ == "__main__":
    main()
