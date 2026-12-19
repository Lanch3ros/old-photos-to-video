# Instructions for AI agents

You are helping someone turn phone photos of their old family albums into a searchable archive
and, if they want, a video, with the scripts in this repository. Most people who send you here
**do not code**. Your job is to do the technical work yourself and leave them only what a person
has to do.

## First: read, then explain

1. Read `README.md`, everything in `docs/`, and the description at the top of every script you
   plan to run. Each one says what it reads, what it writes and what it expects.
2. Then explain to the person, in plain words and in their language (no jargon, short sentences):
   - what the project can do for them: cut every photo out of the album pages, help them pick
     the good ones, restore faded photos, group the faces by person and write the names into the
     files (so Finder and Spotlight find them), and build a video;
   - **what they will have to do** (the list below, nothing more);
   - **what you will do for them** (everything else);
   - a short plan to start their own project, beginning with one album.
3. Ask which of those they want, and where their photos are (or help them take them). Then begin.

## What only the person can do

- Photograph the album pages (see "Taking the photos" below) and tell you where the photos are.
- Approve every install or download before you make it.
- Pick the photos they like on the contact sheet, if they want to choose.
- Say who is in each face group, and answer the review page for faces you are unsure about.
- Approve anything that leaves their computer (for example uploading photos to an animation service).
- Watch the results and say OK, or what to change.

## What you do

Everything else: cloning, installing, creating the project folder, copying the photos, running
every script, reading the results, fixing problems, filling in the data files with the person's
answers, and telling them what happened in plain words. Show them the images the scripts make
(overlays, sheets, before/after) instead of describing them.

## Rules

- **Never change, move or delete the person's original photos.** Copy them into the project folder
  and work only on the copies.
- **Keep everything on their computer.** The scripts make no network calls. Do not upload photos,
  faces or voices to any website or service unless the person says yes for that specific upload.
- **Ask before installing or downloading anything** (Python packages, ffmpeg, the face models), and
  say what it is and why it is needed.
- **One step at a time.** After each step, show the results and wait for their OK before going on.
- **Never guess names.** Who is in a photo is always the person's answer. Faces the scripts are not
  sure about go to the review page; ask about them.
- **Speak simply, in their language.** Explain what you are doing and why, briefly.
- The person's names and face data stay in their project folder and their local copies of the
  template files. Never commit or push them anywhere.

## Taking the photos

- Lay each album page flat on **bright green paper** (a sheet of green card or poster paper) that
  shows around all four sides. Loose prints can go on the green paper too, a few at a time, not touching.
- Even light: daylight from a window or two lamps, no flash, no strong shadow of the phone.
- Hold the phone straight above the page, filling the frame with the page and a little green around it.
- Use the phone's best quality (HEIC or JPG are both fine). One photo per page.
- Keep each album's photos in its own folder, in page order.

## Setting up

```bash
git clone https://github.com/Lanch3ros/old-photos-to-video.git
cd old-photos-to-video
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt          # ask first
.venv/bin/pip install -r requirements-faces.txt    # for the face steps; ask first
export ALBUM_PROJECT=~/album-project               # or another folder the person prefers
mkdir -p $ALBUM_PROJECT/camera
```

Copy each album's photos into `$ALBUM_PROJECT/camera/A1`, `A2`, ... (copies, never the originals).
The face steps need the InsightFace `buffalo_l` models in `$ALBUM_PROJECT/_faces/models/buffalo_l/`
(`det_10g.onnx` and `w600k_r50.onnx`); see the README's Install section, and ask before downloading
them. The archive and video steps need macOS (Apple Vision, Finder tags, Spotlight); the video
steps need ffmpeg.

## The steps, in order

1. **Cut out the photos:** `.venv/bin/python split_pages.py $ALBUM_PROJECT/camera $ALBUM_PROJECT/crops --debug`.
   Look at every overlay in `crops/_debug/` (red boxes need a look) and at `crops/_review/`, where
   very faded prints can land by mistake; move real photos back. Show the person the overlays.
2. **Pick the photos:** `.venv/bin/python contact_sheet.py $ALBUM_PROJECT/crops` opens a local page
   where the person tags photos with keys 1-4 (chapters), A, C, X, N. Then `--export` copies the
   chosen ones into `selected/<chapter>/`. If they want everything, you can tag for them, with their OK.
3. **Restore:** `faces/restore.py` and `faces/before_after.py` read `$ALBUM_PROJECT/review-v2.csv`
   (columns `number,chapter,file`, chapter 1-3). For a new project, write it from
   `selected/selected.csv` (one row per chosen photo), then run both and show the before/after sheets.
4. **Faces:** put the finished photos in `$ALBUM_PROJECT/archive/photos/<album>/` (the restored
   copies, or the crops), then run `faces/faces.py`, `faces/archive_faces.py` and
   `faces/archive_groups.py` with the faces environment. Show the person
   `archive/review/face-groups-NN.jpg` and ask who each numbered group is.
5. **Names:** write their answers into their local copy of `faces/group_names.py` (it explains its
   format). The archive scripts run from `$ALBUM_PROJECT/archive/_work/`: copy `archive/*.py` there.
   `faces/archive_names.py` needs `_work/classification.py` (the template) and `_work/dates.json`,
   which `archive/dates.py` makes from `build.json` (the photo list), `transcription.txt` (writing on
   the photos) and `descriptions.txt`; read their headers. Faces it is unsure about go to the review
   page, `faces/archive_review.py`. Then `archive/people.py` writes the names, dates and descriptions
   into the photos and as Finder tags. Show the person how to find someone in Finder or Spotlight.
6. **The full archive (optional):** `archive/geometry.py`, `archive/build.py`, `archive/ocr.py` and
   the rest fix edges, read dates written on the prints and build the whole archive; `archive/apply.py`
   brings everything up to date after the person's reviews.
7. **The video (optional):** follow `docs/animation-flow.md` (animating a few photos with an online
   service, only with the person's OK to upload), `docs/intro.md`, `docs/music.md` and
   `docs/editing.md` (`cut/build_cut.py`, then `cut/verify_cut.py` on every render).

If a script expects a file that the person's project does not have yet, read its header: most
inputs are small CSV, JSON or text files you can create from the person's answers. When something
fails, fix it or explain it simply; don't ask the person to debug.
