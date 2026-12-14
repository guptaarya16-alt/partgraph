"""Run every step for one dataset: generate (if needed), ingest, extract, match.

Usage: uv run python -m partgraph.pipeline [fixture|dev|test]

Safe to re-run: ingest skips what's already loaded, and matching replays saved
review decisions, so a reviewer's work is never lost.
"""

import sys
from pathlib import Path

from partgraph.db import connect, get_db_path, init_db
from partgraph.extract.spec_parser import extract_all_specs
from partgraph.generate.dataset import CONFIGS, generate
from partgraph.ingest.loaders import ingest_dataset
from partgraph.match.resolve import resolve


def run(dataset: str) -> dict:
    data_dir = Path("data") / dataset
    if not (data_dir / "erp_purchase_orders.csv").exists():
        generate(CONFIGS[dataset])
    conn = connect(get_db_path(dataset))
    init_db(conn)
    loaded = ingest_dataset(conn, data_dir)
    specs = extract_all_specs(conn)
    counts = resolve(conn)
    conn.close()
    return {"new_records": sum(r.inserted for r in loaded), "specs": specs, **counts}


if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "dev"
    print(f"{name}: {run(name)}")
