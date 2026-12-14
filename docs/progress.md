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
- [ ] Review queue, business functions, Streamlit dashboard

## Wednesday Dec 16: interview-ready
- [ ] Feature freeze, fresh-clone test
- [ ] README, architecture diagram, results, limitations, customer-pilot.md
- [ ] Demo video + screenshots
