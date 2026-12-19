"""picks_v2.py : the face-checked selection. Backs up crops/tags.csv as tags.backup2.csv,
then writes a new tags.csv holding only these picks, with contact_sheet's own save_tags."""
import csv
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, os.environ.get("OLD_PHOTOS_REPO", os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from contact_sheet import save_tags  # noqa: E402

ROOT = Path(os.path.expanduser(os.environ.get("ALBUM_PROJECT", "~/album-project")))
CROPS = ROOT / "crops"
U = " · family?"
OLD = {r["file"][:-4]: r for r in csv.DictReader(open(ROOT / "review.csv", newline=""))}

# (file, chapter, A, C, K, unsure, confirmed by, note); note None = keep the v1 note.
# "reviewed" = the user checked it on the v2 sheets (2026-12-06).
PICKS = [
    # 1 · The couple
    ("A3-011-4", 1, 1, 1, 0, 0, "grandparents", "1966 · the wedding – intro"),
    ("A1-025-2", 1, 0, 0, 1, 0, "grandmother", None),
    # 2 · The family grows
    ("A2-035-2", 2, 0, 0, 1, 1, "reviewed", "~1970 · the family in the living room"),
    # 3 · The grandchildren
]


def note_of(f, note):
    return note if note is not None else OLD[f]["note"].removesuffix(U)


if __name__ == "__main__":
    path, bak = CROPS / "tags.csv", CROPS / "tags.backup2.csv"
    assert len({p[0] for p in PICKS}) == len(PICKS), "duplicate pick"
    for p in PICKS:
        assert (CROPS / (p[0] + ".jpg")).exists(), p[0]
    if not bak.exists():  # the first run backed up the v1 tags; never overwrite that copy
        shutil.copy2(path, bak)
    tags = {f + ".jpg": {"chapter": ch, "A": bool(a), "C": bool(c), "K": bool(k), "X": False,
                         "rot": 0, "note": note_of(f, note) + (U if u else "")}
            for f, ch, a, c, k, u, how, note in PICKS}
    save_tags(path, tags)
    print("backup:", bak, "| wrote", path, len(tags), "picks")
