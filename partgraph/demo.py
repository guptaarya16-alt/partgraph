"""Answer the demo question from the database, end to end.

  "Find parts similar to Bracket 42. Are we paying different prices for the same
   specification, and have there been quality incidents?"

Usage: uv run python -m partgraph.demo [fixture|dev] [PART-KEY]
"""

import json
import sys

from partgraph.business.part360 import (
    find_part,
    find_similar_parts,
    incidents,
    linked_records,
    price_gap,
    purchases,
)
from partgraph.db import connect, get_db_path

dataset = sys.argv[1] if len(sys.argv) > 1 else "fixture"
part_key = sys.argv[2] if len(sys.argv) > 2 else "BRK-42"
conn = connect(get_db_path(dataset))

part = find_part(conn, part_key)
if part is None:
    sys.exit(f"No canonical part with key {part_key}")
pid = part["part_id"]

print(f"=== {part['display_name']} (key {part['part_key']}, rev {part['revision']}) ===")
sizes = ", ".join(f"{c.removesuffix('_mm')} {part[c]:g} mm" for c in
                  ("thickness_mm", "width_mm", "length_mm") if part[c] is not None)
print(f"Spec: {part['material']}, {sizes}, {part['hole_count']} holes\n")

print("Linked source records (SIMULATED DATA):")
for r in linked_records(conn, pid):
    payload = json.loads(r["payload"])
    as_written = payload.get("part_number") or payload.get("part_reference") or r["source_ref"]
    reason = json.loads(r["signals"])["reason"]
    print(f"  {r['source_type']:7} {r['source_ref']:10} as written: {as_written!r:20} "
          f"score {r['score']:.2f} ({r['decided_by']}): {reason}")

print("\nPurchases:")
for b in purchases(conn, pid):
    print(f"  {b.po_number}  {b.supplier:24} ${b.unit_price:>7.2f} x {b.qty:>5} {b.uom}")

gap = price_gap(conn, pid)
if gap:
    print(f"\nObserved price gap (lowest: ${gap.lowest_price:.2f} from {gap.lowest_supplier}):")
    for line in gap.lines:
        print(f"  {line['po_number']} {line['supplier']}: ${line['gap_per_unit']:.2f}/unit "
              f"x {line['qty']} = ${line['gross']:,.2f}")
    print(f"  Illustrative gross opportunity: ${gap.illustrative_gross_opportunity:,.2f}")
    for caveat in gap.caveats:
        print(f"  * {caveat}")

print("\nQuality incidents:")
for i in incidents(conn, pid):
    print(f"  {i.report_id} {i.reference_as_written!r}: {i.defect} ({i.severity})\n"
          f"      supplier: {i.supplier or 'unknown'}; {i.attribution}")

print("\nSimilar parts:")
for s in find_similar_parts(conn, pid):
    print(f"  {s['name']}: {s['relationship'].upper()}")
    print(f"      agrees on: {', '.join(s['agrees_on'])}")
    if s["conflicts"]:
        print(f"      conflicts: {', '.join(s['conflicts'])}")
