"""Final copies from the 1080p30 master (render_final.py's, or a ProRes export from Final Cut): one for the TV, one for WhatsApp.
- colour: both in BT.709, limited range, and saying so (converted if the master is in another encoding).
- TV: H.264 High@4.1, 1080p30, yuv420p, constant quality capped at 20 Mbps (about 16 on average for this video), GOP of 2 s,
  AAC-LC 48 kHz stereo 256k, MP4 with the index at the start: plays from a USB stick on any TV that reads MP4.
- WhatsApp: 1280x720, two passes so the whole file stays under the size given (default 95 MB, WhatsApp takes up to 100 MB),
  AAC 96k.
Usage: python3 exportar_final.py <master.mov> <tv.mp4> <whatsapp.mp4> [MB for WhatsApp]
Then check both with verificar_corte.py."""
import sys, subprocess, os, tempfile
master, tv, wa = sys.argv[1:4]; MB = float(sys.argv[4]) if len(sys.argv) > 4 else 95.0
dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", master],
                           capture_output=True, text=True, check=True).stdout)
TAGS = ["-color_range", "tv", "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
SET = "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709"
def ff(*a): subprocess.run(["ffmpeg", "-y", "-v", "error", "-stats", *a], check=True)

ff("-i", master, "-map", "0:v:0", "-map", "0:a:0", "-vf", f"fps=30,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,{SET}",
   "-c:v", "libx264", "-preset", "slow", "-crf", "16", "-maxrate", "20M", "-bufsize", "40M",
   "-profile:v", "high", "-level", "4.1", "-g", "60", *TAGS,
   "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", tv)

# WhatsApp: the video gets what is left of the size after the sound (96k) and ~0.5 % for the container
kbps = int(MB * 1e6 * 8 * 0.995 / dur / 1000) - 96
with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(wa))) as tmp:
    common = ["-i", master, "-map", "0:v:0", "-vf", f"fps=30,scale=1280:720:flags=lanczos:out_color_matrix=bt709:out_range=tv,format=yuv420p,{SET}", "-c:v", "libx264",
              "-preset", "slow", "-b:v", f"{kbps}k", "-maxrate", f"{2 * kbps}k", "-bufsize", f"{4 * kbps}k",
              "-profile:v", "high", "-level", "3.1", "-g", "60", *TAGS, "-passlogfile", f"{tmp}/x264"]
    ff(*common, "-pass", "1", "-an", "-f", "mp4", "/dev/null")
    ff(*common, "-pass", "2", "-map", "0:a:0", "-c:a", "aac", "-b:a", "96k", "-ar", "48000", "-ac", "2",
       "-movflags", "+faststart", wa)
for f in (tv, wa):
    size = os.path.getsize(f)
    print(f"{f}: {size / 1e6:.1f} MB ({size / 2**20:.1f} MiB), {size * 8 / dur / 1e6:.2f} Mbps en total")
