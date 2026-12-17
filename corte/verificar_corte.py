"""Checks a rendered video against the FCPXML it should match, so what gets reported is what is really in the file.
- duration;
- picture: for every clip of the main line, the frame at its midpoint must be that clip's frame;
- titles: every connected title must be visible at its time;
- sound: where every message and every music clip really sounds (waveform cross-correlation) vs where the FCPXML puts it;
- nothing extra: one sound alone where the FCPXML has one sound, silence where it has none;
- every voice complete: nobody speaking at a message's cuts or inside the dissolves around them (voice detector, voz.py);
- no holes in the audio, and loudness of the music next to the voices.
- colour: the file declares one colour encoding for all of it, and read the way a TV reads it (with that encoding, not
  the one each piece may carry inside) every clip has the colours of its source;
- with --final (the copy for the TV and WhatsApp): a cross dissolve at every transition of the FCPXML.
Pictures are compared as RGB, each source read with the encoding it declares, as Final Cut reads it.
Usage: uv run --offline --with numpy python -I verificar_corte.py <video.mp4> <corte.fcpxml> [--final]"""
import sys, os, json, subprocess, re, urllib.parse
import xml.etree.ElementTree as ET
import numpy as np

SR = 4800   # 160 samples per video frame, so every frame time is a whole sample
video, fcpxml = sys.argv[1], sys.argv[2]
mm = lambda s: f"{int(s // 60)}:{s % 60:04.1f}"

def sec(v):
    if not v or v == "0s": return 0.0
    m = re.fullmatch(r"(\d+)/(\d+)s", v)
    return int(m.group(1)) / int(m.group(2)) if m else float(v[:-1])

def audio(path, ss=None, t=None, sr=SR):
    cmd = ["ffmpeg", "-v", "error"] + (["-ss", f"{ss:.6f}"] if ss is not None else []) + (["-t", f"{t:.6f}"] if t is not None else [])
    cmd += ["-i", path, "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
    return np.frombuffer(subprocess.run(cmd, capture_output=True, check=True).stdout, dtype=np.float32).astype(np.float64)

_info = {}
def info(path):   # size, pixel format and the colour encoding the file declares for its video stream
    if path not in _info:
        _info[path] = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                                 "stream=width,height,pix_fmt,color_range,color_space,color_primaries,color_transfer",
                                                 "-of", "json", path], capture_output=True, text=True).stdout)["streams"][0]
    return _info[path]
KR_KB = {"bt709": (0.2126, 0.0722), "bt601": (0.299, 0.114), "bt470bg": (0.299, 0.114), "smpte170m": (0.299, 0.114)}
def encoding(path):   # (range, matrix) the stream declares; unstated: limited range, and BT.709 for HD, as a TV assumes
    s = info(path)
    r = "pc" if s.get("color_range") == "pc" or s["pix_fmt"].startswith("yuvj") else "tv"
    m = s.get("color_space"); m = m if m in KR_KB else ("bt709" if s["width"] >= 1280 else "bt601")
    return r, m
