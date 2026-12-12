"""personas.py : write who is in each photo into the archive (step 5).

The names on each photo's faces come from _faces/archivo/caras-nombres.json (archivo_nombres.py:
the user's group names, faces named by likeness and the answers on the review page). They go into
  - XMP: Iptc4xmpExt:PersonInImage, dc:subject (keywords) and mwg-rs face regions with the name;
  - IPTC keywords (2:25);
  - Finder tags, one per person (other Finder tags the photo has are kept);
  - archivo/personas.csv, the index (one row per photo, people from left to right).
metadatos.escribir rewrites the whole record, so the date, description, title and keywords of
fechas.json are written again with the people. The picture data is copied byte for byte.

Names put on or taken off by hand in the Finder count too: a known person's tag that this script
did not set (personas-etiquetas.json remembers what it set) is a person added by hand, and a tag it
set that is gone was taken off by hand. Both are kept in personas-a-mano.json, so they survive any
later run; added names go into the metadata and the index without a face region (which face is
theirs is not known). Tags that are not a known person's name are left as they are.

    python personas.py            # all photos (files already right are left alone), with a check
"""
import csv
import json
import os
import unicodedata
from pathlib import Path

import cv2
import numpy as np
from Foundation import NSURL, NSURLTagNamesKey
from PIL import Image

import metadatos as M

HERE = Path(os.path.dirname(os.path.abspath(__file__)))
ARCHIVO = HERE.parent
FOTOS = ARCHIVO / "fotos"
CARAS = Path(os.path.expanduser(os.environ.get("ALBUM_PROYECTO", "~/album-proyecto") + "/_faces/archivo/caras-nombres.json"))
NAMED = ("grupo", "auto", "revisado")
PUESTAS = HERE / "personas-etiquetas.json"       # the person tags this script set last time, per photo
A_MANO = HERE / "personas-a-mano.json"           # names added or taken off by hand in the Finder
COLUMNA = "personas (de izquierda a derecha)"


def nfc(s):
    return unicodedata.normalize("NFC", s)


def finder_tags(path):
    """The photo's Finder tags, composed (NFC): macOS hands them back decomposed (é as e + accent)."""
    ok, tags, err = NSURL.fileURLWithPath_(str(path)).getResourceValue_forKey_error_(None, NSURLTagNamesKey, None)
    return [unicodedata.normalize("NFC", str(t)) for t in (tags or [])]


def set_finder_tags(path, tags):
    ok, err = NSURL.fileURLWithPath_(str(path)).setResourceValue_forKey_error_(tags, NSURLTagNamesKey, None)
    if not ok:
        raise RuntimeError(f"Finder tags not set on {path}: {err}")


def a_piezas(faces):
    """Faces found on a crop that was later cut into its prints (construir.py, clasificacion.PIEZAS) go to
    the print their centre is on, with the box carried into that print; faces on no print are dropped
    (they are on a part of the crop that is not a print of its own) and listed if they had a name."""
    by_parent = {}
    for r in json.load(open(HERE / "construccion.json")):
        if r.get("pieza_de"):
            by_parent.setdefault(r["pieza_de"], []).append(r)
    lost = []
    for parent, ps in by_parent.items():
        for f in faces.pop(parent, []):
            x1, y1, x2, y2 = f["box"]
            best = None
            for r in ps:
                if [r["ancho_madre"], r["alto_madre"]] != list(f["size"]):
                    raise RuntimeError(f"{parent}: face boxes are for {f['size']}, the crop was cut at "
                                       f"{[r['ancho_madre'], r['alto_madre']]}")
                g, W, H = r["giro_pieza"], r["ancho"], r["alto"]
                w0, h0 = (W, H) if g in (0, 180) else (H, W)
                M = cv2.getPerspectiveTransform(np.float32(r["cuad"]),
                                                np.float32([[0, 0], [w0, 0], [w0, h0], [0, h0]]))
                pts = cv2.perspectiveTransform(np.float32([[x1, y1], [x2, y1], [x2, y2], [x1, y2]]).reshape(-1, 1, 2),
                                               M).reshape(4, 2)
                x, y = pts[:, 0], pts[:, 1]
                x, y = {0: (x, y), 90: (h0 - y, x), 180: (w0 - x, h0 - y), 270: (y, w0 - x)}[g]
                cx, cy = (x.min() + x.max()) / 2, (y.min() + y.max()) / 2
                depth = min(cx, cy, W - cx, H - cy)
                if depth > 0 and (best is None or depth > best[0]):
                    box = [float(max(0, x.min())), float(max(0, y.min())), float(min(W, x.max())), float(min(H, y.max()))]
                    best = (depth, dict(f, file=r["file"], box=box, size=[W, H]))
            if best:
                faces.setdefault(best[1]["file"], []).append(best[1])
            elif f.get("nombre"):
                lost.append(f"{f['cara']} {f['nombre']}")
    return faces, lost


def people(faces):
    """Named faces left to right (box centre), the names once each, and their regions."""
    named = sorted((f for f in faces if f["estado"] in NAMED and f["nombre"]),
                   key=lambda f: (f["box"][0] + f["box"][2]) / 2)
    names = list(dict.fromkeys(f["nombre"] for f in named))
    regions = []
    for f in named:
        W, H = f["size"]
        x1, y1, x2, y2 = f["box"]
        x1, y1, x2, y2 = max(0, x1), max(0, y1), min(W, x2), min(H, y2)
        regions.append({"nombre": f["nombre"], "x": (x1 + x2) / 2 / W, "y": (y1 + y2) / 2 / H,
                        "w": (x2 - x1) / W, "h": (y2 - y1) / H})
    return names, regions


