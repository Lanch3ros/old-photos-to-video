#!/usr/bin/env python3
"""Faces in the family archive (archive/photos), 100% on this Mac: same models and steps as faces.py
(SCRFD det_10g + ArcFace w600k_r50, onnxruntime CPU only, no network), run on the finished,
upright archive photos so that face boxes match the files that will carry the names.
Large photos are also searched at 1600 px, for the small faces in group photos.
Writes _faces/archive/faces.csv (one row per face, with the 5 landmarks) and faces.npy
(512-d embeddings, same order). The photos are only read.

    venv/bin/python archive_faces.py
"""
import csv
import glob
import os
import time
from concurrent.futures import ProcessPoolExecutor

import cv2
import numpy as np

import faces as F

HOME = os.path.expanduser(os.environ.get("ALBUM_PROJECT", "~/album-project"))
PHOTOS = os.path.join(HOME, "archive", "photos")
OUT = os.path.join(HOME, "_faces", "archive")
FIELDS = ["file", "face", "rot", "img_w", "img_h", "x1", "y1", "x2", "y2", "score", "iod", "blur", "norm",
          "yaw", "kps"]


def find(img):
    """Faces upright; a photo with none is tried turned (people lying down, sideways prints)."""
    for rot in (0, 90, 270, 180):
        im = img if rot == 0 else cv2.rotate(img, F.ROT[rot])
        big = max(im.shape[:2])
        sizes = (640,) if rot else (640, 1024, 1600) if big > 1800 else (640, 1024) if big > 900 else (640,)
        got = [F.detect(im, sz) for sz in sizes]
        b = np.concatenate([g[0] for g in got])
        s = np.concatenate([g[1] for g in got])
        k = np.concatenate([g[2] for g in got])
        if len(s):
            keep = F.nms(b, s)
            b, s, k = b[keep], s[keep], k[keep]
        if len(s) and (rot == 0 or s.max() >= 0.6):
            return rot, im, b, s, k
    return 0, img, np.zeros((0, 4)), np.zeros(0), np.zeros((0, 5, 2))


def process(path):
    fn = os.path.basename(path)[:-4]
    img = cv2.imread(path, cv2.IMREAD_COLOR)
    if img is None:
        return fn, [], np.zeros((0, 512), np.float32)
    rot, im, b, s, k = find(img)
    rows, aligned = [], []
    for i, (bb, sc, kp) in enumerate(zip(b, s, k)):
        a = cv2.warpAffine(im, F.umeyama(kp, F.ARC), (112, 112), borderValue=0)
        aligned.append(a)
        iod = float(np.linalg.norm(kp[1] - kp[0]))
        mid = (kp[0] + kp[1]) / 2
        rows.append(dict(file=fn, face=i, rot=rot, img_w=im.shape[1], img_h=im.shape[0],
                         x1=round(float(bb[0])), y1=round(float(bb[1])),
                         x2=round(float(bb[2])), y2=round(float(bb[3])), score=round(float(sc), 3),
                         iod=round(iod, 1),
                         blur=round(float(cv2.Laplacian(cv2.cvtColor(a, cv2.COLOR_BGR2GRAY),
                                                        cv2.CV_64F).var()), 1),
                         yaw=round(float((kp[2, 0] - mid[0]) / max(iod, 1e-6)), 2),
                         kps=" ".join(f"{v:.1f}" for v in kp.ravel())))
    if not aligned:
        return fn, [], np.zeros((0, 512), np.float32)
    blob = np.stack([((a[:, :, ::-1].astype(np.float32) - 127.5) / 127.5).transpose(2, 0, 1)
                     for a in aligned])
    emb = np.concatenate([F.run("rec", blob[i:i + 1])[0] for i in range(len(blob))]).astype(np.float32)
    for r, e in zip(rows, emb):
        r["norm"] = round(float(np.linalg.norm(e)), 2)
    return fn, rows, emb


def main():
    files = sorted(glob.glob(os.path.join(PHOTOS, "*", "*.jpg")))
    os.makedirs(OUT, exist_ok=True)
    t = time.time()
    rows, embs = [], []
    with ProcessPoolExecutor(max_workers=os.cpu_count(), initializer=F.init) as ex:
        for n, (fn, r, e) in enumerate(ex.map(process, files, chunksize=2), 1):
            rows += r
            embs.append(e)
            if n % 100 == 0:
                print(f"{n}/{len(files)} photos, {len(rows)} faces, {time.time() - t:.0f}s", flush=True)
    np.save(os.path.join(OUT, "faces.npy"), np.concatenate(embs))
    with open(os.path.join(OUT, "faces.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"done: {len(files)} photos, {len(rows)} faces, "
          f"{len({r['file'] for r in rows})} photos with faces, {time.time() - t:.0f}s")


if __name__ == "__main__":
    main()
