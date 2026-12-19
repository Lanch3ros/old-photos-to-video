"""classification.py : decisions taken by eye on the review sheets, used by build.py (template).

Only what a crop is (photo, document, object, scrap) and which way up it goes; nothing about who
is in it. Crop names are the splitter's: {album}-{page:03d}-{n}. Every table starts empty here:
fill it in for your own albums.
"""
import json as _json
import os as _os

_HERE = _os.path.dirname(_os.path.abspath(__file__))


def _load(name):
    p = _os.path.join(_HERE, name)
    return _json.load(open(p, encoding="utf-8")) if _os.path.exists(p) else {}


# Scraps from the splitting (table edges, green cloth, spiral bindings, blank paper, thin slivers):
# not photos, left out of the archive (they stay in crops/). e.g. set("A1-022-1 A4-002-1".split())
EXCLUDE = set()
# Kept, but they are not album photos
OBJECT = set()          # cameras, keepsakes, wrappers
DOCUMENT = set()        # letters, cards, newspaper cuttings
# Kept as they are and listed: several prints in one crop, or only part of a print
MULTI = set()
INCOMPLETE = set()
DAMAGE = {}             # e.g. {"A1-009-3": "torn corner: the background shows through the hole"}

# Turn after the crop's own EXIF orientation (degrees clockwise), checked on all four turns
ROTATION = {}           # e.g. {"A1-023-1": 180, "A2-013-3": 90}

# Colour / black-and-white decisions where the measure is wrong: name -> "mono" | "color"
KIND = {}

# Edges fixed by eye: share of each side cut away, measured on the finished upright photo
# (t / b / l / r = top / bottom / left / right). e.g. {"A1-048-1": {"t": 0.11}}
TRIM = {}
# Prints cut again from the shot with corners read by eye (context-view pixels, as in geometry.json:
# top-left, top-right, bottom-right, bottom-left)
CORNERS = {}
JOINED = {}             # a print the splitter cut in two: dropped half -> kept half
EXCLUDE |= set(JOINED)
NOTE = {}               # seen by eye and left as they are, with the reason

# Faded colour the gentle restoration only partly corrects (offered three colour versions)
FADED = set()

# Crops holding several prints, cut into one file per print (pieces.json: corners as shares of the
# finished upright crop, top-left, top-right, bottom-right, bottom-left; "rotation" in degrees clockwise;
# see examples/pieces.example.json). The crop itself is no longer an archive photo: its prints are
# <name>a, <name>b, ...
PIECES = _load("pieces.json")
PIECE_OF = {p["name"]: n for n, ps in PIECES.items() for p in ps}
INCOMPLETE |= {p["name"] for ps in PIECES.values() for p in ps if p["note"] == "incomplete"}

# Copies of a print that is whole in another archive photo (matched with SIFT, checked by eye):
# copy -> whole print. Left out, the whole one stays.
DUPLICATE = {}
EXCLUDE |= set(DUPLICATE)

# Prints cut straight from the album shot (shots.json): "new" = a print the cropper never cut out,
# "document" = a letter or card it left out, "recrop" = an archive photo whose crop had cut off part
# of the print, "incomplete", "straightened". Corners in full-resolution shot pixels.
SHOT = _load("shots.json")
DOCUMENT |= {n for n, t in SHOT.items() if t["class"] == "document"}
INCOMPLETE |= {n for n, t in SHOT.items() if t["class"] == "incomplete"}

# Strips the cropper cut from those prints and that were already left out as scraps: strip -> print
SLIVER_OF = {}
# Pieces once cut from a crop with several prints and later dropped because the print is whole elsewhere
DROPPED = _load("pieces-dropped.json")

# Torn newspaper cuttings: the album page seen around their torn edges is set to plain white
# (build.alpha_background). name -> "dark" | "green" (the page colour)
FILL = {}
