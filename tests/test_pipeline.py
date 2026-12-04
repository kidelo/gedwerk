"""Tests for pipeline ordering, idempotency and reference integrity."""

from __future__ import annotations

from datetime import date

from conftest import dump, parse, run

NOW = date(2020, 1, 1)


def test_ordering_individuals_before_families(monkeypatch) -> None:
    import io

    from gedcom.parser import Parser

    from gedwerk.anonymize.pipeline import Anonymizer
    from gedwerk.anonymize.transforms.family import FamilyTransformer
    from gedwerk.anonymize.transforms.individual import IndividualTransformer

    order: list[str] = []
    text = (
        "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1990\n1 FAMS @F1@\n"
        "0 @I2@ INDI\n1 NAME Jane /Doe/\n1 BIRT\n2 DATE 1992\n1 FAMS @F1@\n"
        "0 @F1@ FAM\n1 HUSB @I1@\n1 WIFE @I2@\n1 MARR\n2 DATE 2013\n"
        "0 TRLR\n"
    )
    parser = Parser()
    parser.parse(io.BytesIO(text.encode("utf-8")), strict=False)

    def _wrap(cls, name: str):
        original = cls.transform

        def wrapper(self, root, ctx):
            order.append(name)
            return original(self, root, ctx)

        monkeypatch.setattr(cls, "transform", wrapper)

    _wrap(IndividualTransformer, "IndividualTransformer")
    _wrap(FamilyTransformer, "FamilyTransformer")

    Anonymizer(now=NOW).anonymize(parser.get_root_element())
    # Individual transformers must run before the family transformer.
    assert order.index("IndividualTransformer") < order.index("FamilyTransformer")


def test_idempotent_double_run(pedigree_text: str) -> None:
    first = run(pedigree_text, now=NOW)
    out1 = dump(first)
    # Run the anonymizer again on the already-anonymized tree.
    second = run(out1, now=NOW)
    out2 = dump(second)
    assert out1 == out2


def test_reference_integrity_two_families_pedigree(pedigree_text: str) -> None:
    parser = run(pedigree_text, now=NOW)
    pointers = {c.get_pointer() for c in parser.get_root_element().get_child_elements()}
    dangling: list[tuple[str, str]] = []
    for rec in parser.get_root_element().get_child_elements():
        for child in rec.get_child_elements():
            if child.get_tag() in {"FAMS", "FAMC", "HUSB", "WIFE", "CHIL"}:
                target = child.get_value()
                if target and target not in pointers:
                    dangling.append((rec.get_pointer(), child.get_tag()))
    assert dangling == [], f"dangling references: {dangling}"


def test_sources_notes_preserved(pedigree_text: str) -> None:
    parser = run(pedigree_text, now=NOW)
    tokens_before = {
        c.get_tag() for c in parse(pedigree_text).get_root_element().get_child_elements()
    }
    tokens_after = {c.get_tag() for c in parser.get_root_element().get_child_elements()}
    # Source and standalone NOTE records are now removed by the sensitive sweep.
    assert "SOUR" in tokens_before
    assert "NOTE" in tokens_before
    assert "SOUR" not in tokens_after
    assert "NOTE" not in tokens_after


def test_orphan_obje_records_removed(pedigree_text: str) -> None:
    parser = run(pedigree_text, now=NOW)
    root = parser.get_root_element()
    root_obje_tags = [
        (c.get_pointer(), c.get_tag()) for c in root.get_child_elements() if c.get_tag() == "OBJE"
    ]
    # Any OBJE records left must still be referenced somewhere.
    pointers = {c.get_pointer() for c in root.get_child_elements() if c.get_pointer()}
    for rec in root.get_child_elements():
        for child in rec.get_child_elements():
            if child.get_tag() == "OBJE" and child.get_value() not in pointers:
                raise AssertionError(f"OBJE ref {child.get_value()} points to a missing record")
    # The wedding photo (referenced only by the private individual I3) is gone.
    out = dump(parser)
    assert "wedding-john-mary.jpg" not in out
    assert root_obje_tags == []
