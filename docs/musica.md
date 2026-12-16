# Música

- Compra las canciones (por ejemplo en iTunes Store, desde la app Música). Las de streaming no se pueden importar a un editor.
- Una canción por parte del video funciona bien: una para la intro y el cierre ("la canción de ellos"), otra para el noviazgo y la boda, y una más alegre para los hijos creciendo, que cambia el ritmo antes de los mensajes.
- **Sin música debajo de los mensajes**: lo importante es que se entienda cada voz.
- En macOS la terminal no tiene permiso para leer `~/Music/Music`. Para sacar una canción comprada: en Finder, duplica el archivo y arrastra la copia a la carpeta del proyecto.

## En `corte.json`
Cada canción es una entrada de `musica` (ver `ejemplos/corte.ejemplo.json`):

| Clave | Qué es |
|---|---|
| `archivo` | ruta relativa a `root` |
| `desde` | segundo de la canción donde empieza (−1: que termine en `fin_musica`) |
| `inicio`, `fin` | anclas del corte: `intro`, `sec1`, `sec2`, `conamor`, `cierre`, `fin` |
| `ajuste_inicio`, `ajuste_fin` | segundos que se corre cada ancla |
| `fi`, `fo` | fundido de entrada y de salida, en segundos |

Toda la música se iguala a −18 LUFS, un poco por debajo de las voces (−16 LUFS).
