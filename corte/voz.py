"""Where people really speak in each file, measured by the Silero voice detector that ships with faster-whisper (local).
Prints JSON: {file: [[start, end], ...]} in seconds. Used by verificar_corte.py to check that no voice is cut or faded out.
Usage: HF_HUB_OFFLINE=1 uv run --offline --python 3.12 --with faster-whisper python -I voz.py <file> [<file> ...]"""
import sys, json, subprocess
import numpy as np
from faster_whisper.vad import VadOptions, get_speech_timestamps

SR = 16000
opts = VadOptions(threshold=0.5, min_speech_duration_ms=60, min_silence_duration_ms=150, speech_pad_ms=0)
out = {}
for path in sys.argv[1:]:
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    audio = np.frombuffer(pcm, dtype=np.float32)
    out[path] = [[round(s["start"] / SR, 3), round(s["end"] / SR, 3)] for s in get_speech_timestamps(audio, opts)]
print(json.dumps(out))
