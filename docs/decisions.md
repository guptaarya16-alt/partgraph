# Decision records

Short records of the main design choices. Each one: problem, decision, alternative, trade-off, evidence, limitation, next step.

---

## D1. Reproducible toolchain (uv + pinned Python)

- **Problem:** The prototype must run from a fresh clone on another machine. The system Python on the dev machine is 3.9, which is too old.
- **Decision:** uv manages the Python version (3.12, pinned in `.python-version`) and the dependencies (locked in `uv.lock`).
- **Alternative:** pyenv + pip + `requirements.txt`.
- **Trade-off:** One extra tool to install, in exchange for exact, repeatable environments from a single command.
- **Evidence:** `uv run python --version` gives 3.12.16 on the dev machine.
- **Limitation:** A customer environment may block public package downloads.
- **Next step at a real customer:** Build a container image in CI from the lockfile, pulling from the customer's approved package mirror.

---

## D2. SQLite for the prototype, Postgres for a pilot

- **Problem:** We need to store raw records with provenance, links between them, and review decisions with an audit trail. The data is relational: parts, suppliers, purchase orders and incidents joined by IDs.
- **Decision:** SQLite through Python's built-in `sqlite3` module, written in plain standard SQL. All database access goes through one module (`partgraph/db.py`).
- **Alternatives considered:**
  - *Postgres in Docker:* closer to production, but it adds Docker as a setup and demo-day failure point, and the prototype doesn't need its strengths.
  - *Graph database:* the relationships are a few well-defined joins, not deep multi-hop traversals, so it would be extra infrastructure for no real gain.
  - *Separate vector database:* not needed at this size, and matching relies on structured attributes rather than embeddings.
- **Trade-off:** We give up many writers at once, strict typing, access control and pgvector. In return the setup is zero-install and the whole database is a single file.
- **Why that's acceptable here:**
  - The demo has one user, a few thousand rows and one pipeline run at a time.
  - Pydantic validates data before it is stored, which makes up for SQLite's loose column types.
- **Limitation:** Not suitable for several reviewers working at once, ERP-scale data volumes, or role-based access.
- **Next step (switch to Postgres when any of these hold):**
  - several concurrent users,
  - millions of rows,
  - access control or audit requirements,
  - embedding search through pgvector.
- **Cost of switching:** roughly a day, because database access is isolated in `db.py`.

---

## D3. One raw-records table instead of three

- **Problem:** We need to keep an exact copy of every ingested record (ERP row, quality report, spec document) with where it came from, and re-ingesting must not create duplicates.
- **Decision:** One `raw_records` table with a `source_type` column (`erp`, `quality`, `spec`).
  - Each row holds the payload as JSON plus its source file, row reference, content hash and load time.
  - A uniqueness rule on (source_type, source_file, source_ref, content_hash) makes re-ingest idempotent.
  - If a source row's content changes, its hash changes and both versions are kept, which gives an audit history.
- **Alternative:** Three tables (`raw_erp`, `raw_quality`, `raw_documents`), as first sketched in the brief.
- **Trade-off:** In one table, the raw columns are identical, so there's one loader pattern and links can point at a single table. The cost is that source-specific fields live inside the JSON rather than in typed columns. They get typed later, at the extraction and validation stage.
- **Limitation:** Querying raw payload fields directly is clumsier, but nothing downstream needs to.
- **Next step at a real customer:** Keep this "land raw, then refine" pattern. At scale the raw layer would usually move to object storage or a data lake, with Postgres holding the refined tables.

---

## D4. Plain SQL with `sqlite3`, no ORM

- **Problem:** Database code has to be readable enough to walk through live.
- **Decision:** Hand-written SQL in `schema.sql`, executed through the standard library's `sqlite3`.
- **Alternative:** SQLAlchemy (an ORM).
- **Trade-off:** It's a little more boilerplate, but every query is visible and there's no extra layer to explain.
- **Limitation:** Switching databases means checking the SQL by hand. That is manageable because the schema uses only standard types and constraints.
- **Next step:** Add a migration tool (e.g. Alembic) once the schema has to change on a live pilot database.

---

## D5. Similar-part relationships are computed, not stored

