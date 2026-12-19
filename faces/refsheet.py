"""<project>/references.jpg : every reference face, grouped, so the user can check them."""
import csv, os
import cv2, numpy as np
from PIL import Image, ImageDraw, ImageFont
from faces import CROPS, OUT, ROT
from refs import REFS

F = list(csv.DictReader(open(os.path.join(OUT, "faces.csv"))))
idx = {(r["file"], int(r["face"])): i for i, r in enumerate(F)}
E = np.load(os.path.join(OUT, "faces.npy")); E /= np.linalg.norm(E, axis=1, keepdims=True)
base = {g: [idx[(f, i)] for f, i, gg, _ in REFS if gg == g] for g in ("grandmother", "grandfather")}
FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"
f_t, f_h, f_c = (ImageFont.truetype(FONT.replace("Arial", "Arial Bold"), 34),
                 ImageFont.truetype(FONT.replace("Arial", "Arial Bold"), 24), ImageFont.truetype(FONT, 19))

def assigned(j):
    sa, so = (E[base["grandmother"]] @ E[j]).max(), (E[base["grandfather"]] @ E[j]).max()
    return "→ grandma" if sa >= 0.40 and sa > so else "→ grandpa" if so >= 0.40 else "→ child"

def face(fn, i):
    r = F[idx[(fn, i)]]
    img = cv2.imread(os.path.join(CROPS, fn + ".jpg"))
    if int(r["rot"]):
        img = cv2.rotate(img, ROT[int(r["rot"])])
    x1, y1, x2, y2 = (float(r[k]) for k in ("x1", "y1", "x2", "y2"))
    cx, cy, s = (x1 + x2) / 2, (y1 + y2) / 2, 1.7 * max(x2 - x1, y2 - y1) / 2
    h, w = img.shape[:2]
    c = img[int(max(0, cy - s)):int(min(h, cy + s)), int(max(0, cx - s)):int(min(w, cx + s))]
    return Image.fromarray(cv2.cvtColor(c, cv2.COLOR_BGR2RGB)).resize((190, 190), Image.LANCZOS)

SECTIONS = [("FAMILY · grandma: #7 and the bride of #14, #16, #17, #18", "grandmother", (30, 140, 60)),
            ("FAMILY · grandpa: the groom of #14, #16, #17, #18", "grandfather", (30, 140, 60)),
            ("FAMILY · every face of #37, #40 and #44 (the arrow says who it looks most like)", "fam", (30, 140, 60)),
            ("NOT FAMILY · #1, #4, #5, #6 and the man in #25", "no", (200, 40, 40))]
COLS, TW, TH = 9, 210, 250
blocks = []
for title, g, col in SECTIONS:
    items = [(f, i, c) for f, i, gg, c in REFS if gg == g]
    rows = (len(items) + COLS - 1) // COLS
    blk = Image.new("RGB", (COLS * TW + 20, 46 + rows * TH), "white")
    d = ImageDraw.Draw(blk)
    d.rectangle([10, 6, COLS * TW + 10, 40], fill=col)
    d.text((20, 10), title, font=f_h, fill="white")
    for k, (f, i, c) in enumerate(items):
        x, y = 20 + (k % COLS) * TW, 50 + (k // COLS) * TH
        blk.paste(face(f, i), (x, y))
        d.rectangle([x - 2, y - 2, x + 191, y + 191], outline=col, width=3)
        d.text((x, y + 196), c, font=f_c, fill="black")
        d.text((x, y + 219), assigned(idx[(f, i)]) if g == "fam" else f, font=f_c,
               fill=(90, 90, 90))
    blocks.append(blk)
W = blocks[0].width
head = Image.new("RGB", (W, 70), "white")
ImageDraw.Draw(head).text((20, 18), "Reference faces for recognising the family", font=f_t, fill="black")
sheet = Image.new("RGB", (W, 70 + sum(b.height for b in blocks) + 10), "white")
y = 0
for b in [head] + blocks:
    sheet.paste(b, (0, y)); y += b.height
sheet.save(os.path.expanduser(os.environ.get("ALBUM_PROJECT", "~/album-project") + "/references.jpg"), quality=88)
print(sheet.size)
