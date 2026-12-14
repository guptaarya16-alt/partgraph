"""Usage: uv run python -m partgraph.generate [fixture|dev|test|all]"""

import sys

from partgraph.generate.dataset import CONFIGS, generate

names = sys.argv[1:] or ["fixture"]
if names == ["all"]:
    names = list(CONFIGS)
for name in names:
    counts = generate(CONFIGS[name])
    print(f"{name}: " + ", ".join(f"{k}={v}" for k, v in counts.items()))
