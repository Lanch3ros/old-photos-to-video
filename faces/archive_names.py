#!/usr/bin/env python3
"""archive_names.py : put the user's names on the archive's faces (local only, nothing judged by eye).

Where a name comes from, strongest first:
  1. what the user corrected in chat (group_names.CORRECTIONS), then their answers on the review
     page (archive/face-review.csv in _faces), which override everything below;
  2. the groups the user named (group_names.py; in mixed groups only the photos they named);
  3. a match to the named faces (ArcFace cosine with the most alike face of each person, the
     not-recognised groups competing as "unknown" people):
       - a clear face with a strong, unambiguous match is named directly ("auto");
       - plausible matches, small / blurry / side-on faces, babies and a few special cases go to
         the review page ("review"), with suggestions;
       - everything else stays without a name.
Names of faces on copies and pieces that left the archive (2026-12-12) are carried to the same face on
the whole print (transfers.json, from archive_transfers.py), with the standing they had. Faces of a crop
that was cut into its prints count as faces of the print they are on (faces-on-pieces.json).
Rules from the photos' own writing: the eldest child's birth date (from birthday captions) and the
children were born after the wedding, so none of them is suggested for a photo whose known
(not estimated) date is earlier. Faces the user marked "not family" for the video are never given
the grandparents', children's or grandchild's names. A name is used once per photo, except in
crops that hold several prints.

Writes _faces/archive/face-names.json (one record per face) and prints a summary.

    venv/bin/python archive_names.py
"""
import csv
import json
import os
import sys
from collections import Counter, defaultdict

import numpy as np

import group_names as N

HOME = os.path.expanduser(os.environ.get("ALBUM_PROJECT", "~/album-project"))
DATA = os.path.join(HOME, "_faces", "archive")
WORK = os.path.join(HOME, "archive", "_work")
sys.path.insert(0, WORK)
import classification as K  # noqa: E402

GOOD = dict(iod=22, score=0.6, blur=20, yaw=1.5)      # same "clear face" test as archive_groups.py
AUTO, MARGIN, AGREE = 0.45, 0.08, 3                   # direct naming: score, lead, top-5 agreement
REVIEW, NEAR_UNKNOWN = 0.38, 0.05       # below 0.38 most matches are strangers ("don't know" groups: 4% above)
BABY = 0.45                                           # like the unnamed babies of group 10
CHILD_1_BORN = "1970-01-01"   # the eldest child's birth date (set yours)
ANSWERS = os.path.join(DATA, "face-review.csv")

# Babies whose photo says how old they are (birthday captions such as "(1 year)"): only suggestions,
# the user confirms them. e.g. {"A2-001-3": [N.CHILD_1]}
FROM_TEXT = {}
# A mixed group whose photos the user named by hand: photo -> (suggestions, reason shown on the page)
GROUP36 = {}


def load():
    rows = list(csv.DictReader(open(os.path.join(DATA, "faces.csv"))))
    E = np.load(os.path.join(DATA, "faces.npy")).astype(np.float32)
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
            out[r["face_key"]] = r
    return out


