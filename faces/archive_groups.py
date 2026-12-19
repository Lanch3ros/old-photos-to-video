#!/usr/bin/env python3
"""Group the archive's faces by person (local only) and draw numbered sheets to name the groups.

Clear faces (eyes far enough apart, sharp, not side-on) are grouped by constrained single linkage on
ArcFace cosine similarity (see cluster); two faces from the same photo are never put together. A
person can end up in several groups (as a child and as an adult): the user gives each group a name.
Each row of a sheet shows up to 8 faces of the group, spread over the years (dates step).
Suggestions come only from the user's earlier answers (refs.py): a group holding the reference
faces of the grandmother or grandfather says so; nothing is judged by looking at faces.

Writes _faces/archive/groups.json (face -> group), archive/face-groups.csv and the sheets
archive/review/face-groups-NN.jpg.

    venv/bin/python archive_groups.py [--threshold 0.45] [--try]
"""
import argparse
import csv
import json
import os
import re
from collections import Counter, defaultdict

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from refs import REFS

HOME = os.path.expanduser(os.environ.get("ALBUM_PROJECT", "~/album-project"))
FACES = os.path.join(HOME, "_faces")
DATA = os.path.join(FACES, "archive")
ARCH = os.path.join(HOME, "archive")
PHOTOS = os.path.join(ARCH, "photos")
DATES = os.path.join(ARCH, "_work", "dates.json")
GOOD = dict(iod=22, score=0.6, blur=20, yaw=1.5)
SAMPLES, THUMB, PER_SHEET = 8, 112, 15
MIN_PHOTOS = 3          # smaller groups are left for the tagging step (matched to named groups, reviewed)
FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"


def load():
    rows = list(csv.DictReader(open(os.path.join(DATA, "faces.csv"))))
    E = np.load(os.path.join(DATA, "faces.npy")).astype(np.float32)
    E /= np.linalg.norm(E, axis=1, keepdims=True)
    return rows, E


def good_mask(rows):
    f = lambda k: np.array([float(r[k]) for r in rows])
    return (f("iod") >= GOOD["iod"]) & (f("score") >= GOOD["score"]) & (f("blur") >= GOOD["blur"]) & \
           (np.abs(f("yaw")) <= GOOD["yaw"])


def reference_sets(rows, E):
    """The user's reference faces (refs.py, numbered on the old crops) found again in the archive:
    the same photo's face most like the old one. Family-photo faces go to grandmother / grandfather when they
    match those strongly, else to 'child' (one of the four children), as match.py did."""
    old_rows = list(csv.DictReader(open(os.path.join(FACES, "faces.csv"))))
    old_E = np.load(os.path.join(FACES, "faces.npy")).astype(np.float32)
    old_E /= np.linalg.norm(old_E, axis=1, keepdims=True)
    old_idx = {(r["file"], int(r["face"])): i for i, r in enumerate(old_rows)}
    by_file = defaultdict(list)
    for j, r in enumerate(rows):
        by_file[r["file"]].append(j)
    found = {}
    for fn, i, g, cap in REFS:
        o = old_idx.get((fn, i))
        cand = by_file.get(fn, [])
        if o is None or not cand:
            continue
        sims = E[cand] @ old_E[o]
        if sims.max() >= 0.7:
            found[(fn, i)] = (cand[int(sims.argmax())], g, cap)
    sets = {"grandmother": [], "grandfather": [], "child": [], "no": []}
    for j, g, _ in found.values():
        if g in ("grandmother", "grandfather", "no"):
            sets[g].append(j)
    base = {g: list(v) for g, v in sets.items()}
    for j, g, _ in found.values():
        if g == "fam":
            sa, so = (E[base["grandmother"]] @ E[j]).max(), (E[base["grandfather"]] @ E[j]).max()
            sets["grandmother" if sa >= 0.40 and sa > so else "grandfather" if so >= 0.40 else "child"].append(j)
    return sets


