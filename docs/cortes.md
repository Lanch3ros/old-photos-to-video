# Del corte al video final

`corte/corte.json` define el video: secciones de fotos, duraciones, mensajes de la familia y música. A partir de él:

```bash
python3 corte/armar_corte.py corte/corte.json      # medios de cada tramo + rótulos + FCPXML (DTD 1.11)
python3 corte/vista_previa.py <corte>              # MP4 de revisión 720p
uv run --offline --with numpy python -I corte/verificar_corte.py <video> <fcpxml>
```

El FCPXML se importa en Final Cut Pro (Archivo > Importar > XML). Cada corte va en su propio evento y con su carpeta de medios (`medios`), para no tocar los cortes ya importados.

## Primer y segundo corte (15 dic)
- Fotos con Ken Burns ya renderizadas (`render_fotos.py`), alternando el movimiento para que no se sienta mecánico.
- Mensajes a 1080p30, con el volumen igualado; los verticales van sobre un fondo desenfocado de sí mismos.
- Rótulos (`rotulos.py`): solo el nombre de quien habla. Se pidió quitar "hijo", "nieto", etc.
- Que no se corte el final de lo que dice cada persona: 0,4 s antes y 1 s después de cada fragmento, sin pisar la frase siguiente.
- Fragmentos que empiezan o terminan justo en el borde de la grabación: se rellenan con el cuadro congelado, para que las disolvencias tengan margen. Si no, Final Cut da advertencias en esas transiciones.
- La vista previa arma la imagen con el número exacto de cuadros y coloca el sonido muestra por muestra. La primera versión desfasaba la música y las voces.
- Con una sola cadena de overlays de ffmpeg se perdían 12 de 16 rótulos: ahora cada rótulo se pega dentro de su tramo.

## Cuarto corte (16 dic): el sonido y las voces completas
- **`alimiter` de ffmpeg trae `level` activado por defecto**: sube todo hasta que el techo queda en 0 dBFS (las voces quedaban +0,45 dB, la música +1 dB y el AAC pasaba de 1,0). Ahora va con `level=disabled`, techo −1 dBFS y remuestreo antes del limitador.
- El volumen se iguala **por tramo** a −16 LUFS, medido después del limitador. Por grabación había saltos de más de 5 LU dentro de un mismo mensaje.
- Si una grabación se acaba demasiado pronto después de la última palabra para que la disolvencia que sigue empiece después de ella, se congela el último cuadro (con silencio) hasta 1 s después de la palabra. Caso real: alguien terminaba con "te amo" y la disolvencia apagaba el "amo".
- Transcripción local con faster-whisper (`transcribir.py`) y detector de voz Silero (`voz.py`), los dos sin internet.
- Cada archivo de medios guarda en un `.json` con qué límites se hizo, y se rehace solo si cambian.

### El verificador (`verificar_corte.py`)
Antes de entregar cualquier video se corre el verificador. Solo se entrega si dice TODO BIEN. Revisa, con su propio lector del FCPXML (independiente del que lo arma):
- **imagen**: cada tramo está donde el FCPXML dice (correlación de cuadros);
- **rótulos**: el cuadro se parece mucho más a "con rótulo" que a "sin rótulo";
- **sonido**: dónde suena de verdad cada mensaje y cada canción (correlación de la forma de onda);
- **nada de más**: sin música debajo de una voz, sin canciones cortadas, silencio donde no hay nada;
- **VOCES COMPLETAS**: nadie está hablando donde empieza o termina un mensaje, ni dentro de su disolvencia;
- continuidad del audio y volumen de la música frente a las voces.

Se probó contra copias dañadas a propósito y las detecta. La primera vez que se corrió, encontró cuatro finales cortados que nadie había notado.

## Quinto y sexto corte (17 dic): mensajes completos
- Se pidió **todos los mensajes completos**, sin importar la duración. En `corte.json` cada mensaje lleva `"completo": true` en vez de `segs`, y se usa la grabación entera, del primer al último cuadro.
- Solo cuando alguien habla a menos de 0,5 s del borde (0,75 s antes del cierre) se congela el primer o el último cuadro, con silencio, fuera de la grabación.
- El largo de cada tramo se redondea hacia arriba a cuadros enteros: antes se perdía una fracción de cuadro al final.
- Nueva revisión **GRABACIONES COMPLETAS**: la línea cubre toda la grabación, y el sonido de la grabación original coincide con el del video en tramos de 2 s.

## Exportar sin el menú Compartir
`render_final.py` arma un máster 1080p casi sin pérdida con las mismas disolvencias del FCPXML, y `exportar_final.py` saca dos copias:
- **TV**: H.264 High@4.1 1080p30 a ~9 Mbps, AAC 256k, BT.709.
- **WhatsApp**: 720p con la tasa calculada para quedar por debajo de ~100 MB.

Si prefieres exportar desde Final Cut (ProRes 422), `exportar_final.py` también funciona con ese máster. Después se verifica con `verificar_corte.py <video> <fcpxml> --final`.

### Lecciones
1. **Tres codificaciones de color**: fotos en rango completo BT.601, clips de IA en rango limitado BT.601, videos del celular en rango limitado BT.709. Si se juntan tal cual, ffmpeg lee bien cada tramo, pero un TV usa la codificación del comienzo para todo el archivo. Todo se convierte a BT.709 limitado pasando por RGB de 16 bits (error de 0,1–0,2 de 255).
2. En el ffmpeg usado, el `N` del filtro `blend` empieza en 1 y no en 0, y eso adelantaba un cuadro cada disolvencia. `render_final.py` lo mide al arrancar.
3. `setparams` e `in_range` no cambian cómo ffmpeg lee un cuadro de rango completo. Por eso el verificador convierte él mismo de YUV a RGB con la codificación que declara el archivo, como hace un TV.

Revisiones nuevas del verificador: **COLOR** (una sola codificación en todo el archivo, y cada clip con los colores de su original, máximo 4 de 255) y **DISOLVENCIAS** (con `--final`: el cuadro del medio de cada transición es la mezcla esperada). Se probaron con casos que deben fallar: una vista previa con cortes secos falla todas las disolvencias.
