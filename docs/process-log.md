# Process log

What happened while making a 60th-anniversary video from old family albums: mistakes, surprises, time per step, costs, and prompts that worked. No family photos or names are in this repository.

## 2026-12-01: setup
**Starting point:**
- 6 albums (~600 photos). Most are glued to the pages with no plastic film; some are loose.
- Equipment: iPhone 15 and a MacBook Pro M5.
- Video: 7 min, shown on a TV and shared on WhatsApp. Messages from 13 relatives. Budget ≤ US$20.

**Tool findings (checked Dec 1, 2026):**
- **Which tools accept these photos:**
  - Google Veo (Gemini app and Flow) refuses image-to-video for photos that contain children; the API only allows adults for image-to-video. (Did not hold on Dec 13 in Flow's Frames mode, see below.)
  - Adobe Firefly video blocks children in most models.
  - Seedance 2.x (BytePlus, Dreamina, Lumina) rejects real human faces in uploads.
  - OpenAI shut down Sora on Apr 26, 2026.
  - → **Key lesson for the repo:** route each photo by its content. Adults only → Veo/Flow. Children in the photo → Kling, or a local model.
- **Kling:** its terms reserve the right to train on your inputs; you can opt out by emailing support@kling.ai. Free outputs are watermarked. Standard costs about US$7–10/month for 660 credits.
- **Flow:** 50 free credits/day (Veo 3.1 Lite costs 10 per clip, Fast costs 20). Veo 3.1 Fast and Quality are retired from Flow on Dec 5, 2026. Turning off "Help improve Flow" keeps your data from being used for quality and product improvement.
- **Gemini app:** with Keep Activity on, uploads can be used for training and reviewed by people. It sometimes refuses old photos as "sensitive".
- **MyHeritage LiveMemory:** says it won't train on your photos and adds an "AI" watermark. A few free uses; Photo plan ≈ US$50/yr.
- **Other photo-animation sites:** photoforvideo.com deletes files after 7 days but names no company or model. Memori and Reliv.ee publish no pricing or privacy information on their landing pages.
- **CapCut:** its June 2025 terms grant a broad, perpetual license over uploaded content, including likeness. Avoid it for family photos.
- **Apple Creator Studio** (Final Cut Pro + Pixelmator Pro) has a 1-month free trial and costs $2.99/mo for students.
- **WhatsApp:** a normal video send is limited to ~100 MB at 720p; documents can be up to 2 GB.

**Decisions:**
- Photograph whole pages, then split them into photos with a script.
- About 60 photos in the video, ~15 of them animated.
- Family messages due Sat, Dec 5.

## 2026-12-03: capture setup works
- Steps 1–2 done: family messages sent, camera set to 48 MP HEIF Max.
- Two days behind the original schedule. Digitizing moved to Thu Dec 3; editing compressed to Sun–Mon.
- **Capture method that works:**
  - Take the pages out of the post-bound album so they lie flat.
  - Shoot each page from above on bright green paper, in indirect daylight.
  - Result: even light, no glare on glossy or textured prints, no keystone distortion.
- **Green paper works as a chroma key.** A quick 15-line OpenCV test (mask out the green, keep regions brighter than the black page) found almost every print on 12 test shots. Misses:
  - photos with large dark areas inside (they split into pieces);
  - a badly damaged composite.
  The real script needs hole filling and page-then-prints logic.
- No green color cast on the print borders. The warm tint measured there comes from aged paper.
- Sideways and upside-down prints are common; contact strips hold 3 frames in mixed orientations. The script should auto-rotate with face detection.
- **Gotcha for the repo:** images uploaded to the chat arrive downscaled (~5 MP, 2576×1932) with camera EXIF removed. For any full-resolution check, share the originals through folder access, not chat uploads.
- Loose prints shot one per frame waste time, and each print fills only ~1/3 of the frame. Better: 3–6 prints per shot with gaps, plus a dedicated close-up for the hero photos.
- Dates printed on items (e.g., a "Bachilleres 1961" class composite) are useful anchors for ordering the timeline.

**PhotoScan vs. camera: decided without a test.**
- Went with the camera.
- PhotoScan's main strength is glare removal, and these shots had no glare. It also needs 4 captures per photo, while the camera takes one shot per page.
- 48 MP confirmed on the Mac: HEIC 8064×6048, ~4.9 MB per page.
- **Folder layout:** `<project>/camera/` holds one subfolder per album plus loose photos. `closeup/` is for close-ups.
- **Separators:** photograph a sheet reading "Álbum N" before each album. Use it to sort the shots into folders, then delete it (otherwise the script crops it as a print).
- **Close-ups after selection, not before:** only for chosen photos whose crop is under ~1,200 px on its short side. Avoids guessing which photos matter. (Later skipped, see Dec 6.)
- Back up `camera/` to a second place once all albums are shot; it's the family archive.

## 2026-12-03 → 06: split, selection, date fix
- **Split script (Dec 3):** Claude Code built `split_pages.py` (pillow-heif, OpenCV, Apple Vision for face-based auto-rotation). It processed 216 shots into 761 prints in 159 s on all cores.
  - Building and reviewing took Claude Code over an hour. It checked every overlay and fixed these failure modes:
    - On charcoal pages, narrow dark gaps between prints merged several prints into one crop. The fix was a wider gap detector, limited to dark pages, plus a "visible paper along the cut" rule so it doesn't cut through shadows inside a photo.
    - A bug silently dropped a print when a cut left two pieces on one side.
    - Torn binder holes, and the green sheet lying next to open albums, came out as crops.
  - Still imperfect: overlapping prints, spiral albums, scraps of table.
  - The manifest flags (large, overlap, strip, edge, irregular, no_faces) let you fix only the crops you end up using.
- **Contact sheet (Dec 4):** a local tagging page with keyboard shortcuts, tags.csv, and an export that never overwrites copies edited by hand. Tested on a scratch copy first.
- **Hand-picking 60 of 761 felt like too much,** so Claude Code picked them. It looked at montages of ~20 thumbnails and took ~17 min to pick 49, going by dated captions and album order, not faces. The albums mostly stop around 1982, so the grandchildren chapter is thin.
- **Checking the picks caught errors:**
  - a couple already ruled out earlier got picked;
  - a first-birthday card for a girl whose surnames don't include the family's;
  - four more non-family photos, identified by the user (young men and women in the oldest album, and a great-aunt's husband).
  - → **Key lesson for the repo:** the AI picker can't know who's who. Dated captions are strong evidence, but someone who knows the family must check a numbered sheet. Then run a local face-recognition pass with references from several decades (family group photos plus the wedding couple) and not-family references. Babies and tiny faces still need context.
- **Date fix:** the wedding prints say "Dic. 18 de 1.966" (Claude Code read 17; the user had assumed Dec 10). Dec 18 was confirmed, and the gathering moved to Fri Dec 18, which gave 8 extra days. **Lesson:** read the date off the wedding prints on day 1 and confirm the gathering date.
- **Close-ups skipped:** Flow's Veo 3.1 Lite outputs 720p, and crops of ≥ ~1,000 px are enough for a 1080p TV.
- **Flow after Dec 5:** Veo 3.1 Lite costs 10 credits per 4/6/8 s clip (720p, free 1080p upscale on the Plus plan). Omni Flash 1.2 costs 3 credits/s at 720p.
- **Wedding photo:** a faded color print with white blotches across the bride's face. Restore it before animating, or the damage moves.

## 2026-12-07 → 13: animation, round 2
- **Round 1 (first Flow account, Dec 7–8):** Veo 3.1 Fast with only a start frame. In 5 of 7 clips the faces stopped looking like them after the first second; the user kept 2. A Kling 720p test with the same photo as first and last frame kept the faces. Paying for Kling was put off.
- **Archive (Dec 9–12):** Claude Code turned all crops into a searchable archive: dates, descriptions and people written to XMP/IPTC and Finder tags, from a local face-recognition pass plus the family's handwritten corrections. 544 of 703 photos got names. Faded color prints got the strongest of three color-restoration levels after the user compared them.
- **Re-selection with names (Dec 12–13):** once it knew who was who, Claude Code re-picked 54 photos in four sections (a 1942 baby portrait of the groom; courtship and wedding; the four children growing up; later years, ending on the only photo with a grandchild) and 12 to animate, preferring large, sharp faces. It cropped each to 16:9 around the faces (using Apple Vision's hair box so heads aren't cut), upscaling to 1280×720 when smaller.
  - **Lesson:** the section plan has to follow what the albums actually hold. There was no grandchildren chapter to fill, so it became "later years".
- **Flow, second account (Dec 13):** PRO plan, 1,050 credits. Only two video models: Veo 3.1 Lite (10 credits per 8 s, 720p) and Omni 1.2 Flash (24 credits per 8 s, 720p). New: Nano Banana 3 for images, and "Characters" (consistent AI characters for new scenes; it does not animate a real photo).
- **Method that kept the faces:** Frames mode with the *same* 16:9 crop as first and last frame, and a prompt asking for very subtle motion that ends in the starting pose, a static camera, "keep all faces exactly as in the photo", no talking, no new people. "Generate videos without sound" on (same cost).
  - Veo Lite barely moves; Omni moves more (looks down, smiles, looks back up). The user preferred Omni.
  - All 12 Veo Lite clips went through, including photos with babies and children. Omni refused one photo with a baby (policy on minors) and refunded the credits; it accepted others with children.
- **Downloading:** "Download project" builds a ZIP and opens a save dialog the agent can't see; the user saved and unzipped it. Clips were matched to photos by correlating each clip's first frame with the crops (≈1.0 vs ≤0.55 for the next best), and to models by duration (Veo 8.000 s, Omni 8.043 s). ffmpeg rendered side-by-side comparison clips (Veo left, Omni right) for review.
- **UI automation notes (built-in browser):** in Flow's frame picker, type the file name in the search box; clicking a filtered result adds it right away. The composer moves after a frame is added, so find buttons by their accessible name, not by fixed coordinates.

## 2026-12-14 → 17: intro, cut and final export
- **Intro (Dec 14):** an AI clip of young hands opening an album, then the wedding photo as it is today, the restored photo, the animated photo and the title. Built with ffmpeg (`intro/build_intro.sh`); the title is rendered frame by frame with Pillow (`intro/title_card.py`). A version with elderly hands was rejected.
- **First cut (Dec 15):** a script builds the whole timeline as FCPXML for Final Cut Pro from one JSON file, so every new cut is a re-run, not an afternoon of dragging clips. Thirteen family messages, transcribed locally with Whisper.
- **The family asked for every message complete (Dec 17).** Duration stopped mattering: the video grew from ~7 to ~17 minutes.
- **Verifying before delivering:** a separate script reads the FCPXML on its own and measures where the picture, titles, voices and music really are in the rendered video. It caught cut-off last words, a song sounding under a voice, and a colour-encoding mix that a TV would show wrong. See `docs/editing.md`.
- **Final Cut's Share menu could not be automated,** so the final file is rendered with ffmpeg, with the same dissolves as the FCPXML.
- **Backups:** nothing was backed up until the video was finished (no Time Machine, Desktop not synced to iCloud); the albums and videos went to Google Drive and iCloud Drive afterwards. **Lesson:** copy the shots and the family's videos to a second place the day they arrive.
## Mistakes / surprises
- Lost 2 days between setup and the start of digitizing. Start digitizing the same day you send the family messages.
- Chat uploads are compressed (see the 2026-12-03 entry).
- Assumed the gathering was on a different day than the anniversary. That gave a wrong date for the title and a deadline 8 days too early.
- The AI picker selected photos of people outside the family (see Dec 6).
- Animated before the archive knew who was who; all clips were redone after the re-selection.

## Time per step
- Split script: over 1 h of Claude Code work (build plus overlay review); 159 s to run on 216 shots.
- Automatic selection: ~17 min (Claude Code), plus the user's check of 3 numbered sheets.
- 23 Flow clips (12 Veo Lite + 11 Omni) set up and generated through the built-in browser: ~1 h of agent time.

## Costs
- No money spent as of Dec 13. Flow runs on Google plans the family already had (Plus on the first account, PRO on the second: ~384 of 1,050 credits used on Dec 13). Final Cut Pro and Pixelmator Pro run on the Creator Studio trial. Kling was not bought.
- Dec 16: three songs from the iTunes Store, about US$2.50 in total. That was the only money spent.
