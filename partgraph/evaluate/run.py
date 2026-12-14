"""One command reproduces the whole evaluation:

    uv run python -m partgraph.evaluate

1. Regenerates fixture, dev and test data from fixed seeds.
2. Ingests and extracts each set into an IN-MEMORY database (your working databases
   and review decisions are never touched).
3. Runs the two baselines and the hybrid matcher; grades each against the answer key.
4. Sweeps the auto-link threshold on dev (where settings are chosen) and on test.
5. Writes evaluation/results/metrics.json and evaluation/results/report.md.

The hybrid's settings (match/config.py) were chosen on dev. Test is only measured.
"""

import json
from dataclasses import asdict, replace
from datetime import date
from pathlib import Path

from partgraph.db import connect, init_db
from partgraph.evaluate.baselines import exact_part_number, fuzzy_text
from partgraph.evaluate.grade import Grade, grade, load_answer_key
from partgraph.extract.spec_parser import extract_all_specs
from partgraph.generate.dataset import CONFIGS, generate
from partgraph.ingest.loaders import ingest_dataset
from partgraph.match.config import DEFAULT_CONFIG
from partgraph.match.features import all_features
from partgraph.match.resolve import run_matching

RESULTS_DIR = Path("evaluation/results")
SWEEP_THRESHOLDS = [0.75, 0.80, 0.85, 0.90, 0.95]


def features_for(dataset: str):
    conn = connect(":memory:")
    init_db(conn)
    ingest_dataset(conn, Path("data") / dataset)
    extract_all_specs(conn)
    return all_features(conn)


def compare_methods(dataset: str) -> list[Grade]:
    records, key = features_for(dataset), load_answer_key(dataset)
    return [
        grade("exact part number (baseline)", exact_part_number(records), key),
        grade("fuzzy text (baseline)", fuzzy_text(records), key),
        grade(f"hybrid {DEFAULT_CONFIG.version} (ours)", run_matching(records)[1], key),
    ]


def sweep(dataset: str) -> list[dict]:
    records, key = features_for(dataset), load_answer_key(dataset)
    rows = []
    variants = [(t, True) for t in SWEEP_THRESHOLDS] + [(DEFAULT_CONFIG.auto_link_threshold, False)]
    for threshold, exact_id in variants:
        config = replace(DEFAULT_CONFIG, auto_link_threshold=threshold,
                         auto_link_requires_exact_part_number=exact_id)
        s = grade("hybrid", run_matching(records, config)[1], key).summary()
        rows.append({"auto_link_threshold": threshold, "exact_part_number_for_auto_link": exact_id,
                     **{k: s[k] for k in ("precision", "recall", "auto_links", "false_merges",
                                          "false_merges_on_traps", "review", "splits")}})
    return rows


# ---------- Report ----------

def _pct(x):
    return "n/a" if x is None else f"{x:.1%}"


