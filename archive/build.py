"""build.py : build archive/photos/ from the crops: edge fixes, turns, gentle restoration.

Per crop (scraps listed in classification.EXCLUDE are left out):
  1. edges: crops with planned fixes (geometry.json: fix / rescued) are cut again from the
     full-resolution HEIC shot with split_pages' own warp; the six re-cut by hand for the video
     come from _faces/recut/; the rest keep their pixels untouched.
  2. orientation: the crop's own EXIF turn (some were turned in Finder), then classification.ROTATION.
  3. the same gentle restoration as restored/ (_faces/restore.py): b&w to neutral grey, colour
     casts and fading, light noise reduction. Nothing generative, nothing local.
  A crop holding several prints (classification.PIECES) gives one file per print instead: each is cut
  from the upright crop by its four corners, turned upright and restored on its own.
  Prints in classification.SHOT are cut straight from the shot by four corners (prints the cropper missed,
  documents it left out, crops that had cut off part of the print), then turned and restored the same way.
Writes archive/photos/<album>/<name>.jpg (no metadata yet), _work/build.json, and the lists
archive/pending.csv (what is still not right) and archive/outside-the-archive.csv (what is left out).
Originals, crops, selected/ and restored/ are only read.

    python build.py              # everything
    python build.py A1-001-8 ... # just these
"""
import csv
import json
import os
import sys
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

HERE = Path(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(HERE))
sys.path.insert(0, os.environ.get("OLD_PHOTOS_REPO", os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.expanduser(os.environ.get("ALBUM_PROJECT", "~/album-project") + "/_faces"))
import classification as K  # noqa: E402
import split_pages as sp  # noqa: E402
import restore as R  # noqa: E402
import colors  # noqa: E402

ROOT = Path(os.path.expanduser(os.environ.get("ALBUM_PROJECT", "~/album-project")))
CROPS, CAMERA, RECUT = ROOT / "crops", ROOT / "camera", ROOT / "_faces" / "recut"
OUT = ROOT / "archive" / "photos"
EXIF_TURN = {2: [Image.FLIP_LEFT_RIGHT], 3: [Image.ROTATE_180], 4: [Image.FLIP_TOP_BOTTOM],
             5: [Image.TRANSPOSE], 6: [Image.ROTATE_270], 7: [Image.TRANSVERSE], 8: [Image.ROTATE_90]}
ROTATION_TURN = {90: Image.ROTATE_270, 180: Image.ROTATE_180, 270: Image.ROTATE_90}   # degrees clockwise


CHOSEN = colors.chosen()     # colour version chosen on the faded-colour page (colors.py)
FADED_NOTE = "very faded colour: the gentle restoration only partly improves it"


def restore(name, rgb, kind):
    """The archive's gentle restoration, or the stronger colour version chosen for a faded print."""
    if kind == "mono":
        return R.restore_mono(rgb)
    level = CHOSEN.get(name, "gentle")
    res, info = R.restore_color(rgb) if level == "gentle" else colors.restore_color_level(rgb, level)
    if name in CHOSEN:
        info["color"] = level
    return res, info


def faded_note(name):
    """The faded-colour note, until a version has been chosen for the photo."""
    return [FADED_NOTE] if name in K.FADED and name not in CHOSEN else []


def category(name):
    return "object" if name in K.OBJECT else "document" if name in K.DOCUMENT else "photo"


CV_TURN = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}


