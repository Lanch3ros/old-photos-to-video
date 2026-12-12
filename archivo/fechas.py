"""fechas.py : date, description, title and keywords of every archive photo, from the writing on it.

Inputs, both made by eye: transcripcion.txt (the writing on the photos) and descripciones.txt
(documents and objects). A photo with no date on it gets one from its place in the album: the
nearest dated photos before and after it in the same album; its description says so. A lab stamp
only tells when the film was developed, so it is used when the album order gives nothing better.
Notes of mine inside the transcriptions go between [square brackets] in the descriptions.

    python fechas.py              # writes _trabajo/fechas.json and archivo/fechas-y-textos.csv
    python fechas.py --escribir   # and writes the whole record into the JPEGs (via personas.py, so the
                                  # people in each photo are written again too, never lost)
"""
import csv
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

import clasificacion as K

HERE = Path(os.path.dirname(os.path.abspath(__file__)))
ARCHIVO = HERE.parent
FOTOS = ARCHIVO / "fotos"
MES = {"ENE": 1, "FEB": 2, "MAR": 3, "ABR": 4, "MAY": 5, "JUN": 6, "JUL": 7, "AGO": 8, "SEP": 9,
       "OCT": 10, "NOV": 11, "DIC": 12}
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
         "octubre", "noviembre", "diciembre"]
NOTA = re.compile(r"\s*\(([^()]*(?:cortad|tachad|tarjeta impresa|podría|sello en relieve|roto|se lee|"
                  r"foto de arriba|foto de abajo|firma|tapad|repasad|antes hay|último número)[^()]*)\)")
SELLO = re.compile(r"(sello del laboratorio|impreso por el laboratorio|sello):\s*(.*)")
# by eye: photos whose date comes from another item (the same card, the same studio)
DE_OTRA = {}   # e.g. {"A1-002-3": ("1970-05", "Es la misma foto que A2-004-1, que tiene escrito «Mayo 1970».")}
# the album's estimate was impossible (the user confirmed it, 2026-12-08 and -12); year estimated from the faces:
# the dated photos of the same people that their faces are most like (archivo_nombres matches)
POR_CARAS = {}   # e.g. {"A1-010-1": ("1979", "La fecha que le daba su lugar en el álbum estaba mal: ...")}
# by eye: the same photo twice in the archive (two prints, or one print in two albums)
DOBLES = []   # e.g. [("A1-040-1", "A3-005-1")]
ORIGEN = {"escrita": "escrita en la foto", "sello": "sello del laboratorio", "aproximada": "aproximada",
          "estimada": "estimada por su lugar en el álbum", "estimada-año": "año estimado por su lugar en el álbum",
          "toma": "fecha de la toma", "estimada-caras": "año estimado por las caras de quienes salen"}


def clave(n):
    """album, page, number on the page and, for a print cut out of a crop with several, its letter"""
    a, p, k = n.split("-")
    m = re.fullmatch(r"(\d+)([a-z]?)", k)
    return a, int(p), int(m.group(1)), m.group(2)


def tabla(name, cols):
    out = {}
    for line in open(HERE / name, encoding="utf-8"):
        if line.startswith("#") or not line.strip():
            continue
        f = [x.strip() for x in line.rstrip("\n").split("|")]
        out[f[0]] = (f[1:] + [""] * cols)[:cols]
    return out


def fecha_de(s):
    m = re.fullmatch(r"(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?", s or "")
    return tuple(int(x) if x else None for x in m.groups()) if m else None


def texto_fecha(f):
    y, mo, d = f
    return f"{y}" + (f"-{mo:02d}" if mo else "") + (f"-{d:02d}" if mo and d else "")


def humana(f):
    y, mo, d = f
    if d and mo:
        return f"{d} de {MESES[mo - 1]} de {y}"
    return f"{MESES[mo - 1]} de {y}" if mo else f"{y}"


def sello_de(texto):
    m = re.search(r"laboratorio:\s*([A-Z]{3})[A-Z]*\s*\(?(\d{4}|\d{2})\b", texto)
    if not m or m.group(1) not in MES:
        return None
    y = int(m.group(2))
    return (y + 1900 if y < 100 else y), MES[m.group(1)], None


