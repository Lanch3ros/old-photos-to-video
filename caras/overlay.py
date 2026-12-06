"""Numbered face boxes on a few crops, tiled into one image (for choosing references)."""
import csv, os, sys
import cv2, numpy as np
from faces import CROPS, OUT, ROT
rows = list(csv.DictReader(open(os.path.join(OUT, "faces.csv"))))
out, files = sys.argv[1], sys.argv[2:]
tiles = []
for fn in files:
    img = cv2.imread(os.path.join(CROPS, fn + ".jpg"))
    fr = [r for r in rows if r["file"] == fn]
    if fr and int(fr[0]["rot"]):
        img = cv2.rotate(img, ROT[int(fr[0]["rot"])])
    sc = 700 / max(img.shape[:2])
    img = cv2.resize(img, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA)
    for r in fr:
        x1, y1, x2, y2 = [int(float(r[k]) * sc) for k in ("x1", "y1", "x2", "y2")]
        cv2.rectangle(img, (x1, y1), (x2, y2), (0, 0, 255), 2)
        cv2.putText(img, r["face"], (x1, max(18, y1 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 5)
        cv2.putText(img, r["face"], (x1, max(18, y1 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2)
    t = np.full((740, 700, 3), 255, np.uint8)
    t[40:40 + img.shape[0], :img.shape[1]] = img
    cv2.putText(t, fn, (6, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 0), 2)
    tiles.append(t)
while len(tiles) % 4:
    tiles.append(np.full_like(tiles[0], 255))
grid = np.vstack([np.hstack(tiles[i:i + 4]) for i in range(0, len(tiles), 4)])
cv2.imwrite(out, grid, [cv2.IMWRITE_JPEG_QUALITY, 85])
