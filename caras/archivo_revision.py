#!/usr/bin/env python3
"""archivo_revision.py : review page for the doubtful faces of the archive, like the contact sheet.

Served from 127.0.0.1 only (nothing leaves the Mac). Faces come from caras-nombres.json
(archivo_nombres.py): the doubtful ones by suggested person, the babies, group 36 and, last, the
faces named by likeness for an optional look. Every key press is saved at once to
_faces/archivo/revision-caras.csv, so the page can be closed and opened again; archivo_nombres.py
reads that file and the answers win over everything else.

Keys: S or Enter = yes (the first suggestion), 1-6 = that suggestion, N = no / not known,
X = not a face, E = type another name, Backspace = clear, Space = the whole photo,
A = all the faces still unanswered in this section are this person, Tab = next section.

    venv/bin/python archivo_revision.py [--no-abrir] [--nuevas]
"""
import argparse
import csv
import json
import os
import sys
import threading
import time
import webbrowser
from concurrent.futures import ProcessPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

from PIL import Image, ImageOps

import nombres_grupos as N

HOME = os.path.expanduser(os.environ.get("ALBUM_PROYECTO", "~/album-proyecto"))
DATA = os.path.join(HOME, "_faces", "archivo")
FOTOS = os.path.join(HOME, "archivo", "fotos")
CACHE = os.path.join(DATA, "revision")
ANSWERS = os.path.join(DATA, "revision-caras.csv")
PORTS = range(8781, 8791)
FIELDS = ["cara", "archivo", "respuesta", "nombre", "hora"]
FACE_PX, PHOTO_PX, BIG_PX = 220, 640, 2000
ORDER = [N.ABUELO, N.ABUELA, N.HIJO_1, N.HIJO_2, N.HIJO_3, N.HIJO_4]


TRASH = os.path.expanduser("~/.Trash/archivo - fotos reemplazadas 2026-12-12")   # crops cut into prints


def photo_path(fn):
    p = os.path.join(FOTOS, fn[:2], fn + ".jpg")
    return p if os.path.exists(p) else os.path.join(TRASH, fn + ".jpg")


def face_crop(job):
    """The face as the finder saw it (photos turned for it are turned the same way), with room around."""
    key, fn, rot, box, dst = job
    if os.path.exists(dst):
        return
    with Image.open(photo_path(fn)) as im:
        im = im.convert("RGB")
        if rot:
            im = im.rotate(-rot, expand=True)
        x1, y1, x2, y2 = box
        cx, cy, s = (x1 + x2) / 2, (y1 + y2) / 2, max(x2 - x1, y2 - y1) * 0.85
        c = im.crop((int(cx - s), int(cy - s), int(cx + s), int(cy + s)))
        c = ImageOps.autocontrast(c.resize((FACE_PX, FACE_PX), Image.LANCZOS), cutoff=0.5)
        c.save(dst + ".part.jpg", quality=88)
    os.replace(dst + ".part.jpg", dst)


def shrink(job):
    fn, px, dst = job
    if os.path.exists(dst):
        return
    with Image.open(photo_path(fn)) as im:
        im.draft("RGB", (px * 2, px * 2))
        im = im.convert("RGB")
        im.thumbnail((px, px), Image.LANCZOS)
        im.save(dst + ".part.jpg", quality=85)
    os.replace(dst + ".part.jpg", dst)


def safe(key):
    return key.replace(":", "_")


def repeated(recs):
    """Faces of single prints (not multi-print crops) where the same name is on two or more faces."""
    sys.path.insert(0, os.path.join(HOME, "archivo", "_trabajo"))
    import clasificacion as K
    by = {}
    for r in recs:
        if r["estado"] in ("grupo", "auto", "revisado") and r["nombre"] and r["file"] not in K.VARIAS:
            by.setdefault((r["file"], r["nombre"]), []).append(r)
    return [r for rs in by.values() if len(rs) > 1 for r in rs]


HIJO_3_BORN = "1972-11-30"      # the third child's birth date (set yours): babies after it get a second look


def babies_after_hijo_3(recs, fechas, already):
    """Babies tagged as the second child in photos from after the third child was born: on the first page
    the same key could mean either of them, so these are worth a second look."""
    return [r for r in recs if r.get("propuesta") == "revisar" and r["motivo"].startswith("bebé")
            and r["nombre"] == N.HIJO_2 and r["cara"] not in already
            and (fechas.get(r["file"], {}).get("fecha") or "") >= HIJO_3_BORN[:7]]