def read(path, t, matrix=None):
    """The picture at time t, full size, as planes R, G, B (and A for a title) in 0..255. The frame's own values are turned
    into RGB here with the encoding the file declares for its whole stream: a source declares the one it is in, as Final
    Cut reads it, and for the video under test that is what a TV goes by (it does not follow a piece that carries another
    inside; ffmpeg would, so it is not left to ffmpeg, which also ignores a forced range on a full-range frame).
    Times for an exact frame: a quarter frame early."""
    s = info(path); H, W, pf = s["height"], s["width"], s["pix_fmt"]
    out = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(t, 0):.5f}", "-i", path, "-frames:v", "1", "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    if pf in ("yuv420p", "yuvj420p"):
        if len(out) != H * W * 3 // 2: return None
        q = H * W // 4; f = lambda o, n: np.frombuffer(out, np.uint8, n, o).astype(np.float64)
        y = f(0, H * W).reshape(H, W); u, v = (f(H * W + i * q, q).reshape(H // 2, W // 2).repeat(2, 0).repeat(2, 1) for i in (0, 1)); a = None
    elif pf == "yuva444p12le":
        if len(out) != H * W * 8: return None
        x = np.frombuffer(out, "<u2").reshape(4, H, W).astype(np.float64); y, u, v, a = x[0] / 16, x[1] / 16, x[2] / 16, x[3] * 255 / 4095
    else: raise SystemExit(f"{path}: formato de imagen {pf} no previsto")
    rng, m = encoding(path); kr, kb = KR_KB[matrix or m]
    yn, cb, cr = ((y - 16) / 219, (u - 128) / 224, (v - 128) / 224) if rng == "tv" else (y / 255, (u - 128) / 255, (v - 128) / 255)
    R = yn + 2 * (1 - kr) * cr; B = yn + 2 * (1 - kb) * cb; G = (yn - kr * R - kb * B) / (1 - kr - kb)
    rgb = np.clip(np.stack([R, G, B]), 0, 1) * 255
    return rgb if a is None else np.concatenate([rgb, a[None]])
def small(x):   # block means down to 160x90: every pixel counts the same
    C, H, W = x.shape
    return x.reshape(C, 90, H // 90, 160, W // 160).mean(axis=(2, 4)).ravel()
def frame(path, t):
    x = read(path, t); return None if x is None else small(x)
def composite(host, ht, o_path, ot):   # a title (ProRes from rotulos.py: no matrix, made with ffmpeg's BT.601) over its picture
    base = read(host, ht) if host else np.zeros((3, 1080, 1920))
    o = read(o_path, ot, matrix="bt601")
    if base is None or o is None or o.shape[1:] != base.shape[1:]: return None
    a = o[3:] / 255
    return small(a * o[:3] + (1 - a) * base)
NPX = 160 * 90 * 3

def ncc(a, b):
    a = a - a.mean(); b = b - b.mean(); d = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / d) if d > 1e-9 else (1.0 if np.abs(a - b).max() < 1 else 0.0)

def spec(x, n=256, h=128):          # short-time magnitude spectrum: what the sound contains, not the phase of its wave
    k = (len(x) - n) // h + 1; idx = np.arange(n)[None, :] + h * np.arange(k)[:, None]
    return np.abs(np.fft.rfft(x[idx] * np.hanning(n), axis=1))
def spec_sim(x, y):
    m = min(len(x), len(y)); X, Y = spec(x[:m]), spec(y[:m]); d = np.sqrt((X * X).sum() * (Y * Y).sum())
    return float((X * Y).sum() / d) if d > 1e-12 else 0.0

# ---------- what the FCPXML says (its own parser, independent of the builder) ----------
root = ET.parse(fcpxml).getroot()
src = {a.get("id"): urllib.parse.unquote(a.find("media-rep").get("src")[7:]) for a in root.iter("asset")}
items, overlays, sounds = [], [], []
for el in root.find(".//spine"):
    if el.tag not in ("asset-clip", "gap"): continue
    off, start, dur = sec(el.get("offset")), sec(el.get("start")), sec(el.get("duration"))
    path = src[el.get("ref")] if el.tag == "asset-clip" else None
    items.append(dict(name=el.get("name"), path=path, off=off, start=start, dur=dur))
    if path and "/mensajes/" in path:
        sounds.append(dict(kind="mensaje", name=el.get("name"), path=path, t=off, ins=start, dur=dur))
    for c in el.findall("asset-clip"):
        t = off + sec(c.get("offset")) - start
        if c.get("lane") == "-1":
            sounds.append(dict(kind="música", name=c.get("name"), path=src[c.get("ref")], t=t, ins=sec(c.get("start")), dur=sec(c.get("duration"))))
        else:
            overlays.append(dict(name=c.get("name"), t=t, dur=sec(c.get("duration"))))
total = sum(i["dur"] for i in items)
fades = []   # cross dissolves as (start, end) on the timeline: the sound of both sides fades there too
for el in root.find(".//spine"):
    if el.tag == "transition": fades.append((sec(el.get("offset")), sec(el.get("offset")) + sec(el.get("duration"))))
def zone(c):  # where a voice must not be around the cut at time c: inside its dissolve, or right at a hard cut
    z = next(((a, b) for a, b in fades if a - 0.01 <= c <= b + 0.01), None)
    return (z[0] + TOL, z[1] - TOL, z[0]) if z else (c - 0.05, c + 0.05, None)
problems = []

dur_v = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", video],
                             capture_output=True, text=True).stdout)
print(f"VIDEO {video}\n  duración {mm(dur_v)} ({dur_v:.2f} s) · FCPXML {mm(total)} ({total:.2f} s)")
if abs(dur_v - total) > 0.15: problems.append(f"duración distinta ({dur_v - total:+.2f} s)")