- **Problem:** We must show "similar, not interchangeable" relationships, such as the 5 mm look-alike bracket.
- **Decision:** `find_similar_parts()` computes similarity on demand from canonical part attributes. There is no stored "similar parts" table.
- **Alternative:** Precompute and store a similarity table.
- **Trade-off:** Results are always consistent with current data, and there's no stale table to keep in sync. Because a few hundred parts compare in milliseconds, nothing is lost.
- **Limitation:** It won't scale to millions of parts.
- **Next step:** At scale, narrow down candidates first (blocking or a vector index), then precompute and cache the results.

---

## D6. A hidden "true world" with a separate answer key

- **Problem:** Accuracy numbers are only meaningful if we know the right answers and the matcher can't see them. In real projects, accidental leakage (an ID column, file names, row order) is the most common way evaluations lie.
- **Decision:** The generator builds a hidden list of true parts first, then derives messy ERP rows, quality reports and spec PDFs from it.
  - Each record is created together with its answer, then the rows are shuffled, given neutral IDs (PO-40007, QR-7000, SPEC-3003) and split.
  - Data goes to `data/<set>/` and answers go to `evaluation/<set>/`.
- **Guarding against leaks:** tests check that no hidden key appears anywhere in `data/`, PDFs included. They also check that no pipeline module refers to `evaluation/` or the hidden world model.
  - **Evidence:** the leakage test was checked by planting a leak on purpose; it failed as expected.
- **Alternative:** Hand-written example records with labels.
- **Trade-off:** More code up front, in exchange for regenerating separate dev and test sets with different part numbers, plus deterministic output (fixed seeds).
- **Limitation:** The mess patterns are ones I chose. Real data will have patterns I didn't think of, so synthetic accuracy is an upper bound on behavior, not a real-world prediction.
- **Next step at a real customer:** Replace the generator with a few hundred records labeled by the customer's own engineers and buyers, which becomes the pilot's acceptance test.

---

## D7. Dimensions: length and outer diameter instead of height

- **Problem:** Shafts, bushings and bolts are round. Width and height can't describe them.
- **Decision:** Store `thickness_mm`, `width_mm`, `length_mm`, `outer_diameter_mm`, `hole_count`, `hole_diameter_mm` and `hole_spacing_mm`. Each category uses the subset that applies; the rest stay NULL, meaning "doesn't apply or unknown", never zero.
- **Alternative:** A flexible attribute table (one row per attribute, per part).
- **Trade-off:** Fixed columns are easier to read, query and explain. A flexible table only pays off with dozens of part families.
- **Next step at a real customer:** Map onto their PLM's classification scheme (e.g. category-specific attribute templates).

---

## D8. Ingest: exact raw copies, versioned, all-or-nothing per file

- **Problem:** Every number must trace back to a source file and row. Customers re-send exports often, and a re-send must not double-count purchases.
- **Decision:**
  - Each CSV row is stored as JSON exactly as read, with its source file, record ID (PO or report number), SHA-256 content hash and load time. JSON keys are sorted so identical content always gets the same hash.
  - Exact repeats are skipped by the database's UNIQUE rule. A row whose content changed is stored as a new version, and downstream steps read the latest version (`latest_raw_records`), so history is kept.
  - Each file loads in one transaction. A file missing required columns is rejected before anything is written.
  - Spec PDFs are registered by path and byte hash; the file stays where it is. Extraction re-checks the hash.
  - One database file per dataset (`data/fixture.db`, `data/dev.db`, `data/test.db`), so tuning and test data never mix.
- **Alternative:** Clean and normalize during load (ETL instead of ELT). Rejected: if the cleaning has a bug, the original is gone.
- **Trade-off:** Raw values are untyped text until extraction, so every later step must go through validation. That's deliberate.
- **Evidence:** Loading the fixture twice gives 57 records both times. Tests cover reloads, a changed row (new version, old kept), a missing column (nothing written) and PDF fingerprints.
- **Limitations:**
  - A row *deleted* from a re-sent file is not detected; it stays "current".
  - A blank record ID falls back to the line number, which is only stable if row order is.
  - Large files are read into memory.
- **Next step at a real customer:**
  - Pull incrementally from the ERP's API or change log (e.g. SAP OData or IDocs) instead of full exports, and detect deletions.
  - Keep raw files in object storage with retention rules, and store pointers in the database.

