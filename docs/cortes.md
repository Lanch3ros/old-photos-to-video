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
