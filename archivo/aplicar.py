#!/usr/bin/env python3
"""aplicar.py : after the user's reviews, bring the whole archive up to date with one command.

  1. face names: _faces/archivo_nombres.py reads the answers of the face review page
     (_faces/archivo/revision-caras.csv);
  2. colour: the faded photos whose version was chosen on the colour page (colores-elegidos.csv) and is not
     the one they were built with are built again (construir.py);
  3. dates, texts and people written into every photo that changed (fechas.py --escribir, which runs
     personas.py: XMP / IPTC / EXIF, Finder tags, personas.csv);
  4. Spotlight: each rewritten file is imported again (mdimport -i), then every name is looked up by
     keyword and by Finder tag and compared with personas.csv.
Everything runs on this Mac; nothing is sent anywhere.

    .venv/bin/python aplicar.py          # all of it
    .venv/bin/python aplicar.py --solo-comprobar
"""
import csv
import json
import os
import subprocess
import sys
import unicodedata
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FACES = Path(os.path.expanduser(os.environ.get("ALBUM_PROYECTO", "~/album-proyecto") + "/_faces"))
sys.path.insert(0, str(HERE))


def run(cmd, cwd):
    print("$", " ".join(str(c) for c in cmd), flush=True)
    p = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True)
    out = (p.stdout + p.stderr).strip().splitlines()
    for line in out[-8:]:
        print("   ", line)
    if p.returncode:
        sys.exit(f"failed ({p.returncode}): {cmd[1]}")
    return out


def a_reconstruir():
    """Faded photos whose chosen colour version is not the one in construccion.json."""
    import clasificacion as K
    import colores
    elegido = colores.elegidos()
    rows = {r["file"]: r for r in json.load(open(HERE / "construccion.json"))}
    return sorted(n for n in K.DESVAIDA if n in rows and elegido.get(n) != rows[n].get("color"))


def spotlight():
    """Every name in personas.csv, found by Spotlight by keyword and by Finder tag, same counts."""
    fotos = str(ROOT / "fotos")
    want = Counter()
    for r in csv.DictReader(open(ROOT / "personas.csv", encoding="utf-8")):
        for p in r["personas (de izquierda a derecha)"].split(";"):
            if p.strip():
                want[unicodedata.normalize("NFC", p.strip())] += 1
    bad = []
    for name, n in sorted(want.items()):
        got = [len([x for x in subprocess.run(["mdfind", "-onlyin", fotos, f'{attr} == "{name}"'],
                                              capture_output=True, text=True).stdout.splitlines() if x])
               for attr in ("kMDItemKeywords", "kMDItemUserTags")]
        if got != [n, n]:
            bad.append((name, n, got))
    print(f"Spotlight: {len(want)} people; " + ("every name found in all its photos, by keyword and by tag"
                                                if not bad else f"{len(bad)} names differ:"))
    for name, n, got in bad:
        print(f"    {name}: {n} photos in personas.csv, Spotlight keyword {got[0]}, tag {got[1]}")
    return not bad


def main():
    if "--solo-comprobar" not in sys.argv:
        run([FACES / "venv" / "bin" / "python", "archivo_nombres.py"], FACES)
        names = a_reconstruir()
        if names:
            run([sys.executable, "construir.py", *names], HERE)
        else:
            print("colour: nothing new chosen")
        run([sys.executable, "fechas.py", "--escribir"], HERE)
        files = [f for f in (HERE / "personas-reescritas.txt").read_text().splitlines() if f.strip()]
        for f in files:
            subprocess.run(["mdimport", "-i", f], capture_output=True)
        print(f"Spotlight: {len(files)} files imported again")
    ok = spotlight()
    pend = list(csv.DictReader(open(ROOT / "pendientes.csv", encoding="utf-8")))
    print(f"pendientes.csv: {len(pend)} photos still with a note")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