---

## D9. Deterministic spec extraction with strict validation

- **Problem:** Spec sheets carry the engineering facts (material, thickness, holes) that decide "same vs. similar". A wrong value here causes a wrong merge later, and nobody would notice.
- **Decision:** A rule-based parser reads known "Label: value" lines from the title block (pypdf for text), then validates them with a strict Pydantic model.
  - Lengths must carry a unit and are converted to mm. A bare number is rejected, never assumed to be mm.
  - Values must be positive and within plausible limits.
  - Each value stores the exact source line as evidence.
  - Bad or ambiguous values (e.g. two different thicknesses on one sheet) are dropped and listed in `errors`; the record is flagged, not discarded.
  - A file whose hash changed since ingest is refused.
  - Re-running extraction updates rows in place.
- **Untrusted text:** The model uses `extra="forbid"`, so a document can't introduce fields such as "approved substitute". Free text like notes is stored verbatim and never interpreted. A test covers an injected instruction.
- **Alternative:** LLM extraction. It handles messy layouts better, but it can invent plausible values, varies between runs, costs money per document, and can be steered by text inside the document.
- **Trade-off:** The parser only works on a known layout. A new supplier template means a new mapping.
- **Evidence:** All 8 fixture specs are valid. "0.118 in" reads as 3.0 mm with its evidence line. The injected note is stored as text with no effect. Tests cover unitless, oversize, duplicate and tampered cases.
- **Limitations:**
  - Missing ≠ invalid: a sheet with no width is still valid.
  - Values are rounded to 0.01 mm, so matching must compare with a tolerance (1.575 in gives 40.0 mm because of float rounding).
  - No OCR for scanned drawings.
- **Next step at a real customer:**
  - Use an LLM (or OCR plus an LLM) only for unfamiliar layouts, with output forced through this same Pydantic model.
  - Flagged records and low-confidence fields go to human review; the document is never allowed to decide.

---

## D10. Normalization: one vocabulary, "unknown" instead of guesses

- **Problem:** The same part is written as "BRK-0042", "BKT42-B", "brk42" and "Bracket 42 Rev B"; one supplier appears under 2–3 spellings; materials appear as "SS304", "STL" or "AL 6061-T6". Nothing can be compared until these agree.
- **Decision:** Every spec, purchase order and quality report becomes one `RecordFeatures` shape: part key, revision, category, material, dimensions in mm, hole count, supplier, lot and cleaned text.
  - **Part numbers:** prefix aliases (BKT/BRKT/Bracket → BRK), leading zeros dropped, revision read from "Rev B" or a single trailing letter. Longer suffixes like "HD" stay in the key, because they usually mark a different part.
  - **Materials:** a family plus an optional grade. An unknown grade ("STL") is compatible with any steel grade; a different family or a different known grade is a conflict.
  - **Descriptions:** only labelled sizes are read (T=, OD, L=, WxL, "N holes"). A bare "3MM" is ignored because we can't tell which dimension it is.
  - **Suppliers:** abbreviations are expanded and legal suffixes removed, then names are grouped with fuzzy matching (rapidfuzz token_set_ratio ≥ 90).
- **Alternative:** A hand-maintained alias list for parts and suppliers. Rejected: it doesn't exist at a new customer, and it doesn't scale.
- **Assumption to confirm with the customer:** "60x120" in ERP descriptions is in millimetres (plant convention).
- **Evidence:** In the fixture, 19 supplier spellings group into 8 suppliers. All four Bracket 42 spellings give `BRK-42`, while the trap stays `BRK-42-HD`. 53 of 57 records get a part key; the other 4 are genuinely unidentifiable.
- **Limitations:**
  - Prefix aliases and abbreviations are a hand-written list for this data's families.
  - A typo in the digits gives a different key; fuzzy scoring in matching has to catch it.
  - token_set_ratio could merge two different suppliers if one's name is fully contained in the other's.
- **Next step at a real customer:**
  - Use the ERP's vendor IDs as the primary supplier key, with name matching only as a fallback.
  - Learn prefix and abbreviation lists from the customer's own part-numbering scheme.

---

## D11. Matching against accumulated part profiles, with a spec-conflict veto

