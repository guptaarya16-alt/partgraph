"""Load source files into raw_records, exactly as received, with provenance.

Rules:
- No cleaning here. Values are stored as the strings that were read.
- Re-loading the same file adds nothing (the database's UNIQUE rule skips exact repeats).
- A row whose content changed is stored as a new version; the old one is kept for audit.
- A file missing required columns is rejected as a whole, before anything is written.
"""

import csv
import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

ERP_REQUIRED = {"po_number", "part_number", "description", "supplier",
                "unit_price", "currency", "qty", "uom", "po_date"}
QUALITY_REQUIRED = {"report_id", "report_date", "part_reference", "supplier",
                    "defect", "severity"}


class MissingColumnsError(ValueError):
    """The file's structure is not what this loader expects."""


@dataclass
class LoadResult:
    source_file: str
    inserted: int = 0
    skipped: int = 0      # already loaded, identical content

    def __str__(self) -> str:
        return f"{self.source_file}: {self.inserted} new, {self.skipped} already loaded"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _insert_raw(conn, result: LoadResult, source_type: str, source_file: str,
                source_ref: str, payload: dict, content_hash: str | None = None) -> None:
    # sort_keys gives one canonical text form, so the same content always gets the same hash.
    payload_json = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    content_hash = content_hash or _sha256(payload_json.encode())
    cursor = conn.execute(
        """INSERT OR IGNORE INTO raw_records
           (source_type, source_file, source_ref, payload, content_hash, loaded_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (source_type, source_file, source_ref, payload_json, content_hash,
         datetime.now(timezone.utc).isoformat(timespec="seconds")),
    )
    if cursor.rowcount == 1:
        result.inserted += 1
    else:
        result.skipped += 1


def _load_csv(conn: sqlite3.Connection, path: Path, source_type: str,
              required: set[str], ref_column: str) -> LoadResult:
    result = LoadResult(source_file=str(path))
    # utf-8-sig quietly removes the byte-order mark that Excel-made CSVs often start with.
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise MissingColumnsError(f"{path.name} is missing columns: {sorted(missing)}")
        rows = list(reader)
    with conn:   # one transaction per file: all rows land, or none do
        for line_number, row in enumerate(rows, start=2):   # line 1 is the header
            # Fall back to the line number if the record's own ID is blank.
            source_ref = row[ref_column].strip() or f"line-{line_number}"
            _insert_raw(conn, result, source_type, str(path), source_ref, row)
    return result


def load_erp_csv(conn: sqlite3.Connection, path: Path) -> LoadResult:
    return _load_csv(conn, path, "erp", ERP_REQUIRED, ref_column="po_number")


def load_quality_csv(conn: sqlite3.Connection, path: Path) -> LoadResult:
    return _load_csv(conn, path, "quality", QUALITY_REQUIRED, ref_column="report_id")


def load_spec_pdfs(conn: sqlite3.Connection, folder: Path) -> LoadResult:
    """Register each PDF by path and byte fingerprint. The file itself stays where it is.

    Extraction later re-checks the fingerprint, so a file changed after loading is detected.
    """
    result = LoadResult(source_file=str(folder))
    with conn:
        for pdf in sorted(folder.glob("*.pdf")):
            data = pdf.read_bytes()
            file_hash = _sha256(data)
            payload = {"file_path": str(pdf), "size_bytes": len(data), "sha256": file_hash}
            _insert_raw(conn, result, "spec", str(pdf), pdf.stem, payload, content_hash=file_hash)
    return result


def latest_raw_records(conn: sqlite3.Connection, source_type: str) -> list[sqlite3.Row]:
    """The newest version of each source record. Older versions stay in the table for audit."""
    return conn.execute(
        """SELECT r.* FROM raw_records r
           WHERE r.source_type = ?
             AND r.raw_id = (SELECT MAX(raw_id) FROM raw_records
                             WHERE source_type = r.source_type
                               AND source_file = r.source_file
                               AND source_ref  = r.source_ref)
           ORDER BY r.raw_id""",
        (source_type,),
    ).fetchall()


def ingest_dataset(conn: sqlite3.Connection, data_dir: Path) -> list[LoadResult]:
    """Load all three sources for one dataset folder (e.g. data/fixture)."""
    return [
        load_erp_csv(conn, data_dir / "erp_purchase_orders.csv"),
        load_quality_csv(conn, data_dir / "quality_reports.csv"),
        load_spec_pdfs(conn, data_dir / "specs"),
    ]
