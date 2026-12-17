"""Final video of the cut, 1080p30, WITH the cross dissolves of the FCPXML (the review copies of vista_previa.py have hard cuts).
Built from _timeline.json like vista_previa.py, so everything lands where the FCPXML puts it. Made because the export cannot
come out of Final Cut here: its Share menu is blocked for Claude (17 dic).
- picture: the timeline is cut at every item edge and every dissolve edge, and each piece is rendered to exactly its frame
  count: one item alone, or the dissolve between two items, where, as in Final Cut, the outgoing item runs on into its handle
  after its out point and the incoming one starts in its handle before its in point (a gap is black: fade to or from black);
  the titles that fall in a piece go on top of it. Every source is read from an exact frame (seek a quarter frame early:
  seeking to the frame's own time, rounded, can drop that frame);
- colour: every source is turned into one encoding, BT.709 limited range, and the file says so. The sources come in three
  (photos: full range, BT.601; intro and Flow clips: limited, BT.601; messages: limited, BT.709). Left as they came, each
  piece keeps its own: ffmpeg reads every piece right, but a TV takes the encoding declared at the start for the whole
  file, and would show the photos with the wrong contrast (17 dic). The conversion goes through 16-bit RGB: measured
  against the source, the difference is 0.1-0.2 of 255, against 0.7 converting YUV to YUV directly;
- sound: one track in memory; a message's sound also runs into the dissolves on both sides, with equal-power (+3 dB) fades
  over them, like Final Cut's audio crossfade; the music as in the review copy;
- out: a near-lossless master (H.264 CRF 10, PCM 24-bit .mov) to make the TV and WhatsApp copies from (exportar_final.py).
Usage: uv run --offline --with numpy python -I render_final.py <corte dir> <master.mov>"""
import sys, json, subprocess, os, tempfile, shutil
from concurrent.futures import ThreadPoolExecutor
import numpy as np

C, out = sys.argv[1], sys.argv[2]
FPS, SR = 30, 48000; SPF = SR // FPS          # audio samples per video frame
tl = json.load(open(f"{C}/scripts/_timeline.json"))
tmp = tempfile.mkdtemp(dir=os.path.dirname(os.path.abspath(out)))
def run(*a): return subprocess.run(list(a), check=True, capture_output=True)
def probe_frames(p):
    return int(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets",
                               "-of", "csv=p=0", p], capture_output=True, text=True).stdout.strip())
def has_audio(p):
    return bool(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", p],
                               capture_output=True, text=True).stdout.strip())

