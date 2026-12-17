# PartGraph

Manufacturers often store engineering, purchasing and quality data in disconnected systems, which makes it hard to spot duplicate parts, price discrepancies and quality risks.

PartGraph is an independent proof of concept that links fragmented manufacturing records using explainable entity resolution and attribute-based similarity. It surfaces evidence-backed procurement opportunities while keeping engineering constraints and human review in the loop.

> **All data is synthetic.** Acme Machinery, its suppliers and every record are generated. The results show how the system behaves under simulated conditions, not its accuracy on real data.

## The question it answers

> "Find parts similar to Bracket 42. Are we paying different prices for the same specification, and have there been quality incidents?"

The same bracket is written differently in each system. PartGraph links the records and answers:

| Finding | Evidence (small demo dataset) |
|---|---|
| **Same part, two prices** | `BRK-0042` at $40 (PO-40007, qty 1,000) and `BKT42-B` at $25 (PO-40017) |
| **Illustrative gross opportunity** | $15 gap × 1,000 units = **$15,000** |
| **Quality incident** | `brk42` "cracked during assembly" (QR-7004), tied to a purchase order by its lot number |
| **Unknown stays unknown** | A second report (QR-7007) names no supplier, so it isn't attributed to one |
| **Look-alike caught** | Bracket 42 HD is 5 mm thick, not 3 mm: **similar, not interchangeable** |

The opportunity is a gross figure, before freight, tooling, minimum orders, lead time, supplier qualification and quality costs. It is not realized savings.

## Results

Measured on a held-out synthetic test set of 312 records, with 156 links that should exist. Settings were chosen on a separate dev set.

| Method | Precision | Recall | False merges | Sent to review |
|---|---|---|---|---|
| Exact part number | 93.3% | **89.1%** | 10 | 0 |
| Fuzzy text | 57.5% | 32.1% | 37 | 0 |
| **PartGraph hybrid** | **97.0%** | 83.3% | **4** | 21 |

- **Precision:** of the links made automatically, how many are right.
- **Recall:** of the links that should exist, how many were made automatically.

The hybrid makes fewer wrong links than exact matching, but also fewer automatic links, and it sends 21 records to a person. That trade is deliberate: a wrong link compares prices of different parts, while a missed link is only a missed opportunity.

All 4 remaining false merges have the same cause: an order drops its "HD" suffix and doesn't state the one attribute that separates the two parts. See the [failure analysis](docs/failure-analysis.md) for the proposed fix, and the [full report](evaluation/results/report.md) for the threshold trade-off.

## How it works

```mermaid
flowchart TD
    A[ERP orders CSV] --> D[Ingest: raw copies + source references]
    B[Quality reports CSV] --> D
    C[Spec sheet PDFs] --> D
    D --> E[Extract and validate specs]
    E --> F[Normalize IDs, units, materials, suppliers]
    F --> G[Find candidates, score, check for spec conflicts]
    G --> H[Linked or new part]
    G --> I[Review queue]
    G --> J[Unmatched, reported]
    I -->|accept or reject| G
    H --> K[Read-only business functions]
    K --> L[Streamlit dashboard]
    K --> M[Local AI assistant]
```

- **Spec conflicts veto automatic links.** A known difference in thickness, material or revision blocks the link, however similar the text is.
- **Missing is not a mismatch.** An absent field counts neither for nor against a match.
- **Different part numbers never auto-link on similarity alone.** They can go to a person for review.
- **Every link is explainable.** It stores its score, supporting and conflicting signals, source records and settings version.
- **Human decisions persist.** Accepts and rejects are replayed on every rerun.
- **The AI never does the math.** The optional assistant can only call tested, read-only functions. It can't write SQL, approve reviews or purchase anything.

## Quickstart

You need [uv](https://docs.astral.sh/uv/), which installs the right Python version for you. No API keys or database server are required.

```bash
git clone https://github.com/guptaarya16-alt/partgraph.git
cd partgraph
uv sync
uv run python -m partgraph.pipeline dev    # generate data and link records
uv run streamlit run app.py                # open http://localhost:8501
```

Other useful commands:

```bash
# Bracket 42 in the terminal, on the small demo dataset
uv run python -m partgraph.pipeline fixture
uv run python -m partgraph.demo fixture

uv run python -m partgraph.evaluate        # reproduce the results above
uv run pytest                              # run the tests
```

**Optional AI assistant:** install [Ollama](https://ollama.com/download), then run `ollama pull qwen3:8b`. It runs on your machine, and the rest of the dashboard works without it.

## Design choices

| Choice | Why | When I'd change it |
|---|---|---|
| SQLite | One user and small data; no setup | Postgres for concurrent users, access control or large volumes |
| No graph database | The relationships are a few simple joins | Deep, multi-step relationship queries |
| Rules and scores for matching | Every decision can be explained and tested | Learned weights, once there is labeled customer data |
| Local AI model | Free, and data stays on the machine | A hosted model for better tool choice |

The reasoning, alternatives and limitations are in the [decision records](docs/decisions.md).

## Limitations

- **Synthetic data only.** I designed the mess patterns, and real data will contain others.
- **Attributes, not drawings.** Similarity compares structured values such as thickness and hole count. It doesn't interpret drawing geometry.
- **Simple spec sheets.** The parser expects text PDFs with labeled fields, not scans.
- **The assistant can be imprecise.** In a [15-question check](docs/assistant-check.md), graded by hand, 12 answers were correct, 3 weak and 0 wrong. Those questions were also used to improve it, so this is not a held-out result.
- **Not production-ready.** It has no login, access control, live ERP connection or monitoring.

## Project layout

```text
app.py              Streamlit dashboard
partgraph/
  generate/         synthetic data and the hidden answer key
  ingest/           raw records with provenance
  extract/          spec PDF parsing and validation
  match/            normalization, scoring, conflict veto, review routing
  evaluate/         baselines, grading, threshold sweep
  business/         price gaps, part history, similar parts, supplier quality
  assistant/        optional local AI assistant
evaluation/results/ measured results
docs/               decision records, failure analysis, assistant check
tests/
```

The matcher never reads the answer key, and tests check for leaks.
