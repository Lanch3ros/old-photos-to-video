"""Reference faces chosen from the family's answers on the numbered review sheets (template).

Each row: crop name, face index (as faces.py numbered it), group, caption for the reference sheet.
Groups: one per person you want to find (e.g. "abuela", "abuelo"), "fam" for family group photos,
and "no" for people the family said are NOT family, so they compete as strangers.
Wedding photos: only the bride and groom; leave out faces in wall pictures and background guests.
"""
REFS = [
    # file, face, group, caption
    ("A1-025-2", 0, "abuela", "#7 abuela"),
    ("A3-011-4", 0, "abuela", "#18 novia"), ("A3-011-4", 1, "abuelo", "#18 novio"),
] + [("A2-035-2", i, "fam", f"#37 cara {i}") for i in range(4)] + [
    ("A1-008-1", 0, "no", "#5 ella"), ("A1-008-1", 1, "no", "#5 él"),
]
