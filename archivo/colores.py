#!/usr/bin/env python3
"""colores.py : stronger colour corrections for the very faded prints (clasificacion.DESVAIDA), and a page
to choose one per photo. Everything stays on this Mac: the page is served from 127.0.0.1 only.

The archive's own restoration (restore.restore_color, "suave") is deliberately gentle: it removes at most
90% of a cast and never more than 18 Lab units, only half of a cast that points the way skin and wood do,
stretches the lightness only a little and gives back at most 25% of the colour. On prints whose cyan dye
has faded that leaves them red, magenta or purple. Two stronger versions, both global (the same change
for every pixel of a given colour: nothing local, nothing generative, faces are not touched apart from
their colour):
  "fuerte"  the same steps without those limits: the whole cast, any size, also in skin tones; a fuller
            lightness stretch; up to 50% more colour.
  "maxima"  first each channel (red, green, blue) is stretched on its own between its darkest and
            lightest values, which undoes most of the fading of one dye; then "fuerte".

    python colores.py preparar     # build the three versions of each faded photo (_trabajo/colores/)
    python colores.py              # open the page; each choice is saved at once to colores-elegidos.csv

construir.py reads colores-elegidos.csv and builds each photo with the version chosen for it.
"""
import csv
import json
import os
import sys
import threading
import time
import webbrowser
from concurrent.futures import ProcessPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

import cv2
import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, os.path.expanduser(os.environ.get("ALBUM_PROYECTO", "~/album-proyecto") + "/_faces"))
import restore as R  # noqa: E402

DIR = HERE / "colores"
ANSWERS = HERE / "colores-elegidos.csv"
NIVELES = ("suave", "fuerte", "maxima")
PORTS = range(8791, 8801)
SHOW_PX = 1100


def restore_color_nivel(rgb, nivel):
    """restore.restore_color with its limits opened ("fuerte"), or after a per-channel stretch ("maxima")."""
    if nivel == "suave":
        return R.restore_color(rgb)
    den = cv2.fastNlMeansDenoisingColored(rgb, None, h=R.DENOISE_H, hColor=R.DENOISE_H,
                                          templateWindowSize=7, searchWindowSize=21)
    f = (R.DENOISE_MIX * den.astype(np.float32) + (1 - R.DENOISE_MIX) * rgb.astype(np.float32)) / 255
    info = {"nivel": nivel}
    if nivel == "maxima":                       # each dye layer stretched on its own
        lo, hi = np.percentile(R.inner(f).reshape(-1, 3), [0.3, 99.7], axis=0)
        f = np.clip((f - lo) / np.maximum(hi - lo, 0.2), 0, 1).astype(np.float32)
        info["canales"] = " ".join(f"{a * 255:.0f}-{b * 255:.0f}" for a, b in zip(lo, hi))
    lin = R.to_linear(f)                        # white patch, full strength
    p = np.percentile(R.inner(lin).reshape(-1, 3), 99.5, axis=0)
    g = np.clip(p.mean() / np.maximum(p, 1e-4), 0.6, 1.6)
    f = R.to_srgb(lin * g.astype(np.float32))
    lab = cv2.cvtColor(f, cv2.COLOR_RGB2Lab)
    small = R.inner(lab).reshape(-1, 3).copy()
    lo, hi = np.percentile(small[:, 0], [0.5, 99.5])
    lo, hi = min(lo, 40.0), max(hi, 70.0)
    for x in (lab, small):
        x[..., 0] = np.clip((x[..., 0] - lo) * (100.0 / (hi - lo)), 0, 100)
    est = {}
    for key, a, b, _ in R.BANDS:                # the whole cast at each tone, also in skin tones
        m = (small[:, 0] >= a) & (small[:, 0] < b)
        est[key] = R.nearest_mode(small[m, 1:]) if m.mean() >= 0.03 else None
    mid = est["m"] if est["m"] is not None else np.zeros(2, np.float32)
    shift = {"m": mid, "s": est["s"] if est["s"] is not None else mid, "h": est["h"] if est["h"] is not None else mid}
    R.apply_shift(lab, shift)
    R.apply_shift(small, shift)
    c90 = float(np.percentile(np.hypot(small[:, 1], small[:, 2]), 90))
    gain = float(np.clip(34.0 / max(c90, 1e-3), 1.0, 1.5))
    lab[..., 1:] *= gain
    lab[..., 0] = R.smoothstep_blend(lab[..., 0] / 100, 0.12) * 100
    out = np.clip(cv2.cvtColor(lab, cv2.COLOR_Lab2RGB), 0, 1)
    info.update({"levels": f"{lo:.0f}-{hi:.0f}", "saturation": f"{gain:.2f}",
                 **{f"fix_{k}": f"{v[0]:+.1f}/{v[1]:+.1f}" for k, v in shift.items()}})
    return (out * 255 + 0.5).astype(np.uint8), info


def elegidos():
    """{photo: chosen version} from colores-elegidos.csv ("suave" when nothing was chosen)."""
    if not ANSWERS.exists():
        return {}
    return {r["archivo"]: r["version"] for r in csv.DictReader(open(ANSWERS, encoding="utf-8"))
            if r["version"] in NIVELES}


