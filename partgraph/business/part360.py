"""Answer business questions about one canonical part, from the database only.

Deterministic, no LLM. Every number comes with the source records behind it
and the assumptions it depends on.
"""

import json
import sqlite3
from dataclasses import dataclass, field

from partgraph.match.normalize import normalize_material

SAME_UNIT = {"EA": "each", "PCS": "each", "PC": "each", "EACH": "each"}
SIZE_FIELDS = ["thickness_mm", "width_mm", "length_mm", "outer_diameter_mm",
               "hole_diameter_mm", "hole_spacing_mm"]
SIZE_TOLERANCE_MM = 0.1


@dataclass
class Purchase:
    po_number: str
    part_number_as_written: str
    supplier: str
    unit_price: float
    currency: str
    qty: int
    uom: str
    lot: str


@dataclass
class Incident:
    report_id: str
    reference_as_written: str
    defect: str
    severity: str
    supplier: str | None
    attribution: str      # how sure we are which supplier it concerns


@dataclass
class PriceGap:
    lowest_price: float
    lowest_supplier: str
    lines: list[dict]               # each higher-priced purchase and its gap
    illustrative_gross_opportunity: float
    caveats: list[str] = field(default_factory=list)


def _supplier_name(conn, raw_name: str) -> str | None:
    row = conn.execute("""SELECT s.name FROM supplier_aliases a JOIN suppliers s USING (supplier_id)
                          WHERE a.alias = ?""", (raw_name.strip(),)).fetchone()
    return row["name"] if row else None


def find_part(conn: sqlite3.Connection, part_key: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM canonical_parts WHERE part_key = ?", (part_key,)).fetchone()


def linked_records(conn: sqlite3.Connection, part_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT r.*, l.score, l.decided_by, l.signals FROM record_links l
           JOIN raw_records r USING (raw_id) WHERE l.part_id = ? ORDER BY r.source_type, r.source_ref""",
        (part_id,)).fetchall()


def purchases(conn: sqlite3.Connection, part_id: int) -> list[Purchase]:
    result = []
    for row in linked_records(conn, part_id):
        if row["source_type"] != "erp":
            continue
        p = json.loads(row["payload"])
        result.append(Purchase(p["po_number"], p["part_number"], _supplier_name(conn, p["supplier"]),
                               float(p["unit_price"]), p["currency"], int(p["qty"]), p["uom"], p["lot"]))
    return result


def incidents(conn: sqlite3.Connection, part_id: int) -> list[Incident]:
    lots = {p.lot: p for p in purchases(conn, part_id) if p.lot}
    result = []
    for row in linked_records(conn, part_id):
        if row["source_type"] != "quality":
            continue
        q = json.loads(row["payload"])
        supplier = _supplier_name(conn, q["supplier"]) if q["supplier"].strip() else None
        if q["lot"] and q["lot"] in lots:
            attribution = f"lot {q['lot']} matches {lots[q['lot']].po_number} ({lots[q['lot']].supplier})"
        elif supplier:
            attribution = "supplier named on the report, no lot to confirm it"
        else:
            attribution = "supplier not stated: not attributed to any supplier"
        result.append(Incident(q["report_id"], q["part_reference"], q["defect"], q["severity"],
                               supplier, attribution))
    return result


def price_gap(conn: sqlite3.Connection, part_id: int) -> PriceGap | None:
    """Same canonical part bought at different unit prices.

    Illustrative gross opportunity = sum over higher-priced purchases of
    (their price - lowest observed price) x their quantity.
    """
    buys = purchases(conn, part_id)
    caveats = ["Gross figure before freight, tooling, minimum order quantities, lead time, "
               "supplier qualification and quality costs. Not realized savings.",
               "Based on simulated data."]
    comparable = [b for b in buys if b.currency == "USD" and b.uom.upper() in SAME_UNIT]
    excluded = [b.po_number for b in buys if b not in comparable]
    if excluded:
        caveats.append(f"Excluded (different currency or unit): {', '.join(excluded)}")
    if len({b.unit_price for b in comparable}) < 2:
        return None
    lowest = min(comparable, key=lambda b: b.unit_price)
    lines, total = [], 0.0
    for b in comparable:
        if b.unit_price > lowest.unit_price:
            gap = round(b.unit_price - lowest.unit_price, 2)
            lines.append({"po_number": b.po_number, "supplier": b.supplier, "unit_price": b.unit_price,
                          "qty": b.qty, "gap_per_unit": gap, "gross": round(gap * b.qty, 2)})
            total += gap * b.qty
    return PriceGap(lowest.unit_price, lowest.supplier, lines, round(total, 2), caveats)


def find_similar_parts(conn: sqlite3.Connection, part_id: int, min_agreements: int = 3) -> list[dict]:
    """Other parts of the same category that agree on several attributes.

    Any disagreement on a known value makes them 'similar, not interchangeable':
    shown as related, never merged, never price-compared as if equivalent.
    """
    me = conn.execute("SELECT * FROM canonical_parts WHERE part_id = ?", (part_id,)).fetchone()
    others = conn.execute("SELECT * FROM canonical_parts WHERE part_id != ? AND category = ?",
                          (part_id, me["category"])).fetchall()
    my_material = normalize_material(me["material"])
    results = []
    for other in others:
        agree, conflicts = [], []
        for size in SIZE_FIELDS + ["hole_count"]:
            a, b = me[size], other[size]
            if a is None or b is None:
                continue
            label = size.removesuffix("_mm").replace("_", " ")
            if abs(a - b) <= SIZE_TOLERANCE_MM:
                agree.append(f"{label} {a:g}")
            else:
                conflicts.append(f"{label} {a:g} vs {b:g}")
        their_material = normalize_material(other["material"])
        if my_material and their_material:
            if my_material.conflicts_with(their_material):
                conflicts.append(f"material {my_material} vs {their_material}")
            else:
                agree.append(f"material {their_material}")
        if len(agree) >= min_agreements:
            results.append({
                "part_id": other["part_id"], "name": other["display_name"],
                "relationship": "similar, not interchangeable" if conflicts else "possible duplicate: review",
                "agrees_on": agree, "conflicts": conflicts,
            })
    return sorted(results, key=lambda r: -len(r["agrees_on"]))
