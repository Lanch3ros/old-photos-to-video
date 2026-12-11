"""construir.py : build archivo/fotos/ from the crops: edge fixes, turns, gentle restoration.

Per crop (scraps listed in clasificacion.EXCLUIR are left out):
  1. edges: crops with planned fixes (geometria.json: corregir / rescatada) are cut again from the
     full-resolution HEIC shot with split_pages' own warp; the six re-cut by hand for the video
     come from _faces/recut/; the rest keep their pixels untouched.
  2. orientation: the crop's own EXIF turn (some were turned in Finder), then GIRO.
  3. the same gentle restoration as restored/ (_faces/restore.py): b&w to neutral grey, colour
     casts and fading, light noise reduction. Nothing generative, nothing local.
  A crop holding several prints (clasificacion.PIEZAS) gives one file per print instead: each is cut
  from the upright crop by its four corners, turned upright and restored on its own.
  Prints in clasificacion.TOMA are cut straight from the shot by four corners (prints the cropper missed,
  documents it left out, crops that had cut off part of the print), then turned and restored the same way.
Writes archivo/fotos/<album>/<name>.jpg (no metadata yet), _trabajo/construccion.json, and the lists
archivo/pendientes.csv (what is still not right) and archivo/fuera-del-archivo.csv (what is left out).
Originals, crops, selected/ and restored/ are only read.

    python construir.py              # everything
    python construir.py A1-001-8 ... # just these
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
sys.path.insert(0, os.path.expanduser(os.environ.get("ALBUM_PROYECTO", "~/album-proyecto") + "/_faces"))
import clasificacion as K  # noqa: E402
import split_pages as sp  # noqa: E402
import restore as R  # noqa: E402
import colores  # noqa: E402

ROOT = Path(os.path.expanduser(os.environ.get("ALBUM_PROYECTO", "~/album-proyecto")))
CROPS, CAMERA, RECUT = ROOT / "crops", ROOT / "camera", ROOT / "_faces" / "recut"
OUT = ROOT / "archivo" / "fotos"
EXIF_TURN = {2: [Image.FLIP_LEFT_RIGHT], 3: [Image.ROTATE_180], 4: [Image.FLIP_TOP_BOTTOM],
             5: [Image.TRANSPOSE], 6: [Image.ROTATE_270], 7: [Image.TRANSVERSE], 8: [Image.ROTATE_90]}
GIRO_TURN = {90: Image.ROTATE_270, 180: Image.ROTATE_180, 270: Image.ROTATE_90}   # degrees clockwise


ELEGIDO = colores.elegidos()     # colour version chosen on the faded-colour page (colores.py)
DESVAIDA_NOTA = "color muy desvaído: la restauración suave lo mejora solo en parte"


def restaurar(name, rgb, kind):
    """The archive's gentle restoration, or the stronger colour version chosen for a faded print."""
    if kind == "mono":
        return R.restore_mono(rgb)
    nivel = ELEGIDO.get(name, "suave")
    res, info = R.restore_color(rgb) if nivel == "suave" else colores.restore_color_nivel(rgb, nivel)
    if name in ELEGIDO:
        info["color"] = nivel
    return res, info


def nota_desvaida(name):
    """The faded-colour note, until a version has been chosen for the photo."""
    return [DESVAIDA_NOTA] if name in K.DESVAIDA and name not in ELEGIDO else []


def category(name):
    return "objeto" if name in K.OBJETO else "documento" if name in K.DOCUMENTO else "foto"


CV_TURN = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}


