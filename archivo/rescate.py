"""rescate.py : second try for crops that still show background after geometria.py.

The print's outline is taken as the light, non-background area around the crop in the shot
(view rebuilt from geometria.json, no new matching), and the smallest rectangle around it is used,
whatever its tilt. Kept only when that outline really is a clean rectangle, the rectangle is about
the size of the old cut, and no side shows background any more (and none newly does).
Also applies the side decisions made by eye (MANUAL). Updates geometria.json; debug views in rescate/.
"""
import csv
import json
import os
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import geometria as G  # noqa: E402

# sides proposed as "revisar" that were checked by eye on the debug views (2026-12-06)
MANUAL = {"A1-007-4": "l", "A2-002-1": "r", "A2-041-1": "l", "A3-020-3": "r", "A3-038-4": "t"}
OUT = G.WORK / "rescate"


def view_of(full, icc, r, crop_size):
    cw, ch = crop_size
    scale = G.rc.VIEW_LONG / (max(cw, ch) * (1 + 2 * G.rc.MARGIN))
    vw, vh = int(cw * (1 + 2 * G.rc.MARGIN) * scale), int(ch * (1 + 2 * G.rc.MARGIN) * scale)
    view = cv2.warpPerspective(full, np.array(r["V"]), (vw, vh), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
    return np.asarray(G.sp.to_srgb(view, icc))


def order_like(pts, old):
    """Corners of pts in the order (tl, tr, br, bl) that best matches the old box corners."""
    c = pts.mean(axis=0)
    pts = pts[np.argsort(np.arctan2(pts[:, 1] - c[1], pts[:, 0] - c[0]))]   # clockwise on screen
    best = min(range(4), key=lambda k: np.linalg.norm(np.roll(pts, -k, axis=0) - old, axis=1).sum())
    return np.roll(pts, -best, axis=0)


def outline_rect(view, maps, box):
    B, _ = maps
    nb = (~B).astype(np.uint8)
    k = max(3, int(0.006 * max(view.shape[:2])))
    nb = cv2.morphologyEx(nb, cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    n, lab, _, _ = cv2.connectedComponentsWithStats(nb, connectivity=8)
    x0, y0, x1, y1 = box
    counts = np.bincount(lab[y0:y1, x0:x1].ravel(), minlength=n)
    counts[0] = 0
    comp = (lab == counts.argmax()).astype(np.uint8)
    cnts, _ = cv2.findContours(comp, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    hull = cv2.convexHull(max(cnts, key=cv2.contourArea))
    rect = cv2.minAreaRect(hull)
    fill = cv2.contourArea(hull) / max(rect[1][0] * rect[1][1], 1)
    old = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], float)
    return order_like(cv2.boxPoints(rect).astype(float), old), fill


def lines_from(r, sides):
    """Quad from geometria's lines: auto-accepted sides plus the given extra ones."""
    box = r["box"]
    lines = G.old_lines(box)
    for s in set(r["moved"]) | set(sides):
        (p, d) = r["sides"][s]["line"]
        lines[s] = (np.array(p), np.array(d))
    return np.array([G.rc.cross(lines["t"], lines["l"]), G.rc.cross(lines["t"], lines["r"]),
                     G.rc.cross(lines["b"], lines["r"]), G.rc.cross(lines["b"], lines["l"])])


def do_shot(job):
    shot, recs = job
    cv2.setNumThreads(1)
    full, icc = G.sp.load_rgb(G.CAMERA / shot)
    out = []
    for r in recs:
        with Image.open(G.CROPS / (r["file"] + ".jpg")) as im:
            size = im.size
        view = view_of(full, icc, r, size)
        maps = G.rc.classify(view)
        box = tuple(r["box"])
        if r["file"] in MANUAL:
            q = lines_from(r, MANUAL[r["file"]])
            r.update(q=q.tolist(), moved="".join(sorted(set(r["moved"]) | set(MANUAL[r["file"]]))),
                     status="corregir", check="", manual=MANUAL[r["file"]])
            r["left"] = G.background_left(view, maps, q)
            r["left_sides"] = "".join(s for s, v in r["left"].items() if v > G.LEFT_BG)
        if r["left_sides"]:
            q2, fill = outline_rect(view, maps, box)
            left2 = G.background_left(view, maps, q2)
            bad2 = "".join(s for s, v in left2.items() if v > G.LEFT_BG)
            area = cv2.contourArea(q2.astype(np.float32)) / ((box[2] - box[0]) * (box[3] - box[1]))
            tilt = abs((np.degrees(np.arctan2(*(q2[1] - q2[0])[::-1])) + 45) % 90 - 45)
            ok = fill > 0.93 and 0.75 < area < 1.08 and not bad2 and tilt < 20
            r["rescue"] = {"fill": round(fill, 3), "area": round(area, 3), "left": left2,
                           "tilt": round(float(tilt), 1), "ok": bool(ok)}
            if ok:
                r.update(q=q2.tolist(), status="rescatada", left=left2, left_sides="")
            dbg = view.copy()
            cv2.rectangle(dbg, box[:2], box[2:], (40, 90, 255), 2)
            cv2.polylines(dbg, [np.round(q2).astype(np.int32)], True, (0, 200, 0) if ok else (255, 0, 0), 3)
            s = 700 / max(dbg.shape[:2])
            Image.fromarray(cv2.resize(dbg, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)).save(
                OUT / (r["file"] + ".jpg"), quality=80)
        out.append(r)
    return out


def main():
    g = json.load(open(G.WORK / "geometria.json"))
    todo = [r for r in g if r.get("V") and (r.get("left_sides") or r["file"] in MANUAL)]
    by_shot = defaultdict(list)
    shots = {r["file"][:-4]: r["source_shot"] for r in csv.DictReader(open(G.CROPS / "manifest.csv"))}
    for r in todo:
        by_shot[shots[r["file"]]].append(r)
    OUT.mkdir(exist_ok=True)
    done = {}
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as ex:
        for res in ex.map(do_shot, sorted(by_shot.items())):
            done.update({r["file"]: r for r in res})
    g = [done.get(r["file"], r) for r in g]
    json.dump(g, open(G.WORK / "geometria.json", "w"), indent=0)
    resc = [r for r in done.values() if "rescue" in r]
    print(f"{len(todo)} looked at; rescued {sum(r['rescue']['ok'] for r in resc)} of {len(resc)};",
          "still showing background:", sum(1 for r in g if r.get("left_sides")))
    for r in sorted(resc, key=lambda r: r["file"]):
        print(r["file"], "OK " if r["rescue"]["ok"] else "-- ", {k: v for k, v in r["rescue"].items() if k != "ok"})


if __name__ == "__main__":
    main()
