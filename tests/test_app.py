"""The dashboard renders without errors, and a review decision made in it is saved and applied."""

from dataclasses import replace

import pytest
from streamlit.testing.v1 import AppTest

from partgraph.db import connect, init_db
from partgraph.extract.spec_parser import extract_all_specs
from partgraph.generate.dataset import CONFIGS, generate
from partgraph.ingest.loaders import ingest_dataset
from partgraph.match.resolve import resolve


@pytest.fixture
def app_db(tmp_path, monkeypatch):
    """A dev-sized dataset (it has review items) in a temp database, used by the app via PARTGRAPH_DB."""
    config = replace(CONFIGS["dev"], name="apptest")
    generate(config, data_root=tmp_path / "data", eval_root=tmp_path / "evaluation")
    db_path = tmp_path / "app.db"
    conn = connect(db_path)
    init_db(conn)
    ingest_dataset(conn, tmp_path / "data" / "apptest")
    extract_all_specs(conn)
    resolve(conn)
    monkeypatch.setenv("PARTGRAPH_DB", str(db_path))
    return conn


def run_app():
    at = AppTest.from_file("../app.py", default_timeout=60)   # relative to this test file
    at.run()
    assert not at.exception, at.exception
    return at


def test_dashboard_renders_all_tabs(app_db):
    at = run_app()
    labels = [m.label for m in at.metric]
    assert "Price-gap opportunities" in labels and "Pending reviews" in labels
    assert len(at.tabs) == 5
    text = " ".join(str(e.value) for e in at.markdown) + " ".join(str(e.body) for e in at.error)
    assert "SIMILAR, NOT INTERCHANGEABLE" in text        # Bracket 42's 5 mm look-alike on Part 360


def test_review_decision_from_the_dashboard_is_saved_and_applied(app_db):
    pending_before = app_db.execute("SELECT COUNT(*) FROM review_queue").fetchone()[0]
    assert pending_before > 0
    at = run_app()
    accept = next(b for b in at.button if b.label.startswith("Accept"))
    accept.click().run()
    assert not at.exception, at.exception
    decisions = app_db.execute("SELECT decision FROM review_decisions").fetchall()
    assert [d[0] for d in decisions] == ["accepted"]
    linked = app_db.execute("SELECT COUNT(*) FROM record_links WHERE decided_by = 'human'").fetchone()[0]
    assert linked == 1


def test_chat_tab_explains_itself_when_no_model_is_available(app_db, monkeypatch):
    """Without Ollama the dashboard still works and the chat tab says what to do (no crash)."""
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:9")     # nothing listens here
    at = run_app()
    assert any("Ollama" in w.value for w in at.warning)