def _methods_table(grades: list[Grade]) -> str:
    lines = ["| Method | Precision | Recall | Auto-links | False merges | of which look-alike traps "
             "| Review queue | Splits | Junk correctly unmatched | Real records left unmatched |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for g in grades:
        lines.append(f"| {g.method} | {_pct(g.precision)} | {_pct(g.recall)} | {g.auto_links} | "
                     f"{g.false_merges} | {g.false_merges_on_traps} | {g.review} | {g.splits} | "
                     f"{g.correct_unmatched} | {g.missed_unmatched} |")
    return "\n".join(lines)


def _sweep_table(rows: list[dict]) -> str:
    lines = ["| Auto-link threshold | Exact part no. required | Precision | Recall | Auto-links "
             "| False merges | Review queue | Splits |", "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['auto_link_threshold']:.2f} | {'yes' if r['exact_part_number_for_auto_link'] else 'no'} "
                     f"| {_pct(r['precision'])} | {_pct(r['recall'])} | {r['auto_links']} | "
                     f"{r['false_merges']} | {r['review']} | {r['splits']} |")
    return "\n".join(lines)


def _examples(g: Grade, limit: int = 3) -> str:
    out = []
    for kind in ("false_merge_on_trap", "false_merge", "split", "missed_unmatched"):
        for e in g.examples.get(kind, [])[:limit]:
            out.append(f"- **{kind.replace('_', ' ')}**: {e['record']} written as `{e['as_written']}` "
                       f"(true part {e['true_part']}) -> {e['joined_part'] or 'own part / none'}"
                       f"{' (true ' + e['joined_part_true'] + ')' if e['joined_part_true'] else ''}. "
                       f"Matcher's reason: {e['reason']}")
    return "\n".join(out) or "- none"


def write_report(results: dict) -> None:
    test, dev = results["test"], results["dev"]
    hybrid_test = test["grades"][-1]
    report = f"""# PartGraph evaluation results

> **Synthetic data.** These numbers show how the matcher behaves under simulated mess patterns
> (typos, abbreviations, unit changes, supplier aliases, look-alike parts). They are not a
> measurement of real-world accuracy.

Generated {date.today().isoformat()} by `uv run python -m partgraph.evaluate`.
Matcher settings: `{DEFAULT_CONFIG.version}` ({json.dumps(asdict(DEFAULT_CONFIG))}).
Settings were chosen on the **dev** set; the **test** set (different part numbers) was only measured.

## How records are graded

Each canonical part takes the true identity of the record that founded it. Every other record is graded:
a link is correct if it joined a part founded by the same true part, otherwise it is a **false merge**;
founding a new part when the true part already has one is a **split** (a missed link); review items
are counted as human workload, not as right or wrong.

- **Precision** = correct auto-links / all auto-links. *When it links automatically, is it right?*
- **Recall** = correct auto-links / links that should exist (a true part with n records needs n-1 links).

## Test set (held out): {test['records']} records, {test['links_that_should_exist']} links that should exist

{_methods_table(test['grades'])}

## Threshold trade-off

Raising the bar for automatic links trades recall for precision and more human review.
In manufacturing, precision comes first: a wrong merge compares prices of different parts and leads
to a wrong buying decision, while a missed link only means a missed opportunity, and review
catches the uncertain middle.

### Dev set (where settings were chosen)

{_sweep_table(dev['sweep'])}

### Test set (measured only)

{_sweep_table(test['sweep'])}

## Dev set, for reference

{_methods_table(dev['grades'])}

## Failure examples (hybrid, test set)

{_examples(hybrid_test)}
"""
    (RESULTS_DIR / "report.md").write_text(report)


def main() -> None:
    for config in CONFIGS.values():
        generate(config)
    results = {}
    for dataset in ("dev", "test"):
        grades = compare_methods(dataset)
        key = load_answer_key(dataset)
        results[dataset] = {"records": len(key.truth),
                            "links_that_should_exist": grades[0].links_that_should_exist,
                            "grades": grades, "sweep": sweep(dataset)}
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    metrics = {ds: {"records": r["records"], "methods": [g.summary() for g in r["grades"]],
                    "sweep": r["sweep"],
                    "failure_examples": results[ds]["grades"][-1].examples}
               for ds, r in results.items()}
    metrics["config"] = asdict(DEFAULT_CONFIG)
    (RESULTS_DIR / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str))
    write_report(results)
    for ds in ("dev", "test"):
        print(f"--- {ds}")
        for g in results[ds]["grades"]:
            s = g.summary()
            print(f"  {g.method:32} precision {_pct(s['precision']):>6}  recall {_pct(s['recall']):>6}  "
                  f"false merges {s['false_merges']:>3} (traps {s['false_merges_on_traps']})  "
                  f"review {s['review']:>3}  splits {s['splits']}")
    print(f"Wrote {RESULTS_DIR / 'report.md'} and {RESULTS_DIR / 'metrics.json'}")