def main():
    fechas = json.load(open(HERE / "fechas.json"))
    faces = {}
    for f in json.load(open(CARAS)):
        faces.setdefault(f["file"], []).append(f)
    faces, lost = a_piezas(faces)
    everyone = {unicodedata.normalize("NFC", n) for n in
                {f["nombre"] for fs in faces.values() for f in fs if f["nombre"]} |
                {f["nombre_propuesto"] for fs in faces.values() for f in fs if f.get("nombre_propuesto")} |
                set(json.load(open(HERE / "personas-nombres.json")) if (HERE / "personas-nombres.json").exists() else [])}
    if PUESTAS.exists():
        puestas = json.load(open(PUESTAS))
    else:      # first run with this file: the last run's index holds exactly the tags it set (checked then)
        puestas = {r["archivo"]: [x for x in r[COLUMNA].split("; ") if x]
                   for r in csv.DictReader(open(ARCHIVO / "personas.csv", encoding="utf-8"))}
    a_mano = json.load(open(A_MANO)) if A_MANO.exists() else {}
    paths = sorted(FOTOS.glob("A?/*.jpg"))
    rows, problems, written, new_hand = [], [], [], []
    for path in paths:
        name = path.stem
        fs = faces.get(name, [])
        names, regions = people(fs)
        for f in fs:
            with Image.open(path) as im:
                if list(im.size) != f["size"]:
                    raise RuntimeError(f"{name}: face boxes are for {f['size']}, the photo is {im.size}")
            break
        before = finder_tags(path)
        mine = [nfc(t) for t in puestas.get(name, [])]
        m = a_mano.setdefault(name, {"añadidas": [], "quitadas": []})
        for t in before:                                  # a known person's tag this script did not set
            if t in everyone and t not in mine and t not in m["añadidas"]:
                m["añadidas"].append(t)
                new_hand.append(f"{name} +{t}")
                if t in m["quitadas"]:
                    m["quitadas"].remove(t)
        for t in mine:                                    # a tag it set that is gone: taken off by hand
            if t not in before and t not in m["quitadas"]:
                m["quitadas"].append(t)
                new_hand.append(f"{name} -{t}")
                if t in m["añadidas"]:
                    m["añadidas"].remove(t)
        names = [n for n in names if n not in m["quitadas"]]
        regions = [r for r in regions if r["nombre"] not in m["quitadas"]]
        by_hand = [n for n in m["añadidas"] if n not in names]
        names += by_hand
        keep = list(dict.fromkeys(t for t in before if t not in everyone))   # tags that are not people
        d = fechas[name]
        rec = {"fecha": d["fecha"], "hora": d["hora"], "descripcion": d["descripcion"], "titulo": d["titulo"],
               "palabras": list(dict.fromkeys(d["palabras"] + names)), "personas": names, "regiones": regions}
        if M.escribir(path, rec):                                        # a new file: tags go with the old
            written.append(path)
            before = []
        if before != keep + names:
            set_finder_tags(path, keep + names)
        puestas[name] = names
        got = M.leer(path)
        if got.get("xmp_personas") != [M.escape(n) for n in names] or \
                len(got.get("xmp_regiones", [])) != len(regions) or \
                not set(names) <= set(got.get("iptc_palabras", [])) or finder_tags(path) != keep + names or \
                got.get("xmp_descripcion") is None or got.get("iptc_fecha", "")[:4] != d["fecha"][:4]:
            problems.append(name)
        unnamed = sum(1 for f in fs if f["estado"] not in NAMED)
        pending = sum(1 for f in fs if f["estado"] == "revisar")
        rows.append([name, name[:2], d["fecha"], "; ".join(names), len(regions), unnamed, pending,
                     "; ".join(by_hand), "; ".join(m["quitadas"])])
    with open(ARCHIVO / "personas.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["archivo", "album", "fecha", COLUMNA, "caras_con_nombre", "caras_sin_nombre",
                    "caras_por_revisar", "añadidas_a_mano_en_el_finder", "quitadas_a_mano_en_el_finder"])
        w.writerows(rows)
    with_people = sum(1 for r in rows if r[3])
    (HERE / "personas-reescritas.txt").write_text("".join(f"{p}\n" for p in written))
    json.dump(sorted(everyone), open(HERE / "personas-nombres.json", "w"), ensure_ascii=False, indent=0)
    json.dump({k: v for k, v in puestas.items() if k in {p.stem for p in paths}}, open(PUESTAS, "w"),
              ensure_ascii=False, indent=0)
    json.dump({k: v for k, v in a_mano.items() if v["añadidas"] or v["quitadas"]}, open(A_MANO, "w"),
              ensure_ascii=False, indent=1)
    print(f"{len(rows)} photos, {with_people} with people; {len(written)} files rewritten "
          f"(list in personas-reescritas.txt); changed by hand in the Finder: {new_hand or 'nothing new'}; "
          f"problems: {problems or 'none'}; named faces on no print of a split crop: {lost or 'none'}")


if __name__ == "__main__":
    main()
