"""Business functions: right numbers, honest caveats, and read-only."""

import pytest

from partgraph.business.functions import (
    Purchase,
    _price_gap,
    find_similar_parts,
    get_part_360,
    price_gaps,
    search_parts,
    supplier_quality_summary,
)
from partgraph.db import connect, init_db
from partgraph.extract.spec_parser import extract_all_specs
from partgraph.generate.dataset import CONFIGS, generate
from partgraph.ingest.loaders import ingest_dataset
from partgraph.match.resolve import resolve


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("biz")
    generate(CONFIGS["fixture"], data_root=tmp / "data", eval_root=tmp / "evaluation")
    c = connect(tmp / "test.db")
    init_db(c)
    ingest_dataset(c, tmp / "data" / "fixture")
    extract_all_specs(c)
    resolve(c)
    return c


def bracket_42(conn):
    return next(p for p in search_parts(conn, "Bracket 42") if p.part_key == "BRK-42")


@pytest.mark.parametrize("query", ["brk42", "BRK-0042", "BKT42-B", "Bracket 42 Rev B"])
def test_search_finds_bracket_42_from_any_spelling(conn, query):
    results = search_parts(conn, query)
    assert results[0].part_key == "BRK-42"
    assert "BRK-42-HD" in [r.part_key for r in results]     # the variant is listed, ranked lower


def test_search_by_category_word(conn):
    assert all(p.category == "housing" for p in search_parts(conn, "housing"))
    assert search_parts(conn, "housing")


def test_bracket_42_answer_end_to_end(conn):
    part = get_part_360(conn, bracket_42(conn).part_id)

    assert part.price_gap.illustrative_gross_opportunity == 15000.0
    assert part.price_gap.lowest_price == 25.0               # not $22: the 5 mm part is never compared

    incidents = {i.as_written: i for i in part.incidents}
    assert incidents["brk42"].attribution == "lot"
    assert incidents["brk42"].supplier == "halvorsen steel works"
    assert incidents["bracket 42"].attribution == "none"     # uncertainty shown, not guessed
    assert incidents["bracket 42"].supplier is None

    similar = {s.name: s for s in part.similar}
    assert similar["Bracket 42 HD"].relationship == "similar, not interchangeable"
    assert any("thickness 3 vs 5" in c for c in similar["Bracket 42 HD"].conflicts)


def test_part_360_carries_provenance(conn):
    part = get_part_360(conn, bracket_42(conn).part_id)
    po = next(s for s in part.sources if s.as_written == "BRK-0042")
    assert po.source_file.endswith("erp_purchase_orders.csv")
    assert po.content_hash and po.loaded_at and po.reason


def test_price_gaps_sorted_and_include_bracket_42(conn):
    gaps = price_gaps(conn)
    values = [g.illustrative_gross_opportunity for g in gaps]
    assert values == sorted(values, reverse=True)
    assert any(g.part_name == "Bracket 42" and g.illustrative_gross_opportunity == 15000 for g in gaps)
    assert all("Not realized savings" in g.caveats[0] for g in gaps)


def test_different_currency_or_unit_is_excluded_not_converted(conn):
    buys = [Purchase("PO-1", "X", "a", 40.0, "USD", 100, "EA", "2026-01-01", "L1"),
            Purchase("PO-2", "X", "b", 25.0, "EUR", 100, "EA", "2026-01-01", "L2"),
            Purchase("PO-3", "X", "c", 30.0, "USD", 100, "BOX", "2026-01-01", "L3")]
    gap = _price_gap(conn, -1, "X", buys)
    assert gap is None                                       # only one comparable purchase left
    buys.append(Purchase("PO-4", "X", "d", 35.0, "USD", 100, "PCS", "2026-01-01", "L4"))
    gap = _price_gap(conn, -1, "X", buys)
    assert gap.lowest_price == 35.0 and gap.illustrative_gross_opportunity == 500.0
    assert any("PO-2" in c and "PO-3" in c for c in gap.caveats)


def test_supplier_rate_uses_matching_numerator_and_denominator(conn):
    for s in supplier_quality_summary(conn):
        if s.lots_received:
            assert s.incidents_per_100_lots == round(s.incidents_confirmed_by_lot / s.lots_received * 100, 1)
        assert any("not that the supplier caused it" in c for c in s.caveats)
    halvorsen = supplier_quality_summary(conn, "HALVORSEN STEEL")   # any alias works
    assert len(halvorsen) == 1 and halvorsen[0].incidents_confirmed_by_lot >= 1


def test_similar_parts_never_include_the_part_itself(conn):
    pid = bracket_42(conn).part_id
    assert pid not in [s.part_id for s in find_similar_parts(conn, pid)]


def test_business_functions_are_read_only(conn):
    def snapshot():
        return [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in
                ("raw_records", "canonical_parts", "record_links", "review_queue", "review_decisions")]
    before = snapshot()
    pid = bracket_42(conn).part_id
    search_parts(conn, "brk42"); get_part_360(conn, pid); find_similar_parts(conn, pid)
    price_gaps(conn); supplier_quality_summary(conn)
    assert snapshot() == before
