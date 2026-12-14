"""The business questions PartGraph answers. Read-only, deterministic, no LLM.

These five functions are the only way the dashboard (or a future AI agent) reads
data. Each returns typed results that carry their source records and caveats.

  search_parts(conn, query)              find parts by any spelling of number or name
  get_part_360(conn, part_id)            everything known about one part, with provenance
  find_similar_parts(conn, part_id)      related parts, with spec conflicts called out
  price_gaps(conn)                       same part bought at different prices
  supplier_quality_summary(conn, name)   incidents per supplier; rates only with a real denominator
"""

import json
import sqlite3
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from partgraph.match.normalize import (
    clean_supplier_name,
    normalize_material,
    normalize_part_number,
    parse_description,
)

SIMULATED = "Based on simulated data."
SAME_UNIT = {"EA", "PCS", "PC", "EACH"}
SIZE_FIELDS = ["thickness_mm", "width_mm", "length_mm", "outer_diameter_mm",
               "hole_diameter_mm", "hole_spacing_mm"]
SIZE_TOLERANCE_MM = 0.1


# ---------- Result types ----------

@dataclass
class PartSummary:
    part_id: int
    name: str
    part_key: str | None
    category: str | None
    material: str | None
    revision: str | None
    records: dict[str, int]          # source type -> number of linked records


@dataclass
class SourceRecord:
    source_type: str
    source_ref: str
    as_written: str
    source_file: str
    loaded_at: str
    content_hash: str
    score: float
    decided_by: str
    reason: str
    reviewer_note: str | None


@dataclass
class Purchase:
    po_number: str
    as_written: str
    supplier: str | None
    unit_price: float
    currency: str
    qty: int
    uom: str
    po_date: str
    lot: str


@dataclass
class Incident:
    report_id: str
    as_written: str
    report_date: str
    defect: str
    severity: str
    supplier: str | None
    attribution: str                 # 'lot', 'named', or 'none'
    attribution_detail: str


@dataclass
class SimilarPart:
    part_id: int
    name: str
    relationship: str                # 'similar, not interchangeable' or 'possible duplicate (unconfirmed)'
    agrees_on: list[str]
    conflicts: list[str]


@dataclass
class PriceGap:
    part_id: int
    part_name: str
    lowest_price: float
    lowest_supplier: str | None
    lowest_po: str
    lines: list[dict]                # one per higher-priced purchase
    illustrative_gross_opportunity: float
    caveats: list[str]


@dataclass
class Part360:
    summary: PartSummary
    spec: dict                       # attribute -> value (mm)
    sources: list[SourceRecord]
    purchases: list[Purchase]
    suppliers: list[str]
    incidents: list[Incident]
    similar: list[SimilarPart]
    price_gap: PriceGap | None
    pending_reviews: int
    caveats: list[str] = field(default_factory=list)


@dataclass
class SupplierQuality:
    supplier: str
    lots_received: int               # denominator: purchase lots from this supplier
    incidents_confirmed_by_lot: int  # numerator: incidents whose lot matches one of those lots
    incidents_named_only: int        # supplier named on the report, no matching lot
    incidents_per_100_lots: float | None
    by_severity: dict[str, int]
    caveats: list[str]


# ---------- Helpers ----------

def _supplier_names(conn) -> dict[str, str]:
    return {r["alias"]: r["name"] for r in conn.execute(
        "SELECT a.alias, s.name FROM supplier_aliases a JOIN suppliers s USING (supplier_id)")}


