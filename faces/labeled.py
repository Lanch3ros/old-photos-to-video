"""Crops with face boxes coloured by match (green family, red not-family, grey unknown), tiled 4 across."""
import csv, os, sys
import cv2, numpy as np
from faces import CROPS, OUT, ROT
M = {(r["file"], r["face"]): r for r in csv.DictReader(open(os.path.join(OUT, "matches.csv")))}
F = list(csv.DictReader(open(os.path.join(OUT, "faces.csv"))))
out, files = sys.argv[1], sys.argv[2:]
tiles = []
for fn in files:
    img = cv2.imread(os.path.join(CROPS, fn + ".jpg"))
    fr = [r for r in F if r["file"] == fn]
    if fr and int(fr[0]["rot"]):
        img = cv2.rotate(img, ROT[int(fr[0]["rot"])])
    sc = 560 / max(img.shape[:2])
    img = cv2.resize(img, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA)
    for r in fr:
        m = M[(fn, r["face"])]
        lab = m["label"]
        col = (0, 200, 0) if lab.startswith(("abuel", "hijo")) else (0, 0, 255) if lab == "no-fam" else (160, 160, 160)
        x1, y1, x2, y2 = [int(float(r[k]) * sc) for k in ("x1", "y1", "x2", "y2")]
        cv2.rectangle(img, (x1, y1), (x2, y2), col, 2)
        if lab not in ("pequeña",):
            cv2.putText(img, lab[:6], (x1, min(img.shape[0] - 4, y2 + 14)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 3)
            cv2.putText(img, lab[:6], (x1, min(img.shape[0] - 4, y2 + 14)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, col, 1)
    t = np.full((600, 560, 3), 255, np.uint8)
    t[34:34 + img.shape[0], :img.shape[1]] = img[:566]
    cv2.putText(t, fn, (6, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)
    tiles.append(t)
while len(tiles) % 4:
    tiles.append(np.full_like(tiles[0], 255))
cv2.imwrite(out, np.vstack([np.hstack(tiles[i:i + 4]) for i in range(0, len(tiles), 4)]), [cv2.IMWRITE_JPEG_QUALITY, 82])
