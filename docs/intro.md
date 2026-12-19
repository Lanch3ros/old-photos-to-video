# The intro (≈30 s)

The script that was used: an album being opened, the wedding photo as it is today, the same photo restored, the photo coming to life and the title on top.

| Time | Picture | How |
|---|---|---|
| 0:00–0:08 | An old album on a table; a pair of hands opens it slowly (no faces) | Flow, text to video |
| 0:06–0:11 | Fade to the wedding photo **as it is today**, slow push-in | ffmpeg |
| 0:10–0:14 | Fade to the **restored** photo | ffmpeg |
| 0:13–0:21 | The restored photo comes to life (Frames, the same photo first and last) | Flow |
| 0:17–0:28 | The picture darkens a little and the title appears | `title_card.py` |

## Files
- `intro/title_card.py <folder> bg|alpha "Name & Name" "DD · MM · YYYY — DD · MM · YYYY" ["60 years"]` makes the title's frames (PNG). With `alpha` they are transparent, to turn into ProRes 4444 and lay on top in Final Cut. It needs the Great Vibes and Cormorant Garamond fonts (both SIL Open Font License) in `TITLE_FONTS` (default `/tmp/fonts/`).
- `intro/build_intro.sh album.mp4 wedding_original.jpg wedding_restored.jpg wedding_animated.mp4 title.mov out.mp4` builds the whole intro (1920×1080, 30 fps, no audio).

## Album prompt (Flow → Video, 16:9, 8 s, no sound)
> Close-up of a worn brown leather photo album resting on an old wooden table, warm late-afternoon window light, dust floating in the light. A pair of young hands slowly open the cover, revealing a cream-colored page with old photo corners. Only hands visible, no faces. Very slow camera push-in, shallow depth of field, soft film grain, nostalgic warm tones, cinematic.

A version with elderly hands was tried too and dropped.

## Wedding photo prompt (Flow → Frames, Omni)
> The bride and groom in this 1960s wedding photo come gently to life: they breathe softly, she smiles a little more and glances toward him, he smiles; her veil moves slightly in a light breeze. Very subtle motion that returns to the starting pose at the end. Static camera. Keep both faces exactly as in the photo, no new people, no talking. Faded warm color film look.