def cluster(E, files, thr, avg_min=0.30, k=10):
    """Constrained single linkage: strong mutual matches (each among the other's k most alike, cosine
    >= thr) join groups, strongest first, so a person's faces chain across the years; two faces from
    the same photo never share a group, and two groups only join if their faces are, on average,
    still alike (>= avg_min), which keeps look-alikes (siblings) from chaining together."""
    n = len(E)
    S = E @ E.T
    np.fill_diagonal(S, -1)
    nbr = np.argsort(-S, axis=1)[:, :k]
    near = [set(r) for r in nbr]
    edges = sorted(((S[i, j], i, j) for i in range(n) for j in nbr[i]
                    if i < j and S[i, j] >= thr and i in near[j]), reverse=True)
    parent = list(range(n))
    fs = [{files[i]} for i in range(n)]
    mem = [[i] for i in range(n)]

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for _, i, j in edges:
        a, b = find(i), find(j)
        if a == b or fs[a] & fs[b] or S[np.ix_(mem[a], mem[b])].mean() < avg_min:
            continue
        parent[b] = a
        fs[a] |= fs[b]
        mem[a] += mem[b]
        mem[b] = []
    return [m for m in mem if m]


def dates():
    """Photo -> (sortable year, label) from the dates step; album order when it is missing."""
    if os.path.exists(DATES):
        d = json.load(open(DATES))
        return {k: (v["year"], v["label"]) for k, v in d.items() if v.get("year")}
    return {}


def order_key(fn):
    a, s, p = re.match(r"A(\d)-(\d+)-(\d+)", fn).groups()
    return int(a), int(s), int(p)


def thumb(fn, r, size):
    with Image.open(os.path.join(PHOTOS, fn[:2], fn + ".jpg")) as im:
        im = im.convert("RGB")
        x1, y1, x2, y2 = (float(r[k]) for k in ("x1", "y1", "x2", "y2"))
        if int(r["rot"]):          # boxes are in the turned photo (rare): turn it the same way
            im = im.rotate(-int(r["rot"]), expand=True)
        cx, cy, s = (x1 + x2) / 2, (y1 + y2) / 2, max(x2 - x1, y2 - y1) * 0.8
        c = im.crop((int(cx - s), int(cy - s), int(cx + s), int(cy + s)))
        return ImageOps.autocontrast(c.resize((size, size), Image.LANCZOS), cutoff=0.5)


def pick_samples(group, rows, when):
    """Up to SAMPLES faces spread over the years (best face of each slice of time)."""
    g = sorted(group, key=lambda j: (when.get(rows[j]["file"], (9999,))[0], order_key(rows[j]["file"])))
    if len(g) <= SAMPLES:
        return g
    q = lambda j: float(rows[j]["iod"]) * min(float(rows[j]["blur"]) / 80, 1.0)
    cuts = np.linspace(0, len(g), SAMPLES + 1).round().astype(int)
    return [max(g[a:b], key=q) for a, b in zip(cuts[:-1], cuts[1:])]