# ---------- colour encoding ----------
def tags(path):
    return json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                      "stream=color_range,color_space,color_primaries,color_transfer", "-of", "json", path],
                                     capture_output=True, text=True).stdout)["streams"][0]
dec = tags(video)
kf = subprocess.run(["ffprobe", "-v", "error", "-skip_frame", "nokey", "-select_streams", "v:0", "-show_entries",
                     "frame=color_range,color_space", "-of", "csv=p=0", video], capture_output=True, text=True).stdout.split()
kinds = {}
for k in kf: kinds[k] = kinds.get(k, 0) + 1
want = f"{dec.get('color_range')},{dec.get('color_space')}"
col_line = (f"  COLOR: el archivo declara {dec.get('color_space', '?')}, rango {dec.get('color_range', '?')} (primarios {dec.get('color_primaries', '?')}, "
            f"transferencia {dec.get('color_transfer', '?')}); cuadros clave: " + ", ".join(f"{k} ×{v}" for k, v in kinds.items()))
if set(kinds) != {want}:
    problems.append(f"color: hay tramos con otra codificación por dentro ({', '.join(f'{k} ×{v}' for k, v in kinds.items() if k != want)}); "
                    f"un TV los muestra con la del archivo ({want})")
if "--final" in sys.argv[3:] and (dec.get("color_range"), dec.get("color_space"), dec.get("color_primaries"), dec.get("color_transfer")) != ("tv", "bt709", "bt709", "bt709"):
    problems.append(f"color: la copia final debe declarar BT.709 con rango limitado (declara {want}, {dec.get('color_primaries')}, {dec.get('color_transfer')})")

# ---------- picture ----------
COL_MAX = 4.0   # mean difference from the source, of 255, read as a TV reads the file
def under_overlay(t): return any(o["t"] - 0.2 <= t <= o["t"] + o["dur"] + 0.2 for o in overlays)
bad_pic, bad_col, col = [], [], []
for it in items:
    if not it["path"]: continue
    nf = round(it["dur"] * 30)
    for k2 in (0.5, 0.85, 0.15):          # prefer a moment with no title on top
        fi = int(nf * k2); t_mid = it["off"] + (fi - 0.25) / 30
        if not under_overlay(t_mid): break
    a, b = frame(video, t_mid), frame(it["path"], it["start"] + (fi - 0.25) / 30)
    score = ncc(a, b) if a is not None and b is not None else 0.0
    need = 0.5 if under_overlay(t_mid) else 0.9
    if score < need: bad_pic.append(f"{it['name']} en {mm(t_mid)} (parecido {score:.2f})")
    elif not under_overlay(t_mid):
        e = float(np.abs(a - b).mean()); col.append((e, it["name"]))
        if e > COL_MAX: bad_col.append(f"{it['name']} en {mm(t_mid)} ({e:.1f})")
print(f"  IMAGEN: {sum(1 for i in items if i['path']) - len(bad_pic)}/{sum(1 for i in items if i['path'])} clips en su lugar"
      + ("" if not bad_pic else "  · MAL: " + "; ".join(bad_pic[:6])))
problems += [f"imagen: {b}" for b in bad_pic]
print(col_line)
if col:
    es = sorted(e for e, _ in col); worst = max(col)
    print(f"    {len(col) - len(bad_col)}/{len(col)} clips con los colores de su original, leídos como los lee un TV "
          f"(diferencia media {es[len(es) // 2]:.1f}, la mayor {worst[0]:.1f} en {worst[1]}, de 255; máximo {COL_MAX:.0f})"
          + ("" if not bad_col else "  · MAL: " + "; ".join(bad_col[:8]) + (f" y {len(bad_col) - 8} más" if len(bad_col) > 8 else "")))
problems += [f"color: {b}" for b in bad_col]

