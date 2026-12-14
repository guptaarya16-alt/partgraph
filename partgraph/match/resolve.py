"""Entity resolution: link every record to a canonical part, send it to review, or report it.

Each run rebuilds parts, links, review queue and unmatched list from scratch,
replaying saved human decisions first. Order matters, so it is fixed:
spec sheets first (richest engineering facts), then purchase orders, then
quality reports; within each, records that tell us more go first.
"""

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone

from rapidfuzz import fuzz

from partgraph.match.config import DEFAULT_CONFIG, MatchConfig
from partgraph.match.features import RecordFeatures, all_features
from partgraph.match.scoring import Comparison, PartProfile, compare

SOURCE_ORDER = {"spec": 0, "erp": 1, "quality": 2}
CAN_FOUND_A_PART = {"spec", "erp"}   # a quality report links TO a part; it never defines one


@dataclass
class Outcome:
    record: RecordFeatures
    kind: str                         # 'linked', 'new_part', 'review', 'unmatched'
    part: PartProfile | None = None
    score: float | None = None
    reason: str = ""
    decided_by: str = "auto"
    note: str | None = None
    evidence: dict = field(default_factory=dict)


class PartIndex:
    """Finds the few parts worth comparing with a record (blocking)."""

    def __init__(self, config: MatchConfig):
        self.config = config
        self.parts: list[PartProfile] = []
        self.by_prefix: dict[str, list[PartProfile]] = {}
        self.by_lot: dict[str, PartProfile] = {}

    def add_part(self, part: PartProfile) -> None:
        self.parts.append(part)
        if part.part_key:
            self.by_prefix.setdefault(part.part_key.split("-")[0], []).append(part)
        self.add_lots(part, part.seed)

    def add_lots(self, part: PartProfile, record: RecordFeatures) -> None:
        if record.lot:
            self.by_lot.setdefault(record.lot, part)

    def candidates(self, record: RecordFeatures) -> list[PartProfile]:
        found = []
        if record.part_key:
            # Same family prefix and a similar key: catches exact matches, typos and variants.
            for part in self.by_prefix.get(record.part_key.split("-")[0], []):
                if fuzz.ratio(record.part_key, part.part_key) >= self.config.key_similarity_for_blocking:
                    found.append(part)
        if record.lot and record.lot in self.by_lot and self.by_lot[record.lot] not in found:
            found.append(self.by_lot[record.lot])   # fallback for bad or missing part numbers
        return found

    def by_seed(self, seed_raw_id: int) -> PartProfile | None:
        return next((p for p in self.parts if p.seed.raw_id == seed_raw_id), None)


def load_decisions(conn: sqlite3.Connection):
    accepted, rejected = {}, set()
    for row in conn.execute("SELECT * FROM review_decisions ORDER BY decided_at"):
        if row["decision"] == "accepted":
            accepted[row["raw_id"]] = (row["candidate_seed_raw_id"], row["reviewer_note"])
        else:
            rejected.add((row["raw_id"], row["candidate_seed_raw_id"]))
    return accepted, rejected


def route(record: RecordFeatures, comparisons: list[Comparison], config: MatchConfig) -> Outcome:
    """The decision rule. `comparisons` is sorted best first."""
    allowed = [c for c in comparisons if not c.vetoed]
    conflicts = [c.as_evidence() for c in comparisons if c.vetoed]
    evidence = {"candidates": [c.as_evidence() for c in comparisons[:3]]}
    best = allowed[0] if allowed else None

    if (best and best.score >= config.auto_link_threshold and best.different_part_number
            and config.auto_link_requires_exact_part_number):
        return Outcome(record, "review", best.part, best.score, evidence=evidence,
                       reason=f"strong match but different part number ({record.part_key} vs "
                              f"{best.part.part_key}): typo or different part?")
    if best and best.score >= config.auto_link_threshold:
        runner_up = allowed[1] if len(allowed) > 1 else None
        if runner_up and best.score - runner_up.score < config.close_call_margin:
            return Outcome(record, "review", best.part, best.score, evidence=evidence,
                           reason=f"close call: {best.part.display_name} {best.score} vs "
                                  f"{runner_up.part.display_name} {runner_up.score}")
        return Outcome(record, "linked", best.part, best.score, evidence=evidence,
                       reason="score above auto-link threshold, no spec conflicts")
    if best and best.score >= config.review_threshold:
        return Outcome(record, "review", best.part, best.score, evidence=evidence,
                       reason="score between review and auto-link thresholds")

    best_score = comparisons[0].score if comparisons else None
    if record.source_type in CAN_FOUND_A_PART and record.part_key:
        return Outcome(record, "new_part", score=1.0, evidence={"kept_separate_from": conflicts},
                       reason="no existing part matched" +
                              ("; similar parts conflict on specs" if conflicts else ""))
    if not record.part_key and not comparisons:
        reason = "no usable part number and no lot match"
    elif conflicts and not allowed:
        reason = "only candidates conflict on specs"
    elif record.source_type == "quality":
        reason = "quality report did not match any known part (reports never create parts)"
    else:
        reason = "no candidate scored above the review threshold"
    return Outcome(record, "unmatched", score=best_score, evidence=evidence, reason=reason)


def processing_order(records: list[RecordFeatures]) -> list[RecordFeatures]:
    """Specs, then purchase orders, then quality reports; richer records first within each."""
    return sorted(records, key=lambda r: (SOURCE_ORDER[r.source_type],
                                          -r.known_attribute_count(), r.raw_id))


