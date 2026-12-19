#!/usr/bin/env python3
"""Detect every face in every crop and compute ArcFace embeddings, 100% on this Mac.

Models: InsightFace buffalo_l (SCRFD det_10g, ArcFace w600k_r50), run with
onnxruntime's CPU provider only. No network. Crops are opened read-only.
Writes faces.csv (one row per face) and faces.npy (raw 512-d embeddings, same order).

    venv/bin/python faces.py            # all crops
    venv/bin/python faces.py A1-025-2   # just these, printed
"""
import csv
import glob
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor

import cv2
import numpy as np
import onnxruntime as ort

HOME = os.path.expanduser(os.environ.get("ALBUM_PROYECTO", "~/album-proyecto"))
CROPS = os.path.join(HOME, "crops")
OUT = os.path.join(HOME, "_faces")
MOD = os.path.join(OUT, "models", "buffalo_l")
# ArcFace 112x112 alignment template (left eye, right eye, nose, mouth left, mouth right)
ARC = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366],
                [41.5493, 92.3655], [70.7299, 92.2041]], np.float32)
ROT = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}
FIELDS = ["file", "face", "rot", "img_w", "img_h", "x1", "y1", "x2", "y2", "score",
          "iod", "blur", "norm", "yaw"]
S = {}


def _sess(name):
    o = ort.SessionOptions()
    o.intra_op_num_threads = 1
    o.inter_op_num_threads = 1
    o.log_severity_level = 3
    return ort.InferenceSession(os.path.join(MOD, name), o, providers=["CPUExecutionProvider"])


def init():
    cv2.setNumThreads(1)
    S["det"], S["rec"] = _sess("det_10g.onnx"), _sess("w600k_r50.onnx")


def run(name, blob):
    s = S[name]
    return s.run(None, {s.get_inputs()[0].name: blob})


def nms(b, s, thr=0.4):
    area = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    order, keep = s.argsort()[::-1], []
    while order.size:
        i, rest = order[0], order[1:]
        keep.append(i)
        w = np.maximum(0, np.minimum(b[i, 2], b[rest, 2]) - np.maximum(b[i, 0], b[rest, 0]))
        h = np.maximum(0, np.minimum(b[i, 3], b[rest, 3]) - np.maximum(b[i, 1], b[rest, 1]))
        inter = w * h
        order = rest[inter / (area[i] + area[rest] - inter + 1e-9) <= thr]
    return keep


def detect(img, size, thr=0.5):
    """SCRFD on img letterboxed into size x size. Boxes and 5 keypoints in img pixels."""
    h, w = img.shape[:2]
    sc = size / max(h, w)
    nh, nw = max(1, round(h * sc)), max(1, round(w * sc))
    can = np.zeros((size, size, 3), np.uint8)
    can[:nh, :nw] = cv2.resize(img, (nw, nh),
                               interpolation=cv2.INTER_AREA if sc < 1 else cv2.INTER_LINEAR)
    blob = ((can[:, :, ::-1].astype(np.float32) - 127.5) / 128.0).transpose(2, 0, 1)[None]
    outs = run("det", np.ascontiguousarray(blob))
    if outs[0].ndim == 3:
        outs = [o[0] for o in outs]
    B, Sc, K = [], [], []
    for k, st in enumerate((8, 16, 32)):
        score = outs[k][:, 0]
        pos = np.where(score >= thr)[0]
        if not pos.size:
            continue
        g = size // st
        ctr = np.stack(np.mgrid[:g, :g][::-1], axis=-1).astype(np.float32).reshape(-1, 2) * st
        c = np.repeat(ctr, 2, axis=0)[pos]
        d = outs[k + 3][pos] * st
        B.append(np.stack([c[:, 0] - d[:, 0], c[:, 1] - d[:, 1],
                           c[:, 0] + d[:, 2], c[:, 1] + d[:, 3]], 1))
        K.append(outs[k + 6][pos].reshape(-1, 5, 2) * st + c[:, None, :])
        Sc.append(score[pos])
    if not B:
        return np.zeros((0, 4)), np.zeros(0), np.zeros((0, 5, 2))
    return np.concatenate(B) / sc, np.concatenate(Sc), np.concatenate(K) / sc


