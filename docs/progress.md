# Progress

## Monday Dec 14: working vertical slice
- [x] Toolchain: uv + Python 3.12, git repo, .gitignore (CLAUDE.md excluded)
- [x] Database: SQLite schema + db.py (decision D2)
- [x] Small fixture + ground truth (Bracket 42 story, 5 mm trap, leakage tests)
- [x] Ingest with provenance (idempotent, versioned, per-file transactions)
- [x] Extract spec PDFs -> Pydantic (units, evidence, flagged errors, untrusted text)
- [x] Match step 1: normalization (part keys, materials, descriptions, suppliers)
- [x] Match step 2: blocking, scoring, spec veto, routing, persistent review decisions
- [x] Bracket 42 answered end to end (`python -m partgraph.demo fixture`)

## Tuesday Dec 15: credibility
- [ ] Scaled data with look-alikes and revision conflicts
- [ ] Attribute similarity + spec veto
- [x] Baselines, test-set evaluation, threshold sweep, failure examples (`python -m partgraph.evaluate`)
- [x] Business functions: search, part 360, similar parts, price gaps, supplier quality
- [x] Streamlit dashboard with review tab (`uv run streamlit run app.py`), pipeline command
- [x] AI assistant tab: local model (Ollama) calling read-only tools, with a source trace (D16)
- [x] Live 15-question check with qwen3:8b: 12 correct / 3 weak / 0 wrong (`docs/assistant-check.md`)
- [ ] (optional) Fresh held-out question set for the assistant

## Wednesday Dec 16: interview-ready
- [ ] (morning, before freeze) A: multi-seed results in the evaluation report (mean + range).
      Quick check already done: 10 test seeds, hybrid precision 97.9% mean (95.9-100%),
      exact baseline 92.2% (87.9-96.5%)
- [ ] (if time) B: unseen-mess robustness test (new abbreviations, supplier spellings, unit formats)
- [ ] (if time) v4: variant-aware review fix, judged on dev, measured on a fresh test seed
- [ ] Feature freeze, fresh-clone test
- [ ] README, architecture diagram, results, limitations, customer-pilot.md
- [ ] Demo video + screenshots
