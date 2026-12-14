"""Ingest must be safe to repeat, keep history, and reject broken file structures."""

import csv
import json

import pytest

from partgraph.db import connect, init_db
from partgraph.generate.dataset import CONFIGS, generate
from partgraph.ingest.loaders import (
    MissingColumnsError,
    ingest_dataset,
    latest_raw_records,
    load_erp_csv,
)


@pytest.fixture
def setup(tmp_path):
    generate(CONFIGS["fixture"], data_root=tmp_path / "data", eval_root=tmp_path / "evaluation")
    conn = connect(tmp_path / "test.db")
    init_db(conn)
    return conn, tmp_path / "data" / "fixture"


def count(conn, source_type=None):
    if source_type:
        return conn.execute("SELECT COUNT(*) FROM raw_records WHERE source_type = ?",
                            (source_type,)).fetchone()[0]
    return conn.execute("SELECT COUNT(*) FROM raw_records").fetchone()[0]


def test_reingest_creates_no_duplicates(setup):
    conn, data_dir = setup
    first = ingest_dataset(conn, data_dir)
    total = count(conn)
    second = ingest_dataset(conn, data_dir)
    assert count(conn) == total
    assert sum(r.inserted for r in second) == 0
    assert sum(r.skipped for r in second) == sum(r.inserted for r in first)


def test_changed_row_is_new_version_and_old_is_kept(setup):
    conn, data_dir = setup
    erp_file = data_dir / "erp_purchase_orders.csv"
    load_erp_csv(conn, erp_file)
    before = count(conn, "erp")

    # The customer re-sends the export with one price corrected.
    rows = list(csv.DictReader(erp_file.open()))
    target = next(r for r in rows if r["part_number"] == "BRK-0042")
    target["unit_price"] = "38.50"
    with erp_file.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    result = load_erp_csv(conn, erp_file)

    assert result.inserted == 1                  # only the changed row is new
    assert count(conn, "erp") == before + 1      # old version still there
    latest = {r["source_ref"]: json.loads(r["payload"]) for r in latest_raw_records(conn, "erp")}
    assert latest[target["po_number"]]["unit_price"] == "38.50"
    assert len(latest) == before                 # one current version per purchase order


def test_file_missing_required_column_is_rejected_whole(setup):
    conn, data_dir = setup
    broken = data_dir / "broken.csv"
    broken.write_text("po_number,part_number,description\nPO-1,BRK-0042,bracket\n")
    with pytest.raises(MissingColumnsError, match="unit_price"):
        load_erp_csv(conn, broken)
    assert count(conn) == 0


def test_raw_values_are_stored_exactly_as_read(setup):
    conn, data_dir = setup
    load_erp_csv(conn, data_dir / "erp_purchase_orders.csv")
    payloads = [json.loads(r["payload"]) for r in latest_raw_records(conn, "erp")]
    po = next(p for p in payloads if p["part_number"] == "BKT42-B")
    assert po["description"] == "MTG BRKT STL 3MM REV B"   # not cleaned or normalized
    assert po["unit_price"] == "25.00"                     # still text, exactly as in the file


def test_pdf_is_registered_by_byte_fingerprint(setup):
    conn, data_dir = setup
    ingest_dataset(conn, data_dir)
    pdf_count = len(list((data_dir / "specs").glob("*.pdf")))
    assert count(conn, "spec") == pdf_count
    row = latest_raw_records(conn, "spec")[0]
    payload = json.loads(row["payload"])
    assert row["content_hash"] == payload["sha256"]
    assert payload["file_path"].endswith(".pdf")
