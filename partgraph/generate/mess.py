"""Functions that make clean truth look like real, messy source data.

Each function mimics a mess pattern that's common in real ERP and quality
systems: inconsistent part numbers, abbreviations, missing values, inches vs.
millimetres, and supplier name variants.
"""

import random
import re

from partgraph.generate.world import Supplier, TruePart

MM_PER_INCH = 25.4

# How people abbreviate in ERP descriptions.
CATEGORY_WORDS = {
    "bracket": ["mounting bracket", "MTG BRKT", "brkt", "Bracket"],
    "panel": ["sheet metal panel", "PNL", "cover panel", "Panel"],
    "housing": ["housing", "HSG", "enclosure housing", "Housing"],
    "shaft": ["drive shaft", "SHAFT", "shft", "Shaft"],
    "bushing": ["bushing", "BUSH", "sleeve bushing", "Bushing"],
    "fastener": ["hex bolt", "BOLT HEX", "bolt", "Hex Bolt"],
}

MATERIAL_WORDS = {
    "S275 steel": ["S275 steel", "STL S275", "steel S275", "S275"],
    "304 stainless steel": ["304 stainless", "SS304", "SS 304", "stainless 304"],
    "6061 aluminum": ["6061 aluminum", "AL6061", "alum 6061", "AL 6061-T6"],
    "4140 steel": ["4140 steel", "STL 4140", "AISI 4140"],
    "8.8 steel": ["steel 8.8", "8.8 STL", "grade 8.8 steel"],
    "bronze": ["bronze", "BRZ", "bronze SAE660"],
    "nylon": ["nylon", "NYL", "PA6 nylon"],
    "brass": ["brass", "BRS", "brass CZ121"],
    "ABS plastic": ["ABS", "ABS plastic", "plastic ABS"],
}


def _digits(part_number: str) -> str:
    return re.search(r"\d+", part_number).group()


def part_number_variant(rng: random.Random, part: TruePart) -> str:
    """The part number as some system or person wrote it."""
    prefix = part.part_number.split("-")[0]
    number = _digits(part.part_number)
    is_hd = part.part_number.endswith("-HD")
    variants = [
        part.part_number,                                      # BRK-0042
        part.part_number.replace("-", ""),                     # BRK0042
        f"{prefix.lower()}{int(number)}",                      # brk42
        f"{part.part_number}-{part.revision}",                 # BRK-0042-B
        f"{prefix}-{int(number)}",                             # BRK-42
        f"{part.name} Rev {part.revision}",                    # Bracket 42 Rev B
    ]
    choice = rng.choice(variants)
    # Trap: look-alikes sometimes lose their "-HD" suffix, so the ID alone can't tell them apart.
    if is_hd and rng.random() < 0.4:
        choice = choice.replace("-HD", "").replace("HD", "").strip()
    # Occasional typo: two adjacent digits swapped (hard case, may be unresolvable).
    if rng.random() < 0.05 and len(number) >= 2:
        i = rng.randrange(len(number) - 1)
        swapped = number[:i] + number[i + 1] + number[i] + number[i + 2:]
        choice = choice.replace(number, swapped, 1)
    return choice


def length_text(rng: random.Random, value_mm: float) -> str:
    """A length as written in a description: mm, inches, or sloppy spacing."""
    if rng.random() < 0.2:
        return f"{value_mm / MM_PER_INCH:.3f} in"
    return rng.choice([f"{value_mm:g}mm", f"{value_mm:g} mm", f"{value_mm:g}MM"])


def describe(rng: random.Random, part: TruePart) -> str:
    """A free-text ERP description. Some fields are randomly left out (missing values)."""
    words = [rng.choice(CATEGORY_WORDS[part.category])]
    if rng.random() < 0.85:
        words.append(rng.choice(MATERIAL_WORDS[part.material]))
    if part.thickness_mm is not None and rng.random() < 0.8:
        words.append(f"T={length_text(rng, part.thickness_mm)}")
    if part.outer_diameter_mm is not None and rng.random() < 0.8:
        words.append(f"OD {length_text(rng, part.outer_diameter_mm)}")
    if part.width_mm is not None and part.length_mm is not None and rng.random() < 0.6:
        words.append(f"{part.width_mm:g}x{part.length_mm:g}")
    elif part.length_mm is not None and rng.random() < 0.6:
        words.append(f"L={length_text(rng, part.length_mm)}")
    if part.hole_count and rng.random() < 0.5:
        words.append(f"{part.hole_count} holes")
    return ", ".join(words) if rng.random() < 0.5 else " ".join(words)


def supplier_name_variant(rng: random.Random, supplier: Supplier) -> str:
    return rng.choice([supplier.name] + supplier.aliases)


def quality_part_reference(rng: random.Random, part: TruePart) -> str:
    """How a quality inspector refers to the part in a free-text report."""
    return rng.choice([
        part_number_variant(rng, part),
        part.name,
        f"{part.name.lower()} ({part.material.split()[0]})",
    ])