def umeyama(src, dst):
    """Least-squares similarity transform mapping src points onto dst (2x3 matrix)."""
    ms, md = src.mean(0), dst.mean(0)
    s, d = src - ms, dst - md
    U, D, Vt = np.linalg.svd(d.T @ s / len(src))
    E = np.eye(2)
    if np.linalg.det(U) * np.linalg.det(Vt) < 0:
        E[1, 1] = -1
    R = U @ E @ Vt
    scale = (D * np.diag(E)).sum() / ((s ** 2).sum() / len(src))
    return np.hstack([scale * R, (md - scale * R @ ms)[:, None]]).astype(np.float32)


def find(img):
    """Faces at 0 degrees; if none, try the crop turned 90/270/180 (sideways prints)."""
    for rot in (0, 90, 270, 180):
        im = img if rot == 0 else cv2.rotate(img, ROT[rot])
        sizes = (640, 1024) if rot == 0 and max(im.shape[:2]) > 900 else (640,)
        got = [detect(im, sz) for sz in sizes]
        b = np.concatenate([g[0] for g in got])
        s = np.concatenate([g[1] for g in got])
        k = np.concatenate([g[2] for g in got])
        if len(s):
            keep = nms(b, s)
            b, s, k = b[keep], s[keep], k[keep]
        if len(s) and (rot == 0 or s.max() >= 0.6):
            return rot, im, b, s, k
    return 0, img, np.zeros((0, 4)), np.zeros(0), np.zeros((0, 5, 2))


def process(fn):
    img = cv2.imread(os.path.join(CROPS, fn + ".jpg"), cv2.IMREAD_COLOR)
    if img is None:
        return fn, [], np.zeros((0, 512), np.float32)
    rot, im, b, s, k = find(img)
    rows, aligned = [], []
    for i, (bb, sc, kp) in enumerate(zip(b, s, k)):
        a = cv2.warpAffine(im, umeyama(kp, ARC), (112, 112), borderValue=0)
        aligned.append(a)
        iod = float(np.linalg.norm(kp[1] - kp[0]))
        mid = (kp[0] + kp[1]) / 2
        rows.append(dict(file=fn, face=i, rot=rot, img_w=im.shape[1], img_h=im.shape[0],
                         x1=round(float(bb[0])), y1=round(float(bb[1])),
                         x2=round(float(bb[2])), y2=round(float(bb[3])), score=round(float(sc), 3),
                         iod=round(iod, 1),
                         blur=round(float(cv2.Laplacian(cv2.cvtColor(a, cv2.COLOR_BGR2GRAY),
                                                        cv2.CV_64F).var()), 1),
                         yaw=round(float((kp[2, 0] - mid[0]) / max(iod, 1e-6)), 2)))
    if not aligned:
        return fn, [], np.zeros((0, 512), np.float32)
    blob = np.stack([((a[:, :, ::-1].astype(np.float32) - 127.5) / 127.5).transpose(2, 0, 1)
                     for a in aligned])
    emb = np.concatenate([run("rec", blob[i:i + 1])[0] for i in range(len(blob))]).astype(np.float32)
    for r, e in zip(rows, emb):
        r["norm"] = round(float(np.linalg.norm(e)), 2)
    return fn, rows, emb


def main():
    names = sys.argv[1:]
    if names:
        init()
        for fn in names:
            _, rows, _ = process(fn)
            for r in rows:
                print({k: r[k] for k in FIELDS})
        return
    files = sorted(os.path.basename(p)[:-4] for p in glob.glob(os.path.join(CROPS, "*.jpg")))
    t = time.time()
    rows, embs = [], []
    with ProcessPoolExecutor(max_workers=os.cpu_count(), initializer=init) as ex:
        for n, (fn, r, e) in enumerate(ex.map(process, files, chunksize=2), 1):
            rows += r
            embs.append(e)
            if n % 100 == 0:
                print(f"{n}/{len(files)} crops, {len(rows)} faces, {time.time() - t:.0f}s", flush=True)
    np.save(os.path.join(OUT, "faces.npy"), np.concatenate(embs))
    with open(os.path.join(OUT, "faces.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"done: {len(files)} crops, {len(rows)} faces, "
          f"{len({r['file'] for r in rows})} crops with faces, {time.time() - t:.0f}s")


if __name__ == "__main__":
    main()