# ---- preparing the three versions: the photo's own build, with the restoration step captured ----

def _prepare(names):
    import construir as C
    cv2.setNumThreads(1)
    caught = {}

    def catch(name, rgb, kind):                  # the build's restoration step: keep its input
        caught["rgb"] = rgb
        return R.restore_mono(rgb) if kind == "mono" else R.restore_color(rgb)
    C.restaurar = catch
    C.OUT = DIR / "_suave"                      # the build's own output goes aside, fotos/ is not touched
    geo = {r["file"]: r for r in json.load(open(HERE / "geometria.json"))}
    spread = json.load(open(HERE / "spread.json"))
    shots = {r["file"][:-4]: r["source_shot"] for r in csv.DictReader(open(C.CROPS / "manifest.csv"))
             if "/" not in r["file"]}
    shots.update({n: t["toma"] for n, t in C.K.TOMA.items()})
    out = []
    for name in names:
        caught.clear()
        full = icc = None
        if geo.get(name, {}).get("status") in ("corregir", "rescatada") or name in C.K.ESQUINAS or name in C.K.TOMA:
            full, icc = C.sp.load_rgb(C.CAMERA / shots[name])
        (C.OUT / name[:2]).mkdir(parents=True, exist_ok=True)
        C.build(name, geo.get(name, {}), spread.get(name, 0.0), full, icc)
        rgb = caught["rgb"]
        for nivel in NIVELES:
            res, info = restore_color_nivel(rgb, nivel)
            im = Image.fromarray(res)
            im.thumbnail((SHOW_PX, SHOW_PX), Image.LANCZOS)
            im.save(DIR / f"{name}-{nivel}.jpg", "JPEG", quality=90)
            out.append((name, nivel, info))
    return out


def preparar():
    import clasificacion as K
    DIR.mkdir(exist_ok=True)
    names = sorted(K.DESVAIDA)
    chunks = [names[i::os.cpu_count()] for i in range(os.cpu_count())]
    with ProcessPoolExecutor(max_workers=os.cpu_count()) as ex:
        for res in ex.map(_prepare, [c for c in chunks if c]):
            for name, nivel, info in res:
                print(name, nivel, info.get("levels"), info.get("saturation"), info.get("canales", ""), flush=True)
    import shutil
    shutil.rmtree(DIR / "_suave", ignore_errors=True)
    print(f"{len(names)} photos, 3 versions each, in {DIR}")


# ---- the page ----