def run_matching(records: list[RecordFeatures], config: MatchConfig = DEFAULT_CONFIG,
                 accepted: dict | None = None, rejected: set | None = None
                 ) -> tuple[list[PartProfile], list[Outcome]]:
    """The matcher itself, in memory. Returns the parts and one outcome per record.

    Separate from saving, so the evaluator can run it at many settings without touching the database.
    """
    accepted, rejected = accepted or {}, rejected or set()
    index = PartIndex(config)
    outcomes: list[Outcome] = []

    for record in processing_order(records):
        # 1. A person already decided: that wins.
        if record.raw_id in accepted:
            seed_id, note = accepted[record.raw_id]
            part = index.by_seed(seed_id)
            if part:
                comparison = compare(record, part, config)
                part.add(record)
                index.add_lots(part, record)
                outcomes.append(Outcome(record, "linked", part, comparison.score, decided_by="human",
                                        note=note, reason="accepted by reviewer",
                                        evidence={"candidates": [comparison.as_evidence()]}))
                continue

        # 2. Otherwise compare with the blocked candidates, minus pairs a person rejected.
        candidates = [p for p in index.candidates(record)
                      if (record.raw_id, p.seed.raw_id) not in rejected]
        comparisons = sorted((compare(record, p, config) for p in candidates),
                             key=lambda c: c.score, reverse=True)
        outcome = route(record, comparisons, config)

        if outcome.kind == "linked":
            outcome.part.add(record)
            index.add_lots(outcome.part, record)
        elif outcome.kind == "new_part":
            outcome.part = PartProfile.from_seed(record)
            index.add_part(outcome.part)
        outcomes.append(outcome)

    return index.parts, outcomes


def resolve(conn: sqlite3.Connection, config: MatchConfig = DEFAULT_CONFIG) -> dict[str, int]:
    """Run the matcher on everything in the database and save the result (with human decisions)."""
    accepted, rejected = load_decisions(conn)
    parts, outcomes = run_matching(all_features(conn), config, accepted, rejected)
    save(conn, parts, outcomes, config)
    counts = {"parts": len(parts)}
    for kind in ("new_part", "linked", "review", "unmatched"):
        counts[kind] = sum(1 for o in outcomes if o.kind == kind)
    return counts


def save(conn: sqlite3.Connection, parts: list[PartProfile], outcomes: list[Outcome],
         config: MatchConfig) -> None:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with conn:   # one transaction: the old result is replaced completely or not at all
        for table in ("record_links", "review_queue", "unmatched_records", "canonical_parts"):
            conn.execute(f"DELETE FROM {table}")
        for part in parts:
            cursor = conn.execute(
                """INSERT INTO canonical_parts (seed_raw_id, part_key, display_name, revision,
                   category, material, thickness_mm, width_mm, length_mm, outer_diameter_mm,
                   hole_count, hole_diameter_mm, hole_spacing_mm, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (part.seed.raw_id, part.part_key, part.display_name, part.revision, part.category,
                 str(part.material) if part.material else None,
                 part.dims.get("thickness_mm"), part.dims.get("width_mm"), part.dims.get("length_mm"),
                 part.dims.get("outer_diameter_mm"), part.hole_count,
                 part.dims.get("hole_diameter_mm"), part.dims.get("hole_spacing_mm"), now))
            part.part_id = cursor.lastrowid

        for o in outcomes:
            signals = json.dumps({"reason": o.reason, **o.evidence})
            if o.kind in ("linked", "new_part"):
                conn.execute(
                    """INSERT INTO record_links (raw_id, part_id, score, signals, decided_by,
                       reviewer_note, config_version, created_at) VALUES (?,?,?,?,?,?,?,?)""",
                    (o.record.raw_id, o.part.part_id, o.score, signals, o.decided_by, o.note,
                     config.version, now))
            elif o.kind == "review":
                conn.execute(
                    """INSERT INTO review_queue (raw_id, candidate_part_id, score, reason, evidence,
                       config_version, created_at) VALUES (?,?,?,?,?,?,?)""",
                    (o.record.raw_id, o.part.part_id, o.score, o.reason, signals,
                     config.version, now))
            else:
                conn.execute(
                    """INSERT INTO unmatched_records (raw_id, reason, best_score, evidence,
                       config_version) VALUES (?,?,?,?,?)""",
                    (o.record.raw_id, o.reason, o.score, signals, config.version))


def record_decision(conn: sqlite3.Connection, raw_id: int, part_id: int, decision: str,
                    note: str = "") -> None:
    """Save a reviewer's accept/reject. Stored against the part's founding record (stable)."""
    seed = conn.execute("SELECT seed_raw_id FROM canonical_parts WHERE part_id = ?",
                        (part_id,)).fetchone()
    if seed is None:
        raise ValueError(f"no canonical part {part_id}")
    with conn:
        conn.execute(
            """INSERT INTO review_decisions (raw_id, candidate_seed_raw_id, decision,
               reviewer_note, decided_at) VALUES (?,?,?,?,?)
               ON CONFLICT (raw_id, candidate_seed_raw_id) DO UPDATE SET
               decision = excluded.decision, reviewer_note = excluded.reviewer_note,
               decided_at = excluded.decided_at""",
            (raw_id, seed["seed_raw_id"], decision, note,
             datetime.now(timezone.utc).isoformat(timespec="seconds")))
