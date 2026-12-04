"""Record-level diff between two parsed GEDCOM roots.

Matching is by **identity, not pointer**.  An individual is identified by
``(name, birth year)`` and a family by its **spouses'** identities — pointers
are exactly what ``gedwerk-anonymize --renumber-ids`` (and most re-export
tools) change, so keying on them would report every record as removed+added.

Compared *fields*: the name is normalised (lower-cased, whitespace-collapsed)
so that a pure case/spacing difference is not flagged as a change; the
birth/death dates are compared as their raw ``DATE`` strings.  The diff never
mutates either root and never reads or writes any bytes.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from typing import TYPE_CHECKING

from ..core.dates import extract_year
from ..core.names import strip_pointer_suffix, to_initials
from .model import ChangeKind, Diff, DiffChange

if TYPE_CHECKING:
    from gedcom.element.element import Element

_FAMILY_MEMBER_TAGS = ("HUSB", "WIFE", "CHIL")


def _norm(value: str) -> str:
    return " ".join((value or "").lower().split())


# ---------------------------------------------------------------------------
# element readers (never mutate)
# ---------------------------------------------------------------------------


def _child(record: Element, tag: str) -> Element | None:
    for child in record.get_child_elements():
        if child.get_tag() == tag:
            return child
    return None


def _name(record: Element) -> str:
    child = _child(record, "NAME")
    return str(child.get_value() or "").strip() if child is not None else ""


def _sex(record: Element) -> str:
    child = _child(record, "SEX")
    return str(child.get_value() or "").strip().upper() if child is not None else ""


def _event_date(record: Element, event: str) -> str:
    """Raw ``DATE`` string under *event* (or ``""``)."""
    block = _child(record, event)
    if block is None:
        return ""
    date = _child(block, "DATE")
    return str(date.get_value() or "").strip() if date is not None else ""


def _ref_pointer(ref: Element) -> str:
    """Pointer referenced by a CHIL/HUSB/WIFE/FAMS line (the line's value)."""
    value = str(ref.get_value() or "").strip()
    return value.split()[0] if value else ""


def _member_pointers(fam: Element) -> list[str]:
    return [
        _ref_pointer(ref)
        for ref in fam.get_child_elements()
        if ref.get_tag() in _FAMILY_MEMBER_TAGS
    ]


def _spouse_pointers(fam: Element) -> list[str]:
    return [
        _ref_pointer(ref) for ref in fam.get_child_elements() if ref.get_tag() in ("HUSB", "WIFE")
    ]


def _child_pointers(fam: Element) -> list[str]:
    return [_ref_pointer(ref) for ref in fam.get_child_elements() if ref.get_tag() == "CHIL"]


# ---------------------------------------------------------------------------
# identities
# ---------------------------------------------------------------------------


def indi_identity(indi: Element) -> tuple[str, int | None]:
    """Identity of an individual: (normalised name, birth year).

    Treated as the stable "person"; the raw name, sex, birth text and death
    text are reported as comparable *fields*, so editing a date is a change
    rather than a remove+add.
    """
    return (_norm(_name(indi)), extract_year(_event_date(indi, "BIRT")))


# ---------------------------------------------------------------------------
# comparable fields
# ---------------------------------------------------------------------------


def _indi_fields(rec: Element) -> dict[str, str]:
    return {
        "name": _norm(_name(rec)),
        "sex": _sex(rec),
        "birth": _event_date(rec, "BIRT"),
        "death": _event_date(rec, "DEAT"),
    }


def _fam_fields(rec: Element) -> dict[str, str]:
    return {"marr": _event_date(rec, "MARR")}


def _fields_diff(a: dict[str, str], b: dict[str, str]) -> list[tuple[str, str, str]]:
    return [
        (k, a.get(k, ""), b.get(k, ""))
        for k in sorted(set(a) | set(b))
        if a.get(k, "") != b.get(k, "")
    ]


def _indi_pair_change(a: Element, b: Element) -> DiffChange | None:
    fields = _fields_diff(_indi_fields(a), _indi_fields(b))
    if not fields:
        return None
    identity = indi_identity(a)
    return DiffChange(
        kind=ChangeKind.CHANGED,
        record="INDI",
        identity={"name": identity[0], "birth": identity[1]},
        fields=fields,
    )


def _child_identity_tokens(
    fam: Element, indi_id_by_ptr: dict[str, tuple[str, int | None]]
) -> list[str]:
    """Identity tokens for a family's children (``name(birth)`` or raw)."""
    tokens: list[str] = []
    for ptr in _child_pointers(fam):
        identity = indi_id_by_ptr.get(ptr)
        if identity is not None:
            birth = f"({identity[1]})" if identity[1] is not None else ""
            tokens.append(f"{identity[0]}{birth}")
        else:
            tokens.append(f"?{ptr}")
    return tokens


def _fam_pair_change(
    a: Element,
    b: Element,
    a_map: dict[str, tuple[str, int | None]],
    b_map: dict[str, tuple[str, int | None]],
) -> DiffChange | None:
    """Report a changed family: MARR date plus any added/removed children.

    Children are compared as identity tokens (``name(birth)``); a child present
    only on one side is listed in its ``old``/``new`` slot.
    """
    a_ids = set(_child_identity_tokens(a, a_map))
    b_ids = set(_child_identity_tokens(b, b_map))
    removed_children = sorted(a_ids - b_ids)
    added_children = sorted(b_ids - a_ids)
    marr_a, marr_b = _fam_fields(a)["marr"], _fam_fields(b)["marr"]

    fields: list[tuple[str, str, str]] = []
    if marr_a != marr_b:
        fields.append(("marr", marr_a, marr_b))
    if removed_children or added_children:
        fields.append(
            (
                "children",
                " ".join(f"-{c}" for c in removed_children),
                " ".join(f"+{c}" for c in added_children),
            )
        )
    if not fields:
        return None
    return DiffChange(kind=ChangeKind.CHANGED, record="FAM", fields=fields)


# ---------------------------------------------------------------------------
# indexes
# ---------------------------------------------------------------------------


def _indi_index(root: Element) -> dict[object, list[Element]]:
    out: dict[object, list[Element]] = {}
    for child in root.get_child_elements():
        if child.get_tag() == "INDI" and child.get_pointer():
            out.setdefault(indi_identity(child), []).append(child)
    return out


def _indi_identity_by_ptr(root: Element) -> dict[str, tuple[str, int | None]]:
    return {
        c.get_pointer(): indi_identity(c)
        for c in root.get_child_elements()
        if c.get_tag() == "INDI" and c.get_pointer()
    }


def fam_identity(fam: Element, indi_id_by_ptr: dict[str, tuple[str, int | None]]) -> object:
    """Identity of a family: the sorted identities of its present spouses.

    Spouses are the stable "couple" identity.  A family with no resolvable
    spouse is keyed by its children's identities, then by its raw pointers, so
    it still matches as best as possible.
    """
    spouse_parts: list[str] = []
    for ptr in _spouse_pointers(fam):
        identity = indi_id_by_ptr.get(ptr)
        spouse_parts.append(repr(identity) if identity is not None else f"unresolved:{ptr}")
    if spouse_parts:
        return ("spouse",) + tuple(sorted(spouse_parts))
    child_parts: list[str] = [
        repr(indi_id_by_ptr.get(ptr)) if ptr in indi_id_by_ptr else f"unresolved:{ptr}"
        for ptr in _child_pointers(fam)
    ]
    if child_parts:
        return ("child",) + tuple(sorted(child_parts))
    ptrs: list[str] = sorted(_member_pointers(fam))
    return ("member",) + tuple(ptrs)


def _fam_index(root: Element) -> dict[object, list[Element]]:
    indi_id_by_ptr = _indi_identity_by_ptr(root)
    out: dict[object, list[Element]] = {}
    for child in root.get_child_elements():
        if child.get_tag() == "FAM" and child.get_pointer():
            out.setdefault(fam_identity(child, indi_id_by_ptr), []).append(child)
    return out


def _diff_group(
    a_map: dict[object, list[Element]],
    b_map: dict[object, list[Element]],
    record: str,
    pair_fn: Callable[[Element, Element], DiffChange | None],
) -> list[DiffChange]:
    changes: list[DiffChange] = []
    for key in sorted(set(a_map) | set(b_map), key=repr):
        a_list = list(a_map.get(key, []))
        b_list = list(b_map.get(key, []))
        paired = min(len(a_list), len(b_list))
        for i in range(paired):
            change = pair_fn(a_list[i], b_list[i])
            if change is None:
                continue
            change.pointer_a = a_list[i].get_pointer() or ""
            change.pointer_b = b_list[i].get_pointer() or ""
            changes.append(change)
        for a_rec in a_list[paired:]:
            changes.append(
                DiffChange(
                    kind=ChangeKind.REMOVED,
                    record=record,
                    pointer_a=a_rec.get_pointer() or "",
                )
            )
        for b_rec in b_list[paired:]:
            changes.append(
                DiffChange(
                    kind=ChangeKind.ADDED,
                    record=record,
                    pointer_b=b_rec.get_pointer() or "",
                )
            )
    return changes


def _diff_fam_group(
    a_fam: dict[object, list[Element]],
    b_fam: dict[object, list[Element]],
    a_map: dict[str, tuple[str, int | None]],
    b_map: dict[str, tuple[str, int | None]],
) -> list[DiffChange]:
    changes: list[DiffChange] = []
    for key in sorted(set(a_fam) | set(b_fam), key=repr):
        a_list = list(a_fam.get(key, []))
        b_list = list(b_fam.get(key, []))
        paired = min(len(a_list), len(b_list))
        for i in range(paired):
            change = _fam_pair_change(a_list[i], b_list[i], a_map, b_map)
            if change is None:
                continue
            change.pointer_a = a_list[i].get_pointer() or ""
            change.pointer_b = b_list[i].get_pointer() or ""
            changes.append(change)
        for a_rec in a_list[paired:]:
            changes.append(
                DiffChange(
                    kind=ChangeKind.REMOVED,
                    record="FAM",
                    pointer_a=a_rec.get_pointer() or "",
                )
            )
        for b_rec in b_list[paired:]:
            changes.append(
                DiffChange(
                    kind=ChangeKind.ADDED,
                    record="FAM",
                    pointer_b=b_rec.get_pointer() or "",
                )
            )
    return changes


def diff_roots(a: Element, b: Element) -> Diff:
    """Diff two parsed roots (``a`` = old, ``b`` = new) into a :class:`Diff`."""
    changes: list[DiffChange] = []
    changes += _diff_group(_indi_index(a), _indi_index(b), "INDI", _indi_pair_change)

    a_map = _indi_identity_by_ptr(a)
    b_map = _indi_identity_by_ptr(b)
    changes += _diff_fam_group(_fam_index(a), _fam_index(b), a_map, b_map)

    indi_pairs, indi_consumed, indi_changes = _promote_anonymization_pairs(a, b, changes)
    if indi_consumed:
        changes = [c for c in changes if id(c) not in indi_consumed] + indi_changes
    changes = _promote_fam_anonymization_pairs(a, b, changes, indi_pairs)
    return Diff(changes)


def _root_indi_map(root: Element) -> dict[str, tuple[str, int | None]]:
    """Map ``pointer`` -> (raw name, birth year) for every top-level INDI."""
    out: dict[str, tuple[str, int | None]] = {}
    for c in root.get_child_elements():
        if c.get_tag() == "INDI" and c.get_pointer():
            out[c.get_pointer().strip()] = (_name(c), extract_year(_event_date(c, "BIRT")))
    return out


def _root_fam_map(root: Element) -> dict[str, Element]:
    """Map ``pointer`` -> element for every top-level FAM."""
    return {
        c.get_pointer().strip(): c
        for c in root.get_child_elements()
        if c.get_tag() == "FAM" and c.get_pointer()
    }


def _fam_member_ptrs(fam: Element) -> list[str]:
    """Pointers (HUSB/WIFE/CHIL values) referenced by *fam*, in order."""
    out: list[str] = []
    for ref in fam.get_child_elements():
        if ref.get_tag() in _FAMILY_MEMBER_TAGS:
            v = (ref.get_value() or "").strip()
            if v:
                out.append(v.split()[0])
    return out


def _promote_anonymization_pairs(
    a: Element, b: Element, changes: list[DiffChange]
) -> tuple[dict[str, str], set[int], list[DiffChange]]:
    """Reclassify (removed INDI, added INDI) pairs whose only difference is
    the *name* being anonymised (``Uwe /KLOAS/`` -> ``U.K.``) as a single
    CHANGED (name) entry, so the output reads as a rename rather than data
    loss.

    A pair is promoted when both sides are INDI, the *initials* of the removed
    name (e.g. ``J.M.S.``) match the normalised added name (``j.m.s.``), and
    the birth years are equal or at least one is ``None`` (anonymised records
    usually lack ``BIRT`` after the privacy pipeline strips it).

    Returns ``(indi_pairs, consumed, promoted)`` where ``indi_pairs`` maps the
    removed pointer -> added pointer; the FAM promotion uses this map to
    verify a FAM's members all moved together.
    """
    removed = [c for c in changes if c.record == "INDI" and c.kind is ChangeKind.REMOVED]
    added = [c for c in changes if c.record == "INDI" and c.kind is ChangeKind.ADDED]
    indi_pairs: dict[str, str] = {}
    consumed: set[int] = set()
    promoted: list[DiffChange] = []

    if not removed or not added:
        return indi_pairs, consumed, promoted

    a_names = _root_indi_map(a)
    b_names = _root_indi_map(b)

    by_initials: dict[str, list[DiffChange]] = defaultdict(list)
    for r in removed:
        info = a_names.get(r.pointer_a.strip())
        if info is None:
            continue
        raw = info[0]
        if not raw:
            continue
        initials = to_initials(strip_pointer_suffix(raw))
        if not initials or initials == "private":
            continue
        by_initials[_norm(initials)].append(r)

    for a_c in added:
        info = b_names.get(a_c.pointer_b.strip())
        if info is None:
            continue
        a_name, a_birth = info
        a_norm = _norm(a_name)
        if not a_norm or a_norm == "private":
            continue
        for r in by_initials.get(a_norm, []):
            if id(r) in consumed:
                continue
            r_info = a_names.get(r.pointer_a.strip())
            if r_info is None:
                continue
            r_raw, r_birth = r_info
            if r_birth is not None and a_birth is not None and r_birth != a_birth:
                continue
            consumed.add(id(r))
            consumed.add(id(a_c))
            indi_pairs[r.pointer_a.strip()] = a_c.pointer_b.strip()
            promoted.append(
                DiffChange(
                    kind=ChangeKind.CHANGED,
                    record="INDI",
                    identity={
                        "name": a_norm,
                        "birth": r_birth if r_birth is not None else a_birth,
                    },
                    pointer_a=r.pointer_a,
                    pointer_b=a_c.pointer_b,
                    fields=[("name", r_raw, a_name)],
                )
            )
            break

    return indi_pairs, consumed, promoted


def _promote_fam_anonymization_pairs(
    a: Element,
    b: Element,
    changes: list[DiffChange],
    indi_pairs: dict[str, str],
) -> list[DiffChange]:
    """Pair FAM removed/added entries where every member moved from ``a`` to
    ``b`` according to :data:`indi_pairs`, and promote them to a single
    CHANGED (families) entry.

    A FAM on the ``a`` (removed) side has a *mapped member set*: its HUSB/WIFE/CHIL
    pointers rewritten through ``indi_pairs``.  A FAM on the ``b`` (added) side
    has its own member set.  When the ``b`` member set exactly equals a ``a``
    FAM's mapped set (and every ``a`` member has a known mapping), both records
    describe the same family whose members were all anonymised, so they are folded
    into one CHANGED (families) entry rather than reported as data loss.
    """
    removed = [c for c in changes if c.record == "FAM" and c.kind is ChangeKind.REMOVED]
    added = [c for c in changes if c.record == "FAM" and c.kind is ChangeKind.ADDED]
    if not removed or not added:
        return changes

    a_fams = _root_fam_map(a)
    b_fams = _root_fam_map(b)

    def _b_members(fam_ptr: str) -> frozenset[str] | None:
        fam = b_fams.get(fam_ptr.strip())
        if fam is None:
            return None
        members = _fam_member_ptrs(fam)
        return frozenset(members) if members else None

    by_mapped: dict[frozenset[str], list[DiffChange]] = defaultdict(list)
    for r in removed:
        fam = a_fams.get(r.pointer_a.strip())
        if fam is None:
            continue
        a_members = _fam_member_ptrs(fam)
        if not a_members:
            continue
        mapped: list[str] = []
        for p in a_members:
            nxt = indi_pairs.get(p)
            if nxt is None:
                mapped = []
                break
            mapped.append(nxt)
        if not mapped:
            continue
        by_mapped[frozenset(mapped)].append(r)

    consumed: set[int] = set()
    promoted: list[DiffChange] = []
    for a_c in added:
        members = _b_members(a_c.pointer_b)
        if members is None:
            continue
        for r in by_mapped.get(members, []):
            if id(r) in consumed:
                continue
            consumed.add(id(r))
            consumed.add(id(a_c))
            promoted.append(
                DiffChange(
                    kind=ChangeKind.CHANGED,
                    record="FAM",
                    identity={"spouses": sorted(members)},
                    pointer_a=r.pointer_a,
                    pointer_b=a_c.pointer_b,
                    fields=[],
                )
            )
            break

    if not promoted:
        return changes
    return [c for c in changes if id(c) not in consumed] + promoted