class Handler(BaseHTTPRequestHandler):
    app = None

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        return self.headers.get("Host", "") in self.app["hosts"]

    def do_GET(self):
        if not self.allowed():
            return self.send(403, b"forbidden", "text/plain")
        path = unquote(urlparse(self.path).path)
        if path == "/":
            return self.send(200, PAGE.encode(), "text/html; charset=utf-8")
        if path == "/api/estado":
            with self.app["lock"]:
                body = json.dumps({"fotos": self.app["names"], "elegidos": self.app["answers"]}).encode()
            return self.send(200, body, "application/json")
        base = os.path.basename(path)
        if path.startswith("/img/") and base[:-4] in self.app["images"]:
            with open(DIR / base, "rb") as fh:
                return self.send(200, fh.read(), "image/jpeg")
        return self.send(404, b"not found", "text/plain")

    def do_POST(self):
        ctype = self.headers.get("Content-Type", "").split(";")[0].strip()
        if not self.allowed() or ctype != "application/json" or urlparse(self.path).path != "/api/eleccion":
            return self.send(403, b"forbidden", "text/plain")
        try:
            d = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            name, version = d["archivo"], d["version"]
            if name not in self.app["names"] or version not in NIVELES + ("",):
                raise ValueError(name)
        except (ValueError, KeyError, TypeError):
            return self.send(400, b"bad request", "text/plain")
        with self.app["lock"]:
            if version:
                self.app["answers"][name] = version
            else:
                self.app["answers"].pop(name, None)
            with open(ANSWERS, "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["archivo", "version", "hora"])
                stamp = time.strftime("%Y-%m-%d %H:%M:%S")
                w.writerows([n, v, stamp] for n, v in sorted(self.app["answers"].items()))
        self.send(200, b'{"ok": true}', "application/json")


def servir(abrir=True):
    import clasificacion as K
    names = [n for n in sorted(K.DESVAIDA) if all((DIR / f"{n}-{v}.jpg").exists() for v in NIVELES)]
    if not names:
        sys.exit("Run first: python colores.py preparar")
    app = {"names": names, "answers": elegidos(), "lock": threading.Lock(),
           "images": {f"{n}-{v}" for n in names for v in NIVELES}}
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
    print(f"{len(names)} photos. Choices go to {ANSWERS}\nOpen {url}  (Ctrl+C to stop)", flush=True)
    if abrir:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


PAGE = r"""<!doctype html>
<html lang="es"><head><meta charset="utf-8"><title>Color de las fotos desvaídas</title>
<style>
 body{margin:0;font:15px -apple-system,Helvetica,sans-serif;background:#222;color:#eee}
 header{position:sticky;top:0;background:#111;padding:10px 16px;z-index:2;border-bottom:1px solid #333}
 header b{color:#ffd24a} .k{display:inline-block;border:1px solid #777;border-radius:4px;padding:0 5px;margin:0 2px;color:#fff}
 .foto{padding:14px 16px 22px;border-bottom:1px solid #333}
 .foto.actual{background:#2c2c2c} .foto h2{margin:0 0 8px;font-size:16px;font-weight:600}
 .foto h2 span{font-weight:400;color:#aaa;margin-left:10px}
 .fila{display:flex;gap:12px} .op{flex:1;cursor:pointer;border:3px solid transparent;border-radius:6px;padding:4px;background:#1a1a1a}
 .op img{width:100%;display:block;border-radius:3px} .op p{margin:6px 2px 0;color:#ccc}
 .op.elegida{border-color:#ffd24a} .op.elegida p{color:#ffd24a;font-weight:600}
 #grande{display:none;position:fixed;inset:0;background:#000d;z-index:5;align-items:center;justify-content:center}
 #grande img{max-width:96vw;max-height:94vh}
</style></head><body>
<header><b>Color de las fotos muy desvaídas.</b> Para cada foto, elige la versión que se vea más natural:
<span class="k">1</span> como está ahora (suave) · <span class="k">2</span> más fuerte · <span class="k">3</span> máxima ·
<span class="k">↑</span><span class="k">↓</span> otra foto · <span class="k">Espacio</span> ver en grande ·
<span class="k">⌫</span> borrar. También puedes hacer clic. Cada elección se guarda al momento.
<span id="cuenta"></span></header>
<div id="lista"></div>
<div id="grande"><img></div>
<script>
const NOMBRES={suave:"1 · como está ahora (suave)",fuerte:"2 · más fuerte",maxima:"3 · máxima (canal por canal)"};
const NIV=["suave","fuerte","maxima"];
let fotos=[],eleg={},cur=0,zoom=null;
async function cargar(){const r=await fetch("/api/estado");const d=await r.json();fotos=d.fotos;eleg=d.elegidos;pintar();}
function pintar(){
 const L=document.getElementById("lista");L.innerHTML="";
 fotos.forEach((n,i)=>{const f=document.createElement("div");f.className="foto";f.id="f"+i;
  f.innerHTML=`<h2>${n}<span>${i+1} de ${fotos.length}</span></h2><div class="fila">`+
   NIV.map(v=>`<div class="op" data-v="${v}"><img loading="lazy" src="/img/${n}-${v}.jpg"><p>${NOMBRES[v]}</p></div>`).join("")+`</div>`;
  f.querySelectorAll(".op").forEach(o=>o.onclick=()=>{cur=i;elegir(o.dataset.v);});
  L.appendChild(f);});
 marcar();ir(0,false);
}
function marcar(){
 fotos.forEach((n,i)=>document.querySelectorAll(`#f${i} .op`).forEach(o=>o.classList.toggle("elegida",eleg[n]===o.dataset.v)));
 const k=Object.keys(eleg).length;document.getElementById("cuenta").textContent=` — elegidas ${k} de ${fotos.length}`+(k===fotos.length?" ✓ listo, ya puedes cerrar la página":"");
}
function ir(i,scroll=true){cur=Math.max(0,Math.min(fotos.length-1,i));
 document.querySelectorAll(".foto").forEach((f,j)=>f.classList.toggle("actual",j===cur));
 if(scroll)document.getElementById("f"+cur).scrollIntoView({behavior:"smooth",block:"center"});}
async function elegir(v){const n=fotos[cur];
 const r=await fetch("/api/eleccion",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({archivo:n,version:v})});
 if(!r.ok){alert("No se pudo guardar");return;}
 if(v)eleg[n]=v;else delete eleg[n];marcar();if(v&&cur<fotos.length-1)setTimeout(()=>ir(cur+1),250);}
function grande(v){const G=document.getElementById("grande");
 if(zoom){G.style.display="none";zoom=null;return;}
 zoom=v||eleg[fotos[cur]]||"suave";G.querySelector("img").src=`/img/${fotos[cur]}-${zoom}.jpg`;G.style.display="flex";}
document.getElementById("grande").onclick=()=>grande();
document.addEventListener("keydown",e=>{
 if(e.key>="1"&&e.key<="3"){if(zoom){zoom=NIV[+e.key-1];document.querySelector("#grande img").src=`/img/${fotos[cur]}-${zoom}.jpg`;return;}
  elegir(NIV[+e.key-1]);e.preventDefault();}
 else if(e.key==="ArrowDown"||e.key==="Tab"){ir(cur+1);e.preventDefault();}
 else if(e.key==="ArrowUp"){ir(cur-1);e.preventDefault();}
 else if(e.key===" "){grande();e.preventDefault();}
 else if(e.key==="Escape"&&zoom){grande();}
 else if(e.key==="Backspace"){elegir("");e.preventDefault();}
});
cargar();
</script></body></html>"""


if __name__ == "__main__":
    if sys.argv[1:2] == ["preparar"]:
        preparar()
    else:
        servir("--no-abrir" not in sys.argv)
