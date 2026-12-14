"""Usage: uv run python -m partgraph.ingest [fixture|dev|test]"""

import sys
from pathlib import Path

from partgraph.db import connect, get_db_path, init_db
from partgraph.ingest.loaders import ingest_dataset

dataset = sys.argv[1] if len(sys.argv) > 1 else "fixture"
db_path = get_db_path(dataset)
with connect(db_path) as conn:
    init_db(conn)
    for result in ingest_dataset(conn, Path("data") / dataset):
        print(result)
    total = conn.execute("SELECT COUNT(*) FROM raw_records").fetchone()[0]
print(f"raw_records in {db_path}: {total}")
