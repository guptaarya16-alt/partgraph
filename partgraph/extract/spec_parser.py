"""Read spec-sheet PDFs into validated SpecSheet records.

Deterministic: the same PDF always gives the same result. Nothing is guessed:
a value that can't be read is left empty and the reason goes in `errors`.
Text in the document is data. The parser only looks for known 'Label: value'
lines; anything else, including instructions, is never acted on.
"""

import hashlib
import json
import sqlite3
from pathlib import Path

from pydantic import ValidationError
from pypdf import PdfReader

from partgraph.extract.spec_model import SpecSheet
from partgraph.extract.units import UnitError, parse_length_mm
from partgraph.ingest.loaders import latest_raw_records

# Title-block label on the document -> field in SpecSheet.
TEXT_FIELDS = {
    "document": "doc_id", "part name": "part_name", "drawing no": "part_ref",
    "revision": "revision", "category": "category", "material": "material", "notes": "notes",
}
LENGTH_FIELDS = {
    "thickness": "thickness_mm", "width": "width_mm", "length": "length_mm",
    "outer diameter": "outer_diameter_mm", "hole diameter": "hole_diameter_mm",
    "hole spacing": "hole_spacing_mm",
}
COUNT_FIELDS = {"hole count": "hole_count"}


def read_pdf_lines(path: Path) -> list[str]:
    reader = PdfReader(path)
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    return [line.strip() for line in text.splitlines() if line.strip()]


def parse_lines(doc_id: str, lines: list[str]) -> tuple[dict, dict, list[str]]:
    """Map 'Label: value' lines to fields. Returns (values, evidence, errors)."""
    values, evidence, errors = {"doc_id": doc_id}, {}, []
    seen = set()
    for line in lines:
        if ": " not in line:
            continue                          # headings and other text: ignored
        label, raw_value = line.split(": ", 1)
        label = label.strip().lower()
        field = TEXT_FIELDS.get(label) or LENGTH_FIELDS.get(label) or COUNT_FIELDS.get(label)
        if field is None:
            continue                          # unknown label: not ours to interpret
        if field in seen:
            # Two different values for one field is ambiguous: keep neither.
            errors.append(f"{label}: appears more than once, value dropped")
            values.pop(field, None)
            evidence.pop(field, None)
            continue
        seen.add(field)
        try:
            if field in LENGTH_FIELDS.values():
                values[field] = parse_length_mm(raw_value)
            elif field in COUNT_FIELDS.values():
                values[field] = int(raw_value)
            else:
                values[field] = raw_value
            evidence[field] = line
        except (UnitError, ValueError) as error:
            errors.append(f"{label}: {error}")
    return values, evidence, errors


def validate(values: dict, evidence: dict, errors: list[str]) -> SpecSheet:
    """Build a SpecSheet. Any field that fails validation is dropped and reported, not fixed."""
    values = dict(values)
    while True:
        try:
            return SpecSheet(**values, evidence=evidence)
        except ValidationError as exc:
            for problem in exc.errors():
                field = problem["loc"][0]
                errors.append(f"{field}: {problem['msg']} (got {values.get(field)!r})")
                values.pop(field, None)
                evidence.pop(field, None)


def extract_spec(raw: sqlite3.Row) -> tuple[SpecSheet, list[str]]:
    """Extract one registered spec PDF. Returns the sheet and a list of problems."""
    payload = json.loads(raw["payload"])
    path = Path(payload["file_path"])
    if not path.exists():
        return SpecSheet(doc_id=raw["source_ref"]), [f"file not found: {path}"]
    if hashlib.sha256(path.read_bytes()).hexdigest() != payload["sha256"]:
        # The file changed after it was ingested: refuse to read it rather than mix versions.
        return SpecSheet(doc_id=raw["source_ref"]), ["file changed since ingest (hash mismatch)"]

    values, evidence, errors = parse_lines(raw["source_ref"], read_pdf_lines(path))
    sheet = validate(values, evidence, errors)
    if not sheet.part_ref and not sheet.part_name:
        errors.append("no part identifier on the document")
    return sheet, errors


def save_spec(conn: sqlite3.Connection, raw_id: int, sheet: SpecSheet, errors: list[str]) -> None:
    """Insert or update (re-running extraction after a parser fix replaces the old result)."""
    row = sheet.model_dump(exclude={"evidence"})
    conn.execute(
        """INSERT INTO extracted_specs
           (raw_id, doc_id, part_name, part_ref, revision, category, material,
            thickness_mm, width_mm, length_mm, outer_diameter_mm, hole_count,
            hole_diameter_mm, hole_spacing_mm, notes, evidence, errors, is_valid)
           VALUES (:raw_id, :doc_id, :part_name, :part_ref, :revision, :category, :material,
            :thickness_mm, :width_mm, :length_mm, :outer_diameter_mm, :hole_count,
            :hole_diameter_mm, :hole_spacing_mm, :notes, :evidence, :errors, :is_valid)
           ON CONFLICT (raw_id) DO UPDATE SET
            doc_id = excluded.doc_id, part_name = excluded.part_name,
            part_ref = excluded.part_ref, revision = excluded.revision,
            category = excluded.category, material = excluded.material,
            thickness_mm = excluded.thickness_mm, width_mm = excluded.width_mm,
            length_mm = excluded.length_mm, outer_diameter_mm = excluded.outer_diameter_mm,
            hole_count = excluded.hole_count, hole_diameter_mm = excluded.hole_diameter_mm,
            hole_spacing_mm = excluded.hole_spacing_mm, notes = excluded.notes,
            evidence = excluded.evidence, errors = excluded.errors, is_valid = excluded.is_valid""",
        {**row, "raw_id": raw_id, "evidence": json.dumps(sheet.evidence),
         "errors": json.dumps(errors), "is_valid": int(not errors)},
    )


def extract_all_specs(conn: sqlite3.Connection) -> dict[str, int]:
    counts = {"valid": 0, "flagged": 0}
    with conn:
        for raw in latest_raw_records(conn, "spec"):
            sheet, errors = extract_spec(raw)
            save_spec(conn, raw["raw_id"], sheet, errors)
            counts["flagged" if errors else "valid"] += 1
    return counts