def draw_sheets(groups, rows, when, sugg, out_dir):
    f_big, f_mid, f_small = (ImageFont.truetype(FONT, s) for s in (40, 18, 14))
    rowh, left = THUMB + 46, 230
    W = left + SAMPLES * (THUMB + 8) + 8
    paths = []
    for s0 in range(0, len(groups), PER_SHEET):
        chunk = groups[s0:s0 + PER_SHEET]
        sheet = Image.new("RGB", (W, rowh * len(chunk) + 10), "white")
        d = ImageDraw.Draw(sheet)
        for k, g in enumerate(chunk):
            y = 10 + k * rowh
            if k % 2:
                d.rectangle((0, y - 5, W, y + rowh - 6), fill=(242, 242, 242))
            d.text((12, y + 4), str(g["num"]), fill="black", font=f_big)
            d.text((12, y + 56), f"{g['photos']} photos", fill="black", font=f_mid)
            if g["years"]:
                d.text((12, y + 80), g["years"], fill="black", font=f_mid)
            if sugg.get(g["num"]):
                for t, line in enumerate(sugg[g["num"]].split("\n")):
                    d.text((12, y + 106 + 18 * t), line, fill=(160, 0, 0), font=f_small)
            for t, j in enumerate(g["samples"]):
                x = left + t * (THUMB + 8)
                sheet.paste(thumb(rows[j]["file"], rows[j], THUMB), (x, y))
                lab = when.get(rows[j]["file"], (None, ""))[1]
                d.text((x, y + THUMB + 3), lab or "", fill="black", font=f_small)
                d.text((x, y + THUMB + 19), rows[j]["file"], fill=(90, 90, 90), font=f_small)
        p = os.path.join(out_dir, f"face-groups-{s0 // PER_SHEET + 1:02d}.jpg")
        sheet.save(p, quality=88)
        paths.append(p)
    return paths


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--threshold", type=float, default=0.45)
    ap.add_argument("--try", dest="try_", action="store_true", help="only report purity for several thresholds")
    a = ap.parse_args()
    rows, E = load()
    good = np.where(good_mask(rows))[0]
    files = [rows[j]["file"] for j in good]
    sets = reference_sets(rows, E)
    print("faces", len(rows), "clear", len(good), "refs", {g: len(v) for g, v in sets.items()})
    pos = {j: i for i, j in enumerate(good)}
    for thr in ([0.40, 0.45, 0.50] if a.try_ else [a.threshold]):
        cl = [[good[i] for i in m] for m in cluster(E[good], files, thr)]
        where = {j: c for c, m in enumerate(cl) for j in m}
        report = {}
        for g, v in sets.items():
            report[g] = Counter(where.get(j, -1) for j in v if j in pos)
        mixed = sum(1 for c in set(where.values())
                    if len({g for g, v in sets.items() if g != "no" for j in v if where.get(j) == c}) > 1)
        multi = sum(1 for m in cl if len(m) >= 2)
        print(f"thr {thr:.2f}: groups>=2 {multi}, singletons {len(cl) - multi}, groups mixing ref people "
              f"{mixed}; grandmother {dict(report['grandmother'])} grandfather {dict(report['grandfather'])} "
              f"child {dict(report['child'])} no {dict(report['no'])}")
    if a.try_:
        return
    when = dates()
    groups = sorted([m for m in cl if len(m) >= MIN_PHOTOS], key=lambda m: (-len(m), min(order_key(rows[j]["file"])
                                                                                          for j in m)))
    out, sugg, recs = [], {}, []
    for num, m in enumerate(groups, 1):
        yrs = sorted(when[rows[j]["file"]][0] for j in m if rows[j]["file"] in when)
        years = (f"{yrs[0]}" if yrs[0] == yrs[-1] else f"{yrs[0]}–{yrs[-1]}") if yrs else ""
        tags = []
        has = {g: any(j in m for j in sets[g]) for g in sets}
        if has["grandmother"]:
            tags.append("holds your reference\nface of grandma")
        if has["grandfather"]:
            tags.append("holds your reference\nface of grandpa")
        if has["child"] and not (has["grandmother"] or has["grandfather"]):
            tags.append("a face from the photos\nof the 4 children (#37/#40/#44)")
        if has["no"] and not (has["grandmother"] or has["grandfather"] or has["child"]):
            tags.append("holds a face you\nmarked as not family")
        if tags:
            sugg[num] = "\n".join(tags[:2])
        out.append({"num": num, "photos": len(m), "years": years, "samples": pick_samples(m, rows, when)})
        recs.append({"group": num, "photos": len(m), "years": years,
                     "suggestion": " / ".join(t.replace("\n", " ") for t in tags), "name": "",
                     "samples": " ".join(rows[j]["file"] for j in out[-1]["samples"])})
    os.makedirs(os.path.join(ARCH, "review"), exist_ok=True)
    for p in os.listdir(os.path.join(ARCH, "review")):
        if p.startswith("face-groups-"):
            os.remove(os.path.join(ARCH, "review", p))
    paths = draw_sheets(out, rows, when, sugg, os.path.join(ARCH, "review"))
    with open(os.path.join(ARCH, "face-groups.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["group", "photos", "years", "suggestion", "name", "samples"])
        w.writeheader()
        w.writerows(recs)
    face_group = {f"{rows[j]['file']}:{rows[j]['face']}": num for num, m in enumerate(groups, 1) for j in m}
    json.dump({"threshold": a.threshold, "groups": face_group,
               "refs": {g: [f"{rows[j]['file']}:{rows[j]['face']}" for j in v] for g, v in sets.items()}},
              open(os.path.join(DATA, "groups.json"), "w"), indent=0)
    print(f"{len(groups)} groups on {len(paths)} sheets; {sum(len(m) for m in groups)} faces grouped")


if __name__ == "__main__":
    main()