# ---------- titles ----------
# the title over the clip underneath, composited at full size: that is what the frame must look like.
# The test looks only where the title changes the picture, and the frame must be much closer to "with title" than to "without".
def ov_path(o): return next(v for v in src.values() if v.endswith("/" + o["name"] + ".mov"))
bad_ov = []; ov_notes = []
for o in overlays:
    t = round((o["t"] + min(1.5, o["dur"] / 2)) * 30) / 30 - 0.25 / 30
    host = next(i for i in items if i["off"] <= t < i["off"] + i["dur"])
    ht = host["start"] + t - host["off"]
    p_ = frame(video, t)
    s_ = frame(host["path"], ht) if host["path"] else np.zeros(NPX)
    exp = composite(host["path"], ht, ov_path(o), t - o["t"])
    mask = None if exp is None or s_ is None else np.abs(exp - s_) > 12
    if p_ is None or mask is None or mask.sum() < 20:
        bad_ov.append(f"{o['name']} en {mm(t)} (no se pudo revisar)"); continue
    e_with, e_without = float(np.abs(p_ - exp)[mask].mean()), float(np.abs(p_ - s_)[mask].mean())
    ov_notes.append(f"{o['name']} {e_with:.0f}/{e_without:.0f}")
    if not (e_with < 0.4 * e_without and e_with < 15): bad_ov.append(f"{o['name']} en {mm(t)} (con rótulo {e_with:.0f}, sin rótulo {e_without:.0f})")
print(f"  RÓTULOS: {len(overlays) - len(bad_ov)}/{len(overlays)} visibles a su tiempo" + ("" if not bad_ov else "  · MAL: " + "; ".join(bad_ov)))
print("    (diferencia del cuadro con lo esperado con rótulo / sin rótulo: " + ", ".join(ov_notes) + ")")
problems += [f"rótulo: {b}" for b in bad_ov]

# ---------- dissolves (final copy only: the review copies have hard cuts) ----------
# with --final, every transition of the FCPXML must be a cross dissolve in the video: at its middle frame the picture must be
# the mix of the outgoing picture (running on into its handle) and the incoming one (from its handle), not either one alone;
# a title on screen there goes over both, as in Final Cut
if "--final" in sys.argv[3:]:
    def pic_at(it, tf):   # the picture item `it` shows at the frame of timeline time tf (also outside its own span, from its handles)
        q = 0.25 / 30; ht = it["start"] + tf - it["off"] - q          # read a quarter frame early; choose the title by the frame's own time
        o = next((o for o in overlays if o["t"] - 1e-6 <= tf < o["t"] + o["dur"] - 1e-6), None)
        if o: return composite(it["path"], ht, ov_path(o), tf - o["t"] - q)
        return frame(it["path"], ht) if it["path"] else np.zeros(NPX)
    bad_tr, tr_notes, n_tr, unclear = [], [], 0, 0
    for el in root.find(".//spine"):
        if el.tag != "transition": continue
        n_tr += 1; t0, d = sec(el.get("offset")), sec(el.get("duration")); nd = round(d * 30)
        cut = min((i["off"] for i in items[1:]), key=lambda c: abs(c - (t0 + d / 2)))
        A = next(i for i in items if abs(i["off"] + i["dur"] - cut) < 1e-6); B = next(i for i in items if abs(i["off"] - cut) < 1e-6)
        # middle frame j of the dissolve and what the incoming picture weighs there (frame j of n: (j + 0.5) / n)
        j = nd // 2; tf = t0 + j / 30; w = (j + 0.5) / nd
        got, pa, pb = frame(video, tf - 0.25 / 30), pic_at(A, tf), pic_at(B, tf)
        if got is None or pa is None or pb is None: bad_tr.append(f"{mm(cut)} (no se pudo revisar)"); continue
        e_mix = float(np.abs(got - ((1 - w) * pa + w * pb)).mean()); e_a, e_b = float(np.abs(got - pa).mean()), float(np.abs(got - pb).mean())
        tr_notes.append(f"{mm(cut)} {e_mix:.1f}/{min(e_a, e_b):.0f}")
        if float(np.abs(pa - pb).mean()) < 6: unclear += 1; continue   # both sides look alike there: a mix and a cut cannot be told apart
        if not (e_mix < 0.5 * min(e_a, e_b) and e_mix < 10):
            bad_tr.append(f"{A['name'] or 'negro'} → {B['name'] or 'negro'} en {mm(cut)} (con mezcla {e_mix:.0f}, sin mezcla {min(e_a, e_b):.0f})")
    print(f"  DISOLVENCIAS: {n_tr - len(bad_tr)}/{n_tr} en su lugar" + (f" ({unclear} donde las dos imágenes se parecen demasiado para distinguirlo)" if unclear else "")
          + ("" if not bad_tr else "  · MAL: " + "; ".join(bad_tr[:8]) + (f" y {len(bad_tr) - 8} más" if len(bad_tr) > 8 else "")))
    print("    (diferencia del cuadro del medio con la mezcla esperada / con una sola imagen: " + ", ".join(tr_notes) + ")")
    problems += [f"disolvencia: {b}" for b in bad_tr]

