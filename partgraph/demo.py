"""Answer the demo question from the database, end to end.

  "Find parts similar to Bracket 42. Are we paying different prices for the same
   specification, and have there been quality incidents?"

Usage: uv run python -m partgraph.demo [fixture|dev] [search text]
"""

import sys

from partgraph.business.functions import get_part_360, search_parts
from partgraph.db import connect, get_db_path

dataset = sys.argv[1] if len(sys.argv) > 1 else "fixture"
query = sys.argv[2] if len(sys.argv) > 2 else "Bracket 42"
conn = connect(get_db_path(dataset))

matches = search_parts(conn, query)
if not matches:
    sys.exit(f"No part found for {query!r}")
part = get_part_360(conn, matches[0].part_id)
s = part.summary

print(f"=== {s.name} (key {s.part_key}, rev {s.revision}) ===")
print(f"Spec: {s.material}, " + ", ".join(f"{k.removesuffix('_mm')} {v:g}" for k, v in part.spec.items()))

print("\nLinked source records:")
for r in part.sources:
    print(f"  {r.source_type:7} {r.source_ref:10} as written: {r.as_written!r:20} "
          f"score {r.score:.2f} ({r.decided_by}): {r.reason}")

print("\nPurchases:")
for b in part.purchases:
    print(f"  {b.po_number}  {b.supplier or 'unknown supplier':24} ${b.unit_price:>7.2f} x {b.qty:>5} {b.uom}")

gap = part.price_gap
if gap:
    print(f"\nObserved price gap (lowest: ${gap.lowest_price:.2f} from {gap.lowest_supplier}, {gap.lowest_po}):")
    for line in gap.lines:
        print(f"  {line['po_number']} {line['supplier']}: ${line['gap_per_unit']:.2f}/unit "
              f"x {line['qty']} = ${line['gross']:,.2f}")
    print(f"  Illustrative gross opportunity: ${gap.illustrative_gross_opportunity:,.2f}")
    for caveat in gap.caveats:
        print(f"  * {caveat}")

print("\nQuality incidents:")
for i in part.incidents:
    print(f"  {i.report_id} {i.as_written!r}: {i.defect} ({i.severity})")
    print(f"      supplier: {i.supplier or 'unknown'}; {i.attribution_detail}")

print("\nSimilar parts:")
for sim in part.similar:
    print(f"  {sim.name}: {sim.relationship.upper()}")
    print(f"      agrees on: {', '.join(sim.agrees_on)}")
    if sim.conflicts:
        print(f"      conflicts: {', '.join(sim.conflicts)}")

for caveat in part.caveats:
    print(f"\n* {caveat}")