def _links(conn, part_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT r.*, l.score, l.decided_by, l.signals, l.reviewer_note FROM record_links l
           JOIN raw_records r USING (raw_id) WHERE l.part_id = ?
           ORDER BY r.source_type, r.source_ref""", (part_id,)).fetchall()


def _as_written(source_type: str, payload: dict, conn, raw_id: int) -> str:
    if source_type == "erp":
        return payload["part_number"]
    if source_type == "quality":
        return payload["part_reference"]
    row = conn.execute("SELECT part_ref, part_name FROM extracted_specs WHERE raw_id = ?",
                       (raw_id,)).fetchone()
    return (row["part_ref"] or row["part_name"] or "") if row else ""


def _summary(conn, part: sqlite3.Row) -> PartSummary:
    counts = {r["source_type"]: r["n"] for r in conn.execute(
        """SELECT r.source_type, COUNT(*) AS n FROM record_links l JOIN raw_records r USING (raw_id)
           WHERE l.part_id = ? GROUP BY r.source_type""", (part["part_id"],))}
    return PartSummary(part["part_id"], part["display_name"], part["part_key"], part["category"],
                       part["material"], part["revision"], counts)


def _purchases(conn, part_id: int) -> list[Purchase]:
    names = _supplier_names(conn)
    result = []
    for row in _links(conn, part_id):
        if row["source_type"] == "erp":
            p = json.loads(row["payload"])
            result.append(Purchase(p["po_number"], p["part_number"], names.get(p["supplier"].strip()),
                                   float(p["unit_price"]), p["currency"], int(p["qty"]), p["uom"],
                                   p["po_date"], p["lot"]))
    return result


def _incidents(conn, part_id: int) -> list[Incident]:
    names = _supplier_names(conn)
    lots = {p.lot: p for p in _purchases(conn, part_id) if p.lot}
    result = []
    for row in _links(conn, part_id):
        if row["source_type"] != "quality":
            continue
        q = json.loads(row["payload"])
        named = names.get(q["supplier"].strip()) if q["supplier"].strip() else None
        if q["lot"] and q["lot"] in lots:
            po = lots[q["lot"]]
            attribution, detail = "lot", f"lot {q['lot']} matches {po.po_number} from {po.supplier}"
            supplier = po.supplier
        elif named:
            attribution, detail, supplier = "named", "supplier named on the report; no lot to confirm it", named
        else:
            attribution, detail, supplier = "none", "supplier not stated: not attributed", None
        result.append(Incident(q["report_id"], q["part_reference"], q["report_date"], q["defect"],
                               q["severity"], supplier, attribution, detail))
    return result


def _pending_review_count(conn, part_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM review_queue WHERE candidate_part_id = ?",
                        (part_id,)).fetchone()[0]


# ---------- 1. Search ----------

def search_parts(conn: sqlite3.Connection, query: str, limit: int = 10) -> list[PartSummary]:
    """Find parts by any spelling: 'brk42', 'Bracket 42', 'BKT42-B' or part of a name.

    A query that reads as a part number matches that key and its variants (BRK-42, BRK-42-HD).
    Otherwise names and the identifiers written on linked records are fuzzy-matched.
    """
    scored: dict[int, float] = {}
    part_id = normalize_part_number(query)
    if part_id:
        for row in conn.execute("SELECT part_id, part_key FROM canonical_parts"):
            if row["part_key"] == part_id.key:
                scored[row["part_id"]] = 100
            elif row["part_key"] and row["part_key"].startswith(part_id.key + "-"):
                scored[row["part_id"]] = 90          # a variant of the requested part
    category = parse_description(query)["category"]   # 'housing', 'brkt', 'bolt' -> category
    for row in conn.execute("SELECT part_id, display_name, category FROM canonical_parts"):
        score = fuzz.WRatio(query, row["display_name"])
        if score >= 85:
            scored[row["part_id"]] = max(scored.get(row["part_id"], 0), score * 0.9)
        elif category and row["category"] == category:
            scored[row["part_id"]] = max(scored.get(row["part_id"], 0), 50)
    best = sorted(scored, key=lambda pid: -scored[pid])[:limit]
    parts = {r["part_id"]: r for r in conn.execute("SELECT * FROM canonical_parts")}
    return [_summary(conn, parts[pid]) for pid in best]


# ---------- 2. Part 360 ----------

def get_part_360(conn: sqlite3.Connection, part_id: int) -> Part360:
    part = conn.execute("SELECT * FROM canonical_parts WHERE part_id = ?", (part_id,)).fetchone()
    if part is None:
        raise ValueError(f"no canonical part {part_id}")
    sources = []
    for row in _links(conn, part_id):
        payload = json.loads(row["payload"])
        sources.append(SourceRecord(
            row["source_type"], row["source_ref"],
            _as_written(row["source_type"], payload, conn, row["raw_id"]),
            row["source_file"], row["loaded_at"], row["content_hash"][:12], row["score"],
            row["decided_by"], json.loads(row["signals"])["reason"], row["reviewer_note"]))
    purchases = _purchases(conn, part_id)
    pending = _pending_review_count(conn, part_id)
    caveats = [SIMULATED]
    if pending:
        caveats.append(f"{pending} record(s) awaiting review are not included until a person decides.")
    return Part360(
        summary=_summary(conn, part),
        spec={f: part[f] for f in SIZE_FIELDS + ["hole_count"] if part[f] is not None},
        sources=sources, purchases=purchases,
        suppliers=sorted({p.supplier for p in purchases if p.supplier}),
        incidents=_incidents(conn, part_id),
        similar=find_similar_parts(conn, part_id),
        price_gap=_price_gap(conn, part_id, part["display_name"], purchases),
        pending_reviews=pending, caveats=caveats)


# ---------- 3. Similar parts ----------

def find_similar_parts(conn: sqlite3.Connection, part_id: int,
                       min_agreements: int = 3) -> list[SimilarPart]:
    """Parts of the same category that agree on at least `min_agreements` known attributes.

    Any known disagreement -> 'similar, not interchangeable': shown as related, never merged,
    never price-compared. No disagreement -> 'possible duplicate (unconfirmed)': worth an
    engineer's look, counted separately from confirmed duplicates.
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
            relationship = ("similar, not interchangeable" if conflicts
                            else "possible duplicate (unconfirmed)")
            results.append(SimilarPart(other["part_id"], other["display_name"], relationship,
                                       agree, conflicts))
    return sorted(results, key=lambda s: (-len(s.agrees_on), len(s.conflicts)))


# ---------- 4. Price gaps ----------

def _price_gap(conn, part_id: int, part_name: str, purchases: list[Purchase]) -> PriceGap | None:
    caveats = ["Gross figure before freight, tooling, minimum order quantities, lead time, "
               "supplier qualification and quality costs. Not realized savings; not annualized.",
               "Compares purchases of the same canonical part only; similar parts are never compared.",
               SIMULATED]
    comparable = [p for p in purchases if p.currency == "USD" and p.uom.upper() in SAME_UNIT]
    excluded = [p.po_number for p in purchases if p not in comparable]
    if excluded:
        caveats.append(f"Excluded (different currency or unit of measure): {', '.join(excluded)}")
    pending = _pending_review_count(conn, part_id)
    if pending:
        caveats.append(f"{pending} record(s) awaiting review are not included.")
    if len({p.unit_price for p in comparable}) < 2:
        return None
    lowest = min(comparable, key=lambda p: p.unit_price)
    lines, total = [], 0.0
    for p in sorted(comparable, key=lambda p: -p.unit_price):
        if p.unit_price > lowest.unit_price:
            gap = round(p.unit_price - lowest.unit_price, 2)
            lines.append({"po_number": p.po_number, "supplier": p.supplier, "unit_price": p.unit_price,
                          "qty": p.qty, "gap_per_unit": gap, "gross": round(gap * p.qty, 2)})
            total += gap * p.qty
    return PriceGap(part_id, part_name, lowest.unit_price, lowest.supplier, lowest.po_number,
                    lines, round(total, 2), caveats)


def price_gaps(conn: sqlite3.Connection, min_gap_percent: float = 5.0) -> list[PriceGap]:
    """Every part bought at different unit prices, largest illustrative opportunity first.

    Gaps under `min_gap_percent` of the lowest price are ignored as normal price noise.
    """
    result = []
    for part in conn.execute("SELECT part_id, display_name FROM canonical_parts"):
        gap = _price_gap(conn, part["part_id"], part["display_name"],
                         _purchases(conn, part["part_id"]))
        if gap is None:
            continue
        gap.lines = [l for l in gap.lines
                     if l["gap_per_unit"] / gap.lowest_price * 100 >= min_gap_percent]
        if gap.lines:
            gap.illustrative_gross_opportunity = round(sum(l["gross"] for l in gap.lines), 2)
            result.append(gap)
    return sorted(result, key=lambda g: -g.illustrative_gross_opportunity)


# ---------- 5. Supplier quality ----------

def supplier_quality_summary(conn: sqlite3.Connection,
                             supplier: str | None = None) -> list[SupplierQuality]:
    """Incidents per supplier. A rate is given only where numerator and denominator match:
    incidents confirmed by lot / lots received from that supplier.
    """
    names = _supplier_names(conn)
    lots_by_supplier: dict[str, set[str]] = {}
    for row in conn.execute("SELECT payload FROM record_links l JOIN raw_records r USING (raw_id) "
                            "WHERE r.source_type = 'erp'"):
        p = json.loads(row["payload"])
        name = names.get(p["supplier"].strip())
        if name and p["lot"]:
            lots_by_supplier.setdefault(name, set()).add(p["lot"])

    confirmed: dict[str, int] = {}
    named_only: dict[str, int] = {}
    severity: dict[str, dict[str, int]] = {}
    for part in conn.execute("SELECT part_id FROM canonical_parts"):
        for incident in _incidents(conn, part["part_id"]):
            if incident.attribution == "none":
                continue
            bucket = confirmed if incident.attribution == "lot" else named_only
            bucket[incident.supplier] = bucket.get(incident.supplier, 0) + 1
            sev = severity.setdefault(incident.supplier, {})
            sev[incident.severity] = sev.get(incident.severity, 0) + 1

    all_suppliers = sorted(set(lots_by_supplier) | set(confirmed) | set(named_only))
    if supplier:
        # Any alias ('HALVORSEN STEEL') or part of a name ('halvorsen') finds the supplier.
        target = names.get(supplier.strip())
        query = clean_supplier_name(supplier)
        all_suppliers = [s for s in all_suppliers if s == target or (query and query in s)]
    result = []
    for name in all_suppliers:
        lots = len(lots_by_supplier.get(name, set()))
        hits = confirmed.get(name, 0)
        caveats = ["An incident report shows a problem was found, not that the supplier caused it.",
                   "Incidents naming a supplier without a matching lot are counted but not in the rate.",
                   SIMULATED]
        if lots < 10:
            caveats.append(f"Only {lots} lots received: too few for a reliable rate.")
        result.append(SupplierQuality(
            name, lots, hits, named_only.get(name, 0),
            round(hits / lots * 100, 1) if lots else None,
            severity.get(name, {}), caveats))
    return sorted(result, key=lambda s: -(s.incidents_per_100_lots or 0))


# ---------- Review queue (read side; decisions are written by match.resolve.record_decision) ----------

@dataclass
class ReviewItem:
    raw_id: int
    source_type: str
    source_ref: str
    as_written: str
    details: str                    # the record's description / defect text
    candidate_part_id: int
    candidate_name: str
    score: float
    reason: str
    candidates: list[dict]          # top candidates with supporting / conflicting signals


@dataclass
class Decision:
    source_ref: str
    as_written: str
    part_name: str | None
    decision: str
    note: str | None
    decided_at: str


def pending_reviews(conn: sqlite3.Connection) -> list[ReviewItem]:
    items = []
    for row in conn.execute(
            """SELECT q.*, r.source_type, r.source_ref, r.payload, p.display_name
               FROM review_queue q JOIN raw_records r USING (raw_id)
               JOIN canonical_parts p ON p.part_id = q.candidate_part_id ORDER BY q.score DESC"""):
        payload = json.loads(row["payload"])
        details = payload.get("description") or payload.get("defect") or ""
        items.append(ReviewItem(
            row["raw_id"], row["source_type"], row["source_ref"],
            _as_written(row["source_type"], payload, conn, row["raw_id"]), details,
            row["candidate_part_id"], row["display_name"], row["score"], row["reason"],
            json.loads(row["evidence"]).get("candidates", [])))
    return items


def decision_history(conn: sqlite3.Connection) -> list[Decision]:
    result = []
    for row in conn.execute(
            """SELECT d.*, r.source_type, r.source_ref, r.payload, p.display_name
               FROM review_decisions d JOIN raw_records r USING (raw_id)
               LEFT JOIN canonical_parts p ON p.seed_raw_id = d.candidate_seed_raw_id
               ORDER BY d.decided_at DESC"""):
        payload = json.loads(row["payload"])
        result.append(Decision(row["source_ref"],
                               _as_written(row["source_type"], payload, conn, row["raw_id"]),
                               row["display_name"], row["decision"], row["reviewer_note"],
                               row["decided_at"]))
    return result
