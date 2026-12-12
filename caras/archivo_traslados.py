#!/usr/bin/env python3
"""archivo_traslados.py : carry the names of faces on copies and pieces that left the archive
(2026-12-12) to the same faces on the whole print. Run before archivo_nombres.py, which applies them.

Sources, with the names they had in caras-nombres.json (the user's groups, answers and corrections):
  - clasificacion.DUPLICADA: a cut-off copy of a print that is whole in another file;
  - clasificacion.QUITADA: a piece cut from a crop with several prints and dropped because the print
    is whole elsewhere (its faces are the parent's faces inside the piece's corners).
The copy (or the parent, inside the piece) is matched to the whole print with SIFT and a homography;
each named face is carried through it and paired with the face of the whole print that it overlaps.
When the whole print was cut from a crop with several, every print of that crop is tried (a copy can
take in a bit of the print beside it) and a face goes to the print it lands on; its faces are those
found on the print's file and those carried from the crop (caras-piezas.json).
Writes _faces/archivo/traslados.json ({de, a, nombre, estado, por}) and prints what could not be
paired. Images are only read (the files left out are in the Trash folder of 2026-12-12).

    venv/bin/python archivo_traslados.py
"""
import csv
import json
import os

import cv2
import numpy as np

from archivo_caras_nuevas import piece_geometry, to_piece
from archivo_nombres import K, upright_box

HOME = os.path.expanduser(os.environ.get("ALBUM_PROYECTO", "~/album-proyecto"))
DATA = os.path.join(HOME, "_faces", "archivo")
FOTOS = os.path.join(HOME, "archivo", "fotos")
TRASH = os.path.expanduser("~/.Trash/archivo - fotos reemplazadas 2026-12-12")
NAMED = ("grupo", "auto", "revisado")


def image(name):
    for p in (os.path.join(FOTOS, name[:2], name + ".jpg"), os.path.join(TRASH, name + ".jpg")):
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
    old = {r["cara"]: r for r in json.load(open(os.path.join(DATA, "caras-nombres.json")))}
    rows = list(csv.DictReader(open(os.path.join(DATA, "caras.csv"))))
    on_piece = json.load(open(os.path.join(DATA, "caras-piezas.json")))
    geo = {r["file"]: r for rs in piece_geometry().values() for r in rs}
    faces = {}
    by_key = {f"{r['file']}:{r['face']}": r for r in rows}
    for k, r in by_key.items():
        faces.setdefault(r["file"], []).append((k, upright_box(r)[0]))
    for k, piece in on_piece.items():                 # faces carried from the crop into its prints
        faces.setdefault(piece, []).append((k, to_piece(upright_box(by_key[k])[0], geo[piece])[0]))

    jobs = []   # (source image, its named faces [(key, box)], source polygon, target name, why)
    for src, tgt in sorted(K.DUPLICADA.items()):
        named = [(k, r["box"]) for k, r in old.items() if r["file"] == src and r["estado"] in NAMED and r["nombre"]]
        if named:
            jobs.append((src, named, None, tgt, "copia"))
    for q in K.QUITADA.values():
        parent = q["madre"]
        inside, poly = [], None
        for k, r in old.items():
            if r["file"] != parent or r["estado"] not in NAMED or not r["nombre"]:
                continue
            poly = np.float32(q["q"]) * np.float32(r["size"])
            x1, y1, x2, y2 = r["box"]
            if cv2.pointPolygonTest(poly.reshape(-1, 1, 2), ((x1 + x2) / 2, (y1 + y2) / 2), False) >= 0:
                inside.append((k, r["box"]))
        if inside:
            jobs.append((parent, inside, poly, q["a"], "trozo"))

    out, problems = [], []
    for src, named, poly_src, tgt, why in jobs:
        fs = feats(image(src), poly_src)
        parent = K.PIEZA_DE.get(tgt)
        targets = [p["nombre"] for p in K.PIEZAS[parent]] if parent else [tgt]
        tried = []
        for t in targets:
            im = image(t)
            H, inl = homography(fs, feats(im))
            if H is not None and inl >= 15:
                tried.append((inl, t, H, im.shape[1], im.shape[0]))
        if not tried:
            problems.append(f"{src} -> {tgt}: no se pudo emparejar")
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
                problems.append(f"{key} ({old[key]['nombre']}) -> {tgt}: cae fuera de la foto")
                continue
            inl, t, m = best_t
            best = max(((iou(m, b), k) for k, b in faces.get(t, [])), default=(0, None))
            if best[0] < 0.25:
                problems.append(f"{key} ({old[key]['nombre']}) -> {t}: no hay cara en ese lugar "
                                f"(mejor solape {best[0]:.2f})")
                continue
            out.append({"de": key, "a": best[1], "nombre": old[key]["nombre"], "estado": old[key]["estado"],
                        "por": why, "en": t, "solape": round(float(best[0]), 2), "puntos": inl})
    json.dump(out, open(os.path.join(DATA, "traslados.json"), "w"), ensure_ascii=False, indent=1)
    for t in out:
        print(f"{t['de']:>14} -> {t['a']:<14} {t['en']:<11} {t['nombre']:<32} {t['estado']:<9} {t['por']:<6} "
              f"solape {t['solape']}, {t['puntos']} puntos")
    print("\n".join(problems) or "sin problemas")


if __name__ == "__main__":
    main()
