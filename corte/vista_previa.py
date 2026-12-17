"""720p review copy of the cut (hard cuts), built from _timeline.json so it lands exactly where the FCPXML does.
- picture: every main-line item is rendered to exactly its frame count, with the titles that fall inside it composited
  in the same pass (one long overlay chain over the whole video drops titles in ffmpeg), then joined;
- sound: one track built in memory, every message and every music clip added at its exact sample position
  (no per-piece audio, which is what shifted the music and the voices in the first version of this script);
- colour: every source turned into BT.709 limited range, as render_final.py does: the sources come in three encodings, and
  a phone or a TV reads the whole file with the one declared at its start (until 17 dic the photos were shown that way).
Usage: uv run --offline --with numpy python -I vista_previa.py <corte dir> <out.mp4> [<celular.mp4>]
Then check the result with verificar_corte.py."""
import sys, json, subprocess, os, tempfile, shutil
from concurrent.futures import ThreadPoolExecutor
import numpy as np

C, out = sys.argv[1], sys.argv[2]; phone = sys.argv[3] if len(sys.argv) > 3 else None
FPS, SR = 30, 48000; SPF = SR // FPS          # audio samples per video frame
tl = json.load(open(f"{C}/scripts/_timeline.json"))
tmp = tempfile.mkdtemp(dir=os.path.dirname(os.path.abspath(out)))
def run(*a): return subprocess.run(list(a), check=True, capture_output=True)
def has_audio(p):
    return bool(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", p],
                               capture_output=True, text=True).stdout.strip())
def nb_frames(p):
    return int(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets",
                               "-of", "csv=p=0", p], capture_output=True, text=True).stdout.strip())

# absolute position (frames) of every item
pos = []; t = 0
for it in tl: pos.append(t); t += it["dur"]
total = t

# ---------- picture ----------
TAGS = "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709"
COLOR = ["-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
VF = ("format=gbrp16le,scale=1280:720:force_original_aspect_ratio=decrease:out_color_matrix=bt709:out_range=tv,"
      f"pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,format=yuv420p,{TAGS}")
OVF = f"scale=1280:720:in_color_matrix=bt601:in_range=tv,format=gbrap16le,scale=out_color_matrix=bt709:out_range=tv,format=yuva444p,{TAGS}"
titles = []   # (absolute start frame, end frame, path)
for i, it in enumerate(tl):
    for c in it["conn"]:
        if c.get("lane") == -1: continue
        a = pos[i] + c["at"]; titles.append((a, a + (c["dur"] or nb_frames(c["path"])), c["path"]))
def render(i):
    it = tl[i]; seg = f"{tmp}/{i:03d}.mp4"; N = it["dur"]; S, E = pos[i], pos[i] + N
    inp = ["-ss", f"{it['start'] / FPS:.4f}", "-i", it["path"]] if it["path"] else ["-f", "lavfi", "-i", "color=black:s=1280x720:r=30"]
    fc = f"[0:v]{VF}[m0]"; j = 0
    for a, b, path in titles:
        if a >= E or b <= S: continue
        L = (a - S) / FPS
        inp += (["-itsoffset", f"{L:.4f}", "-i", path] if L >= 0 else ["-ss", f"{-L:.4f}", "-i", path])
        fc += f";[{j + 1}:v]{OVF}[o{j}];[m{j}][o{j}]overlay=format=yuv444:eof_action=pass[m{j + 1}]"; j += 1
    fc += f";[m{j}]format=yuv420p,{TAGS}[out]"
    run("ffmpeg", "-y", "-v", "error", *inp, "-filter_complex", fc, "-map", "[out]", "-frames:v", str(N), "-an", "-c:v", "libx264",
        "-preset", "veryfast", "-crf", "20", "-bf", "0", "-g", "30", *COLOR, "-video_track_timescale", "30000", seg)
    got = nb_frames(seg)
    if got != N: raise SystemExit(f"segmento {i} ({it['path']}): {got} cuadros en vez de {N}")
    return seg
with ThreadPoolExecutor(6) as ex: parts = list(ex.map(render, range(len(tl))))
open(f"{tmp}/list.txt", "w").write("".join(f"file '{p}'\n" for p in parts))
pic = f"{tmp}/imagen.mp4"
run("ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", f"{tmp}/list.txt", "-c", "copy", pic)
got = nb_frames(pic)
if got != total: raise SystemExit(f"la imagen unida tiene {got} cuadros en vez de {total}")

# ---------- sound ----------
mix = np.zeros((total * SPF, 2), dtype=np.float32)
def decode(path, ss=0.0, n=None):
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{ss:.4f}", "-i", path, "-vn", "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"]
    a = np.frombuffer(subprocess.run(cmd, capture_output=True, check=True).stdout, dtype=np.float32).reshape(-1, 2)
    if n is not None: a = np.pad(a[:n], ((0, max(0, n - len(a))), (0, 0)))
    return a
def place(a, at, edge=0.015):
    a = a.copy(); k = min(int(edge * SR), len(a) // 2)
    if k: ramp = np.linspace(0, 1, k, dtype=np.float32)[:, None]; a[:k] *= ramp; a[-k:] *= ramp[::-1]
    end = min(at + len(a), len(mix)); mix[at:end] += a[: end - at]
placed = []
for i, it in enumerate(tl):
    if it["path"] and has_audio(it["path"]):
        place(decode(it["path"], it["start"] / FPS, it["dur"] * SPF), pos[i] * SPF)
        placed.append((os.path.basename(it["path"]), pos[i] / FPS))
    for c in it["conn"]:
        if c.get("lane") == -1:
            at = (pos[i] + c["at"]) * SPF
            a = decode(c["path"]) if c["dur"] is None else decode(c["path"], 0, c["dur"] * SPF)
            place(a, at, edge=0.0)
            placed.append((os.path.basename(c["path"]), at / SR))
peak = float(np.abs(mix).max())
if peak > 0.99: mix *= 0.99 / peak
wav = f"{tmp}/sonido.wav"
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-", "-c:a", "pcm_s16le", wav],
               input=mix.tobytes(), check=True)

# ---------- picture + sound ----------
subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", pic, "-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k", *COLOR, "-movflags", "+faststart", out], check=True)
if phone:   # two passes so the size stays under the 30 MiB the phone delivery allows: the video gets what is left of ~27.5 MiB
    kbps = min(250, int(27.5 * 1024 * 1024 * 8 / (total / FPS) / 1000) - 80 - 6)   # 80k sound, ~6k for the container
    common = ["-vf", f"scale=640:360,{TAGS}", *COLOR, "-c:v", "libx264", "-b:v", f"{kbps}k", "-preset", "slow", "-passlogfile", f"{tmp}/x264"]
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", out, *common, "-pass", "1", "-an", "-f", "mp4", os.devnull], check=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", out, *common, "-pass", "2", "-c:a", "aac", "-b:a", "80k",
                    "-movflags", "+faststart", phone], check=True)
shutil.rmtree(tmp)
print(f"listo {out} ({total / FPS / 60:.2f} min, {len(placed)} sonidos colocados, pico {peak:.2f})")
