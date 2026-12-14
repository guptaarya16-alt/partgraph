"""The grader itself must be right, or every reported number is wrong."""

import pytest

from partgraph.evaluate.grade import AnswerKey, grade
from partgraph.match.features import RecordFeatures
from partgraph.match.resolve import Outcome
from partgraph.match.scoring import PartProfile


def rec(ref, source_type="erp"):
    return RecordFeatures(raw_id=hash(ref) % 10_000, source_type=source_type, source_ref=ref,
                          raw_identifier=ref, part_key="X-1", revision=None, category=None,
                          material=None)


KEY = AnswerKey(
    truth={("erp", "a1"): "A", ("erp", "a2"): "A", ("erp", "a3"): "A",
           ("erp", "b1"): "B", ("erp", "b2"): "B",
           ("erp", "trap1"): "A-HD", ("erp", "junk"): "NONE"},
    lookalike_pairs={frozenset(("A", "A-HD"))},
)


def test_grading_counts_each_outcome_type():
    part_a = PartProfile.from_seed(rec("a1"))
    part_b = PartProfile.from_seed(rec("b1"))
    outcomes = [
        Outcome(rec("a1"), "new_part", part_a),         # correct: first record of A
        Outcome(rec("b1"), "new_part", part_b),         # correct: first record of B
        Outcome(rec("a2"), "linked", part_a),           # correct link
        Outcome(rec("trap1"), "linked", part_a),        # false merge on a look-alike trap
        Outcome(rec("b2"), "linked", part_a),           # false merge (not a trap)
        Outcome(rec("a3"), "new_part", PartProfile.from_seed(rec("a3"))),   # split
        Outcome(rec("junk"), "unmatched"),              # correct: junk not matched
    ]
    g = grade("test", outcomes, KEY)
    assert (g.correct_links, g.false_merges, g.false_merges_on_traps) == (1, 2, 1)
    assert (g.correct_new_parts, g.splits, g.correct_unmatched) == (2, 1, 1)
    # A has 3 records (2 links should exist), B has 2 (1), A-HD has 1 (0): 3 in total.
    assert g.links_that_should_exist == 3
    assert g.precision == pytest.approx(1 / 3)
    assert g.recall == pytest.approx(1 / 3)


def test_review_is_workload_not_right_or_wrong():
    part_a = PartProfile.from_seed(rec("a1"))
    outcomes = [Outcome(rec("a1"), "new_part", part_a), Outcome(rec("a2"), "review", part_a)]
    g = grade("test", outcomes, KEY)
    assert g.review == 1 and g.review_top_candidate_correct == 1
    assert g.auto_links == 0 and g.precision is None


def test_junk_linked_to_a_part_is_a_false_merge():
    part_a = PartProfile.from_seed(rec("a1"))
    g = grade("test", [Outcome(rec("a1"), "new_part", part_a),
                       Outcome(rec("junk"), "linked", part_a)], KEY)
    assert g.false_merges == 1
