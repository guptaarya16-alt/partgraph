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
