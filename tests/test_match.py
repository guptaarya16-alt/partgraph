"""Matching rules: spec veto, no chaining, missing != mismatch, review routing,
persistent human decisions, nothing dropped, and the Bracket 42 answer end to end."""

import pytest

from partgraph.db import connect, init_db
from partgraph.extract.spec_parser import extract_all_specs
from partgraph.generate.dataset import CONFIGS, generate
from partgraph.ingest.loaders import ingest_dataset
from partgraph.match.config import DEFAULT_CONFIG
from partgraph.match.features import RecordFeatures
from partgraph.match.normalize import Material
from partgraph.match.resolve import record_decision, resolve, route
from partgraph.match.scoring import Comparison, PartProfile, compare


def record(raw_id, key="BRK-42", thickness=None, material=None, source_type="erp", lot=None):
    return RecordFeatures(
        raw_id=raw_id, source_type=source_type, source_ref=f"R{raw_id}", raw_identifier=key,
        part_key=key, revision=None, category="bracket", material=material,
        dims={"thickness_mm": thickness} if thickness else {}, lot=lot, text="bracket 42")


# ---------- Unit rules ----------

def test_spec_conflict_vetoes_even_with_identical_part_number():
    part = PartProfile.from_seed(record(1, thickness=3.0))
    result = compare(record(2, thickness=5.0), part, DEFAULT_CONFIG)
    assert result.vetoed
    assert any("thickness" in c for c in result.conflicting)


def test_missing_value_is_not_a_mismatch():
    part = PartProfile.from_seed(record(1, thickness=3.0, material=Material("steel", "S275")))
    result = compare(record(2, thickness=None, material=Material("steel", None)), part, DEFAULT_CONFIG)
    assert not result.vetoed
    assert result.score >= DEFAULT_CONFIG.auto_link_threshold


def test_no_blind_chaining():
    """A (3 mm) + B (thickness unknown) form a part; C (5 mm) looks like B but conflicts with A."""
    part = PartProfile.from_seed(record(1, thickness=3.0))
    part.add(record(2, thickness=None))
    assert compare(record(3, thickness=5.0), part, DEFAULT_CONFIG).vetoed


def test_variant_suffix_is_a_conflict():
    part = PartProfile.from_seed(record(1, key="HSG-350-HD"))
    assert compare(record(2, key="HSG-350"), part, DEFAULT_CONFIG).vetoed


def test_near_tie_between_two_candidates_goes_to_review():
    a, b = PartProfile.from_seed(record(1)), PartProfile.from_seed(record(2))
    comparisons = [Comparison(a, 0.93, [], []), Comparison(b, 0.91, [], [])]
    outcome = route(record(3), comparisons, DEFAULT_CONFIG)
    assert outcome.kind == "review"
    assert "close call" in outcome.reason


def test_mid_score_goes_to_review():
    part = PartProfile.from_seed(record(1))
    outcome = route(record(2), [Comparison(part, 0.7, [], [])], DEFAULT_CONFIG)
    assert outcome.kind == "review"


def test_quality_report_never_founds_a_part():
    outcome = route(record(5, key="BRK-999", source_type="quality"), [], DEFAULT_CONFIG)
    assert outcome.kind == "unmatched"


# ---------- Whole pipeline on the fixture ----------

@pytest.fixture
def conn(tmp_path):
    generate(CONFIGS["fixture"], data_root=tmp_path / "data", eval_root=tmp_path / "evaluation")
    c = connect(tmp_path / "test.db")
    init_db(c)
    ingest_dataset(c, tmp_path / "data" / "fixture")
    extract_all_specs(c)
    resolve(c)
    return c


def link_of(conn, po_number):
    return conn.execute(
        """SELECT l.*, p.part_key FROM record_links l JOIN raw_records r USING (raw_id)
           JOIN canonical_parts p USING (part_id)
           WHERE r.source_type = 'erp' AND json_extract(r.payload, '$.part_number') = ?""",
        (po_number,)).fetchone()


def find_part(conn, part_key):
    """The part with this key founded first (spec sheets are processed first)."""
    return conn.execute("SELECT * FROM canonical_parts WHERE part_key = ? ORDER BY part_id",
                        (part_key,)).fetchone()


def test_every_record_is_linked_reviewed_or_reported(conn):
    total = conn.execute("SELECT COUNT(*) FROM raw_records").fetchone()[0]
    accounted = sum(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                    for t in ("record_links", "review_queue", "unmatched_records"))
    assert accounted == total
    reasons = [r[0] for r in conn.execute("SELECT reason FROM unmatched_records")]
    assert reasons and all(reasons)        # every unmatched record says why


def test_bracket_42_lookalike_is_never_merged(conn):
    assert link_of(conn, "BRK-0042")["part_key"] == "BRK-42"
    assert link_of(conn, "BRK42 HD")["part_key"] == "BRK-42-HD"


def test_human_decisions_persist_across_reruns(conn):
    bracket = find_part(conn, "BRK-42")
    raw_id = link_of(conn, "BKT42-B")["raw_id"]

    bracket_seed = bracket["seed_raw_id"]

    def seed_of_linked_part(po):
        return conn.execute("SELECT seed_raw_id FROM canonical_parts WHERE part_id = ?",
                            (link_of(conn, po)["part_id"],)).fetchone()[0]

    record_decision(conn, raw_id, bracket["part_id"], "rejected", "different drawing per buyer")
    resolve(conn)
    # Rejected: it is no longer in Bracket 42 (it founds its own part instead).
    assert seed_of_linked_part("BKT42-B") != bracket_seed

    bracket = find_part(conn, "BRK-42")   # part IDs are rebuilt each run; look it up again
    record_decision(conn, raw_id, bracket["part_id"], "accepted", "confirmed by engineering")
    resolve(conn)
    resolve(conn)                          # and again: the decision still holds
    link = link_of(conn, "BKT42-B")
    assert link["part_key"] == "BRK-42"
    assert link["decided_by"] == "human"
    assert link["reviewer_note"] == "confirmed by engineering"


def test_only_latest_spec_version_is_matched(conn, tmp_path):
    """A re-sent, changed spec PDF is stored as a new version; matching must use only the newest."""
    from partgraph.extract.spec_parser import extract_all_specs
    from partgraph.ingest.loaders import load_spec_pdfs
    from partgraph.match.features import spec_features
    spec_dir = next(tmp_path.glob("data/fixture/specs"))
    before = len(spec_features(conn))
    pdf = sorted(spec_dir.glob("*.pdf"))[0]
    pdf.write_bytes(pdf.read_bytes() + b"\n% re-sent")       # same content, new bytes
    load_spec_pdfs(conn, spec_dir)
    extract_all_specs(conn)
    assert conn.execute("SELECT COUNT(*) FROM raw_records WHERE source_type='spec'").fetchone()[0] == before + 1
    assert len(spec_features(conn)) == before
