"""Builds the first cut: renders message segments (1080p30, loudness-matched, vertical on blurred bg),
lower thirds, then writes an FCPXML (1.11) for Final Cut Pro.
Work files go to <root>/cut/ (media/, the FCPXML, _timeline.json for preview.py and render_final.py).
Usage: build_cut.py cut.json   (see examples/cut.example.json)"""
import sys, json, os, subprocess, re, glob, urllib.parse, math
FPS = 30
HERE = os.path.dirname(os.path.abspath(__file__))   # vad.py and titles.py live next to this script
spec = json.load(open(sys.argv[1])); ROOT = os.path.expanduser(spec["root"]); C = f"{ROOT}/cut"; M = f"{C}/media"
def run(*a, **k): return subprocess.run(list(a), check=True, capture_output=True, text=True, **k)
def probe(f):
    o = json.loads(run("ffprobe","-v","error","-show_entries","format=duration:stream=codec_type,width,height:stream_side_data=rotation",
                       "-of","json",f).stdout)
    v = next(s for s in o["streams"] if s["codec_type"]=="video")
    rot = abs(int(next((d.get("rotation",0) for d in v.get("side_data_list",[]) if "rotation" in d), 0)))
    w, h = (v["height"], v["width"]) if rot in (90,270) else (v["width"], v["height"])
    return float(o["format"]["duration"]), w, h, any(s["codec_type"]=="audio" for s in o["streams"])
def fr(sec): return round(sec*FPS)
def sound_end(f):   # where the recording's sound ends (it can be a little before or after the picture)
    o = run("ffprobe","-v","error","-select_streams","a:0","-show_entries","stream=duration","-of","csv=p=0",f).stdout.strip()
    try: return float(o)
    except ValueError: return None
def T(frames): return f"{frames*100}/3000s" if frames else "0s"

# ---------- 1. render message segments ----------
HANDLE = 0.6
MSG = f"{M}/messages/{spec['media']}" if spec.get("media") else f"{M}/messages"   # older cuts keep their own files
os.makedirs(MSG, exist_ok=True)
LIMIT = "alimiter=limit=0.89:level=disabled"   # level=disabled: otherwise alimiter raises everything until the ceiling is 0 dBFS
def gain_db(src, a, b):   # gain that brings the part that is heard (a..b) to -16 LUFS, each piece on its own
    def lufs(af):
        err = subprocess.run(["ffmpeg","-v","info","-ss",f"{a:.3f}","-to",f"{b:.3f}","-i",src,"-vn","-af",af + ",ebur128","-f","null","-"],
                             capture_output=True,text=True).stderr
        return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", err)[-1])
    g = -16.0 - lufs("aresample=48000")
    for _ in range(4):   # a loud bump or kiss counts in the first measure and then the limiter flattens it: measure after it and correct
        d = -16.0 - lufs(f"aresample=48000,volume={g:.2f}dB,{LIMIT}")
        if abs(d) < 0.2: break
        g += d
    return g
PRE, POST = 0.4, 1.0   # seconds of room before the first word and after the last one
def speech(src):
    stem = os.path.splitext(os.path.basename(src))[0]; d = f"{ROOT}/messages/transcripts/"
    f = d + stem + ".words.json"
    if os.path.exists(f): return [(w[0], w[1]) for s in json.load(open(f)) for w in s["words"]]
    return [(s["start"], s["end"]) for s in json.load(open(d + stem + ".json"))]
def breathe(a, b, sp, dur):
    prev = max([e for s, e in sp if e <= a + 0.05 and s < a - 0.05] or [-9]); nxt = min([s for s, e in sp if s >= b - 0.05 and e > b + 0.05] or [1e9])
    # the end may go past the end of the recording: the last frame is then held (with silence) so the dissolve that follows
    # starts after the last word instead of fading it out
    a2 = max(0.0, a - PRE, min(a, prev + 0.15)); b2 = min(b + POST, max(b, nxt - 0.15))
    return round(a2, 2), round(b2, 2)
def voice(src):   # where the voice detector (vad.py, Silero, local) hears someone in the recording; kept next to the transcripts
    stem = os.path.splitext(os.path.basename(src))[0]; f = f"{ROOT}/messages/transcripts/{stem}.voice.json"
    if not os.path.exists(f):
        out = run("uv","run","--offline","--python","3.12","--with","faster-whisper","python","-I",f"{HERE}/vad.py",src,
                  env=dict(os.environ, HF_HUB_OFFLINE="1")).stdout
        json.dump(json.loads(out)[src], open(f, "w"))
    return [tuple(x) for x in json.load(open(f))]
