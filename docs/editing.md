# From the cut to the final video

`cut.json` (in `<project>/cut/`) defines the video: photo sections, lengths, family messages and music. From it:

```bash
python3 cut/build_cut.py <project>/cut/cut.json      # media for every piece + titles + FCPXML (DTD 1.11)
uv run --offline --with numpy python -I cut/preview.py <project>/cut review.mp4      # 720p review MP4
uv run --offline --with numpy python -I cut/verify_cut.py review.mp4 <project>/cut/<project name>.fcpxml
```

The FCPXML is imported into Final Cut Pro (File > Import > XML). Each cut goes into its own event with its own media folder (`media`), so the cuts already imported are not touched.

## First and second cut
- Photos with a Ken Burns move rendered beforehand (`render_photos.py`), alternating the move so it does not feel mechanical.
- Messages at 1080p30 with matched loudness; portrait videos sit on a blurred copy of themselves.
- Titles (`titles.py`): only the name of the person speaking. The family asked to drop "son", "grandson" and so on.
- The end of what each person says must not be cut: 0.4 s before and 1 s after each piece, without running into the next sentence.
- Pieces that start or end right at the edge of the recording are padded with a held frame, so the dissolves have room. Otherwise Final Cut warns about those transitions.
- The review copy builds the picture with the exact frame count and places the sound sample by sample. The first version drifted the music and the voices.
- With a single chain of ffmpeg overlays, 12 of 16 titles were lost: now each title is composited inside its own piece.

## Fourth cut: the sound and whole voices
- **ffmpeg's `alimiter` has `level` on by default**: it raises everything until the ceiling sits at 0 dBFS (voices came out +0.45 dB, music +1 dB, and the AAC went over 1.0). It now runs with `level=disabled`, a −1 dBFS ceiling and resampling before the limiter.
- Loudness is matched **per piece** to −16 LUFS, measured after the limiter. Per recording there were jumps of more than 5 LU inside one message.
- If a recording ends too soon after the last word for the next dissolve to start after it, the last frame is held (with silence) until 1 s after the word. A real case: someone ended with "I love you" and the dissolve faded out the "you".
- Local transcription with faster-whisper (`transcribe.py`) and the Silero voice detector (`vad.py`), both offline.
- Every media file keeps in a `.json` the limits it was made with, and is only remade when they change.

### The checker (`verify_cut.py`)
Before any video is delivered the checker runs. It is only delivered when it says ALL GOOD. With its own FCPXML reader (independent of the one that builds it) it checks:
- **picture**: every piece is where the FCPXML says (frame correlation);
- **titles**: the frame looks much more like "with title" than "without title";
- **sound**: where each message and each song really plays (waveform correlation);
- **nothing extra**: no music under a voice, no songs cut off, silence where there is nothing;
- **VOICES WHOLE**: nobody is speaking where a message starts or ends, nor inside its dissolve;
- audio continuity and the music's loudness against the voices.

It was tested against copies broken on purpose and catches them. The first time it ran it found four cut-off endings nobody had noticed.

## Fifth and sixth cut: whole messages
- The family asked for **every message in full**, whatever its length. In `cut.json` each message has `"full": true` instead of `segs`, and the whole recording is used, from its first frame to its last.
- Only when someone speaks less than 0.5 s from the edge (0.75 s before the closing) is the first or last frame held, with silence, outside the recording.
- Each piece's length is rounded up to whole frames: before, a fraction of a frame was lost at the end.
- New check **RECORDINGS WHOLE**: the main line covers the whole recording, and the original recording's sound matches the video's in 2 s chunks.

## Exporting without the Share menu
`render_final.py` builds a near-lossless 1080p master with the same dissolves as the FCPXML, and `export_final.py` makes two copies:
- **TV**: H.264 High@4.1 1080p30 at ~9 Mbps, AAC 256k, BT.709.
- **WhatsApp**: 720p with the bitrate worked out to stay under ~100 MB.

If you would rather export from Final Cut (ProRes 422), `export_final.py` works with that master too. Then check it with `verify_cut.py <video> <fcpxml> --final`.

### Lessons
1. **Three colour encodings**: photos in full-range BT.601, AI clips in limited-range BT.601, phone videos in limited-range BT.709. Joined as they are, ffmpeg reads each piece right, but a TV uses the encoding declared at the start for the whole file. Everything is converted to limited BT.709 through 16-bit RGB (an error of 0.1–0.2 of 255).
2. In the ffmpeg used, the `blend` filter's `N` starts at 1, not 0, which moved every dissolve one frame early. `render_final.py` measures it at start-up.
3. `setparams` and `in_range` do not change how ffmpeg reads a full-range frame. That is why the checker converts YUV to RGB itself, with the encoding the file declares, as a TV does.

New checks in the checker: **COLOUR** (one encoding in the whole file, and every clip with its source's colours, at most 4 of 255 off) and **DISSOLVES** (with `--final`: the middle frame of each transition is the expected mix). They were tested with cases that must fail: a review copy with hard cuts fails every dissolve.
