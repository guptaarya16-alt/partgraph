"""Two simple baselines, to show what the hybrid matcher adds.

Both use the same features, processing order and outcome format as the hybrid
matcher, so all three are graded by exactly the same rules.

1. exact_part_number: link records whose normalized part number is identical. Nothing else.
2. fuzzy_text: link a record to the part whose records' text is most similar (rapidfuzz
   token_set_ratio) if it's above a threshold. No attributes, no spec veto, no review queue.
"""

from rapidfuzz import fuzz

from partgraph.match.features import RecordFeatures
from partgraph.match.resolve import CAN_FOUND_A_PART, Outcome, processing_order
from partgraph.match.scoring import PartProfile


def _found_or_report(record: RecordFeatures, reason: str) -> Outcome:
    if record.source_type in CAN_FOUND_A_PART and record.part_key:
        return Outcome(record, "new_part", PartProfile.from_seed(record), 1.0, reason=reason)
    return Outcome(record, "unmatched", reason=reason)


def exact_part_number(records: list[RecordFeatures]) -> list[Outcome]:
    parts: dict[str, PartProfile] = {}
    outcomes = []
    for record in processing_order(records):
        if record.part_key and record.part_key in parts:
            part = parts[record.part_key]
            part.add(record)
            outcomes.append(Outcome(record, "linked", part, 1.0, reason="identical normalized part number"))
            continue
        outcome = _found_or_report(record, "no part with this part number yet")
        if outcome.kind == "new_part":
            parts[record.part_key] = outcome.part
        outcomes.append(outcome)
    return outcomes


def fuzzy_text(records: list[RecordFeatures], threshold: float = 85) -> list[Outcome]:
    parts: list[PartProfile] = []
    outcomes = []
    for record in processing_order(records):
        best, best_score = None, 0.0
        for part in parts:
            # Similarity to the closest record already in the part.
            score = max(fuzz.token_set_ratio(record.text, m.text) for m in part.members)
            if score > best_score:
                best, best_score = part, score
        if best is not None and best_score >= threshold:
            best.add(record)
            outcomes.append(Outcome(record, "linked", best, best_score / 100,
                                    reason=f"text similarity {best_score:.0f} >= {threshold}"))
            continue
        outcome = _found_or_report(record, "no text above threshold")
        if outcome.kind == "new_part":
            parts.append(outcome.part)
        outcomes.append(outcome)
    return outcomes
