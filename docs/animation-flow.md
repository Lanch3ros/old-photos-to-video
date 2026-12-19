# Animating old photos without changing the faces (Google Flow)

Notes on the method that worked (December 2026). Credits and models change often: check them first.

## Which photos to animate
- Only photos with large, sharp faces, one to four people. With small or blurry faces the model invents them.
- Crop each photo to 16:9 around the faces with `crop_16x9.py` (it uses Apple Vision's hair box so no head is cut). If the crop comes out below 1280×720 it is upscaled.
- Photos that cannot go to 16:9 without cutting someone off (portrait shots, dates written over a head): better left still, with a Ken Burns move.

## The method that kept the faces
1. **Frames** mode, with the **same** 16:9 image as the first and the last frame.
2. A prompt asking for a very gentle motion that returns to the starting pose, a static camera, no talking and no new people.
3. "Generate videos without sound" turned on (it costs the same).
4. Turn off "Help improve Flow" before uploading family photos.

Prompt template:

> The people in this old photo come gently to life: they breathe softly, smile a little and glance at each other. Very subtle motion that returns to the starting pose at the end. Static camera. Keep all faces exactly as in the photo, no new people, no talking. Faded warm film look.

## Models (December 2026)
- **Veo 3.1 Lite**: 10 credits per 8 s, 720p. Moves very little. Accepted photos with babies and children.
- **Omni 1.2 Flash**: 24 credits per 8 s, 720p. Moves more (looks down, smiles, looks up again). It was the favourite. It refused a photo with a baby (minors policy) and gave the credits back.
- With only a first frame (no last one), in 5 of 7 clips the faces stopped looking like themselves after the first second.

## Downloading and matching the clips
- "Download project" builds a ZIP and opens a macOS save dialog, which a person has to answer.
- To know which clip belongs to which photo, the first frame of each clip is compared with the crops (correlation ≈1.0 against ≤0.55 for the next best). The model can be told by the length (Veo 8.000 s, Omni 8.043 s).
- To choose between them, it helps to render both side by side with ffmpeg (Veo left, Omni right).
