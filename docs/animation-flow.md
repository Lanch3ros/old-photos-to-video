# Animar fotos antiguas sin que cambien las caras (Google Flow)

Notas del método que funcionó (13 dic 2026). Los créditos y modelos cambian a menudo: revísalos antes.

## Qué fotos animar
- Solo fotos con caras grandes y nítidas, de 1 a 4 personas. Con caras pequeñas o borrosas, el modelo las inventa.
- Recorta cada foto a 16:9 alrededor de las caras con `crop_16x9.py` (usa la caja del pelo de Apple Vision para no cortar cabezas). Si el recorte queda por debajo de 1280×720, se agranda.
- Fotos que no se pueden pasar a 16:9 sin cortar a alguien (retratos verticales, fechas escritas encima de una cabeza): mejor dejarlas quietas, con Ken Burns.

## Método que conservó las caras
1. Modo **Frames**, con la **misma** imagen 16:9 como primer y último cuadro.
2. Un prompt que pida un movimiento muy suave que vuelva a la pose del principio, cámara fija, sin hablar y sin gente nueva.
3. "Generate videos without sound" activado (cuesta lo mismo).
4. Desactiva "Help improve Flow" antes de subir fotos de la familia.

Plantilla de prompt:

> The people in this old photo come gently to life: they breathe softly, smile a little and glance at each other. Very subtle motion that returns to the starting pose at the end. Static camera. Keep all faces exactly as in the photo, no new people, no talking. Faded warm film look.

## Modelos (dic 2026)
- **Veo 3.1 Lite**: 10 créditos por 8 s, 720p. Se mueve muy poco. Aceptó fotos con bebés y niños.
- **Omni 1.2 Flash**: 24 créditos por 8 s, 720p. Se mueve más (mira abajo, sonríe, vuelve a mirar). Fue el preferido. Rechazó una foto con un bebé (política de menores) y devolvió los créditos.
- Con solo un cuadro inicial (sin el final), en 5 de 7 clips las caras dejaron de parecerse después del primer segundo.

## Descargar y emparejar los clips
- "Download project" arma un ZIP y abre una ventana de guardar del Mac, que tiene que responder una persona.
- Para saber qué clip es de qué foto, se compara el primer cuadro de cada clip con los recortes (correlación ≈1,0 frente a ≤0,55 del siguiente). El modelo se distingue por la duración (Veo 8,000 s, Omni 8,043 s).
- Para elegir, ayuda renderizar con ffmpeg los dos lado a lado (Veo a la izquierda, Omni a la derecha).