def build_items(repetidas=False, nuevas=False):
    recs = json.load(open(os.path.join(DATA, "caras-nombres.json")))
    fechas = json.load(open(os.path.join(HOME, "archivo", "_trabajo", "fechas.json")))
    raw = {f"{r['file']}:{r['face']}": r for r in csv.DictReader(open(os.path.join(DATA, "caras.csv")))}
    by_key = {r["cara"]: r for r in recs}
    if repetidas:
        want = repeated(recs)
        extra = babies_after_hijo_3(recs, fechas, {r["cara"] for r in want})
        want += extra
        extra = {r["cara"] for r in extra}
    else:
        want = [r for r in recs if r["propuesta"] in ("revisar", "auto")]
        if nuevas:   # 2026-12-12: only faces not answered yet, and named-by-likeness ones only if new
            before = {f"{r['file']}:{r['face']}" for r in
                      csv.DictReader(open(os.path.join(DATA, "caras.antes-2026-12-12.csv")))}
            done = load_answers()
            want = [r for r in want if r["cara"] not in done and (r["propuesta"] == "revisar" or r["cara"] not in before)]
    items, crops, photos = [], {}, set()
    for r in want:
        motivo = r["motivo"]
        if repetidas and r["cara"] in extra:
            sec = "bebes72"
            motivo = ("Lo marcaste como el segundo hijo, pero la foto es de después de que naciera el tercero, "
                      "y en la otra página la tecla 2 no era siempre la misma persona.")
            r = dict(r, sugerencias=list(dict.fromkeys([r["nombre"]] + N.HIJOS)), propuesta="repetida",
                     nombre_propuesto="")
        elif repetidas:
            sec = "repetidas"
            others = [x["cara"] for x in want if x["file"] == r["file"] and x["nombre"] == r["nombre"]
                      and x["cara"] != r["cara"]]
            motivo = (f"En esta foto hay otra cara con el nombre de {r['nombre']} ({', '.join(others)}): "
                      "solo una puede ser esa persona.")
            alts = N.HIJOS if r["nombre"] in N.HIJOS else r["sugerencias"]
            r = dict(r, sugerencias=list(dict.fromkeys([r["nombre"]] + list(alts)))[:6],
                     propuesta="repetida", nombre_propuesto="")
        elif r["propuesta"] == "auto":
            sec = "auto"
        elif motivo.startswith("bebé"):
            sec = "bebes"
        elif motivo.startswith("Grupo 36"):
            sec = "g36"
        else:
            sec = r["sugerencias"][0] if r["sugerencias"] else "otros"
        f = fechas.get(r["file"], {})
        W, H = r["size"]
        x1, y1, x2, y2 = r["box"]
        items.append({
            "cara": r["cara"], "file": r["file"], "sec": sec, "fecha": f.get("etiqueta", ""),
            "texto": f.get("texto", ""), "motivo": motivo, "s1": r["s1"],
            "auto": r["nombre_propuesto"] if r["propuesta"] == "auto" else "",
            "sug": r["sugerencias"] if r["propuesta"] != "auto" else [r["nombre_propuesto"]] + [
                s for s in r["sugerencias"] if s != r["nombre_propuesto"]],
            "box": [x1 / W, y1 / H, (x2 - x1) / W, (y2 - y1) / H],
            "parecida": {n: safe(k) for n, k in r.get("parecida", {}).items()},
            "orden": (f.get("anio") or 9999, r["file"], x1) if not repetidas else (r["file"], x1),
        })
        photos.add(r["file"])
        for k in [r["cara"]] + list(r.get("parecida", {}).values()):
            q = raw[k]
            crops[k] = (k, q["file"], int(q["rot"]), [float(q[c]) for c in ("x1", "y1", "x2", "y2")],
                        os.path.join(CACHE, "caras", safe(k) + ".jpg"))
    items.sort(key=lambda it: it["orden"])
    count = {}
    for it in items:
        count[it["sec"]] = count.get(it["sec"], 0) + 1
    people = ORDER + sorted((p for p in count if p not in ORDER and p not in ("otros", "bebes", "g36", "auto", "repetidas", "bebes72")), key=lambda p: (-count[p], p))
    for it in items:
        del it["orden"]
    sections = [{"id": p, "titulo": p} for p in people if any(it["sec"] == p for it in items)]
    for sid, title in (("repetidas", "La misma persona dos veces en una foto"),
                       ("bebes72", "Bebés nacidos después del tercer hijo"),
                       ("otros", "Otras caras"), ("bebes", "Bebés"), ("g36", "Grupo 36"),
                       ("auto", "Nombradas por parecido (repaso opcional)")):
        if any(it["sec"] == sid for it in items):
            sections.append({"id": sid, "titulo": title})
    os.makedirs(os.path.join(CACHE, "caras"), exist_ok=True)
    os.makedirs(os.path.join(CACHE, "fotos"), exist_ok=True)
    os.makedirs(os.path.join(CACHE, "grandes"), exist_ok=True)
    jobs_c = [c for c in crops.values() if not os.path.exists(c[4])]
    jobs_p = [(fn, PHOTO_PX, os.path.join(CACHE, "fotos", fn + ".jpg")) for fn in photos
              if not os.path.exists(os.path.join(CACHE, "fotos", fn + ".jpg"))]
    if jobs_c or jobs_p:
        print(f"Making {len(jobs_c)} face crops and {len(jobs_p)} photo thumbnails ...", flush=True)
        with ProcessPoolExecutor(os.cpu_count()) as ex:
            list(ex.map(face_crop, jobs_c, chunksize=8))
            list(ex.map(shrink, jobs_p, chunksize=4))
    names = sorted(set(N.PERSONAS) | {n for it in items for n in it["sug"]})
    return items, sections, names, {safe(k) for k in crops}, photos


