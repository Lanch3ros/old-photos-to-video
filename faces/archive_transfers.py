#!/usr/bin/env python3
"""archive_transfers.py : carry the names of faces on copies and pieces that left the archive
(2026-12-12) to the same faces on the whole print. Run before archive_names.py, which applies them.

Sources, with the names they had in face-names.json (the user's groups, answers and corrections):
  - classification.DUPLICATE: a cut-off copy of a print that is whole in another file;
  - classification.DROPPED: a piece cut from a crop with several prints and dropped because the print
    is whole elsewhere (its faces are the parent's faces inside the piece's corners).
The copy (or the parent, inside the piece) is matched to the whole print with SIFT and a homography;
each named face is carried through it and paired with the face of the whole print that it overlaps.
When the whole print was cut from a crop with several, every print of that crop is tried (a copy can
take in a bit of the print beside it) and a face goes to the print it lands on; its faces are those
found on the print's file and those carried from the crop (faces-on-pieces.json).
Writes _faces/archive/transfers.json ({from, to, name, status, via}) and prints what could not be
paired. Images are only read (the files left out were moved to archive/_replaced/, or $ARCHIVE_REPLACED).

    venv/bin/python archive_transfers.py
"""
import csv
import json
import os

import cv2
import numpy as np

from archive_faces_new import piece_geometry, to_piece
from archive_names import K, upright_box

HOME = os.path.expanduser(os.environ.get("ALBUM_PROJECT", "~/album-project"))
DATA = os.path.join(HOME, "_faces", "archive")
PHOTOS = os.path.join(HOME, "archive", "photos")
REPLACED = os.path.expanduser(os.environ.get("ARCHIVE_REPLACED", os.path.join(HOME, "archive", "_replaced")))
NAMED = ("group", "auto", "reviewed")


def image(name):
    for p in (os.path.join(PHOTOS, name[:2], name + ".jpg"), os.path.join(REPLACED, name + ".jpg")):
        if os.path.exists(p):
            return cv2.imread(p)
    raise FileNotFoundError(name)


def feats(im, poly=None, side=2400):
    s = min(1.0, side / max(im.shape[:2]))
    g = cv2.cvtColor(cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    mask = None
    if poly is not None:
        mask = np.zeros(g.shape, np.uint8)
        cv2.fillPoly(mask, [np.int32(np.asarray(poly) * s)], 255)
    k, d = cv2.SIFT_create(8000).detectAndCompute(g, mask)
    return np.float32([p.pt for p in k]) / s, d


def homography(fa, fb):
    (pa, da), (pb, db) = fa, fb
    if da is None or db is None or len(da) < 8 or len(db) < 8:
        return None, 0
    good = [m for m, n in (z for z in cv2.BFMatcher().knnMatch(da, db, k=2) if len(z) == 2)
            if m.distance < 0.75 * n.distance]
    if len(good) < 8:
        return None, 0
    H, mask = cv2.findHomography(pa[[m.queryIdx for m in good]], pb[[m.trainIdx for m in good]], cv2.RANSAC, 8.0)
    return H, int(mask.sum()) if mask is not None else 0


def iou(a, b):
    w = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - w * h
    return w * h / u if u > 0 else 0.0


def main():
    old = {r["face_key"]: r for r in json.load(open(os.path.join(DATA, "face-names.json")))}
    rows = list(csv.DictReader(open(os.path.join(DATA, "faces.csv"))))
    on_piece = json.load(open(os.path.join(DATA, "faces-on-pieces.json")))
    geo = {r["file"]: r for rs in piece_geometry().values() for r in rs}
    faces = {}
    by_key = {f"{r['file']}:{r['face']}": r for r in rows}
    for k, r in by_key.items():
        faces.setdefault(r["file"], []).append((k, upright_box(r)[0]))
    for k, piece in on_piece.items():                 # faces carried from the crop into its prints
        faces.setdefault(piece, []).append((k, to_piece(upright_box(by_key[k])[0], geo[piece])[0]))

    jobs = []   # (source image, its named faces [(key, box)], source polygon, target name, why)
    for src, tgt in sorted(K.DUPLICATE.items()):
        named = [(k, r["box"]) for k, r in old.items() if r["file"] == src and r["status"] in NAMED and r["name"]]
        if named:
            jobs.append((src, named, None, tgt, "copy"))
    for q in K.DROPPED.values():
        parent = q["parent"]
        inside, poly = [], None
        for k, r in old.items():
            if r["file"] != parent or r["status"] not in NAMED or not r["name"]:
                continue
            poly = np.float32(q["q"]) * np.float32(r["size"])
            x1, y1, x2, y2 = r["box"]
            if cv2.pointPolygonTest(poly.reshape(-1, 1, 2), ((x1 + x2) / 2, (y1 + y2) / 2), False) >= 0:
                inside.append((k, r["box"]))
        if inside:
            jobs.append((parent, inside, poly, q["whole"], "piece"))

    out, problems = [], []
    for src, named, poly_src, tgt, why in jobs:
        fs = feats(image(src), poly_src)
        parent = K.PIECE_OF.get(tgt)
        targets = [p["name"] for p in K.PIECES[parent]] if parent else [tgt]
        tried = []
        for t in targets:
            im = image(t)
            H, inl = homography(fs, feats(im))
            if H is not None and inl >= 15:
                tried.append((inl, t, H, im.shape[1], im.shape[0]))
        if not tried:
            problems.append(f"{src} -> {tgt}: could not be matched")
            continue
        for key, (x1, y1, x2, y2) in named:
            best_t = None
            for inl, t, H, W, Hh in sorted(tried, reverse=True):
                c = cv2.perspectiveTransform(np.float32([[x1, y1], [x2, y1], [x2, y2], [x1, y2]]).reshape(-1, 1, 2),
                                             H).reshape(4, 2)
                cx, cy = c.mean(0)
                if 0 <= cx < W and 0 <= cy < Hh:
                    best_t = (inl, t, [*c.min(0), *c.max(0)])
                    break
            if best_t is None:
                problems.append(f"{key} ({old[key]['name']}) -> {tgt}: lands outside the photo")
                continue
            inl, t, m = best_t
            best = max(((iou(m, b), k) for k, b in faces.get(t, [])), default=(0, None))
            if best[0] < 0.25:
                problems.append(f"{key} ({old[key]['name']}) -> {t}: no face at that place "
                                f"(best overlap {best[0]:.2f})")
                continue
            out.append({"from": key, "to": best[1], "name": old[key]["name"], "status": old[key]["status"],
                        "via": why, "on": t, "overlap": round(float(best[0]), 2), "points": inl})
    json.dump(out, open(os.path.join(DATA, "transfers.json"), "w"), ensure_ascii=False, indent=1)
    for t in out:
        print(f"{t['from']:>14} -> {t['to']:<14} {t['on']:<11} {t['name']:<32} {t['status']:<9} {t['via']:<6} "
              f"overlap {t['overlap']}, {t['points']} points")
    print("\n".join(problems) or "no problems")


if __name__ == "__main__":
    main()
