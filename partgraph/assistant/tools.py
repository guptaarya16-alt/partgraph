"""The tools the chatbot may call. All read-only; none write data or run SQL from the model.

Each tool wraps tested code (mostly business/functions.py) and returns a compact
JSON-ready dict, so a small local model can read the result. The model only
chooses WHICH tool and WHAT arguments; the numbers always come from our code.
"""

import json
import re
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

from partgraph.business import functions as biz
from partgraph.evaluate.results import load_metrics, report_path

DOC_FILES = [Path("README.md"), Path("docs/decisions.md"), Path("docs/failure-analysis.md"),
             Path("docs/customer-pilot.md"), report_path()]
MAX_RESULT_CHARS = 6000


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict            # JSON schema for the arguments
    handler: Callable           # handler(conn, **arguments) -> dict


def _schema(properties: dict | None = None, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": properties or {}, "required": required or []}


def _resolve_part(conn, part: str):
    """Turn a part name or any spelling of its number into one part (best search match)."""
    matches = biz.search_parts(conn, part)
    return (matches[0], [m.name for m in matches[1:4]]) if matches else (None, [])


# ---------- Handlers ----------

def search_parts(conn, query: str) -> dict:
    return {"query": query, "results": [
        {"name": p.name, "part_number": p.part_key, "category": p.category,
         "material": p.material, "linked_records": p.records} for p in biz.search_parts(conn, query)]}


def part_details(conn, part: str) -> dict:
    found, others = _resolve_part(conn, part)
    if not found:
        return {"error": f"No part found for {part!r}. Try search_parts."}
    p = biz.get_part_360(conn, found.part_id)
    return {
        "part": p.summary.name, "part_number": p.summary.part_key, "revision": p.summary.revision,
        "category": p.summary.category, "material": p.summary.material, "spec_mm": p.spec,
        "purchases": [{"po": b.po_number, "written_as": b.as_written, "supplier": b.supplier,
                       "unit_price_usd": b.unit_price, "qty": b.qty, "lot": b.lot} for b in p.purchases],
        "price_gap": None if not p.price_gap else {
            "lowest_price": p.price_gap.lowest_price, "lowest_supplier": p.price_gap.lowest_supplier,
            "higher_priced_purchases": p.price_gap.lines,
            "illustrative_gross_opportunity_usd": p.price_gap.illustrative_gross_opportunity},
        "quality_incidents": [{"report": i.report_id, "defect": i.defect, "severity": i.severity,
                               "supplier": i.supplier, "attribution": i.attribution_detail}
                              for i in p.incidents],
        "similar_parts": [{"name": s.name, "relationship": s.relationship,
                           "conflicts": s.conflicts} for s in p.similar[:5]],
        "linked_source_records": [{"record": r.source_ref, "type": r.source_type,
                                   "written_as": r.as_written, "decided_by": r.decided_by,
                                   "score": r.score} for r in p.sources],
        "pending_reviews": p.pending_reviews,
        "other_parts_matching_the_search": others,
        "caveats": p.caveats,
    }


def similar_parts(conn, part: str) -> dict:
    found, _ = _resolve_part(conn, part)
    if not found:
        return {"error": f"No part found for {part!r}."}
    return {"part": found.name, "similar": [asdict(s) for s in biz.find_similar_parts(conn, found.part_id)],
            "rule": "Any known spec conflict means 'similar, not interchangeable': never merged or "
                    "price-compared. No conflict means 'possible duplicate (unconfirmed)'."}


def price_gaps(conn, limit: int = 10) -> dict:
    gaps = biz.price_gaps(conn)
    return {
        "parts_with_gaps": len(gaps),
        "total_illustrative_gross_usd": round(sum(g.illustrative_gross_opportunity for g in gaps), 2),
        "top": [{"part": g.part_name, "lowest_price": g.lowest_price, "lowest_supplier": g.lowest_supplier,
                 "illustrative_gross_usd": g.illustrative_gross_opportunity,
                 "higher_priced_purchases": [{k: l[k] for k in ("po_number", "supplier", "unit_price", "qty")}
                                             for l in g.lines]} for g in gaps[:int(limit)]],
        "caveats": gaps[0].caveats if gaps else [],
    }


def supplier_quality(conn, supplier: str = "") -> dict:
    rows = biz.supplier_quality_summary(conn, supplier or None)
    return {"definition": "rate = incidents confirmed by lot / lots received from that supplier",
            "suppliers": [{"supplier": s.supplier, "lots_received": s.lots_received,
                           "incidents_confirmed_by_lot": s.incidents_confirmed_by_lot,
                           "incidents_named_only": s.incidents_named_only,
                           "incidents_per_100_lots": s.incidents_per_100_lots,
                           "by_severity": s.by_severity} for s in rows],
            "caveats": rows[0].caveats if rows else []}


def explain_record(conn, record: str) -> dict:
    """Why a record (a PO-, QR- or SPEC- ID, or a part number as written) ended where it did."""
    raw = conn.execute("SELECT * FROM raw_records WHERE upper(source_ref) = upper(?) "
                       "ORDER BY raw_id DESC", (record.strip(),)).fetchone()
    if raw is None:   # try the identifier as written on the record
        raw = conn.execute(
            """SELECT * FROM raw_records WHERE upper(json_extract(payload, '$.part_number')) = upper(?)
               OR upper(json_extract(payload, '$.part_reference')) = upper(?) ORDER BY raw_id DESC""",
            (record.strip(), record.strip())).fetchone()
    if raw is None:
        return {"error": f"No record {record!r}. Use a record ID (PO-…, QR-…, SPEC-…) or a part number as written."}
    payload = json.loads(raw["payload"])
    base = {"record": raw["source_ref"], "type": raw["source_type"], "source_file": raw["source_file"],
            "content": {k: v for k, v in payload.items() if k not in ("sha256",)}}
    link = conn.execute("""SELECT l.*, p.display_name FROM record_links l JOIN canonical_parts p
                           USING (part_id) WHERE l.raw_id = ?""", (raw["raw_id"],)).fetchone()
    if link:
        signals = json.loads(link["signals"])
        top = (signals.get("candidates") or [{}])[0]
        return {**base, "outcome": f"linked to {link['display_name']}", "score": link["score"],
                "decided_by": link["decided_by"], "reviewer_note": link["reviewer_note"],
                "reason": signals.get("reason"), "supporting": top.get("supporting"),
                "conflicting": top.get("conflicting"),
                "kept_separate_from": signals.get("kept_separate_from")}
    review = conn.execute("""SELECT q.*, p.display_name FROM review_queue q JOIN canonical_parts p
                             ON p.part_id = q.candidate_part_id WHERE q.raw_id = ?""",
                          (raw["raw_id"],)).fetchone()
    if review:
        return {**base, "outcome": f"waiting for human review (candidate: {review['display_name']})",
                "score": review["score"], "reason": review["reason"],
                "candidates": json.loads(review["evidence"]).get("candidates", [])[:2]}
    unmatched = conn.execute("SELECT * FROM unmatched_records WHERE raw_id = ?", (raw["raw_id"],)).fetchone()
    if unmatched:
        return {**base, "outcome": "unmatched", "reason": unmatched["reason"]}
    return {**base, "outcome": "not processed (older version of a re-sent record)"}


def review_queue(conn, limit: int = 10) -> dict:
    items = biz.pending_reviews(conn)
    return {"pending": len(items), "items": [
        {"record": i.source_ref, "written_as": i.as_written, "candidate_part": i.candidate_name,
         "score": i.score, "why_a_person_is_needed": i.reason} for i in items[:int(limit)]],
        "note": "Only a person can accept or reject these, in the dashboard's Review tab."}


def accuracy_results(conn) -> dict:
    metrics = load_metrics()
    if not metrics:
        return {"error": "No accuracy results yet. Run: uv run python -m partgraph.evaluate"}
    return {"test_set_held_out": metrics["test"]["methods"],
            "threshold_sweep_test": metrics["test"]["sweep"],
            "settings": metrics["config"],
            "notes": ["Synthetic data: shows behavior under simulated mess, not real-world accuracy.",
                      "Settings were chosen on the dev set; the test set was only measured.",
                      "Precision = correct auto-links / all auto-links; recall = correct auto-links / "
                      "links that should exist."]}


def dataset_overview(conn) -> dict:
    count = lambda sql: conn.execute(sql).fetchone()[0]
    return {
        "source_records": {r["source_type"]: r["n"] for r in conn.execute(
            "SELECT source_type, COUNT(*) AS n FROM raw_records GROUP BY source_type")},
        "canonical_parts": count("SELECT COUNT(*) FROM canonical_parts"),
        "linked_records": count("SELECT COUNT(*) FROM record_links"),
        "linked_by_human_review": count("SELECT COUNT(*) FROM record_links WHERE decided_by='human'"),
        "pending_reviews": count("SELECT COUNT(*) FROM review_queue"),
        "unmatched_records": count("SELECT COUNT(*) FROM unmatched_records"),
        "suppliers": [r[0] for r in conn.execute("SELECT name FROM suppliers ORDER BY name")],
        "note": "Simulated data for a fictional manufacturer (Acme Machinery).",
    }


_STOP = {"the", "and", "for", "why", "how", "what", "does", "did", "was", "are", "you", "this",
         "that", "with", "use", "used", "not", "can", "about", "partgraph", "work", "works"}


def search_docs(conn, query: str) -> dict:
    """Keyword search over the project's design docs, split into sections by heading."""
    terms = {w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2 and w not in _STOP}
    sections = []
    for path in DOC_FILES:
        if not path.exists():
            continue
        for chunk in re.split(r"\n(?=#{2,3} )", path.read_text()):
            text = chunk.lower()
            score = sum(text.count(t) for t in terms) + 5 * sum(t in chunk.split("\n")[0].lower() for t in terms)
            if score:
                sections.append((score, path.name, chunk.strip()))
    sections.sort(key=lambda s: -s[0])
    return {"query": query, "sections": [{"file": name, "text": text[:2000]}
                                         for _, name, text in sections[:3]]
            or "No matching documentation."}


# ---------- Registry ----------

TOOLS = [
    Tool("search_parts", "Find parts by any spelling of a part number or name (e.g. 'brk42', "
         "'Bracket 42 Rev B', 'housing').", _schema({"query": {"type": "string"}}, ["query"]), search_parts),
    Tool("part_details", "Everything about one part: spec, purchases and prices, price gap, quality "
         "incidents with supplier attribution, similar parts, linked source records.",
         _schema({"part": {"type": "string", "description": "part name or number, any spelling"}}, ["part"]),
         part_details),
    Tool("similar_parts", "Use for ANY question about substitutes, alternatives, look-alikes or whether one part can replace "
         "another. Returns parts similar to the given part and the exact spec conflicts that make them "
         "not interchangeable.",
         _schema({"part": {"type": "string"}}, ["part"]), similar_parts),
    Tool("price_gaps", "Parts bought at different unit prices for the same confirmed part, biggest "
         "illustrative opportunity first.",
         _schema({"limit": {"type": "integer", "description": "how many parts, default 10"}}), price_gaps),
    Tool("supplier_quality", "Quality incidents per supplier and incident rate per 100 lots. Leave "
         "supplier empty for all suppliers.", _schema({"supplier": {"type": "string"}}), supplier_quality),
    Tool("explain_record", "Why one source record (an ID shaped like PO-nnnnn, QR-nnnn or SPEC-nnnn, or a part number "
         "as written like 'BKT42-B') was linked, sent to review or left unmatched.",
         _schema({"record": {"type": "string"}}, ["record"]), explain_record),
    Tool("review_queue", "Matches waiting for a human decision and why.",
         _schema({"limit": {"type": "integer"}}), review_queue),
    Tool("accuracy_results", "Measured accuracy: precision, recall, false merges, review workload "
         "for our matcher vs two baselines on a held-out test set.", _schema(), accuracy_results),
    Tool("dataset_overview", "Counts of source records, parts, links, reviews, unmatched records and "
         "the list of suppliers.", _schema(), dataset_overview),
    Tool("search_docs", "Search the project's design documentation: architecture, design decisions "
         "and their reasons, trade-offs, limitations, failure analysis, how accuracy is measured.",
         _schema({"query": {"type": "string"}}, ["query"]), search_docs),
]
TOOLS_BY_NAME = {t.name: t for t in TOOLS}


def run_tool(conn: sqlite3.Connection, name: str, arguments: dict) -> str:
    """Run one tool call from the model. Errors come back as data, never as a crash."""
    tool = TOOLS_BY_NAME.get(name)
    if tool is None:
        return json.dumps({"error": f"Unknown tool {name!r}. Available: {list(TOOLS_BY_NAME)}"})
    allowed = set(tool.parameters["properties"])
    arguments = {k: v for k, v in (arguments or {}).items() if k in allowed}   # ignore invented arguments
    try:
        result = tool.handler(conn, **arguments)
    except Exception as exc:   # a bad argument from the model shouldn't break the chat
        result = {"error": f"{type(exc).__name__}: {exc}"}
    text = json.dumps(result, default=str)
    return text if len(text) <= MAX_RESULT_CHARS else text[:MAX_RESULT_CHARS] + ' ..."(truncated)"'
