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