pos = []; t = 0
for it in tl: pos.append(t); t += it["dur"]
total = t
# the dissolve before item i, [s, e) in timeline frames, where the FCPXML puts it (offset = cut - d//2, duration d)
tr = {i: (pos[i] - it["trans"] // 2, pos[i] - it["trans"] // 2 + it["trans"]) for i, it in enumerate(tl) if i and it["trans"]}
pieces = []   # (start, end, items): one item alone, or [outgoing, incoming] for a dissolve
for i, it in enumerate(tl):
    if i in tr: pieces.append((*tr[i], [i - 1, i]))
    c0 = tr[i][1] if i in tr else pos[i]
    c1 = tr[i + 1][0] if i + 1 in tr else pos[i] + it["dur"]
    if c1 > c0: pieces.append((c0, c1, [i]))
assert pieces[0][0] == 0 and pieces[-1][1] == total and all(a[1] == b[0] for a, b in zip(pieces, pieces[1:])), "los tramos no cubren la línea"
nframes = {it["path"]: probe_frames(it["path"]) for it in tl if it["path"]}
for S, E, its in pieces:   # every frame read must exist in its file (the handles)
    for i in its:
        if not tl[i]["path"]: continue
        f0, f1 = tl[i]["start"] + S - pos[i], tl[i]["start"] + E - 1 - pos[i]
        if f0 < 0 or f1 >= nframes[tl[i]["path"]]:
            raise SystemExit(f"{os.path.basename(tl[i]['path'])}: no tiene cuadros {f0}–{f1} (tiene {nframes[tl[i]['path']]})")

# ---------- picture ----------
TAGS = "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709"
COLOR = ["-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
VF = ("format=gbrp16le,scale=1920:1080:force_original_aspect_ratio=decrease:out_color_matrix=bt709:out_range=tv,"
      f"pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,format=yuv420p,{TAGS}")
# the titles (ProRes 4444 from rotulos.py) carry no matrix: ffmpeg made them from RGB with its default, BT.601
OVF = f"scale=1920:1080:in_color_matrix=bt601:in_range=tv,format=gbrap16le,scale=out_color_matrix=bt709:out_range=tv,format=yuva444p,{TAGS}"
def first_n():   # the blend filter's N on its first frame: 0 in its documentation, 1 in the ffmpeg in use here (17 dic)
    o = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=16x16:r=30:d=0.2", "-f", "lavfi", "-i",
                        "color=black:s=16x16:r=30:d=0.2", "-filter_complex", "[0:v]format=gray[a];[1:v]format=gray[b];"
                        "[a][b]blend=all_expr='N*10',format=gray", "-frames:v", "1", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    return o[0] // 10
N0 = first_n()
def seek(frame): return f"{max(frame - 0.25, 0) / FPS:.5f}"
def src(i, k):   # input that starts at the frame item i shows at timeline frame k
    it = tl[i]
    if not it["path"]: return ["-f", "lavfi", "-i", "color=black:s=1920x1080:r=30"]
    return ["-ss", seek(it["start"] + k - pos[i]), "-i", it["path"]]
titles = []   # (start frame, end frame, path) on the timeline
for i, it in enumerate(tl):
    for c in it["conn"]:
        if c.get("lane") == -1: continue
        a = pos[i] + c["at"]; titles.append((a, a + (c["dur"] or probe_frames(c["path"])), c["path"]))
def render(job):
    k, (S, E, its) = job; n = E - S; seg = f"{tmp}/{k:03d}.mp4"
    inp = []
    for i in its: inp += src(i, S)
    if len(its) == 1: fc = f"[0:v]{VF}[m0]"
    else:   # cross dissolve: frame j of n shows the incoming picture at (j + 0.5) / n; the filter truncates, so + 0.5 rounds
        w = f"(N-{N0}+0.5)/{n}"
        fc = f"[0:v]{VF}[A];[1:v]{VF}[B];[A][B]blend=all_expr='A*(1-{w})+B*{w}+0.5'[m0]"
    j = 0; n_in = len(its)
    for a, b, path in titles:
        if a >= E or b <= S: continue
        inp += (["-itsoffset", f"{(a - S) / FPS:.5f}", "-i", path] if a >= S else ["-ss", seek(S - a), "-i", path])
        fc += f";[{n_in + j}:v]{OVF}[o{j}];[m{j}][o{j}]overlay=format=yuv444:eof_action=pass[m{j + 1}]"; j += 1
    fc += f";[m{j}]format=yuv420p,{TAGS}[out]"
    run("ffmpeg", "-y", "-v", "error", *inp, "-filter_complex", fc, "-map", "[out]", "-frames:v", str(n), "-an", "-c:v", "libx264",
        "-preset", "veryfast", "-crf", "10", "-bf", "0", "-g", "30", *COLOR, "-video_track_timescale", "30000", seg)
    got = probe_frames(seg)
    if got != n: raise SystemExit(f"tramo {k} ({[os.path.basename(tl[i]['path'] or 'negro') for i in its]}): {got} cuadros en vez de {n}")
    return seg
with ThreadPoolExecutor(6) as ex: parts = list(ex.map(render, enumerate(pieces)))
open(f"{tmp}/list.txt", "w").write("".join(f"file '{p}'\n" for p in parts))
pic = f"{tmp}/imagen.mp4"
run("ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", f"{tmp}/list.txt", "-c", "copy", pic)
got = probe_frames(pic)
if got != total: raise SystemExit(f"la imagen unida tiene {got} cuadros en vez de {total}")

# ---------- sound ----------
mix = np.zeros((total * SPF, 2), dtype=np.float32)
def decode(path, ss, n=None):
    assert ss >= 0, path
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{ss:.6f}", "-i", path, "-vn", "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"]
    a = np.frombuffer(subprocess.run(cmd, capture_output=True, check=True).stdout, dtype=np.float32).reshape(-1, 2)
    return a if n is None else np.pad(a[:n], ((0, max(0, n - len(a))), (0, 0)))
placed = []
for i, it in enumerate(tl):
    if it["path"] and has_audio(it["path"]):
        a0 = tr[i][0] if i in tr else pos[i]                         # into the dissolves on both sides
        a1 = tr[i + 1][1] if i + 1 in tr else pos[i] + it["dur"]
        a = decode(it["path"], (it["start"] + a0 - pos[i]) / FPS, (a1 - a0) * SPF)
        env = np.ones(len(a), dtype=np.float32)
        if i in tr:
            n = (tr[i][1] - tr[i][0]) * SPF; env[:n] *= np.sin(np.pi / 2 * (np.arange(n) + 0.5) / n)
        if i + 1 in tr:
            n = (tr[i + 1][1] - tr[i + 1][0]) * SPF; env[-n:] *= np.cos(np.pi / 2 * (np.arange(n) + 0.5) / n)
        mix[a0 * SPF: a0 * SPF + len(a)] += a * env[:, None]
        placed.append(os.path.basename(it["path"]))
    for c in it["conn"]:
        if c.get("lane") == -1:
            at = (pos[i] + c["at"]) * SPF
            a = decode(c["path"], 0, c["dur"] * SPF if c["dur"] else None)
            end = min(at + len(a), len(mix)); mix[at:end] += a[: end - at]
            placed.append(os.path.basename(c["path"]))
peak = float(np.abs(mix).max())
if peak > 0.99: mix *= 0.99 / peak
wav = f"{tmp}/sonido.wav"
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-", "-c:a", "pcm_s24le", wav],
               input=mix.tobytes(), check=True)

# ---------- picture + sound ----------
subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", pic, "-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "copy",
                *COLOR, out], check=True)
shutil.rmtree(tmp)
print(f"listo {out}: {total} cuadros ({total / FPS / 60:.2f} min), {len(pieces)} tramos ({len(tr)} disolvencias), "
      f"{len(placed)} sonidos colocados, pico {peak:.2f}")
