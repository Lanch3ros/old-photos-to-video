#!/usr/bin/env python3
"""archivo_nombres.py : put the user's names on the archive's faces (local only, nothing judged by eye).

Where a name comes from, strongest first:
  1. what the user corrected in chat (nombres_grupos.CORRECCIONES), then their answers on the review
     page (archivo/revision-caras.csv in _faces), which override everything below;
  2. the groups the user named (nombres_grupos.py; in mixed groups only the photos they named);
  3. a match to the named faces (ArcFace cosine with the most alike face of each person, the
     not-recognised groups competing as "unknown" people):
       - a clear face with a strong, unambiguous match is named directly ("auto");
       - plausible matches, small / blurry / side-on faces, babies and a few special cases go to
         the review page ("revisar"), with suggestions;
       - everything else stays without a name.
Names of faces on copies and pieces that left the archive (2026-12-12) are carried to the same face on
the whole print (traslados.json, from archivo_traslados.py), with the standing they had. Faces of a crop
that was cut into its prints count as faces of the print they are on (caras-piezas.json).
Rules from the photos' own writing: the eldest child's birth date (from birthday captions) and the
children were born after the wedding, so none of them is suggested for a photo whose known
(not estimated) date is earlier. Faces the user marked "not family" for the video are never given
the grandparents', children's or grandchild's names. A name is used once per photo, except in
crops that hold several prints.

Writes _faces/archivo/caras-nombres.json (one record per face) and prints a summary.

    venv/bin/python archivo_nombres.py
"""
import csv
import json
import os
import sys
from collections import Counter, defaultdict

import numpy as np

import nombres_grupos as N

HOME = os.path.expanduser(os.environ.get("ALBUM_PROYECTO", "~/album-proyecto"))
DATA = os.path.join(HOME, "_faces", "archivo")
TRABAJO = os.path.join(HOME, "archivo", "_trabajo")
sys.path.insert(0, TRABAJO)
import clasificacion as K  # noqa: E402

GOOD = dict(iod=22, score=0.6, blur=20, yaw=1.5)      # same "clear face" test as archivo_grupos.py
AUTO, MARGIN, AGREE = 0.45, 0.08, 3                   # direct naming: score, lead, top-5 agreement
REVIEW, NEAR_UNKNOWN = 0.38, 0.05       # below 0.38 most matches are strangers (no-sé groups: 4% above)
BABY = 0.45                                           # like the unnamed babies of group 10
HIJO_1_BORN = "1970-01-01"   # the eldest child's birth date (set yours)
ANSWERS = os.path.join(DATA, "revision-caras.csv")

# Babies whose photo says how old they are (birthday captions such as "(1 año)"): only suggestions,
# the user confirms them. e.g. {"A2-001-3": [N.HIJO_1]}
TEXTO = {}
# A mixed group whose photos the user named by hand: photo -> (suggestions, reason shown on the page)
GRUPO36 = {}


def load():
    rows = list(csv.DictReader(open(os.path.join(DATA, "caras.csv"))))
    E = np.load(os.path.join(DATA, "caras.npy")).astype(np.float32)
    E /= np.linalg.norm(E, axis=1, keepdims=True)
    return rows, E


def clear(r):
    return (float(r["iod"]) >= GOOD["iod"] and float(r["score"]) >= GOOD["score"] and
            float(r["blur"]) >= GOOD["blur"] and abs(float(r["yaw"])) <= GOOD["yaw"])


def upright_box(r):
    """Face box in the file as it is (upright); faces found on a turned copy are turned back."""
    x1, y1, x2, y2 = (float(r[k]) for k in ("x1", "y1", "x2", "y2"))
    W, H, rot = float(r["img_w"]), float(r["img_h"]), int(r["rot"])
    if rot == 90:            # found turned clockwise: x0 = y', y0 = W' - x'
        return [y1, W - x2, y2, W - x1], (H, W)
    if rot == 270:           # turned counter-clockwise: x0 = H' - y', y0 = x'
        return [H - y2, x1, H - y1, x2], (H, W)
    if rot == 180:
        return [W - x2, H - y2, W - x1, H - y1], (W, H)
    return [x1, y1, x2, y2], (W, H)


def answers():
    out = {}
    if os.path.exists(ANSWERS):
        for r in csv.DictReader(open(ANSWERS, encoding="utf-8")):
            out[r["cara"]] = r
    return out


