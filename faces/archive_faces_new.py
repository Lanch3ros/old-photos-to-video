#!/usr/bin/env python3
"""archive_faces_new.py : update the archive's faces after the changes of 2026-12-12, without finding
the faces of the other photos again. Same finder as archive_faces.py; faces.csv / faces.npy are updated
in place, after keeping a copy of both (*.before-2026-12-12, the first time). Everything stays on this Mac.

    venv/bin/python archive_faces_new.py shots <old files folder>
        Photos added from the album shots or cut again (archive/_work/shots.json). Run once.
        - a photo cut again (its crop had cut off heads or a side): its faces are found again on the new
          file and each keeps its number, so its name, group and review answer stay with it (see redo);
        - a new photo: its faces are found and numbered from 0;
        - copies and pieces left out of the archive (classification.DUPLICATE) lose their rows; their
          names are carried to the whole print by archive_transfers.py, from face-names.json.
    venv/bin/python archive_faces_new.py redone <old files folder> NAME...
        Photos rebuilt in another way (turned, cut again): each old face keeps its number when the new
        face it overlaps most is found. The old box is carried onto the new file with a SIFT homography
        between the old file (kept aside before the rebuild) and the new one. New faces get the next
        numbers.
    venv/bin/python archive_faces_new.py pieces
        Prints cut out of a crop with several (classification.PIECES) carry the faces found on that crop
        (people.py moves them into the print). Faces the crop search missed (prints lying sideways in
        it, small faces) are looked for on each print's own file and added with the print's name, numbered
        from 0; a face already carried from the crop is not added again. Can be run again: a face found
        again keeps its number. Also writes faces-on-pieces.json (crop face -> print it is on).
"""
import csv
import json
import os
import shutil
import sys
from concurrent.futures import ProcessPoolExecutor

import cv2
import numpy as np

import archive_faces as AC
import faces as F
from archive_names import K, upright_box

HOME = os.path.expanduser(os.environ.get("ALBUM_PROJECT", "~/album-project"))
DATA = os.path.join(HOME, "_faces", "archive")
PHOTOS = os.path.join(HOME, "archive", "photos")
WORK = os.path.join(HOME, "archive", "_work")


def photo(n):
    return os.path.join(PHOTOS, n[:2], n + ".jpg")


