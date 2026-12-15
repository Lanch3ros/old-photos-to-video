"""Renders text overlays as ProRes 4444 .mov with alpha (or opaque slates) from a JSON spec.
Usage: rotulos.py spec.json outdir"""
import sys, json, os, subprocess, tempfile, math
from PIL import Image, ImageDraw, ImageFont, ImageFilter
W, H, FPS = 1920, 1080, 30
SUP = "/System/Library/Fonts/Supplemental/"
def font(name, size, idx=0): return ImageFont.truetype(SUP + name, size, index=idx)
GOLD = (236, 206, 140); CREAM = (250, 242, 226); BG = (18, 14, 12)
def ease(t): t = max(0, min(1, t)); return t*t*(3-2*t)

def frame(kind, item, t, dur):
    lay = Image.new("RGBA", (W, H), (0,0,0,0)); d = ImageDraw.Draw(lay)
    sh = Image.new("RGBA", (W, H), (0,0,0,0)); ds = ImageDraw.Draw(sh)
    fade_out = 1 - ease((t-(dur-0.7))/0.7)
    def text(x, y, s, f, c, a, anchor="ls"):
        if a <= 0: return
        ds.text((x+3, y+4), s, font=f, fill=(0,0,0,int(210*a)), anchor=anchor)
        d.text((x, y), s, font=f, fill=c+(int(255*a),), anchor=anchor)
    if kind == "lower":
        a1 = ease(t/0.7)*fade_out; a2 = ease((t-0.3)/0.7)*fade_out
        slide = (1-ease(t/0.7))*30
        x0, y0 = 140, 905
        # soft dark band behind the text so it reads on any video
        band = Image.new("RGBA", (W, H), (0,0,0,0)); bd = ImageDraw.Draw(band)
        bd.rectangle([0, 800, 1100, 1010], fill=(0,0,0,int(120*a1)))
        band = band.filter(ImageFilter.GaussianBlur(40))
        text(x0-slide, y0, item["name"], font("Baskerville.ttc", 72, 4), CREAM, a1)
        half = int(380*ease((t-0.2)/0.8))
        if half: d.line([(x0, y0+22), (x0+half, y0+22)], fill=GOLD+(int(220*a1),), width=2)
        if item.get("role"): text(x0-slide, y0+72, item["role"], font("Baskerville.ttc", 46, 2), GOLD, a2)
        band.alpha_composite(sh.filter(ImageFilter.GaussianBlur(6))); band.alpha_composite(lay); return band
    if kind in ("section", "final"):
        lines = item["lines"]  # [text, style] ; styles: script, serif, small
        styles = {"script": (font("SnellRoundhand.ttc", 210, 1), GOLD), "serif": (font("Baskerville.ttc", 76, 4), CREAM),
                  "small": (font("Baskerville.ttc", 52, 2), CREAM)}
        ys = item.get("ys") or [470, 640, 740][:len(lines)]
        for k, ((s, st), y) in enumerate(zip(lines, ys)):
            a = ease((t-0.3-0.6*k)/1.0)*fade_out; rise = (1-ease((t-0.3-0.6*k)/1.0))*16
            f, c = styles[st]; text(W/2, y+rise, s, f, c, a, anchor="ms")
        dim = Image.new("RGBA", (W, H), (0,0,0,int(item.get("dim", 90)*ease(t/0.8)*fade_out)))
        dim.alpha_composite(sh.filter(ImageFilter.GaussianBlur(10))); dim.alpha_composite(lay); return dim
    if kind == "slate":
        base = Image.new("RGBA", (W, H), BG+(255,))
        text(W/2, 520, item["title"], font("Baskerville.ttc", 70, 4), GOLD, 1, anchor="ms")
        text(W/2, 610, item.get("sub", ""), font("Baskerville.ttc", 44, 2), CREAM, 1, anchor="ms")
        base.alpha_composite(lay); return base

spec = json.load(open(sys.argv[1])); outdir = sys.argv[2]; os.makedirs(outdir, exist_ok=True)
for item in spec:
    kind, dur = item["kind"], item["dur"]; dst = f"{outdir}/{item['file']}.mov"
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(int(dur*FPS)):
            frame(kind, item, i/FPS, dur).save(f"{tmp}/{i:04d}.png", compress_level=1)
        alpha = kind != "slate"
        subprocess.run(["ffmpeg","-y","-v","error","-framerate",str(FPS),"-i",f"{tmp}/%04d.png",
            "-c:v","prores_ks","-profile:v","4444" if alpha else "2","-pix_fmt","yuva444p10le" if alpha else "yuv422p10le",
            *(["-alpha_bits","16"] if alpha else []), dst], check=True)
    print("ok", item["file"], flush=True)
