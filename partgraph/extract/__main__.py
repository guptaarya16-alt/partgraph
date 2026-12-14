"""Usage: uv run python -m partgraph.extract [fixture|dev|test]"""

import sys

from partgraph.db import connect, get_db_path, init_db
from partgraph.extract.spec_parser import extract_all_specs

dataset = sys.argv[1] if len(sys.argv) > 1 else "fixture"
with connect(get_db_path(dataset)) as conn:
    init_db(conn)
    counts = extract_all_specs(conn)
print(f"{dataset}: {counts['valid']} specs valid, {counts['flagged']} flagged for problems")
