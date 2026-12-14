"""Tests for the synthetic data generator.

The most important one: the answer key must never leak into the data the matcher sees.
"""

import csv
from dataclasses import replace
from pathlib import Path

import pytest

from partgraph.generate.dataset import CONFIGS, generate

PACKAGE_DIR = Path(__file__).parent.parent / "partgraph"


@pytest.fixture
def fixture_dataset(tmp_path):
    """Generate the fixture into a temp folder so tests never touch the real data/."""
    generate(CONFIGS["fixture"], data_root=tmp_path / "data", eval_root=tmp_path / "evaluation")
    return tmp_path


def read_csv(path: Path) -> list[dict]:
    with path.open() as f:
        return list(csv.DictReader(f))


def test_no_hidden_part_keys_in_source_data(fixture_dataset):
    """Hidden true-part keys (e.g. 'TP-0042') must not appear anywhere in data/, including PDFs."""
    truth = read_csv(fixture_dataset / "evaluation" / "fixture" / "true_parts.csv")
    hidden_keys = [row["key"].encode() for row in truth]
    data_files = [p for p in (fixture_dataset / "data").rglob("*") if p.is_file()]
    assert data_files, "generator produced no data files"
    for path in data_files:
        content = path.read_bytes()
        for key in hidden_keys:
            assert key not in content, f"hidden key {key!r} leaked into {path.name}"
        assert b"true_part_key" not in content, f"answer-key column leaked into {path.name}"


def test_pipeline_code_never_reads_the_answer_key():
    """Only the generator and the evaluator may refer to evaluation/ or the hidden world model."""
    allowed = {"generate", "evaluate"}
    for path in PACKAGE_DIR.rglob("*.py"):
        if path.relative_to(PACKAGE_DIR).parts[0] in allowed:
            continue
        source = path.read_text()
        assert "evaluation" not in source, f"{path} refers to evaluation/"
        assert "generate.world" not in source, f"{path} imports the hidden world model"


def test_every_source_record_has_an_answer(fixture_dataset):
    data = fixture_dataset / "data" / "fixture"
    truth = read_csv(fixture_dataset / "evaluation" / "fixture" / "ground_truth.csv")
    answered = {(t["source_type"], t["source_ref"]) for t in truth}
    erp = {("erp", r["po_number"]) for r in read_csv(data / "erp_purchase_orders.csv")}
    quality = {("quality", r["report_id"]) for r in read_csv(data / "quality_reports.csv")}
    specs = {("spec", p.stem) for p in (data / "specs").glob("*.pdf")}
    assert erp | quality | specs == answered


def test_same_seed_gives_identical_files(tmp_path):
    for run in ("a", "b"):
        generate(CONFIGS["fixture"], data_root=tmp_path / run / "data",
                 eval_root=tmp_path / run / "evaluation")
    a_csv = (tmp_path / "a/data/fixture/erp_purchase_orders.csv").read_text()
    b_csv = (tmp_path / "b/data/fixture/erp_purchase_orders.csv").read_text()
    assert a_csv == b_csv
    for pdf in (tmp_path / "a/data/fixture/specs").glob("*.pdf"):
        assert pdf.read_bytes() == (tmp_path / "b/data/fixture/specs" / pdf.name).read_bytes()


def test_different_seed_gives_different_data(tmp_path):
    other = replace(CONFIGS["fixture"], seed=7)
    generate(CONFIGS["fixture"], data_root=tmp_path / "a", eval_root=tmp_path / "ea")
    generate(other, data_root=tmp_path / "b", eval_root=tmp_path / "eb")
    assert ((tmp_path / "a/fixture/erp_purchase_orders.csv").read_text()
            != (tmp_path / "b/fixture/erp_purchase_orders.csv").read_text())


def test_bracket_42_story_is_present(fixture_dataset):
    erp = read_csv(fixture_dataset / "data" / "fixture" / "erp_purchase_orders.csv")
    by_number = {r["part_number"]: r for r in erp}
    assert by_number["BRK-0042"]["unit_price"] == "40.00"
    assert by_number["BRK-0042"]["qty"] == "1000"
    assert by_number["BKT42-B"]["unit_price"] == "25.00"
    assert "5mm" in by_number["BRK42 HD"]["description"]   # the look-alike trap
