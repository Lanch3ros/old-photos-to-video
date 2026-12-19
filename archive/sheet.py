"""sheet.py : quick labelled contact sheet for review. python sheet.py out.jpg cell cols path:label ..."""
import sys
from PIL import Image, ImageDraw, ImageFont, ImageOps
out, cell, cols = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
args = sys.argv[4:]
if len(args) == 1 and args[0].startswith('@'):      # @file: one path::label per line
    args = [l for l in open(args[0][1:]).read().splitlines() if l.strip()]
items = [a.split('::', 1) for a in args]
f = ImageFont.truetype('/System/Library/Fonts/Supplemental/Arial.ttf', max(14, cell // 18))
rows = (len(items) + cols - 1) // cols
sheet = Image.new('RGB', (cols * (cell + 8) + 8, rows * (cell + 30) + 8), 'white'); d = ImageDraw.Draw(sheet)
for i, (path, label) in enumerate(items):
    x, y = 8 + (i % cols) * (cell + 8), 8 + (i // cols) * (cell + 30)
    im = ImageOps.exif_transpose(Image.open(path)).convert('RGB'); im.thumbnail((cell, cell))
    d.rectangle([x, y, x + cell - 1, y + cell - 1], fill=(235, 235, 235))
    sheet.paste(im, (x + (cell - im.width) // 2, y + (cell - im.height) // 2))
    d.text((x + 2, y + cell + 3), label, font=f, fill='black')
sheet.save(out, quality=85); print(out, sheet.size)
