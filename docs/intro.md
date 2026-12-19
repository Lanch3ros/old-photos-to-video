# La intro (≈30 s)

Guion que se usó: un álbum que se abre, la foto de boda tal como está hoy, la misma foto restaurada, la foto que cobra vida y el título encima.

| Tiempo | Imagen | Cómo |
|---|---|---|
| 0:00–0:08 | Un álbum antiguo sobre una mesa; unas manos lo abren despacio (sin caras) | Flow, texto a video |
| 0:06–0:11 | Fundido a la foto de boda **como está hoy**, acercamiento lento | ffmpeg |
| 0:10–0:14 | Fundido a la foto **restaurada** | ffmpeg |
| 0:13–0:21 | La foto restaurada se anima (Frames, misma foto al principio y al final) | Flow |
| 0:17–0:28 | La imagen se oscurece un poco y aparece el título | `title_card.py` |

## Archivos
- `intro/title_card.py <carpeta> bg|alpha "Nombre & Nombre" "DD · MM · AAAA — DD · MM · AAAA"` genera los cuadros del título (PNG). Con `alpha` salen transparentes, para pasarlos a ProRes 4444 y ponerlos encima en Final Cut. Necesita las fuentes Great Vibes y Cormorant Garamond en `/tmp/fonts/`.
- `intro/build_intro.sh album.mp4 boda_original.jpg boda_restaurada.jpg boda_animada.mp4 titulo.mov salida.mp4` arma la intro completa (1920×1080, 30 fps, sin audio).

## Prompt del álbum (Flow → Video, 16:9, 8 s, sin sonido)
> Close-up of a worn brown leather photo album resting on an old wooden table, warm late-afternoon window light, dust floating in the light. A pair of young hands slowly open the cover, revealing a cream-colored page with old photo corners. Only hands visible, no faces. Very slow camera push-in, shallow depth of field, soft film grain, nostalgic warm tones, cinematic.

Se probó también una versión con manos de ancianos y se descartó.

## Prompt de la foto de boda (Flow → Frames, Omni)
> The bride and groom in this 1960s wedding photo come gently to life: they breathe softly, she smiles a little more and glances toward him, he smiles; her veil moves slightly in a light breeze. Very subtle motion that returns to the starting pose at the end. Static camera. Keep both faces exactly as in the photo, no new people, no talking. Faded warm color film look.