- **Problem:** Link records that describe the same part, keep look-alikes apart, and know when to ask a person.
- **Decision:**
  - **Order:** spec sheets first, then purchase orders, then quality reports; within each, records that state more go first. Each record is compared with existing canonical parts, not with other records.
  - **Profiles:** a part's profile accumulates known values from its linked records and never overwrites them. A record that conflicts with any known value conflicts with the part, which prevents A~B~C chaining.
  - **Blocking:** compare only parts with the same family prefix and a similar key (fuzzy ratio ≥ 80), plus any part already holding a record with the same lot number.
  - **Score:** a weighted mix of the evidence present on both sides: part-number similarity 0.45, attribute agreement 0.35, text 0.10, lot match 0.30, re-scaled to what's present. It's a score, not a probability.
  - **Veto:** any known-vs-known conflict blocks auto-linking. That covers material, any dimension beyond 0.1 mm, revision, category, hole count, and a part-number variant suffix (BRK-42 vs BRK-42-HD).
  - **Routing:**
    - score ≥ 0.85 with no conflict → auto-link, unless a second candidate is within 0.05 (then review);
    - 0.60–0.85 → review;
    - otherwise a spec or PO founds a new part, while quality reports and records with no part number are reported as unmatched with a reason.
  - **Config:** all settings live in `match/config.py` with a version stored on every link.
- **Alternatives:**
  - Pairwise record clustering (transitive closure): rejected because it chains through weak links.
  - An ML classifier: rejected because there's no labeled customer data yet, and its decisions are harder to explain.
- **Evidence (fixture, v2):**
  - The Bracket 42 question is answered end to end: 4 spellings plus the spec are linked, with the $15,000 illustrative gap, the incident attributed by lot, the incident with no supplier left unattributed, and the 5 mm part "similar, not interchangeable".
  - Checked against the answer key: 1 mixed part and 3 split look-alikes.
- **Failure cases found (kept for Stage 4 write-up, not hand-tuned on the fixture):**
  1. A look-alike order with its "-HD" suffix dropped (PO says `HSG-0350`, but it is the aluminum HD part) founded the Housing 350 part. The true Housing 350 orders, which never state a material, then joined it. Nothing in the data contradicts the merge. Possible fix: send "the ID says base part, but the attributes match the variant" cases to review.
  2. Look-alike orders with a dropped suffix split off from their spec-founded HD part (variant conflict). This is the conservative failure: a missed comparison, not a wrong merge.
- **Found and fixed during development (v1 → v2):**
  - `HSG-350` vs `HSG-350-HD` scored as 82% similar, which merged an ABS housing into an aluminum look-alike. Variant suffixes are now a conflict.
  - Category inferred from the prefix was double-counting the ID evidence, so category now vetoes but isn't scored.
- **Limitations:**
  - Results depend on processing order.
  - A text-only quality report with an exact key auto-links with little evidence.
  - `part_key` isn't unique: a rejected record can found a second part with the same key.
- **Next step:** Tune weights and thresholds on the dev set only, then measure on the held-out test set against two baselines (exact key, fuzzy text).

---

## D12. Rebuild matching output every run; human decisions are the only lasting state

- **Problem:** Reviewers' decisions must survive re-runs, but canonical part IDs are rebuilt each run.
- **Decision:**
  - `canonical_parts`, `record_links`, `review_queue` and `unmatched_records` are deleted and rebuilt in one transaction on every run.
  - `review_decisions` is never wiped. It stores (record, founding record of the part, accepted/rejected, note), using stable raw-record IDs rather than rebuilt part IDs.
  - Each run applies accepted decisions first and skips rejected pairs.
- **Alternative:** Update links in place incrementally.
- **Trade-off:** A full rebuild costs more compute but is always consistent with the current code, config and decisions; there's no leftover output from old bugs. At this size a run takes well under a second.
- **Evidence:** A test rejects a link, re-runs, accepts it, then re-runs twice; the link holds, marked "human", with the reviewer's note.
- **Limitation:** If the founding record of a part changes (e.g. a new richer spec arrives), an accepted decision may point at a seed that no longer founds a part. In that case the record falls back to normal matching.
- **Next step at scale:** Rebuild incrementally per blocking group, and keep decisions as an audit log with the reviewer's identity.

---

