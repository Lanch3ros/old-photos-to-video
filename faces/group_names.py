"""Names for the face groups found by archive_groups.py (template: fill it in with your own answers).

GROUPS: group number -> person, after resolving "= N" (same person as group N).
MIXED: groups holding several people; per photo, who that face is (other photos: not known).
UNKNOWN: groups nobody recognised. Every group number must be in exactly one of the three.
CORRECTIONS: corrections given after the review page, "<photo>:<face>" -> name (None = no name).
They win over everything else, the page's answers included.

The names below are placeholders. Keep the real ones out of the repository.
"""
GRANDFATHER = "Grandpa Example"
GRANDMOTHER = "Grandma Example"
CHILD_1 = "Eldest Daughter Example"
CHILD_2 = "Second Child Example"
CHILD_3 = "Third Child Example"
CHILD_4 = "Fourth Child Example"
CHILDREN = [CHILD_1, CHILD_2, CHILD_3, CHILD_4]
GRANDCHILD = "Grandchild Example"

N_GROUPS = 6     # how many groups archive_groups.py made

_DIRECT = {      # group -> person
    1: GRANDFATHER, 2: GRANDMOTHER, 3: CHILD_1, 4: CHILD_2,
}
_SAME = {        # group -> the group it is the same person as
    5: 1,
}
GROUPS = dict(_DIRECT)
GROUPS.update({g: _DIRECT[n] for g, n in _SAME.items()})

MIXED = {        # group -> {photo: person}
    6: {"A3-062-3": GRANDCHILD},
}
UNKNOWN = set()

assert not (set(GROUPS) & set(MIXED)) and not (set(GROUPS) & UNKNOWN) and not (set(MIXED) & UNKNOWN)
assert set(GROUPS) | set(MIXED) | UNKNOWN == set(range(1, N_GROUPS + 1)), \
    sorted(set(range(1, N_GROUPS + 1)) - set(GROUPS) - set(MIXED) - UNKNOWN)
PEOPLE = sorted(set(GROUPS.values()) | {p for m in MIXED.values() for p in m.values()})

CORRECTIONS = {
    # "A1-010-1:3": CHILD_1,    # "yes, that is her; the date is wrong"
    # "A1-002-4:0": None,       # "that is not her"
}