# ---------- sound ----------
pv = audio(video); n = len(pv)
nfft = 1 << int(np.ceil(np.log2(n + SR * 4))); PV = np.fft.rfft(pv, nfft)
cs = np.concatenate([[0], np.cumsum(pv ** 2)])
def locate(chunk):
    m = len(chunk); c = chunk - chunk.mean(); nc = np.sqrt((c ** 2).sum())
    corr = np.fft.irfft(PV * np.conj(np.fft.rfft(c, nfft)), nfft)[: n - m + 1]
    e = np.sqrt(np.maximum(cs[m:] - cs[:-m], 1e-12))[: n - m + 1]
    v = corr / (e * nc); i = int(np.argmax(v)); return i / SR, float(v[i])
CH = 3.0
print("  SONIDO (dónde suena de verdad):")
for s in sounds:
    a = s["a"] = audio(s["path"], s["ins"], s["dur"])   # read straight through from the in-point, as an editor plays it
    devs, elsewhere, checked = [], [], 0
    for k in np.arange(0.0, max(s["dur"] - CH, 0.01), CH if s["kind"] == "música" else 6.0):
        chunk = a[int(k * SR): int((k + CH) * SR)]
        if len(chunk) < SR or np.sqrt((chunk ** 2).mean()) < 0.003: continue
        a0, a1 = s["t"] + k, s["t"] + k + CH
        if any(o is not s and o["t"] < a1 - 0.05 and o["t"] + o["dur"] > a0 + 0.05 for o in sounds): continue   # mixed with another sound on purpose
        checked += 1; pos, score = locate(chunk)
        if score > 0.8: (devs if abs(pos - (s["t"] + k)) < 0.25 else elsewhere).append(pos - (s["t"] + k))
    ok = checked > 0 and len(devs) / checked >= 0.85 and (max(map(abs, devs)) if devs else 9) <= 0.1
    note = f"{len(devs)}/{checked} trozos en su lugar, desfase {np.median(devs) * 1000:+.0f} ms" if devs else f"0/{checked} trozos en su lugar"
    if elsewhere: note += f"  (corrido {np.median(elsewhere):+.1f} s en {len(elsewhere)} trozos)"
    print(f"    {'OK ' if ok else 'MAL'} {s['kind']:8s} {s['name']:20s} {mm(s['t'])}–{mm(s['t'] + s['dur'])}  {note}")
    if not ok: problems.append(f"sonido: {s['name']} ({note})")

# ---------- nothing that should not be there ----------
# where the FCPXML has one sound alone, the video must sound like that sound alone (no music under a voice, no music cut out);
# where it has no sound at all, the video must be silent. 1 s is left out next to every other sound (transitions, fades).
extra, alone, ALONE = [], [], 0.99
for s in sounds:
    pieces = [(s["t"] + 1.0, s["t"] + s["dur"] - 1.0)]
    for o in sounds:
        if o is s: continue
        b0, b1 = o["t"] - 1.0, o["t"] + o["dur"] + 1.0
        pieces = [q for x0, x1 in pieces for q in ([(x0, x1)] if b1 <= x0 or b0 >= x1 else [(x0, min(x1, b0)), (max(x0, b1), x1)]) if q[1] - q[0] > 0]
    for x0, x1 in pieces:
        if x1 - x0 < 2: continue
        # compared as short-time spectra: a fraction of a millisecond off does not matter, a song under a voice or a song that stops does
        i0, j0, m = round(x0 * SR), round((x0 - s["t"]) * SR), round((x1 - x0) * SR)
        r = spec_sim(pv[i0: i0 + m], s["a"][j0: j0 + m])
        alone.append(f"{s['name']} {r:.3f}")
        if r < ALONE: extra.append(f"{mm(x0)}–{mm(x1)} debería oírse solo {s['name']} y se oye otra cosa (parecido {r:.3f})")
busy = sorted((s["t"], s["t"] + s["dur"]) for s in sounds); quiet, cur = [], 0.0
for a, b in busy:
    if a > cur + 0.05: quiet.append((cur, a))
    cur = max(cur, b)
