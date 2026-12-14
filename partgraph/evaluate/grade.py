"""Grade a matcher's outcomes against the answer key, one record at a time.

This is the ONLY pipeline code that reads evaluation/ (the answer key).

How a canonical part gets a 'true' identity: it inherits the true part of the
record that founded it. Then every other record is graded:

  linked     correct if its true part = the founding record's true part, else a FALSE MERGE
  new part   correct if its true part had no canonical part yet, else a SPLIT (missed link)
  unmatched  correct if it is junk (no true part), else a MISS
  review     not right or wrong: counted as human workload

precision = correct links / all automatic links           ("when it links, is it right?")
recall    = correct links / links that should exist        (a true part with n records needs n-1 links)
"""

import csv
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

from partgraph.generate.dataset import NO_MATCH

ANSWER_KEY_ROOT = Path("evaluation")


@dataclass
class AnswerKey:
    truth: dict[tuple[str, str], str]   # (source_type, source_ref) -> true part key or NONE
    lookalike_pairs: set[frozenset]     # pairs of true keys where one is a look-alike trap of the other

    def of(self, record) -> str:
        return self.truth[(record.source_type, record.source_ref)]

    def is_trap(self, key_a: str, key_b: str) -> bool:
        return frozenset((key_a, key_b)) in self.lookalike_pairs


def load_answer_key(dataset: str, root: Path = ANSWER_KEY_ROOT) -> AnswerKey:
    with (root / dataset / "ground_truth.csv").open() as f:
        truth = {(r["source_type"], r["source_ref"]): r["true_part_key"] for r in csv.DictReader(f)}
    with (root / dataset / "true_parts.csv").open() as f:
        pairs = {frozenset((r["key"], r["lookalike_of"])) for r in csv.DictReader(f) if r["lookalike_of"]}
    return AnswerKey(truth, pairs)


@dataclass
class Grade:
    method: str
    correct_links: int = 0
    false_merges: int = 0
    false_merges_on_traps: int = 0
    correct_new_parts: int = 0
    splits: int = 0
    review: int = 0
    review_top_candidate_correct: int = 0
    correct_unmatched: int = 0
    missed_unmatched: int = 0
    junk_founded_part: int = 0
    links_that_should_exist: int = 0
    examples: dict[str, list[dict]] = field(default_factory=dict)

    @property
    def auto_links(self) -> int:
        return self.correct_links + self.false_merges

    @property
    def precision(self) -> float | None:
        return self.correct_links / self.auto_links if self.auto_links else None

    @property
    def recall(self) -> float:
        return self.correct_links / self.links_that_should_exist

    def summary(self) -> dict:
        data = {k: v for k, v in asdict(self).items() if k != "examples"}
        data.update(auto_links=self.auto_links,
                    precision=round(self.precision, 4) if self.precision is not None else None,
                    recall=round(self.recall, 4))
        return data


def _example(outcome, true_key, part_true_key=None) -> dict:
    record = outcome.record
    return {
        "record": f"{record.source_type} {record.source_ref}",
        "as_written": record.raw_identifier,
        "true_part": true_key,
        "joined_part": outcome.part.display_name if outcome.part else None,
        "joined_part_true": part_true_key,
        "score": outcome.score,
        "reason": outcome.reason,
        "evidence": outcome.evidence,
    }


def grade(method: str, outcomes: list, key: AnswerKey) -> Grade:
    """`outcomes` must be in processing order (the order parts were founded)."""
    g = Grade(method)
    counts = Counter(t for t in key.truth.values() if t != NO_MATCH)
    g.links_that_should_exist = sum(n - 1 for n in counts.values())
    represented: set[str] = set()     # true parts that already have a canonical part

    def note(kind, example):
        g.examples.setdefault(kind, []).append(example)

    for o in outcomes:
        true_key = key.of(o.record)
        if o.kind == "new_part":
            if true_key == NO_MATCH:
                g.junk_founded_part += 1
                note("junk_founded_part", _example(o, true_key))
            elif true_key in represented:
                g.splits += 1
                note("split", _example(o, true_key))
            else:
                g.correct_new_parts += 1
                represented.add(true_key)
        elif o.kind == "linked":
            part_true = key.of(o.part.seed)
            if true_key == part_true and true_key != NO_MATCH:
                g.correct_links += 1
            else:
                g.false_merges += 1
                trap = key.is_trap(true_key, part_true)
                g.false_merges_on_traps += trap
                note("false_merge_on_trap" if trap else "false_merge", _example(o, true_key, part_true))
        elif o.kind == "review":
            g.review += 1
            g.review_top_candidate_correct += key.of(o.part.seed) == true_key
        elif o.kind == "unmatched":
            if true_key == NO_MATCH:
                g.correct_unmatched += 1
            else:
                g.missed_unmatched += 1
                note("missed_unmatched", _example(o, true_key))
    return g
