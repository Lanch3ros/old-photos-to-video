"""Names for the face groups found by archive_groups.py (template: fill it in with your own answers).

GRUPOS: group number -> person, after resolving "= N" (same person as group N).
MEZCLA: groups holding several people; per photo, who that face is (other photos: not known).
NO_SE: groups nobody recognised. Every group number must be in exactly one of the three.
CORRECCIONES: corrections given after the review page, "<photo>:<face>" -> name (None = no name).
They win over everything else, the page's answers included.

The names below are placeholders. Keep the real ones out of the repository.
"""
ABUELO = "Abuelo Ejemplo"
ABUELA = "Abuela Ejemplo"
HIJO_1 = "Hija Mayor Ejemplo"
HIJO_2 = "Segundo Hijo Ejemplo"
HIJO_3 = "Tercer Hijo Ejemplo"
HIJO_4 = "Cuarto Hijo Ejemplo"
HIJOS = [HIJO_1, HIJO_2, HIJO_3, HIJO_4]
NIETO = "Nieto Ejemplo"

N_GRUPOS = 6     # how many groups archive_groups.py made

_DIRECTO = {     # group -> person
    1: ABUELO, 2: ABUELA, 3: HIJO_1, 4: HIJO_2,
}
_IGUAL = {       # group -> the group it is the same person as
    5: 1,
}
GRUPOS = dict(_DIRECTO)
GRUPOS.update({g: _DIRECTO[n] for g, n in _IGUAL.items()})

MEZCLA = {       # group -> {photo: person}
    6: {"A3-062-3": NIETO},
}
NO_SE = set()

assert not (set(GRUPOS) & set(MEZCLA)) and not (set(GRUPOS) & NO_SE) and not (set(MEZCLA) & NO_SE)
assert set(GRUPOS) | set(MEZCLA) | NO_SE == set(range(1, N_GRUPOS + 1)), \
    sorted(set(range(1, N_GRUPOS + 1)) - set(GRUPOS) - set(MEZCLA) - NO_SE)
PERSONAS = sorted(set(GRUPOS.values()) | {p for m in MEZCLA.values() for p in m.values()})

CORRECCIONES = {
    # "A1-010-1:3": HIJO_1,     # "yes, that is her; the date is wrong"
    # "A1-002-4:0": None,       # "that is not her"
}
