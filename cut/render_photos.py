"""Renders each selected photo as a 5 s 1080p30 Ken Burns clip on a dark background,
and conforms the animated AI clips to 1080p30. Usage: render_photos.py <project dir>"""
import sys, os, glob, subprocess, csv
from concurrent.futures import ThreadPoolExecutor
root = sys.argv[1]
photos = sorted(glob.glob(f"{root}/final-selection/photos/*.jpg"))
out = f"{root}/cut/media"
BG = "0x120e0c"; FPS = 30; DUR = 5.0; N = int(DUR*FPS)
moves = [  # (zoom start, zoom end, x drift, y drift) as fractions; alternate so it doesn't feel mechanical
    (1.00, 1.08, 0, 0), (1.08, 1.00, 0, 0), (1.02, 1.08, 0.015, 0), (1.06, 1.00, -0.015, 0),
    (1.00, 1.07, 0, -0.012), (1.07, 1.01, 0, 0.012)]
def photo(i_f):
    i, f = i_f
    dst = f"{out}/photos/{os.path.basename(f)[:-4]}.mp4"
    if os.path.exists(dst): return
    z0, z1, dx, dy = moves[i % len(moves)]
    z = f"({z0}+({z1}-{z0})*on/{N-1})"
    vf = (f"scale=w=3600:h=2000:force_original_aspect_ratio=decrease,setsar=1,"
          f"pad=3840:2160:(ow-iw)/2:(oh-ih)/2:color={BG},"
          f"zoompan=z='{z}':x='iw/2-iw/zoom/2+{dx}*iw*on/{N-1}':y='ih/2-ih/zoom/2+{dy}*ih*on/{N-1}'"
          f":d=1:s=1920x1080:fps={FPS},format=yuv420p")
    subprocess.run(["ffmpeg","-y","-v","error","-loop","1","-framerate",str(FPS),"-i",f,"-vf",vf,
                    "-frames:v",str(N),"-c:v","libx264","-crf","14","-preset","medium","-tune","stillimage",
                    "-pix_fmt","yuv420p","-movflags","+faststart",dst], check=True)
def clip(f):
    dst = f"{out}/clips/{os.path.basename(f).replace('_1080p','')}"
    if os.path.exists(dst): return
    subprocess.run(["ffmpeg","-y","-v","error","-i",f,"-vf",f"fps={FPS},format=yuv420p","-an",
                    "-c:v","libx264","-crf","14","-preset","medium","-movflags","+faststart",dst], check=True)
with ThreadPoolExecutor(6) as ex:
    list(ex.map(photo, enumerate(photos)))
    list(ex.map(clip, sorted(glob.glob(f"{root}/animated/final-1080p/*.mp4"))))
print("photos", len(glob.glob(f"{out}/photos/*.mp4")), "clips", len(glob.glob(f"{out}/clips/*.mp4")))
