"""Matcher settings in one place.

Change any value -> bump VERSION. Every link and review item stores the
version that produced it, so results from different settings are never confused.
Weights and thresholds are tuned on the dev set only, never on the test set.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class MatchConfig:
    version: str = "v3"   # v2: variant-suffix conflict, category not scored; v3: exact ID for auto-link

    # How much each kind of evidence counts. Only evidence present on BOTH sides is used,
    # and the weights of what's present are re-scaled to sum to 1.
    weight_id: float = 0.45          # part-number similarity
    weight_attributes: float = 0.35  # agreement of category, material, sizes, holes, revision
    weight_text: float = 0.10        # fuzzy similarity of free text
    weight_lot: float = 0.30         # same lot number as a record already in the part

    auto_link_threshold: float = 0.85   # at or above: link automatically (if no conflict)
    review_threshold: float = 0.60      # between the two: send to a person
    close_call_margin: float = 0.05     # top two candidates this close: send to a person

    # Different part numbers (e.g. FST-303 vs FST-803) are usually different parts, even when
    # the few known attributes agree. If True, such pairs can go to review but never auto-link.
    auto_link_requires_exact_part_number: bool = True

    size_tolerance_mm: float = 0.1      # sizes within this are 'the same' (covers inch rounding)
    key_similarity_for_blocking: float = 80  # min fuzzy ratio (0-100) between part keys to compare


DEFAULT_CONFIG = MatchConfig()