def pieza(name, rgb, p, how, giro):
    """One print of a crop with several: cut by its corners (shares of the upright crop), turned, restored."""
    H, W = rgb.shape[:2]
    q = np.float32(np.array(p["q"]) * (W, H))
    w = int(round((np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3])) / 2))
    h = int(round((np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / 2))
    M = cv2.getPerspectiveTransform(q, np.float32([[0, 0], [w, 0], [w, h], [0, h]]))
    cut = cv2.warpPerspective(rgb, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    if p["giro"]:
        cut = cv2.rotate(cut, CV_TURN[p["giro"]])
    n = p["nombre"]
    kind = K.TIPO.get(n) or K.TIPO.get(name) or ("mono" if R.spread(cut) < R.MONO_SPREAD else "color")
    res, info = restaurar(n, cut, kind)
    dst = OUT / n[:2] / (n + ".jpg")
    Image.fromarray(res).save(dst, "JPEG", quality=95, subsampling=0, optimize=True)
    notes = []
    if n in K.INCOMPLETA:
        notes.append("foto incompleta: el resto está tapado por otra foto o fuera del recorte")
    notes += nota_desvaida(n)
    return {"file": n, "album": n[:2], "categoria": category(n), "tipo": kind,
            "bordes": f"separada de {name}, que tenía varias fotos" + (f" ({how})" if how != "sin cambios" else ""),
            "giro": (giro + p["giro"]) % 360, "ancho": res.shape[1], "alto": res.shape[0],
            "pieza_de": name, "cuad": q.round(2).tolist(), "giro_pieza": p["giro"], "ancho_madre": W,
            "alto_madre": H, "pendiente": "; ".join(notes), **info}


def alpha_fondo(rgb, how):
    """Matte of the album page seen around a torn cutting (1 = page): page-coloured pixels connected to the
    border ("verde": green page; "oscuro": navy page, darker and more saturated than any ink), small specks
    of page texture inside it, and a soft band a few pixels wide where page and paper blend."""
    a = rgb.astype(np.float32)
    L = a.mean(2)
    hsv = cv2.cvtColor(np.ascontiguousarray(rgb), cv2.COLOR_RGB2HSV)
    hue, sat, val = hsv[..., 0], hsv[..., 1].astype(np.float32), hsv[..., 2]
    green = (hue >= 35) & (hue <= 85) & (sat > 110) & (val > 12)
    if how == "verde":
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
    """A print cut straight from the shot (clasificacion.TOMA)."""
    t = K.TOMA[name]
    im = sp.to_srgb(sp.warp_print(full, np.array(t["q"], np.float64)), icc).convert("RGB")
    if t["giro"]:
        im = im.transpose(GIRO_TURN[t["giro"]])
    rgb = np.asarray(im)
    kind = K.TIPO.get(name) or ("mono" if R.spread(rgb) < R.MONO_SPREAD else "color")
    res, info = restaurar(name, rgb, kind)
    dst = OUT / name[:2] / (name + ".jpg")
    Image.fromarray(res).save(dst, "JPEG", quality=95, subsampling=0, optimize=True)
    how = {"nueva": "recortada de la toma: el recortador no la había sacado",
           "documento": "recortado de la toma: el recortador lo había dejado aparte",
           "incompleta": "recortada de la toma: el recortador no la había sacado",
           "recorte": "recortada de nuevo de la toma: el recorte dejaba fuera parte de la foto",
           "enderezada": "recortada de nuevo de la toma por sus cuatro esquinas: el recorte tenía una franja "
                         "de la página del álbum y estaba torcido"}[t["clase"]]
    notes = []
    if name in K.INCOMPLETA:
        notes.append("foto incompleta: el resto está tapado por otra foto")
    if name in K.DANO:
        notes.append(K.DANO[name])
    notes += nota_desvaida(name)
    if name in K.NOTA:
        notes.append(K.NOTA[name])
    return [{"file": name, "album": name[:2], "categoria": category(name), "tipo": kind, "bordes": how,
             "giro": t["giro"], "ancho": res.shape[1], "alto": res.shape[0], "toma": t["toma"],
             "cuad_toma": t["q"], "pendiente": "; ".join(notes), **info}]


def build(name, geo, spread, full=None, icc=None):
    if name in K.TOMA:
        return from_shot(name, full, icc)
    crop = Image.open(CROPS / (name + ".jpg"))
    orient = crop.getexif().get(274, 1)
    status = geo.get("status", "igual")
    if status == "video":
        im = Image.open(RECUT / (name + ".jpg")).convert("RGB")
        how = "recortada a mano (video)"
    elif name in K.ESQUINAS and full is not None:
        q = np.array(K.ESQUINAS[name], np.float64).reshape(-1, 1, 2)
        qs = cv2.perspectiveTransform(q, np.array(geo["V"])).reshape(4, 2)
        im = sp.to_srgb(sp.warp_print(full, qs), icc).convert("RGB")
        how = "recortada de nuevo con esquinas marcadas a mano"
        if name in K.UNIDA.values():
            how += " (" + " y ".join([name] + [k for k, v in K.UNIDA.items() if v == name]) + " eran una sola foto)"
    elif status in ("corregir", "rescatada") and full is not None:
        q = np.array(geo["q"], np.float64).reshape(-1, 1, 2)
        qs = cv2.perspectiveTransform(q, np.array(geo["V"])).reshape(4, 2)
        im = sp.to_srgb(sp.warp_print(full, qs), icc).convert("RGB")
        how = ("bordes corregidos: " + geo.get("moved", "")) if status == "corregir" else "rectangulo ajustado"
    else:
        im = crop.convert("RGB")
        how = "sin cambios"
    for t in EXIF_TURN.get(orient, []):
        im = im.transpose(t)
    if name in K.GIRO:
        im = im.transpose(GIRO_TURN[K.GIRO[name]])
    if name in K.RECORTE:                 # strips left along a side, measured on the upright photo
        c = K.RECORTE[name]
        w, h = im.size
        im = im.crop((round(w * c.get("l", 0)), round(h * c.get("t", 0)),
                      w - round(w * c.get("r", 0)), h - round(h * c.get("b", 0))))
        how = (how if how != "sin cambios" else "") + ("; " if how != "sin cambios" else "") + \
            "franja de fondo quitada: " + ", ".join(
                f"{ {'t': 'arriba', 'b': 'abajo', 'l': 'izquierda', 'r': 'derecha'}[k]} {v:.1%}" for k, v in c.items())
    rgb = np.asarray(im)
    if name in K.PIEZAS:
        giro = K.GIRO.get(name, 0) + {3: 180, 6: 90, 8: 270}.get(orient, 0)
        return [pieza(name, rgb, p, how, giro) for p in K.PIEZAS[name]]
    kind = K.TIPO.get(name) or ("mono" if spread < R.MONO_SPREAD else "color")
    res, info = restaurar(name, rgb, kind)
    if name in K.RELLENO:                 # album page around a torn cutting -> plain white
        alpha = alpha_fondo(rgb, K.RELLENO[name])[..., None]
        res = np.clip(res * (1 - alpha) + 255 * alpha + 0.5, 0, 255).astype(np.uint8)
        how = (how + "; " if how != "sin cambios" else "") + \
            "el fondo del álbum que se veía alrededor de los bordes rotos quedó en blanco"
    dst = OUT / name[:2] / (name + ".jpg")
    dst.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(res).save(dst, "JPEG", quality=95, subsampling=0, optimize=True)
    notes = []
    if name in K.VARIAS:
        notes.append("dos fotos superpuestas en el álbum" if name == "A4-036-6" else "varias fotos en un recorte")
    if name in K.INCOMPLETA:
        notes.append("foto incompleta")
    if name in K.DANO:
        notes.append(K.DANO[name])
    notes += nota_desvaida(name)
    if name in K.NOTA:              # every photo the edge check flagged was looked at by eye
        notes.append(K.NOTA[name])
    return [{"file": name, "album": name[:2], "categoria": category(name), "tipo": kind,
            "bordes": how, "giro": K.GIRO.get(name, 0) + {3: 180, 6: 90, 8: 270}.get(orient, 0),
            "ancho": res.shape[1], "alto": res.shape[0], "pendiente": "; ".join(notes), **info}]


def do_group(job):
    shot, items = job
    cv2.setNumThreads(1)
    full = icc = None
    if any(g.get("status") in ("corregir", "rescatada") or n in K.ESQUINAS or n in K.TOMA for n, g, _ in items):
        full, icc = sp.load_rgb(CAMERA / shot)
    out = []
    for name, geo, spread in items:
        try:
            out += build(name, geo, spread, full, icc)
        except Exception as e:
            out.append({"file": name, "error": repr(e)})
    return out


def main():
    geo = {r["file"]: r for r in json.load(open(HERE / "geometria.json"))}
    spread = json.load(open(HERE / "spread.json"))
    shots = {r["file"][:-4]: r["source_shot"] for r in csv.DictReader(open(CROPS / "manifest.csv"))
             if "/" not in r["file"]}
    only = [a for a in sys.argv[1:] if not a.startswith("-")]
    shots.update({n: t["toma"] for n, t in K.TOMA.items()})
    names = [n for n in sorted(shots) if n not in K.EXCLUIR and (not only or n in only)]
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
    if only and (HERE / "construccion.json").exists():   # rebuilt a few: merge into the full record
        new = {r["file"]: r for r in rows}
        old = json.load(open(HERE / "construccion.json"))
        rows = [new.pop(r["file"], r) for r in old
                if r["file"] not in K.EXCLUIR and r["file"] not in K.PIEZAS
                and not (r.get("pieza_de") and r["file"] not in K.PIEZA_DE)] + list(new.values())
    rows.sort(key=lambda r: r["file"])
    json.dump(rows, open(HERE / "construccion.json", "w"), indent=0, ensure_ascii=False)
    print(f"done {len(rows)} in {time.time() - t:.0f}s; errors: {errors or 'none'}")
    listas(rows)


def listas(rows):
    """archivo/pendientes.csv: archive photos still not right. archivo/fuera-del-archivo.csv: crops that are
    not archive photos (scraps, cut-off copies, a print cut in two, crops split into their prints)."""
    root = OUT.parent
    with open(root / "pendientes.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["archivo", "album", "problema"])
        w.writerows([r["file"], r["album"], r["pendiente"]] for r in rows if r.get("pendiente"))
    out = [(n, "trozo sin foto (mesa, papel, espiral, tira)") for n in sorted(K.EXCLUIR - set(K.UNIDA) - set(K.DUPLICADA) - set(K.TROZO_DE))]
    out += [(n, f"tira de la foto que está entera en {v}") for n, v in K.TROZO_DE.items()]
    out += [(n, f"unida a {v} (eran una sola foto cortada en dos)") for n, v in K.UNIDA.items()]
    out += [(n, f"copia incompleta de una foto que está entera en {v}") for n, v in K.DUPLICADA.items()]
    quitadas = defaultdict(list)
    for q in K.QUITADA.values():
        quitadas[q["madre"]].append(q["a"])
    out += [(n, "tenía varias fotos: separada en " + ", ".join(p["nombre"] for p in ps)
             + "".join(f"; otro trozo es parte de {a}, que está entera" for a in quitadas[n])) for n, ps in K.PIEZAS.items()]
    with open(root / "fuera-del-archivo.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["recorte", "album", "por_que"])
        w.writerows([n, n[:2], why] for n, why in sorted(out))


if __name__ == "__main__":
    main()
