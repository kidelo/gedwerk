"""Link index over a parsed GEDCOM tree.

Builds the cross-references (INDI -> FAMS/FAMC, FAM -> HUSB/WIFE/CHIL) that
:mod:`.validate` and part of :mod:`.stats` need, as plain Python containers.

The GEDCOM spec stores cross-references as the *value* of the CHIL/HUSB/WIFE/
FAMS/FAMC line (e.g. ``1 CHIL @I3@`` => ``get_value() == "@I3@"``) while the
top-level record carries the *pointer* on the ``Element`` itself
(``get_pointer() == "@I3@"``).  This module normalises to top-level pointers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from gedcom.element.element import Element


@dataclass
class Graph:
    """Pointer-based index of a parsed GEDCOM tree.

    :param pointers: every top-level pointer seen in the file.
    :param indi: pointer -> tag (always ``"INDI"``).
    :param fam: pointer -> tag (always ``"FAM"``).
    :param child_of_maps: ``@child@`` -> set of ``@family@`` that list it as CHIL.
    :param fam_of_indi: ``@person@`` -> set of ``@family@`` in their FAMC lines.
    :param indi_fams: ``@person@`` -> set of ``@family@`` in their FAMS lines.
    :param indi_famc: ``@person@`` -> set of ``@family@`` in their FAMC lines.
    :param fam_spouses: ``@family@`` -> set of spouse pointers from HUSB/WIFE.
    :param fam_children: ``@family@`` -> set of child pointers from CHIL.
    :param fam_husb: ``@family@`` -> husband pointer (or ``""``).
    :param fam_wife: ``@family@`` -> wife pointer (or ``""``).
    """

    pointers: set[str] = field(default_factory=set)
    indi: dict[str, str] = field(default_factory=dict)
    fam: dict[str, str] = field(default_factory=dict)
    child_of_maps: dict[str, set[str]] = field(default_factory=dict)
    fam_of_indi: dict[str, set[str]] = field(default_factory=dict)
    indi_fams: dict[str, set[str]] = field(default_factory=dict)
    indi_famc: dict[str, set[str]] = field(default_factory=dict)
    fam_spouses: dict[str, set[str]] = field(default_factory=dict)
    fam_children: dict[str, set[str]] = field(default_factory=dict)
    fam_husb: dict[str, str] = field(default_factory=dict)
    fam_wife: dict[str, str] = field(default_factory=dict)


def _ref_pointer(ref: Element) -> str:
    """Return the pointer referenced by a CHIL/HUSB/WIFE/FAMS/FAMC line."""
    value: str = ref.get_value() or ""
    return value.split()[0] if value else ""


def build_graph(root: Element) -> Graph:
    """Index *root* into a :class:`Graph`."""
    g: Graph = Graph()
    for child in root.get_child_elements():
        pointer: str = child.get_pointer() or ""
        if not pointer:
            continue
        g.pointers.add(pointer)
        tag: str = child.get_tag()
        if tag == "INDI":
            g.indi[pointer] = tag
            for ref in child.get_child_elements():
                _handle_indi_ref(g, pointer, ref)
        elif tag == "FAM":
            g.fam[pointer] = tag
            fam_spouses: set[str] = set()
            fam_children: set[str] = set()
            for ref in child.get_child_elements():
                _handle_fam_ref(g, pointer, ref, fam_spouses, fam_children)
            g.fam_spouses[pointer] = fam_spouses
            g.fam_children[pointer] = fam_children
    return g


def _handle_indi_ref(g: Graph, pointer: str, ref: Element) -> None:
    ref_tag: str = ref.get_tag()
    ref_ptr: str = _ref_pointer(ref)
    if ref_tag == "FAMS" and ref_ptr:
        g.indi_fams.setdefault(pointer, set()).add(ref_ptr)
    elif ref_tag == "FAMC" and ref_ptr:
        g.indi_famc.setdefault(pointer, set()).add(ref_ptr)


def _handle_fam_ref(
    g: Graph, pointer: str, ref: Element, fam_spouses: set[str], fam_children: set[str]
) -> None:
    ref_tag: str = ref.get_tag()
    ref_ptr: str = _ref_pointer(ref)
    if not ref_ptr:
        return
    if ref_tag == "HUSB":
        g.fam_husb[pointer] = ref_ptr
        fam_spouses.add(ref_ptr)
    elif ref_tag == "WIFE":
        g.fam_wife[pointer] = ref_ptr
        fam_spouses.add(ref_ptr)
    elif ref_tag == "CHIL":
        fam_children.add(ref_ptr)
        g.child_of_maps.setdefault(ref_ptr, set()).add(pointer)
        g.fam_of_indi.setdefault(ref_ptr, set()).add(pointer)