if total > cur + 0.05: quiet.append((cur, total))
for a, b in quiet:
    a, b = a + 0.3, b - 0.3
    if b - a < 1: continue
    x = pv[int(a * SR): int(b * SR)]; db = 20 * np.log10(max(np.sqrt((x ** 2).mean()), 1e-9))
    if db > -50: extra.append(f"{mm(a)}–{mm(b)} debería haber silencio y suena algo ({db:.0f} dBFS)")
print(f"  NADA DE MÁS: {'bien' if not extra else 'MAL: ' + '; '.join(extra)}"
      f"  (silencio previsto: {', '.join(f'{mm(a)}–{mm(b)}' for a, b in quiet) or 'ninguno'})")
print("    (parecido de cada tramo con su sonido solo, mínimo " + str(ALONE) + ": " + ", ".join(alone) + ")")
problems += [f"sonido de más: {e}" for e in extra]

# ---------- every voice complete ----------
# measured with the voice detector (voz.py): no one may be speaking where a message starts or ends, nor inside the cross dissolve
# around that cut, because the dissolve fades the voice out (or lets a piece of the next, unused sentence in)
msg_items = [i for i in items if i["path"] and "/mensajes/" in i["path"]]
env = dict(os.environ, HF_HUB_OFFLINE="1"); TOL = 0.08
vz = json.loads(subprocess.run(["uv", "run", "--offline", "--python", "3.12", "--with", "faster-whisper", "python", "-I",
                                os.path.join(os.path.dirname(os.path.abspath(__file__)), "voz.py"), *sorted({i["path"] for i in msg_items})],
                               capture_output=True, text=True, check=True, env=env).stdout)
cut_voice, voice_notes = [], []
for it in msg_items:
    sp = [(it["off"] + a - it["start"], it["off"] + b - it["start"]) for a, b in vz[it["path"]]]   # on the timeline
    c_in, c_out = it["off"], it["off"] + it["dur"]
    inside = [(a, b) for a, b in sp if b > c_in and a < c_out]
    if inside: voice_notes.append(f"{it['name']} +{inside[0][0] - c_in:.2f}/-{c_out - inside[-1][1]:.2f}")
    for c, what in ((c_in, "empieza"), (c_out, "termina")):
        z0, z1, zs = zone(c)
        for a, b in sp:
            if a < z1 and b > z0:
                cut_voice.append(f"{it['name']}: hay voz de {mm(a)} a {mm(b)} y el mensaje {what} en {mm(c)}"
                                 + (f" (disolvencia {mm(zs)}–{mm(z1 + TOL)})" if zs is not None else " (corte seco)"))
print(f"  VOCES COMPLETAS: {len(msg_items) - len({c.split(':')[0] for c in cut_voice})}/{len(msg_items)} tramos sin voz cortada"
      + ("" if not cut_voice else "  · MAL: " + "; ".join(cut_voice)))
print("    (margen entre el corte y la voz, al empezar/al terminar, en s: " + ", ".join(voice_notes) + ")")
problems += [f"voz cortada: {c}" for c in cut_voice]

# ---------- every recording whole ----------
# where corte.json marks a message "completo" (17 dic), the main line must play its recording from the first frame to the
# last. Which part of which recording each message file holds comes from the file's sidecar (.json); then the recording's own
# sound is compared, 2 s at a time, with what the video plays there (outside the dissolves and away from any other sound)
cj = os.path.join(os.path.dirname(os.path.abspath(fcpxml)), "corte.json")
want = {m["id"]: m for m in json.load(open(cj))["mensajes"] if "id" in m} if os.path.exists(cj) else {}
cover = {}
for it in msg_items:
    if not os.path.exists(it["path"] + ".json"): continue
    mk = json.load(open(it["path"] + ".json")); r_in = mk["a0"] + it["start"] - max(mk["pre"], 0)
    cover.setdefault(mk["src"], []).append((r_in, r_in + it["dur"], it))
