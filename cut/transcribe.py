"""Transcribes a family message locally with faster-whisper large-v3 (no internet) and writes, next to the other ones in
<project>/messages/transcripts/: <name>.txt (one line per segment with times), <name>.json (segments) and <name>.words.json
(segments with word times). The audio is decoded with ffmpeg and passed as an array (PyAV in this uv env cannot open files).
The spoken language is WHISPER_LANGUAGE (default "es"; "en", "fr", ... or "auto").
Usage: HF_HUB_OFFLINE=1 uv run --offline --python 3.12 --with faster-whisper python -I cut/transcribe.py <video> [<video> ...]"""
import sys, os, json, subprocess
import numpy as np
from faster_whisper import WhisperModel

OUT = os.path.join(os.path.expanduser(os.environ.get("ALBUM_PROJECT", "~/album-project")), "messages", "transcripts")
LANGUAGE = os.environ.get("WHISPER_LANGUAGE", "es")
os.makedirs(OUT, exist_ok=True)
model = WhisperModel("large-v3", device="cpu", compute_type="int8")
for path in sys.argv[1:]:
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    audio = np.frombuffer(pcm, dtype=np.float32)
    segs, info = model.transcribe(audio, language=None if LANGUAGE == "auto" else LANGUAGE, word_timestamps=True, beam_size=5, vad_filter=False)
    segs = list(segs)
    name = os.path.splitext(os.path.basename(path))[0]
    base = os.path.join(OUT, name)
    with open(base + ".txt", "w") as f:
        for s in segs: f.write(f"[{s.start:6.1f}-{s.end:6.1f}] {s.text.strip()}\n")
    json.dump([dict(start=round(s.start, 2), end=round(s.end, 2), text=s.text.strip()) for s in segs],
              open(base + ".json", "w"), ensure_ascii=False, indent=1)
    json.dump([dict(start=round(s.start, 2), end=round(s.end, 2), text=s.text.strip(),
                    words=[[round(w.start, 2), round(w.end, 2), w.word.strip()] for w in s.words]) for s in segs],
              open(base + ".words.json", "w"), ensure_ascii=False, indent=1)
    print(f"{name}: {len(segs)} segments, {len(audio) / 16000:.1f} s of audio")
    for s in segs: print(f"  [{s.start:6.1f}-{s.end:6.1f}] {s.text.strip()}")
