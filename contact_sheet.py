#!/usr/bin/env python3
"""Pick the photos for the video out of the crops split_pages.py made.

    python contact_sheet.py CROPS_DIR             tag photos in a local web page
    python contact_sheet.py CROPS_DIR --export    copy the chosen ones to CROPS_DIR/../selected

The page is served from 127.0.0.1 only. Thumbnails are cached in
CROPS_DIR/_thumbs and every change is saved to CROPS_DIR/tags.csv, so you can
stop and pick up where you left off. Crop files are never changed: a rotation
is stored, and only applied to the copies the export makes.

Keys: click or Enter opens a photo, arrows move, Esc goes back to the grid.
1-4 set the chapter (press again to clear), A animate, C colorize, K a child
or teen is in it (Kling rather than Flow), X reject, R rotate 90 degrees,
N note, O the shot's overlay from _debug.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import sys
import threading
import webbrowser
from concurrent.futures import ProcessPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from PIL import Image

CHAPTERS = {1: "1-couple", 2: "2-family", 3: "3-grandchildren", 4: "4-today"}
FIX_FLAGS = ("large", "overlap", "strip", "edge")   # export list 2 and the "flagged" filter
SMALL = 1200        # px on the short side: below this, worth re-shooting up close
THUMB = 400         # px on the long side
PORTS = range(8765, 8776)
TAG_FIELDS = ["file", "chapter", "animate", "colorize", "kid", "reject", "rotate", "note"]


def order(name: str) -> tuple:
    """Album, page, print order for names like A1-003-12.jpg."""
    m = re.match(r"(.+)-(\d+)-(\d+)\.jpg$", name)
    return (m[1], int(m[2]), int(m[3])) if m else (name, 0, 0)


def load_items(crops: Path) -> list[dict]:
    items = []
    with open(crops / "manifest.csv", newline="") as f:
        for r in csv.DictReader(f):
            name = r["file"]
            if "/" in name or not (crops / name).is_file():
                continue                       # a separator in _review/, or a crop since removed
            w, h = int(r["width"]), int(r["height"])
            overlay = f"{r['album']}-{int(r['page']):03d}.jpg"
            items.append({
                "file": name, "w": w, "h": h, "source": r["source_shot"],
                "flags": [x for x in r["flags"].split(";") if x],
                "small": min(w, h) < SMALL,
                "overlay": overlay if (crops / "_debug" / overlay).is_file() else None,
            })
    items.sort(key=lambda it: order(it["file"]))
    return items


def blank() -> dict:
    return {"chapter": 0, "A": False, "C": False, "K": False, "X": False, "rot": 0, "note": ""}


def load_tags(path: Path) -> dict[str, dict]:
    tags = {}
    if path.exists():
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                tags[r["file"]] = {
                    "chapter": int(r["chapter"] or 0), "A": r["animate"] == "1",
                    "C": r["colorize"] == "1", "K": r["kid"] == "1", "X": r["reject"] == "1",
                    "rot": int(r["rotate"] or 0) % 360, "note": r["note"]}
    return tags


def save_tags(path: Path, tags: dict[str, dict]) -> None:
    part = path.with_name(path.name + ".part")
    with open(part, "w", newline="") as f:
        out = csv.writer(f)
        out.writerow(TAG_FIELDS)
        for name in sorted(tags, key=order):
            t = tags[name]
            if t != blank():
                out.writerow([name, t["chapter"] or "", int(t["A"]), int(t["C"]), int(t["K"]),
                              int(t["X"]), t["rot"], t["note"]])
    os.replace(part, path)


def make_thumb(job: tuple[Path, Path]) -> None:
    src, dst = job
    part = dst.with_name(dst.name + ".part")
    with Image.open(src) as im:
        im.draft("RGB", (2 * THUMB, 2 * THUMB))     # decode the JPEG at a reduced scale
        im = im.convert("RGB")
        im.thumbnail((THUMB, THUMB), Image.Resampling.LANCZOS)
        im.save(part, "JPEG", quality=85)
    os.replace(part, dst)


def ensure_thumbs(crops: Path, items: list[dict]) -> None:
    folder = crops / "_thumbs"
    folder.mkdir(exist_ok=True)
    todo = [(crops / it["file"], folder / it["file"]) for it in items
            if not (folder / it["file"]).exists()]
    if todo:
        print(f"Making {len(todo)} thumbnails in {folder} ...", flush=True)
        with ProcessPoolExecutor(os.cpu_count()) as ex:
            list(ex.map(make_thumb, todo, chunksize=8))


class Handler(BaseHTTPRequestHandler):
    app: dict = {}

    def log_message(self, *args):
        pass

    def send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=3600" if ctype == "image/jpeg" else "no-store")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self) -> bool:
        # Only this page may talk to the server: another site open in the
        # browser can't reach it under a different host name.
        return self.headers.get("Host", "") in self.app["hosts"]

    def do_GET(self) -> None:
        if not self.allowed():
            return self.send(403, b"forbidden", "text/plain")
        app, path = self.app, unquote(urlparse(self.path).path)
        if path == "/":
            return self.send(200, PAGE.encode(), "text/html; charset=utf-8")
        if path == "/api/state":
            with app["lock"]:
                body = json.dumps({"items": app["items"], "tags": app["tags"]}).encode()
            return self.send(200, body, "application/json")
        for prefix, folder, names in (("/thumb/", app["crops"] / "_thumbs", app["files"]),
                                      ("/img/", app["crops"], app["files"]),
                                      ("/overlay/", app["crops"] / "_debug", app["overlays"])):
            if path.startswith(prefix) and path[len(prefix):] in names:
                f = folder / path[len(prefix):]
                if f.is_file():
                    return self.send(200, f.read_bytes(), "image/jpeg")
        self.send(404, b"not found", "text/plain")

    def do_POST(self) -> None:
        # A JSON body can't be sent cross-site without the server's consent.
        ctype = self.headers.get("Content-Type", "").split(";")[0].strip()
        if not self.allowed() or ctype != "application/json":
            return self.send(403, b"forbidden", "text/plain")
        if urlparse(self.path).path != "/api/tag":
            return self.send(404, b"not found", "text/plain")
        try:
            d = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            name = d["file"]
            t = {"chapter": int(d.get("chapter") or 0), "A": bool(d.get("A")), "C": bool(d.get("C")),
                 "K": bool(d.get("K")), "X": bool(d.get("X")), "rot": int(d.get("rot") or 0) % 360,
                 "note": " ".join(str(d.get("note") or "").split())[:300]}
            if name not in self.app["files"] or t["chapter"] not in CHAPTERS.keys() | {0} or t["rot"] % 90:
                raise ValueError(name)
        except (ValueError, KeyError, TypeError):
            return self.send(400, b"bad request", "text/plain")
        with self.app["lock"]:
            self.app["tags"][name] = t
            save_tags(self.app["tags_path"], self.app["tags"])
        self.send(200, b'{"ok": true}', "application/json")


def serve(crops: Path) -> None:
    items = load_items(crops)
    ensure_thumbs(crops, items)
    tags_path = crops / "tags.csv"
    app = {"crops": crops, "items": items, "files": {it["file"] for it in items},
           "overlays": {it["overlay"] for it in items if it["overlay"]},
           "tags_path": tags_path, "tags": load_tags(tags_path), "lock": threading.Lock()}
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
    chosen = sum(1 for t in app["tags"].values() if t["chapter"])
    print(f"{len(items)} crops, {chosen} chosen so far. Changes are saved to {tags_path}")
    print(f"Open {url}  (Ctrl+C to stop)", flush=True)
    webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


def export(crops: Path) -> None:
    items = {it["file"]: it for it in load_items(crops)}
    tags = load_tags(crops / "tags.csv")
    chosen = sorted(((name, t) for name, t in tags.items() if t["chapter"] and name in items),
                    key=lambda nt: order(nt[0]))
    out = crops.parent / "selected"
    if not chosen and not out.exists():
        sys.exit(f"Nothing tagged with a chapter yet in {crops / 'tags.csv'}")

    added, kept = [], 0
    for name, t in chosen:
        folder = out / CHAPTERS[t["chapter"]]
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / name
        if dest.exists():                     # never overwrite: it may have been edited by hand
            kept += 1
            continue
        if t["rot"]:
            turn = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180,
                    270: Image.Transpose.ROTATE_90}[t["rot"]]          # R turns clockwise
            with Image.open(crops / name) as im:
                im.transpose(turn).save(dest, "JPEG", quality=95)
        else:
            shutil.copy2(crops / name, dest)
        added.append(f"{CHAPTERS[t['chapter']]}/{name}")

    # Copies left from earlier exports whose photo is no longer in that chapter.
    untagged = []
    for ch, sub in CHAPTERS.items():
        folder = out / sub
        if folder.is_dir():
            for f in sorted(folder.iterdir(), key=lambda p: order(p.name)):
                now = tags.get(f.name, blank())["chapter"]
                if f.name in items and now != ch:
                    untagged.append(f"{sub}/{f.name}" + (f"  (now in {CHAPTERS[now]})" if now else ""))

    with open(out / "selected.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["file", "chapter", "animate", "colorize", "kid", "tool", "rotate", "note",
                    "flags", "width", "height", "source_shot"])
        for name, t in chosen:
            it = items[name]
            size = (it["h"], it["w"]) if t["rot"] in (90, 270) else (it["w"], it["h"])
            tool = ("Kling" if t["K"] else "Flow") if t["A"] else ""
            w.writerow([name, CHAPTERS[t["chapter"]], int(t["A"]), int(t["C"]), int(t["K"]), tool,
                        t["rot"], t["note"], ";".join(it["flags"] + ["small"] * it["small"]),
                        *size, it["source"]])

    per = {sub: sum(1 for _, t in chosen if t["chapter"] == ch) for ch, sub in CHAPTERS.items()}
    print(f"{len(chosen)} chosen: " + ", ".join(f"{sub} {n}" for sub, n in per.items()))
    print(f"Copied {len(added)} new to {out}; {kept} already there were left alone.")
    for a in added:
        print(f"  + {a}")
    if untagged:
        print(f"No longer tagged for the folder they're in ({len(untagged)}), left in place:")
        for u in untagged:
            print(f"  - {u}")
    print(f"Wrote {out / 'selected.csv'} (rewritten on every export, from tags.csv).")

    def where(name: str) -> str:
        return f"{CHAPTERS[tags[name]['chapter']]}/{name}"

    flow = [n for n, t in chosen if t["A"] and not t["K"]]
    kling = [n for n, t in chosen if t["A"] and t["K"]]
    print(f"\n(1) To animate: {len(flow)} in Flow, {len(kling)} in Kling (a child or teen in it)")
    for tool, names in (("Flow ", flow), ("Kling", kling)):
        for n in names:
            print(f"  {tool}  {where(n)}")

    fix = [n for n, _ in chosen if set(items[n]["flags"]) & set(FIX_FLAGS)]
    print(f"\n(2) To fix by hand ({len(fix)}):")
    for n in fix:
        print(f"  {where(n)}  {', '.join(f for f in items[n]['flags'] if f in FIX_FLAGS)}")

    small = sorted((nt for nt in chosen if items[nt[0]]["small"]),
                   key=lambda nt: (not nt[1]["A"], not nt[1]["C"], order(nt[0])))
    print(f"\n(3) Under {SMALL} px on the short side, to re-shoot up close ({len(small)}):")
    for n, t in small:
        marks = "".join(k for k in "AC" if t[k]) or "-"
        print(f"  {where(n)}  {items[n]['w']}x{items[n]['h']}  {marks:2}  shot {items[n]['source']}")


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Contact sheet</title>
<style>
body{margin:0;font:13px -apple-system,system-ui,sans-serif;background:#1c1c1c;color:#ddd}
header{position:sticky;top:0;z-index:5;background:#111;padding:8px 12px;display:flex;flex-wrap:wrap;gap:8px 18px;align-items:center;border-bottom:1px solid #333}
.filters button{background:#2b2b2b;color:#ddd;border:1px solid #444;border-radius:4px;padding:3px 9px;margin-right:3px;cursor:pointer;font:inherit}
.filters button.on{background:#3d7a4f;border-color:#3d7a4f;color:#fff}
#counts span{margin-right:12px;white-space:nowrap}
#counts .done{color:#7d7}
#counts .over{color:#f88}
#help{color:#888;font-size:11px}
#grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:10px;padding:12px}
.cell{background:#272727;border:2px solid transparent;border-radius:6px;padding:6px;position:relative;cursor:pointer}
.cell.cur{border-color:#fc3}
.cell.rej img{opacity:.3}
.box{aspect-ratio:1;display:flex;align-items:center;justify-content:center;overflow:hidden}
.box img{max-width:100%;max-height:100%}
.name{font-size:11px;color:#999;margin-top:4px;display:flex;justify-content:space-between}
.badges{display:flex;flex-wrap:wrap;gap:3px;margin-top:3px;min-height:15px}
.b{font-size:10px;padding:1px 4px;border-radius:3px;background:#3a3a3a;color:#fc8}
.b.small{color:#f99}
.note{font-size:11px;color:#cfc;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-height:14px}
.tags{position:absolute;top:8px;right:8px;display:flex;gap:3px}
.t{font-size:11px;font-weight:600;padding:1px 5px;border-radius:3px;color:#fff;background:#555}
.c1{background:#b03a2e}.c2{background:#2471a3}.c3{background:#1e8449}.c4{background:#7d3c98}
.tX{background:#000;color:#f55}
#view{position:fixed;inset:0;background:#000;display:none;z-index:10}
#big{position:absolute;left:50%;top:calc(50% - 24px)}
#info{position:absolute;left:0;right:0;bottom:0;padding:6px 12px;background:#111;min-height:36px;display:flex;flex-wrap:wrap;gap:4px 14px;align-items:center}
#info .b{background:#333}
#empty{padding:40px;color:#888}
</style></head><body>
<header>
 <div class="filters"><button data-f="all" class="on">all</button><button data-f="untagged">untagged</button><button data-f="tagged">tagged</button><button data-f="A">A</button><button data-f="C">C</button><button data-f="flagged">flagged</button></div>
 <div id="counts"></div>
 <div id="help">click/Enter open &middot; arrows move &middot; Esc grid &middot; 1-4 chapter &middot; A animate &middot; C colorize &middot; K kid &middot; X reject &middot; R rotate &middot; N note &middot; O overlay</div>
</header>
<div id="grid"></div>
<div id="view"><img id="big" alt=""><div id="info"></div></div>
<script>
const CH = {1: "Couple", 2: "Family", 3: "Grandchildren", 4: "Today"};
const TARGET = {1: 18, 2: 22, 3: 15, 4: 5, A: 15, C: 5};
const FIX = ["large", "overlap", "strip", "edge"];
let items = [], tags = {}, list = [], filter = "all", cur = 0, mode = "grid";
const grid = document.getElementById("grid"), view = document.getElementById("view"),
      big = document.getElementById("big"), info = document.getElementById("info");

const esc = s => String(s).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const tagOf = f => tags[f] || {chapter: 0, A: false, C: false, K: false, X: false, rot: 0, note: ""};
const badgeHTML = it => it.flags.concat(it.small ? ["small"] : [])
  .map(b => `<span class="b${b === "small" ? " small" : ""}">${b}</span>`).join("");
function tagHTML(t) {
  let s = t.chapter ? `<span class="t c${t.chapter}">${t.chapter} ${CH[t.chapter]}</span>` : "";
  for (const k of ["A", "C", "K", "X"]) if (t[k]) s += `<span class="t t${k}">${k}</span>`;
  return s;
}
function keep(it) {
  const t = tagOf(it.file);
  if (filter === "untagged") return !t.chapter && !t.X;
  if (filter === "tagged") return t.chapter > 0;
  if (filter === "A") return t.A;
  if (filter === "C") return t.C;
  if (filter === "flagged") return it.flags.some(f => FIX.includes(f));
  return true;
}

function render() {
  list = items.filter(keep);
  cur = Math.min(cur, Math.max(0, list.length - 1));
  grid.innerHTML = list.length ? "" : '<div id="empty">Nothing here.</div>';
  list.forEach((it, i) => {
    const d = document.createElement("div");
    d.className = "cell";
    d.innerHTML = `<div class="box"><img loading="lazy" alt="" src="/thumb/${encodeURIComponent(it.file)}"></div>` +
      `<div class="tags"></div><div class="name"><span>${esc(it.file.replace(/\.jpg$/, ""))}</span>` +
      `<span>${it.w}&times;${it.h}</span></div><div class="badges"></div><div class="note"></div>`;
    d.onclick = () => { cur = i; openView("photo"); };
    grid.appendChild(d);
    paint(i);
  });
  counts();
  mark(false);
}

function paint(i) {
  const d = grid.children[i], it = list[i];
  if (!d || !it) return;
  const t = tagOf(it.file);
  d.classList.toggle("rej", t.X);
  d.querySelector("img").style.transform = t.rot ? `rotate(${t.rot}deg)` : "";
  d.querySelector(".badges").innerHTML = badgeHTML(it);
  d.querySelector(".tags").innerHTML = tagHTML(t);
  d.querySelector(".note").textContent = t.note;
}

function counts() {
  const n = {1: 0, 2: 0, 3: 0, 4: 0, A: 0, C: 0};
  let chosen = 0, rejected = 0;
  for (const it of items) {
    const t = tagOf(it.file);
    if (t.X) rejected++;
    if (!t.chapter) continue;       // A and C count among the chosen photos
    chosen++; n[t.chapter]++;
    if (t.A) n.A++;
    if (t.C) n.C++;
  }
  const part = (k, label) => `<span class="${n[k] === TARGET[k] ? "done" : n[k] > TARGET[k] ? "over" : ""}">` +
    `${label} ${n[k]}/${TARGET[k]}</span>`;
  document.getElementById("counts").innerHTML = part(1, "Couple") + part(2, "Family") + part(3, "Grandchildren") +
    part(4, "Today") + part("A", "A") + part("C", "C") + `<span>chosen ${chosen}</span><span>rejected ${rejected}</span>`;
}

function mark(scroll) {
  grid.querySelectorAll(".cur").forEach(c => c.classList.remove("cur"));
  const d = grid.children[cur];
  if (d && list.length) { d.classList.add("cur"); if (scroll) d.scrollIntoView({block: "nearest"}); }
}
function move(step) {
  cur = Math.max(0, Math.min(list.length - 1, cur + step));
  mark(true);
  if (mode !== "grid") show();
}
const columns = () => getComputedStyle(grid).gridTemplateColumns.split(" ").length;

function openView(m) { mode = m; view.style.display = "block"; show(); }
function closeView() { mode = "grid"; view.style.display = "none"; mark(true); }
function show() {
  const it = list[cur];
  if (!it) return;
  const t = tagOf(it.file), overlay = mode === "overlay" && it.overlay;
  const src = overlay ? "/overlay/" + encodeURIComponent(it.overlay) : "/img/" + encodeURIComponent(it.file);
  if (big.getAttribute("src") !== src) { big.style.visibility = "hidden"; big.onload = fit; big.src = src; }
  else fit();
  const n = it.file.match(/-(\d+)\.jpg$/);
  info.innerHTML = `<b>${esc(it.file)}</b><span>${cur + 1}/${list.length}</span><span>${it.w}&times;${it.h}</span>` +
    tagHTML(t) + badgeHTML(it) + `<span>shot ${esc(it.source)}</span>` +
    (overlay ? `<span>overlay: this is print #${n ? n[1] : "?"}; O for the photo</span>` : "") +
    (mode === "overlay" && !it.overlay ? "<span>no overlay for this shot</span>" : "") +
    (t.note ? `<span class="note">${esc(t.note)}</span>` : "");
}
function fit() {
  const it = list[cur];
  if (!it || !big.naturalWidth) return;
  const rot = mode === "overlay" && it.overlay ? 0 : tagOf(it.file).rot;
  const side = rot % 180 !== 0, W = innerWidth - 20, H = innerHeight - 64;
  const w = big.naturalWidth, h = big.naturalHeight;
  const s = Math.min(W / (side ? h : w), H / (side ? w : h));
  big.style.width = w * s + "px";
  big.style.height = h * s + "px";
  big.style.transform = `translate(-50%, -50%) rotate(${rot}deg)`;
  big.style.visibility = "visible";
}

function tagKey(u) {
  const it = list[cur];
  const t = Object.assign({}, tagOf(it.file));
  if (["1", "2", "3", "4"].includes(u)) { const c = +u; t.chapter = t.chapter === c ? 0 : c; if (t.chapter) t.X = false; }
  else if (u === "A" || u === "C" || u === "K") t[u] = !t[u];
  else if (u === "X") { t.X = !t.X; if (t.X) t.chapter = 0; }
  else if (u === "R") t.rot = (t.rot + 90) % 360;
  else if (u === "N") {
    const v = prompt(`Note for ${it.file} (year, who's in it):`, t.note);
    if (v === null) return true;
    t.note = v.trim();
  }
  else return false;
  tags[it.file] = t;
  fetch("/api/tag", {method: "POST", headers: {"Content-Type": "application/json"},
                     body: JSON.stringify(Object.assign({file: it.file}, t))})
    .then(r => { if (!r.ok) alert("Not saved (" + r.status + ")"); })
    .catch(() => alert("Not saved: is contact_sheet.py still running?"));
  paint(cur);
  counts();
  if (mode !== "grid") show();
  return true;
}

document.addEventListener("keydown", e => {
  if (e.metaKey || e.ctrlKey || e.altKey || !list.length) return;
  const k = e.key, u = k.length === 1 ? k.toUpperCase() : k;
  if (mode === "grid") {
    if (k === "ArrowRight") move(1);
    else if (k === "ArrowLeft") move(-1);
    else if (k === "ArrowDown") move(columns());
    else if (k === "ArrowUp") move(-columns());
    else if (k === "Enter") openView("photo");
    else if (u === "O") openView("overlay");
    else if (!tagKey(u)) return;
  } else {
    if (k === "Escape") closeView();
    else if (k === "ArrowRight") move(1);
    else if (k === "ArrowLeft") move(-1);
    else if (u === "O") { mode = mode === "overlay" ? "photo" : "overlay"; show(); }
    else if (!tagKey(u)) return;
  }
  e.preventDefault();
});
document.querySelectorAll(".filters button").forEach(b => b.onclick = () => {
  filter = b.dataset.f;
  cur = 0;
  document.querySelectorAll(".filters button").forEach(x => x.classList.toggle("on", x === b));
  b.blur();
  render();
  scrollTo(0, 0);
});
addEventListener("resize", () => { if (mode !== "grid") fit(); });
fetch("/api/state").then(r => r.json()).then(s => { items = s.items; tags = s.tags; render(); });
</script></body></html>
"""


def main() -> None:
    ap = argparse.ArgumentParser(description="Pick photos for the video from split_pages.py's crops.")
    ap.add_argument("crops", type=Path, help="the folder split_pages.py wrote (with manifest.csv)")
    ap.add_argument("--export", action="store_true", help="copy the chosen photos to CROPS/../selected")
    args = ap.parse_args()
    crops = args.crops.expanduser().resolve()
    if not (crops / "manifest.csv").is_file():
        sys.exit(f"No manifest.csv in {crops}")
    if args.export:
        export(crops)
    else:
        serve(crops)


if __name__ == "__main__":
    main()