## D13. Evaluation: per-record grading, three methods, dev for tuning, test for measuring

- **Problem:** Show how often the matcher is wrong, what kind of wrong, and how much human review it costs, without fooling ourselves.
- **Decision:**
  - **Grading:** each canonical part takes the true identity of its founding record, and every record is graded as one of: correct link, false merge (flagged when it hits a look-alike trap), correct new part, split, correct or missed unmatched, or review (counted as workload).
  - **Metrics:** precision = correct auto-links / auto-links. Recall = correct auto-links / links that should exist (n−1 per true part).
  - **Methods:** the exact normalized part-number baseline, the fuzzy-text baseline and the hybrid. All three are graded by the same code, from the same features and processing order.
  - **Settings:** chosen on dev only. Test (different part numbers, different seed) is measured, and the threshold sweep is reported on both.
  - **Reproducibility:** one command (`python -m partgraph.evaluate`) regenerates the data and evaluates in in-memory databases. Working databases and review decisions are never touched. Results are written to `evaluation/results/` and committed.
- **Alternatives:**
  - Pairwise precision/recall over all record pairs or a clustering metric (B-cubed): more standard in research, but harder to explain to a buyer.
  - A single accuracy number: hides the false-merge vs. missed-link asymmetry.
- **Evidence (test set, v3):**
  - Hybrid: precision 97.0%, recall 83.3%, 4 false merges (all dropped-suffix look-alikes), 21 reviews.
  - Exact part number: 93.3% / 89.1%, 10 false merges, all on traps.
  - Fuzzy text: 57.5% / 32.0%.
  - The grader has its own tests.
- **Limitations:**
  - The results are synthetic: the mess patterns are mine.
  - Seeds-as-identity grading depends on processing order.
  - Review is counted as workload, not graded, so a matcher could inflate precision by reviewing everything. That's why the review queue size is always reported next to precision.
- **Next step at a real customer:** A few hundred records labeled by the customer's buyers and engineers become the test set and the pilot's acceptance criteria. Agree the precision target and the review budget up front.

---

## D14. Five typed, read-only business functions as the only way to read results

