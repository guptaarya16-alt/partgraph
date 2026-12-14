"""Compare one record with one canonical part and explain the result.

The score is a weighted mix of the evidence present on both sides. Separately,
any spec CONFLICT (two known values that disagree) is a veto: the record is
never auto-linked to that part, however high the score.
"""

from dataclasses import dataclass, field

from rapidfuzz import fuzz

from partgraph.match.config import MatchConfig
from partgraph.match.features import DIMENSIONS, RecordFeatures
from partgraph.match.normalize import Material


def base_key(part_key: str) -> str:
    """'BRK-42-HD' -> 'BRK-42' (prefix and number, without variant suffixes)."""
    return "-".join(part_key.split("-")[:2])


@dataclass
class PartProfile:
    """Everything known about one canonical part, accumulated from its linked records.

    Known values are never overwritten, only unknown ones filled in. A later record
    that disagrees with ANY known value conflicts with the part, which prevents chaining
    (A~B and B~C must not pull a conflicting C into A's part).
    """
    seed: RecordFeatures
    part_key: str | None
    revision: str | None
    category: str | None
    material: Material | None
    dims: dict[str, float]
    hole_count: int | None
    name: str | None
    members: list[RecordFeatures] = field(default_factory=list)
    part_id: int | None = None   # assigned when saved

    @classmethod
    def from_seed(cls, record: RecordFeatures) -> "PartProfile":
        return cls(seed=record, part_key=record.part_key, revision=record.revision,
                   category=record.category, material=record.material, dims=dict(record.dims),
                   hole_count=record.hole_count, name=record.name, members=[record])

    def add(self, record: RecordFeatures) -> None:
        self.members.append(record)
        self.revision = self.revision or record.revision
        self.category = self.category or record.category
        self.hole_count = self.hole_count if self.hole_count is not None else record.hole_count
        self.name = self.name or record.name
        if self.material is None or (self.material.grade is None and record.material
                                     and not self.material.conflicts_with(record.material)):
            self.material = record.material or self.material
        for dim, value in record.dims.items():
            self.dims.setdefault(dim, value)

    @property
    def text(self) -> str:
        return " ".join(m.text for m in self.members)

    @property
    def lots(self) -> dict[str, str]:
        return {m.lot: m.source_ref for m in self.members if m.lot}

    @property
    def display_name(self) -> str:
        return self.name or self.part_key or self.seed.raw_identifier


@dataclass
class Comparison:
    part: PartProfile
    score: float
    supporting: list[str]
    conflicting: list[str]
    different_part_number: bool = False   # both have part numbers and they differ

    @property
    def vetoed(self) -> bool:
        return bool(self.conflicting)

    def as_evidence(self) -> dict:
        return {"part": self.part.display_name, "score": self.score,
                "supporting": self.supporting, "conflicting": self.conflicting}


def compare(record: RecordFeatures, part: PartProfile, config: MatchConfig) -> Comparison:
    supporting, conflicting = [], []
    components = {}   # evidence kind -> (weight, score in 0..1)

    # 1. Part number
    if record.part_key and part.part_key:
        if record.part_key == part.part_key:
            id_score = 1.0
            supporting.append(f"part number {record.raw_identifier!r} -> {record.part_key} (exact)")
        else:
            id_score = fuzz.ratio(record.part_key, part.part_key) / 100
            supporting.append(f"part number {record.part_key} ~ {part.part_key} ({id_score:.2f})")
            # Same base number, different variant suffix (BRK-42 vs BRK-42-HD): the part
            # numbers themselves say these are different parts.
            if base_key(record.part_key) == base_key(part.part_key):
                conflicting.append(f"part number variant {record.part_key} vs {part.part_key}")
        components["id"] = (config.weight_id, id_score)

    # 2. Attributes: count agreements, and any known-vs-known disagreement is a conflict
    agree, compared = 0, 0

    def check(label, ours, theirs, same, scored=True):
        nonlocal agree, compared
        if ours is None or theirs is None:
            return                                   # missing is not a mismatch
        if not same(ours, theirs):
            conflicting.append(f"{label} {ours} vs {theirs}")
            if scored:
                compared += 1
        elif scored:
            compared += 1
            agree += 1
            supporting.append(f"{label} {ours} = {theirs}")

    # Category can veto but doesn't add to the score: it's often inferred from the
    # part-number prefix, which the ID score already counts.
    check("category", record.category, part.category, lambda a, b: a == b, scored=False)
    check("revision", record.revision, part.revision, lambda a, b: a == b)
    check("material", record.material, part.material, lambda a, b: not a.conflicts_with(b))
    for dim in DIMENSIONS:
        label = dim.removesuffix("_mm").replace("_", " ")
        check(f"{label} (mm)", record.dims.get(dim), part.dims.get(dim),
              lambda a, b: abs(a - b) <= config.size_tolerance_mm)
    check("hole count", record.hole_count, part.hole_count, lambda a, b: a == b)
    if compared:
        components["attributes"] = (config.weight_attributes, agree / compared)

    # 3. Free text
    if record.text and part.text:
        components["text"] = (config.weight_text, fuzz.token_set_ratio(record.text, part.text) / 100)

    # 4. Lot: the same lot as a record already in this part is strong evidence
    if record.lot and record.lot in part.lots:
        components["lot"] = (config.weight_lot, 1.0)
        supporting.append(f"lot {record.lot} matches {part.lots[record.lot]}")

    total_weight = sum(w for w, _ in components.values())
    score = sum(w * s for w, s in components.values()) / total_weight if total_weight else 0.0
    different_ids = bool(record.part_key and part.part_key and record.part_key != part.part_key)
    return Comparison(part, round(score, 3), supporting, conflicting, different_ids)
