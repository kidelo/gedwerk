"""Deterministic initialisation of GEDCOM names.

The same original name always maps to the same set of initials, and the
initials depend only on the name itself (never on position or randomness):

    John Michael Smith -> J.M.S.
    John Smith         -> J.S.
    Smith, John        -> J.S.
    /Smith/            -> S.
    (empty)            -> private

``to_initials`` is **stable on already-anonymized names**: a name that carries
a record-pointer suffix (a previous run's output, e.g. ``A.B.C.[@I2@]``) or
is the ``private`` sentinel is returned base-intact, so re-running the pipeline
never folds the pointer's letters into the initials (``@I2@`` is not a word).
"""

from __future__ import annotations

import re

_PRIVATE_NAME = "private"

# A word is a run of letters, optionally containing internal apostrophes and
# hyphens ("O'Brien", "Mary-Jane").  Each such word yields a single initial.
_LETTER = r"[^\W\d_']"
_WORD_RE = re.compile(rf"{_LETTER}+(?:['-]{_LETTER}+)*")

# A record-pointer suffix, e.g. ``A.B.C.[@I2@]``, ``private[@I9@]`` or the
# former in-slash form ``/Smith[@I1@]/``.  Its presence marks a name a
# previous run already anonymized; re-deriving initials from it would fold the
# pointer's letters in (``@I2@`` -> an extra ``I``), so it is stripped first.
_POINTER_RE = re.compile(r"\[@[A-Za-z0-9]+@\]")
# An already-reduced initials string: one or more single capital letters, dot
# separated, trailing dot required (``A.B.C.``, ``U.``) - so a bare given
# name letter like ``J`` is still initialised to ``J.``.
_INITIALS_RE = re.compile(r"^[A-Z](?:\.[A-Z])*\.$")


def _split_full(name: str) -> list[str]:
    """Split a GEDCOM-style name into an ordered list of significant words.

    GEDCOM names normally encode the surname between slashes: ``Given /Surname/``.
    A comma form ``Surname, Given`` is handled too, putting the given names first.
    """
    name = name.strip()
    if not name:
        return []

    # Extract the bracketed surname portion (GEDCOM "Given /Surname/").
    surname_match = re.search(r"/([^/]*)/", name)
    surname = ""
    if surname_match:
        surname = surname_match.group(1)
        name = name.replace(surname_match.group(0), " ", 1)

    # Handle the human-authored "Surname, Given" convention.
    given = name
    if "," in given:
        surname_from_comma, _, given_from_comma = given.partition(",")
        given = given_from_comma
        if not surname:
            surname = surname_from_comma

    words: list[str] = []

    def _extract(part: str) -> None:
        for word in _WORD_RE.findall(part):
            if word and word not in words:
                words.append(word)

    _extract(given)
    _extract(surname)
    return words


def to_initials(name: str) -> str:
    """Return deterministic initials for *name*, or ``private`` when unusable.

    A name that already carries a record-pointer suffix (a previous run's
    output, e.g. ``A.B.C.[@I2@]``) or is the ``private`` sentinel is
    returned base-intact, so the initials never re-derive themselves (which
    would fold the pointer's ``I`` in).
    """
    name = name.strip()
    if not name:
        return _PRIVATE_NAME
    base = _POINTER_RE.sub("", name).strip()
    if base and (base == _PRIVATE_NAME or _INITIALS_RE.match(base)):
        return base
    words = _split_full(name)
    if not words:
        return _PRIVATE_NAME
    return "".join(f"{word[0].upper()}." for word in words)


def strip_pointer_suffix(name: str) -> str:
    """Remove a former in-name record-pointer suffix (e.g. ``J.D.[@I1@]``).

    New pipelines write the pointer to the ``REFN`` tag instead of embedding it
    in the NAME; this helper cleans up the NAME for re-runs over output that a
    previous pipeline (or a hand-edited file) left with the old bracketed
    pointer form.  A name without such a suffix is returned unchanged.
    """
    name = (name or "").strip()
    base = _POINTER_RE.sub("", name).strip()
    return base if base != name else name


def to_initials_parts(
    name: str,
    givn: str | None = None,
    surn: str | None = None,
) -> tuple[str, str | None, str | None]:
    """Anonymized ``NAME`` line plus optional structured ``GIVN``/``SURN`` sub-lines.

    Returns ``(name_line, givn_line, surn_line)``.  Each sub-line is the
    initialised form of its source part (with a former pointer suffix stripped),
    so a parser that reads only ``GIVN`` (e.g. ``Jane Michael`` -> ``J.M.``)
    still recovers every given-name letter.  A sub-line is *None* when its
    source part was empty.  The ``NAME`` line is the concatenation of the
    present sub-lines, so a parser reading only the flat ``NAME`` value sees
    the same initials a parser reads from ``GIVN`` + ``SURN``.  When the source
    carries neither ``GIVN`` nor ``SURN`` (a flat name only, or an old name
    with the pointer stripped), the ``NAME`` line is the plain initials and
    both sub-lines are *None*.
    """
    g = to_initials(strip_pointer_suffix(givn)) if givn and givn.strip() else None
    s = to_initials(strip_pointer_suffix(surn)) if surn and surn.strip() else None
    if g is not None or s is not None:
        return (g or "") + (s or ""), g, s
    return to_initials(strip_pointer_suffix(name)), None, None


def add_uuid_suffix(name: str, pointer: str) -> str:
    """Append a record *pointer* (e.g. ``@I1@``) as a suffix to a name.

    This makes otherwise identical anonymized names distinguishable while
    remaining deterministic and idempotent (a second call is a no-op because the
    pointer is already present).

    The suffix is attached to the most specific part of the name:

    * ``John Michael /Smith/``        -> ``John Michael /Smith[@I1@]/``
    * ``/Smith/``                     -> ``/Smith[@I1@]/``
    * ``Smith, John``                 -> ``Smith[@I1@], John``
    * ``J.S.`` (initials)             -> ``J.S.[@I1@]``
    * ``private``                     -> ``private[@I1@]``
    """
    if not name or pointer in name:
        return name

    m = re.search(r"/([^/]*)/", name)
    if m and m.group(1).strip():
        surname = m.group(1)
        return name.replace(f"/{surname}/", f"/{surname}[{pointer}]/")

    if "," in name:
        surname, _, given = name.partition(",")
        if surname.strip():
            return f"{surname.strip()}[{pointer}], {given.strip()}"

    return f"{name}[{pointer}]"
