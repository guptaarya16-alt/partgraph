-- PartGraph schema (SQLite, standard SQL where possible).
-- Flow: raw_records -> extracted_specs -> matching -> record_links / review_queue -> canonical_parts
-- Dimensions are always stored in millimetres; units are normalized before insert.

-- 1. Raw layer: exact copies of every source record, with provenance.
--    The UNIQUE rule makes re-ingesting the same file a no-op (idempotent).
CREATE TABLE IF NOT EXISTS raw_records (
    raw_id        INTEGER PRIMARY KEY,
    source_type   TEXT NOT NULL CHECK (source_type IN ('erp', 'quality', 'spec')),
    source_file   TEXT NOT NULL,          -- e.g. data/dev/erp_purchase_orders.csv
    source_ref    TEXT NOT NULL,          -- row number, report id or page reference
    payload       TEXT NOT NULL,          -- the record exactly as read, as JSON
    content_hash  TEXT NOT NULL,          -- SHA-256 of the payload
    loaded_at     TEXT NOT NULL,          -- ISO timestamp
    UNIQUE (source_type, source_file, source_ref, content_hash)
);

-- 2. Suppliers: one normalized supplier, many aliases seen in the data.
CREATE TABLE IF NOT EXISTS suppliers (
    supplier_id   INTEGER PRIMARY KEY,
    name          TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS supplier_aliases (
    alias         TEXT PRIMARY KEY,       -- normalized alias, e.g. 'acme steel co'
    supplier_id   INTEGER NOT NULL REFERENCES suppliers (supplier_id)
);

-- 3. Extracted specs: validated attributes from spec documents.
--    Never invented: a missing value stays NULL, and problems go in `errors`.
CREATE TABLE IF NOT EXISTS extracted_specs (
    spec_id           INTEGER PRIMARY KEY,
    raw_id            INTEGER NOT NULL UNIQUE REFERENCES raw_records (raw_id),
    doc_id            TEXT,               -- document number printed on the sheet
    part_name         TEXT,               -- e.g. 'Bracket 42'
    part_ref          TEXT,               -- drawing / part number as printed on the document
    revision          TEXT,
    category          TEXT,
    material          TEXT,
    thickness_mm      REAL,
    width_mm          REAL,
    length_mm         REAL,
    outer_diameter_mm REAL,
    hole_count        INTEGER,
    hole_diameter_mm  REAL,
    hole_spacing_mm   REAL,
    notes             TEXT,               -- free text from the document: stored as data, never obeyed
    evidence          TEXT,               -- JSON: the exact source line behind each value
    errors            TEXT,               -- JSON list of validation problems
    is_valid          INTEGER NOT NULL CHECK (is_valid IN (0, 1))
);

-- 4. Canonical parts: one row per real-world part, built from observed data only
--    (never copied from the evaluation answer key).
CREATE TABLE IF NOT EXISTS canonical_parts (
    part_id           INTEGER PRIMARY KEY,
    display_name      TEXT NOT NULL,      -- e.g. 'Bracket 42'
    revision          TEXT,
    category          TEXT,
    material          TEXT,
    thickness_mm      REAL,
    width_mm          REAL,
    length_mm         REAL,
    outer_diameter_mm REAL,
    hole_count        INTEGER,
    hole_diameter_mm  REAL,
    hole_spacing_mm   REAL,
    created_at        TEXT NOT NULL
);

-- 5. Record links: which raw record belongs to which canonical part, and why.
--    A raw record has at most one active link.
CREATE TABLE IF NOT EXISTS record_links (
    link_id         INTEGER PRIMARY KEY,
    raw_id          INTEGER NOT NULL UNIQUE REFERENCES raw_records (raw_id),
    part_id         INTEGER NOT NULL REFERENCES canonical_parts (part_id),
    score           REAL NOT NULL,        -- a score, not a probability
    signals         TEXT NOT NULL,        -- JSON: supporting and conflicting signals
    decided_by      TEXT NOT NULL CHECK (decided_by IN ('auto', 'human')),
    reviewer_note   TEXT,
    config_version  TEXT NOT NULL,        -- which matcher settings produced this link
    created_at      TEXT NOT NULL
);

-- 6. Review queue: uncertain matches waiting for a person.
--    Decisions are kept and respected when the matcher runs again.
CREATE TABLE IF NOT EXISTS review_queue (
    review_id          INTEGER PRIMARY KEY,
    raw_id             INTEGER NOT NULL REFERENCES raw_records (raw_id),
    candidate_part_id  INTEGER NOT NULL REFERENCES canonical_parts (part_id),
    score              REAL NOT NULL,
    evidence           TEXT NOT NULL,     -- JSON: why this was sent to review
    status             TEXT NOT NULL DEFAULT 'pending'
                         CHECK (status IN ('pending', 'accepted', 'rejected')),
    reviewer_note      TEXT,
    config_version     TEXT NOT NULL,
    created_at         TEXT NOT NULL,
    decided_at         TEXT,
    UNIQUE (raw_id, candidate_part_id)
);
