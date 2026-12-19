# old-photos-to-video

**Español** · [English](#english)

Herramientas para convertir fotos tomadas con el celular de álbumes familiares antiguos en un video: recortar cada foto de la página, ordenarlas, restaurarlas con cuidado, saber quién sale en cada una, animar algunas y armar el corte final en Final Cut Pro, con un verificador que comprueba el video antes de entregarlo.

Se hizo para un video sorpresa por los 60 años de casados de unos abuelos (diciembre de 2026): ~760 fotos de 6 álbumes, 54 en el video, 12 animadas y 13 mensajes de la familia. **Aquí no hay ninguna foto, video, voz ni nombre de la familia**: solo el código y las lecciones.

## Las etapas

| Etapa | Archivos | Qué hace |
|---|---|---|
| 1. Recortar | `split_pages.py` | Corta cada foto de las tomas de páginas del álbum sobre papel verde: perspectiva, recorte y orientación por caras. |
| 2. Elegir | `contact_sheet.py`, `caras/picks_v2.py`, `caras/revision_v2.py` | Hoja de contactos local con atajos de teclado y hojas numeradas para que la familia revise. |
| 3. Caras | `caras/faces.py`, `match.py`, `refs.py`, `archivo_grupos.py`, `archivo_nombres.py`, `archivo_revision.py` | Reconocimiento facial local (InsightFace + onnxruntime, sin red): referencias, grupos, nombres y una página de revisión. |
| 4. Restaurar | `caras/recut.py`, `caras/restore.py`, `caras/antes_despues.py` | Restauración suave y global: balance de blancos, quitar dominantes de color, reducir ruido. Nada generativo y sin tocar caras. |
| 5. Archivo | `archivo/` | Archivo familiar buscable: bordes, fechas leídas de lo escrito en las fotos (OCR de Apple Vision), descripciones, y nombres en XMP/IPTC y etiquetas de Finder (Spotlight los encuentra). |
| 6. Animar | `crop_16x9.py`, `selection_sheet.py`, `docs/animacion-flow.md` | Recortes 16:9 alrededor de las caras para Google Flow, y el método que conservó las caras. |
| 7. Intro | `intro/` | Título animado y la secuencia de la intro con ffmpeg. |
| 8. Corte | `corte/armar_corte.py`, `rotulos.py`, `render_fotos.py`, `transcribir.py`, `voz.py` | Un JSON define todo el video; el script recorta los mensajes, iguala el volumen, genera los rótulos y escribe el FCPXML para Final Cut. |
| 9. Verificar | `corte/verificar_corte.py`, `corte/vista_previa.py` | Mide en el video renderizado dónde están de verdad la imagen, los rótulos, las voces y la música, y que no suene nada de más. |
| 10. Exportar | `corte/render_final.py`, `corte/exportar_final.py` | Máster casi sin pérdida y copias para el TV y para WhatsApp, con las disolvencias del FCPXML. |

Las notas del proceso, con errores, tiempos y costos, están en [`docs/`](docs/).

## Cómo se organiza un proyecto
Los scripts esperan una carpeta de proyecto fuera del repo (por defecto `~/album-proyecto`, o la que diga la variable `ALBUM_PROYECTO`):

```
album-proyecto/
  camera/A1, A2, ...     tomas originales (solo lectura)
  crops/                 salida de split_pages.py
  _faces/                datos de caras (nunca en el repo)
  archivo/fotos/         archivo familiar; archivo/_trabajo/ los JSON y CSV de trabajo
  seleccion-final/       fotos elegidas
  videos familia/        mensajes
  musica/
  corte/                 corte.json, medios y FCPXML
```

Los datos de cada familia (nombres, referencias de caras, decisiones tomadas a ojo) van en `caras/nombres_grupos.py`, `caras/refs.py` y `archivo/clasificacion.py`. En el repo son **plantillas** con datos de ejemplo. Hay ejemplos de los JSON en [`ejemplos/`](ejemplos/).

## Instalación

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt            # recorte, selección, archivo
.venv/bin/pip install -r requirements-caras.txt      # reconocimiento facial (venv aparte si prefieres)
brew install ffmpeg uv                               # corte y exportación
```

El modelo InsightFace `buffalo_l` se descarga a mano en `_faces/models/buffalo_l/`; los scripts no usan la red. Para transcribir: `uv run --offline --python 3.12 --with faster-whisper python -I corte/transcribir.py <video>`.

## Privacidad
- Todo corre en el equipo; nada se sube y no hay llamadas de red.
- Las tomas originales solo se abren para leer.
- Fotos, videos, audio, datos de caras, CSV y JSON con datos personales nunca entran al repo (ver `.gitignore`).
- Si subes fotos a un servicio de IA, lee antes sus condiciones: varios entrenan con lo que subes (ver `docs/process-log.md`).

## Licencia
MIT, ver [`LICENSE`](LICENSE).

---

<a name="english"></a>
# English

Tools for turning phone photos of old family albums into a video: cut each print out of the page, sort them, restore them gently, find out who is in each one, animate a few, and build the final cut for Final Cut Pro, with a checker that measures the rendered video before it is delivered.

Built for a surprise video for grandparents' 60th wedding anniversary (December 2026): ~760 prints from 6 albums, 54 in the video, 12 animated, and 13 video messages from the family. **No family photos, videos, voices or names are in this repository**: only the code and the lessons.

## Stages

| Stage | Files | What it does |
|---|---|---|
| 1. Split | `split_pages.py` | Cuts every print out of album-page shots taken on green paper: perspective, trimming, face-based orientation. |
| 2. Pick | `contact_sheet.py`, `caras/picks_v2.py`, `caras/revision_v2.py` | Local contact sheet with keyboard shortcuts, and numbered sheets for the family to check. |
| 3. Faces | `caras/` | Local face recognition (InsightFace + onnxruntime, no network): references, groups, names and a review page. |
| 4. Restore | `caras/recut.py`, `caras/restore.py` | Gentle, global restoration only: white balance, colour-cast removal, noise reduction. Nothing generative, faces untouched. |
| 5. Archive | `archivo/` | Searchable family archive: edges, dates read from the writing on the prints (Apple Vision OCR), descriptions, and names in XMP/IPTC and Finder tags (found by Spotlight). |
| 6. Animate | `crop_16x9.py`, `selection_sheet.py`, `docs/animacion-flow.md` | 16:9 crops around the faces for Google Flow, and the method that kept the faces. |
| 7. Intro | `intro/` | Animated title and the intro sequence with ffmpeg. |
| 8. Cut | `corte/armar_corte.py` and friends | One JSON file defines the whole video; the script trims the messages, evens the loudness, renders the titles and writes the FCPXML. |
| 9. Verify | `corte/verificar_corte.py` | Measures where the picture, titles, voices and music really are in the rendered video, and that nothing extra sounds. |
| 10. Export | `corte/render_final.py`, `corte/exportar_final.py` | Near-lossless master plus TV and WhatsApp copies, with the FCPXML's dissolves. |

Comments and the family-facing pages are in Spanish; the process log (`docs/process-log.md`) is in English.

## Project layout
The scripts work on a project folder outside the repo (`~/album-proyecto` by default, or `$ALBUM_PROYECTO`); see the tree above. Family data (names, face references, decisions made by eye) lives in `caras/nombres_grupos.py`, `caras/refs.py` and `archivo/clasificacion.py`, which are **templates** here. Example JSON files are in [`ejemplos/`](ejemplos/).

## Tools in detail

### split_pages.py

Takes photos of album pages (dark paper with prints glued on, or light
magnetic-album pages) or of a few loose prints, shot on a bright green
background, and cuts out every print: perspective-corrected, trimmed,
turned upright, saved as JPG.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python split_pages.py ~/path/to/camera ~/path/to/crops --debug
```

`IN_DIR` holds one subfolder per album (`A1/`, `A2/`, ...) with the HEIC or
JPG shots. Everything is written to `OUT_DIR`:

| Output | What it is |
| --- | --- |
| `{album}-{page:03d}-{n}.jpg` | one print; `album` is the subfolder name, `page` the shot's order by capture time, `n` the print's place on the page (rows, then left to right) |
| `_review/` | crops that look like blank white paper, e.g. a handwritten album separator sheet |
| `manifest.csv` | one row per crop: file, source shot, album, page, n, width, height, rotation, flags |
| `summary.txt` | the summary printed at the end of a run |
| `_debug/` | with `--debug`: one small overlay per shot showing what was found |

Crops are JPEG quality 95, converted to sRGB, with no EXIF, GPS or ICC data.
Running again into the same `OUT_DIR` first deletes the crops listed in the
old manifest.

#### Flags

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

In the overlays, green boxes are fine, red boxes carry a flag, orange boxes
were rejected (too small or not print-shaped). The dot marks the corner that
becomes the top left of the crop before rotation.

#### How it works

1. Each shot is read at full resolution (EXIF orientation applied) and a
   2000 px copy is used for detection.
2. The green paper is keyed out by colour direction in Lab, so shadows on
   it still count as green. The table or a shadow along the image border
   is keyed out by its own colour. Anything that is mostly one solid block
   of green (the sheet showing beside an open album) is not a print.
3. What's left is either an album page or a loose item. The page paper is
   found by a flood fill that follows the paper's slow brightness drift
   (lamp falloff, sheen) but stops at any edge; whatever it can't reach is
   a print, and holes inside prints are filled so dark areas don't split
   them. The fill starts from:
   - the darker side of the page's outline, for black or charcoal paper;
   - the outline's light tone, for a light sheet lying on the green;
   - flat, light, ribbed areas anywhere on the page, for a magnetic album
     lying open on the table (its outline is cover and shadow). The ribs
     are flattened by a grey closing first. Here the prints' white
     borders count as paper, so those crops hold the picture without its
     border.

   A letter or document (light, no ribs) is kept whole as one item.
4. Prints that touch are cut apart along straight lines that run over
   visible paper, a dark gap between them, or a sharp edge between two
   prints. On a dark page the gap must be as dark as the paper, so a wire
   or a crane boom inside a picture doesn't count; a gap wider than a
   hairline (up to about 1% of the shot) only counts if the cut also
   crosses a stretch of paper, as prints that touch leave a notch of page
   showing while a dark band inside a picture, or a tear, doesn't. A cut
   that would leave a thin strip needs paper along half its length. Each
   side of a cut can hold several prints, and each is kept. Thin
   attachments (a crease, a strip of tape) are trimmed off a print.
5. Each print's four edges are fitted with RANSAC, which ignores torn
   corners and scraps of paper; the corners are mapped back to the full
   image, which is warped to a rectangle and trimmed by 0.5%.
6. Each crop is tried at 0/90/180/270 degrees with a local face detector
   (Apple Vision on macOS, OpenCV's Haar cascade elsewhere) and kept in the
   orientation with the most upright faces.

Shots are processed in parallel on all CPU cores.

#### Limitations

- Open magnetic albums are the hardest case: white or textured areas of a
  picture can be taken for paper, which bites into the crop or splits it.
  Those crops are usually flagged `irregular`; check the shot's overlay.
- Prints that touch with no gap and no visible seam, or that lie partly
  on top of each other, stay together; such crops are usually flagged
  `large`, `strip` or `irregular`.
- Objects such as cameras, and wrappers or other memorabilia, aren't
  prints: they may be cropped roughly, or not at all.


## Privacy
- Everything runs locally; nothing is uploaded and no network calls are made.
- Original shots are only ever opened for reading.
- Photos, videos, audio, face data, and CSV or JSON files with personal data never belong in this repository (see `.gitignore`).

## License
MIT, see [`LICENSE`](LICENSE).