for m in spec["messages"]:
    if "slate" in m: continue
    src = os.path.expanduser(m["src"]); dur, w, h, _ = probe(src)
    sp = speech(src)
    if m.get("full"):
        # the whole recording, from its first frame to its last. Only when someone speaks too close to the first or
        # last frame for the dissolve there (0.5 s, 1 s into the closing) to miss the voice, that frame is held (with silence)
        # before or after the recording: nothing of the recording is left out
        vs = sorted(sp + voice(src)); first, last = vs[0][0], max(e for _, e in vs)
        d_in, d_out = 0.5, (1.0 if m is spec["messages"][-1] else 0.5)
        a = min(0.0, round(first - PRE, 2)) if first < d_in / 2 + 0.25 else 0.0
        b = round(max(dur, last + POST), 2) if dur - last < d_out / 2 + 0.25 else dur
        m["segs"] = [(a, b)]
    else:
        orig = m["segs"]; m["segs"] = []
        for k, (a, b) in enumerate(orig):
            a2, b2 = breathe(a, b, sp, dur)
            # the last frame is held only when the recording ends too soon after the last word for the dissolve that follows
            # (0.3 s inside a message, 0.5 s to the next one, 1 s into the closing) to start after it; otherwise it ends with the recording
            d_next = 0.3 if k < len(orig) - 1 else (1.0 if m is spec["messages"][-1] else 0.5)
            if b2 > dur and dur - b >= d_next / 2 + 0.25: b2 = round(dur, 2)
            m["segs"].append((a2, b2))
    print(m["id"], [(round(a, 2), round(b, 2)) for a, b in m["segs"]], f"(recording {dur:.2f} s)", flush=True)
    m["_segs"] = []
    for k, (a, b) in enumerate(m["segs"]):
        dst = f"{MSG}/{m['id']}_{k+1}.mp4"
        a0, b0 = max(0, a-HANDLE), min(dur, b+HANDLE)
        pre, post = round(HANDLE-(a-a0), 3), round(HANDLE-(b0-b), 3)   # missing handle at the file's edges -> freeze frame + silence
        made = dict(src=src, a0=round(a0, 3), b0=round(b0, 3), pre=pre, post=post, fades=1, limiter=2, gain="per piece, measured after the limiter")   # what the file was rendered with
        if a < -0.01: print(f"   {m['id']}_{k+1}: speech starts right at the start of the recording; first frame held {-a:.2f} s before", flush=True)
        if b > dur + 0.01: print(f"   {m['id']}_{k+1}: the recording ends too soon; last frame held {b - dur:.2f} s", flush=True)
        if not (os.path.exists(dst) and os.path.exists(dst + ".json") and json.load(open(dst + ".json")) == made):
            g = gain_db(src, max(a, 0), min(b, dur))
            if h > w:   # vertical: sharp video centered on a blurred, darkened copy
                vf = ("[0:v]split[a][b];[a]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,"
                      "gblur=sigma=40,eq=brightness=-0.18[bg];[b]scale=-2:1080[fg];[bg][fg]overlay=(W-w)/2:0,")
            else:
                vf = "[0:v]scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,"
            vf += f"fps={FPS},setsar=1,format=yuv420p"
            # resampled first so the limiter sees the final samples; level=disabled, or alimiter raises everything until the
            # ceiling sits at 0 dBFS (and AAC then overshoots it); -1 dBFS leaves room for that overshoot
            af = f"aresample=48000,volume={g:.2f}dB,{LIMIT}"
            # where the recording's sound starts or stops inside the file, 20 ms fades so the step into silence does not click
            if pre > 0: af += ",afade=t=in:d=0.02"
            if post > 0: af += f",afade=t=out:st={max((sound_end(src) or dur) - a0 - 0.02, 0):.3f}:d=0.02"
            if pre > 0 or post > 0:
                vf += f",tpad=start_duration={max(pre,0)}:start_mode=clone:stop_duration={max(post,0)}:stop_mode=clone"
                af += f",adelay={int(max(pre,0)*1000)}:all=1,apad=pad_dur={max(post,0)}"
            vf += "[v]"; L = (b0-a0) + max(pre,0) + max(post,0)
            run("ffmpeg","-y","-v","error","-ss",f"{a0:.3f}","-to",f"{b0:.3f}","-i",src,"-filter_complex",vf,"-map","[v]","-map","0:a:0",
                "-af",af,"-ac","2","-t",f"{L:.3f}",
                "-c:v","libx264","-crf","16","-preset","medium","-c:a","aac","-b:a","256k","-movflags","+faststart",dst)
            json.dump(made, open(dst + ".json", "w"))
        # used length rounded UP to whole frames: rounded to the nearest one, the last fraction of a frame of a whole recording
        # was left out (three of the messages); the frame more comes from the handle
        m["_segs"].append((dst, a-a0+max(pre,0), math.ceil(round((b-a)*FPS, 3))/FPS))   # file, in-point inside file, used length
    print("message", m["id"], flush=True)

