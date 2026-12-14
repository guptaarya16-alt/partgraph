"""The hidden 'true world' behind the synthetic data.

This module decides what the real parts and suppliers are. The messy source
files are generated FROM this world, and the answer key in evaluation/ is
written from it. The matcher never imports this module: it only sees the
messy files, just like it would at a real customer.

All dimensions are in millimetres. Money is in USD.
"""

import random
from dataclasses import dataclass, field, replace

# Fictional suppliers. Names are made up for this demo.
# price_factor: how expensive they are relative to a part's base price.
# defect_rate:  chance that a purchase order leads to a quality report.
SUPPLIER_SPECS = [
    # name,                       price_factor, defect_rate, aliases seen in source systems
    ("Halvorsen Steel Works",     1.30, 0.45, ["Halvorsen Steel Works Inc.", "HALVORSEN STEEL", "Halvorsen Stl Wks"]),
    ("Bayline Fabrication",       0.85, 0.08, ["Bayline Fab", "BAYLINE FABRICATION LLC"]),
    ("Corvid Precision",          0.95, 0.06, ["Corvid Precision Co.", "CORVID PREC"]),
    ("Marrow Industrial Supply",  1.00, 0.10, ["Marrow Ind. Supply", "MARROW INDUSTRIAL"]),
    ("Quillon Components",        0.90, 0.35, ["Quillon Comp.", "QUILLON COMPONENTS LTD"]),
    ("Tessaro Machining",         1.10, 0.05, ["Tessaro Mach.", "TESSARO MACHINING"]),
    ("Ulmer & Finch Metals",      1.05, 0.08, ["Ulmer and Finch", "ULMER & FINCH"]),
    ("Westvale Fasteners",        0.95, 0.10, ["Westvale Fast.", "WESTVALE FASTENERS INC"]),
]


@dataclass(frozen=True)
class Supplier:
    name: str
    price_factor: float
    defect_rate: float
    aliases: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class TruePart:
    """One real-world part. `key` is a hidden ID that must never appear in source data."""
    key: str                      # hidden, e.g. 'TP-0007'
    category: str                 # bracket, shaft, bushing, fastener, panel, housing
    name: str                     # human name, e.g. 'Bracket 42'
    part_number: str              # the 'clean' number, e.g. 'BRK-0042'
    revision: str
    material: str
    base_price: float
    thickness_mm: float | None = None
    width_mm: float | None = None
    length_mm: float | None = None
    outer_diameter_mm: float | None = None
    hole_count: int | None = None
    hole_diameter_mm: float | None = None
    hole_spacing_mm: float | None = None
    lookalike_of: str | None = None   # key of the part this one is a look-alike trap for


SUPPLIERS = [Supplier(n, pf, dr, aliases) for n, pf, dr, aliases in SUPPLIER_SPECS]

MATERIALS = {
    "bracket": ["S275 steel", "304 stainless steel", "6061 aluminum"],
    "panel": ["S275 steel", "6061 aluminum", "304 stainless steel"],
    "housing": ["6061 aluminum", "ABS plastic"],
    "shaft": ["4140 steel", "304 stainless steel"],
    "bushing": ["bronze", "nylon", "brass"],
    "fastener": ["8.8 steel", "304 stainless steel"],
}

PREFIX = {"bracket": "BRK", "panel": "PNL", "housing": "HSG",
          "shaft": "SHF", "bushing": "BSH", "fastener": "FST"}

NAME = {"bracket": "Bracket", "panel": "Panel", "housing": "Housing",
        "shaft": "Shaft", "bushing": "Bushing", "fastener": "Bolt"}


def bracket_42_story() -> list[TruePart]:
    """The hand-written demo story: Bracket 42 and its 5 mm look-alike trap."""
    bracket_42 = TruePart(
        key="TP-0042", category="bracket", name="Bracket 42", part_number="BRK-0042",
        revision="B", material="S275 steel", base_price=30.0,
        thickness_mm=3.0, width_mm=60.0, length_mm=120.0,
        hole_count=4, hole_diameter_mm=8.5, hole_spacing_mm=40.0,
    )
    # Same shape, but 5 mm thick: similar, NOT interchangeable.
    lookalike = replace(
        bracket_42, key="TP-0043", name="Bracket 42 HD", part_number="BRK-0042-HD",
        revision="A", thickness_mm=5.0, base_price=22.0, lookalike_of="TP-0042",
    )
    return [bracket_42, lookalike]