whole_bad, whole_notes = [], []
for srcf, cv in cover.items():
    mid = os.path.basename(cv[0][2]["path"]).rsplit("_", 1)[0]
    sd = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", srcf],
                              capture_output=True, text=True).stdout)
    cv.sort(key=lambda x: x[0]); gaps, cur = [], 0.0
    for r0, r1, _ in cv:
        if r0 > cur + 0.01: gaps.append((cur, r0))
        cur = max(cur, r1)
    if cur < sd - 0.01: gaps.append((cur, sd))
    sa = audio(srcf); sims, lo_m, hi_m = [], None, None
    for r0, r1, it in cv:
        c_in, c_out = it["off"], it["off"] + it["dur"]
        zi, zo = zone(c_in), zone(c_out)
        lo, hi = max(0.0, r0 + zi[1] + TOL - c_in), min(len(sa) / SR, r0 + (zo[2] if zo[2] is not None else zo[0]) - c_in)
        for o in sounds:   # away from any other sound (the music that fades out as the first message starts)
            if o["path"] == it["path"]: continue
            o0, o1 = o["t"] - 0.05 - c_in + r0, o["t"] + o["dur"] + 0.05 - c_in + r0
            if o0 <= lo < o1: lo = o1
            if o0 < hi <= o1: hi = o0
        if hi - lo < 2: continue
        lo_m, hi_m = lo if lo_m is None else min(lo_m, lo), hi if hi_m is None else max(hi_m, hi)
        for w in sorted(set(list(np.arange(lo, hi - 2.0, 2.0)) + [hi - 2.0])):
            x = sa[int(w * SR): int((w + 2) * SR)]
            if np.sqrt((x ** 2).mean()) < 0.01: continue   # near silence: nothing to compare
            p0 = int(round((c_in + w - r0) * SR)); sims.append(spec_sim(x, pv[p0: p0 + len(x)]))
    smin = min(sims) if sims else None
    whole_notes.append(f"{mid} {cv[0][0]:+.2f}…{cv[-1][1]:.2f} de {sd:.2f} s"
                       + (f", medido {lo_m:.1f}–{hi_m:.1f} s: parecido mín {smin:.3f}" if smin is not None else ""))
    if gaps and want.get(mid, {}).get("completo"):
        whole_bad.append(f"{mid}: falta " + ", ".join(f"{a:.2f}–{b:.2f} s" for a, b in gaps) + f" de la grabación ({sd:.2f} s)")
    if smin is None or smin < 0.9:
        whole_bad.append(f"{mid}: lo que suena no es su grabación" + (f" (parecido {smin:.3f})" if smin is not None else " (no se pudo medir)"))
n_want = sum(1 for m in want.values() if m.get("completo"))
print(f"  GRABACIONES COMPLETAS: {len(cover) - len({b.split(':')[0] for b in whole_bad})}/{len(cover)} grabaciones bien"
      + (f" ({n_want} marcadas completas en corte.json)" if n_want else "") + ("" if not whole_bad else "  · MAL: " + "; ".join(whole_bad)))
print("    (parte de cada grabación que va en la línea, y su sonido frente al del video: " + "; ".join(whole_notes) + ")")
problems += [f"grabación: {b}" for b in whole_bad]

# ---------- continuity and loudness ----------
pk = [tuple(map(float, l.split(",")[:2])) for l in subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
      "packet=pts_time,duration_time", "-of", "csv=p=0", video], capture_output=True, text=True).stdout.split()]
holes = [(p[0] + p[1], q[0] - p[0] - p[1]) for p, q in zip(pk, pk[1:]) if q[0] - (p[0] + p[1]) > 0.03]
print(f"  HUECOS EN EL AUDIO: {len(holes)}")
if holes: problems.append(f"{len(holes)} huecos en el audio (primero en {mm(holes[0][0])})")
def lufs(a, b):
    err = subprocess.run(["ffmpeg", "-nostats", "-ss", f"{a:.2f}", "-t", f"{b - a:.2f}", "-i", video, "-vn", "-af", "ebur128", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", err)[-1])
mus = [s for s in sounds if s["kind"] == "música"]; msg = [s for s in sounds if s["kind"] == "mensaje"]
lm = [(s["name"], lufs(s["t"] + 2, s["t"] + s["dur"] - 2)) for s in mus if s["dur"] > 6]
lv = lufs(msg[0]["t"], msg[-1]["t"] + msg[-1]["dur"]) if msg else None
print("  VOLUMEN: " + ", ".join(f"{n} {v:.1f}" for n, v in lm) + (f" · mensajes {lv:.1f} LUFS" if lv else ""))
for nme, v in lm:
    if lv and not (lv - 6 <= v <= lv + 2): problems.append(f"volumen de {nme} ({v:.1f} LUFS frente a voces {lv:.1f})")
print("RESULTADO:", "TODO BIEN" if not problems else "HAY PROBLEMAS:\n  - " + "\n  - ".join(problems))
sys.exit(0 if not problems else 1)
