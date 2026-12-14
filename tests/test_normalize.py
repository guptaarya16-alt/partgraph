"""Normalization: many spellings -> one vocabulary, and 'unknown' instead of guesses."""

import pytest

from partgraph.match.normalize import (
    Material,
    group_supplier_names,
    normalize_material,
    normalize_part_number,
    parse_description,
)


@pytest.mark.parametrize("text, key, revision", [
    ("BRK-0042", "BRK-42", None),
    ("brk42", "BRK-42", None),
    ("BKT42-B", "BRK-42", "B"),
    ("Bracket 42 Rev B", "BRK-42", "B"),
    ("BRK-0042-B", "BRK-42", "B"),
    ("bracket 42 (S275)", "BRK-42", None),
    ("Bolt 242 Rev C", "FST-242", "C"),
    ("hsg350", "HSG-350", None),
])
def test_part_number_variants_share_one_key(text, key, revision):
    part = normalize_part_number(text)
    assert (part.key, part.revision) == (key, revision)


@pytest.mark.parametrize("text", ["BRK-0042-HD", "BRK42 HD", "Bracket 42 HD"])
def test_variant_suffix_is_kept_as_a_different_part(text):
    assert normalize_part_number(text).key == "BRK-42-HD"


@pytest.mark.parametrize("text", ["", None, "MISC", "TBD", "unknown part, label missing"])
def test_unidentifiable_references_return_none(text):
    assert normalize_part_number(text) is None


@pytest.mark.parametrize("text, family, grade", [
    ("S275 steel", "steel", "S275"),
    ("STL", "steel", None),
    ("SS304", "stainless", "304"),
    ("304 stainless steel", "stainless", "304"),
    ("AL 6061-T6", "aluminum", "6061"),
    ("PA6 nylon", "nylon", None),
    ("grade 8.8 steel", "steel", "8.8"),
])
def test_material_family_and_grade(text, family, grade):
    assert normalize_material(text) == Material(family, grade)


def test_unknown_grade_is_compatible_but_different_family_conflicts():
    s275, steel, stainless = Material("steel", "S275"), Material("steel", None), Material("stainless", "304")
    assert not steel.conflicts_with(s275)          # 'STL' could be S275: no evidence against
    assert stainless.conflicts_with(s275)          # different family: a real conflict
    assert Material("steel", "4140").conflicts_with(s275)   # both grades known, different


def test_description_reads_labelled_sizes_and_units():
    found = parse_description("MTG BRKT STL S275 T=0.118 in 60x120 4 holes")
    assert found["category"] == "bracket"
    assert found["thickness_mm"] == 3.0
    assert (found["width_mm"], found["length_mm"]) == (60.0, 120.0)
    assert found["hole_count"] == 4


def test_unlabelled_size_is_not_guessed():
    found = parse_description("MTG BRKT STL 3MM REV B")   # 3MM of what? thickness? unknown.
    assert found["thickness_mm"] is None
    assert found["revision"] == "B"


def test_supplier_spellings_group_together_without_merging_different_suppliers():
    mapping = group_supplier_names([
        "Halvorsen Steel Works", "HALVORSEN STEEL", "Halvorsen Stl Wks",
        "Ulmer & Finch Metals", "Ulmer and Finch", "Bayline Fab", "BAYLINE FABRICATION LLC",
    ])
    assert len({mapping[n] for n in ["Halvorsen Steel Works", "HALVORSEN STEEL", "Halvorsen Stl Wks"]}) == 1
    assert mapping["Ulmer & Finch Metals"] == mapping["Ulmer and Finch"]
    assert mapping["Bayline Fab"] == mapping["BAYLINE FABRICATION LLC"]
    assert mapping["Bayline Fab"] != mapping["Halvorsen Steel Works"]