# lower thirds
lows = [{"kind":"lower","file":f"name_{m['id']}","dur":5.0,"name":m["name"],"role":m.get("role","")}
        for m in spec["messages"] if "slate" not in m]
todo = [l for l in lows if not os.path.exists(f"{M}/titles/{l['file']}.mov")]
if todo:
    json.dump(todo, open(f"{C}/_lows.json","w"), ensure_ascii=False)
    subprocess.run(["uv","run","--offline","--python","3.12","--with","pillow","python","-I",f"{HERE}/titles.py",
                    f"{C}/_lows.json", f"{M}/titles"], check=True)

# closing background: the restored wedding photo, long slow push-in
closing_bg = f"{M}/photos/closing.mp4"
if not os.path.exists(closing_bg):
    N = 14*FPS
    run("ffmpeg","-y","-v","error","-loop","1","-framerate",str(FPS),"-i",f"{ROOT}/{spec.get('closing_photo', 'final-selection/photos/closing.jpg')}","-vf",
        f"scale=w=3600:h=2000:force_original_aspect_ratio=decrease,setsar=1,pad=3840:2160:(ow-iw)/2:(oh-ih)/2:color=0x120e0c,"
        f"zoompan=z='1+0.08*on/{N-1}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s=1920x1080:fps={FPS},format=yuv420p",
        "-frames:v",str(N),"-c:v","libx264","-crf","14","-tune","stillimage","-pix_fmt","yuv420p",closing_bg)

# ---------- 2. timeline ----------
assets = {}
def asset(path):
    if path not in assets:
        if path.endswith(".wav"):
            d = float(run("ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",path).stdout); au = "only"
        else: d, w, h, au = probe(path)
        assets[path] = dict(id=f"a{len(assets)+1}", name=os.path.splitext(os.path.basename(path))[0], dur=fr(d), audio=au)
    return assets[path]
spine = []   # items: dict(kind, path|None, start, dur, conn=[...], trans_before)
def add(path, start, dur, trans=0.0, conn=None, name=None):
    spine.append(dict(path=path, start=fr(start), dur=fr(dur), trans=fr(trans), conn=conn or [], name=name))
def ov(path, at, dur=None):
    return dict(path=path, at=fr(at), dur=fr(dur) if dur else None)

clips = {re.search(r"_(A\d-[\w-]+?)_(omni|veo)", os.path.basename(p)).group(1): p for p in glob.glob(f"{M}/clips/*.mp4")}
add(f"{ROOT}/{spec.get('intro', 'intro/intro.mp4')}", 0, spec.get("intro_dur", 29.0), name="Intro")
secs = spec["sections"]
for s in secs:
    first = True
    for f in sorted(glob.glob(f"{M}/photos/[0-9]*.mp4")):
        n = int(os.path.basename(f)[:3])
        if not (s["from"] <= n <= s["to"]) or n in spec.get("skip_photos", []): continue
        cid = os.path.basename(f)[9:-4]
        conn = [ov(f"{M}/titles/{s['title']}.mov", 0.3)] if first else []
        if cid in clips: add(clips[cid], 0.5, spec["dur_clip"], 0.6 if spine else 0, conn)
        else: add(f, 0.7, spec["photo_dur"], 0.6, conn)
        first = False
add(None, 0, 5.0, 1.0, [ov(f"{M}/titles/sec4_messages.mov", 0.0)], name="With love")
for m in spec["messages"]:
    if "slate" in m:
        add(f"{M}/titles/{m['slate']}.mov", 0.5, 5.0, 0.5); continue
    for k, (path, a, L) in enumerate(m["_segs"]):
        conn = [ov(f"{M}/titles/name_{m['id']}.mov", 0.4)] if k == 0 else []
        add(path, a, L, 0.5 if k == 0 else 0.3, conn)
add(closing_bg, 0.5, 12.5, 1.0, [ov(f"{M}/titles/closing.mov", 1.5)])
add(None, 0, 2.0, 1.5, name="Black")

# ---------- music: pre-rendered beds (trim, -18 LUFS, fades) connected below the spine ----------
abs_ = []; t0 = 0
for it in spine: abs_.append(t0); t0 += it["dur"]
def anchor(name):
    if name == "end": return t0
    if name == "intro": return 0
    key = {"sec1": "sec1_couple", "sec2": "sec2_family", "sec3": "sec3_years", "messages": "sec4_messages", "closing": "closing.mov"}[name]
    for i, it in enumerate(spine):
        if any(key in c["path"] for c in it["conn"]): return abs_[i]
    raise KeyError(name)
