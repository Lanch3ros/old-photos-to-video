# Music

- Buy the songs (for example on the iTunes Store, from the Music app). Streaming tracks cannot be imported into an editor.
- One song per part of the video works well: one for the intro and the closing ("their song"), another for the courtship and the wedding, and a livelier one for the children growing up, which changes the pace before the messages.
- **No music under the messages**: what matters is that every voice is understood.
- On macOS the terminal has no permission to read `~/Music/Music`. To get a bought song out: in Finder, duplicate the file and drag the copy into the project folder.

## In `cut.json`
Each song is an entry of `music` (see `examples/cut.example.json`):

| Key | What it is |
|---|---|
| `file` | path relative to `root` |
| `from` | second of the song where it starts (−1: so that it ends at `music_end`) |
| `start`, `end` | anchors in the cut: `intro`, `sec1`, `sec2`, `messages`, `closing`, `end` |
| `start_trim`, `end_trim` | seconds each anchor is moved |
| `fi`, `fo` | fade in and fade out, in seconds |

All the music is brought to −18 LUFS, a little below the voices (−16 LUFS).
