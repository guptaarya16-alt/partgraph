"""Usage: uv run python -m partgraph.match [fixture|dev|test]"""

import sys

from partgraph.db import connect, get_db_path, init_db
from partgraph.match.config import DEFAULT_CONFIG
from partgraph.match.resolve import resolve

dataset = sys.argv[1] if len(sys.argv) > 1 else "fixture"
with connect(get_db_path(dataset)) as conn:
    init_db(conn)
    counts = resolve(conn)
print(f"{dataset} (matcher {DEFAULT_CONFIG.version}): {counts['parts']} canonical parts | "
      f"{counts['new_part']} founded parts, {counts['linked']} auto/human links, "
      f"{counts['review']} to review, {counts['unmatched']} unmatched")