MUS = f"{M}/music/{spec['media']}" if spec.get("media") else f"{M}/music"   # the songs of older cuts stay as they were
os.makedirs(MUS, exist_ok=True)
for mu in spec.get("music", []):
    a = anchor(mu["start"]) + fr(mu.get("start_trim", 0))
    b = anchor(mu["end"]) + fr(mu.get("end_trim", 0)); L = (b - a) / FPS
    src = f"{ROOT}/{mu['file']}"; sd = float(run("ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",src).stdout)
    song_from = mu["from"] if mu["from"] >= 0 else mu.get("music_end", sd) + mu["from"] - L
    out = f"{MUS}/{mu['id']}.wav"
    err = subprocess.run(["ffmpeg","-v","info","-ss",f"{song_from:.3f}","-t",f"{L:.3f}","-i",src,"-af","ebur128","-f","null","-"],capture_output=True,text=True).stderr
    g = -18.0 - float(re.findall(r"I:\s+(-?[\d.]+) LUFS", err)[-1])
    af = f"volume={g:.2f}dB,alimiter=limit=0.89:level=disabled,afade=t=in:d={mu['fi']}"
    if mu.get("fo"): af += f",afade=t=out:st={L-mu['fo']:.3f}:d={mu['fo']}"
    run("ffmpeg","-y","-v","error","-ss",f"{song_from:.3f}","-t",f"{L:.3f}","-i",src,"-af",af,"-ar","48000","-ac","2","-c:a","pcm_s16le",out)
    i = max(k for k in range(len(spine)) if abs_[k] <= a)
    spine[i]["conn"].append(dict(path=out, at=a - abs_[i], dur=None, lane=-1))
    print(f"music {mu['id']}: {a/FPS:.1f}–{b/FPS:.1f} s (song from {song_from:.1f} s, {g:+.1f} dB)")

for it in spine:
    if it["path"]: asset(it["path"])
    for c in it["conn"]: asset(c["path"])
def url(p): return "file://" + urllib.parse.quote(p)
X = ['<?xml version="1.0" encoding="UTF-8"?>','<!DOCTYPE fcpxml>','<fcpxml version="1.11">','<resources>',
     '<format id="r1" name="FFVideoFormat1080p30" frameDuration="100/3000s" width="1920" height="1080" colorSpace="1-1-1 (Rec. 709)"/>',
     '<effect id="e1" name="Cross Dissolve" uid="FxPlug:4731E73A-8DAC-4113-9A30-AE85B1761265"/>']
for p, a in assets.items():
    au = ' hasAudio="1" audioSources="1" audioChannels="2" audioRate="48000"' if a["audio"] else ""
    vid = '' if a["audio"] == "only" else ' hasVideo="1" format="r1"'
    X.append(f'<asset id="{a["id"]}" name="{a["name"]}" start="0s" duration="{T(a["dur"])}"{vid}{au}>'
             f'<media-rep kind="original-media" src="{url(p)}"/></asset>')
X.append('</resources>')
body = []; t = 0
for i, it in enumerate(spine):
    if i and it["trans"]:
        d = it["trans"]; body.append(f'<transition name="Cross Dissolve" offset="{T(t-d//2)}" duration="{T(d)}"><filter-video ref="e1" name="Cross Dissolve"/></transition>')
    inner = []
    base = it["start"] if it["path"] else fr(3600)
    for c in it["conn"]:
        a = assets[c["path"]]; cd = c["dur"] or a["dur"]
        role = ' audioRole="music"' if c.get("lane") == -1 else ""
        inner.append(f'<asset-clip ref="{a["id"]}" lane="{c.get("lane", 1)}" offset="{T(base+c["at"])}" name="{a["name"]}" start="0s" duration="{T(cd)}"{role}/>')
    if it["path"]:
        a = assets[it["path"]]
        body.append(f'<asset-clip ref="{a["id"]}" offset="{T(t)}" name="{it["name"] or a["name"]}" start="{T(it["start"])}" duration="{T(it["dur"])}">'
                    + "".join(inner) + '</asset-clip>')
    else:
        body.append(f'<gap name="{it["name"]}" offset="{T(t)}" start="3600s" duration="{T(it["dur"])}">' + "".join(inner) + '</gap>')
    t += it["dur"]
X += ['<library>',f'<event name="{spec.get("event", "Anniversary")}">',f'<project name="{spec["project"]}">',
      f'<sequence format="r1" duration="{T(t)}" tcStart="0s" tcFormat="NDF" audioLayout="stereo" audioRate="48k">','<spine>']
X += body + ['</spine>','</sequence>','</project>','</event>','</library>','</fcpxml>']
out = f"{C}/{spec['project']}.fcpxml"; open(out, "w").write("\n".join(X))
mins = t/FPS
print(f"FCPXML: {out}\nlength: {int(mins//60)}:{mins%60:04.1f}  ({len(spine)} clips on the main line)")
json.dump([dict(path=i["path"], start=i["start"], dur=i["dur"], trans=i["trans"], conn=i["conn"]) for i in spine],
          open(f"{C}/_timeline.json","w"), indent=0)