def load_answers():
    out = {}
    if os.path.exists(ANSWERS):
        for r in csv.DictReader(open(ANSWERS, encoding="utf-8")):
            out[r["cara"]] = r
    return out


def save_answers(ans):
    part = ANSWERS + ".part"
    with open(part, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        for k in sorted(ans):
            w.writerow({c: ans[k].get(c, "") for c in FIELDS})
    os.replace(part, ANSWERS)


class Handler(BaseHTTPRequestHandler):
    app: dict = {}

    def log_message(self, *args):
        pass

    def send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=3600" if ctype == "image/jpeg" else "no-store")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        return self.headers.get("Host", "") in self.app["hosts"]   # only this page can talk to it

    def do_GET(self):
        if not self.allowed():
            return self.send(403, b"forbidden", "text/plain")
        app, path = self.app, unquote(urlparse(self.path).path)
        if path == "/":
            return self.send(200, PAGE.encode(), "text/html; charset=utf-8")
        if path == "/api/estado":
            with app["lock"]:
                body = json.dumps({"items": app["items"], "secciones": app["sections"], "nombres": app["names"],
                                   "respuestas": app["shown"]}, ensure_ascii=False).encode()
            return self.send(200, body, "application/json; charset=utf-8")
        name = os.path.basename(path)[:-4] if path.endswith(".jpg") else None
        if path.startswith("/cara/") and name in app["crops"]:
            f = os.path.join(CACHE, "caras", name + ".jpg")
        elif path.startswith("/foto/") and name in app["photos"]:
            f = os.path.join(CACHE, "fotos", name + ".jpg")
        elif path.startswith("/grande/") and name in app["photos"]:
            f = os.path.join(CACHE, "grandes", name + ".jpg")
            shrink((name, BIG_PX, f))
        else:
            return self.send(404, b"not found", "text/plain")
        if not os.path.isfile(f):
            return self.send(404, b"not found", "text/plain")
        with open(f, "rb") as fh:
            return self.send(200, fh.read(), "image/jpeg")

    def do_POST(self):
        ctype = self.headers.get("Content-Type", "").split(";")[0].strip()
        if not self.allowed() or ctype != "application/json":   # a JSON body can't come from another site
            return self.send(403, b"forbidden", "text/plain")
        if urlparse(self.path).path != "/api/respuesta":
            return self.send(404, b"not found", "text/plain")
        try:
            d = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            cara, resp = d["cara"], d.get("respuesta", "")
            nombre = " ".join(str(d.get("nombre") or "").split())[:80]
            if cara not in self.app["files"] or resp not in ("nombre", "no", "no-cara", "") or \
                    (resp == "nombre" and not nombre):
                raise ValueError(cara)
        except (ValueError, KeyError, TypeError):
            return self.send(400, b"bad request", "text/plain")
        with self.app["lock"]:
            if resp:
                self.app["answers"][cara] = {"cara": cara, "archivo": self.app["files"][cara], "respuesta": resp,
                                             "nombre": nombre if resp == "nombre" else "",
                                             "hora": time.strftime("%Y-%m-%d %H:%M:%S")}
                self.app["shown"][cara] = self.app["answers"][cara]
            else:
                self.app["answers"].pop(cara, None)
                self.app["shown"].pop(cara, None)
            save_answers(self.app["answers"])
        self.send(200, b'{"ok": true}', "application/json")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-abrir", action="store_true", help="do not open the browser")
    ap.add_argument("--repetidas", action="store_true",
                    help="only the single prints where one name is on two faces")
    ap.add_argument("--nuevas", action="store_true",
                    help="only the faces added on 2026-12-12 and the doubtful ones not answered yet")
    a = ap.parse_args()
    items, sections, names, crops, photos = build_items(a.repetidas, a.nuevas)
    answers = load_answers()
    shown = answers
    if a.repetidas:       # those faces start unanswered, except answers given since the first page was done
        mine = {it["cara"] for it in items}
        cutoff = max((v["hora"] for k, v in answers.items() if k not in mine), default="")
        shown = {k: v for k, v in answers.items() if k in mine and v["hora"] > cutoff}
    app = {"items": items, "sections": sections, "names": names, "crops": crops, "photos": photos,
           "files": {it["cara"]: it["file"] for it in items}, "answers": answers, "shown": shown,
           "lock": threading.Lock()}
    for port in PORTS:
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
            break
        except OSError:
            continue
    else:
        sys.exit(f"Ports {PORTS.start}-{PORTS.stop - 1} are all in use.")
    app["hosts"] = {f"127.0.0.1:{port}", f"localhost:{port}"}
    Handler.app = app
    url = f"http://127.0.0.1:{port}/"
    pending = sum(1 for it in items if it["sec"] != "auto" and it["cara"] not in app["shown"])
    print(f"{len(items)} faces ({pending} to answer) in {len(sections)} sections. Answers go to {ANSWERS}")
    print(f"Open {url}  (Ctrl+C to stop)", flush=True)
    if not a.no_abrir:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


PAGE = r"""<!doctype html>
<html lang="es"><head><meta charset="utf-8"><title>Revisión de caras</title>
<style>
body{margin:0;font:13px -apple-system,system-ui,sans-serif;background:#1c1c1c;color:#ddd}
header{position:sticky;top:0;z-index:5;background:#111;padding:8px 12px;border-bottom:1px solid #333}
#secs{display:flex;flex-wrap:wrap;gap:4px}
#secs button{background:#2b2b2b;color:#ddd;border:1px solid #444;border-radius:4px;padding:3px 8px;cursor:pointer;font:inherit}
#secs button.on{background:#3d7a4f;border-color:#3d7a4f;color:#fff}
#secs button .p{color:#fc8;margin-left:4px}
#secs button.done .p{color:#7d7}
#help{color:#999;font-size:12px;margin-top:6px}
#help b{color:#ddd}
#title{font-size:16px;margin:12px 14px 0;color:#fff}
#title small{color:#999;font-size:12px;margin-left:8px}
#grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:10px;padding:12px}
.cell{background:#272727;border:3px solid #272727;border-radius:6px;padding:6px;cursor:pointer}
.cell.cur{outline:3px solid #fc3;outline-offset:1px}
.cell.si{border-color:#3a9a55}.cell.otro{border-color:#3a74c4}.cell.no,.cell.nocara{border-color:#a33}
.cell.no .pics,.cell.nocara .pics{opacity:.35}
.pics{display:flex;gap:6px;align-items:center;height:150px}
.face{width:150px;height:150px;border-radius:4px;flex:none}
.ctx{position:relative;display:inline-block;line-height:0;flex:none}
.ctx img{max-width:166px;max-height:150px}
.box{position:absolute;border:2px solid #f33;box-sizing:border-box;min-width:6px;min-height:6px}
.sug{display:flex;align-items:center;gap:6px;margin-top:4px;font-size:13px}
.sug .k{display:inline-block;min-width:16px;text-align:center;background:#444;border-radius:3px;font-weight:600;color:#fff}
.sug img{width:34px;height:34px;border-radius:3px}
.sug.chosen{color:#7d7;font-weight:600}
.meta{font-size:11px;color:#999;margin-top:5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.why{font-size:11px;color:#c96;margin-top:2px}
.ans{font-size:12px;margin-top:3px;min-height:16px;font-weight:600}
.si .ans{color:#7d7}.otro .ans{color:#8bf}.no .ans,.nocara .ans{color:#f88}
.autoname{color:#9c9}
#view{position:fixed;inset:0;background:#000;display:none;z-index:10;text-align:center}
#bigwrap{position:relative;display:inline-block;line-height:0;margin-top:8px}
#big{max-width:97vw;max-height:calc(100vh - 110px)}
#bigbox{position:absolute;border:3px solid #f33;box-sizing:border-box}
#info{position:fixed;left:0;right:0;bottom:0;padding:8px 12px;background:#111;text-align:left;font-size:13px}
dialog{background:#222;color:#ddd;border:1px solid #555;border-radius:6px}
dialog input{font:15px -apple-system,system-ui,sans-serif;width:360px;padding:4px}
#empty{padding:40px;color:#888}
</style></head><body>
<header>
 <div id="secs"></div>
 <div id="help"><b>S</b> o <b>Enter</b> sí (la 1) &middot; <b>1–6</b> esa persona &middot; <b>N</b> no / no sé &middot;
 <b>X</b> no es una cara &middot; <b>E</b> escribir otro nombre &middot; <b>⌫</b> borrar &middot; <b>Espacio</b> ver la foto entera &middot;
 <b>A</b> todas las que faltan de esta sección son esa persona &middot; <b>Tab</b> siguiente sección &middot; flechas para moverse.
 Todo se guarda al momento.</div>
</header>
<div id="title"></div>
<div id="grid"></div>
<div id="view"><div id="bigwrap"><img id="big" alt=""><div id="bigbox"></div></div><div id="info"></div></div>
<dialog id="dlg"><form method="dialog"><div style="margin-bottom:6px">Nombre de esta persona:</div>
<input id="nm" list="nombres" autocomplete="off"><datalist id="nombres"></datalist>
<div style="margin-top:8px;color:#999;font-size:12px">Enter guarda &middot; Esc cancela</div></form></dialog>
<script>
let items = [], secs = [], names = [], ans = {}, sec = null, list = [], cur = 0, viewing = false;
const grid = document.getElementById("grid"), view = document.getElementById("view"),
      big = document.getElementById("big"), bigbox = document.getElementById("bigbox"),
      info = document.getElementById("info"), dlg = document.getElementById("dlg"), nm = document.getElementById("nm");
const esc = s => String(s).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const short = n => n.split(" ").slice(0, 2).join(" ");
const isPerson = id => !["otros", "bebes", "g36", "auto", "repetidas", "bebes72"].includes(id);

function state(it) {
  const a = ans[it.cara];
  if (!a) return it.auto ? {cls: "", txt: `<span class="autoname">nombrada por parecido: ${esc(it.auto)}</span>`} : {cls: "", txt: ""};
  if (a.respuesta === "no") return {cls: "no", txt: it.auto ? "no es " + esc(short(it.auto)) : "no / no sé"};
  if (a.respuesta === "no-cara") return {cls: "nocara", txt: "no es una cara"};
  return {cls: a.nombre === it.sug[0] ? "si" : "otro", txt: "✓ " + esc(a.nombre)};
}
const pending = id => items.filter(it => it.sec === id && !ans[it.cara]).length;

function renderSecs() {
  const box = document.getElementById("secs");
  box.innerHTML = "";
  for (const s of secs) {
    const n = items.filter(it => it.sec === s.id).length, p = pending(s.id);
    const b = document.createElement("button");
    b.className = (s.id === sec ? "on " : "") + (p === 0 || s.id === "auto" ? "done" : "");
    b.innerHTML = `${esc(isPerson(s.id) ? short(s.titulo) : s.titulo)} (${n})` +
      (s.id === "auto" ? "" : `<span class="p">${p ? "faltan " + p : "✓"}</span>`);
    b.onclick = () => { b.blur(); openSec(s.id); };
    box.appendChild(b);
  }
}

function fitHeader() {
  document.documentElement.style.scrollPaddingTop = document.querySelector("header").offsetHeight + 12 + "px";
}
addEventListener("resize", fitHeader);

function openSec(id) {
  sec = id; cur = 0;
  list = items.filter(it => it.sec === id);
  const s = secs.find(x => x.id === id);
  const sub = isPerson(id) ? "caras que se parecen a esta persona, pero no lo bastante para ponerle el nombre sin preguntarte" :
    id === "bebes" ? "el reconocimiento facial no distingue a los bebés; lo escrito en la foto sale debajo" :
    id === "g36" ? "el grupo 36 era una mezcla" :
    id === "repetidas" ? "las dos caras de cada foto están juntas: S deja el nombre, otro número lo cambia, N lo quita" :
    id === "bebes72" ? "S deja el segundo hijo; 3 es el tercero; N si no lo sabes" :
    id === "auto" ? "ya llevan nombre porque se parecen mucho; mira si alguna está mal (N)" : "";
  document.getElementById("title").innerHTML = esc(s.titulo) + `<small>${sub}</small>`;
  grid.innerHTML = list.length ? "" : '<div id="empty">Nada aquí.</div>';
  list.forEach((it, i) => {
    const d = document.createElement("div");
    d.className = "cell";
    d.onclick = () => { cur = i; mark(); };
    d.ondblclick = () => { cur = i; openView(); };
    grid.appendChild(d);
    paint(i);
  });
  const first = list.findIndex(it => !ans[it.cara]);
  cur = first < 0 ? 0 : first;
  renderSecs(); fitHeader(); scrollTo(0, 0); mark(true);
}

function paint(i) {
  const d = grid.children[i], it = list[i];
  if (!d || !it) return;
  const st = state(it), a = ans[it.cara];
  const [x, y, w, h] = it.box.map(v => (v * 100).toFixed(2) + "%");
  const sugs = it.sug.slice(0, 6).map((n, k) => {
    const ref = it.parecida[n] ? `<img loading="lazy" src="/cara/${encodeURIComponent(it.parecida[n])}.jpg" title="la cara de ${esc(n)} que más se le parece">` : "";
    const chosen = a && a.respuesta === "nombre" && a.nombre === n ? " chosen" : "";
    return `<div class="sug${chosen}"><span class="k">${k + 1}</span>${ref}<span>${esc(n)}</span></div>`;
  }).join("");
  d.className = "cell " + st.cls + (i === cur ? " cur" : "");
  d.innerHTML = `<div class="pics"><img class="face" loading="lazy" src="/cara/${encodeURIComponent(it.cara.replace(":", "_"))}.jpg">` +
    `<div class="ctx"><img loading="lazy" src="/foto/${encodeURIComponent(it.file)}.jpg"><div class="box" style="left:${x};top:${y};width:${w};height:${h}"></div></div></div>` +
    sugs + `<div class="meta">${esc(it.file)}${it.fecha ? " · " + esc(it.fecha) : ""}${it.texto ? " · «" + esc(it.texto) + "»" : ""}</div>` +
    (it.motivo && !it.auto ? `<div class="why">${esc(it.motivo)}</div>` : "") + `<div class="ans">${st.txt}</div>`;
}

function mark(scroll = true) {
  grid.querySelectorAll(".cur").forEach(c => c.classList.remove("cur"));
  const d = grid.children[cur];
  if (d && list.length) { d.classList.add("cur"); if (scroll) d.scrollIntoView({block: "nearest"}); }
  if (viewing) show();
}
function move(step) { cur = Math.max(0, Math.min(list.length - 1, cur + step)); mark(); }
const columns = () => getComputedStyle(grid).gridTemplateColumns.split(" ").length;

function answer(it, respuesta, nombre) {
  const body = {cara: it.cara, respuesta, nombre: nombre || ""};
  if (respuesta) ans[it.cara] = {respuesta, nombre: nombre || ""}; else delete ans[it.cara];
  return fetch("/api/respuesta", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)})
    .then(r => { if (!r.ok) alert("No se guardó (" + r.status + ")"); })
    .catch(() => alert("No se guardó: ¿sigue abierto archivo_revision.py?"));
}
function answered(advance) {
  paint(cur); renderSecs();
  if (advance) {
    const next = list.findIndex((it, i) => i > cur && !ans[it.cara]);
    if (next >= 0) cur = next; else if (cur < list.length - 1) cur++;
  }
  mark();
}

function askName(it) {
  nm.value = "";
  dlg.showModal();
  nm.focus();
  dlg.onclose = () => {
    const v = nm.value.trim().replace(/\s+/g, " ");
    if (dlg.returnValue !== "cancel" && v) {
      if (!names.includes(v)) { names.push(v); fillNames(); }
      answer(it, "nombre", v); answered(true);
    }
    dlg.returnValue = "";
  };
}
function fillNames() { document.getElementById("nombres").innerHTML = names.map(n => `<option value="${esc(n)}">`).join(""); }

function openView() { viewing = true; view.style.display = "block"; show(); }
function closeView() { viewing = false; view.style.display = "none"; mark(); }
function show() {
  const it = list[cur];
  if (!it) return;
  const src = "/grande/" + encodeURIComponent(it.file) + ".jpg";
  if (big.getAttribute("src") !== src) big.src = src;
  const [x, y, w, h] = it.box.map(v => (v * 100).toFixed(2) + "%");
  Object.assign(bigbox.style, {left: x, top: y, width: w, height: h});
  const st = state(it);
  info.innerHTML = `<b>${esc(it.file)}</b> · ${cur + 1}/${list.length}${it.fecha ? " · " + esc(it.fecha) : ""}` +
    (it.texto ? ` · «${esc(it.texto)}»` : "") + "<br>" +
    it.sug.slice(0, 6).map((n, k) => `<b>${k + 1}</b> ${esc(n)}`).join(" &nbsp; ") +
    ` &nbsp; · &nbsp; ${st.txt || "sin responder"} &nbsp; · &nbsp; Esc o Espacio vuelve`;
}

document.addEventListener("keydown", e => {
  if (dlg.open || e.metaKey || e.ctrlKey || e.altKey || !list.length) return;
  const k = e.key, u = k.length === 1 ? k.toUpperCase() : k, it = list[cur];
  if (k === "Tab") {
    const i = secs.findIndex(s => s.id === sec), n = secs.length;
    openSec(secs[(i + (e.shiftKey ? n - 1 : 1)) % n].id);
  }
  else if (k === "ArrowRight") move(1);
  else if (k === "ArrowLeft") move(-1);
  else if (k === "ArrowDown") move(viewing ? 1 : columns());
  else if (k === "ArrowUp") move(viewing ? -1 : -columns());
  else if (k === " ") { viewing ? closeView() : openView(); }
  else if (k === "Escape") { if (viewing) closeView(); }
  else if (u === "S" || k === "Enter") { if (it.sug.length) { answer(it, "nombre", it.sug[0]); answered(true); } }
  else if (/^[1-6]$/.test(k)) { const n = it.sug[+k - 1]; if (n) { answer(it, "nombre", n); answered(true); } }
  else if (u === "N") { answer(it, "no"); answered(true); }
  else if (u === "X") { answer(it, "no-cara"); answered(true); }
  else if (u === "E") { e.preventDefault(); askName(it); return; }
  else if (k === "Backspace" || k === "Delete") { answer(it, ""); answered(false); }
  else if (u === "A") {
    if (!isPerson(sec)) return;
    const todo = list.filter(x => !ans[x.cara]);
    if (!todo.length || !confirm(`¿Las ${todo.length} caras que faltan en esta sección son ${sec}?`)) return;
    Promise.all(todo.map(x => answer(x, "nombre", sec))).then(() => openSec(sec));
  }
  else return;
  e.preventDefault();
});
nm.addEventListener("keydown", e => { if (e.key === "Escape") { dlg.returnValue = "cancel"; } });
fetch("/api/estado").then(r => r.json()).then(s => {
  items = s.items; secs = s.secciones; names = s.nombres;
  for (const [k, a] of Object.entries(s.respuestas)) ans[k] = {respuesta: a.respuesta, nombre: a.nombre};
  fillNames();
  const first = secs.find(x => x.id !== "auto" && pending(x.id)) || secs[0];
  openSec(first.id);
});
</script></body></html>
"""

if __name__ == "__main__":
    main()