def piece(name, rgb, p, how, turn):
    """One print of a crop with several: cut by its corners (shares of the upright crop), turned, restored."""
    H, W = rgb.shape[:2]
    q = np.float32(np.array(p["q"]) * (W, H))
    w = int(round((np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3])) / 2))
    h = int(round((np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / 2))
    M = cv2.getPerspectiveTransform(q, np.float32([[0, 0], [w, 0], [w, h], [0, h]]))
    cut = cv2.warpPerspective(rgb, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    if p["rotation"]:
        cut = cv2.rotate(cut, CV_TURN[p["rotation"]])
    n = p["name"]
    kind = K.KIND.get(n) or K.KIND.get(name) or ("mono" if R.spread(cut) < R.MONO_SPREAD else "color")
    res, info = restore(n, cut, kind)
    dst = OUT / n[:2] / (n + ".jpg")
    Image.fromarray(res).save(dst, "JPEG", quality=95, subsampling=0, optimize=True)
    notes = []
    if n in K.INCOMPLETE:
        notes.append("incomplete print: the rest is covered by another photo or outside the crop")
    notes += faded_note(n)
    return {"file": n, "album": n[:2], "category": category(n), "kind": kind,
            "edges": f"split from {name}, which held several photos" + (f" ({how})" if how != "unchanged" else ""),
            "rotation": (turn + p["rotation"]) % 360, "width": res.shape[1], "height": res.shape[0],
            "piece_of": name, "quad": q.round(2).tolist(), "piece_rotation": p["rotation"], "parent_width": W,
            "parent_height": H, "pending": "; ".join(notes), **info}


def alpha_background(rgb, how):
    """Matte of the album page seen around a torn cutting (1 = page): page-coloured pixels connected to the
    border ("green": green page; "dark": navy page, darker and more saturated than any ink), small specks
    of page texture inside it, and a soft band a few pixels wide where page and paper blend."""
    a = rgb.astype(np.float32)
    L = a.mean(2)
    hsv = cv2.cvtColor(np.ascontiguousarray(rgb), cv2.COLOR_RGB2HSV)
    hue, sat, val = hsv[..., 0], hsv[..., 1].astype(np.float32), hsv[..., 2]
    green = (hue >= 35) & (hue <= 85) & (sat > 110) & (val > 12)
    if how == "green":
        core = green
        soft = np.clip((sat - 70) / (150 - 70), 0, 1) * ((hue >= 30) & (hue <= 90))
    else:
        navy = (hue >= 95) & (hue <= 130) & (sat > 100) & (val < 80)
        core = (L < 32) | navy | green
        soft = np.clip((95 - L) / (95 - 32), 0, 1)
    core = cv2.morphologyEx(core.astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(core, 8)
    border = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))) - {0}
    keep = np.isin(lab, [k for k in border if stats[k, cv2.CC_STAT_AREA] > 400]).astype(np.uint8)
    keep = cv2.morphologyEx(keep, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(1 - keep, 8)
    edge = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]])))
    for k in range(1, n):                      # specks of page texture enclosed by the page
        if k in edge or stats[k, cv2.CC_STAT_AREA] > 3000:
            continue
        x, y, w, h = stats[k, :4]
        sel = lab[y:y + h, x:x + w] == k
        if L[y:y + h, x:x + w][sel].mean() < 100:
            keep[y:y + h, x:x + w][sel] = 1
    zone = cv2.dilate(keep, np.ones((9, 9), np.uint8))
    return np.where(keep > 0, 1.0, np.where(zone > 0, soft, 0.0)).astype(np.float32)


def from_shot(name, full, icc):
    """A print cut straight from the shot (classification.SHOT)."""
    t = K.SHOT[name]
    im = sp.to_srgb(sp.warp_print(full, np.array(t["q"], np.float64)), icc).convert("RGB")
    if t["rotation"]:
        im = im.transpose(ROTATION_TURN[t["rotation"]])
    rgb = np.asarray(im)
    kind = K.KIND.get(name) or ("mono" if R.spread(rgb) < R.MONO_SPREAD else "color")
    res, info = restore(name, rgb, kind)
    dst = OUT / name[:2] / (name + ".jpg")
    Image.fromarray(res).save(dst, "JPEG", quality=95, subsampling=0, optimize=True)
    how = {"new": "cut from the shot: the cropper had missed it",
           "document": "cut from the shot: the cropper had left it out",
           "incomplete": "cut from the shot: the cropper had missed it",
           "recrop": "cut again from the shot: the crop left out part of the print",
           "straightened": "cut again from the shot by its four corners: the crop held a strip "
                           "of the album page and was skewed"}[t["class"]]
    notes = []
    if name in K.INCOMPLETE:
        notes.append("incomplete print: the rest is covered by another photo")
    if name in K.DAMAGE:
        notes.append(K.DAMAGE[name])
    notes += faded_note(name)
    if name in K.NOTE:
        notes.append(K.NOTE[name])
    return [{"file": name, "album": name[:2], "category": category(name), "kind": kind, "edges": how,
             "rotation": t["rotation"], "width": res.shape[1], "height": res.shape[0], "shot": t["shot"],
             "shot_quad": t["q"], "pending": "; ".join(notes), **info}]


