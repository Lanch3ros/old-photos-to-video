# old-photos-to-video

**Turn phone photos of old family albums into a searchable archive and a finished video.**

Lay an album page on green paper, take a photo with your phone, and these scripts do the rest:
they cut every print out of the page, help you pick and restore the good ones, find who is in each
photo, write the names and dates into the files so Spotlight can find them, and build the final cut
for Final Cut Pro, with a checker that measures the rendered video before you deliver it.

Everything runs **locally on your Mac**. No photo, face or voice is uploaded anywhere.

Never written code? [Let your AI agent do it](#no-coding-let-your-ai-agent-do-it): copy one message, send it, and it guides you.

> Built for a surprise video for my grandparents' 60th wedding anniversary (December 2026):
> about 760 prints from 6 albums, 54 of them in the video, 12 animated, and 13 video messages from
> the family. No family photo, video, voice or name is in this repository: only the code and the
> lessons. The pictures below use public-domain photographs instead ([credits](docs/images/CREDITS.md)).

---

## See it work

These images were made by running the scripts in this repository on one simulated album page.
The prints on it are public-domain photographs of Eleanor and Franklin D. Roosevelt, from 1904 to 1931.

### 1. Photograph the album page

Put the page on bright green paper and take one photo with your phone. Uneven light, a little
perspective and shadows are fine.

![A phone photo of an album page with seven old prints, on green paper](docs/images/01-album-page.jpg)

### 2. Cut out every print: `split_pages.py`

The green is keyed out, the page paper is found, and every print is cut out, straightened and turned
upright by its faces. With `--debug` you get an overlay per shot: green boxes are fine, red boxes
are worth a look. Here the very faded print went to `_review/` as possible blank paper, and was
moved back by hand.

![The detection overlay, and the seven crops it saved](docs/images/02-split.jpg)

### 3. Pick the photos: `contact_sheet.py`

A local web page (served from 127.0.0.1 only) with keyboard shortcuts: `1`-`4` set the chapter,
`A` marks a photo to animate, `C` to colourize, `X` rejects, `N` adds a note. Every change is saved
as you go. `--export` copies the chosen photos into one folder per chapter.

![The contact sheet with chapters, notes and marks](docs/images/03-contact-sheet.jpg)

### 4. Restore them gently: `faces/restore.py`

Global corrections only: levels, white balance, colour casts and a little noise. Nothing
generative, and faces are never treated on their own. Yellowed, faded and magenta prints come back
to neutral; black-and-white prints come out as clean grey.

![Before and after sheet of the restoration](docs/images/04-before-after.jpg)

### 5. Group the faces: `faces/archive_groups.py`

Every face is found and compared with InsightFace models run by onnxruntime, on the CPU, offline.
Faces of the same person end up in one group, across the years. You only need to type a name for
each group.

![Two face groups, and the names typed for them](docs/images/05-face-groups.jpg)

### 6. Names in the files, found by Spotlight: `archive/people.py`

The names go into each photo as XMP and IPTC data with face regions, and as Finder tags, so Finder
and Spotlight find every photo of a person, and photo apps that read XMP (Lightroom, digiKam) see who
is where. Faces the scripts are not sure about go to a review page instead of being named.

![A photo with named faces, and Spotlight finding the photos by name](docs/images/06-names-and-search.jpg)

---

## No coding? Let your AI agent do it

If you use an AI agent that can work on your computer (like the Claude desktop app with Claude
Code, or Cursor), copy this message as it is and send it. The agent reads the project, tells you
what little you need to do, and does the rest.

```text
Please clone https://github.com/Lanch3ros/old-photos-to-video and read everything in it: the README, AGENTS.md, the docs folder and the scripts. I want to use it to digitize my own old family photo albums, but I don't know how to code. When you have read it all, explain to me in simple words, in my language, what I will need to do myself and what you can do for me, so that I do as little as possible. Then propose a plan to start my own project and guide me through it.
```

The agent follows [`AGENTS.md`](AGENTS.md): it works on copies of your photos, keeps everything
on your computer, asks before installing anything, and never guesses who is in a photo.

Prefer more control? Use one of these instead. Fill in the parts in [brackets] first:

```text
I want to digitize my old family photo albums with this open-source project:
https://github.com/Lanch3ros/old-photos-to-video

I don't know how to code, so please do the technical work and explain everything in simple words,
in my language. My photos of the album pages (taken with my phone on green paper) are in:
[path to your album photos, for example ~/Pictures/album-shots]

What I want: [cut out each photo from the album pages / restore faded photos / group the faces
by person and put names on them / make a video] (keep the ones you want)

Please:
1. Clone the repository and read README.md, the docs/ folder and the description at the top of
   each script before running it. Follow AGENTS.md.
2. Tell me what you need to install (Python packages, ffmpeg, the face models) and ask me before
   installing or downloading anything.
3. Never change or delete my original photos. Set up a project folder (ALBUM_PROJECT, default
   ~/album-project), copy my shots into its camera/ folder, one subfolder per album (A1, A2, ...),
   and work only on those copies.
4. Keep everything on my computer. Don't upload my photos or faces to any website or online
   service unless I say yes first.
5. Go one step at a time: split_pages.py to cut out the photos, contact_sheet.py so I can pick
   the ones I want, faces/restore.py to restore them, then the face scripts in faces/ to group
   the faces and put names on them. After each step, show me the results (the _debug overlays,
   the contact sheet, the before/after sheets, the face-group sheets) and wait for my OK before
   you go on.
6. When something needs my judgment, like who is in a face group or which photos to keep, ask
   me. Don't guess names.
7. When we're done, tell me where everything is and how to find a person's photos in Finder or
   Spotlight.
```

Only want the photos cut out and sorted by person? Send this shorter one:

```text
Using https://github.com/Lanch3ros/old-photos-to-video (read its README and AGENTS.md first), cut every photo
out of my album page shots in [path to your album photos], then group the faces by person and
ask me for each group's name. Work on copies only, keep everything on my computer, ask me before
installing anything, show me the results after each step, and explain it all in simple words.
```

---

## The whole pipeline

| Step | Scripts | What it does |
|---|---|---|
| 1. Split | `split_pages.py` | Cuts every print out of album-page shots: perspective, trimming, orientation by faces. |
| 2. Pick | `contact_sheet.py`, `faces/picks_v2.py`, `faces/review_v2.py` | Local contact sheet with keyboard shortcuts, and numbered sheets for the family to check. |
| 3. Faces | `faces/faces.py`, `match.py`, `refs.py`, `archive_faces.py`, `archive_groups.py`, `archive_names.py`, `archive_review.py` | Local face recognition: reference faces, groups, names, and a review page for the doubtful ones. |
| 4. Restore | `faces/recut.py`, `faces/restore.py`, `faces/before_after.py` | Gentle, global restoration, and before/after sheets to check it. |
| 5. Archive | `archive/` | A searchable family archive: edge fixes, dates read from the writing on the prints (Apple Vision OCR), descriptions, and names in XMP/IPTC and Finder tags. |
| 6. Animate | `crop_16x9.py`, `selection_sheet.py`, [`docs/animation-flow.md`](docs/animation-flow.md) | 16:9 crops around the faces for Google Flow, and the method that kept the faces true. |
| 7. Intro | `intro/` | An animated title card and the intro sequence, with Pillow and ffmpeg ([notes](docs/intro.md)). |
| 8. Cut | `cut/build_cut.py`, `titles.py`, `vad.py`, `transcribe.py`, `render_photos.py` | One JSON file describes the whole video. The script trims the messages to where people really speak, evens the loudness, renders the titles and writes an FCPXML for Final Cut Pro ([notes](docs/editing.md)). |
| 9. Verify | `cut/verify_cut.py` | Measures where the picture, titles, voices and music really are in the rendered video, and checks that nothing extra sounds. |
| 10. Export | `cut/preview.py`, `cut/render_final.py`, `cut/export_final.py` | A quick review copy, a near-lossless master with the FCPXML's dissolves, and copies for the TV and for WhatsApp. |

What happened along the way, with the mistakes, times and costs, is in [`docs/process-log.md`](docs/process-log.md).
Choosing and editing the music is in [`docs/music.md`](docs/music.md).

## Requirements

- **macOS** (tested on Apple Silicon). `split_pages.py` also runs on Linux and Windows, with OpenCV's
  face detector instead of Apple Vision. The archive steps use Apple Vision, Finder tags and Spotlight.
- **Python 3.10 or newer.**
- **ffmpeg** for the intro, the cut and the exports: `brew install ffmpeg`.
- For the face steps: the **InsightFace `buffalo_l` models** (see below).
- For transcribing the video messages (optional): `faster-whisper`.
- Final Cut Pro, only if you want to open the FCPXML. The verifier and the exports work without it.

## Install

```bash
git clone https://github.com/Lanch3ros/old-photos-to-video.git
cd old-photos-to-video
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt          # split, contact sheet, restore, archive
.venv/bin/pip install -r requirements-faces.txt    # adds onnxruntime for the face steps
```

**Face models.** Download `buffalo_l.zip` from the
[InsightFace model zoo](https://github.com/deepinsight/insightface/tree/master/python-package#model-zoo)
and unzip it into `<project>/_faces/models/buffalo_l/` (the scripts need `det_10g.onnx` and
`w600k_r50.onnx`). The scripts never download anything themselves. Check the models' license before
using them for anything beyond personal use.

## Quick start

Every script works on a project folder **outside the repository**: `~/album-project`, or whatever
`ALBUM_PROJECT` says.

```bash
export ALBUM_PROJECT=~/album-project
mkdir -p $ALBUM_PROJECT/camera/A1
# copy your phone shots of the first album into camera/A1 (HEIC or JPG), one folder per album

# 1. cut every print out of the shots (camera/ is only read)
.venv/bin/python split_pages.py $ALBUM_PROJECT/camera $ALBUM_PROJECT/crops --debug

# 2. pick the photos in your browser, then copy the chosen ones to selected/
.venv/bin/python contact_sheet.py $ALBUM_PROJECT/crops
.venv/bin/python contact_sheet.py $ALBUM_PROJECT/crops --export

# 3. find the faces
.venv/bin/python faces/faces.py
```

From there, follow the table above. Each script explains what it reads, writes and expects at the top of the file.
The archive scripts are run from `<project>/archive/_work/`, where their data files live: copy
`archive/*.py` there first.

Your own data (names, reference faces, decisions made by eye) goes into three files that are
**templates** in this repository: `faces/group_names.py`, `faces/refs.py` and
`archive/classification.py`. Keep your filled-in copies out of git. Examples of the JSON files the
scripts read are in [`examples/`](examples/).

## Repository layout

```
split_pages.py         step 1: cut the prints out of the album shots
contact_sheet.py       step 2: local contact sheet to pick photos
crop_16x9.py           16:9 crops around the faces, for animation
selection_sheet.py     sheets of the photos chosen for animation
faces/                 face detection, grouping and naming; restoration
archive/               the searchable archive: geometry, OCR, dates, metadata, Finder tags
intro/                 animated title card and intro sequence
cut/                   the editing pipeline: cut JSON -> FCPXML, renders, verifier, exports
examples/              example JSON files (placeholder data)
docs/                  guides, the process log, and the images of this page
AGENTS.md              instructions for AI agents helping someone use the project (CLAUDE.md points to it)
```

And the project folder the scripts work on:

```
album-project/
  camera/A1, A2, ...     original shots (only ever read)
  crops/                 split_pages.py output
  selected/, restored/   chosen photos, and their restored copies
  _faces/                face data and models (never in the repo)
  archive/photos/        the finished archive; archive/_work/ holds its scripts' data
  family-videos/, music/, messages/transcripts/
  intro/, cut/           the intro and the editing project
```

## How to use it: clone or fork?

- **To use it on your own albums, clone it** (the commands under [Install](#install)). You don't
  need a GitHub account, and your photos stay on your computer.
- **To change the code and share the change, fork it.** A fork is your own copy on GitHub. Make
  your change there, then open a pull request to suggest it here. Bug reports and ideas are welcome
  as [issues](https://github.com/Lanch3ros/old-photos-to-video/issues).

If it helped you save your family's photos, a star on GitHub is a nice way to say so.

## split_pages.py in detail

`IN_DIR` holds one subfolder per album (`A1/`, `A2/`, ...) with the HEIC or JPG shots. Each shot
shows either a whole album page (dark paper with prints glued on, or a light magnetic-album page)
or a few loose prints, on a bright green background or on the table. Everything is written to `OUT_DIR`:

| Output | What it is |
| --- | --- |
| `{album}-{page:03d}-{n}.jpg` | one print; `album` is the subfolder name, `page` the shot's order by capture time, `n` the print's place on the page (rows, then left to right) |
| `_review/` | crops that look like blank white paper, e.g. a handwritten album separator sheet |
| `manifest.csv` | one row per crop: file, source shot, album, page, n, width, height, rotation, flags |
| `summary.txt` | the summary printed at the end of a run |
| `_debug/` | with `--debug`: one small overlay per shot showing what was found |

Crops are JPEG quality 95, converted to sRGB, with no EXIF, GPS or ICC data. Running again into the
same `OUT_DIR` first deletes the crops listed in the old manifest.

### Flags

| Flag | Meaning |
| --- | --- |
| `split` | the print touched a neighbour and was cut apart from it |
| `irregular` | the outline isn't a clean rectangle (torn, or a dark area merged with the page): check the crop |
| `strip` | long and thin: a contact strip, or two prints that stayed together |
| `edge` | touches the edge of the shot, so it may be cut off |
| `large` | far bigger than the album's typical print: often several prints that touch and stayed together |
| `overlap` | its box overlaps another print's box |
| `no_faces` | no faces found, so it was left as shot |
| `rotation_uncertain` | two orientations had similar face scores |
| `separator` | mostly blank white paper (saved in `_review/`) |

In the overlays, green boxes are fine, red boxes carry a flag, orange boxes were rejected (too small
or not print-shaped). The dot marks the corner that becomes the top left of the crop before rotation.

### How it works

1. Each shot is read at full resolution (EXIF orientation applied) and a 2000 px copy is used for detection.
2. The green paper is keyed out by colour direction in Lab, so shadows on it still count as green.
   The table or a shadow along the image border is keyed out by its own colour. Anything that is
   mostly one solid block of green (the sheet showing beside an open album) is not a print.
3. What's left is either an album page or a loose item. The page paper is found by a flood fill
   that follows the paper's slow brightness drift (lamp falloff, sheen) but stops at any edge;
   whatever it can't reach is a print, and holes inside prints are filled so dark areas don't split
   them. The fill starts from:
   - the darker side of the page's outline, for black or charcoal paper;
   - the outline's light tone, for a light sheet lying on the green;
   - flat, light, ribbed areas anywhere on the page, for a magnetic album lying open on the table
     (its outline is cover and shadow). The ribs are flattened by a grey closing first. Here the
     prints' white borders count as paper, so those crops hold the picture without its border.

   A letter or document (light, no ribs) is kept whole as one item.
4. Prints that touch are cut apart along straight lines that run over visible paper, a dark gap
   between them, or a sharp edge between two prints. On a dark page the gap must be as dark as the
   paper, so a wire or a crane boom inside a picture doesn't count; a gap wider than a hairline (up
   to about 1% of the shot) only counts if the cut also crosses a stretch of paper, as prints that
   touch leave a notch of page showing while a dark band inside a picture, or a tear, doesn't. A cut
   that would leave a thin strip needs paper along half its length. Each side of a cut can hold
   several prints, and each is kept. Thin attachments (a crease, a strip of tape) are trimmed off a print.
5. Each print's four edges are fitted with RANSAC, which ignores torn corners and scraps of paper;
   the corners are mapped back to the full image, which is warped to a rectangle and trimmed by 0.5%.
6. Each crop is tried at 0/90/180/270 degrees with a local face detector (Apple Vision on macOS,
   OpenCV's Haar cascade elsewhere) and kept in the orientation with the most upright faces.

Shots are processed in parallel on all CPU cores.

### Limitations

- Open magnetic albums are the hardest case: white or textured areas of a picture can be taken for
  paper, which bites into the crop or splits it. Those crops are usually flagged `irregular`; check
  the shot's overlay.
- Prints that touch with no gap and no visible seam, or that lie partly on top of each other, stay
  together; such crops are usually flagged `large`, `strip` or `irregular`.
- Very faded prints can look like blank paper and go to `_review/`: look there before you move on.
- Objects such as cameras, and wrappers or other memorabilia, aren't prints: they may be cropped
  roughly, or not at all.

## Privacy

- Everything runs locally: nothing is uploaded, and the scripts make no network calls.
- Original shots are only ever opened for reading.
- Photos, videos, audio, face data, and CSV or JSON files with personal data never belong in the
  repository; `.gitignore` keeps them out. The only images here are the public-domain demo images in
  `docs/images/`.
- If you send photos to an online AI service (for animation, say), read its terms first: several
  train on what you upload. See [`docs/process-log.md`](docs/process-log.md).

## License

MIT, see [`LICENSE`](LICENSE). The demo photographs are in the public domain; see
[`docs/images/CREDITS.md`](docs/images/CREDITS.md).