def random_part(rng: random.Random, key: str, number: int) -> TruePart:
    """Make one plausible part with category-appropriate dimensions."""
    category = rng.choice(list(PREFIX))
    material = rng.choice(MATERIALS[category])
    common = dict(
        key=key, category=category, name=f"{NAME[category]} {number}",
        part_number=f"{PREFIX[category]}-{number:04d}",
        revision=rng.choice(["A", "B", "C"]), material=material,
    )
    if category in ("bracket", "panel"):
        return TruePart(
            **common, base_price=round(rng.uniform(8, 60), 2),
            thickness_mm=rng.choice([1.5, 2.0, 3.0, 4.0, 5.0, 6.0]),
            width_mm=float(rng.randrange(40, 400, 10)),
            length_mm=float(rng.randrange(60, 600, 10)),
            hole_count=rng.choice([2, 4, 6, 8]),
            hole_diameter_mm=rng.choice([5.5, 6.6, 8.5, 10.5]),
            hole_spacing_mm=float(rng.randrange(20, 120, 5)),
        )
    if category == "housing":
        return TruePart(
            **common, base_price=round(rng.uniform(40, 250), 2),
            thickness_mm=rng.choice([2.0, 3.0, 4.0]),
            width_mm=float(rng.randrange(80, 300, 10)),
            length_mm=float(rng.randrange(100, 400, 10)),
            hole_count=rng.choice([4, 6, 8]),
        )
    if category == "shaft":
        return TruePart(
            **common, base_price=round(rng.uniform(15, 120), 2),
            outer_diameter_mm=rng.choice([10.0, 12.0, 16.0, 20.0, 25.0, 30.0]),
            length_mm=float(rng.randrange(100, 800, 25)),
        )
    if category == "bushing":
        outer = rng.choice([12.0, 16.0, 20.0, 25.0, 32.0])
        return TruePart(
            **common, base_price=round(rng.uniform(2, 18), 2),
            outer_diameter_mm=outer, hole_diameter_mm=outer - rng.choice([4.0, 6.0, 8.0]),
            length_mm=float(rng.randrange(10, 50, 5)),
        )
    # fastener (bolt)
    return TruePart(
        **common, base_price=round(rng.uniform(0.2, 3.0), 2),
        outer_diameter_mm=rng.choice([6.0, 8.0, 10.0, 12.0, 16.0]),
        length_mm=float(rng.choice([20, 25, 30, 40, 50, 60, 80])),
    )


def make_lookalike(rng: random.Random, part: TruePart, key: str) -> TruePart:
    """A trap: same family and similar number, but one spec that makes it a different part."""
    if part.thickness_mm is not None and rng.random() < 0.6:
        thicker = part.thickness_mm + rng.choice([1.0, 2.0])
        change = dict(thickness_mm=thicker)
    else:
        other = [m for m in MATERIALS[part.category] if m != part.material]
        change = dict(material=rng.choice(other))
    return replace(
        part, key=key, name=f"{part.name} HD", part_number=f"{part.part_number}-HD",
        base_price=round(part.base_price * rng.uniform(0.7, 0.95), 2),
        lookalike_of=part.key, **change,
    )


def build_world(rng: random.Random, n_random_parts: int, n_lookalikes: int,
                include_story: bool, first_number: int) -> list[TruePart]:
    """All true parts for one dataset (fixture, dev or test)."""
    parts = bracket_42_story() if include_story else []
    numbers = rng.sample(range(first_number, first_number + 900), n_random_parts)
    for i, number in enumerate(numbers):
        parts.append(random_part(rng, key=f"TP-R{i:03d}", number=number))
    originals = [p for p in parts if p.lookalike_of is None and p.key != "TP-0042"]
    for i, original in enumerate(rng.sample(originals, n_lookalikes)):
        parts.append(make_lookalike(rng, original, key=f"TP-L{i:03d}"))
    return parts
