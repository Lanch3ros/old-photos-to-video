"""ocr.py : read the text written on the archive photos with Apple's Vision framework (on this Mac).

Each photo is read upright and turned a quarter both ways (dates are often written along a side).
Boxes are given in the upright image's pixels (x0, y0, x1, y1, top-left origin).
Writes _work/ocr.json. Photos are only read.

    python ocr.py                 # all of archive/photos
    python ocr.py A3-017-2 ...    # just these, printed
"""
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import Vision
from Foundation import NSURL
from PIL import Image

HERE = Path(os.path.dirname(os.path.abspath(__file__)))
PHOTOS = HERE.parent / "photos"
# CGImagePropertyOrientation values: 1 upright, 6 = the text runs bottom-to-top (turn right to read),
# 8 = the text runs top-to-bottom
ORIENTS = (1, 6, 8)
# month names as they are written on the photos (these albums are in Spanish; add your own language's)
MONTH_WORDS = ("Enero Febrero Marzo Abril Mayo Junio Julio Agosto Septiembre Setiembre Octubre Noviembre Diciembre "
               "Ene Feb Mar Abr May Jun Jul Ago Sep Sept Oct Nov Dic "
               "January February March April June July August September October November December").split()
NAMES = []     # family names and surnames written on the photos, e.g. "Smith Jones Anna Louis".split(): helps the OCR


def read(path, orient, w, h):
    url = NSURL.fileURLWithPath_(str(path))
    handler = Vision.VNImageRequestHandler.alloc().initWithURL_orientation_options_(url, orient, None)
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    req.setRecognitionLanguages_(["es-ES", "en-US"])
    req.setUsesLanguageCorrection_(True)
    req.setCustomWords_(MONTH_WORDS + NAMES)
    if hasattr(req, "setAutomaticallyDetectsLanguage_"):
        req.setAutomaticallyDetectsLanguage_(False)
    ok, err = handler.performRequests_error_([req], None)
    if not ok:
        return []
    out = []
    for obs in req.results() or []:
        cands = obs.topCandidates_(3)
        if not cands:
            continue
        bb = obs.boundingBox()          # normalised, origin bottom-left, in the oriented image
        x, y, bw, bh = bb.origin.x, bb.origin.y, bb.size.width, bb.size.height
        # oriented-image box (top-left origin) -> upright-image box
        ox0, oy0, ox1, oy1 = x, 1 - y - bh, x + bw, 1 - y
        if orient == 1:
            u = (ox0, oy0, ox1, oy1)
        elif orient == 6:      # displayed turned 90 deg clockwise: upright x = oy, upright y = 1 - ox
            u = (oy0, 1 - ox1, oy1, 1 - ox0)
        else:                  # 8: turned 90 deg counter-clockwise: upright x = 1 - oy, upright y = ox
            u = (1 - oy1, ox0, 1 - oy0, ox1)
        out.append({"text": str(cands[0].string()), "conf": round(float(cands[0].confidence()), 2),
                    "alt": [str(c.string()) for c in cands[1:]], "orient": orient,
                    "box": [round(u[0] * w), round(u[1] * h), round(u[2] * w), round(u[3] * h)]})
    return out


def rects(path, w, h):
    """Text regions found without reading them (catches faint handwriting the reader skips)."""
    url = NSURL.fileURLWithPath_(str(path))
    handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(url, None)
    req = Vision.VNDetectTextRectanglesRequest.alloc().init()
    req.setReportCharacterBoxes_(False)
    ok, err = handler.performRequests_error_([req], None)
    out = []
    for obs in (req.results() or []) if ok else []:
        bb = obs.boundingBox()
        x, y, bw, bh = bb.origin.x, bb.origin.y, bb.size.width, bb.size.height
        out.append([round(x * w), round((1 - y - bh) * h), round((x + bw) * w), round((1 - y) * h),
                    round(float(obs.confidence()), 2)])
    return out


def do_file(path):
    with Image.open(path) as im:
        w, h = im.size
    res = []
    for o in ORIENTS:
        res += read(path, o, w, h)
    return path.stem, {"w": w, "h": h, "lines": res, "rects": rects(path, w, h)}


def main():
    only = sys.argv[1:]
    files = sorted(PHOTOS.glob("*/*.jpg"))
    if only:
        files = [f for f in files if f.stem in only]
    t, out = time.time(), {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for k, (name, r) in enumerate(ex.map(do_file, files), 1):
            out[name] = r
            if only:
                print(name, r["w"], r["h"])
                for ln in r["lines"]:
                    print("   ", ln["orient"], ln["conf"], repr(ln["text"]), ln["box"], ln["alt"])
                print("    rects:", r["rects"])
            elif k % 100 == 0:
                print(f"{k}/{len(files)} {time.time() - t:.0f}s", flush=True)
    if not only:
        json.dump(out, open(HERE / "ocr.json", "w"), ensure_ascii=False, indent=0)
        print(f"done {len(out)} photos, {sum(len(r['lines']) for r in out.values())} lines, "
              f"{time.time() - t:.0f}s")


if __name__ == "__main__":
    main()
