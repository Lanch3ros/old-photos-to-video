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
