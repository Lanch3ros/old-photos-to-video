"""clasificacion.py : decisions taken by eye on the review sheets, used by construir.py (template).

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
EXCLUIR = set()
# Kept, but they are not album photos
OBJETO = set()          # cameras, keepsakes, wrappers
DOCUMENTO = set()       # letters, cards, newspaper cuttings
# Kept as they are and listed: several prints in one crop, or only part of a print
VARIAS = set()
INCOMPLETA = set()
DANO = {}               # e.g. {"A1-009-3": "esquina rota: se ve el fondo por el hueco"}

# Turn after the crop's own EXIF orientation (degrees clockwise), checked on all four turns
GIRO = {}               # e.g. {"A1-023-1": 180, "A2-013-3": 90}

# Colour / black-and-white decisions where the measure is wrong: name -> "mono" | "color"
TIPO = {}

# Edges fixed by eye: share of each side cut away, measured on the finished upright photo
# (t / b / l / r = top / bottom / left / right). e.g. {"A1-048-1": {"t": 0.11}}
RECORTE = {}
# Prints cut again from the shot with corners read by eye (context-view pixels, as in geometria.json:
# top-left, top-right, bottom-right, bottom-left)
ESQUINAS = {}
UNIDA = {}              # a print the splitter cut in two: dropped half -> kept half
EXCLUIR |= set(UNIDA)
NOTA = {}               # seen by eye and left as they are, with the reason

# Faded colour the gentle restoration only partly corrects (offered three colour versions)
DESVAIDA = set()

# Crops holding several prints, cut into one file per print (piezas.json: corners as shares of the
# finished upright crop, top-left, top-right, bottom-right, bottom-left; "giro" in degrees clockwise;
# see ejemplos/piezas.ejemplo.json). The crop itself is no longer an archive photo: its prints are
# <name>a, <name>b, ...
PIEZAS = _load("piezas.json")
PIEZA_DE = {p["nombre"]: n for n, ps in PIEZAS.items() for p in ps}
INCOMPLETA |= {p["nombre"] for ps in PIEZAS.values() for p in ps if p["nota"] == "incompleta"}

# Copies of a print that is whole in another archive photo (matched with SIFT, checked by eye):
# copy -> whole print. Left out, the whole one stays.
DUPLICADA = {}
EXCLUIR |= set(DUPLICADA)

# Prints cut straight from the album shot (tomas.json): "nueva" = a print the cropper never cut out,
# "documento" = a letter or card it left out, "recorte" = an archive photo whose crop had cut off part
# of the print, "incompleta", "enderezada". Corners in full-resolution shot pixels.
TOMA = _load("tomas.json")
DOCUMENTO |= {n for n, t in TOMA.items() if t["clase"] == "documento"}
INCOMPLETA |= {n for n, t in TOMA.items() if t["clase"] == "incompleta"}

# Strips the cropper cut from those prints and that were already left out as scraps: strip -> print
TROZO_DE = {}
# Pieces once cut from a crop with several prints and later dropped because the print is whole elsewhere
QUITADA = _load("piezas-quitadas.json")

# Torn newspaper cuttings: the album page seen around their torn edges is set to plain white
# (construir.alpha_fondo). name -> "oscuro" | "verde" (the page colour)
RELLENO = {}
