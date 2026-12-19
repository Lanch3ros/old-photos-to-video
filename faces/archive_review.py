#!/usr/bin/env python3
"""archive_review.py : review page for the doubtful faces of the archive, like the contact sheet.

Served from 127.0.0.1 only (nothing leaves the Mac). Faces come from face-names.json
(archive_names.py): the doubtful ones by suggested person, the babies, group 36 and, last, the
faces named by likeness for an optional look. Every key press is saved at once to
_faces/archive/face-review.csv, so the page can be closed and opened again; archive_names.py
reads that file and the answers win over everything else.

Keys: S or Enter = yes (the first suggestion), 1-6 = that suggestion, N = no / not known,
X = not a face, E = type another name, Backspace = clear, Space = the whole photo,
A = all the faces still unanswered in this section are this person, Tab = next section.

    venv/bin/python archive_review.py [--no-open] [--repeated] [--new]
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

import group_names as N

HOME = os.path.expanduser(os.environ.get("ALBUM_PROJECT", "~/album-project"))
DATA = os.path.join(HOME, "_faces", "archive")
PHOTOS = os.path.join(HOME, "archive", "photos")
CACHE = os.path.join(DATA, "review")
ANSWERS = os.path.join(DATA, "face-review.csv")
PORTS = range(8781, 8791)
FIELDS = ["face_key", "file", "answer", "name", "time"]
FACE_PX, PHOTO_PX, BIG_PX = 220, 640, 2000
ORDER = [N.GRANDFATHER, N.GRANDMOTHER, N.CHILD_1, N.CHILD_2, N.CHILD_3, N.CHILD_4]

# crops that were later cut into their prints were moved out of the archive; their faces still show
REPLACED = os.path.expanduser(os.environ.get("ARCHIVE_REPLACED", os.path.join(HOME, "archive", "_replaced")))


def photo_path(fn):
    p = os.path.join(PHOTOS, fn[:2], fn + ".jpg")
    return p if os.path.exists(p) else os.path.join(REPLACED, fn + ".jpg")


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
    sys.path.insert(0, os.path.join(HOME, "archive", "_work"))
    import classification as K
    by = {}
    for r in recs:
        if r["status"] in ("group", "auto", "reviewed") and r["name"] and r["file"] not in K.MULTI:
            by.setdefault((r["file"], r["name"]), []).append(r)
    return [r for rs in by.values() if len(rs) > 1 for r in rs]


CHILD_3_BORN = "1972-11-30"     # the third child's birth date (set yours): babies after it get a second look


def babies_after_child_3(recs, dates, already):
    """Babies tagged as the second child in photos from after the third child was born: on the first page
    the same key could mean either of them, so these are worth a second look."""
    return [r for r in recs if r.get("proposal") == "review" and r["reason"].startswith("baby")
            and r["name"] == N.CHILD_2 and r["face_key"] not in already
            and (dates.get(r["file"], {}).get("date") or "") >= CHILD_3_BORN[:7]]


def build_items(repeated_only=False, new_only=False):
    recs = json.load(open(os.path.join(DATA, "face-names.json")))
    dates = json.load(open(os.path.join(HOME, "archive", "_work", "dates.json")))
    raw = {f"{r['file']}:{r['face']}": r for r in csv.DictReader(open(os.path.join(DATA, "faces.csv")))}
    if repeated_only:
        want = repeated(recs)
        extra = babies_after_child_3(recs, dates, {r["face_key"] for r in want})
        want += extra
        extra = {r["face_key"] for r in extra}
    else:
        want = [r for r in recs if r["proposal"] in ("review", "auto")]
        if new_only:   # 2026-12-12: only faces not answered yet, and named-by-likeness ones only if new
            before = {f"{r['file']}:{r['face']}" for r in
                      csv.DictReader(open(os.path.join(DATA, "faces.before-2026-12-12.csv")))}
            done = load_answers()
            want = [r for r in want if r["face_key"] not in done and
                    (r["proposal"] == "review" or r["face_key"] not in before)]
    items, crops, photos = [], {}, set()
    for r in want:
        reason = r["reason"]
        if repeated_only and r["face_key"] in extra:
            sec = "babies72"
            reason = ("You marked this as the second child, but the photo is from after the third was born, "
                      "and on the other page key 2 was not always the same person.")
            r = dict(r, suggestions=list(dict.fromkeys([r["name"]] + N.CHILDREN)), proposal="repeated",
                     proposed_name="")
        elif repeated_only:
            sec = "repeated"
            others = [x["face_key"] for x in want if x["file"] == r["file"] and x["name"] == r["name"]
                      and x["face_key"] != r["face_key"]]
            reason = (f"Another face in this photo has the name {r['name']} ({', '.join(others)}): "
                      "only one of them can be that person.")
            alts = N.CHILDREN if r["name"] in N.CHILDREN else r["suggestions"]
            r = dict(r, suggestions=list(dict.fromkeys([r["name"]] + list(alts)))[:6],
                     proposal="repeated", proposed_name="")
        elif r["proposal"] == "auto":
            sec = "auto"
        elif reason.startswith("baby"):
            sec = "babies"
        elif reason.startswith("Group 36"):
            sec = "g36"
        else:
            sec = r["suggestions"][0] if r["suggestions"] else "others"
        f = dates.get(r["file"], {})
        W, H = r["size"]
        x1, y1, x2, y2 = r["box"]
        items.append({
            "face_key": r["face_key"], "file": r["file"], "sec": sec, "date": f.get("label", ""),
            "text": f.get("text", ""), "reason": reason, "s1": r["s1"],
            "auto": r["proposed_name"] if r["proposal"] == "auto" else "",
            "sug": r["suggestions"] if r["proposal"] != "auto" else [r["proposed_name"]] + [
                s for s in r["suggestions"] if s != r["proposed_name"]],
            "box": [x1 / W, y1 / H, (x2 - x1) / W, (y2 - y1) / H],
            "closest": {n: safe(k) for n, k in r.get("closest", {}).items()},
            "order": (f.get("year") or 9999, r["file"], x1) if not repeated_only else (r["file"], x1),
        })
        photos.add(r["file"])
        for k in [r["face_key"]] + list(r.get("closest", {}).values()):
            q = raw[k]
            crops[k] = (k, q["file"], int(q["rot"]), [float(q[c]) for c in ("x1", "y1", "x2", "y2")],
                        os.path.join(CACHE, "faces", safe(k) + ".jpg"))
    items.sort(key=lambda it: it["order"])
    count = {}
    for it in items:
        count[it["sec"]] = count.get(it["sec"], 0) + 1
    special = ("others", "babies", "g36", "auto", "repeated", "babies72")
    people = ORDER + sorted((p for p in count if p not in ORDER and p not in special), key=lambda p: (-count[p], p))
    for it in items:
        del it["order"]
    sections = [{"id": p, "title": p} for p in people if any(it["sec"] == p for it in items)]
    for sid, title in (("repeated", "The same person twice in one photo"),
                       ("babies72", "Babies born after the third child"),
                       ("others", "Other faces"), ("babies", "Babies"), ("g36", "Group 36"),
                       ("auto", "Named by likeness (optional check)")):
        if any(it["sec"] == sid for it in items):
            sections.append({"id": sid, "title": title})
    for sub in ("faces", "photos", "large"):
        os.makedirs(os.path.join(CACHE, sub), exist_ok=True)
    jobs_c = [c for c in crops.values() if not os.path.exists(c[4])]
    jobs_p = [(fn, PHOTO_PX, os.path.join(CACHE, "photos", fn + ".jpg")) for fn in photos
              if not os.path.exists(os.path.join(CACHE, "photos", fn + ".jpg"))]
    if jobs_c or jobs_p:
        print(f"Making {len(jobs_c)} face crops and {len(jobs_p)} photo thumbnails ...", flush=True)
        with ProcessPoolExecutor(os.cpu_count()) as ex:
            list(ex.map(face_crop, jobs_c, chunksize=8))
            list(ex.map(shrink, jobs_p, chunksize=4))
    names = sorted(set(N.PEOPLE) | {n for it in items for n in it["sug"]})
    return items, sections, names, {safe(k) for k in crops}, photos


def load_answers():
    out = {}
    if os.path.exists(ANSWERS):
        for r in csv.DictReader(open(ANSWERS, encoding="utf-8")):
            out[r["face_key"]] = r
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
        if path == "/api/state":
            with app["lock"]:
                body = json.dumps({"items": app["items"], "sections": app["sections"], "names": app["names"],
                                   "answers": app["shown"]}, ensure_ascii=False).encode()
            return self.send(200, body, "application/json; charset=utf-8")
        name = os.path.basename(path)[:-4] if path.endswith(".jpg") else None
        if path.startswith("/face/") and name in app["crops"]:
            f = os.path.join(CACHE, "faces", name + ".jpg")
        elif path.startswith("/photo/") and name in app["photos"]:
            f = os.path.join(CACHE, "photos", name + ".jpg")
        elif path.startswith("/large/") and name in app["photos"]:
            f = os.path.join(CACHE, "large", name + ".jpg")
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
        if urlparse(self.path).path != "/api/answer":
            return self.send(404, b"not found", "text/plain")
        try:
            d = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            key, resp = d["face_key"], d.get("answer", "")
            name = " ".join(str(d.get("name") or "").split())[:80]
            if key not in self.app["files"] or resp not in ("name", "no", "not-a-face", "") or \
                    (resp == "name" and not name):
                raise ValueError(key)
        except (ValueError, KeyError, TypeError):
            return self.send(400, b"bad request", "text/plain")
        with self.app["lock"]:
            if resp:
                self.app["answers"][key] = {"face_key": key, "file": self.app["files"][key], "answer": resp,
                                            "name": name if resp == "name" else "",
                                            "time": time.strftime("%Y-%m-%d %H:%M:%S")}
                self.app["shown"][key] = self.app["answers"][key]
            else:
                self.app["answers"].pop(key, None)
                self.app["shown"].pop(key, None)
            save_answers(self.app["answers"])
        self.send(200, b'{"ok": true}', "application/json")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-open", action="store_true", help="do not open the browser")
    ap.add_argument("--repeated", action="store_true",
                    help="only the single prints where one name is on two faces")
    ap.add_argument("--new", action="store_true",
                    help="only the faces added on 2026-12-12 and the doubtful ones not answered yet")
    a = ap.parse_args()
    items, sections, names, crops, photos = build_items(a.repeated, a.new)
    answers = load_answers()
    shown = answers
    if a.repeated:        # those faces start unanswered, except answers given since the first page was done
        mine = {it["face_key"] for it in items}
        cutoff = max((v["time"] for k, v in answers.items() if k not in mine), default="")
        shown = {k: v for k, v in answers.items() if k in mine and v["time"] > cutoff}
    app = {"items": items, "sections": sections, "names": names, "crops": crops, "photos": photos,
           "files": {it["face_key"]: it["file"] for it in items}, "answers": answers, "shown": shown,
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
    pending = sum(1 for it in items if it["sec"] != "auto" and it["face_key"] not in app["shown"])
    print(f"{len(items)} faces ({pending} to answer) in {len(sections)} sections. Answers go to {ANSWERS}")
    print(f"Open {url}  (Ctrl+C to stop)", flush=True)
    if not a.no_open:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Face review</title>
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
.cell.yes{border-color:#3a9a55}.cell.other{border-color:#3a74c4}.cell.no,.cell.notface{border-color:#a33}
.cell.no .pics,.cell.notface .pics{opacity:.35}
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
.yes .ans{color:#7d7}.other .ans{color:#8bf}.no .ans,.notface .ans{color:#f88}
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
 <div id="help"><b>S</b> or <b>Enter</b> yes (no. 1) &middot; <b>1–6</b> that person &middot; <b>N</b> no / don't know &middot;
 <b>X</b> not a face &middot; <b>E</b> type another name &middot; <b>⌫</b> clear &middot; <b>Space</b> see the whole photo &middot;
 <b>A</b> all the ones left in this section are that person &middot; <b>Tab</b> next section &middot; arrows to move.
 Everything is saved at once.</div>
</header>
<div id="title"></div>
<div id="grid"></div>
<div id="view"><div id="bigwrap"><img id="big" alt=""><div id="bigbox"></div></div><div id="info"></div></div>
<dialog id="dlg"><form method="dialog"><div style="margin-bottom:6px">This person's name:</div>
<input id="nm" list="names" autocomplete="off"><datalist id="names"></datalist>
<div style="margin-top:8px;color:#999;font-size:12px">Enter saves &middot; Esc cancels</div></form></dialog>
<script>
let items = [], secs = [], names = [], ans = {}, sec = null, list = [], cur = 0, viewing = false;
const grid = document.getElementById("grid"), view = document.getElementById("view"),
      big = document.getElementById("big"), bigbox = document.getElementById("bigbox"),
      info = document.getElementById("info"), dlg = document.getElementById("dlg"), nm = document.getElementById("nm");
const esc = s => String(s).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const short = n => n.split(" ").slice(0, 2).join(" ");
const isPerson = id => !["others", "babies", "g36", "auto", "repeated", "babies72"].includes(id);

function state(it) {
  const a = ans[it.face_key];
  if (!a) return it.auto ? {cls: "", txt: `<span class="autoname">named by likeness: ${esc(it.auto)}</span>`} : {cls: "", txt: ""};
  if (a.answer === "no") return {cls: "no", txt: it.auto ? "not " + esc(short(it.auto)) : "no / don't know"};
  if (a.answer === "not-a-face") return {cls: "notface", txt: "not a face"};
  return {cls: a.name === it.sug[0] ? "yes" : "other", txt: "✓ " + esc(a.name)};
}
const pending = id => items.filter(it => it.sec === id && !ans[it.face_key]).length;

function renderSecs() {
  const box = document.getElementById("secs");
  box.innerHTML = "";
  for (const s of secs) {
    const n = items.filter(it => it.sec === s.id).length, p = pending(s.id);
    const b = document.createElement("button");
    b.className = (s.id === sec ? "on " : "") + (p === 0 || s.id === "auto" ? "done" : "");
    b.innerHTML = `${esc(isPerson(s.id) ? short(s.title) : s.title)} (${n})` +
      (s.id === "auto" ? "" : `<span class="p">${p ? p + " left" : "✓"}</span>`);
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
  const sub = isPerson(id) ? "faces that look like this person, but not enough to name them without asking you" :
    id === "babies" ? "face recognition cannot tell babies apart; the writing on the photo is shown below" :
    id === "g36" ? "group 36 was a mix" :
    id === "repeated" ? "both faces of each photo are side by side: S keeps the name, another number changes it, N removes it" :
    id === "babies72" ? "S keeps the second child; 3 is the third; N if you don't know" :
    id === "auto" ? "already named because they look very alike; check whether any is wrong (N)" : "";
  document.getElementById("title").innerHTML = esc(s.title) + `<small>${sub}</small>`;
  grid.innerHTML = list.length ? "" : '<div id="empty">Nothing here.</div>';
  list.forEach((it, i) => {
    const d = document.createElement("div");
    d.className = "cell";
    d.onclick = () => { cur = i; mark(); };
    d.ondblclick = () => { cur = i; openView(); };
    grid.appendChild(d);
    paint(i);
  });
  const first = list.findIndex(it => !ans[it.face_key]);
  cur = first < 0 ? 0 : first;
  renderSecs(); fitHeader(); scrollTo(0, 0); mark(true);
}

function paint(i) {
  const d = grid.children[i], it = list[i];
  if (!d || !it) return;
  const st = state(it), a = ans[it.face_key];
  const [x, y, w, h] = it.box.map(v => (v * 100).toFixed(2) + "%");
  const sugs = it.sug.slice(0, 6).map((n, k) => {
    const ref = it.closest[n] ? `<img loading="lazy" src="/face/${encodeURIComponent(it.closest[n])}.jpg" title="the face of ${esc(n)} that looks most like it">` : "";
    const chosen = a && a.answer === "name" && a.name === n ? " chosen" : "";
    return `<div class="sug${chosen}"><span class="k">${k + 1}</span>${ref}<span>${esc(n)}</span></div>`;
  }).join("");
  d.className = "cell " + st.cls + (i === cur ? " cur" : "");
  d.innerHTML = `<div class="pics"><img class="face" loading="lazy" src="/face/${encodeURIComponent(it.face_key.replace(":", "_"))}.jpg">` +
    `<div class="ctx"><img loading="lazy" src="/photo/${encodeURIComponent(it.file)}.jpg"><div class="box" style="left:${x};top:${y};width:${w};height:${h}"></div></div></div>` +
    sugs + `<div class="meta">${esc(it.file)}${it.date ? " · " + esc(it.date) : ""}${it.text ? " · «" + esc(it.text) + "»" : ""}</div>` +
    (it.reason && !it.auto ? `<div class="why">${esc(it.reason)}</div>` : "") + `<div class="ans">${st.txt}</div>`;
}

function mark(scroll = true) {
  grid.querySelectorAll(".cur").forEach(c => c.classList.remove("cur"));
  const d = grid.children[cur];
  if (d && list.length) { d.classList.add("cur"); if (scroll) d.scrollIntoView({block: "nearest"}); }
  if (viewing) show();
}
function move(step) { cur = Math.max(0, Math.min(list.length - 1, cur + step)); mark(); }
const columns = () => getComputedStyle(grid).gridTemplateColumns.split(" ").length;

function answer(it, kind, name) {
  const body = {face_key: it.face_key, answer: kind, name: name || ""};
  if (kind) ans[it.face_key] = {answer: kind, name: name || ""}; else delete ans[it.face_key];
  return fetch("/api/answer", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)})
    .then(r => { if (!r.ok) alert("Not saved (" + r.status + ")"); })
    .catch(() => alert("Not saved: is archive_review.py still running?"));
}
function answered(advance) {
  paint(cur); renderSecs();
  if (advance) {
    const next = list.findIndex((it, i) => i > cur && !ans[it.face_key]);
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
      answer(it, "name", v); answered(true);
    }
    dlg.returnValue = "";
  };
}
function fillNames() { document.getElementById("names").innerHTML = names.map(n => `<option value="${esc(n)}">`).join(""); }

function openView() { viewing = true; view.style.display = "block"; show(); }
function closeView() { viewing = false; view.style.display = "none"; mark(); }
function show() {
  const it = list[cur];
  if (!it) return;
  const src = "/large/" + encodeURIComponent(it.file) + ".jpg";
  if (big.getAttribute("src") !== src) big.src = src;
  const [x, y, w, h] = it.box.map(v => (v * 100).toFixed(2) + "%");
  Object.assign(bigbox.style, {left: x, top: y, width: w, height: h});
  const st = state(it);
  info.innerHTML = `<b>${esc(it.file)}</b> · ${cur + 1}/${list.length}${it.date ? " · " + esc(it.date) : ""}` +
    (it.text ? ` · «${esc(it.text)}»` : "") + "<br>" +
    it.sug.slice(0, 6).map((n, k) => `<b>${k + 1}</b> ${esc(n)}`).join(" &nbsp; ") +
    ` &nbsp; · &nbsp; ${st.txt || "not answered"} &nbsp; · &nbsp; Esc or Space goes back`;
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
  else if (u === "S" || k === "Enter") { if (it.sug.length) { answer(it, "name", it.sug[0]); answered(true); } }
  else if (/^[1-6]$/.test(k)) { const n = it.sug[+k - 1]; if (n) { answer(it, "name", n); answered(true); } }
  else if (u === "N") { answer(it, "no"); answered(true); }
  else if (u === "X") { answer(it, "not-a-face"); answered(true); }
  else if (u === "E") { e.preventDefault(); askName(it); return; }
  else if (k === "Backspace" || k === "Delete") { answer(it, ""); answered(false); }
  else if (u === "A") {
    if (!isPerson(sec)) return;
    const todo = list.filter(x => !ans[x.face_key]);
    if (!todo.length || !confirm(`Are the ${todo.length} faces left in this section all ${sec}?`)) return;
    Promise.all(todo.map(x => answer(x, "name", sec))).then(() => openSec(sec));
  }
  else return;
  e.preventDefault();
});
nm.addEventListener("keydown", e => { if (e.key === "Escape") { dlg.returnValue = "cancel"; } });
fetch("/api/state").then(r => r.json()).then(s => {
  items = s.items; secs = s.sections; names = s.names;
  for (const [k, a] of Object.entries(s.answers)) ans[k] = {answer: a.answer, name: a.name};
  fillNames();
  const first = secs.find(x => x.id !== "auto" && pending(x.id)) || secs[0];
  openSec(first.id);
});
</script></body></html>
"""

if __name__ == "__main__":
    main()