def build(name, geo, spread, full=None, icc=None):
    if name in K.SHOT:
        return from_shot(name, full, icc)
    crop = Image.open(CROPS / (name + ".jpg"))
    orient = crop.getexif().get(274, 1)
    status = geo.get("status", "same")
    if status == "video":
        im = Image.open(RECUT / (name + ".jpg")).convert("RGB")
        how = "cropped by hand (video)"
    elif name in K.CORNERS and full is not None:
        q = np.array(K.CORNERS[name], np.float64).reshape(-1, 1, 2)
        qs = cv2.perspectiveTransform(q, np.array(geo["V"])).reshape(4, 2)
        im = sp.to_srgb(sp.warp_print(full, qs), icc).convert("RGB")
        how = "cut again by corners marked by hand"
        if name in K.JOINED.values():
            how += " (" + " and ".join([name] + [k for k, v in K.JOINED.items() if v == name]) + " were one photo)"
    elif status in ("fix", "rescued") and full is not None:
        q = np.array(geo["q"], np.float64).reshape(-1, 1, 2)
        qs = cv2.perspectiveTransform(q, np.array(geo["V"])).reshape(4, 2)
        im = sp.to_srgb(sp.warp_print(full, qs), icc).convert("RGB")
        how = ("edges fixed: " + geo.get("moved", "")) if status == "fix" else "rectangle adjusted"
    else:
        im = crop.convert("RGB")
        how = "unchanged"
    for t in EXIF_TURN.get(orient, []):
        im = im.transpose(t)
    if name in K.ROTATION:
        im = im.transpose(ROTATION_TURN[K.ROTATION[name]])
    if name in K.TRIM:                 # strips left along a side, measured on the upright photo
        c = K.TRIM[name]
        w, h = im.size
        im = im.crop((round(w * c.get("l", 0)), round(h * c.get("t", 0)),
                      w - round(w * c.get("r", 0)), h - round(h * c.get("b", 0))))
        how = (how if how != "unchanged" else "") + ("; " if how != "unchanged" else "") + \
            "background strip removed: " + ", ".join(
                f"{ {'t': 'top', 'b': 'bottom', 'l': 'left', 'r': 'right'}[k]} {v:.1%}" for k, v in c.items())
    rgb = np.asarray(im)
    if name in K.PIECES:
        turn = K.ROTATION.get(name, 0) + {3: 180, 6: 90, 8: 270}.get(orient, 0)
        return [piece(name, rgb, p, how, turn) for p in K.PIECES[name]]
    kind = K.KIND.get(name) or ("mono" if spread < R.MONO_SPREAD else "color")
    res, info = restore(name, rgb, kind)
    if name in K.FILL:                 # album page around a torn cutting -> plain white
        alpha = alpha_background(rgb, K.FILL[name])[..., None]
        res = np.clip(res * (1 - alpha) + 255 * alpha + 0.5, 0, 255).astype(np.uint8)
        how = (how + "; " if how != "unchanged" else "") + \
            "the album page seen around the torn edges was made white"
    dst = OUT / name[:2] / (name + ".jpg")
    dst.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(res).save(dst, "JPEG", quality=95, subsampling=0, optimize=True)
    notes = []
    if name in K.MULTI:
        notes.append("several photos in one crop")
    if name in K.INCOMPLETE:
        notes.append("incomplete print")
    if name in K.DAMAGE:
        notes.append(K.DAMAGE[name])
    notes += faded_note(name)
    if name in K.NOTE:              # every photo the edge check flagged was looked at by eye
        notes.append(K.NOTE[name])
    return [{"file": name, "album": name[:2], "category": category(name), "kind": kind,
            "edges": how, "rotation": K.ROTATION.get(name, 0) + {3: 180, 6: 90, 8: 270}.get(orient, 0),
            "width": res.shape[1], "height": res.shape[0], "pending": "; ".join(notes), **info}]