def frase(texto, fuente):
    """'Escrito en la foto: «...».' plus stamps and described things, from one transcription."""
    textos, otras = [], []
    for p in texto.split(" / "):
        p = p.strip()
        m = SELLO.match(p)
        if m:
            otras.append(f"{m.group(1)[0].upper() + m.group(1)[1:]}: «{m.group(2)}».")
        elif p.startswith("recibo"):
            otras.append(f"Hay también un {p}.")
        elif p:
            textos.append(NOTA.sub(lambda q: " [" + q.group(1) + "]", p).strip())
    verbo = {"impreso": "Impreso en la foto", "mano": "Escrito en la foto",
             "pagina": "Escrito en la página del álbum, sobre esta foto y las otras de la página"}.get(fuente, "Texto en la foto")
    return " ".join(([f"{verbo}: «{' / '.join(textos)}»."] if textos else []) + otras)


def anios(texto):
    ys = {int(a + b + c) for a, b, c in re.findall(r"\b([12])\.?(\d)(\d\d)\b", texto)}
    ys |= {1900 + int(y) for y in re.findall(r"/\s?([4-9]\d)\b", texto)}
    return {y for y in ys if 1930 <= y <= 2030}


def construir():
    names = sorted((r["file"] for r in json.load(open(HERE / "construccion.json"))), key=clave)
    tr, de = tabla("transcripcion.txt", 3), tabla("descripciones.txt", 4)
    assert not set(tr) & set(de) and set(tr) | set(de) <= set(names)
    info = {}
    for n in names:
        r = {"file": n}
        if n in de:
            d, f, h, src = de[n]
            r["base"] = d
            if f:
                r["fecha"], r["origen"] = fecha_de(f), src
            if h:
                r["hora"] = h
        if n in tr:
            texto, f, fuente = tr[n]
            r["texto"], r["fuente"] = texto, fuente
            if f.startswith("~"):
                r["mes"] = int(f[1:])
            elif f:
                r["fecha"], r["origen"] = fecha_de(f), ("sello" if fuente == "sello" else "escrita")
            elif fuente == "sello":
                r["sello"] = sello_de(texto)
        if n in DE_OTRA:
            r["fecha"], r["origen"], r["nota"] = fecha_de(DE_OTRA[n][0]), "aproximada", DE_OTRA[n][1]
        if n in POR_CARAS:
            r["fecha"], r["origen"], r["nota"] = fecha_de(POR_CARAS[n][0]), "estimada-caras", POR_CARAS[n][1]
        info[n] = r

    pos = {n: i for i, n in enumerate(names)}
    fijas = [n for n in names if info[n].get("fecha") and info[n]["origen"] not in ("toma", "estimada-caras")]

    def vecinas(n):
        antes = [m for m in fijas if m[:2] == n[:2] and pos[m] < pos[n]]
        despues = [m for m in fijas if m[:2] == n[:2] and pos[m] > pos[n]]
        return (antes[-1] if antes else None), (despues[0] if despues else None)

    def estimar(n):
        P, N = vecinas(n)
        pag = lambda m: m.rsplit("-", 1)[0] == n.rsplit("-", 1)[0]  # noqa: E731
        fp, fn = (info[P]["fecha"] if P else None), (info[N]["fecha"] if N else None)
        if fp and fn:
            hp, hn = humana(fp), humana(fn)
            donde = f"junto a fotos de {hp}" if hp == hn else f"entre fotos de {hp} y {hn}"
            if fp[0] == fn[0]:
                mo = fp[1] if fp[1] and fp[1] == fn[1] and pag(P) and pag(N) else None
                return (fp[0], mo, None), donde
            if pag(P) != pag(N):
                elegida = fp if pag(P) else fn
            else:
                elegida = fp if pos[n] - pos[P] <= pos[N] - pos[n] else fn
            return (elegida[0], None, None), donde
        f = fp or fn
        return ((f[0], None, None), f"junto a fotos de {humana(f)}") if f else (None, "")

    for n in names:
        r = info[n]
        if r.get("fecha"):
            continue
        est, donde = estimar(n)
        if r.get("sello"):
            s = r["sello"]
            if est and s[0] - 1 <= est[0] <= s[0]:
                if est[0] == s[0] and est[1] and est[1] > s[1]:
                    est = (est[0], None, None)
                r["fecha"], r["origen"], r["donde"] = est, "estimada", donde
            else:
                r["fecha"], r["origen"] = s, "sello"
        elif r.get("mes"):
            r["fecha"], r["origen"], r["donde"] = (est[0], r["mes"], None), "estimada-año", donde
        else:
            r["fecha"], r["origen"], r["donde"] = est, "estimada", donde

    # time of day: noon, then a minute more for each photo of the same day, in album order
    k = defaultdict(int)
    for n in names:
        r = info[n]
        if "hora" not in r:
            y, mo, d = r["fecha"]
            i = k[(y, mo or 1, d or 1)]
            k[(y, mo or 1, d or 1)] += 1
            r["hora"] = f"{12 + i // 60:02d}:{i % 60:02d}:00"

    out = {}
    for n in names:
        r = info[n]
        a, p, q, letra = clave(n)
        partes = []
        if r.get("base"):
            partes.append(r["base"])
        if r.get("texto"):
            partes.append(frase(r["texto"], r["fuente"]))
        if r.get("nota"):
            partes.append(r["nota"])
        otra = [b if a == n else a for a, b in DOBLES if n in (a, b)]
        if otra and not r.get("nota"):
            partes.append(f"Hay otra copia de esta foto en el archivo: {otra[0]}.")
        o = r["origen"]
        if o == "sello" and not (r.get("texto") or "").startswith(("sello", "impreso por")):
            partes.append("Fecha aproximada: la del sello del laboratorio.")
        elif o == "sello":
            partes.append("Fecha aproximada: la del revelado, según el laboratorio.")
        elif o == "estimada":
            partes.append(f"Fecha estimada por su lugar en el álbum, {r['donde']}.")
        elif o == "estimada-año":
            partes.append(f"El año es estimado por su lugar en el álbum, {r['donde']}.")
        extra = anios(r["texto"]) - {r["fecha"][0]} if r.get("texto") else set()
        if n in K.VARIAS and o == "escrita" and len(anios(r["texto"]) | {r["fecha"][0]}) > 1:
            partes.append("Hay varias fotos en este recorte: la fecha es la más antigua de las escritas.")
        palabras = [f"Álbum {a[1]}", str(r["fecha"][0])] + [str(y) for y in sorted(extra)]
        palabras += ["documento"] if n in K.DOCUMENTO else ["objeto"] if n in K.OBJETO else []
        palabras += ["fecha estimada"] if o.startswith("estimada") else []
        y = r["fecha"][0]
        out[n] = {"anio": y, "etiqueta": ("≈" if o.startswith("estimada") else "") + str(y),
                  "fecha": texto_fecha(r["fecha"]), "hora": r["hora"], "origen": o,
                  "texto": r.get("texto", ""), "descripcion": " ".join(partes),
                  "titulo": f"Álbum {a[1]}, página {p}, foto {q}{letra}", "palabras": palabras}
    return names, out


def main():
    names, out = construir()
    json.dump(out, open(HERE / "fechas.json", "w"), ensure_ascii=False, indent=0)
    with open(ARCHIVO / "fechas-y-textos.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["archivo", "album", "fecha", "origen_fecha", "texto_en_la_foto", "descripcion", "palabras_clave"])
        for n in names:
            r = out[n]
            w.writerow([n, n[:2], r["fecha"], ORIGEN[r["origen"]], r["texto"], r["descripcion"],
                        "; ".join(r["palabras"])])
    cuenta = defaultdict(int)
    for r in out.values():
        cuenta[r["origen"]] += 1
    print(len(out), "photos:", dict(cuenta))
    if "--escribir" in sys.argv:        # the whole record, the people in each photo included
        import personas
        personas.main()


if __name__ == "__main__":
    main()
