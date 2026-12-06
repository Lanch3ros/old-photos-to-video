"""Match every detected face against the reference faces; summarise each crop.
Writes matches.csv (per face) and photos.csv (per crop). Local only."""
import csv, os
import numpy as np
from refs import REFS

OUT = os.path.dirname(os.path.abspath(__file__))
STRONG, MID, MARGIN = 0.40, 0.32, 0.05

rows = list(csv.DictReader(open(os.path.join(OUT, "faces.csv"))))
E = np.load(os.path.join(OUT, "faces.npy"))
E /= np.linalg.norm(E, axis=1, keepdims=True)
idx = {(r["file"], int(r["face"])): i for i, r in enumerate(rows)}
num = lambda k: np.array([float(r[k]) for r in rows])
iod, yaw, blur, score = num("iod"), num("yaw"), num("blur"), num("score")
ok = (iod >= 22) & (score >= 0.6) & (blur >= 20) & (np.abs(yaw) <= 1.5)

# identity sets: the user's grandmother/bride and groom refs, plus the faces in the
# family photos that match them; the other family-photo faces are the four children
sets = {"abuela": [], "abuelo": [], "hijo": [], "no": []}
for fn, i, g, _ in REFS:
    if g in ("abuela", "abuelo", "no"):
        sets[g].append(idx[(fn, i)])
base = {g: list(v) for g, v in sets.items()}
for fn, i, g, _ in REFS:
    if g == "fam":
        j = idx[(fn, i)]
        sa, so = (E[base["abuela"]] @ E[j]).max(), (E[base["abuelo"]] @ E[j]).max()
        sets["abuela" if sa >= STRONG and sa > so else "abuelo" if so >= STRONG else "hijo"].append(j)
S = {g: (E @ E[v].T).max(1) for g, v in sets.items()}
fam = np.maximum.reduce([S["abuela"], S["abuelo"], S["hijo"]])
who = np.array(["abuela", "abuelo", "hijo"])[np.argmax(np.stack([S["abuela"], S["abuelo"], S["hijo"]]), 0)]

def label(j):
    if not ok[j]:
        return "pequeña"
    if fam[j] >= MID and fam[j] >= S["no"][j] + MARGIN:
        return who[j] + ("" if fam[j] >= STRONG else "~")
    if S["no"][j] >= MID and S["no"][j] >= fam[j] + MARGIN:
        return "no-fam"
    return "?"

lab = [label(j) for j in range(len(rows))]
with open(os.path.join(OUT, "matches.csv"), "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["file", "face", "iod", "ok", "s_abuela", "s_abuelo", "s_hijo", "s_no", "label"])
    for j, r in enumerate(rows):
        w.writerow([r["file"], r["face"], r["iod"], int(ok[j])] +
                   [f"{S[g][j]:.3f}" for g in ("abuela", "abuelo", "hijo", "no")] + [lab[j]])

by = {}
for j, r in enumerate(rows):
    by.setdefault(r["file"], []).append(j)
files = sorted(os.path.basename(p)[:-4] for p in os.listdir(os.path.expanduser(os.environ.get("ALBUM_PROYECTO", "~/album-proyecto") + "/crops")) if p.endswith(".jpg"))
with open(os.path.join(OUT, "photos.csv"), "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["file", "faces", "main", "others", "verdict"])
    for fn in files:
        js = [j for j in by.get(fn, []) if score[j] >= 0.6]
        if not js:
            w.writerow([fn, 0, "", "", "sin caras"])
            continue
        big = max(iod[j] for j in js)
        main = sorted([j for j in js if iod[j] >= 0.55 * big], key=lambda j: -iod[j])
        rest = [j for j in js if j not in main]
        fm = [j for j in main if lab[j] in ("abuela", "abuelo", "hijo", "abuela~", "abuelo~", "hijo~")]
        nm = [j for j in main if lab[j] == "no-fam"]
        um = [j for j in main if j not in fm and j not in nm]
        verdict = ("familia" if fm and not nm and len(fm) >= len(um) else
                   "no-familia" if nm and not fm else
                   "mixta" if fm else "desconocida")
        fmt = lambda j: f"{lab[j]}:{max(fam[j], S['no'][j]):.2f}"
        w.writerow([fn, len(js), " ".join(fmt(j) for j in main),
                    " ".join(fmt(j) for j in rest if lab[j] not in ("?", "pequeña")), verdict])
print({g: len(v) for g, v in sets.items()})
from collections import Counter
print(Counter(lab))
print(Counter(r[-1] for r in csv.reader(open(os.path.join(OUT, "photos.csv"))) if r[0] != "file"))