def homography(old, new, side=2000):
    """SIFT + RANSAC from the old file's pixels to the new file's."""
    def feats(im):
        s = min(1.0, side / max(im.shape[:2]))
        g = cv2.cvtColor(cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        k, d = cv2.SIFT_create(6000).detectAndCompute(g, None)
        return np.float32([p.pt for p in k]) / s, d
    pa, da = feats(old)
    pb, db = feats(new)
    good = [m for m, n in cv2.BFMatcher().knnMatch(da, db, k=2) if m.distance < 0.75 * n.distance]
    H, mask = cv2.findHomography(pa[[m.queryIdx for m in good]], pb[[m.trainIdx for m in good]],
                                 cv2.RANSAC, 8.0)
    return H, int(mask.sum()) if mask is not None else 0


def iou(a, b):
    w = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - w * h
    return w * h / u if u > 0 else 0.0


def carry(box, H):
    x1, y1, x2, y2 = box
    c = cv2.perspectiveTransform(np.float32([[x1, y1], [x2, y1], [x2, y2], [x1, y2]]).reshape(-1, 1, 2),
                                 H).reshape(4, 2)
    return [*c.min(0), *c.max(0)]


def pair(old_boxes, new_boxes, least=0.3):
    """Greedy pairs (new index -> old index) by overlap."""
    pairs = sorted(((iou(b, m), j, k) for j, b in enumerate(new_boxes) for k, m in enumerate(old_boxes)),
                   reverse=True)
    got, used = {}, set()
    for v, j, k in pairs:
        if v >= least and j not in got and k not in used:
            got[j] = k
            used.add(k)
    return got


def renumber(old, new_rows, moved):
    """New rows take the number of the old face they overlap; the rest get the next numbers."""
    got = pair([m for _, m in moved], [upright_box(r)[0] for r in new_rows])
    nxt = max([int(r["face"]) for r in old] + [-1]) + 1
    for j, r in enumerate(new_rows):
        if j in got:
            r["face"] = moved[got[j]][0]
        else:
            r["face"], nxt = nxt, nxt + 1
    lost = [moved[k][0] for k in range(len(moved)) if k not in set(got.values())]
    return len(got), lost


def find(paths):
    with ProcessPoolExecutor(max_workers=os.cpu_count(), initializer=F.init) as ex:
        return {fn: (r, e) for fn, r, e in ex.map(AC.process, paths)}


def load():
    rows = list(csv.DictReader(open(os.path.join(DATA, "faces.csv"))))
    E = np.load(os.path.join(DATA, "faces.npy"))
    assert len(rows) == len(E)
    for ext in ("csv", "npy"):
        dst = os.path.join(DATA, f"faces.before-2026-12-12.{ext}")
        if not os.path.exists(dst):
            shutil.copy2(os.path.join(DATA, f"faces.{ext}"), dst)
    return rows, E


def save(rows, E, drop, added):
    """Rows of the files in drop go; added = {file: (rows, embeddings)} come in."""
    keep = [i for i, r in enumerate(rows) if r["file"] not in drop]
    out_rows, out_E = [rows[i] for i in keep], [E[keep]]
    for fn, (r, e) in added.items():
        out_rows += r
        out_E.append(e.astype(E.dtype) if len(e) else np.zeros((0, E.shape[1]), E.dtype))
    E2 = np.concatenate(out_E)
    order = sorted(range(len(out_rows)), key=lambda i: (out_rows[i]["file"], int(out_rows[i]["face"])))
    out_rows, E2 = [out_rows[i] for i in order], E2[order]
    keys = [f"{r['file']}:{r['face']}" for r in out_rows]
    assert len(keys) == len(set(keys)) and len(out_rows) == len(E2)
    np.save(os.path.join(DATA, "faces.npy"), E2)
    with open(os.path.join(DATA, "faces.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, AC.FIELDS)
        w.writeheader()
        w.writerows(out_rows)
    print(f"faces: {len(rows)} -> {len(out_rows)}")


def redo(names, old_dir, rows, found, named):
    """Old faces of a rebuilt photo keep their numbers (see the module help)."""
    out, report = {}, []
    for n in names:
        new_rows, new_E = found[n]
        old = [r for r in rows if r["file"] == n]
        if not old:
            report.append(f"{n}: {len(new_rows)} faces (it had none)")
        else:
            H, inl = homography(cv2.imread(os.path.join(old_dir, n + ".jpg")), cv2.imread(photo(n)))
            moved = [(int(r["face"]), carry(upright_box(r)[0], H)) for r in old]
            again, lost = renumber(old, new_rows, moved)
            lost_named = [f"{n}:{f} ({named[f'{n}:{f}']})" for f in lost if f"{n}:{f}" in named]
            report.append(f"{n}: redone ({inl} points), {len(old)} faces before, {again} found again, "
                          f"{len(new_rows) - again} new" + (f"; unpaired: {lost}" if lost else "")
                          + (f" — NAMED: {lost_named}" if lost_named else ""))
        out[n] = (new_rows, new_E)
    return out, report


def piece_geometry():
    """For each print cut from a crop: how a box on the crop lands on the print (as people.to_pieces)."""
    by_parent = {}
    for r in json.load(open(os.path.join(WORK, "build.json"))):
        if r.get("piece_of"):
            by_parent.setdefault(r["piece_of"], []).append(r)
    return by_parent


def to_piece(box, r):
    x1, y1, x2, y2 = box
    g, W, H = r["piece_rotation"], r["width"], r["height"]
    w0, h0 = (W, H) if g in (0, 180) else (H, W)
    M = cv2.getPerspectiveTransform(np.float32(r["quad"]), np.float32([[0, 0], [w0, 0], [w0, h0], [0, h0]]))
    p = cv2.perspectiveTransform(np.float32([[x1, y1], [x2, y1], [x2, y2], [x1, y2]]).reshape(-1, 1, 2),
                                 M).reshape(4, 2)
    x, y = p[:, 0], p[:, 1]
    x, y = {0: (x, y), 90: (h0 - y, x), 180: (w0 - x, h0 - y), 270: (y, w0 - x)}[g]
    cx, cy = (x.min() + x.max()) / 2, (y.min() + y.max()) / 2
    return [float(x.min()), float(y.min()), float(x.max()), float(y.max())], min(cx, cy, W - cx, H - cy)


def pieces(rows, found):
    """Faces on the prints' own files that the crop search missed (see the module help)."""
    by_parent = piece_geometry()
    on_piece, carried = {}, {}
    for parent, ps in by_parent.items():
        for r in rows:
            if r["file"] != parent:
                continue
            box, size = upright_box(r)
            best = None
            for p in ps:
                assert [p["parent_width"], p["parent_height"]] == [int(size[0]), int(size[1])], parent
                b, depth = to_piece(box, p)
                if depth > 0 and (best is None or depth > best[0]):
                    best = (depth, p["file"], b)
            if best:
                on_piece[f"{parent}:{r['face']}"] = best[1]
                carried.setdefault(best[1], []).append(best[2])
    out, report = {}, []
    for n in sorted(K.PIECE_OF):
        new_rows, new_E = found[n]
        boxes = [upright_box(r)[0] for r in new_rows]
        have = carried.get(n, [])
        extra = [j for j, b in enumerate(boxes)
                 if all(iou(b, c) < 0.3 and not (c[0] <= (b[0] + b[2]) / 2 <= c[2] and c[1] <= (b[1] + b[3]) / 2 <= c[3])
                        for c in have)]
        new_rows = [new_rows[j] for j in extra]
        new_E = new_E[extra] if len(extra) else np.zeros((0, 512), np.float32)
        old = [r for r in rows if r["file"] == n]
        moved = [(int(r["face"]), upright_box(r)[0]) for r in old]
        for r in new_rows:
            r["face"] = -1
        again, lost = renumber(old, new_rows, moved) if old else (0, [])
        if not old:
            for k, r in enumerate(new_rows):
                r["face"] = k
        if new_rows or old:
            report.append(f"{n}: {len(have)} faces from the big crop, {len(new_rows)} found on the print"
                          + (f" ({again} were already there)" if old else "") + (f"; gone: {lost}" if lost else ""))
        out[n] = (new_rows, new_E)
    json.dump(on_piece, open(os.path.join(DATA, "faces-on-pieces.json"), "w"), indent=0)
    return out, report


def main():
    mode = sys.argv[1]
    names = json.load(open(os.path.join(DATA, "face-names.json")))
    named = {r["face_key"]: r["name"] for r in names if r["name"]}
    rows, E = load()
    if mode == "shots":
        todo = sorted(K.SHOT)
        found = find([photo(n) for n in todo])
        recut = [n for n in todo if K.SHOT[n]["class"] == "recrop"]
        added, report = redo(recut, sys.argv[2], rows, found, named)
        for n in todo:
            if n not in added:
                added[n] = found[n]
                report.append(f"{n}: new, {len(found[n][0])} faces")
        drop = set(todo) | set(K.DUPLICATE)
    elif mode == "redone":
        todo = sys.argv[3:]
        found = find([photo(n) for n in todo])
        added, report = redo(todo, sys.argv[2], rows, found, named)
        drop = set(todo)
    elif mode == "pieces":
        todo = sorted(K.PIECE_OF)
        found = find([photo(n) for n in todo])
        added, report = pieces(rows, found)
        drop = set(todo)
    else:
        sys.exit(__doc__)
    print("\n".join(report))
    save(rows, E, drop, added)


if __name__ == "__main__":
    main()
