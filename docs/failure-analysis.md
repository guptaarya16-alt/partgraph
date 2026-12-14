# Failure analysis

Real failures of the hybrid matcher, found by grading against the answer key.
All data is synthetic. Numbers come from `evaluation/results/report.md`
(regenerate with `uv run python -m partgraph.evaluate`).

## 1. A look-alike's order drops its "-HD" suffix and is merged into the base part (false merge)

**Where:** test set, 4 cases (e.g. PO-40242 written as `FST-5421`, really *Bolt 5421 HD*). Fixture: PO-40038 `HSG-0350`.

**What happened:**
- The order states the base part number exactly (`FST-5421`) and only one attribute (length 60 mm). The base part and its HD look-alike differ only in material, which this order doesn't mention.
- With an exact part number, agreeing length and no known conflict, the score was 0.96, so it was auto-linked.

**Why the design allowed it:** "Missing ≠ mismatch" is the right rule in general, but here the one missing attribute is exactly the one that tells the two parts apart. Nothing in this record contradicts the merge.

**Proposed fix (variant-aware review):**
- If a candidate part has a known look-alike (another part with the same base number and a variant suffix), and the record doesn't state the attribute where the two differ, send it to review instead of auto-linking. The reason would read: "Bolt 5421 has a look-alike (HD) that differs in material; this order doesn't state material."
- This uses only observed data (the two canonical parts' profiles), so it doesn't overfit to the generator.

**Measuring it fairly:** These failures were seen on the test set. If this fix is built, the test set is no longer held out. The fix must be judged on dev, and the final number must come from a freshly generated test set (new seed).

## 2. A look-alike's order drops its "-HD" suffix and becomes a separate part (split)

**Where:** test set, 8 splits (e.g. PO-40083 written as `hsg5040`, really *Housing 5040 HD*).

**What happened:**
- The order's attributes match the HD part, but its part number says the base part.
- Against the HD part, the part numbers conflict (variant suffix). Against the base part, a spec conflicts.
- Both candidates were vetoed, so the order founded its own part.

**Why it's acceptable for now:** This is the conservative failure. The order is never price-compared against the wrong part; we just miss linking it to the right one.

**Proposed fix:** The same review rule as case 1, from the other side: "the part number says base, but the specs match the variant" → review with both candidates shown.

## 3. Part numbers one digit apart were treated as typos (fixed in v3)

**Where:** dev set under matcher v2: 8 false merges, e.g. `FST-303` linked to `FST-803`, `BRK-614` to `BRK-914`.

**What happened:** Fuzzy part-number similarity (0.86) plus agreement on the few attributes stated (for bolts, just material and diameter) pushed the score above 0.85.

**Fix applied (v3, chosen on dev):** Different part numbers can go to review but can never auto-link.
- **Dev:** precision 94.0% → 100%, recall 88.0% → 85.2%, review queue 6 → 18.
- **Test (measured only):** precision 90.6% → 97.0%.

**Trade-off:** Real typos in part numbers now cost a human review instead of linking automatically. In manufacturing, two part numbers one digit apart are more often two different parts than a typo, so this is the right default. A customer with very noisy part numbers could switch it off in the config, with the risk shown in the sweep table.

## What the baselines show

- **Exact part number** (93.3% precision on test) does well on clean IDs, but all 10 of its false merges are look-alike traps. It can't see thickness or material.
- **Fuzzy text** (57.5% precision) is worst. Text similarity treats "BRK-614" and "BRK-914", or "3mm" and "5mm", as near-identical, which is exactly the difference that matters.
- **The hybrid** keeps exact IDs as its backbone, uses attributes as a veto, and sends the uncertain middle to people.