def main():
    rows, E = load()
    dates = json.load(open(os.path.join(WORK, "dates.json")))
    groups = json.load(open(os.path.join(DATA, "groups.json")))["groups"]
    keys = [f"{r['file']}:{r['face']}" for r in rows]
    on_piece = {}
    if os.path.exists(os.path.join(DATA, "faces-on-pieces.json")):
        on_piece = json.load(open(os.path.join(DATA, "faces-on-pieces.json")))
    files = np.array([on_piece.get(k, r["file"]) for k, r in zip(keys, rows)])   # the print each face is on

    # 1. labels from the named groups; unknown groups become "unknown people" that compete in matching
    label, origin = [None] * len(rows), [None] * len(rows)
    for i, k in enumerate(keys):
        g = groups.get(k)
        if g is None:
            continue
        if g in N.GROUPS:
            label[i], origin[i] = N.GROUPS[g], f"group {g}"
        elif g in N.MIXED and rows[i]["file"] in N.MIXED[g]:
            label[i], origin[i] = N.MIXED[g][rows[i]["file"]], f"group {g} (mixed)"
        else:
            label[i], origin[i] = f"?{g}", f"group {g}"
    refs = np.array([i for i, l in enumerate(label) if l is not None])
    ref_label = np.array([label[i] for i in refs])
    ref_file = files[refs]
    classes = sorted(set(ref_label))
    cidx = {c: k for k, c in enumerate(classes)}
    ref_class = np.array([cidx[c] for c in ref_label])
    named_class = np.array([not c.startswith("?") for c in classes])
    S = E @ E[refs].T

    def dated_before_child_1(fn):
        """The photo's date is known (written on it or on a related item, not estimated) and earlier."""
        f = dates.get(fn, {})
        return not (f.get("date_source") or "estimated").startswith("estimated") and \
            (f.get("date") or "9999") < CHILD_1_BORN[:len(f.get("date") or "")]

    no_family = set(json.load(open(os.path.join(DATA, "groups.json")))["refs"].get("no", []))
    core = [N.GRANDFATHER, N.GRANDMOTHER, *N.CHILDREN, N.GRANDCHILD]

    def class_scores(i):
        s = S[i].copy()
        if files[i] not in K.MULTI:
            s[ref_file == files[i]] = -1                   # other faces of the same print are other people
        s[refs == i] = -1
        best = np.full(len(classes), -1.0)
        np.maximum.at(best, ref_class, s)
        if dated_before_child_1(files[i]):
            for h in N.CHILDREN:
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
        rec = {"face_key": keys[i], "file": r["file"], "face": int(r["face"]), "box": [round(v) for v in box],
               "size": [int(size[0]), int(size[1])], "clear": clear(r), "iod": float(r["iod"]),
               "status": "unnamed", "name": "", "source": "", "suggestions": [], "reason": "",
               "s1": None, "margin": None}
        best, top5, most = class_scores(i)
        order = np.argsort(-best)
        c1, s1 = classes[order[0]], float(best[order[0]])
        s2 = float(best[order[1]])
        named = [(classes[k], float(best[k])) for k in order if named_class[k] and best[k] > 0][:6]
        unknown_best = max([float(best[k]) for k in range(len(classes)) if not named_class[k]] or [-1])
        rec["s1"], rec["margin"] = round(s1, 3), round(s1 - s2, 3)
        lab = label[i]
        if lab and not lab.startswith("?"):
            rec.update(status="group", name=lab, source=origin[i])
        elif lab == "?10" or (lab is None and c1 == "?10" and s1 >= BABY):
            sug = FROM_TEXT.get(r["file"], [])           # likeness tells babies apart badly: not used for them
            year = dates.get(files[i], {}).get("year") or 0
            usual = ([] if dated_before_child_1(files[i]) or keys[i] in no_family else N.CHILDREN) + \
                    ([N.GRANDCHILD] if year >= 1985 else [])
            sug = list(dict.fromkeys(sug + usual))[:6]
            rec.update(status="review", suggestions=sug, source=origin[i] or "",
                       reason="baby" + (" (group 10: you said \"don't know\")" if lab == "?10" else ""))
            if r["file"] in FROM_TEXT:
                rec["reason"] += "; suggested by the writing on the photo"
        elif lab == "?36":
            sug, why = GROUP36.get(r["file"], ([], "Group 36 (mixed): you did not say who this face is."))
            rec.update(status="review", source=origin[i], reason=why,
                       suggestions=list(dict.fromkeys(sug + [n for n, s in named
                                                             if s >= max(0.28, named[0][1] - 0.10)]))[:4])
        elif lab is None and named:
            n1, sn = named[0]
            agree = int((top5 == cidx[n1]).sum())
            if rec["clear"] and c1 == n1 and s1 >= AUTO and s1 - s2 >= MARGIN and agree >= AGREE:
                rec.update(status="auto", name=n1, source=f"likeness {s1:.2f} with their faces")
            elif sn >= REVIEW and sn >= unknown_best - NEAR_UNKNOWN:
                why = [] if rec["clear"] else ["small or blurry face" if float(r["iod"]) < GOOD["iod"] or
                                               float(r["blur"]) < GOOD["blur"] else "face turned aside or not sharp"]
                if c1 != n1:
                    why.append("also looks like someone you did not recognise")
                elif s1 - s2 < MARGIN:
                    why.append("looks like two people")
                rec.update(status="review", suggestions=[n for n, s in named if s >= max(0.28, sn - 0.10)][:4],
                           reason="; ".join(why) or "likeness not very high")
        rec["closest"] = {n: most[n] for n in rec["suggestions"] + [rec["name"]] if n in most}
        recs.append(rec)

    # 1b. names carried from copies and pieces that left the archive: the same face on the whole print
    #     takes the name it had there, with the same standing, unless a named group gives it another
    #     (then both are listed as a disagreement and the group's name stays)
    by_key = {rec["face_key"]: rec for rec in recs}
    rank = {"reviewed": 0, "group": 1, "auto": 2}
    carried, disagree = 0, []
    tpath = os.path.join(DATA, "transfers.json")
    for t in sorted(json.load(open(tpath)) if os.path.exists(tpath) else [], key=lambda t: rank.get(t["status"], 3)):
        rec = by_key.get(t["to"])
        if rec is None:
            continue
        if rec.get("transferred") or (rec["status"] == "group" and rec["name"] != t["name"]):
            if rec["name"] != t["name"]:
                disagree.append(f"{t['to']}: {rec['name']} / {t['name']} (from {t['from']})")
            continue
        if rec["status"] == "auto" and t["status"] == "auto":
            continue
        if rec["status"] != "group":
            what = "a copy" if t["via"] == "copy" else "a piece"
            rec.update(status=t["status"], name=t["name"], suggestions=[], reason="",
                       source=f"the same face in {t['from'].split(':')[0]}, {what} no longer in the archive")
            carried += 1
        rec["transferred"] = t["from"]

    # 2. a name once per print: a direct match that repeats a name already in the photo goes to review
    by_file = defaultdict(list)
    for i, rec in enumerate(recs):
        by_file[files[i]].append(rec)
    for fn, rs in by_file.items():
        if fn in K.MULTI:
            continue
        taken = {r["name"] for r in rs if r["status"] in ("group", "reviewed")}
        for r in sorted([r for r in rs if r["status"] == "auto"], key=lambda r: -r["s1"]):
            if r["name"] in taken:
                r.update(status="review", suggestions=[r["name"]], name="",
                         reason=f"{r['name']} is already in this photo on another face")
            else:
                taken.add(r["name"])

    # 3. the user's answers win (what was proposed is kept, for the review page)
    ans = answers()
    for rec in recs:
        rec["proposal"], rec["proposed_name"] = rec["status"], rec["name"]
        a = ans.get(rec["face_key"])
        if not a:
            continue
        if a["answer"] == "name" and a["name"].strip():
            rec.update(status="reviewed", name=a["name"].strip(), source="confirmed on the review page")
        elif a["answer"] in ("no", "not-a-face"):
            rec.update(status="reviewed-no" if a["answer"] == "no" else "not-a-face", name="",
                       source="review page")

    # 4. what the user corrected in chat after the review wins over the page
    for rec in recs:
        if rec["face_key"] in N.CORRECTIONS:
            n = N.CORRECTIONS[rec["face_key"]]
            rec.update(status="reviewed" if n else "reviewed-no", name=n or "", source="corrected by you")

    json.dump(recs, open(os.path.join(DATA, "face-names.json"), "w"), ensure_ascii=False, indent=0)
    c = Counter(r["status"] for r in recs)
    named = [r for r in recs if r["name"]]
    print("faces:", len(recs), dict(c))
    print("photos with a name:", len({r["file"] for r in named}), "people:", len({r["name"] for r in named}))
    print("names carried from copies and pieces:", carried, "; disagreements:", disagree or "none")
    print("to review:", c["review"], Counter(r["reason"].split(";")[0].split(" (")[0] for r in recs
                                               if r["status"] == "review").most_common())


if __name__ == "__main__":
    main()