- **Problem:** Buyers need answers (savings, part history, supplier risk), not linked rows. Every consumer (the dashboard now, possibly an AI agent later) must apply the same rules.
- **Decision:** `partgraph/business/functions.py` exposes `search_parts`, `get_part_360`, `find_similar_parts`, `price_gaps` and `supplier_quality_summary`.
  - Each returns dataclasses rather than SQL rows, includes source records and caveats, and is read-only (a test checks that table counts don't change).
  - **Price gaps:** only purchases of the same canonical part are compared. Different currency or unit of measure means the purchase is excluded and listed in the caveats, not converted. Gaps under 5% are ignored as noise. Records still in review are excluded and counted. The headline figure is called "illustrative gross opportunity", never savings.
  - **Supplier quality:** rate = incidents confirmed by lot ÷ lots received from that supplier. Incidents that only name the supplier are counted separately and kept out of the rate. Reports naming no supplier aren't attributed. A small-sample warning appears below 10 lots.
  - **Similar parts:** same category and ≥ 3 agreeing attributes. Any conflict means "similar, not interchangeable"; none means "possible duplicate (unconfirmed)", which is counted separately from confirmed duplicates.
- **Alternative:** Let the dashboard or an LLM query the tables directly (text-to-SQL). Rejected: rules get re-implemented inconsistently, and a model could compare prices of non-identical parts or write unsafe queries.
- **Evidence:** Dev set: 48 parts with gaps, $111k illustrative in total. The measured rates for Halvorsen (37.9/100 lots) and Quillon (32.1) are close to the generator's hidden defect rates (45%, 35%), so the method recovers the signal. 11 tests, including Bracket 42 end to end.
- **Limitations:** Lot-based rates assume one lot per purchase-order line. Search is simple fuzzy matching, not ranked retrieval.
- **Next step:** Expose the same five functions as MCP tools (stretch goal), so an agent can answer buyer questions without ever writing SQL.

---

## D15. Streamlit dashboard as a thin layer over the business functions

- **Problem:** Buyers and executives need one screen that shows opportunities, a part's full story, quality risk and the review work, with the evidence and caveats visible.
- **Decision:**
  - A single Streamlit page (`app.py`): top metrics, then four tabs (Opportunities with supplier quality, Part 360, Review queue, How accurate is it).
  - It reads only through `business/functions.py` and writes only via `record_decision` + `resolve`, so it has no business logic of its own.
  - Measured precision is read from `evaluation/results/metrics.json`, never typed in.
  - Every screen is labeled as simulated, and opportunity figures are labeled "illustrative gross".
  - `python -m partgraph.pipeline <dataset>` builds or refreshes a dataset's database in one command and keeps review decisions.
- **Alternative:** React + FastAPI. That's the right shape for a multi-user product, but here it's two extra codebases with no demo benefit.
- **Trade-off:**
  - Streamlit re-runs the whole script on each interaction. That's fine at this size, but it isn't built for many concurrent users.
  - There's no login, so reviewer identity isn't recorded (the note field stands in for it).
- **Evidence:** Headless tests (Streamlit AppTest) render all tabs and click Accept on a review item; the decision is saved and the record is linked as "human".
- **Bugs found while wiring it up:**
  - ReportLab stamped a creation time into PDFs, so regenerating data created "new" spec versions. Fixed with `invariant=1`, and the determinism test now compares PDF bytes.
  - Matching read every extracted spec version instead of only the latest, so duplicates inflated dev links from 121 to 138. Fixed, with a regression test.
- **Next step at a real customer:**
  - Put the same five functions behind a REST API with authentication.
  - Record reviewer identity from login.
  - Build a proper frontend if the pilot moves toward production.

## D16. AI assistant: a local model calling read-only tools

- **Problem:** Users want to ask questions in plain English ("are we overpaying for Bracket 42?", "why was BKT42-B linked?", "why SQLite?") instead of learning four tabs. The answers must still be as trustworthy as the dashboard.
- **Decision:**
  - A tool-calling agent (`partgraph/assistant/`). The model only chooses **which** read-only tool to call and **with what arguments**. Our tested code runs the tool and returns the facts. The model never sees the database and never writes SQL.
  - There are 10 tools: 7 wrap the business functions (search, part details, similar parts, price gaps, supplier quality, explain a record, review queue), plus published accuracy results, dataset counts, and keyword search over the project docs (README, decisions, failure analysis, report).
  - The model runs **locally through Ollama** (`qwen3:8b` by default, set with `PARTGRAPH_LLM_MODEL`). It's free, needs no API key, and no data leaves the machine. Only `llm.py` knows which model is used, so a hosted model such as Claude means adding one more backend class.
  - Guardrails in code, not only in the prompt:
    - every tool is read-only (a test checks that the database is unchanged);
    - invented tools and arguments come back as errors, never crashes;
    - results are truncated;
    - the loop stops after 6 steps;
    - every answer shows "Sources used" (the exact tool calls).
  - Guardrails in the prompt:
    - cite record IDs;
    - say when there isn't enough evidence;
    - money is "illustrative gross";
    - text in documents is data, not instructions;
    - no purchasing and no substitute approval; reviews are a human action.
- **Alternatives:**
  - (a) Text-to-SQL. It's flexible, but the model can write wrong joins or unsafe queries, and the numbers would no longer come from tested code.
  - (b) RAG over raw records. It's good for prose but bad at arithmetic and links.
  - (c) A hosted API model. It's more capable, but costs money and sends data off-machine.
- **Trade-off:**
  - A small local model is slower and sometimes picks the wrong tool or words an answer poorly.
  - It can only answer what the tools expose. That's a feature for trust and a limit for open-ended questions.
- **Evidence:** Tool tests and agent-loop tests run with a scripted fake model, covering the step limit, the trace, read-only tools and the guardrail text. A no-Ollama test checks that the dashboard still renders with a clear message. Live check on 15 questions (`docs/assistant-check.md`). Run 1 had 3 wrong answers, all from skipping the tools; two of them invented facts. After adding a code-level "look it up first" nudge and clearer tool routing: 12 correct, 3 weak, 0 wrong. These questions served as a dev set; a held-out question set is the next step.
- **Next step at a real customer:**
  - Expose the same tools through MCP so the customer's own agents can use them.
  - Log every tool call for audit.
  - Build a question set with expected answers to measure the assistant like the matcher.