def do_group(job):
    shot, items = job
    cv2.setNumThreads(1)
    full = icc = None
    if any(g.get("status") in ("fix", "rescued") or n in K.CORNERS or n in K.SHOT for n, g, _ in items):
        full, icc = sp.load_rgb(CAMERA / shot)
    out = []
    for name, geo, spread in items:
        try:
            out += build(name, geo, spread, full, icc)
        except Exception as e:
            out.append({"file": name, "error": repr(e)})
    return out


def main():
    geo = {r["file"]: r for r in json.load(open(HERE / "geometry.json"))}
    spread = json.load(open(HERE / "spread.json"))
    shots = {r["file"][:-4]: r["source_shot"] for r in csv.DictReader(open(CROPS / "manifest.csv"))
             if "/" not in r["file"]}
    only = [a for a in sys.argv[1:] if not a.startswith("-")]
    shots.update({n: t["shot"] for n, t in K.SHOT.items()})
    names = [n for n in sorted(shots) if n not in K.EXCLUDE and (not only or n in only)]
    groups = defaultdict(list)
    for n in names:
        groups[shots[n]].append((n, geo.get(n, {}), spread.get(n, 0.0)))
    t, rows = time.time(), []
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as ex:
        for k, res in enumerate(ex.map(do_group, sorted(groups.items())), 1):
            rows += res
            if k % 40 == 0:
                print(f"{k}/{len(groups)} shots, {len(rows)} photos, {time.time() - t:.0f}s", flush=True)
    errors = [r for r in rows if "error" in r]
    if only and (HERE / "build.json").exists():   # rebuilt a few: merge into the full record
        new = {r["file"]: r for r in rows}
        old = json.load(open(HERE / "build.json"))
        rows = [new.pop(r["file"], r) for r in old
                if r["file"] not in K.EXCLUDE and r["file"] not in K.PIECES
                and not (r.get("piece_of") and r["file"] not in K.PIECE_OF)] + list(new.values())
    rows.sort(key=lambda r: r["file"])
    json.dump(rows, open(HERE / "build.json", "w"), indent=0, ensure_ascii=False)
    print(f"done {len(rows)} in {time.time() - t:.0f}s; errors: {errors or 'none'}")
    lists(rows)


def lists(rows):
    """archive/pending.csv: archive photos still not right. archive/outside-the-archive.csv: crops that are
    not archive photos (scraps, cut-off copies, a print cut in two, crops split into their prints)."""
    root = OUT.parent
    with open(root / "pending.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["file", "album", "problem"])
        w.writerows([r["file"], r["album"], r["pending"]] for r in rows if r.get("pending"))
    out = [(n, "scrap with no photo (table, paper, spiral, strip)") for n in sorted(K.EXCLUDE - set(K.JOINED) - set(K.DUPLICATE) - set(K.SLIVER_OF))]
    out += [(n, f"strip of the photo that is whole in {v}") for n, v in K.SLIVER_OF.items()]
    out += [(n, f"joined to {v} (one photo cut in two)") for n, v in K.JOINED.items()]
    out += [(n, f"incomplete copy of a photo that is whole in {v}") for n, v in K.DUPLICATE.items()]
    dropped = defaultdict(list)
    for q in K.DROPPED.values():
        dropped[q["parent"]].append(q["whole"])
    out += [(n, "held several photos: split into " + ", ".join(p["name"] for p in ps)
             + "".join(f"; another piece is part of {a}, which is whole" for a in dropped[n])) for n, ps in K.PIECES.items()]
    with open(root / "outside-the-archive.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["crop", "album", "why"])
        w.writerows([n, n[:2], why] for n, why in sorted(out))


if __name__ == "__main__":
    main()
