"""Tests for the ``gedwerk.diff`` feature (record-level, identity-based)."""

from __future__ import annotations

import io
import json

from gedcom.parser import Parser

from gedwerk.diff import diff_roots
from gedwerk.diff.model import ChangeKind


def parse(text: str):
    p = Parser()
    p.parse(io.BytesIO(text.encode("utf-8")), strict=False)
    return p.get_root_element()


JOHN = "0 @I1@ INDI\n1 NAME John /Doe/\n1 SEX M\n1 BIRT\n2 DATE 1900\n"
MARY = "0 @I2@ INDI\n1 NAME Mary /Doe/\n1 SEX F\n1 BIRT\n2 DATE 1905\n1 DEAT\n2 DATE 1990\n"


def test_identical_no_changes() -> None:
    assert diff_roots(parse(JOHN), parse(JOHN)).has_changes is False
    assert len(diff_roots(parse(JOHN), parse(JOHN))) == 0


def test_renumber_is_not_a_change() -> None:
    """Pointer scheme may differ across files; identities must still match."""
    old = "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1900\n"
    new = "0 @Z100@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1900\n"
    assert diff_roots(parse(old), parse(new)).has_changes is False


def test_case_and_whitespace_are_not_changes() -> None:
    old = "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1900\n"
    new = "0 @I9@ INDI\n1 NAME  john   /Doe/\n1 BIRT\n2 DATE 1900\n"
    assert diff_roots(parse(old), parse(new)).has_changes is False


def test_death_date_is_a_changed_field() -> None:
    old = "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1980\n"
    new = "0 @Z1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1991\n"
    result = diff_roots(parse(old), parse(new))
    assert len(result.changed) == 1
    change = result.changed[0]
    assert change.record == "INDI"
    assert change.kind is ChangeKind.CHANGED
    assert change.identity == {"name": "john /doe/", "birth": 1900}
    fields = {f[0]: f for f in change.fields}
    assert fields["death"][1] == "1980" and fields["death"][2] == "1991"


def test_added_individual() -> None:
    old = JOHN
    new = JOHN + MARY
    result = diff_roots(parse(old), parse(new))
    assert len(result.added) == 1
    assert result.added[0].record == "INDI"
    assert result.added[0].kind is ChangeKind.ADDED


def test_removed_individual() -> None:
    result = diff_roots(parse(JOHN + MARY), parse(JOHN))
    assert len(result.removed) == 1
    assert result.removed[0].record == "INDI"
    assert result.removed[0].kind is ChangeKind.REMOVED


def test_child_added_is_a_family_change() -> None:
    old = JOHN + MARY + "0 @F1@ FAM\n1 HUSB @I1@\n1 WIFE @I2@\n1 MARR\n2 DATE 1930\n"
    kid = "0 @I3@ INDI\n1 NAME Kid /Doe/\n1 BIRT\n2 DATE 1940\n"
    fam = "0 @F1@ FAM\n1 HUSB @I1@\n1 WIFE @I2@\n1 CHIL @I3@\n1 MARR\n2 DATE 1930\n"
    new = JOHN + MARY + kid + fam
    result = diff_roots(parse(old), parse(new))
    # The child is a new individual; the (unchanged) couple's family gains it.
    assert len(result.added) == 1 and result.added[0].record == "INDI"
    fam = [c for c in result.changed if c.record == "FAM"]
    assert len(fam) == 1
    names = {f[0] for f in fam[0].fields}
    assert "children" in names


def test_marr_date_change_is_a_family_change() -> None:
    old = JOHN + MARY + "0 @F1@ FAM\n1 HUSB @I1@\n1 WIFE @I2@\n1 MARR\n2 DATE 1930\n"
    new = JOHN + MARY + "0 @F1@ FAM\n1 HUSB @I1@\n1 WIFE @I2@\n1 MARR\n2 DATE 1932\n"
    result = diff_roots(parse(old), parse(new))
    fam = [c for c in result.changed if c.record == "FAM"]
    assert len(fam) == 1
    assert any(f[0] == "marr" for f in fam[0].fields)


def test_json_shape() -> None:
    old = JOHN
    new = JOHN + MARY
    data = diff_roots(parse(old), parse(new)).to_dict()
    assert set(data) == {"added", "removed", "changed"}
    assert json.loads(json.dumps(data)) == data


def test_diff_change_to_dict_fields() -> None:
    old = "0 @I1@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1980\n"
    new = "0 @Z@ INDI\n1 NAME John /Doe/\n1 BIRT\n2 DATE 1900\n1 DEAT\n2 DATE 1991\n"
    d = diff_roots(parse(old), parse(new)).to_dict()
    entry = d["changed"][0]
    assert entry["kind"] == "changed"
    assert entry["record"] == "INDI"
    field = entry["fields"][0]
    assert set(field) == {"name", "old", "new"}


ANON_OLD = (
    "0 @I1@ INDI\n1 NAME Jens /ROGER/\n1 SEX M\n1 BIRT\n2 DATE 1950\n"
    "0 @I2@ INDI\n1 NAME Anna /BECK/\n1 SEX F\n1 BIRT\n2 DATE 1952\n"
    "0 @F1@ FAM\n1 HUSB @I1@\n1 WIFE @I2@\n1 MARR\n2 DATE 1978\n"
)
ANON_NEW = (
    "0 @I1@ INDI\n1 NAME J.R.\n1 SEX M\n1 FAMS @F1@\n1 REFN @I1@\n"
    "0 @I2@ INDI\n1 NAME A.B.\n1 SEX F\n1 FAMS @F1@\n1 REFN @I2@\n"
    "0 @F1@ FAM\n1 HUSB @I1@\n1 WIFE @I2@\n"
)


def test_anonymized_rename_is_a_change_not_add_remove() -> None:
    result = diff_roots(parse(ANON_OLD), parse(ANON_NEW))
    # The two individuals are reported as a rename (CHANGED, name field), NOT removed + added.
    assert len(result.removed) == 0, [c.__dict__ for c in result.removed]
    assert len(result.added) == 0, [c.__dict__ for c in result.added]
    # Family identity change expected (from a name → anonymized initials)
    indi = [c for c in result.changed if c.record == "INDI"]
    assert len(indi) == 2
    for c in indi:
        assert [f[0] for f in c.fields] == ["name"]
    # The family's identity changed too; it should collapse to a single CHANGED (families) entry,
    # not a remove+add pair.
    fam = [c for c in result.changed if c.record == "FAM"]
    assert len(fam) == 1, [c.__dict__ for c in fam]
