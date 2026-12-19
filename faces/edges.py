"""Tiles of exported picks, each outlined in red so the crop edges show (for checking cuts)."""
import csv, os, sys
import cv2, numpy as np
SEL = os.path.expanduser(os.environ.get("ALBUM_PROYECTO", "~/album-proyecto") + "/selected")
rows = list(csv.DictReader(open(os.path.join(SEL, "selected.csv"))))
out, names = sys.argv[1], sys.argv[2:]
tiles = []
for n in names:
    r = next(r for r in rows if r["file"] == n + ".jpg")
    im = cv2.imread(os.path.join(SEL, r["chapter"], n + ".jpg"))
    sc = 540 / max(im.shape[:2])
    im = cv2.resize(im, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA)
    im = cv2.copyMakeBorder(im, 3, 3, 3, 3, cv2.BORDER_CONSTANT, value=(0, 0, 255))
    t = np.full((590, 560, 3), 255, np.uint8)
    t[40:40 + im.shape[0], 4:4 + im.shape[1]] = im
    cv2.putText(t, f"{n}  {r['flags']}", (6, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 2)
    tiles.append(t)
while len(tiles) % 4:
    tiles.append(np.full_like(tiles[0], 255))
cv2.imwrite(out, np.vstack([np.hstack(tiles[i:i + 4]) for i in range(0, len(tiles), 4)]), [cv2.IMWRITE_JPEG_QUALITY, 85])
