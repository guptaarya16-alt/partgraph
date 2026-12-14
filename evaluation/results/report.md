# PartGraph evaluation results

> **Synthetic data.** These numbers show how the matcher behaves under simulated mess patterns
> (typos, abbreviations, unit changes, supplier aliases, look-alike parts). They are not a
> measurement of real-world accuracy.

Generated 2026-12-14 by `uv run python -m partgraph.evaluate`.
Matcher settings: `v3` ({"version": "v3", "weight_id": 0.45, "weight_attributes": 0.35, "weight_text": 0.1, "weight_lot": 0.3, "auto_link_threshold": 0.85, "review_threshold": 0.6, "close_call_margin": 0.05, "auto_link_requires_exact_part_number": true, "size_tolerance_mm": 0.1, "key_similarity_for_blocking": 80}).
Settings were chosen on the **dev** set; the **test** set (different part numbers) was only measured.

## How records are graded

Each canonical part takes the true identity of the record that founded it. Every other record is graded:
a link is correct if it joined a part founded by the same true part, otherwise it is a **false merge**;
founding a new part when the true part already has one is a **split** (a missed link); review items
are counted as human workload, not as right or wrong.

- **Precision** = correct auto-links / all auto-links. *When it links automatically, is it right?*
- **Recall** = correct auto-links / links that should exist (a true part with n records needs n-1 links).

## Test set (held out): 312 records, 156 links that should exist

| Method | Precision | Recall | Auto-links | False merges | of which look-alike traps | Review queue | Splits | Junk correctly unmatched | Real records left unmatched |
|---|---|---|---|---|---|---|---|---|---|
| exact part number (baseline) | 93.3% | 89.1% | 149 | 10 | 10 | 0 | 9 | 11 | 0 |
| fuzzy text (baseline) | 57.5% | 32.1% | 87 | 37 | 7 | 0 | 68 | 11 | 11 |
| hybrid v3 (ours) | 97.0% | 83.3% | 134 | 4 | 4 | 21 | 8 | 11 | 0 |

## Threshold trade-off

Raising the bar for automatic links trades recall for precision and more human review.
In manufacturing, precision comes first: a wrong merge compares prices of different parts and leads
to a wrong buying decision, while a missed link only means a missed opportunity, and review
catches the uncertain middle.

### Dev set (where settings were chosen)

| Auto-link threshold | Exact part no. required | Precision | Recall | Auto-links | False merges | Review queue | Splits |
|---|---|---|---|---|---|---|---|
| 0.75 | yes | 100.0% | 85.2% | 121 | 0 | 18 | 9 |
| 0.80 | yes | 100.0% | 85.2% | 121 | 0 | 18 | 9 |
| 0.85 | yes | 100.0% | 85.2% | 121 | 0 | 18 | 9 |
| 0.90 | yes | 100.0% | 83.1% | 118 | 0 | 21 | 9 |
| 0.95 | yes | 100.0% | 73.2% | 104 | 0 | 35 | 9 |
| 0.85 | no | 94.0% | 88.0% | 133 | 8 | 6 | 9 |

### Test set (measured only)

| Auto-link threshold | Exact part no. required | Precision | Recall | Auto-links | False merges | Review queue | Splits |
|---|---|---|---|---|---|---|---|
| 0.75 | yes | 97.0% | 83.3% | 134 | 4 | 21 | 8 |
| 0.80 | yes | 97.0% | 83.3% | 134 | 4 | 21 | 8 |
| 0.85 | yes | 97.0% | 83.3% | 134 | 4 | 21 | 8 |
| 0.90 | yes | 97.0% | 82.7% | 133 | 4 | 22 | 8 |
| 0.95 | yes | 96.8% | 76.9% | 124 | 4 | 31 | 8 |
| 0.85 | no | 90.6% | 86.5% | 149 | 14 | 6 | 8 |

## Dev set, for reference

| Method | Precision | Recall | Auto-links | False merges | of which look-alike traps | Review queue | Splits | Junk correctly unmatched | Real records left unmatched |
|---|---|---|---|---|---|---|---|---|---|
| exact part number (baseline) | 91.3% | 88.7% | 138 | 12 | 11 | 0 | 8 | 11 | 0 |
| fuzzy text (baseline) | 33.3% | 19.7% | 84 | 56 | 4 | 0 | 59 | 11 | 15 |
| hybrid v3 (ours) | 100.0% | 85.2% | 121 | 0 | 0 | 18 | 9 | 11 | 0 |

## Failure examples (hybrid, test set)

- **false merge on trap**: erp PO-40123 written as `hsg5176` (true part TP-L005) -> HSG-5176 (true TP-R070). Matcher's reason: score above auto-link threshold, no spec conflicts
- **false merge on trap**: erp PO-40026 written as `PNL5792` (true part TP-L009) -> PNL-5792 (true TP-R020). Matcher's reason: score above auto-link threshold, no spec conflicts
- **false merge on trap**: erp PO-40242 written as `FST-5421` (true part TP-L000) -> FST-5421 (true TP-R062). Matcher's reason: score above auto-link threshold, no spec conflicts
- **split**: erp PO-40083 written as `hsg5040` (true part TP-L007) -> HSG-5040. Matcher's reason: no existing part matched; similar parts conflict on specs
- **split**: erp PO-40146 written as `hsg5176` (true part TP-L005) -> HSG-5176. Matcher's reason: no existing part matched; similar parts conflict on specs
- **split**: erp PO-40125 written as `SHF-5522` (true part TP-L012) -> SHF-5522. Matcher's reason: no existing part matched; similar parts conflict on specs
