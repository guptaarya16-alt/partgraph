"""Build one comparable feature record for every source record.

Specs, purchase orders and quality reports all become RecordFeatures, so the
matcher compares like with like. Fields the source doesn't state stay None.
"""

import json
import sqlite3
from dataclasses import dataclass, field

from partgraph.ingest.loaders import latest_raw_records
from partgraph.match.normalize import (
    Material,
    clean_text,
    group_supplier_names,
    normalize_material,
    normalize_part_number,
    parse_description,
)

DIMENSIONS = ["thickness_mm", "width_mm", "length_mm", "outer_diameter_mm",
              "hole_diameter_mm", "hole_spacing_mm"]


@dataclass
class RecordFeatures:
    raw_id: int
    source_type: str                 # 'spec', 'erp' or 'quality'
    source_ref: str                  # e.g. 'PO-40007'
    raw_identifier: str              # the part number / reference exactly as written
    part_key: str | None             # normalized, e.g. 'BRK-42'
    revision: str | None
    category: str | None
    material: Material | None
    dims: dict[str, float] = field(default_factory=dict)   # only the known ones
    hole_count: int | None = None
    supplier: str | None = None      # standard supplier name
    lot: str | None = None
    text: str = ""                   # cleaned free text, for fuzzy comparison
    name: str | None = None          # spec part name, e.g. 'Bracket 42'

    def known_attribute_count(self) -> int:
        """How much this record tells us. Richer records are matched first."""
        return (len(self.dims) + (self.material is not None) + (self.hole_count is not None)
                + (self.category is not None) + (self.part_key is not None))


def build_supplier_table(conn: sqlite3.Connection) -> dict[str, str]:
    """Group every supplier spelling seen in ERP and quality data; save to the suppliers tables."""
    names = set()
    for source_type in ("erp", "quality"):
        for raw in latest_raw_records(conn, source_type):
            name = json.loads(raw["payload"]).get("supplier", "").strip()
            if name:
                names.add(name)
    mapping = group_supplier_names(sorted(names))
    with conn:
        conn.execute("DELETE FROM supplier_aliases")
        conn.execute("DELETE FROM suppliers")
        for standard in sorted(set(mapping.values())):
            conn.execute("INSERT INTO suppliers (name) VALUES (?)", (standard,))
        for alias, standard in mapping.items():
            conn.execute(
                "INSERT INTO supplier_aliases (alias, supplier_id) "
                "SELECT ?, supplier_id FROM suppliers WHERE name = ?", (alias, standard))
    return mapping


def spec_features(conn: sqlite3.Connection) -> list[RecordFeatures]:
    # Only the latest version of each document: older versions stay stored for audit, not matched.
    latest = {raw["raw_id"] for raw in latest_raw_records(conn, "spec")}
    rows = [row for row in conn.execute(
        """SELECT s.*, r.source_ref FROM extracted_specs s
           JOIN raw_records r ON r.raw_id = s.raw_id ORDER BY s.raw_id""") if row["raw_id"] in latest]
    features = []
    for row in rows:
        part_id = normalize_part_number(row["part_ref"]) or normalize_part_number(row["part_name"])
        features.append(RecordFeatures(
            raw_id=row["raw_id"], source_type="spec", source_ref=row["source_ref"],
            raw_identifier=row["part_ref"] or row["part_name"] or "",
            part_key=part_id.key if part_id else None,
            revision=row["revision"] or (part_id.revision if part_id else None),
            category=row["category"] or (part_id.category if part_id else None),
            material=normalize_material(row["material"]),
            dims={d: row[d] for d in DIMENSIONS if row[d] is not None},
            hole_count=row["hole_count"],
            text=clean_text(" ".join(filter(None, [row["part_name"], row["material"]]))),
            name=row["part_name"],
        ))
    return features


def erp_features(conn: sqlite3.Connection, suppliers: dict[str, str]) -> list[RecordFeatures]:
    features = []
    for raw in latest_raw_records(conn, "erp"):
        p = json.loads(raw["payload"])
        part_id = normalize_part_number(p["part_number"])
        desc = parse_description(p["description"])
        features.append(RecordFeatures(
            raw_id=raw["raw_id"], source_type="erp", source_ref=raw["source_ref"],
            raw_identifier=p["part_number"],
            part_key=part_id.key if part_id else None,
            revision=(part_id.revision if part_id else None) or desc["revision"],
            category=desc["category"] or (part_id.category if part_id else None),
            material=desc["material"],
            dims={d: desc[d] for d in DIMENSIONS if desc.get(d) is not None},
            hole_count=desc["hole_count"],
            supplier=suppliers.get(p["supplier"].strip()),
            lot=p.get("lot") or None,
            text=clean_text(f"{p['part_number']} {p['description']}"),
        ))
    return features


def quality_features(conn: sqlite3.Connection, suppliers: dict[str, str]) -> list[RecordFeatures]:
    features = []
    for raw in latest_raw_records(conn, "quality"):
        p = json.loads(raw["payload"])
        part_id = normalize_part_number(p["part_reference"])
        features.append(RecordFeatures(
            raw_id=raw["raw_id"], source_type="quality", source_ref=raw["source_ref"],
            raw_identifier=p["part_reference"],
            part_key=part_id.key if part_id else None,
            revision=part_id.revision if part_id else None,
            category=part_id.category if part_id else None,
            material=normalize_material(p["part_reference"]),
            supplier=suppliers.get(p["supplier"].strip()) if p["supplier"].strip() else None,
            lot=p.get("lot") or None,
            text=clean_text(p["part_reference"]),
        ))
    return features


def all_features(conn: sqlite3.Connection) -> list[RecordFeatures]:
    suppliers = build_supplier_table(conn)
    return spec_features(conn) + erp_features(conn, suppliers) + quality_features(conn, suppliers)