def main():
    rows, E = load()
    fechas = json.load(open(os.path.join(TRABAJO, "fechas.json")))
    groups = json.load(open(os.path.join(DATA, "grupos.json")))["grupos"]
    keys = [f"{r['file']}:{r['face']}" for r in rows]
    pieza = {}
    if os.path.exists(os.path.join(DATA, "caras-piezas.json")):
        pieza = json.load(open(os.path.join(DATA, "caras-piezas.json")))
    files = np.array([pieza.get(k, r["file"]) for k, r in zip(keys, rows)])   # the print each face is on

    # 1. labels from the named groups; unknown groups become "unknown people" that compete in matching
    label, origin = [None] * len(rows), [None] * len(rows)
    for i, k in enumerate(keys):
        g = groups.get(k)
        if g is None:
            continue
        if g in N.GRUPOS:
            label[i], origin[i] = N.GRUPOS[g], f"grupo {g}"
        elif g in N.MEZCLA and rows[i]["file"] in N.MEZCLA[g]:
            label[i], origin[i] = N.MEZCLA[g][rows[i]["file"]], f"grupo {g} (mezcla)"
        else:
            label[i], origin[i] = f"?{g}", f"grupo {g}"
    refs = np.array([i for i, l in enumerate(label) if l is not None])
    ref_label = np.array([label[i] for i in refs])
    ref_file = files[refs]
    classes = sorted(set(ref_label))
    cidx = {c: k for k, c in enumerate(classes)}
    ref_class = np.array([cidx[c] for c in ref_label])
    named_class = np.array([not c.startswith("?") for c in classes])
    S = E @ E[refs].T

    def dated_before_hijo_1(fn):
        """The photo's date is known (written on it or on a related item, not estimated) and earlier."""
        f = fechas.get(fn, {})
        return not (f.get("origen") or "estimada").startswith("estimada") and \
            (f.get("fecha") or "9999") < HIJO_1_BORN[:len(f.get("fecha") or "")]

    no_family = set(json.load(open(os.path.join(DATA, "grupos.json")))["refs"].get("no", []))
    core = [N.ABUELO, N.ABUELA, *N.HIJOS, N.NIETO]

    def class_scores(i):
        s = S[i].copy()
        if files[i] not in K.VARIAS:
            s[ref_file == files[i]] = -1                   # other faces of the same print are other people
        s[refs == i] = -1
        best = np.full(len(classes), -1.0)
        np.maximum.at(best, ref_class, s)
        if dated_before_hijo_1(files[i]):
            for h in N.HIJOS:
                if h in cidx:
                    best[cidx[h]] = -1
        if keys[i] in no_family:                 # the user said earlier this face is not the family
            for h in core:
                if h in cidx:
                    best[cidx[h]] = -1
        top5 = ref_class[np.argsort(-s)[:5]]
        most = {}
        for k in np.argsort(-s)[:400]:
            most.setdefault(classes[ref_class[k]], keys[refs[k]])
        return best, top5, most

    recs = []
    for i, r in enumerate(rows):
        box, size = upright_box(r)
        rec = {"cara": keys[i], "file": r["file"], "face": int(r["face"]), "box": [round(v) for v in box],
               "size": [int(size[0]), int(size[1])], "clara": clear(r), "iod": float(r["iod"]),
               "estado": "sin nombre", "nombre": "", "origen": "", "sugerencias": [], "motivo": "",
               "s1": None, "margen": None}
        best, top5, most = class_scores(i)
        order = np.argsort(-best)
        c1, s1 = classes[order[0]], float(best[order[0]])
        s2 = float(best[order[1]])
        named = [(classes[k], float(best[k])) for k in order if named_class[k] and best[k] > 0][:6]
        unknown_best = max([float(best[k]) for k in range(len(classes)) if not named_class[k]] or [-1])
        rec["s1"], rec["margen"] = round(s1, 3), round(s1 - s2, 3)
        lab = label[i]
        if lab and not lab.startswith("?"):
            rec.update(estado="grupo", nombre=lab, origen=origin[i])
        elif lab == "?10" or (lab is None and c1 == "?10" and s1 >= BABY):
            sug = TEXTO.get(r["file"], [])           # likeness tells babies apart badly: not used for them
            year = fechas.get(files[i], {}).get("anio") or 0
            usual = ([] if dated_before_hijo_1(files[i]) or keys[i] in no_family else N.HIJOS) + \
                    ([N.NIETO] if year >= 1985 else [])
            sug = list(dict.fromkeys(sug + usual))[:6]
            rec.update(estado="revisar", sugerencias=sug, origen=origin[i] or "",
                       motivo="bebé" + (" (grupo 10: dijiste «no sé»)" if lab == "?10" else ""))
            if r["file"] in TEXTO:
                rec["motivo"] += "; sugerencia por lo escrito en la foto"
        elif lab == "?36":
            sug, why = GRUPO36.get(r["file"], ([], "Grupo 36 (mezcla): no dijiste quién es esta cara."))
            rec.update(estado="revisar", origen=origin[i], motivo=why,
                       sugerencias=list(dict.fromkeys(sug + [n for n, s in named
                                                             if s >= max(0.28, named[0][1] - 0.10)]))[:4])
        elif lab is None and named:
            n1, sn = named[0]
            agree = int((top5 == cidx[n1]).sum())
            if rec["clara"] and c1 == n1 and s1 >= AUTO and s1 - s2 >= MARGIN and agree >= AGREE:
                rec.update(estado="auto", nombre=n1, origen=f"parecido {s1:.2f} con sus caras")
            elif sn >= REVIEW and sn >= unknown_best - NEAR_UNKNOWN:
                why = [] if rec["clara"] else ["cara pequeña o borrosa" if float(r["iod"]) < GOOD["iod"] or
                                               float(r["blur"]) < GOOD["blur"] else "cara de lado o poco nítida"]
                if c1 != n1:
                    why.append("se parece también a alguien que no reconociste")
                elif s1 - s2 < MARGIN:
                    why.append("se parece a dos personas")
                rec.update(estado="revisar", sugerencias=[n for n, s in named if s >= max(0.28, sn - 0.10)][:4],
                           motivo="; ".join(why) or "parecido no muy alto")
        rec["parecida"] = {n: most[n] for n in rec["sugerencias"] + [rec["nombre"]] if n in most}
        recs.append(rec)

    # 1b. names carried from copies and pieces that left the archive: the same face on the whole print
    #     takes the name it had there, with the same standing, unless a named group gives it another
    #     (then both are listed as a disagreement and the group's name stays)
    by_key = {rec["cara"]: rec for rec in recs}
    rank = {"revisado": 0, "grupo": 1, "auto": 2}
    carried, disagree = 0, []
    tpath = os.path.join(DATA, "traslados.json")
    for t in sorted(json.load(open(tpath)) if os.path.exists(tpath) else [], key=lambda t: rank.get(t["estado"], 3)):
        rec = by_key.get(t["a"])
        if rec is None:
            continue
        if rec.get("trasladado") or (rec["estado"] == "grupo" and rec["nombre"] != t["nombre"]):
            if rec["nombre"] != t["nombre"]:
                disagree.append(f"{t['a']}: {rec['nombre']} / {t['nombre']} (de {t['de']})")
            continue
        if rec["estado"] == "auto" and t["estado"] == "auto":
            continue
        if rec["estado"] != "grupo":
            what = "una copia" if t["por"] == "copia" else "un trozo"
            rec.update(estado=t["estado"], nombre=t["nombre"], sugerencias=[], motivo="",
                       origen=f"la misma cara en {t['de'].split(':')[0]}, {what} que ya no está en el archivo")
            carried += 1
        rec["trasladado"] = t["de"]

    # 2. a name once per print: a direct match that repeats a name already in the photo goes to review
    by_file = defaultdict(list)
    for i, rec in enumerate(recs):
        by_file[files[i]].append(rec)
    for fn, rs in by_file.items():
        if fn in K.VARIAS:
            continue
        taken = {r["nombre"] for r in rs if r["estado"] in ("grupo", "revisado")}
        for r in sorted([r for r in rs if r["estado"] == "auto"], key=lambda r: -r["s1"]):
            if r["nombre"] in taken:
                r.update(estado="revisar", sugerencias=[r["nombre"]], nombre="",
                         motivo=f"{r['nombre']} ya está en esta foto por otra cara")
            else:
                taken.add(r["nombre"])

    # 3. the user's answers win (what was proposed is kept, for the review page)
    ans = answers()
    for rec in recs:
        rec["propuesta"], rec["nombre_propuesto"] = rec["estado"], rec["nombre"]
        a = ans.get(rec["cara"])
        if not a:
            continue
        if a["respuesta"] == "nombre" and a["nombre"].strip():
            rec.update(estado="revisado", nombre=a["nombre"].strip(), origen="confirmado en la revisión")
        elif a["respuesta"] in ("no", "no-cara"):
            rec.update(estado="revisado-no" if a["respuesta"] == "no" else "no es cara", nombre="",
                       origen="revisión")

    # 4. what the user corrected in chat after the review wins over the page
    for rec in recs:
        if rec["cara"] in N.CORRECCIONES:
            n = N.CORRECCIONES[rec["cara"]]
            rec.update(estado="revisado" if n else "revisado-no", nombre=n or "", origen="corregido por ti")

    json.dump(recs, open(os.path.join(DATA, "caras-nombres.json"), "w"), ensure_ascii=False, indent=0)
    c = Counter(r["estado"] for r in recs)
    named = [r for r in recs if r["nombre"]]
    print("faces:", len(recs), dict(c))
    print("photos with a name:", len({r["file"] for r in named}), "people:", len({r["nombre"] for r in named}))
    print("names carried from copies and pieces:", carried, "; disagreements:", disagree or "none")
    print("to review:", c["revisar"], Counter(r["motivo"].split(";")[0].split(" (")[0] for r in recs
                                               if r["estado"] == "revisar").most_common())


if __name__ == "__main__":
    main()
