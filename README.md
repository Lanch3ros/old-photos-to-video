# old-photos-to-video

Tools for turning phone photos of old family albums into clean, individual
prints, ready to edit into a slideshow video.

## split_pages.py

Takes photos of album pages (dark paper with prints glued on, or light
magnetic-album pages) or of a few loose prints, shot on a bright green
background, and cuts out every print: perspective-corrected, trimmed,
turned upright, saved as JPG.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python split_pages.py ~/path/to/camera ~/path/to/crops --debug
```

`IN_DIR` holds one subfolder per album (`A1/`, `A2/`, ...) with the HEIC or
JPG shots. Everything is written to `OUT_DIR`:

| Output | What it is |
| --- | --- |
| `{album}-{page:03d}-{n}.jpg` | one print; `album` is the subfolder name, `page` the shot's order by capture time, `n` the print's place on the page (rows, then left to right) |
| `_review/` | crops that look like blank white paper, e.g. a handwritten album separator sheet |
| `manifest.csv` | one row per crop: file, source shot, album, page, n, width, height, rotation, flags |
| `summary.txt` | the summary printed at the end of a run |
| `_debug/` | with `--debug`: one small overlay per shot showing what was found |

Crops are JPEG quality 95, converted to sRGB, with no EXIF, GPS or ICC data.
Running again into the same `OUT_DIR` first deletes the crops listed in the
old manifest.

### Flags

| Flag | Meaning |
| --- | --- |
| `split` | the print touched a neighbour and was cut apart from it |
| `irregular` | the outline isn't a clean rectangle (torn, or a dark area merged with the page): check the crop |
| `strip` | long and thin: a contact strip, or two prints that stayed together |
| `edge` | touches the edge of the shot, so it may be cut off |
| `large` | far bigger than the album's typical print: often several prints that touch and stayed together |
| `overlap` | its box overlaps another print's box |
| `no_faces` | no faces found, so it was left as shot |
| `rotation_uncertain` | two orientations had similar face scores |
| `separator` | mostly blank white paper (saved in `_review/`) |

In the overlays, green boxes are fine, red boxes carry a flag, orange boxes
were rejected (too small or not print-shaped). The dot marks the corner that
becomes the top left of the crop before rotation.

### How it works

1. Each shot is read at full resolution (EXIF orientation applied) and a
   2000 px copy is used for detection.
2. The green paper is keyed out by colour direction in Lab, so shadows on
   it still count as green. The table or a shadow along the image border
   is keyed out by its own colour. Anything that is mostly one solid block
   of green (the sheet showing beside an open album) is not a print.
3. What's left is either an album page or a loose item. The page paper is
   found by a flood fill that follows the paper's slow brightness drift
   (lamp falloff, sheen) but stops at any edge; whatever it can't reach is
   a print, and holes inside prints are filled so dark areas don't split
   them. The fill starts from:
   - the darker side of the page's outline, for black or charcoal paper;
   - the outline's light tone, for a light sheet lying on the green;
   - flat, light, ribbed areas anywhere on the page, for a magnetic album
     lying open on the table (its outline is cover and shadow). The ribs
     are flattened by a grey closing first. Here the prints' white
     borders count as paper, so those crops hold the picture without its
     border.

   A letter or document (light, no ribs) is kept whole as one item.
4. Prints that touch are cut apart along straight lines that run over
   visible paper, a dark gap between them, or a sharp edge between two
   prints. On a dark page the gap must be as dark as the paper, so a wire
   or a crane boom inside a picture doesn't count; a gap wider than a
   hairline (up to about 1% of the shot) only counts if the cut also
   crosses a stretch of paper, as prints that touch leave a notch of page
   showing while a dark band inside a picture, or a tear, doesn't. A cut
   that would leave a thin strip needs paper along half its length. Each
   side of a cut can hold several prints, and each is kept. Thin
   attachments (a crease, a strip of tape) are trimmed off a print.
5. Each print's four edges are fitted with RANSAC, which ignores torn
   corners and scraps of paper; the corners are mapped back to the full
   image, which is warped to a rectangle and trimmed by 0.5%.
6. Each crop is tried at 0/90/180/270 degrees with a local face detector
   (Apple Vision on macOS, OpenCV's Haar cascade elsewhere) and kept in the
   orientation with the most upright faces.

Shots are processed in parallel on all CPU cores.

### Limitations

- Open magnetic albums are the hardest case: white or textured areas of a
  picture can be taken for paper, which bites into the crop or splits it.
  Those crops are usually flagged `irregular`; check the shot's overlay.
- Prints that touch with no gap and no visible seam, or that lie partly
  on top of each other, stay together; such crops are usually flagged
  `large`, `strip` or `irregular`.
- Objects such as cameras, and wrappers or other memorabilia, aren't
  prints: they may be cropped roughly, or not at all.

## Privacy

- Everything runs locally; nothing is uploaded and no network calls are made.
- The original photos are only ever opened for reading, and `OUT_DIR` may
  not be inside `IN_DIR`.
- Photos and outputs never belong in this repository: `.gitignore` excludes
  image files, `crops/`, `_debug/`, `_review/`, `manifest.csv` and
  `summary.txt`.
